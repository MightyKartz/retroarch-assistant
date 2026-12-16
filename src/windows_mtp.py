"""Windows Portable Devices bindings, called on one COM thread in the MTP worker."""
import ctypes as C
import hashlib
import sys
from pathlib import Path

from adb_runtime import _parse_windows_usb_id, _NON_ANDROID_WPD_VENDORS
import app_paths


Text, Handle, Size = C.c_wchar_p, C.c_void_p, C.c_uint64
Row = C.CFUNCTYPE(None, Text, Text, Text, Size, C.c_int)
Progress = C.CFUNCTYPE(C.c_int, C.c_uint32)


class WpdError(RuntimeError):
    code = 'mtp_storage_unavailable'


def check(result, function, args):
    if result < 0:
        raise WpdError(f'Windows 文件传输失败（{function.__name__} 0x{result & 0xffffffff:08X}）')
    return result


def library():
    path = app_paths.resource_root()
    if not getattr(sys, 'frozen', False):
        path = path / 'build' / 'wpd'
    lib = C.CDLL(str(path / 'wpd_bridge.dll'))
    for name, args in {
        'init': [], 'list': [Row], 'open': [Text, C.POINTER(Handle)], 'close': [Handle],
        'children': [Handle, Text, Row], 'free': [Handle, Text, C.POINTER(Size)],
        'rename': [Handle, Text, Text], 'delete': [Handle, Text],
        'mkdir': [Handle, Text, Text, Row], 'download': [Handle, Text, Text, Progress],
        'upload': [Handle, Text, Text, Text, Progress, Row],
    }.items():
        function = getattr(lib, 'wpd_' + name)
        function.argtypes, function.restype, function.errcheck = args, C.c_int32, check
    lib.wpd_init()
    return lib


def rows(function, *args):
    result = []
    function(*args, Row(lambda *item: result.append(item)))
    return result


def transfer(function, args, cancelled, on_bytes, *extra):
    errors = []

    @Progress
    def progress(count):
        try:
            cancelled()
            if on_bytes:
                on_bytes(count)
            return 0
        except Exception as exc:
            errors.append(exc)  # Exceptions cannot cross the ctypes callback.
            return 1
    try:
        function(*args, progress, *extra)
    except WpdError:
        if errors:
            raise errors[0]
        raise


def component(name):
    if not name or name in ('.', '..') or any(c in name for c in ('/', '\\', '\0')):
        raise ValueError('无效的掌机文件名')
    return name


class Device:
    def __init__(self, lib, pnp):
        self.lib = lib
        self._ptr = Handle()
        self.roots = {}
        lib.wpd_open(pnp, C.byref(self.ptr))

    @property
    def ptr(self):
        if self._ptr is None:
            raise WpdError('连接已断开，请重新连接后核对文件')
        return self._ptr

    def close(self):
        self.lib.wpd_close(self.ptr)
        self._ptr = None

    def parent(self, storage, ident):
        if storage not in self.roots:
            raise WpdError('掌机存储已变化，请重新连接')
        return ident or self.roots[storage]

    def children(self, storage, parent):
        entries = rows(self.lib.wpd_children, self.ptr, self.parent(storage, parent))
        return [{'id': ident, 'name': component(name), 'folder': bool(folder), 'size': size,
                 'modified': None} for ident, name, _, size, folder in entries]

    def mkdir(self, storage, parent, name):
        return rows(self.lib.wpd_mkdir, self.ptr, self.parent(storage, parent), component(name))[0][0]

    def free(self, storage):
        size = Size()
        self.lib.wpd_free(self.ptr, self.parent(storage, 0), C.byref(size))
        return size.value

    def rename(self, ident, name):
        self.lib.wpd_rename(self.ptr, ident, component(name))

    def delete(self, ident):
        self.lib.wpd_delete(self.ptr, ident)

    def download(self, ident, target, cancelled, on_bytes):
        transfer(self.lib.wpd_download, (self.ptr, ident, str(Path(target).absolute())), cancelled, on_bytes)

    def upload(self, storage, parent, name, source, cancelled, on_bytes):
        ids = []
        transfer(self.lib.wpd_upload, (self.ptr, self.parent(storage, parent), component(name),
                 str(Path(source).absolute())), cancelled, on_bytes, Row(lambda ident, *_: ids.append(ident)))
        return ids[0]


def discover(lib, sessions, uri):
    found = []
    failures = []
    for pnp, name, *_ in rows(lib.wpd_list):
        parsed = _parse_windows_usb_id(pnp)
        if not parsed or parsed[0] in _NON_ANDROID_WPD_VENDORS:
            continue
        usb_serial = parsed[2]
        serial = 'wpd-' + hashlib.sha256(pnp.lower().encode()).hexdigest()[:24]
        try:
            device = Device(lib, pnp)
        except WpdError as exc:
            failures.append(exc)
            continue
        try:
            stores = rows(lib.wpd_children, device.ptr, None)
            items = []
            for ident, label, persistent, *_ in stores:
                # WPD object ids are opaque. Only the URI's storage segment is numeric.
                key = (persistent or ident).encode()
                storage = int.from_bytes(hashlib.sha256(key).digest()[:4], 'big')
                if storage in device.roots:
                    raise WpdError('无法区分掌机存储空间')
                device.roots[storage] = ident
                items.append(dict(serial=serial, usb_serial=usb_serial, storage=storage,
                                  path=uri(serial, storage), device_name=name or 'Android USB',
                                  label=label or ident, transport='mtp'))
            if items:
                sessions[serial] = device
                found.extend(items)
        except WpdError as exc:
            failures.append(exc)
        finally:
            if serial not in sessions:
                device.close()
    if failures and not found:
        raise failures[0]
    return found
