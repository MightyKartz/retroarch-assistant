/* Real-data library workbench. Artwork and job state are read-only projections. */
const workbenchOverview = {key: '', loadedKey: '', data: null, error: '', scope: 'all', loading: false};
const libraryRead = {owner:'', stage:'', root:'', readyRoot:'', blocking:false, error:'', retry:'', focus:null};
function beginLibraryRead(owner, stage, root = '', blocking = libraryRead.readyRoot !== root) {
    Object.assign(libraryRead, {owner, stage, root, blocking, error:'', retry:owner});
    renderLibraryRead();
}
function finishLibraryRead(owner, error = '') {
    if (libraryRead.owner !== owner) return;
    libraryRead.owner = ''; libraryRead.error = error;
    if (!error && owner === 'overview') libraryRead.readyRoot = libraryRead.root;
    renderLibraryRead();
}
function renderLibraryRead() {
    const dialog = document.getElementById('library-read-dialog');
    const active = Boolean(libraryRead.owner || libraryRead.error);
    const failed = Boolean(libraryRead.error);
    const title = workbenchText(failed ? '游戏库读取失败' : '正在读取游戏库', failed ? 'Could not load library' : 'Loading your library');
    const message = failed ? libraryRead.error : libraryRead.stage;
    document.getElementById('library-read-title').textContent = title;
    document.getElementById('library-read-message').textContent = message;
    document.getElementById('library-read-spinner').hidden = failed;
    document.getElementById('library-read-actions').hidden = false;
    document.getElementById('library-read-retry').hidden = !failed;
    document.getElementById('library-read-note').textContent = workbenchText(failed ? '检查掌机连接后重试，或选择其他游戏库。' : '首次读取掌机可能需要一些时间，请保持连接。', failed ? 'Check the connection and retry, or choose another library.' : 'The first read may take a moment. Keep your device connected.');
    for (const [id,zh,en,icon] of [['library-read-retry','重新读取','Retry','refresh'],['library-read-switch','切换设备','Switch device','device-gamepad']]) wbLabeledIconButton(document.getElementById(id), icon, workbenchText(zh,en));
    document.getElementById('library-read-banner-retry').textContent = workbenchText('重试','Retry');
    if (active && libraryRead.blocking) {
        if (!dialog.open) {libraryRead.focus = document.activeElement; showModal(dialog);}
        if (failed) document.getElementById('library-read-retry').focus();
    } else if (dialog.open) {
        dialog.close();
        if (libraryRead.focus?.isConnected) libraryRead.focus.focus();
    }
    document.getElementById('library-read-banner').hidden = !active || libraryRead.blocking;
    document.querySelector('#library-read-banner .library-read-spinner').hidden = failed;
    document.getElementById('library-read-banner-message').textContent = message;
    document.getElementById('library-read-banner-retry').hidden = !failed;
    document.querySelector('.app-shell').setAttribute('aria-busy', String(Boolean(libraryRead.owner)));
}
function retryLibraryRead() {
    if (libraryRead.retry === 'startup') return startDesktop();
    if (libraryRead.retry === 'overview') return refreshWorkbenchOverview();
    return scanDevice(false);
}
function leaveLibraryRead() {
    libraryRead.owner = ''; libraryRead.error = ''; renderLibraryRead(); showLibraryHome();
}
let wbIconSpriteReady = false;
if (typeof window !== 'undefined' && typeof fetch === 'function' && typeof document !== 'undefined') {
    fetch('/assets/workbench-icons.svg').then(res => res.ok ? res.text() : '').then(markup => {
        if (!markup || !document.body) return;
        let host = document.getElementById('wb-icon-sprite');
        if (!host) {
            host = document.createElement('div');
            host.id = 'wb-icon-sprite';
            host.hidden = true;
            host.setAttribute('aria-hidden', 'true');
            document.body.prepend(host);
        }
        host.innerHTML = markup;
        const svg = host.querySelector('svg');
        if (svg) svg.setAttribute('aria-hidden', 'true');
        wbIconSpriteReady = true;
        document.querySelectorAll('svg.icon use').forEach(use => {
            const href = use.getAttribute('href') || '';
            if (href.startsWith('/assets/workbench-icons.svg#')) use.setAttribute('href', '#' + href.split('#')[1]);
        });
    }).catch(() => {});
}
function wbIcon(name) {
    const icon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    icon.classList.add('icon'); icon.setAttribute('aria-hidden', 'true');
    const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
    use.setAttribute('href', (wbIconSpriteReady ? '#' : '/assets/workbench-icons.svg#') + name); icon.append(use); return icon;
}
function wbIconButton(button, name, label) {
    button.classList.add('dialog-icon-button');
    button.title = label;
    button.setAttribute('aria-label', label);
    button.replaceChildren(wbIcon(name));
}
function wbLabeledIconButton(button, name, label) {
    if (!button) return;
    button.classList?.remove?.('dialog-icon-button');
    button.title = label;
    button.setAttribute('aria-label', label);
    const textNode = typeof document.createElement === 'function' ? wbElement('span', '', label) : label;
    button.replaceChildren(wbIcon(name), textNode);
}
function wbSystemIcon(system) {
    return ({NES:'console-nes',SNES:'console-snes',GB:'console-gameboy',GBC:'console-gameboy',GBA:'console-gba',SS:'console-saturn',MD:'console-megadrive',PS1:'console-playstation',MAME:'console-arcade',FBNeo:'console-arcade'})[getSystemAbbreviation(system)] || 'device-gamepad';
}
function wbElement(tag, className, text) {
    const el = document.createElement(tag); el.className = className;
    if (tag === 'summary') el.setAttribute('role', 'button');
    if (text !== undefined) el.textContent = text; return el;
}
function enhanceDetailsAccessibility(root = document) {
    const syncDetails = details => {
        let summary = null;
        try { summary = details.querySelector?.(':scope > summary') || null; } catch (error) { summary = null; }
        if (!summary) summary = Array.from(details.children || []).find(child => child.tagName?.toLowerCase() === 'summary') || null;
        if (!summary) return;
        if (!summary.getAttribute('role')) summary.setAttribute('role', 'button');
        summary.setAttribute('aria-expanded', String(Boolean(details.open)));
    };
    const tag = root?.tagName?.toLowerCase();
    if (tag === 'details') syncDetails(root);
    if (tag === 'summary' && root.parentElement?.tagName?.toLowerCase() === 'details') syncDetails(root.parentElement);
    if (root?.querySelectorAll) for (const details of root.querySelectorAll('details')) syncDetails(details);
}
/* <dialog>.showModal() focuses the first control when no [autofocus] element
   claims it — a prompt selects no button by default, so focus lands on the
   dialog's title instead (the same convention the static dialogs follow via
   tabindex="-1" autofocus on their heading). Callers that want a specific
   control focused do so right after. */
function showModal(dialog) {
    const returnFocus = document.activeElement;
    if (!dialog.onclose && returnFocus && returnFocus !== document.body) dialog._returnFocus = returnFocus;
    dialog.setAttribute('aria-modal', 'true');
    dialog.removeAttribute?.('role');
    if (typeof dialog.addEventListener === 'function' && !dialog._axRoleResetBound) {
        dialog._axRoleResetBound = true;
        dialog.addEventListener('close', () => {
            dialog.removeAttribute?.('role');
            const target = dialog._returnFocus;
            dialog._returnFocus = null;
            if (!dialog.onclose && target?.isConnected && typeof target.focus === 'function') {
                target.focus({preventScroll: true});
            }
        });
    }
    dialog.showModal();
    // macOS WKWebView can collapse AXWebArea to 0 children when showModal()
    // opens on a populated page; setting role="dialog" after modal layout
    // settles forces WebKit to rebuild the dialog's accessibility subtree.
    if (typeof setTimeout === 'function') {
        clearTimeout(dialog._axRoleTimer);
        dialog._axRoleTimer = setTimeout(() => {
            if (dialog.open) dialog.setAttribute?.('role', 'dialog');
        }, 60);
    } else {
        dialog.setAttribute?.('role', 'dialog');
    }
    const active = document.activeElement;
    if (!active || !dialog.contains(active)
        || !active.matches('button, input, select, textarea, a[href]')) return;
    const labelled = dialog.getAttribute('aria-labelledby');
    const heading = (labelled && document.getElementById(labelled))
        || dialog.querySelector('h1, h2, h3');
    if (heading) {
        heading.tabIndex = -1;
        heading.focus();
    } else {
        active.blur();
    }
}
function wbSystemName(system) {
    const names = {
        NES:'Nintendo Entertainment System', SNES:'Super Nintendo Entertainment System',
        SS:'Sega Saturn', MD:'Mega Drive', GBA:'Game Boy Advance', GBC:'Game Boy Color',
        GB:'Game Boy', PS1:'PlayStation', FBNeo:'FBNeo', MAME:'MAME'
    };
    return names[getSystemAbbreviation(system)] || system.replace(/^[^-]+ - /, '');
}
// Box art in these libraries spans portrait boxes, square cases and wide GBA packaging.
function wbCoverFrameRatio(system) {
    const ratios = {GBA: 8 / 5, NES: 3 / 4, MD: 3 / 4, FBNEO: 3 / 4,
        GB: 4 / 5, GBC: 4 / 5, SNES: 2 / 3, MAME: 4 / 3};
    return ratios[getSystemAbbreviation(system).toUpperCase()] ?? 1;
}

function wbStorageKind(path) {
    return /^\/(?:storage\/(?:emulated|self)|sdcard)\//.test(path) ? 'internal' : path.startsWith('/storage/') ? 'card' : 'local';
}
function buildPlaylistOverviewFromItems(playlistPath, system, items) {
    const locations = {};
    const pending = [];
    const searchEntries = [];
    const chinese = /[\u3400-\u4dbf\u4e00-\u9fff\u{20000}-\u{323af}]/u;
    for (const item of items) {
        const kind = wbStorageKind(item.rom_path || '');
        const location = locations[kind] ||= {count:0, covers:[], missing:0, non_chinese_names:0};
        location.count++;
        const hasChinese = chinese.test(item.label || '');
        if (!item.name_confirmed && !hasChinese) location.non_chinese_names++;
        if (item.image_url && item.artwork_status?.Named_Boxarts === 'exists' && location.covers.length < 5
                && !location.covers.some(cover => cover.url === item.image_url))
            location.covers.push({url:item.image_url, label:item.label});
        const missing = item.artwork_status ? item.artwork_status.Named_Boxarts !== 'exists' : !item.image_url;
        if (missing) location.missing++;
        if (item.index != null) {
            searchEntries.push({index:item.index, label:item.label || item.rom_name || '', rom:item.rom_name || ''});
            if (missing || (!item.name_confirmed && !hasChinese))
                pending.push({index:item.index, path:item.rom_path, kind, label:item.label, needs_cover:missing, needs_name:!item.name_confirmed && !hasChinese});
        }
    }
    return {system, path:playlistPath, locations, pending_entries:pending, search_entries:searchEntries};
}
function syncWorkbenchOverviewPlaylist(data) {
    if (!data?.playlist_path || !Array.isArray(data.items) || !workbenchOverview.data?.playlists) return;
    const overview = buildPlaylistOverviewFromItems(data.playlist_path, data.system, data.items);
    const index = workbenchOverview.data.playlists.findIndex(playlist => playlist.path === data.playlist_path);
    if (index >= 0) {
        overview.category = workbenchOverview.data.playlists[index].category;
        workbenchOverview.data.playlists[index] = overview;
    }
    else workbenchOverview.data.playlists.push(overview);
    searchPalette.indexKey = '';
    renderWorkbenchOverview(!document.getElementById('library-overview').hidden);
    renderWorkbenchChrome(workbenchSnapshot());
}
function setStorageScope(scope) {
    workbenchOverview.scope = scope;
    renderWorkbenchOverview(!document.getElementById('library-overview').hidden);
    if (gameLibrary.data) renderGameLibrary();
    renderWorkbenchChrome(workbenchSnapshot());
}
function workbenchGroups(data, scope) {
    const groups = new Map();
    for (const playlist of data.playlists) {
        const category = playlist.category || playlist.system;
        const group = groups.get(category) || {system:category,count:0,missing:0,nonChineseNames:0,covers:[],locations:new Set()};
        for (const [kind, location] of Object.entries(playlist.locations)) {
            if (scope !== 'all' && scope !== kind) continue;
            group.count += location.count; group.missing += location.missing; group.nonChineseNames += location.non_chinese_names || 0;
            group.covers.push(...location.covers); group.locations.add(kind);
        }
        if (group.count) groups.set(category, group);
    }
    return [...groups.values()];
}
function libraryOverviewKey(scan) {
    return JSON.stringify([scan.root_path || scan.target_path,
        scan.playlists.filter(playlist => playlist.valid).map(playlist => [playlist.path,
            playlist.revision || [playlist.item_count, playlist.modified_at], playlist.system]),
        typeof getThumbnailsDirectory === 'function' ? getThumbnailsDirectory() : scan.directories?.thumbnails || '']);
}

async function loadWorkbenchOverview(key, root) {
    workbenchOverview.loading = true;
    beginLibraryRead('overview', workbenchText('正在统计游戏并获取封面信息…','Reading game counts and artwork information…'), root);
    try {
        const previous = workbenchOverview.loadedKey && JSON.parse(workbenchOverview.loadedKey);
        let data;
        if (previous && previous[0] === root) {
            const [, rows, thumbnails] = JSON.parse(key);
            const revisions = new Map(previous[1].map(row => [row[0], JSON.stringify(row)]));
            const cached = new Map(workbenchOverview.data.playlists.map(row => [row.path, row]));
            const playlists = await Promise.all(rows.map(async row => {
                const [path] = row;
                if (previous[2] === thumbnails && revisions.get(path) === JSON.stringify(row) && cached.has(path))
                    return cached.get(path);
                const query = new URLSearchParams({path, thumbnails});
                return (await desktopRequest('/api/library/playlist-summary?' + query)).overview;
            }));
            data = {playlists};
        } else {
            const override = document.getElementById('thumbnails_override').value.trim();
            data = await desktopRequest('/api/library/overview?root=' + encodeURIComponent(root)
                + (override ? '&thumbnails=' + encodeURIComponent(override) : ''));
        }
        if (workbenchOverview.key !== key) return;
        workbenchOverview.data = data; workbenchOverview.loadedKey = key; workbenchOverview.error = '';
    } catch (error) {
        if (workbenchOverview.key === key) workbenchOverview.error = error.message;
    } finally {
        if (workbenchOverview.key === key) {
            workbenchOverview.loading = false;
            finishLibraryRead('overview', workbenchOverview.error);
            renderWorkbenchOverview(!document.getElementById('library-overview').hidden);
            renderWorkbenchChrome(workbenchSnapshot());
        }
    }
}
function invalidateWorkbenchOverview() {
    workbenchOverview.key = workbenchOverview.loadedKey = '';
    searchPalette.indexKey = '';
    if (typeof invalidateGameLibraryCache === 'function') invalidateGameLibraryCache();
}
function refreshWorkbenchOverview() {
    invalidateWorkbenchOverview();
    renderWorkbench();
}
// Reuse decoded images when the surrounding overview is redrawn for the same library read.
const overviewFans = new WeakMap();
let platformFanObserver = null;
let overviewPreloadToken = 0;

function getPlatformFanObserver() {
    if (platformFanObserver || typeof IntersectionObserver !== 'function') return platformFanObserver;
    platformFanObserver = new IntersectionObserver(entries => {
        for (const entry of entries) {
            if (!entry.isIntersecting) continue;
            platformFanObserver.unobserve(entry.target);
            entry.target._loadFan?.();
        }
    }, {rootMargin: '320px 0px'});
    return platformFanObserver;
}

function schedulePlatformFanPreload(fans) {
    overviewPreloadToken += 1;
    const token = overviewPreloadToken;
    if (typeof IntersectionObserver !== 'function' || typeof setTimeout !== 'function') return;
    const queue = fans.filter(art => art && typeof art._loadFan === 'function' && !art._fanStarted);
    if (!queue.length) return;
    let index = 0;
    const step = () => {
        if (token !== overviewPreloadToken) return;
        const panel = document.getElementById('library-overview');
        if (!panel || panel.hidden) return;
        if (workbench.operation) { setTimeout(step, 500); return; }
        while (index < queue.length && queue[index]._fanStarted) index += 1;
        if (index >= queue.length) return;
        const art = queue[index++];
        platformFanObserver?.unobserve(art);
        art._loadFan?.();
        if (index < queue.length) setTimeout(step, 140);
    };
    setTimeout(step, 260);
}

function renderPlatformFan(group, data) {
    const candidates = new Map();
    const maxCandidates = group.covers.some(cover => String(cover.url || '').includes('mtp%3A%2F%2F')) ? 3 : 5;
    for (const cover of group.covers) {
        const path = cover.url.split('&v=')[0];
        if (!candidates.has(path)) candidates.set(path, cover);
        if (candidates.size === maxCandidates) break;
    }
    const covers = [...candidates.values()];
    const key = JSON.stringify([group.system, covers.map(cover => cover.url)]);
    if (data && !overviewFans.has(data)) overviewFans.set(data, new Map());
    const cache = data && overviewFans.get(data);
    if (cache?.has(key)) return cache.get(key);

    const art = wbElement('div', 'platform-art');
    art.setAttribute('aria-hidden', 'true');
    const fan = wbElement('div', 'platform-fan');
    art.append(fan);
    cache?.set(key, art);

    const preferredRatio = wbCoverFrameRatio(group.system);
    const height = Math.min(160, 146 / Math.sqrt(preferredRatio));
    const initialSlots = Math.min(3, Math.max(1, covers.length));
    function showCovers(selected, slots = initialSlots) {
        const slotCount = Math.min(3, Math.max(1, slots));
        const arranged = slotCount === 1 ? [selected[0] || null]
            : slotCount === 2 ? [selected[0] || null, selected[1] || null]
            : selected.length === 1 ? [null, selected[0], null] : [selected[0], selected[1], selected[2]];
        const widths = arranged.map(cover => height * (cover?.ratio ?? preferredRatio));
        const offsets = slotCount === 1 ? [0]
            : slotCount === 2 ? [-widths[0] * 0.42, widths[1] * 0.42]
            : [-(widths[0] + widths[1]) / 2 + Math.min(widths[0], widths[1]) * 0.2, 0,
               (widths[2] + widths[1]) / 2 - Math.min(widths[2], widths[1]) * 0.2];
        const width = 2 * (Math.max(...widths.map((value, index) => Math.abs(offsets[index]) + value / 2)) + 20);
        const fanHeight = height + 30;
        if (fan.dataset) fan.dataset.slots = String(slotCount);
        fan.style.setProperty('--fan-width', width + 'px');
        fan.style.setProperty('--fan-ratio', width / fanHeight);
        fan.style.setProperty('--cover-height', height / fanHeight * 100 + '%');
        fan.replaceChildren(...arranged.map((cover, index) => {
            const slot = wbElement('span', 'platform-cover');
            slot.style.setProperty('--cover-width', widths[index] / width * 100 + '%');
            slot.style.setProperty('--cover-center', (0.5 + offsets[index] / width) * 100 + '%');
            if (cover) {
                slot.title = cover.label;
                slot.append(cover.image);
            } else {
                slot.classList.add('is-empty');
            }
            return slot;
        }));
    }

    showCovers([]);
    if (covers.length) {
        let started = false;
        const startLoad = () => {
            if (started) return;
            started = true;
            art._fanStarted = true;
            const loaded = [];
            let settled = 0;
            const showLoaded = () => {
                const distance = cover => Math.abs(Math.log(cover.ratio / preferredRatio));
                const chosen = loaded.slice()
                    .sort((a, b) => distance(a) - distance(b))
                    .slice(0, 3)
                    .sort((a, b) => a.index - b.index);
                const slots = settled >= covers.length && loaded.length ? Math.min(3, loaded.length) : initialSlots;
                showCovers(chosen, slots);
            };
            covers.forEach((cover, index) => {
                const image = document.createElement('img');
                image.alt = '';
                image.decoding = 'async';
                image.className = 'platform-cover-probe';
                image.onload = () => {
                    image.remove();
                    image.classList.remove('platform-cover-probe');
                    settled += 1;
                    loaded.push({label: cover.label, image, ratio: image.naturalWidth / image.naturalHeight, index});
                    showLoaded();
                };
                image.onerror = () => {
                    image.remove();
                    settled += 1;
                    if (settled >= covers.length && loaded.length && loaded.length < initialSlots) showLoaded();
                };
                image.src = cover.url;
                art.append(image);
            });
        };
        const observer = getPlatformFanObserver();
        if (observer) {
            art._loadFan = startLoad;
            observer.observe(art);
        } else {
            startLoad();
        }
    }
    return art;
}

function renderTopbarLibraryActions(actual, total, missing, nonChineseNames) {
    const container = document.getElementById('topbar-library-actions');
    if (!container) return;
    const connected = Boolean(currentDeviceScan?.connected);
    container.hidden = !connected;
    if (!connected) {
        container.dataset.signature = '';
        container.replaceChildren();
        return;
    }
    const localLibrary = currentDeviceScan?.transport === 'local';
    const busy = Boolean(workbench.operation);
    const previewDisabled = Boolean(document.getElementById('preview-button')?.disabled);
    const signature = JSON.stringify([currentUILanguage, localLibrary, busy, previewDisabled, missing, nonChineseNames]);
    if (container.dataset.signature === signature && container.childElementCount > 0) return;
    container.dataset.signature = signature;
    const wasToolsOpen = Boolean(document.getElementById('overview-tools-menu')?.open);
    const buildTopbarAction = (id, iconName, zhLabel, enLabel, zhTitle, enTitle, action) => {
        const button = wbElement('button', 'topbar-action-btn');
        button.type = 'button';
        button.id = id;
        button.disabled = Boolean(workbench.operation);
        button.setAttribute('data-input-control', '');
        const tip = workbenchText(zhTitle, enTitle);
        button.title = tip;
        button.setAttribute('aria-label', tip);
        button.append(wbIcon(iconName), wbElement('span', 'topbar-action-label', workbenchText(zhLabel, enLabel)));
        button.onclick = () => action(button);
        return button;
    };
    const nodes = [
        buildTopbarAction('overview-scan-entry', 'scan', '扫描', 'Scan',
            localLibrary ? '扫描新增游戏' : '扫描掌机游戏',
            localLibrary ? 'Scan for new games' : 'Scan handheld games', openAutoScan),
        buildTopbarAction('overview-files-entry', 'folder', '文件', 'Files',
            '游戏文件', 'Game files', openGameFiles)
    ];
    if (missing > 0 || nonChineseNames > 0) {
        const pending = missing + nonChineseNames;
        const complete = wbElement('button', 'topbar-complete-pill');
        complete.type = 'button';
        complete.id = 'overview-complete-button';
        complete.disabled = Boolean(workbench.operation) || Boolean(document.getElementById('preview-button')?.disabled);
        complete.setAttribute('data-input-control', '');
        const tip = workbenchText(`一键补全 · ${pending} 项`, `Complete all · ${pending}`);
        complete.title = tip;
        complete.setAttribute('aria-label', tip);
        complete.append(wbIcon(missing > 0 ? 'photo' : 'world'), wbElement('span', '', workbenchText(`一键补全 ${pending}`, `Complete ${pending}`)));
        complete.onclick = () => startCompletion();
        nodes.push(complete);
    }
    const toolsMenu = wbElement('details', 'action-menu overview-tools-menu');
    toolsMenu.id = 'overview-tools-menu';
    if (wasToolsOpen) toolsMenu.open = true;
    const toolsTrigger = wbElement('summary', 'topbar-icon-btn action-menu-trigger');
    const toolsLabel = workbenchText('更多工具', 'More tools');
    toolsTrigger.title = toolsLabel;
    toolsTrigger.setAttribute('aria-label', toolsLabel);
    toolsTrigger.append(wbIcon('dots'));
    const toolsList = wbElement('div', 'action-menu-list');
    const menuItems = [
        ['overview-cover-entry', 'photo', '批量补全封面', 'Fill missing covers', () => runAllSystemsCompletion({write_names:false, download_thumbnails:true, cover_only:true}), true],
        ['overview-name-entry', 'world', '中文名称补全', 'Chinese names', () => runAllSystemsCompletion({write_names:true, download_thumbnails:false}), true],
        null,
        ['overview-rom-entry', 'archive', '目录整理与 ROM 压缩', 'Organise & compress ROMs', openRomStorage, false],
        ['overview-chd-entry', 'disc', '光盘 CHD 转换', 'Convert discs to CHD', openStorageOptimization, false],
        null,
        ['overview-report-entry', 'history', '补全记录', 'Completion history', () => openOperationHistory('completion'), false]
    ];
    for (const entry of menuItems) {
        if (!entry) {
            const divider = wbElement('div', 'action-menu-divider');
            divider.setAttribute('role', 'separator');
            toolsList.append(divider);
            continue;
        }
        const [rowId, iconName, zhTitle, enTitle, action, requiresLibrary] = entry;
        const item = wbElement('button', 'action-menu-item');
        item.type = 'button';
        item.id = rowId;
        item.disabled = Boolean(workbench.operation) || (requiresLibrary && (!actual || !total));
        item.setAttribute('data-input-control', '');
        item.append(wbIcon(iconName), wbElement('span', '', workbenchText(zhTitle, enTitle)));
        item.onclick = () => { toolsMenu.open = false; action(item); };
        toolsList.append(item);
    }
    toolsMenu.append(toolsTrigger, toolsList);
    nodes.push(toolsMenu);
    container.replaceChildren(...nodes);
}

function overviewMetricsSnapshot() {
    if (!currentDeviceScan?.connected) return {actual: null, groups: [], total: 0, missing: 0, nonChineseNames: 0};
    const actual = workbenchOverview.data;
    const playlists = currentDeviceScan.playlists || [];
    const groups = (actual ? workbenchGroups(actual, workbenchOverview.scope) : [...new Set(playlists.map(getPlaylistSystemName))].map(system => ({system,count:playlists.filter(p => getPlaylistSystemName(p) === system).reduce((n,p)=>n+p.item_count,0),covers:[],locations:new Set(),missing:null})))
        .slice()
        .sort((a, b) => getSystemAbbreviation(a.system).localeCompare(getSystemAbbreviation(b.system), 'en', {numeric: true, sensitivity: 'base'}));
    const total = actual ? groups.reduce((n,g)=>n+g.count,0) : currentDeviceScan?.totals?.items || 0;
    const missing = actual ? groups.reduce((n,g)=>n+g.missing,0) : 0;
    const nonChineseNames = actual ? groups.reduce((n,g)=>n+g.nonChineseNames,0) : 0;
    return {actual, groups, total, missing, nonChineseNames};
}

function renderWorkbenchOverview(visible) {
    const panel = document.getElementById('library-overview'); panel.hidden = !visible;
    if (!visible) return;
    const root = currentDeviceScan.root_path || currentDeviceScan.target_path;
    const key = libraryOverviewKey(currentDeviceScan);
    if (key !== workbenchOverview.key && !workbench.operation) {
        const rootChanged = workbenchOverview.key && JSON.parse(workbenchOverview.key)[0] !== root;
        workbenchOverview.key = key;
        if (rootChanged) {
            workbenchOverview.data = null;
            workbenchOverview.loadedKey = '';
        }
        workbenchOverview.error = '';
        loadWorkbenchOverview(key, root);
    }
    panel.replaceChildren();
    const {actual, groups, total, missing, nonChineseNames} = overviewMetricsSnapshot();
    const completePct = actual && total ? Math.max(0, Math.floor((total - missing) / total * 100)) : null;

    const telemetry = wbElement('section', 'overview-telemetry overview-gallery-header');
    telemetry.setAttribute('aria-label', workbenchText('收藏库健康度', 'Library health'));
    const commandBar = wbElement('div', 'overview-command-bar');
    const stats = wbElement('div', 'telemetry-stats');
    const statItems = [
        [total, '游戏', 'games', false],
        [groups.length, '平台', 'systems', false],
        [completePct == null ? '—' : `${completePct}%`, '盒封', 'artwork', true]
    ];
    statItems.forEach(([value, zh, en, accent], idx) => {
        if (idx > 0) {
            const sep = wbElement('span', 'telemetry-sep', '·');
            sep.setAttribute('aria-hidden', 'true');
            stats.append(sep);
        }
        const stat = wbElement('div', 'telemetry-stat' + (accent ? ' is-accent' : ''));
        if (accent) stat.title = workbenchText('仅统计图片文件是否存在，不代表作品或版本已经核对。', 'Counts image files only; game and edition matching still need verification.');
        stat.append(wbElement('span', 'telemetry-value', String(value)), wbElement('span', 'telemetry-label', workbenchText(zh, en)));
        stats.append(stat);
    });
    commandBar.append(stats);

    if (missing > 0 || nonChineseNames > 0) {
        const bar = wbElement('button', 'overview-status overview-pending-pill');
        bar.type = 'button';
        bar.id = 'overview-status';
        bar.disabled = Boolean(workbench.operation) || Boolean(document.getElementById('preview-button')?.disabled);
        bar.title = workbenchText('点击查看首个待处理游戏', 'Open the first pending game');
        const dot = wbElement('span', 'overview-pending-dot');
        dot.setAttribute('aria-hidden', 'true');
        const text = wbElement('span', 'overview-status-text', [
            missing ? workbenchText(`${missing} 个游戏缺少封面`, `${missing} games missing cover`) : '',
            nonChineseNames ? workbenchText(`${nonChineseNames} 个游戏尚未使用中文名`, `${nonChineseNames} games without Chinese names`) : ''
        ].filter(Boolean).join(' · '));
        const chevron = wbElement('span', 'overview-pending-chevron', '›');
        chevron.setAttribute('aria-hidden', 'true');
        bar.append(dot, text, chevron);
        bar.onclick = () => {
            for (const playlist of workbenchOverview.data?.playlists || []) {
                const entry = playlist.pending_entries?.find(item => workbenchOverview.scope === 'all' || item.kind === workbenchOverview.scope);
                if (entry) { openSearchResult({playlist: playlist.path, index: entry.index, label: entry.label, kind: 'game'}); return; }
            }
        };
        commandBar.append(bar);
    }
    telemetry.append(commandBar);

    if (actual && total > 0) {
        const readyCount = Math.max(0, total - missing - nonChineseNames);
        const readyPct = readyCount / total * 100;
        const missingPct = missing / total * 100;
        const renamePct = nonChineseNames / total * 100;
        const meter = wbElement('div', 'telemetry-meter');
        meter.setAttribute('role', 'img');
        meter.setAttribute('aria-label', workbenchText(`已就绪 ${readyCount}，缺少封面 ${missing}，待中文名 ${nonChineseNames}`, `${readyCount} ready, ${missing} missing cover, ${nonChineseNames} without Chinese names`));
        for (const [cls, pct] of [['telemetry-meter-ready', readyPct], ['telemetry-meter-missing', missingPct], ['telemetry-meter-rename', renamePct]]) {
            if (pct <= 0) continue;
            const seg = wbElement('span', cls);
            seg.style.width = `${pct.toFixed(2)}%`;
            meter.append(seg);
        }
        telemetry.append(meter);
    }
    if (autoScanState.plan?.unclassified.length) {
        telemetry.append(wbElement('p', 'overview-subtitle', workbenchText(`${autoScanState.plan.unclassified.length} 项待分类`, `${autoScanState.plan.unclassified.length} unclassified`)));
    }
    const invalid = (currentDeviceScan?.playlists || []).filter(row => row.valid === false);
    if (invalid.length) {
        const details = wbElement('details', 'auto-scan-more');
        details.append(wbElement('summary', '', workbenchText('未读取的列表', 'Unreadable playlists') + ' · ' + invalid.length));
        for (const row of invalid) details.append(wbElement('p', '', row.name + ' · ' + row.error));
        telemetry.append(details);
    }
    panel.append(telemetry);

    const grid = wbElement('div','overview-system-grid workbench-cards');
    const showLocations=workbenchOverview.scope==='all'&&new Set(groups.flatMap(group=>[...group.locations])).size>1;
    const renderedFans = [];
    for (const group of groups) {
        const displayName = wbSystemName(group.system);
        const abbreviation = getSystemAbbreviation(group.system);
        const count = formatGameCount(group.count);
        const card = wbElement('button', 'overview-system-card');
        card.type = 'button';
        card.disabled = Boolean(workbench.operation);
        card.dataset.system = group.system;
        card.dataset.era = abbreviation.toLowerCase().replace(/[^a-z0-9]+/g, '');
        card.setAttribute('aria-label', `${displayName} · ${count}`);
        const heading = wbElement('div', 'platform-heading');
        const details = wbElement('div', 'overview-system-details');
        details.append(wbElement('strong', '', displayName), wbElement('span', '', count));
        if (showLocations) {
            const locations = wbElement('div', 'platform-locations');
            for (const location of group.locations) locations.append(wbElement('span', '', workbenchText(
                ({internal:'内部存储',card:'存储卡',local:'本地目录'})[location],
                ({internal:'Internal',card:'SD card',local:'Local'})[location])));
            details.append(locations);
        }
        heading.append(details);
        if (typeof group.missing === 'number') {
            const statusPill = wbElement('span', 'platform-completeness' + (group.missing ? '' : ' is-complete'));
            const statusTip = group.missing
                ? workbenchText(`${group.missing} 款缺少封面`, `${group.missing} missing covers`)
                : workbenchText('盒封完整', 'Artwork complete');
            statusPill.title = statusTip;
            statusPill.setAttribute('aria-label', statusTip);
            statusPill.append(wbIcon(group.missing ? 'photo' : 'check'));
            if (group.missing) statusPill.append(wbElement('span', '', String(group.missing)));
            heading.append(statusPill);
        }
        const fan = renderPlatformFan(group, actual);
        renderedFans.push(fan);
        card.append(heading, fan);
        card.onclick = () => browseLibrarySystem(group.system);
        grid.append(card);
    }
    if (groups.length) {
        panel.append(grid);
        if (actual) schedulePlatformFanPreload(renderedFans);
    }
    if (workbenchOverview.error || !groups.length) {
        const note=wbElement('p','overview-note');note.id='overview-note';
        note.textContent=workbenchOverview.error ? workbenchText('资料读取失败：','Could not read artwork: ')+workbenchOverview.error : workbenchText('还没有收录游戏。点「扫描新增游戏」查找 ROM，也可以通过「游戏文件」导入。','No games listed. Scan for ROMs or import them in Game files.');
        panel.append(note);
    }
    if (workbenchOverview.error) {
        const retry=wbElement('button','btn btn-muted dialog-icon-button');
        retry.type='button';
        wbIconButton(retry, 'refresh', workbenchText('重新读取','Retry'));
        retry.onclick=refreshWorkbenchOverview;
        panel.append(retry);
    }
}
function renderWorkbenchChrome(state) {
    for (const [selector,zh,en] of [
        ['#device-switch-button','切换设备','Switch device']]) {
        const button=document.querySelector(selector);
        if(button?.lastChild?.nodeType===3)button.lastChild.textContent=workbenchText(zh,en);
    }
    document.getElementById('workbench-device').setAttribute('aria-label',currentDeviceScan?.connected ? workbenchText('设备详情','Device details') : workbenchText('打开游戏库','Open a library'));
    document.getElementById('workbench-device').title=currentDeviceScan?.connected ? workbenchText('查看设备详情与切换游戏库','Device details and switch library') : workbenchText('选择游戏库','Choose library');
    const deviceName=!currentDeviceScan?.connected ? workbenchText('打开游戏库','Open a library') : currentDeviceScan.transport==='local' ? workbenchText('本地游戏库','Local library') : currentDeviceScan.device?.model?.replaceAll('_',' ') || workbenchText('当前掌机','Handheld');
    document.getElementById('topbar-device-name').textContent=deviceName;
    const connection=document.getElementById('workbench-connection');connection.textContent=currentDeviceScan?.connected ? workbenchText('已连接','Connected') : workbenchText('未连接','Disconnected');connection.classList.toggle('connected',Boolean(currentDeviceScan?.connected));
    const storageKinds=new Set();
    for(const playlist of workbenchOverview.data?.playlists||[])
        for(const [kind,location] of Object.entries(playlist.locations||{}))
            if(location?.count>0)storageKinds.add(kind);
    document.getElementById('storage-scope').hidden=!currentDeviceScan?.connected || (workbenchOverview.data ? storageKinds.size < 2 : currentDeviceScan.transport==='local');
    document.querySelectorAll('[data-scope]').forEach(button=>button.setAttribute('aria-pressed',String(button.dataset.scope===workbenchOverview.scope)));
    document.getElementById('completion-entry-note').classList.add('sr-only');
    if (!state.previewValid) document.getElementById('preview-button').textContent=workbenchOverview.scope==='all'
        ?workbenchText('补全名称与封面','Complete names & artwork')
        :document.getElementById('playlist_path').value?workbenchText('补全整个列表','Complete entire playlist'):workbenchText('补全全部存储','Complete all storage');
    document.getElementById('preview-button').title=workbenchText('补全当前列表；未选择主机时补全全部存储中的列表','Complete the selected playlist, or all storage locations when no system is selected');
    if (!document.getElementById('playlist_path').value && currentDeviceScan?.connected) document.getElementById('workspace-title').textContent=workbenchText('游戏库','Game library');
    if(workbenchOverview.data){
        const groups=workbenchGroups(workbenchOverview.data,workbenchOverview.scope);
        document.querySelectorAll('.playlist-system-tab').forEach(button=>{
            const count=button.querySelector('.system-game-count');
            if(count)count.textContent=button.id==='library-all-systems'?groups.length:groups.find(g=>g.system===button.title)?.count||0;
        });
    }
    const metrics = overviewMetricsSnapshot();
    renderTopbarLibraryActions(metrics.actual, metrics.total, metrics.missing, metrics.nonChineseNames);
    syncCapacity();
}
function syncCapacity() {
    const dock = document.getElementById('dock-capacity');
    if (!dock) return;
    const capacities = Array.isArray(currentDeviceScan?.storage_capacity)
        ? currentDeviceScan.storage_capacity : [];
    let rendered = false;
    for (const scope of ['internal', 'card']) {
        const info = capacities.find(item => item.scope === scope && item.total > 0);
        const fill = document.getElementById(`dock-capacity-${scope}`);
        const text = document.getElementById(`dock-capacity-${scope}-text`);
        const row = fill?.closest('.dock-capacity-row');
        if (row) row.hidden = !info;
        if (!info) continue;
        rendered = true;
        const used = Math.max(0, Math.min(info.used ?? info.total, info.total));
        fill.style.width = `${Math.round(used / info.total * 100)}%`;
        text.textContent = `${gameSize(used)} / ${gameSize(info.total)}`;
    }
    dock.hidden = !rendered;
}
const searchPalette = {active:0, matched:[], returnFocus:null, indexKey:'', index:[]};
function searchScopePlaylists() {
    const scope = workbenchOverview.scope;
    return (currentDeviceScan?.playlists || [])
        .filter(playlist => playlist.valid && (scope === 'all' || !playlist.locations || playlist.locations[scope]));
}
async function ensureSearchIndex() {
    const playlists = searchScopePlaylists();
    const key = JSON.stringify(playlists.map(playlist =>
        [playlist.path, playlist.revision || playlist.item_count || playlist.modified_at]));
    if (searchPalette.indexKey === key) return;
    searchPalette.indexKey = key;
    searchPalette.index = [];
    const overviewByPath = new Map((workbenchOverview.data?.playlists || []).map(item => [item.path, item]));
    const allPreindexed = playlists.length > 0 && playlists.every(playlist => Array.isArray(overviewByPath.get(playlist.path)?.search_entries));
    if (allPreindexed) {
        const rows = [];
        for (const playlist of playlists) {
            const summary = overviewByPath.get(playlist.path);
            for (const entry of summary.search_entries)
                rows.push({kind:'game', index:entry.index, label:entry.label || entry.rom || '', rom:entry.rom || '', system:playlist.system || '', playlist:playlist.path});
        }
        searchPalette.index = rows;
        const input = document.getElementById('search-palette-input');
        if (document.getElementById('search-palette-dialog')?.open) renderSearchPalette(input?.value || '');
        return;
    }
    const thumbnails = getThumbnailsDirectory();
    const rows = [];
    let failed = false;
    await Promise.all(playlists.map(async playlist => {
        try {
            const data = await desktopRequest('/api/playlist/items?' + new URLSearchParams({path:playlist.path, system:playlist.system || '', thumbnails}));
            for (const item of data.items || [])
                rows.push({kind:'game', index:item.index, label:item.label || item.rom_name || '', rom:item.rom_name || '', system:playlist.system || '', playlist:playlist.path});
        } catch (error) { failed = true; }
    }));
    if (searchPalette.indexKey !== key) return;
    if (failed) searchPalette.indexKey = '';
    searchPalette.index = rows;
    const input = document.getElementById('search-palette-input');
    if (document.getElementById('search-palette-dialog')?.open) renderSearchPalette(input?.value || '');
}
function searchSystemRows() {
    return (workbenchOverview.data ? workbenchGroups(workbenchOverview.data, workbenchOverview.scope) : [])
        .map(group => ({kind:'system', system:group.system, count:group.count}));
}
function renderSearchPalette(query) {
    const list = document.getElementById('search-palette-list');
    if (!list) return;
    const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const matchAll = text => terms.every(term => text.includes(term));
    const matched = [];
    for (const row of searchSystemRows()) {
        if (!terms.length || matchAll(`${row.system} ${wbSystemName(row.system)} ${getSystemAbbreviation(row.system)}`.toLowerCase()))
            matched.push(row);
    }
    if (terms.length) {
        for (const row of searchPalette.index) {
            if (matched.length >= 12) break;
            if (matchAll(`${row.label} ${row.rom} ${row.system} ${wbSystemName(row.system)} ${getSystemAbbreviation(row.system)}`.toLowerCase()))
                matched.push(row);
        }
    }
    searchPalette.matched = matched.slice(0, 12);
    if (searchPalette.active >= searchPalette.matched.length) searchPalette.active = 0;
    list.replaceChildren(...searchPalette.matched.map((entry, index) => {
        const li = document.createElement('li');
        li.id = `search-palette-option-${index}`;
        li.className = 'palette-item';
        li.setAttribute('role', 'option');
        li.setAttribute('aria-selected', String(index === searchPalette.active));
        if (index === searchPalette.active) li.classList.add('active');
        const row = wbElement('button', 'palette-item-button');
        row.type = 'button';
        row.tabIndex = -1;
        if (entry.kind === 'system') {
            row.append(wbIcon(wbSystemIcon(entry.system)),
                wbElement('span', 'palette-item-label', wbSystemName(entry.system)),
                wbElement('span', 'palette-item-count', formatGameCount(entry.count)));
        } else {
            const label = wbElement('span', 'palette-item-label');
            label.append(wbElement('span', 'palette-item-name', entry.label), wbElement('span', 'palette-item-rom', entry.rom));
            row.append(wbIcon('disc'), label, wbElement('span', 'palette-item-system', getSystemAbbreviation(entry.system)));
        }
        row.onclick = () => runSearchResult(index);
        li.onmousemove = () => {
            if (searchPalette.active === index) return;
            searchPalette.active = index;
            syncSearchPaletteActive(list);
        };
        li.append(row);
        return li;
    }));
    syncSearchPaletteActive(list);
    if (!searchPalette.matched.length) {
        const empty = document.createElement('li');
        empty.className = 'palette-empty';
        empty.textContent = searchScopePlaylists().length
            ? workbenchText('没有匹配的游戏或主机', 'No matching games or systems')
            : workbenchText('打开游戏库后可搜索游戏与主机', 'Open a library to search games and systems');
        list.append(empty);
    }
}
function syncSearchPaletteActive(list) {
    const items = list?.querySelectorAll?.('li[role="option"]') || [];
    items.forEach((item, index) => {
        const active = index === searchPalette.active;
        item.classList.toggle('active', active);
        item.setAttribute('aria-selected', String(active));
    });
    const input = document.getElementById('search-palette-input');
    if (input) {
        if (searchPalette.matched.length && items[searchPalette.active]?.id) {
            input.setAttribute('aria-activedescendant', items[searchPalette.active].id);
        } else {
            input.removeAttribute('aria-activedescendant');
        }
    }
}
function runSearchResult(index) {
    const entry = searchPalette.matched?.[index];
    if (!entry) return;
    openSearchResult(entry);
}
async function openSearchResult(entry) {
    document.getElementById('search-palette-dialog')?.close();
    if (typeof gameFilesView !== 'undefined' && gameFilesView) closeGameFiles();
    if (entry.kind === 'system') { browseLibrarySystem(entry.system); return; }
    const playlistIndex = (currentDeviceScan?.playlists || []).findIndex(playlist => playlist.path === entry.playlist);
    if (playlistIndex < 0) return;
    await selectScannedPlaylist(playlistIndex);
    const key = JSON.stringify(gameLibraryInput());
    for (let i = 0; i < 40 && !(gameLibrary.data && gameLibrary.key === key); i++)
        await new Promise(resolve => setTimeout(resolve, 50));
    if (gameLibrary.data?.items?.some(item => item.index === entry.index)) {
        inspectGame(entry.index);
    } else {
        const search = document.getElementById('game-library-search');
        if (search) { search.value = entry.label; search.dispatchEvent(new Event('input', {bubbles:true})); }
    }
}
function openSearchPalette() {
    const dialog = document.getElementById('search-palette-dialog');
    if (!dialog || dialog.open) return;
    searchPalette.returnFocus = document.activeElement;
    searchPalette.active = 0;
    showModal(dialog);
    const input = document.getElementById('search-palette-input');
    input.value = '';
    renderSearchPalette('');
    ensureSearchIndex();
    input.oninput = () => { searchPalette.active = 0; renderSearchPalette(input.value); };
    input.onkeydown = event => {
        const count = searchPalette.matched?.length || 0;
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault();
            if (count) searchPalette.active = (searchPalette.active + (event.key === 'ArrowDown' ? 1 : count - 1)) % count;
            renderSearchPalette(input.value);
        } else if (event.key === 'Enter') {
            event.preventDefault();
            runSearchResult(searchPalette.active);
        }
    };
    dialog.onclose = () => searchPalette.returnFocus?.focus?.({preventScroll: true});
    input.focus();
}
document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !event.defaultPrevented && !event.isComposing) {
        const openDialogs = [...document.querySelectorAll('dialog[open]')];
        const top = openDialogs[openDialogs.length - 1];
        if (top && (!top.matches || top.matches(':modal'))) {
            event.preventDefault();
            if (top.dispatchEvent(new Event('cancel', {cancelable: true})) && top.open) top.close();
            return;
        }
    }
    const key = event.key.toLowerCase();
    if (!(event.metaKey || event.ctrlKey) || event.altKey || event.shiftKey) return;
    if (key === 'k') {
        event.preventDefault();
        const palette = document.getElementById('search-palette-dialog');
        if (palette?.open) palette.close();
        else if (!document.querySelector('dialog[open]')) openSearchPalette();
        return;
    }
});
document.addEventListener('DOMContentLoaded',()=>{
    enhanceDetailsAccessibility(document);
    document.addEventListener('toggle', event => {
        if (event.target?.tagName?.toLowerCase() === 'details') enhanceDetailsAccessibility(event.target);
    }, true);
    if (typeof MutationObserver === 'function' && document.body) {
        new MutationObserver(mutations => {
            for (const mutation of mutations) {
                if (mutation.type === 'attributes') enhanceDetailsAccessibility(mutation.target);
                if (mutation.type === 'childList') for (const node of mutation.addedNodes || []) {
                    if (node.nodeType !== 1) continue;
                    const tag = node.tagName;
                    if (tag === 'ARTICLE' || tag === 'TR' || tag === 'LI' || tag === 'SVG' || tag === 'SPAN' || tag === 'IMG') continue;
                    if (tag === 'DETAILS' || node.querySelector?.('details')) enhanceDetailsAccessibility(node);
                    if (node.parentElement?.tagName === 'DETAILS') enhanceDetailsAccessibility(node.parentElement);
                }
            }
        }).observe(document.body, {childList: true, subtree: true, attributes: true, attributeFilter: ['open']});
    }
    document.querySelectorAll('[data-ui-icon]').forEach(el=>el.replaceWith(wbIcon(el.dataset.uiIcon)));
    const shortcutPrefix = /mac/i.test(navigator.platform || navigator.userAgent) ? '⌘' : 'Ctrl+';
    const commandKey = document.getElementById('topbar-search-key');
    if (commandKey) commandKey.textContent = `${shortcutPrefix}K`;
});

const autoScanState={busy:false,job:null,previewId:null,plan:null,root:'',generation:0};
function addScanRoot(path, label=path) {
    const roots=document.getElementById('auto-scan-roots');
    const existing=[...roots.querySelectorAll('input')].find(input=>input.value===path);
    if(existing){existing.checked=true;existing.onchange();return;}
    const row=wbElement('label','auto-scan-root');
    const input=document.createElement('input');
    input.type='checkbox';input.value=path;input.checked=true;row.title=path;
    input.onchange=()=>{
        autoScanState.previewId=null;
        document.getElementById('auto-scan-apply').hidden=true;
        document.getElementById('auto-scan-start').hidden=false;
        document.getElementById('auto-scan-start').disabled=!roots.querySelector('input:checked');
        document.getElementById('auto-scan-manual').hidden=false;
        document.getElementById('auto-scan-results').replaceChildren();
        document.getElementById('auto-scan-status').textContent=uiText('选择扫描范围后开始分析。');
    };
    row.append(input,wbElement('span','',label));roots.append(row);
    input.onchange();
}
async function openAutoScan(){
    if(workbench.operation)return;
    const root=document.getElementById('retroarch_root').value;
    if(!root){showStatus(uiText('请先打开一个游戏库'),'error');return;}
    const generation=++autoScanState.generation;autoScanState.root=root;autoScanState.previewId=null;autoScanState.plan=null;
    document.getElementById('auto-scan-results').replaceChildren();document.getElementById('auto-scan-apply').hidden=true;document.getElementById('auto-scan-start').hidden=false;document.getElementById('auto-scan-manual').hidden=false;
    document.getElementById('auto-scan-status').textContent=uiText('选择需要扫描的存储。扫描只读取目录，确认后才生成游戏列表。');
    const roots=document.getElementById('auto-scan-roots');roots.replaceChildren();document.getElementById('auto-scan-start').disabled=true;
    showModal(document.getElementById('auto-scan-dialog'));
    try{
        const serial=root.startsWith('mtp://')?root.split('/')[2]:null;
        const sources = [];
        if (serial) {
            const data=await desktopRequest('/api/library/sources');
            if(generation!==autoScanState.generation)return;
            for(const item of data.sources.filter(s=>s.transport==='mtp'&&s.path.split('/')[2]===serial)){
                sources.push({path:item.path.split('/').slice(0,4).join('/')+'/',label:item.label||uiText('设备存储')});
            }
        } else {
            sources.push({path:root,label:workbenchText('游戏库内（含子目录）','Inside library, including subfolders')});
            const parent=root.replace(/[\\/][^\\/]+[\\/]?$/,'');
            if(parent && !/^[a-z]:$/i.test(parent) && parent!==root)
                sources.push({path:parent,label:workbenchText('同级的 ROM 和主机目录','Sibling ROM and console folders')});
            const picker=wbElement('button','btn btn-small btn-muted',workbenchText('添加游戏目录','Add ROM folder'));
            picker.type='button';
            picker.onclick=()=>openFilePicker('auto-scan-folder',true,{localOnly:true});
            roots.append(picker);
            document.getElementById('auto-scan-folder').value=root;
        }
        for(const source of sources) addScanRoot(source.path,source.label);
        if(!sources.length)throw new Error(uiText('没有可扫描的存储，请确认掌机已选择文件传输。'));
        document.getElementById('auto-scan-start').disabled=false;
    }catch(error){document.getElementById('auto-scan-status').textContent=error.message;}
}
function closeAutoScan(){if(autoScanState.busy)return;++autoScanState.generation;document.getElementById('auto-scan-dialog').close();}
async function autoScanJob(route,payload){
    if(!beginWorkbenchOperation('auto-scan'))throw new Error(uiText('请等待当前任务完成'));autoScanState.busy=true;
    document.getElementById('auto-scan-start').disabled=true;document.getElementById('auto-scan-apply').disabled=true;
    document.querySelectorAll('#auto-scan-roots input, #auto-scan-results input').forEach(input=>input.disabled=true);
    document.getElementById('auto-scan-progress-text').textContent=workbenchText('正在处理，请稍候…','Working, please wait…');
    document.getElementById('auto-scan-dialog').classList.add('scan-running');
    try{
        const started=await desktopRequest(route,payload);autoScanState.job=started.job_id;
        const result=await new Promise((resolve,reject)=>{const events=typeof openJobEventStream==='function'?openJobEventStream(started.job_id):new EventSource('/api/progress?job_id='+encodeURIComponent(started.job_id));events.onmessage=e=>{const job=JSON.parse(e.data);const progressText=document.getElementById('auto-scan-progress-text');progressText.textContent=(job.total?`${job.progress} / ${job.total} · `:'')+(job.message||workbenchText('正在分析…','Analyzing…'));if(job.status==='completed'){events.close();resolve(job.result);}else if(job.error||['failed','cancelled'].includes(job.status)){events.close();reject(new Error(job.error||uiText('任务已取消')));}};events.onerror=()=>{document.getElementById('auto-scan-progress-text').textContent=uiText('进度连接中断，正在重连；任务不会重复提交。');};});
        return {id:started.job_id,result};
    }finally{document.getElementById('auto-scan-dialog').classList.remove('scan-running');autoScanState.busy=false;autoScanState.job=null;document.getElementById('auto-scan-start').disabled=false;document.getElementById('auto-scan-apply').disabled=false;document.querySelectorAll('#auto-scan-roots input, #auto-scan-results input').forEach(input=>input.disabled=false);endWorkbenchOperation();}
}
function updateAutoScanApplyVisibility() {
    const selected = document.querySelector('#auto-scan-results input:checked:not([data-replace-target])');
    const replacements = document.querySelector('#auto-scan-results [data-replace-target]:checked');
    document.getElementById('auto-scan-apply').hidden = !(selected || replacements);
}
async function previewAutoScan(){
    const sources=[...document.querySelectorAll('#auto-scan-roots input:checked')].map(input=>input.value);
    autoScanState.previewId=null;autoScanState.plan=null;document.getElementById('auto-scan-results').replaceChildren();document.getElementById('auto-scan-apply').hidden=true;document.getElementById('auto-scan-start').hidden=false;document.getElementById('auto-scan-manual').hidden=false;
    try{
        const {id,result}=await autoScanJob('/api/content/auto-preview',{root:autoScanState.root,sources});autoScanState.previewId=id;autoScanState.plan=result;
        const rows=document.getElementById('auto-scan-results');
        const fresh=result.rows.filter(row=>row.added || row.repaired || row.core_changed);
        const resultRow=row=>{
            const article=wbElement('label','auto-scan-result');
            const input=document.createElement('input');
            input.type='checkbox';input.value=row.target;input.checked=true;input.onchange=updateAutoScanApplyVisibility;
            const details=wbElement('div','');
            const title = row.name && row.name !== row.system ? row.name + ' · ' + wbSystemName(row.system) : wbSystemName(row.system);
            details.append(wbElement('strong','',title),
                wbElement('small','',workbenchText(`新增 ${row.added} 个游戏`,`${row.added} new games`)));
            if (row.repaired) details.append(wbElement('small','',workbenchText(
                `修复 ${row.repaired} 个游戏 · 启动路径 ${row.paths} · 平台关联 ${row.databases} · 核心关联 ${row.cores}`,
                `Repair ${row.repaired} games · ${row.paths} paths · ${row.databases} platform links · ${row.cores} core links`)));
            if (row.core_changed && !row.needs_core) details.append(wbElement('small','',workbenchText('关联核心 ','Use core ') + row.core_path));
            if (row.needs_core) details.append(wbElement('small','',workbenchText('默认核心待确认，请在 RetroArch 中检查核心是否已安装。','Check the default core installation in RetroArch.')));
            else if (row.unverified_core) details.append(wbElement('small','',workbenchText('已保留 Android 核心配置，安装状态需在设备上确认。','Android core configuration kept. Verify installation on the device.')));
            if(row.suggested)details.append(wbElement('small','auto-scan-suggested',workbenchText(`建议核心：${row.core}`,`Suggested core: ${row.core}`)));
            article.append(input,details);
            return article;
        };
        for(const row of fresh)rows.append(resultRow(row));
        const paths = result.rows.flatMap(row=>row.new_paths||[]);
        const missing = (result.missing||[]).map(item=>item.playlist+' · '+item.path);
        for(const [label,items] of [[workbenchText('未收录的游戏','Unlisted games'),paths],
                [workbenchText('原列表中找不到文件的路径（保留条目）','Missing original files (entries kept)'),missing]]) {
            if (!items.length) continue;
            const section=wbElement('details','auto-scan-more');
            section.append(wbElement('summary','',label + ' · ' + items.length),wbElement('pre','scan-paths',items.join('\n')));
            rows.append(section);
        }
        const duplicates=result.rows.flatMap(row=>(row.format_duplicates||[]).map(dup=>({target:row.target,system:row.system,dup})));
        if(duplicates.length){
            const section=wbElement('details','auto-scan-more auto-scan-duplicates');section.open=true;
            section.append(wbElement('summary','',workbenchText(`发现 ${duplicates.length} 个已有其他格式的游戏（默认跳过，避免重复）`,`${duplicates.length} games already exist in another format (skipped by default)`)));
            for(const {target,dup} of duplicates){
                if(dup.replaceable){
                    const article=wbElement('label','auto-scan-result');
                    const input=document.createElement('input');
                    input.type='checkbox';input.dataset.replaceTarget=target;input.value=dup.path;input.onchange=updateAutoScanApplyVisibility;
                    const details=wbElement('div','');
                    details.append(wbElement('strong','',dup.existing_label),
                        wbElement('small','',workbenchText(`已有 ${dup.existing_format}，发现 ${dup.new_format} · 勾选以替换为 ${dup.new_format}（保留原名称与核心配置）`,`Existing ${dup.existing_format}, found ${dup.new_format} · check to replace with ${dup.new_format} (keeps original name & core config)`)));
                    article.append(input,details);section.append(article);
                }else{
                    const article=wbElement('div','auto-scan-result');const details=wbElement('div','');
                    details.append(wbElement('strong','',dup.label),
                        wbElement('small','',workbenchText(`本次扫描同目录已有 ${dup.existing_format}，已跳过 ${dup.new_format} 以避免重复`,`Same folder already has ${dup.existing_format}; skipped ${dup.new_format} to avoid duplicates`)));
                    article.append(details);section.append(article);
                }
            }
            rows.append(section);
        }
        for (const row of result.rows.filter(row => row.uncertain || (row.needs_core && !fresh.includes(row) && row.retained))) {
            const note = row.uncertain
                ? workbenchText(`${row.uncertain} 个游戏的路径待确认，保留原条目`, `${row.uncertain} paths need review. Original entries kept.`)
                : workbenchText('请在 RetroArch 中检查默认核心','Check the default core in RetroArch');
            rows.append(wbElement('p', 'auto-scan-more-note', row.name + ' · ' + note));
        }
        if (result.backups?.length) {
            const section = wbElement('details','auto-scan-more');
            section.append(wbElement('summary','',workbenchText('恢复上次扫描前的列表','Restore playlists from before the last scan')));
            for (const backup of result.backups) {
                const entry = wbElement('div','auto-scan-result');
                const button = wbElement('button','btn btn-small btn-muted',workbenchText('恢复列表','Restore playlist'));
                button.type = 'button';
                button.onclick = () => restoreScanPlaylist(backup.name);
                entry.append(wbElement('div','',backup.name + ' · ' + backup.time),button);
                section.append(entry);
            }
            rows.append(section);
        }
        if(result.unclassified.length){
            const more=wbElement('details','auto-scan-more');
            more.append(wbElement('summary','',workbenchText(`${result.unclassified.length} 项未扫描`,`${result.unclassified.length} items skipped`)));
            for(const row of result.unclassified){
                const article=wbElement('div','auto-scan-result');const details=wbElement('div','');
                const leaf=row.directory.split(/[\\/]/).filter(Boolean).pop()||row.directory;
                const reason=row.kind==='invalid' ? workbenchText('列表读取失败，保留原文件','Unreadable playlist, original kept')+' · '+row.reason
                    :row.kind==='conflict'
                    ?workbenchText('列表归属有冲突，已跳过。请手动指定主机和目标列表。','Conflicting playlists. Choose the system and playlist manually.')
                    :row.kind==='unsupported'
                    ?workbenchText(`${row.label||leaf} 没有可用的 Android RetroArch 核心，建议使用专用模拟器`,`${row.label||leaf} has no Android RetroArch core — a dedicated emulator app is needed`)
                    :row.kind==='android_path'
                    ?workbenchText('系统已识别，但无法确定掌机中的实际路径；可关闭对话框后用「手动指定目录」添加一次','System recognized, but the on-device path could not be resolved — add it once via “Choose folder manually”')
                    :workbenchText('目录名称未识别，可关闭对话框后用「手动指定目录」添加','Folder name not recognized — add it via “Choose folder manually”');
                details.append(wbElement('strong','',row.directory),wbElement('small','',reason));
                article.append(details);more.append(article);
            }
            rows.append(more);
        }
        const count = fresh.reduce((n,r)=>n+r.added,0);
        const repairs = fresh.filter(row=>row.repaired || row.core_changed).length;
        const notes = [workbenchText(`扫描完成：新增 ${count} 个游戏`, `Scan complete: ${count} new games`)];
        if (missing.length) notes.push(workbenchText('原列表失效路径 ' + missing.length, 'Missing original files ' + missing.length));
        if (repairs) notes.push(workbenchText(`${repairs} 个列表可修复`, `${repairs} playlists can be repaired`));
        if (duplicates.length) notes.push(workbenchText(`${duplicates.length} 个已有其他格式（默认跳过）`, `${duplicates.length} duplicates skipped by default`));
        if (result.unclassified.length) notes.push(workbenchText(`${result.unclassified.length} 项待确认`, `${result.unclassified.length} items need review`));
        if (fresh.length || duplicates.length) notes.push(workbenchText('请先退出 RetroArch。更新前会在本机备份原列表。', 'Close RetroArch first. Existing playlists will be backed up locally.'));
        document.getElementById('auto-scan-status').textContent = notes.join(' · ');
        document.getElementById('auto-scan-apply').textContent = workbenchText('确认更新','Apply changes');
        updateAutoScanApplyVisibility();
        document.getElementById('auto-scan-start').hidden=Boolean(fresh.length);
        document.getElementById('auto-scan-manual').hidden=Boolean(fresh.length && !result.unclassified.length && !fresh.some(row=>row.uncertain || row.needs_core));
    }catch(error){document.getElementById('auto-scan-status').textContent=error.message;}
}
async function restoreScanPlaylist(name) {
    if (autoScanState.busy || !autoScanState.previewId) return;
    if (!await desktopConfirm(workbenchText(
        `恢复 ${name} 将覆盖此列表后续的名称和路径修改。当前列表会先备份，游戏和图片文件保持不变。请先退出 RetroArch。`,
        `Restore ${name}? Later label and path edits will be replaced. The current list will be backed up. Games and images are unchanged. Close RetroArch first.`),
        workbenchText('恢复列表','Restore playlist'))) return;
    const status = document.getElementById('auto-scan-status');
    try {
        const {result} = await autoScanJob('/api/content/auto-restore',{preview_job_id:autoScanState.previewId,name});
        await refreshLibraryPlaylists([result.target]);
        status.textContent = workbenchText('已恢复列表，当前版本已备份。','Playlist restored. Previous version saved.') +
            (result.leftover ? workbenchText(' 旧文件未清除 ',' Leftover file ') + result.leftover : '');
    } catch (error) {
        status.textContent = error.message;
    } finally {
        autoScanState.previewId = null;
        document.getElementById('auto-scan-results').replaceChildren();
        document.getElementById('auto-scan-apply').hidden = true;
        document.getElementById('auto-scan-start').hidden = document.getElementById('auto-scan-manual').hidden = false;
    }
}
async function applyAutoScan(){
    const targets=[...document.querySelectorAll('#auto-scan-results input:checked:not([data-replace-target])')].map(input=>input.value);
    const replace_duplicates={};
    for(const input of document.querySelectorAll('#auto-scan-results [data-replace-target]:checked')){
        (replace_duplicates[input.dataset.replaceTarget] ||= []).push(input.value);
        if(!targets.includes(input.dataset.replaceTarget))targets.push(input.dataset.replaceTarget);
    }
    if (!targets.length && !Object.values(replace_duplicates).some(paths=>paths.length)) {
        document.getElementById('auto-scan-status').textContent = workbenchText('请选择要更新的列表。', 'Select a playlist to update.');
        return;
    }
    const complete=document.getElementById('auto-scan-complete').checked;
    try{const {result}=await autoScanJob('/api/content/auto-apply',{preview_job_id:autoScanState.previewId,targets,replace_duplicates});autoScanState.previewId=null;document.getElementById('auto-scan-apply').hidden=true;document.getElementById('auto-scan-start').hidden=false;document.getElementById('auto-scan-manual').hidden=false;
        let status=workbenchText(`已导入 ${result.added} 个游戏。原始游戏文件保持不变。`,`Imported ${result.added} games. Original game files are unchanged.`);
        if(result.repaired)status+=workbenchText(`已修复 ${result.repaired} 个游戏。`,`Repaired ${result.repaired} games.`);
        document.getElementById('auto-scan-results').replaceChildren();
        if(result.replaced>0)status+=workbenchText(`已替换 ${result.replaced} 个格式条目。如确认新版本可用，可手动删除旧格式文件释放空间。`,`Replaced ${result.replaced} format entries. If the new version works as expected, you can manually delete the old format file to free space.`);
        const cores=result.cores||[];
        if(cores.some(c=>c.status==='staged'||c.status==='present'))status+=workbenchText('推荐核心已放到掌机 Download/RetroArchAssistant-cores，在 RetroArch「安装或恢复核心」中完成安装即可。','Suggested cores are in Download/RetroArchAssistant-cores on the device — finish installing via RetroArch “Install or Restore Core”.');
        const failed=cores.filter(c=>c.status==='failed');
        if(failed.length)status+=workbenchText(`「${failed.map(c=>c.name).join('、')}」核心未能自动下载，可稍后在「手动指定目录」中下载。`,`The ${failed.map(c=>c.name).join(', ')} core(s) could not be downloaded — retry later via “Choose folder manually”.`);
        document.getElementById('auto-scan-status').textContent=status;
        await refreshLibraryPlaylists(result.playlists.map(playlist => playlist.playlist_path));
        if(complete && Object.keys(result.completion_scope||{}).length){closeAutoScan();await runAllSystemsCompletion({write_names:true,download_thumbnails:true},result.completion_scope);}
    }catch(error){autoScanState.previewId=null;document.getElementById('auto-scan-apply').hidden=true;document.getElementById('auto-scan-start').hidden=false;document.getElementById('auto-scan-manual').hidden=false;document.getElementById('auto-scan-status').textContent=error.message+workbenchText('；已完成的导入会保留，请重新扫描核对。','; completed imports are kept. Scan again to review.');}
}
document.addEventListener('DOMContentLoaded',()=>{
    document.getElementById('auto-scan-dialog').addEventListener('cancel',event=>{if(autoScanState.busy)event.preventDefault();else ++autoScanState.generation;});
    document.getElementById('library-read-dialog').addEventListener('cancel',event=>{event.preventDefault();if(!libraryRead.owner)leaveLibraryRead();});
});
if (typeof module !== 'undefined') module.exports = {workbenchGroups,wbStorageKind,workbenchOverview,loadWorkbenchOverview,libraryRead,beginLibraryRead,finishLibraryRead,buildPlaylistOverviewFromItems,syncWorkbenchOverviewPlaylist,enhanceDetailsAccessibility};

async function cancelAutoScan(){
    if(!autoScanState.job)return;
    try{await desktopRequest('/api/jobs/cancel',{job_id:autoScanState.job});document.getElementById('auto-scan-status').textContent=uiText('正在取消，已完成的结果会保留。');}
    catch(error){document.getElementById('auto-scan-status').textContent=uiText('取消请求未送达：')+error.message;}
}
