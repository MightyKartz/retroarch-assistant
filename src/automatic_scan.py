"""Discover supported console folders; review incremental playlist imports before writing."""
import json
from pathlib import Path
import content_scan as scan
import mtp_runtime as mtp
import switch_runtime
from task_control import checkpoint

ALIASES = {
    'nes': 'Nintendo - Nintendo Entertainment System', 'fc': 'Nintendo - Nintendo Entertainment System',
    'snes': 'Nintendo - Super Nintendo Entertainment System', 'sfc': 'Nintendo - Super Nintendo Entertainment System',
    'gb': 'Nintendo - Game Boy', 'gbc': 'Nintendo - Game Boy Color', 'gba': 'Nintendo - Game Boy Advance',
    'md': 'Sega - Mega Drive - Genesis', 'genesis': 'Sega - Mega Drive - Genesis', 'megadrive': 'Sega - Mega Drive - Genesis',
    'ss': 'Sega - Saturn', 'saturn': 'Sega - Saturn', 'ps': 'Sony - PlayStation', 'ps1': 'Sony - PlayStation', 'psx': 'Sony - PlayStation',
    'fbneo': 'FBNeo - Arcade Games', 'mame': 'MAME',
    'n64': 'Nintendo - Nintendo 64', 'nintendo64': 'Nintendo - Nintendo 64',
    'nds': 'Nintendo - Nintendo DS', 'ds': 'Nintendo - Nintendo DS',
    'gc': 'Nintendo - GameCube', 'ngc': 'Nintendo - GameCube', 'gamecube': 'Nintendo - GameCube',
    'wii': 'Nintendo - Wii',
    'vb': 'Nintendo - Virtual Boy', 'virtualboy': 'Nintendo - Virtual Boy',
    'pce': 'NEC - PC Engine - TurboGrafx 16', 'pcengine': 'NEC - PC Engine - TurboGrafx 16', 'tg16': 'NEC - PC Engine - TurboGrafx 16',
    'pce-cd': 'NEC - PC Engine CD - TurboGrafx-CD', 'pcecd': 'NEC - PC Engine CD - TurboGrafx-CD',
    'tgcd': 'NEC - PC Engine CD - TurboGrafx-CD', 'tg-cd': 'NEC - PC Engine CD - TurboGrafx-CD',
    'pcfx': 'NEC - PC-FX',
    'dc': 'Sega - Dreamcast', 'dreamcast': 'Sega - Dreamcast',
    'segacd': 'Sega - Mega-CD - Sega CD', 'megacd': 'Sega - Mega-CD - Sega CD', 'mega-cd': 'Sega - Mega-CD - Sega CD',
    'sega-cd': 'Sega - Mega-CD - Sega CD', 'scd': 'Sega - Mega-CD - Sega CD',
    '32x': 'Sega - 32X', 'sega32x': 'Sega - 32X',
    'gg': 'Sega - Game Gear', 'gamegear': 'Sega - Game Gear',
    'sms': 'Sega - Master System - Mark III', 'mastersystem': 'Sega - Master System - Mark III',
    'psp': 'Sony - PlayStation Portable',
    'ngp': 'SNK - Neo Geo Pocket', 'ngpc': 'SNK - Neo Geo Pocket - Color', 'neogeopocket': 'SNK - Neo Geo Pocket - Color',
    'neogeocd': 'SNK - Neo Geo CD', 'ngcd': 'SNK - Neo Geo CD',
    'ws': 'Bandai - WonderSwan', 'wsc': 'Bandai - WonderSwan - Color', 'wswan': 'Bandai - WonderSwan - Color', 'wonderswan': 'Bandai - WonderSwan - Color',
    'lynx': 'Atari - Lynx', 'atarilynx': 'Atari - Lynx',
    'a7800': 'Atari - 7800', '7800': 'Atari - 7800', 'atari7800': 'Atari - 7800',
    'a2600': 'Atari - 2600', '2600': 'Atari - 2600', 'atari2600': 'Atari - 2600', 'vcs': 'Atari - 2600',
    'fba': 'FBNeo - Arcade Games', 'fbalpha': 'FBNeo - Arcade Games', 'neogeo': 'FBNeo - Arcade Games',
    'arcade': 'FBNeo - Arcade Games', 'cps1': 'FBNeo - Arcade Games', 'cps2': 'FBNeo - Arcade Games', 'cps3': 'FBNeo - Arcade Games',
    'msx': 'Microsoft - MSX2', 'msx2': 'Microsoft - MSX2',
    'pc98': 'NEC - PC-98', 'pc-98': 'NEC - PC-98',
    'dos': 'DOS', 'msdos': 'DOS', 'ms-dos': 'DOS',
}
CONTAINERS = {'roms', 'rom', 'games', 'game', 'emulation'}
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


def preview(root, sources, progress=lambda *args: None, cancel_check=None):
    is_switch = switch_runtime.is_switch_root(root)
    documents = {}
    has_playlists = any(entry['folder'] and entry['name'] == 'playlists' for entry in scan.folders(root))
    for entry in scan.folders(scan.join(root, 'playlists')) if has_playlists else []:
        if not entry['folder'] and entry['name'].endswith('.lpl'):
            content = scan.read(scan.join(root, 'playlists', entry['name']))
            document = json.loads(content.decode('utf-8-sig'))
            documents[entry['name']] = document
    all_paths = [item.get('path', '') for doc in documents.values() for item in doc.get('items', [])]
    plans, unclassified, visited = {}, [], set()
    profiles = scan.profiles().get(root, [])
    discovered, deferred = [], []
    # Mount prefixes learned from profiles and, during preparation, from
    # directories whose Android path is already proven by playlist items. A
    # sibling folder on the same storage then resolves to mount + its parts.
    learned = dict(scan.storage_mounts(root))
    def walk(directory, depth=0):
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
            if name.startswith('.') or name in {'bios', 'system', 'saves', 'savestates', 'screenshots'} or name in NON_GAME or (is_switch and name in switch_runtime.SWITCH_NON_GAME_DIRS):
                continue
            system = ALIASES.get(name) or next((s for s in scan.SYSTEMS if s.casefold() == name), None)
            if system:
                discovered.append((path, system))
            elif name in CONTAINERS and depth < 3:
                walk(path, depth + 1)
            elif depth:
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
        if profile:
            filename = profile['playlist_name']
            old = documents.get(filename, {})
        else:
            filename, old = next(
                ((name, doc) for name, doc in documents.items()
                 if name == system + '.lpl' or ALIASES.get(name[:-4].casefold()) == system
                 or any(item.get('db_name') == system + '.lpl' for item in doc.get('items', []))),
                (system + '.lpl', {}),
            )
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
            android = profile['android_directory'] if profile else next(iter(candidates)) if len(candidates) == 1 else ''
            if android and android.endswith(suffix):
                learned.setdefault(storage, android[:-len(suffix)])
            elif not android:
                mount = learned.get(storage)
                if mount:
                    android = mount + suffix
                elif deferred_ok:
                    deferred.append((directory, system))
                    return
                else:
                    unclassified.append({'directory': directory, 'kind': 'android_path',
                                         'reason': '需要确认掌机实际启动路径；请通过手动添加设置一次'})
                    return
        default_core = old.get('default_core_path') or 'DETECT'
        if is_switch and default_core == 'DETECT':
            default_core = switch_runtime.find_core_on_sd(root, core, prefix=prefix) or 'DETECT'
        config = dict(profile) if profile else dict(root=root, directory=directory, system=system, core_id=core,
            core_path=default_core, extensions=scan.SYSTEMS[system][2], recursive=True,
            dat_path='', dat_filter=False, android_directory=android, abi=abi, playlist_name=filename)
        # Suggested = fresh console folder with neither a saved profile nor an
        # existing playlist — the flag must be recomputed each scan, never
        # persisted via the profile saved by scan.apply.
        config['suggested'] = profile is None and not old
        plan = scan.preview(config, progress, cancel_check)
        plan['document']['default_core_path'] = old.get('default_core_path') or default_core
        plan['document']['default_core_name'] = old.get('default_core_name') or 'DETECT'
        target = plan['target']
        if target not in plans:
            plans[target] = plan
        else:
            merged = plans[target]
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
        plans[target]['can_apply'] = bool(plans[target]['added'])
    for source in sources:
        name = (mtp.parse(source)[2][-1] if mtp.is_mtp(source) and mtp.parse(source)[2] else Path(source).name).casefold()
        if name in ALIASES:
            discovered.append((source, ALIASES[name]))
        else:
            walk(source)
    # Mounts proven while preparing early directories unblock their siblings,
    # so deferred directories are prepared once every mount is known.
    abi = next((p.get('abi') for p in profiles if p.get('abi')), 'arm64-v8a')
    for directory, system in discovered:
        prepare(directory, system)
    for directory, system in deferred:
        prepare(directory, system, deferred_ok=False)
    return {'plans': plans, 'unclassified': unclassified}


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
        system = ALIASES.get(name) or next((s for s in scan.SYSTEMS if s.casefold() == name), None)
    if not system:
        return {}
    result = {'system': system, 'playlist_name': (profile or {}).get('playlist_name') or scan.playlist_name(system)}
    if profile and profile.get('android_directory'):
        result['android_directory'] = profile['android_directory']
    else:
        try:
            result.update(scan.hints(root, system, directory, result['playlist_name']))
        except ValueError:
            pass
    return result


def public_result(result):
    return {'rows': [{'system': plan['config']['system'], 'added': len(plan['added']),
                      'retained': plan['retained'], 'skipped': plan['skipped'], 'target': target,
                      'format_duplicates': plan.get('format_duplicates', []),
                      'suggested': bool(plan['config'].get('suggested')),
                      'core': scan.CORE_NAMES.get(plan['config']['core_id'], plan['config']['core_id'])}
                     for target, plan in result['plans'].items()], 'unclassified': result['unclassified']}


def apply(result, targets, progress=lambda *args: None, cancel_check=None, replace_duplicates=None):
    targets = list(dict.fromkeys(list(targets) + [target for target in (replace_duplicates or {}) if target not in targets]))
    replace_duplicates = replace_duplicates or {}
    completed = []
    applied = []
    for index, target in enumerate(targets):
        checkpoint(cancel_check)
        plan = result['plans'][target]
        replacements = list(replace_duplicates.get(target) or [])
        if plan['can_apply'] or replacements:
            progress(index, len(targets), '导入：' + plan['config']['playlist_name'])
            outcome = scan.apply(plan, replace_paths=replacements)
            completed.append(outcome)
            applied.append(target)
    scope = {}
    for target in applied:
        plan = result['plans'][target]
        added = {row['path'] for row in plan['added']}
        entries = [{'index':index, 'path':row['path']} for index, row in enumerate(plan['document']['items']) if row['path'] in added]
        if entries: scope[target] = entries
    outcome = {'playlists': completed, 'added': sum(p['added'] for p in completed),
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
