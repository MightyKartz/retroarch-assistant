import json
import sys
from pathlib import Path

import pytest

import adb_runtime as adb
import automatic_scan as auto
import content_scan as scan
import game_management as games
import library_sources as sources
import m3u_plan
import rom_relocation
import switch_runtime
from disc_inspection import Reader, reference_path

SYSTEM = 'Nintendo - Game Boy Advance'


def make_switch_sd(tmp_path, playlists=True):
    card = tmp_path / 'SWITCHSD'
    root = card / 'retroarch'
    (root / 'playlists').mkdir(parents=True)
    (root / 'cores').mkdir()
    (card / 'atmosphere').mkdir()
    (card / 'bootloader').mkdir()
    (card / 'switch').mkdir()
    (card / 'roms' / 'GBA').mkdir(parents=True)
    core = root / 'cores' / 'mgba_libretro_libnx.nro'
    core.write_bytes(b'nro core')
    if playlists:
        (root / 'playlists' / (SYSTEM + '.lpl')).write_text(json.dumps({'version': '1.5', 'items': []}), encoding='utf-8')
    return card, root, core


def test_switch_root_detection_positive_and_negative(tmp_path):
    card, root, core = make_switch_sd(tmp_path)
    assert switch_runtime.is_switch_root(str(root))

    plain = tmp_path / 'desktop' / 'RetroArch'
    (plain / 'playlists').mkdir(parents=True)
    assert not switch_runtime.is_switch_root(str(plain))

    android = tmp_path / 'ANDROIDSD' / 'RetroArch'
    (android / 'playlists').mkdir(parents=True)
    (tmp_path / 'ANDROIDSD' / 'Android').mkdir()
    assert not switch_runtime.is_switch_root(str(android))

    # Alternative strong evidence: Atmosphere homebrew entry, core, config, or sdmc playlist.
    marker_card = tmp_path / 'MARKERS'
    marker_root = marker_card / 'retroarch'
    marker_root.mkdir(parents=True)
    (marker_card / 'switch').mkdir()
    (marker_card / 'switch' / 'retroarch_switch.nro').write_bytes(b'x')
    assert switch_runtime.is_switch_root(str(marker_root))

    config_card = tmp_path / 'CFG'
    config_root = config_card / 'retroarch'
    config_root.mkdir(parents=True)
    (config_root / 'retroarch.cfg').write_text('libretro_directory = "/retroarch/cores"\n', encoding='utf-8')
    assert switch_runtime.is_switch_root(str(config_root))

    playlist_card = tmp_path / 'LPL'
    playlist_root = playlist_card / 'retroarch'
    (playlist_root / 'playlists').mkdir(parents=True)
    (playlist_root / 'playlists' / 'GBA.lpl').write_text(json.dumps({'items': [{'path': 'sdmc:/roms/GBA/game.gba'}]}), encoding='utf-8')
    assert switch_runtime.is_switch_root(str(playlist_root))


def test_switch_logical_path_prefix_and_round_trip_validation(tmp_path):
    card, root, core = make_switch_sd(tmp_path)
    assert switch_runtime.strip_sdmc('SDMC:/') == '/'
    assert switch_runtime.strip_sdmc('sdmc:/roms/GBA') == '/roms/GBA'
    assert switch_runtime.is_switch_logical_path('/roms/GBA/game.gba')
    assert switch_runtime.is_switch_logical_path('sdmc:/roms/GBA/game.gba')
    assert not switch_runtime.is_switch_logical_path('/roms/../bootloader/payload.bin')
    assert not switch_runtime.is_switch_logical_path('roms/GBA/game.gba')
    assert switch_runtime.playlist_prefix({'items': [{'path': 'sdmc:/roms/GBA/game.gba'}]}) == 'sdmc:/'
    assert switch_runtime.playlist_prefix({'items': [{'path': '/roms/GBA/game.gba'}]}) == '/'

    physical = card / 'roms' / 'GBA' / 'demo.gba'
    assert switch_runtime.to_switch_path(str(root), str(physical)) == '/roms/GBA/demo.gba'
    assert switch_runtime.to_switch_path(str(root), str(physical), prefix='sdmc:/') == 'sdmc:/roms/GBA/demo.gba'
    assert switch_runtime.to_physical_path(str(root), '/roms/GBA/demo.gba') == str(physical.resolve(strict=False))
    assert switch_runtime.to_physical_path(str(root), 'sdmc:/roms/GBA/demo.gba') == str(physical.resolve(strict=False))
    assert switch_runtime.to_physical_path(str(root), str(physical)) == str(physical.resolve(strict=False))
    assert switch_runtime.to_physical_path(str(root), '/roms/../outside.gba') is None
    with pytest.raises(ValueError, match='Switch SD 卡'):
        switch_runtime.to_switch_path(str(root), str(tmp_path / 'outside.gba'))
    assert switch_runtime.find_core_on_sd(str(root), 'mgba') == '/retroarch/cores/mgba_libretro_libnx.nro'
    assert switch_runtime.find_core_on_sd(str(root), 'snes9x') == ''


def test_switch_usb_classification_and_pro_controller_rejection():
    def device(pid, interfaces, name='Nintendo Switch'):
        return {
            'idVendor': 0x057e, 'idProduct': pid, 'bDeviceClass': 0,
            'USB Serial Number': 'SWITCH1', 'USB Product Name': name,
            'IORegistryEntryChildren': [
                {'bInterfaceClass': cls, 'bInterfaceSubClass': sub, 'bInterfaceProtocol': proto, 'USB Interface Name': iname}
                for cls, sub, proto, iname in interfaces
            ],
        }

    mtp_device = adb._classify_darwin_usb_devices([device(0x2000, [(0x06, 0x01, 0x01, 'MTP')])])
    assert len(mtp_device) == 1
    assert mtp_device[0]['device_kind'] == 'switch'
    assert mtp_device[0]['has_mtp_interface'] is True
    assert mtp_device[0]['has_adb_interface'] is False

    controller = device(0x2009, [(0x03, 0x01, 0x01, 'Pro Controller')], 'Pro Controller')
    assert adb._classify_darwin_usb_devices([controller]) == []

    windows = adb._classify_windows_pnp_devices([
        {'instance_id': r'SWD\WPDBUSENUM\_??_USB#VID_057E&PID_2000#SWITCH1#{abcdef}', 'name': 'Nintendo Switch'}
    ], [])
    assert len(windows) == 1 and windows[0]['device_kind'] == 'switch'


@pytest.mark.skipif(sys.platform == 'win32', reason='sysfs interface names contain colons')
def test_switch_linux_sysfs_classification(tmp_path):
    def write(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    write(tmp_path / '1-4/idVendor', '057e\n')
    write(tmp_path / '1-4/idProduct', '2000\n')
    write(tmp_path / '1-4/serial', 'SWITCH1\n')
    write(tmp_path / '1-4/product', 'Nintendo Switch\n')
    write(tmp_path / '1-4/1-4:1.0/bInterfaceClass', '06\n')
    write(tmp_path / '1-4/1-4:1.0/bInterfaceSubClass', '01\n')
    write(tmp_path / '1-4/1-4:1.0/bInterfaceProtocol', '01\n')
    found = adb._classify_linux_sysfs_devices(tmp_path)
    assert len(found) == 1 and found[0]['device_kind'] == 'switch'


def test_discovery_detects_mounted_switch_and_suppresses_usb_duplicate(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, 'history_path', lambda: tmp_path / 'recent.json')
    card, root, core = make_switch_sd(tmp_path)
    monkeypatch.setattr(sources.scanner, 'list_adb_devices', lambda **kwargs: [])
    monkeypatch.setattr(sources, 'mtp_sources', lambda: ([], None))
    monkeypatch.setattr(sources, 'usb_android_devices', lambda: [
        {'serial': 'SWITCH1', 'label': 'Nintendo Switch', 'device_kind': 'switch', 'has_adb_interface': False}
    ])
    result = sources.discover(local_candidates=[{'path': str(root), 'exists': True}])
    switch_rows = [row for row in result['sources'] if row.get('device_kind') == 'switch']
    assert len(switch_rows) == 1
    assert switch_rows[0]['transport'] == 'local'
    assert switch_rows[0]['status'] == 'ready'
    assert switch_rows[0]['sd_root'] == str(card.resolve(strict=False))

    # A fresh Atmosphere card without playlists is still openable, and without a
    # mounted card the raw USB device is shown with Hekate/DBI guidance.
    (root / 'playlists' / (SYSTEM + '.lpl')).unlink()
    result = sources.discover(local_candidates=[{'path': str(root), 'exists': True}])
    row = next(row for row in result['sources'] if row.get('device_kind') == 'switch')
    assert row['status'] == 'no_library'

    usb_only = sources.discover(local_candidates=[])
    assert usb_only['sources'][0]['hint'] == 'switch_ums'
    assert usb_only['sources'][0]['device_kind'] == 'switch'


def switch_scan_config(root, card, core):
    return scan.validate({'root': str(root), 'directory': str(card / 'roms' / 'GBA'),
        'system': SYSTEM, 'core_id': 'mgba', 'core_path': str(core), 'extensions': 'gba', 'recursive': True})


def test_content_scan_switch_writes_logical_paths_and_validates_core(tmp_path, monkeypatch):
    monkeypatch.setenv('RETROARCH_ASSISTANT_HOME', str(tmp_path / 'home'))
    card, root, core = make_switch_sd(tmp_path)
    (card / 'roms' / 'GBA' / 'demo.gba').write_bytes(b'game')
    config = switch_scan_config(root, card, core)
    assert config['android_directory'] == '/roms/GBA'
    assert config['core_path'] == '/retroarch/cores/mgba_libretro_libnx.nro'

    setup = scan.setup(str(root))
    assert setup['switch'] is True and setup['android'] is False
    assert setup['browse_root'] == str(card.resolve(strict=False))
    assert setup['core_suffix'] == '_libnx.nro'

    plan = scan.preview(config)
    assert plan['added'][0]['path'] == '/roms/GBA/demo.gba'
    assert plan['document']['scan_content_dir'] == '/roms/GBA'
    assert plan['document']['default_core_path'] == '/retroarch/cores/mgba_libretro_libnx.nro'
    assert not str(card) in plan['added'][0]['path']

    hints = scan.hints(str(root), SYSTEM, str(card / 'roms' / 'GBA'))
    assert hints['android_directory'] == '/roms/GBA'
    assert hints['core_path'] == '/retroarch/cores/mgba_libretro_libnx.nro'
    assert scan.core_status(str(root), '/retroarch/cores/mgba_libretro_libnx.nro')['state'] == 'available'
    assert scan.core_status(str(root), 'sdmc:/retroarch/cores/mgba_libretro_libnx.nro')['state'] == 'available'
    assert scan.core_status(str(root), '/retroarch/cores/missing_libretro_libnx.nro')['state'] == 'missing'
    assert scan.core_status(str(root), str(tmp_path / 'host-core'))['state'] == 'missing'

    logical = scan.validate({'root': str(root), 'directory': str(card / 'roms' / 'GBA'),
        'system': SYSTEM, 'core_id': 'mgba', 'core_path': '/retroarch/cores/mgba_libretro_libnx.nro', 'extensions': 'gba'})
    assert logical['core_path'] == '/retroarch/cores/mgba_libretro_libnx.nro'
    with pytest.raises(ValueError, match='不存在'):
        scan.validate({'root': str(root), 'directory': str(card / 'roms' / 'GBA'),
            'system': SYSTEM, 'core_id': 'mgba', 'core_path': '/retroarch/cores/mgba_libretro_libnx_missing.nro', 'extensions': 'gba'})
    with pytest.raises(ValueError):
        scan.validate({'root': str(root), 'directory': str(tmp_path), 'system': SYSTEM,
            'core_id': 'mgba', 'core_path': '/retroarch/cores/mgba_libretro_libnx.nro', 'extensions': 'gba'})


def test_content_scan_switch_preserves_sdmc_prefix(tmp_path):
    card, root, core = make_switch_sd(tmp_path)
    document = {'items': [{'path': 'sdmc:/roms/GBA/old.gba'}], 'default_core_path': 'sdmc:/retroarch/cores/mgba_libretro_libnx.nro'}
    (root / 'playlists' / (SYSTEM + '.lpl')).write_text(json.dumps(document), encoding='utf-8')
    (card / 'roms' / 'GBA' / 'new.gba').write_bytes(b'game')
    config = switch_scan_config(root, card, core)
    plan = scan.preview(config)
    assert plan['added'][0]['path'] == 'sdmc:/roms/GBA/new.gba'
    assert plan['document']['scan_content_dir'] == 'sdmc:/roms/GBA'


def test_automatic_scan_switch_skips_system_dirs_and_detects_core(tmp_path, monkeypatch):
    monkeypatch.setenv('RETROARCH_ASSISTANT_HOME', str(tmp_path / 'home'))
    card, root, core = make_switch_sd(tmp_path, playlists=False)
    (card / 'roms' / 'GBA' / 'demo.gba').write_bytes(b'game')
    result = auto.preview(str(root), [str(card)])
    assert not result['unclassified']
    assert len(result['plans']) == 1
    plan = next(iter(result['plans'].values()))
    assert plan['config']['system'] == SYSTEM
    assert plan['added'][0]['path'] == '/roms/GBA/demo.gba'
    assert plan['document']['default_core_path'] == '/retroarch/cores/mgba_libretro_libnx.nro'
    assert 'cores' not in str(result['unclassified'])
    # The Switch homebrew/system folder named "switch" is silently skipped rather
    # than reported as unsupported Nintendo Switch game content.
    assert all('Nintendo Switch' not in row.get('label', '') for row in result['unclassified'])
    local_result = {'plans': {'t': {'config': {'root': str(root), 'core_id': 'mgba', 'suggested': True}}}}
    assert auto.stage_cores(local_result, ['t'], lambda *a: None, None) == []


def test_game_import_writes_switch_logical_playlist_paths_and_details_locates_rom(tmp_path, monkeypatch):
    monkeypatch.setenv('RETROARCH_ASSISTANT_HOME', str(tmp_path / 'home'))
    card, root, core = make_switch_sd(tmp_path, playlists=False)
    source = tmp_path / 'pc-source'
    source.mkdir()
    (source / 'demo.gba').write_bytes(b'game')
    destination = card / 'roms' / 'GBA'
    config = games.validate_import({'root': str(root), 'destination': str(destination), 'system': SYSTEM, 'sources': [str(source)]})
    assert config['android_directory'] == '/roms/GBA'
    assert config['mapping_state'] == 'matched'
    plan = games.import_preview(config)
    assert plan['added'][0]['path'] == '/roms/GBA/demo.gba'
    result = games.apply(plan)
    assert result['copied'] == 1
    playlist = Path(config['playlist'])
    data = json.loads(playlist.read_text(encoding='utf-8'))
    assert data['items'][0]['path'] == '/roms/GBA/demo.gba'

    detail = games.details({'playlist': str(playlist), 'index': 0, 'expected': games.mtp.digest(playlist.read_bytes()), 'system': SYSTEM})
    assert detail['file_status'] == 'present'
    assert Path(detail['file_path']) == (destination / 'demo.gba').resolve()

    # Existing sdmc playlist entries resolve to the same physical file.
    data['items'][0]['path'] = 'sdmc:/roms/GBA/demo.gba'
    playlist.write_text(json.dumps(data), encoding='utf-8')
    detail = games.details({'playlist': str(playlist), 'index': 0, 'expected': games.mtp.digest(playlist.read_bytes()), 'system': SYSTEM})
    assert detail['file_status'] == 'present'


def test_switch_disc_reader_m3u_core_and_relocation_logical_paths(tmp_path, monkeypatch):
    card, root, core = make_switch_sd(tmp_path)
    rom = card / 'roms' / 'GBA' / 'demo.gba'
    rom.write_bytes(b'game')
    playlist = root / 'playlists' / 'GBA.lpl'
    playlist.write_text(json.dumps({'items': [{'path': '/roms/GBA/demo.gba'}]}), encoding='utf-8')
    reader = Reader(str(playlist))
    assert reader.switch_root == str(root.resolve(strict=False))
    assert reader.locate('/roms/GBA/demo.gba') == str(rom.resolve(strict=False))
    assert reader.locate('sdmc:/roms/GBA/demo.gba') == str(rom.resolve(strict=False))
    assert reference_path(str(playlist), 'sdmc:/roms/GBA/demo.gba') == 'sdmc:/roms/GBA/demo.gba'

    monkeypatch.setattr(m3u_plan.core_catalog, 'info', lambda core: {'extensions': ['cue', 'chd'], 'source': 'test'})
    support = m3u_plan.core_support('/retroarch/cores/pcsx_rearmed_libretro_libnx.nro')
    assert support['id'] == 'pcsx_rearmed'

    fake = type('SwitchReader', (), {'switch_root': str(root), 'remote': False})()
    assert rom_relocation.logical_directory(fake, str(card / 'roms' / 'PS1')) == '/roms/PS1'
    assert rom_relocation.re.fullmatch(r'[a-z0-9_]+_libretro(?:(?:_android)?\.so|_libnx\.nro|\.(?:dll|dylib))',
                                       'pcsx_rearmed_libretro_libnx.nro')


def test_mtp_switch_scan_and_path_mapping(monkeypatch):
    import mtp_runtime as mtp
    storage = 'mtp://sw/00010001/'
    root = 'mtp://sw/00010001/retroarch'
    listings = {
        storage: [
            {'name': 'atmosphere', 'folder': True}, {'name': 'bootloader', 'folder': True},
            {'name': 'retroarch', 'folder': True},
        ],
        root: [{'name': 'cores', 'folder': True}, {'name': 'playlists', 'folder': True}],
        mtp.join(root, 'playlists'): [],
    }
    monkeypatch.setattr(mtp, 'listing', lambda path: listings.get(path, []))
    monkeypatch.setattr(mtp, 'read_playlist_summary', lambda path: {'name': path.rsplit('/', 1)[-1], 'item_count': 0})
    result = mtp.scan(storage)
    assert result['device_kind'] == 'switch'
    assert result['root_path'] == root

    assert switch_runtime.sd_root(root) == storage
    logical = switch_runtime.to_switch_path(root, 'mtp://sw/00010001/roms/GBA/demo.gba')
    assert logical == '/roms/GBA/demo.gba'
    physical = switch_runtime.to_physical_path(root, 'sdmc:/roms/GBA/demo.gba')
    assert physical == 'mtp://sw/00010001/roms/GBA/demo.gba'
    with pytest.raises(ValueError):
        switch_runtime.to_switch_path(root, 'mtp://other/00010001/roms/GBA/demo.gba')


def test_mtp_switch_validate_and_core_status(monkeypatch):
    import mtp_runtime as mtp
    storage = 'mtp://sw/00010001/'
    root = 'mtp://sw/00010001/retroarch'
    directory = 'mtp://sw/00010001/roms/GBA'
    listings = {
        storage: [{'name': 'atmosphere', 'folder': True}, {'name': 'bootloader', 'folder': True}],
    }
    monkeypatch.setattr(mtp, 'listing', lambda path: listings.get(path, []))
    monkeypatch.setattr(mtp, 'stat_file', lambda path: {'folder': False, 'size': 10} if path.endswith('mgba_libretro_libnx.nro') else None)
    config = scan.validate({'root': root, 'directory': directory, 'system': SYSTEM, 'core_id': 'mgba',
        'core_path': '/retroarch/cores/mgba_libretro_libnx.nro', 'extensions': 'gba'})
    assert config['android_directory'] == '/roms/GBA'
    assert config['core_path'] == '/retroarch/cores/mgba_libretro_libnx.nro'
    assert scan.core_status(root, 'sdmc:/retroarch/cores/mgba_libretro_libnx.nro')['state'] == 'available'
    assert scan.core_status(root, '/retroarch/cores/missing_libretro_libnx.nro')['state'] == 'missing'


def test_mtp_switch_device_kind_propagates_to_library_sources(monkeypatch):
    import mtp_runtime as mtp
    monkeypatch.setattr(sources.sys, 'platform', 'darwin')
    root = 'mtp://sw/00010001/retroarch'
    monkeypatch.setattr(mtp, 'devices', lambda: [{'path': 'mtp://sw/00010001/', 'label': 'Switch SD', 'transport': 'mtp'}])
    monkeypatch.setattr(mtp, 'scan', lambda path, **_kw: {'root_path': root, 'playlists': [{'name': 'GBA.lpl'}], 'device_kind': 'switch'})
    result, error = sources.mtp_sources()
    assert error is None
    assert result[0]['device_kind'] == 'switch'
    assert result[0]['status'] == 'ready'


def test_mtp_switch_reader_detects_lazily_only_for_switch_logical_paths(monkeypatch):
    import mtp_runtime as mtp
    playlist = 'mtp://sw/00010001/RetroArch/playlists/PS1.lpl'
    storage = 'mtp://sw/00010001/'
    calls = []

    def listing(path):
        calls.append(path)
        if path == storage:
            return [{'name': 'atmosphere', 'folder': True}, {'name': 'bootloader', 'folder': True}]
        return []
    monkeypatch.setattr(mtp, 'listing', listing)

    android_reader = Reader(playlist)
    assert android_reader.locate('/storage/CARD/roms/PS1/game.chd') is None
    assert calls == []

    reader = Reader(playlist)
    assert reader.locate('/roms/PS1/game.chd') == 'mtp://sw/00010001/roms/PS1/game.chd'
    assert reader.switch_root == 'mtp://sw/00010001/RetroArch'
    assert calls and calls[0] == storage


def test_chd_reference_rewrite_treats_sdmc_as_absolute_switch_path():
    import chd_references
    owner = '/card/roms/PS1/game.m3u'
    original = 'sdmc:/roms/PS1/old.chd'
    checked = {
        'references': [{'owner': owner, 'kind': 'm3u', 'target': 'old-physical', 'value': original, 'line': 1}],
        'documents': {owner: {'kind': 'm3u', 'raw': (original + '\n').encode(), 'document': [original]}},
    }
    writes, references, cores = chd_references.edits(checked, {
        'old-physical': {'logical': '/roms/PS1/new.chd', 'target': '/card/roms/PS1/new.chd', 'member': None}
    })
    assert writes[0]['content'].decode().strip() == '/roms/PS1/new.chd'
    assert references[0]['target'] == '/card/roms/PS1/new.chd'
