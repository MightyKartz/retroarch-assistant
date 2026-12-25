"""Config HTTP handlers; request transport is owned by server.py."""
from api_common import reply
from safe_io import atomic_write_json, file_lock
from manual_overrides import build_override_entry, load_overrides, save_overrides, upsert_override
import app_paths


def list_overrides(handler, context, payload):
    try:
        config = context.load_server_config()
        path = context.configured_overrides_path(config)
        entries = load_overrides(path)
        reply(handler, {"entries": entries, "path": path})
    except Exception as e:
        reply(handler, {"error": str(e)}, 500)


def get_config(handler, context, payload):
    config = context.load_server_config()
    config.setdefault('rom_name_cn_path', str(app_paths.default_source()))
    reply(handler, config)


def save_overrides_handler(handler, context, payload):
    try:
        config = context.load_server_config()
        path = context.configured_overrides_path(config)
        entry = build_override_entry(payload)
        with file_lock(path):
            entries = upsert_override(load_overrides(path), entry, now=entry.get("updated_at"))
            save_overrides(path, entries)
        reply(handler, {"status": "success", "entry": entry, "entries": entries, "path": path})
    except Exception as e:
        reply(handler, {"error": str(e)}, 500)


def save_config(handler, context, payload):
    try:
        with file_lock(context.CONFIG_FILE):
            merged_config = context.merge_server_config(payload)
            atomic_write_json(context.CONFIG_FILE, merged_config)
        reply(handler, {"status": "success"})
    except Exception as e:
        reply(handler, {"status": "error", "message": str(e)}, 500)
