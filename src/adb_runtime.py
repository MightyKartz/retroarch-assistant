"""Resolve the bundled Android bridge and discover Android USB hardware."""
from functools import lru_cache
import hashlib
from pathlib import Path
import re
import shutil
import sys
import subprocess
import tempfile
import app_paths

ANDROID_USB_VENDORS = {
    0x18d1, 0x17ef, 0x22b8, 0x04e8, 0x2717, 0x12d1, 0x3666, 0x22d9,
    0x2d95, 0x2a70, 0x19d2, 0x0b05, 0x0fce, 0x2a45, 0x2970, 0x2ae5,
    0x05c6, 0x0e8d, 0x2207, 0x1f3a, 0x1782, 0x1b8e,
}

_NON_ANDROID_WPD_VENDORS = {0x05ac, 0x04a9, 0x04b0, 0x04cb, 0x07b4, 0x04da, 0x0a17, 0x2672}

_ANDROID_PRODUCT_TOKENS = (
    'android', 'legion', 'y700', 'tb-', 'tb32', 'tb97', 'lenovo tab', 'pad', 'tab',
    'retroid', 'odin', 'ayaneo', 'anbernic', 'pocket', 'galaxy', 'xiaomi', 'redmi',
    'oneplus', 'pixel',
)
_NON_MOBILE_CLASSES = {0x01, 0x03, 0x07, 0x09, 0x0B, 0x0E, 0xE0}
_CDC_ETHERNET_CLASSES = {0x02, 0x0A}


def bundled_adb():
    return app_paths.resource_root() / 'platform-tools' / ('adb.exe' if sys.platform == 'win32' else 'adb')


@lru_cache(maxsize=4)
def cached_windows_adb(source, cache):
    # The adb server may outlive its client. Run it outside the installed
    # directory so Windows can replace or remove the application files.
    digest = hashlib.sha256()
    for file in sorted(source.iterdir()):
        digest.update(file.name.encode('utf-8'))
        digest.update(hashlib.sha256(file.read_bytes()).digest())
    destination = cache / 'adb' / digest.hexdigest()
    if not destination.is_dir():
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
            staged = shutil.copytree(source, Path(temporary) / 'platform-tools')
            try:
                staged.rename(destination)
            except FileExistsError:
                # Another instance using the same cache published this bundle.
                pass
    return destination / 'adb.exe'


def adb_executable():
    bundled = bundled_adb()
    if bundled.is_file():
        if sys.platform == 'win32' and getattr(sys, 'frozen', False):
            return str(cached_windows_adb(bundled.parent, app_paths.cache_dir()))
        return str(bundled)
    if getattr(sys, 'frozen', False) and sys.platform in ('darwin', 'win32'):
        raise FileNotFoundError('安装包缺少 ADB，请重新下载完整的 RetroArch 助手安装包')
    return shutil.which('adb') or 'adb'


def adb_available():
    return bundled_adb().is_file() or bool(shutil.which('adb'))


def subprocess_options():
    return {'creationflags': subprocess.CREATE_NO_WINDOW} if sys.platform == 'win32' else {}


def check_bundled_adb():
    path = bundled_adb()
    if not path.is_file():
        raise RuntimeError('Packaged ADB is missing')
    result = subprocess.run([str(path), 'version'], capture_output=True, text=True,
                            encoding='utf-8', errors='replace',
                            check=True, timeout=15, **subprocess_options())
    if 'Android Debug Bridge version' not in result.stdout:
        raise RuntimeError('Packaged ADB version check failed')
    return result.stdout.strip()


def _usb_interface_records(node):
    records = []
    def walk(value):
        if isinstance(value, dict):
            keys = {'bInterfaceClass', 'bInterfaceSubClass', 'bInterfaceProtocol',
                    'USB Interface Name', 'IORegistryEntryName'}
            if keys & value.keys() and 'bInterfaceClass' in value:
                records.append(value)
            for child in value.get('IORegistryEntryChildren') or []:
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)
    walk(node.get('IORegistryEntryChildren') or [])
    return records


def _interface_number(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _classification_interfaces(device):
    interfaces = []
    for item in _usb_interface_records(device):
        interfaces.append({
            'class': _interface_number(item.get('bInterfaceClass')),
            'subclass': _interface_number(item.get('bInterfaceSubClass')),
            'protocol': _interface_number(item.get('bInterfaceProtocol')),
            'name': str(item.get('USB Interface Name') or item.get('IORegistryEntryName') or ''),
        })
    return interfaces


def _is_switch_usb(vendor_id, product_id, interfaces, is_wpd=False):
    if vendor_id != 0x057e:
        return False
    triples = {(item['class'], item['subclass'], item['protocol']) for item in interfaces}
    classes = {item['class'] for item in interfaces}
    has_mtp = (0x06, 0x01, 0x01) in triples
    pure_hid = classes == {0x03} or (0x03 in classes and not has_mtp and interfaces)
    return not pure_hid and (product_id in {0x2000} or is_wpd or has_mtp)


def _android_device_fields(vendor_id, product_id, serial, label, interfaces):
    triples = {(item['class'], item['subclass'], item['protocol']) for item in interfaces}
    classes = {item['class'] for item in interfaces}
    names = [item['name'] for item in interfaces]
    has_adb = (0xFF, 0x42, 0x01) in triples
    has_mtp_name = any('mtp' in name.lower() for name in names)
    has_ptp = (0x06, 0x01, 0x01) in triples
    has_vendor_if = 0xFF in classes
    product_hint = any(token in str(label or '').lower() for token in _ANDROID_PRODUCT_TOKENS)
    non_mobile_only = bool(interfaces) and classes <= (_NON_MOBILE_CLASSES | _CDC_ETHERNET_CLASSES) \
        and not (has_adb or has_mtp_name or has_ptp or has_vendor_if)
    accepted = has_adb or has_mtp_name or vendor_id == 0x18d1
    if not accepted and vendor_id in ANDROID_USB_VENDORS and not non_mobile_only:
        accepted = has_ptp or (has_vendor_if and bool(serial)) or (product_hint and bool(serial))
    if _is_switch_usb(vendor_id, product_id, interfaces):
        return {
            'serial': str(serial or ''),
            'label': str(label if label and label != 'Android USB' else 'Nintendo Switch'),
            'vendor_id': vendor_id,
            'product_id': product_id,
            'has_adb_interface': False,
            'has_mtp_interface': True,
            'device_kind': 'switch',
        }
    if not accepted:
        return None
    return {
        'serial': str(serial or ''),
        'label': str(label or 'Android USB'),
        'vendor_id': vendor_id,
        'product_id': product_id,
        'has_adb_interface': bool(has_adb),
        'has_mtp_interface': bool(has_mtp_name or (has_ptp and (vendor_id in ANDROID_USB_VENDORS or has_adb))),
    }


def _dedupe_usb_devices(devices):
    result = []
    keys = set()
    for device in devices:
        serial = str(device.get('serial') or '').strip().lower()
        key = ('serial', serial) if serial else ('vpid', device.get('vendor_id'), device.get('product_id'), device.get('label'))
        if key in keys:
            continue
        keys.add(key)
        result.append(device)
    return result


def _classify_darwin_usb_devices(devices):
    result = []
    for device in devices or []:
        if not isinstance(device, dict) or _interface_number(device.get('bDeviceClass')) == 0x09:
            continue
        try:
            vendor_id = int(device.get('idVendor'))
            product_id = int(device.get('idProduct'))
        except (TypeError, ValueError):
            continue
        entry = _android_device_fields(
            vendor_id, product_id,
            device.get('USB Serial Number') or '',
            device.get('USB Product Name') or 'Android USB',
            _classification_interfaces(device),
        )
        if entry:
            result.append(entry)
    return _dedupe_usb_devices(result)


def _parse_windows_usb_id(instance_id):
    match = re.search(r'USB[#\\]VID_([0-9A-F]{4})&PID_([0-9A-F]{4})(?:&MI_[0-9A-F]+)?(?:[#\\])([^#\\]+)', instance_id or '', re.I)
    if not match:
        return None
    serial = match.group(3).split('#', 1)[0].split('\\', 1)[0]
    if '&' in serial:
        serial = ''
    return int(match.group(1), 16), int(match.group(2), 16), serial


def _classify_windows_pnp_devices(wpd_records, usb_records):
    entries = {}
    order = []

    def merge(vid, pid, serial, label='', adb=False, mtp=False, device_kind='android'):
        key = ('serial', serial.lower()) if serial else ('vpid', vid, pid)
        entry = entries.get(key)
        if entry is None and not serial:
            same_device = [candidate for candidate in entries.values()
                           if candidate['vendor_id'] == vid and candidate['product_id'] == pid]
            if len(same_device) == 1:
                entry = same_device[0]
        if entry is None:
            entry = {'serial': serial, 'label': label or ('Nintendo Switch' if device_kind == 'switch' else 'Android USB'),
                     'vendor_id': vid, 'product_id': pid,
                     'has_adb_interface': False, 'has_mtp_interface': False}
            if device_kind == 'switch':
                entry['device_kind'] = 'switch'
            entries[key] = entry
            order.append(key)
        if serial and not entry.get('serial'):
            entry['serial'] = serial
        if label and entry.get('label') in ('', 'Android USB'):
            entry['label'] = label
        entry['has_adb_interface'] = bool(entry['has_adb_interface'] or adb)
        entry['has_mtp_interface'] = bool(entry['has_mtp_interface'] or mtp)
        return key

    for record in wpd_records or []:
        instance_id = str(record.get('instance_id') or '')
        if 'STORAGE#VOLUME' in instance_id.upper():
            continue
        parsed = _parse_windows_usb_id(instance_id)
        if not parsed or parsed[0] in _NON_ANDROID_WPD_VENDORS:
            continue
        vid, pid, serial = parsed
        kind = 'switch' if vid == 0x057e else 'android'
        merge(vid, pid, serial, str(record.get('name') or ('Nintendo Switch' if kind == 'switch' else 'Android USB')),
              mtp=True, device_kind=kind)

    for record in usb_records or []:
        instance_id = str(record.get('instance_id') or '')
        parsed = _parse_windows_usb_id(instance_id)
        if not parsed or parsed[0] in _NON_ANDROID_WPD_VENDORS:
            continue
        vid, pid, serial = parsed
        ids = '\n'.join(str(value) for value in (record.get('compatible_ids') or []) + (record.get('hardware_ids') or [])).lower()
        adb = 'usb\\class_ff&subclass_42&prot_01' in ids
        ptp = 'usb\\class_06&subclass_01&prot_01' in ids
        mtp = ptp and vid in ANDROID_USB_VENDORS
        kind = 'android'
        if vid == 0x057e:
            kind = 'switch'
            mtp = bool(ptp or pid == 0x2000)
            adb = False
        if not (adb or mtp or vid == 0x18d1):
            continue
        merge(vid, pid, serial, str(record.get('name') or ('Nintendo Switch' if kind == 'switch' else 'Android USB')),
              adb=adb, mtp=mtp, device_kind=kind)

    # A composite child interface may be enumerated before its parent. Fold a
    # serialless (vid, pid) record into the parent record when one appears later.
    for key, entry in list(entries.items()):
        if not (isinstance(key, tuple) and len(key) == 3 and key[0] == 'vpid') or entry.get('serial'):
            continue
        _, vid, pid = key
        parents = [candidate_key for candidate_key, candidate in entries.items()
                   if candidate_key != key and candidate['vendor_id'] == vid
                   and candidate['product_id'] == pid and candidate.get('serial')]
        if len(parents) != 1:
            continue
        parent = entries[parents[0]]
        parent['has_adb_interface'] = bool(parent['has_adb_interface'] or entry['has_adb_interface'])
        parent['has_mtp_interface'] = bool(parent['has_mtp_interface'] or entry['has_mtp_interface'])
        entries.pop(key, None)
        order = [candidate for candidate in order if candidate != key]

    return [entries[key] for key in order if key in entries]


def _windows_usb_android_devices():
    try:
        import ctypes
        cfgmgr32 = ctypes.WinDLL('cfgmgr32')
        cfgmgr32.CM_Get_Device_ID_List_SizeW.argtypes = [ctypes.POINTER(ctypes.c_ulong), ctypes.c_wchar_p, ctypes.c_ulong]
        cfgmgr32.CM_Get_Device_ID_List_SizeW.restype = ctypes.c_ulong
        cfgmgr32.CM_Get_Device_ID_ListW.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong]
        cfgmgr32.CM_Get_Device_ID_ListW.restype = ctypes.c_ulong
        cfgmgr32.CM_Locate_DevNodeW.argtypes = [ctypes.POINTER(ctypes.c_ulong), ctypes.c_wchar_p, ctypes.c_ulong]
        cfgmgr32.CM_Locate_DevNodeW.restype = ctypes.c_ulong
        cfgmgr32.CM_Get_DevNode_Registry_PropertyW.argtypes = [ctypes.c_ulong, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong), ctypes.c_ulong]
        cfgmgr32.CM_Get_DevNode_Registry_PropertyW.restype = ctypes.c_ulong
        wpd_class = '{EEC5AD98-8080-425F-922A-DABF3DE3F69A}'

        def id_list(filter_value, flags):
            length = ctypes.c_ulong(0)
            if cfgmgr32.CM_Get_Device_ID_List_SizeW(ctypes.byref(length), filter_value, flags) != 0 or not length.value:
                return []
            buffer = ctypes.create_unicode_buffer(length.value)
            if cfgmgr32.CM_Get_Device_ID_ListW(filter_value, buffer, length.value, flags) != 0:
                return []
            return [item for item in ''.join(buffer[:length.value]).split('\x00') if item]

        def property_text(devinst, prop):
            kind = ctypes.c_ulong(0)
            size = ctypes.c_ulong(0)
            cfgmgr32.CM_Get_DevNode_Registry_PropertyW(devinst, prop, ctypes.byref(kind), None, ctypes.byref(size), 0)
            if not size.value:
                return ''
            raw = ctypes.create_unicode_buffer(size.value // 2 + 2)
            if cfgmgr32.CM_Get_DevNode_Registry_PropertyW(devinst, prop, ctypes.byref(kind), raw, ctypes.byref(size), 0) != 0:
                return ''
            return raw.value or ''

        def property_multi(devinst, prop):
            kind = ctypes.c_ulong(0)
            size = ctypes.c_ulong(0)
            cfgmgr32.CM_Get_DevNode_Registry_PropertyW(devinst, prop, ctypes.byref(kind), None, ctypes.byref(size), 0)
            if not size.value:
                return []
            raw = (ctypes.c_wchar * (size.value // 2 + 2))()
            if cfgmgr32.CM_Get_DevNode_Registry_PropertyW(devinst, prop, ctypes.byref(kind), raw, ctypes.byref(size), 0) != 0:
                return []
            text = ''.join(raw[:size.value // 2])
            return [item for item in text.split('\x00') if item]

        def records(filter_value, flags, with_ids=False):
            output = []
            for instance_id in id_list(filter_value, flags):
                devinst = ctypes.c_ulong(0)
                if cfgmgr32.CM_Locate_DevNodeW(ctypes.byref(devinst), instance_id, 0) != 0:
                    continue
                name = property_text(devinst, 0x0D) or property_text(devinst, 0x01)
                record = {'instance_id': instance_id, 'name': name}
                if with_ids:
                    record['compatible_ids'] = property_multi(devinst, 0x03)
                    record['hardware_ids'] = property_multi(devinst, 0x02)
                output.append(record)
            return output

        return _classify_windows_pnp_devices(
            records(wpd_class, 0x00000300),
            records('USB', 0x00000101, with_ids=True),
        )
    except Exception:
        return []


def _linux_hex(path):
    try:
        return int(path.read_text().strip(), 16)
    except (OSError, ValueError):
        return None


def _classify_linux_sysfs_devices(sysfs_root=Path('/sys/bus/usb/devices')):
    result = []
    try:
        children = sorted(Path(sysfs_root).iterdir())
    except OSError:
        return []
    for device_dir in children:
        vendor_path = device_dir / 'idVendor'
        product_path = device_dir / 'idProduct'
        if ':' in device_dir.name or not vendor_path.is_file() or not product_path.is_file():
            continue
        if _linux_hex(device_dir / 'bDeviceClass') == 0x09:
            continue
        vendor_id = _linux_hex(vendor_path)
        product_id = _linux_hex(product_path)
        if vendor_id is None or product_id is None:
            continue
        interfaces = []
        for interface_dir in sorted(device_dir.glob(device_dir.name + ':*')):
            interface_class = _linux_hex(interface_dir / 'bInterfaceClass')
            if interface_class is None:
                continue
            try:
                name = (interface_dir / 'interface').read_text(errors='replace').strip()
            except OSError:
                name = ''
            interfaces.append({
                'class': interface_class,
                'subclass': _linux_hex(interface_dir / 'bInterfaceSubClass') or 0,
                'protocol': _linux_hex(interface_dir / 'bInterfaceProtocol') or 0,
                'name': name,
            })
        try:
            serial = (device_dir / 'serial').read_text(errors='replace').strip()
        except OSError:
            serial = ''
        try:
            label = (device_dir / 'product').read_text(errors='replace').strip() or 'Android USB'
        except OSError:
            label = 'Android USB'
        entry = _android_device_fields(vendor_id, product_id, serial, label, interfaces)
        if entry:
            result.append(entry)
    return _dedupe_usb_devices(result)


def usb_android_devices():
    """Expose Android USB hardware before ADB is usable, on each desktop platform."""
    if sys.platform == 'darwin':
        import plistlib
        try:
            result = subprocess.run(['ioreg', '-r', '-c', 'IOUSBHostDevice', '-a'], capture_output=True, timeout=8, check=True)
            if not result.stdout.strip():
                return []
            return _classify_darwin_usb_devices(plistlib.loads(result.stdout))
        except (subprocess.SubprocessError, OSError, ValueError, plistlib.InvalidFileException):
            return []
    if sys.platform == 'win32':
        return _windows_usb_android_devices()
    if sys.platform.startswith('linux'):
        return _classify_linux_sysfs_devices()
    return []
