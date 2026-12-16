"""Nintendo Switch Atmosphere (libnx) SD-card detection and path mapping."""
from pathlib import Path
import re

import mtp_runtime as mtp

SWITCH_USB_VENDOR = 0x057e
SWITCH_USB_MTP_PIDS = {0x2000}
SWITCH_CORE_SUFFIX = '_libnx.nro'
SWITCH_NON_GAME_DIRS = {'atmosphere', 'bootloader', 'emummc', 'nintendo', 'switch', 'retroarch', 'config',
                        'warmboot_mariko', 'sept', 'jksv', 'tinfoil', 'dbi', 'hbmenu'}


def strip_sdmc(path: str) -> str:
    if isinstance(path, str) and re.match(r'^sdmc:/', path, re.I):
        return path[5:]
    return path


def is_switch_logical_path(path: str) -> bool:
    if not isinstance(path, str) or any(char in path for char in '\x00\r\n'):
        return False
    stripped = strip_sdmc(path)
    return stripped.startswith('/') and not any(part in {'.', '..'} for part in stripped.split('/'))


def playlist_prefix(document, default: str = '/') -> str:
    if isinstance(document, dict):
        values = [item.get('path') for item in document.get('items', []) if isinstance(item, dict)]
        values.append(document.get('default_core_path'))
        if any(isinstance(value, str) and value.lower().startswith('sdmc:/') for value in values):
            return 'sdmc:/'
    return default


def is_switch_core_filename(name: str) -> bool:
    return bool(isinstance(name, str) and re.fullmatch(r'[a-z0-9_]+_libretro_libnx\.nro', name))


def sd_root(root: str):
    try:
        if mtp.is_mtp(root):
            serial, storage, parts = mtp.parse(root)
            if parts and parts[-1].lower() == 'retroarch':
                return mtp.uri(serial, storage, '/'.join(parts[:-1]))
            if not parts:
                return mtp.uri(serial, storage)
            return None
        resolved = Path(root).expanduser().resolve(strict=False)
        if resolved.name.lower() != 'retroarch':
            return None
        parent = resolved.parent
        if parent == resolved or parent == Path.home().resolve(strict=False):
            return None
        if str(parent) == '/':
            return None
        return str(parent)
    except (OSError, RuntimeError, ValueError):
        return None


def has_switch_sd_markers(folder_names: set[str]) -> bool:
    return 'atmosphere' in folder_names and bool({'bootloader', 'switch', 'emummc', 'nintendo'} & folder_names)


def is_switch_root(root: str) -> bool:
    if not isinstance(root, str) or not root or root.startswith('adb://'):
        return False
    try:
        card_root = sd_root(root)
        if mtp.is_mtp(root):
            if card_root:
                entries = mtp.listing(card_root)
                if has_switch_sd_markers({entry['name'].lower() for entry in entries if entry.get('folder')}):
                    return True
            try:
                return any(not entry.get('folder') and entry['name'].lower().endswith(SWITCH_CORE_SUFFIX)
                           for entry in mtp.listing(mtp.join(root, 'cores')))
            except (OSError, RuntimeError, ValueError):
                return False
        base = Path(root).expanduser().resolve(strict=False)
        cores = base / 'cores'
        if cores.is_dir():
            try:
                if any(path.is_file() and path.name.lower().endswith(SWITCH_CORE_SUFFIX) for path in cores.iterdir()):
                    return True
            except OSError:
                pass
        if card_root:
            card = Path(card_root)
            try:
                if has_switch_sd_markers({path.name.lower() for path in card.iterdir() if path.is_dir()}):
                    return True
            except OSError:
                pass
            if (card / 'switch' / 'retroarch_switch.nro').is_file():
                return True
        config = base / 'retroarch.cfg'
        if config.is_file():
            try:
                text = config.read_bytes()[:64 * 1024].decode('utf-8', errors='replace')
                if SWITCH_CORE_SUFFIX in text or 'sdmc:/' in text.lower() or re.search(
                        r'^\s*libretro_directory\s*=\s*"/retroarch/cores/?"', text, re.M):
                    return True
            except OSError:
                pass
        playlists = base / 'playlists'
        if playlists.is_dir():
            try:
                for playlist in sorted(playlists.glob('*.lpl'))[:5]:
                    try:
                        text = playlist.read_bytes()[:512 * 1024].decode('utf-8', errors='replace')
                    except OSError:
                        continue
                    if SWITCH_CORE_SUFFIX in text or '"sdmc:/' in text.lower():
                        return True
            except OSError:
                pass
    except (OSError, RuntimeError, ValueError):
        return False
    return False


def to_switch_path(root: str, physical_path: str, prefix: str = '/') -> str:
    prefix = 'sdmc:/' if isinstance(prefix, str) and prefix.lower().startswith('sdmc:') else '/'
    card_root = sd_root(root)
    if not card_root:
        raise ValueError('无法确定 Switch SD 卡根目录')
    if mtp.is_mtp(root):
        if not mtp.is_mtp(physical_path) or mtp.parse(physical_path)[:2] != mtp.parse(root)[:2]:
            raise ValueError('目录或文件必须位于同一 Switch SD 卡内')
        _, _, card_parts = mtp.parse(card_root)
        _, _, parts = mtp.parse(physical_path)
        if parts[:len(card_parts)] != card_parts:
            raise ValueError('目录或文件必须位于同一 Switch SD 卡内')
        rel_parts = parts[len(card_parts):]
        return prefix if not rel_parts else prefix.rstrip('/') + '/' + '/'.join(rel_parts)
    card = Path(card_root).expanduser().resolve(strict=False)
    target = Path(physical_path).expanduser().resolve(strict=False)
    try:
        rel = target.relative_to(card)
    except ValueError:
        raise ValueError('目录或文件必须位于 Switch SD 卡内')
    posix = rel.as_posix()
    return prefix if posix in ('', '.') else prefix.rstrip('/') + '/' + posix


def to_physical_path(root: str, logical_path: str):
    card_root = sd_root(root)
    if not card_root or not isinstance(logical_path, str) or not logical_path:
        return None
    if mtp.is_mtp(root):
        if mtp.is_mtp(logical_path):
            try:
                return logical_path if mtp.parse(logical_path)[:2] == mtp.parse(root)[:2] else None
            except ValueError:
                return None
        if not is_switch_logical_path(logical_path):
            return None
        rel = strip_sdmc(logical_path).lstrip('/')
        serial, storage, card_parts = mtp.parse(card_root)
        rel_parts = [part for part in rel.split('/') if part]
        return mtp.uri(serial, storage, '/'.join(card_parts + rel_parts))
    card = Path(card_root).expanduser().resolve(strict=False)
    if not logical_path.lower().startswith('sdmc:') and Path(logical_path).expanduser().is_absolute():
        candidate = Path(logical_path).expanduser().resolve(strict=False)
        try:
            if candidate.is_relative_to(card):
                return str(candidate)
        except (OSError, RuntimeError):
            pass
    if not is_switch_logical_path(logical_path):
        return None
    rel_parts = [part for part in strip_sdmc(logical_path).lstrip('/').split('/') if part]
    resolved = card.joinpath(*rel_parts).resolve(strict=False)
    try:
        return str(resolved) if resolved.is_relative_to(card) else None
    except (OSError, RuntimeError):
        return None


def find_core_on_sd(root: str, core_id: str, prefix: str = '/') -> str:
    filename = f'{core_id}_libretro_libnx.nro'
    physical = mtp.join(root, 'cores', filename) if mtp.is_mtp(root) else str(Path(root) / 'cores' / filename)
    try:
        if mtp.is_mtp(root):
            entry = mtp.stat_file(physical)
            exists = bool(entry and not entry.get('folder'))
        else:
            exists = Path(physical).is_file()
        return to_switch_path(root, physical, prefix=prefix) if exists else ''
    except (OSError, RuntimeError, ValueError):
        return ''
