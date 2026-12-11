"""User-confirmed display names, stored locally beside persistent game IDs."""
import json
import uuid

import app_paths
from safe_io import atomic_write_json, file_lock


def confirmed_names():
    path = app_paths.user_data_dir() / 'confirmed-names.json'
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or data.get('version') != 1 or not isinstance(data.get('names'), dict):
        raise ValueError('名称确认记录无效，请保留文件并检查：' + str(path))
    for ident, label in data['names'].items():
        uuid.UUID(ident)
        if not isinstance(label, str) or not label:
            raise ValueError('名称确认记录中的名称无效')
    return data['names']


def set_confirmation(game_id, label, confirmed):
    path = app_paths.user_data_dir() / 'confirmed-names.json'
    with file_lock(path):
        names = confirmed_names()
        if confirmed:
            names[game_id] = label
        else:
            names.pop(game_id, None)
        atomic_write_json(path, {'version': 1, 'names': names})
