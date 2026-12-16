"""Lightweight home-screen discovery and a small history of opened libraries."""
import json
import re
import shutil
import sys
from adb_runtime import adb_available, usb_android_devices
from pathlib import Path

import app_paths
import retroarch_scanner as scanner
import switch_runtime
from safe_io import atomic_write_json, file_lock


def history_path():
    return app_paths.user_data_dir() / 'recent-libraries.json'


def read_history(config_path=None):
    try:
        entries = json.loads(history_path().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        entries = []
    if not isinstance(entries, list):
        entries = []
    entries = [e for e in entries if isinstance(e, dict) and isinstance(e.get('path'), str)][:5]
    if len(entries) < 5 and config_path:
        try:
            path = json.loads(Path(config_path).read_text(encoding='utf-8')).get('retroarch_root')
            if path and not any(e['path'] == path for e in entries):
                entries.append({'path': path, 'label': Path(path).name})
        except (OSError, ValueError, AttributeError):
            pass
    return entries


def remember(payload, config_path=None):
    path = str(payload.get('path') or '').strip()
    if not path or len(path) > 4096 or not (scanner.is_adb_uri(path) or path.startswith('mtp://') or Path(path).is_absolute()):
        raise ValueError('游戏库路径无效')
    entry = {'path': path, 'label': str(payload.get('label') or Path(path).name)[:120]}
    target = history_path()
    with file_lock(target):
        entries = [entry] + [e for e in read_history(config_path) if e['path'] != path]
        atomic_write_json(target, entries[:5])
    return {'saved': True}


def mtp_sources():
    if sys.platform not in ('darwin', 'win32'):
        return [], None
    import mtp_runtime as mtp
    try:
        devices = mtp.devices()
    except (RuntimeError, OSError) as error:
        return [], str(error)
    result = []
    first_error = None
    for device in devices:
        try:
            scan = (mtp.scan(device['path'], discovery=True) if sys.platform == 'win32'
                    else mtp.scan(device['path']))
        except (RuntimeError, OSError, ValueError) as error:
            first_error = first_error or str(error)
            continue
        root = scan['root_path']
        if not scan['playlists'] and not mtp.parse(root)[2]:
            root = mtp.join(root, 'RetroArch')
        result.append({**device, 'path': root, 'status': 'ready' if scan['playlists'] else 'no_library',
                       **({'device_kind': 'switch'} if scan.get('device_kind') == 'switch' else {})})
    return result, (None if result else first_error)


def discover(config_path=None, adb_runner=None, local_candidates=None, *, use_adb=False, watch=None):
    windows = sys.platform == 'win32' and adb_runner is None
    usb = usb_android_devices() if windows else []
    if windows:
        # Once storage is readable, poll PnP only. Do not reopen the device
        # or rescan playlists while the same USB interfaces remain connected.
        import hashlib
        token = hashlib.sha256(json.dumps(usb, sort_keys=True).encode()).hexdigest()
        if watch == token and usb:
            return {'unchanged': True}
    mtp_devices, mtp_error = mtp_sources() if windows and not use_adb else ([], None)
    # Starting adb itself can trigger a trust prompt. Keep ordinary transfers
    # independent. Existing ADB-only handhelds still connect automatically.
    probe_adb = not windows or use_adb or (not mtp_devices and any(
        d.get('has_adb_interface') and not d.get('has_mtp_interface') for d in usb))
    devices = []
    for device in (scanner.list_adb_devices(adb_runner=adb_runner, include_unavailable=True) if probe_adb else []):
        # Android Studio transports and QEMU guests are not connected handhelds.
        if re.fullmatch(r'emulator-\d+', device['serial']):
            continue
        if device['state'] == 'device' and scanner._run_adb(
                ['-s', device['serial'], 'shell', 'getprop', 'ro.kernel.qemu'],
                timeout=5, adb_runner=adb_runner).strip() == '1':
            continue
        devices.append(device)
    by_serial = {str(d['serial']).lower(): d for d in devices if d.get('serial')}
    sources = []
    for device in devices:
        serial = device['serial']
        state = device['state']
        root, playlists = ('', None)
        if state == 'device':
            root, playlists = scanner._find_adb_root(serial, adb_runner=adb_runner)
            state = 'ready' if playlists else 'no_library'
        sources.append({'path': scanner.adb_uri(serial, root), 'label': device['model'].replace('_', ' ') or serial,
                        'transport': 'adb', 'status': state, 'serial': serial})
    if not windows and adb_runner is None:
        mtp_devices, mtp_error = mtp_sources()
    sources.extend(mtp_devices)
    if adb_runner is None and not mtp_devices:
        usb_added = 0
        has_switch_source = any(source.get('device_kind') == 'switch' and source.get('status') in ('ready', 'no_library')
                                for source in sources)
        for device in (usb if windows else usb_android_devices()):
            serial = str(device.get('serial') or '').strip()
            if device.get('device_kind') == 'switch':
                if has_switch_source or (serial and serial.lower() in by_serial):
                    continue
                sources.append({'path': '', 'serial': serial, 'label': device.get('label') or 'Nintendo Switch',
                                'transport': 'adb', 'status': 'usb_only', 'device_kind': 'switch', 'hint': 'switch_ums',
                                'error': mtp_error})
                usb_added += 1
                continue
            if serial and serial.lower() in by_serial:
                continue
            if sys.platform != 'darwin' and by_serial and not serial:
                continue
            hint = None
            if sys.platform != 'darwin':
                hint = ('file_transfer' if windows and not use_adb else
                        'adb_driver' if device.get('has_adb_interface') else 'enable_usb_debug')
            entry = {'path': '', 'serial': serial, 'label': device.get('label') or 'Android USB',
                     'transport': 'adb', 'status': 'usb_only',
                     'error': mtp_error}
            if hint:
                entry['hint'] = hint
            sources.append(entry)
            usb_added += 1
        if sys.platform in ('darwin', 'win32') and mtp_error and usb_added == 0 and not devices:
            sources.append({'path': '', 'serial': 'mtp-usb', 'label': 'Android USB', 'transport': 'adb',
                            'status': 'usb_only', 'error': mtp_error})
    seen = set()
    candidates = scanner.default_scan_candidates() if local_candidates is None else local_candidates
    for candidate in candidates:
        if not candidate.get('exists'):
            continue
        root, playlists = scanner._infer_layout(Path(candidate['path']))
        if str(root) in seen:
            continue
        is_switch = switch_runtime.is_switch_root(str(root))
        if is_switch:
            seen.add(str(root))
            has_lpl = bool(playlists and playlists.is_dir() and any(
                file.is_file() and file.suffix.lower() == '.lpl' for file in playlists.iterdir()))
            volume = root.parent.name or str(root.parent).rstrip('\\/')
            label = f'Nintendo Switch ({volume})' if volume else 'Nintendo Switch'
            sources.append({'path': str(root), 'label': label, 'transport': 'local',
                            'status': 'ready' if has_lpl else 'no_library', 'device_kind': 'switch',
                            'sd_root': switch_runtime.sd_root(str(root))})
            continue
        if not playlists or not playlists.is_dir():
            continue
        seen.add(str(root))
        sources.append({'path': str(root), 'label': root.name, 'transport': 'local', 'status': 'ready'})
    if any(source.get('device_kind') == 'switch' and source.get('status') in ('ready', 'no_library') for source in sources):
        sources = [source for source in sources
                   if not (source.get('device_kind') == 'switch' and source.get('status') == 'usb_only')]
    connected_paths = {source['path'].rstrip('/') for source in sources if source['path']}
    recent = []
    for entry in read_history(config_path):
        path = entry['path']
        if path.rstrip('/') in connected_paths:
            continue
        if path.startswith('mtp://'):
            source = next((entry for entry in mtp_devices if entry['path'] == path), None)
            recent.append({**entry, 'transport':'mtp', 'status':'ready' if source else 'disconnected'})
            continue
        if scanner.is_adb_uri(path):
            serial, _ = scanner.parse_adb_uri(path)
            device = by_serial.get(str(serial).lower())
            status = 'ready' if device and device['state'] == 'device' else device['state'] if device else 'disconnected'
            transport = 'adb'
        else:
            status = 'ready' if Path(path).exists() else 'missing'
            transport = 'local'
        recent.append({**entry, 'status': status, 'transport': transport})
    return {'sources': sources, 'recent': recent,
            'adb_available': bool(adb_runner or adb_available()),
            'platform': sys.platform, 'mtp_supported': sys.platform in ('darwin', 'win32'),
            **({'usb_token': token, 'use_adb': use_adb} if windows else {})}
