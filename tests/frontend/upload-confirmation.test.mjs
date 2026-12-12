import test from 'node:test';
import assert from 'node:assert/strict';
import {confirmationRows, decisionGroups, installUploadConfirmationRuntime, uploadSampleSelectionValid} from '../../static/modules/upload-confirmation.js';
const receipt=(id, ids)=>({id,items:ids.map(image_id=>({image_id,decision:'pending',image:{id:image_id,filename:`${image_id}.jpg`}})),upload_request_status:'SUCCEEDED'});
test('optional smart audit receives only selected admitted image IDs and never changes upload decisions',async()=>{
 const state={project:{id:'p'}},opened=[];let posts=0;
 const root={dataset:{},set innerHTML(value){this.html=value;},querySelector:()=>null};
 const container={querySelector:()=>root,firstElementChild:root,children:[root]};
 const runtime=installUploadConfirmationRuntime({getState:()=>state,window:{openSmartMaterialAudit:options=>opened.push(options)},storage:{getItem:()=>null,setItem(){}},
  api:async(_url,options)=>{if(options.method==='POST')posts++;return receipt('batch',['1','2']);}});
 await runtime.open({projectId:'p',batchIds:['batch']});runtime.mount(container);
 root.onchange({target:{dataset:{id:'2'},checked:true}});
 root.onclick({target:{closest:()=>({disabled:false,dataset:{uploadAction:'smart'}})}});
 assert.deepEqual(opened,[{imageIds:['2'],projectId:'p',source:'upload'}]);assert.equal(posts,0);assert.equal(state.annotationQueue414,undefined);
});
test('confirmation identity uses persisted successful images and filters missing, retired, duplicate rows',()=>{
  const a=receipt('a',['1','2']);a.items.push({image_id:'3',decision:'pending',missing:true,image:null});a.items[1].image.retired_at='now';
  assert.deepEqual(confirmationRows([a,receipt('b',['1','4'])]).map(r=>r.image_id),['1','4']);
});
test('mixed selection routes to actual batches and never resubmits decided rows',()=>{
 const a=receipt('a',['1','2']);a.items[1].decision='clean';const rows=confirmationRows([a,receipt('b',['3'])]);
 assert.deepEqual([...decisionGroups(rows,new Set(['1','2','3']),'ready')],[['a',['1']],['b',['3']]]);
 a.clean_task_id='task';assert.throws(()=>decisionGroups(confirmationRows([a]),new Set(['1']),'clean'),/已有清洗任务/);
});
test('post-upload classification needs only a material purpose; labels and categories are optional',()=>{
 assert.equal(uploadSampleSelectionValid(''),false);
 assert.equal(uploadSampleSelectionValid('positive'),true);
 assert.equal(uploadSampleSelectionValid('negative'),true);
});
test('submission refreshes receipts, blocks concurrent duplicate clicks and opens original annotation queue',async()=>{
 const values=new Map();const storage={getItem:k=>values.get(k),setItem:(k,v)=>values.set(k,v)};
 const s={project:{id:'p',labels:['fire']}};let posts=0,intents=0,openId;let release;const gate=new Promise(resolve=>release=resolve);let block=false;
 let server=receipt('a',['1','2']);
 const runtime=installUploadConfirmationRuntime({getState:()=>s,storage,window:{openAnnotation:async id=>openId=id},api:async(url,opt)=>{
   if(opt?.method === 'POST' && url.endsWith('/upload-intent')) {intents++;assert.deepEqual(JSON.parse(opt.body),{image_ids:['1','2'],sample_type:'positive',label_codes:['fire'],category_ids:[]});return {affected:2};}
   if(opt?.method === 'POST'){posts++;assert.deepEqual(JSON.parse(opt.body),{clean_image_ids:[],ready_image_ids:['1','2']});server={...server,items:server.items.map(r=>({...r,decision:'ready'}))};return server;}
   if(block)await gate;return server;
 }});
 await runtime.open({projectId:'p',batchIds:['a'],totalFiles:2});
 // Select through the same rendered checkbox handler without a browser.
 const root={dataset:{},querySelector:()=>null,prepend(){},set innerHTML(v){this.html=v;}};
 const container={querySelector:()=>root,firstElementChild:root,children:[root],replaceChildren(){}};runtime.mount(container);root.onchange({target:{dataset:{uploadAction:'all'},checked:true}});
 root.onchange({target:{dataset:{},name:'uc-kind',value:'positive'}});
 root.onchange({target:{dataset:{ucLabel:'fire'},checked:true}});
 block=true;const first=runtime.submit('ready',{annotate:true});assert.equal(await runtime.submit('ready',{annotate:true}),false);release();assert.equal(await first,true);
 assert.equal(posts,1);assert.equal(intents,1);assert.deepEqual(s.annotationQueue414,['1','2']);assert.equal(openId,'1');
 await runtime.restoreForProject('p');assert.equal(runtime.renderIfActive(),false);
});

test('later does not claim success when confirmation storage cannot persist',async()=>{
 const storage={getItem:()=>null,setItem(){throw new Error('quota')}};let posts=0;
 const runtime=installUploadConfirmationRuntime({getState:()=>({project:{id:'p'}}),storage,
  window:{say(){}},api:async()=>{posts++;return receipt('a',['1']);}});
 await runtime.open({projectId:'p',batchIds:['a'],totalFiles:1});
 const root={dataset:{},querySelector:()=>null,prepend(){},set innerHTML(v){this.html=v;}};
 const container={querySelector:()=>root,firstElementChild:root,children:[root],replaceChildren(){}};
 runtime.mount(container);root.onclick({target:{closest:()=>({disabled:false,dataset:{uploadAction:'later'}})}});
 assert.equal(runtime.renderIfActive(),true);
 assert.match(String(root.html),/上传确认状态未能保存/);
 assert.equal(posts,1);
});

test('negative uploaded images join the pool by category without opening the GT annotation editor',async()=>{
 const s={project:{id:'p',labels:['fire']}},requests=[],root={dataset:{},set innerHTML(v){this.html=v;},querySelector:()=>null};
 const container={querySelector:()=>root,firstElementChild:root,children:[root],replaceChildren(){}};
 let server=receipt('negative-batch',['neg-1']);let annotated=false;
 const runtime=installUploadConfirmationRuntime({getState:()=>s,getContainer:()=>container,window:{openAnnotation:()=>annotated=true},storage:{getItem:()=>null,setItem(){}},api:async(url,opt={})=>{
   if(url.endsWith('/categories'))return {items:[{id:'glare',name:'反光',enabled:true}]};
   if(url.endsWith('/upload-intent')){requests.push(JSON.parse(opt.body));return {affected:1};}
   if(url.endsWith('/decisions')){server={...server,items:server.items.map(row=>({...row,decision:'ready'}))};return server;}
   return server;
 }});
 assert.equal(await runtime.open({projectId:'p',batchIds:['negative-batch']}),true);
 root.onchange({target:{dataset:{uploadAction:'all'},checked:true}});
 root.onchange({target:{name:'uc-kind',dataset:{},value:'negative'}});
 await new Promise(resolve=>setImmediate(resolve));
 assert.match(root.html,/反光/);
 root.onchange({target:{dataset:{ucCategory:'glare'},checked:true}});
 assert.equal(await runtime.submit('ready'),true);
 assert.deepEqual(requests,[{image_ids:['neg-1'],sample_type:'negative',label_codes:[],category_ids:['glare']}]);
 assert.equal(annotated,false);
 assert.equal(s.annotationQueue414,undefined);
});

test('project switch during receipt refresh cannot submit decisions to old project',async()=>{
 const s={project:{id:'p'}};let block=false,release,posts=0;const gate=new Promise(resolve=>release=resolve);
 const runtime=installUploadConfirmationRuntime({getState:()=>s,window:{},storage:{getItem:()=>null,setItem(){}},api:async(_url,opt)=>{if(opt.method==='POST')posts++;if(block)await gate;return receipt('a',['1']);}});
 await runtime.open({projectId:'p',batchIds:['a']});
 const root={dataset:{},set innerHTML(v){},querySelector:()=>null};const box={querySelector:()=>root,firstElementChild:root,children:[root]};runtime.mount(box);root.onchange({target:{dataset:{uploadAction:'all'},checked:true}});
 block=true;const pending=runtime.submit('clean');s.project.id='other';release();assert.equal(await pending,false);assert.equal(posts,0);assert.equal(runtime.renderIfActive(),false);
});
test('deferred pointer restores pending entry without auto-opening and ignores uncommitted requests',async()=>{
 const pointer={projectId:'p',batchIds:['a'],requestIds:['a','missing','processing'],deferred:true};const values=new Map([['material-upload-session:p',JSON.stringify(pointer)]]);
 const runtime=installUploadConfirmationRuntime({getState:()=>({project:{id:'p'}}),window:{},storage:{getItem:k=>values.get(k),setItem:(k,v)=>values.set(k,v)},api:async url=>{
  if(url.endsWith('/missing'))throw Object.assign(new Error('missing'),{httpStatus:404});
  if(url.endsWith('/processing'))return {...receipt('processing',[]),upload_request_status:'PROCESSING'};
  return receipt('a',['1']);
 }});
 assert.equal(await runtime.restoreForProject('p'),true);assert.equal(runtime.renderIfActive(),false);assert.deepEqual(runtime.getSession().batchIds,['a']);
});
test('mid-upload refresh keeps unconfirmed counts visible and manual query recovers original request pointer',async()=>{
 const pointer={projectId:'p',batchIds:[],requestIds:['waiting','notyet'],totalFiles:5};const values=new Map([['material-upload-session:p',JSON.stringify(pointer)]]);let ready=false;const queried=[];
 const root={dataset:{},html:'',set innerHTML(value){this.html=value;}};const box={querySelector:()=>root,firstElementChild:root,children:[root]};
 const runtime=installUploadConfirmationRuntime({getState:()=>({project:{id:'p'}}),getContainer:()=>box,window:{},storage:{getItem:key=>values.get(key),setItem:(key,value)=>values.set(key,value)},api:async url=>{
  queried.push(url);if(url.endsWith('/notyet'))throw Object.assign(new Error('missing'),{httpStatus:404});
  return ready?receipt('waiting',['1','2','3','4','5']):{...receipt('waiting',[]),upload_request_status:'PROCESSING'};
 }});
 assert.equal(await runtime.restoreForProject('p'),true);assert.equal(runtime.renderIfActive(),true);assert.match(root.html,/待核验回执 <b>5<\/b>/);assert.match(root.html,/重新核验上传回执/);
 ready=true;assert.equal(await runtime.open(runtime.getSession()),true);assert.match(root.html,/成功入库 <b>5<\/b>/);assert.match(root.html,/待核验回执 <b>0<\/b>/);assert.equal(queried.length,4);assert.deepEqual(runtime.getSession().requestIds,['waiting','notyet']);
});

test('navigation restore cannot invalidate an opening receipt request or leave loading stuck',async()=>{
 const values=new Map();let runtime,restored;
 const win={setPage:async()=>{restored=await runtime.restoreForProject('p')}};
 runtime=installUploadConfirmationRuntime({getState:()=>({project:{id:'p'}}),window:win,storage:{getItem:k=>values.get(k),setItem:(k,v)=>values.set(k,v)},api:async()=>receipt('a',['1'])});
 assert.equal(await runtime.open({projectId:'p',batchIds:['a']}),true);
 assert.equal(restored,false);
 // Without explicit selection the confirmation applies to every pending row;
 // the purpose defaults to ordinary material, so no extra classification click
 // is required before the server-side receipt check.
 assert.equal(await runtime.submit('ready'),true);
});

test('completed SUCCEEDED session clears the local recovery pointer instead of nagging forever',async()=>{
 const values=new Map([['material-upload-session:p',JSON.stringify({projectId:'p',totalFiles:1,batchIds:['a']})]]);
 let removals=[];
 const storage={getItem:k=>values.get(k),setItem:(k,v)=>values.set(k,v),removeItem:k=>{removals.push(k);values.delete(k)}};
 const done={...receipt('a',['1'])};done.items[0].decision='ready';
 const root={dataset:{},html:'',set innerHTML(value){this.html=value;}};const box={querySelector:()=>root,firstElementChild:root,children:[root]};
 const runtime=installUploadConfirmationRuntime({getState:()=>({project:{id:'p'}}),getContainer:()=>box,window:{},storage,api:async()=>done});
 assert.equal(await runtime.restoreForProject('p'),true);
 assert.equal(runtime.renderIfActive(),false);
 // Confirmation state is removed, but the legacy upload-identity key may be
 // owned by another tab and must not be deleted here.
 assert.equal(values.has('material-upload-confirmation:v1:p:a'),false);
 assert.equal(values.has('material-upload-confirmation:v1:p'),false);
 assert.equal(values.has('material-upload-session:p'),true);
 assert.ok(removals.length>0);
 assert.doesNotMatch(String(root.html),/完成图片上传 · 0 张待处理/);
});

test('a PROCESSING receipt still counts toward the real pending receipt badge',async()=>{
 const pointer={projectId:'p',batchIds:['waiting'],totalFiles:2};
 const values=new Map([['material-upload-session:p',JSON.stringify(pointer)]]);
 const root={dataset:{},html:'',set innerHTML(value){this.html=value;}};const box={querySelector:()=>root,firstElementChild:root,children:[root]};
 const runtime=installUploadConfirmationRuntime({getState:()=>({project:{id:'p'}}),getContainer:()=>box,window:{},storage:{getItem:k=>values.get(k),setItem:(k,v)=>values.set(k,v)},api:async()=>({...receipt('waiting',[]),upload_request_status:'PROCESSING'})});
 assert.equal(await runtime.restoreForProject('p'),true);
 assert.equal(runtime.renderIfActive(),true);
 assert.match(root.html,/待核验回执 <b>2<\/b>/);
});
