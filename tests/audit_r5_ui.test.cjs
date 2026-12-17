const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

class FakeElement {
    constructor(tag, document) {
        this.tagName = tag.toUpperCase();
        this.ownerDocument = document;
        this.children = [];
        this.parentElement = null;
        this.attributes = {};
        this.dataset = {};
        this.style = {setProperty(name, value) { this[name] = value; }};
        this.hidden = false;
        this.disabled = false;
        this.value = '';
        this._text = '';
        this.className = '';
        const classes = () => new Set(this.className.split(/\s+/).filter(Boolean));
        this.classList = {
            add: (...names) => { const set = classes(); names.forEach(name => set.add(name)); this.className = [...set].join(' '); },
            remove: (...names) => { const set = classes(); names.forEach(name => set.delete(name)); this.className = [...set].join(' '); },
            toggle: (name, force) => { const on = force === undefined ? !classes().has(name) : Boolean(force); this.classList[on ? 'add' : 'remove'](name); return on; },
            contains: name => classes().has(name),
        };
    }
    append(...nodes) {
        for (const node of nodes) {
            const child = typeof node === 'string' ? this.ownerDocument.createTextNode(node) : node;
            child.parentElement?.remove?.();
            child.parentElement = this;
            this.children.push(child);
        }
    }
    replaceChildren(...nodes) {
        for (const child of this.children) child.parentElement = null;
        this.children = [];
        this._text = '';
        this.append(...nodes);
    }
    remove() {
        if (this.parentElement) this.parentElement.children.splice(this.parentElement.children.indexOf(this), 1);
        this.parentElement = null;
    }
    get lastElementChild() { return this.children[this.children.length - 1] || null; }
    set textContent(value) { this.children = []; this._text = String(value); }
    get textContent() { return this._text + this.children.map(child => child.textContent).join(''); }
    setAttribute(name, value) { this.attributes[name] = String(value); }
    getAttribute(name) { return this.attributes[name] ?? null; }
    removeAttribute(name) { delete this.attributes[name]; }
    focus() {}
    blur() {}
    addEventListener() {}
    removeEventListener() {}
    matches(selector) {
        if (selector.startsWith('.')) return this.classList.contains(selector.slice(1));
        if (selector.startsWith('#')) return this.id === selector.slice(1);
        if (selector.startsWith('[data-')) {
            const [name, expected] = selector.slice(1, -1).split('=');
            const key = name.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
            return expected ? this.dataset[key] === expected.replaceAll('"', '') : key in this.dataset;
        }
        return this.tagName === selector.toUpperCase();
    }
    *walk() {
        for (const child of this.children) {
            yield child;
            if (child.walk) yield* child.walk();
        }
    }
    querySelector(selector) {
        const simple = selector.trim().split(/\s+/).pop();
        for (const child of this.walk()) if (child.matches?.(simple)) return child;
        return null;
    }
    querySelectorAll(selector) {
        const simple = selector.trim().split(/\s+/).pop();
        return [...this.walk()].filter(child => child.matches?.(simple));
    }
    closest(selector) { let node = this; while (node) { if (node.matches?.(selector)) return node; node = node.parentElement; } return null; }
}

class FakeDocument {
    constructor() { this.elements = new Map(); this.activeElement = null; this.nullIds = new Set(); }
    createElement(tag) { return new FakeElement(tag, this); }
    createElementNS(ns, tag) { return new FakeElement(tag, this); }
    createTextNode(text) { const node = {textContent:String(text), parentElement:null, remove(){ if (this.parentElement) this.parentElement.children.splice(this.parentElement.children.indexOf(this), 1); this.parentElement = null; }}; return node; }
    getElementById(id) {
        if (this.nullIds.has(id)) return null;
        if (!this.elements.has(id)) {
            const element = this.createElement('div');
            element.id = id;
            this.elements.set(id, element);
        }
        return this.elements.get(id);
    }
    querySelector(selector) {
        if (selector.startsWith('#')) return this.elements.get(selector.slice(1)) || null;
        for (const element of this.elements.values()) {
            if (element.matches?.(selector)) return element;
            const found = element.querySelector(selector);
            if (found) return found;
        }
        return null;
    }
    querySelectorAll(selector) {
        const found = [];
        for (const element of this.elements.values()) {
            if (element.matches?.(selector)) found.push(element);
            found.push(...element.querySelectorAll(selector));
        }
        return found;
    }
    addEventListener() {}
}

function gameBrowserHarness() {
    const document = new FakeDocument();
    const mainPanel = document.createElement('div');
    mainPanel.className = 'main-panel';
    const library = document.getElementById('game-library');
    mainPanel.append(library);
    const context = {
        document, console, URLSearchParams, currentUILanguage:'zh',
        workbench:{operation:null}, artworkDialogState:null,
        gameLibrary:{key:null, controller:null, data:null, error:'', loading:false, limit:100, filter:'all', notice:'', selection:new Set(), view:'grid', activeIndex:null},
        workbenchText:(zh, en) => zh,
        getSystemAbbreviation:name => name && name.includes('Super Nintendo') ? 'SNES' : name && name.includes('Nintendo Entertainment') ? 'NES' : String(name || ''),
        getThumbnailsDirectory:() => '',
        wbElement(tag, className, text) { const el = document.createElement(tag); el.className = className; if (text !== undefined) el.textContent = text; return el; },
        wbIcon(name) { const el = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); el.setAttribute('data-icon', name); return el; },
        wbIconButton(button, name, label) { button.title = label; button.setAttribute('aria-label', label); button.replaceChildren(context.wbIcon(name)); },
        wbSystemName:name => name,
        wbCoverFrameRatio:() => 1,
        wbStorageKind:path => path.startsWith('/storage/emulated/') ? 'internal' : path.startsWith('/storage/') ? 'card' : 'local',
        gmButton(zh, en, action, muted = true) { const button = context.wbElement('button', muted ? 'btn btn-muted' : 'btn', context.workbenchText(zh, en)); button.type = 'button'; button.onclick = action; return button; },
        gmError:error => error.message,
        missingArtworkKinds:() => [],
        artworkKindLabel:kind => kind,
        gameLibraryInput:() => [document.getElementById('playlist_path').value, document.getElementById('system_name').value, ''],
        desktopRequest:async() => { throw new Error('unexpected details request'); },
        openGameFiles(){}, openPathSettings(){}, openArtworkDialog(){}, openGameRemoval(){}, openContentScan(){}, openGameFiles(){},
        runGameJob:async() => ({}), beginWorkbenchOperation:() => true, endWorkbenchOperation(){},
        invalidateGameLibraryCache(){}, retryGameLibrary(){}, showGameLibraryToast(){}, renderGameSelection(){},
    };
    vm.createContext(context);
    vm.runInContext(fs.readFileSync('src/templates/workbench.js', 'utf8'), context);
    vm.runInContext(fs.readFileSync('src/templates/game-browser.js', 'utf8'), context);
    return {context, document};
}

function installInspectorFixture(context, document, details) {
    document.getElementById('playlist_path').value = '/library/SNES.lpl';
    document.getElementById('system_name').value = 'Nintendo - Super Nintendo Entertainment System';
    const item = {index:0, label:'Shadowrun', rom_name:'Shadowrun.sfc', rom_path:'/storage/emulated/0/Roms/Shadowrun.sfc',
        name_confirmed:false, artwork_status:{Named_Boxarts:'missing'}, image_url:null};
    context.gameLibrary.data = {expected:'rev', items:[item], playlist_path:'/library/SNES.lpl', system:'SNES'};
    context.gameLibrary.activeIndex = 0;
    const key = JSON.stringify(['/library/SNES.lpl', 'rev', 0]);
    vm.runInContext(`gameInspector.key=${JSON.stringify(key)};gameInspector.details=${JSON.stringify(details)};gameInspector.draft='Shadowrun';gameInspector.error='';gameInspector.editing=false;`, context);
    vm.runInContext('renderGameInspector()', context);
    return item;
}

function inspectorDetails(overrides = {}) {
    return {filename:'Shadowrun.sfc', english_title:'Shadowrun', chinese_name:'暗影狂奔', system:'Nintendo - Super Nintendo Entertainment System',
        core_name:'Snes9x', core_path:'DETECT', core_source:'playlist_default', recommended_core:'', format:'sfc', size:4,
        file_status:'present', file_path:'/storage/emulated/0/Roms/Shadowrun.sfc', file_directory:'/storage/emulated/0/Roms', files:[], ...overrides};
}

test('game card open control remains a navigation button while selection stays a checkbox', () => {
    const {context, document} = gameBrowserHarness();
    const item = {index:0, label:'Game', rom_name:'Game.sfc', rom_path:'/storage/emulated/0/Game.sfc', artwork_status:{}, image_url:null};
    vm.runInContext('renderGameInspector = () => {};', context);
    context.renderGameBrowser([item]);
    const open = document.getElementById('game-library-grid').querySelector('.game-card-open');
    const select = document.getElementById('game-library-grid').querySelector('.game-card-select');
    assert.equal(open.tagName, 'BUTTON');
    assert.equal(open.getAttribute('aria-pressed'), null);
    assert.equal(select.tagName, 'INPUT');
    assert.equal(select.type, 'checkbox');
});

test('inspector labels playlist default cores honestly and uses system-specific back copy', () => {
    const {context, document} = gameBrowserHarness();
    installInspectorFixture(context, document, inspectorDetails());
    const pane = document.getElementById('game-inspector');
    assert.match(pane.textContent, /当前核心Snes9x（列表默认）/);
    assert.equal(pane.querySelector('#inspector-close').textContent, '');
    assert.match(pane.querySelector('#inspector-close').getAttribute('aria-label'), /返回 SNES 游戏列表/);
    installInspectorFixture(context, document, inspectorDetails({core_source:'item', core_name:'Custom core'}));
    assert.match(pane.textContent, /当前核心Custom core(?!（列表默认）)/);
    assert.doesNotMatch(pane.textContent, /Custom core（列表默认）/);
    installInspectorFixture(context, document, inspectorDetails({core_source:'playlist_default', core_name:'Arcade (FinalBurn Neo)', recommended_core:'FinalBurn Neo'}));
    assert.match(pane.textContent, /运行核心Arcade \(FinalBurn Neo\)（列表默认 · 推荐）/);
    assert.doesNotMatch(pane.textContent, /建议核心/);
    context.gameLibrary.data.items[0].label = '1941 - 反击战';
    context.renderGameInspector();
    assert.ok(pane.querySelector('#inspector-actions-menu').querySelector('#inspector-confirm-name'));
});

test('unmapped inspector state renders path mapping help disclosure', () => {
    const {context, document} = gameBrowserHarness();
    installInspectorFixture(context, document, inspectorDetails({file_status:'unmapped', file_path:null, file_directory:null}));
    const help = document.getElementById('game-inspector').querySelector('.inspector-path-help');
    assert.ok(help);
    assert.match(help.textContent, /什么是路径映射？/);
    assert.match(help.textContent, /配置路径映射/);
});

test('workspace title audible text separates system name from game count', () => {
    const document = new FakeDocument();
    const mainPanel = document.createElement('div');
    mainPanel.className = 'main-panel';
    mainPanel.append(document.getElementById('game-library'));
    const context = {
        document, AbortController, URLSearchParams, workbench:{operation:null},
        getThumbnailsDirectory:() => '', getSystemAbbreviation:() => 'NES', formatGameCount:n => `${n} 个游戏`,
        workbenchText:(zh, en) => zh, renderWorkbench(){}, desktopRequest:async() => ({}),
        wbElement(tag, className, text) { const el = document.createElement(tag); el.className = className; if (text !== undefined) el.textContent = text; return el; },
    };
    vm.createContext(context);
    vm.runInContext(fs.readFileSync('src/templates/library.js', 'utf8'), context);
    document.getElementById('playlist_path').value = '/library/NES.lpl';
    document.getElementById('system_name').value = 'Nintendo - Nintendo Entertainment System';
    const key = JSON.stringify(['/library/NES.lpl', 'Nintendo - Nintendo Entertainment System', '']);
    vm.runInContext(`gameLibrary.key=${JSON.stringify(key)};gameLibrary.data={items:Array(42).fill({})};renderGameLibrary=()=>{};`, context);
    vm.runInContext('syncGameLibrary({previewValid:false})', context);
    assert.equal(document.getElementById('workspace-title').textContent, 'NES 42 个游戏');
    assert.equal(document.getElementById('workspace-title').querySelector('.workspace-count').textContent, '42 个游戏');
});

function workbenchHarness() {
    const document = new FakeDocument();
    const context = {
        document, console, URLSearchParams, module:{exports:{}},
        workbenchText:(zh, en) => zh, uiText:text => text, getSystemAbbreviation:name => name === 'Sony - PlayStation' ? 'PS1' : name,
        currentUILanguage:'zh', desktopRequest:async() => ({}), refreshLibraryPlaylists:async() => {},
    };
    vm.createContext(context);
    vm.runInContext(fs.readFileSync('src/templates/workbench.js', 'utf8'), context);
    const resultsInputSelectors = selector => {
        const inputs = [...document.getElementById('auto-scan-results').walk()].filter(node => node.tagName === 'INPUT');
        if (selector === '#auto-scan-results input:checked:not([data-replace-target])') return inputs.filter(input => input.checked && !input.dataset.replaceTarget);
        if (selector === '#auto-scan-results [data-replace-target]:checked') return inputs.filter(input => input.checked && input.dataset.replaceTarget);
        if (selector === '#auto-scan-roots input:checked') return context.rootInputs.filter(input => input.checked);
        return [];
    };
    document.querySelectorAll = resultsInputSelectors;
    document.querySelector = selector => resultsInputSelectors(selector)[0] || null;
    const rootInput = document.createElement('input');
    rootInput.type = 'checkbox'; rootInput.value = '/library'; rootInput.checked = true;
    context.rootInputs = [rootInput];
    return {context, document};
}

test('auto scan duplicate formats are skipped by default and opt-in replacement is submitted', async () => {
    const {context, document} = workbenchHarness();
    const duplicate = {path:'/roms/Game.chd', label:'Game', new_format:'CHD', existing_index:0,
        existing_path:'/roms/Game.cue', existing_label:'中文游戏', existing_format:'CUE', replaceable:true};
    context.autoScanResult = {rows:[{system:'Sony - PlayStation', target:'ps.lpl', added:0, format_duplicates:[duplicate,
        {...duplicate, path:'/roms/B.cue', label:'B', existing_path:'/roms/B.chd', existing_format:'CHD', new_format:'CUE', replaceable:false}]}], unclassified:[]};
    vm.runInContext('autoScanJob = async () => ({id:"preview", result:autoScanResult});', context);
    await vm.runInContext('previewAutoScan()', context);
    const results = document.getElementById('auto-scan-results');
    assert.match(results.textContent, /已有其他格式的游戏（默认跳过/);
    assert.match(results.textContent, /勾选以替换为 CHD（保留原名称与核心配置）/);
    assert.match(results.textContent, /已跳过 CUE 以避免重复/);
    assert.equal(document.getElementById('auto-scan-apply').hidden, true);
    const replacement = [...results.walk()].find(node => node.tagName === 'INPUT' && node.dataset.replaceTarget === 'ps.lpl');
    replacement.checked = true;
    replacement.onchange();
    assert.equal(document.getElementById('auto-scan-apply').hidden, false);
    vm.runInContext('autoScanJob = async (route, payload) => { submittedApply = payload; return {id:"apply", result:{added:0, replaced:1, playlists:[], cores:[]}}; };', context);
    await vm.runInContext('applyAutoScan()', context);
    const submitted = vm.runInContext('submittedApply', context);
    assert.deepEqual(Array.from(submitted.targets), ['ps.lpl']);
    assert.equal(JSON.stringify(submitted.replace_duplicates), JSON.stringify({'ps.lpl':['/roms/Game.chd']}));
    assert.match(document.getElementById('auto-scan-status').textContent, /已替换 1 个格式条目。如确认新版本可用，可手动删除旧格式文件释放空间。/);
});

test('summary elements expose button semantics and disclosures synchronize aria-expanded', async () => {
    const {context, document} = gameBrowserHarness();
    installInspectorFixture(context, document, inspectorDetails({
        file_status:'unmapped', file_path:null, file_directory:null,
        english_candidates:['Shadowrun (USA)', 'Shadowrun (Europe)'],
    }));
    const pane = document.getElementById('game-inspector');
    const selectors = ['#inspector-actions-menu', '.inspector-versions', '.inspector-path-help'];
    vm.runInContext('enhanceDetailsAccessibility(document.getElementById("game-inspector"))', context);
    for (const selector of selectors) {
        const details = pane.querySelector(selector);
        assert.ok(details, selector);
        assert.equal(details.tagName, 'DETAILS');
        const summary = details.children.find(child => child.tagName === 'SUMMARY');
        assert.ok(summary, selector);
        assert.equal(summary.getAttribute('role'), 'button');
        assert.equal(summary.getAttribute('aria-expanded'), 'false');
        details.open = true;
        context.enhanceDetailsAccessibility(details);
        assert.equal(summary.getAttribute('aria-expanded'), 'true');
    }
});

test('workbench summary helper and auto-scan disclosures synchronize accessibility state', async () => {
    const {context, document} = workbenchHarness();
    const direct = vm.runInContext(`wbElement('summary', '', '摘要')`, context);
    assert.equal(direct.getAttribute('role'), 'button');

    const duplicate = {path:'/roms/Game.chd', label:'Game', new_format:'CHD', existing_index:0,
        existing_path:'/roms/Game.cue', existing_label:'中文游戏', existing_format:'CUE', replaceable:true};
    context.autoScanResult = {rows:[{system:'Sony - PlayStation', target:'ps.lpl', added:0, format_duplicates:[duplicate]}],
        unclassified:[{directory:'/roms/Unknown', kind:'unknown', label:''}]};
    vm.runInContext('autoScanJob = async () => ({id:"preview", result:autoScanResult});', context);
    await vm.runInContext('previewAutoScan()', context);
    const results = document.getElementById('auto-scan-results');
    assert.match(results.textContent, /保留原名称与核心配置/);
    vm.runInContext('enhanceDetailsAccessibility(document.getElementById("auto-scan-results"))', context);
    const disclosures = [...results.walk()].filter(node => node.tagName === 'DETAILS');
    const duplicateBox = disclosures.find(node => node.classList.contains('auto-scan-duplicates'));
    const moreBox = disclosures.find(node => node.classList.contains('auto-scan-more') && !node.classList.contains('auto-scan-duplicates'));
    assert.ok(duplicateBox);
    assert.ok(moreBox);
    for (const details of [duplicateBox, moreBox]) {
        const summary = details.children.find(child => child.tagName === 'SUMMARY');
        assert.equal(summary.getAttribute('role'), 'button');
        assert.equal(summary.getAttribute('aria-expanded'), String(Boolean(details.open)));
        details.open = !details.open;
    }
    vm.runInContext('enhanceDetailsAccessibility(document.getElementById("auto-scan-results"))', context);
    for (const details of [duplicateBox, moreBox]) {
        const summary = details.children.find(child => child.tagName === 'SUMMARY');
        assert.equal(summary.getAttribute('aria-expanded'), String(Boolean(details.open)));
    }
});

test('content scan duplicate copy explains preserved metadata and post-replacement cleanup', async () => {
    const document = new FakeDocument();
    const context = {
        document, console, URLSearchParams, module:{exports:{}},
        workbench:{operation:null}, workbenchText:(zh, en) => zh, uiText:text => text,
        getSystemAbbreviation:name => name, currentUILanguage:'zh', desktopRequest:async() => ({}),
        showStatus(){}, wbIconButton(button, name, label){ button.title = label; },
    };
    vm.createContext(context);
    vm.runInContext(fs.readFileSync('src/templates/workbench.js', 'utf8'), context);
    document.nullIds.add('content-scan-duplicates');
    vm.runInContext(fs.readFileSync('src/templates/content-scan.js', 'utf8'), context);
    const duplicateInputs = () => [...document.getElementById('content-scan-preview').walk()]
        .filter(node => node.tagName === 'INPUT' && node.dataset.contentReplace);
    document.querySelectorAll = selector => selector === '[data-content-replace]:checked' ? duplicateInputs().filter(input => input.checked) : [];
    document.querySelector = selector => document.querySelectorAll(selector)[0] || null;
    context.duplicateResult = {format_duplicates:[{path:'/roms/Game.chd', label:'Game', new_format:'CHD', existing_index:0,
        existing_path:'/roms/Game.cue', existing_label:'中文游戏', existing_format:'CUE', replaceable:true}]};
    vm.runInContext('renderContentScanDuplicates(duplicateResult); updateContentScanApplyVisibility(duplicateResult);', context);
    const preview = document.getElementById('content-scan-preview');
    assert.match(preview.textContent, /保留原名称与核心配置/);
    assert.equal(document.getElementById('content-scan-apply').hidden, true);
    const input = duplicateInputs()[0];
    input.checked = true;
    input.onchange();
    assert.equal(document.getElementById('content-scan-apply').hidden, false);
    vm.runInContext('contentScan.previewId="preview"; contentJob = async (route, payload) => { submittedContentApply = payload; return {result:{added:0, retained:1, replaced:1, warning:""}}; };', context);
    await vm.runInContext('applyContentScan()', context);
    const submitted = vm.runInContext('submittedContentApply', context);
    assert.deepEqual(Array.from(submitted.replace_paths), ['/roms/Game.chd']);
    assert.match(document.getElementById('content-scan-status').textContent, /替换 1 项。如确认新版本可用，可手动删除旧格式文件释放空间。/);
});

test('repair-only scan exposes collection, changes and guarded restore', async () => {
    const {context, document} = workbenchHarness();
    context.autoScanResult = {rows:[{system:'Nintendo - Game Boy Advance', name:'GBAhack',
        target:'GBAhack.lpl', added:0, repaired:1, paths:1, databases:1, cores:0, core_changed:true,
        core_path:'/retroarch/cores/mgba_libretro_libnx.nro'}], unclassified:[],
        backups:[{name:'GBAhack.lpl',time:'2026-12-17 12-00-00'}]};
    vm.runInContext('autoScanJob = async () => ({id:"preview", result:autoScanResult});', context);
    await vm.runInContext('previewAutoScan()', context);
    const results = document.getElementById('auto-scan-results');
    assert.match(results.textContent, /GBAhack/);
    assert.match(results.textContent, /启动路径 1 · 平台关联 1/);
    assert.equal(document.getElementById('auto-scan-apply').hidden, false);
    assert.match(results.textContent, /恢复列表/);
    context.desktopConfirm = async () => false;
    vm.runInContext('autoScanJob = async (route,payload) => { restorePayload = payload; return {result:{target:"GBAhack.lpl"}}; };', context);
    await vm.runInContext('restoreScanPlaylist("GBAhack.lpl")', context);
    assert.equal(context.restorePayload, undefined);
    context.desktopConfirm = async () => true;
    await vm.runInContext('restoreScanPlaylist("GBAhack.lpl")', context);
    assert.equal(context.restorePayload.preview_job_id, 'preview');
    assert.equal(context.restorePayload.name, 'GBAhack.lpl');
    assert.equal(document.getElementById('auto-scan-apply').hidden, true);
});
