"""Read-only whole-library review and application of exactly that reviewed plan."""
import re

import mtp_runtime as mtp
from tempfile import TemporaryDirectory

import playlist_service
from playlist_browser import artwork_statuses, open_artwork_reader
from playlist_transport import apply_playlist
from retroarch_scanner import is_adb_uri, materialize_adb_file, scan_retroarch_target
from safe_io import file_digest
from task_control import TaskCancelled, checkpoint
from thumbnail_downloader import ThumbnailDownloader

HAN = re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U000323af]')


def classify_change(change, options, thumbnails_dir='', system='', readers=None):
    """Decide what auto-completion may do with one analyzed change under
    options: an executable rename, an executable artwork download, and whether
    the game still needs manual work. The single-playlist, selected-games and
    whole-library entries all reuse this verdict.

    Artwork statuses describe the label kept by this run: when names are off,
    the proposal label is reset and images are re-read under the current name
    (readers cache resolvers per system across changes). An artwork source the
    gallery could not verify is stripped so it can never reach apply."""
    current = (change.get('original_item_label') or change.get('original_label') or '').strip()
    if not options['write_names']:
        change['new_label'] = current
        system = change.get('system') or system
        if readers is not None:
            if system not in readers:
                readers[system] = open_artwork_reader(thumbnails_dir, system)
            resolver, lookups, image_error = readers[system]
            if image_error:
                raise RuntimeError(image_error)
            change['artwork'] = artwork_statuses(current, change.get('path'), resolver, lookups, thumbnails_dir, system)
    label = (change.get('new_label') or '').strip()
    artwork = change.get('artwork') or {}
    missing = any(image['status'] != 'exists' for image in artwork.values()) if artwork else not change.get('cover_exists')
    if options.get('cover_only'):
        missing = artwork.get('Named_Boxarts', {}).get('status') != 'exists'
    needs_name = options['write_names'] and not change.get('name_confirmed') and not HAN.search(current)
    needs_artwork = options['download_thumbnails'] and missing
    artwork_reason = 'gallery' if change.get('artwork_gallery_status') == 'unavailable' else 'artwork'
    if change.get('identity', {}).get('requires_review') or not label:
        reasons = ['identity']
        if needs_name:
            reasons.append('name')
        if needs_artwork:
            reasons.append(artwork_reason)
        return {'rename': False, 'artwork': False, 'manual': bool(needs_name or needs_artwork),
                'reasons': reasons if needs_name or needs_artwork else []}
    artwork_missing = options['download_thumbnails'] and (
        change.get('artwork_gallery_status') in {'unavailable', 'not_found'}
        or not change.get('thumbnail_source'))
    if artwork_missing:
        change['thumbnail_source'] = None
    rename = bool(options['write_names'] and not change.get('name_confirmed') and label != current)
    images = bool(needs_artwork and not artwork_missing)
    reasons = []
    if needs_name and not HAN.search(label):
        reasons.append('name')
    if artwork_missing and needs_artwork:
        reasons.append(artwork_reason)
    return {'rename': rename, 'artwork': images, 'manual': bool(reasons), 'reasons': reasons}


def prepare_review(directory, thumbnails, source, overrides, options, progress, cancel_check, selection=None):
    scan = scan_retroarch_target(directory)
    playlists = scan['playlists']
    if selection is not None:
        if (not isinstance(selection, dict) or not selection
                or any(not isinstance(key, str) or not isinstance(value, list) or not value for key, value in selection.items())
                or not set(selection) <= {row['path'] for row in playlists}):
            raise ValueError('待补全范围已变化，请重新读取游戏库')
        playlists = [row for row in playlists if row['path'] in selection]
    if not playlists:
        raise ValueError('没有找到可分析的游戏列表')
    plans, rows = [], []
    for index, entry in enumerate(playlists):
        checkpoint(cancel_check)
        system, path = entry['system'], entry['path']
        progress(index, len(playlists), '正在分析 ' + system)
        row = {'system': system, 'path': path, 'names': 0, 'artwork': 0, 'review': 0,
               'analyzed': 0, 'review_reasons': {'identity': 0, 'name': 0, 'artwork': 0, 'gallery': 0}, 'error': None}
        try:
            with TemporaryDirectory(prefix='plcn-batch-review-') as staging:
                local = mtp.materialize(path, staging) if mtp.is_mtp(path) else materialize_adb_file(path, cache_dir=staging) if is_adb_uri(path) else path
                digest = file_digest(local)
                arguments = {'manual_overrides_path':overrides, 'verify_artwork':options['download_thumbnails'], 'source_playlist_path':path}
                if selection is not None: arguments['selected_entries'] = selection[path]
                changes = playlist_service.analyze_playlist(local, system, source, thumbnails, **arguments)
                row['analyzed'] = len(changes)
                readers, selected = {}, []
                for change in changes:
                    verdict = classify_change(change, options, thumbnails, system, readers)
                    row['review'] += int(verdict['manual'])
                    for reason in verdict.get('reasons', []):
                        row['review_reasons'][reason] = row['review_reasons'].get(reason, 0) + 1
                    if verdict['rename'] or verdict['artwork']:
                        selected.append(change)
                        row['names'] += int(verdict['rename'])
                        row['artwork'] += int(verdict['artwork'])
                plans.append({'path': path, 'digest': digest, 'changes': selected, 'system': system})
        except (OSError, ValueError, RuntimeError) as error:
            row['error'] = str(error)
        rows.append(row)
    checkpoint(cancel_check)
    return {'plans': plans, 'rows': rows, 'thumbnails_dir': thumbnails, 'options': options}


def apply_review(review, progress, cancel_check, continue_on_error=True):
    summaries, errors, results = [], [], []
    for row in review['rows']:
        if row['error']:
            errors.append(row['system'] + ': ' + row['error'])
    if errors and not continue_on_error:
        raise ValueError('汇总包含读取失败的主机，请修正后重新分析')
    plans = [plan for plan in review['plans'] if plan['changes']]
    report = {row['path']: dict(row) for row in review['rows']}
    stopped_early = False
    for index, plan in enumerate(plans):
        if cancel_check():
            stopped_early = True
            break
        progress(index, len(plans), '正在应用 ' + plan['system'])
        try:
            result = apply_playlist(plan['path'], plan['changes'], review['thumbnails_dir'], options=review['options'],
                                    progress=lambda _a, _b, text: progress(index, len(plans), text),
                                    cancel_check=cancel_check, expected_digest=plan['digest'])
            results.append({'system': plan['system'], **result})
            summaries.append(result['download_summary'])
            report[plan['path']]['covers'] = result['download_summary'].get('types', {}).get('Named_Boxarts', {})
        except TaskCancelled:
            stopped_early = True
            break
        except (OSError, ValueError, RuntimeError) as error:
            report[plan['path']]['error'] = str(error)
            errors.append(plan['system'] + ': ' + str(error))
            if not continue_on_error:
                raise
    return {'rows': list(report.values()), 'destination': review['thumbnails_dir'],
            'cover_only': review['options'].get('cover_only', False), 'processed_count': len(results), 'applied_count': sum(r['applied_count'] for r in results),
            'cancelled': stopped_early, 'total_count': len(plans),
            'cleanup_warnings': [warning for result in results for warning in result.get('cleanup_warnings', [])],
            'errors': errors, 'playlists': results, 'download_summary': ThumbnailDownloader.merge_summaries(summaries)}
