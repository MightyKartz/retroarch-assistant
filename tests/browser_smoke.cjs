/* Real Chromium UI smoke test; Node 22's WebSocket is the only CDP client. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {tmpdir} = require('node:os');
const {setTimeout: delay} = require('node:timers/promises');

const [websocketUrl, baseUrl, libraryPath, width, height, output, browsePath] = process.argv.slice(2);
const errors = [];
const portablePath = value => value?.replaceAll('\\', '/');
const pending = new Map();
const socket = new WebSocket(websocketUrl);
let sequence = 0;
let holdOverview = false;
let holdSources = true;
let heldSources = null;
let holdConfigSave = false;
let heldConfigSave = null;
let heldOverview = null;
let expectedOverviewFailure = false;
let previousLibraryCover;

function send(method, params = {}) {
    return new Promise((resolve, reject) => {
        const id = ++sequence;
        const timer = setTimeout(() => {
            pending.delete(id);
            reject(new Error(`CDP timed out: ${method}`));
        }, 30000);
        pending.set(id, {resolve, reject, timer});
        socket.send(JSON.stringify({id, method, params}));
    });
}

socket.addEventListener('message', event => {
    const message = JSON.parse(event.data);
    if (message.id) {
        const call = pending.get(message.id);
        if (!call) return; // A response can arrive after a command has timed out.
        pending.delete(message.id);
        clearTimeout(call.timer);
        if (message.error) call.reject(new Error(JSON.stringify(message.error)));
        else call.resolve(message.result);
    } else if (message.method === 'Runtime.exceptionThrown') {
        const detail = message.params.exceptionDetails;
        errors.push(detail.exception?.description || detail.text);
    } else if (message.method === 'Runtime.consoleAPICalled' && message.params.type === 'error') {
        errors.push(message.params.args.map(arg => arg.value || arg.description).join(' '));
    } else if (message.method === 'Network.responseReceived') {
        const {url, status} = message.params.response;
        if (!url.startsWith(baseUrl + '/') || status < 400) return;
        const request = new URL(url);
        if (expectedOverviewFailure && request.pathname === '/api/library/overview' && status === 503) return;
        // A queued image from the previous library may arrive after its root
        // has been removed from the preview endpoint's allowlist.
        if (status === 404 && request.pathname === '/api/thumbnail/preview'
            && portablePath(request.searchParams.get('path')) === previousLibraryCover) return;
        errors.push(`HTTP ${status}: ${url}`);
    } else if (message.method === 'Fetch.requestPaused') {
        if (message.params.request.url.includes('/api/config')) {
            if (holdConfigSave && message.params.request.method === 'POST') heldConfigSave = message.params.requestId;
            else send('Fetch.continueRequest', {requestId:message.params.requestId}).catch(error=>errors.push(error.message));
            return;
        }
        if (message.params.request.url.includes('/api/library/sources')) {
            if (holdSources) heldSources = message.params.requestId;
            else send('Fetch.continueRequest', {requestId:message.params.requestId}).catch(error=>errors.push(error.message));
            return;
        }
        if (message.params.request.url.includes('/api/library/overview')) {
            if (holdOverview) heldOverview = message.params.requestId;
            else send('Fetch.continueRequest', {requestId:message.params.requestId}).catch(error=>errors.push(error.message));
            return;
        }
        // Thumbnail availability is outside this smoke test; local APIs remain real.
        send('Fetch.fulfillRequest', {
            requestId: message.params.requestId,
            responseCode: 200,
            responseHeaders: [{name: 'Content-Type', value: 'image/png'}],
            body: 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aO6kAAAAASUVORK5CYII=',
        }).catch(error => errors.push(error.message));
    }
});
socket.addEventListener('close', () => {
    for (const call of pending.values()) {
        clearTimeout(call.timer);
        call.reject(new Error('Chrome closed the DevTools connection'));
    }
    pending.clear();
});

async function evaluate(fn, ...args) {
    const result = await send('Runtime.evaluate', {
        expression: `((portablePath) => (${fn})(...${JSON.stringify(args)}))(${portablePath})`,
        awaitPromise: true, returnByValue: true,
    });
    if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text);
    return result.result.value;
}

async function waitFor(fn, label, ...args) {
    const deadline = Date.now() + 20000;
    while (Date.now() < deadline) {
        assert.deepEqual(errors, [], 'Page errors');
        const result = await evaluate(fn, ...args);
        if (result) return result;
        await delay(100);
    }
    throw new Error(`Timed out waiting for ${label}`);
}

function visible(selector) {
    const element = document.querySelector(selector);
    if (!element) return false;
    const rect = element.getBoundingClientRect();
    const style = getComputedStyle(element);
    return rect.width > 0 && rect.height > 0 && style.visibility === 'visible' && style.display !== 'none';
}

async function click(selector) {
    console.log('Click:', selector);
    await waitFor(visible, `visible ${selector}`, selector);
    await waitFor(selector => !document.querySelector(selector).disabled, `enabled ${selector}`, selector);
    const point = await waitFor(async selector => {
        document.querySelector(selector)?.scrollIntoView({block: 'center', behavior: 'instant'});
        // Match a real pointer: let the scrolled layout paint before hit testing.
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        // A read response may have rendered a new control during those frames.
        const element = document.querySelector(selector);
        if (!element || element.disabled) return null;
        const first = element.getBoundingClientRect();
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        const again = document.querySelector(selector);
        if (!again || again.disabled) return null;
        const rect = again.getBoundingClientRect();
        if (first.x !== rect.x || first.y !== rect.y || first.width !== rect.width || first.height !== rect.height) return null;
        const x = rect.left + rect.width / 2, y = rect.top + rect.height / 2;
        if (!again.contains(document.elementFromPoint(x, y))) return null;
        return {x, y};
    }, `unobscured painted control ${selector}`, selector);
    await send('Input.dispatchMouseEvent', {type: 'mouseMoved', ...point});
    await send('Input.dispatchMouseEvent', {type: 'mousePressed', button: 'left', clickCount: 1, ...point});
    await send('Input.dispatchMouseEvent', {type: 'mouseReleased', button: 'left', clickCount: 1, ...point});
}

async function screenshot(name) {
    console.log('Screenshot:', name);
    await delay(200); // Let theme transitions settle before capturing visual evidence.
    const {data} = await send('Page.captureScreenshot', {format: 'png'});
    fs.writeFileSync(path.join(output, name + '.png'), Buffer.from(data, 'base64'));
    if (name !== 'failure') assert.deepEqual(await evaluate(() => [...document.querySelectorAll('.dialog-icon-button')].filter(button => button.checkVisibility() && (!button.querySelector('svg use') || !button.getAttribute('aria-label') || !button.title)).map(button => button.id || button.outerHTML)), [], 'Visible icon actions retain their SVG, name and tooltip');
}

async function main() {
    await new Promise((resolve, reject) => {
        socket.addEventListener('open', resolve, {once: true});
        socket.addEventListener('error', () => reject(new Error('Cannot connect to Chrome')), {once: true});
    });
    await send('Runtime.enable');
    await send('Page.enable');
    await send('Network.enable');
    await send('Fetch.enable', {patterns: [{urlPattern: 'https://thumbnails.libretro.com/*'}, {urlPattern: '*api/library/overview*'}, {urlPattern: '*api/library/sources*'}, {urlPattern: '*api/config*'}]});
    await send('Emulation.setDeviceMetricsOverride', {width: Number(width), height: Number(height), deviceScaleFactor: 1, mobile: false});
    await send('Page.navigate', {url: baseUrl});
    await waitFor(() => document.readyState === 'complete' && !document.querySelector('#library-onboarding').hidden && !document.querySelector('#library-read-dialog').open, 'home is visible while device discovery is pending');
    await screenshot('00-home-discovery');
    assert.ok(heldSources, 'Device discovery is still pending while home is visible');
    holdSources = false;
    await send('Fetch.continueRequest', {requestId:heldSources});
    await waitFor(() => document.readyState === 'complete'
        && document.querySelector('#library-onboarding')?.getAttribute('aria-busy') === 'false', 'home discovery');
    assert.equal(await evaluate(() => document.querySelector('#home-manual-open, #home-scan-open')), null);
    assert.equal(await evaluate(visible, '.sidebar'), false);
    assert.equal(await evaluate(visible, '#preview-area'), false);
    const expectedUsbOnlyText = process.platform === 'win32' ? '点开 USB 通知，选择「文件传输」' : process.platform === 'darwin' ? '解锁掌机并选择 USB 文件传输' : '开启「USB 调试」并授权此电脑';
    assert.equal(await evaluate(expected => document.querySelector('#home-devices [data-status="usb_only"]')?.textContent.includes(expected), expectedUsbOnlyText), true);
    assert.equal(await evaluate(() => document.querySelector('#home-devices [data-status="usb_only"] button')), null);
    assert.equal(await evaluate(()=>document.title),'RetroArch 助手');
    assert.equal(await evaluate(()=>document.getElementById('scan-default-btn').textContent.trim()),'');
    assert.equal(await evaluate(()=>document.getElementById('scan-default-btn').getAttribute('aria-label')),'重新检测');
    assert.equal(await evaluate(()=>document.getElementById('home-library-folder')),null);
    assert.equal(await evaluate(()=>document.querySelector('#home-recent, #home-recent-title')),null);
    assert.deepEqual(await evaluate(()=>[...document.querySelectorAll('.home-choices button')].map(b=>b.id)),['home-pc','home-sd']);
    assert.equal(await evaluate(()=>document.querySelector('#home-title').textContent),'打开游戏库');
    assert.equal(await evaluate(()=>document.querySelector('#topbar-device-name').textContent),'打开游戏库');
    await screenshot('01-home');
    assert.equal(await evaluate(()=>document.querySelector('.workbench-nav, #workbench-task')),null);
    assert.equal(await evaluate(()=>document.querySelector('#task-center-button,#task-popover,[data-desktop-view="tasks"]')),null);
    assert.equal(await evaluate(() => document.querySelector('#usb-debug-help, #home-local-open')), null);
    await click('#settings-button');
    assert.equal(await evaluate(() => document.querySelectorAll('dialog[open]').length), 1);
    assert.equal(await evaluate(() => document.querySelectorAll('[data-desktop-view],#data-source-settings').length), 0);
    assert.equal(await evaluate(visible, '#path-settings'), false);
    assert.equal(await evaluate(() => [...document.querySelectorAll('#desktop-dialog button')].filter(button => button.checkVisibility()).every(button => button.querySelector('svg') && button.getAttribute('aria-label'))), true);
    await waitFor(visible,'preferences settings','#preference-settings');
    assert.equal(await evaluate(() => document.activeElement.id), 'desktop-title', 'Opening settings focuses the heading instead of an action');
    await click('#preference-language input[value="en"]');
    assert.equal(await evaluate(()=>document.title),'RetroArch Assistant');
    assert.equal(await evaluate(()=>document.getElementById('desktop-close').getAttribute('aria-label')),'Close');
    assert.equal(await evaluate(()=>localStorage.getItem('plcn-ui-language')),'en');
    await click('#preference-language input[value="zh"]');
    await click('#preference-theme input[value="system"]');
    await send('Emulation.setEmulatedMedia', {features:[{name:'prefers-color-scheme',value:'dark'}]});
    await waitFor(()=>document.body.dataset.theme==='dark','system theme changes while preferences are open');
    await screenshot('01-preferences-dark');
    await click('#preference-theme input[value="light"]');
    assert.equal(await evaluate(()=>document.body.dataset.theme),'light');
    assert.equal(await evaluate(()=>localStorage.getItem('plcn-theme')),'light');
    await send('Emulation.setEmulatedMedia', {features:[]});
    await screenshot('01-preferences');
    await click('#preference-theme input[value="dark"]');
    assert.equal(await evaluate(() => document.body.dataset.theme), 'dark');
    assert.equal(await evaluate(() => localStorage.getItem('plcn-theme')), 'dark');
    assert.equal(await evaluate(() => document.getElementById('preference-style')), null);
    await click('#preference-theme input[value="light"]');
    assert.equal(await evaluate(() => document.body.dataset.theme), 'light');
    assert.equal(await evaluate(() => localStorage.getItem('plcn-theme')), 'light');
    assert.equal(await evaluate(() => document.body.dataset.style), 'default');
    assert.equal(await evaluate(() => [...document.querySelectorAll('#preference-settings .preference-row')].every(row => {
        const label = row.firstElementChild.getBoundingClientRect();
        const control = row.lastElementChild.getBoundingClientRect();
        return Math.abs((label.top + label.bottom) / 2 - (control.top + control.bottom) / 2) < 2
            && control.left > label.right && control.right <= row.getBoundingClientRect().right + 1;
    })), true, 'Preference labels and controls share a row without overlap');
    assert.equal(await evaluate(() => {
        const probe = document.createElement('div');
        document.body.appendChild(probe);
        try {
            const dialogColor = getComputedStyle(document.querySelector('#desktop-dialog')).backgroundColor;
            const sidebarColor = getComputedStyle(document.querySelector('.sidebar')).backgroundColor;
            probe.style.background = 'var(--surface)';
            const surfaceColor = getComputedStyle(probe).backgroundColor;
            probe.style.background = 'var(--bg-rail)';
            const railColor = getComputedStyle(probe).backgroundColor;
            return dialogColor === surfaceColor && sidebarColor === railColor;
        } finally {
            probe.remove();
        }
    }), true, 'Dialog uses the surface layer and the sidebar uses the rail layer');
    await click('#desktop-close');

    await click('#settings-button');
    assert.equal(await evaluate(visible, '#settings-local-open'),true);
    assert.equal(await evaluate(() => document.querySelector('.topbar .mode-switch')), null);
    await waitFor(()=>!workbenchOverview.loading,'preceding task refresh');
    holdOverview = true;
    await click('#settings-local-open');
    for(let attempt=0;!heldOverview&&attempt<150;attempt++)await delay(100);
    assert.ok(heldOverview,'overview request held for loading verification');
    assert.equal(await evaluate(()=>document.querySelector('#library-read-dialog').open),true);
    assert.equal(await evaluate(()=>document.querySelector('.app-shell').getAttribute('aria-busy')),'true');
    await screenshot('01-library-loading');
    await evaluate(()=>toggleTheme());
    await screenshot('01-library-loading-dark');
    await evaluate(()=>toggleTheme());
    expectedOverviewFailure=true;
    await send('Fetch.fulfillRequest',{requestId:heldOverview,responseCode:503,responseHeaders:[{name:'Content-Type',value:'application/json'}],body:Buffer.from(JSON.stringify({error:'验收模拟：设备暂时离线'})).toString('base64')});
    heldOverview=null;holdOverview=false;
    await waitFor(visible,'read failure retry action','#library-read-retry');
    assert.equal(await evaluate(()=>document.activeElement.id),'library-read-retry');
    await screenshot('01-library-read-failure');
    await click('#library-read-retry');
    await waitFor(()=>!document.querySelector('#library-read-dialog').open,'read retry closes overlay');
    const cardCount=await evaluate(()=>document.querySelectorAll('.workbench-cards > button').length);
    assert.equal(await evaluate(()=>document.querySelectorAll('.platform-locations').length),0);
    assert.equal(await evaluate(()=>document.querySelector('.overview-subtitle')),null);
    assert.equal(await evaluate(()=>document.querySelector('#automatic-scan-button')),null);
    assert.equal(await evaluate(()=>document.querySelector('.completion-entry').hidden),true);
    await waitFor(()=>document.querySelector('#overview-status'),'artwork status bar after overview load');
    assert.equal(await evaluate(()=>document.querySelectorAll('.telemetry-meter > span').length > 0),true);
    assert.match(await evaluate(()=>document.querySelector('.overview-status-text').textContent),/^\d+ 个游戏缺少封面 · 1 个游戏尚未使用中文名$/);
    assert.match(await evaluate(()=>document.querySelector('#overview-complete-button').title),/^一键补全 · \d+ 项$/);
    assert.match(await evaluate(()=>document.querySelector('#overview-complete-button').getAttribute('aria-label')),/^一键补全 · \d+ 项$/);
    assert.ok(await evaluate(()=>document.querySelector('#overview-complete-button svg')));
    assert.deepEqual(await evaluate(()=>Array.from(document.querySelectorAll('.platform-heading strong'),el=>el.textContent).sort()),['Game Boy Advance','Super Nintendo Entertainment System']);
    assert.equal(await evaluate(()=>Array.from(document.querySelectorAll('.platform-fan')).every(fan=>fan.children.length===1)),true);
    await click('#library-all-systems');

    const rectOf = sel => evaluate(s => {
        const r = document.querySelector(s).getBoundingClientRect();
        return {x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height)};
    }, sel);
    const rectsBefore = {
        topbar: await rectOf('.topbar'),
        panelHeader: await rectOf('.panel-header'),
        previewButton: await rectOf('#preview-button'),
    };
    holdOverview=true;
    await evaluate(()=>refreshWorkbenchOverview());
    for(let attempt=0;!heldOverview&&attempt<150;attempt++)await delay(100);
    assert.ok(heldOverview,'refresh request held');
    assert.equal(await evaluate(()=>document.querySelector('#library-read-dialog').open),false);
    assert.equal(await evaluate(visible,'#library-read-banner'),true);
    assert.deepEqual({
        topbar: await rectOf('.topbar'),
        panelHeader: await rectOf('.panel-header'),
        previewButton: await rectOf('#preview-button'),
    }, rectsBefore, 'refresh banner must not shift layout');
    assert.equal(await evaluate(()=>document.querySelectorAll('.workbench-cards > button').length),cardCount);
    await screenshot('01-library-refresh');
    holdOverview=false;await send('Fetch.continueRequest',{requestId:heldOverview});heldOverview=null;
    await waitFor(()=>document.querySelector('#library-read-banner').hidden,'refresh done');
    holdOverview=true;
    await evaluate(()=>{beginWorkbenchOperation('scan');refreshWorkbenchOverview();});
    await delay(1000);
    assert.equal(heldOverview,null,'overview must not be read while an operation is writing');
    await evaluate(()=>endWorkbenchOperation());
    for(let attempt=0;!heldOverview&&attempt<150;attempt++)await delay(100);
    assert.ok(heldOverview,'deferred overview read starts once the operation ends');
    holdOverview=false;await send('Fetch.continueRequest',{requestId:heldOverview});heldOverview=null;
    await waitFor(()=>!workbenchOverview.loading&&document.querySelector('#library-read-banner').hidden,'deferred refresh done');
    await waitFor(() => document.querySelectorAll('.playlist-system-tab').length === 3
        && !document.querySelector('#library-all-systems').disabled
        && document.querySelector('#overview-complete-button')?.disabled === false, 'all-systems row and scan completion');
    assert.equal(await evaluate(() => document.querySelector('#library-all-systems').getAttribute('aria-pressed')), 'true');
    assert.deepEqual(await evaluate(()=>Array.from(document.querySelectorAll('.playlist-system-tab .system-display-name'),el=>el.textContent)),['全部主机','GBA','SNES']);
    assert.equal(await evaluate(()=>document.querySelector('#library-all-systems .system-game-count').textContent),String(cardCount));
    assert.equal(await evaluate(()=>Array.from(document.querySelectorAll('.playlist-system-tab')).every(row=>row.firstElementChild.tagName.toLowerCase()==='svg'&&row.children.length===3)),true);
    await click('#settings-button');
    await waitFor(visible,'preferences from topbar','#preference-settings');
    await click('#desktop-close');
    await click('#workbench-device');
    await waitFor(visible,'detected library settings','#path-settings');
    assert.equal(await evaluate(visible,'#artwork-directory-settings'),false);
    await click('#desktop-close');

    await waitFor(()=>!document.querySelector('#desktop-dialog').open,'directory settings closed');
    await evaluate(()=>openOperationHistory('completion'));
    await waitFor(()=>document.querySelector('#desktop-content [data-job-id] details'),'completion history from library');
    await click('#desktop-content [data-job-id] details > summary');
    await waitFor(()=>document.querySelector('#desktop-content details[open]')?.textContent.includes('测试图片网络失败'),'failed image details');
    assert.equal(await evaluate(() => document.querySelector('#desktop-dialog .desktop-toolbar')),null);
    assert.equal(await evaluate(()=>document.querySelector('#desktop-content [data-chd-operation],[data-rom-storage-operation]')),null);
    await click('#desktop-content [data-job-id] > button');
    await waitFor(()=>document.querySelectorAll('#desktop-content [data-job-id]').length===2
        && !workbench.operation,'artwork retry without editing any playlists');
    await screenshot('01-completion-history');
    await click('#desktop-close');

    await click('#topbar-search');
    await waitFor(() => document.getElementById('search-palette-dialog')?.open, 'search palette opens');
    assert.equal(await evaluate(() => document.activeElement?.id), 'search-palette-input');
    await evaluate(() => { const input = document.getElementById('search-palette-input'); input.value = 'Shadowrun'; input.dispatchEvent(new Event('input')); });
    await waitFor(() => document.querySelector('#search-palette-list .palette-item'), 'game result listed');
    await evaluate(() => {
        const request = window.desktopRequest;
        window.desktopRequest = (route, ...args) => {
            if (route !== '/api/games/details') return request(route, ...args);
            window.desktopRequest = request;
            const response = request(route, ...args);
            return new Promise(resolve => { window.releaseSearchDetails = () => resolve(response); });
        };
        document.querySelector('#search-palette-input').dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
    });
    await waitFor(() => gameLibrary.activeIndex !== null && Boolean(window.releaseSearchDetails), 'search result opened game inspector');
    await screenshot('01-search-palette-game');
    await evaluate(() => { closeGameDetails(); window.releaseSearchDetails(); });
    await waitFor(() => gameLibrary.activeIndex === null && gameInspectorDetailsCache.size > 0, 'closed search details cached');
    await evaluate(() => selectAllLibrarySystems());

    assert.equal(await evaluate(() => document.querySelector('#overview-complete-button').disabled), false);
    assert.equal(await evaluate(() => document.querySelector('#preview-button').disabled), false);
    assert.equal(await evaluate(visible, '#game-library'), false);
    assert.equal(await evaluate(() => document.querySelector('#workspace-title').textContent), '游戏库');
    const gbaCard = '.overview-system-card[data-system="Nintendo - Game Boy Advance"]';
    const originalCovers = await evaluate(() => {
        const {covers} = workbenchOverview.data.playlists
            .find(playlist => playlist.system === 'Nintendo - Game Boy Advance').locations.local;
        const makeCover = (width, height, color, label) => {
            const canvas = document.createElement('canvas');
            canvas.width = width;
            canvas.height = height;
            const context = canvas.getContext('2d');
            context.fillStyle = color;
            context.fillRect(0, 0, width, height);
            return {url: canvas.toDataURL(), label};
        };
        return covers.splice(0, covers.length,
            makeCover(48, 30, '#2461a6', 'First landscape'),
            makeCover(30, 48, '#b7562a', 'Portrait outlier'),
            {url: 'data:image/png,broken', label: 'Unreadable cover'},
            makeCover(48, 30, '#749268', 'Middle landscape'),
            makeCover(48, 30, '#c79a45', 'Last landscape'),
        );
    });
    await evaluate(()=>renderWorkbenchOverview(true));
    await waitFor(selector=>document.querySelectorAll(selector+' .platform-fan img').length===3,
        'three landscape covers selected from five candidates', gbaCard);
    const fan = await evaluate(selector => {
        const card = document.querySelector(selector);
        const art = card.querySelector('.platform-art');
        renderWorkbenchOverview(true);
        const currentArt = document.querySelector(selector +' .platform-art');
        const covers = [...currentArt.querySelectorAll('.platform-cover')];
        return {
            titles: covers.map(slot=>slot.title),
            ratios: covers.map(slot=>slot.offsetWidth / slot.offsetHeight),
            front: getComputedStyle(covers[1]).zIndex,
            reused: art===currentArt,
        };
    }, gbaCard);
    assert.deepEqual(fan.titles, ['First landscape', 'Middle landscape', 'Last landscape']);
    assert.ok(fan.ratios.every(ratio=>Math.abs(ratio-1.6)<0.03));
    assert.equal(fan.front,'1');
    assert.equal(fan.reused,true);

    await send('Emulation.setDeviceMetricsOverride', {width:390,height:530,deviceScaleFactor:1,mobile:false});
    await send('Emulation.setEmulatedMedia', {features:[{name:'prefers-reduced-motion',value:'reduce'}]});
    assert.ok(await evaluate(selector=>{
        const card = document.querySelector(selector);
        const bounds = card.getBoundingClientRect();
        return [...card.querySelectorAll('.platform-cover')].every(slot=>{
            const rect = slot.getBoundingClientRect();
            return rect.left>=bounds.left && rect.right<=bounds.right &&
                getComputedStyle(slot).transitionDuration==='0s';
        });
    }, gbaCard));
    await screenshot('01-cover-fan-narrow');
    await send('Emulation.setEmulatedMedia', {features:[]});
    await send('Emulation.setDeviceMetricsOverride', {width:Number(width),height:Number(height),deviceScaleFactor:1,mobile:false});
    await evaluate(covers => {
        const location = workbenchOverview.data.playlists
            .find(playlist => playlist.system === 'Nintendo - Game Boy Advance').locations.local;
        location.covers = covers;
        renderWorkbenchOverview(true);
    }, originalCovers);
    assert.equal(await evaluate(()=>document.querySelector('#overview-scan-entry').getAttribute('aria-label')),'扫描新增游戏');
    await screenshot('01-system-covers');

    assert.equal(await evaluate(()=>document.querySelector('[aria-label="搜索主机"]')),null);
    const selectedCard = '#library-overview .overview-system-card[data-system="Nintendo - Super Nintendo Entertainment System"]';
    await send('Emulation.setDeviceMetricsOverride', {width:390,height:400,deviceScaleFactor:1,mobile:false});
    const overviewScrollTop = await evaluate(()=>{
        const panel = document.querySelector('.main-panel');
        panel.scrollTop = 90;
        return panel.scrollTop;
    });
    assert.ok(overviewScrollTop>0);
    await evaluate(selector=>document.querySelector(selector).click(),selectedCard);
    assert.equal(await evaluate(()=>document.querySelector('.main-panel').scrollTop),0);
    await click('#back-to-systems');
    assert.equal(await evaluate(()=>document.querySelector('.main-panel').scrollTop),overviewScrollTop);
    assert.equal(await evaluate(selector=>document.activeElement.matches(selector),selectedCard),true);
    await screenshot('01-system-covers-narrow');
    await send('Emulation.setDeviceMetricsOverride', {width:Number(width),height:Number(height),deviceScaleFactor:1,mobile:false});

    await click('.playlist-system-tab[aria-label="Nintendo - Game Boy Advance"]');
    await waitFor(()=>gameLibrary.data?.items.length===1,'GBA cover grid');
    const wideFrame = await evaluate(async () => {
        const grid = document.getElementById('game-library-grid');
        const entry = gameLibrary.data.items[0];
        const canvas = document.createElement('canvas');
        canvas.width = 512;
        canvas.height = 321;
        const imageURL = entry.image_url;
        entry.image_url = canvas.toDataURL();
        renderGameLibrary();
        const image = grid.querySelector('.game-card-art img');
        image.loading = 'eager';
        await image.decode();
        const {width, height} = image.parentElement.getBoundingClientRect();
        const fit = getComputedStyle(image).objectFit;
        entry.image_url = imageURL;
        renderGameLibrary();
        setGameLibraryFilter('missing');
        const card = grid.querySelector('.game-card-art').getBoundingClientRect();
        setGameLibraryFilter('all');
        return {frame: width / height, fit, filteredFrame: card.width / card.height};
    });
    assert.ok(Math.abs(wideFrame.frame-1.6)<0.01);
    assert.equal(wideFrame.fit,'contain');
    assert.equal(wideFrame.filteredFrame,wideFrame.frame);

    const system = '.playlist-system-tab[aria-label="Nintendo - Super Nintendo Entertainment System"]';
    await click(system);
    await waitFor(() => document.querySelector('#workspace-title')?.textContent.includes('SNES')
        && document.querySelector('#game-library-grid')?.textContent.includes('Shadowrun (USA)'), 'selected SNES games');
    assert.equal(await evaluate(selector => document.querySelector(selector).getAttribute('aria-pressed'), system), 'true');
    assert.equal(await evaluate(visible, '#game-library'), true);
    assert.equal(await evaluate(visible, '#library-onboarding'), false);
    assert.equal(await evaluate(visible, '#preview-area'), false);
    assert.equal(await evaluate(visible, '#image-directory-notice'), false);
    assert.equal(await evaluate(() => document.querySelector('#game-library-filter-problem').textContent), '需检查 0');
    assert.ok(await evaluate(() => document.querySelector('#game-library-grid .game-card-art').textContent.includes('缺封面')));
    assert.equal(await evaluate(() => document.querySelectorAll('#game-library-rows tr').length), 0);
    assert.equal(await evaluate(visible, '#game-library-grid'), true);
    assert.ok(await evaluate(()=>{
        const card = document.querySelector('#game-library-grid .game-card-art').getBoundingClientRect();
        return Math.abs(card.width / card.height - 2/3)<0.01;
    }));
    assert.equal(await evaluate(()=>document.querySelectorAll('#game-library-grid .game-cover-card').length),1);
    assert.equal(await evaluate(()=>{
        const art = document.querySelector('#game-library-grid .game-card-art').cloneNode(true);
        art.querySelector('.game-card-ext')?.remove();
        return art.textContent;
    }),'缺封面');
    assert.equal(await evaluate(()=>document.querySelector('#game-library-grid .game-card-ext').textContent),'SFC');
    assert.equal(await evaluate(()=>document.querySelector('#game-library-grid .game-card-ext').getAttribute('aria-hidden')),'true');
    assert.equal(await evaluate(()=>document.querySelector('#workspace-title .workspace-count').textContent),'1 个游戏');
    assert.equal(await evaluate(()=>document.querySelector('#workspace-title').textContent),'SNES 1 个游戏');
    assert.equal(await evaluate(()=>document.querySelector('#game-library-grid .game-card-open').getAttribute('aria-pressed')),null);
    assert.equal(await evaluate(()=>document.querySelector('#game-library-grid .game-card-select').type),'checkbox');
    assert.equal(await evaluate(() => document.querySelector('.completion-entry').hidden), true);
    assert.equal(await evaluate(() => document.querySelector('#game-selection-toolbar').hidden), false);
    assert.equal(await evaluate(() => document.querySelector('#game-selection-toolbar').classList.contains('has-status')), true);
    assert.equal(await evaluate(() => document.querySelector('#game-selection-toolbar .overview-status-text').textContent), '1 款游戏缺少封面');
    assert.equal(await evaluate(() => document.querySelector('#games-complete-button').getAttribute('aria-label')), '补全当前列表');
    assert.equal(await evaluate(() => document.querySelector('#games-complete-button').disabled), false);
    assert.equal(await evaluate(() => document.querySelector('#game-library-filter-missing').textContent), '缺封面 1');
    assert.equal(await evaluate(() => document.querySelector('#game-library-search')), null);
    assert.equal(await evaluate(() => document.querySelector('#workspace-title').title), '');
    assert.equal(await evaluate(() => document.querySelector('#game-library-note')), null);
    assert.equal(await evaluate(() => document.querySelector('#games-status')), null);
    await screenshot('02-games');
    await send('Emulation.setDeviceMetricsOverride', {width:390,height:460,deviceScaleFactor:1,mobile:false});
    await send('Emulation.setEmulatedMedia', {features:[{name:'prefers-reduced-motion',value:'reduce'}]});
    await waitFor(()=>!gameLibrary.loading && !workbench.operation && gameLibrary.key===JSON.stringify(gameLibraryInput()),
        'selected library ready before opening narrow details');
    const gameScrollTop = await evaluate(()=>{
        setGameLibraryFilter('missing');
        const panel = document.querySelector('.main-panel');
        panel.scrollTop = 115;
        const previousTop = panel.scrollTop;
        document.querySelector('.game-card-open').click();
        return previousTop;
    });
    assert.ok(gameScrollTop>0);
    await waitFor(()=>Boolean(gameInspector.details),'narrow game details');
    assert.equal(await evaluate(visible,'.game-library-main'),false);
    assert.equal(await evaluate(()=>document.querySelector('.main-panel').scrollTop),0);
    assert.equal(await evaluate(()=>getComputedStyle(document.getElementById('game-inspector')).animationName),'none');
    assert.equal(await evaluate(()=>document.getElementById('inspector-close').textContent),'');
    assert.equal(await evaluate(()=>document.getElementById('inspector-close').getAttribute('aria-label')),'返回 SNES 游戏列表');
    assert.equal(await evaluate(()=>document.getElementById('inspector-artwork').getAttribute('aria-label')),'添加封面');
    await screenshot('02-game-details-narrow');
    await click('#inspector-close');
    assert.equal(await evaluate(()=>document.querySelector('.main-panel').scrollTop),gameScrollTop);
    assert.equal(await evaluate(()=>gameLibrary.filter),'missing');
    assert.equal(await evaluate(()=>document.activeElement.matches('.game-card-open')),true);
    await send('Emulation.setDeviceMetricsOverride', {width:Number(width),height:Number(height),deviceScaleFactor:1,mobile:false});
    await send('Emulation.setEmulatedMedia', {features:[]});

    await click('#game-library-grid .game-card-open');
    await waitFor(()=>gameInspector.details,'inspector metadata loaded');
    assert.equal(await evaluate(visible,'.game-library-main'),false);
    const detailFields = await evaluate(()=>Array.from(document.querySelectorAll('.inspector-info > dl dt'),node=>node.textContent));
    for (const label of ['文件名称','英文名称','中文名称','主机平台','当前核心','建议核心','游戏占用','启动路径']) assert.ok(detailFields.includes(label), label);
    assert.equal(await evaluate(visible,'#game-inspector'),true);
    assert.equal(await evaluate(()=>document.querySelectorAll('dialog[open]').length),0);
    assert.equal(await evaluate(()=>document.querySelector('#inspector-more')),null);
    assert.equal(await evaluate(()=>document.querySelector('#inspector-remove')),null);
    assert.ok(await evaluate(()=>document.querySelector('#inspector-locate-file')));
    const coreDisplay = await evaluate(()=>{
        const original = gameInspector.details;
        const value = label => Array.from(document.querySelectorAll('.inspector-pair'))
            .find(row => row.querySelector('dt')?.textContent === label)?.querySelector('dd')?.textContent;
        gameInspector.details = {...original, core_name:'Snes9x', core_path:'DETECT', core_source:'playlist_default', recommended_core:''};
        renderGameInspector();
        const inherited = value('当前核心');
        gameInspector.details = {...gameInspector.details, core_source:'item'};
        renderGameInspector();
        const explicit = value('当前核心');
        gameInspector.details = {...original, file_status:'unmapped', file_path:null, file_directory:null};
        renderGameInspector();
        const mappingHelp = Boolean(document.querySelector('.inspector-path-help'))
            && document.querySelector('.inspector-path-help').textContent.includes('什么是路径映射？');
        gameInspector.details = original;
        renderGameInspector();
        return {inherited, explicit, mappingHelp};
    });
    assert.equal(coreDisplay.inherited,'Snes9x（列表默认）');
    assert.equal(coreDisplay.explicit,'Snes9x');
    assert.equal(coreDisplay.mappingHelp,true);
    await screenshot('02-game-inspector');
    await click('#inspector-artwork');
    await waitFor(()=>document.querySelector('#game-inspector #artwork-dialog')?.open,'docked artwork editor');
    assert.equal(await evaluate(()=>document.querySelector('#artwork-dialog').matches(':modal')),false);
    await waitFor(()=>document.querySelectorAll('#artwork-results .artwork-option').length>0,'docked artwork candidates');
    await click('#artwork-results .artwork-option');
    await waitFor(()=>!document.querySelector('#artwork-confirm').disabled,'docked comparison');
    await evaluate(()=>renderGameInspector());
    assert.equal(await evaluate(()=>Boolean(artworkDialogState.candidate)),true);
    await screenshot('02-inline-artwork-comparison');
    await evaluate(()=>{document.querySelector('#game-inspector').scrollTop=0;});
    await screenshot('02-inline-artwork');
    assert.equal(await evaluate(()=>document.querySelector('#game-inspector').scrollWidth<=document.querySelector('#game-inspector').clientWidth),true);
    await evaluate(()=>inspectGame(0));
    assert.equal(await evaluate(()=>artworkDialogState),null);
    assert.equal(await evaluate(()=>workbench.operation),null);
    assert.equal(await evaluate(()=>document.querySelector('#artwork-dialog').open),false);

    await click('#inspector-confirm-name');
    await waitFor(()=>gameLibrary.data?.items[0]?.name_confirmed===true,'name confirmation read back');
    await waitFor(()=>document.querySelector('#inspector-confirm-name')?.getAttribute('aria-pressed')==='true','confirmed name projected in inspector');
    await click('#inspector-confirm-name');
    await waitFor(()=>gameLibrary.data?.items[0]?.name_confirmed===false,'name confirmation revoked');
    await waitFor(()=>!document.querySelector('#inspector-confirm-name')?.disabled,'confirmation button enabled');
    await click('#inspector-confirm-name');
    await waitFor(()=>gameLibrary.data?.items[0]?.name_confirmed===true,'name confirmation restored');
    await waitFor(()=>!document.querySelector('#inspector-edit-name')?.disabled,'name editor enabled');
    await click('#inspector-edit-name');
    await evaluate(()=>{const input=document.querySelector('#inspector-name');input.value='My Shadowrun';input.dispatchEvent(new Event('input',{bubbles:true}));});
    assert.equal(await evaluate(()=>document.querySelector('#inspector-preview-name')),null);
    await click('#inspector-save');
    await waitFor(()=>gameLibrary.data?.items[0]?.label==='My Shadowrun','name saved in playlist');
    await waitFor(()=>gameLibrary.activeIndex===0&&Boolean(gameInspector.details),'inspector retained after name edit');
    assert.equal(await evaluate(()=>gameLibrary.data.items[0].name_confirmed),false);
    assert.equal(await evaluate(()=>gameLibrary.filter),'missing');
    await click('#inspector-close');
    await click('#game-view-list');
    assert.ok(await evaluate(visible, '#game-library-table'));
    assert.deepEqual(await evaluate(() => Array.from(document.querySelectorAll('#game-library-table th'), th => th.textContent)), ['', '封面', '游戏名称']);
    assert.deepEqual(await evaluate(() => Array.from(document.querySelector('#game-library-rows tr').cells, td => td.textContent)), ['', '', 'My Shadowrun']);
    assert.equal(await evaluate(() => document.querySelectorAll('#game-library-rows :is(button, input, summary)').length), 2);
    await screenshot('02-compact-game-list');
    await click('#game-library-rows [data-game-details="0"]');
    await waitFor(visible, 'game details opened from list', '#game-inspector');
    await click('#inspector-close');
    assert.equal(await evaluate(() => document.activeElement.dataset.gameDetails), '0');

    await evaluate(()=>toggleTheme());
    await evaluate(()=>toggleUILanguage());
    assert.equal(await evaluate(() => document.querySelector('#image-directory-message').textContent.startsWith('Choose an artwork folder')), true);
    assert.equal(await evaluate(() => document.querySelector('#preview-button').textContent), 'Complete names & artwork');
    assert.equal(await evaluate(() => document.querySelector('#completion-entry-note').textContent), 'Match Chinese names and artwork automatically; preview before applying.');
    assert.deepEqual(await evaluate(()=>Array.from(document.querySelectorAll('#storage-scope button'),button=>button.textContent)),['All storage','Internal','SD card']);
    assert.equal(await evaluate(()=>document.querySelector('.library-browser-header h2').textContent),'Systems');
    assert.doesNotMatch(await evaluate(()=>document.querySelector('.library-browser').innerText),/\p{Script=Han}/u);
    await click('#back-to-systems');
    await click('#overview-scan-entry');
    await waitFor(()=>document.querySelector('#auto-scan-dialog').open,'scan entry from add-games workspace');
    assert.equal(await evaluate(()=>document.activeElement.id),'auto-scan-title');
    await waitFor(()=>!document.querySelector('#auto-scan-start').disabled,'English scan storage loaded');
    assert.doesNotMatch(await evaluate(()=>document.querySelector('#auto-scan-dialog').innerText),/\p{Script=Han}/u);
    await click('#auto-scan-start');
    await waitFor(()=>document.querySelector('#auto-scan-status').textContent.startsWith('Scan complete:'),'English scan summary');
    await screenshot('02-english-auto-scan');
    await click('#auto-scan-dialog header > button');
    // Import through the native-picker boundary, then remove via the batch
    // toolbar. ROM copies remain on disk.
    await click('#overview-files-entry');
    await waitFor(()=>!document.querySelector('#game-files-workspace').hidden,'inline game files workspace');
    assert.equal(await evaluate(()=>document.querySelectorAll('dialog[open]').length),0);
    assert.equal(await evaluate(visible,'#library-browser'),false);
    assert.equal(await evaluate(()=>document.querySelector('#game-files-add').disabled),true);
    await click('#game-files-local');
    await waitFor(()=>!document.querySelector('#game-files-add').disabled,'add enabled after browsing a folder');
    await click('.game-files-rows .game-files-row .btn');
    await waitFor(()=>[...document.querySelectorAll('.game-files-row .btn')].some(row=>row.textContent==='inner.txt'),'single click entered folder');
    await waitFor(()=>document.querySelectorAll('.game-files-row-menu').length===0,'file row has no folder menu');
    await evaluate(()=>[...document.querySelectorAll('.game-files-location .btn')].find(crumb=>crumb.textContent==='browse').click());
    await waitFor(()=>[...document.querySelectorAll('.game-files-row .btn')].some(row=>row.textContent==='Subfolder'),'back at browse folder');
    await click('#game-files-add');
    await waitFor(()=>[...document.querySelectorAll('.game-files-rows .game-files-new')].some(row=>row.textContent.includes('Imported demo.sfc')),'copied file highlighted');
    assert.ok(fs.existsSync(path.join(browsePath,'Imported demo.sfc')),'picked file copied into browsed folder');
    assert.equal(await evaluate(()=>document.querySelectorAll('.game-files-row-menu').length),1);
    // GF-01: the name header toggles direction without a new directory request; folders stay first.
    assert.deepEqual(await evaluate(()=>[...document.querySelectorAll('.game-files-rows .btn')].map(row=>row.textContent)),['Subfolder','Alpha.txt','Imported demo.sfc']);
    await click('.game-files-sort');
    await waitFor(()=>document.querySelector('.game-files-sort').getAttribute('aria-label').includes('descending'),'sort direction toggled');
    assert.deepEqual(await evaluate(()=>[...document.querySelectorAll('.game-files-rows .btn')].map(row=>row.textContent)),['Subfolder','Imported demo.sfc','Alpha.txt']);
    await click('.game-files-sort');
    await waitFor(()=>document.querySelector('.game-files-sort').getAttribute('aria-label').includes('ascending'),'sort restored');
    // GF-01c: a plain click selects a file and reveals the actions; Escape drops it.
    await evaluate(()=>[...document.querySelectorAll('.game-files-rows .btn')].find(row=>row.textContent==='Alpha.txt')?.click());
    assert.equal(await evaluate(()=>document.querySelector('.game-files-selection').textContent),'1 selected');
    assert.equal(await evaluate(()=>document.querySelector('.game-files-toolbar button[aria-label="Copy"]').hidden),false,'direct click reveals actions');
    await evaluate(()=>document.querySelector('.game-files-pane').dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true})));
    assert.equal(await evaluate(()=>document.querySelector('.game-files-selection').textContent),'','Escape cleared direct selection');
    assert.equal(await evaluate(()=>document.querySelector('.game-files-toolbar button[aria-label="Copy"]').hidden),true,'actions hidden after deselect');
    // GF-02: select mode reveals checkboxes; Escape exits and clears.
    assert.equal(await evaluate(()=>document.querySelectorAll('.game-files-check').length),0,'checkboxes hidden until select mode');
    assert.equal(await evaluate(()=>document.querySelector('.game-files-toolbar button[aria-label="Copy"]').hidden),true,'copy hidden before selecting');
    assert.equal(await evaluate(()=>document.querySelectorAll('.game-files-sort').length),3,'name/kind/size sort headers');
    await click('#game-files-select');
    await evaluate(()=>{const boxes=[...document.querySelectorAll('.game-files-check')];boxes[1].click();boxes[2].click();});
    assert.equal(await evaluate(()=>document.querySelector('.game-files-selection').textContent),'2 selected');
    assert.equal(await evaluate(()=>document.querySelector('.game-files-toolbar button[aria-label="Rename"]').disabled),true);
    await evaluate(()=>document.querySelector('.game-files-pane').dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true})));
    assert.equal(await evaluate(()=>document.querySelector('.game-files-selection').textContent),'');
    assert.equal(await evaluate(()=>document.querySelectorAll('.game-files-check').length),0,'Escape closed select mode');
    // GF-03: one confirmation deletes the whole selection.
    await click('#game-files-select');
    await evaluate(()=>{const boxes=[...document.querySelectorAll('.game-files-check')];boxes[1].click();boxes[2].click();});
    await click('.game-files-toolbar button[aria-label="Delete file"]');
    await waitFor(()=>document.querySelector('.game-file-delete-dialog')?.textContent.includes('Alpha.txt'),'batch delete lists every item');
    await click('.game-file-delete-dialog .btn:not(.btn-muted)');
    await waitFor(()=>[...document.querySelectorAll('.game-files-rows .btn')].map(row=>row.textContent).join()==='Subfolder','batch deleted both files');
    assert.equal(fs.existsSync(path.join(browsePath,'Alpha.txt')),false);
    assert.equal(fs.existsSync(path.join(browsePath,'Imported demo.sfc')),false);
    // A browser-mode drop without native paths asks for the picker instead of writing.
    await evaluate(()=>{const t=document.querySelector('.game-files-table');
        t.dispatchEvent(new Event('dragover',{bubbles:true}));
        const drop=new Event('drop',{bubbles:true});
        Object.defineProperty(drop,'dataTransfer',{value:{files:[{name:'x.sfc'}]}});
        t.dispatchEvent(drop);});
    await waitFor(()=>document.querySelector('.game-files-status').textContent.includes('Add games'),'drop without paths asks for picker');
    // GF-05-R2: a native callback only consumes the drop zone of its own event.
    await evaluate(dir=>{
        const t=document.querySelector('.game-files-table');
        const fire=stamp=>{t.dispatchEvent(new Event('dragover',{bubbles:true}));
            const drop=new Event('drop',{bubbles:true});
            Object.defineProperty(drop,'timeStamp',{value:stamp});
            Object.defineProperty(drop,'dataTransfer',{value:{files:[{name:'y.sfc'}]}});
            t.dispatchEvent(drop);};
        fire(111); fire(222);
        window.__stamps={a:111,b:222}; window.__dropDir=dir;},browsePath);
    // A stale callback must not consume the newer zone nor trigger a preview.
    await evaluate(()=>gameFilesExternalDrop(['/nope-a'],__stamps.a));
    assert.equal(await evaluate(()=>document.querySelector('.game-files-table').classList.contains('game-files-drop')),true,'stale callback leaves the newer zone');
    assert.equal(await evaluate(()=>Boolean(document.querySelector('.game-file-overwrite-dialog'))),false,'stale callback opens no preview');
    // The second drop's own callback consumes its zone and previews its source.
    await evaluate(()=>gameFilesExternalDrop([__dropDir+'/Subfolder'],__stamps.b));
    await waitFor(()=>Boolean(document.querySelector('.game-file-overwrite-dialog')),'fresh callback opens exactly one preview');
    // 取消 = skip: dismissal proceeds with conflicts skipped, target untouched.
    await evaluate(()=>{
        window.__origRunGameJob=window.runGameJob;
        window.runGameJob=()=>Promise.resolve({id:'x',result:{copied:[],replaced:[],skipped:['Subfolder'],kept:[],failed:[],remaining:[],leftovers:[]}});
        document.querySelector('.game-file-overwrite-dialog .btn-muted')?.click();
    });
    await waitFor(()=>!document.querySelector('.game-file-overwrite-dialog'),'cancel skips the conflict');
    await waitFor(()=>document.querySelector('.game-files-status').textContent.match(/Skipped|已跳过/),'cancel reports the skip');
    await evaluate(()=>{window.runGameJob=window.__origRunGameJob;});
    // GF-03-R2(3): a partial copy exposes every written path, not just four.
    // Select mode persists through the delete refresh — Done/Escape exits it.
    await waitFor(()=>document.querySelectorAll('.game-files-check').length>0,'still in select mode after delete');
    await evaluate(()=>{[...document.querySelectorAll('.game-files-check')][0].click();});
    await click('.game-files-toolbar button[aria-label="Copy"]');
    await evaluate(()=>{
        window.__origRunGameJob = window.runGameJob;
        const written=[1,2,3,4,5].map(i=>'mtp://dev/Target/Pack/m'+i+'.sfc');
        window.__partial={items:[{status:'partial',path:'mtp://dev/Roms/Pack',name:'Pack',
            target:'mtp://dev/Target/Pack',written,error:'传输中断'}],cancelled:false};
        window.runGameJob=(route,payload,onProgress)=>Promise.resolve({id:'x',result:window.__partial});
    });
    await click('.game-files-toolbar button[aria-label="Paste"]');
    await waitFor(()=>document.querySelector('.game-files-status').textContent.match(/部分完成|Partially/),'partial summary shown');
    assert.equal(await evaluate(()=>document.querySelector('.game-files-status').textContent.includes('m1.sfc')),true,'written paths listed in the summary');
    assert.equal(await evaluate(()=>/等 5 项|5 total/.test(document.querySelector('.game-files-status').textContent)),true,'written count shown');
    assert.equal(await evaluate(()=>document.querySelector('.game-files-status').textContent.includes('Target/Pack')),true,'summary names the real target');
    assert.equal(await evaluate(()=>document.querySelector('.game-files-status').textContent.includes('传输中断')),true,'summary names the interruption');
    // The cancelled variant keeps the detail and marks the summary cancelled.
    await evaluate(()=>{
        const error=Object.assign(new Error('cancelled'),{cancelled:true,
            result:{items:[{status:'partial',path:'mtp://dev/Roms/Pack',name:'Pack',
                target:'mtp://dev/Target/Pack',
                written:['mtp://dev/Target/Pack/m1.sfc','mtp://dev/Target/Pack/m2.sfc'],error:'已取消'}],cancelled:true}});
        window.runGameJob=()=>Promise.reject(error);
    });
    await click('.game-files-toolbar button[aria-label="Paste"]');
    await waitFor(()=>document.querySelector('.game-files-status').textContent.includes('已取消'),'cancelled summary shown');
    assert.equal(await evaluate(()=>document.querySelector('.game-files-status').textContent.includes('m2.sfc')),true,'cancelled summary lists confirmed writes');
    // In select mode, clicking a folder toggles selection instead of navigating; Done exits select mode.
    await evaluate(()=>{document.querySelector('.game-files-rows .game-files-row[data-folder="true"] .btn')?.click();});
    assert.equal(await evaluate(()=>gameFilesView.snapshot().selecting),true,'folder click in select mode stays in select mode');
    await click('#game-files-select');
    assert.equal(await evaluate(()=>gameFilesView.snapshot().selecting),false,'Done button exits select mode');
    // Closure A: an add failure exposes the written range and the kept member.
    await evaluate(()=>{
        window.runGameJob=()=>Promise.resolve({id:'x',result:{copied:[],replaced:[],skipped:[],kept:[],
            failed:[{name:'Subfolder',target:browseDir()+'/Subfolder',conflict:'Subfolder/z.bin',
                written:['/browse/Subfolder/a.bin'],error:'同名成员冲突'}],remaining:[],leftovers:[]}});
        function browseDir(){return window.__dropDir;}
    });
    await evaluate(dir=>{const t=document.querySelector('.game-files-table');
        t.dispatchEvent(new Event('dragover',{bubbles:true}));
        const drop=new Event('drop',{bubbles:true});
        Object.defineProperty(drop,'timeStamp',{value:333});
        Object.defineProperty(drop,'dataTransfer',{value:{files:[{name:'Subfolder'}]}});
        t.dispatchEvent(drop);
        gameFilesExternalDrop([dir+'/Subfolder'],333);},browsePath);
    await waitFor(()=>Boolean(document.querySelector('.game-file-overwrite-dialog')),'add-failure preview opened');
    await evaluate(()=>document.querySelector('.game-file-overwrite-dialog .game-file-skip')?.click());
    await waitFor(()=>document.querySelector('.game-files-status').textContent.includes('Subfolder'),'add failure names the item');
    assert.equal(await evaluate(()=>document.querySelector('.game-files-status').textContent.includes('同名成员冲突')),true,'add failure names the conflict');
    await evaluate(()=>{window.runGameJob=window.__origRunGameJob;});
    // Cancel submits a real copy job — wait for the write+refresh to settle
    // before dropping again, or the drop zone reads busy and expires.
    await waitFor(()=>{const b=document.querySelector('#game-files-add');return b&&!b.disabled;},'write settled after skip');
    // GF-05-FINAL: a nonce-bound source only feeds the drop carrying that nonce.
    // A foreign push arrived moments earlier is never borrowed.
    await evaluate(dir=>{
        gameFilesDropSource({nonce:'foreign-nonce',paths:['/evil/Foreign.sfc']});
        const t=document.querySelector('.game-files-table');
        t.dispatchEvent(new Event('dragover',{bubbles:true}));
        const drop=new Event('drop',{bubbles:true});
        Object.defineProperty(drop,'timeStamp',{value:444});
        Object.defineProperty(drop,'dataTransfer',{value:{
            files:[{name:'Subfolder'}],
            getData:type=>type==='org.plcn.dropid'?'own-nonce':'',
            types:['Files','org.plcn.dropid']}});
        t.dispatchEvent(drop);
        window.__dropDir=dir;
        gameFilesDropSource({nonce:'own-nonce',paths:[dir+'/Subfolder']});},browsePath);
    await waitFor(()=>Boolean(document.querySelector('.game-file-overwrite-dialog')),'nonce-bound source opens its own preview');
    assert.equal(await evaluate(()=>document.querySelector('.game-file-overwrite-dialog').textContent.includes('Subfolder')),true,'preview is for this drop’s source, not the foreign record');
    await evaluate(()=>document.querySelector('.game-file-overwrite-dialog .btn-muted')?.click());
    await waitFor(()=>!document.querySelector('.game-file-overwrite-dialog'),'nonce preview closed');
    await waitFor(()=>{const b=document.querySelector('#game-files-add');return b&&!b.disabled;},'write settled before source-first drop');
    // Source-first order: a pushed source waits for its own drop to arrive.
    await evaluate(dir=>{
        gameFilesDropSource({nonce:'early-nonce',paths:[dir+'/Subfolder']});
        const t=document.querySelector('.game-files-table');
        t.dispatchEvent(new Event('dragover',{bubbles:true}));
        const drop=new Event('drop',{bubbles:true});
        Object.defineProperty(drop,'timeStamp',{value:555});
        Object.defineProperty(drop,'dataTransfer',{value:{
            files:[{name:'Subfolder'}],
            getData:()=>'',
            types:['Files','org.plcn.dropid.early-nonce']}});
        t.dispatchEvent(drop);},browsePath);
    await waitFor(()=>Boolean(document.querySelector('.game-file-overwrite-dialog')),'types-list nonce also binds the source');
    await evaluate(()=>document.querySelector('.game-file-overwrite-dialog .btn-muted')?.click());
    await waitFor(()=>!document.querySelector('.game-file-overwrite-dialog'),'types-list nonce preview closed');
    await waitFor(()=>{const b=document.querySelector('#game-files-add');return b&&!b.disabled;},'write settled before reversed drops');
    // C-03: drop A lands, drop B lands (overwriting the zone), then sources
    // arrive in reverse — each must still feed its own drop exactly once.
    await evaluate(dir=>{
        const t=document.querySelector('.game-files-table');
        const fire=(nonce,stamp)=>{t.dispatchEvent(new Event('dragover',{bubbles:true}));
            const drop=new Event('drop',{bubbles:true});
            Object.defineProperty(drop,'timeStamp',{value:stamp});
            Object.defineProperty(drop,'dataTransfer',{value:{
                files:[{name:'Subfolder'}],
                getData:type=>type==='org.plcn.dropid'?nonce:'',
                types:['Files']}});
            t.dispatchEvent(drop);};
        fire('nonce-a',661); fire('nonce-b',662);
        window.__dropDir=dir;
        gameFilesDropSource({nonce:'nonce-b',paths:[dir+'/Subfolder']});},browsePath);
    await waitFor(()=>Boolean(document.querySelector('.game-file-overwrite-dialog')),'reversed first callback opens its own preview');
    await evaluate(()=>document.querySelector('.game-file-overwrite-dialog .btn-muted')?.click());
    await waitFor(()=>!document.querySelector('.game-file-overwrite-dialog'),'first reversed preview closed');
    await evaluate(dir=>gameFilesDropSource({nonce:'nonce-a',paths:[dir+'/Subfolder']}),browsePath);
    await waitFor(()=>Boolean(document.querySelector('.game-file-overwrite-dialog')),'earlier drop’s pending zone still consumes its own source');
    await evaluate(()=>document.querySelector('.game-file-overwrite-dialog .btn-muted')?.click());
    await waitFor(()=>!document.querySelector('.game-file-overwrite-dialog'),'second reversed preview closed');
    await waitFor(()=>{const b=document.querySelector('#game-files-add');return b&&!b.disabled;},'write settled before consumed-nonce probe');
    // A repeat callback for the consumed nonce opens no further preview.
    await evaluate(dir=>gameFilesDropSource({nonce:'nonce-a',paths:[dir+'/Subfolder']}),browsePath);
    await new Promise(resolve=>setTimeout(resolve,150));
    assert.equal(await evaluate(()=>Boolean(document.querySelector('.game-file-overwrite-dialog'))),false,'consumed nonce opens no extra preview');
    // C-03(2): two nonce-bound batches in flight at once each write exactly
    // once — the second waits for the first write to finish instead of being
    // silently swallowed by the busy flag.
    const ext = fs.mkdtempSync(path.join(tmpdir(),'drop-ext-'));
    fs.writeFileSync(path.join(ext,'BatchA.txt'),'aaa');
    fs.writeFileSync(path.join(ext,'BatchB.txt'),'bbb');
    await evaluate(()=>{
        window.__calls=[];
        window.runGameJob=(route,payload)=>{
            const entry={payload,finished:false,startedAfter:window.__calls.filter(c=>c.finished).length};
            window.__calls.push(entry);
            return new Promise(resolve=>setTimeout(()=>{
                entry.finished=true;
                resolve({id:'x',result:{copied:[portablePath(payload.sources[0]).split('/').pop()],replaced:[],skipped:[],
                    failed:[],remaining:[],kept:[],leftovers:[],written:[]}});
            },300));
        };});
    await evaluate((ext,dir)=>{
        const t=document.querySelector('.game-files-table');
        const fire=(nonce,stamp)=>{t.dispatchEvent(new Event('dragover',{bubbles:true}));
            const drop=new Event('drop',{bubbles:true});
            Object.defineProperty(drop,'timeStamp',{value:stamp});
            Object.defineProperty(drop,'dataTransfer',{value:{
                files:[{name:'x'}], getData:type=>type==='org.plcn.dropid'?nonce:'', types:['Files']}});
            t.dispatchEvent(drop);};
        fire('nb-a',771); fire('nb-b',772);
        gameFilesDropSource({nonce:'nb-a',paths:[ext+'/BatchA.txt']});
        window.__fireB=()=>gameFilesDropSource({nonce:'nb-b',paths:[ext+'/BatchB.txt']});},ext,browsePath);
    // C-03a: the second batch's source arrives while the first write is still
    // in flight — it queues instead of being rejected as expired.
    await waitFor(()=>window.__calls?.length===1 && !window.__calls[0].finished,'first batch write in flight');
    await evaluate(()=>window.__fireB());
    await waitFor(()=>window.__calls?.length===2,'both batches submitted exactly once');
    const order = await evaluate(()=>window.__calls.map(c=>({
        source:portablePath(c.payload.sources[0]).split('/').pop(),directory:c.payload.directory,after:c.startedAfter})));
    assert.equal(order[0].source,'BatchA.txt','first batch writes its own source');
    assert.equal(order[1].source,'BatchB.txt','second batch writes its own source');
    assert.equal(order.every(c=>portablePath(c.directory)===portablePath(browsePath)),true,'both land on their own target');
    assert.equal(order[1].after,1,'second write only starts after the first finished');
    await waitFor(()=>window.__calls?.[1]?.finished===true,'second batch write completed');
    await evaluate(()=>{window.runGameJob=window.__origRunGameJob;});
    // C-03b: sibling-directory drops — the refresh after writing A must not
    // expire B queued beside it.
    fs.mkdirSync(path.join(browsePath,'SubA'),{recursive:true});
    fs.mkdirSync(path.join(browsePath,'SubB'),{recursive:true});
    await evaluate(()=>gameFilesView.refresh());
    await waitFor(()=>[...document.querySelectorAll('.game-files-row')]
        .some(r=>portablePath(r.dataset.path)?.endsWith('/SubA')),'sibling rows visible');
    await evaluate((ext,dir)=>{
        window.__calls=[];
        window.runGameJob=(route,payload)=>{
            const entry={payload,finished:false};
            window.__calls.push(entry);
            return new Promise(resolve=>setTimeout(()=>{entry.finished=true;
                resolve({id:'x',result:{copied:['x'],replaced:[],skipped:[],failed:[],remaining:[],kept:[],leftovers:[],written:[]}});},150));};
        const rowOf=name=>[...document.querySelectorAll('.game-files-row')]
            .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/'+name));
        const fire=(nonce,stamp,name)=>{const row=rowOf(name);
            row.dispatchEvent(new Event('dragover',{bubbles:true}));
            const drop=new Event('drop',{bubbles:true});
            Object.defineProperty(drop,'timeStamp',{value:stamp});
            Object.defineProperty(drop,'dataTransfer',{value:{
                files:[{name:'x'}], getData:t=>t==='org.plcn.dropid'?nonce:'', types:['Files']}});
            row.dispatchEvent(drop);};
        fire('sib-a',881,'SubA'); fire('sib-b',882,'SubB');
        gameFilesDropSource({nonce:'sib-b',paths:[ext+'/BatchB.txt']});
        gameFilesDropSource({nonce:'sib-a',paths:[ext+'/BatchA.txt']});},ext,browsePath);
    await waitFor(()=>window.__calls?.length===2 && window.__calls.every(c=>c.finished),'sibling batches each wrote once');
    const sibs = await evaluate(()=>window.__calls.map(c=>c.payload.directory));
    assert.equal(portablePath(sibs[0]).endsWith('/SubB'),true,'reversed first batch wrote into SubB');
    assert.equal(portablePath(sibs[1]).endsWith('/SubA'),true,'queued sibling wrote into SubA');
    // The stub's finished flag flips before submitAdd's refresh+cleanup does —
    // a drop into that window finds the table busy and is silently rejected.
    await waitFor(()=>{const s=gameFilesView.snapshot();return !s.changing&&!s.directoryLoading;},'sibling writes settled');
    // C-03c: a preview delayed past a user navigation writes nothing for the
    // old directory and keeps the current view.
    await evaluate(()=>{
        window.__origDR=window.desktopRequest;
        window.desktopRequest=(route,payload)=>route==='/api/game-files/import-preview'
            ? new Promise(r=>setTimeout(()=>window.__origDR(route,payload).then(r),900))
            : window.__origDR(route,payload);
        window.__calls=[];
        window.runGameJob=(route,payload)=>{window.__calls.push(payload);
            return Promise.resolve({id:'x',result:{copied:['x'],replaced:[],skipped:[],failed:[],remaining:[],kept:[],leftovers:[],written:[]}});};});
    await evaluate((ext)=>{
        const t=document.querySelector('.game-files-table');
        t.dispatchEvent(new Event('dragover',{bubbles:true}));
        const drop=new Event('drop',{bubbles:true});
        Object.defineProperty(drop,'timeStamp',{value:991});
        Object.defineProperty(drop,'dataTransfer',{value:{
            files:[{name:'x'}], getData:tt=>tt==='org.plcn.dropid'?'nav-n':'', types:['Files']}});
        t.dispatchEvent(drop);
        gameFilesDropSource({nonce:'nav-n',paths:[ext+'/BatchA.txt']});},ext);
    await waitFor(()=>document.querySelector('.game-files-status').textContent.includes('Checking'),'stale preview in flight');
    await evaluate(()=>{[...document.querySelectorAll('.game-files-row')]
        .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/SubA'))?.querySelector('.btn')?.click();});
    await waitFor(()=>document.querySelector('.game-files-status').textContent.match(/expired|失效/),'stale batch reported expired');
    assert.equal(await evaluate(()=>window.__calls.length),0,'no write after navigation');
    await evaluate(()=>{window.desktopRequest=window.__origDR; window.runGameJob=window.__origRunGameJob;});
    // Return to the parent folder for the interleaving scenarios.
    await evaluate(name=>{[...document.querySelectorAll('.game-files-location .btn')].find(b=>b.textContent===name)?.click();},path.basename(browsePath));
    await waitFor(()=>[...document.querySelectorAll('.game-files-row')]
        .some(r=>portablePath(r.dataset.path)?.endsWith('/SubA')),'back at parent folder');
    // C-03e: a matched batch keeps its queue slot while a manual paste owns
    // the workbench mutex — after the paste releases it, the batch submits
    // once to its original landing and shows a result.
    fs.writeFileSync(path.join(ext,'Clash.sfc'),'drop-source');
    await evaluate(ext=>{
        window.__calls=[];
        const real=window.desktopRequest;
        window.__realDR2=real;
        window.__previewHeld=false;
        window.desktopRequest=(route,payload)=>route==='/api/game-files/import-preview'&&!window.__previewHeld
            ? (window.__previewHeld=true,new Promise(r=>{window.__previewReady=()=>r(real(route,payload));}))
            : real(route,payload);
        window.runGameJob=(route,payload)=>{
            if(payload.action==='copy')
                return new Promise(r=>{window.__pasteDone=()=>r({id:'p',result:{
                    items:[{name:payload.paths[0].split('/').pop(),status:'copied',path:'x',written:[]}]}});});
            const entry={payload,finished:false};
            window.__calls.push(entry);
            return new Promise(r=>setTimeout(()=>{entry.finished=true;r({id:'x',result:{copied:['x'],replaced:[],
                skipped:[],failed:[],remaining:[],kept:[],leftovers:[],written:[]}});},80));
        };
        const t=document.querySelector('.game-files-table');
        t.dispatchEvent(new Event('dragover',{bubbles:true}));
        const drop=new Event('drop',{bubbles:true});
        Object.defineProperty(drop,'timeStamp',{value:1101});
        Object.defineProperty(drop,'dataTransfer',{value:{
            files:[{name:'x'}],getData:tt=>tt==='org.plcn.dropid'?'busy-n':'',types:['Files']}});
        t.dispatchEvent(drop);
        gameFilesDropSource({nonce:'busy-n',paths:[ext+'/BatchB.txt']});
        gameFilesClipboard={root:document.getElementById('retroarch_root').value,
            items:[{path:ext+'/BatchA.txt',name:'BatchA.txt',folder:false}]};
    },ext);
    await waitFor(()=>Boolean(window.__previewReady),'import preview in flight');
    await evaluate(()=>document.querySelector('.game-files-toolbar button[aria-label="Paste"]:not([disabled])')?.click());
    await waitFor(()=>Boolean(window.__pasteDone),'manual paste running');
    await evaluate(()=>window.__previewReady());   // preview lands while the paste holds the mutex
    await new Promise(resolve=>setTimeout(resolve,250));
    assert.equal(await evaluate(()=>window.__calls.length),0,'batch issues no write while the paste is busy');
    await evaluate(()=>window.__pasteDone());
    await waitFor(()=>window.__calls?.length===1 && window.__calls[0].finished,'queued batch writes after the paste releases the mutex');
    assert.equal(await evaluate(()=>window.__calls[0].payload.action),'add','batch submission is an import write');
    assert.equal(await evaluate(()=>portablePath(window.__calls[0].payload.directory)),portablePath(browsePath),'batch wrote to its original landing');
    await waitFor(()=>document.querySelector('.game-files-status').textContent.match(/Copied|已复制/),'batch shows an explicit result');
    await waitFor(()=>{const s=gameFilesView.snapshot();return !s.changing&&!s.directoryLoading;},'batch write settled before clash drop');
    // C-03e conflict: if the waiting paste created the same name in the
    // landing, the resumed batch re-checks conflicts and asks again.
    await evaluate(ext=>{
        window.__calls=[];
        window.__previewHeld=false;
        window.desktopRequest=(route,payload)=>route==='/api/game-files/import-preview'&&!window.__previewHeld
            ? (window.__previewHeld=true,new Promise(r=>{window.__previewReady=()=>r(window.__realDR2(route,payload));}))
            : window.__realDR2(route,payload);
        window.runGameJob=(route,payload)=>{
            if(payload.action==='copy')
                return new Promise(r=>{window.__pasteDone=()=>r({id:'p',result:{
                    items:[{name:'Clash.sfc',status:'copied',path:'x',written:[]}]}});});
            const entry={payload,finished:false};
            window.__calls.push(entry);
            return new Promise(r=>setTimeout(()=>{entry.finished=true;r({id:'x',result:{copied:['x'],replaced:[],
                skipped:[],failed:[],remaining:[],kept:[],leftovers:[],written:[]}});},80));
        };
        const t=document.querySelector('.game-files-table');
        t.dispatchEvent(new Event('dragover',{bubbles:true}));
        const drop=new Event('drop',{bubbles:true});
        Object.defineProperty(drop,'timeStamp',{value:1102});
        Object.defineProperty(drop,'dataTransfer',{value:{
            files:[{name:'x'}],getData:tt=>tt==='org.plcn.dropid'?'clash-n':'',types:['Files']}});
        t.dispatchEvent(drop);
        gameFilesDropSource({nonce:'clash-n',paths:[ext+'/Clash.sfc']});
        gameFilesClipboard={root:document.getElementById('retroarch_root').value,
            items:[{path:ext+'/Clash.sfc',name:'Clash.sfc',folder:false}]};
    },ext);
    await waitFor(()=>Boolean(window.__previewReady),'second preview in flight');
    await evaluate(()=>document.querySelector('.game-files-toolbar button[aria-label="Paste"]:not([disabled])')?.click());
    await waitFor(()=>Boolean(window.__pasteDone),'second paste running');
    await evaluate(()=>window.__previewReady());
    await new Promise(resolve=>setTimeout(resolve,250));
    fs.writeFileSync(path.join(browsePath,'Clash.sfc'),'pasted-original-bytes');
    await evaluate(()=>window.__pasteDone());
    await waitFor(()=>Boolean(document.querySelector('.game-file-overwrite-dialog')),
        'resumed batch re-checks conflicts against the pasted file');
    await evaluate(()=>document.querySelector('.game-file-overwrite-dialog .btn-muted')?.click());
    await waitFor(()=>!document.querySelector('.game-file-overwrite-dialog'),'conflict dialog closed');
    assert.equal(await evaluate(()=>window.__calls.filter(c=>c.payload.action==='add').length),1,'cancel submits the batch once — skip semantics');
    assert.equal(await evaluate(()=>window.__calls.at(-1).payload.overwrite),undefined,'cancel carries no overwrite flag');
    assert.equal(fs.readFileSync(path.join(browsePath,'Clash.sfc'),'utf8'),'pasted-original-bytes','pasted bytes kept');
    fs.unlinkSync(path.join(browsePath,'Clash.sfc'));
    await waitFor(()=>{const b=document.querySelector('#game-files-add');return b&&!b.disabled;},'write settled after cancelled batch');
    // C-03e expiry: navigation during the wait ends the batch explicitly.
    await evaluate(ext=>{
        window.__calls=[];
        window.__previewHeld=false;
        window.desktopRequest=(route,payload)=>route==='/api/game-files/import-preview'&&!window.__previewHeld
            ? (window.__previewHeld=true,new Promise(r=>{window.__previewReady=()=>r(window.__realDR2(route,payload));}))
            : window.__realDR2(route,payload);
        window.runGameJob=(route,payload)=>{
            if(payload.action==='copy')
                return new Promise(r=>{window.__pasteDone=()=>r({id:'p',result:{
                    items:[{name:'x',status:'copied',path:'x',written:[]}]}});});
            const entry={payload,finished:false};
            window.__calls.push(entry);
            return new Promise(r=>setTimeout(()=>{entry.finished=true;r({id:'x',result:{copied:['x'],replaced:[],
                skipped:[],failed:[],remaining:[],kept:[],leftovers:[],written:[]}});},80));
        };
        const t=document.querySelector('.game-files-table');
        t.dispatchEvent(new Event('dragover',{bubbles:true}));
        const drop=new Event('drop',{bubbles:true});
        Object.defineProperty(drop,'timeStamp',{value:1103});
        Object.defineProperty(drop,'dataTransfer',{value:{
            files:[{name:'x'}],getData:tt=>tt==='org.plcn.dropid'?'gone-n':'',types:['Files']}});
        t.dispatchEvent(drop);
        gameFilesDropSource({nonce:'gone-n',paths:[ext+'/BatchB.txt']});
        gameFilesClipboard={root:document.getElementById('retroarch_root').value,
            items:[{path:ext+'/BatchA.txt',name:'BatchA.txt',folder:false}]};
    },ext);
    await waitFor(()=>Boolean(window.__previewReady),'third preview in flight');
    await evaluate(()=>document.querySelector('.game-files-toolbar button[aria-label="Paste"]:not([disabled])')?.click());
    await waitFor(()=>Boolean(window.__pasteDone),'third paste running');
    await evaluate(()=>window.__previewReady());
    await new Promise(resolve=>setTimeout(resolve,250));
    await evaluate(()=>{[...document.querySelectorAll('.game-files-row')]
        .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/SubA'))?.querySelector('.btn')?.click();});
    await evaluate(()=>window.__pasteDone());
    try {
        await waitFor(()=>document.querySelector('.game-files-status').textContent.match(/expired|失效/),
            'navigation during the wait reports the batch expired');
    } catch (e) {
        console.log('DIAG snapshot', await evaluate(()=>gameFilesView.snapshot()));
        console.log('DIAG status', await evaluate(()=>document.querySelector('.game-files-status').textContent));
        console.log('DIAG op', await evaluate(()=>window.workbench?.operation));
        throw e;
    }
    assert.equal(await evaluate(()=>window.__calls.filter(c=>c.payload.action==='add').length),0,'expired batch issues no write');
    // C-03d: a user navigation in flight outranks the post-import refresh.
    await evaluate(name=>{[...document.querySelectorAll('.game-files-location .btn')].find(b=>b.textContent===name)?.click();},path.basename(browsePath));
    await waitFor(()=>[...document.querySelectorAll('.game-files-row')]
        .some(r=>portablePath(r.dataset.path)?.endsWith('/SubA')),'back at parent again');
    fs.mkdirSync(path.join(browsePath,'NavA'),{recursive:true});
    fs.mkdirSync(path.join(browsePath,'Else'),{recursive:true});
    await evaluate(()=>gameFilesView.refresh());
    await waitFor(()=>[...document.querySelectorAll('.game-files-row')]
        .some(r=>portablePath(r.dataset.path)?.endsWith('/NavA')),'navigation rows visible');
    await evaluate(ext=>{
        window.__req=[];
        window.__elseHeld=false;
        const real=window.desktopRequest;
        window.__realDR3=real;
        window.desktopRequest=(route,payload)=>{
            if(route.startsWith('/api/game-files/directory?path=')){
                const dir=decodeURIComponent(route.split('path=')[1]);
                if(portablePath(dir).endsWith('/Else')&&!window.__elseHeld){
                    window.__elseHeld=true;
                    window.__req.push('else');
                    return new Promise(r=>{window.__elseReady=()=>r(real(route,payload));});
                }
                window.__req.push(dir);
            }
            return real(route,payload);
        };
        window.__calls=[];
        window.runGameJob=(route,payload)=>{const e={payload,finished:false};window.__calls.push(e);
            return new Promise(r=>{window.__writeDone=()=>{e.finished=true;r({id:'x',result:{copied:['BatchA.txt'],replaced:[],
                skipped:[],failed:[],remaining:[],kept:[],leftovers:[],written:[]}});};});};
        const row=[...document.querySelectorAll('.game-files-row')]
            .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/NavA'));
        row.dispatchEvent(new Event('dragover',{bubbles:true}));
        const drop=new Event('drop',{bubbles:true});
        Object.defineProperty(drop,'timeStamp',{value:1201});
        Object.defineProperty(drop,'dataTransfer',{value:{
            files:[{name:'x'}],getData:tt=>tt==='org.plcn.dropid'?'navd':'',types:['Files']}});
        row.dispatchEvent(drop);
        gameFilesDropSource({nonce:'navd',paths:[ext+'/BatchA.txt']});
    },ext);
    await waitFor(()=>window.__calls?.length===1,'import write submitted to NavA');
    await evaluate(()=>{[...document.querySelectorAll('.game-files-row')]
        .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/Else'))?.querySelector('.btn')?.click();});
    await waitFor(()=>window.__req?.includes('else'),'Else navigation issued');
    await evaluate(()=>window.__writeDone());        // import completes while /Else is still loading
    await new Promise(resolve=>setTimeout(resolve,300));
    assert.equal(await evaluate(dir=>window.__req.filter(d=>portablePath(d)===portablePath(dir)).length,browsePath),0,'no stale-root refresh issued during navigation');
    await evaluate(()=>window.__elseReady());
    await waitFor(()=>document.querySelector('.game-files-location [aria-current]')?.textContent==='Else',
        'view landed on Else');
    assert.equal(await evaluate(()=>window.__calls.filter(c=>c.payload.action==='add').length),1,'import wrote exactly once');
    assert.equal(await evaluate(()=>portablePath(window.__calls[0].payload.directory).endsWith('/NavA')),true,'write went to NavA');
    await waitFor(()=>document.querySelector('.game-files-status').textContent.match(/Copied|已复制/),'import result still shown');
    // C-03d reversed: navigation lands first, the write finishes after — the
    // view stays on Else and the completed write still refreshes it.
    await evaluate(name=>{[...document.querySelectorAll('.game-files-location .btn')].find(b=>b.textContent===name)?.click();},path.basename(browsePath));
    await waitFor(()=>[...document.querySelectorAll('.game-files-row')]
        .some(r=>portablePath(r.dataset.path)?.endsWith('/NavA')),'back at parent once more');
    await evaluate(ext=>{
        window.__req=[];
        window.__elseHeld=false;
        window.__calls=[];
        const row=[...document.querySelectorAll('.game-files-row')]
            .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/NavA'));
        row.dispatchEvent(new Event('dragover',{bubbles:true}));
        const drop=new Event('drop',{bubbles:true});
        Object.defineProperty(drop,'timeStamp',{value:1202});
        Object.defineProperty(drop,'dataTransfer',{value:{
            files:[{name:'x'}],getData:tt=>tt==='org.plcn.dropid'?'navr':'',types:['Files']}});
        row.dispatchEvent(drop);
        gameFilesDropSource({nonce:'navr',paths:[ext+'/BatchA.txt']});
    },ext);
    await waitFor(()=>window.__calls?.length===1,'second import write submitted');
    await evaluate(()=>{[...document.querySelectorAll('.game-files-row')]
        .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/Else'))?.querySelector('.btn')?.click();});
    await waitFor(()=>window.__req?.includes('else'),'second Else navigation issued');
    await evaluate(()=>window.__elseReady());        // navigation lands before the write finishes
    await waitFor(()=>document.querySelector('.game-files-location [aria-current]')?.textContent==='Else',
        'view on Else before write ends');
    await evaluate(()=>window.__writeDone());
    await waitFor(()=>document.querySelector('.game-files-status').textContent.match(/Copied|已复制/),'late write result shown');
    await waitFor(()=>window.__req.filter(d=>typeof d==='string'&&portablePath(d).endsWith('/Else')).length>=1,'visible Else list refreshed after the write');
    assert.equal(await evaluate(()=>document.querySelector('.game-files-location [aria-current]')?.textContent),'Else','view still on Else');
    await evaluate(()=>{window.desktopRequest=window.__realDR3; window.runGameJob=window.__origRunGameJob;});
    // Back to the parent folder for the stale-preview and detail scenarios.
    await evaluate(name=>{[...document.querySelectorAll('.game-files-location .btn')].find(b=>b.textContent===name)?.click();},path.basename(browsePath));
    await waitFor(()=>[...document.querySelectorAll('.game-files-row')]
        .some(r=>portablePath(r.dataset.path)?.endsWith('/NavA')),'parent listing again');
    // C-03f: a preview sampled before a same-name paste must not submit —
    // the response is stale, the batch re-samples and asks.
    const extC=fs.mkdtempSync(path.join(tmpdir(),'drop-c1-'));
    const extD=fs.mkdtempSync(path.join(tmpdir(),'drop-c2-'));
    fs.writeFileSync(path.join(extC,'Clash.sfc'),'drop-source-bytes');
    fs.writeFileSync(path.join(extD,'Clash.sfc'),'pasted-original');
    await evaluate((c,d)=>{
        window.__addCalls=[];
        window.__pvCalls=[];     // preview payloads in issue order
        window.__pvSamples=[];   // preview response promises in issue order
        window.__pvHeld=false;
        const real=window.desktopRequest;
        window.__realDR4=real;
        window.desktopRequest=(route,payload)=>{
            if(route==='/api/game-files/file-ops'&&payload?.action==='add')window.__addCalls.push(payload);
            if(route==='/api/game-files/import-preview'){
                const sampled=real(route,payload);   // sample now, deliver later
                window.__pvCalls.push(payload);
                window.__pvSamples.push(sampled);
                if(!window.__pvHeld){window.__pvHeld=true;
                    return new Promise(r=>{window.__pvReady=()=>sampled.then(r,r);});}
                return sampled;
            }
            return real(route,payload);
        };
        const t=document.querySelector('.game-files-table');
        t.dispatchEvent(new Event('dragover',{bubbles:true}));
        const drop=new Event('drop',{bubbles:true});
        Object.defineProperty(drop,'timeStamp',{value:1301});
        Object.defineProperty(drop,'dataTransfer',{value:{
            files:[{name:'x'}],getData:tt=>tt==='org.plcn.dropid'?'stale-n':'',types:['Files']}});
        t.dispatchEvent(drop);
        gameFilesDropSource({nonce:'stale-n',paths:[c+'/Clash.sfc']});
        gameFilesClipboard={root:document.getElementById('retroarch_root').value,
            items:[{path:d+'/Clash.sfc',name:'Clash.sfc',folder:false}]};
    },extC,extD);
    await waitFor(()=>Boolean(window.__pvReady),'first preview issued to the landing');
    const firstSample=await evaluate(()=>window.__pvSamples[0]);
    assert.equal(firstSample.items.every(i=>!i.conflict),true,
        'first sample actually returned conflict-free before the paste');
    await evaluate(()=>document.querySelector('.game-files-toolbar button[aria-label="Paste"]:not([disabled])')?.click());
    for(let i=0;i<200&&!fs.existsSync(path.join(browsePath,'Clash.sfc'));i++) await new Promise(r=>setTimeout(r,50));
    assert.equal(fs.existsSync(path.join(browsePath,'Clash.sfc')),true,'paste wrote the same-name file');
    await waitFor(()=>document.querySelector('.game-files-status').textContent.match(/Pasted|已粘贴/),'paste summary shown');
    await new Promise(resolve=>setTimeout(resolve,300));   // workbench releases in the finally block
    assert.equal(await evaluate(()=>window.__pvCalls.length),1,'no re-sample before the stale response arrives');
    await evaluate(()=>window.__pvReady());   // deliver the stale no-conflict response
    await waitFor(()=>window.__pvCalls.length===2,'landing re-sampled after the stale response');
    const resampled=await evaluate(()=>window.__pvSamples[1]);
    assert.equal(resampled.items.some(i=>i.conflict),true,'fresh sample reports the pasted same-name item');
    await waitFor(()=>Boolean(document.querySelector('.game-file-overwrite-dialog')),
        'stale preview discarded — fresh sample asks about the pasted same-name file');
    assert.equal(await evaluate(()=>window.__addCalls.length),0,'no import submission before the user decides');
    await evaluate(()=>document.querySelector('.game-file-overwrite-dialog .btn-muted')?.click());
    await waitFor(()=>!document.querySelector('.game-file-overwrite-dialog'),'conflict cancelled');
    assert.equal(await evaluate(()=>window.__addCalls.length),1,'cancel submits once — skip semantics');
    assert.equal(await evaluate(()=>window.__addCalls[0].overwrite===undefined),true,'cancel carries no overwrite flag');
    assert.equal(fs.readFileSync(path.join(browsePath,'Clash.sfc'),'utf8'),'pasted-original','pasted bytes kept after cancel');
    fs.unlinkSync(path.join(browsePath,'Clash.sfc'));
    await waitFor(()=>{const b=document.querySelector('#game-files-add');return b&&!b.disabled;},'write settled before replace branch');
    // C-03f approved replace: same stale sample, user checks replace — one
    // submission, drop bytes win, the pasted original lands on a retained path.
    fs.writeFileSync(path.join(extC,'Clash2.sfc'),'drop-replace-bytes');
    fs.writeFileSync(path.join(extD,'Clash2.sfc'),'paste-keep-bytes');
    const pvBase=await evaluate(()=>window.__pvCalls.length);
    const addBase=await evaluate(()=>window.__addCalls.length);
    await evaluate((c,d)=>{
        window.__pvHeld=false;   // re-arm the one-shot hold for this branch
        const t=document.querySelector('.game-files-table');
        t.dispatchEvent(new Event('dragover',{bubbles:true}));
        const drop=new Event('drop',{bubbles:true});
        Object.defineProperty(drop,'timeStamp',{value:1302});
        Object.defineProperty(drop,'dataTransfer',{value:{
            files:[{name:'x'}],getData:tt=>tt==='org.plcn.dropid'?'stale-2':'',types:['Files']}});
        t.dispatchEvent(drop);
        gameFilesDropSource({nonce:'stale-2',paths:[c+'/Clash2.sfc']});
        gameFilesClipboard={root:document.getElementById('retroarch_root').value,
            items:[{path:d+'/Clash2.sfc',name:'Clash2.sfc',folder:false}]};
    },extC,extD);
    await waitFor(base=>window.__pvCalls.length===base+1,'replace-branch preview issued',pvBase);
    const secondSample=await evaluate(i=>window.__pvSamples[i],pvBase);
    assert.equal(secondSample.items.every(i=>!i.conflict),true,
        'replace-branch sample returned conflict-free before its paste');
    await evaluate(()=>document.querySelector('.game-files-toolbar button[aria-label="Paste"]:not([disabled])')?.click());
    for(let i=0;i<200&&!fs.existsSync(path.join(browsePath,'Clash2.sfc'));i++) await new Promise(r=>setTimeout(r,50));
    await waitFor(()=>document.querySelector('.game-files-status').textContent.match(/Pasted|已粘贴/),'second paste done');
    await new Promise(resolve=>setTimeout(resolve,300));
    await evaluate(()=>window.__pvReady());
    await waitFor(base=>window.__pvCalls.length===base+2,'replace-branch landing re-sampled',pvBase);
    const resample2=await evaluate(i=>window.__pvSamples[i],pvBase+1);
    assert.equal(resample2.items.some(i=>i.conflict),true,'replace-branch fresh sample sees Clash2');
    await waitFor(()=>Boolean(document.querySelector('.game-file-overwrite-dialog')),'replace conflict offered');
    assert.equal(await evaluate(base=>window.__addCalls.length===base,addBase),true,'still no write at dialog');
    await evaluate(()=>document.querySelector('.game-file-overwrite-dialog .game-file-replace')?.click());
    for(let i=0;i<200&&(!fs.existsSync(path.join(browsePath,'Clash2.sfc'))
        ||fs.readFileSync(path.join(browsePath,'Clash2.sfc'),'utf8')!=='drop-replace-bytes');i++)
        await new Promise(r=>setTimeout(r,50));
    assert.equal(await evaluate(base=>window.__addCalls.length,addBase),addBase+1,'approved replace submits exactly once');
    assert.equal(await evaluate(()=>window.__addCalls.at(-1).overwrite===true),true,'replace carries the overwrite flag');
    assert.equal(fs.readFileSync(path.join(browsePath,'Clash2.sfc'),'utf8'),'drop-replace-bytes','target holds the dropped bytes');
    assert.equal(fs.readdirSync(browsePath).some(n=>n.startsWith('Clash2.sfc.plcn-')),false,'replace keeps no retained or staged copy');
    await waitFor(()=>{
        const state=gameFilesView.snapshot();
        return !state.changing && !state.directoryLoading && !workbench.operation
            && /Replaced|已替换/.test(document.querySelector('.game-files-status').textContent);
    },'replacement finished before the next drop');
    for(const name of fs.readdirSync(browsePath)) if(name.startsWith('Clash2.sfc')) fs.rmSync(path.join(browsePath,name),{recursive:true,force:true});
    // Finder-style skip: the same prompt, user picks skip — the write runs
    // once without overwrite and the existing target is untouched.
    fs.writeFileSync(path.join(extC,'Clash3.sfc'),'drop-skip-bytes');
    fs.writeFileSync(path.join(browsePath,'Clash3.sfc'),'target-kept-bytes');
    const skipBase=await evaluate(()=>window.__addCalls.length);
    await evaluate(c=>{
        const t=document.querySelector('.game-files-table');
        t.dispatchEvent(new Event('dragover',{bubbles:true}));
        const drop=new Event('drop',{bubbles:true});
        Object.defineProperty(drop,'timeStamp',{value:1303});
        Object.defineProperty(drop,'dataTransfer',{value:{
            files:[{name:'x'}],getData:tt=>tt==='org.plcn.dropid'?'skip-n':'',types:['Files']}});
        t.dispatchEvent(drop);
        gameFilesDropSource({nonce:'skip-n',paths:[c+'/Clash3.sfc']});
    },extC);
    await waitFor(()=>document.querySelector('.game-file-overwrite-dialog[open]')?.textContent.includes('Clash3.sfc'),
        'skip conflict offered for Clash3.sfc');
    await click('.game-file-overwrite-dialog[open] .game-file-skip');
    await waitFor(()=>document.querySelector('.game-files-status').textContent.match(/Skipped|已跳过/),'skip result shown');
    assert.equal(await evaluate(()=>window.__addCalls.length),skipBase+1,'skip still submits the batch once');
    assert.equal(await evaluate(()=>window.__addCalls.at(-1).overwrite===undefined),true,'skip carries no overwrite flag');
    assert.equal(fs.readFileSync(path.join(browsePath,'Clash3.sfc'),'utf8'),'target-kept-bytes','skipped target kept its bytes');
    assert.equal(fs.readdirSync(browsePath).some(n=>n.startsWith('Clash3.sfc.plcn-old-')),false,'no retained original after skip');
    for(const name of fs.readdirSync(browsePath)) if(name.startsWith('Clash3.sfc')) fs.rmSync(path.join(browsePath,name),{recursive:true,force:true});
    // C-03g: landing on the write target replays the refresh — the write's
    // summary survives on the status line.
    fs.mkdirSync(path.join(browsePath,'DetailA'),{recursive:true});
    fs.writeFileSync(path.join(extC,'BatchA.txt'),'detail-drop');
    await evaluate(()=>gameFilesView.refresh());
    await waitFor(()=>[...document.querySelectorAll('.game-files-row')]
        .some(r=>portablePath(r.dataset.path)?.endsWith('/DetailA')),'detail target row visible');
    await evaluate(c=>{
        window.__calls=[];
        window.__heldA=false;
        const real=window.desktopRequest;
        window.desktopRequest=(route,payload)=>{
            if(route.startsWith('/api/game-files/directory?path=')){
                const dir=decodeURIComponent(route.split('path=')[1]);
                if(portablePath(dir).endsWith('/DetailA')&&!window.__heldA){window.__heldA=true;
                    return new Promise(r=>{window.__aReady=()=>r(real(route,payload));});}
            }
            return real(route,payload);
        };
        window.runGameJob=(route,payload)=>{const e={payload,finished:false};window.__calls.push(e);
            return new Promise(r=>{window.__gDone=()=>{e.finished=true;r({id:'x',result:{
                copied:['BatchA.txt'],replaced:['a.sfc'],skipped:[],failed:[],remaining:[],kept:[],
                leftovers:['/ret/p1','/ret/p2','/ret/p3','/ret/p4','/ret/p5']
                    .map((p,i)=>({name:'n'+(i+1)+'.sfc',path:p,reason:'写入中断，路径待核对'})),
                written:[]}});};});};
        const row=[...document.querySelectorAll('.game-files-row')]
            .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/DetailA'));
        row.dispatchEvent(new Event('dragover',{bubbles:true}));
        const drop=new Event('drop',{bubbles:true});
        Object.defineProperty(drop,'timeStamp',{value:1401});
        Object.defineProperty(drop,'dataTransfer',{value:{
            files:[{name:'x'}],getData:tt=>tt==='org.plcn.dropid'?'det-n':'',types:['Files']}});
        row.dispatchEvent(drop);
        gameFilesDropSource({nonce:'det-n',paths:[c+'/BatchA.txt']});
    },extC);
    await waitFor(()=>window.__calls?.length===1,'detail import write submitted');
    await evaluate(()=>{[...document.querySelectorAll('.game-files-row')]
        .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/DetailA'))?.querySelector('.btn')?.click();});
    await waitFor(()=>Boolean(window.__aReady),'DetailA navigation held');
    await evaluate(()=>window.__gDone());   // write ends while the nav is in flight
    await waitFor(()=>document.querySelector('.game-files-status').textContent.includes('BatchA.txt'),
        'write summary shown at write end');
    await evaluate(()=>window.__aReady());  // nav response lands
    await waitFor(()=>document.querySelector('.game-files-location [aria-current]')?.textContent==='DetailA',
        'view landed on DetailA');
    await waitFor(()=>document.querySelector('.game-files-status').textContent.includes('BatchA.txt'),
        'summary survives the replayed refresh');
    assert.equal(await evaluate(()=>document.querySelector('.game-files-status').textContent.includes('/ret/p1')),true,
        'leftover path named in the summary');
    assert.equal(await evaluate(()=>/等 5 项|5 total/.test(document.querySelector('.game-files-status').textContent)),true,
        'leftover count shown');
    assert.equal(await evaluate(()=>window.__calls.filter(c=>c.payload.action==='add').length),1,'import wrote exactly once');
    await evaluate(()=>{window.desktopRequest=window.__realDR4; window.runGameJob=window.__origRunGameJob;});
    // Back to the parent folder for the replayed-refresh scenarios.
    await evaluate(name=>{[...document.querySelectorAll('.game-files-location .btn')]
        .find(b=>b.textContent===name)?.click();},path.basename(browsePath));
    await waitFor(()=>[...document.querySelectorAll('.game-files-row')]
        .some(r=>portablePath(r.dataset.path)?.endsWith('/DetailA')),'parent listing for replay checks');
    // C-03h stale replay: a deferred same-folder refresh that lands after the
    // user moved on must not restore the older task's summary/detail.
    fs.mkdirSync(path.join(browsePath,'ReplayA'),{recursive:true});
    fs.mkdirSync(path.join(browsePath,'ReplayB'),{recursive:true});
    fs.writeFileSync(path.join(extD,'PasteOne.bin'),'replay-paste');
    fs.writeFileSync(path.join(extC,'ReplayDrop.bin'),'replay-drop');
    await evaluate(()=>gameFilesView.refresh());
    await waitFor(()=>[...document.querySelectorAll('.game-files-row')]
        .some(r=>portablePath(r.dataset.path)?.endsWith('/ReplayB')),'replay rows visible');
    await evaluate((roms,c,d)=>{
        window.__extC=c;
        window.__extD=d;
        window.__foCalls=[];
        window.__romsReqs=0;
        window.__roms=roms;
        window.__failReplay=false;
        window.__holdRoms=true;
        const real=window.desktopRequest;
        window.__realDR6=real;
        window.desktopRequest=(route,payload)=>{
            if(route==='/api/game-files/file-ops')window.__foCalls.push(payload.action);
            if(route.startsWith('/api/game-files/directory?path=')){
                const dir=decodeURIComponent(route.split('path=')[1]);
                if(portablePath(dir)===portablePath(window.__roms)&&window.__holdRoms){window.__romsReqs+=1;
                    if(window.__romsReqs===1)
                        return new Promise(r=>{window.__navReady=()=>r(real(route,payload));});
                    if(window.__romsReqs===2){
                        if(window.__failReplay)return Promise.reject(new Error('disk gone'));
                        return new Promise(r=>{window.__rfReady=()=>r(real(route,payload));});
                    }
                }
            }
            return real(route,payload);
        };
    },browsePath,extC,extD);
    // Enter ReplayA, then start a parent navigation whose response is held.
    await evaluate(()=>{[...document.querySelectorAll('.game-files-row')]
        .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/ReplayA'))?.querySelector('.btn')?.click();});
    await waitFor(()=>document.querySelector('.game-files-location [aria-current]')?.textContent==='ReplayA','inside ReplayA');
    await evaluate(()=>document.querySelector('.game-files-toolbar button[aria-label*="Parent"],'+
        '.game-files-toolbar button[aria-label*="上级"]')?.click());
    await waitFor(()=>Boolean(window.__navReady),'parent navigation held');
    // The old view is still operable: paste runs against ReplayA while the
    // navigation response is outstanding.
    await evaluate(()=>{
        gameFilesClipboard={root:document.getElementById('retroarch_root').value,
            items:[{path:window.__extD+'/PasteOne.bin',name:'PasteOne.bin',folder:false}]};
        document.querySelector('.game-files-toolbar button[aria-label="Paste"]:not([disabled])')?.click();
    });
    await waitFor(()=>document.querySelector('.game-files-status').textContent.match(/Pasted|已粘贴/),'replay paste done');
    await evaluate(()=>window.__navReady());   // parent list lands: ReplayA + ReplayB
    await waitFor(()=>Boolean(window.__rfReady),'deferred parent refresh issued');
    // Move on to ReplayB and finish a newer import before the old refresh returns.
    await evaluate(()=>{[...document.querySelectorAll('.game-files-row')]
        .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/ReplayB'))?.querySelector('.btn')?.click();});
    await waitFor(()=>document.querySelector('.game-files-location [aria-current]')?.textContent==='ReplayB','inside ReplayB');
    await evaluate(()=>{
        window.__calls=[];
        window.runGameJob=(route,payload)=>{const e={payload,finished:false};window.__calls.push(e);
            return new Promise(r=>{window.__gDone=()=>{e.finished=true;r({id:'x',result:{
                copied:['ReplayDrop.bin'],replaced:[],skipped:[],failed:[],remaining:[],kept:[],
                leftovers:[{name:'h1.sfc',path:'/h-ret/p1',reason:'写入中断，路径待核对'},{name:'h2.sfc',path:'/h-ret/p2',reason:'写入中断，路径待核对'}],
                written:[]}});};});};
        const t=document.querySelector('.game-files-table');
        t.dispatchEvent(new Event('dragover',{bubbles:true}));
        const drop=new Event('drop',{bubbles:true});
        Object.defineProperty(drop,'timeStamp',{value:1501});
        Object.defineProperty(drop,'dataTransfer',{value:{
            files:[{name:'x'}],getData:tt=>tt==='org.plcn.dropid'?'rep-n':'',types:['Files']}});
        t.dispatchEvent(drop);
        gameFilesDropSource({nonce:'rep-n',paths:[window.__extC+'/ReplayDrop.bin']});
    });
    await waitFor(()=>window.__calls?.length===1,'replay import submitted');
    await evaluate(()=>window.__gDone());
    await waitFor(()=>document.querySelector('.game-files-status').textContent.includes('Copied'),'new import result shown');
    await waitFor(()=>document.querySelector('.game-files-status').textContent.includes('/h-ret/p2'),'leftover path named in the status');
    // Now the stale replayed refresh returns — nothing may be restored.
    await evaluate(()=>window.__rfReady());
    await new Promise(resolve=>setTimeout(resolve,400));
    assert.equal(await evaluate(()=>document.querySelector('.game-files-location [aria-current]')?.textContent),'ReplayB','still inside ReplayB');
    assert.equal(await evaluate(()=>document.querySelector('.game-files-status').textContent.includes('Copied')),true,'new import summary kept');
    assert.equal(await evaluate(()=>document.querySelector('.game-files-status').textContent.includes('Pasted')),false,'stale paste summary not restored');
    assert.equal(await evaluate(()=>document.querySelector('.game-files-status').textContent.includes('/h-ret/p2')),true,'import summary kept');
    assert.equal(await evaluate(()=>window.__foCalls.filter(a=>a==='copy').length),1,'paste submitted once');
    assert.equal(await evaluate(()=>window.__calls.filter(c=>c.payload.action==='add').length),1,'import submitted once');
    // C-03h read error: a still-valid replayed refresh that fails keeps the
    // error visible — the deferred restore must not overwrite it.
    fs.mkdirSync(path.join(browsePath,'FailA'),{recursive:true});
    fs.writeFileSync(path.join(extD,'PasteTwo.bin'),'replay-paste-2');
    await evaluate(()=>{
        window.__holdRoms=false;   // let the plain parent navigation through
        window.__romsReqs=0;
        window.__navReady=null;
        window.__rfReady=null;
        window.__failReplay=true;
        window.runGameJob=window.__origRunGameJob;
    });
    await evaluate(name=>{[...document.querySelectorAll('.game-files-location .btn')]
        .find(b=>b.textContent===name)?.click();},path.basename(browsePath));
    await waitFor(()=>[...document.querySelectorAll('.game-files-row')]
        .some(r=>portablePath(r.dataset.path)?.endsWith('/FailA')),'fail target row visible');
    await evaluate(()=>{window.__holdRoms=true;window.__romsReqs=0;});
    await evaluate(()=>{[...document.querySelectorAll('.game-files-row')]
        .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/FailA'))?.querySelector('.btn')?.click();});
    await waitFor(()=>document.querySelector('.game-files-location [aria-current]')?.textContent==='FailA','inside FailA');
    await evaluate(()=>document.querySelector('.game-files-toolbar button[aria-label*="Parent"],'+
        '.game-files-toolbar button[aria-label*="上级"]')?.click());
    await waitFor(()=>Boolean(window.__navReady),'fail-branch navigation held');
    await evaluate(()=>{
        gameFilesClipboard={root:document.getElementById('retroarch_root').value,
            items:[{path:window.__extD+'/PasteTwo.bin',name:'PasteTwo.bin',folder:false}]};
    });
    await waitFor(()=>{
        const paste=document.querySelector('.game-files-toolbar button[aria-label="Paste"]:not([disabled])');
        if (!paste || workbench.operation) return false;
        paste.click();
        return true;
    },'paste starts while parent navigation is held');
    await waitFor(()=>document.querySelector('.game-files-status').textContent.match(/Pasted|已粘贴/),'fail-branch paste done');
    await evaluate(()=>window.__navReady());   // parent applies → deferred refresh will reject
    await waitFor(()=>document.querySelector('.game-files-status').textContent.includes('disk gone'),'read error surfaced');
    await new Promise(resolve=>setTimeout(resolve,400));
    assert.equal(await evaluate(()=>document.querySelector('.game-files-status').textContent.includes('disk gone')),true,'read error not overwritten');
    assert.equal(await evaluate(()=>/Pasted|已粘贴/.test(document.querySelector('.game-files-status').textContent)),true,'write summary appended to the read error');
    await evaluate(()=>{window.desktopRequest=window.__realDR6; window.runGameJob=window.__origRunGameJob;});
    // C-03j: when the refresh right after a finished write fails, the read
    // error stays in the status line and the write result is appended to it —
    // for import, paste and delete alike.
    fs.mkdirSync(path.join(browsePath,'WriteA'),{recursive:true});
    fs.mkdirSync(path.join(browsePath,'WriteB'),{recursive:true});
    fs.mkdirSync(path.join(browsePath,'WriteC'),{recursive:true});
    fs.writeFileSync(path.join(browsePath,'WriteC','Gone.bin'),'to-delete');
    fs.writeFileSync(path.join(extC,'WriteDrop.bin'),'write-drop-bytes');
    fs.mkdirSync(path.join(extD,'WritePack'),{recursive:true});
    fs.writeFileSync(path.join(extD,'WritePack','p1.bin'),'p1');
    // The fail-branch left the browse folder as the terminal crumb — go one
    // level up and re-enter it through the folder row.
    await evaluate(()=>{const btns=[...document.querySelectorAll('.game-files-location .btn')];
        btns[btns.length-1]?.click();});
    await waitFor(name=>[...document.querySelectorAll('.game-files-row')]
        .some(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/'+name)),
        'parent of browse lists it',path.basename(browsePath));
    await evaluate(name=>{[...document.querySelectorAll('.game-files-row')]
        .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/'+name))?.querySelector('.btn')?.click();},
        path.basename(browsePath));
    await waitFor(()=>[...document.querySelectorAll('.game-files-row')]
        .some(r=>portablePath(r.dataset.path)?.endsWith('/WriteC')),'write rows visible');
    await evaluate(()=>{
        window.__foCalls=[];
        window.__failReads=false;
        const real=window.desktopRequest;
        window.__realDR8=real;
        window.desktopRequest=(route,payload)=>{
            if(route==='/api/game-files/file-ops')window.__foCalls.push(payload.action);
            if(window.__failReads&&route.startsWith('/api/game-files/directory?'))
                return Promise.reject(new Error('disk gone'));
            return real(route,payload);
        };
    });
    // Import: real write into WriteA, then the refresh read fails.
    await evaluate(()=>{[...document.querySelectorAll('.game-files-row')]
        .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/WriteA'))?.querySelector('.btn')?.click();});
    await waitFor(()=>document.querySelector('.game-files-location [aria-current]')?.textContent==='WriteA','inside WriteA');
    await evaluate(()=>{
        window.__failReads=true;
        const t=document.querySelector('.game-files-table');
        t.dispatchEvent(new Event('dragover',{bubbles:true}));
        const drop=new Event('drop',{bubbles:true});
        Object.defineProperty(drop,'timeStamp',{value:1601});
        Object.defineProperty(drop,'dataTransfer',{value:{
            files:[{name:'x'}],getData:tt=>tt==='org.plcn.dropid'?'wri-n':'',types:['Files']}});
        t.dispatchEvent(drop);
        gameFilesDropSource({nonce:'wri-n',paths:[window.__extC+'/WriteDrop.bin']});
    });
    await waitFor(()=>document.querySelector('.game-files-status').textContent.includes('disk gone'),
        'import-fail read error surfaced');
    assert.equal(fs.readFileSync(path.join(browsePath,'WriteA','WriteDrop.bin'),'utf8'),'write-drop-bytes',
        'imported bytes landed on disk');
    assert.equal(await evaluate(()=>/Copied|已复制/.test(document.querySelector('.game-files-status').textContent)),true,
        'import summary appended to the read error');
    assert.equal(await evaluate(()=>window.__foCalls.filter(a=>a==='add').length),1,'import submitted once');
    // Paste: fake job returns a partial result; refresh fails — written
    // paths stay inspectable next to the error.
    await evaluate(name=>{window.__failReads=false;
        [...document.querySelectorAll('.game-files-location .btn')]
            .find(b=>b.textContent===name)?.click();},path.basename(browsePath));
    await waitFor(()=>[...document.querySelectorAll('.game-files-row')]
        .some(r=>portablePath(r.dataset.path)?.endsWith('/WriteB')),'parent rows after import-fail');
    await evaluate(()=>{[...document.querySelectorAll('.game-files-row')]
        .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/WriteB'))?.querySelector('.btn')?.click();});
    await waitFor(()=>document.querySelector('.game-files-location [aria-current]')?.textContent==='WriteB','inside WriteB');
    await evaluate(()=>{
        window.__failReads=true;
        window.__calls=[];
        window.runGameJob=(route,payload)=>{window.__calls.push({payload});
            return Promise.resolve({id:'x',result:{items:[
                {name:'WritePack',status:'partial',target:'WritePack',written:['WritePack/p1.bin'],error:'io stopped'},
                {name:'Other.bin',status:'copied'}],cancelled:false}});};
        gameFilesClipboard={root:document.getElementById('retroarch_root').value,
            items:[{path:window.__extD+'/WritePack',name:'WritePack',folder:true},
                   {path:window.__extD+'/WritePack/p1.bin',name:'p1.bin',folder:false}]};
        document.querySelector('.game-files-toolbar button[aria-label="Paste"]:not([disabled])')?.click();
    });
    await waitFor(()=>document.querySelector('.game-files-status').textContent.includes('disk gone'),
        'paste-fail read error surfaced');
    assert.equal(await evaluate(()=>document.querySelector('.game-files-status').textContent.includes('WritePack/p1.bin')),true,
        'partial written paths named in the summary');
    assert.equal(await evaluate(()=>document.querySelector('.game-files-status').textContent.match(/Pasted|已粘贴/)!==null),true,
        'paste summary appended to the error');
    assert.equal(await evaluate(()=>window.__calls.length),1,'paste submitted once');
    // Delete: real file-ops removes the row; refresh fails — error stays.
    await evaluate(()=>{window.__failReads=false;window.runGameJob=window.__origRunGameJob;});
    await evaluate(name=>{[...document.querySelectorAll('.game-files-location .btn')]
        .find(b=>b.textContent===name)?.click();},path.basename(browsePath));
    await waitFor(()=>[...document.querySelectorAll('.game-files-row')]
        .some(r=>portablePath(r.dataset.path)?.endsWith('/WriteC')),'parent rows for delete');
    await evaluate(()=>{[...document.querySelectorAll('.game-files-row')]
        .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/WriteC'))?.querySelector('.btn')?.click();});
    await waitFor(()=>document.querySelector('.game-files-location [aria-current]')?.textContent==='WriteC','inside WriteC');
    await evaluate(()=>{[...document.querySelectorAll('.game-files-row')]
        .find(r=>portablePath(r.dataset.path)?.endsWith('/Gone.bin'))?.querySelector('.btn')?.click();});
    await evaluate(()=>{
        window.__failReads=true;
        document.querySelector('.game-files-toolbar button[aria-label="Delete file"]:not([disabled])')?.click();
    });
    await waitFor(()=>Boolean(document.querySelector('.game-file-delete-dialog')),'delete dialog open');
    await evaluate(()=>document.querySelector('.game-file-delete-dialog .btn:not(.btn-muted)')?.click());
    await waitFor(()=>document.querySelector('.game-files-status').textContent.includes('disk gone'),
        'delete-fail read error surfaced');
    assert.equal(fs.existsSync(path.join(browsePath,'WriteC','Gone.bin')),false,'file actually deleted');
    assert.equal(await evaluate(()=>document.querySelector('.game-files-status').textContent.includes('Gone.bin')),true,
        'delete result appended to the read error');
    assert.equal(await evaluate(()=>window.__foCalls.filter(a=>a==='delete').length),1,'delete submitted once');
    // Recovery: reads work again — navigate back; only reads, no re-writes.
    await evaluate(()=>{window.__failReads=false;window.__foCalls=[];});
    await evaluate(name=>{[...document.querySelectorAll('.game-files-location .btn')]
        .find(b=>b.textContent===name)?.click();},path.basename(browsePath));
    await waitFor(()=>[...document.querySelectorAll('.game-files-row')]
        .some(r=>portablePath(r.dataset.path)?.endsWith('/WriteA')),'parent listing recovered');
    await evaluate(()=>{[...document.querySelectorAll('.game-files-row')]
        .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/WriteA'))?.querySelector('.btn')?.click();});
    await waitFor(()=>[...document.querySelectorAll('.game-files-row')]
        .some(r=>portablePath(r.dataset.path)?.endsWith('/WriteDrop.bin')),'written file listed after recovery');
    assert.equal(await evaluate(()=>window.__foCalls.length),0,'recovery issued only reads');
    await evaluate(()=>{window.desktopRequest=window.__realDR8;window.runGameJob=window.__origRunGameJob;});
    // C-03k: a write-refresh in flight while a navigation fails — both
    // response orders keep the nav's read error and the write result.
    fs.mkdirSync(path.join(browsePath,'NavK','KSub'),{recursive:true});
    fs.mkdirSync(path.join(browsePath,'NavL','LSub'),{recursive:true});
    fs.mkdirSync(path.join(browsePath,'NavM','MSub'),{recursive:true});
    fs.writeFileSync(path.join(extC,'KDrop.bin'),'k-drop-bytes');
    fs.writeFileSync(path.join(extC,'LDrop.bin'),'l-drop-bytes');
    await evaluate(name=>{[...document.querySelectorAll('.game-files-location .btn')]
        .find(b=>b.textContent===name)?.click();},path.basename(browsePath));
    await waitFor(()=>[...document.querySelectorAll('.game-files-row')]
        .some(r=>portablePath(r.dataset.path)?.endsWith('/NavL')),'nav-fail rows visible');
    await evaluate(()=>{
        window.__foCalls=[];window.__foFull=[];
        const real=window.desktopRequest;
        window.__realDR10=real;
        window.desktopRequest=(route,payload)=>{
            if(route==='/api/game-files/file-ops'){window.__foCalls.push(payload.action);
                window.__foFull.push({dir:payload.directory,srcs:payload.sources});}
            if(route.startsWith('/api/game-files/directory?path=')){
                const dir=decodeURIComponent(route.split('path=')[1]);
                if(portablePath(dir)===portablePath(window.__holdDir)){window.__holdDir=null;
                    const sampled=real(route,payload);   // request now, deliver later
                    return new Promise(r=>{window.__refReady=()=>sampled.then(r,r);});}
                if(portablePath(dir)===portablePath(window.__navHoldDir)){window.__navHoldDir=null;
                    const sampled=real(route,payload);   // held successful navigation
                    return new Promise((r,x)=>{window.__navReady=()=>sampled.then(r,x);});}
                if(portablePath(dir)===portablePath(window.__failDir)){window.__failDir=null;
                    if(window.__failNow)return Promise.reject(new Error('folder B unreadable'));
                    return new Promise((r,x)=>{window.__navFail=()=>x(new Error('folder B unreadable'));});}
            }
            return real(route,payload);
        };
    });
    const enterDir=async name=>{
        await evaluate(n=>{[...document.querySelectorAll('.game-files-row')]
            .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/'+n))?.querySelector('.btn')?.click();},name);
        await waitFor(n=>{
            const state=gameFilesView.snapshot();
            return !state.navInFlight && !state.directoryLoading && !state.changing
                && document.querySelector('.game-files-location [aria-current]')?.textContent===n;
        },'navigation settled inside '+name,name);
    };
    const dropFiles=(...items)=>evaluate(batch=>{
        const table=document.querySelector('.game-files-table');
        for(const [file,nonce,timeStamp] of batch) {
            table.dispatchEvent(new Event('dragover',{bubbles:true}));
            const drop=new Event('drop',{bubbles:true});
            Object.defineProperty(drop,'timeStamp',{value:timeStamp});
            Object.defineProperty(drop,'dataTransfer',{value:{
                files:[{name:'x'}],getData:type=>type==='org.plcn.dropid'?nonce:'',types:['Files']}});
            table.dispatchEvent(drop);
            gameFilesDropSource({nonce,paths:[file]});
        }
    },items);
    const dropFile=(...item)=>dropFiles(item);
    // Shared per-cell verification for the two-batch matrix: exactly one
    // write — batch 1's sources into the right target — its bytes on disk,
    // batch 2's target absent.
    const assertBatchOnce=async(dir,file1,bytes,file2)=>{
        assert.equal(fs.readFileSync(path.join(browsePath,dir,file1),'utf8'),bytes,dir+' bytes on disk');
        assert.equal(fs.existsSync(path.join(browsePath,dir,file2)),false,dir+' second batch never wrote');
        assert.equal(await evaluate((d,f1)=>{const f=window.__foFull;return f.length===1
            &&portablePath(f[0].dir).endsWith('/'+d)&&f[0].srcs.some(s=>portablePath(s).endsWith('/'+f1));},dir,file1),true,
            dir+' only the first batch submitted to its target');
    };
    // Shared recovery: back to the parent listing and into the target — the
    // written file is listed, the count stays one, nothing replays.
    const recoverCheck=async(dir,file1)=>{
        await evaluate(name=>{[...document.querySelectorAll('.game-files-location .btn')]
            .find(b=>b.textContent===name)?.click();},path.basename(browsePath));
        await waitFor(d=>[...document.querySelectorAll('.game-files-row')]
            .some(r=>portablePath(r.dataset.path)?.endsWith('/'+d)),'parent listing for '+dir,dir);
        await enterDir(dir);
        await waitFor(f1=>[...document.querySelectorAll('.game-files-row')]
            .some(r=>portablePath(r.dataset.path)?.endsWith('/'+f1)),dir+' batch file listed after recovery',file1);
        assert.equal(await evaluate(()=>/expired|失效/.test(document.querySelector('.game-files-status').textContent)),false,
            dir+' no settled notice replayed on recovery');
        assert.equal(await evaluate(()=>window.__foCalls.length),1,dir+' recovery issued no extra writes');
    };
    // Order 1: nav fails first, then the stale write-refresh returns.
    await enterDir('NavK');
    await evaluate(dir=>{window.__holdDir=dir;window.__failDir=dir+'/KSub';window.__failNow=true;
        window.__refReady=null;window.__navFail=null;},browsePath+'/NavK');
    await dropFile(path.join(extC,'KDrop.bin'),'kn',1701);
    await waitFor(()=>Boolean(window.__refReady),'K write refresh held');
    assert.equal(await evaluate(()=>window.__foCalls.filter(a=>a==='add').length),1,'K import wrote once');
    await evaluate(()=>{[...document.querySelectorAll('.game-files-row')]
        .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/KSub'))?.querySelector('.btn')?.click();});
    await waitFor(()=>document.querySelector('.game-files-status').textContent.includes('folder B unreadable'),
        'KSub read error shown first');
    await evaluate(()=>window.__refReady());   // stale refresh returns after the error
    await new Promise(resolve=>setTimeout(resolve,400));
    assert.equal(await evaluate(()=>document.querySelector('.game-files-status').textContent.includes('folder B unreadable')),true,
        'nav read error survives the stale refresh');
    assert.equal(await evaluate(()=>/Copied|已复制/.test(document.querySelector('.game-files-status').textContent)),true,
        'write summary appended to the error');
    assert.equal(fs.readFileSync(path.join(browsePath,'NavK','KDrop.bin'),'utf8'),'k-drop-bytes','K bytes on disk');
    assert.equal(await evaluate(()=>window.__foCalls.filter(a=>a==='add').length),1,'still one write');
    // Order 2: stale refresh returns while the nav is still waiting, then
    // the nav read fails — the parked write result settles on the failure.
    await evaluate(name=>{[...document.querySelectorAll('.game-files-location .btn')]
        .find(b=>b.textContent===name)?.click();},path.basename(browsePath));
    await waitFor(()=>[...document.querySelectorAll('.game-files-row')]
        .some(r=>portablePath(r.dataset.path)?.endsWith('/NavL')),'back at parent for order 2');
    await enterDir('NavL');
    await evaluate(dir=>{window.__holdDir=dir;window.__failDir=dir+'/LSub';window.__failNow=false;
        window.__refReady=null;window.__navFail=null;},browsePath+'/NavL');
    await dropFile(path.join(extC,'LDrop.bin'),'ln',1702);
    await waitFor(()=>Boolean(window.__refReady),'L write refresh held');
    await evaluate(()=>{[...document.querySelectorAll('.game-files-row')]
        .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/LSub'))?.querySelector('.btn')?.click();});
    await waitFor(()=>Boolean(window.__navFail),'LSub navigation held');
    await evaluate(()=>window.__refReady());   // stale refresh first — result parked
    await evaluate(()=>window.__navFail());    // then the navigation fails
    await waitFor(()=>document.querySelector('.game-files-status').textContent.includes('folder B unreadable'),
        'LSub read error shown');
    assert.equal(await evaluate(()=>document.querySelector('.game-files-status').textContent.includes('folder B unreadable')),true,
        'nav error kept after parked result settled');
    assert.equal(await evaluate(()=>/Copied|已复制/.test(document.querySelector('.game-files-status').textContent)),true,
        'parked write result appended to the error');
    assert.equal(fs.readFileSync(path.join(browsePath,'NavL','LDrop.bin'),'utf8'),'l-drop-bytes','L bytes on disk');
    assert.equal(await evaluate(()=>window.__foCalls.filter(a=>a==='add').length),2,'one write per order');
    // A later successful navigation must not replay the already-settled result.
    await evaluate(name=>{[...document.querySelectorAll('.game-files-location .btn')]
        .find(b=>b.textContent===name)?.click();},path.basename(browsePath));
    await waitFor(()=>[...document.querySelectorAll('.game-files-row')]
        .some(r=>portablePath(r.dataset.path)?.endsWith('/NavL')),'parent listing after fail');
    await new Promise(resolve=>setTimeout(resolve,300));
    assert.equal(await evaluate(()=>/Copied|已复制|expired|失效/.test(document.querySelector('.game-files-status').textContent)),false,
        'settled result did not replay on the next navigation');
    assert.equal(await evaluate(()=>window.__foCalls.length),2,'no repeated writes');
    // C-03l: a second matched batch expires after the nav failure — its
    // notice must not bury the read error or the first batch's result.
    fs.writeFileSync(path.join(extC,'MDrop1.bin'),'m-drop1-bytes');
    fs.writeFileSync(path.join(extC,'MDrop2.bin'),'m-drop2-bytes');
    await waitFor(()=>[...document.querySelectorAll('.game-files-row')]
        .some(r=>portablePath(r.dataset.path)?.endsWith('/NavM')),'nav-m row visible');
    await enterDir('NavM');
    await evaluate(dir=>{window.__holdDir=dir;window.__failDir=dir+'/MSub';window.__failNow=true;
        window.__refReady=null;window.__navFail=null;window.__foCalls=[];window.__foFull=[];},browsePath+'/NavM');
    await dropFiles([path.join(extC,'MDrop1.bin'),'m1',1801],[path.join(extC,'MDrop2.bin'),'m2',1802]);
    await waitFor(()=>Boolean(window.__refReady),'M write refresh held');
    assert.equal(await evaluate(()=>window.__foCalls.filter(a=>a==='add').length),1,'M first batch wrote once');
    await evaluate(()=>{[...document.querySelectorAll('.game-files-row')]
        .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/MSub'))?.querySelector('.btn')?.click();});
    await waitFor(()=>document.querySelector('.game-files-status').textContent.includes('folder B unreadable'),
        'MSub read error shown first');
    await evaluate(()=>window.__refReady());   // stale refresh returns; the queue then dequeues batch 2
    await waitFor(()=>/expired|失效/.test(document.querySelector('.game-files-status').textContent),
        'expired notice appended to the read error');
    assert.equal(await evaluate(()=>document.querySelector('.game-files-status').textContent.includes('folder B unreadable')),true,
        'read error survives the expired batch notice');
    assert.equal(await evaluate(()=>/Copied|已复制/.test(document.querySelector('.game-files-status').textContent)),true,
        'first batch result kept in the line');
    await assertBatchOnce('NavM','MDrop1.bin','m-drop1-bytes','MDrop2.bin');
    await recoverCheck('NavM','MDrop1.bin');
    // C-03m: same two-batch setup but the stale refresh returns while the
    // navigation is still waiting — batch 2 expires during the wait, then
    // the nav fails; its notice must survive on the status line.
    fs.mkdirSync(path.join(browsePath,'NavN','NSub'),{recursive:true});
    fs.writeFileSync(path.join(extC,'NDrop1.bin'),'n-drop1-bytes');
    fs.writeFileSync(path.join(extC,'NDrop2.bin'),'n-drop2-bytes');
    await evaluate(name=>{[...document.querySelectorAll('.game-files-location .btn')]
        .find(b=>b.textContent===name)?.click();},path.basename(browsePath));
    await waitFor(()=>[...document.querySelectorAll('.game-files-row')]
        .some(r=>portablePath(r.dataset.path)?.endsWith('/NavN')),'nav-n row visible');
    await enterDir('NavN');
    await evaluate(dir=>{window.__holdDir=dir;window.__failDir=dir+'/NSub';window.__failNow=false;
        window.__refReady=null;window.__navFail=null;window.__foCalls=[];window.__foFull=[];},browsePath+'/NavN');
    await dropFiles([path.join(extC,'NDrop1.bin'),'n1',1901],[path.join(extC,'NDrop2.bin'),'n2',1902]);
    await waitFor(()=>Boolean(window.__refReady),'N write refresh held');
    assert.equal(await evaluate(()=>window.__foCalls.filter(a=>a==='add').length),1,'N first batch wrote once');
    await evaluate(()=>{[...document.querySelectorAll('.game-files-row')]
        .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/NSub'))?.querySelector('.btn')?.click();});
    await waitFor(()=>Boolean(window.__navFail),'NSub navigation held');
    await evaluate(()=>window.__refReady());   // stale refresh first — batch 2 expires during the wait
    await waitFor(()=>/expired|失效/.test(document.querySelector('.game-files-status').textContent),
        'second batch reported expired while the nav waited');
    await evaluate(()=>window.__navFail());    // then the navigation fails
    await waitFor(()=>document.querySelector('.game-files-status').textContent.includes('folder B unreadable'),
        'NSub read error shown');
    await new Promise(resolve=>setTimeout(resolve,300));
    assert.equal(await evaluate(()=>document.querySelector('.game-files-status').textContent.includes('folder B unreadable')),true,
        'nav error kept after the wait-time expiry');
    assert.equal(await evaluate(()=>{const t=document.querySelector('.game-files-status').textContent;
        return /Copied|已复制/.test(t)&&/expired|失效/.test(t);}),true,
        'first result and expired feedback both kept in the line');
    await assertBatchOnce('NavN','NDrop1.bin','n-drop1-bytes','NDrop2.bin');
    await recoverCheck('NavN','NDrop1.bin');
    // C-03n cell 1 — navigation SUCCEEDS, stale refresh settles first: the
    // parked write result and the wait-time expiry notice must both be
    // inspectable after the landing.
    fs.mkdirSync(path.join(browsePath,'NavP','PSub'),{recursive:true});
    fs.writeFileSync(path.join(extC,'PDrop1.bin'),'p-drop1-bytes');
    fs.writeFileSync(path.join(extC,'PDrop2.bin'),'p-drop2-bytes');
    await evaluate(name=>{[...document.querySelectorAll('.game-files-location .btn')]
        .find(b=>b.textContent===name)?.click();},path.basename(browsePath));
    await waitFor(()=>[...document.querySelectorAll('.game-files-row')]
        .some(r=>portablePath(r.dataset.path)?.endsWith('/NavP')),'nav-p row visible');
    await enterDir('NavP');
    await evaluate(dir=>{window.__holdDir=dir;window.__navHoldDir=dir+'/PSub';
        window.__refReady=null;window.__navReady=null;window.__foCalls=[];window.__foFull=[];},browsePath+'/NavP');
    await dropFiles([path.join(extC,'PDrop1.bin'),'p1',2001],[path.join(extC,'PDrop2.bin'),'p2',2002]);
    await waitFor(()=>Boolean(window.__refReady),'P write refresh held');
    assert.equal(await evaluate(()=>window.__foCalls.filter(a=>a==='add').length),1,'P first batch wrote once');
    await evaluate(()=>{[...document.querySelectorAll('.game-files-row')]
        .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/PSub'))?.querySelector('.btn')?.click();});
    await waitFor(()=>Boolean(window.__navReady),'PSub navigation held');
    await evaluate(()=>window.__refReady());   // stale refresh first — write parks, batch 2 expires in the wait
    await waitFor(()=>/expired|失效/.test(document.querySelector('.game-files-status').textContent),
        'P second batch reported expired while the nav waited');
    await evaluate(()=>window.__navReady());   // then the navigation lands
    await waitFor(()=>document.querySelector('.game-files-location [aria-current]')?.textContent==='PSub',
        'P landed in the new directory');
    await waitFor(()=>/expired|失效/.test(document.querySelector('.game-files-status').textContent),
        'P expired feedback kept in the status line');
    assert.equal(await evaluate(()=>document.querySelector('.game-files-status').textContent.includes('Copied')),true,
        'P first batch summary restored after the landing');
    await assertBatchOnce('NavP','PDrop1.bin','p-drop1-bytes','PDrop2.bin');
    await recoverCheck('NavP','PDrop1.bin');
    // C-03n cell 2 — navigation SUCCEEDS and lands first: the write summary
    // arrives via the stale refresh, then batch 2 expires — the notice must
    // not bury the first batch's result.
    fs.mkdirSync(path.join(browsePath,'NavQ','QSub'),{recursive:true});
    fs.writeFileSync(path.join(extC,'QDrop1.bin'),'q-drop1-bytes');
    fs.writeFileSync(path.join(extC,'QDrop2.bin'),'q-drop2-bytes');
    await evaluate(name=>{[...document.querySelectorAll('.game-files-location .btn')]
        .find(b=>b.textContent===name)?.click();},path.basename(browsePath));
    await waitFor(()=>[...document.querySelectorAll('.game-files-row')]
        .some(r=>portablePath(r.dataset.path)?.endsWith('/NavQ')),'nav-q row visible');
    await enterDir('NavQ');
    await evaluate(dir=>{window.__holdDir=dir;window.__navHoldDir=dir+'/QSub';
        window.__refReady=null;window.__navReady=null;window.__foCalls=[];window.__foFull=[];},browsePath+'/NavQ');
    await dropFiles([path.join(extC,'QDrop1.bin'),'q1',2101],[path.join(extC,'QDrop2.bin'),'q2',2102]);
    await waitFor(()=>Boolean(window.__refReady),'Q write refresh held');
    assert.equal(await evaluate(()=>window.__foCalls.filter(a=>a==='add').length),1,'Q first batch wrote once');
    await evaluate(()=>{[...document.querySelectorAll('.game-files-row')]
        .find(r=>r.dataset.folder==='true'&&portablePath(r.dataset.path).endsWith('/QSub'))?.querySelector('.btn')?.click();});
    await waitFor(()=>Boolean(window.__navReady),'QSub navigation held');
    await evaluate(()=>window.__navReady());   // the navigation lands first
    await waitFor(()=>document.querySelector('.game-files-location [aria-current]')?.textContent==='QSub',
        'Q landed before the stale refresh');
    await evaluate(()=>window.__refReady());   // stale refresh — write result lands, batch 2 then expires
    await waitFor(()=>/expired|失效/.test(document.querySelector('.game-files-status').textContent),
        'Q second batch reported expired');
    await waitFor(()=>{const t=document.querySelector('.game-files-status').textContent;
        return /Copied|已复制/.test(t)&&/expired|失效/.test(t);},'Q both feedbacks kept in the status line');
    await assertBatchOnce('NavQ','QDrop1.bin','q-drop1-bytes','QDrop2.bin');
    await recoverCheck('NavQ','QDrop1.bin');
    await evaluate(()=>{window.desktopRequest=window.__realDR10;window.runGameJob=window.__origRunGameJob;});
    await evaluate(()=>{document.getElementById('system_name').value='Nintendo - Super Nintendo Entertainment System';});
    await evaluate(dir=>openGameImport(dir,{autoPick:'files'}),browsePath);
    await waitFor(()=>document.querySelector('#gm-pick-files'),'game import loaded');
    await waitFor(()=>document.querySelector('#gm-sources')?.textContent.includes('Imported demo.sfc'),'files auto-picked on open');
    assert.equal(await evaluate(()=>document.querySelector('#gm-destination-fields').hidden),true);
    assert.equal(await evaluate(()=>document.querySelector('#gm-dialog header button').getAttribute('aria-label')),'Cancel');
    await screenshot('02-game-import-empty');
    await waitFor(()=>gameManagement.preview && !document.querySelector('#gm-apply').disabled,'first analysis ready');
    const initialAnalysis = await evaluate(()=>gameManagement.analysisToken);
    await click('#gm-pick-files');
    await waitFor(token=>gameManagement.analysisToken > token && gameManagement.preview
        && !document.querySelector('#gm-apply').disabled
        && document.querySelector('#gm-apply').textContent==='Import 1 game','new selection analyzed',initialAnalysis);
    await click('#gm-change-destination');
    await waitFor(()=>!document.querySelector('#gm-destination-fields').hidden,'destination fields opened');
    await screenshot('02-game-import-destination');
    await evaluate(libraryPath=>{const input=document.querySelector('#gm-destination');input.value=libraryPath+'/Roms/SNES';input.dispatchEvent(new Event('input',{bubbles:true}));},libraryPath);
    await waitFor(()=>document.querySelector('#gm-apply').disabled,'destination change invalidates analysis');
    await waitFor(()=>!gameManagement.busy&&!document.querySelector('#gm-apply').hidden
        && document.querySelector('#gm-apply').textContent==='Import 1 game','destination re-analysis ready');
    assert.equal(await evaluate(()=>document.querySelectorAll('dialog[open]').length),0);
    await evaluate(()=>{gameManagement.setup.android=true;document.querySelector('#gm-android').value='';gmInvalidate();gmAutoAnalyze();});
    await waitFor(()=>document.querySelector('#gm-android').getAttribute('aria-invalid')==='true','missing Android launch directory guidance');
    assert.equal(await evaluate(()=>document.querySelector('#gm-apply').hidden),false);
    assert.equal(await evaluate(()=>document.querySelector('#gm-apply').disabled),true);
    assert.equal(await evaluate(()=>document.activeElement.id),'gm-android');
    await screenshot('02-game-import-missing-launch-folder');
    await evaluate(()=>{const input=document.querySelector('#gm-android');input.value='/storage/CARD/Roms/SNES';input.dispatchEvent(new Event('input',{bubbles:true}));});
    await waitFor(()=>!gameManagement.busy&&!document.querySelector('#gm-apply').disabled,'launch directory restores import action');
    await screenshot('02-game-import-preview');
    await click('#gm-apply');
    await waitFor(()=>document.querySelector('#gm-status').textContent.startsWith('Added 1 entries')&&!workbench.operation,'import completed');
    await waitFor(()=>gameLibrary.data?.items.length===2,'new game visible');
    assert.equal(await evaluate(()=>document.querySelector('#gm-fields').hidden),true);
    assert.equal(await evaluate(visible,'#gm-view-games'),true);
    assert.equal(await evaluate(visible,'#gm-add-more'),true);
    assert.equal(await evaluate(visible,'#gm-complete-metadata'),true);
    await screenshot('02-game-import-complete');
    assert.equal(fs.readFileSync(path.join(libraryPath,'Roms/SNES/Imported demo.sfc'),'utf8'),'game import fixture');
    await click('#gm-view-games');
    await click('#game-view-grid');
    await click('#game-library-grid [data-game-card="1"] .game-card-open');
    await waitFor(()=>gameInspector.details,'imported game details');
    await click('#inspector-locate-file');
    await waitFor(()=>document.querySelector('.game-files-rows [aria-pressed="true"]')?.textContent.includes('Imported demo.sfc'),'located ROM selected');
    await click('.game-files-toolbar button[aria-label="Delete file"]');
    await waitFor(()=>document.querySelector('.game-file-delete-dialog')?.textContent.includes('Imported demo.sfc'),'delete dialog rendered');
    await click('.game-file-delete-dialog button.btn-muted');
    await click('.game-files-header button');
    const beforeRomUpdate=fs.readFileSync(path.join(libraryPath,'playlists/Nintendo - Super Nintendo Entertainment System.lpl'));
    await click('#inspector-actions-menu > summary');
    await click('#inspector-update-rom');
    await waitFor(()=>Boolean(gameInspector.romPlan),'ROM update prepared');
    await screenshot('02-rom-update-preview');
    await click('#inspector-rom-confirm');
    await waitFor(()=>!workbench.operation,'ROM update applied');
    assert.equal(fs.readFileSync(path.join(libraryPath,'Roms/SNES/Imported demo.sfc'),'utf8'),'new version fixture');
    assert.deepEqual(fs.readFileSync(path.join(libraryPath,'playlists/Nintendo - Super Nintendo Entertainment System.lpl')),beforeRomUpdate);
    await screenshot('02-rom-updated');
    await click('#game-inspector .inspector-close');
    assert.equal(await evaluate(()=>document.querySelector('#game-selection-toolbar').hidden),false);
    assert.equal(await evaluate(()=>document.querySelector('#game-selection-toolbar').classList.contains('has-status')),true);
    await click('#game-library-grid [data-game-card="1"] .game-card-select');
    await waitFor(()=>!document.querySelector('#game-selection-toolbar').hidden,'selection toolbar shown after select');
    await screenshot('02-games-selection');
    await click('#game-selection-complete');
    await waitFor(()=>!document.querySelector('#action-toast').hidden&&!workbench.operation,'selected metadata completion finished');
    await click('#action-toast-details');
    await waitFor(()=>Boolean(workbench.previewKey)&&!workbench.operation,'selected review preview');
    assert.equal(await evaluate(()=>currentChanges.length),1);
    assert.equal(await evaluate(()=>currentChanges[0].index),1);
    await click('#option-write-names');
    await waitFor(()=>Boolean(workbench.previewKey)&&!workbench.operation,'selected scope retained after option change');
    assert.equal(await evaluate(()=>currentChanges.length),1);
    assert.equal(await evaluate(()=>currentChanges[0].index),1);
    await click('#option-write-names');
    await waitFor(()=>Boolean(workbench.previewKey)&&!workbench.operation,'selected name completion restored');
    await evaluate(()=>invalidateWorkbenchPreview());
    await waitFor(()=>gameLibrary.data?.items.length===2,'return to graphical library');
    await click('#game-view-grid');
    await click('#game-library-grid [data-game-card="1"] .game-card-select');
    await click('#game-selection-actions > summary');
    await click('#game-selection-remove');
    await waitFor(()=>!gameManagement.busy&&!document.querySelector('#gm-apply').hidden,'remove preview');
    assert.equal(await evaluate(()=>document.querySelector('#gm-results').querySelectorAll('strong').length),1);
    await screenshot('02-game-removal-preview');
    await click('#gm-apply');
    await waitFor(()=>document.querySelector('#gm-status').textContent.startsWith('Done:')&&!workbench.operation,'removal completed');
    assert.equal(fs.existsSync(path.join(libraryPath,'Roms/SNES/Imported demo.sfc')),true);
    await click('#gm-dialog header button');
    await waitFor(()=>gameLibrary.data?.items.length===1,'imported game removed from list');
    await click('#back-to-systems');
    await click('#overview-scan-entry');
    // Loading the storage choices moves the footer of the centered dialog.
    await waitFor(()=>document.querySelector('#auto-scan-dialog').open
        && !document.querySelector('#auto-scan-start').disabled, 'storage ready for manual scan');
    await click('#auto-scan-dialog footer button[onclick="openContentScan()"]');
    await waitFor(()=>document.querySelector('#content-scan-dialog').open
        && !document.querySelector('#content-scan-fields').disabled,'English manual setup loaded');
    assert.equal(await evaluate(()=>document.querySelector('#content-scan-title').textContent),'Add games manually');
    assert.doesNotMatch(await evaluate(()=>document.querySelector('#content-scan-dialog footer').innerText),/\p{Script=Han}/u);
    assert.doesNotMatch(await evaluate(()=>document.querySelector('#content-scan-recommendation').textContent),/\p{Script=Han}/u);
    await screenshot('02-english-manual-add');
    await click('#content-scan-close');
    await click('#auto-scan-dialog header > button');
    await screenshot('02-one-click-complete-en');
    await evaluate(() => document.querySelector('#choose-image-directory').click());
    assert.equal(await evaluate(() => document.querySelector('label[for="thumbnails_override"]').textContent), 'Artwork folder (optional override)');
    await screenshot('02-dark-en-path-settings');
    await click('#desktop-close');
    await waitFor(() => !document.querySelector('#desktop-dialog').open, 'closed path settings');
    await evaluate(()=>toggleUILanguage());
    await evaluate(()=>toggleTheme());

    await click('#library-all-systems');
    assert.equal(await evaluate(() => document.querySelector('#library-all-systems').getAttribute('aria-pressed')), 'true');
    assert.equal(await evaluate(() => document.querySelector('#workspace-title').textContent), '游戏库');
    assert.equal(await evaluate(visible, '#game-library'), false);
    const playlistFiles = () => Object.fromEntries(fs.readdirSync(libraryPath + '/playlists')
        .filter(name => name.endsWith('.lpl'))
        .map(name => [name, fs.readFileSync(libraryPath + '/playlists/' + name)]));
    const beforeRun = playlistFiles();
    // The overview response replaces its action button. Start this cancellation
    // scenario after that read settles, rather than clicking a retiring node.
    await waitFor(() => !workbenchOverview.loading && !workbench.operation, 'settled overview before completion');
    await click('#overview-complete-button');
    await waitFor(() => batchRunJobId, 'all-systems run started');
    assert.equal(await evaluate(visible, '#completion-cancel'), true);
    await click('#completion-cancel');
    await waitFor(() => document.querySelector('#action-toast-text').textContent.includes('已取消'), 'cancelled completion toast');
    assert.deepEqual(playlistFiles(), beforeRun);
    await screenshot('02-all-systems-cancelled');
    await click('#action-toast-close');
    assert.equal(await evaluate(visible, '#game-library'), false);
    assert.equal(await evaluate(() => document.querySelector('#library-all-systems').getAttribute('aria-pressed')), 'true');
    await evaluate(() => { runAllSystemsCompletion(); });
    await waitFor(() => /^已完成 \d+\/\d+ 个列表，补全 \d+ 个游戏/.test(document.querySelector('#action-toast-text').textContent), 'completed all-systems toast');
    assert.equal(await evaluate(visible, '#action-toast-undo'), false);
    assert.equal(await evaluate(visible, '#action-toast-details'), true);
    await screenshot('02-all-systems-done');
    await waitFor(() => !workbench.operation, 'all-systems run finished');
    assert.notDeepEqual(playlistFiles(), beforeRun);
    await click('#action-toast-details');
    await waitFor(() => document.querySelector('#desktop-dialog').open
        && document.querySelector('#desktop-content [data-job-id]'), 'details opens completion history');
    await evaluate(() => [...document.querySelectorAll('#desktop-content h3')]
        .find(h => h.textContent === '本次运行的补全')?.scrollIntoView({block: 'center'}));
    await screenshot('02-tasks-recent-completions');
    await click('#desktop-close');
    await evaluate(()=>toggleTheme());
    await evaluate(()=>toggleUILanguage());
    await evaluate(() => { runAllSystemsCompletion(); });
    await waitFor(() => /^Finished \d+\/\d+ playlist/.test(document.querySelector('#action-toast-text').textContent), 'English all-systems toast');
    await screenshot('02-dark-en-all-systems-done');
    await waitFor(() => !workbench.operation, 'English run finished');
    await evaluate(()=>toggleUILanguage());
    await evaluate(()=>toggleTheme());
    await click(system);
    await waitFor(() => document.querySelector('#workspace-title')?.textContent.includes('SNES')
        && document.querySelector('#game-library')?.getAttribute('aria-busy') === 'false'
        && document.querySelector('#game-library-grid .game-cover-card'), 'SNES reselected for preview');
    // Completion kept the translated name; rename back so the preview has a proposal.
    await click('#game-library-grid .game-card-open');
    await waitFor(()=>Boolean(gameInspector.details),'inspector for rename');
    await click('#inspector-edit-name');
    await evaluate(()=>{const input=document.querySelector('#inspector-name');input.value='My Shadowrun';input.dispatchEvent(new Event('input',{bubbles:true}));});
    await click('#inspector-save');
    await waitFor(()=>gameLibrary.data?.items[0]?.label==='My Shadowrun','name reset before preview');
    await click('#inspector-close');
    await evaluate(() => previewTask());
    await waitFor(() => !document.querySelector('#option-download-artwork').disabled
        && document.querySelector('#preview-table-body .new-label-text')?.textContent === '暗影狂奔', 'default preview');
    assert.equal(await evaluate(() => document.querySelector('#option-write-names').checked && document.querySelector('#option-download-artwork').checked), true);
    await click('#option-download-artwork');
    await waitFor(() => document.querySelector('#workspace-title')?.textContent === 'SNES · 修复预览'
        && document.querySelector('#preview-table-body .new-label-text')?.textContent === '暗影狂奔'
        && !document.querySelector('#apply-button').disabled, 'actionable translated preview');
    assert.equal(await evaluate(visible, '#preview-area'), true);
    assert.equal(await evaluate(visible, '#apply-button'), true);
    assert.equal(await evaluate(() => document.querySelectorAll('#preview-table-body tr').length), 1);
    assert.equal(await evaluate(() => document.querySelectorAll('#preview-table-body input').length), 0);
    assert.equal(await evaluate(() => document.querySelectorAll('#preview-table-body .replace-artwork').length), 1);
    assert.equal(await evaluate(() => document.querySelectorAll('#preview-table-body .mini-btn, #preview-table-body .link-preview').length), 0);
    assert.equal(await evaluate(() => document.querySelector('#preview-table-body .name-secondary').textContent), 'Shadowrun (USA).sfc');
    assert.equal(await evaluate(() => document.querySelector('#preview-table-body .name-secondary').title), '/roms/snes/Shadowrun (USA).sfc');
    await click('#preview-table-body .name-secondary');
    assert.equal(await evaluate(() => document.querySelector('#inspector-panel')), null);
    assert.equal(await evaluate(() => document.querySelector('#preview-button').textContent), '重新预览');
    assert.equal(await evaluate(visible, '#completion-entry-note'), false);
    assert.equal(await evaluate(() => document.querySelector('#apply-button').textContent), '确认应用 1 项');
    assert.equal(await evaluate(visible, '#apply-summary-panel'), true);
    assert.equal(await evaluate(() => document.querySelector('#apply-summary-text').textContent.includes('修改名称 1 项')), true);
    assert.equal(await evaluate(() => document.querySelector('#confirm-apply-button')), null);
    assert.equal(await evaluate(() => document.querySelector('#preview-plan-scope').textContent.includes('保留游戏文件与单项核心')), true);
    assert.equal(await evaluate(() => document.querySelector('#preview-table-body .preview-identity').textContent), '精确名称匹配');
    assert.equal(await evaluate(() => {
        const label = document.querySelector('#preview-table-body .preview-identity');
        return label.getBoundingClientRect().bottom <= label.closest('td').getBoundingClientRect().bottom;
    }), true, 'identity evidence must fit within its table cell');
    await screenshot('03-preview');
    await click('#preview-table-body .new-label-text');
    await send('Input.insertText', {text: '取消的名称'});
    await send('Input.dispatchKeyEvent', {type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27});
    await send('Input.dispatchKeyEvent', {type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27});
    assert.equal(await evaluate(() => document.querySelector('#preview-table-body .new-label-text').textContent), '暗影狂奔');
    await click('#preview-table-body .new-label-text');
    await send('Input.insertText', {text: '暗影狂奔（校对）'});
    await send('Input.dispatchKeyEvent', {type: 'keyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13});
    await send('Input.dispatchKeyEvent', {type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13});
    assert.equal(await evaluate(() => document.querySelector('#preview-table-body .new-label-text').textContent), '暗影狂奔（校对）');
    await click('#preview-table-body .thumb-source-text');
    await send('Input.insertText', {text: 'Shadowrun (Japan)'});
    await click('#workspace-title');
    assert.equal(await evaluate(() => document.querySelector('#preview-table-body .thumb-source-text').textContent), 'Shadowrun (Japan)');
    assert.equal(await evaluate(() => document.querySelector('#preview-table-body .cover-status').textContent), '本次不处理');
    await screenshot('03-preview-edited');

    await click('#browse-games-button');
    await evaluate(() => document.querySelector('#choose-image-directory').click());
    assert.equal(await evaluate(() => document.activeElement.id), 'thumbnails_override');
    const override = path.join(libraryPath, '自定义图片');
    fs.mkdirSync(override);
    await send('Input.insertText', {text: override});
    await click('#desktop-close');
    await waitFor(() => !document.querySelector('#desktop-dialog').open
        && document.querySelector('#game-library').getAttribute('aria-busy') === 'false', 'saved image override');
    assert.equal(await evaluate(visible, '#image-directory-notice'), false);
    const gba = '.playlist-system-tab[aria-label="Nintendo - Game Boy Advance"]';
    await click(gba);
    await waitFor(() => document.querySelector('#workspace-title').textContent.includes('GBA')
        && document.querySelector('#game-library').getAttribute('aria-busy') === 'false', 'GBA with shared image override');
    assert.equal(await evaluate(() => document.querySelector('#thumbnails_override').value), override);
    assert.equal(await evaluate(visible, '#image-directory-notice'), false);
    await send('Page.reload');
    await waitFor(() => document.querySelector('#library-onboarding')?.getAttribute('aria-busy') === 'false', 'reloaded home');
    await click('#settings-button');
    await click('#settings-local-open');
    await waitFor(() => document.querySelectorAll('.playlist-system-tab').length === 3
        && !document.querySelector('#library-all-systems').disabled, 'reopened library systems');
    await click(system);
    await waitFor(() => document.querySelector('#game-library')?.getAttribute('aria-busy') === 'false'
        && document.querySelector('#game-library-grid .game-cover-card, #game-library-rows tr'), 'reopened library');
    assert.equal(await evaluate(() => document.querySelector('#thumbnails_override').value), override);
    assert.equal(await evaluate(visible, '#image-directory-notice'), false);

    const detected = path.join(libraryPath, 'thumbnails');
    fs.mkdirSync(detected);
    await click('#workbench-device');
    await evaluate(() => { const input = document.querySelector('#thumbnails_override'); input.focus(); input.select(); });
    await send('Input.dispatchKeyEvent', {type: 'keyDown', key: 'Backspace', code: 'Backspace', windowsVirtualKeyCode: 8});
    await send('Input.dispatchKeyEvent', {type: 'keyUp', key: 'Backspace', code: 'Backspace', windowsVirtualKeyCode: 8});
    await click('#scan-device-btn');
    await waitFor(dir => !document.querySelector('#desktop-dialog').open
        && currentDeviceScan?.directories?.thumbnails === dir
        && fetch('/api/config').then(r => r.json())
            .then(c => c.thumbnails_override === '' && c.thumbnails_dir === dir), 'detected artwork folder', detected);
    const config = await evaluate(async () => (await fetch('/api/config')).json());
    assert.equal(config.thumbnails_override, '');
    assert.equal(config.thumbnails_dir, detected);
    await click(system);
    await waitFor(() => document.querySelector('#workspace-title').textContent.includes('SNES')
        && document.querySelector('#game-library').getAttribute('aria-busy') === 'false'
        && document.querySelector('#game-library-grid .game-cover-card, #game-library-rows tr'), 'SNES with artwork directory');
    assert.equal(await evaluate(visible, '#image-directory-notice'), false);
    await click('#game-view-list');
    assert.equal(await evaluate(() => document.querySelector('#game-library-rows .game-image-placeholder').getAttribute('aria-label')), '缺封面');
    assert.equal(await evaluate(() => document.querySelectorAll('#game-library-rows .artwork-chip').length), 0);
    await screenshot('04-auto-artwork');
    const boxFile = path.join(detected, 'Nintendo - Super Nintendo Entertainment System', 'Named_Boxarts', 'Shadowrun (USA).png');
    const boxBytes = Buffer.from(await evaluate(async () => Array.from(new Uint8Array(await (await fetch('/api/artwork/thumbnail?system=SNES&kind=Named_Boxarts&name=Game.png')).arrayBuffer()))));
    fs.mkdirSync(path.dirname(boxFile), {recursive:true});
    fs.writeFileSync(boxFile, boxBytes);
    await click(gba);
    await waitFor(() => document.querySelector('#game-library').getAttribute('aria-busy') === 'false', 'GBA before artwork reread');
    await click(system);
    await waitFor(() => document.querySelector('#game-library-rows img')?.naturalWidth > 0, 'list shows the available cover thumbnail');
    await screenshot('04-partial-artwork');
    fs.writeFileSync(boxFile, 'damaged test image');
    await click(gba);
    await waitFor(() => document.querySelector('#game-library').getAttribute('aria-busy') === 'false', 'GBA before damaged artwork reread');
    await click(system);
    await waitFor(() => gameLibrary.data?.items[0]?.artwork_status?.Named_Boxarts === 'invalid', 'damaged cover is detected');
    assert.equal(await evaluate(() => document.querySelector('#game-library-filter-problem').textContent.endsWith('1')), true);
    await screenshot('04-damaged-artwork');
    const snesPlaylistPath = libraryPath + '/playlists/Nintendo - Super Nintendo Entertainment System.lpl';
    const snesBefore = fs.readFileSync(snesPlaylistPath);
    await click('#games-complete-button');
    await waitFor(() => document.querySelector('#action-toast-text').textContent.startsWith('已补全'), 'direct single-system toast');
    assert.equal(await evaluate(visible, '#action-toast-undo'), false);
    await waitFor(() => !workbench.operation, 'direct run finished');
    assert.notDeepEqual(fs.readFileSync(snesPlaylistPath), snesBefore);
    await evaluate(() => previewTask());
    await waitFor(() => document.querySelector('#preview-table-body .new-label-text')?.textContent === '暗影狂奔', 'fresh preview');
    if (!await evaluate(() => document.querySelector('#option-download-artwork').checked)) {
        await click('#option-download-artwork');
        await waitFor(() => !document.querySelector('#option-write-names').disabled, 'combined preview reanalysis');
    }
    await click('#option-write-names');
    await waitFor(() => !document.querySelector('#option-write-names').disabled
        && document.querySelector('#preview-table-body .new-label-text')?.textContent === '暗影狂奔', 'artwork-only keeps current name');
    await screenshot('04-artwork-only-preview');
    await click('#option-write-names');
    await waitFor(() => !document.querySelector('#option-download-artwork').disabled, 'names restored');
    await click('#option-download-artwork');
    await waitFor(() => !document.querySelector('#option-write-names').disabled
        && document.querySelector('#preview-table-body .new-label-text')?.textContent === '暗影狂奔', 'names-only regenerated');
    await click('#preview-table-body .replace-artwork');
    await waitFor(visible, 'single-game artwork dialog', '#artwork-dialog');
    await waitFor(() => !document.querySelector('#artwork-search').disabled, 'artwork context loaded');
    assert.equal(await evaluate(visible, '#artwork-upload'), true);
    assert.equal(await evaluate(visible, '#artwork-source'), true);
    assert.equal(await evaluate(() => document.querySelector('#artwork-preview')), null);
    assert.equal(await evaluate(() => document.querySelector('#artwork-confirm').disabled), true);
    await waitFor(() => document.querySelectorAll('#artwork-results .artwork-option').length > 0, 'automatic official gallery candidates');
    assert.equal(await evaluate(() => document.querySelector('#artwork-confirm').disabled), true);
    await screenshot('05-artwork-dialog');
    await click('#artwork-results .artwork-option');
    await waitFor(() => !document.querySelector('#artwork-confirm').disabled, 'explicit candidate selection loads comparison');
    assert.equal(await evaluate(visible, '#artwork-comparison'), true);
    await screenshot('05-candidate-preview');
    await evaluate(() => { const input = document.querySelector('#artwork-source'); input.focus(); input.select(); });
    await send('Input.insertText', {text:'Unmatched example'});
    await waitFor(()=>{
        const input=document.querySelector('#artwork-source');
        const boxart=document.querySelector('#artwork-kind-Named_Boxarts');
        const search=document.querySelector('#artwork-search');
        if (input.value !== 'Unmatched example' || boxart.disabled || search.disabled) return false;
        if (!boxart.checked) boxart.click();
        search.click();
        return true;
    },'search submitted for the unmatched box art title');
    await waitFor(visible, 'no official results offers alternate source', '#artwork-secondary');
    assert.equal(await evaluate(() => document.querySelector('#artwork-confirm').disabled), true);
    await screenshot('05-no-official-match');
    await click('#artwork-close');
    assert.equal(fs.readFileSync(boxFile, 'utf8'), 'damaged test image');
    await click('#preview-table-body .new-label-text');
    await send('Input.insertText', {text: '暗影狂奔（本地）'});
    await send('Input.dispatchKeyEvent', {type:'keyDown', key:'Enter', code:'Enter', windowsVirtualKeyCode:13});
    await send('Input.dispatchKeyEvent', {type:'keyUp', key:'Enter', code:'Enter', windowsVirtualKeyCode:13});
    await click('#preview-table-body [data-save-override]');
    await waitFor(() => document.querySelector('#apply-button').disabled, 'local correction saved for reanalysis');
    const savedOverrides = await evaluate(async () => (await fetch('/api/overrides/list')).json());
    assert.equal(savedOverrides.entries.some(entry => entry.new_label === '暗影狂奔（本地）'), true);
    await screenshot('06-local-correction');
    // A separate optical fixture exercises the real read-only group endpoint and dialog.
    const discRoot = path.join(libraryPath, 'disc-samples', 'RetroArch');
    const discLists = path.join(discRoot, 'playlists'), discRoms = path.join(discRoot, 'Roms');
    fs.mkdirSync(discLists, {recursive:true}); fs.mkdirSync(discRoms, {recursive:true});
    for (const name of ['GulliverBoy Disc1.chd','GulliverBoy Disc2.chd','Game (Disc 1).bin','Game (Disc 2).chd']) fs.writeFileSync(path.join(discRoms,name),'optical metadata test fixture');
    fs.writeFileSync(path.join(discRoms,'Game (Disc 1).cue'),'FILE "Game (Disc 1).bin" BINARY\n');
    fs.writeFileSync(path.join(discRoms,'Game.m3u'),'Game (Disc 2).chd\nGame (Disc 1).cue\n');
    const discPath = path.join(discLists,'Sega - Saturn.lpl');
    fs.writeFileSync(discPath,JSON.stringify({items:['GulliverBoy Disc1.chd','GulliverBoy Disc2.chd','Game.m3u'].map(name=>({path:path.join(discRoms,name),label:name,core_path:'/cores/mednafen_saturn_libretro.so'}))}));
    const discBefore = fs.readFileSync(discPath);
    const discSaves=path.join(discRoot,'saves'),discStates=path.join(discRoot,'states');fs.mkdirSync(discSaves);fs.mkdirSync(discStates);
    fs.writeFileSync(path.join(discRoot,'retroarch.cfg'),
        `savefile_directory = "${discSaves.replaceAll('\\','/')}"\nsavestate_directory = "${discStates.replaceAll('\\','/')}"\nauto_overrides_enable = "false"\ngame_specific_options = "false"\ncore_options_path = "${path.join(discRoot,'core-options.cfg').replaceAll('\\','/')}"\n`);

    await click('#workbench-device');
    await evaluate(root=>{const input=document.querySelector('#retroarch_root');input.value=root;input.dispatchEvent(new Event('input',{bubbles:true}));},discRoot);
    previousLibraryCover = portablePath(boxFile);
    await click('#scan-device-btn');
    await waitFor(()=>!document.querySelector('#desktop-dialog').open && document.querySelectorAll('.playlist-system-tab').length===2,'optical fixture loaded');
    await click('.playlist-system-tab[aria-label="Sega - Saturn"]');
    await waitFor(()=>!document.querySelector('#game-library-discs').disabled,'optical inspection available');
    await click('#game-library-discs');
    await waitFor(()=>document.querySelectorAll('#disc-inspection-groups > details').length===2,'two optical groups');
    assert.equal(await evaluate(()=>document.querySelector('#disc-inspection-summary').textContent.includes('4 张光盘')),true);
    assert.equal(await evaluate(()=>document.querySelector('#disc-inspection-summary').textContent.includes('原列表 3 个入口')),true);
    await click('#disc-inspection-groups > details summary');
    await waitFor(()=>document.querySelectorAll('#disc-inspection-groups .disc-members li').length===2,'disc details expanded');
    await screenshot('07-disc-inspection');
    await click('#disc-inspection-close');
    assert.deepEqual(fs.readFileSync(discPath),discBefore,'inspection must not write the playlist');
    await evaluate(()=>toggleTheme());
    await click('#game-library-discs');
    await waitFor(()=>document.querySelectorAll('#disc-inspection-groups > details').length===2,'optical groups reopened');
    await evaluate(()=>document.querySelector('#disc-inspection-search').focus());
    await send('Input.insertText',{text:'Gulliver'});
    await waitFor(()=>document.querySelectorAll('#disc-inspection-groups > details').length===1,'group search by file');
    await click('#disc-inspection-groups > details summary');
    await waitFor(()=>document.querySelectorAll('#disc-inspection-groups .disc-members li').length===2,'candidate details expanded');
    assert.equal(await evaluate(()=>document.querySelector('#disc-inspection-groups').textContent.includes('候选组')),true);
    await screenshot('07-disc-inspection-dark');
    const originalGameId=await evaluate(()=>discInspection.data.entries[0].game_id);
    await click('#disc-inspection-groups .disc-group-body > button');
    await waitFor(visible,'M3U editor','#m3u-dialog');
    await click('#m3u-discs li:first-child button:last-child');
    await evaluate(()=>{const field=document.querySelector('#m3u-label');field.focus();field.select();});
    await send('Input.insertText',{text:'空想科学世界'});
    const m3uName=await evaluate(()=>document.querySelector('#m3u-filename').value);
    await click('#m3u-preview');
    await waitFor(()=>!document.querySelector('#m3u-apply').disabled,'ready M3U plan');
    assert.equal(await evaluate(()=>document.querySelector('#m3u-content').textContent),'GulliverBoy Disc2.chd\nGulliverBoy Disc1.chd\n');
    assert.deepEqual(fs.readFileSync(discPath),discBefore,'preview does not write');
    await screenshot('08-m3u-plan');
    await click('#m3u-apply');
    await waitFor(()=>!document.querySelector('#m3u-close').disabled && document.querySelector('#m3u-status').textContent.includes('已完成'),'M3U applied');
    assert.equal(JSON.parse(fs.readFileSync(discPath,'utf8')).items.length,2);
    assert.equal(fs.readFileSync(path.join(discRoms,m3uName),'utf8'),'GulliverBoy Disc2.chd\nGulliverBoy Disc1.chd\n');
    const discApplied=fs.readFileSync(discPath);
    await screenshot('08-m3u-applied');
    holdConfigSave = true;
    await click('#m3u-close');
    for(let attempt=0;!heldConfigSave&&attempt<150;attempt++)await delay(100);
    assert.ok(heldConfigSave, 'scan is waiting to save its current configuration');
    assert.equal(await evaluate(() => workbench.operation), 'scan');
    assert.equal(await evaluate(() => [...document.querySelectorAll('#scanned-playlists button')].every(button => button.disabled)), true,
        'Rebuilt navigation stays disabled until the scan finishes');
    holdConfigSave = false;
    await send('Fetch.continueRequest', {requestId:heldConfigSave});
    heldConfigSave = null;
    await waitFor(()=>!document.querySelector('#m3u-dialog').open && !document.querySelector('#disc-inspection-dialog').open && !document.querySelector('#library-all-systems').disabled,'library refreshed after M3U');
    await click('.playlist-system-tab[aria-label="Sega - Saturn"]');
    await waitFor(()=>gameLibrary.data?.items.length===2,'two launch entries after grouping');
    assert.equal(await evaluate(()=>gameLibrary.data.items[0].game_id),originalGameId);
    await evaluate(()=>toggleTheme());
    await click('#game-library-discs');
    await waitFor(()=>document.querySelectorAll('#disc-inspection-groups > details').length===2,'groups inspected after apply');
    assert.equal(fs.existsSync(path.join(discRoms,m3uName)),true);
    await click('#disc-inspection-groups > details:last-child summary');
    await waitFor(()=>document.querySelector('#disc-inspection-groups > details:last-child .disc-group-body > button'),'remaining group candidate action');
    await click('#disc-inspection-groups > details:last-child .disc-group-body > button');
    await screenshot('08-m3u-editor-light');
    await click('#m3u-close');
    await click('#disc-inspection-close');


    assert.deepEqual(fs.readFileSync(discPath),discApplied);

    // Synthetic optical sectors exercise local CHD copy conversion through the real APIs.
    const rawTrack=path.join(discRoms,'Game (Disc 1).bin'),rawCue=path.join(discRoms,'Game (Disc 1).cue');
    fs.writeFileSync(rawTrack,Buffer.alloc(2352*100));
    fs.writeFileSync(rawCue,'FILE "Game (Disc 1).bin" BINARY\n TRACK 01 MODE1/2352\n INDEX 01 00:00:00\n');
    const rawBefore=fs.readFileSync(rawTrack),cueBefore=fs.readFileSync(rawCue);
    await evaluate(()=>selectAllLibrarySystems());
    await click('#overview-tools-menu > summary');
    await click('#overview-chd-entry');
    await evaluate(directory=>{const input=document.querySelector('#storage-workspace');input.value=directory;input.dispatchEvent(new Event('input',{bubbles:true}));},discRoot);
    await click('#storage-analyze');
    await waitFor(()=>!storageTask.busy&&!document.querySelector('#storage-analysis').hidden,'CHD analysis displayed');
    assert.equal(await evaluate(()=>document.querySelectorAll('#storage-rows input:checked').length),0);
    assert.equal(await evaluate(()=>document.querySelector('#storage-convert').disabled),true);
    await click('#storage-rows input[type="checkbox"]');
    await screenshot('09-chd-analysis-light');
    const canConvert=await evaluate(()=>!document.querySelector('#storage-convert').disabled);
    if(process.env.RETROARCH_ASSISTANT_REQUIRE_CHD==='1')assert.equal(canConvert,true,'Required real chdman must be available');
    if(canConvert){
        await click('#storage-convert');
        await waitFor(()=>!storageTask.busy&&!document.querySelector('#storage-result').hidden,'CHD conversion result');
        assert.equal(await evaluate(()=>document.querySelector('#storage-result').textContent.includes('内容已比对')),true);
        const state=await evaluate(async()=>(await fetch('/api/desktop')).json());
        const operation=state.chd_operations[0];assert.equal(operation.status,'completed');
        assert.equal(fs.existsSync(operation.results[0].output),true);
        assert.equal(operation.results[0].runtime_status,'not_tested');
        await screenshot('09-chd-verified');
    }
    assert.deepEqual(fs.readFileSync(discPath),discApplied,'CHD copy conversion does not change playlist');
    assert.deepEqual(fs.readFileSync(rawTrack),rawBefore);assert.deepEqual(fs.readFileSync(rawCue),cueBefore);
    await click('#storage-close');await evaluate(()=>toggleTheme());await evaluate(()=>selectAllLibrarySystems());
    await click('#overview-tools-menu > summary');
    await click('#overview-chd-entry');await click('#storage-analyze');
    await waitFor(()=>!storageTask.busy&&!document.querySelector('#storage-analysis').hidden,'dark CHD analysis');
    await screenshot('09-chd-analysis-dark');
    if(!canConvert) await click('#storage-close');

    if(canConvert){
        const originalM3u=fs.readFileSync(path.join(discRoms,'Game.m3u'));
        assert.equal(await evaluate(()=>document.querySelector('#storage-close-history')),null);
        await evaluate(()=>openOperationHistory('chd'));
        await waitFor(()=>document.querySelector('[data-chd-operation]'),'CHD durable history');
        await screenshot('09-chd-history');
        await click('[data-chd-operation] button');
        await waitFor(()=>document.querySelector('#deploy-dialog').open,'deployment dialog');
        assert.equal(await evaluate(()=>document.querySelector('#deploy-mode').value),'copy');
        await click('#deploy-preview');await waitFor(()=>!document.querySelector('#deploy-apply').disabled,'copy preview ready');
        assert.deepEqual(fs.readFileSync(rawCue),cueBefore);await screenshot('10-chd-copy-preview');
        await click('#deploy-settings > summary');
        await evaluate(()=>{const mode=document.querySelector('#deploy-mode');mode.value='replace';mode.dispatchEvent(new Event('input',{bubbles:true}));});
        await click('#deploy-runtime summary');
        await evaluate(()=>{const version=document.querySelector('#deploy-version');version.value='synthetic browser fixture';version.dispatchEvent(new Event('input',{bubbles:true}));});
        await click('#deploy-tested');await click('#deploy-scope');
        await click('#deploy-preview');await waitFor(()=>!document.querySelector('#deploy-apply').disabled,'replacement preview ready');
        await screenshot('10-chd-replace-preview');
        await click('#deploy-apply');await waitFor(()=>!chdDeployment.busy&&document.querySelector('#deploy-status').textContent.includes('已完成'),'deployment completed');
        assert.equal(fs.existsSync(rawCue),false);assert.equal(fs.existsSync(rawTrack),false);
        assert.equal(fs.existsSync(path.join(discRoms,'Game (Disc 1).chd')),true);
        assert.equal(fs.readFileSync(path.join(discRoms,'Game.m3u'),'utf8').includes('Game (Disc 1).chd'),true);
        await screenshot('10-chd-deployed');
        await click('#deploy-close-history');await waitFor(()=>document.querySelector('[data-chd-operation]'),'CHD conversion history');
        await screenshot('10-chd-history');await click('#desktop-close');await click('#deploy-close');
    }

    // Cartridge directory analysis and real ZIP generation: separate synthetic library.
    const cartRoot=path.join(libraryPath,'rom-samples','RetroArch'),cartLists=path.join(cartRoot,'playlists'),cartRoms=path.join(cartRoot,'Roms');
    fs.mkdirSync(cartLists,{recursive:true});fs.mkdirSync(cartRoms,{recursive:true});
    const cartPaths=[];
    for(const [folder,name] of [['one','同名游戏.gba'],['two','同名游戏.gba'],['three','独立游戏.gba']]){
        const directory=path.join(cartRoms,folder);fs.mkdirSync(directory);const file=path.join(directory,name);fs.writeFileSync(file,Buffer.alloc(100000,cartPaths.length));cartPaths.push(file);
    }
    fs.writeFileSync(path.join(cartRoms,'multi.cue'),'FILE "data.bin" BINARY\n');
    const cartPlaylist=path.join(cartLists,'Nintendo - Game Boy Advance.lpl');
    fs.writeFileSync(cartPlaylist,JSON.stringify({items:cartPaths.map(file=>({path:file,label:path.basename(file),core_path:'/cores/mgba_libretro.so'}))}));
    const cartBefore=fs.readFileSync(cartPlaylist),sourceBefore=cartPaths.map(file=>fs.readFileSync(file));
    await click('#workbench-device');
    await evaluate(root=>{const input=document.querySelector('#retroarch_root');input.value=root;input.dispatchEvent(new Event('input',{bubbles:true}));},cartRoot);
    await click('#scan-device-btn');await waitFor(()=>!document.querySelector('#desktop-dialog').open&&document.querySelector('.playlist-system-tab[aria-label="Nintendo - Game Boy Advance"]'),'cartridge library loaded');
    await click('.playlist-system-tab[aria-label="Nintendo - Game Boy Advance"]');
    if(await evaluate(()=>document.body.dataset.theme==='dark'))await evaluate(()=>toggleTheme());
    await evaluate(()=>selectAllLibrarySystems());
    await click('#overview-tools-menu > summary');
    await click('#overview-rom-entry');
    await click('#rom-storage-fields > label:first-of-type button');
    await waitFor(()=>document.querySelector('#rom-storage-source').value.length>0,'native picker returned source');
    await evaluate(directory=>{const input=document.querySelector('#rom-storage-workspace');input.value=directory;input.dispatchEvent(new Event('input',{bubbles:true}));},cartRoot);
    await click('#rom-storage-analyze');
    await waitFor(()=>!romStorage.busy&&!document.querySelector('#rom-storage-analysis').hidden,'directory and cartridge ZIP analysis');
    assert.equal(await evaluate(()=>document.querySelectorAll('#rom-storage-rows [data-layout="conflict"]').length),2);
    assert.equal(await evaluate(()=>document.querySelectorAll('#rom-storage-rows [data-layout="keep"]').length),1);
    assert.equal(await evaluate(()=>document.querySelectorAll('#rom-storage-rows input:checked').length),3);
    await evaluate(()=>document.querySelector('#rom-storage-dialog').scrollTop=0);await screenshot('11-rom-layout-light');
    await click('#rom-storage-convert');await waitFor(()=>!romStorage.busy&&!document.querySelector('#rom-storage-result').hidden,'ZIP computer copies completed');
    assert.deepEqual(fs.readFileSync(cartPlaylist),cartBefore);
    for(let index=0;index<cartPaths.length;index++)assert.deepEqual(fs.readFileSync(cartPaths[index]),sourceBefore[index]);
    const romHistory=await evaluate(async()=> (await (await fetch('/api/desktop')).json()).rom_storage_operations);
    assert.equal(romHistory[0].results.length,3);assert.equal(romHistory[0].device_saved_bytes,0);
    assert.equal(new Set(romHistory[0].results.map(row=>row.output)).size,3);
    assert.equal(romHistory[0].results.every(row=>row.verification==='byte_for_byte'&&fs.existsSync(row.output)),true);
    await screenshot('11-rom-zip-result');await click('#rom-storage-close');
    await evaluate(()=>toggleTheme());await evaluate(()=>selectAllLibrarySystems());
    await click('#overview-tools-menu > summary');
    await click('#overview-rom-entry');
    await click('#rom-storage-fields > label:first-of-type button');
    await waitFor(()=>document.querySelector('#rom-storage-source').value.length>0,'source reopened');
    await click('#rom-storage-analyze');await waitFor(()=>!romStorage.busy&&!document.querySelector('#rom-storage-analysis').hidden,'dark directory analysis');
    await evaluate(()=>document.querySelector('#rom-storage-dialog').scrollTop=0);await screenshot('11-rom-layout-dark');
    assert.equal(await evaluate(()=>document.querySelector('#rom-storage-close-history')),null);
    await evaluate(()=>openOperationHistory('romStorage'));await waitFor(()=>document.querySelector('[data-rom-storage-operation]'),'ZIP durable history');
    await screenshot('11-rom-zip-history');await click('#desktop-close');await click('#rom-storage-close');

    // Stage 4B: move a synthetic CHD-only multi-disc set.
    const layoutRoot=path.join(libraryPath,'layout-samples','RetroArch'),layoutLists=path.join(layoutRoot,'playlists'),layoutRoms=path.join(layoutRoot,'Roms'),layoutNested=path.join(layoutRoms,'多盘游戏');
    for(const directory of [layoutLists,layoutNested,path.join(layoutRoot,'saves'),path.join(layoutRoot,'states')])fs.mkdirSync(directory,{recursive:true});
    const layoutDiscs=['多盘 (Disc 1).chd','多盘 (Disc 2).chd'].map(name=>path.join(layoutNested,name)),layoutM3u=path.join(layoutNested,'多盘.m3u');
    for(const file of layoutDiscs)fs.writeFileSync(file,'synthetic move fixture '+path.basename(file));
    fs.writeFileSync(layoutM3u,layoutDiscs.map(file=>path.basename(file)).join('\n')+'\n');
    const layoutPlaylist=path.join(layoutLists,'Sega - Saturn.lpl');
    fs.writeFileSync(layoutPlaylist,JSON.stringify({items:[{path:layoutM3u,label:'人工多盘名',core_path:'/cores/mednafen_saturn_libretro.so',custom:'keep'}]}));
    const flags=['auto_overrides_enable','game_specific_options','sort_savefiles_enable','sort_savefiles_by_content_enable','savefiles_in_content_dir','sort_savestates_enable','sort_savestates_by_content_enable','savestates_in_content_dir'];
    fs.writeFileSync(path.join(layoutRoot,'core-options.cfg'),'');
    fs.writeFileSync(path.join(layoutRoot,'retroarch.cfg'),flags.map(key=>key+' = "false"').join('\n')+'\n'+
        'savefile_directory = "'+path.join(layoutRoot,'saves').replaceAll('\\','/')+'"\n'+
        'savestate_directory = "'+path.join(layoutRoot,'states').replaceAll('\\','/')+'"\n'+
        'core_options_path = "'+path.join(layoutRoot,'core-options.cfg').replaceAll('\\','/')+'"\n');
    const layoutBefore=new Map([layoutPlaylist,layoutM3u,...layoutDiscs].map(file=>[file,fs.readFileSync(file)]));
    await click('#workbench-device');await evaluate(root=>{const input=document.querySelector('#retroarch_root');input.value=root;input.dispatchEvent(new Event('input',{bubbles:true}));},layoutRoot);
    await click('#scan-device-btn');await waitFor(()=>!document.querySelector('#desktop-dialog').open&&document.querySelector('.playlist-system-tab[aria-label="Sega - Saturn"]'),'layout library loaded');
    await click('.playlist-system-tab[aria-label="Sega - Saturn"]');
    if(Number(width)>1100&&await evaluate(()=>document.body.dataset.theme==='dark'))await evaluate(()=>toggleTheme());
    await evaluate(()=>selectAllLibrarySystems());
    await click('#overview-tools-menu > summary');
    await click('#overview-rom-entry');await evaluate(root=>document.querySelector('#rom-storage-source').value=root,layoutRoms);
    await click('#rom-storage-fields > label:first-of-type button');
    await waitFor(()=>document.querySelector('#rom-storage-target').value.length>0,'layout picker selected');
    await evaluate(root=>{const input=document.querySelector('#rom-storage-workspace');input.value=root;input.dispatchEvent(new Event('input',{bubbles:true}));},layoutRoot);
    await click('#rom-storage-analyze');await waitFor(()=>!romStorage.busy&&!document.querySelector('#rom-storage-analysis').hidden,'CHD and M3U layout analyzed');
    assert.equal(await evaluate(()=>document.querySelectorAll('#rom-storage-rows input:checked').length),3);
    assert.equal(await evaluate(()=>document.querySelector('#rom-storage-convert').disabled),true);
    await click('#rom-storage-relocate');await click('#relocate-preview');await waitFor(()=>!document.querySelector('#relocate-apply').disabled,'layout copy preview');
    for(const [file,bytes] of layoutBefore)assert.deepEqual(fs.readFileSync(file),bytes);
    await screenshot('12-layout-copy-preview');await click('#relocate-apply');
    await waitFor(()=>!romRelocation.busy&&document.querySelector('#relocate-status').textContent.includes('已完成'),'copy completed');
    for(const file of [layoutM3u,...layoutDiscs])assert.equal(fs.existsSync(file),true);
    await click('#relocate-settings > summary');
    await evaluate(()=>{const input=document.querySelector('#relocate-mode');input.value='replace';input.dispatchEvent(new Event('input',{bubbles:true}));});
    await evaluate(()=>{const input=document.querySelector('#relocate-version');input.value='synthetic browser fixture';input.dispatchEvent(new Event('input',{bubbles:true}));});
    await click('#relocate-tested');await click('#relocate-scope');await click('#relocate-preview');
    await waitFor(()=>!document.querySelector('#relocate-apply').disabled,'layout move preview ready');await screenshot('12-layout-move-preview');
    await click('#relocate-apply');await waitFor(()=>!romRelocation.busy&&document.querySelector('#relocate-status').textContent.includes('已完成'),'layout move completed');
    for(const file of [layoutM3u,...layoutDiscs])assert.equal(fs.existsSync(file),false);
    assert.equal(fs.readFileSync(path.join(layoutRoms,'多盘.m3u'),'utf8'),layoutDiscs.map(file=>path.basename(file)).join('\n')+'\n');
    assert.equal(JSON.parse(fs.readFileSync(layoutPlaylist,'utf8')).items[0].path.replaceAll('\\','/'),path.join(layoutRoms,'多盘.m3u').replaceAll('\\','/'));
    await screenshot('12-layout-moved');
    await click('#relocate-close');

    assert.deepEqual(errors, [], 'Page errors');
    console.log(`Browser smoke OK (${width}×${height}): home → local library → SNES → translated preview`);
}

main().catch(async error => {
    console.error(error.stack);
    fs.writeFileSync(path.join(output, 'errors.json'), JSON.stringify({error: error.message, pageErrors: errors}, null, 2));
    if (socket.readyState === WebSocket.OPEN) {
        try {
            await screenshot('failure');
            fs.writeFileSync(path.join(output, 'failure.html'), await evaluate(() => document.documentElement.outerHTML));
            fs.writeFileSync(path.join(output, 'failure-state.json'), JSON.stringify(await evaluate(() => ({
                operation:workbench.operation, previewScope:workbench.previewScope,
                playlist:document.getElementById('playlist_path').value,
                directories:currentDeviceScan?.directories, batchJob:batchRunJobId,
                workspaceOpen:gameManagement.open
            })), null, 2));
        } catch (diagnosticError) {
            console.error('Could not capture browser diagnostics:', diagnosticError.message);
        }
    }
    process.exitCode = 1;
}).finally(() => socket.close());
