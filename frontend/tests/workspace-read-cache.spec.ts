import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';
import {
  activateReadSnapshotScope,invalidateReadSnapshots,readCachedSnapshot,readSnapshot,refreshReadSnapshot,
  beginReadSnapshotTask,completeReadSnapshotTask,hasPendingReadSnapshotTasks,type ReadSnapshot,
} from '../src/app/workspace-read-cache';

const algorithms:ReadSnapshot={projectId:'p',group:'algorithms',identity:'page:1',ttlMs:60_000};
const tasks:ReadSnapshot={projectId:'p',group:'training-tasks',identity:'page:1',ttlMs:5_000};
const signal=()=>new AbortController().signal;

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
