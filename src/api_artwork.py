"""Artwork HTTP handlers; request transport is owned by server.py."""
from collections import OrderedDict
import mimetypes
import os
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
_PREVIEW_CACHE_MAX_ITEMS = 256
_PREVIEW_CACHE_MAX_BYTES = 32 * 1024 * 1024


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
        return apply(token)
    reply(handler, {'job_id': background(jobs, '更新单个游戏图片', write_image)})


def _allowed_preview_roots(context):
    """Directories the preview endpoint may read from.

    Preview URLs only ever point at library artwork, staged previews or the
    app's own caches, so any other location is a probe rather than a feature.
    """
    import app_paths
    from pathlib import Path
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
    from pathlib import Path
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

        content_type = mimetypes.guess_type(target_path)[0] or "image/png"
        handler.send_response(200)
        handler.send_header("Content-type", content_type)
        # Each library read owns a new version. Keep that read's images reusable
        # without caching mutable, unversioned previews or single-image edits.
        handler.send_header("Cache-Control", "private, max-age=300" if version.startswith('read-') else "no-store")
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
