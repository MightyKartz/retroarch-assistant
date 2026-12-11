"""Track MTP session health so recovery guidance can escalate.

The failure streak must outlive worker restarts, so it lives in the desktop
process rather than in mtp_runtime, which runs inside the replaceable worker.
An in-app reset cannot fix a wedged USB gadget on the handheld; the guidance
only tells the user which step is worth trying next, never that it will work.
"""
import threading


# Codes raised by mtp_runtime's error classes. Business failures such as a
# stale digest or a missing path must never advance the streak.
DEVICE_CODES = ('mtp_detect_failed', 'mtp_open_failed', 'mtp_storage_unavailable')

# Ordered from least to most disruptive.
LEVELS = ('unlock', 'replug', 'restart')

# Past this many consecutive failures no further step is worth suggesting.
_RESTART_AT = 4

_lock = threading.Lock()
_state = {'streak': 0, 'code': None, 'reset_attempted': False}


def record_failure(code):
    """Count one device-level MTP failure and return the new state."""
    with _lock:
        _state['streak'] += 1
        _state['code'] = code if code in DEVICE_CODES else 'mtp_error'
        return dict(_state)


def record_success():
    """A completed MTP call proves the session works; clear the history."""
    with _lock:
        _state.update(streak=0, code=None, reset_attempted=False)
        return dict(_state)


def mark_reset_attempted():
    """Record that an in-app session reset was tried since the failures began."""
    with _lock:
        _state['reset_attempted'] = True
        return dict(_state)


def snapshot():
    with _lock:
        return dict(_state)


def guidance(state=None):
    """Return the recovery level for a failure history, or None when healthy."""
    state = snapshot() if state is None else state
    streak, code = state['streak'], state['code']
    if not streak:
        return None
    if code in ('mtp_open_failed', 'mtp_detect_failed'):
        # The USB node itself is unusable, so unlocking the screen is already
        # known not to help. Start one step past it.
        base = 1
    else:
        base = 0
    if state['reset_attempted']:
        # An in-app reset did not help; escalate past what it just replaced.
        base += 1
    if streak >= _RESTART_AT:
        base = len(LEVELS) - 1
    return LEVELS[min(base, len(LEVELS) - 1)]


def report():
    """State plus the derived level, for API responses."""
    state = snapshot()
    return {**state, 'level': guidance(state)}
