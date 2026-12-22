/* Game library and independent detail view. */
const gameInspector = {key:'', details:null, error:'', editing:false, draft:'', preview:null, romPlan:null, saving:false, status:''};
const gameInspectorDetailsCache = new Map();
let visibleGameItems = [];
let gameDetailsReturnTop = 0;
const compactGameDetails = () => true;

const gameSize = value => value == null ? workbenchText('未知', 'Unknown') : value < 1024 ? value + ' B'
    : new Intl.NumberFormat(currentUILanguage === 'en' ? 'en' : 'zh', {maximumFractionDigits:1}).format(value / (value >= 1024 ** 3 ? 1024 ** 3 : value >= 1024 ** 2 ? 1024 ** 2 : 1024)) + (value >= 1024 ** 3 ? ' GB' : value >= 1024 ** 2 ? ' MB' : ' KB');
function setGameView(view) {
    gameLibrary.view = view; renderGameLibrary();
}
function inspectGame(index) {
    if (gameInspector.saving || artworkDialogState?.applying || artworkDialogState?.jobId) return;
    if (artworkDialogState?.docked) closeArtworkDialog();
    gameLibrary.activeIndex = index;
    renderGameLibrary();
    document.getElementById('inspector-close')?.focus({preventScroll:true});
}
function closeGameDetails() {
    if (gameInspector.saving || artworkDialogState?.applying || artworkDialogState?.jobId) return;
    const index = gameLibrary.activeIndex;
    const panel = document.querySelector('.main-panel');
    const wasDetailPage = panel.classList.contains('game-details-page');
    gameLibrary.activeIndex = null;
    renderGameLibrary();
    if (wasDetailPage && compactGameDetails()) panel.scrollTop = gameDetailsReturnTop;
    const list = document.getElementById(gameLibrary.view === 'grid' ? 'game-library-grid' : 'game-library-table');
    const opener = list.querySelector(`[data-game-details="${index}"]`) || document.getElementById('back-to-systems') || document.getElementById('topbar-search');
    opener?.focus({preventScroll: true});
}

function toggleGameSelection(index, checked) {
    if (checked) gameLibrary.selection.add(index); else gameLibrary.selection.delete(index);
    document.querySelectorAll('[data-game-select="' + index + '"]').forEach(input => {input.checked = checked;});
    document.querySelector('[data-game-card="' + index + '"]')?.classList.toggle('selected', checked);
    document.querySelector('[data-game-row="' + index + '"]')?.classList.toggle('selected', checked);
    renderGameSelection(visibleGameItems);
}
let gameCoverObserver = null;
function renderGameBrowser(items) {
    visibleGameItems = items;
    if (gameCoverObserver) { gameCoverObserver.disconnect(); gameCoverObserver = null; }
    const switcher = document.getElementById('game-view-switch'); switcher.replaceChildren();
    for (const [view, zh, en, icon] of [['grid','封面视图','Cover view','layout-grid'], ['list','列表视图','List view','list']]) {
        const button = gmButton(zh, en, () => setGameView(view)); button.id = 'game-view-' + view;
        button.className = 'view-switch'; button.replaceChildren(wbIcon(icon)); button.title = workbenchText(zh, en);
        button.setAttribute('aria-label', button.title); button.setAttribute('aria-pressed', String(gameLibrary.view === view)); switcher.append(button);
    }
    const grid = document.getElementById('game-library-grid'); grid.replaceChildren(); grid.hidden = gameLibrary.view !== 'grid';
    grid.style.setProperty('--game-cover-ratio', wbCoverFrameRatio(gameLibraryInput()[1]));
    grid.classList.toggle('has-selection', Boolean(gameLibrary.selection.size));
    if (gameLibrary.loading && !items.length && gameLibrary.view === 'grid') {
        for (let i = 0; i < 5; i++) grid.append(wbElement('div', 'game-card-skeleton'));
        return;
    }
    if (gameLibrary.view === 'grid' && typeof IntersectionObserver === 'function') {
        gameCoverObserver = new IntersectionObserver(entries => {
            for (const entry of entries) {
                if (!entry.isIntersecting) continue;
                const image = entry.target;
                gameCoverObserver?.unobserve(image);
                if (image.dataset.src && !image.getAttribute('src')) {
                    image.src = image.dataset.src;
                    delete image.dataset.src;
                }
            }
        }, {rootMargin: '600px 0px'});
    }
    const systemAbbr = typeof getSystemAbbreviation === 'function' ? getSystemAbbreviation(gameLibraryInput()[1]).toLowerCase() : '';
    for (const [position, item] of (gameLibrary.view === 'grid' ? items : []).entries()) {
        const card = wbElement('article', 'game-cover-card'); card.dataset.gameCard = item.index;
        card.classList.toggle('selected', gameLibrary.selection.has(item.index)); card.classList.toggle('inspected', gameLibrary.activeIndex === item.index);
        const open = wbElement('button', 'game-card-open'); open.type = 'button'; open.onclick = () => inspectGame(item.index);
        open.dataset.gameDetails = item.index;
        open.setAttribute('aria-label', workbenchText('查看详情：', 'View details: ') + (item.label || item.rom_name));
        const art = wbElement('div', 'game-card-art');
        if (item.image_url) {
            const image = document.createElement('img');
            image.onload = () => art.classList.add('is-loaded');
            image.alt = ''; image.loading = position < 15 ? 'eager' : 'lazy'; image.decoding = 'async';
            if (position < 15 || !gameCoverObserver) {
                image.src = item.image_url;
            } else {
                image.dataset.src = item.image_url;
                gameCoverObserver.observe(image);
            }
            if (image.complete && image.naturalWidth) art.classList.add('is-loaded');
            image.onerror = () => {image.remove(); art.classList.remove('is-loaded'); art.append(wbIcon('photo'), wbElement('span', '', workbenchText('图片读取失败', 'Image unavailable')));}; art.append(image);
        } else {
            art.append(wbIcon('photo'), wbElement('span', '', workbenchText('缺封面', 'No artwork')));
        }
        const ext = gameFileBadge(item);
        if (ext && ext.toLowerCase() !== systemAbbr) {
            const tag = wbElement('span', 'game-card-ext', ext);
            tag.setAttribute('aria-hidden', 'true');
            art.append(tag);
        }
        open.append(art, wbElement('span', 'game-card-name', item.label || item.rom_name)); card.append(open);
        const checkbox = document.createElement('input'); checkbox.type = 'checkbox'; checkbox.className = 'game-card-select';
        checkbox.dataset.gameSelect = item.index; checkbox.checked = gameLibrary.selection.has(item.index); checkbox.disabled = Boolean(workbench.operation);
        checkbox.setAttribute('aria-label', workbenchText('选择 ', 'Select ') + (item.label || item.rom_name));
        checkbox.onchange = () => toggleGameSelection(item.index, checkbox.checked); card.append(checkbox);
        grid.append(card);
    }
    renderGameInspector();
}
const GAME_FILE_BADGES = new Set('CHD M3U ZIP 7Z SFC SMC NES GB GBC GBA N64 Z64 V64 NDS MD GEN SMD 32X GG SMS PCE PBP CSO ISO BIN CUE GDI CDI WS WSC NGP A26 A52 A78 LNX J64 COL INT VEC D64 T64 CRT ADF DSK SNA TAP TZX ROM RVZ WAD GCZ MDF NRG IMG SCM EXE DOS'.split(' '));
function gameFileBadge(item) {
    const name = (item.rom_path || item.path || item.rom_name || '').split('/').pop() || '';
    const match = /\.([A-Za-z0-9]{1,5})$/.exec(name);
    return match && GAME_FILE_BADGES.has(match[1].toUpperCase()) ? match[1].toUpperCase() : '';
}
function inspectorPair(parent, zh, en, value) {
    const row = wbElement('div', 'inspector-pair'); row.append(wbElement('dt', '', workbenchText(zh, en)), wbElement('dd', '', value)); parent.append(row);
}
function wbCoreMatches(current, recommended) {
    const norm = value => String(value || '').toLowerCase().replace(/[^a-z0-9]+/g, '');
    const rec = norm(recommended);
    if (!rec) return false;
    const cur = norm(current);
    if (cur === rec) return true;
    const paren = /\(([^()]+)\)\s*$/.exec(String(current || ''));
    return Boolean(paren && (norm(paren[1]) === rec || norm(paren[1]).startsWith(rec)));
}
function inspectorItem() {
    return gameLibrary.data?.items.find(item => item.index === gameLibrary.activeIndex);
}
function renderGameInspector() {
    const pane = document.getElementById('game-inspector');
    const item = inspectorItem();
    const loadingItem = gameLibrary.loading && gameLibrary.activeIndex !== null;
    pane.hidden = !item && !loadingItem;
    const library = document.getElementById('game-library');
    const panel = library.closest('.main-panel');
    const page = !pane.hidden;
    const entering = page && !panel.classList.contains('game-details-page');
    if (entering) gameDetailsReturnTop = panel.scrollTop;
    panel.classList.toggle('game-details-page', page);
    if (entering && compactGameDetails()) panel.scrollTop = 0;
    if (pane.hidden) {
        // A pending response can still populate the cache after this view closes.
        // Reopening must read that cache or start a new request for the same key.
        if (!gameInspector.details) gameInspector.key = '';
        return;
    }

    const backFocused = document.activeElement?.id === 'inspector-close';
    const header = wbElement('header', 'inspector-header');
    const sysAbbr = gameLibraryInput()[1] ? getSystemAbbreviation(gameLibraryInput()[1]) : '';
    const closeLabel = sysAbbr ? workbenchText(`返回 ${sysAbbr} 游戏列表`, `Back to ${sysAbbr} games`) : workbenchText('返回游戏列表', 'Back to games');
    const close = gmButton(closeLabel, closeLabel, closeGameDetails);
    close.id = 'inspector-close';
    close.className = 'btn btn-icon-back inspector-close';
    close.replaceChildren(wbIcon('arrow-left'));
    close.title = closeLabel;
    close.setAttribute('aria-label', closeLabel);
    close.disabled = gameInspector.saving;
    header.append(close);
    if (!item) {
        const status = wbElement('p', 'inspector-status', workbenchText('正在读取游戏详情…', 'Loading game details…'));
        status.setAttribute('role', 'status');
        pane.replaceChildren(header, status);
        if (backFocused) close.focus({preventScroll:true});
        return;
    }
    const key = JSON.stringify([gameLibraryInput()[0], gameLibrary.data.expected, item.index]);
    if (gameInspector.key !== key) {
        const cached = gameInspectorDetailsCache.get(key) || null;
        Object.assign(gameInspector, {key, details:cached, error:'', editing:false, draft:item.label, preview:null, romPlan:null, status:''});
        desktopRequest('/api/games/details', {playlist:gameLibraryInput()[0], expected:gameLibrary.data.expected, index:item.index, system:gameLibraryInput()[1]})
            .then(details => {
                const unchanged = cached && JSON.stringify(cached) === JSON.stringify(details);
                gameInspectorDetailsCache.set(key, details);
                if (gameInspectorDetailsCache.size > 100) gameInspectorDetailsCache.delete(gameInspectorDetailsCache.keys().next().value);
                if (gameInspector.key !== key || !inspectorItem() || unchanged) return;
                gameInspector.details = details; renderGameInspector();
            })
            .catch(error => {if (gameInspector.key !== key || !inspectorItem() || cached) return; gameInspector.error = gmError(error); renderGameInspector();});
    }
    const editingFocus = document.activeElement?.id === 'inspector-name' ? [document.activeElement.selectionStart, document.activeElement.selectionEnd] : null;
    const artworkEditor = artworkDialogState?.docked ? document.getElementById('artwork-dialog') : null;
    if (artworkEditor) artworkEditor.remove();
    pane.replaceChildren(); pane.setAttribute('aria-label', workbenchText('游戏详情', 'Game details'));
    const layout = wbElement('div', 'inspector-layout');
    const info = wbElement('section', 'inspector-info');
    const busy = Boolean(workbench.operation);
    const endNameEdit = () => {gameInspector.editing = false; renderGameInspector(); document.getElementById('inspector-edit-name')?.focus({preventScroll: true});};
    const titleRow = wbElement('div', 'inspector-title-row');
    titleRow.append(wbElement('h2', 'inspector-title', item.label || item.rom_name));
    if (!gameInspector.editing) {
        const edit = wbElement('button', 'btn btn-muted'); edit.id = 'inspector-edit-name'; edit.type = 'button'; edit.disabled = busy;
        wbIconButton(edit, 'pencil', workbenchText('编辑名称', 'Edit name'));
        edit.onclick = () => {gameInspector.editing = true; gameInspector.draft = item.label; renderGameInspector(); document.getElementById('inspector-name').focus();};
        titleRow.append(edit);
    }
    const menu = wbElement('details', 'action-menu inspector-menu'); menu.id = 'inspector-actions-menu';
    const menuSummary = wbElement('summary', 'btn btn-muted dialog-icon-button action-menu-trigger');
    const moreLabel = workbenchText('更多操作', 'More actions');
    menuSummary.title = moreLabel; menuSummary.setAttribute('aria-label', moreLabel);
    menuSummary.append(wbIcon('dots'));
    const menuList = wbElement('div', 'action-menu-list');
    if (!gameInspector.editing && !gameInspector.romPlan) {
        const update = wbElement('button', 'action-menu-item', workbenchText('更新 ROM…', 'Update ROM…'));
        update.type = 'button'; update.id = 'inspector-update-rom';
        update.disabled = busy || !gameInspector.details?.rom_update_supported;
        update.title = gameInspector.details?.rom_update_supported ? workbenchText('替换当前 ROM', 'Replace this ROM') : workbenchText('需要可读取的单文件卡带 ROM（不超过 64 MiB）', 'Requires a readable single-file cartridge ROM (up to 64 MiB)');
        update.onclick = () => {menu.open = false; pickRomUpdate();};
        menuList.append(update);
    }
    const remove = wbElement('button', 'action-menu-item', workbenchText('移出列表…', 'Remove from playlist…'));
    remove.type = 'button'; remove.id = 'inspector-remove-game'; remove.disabled = busy;
    remove.onclick = () => {menu.open = false; openGameRemoval([item.index]);};
    menuList.append(remove);
    menu.append(menuSummary, menuList);
    const hasChineseLabel = /[\u3400-\u4dbf\u4e00-\u9fff\u{20000}-\u{323af}]/u.test(item.label || '');
    const confirmation = gmButton(item.name_confirmed ? '取消名称确认' : '保留当前名称',
        item.name_confirmed ? 'Allow automatic renaming' : 'Keep current name', () => {menu.open = false; toggleNameConfirmation();});
    confirmation.id = 'inspector-confirm-name'; confirmation.disabled = busy;
    confirmation.setAttribute('aria-pressed', String(Boolean(item.name_confirmed)));
    confirmation.title = workbenchText('确认后不再提示缺少中文名，自动补全保留此名称；仍可手动编辑。',
        'Confirmed names are kept by auto-completion and excluded from missing-name counts. Manual editing remains available.');
    if (hasChineseLabel && !item.name_confirmed) {
        confirmation.className = 'action-menu-item';
        menuList.append(confirmation);
        titleRow.append(menu);
    } else {
        wbIconButton(confirmation, 'circle-check', confirmation.textContent);
        titleRow.append(confirmation, menu);
    }
    info.append(titleRow);
    pane.append(header, layout);
    if (gameInspector.editing) {
        const label = wbElement('label', 'inspector-edit-label', workbenchText('显示名称', 'Display name'));
        const input = document.createElement('input'); input.id = 'inspector-name'; input.value = gameInspector.draft; input.maxLength = 300; input.disabled = gameInspector.saving;
        input.oninput = () => {gameInspector.draft = input.value;};
        input.onkeydown = event => {
            if (event.key === 'Enter' && !gameInspector.saving) saveGameName();
            if (event.key === 'Escape' && !gameInspector.saving) endNameEdit();
        };
        label.append(input); info.append(label);
        const controls = wbElement('div', 'inspector-edit-actions');
        const save = gmButton('保存', 'Save', saveGameName, false); save.id = 'inspector-save'; save.disabled = busy; wbIconButton(save, 'check', save.textContent);
        const cancel = gmButton('取消', 'Cancel', endNameEdit); cancel.disabled = busy; wbIconButton(cancel, 'x', cancel.textContent); controls.append(save, cancel); info.append(controls);
    }
    const art = wbElement('div', 'inspector-art');
    const artAction = () => {
        if (!gameLibraryInput()[2]) {
            const folder = gmButton('指定图片目录', 'Choose artwork folder', () => openPathSettings('thumbnails_override'));
            folder.id = 'inspector-artwork-folder'; folder.disabled = busy; wbIconButton(folder, 'folder', folder.textContent); return folder;
        }
        if (item.image_url) {
            const change = wbElement('button', 'btn btn-muted inspector-art-action'); change.id = 'inspector-artwork'; change.type = 'button'; change.disabled = busy;
            wbIconButton(change, 'photo', workbenchText('更换封面', 'Change artwork'));
            change.onclick = () => openArtworkDialog(item);
            return change;
        }
        const add = gmButton('添加封面', 'Add artwork', () => openArtworkDialog(item));
        add.id = 'inspector-artwork'; add.disabled = busy; wbIconButton(add, 'plus', add.textContent); return add;
    };
    const emptyArt = () => art.replaceChildren(wbIcon('photo'), wbElement('span', '', workbenchText('缺封面', 'No artwork')), artAction());
    if (item.image_url) {
        const image = document.createElement('img');
        image.alt = '';
        image.onload = () => art.classList.add('is-loaded');
        image.onerror = emptyArt;
        image.src = item.image_url;
        if (image.complete && image.naturalWidth) art.classList.add('is-loaded');
        art.style.aspectRatio = wbCoverFrameRatio(gameInspector.details?.system || gameLibraryInput()[1]);
        art.append(image, artAction());
    } else emptyArt();
    layout.append(art, info);
    const details = gameInspector.details;
    const meta = wbElement('dl', 'inspector-metadata');
    const storage = {local:workbenchText('本地', 'Local'), internal:workbenchText('内部存储', 'Internal storage'), card:workbenchText('存储卡', 'Storage card')}[wbStorageKind(item.rom_path)];
    const core = details?.core_name && details.core_name !== 'DETECT' ? details.core_name : details?.core_path && details.core_path !== 'DETECT' ? details.core_path.replaceAll('\\', '/').split('/').pop() : details ? workbenchText('由 RetroArch 选择', 'Choose in RetroArch') : '…';
    const unknown = details || gameInspector.error ? workbenchText('未识别', 'Unknown') : '…';
    const candidates = details?.english_candidates || [];
    const english = details?.english_title || (candidates.length ? workbenchText('待确认', 'Unconfirmed') : unknown);
    const platform = details?.system || gameLibraryInput()[1];
    inspectorPair(meta, '文件名称', 'Filename', details?.filename || item.rom_name || '—');
    inspectorPair(meta, '英文名称', 'English title', english);
    const catalogVersion = details?.english_name && details.english_name !== english ? details.english_name : '';
    if (candidates.length || catalogVersion) {
        inspectorPair(meta, 'ROM 版本', 'ROM version', '');
        const disclosure = wbElement('details', 'inspector-versions');
        disclosure.open = pane.dataset.versionsOpen === key;
        disclosure.ontoggle = () => {
            pane.dataset.versionsOpen = disclosure.open ? key : '';
        };
        const label = candidates.length
            ? workbenchText(`待确认 · 查看 ${candidates.length} 个候选`, `Unconfirmed · View ${candidates.length} ${candidates.length === 1 ? 'candidate' : 'candidates'}`)
            : workbenchText('查看目录记录', 'View catalog record');
        const versions = wbElement('ul', '');
        versions.append(...(candidates.length ? candidates : [catalogVersion]).map(name => wbElement('li', '', name)));
        disclosure.append(wbElement('summary', '', label), versions);
        meta.lastElementChild.lastElementChild.append(disclosure);
    }
    inspectorPair(meta, '中文名称', 'Chinese title', details?.chinese_name || unknown);
    inspectorPair(meta, '主机平台', 'Platform', wbSystemName(platform));
    const recommended = details?.recommended_core || '';
    const coreBase = core;
    const isPlaylistDefault = details?.core_source === 'playlist_default' && coreBase !== '…';
    if (recommended && wbCoreMatches(coreBase, recommended)) {
        inspectorPair(meta, '运行核心', 'Core', coreBase + (isPlaylistDefault ? workbenchText('（列表默认 · 推荐）', ' (playlist default · recommended)') : workbenchText('（推荐）', ' (recommended)')));
    } else {
        inspectorPair(meta, '当前核心', 'Current core', isPlaylistDefault ? coreBase + workbenchText('（列表默认）', ' (playlist default)') : coreBase);
        inspectorPair(meta, '建议核心', 'Suggested core', recommended || (details ? workbenchText('暂无建议', 'No recommendation') : '…'));
    }
    inspectorPair(meta, '格式', 'Format', details?.format?.toUpperCase() || '—');
    inspectorPair(meta, '游戏占用', 'Storage used', !details ? '…' : details.compound
        ? (details.total_size == null ? workbenchText('未能完整核对', 'Incomplete') : gameSize(details.total_size))
        : gameSize(details.size));
    if (details?.compound) {
        const filesBox = wbElement('details', 'inspector-files');
        filesBox.append(wbElement('summary', '', workbenchText('文件明细', 'File breakdown')));
        const list = wbElement('ul', 'inspector-linked-files');
        const launchSize = details.size == null ? workbenchText('未确认', 'Unverified') : gameSize(details.size);
        list.append(wbElement('li', '', (details.filename || item.rom_name || '—') + ' · ' + launchSize));
        for (const file of details.files || []) {
            const name = file.path.replaceAll('\\', '/').split('/').pop();
            const label = file.path.startsWith('mtp://') ? decodeURIComponent(name) : name;
            const size = file.status === 'present' ? gameSize(file.size) : workbenchText('未确认', 'Unverified');
            const row = wbElement('li', '', label + ' · ' + size);
            if (!/^(mtp|adb):\/\//.test(file.path)) row.title = file.path;
            list.append(row);
        }
        filesBox.append(list);
        meta.lastElementChild.lastElementChild.append(filesBox);
    }
    inspectorPair(meta, '位置', 'Storage', storage);
    inspectorPair(meta, '启动路径', 'Launch path', '');
    meta.lastElementChild.classList.add('inspector-pair-path');
    const pathBox = wbElement('div', 'inspector-launch-path');
    const pathRow = wbElement('div', 'inspector-path-row');
    pathRow.append(wbElement('span', 'inspector-path-text', item.rom_path || '—'));
    const pathActions = wbElement('div', 'inspector-path-actions');
    if (item.rom_path) {
        const copyPath = wbElement('button', 'btn btn-muted inspector-copy-path'); copyPath.id = 'inspector-copy-path'; copyPath.type = 'button';
        wbIconButton(copyPath, 'copy', workbenchText('复制路径', 'Copy path'));
        copyPath.onclick = async () => {
            try {
                await navigator.clipboard.writeText(item.rom_path);
                wbIconButton(copyPath, 'check', copyPath.title);
                setTimeout(() => {if (copyPath.isConnected) wbIconButton(copyPath, 'copy', copyPath.title);}, 1500);
                gameInspector.status = workbenchText('已复制启动路径。', 'Launch path copied.');
            } catch (error) {
                gameInspector.status = workbenchText('无法访问剪贴板，可选中文本复制。', 'Clipboard unavailable. Select the path to copy it.');
            }
            const status = document.getElementById('inspector-status');
            if (status && gameInspector.key === key) status.textContent = gameInspector.status;
        };
        pathActions.append(copyPath);
    }
    const locate = gmButton('在游戏文件中查看', 'Show in game files', () =>
        openGameFiles(locate, {directory:details.file_directory, path:details.file_path}));
    locate.id = 'inspector-locate-file';
    wbIconButton(locate, 'folder', locate.textContent);
    locate.disabled = busy || details?.file_status !== 'present' || !details.file_directory;
    if (locate.disabled && !busy) locate.title = workbenchText('需要可读取的文件和有效的存储映射。', 'Requires a readable file and a valid storage mapping.');
    pathActions.append(locate);
    pathRow.append(pathActions);
    pathBox.append(pathRow);
    if (details && details.file_status !== 'present') {
        const messages = {
            unmapped: ['未配置路径映射，暂未检查 ROM 文件。', 'Path mapping not configured; ROM file not checked.'],
            missing: ['游戏文件不存在，请检查启动路径。', 'Game file not found. Check the launch path.'],
            unreadable: ['无法读取游戏文件，请检查设备连接与权限。', 'Cannot read the game file. Check connection and permissions.'],
            invalid: ['启动路径指向目录，请选择游戏文件。', 'Launch path points to a folder. Choose a game file.']
        };
        const notice = wbElement('div', 'inspector-path-notice');
        notice.append(wbElement('span', '', workbenchText(...(messages[details.file_status] || messages.unreadable))));
        if (details.file_status === 'unmapped') {
            const mapping = gmButton('配置路径映射', 'Configure path mapping', () => openContentScan());
            mapping.disabled = busy;
            notice.append(mapping);
            const help = wbElement('details', 'inspector-path-help');
            help.append(wbElement('summary', '', workbenchText('什么是路径映射？', 'What is path mapping?')),
                wbElement('p', '', workbenchText('游戏列表记录的是掌机内部路径（如 /storage/…），通过 USB 文件传输读取时需关联到对应的存储目录。点击“配置路径映射”或扫描一次游戏目录后，即可检查 ROM 文件大小与更新 ROM。', 'Playlists store on-device paths (such as /storage/…). Over USB file transfer, the app needs to know which storage folder they map to. Configure path mapping or scan the game folder once to inspect sizes and update ROMs.')));
            notice.append(help);
        }
        pathBox.append(notice);
    }
    meta.lastElementChild.lastElementChild.append(pathBox);
    info.append(meta);
    if (!details?.compound && details?.files?.length) {
        const linked = wbElement('ul', 'inspector-linked-files');
        for (const file of details.files) {
            const name = file.path.replaceAll('\\', '/').split('/').pop();
            const label = file.path.startsWith('mtp://') ? decodeURIComponent(name) : name;
            const size = file.status === 'present' ? gameSize(file.size) : workbenchText('未确认', 'Unverified');
            const row = wbElement('li', '', label + ' · ' + size);
            if (!/^(mtp|adb):\/\//.test(file.path)) row.title = file.path;
            linked.append(row);
        }
        info.append(wbElement('h3', '', workbenchText('关联文件', 'Linked files')), linked);
    }

    if (gameInspector.romPlan) {
        const preview = wbElement('section','inspector-rom-update');
        preview.append(wbElement('p','',workbenchText('新版文件：','New file: ')+gameInspector.romPlan.source_name),
            wbElement('p','',gameSize(gameInspector.romPlan.old_size)+' → '+gameSize(gameInspector.romPlan.new_size)),
            wbElement('p','',workbenchText('替换当前 ROM，保留路径、名称、图片与存档文件。更新前请退出 RetroArch。', 'Replace the ROM in place; keep its path, title, artwork and saves. Quit RetroArch before updating.')));
        const apply = gmButton('替换 ROM', 'Replace ROM', applyRomUpdate, false); apply.id = 'inspector-rom-confirm'; apply.disabled = busy;
        const cancel = gmButton('取消', 'Cancel', () => {gameInspector.romPlan=null; renderGameInspector();}); cancel.disabled = busy;
        preview.append(apply,cancel); info.append(preview);
    }
    const status = wbElement('p', 'inspector-status', gameInspector.error || gameInspector.status); status.id = 'inspector-status'; status.setAttribute('role', 'status'); pane.append(status);
    if (artworkEditor) pane.append(artworkEditor);
    if (backFocused) close.focus({preventScroll:true});
    if (editingFocus) {const input = document.getElementById('inspector-name'); input?.focus(); input?.setSelectionRange(...editingFocus);}
}
async function inspectorJob(route, payload) {
    if (!beginWorkbenchOperation('game-edit')) throw new Error(workbenchText('请等待当前任务完成。', 'Wait for the current task to finish.'));
    gameInspector.saving = true; renderGameInspector();
    try {return await runGameJob(route, payload, job => {gameInspector.status = job.connectionError ? job.message : currentUILanguage === 'en' ? 'Processing…' : job.message; const status = document.getElementById('inspector-status'); if (status) status.textContent = gameInspector.status;});}
    finally {gameInspector.saving = false; endWorkbenchOperation();}
}
async function saveGameName() {
    const item = inspectorItem(); if (!item) return;
    try {
        const preview = await inspectorJob('/api/games/preview', {mode:'edit', playlist:gameLibraryInput()[0], expected:gameLibrary.data.expected, index:item.index, label:gameInspector.draft, thumbnails:gameLibraryInput()[2], system:gameLibraryInput()[1]});
        if (!preview.result.can_apply) {gameInspector.status = workbenchText('名称没有变化。', 'The name has not changed.'); renderGameInspector(); return;}
        const {result} = await inspectorJob('/api/games/apply', {preview_job_id:preview.id});
        if (result.status !== 'applied') throw new Error(result.error || result.status);
        gameInspector.editing = false;
        item.label = gameInspector.draft.trim();
        if (typeof syncWorkbenchOverviewPlaylist === 'function') syncWorkbenchOverviewPlaylist(gameLibrary.data);
        retryGameLibrary(item.index);
        if (typeof refreshLibraryPlaylists === 'function') refreshLibraryPlaylists([gameLibraryInput()[0]]).catch(() => {});
        showGameLibraryToast(workbenchText('名称已保存。', 'Name saved.'));
    } catch (error) {gameInspector.status = gmError(error); renderGameInspector();}
}

async function toggleNameConfirmation() {
    const item = inspectorItem(); if (!item) return;
    try {
        const {result} = await inspectorJob('/api/games/name-confirmation', {
            playlist:gameLibraryInput()[0], expected:gameLibrary.data.expected, index:item.index,
            system:gameLibraryInput()[1], confirmed:!item.name_confirmed
        });
        item.name_confirmed = Boolean(result.name_confirmed);
        if (typeof syncWorkbenchOverviewPlaylist === 'function') syncWorkbenchOverviewPlaylist(gameLibrary.data);
        invalidateGameLibraryCache();
        retryGameLibrary(item.index);
        showGameLibraryToast(result.name_confirmed
            ? workbenchText('已确认保留当前名称。', 'Current name confirmed.')
            : workbenchText('已取消确认，可重新自动补全名称。', 'Name confirmation removed; automatic renaming is enabled.'));
    } catch (error) {gameInspector.status = gmError(error); renderGameInspector();}
}

async function pickRomUpdate() {
    const item = inspectorItem(); if (!item || workbench.operation) return;
    const key = gameInspector.key;
    try {
        if (!beginWorkbenchOperation('rom-picker')) return;
        let picked;
        try {picked=await desktopRequest('/api/desktop/pick',{kind:'rom'});}
        finally {endWorkbenchOperation();}
        if (!picked.path || gameInspector.key !== key) return;
        await prepareRomUpdate({playlist:gameLibraryInput()[0],expected:gameLibrary.data.expected,index:item.index,system:gameLibraryInput()[1],source:picked.path});
    } catch (error) {gameInspector.status=gmError(error);}
    renderGameInspector();
}
async function applyRomUpdate() {
    const item=inspectorItem(), plan=gameInspector.romPlan; if (!item || !plan || workbench.operation) return;
    gameInspector.romPlan=null;
    try {
        const {result}=await inspectorJob('/api/games/apply',{preview_job_id:plan.id});
        gameInspector.key=''; retryGameLibrary(item.index);
        showGameLibraryToast(workbenchText('ROM 已更新。','ROM updated.'));
    } catch (error) {gameInspector.status=gmError(error); renderGameInspector();}
}

async function prepareRomUpdate(payload) {
    gameInspector.romPlan=null; gameInspector.status='';
    const preview=await inspectorJob('/api/games/preview',{...payload,mode:'rom_update'});
    if (!preview.result.can_apply) gameInspector.status=workbenchText('文件内容相同，无需更新。','The file is identical; no update needed.');
    else gameInspector.romPlan={...preview.result,id:preview.id};
    renderGameInspector();
}
async function updateImportedRom(candidate) {
    if (workbench.operation) return;
    closeGameManagement();
    try {
        const index=currentDeviceScan.playlists.findIndex(row=>row.path===candidate.playlist);
        if (index<0) throw new Error(workbenchText('请先重新读取游戏库。','Reload the library first.'));
        await selectScannedPlaylist(index);
        if (gameLibrary.loading || !gameLibrary.data) {const input=gameLibraryInput(); await loadGameLibrary(input,JSON.stringify(input));}
        if (gameLibrary.data?.expected!==candidate.expected) throw new Error(workbenchText('列表已变化，请重新选择游戏。','The playlist changed; select the game again.'));
        inspectGame(candidate.index);await prepareRomUpdate(candidate);
    } catch (error) {showGameLibraryToast(gmError(error));}
}
