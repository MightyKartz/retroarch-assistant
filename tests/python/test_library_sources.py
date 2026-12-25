import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent / 'src'))
import library_sources as sources


def test_emulator_and_qemu_transports_are_filtered_before_library_probes(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, 'history_path', lambda: tmp_path / 'recent.json')
    probes = []
    def adb(args, timeout=10):
        if args == ['devices', '-l']:
            return ('List of devices attached\nemulator-5584 device model:Android_SDK_built_for_arm64\n'
                    'tcp-guest device model:Guest\nhandheld device model:Retroid_Pocket\nlocked unauthorized\n')
        serial = args[1]
        probes.append((serial, args[2:]))
        if args[2:] == ['shell', 'getprop', 'ro.kernel.qemu']:
            return '1\n' if serial == 'tcp-guest' else '0\n'
        assert serial == 'handheld'
        return '/sdcard/RetroArch\n'
    result = sources.discover(adb_runner=adb, local_candidates=[])
    assert [d['serial'] for d in result['sources']] == ['handheld', 'locked']
    assert all(serial not in {'emulator-5584', 'locked'} for serial, _ in probes)
    assert all(command == ['shell', 'getprop', 'ro.kernel.qemu'] for serial, command in probes if serial == 'tcp-guest')


def test_sdk_model_name_alone_does_not_hide_physical_adb_device(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, 'history_path', lambda: tmp_path / 'recent.json')
    def adb(args, timeout=10):
        if args == ['devices', '-l']:
            return 'List of devices attached\nphysical device model:Android_SDK_built_for_arm64\n'
        return '0\n' if args[2:] == ['shell', 'getprop', 'ro.kernel.qemu'] else '/sdcard/RetroArch\n'
    assert sources.discover(adb_runner=adb, local_candidates=[])['sources'][0]['status'] == 'ready'


def test_discovery_exposes_authorized_unauthorized_and_offline_devices(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, 'history_path', lambda: tmp_path / 'recent.json')
    def adb(args, timeout=10):
        if args == ['devices', '-l']:
            return 'List of devices attached\nonline device model:RG_476H\nlocked unauthorized\nlost offline\n'
        assert args[1] == 'online', 'Do not probe an unauthorized/offline device'
        return '/sdcard/RetroArch\n'
    result = sources.discover(adb_runner=adb, local_candidates=[])
    assert [d['status'] for d in result['sources']] == ['ready', 'unauthorized', 'offline']
    assert result['sources'][0]['label'] == 'RG 476H'
    assert result['sources'][0]['path'] == 'adb://online/sdcard/RetroArch'
    assert not (tmp_path / 'recent.json').exists(), 'Discovery must not write history'


def test_recent_libraries_deduplicate_and_report_unavailable_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, 'history_path', lambda: tmp_path / 'recent.json')
    directory = tmp_path / 'RetroArch'; directory.mkdir()
    for path in [str(directory), 'adb://offline/sdcard/RetroArch', str(tmp_path / 'gone'), str(directory)]:
        sources.remember({'path': path})
    result = sources.discover(adb_runner=lambda *args, **kwargs: '', local_candidates=[])
    assert [e['status'] for e in result['recent']] == ['ready', 'missing', 'disconnected']
    assert result['recent'][2]['path'].startswith('adb://')


def test_legacy_recent_config_and_device_without_library(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, 'history_path', lambda: tmp_path / 'recent.json')
    config = tmp_path / 'config.json'; config.write_text(json.dumps({'retroarch_root': str(tmp_path)}))
    def adb(args, timeout=10):
        return 'List of devices attached\nserial device\n' if args == ['devices', '-l'] else ''
    result = sources.discover(config, adb_runner=adb, local_candidates=[])
    assert result['sources'][0]['status'] == 'no_library'
    assert result['recent'][0]['path'] == str(tmp_path)


def test_history_is_bounded_and_discovery_deduplicates_local_layout(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, 'history_path', lambda: tmp_path / 'recent.json')
    for index in range(8):
        sources.remember({'path': str(tmp_path / str(index))})
    root = tmp_path / 'RetroArch'; (root / 'playlists').mkdir(parents=True)
    result = sources.discover(adb_runner=lambda *args, **kwargs: '', local_candidates=[{'path': str(p), 'exists': True} for p in [root, root / 'playlists']])
    assert len(result['recent']) == 5
    assert len(sources.read_history()) == 5
    assert len(result['sources']) == 1


def test_usb_connected_without_adb_is_visible_and_local_paths_are_not_probed(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, 'history_path', lambda: tmp_path / 'recent.json')
    sources.remember({'path': str(tmp_path / 'Desktop/lpl')})
    monkeypatch.setattr(sources, 'mtp_sources', lambda: ([], None))
    monkeypatch.setattr(sources.scanner, 'list_adb_devices', lambda **kwargs: [])
    monkeypatch.setattr(sources, 'usb_android_devices', lambda: [{'serial':'usb-device','label':'Moorechip'}])
    monkeypatch.setattr(sources.scanner, 'default_scan_candidates', lambda: [])
    state = sources.discover()
    assert state['recent'][0]['status'] == 'missing'
    assert state['sources'][0]['status'] == 'usb_only'
    assert state['sources'][0]['serial'] == 'usb-device'


def test_connected_mtp_library_appears_once_and_history_survives_disconnect(tmp_path, monkeypatch):
    path = 'mtp://device/00010001/RetroArch'
    monkeypatch.setattr(sources, 'history_path', lambda: tmp_path / 'recent.json')
    sources.remember({'path':path, 'label':'内部共享存储空间'})
    sources.remember({'path':'adb://old/sdcard/RetroArch', 'label':'RG 476H'})
    monkeypatch.setattr(sources.scanner, 'list_adb_devices', lambda **kwargs: [])
    monkeypatch.setattr(sources, 'usb_android_devices', lambda: [])
    monkeypatch.setattr(sources, 'mtp_sources', lambda: ([{'path':path, 'label':'内部共享存储空间', 'transport':'mtp', 'status':'ready'}], None))
    result = sources.discover(local_candidates=[])
    assert [entry['path'] for entry in result['sources']] == [path]
    assert [entry['path'] for entry in result['recent']] == ['adb://old/sdcard/RetroArch']
    assert len(sources.read_history()) == 2, 'Discovery must not delete history'
    monkeypatch.setattr(sources, 'mtp_sources', lambda: ([], None))
    result = sources.discover(local_candidates=[])
    recent = next(entry for entry in result['recent'] if entry['path'] == path)
    assert recent['label'] == '内部共享存储空间'
    assert recent['status'] == 'disconnected'


def test_connected_adb_library_does_not_repeat_in_recent(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, 'history_path', lambda: tmp_path / 'recent.json')
    sources.remember({'path':'adb://online/sdcard/RetroArch/', 'label':'Old label'})
    def adb(args, timeout=10):
        return 'List of devices attached\nonline device model:RG_476H\n' if args == ['devices', '-l'] else '/sdcard/RetroArch\n'
    result = sources.discover(adb_runner=adb)
    assert result['sources'][0]['label'] == 'RG 476H'
    assert result['recent'] == []


def test_mtp_without_existing_playlist_offers_creation(tmp_path,monkeypatch):
    import mtp_runtime as mtp
    monkeypatch.setattr(sources.sys, 'platform', 'darwin')
    monkeypatch.setattr(mtp,'devices',lambda:[{'path':'mtp://device/00010001/','label':'Internal','transport':'mtp'}])
    monkeypatch.setattr(mtp,'scan',lambda path, **_kw:{'root_path':path,'playlists':[]})
    result,error=sources.mtp_sources()
    assert error is None
    assert result[0]['status']=='no_library'
    assert result[0]['path']=='mtp://device/00010001/RetroArch'


def test_macos_mtp_error_surfaces_even_when_usb_vendor_is_unknown(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, 'history_path', lambda: tmp_path / 'recent.json')
    monkeypatch.setattr(sources.sys, 'platform', 'darwin')
    monkeypatch.setattr(sources, 'adb_available', lambda: True)
    monkeypatch.setattr(sources.scanner, 'list_adb_devices', lambda **kwargs: [])
    monkeypatch.setattr(sources, 'usb_android_devices', lambda: [])
    monkeypatch.setattr(sources, 'mtp_sources', lambda: ([], 'MTP open failed'))
    result = sources.discover(local_candidates=[])
    assert result['sources'][0]['status'] == 'usb_only'
    assert result['sources'][0]['serial'] == 'mtp-usb'
    assert result['sources'][0]['error'] == 'MTP open failed'


def test_mtp_sources_skips_failed_storage_and_returns_readable_sibling(monkeypatch):
    import mtp_runtime as mtp
    monkeypatch.setattr(sources.sys, 'platform', 'darwin')
    monkeypatch.setattr(mtp, 'devices', lambda: [
        {'path': 'mtp://device/00010001/', 'label': 'Internal', 'transport': 'mtp'},
        {'path': 'mtp://device/00020001/', 'label': 'SD card', 'transport': 'mtp'},
    ])
    def scan(path, **_kw):
        if '00010001' in path:
            raise RuntimeError('storage locked')
        return {'root_path': path, 'playlists': [{'name': 'PS1.lpl'}]}
    monkeypatch.setattr(mtp, 'scan', scan)
    result, error = sources.mtp_sources()
    assert error is None
    assert len(result) == 1
    assert result[0]['label'] == 'SD card'
    assert result[0]['status'] == 'ready'


def test_windows_discovery_reports_platform_hints_and_no_macos_mtp_error(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, 'history_path', lambda: tmp_path / 'recent.json')
    monkeypatch.setattr(sources.sys, 'platform', 'win32')
    monkeypatch.setattr(sources, 'adb_available', lambda: True)
    monkeypatch.setattr(sources, 'mtp_sources', lambda: ([], None))
    monkeypatch.setattr(sources.scanner, 'list_adb_devices', lambda **kwargs: [])
    monkeypatch.setattr(sources, 'usb_android_devices', lambda: [
        {'serial': 'HA1ABCDE', 'label': 'Lenovo Legion Y700', 'has_adb_interface': False},
        {'serial': 'HA2ABCDE', 'label': 'Lenovo Legion Y700', 'has_adb_interface': True},
    ])
    result = sources.discover(local_candidates=[])
    assert result['platform'] == 'win32'
    assert result['mtp_supported'] is True
    assert [entry['hint'] for entry in result['sources']] == ['file_transfer', 'file_transfer']
    result = sources.discover(local_candidates=[], use_adb=True)
    assert [entry['hint'] for entry in result['sources']] == ['enable_usb_debug', 'adb_driver']
    assert all(entry['error'] is None for entry in result['sources'])


def test_usb_only_deduplicates_adb_serial_case_insensitively(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, 'history_path', lambda: tmp_path / 'recent.json')
    monkeypatch.setattr(sources.sys, 'platform', 'win32')
    monkeypatch.setattr(sources, 'adb_available', lambda: True)
    monkeypatch.setattr(sources, 'mtp_sources', lambda: ([], None))
    monkeypatch.setattr(sources.scanner, 'list_adb_devices', lambda **kwargs: [
        {'serial': 'HA1ABCDE', 'state': 'unauthorized', 'model': 'Lenovo_Y700', 'device': 'y700'}
    ])
    monkeypatch.setattr(sources, 'usb_android_devices', lambda: [
        {'serial': 'ha1abcde', 'label': 'Lenovo Legion Y700', 'has_adb_interface': True}
    ])
    result = sources.discover(local_candidates=[], use_adb=True)
    assert len(result['sources']) == 1
    assert result['sources'][0]['status'] == 'unauthorized'


def test_default_scan_candidates_include_steam_flatpak_and_windows_appdata(tmp_path, monkeypatch):
    monkeypatch.setattr(sources.scanner.Path, 'home', lambda: tmp_path)
    monkeypatch.setenv('APPDATA', str(tmp_path / 'AppData' / 'Roaming'))
    monkeypatch.setenv('ProgramFiles(x86)', str(tmp_path / 'Program Files (x86)'))
    monkeypatch.setenv('ProgramFiles', str(tmp_path / 'Program Files'))
    monkeypatch.setattr(sources.scanner, '_windows_drive_roots', lambda: [tmp_path / 'D'])
    paths = {entry['path'] for entry in sources.scanner.default_scan_candidates()}
    expected = {
        str(tmp_path / 'Library' / 'Application Support' / 'RetroArch'),
        str(tmp_path / 'Library' / 'Application Support' / 'Steam' / 'steamapps' / 'common' / 'RetroArch'),
        str(tmp_path / '.config' / 'retroarch'),
        str(tmp_path / '.var' / 'app' / 'org.libretro.RetroArch' / 'config' / 'retroarch'),
        str(tmp_path / '.local' / 'share' / 'Steam' / 'steamapps' / 'common' / 'RetroArch'),
        str(tmp_path / '.steam' / 'steam' / 'steamapps' / 'common' / 'RetroArch'),
        str(tmp_path / 'AppData' / 'Roaming' / 'RetroArch'),
        str(tmp_path / 'Program Files (x86)' / 'Steam' / 'steamapps' / 'common' / 'RetroArch'),
        str(tmp_path / 'D' / 'SteamLibrary' / 'steamapps' / 'common' / 'RetroArch'),
    }
    assert expected <= paths
