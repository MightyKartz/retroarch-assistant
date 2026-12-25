"""Serialized libmtp and Windows Portable Devices access. Device URIs contain serial, storage ID and a path."""
import atexit
import ctypes as C
import ctypes.util
from contextlib import contextmanager
import hashlib
import json
import plistlib
import re
import subprocess
from pathlib import Path
import tempfile
import sys
import threading
import time
from urllib.parse import quote, unquote, urlsplit
import uuid

import app_paths
import windows_mtp
from rom_paths import disc_group, preferred_disc_entry


class Entry(C.Structure):
    _fields_ = [('vendor', C.c_char_p), ('vid', C.c_uint16), ('product', C.c_char_p), ('pid', C.c_uint16), ('flags', C.c_uint32)]


class Raw(C.Structure):
    _fields_ = [('entry', Entry), ('bus', C.c_uint32), ('number', C.c_uint8)]


class File(C.Structure):
    pass
File._fields_ = [('id', C.c_uint32), ('parent', C.c_uint32), ('storage', C.c_uint32), ('name', C.c_char_p),
                ('size', C.c_uint64), ('modified', C.c_long), ('type', C.c_int), ('next', C.POINTER(File))]


class Storage(C.Structure):
    pass
Storage._fields_ = [('id', C.c_uint32), ('type', C.c_uint16), ('filesystem', C.c_uint16), ('access', C.c_uint16),
                   ('capacity', C.c_uint64), ('free', C.c_uint64), ('objects', C.c_uint64),
                   ('name', C.c_char_p), ('volume', C.c_char_p), ('next', C.POINTER(Storage)), ('prev', C.POINTER(Storage))]


class Device(C.Structure):
    _fields_ = [('bits', C.c_uint8), ('params', C.c_void_p), ('usb', C.c_void_p), ('storage', C.POINTER(Storage))]


_lock = threading.RLock()
_sessions = {}
_lib = None
_libc = None
_device_list = []
_lpl_read_cache = {}
_LPL_CACHE_TTL = 15.0
_LPL_CACHE_MAX_ITEMS = 512
_obj_id_cache = {}
_OBJ_ID_CACHE_TTL = 60.0
_FAST_UPLOAD_VERIFY_THRESHOLD = 4 * 1024 * 1024


def library():
    global _lib, _libc
    if _lib is not None:
        return _lib
    with _lock:
        if _lib is not None:
            return _lib
        if sys.platform != 'darwin':
            raise RuntimeError('当前文件传输连接仅支持 macOS')
        _libc = C.CDLL(None)
        _libc.free.argtypes = [C.c_void_p]
        _libc.strdup.argtypes = [C.c_char_p]
        _libc.strdup.restype = C.c_void_p
        path = app_paths.resource_root() / 'libmtp.dylib'
        if not path.exists():
            path = app_paths.resource_root() / 'build/libmtp/lib/libmtp.dylib'
        name = str(path) if path.exists() else ctypes.util.find_library('mtp')
        if not name:
            for candidate in ['/opt/homebrew/lib/libmtp.dylib', '/usr/local/lib/libmtp.dylib']:
                if Path(candidate).exists():
                    name = candidate
                    break
        if not name:
            raise RuntimeError('缺少 MTP 运行库 libmtp')
        lib = C.CDLL(name)
        signatures = {
            'Get_Errorstack': (C.c_void_p, [C.POINTER(Device)]),
            'Clear_Errorstack': (None, [C.POINTER(Device)]),
            'Init': (None, []), 'Detect_Raw_Devices': (C.c_int, [C.POINTER(C.POINTER(Raw)), C.POINTER(C.c_int)]),
            'Open_Raw_Device_Uncached': (C.POINTER(Device), [C.POINTER(Raw)]),
            'Release_Device': (None, [C.POINTER(Device)]), 'Get_Storage': (C.c_int, [C.POINTER(Device), C.c_int]),
            'Get_Serialnumber': (C.c_void_p, [C.POINTER(Device)]),
            'Get_Friendlyname': (C.c_void_p, [C.POINTER(Device)]),
            'Get_Modelname': (C.c_void_p, [C.POINTER(Device)]),
            'Get_Files_And_Folders': (C.POINTER(File), [C.POINTER(Device), C.c_uint32, C.c_uint32]),
            'destroy_file_t': (None, [C.POINTER(File)]), 'new_file_t': (C.POINTER(File), []),
            'Get_File_To_File': (C.c_int, [C.POINTER(Device), C.c_uint32, C.c_char_p, C.c_void_p, C.c_void_p]),
            'Send_File_From_File': (C.c_int, [C.POINTER(Device), C.c_char_p, C.POINTER(File), C.c_void_p, C.c_void_p]),
            'Set_File_Name': (C.c_int, [C.POINTER(Device), C.POINTER(File), C.c_char_p]),
            'Create_Folder': (C.c_uint32, [C.POINTER(Device), C.c_char_p, C.c_uint32, C.c_uint32]),
            'Delete_Object': (C.c_int, [C.POINTER(Device), C.c_uint32]),
        }
        for key, (result, args) in signatures.items():
            fn = getattr(lib, 'LIBMTP_' + key)
            fn.restype, fn.argtypes = result, args
        probe = getattr(lib, 'LIBMTP_Probe_Storage', lib.LIBMTP_Get_Storage)
        probe.restype, probe.argtypes = C.c_int, [C.POINTER(Device), C.c_int]
        lib.probe_storage = probe
        lib.LIBMTP_Init()
        _lib = lib
        return lib




class MTPDeviceError(RuntimeError):
    """MTP failure carrying a stable code so callers can pick recovery guidance."""
    code = 'mtp_error'


class MTPDetectFailed(MTPDeviceError):
    """Enumerating USB devices failed; nothing was opened."""
    code = 'mtp_detect_failed'


class MTPOpenFailed(MTPDeviceError):
    """The USB node itself could not be opened.

    No device handle exists at this point, so the handheld's USB gadget is
    wedged or gone. Unlocking the screen cannot recover this; only replugging
    the cable or restarting the handheld does.
    """
    code = 'mtp_open_failed'


class MTPStorageUnavailable(MTPDeviceError):
    """A handle is open but its storage cannot be read.

    The device is still reachable over USB, so the usual causes apply: the
    screen is locked, file transfer was not selected, or storage is unmounted.
    """
    code = 'mtp_storage_unavailable'


def _error_detail(handle):
    """Read and clear the libmtp error stack; diagnostics must never mask the failure."""
    try:
        lib = library()
        pointer = lib.LIBMTP_Get_Errorstack(handle)
        if not pointer:
            return ''
        try:
            text = C.string_at(pointer).decode('utf-8', errors='replace').strip()
        finally:
            _libc.free(pointer)
            lib.LIBMTP_Clear_Errorstack(handle)
        return text
    except Exception:
        return ''


def close():
    with _lock:
        for handle in _sessions.values():
            if isinstance(handle, windows_mtp.Device):
                handle.close()
            else:
                library().LIBMTP_Release_Device(handle)
        _sessions.clear()
        _device_list.clear()
        _lpl_read_cache.clear()
        _obj_id_cache.clear()


atexit.register(close)


def uri(serial, storage, path=''):
    return 'mtp://' + quote(serial, safe='') + '/' + f'{storage:08x}' + '/' + quote(path.strip('/'), safe='/')


def parse(value):
    parsed = urlsplit(value)
    parts = unquote(parsed.path).strip('/').split('/')
    if parsed.scheme != 'mtp' or not parsed.netloc or not re.fullmatch(r'[0-9a-fA-F]{8}', parts[0]) or parsed.query or parsed.fragment or any(p in {'', '.', '..'} for p in parts[1:]):
        raise ValueError('MTP 路径无效')
    return unquote(parsed.netloc), int(parts[0], 16), parts[1:]


def is_mtp(value):
    return str(value or '').startswith('mtp://')


def join(root, *parts):
    serial, storage, path = parse(root)
    return uri(serial, storage, '/'.join(path + list(parts)))


def _usb_serial_lookup():
    if sys.platform != 'darwin':
        return {}, {}
    try:
        result = subprocess.run(['ioreg', '-r', '-c', 'IOUSBHostDevice', '-a'], capture_output=True, timeout=8, check=True)
        if not result.stdout.strip():
            return {}, {}
        devices = plistlib.loads(result.stdout)
    except Exception:
        return {}, {}
    by_addr, by_vid_pid, counts = {}, {}, {}
    for device in devices:
        serial = str(device.get('USB Serial Number') or '').strip()
        vid, pid = device.get('idVendor'), device.get('idProduct')
        if not serial or vid is None or pid is None:
            continue
        addr = device.get('USB Address')
        if addr is not None:
            by_addr[(vid, pid, addr)] = serial
        key = (vid, pid)
        counts[key] = counts.get(key, 0) + 1
        by_vid_pid[key] = serial
    for key, count in counts.items():
        if count > 1:
            by_vid_pid.pop(key, None)
    return by_addr, by_vid_pid


_wpd = None


def devices():
    global _wpd
    if sys.platform != 'win32':
        return _libmtp_devices()
    with _lock:
        # Re-enumerate on discovery, including after unplug or a USB mode change.
        close()
        if _wpd is None:
            _wpd = windows_mtp.library()
        _device_list[:] = windows_mtp.discover(_wpd, _sessions, uri)
        return list(_device_list)


def _libmtp_devices():
    with _lock:
        if _sessions:
            healthy = True
            for handle in list(_sessions.values()):
                if library().probe_storage(handle, 0):
                    healthy = False
                    break
            if healthy:
                return list(_device_list)
            # Drop the stale handle so the next call re-detects and reports the
            # current USB state instead of this cached one.
            close()
            raise MTPStorageUnavailable('掌机存储暂不可用，请解锁掌机后重试')
        lib = library()
        raw, count = C.POINTER(Raw)(), C.c_int()
        result = lib.LIBMTP_Detect_Raw_Devices(C.byref(raw), C.byref(count))
        if result == 5:  # LIBMTP_ERROR_NO_DEVICE_ATTACHED
            return []
        if result:
            raise MTPDetectFailed('MTP 设备枚举失败')
        found = []
        by_addr, by_vid_pid = _usb_serial_lookup()
        try:
            for index in range(count.value):
                entry = raw[index].entry
                usb_serial = by_addr.get((entry.vid, entry.pid, raw[index].number)) or by_vid_pid.get((entry.vid, entry.pid), '')
                handle = lib.LIBMTP_Open_Raw_Device_Uncached(C.byref(raw[index]))
                if not handle:
                    # No handle means the USB node itself is unusable. Telling the
                    # user to unlock the handheld here sends them down a dead end.
                    raise MTPOpenFailed('无法打开 MTP 设备，掌机的 USB 连接可能已卡死')
                serial_ptr = lib.LIBMTP_Get_Serialnumber(handle)
                try:
                    serial = C.string_at(serial_ptr).decode('utf-8', errors='replace') if serial_ptr else f'{raw[index].bus}-{raw[index].number}'
                finally:
                    if serial_ptr:
                        _libc.free(serial_ptr)
                if serial in _sessions:
                    lib.LIBMTP_Release_Device(handle)
                    handle = _sessions[serial]
                else:
                    _sessions[serial] = handle
                if lib.probe_storage(handle, 0):
                    detail = _error_detail(handle)
                    close()
                    raise MTPStorageUnavailable('无法读取掌机存储，请解锁并允许文件传输'
                                                + (f'（{detail}）' if detail else ''))
                device_name = ''
                for getter in (lib.LIBMTP_Get_Friendlyname, lib.LIBMTP_Get_Modelname):
                    name_ptr = getter(handle)
                    if name_ptr:
                        device_name = C.string_at(name_ptr).decode('utf-8', errors='replace').strip()
                        _libc.free(name_ptr)
                    if device_name:
                        break
                storage = handle.contents.storage
                while storage:
                    info = storage.contents
                    item = {'serial': serial, 'device_name': device_name, 'storage': info.id,
                            'label': (info.name or b'Android').decode('utf-8', errors='replace'),
                            'path': uri(serial, info.id), 'transport': 'mtp'}
                    if usb_serial:
                        item['usb_serial'] = usb_serial
                    found.append(item)
                    storage = info.next
        finally:
            _libc.free(raw)
        _device_list[:] = found
        return found


@contextmanager
def session(value):
    with _lock:
        serial, storage, parts = parse(value)
        if serial not in _sessions:
            devices()
        if serial not in _sessions:
            raise RuntimeError('MTP 掌机未连接')
        try:
            yield _sessions[serial], storage, parts
        except RuntimeError:
            # A failed MTP operation can leave a stale USB handle after locking
            # or re-enumeration. Release it; never replay a write automatically.
            close()
            raise


def _cache_dir_entries(serial, storage, parent_parts, entries):
    now = time.monotonic()
    prefix = tuple(parent_parts)
    with _lock:
        if len(_obj_id_cache) > 8000:
            _obj_id_cache.clear()
        for entry in entries:
            name = entry.get('name')
            if name and entry.get('id') is not None:
                _obj_id_cache[(serial, storage, prefix + (name,))] = (now, entry)


def _cached_object(serial, storage, parts):
    key = (serial, storage, tuple(parts))
    with _lock:
        hit = _obj_id_cache.get(key)
        if hit is not None and (time.monotonic() - hit[0]) < _OBJ_ID_CACHE_TTL:
            return hit[1]
    return None


def _invalidate_obj_cache(value=None):
    with _lock:
        if value is None:
            _obj_id_cache.clear()
        else:
            try:
                serial, storage, parts = parse(value)
                _obj_id_cache.pop((serial, storage, tuple(parts)), None)
            except Exception:
                _obj_id_cache.clear()


def listing(value):
    serial = parse(value)[0]
    with session(value) as (handle, storage, parts):
        parent = resolve(handle, storage, parts)
        if parent is None:
            return []
        entries = children(handle, storage, parent['id'])
        _cache_dir_entries(serial, storage, parts, entries)
        return entries


def child_listings(value, names):
    """Read sibling directories without resolving their shared parents again."""
    serial = parse(value)[0]
    with session(value) as (handle, storage, parts):
        cached_parent = _cached_object(serial, storage, parts)
        parent = cached_parent if cached_parent is not None else resolve(handle, storage, parts)
        if parent is None:
            return {name: [] for name in names}
        if not parent['folder']:
            raise ValueError('图片目录不是目录')
        try:
            parent_entries = children(handle, storage, parent['id'])
        except Exception:
            if cached_parent is None:
                raise
            _invalidate_obj_cache(value)
            parent = resolve(handle, storage, parts)
            if parent is None:
                return {name: [] for name in names}
            if not parent['folder']:
                raise ValueError('图片目录不是目录')
            parent_entries = children(handle, storage, parent['id'])
        _cache_dir_entries(serial, storage, parts, parent_entries)
        folders = {entry['name']: entry for entry in parent_entries}
        result = {}
        for name in names:
            entry = folders.get(name)
            if entry is not None and not entry['folder']:
                raise ValueError('图片目录不是目录：' + name)
            sub_entries = children(handle, storage, entry['id']) if entry else []
            if entry:
                _cache_dir_entries(serial, storage, list(parts) + [name], sub_entries)
            result[name] = sub_entries
        return result


def directory_listing(value):
    with session(value) as (handle, storage, parts):
        entry = resolve(handle, storage, parts)
        if entry is None or not entry['folder']:
            raise ValueError('游戏目录不存在或不是目录')
        return children(handle, storage, entry['id'])


def ensure_directory(value):
    with session(value) as (handle, storage, parts):
        resolve(handle, storage, parts, create=True)


def children(handle, storage, parent):
    if isinstance(handle, windows_mtp.Device):
        return handle.children(storage, parent)
    lib = library()
    lib.LIBMTP_Clear_Errorstack(handle)
    node = lib.LIBMTP_Get_Files_And_Folders(handle, storage, parent or 0xffffffff)
    if not node:
        detail = _error_detail(handle)
        if detail:
            raise MTPStorageUnavailable('无法读取 MTP 目录，请确认掌机已解锁并选择文件传输'
                                        + (f'（{detail}）' if detail else ''))
        return []
    result = []
    try:
        while node:
            file = node.contents
            following = C.cast(file.next, C.c_void_p).value
            name = file.name.decode('utf-8', errors='replace') if file.name else ''
            result.append({'id': file.id, 'name': name, 'size': file.size,
                           'modified': file.modified or None, 'folder': file.type == 0})
            lib.LIBMTP_destroy_file_t(node)
            node = C.cast(following, C.POINTER(File))
    finally:
        while node:
            following = C.cast(node.contents.next, C.c_void_p).value
            lib.LIBMTP_destroy_file_t(node)
            node = C.cast(following, C.POINTER(File))
    return result


def resolve(handle, storage, parts, create=False):
    current = {'id': 0, 'folder': True}
    for name in parts:
        if not current['folder']:
            raise ValueError('掌机路径中包含非目录文件')
        entry = next((x for x in children(handle, storage, current['id']) if x['name'] == name), None)
        if entry is None and create:
            ident = (handle.mkdir(storage, current['id'], name) if isinstance(handle, windows_mtp.Device)
                     else library().LIBMTP_Create_Folder(handle, name.encode(), current['id'], storage))
            if not ident:
                raise RuntimeError('无法创建 MTP 目录：' + name)
            entry = {'id': ident, 'folder': True}
        if entry is None:
            return None
        current = entry
    return current


def _lpl_cache_key(value):
    serial, storage, parts = parse(value)
    return (serial, storage, tuple(parts))


def _invalidate_lpl_cache(value=None):
    with _lock:
        if value is None:
            _lpl_read_cache.clear()
        else:
            try:
                _lpl_read_cache.pop(_lpl_cache_key(value), None)
            except Exception:
                _lpl_read_cache.clear()


def read(value, *, cached=False):
    serial, storage_id, value_parts = parse(value)
    lpl_key = (serial, storage_id, tuple(value_parts))
    is_lpl = cached and str(value).lower().endswith('.lpl')
    if is_lpl:
        with _lock:
            hit = _lpl_read_cache.get(lpl_key)
            if hit is not None and (time.monotonic() - hit[0]) < _LPL_CACHE_TTL:
                return hit[1]
    with session(value) as (handle, storage, parts):
        cached_entry = _cached_object(serial, storage, parts) if cached else None
        entry = cached_entry if cached_entry is not None else resolve(handle, storage, parts)
        if entry is None:
            return None
        if entry['folder']:
            raise ValueError('目标是 MTP 目录')
        def _download_entry(target_entry):
            with tempfile.TemporaryDirectory(prefix='plcn-mtp-read-') as temporary:
                file = Path(temporary) / 'content'
                if isinstance(handle, windows_mtp.Device):
                    handle.download(target_entry['id'], file, lambda: None, None)
                    if file.stat().st_size != target_entry['size']:
                        raise RuntimeError('MTP 文件读取不完整')
                elif library().LIBMTP_Get_File_To_File(handle, target_entry['id'], str(file).encode(), None, None):
                    raise RuntimeError('MTP 文件读取失败')
                return file.read_bytes()
        try:
            data = _download_entry(entry)
        except Exception:
            if cached_entry is None:
                raise
            _invalidate_obj_cache(value)
            entry = resolve(handle, storage, parts)
            if entry is None:
                return None
            if entry['folder']:
                raise ValueError('目标是 MTP 目录')
            data = _download_entry(entry)
        if is_lpl:
            with _lock:
                if len(_lpl_read_cache) >= _LPL_CACHE_MAX_ITEMS:
                    _lpl_read_cache.pop(next(iter(_lpl_read_cache)), None)
                _lpl_read_cache[lpl_key] = (time.monotonic(), data)
        return data


def upload(handle, storage, parent, name, content):
    if isinstance(handle, windows_mtp.Device):
        with tempfile.TemporaryDirectory(prefix='plcn-wpd-write-') as temporary:
            file = Path(temporary) / 'content'
            file.write_bytes(content)
            return handle.upload(storage, parent, name, file, lambda: None, None)
    lib = library()
    metadata = lib.LIBMTP_new_file_t()
    metadata.contents.name = C.cast(_libc.strdup(name.encode()), C.c_char_p)
    metadata.contents.parent, metadata.contents.storage = parent, storage
    metadata.contents.size, metadata.contents.type = len(content), 44  # unknown: device infers content type
    try:
        with tempfile.TemporaryDirectory(prefix='plcn-mtp-write-') as temporary:
            file = Path(temporary) / 'content'
            file.write_bytes(content)
            if lib.LIBMTP_Send_File_From_File(handle, str(file).encode(), metadata, None, None):
                raise RuntimeError('MTP 文件上传失败')
        return metadata.contents.id
    finally:
        lib.LIBMTP_destroy_file_t(metadata)


def digest(content):
    return hashlib.sha256(content).hexdigest() if content is not None else None


def _rename(handle, ident, name):
    if isinstance(handle, windows_mtp.Device):
        return handle.rename(ident, name)
    lib = library()
    metadata = lib.LIBMTP_new_file_t()
    metadata.contents.id = ident
    try:
        if lib.LIBMTP_Set_File_Name(handle, metadata, name.encode()):
            raise RuntimeError('MTP 重命名失败：' + name)
    finally:
        lib.LIBMTP_destroy_file_t(metadata)


def _delete(handle, ident):
    if isinstance(handle, windows_mtp.Device):
        handle.delete(ident)
        return False
    return bool(library().LIBMTP_Delete_Object(handle, ident))


def write(value, content, expected, suffix=None):
    """Stage, verify and atomically swap the named object in place.

    Returns the leftover `.plcn-*.old` URI when cleanup fails after the new
    content was verified, else None."""
    _invalidate_lpl_cache(value)
    _invalidate_obj_cache(value)
    with session(value) as (handle, storage, parts):
        before = read(value)
        if digest(before) != expected:
            raise RuntimeError('设备文件已变化，请重新预览')
        parent = resolve(handle, storage, parts[:-1], create=True)['id']
        suffix = suffix or uuid.uuid4().hex
        stage_name = parts[-1] + '.plcn-' + suffix + '.tmp'
        ident = upload(handle, storage, parent, stage_name, content)
        stage_uri = uri(parse(value)[0], storage, '/'.join(parts[:-1] + [stage_name]))
        if read(stage_uri) != content:
            raise RuntimeError('MTP 暂存校验失败，原文件未替换')
        old = resolve(handle, storage, parts)
        if digest(read(value)) != expected:
            raise RuntimeError('设备文件在传输期间发生变化')
        old_name = parts[-1] + '.plcn-' + suffix + '.old'
        if old:
            _rename(handle, old['id'], old_name)
        try:
            _rename(handle, ident, parts[-1])
            if read(value) != content:
                raise RuntimeError('MTP 写回校验失败')
        except RuntimeError:
            # `ident` still holds the stage name or already the target name;
            # removing it clears either the stray stage file or the bad write.
            _delete(handle, ident)
            if old and read(value) is None:
                _rename(handle, old['id'], parts[-1])
            raise
        if old:
            try:
                leftover = _delete(handle, old['id'])
            except windows_mtp.WpdError:
                leftover = True
            if leftover:
                # New content is verified and live; only the parked object remains.
                return uri(parse(value)[0], storage, '/'.join(parts[:-1] + [old_name]))


def materialize(value, cache_dir=None, *, cached=True):
    content = read(value, cached=cached)
    if content is None:
        raise FileNotFoundError(value)
    root = Path(cache_dir) if cache_dir else app_paths.cache_dir() / 'mtp'
    root.mkdir(parents=True, exist_ok=True)
    target = root / (hashlib.sha256(value.encode()).hexdigest() + '.lpl')
    target.write_bytes(content)
    return str(target)


def read_playlist_summary(path):
    from system_resources import is_system_resource

    name = parse(path)[2][-1]
    base = {'name': name, 'path': path, 'system': name[:-4], 'valid': False,
            'item_count': 0, 'transport': 'mtp'}
    try:
        content = read(path, cached=True)
        if content is None:
            raise ValueError('设备列表不存在')
        base['revision'] = digest(content)
        data = json.loads(content.decode('utf-8-sig'))
        if not isinstance(data, dict) or not isinstance(data.get('items'), list) or not all(isinstance(item, dict) for item in data['items']):
            raise ValueError('游戏列表 items 必须为对象数组')
        system = next((str(item['db_name']).removesuffix('.lpl') for item in data['items'] if item.get('db_name')), base['system'])
        items = [item for item in data['items'] if not is_system_resource(item, system)]
        preferred = preferred_disc_entry(items)
        item_count = 0
        for index, item in enumerate(items):
            key = disc_group(item.get('path'), item.get('label'))
            if key and key in preferred and preferred[key] != index:
                continue
            item_count += 1
        base.update(system=system, valid=True, item_count=item_count)
    except ValueError as error:
        base['error'] = str(error)
    return base


def scan(value, discovery=False):
    entries = listing(value)
    names = {entry['name'].lower(): entry['name'] for entry in entries if entry['folder']}
    root_folders = set(names)
    is_switch = False
    if 'retroarch' in names:
        import switch_runtime
        is_switch = switch_runtime.has_switch_sd_markers(root_folders)
        value = join(value, names['retroarch'])
        entries = listing(value)
        names = {entry['name'].lower(): entry['name'] for entry in entries if entry['folder']}
    if not is_switch and 'cores' in names:
        try:
            import switch_runtime
            is_switch = any(not entry['folder'] and entry['name'].lower().endswith(switch_runtime.SWITCH_CORE_SUFFIX)
                            for entry in listing(join(value, names['cores'])))
        except (OSError, RuntimeError, ValueError):
            pass
    playlist_dir = value if any(entry['name'].lower().endswith('.lpl') for entry in entries) else join(value, names.get('playlists', 'playlists'))
    playlists = []
    for entry in listing(playlist_dir):
        if not entry['folder'] and entry['name'].lower().endswith('.lpl'):
            if discovery:
                return {'root_path': value, 'playlists': [entry],
                        **({'device_kind': 'switch'} if is_switch else {})}
            playlists.append(read_playlist_summary(join(playlist_dir, entry['name'])))
    return {**({'device_kind': 'switch'} if is_switch else {}), 'connected': True, 'root_path': value, 'target_path': value, 'transport': 'mtp',
            'status': 'ready' if playlists else 'no_playlists', 'message': '已通过文件传输读取掌机游戏库',
            'device': {'serial': parse(value)[0], 'model': next((device['device_name'] for device in _device_list
                       if device['serial'] == parse(value)[0] and device.get('device_name')), 'Android MTP')},
            'directories': {'playlists': playlist_dir, 'thumbnails': join(value, names.get('thumbnails', 'thumbnails')),
                            'thumbnails_exists': 'thumbnails' in names, 'config': None},
            'playlists': playlists, 'totals': {'playlists': len(playlists), 'items': sum(p['item_count'] for p in playlists)}}


def push_directory(local, target, expected_hashes=None, include_files=None, on_file=None):
    """Run the batch in the desktop process. Each read and verified write has
    its own worker timeout and cancellation boundary, even for a large set.
    Return any verified-but-uncleaned old-object URIs.
    """
    leftovers = []
    files = [file for file in Path(local).rglob('*')
             if file.is_file() and (include_files is None or str(file.relative_to(local)) in include_files)]
    for index, file in enumerate(files, 1):
        destination = join(target, *file.relative_to(local).parts)
        content = file.read_bytes()
        if expected_hashes is not None and destination in expected_hashes and expected_hashes[destination] is None:
            leftover = write(destination, content, None)
            if leftover:
                leftovers.append(leftover)
        else:
            old = read(destination)
            if old != content:
                expected = expected_hashes[destination] if expected_hashes is not None and destination in expected_hashes else digest(old)
                leftover = write(destination, content, expected)
                if leftover:
                    leftovers.append(leftover)
        if on_file:
            on_file(index, len(files))
    return leftovers


Progress = C.CFUNCTYPE(C.c_int, C.c_uint64, C.c_uint64, C.c_void_p)


def stat_file(value):
    with session(value) as (handle, storage, parts):
        return resolve(handle,storage,parts)


def free_bytes(value):
    with session(value) as (handle, storage, _):
        if isinstance(handle, windows_mtp.Device):
            return handle.free(storage)
        if library().LIBMTP_Get_Storage(handle,0): raise RuntimeError('无法刷新 MTP 可用空间')
        node=handle.contents.storage
        while node:
            if node.contents.id==storage: return node.contents.free
            node=node.contents.next
        raise ValueError('MTP 存储已变化')


def download_file(value,target,cancelled=lambda: None,on_bytes=None):
    """libmtp writes directly to a private computer file, never a Python ROM buffer."""
    cancelled();errors=[];sent=[0]
    @Progress
    def progress(done,total,data):
        try:
            cancelled()
            if on_bytes and done>sent[0]: on_bytes(done-sent[0]);sent[0]=done
            return 0
        except Exception as error: errors.append(error);return 1
    with session(value) as (handle, storage, parts):
        entry=resolve(handle,storage,parts)
        if entry is None or entry['folder']: raise ValueError('MTP 源文件不存在：'+value)
        if isinstance(handle, windows_mtp.Device):
            handle.download(entry['id'], target, cancelled, on_bytes)
            result = 0
        else:
            result=library().LIBMTP_Get_File_To_File(handle,entry['id'],str(target).encode(),C.cast(progress,C.c_void_p),None)
        if errors: raise errors[0]
        if result: raise RuntimeError('MTP 文件拉取失败：'+value)
        cancelled()
        if Path(target).stat().st_size!=entry['size']: raise ValueError('MTP 拉取大小不一致：'+value)


def upload_file(value,source,expected,stage,cancelled=lambda: None,on_bytes=None):
    """New files only: verified staging -> rename -> verify. Large files (>4 MiB) verify object id + size to avoid 3x USB transfers."""
    import chd_io
    cancelled()
    _invalidate_obj_cache(value)
    source_size = Path(source).stat().st_size
    fast_verify = expected is None and source_size > _FAST_UPLOAD_VERIFY_THRESHOLD
    def need_expected():
        nonlocal expected
        if expected is None:
            expected = chd_io.digest(str(source), cancelled)
        return expected
    with session(value) as (handle, storage, parts):
        existing_target = resolve(handle, storage, parts)
        if existing_target is not None:
            if chd_io.digest(value,cancelled,on_bytes)!=need_expected(): raise ValueError('MTP 目标已有不同内容：'+value)
            return
        old_stage=resolve(handle,storage,parse(stage)[2])
        if old_stage:
            if chd_io.digest(stage,cancelled,on_bytes)!=need_expected(): raise ValueError('MTP 暂存文件需要人工核对：'+stage)
            ident=old_stage['id']
        else:
            parent=resolve(handle,storage,parts[:-1])
            if parent is None or not parent['folder']: raise ValueError('MTP 目标目录不存在')
            if isinstance(handle, windows_mtp.Device):
                ident = handle.upload(storage, parent['id'], parse(stage)[2][-1], source, cancelled, on_bytes)
            else:
                errors=[];sent=[0]
                @Progress
                def progress(done,total,data):
                    try:
                        cancelled()
                        if on_bytes and done>sent[0]: on_bytes(done-sent[0]);sent[0]=done
                        return 0
                    except Exception as error: errors.append(error);return 1
                metadata=library().LIBMTP_new_file_t()
                metadata.contents.name=C.cast(_libc.strdup(parse(stage)[2][-1].encode()),C.c_char_p)
                metadata.contents.parent,metadata.contents.storage=parent['id'],storage
                metadata.contents.size,metadata.contents.type=source_size,44
                try:
                    result=library().LIBMTP_Send_File_From_File(handle,str(source).encode(),metadata,C.cast(progress,C.c_void_p),None)
                    if errors: raise errors[0]
                    if result: raise RuntimeError('MTP 上传失败；暂存保留：'+stage)
                    ident=metadata.contents.id
                finally: library().LIBMTP_destroy_file_t(metadata)
            if fast_verify:
                staged_entry = resolve(handle, storage, parse(stage)[2])
                if not staged_entry or staged_entry['id'] != ident or staged_entry.get('size') != source_size:
                    raise ValueError('MTP 暂存大小校验不一致')
            elif chd_io.digest(stage,cancelled,on_bytes)!=need_expected(): raise ValueError('MTP 暂存回读不一致')
        cancelled()
        if resolve(handle,storage,parts) is not None: raise ValueError('MTP 目标在上传期间出现')
        _rename(handle, ident, parts[-1])
        if fast_verify:
            final_entry = resolve(handle, storage, parts)
            if not final_entry or final_entry['id'] != ident or final_entry.get('size') != source_size:
                raise ValueError('MTP 目标重命名校验失败')
        elif chd_io.digest(value,cancelled,on_bytes)!=need_expected(): raise ValueError('MTP 目标回读校验失败')


def remove_file(value,expected,cancelled=lambda: None,expected_id=None):
    """Delete one MTP file only when its content still matches the reviewed digest."""
    import chd_io
    from task_control import TaskCancelled
    with session(value) as (handle, storage, parts):
        cancelled();entry=resolve(handle,storage,parts)
        if not entry: raise ValueError('MTP 移除目标不是文件')
        # Identity first: a different object id means the reviewed file is gone
        # and this path belongs to something else — never auto-delete it.
        if expected_id is not None and entry['id']!=expected_id: raise chd_io.RemoveUnverified('待移除对象已变化：'+value)
        if entry['folder']: raise ValueError('MTP 移除目标不是文件')
        def confirm_identity():
            # After a failed read-back, the approved id decides whether retrying
            # is safe; a missing or different object must never be re-attempted.
            try: probe=resolve(handle,storage,parts)
            except Exception: probe=None
            return probe is not None and probe['id']==expected_id
        try:
            actual=chd_io.digest(value,cancelled)
        except TaskCancelled: raise
        except Exception as error:
            if expected_id is not None and not confirm_identity():
                raise chd_io.RemoveUnverified('待移除对象已变化：'+value) from error
            raise
        if actual!=expected:
            if expected_id is not None and not confirm_identity():
                raise chd_io.RemoveUnverified('待移除对象已变化：'+value)
            raise ValueError('MTP 待移除文件已变化：'+value)
        cancelled()
        # The digest read-back can be slow; the path may have moved meanwhile.
        # Re-resolve right before issuing the delete command.
        try:
            current=resolve(handle,storage,parts)
        except Exception as error: raise chd_io.RemoveUnverified('删除前无法确认对象：'+value) from error
        if current is None or current['id']!=entry['id']: raise chd_io.RemoveUnverified('对象已移动或路径已变化：'+value)
        cancelled()
        try:
            failed=_delete(handle, current['id'])
        except Exception as error: raise chd_io.RemoveUnverified('删除指令结果未知：'+value) from error
        # The delete command was issued; a nonzero status is ambiguous — the
        # device may have deleted then reported failure. Presence decides.
        try:
            still=resolve(handle,storage,parts)
        except Exception as error: raise chd_io.RemoveUnverified('删除已执行但无法核对：'+value) from error
        if still is not None:
            if still['id']!=entry['id']: raise chd_io.RemoveUnverified('路径已出现同名新对象：'+value)
            raise RuntimeError('MTP 移除失败' if failed else 'MTP 移除核对失败')
        _invalidate_lpl_cache(value)
        _invalidate_obj_cache(value)


def rename_object(value, name):
    """Rename any MTP object (file or folder); returns the new URI."""
    _invalidate_lpl_cache()
    _invalidate_obj_cache()
    with session(value) as (handle, storage, parts):
        entry = resolve(handle, storage, parts)
        if entry is None:
            raise ValueError('文件已移动或不存在')
        if name == parts[-1]:
            return value
        target = parts[:-1] + [name]
        if resolve(handle, storage, target) is not None:
            raise ValueError('已有同名文件')
        _rename(handle, entry['id'], name)
        updated = resolve(handle, storage, target)
        if not updated or updated['id'] != entry['id']:
            raise RuntimeError('MTP 重命名未通过核对')
        return uri(parse(value)[0], storage, '/'.join(target))


def delete_object(value):
    """Delete one empty MTP folder object."""
    _invalidate_lpl_cache()
    _invalidate_obj_cache()
    with session(value) as (handle, storage, parts):
        entry = resolve(handle, storage, parts)
        if entry is None:
            raise ValueError('对象不存在')
        if _delete(handle, entry['id']):
            raise RuntimeError('MTP 删除失败')
        if resolve(handle, storage, parts) is not None:
            raise RuntimeError('MTP 删除核对失败')
