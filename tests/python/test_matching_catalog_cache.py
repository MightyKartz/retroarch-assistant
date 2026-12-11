"""Candidate reuse must preserve catalog order and observe catalog updates."""
import sqlite3

import pytest

from database import DatabaseManager
from data_pack import open_database


def test_system_normalization_preserves_timestamp_scope_after_updates(tmp_path):
    db = DatabaseManager(str(tmp_path / 'catalog.db'))
    try:
        conn = db.get_connection()
        conn.executemany('INSERT INTO translations(english_name, chinese_name, system) VALUES(?, ?, ?)',
                         [('Frontier', '掌机版', 'Nintendo - Game Boy (20240830-122750) (35)'),
                          ('Frontier', '高级版', 'Nintendo - Game Boy Advance')])
        for _ in range(2):
            assert db.search_by_english('Frontier', 'Nintendo - Game Boy') == '掌机版'
            assert db.fuzzy_search_by_english('Frontier', system='Nintendo - Game Boy Advance') == '高级版'
        conn.execute("UPDATE translations SET chinese_name='修订版' WHERE system LIKE '%(20240830%'")
        assert db.fuzzy_search_by_english('Frontier', system='Nintendo - Game Boy') == '修订版'
    finally:
        db.close()


@pytest.mark.parametrize('chinese', [False, True])
def test_fuzzy_candidates_are_reused_and_local_writes_are_visible(tmp_path, chinese):
    db = DatabaseManager(str(tmp_path / 'catalog.db'))
    try:
        conn = db.get_connection()
        conn.execute("INSERT INTO translations(english_name, chinese_name, system) VALUES('Frontier', '边境任务', 'NES')")
        conn.commit()
        statements = []
        conn.set_trace_callback(statements.append)
        search = db.fuzzy_search_by_chinese if chinese else db.fuzzy_search_by_english
        query = '边境任务' if chinese else 'Frontier'
        expected = ('边境任务', 'Frontier') if chinese else '边境任务'
        assert search(query, system='NES') == expected
        assert search(query, system='NES') == expected
        catalog_reads = [sql for sql in statements if sql.startswith(
            'SELECT chinese_name FROM translations WHERE system_base' if chinese
            else 'SELECT english_name, chinese_name FROM translations WHERE system_base')]
        assert len(catalog_reads) == 1
        # The same connection may be edited without committing yet.
        conn.execute("UPDATE translations SET english_name='Frontier II', chinese_name='边境任务2'")
        assert search('边境任务2' if chinese else 'Frontier II', system='NES') == (
            ('边境任务2', 'Frontier II') if chinese else '边境任务2')
    finally:
        db.close()


def test_fuzzy_cache_observes_other_connection_commits(tmp_path):
    path = tmp_path / 'catalog.db'
    db = DatabaseManager(str(path))
    try:
        # An empty cached catalog must also be invalidated.
        assert db.fuzzy_search_by_english('Frontier', system='NES') is None
        with sqlite3.connect(path) as writer:
            writer.execute("INSERT INTO translations(english_name, chinese_name, system) VALUES('Frontier', '边境任务', 'NES')")
        assert db.fuzzy_search_by_english('Frontier', system='NES') == '边境任务'
    finally:
        db.close()


def test_fuzzy_cache_discards_rolled_back_transaction_view(tmp_path):
    db = DatabaseManager(str(tmp_path / 'catalog.db'))
    try:
        conn = db.get_connection()
        conn.execute("INSERT INTO translations(english_name, chinese_name, system) VALUES('Frontier', '旧名称', 'NES')")
        conn.commit()
        assert db.fuzzy_search_by_english('Frontier', system='NES') == '旧名称'
        conn.execute("UPDATE translations SET chinese_name='未提交名称'")
        assert db.fuzzy_search_by_english('Frontier', system='NES') == '未提交名称'
        conn.rollback()
        assert db.fuzzy_search_by_english('Frontier', system='NES') == '旧名称'
    finally:
        db.close()


def test_fuzzy_cache_preserves_first_normalized_release_and_system_scope(tmp_path):
    db = DatabaseManager(str(tmp_path / 'catalog.db'))
    try:
        db.get_connection().executemany(
            'INSERT INTO translations(english_name, chinese_name, system) VALUES(?, ?, ?)',
            [('Frontier (USA)', '美版', 'NES'), ('Frontier (Japan)', '日版', 'NES'),
             ('Frontier', '另一个平台', 'SNES')])
        for _ in range(2):
            assert db.fuzzy_search_by_english('Frontier', system='NES') == '美版'
            assert db.fuzzy_search_by_english('Frontier', system='SNES') == '另一个平台'
            assert db.fuzzy_search_by_english('Frontier', threshold=101, system='NES') is None
    finally:
        db.close()


def test_fuzzy_cache_rebuilds_on_import_and_keeps_other_source_snapshot(tmp_path):
    source = tmp_path / 'source'
    source.mkdir()
    csv = source / 'NES.csv'
    csv.write_text('Name EN,Name CN\nFrontier,旧名称\n', encoding='utf-8')
    first = open_database(source)
    second = None
    try:
        assert first.fuzzy_search_by_english('Frontier', system='NES') == '旧名称'
        csv.write_text('Name EN,Name CN\nFrontier,新名称\n', encoding='utf-8')
        second = open_database(source)
        assert second.fuzzy_search_by_english('Frontier', system='NES') == '新名称'
        assert first.fuzzy_search_by_english('Frontier', system='NES') == '旧名称'
        first.import_csvs(source)
        assert first.fuzzy_search_by_english('Frontier', system='NES') == '新名称'
    finally:
        first.close()
        if second is not None:
            second.close()
