"""Directory-based incremental playlist imports, independent of name/artwork repair."""
import copy
import hashlib
import json
import lpl_codec
import posixpath
from pathlib import Path, PurePosixPath
import re
import sys
import xml.etree.ElementTree as ET

import app_paths
import mtp_runtime as mtp
import rom_paths
import switch_runtime
from safe_io import atomic_write_bytes, atomic_write_json, file_lock
from task_control import checkpoint
from system_resources import is_system_resource

# Retained originals (".plcn-old-<hex>") and mid-operation staging dirs
# (".plcn-<hex>") are app-generated — a recursive scan must not surface them
# as new games. The 32-hex suffix matches only our own retention naming.
_RETAINED_NAME = re.compile(r'\.plcn-(?:old-)?[0-9a-f]{32}$')

def _app_retained(name):
    return bool(_RETAINED_NAME.search(name))

# Defaults are product recommendations, not hardware performance guarantees.
SYSTEMS = {
    'Nintendo - Nintendo Entertainment System': ('nestopia', 'Nestopia UE', 'nes fds unf unif zip 7z'),
    'Nintendo - Super Nintendo Entertainment System': ('snes9x', 'Snes9x', 'sfc smc zip 7z'),
    'Nintendo - Game Boy': ('gambatte', 'Gambatte', 'gb zip 7z'),
    'Nintendo - Game Boy Color': ('gambatte', 'Gambatte', 'gb gbc zip 7z'),
    'Nintendo - Game Boy Advance': ('mgba', 'mGBA', 'gba zip 7z'),
    'Sega - Mega Drive - Genesis': ('genesis_plus_gx', 'Genesis Plus GX', 'md gen smd bin zip 7z'),
    'Sony - PlayStation': ('pcsx_rearmed', 'PCSX ReARMed', 'cue chd m3u pbp ccd'),
    'Sega - Saturn': ('mednafen_saturn', 'Beetle Saturn（需验证掌机性能）', 'cue chd m3u ccd toc'),
    'FBNeo - Arcade Games': ('fbneo', 'FinalBurn Neo（需匹配 ROM 集）', 'zip 7z'),
    'MAME': ('mame2003_plus', 'MAME 2003-Plus（仅适用于匹配的 ROM 集）', 'zip 7z'),
    'Nintendo - Nintendo 64': ('mupen64plus_next', 'Mupen64Plus-Next', 'n64 z64 v64 zip 7z'),
    'Nintendo - Nintendo DS': ('melonds', 'melonDS', 'nds zip 7z'),
    'Nintendo - GameCube': ('dolphin', 'Dolphin（需较强掌机性能）', 'gcm iso gcz ciso rvz'),
    'Nintendo - Wii': ('dolphin', 'Dolphin（需较强掌机性能）', 'iso gcz rvz wbfs'),
    'Nintendo - Virtual Boy': ('mednafen_vb', 'Beetle VB', 'vb vboy zip 7z'),
    'NEC - PC Engine - TurboGrafx 16': ('mednafen_pce_fast', 'Beetle PCE Fast', 'pce zip 7z'),
    'NEC - PC Engine CD - TurboGrafx-CD': ('mednafen_pce', 'Beetle PCE（需验证掌机性能）', 'cue chd ccd toc m3u'),
    'NEC - PC-FX': ('mednafen_pcfx', 'Beetle PC-FX（需验证掌机性能）', 'cue chd ccd toc m3u'),
    'Sega - Dreamcast': ('flycast', 'Flycast（需较强掌机性能）', 'cdi gdi chd cue m3u'),
    'Sega - Mega-CD - Sega CD': ('genesis_plus_gx', 'Genesis Plus GX', 'cue chd iso ccd m3u'),
    'Sega - 32X': ('picodrive', 'PicoDrive', '32x zip 7z'),
    'Sega - Game Gear': ('genesis_plus_gx', 'Genesis Plus GX', 'gg zip 7z'),
    'Sega - Master System - Mark III': ('genesis_plus_gx', 'Genesis Plus GX', 'sms zip 7z'),
    'Sony - PlayStation Portable': ('ppsspp', 'PPSSPP（需较强掌机性能）', 'iso cso pbp chd'),
    'SNK - Neo Geo Pocket': ('mednafen_ngp', 'Beetle NeoPop', 'ngp zip 7z'),
    'SNK - Neo Geo Pocket - Color': ('mednafen_ngp', 'Beetle NeoPop', 'ngp ngc ngpc zip 7z'),
    'SNK - Neo Geo CD': ('neocd', 'NeoCD', 'cue chd ccd m3u'),
    'Bandai - WonderSwan': ('mednafen_wswan', 'Beetle WonderSwan', 'ws zip 7z'),
    'Bandai - WonderSwan - Color': ('mednafen_wswan', 'Beetle WonderSwan', 'ws wsc zip 7z'),
    'Atari - Lynx': ('handy', 'Handy', 'lnx zip 7z'),
    'Atari - 7800': ('prosystem', 'ProSystem', 'a78 zip 7z'),
    'Atari - 2600': ('stella2014', 'Stella 2014', 'a26 bin zip 7z'),
    'Microsoft - MSX2': ('bluemsx', 'blueMSX', 'rom mx1 mx2 dsk cas zip 7z'),
    'NEC - PC-98': ('np2kai', 'Neko Project II Kai', 'd88 fdd hdi hdm 2hd dup zip 7z'),
    'DOS': ('dosbox_pure', 'DOSBox Pure', 'dosz zip exe bat conf'),
}
CORE_NAMES = {value[0]: value[1] for value in SYSTEMS.values()}
CORE_NAMES.update({'mesen': 'Mesen', 'fceumm': 'FCEUmm', 'sameboy': 'SameBoy',
                   'gpsp': 'gpSP', 'swanstation': 'SwanStation', 'yabause': 'Yabause',
                   'mamearcade': 'MAME（当前版，需匹配 ROM 集）', 'mame2010': 'MAME 2010',
                   'parallel_n64': 'ParaLLEl N64', 'desmume': 'DeSmuME',
                   'mednafen_supergrafx': 'Beetle SuperGrafx', 'race': 'RACE',
                   'smsplus': 'SMS Plus GX', 'stella': 'Stella', 'yabasanshiro': 'YabaSanshiro',
                   'fmsx': 'fMSX'})
ALTERNATIVES = {
    'nestopia': ['nestopia', 'mesen', 'fceumm'], 'gambatte': ['gambatte', 'sameboy'],
    'mgba': ['mgba', 'gpsp'], 'pcsx_rearmed': ['pcsx_rearmed', 'swanstation'],
    'mednafen_saturn': ['mednafen_saturn', 'yabause', 'yabasanshiro'],
    'mame2003_plus': ['mame2003_plus', 'mame2010', 'mamearcade'],
    'mupen64plus_next': ['mupen64plus_next', 'parallel_n64'],
    'melonds': ['melonds', 'desmume'],
    'mednafen_pce_fast': ['mednafen_pce_fast', 'mednafen_pce', 'mednafen_supergrafx'],
    'mednafen_ngp': ['mednafen_ngp', 'race'],
    'stella2014': ['stella2014', 'stella'],
    'bluemsx': ['bluemsx', 'fmsx'],
}


def join(root, *parts):
    return mtp.join(root, *parts) if mtp.is_mtp(root) else str(Path(root).joinpath(*parts))


def library_directories(root):
    if mtp.is_mtp(root):
        return join(root, 'playlists'), join(root, 'thumbnails')
    from retroarch_scanner import local_layout
    lists, images = local_layout(Path(root))
    return str(lists or Path(root) / 'playlists'), str(images)


def playlist_target(root, filename):
    return join(library_directories(root)[0], filename)


def read(path):
    if mtp.is_mtp(path):
        return mtp.read(path)
    target = Path(path)
    return target.read_bytes() if target.exists() else None


def folders(path):
    if mtp.is_mtp(path):
        return mtp.directory_listing(path)
    entries = []
    for p in Path(path).iterdir():
        if p.is_symlink() or (hasattr(p, 'is_junction') and p.is_junction()):
            continue
        try:
            is_dir = p.is_dir()
            entries.append({'name': p.name, 'folder': is_dir, 'size': 0 if is_dir else p.stat().st_size})
        except FileNotFoundError:
            # An entry removed mid-scan is skipped, not reported as an error.
            pass
    return entries


def browse(path):
    if mtp.is_mtp(path):
        serial, storage, parts = mtp.parse(path)
        parent = mtp.uri(serial, storage, '/'.join(parts[:-1]))
    else:
        path = str(Path(path).expanduser().resolve())
        parent = str(Path(path).parent)
    entries = folders(path)
    return {'path': path, 'parent': parent, 'directories': [
        {'name': entry['name'], 'path': join(path, entry['name'])}
        for entry in sorted(entries, key=lambda e: e['name'].casefold()) if entry['folder']]}


def profiles_path():
    return app_paths.user_data_dir() / 'scan_profiles.json'


def profiles():
    path = profiles_path()
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}


def setup(root):
    if not isinstance(root, str) or not root or root.startswith('adb://'):
        raise ValueError('请选择本地或文件传输游戏库')
    is_switch = switch_runtime.is_switch_root(root)
    if mtp.is_mtp(root):
        serial, storage, _ = mtp.parse(root)
        browse_root = switch_runtime.sd_root(root) if is_switch else mtp.uri(serial, storage)
    else:
        root = str(Path(root).expanduser().resolve())
        browse_root = switch_runtime.sd_root(root) if is_switch else str(Path(root).parent)
    configuration = read(join(root, 'retroarch.cfg'))
    cfg = dict(re.findall(r'^\s*(\w+)\s*=\s*"([^"\n]*)"', configuration.decode('utf-8-sig') if configuration else '', re.M))
    return {'root': root, 'browse_root': browse_root, 'profiles': profiles().get(root, []),
            'core_directory': cfg.get('libretro_directory') or ('/retroarch/cores' if is_switch else ''),
            'systems': [{'name': system, 'extensions': ext, 'recommended': core,
                         'cores': [{'id': c, 'name': CORE_NAMES[c]} for c in ALTERNATIVES.get(core, [core])]}
                        for system, (core, name, ext) in SYSTEMS.items()],
            'android': mtp.is_mtp(root) and not is_switch, 'switch': is_switch,
            'core_suffix': '_libnx.nro' if is_switch else '_android.so' if mtp.is_mtp(root) else '.dll' if sys.platform == 'win32' else '.dylib' if sys.platform == 'darwin' else '.so'}


def playlist_name(system, value=None):
    filename = value or system + '.lpl'
    if not isinstance(filename, str) or not filename.lower().endswith('.lpl') or any(char in filename for char in '/\\\x00\n\r') or filename.startswith('.'):
        raise ValueError('目标列表必须是当前 playlists 目录中的 .lpl 文件名')
    return filename


def validate(payload):
    for key in ('dat_path', 'android_directory', 'abi', 'playlist_name'):
        if not isinstance(payload.get(key, ''), str):
            raise ValueError('扫描配置字段无效')
    fields = ['root', 'directory', 'system', 'core_id', 'core_path', 'extensions']
    if any(not isinstance(payload.get(key), str) or not payload[key].strip() for key in fields):
        raise ValueError('请指定游戏目录、主机、核心、核心路径及扫描格式')
    config = {key: payload[key].strip() for key in fields}
    if config['root'].startswith('adb://') or config['directory'].startswith('adb://'):
        raise ValueError('目录导入请使用文件传输连接或本地目录')
    if config['system'] not in SYSTEMS:
        raise ValueError('不支持的主机')
    filename = playlist_name(config['system'], payload.get('playlist_name'))
    config['playlist_name'] = filename
    default = SYSTEMS[config['system']][0]
    if config['core_id'] not in ALTERNATIVES.get(default, [default]):
        raise ValueError('核心不属于所选主机')
    config.update(abi=payload.get('abi', '').strip(), recursive=payload.get('recursive', True), dat_path=payload.get('dat_path', '').strip(),
                  dat_filter=payload.get('dat_filter', False), android_directory=payload.get('android_directory', '').strip())
    if not isinstance(config['recursive'], bool) or not isinstance(config['dat_filter'], bool):
        raise ValueError('扫描开关无效')
    extensions = config['extensions'].lower().split()
    if any(not re.fullmatch(r'[a-z0-9]+', ext) for ext in extensions):
        raise ValueError('文件格式请用空格分隔，不带点号')
    config['extensions'] = ' '.join(dict.fromkeys(extensions))
    remote = mtp.is_mtp(config['root'])
    is_switch = switch_runtime.is_switch_root(config['root'])
    if is_switch:
        if remote:
            if not mtp.is_mtp(config['directory']) or mtp.parse(config['directory'])[0] != mtp.parse(config['root'])[0]:
                raise ValueError('目录或文件必须位于同一 Switch SD 卡内')
        else:
            config['root'] = str(Path(config['root']).expanduser().resolve())
            config['directory'] = str(Path(config['directory']).expanduser().resolve())
        requested_prefix = 'sdmc:/' if config['android_directory'].lower().startswith('sdmc:/') else '/'
        switch_dir = switch_runtime.to_switch_path(config['root'], config['directory'], prefix=requested_prefix)
        config['android_directory'] = switch_dir

        raw_core = config['core_path'].strip()
        core_prefix = 'sdmc:/' if raw_core.lower().startswith('sdmc:/') else '/'
        if raw_core.lower().startswith('sdmc:/'):
            logical_core = raw_core
        else:
            try:
                logical_core = switch_runtime.to_switch_path(config['root'], raw_core, prefix=core_prefix)
            except ValueError:
                if not switch_runtime.is_switch_logical_path(raw_core):
                    raise ValueError('核心文件必须位于 Switch SD 卡内')
                logical_core = raw_core
        physical_core = switch_runtime.to_physical_path(config['root'], logical_core)
        if physical_core is None:
            raise ValueError('核心文件必须位于 Switch SD 卡内')
        if remote:
            entry = mtp.stat_file(physical_core)
            if not entry or entry.get('folder'):
                raise ValueError('所选核心文件不存在，请先安装核心')
        elif not Path(physical_core).is_file():
            raise ValueError('所选核心文件不存在，请先安装核心')
        config['core_path'] = logical_core
        if remote and config['dat_path'] and (not mtp.is_mtp(config['dat_path']) or mtp.parse(config['dat_path'])[0] != mtp.parse(config['root'])[0]):
            raise ValueError('DAT 必须属于当前掌机')
    elif remote:
        serial, storage, _ = mtp.parse(config['root'])
        if mtp.parse(config['directory'])[0] != serial:
            raise ValueError('游戏目录必须属于当前掌机')
        if not config['android_directory'].startswith('/storage/') and not config['android_directory'].startswith('/sdcard/'):
            raise ValueError('请填写掌机中的实际游戏目录，例如 /storage/卡号/Roms/SS')
        if not config['core_path'].startswith('/') or not config['core_path'].endswith('.so'):
            raise ValueError('请填写掌机中已安装核心的完整 .so 路径')
        if config['dat_path'] and mtp.parse(config['dat_path'])[0] != serial:
            raise ValueError('DAT 必须属于当前掌机')
    else:
        for key in ('root', 'directory', 'core_path'):
            config[key] = str(Path(config[key]).expanduser().resolve())
        if not Path(config['core_path']).is_file():
            raise ValueError('所选核心文件不存在，请先安装核心')
    if PurePosixPath(config['core_path'].replace('\\', '/')).name not in {config['core_id'] + '_libretro' + suffix
            for suffix in ('.so', '_android.so', '_libnx.nro', '.dll', '.dylib')}:
        raise ValueError('核心文件名与所选核心不一致')
    if config['dat_filter'] and not config['dat_path']:
        raise ValueError('启用 DAT 过滤时必须选择 DAT 文件')
    if remote and not is_switch and any(part in {'.', '..'} for part in config['android_directory'].split('/')):
        raise ValueError('掌机启动目录不能包含相对路径')
    if config['system'] == 'MAME' and not config['dat_path']:
        raise ValueError('MAME 请指定与核心和 ROM 集匹配的 DAT 文件')
    return config


def _format_identity(path, is_remote=False):
    normalized = str(path or '').replace('\\', '/')
    physical = rom_paths.split_archive(normalized)[0]
    if not is_remote:
        physical = str(Path(physical).resolve())
    suffix = PurePosixPath(physical).suffix.lower()
    if suffix in rom_paths.DISC_SUFFIXES | {'.ccd', '.toc', '.pbp'}:
        return str(PurePosixPath(physical).parent) + '/' + rom_paths._disc_title(physical).casefold()
    return str(PurePosixPath(physical).parent) + '/' + PurePosixPath(physical).stem.casefold()


def preview(config, progress=lambda *args: None, cancel_check=None, *, repair=None):
    system = config['system']
    target = playlist_target(config['root'], config['playlist_name'])
    original = read(target)
    document = lpl_codec.loads(original) if original else {'version': '1.5', 'items': []}
    if not isinstance(document, dict) or not isinstance(document.get('items'), list):
        raise ValueError('现有列表不是有效的 JSON 游戏列表，原文件保持不变')
    items = document['items']
    if any(not isinstance(item, dict) or not isinstance(item.get('path'), str) for item in items):
        raise ValueError('现有列表含无效游戏条目，原文件保持不变')
    is_remote = mtp.is_mtp(target)
    is_switch = switch_runtime.is_switch_root(config['root'])
    prefix = switch_runtime.playlist_prefix(document) if is_switch else '/'
    launch_dir = switch_runtime.to_switch_path(config['root'], config['directory'], prefix=prefix) if is_switch else config['android_directory']
    dat = {}
    if config['dat_path']:
        data = read(config['dat_path'])
        if not data:
            raise ValueError('DAT 文件不存在或为空')
        xml = ET.fromstring(data)
        for game in list(xml.findall('game')) + list(xml.findall('machine')):
            if game.get('isbios') != 'yes' and game.get('isdevice') != 'yes':
                dat[game.get('name', '')] = game.findtext('description') or game.get('name')
        if not dat:
            raise ValueError('DAT 中没有游戏条目，需要 Logiqx 或 MAME XML')
    files = []
    def walk(directory, relative=''):
        checkpoint(cancel_check)
        progress(0, 0, '扫描目录：' + (relative or directory))
        for entry in folders(directory):
            if _app_retained(entry['name']):
                continue
            path = join(directory, entry['name'])
            rel = posixpath.join(relative, entry['name'])
            if entry['folder']:
                if config['recursive']: walk(path, rel)
            else:
                files.append((rel, path))
    walk(config['directory'])
    extensions = set(config['extensions'].split())
    ignored = set()
    for rel, path in files:
        if PurePosixPath(rel).suffix.lower() == '.m3u' and 'm3u' in extensions:
            data = read(path)
            for line in (data or b'').decode('utf-8-sig').splitlines():
                if line.strip() and not line.lstrip().startswith('#'):
                    ignored.add(posixpath.normpath(posixpath.join(posixpath.dirname(rel), line.strip().replace('\\', '/'))))
    logical_paths = is_remote or is_switch or bool(repair and launch_dir)
    changed, claimed, uncertain, matched = {}, set(), set(), set()
    if repair:
        from scan_repair import match_entries
        changed, claimed, uncertain, matched = match_entries(items, files, config,
            launch_dir if logical_paths else '', repair, is_switch)
    existing_by_identity = {}
    for item_index, item in enumerate(items):
        if is_system_resource(item, system):
            continue
        existing_by_identity.setdefault(_format_identity(item['path'], logical_paths), (item_index, item))
    batch_by_identity = {}
    format_duplicates = []
    existing = {str(item.get('path', '')).replace('\\', '/') for item in items}
    if not logical_paths:
        existing = {str(Path(path.split('#', 1)[0]).resolve()) + ('#' + path.split('#', 1)[1] if '#' in path else '') for path in existing}
    additions, skipped = [], 0
    for index, (rel, path) in enumerate(sorted(files)):
        checkpoint(cancel_check)
        progress(index + 1, len(files), '检查：' + rel)
        if PurePosixPath(rel).suffix.lower().lstrip('.') not in extensions:
            skipped += 1
            continue
        android_path = posixpath.join(launch_dir.rstrip('/'), rel) if logical_paths else path
        if android_path in existing or android_path in claimed or rel in ignored:
            continue
        stem = PurePosixPath(rel).stem
        if is_system_resource({'path': path, 'label': dat.get(stem, stem)}, system):
            skipped += 1
            continue
        if config['dat_filter'] and stem not in dat:
            skipped += 1
            continue
        ident = _format_identity(android_path, logical_paths)
        new_ext = PurePosixPath(rel).suffix.lower().lstrip('.')
        if ident in existing_by_identity:
            ex_index, ex_item = existing_by_identity[ident]
            ex_path = str(ex_item.get('path') or '').replace('\\', '/')
            ex_ext = PurePosixPath(ex_path).suffix.lower().lstrip('.')
            format_duplicates.append({'path': android_path, 'label': dat.get(stem, stem), 'new_format': new_ext.upper(),
                                      'existing_index': ex_index, 'existing_path': ex_item['path'],
                                      'existing_label': ex_item.get('label') or PurePosixPath(ex_path).stem,
                                      'existing_format': ex_ext.upper(), 'replaceable': True})
            continue
        if ident in batch_by_identity:
            first = batch_by_identity[ident]
            first_ext = PurePosixPath(str(first['path']).replace('\\', '/')).suffix.lower().lstrip('.')
            format_duplicates.append({'path': android_path, 'label': dat.get(stem, stem), 'new_format': new_ext.upper(),
                                      'existing_index': None, 'existing_path': first['path'], 'existing_label': first['label'],
                                      'existing_format': first_ext.upper(), 'replaceable': False})
            continue
        entry = {'path': android_path, 'label': dat.get(stem, stem), 'core_path': 'DETECT',
                 'core_name': 'DETECT', 'crc32': 'DETECT', 'db_name': repair['database'] if repair else system + '.lpl'}
        additions.append(entry)
        existing.add(android_path)
        batch_by_identity[ident] = entry
    # Manual imports preserve all overrides. Auto scans edit only the matched fields above.
    output = copy.deepcopy(document)
    output['items'].extend(additions)
    default_core = config['core_path']
    if is_switch and prefix == 'sdmc:/' and not default_core.lower().startswith('sdmc:/') and default_core.startswith('/'):
        default_core = 'sdmc:/' + default_core.lstrip('/')
    output['default_core_path'] = default_core
    output['default_core_name'] = CORE_NAMES[config['core_id']].split('（')[0]
    # Portable content paths still refer to Android, never MTP.
    scan_dat = config['dat_path']
    if is_switch and scan_dat:
        try:
            scan_dat = switch_runtime.to_switch_path(config['root'], scan_dat, prefix=prefix)
        except ValueError:
            scan_dat = ''
    elif scan_dat and mtp.is_mtp(target):
        directory_parts = mtp.parse(config['directory'])[2]
        tail = '/' + '/'.join(directory_parts)
        android = config['android_directory'].rstrip('/')
        scan_dat = posixpath.join(android[:-len(tail)], *mtp.parse(scan_dat)[2]) if directory_parts and android.endswith(tail) and mtp.parse(scan_dat)[:2] == mtp.parse(config['directory'])[:2] else ''
    output.update(scan_dat_file_path=scan_dat, scan_filter_dat_content=config['dat_filter'],
                  scan_content_dir=launch_dir if is_switch else config['android_directory'] if mtp.is_mtp(target) else config['directory'],
                  scan_file_exts=config['extensions'], scan_search_recursively=config['recursive'],
                  scan_search_archives=False, scan_overwrite_playlist=False)
    if repair:
        # A collection can span several directories. Do not narrow an existing
        # RetroArch refresh profile to the last folder that happened to scan.
        if original:
            output = copy.deepcopy(document)
            output['items'].extend(additions)
        output['default_core_path'] = repair['core_path']
        output['default_core_name'] = repair['core_name']
        if not original or (repair['dedicated'] and len(matched) == len(items) and document.get('scan_content_dir')):
            output['scan_content_dir'] = launch_dir or config['directory']
    metadata_changed = output != document
    return {'config': config, 'target': target, 'expected': mtp.digest(original), 'document': output,
            'added': additions, 'retained': len(items), 'skipped': skipped, 'format_duplicates': format_duplicates,
            'changed': changed, 'uncertain': uncertain, 'matched': matched,
            'can_apply': metadata_changed or bool(changed), 'core_status': '安装状态未知（MTP 无法验证私有目录）' if mtp.is_mtp(target) else '核心文件已存在',
            'note': '保留所有现有条目；不删除失效项。压缩包作为单个游戏入口，不读取包内内容。'
                    + ('DAT 路径仅保存在 RetroArch 助手配置中，RetroArch 端刷新前需重新指定 DAT。' if config['dat_path'] and not scan_dat else '')}


def apply(plan, replace_paths=None):
    target = plan['target']
    doc = copy.deepcopy(plan['document'])
    applied_replacements = []
    if replace_paths:
        replacements = {dup['path']: dup for dup in plan.get('format_duplicates', []) if dup.get('replaceable')}
        requested = list(dict.fromkeys(replace_paths))
        if any(path not in replacements for path in requested):
            raise ValueError('替换条目无效，请重新扫描')
        for path in requested:
            dup = replacements[path]
            doc['items'][dup['existing_index']]['path'] = dup['path']
            applied_replacements.append(dup)
    content = lpl_codec.dumps(doc)
    leftover = None
    if mtp.is_mtp(target):
        leftover = mtp.write(target, content, plan['expected'])
    else:
        with file_lock(target):
            if mtp.digest(read(target)) != plan['expected']:
                raise RuntimeError('列表已变化，请重新扫描预览')
            atomic_write_bytes(target, content, expected_digest=plan['expected'])
    added = {row['path'] for row in plan['added']}
    repaired = set(plan.get('changed', {}))
    if plan.get('core_changed'):
        repaired.update(plan['matched'])
    repaired.update(dup['existing_index'] for dup in applied_replacements)
    result = {'playlist_path': target, 'added': len(plan['added']), 'retained': plan['retained'],
              'replaced': len(applied_replacements), 'repaired': len(repaired),
              'completion_entries':[{'index':index, 'path':row['path']} for index, row in enumerate(doc['items']) if index in repaired or row['path'] in added]}
    if leftover:
        result['cleanup_warnings'] = ['列表已更新，但旧版本残留未能移除：' + leftover]
    path = profiles_path()
    try:
        with file_lock(path):
            saved = profiles()
            entries = saved.setdefault(plan['config']['root'], [])
            entries[:] = [entry for entry in entries if (entry['directory'], entry['system']) !=
                         (plan['config']['directory'], plan['config']['system'])]
            entries.append(plan['config'])
            atomic_write_json(path, saved)
    except (OSError, ValueError, RuntimeError) as error:
        result['warning'] = '列表已更新，但扫描配置未保存：' + str(error)
    return result



def storage_mounts(root):
    """MTP storage id -> Android mount learned from consistent saved mappings."""
    options = {}
    for profile in profiles().get(root, []):
        android = str(profile.get('android_directory') or '').strip('/')
        try:
            storage, parts = mtp.parse(profile['directory'])[1:]
        except (KeyError, TypeError, ValueError):
            continue
        if not android or not parts:
            continue
        segments = android.split('/')
        if len(segments) > len(parts) and segments[-len(parts):] == parts:
            options.setdefault(storage, set()).add('/' + '/'.join(segments[:-len(parts)]))
    return {storage: mounts.pop() for storage, mounts in options.items() if len(mounts) == 1}


def hints(root, system, directory, filename=None):
    if system not in SYSTEMS or not isinstance(directory, str) or not directory:
        raise ValueError('请选择主机和目录')
    if mtp.is_mtp(root):
        if mtp.parse(root)[0] != mtp.parse(directory)[0]:
            raise ValueError('目录不属于当前掌机')
    else:
        root = str(Path(root).expanduser().resolve())
    content = read(playlist_target(root, playlist_name(system, filename)))
    document = lpl_codec.loads(content) if content else {}
    result = {'core_path': document.get('default_core_path', ''), 'android_directory': ''}
    if result['core_path'] in ('', 'DETECT'):
        result['core_path'] = next((item.get('core_path') for item in document.get('items', [])
                                   if item.get('core_path') not in (None, '', 'DETECT')), '')
    if switch_runtime.is_switch_root(root):
        prefix = switch_runtime.playlist_prefix(document)
        try:
            result['android_directory'] = switch_runtime.to_switch_path(root, directory, prefix=prefix)
        except ValueError:
            pass
        if not result['core_path'] or result['core_path'] == 'DETECT':
            found = switch_runtime.find_core_on_sd(root, SYSTEMS[system][0], prefix=prefix)
            if found:
                result['core_path'] = found
        return result
    if mtp.is_mtp(root):
        if mtp.parse(root)[1] != mtp.parse(directory)[1]:
            saved = next((profile for profile in profiles().get(root, [])
                          if profile['directory'] == directory and profile['system'] == system), None)
            if saved and saved.get('android_directory'):
                result['android_directory'] = saved['android_directory']
                return result
            storage, parts = mtp.parse(directory)[1], mtp.parse(directory)[2]
            learned = storage_mounts(root).get(storage)
            mounts = {learned} if learned else set()
            paths = [str(item.get('path', '')).replace('\\', '/') for item in document.get('items', [])]
            for size in range(len(parts), 0, -1):
                suffix = '/' + '/'.join(parts[-size:]) + '/'
                candidates = {path for path in
                              (path.split(suffix, 1)[0] + suffix[:-1] for path in paths
                               if path.startswith(('/storage/', '/sdcard/')) and path.count(suffix) == 1)
                              if any(path == mount or path.startswith(mount + '/') for mount in mounts)}
                if len(candidates) == 1:
                    result['android_directory'] = candidates.pop()
                    break
            if not result['android_directory'] and len(mounts) == 1:
                result['android_directory'] = mounts.pop() + '/' + '/'.join(parts)
            return result
        parts = mtp.parse(directory)[2]
        paths = [str(item.get('path', '')).replace('\\', '/') for item in document.get('items', [])]
        for size in range(len(parts), 0, -1):
            suffix = '/' + '/'.join(parts[-size:]) + '/'
            candidates = {path.split(suffix, 1)[0] + suffix[:-1] for path in paths
                          if path.startswith(('/storage/', '/sdcard/')) and path.count(suffix) == 1}
            if len(candidates) == 1:
                result['android_directory'] = candidates.pop()
                break
    return result


def core_status(root, core_path):
    """Installation evidence available to this connection, without loading a core."""
    if not isinstance(root, str) or not root or root.startswith('adb://') or not isinstance(core_path, str):
        raise ValueError('请选择本地或文件传输游戏库及有效核心路径')
    remote = mtp.is_mtp(root)
    if remote:
        mtp.parse(root)
    path = core_path.strip()
    if not path or path == 'DETECT':
        return {'state': 'unconfigured', 'message': '待指定核心路径', 'detail': '请在扫描设置中指定核心文件，或按官方下载引导安装。'}
    if switch_runtime.is_switch_root(root):
        physical = switch_runtime.to_physical_path(root, path)
        if not physical:
            return {'state': 'missing', 'message': '核心路径不在 Switch SD 卡内',
                    'detail': '请填写 Switch SD 卡中的 .nro 核心路径，例如 /retroarch/cores/mgba_libretro_libnx.nro。'}
        if remote:
            entry = mtp.stat_file(physical)
            exists = bool(entry and not entry.get('folder'))
        else:
            exists = Path(physical).is_file()
        if exists:
            return {'state': 'available', 'message': 'Switch 核心文件已找到', 'detail': '已确认 Switch SD 卡中的核心文件存在。'}
        return {'state': 'missing', 'message': '核心文件未找到', 'detail': '请更正核心路径，或先安装所选核心。'}
    if remote:
        return {'state': 'unknown', 'message': '安装状态未知',
                'detail': '文件传输无法验证掌机的核心安装状态；请在 RetroArch 中确认。下载和传输不代表安装完成。'}
    if Path(path).expanduser().is_file():
        return {'state': 'available', 'message': '核心文件已找到', 'detail': '已确认本地文件存在，尚未验证核心能否实际加载运行。'}
    return {'state': 'missing', 'message': '核心文件未找到', 'detail': '请更正核心路径，或先安装所选核心。'}
