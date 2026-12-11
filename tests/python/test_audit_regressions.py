import csv
import json
from pathlib import Path

import pytest

from batch_review import classify_change, prepare_review
from job_manager import JobManager
from playlist_analysis import analyze_playlist


@pytest.mark.parametrize('system,filename,names', [
    ('Nintendo - Game Boy','Seiken Densetsu (Japan).gb', [
        ('Jinsei Game Densetsu (Japan)','人生游戏传说'),
        ('Seiken Densetsu - Final Fantasy Gaiden (Japan)','圣剑传说')]),
    ('Sony - PlayStation','Testdisc Audit (Japan).cue', [('Mujintou Monogatari (Japan)','无人荒岛')]),
])
def test_unverified_catalog_guesses_cannot_auto_rename_or_download(tmp_path, monkeypatch, system, filename, names):
    source = tmp_path / 'names'; source.mkdir()
    with (source / (system + '.csv')).open('w', encoding='utf-8', newline='') as f:
        writer = csv.writer(f); writer.writerow(['Name EN','Name CN']); writer.writerows(names)
    monkeypatch.setattr('single_artwork.catalog_names', lambda *args: [row[0] for row in names])
    path = tmp_path / 'games.lpl'; path.write_text(json.dumps({'items':[{'path':'/roms/'+filename,'label':Path(filename).stem}]}))
    before = path.read_bytes()
    row = analyze_playlist(str(path), system, str(source), verify_artwork=True)[0]
    verdict = classify_change(row, {'write_names':True,'download_thumbnails':True})
    assert row['identity']['requires_review']
    assert not verdict['rename'] and not verdict['artwork'] and verdict['manual']
    assert path.read_bytes() == before


def test_scoped_analysis_skips_unselected_games_before_matching(tmp_path, monkeypatch):
    system = 'Nintendo - Game Boy'; source = tmp_path / 'names'; source.mkdir()
    (source / (system + '.csv')).write_text('Name EN,Name CN\nGame One,游戏一\nGame Two,游戏二\n', encoding='utf-8')
    lists = tmp_path / 'playlists'; lists.mkdir(); path = lists / (system + '.lpl')
    items = [{'path':'/roms/Game One.gb','label':'Game One'}, {'path':'/roms/Game Two.gb','label':'Game Two'}]
    path.write_text(json.dumps({'items':items}))
    import playlist_analysis
    calls = []
    original = playlist_analysis.build_rom_match_candidates
    def record(path, *args, **kwargs):
        calls.append(path); return original(path, *args, **kwargs)
    monkeypatch.setattr(playlist_analysis,'build_rom_match_candidates',record)
    rows = analyze_playlist(str(path),system,str(source),selected_entries=[{'index':1,'path':items[1]['path']}])
    assert [row['index'] for row in rows] == [1]
    assert not any('Game One' in value for value in calls)
    result = prepare_review(str(lists),'',str(source),None,{'write_names':True,'download_thumbnails':False},
                            lambda *args:None,lambda:False,selection={str(path):[{'index':1,'path':items[1]['path']}]})
    assert result['rows'][0]['analyzed'] == 1
    with pytest.raises(ValueError, match='列表已变化'):
        analyze_playlist(str(path),system,str(source),selected_entries=[{'index':1,'path':'/changed.gb'}])


def test_interrupted_job_is_durable_but_not_active_or_automatically_resumed(tmp_path):
    journal = tmp_path / 'jobs.json'; jobs = JobManager(); jobs.attach_journal(journal)
    ident = jobs.create_job(); jobs.describe(ident,'复制文件',{'kind':'files','directory':'mtp://device/00010001/roms'})
    jobs.update_job(ident,0,524288,'检查目标位置')
    restored = JobManager(); restored.attach_journal(journal)
    job = restored.get_job(ident)
    assert job['status'] == 'failed' and job['interrupted']
    assert job['details']['directory'].endswith('/roms')
    assert not restored.active()
    assert '不会自动重试' in job['error']


def test_zero_change_receipt_and_progress_survive_restart(tmp_path):
    journal = tmp_path / 'jobs.json'; jobs = JobManager(); jobs.attach_journal(journal)
    ident = jobs.create_job(); jobs.describe(ident,'补全分析',{'kind':'completion'})
    jobs.update_job(ident,19,18,'结束')
    assert jobs.get_job(ident)['total'] == 19
    summary = {'games':2,'names':0,'artwork':0,'manual':2}
    jobs.complete_job(ident,{'analysis_summary':summary})
    restarted = JobManager(); restarted.attach_journal(journal)
    assert restarted.get_job(ident)['result']['analysis_summary'] == summary
