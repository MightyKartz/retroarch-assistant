"""Content scan plans remain on the server until explicitly confirmed."""
import content_scan as scan
import core_catalog
import automatic_scan
import scan_backups
import requests
from api_common import reply, background


def auto_preview(handler, context, payload):
    root, sources = automatic_scan.validate(payload)
    def work(jid):
        result = automatic_scan.preview(root, sources, lambda a, b, text: context.job_manager.update_job(jid, a, b, text), lambda: context.job_manager.cancelled(jid))
        context.job_manager.contexts[jid] = {'automatic_plan': result}
        return automatic_scan.public_result(result)
    reply(handler, {'job_id': background(context.job_manager, '扫描新增游戏', work)})


def auto_apply(handler, context, payload):
    ident, targets = payload.get('preview_job_id'), payload.get('targets')
    replace_duplicates = payload.get('replace_duplicates') or {}
    valid_replacements = isinstance(replace_duplicates, dict) and all(
        isinstance(target, str) and isinstance(paths, list) and all(isinstance(path, str) for path in paths)
        for target, paths in replace_duplicates.items())
    job = context.job_manager.get_job(ident)
    if not valid_replacements or not job or job['status'] != 'completed' or not isinstance(targets, list) or any(not isinstance(target, str) for target in targets) or (not targets and not any(replace_duplicates.values())):
        raise ValueError('请先完成扫描并选择要更新的列表')
    with context.job_manager.lock:
        result = context.job_manager.contexts.get(ident, {}).get('automatic_plan')
        if not result or any(target not in result['plans'] for target in targets) or any(target not in result['plans'] for target in replace_duplicates) or len(set(targets)) != len(targets):
            raise ValueError('扫描结果无效，请重新分析')
        context.job_manager.contexts[ident].pop('automatic_plan')
    reply(handler, {'job_id': background(context.job_manager, '导入新增游戏', lambda jid: automatic_scan.apply(result, targets,
        lambda a, b, text: context.job_manager.update_job(jid, a, b, text), lambda: context.job_manager.cancelled(jid),
        replace_duplicates=replace_duplicates))})


def auto_restore(handler, context, payload):
    ident, name = payload.get('preview_job_id'), payload.get('name')
    job = context.job_manager.get_job(ident)
    with context.job_manager.lock:
        result = context.job_manager.contexts.get(ident, {}).get('automatic_plan')
        if (not job or job['status'] != 'completed' or not result or
                not isinstance(name, str) or name not in result['backups']):
            raise ValueError('请选择本次扫描列出的备份')
        context.job_manager.contexts[ident].pop('automatic_plan')
    reply(handler, {'job_id': background(context.job_manager, '恢复游戏列表',
                                        lambda jid: scan_backups.restore(result, name))})


def setup(handler, context, query):
    reply(handler, scan.setup(query.get('root', [''])[0]))


def directories(handler, context, query):
    reply(handler, scan.browse(query.get('path', [''])[0]))


def preview(handler, context, payload):
    config = scan.validate(payload)
    def work(jid):
        plan = scan.preview(config, lambda a, b, text: context.job_manager.update_job(jid, a, b, text),
                            lambda: context.job_manager.cancelled(jid))
        context.job_manager.contexts[jid] = {'content_plan': plan}
        return {key: plan[key] for key in ('target', 'added', 'retained', 'skipped', 'format_duplicates', 'can_apply', 'core_status', 'note')}
    reply(handler, {'job_id': background(context.job_manager, '扫描游戏目录（不会写入列表）', work)})


def apply(handler, context, payload):
    ident = payload.get('preview_job_id')
    replace_paths = payload.get('replace_paths') or []
    if not isinstance(replace_paths, list) or any(not isinstance(path, str) for path in replace_paths):
        raise ValueError('替换条目无效，请重新扫描')
    job = context.job_manager.get_job(ident)
    if not job or job['status'] != 'completed':
        raise ValueError('请先完成扫描预览')
    with context.job_manager.lock:
        plan = context.job_manager.contexts.get(ident, {}).pop('content_plan', None)
    if not plan or (not plan['can_apply'] and not replace_paths):
        raise ValueError('预览无效或已经应用，请重新扫描')
    reply(handler, {'job_id': background(context.job_manager, '更新游戏列表', lambda jid: scan.apply(plan, replace_paths=replace_paths))})


def core_download(handler, context, payload):
    core, abi = payload.get('core_id'), payload.get('abi')
    core_catalog.validate(core, abi)
    reply(handler, {'job_id': background(context.job_manager, '从 Libretro 官方下载核心和信息文件',
                                       lambda jid: core_catalog.download(core, abi))})


def core_transfer(handler, context, payload):
    core, abi, root = payload.get('core_id'), payload.get('abi'), payload.get('root')
    core_catalog.validate(core, abi)
    reply(handler, {'job_id': background(context.job_manager, '传输核心（不会安装）',
                                       lambda jid: core_catalog.transfer(core, abi, root))})


def hints(handler, context, payload):
    reply(handler, scan.hints(payload.get('root'), payload.get('system'), payload.get('directory'), payload.get('playlist_name')))


def infer(handler, context, payload):
    reply(handler, automatic_scan.infer(payload.get('root'), payload.get('directory')))


def core_info(handler, context, query):
    try:
        result = core_catalog.info(query.get('core_id', [''])[0])
    except requests.Timeout:
        reply(handler, {'error': '官方核心格式资料请求超时，请稍后重试；当前可继续使用主机预设格式。'}, 504)
        return
    except requests.RequestException:
        reply(handler, {'error': '暂时无法读取官方核心格式资料，请检查网络后重试；当前可继续使用主机预设格式。'}, 502)
        return
    reply(handler, result)


def core_status(handler, context, payload):
    reply(handler, scan.core_status(payload.get('root'), payload.get('core_path')))
