"""Local PC packs must stay readable after scanning and artwork completion."""
import io
import json
import struct
from types import SimpleNamespace
import zlib

from PIL import Image
import pytest

import automatic_scan
import batch_review
import lpl_codec
from playlist_manager import PlaylistManager
from retroarch_scanner import scan_retroarch_target
import scan_backups
import workbench_library


@pytest.fixture
def pack(tmp_path, monkeypatch):
    monkeypatch.setenv('RETROARCH_ASSISTANT_HOME', str(tmp_path / 'home'))
    root = tmp_path / 'Pack' / 'RetroArch'
    lists = root / 'data' / '分类'
    lists.mkdir(parents=True)
    (root / 'playlists').mkdir()
    (root / 'retroarch.cfg').write_text(
        '\ufeffplaylist_directory = ":\\data\\分类"\nthumbnails_directory = "./art/covers"\n', encoding='utf-8')
    return root, lists, root / 'art' / 'covers'


def test_pc_scan(pack):
    root, lists, images = pack
    roms = root / '我的收藏' / '任天堂' / '02.红白机'
    roms.mkdir(parents=True)
    (roms / '新游戏.nes').touch()
    bad = lists / 'GBA.lpl'
    bad.write_bytes(b'broken')
    (root / 'GBA').mkdir()
    (root / 'GBA' / 'game.gba').touch()
    existing = lists / '02.红白机.lpl'
    original = {'label': '旧游戏', 'path': str(roms / '失效.zip') + '#game.nes', 'extra': True}
    before = json.dumps({'items': [original]}).encode('utf-8-sig')
    existing.write_bytes(before)
    scan = scan_retroarch_target(str(root.parent))
    assert scan['root_path'] == str(root)
    assert scan['directories']['playlists'] == str(lists)
    assert scan['directories']['thumbnails'] == str(images)
    assert scan['totals'] == {'items': 1, 'playlists': 2}
    plan = automatic_scan.preview(str(root), [str(root), str(root.parent)])
    public = automatic_scan.public_result(plan)
    assert public['rows'][0]['new_paths'] == [str(roms / '新游戏.nes')]
    assert public['missing'] == [{'playlist': existing.name, 'path': original['path']}]
    assert any(row['kind'] == 'invalid' for row in public['unclassified'])
    assert existing.read_bytes() == before
    assert automatic_scan.apply(plan, list(plan['plans']))['added'] == 1
    assert bad.read_bytes() == b'broken'
    assert not list((root / 'playlists').iterdir())
    assert json.loads(existing.read_bytes())['items'][0] == original
    again = automatic_scan.preview(str(root), [str(root)])
    assert not any(row['added'] for row in again['plans'].values())
    scan_backups.restore(again, existing.name)
    assert existing.read_bytes() == before


@pytest.mark.parametrize('legacy', [False, True])
def test_compressed_roundtrip(pack, legacy):
    root, lists, _ = pack
    path = lists / 'PS1.lpl'
    raw = ('Roms/game.cue\r\nGame\r\nDETECT\r\nDETECT\r\nDETECT\r\nPS1.lpl\r\n' if legacy
           else '{"items":[{"path":"Roms/game.cue","label":"Game"}]}').encode()
    parts = [zlib.compress(raw[i:i+16]) for i in range(0, len(raw), 16)]
    encoded = b'#RZIPv\x01#' + struct.pack('<IQ', 16, len(raw)) + b''.join(
        struct.pack('<I', len(part)) + part for part in parts)
    path.write_bytes(encoded)
    assert scan_retroarch_target(str(root))['totals']['items'] == 1
    playlist = PlaylistManager(path)
    playlist.update_label(0, '我的游戏')
    playlist.save()
    updated = PlaylistManager(path)
    assert updated.data.compressed and updated.data.legacy == legacy
    assert updated.items[0]['label'] == '我的游戏'
    with pytest.raises(ValueError):
        lpl_codec.loads(encoded[:-2])


def test_batch_cover_only_preserves_list_and_skips_screenshots(pack, monkeypatch):
    root, lists, images = pack
    source = root / 'translations'
    source.mkdir()
    (source / 'Nintendo - Game Boy Advance.csv').write_text(
        'Name EN,Name CN\nFrontier (Japan),边境任务\n', encoding='utf-8')
    path = lists / '03-GBA.lpl'
    before = 'Roms/Frontier (Japan).gba\n边境任务\nDETECT\nDETECT\nDETECT\n03-GBA.lpl\n'.encode()
    path.write_bytes(before)
    png = io.BytesIO()
    Image.new('RGB', (4, 4)).save(png, format='PNG')
    urls = []
    def download(session, url, **kwargs):
        urls.append(url)
        return SimpleNamespace(status_code=200, content=png.getvalue())
    monkeypatch.setattr('single_artwork.download', lambda *a, **kw: b'<a href="Frontier%20(Japan).png">Game</a>')
    monkeypatch.setattr('requests.Session.get', download)
    def review():
        return batch_review.prepare_review(str(lists), str(images), str(source), None,
            {'write_names': False, 'download_thumbnails': True, 'cover_only': True}, lambda *a: None, lambda: False)
    result = batch_review.apply_review(review(), lambda *a: None, lambda: False)
    assert not result['errors']
    assert result['rows'][0]['covers']['success'] == 1
    assert len(urls) == 1 and '/Named_Boxarts/' in urls[0]
    assert list(images.rglob('*.png')) == [images / '03-GBA' / 'Named_Boxarts' / '边境任务.png']
    assert path.read_bytes() == before
    assert not review()['plans'][0]['changes']
    assert not workbench_library.overview(str(root))['playlists'][0]['pending_entries']
