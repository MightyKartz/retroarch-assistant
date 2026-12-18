"""Library HTTP handlers; request transport is owned by server.py."""
import json
import os
from api_common import background, reply
import subprocess
import sys


def sources(handler, context, payload):
    config_path = context.CONFIG_FILE
    from library_sources import discover
    import mtp_health
    result = discover(config_path, use_adb=payload.get('mode') == ['adb'],
                      watch=payload.get('watch', [None])[0])
    # Discovery probes MTP, so the health report reflects this request.
    result['mtp'] = mtp_health.report()
    reply(handler, result)


def game_file_storages(handler, context, query):
    # The file workspace works before any RetroArch directory or playlist exists.
    import mtp_runtime as mtp
    from pathlib import Path

    response = {'local': str(Path.home()), 'storages': []}
    try:
        response['storages'] = [
            {key: storage[key] for key in ('path', 'label', 'device_name')}
            for storage in mtp.devices()
        ]
    except (RuntimeError, OSError) as error:
        response['storage_error'] = str(error)
    import mtp_health
    response['mtp'] = mtp_health.report()
    reply(handler, response)


def game_file_directory(handler, context, query):
    from pathlib import Path

    import content_scan as scan
    import mtp_runtime as mtp

    path = query.get('path', [''])[0]
    if mtp.is_mtp(path):
        serial, storage, parts = mtp.parse(path)
        breadcrumbs = [{'name': '', 'path': mtp.uri(serial, storage)}] + [
            {'name': part, 'path': mtp.uri(serial, storage, '/'.join(parts[:index + 1]))}
            for index, part in enumerate(parts)
        ]
    else:
        local = Path(path)
        if not local.is_absolute():
            raise ValueError('请选择绝对目录路径')
        local = local.resolve()
        path = str(local)
        breadcrumbs = [
            {'name': folder.name or folder.anchor, 'path': str(folder)}
            for folder in (*reversed(local.parents), local)
        ]
    parent = breadcrumbs[-2]['path'] if len(breadcrumbs) > 1 else None
    entries = sorted(scan.folders(path), key=lambda entry: (not entry['folder'], entry['name'].casefold()))
    reply(handler, {'path': path, 'parent': parent, 'breadcrumbs': breadcrumbs, 'items': [
        {'name': entry['name'], 'directory': entry['folder'], 'size': entry.get('size'),
         'path': scan.join(path, entry['name'])}
        # Finder-style browsing skips dotfiles (._*/.DS_Store/hidden dirs).
        for entry in entries if not entry['name'].startswith('.')
    ]})


def game_file_import_preview(handler, context, payload):
    import game_file_actions

    sources, directory, remote, _ = game_file_actions.validate_add(payload)
    reply(handler, game_file_actions.preview_import(sources, directory, remote,
                                                    light=payload.get('light') is True))


def game_file_ops(handler, context, payload):
    import game_file_actions
    from task_control import checkpoint

    action = payload.get('action')
    if action == 'add':
        sources, directory, remote, overwrite = game_file_actions.validate_add(payload)
        decisions = game_file_actions.validate_decisions(payload, sources)
        reviewed_folders = payload.get('reviewed_folders', {})
        if not isinstance(reviewed_folders, dict):
            raise ValueError('文件夹确认参数无效')
        manager = context.job_manager
        reply(handler, {'job_id': background(manager, '添加游戏文件', lambda jid: game_file_actions.apply_add(
            sources, directory, remote, overwrite,
            lambda current, total, msg: manager.update_job(jid, current, total, msg),
            lambda: checkpoint(lambda: manager.cancelled(jid)), decisions, reviewed_folders),
            details={'kind':'files', 'action':'add', 'sources':sources, 'directory':directory})})
        return
    if isinstance(payload.get('paths'), list):
        paths, argument, remote = game_file_actions.validate_ops(payload)
        manager = context.job_manager
        title = '删除文件' if action == 'delete' else '复制文件'
        work = (lambda jid: game_file_actions.apply_delete_batch(
            paths, remote, lambda current, total, msg: manager.update_job(jid, current, total, msg),
            lambda: checkpoint(lambda: manager.cancelled(jid)))) if action == 'delete' else (
            lambda jid: game_file_actions.apply_copy_batch(
                paths, argument, remote, lambda current, total, msg: manager.update_job(jid, current, total, msg),
                lambda: checkpoint(lambda: manager.cancelled(jid))))
        reply(handler, {'job_id': background(manager, title, work)})
        return
    path, argument, remote = game_file_actions.validate_op(payload)
    if action == 'rename':
        reply(handler, game_file_actions.apply_rename(path, argument, remote))
        return
    manager = context.job_manager
    title = '删除文件' if action == 'delete' else '复制文件'
    work = (lambda jid: game_file_actions.apply_delete(
        path, remote, lambda current, total, msg: manager.update_job(jid, current, total, msg),
        lambda: checkpoint(lambda: manager.cancelled(jid)))) if action == 'delete' else (
        lambda jid: game_file_actions.apply_copy_single(
            path, argument, remote, lambda current, total, msg: manager.update_job(jid, current, total, msg),
            lambda: checkpoint(lambda: manager.cancelled(jid))))
    reply(handler, {'job_id': background(manager, title, work)})


def preview_game_file_sync(handler, context, payload):
    import game_file_sync

    root, changes = payload.get('root'), payload.get('changes')
    if not isinstance(root, str) or not root or not isinstance(changes, list):
        raise ValueError('请先打开游戏库')

    def work(job_id):
        plan = game_file_sync.preview(root, changes)
        with context.job_manager.lock:
            context.job_manager.contexts[job_id] = {'file_sync': (root, changes, plan['signature'])}
        return plan['public']

    reply(handler, {'job_id': background(context.job_manager, '核对文件改动', work)})


def apply_game_file_sync(handler, context, payload):
    import game_file_sync

    ident = payload.get('preview_job_id')
    job = context.job_manager.get_job(ident) if isinstance(ident, str) else None
    if not job or job['status'] != 'completed':
        raise ValueError('请先预览同步方案')
    manager = context.job_manager
    with manager.lock:
        args = manager.contexts.get(ident, {}).pop('file_sync', None)
    if args is None:
        raise ValueError('同步方案已失效，请重新预览')
    reply(handler, {'job_id': background(manager, '同步文件改动', lambda jid: game_file_sync.apply(*args))})


def overview(handler, context, query):
    from workbench_library import overview as read_overview
    reply(handler, read_overview(query.get('root', [''])[0], query.get('thumbnails', [''])[0]))


def playlist_summary(handler, context, query):
    from retroarch_scanner import read_playlist_summary
    from workbench_library import playlist_overview

    path = query.get('path', [''])[0]
    if not path.lower().endswith('.lpl'):
        raise ValueError('请选择 .lpl 播放列表')
    summary = read_playlist_summary(path)
    if not summary['valid']:
        raise ValueError(summary.get('error') or '无法读取播放列表')
    response = {'summary': summary, 'directory': path.rsplit('/', 1)[0]
                if summary.get('transport') in {'mtp', 'adb'} else os.path.dirname(path)}
    if 'thumbnails' in query:
        response['overview'] = playlist_overview(summary, query['thumbnails'][0])
    reply(handler, response)


def recent(handler, context, payload):
    config_path = context.CONFIG_FILE
    from library_sources import remember
    reply(handler, remember(payload, config_path))


def _handheld_directory(path, root):
    """Browse one selected device/storage; never fall back to the host filesystem."""
    import posixpath
    import shlex
    from urllib.parse import urlsplit, unquote
    from pathlib import PurePosixPath
    import mtp_runtime as mtp
    from retroarch_scanner import adb_uri, parse_adb_uri
    from adb_runtime import adb_executable, subprocess_options

    target, boundary = urlsplit(path), urlsplit(root)
    parts = PurePosixPath(unquote(target.path)).parts
    root_parts = PurePosixPath(unquote(boundary.path)).parts
    if (target.scheme not in {'mtp', 'adb'} or not target.netloc
            or target.scheme != boundary.scheme or target.netloc != boundary.netloc
            or not root_parts or '..' in parts or '..' in root_parts
            or target.query or target.fragment or boundary.query or boundary.fragment
            or parts[:len(root_parts)] != root_parts):
        raise ValueError('请选择当前掌机存储中的目录')
    if target.scheme == 'mtp':
        serial, storage, segments = mtp.parse(path)
        mtp.parse(root)
        entries = mtp.directory_listing(path)
        parent = mtp.uri(serial, storage, '/'.join(segments[:-1]))
        directories = [{'name': e['name'], 'path': mtp.join(path, e['name']), 'is_dir': True}
                       for e in entries if e['folder']]
    else:
        serial, remote = parse_adb_uri(path)
        normalized_remote = remote.rstrip('/')
        target = shlex.quote(normalized_remote or '/')
        if normalized_remote == '/storage':
            script = (
                'if [ -d /storage/emulated/0 ]; then '
                "printf '%s\\0' /storage/emulated/0; fi; "
                'for d in /storage/*; do '
                'case "$d" in /storage/self|/storage/emulated) continue;; esac; '
                "if [ -d \"$d\" ] && [ -r \"$d\" ] && [ -x \"$d\" ]; then printf '%s\\0' \"$d\"; fi; "
                'done'
            )
        else:
            script = (
                f'if [ ! -d {target} ] || [ ! -r {target} ]; then exit 1; fi; '
                f'for d in {target}/*; do '
                "if [ -d \"$d\" ]; then printf '%s\\0' \"$d\"; fi; "
                'done'
            )
        result = subprocess.run([adb_executable(), '-s', serial, 'shell', script],
                                capture_output=True, text=True, encoding='utf-8', errors='replace',
                                timeout=15, **subprocess_options())
        if result.returncode:
            raise RuntimeError('无法读取掌机目录，请检查连接和目录权限')
        if normalized_remote == '/storage/emulated/0':
            parent = adb_uri(serial, '/storage')
        else:
            parent = adb_uri(serial, posixpath.dirname(normalized_remote) or '/')
        directories = [{'name': 'emulated/0' if value.rstrip('/') == '/storage/emulated/0' else posixpath.basename(value.rstrip('/')),
                        'path': adb_uri(serial, value), 'is_dir': True}
                       for value in result.stdout.split('\0') if value and value.rstrip('/') != normalized_remote]
    items = sorted((e for e in directories if not e['name'].startswith('.')), key=lambda e: e['name'].casefold())
    if len(parts) > len(root_parts):
        items.insert(0, {'name': '..', 'path': parent, 'is_dir': True})
    return {'current_path': path, 'items': items}


def list_files(handler, context, payload):
    path = payload.get('path', ['.'])[0]
    root = payload.get('root', [''])[0]
    if root or path.startswith(('mtp://', 'adb://')):
        reply(handler, _handheld_directory(path, root))
        return
    if not os.path.exists(path):
        path = '.'

    path = os.path.abspath(path)

    try:
        items = []
        # Add parent directory
        parent = os.path.dirname(path)
        items.append({"name": "..", "path": parent, "is_dir": True})

        with os.scandir(path) as it:
            for entry in it:
                items.append({
                    "name": entry.name,
                    "path": entry.path,
                    "is_dir": entry.is_dir()
                })

        # Sort: directories first, then files
        items.sort(key=lambda x: (not x['is_dir'], x['name'].lower()))

        response = {
            "current_path": path,
            "items": items
        }

        handler.send_response(200)
        handler.send_header("Content-type", "application/json")
        handler.end_headers()
        handler.wfile.write(json.dumps(response).encode())
    except Exception as e:
        handler.send_response(500)
        handler.end_headers()
        handler.wfile.write(json.dumps({"error": str(e)}).encode())


def scan_device(handler, context, payload):
    target_path = payload.get('path', [''])[0]
    try:
        from retroarch_scanner import scan_retroarch_target
        scan = scan_retroarch_target(target_path or None)

        handler.send_response(200)
        handler.send_header("Content-type", "application/json")
        handler.end_headers()
        handler.wfile.write(json.dumps(scan, ensure_ascii=False).encode("utf-8"))
    except Exception as e:
        handler.send_response(500)
        handler.send_header("Content-type", "application/json")
        handler.end_headers()
        handler.wfile.write(json.dumps({"error": str(e)}, ensure_ascii=False).encode("utf-8"))


def open_folder(handler, context, payload):
    try:
        data = payload
        target_path = data.get("path")
        if not target_path:
            handler.send_response(400)
            handler.send_header("Content-type", "application/json")
            handler.end_headers()
            handler.wfile.write(json.dumps({"error": "Path is required"}).encode())
            return

        target_path = os.path.abspath(target_path)
        if not os.path.exists(target_path):
            handler.send_response(404)
            handler.send_header("Content-type", "application/json")
            handler.end_headers()
            handler.wfile.write(json.dumps({"error": "Path does not exist"}).encode())
            return
        if not os.path.isdir(target_path):
            target_path = os.path.dirname(target_path)

        if sys.platform == "darwin":
            subprocess.Popen(["open", target_path])
        elif os.name == "nt":
            os.startfile(target_path)
        else:
            subprocess.Popen(["xdg-open", target_path])

        handler.send_response(200)
        handler.send_header("Content-type", "application/json")
        handler.end_headers()
        handler.wfile.write(json.dumps({"status": "success", "path": target_path}).encode())
    except Exception as e:
        handler.send_response(500)
        handler.send_header("Content-type", "application/json")
        handler.end_headers()
        handler.wfile.write(json.dumps({"error": str(e)}).encode())
    return
