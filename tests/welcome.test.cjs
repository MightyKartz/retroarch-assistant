const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('src/templates/welcome.js', 'utf8');
function harness(fetch = async()=>({ok:true,json:async()=>({sources:[],recent:[]})})) {
    const root = {value:''};
    const context = {fetch, setTimeout, clearTimeout, window:{addEventListener(){}}, workbench:{operation:null}, workbenchText:zh=>zh,
        desktopRequest:async(url)=>{const res=await fetch(url);const data=await res.json();if(res.ok===false)throw new Error(data.error||'HTTP error');return data;},
        document:{getElementById:()=>root}, closeGameFiles(){}, scanDevice:async()=>{context.opened++}, opened:0};
    vm.createContext(context);
    vm.runInContext(source + '\nrenderLibraryHome = () => {}; this.state = libraryHome;', context);
    return context;
}
test('automatic discovery lists sources without opening them', async()=>{
    const c = harness(async()=>({ok:true,json:async()=>({sources:[{path:'adb://a'}],recent:[]})}));
    await c.refreshLibrarySources();
    assert.equal(c.opened,0); assert.equal(c.state.data.sources.length,1);
});
test('late discovery cannot replace a newer result', async()=>{
    let resolve;
    const first = new Promise(r=>resolve=r);
    let count=0;
    const c=harness(()=>++count===1?first:Promise.resolve({ok:true,json:async()=>({sources:['new']})}));
    const pending=c.refreshLibrarySources(); await c.refreshLibrarySources();
    resolve({ok:true,json:async()=>({sources:['old']})}); await pending;
    assert.equal(c.state.data.sources[0],'new');
});
test('failed discovery clears stale ready devices and keeps the error', async()=>{
    const c=harness(async()=>{throw Error('USB read failed')});
    c.state.data={sources:['old']}; await c.refreshLibrarySources();
    assert.equal(c.state.data,null); assert.match(c.state.error,/USB read failed/);
    assert.equal(c.state.loading,false);
});
test('explicit opening respects another running operation', async()=>{
    const c=harness(); await c.refreshLibrarySources(); c.workbench.operation='apply';
    await c.openLibrarySource({path:'adb://device'}); assert.equal(c.opened,0);
    c.workbench.operation=null; await c.openLibrarySource({path:'adb://device'});
    assert.equal(c.opened,1); assert.equal(c.state.opening,'');
});

test('device selection groups MTP storages and opens a ready library without starting content scan', async()=>{
    const c=harness();
    const storages=[
        {transport:'mtp',serial:'handheld',device_name:'Retroid Pocket Nova',path:'mtp://handheld/00020001/RetroArch',label:'Games',status:'no_library'},
        {transport:'mtp',serial:'handheld',device_name:'Retroid Pocket Nova',path:'mtp://handheld/00010001/RetroArch',label:'Internal',status:'ready'},
        {transport:'mtp',serial:'other',path:'mtp://other/00010001/RetroArch',label:'Other',status:'ready'}];
    const devices=c.homeDeviceSources(storages);
    assert.equal(devices.length,2);assert.equal(devices[0].storages.length,2);
    assert.equal(devices[0].label,'Retroid Pocket Nova');
    assert.equal(devices[0].storages[0].label,'Games');
    assert.equal(devices[0].path,storages[1].path);assert.equal(devices[0].status,'ready');
    assert.equal(storages[0].status,'no_library');assert.equal(c.opened,0);
    await c.refreshLibrarySources();
    await c.openLibrarySource(devices[0]);
    assert.equal(c.opened,1);assert.equal(c.state.device.storages.length,2);
});

test('a handheld without existing lists remains selectable', async()=>{
    const c=harness();
    const devices=c.homeDeviceSources([{transport:'mtp',path:'mtp://new/00010001/RetroArch',label:'Internal',status:'no_library'}]);
    assert.equal(devices.length,1);assert.equal(devices[0].status,'no_library');
    await c.refreshLibrarySources();
    await c.openLibrarySource(devices[0]);assert.equal(c.opened,1);
});

test('home remains busy until its first discovery finishes', async()=>{
    const c=harness();
    assert.equal(c.state.loading,true);
    await c.openLibrarySource({path:'adb://device'});assert.equal(c.opened,0);
    await c.refreshLibrarySources();assert.equal(c.state.loading,false);
});

test('a failed MTP session is distinguished from a device that has not enabled file transfer', () => {
    const c = harness();
    assert.match(c.homeStatus({status:'usb_only',error:'MTP open failed'}), /USB 已连接.*存储暂不可用/);
    assert.match(c.homeStatus({status:'usb_only',error:null}), /选择 USB 文件传输/);
});

test('failed USB storage detection schedules another read and stops retrying after unlock', async()=>{
    let reads=0;const timers=[];
    const c=harness(async()=>({ok:true,json:async()=>({sources:++reads===1
        ? [{status:'usb_only',error:'locked'}] : [{status:'ready',transport:'mtp'}]})}));
    c.setTimeout=(callback,delay)=>{timers.push({callback,delay});return 1;};
    c.clearTimeout=()=>{};
    await c.refreshLibrarySources();
    assert.equal(c.state.loading,false);assert.equal(timers.length,1);assert.equal(timers[0].delay,5000);
    timers[0].callback();await new Promise(resolve=>setImmediate(resolve));
    assert.equal(reads,2);assert.equal(c.state.data.sources[0].status,'ready');assert.equal(timers.length,1);
});

test('ready MTP device suppresses same-serial ADB unauthorized warning and attaches ready ADB as alternate', () => {
    const c = harness();
    const merged = c.homeDeviceSources([
        {transport:'adb',serial:'24b915dc',label:'24b915dc',path:'adb://24b915dc/sdcard/RetroArch',status:'unauthorized'},
        {transport:'mtp',serial:'24b915dc',device_name:'Retroid Pocket Nova',path:'mtp://24b915dc/00010001/RetroArch',label:'Internal',status:'ready'},
        {transport:'mtp',serial:'24b915dc',device_name:'Retroid Pocket Nova',path:'mtp://24b915dc/00020001/RetroArch',label:'SD',status:'ready'}
    ]);
    assert.equal(merged.length, 1);
    assert.equal(merged[0].label, 'Retroid Pocket Nova');
    assert.equal(merged[0].alternate, undefined);

    const withReadyAdb = c.homeDeviceSources([
        {transport:'adb',serial:'24b915dc',label:'Retroid Pocket Nova',path:'adb://24b915dc/sdcard/RetroArch',status:'ready'},
        {transport:'mtp',serial:'24b915dc',device_name:'Retroid Pocket Nova',path:'mtp://24b915dc/00010001/RetroArch',label:'Internal',status:'ready'}
    ]);
    assert.equal(withReadyAdb.length, 1);
    assert.equal(withReadyAdb[0].alternate.path, 'adb://24b915dc/sdcard/RetroArch');
});

test('homeDeviceSources excludes local folders while retaining physical ADB and MTP', () => {
    const c = harness();
    const connected = c.homeDeviceSources([
        {transport:'mtp',serial:'24b915dc',device_name:'Retroid Pocket Nova',path:'mtp://24b915dc/00010001/RetroArch',label:'Internal',status:'ready'},
        {transport:'local',path:'/Users/demo/Desktop/lpl',label:'Desktop/lpl',status:'ready'},
        {transport:'adb',serial:'physical',path:'adb://physical/storage',label:'Other handheld',status:'ready'}
    ]);
    assert.equal(connected.length, 2);
    assert.ok(connected.every(source=>source.transport!=='local'));
});

test('homeDeviceSources merges MTP and ADB with different serials when unique device label matches', () => {
    const c = harness();
    const merged = c.homeDeviceSources([
        {transport:'mtp',serial:'MTP-BUS-1',device_name:'Retroid Pocket Nova',path:'mtp://MTP-BUS-1/00010001/RetroArch',label:'Internal',status:'ready'},
        {transport:'adb',serial:'24b915dc',label:'Retroid Pocket Nova',path:'adb://24b915dc/sdcard/RetroArch',status:'ready'}
    ]);
    assert.equal(merged.length, 1);
    assert.equal(merged[0].label, 'Retroid Pocket Nova');
    assert.equal(merged[0].alternate.path, 'adb://24b915dc/sdcard/RetroArch');
});

test('homeDeviceSources suppresses unauthorized ADB warning when MTP usb_serial matches', () => {
    const c = harness();
    const merged = c.homeDeviceSources([
        {transport:'adb',serial:'24b915dc',label:'24b915dc',path:'adb://24b915dc',status:'unauthorized'},
        {transport:'mtp',serial:'AD5C622687EEEEF804EBA1589C3042DD',usb_serial:'24b915dc',device_name:'Retroid Pocket Nova',path:'mtp://AD5C622687EEEEF804EBA1589C3042DD/00010001/RetroArch',label:'Internal',status:'ready'}
    ]);
    assert.equal(merged.length, 1);
    assert.equal(merged[0].label, 'Retroid Pocket Nova');
    assert.equal(merged[0].status, 'ready');
});

test('standalone unauthorized ADB device schedules auto-retry while suppressed ADB does not', async () => {
    const timers = [];
    const c = harness(async () => ({ok:true, json:async () => ({sources:[
        {transport:'adb', serial:'24b915dc', label:'24b915dc', path:'adb://24b915dc', status:'unauthorized'}
    ]})}));
    c.setTimeout = (cb, delay) => {timers.push(delay); return 1;};
    c.clearTimeout = () => {};
    await c.refreshLibrarySources();
    assert.deepEqual(timers, [5000]);

    const timersSuppressed = [];
    const c2 = harness(async () => ({ok:true, json:async () => ({sources:[
        {transport:'adb', serial:'24b915dc', label:'24b915dc', path:'adb://24b915dc', status:'unauthorized'},
        {transport:'mtp', serial:'MTP1', usb_serial:'24b915dc', device_name:'Nova', path:'mtp://MTP1/1/RetroArch', label:'Internal', status:'ready'}
    ]})}));
    c2.setTimeout = (cb, delay) => {timersSuppressed.push(delay); return 1;};
    c2.clearTimeout = () => {};
    await c2.refreshLibrarySources();
    assert.deepEqual(timersSuppressed, []);
});

function homeDomRuntime(data) {
    function element(tag='div') {
        return {tag,value:'',children:[],textContent:'',dataset:{},disabled:false,hidden:false,
            append(...children){this.children.push(...children);},
            replaceChildren(...children){this.children=children;},
            setAttribute(){},classList:{add(){}}};
    }
    const elements=new Map();
    const context={setTimeout,clearTimeout,window:{addEventListener(){}},workbench:{operation:null},
        workbenchText:zh=>zh,closeGameFiles(){},scanDevice:async()=>{},builtInFilePicker(){},
        document:{activeElement:null,createElement:element,getElementById(id){if(!elements.has(id))elements.set(id,element());return elements.get(id);}}};
    vm.createContext(context);
    vm.runInContext(source+'\nthis.home=libraryHome;',context);
    context.home.loading=false;context.home.data=data;
    context.renderLibraryHome();
    return {context,elements};
}
const homeDescendants=node=>[node,...node.children.flatMap(homeDescendants)];
const homeTextContent=node=>homeDescendants(node).map(item=>item.textContent).join(' ');

test('Windows empty home guidance mentions USB debugging authorization and ADB driver',()=>{
    const {elements}=homeDomRuntime({sources:[],recent:[],platform:'win32',mtp_supported:false});
    const content=homeTextContent(elements.get('home-devices'));
    assert.match(content,/USB 调试/);
    assert.match(content,/授权此电脑/);
    assert.match(content,/ADB 驱动/);
});

test('non-macOS USB-only hints render debugging and driver guidance',()=>{
    const c=harness();
    c.state.data={platform:'win32',mtp_supported:false,sources:[]};
    assert.match(c.homeStatus({status:'usb_only',hint:'enable_usb_debug'}),/开启「USB 调试」/);
    assert.match(c.homeStatus({status:'usb_only',hint:'adb_driver'}),/安装厂商或通用 Android ADB 驱动/);
});

test('ADB no-permissions status renders permission guidance',()=>{
    const c=harness();
    assert.match(c.homeStatus({status:'no_permissions'}),/ADB 权限不足/);
});

test('usb_only duplicate is hidden when the same serial is already visible over ADB',()=>{
    const c=harness();
    const devices=c.homeDeviceSources([
        {transport:'adb',serial:'HA1ABCDE',label:'Lenovo Y700',path:'adb://HA1ABCDE',status:'unauthorized'},
        {transport:'adb',serial:'ha1abcde',label:'Lenovo Y700',path:'',status:'usb_only'}
    ]);
    assert.equal(devices.length,1);
    assert.equal(devices[0].status,'unauthorized');
});

test('mounted Switch Atmosphere card is a home device and no-library opens the library directly', async () => {
    const c = harness();
    const mounted = {transport:'local',device_kind:'switch',path:'/Volumes/SWITCH/retroarch',label:'Nintendo Switch (SWITCH)',status:'no_library'};
    const devices = c.homeDeviceSources([mounted]);
    assert.equal(devices.length, 1);
    assert.equal(devices[0], mounted);
    assert.match(c.homeStatus(mounted), /Switch 大气层目录/);
    assert.match(c.homeStatus(mounted), /自动扫描/);

    const ready = {...mounted,status:'ready'};
    assert.equal(c.homeDeviceSources([ready]).length, 1);
    c.state.loading = false;
    await c.openLibrarySource(mounted);
    assert.equal(c.opened, 1);
});

test('Switch USB guidance is platform-aware and mounted cards suppress USB-only duplicates', () => {
    const c = harness();
    c.state.data = {platform:'darwin',mtp_supported:true,sources:[]};
    assert.match(c.homeStatus({status:'usb_only',hint:'switch_ums'}), /DBI（MTP 模式）/);
    assert.match(c.homeStatus({status:'usb_only',hint:'switch_ums'}), /Hekate UMS/);
    c.state.data = {platform:'win32',mtp_supported:false,sources:[]};
    assert.match(c.homeStatus({status:'usb_only',hint:'switch_ums'}), /Hekate UMS（USB 磁盘模式）/);
    assert.doesNotMatch(c.homeStatus({status:'usb_only',hint:'switch_ums'}), /DBI/);

    const devices = c.homeDeviceSources([
        {transport:'adb',device_kind:'switch',serial:'SW1',label:'Nintendo Switch',path:'',status:'usb_only',hint:'switch_ums'},
        {transport:'local',device_kind:'switch',path:'/Volumes/SWITCH/retroarch',label:'Nintendo Switch (SWITCH)',status:'ready'}
    ]);
    assert.equal(devices.length, 1);
    assert.equal(devices[0].transport, 'local');
});

test('Switch USB-only remains visible when no mounted card exists', () => {
    const c = harness();
    const usb = {transport:'adb',device_kind:'switch',serial:'SW1',label:'Nintendo Switch',path:'',status:'usb_only',hint:'switch_ums'};
    const devices = c.homeDeviceSources([usb]);
    assert.equal(devices.length, 1);
    assert.equal(devices[0].hint, 'switch_ums');
});

test('Windows defaults to file transfer, with a reversible debugging option',async()=>{
    const data={sources:[{transport:'adb',serial:'ABC',label:'RP5',path:'',status:'usb_only'}],platform:'win32',mtp_supported:true};
    const {context:c,elements}=homeDomRuntime(data);
    const button=elements.get('home-connection-mode');
    assert.match(homeTextContent(elements.get('home-devices')),/下滑.*USB 通知.*文件传输/);
    assert.equal(button.hidden,false);
    const urls=[];
    c.desktopRequest=async url=>{urls.push(url);return data;};
    c.setTimeout=()=>1;
    c.toggleHomeConnection();
    await new Promise(resolve=>setImmediate(resolve));
    assert.match(elements.get('home-description').textContent,/版本号.*7 次/);
    assert.match(button.textContent,/返回文件传输/);
    c.toggleHomeConnection();
    await new Promise(resolve=>setImmediate(resolve));
    assert.deepEqual(urls,['/api/library/sources?mode=adb','/api/library/sources']);
});

test('Windows watches insertion, unlock and removal without auto-opening',async()=>{
    const timers=[],urls=[];
    const steps=[[],[{transport:'adb',status:'usb_only'}],[{transport:'mtp',status:'ready',path:'mtp://rp5/00010001/'}],[]];
    const c=harness(async url=>{urls.push(url);return {ok:true,json:async()=>({platform:'win32',mtp_supported:true,usb_token:'usb',sources:steps.shift()})};});
    c.setTimeout=(fn,ms)=>{timers.push(fn);assert.equal(ms,3000);return 1;};
    await c.refreshLibrarySources();
    for(let i=0;i<3;i++){timers.shift()();await new Promise(resolve=>setImmediate(resolve));}
    assert.equal(urls.length,4);
    assert.equal(urls[3],'/api/library/sources?watch=usb');
    assert.equal(c.state.data.sources.length,0);
    assert.equal(c.opened,0);
    c.document.getElementById('library-onboarding').hidden=true;
    timers.shift()();
    assert.equal(timers.length,0);
});
