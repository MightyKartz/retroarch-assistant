"""The reconnect endpoint must never reset a session under a running job."""
import threading
from http.server import ThreadingHTTPServer

import pytest
import requests

import mtp_health
import server


@pytest.fixture
def desktop_home(tmp_path, monkeypatch):
    monkeypatch.setenv('RETROARCH_ASSISTANT_HOME', str(tmp_path / 'user'))
    return tmp_path / 'user'


@pytest.fixture(autouse=True)
def clean_health():
    mtp_health.record_success()
    yield
    mtp_health.record_success()


@pytest.fixture(autouse=True)
def stub_mtp_reset(monkeypatch):
    """Keep real libmtp out of these tests.

    The endpoint's contract is job safety and health reporting; loading
    libmtp.dylib here would make the timing depend on attached USB hardware.
    """
    import mtp_runtime
    calls = []
    monkeypatch.setattr(mtp_runtime, 'close', lambda: calls.append('closed'))
    return calls


@pytest.fixture
def service(monkeypatch):
    jobs = server.JobManager()
    monkeypatch.setattr(server, 'job_manager', jobs)
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.ConfigHandler)
    httpd.instance_id = 'test-instance'
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{httpd.server_port}', jobs
    finally:
        httpd.shutdown(); httpd.server_close(); thread.join(3)


def test_reconnect_is_refused_while_a_job_runs(service, stub_mtp_reset):
    url, jobs = service
    with requests.Session() as client:
        client.get(url, timeout=3).raise_for_status()
        job = jobs.create_job()
        refused = client.post(url + '/api/device/reconnect', json={}, timeout=3)
        # Killing the worker mid-request would turn it into an uncertain write.
        assert refused.status_code == 409
        assert jobs.active()
        assert stub_mtp_reset == []
        jobs.complete_job(job, {'ok': True})
        assert not jobs.active()
        allowed = client.post(url + '/api/device/reconnect', json={}, timeout=3).json()
        assert allowed['reconnected'] and allowed['ok']
        assert stub_mtp_reset == ['closed']


def test_reconnect_reports_health_and_clears_it_on_success(service):
    url, _ = service
    with requests.Session() as client:
        client.get(url, timeout=3).raise_for_status()
        mtp_health.record_failure('mtp_open_failed')
        mtp_health.mark_reset_attempted()
        body = client.post(url + '/api/device/reconnect', json={}, timeout=3).json()
        # The probe succeeds in tests, so a working session must not keep the
        # reset flag that would otherwise escalate the guidance forever.
        assert body['mtp']['level'] is None
        assert body['mtp']['streak'] == 0
        assert body['mtp']['reset_attempted'] is False


def test_sources_expose_mtp_health_for_the_home_screen(service):
    url, _ = service
    with requests.Session() as client:
        client.get(url, timeout=3).raise_for_status()
        mtp_health.record_failure('mtp_open_failed')
        body = client.get(url + '/api/library/sources', timeout=3).json()
        assert body['mtp']['code'] == 'mtp_open_failed'
        assert body['mtp']['level'] == 'replug'
