from types import SimpleNamespace

import pytest

import api_library
import mtp_runtime as mtp


def test_mtp_picker_stays_inside_selected_device_storage(monkeypatch):
    root = 'mtp://handheld/00010001/'
    calls = []
    def listing(path):
        calls.append(path)
        return [{'name': '游戏 #1', 'folder': True}, {'name': '.hidden', 'folder': True},
                {'name': 'game.zip', 'folder': False}]
    monkeypatch.setattr(mtp, 'directory_listing', listing)
    result = api_library._handheld_directory(root, root)
    assert result['items'] == [{'name': '游戏 #1', 'path': mtp.join(root, '游戏 #1'), 'is_dir': True}]
    nested = mtp.join(root, 'RetroArch')
    assert api_library._handheld_directory(nested, root)['items'][0]['path'] == root
    for path in ['mtp://other/00010001/', 'mtp://handheld/00020001/',
                 root + '%2e%2e/private', '/Users/demo/roms']:
        with pytest.raises(ValueError, match='当前掌机'):
            api_library._handheld_directory(path, root)
    assert calls == [root, nested]


def test_mtp_failure_is_reported_without_host_fallback(monkeypatch):
    def disconnected(path):
        raise RuntimeError('USB disconnected')
    monkeypatch.setattr(mtp, 'directory_listing', disconnected)
    with pytest.raises(RuntimeError, match='USB disconnected'):
        api_library._handheld_directory('mtp://d/00010001/', 'mtp://d/00010001/')


def test_adb_picker_preserves_spaces_and_limits_parent_navigation(monkeypatch):
    calls = []
    def run(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=0, stdout='/storage/emulated/0/游戏 目录\0/storage/emulated/0/游戏 目录/Roms\0')
    monkeypatch.setattr(api_library.subprocess, 'run', run)
    root = 'adb://physical/storage'
    path = root + '/emulated/0/游戏 目录'
    result = api_library._handheld_directory(path, root)
    assert result['items'][0]['path'] == root + '/emulated/0'
    assert result['items'][1]['path'] == path + '/Roms'
    assert "'/storage/emulated/0/游戏 目录'" in calls[0][-1]
    with pytest.raises(ValueError, match='当前掌机'):
        api_library._handheld_directory('adb://physical/sdcard', root)


def test_adb_permission_error_is_not_an_empty_usable_folder(monkeypatch):
    monkeypatch.setattr(api_library.subprocess, 'run', lambda *args, **kwargs: SimpleNamespace(returncode=1, stdout=''))
    with pytest.raises(RuntimeError, match='无法读取掌机目录'):
        api_library._handheld_directory('adb://physical/storage', 'adb://physical/storage')


def test_adb_storage_listing_names_internal_storage_and_avoids_unreadable_parent(monkeypatch):
    commands = []
    def run(command, **kwargs):
        commands.append(command)
        return SimpleNamespace(returncode=0, stdout='/storage/emulated/0\0/storage/1234-5678\0')
    monkeypatch.setattr(api_library.subprocess, 'run', run)
    result = api_library._handheld_directory('adb://physical/storage', 'adb://physical/storage')
    assert 'find ' not in commands[0][-1]
    assert '/storage/self' in commands[0][-1]
    assert result['items'] == [
        {'name': '1234-5678', 'path': 'adb://physical/storage/1234-5678', 'is_dir': True},
        {'name': 'emulated/0', 'path': 'adb://physical/storage/emulated/0', 'is_dir': True},
    ]

    monkeypatch.setattr(api_library.subprocess, 'run', lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=''))
    nested = api_library._handheld_directory('adb://physical/storage/emulated/0', 'adb://physical/storage')
    assert nested['items'][0] == {'name': '..', 'path': 'adb://physical/storage', 'is_dir': True}
