import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {zipBatchDuplicateKey, zipFingerprint, zipPartPlan} from '../../static/modules/zip-import-runtime.js';

const realSetTimeout = globalThis.setTimeout;
const realClearTimeout = globalThis.clearTimeout;
function waitWithTimeout(promise, label, timeoutMs = 10_000) {
  return new Promise((resolve, reject) => {
    const timer = realSetTimeout(() => reject(new Error(`等待超时：${label}`)), timeoutMs);
    promise.then(value => {
      realClearTimeout(timer);
      resolve(value);
    }, error => {
      realClearTimeout(timer);
      reject(error);
    });
  });
}
function createSendSignal(sent) {
  const waiters = [];
  return {
    notify() {
      for (const waiter of [...waiters]) {
        if (sent.length >= waiter.count) {
          waiters.splice(waiters.indexOf(waiter), 1);
          waiter.resolve();
        }
      }
    },
    waitFor(count) {
      if (sent.length >= count) return Promise.resolve();
      return new Promise(resolve => waiters.push({count, resolve}));
    },
  };
}

test('large ZIP is divided into deterministic resumable parts', () => {
  const parts = zipPartPlan(21, 8, [0,2]);
  assert.deepEqual(parts, [
    {index:0,start:0,end:8,size:8,completed:true},
    {index:1,start:8,end:16,size:8,completed:false},
    {index:2,start:16,end:21,size:5,completed:true},
  ]);
});

test('ZIP runtime uses multipart upload path and bounded parallelism', () => {
  const source = fs.readFileSync(new URL('../../static/modules/zip-import-runtime.js', import.meta.url), 'utf8');
  assert.match(source, /import\/uploads/);
  assert.match(source, /concurrency=4/);
  assert.match(source, /uploadZipMultipartJob\(project,file/);
  assert.match(source, /retries=2/);
});

test('resume fingerprint includes sampled content so same name size and mtime cannot reuse foreign parts', async () => {
  const makeFile = bytes => {
    const blob = new Blob([Uint8Array.from(bytes)]);
    Object.defineProperty(blob, 'name', {value:'same.zip'});
    Object.defineProperty(blob, 'lastModified', {value:123456});
    return blob;
  };
  const first = makeFile([1,2,3,4,5,6,7,8]);
  const second = makeFile([1,2,3,4,5,6,7,9]);

  const a = await zipFingerprint(first);
  const b = await zipFingerprint(second);

  assert.match(a, /^v2:same\.zip:8:123456:/);
  assert.notEqual(a, b);
});

test('batch duplicate key ignores browser mtime but preserves name size and sampled content identity', () => {
  assert.equal(
    zipBatchDuplicateKey('v2:same.zip:8:1000:abc123'),
    zipBatchDuplicateKey('v2:same.zip:8:2000:abc123'),
  );
  assert.notEqual(
    zipBatchDuplicateKey('v2:same.zip:8:1000:abc123'),
    zipBatchDuplicateKey('v2:same.zip:8:1000:def456'),
  );
  assert.notEqual(
    zipBatchDuplicateKey('v2:same.zip:8:1000:abc123'),
    zipBatchDuplicateKey('v2:renamed.zip:8:1000:abc123'),
  );
});


test('resume sends only missing parts and never merges before all acknowledgements', async () => {
  const {uploadZipMultipartJob}=await import('../../static/modules/zip-import-runtime.js');
  const file=new Blob([Uint8Array.from({length:11},(_,i)=>i)]);
  Object.defineProperty(file,'name',{value:'original.zip'});
  Object.defineProperty(file,'lastModified',{value:1234});
  const sent=[],requests=[];
  const xhrFactory=()=>({
    upload:{},status:200,responseText:'{}',
    open(method,url){this.url=url;this.method=method},
    setRequestHeader(){},
    send(data){sent.push(this.url);this.onload()},
    abort(){this.onabort?.()},
  });
  const fetchImpl=async (url,options)=>{
    requests.push({url,options});
    const body=url.includes('/complete')?{id:'existing',status:'selecting'}:{
      upload_id:'existing',part_size:4,completed_parts:[0],total_parts:3,upload_progress:36,
    };
    return {ok:true,status:200,json:async()=>body};
  };
  const result=await uploadZipMultipartJob('project',file,{fetchImpl,xhrFactory,control:{state:'active',xhrs:new Set(),expectedUploadId:'existing'}});
  assert.equal(result.id,'existing');
  assert.equal(sent.length,2);
  assert.ok(sent.some(s=>s.endsWith('/parts/1')));
  assert.ok(sent.some(s=>s.endsWith('/parts/2')));
  assert.equal(requests.filter(r=>r.url.includes('/complete')).length,1);
  const body=JSON.parse(requests[0].options.body);
  assert.equal(body.resume_upload_id,'existing');
});

test('prefetched native ZIP session is not created twice before multipart transfer', async () => {
  const {uploadZipMultipartJob}=await import('../../static/modules/zip-import-runtime.js');
  const file=new Blob([Uint8Array.from({length:4},(_,i)=>i)]);
  Object.defineProperty(file,'name',{value:'native.zip'});
  Object.defineProperty(file,'lastModified',{value:1234});
  const requests=[],sent=[],sessions=[];
  const xhrFactory=()=>({
    upload:{},status:200,responseText:'{}',
    open(method,url){this.url=url;this.method=method},
    setRequestHeader(){},
    send(){sent.push(this.url);this.onload()},
    abort(){this.onabort?.()},
  });
  const fetchImpl=async (url,options)=>{
    requests.push({url,method:options?.method||'GET',body:options?.body});
    return {ok:true,status:200,json:async()=>url.includes('/complete')
      ? {id:'job-native',status:'selecting'}
      : {upload_id:'prefetched',part_size:8,completed_parts:[],total_parts:1}};
  };
  const prefetched={upload_id:'prefetched',part_size:8,completed_parts:[],total_parts:1};
  const result=await uploadZipMultipartJob('project',file,{
    fetchImpl,xhrFactory,session:prefetched,onSession:session=>sessions.push(session.upload_id),
  });
  assert.equal(result.id,'job-native');
  assert.deepEqual(sessions,['prefetched']);
  assert.equal(requests.filter(r=>r.method==='POST'&&r.url.endsWith('/datasets/default/import/uploads')).length,0);
  assert.equal(requests.filter(r=>r.url.includes('/complete')).length,1);
  assert.deepEqual(sent,['/api/v19/projects/project/import/uploads/prefetched/parts/0']);
});

test('delegated prefetched session is returned read-only without PUT complete or upload events', async () => {
  const {uploadZipMultipartJob, zipSessionReadOnlyJob}=await import('../../static/modules/zip-import-runtime.js');
  const file=new Blob([Uint8Array.from({length:4},(_,i)=>i)]);
  Object.defineProperty(file,'name',{value:'delegated.zip'});
  let puts=0, completes=0, sessions=0;
  const xhrFactory=()=>{puts++;throw new Error('delegated session must not send a part')};
  const fetchImpl=async url=>{if(url.includes('/complete'))completes++;return Response.json({})};
  const session={upload_id:'existing-worker',part_size:8,completed_parts:[0],total_parts:1,
    status:'uploading',job:{id:'existing-worker',status:'merging'}};
  assert.equal(zipSessionReadOnlyJob(session)?.id,'existing-worker');
  assert.equal(zipSessionReadOnlyJob({upload_id:'x',job:{id:'x',status:'uploading'}}),null);
  assert.equal(zipSessionReadOnlyJob({upload_id:'x',job:{id:'x',status:'paused'}}),null);
  const result=await uploadZipMultipartJob('project',file,{fetchImpl,xhrFactory,session,onSession:()=>sessions++});
  assert.equal(result.id,'existing-worker');
  assert.equal(result.status,'merging');
  assert.equal(puts,0);
  assert.equal(completes,0);
  assert.equal(sessions,0);
});

test('cancelling uploading or paused prefetched session stays read-only without PUT complete or upload events', async () => {
  const {uploadZipMultipartJob, zipSessionReadOnlyJob}=await import('../../static/modules/zip-import-runtime.js');
  const file=new Blob([Uint8Array.from({length:4},(_,i)=>i)]);
  Object.defineProperty(file,'name',{value:'cancelling.zip'});
  for (const status of ['uploading','paused']) {
    const job={id:`cancel-${status}`,status,cancel_requested:true,progress:42,file_name:'cancelling.zip'};
    const session={upload_id:job.id,part_size:8,completed_parts:[],total_parts:1,status,upload_progress:42,job};
    assert.equal(zipSessionReadOnlyJob(session)?.id,job.id,'cancel_requested must win over '+status);
    let puts=0, completes=0, sessions=0, progresses=0, phases=0, cancels=0;
    const xhrFactory=()=>{puts++;throw new Error('cancelling session must not send a part')};
    const fetchImpl=async url=>{
      if(String(url).includes('/complete'))completes++;
      if(String(url).includes('/cancel'))cancels++;
      return Response.json({});
    };
    const control={state:'active',xhrs:new Set(),expectedUploadId:job.id};
    const result=await uploadZipMultipartJob('project',file,{
      fetchImpl,xhrFactory,session,control,
      onSession:()=>sessions++,onTransfer:()=>progresses++,onPhase:()=>phases++,
    });
    assert.deepEqual(result,job,'original task id and progress snapshot stay intact');
    assert.equal(puts,0);
    assert.equal(completes,0);
    assert.equal(sessions,0);
    assert.equal(progresses,0);
    assert.equal(phases,0);
    assert.equal(cancels,0);
    assert.equal(control.state,'active','no local temporary upload controller takes over');
    assert.equal(control.xhrs.size,0);
  }
  const merging={id:'cancel-merging',status:'merging',cancel_requested:true};
  assert.equal(zipSessionReadOnlyJob({upload_id:'cancel-merging',part_size:8,completed_parts:[],total_parts:1,job:merging})?.id,'cancel-merging');
  assert.equal(zipSessionReadOnlyJob({upload_id:'normal-up',job:{id:'normal-up',status:'uploading',cancel_requested:false}}),null);
  assert.equal(zipSessionReadOnlyJob({upload_id:'normal-paused',job:{id:'normal-paused',status:'paused'}}),null);
});

test('ordinary uploading and paused jobs without cancellation keep resumable upload behavior', async () => {
  const {uploadZipMultipartJob}=await import('../../static/modules/zip-import-runtime.js');
  const file=new Blob([Uint8Array.from({length:8},(_,i)=>i)]);
  Object.defineProperty(file,'name',{value:'normal.zip'});
  for (const [status,completed,expectedParts] of [['uploading',[],[0,1]],['paused',[0],[1]]]) {
    const sent=[];
    const xhrFactory=()=>({
      upload:{},status:200,responseText:'{}',
      open(method,url){this.url=url},
      setRequestHeader(){},
      send(){sent.push(this.url);this.onload()},
      abort(){this.onabort?.()},
    });
    let completes=0;
    const fetchImpl=async url=>{
      if(String(url).endsWith('/complete')){completes++;return Response.json({id:'normal-job',status:'selecting'})}
      return Response.json({});
    };
    const session={upload_id:'normal-session',part_size:4,completed_parts:completed,total_parts:2,status,
      job:{id:'normal-session',status,cancel_requested:false}};
    let sessions=0;
    const result=await uploadZipMultipartJob('project',file,{fetchImpl,xhrFactory,session,onSession:()=>sessions++});
    assert.equal(result.id,'normal-job');
    assert.equal(sessions,1);
    assert.equal(completes,1);
    assert.deepEqual(sent.map(url=>url.split('/parts/')[1]),expectedParts.map(String));
  }
});

test('parallel part failure stops retries aborts siblings and eliminates late PUT and progress', async (t) => {
  t.mock.timers.enable({apis:['setTimeout']});
  const {uploadZipMultipartJob}=await import('../../static/modules/zip-import-runtime.js');
  const file=new File([new Uint8Array(8)],'parallel.zip',{lastModified:1});
  const xhrs=[],sent=[],events=[];let completeCalls=0;
  const sendSignal=createSendSignal(sent);
  const xhrFactory=()=>({
    upload:{},status:200,responseText:'{}',aborted:false,
    open(method,url){this.url=url;this.method=method},
    setRequestHeader(){},
    send(){sent.push(this.url);xhrs.push(this);sendSignal.notify()},
    abort(){if(this.aborted)return;this.aborted=true;this.onabort?.()},
  });
  const fetchImpl=async url=>{
    if(url.endsWith('/complete')){completeCalls++;return Response.json({id:'parallel',status:'selecting'})}
    return Response.json({upload_id:'parallel',part_size:4,completed_parts:[],total_parts:2});
  };
  const control={state:'active',xhrs:new Set()};
  const task=uploadZipMultipartJob('p',file,{fetchImpl,xhrFactory,control,onTransfer:event=>events.push(event),concurrency:2,retries:2});
  const outcome=task.then(()=>null,error=>error);
  const drainRetryScheduling=()=>new Promise(resolve=>setImmediate(resolve));
  await waitWithTimeout(sendSignal.waitFor(2),'initial two part sends');
  assert.equal(sent.length,2);
  const first=xhrs[0],sibling=xhrs[1];
  first.onerror?.();
  await drainRetryScheduling();
  t.mock.timers.tick(300);
  await waitWithTimeout(sendSignal.waitFor(3),'first retry part send');
  assert.equal(sent.length,3);
  xhrs[2].onerror?.();
  await drainRetryScheduling();
  t.mock.timers.tick(600);
  await waitWithTimeout(sendSignal.waitFor(4),'second retry part send');
  assert.equal(sent.length,4);
  xhrs[3].onerror?.();
  const error=await waitWithTimeout(outcome,'overall failure outcome');
  assert.match(String(error?.message||error),/分片 1 网络连接中断/);
  assert.equal(sibling.aborted,true);
  assert.equal(completeCalls,0);
  assert.ok(events.every(event=>event.totalParts===2));
  const eventCountAtFailure=events.length;
  t.mock.timers.tick(10000);await drainRetryScheduling();
  assert.equal(sent.length,4,'no new PUT after overall failure');
  assert.equal(events.length,eventCountAtFailure,'no progress callbacks after overall failure');
  assert.equal(completeCalls,0);
  assert.equal(sent.filter(url=>url.endsWith('/parts/0')).length,3,'two retries only');
});

test('transient part interruption still retries once and completes exactly once', async (t) => {
  t.mock.timers.enable({apis:['setTimeout']});
  const {uploadZipMultipartJob}=await import('../../static/modules/zip-import-runtime.js');
  const file=new File([new Uint8Array(8)],'retry.zip',{lastModified:1});
  const xhrs=[],sent=[];let completeCalls=0;
  const sendSignal=createSendSignal(sent);
  const xhrFactory=()=>({
    upload:{},status:200,responseText:'{}',
    open(method,url){this.url=url;this.method=method},
    setRequestHeader(){},
    send(){sent.push(this.url);xhrs.push(this);sendSignal.notify()},
    abort(){this.onabort?.()},
  });
  const fetchImpl=async url=>{
    if(url.endsWith('/complete')){completeCalls++;return Response.json({id:'retry-job',status:'selecting'})}
    return Response.json({upload_id:'retry',part_size:4,completed_parts:[],total_parts:2});
  };
  const task=uploadZipMultipartJob('p',file,{fetchImpl,xhrFactory,onTransfer:()=>{},concurrency:2,retries:2});
  await waitWithTimeout(sendSignal.waitFor(2),'initial two part sends');
  assert.equal(sent.length,2);
  xhrs[0].onerror?.();
  await new Promise(resolve=>setImmediate(resolve));
  t.mock.timers.tick(300);
  await waitWithTimeout(sendSignal.waitFor(3),'retry part send');
  assert.equal(sent.length,3);
  xhrs[1].onload?.();
  xhrs[2].onload?.();
  const result=await waitWithTimeout(task,'upload completion');
  assert.equal(result.id,'retry-job');
  assert.equal(completeCalls,1);
  assert.equal(sent.length,3,'only the failed part is re-sent once');
  assert.equal(sent.filter(url=>url.endsWith('/parts/1')).length,1);
  assert.equal(sent.filter(url=>url.endsWith('/parts/0')).length,2);
});

test('ZIP complete lost response recovers using the same durable job id without a second complete POST', async () => {
  const {completeZipUpload}=await import('../../static/modules/zip-import-runtime.js');
  const requests=[];
  const fetchImpl=async (url, options={})=>{
    requests.push({url, method:options.method || 'GET'});
    if (url.endsWith('/complete')) throw new TypeError('Failed to fetch');
    return {ok:true,status:200,json:async()=>({id:'job-42',status:'merging',stage:'正在合并 ZIP 分片'})};
  };
  const result=await completeZipUpload('p1','job-42',{fetchImpl});
  assert.equal(result.status,'merging');
  assert.equal(requests.filter(x=>x.method==='POST').length,1);
  assert.equal(requests.filter(x=>x.method==='GET').length,1);
});

test('multipart completedParts reports only acknowledged PUTs while other workers are dispatched',async()=>{
  const {uploadZipMultipartJob}=await import('../../static/modules/zip-import-runtime.js');
  const f=new File([new Uint8Array(12)],'confirmed.zip',{lastModified:1});
  const pending=[],events=[];
  const xhrFactory=()=>({upload:{},status:200,responseText:'{}',open(){},setRequestHeader(){},send(){pending.push(this)},abort(){this.onabort?.()}});
  const fetchImpl=async url=>Response.json(url.endsWith('/complete')?{id:'confirmed',status:'selecting'}:{upload_id:'confirmed',part_size:4,completed_parts:[],total_parts:3});
  const task=uploadZipMultipartJob('p',f,{fetchImpl,xhrFactory,onTransfer:event=>events.push(event)});
  for(let i=0;i<100&&pending.length<3;i++)await new Promise(resolve=>setTimeout(resolve,5));
  assert.equal(pending.length,3);
  pending[0].onload();await new Promise(resolve=>setImmediate(resolve));
  assert.equal(events.at(-1).completedParts,1);
  pending[1].onload();pending[2].onload();await task;
  assert.equal(events.at(-1).completedParts,3);
});

test('ZIP complete unknown network state remains recoverable and never blindly retries POST', async () => {
  const {completeZipUpload}=await import('../../static/modules/zip-import-runtime.js');
  const requests=[];
  const fetchImpl=async (url,options={})=>{
    requests.push({url,method:options.method || 'GET'});
    throw new TypeError('Failed to fetch');
  };
  await assert.rejects(
    completeZipUpload('p1','job-42',{fetchImpl}),
    error=>error.zipCompletionUncertain===true && /不要重复上传/.test(error.message) && /job-42/.test(error.message),
  );
  assert.deepEqual(requests.map(x=>x.method),['POST','GET']);
});

test('ZIP complete HTTP rejection is not treated as a network acknowledgement', async () => {
  const {completeZipUpload}=await import('../../static/modules/zip-import-runtime.js');
  const requests=[];
  const fetchImpl=async (url,options={})=>{
    requests.push({url,method:options.method||'GET'});
    return {ok:false,status:409,json:async()=>({detail:'ZIP 分片尚未全部上传：44/46'})};
  };
  await assert.rejects(completeZipUpload('p1','job-44',{fetchImpl}),/44\/46/);
  assert.equal(requests.length,1);
});

test('ZIP runtime has one active task-center polling owner and a declared modal status',()=>{
  const source=fs.readFileSync(new URL('../../static/modules/zip-import-runtime.js',import.meta.url),'utf8');
  assert.match(source,/pollOwner:'zip-import-runtime'/);
  assert.match(source,/function body\(job\)\{\s*const s=status\(job\)/);
  assert.match(source,/catch \(refreshError\) \{/);
  assert.match(source,/publishTaskCenterJob\(project,provisional\)/);
});

test('legacy ZIP dock patches text without replacing its content during progress updates',()=>{
  const source=fs.readFileSync(new URL('../../static/modules/zip-import-runtime.js',import.meta.url),'utf8');
  const render=source.match(/function render\(\)\{([\s\S]*?)\n  function clearPoll\(\)/)?.[1];
  assert.ok(render, 'ZIP render must be present');
  assert.doesNotMatch(render,/d\.innerHTML=/);
  assert.match(render,/updateDockContent\(d,/);
  assert.match(source,/data-zip-dock-title/);
  assert.match(source,/heading\.textContent!==title/);
});

test('unconfirmed ZIP network completion leaves durable status polling enabled but blocks false upload progress',()=>{
  const source=fs.readFileSync(new URL('../../static/modules/zip-import-runtime.js',import.meta.url),'utf8');
  assert.match(source,/zipCompletionUncertain=true/);
  assert.match(source,/status:'WAITING'/);
  assert.match(source,/browserTransfer:false,resumeRequired:true,pollOwner:''/);
});

test('interrupted ZIP view exposes pause resume and safe cancellation without stacking a second modal',()=>{
  const source=fs.readFileSync(new URL('../../static/modules/zip-import-runtime.js',import.meta.url),'utf8');
  assert.match(source,/pauseUpload\('/);
  assert.match(source,/promptResume\('/);
  assert.match(source,/cancelJob\('/);
  assert.match(source,/\/import\/jobs\/\$\{encodeURIComponent\(jobId\)\}\/cancel/);
  assert.match(source,/input\.closest\?\.\('\.modal'\)/);
  assert.doesNotMatch(source,/window\.closeModal\?\.\(\);open\(\);render\(\)/);
  assert.match(source,/xhr\.timeout=180000/);
  assert.match(source,/xhr\.ontimeout=/);
});

test('failed ZIP network transfer releases stale active controller so same-file retry stays possible',()=>{
  const source=fs.readFileSync(new URL('../../static/modules/zip-import-runtime.js',import.meta.url),'utf8');
  // Paused/cancelled sessions deliberately retain control for later resumption;
  // only failed active transfers should drop the stale browser-owned controller.
  assert.match(source,/catch\(e\)\{const lastUploadProgress=Number\(uploading\?\.progress\|\|0\)/);
  assert.match(source,/if\(uploadControl===control&&control\.state==='active'\)uploadControl=null/);
  assert.match(source,/if\(control\.state==='paused'\|\|control\.state==='cancelled'\)return null/);
});
