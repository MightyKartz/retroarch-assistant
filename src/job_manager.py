"""Thread-safe task state shared by HTTP handlers and workers."""
import threading
import uuid
import json
from pathlib import Path
import time
from safe_io import atomic_write_json
from task_control import TaskCancelled

class JobManager:
    def __init__(self):
        self.jobs = {}
        self.cancel_events = {}
        self.contexts = {}
        self.stopping = False
        self.lock = threading.Lock()
        self.journal = None
        self.last_saved = 0

    def attach_journal(self, path):
        with self.lock:
            self.journal = Path(path)
            if self.journal.exists():
                rows = json.loads(self.journal.read_text(encoding='utf-8'))
                if not isinstance(rows, list) or any(not isinstance(row, dict) or not isinstance(row.get('id'), str) for row in rows):
                    raise ValueError('任务记录无效，请保留并检查：' + str(path))
                for row in rows:
                    ident = row.pop('id')
                    if ident in self.jobs: continue
                    if row['status'] in ('pending', 'running'):
                        row.update(status='failed', interrupted=True, error='上次退出时任务尚未完成，请核对目标文件；不会自动重试或删除')
                    self.jobs[ident] = row
                    self.cancel_events[ident] = threading.Event()
            self._save(True)

    def _save(self, force=False):
        if self.journal is None or (not force and time.monotonic() - self.last_saved < .5): return
        rows = []
        for ident, job in list(self.jobs.items())[-30:]:
            row = {key: value for key, value in job.items() if key not in ('messages', 'result')}
            result = job.get('result')
            if isinstance(result, dict):
                row['result'] = {key: result[key] for key in ('analysis_summary', 'rows', 'cover_only', 'applied_count', 'processed_count', 'total_count',
                    'copied', 'replaced', 'skipped', 'failed', 'remaining', 'leftovers', 'destination', 'cancelled', 'errors', 'items') if key in result}
                if result.get('download_summary'):
                    row['result']['download_summary'] = {k: v for k, v in result['download_summary'].items()
                                                         if k in ('total', 'types')}
            else: row['result'] = None
            rows.append(dict(row, id=ident))
        atomic_write_json(self.journal, rows)
        self.last_saved = time.monotonic()

    def describe(self, ident, title, details=None):
        with self.lock:
            self.jobs[ident].update(title=title, details=details or {})
            self._save(True)

    def create_job(self):
        job_id = str(uuid.uuid4())
        with self.lock:
            if self.stopping:
                raise RuntimeError('RetroArch 助手正在退出')
            self.cancel_events[job_id] = threading.Event()
            self.jobs[job_id] = {
                'status': 'pending',
                'progress': 0,
                'total': 0,
                'message': '',
                'messages': [],
                'result': None,
                'error': None
            }
            self._save(True)
        return job_id

    def update_job(self, job_id, progress, total, message):
        with self.lock:
            if job_id in self.jobs:
                self.jobs[job_id]['progress'] = progress
                self.jobs[job_id]['total'] = max(progress, total)
                messages = self.jobs[job_id]['messages']
                if message and (not messages or messages[-1] != message):
                    self.jobs[job_id]['messages'] = (messages + [message])[-200:]
                self.jobs[job_id]['message'] = message
                self.jobs[job_id]['status'] = 'running'
                self._save()

    def set_context(self, job_id, key, value):
        with self.lock:
            self.contexts.setdefault(job_id, {})[key] = value

    def get_context(self, job_id, key, default=None):
        with self.lock:
            return self.contexts.get(job_id, {}).get(key, default)

    def pop_context(self, job_id, key, default=None):
        with self.lock:
            return self.contexts.get(job_id, {}).pop(key, default)

    def _prune_locked(self, max_completed=60):
        terminal = ('completed', 'failed', 'cancelled')
        completed_ids = [jid for jid, job in self.jobs.items() if job.get('status') in terminal]
        overflow = len(completed_ids) - max_completed
        if overflow > 0:
            for jid in completed_ids[:overflow]:
                self.jobs.pop(jid, None)
                self.cancel_events.pop(jid, None)
                self.contexts.pop(jid, None)

    def complete_job(self, job_id, result=None):
        with self.lock:
            if job_id in self.jobs:
                # A returned result is the ground truth: if the operation still
                # finished after a cancel request, report what actually happened.
                self.jobs[job_id]['status'] = 'cancelled' if isinstance(result, dict) and result.get('cancelled') else 'completed'
                self.jobs[job_id]['result'] = result
                if isinstance(result, dict) and 'processed_count' in result:
                    if 'total_count' in result: self.jobs[job_id]['total'] = result['total_count']
                    self.jobs[job_id]['progress'] = result['processed_count']
                else:
                    self.jobs[job_id]['progress'] = self.jobs[job_id]['total']
                self._prune_locked()
                self._save(True)

    def fail_job(self, job_id, error):
        with self.lock:
            if job_id in self.jobs:
                self.jobs[job_id]['status'] = 'cancelled' if isinstance(error, TaskCancelled) else 'failed'
                self.jobs[job_id]['error'] = str(error)
                if getattr(error, 'code', None): self.jobs[job_id]['code'] = error.code
                if getattr(error, 'uncertain', False):
                    self.jobs[job_id].update(uncertain=True, leftovers=getattr(error, 'leftover', []))
                self._save(True)

    def cancelled(self, job_id):
        return self.cancel_events[job_id].is_set()

    def cancel(self, job_id):
        with self.lock:
            if job_id not in self.jobs:
                raise ValueError('任务不存在')
            if self.jobs[job_id]['status'] in ('pending', 'running'):
                self.cancel_events[job_id].set()
                self.jobs[job_id]['message'] = '正在取消，将在安全步骤边界停止'
                self._save(True)

    def active(self):
        with self.lock:
            return any(job['status'] in ('pending', 'running') for job in self.jobs.values())

    def prepare_shutdown(self):
        """Stop accepting new jobs only when all existing jobs have finished."""
        with self.lock:
            if any(job['status'] in ('pending', 'running') for job in self.jobs.values()):
                return False
            self.stopping = True
            return True

    def snapshot(self):
        with self.lock:
            return [dict(job, id=key) for key, job in reversed(list(self.jobs.items()))][:30]

    def get_job(self, job_id):
        with self.lock:
            job = self.jobs.get(job_id)
            return dict(job) if job is not None else None

    def find_by_request(self, request_id):
        """Exact job lookup for a client-issued request id; not capped by the
        30-entry snapshot used for display."""
        if not isinstance(request_id, str) or not request_id:
            return None
        with self.lock:
            for key, job in reversed(list(self.jobs.items())):
                if job.get('request_id') == request_id:
                    return dict(job, id=key)
            return None
