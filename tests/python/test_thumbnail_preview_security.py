"""The thumbnail preview endpoint must not read arbitrary local files.

R5 confirmed it could return a PNG from ~/Desktop. Previews only ever come from
library artwork, staged previews or the app's own caches, so anything else has
to be refused without revealing whether the path exists.
"""
import threading
from http.server import ThreadingHTTPServer

import pytest
import requests
from PIL import Image

import app_paths
import server


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setattr(server, 'job_manager', server.JobManager())
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.ConfigHandler)
    httpd.instance_id = 'test-instance'
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{httpd.server_port}'
    finally:
        httpd.shutdown(); httpd.server_close(); thread.join(3)


@pytest.fixture
def session(service):
    with requests.Session() as client:
        client.trust_env = False
        client.get(service, timeout=3).raise_for_status()
        yield client


def write_png(path, color='red'):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', (8, 8), color).save(path)
    return path


def test_preview_serves_files_inside_an_allowed_root(session, service):
    inside = write_png(app_paths.cache_dir() / 'allowed.png')
    response = session.get(service + '/api/thumbnail/preview', params={'path': str(inside)}, timeout=3)
    assert response.status_code == 200
    assert response.headers['Cache-Control'] == 'no-store'


def test_preview_refuses_a_file_outside_every_allowed_root(session, service, tmp_path):
    outside = write_png(tmp_path / 'secret.png', 'blue')
    response = session.get(service + '/api/thumbnail/preview', params={'path': str(outside)}, timeout=3)
    assert response.status_code == 404
    assert outside.read_bytes() not in response.content


def test_versioned_library_image_is_private_and_new_read_gets_updated_bytes(session, service):
    inside = write_png(app_paths.cache_dir() / 'versioned.png', 'red')
    first = session.get(service + '/api/thumbnail/preview', params={'path': str(inside), 'v': 'read-first'}, timeout=3)
    assert first.headers['Cache-Control'] == 'private, max-age=86400'
    assert first.headers['Vary'] == 'Cookie'
    write_png(inside, 'blue')
    second = session.get(service + '/api/thumbnail/preview', params={'path': str(inside), 'v': 'read-second'}, timeout=3)
    assert second.content != first.content
    edit = session.get(service + '/api/thumbnail/preview', params={'path': str(inside), 'v': 'after-edit'}, timeout=3)
    assert edit.headers['Cache-Control'] == 'no-store'


def test_preview_refuses_a_symlink_that_escapes_an_allowed_root(session, service, tmp_path):
    outside = write_png(tmp_path / 'secret.png', 'green')
    link = app_paths.cache_dir() / 'escape.png'
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(outside)
    response = session.get(service + '/api/thumbnail/preview', params={'path': str(link)}, timeout=3)
    assert response.status_code == 404


def test_preview_refuses_traversal_out_of_an_allowed_root(session, service, tmp_path):
    write_png(tmp_path / 'secret.png', 'yellow')
    traversed = str(app_paths.cache_dir() / '..' / '..' / tmp_path.name / 'secret.png')
    response = session.get(service + '/api/thumbnail/preview', params={'path': traversed}, timeout=3)
    assert response.status_code == 404


def test_preview_still_rejects_non_image_extensions(session, service):
    text = app_paths.cache_dir() / 'notes.txt'
    text.parent.mkdir(parents=True, exist_ok=True)
    text.write_text('not an image')
    assert session.get(service + '/api/thumbnail/preview', params={'path': str(text)}, timeout=3).status_code == 415


def test_remote_preview_disk_cache_hits_and_invalidates(session, service, monkeypatch):
    import io
    import api_artwork
    import mtp_runtime

    def make_png(color):
        buf = io.BytesIO()
        Image.new('RGB', (4, 4), color).save(buf, format='PNG')
        return buf.getvalue()

    red, blue = make_png('red'), make_png('blue')
    uri = 'mtp://device/00010001/RetroArch/thumbnails/GBA/Named_Boxarts/Game.png'
    current = [red]
    reads = []
    monkeypatch.setattr(mtp_runtime, 'read', lambda target, **_kw: reads.append(target) or current[0])

    api_artwork.invalidate_preview_cache([uri])
    v1 = api_artwork.preview_version('abc123')
    r1 = session.get(service + '/api/thumbnail/preview', params={'path': uri, 'v': v1}, timeout=3)
    assert r1.status_code == 200 and r1.content == red and len(reads) == 1

    # Clear RAM cache only: disk thumb_cache should serve without touching MTP.
    with api_artwork._PREVIEW_CACHE_LOCK:
        api_artwork._PREVIEW_CACHE.clear()
        api_artwork._PREVIEW_CACHE_BYTES = 0
    r2 = session.get(service + '/api/thumbnail/preview', params={'path': uri, 'v': v1}, timeout=3)
    assert r2.status_code == 200 and r2.content == red and len(reads) == 1

    # Invalidating removes both RAM and disk cache and bumps preview_version.
    current[0] = blue
    api_artwork.invalidate_preview_cache([uri])
    v2 = api_artwork.preview_version('abc123')
    assert v2 != v1
    r3 = session.get(service + '/api/thumbnail/preview', params={'path': uri, 'v': v2}, timeout=3)
    assert r3.status_code == 200 and r3.content == blue and len(reads) == 2

    # Full invalidation (None) also removes disk cache files.
    current[0] = red
    api_artwork.invalidate_preview_cache(None)
    v3 = api_artwork.preview_version('abc123')
    assert v3 != v2
    assert not list((app_paths.cache_dir() / 'thumb_cache').glob('*.bin'))
    r4 = session.get(service + '/api/thumbnail/preview', params={'path': uri, 'v': v3}, timeout=3)
    assert r4.status_code == 200 and r4.content == red and len(reads) == 3


def test_artwork_apply_invalidates_target_and_images_on_disk(session, service, monkeypatch):
    import io
    import time
    import api_artwork
    import mtp_runtime
    import single_artwork

    def make_png(color):
        buf = io.BytesIO()
        Image.new('RGB', (4, 4), color).save(buf, format='PNG')
        return buf.getvalue()

    red, blue = make_png('red'), make_png('blue')
    primary = 'mtp://device/00010001/RetroArch/thumbnails/GBA/Named_Boxarts/Hero.png'
    alias = 'mtp://device/00010001/RetroArch/thumbnails/GBA/Named_Boxarts/hero.png'
    current = {primary: red, alias: red}
    monkeypatch.setattr(mtp_runtime, 'read', lambda target, **_kw: current.get(target))

    api_artwork.invalidate_preview_cache([primary, alias])
    v1 = api_artwork.preview_version('hero')
    assert session.get(service + '/api/thumbnail/preview', params={'path': primary, 'v': v1}, timeout=3).content == red
    assert session.get(service + '/api/thumbnail/preview', params={'path': alias, 'v': v1}, timeout=3).content == red

    def fake_apply(_token):
        current[primary] = blue
        current[alias] = blue
        return {'target': primary, 'images': [{'kind': 'Named_Boxarts', 'target': primary}], 'invalidated_paths': [primary, alias]}

    monkeypatch.setattr(single_artwork, 'apply', fake_apply)
    resp = session.post(service + '/api/artwork/apply', json={'token': 'a' * 32}, timeout=3)
    assert resp.status_code == 200
    job_id = resp.json()['job_id']
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        job = server.job_manager.get_job(job_id)
        if job and job['status'] in ('completed', 'failed'):
            break
        time.sleep(0.02)
    assert job['status'] == 'completed'
    v2 = api_artwork.preview_version('hero')
    assert v2 != v1
    assert session.get(service + '/api/thumbnail/preview', params={'path': primary, 'v': v2}, timeout=3).content == blue
    assert session.get(service + '/api/thumbnail/preview', params={'path': alias, 'v': v2}, timeout=3).content == blue
