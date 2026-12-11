"""MTP recovery guidance must escalate instead of repeating a dead-end hint."""
import pytest

import mtp_health


@pytest.fixture(autouse=True)
def clean_health():
    mtp_health.record_success()
    yield
    mtp_health.record_success()


def test_healthy_session_offers_no_guidance():
    assert mtp_health.guidance() is None
    assert mtp_health.report()['level'] is None


def test_storage_failure_starts_with_unlocking_the_handheld():
    mtp_health.record_failure('mtp_storage_unavailable')
    assert mtp_health.guidance() == 'unlock'


def test_open_failure_skips_unlocking_because_it_cannot_help():
    # A wedged USB gadget has no device handle; the screen is not the problem.
    mtp_health.record_failure('mtp_open_failed')
    assert mtp_health.guidance() == 'replug'
    assert mtp_health.guidance() != 'unlock'


def test_detect_failure_also_skips_unlocking():
    mtp_health.record_failure('mtp_detect_failed')
    assert mtp_health.guidance() == 'replug'


def test_repeated_failures_escalate_to_restarting_the_handheld():
    for _ in range(3):
        mtp_health.record_failure('mtp_open_failed')
    assert mtp_health.guidance() == 'replug'
    mtp_health.record_failure('mtp_open_failed')
    assert mtp_health.guidance() == 'restart'


def test_a_failed_in_app_reset_escalates_one_step_further():
    mtp_health.record_failure('mtp_storage_unavailable')
    assert mtp_health.guidance() == 'unlock'
    mtp_health.mark_reset_attempted()
    assert mtp_health.guidance() == 'replug'


def test_reset_after_an_open_failure_points_straight_at_a_restart():
    mtp_health.record_failure('mtp_open_failed')
    mtp_health.mark_reset_attempted()
    assert mtp_health.guidance() == 'restart'


def test_success_clears_the_whole_history():
    mtp_health.record_failure('mtp_open_failed')
    mtp_health.mark_reset_attempted()
    mtp_health.record_success()
    state = mtp_health.snapshot()
    assert state == {'streak': 0, 'code': None, 'reset_attempted': False}
    assert mtp_health.guidance() is None


def test_business_failures_never_advance_the_streak():
    # Only device-level codes reach record_failure from the RPC client; the
    # fallback keeps an unexpected code from pretending to be a device fault.
    mtp_health.record_failure('some_other_code')
    state = mtp_health.snapshot()
    assert state['code'] == 'mtp_error'
    assert mtp_health.guidance() == 'unlock'


def test_report_carries_state_and_derived_level():
    mtp_health.record_failure('mtp_open_failed')
    assert mtp_health.report() == {'streak': 1, 'code': 'mtp_open_failed',
                                   'reset_attempted': False, 'level': 'replug'}
