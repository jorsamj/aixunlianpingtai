import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFileSync} from 'node:fs';

const full = readFileSync(new URL('../../static/app.js', import.meta.url), 'utf8');
const start = full.indexOf('/* v42.16 conversion resource readiness');
const end = full.indexOf('window.installUsability417?.();', start);
assert.ok(start > 0 && end > start, 'must execute the canonical conversion resource layer');
const runtimeSource = full.slice(start, end);

class Select {
  constructor() { this.options = []; this.value = ''; this.onchange = null; }
  set innerHTML(html) {
    this._html = html;
    this.options = [...String(html).matchAll(/<option value="([^"]*)"/g)]
      .map(item => ({value: item[1], disabled: false}));
    this.value = this.options[0]?.value ?? '';
  }
  get innerHTML() { return this._html || ''; }
  get selectedOptions() { return this.options.filter(item => item.value === this.value); }
}
function setup(getResource) {
  const select = new Select();
  const chip = new Select();
  const warning = {textContent: ''};const sourceNote={textContent:''};
  const status = {innerHTML: ''};
  const submit = {disabled: false};
  const precision = new Select();
  precision.innerHTML = '<option value="fp16">FP16</option><option value="fp32">FP32</option><option value="int8">INT8</option>';
  const elems = {
    conv428Resource: select, conv428Chip: chip, conv428Warn: warning,
    conv428ResourceStatus: status, conv428ChipField: {querySelector: () => ({textContent: ''})},
    conv428Precision: precision, conv428Calibration: {hidden: false},
    conv428CalibrationDataset: new Select(), conv428Input: {value: '640'},
  };
  const radio = {value: 'rockchip',get dataset(){return {vendorId:['rockchip','sophon','ascend'].includes(this.value)?this.value:''}}};
  const catalog={vendors:[{id:'rockchip',name:'瑞芯微',template_id:'rknn'},{id:'sophon',name:'算能',template_id:'tpu-mlir'}],
    templates:[{id:'rknn',adapter:'rockchip',implemented:true},{id:'tpu-mlir',adapter:'sophon',implemented:true}],
    chips:['rk3568','rk3576'].map(id=>({id,vendor_id:'rockchip',name:id.toUpperCase()})).concat(['bm1684x','bm1688'].map(id=>({id,vendor_id:'sophon',name:id.toUpperCase()})))};
  const calls = [];
  let opened = false;
  let form = null;
  let modalMarkup = '';
  const actions = {
    loadVersionConversionResources428: async force => {calls.push(force); return getResource();},
    loadVersionConversionHistory428: async () => ({
      algorithm: {name:'A'}, version: {stored_path: '/tmp/model.pt',version_name:'v1'},
    }),
  };
  const state = {datasets: []};
  const doc = {
    getElementById: id => elems[id] || null,
    querySelector: key => key.includes('conv428Target') ? radio :
      key === '.convert428-create' ? form :
      key.includes('[data-convert-submit]') ? submit : null,
  };
  const storage = new Map();
  const ctx = {
    AbortController, clearTimeout, window: null, ...actions, document: doc, state, pid: () => 'project-a',
    api: async (url,options) => {
      if(url==='/api/v39/deploy/catalog')return catalog;
      if(!url.endsWith('/deploy/resolve'))throw new Error('unexpected legacy resource API');
      const body=JSON.parse(options.body),params=body.params,r=(state.conv428Resources||[]).find(r=>r.id===body.resource_id);
      const chips=catalog.chips.filter(c=>c.vendor_id===params.local_vendor_id);
      const found=chips.find(c=>c.id===params.local_chip_id),supported=(!r?.detection||r.detection.state==='available')&&(r?.supported_chips||[]).includes(found?.id);
      const allowed=body.target==='sophon'?['fp16']:['fp16'];
      return {ready:!!supported,status:supported?'convertible':'not_convertible',errors:supported?[]:['SDK未支持所选芯片'],
        allowed_precisions:allowed,parameter_sources:{precision:'SDK/芯片约束'},params:{...params,chip:found?.id,precision:'fp16',input_width:640,input_height:640},
        chip_options:chips.map(c=>({...c,status_label:(r?.supported_chips||[]).includes(c.id)?'可转换':'不可转换'}))};
    },
    toast: message => warning.textContent = message,
    esc: value => String(value ?? ''),
    modal: (_title, markup) => {opened = true;select.value='';form={querySelector: selector=>selector==='.convert428-source-note'?sourceNote:selector.includes('data-conversion-vendors')?{set innerHTML(value){modalMarkup=modalMarkup.replace(/(<section data-conversion-vendors>[\s\S]*?<div class="convert428-targets">)[\s\S]*?(<\/div><\/section>)/,(_,a,b)=>a+value+b)}}:null,insertAdjacentHTML:()=>{}};modalMarkup = String(markup);},
    setTimeout: fn => fn(),
    localStorage: {
      getItem: key => storage.get(key) ?? null,
      setItem: (key, value) => storage.set(key, value),
    },
  };
  // In browsers, window properties are also global name bindings.
  ctx.window = ctx;
  vm.runInNewContext(runtimeSource, ctx, {filename: 'app.js:canonical-conversion'});
  return {win:ctx, state, elements:elems, select, chip, precision, warning, status, submit, radio, calls, storage,
    catalog,sourceNote,get modalMarkup(){return modalMarkup}};
}
const resource = (id, chips, state = 'ready', mode='local') => ({
  id, name: id, kind: 'rockchip', mode, status: state,
  targets: state === 'ready' ? ['rockchip'] : [], supported_chips: chips,
});
const ready = () => ({items: [resource('a800',['rk3568','rk3576'])]});

test('a vendor response cannot alter submission after switching to direct ONNX',async()=>{
  const h=setup(async()=>({items:[resource('rk',['rk3568']),{id:'onnx',kind:'ultralytics',status:'ready',name:'ONNX',targets:['onnx']}]}));
  await h.win.openNewConvertCore416('a','v');
  h.chip.value='rk3568';
  let deliver;h.win.api=()=>new Promise(resolve=>deliver=resolve);
  const pending=h.win.refreshConvertContract428();
  h.radio.value='onnx';h.win.refreshConvertResource428();
  assert.equal(h.submit.disabled,false);
  deliver({ready:false,errors:['old vendor failure'],allowed_precisions:[],params:{},chip_options:[]});
  await pending;
  assert.equal(h.submit.disabled,false);
  assert.notEqual(h.warning.textContent,'old vendor failure');
});


test('a late contract response cannot overwrite input dimensions while the user is editing',async()=>{
  const h=setup(async()=>({items:[{id:'s',kind:'sophon',name:'S',status:'ready',targets:['sophon'],supported_chips:['bm1688'],supported_precisions:['fp16']}]}));
  await h.win.openNewConvertCore416('a','v');
  h.radio.value='sophon';h.win.refreshConvertResource428();h.chip.value='bm1688';
  h.elements.conv428Width={value:'640'};h.elements.conv428Height={value:'800'};
  h.state.conv428ShapeEdited=true;
  let deliver;
  h.win.api=()=>new Promise(resolve=>deliver=resolve);
  const pending=h.win.refreshConvertContract428();
  h.elements.conv428Height.value='384';
  deliver({ready:true,allowed_precisions:['fp16'],params:{precision:'fp16',input_width:640,input_height:800},parameter_sources:{},chip_options:[]});
  await pending;
  assert.equal(h.elements.conv428Height.value,'384');
});


test('dictionary vendors alone drive vendor targets; new vendor does not require a frontend enum',async()=>{
  const h=setup(async()=>ready());
  h.catalog.vendors=[{id:'local-r',name:'设备厂商甲',template_id:'rknn'}];
  await h.win.openNewConvertCore416('a','v');
  assert.match(h.modalMarkup,/设备厂商甲/);
  assert.doesNotMatch(h.modalMarkup,/data-vendor-id="sophon"/);
  assert.match(h.modalMarkup,/data-vendor-id="local-r"/);
});

test('multiple local chips require an explicit choice before a successful backend contract',async()=>{
  const h=setup(async()=>ready());
  await h.win.openNewConvertCore416('a','v');
  assert.equal(h.chip.value,'');
  assert.equal(h.submit.disabled,true);
  h.chip.value='rk3576';await h.win.refreshConvertContract428();
  assert.equal(h.state.conv428Resolved.params.chip,'rk3576');
  assert.equal(h.submit.disabled,false);
});

test('multi-chip RKNN global precision is not ready until per-chip evidence exists',async()=>{
  const global=resource('global-precision',['rk3568','rk3576']);global.supported_precisions=['fp16','int8'];
  const h=setup(async()=>({items:[global]}));
  await h.win.openNewConvertCore416('a','v');
  assert.equal(h.submit.disabled,true);
  h.chip.value='rk3568';await h.win.refreshConvertContract428();
  assert.equal(h.submit.disabled,true);
  const explicit=resource('per-chip-precision',['rk3568','rk3576']);explicit.supported_precisions=['fp16','int8'];
  explicit.chip_capabilities={rk3568:{precisions:['fp16']},rk3576:{precisions:['int8']}};
  const h2=setup(async()=>({items:[explicit]}));
  await h2.win.openNewConvertCore416('a','v');
  assert.equal(h2.select.value,'per-chip-precision');
  h2.chip.value='rk3568';await h2.win.refreshConvertContract428();
  assert.equal(h2.submit.disabled,false);
});

test('unsupported chip remains visible and cannot submit even though another chip works',async()=>{
  const h=setup(async()=>({items:[resource('r',['rk3576'])]}));
  await h.win.openNewConvertCore416('a','v');
  assert.deepEqual(h.chip.options.map(o=>o.value),['','rk3568','rk3576']);
  h.chip.value='rk3568';await h.win.refreshConvertContract428();
  assert.equal(h.submit.disabled,true);
  assert.match(h.warning.textContent,/SDK/);
});

test('initial chip labels use matching server SDK evidence, never blanket pending or stale facts',async()=>{
  const observed=resource('a800',['rk3568']);
  observed.last_checked_at='2026-11-02T01:00:00+00:00';
  observed.detection={state:'available'};
  const h=setup(async()=>({items:[observed]}));
  h.catalog.chip_capabilities={
    rk3568:{resources:[{resource_id:'a800',last_checked_at:observed.last_checked_at,
      detection_state:'available',status_label:'可转换',errors:[]}]},
    rk3576:{resources:[{resource_id:'a800',last_checked_at:observed.last_checked_at,
      detection_state:'available',status_label:'不兼容',errors:['SDK未声明支持该SoC']}]},
  };
  await h.win.openNewConvertCore416('a','v');
  assert.match(h.chip.innerHTML,/RK3568 · 可转换/);
  assert.match(h.chip.innerHTML,/RK3576 · 不兼容/);
  assert.doesNotMatch(h.chip.innerHTML,/待校验/);
  observed.last_checked_at='2026-11-02T01:02:00+00:00';
  h.win.refreshConvertResource428();
  assert.match(h.chip.innerHTML,/等待兼容性解析/);
  assert.doesNotMatch(h.chip.innerHTML,/RK3568 · 可转换/);
});

test('unadapted vendor never fabricates SDK capability or shows pending detection',async()=>{
  const h=setup(async()=>ready());
  h.catalog.templates[0].implemented=false;
  await h.win.openNewConvertCore416('a','v');
  assert.match(h.chip.innerHTML,/暂未适配/);
  assert.doesNotMatch(h.chip.innerHTML,/待校验/);
  assert.equal(h.submit.disabled,true);
});

test('expired resource stays selectable for explicit SDK re-detection but cannot submit before fresh evidence',async()=>{
  const expired={...resource('old-sdk',['rk3568']),last_checked_at:'2026-11-02T01:00:00Z',
    detection:{state:'expired'}};
  const h=setup(async()=>({items:[expired]}));
  await h.win.openNewConvertCore416('a','v');
  assert.equal(h.select.value,'old-sdk');
  assert.match(h.select.innerHTML,/检测已过期/);
  assert.match(h.chip.innerHTML,/检测已过期/);
  assert.equal(h.submit.disabled,true);
  const previous=h.win.api;
  let calls=0;
  h.win.api=(url,options)=>url.endsWith('/detect/start')
    ? (calls++,{...expired,last_checked_at:'2026-11-02T01:01:00Z',detection:{state:'available'}})
    : previous(url,options);
  await h.win.refreshVersionConversionResources428(true);
  assert.equal(calls,1);
  assert.equal(h.select.value,'old-sdk');
  h.chip.value='rk3568';
  await h.win.refreshConvertContract428();
  assert.equal(h.submit.disabled,false);
});


test('T01-T03: opening fetches authoritative RKNN chips despite an old cached snapshot', async () => {
  const h=setup(async () => ready());
  h.storage.set('cl_train_v428_deployresources_project-a_', JSON.stringify({
    items:[resource('a800',[])],
  }));
  await h.win.openNewConvertCore416('algo','v1');
  assert.equal(h.calls.length,1);
  assert.equal(h.calls[0],false);
  assert.equal(h.select.value,'a800');
  assert.deepEqual(h.chip.options.map(o=>o.value),['','rk3568','rk3576']);
  h.chip.value=h.radio.value==='sophon'?'bm1688':'rk3568';await h.win.refreshConvertContract428();
  assert.equal(h.submit.disabled,false);
});

test('T04-T05 and T08: switching local and Agent resources never reuses unsupported chips', async () => {
  const h=setup(async()=>({items:[
    resource('local',['rk3568','rk3576']),
    resource('agent',['rk3576'],'ready','agent'),
    resource('offline',['rk3568'],'missing')
  ]}));
  await h.win.openNewConvertCore416('algo','v1');
  h.chip.value='rk3568';
  h.select.value='agent'; h.select.onchange();
  assert.equal(h.select.value,'agent');
  assert.deepEqual(h.chip.options.map(o=>o.value),['','rk3568','rk3576']);
  assert.equal(h.chip.value,'rk3568');
  await h.win.refreshConvertContract428();assert.equal(h.submit.disabled,true);
  h.chip.value='rk3576';await h.win.refreshConvertContract428();assert.equal(h.submit.disabled,false);
  h.select.value='local'; h.select.onchange();
  assert.deepEqual(h.chip.options.map(o=>o.value),['','rk3568','rk3576']);
  assert.ok(h.select.options.some(o=>o.value==='offline'));
  h.select.value='offline';h.select.onchange();
  assert.equal(h.submit.disabled,true);
});

test('T06-T07: SDK failure and resource offline disable conversion without stale chips', async () => {
  let response=ready();
  const h=setup(async()=>response);
  await h.win.openNewConvertCore416('algo','v1');
  response={items:[resource('a800',[], 'missing')]};
  await h.win.refreshVersionConversionResources428();
  assert.equal(h.select.value,'a800');
  assert.equal(h.submit.disabled,true);
  assert.deepEqual(h.chip.options.map(o=>o.value),['','rk3568','rk3576']);
});

test('T09: an older asynchronous response cannot overwrite the latest refresh', async () => {
  let deliverOld;
  const old=new Promise(resolve=>{deliverOld=resolve;});
  let count=0;
  const h=setup(async()=>++count===1?ready():count===2?old:({items:[resource('new',['rk3576'])]}));
  await h.win.openNewConvertCore416('algo','v1');
  const inFlight=h.win.refreshVersionConversionResources428();
  const latest=h.win.refreshVersionConversionResources428();
  await latest;
  deliverOld({items:[resource('old',['rk3568'])]});
  await inFlight;
  assert.equal(h.select.value,'a800');
  assert.equal(h.state.conv428Resources[0].id,'new');
  assert.equal(h.submit.disabled,true);
  assert.deepEqual(h.chip.options.map(o=>o.value),['','rk3568','rk3576']);
});

test('T02 and T14: repeated dialog opens query fresh state (no localStorage as authority)', async () => {
  let models=ready();
  const h=setup(async()=>models);
  await h.win.openNewConvertCore416('algo','v1');
  models={items:[resource('new',['rk3576'])]};
  await h.win.openNewConvertCore416('algo','v1');
  assert.equal(h.calls.length,2);
  assert.equal(h.select.value,'new');
});

test('T06: failed authoritative fetch disables submit, it never restores cached ready capability', async () => {
  let broken=false;
  const h=setup(async()=>{if(broken)throw new Error('API unreachable');return ready();});
  await h.win.openNewConvertCore416('algo','v1');
  broken=true;
  await h.win.refreshVersionConversionResources428();
  assert.equal(h.state.conv428ResourcesCurrent,false);
  assert.equal(h.submit.disabled,true);
  assert.deepEqual(h.chip.options.map(o=>o.value),['','rk3568','rk3576']);
});

test('T10 and T13: RKNN FP16 remains eligible, unsupported FP32 is not selectable', async () => {
  const h=setup(async()=>ready());
  await h.win.openNewConvertCore416('algo','v1');
  h.chip.value='rk3568';await h.win.refreshConvertContract428();
  assert.equal(h.precision.value,'fp16');
  assert.equal(h.precision.options.find(option=>option.value==='fp32').disabled,true);
  h.chip.value=h.radio.value==='sophon'?'bm1688':'rk3568';await h.win.refreshConvertContract428();
  assert.equal(h.submit.disabled,false);
});

test('new conversion UI inherits PT actual precision and size, but RKNN uses only supported output precision',async()=>{
  const h=setup(async()=>ready());
  h.win.loadVersionConversionHistory428=async()=>({
    algorithm:{name:'A'},version:{stored_path:'/tmp/best.pt',version_name:'v2',
      conversion_defaults:{input_size:800,training_precision:'fp32',precision_source:'训练任务实际运行精度'}}
  });
  await h.win.openNewConvertCore416('algo','v2');
  assert.equal(h.elements.conv428Input.value,800);
  assert.match(h.sourceNote.textContent,/源模型训练：FP32 · 800 × 800 px/);
  // This mock resource supports RKNN FP16, not FP32.
  h.chip.value='rk3568';await h.win.refreshConvertContract428();
  assert.equal(h.precision.value,'fp16');
  assert.equal(h.precision.options.find(option=>option.value==='fp32').disabled,true);
  h.radio.value='onnx';
  h.win.refreshConvertResource428();
  assert.equal(h.precision.value,'fp32');
  assert.equal(h.state.conv428ModelDefaults.input_size,800);
});


test('Sophon keeps business chips visible and uses backend-confirmed precision', async () => {
  const h=setup(async()=>({items:[{id:'sophon',name:'TPU-MLIR',kind:'sophon',mode:'remote',status:'ready',
    targets:['sophon'],supported_chips:['bm1688','cv186x'],supported_precisions:['fp16']}]}));
  await h.win.openNewConvertCore416('algo','v1');
  h.radio.value='sophon';h.win.refreshConvertResource428();await h.win.refreshConvertContract428();
  assert.deepEqual(h.chip.options.map(o=>o.value),['','bm1684x','bm1688']);
  assert.equal(h.precision.options.find(o=>o.value==='int8').disabled,true);
  assert.equal(h.precision.options.find(o=>o.value==='fp32').disabled,true);
  assert.match(h.modalMarkup,/conv428Width/);
  assert.match(h.modalMarkup,/conv428Preprocess/);
});

test('Sophon cannot submit when a nominally ready resource omits actual chips', async () => {
  const h=setup(async()=>({items:[{id:'sophon',name:'broken tools',kind:'sophon',mode:'remote',status:'ready',targets:['sophon']}]}));
  await h.win.openNewConvertCore416('algo','v1');
  h.radio.value='sophon';h.win.refreshConvertResource428();await h.win.refreshConvertContract428();
  assert.equal(h.chip.value,'');
  assert.equal(h.submit.disabled,true);
});


test('Sophon remote resource recovery preserves source and full SDK version in the conversion dialog', async () => {
  let mode='missing';
  const h=setup(async()=>({items:mode==='none'?[]:[{id:'remote-sophon',name:'独立算能资源',kind:'sophon',mode:'remote',
    status:mode,targets:mode==='ready'?['sophon']:[],supported_chips:mode==='ready'?['bm1684x','bm1688']:[],
    supported_precisions:mode==='ready'?['fp16']:[],version:mode==='ready'?'v1.30.2-20260831':'',
    message:mode==='missing'?'HTTP 401：远程资源不可用':'远程算能资源可用'}]}));
  await h.win.openNewConvertCore416('algo','v1');
  h.radio.value='sophon';h.win.refreshConvertResource428();await h.win.refreshConvertContract428();
  assert.equal(h.submit.disabled,true);
  assert.match(h.status.innerHTML,/401/);
  mode='ready';await h.win.refreshVersionConversionResources428();
  assert.equal(h.submit.disabled,true); // Two chips require explicit user selection.
  h.chip.value='bm1688';await h.win.refreshConvertContract428();assert.equal(h.submit.disabled,false);
  assert.match(h.status.innerHTML,/远程服务器/);
  assert.match(h.status.innerHTML,/v1\.30\.2-20260831/);
  assert.deepEqual(h.chip.options.map(o=>o.value),['','bm1684x','bm1688']);
  mode='missing';await h.win.refreshVersionConversionResources428();
  assert.equal(h.submit.disabled,true);
  mode='none';await h.win.refreshVersionConversionResources428();
  assert.match(h.status.innerHTML,/尚未配置/);
  assert.equal(h.submit.disabled,true);
});


test('an older dialog response cannot replace a newly opened source catalog or defaults',async()=>{
  const h=setup(async()=>ready());
  let deliver;let count=0;
  h.win.loadVersionConversionHistory428=()=>++count===1?new Promise(r=>deliver=r):Promise.resolve({algorithm:{},version:{version_name:'new',conversion_defaults:{input_width:384,input_height:640}}});
  const old=h.win.openNewConvertCore416('a','old');
  await h.win.openNewConvertCore416('a','new');
  deliver({algorithm:{},version:{version_name:'old',conversion_defaults:{input_width:800,input_height:800}}});
  await old;
  assert.equal(h.state.conv428SourceId,'version::a::new');
});


test('selected resource detection uses one existing detect call and restores the chosen chip',async()=>{
  const h=setup(async()=>ready());await h.win.openNewConvertCore416('a','v');
  h.chip.value='rk3568';await h.win.refreshConvertContract428();
  const api=h.win.api,posts=[];let finish;
  h.win.api=(url,options)=>{if(url.endsWith('/detect/start')){posts.push(url);return new Promise(r=>finish=r)}return api(url,options)};
  const pending=h.win.refreshVersionConversionResources428(true);
  await h.win.refreshVersionConversionResources428(true);
  assert.equal(posts.length,1);assert.equal(posts[0],'/api/v39/deploy/resources/a800/detect/start');
  finish({...resource('a800',['rk3568']),version:'2.3.2'});await pending;
  assert.equal(h.select.value,'a800');assert.equal(h.chip.value,'rk3568');
  assert.equal(h.state.conv428Resources[0].version,'2.3.2');
});


test('selected SDK response cannot restore a chip changed while detection is pending',async()=>{
  const h=setup(async()=>ready());await h.win.openNewConvertCore416('a','v');
  h.chip.value='rk3568';await h.win.refreshConvertContract428();
  const api=h.win.api;let finish;
  h.win.api=(url,options)=>url.endsWith('/detect/start')?new Promise(r=>finish=r):api(url,options);
  const pending=h.win.refreshVersionConversionResources428(true);
  h.chip.value='rk3576';
  finish(resource('a800',['rk3568','rk3576']));await pending;
  assert.equal(h.chip.value,'rk3576');
});


test('failed SDK contract shows a terminal diagnostic instead of a stuck detecting chip',async()=>{
  const h=setup(async()=>ready());await h.win.openNewConvertCore416('a','v');
  h.chip.value='rk3568';h.win.api=async()=>{throw new Error('SDK authentication failed')};
  await h.win.refreshConvertContract428();
  assert.equal(h.submit.disabled,true);assert.match(h.warning.textContent,/authentication failed/);
  assert.doesNotMatch(h.chip.options.find(o=>o.value==='rk3568').textContent,/检测失败/);
  assert.match(h.warning.textContent,/校验失败/);
});


test('failed older dialog load cannot invalidate a newer ready source',async()=>{
  const h=setup(async()=>ready());let fail;let calls=0;
  h.win.loadVersionConversionHistory428=()=>++calls===1?new Promise((_,reject)=>fail=reject):Promise.resolve({version:{stored_path:'/tmp/new.pt'},algorithm:{}});
  const pending=h.win.openNewConvertCore416('a','old');await h.win.openNewConvertCore416('a','new');
  fail(new Error('old history failed'));await pending;
  assert.equal(h.state.conv428ResourcesCurrent,true);assert.equal(h.state.conv428SourceId,'version::a::new');
  assert.doesNotMatch(h.warning.textContent,/old history failed/);
});

test('failed selected detection cannot erase a different ready resource',async()=>{
  const h=setup(async()=>({items:[resource('a',['rk3568']),resource('b',['rk3576'])]}));
  await h.win.openNewConvertCore416('a','v');let fail;const api=h.win.api;
  h.win.api=(url,options)=>url.endsWith('/detect/start')?new Promise((_,reject)=>fail=reject):api(url,options);
  const pending=h.win.refreshVersionConversionResources428(true);h.select.value='b';h.chip.value='rk3576';
  fail(new Error('resource a unauthorized'));await pending;
  assert.equal(h.select.value,'b');assert.equal(h.state.conv428ResourcesCurrent,true);
  assert.equal(h.state.conv428Resources.find(r=>r.id==='b').status,'ready');
});

 test('formal form appears before a stalled resource read; independent catalog/source still hydrate',async()=>{let finish;const h=setup(()=>new Promise(resolve=>finish=resolve));const pending=h.win.openNewConvertCore416('a','v');assert.match(h.modalMarkup,/convert428-create/);await new Promise(resolve=>setImmediate(resolve));assert.equal(h.state.conv428SourceReady,true);assert.ok(h.state.conv428Catalog.vendors.length);assert.equal(h.submit.disabled,true);finish(ready());await pending;assert.equal(h.state.conv428ResourcesCurrent,true)});

test('same conversion configuration shares one in-flight request and reuses its result',async()=>{
  const h=setup(async()=>ready());
  await h.win.openNewConvertCore416('a','v');
  const original=h.win.api;let calls=0,finish;
  h.win.api=(url,options)=>{
    if(!url.endsWith('/deploy/resolve'))return original(url,options);
    calls++;
    return new Promise(resolve=>{finish=()=>Promise.resolve(original(url,options)).then(resolve)});
  };
  h.chip.value='rk3568';
  const one=h.win.refreshConvertContract428(),two=h.win.refreshConvertContract428();
  assert.equal(calls,1);
  finish();await Promise.all([one,two]);
  assert.equal(h.state.conv428Resolved.ready,true);
  await h.win.refreshConvertContract428();
  assert.equal(calls,1);
  h.chip.value='rk3576';
  const changed=h.win.refreshConvertContract428();
  assert.equal(calls,2);
  finish();await changed;
  assert.equal(h.state.conv428Resolved.params.chip,'rk3576');
});

test('network timeout is not an SDK detection failure and never retries automatically',async()=>{
  const h=setup(async()=>ready());
  await h.win.openNewConvertCore416('a','v');
  let calls=0;
  h.chip.value='rk3568';
  h.win.api=async()=>{calls++;const error=new Error('gateway timeout');error.code='REQUEST_TIMEOUT';throw error};
  await h.win.refreshConvertContract428();
  assert.equal(calls,1);
  assert.match(h.warning.textContent,/校验超时/);
  assert.doesNotMatch(h.chip.options.find(x=>x.value==='rk3568').textContent,/检测失败/);
  await h.win.refreshConvertContract428();
  assert.equal(calls,1);
  await h.win.refreshConvertContract428(true);
  assert.equal(calls,2);
  assert.equal(h.submit.disabled,true);
});

test('connection failure is separate from SDK compatibility and offers manual retry',async()=>{
  const h=setup(async()=>ready());
  await h.win.openNewConvertCore416('a','v');
  h.chip.value='rk3568';
  h.win.api=async()=>{throw new TypeError('Failed to fetch')};
  await h.win.refreshConvertContract428();
  assert.match(h.warning.textContent,/连接失败/);
  assert.match(h.warning.textContent,/无法据此判断/);
  assert.doesNotMatch(h.chip.options.find(x=>x.value==='rk3568').textContent,/检测失败/);
  assert.equal(h.submit.disabled,true);
});

test('explicit SDK detection uses a bounded deadline and releases loading after timeout',async()=>{
  const h=setup(async()=>ready());
  await h.win.openNewConvertCore416('a','v');
  let attempts=0;
  h.win.PlatformCore={withRequestDeadline:async(operation,{label})=>{
    if(label==='转换资源检测'||label==='检测状态恢复'){
      if(label==='转换资源检测')attempts++;
      throw Object.assign(new Error('isolated connection deadline'),{code:'REQUEST_TIMEOUT'});
    }
    return operation(new AbortController().signal);
  }};
  await h.win.refreshVersionConversionResources428(true);
  assert.equal(attempts,1);
  assert.equal(h.state.conv428ResourcesCurrent,true);
  assert.match(h.warning.textContent,/isolated connection deadline/);
  await h.win.refreshVersionConversionResources428(true);
  assert.equal(attempts,2);
});

test('failed detect HTTP request does not erase last ready chip capability',async()=>{
  const h=setup(async()=>ready());
  await h.win.openNewConvertCore416('a','v');
  const original=h.win.api;
  h.win.api=(url,options)=>url.endsWith('/detect/start')?Promise.reject(new Error('gateway unavailable')):original(url,options);
  await h.win.refreshVersionConversionResources428(true);
  const resource=h.state.conv428Resources.find(x=>x.id==='a800');
  assert.equal(resource.status,'ready');
  assert.deepEqual(resource.supported_chips,['rk3568','rk3576']);
  assert.match(resource.detection_request_error,/gateway unavailable/);
});

test('long SDK scan is polled by run ID and re-resolves the selected chip when complete',async()=>{
  const h=setup(async()=>ready());await h.win.openNewConvertCore416('a','v');
  h.chip.value='rk3568';
  const original=h.win.api;let starts=0,polls=0;
  h.win.api=(url,opts)=>{
    if(url.endsWith('/detect/start')){starts++;return {...resource('a800',[]),detection:{state:'checking',run_id:'run-one'}}}
    if(url.endsWith('/detect/status')){polls++;return {...resource('a800',['rk3568']),detection:{state:'available'}}}
    return original(url,opts);
  };
  await h.win.refreshVersionConversionResources428(true);
  await h.win.refreshConvertContract428();
  assert.equal(starts,1);assert.equal(polls,1);
  assert.equal(h.chip.value,'rk3568');
  assert.equal(h.state.conv428Resources[0].detection.state,'available');
  assert.equal(h.state.conv428Resolved.ready,true);
});

test('unchanged SDK state and growing evidence age do not repeat compatibility resolves',async()=>{
  const h=setup(async()=>ready());await h.win.openNewConvertCore416('a','v');
  h.chip.value='rk3568';
  const original=h.win.api;let resolves=0,polls=0;
  h.win.api=(url,opts)=>{
    if(url.endsWith('/deploy/resolve')){resolves++;return original(url,opts)}
    if(url.endsWith('/detect/start'))return {...resource('a800',[]),detection:{state:'checking',run_id:'run-one',age_seconds:0}};
    if(url.endsWith('/detect/status')){
      polls++;
      return polls===3
        ? {...resource('a800',['rk3568']),detection:{state:'available',checked_at:'2026-11-02T00:00:00Z',age_seconds:0}}
        : {...resource('a800',[]),detection:{state:'checking',run_id:'run-one',age_seconds:polls*2}};
    }
    return original(url,opts);
  };
  await h.win.refreshVersionConversionResources428(true);
  await h.win.refreshConvertContract428();
  const atFinish=resolves;
  h.state.conv428Resources[0].detection.age_seconds=99;
  await h.win.refreshConvertContract428();
  assert.equal(resolves,atFinish,'elapsed age alone is not a new resolve signature');
  assert.equal(polls,3);
  assert.ok(atFinish<=3,'two identical checking status polls must not re-resolve');
  assert.equal(h.state.conv428Resolved.ready,true);
});

test('reopened dialog resumes a saved checking run with status GET, never starts another SDK scan',async()=>{
  const pending={...resource('a800',[]),detection:{state:'checking',run_id:'existing-run'}};
  const h=setup(async()=>({items:[pending]}));
  const original=h.win.api;let starts=0,polls=0;
  h.win.api=(url,opts)=>{
    if(url.endsWith('/detect/start')){starts++;throw new Error('must not start SDK scan on reopen')}
    if(url.endsWith('/detect/status')){polls++;return {...resource('a800',['rk3568']),detection:{state:'available'}}}
    return original(url,opts);
  };
  await h.win.openNewConvertCore416('a','v');
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(starts,0);assert.ok(polls>=1);
  assert.equal(h.state.conv428Resources[0].detection.state,'available');
});

test('closing conversion dialog during status query abandons rendering, not server scan',async()=>{
  const h=setup(async()=>ready());await h.win.openNewConvertCore416('a','v');
  const original=h.win.api;let resolveStatus;
  h.win.api=(url,opts)=>{
    if(url.endsWith('/detect/start'))return {...resource('a800',[]),detection:{state:'checking',run_id:'in-service'}};
    if(url.endsWith('/detect/status'))return new Promise(resolve=>resolveStatus=resolve);
    return original(url,opts);
  };
  const pending=h.win.refreshVersionConversionResources428(true);
  await new Promise(resolve=>setImmediate(resolve));
  h.win.document.querySelector('.convert428-create').cancelConversionRead428();
  resolveStatus({...resource('a800',['rk3568']),detection:{state:'available'}});
  await pending;
  assert.equal(h.state.conv428Resources[0].detection.state,'checking');
  assert.equal(h.submit.disabled,true);
});
