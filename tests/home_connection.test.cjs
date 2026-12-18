const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function homeRuntime(sources = []) {
    function element(tag = 'div') {
        return {tag, value:'', children:[], textContent:'', dataset:{},
            append(...children){this.children.push(...children);},
            replaceChildren(...children){this.children=children;},
            setAttribute(){}, classList:{add(){}}};
    }
    const elements = new Map();
    const context = {setTimeout,clearTimeout,window:{addEventListener(){}},workbench:{operation:null},
        workbenchText:zh=>zh,closeGameFiles(){},scanDevice:async()=>{context.scans++;},scans:0,
        builtInFilePicker:(...args)=>{context.picker=args;},
        document:{activeElement:null,createElement:element,getElementById(id){if(!elements.has(id))elements.set(id,element());return elements.get(id);}}};
    vm.createContext(context);
    vm.runInContext(fs.readFileSync('src/templates/welcome.js','utf8')+'\nthis.home=libraryHome;',context);
    Object.assign(context.home,{loading:false,data:{sources,recent:[{path:'/old',label:'Old library',status:'ready'}]}});
    context.renderLibraryHome();
    return {context,elements};
}
const descendants = node => [node,...node.children.flatMap(descendants)];
const text = node => descendants(node).map(item=>item.textContent).join(' ');

test('disconnected home separates library shortcuts from detected devices',()=>{
    const {elements}=homeRuntime([{transport:'local',path:'/local',label:'Local library',status:'ready'}]);
    assert.equal(elements.get('home-title').textContent,'打开游戏库');
    assert.match(elements.get('home-pc-title').textContent,/PC/);
    assert.match(elements.get('home-usb-title').textContent,/USB/);
    assert.match(elements.get('home-sd-title').textContent,/SD/);
    const content=text(elements.get('home-devices'));
    assert.match(content,/等待连接掌机/);assert.match(content,/文件传输/);
    assert.doesNotMatch(content,/打开本地|Local library|Old library|最近使用/);
    assert.equal(elements.has('home-recent'),false);
});

test('readable MTP storage without a library opens only the on-device picker',()=>{
    const source={transport:'mtp',path:'mtp://device/00010001/RetroArch',label:'Internal',status:'no_library'};
    const {context,elements}=homeRuntime([source]);
    const button=descendants(elements.get('home-devices')).find(node=>node.tag==='button');
    assert.equal(button.textContent,'选择掌机中的游戏目录');
    button.onclick();
    assert.equal(context.scans,0);
    assert.equal(context.picker[3].root,'mtp://device/00010001/');
    assert.equal(context.picker[3].initial,'mtp://device/00010001/');
});

test('ready library has an explicit enter action while locked USB has no open action',()=>{
    const ready=homeRuntime([{transport:'mtp',device_name:'Pocket',path:'mtp://d/00010001/RetroArch',label:'Internal',status:'ready'}]);
    assert.match(text(ready.elements.get('home-devices')),/已识别游戏库/);
    assert.equal(descendants(ready.elements.get('home-devices')).find(node=>node.tag==='button').textContent,'进入游戏库');
    const locked=homeRuntime([{transport:'adb',path:'',label:'Pocket',status:'usb_only'}]);
    assert.equal(descendants(locked.elements.get('home-devices')).filter(node=>node.tag==='button').length,0);
    assert.match(text(locked.elements.get('home-devices')),/选择 USB 文件传输/);
});

test('remote directory read failure does not request the computer filesystem',async()=>{
    const elements={fileModal:{open:true},fileList:{},selectDirBtn:{},currentPath:{}};
    const calls=[];
    const context={URLSearchParams,console:{error(){}},document:{addEventListener(){},getElementById:id=>elements[id]},
        workbenchText:zh=>zh,desktopRequest:async url=>{calls.push(url);throw Error('USB disconnected');}};
    vm.createContext(context);vm.runInContext(fs.readFileSync('src/templates/config.js','utf8'),context);
    vm.runInContext("filePickerRoot='mtp://d/00010001/';",context);
    await context.loadFileList('mtp://d/00010001/RetroArch');
    assert.equal(calls.length,1);
    assert.equal(new URL(calls[0],'http://localhost').searchParams.get('root'),'mtp://d/00010001/');
    assert.equal(elements.selectDirBtn.disabled,true);
    assert.match(elements.fileList.textContent,/USB disconnected/);
});
