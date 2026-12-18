"""Discover supported console folders; review incremental playlist imports before writing."""
from functools import cache
import lpl_codec
from rom_paths import split_archive
import re
from pathlib import Path, PurePosixPath
import content_scan as scan
import mtp_runtime as mtp
import switch_runtime
import scan_backups
from system_catalog import PLAYLIST_ALIASES, catalog_system
from task_control import checkpoint

ALIASES = PLAYLIST_ALIASES
CONTAINERS = {'roms', 'rom', 'games', 'game', 'emulation', '游戏', '游戏库', '游戏合集', 'rom合集'}
# Camera rolls, media libraries, OS folders and dot-directories are never
# game content — they are skipped silently rather than reported unidentified.
NON_GAME = {'dcim', 'pictures', 'photos', 'music', 'movies', 'videos', 'android', 'lost+found'}
# Console folders we can name but no Android RetroArch core can play — tell the
# user what the folder is instead of an opaque "unidentified" verdict.
UNSUPPORTED = {
    'ps2': 'PlayStation 2', 'ps3': 'PlayStation 3', 'vita': 'PlayStation Vita',
    '3ds': 'Nintendo 3DS', 'switch': 'Nintendo Switch', 'wiiu': 'Wii U', 'wii u': 'Wii U',
    'xbox': 'Xbox', 'xbox360': 'Xbox 360',
}


def validate(payload):
    root, sources = payload.get('root'), payload.get('sources')
    if not isinstance(root, str) or not root or not isinstance(sources, list) or not sources or len(sources) > 8:
        raise ValueError('请选择游戏库和扫描存储范围')
    if root.startswith('adb://'):
        raise ValueError('自动扫描请使用文件传输连接或本地游戏库')
    if mtp.is_mtp(root):
        mtp.parse(root)
    elif not Path(root).expanduser().is_absolute() or not Path(root).expanduser().is_dir():
        raise ValueError('游戏库目录不存在')
    for source in sources:
        if not isinstance(source, str) or not source:
            raise ValueError('扫描目录无效')
        if mtp.is_mtp(root):
            if not mtp.is_mtp(source) or mtp.parse(source)[0] != mtp.parse(root)[0]:
                raise ValueError('扫描存储必须属于当前掌机')
        elif mtp.is_mtp(source) or not Path(source).expanduser().is_dir():
            raise ValueError('扫描目录不存在')
    return root, list(dict.fromkeys(sources))


def platform(name):
    key = catalog_system(name).casefold()
    return ALIASES.get(key) or next((s for s in scan.SYSTEMS if s.casefold() == key), None)


def folder_name(directory):
    if mtp.is_mtp(directory):
        parts = mtp.parse(directory)[2]
        return parts[-1] if parts else ''
    return Path(directory).name


def target_name(directory, system, documents):
    """Prefer the collection itself, then proven membership. Never adopt the
    first playlist merely because a game in it shares the requested system."""
    leaf = folder_name(directory)
    exact = next((name for name in documents if name[:-4].casefold() == leaf.casefold()), None)
    if exact:
        return exact
    owners = [name for name, doc in documents.items()
              if any(PurePosixPath(item['path'].replace('\\', '/')).parent.name.casefold() == leaf.casefold()
                     for item in doc.get('items', []))]
    if owners:
        return owners[0] if len(owners) == 1 else None
    if leaf.casefold() not in ALIASES and leaf.casefold() != system.casefold():
        return scan.playlist_name(system, leaf + '.lpl')
    canonical = next((name for name in documents if name[:-4].casefold() == system.casefold()), None)
    if canonical:
        return canonical
    aliases = [n for n in documents if ALIASES.get(n[:-4].casefold()) == system]
    return aliases[0] if len(aliases) == 1 else system + '.lpl'


def infer_collection(directory, document):
    # An archive extension alone says nothing about the platform.
    choices = set(scan.SYSTEMS)
    for item in document.get('items', []):
        db = platform((item.get('db_name') or '').removesuffix('.lpl'))
        if db:
            choices.intersection_update([db])
    core_paths = {item.get('core_path') for item in document.get('items', [])}
    core_paths.add(document.get('default_core_path'))
    for path in core_paths:
        core = PurePosixPath((path or '').replace('\\', '/')).name.split('_libretro')[0]
        if core in scan.CORE_NAMES:
            choices.intersection_update(s for s, (default, _, _) in scan.SYSTEMS.items()
                                        if core in scan.ALTERNATIVES.get(default, [default]))
    for entry in scan.folders(directory):
        if entry['folder']:
            continue
        ext = PurePosixPath(entry['name']).suffix.lower()[1:]
        supported = {s for s, (_, _, exts) in scan.SYSTEMS.items() if ext in exts.split()}
        if supported and (document or ext not in {'exe', 'bat', 'conf'}):
            choices.intersection_update(supported)
    return next(iter(choices)) if len(choices) == 1 else None


def core_settings(root, old, system, prefix, is_switch, android, profile):
    default = scan.SYSTEMS[system][0]
    ids = scan.ALTERNATIVES.get(default, [default])
    current = old.get('default_core_path') or 'DETECT'
    name = old.get('default_core_name') or 'DETECT'
    candidates = {}
    if is_switch:
        for ident in ids:
            path = switch_runtime.find_core_on_sd(root, ident, prefix=prefix)
            if path:
                candidates[ident] = path
    elif not android:
        for ident in ids:
            for suffix in ('.so', '.dll', '.dylib'):
                path = Path(root) / 'cores' / (ident + '_libretro' + suffix)
                if path.is_file():
                    candidates[ident] = str(path)
                    break
    elif profile and profile.get('core_path', '').endswith('.so'):
        candidates[profile['core_id']] = profile['core_path']

    @cache
    def obsolete(path):
        if not path or path == 'DETECT':
            return False
        if is_switch:
            if not path.endswith('_libnx.nro') or path.startswith('mtp://'):
                return True
            if path in candidates.values():
                return False
            physical = switch_runtime.to_physical_path(root, path)
            if not physical or (not mtp.is_mtp(physical) and physical == path):
                return True
            if mtp.is_mtp(physical):
                entry = mtp.stat_file(physical)
                return not entry or entry['folder']
            return not Path(physical).is_file()
        if android:
            return path.endswith(('.dll', '.dylib', '.nro')) or path.startswith('mtp://')
        return ('_libretro' in path and (Path(path).is_absolute() or re.match(r'^[A-Za-z]:[/\\]', path))
                and not Path(path).is_file())

    if current == 'DETECT' or obsolete(current):
        selected = next(iter(candidates), None)
        current = candidates.get(selected, 'DETECT')
        name = scan.CORE_NAMES[selected].split('（')[0] if selected else 'DETECT'
    elif name == 'DETECT':
        installed = next((ident for ident, path in candidates.items() if path == current), None)
        if installed:
            name = scan.CORE_NAMES[installed].split('（')[0]
    return current, name, obsolete


def preview(root, sources, progress=lambda *args: None, cancel_check=None):
    is_switch = switch_runtime.is_switch_root(root)
    documents, originals = {}, {}
    remote = mtp.is_mtp(root)
    pc = not is_switch and not remote
    if pc:
        sources = list(dict.fromkeys(str(Path(source).resolve()) for source in sources))
    lists, images = scan.library_directories(root)
    folders = {entry['name'] for entry in scan.folders(root) if entry['folder']} if remote else set()
    excluded = {str(Path(path).resolve()) for path in (lists, images, root)} if pc else set()
    has_playlists = 'playlists' in folders if remote else Path(lists).is_dir()
    has_images = 'thumbnails' in folders if remote else Path(images).is_dir()
    artwork = {e['name'].casefold() for e in scan.folders(images) if e['folder']} if has_images else set()
    unclassified, invalid = [], set()
    for entry in scan.folders(lists) if has_playlists else []:
        name = entry['name']
        if entry['folder'] or name.startswith('.') or not name.lower().endswith('.lpl'):
            continue
        path = scan.join(lists, name)
        try:
            content = scan.read(path)
            if content is None:
                raise ValueError('文件不存在')
            document = lpl_codec.loads(content)
            if (any(not isinstance(item.get('path'), str) for item in document['items'])
                    or not isinstance(document.get('default_core_path') or '', str)):
                raise ValueError('游戏列表格式无效')
        except (ValueError, OSError) as error:
            if not pc:
                raise
            invalid.add(name.casefold())
            unclassified.append({'directory': path, 'kind': 'invalid', 'reason': str(error)})
            continue
        documents[name] = document
        originals[name] = mtp.digest(content)
    all_paths = [item.get('path', '') for doc in documents.values() for item in doc.get('items', [])]
    # A locally mounted Android SD card may hold multiple console folders.
    # Propagate only a unique storage prefix evidenced by this card's playlists.
    card_mounts = set()
    if not is_switch and not mtp.is_mtp(root):
        for path in all_paths:
            match = re.match(r'^(/storage/(?:emulated/\d+|[^/]+)|/sdcard)/([^/]+)/', path)
            if match and match[2].casefold() in CONTAINERS:
                card_mounts.add(match[1])
    plans, visited = {}, set()
    missing = []
    if pc:
        for name, doc in documents.items():
            for item in doc['items']:
                checkpoint(cancel_check)
                physical = split_archive(item['path'].replace('\\', '/'))[0]
                if not physical or physical.startswith(('/storage/', '/sdcard/', '//', 'sdmc:/', 'adb:', 'mtp:')):
                    continue
                if re.match('^[A-Za-z]:', physical) and not Path(physical).is_absolute():
                    continue
                target = Path(root) / physical.removeprefix(':/')
                if not target.is_file():
                    missing.append({'playlist': name, 'path': item['path']})
    conflicts = set()
    profiles = scan.profiles().get(root, [])
    discovered, deferred = [], []
    # Mount prefixes learned from profiles and, during preparation, from
    # directories whose Android path is already proven by playlist items. A
    # sibling folder on the same storage then resolves to mount + its parts.
    learned = dict(scan.storage_mounts(root))
    def walk(directory, depth=0, deep=False):
        checkpoint(cancel_check)
        if directory in visited:
            return
        visited.add(directory)
        progress(0, 0, '发现目录：' + directory)
        for entry in scan.folders(directory):
            if not entry['folder']:
                continue
            path = scan.join(directory, entry['name'])
            name = entry['name'].casefold()
            if pc and (path in excluded or name in {'cores', 'assets', 'config', 'database', 'downloads', 'shaders', 'overlays', 'logs', 'backups', 'windows', 'users', 'program files', 'program files (x86)'}):
                continue
            if name.startswith('.') or name in {'bios', 'system', 'saves', 'savestates', 'screenshots'} or name in NON_GAME or (is_switch and name in switch_runtime.SWITCH_NON_GAME_DIRS):
                continue
            system = next((p['system'] for p in profiles if p['directory'] == path), None) or platform(name)
            if not system and (depth or deep) and name not in UNSUPPORTED and name not in CONTAINERS:
                doc = next((doc for n, doc in documents.items() if n[:-4].casefold() == name), {})
                system = infer_collection(path, doc)
            if system:
                discovered.append((path, system))
            elif name in CONTAINERS and depth < 3:
                walk(path, depth + 1, pc)
            elif deep and depth < 4 and name not in UNSUPPORTED and any(e['folder'] for e in scan.folders(path)):
                walk(path, depth + 1, True)
            elif depth or deep:
                label = UNSUPPORTED.get(name)
                if label:
                    unclassified.append({'directory': path, 'kind': 'unsupported', 'label': label,
                                         'reason': label + ' 暂无 Android RetroArch 核心，建议使用专用模拟器'})
                else:
                    unclassified.append({'directory': path, 'kind': 'unknown',
                                         'reason': '目录名称未识别，可使用手动添加指定主机'})
    def prepare(directory, system, deferred_ok=True):
        checkpoint(cancel_check)
        profile = next((p for p in profiles if p['directory'] == directory and p['system'] == system), None)
        filename = profile['playlist_name'] if profile else target_name(directory, system, documents)
        if not filename:
            unclassified.append({'directory': directory, 'kind': 'conflict', 'reason': '多个列表引用此目录'})
            return
        if filename.casefold() in invalid or (folder_name(directory) + '.lpl').casefold() in invalid:
            return
        scan.playlist_name(system, filename)
        old = documents.get(filename, {})
        databases = {(item.get('db_name') or '').removesuffix('.lpl') for item in old.get('items', [])}
        databases.difference_update({'', 'DETECT'})
        conflicting = {db for db in databases if (platform(db) or
                       (system if db == filename[:-4] else None)) != system}
        if conflicting:
            # Only override a wrong database if every entry has an extension
            # exclusive to this platform, and the directory agrees.
            unique = set(scan.SYSTEMS[system][2].split())
            for other, (_, _, exts) in scan.SYSTEMS.items():
                if other != system:
                    unique.difference_update(exts.split())
            if (len(databases) != 1 or platform(folder_name(directory)) != system or
                    any(PurePosixPath(item['path']).suffix.lower()[1:] not in unique for item in old['items'])):
                unclassified.append({'directory': directory, 'kind': 'conflict', 'reason': '列表中的主机归属不一致'})
                return
        core = scan.SYSTEMS[system][0]
        android = ''
        prefix = switch_runtime.playlist_prefix(old) if is_switch else '/'
        if is_switch:
            try:
                android = switch_runtime.to_switch_path(root, directory, prefix=prefix)
            except ValueError:
                unclassified.append({'directory': directory, 'kind': 'android_path',
                                     'reason': '目录必须位于 Switch SD 卡内'})
                return
        elif mtp.is_mtp(directory):
            storage, parts = mtp.parse(directory)[1:]
            suffix = '/' + '/'.join(parts)
            candidates = {p.split(suffix + '/', 1)[0] + suffix for p in all_paths
                          if p.startswith(('/storage/', '/sdcard/')) and p.count(suffix + '/') == 1}
            android = (profile or {}).get('android_directory') or ''
            if not android and storage in learned:
                android = learned[storage] + suffix
            if not android and len(candidates) == 1:
                android = next(iter(candidates))
            if not android:
                if deferred_ok:
                    deferred.append((directory, system))
                else:
                    unclassified.append({'directory': directory, 'kind': 'android_path',
                                         'reason': '需要确认掌机实际启动路径；请通过手动添加设置一次'})
                return
            if android.endswith(suffix):
                learned.setdefault(storage, android[:-len(suffix)])
        else:
            # An Android SD card in a reader must retain its on-device mount.
            suffix = '/' + Path(directory).relative_to(Path(root).parent).as_posix() if Path(directory).is_relative_to(Path(root).parent) else ''
            mounts = {p.split(suffix + '/', 1)[0] for p in all_paths if suffix and
                      p.startswith(('/storage/', '/sdcard/')) and suffix + '/' in p}
            if not mounts and suffix:
                mounts = card_mounts
            if len(mounts) == 1:
                android = next(iter(mounts)) + suffix
            elif mounts:
                unclassified.append({'directory': directory, 'kind': 'android_path', 'reason': '多个启动路径'})
                return
        default_core, core_name, obsolete = core_settings(root, old, system, prefix, is_switch,
            not is_switch and (mtp.is_mtp(root) or bool(android)), profile)
        config = dict(root=root, directory=directory, system=system, core_id=core,
            core_path=default_core, extensions=scan.SYSTEMS[system][2], recursive=True,
            dat_path='', dat_filter=False, android_directory=android, abi=abi, playlist_name=filename)
        if profile:
            config.update(profile)
            config.update(core_path=default_core, android_directory=android)
        config['suggested'] = profile is None and not old
        # Retain an existing custom thumbnail namespace. Changing db_name
        # would hide the user's local artwork.
        db = next(iter(databases), filename[:-4])
        database = db if not conflicting and len(databases) <= 1 and db.casefold() in artwork else system
        repair = dict(database=database + '.lpl', core_path=default_core, core_name=core_name,
                      replace_core=obsolete, dedicated=filename[:-4].casefold() == folder_name(directory).casefold())
        plan = scan.preview(config, progress, cancel_check, repair=repair)
        if plan['expected'] != originals.get(filename) or plan['target'] != scan.join(lists, filename):
            raise RuntimeError('列表已变化，请重新扫描预览')
        plan['core_changed'] = bool(old and (plan['matched'] or plan['added']) and
            ((old.get('default_core_path') or 'DETECT') != default_core or
             (old.get('default_core_name') or 'DETECT') != core_name))
        plan['needs_core'] = default_core == 'DETECT'
        plan['unverified_core'] = not is_switch and bool(android)
        target = plan['target']
        if target in conflicts:
            return
        if target not in plans:
            plans[target] = plan
        else:
            merged = plans[target]
            # When multiple storage roots claim the same broken entry,
            # neither scan is entitled to choose the replacement.
            overlap = merged['matched'] & plan['matched']
            if any(merged['document']['items'][i]['path'] != plan['document']['items'][i]['path'] for i in overlap):
                conflicts.add(target)
                del plans[target]
                unclassified.append({'directory': directory, 'kind': 'conflict', 'reason': '多个目录匹配同一条目'})
                return
            for index, fields in plan['changed'].items():
                merged['document']['items'][index] = plan['document']['items'][index]
                merged['changed'][index] = fields
            merged['matched'].update(plan['matched'])
            merged['uncertain'].update(plan['uncertain'])
            merged['core_changed'] |= plan['core_changed']
            existing = {item['path'] for item in merged['document']['items']}
            added = [item for item in plan['added'] if item['path'] not in existing]
            merged['added'].extend(added)
            merged['document']['items'].extend(added)
            merged['skipped'] += plan['skipped']
            seen_duplicates = {dup['path'] for dup in merged.get('format_duplicates', [])}
            for dup in plan.get('format_duplicates', []):
                if dup['path'] not in seen_duplicates:
                    merged.setdefault('format_duplicates', []).append(dup)
                    seen_duplicates.add(dup['path'])
        combined = plans[target]
        combined['can_apply'] = bool(combined['added'] or combined['changed'] or combined['core_changed'])
    for source in sources:
        system = platform(folder_name(source))
        if pc and not system and source != str(Path(root).resolve()) and Path(source) != Path(root).parent:
            # A manually chosen, flat collection may have no recognizable folder name.
            if not any(entry['folder'] for entry in scan.folders(source)):
                system = infer_collection(source, {})
        if system:
            discovered.append((source, system))
        else:
            deep = pc and Path(source) not in (Path(root).parent, Path.home(), Path(Path(source).anchor))
            walk(source, deep=deep)
    # Mounts proven while preparing early directories unblock their siblings,
    # so deferred directories are prepared once every mount is known.
    abi = next((p.get('abi') for p in profiles if p.get('abi')), 'arm64-v8a')
    for directory, system in discovered:
        prepare(directory, system)
    for directory, system in deferred:
        prepare(directory, system, deferred_ok=False)
    for plan in plans.values():
        plan['uncertain'].difference_update(plan['matched'])
    return {'root': root, 'plans': plans, 'missing': missing, 'unclassified': unclassified,
            'backups': scan_backups.available(root, originals)}


def infer(root, directory):
    """Best-effort import context for a browsed folder: console, playlist filename, launch directory."""
    if not isinstance(root, str) or not isinstance(directory, str) or not root or not directory:
        return {}
    profile = next((p for p in reversed(scan.profiles().get(root, []))
                    if p['directory'] == directory and p['system'] in scan.SYSTEMS), None)
    system = profile['system'] if profile else None
    if not system:
        try:
            parts = mtp.parse(directory)[2] if mtp.is_mtp(directory) else [Path(directory).name]
            name = parts[-1].casefold() if parts else ''
        except ValueError:
            name = ''
        system = platform(name)
    if not system:
        return {}
    leaf = folder_name(directory)
    filename = leaf + '.lpl' if leaf.casefold() not in ALIASES and platform(leaf) else None
    result = {'system': system, 'playlist_name': (profile or {}).get('playlist_name') or scan.playlist_name(system, filename)}
    if profile and profile.get('android_directory'):
        result['android_directory'] = profile['android_directory']
    else:
        try:
            result.update(scan.hints(root, system, directory, result['playlist_name']))
        except ValueError:
            pass
    return result


def public_result(result):
    return {'missing': result.get('missing', []), 'backups': [{'name': name, 'time': info['path'].parent.name[:19]}
                        for name, info in result.get('backups', {}).items() if info['digest'] != info['expected']],
            'rows': [{'system': plan['config']['system'], 'name': plan['config']['playlist_name'][:-4],
                      'repaired': len(plan['changed']), 'uncertain': len(plan['uncertain']),
                      'cores': sum('core' in fields for fields in plan['changed'].values()),
                      'paths': sum('path' in fields for fields in plan['changed'].values()),
                      'databases': sum('database' in fields for fields in plan['changed'].values()),
                      'core_changed': plan['core_changed'], 'needs_core': plan['needs_core'],
                      'unverified_core': plan['unverified_core'],
                      'core_path': plan['document']['default_core_path'], 'added': len(plan['added']),
                      'new_paths': [item['path'] for item in plan['added']], 'retained': plan['retained'], 'skipped': plan['skipped'], 'target': target,
                      'format_duplicates': plan.get('format_duplicates', []),
                      'suggested': bool(plan['config'].get('suggested')),
                      'core': scan.CORE_NAMES.get(plan['config']['core_id'], plan['config']['core_id'])}
                     for target, plan in result['plans'].items()], 'unclassified': result['unclassified']}


def apply(result, targets, progress=lambda *args: None, cancel_check=None, replace_duplicates=None):
    targets = list(dict.fromkeys(list(targets) + [target for target in (replace_duplicates or {}) if target not in targets]))
    replace_duplicates = replace_duplicates or {}
    completed = []
    scope = {}
    for index, target in enumerate(targets):
        checkpoint(cancel_check)
        plan = result['plans'][target]
        replacements = list(replace_duplicates.get(target) or [])
        if plan['can_apply'] or replacements:
            if scan.playlist_target(plan['config']['root'], plan['config']['playlist_name']) != target:
                raise RuntimeError('列表目录已变化，请重新扫描预览')
            progress(index, len(targets), '导入：' + plan['config']['playlist_name'])
            if plan['expected'] is not None:
                before = scan.read(target)
                if mtp.digest(before) != plan['expected']:
                    raise RuntimeError('列表已变化，请重新扫描预览')
                scan_backups.snapshot(plan['config']['root'], plan['config']['playlist_name'], before)
            outcome = scan.apply(plan, replace_paths=replacements)
            completed.append(outcome)
            if outcome['completion_entries']:
                scope[target] = outcome['completion_entries']
    outcome = {'playlists': completed, 'added': sum(p['added'] for p in completed),
               'repaired': sum(p['repaired'] for p in completed),
               'replaced': sum(p.get('replaced', 0) for p in completed), 'completion_scope':scope}
    cores = stage_cores(result, targets, progress, cancel_check)
    if cores:
        outcome['cores'] = cores
    return outcome


def stage_cores(result, targets, progress, cancel_check):
    """Freshly suggested systems get their recommended core staged on the
    handheld (Download/RetroArchAssistant-cores) so RetroArch's installer can
    pick it up. Staging is best-effort — a download failure never fails the
    import. Existing systems keep their own configured cores."""
    roots = {result['plans'][target]['config']['root'] for target in targets}
    root = next(iter(roots), '')
    if not mtp.is_mtp(root) or switch_runtime.is_switch_root(root):
        return []
    needed = []
    for target in targets:
        config = result['plans'][target]['config']
        if config.get('suggested') and config['core_id'] not in needed:
            needed.append(config['core_id'])
    if not needed:
        return []
    import core_catalog
    abi = next((p.get('abi') for p in scan.profiles().get(root, []) if p.get('abi')), 'arm64-v8a')
    serial, storage, _ = mtp.parse(root)
    try:
        staged_dir = mtp.uri(serial, storage, 'Download/RetroArchAssistant-cores')
        present = {entry['name'] for entry in scan.folders(staged_dir)}
    except Exception:
        present = set()
    def megabytes(value):
        return f'{value / 1048576:.1f} MB'
    cores = []
    for index, core in enumerate(needed):
        checkpoint(cancel_check)
        name = scan.CORE_NAMES.get(core, core).split('（')[0]
        filename = core + '_libretro_android.so'
        if filename in present:
            cores.append({'core_id': core, 'name': name, 'status': 'present',
                          'message': '核心文件已在掌机，RetroArch 中可直接安装'})
            continue
        try:
            if not core_catalog.cached(core, abi):
                progress(index, len(needed), '下载推荐核心：' + name)
                core_catalog.download(core, abi, on_bytes=lambda done, total:
                    progress(index, len(needed), '下载推荐核心：' + name + ' · ' + megabytes(done)
                             + (' / ' + megabytes(total) if total else '')))
            progress(index, len(needed), '传输推荐核心：' + name)
            outcome = core_catalog.transfer(core, abi, root)
            present.add(filename)
            cores.append({'core_id': core, 'name': name, 'status': 'staged', 'message': outcome['message']})
        except Exception as error:
            cores.append({'core_id': core, 'name': name, 'status': 'failed', 'message': str(error)})
    return cores
