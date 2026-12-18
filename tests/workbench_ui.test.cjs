const test=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');
function runtime(fetch){const elements=new Map();const element=id=>{if(!elements.has(id))elements.set(id,{value:"",hidden:true,open:false,showModal(){this.open=true;},close(){this.open=false;},focus(){},setAttribute(){},replaceChildren(){},classList:{add(){},toggle(name,value){this[name]=value;}}});return elements.get(id);};const context={URLSearchParams,module:{exports:{}},document:{createElementNS(){return {classList:{add(){}},setAttribute(){},append(){}};},addEventListener(){},getElementById:element,querySelector:element},workbenchText:zh=>zh,desktopRequest:fetch};vm.createContext(context);vm.runInContext(fs.readFileSync('src/templates/workbench.js','utf8'),context);return {...context.module.exports,elements,context};}
test('storage grouping uses ROM locations and never invents empty storage counts',()=>{const {workbenchGroups,wbStorageKind}=runtime();const data={playlists:[{system:'GBA',locations:{internal:{count:2,missing:1,covers:[]},card:{count:3,missing:0,covers:[]}}},{system:'GB',locations:{card:{count:1,missing:0,covers:[]}}}]};assert.equal(workbenchGroups(data,'all')[0].count,5);assert.equal(workbenchGroups(data,'internal').length,1);assert.equal(workbenchGroups(data,'card')[0].count,3);assert.equal(wbStorageKind('/storage/emulated/0/game.gba'),'internal');assert.equal(wbStorageKind('/storage/CARD/game.gba'),'card');});
test('late library response cannot overwrite a newer library',async()=>{let reply;const {workbenchOverview:state,loadWorkbenchOverview}=runtime(()=>new Promise(resolve=>reply=resolve));state.key='old';const pending=loadWorkbenchOverview('old','oldroot');state.key='new';state.data={current:true};reply({stale:true});await pending;assert.equal(state.data.current,true);assert.equal(state.data.stale,undefined);});

test('first read blocks until overview returns, later reads preserve interaction',()=>{
 const {libraryRead:state,beginLibraryRead:begin,finishLibraryRead:finish}=runtime();
 begin('scan','读取列表','root');assert.equal(state.blocking,true);
 begin('overview','统计游戏','root');finish('scan');assert.equal(state.owner,'overview');
 finish('overview');assert.equal(state.owner,'');assert.equal(state.readyRoot,'root');
 begin('scan','刷新列表','root');assert.equal(state.blocking,false);
 finish('scan','设备离线');assert.equal(state.error,'设备离线');
 begin('scan','切换设备','other');assert.equal(state.blocking,true);assert.equal(state.error,'');
 finish('scan','读取失败');assert.equal(state.error,'读取失败');assert.equal(state.readyRoot,'root');
});

test('Chinese display-name counts follow the selected storage scope',()=>{
 const {workbenchGroups}=runtime();
 const data={playlists:[{system:'GBA',locations:{internal:{count:2,missing:0,non_chinese_names:1,covers:[]},card:{count:3,missing:1,non_chinese_names:2,covers:[]}}}]};
 assert.equal(workbenchGroups(data,'all')[0].nonChineseNames,3);
 assert.equal(workbenchGroups(data,'card')[0].nonChineseNames,2);
 assert.equal(workbenchGroups(data,'internal')[0].nonChineseNames,1);
});

test('platform fan displays the first cover while other MTP images are pending', () => {
    const {context} = runtime();
    const images = [];
    function node(tag) {
        const value = {tag, children: [], parent: null, style: {setProperty() {}},
            classList: {add() {}, remove() {}}, setAttribute() {},
            append(...children) {for (const child of children) {child.remove(); child.parent = this; this.children.push(child);}},
            replaceChildren(...children) {for (const child of this.children) child.parent = null; this.children = []; this.append(...children);},
            remove() {if (this.parent) this.parent.children.splice(this.parent.children.indexOf(this), 1); this.parent = null;}};
        if (tag === 'img') images.push(value);
        return value;
    }
    context.document.createElement = node;
    context.getSystemAbbreviation = () => 'NES';
    const art = vm.runInContext("renderPlatformFan({system:'NES',covers:[0,1,2,3,4].map(i=>({url:'/cover-'+i,label:String(i)}))},{})", context);
    const fan = art.children[0];
    assert.equal(images.length, 5);
    images[0].naturalWidth = 180; images[0].naturalHeight = 240;
    images[0].onload();
    assert.equal(fan.children[1].children[0], images[0]);
    images[1].onerror();
    assert.equal(fan.children[1].children[0], images[0]);
    for (const i of [2, 3, 4]) {
        images[i].naturalWidth = i === 4 ? 320 : 180;
        images[i].naturalHeight = 240;
        images[i].onload();
    }
    assert.deepEqual(fan.children.map(slot => slot.children[0]), [images[0], images[2], images[3]]);
});

test('platform fan renders 1-2 slots without empty placeholders and caps MTP probes at 3', () => {
    const {context} = runtime();
    const images = [];
    function node(tag) {
        const value = {tag, children: [], parent: null, dataset: {}, style: {setProperty() {}},
            classList: {add() {}, remove() {}}, setAttribute() {},
            append(...children) {for (const child of children) {child.remove(); child.parent = this; this.children.push(child);}},
            replaceChildren(...children) {for (const child of this.children) child.parent = null; this.children = []; this.append(...children);},
            remove() {if (this.parent) this.parent.children.splice(this.parent.children.indexOf(this), 1); this.parent = null;}};
        if (tag === 'img') images.push(value);
        return value;
    }
    context.document.createElement = node;
    context.getSystemAbbreviation = () => 'NDS';
    const oneArt = vm.runInContext("renderPlatformFan({system:'NDS',covers:[{url:'/c1',label:'a'}]},{})", context);
    assert.equal(oneArt.children[0].children.length, 1);
    const twoArt = vm.runInContext("renderPlatformFan({system:'MSX2',covers:[{url:'/c1',label:'a'},{url:'/c2',label:'b'}]},{})", context);
    assert.equal(twoArt.children[0].children.length, 2);
    images.length = 0;
    vm.runInContext("renderPlatformFan({system:'MD',covers:[0,1,2,3,4].map(i=>({url:'/api/thumbnail/preview?path=mtp%3A%2F%2Fdev%2F'+i+'.png',label:String(i)}))},{})", context);
    assert.equal(images.length, 3);
});

test('overview refresh reuses unchanged rows and fetches only changed playlists', async () => {
    const requested = [];
    const {context, workbenchOverview:state, loadWorkbenchOverview} = runtime(async url => {
        requested.push(url);
        return {overview:{path:'/library/GBA.lpl', updated:true}};
    });
    vm.runInContext('renderWorkbenchChrome = () => {}; this.workbenchSnapshot = () => ({});', context);
    const unchanged = {path:'/library/NES.lpl'};
    const oldRows = [['/library/NES.lpl','same','NES'], ['/library/GBA.lpl','old','GBA'], ['/library/GB.lpl','old','GB']];
    const newRows = [oldRows[0], ['/library/GBA.lpl','new','GBA']];
    state.loadedKey = JSON.stringify(['/library',oldRows,'/library/thumbnails']);
    state.key = JSON.stringify(['/library',newRows,'/library/thumbnails']);
    state.data = {playlists:[unchanged,{path:'/library/GBA.lpl'},{path:'/library/GB.lpl'}]};
    await loadWorkbenchOverview(state.key,'/library');
    assert.equal(requested.length,1);
    assert.equal(new URL(requested[0],'http://localhost').searchParams.get('path'),'/library/GBA.lpl');
    assert.equal(state.data.playlists[0],unchanged);
    assert.equal(state.data.playlists[1].updated,true);
    assert.equal(state.data.playlists.length,2);
});


test('initial blocking read offers device switching while retry remains failure-only',()=>{
 const {beginLibraryRead,finishLibraryRead,elements}=runtime();
 beginLibraryRead('overview','Reading','root');
 assert.equal(elements.get('library-read-actions').hidden,false);
 assert.equal(elements.get('library-read-retry').hidden,true);
 finishLibraryRead('overview','Connection lost');
 assert.equal(elements.get('library-read-retry').hidden,false);
});

test('showModal refreshes role="dialog" after open and Escape closes idle modal dialogs', () => {
    const docListeners = new Map();
    const timers = [];
    const attrs = new Map();
    const dlgListeners = new Map();
    const dialog = {
        open: false,
        modal: false,
        setAttribute(k, v) { attrs.set(k, v); },
        removeAttribute(k) { attrs.delete(k); },
        getAttribute(k) { return attrs.get(k) ?? null; },
        addEventListener(type, fn) {
            if (!dlgListeners.has(type)) dlgListeners.set(type, []);
            dlgListeners.get(type).push(fn);
        },
        dispatchEvent(ev) {
            for (const fn of (dlgListeners.get(ev.type) || [])) fn(ev);
            return !ev.defaultPrevented;
        },
        matches(sel) { return sel === ':modal' ? this.modal : false; },
        contains() { return false; },
        showModal() { this.open = true; this.modal = true; },
        close() {
            this.open = false; this.modal = false;
            this.dispatchEvent({type: 'close', defaultPrevented: false});
        },
    };
    const context = {
        URLSearchParams,
        Event: class { constructor(type, opts = {}) { this.type = type; this.cancelable = !!opts.cancelable; this.defaultPrevented = false; } preventDefault() { if (this.cancelable) this.defaultPrevented = true; } },
        setTimeout(fn) { timers.push(fn); return timers.length; },
        clearTimeout() {},
        module: {exports: {}},
        document: {
            activeElement: null,
            createElementNS() { return {classList: {add() {}}, setAttribute() {}, append() {}}; },
            addEventListener(type, fn) {
                if (!docListeners.has(type)) docListeners.set(type, []);
                docListeners.get(type).push(fn);
            },
            getElementById(id) { return id === 'auto-scan-dialog' ? dialog : {addEventListener() {}, classList: {add() {}, toggle() {}}}; },
            querySelectorAll(sel) { return sel === 'dialog[open]' && dialog.open ? [dialog] : []; },
            querySelector() { return null; },
        },
        workbenchText: zh => zh,
    };
    vm.createContext(context);
    vm.runInContext(fs.readFileSync('src/templates/workbench.js', 'utf8'), context);

    context.showModal(dialog);
    assert.equal(dialog.open, true);
    assert.equal(attrs.get('aria-modal'), 'true');
    assert.equal(attrs.has('role'), false);
    assert.equal(timers.length, 1);
    timers.pop()();
    assert.equal(attrs.get('role'), 'dialog');

    let blocked = true;
    dialog.addEventListener('cancel', ev => { if (blocked) ev.preventDefault(); });
    const fireEscape = () => {
        const ev = {key: 'Escape', defaultPrevented: false, isComposing: false, preventDefault() { this.defaultPrevented = true; }};
        for (const fn of (docListeners.get('keydown') || [])) fn(ev);
    };
    fireEscape();
    assert.equal(dialog.open, true);

    blocked = false;
    fireEscape();
    assert.equal(dialog.open, false);
    assert.equal(attrs.has('role'), false);
});

test('playlist overview sync updates Chinese-name and pending counts immediately', () => {
    const {context, workbenchOverview:state, buildPlaylistOverviewFromItems, syncWorkbenchOverviewPlaylist} = runtime();
    vm.runInContext('renderWorkbenchOverview = () => { this.rendered = (this.rendered || 0) + 1; }; renderWorkbenchChrome = () => {}; workbenchSnapshot = () => ({});', context);
    const item = {index:0, label:'Shadowrun', rom_path:'/storage/CARD/Roms/Shadowrun.sfc', name_confirmed:false,
        image_url:'/cover.png', artwork_status:{Named_Boxarts:'exists'}};
    const overview = buildPlaylistOverviewFromItems('/library/SNES.lpl', 'SNES', [item]);
    assert.equal(overview.locations.card.non_chinese_names, 1);
    assert.equal(overview.pending_entries.length, 1);
    assert.equal(JSON.stringify(overview.locations.card.covers), JSON.stringify([{url:'/cover.png', label:'Shadowrun'}]));
    state.data = {playlists:[{path:'/library/SNES.lpl', locations:{card:{count:1, missing:0, non_chinese_names:1, covers:[]}}, pending_entries:[{index:0}]}]};
    item.label = '𠀀';
    syncWorkbenchOverviewPlaylist({playlist_path:'/library/SNES.lpl', system:'SNES', items:[item]});
    assert.equal(state.data.playlists[0].locations.card.non_chinese_names, 0);
    assert.equal(state.data.playlists[0].pending_entries.length, 0);
    assert.equal(vm.runInContext('searchPalette.indexKey', context), '');
    item.label = 'Shadowrun';
    item.name_confirmed = true;
    syncWorkbenchOverviewPlaylist({playlist_path:'/library/SNES.lpl', system:'SNES', items:[item]});
    assert.equal(state.data.playlists[0].locations.card.non_chinese_names, 0);
    assert.equal(state.data.playlists[0].pending_entries.length, 0);
});

test('playlist overview pending rows fall back to image presence and count missing artwork', () => {
    const {buildPlaylistOverviewFromItems} = runtime();
    const overview = buildPlaylistOverviewFromItems('/library/NES.lpl', 'NES', [
        {index:2, label:'游戏', rom_path:'/storage/emulated/0/a.nes', name_confirmed:true, image_url:null},
        {index:3, label:'English', rom_path:'/storage/emulated/0/b.nes', name_confirmed:true, image_url:'/cover-b.png'},
    ]);
    assert.equal(overview.locations.internal.missing, 1);
    assert.equal(overview.pending_entries.length, 1);
    assert.deepEqual(Array.from(overview.pending_entries.map(row => row.index)), [2]);
});

test('custom categories remain individually selectable when they share one platform', () => {
    const {workbenchGroups} = runtime();
    const lists = ['15-FC', '03-FC Hack'].map(category => ({
        category, system: 'Nintendo - Nintendo Entertainment System',
        locations: {local: {count: 1, missing: 0, covers: []}}
    }));
    const groups = workbenchGroups({playlists:lists}, 'all');
    assert.equal(groups.length, 2);
    assert.equal(groups[1].system, '03-FC Hack');
});
