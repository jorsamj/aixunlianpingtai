import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';
import {
  activateReadSnapshotScope,invalidateReadSnapshots,readCachedSnapshot,readSnapshot,refreshReadSnapshot,
  requireReadSnapshotRevalidation,completeReadSnapshotRevalidation,type ReadSnapshot,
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
  requireReadSnapshotRevalidation(['algorithms'],'p');
  expect((await readSnapshot(algorithms,read,signal())).value.count).toBe(3);
  expect((await readSnapshot(algorithms,read,signal())).value.count).toBe(4);
  expect(readCachedSnapshot(algorithms)).toBeUndefined();
  completeReadSnapshotRevalidation(['algorithms'],'p');
  expect((await readSnapshot(algorithms,read,signal())).value.count).toBe(5);
  expect((await readSnapshot(algorithms,read,signal())).value.count).toBe(5);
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
