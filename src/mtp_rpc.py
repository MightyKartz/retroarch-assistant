"""Keep uninterruptible MTP calls outside the desktop process.

Only the owning request can stop its worker. Interrupted mutations are never
replayed or described as rolled back; their paths remain available for review.
"""
import atexit
import base64
from contextlib import contextmanager
from contextvars import ContextVar
import functools
import inspect
import json
import os
from pathlib import Path
import selectors
import subprocess
import sys
import threading
import time
import uuid

from task_control import TaskCancelled

import mtp_health


METHODS = ('devices', 'listing', 'child_listings', 'directory_listing', 'ensure_directory', 'read', 'write',
           'materialize', 'read_playlist_summary', 'scan', 'stat_file',
           'free_bytes', 'download_file', 'upload_file', 'remove_file', 'rename_object', 'delete_object')
MUTATIONS = {'ensure_directory', 'write', 'upload_file', 'remove_file', 'rename_object', 'delete_object'}
LIBRARY_READS = {'materialize', 'read_playlist_summary', 'listing', 'child_listings', 'scan', 'read'}
_cancellation = ContextVar('mtp_cancellation', default=lambda: None)


@contextmanager
def operation(cancelled):
    token = _cancellation.set(cancelled)
    try:
        yield
    finally:
        _cancellation.reset(token)


def encode(value):
    if isinstance(value, bytes): return {'$bytes': base64.b64encode(value).decode('ascii')}
    if isinstance(value, Path): return {'$path': str(value)}
    if isinstance(value, (list, tuple, set)): return [encode(item) for item in value]
    if isinstance(value, dict): return {key: encode(item) for key, item in value.items()}
    return value


def decode(value):
    if isinstance(value, list): return [decode(item) for item in value]
    if isinstance(value, dict):
        if set(value) == {'$bytes'}: return base64.b64decode(value['$bytes'], validate=True)
        if set(value) == {'$path'}: return Path(value['$path'])
        return {key: decode(item) for key, item in value.items()}
    return value


class MTPInterrupted(RuntimeError):
    code = 'mtp_interrupted'
    uncertain = True


class Client:
    def __init__(self, command=None, idle_timeout=90, queue_timeout=30):
        self.command, self.idle_timeout, self.queue_timeout = command, idle_timeout, queue_timeout
        self.condition = threading.Condition()
        self.queue = []
        self.process = None
        self._owner = None

    def _close_process(self):
        if self.process is not None:
            process, self.process = self.process, None
            if process.poll() is None:
                process.terminate()
                try: process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill(); process.wait(timeout=2)
            process.stdin.close(); process.stdout.close()

    def close(self):
        with self.condition:
            if self._owner == threading.get_ident():
                self._close_process()
                return
            deadline = time.monotonic() + self.queue_timeout
            while self.queue and time.monotonic() < deadline:
                self.condition.wait(.1)
            self._close_process()

    def start(self):
        if self.process is not None and self.process.poll() is not None: self._close_process()
        if self.process is None:
            command = self.command or ([sys.executable, '--mtp-worker', str(os.getpid())]
                if getattr(sys, 'frozen', False) else [sys.executable, str(Path(__file__)), str(os.getpid())])
            self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT='1'))

    def exchange(self, request):
        self.process.stdin.write(request); self.process.stdin.flush()
        with selectors.DefaultSelector() as selector:
            selector.register(self.process.stdout, selectors.EVENT_READ)
            while True:
                yield os.read(self.process.stdout.fileno(), 65536) if selector.select(.1) else None

    @contextmanager
    def turn(self, method, check):
        # Share one worker in arrival order. In particular, new cover requests
        # must not jump ahead of a playlist waiting for the same device.
        ticket = (object(), method)
        deadline = time.monotonic() + self.queue_timeout
        with self.condition:
            self.queue.append(ticket)
        try:
            while True:
                check()
                with self.condition:
                    if self.queue[0] is ticket:
                        break
                    # Library reads have no progress stream and are already
                    # bounded by the worker idle timeout. Let earlier reads
                    # finish, but keep the busy limit for file transfers.
                    if method in LIBRARY_READS and self.queue[0][1] in LIBRARY_READS:
                        deadline = time.monotonic() + self.queue_timeout
                    elif time.monotonic() >= deadline:
                        raise RuntimeError('设备正忙，请等待当前传输结束后重试')
                    self.condition.wait(.1)
            self._owner = threading.get_ident()
            yield
        finally:
            with self.condition:
                self._owner = None
                self.queue.remove(ticket)
                self.condition.notify_all()

    def call(self, method, values, cancelled=None, on_bytes=None):
        job_cancelled = _cancellation.get()
        def check():
            job_cancelled()
            if cancelled: cancelled()
        with self.turn(method, check):
            return self._execute(method, values, check, on_bytes)

    def _execute(self, method, values, check, on_bytes):
        sent = False
        try:
            self.start()
            request = json.dumps({'method': method, 'values': encode(values)}, ensure_ascii=True).encode() + b'\n'
            sent = True
            pending = b''; last_activity = time.monotonic()
            for chunk in self.exchange(request):
                check()
                if time.monotonic() - last_activity > self.idle_timeout:
                    raise TimeoutError('设备操作长时间无响应')
                if chunk is None: continue
                if not chunk:
                    # The worker died mid-call; the session is gone with it.
                    mtp_health.record_failure('mtp_storage_unavailable')
                    raise RuntimeError('MTP 传输进程已退出')
                pending += chunk; last_activity = time.monotonic()
                while b'\n' in pending:
                    line, pending = pending.split(b'\n', 1)
                    event = json.loads(line)
                    if event['type'] == 'progress':
                        if on_bytes: on_bytes(event['bytes'])
                    elif event['type'] == 'result':
                        mtp_health.record_success()
                        return decode(event['value'])
                    elif event['type'] == 'error':
                        error = {'ValueError': ValueError, 'FileExistsError': FileExistsError,
                                 'FileNotFoundError': FileNotFoundError, 'OSError': OSError}.get(event['class'], RuntimeError)
                        if event['class'] == 'RemoveUnverified':
                            from chd_io import RemoveUnverified
                            error = RemoveUnverified
                        failure = error(event['message'])
                        for key, value in decode(event.get('attributes', {})).items(): setattr(failure, key, value)
                        # The worker completed the operation with a known error.
                        sent = False
                        if getattr(failure, 'code', None) in mtp_health.DEVICE_CODES:
                            mtp_health.record_failure(failure.code)
                        raise failure
                    else: raise ValueError('MTP 传输协议无效')
        except (TaskCancelled, TimeoutError, OSError, ValueError, RuntimeError) as error:
            if sent:
                self._close_process()
                if method in MUTATIONS:
                    failure_type = MTPInterrupted
                    if method == 'remove_file':
                        from chd_io import RemoveUnverified
                        failure_type = RemoveUnverified
                    failure = failure_type(str(error) + '；传输已停止，写入结果待核对，不会自动重试')
                    failure.uncertain = True
                    failure.code = 'mtp_interrupted'
                    failure.leftover = list(dict.fromkeys(str(values[key]) for key in ('stage', 'value', 'target') if values.get(key)))
                    if method == 'write':
                        failure.leftover.extend(values['value'] + '.plcn-' + values['suffix'] + suffix for suffix in ('.tmp', '.old'))
                    raise failure from error
            raise


class WindowsClient(Client):
    """Windows selectors cannot monitor subprocess pipes. Use an inherited duplex
    connection, including when PyInstaller starts without console handles."""
    def start(self):
        if self.process is not None and not self.process.is_alive():
            self.close()
        if self.process is None:
            from multiprocessing import get_context
            ctx = get_context('spawn')
            self.connection, child = ctx.Pipe()
            process = ctx.Process(target=windows_worker, args=(child,), daemon=True)
            try:
                process.start()
                self.process = process
            finally:
                child.close()

    def close(self):
        if self.process is not None:
            process, self.process = self.process, None
            self.connection.close()
            process.join(.25)
            if process.is_alive():
                process.terminate()
                process.join(2)
            process.close()

    def exchange(self, request):
        self.connection.send_bytes(request)
        try:
            while True:
                yield self.connection.recv_bytes() if self.connection.poll(.1) else None
        except EOFError:
            yield b''


def windows_worker(connection):
    from multiprocessing import parent_process
    def watch_parent():
        parent_process().join()
        os._exit(2)
    threading.Thread(target=watch_parent, daemon=True).start()
    def incoming():
        while True:
            try:
                yield connection.recv_bytes()
            except EOFError:
                return
    def emit(event):
        connection.send_bytes(json.dumps(event, ensure_ascii=True).encode() + b'\n')
    serve(incoming(), emit)


def install():
    """Called by the desktop entry, not by the native helper or in-process tests."""
    import mtp_runtime as mtp
    if getattr(mtp, '_isolated_backend', False): return
    client = WindowsClient() if sys.platform == 'win32' else Client()
    for name in METHODS:
        original = getattr(mtp, name)
        def wrap(original, name):
            signature = inspect.signature(original)
            @functools.wraps(original)
            def invoke(*args, **kwargs):
                bound = signature.bind(*args, **kwargs); bound.apply_defaults()
                values = dict(bound.arguments)
                if name == 'write' and values['suffix'] is None: values['suffix'] = uuid.uuid4().hex
                cancelled, on_bytes = values.pop('cancelled', None), values.pop('on_bytes', None)
                return client.call(name, values, cancelled, on_bytes)
            return invoke
        setattr(mtp, name, wrap(original, name))
    mtp.close = client.close
    mtp._isolated_backend = True
    atexit.register(client.close)


def worker_main(owner):
    # libmtp prints device diagnostics to stdout. Keep them off the RPC stream.
    # A windowed PyInstaller executable can set sys.stdin/stdout to None.
    # Popen's pipe descriptors still belong to the helper process.
    output = os.fdopen(os.dup(1), 'w', buffering=1)
    incoming = os.fdopen(os.dup(0), 'r')
    os.dup2(2, 1)
    sys.stdout = os.fdopen(os.dup(2), 'w', buffering=1)
    def emit(event): output.write(json.dumps(event, ensure_ascii=True) + '\n'); output.flush()
    def watch_owner():
        while True:
            time.sleep(.5)
            try: os.kill(owner, 0)
            except ProcessLookupError: os._exit(2)
    threading.Thread(target=watch_owner, daemon=True).start()
    serve(incoming, emit)


def serve(incoming, emit):
    import mtp_runtime as mtp
    for line in incoming:
        try:
            request = json.loads(line); method = request['method']
            if method not in METHODS: raise ValueError('MTP 操作无效')
            values = decode(request['values'])
            function = getattr(mtp, method)
            if 'on_bytes' in inspect.signature(function).parameters:
                values['on_bytes'] = lambda count: emit({'type': 'progress', 'bytes': count})
            result = function(**values)
            emit({'type': 'result', 'value': encode(result)})
        except Exception as error:
            emit({'type': 'error', 'class': type(error).__name__, 'message': str(error),
                  'attributes': encode({key: getattr(error, key) for key in ('leftover', 'code', 'uncertain') if hasattr(error, key)})})
    mtp.close()


if __name__ == '__main__': worker_main(int(sys.argv[1]))
