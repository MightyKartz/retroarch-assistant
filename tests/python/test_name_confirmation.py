import json
from pathlib import Path

import pytest

import game_management as games
from playlist_browser import read_playlist
from playlist_analysis import analyze_playlist
from playlist_transport import apply_playlist
from workbench_library import playlist_overview
from batch_review import classify_change


SYSTEM = 'Sony - PlayStation'


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setenv('RETROARCH_ASSISTANT_HOME', str(tmp_path / 'home'))
    path = tmp_path / (SYSTEM + '.lpl')
    path.write_text(json.dumps({'items': [{'path': '/roms/Game (Japan).cue', 'label': 'Game'}]}))
    return path


def confirm(path, value):
    view = read_playlist(str(path), SYSTEM)
    return games.confirm_name({'playlist': str(path), 'system': SYSTEM, 'expected': view['expected'],
                               'index': 0, 'confirmed': value})


def test_confirmation_persists_without_modifying_playlist_and_can_be_revoked(library):
    original = library.read_bytes()
    assert playlist_overview({'path': str(library), 'system': SYSTEM}, '')['locations']['local']['non_chinese_names'] == 1
    confirm(library, True)
    assert read_playlist(str(library), SYSTEM)['items'][0]['name_confirmed'] is True
    assert playlist_overview({'path': str(library), 'system': SYSTEM}, '')['locations']['local']['non_chinese_names'] == 0
    assert library.read_bytes() == original
    confirm(library, False)
    assert read_playlist(str(library), SYSTEM)['items'][0]['name_confirmed'] is False
    assert playlist_overview({'path': str(library), 'system': SYSTEM}, '')['locations']['local']['non_chinese_names'] == 1
    assert library.read_bytes() == original
    assert not list(library.parent.rglob('*.bak*'))


def test_confirmation_is_bound_to_game_and_current_label(library):
    confirm(library, True)
    data = json.loads(library.read_text())
    data['items'][0]['label'] = 'Different name'
    data['items'].append({'path': '/roms/other.cue', 'label': 'Game'})
    library.write_text(json.dumps(data))
    assert not any(row['name_confirmed'] for row in read_playlist(str(library), SYSTEM)['items'])


def test_confirmation_rejects_stale_or_invalid_request(library):
    with pytest.raises(ValueError, match='列表已变化'):
        games.confirm_name({'playlist': str(library), 'system': SYSTEM, 'expected': 'stale', 'index': 0, 'confirmed': True})
    with pytest.raises(ValueError, match='请选择'):
        confirm(library, 'true')


def test_confirmed_name_is_kept_in_analysis_and_auto_completion(library, tmp_path):
    source = tmp_path / 'names'; source.mkdir()
    (source / (SYSTEM + '.csv')).write_text('Name EN,Name CN\nGame (Japan),游戏\n', encoding='utf-8')
    before = analyze_playlist(str(library), SYSTEM, str(source))
    assert before[0]['new_label'] == '游戏'
    confirm(library, True)
    change = analyze_playlist(str(library), SYSTEM, str(source))[0]
    assert change['name_confirmed'] and change['new_label'] == 'Game'
    verdict = classify_change(change, {'write_names': True, 'download_thumbnails': False})
    assert not verdict['rename'] and not verdict['manual']
    with pytest.raises(ValueError, match='名称已确认保留'):
        apply_playlist(str(library), before, '', options={'write_names': True},
                       progress=lambda *args: None, cancel_check=lambda: False)
    assert json.loads(library.read_text())['items'][0]['label'] == 'Game'


def test_confirming_a_name_does_not_authorize_ambiguous_artwork():
    change = {'original_item_label': '1944', 'new_label': '1944', 'name_confirmed': True,
              'identity': {'requires_review': True}, 'cover_exists': False}
    verdict = classify_change(change, {'write_names': True, 'download_thumbnails': True})
    assert verdict == {'rename': False, 'artwork': False, 'manual': True, 'reasons': ['identity', 'artwork']}
