"""Match an existing collection to files found in this scan, without moving ROMs."""
from collections import defaultdict
from pathlib import Path, PurePosixPath

import mtp_runtime as mtp
import rom_paths
import switch_runtime
from system_resources import is_system_resource


def match_entries(items, files, config, launch_dir, repair, is_switch):
    """Return changed indices and paths claimed by existing archive members or uncertain matches."""
    system = config['system']
    extensions = set(config['extensions'].split())
    indexed = defaultdict(list)
    native_paths = {}
    for rel, path in files:
        if PurePosixPath(rel).suffix.lower()[1:] in extensions:
            logical = launch_dir.rstrip('/') + '/' + rel if launch_dir else path
            key = logical.replace('\\', '/')
            native_paths[key] = logical
            indexed[PurePosixPath(rel).name.casefold()].append(key)

    changed, claimed, uncertain = {}, set(), set()
    matched = set()
    candidates = defaultdict(list)
    for index, item in enumerate(items):
        if is_system_resource(item, system):
            continue
        physical, member = rom_paths.split_archive(item['path'].replace('\\', '/'))
        choices = indexed.get(PurePosixPath(physical).name.casefold(), [])
        if physical in choices:
            matched.add(index)
            claimed.add(physical)
            continue
        if not choices:
            if repair['dedicated']:
                uncertain.add(index)
            continue
        # A valid entry in another folder/storage must never be redirected
        # merely because a file has the same basename.
        if is_switch:
            current = switch_runtime.to_physical_path(config['root'], physical)
            if current and switch_runtime.strip_sdmc(physical) not in [switch_runtime.strip_sdmc(p) for p in choices]:
                # The path may itself be a computer path or an MTP URI to
                # the same card. Convert it even when the host can open it.
                logical = switch_runtime.to_switch_path(config['root'], current,
                    prefix='sdmc:/' if launch_dir.startswith('sdmc:/') else '/')
                if logical in choices:
                    choices = [logical]
                else:
                    exists = mtp.stat_file(current) if mtp.is_mtp(current) else Path(current).is_file()
                    if exists:
                        continue
        elif not launch_dir and Path(physical).is_absolute() and Path(physical).is_file():
            continue
        elif launch_dir and physical.startswith(('/storage/', '/sdcard/')):
            # Android internal storage and removable cards may have identical trees.
            if not physical.startswith(launch_dir.rstrip('/') + '/'):
                uncertain.add(index)
                claimed.update(choices)
                continue
        parts = PurePosixPath(physical).parts
        same_folder = [p for p in choices if len(parts) >= 2 and
                       tuple(s.casefold() for s in PurePosixPath(p).parts[-2:]) ==
                       tuple(s.casefold() for s in parts[-2:])]
        possible = same_folder or choices
        claimed.update(possible)
        if len(possible) != 1 or (not same_folder and not repair['dedicated']):
            uncertain.add(index)
            continue
        candidates[possible[0]].append((index, member))

    occupied = {rom_paths.split_archive(items[i]['path'].replace('\\', '/'))[0] for i in matched}
    for path, rows in candidates.items():
        if len(rows) != 1 or path in occupied:
            uncertain.update(index for index, _ in rows)
            continue
        index, member = rows[0]
        items[index]['path'] = native_paths[path] + ('#' + member if member else '')
        changed[index] = ['path']
        matched.add(index)

    for index in sorted(matched):
        item = items[index]
        if item.get('db_name') != repair['database']:
            item['db_name'] = repair['database']
            changed.setdefault(index, []).append('database')
        if repair['replace_core'](item.get('core_path')):
            item.update(core_path='DETECT', core_name='DETECT')
            changed.setdefault(index, []).append('core')
    return changed, {native_paths[path] for path in claimed}, uncertain, matched
