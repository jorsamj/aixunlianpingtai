import {test,expect,type Page,type Route} from '@playwright/test';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';

const algorithm={id:'a',name:'隔离算法 A',algorithm_type:'yolo_ultralytics',source_type:'local',trainable:true,
  industry:'工业',remark:'版本转换与异步加载回归',version_count:1,current_version_id:'v',
  current_version:{id:'v',version_name:'版本 V'},latest_created_version:{id:'v',version_name:'版本 V'},
  map50_percent:82.4,successful_training_count:1,editable:true,updated_at:'2026-12-28T03:30:00Z'};
const version={id:'v',algorithm_id:'a',version_name:'版本 V',training_status:'SUCCEEDED',framework:'rknn',has_model:true};
const historyPage={ok:true,project_id:'p',algorithm_id:'a',version_id:'v',version:{id:'v',version_name:'版本 V'},
  total:0,page:1,page_size:20,complete:true,filter_options:{},diagnostics:[],items:[]};

function builtAsset(name:string){
  return resolve('../static/vue-app',name);
}
async function fulfillAsset(route:Route){
  const name=new URL(route.request().url()).pathname.slice('/app/'.length);
  return route.fulfill({path:builtAsset(name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':name.endsWith('.json')?'application/json':'text/html'});
}
async function serveApp(page:Page,options:{offlineAssets?:unknown;chunk?:(route:Route)=>Promise<unknown>|unknown;chunkFile?:string}={}){
  const pattern=new RegExp(`/assets/${options.chunkFile||'ConversionHistory'}-[^/]+\\.js$`);
  await page.route('**/app/**',async route=>{
    const url=new URL(route.request().url());
    const name=url.pathname.slice('/app/'.length)||'index.html';
    if(name==='offline-assets.json'&&options.offlineAssets)return route.fulfill({contentType:'application/json',json:options.offlineAssets});
    if(options.chunk&&pattern.test(url.pathname))return options.chunk(route);
    return route.fulfill({path:builtAsset(name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':name.endsWith('.json')?'application/json':'text/html'});
  });
}
async function mockApi(page:Page,options:{historyStatus?:number}={}){
  await page.route('**/api/**',route=>{
    const request=route.request(),url=new URL(request.url()),path=url.pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
    if(path==='/api/projects/p')return route.fulfill({json:{id:'p',labels:[]}});
    if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.615'}});
    if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{ok:true,project_id:'p',items:[algorithm],total:1,page:1,page_size:10,filter_options:{}}});
    if(path==='/api/v12/projects/p/algorithms/a'){
      if(url.searchParams.get('basic_only')==='true')return route.fulfill({json:{ok:true,project_id:'p',algorithm:{...algorithm,editable:true}}});
      return route.fulfill({json:{ok:true,project_id:'p',algorithm,items:[version],total:1,page:1,page_size:20,latest_created_version:{id:'v',version_name:'版本 V'},versions_deferred:false}});
    }
    if(path==='/api/v42/projects/p/algorithms/a/training-totals')return route.fulfill({json:{project_id:'p',algorithm_id:'a'}});
    if(path==='/api/v42/projects/p/algorithms/a/versions/v/deployments'){
      if(options.historyStatus)return route.fulfill({status:options.historyStatus,json:{detail:'读取转换记录失败'}});
      return route.fulfill({json:historyPage});
    }
    if(path==='/api/v39/projects/p/deploy/jobs/job-1')return route.fulfill({status:503,json:{detail:'转换任务暂不可用'}});
    return route.fulfill({status:404,json:{detail:'unhandled '+path}});
  });
}
async function openConversionHistory(page:Page){
  await page.goto('/app/#/projects/p/algorithms?algorithm=a');
  const detail=page.getByRole('dialog',{name:'隔离算法 A',exact:true});
  await expect(detail).toBeVisible();
  await detail.getByRole('row').filter({hasText:'版本 V'}).getByRole('button',{name:'转换',exact:true}).click();
}

test('async view shows loading then loaded UI, while API errors stay inside the component',async({page})=>{
  let release!:()=>void;
  const gate=new Promise<void>(resolve=>{release=resolve});
  let chunkReads=0;
  await serveApp(page,{chunk:async route=>{chunkReads++;await gate;return fulfillAsset(route)}});
  await mockApi(page,{historyStatus:503});
  await openConversionHistory(page);
  await expect(page.locator('.async-load-feedback.is-loading')).toContainText('正在加载转换记录');
  await expect(page.locator('.conversion-history')).toHaveCount(0);
  release();
  const dialog=page.getByRole('dialog',{name:'转换记录',exact:true});
  await expect(dialog.locator('.conversion-history')).toBeVisible();
  await expect(page.locator('.async-load-feedback.is-loading')).toHaveCount(0);
  await expect(page.locator('.async-load-feedback.is-error')).toHaveCount(0);
  await expect(dialog).toContainText('读取转换记录失败');
  expect(chunkReads).toBe(1);
});

test('route lazy page waits for chunk, then preserves API error instead of a component-load failure',async({page})=>{
  let release!:()=>void;
  const gate=new Promise<void>(resolve=>{release=resolve});
  await serveApp(page,{chunkFile:'ConversionDetail',chunk:async route=>{await gate;return fulfillAsset(route)}});
  await mockApi(page);
  await page.goto('/app/#/projects/p/conversions/job-1');
  await expect(page.locator('.async-load-feedback.is-loading')).toContainText('正在加载转换详情');
  release();
  await expect(page.locator('.conversion-detail-page')).toBeVisible();
  await expect(page.locator('.conversion-detail-page')).toContainText('转换任务暂不可用');
  await expect(page.locator('.async-load-feedback.is-error')).toHaveCount(0);
});

test('loaded empty data stays empty data rather than a component failure',async({page})=>{
  await serveApp(page);
  await mockApi(page);
  await openConversionHistory(page);
  const dialog=page.getByRole('dialog',{name:'转换记录',exact:true});
  await expect(dialog.locator('.conversion-history')).toBeVisible();
  await expect(dialog).toContainText('当前条件下没有转换记录');
  await expect(page.locator('.async-load-feedback.is-error')).toHaveCount(0);
});

test('async chunk 404 shows confirmable feedback and recovers only after user retry',async({page})=>{
  let failChunk=true,chunkReads=0,pageLoads=0;
  page.on('load',()=>pageLoads++);
  await serveApp(page,{chunk:route=>{
    chunkReads++;
    return failChunk?route.fulfill({status:404,contentType:'text/plain',body:'Not Found'}):fulfillAsset(route);
  }});
  await mockApi(page);
  await openConversionHistory(page);
  const error=page.locator('.async-load-feedback.is-error');
  await expect(error).toBeVisible();
  await expect(error).toContainText('无法加载转换记录');
  await expect(error).toContainText('前端资源加载失败');
  await expect(error).toHaveAttribute('data-attempts','1');
  await expect(error.getByRole('button',{name:'重试加载',exact:true})).toBeVisible();
  await expect(error.getByRole('button',{name:'刷新页面',exact:true})).toBeVisible();
  const readsBeforeRecovery=chunkReads;
  await page.evaluate(()=>{(window as unknown as {__asyncMarker?:string}).__asyncMarker='kept'});
  await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>resolve(null))));
  expect(chunkReads).toBe(readsBeforeRecovery);
  expect(await page.evaluate(()=>(window as unknown as {__asyncMarker?:string}).__asyncMarker)).toBe('kept');
  expect(pageLoads).toBe(1);
  failChunk=false;
  await error.getByRole('button',{name:'重试加载',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'转换记录',exact:true});
  await expect(dialog.locator('.conversion-history')).toBeVisible();
  await expect(page.locator('.async-load-feedback.is-error')).toHaveCount(0);
  expect(chunkReads).toBeGreaterThan(readsBeforeRecovery);
  expect(pageLoads).toBe(1);
});

test('async chunk retry is bounded and never auto refreshes',async({page})=>{
  let chunkReads=0,pageLoads=0;
  page.on('load',()=>pageLoads++);
  await serveApp(page,{chunk:route=>{chunkReads++;return route.fulfill({status:404,contentType:'text/plain',body:'Not Found'})}});
  await mockApi(page);
  await openConversionHistory(page);
  const error=page.locator('.async-load-feedback.is-error');
  await expect(error).toBeVisible();
  await expect(error).toHaveAttribute('data-attempts','1');
  const initialReads=chunkReads;
  await error.getByRole('button',{name:'重试加载',exact:true}).click();
  await expect(error).toBeVisible();
  await expect(error).toHaveAttribute('data-attempts','2');
  await expect.poll(()=>chunkReads).toBeGreaterThan(initialReads);
  const secondReads=chunkReads;
  await expect(error.getByRole('button',{name:'重试加载',exact:true})).toBeVisible();
  await error.getByRole('button',{name:'重试加载',exact:true}).click();
  await expect(error).toHaveAttribute('data-attempts','3');
  await expect.poll(()=>chunkReads).toBeGreaterThan(secondReads);
  await expect(error).toContainText('已达到重试上限');
  await expect(error.getByRole('button',{name:'重试加载',exact:true})).toHaveCount(0);
  await expect(error.getByRole('button',{name:'刷新页面',exact:true})).toBeVisible();
  expect(pageLoads).toBe(1);
});

test('old page detects changed frontend build identity without claiming a server upgrade',async({page})=>{
  const original=JSON.parse(readFileSync(resolve('../static/vue-app/offline-assets.json'),'utf8')) as {checkout_sha:string};
  const nextIdentity={...original,sha:'b'.repeat(40),checkout_sha:'b'.repeat(40),build_origin:'github-actions'};
  await serveApp(page,{offlineAssets:nextIdentity,chunk:route=>route.fulfill({status:404,contentType:'text/plain',body:'Not Found'})});
  await mockApi(page);
  await openConversionHistory(page);
  const error=page.locator('.async-load-feedback.is-error');
  await expect(error).toBeVisible();
  await expect(error).toHaveAttribute('data-identity-changed','true');
  await expect(error).toContainText('检测到前端构建身份变化');
  await expect(error).toContainText(original.checkout_sha);
  await expect(error).toContainText(nextIdentity.checkout_sha);
  await expect(error).not.toContainText('服务器已升级');
  await expect(error.getByRole('button',{name:'刷新页面',exact:true})).toBeVisible();
});

test('preload error keeps unsaved algorithm editor draft and does not auto refresh',async({page})=>{
  let pageLoads=0;
  page.on('load',()=>pageLoads++);
  await serveApp(page);
  await mockApi(page);
  await page.goto('/app/#/projects/p/algorithms?algorithm=a');
  const detail=page.getByRole('dialog',{name:'隔离算法 A',exact:true});
  await expect(detail).toBeVisible();
  await detail.getByRole('button',{name:'更多操作：隔离算法 A',exact:true}).click();
  await page.getByRole('menuitem',{name:'基本编辑',exact:true}).click();
  const editor=page.getByRole('dialog',{name:'编辑算法',exact:true});
  await expect(editor).toBeVisible();
  const remark=editor.getByLabel('算法备注');
  await expect(remark).toHaveValue('版本转换与异步加载回归');
  await remark.fill('未保存草稿');
  await page.evaluate(()=>{
    (window as unknown as {__draftMarker?:string}).__draftMarker='alive';
    window.dispatchEvent(new CustomEvent('vite:preloadError',{cancelable:true,payload:new Error('Failed to fetch dynamically imported module: http://127.0.0.1:8027/app/assets/missing-old.js')}));
  });
  const error=page.locator('.async-load-feedback.is-error');
  await expect(error).toBeVisible();
  await expect(error).toContainText('前端资源加载失败');
  await expect(remark).toHaveValue('未保存草稿');
  expect(await page.evaluate(()=>(window as unknown as {__draftMarker?:string}).__draftMarker)).toBe('alive');
  expect(pageLoads).toBe(1);
});

test('missing built JavaScript returns a real 404 instead of an SPA fallback',async({page})=>{
  const response=await page.request.get('/app/assets/definitely-missing-async-load.js');
  expect(response.status()).toBe(404);
  expect(await response.text()).not.toContain('<div id="app">');
});
