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
    assert first.headers['Cache-Control'] == 'private, max-age=300'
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
