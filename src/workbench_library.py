"""Read-only overview built from the same game rows as the library browser."""
import re

import mtp_runtime as mtp
from playlist_browser import read_playlist
from retroarch_scanner import scan_retroarch_target


def storage_kind(path):
    if path.startswith(('/storage/emulated/', '/sdcard/', '/storage/self/')):
        return 'internal'
    return 'card' if path.startswith('/storage/') else 'local'


def overview(root, thumbnails=""):
    scan = mtp.scan(root) if mtp.is_mtp(root) else scan_retroarch_target(root)
    thumb_root = thumbnails or scan.get('directories', {}).get('thumbnails', '')
    existing_thumb_systems = None
    if thumb_root and mtp.is_mtp(thumb_root):
        try:
            existing_thumb_systems = {entry['name'] for entry in mtp.listing(thumb_root) if entry['folder']}
        except Exception:
            existing_thumb_systems = None
    return {'playlists': [playlist_overview(playlist, thumb_root, existing_thumb_systems=existing_thumb_systems)
                          for playlist in scan['playlists'] if playlist.get('valid')]}


def playlist_overview(playlist, thumbnails, *, existing_thumb_systems=None):
    library = (read_playlist(playlist['path'], playlist['system'], thumbnails,
                             existing_thumb_systems=existing_thumb_systems,
                             artwork_kinds=('Named_Boxarts',))
               if existing_thumb_systems is not None
               else read_playlist(playlist['path'], playlist['system'], thumbnails))
    locations = {}
    pending = []
    for item in library['items']:
        kind = storage_kind(item['rom_path'])
        location = locations.setdefault(kind, {'count': 0, 'covers': [], 'missing': 0, 'non_chinese_names': 0})
        location['count'] += 1
        needs_name = not item.get('name_confirmed') and not re.search(r'[\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U000323af]', item['label'])
        needs_cover = item['artwork_status'].get('Named_Boxarts') != 'exists'
        if needs_name:
            location['non_chinese_names'] += 1
        if item['image_url'] and item['artwork_status'].get('Named_Boxarts') == 'exists':
            covers = location['covers']
            if len(covers) < 5 and not any(cover['url'] == item['image_url'] for cover in covers):
                covers.append({'url': item['image_url'], 'label': item['label']})
        if needs_cover:
            location['missing'] += 1
        if item.get('index') is not None and (needs_cover or needs_name):
            pending.append({'index': item['index'], 'path': item['rom_path'], 'kind': kind, 'label': item['label'],
                            'needs_cover': needs_cover, 'needs_name': needs_name})
    return {'system': playlist['system'], 'category': (playlist.get('name') or '').removesuffix('.lpl'),
            'path': playlist['path'], 'locations': locations, 'pending_entries': pending,
            'search_entries': [{'index': item['index'], 'label': item['label'], 'rom': item.get('rom_name', '')}
                               for item in library['items'] if item.get('index') is not None]}
