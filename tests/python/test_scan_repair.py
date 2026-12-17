import json
from pathlib import Path

import pytest

import automatic_scan as auto
import content_scan as scan
import mtp_runtime as mtp
import scan_backups
from workbench_library import overview

NES = 'Nintendo - Nintendo Entertainment System'
GBA = 'Nintendo - Game Boy Advance'


@pytest.fixture
def card(tmp_path, monkeypatch):
    monkeypatch.setenv('RETROARCH_ASSISTANT_HOME', str(tmp_path / 'home'))
    root = tmp_path / 'retroarch'
    (root / 'playlists').mkdir(parents=True)
    (root / 'cores').mkdir()
    return root


def collection(root, name, filename, item, **metadata):
    folder = root.parent / 'Roms' / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / filename).write_bytes(b'rom')
    target = root / 'playlists' / (name + '.lpl')
    target.write_text(json.dumps(dict(metadata, items=[item])), encoding='utf-8')
    return target


def preview(root):
    return auto.preview(str(root), [str(root.parent)])


def test_switch_repairs_existing_collections_and_restores_exact_bytes(card):
    core = 'fceumm_libretro_libnx.nro'
    (card / 'cores' / core).touch()
    old = {'label': '手工名称', 'path': 'D:\\Roms\\15-FC\\A.zip#A.nes', 'db_name': '15-FC.lpl',
           'core_path': 'C:/cores/nestopia_libretro.dll', 'crc32': '1234', 'custom': True}
    base = collection(card, '15-FC', 'A.zip', old, sort_mode=1, default_core_path='sdmc:/wrong.nro',
                      scan_content_dir='D:/Roms/15-FC')
    hack = collection(card, '03-FC Hack', 'B.zip', {'path': '/Roms/03-FC Hack/B.zip', 'label': '改版'})
    before = base.read_bytes()
    plan = preview(card)
    public = auto.public_result(plan)
    assert len(public['rows']) == 2 and all(r['added'] == 0 and r['repaired'] == 1 for r in public['rows'])
    assert base.read_bytes() == before and not public['backups']
    result = auto.apply(plan, list(plan['plans']))
    assert result['added'] == 0 and result['repaired'] == 2
    assert result['completion_scope'][str(base)] == [{'index': 0, 'path': 'sdmc:/Roms/15-FC/A.zip#A.nes'}]
    assert set(result['completion_scope']) == {str(base), str(hack)}
    doc = json.loads(base.read_bytes())
    assert doc['sort_mode'] == 1 and doc['default_core_path'] == 'sdmc:/retroarch/cores/' + core
    assert doc['default_core_name'] == 'FCEUmm'
    assert doc['scan_content_dir'] == 'sdmc:/Roms/15-FC'
    assert doc['items'] == [dict(old, path='sdmc:/Roms/15-FC/A.zip#A.nes', db_name=NES+'.lpl',
                                 core_path='DETECT', core_name='DETECT')]
    assert {p['category'] for p in overview(str(card))['playlists']} == {'15-FC', '03-FC Hack'}
    again = preview(card)
    assert all(not p['can_apply'] for p in again['plans'].values())
    assert len(auto.public_result(again)['backups']) == 2
    scan_backups.restore(again, base.name)
    assert base.read_bytes() == before
    hack.write_bytes(b'changed')
    with pytest.raises(ValueError, match='已变化'):
        scan_backups.restore(again, hack.name)


def test_android_mtp_uses_learned_path_keeps_game_override_and_has_recovery(monkeypatch, card):
    root = 'mtp://handheld/00010001/RetroArch'
    storage = 'mtp://handheld/00020001/'
    directory = scan.join(storage, 'Roms', 'GBAhack')
    name = 'GBAhack.lpl'
    target = scan.join(root, 'playlists', name)
    core = '/data/user/0/com.retroarch/cores/mgba_libretro_android.so'
    old = {'path': 'D:/Roms/GBAhack/Game.gba', 'label': '游戏', 'db_name': name, 'core_path': core}
    original = json.dumps({'items':[old], 'default_core_path':core, 'default_core_name':'mGBA'}).encode()
    contents = {target: original}
    tree = {root:['playlists'], scan.join(root,'playlists'):[name], storage:['Roms'],
            scan.join(storage,'Roms'):['GBAhack'], directory:['Game.gba']}
    monkeypatch.setattr(scan, 'folders', lambda path: [{'name':n,'folder':'.' not in n} for n in tree[path]])
    monkeypatch.setattr(auto.switch_runtime, 'is_switch_root', lambda path:False)
    monkeypatch.setattr(mtp, 'read', contents.get)
    monkeypatch.setattr(scan, 'storage_mounts', lambda root:{0x20001:'/storage/AABB-CCDD'})
    def write(path, data, expected):
        assert mtp.digest(contents[path]) == expected
        contents[path] = data
    monkeypatch.setattr(mtp, 'write', write)
    plan = auto.preview(root, [storage])
    result = auto.apply(plan, [target])
    assert result['repaired'] == 1 and not result['added']
    assert json.loads(contents[target])['items'] == [dict(old, path='/storage/AABB-CCDD/Roms/GBAhack/Game.gba',
                                                        db_name=GBA+'.lpl')]
    again = auto.preview(root, [storage])
    assert not again['plans'][target]['can_apply']
    scan_backups.restore(again, name)
    assert contents[target] == original


def test_android_card_never_inserts_host_paths(card):
    name = 'GBA'
    folder = card.parent / 'Roms' / name
    target = collection(card, name, 'A.gba', {'label':'A','path':'/storage/CARD/Roms/GBA/A.gba'})
    (folder / 'B.gba').touch()
    plan = preview(card)
    auto.apply(plan, list(plan['plans']))
    assert [r['path'] for r in json.loads(target.read_bytes())['items']] == [
        '/storage/CARD/Roms/GBA/A.gba','/storage/CARD/Roms/GBA/B.gba']


def test_local_preserves_custom_artwork_and_never_guesses_duplicate_basename(card):
    folder = card.parent / 'Roms' / '15-FC'
    target = collection(card, '15-FC', 'A.nes', {'label':'A','path':'D:/old/A.nes','db_name':'15-FC.lpl'})
    (card / 'thumbnails/15-FC/Named_Boxarts').mkdir(parents=True)
    (card / 'thumbnails/15-FC/Named_Boxarts/A.png').write_bytes(b'user image')
    (folder / 'sub').mkdir()
    (folder / 'sub/A.nes').touch()
    plan = preview(card)
    row = auto.public_result(plan)['rows'][0]
    assert row['uncertain'] == 1 and not plan['plans'][str(target)]['can_apply']
    (folder / 'sub/A.nes').unlink()
    plan = preview(card)
    auto.apply(plan, list(plan['plans']))
    [item] = json.loads(target.read_bytes())['items']
    assert item['path'] == str(folder/'A.nes') and item['db_name'] == target.name


def test_unknown_folder_needs_distinctive_extensions_or_core(card):
    for name, filename in [('我的掌机', 'g.gba'), ('其他','x.zip'), ('15-FC','demo.nes'), ('03-FC Hack','hack.nes')]:
        folder = card.parent/'Roms'/name
        folder.mkdir(parents=True)
        (folder/filename).touch()
    plan = preview(card)
    assert {Path(p).stem for p in plan['plans']} == {'我的掌机','15-FC','03-FC Hack'}
    assert plan['unclassified'][0]['directory'].endswith('其他')
    assert plan['plans'][str(card/'playlists/我的掌机.lpl')]['added'][0]['db_name'] == GBA+'.lpl'


def test_conflicting_playlist_is_not_overwritten(card):
    target = collection(card, '15-FC', 'A.zip', {'label':'A', 'path':'A.zip', 'db_name':GBA+'.lpl'})
    plan = preview(card)
    assert str(target) not in plan['plans'] and plan['unclassified'][0]['kind'] == 'conflict'


def test_scan_scope_feeds_artwork_completion_and_reopens_in_original_category(card, monkeypatch):
    import io
    from types import SimpleNamespace
    from PIL import Image
    from batch_review import prepare_review, apply_review

    (card / 'cores/nestopia_libretro_libnx.nro').touch()
    playlist = collection(card, '15-FC', '边境任务.nes',
                          {'path': 'D:/Roms/15-FC/边境任务.nes', 'label': '边境任务', 'db_name': 'GBA.lpl'})
    # Exercise wrong-platform repair on a platform-exclusive file type.
    plan = preview(card)
    result = auto.apply(plan, list(plan['plans']))
    [entry] = json.loads(playlist.read_bytes())['items']
    assert entry['path'] == '/Roms/15-FC/边境任务.nes' and entry['db_name'] == NES+'.lpl'
    source = card.parent / 'source'
    source.mkdir()
    (source / (NES+'.csv')).write_text('Name EN,Name CN\nFrontier (Japan),边境任务\nFrontier (USA),边境任务\n', encoding='utf-8')
    buf = io.BytesIO()
    Image.new('RGB', (4, 4)).save(buf, format='PNG')
    monkeypatch.setattr('single_artwork.catalog_names', lambda *args: ['Frontier (Japan)'])
    monkeypatch.setattr('requests.Session.get', lambda *a, **kw: SimpleNamespace(status_code=200, content=buf.getvalue()))
    review = prepare_review(str(card/'playlists'), str(card/'thumbnails'), str(source), None,
                            {'write_names':True,'download_thumbnails':True}, lambda *a:None, lambda:False,
                            selection=result['completion_scope'])
    assert review['rows'][0]['artwork'] == 1
    assert not apply_review(review, lambda *a:None, lambda:False)['errors']
    assert (card/'thumbnails'/NES/'Named_Boxarts/边境任务.png').is_file()
    [row] = overview(str(card))['playlists']
    assert row['category'] == '15-FC' and row['locations']['local']['missing'] == 0
    assert not preview(card)['plans'][str(playlist)]['can_apply']


def test_two_sources_cannot_redirect_one_broken_entry(card):
    target = collection(card, 'GBA', 'A.gba', {'path':'D:/Roms/GBA/A.gba','label':'A'})
    other = card.parent / 'Games/GBA'
    other.mkdir(parents=True)
    (other/'A.gba').touch()
    result = preview(card)
    assert str(target) not in result['plans']
    assert result['unclassified'][0]['kind'] == 'conflict'


def test_switch_host_card_path_is_converted_even_while_mounted(card):
    (card / 'cores/mgba_libretro_libnx.nro').touch()
    path = card.parent / 'Roms/GBA/A.gba'
    target = collection(card, 'GBA', 'A.gba', {'path': str(path), 'label':'A'})
    plan = preview(card)['plans'][str(target)]
    assert plan['document']['items'][0]['path'] == '/Roms/GBA/A.gba'
    assert not plan['added']


def test_switch_mtp_uses_card_relative_paths_and_installed_core(monkeypatch, card):
    storage = 'mtp://switch/00010001/'
    root = scan.join(storage, 'retroarch')
    roms = scan.join(storage, 'Roms')
    directory = scan.join(roms, '16-SFC')
    playlist = scan.join(root, 'playlists', '16-SFC.lpl')
    tree = {storage: ['atmosphere', 'switch', 'retroarch', 'Roms'], root:['playlists'],
            scan.join(root, 'playlists'):['16-SFC.lpl'], roms:['16-SFC'], directory:['Demo.sfc']}
    def folders(path):
        return [{'name':n,'folder':'.' not in n} for n in tree[path]]
    monkeypatch.setattr(scan, 'folders', folders)
    monkeypatch.setattr(mtp, 'listing', folders)
    monkeypatch.setattr(mtp, 'stat_file', lambda p: {'folder': False} if p.endswith('snes9x_libretro_libnx.nro') else None)
    contents = {playlist: json.dumps({'items':[{'path':'D:/Roms/16-SFC/Demo.sfc','label':'Demo',
                                               'db_name':'16-SFC.lpl'}]}).encode()}
    monkeypatch.setattr(mtp, 'read', contents.get)
    def write(path, data, expected):
        assert mtp.digest(contents[path]) == expected
        contents[path] = data
    monkeypatch.setattr(mtp, 'write', write)
    plan = auto.preview(root, [storage])
    auto.apply(plan, [playlist])
    doc = json.loads(contents[playlist])
    assert doc['default_core_path'] == '/retroarch/cores/snes9x_libretro_libnx.nro'
    assert doc['items'][0]['path'] == '/Roms/16-SFC/Demo.sfc'
    assert doc['items'][0]['db_name'] == 'Nintendo - Super Nintendo Entertainment System.lpl'
    assert not auto.preview(root,[storage])['plans'][playlist]['can_apply']
