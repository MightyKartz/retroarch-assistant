import copy
import hashlib
import io
import json
from pathlib import Path
import struct
import zipfile

import pytest
import content_scan as scan
import core_catalog


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setenv('RETROARCH_ASSISTANT_HOME', str(tmp_path / 'home'))
    root = tmp_path / 'RetroArch'; (root / 'playlists').mkdir(parents=True)
    games = tmp_path / 'Roms'; games.mkdir()
    core = tmp_path / 'snes9x_libretro.dylib'; core.write_bytes(b'installed')
    config = scan.validate({'root':str(root),'directory':str(games),
        'system':'Nintendo - Super Nintendo Entertainment System', 'core_id':'snes9x',
        'core_path':str(core), 'extensions':'sfc smc zip', 'recursive':True})
    return root, games, config


def test_incremental_import_preserves_overrides_and_refresh(library):
    root, games, config = library
    (games / 'old.sfc').write_bytes(b'old'); (games / 'new.sfc').write_bytes(b'new')
    (games / 'notes.txt').write_text('not a ROM', encoding='utf-8')
    target = root / 'playlists' / (config['system'] + '.lpl')
    old = {'version':'1.5','sort_mode':1,'items':[{'path':str(games/'old.sfc'),'label':'已修中文名',
        'core_path':'special.dylib','core_name':'Special','custom':'keep'}]}
    target.write_text(json.dumps(old,ensure_ascii=False), encoding='utf-8'); before = target.read_bytes()
    plan = scan.preview(config)
    assert [a['label'] for a in plan['added']] == ['new']
    assert plan['document']['items'][0] == old['items'][0]
    assert plan['document']['sort_mode'] == 1
    assert target.read_bytes() == before
    result = scan.apply(plan)
    assert json.loads(target.read_text(encoding='utf-8'))['default_core_path'] == config['core_path']
    assert scan.profiles()[str(root)][0] == config
    again = scan.preview(config)
    assert again['added'] == [] and again['can_apply'] is False


def test_stale_plan_cannot_replace_changed_playlist(library):
    root, games, config = library
    (games / 'new.sfc').touch()
    plan = scan.preview(config)
    Path(plan['target']).write_text('{"items":[]}', encoding='utf-8')
    with pytest.raises(RuntimeError, match='列表已变化'): scan.apply(plan)
    assert Path(plan['target']).read_text(encoding='utf-8') == '{"items":[]}'


def test_arcade_scan_skips_bios_files_without_dat_filter(library):
    root, games, config = library
    config['system'] = 'FBNeo - Arcade Games'
    for name in ('neogeo.zip', 'pgm.zip', 'skns.zip', 'nmk004.zip', 'bioship.zip'):
        (games / name).write_bytes(b'ROM')
    plan = scan.preview(config)
    assert [item['label'] for item in plan['added']] == ['bioship']
    assert all((games / name).exists() for name in ('neogeo.zip', 'pgm.zip', 'skns.zip', 'nmk004.zip'))


def test_disc_entry_filtering_and_m3u_do_not_duplicate_tracks(library):
    root, games, config = library
    for name in ['Game (Disc 1).cue','Game (Disc 1).bin','Game (Disc 2).chd','other.cue','other.bin']:
        (games / name).touch()
    (games / 'Game.m3u').write_text('Game (Disc 1).cue\nGame (Disc 2).chd\n', encoding='utf-8')
    config['extensions'] = 'cue chd m3u'
    target = root / 'playlists' / (config['system']+'.lpl')
    retained = {'path':str(games/'Game (Disc 1).cue'),'label':'已有逐碟记录'}
    target.write_text(json.dumps({'items':[retained]}), encoding='utf-8')
    plan = scan.preview(config)
    assert {row['label'] for row in plan['added']} == {'Game','other'}
    assert plan['document']['items'][0] == retained


def test_dat_names_filter_bios_and_recursion(library):
    root, games, config = library
    sub=games/'sub';sub.mkdir()
    for name in ['good.zip','unknown.zip','bios.zip']: (sub/name).touch()
    dat=games/'arcade.dat'
    dat.write_text('<datafile><game name="good"><description>Game Name</description></game><game name="bios" isbios="yes"/></datafile>', encoding='utf-8')
    config.update(dat_path=str(dat),dat_filter=True)
    plan=scan.preview(config)
    assert [row['label'] for row in plan['added']] == ['Game Name']
    config['recursive']=False
    assert scan.preview(config)['added'] == []


def test_mtp_paths_are_android_paths_and_unavailable_storage_never_deletes(monkeypatch, tmp_path):
    monkeypatch.setenv('RETROARCH_ASSISTANT_HOME', str(tmp_path))
    root='mtp://device/00010001/RetroArch'
    config=scan.validate({'root':root,'directory':'mtp://device/00010001/Roms/SS',
        'android_directory':'/storage/CARD/Roms/SS','system':'Sega - Saturn','core_id':'mednafen_saturn',
        'core_path':'/data/user/0/com.retroarch/cores/mednafen_saturn_libretro_android.so','extensions':'cue chd'})
    monkeypatch.setattr(scan,'folders',lambda path:[{'name':'Game.cue','folder':False}])
    monkeypatch.setattr(scan,'read',lambda path:None)
    plan=scan.preview(config)
    assert plan['added'][0]['path'] == '/storage/CARD/Roms/SS/Game.cue'
    assert plan['document']['scan_content_dir'] == '/storage/CARD/Roms/SS'
    assert '未知' in plan['core_status']
    def unavailable(path): raise RuntimeError('设备读取失败')
    monkeypatch.setattr(scan,'folders',unavailable)
    with pytest.raises(RuntimeError,match='设备读取失败'): scan.preview(config)
    with pytest.raises(ValueError): scan.validate({**config,'android_directory':'/storage/CARD/../other'})
    with pytest.raises(ValueError): scan.validate({**config,'directory':'mtp://other/00010001/Roms'})


def core_archive(elf_class=2, machine=183):
    elf=bytearray(64);elf[:6]=b'\x7fELF'+bytes([elf_class,1]);struct.pack_into('<H',elf,18,machine)
    data=io.BytesIO()
    with zipfile.ZipFile(data,'w') as archive: archive.writestr('gambatte_libretro_android.so',elf)
    return data.getvalue(),bytes(elf)


def test_official_core_download_checks_abi_records_source_and_never_claims_installed(tmp_path,monkeypatch):
    monkeypatch.setenv('RETROARCH_ASSISTANT_HOME',str(tmp_path))
    archive,binary=core_archive()
    urls=[]
    def get(url,on_bytes=None):
        urls.append(url)
        return archive if url.endswith('.zip') else b'supported_extensions = "gb|gbc"\n'
    monkeypatch.setattr(core_catalog,'official_get',get)
    result=core_catalog.download('gambatte','arm64-v8a')
    assert urls[0].startswith(core_catalog.BASE+'arm64-v8a/')
    assert urls[1].startswith('https://raw.githubusercontent.com/libretro/libretro-core-info/')
    assert result['status']=='downloaded' and result['sha256']==hashlib.sha256(binary).hexdigest()
    assert result['extensions']=='gb gbc'
    assert '尚未安装' in result['message']
    bad,_=core_archive(1,40)
    monkeypatch.setattr(core_catalog,'official_get',lambda url,on_bytes=None:bad)
    with pytest.raises(ValueError,match='架构'): core_catalog.download('gambatte','arm64-v8a')
    with pytest.raises(ValueError): core_catalog.download('../../unknown','arm64-v8a')


def test_scan_validation_requires_core_format_and_dat(library):
    root,games,config=library
    for change in [{'core_id':'mgba'}, {'extensions':'sfc,smc'}, {'dat_filter':True}, {'core_path':'missing.dylib'}]:
        with pytest.raises(ValueError):scan.validate({**config,**change})


def test_existing_android_mapping_and_core_are_recovered_without_guessing(monkeypatch):
    old={'items':[{'path':'/storage/ABCD/Roms/SS/Chinese/Game.cue',
                   'core_path':'/data/user/0/com.retroarch/cores/mednafen_saturn_libretro_android.so'}]}
    monkeypatch.setattr(scan,'read',lambda path:json.dumps(old).encode())
    result=scan.hints('mtp://device/00010001/RetroArch','Sega - Saturn','mtp://device/00010001/Roms/SS')
    assert result['android_directory']=='/storage/ABCD/Roms/SS'
    assert result['core_path']==old['items'][0]['core_path']
    old['items'].append({'path':'/storage/OTHER/Roms/SS/Game2.cue'})
    assert scan.hints('mtp://device/00010001/RetroArch','Sega - Saturn','mtp://device/00010001/Roms/SS')['android_directory']==''


def test_cross_storage_launch_path_is_learned_from_saved_mappings(tmp_path,monkeypatch):
    monkeypatch.setenv('RETROARCH_ASSISTANT_HOME',str(tmp_path))
    root='mtp://device/00010001/RetroArch';directory='mtp://device/00020001/Roms/GBA'
    profiles=[{'directory':'mtp://device/00020001/Roms/SS','system':'Sega - Saturn','android_directory':'/storage/4A21-0000/Roms/SS'},
              {'directory':'mtp://device/00020001/Roms/MD','system':'Sega - Mega Drive - Genesis','android_directory':'/storage/4A21-0000/Roms/MD'}]
    monkeypatch.setattr(scan,'read',lambda path:None)
    scan.profiles_path().write_text(json.dumps({root:profiles}),encoding='utf-8')
    assert scan.hints(root,'Nintendo - Game Boy Advance',directory)['android_directory']=='/storage/4A21-0000/Roms/GBA'
    profiles[1]={**profiles[1],'android_directory':'/storage/OTHER/Roms/MD'}
    scan.profiles_path().write_text(json.dumps({root:profiles}),encoding='utf-8')
    assert scan.hints(root,'Nintendo - Game Boy Advance',directory)['android_directory']==''


def test_cross_storage_launch_path_uses_items_only_under_known_mounts(tmp_path,monkeypatch):
    monkeypatch.setenv('RETROARCH_ASSISTANT_HOME',str(tmp_path))
    root='mtp://device/00010001/RetroArch';directory='mtp://device/00020001/Roms/GBA'
    profiles=[{'directory':'mtp://device/00020001/Roms/SS','system':'Sega - Saturn','android_directory':'/storage/4A21-0000/Roms/SS'}]
    scan.profiles_path().write_text(json.dumps({root:profiles}),encoding='utf-8')
    document={'items':[{'path':'/storage/4A21-0000/Roms/GBA/game.gba'}]}
    monkeypatch.setattr(scan,'read',lambda path:json.dumps(document).encode())
    assert scan.hints(root,'Nintendo - Game Boy Advance',directory)['android_directory']=='/storage/4A21-0000/Roms/GBA'
    scan.profiles_path().write_text(json.dumps({root:[]}),encoding='utf-8')
    assert scan.hints(root,'Nintendo - Game Boy Advance',directory)['android_directory']==''


def test_server_applies_only_its_stored_scan_plan_and_rejects_replay(library,monkeypatch):
    import api_content
    from job_manager import JobManager
    from types import SimpleNamespace
    root,games,config=library
    (games/'New.sfc').touch()
    plan=scan.preview(config)
    jobs=JobManager();ident=jobs.create_job();jobs.complete_job(ident,{'can_apply':True})
    jobs.contexts[ident]={'content_plan':plan}
    context=SimpleNamespace(job_manager=jobs)
    output=[]
    monkeypatch.setattr(api_content,'reply',lambda handler,data:output.append(data))
    def immediate(jobs,title,work):
        ident=jobs.create_job();jobs.complete_job(ident,work(ident));return ident
    monkeypatch.setattr(api_content,'background',immediate)
    api_content.apply(None,context,{'preview_job_id':ident,'document':{'items':[]},'target':'untrusted.lpl'})
    assert json.loads(Path(plan['target']).read_text(encoding='utf-8'))['items'][0]['label']=='New'
    with pytest.raises(ValueError,match='已经应用'):api_content.apply(None,context,{'preview_job_id':ident})


def test_custom_playlist_target_preserves_name_and_rejects_path_escape(library):
    root,games,config=library
    config=scan.validate({**config,'playlist_name':'我的 SNES.lpl'})
    (games/'New.sfc').touch()
    plan=scan.preview(config)
    assert Path(plan['target']).name=='我的 SNES.lpl'
    for name in ['../outside.lpl','/outside.lpl','wrong.json']:
        with pytest.raises(ValueError):scan.validate({**config,'playlist_name':name})


def test_card_games_can_update_internal_playlist_without_changing_target(monkeypatch,tmp_path):
    monkeypatch.setenv('RETROARCH_ASSISTANT_HOME',str(tmp_path))
    root='mtp://device/00010001/RetroArch'
    config=scan.validate({'root':root,'directory':'mtp://device/00020001/Roms/SS',
        'android_directory':'/storage/CARD/Roms/SS','system':'Sega - Saturn','core_id':'mednafen_saturn',
        'core_path':'/data/user/0/com.retroarch/cores/mednafen_saturn_libretro_android.so','extensions':'cue'})
    monkeypatch.setattr(scan,'folders',lambda path:[{'name':'Card Game.cue','folder':False}])
    monkeypatch.setattr(scan,'read',lambda path:None)
    plan=scan.preview(config)
    assert '/00010001/RetroArch/playlists/' in plan['target']
    assert plan['added'][0]['path']=='/storage/CARD/Roms/SS/Card Game.cue'
    monkeypatch.setattr(scan,'read',lambda path:json.dumps({'items':[{'path':'/storage/emulated/0/Roms/SS/Other.cue'}]}).encode())
    assert scan.hints(root,'Sega - Saturn',config['directory'])['android_directory']==''
    with pytest.raises(ValueError):scan.validate({**config,'directory':'mtp://another/00020001/Roms/SS'})


def test_core_status_distinguishes_local_file_from_unverified_remote_install(tmp_path, monkeypatch):
    core = tmp_path / 'core.so'
    core.write_bytes(b'file presence is not a core-load verification')
    assert scan.core_status(str(tmp_path), str(core))['state'] == 'available'
    assert '尚未验证' in scan.core_status(str(tmp_path), str(core))['detail']
    assert scan.core_status(str(tmp_path), str(tmp_path / 'missing.so'))['state'] == 'missing'
    assert scan.core_status(str(tmp_path), '')['state'] == 'unconfigured'
    monkeypatch.setattr(scan.mtp, 'read', lambda *a: pytest.fail('Core status must not open USB'))
    assert scan.core_status('mtp://device/00010001/RetroArch', str(core))['state'] == 'unknown'
    assert scan.core_status('mtp://device/00010001/RetroArch', '')['state'] == 'unconfigured'
    for root, path in [(None, ''), ('adb://device', ''), ('/tmp', None)]:
        with pytest.raises(ValueError):
            scan.core_status(root, path)


def test_scan_skips_app_retained_originals(library):
    root, games, config = library
    (games / 'Game.sfc').write_bytes(b'new-bytes')
    retained = games / ('Game.sfc.plcn-old-' + 'ab' * 16)
    retained.mkdir(); (retained / 'game.sfc').write_bytes(b'old-bytes')
    staged = games / ('Work.plcn-' + 'cd' * 16)
    staged.mkdir(); (staged / 'inner.sfc').write_bytes(b'staged')
    # A look-alike directory that is not a retained original still scans.
    legit = games / 'Game.sfc.plcn-old-notes'
    legit.mkdir(); (legit / 'extra.sfc').write_bytes(b'legit')
    names = [entry['path'] for entry in scan.preview(config)['document']['items']]
    assert any(name.endswith('Game.sfc') and '.plcn' not in name for name in names)
    assert not any('.plcn-old-' + 'ab' * 16 in name for name in names)
    assert not any('.plcn-' + 'cd' * 16 in name for name in names)
    assert any('plcn-old-notes' in name for name in names)


@pytest.mark.parametrize('failure', ['connection', 'timeout', '503'])
def test_core_info_retries_transient_failure_once(monkeypatch, failure):
    import requests
    calls = []
    def get(url):
        calls.append(url)
        if len(calls) == 1:
            if failure == 'connection': raise requests.ConnectionError('offline')
            if failure == 'timeout': raise requests.Timeout('timeout')
            response = requests.Response(); response.status_code = 503
            raise requests.HTTPError(response=response)
        return b'supported_extensions = "ccd|chd|cue|toc|m3u|zip"\n'
    monkeypatch.setattr(core_catalog, 'official_get', get)
    result = core_catalog.info('mednafen_saturn')
    assert result['extensions'] == ['ccd', 'chd', 'cue', 'toc', 'm3u', 'zip']
    assert len(calls) == 2 and calls[0] == calls[1] == result['source']


def test_core_info_does_not_retry_permanent_error_or_bad_data(monkeypatch):
    import requests
    calls = []
    def get(url):
        calls.append(url)
        response = requests.Response(); response.status_code = 404
        raise requests.HTTPError(response=response)
    monkeypatch.setattr(core_catalog, 'official_get', get)
    with pytest.raises(requests.HTTPError): core_catalog.info('mednafen_saturn')
    assert len(calls) == 1
    monkeypatch.setattr(core_catalog, 'official_get', lambda url: b'<html>Unavailable</html>')
    with pytest.raises(ValueError, match='缺少支持格式'): core_catalog.info('mednafen_saturn')


def test_arm64_n64_download_uses_official_gles3_artifact_and_preserves_playlist_filename(tmp_path,monkeypatch):
    monkeypatch.setenv('RETROARCH_ASSISTANT_HOME',str(tmp_path))
    _,binary=core_archive()
    data=io.BytesIO()
    with zipfile.ZipFile(data,'w') as archive:archive.writestr('mupen64plus_next_gles3_libretro_android.so',binary)
    urls=[]
    def get(url,on_bytes=None):
        urls.append(url)
        return data.getvalue() if url.endswith('.zip') else b'supported_extensions = "n64|z64|v64"'
    monkeypatch.setattr(core_catalog,'official_get',get)
    result=core_catalog.download('mupen64plus_next','arm64-v8a')
    assert urls[0].endswith('/mupen64plus_next_gles3_libretro_android.so.zip')
    assert result['filename']=='mupen64plus_next_libretro_android.so'
    assert next(tmp_path.rglob(result['filename'])).read_bytes()==binary


def playstation_config(config):
    return {**config, 'system':'Sony - PlayStation', 'playlist_name':'Sony - PlayStation.lpl', 'extensions':'cue chd pbp'}


def test_existing_format_is_reported_as_duplicate_and_replacement_preserves_metadata(library):
    root, games_dir, base = library
    config = playstation_config(base)
    cue = games_dir / 'Game.cue'; cue.touch()
    chd = games_dir / 'Game.chd'; chd.touch()
    target = root / 'playlists' / config['playlist_name']
    existing = {'path':str(cue), 'label':'中文游戏名', 'core_path':'/cores/custom.so', 'core_name':'Custom', 'custom':'keep'}
    target.write_text(json.dumps({'items':[existing]}), encoding='utf-8')
    plan = scan.preview(config)
    assert plan['added'] == []
    assert len(plan['format_duplicates']) == 1
    duplicate = plan['format_duplicates'][0]
    assert duplicate['path'] == str(chd)
    assert duplicate['existing_index'] == 0
    assert duplicate['existing_format'] == 'CUE'
    assert duplicate['new_format'] == 'CHD'
    assert duplicate['replaceable'] is True
    result = scan.apply(plan, replace_paths=[str(chd)])
    assert result['added'] == 0 and result['replaced'] == 1
    updated = json.loads(target.read_text(encoding='utf-8'))['items'][0]
    assert updated['path'] == str(chd)
    assert updated['label'] == '中文游戏名'
    assert updated['core_path'] == '/cores/custom.so'
    assert updated['custom'] == 'keep'


def test_same_scan_multiple_formats_adds_one_and_skips_the_other(library):
    root, games_dir, base = library
    config = playstation_config(base)
    (games_dir / 'Game.cue').touch()
    (games_dir / 'Game.chd').touch()
    (games_dir / 'Other.cue').touch()
    plan = scan.preview(config)
    assert len(plan['added']) == 2
    assert len(plan['format_duplicates']) == 1
    duplicate = plan['format_duplicates'][0]
    assert duplicate['existing_index'] is None
    assert duplicate['replaceable'] is False
    assert {Path(row['path']).suffix for row in plan['added']} == {'.cue', '.chd'}
    assert duplicate['new_format'] in {'CUE', 'CHD'}
    with pytest.raises(ValueError, match='替换条目无效'):
        scan.apply(plan, replace_paths=[duplicate['path']])
