import json
import lpl_codec
from adb_runtime import adb_executable, subprocess_options
import os
import hashlib
import shlex
import re
import subprocess
import sys
import time
from pathlib import Path
from system_resources import is_system_resource
from rom_paths import disc_group, preferred_disc_entry


PLAYLIST_DIR_NAMES = {"playlists", "playlist"}
THUMBNAIL_DIR_NAMES = {"thumbnails", "thumbnail"}
ADB_RETROARCH_ROOTS = [
    "/sdcard/RetroArch",
    "/storage/emulated/0/RetroArch",
    "/storage/emulated/0/retroarch",
    "/storage/emulated/0/Android/data/com.retroarch/files",
    "/storage/emulated/0/Android/data/com.retroarch.aarch64/files",
    "/storage/emulated/0/Android/data/com.retroarch.ra32/files",
    "/storage/emulated/0/Android/data/com.retroarch.ra64/files",
]


def _path_string(path):
    return str(path) if path else None


def _safe_resolve(path):
    return Path(path).expanduser().resolve(strict=False)


def is_adb_uri(path):
    return isinstance(path, str) and path.startswith("adb://")


def adb_uri(serial, remote_path=""):
    if not remote_path:
        return f"adb://{serial}"
    return f"adb://{serial}{remote_path if remote_path.startswith('/') else '/' + remote_path}"


def parse_adb_uri(uri):
    if not is_adb_uri(uri):
        raise ValueError(f"Not an ADB URI: {uri}")
    rest = uri[len("adb://"):]
    if "/" not in rest:
        return rest, ""
    serial, remote_path = rest.split("/", 1)
    return serial, "/" + remote_path


def _unique_paths(paths):
    seen = set()
    unique = []
    for path in paths:
        text = str(path)
        if text in seen:
            continue
        seen.add(text)
        unique.append(path)
    return unique


def _collapsed_playlist_items(items):
    preferred = preferred_disc_entry(items)
    collapsed = []
    for index, item in enumerate(items):
        key = disc_group(item.get('path'), item.get('label')) if isinstance(item, dict) else None
        if key and key in preferred and preferred[key] != index:
            continue
        collapsed.append(item)
    return collapsed


def _windows_drive_roots():
    if sys.platform != 'win32':
        return []
    try:
        import ctypes
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
        roots = []
        for index in range(26):
            if not bitmask & (1 << index):
                continue
            root = Path(f'{chr(ord("A") + index)}:\\')
            drive_type = ctypes.windll.kernel32.GetDriveTypeW(str(root))
            if drive_type in (2, 3):
                roots.append(root)
        return roots
    except Exception:
        return []


def default_scan_candidates():
    """Return shallow RetroArch root candidates without recursively walking drives."""
    home = Path.home()
    candidates = [
        # macOS official & Steam
        home / "Library" / "Application Support" / "RetroArch",
        home / "Library" / "Application Support" / "Steam" / "steamapps" / "common" / "RetroArch",
        # Linux / Steam Deck native, Flatpak / EmuDeck, and Steam
        home / ".config" / "retroarch",
        home / ".var" / "app" / "org.libretro.RetroArch" / "config" / "retroarch",
        home / ".local" / "share" / "Steam" / "steamapps" / "common" / "RetroArch",
        home / ".steam" / "steam" / "steamapps" / "common" / "RetroArch",
        # Generic home / working directory
        home / "RetroArch",
        Path.cwd() / "RetroArch",
        Path.cwd() / "retroarch",
    ]

    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates.append(Path(appdata) / "RetroArch")

    for program_files_key in ("ProgramFiles(x86)", "ProgramFiles"):
        program_files = os.environ.get(program_files_key)
        if program_files:
            candidates.append(Path(program_files) / "Steam" / "steamapps" / "common" / "RetroArch")

    for drive in _windows_drive_roots():
        candidates.extend([
            drive / "RetroArch",
            drive / "retroarch",
            drive / "retroarch" / "playlists",
            drive / "RetroArch" / "playlists",
            drive / "SteamLibrary" / "steamapps" / "common" / "RetroArch",
        ])

    mount_roots = [Path("/Volumes"), Path("/run/media") / os.environ.get("USER", ""), Path("/media") / os.environ.get("USER", ""), Path("/mnt")]
    for mount_root in mount_roots:
        if not mount_root.exists() or not mount_root.is_dir():
            continue
        try:
            for child in mount_root.iterdir():
                if not child.is_dir():
                    continue
                candidates.extend([
                    child / "RetroArch",
                    child / "retroarch",
                    child / "retroarch" / "playlists",
                    child / "RetroArch" / "playlists",
                    child / "steamapps" / "common" / "RetroArch",
                ])
        except OSError:
            continue

    return [
        {
            "path": str(path),
            "exists": path.exists(),
            "label": path.name or str(path),
            "transport": "local",
        }
        for path in _unique_paths(candidates)
    ]


def _run_adb(args, timeout=10, adb_runner=None):
    if adb_runner:
        return adb_runner(args, timeout=timeout)

    try:
        result = subprocess.run(
            [adb_executable()] + list(args), **subprocess_options(),
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=timeout,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return ""
    if result.returncode != 0:
        # Command diagnostics must never become discovered device paths.
        return ""
    return result.stdout


def list_adb_devices(adb_runner=None, include_unavailable=False):
    output = _run_adb(["devices", "-l"], timeout=15, adb_runner=adb_runner)
    devices = []
    for line in output.splitlines():
        line = line.strip()
        if not line or line.startswith("List of devices"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        state = parts[1]
        meta_tokens = parts[2:]
        if state == 'authorizing':
            state = 'unauthorized'
        elif state == 'no' and len(parts) >= 3 and parts[2] == 'permissions':
            state = 'no_permissions'
            meta_tokens = parts[3:]
        if state not in ({'device', 'offline', 'unauthorized', 'no_permissions'} if include_unavailable else {'device'}):
            continue
        meta = {}
        for token in meta_tokens:
            if ":" in token:
                key, value = token.split(":", 1)
                meta[key] = value
        devices.append({
            "serial": parts[0],
            "model": meta.get("model", ""),
            "device": meta.get("device", ""),
            "transport": "adb",
            **({'state': state} if include_unavailable else {}),
        })
    return devices


def adb_scan_candidates(adb_runner=None):
    candidates = []
    for device in list_adb_devices(adb_runner=adb_runner):
        label = device.get("model") or device.get("serial")
        candidates.append({
            "path": adb_uri(device["serial"]),
            "exists": True,
            "label": f"{label} (ADB)",
            "transport": "adb",
            "device": device,
        })
    return candidates


def _find_child_dir(root, names):
    for name in names:
        candidate = root / name
        if candidate.exists() and candidate.is_dir():
            return candidate
    if not root.exists() or not root.is_dir():
        return None
    try:
        for child in root.iterdir():
            if child.is_dir() and child.name.lower() in names:
                return child
    except OSError:
        return None
    return None


def _find_config(root):
    for candidate in (root / "retroarch.cfg", root / "config" / "retroarch.cfg"):
        if candidate.exists() and candidate.is_file():
            return candidate
    return None


def configured_directory(root, settings, key):
    value = settings.get(key, '').strip().replace('\\', '/')
    if not value or value.casefold() == 'default' or value.startswith(('//', '/storage/', '/sdcard/', 'sdmc:/')):
        return None
    if os.name != 'nt' and re.match('^[A-Za-z]:', value):
        return None
    if value.startswith(':/'):
        value = value[2:]
    path = (root / Path(value).expanduser()).resolve()
    # Never create a foreign drive or a stale absolute tree from a downloaded pack.
    if path.is_dir() or (not path.exists() and path.is_relative_to(root.resolve())):
        return path
    return None


def local_layout(root):
    config = _find_config(root)
    settings = {}
    if config:
        text = config.read_text(encoding='utf-8-sig', errors='replace')
        settings = dict(re.findall(r'^\s*(\w+)\s*=\s*"([^"\n]*)"', text, re.M))
    lists = configured_directory(root, settings, 'playlist_directory')
    artwork = configured_directory(root, settings, 'thumbnails_directory')
    if not lists:
        lists = _find_child_dir(root, PLAYLIST_DIR_NAMES)
        if not lists and root.is_dir() and any(p.suffix.lower() == '.lpl' and p.is_file() for p in root.iterdir()):
            lists = root
    return lists, artwork or _find_child_dir(root, THUMBNAIL_DIR_NAMES) or root / 'thumbnails'


def _infer_layout(target, *, wrapper=False):
    if target.is_file() and target.suffix.lower() == ".lpl":
        playlists_dir = target.parent
        root = playlists_dir.parent if playlists_dir.name.lower() in PLAYLIST_DIR_NAMES else playlists_dir
        return root, playlists_dir

    if target.name.lower() in PLAYLIST_DIR_NAMES:
        return target.parent, target

    lists, _ = local_layout(target)
    if wrapper and not lists and target.is_dir() and not _find_config(target):
        candidates = [p for p in target.iterdir() if p.name.casefold() in {'retroarch', 'retroarch-win64', 'retroarch-win32'}
                      and p.is_dir() and not p.is_symlink()]
        if len(candidates) == 1:
            nested = candidates[0]
            nested_lists, _ = local_layout(nested)
            if nested_lists or _find_config(nested):
                return nested, nested_lists
    return target, lists


def _system_from_db_name(db_name):
    if not db_name:
        return ""
    return os.path.splitext(db_name.replace('\\', '/').rsplit('/', 1)[-1])[0]


def _read_playlist_summary(path):
    base = {
        "name": path.name,
        "path": str(path),
        "system": os.path.splitext(path.name)[0],
        "db_name": "",
        "item_count": 0,
        "valid": False,
        "error": None,
        "sample_labels": [],
        "modified_at": int(path.stat().st_mtime),
    }

    try:
        content = path.read_bytes()
        base["revision"] = hashlib.sha256(content).hexdigest()
        data = lpl_codec.loads(content)
        items = data.get("items", [])
        if not isinstance(items, list):
            raise ValueError("Playlist items must be a list")

        db_name = ""
        for item in items:
            if isinstance(item, dict) and item.get("db_name") not in (None, "", "DETECT"):
                db_name = item.get("db_name")
                break

        system = _system_from_db_name(db_name) or base['system']
        items = _collapsed_playlist_items([item for item in items if not is_system_resource(item, system)])
        sample_labels = [
            item.get("label") or os.path.basename(item.get("path", ""))
            for item in items[:3]
            if isinstance(item, dict)
        ]

        base.update({
            "system": system,
            "db_name": db_name,
            "item_count": len(items),
            "valid": True,
            "sample_labels": sample_labels,
        })
    except Exception as exc:
        base["error"] = str(exc)

    return base


def read_playlist_summary(path):
    if path.startswith('mtp://'):
        from mtp_runtime import read_playlist_summary as read_mtp_summary
        return read_mtp_summary(path)
    if is_adb_uri(path):
        return _read_adb_playlist_summary(*parse_adb_uri(path))
    return _read_playlist_summary(Path(path))


def _list_playlists(playlists_dir):
    if not playlists_dir or not playlists_dir.exists() or not playlists_dir.is_dir():
        return []
    try:
        paths = sorted(
            [path for path in playlists_dir.iterdir() if not path.name.startswith(".") and path.is_file() and path.suffix.lower() == ".lpl"],
            key=lambda path: path.name.lower(),
        )
    except OSError:
        return []
    return [_read_playlist_summary(path) for path in paths]


def _adb_shell(serial, script, timeout=12, adb_runner=None):
    return _run_adb(["-s", serial, "shell", script], timeout=timeout, adb_runner=adb_runner)


def _adb_cat(serial, remote_path, timeout=20, adb_runner=None):
    return _run_adb(["-s", serial, "exec-out", "cat", remote_path], timeout=timeout, adb_runner=adb_runner)


def _adb_first_line(output):
    for line in (output or "").splitlines():
        line = line.strip()
        if line:
            return line
    return ""


def _find_adb_root(serial, requested_path="", adb_runner=None):
    if requested_path and requested_path.endswith(".lpl"):
        playlists_dir = os.path.dirname(requested_path)
        root = os.path.dirname(playlists_dir) if os.path.basename(playlists_dir).lower() in PLAYLIST_DIR_NAMES else playlists_dir
        return root, playlists_dir

    if requested_path and os.path.basename(requested_path).lower() in PLAYLIST_DIR_NAMES:
        return os.path.dirname(requested_path), requested_path

    if requested_path:
        script = f'if [ -d {shlex.quote(requested_path + "/playlists")} ]; then echo {shlex.quote(requested_path)}; fi'
        found = _adb_first_line(_adb_shell(serial, script, adb_runner=adb_runner))
        if found:
            return found, f"{found}/playlists"

    quoted_roots = " ".join(shlex.quote(path) for path in ADB_RETROARCH_ROOTS)
    script = (
        f"first=\"\"; for p in {quoted_roots} /storage/*/RetroArch /storage/*/retroarch; do "
        "for sub in playlists Playlists playlist; do "
        "if [ -d \"$p/$sub\" ]; then "
        "if [ -z \"$first\" ]; then first=\"$p/$sub\"; fi; "
        "for f in \"$p/$sub\"/*.lpl; do "
        "if [ -f \"$f\" ]; then echo \"$p/$sub\"; exit 0; fi; "
        "done; "
        "fi; "
        "done; "
        "done; "
        "if [ -n \"$first\" ]; then echo \"$first\"; fi"
    )
    found = _adb_first_line(_adb_shell(serial, script, adb_runner=adb_runner))
    if found:
        if os.path.basename(found).lower() in PLAYLIST_DIR_NAMES:
            return os.path.dirname(found), found
        return found, f"{found}/playlists"
    return requested_path, None


def _find_adb_thumbnails(serial, root, adb_runner=None):
    if not root:
        return ""
    script = f'if [ -d {shlex.quote(root + "/thumbnails")} ]; then echo {shlex.quote(root + "/thumbnails")}; fi'
    return _adb_first_line(_adb_shell(serial, script, adb_runner=adb_runner))


def _find_adb_config(serial, root, adb_runner=None):
    candidates = [
        f"{root}/retroarch.cfg" if root else "",
        f"{root}/config/retroarch.cfg" if root else "",
        "/storage/emulated/0/Android/data/com.retroarch/files/retroarch.cfg",
        "/storage/emulated/0/Android/data/com.retroarch.aarch64/files/retroarch.cfg",
        "/storage/emulated/0/Android/data/com.retroarch.ra32/files/retroarch.cfg",
        "/storage/emulated/0/Android/data/com.retroarch.ra64/files/retroarch.cfg",
    ]
    quoted = " ".join(shlex.quote(path) for path in candidates if path)
    script = f"for c in {quoted}; do if [ -f \"$c\" ]; then echo \"$c\"; break; fi; done"
    return _adb_first_line(_adb_shell(serial, script, adb_runner=adb_runner))


def _adb_stat_mtime(serial, remote_path, adb_runner=None):
    script = f"stat -c %Y {shlex.quote(remote_path)} 2>/dev/null || echo 0"
    output = _adb_first_line(_adb_shell(serial, script, adb_runner=adb_runner))
    try:
        return int(output)
    except (TypeError, ValueError):
        return 0


def _read_adb_playlist_summary(serial, remote_path, adb_runner=None):
    base = {
        "name": os.path.basename(remote_path),
        "path": adb_uri(serial, remote_path),
        "remote_path": remote_path,
        "system": os.path.splitext(os.path.basename(remote_path))[0],
        "db_name": "",
        "item_count": 0,
        "valid": False,
        "error": None,
        "sample_labels": [],
        "modified_at": _adb_stat_mtime(serial, remote_path, adb_runner=adb_runner),
        "transport": "adb",
    }

    try:
        content = _adb_cat(serial, remote_path, adb_runner=adb_runner)
        base["revision"] = hashlib.sha256(content.encode("utf-8")).hexdigest()
        data = json.loads(content)
        items = data.get("items", [])
        if not isinstance(items, list):
            raise ValueError("Playlist items must be a list")

        db_name = ""
        for item in items:
            if isinstance(item, dict) and item.get("db_name") not in (None, "", "DETECT"):
                db_name = item.get("db_name")
                break

        system = _system_from_db_name(db_name) or base['system']
        items = _collapsed_playlist_items([item for item in items if not is_system_resource(item, system)])
        base.update({
            "system": system,
            "db_name": db_name,
            "item_count": len(items),
            "valid": True,
            "sample_labels": [
                item.get("label") or os.path.basename(item.get("path", ""))
                for item in items[:3]
                if isinstance(item, dict)
            ],
        })
    except Exception as exc:
        base["error"] = str(exc)

    return base


def _list_adb_playlists(serial, playlists_dir, adb_runner=None):
    if not playlists_dir:
        return []
    script = f"find {shlex.quote(playlists_dir)} -maxdepth 1 -type f -name '*.lpl' 2>/dev/null | sort"
    output = _adb_shell(serial, script, adb_runner=adb_runner)
    return [
        _read_adb_playlist_summary(serial, line.strip(), adb_runner=adb_runner)
        for line in output.splitlines()
        if line.strip()
    ]


def _scan_adb_target(target_path, candidates, adb_runner=None):
    serial, requested_path = parse_adb_uri(target_path)
    devices = {device["serial"]: device for device in list_adb_devices(adb_runner=adb_runner)}
    device = devices.get(serial, {"serial": serial, "model": "", "device": "", "transport": "adb"})
    if serial not in devices:
        return {
            "connected": False, "transport": "adb", "device": device,
            "target_path": target_path, "root_path": "", "status": "not_found",
            "message": "设备未连接或未授权，请重新连接设备并允许 USB 调试后重试。",
            "directories": {"playlists": None, "thumbnails": None, "thumbnails_exists": False, "config": None},
            "playlists": [], "totals": {"playlists": 0, "items": 0},
            "candidates": candidates,
        }

    root, playlists_dir = _find_adb_root(serial, requested_path, adb_runner=adb_runner)
    thumbnails_dir = _find_adb_thumbnails(serial, root, adb_runner=adb_runner)
    thumbnails_exists = bool(thumbnails_dir)
    if root and not thumbnails_dir:
        thumbnails_dir = root + "/thumbnails"
    config_file = _find_adb_config(serial, root, adb_runner=adb_runner)
    playlists = _list_adb_playlists(serial, playlists_dir, adb_runner=adb_runner)
    total_items = sum(item["item_count"] for item in playlists if item.get("valid"))
    status = "ready" if playlists else "no_playlists"
    label = device.get("model") or serial

    return {
        "connected": True,
        "transport": "adb",
        "device": device,
        "target_path": target_path,
        "root_path": adb_uri(serial, root) if root else adb_uri(serial),
        "status": status,
        "message": f"已通过 ADB 识别 {label} 的 RetroArch 游戏列表。" if playlists else f"已连接 {label}，但未找到 .lpl 游戏列表。",
        "directories": {
            "playlists": adb_uri(serial, playlists_dir) if playlists_dir else None,
            "thumbnails": adb_uri(serial, thumbnails_dir) if thumbnails_dir else None,
            "thumbnails_exists": thumbnails_exists,
            "config": adb_uri(serial, config_file) if config_file else None,
        },
        "playlists": playlists,
        "totals": {
            "playlists": len(playlists),
            "items": total_items,
        },
        "candidates": candidates,
    }


def materialize_adb_file(uri, cache_dir=None, adb_runner=None):
    from app_paths import cache_dir as runtime_cache
    cache_dir = cache_dir or runtime_cache() / "adb"
    serial, remote_path = parse_adb_uri(uri)
    if not remote_path:
        raise ValueError("ADB URI must include a remote file path")

    digest = hashlib.sha1(f"{serial}\n{remote_path}".encode("utf-8")).hexdigest()[:12]
    target_dir = Path(cache_dir) / serial
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / f"{digest}-{os.path.basename(remote_path)}"
    content = _adb_cat(serial, remote_path, adb_runner=adb_runner)
    target_path.write_text(content, encoding="utf-8")
    return str(target_path)


def push_adb_file(local_path, uri, adb_runner=None):
    serial, remote_path = parse_adb_uri(uri)
    if not remote_path:
        raise ValueError("ADB URI must include a remote file path")
    _run_adb(["-s", serial, "push", local_path, remote_path], timeout=30, adb_runner=adb_runner)
    return uri


def verified_push_adb_playlist(local_path, uri, expected, adb_runner=None):
    """Compare remote snapshot, stage/verify, atomically replace, and read back."""
    import uuid
    serial, remote_path = parse_adb_uri(uri)
    desired = json.loads(Path(local_path).read_text(encoding='utf-8-sig'))
    def read(path):
        return json.loads(_adb_cat(serial, path, adb_runner=adb_runner))
    if read(remote_path) != expected:
        raise RuntimeError('设备游戏列表已改变，请重新预览')
    staged = remote_path + '.plcn-' + uuid.uuid4().hex + '.tmp'
    try:
        push_adb_file(local_path, adb_uri(serial, staged), adb_runner=adb_runner)
        if read(staged) != desired:
            raise RuntimeError('ADB 暂存文件验证失败，未替换原列表')
        if read(remote_path) != expected:
            raise RuntimeError('设备游戏列表已改变，请重新预览')
        _adb_shell(serial, f'mv {shlex.quote(staged)} {shlex.quote(remote_path)}', adb_runner=adb_runner)
        try:
            confirmed = read(remote_path) == desired
        except Exception as exc:
            raise RuntimeError('ADB 写回后无法读取验证') from exc
        if not confirmed:
            raise RuntimeError('ADB 写回验证失败')
    finally:
        try:
            _adb_shell(serial, f'rm -f {shlex.quote(staged)}', adb_runner=adb_runner)
        except Exception:
            pass


def push_adb_directory(local_dir, uri, adb_runner=None):
    serial, remote_path = parse_adb_uri(uri)
    if not remote_path:
        raise ValueError("ADB URI must include a remote directory path")
    _adb_shell(serial, f"mkdir -p {shlex.quote(remote_path)}", adb_runner=adb_runner)
    _run_adb(["-s", serial, "push", f"{local_dir}/.", remote_path], timeout=120, adb_runner=adb_runner)
    return uri


def scan_retroarch_target(target_path=None, *, local_candidates=None, adb_runner=None):
    if str(target_path or '').startswith('mtp://'):
        from mtp_runtime import scan
        return scan(target_path)
    local_candidate_list = default_scan_candidates() if local_candidates is None else local_candidates
    adb_candidate_list = adb_scan_candidates(adb_runner=adb_runner)
    candidates = local_candidate_list + adb_candidate_list

    if target_path and is_adb_uri(target_path):
        return _scan_adb_target(target_path, candidates, adb_runner=adb_runner)

    if not target_path:
        for candidate in local_candidate_list:
            if not candidate["exists"]:
                continue
            scan = scan_retroarch_target(candidate["path"], local_candidates=local_candidate_list, adb_runner=adb_runner)
            if scan["connected"] and scan["playlists"]:
                scan["candidates"] = candidates
                return scan
        connected_scan = None
        for candidate in adb_candidate_list:
            scan = _scan_adb_target(candidate["path"], candidates, adb_runner=adb_runner)
            if scan["connected"] and scan["playlists"]:
                return scan
            if scan["connected"]:
                connected_scan = scan
        if connected_scan:
            return connected_scan
        return {
            "connected": False,
            "target_path": "",
            "root_path": "",
            "status": "not_found",
            "message": "未找到默认 RetroArch 目录，请手动选择本地、挂载设备目录，或确认 ADB 设备已授权。",
            "directories": {"playlists": None, "thumbnails": None, "thumbnails_exists": False, "config": None},
            "playlists": [],
            "totals": {"playlists": 0, "items": 0},
            "candidates": candidates,
        }

    target = _safe_resolve(target_path)
    if not target.exists():
        return {
            "connected": False,
            "target_path": str(target),
            "root_path": "",
            "status": "not_found",
            "message": "目标目录不存在。",
            "directories": {"playlists": None, "thumbnails": None, "thumbnails_exists": False, "config": None},
            "playlists": [],
            "totals": {"playlists": 0, "items": 0},
            "candidates": candidates,
        }

    root, playlists_dir = _infer_layout(target, wrapper=True)
    _, thumbnails_dir = local_layout(root)
    thumbnails_exists = thumbnails_dir.is_dir()
    config_file = _find_config(root)
    playlists = _list_playlists(playlists_dir)
    total_items = sum(item["item_count"] for item in playlists if item.get("valid"))
    status = "ready" if playlists else "no_playlists"

    return {
        "connected": True,
        "transport": "local",
        "target_path": str(target),
        "root_path": str(root),
        "status": status,
        "message": "已识别 RetroArch 游戏列表。" if playlists else "已连接目录，但未找到 .lpl 游戏列表。",
        "directories": {
            "playlists": _path_string(playlists_dir),
            "thumbnails": _path_string(thumbnails_dir),
            "thumbnails_exists": thumbnails_exists,
            "config": _path_string(config_file),
        },
        "playlists": playlists,
        "totals": {
            "playlists": len(playlists),
            "items": total_items,
        },
        "candidates": candidates,
    }
