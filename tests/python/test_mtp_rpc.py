import os
from pathlib import Path
import sys
import threading
import time

import pytest

from mtp_rpc import Client, MTPInterrupted, operation
from task_control import TaskCancelled


pytestmark = pytest.mark.skipif(os.name == 'nt', reason='The desktop MTP worker uses POSIX pipes and is not used on Windows')


@pytest.fixture
def client(tmp_path):
    worker = tmp_path / 'worker.py'
    worker.write_text('''import sys, time
from pathlib import Path
sys.path.insert(0, %r)
import mtp_runtime as mtp
from mtp_rpc import worker_main
def read(value):
    if value == 'hang': time.sleep(60)
    if value == 'invalid': raise ValueError('bad input')
    return b'valid image'
def upload_file(value, source, expected, stage, cancelled=lambda: None, on_bytes=None):
    Path(stage).write_bytes(b'partial')
    on_bytes(7)
    time.sleep(60)
def devices():
    raise mtp.MTPOpenFailed('无法打开 MTP 设备，掌机的 USB 连接可能已卡死')
mtp.read = read
mtp.upload_file = upload_file
mtp.devices = devices
mtp.child_listings = lambda value, names: {name: [{'name':'Cover.png', 'folder':False}] for name in names}
worker_main(int(sys.argv[1]))
''' % str(Path(__file__).resolve().parents[2] / 'src'), encoding='utf-8')
    proxy = Client([sys.executable, str(worker), str(os.getpid())], idle_timeout=5)
    yield proxy
    proxy.close()


def test_real_child_roundtrip_and_known_errors_keep_worker(client):
    assert client.call('read', {'value': 'image'}) == b'valid image'
    pid = client.process.pid
    with pytest.raises(ValueError, match='bad input'):
        client.call('read', {'value': 'invalid'})
    assert client.call('read', {'value': 'image'}) == b'valid image'
    assert client.process.pid == pid


def test_bulk_child_listings_crosses_the_worker_boundary(client):
    assert client.call('child_listings', {'value': 'mtp://test/00010001/artwork',
                                        'names': ['Named_Boxarts', 'Named_Snaps']}) == {
        'Named_Boxarts': [{'name': 'Cover.png', 'folder': False}],
        'Named_Snaps': [{'name': 'Cover.png', 'folder': False}]}


def test_stalled_native_read_times_out_and_next_read_uses_fresh_worker(client):
    assert client.call('read', {'value': 'image'}) == b'valid image'
    client.idle_timeout = .5
    started = time.monotonic()
    with pytest.raises(TimeoutError): client.call('read', {'value': 'hang'})
    assert time.monotonic() - started < 3
    assert client.process is None
    client.idle_timeout = 5
    assert client.call('read', {'value': 'image'}) == b'valid image'


def test_cancelled_write_reports_uncertain_stage_without_retry_or_deletion(client, tmp_path):
    stage = tmp_path / 'stage'
    cancel = threading.Event()
    def cancelled():
        if cancel.is_set(): raise TaskCancelled('cancelled')
    with pytest.raises(MTPInterrupted) as error:
        client.call('upload_file', {'value':'mtp://test/00010001/game.gb', 'source':'source',
                    'expected':'digest', 'stage':str(stage)}, cancelled, lambda count: cancel.set())
    assert error.value.uncertain and str(stage) in error.value.leftover
    assert stage.read_bytes() == b'partial'
    assert client.process is None
    assert client.call('read', {'value': 'image'}) == b'valid image'
    assert stage.read_bytes() == b'partial'


def test_background_context_cancels_read_without_progress_callback(client):
    started = time.monotonic()
    def cancelled():
        if time.monotonic() - started > .2: raise TaskCancelled('cancelled')
    with operation(cancelled), pytest.raises(TaskCancelled):
        client.call('read', {'value': 'hang'})
    assert time.monotonic() - started < 3
    assert client.process is None


def test_cancelling_a_queued_request_does_not_kill_another_transfer(client):
    client.idle_timeout = 2
    errors = []
    def owner():
        try: client.call('read', {'value': 'hang'})
        except TimeoutError as error: errors.append(error)
    thread = threading.Thread(target=owner); thread.start()
    deadline = time.monotonic() + 2
    while client.process is None and time.monotonic() < deadline: time.sleep(.01)
    pid = client.process.pid
    with pytest.raises(TaskCancelled):
        client.call('read', {'value': 'image'}, lambda: (_ for _ in ()).throw(TaskCancelled('queued cancel')))
    assert client.process.pid == pid and thread.is_alive()
    thread.join(timeout=3)
    assert errors and not thread.is_alive()


def test_device_error_code_crosses_rpc_and_escalates_guidance(client):
    import mtp_health
    mtp_health.record_success()
    with pytest.raises(RuntimeError) as error:
        client.call('devices', {})
    # The worker class name does not survive, but the code attribute does.
    assert error.value.code == 'mtp_open_failed'
    assert mtp_health.snapshot()['streak'] == 1
    assert mtp_health.guidance() == 'replug'
    # A known error keeps the worker alive, so the streak must outlive the call.
    assert client.process is not None
    with pytest.raises(RuntimeError):
        client.call('devices', {})
    assert mtp_health.snapshot()['streak'] == 2
    # Any completed MTP call proves the session works again.
    assert client.call('read', {'value': 'image'}) == b'valid image'
    assert mtp_health.snapshot()['streak'] == 0
    assert mtp_health.guidance() is None


def test_business_error_does_not_advance_the_health_streak(client):
    import mtp_health
    mtp_health.record_success()
    with pytest.raises(ValueError, match='bad input'):
        client.call('read', {'value': 'invalid'})
    assert mtp_health.snapshot()['streak'] == 0


def test_streak_survives_dropping_the_worker(client):
    import mtp_health
    mtp_health.record_success()
    with pytest.raises(RuntimeError):
        client.call('devices', {})
    assert mtp_health.snapshot()['streak'] == 1
    # Resetting the session must not reset what the user has already been told,
    # otherwise the guidance would loop back to the step that just failed.
    client.close()
    assert client.process is None
    assert mtp_health.snapshot()['streak'] == 1
    with pytest.raises(RuntimeError):
        client.call('devices', {})
    assert mtp_health.snapshot()['streak'] == 2
    mtp_health.record_success()


def test_installed_batch_yields_worker_between_verified_images(tmp_path):
    # install patches the entire runtime, so exercise the desktop entry in isolation.
    import subprocess
    subprocess.run([sys.executable, '-c', """
from pathlib import Path
import sys
sys.path.insert(0, sys.argv[1])
import mtp_rpc
import mtp_runtime as mtp

calls = []
def call(self, method, values, cancelled, on_bytes):
    calls.append(method)
    if method == 'write':
        assert values['expected'] is None and values['content'] == b'image' and values['suffix']

mtp_rpc.Client.call = call
mtp_rpc.install()
local = Path(sys.argv[2])
for name in ('a.png', 'b.png'):
    (local / name).write_bytes(b'image')
updates = []
mtp.push_directory(local, 'mtp://switch/00010001/thumbs', on_file=lambda n, total: updates.append((n, total)))
assert calls == ['read', 'write', 'read', 'write'], calls
assert updates == [(1, 2), (2, 2)], updates
""", str(Path(__file__).resolve().parents[2] / 'src'), str(tmp_path)], check=True)
