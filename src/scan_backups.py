"""Keep original playlist bytes locally, scoped to the selected RetroArch root."""
from datetime import datetime
from pathlib import Path

import app_paths
import content_scan as scan
import mtp_runtime as mtp
from safe_io import atomic_write_bytes, file_lock


def folder(root):
    directory = scan.library_directories(root)[0]
    key = root if directory == scan.join(root, 'playlists') else directory
    return app_paths.user_data_dir() / 'scan-backups' / mtp.digest(key.encode())


def snapshot(root, filename, content):
    if content is None:
        return
    stamp = datetime.now().strftime('%Y-%m-%d %H-%M-%S.%f')
    path = folder(root) / stamp / scan.playlist_name('', filename)
    atomic_write_bytes(path, content)


def available(root, originals):
    latest = {}
    for path in sorted(folder(root).glob('*/*.[lL][pP][lL]'), reverse=True):
        if path.name in originals and path.name not in latest:
            latest[path.name] = path
    return {name: {'path': path, 'target': scan.playlist_target(root, name), 'expected': originals[name], 'digest': mtp.digest(path.read_bytes())}
            for name, path in latest.items()}


def restore(result, name):
    root = result['root']
    saved = result['backups'][name]
    target = scan.playlist_target(root, scan.playlist_name('', name))
    if target != saved['target']:
        raise ValueError('游戏列表目录已变化，请重新扫描')
    source = saved['path'].read_bytes()
    if mtp.digest(source) != saved['digest']:
        raise ValueError('备份已变化，请重新扫描')
    before = scan.read(target)
    if mtp.digest(before) != saved['expected']:
        raise ValueError('游戏列表已变化，请重新扫描')
    snapshot(root, name, before)
    leftover = None
    if mtp.is_mtp(target):
        leftover = mtp.write(target, source, saved['expected'])
    else:
        with file_lock(target):
            atomic_write_bytes(target, source, expected_digest=saved['expected'])
    return {'target': target, 'leftover': leftover}
