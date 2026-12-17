"""Exercise the Windows ABI callbacks and the real shared MTP transaction code."""
from pathlib import Path

import pytest

import library_sources as sources
import mtp_runtime as mtp
from mtp_rpc import WindowsClient
import windows_mtp as wpd


class Bridge:
    """WPD-style object IDs are strings and are unrelated to mount paths."""
    plugged = True
    fail_publish = False

    def __init__(self):
        self.objects = {'folder': ['s:1', 'RetroArch', None],
                        'lists': ['folder', 'playlists', None],
                        'o:5': ['lists', '中文.lpl', b'{"items":[]}']}
        self.downloads = 0
        self.closed = 0
        self.next_id = 12

    def wpd_list(self, emit):
        if self.plugged:
            emit(r'\\?\usb#vid_18d1&pid_4ee1#ABC#{123}', 'Retroid Pocket 5', '', 0, 0)
        emit(r'\\?\usb#vid_05ac&pid_1234#DEF#{123}', 'iPhone', '', 0, 0)

    def wpd_open(self, pnp, ptr):
        assert '18d1' in pnp
        ptr._obj.value = 42

    def wpd_close(self, ptr):
        self.closed += 1

    def wpd_children(self, ptr, parent, emit):
        if parent is None:
            emit('s:1', '内部存储', 'fixed', 0, 1)
            emit('s:2', 'SD card', 'removable', 0, 1)
        else:
            for ident, (folder, name, data) in self.objects.items():
                if folder == parent:
                    emit(ident, name, '', len(data or b''), data is None)

    def wpd_download(self, ptr, ident, path, progress):
        self.downloads += 1
        data = self.objects[ident][2]
        Path(path).write_bytes(data)
        if progress(len(data)):
            raise wpd.WpdError('cancelled')

    def wpd_upload(self, ptr, parent, name, path, progress, emit):
        data = Path(path).read_bytes()
        self.next_id += 1
        ident = 'o:' + str(self.next_id)
        self.objects[ident] = [parent, name, data]
        progress(len(data))
        emit(ident, name, '', len(data), 0)

    def wpd_rename(self, ptr, ident, name):
        if self.fail_publish and ident != 'o:5' and name == '中文.lpl':
            raise wpd.WpdError('publish failed')
        self.objects[ident][1] = name

    def wpd_delete(self, ptr, ident):
        del self.objects[ident]

    def wpd_free(self, ptr, storage, size):
        assert storage == 's:2'
        size._obj.value = 2 ** 36


real_devices = mtp.devices


@pytest.fixture
def bridge(monkeypatch):
    lib = Bridge()
    monkeypatch.setattr(mtp.sys, 'platform', 'win32')
    monkeypatch.setattr(mtp, '_wpd', lib)
    monkeypatch.setattr(mtp, '_sessions', {})
    monkeypatch.setattr(mtp, '_device_list', [])
    monkeypatch.setattr(mtp, 'devices', real_devices)
    monkeypatch.setattr(sources, 'read_history', lambda *_: [])
    monkeypatch.setattr(sources, 'adb_available', lambda: True)
    monkeypatch.setattr(sources, 'usb_android_devices', lambda: [
        dict(serial='ABC', label='RP5', has_mtp_interface=True, has_adb_interface=True)
    ] if lib.plugged else [])
    yield lib
    mtp.close()


def test_windows_detects_both_stores_without_adb_or_playlist_downloads(bridge, monkeypatch):
    monkeypatch.setattr(sources.scanner, 'list_adb_devices', lambda **kw: pytest.fail('unexpected ADB'))
    result = sources.discover(local_candidates=[])
    first, second = result['sources']
    assert first['status'] == 'ready' and first['usb_serial'] == 'ABC'
    assert second['status'] == 'no_library' and first['storage'] != second['storage']
    assert mtp.free_bytes(second['path']) == 2 ** 36
    assert bridge.downloads == 0
    assert sources.discover(local_candidates=[], watch=result['usb_token']) == {'unchanged': True}
    assert not bridge.closed
    assert mtp.scan(first['path'])['playlists'][0]['valid']
    bridge.plugged = False
    assert sources.discover(local_candidates=[], watch=result['usb_token'])['sources'] == []
    assert bridge.closed == 1
    with pytest.raises(RuntimeError, match='未连接'):
        mtp.listing(first['path'])


def test_windows_adb_backup_skips_wpd(bridge, monkeypatch):
    monkeypatch.setattr(sources, 'mtp_sources', lambda: pytest.fail('unexpected WPD'))
    monkeypatch.setattr(sources.scanner, 'list_adb_devices', lambda **kw: [
        dict(serial='ABC', model='RP5', state='unauthorized')])
    result = sources.discover(local_candidates=[], use_adb=True)
    assert [item['status'] for item in result['sources']] == ['unauthorized']


@pytest.mark.parametrize('fail', [False, True])
def test_windows_verified_publish_or_restore(bridge, fail):
    root = mtp.devices()[0]['path']
    path = mtp.join(root, 'RetroArch', 'playlists', '中文.lpl')
    original = mtp.read(path)
    bridge.fail_publish = fail
    if fail:
        with pytest.raises(wpd.WpdError, match='publish failed'):
            mtp.write(path, b'new', mtp.digest(original))
    else:
        mtp.write(path, b'new', mtp.digest(original))
    assert mtp.read(path) == (original if fail else b'new')
    assert len(bridge.objects) == 3


def test_windows_transfer_progress_and_delete_identity(bridge, tmp_path):
    root = mtp.devices()[1]['path']
    target, stage = mtp.join(root, '游戏.gb'), mtp.join(root, 'stage.tmp')
    source = tmp_path / 'game.gb'
    source.write_bytes(b'game')
    digest = mtp.digest(b'game')
    progress = []
    mtp.upload_file(target, source, digest, stage, on_bytes=progress.append)
    assert sum(progress) >= 12 and mtp.read(target) == b'game'
    mtp.remove_file(target, digest, expected_id=mtp.stat_file(target)['id'])
    assert mtp.read(target) is None


def test_windows_worker_reports_errors_and_can_restart():
    proxy = WindowsClient(idle_timeout=10)
    try:
        for _ in range(2):
            with pytest.raises(ValueError, match='MTP'):
                proxy.call('listing', {'value': 'not a URI'})
            proxy.close()
    finally:
        proxy.close()


def test_playlist_waits_for_slow_cover_read_but_does_not_replay_transfers(monkeypatch):
    import json
    import threading
    from concurrent.futures import ThreadPoolExecutor

    client = WindowsClient(queue_timeout=.05, idle_timeout=2)
    started = threading.Event()
    release = threading.Event()
    calls = []

    def exchange(request):
        method = json.loads(request)['method']
        calls.append(method)
        if method == 'read':
            started.set()
            assert release.wait(2)
        yield b'{"type":"result","value":"ok"}\n'

    monkeypatch.setattr(client, 'start', lambda: None)
    monkeypatch.setattr(client, 'exchange', exchange)
    with ThreadPoolExecutor(max_workers=2) as pool:
        cover = pool.submit(client.call, 'read', {})
        assert started.wait(1)
        playlist = pool.submit(client.call, 'materialize', {})
        try:
            with pytest.raises(RuntimeError, match='设备正忙'):
                client.call('write', {})
        finally:
            release.set()
        assert cover.result() == playlist.result() == 'ok'
    assert calls == ['read', 'materialize']
