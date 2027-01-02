import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';
import {
  activateReadSnapshotScope,invalidateReadSnapshots,readCachedSnapshot,readSnapshot,refreshReadSnapshot,
  beginReadSnapshotTask,completeReadSnapshotTask,hasPendingReadSnapshotTasks,type ReadSnapshot,
} from '../src/app/workspace-read-cache';

const algorithms:ReadSnapshot={projectId:'p',group:'algorithms',identity:'page:1',ttlMs:60_000};
const tasks:ReadSnapshot={projectId:'p',group:'training-tasks',identity:'page:1',ttlMs:5_000};
const signal=()=>new AbortController().signal;
function deferred<T>(){let resolve!:(value:T)=>void;const promise=new Promise<T>(done=>{resolve=done});return {promise,resolve};}
async function waitFor(predicate:()=>boolean){
  for(let index=0;index<100;index++){
    if(predicate())return;
    await new Promise<void>(resolve=>setImmediate(resolve));
  }
  throw new Error('condition was not reached');
}

test.beforeEach(()=>activateReadSnapshotScope('actor','p'));
test.afterEach(()=>activateReadSnapshotScope('',''));

test('workspace reads coalesce while callers can cancel independently',async()=>{
  let finish!:(value:{count:number})=>void;
  const data=new Promise<{count:number}>(resolve=>{finish=resolve});
  let calls=0;
  const read=async(requestSignal:AbortSignal)=>{
    calls++;
    const value=await data;
    requestSignal.throwIfAborted();
    return value;
  };
  const first=new AbortController();
  const dismissed=refreshReadSnapshot(algorithms,read,first.signal);
  const remaining=refreshReadSnapshot(algorithms,read,signal());
  first.abort();
  await expect(dismissed).rejects.toHaveProperty('name','AbortError');
  finish({count:7});
  await expect(remaining).resolves.toEqual({count:7});
  expect(calls).toBe(1);
  const snapshot=readCachedSnapshot<{count:number}>(algorithms)!;
  snapshot.count=8;
  expect(readCachedSnapshot(algorithms)).toEqual({count:7});
});

test('explicit snapshot readers reuse cache within TTL and async work blocks reuse until completed',async()=>{
  let calls=0;
  const read=async()=>({count:++calls});
  const first=await readSnapshot(algorithms,read,signal());
  expect(first).toEqual({value:{count:1},source:'network'});
  const second=await readSnapshot(algorithms,read,signal());
  expect(second).toEqual({value:{count:1},source:'cache'});
  expect(calls).toBe(1);
  invalidateReadSnapshots(['algorithms'],'p');
  expect((await readSnapshot(algorithms,read,signal())).value.count).toBe(2);
  beginReadSnapshotTask(['algorithms'],'p','task-a');
  beginReadSnapshotTask(['algorithms'],'p','task-b');
  expect((await readSnapshot(algorithms,read,signal())).value.count).toBe(3);
  expect((await readSnapshot(algorithms,read,signal())).value.count).toBe(4);
  expect(readCachedSnapshot(algorithms)).toBeUndefined();
  expect(completeReadSnapshotTask(['algorithms'],'p','task-a')).toBe(true);
  expect(hasPendingReadSnapshotTasks(['algorithms'],'p')).toBe(true);
  expect((await readSnapshot(algorithms,read,signal())).value.count).toBe(5);
  expect(completeReadSnapshotTask(['algorithms'],'p','task-a')).toBe(false);
  expect(completeReadSnapshotTask(['algorithms'],'p','unrelated')).toBe(false);
  expect(hasPendingReadSnapshotTasks(['algorithms'],'p')).toBe(true);
  expect(completeReadSnapshotTask(['algorithms'],'p','task-b')).toBe(true);
  expect(hasPendingReadSnapshotTasks(['algorithms'],'p')).toBe(false);
  expect((await readSnapshot(algorithms,read,signal())).value.count).toBe(6);
  expect((await readSnapshot(algorithms,read,signal())).value.count).toBe(6);
  expect(completeReadSnapshotTask(['algorithms'],'p','task-b')).toBe(false);
  expect((await readSnapshot(algorithms,read,signal())).source).toBe('cache');
});

test('real material batch acceptance protects cache per task and terminal reads release independently',async()=>{
  const originalFetch=globalThis.fetch;
  const batch='/api/v62/projects/p/material-batches';
  const status:Record<string,string>={A:'QUEUED',B:'QUEUED'};
  globalThis.fetch=(async(input:RequestInfo|URL,init?:RequestInit)=>{
    const url=String(input),method=(init?.method||'GET').toUpperCase();
    if(url===batch&&method==='POST'){
      const body=JSON.parse(String(init?.body||'{}'));
      const taskId=body.request_id;
      return new Response(JSON.stringify({id:taskId,task_id:taskId,project_id:'p',status:'QUEUED',operation:'MARK_CLEAN_SKIPPED'}),{status:200,headers:{'Content-Type':'application/json'}});
    }
    const match=/\/material-batches\/([^/]+)$/.exec(url);
    if(match&&method==='GET'){
      const taskId=decodeURIComponent(match[1]);
      return new Response(JSON.stringify({id:taskId,task_id:taskId,project_id:'p',status:status[taskId]||'SUCCEEDED'}),{status:200,headers:{'Content-Type':'application/json'}});
    }
    return new Response(JSON.stringify({detail:'unexpected'}),{status:404,headers:{'Content-Type':'application/json'}});
  }) as typeof fetch;
  try{
    activateReadSnapshotScope('actor','p');
    const {submitMaterialAssignment}=await import('../src/api/material-batches');
    const {request}=await import('../src/app/http');
    const signal=()=>new AbortController().signal;
    const materials:ReadSnapshot={projectId:'p',group:'materials',identity:'page:1',ttlMs:30_000};
    let reads=0;
    const read=async()=>({rows:++reads});
    const selection={scope:'FILTERED' as const,filters:{query:'x'},repository_revision:7};
    await submitMaterialAssignment('p',{operation:'MOVE_DATASET',selection_spec:selection,options:{},request_id:'A'},signal());
    await submitMaterialAssignment('p',{operation:'MOVE_DATASET',selection_spec:selection,options:{},request_id:'B'},signal());
    expect(hasPendingReadSnapshotTasks(['materials'],'p')).toBe(true);
    expect((await readSnapshot(materials,read,signal())).value.rows).toBe(1);
    expect((await readSnapshot(materials,read,signal())).value.rows).toBe(2);
    status.A='SUCCEEDED';
    await request(`${batch}/A`,{signal:signal()});
    expect(hasPendingReadSnapshotTasks(['materials'],'p')).toBe(true);
    expect((await readSnapshot(materials,read,signal())).value.rows).toBe(3);
    status.B='SUCCEEDED';
    await request(`${batch}/B`,{signal:signal()});
    expect(hasPendingReadSnapshotTasks(['materials'],'p')).toBe(false);
    expect((await readSnapshot(materials,read,signal())).value.rows).toBe(4);
    expect((await readSnapshot(materials,read,signal()))).toEqual({value:{rows:4},source:'cache'});
    // Duplicate/unrelated completion observations cannot clear another project's state or drop fresh cache.
    await request(`${batch}/A`,{signal:signal()});
    await request(`${batch}/unrelated`,{signal:signal()});
    expect((await readSnapshot(materials,read,signal())).source).toBe('cache');
  }finally{globalThis.fetch=originalFetch;activateReadSnapshotScope('','')}
});

test('real storage import scan and confirm release cache protection only at settled states and never cache mid-task results',async()=>{
  const originalFetch=globalThis.fetch;
  const base='/api/v61/projects/p/storage-imports';
  const statuses:Record<string,string>={};
  const json=(data:unknown,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}});
  globalThis.fetch=(async(input:RequestInfo|URL,init?:RequestInit)=>{
    const url=String(input),method=(init?.method||'GET').toUpperCase();
    if(url===base+'/scan'&&method==='POST'){
      const body=JSON.parse(String(init?.body||'{}'));
      const id=String(body.marker||'T-scan');
      statuses[id]='QUEUED';
      return json({task_id:id,project_id:'p',kind:'MATERIAL_IMPORT',status:'QUEUED'});
    }
    const confirm=/\/storage-imports\/([^/]+)\/confirm$/.exec(url);
    if(confirm&&method==='POST'){
      const id=decodeURIComponent(confirm[1]);
      statuses[id]='RUNNING';
      return json({task_id:id,project_id:'p',kind:'MATERIAL_IMPORT',status:'RUNNING'});
    }
    const detail=/\/storage-imports\/([^/]+)$/.exec(url);
    if(detail&&method==='GET'){
      const id=decodeURIComponent(detail[1]);
      return json({task_id:id,project_id:'p',kind:'MATERIAL_IMPORT',status:statuses[id]||'QUEUED'});
    }
    return json({detail:'unexpected'},404);
  }) as typeof fetch;
  try{
    activateReadSnapshotScope('actor','p');
    const {request}=await import('../src/app/http');
    const signal=()=>new AbortController().signal;
    const materials:ReadSnapshot={projectId:'p',group:'materials',identity:'page:1',ttlMs:30_000};
    let rows=0;
    const read=async()=>({rows:++rows});
    // Start from a verified cache entry; task acceptance must invalidate it.
    expect((await readSnapshot(materials,read,signal())).source).toBe('network');
    await request(base+'/scan',{method:'POST',body:JSON.stringify({marker:'T-scan'})});
    expect(hasPendingReadSnapshotTasks(['materials','negative-pool'],'p')).toBe(true);
    expect(readCachedSnapshot(materials)).toBeUndefined();
    expect(await readSnapshot(materials,read,signal())).toEqual({value:{rows:2},source:'network'});
    expect(await readSnapshot(materials,read,signal())).toEqual({value:{rows:3},source:'network'});
    expect(readCachedSnapshot(materials)).toBeUndefined();
    // Running keeps the task protected.
    statuses['T-scan']='RUNNING';
    await request(base+'/T-scan',{signal:signal()});
    expect(hasPendingReadSnapshotTasks(['materials','negative-pool'],'p')).toBe(true);
    // Waiting for human confirmation has no active material writer; it must not block the project forever.
    statuses['T-scan']='AWAITING_CONFIRMATION';
    await request(base+'/T-scan',{signal:signal()});
    expect(hasPendingReadSnapshotTasks(['materials','negative-pool'],'p')).toBe(false);
    expect(await readSnapshot(materials,read,signal())).toEqual({value:{rows:4},source:'network'});
    expect(await readSnapshot(materials,read,signal())).toEqual({value:{rows:4},source:'cache'});
    // Confirming starts a real writer again; the old pre-confirm snapshot is invalidated.
    await request(base+'/T-scan/confirm',{method:'POST',body:JSON.stringify({label_mapping:{},accept_quality_report:false})});
    expect(hasPendingReadSnapshotTasks(['materials','negative-pool'],'p')).toBe(true);
    expect(readCachedSnapshot(materials)).toBeUndefined();
    expect(await readSnapshot(materials,read,signal())).toEqual({value:{rows:5},source:'network'});
    expect(await readSnapshot(materials,read,signal())).toEqual({value:{rows:6},source:'network'});
    // Terminal read releases; the first ordinary read after completion is network and establishes a new snapshot.
    statuses['T-scan']='SUCCEEDED';
    await request(base+'/T-scan',{signal:signal()});
    expect(hasPendingReadSnapshotTasks(['materials','negative-pool'],'p')).toBe(false);
    expect(await readSnapshot(materials,read,signal())).toEqual({value:{rows:7},source:'network'});
    expect(await readSnapshot(materials,read,signal())).toEqual({value:{rows:7},source:'cache'});
    // Every formal terminal state releases independently; intermediate task data never becomes cache truth.
    for(const terminal of ['FAILED','CANCELLED','PARTIAL_SUCCESS','BLOCKED_BY_ENVIRONMENT','BLOCKED_BY_HARDWARE']){
      const id='T-'+terminal;
      await request(base+'/scan',{method:'POST',body:JSON.stringify({marker:id})});
      expect(hasPendingReadSnapshotTasks(['materials','negative-pool'],'p')).toBe(true);
      statuses[id]=terminal;
      await request(base+'/'+id,{signal:signal()});
      expect(hasPendingReadSnapshotTasks(['materials','negative-pool'],'p')).toBe(false);
    }
  }finally{globalThis.fetch=originalFetch;activateReadSnapshotScope('','')}
});

test('forced authoritative refresh supersedes in-flight reads and revision families retire stale snapshots',async()=>{
  type PoolValue={rev:string;row:string};
  const pool=(page:number,filter='q1'):ReadSnapshot=>({projectId:'p',group:'negative-pool',
    identity:JSON.stringify(['public-pool',filter,page,48]),ttlMs:30_000});
  const family=(force=false)=>({force,family:'public-pool',revisionOf:(value:PoolValue)=>value.rev});
  const p1=pool(1),p2=pool(2),alpha=pool(1,'alpha'),beta=pool(1,'beta');
  await refreshReadSnapshot(p1,async()=>({rev:'3',row:'r1'}),signal(),family());
  await refreshReadSnapshot(p2,async()=>({rev:'3',row:'r2'}),signal(),family());
  expect(readCachedSnapshot<PoolValue>(p1)).toEqual({rev:'3',row:'r1'});
  expect(readCachedSnapshot<PoolValue>(p2)).toEqual({rev:'3',row:'r2'});
  let oldStarted!:()=>void,resolveOld!:(value:PoolValue)=>void;
  const oldStartedPromise=new Promise<void>(resolve=>{oldStarted=resolve});
  const oldResult=refreshReadSnapshot(p1,()=>{
    oldStarted();
    return new Promise<PoolValue>(resolve=>{resolveOld=resolve});
  },new AbortController().signal,family());
  await oldStartedPromise;
  let newStarted!:()=>void,resolveNew!:(value:PoolValue)=>void;
  const newStartedPromise=new Promise<void>(resolve=>{newStarted=resolve});
  const forced=refreshReadSnapshot(p1,()=>{
    newStarted();
    return new Promise<PoolValue>(resolve=>{resolveNew=resolve});
  },signal(),family(true));
  await newStartedPromise;
  resolveNew({rev:'4',row:'latest'});
  await expect(forced).resolves.toEqual({rev:'4',row:'latest'});
  // The in-flight older page request resolves after the authoritative query; it cannot win.
  resolveOld({rev:'3',row:'old'});
  await expect(oldResult).rejects.toHaveProperty('name','AbortError');
  expect(readCachedSnapshot<PoolValue>(p1)).toEqual({rev:'4',row:'latest'});
  // A revision change retires sibling pages of the same public-pool family, without numeric comparison.
  expect(readCachedSnapshot<PoolValue>(p2)).toBeUndefined();
  // A page request already in flight when a newer revision lands also cannot write stale data.
  let page2Started!:()=>void,resolvePage2!:(value:PoolValue)=>void;
  const page2StartedPromise=new Promise<void>(resolve=>{page2Started=resolve});
  const stalePage2=refreshReadSnapshot(p2,()=>{
    page2Started();
    return new Promise<PoolValue>(resolve=>{resolvePage2=resolve});
  },signal(),family());
  await page2StartedPromise;
  await expect(refreshReadSnapshot(p1,async()=>({rev:'5',row:'newer'}),signal(),family(true))).resolves.toEqual({rev:'5',row:'newer'});
  resolvePage2({rev:'4',row:'stale-page-two'});
  await expect(stalePage2).resolves.toEqual({rev:'4',row:'stale-page-two'});
  expect(readCachedSnapshot<PoolValue>(p2)).toBeUndefined();
  // Different filters and pages have independent cache identities.
  await refreshReadSnapshot(alpha,async()=>({rev:'5',row:'alpha-row'}),signal(),family());
  await refreshReadSnapshot(beta,async()=>({rev:'5',row:'beta-row'}),signal(),family());
  expect((await readSnapshot(alpha,async()=>{throw new Error('must stay cached')},signal())).value).toEqual({rev:'5',row:'alpha-row'});
  expect((await readSnapshot(beta,async()=>{throw new Error('must stay cached')},signal())).value).toEqual({rev:'5',row:'beta-row'});
  // Ordinary readSnapshot caching also records the family revision so a later authoritative revision retires siblings.
  const p3=pool(3,'catalog-check'),p4=pool(4,'catalog-check');
  await readSnapshot(p3,async()=>({rev:'7',row:'p3'}),signal(),family());
  expect(readCachedSnapshot<PoolValue>(p3)).toEqual({rev:'7',row:'p3'});
  await refreshReadSnapshot(p4,async()=>({rev:'8',row:'p4'}),signal(),family(true));
  expect(readCachedSnapshot<PoolValue>(p3)).toBeUndefined();
  expect(readCachedSnapshot<PoolValue>(p4)).toEqual({rev:'8',row:'p4'});
  // Scope changes cancel an authoritative request and prevent it from writing into the new scope.
  let scopedStarted!:()=>void,resolveScoped!:(value:PoolValue)=>void;
  const scopedStartedPromise=new Promise<void>(resolve=>{scopedStarted=resolve});
  const scoped=refreshReadSnapshot(pool(3),()=>{
    scopedStarted();
    return new Promise<PoolValue>(resolve=>{resolveScoped=resolve});
  },signal(),family(true));
  await scopedStartedPromise;
  activateReadSnapshotScope('other-actor','p');
  resolveScoped({rev:'9',row:'must-not-write'});
  await expect(scoped).rejects.toHaveProperty('name','AbortError');
  activateReadSnapshotScope('actor','p');
  expect(readCachedSnapshot<PoolValue>(pool(3))).toBeUndefined();
});

test('real material batch, label unify, import job and generic task observations close the accepted task lifecycle',async()=>{
  const originalFetch=globalThis.fetch;
  const json=(data:unknown,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}});
  const batch={id:'M-by',task_id:'M-by',project_id:'p',operation:'MOVE_DATASET',status:'QUEUED'};
  let nextBatch='M-by',mWrongReads=0,mProjectReads=0;
  const importStates:Record<string,string>={'up-1':'done','up-2':'selecting','job-2':'SUCCEEDED','job-3':'done'};
  globalThis.fetch=(async(input:RequestInfo|URL,init?:RequestInit)=>{
    const url=String(input),method=(init?.method||'GET').toUpperCase();
    if(url==='/api/v62/projects/p/material-batches'&&method==='POST'){
      const id=nextBatch;
      return json({...batch,id,task_id:id,status:'QUEUED'});
    }
    if(url==='/api/v62/projects/p/material-batches'&&method==='GET'){
      return json({items:[{id:'M-list',task_id:'M-list',project_id:'p',status:'PARTIAL_SUCCESS'}],next_cursor:null});
    }
    if(url==='/api/v62/projects/p/material-batches/by-request/req-by'){
      return json({...batch,status:'SUCCEEDED'});
    }
    const batchDetail=/^\/api\/v62\/projects\/p\/material-batches\/([^/]+)$/.exec(url);
    if(batchDetail&&method==='GET'){
      const id=decodeURIComponent(batchDetail[1]);
      if(id==='M-wrong'){
        const mismatch=mWrongReads++===0;
        return json({id,task_id:mismatch?'OTHER':id,project_id:'p',status:'SUCCEEDED'});
      }
      if(id==='M-project'){
        const mismatch=mProjectReads++===0;
        return json({id,task_id:id,project_id:mismatch?'q':'p',status:'SUCCEEDED'});
      }
      return json({id,task_id:id,project_id:'p',status:'SUCCEEDED'});
    }
    if(url==='/api/v54/projects/p/labels/unify'&&method==='POST'){
      return json({id:'U1',task_id:'U1',project_id:'p',status:'QUEUED'});
    }
    if(url==='/api/v19/projects/p/import/uploads/up-1/complete'&&method==='POST'){
      return json({id:'up-1',project_id:'p',status:'running'});
    }
    if(url==='/api/v19/projects/p/import/uploads/up-2/complete'&&method==='POST'){
      return json({id:'up-2',project_id:'p',status:'selecting'});
    }
    if(url==='/api/v19/projects/p/import/jobs/job-2/start'&&method==='POST'){
      return json({id:'job-2',project_id:'p',status:'queued'});
    }
    if(url==='/api/v19/projects/p/import/jobs/job-3/start'&&method==='POST'){
      return json({id:'job-3',project_id:'p',status:'queued'});
    }
    if(url==='/api/v19/projects/p/import/jobs/job-3/retry-folder-classification'&&method==='POST'){
      return json({id:'job-3',project_id:'p',status:'done'});
    }
    if(url==='/api/v19/projects/p/datasets/ds-1/import/jobs'&&method==='POST'){
      return json({id:'job-4',project_id:'p',status:'selecting'});
    }
    if(url==='/api/v19/projects/p/import/jobs'&&method==='GET'){
      return json({ok:true,items:[{id:'up-1',project_id:'p',status:importStates['up-1']},{id:'job-2',project_id:'p',status:importStates['job-2']}]});
    }
    const importDetail=/^\/api\/v19\/projects\/p\/import\/jobs\/([^/]+)$/.exec(url);
    if(importDetail&&method==='GET'){
      const id=decodeURIComponent(importDetail[1]);
      if(id==='job-2'&&importStates['job-wrong-from']==='id')return json({id:'other',project_id:'p',status:'done'});
      if(id==='job-2'&&importStates['job-wrong-from']==='project')return json({id:'job-2',project_id:'q',status:'done'});
      return json({id,project_id:'p',status:importStates[id]||'done'});
    }
    const generic=/^\/api\/v62\/projects\/p\/tasks\/([^/]+)$/.exec(url);
    if(generic&&method==='GET'){
      const id=decodeURIComponent(generic[1]);
      if(id==='unrelated-task')return json({task_id:id,project_id:'p',kind:'TRAINING',status:'SUCCEEDED'});
      return json({task_id:id,project_id:'p',kind:'MATERIAL_BATCH',status:'SUCCEEDED'});
    }
    if(new URL(url,'http://local').pathname==='/api/v62/projects/p/tasks'&&method==='GET'){
      return json({items:[
        {task_id:'unrelated-list-task',project_id:'p',kind:'TRAINING',status:'SUCCEEDED'},
        {task_id:'M-task-list',project_id:'p',kind:'MATERIAL_BATCH',status:'SUCCEEDED'},
      ],next_cursor:null});
    }
    return json({detail:'unexpected '+method+' '+url},404);
  }) as typeof fetch;
  try{
    activateReadSnapshotScope('actor','p');
    const {request}=await import('../src/app/http');
    const signal=()=>new AbortController().signal;
    const pending=()=>hasPendingReadSnapshotTasks(['materials','negative-pool'],'p');
    // material-batches POST then by-request recovery read.
    nextBatch='M-by';
    await request('/api/v62/projects/p/material-batches',{method:'POST',body:JSON.stringify({request_id:'req-by'})});
    expect(pending()).toBe(true);
    await request('/api/v62/projects/p/material-batches/by-request/req-by',{signal:signal()});
    expect(pending()).toBe(false);
    // material-batches list and detail identity checks.
    nextBatch='M-list';
    await request('/api/v62/projects/p/material-batches',{method:'POST',body:'{}'});
    expect(pending()).toBe(true);
    await request('/api/v62/projects/p/material-batches',{signal:signal()});
    expect(pending()).toBe(false);
    nextBatch='M-wrong';
    await request('/api/v62/projects/p/material-batches',{method:'POST',body:'{}'});
    await request('/api/v62/projects/p/material-batches/M-wrong',{signal:signal()});
    expect(pending()).toBe(true);
    await request('/api/v62/projects/p/material-batches/M-wrong',{signal:signal()});
    expect(pending()).toBe(false);
    nextBatch='M-project';
    await request('/api/v62/projects/p/material-batches',{method:'POST',body:'{}'});
    await request('/api/v62/projects/p/material-batches/M-project',{signal:signal()});
    expect(pending()).toBe(true);
    await request('/api/v62/projects/p/material-batches/M-project',{signal:signal()});
    expect(pending()).toBe(false);
    // labels/unify returns a material-batch task; its detail read releases it.
    await request('/api/v54/projects/p/labels/unify',{method:'POST',body:JSON.stringify({source_class_ids:[1],target_label:'human'})});
    expect(pending()).toBe(true);
    await request('/api/v62/projects/p/material-batches/U1',{signal:signal()});
    expect(pending()).toBe(false);
    // multipart complete -> active import job -> list terminal; selecting is a long human wait, not an active writer.
    await request('/api/v19/projects/p/import/uploads/up-1/complete',{method:'POST',body:'{}'});
    expect(pending()).toBe(true);
    importStates['up-1']='running';
    await request('/api/v19/projects/p/import/jobs/up-1',{signal:signal()});
    expect(pending()).toBe(true);
    importStates['up-1']='done';
    await request('/api/v19/projects/p/import/jobs',{signal:signal()});
    expect(pending()).toBe(false);
    await request('/api/v19/projects/p/import/uploads/up-2/complete',{method:'POST',body:'{}'});
    expect(pending()).toBe(false);
    // job start -> wrong identity reads keep protection -> matching terminal releases.
    await request('/api/v19/projects/p/import/jobs/job-2/start',{method:'POST',body:'{}'});
    expect(pending()).toBe(true);
    importStates['job-wrong-from']='id';
    await request('/api/v19/projects/p/import/jobs/job-2',{signal:signal()});
    expect(pending()).toBe(true);
    importStates['job-wrong-from']='project';
    await request('/api/v19/projects/p/import/jobs/job-2',{signal:signal()});
    expect(pending()).toBe(true);
    importStates['job-wrong-from']='';
    importStates['job-2']='SUCCEEDED';
    await request('/api/v19/projects/p/import/jobs/job-2',{signal:signal()});
    expect(pending()).toBe(false);
    // retry-folder-classification completes a previously active job synchronously.
    await request('/api/v19/projects/p/import/jobs/job-3/start',{method:'POST',body:'{}'});
    expect(pending()).toBe(true);
    await request('/api/v19/projects/p/import/jobs/job-3/retry-folder-classification',{method:'POST',body:'{}'});
    expect(pending()).toBe(false);
    // selected ZIP upload waits for confirmation and does not block materials cache.
    await request('/api/v19/projects/p/datasets/ds-1/import/jobs',{method:'POST',body:'{}'});
    expect(pending()).toBe(false);
    // Generic tasks/{id} only release material task kinds with matching id/project.
    nextBatch='M-generic';
    await request('/api/v62/projects/p/material-batches',{method:'POST',body:'{}'});
    expect(pending()).toBe(true);
    await request('/api/v62/projects/p/tasks/unrelated-task',{signal:signal()});
    expect(pending()).toBe(true);
    await request('/api/v62/projects/p/tasks/M-generic',{signal:signal()});
    expect(pending()).toBe(false);
    nextBatch='M-task-list';
    await request('/api/v62/projects/p/material-batches',{method:'POST',body:'{}'});
    expect(pending()).toBe(true);
    await request('/api/v62/projects/p/tasks',{signal:signal()});
    expect(pending()).toBe(false);
  }finally{globalThis.fetch=originalFetch;activateReadSnapshotScope('','')}
});

test('concurrent storage tasks, cross-project ids, malformed auto tokens and account switches stay isolated',async()=>{
  const originalFetch=globalThis.fetch;
  const json=(data:unknown,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}});
  const statuses=new Map<string,string>();
  let delayedSwitch=false,switchStarted!:()=>void,releaseSwitch!:(response:Response)=>void;
  const switchStartedPromise=new Promise<void>(resolve=>{switchStarted=resolve});
  globalThis.fetch=((input:RequestInfo|URL,init?:RequestInit)=>{
    const url=String(input),method=(init?.method||'GET').toUpperCase();
    const path=new URL(url,'http://local').pathname;
    const scan=/^\/api\/v61\/projects\/([pq])\/storage-imports\/scan$/.exec(path);
    if(scan&&method==='POST'){
      const projectId=scan[1],body=JSON.parse(String(init?.body||'{}'));
      const id=String(body.marker||'T');
      if(id==='NO-ID')return Promise.resolve(json({project_id:projectId,kind:'MATERIAL_IMPORT',status:'QUEUED'}));
      statuses.set(`${projectId}:${id}`,'QUEUED');
      return Promise.resolve(json({task_id:id,project_id:projectId,kind:'MATERIAL_IMPORT',status:'QUEUED'}));
    }
    const detail=/^\/api\/v61\/projects\/([pq])\/storage-imports\/([^/]+)$/.exec(path);
    if(detail&&method==='GET'){
      const projectId=detail[1],id=decodeURIComponent(detail[2]);
      const status=statuses.get(`${projectId}:${id}`)||'SUCCEEDED';
      if(id==='SWITCH'&&delayedSwitch){
        delayedSwitch=false;switchStarted();
        return new Promise<Response>(resolve=>{releaseSwitch=resolve});
      }
      return Promise.resolve(json({task_id:id,project_id:projectId,kind:'MATERIAL_IMPORT',status}));
    }
    if(path==='/api/v62/projects/p/material-batches'&&method==='POST'){
      return Promise.resolve(json({project_id:'p',status:'QUEUED'}));
    }
    return Promise.resolve(json({detail:'unexpected '+method+' '+url},404));
  }) as typeof fetch;
  try{
    activateReadSnapshotScope('actor','p');
    const {request}=await import('../src/app/http');
    const signal=()=>new AbortController().signal;
    const pending=(projectId='p')=>hasPendingReadSnapshotTasks(['materials','negative-pool'],projectId);
    // A/B concurrent tasks: A terminal cannot release B; duplicate/unrelated terminals are no-ops.
    await request('/api/v61/projects/p/storage-imports/scan',{method:'POST',body:JSON.stringify({marker:'A'})});
    await request('/api/v61/projects/p/storage-imports/scan',{method:'POST',body:JSON.stringify({marker:'B'})});
    expect(pending()).toBe(true);
    statuses.set('p:A','SUCCEEDED');
    await request('/api/v61/projects/p/storage-imports/A',{signal:signal()});
    expect(pending()).toBe(true);
    await request('/api/v61/projects/p/storage-imports/A',{signal:signal()});
    expect(pending()).toBe(true);
    await request('/api/v61/projects/p/storage-imports/unrelated',{signal:signal()});
    expect(pending()).toBe(true);
    statuses.set('p:B','SUCCEEDED');
    await request('/api/v61/projects/p/storage-imports/B',{signal:signal()});
    expect(pending()).toBe(false);
    // Reverse completion order.
    await request('/api/v61/projects/p/storage-imports/scan',{method:'POST',body:JSON.stringify({marker:'C'})});
    await request('/api/v61/projects/p/storage-imports/scan',{method:'POST',body:JSON.stringify({marker:'D'})});
    statuses.set('p:C','SUCCEEDED');statuses.set('p:D','SUCCEEDED');
    await request('/api/v61/projects/p/storage-imports/D',{signal:signal()});
    expect(pending()).toBe(true);
    await request('/api/v61/projects/p/storage-imports/D',{signal:signal()});
    expect(pending()).toBe(true);
    await request('/api/v61/projects/p/storage-imports/C',{signal:signal()});
    expect(pending()).toBe(false);
    // Same task id in another project is a different token; project switches preserve the unfinished project's protection.
    await request('/api/v61/projects/p/storage-imports/scan',{method:'POST',body:JSON.stringify({marker:'SAME'})});
    expect(pending('p')).toBe(true);
    activateReadSnapshotScope('actor','q');
    await request('/api/v61/projects/q/storage-imports/scan',{method:'POST',body:JSON.stringify({marker:'SAME'})});
    expect(pending('q')).toBe(true);
    statuses.set('q:SAME','SUCCEEDED');
    await request('/api/v61/projects/q/storage-imports/SAME',{signal:signal()});
    expect(pending('q')).toBe(false);
    activateReadSnapshotScope('actor','p');
    expect(pending('p')).toBe(true);
    statuses.set('p:SAME','SUCCEEDED');
    await request('/api/v61/projects/p/storage-imports/SAME',{signal:signal()});
    expect(pending('p')).toBe(false);
    // Invalid storage-import responses missing required task identity are rejected rather than creating pending state.
    await request('/api/v61/projects/p/storage-imports/scan',{method:'POST',body:JSON.stringify({marker:'NO-ID'})});
    expect(pending('p')).toBe(false);
    await request('/api/v61/projects/p/storage-imports/arbitrary',{signal:signal()});
    expect(pending('p')).toBe(false);
    // A malformed non-storage-import 2xx response still keeps the defensive auto token until account scope reset.
    await request('/api/v62/projects/p/material-batches',{method:'POST',body:'{}'});
    expect(pending('p')).toBe(true);
    activateReadSnapshotScope('other-actor','p');
    expect(pending('p')).toBe(false);
    // An old-account response arriving after an account switch cannot release the new account's task protection.
    activateReadSnapshotScope('actor','p');
    await request('/api/v61/projects/p/storage-imports/scan',{method:'POST',body:JSON.stringify({marker:'SWITCH'})});
    expect(pending('p')).toBe(true);
    statuses.set('p:SWITCH','SUCCEEDED');
    delayedSwitch=true;
    const stale=request('/api/v61/projects/p/storage-imports/SWITCH',{signal:signal()});
    await switchStartedPromise;
    activateReadSnapshotScope('actor-2','p');
    await request('/api/v61/projects/p/storage-imports/scan',{method:'POST',body:JSON.stringify({marker:'SWITCH'})});
    expect(pending('p')).toBe(true);
    releaseSwitch(json({task_id:'SWITCH',project_id:'p',kind:'MATERIAL_IMPORT',status:'SUCCEEDED'}));
    await expect(stale).resolves.toMatchObject({task_id:'SWITCH',status:'SUCCEEDED'});
    expect(pending('p')).toBe(true);
    statuses.set('p:SWITCH','SUCCEEDED');
    await request('/api/v61/projects/p/storage-imports/SWITCH',{signal:signal()});
    expect(pending('p')).toBe(false);
  }finally{globalThis.fetch=originalFetch;activateReadSnapshotScope('','')}
});

test('late storage-import RUNNING cannot reopen a confirmed SUCCEEDED task or defeat cache reuse',async()=>{
  const originalFetch=globalThis.fetch;
  const base='/api/v61/projects/p/storage-imports';
  const json=(data:unknown,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}});
  const responses:Array<{promise:Promise<Response>;resolve:(value:Response)=>void}>=[];
  let reads=0;
  globalThis.fetch=(async(input:RequestInfo|URL,init?:RequestInit)=>{
    const url=String(input),method=(init?.method||'GET').toUpperCase();
    if(url===base+'/scan'&&method==='POST')return json({task_id:'T',project_id:'p',kind:'MATERIAL_IMPORT',status:'QUEUED'});
    if(url===base+'/T'&&method==='GET'){
      reads++;const pending=deferred<Response>();responses.push(pending);return pending.promise;
    }
    return json({detail:'unexpected'},404);
  }) as typeof fetch;
  try{
    activateReadSnapshotScope('actor','p');
    const {request}=await import('../src/app/http');
    const pending=()=>hasPendingReadSnapshotTasks(['materials','negative-pool'],'p');
    await request(base+'/scan',{method:'POST',body:'{}'});
    expect(pending()).toBe(true);
    const old=request(base+'/T',{signal:signal()});
    await waitFor(()=>reads===1);
    const fresh=request(base+'/T',{signal:signal()});
    await waitFor(()=>reads===2);
    responses[1].resolve(json({task_id:'T',project_id:'p',kind:'MATERIAL_IMPORT',status:'SUCCEEDED'}));
    await fresh;
    expect(pending()).toBe(false);
    responses[0].resolve(json({task_id:'T',project_id:'p',kind:'MATERIAL_IMPORT',status:'RUNNING'}));
    await old;
    expect(pending()).toBe(false);
    const materials:ReadSnapshot={projectId:'p',group:'materials',identity:'page:1',ttlMs:30_000};
    let dataReads=0;const read=async()=>({rows:++dataReads});
    expect((await readSnapshot(materials,read,signal())).source).toBe('network');
    expect((await readSnapshot(materials,read,signal())).source).toBe('cache');
  }finally{globalThis.fetch=originalFetch;activateReadSnapshotScope('','')}
});

test('late AWAITING_CONFIRMATION cannot release confirm RUNNING and a new confirm cycle can reopen protection',async()=>{
  const originalFetch=globalThis.fetch;
  const base='/api/v61/projects/p/storage-imports';
  const json=(data:unknown,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}});
  const responses:Array<{promise:Promise<Response>;resolve:(value:Response)=>void}>=[];
  let reads=0;
  globalThis.fetch=(async(input:RequestInfo|URL,init?:RequestInit)=>{
    const url=String(input),method=(init?.method||'GET').toUpperCase();
    if(url===base+'/scan'&&method==='POST')return json({task_id:'T',project_id:'p',kind:'MATERIAL_IMPORT',status:'QUEUED'});
    if(url===base+'/T/confirm'&&method==='POST')return json({task_id:'T',project_id:'p',kind:'MATERIAL_IMPORT',status:'RUNNING'});
    if(url===base+'/T'&&method==='GET'){
      reads++;const pending=deferred<Response>();responses.push(pending);return pending.promise;
    }
    return json({detail:'unexpected'},404);
  }) as typeof fetch;
  try{
    activateReadSnapshotScope('actor','p');
    const {request}=await import('../src/app/http');
    const pending=()=>hasPendingReadSnapshotTasks(['materials','negative-pool'],'p');
    await request(base+'/scan',{method:'POST',body:'{}'});
    expect(pending()).toBe(true);
    const oldAwaiting=request(base+'/T',{signal:signal()});
    await waitFor(()=>reads===1);
    await request(base+'/T/confirm',{method:'POST',body:JSON.stringify({label_mapping:{},accept_quality_report:false})});
    expect(pending()).toBe(true);
    responses[0].resolve(json({task_id:'T',project_id:'p',kind:'MATERIAL_IMPORT',status:'AWAITING_CONFIRMATION'}));
    await oldAwaiting;
    expect(pending()).toBe(true);
    const fresh=request(base+'/T',{signal:signal()});
    await waitFor(()=>reads===2);
    responses[1].resolve(json({task_id:'T',project_id:'p',kind:'MATERIAL_IMPORT',status:'SUCCEEDED'}));
    await fresh;
    expect(pending()).toBe(false);
    // A legitimate new confirmation cycle can reopen protection after a terminal state.
    await request(base+'/T/confirm',{method:'POST',body:'{}'});
    expect(pending()).toBe(true);
    const next=request(base+'/T',{signal:signal()});
    await waitFor(()=>reads===3);
    responses[2].resolve(json({task_id:'T',project_id:'p',kind:'MATERIAL_IMPORT',status:'SUCCEEDED'}));
    await next;
    expect(pending()).toBe(false);
  }finally{globalThis.fetch=originalFetch;activateReadSnapshotScope('','')}
});

test('old generic-task RUNNING cannot reopen storage-import SUCCEEDED across status interfaces',async()=>{
  const originalFetch=globalThis.fetch;
  const base='/api/v61/projects/p/storage-imports';
  const json=(data:unknown,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}});
  const generic=deferred<Response>();let genericReads=0;
  globalThis.fetch=(async(input:RequestInfo|URL,init?:RequestInit)=>{
    const url=String(input),method=(init?.method||'GET').toUpperCase();
    if(url===base+'/scan'&&method==='POST')return json({task_id:'T',project_id:'p',kind:'MATERIAL_IMPORT',status:'QUEUED'});
    if(url===base+'/T'&&method==='GET')return json({task_id:'T',project_id:'p',kind:'MATERIAL_IMPORT',status:'SUCCEEDED'});
    if(url==='/api/v62/projects/p/tasks/T'&&method==='GET'){genericReads++;return generic.promise}
    return json({detail:'unexpected'},404);
  }) as typeof fetch;
  try{
    activateReadSnapshotScope('actor','p');
    const {request}=await import('../src/app/http');
    const pending=()=>hasPendingReadSnapshotTasks(['materials','negative-pool'],'p');
    await request(base+'/scan',{method:'POST',body:'{}'});
    expect(pending()).toBe(true);
    const oldGeneric=request('/api/v62/projects/p/tasks/T',{signal:signal()});
    await waitFor(()=>genericReads===1);
    await request(base+'/T',{signal:signal()});
    expect(pending()).toBe(false);
    generic.resolve(json({task_id:'T',project_id:'p',kind:'MATERIAL_IMPORT',status:'RUNNING'}));
    await oldGeneric;
    expect(pending()).toBe(false);
  }finally{globalThis.fetch=originalFetch;activateReadSnapshotScope('','')}
});

test('old terminal response cannot release a legitimate retry cycle and a later retry can still reopen protection',async()=>{
  const originalFetch=globalThis.fetch;
  const base='/api/v62/projects/p/material-batches';
  const json=(data:unknown,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}});
  const oldRead=deferred<Response>();let detailReads=0;
  globalThis.fetch=(async(input:RequestInfo|URL,init?:RequestInit)=>{
    const url=String(input),method=(init?.method||'GET').toUpperCase();
    if(url===base&&method==='POST')return json({id:'M',task_id:'M',project_id:'p',kind:'MATERIAL_BATCH',status:'QUEUED'});
    if(url===base+'/M/retry'&&method==='POST')return json({id:'M',task_id:'M',project_id:'p',kind:'MATERIAL_BATCH',status:'QUEUED'});
    if(url===base+'/M'&&method==='GET'){
      detailReads++;
      if(detailReads===1)return oldRead.promise;
      return json({id:'M',task_id:'M',project_id:'p',kind:'MATERIAL_BATCH',status:'SUCCEEDED'});
    }
    return json({detail:'unexpected'},404);
  }) as typeof fetch;
  try{
    activateReadSnapshotScope('actor','p');
    const {request}=await import('../src/app/http');
    const pending=()=>hasPendingReadSnapshotTasks(['materials','negative-pool'],'p');
    await request(base,{method:'POST',body:'{}'});
    expect(pending()).toBe(true);
    const stale=request(base+'/M',{signal:signal()});
    await waitFor(()=>detailReads===1);
    await request(base+'/M/retry',{method:'POST',body:'{}'});
    expect(pending()).toBe(true);
    oldRead.resolve(json({id:'M',task_id:'M',project_id:'p',kind:'MATERIAL_BATCH',status:'SUCCEEDED'}));
    await stale;
    expect(pending()).toBe(true);
    await request(base+'/M',{signal:signal()});
    expect(pending()).toBe(false);
    await request(base+'/M/retry',{method:'POST',body:'{}'});
    expect(pending()).toBe(true);
    await request(base+'/M',{signal:signal()});
    expect(pending()).toBe(false);
  }finally{globalThis.fetch=originalFetch;activateReadSnapshotScope('','')}
});

test('failed newer read rejects older response while cancelled or timed-out reads never write late state',async()=>{
  const originalFetch=globalThis.fetch;
  const base='/api/v61/projects/p/storage-imports';
  const json=(data:unknown,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}});
  const task=(id:string,status='SUCCEEDED')=>({task_id:id,project_id:'p',kind:'MATERIAL_IMPORT',status});
  const pendingReads=new Map<string,Array<{promise:Promise<Response>;resolve:(value:Response)=>void}>>();
  const readCounts=new Map<string,number>();
  let scanCount=0;
  globalThis.fetch=(async(input:RequestInfo|URL,init?:RequestInit)=>{
    const url=String(input),method=(init?.method||'GET').toUpperCase();
    if(url===base+'/scan'&&method==='POST'){
      const body=JSON.parse(String(init?.body||'{}'));
      const id=String(body.marker||`S${++scanCount}`);
      return json(task(id,'QUEUED'));
    }
    const match=/\/storage-imports\/([^/]+)$/.exec(url);
    if(match&&method==='GET'){
      const id=decodeURIComponent(match[1]),count=(readCounts.get(id)||0)+1;readCounts.set(id,count);
      if(id==='G'&&count===2)return json({detail:'temporary failure'},500);
      if((id==='G'&&count===1)||((id==='CAN'||id==='TO')&&count===1)){
        const pending=deferred<Response>();const list=pendingReads.get(id)||[];list.push(pending);pendingReads.set(id,list);return pending.promise;
      }
      return json(task(id,'SUCCEEDED'));
    }
    return json({detail:'unexpected'},404);
  }) as typeof fetch;
  try{
    activateReadSnapshotScope('actor','p');
    const {request}=await import('../src/app/http');
    const pending=()=>hasPendingReadSnapshotTasks(['materials','negative-pool'],'p');
    // A newer failed read establishes order without claiming a confirmed task state; later terminal still releases.
    await request(base+'/scan',{method:'POST',body:JSON.stringify({marker:'G'})});
    expect(pending()).toBe(true);
    const older=request(base+'/G',{signal:signal()});
    await waitFor(()=>(pendingReads.get('G')?.length||0)===1);
    await expect(request(base+'/G',{signal:signal()})).rejects.toMatchObject({httpStatus:500});
    pendingReads.get('G')![0].resolve(json(task('G','SUCCEEDED')));
    await older;
    expect(pending()).toBe(true);
    await request(base+'/G',{signal:signal()});
    expect(pending()).toBe(false);
    // Caller cancellation: the late successful response cannot write observation state.
    await request(base+'/scan',{method:'POST',body:JSON.stringify({marker:'CAN'})});
    expect(pending()).toBe(true);
    const controller=new AbortController();
    const cancelled=request(base+'/CAN',{signal:controller.signal});
    await waitFor(()=>(pendingReads.get('CAN')?.length||0)===1);
    controller.abort();
    await expect(cancelled).rejects.toMatchObject({name:'AbortError'});
    pendingReads.get('CAN')![0].resolve(json(task('CAN','SUCCEEDED')));
    await new Promise<void>(resolve=>setImmediate(resolve));
    expect(pending()).toBe(true);
    await request(base+'/CAN',{signal:signal()});
    expect(pending()).toBe(false);
    // Timeout: the late response from the aborted underlying operation cannot change state.
    await request(base+'/scan',{method:'POST',body:JSON.stringify({marker:'TO'})});
    expect(pending()).toBe(true);
    const timed=request(base+'/TO',{signal:signal()},25);
    await waitFor(()=>(pendingReads.get('TO')?.length||0)===1);
    await expect(timed).rejects.toMatchObject({code:'REQUEST_TIMEOUT'});
    pendingReads.get('TO')![0].resolve(json(task('TO','SUCCEEDED')));
    await new Promise<void>(resolve=>setImmediate(resolve));
    expect(pending()).toBe(true);
    await request(base+'/TO',{signal:signal()});
    expect(pending()).toBe(false);
  }finally{globalThis.fetch=originalFetch;activateReadSnapshotScope('','')}
});

test('late response from independent task A cannot change task B protection',async()=>{
  const originalFetch=globalThis.fetch;
  const base='/api/v61/projects/p/storage-imports';
  const json=(data:unknown,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}});
  const oldA=deferred<Response>();let aReads=0;
  globalThis.fetch=(async(input:RequestInfo|URL,init?:RequestInit)=>{
    const url=String(input),method=(init?.method||'GET').toUpperCase();
    if(url===base+'/scan'&&method==='POST'){
      const body=JSON.parse(String(init?.body||'{}'));
      return json({task_id:String(body.marker),project_id:'p',kind:'MATERIAL_IMPORT',status:'QUEUED'});
    }
    if(url===base+'/A'&&method==='GET'){
      aReads++;
      if(aReads===1)return oldA.promise;
      return json({task_id:'A',project_id:'p',kind:'MATERIAL_IMPORT',status:'SUCCEEDED'});
    }
    if(url===base+'/B'&&method==='GET')return json({task_id:'B',project_id:'p',kind:'MATERIAL_IMPORT',status:'SUCCEEDED'});
    return json({detail:'unexpected'},404);
  }) as typeof fetch;
  try{
    activateReadSnapshotScope('actor','p');
    const {request}=await import('../src/app/http');
    const pending=()=>hasPendingReadSnapshotTasks(['materials','negative-pool'],'p');
    await request(base+'/scan',{method:'POST',body:JSON.stringify({marker:'A'})});
    await request(base+'/scan',{method:'POST',body:JSON.stringify({marker:'B'})});
    expect(pending()).toBe(true);
    const staleA=request(base+'/A',{signal:signal()});
    await waitFor(()=>aReads===1);
    await request(base+'/A',{signal:signal()});
    expect(pending()).toBe(true);
    oldA.resolve(json({task_id:'A',project_id:'p',kind:'MATERIAL_IMPORT',status:'RUNNING'}));
    await staleA;
    expect(pending()).toBe(true);
    await request(base+'/B',{signal:signal()});
    expect(pending()).toBe(false);
  }finally{globalThis.fetch=originalFetch;activateReadSnapshotScope('','')}
});

test('storage import observation requires MATERIAL_IMPORT kind and exact task and project identity',async()=>{
  const originalFetch=globalThis.fetch;
  const base='/api/v61/projects/p/storage-imports';
  const json=(data:unknown,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}});
  const detailResponses=[
    {task_id:'T',project_id:'p',kind:'UNRELATED',status:'SUCCEEDED'},
    {task_id:'T',project_id:'p',status:'SUCCEEDED'},
    {task_id:'T',project_id:'p',kind:'',status:'SUCCEEDED'},
    {task_id:'T',project_id:'p',kind:'material_import',status:'SUCCEEDED'},
    {task_id:'OTHER',project_id:'p',kind:'MATERIAL_IMPORT',status:'SUCCEEDED'},
    {task_id:'T',project_id:'q',kind:'MATERIAL_IMPORT',status:'SUCCEEDED'},
    {project_id:'p',kind:'MATERIAL_IMPORT',status:'SUCCEEDED'},
    {task_id:'T',project_id:'p',kind:'MATERIAL_IMPORT',status:'SUCCEEDED'},
  ];
  let detailIndex=0;
  globalThis.fetch=(async(input:RequestInfo|URL,init?:RequestInit)=>{
    const url=String(input),method=(init?.method||'GET').toUpperCase();
    if(url===base+'/scan'&&method==='POST'){
      const body=JSON.parse(String(init?.body||'{}'));
      if(body.badScan)return json({task_id:'BADSCAN',project_id:'p',kind:'UNRELATED',status:'QUEUED'});
      return json({task_id:String(body.marker||'T'),project_id:'p',kind:'MATERIAL_IMPORT',status:'QUEUED'});
    }
    if(url===base+'/T'&&method==='GET'){
      const response=detailResponses[Math.min(detailIndex++,detailResponses.length-1)];
      return json(response);
    }
    if(url===base+'/GHOST'&&method==='GET'){
      return json({task_id:'GHOST',project_id:'p',kind:'UNRELATED',status:'RUNNING'});
    }
    if(url===base+'/U'&&method==='GET'){
      return json({task_id:'U',project_id:'p',kind:'MATERIAL_IMPORT',status:'SUCCEEDED'});
    }
    if(url==='/api/v62/projects/p/tasks/U'&&method==='GET'){
      return json({task_id:'U',project_id:'p',kind:'TRAINING',status:'SUCCEEDED'});
    }
    if(url===base+'/V/confirm'&&method==='POST'){
      return json({task_id:'V',project_id:'p',kind:'UNRELATED',status:'SUCCEEDED'});
    }
    if(url===base+'/V'&&method==='GET'){
      return json({task_id:'V',project_id:'p',kind:'MATERIAL_IMPORT',status:'SUCCEEDED'});
    }
    return json({detail:'unexpected '+method+' '+url},404);
  }) as typeof fetch;
  try{
    activateReadSnapshotScope('actor','p');
    const {request}=await import('../src/app/http');
    const pending=()=>hasPendingReadSnapshotTasks(['materials','negative-pool'],'p');
    await request(base+'/scan',{method:'POST',body:'{}'});
    expect(pending()).toBe(true);
    for(let index=0;index<detailResponses.length-1;index++){
      await request(base+'/T',{signal:signal()});
      expect(pending(),`response ${index+1}`).toBe(true);
    }
    await request(base+'/T',{signal:signal()});
    expect(pending()).toBe(false);
    // Wrong kind cannot create an unrelated pending record when the task was not protected.
    await request(base+'/GHOST',{signal:signal()});
    expect(pending()).toBe(false);
    // Wrong kind in an accepted scan response is not adopted as a trusted task.
    await request(base+'/scan',{method:'POST',body:JSON.stringify({badScan:true})});
    expect(pending()).toBe(false);
    // A different task type with the same ID cannot release the storage-import protection.
    await request(base+'/scan',{method:'POST',body:JSON.stringify({marker:'U'})});
    expect(pending()).toBe(true);
    await request('/api/v62/projects/p/tasks/U',{signal:signal()});
    expect(pending()).toBe(true);
    await request(base+'/U',{signal:signal()});
    expect(pending()).toBe(false);
    // Wrong kind in a confirmation response cannot release the original pending task.
    await request(base+'/scan',{method:'POST',body:JSON.stringify({marker:'V'})});
    expect(pending()).toBe(true);
    await request(base+'/V/confirm',{method:'POST',body:'{}'});
    expect(pending()).toBe(true);
    await request(base+'/V',{signal:signal()});
    expect(pending()).toBe(false);
  }finally{globalThis.fetch=originalFetch;activateReadSnapshotScope('','')}
});

test('real label, dataset and storage-source mutations invalidate material catalog snapshots only for the current project',async()=>{
  const originalFetch=globalThis.fetch;
  globalThis.fetch=(async()=>new Response(JSON.stringify({ok:true}),{status:200,headers:{'Content-Type':'application/json'}})) as typeof fetch;
  try{
    activateReadSnapshotScope('actor','p');
    const {writeLabel}=await import('../src/api/label-management');
    const {request}=await import('../src/app/http');
    const catalog=(identity:string):ReadSnapshot=>({projectId:'p',group:'materials',identity,ttlMs:30_000});
    const signal=()=>new AbortController().signal;
    async function seed(identity:string){
      let calls=0;
      const read=async()=>({name:identity,version:++calls});
      expect((await readSnapshot(catalog(identity),read,signal())).source).toBe('network');
      expect((await readSnapshot(catalog(identity),read,signal())).source).toBe('cache');
      return read;
    }
    const labelsRead=await seed('labels-catalog');
    await writeLabel('p',1,{code:'smoke',display_name:'烟雾',color:'#333333',hotkey:'',aliases:[]});
    expect((await readSnapshot(catalog('labels-catalog'),labelsRead,signal())).source).toBe('network');
    const datasetsRead=await seed('datasets-catalog');
    await request('/api/projects/p/datasets/ds-1',{method:'PATCH',body:JSON.stringify({name:'新数据集'})});
    expect((await readSnapshot(catalog('datasets-catalog'),datasetsRead,signal())).source).toBe('network');
    const sourcesRead=await seed('storage-sources-catalog');
    await request('/api/v61/storage-sources/src-1',{method:'PATCH',body:JSON.stringify({name:'新来源'})});
    expect((await readSnapshot(catalog('storage-sources-catalog'),sourcesRead,signal())).source).toBe('network');
    // A different project's write cannot drop this project's catalog cache.
    const unrelatedRead=await seed('labels-catalog');
    await request('/api/v12/projects/q/labels/1',{method:'PUT',body:JSON.stringify({display_name:'other'})});
    expect((await readSnapshot(catalog('labels-catalog'),unrelatedRead,signal())).source).toBe('cache');
  }finally{globalThis.fetch=originalFetch;activateReadSnapshotScope('','')}
});

test('scope changes, invalidation and failed refreshes protect the last verified snapshot',async()=>{
  const read=async()=>({count:3});
  await refreshReadSnapshot(algorithms,read,signal());
  await refreshReadSnapshot(tasks,read,signal());
  await expect(refreshReadSnapshot(algorithms,async()=>{throw new Error('unavailable')},signal())).rejects.toThrow('unavailable');
  expect(readCachedSnapshot(algorithms)).toEqual({count:3});
  invalidateReadSnapshots(['algorithms'],'q');
  expect(readCachedSnapshot(algorithms)).toEqual({count:3});
  let release!:(value:{count:number})=>void;
  const deferred=new Promise<{count:number}>(resolve=>{release=resolve});
  const pending=refreshReadSnapshot(algorithms,()=>deferred,signal());
  invalidateReadSnapshots(['algorithms'],'p');
  release({count:999});
  await expect(pending).rejects.toHaveProperty('name','AbortError');
  expect(readCachedSnapshot(algorithms)).toBeUndefined();
  expect(readCachedSnapshot(tasks)).toEqual({count:3});
  activateReadSnapshotScope('actor','q');
  expect(readCachedSnapshot(tasks)).toBeUndefined();
  activateReadSnapshotScope('actor','p');
  await refreshReadSnapshot(tasks,read,signal());
  activateReadSnapshotScope('another-actor','p');
  expect(readCachedSnapshot(tasks)).toBeUndefined();
});

test('returning to the algorithm library paints stored results while the refresh is pending',async({page})=>{
  const library='/api/v12/projects/p/algorithms';
  let reads=0,allowRefresh!:()=>void;
  const refreshGate=new Promise<void>(done=>{allowRefresh=done});
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),
      contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',async route=>{
    const {pathname,searchParams}=new URL(route.request().url());
    if(pathname==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
    if(pathname==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目甲'}]});
    if(pathname===library){
      if(++reads>1)await refreshGate;
      expect(searchParams.get('query')).toBe('巡检');
      return route.fulfill({json:{ok:true,project_id:'p',items:[{id:'a',name:reads>1?'更新后的巡检':'原巡检',trainable:true,version_count:0}],
        total:1,page:1,page_size:12}});
    }
    if(pathname==='/api/v62/projects/p/tasks')return route.fulfill({json:{ok:true,project_id:'p',items:[],next_cursor:null,filter_options:{}}});
    return route.fulfill({status:404,json:{detail:'unexpected '+pathname}});
  });
  try{
    await page.goto('/app/#/projects/p/algorithms?query='+encodeURIComponent('巡检'));
    await expect(page.getByRole('link',{name:'原巡检',exact:true})).toBeVisible();
    await page.getByRole('link',{name:'训练任务',exact:true}).click();
    await expect(page.getByRole('heading',{name:'训练任务',exact:true})).toBeVisible();
    await page.getByRole('link',{name:'算法库',exact:true}).click();
    await expect(page.getByRole('link',{name:'原巡检',exact:true})).toBeVisible();
    await expect(page.getByText('正在更新算法 · 显示上次读取结果',{exact:true})).toBeVisible();
    await expect.poll(()=>reads).toBe(2);
    expect(new URL(page.url().replace('#','')).searchParams.get('query')).toBe('巡检');
  }finally{allowRefresh()}
  await expect(page.getByRole('link',{name:'更新后的巡检',exact:true})).toBeVisible();
});
