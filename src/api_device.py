"""Device session recovery.

Dropping the MTP worker is the only way to reset a libmtp session in-process:
the worker holds the cached device handles, so the next call starts a fresh
process with a clean libmtp state. A wedged USB gadget on the handheld can
still survive that, which is why the response reports the next guidance level
rather than claiming the connection is fixed.
"""
import mtp_health
from api_common import reply


def reconnect(handler, context, payload):
    """Reset the MTP session and probe again.

    Refused while a job runs: killing the worker with a request in flight turns
    that request into an uncertain write, and a mutation would report leftovers
    the user then has to reconcile by hand.
    """
    if context.job_manager.active():
        reply(handler, {'error': '仍有任务运行，请先取消或等待完成后再重新连接'}, 409)
        return
    import mtp_runtime as mtp
    try:
        mtp.close()
    except Exception:
        # A failed release must not block the reset; the worker is replaced anyway.
        pass
    mtp_health.mark_reset_attempted()
    try:
        devices = mtp.devices()
    except (RuntimeError, OSError) as error:
        reply(handler, {'reconnected': True, 'ok': False, 'error': str(error),
                        'code': getattr(error, 'code', None), 'mtp': mtp_health.report()})
        return
    # The RPC client already records this success; repeating it keeps the
    # in-process backend (no worker) from leaving the reset flag set.
    mtp_health.record_success()
    reply(handler, {'reconnected': True, 'ok': True, 'devices': devices, 'mtp': mtp_health.report()})


def health(handler, context, payload):
    reply(handler, mtp_health.report())
