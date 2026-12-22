"""Artwork HTTP handlers; request transport is owned by server.py."""
from collections import OrderedDict
import hashlib
import mimetypes
import os
from pathlib import Path
import shlex
import subprocess
import threading
import urllib.parse
from adb_runtime import adb_executable, subprocess_options
from task_control import checkpoint
from api_common import reply, background

_PREVIEW_CACHE_LOCK = threading.Lock()
_PREVIEW_CACHE = OrderedDict()
_PREVIEW_CACHE_BYTES = 0
_PREVIEW_CACHE_MAX_ITEMS = 512
_PREVIEW_CACHE_MAX_BYTES = 64 * 1024 * 1024
_DISK_CACHE_MAX_BYTES = 256 * 1024 * 1024
_ARTWORK_GENERATION = 1


def preview_version(digest=''):
    """Stable preview cache key; changes only when playlist or artwork changes."""
    with _PREVIEW_CACHE_LOCK:
        generation = _ARTWORK_GENERATION
    token = str(digest or '0')[:12]
    return f'read-{token}-{generation}'


def _thumb_cache_dir():
    import app_paths
    directory = app_paths.cache_dir() / 'thumb_cache'
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _disk_cache_path(target_path):
    key = hashlib.sha256(str(target_path).encode('utf-8')).hexdigest()
    return _thumb_cache_dir() / (key + '.bin')


def _disk_cache_get(target_path):
    try:
        path = _disk_cache_path(target_path)
        if not path.is_file():
            return None
        data = path.read_bytes()
        if data:
            os.utime(path, None)
            return data
    except OSError:
        return None
    return None


def _disk_cache_put(target_path, content):
    if not content or len(content) > 8 * 1024 * 1024:
        return
    try:
        path = _disk_cache_path(target_path)
        tmp = path.with_suffix('.tmp-' + str(os.getpid()) + '-' + str(threading.get_ident()))
        tmp.write_bytes(content)
        os.replace(tmp, path)
    except OSError:
        return
    try:
        directory = _thumb_cache_dir()
        entries = []
        total = 0
        for child in directory.iterdir():
            if child.suffix != '.bin':
                continue
            stat = child.stat()
            total += stat.st_size
            entries.append((stat.st_mtime, stat.st_size, child))
        if total > _DISK_CACHE_MAX_BYTES:
            entries.sort(key=lambda item: item[0])
            for _, size, child in entries:
                try:
                    child.unlink(missing_ok=True)
                    total -= size
                except OSError:
                    pass
                if total <= int(_DISK_CACHE_MAX_BYTES * 0.8):
                    break
    except OSError:
        pass


def invalidate_preview_cache(target_paths=None):
    """Invalidate RAM + disk thumbnail cache when artwork is modified."""
    global _PREVIEW_CACHE_BYTES, _ARTWORK_GENERATION
    if isinstance(target_paths, str):
        targets = [target_paths]
    elif target_paths:
        targets = [str(item) for item in target_paths if item]
    else:
        targets = None
    with _PREVIEW_CACHE_LOCK:
        _ARTWORK_GENERATION += 1
        if targets is None:
            _PREVIEW_CACHE.clear()
            _PREVIEW_CACHE_BYTES = 0
        else:
            target_set = set(targets)
            for key in [k for k in _PREVIEW_CACHE if k[0] in target_set]:
                evicted = _PREVIEW_CACHE.pop(key, None)
                if evicted is not None:
                    _PREVIEW_CACHE_BYTES -= len(evicted)
    if targets:
        for item in targets:
            try:
                _disk_cache_path(item).unlink(missing_ok=True)
            except OSError:
                pass


def _preview_cache_get(key):
    with _PREVIEW_CACHE_LOCK:
        content = _PREVIEW_CACHE.get(key)
        if content is not None:
            _PREVIEW_CACHE.move_to_end(key)
        return content


def _preview_cache_put(key, content):
    global _PREVIEW_CACHE_BYTES
    size = len(content)
    if size > 4 * 1024 * 1024:
        return
    with _PREVIEW_CACHE_LOCK:
        old = _PREVIEW_CACHE.pop(key, None)
        if old is not None:
            _PREVIEW_CACHE_BYTES -= len(old)
        _PREVIEW_CACHE[key] = content
        _PREVIEW_CACHE_BYTES += size
        while len(_PREVIEW_CACHE) > _PREVIEW_CACHE_MAX_ITEMS or _PREVIEW_CACHE_BYTES > _PREVIEW_CACHE_MAX_BYTES:
            _, evicted = _PREVIEW_CACHE.popitem(last=False)
            _PREVIEW_CACHE_BYTES -= len(evicted)


def context(handler, context, payload):
    from single_artwork import entry_context
    reply(handler, entry_context(payload))


def resolve(handler, context, payload):
    config_path = context.CONFIG_FILE
    from artwork_identity import resolve
    reply(handler, resolve(payload, config_path))


def status(handler, context, payload):
    from single_artwork import image_status
    reply(handler, image_status(str(payload.get('path') or '')))


def search(handler, context, payload):
    import single_artwork
    reply(handler, single_artwork.search(payload))


def preview(handler, context, payload):
    import single_artwork
    reply(handler, single_artwork.preview(payload))


def apply(handler, context, payload):
    jobs = context.job_manager
    from single_artwork import apply
    token = payload.get('token')
    def write_image(jid):
        checkpoint(lambda: jobs.cancelled(jid))
        outcome = apply(token)
        invalidate_preview_cache(outcome.get('path') if isinstance(outcome, dict) else None)
        return outcome
    reply(handler, {'job_id': background(jobs, '更新单个游戏图片', write_image)})


def _allowed_preview_roots(context):
    """Directories the preview endpoint may read from.

    Preview URLs only ever point at library artwork, staged previews or the
    app's own caches, so any other location is a probe rather than a feature.
    """
    import app_paths
    roots = [app_paths.cache_dir(), app_paths.user_data_dir()]
    try:
        config = context.load_server_config()
    except Exception:
        config = {}
    if isinstance(config, dict):
        for key in ('retroarch_root', 'thumbnails_dir', 'playlist_path'):
            value = config.get(key)
            if isinstance(value, str) and value.strip():
                candidate = Path(value).expanduser()
                roots.append(candidate if candidate.is_dir() else candidate.parent)
    return roots


def _resolve_local_preview(target_path, context):
    """Return the resolved file when it sits inside an allowed root, else None.

    Resolving first means a symlink or `..` segment cannot smuggle the read
    outside the roots the caller is allowed to see.
    """
    try:
        resolved = Path(os.path.expanduser(target_path)).resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    if not resolved.is_file():
        return None
    for root in _allowed_preview_roots(context):
        try:
            base = Path(root).expanduser().resolve()
        except (OSError, RuntimeError):
            continue
        if base == resolved or base in resolved.parents:
            return resolved
    return None


def serve_thumbnail_preview(handler, context, payload):
    target_path = payload.get('path', [''])[0]
    allowed_exts = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
    if not target_path:
        handler.send_response(404)
        handler.end_headers()
        return

    ext = os.path.splitext(urllib.parse.urlparse(target_path).path)[1].lower()
    if ext not in allowed_exts:
        handler.send_response(415)
        handler.end_headers()
        return

    try:
        from retroarch_scanner import is_adb_uri, parse_adb_uri
        version = payload.get('v', [''])[0]
        is_remote = str(target_path).startswith('mtp://') or is_adb_uri(target_path)
        cache_key = (target_path, version) if is_remote and version.startswith('read-') else None
        content = _preview_cache_get(cache_key) if cache_key else None
        from_disk = False
        if content is None and cache_key:
            content = _disk_cache_get(target_path)
            from_disk = content is not None

        if content is not None:
            pass
        elif str(target_path).startswith('mtp://'):
            from mtp_runtime import read
            content = read(target_path)
            if content is None:
                raise FileNotFoundError(target_path)
        elif is_adb_uri(target_path):
            serial, remote_path = parse_adb_uri(target_path)
            if not serial or not remote_path:
                raise FileNotFoundError(target_path)
            result = subprocess.run(
                [adb_executable(), "-s", serial, "exec-out", "sh", "-c", f"cat {shlex.quote(remote_path)}"], **subprocess_options(),
                capture_output=True,
                timeout=15,
                check=False,
            )
            if result.returncode != 0 or not result.stdout:
                raise FileNotFoundError(target_path)
            content = result.stdout
        else:
            local_path = _resolve_local_preview(target_path, context)
            if local_path is None:
                # Outside every allowed root; answer like a missing file so the
                # response never reveals whether the path exists.
                raise FileNotFoundError(target_path)
            with open(local_path, "rb") as f:
                content = f.read()

        if cache_key and content is not None:
            _preview_cache_put(cache_key, content)
            if not from_disk:
                _disk_cache_put(target_path, content)

        content_type = mimetypes.guess_type(target_path)[0] or "image/png"
        handler.send_response(200)
        handler.send_header("Content-type", content_type)
        # Stable read versions stay reusable across views and app restarts
        # until artwork is modified; unversioned previews remain uncached.
        handler.send_header("Cache-Control", "private, max-age=86400" if version.startswith('read-') else "no-store")
        handler.send_header('Vary', 'Cookie')
        handler.send_header("Content-Length", str(len(content)))
        handler.end_headers()
        handler.wfile.write(content)
    except Exception:
        handler.send_response(404)
        handler.end_headers()


def thumbnail(handler, context, payload):
    from single_artwork import catalog_image
    try:
        if payload.get('candidate'):
            from secondary_artwork import thumbnail
            content = thumbnail(payload['candidate'][0])
        else:
            content = catalog_image(payload.get('system', [''])[0], payload.get('kind', [''])[0], payload.get('name', [''])[0])
        handler.send_response(200)
        handler.send_header('Content-Type', 'image/png')
        handler.send_header('Content-Length', str(len(content)))
        handler.end_headers()
        handler.wfile.write(content)
    except (OSError, ValueError, RuntimeError) as error:
        reply(handler, {'error': str(error)}, 400)
