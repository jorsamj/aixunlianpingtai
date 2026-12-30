import {uxSample} from './ux-sample-evidence';
import {expect,test,type Page} from '@playwright/test';
import {resolve} from 'node:path';

async function assets(page:Page){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
}
const job=(overrides:Record<string,unknown>={})=>({id:'up-1',file_name:'raw-dataset.zip',status:'running',stage:'extracting',
 progress:15,zip_display_progress:{phase_label:'正在解压与入库',message:'后台正在处理 ZIP 数据。',overall_progress:40},
 queue_position:null,upload_id:'up-1',created_at:'2026-11-24T09:30:00',updated_at:'2026-11-24T09:30:05',
 report:{imported_images:0,annotated_images:0,failed:0},...overrides});

test('native ZIP page mirrors the single durable runtime owner and stops its polling on unmount',async({page},info)=>{
 const listCalls:string[]=[];
 let current=job();
 let failList=false;
 await assets(page);
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url()),path=url.pathname,method=route.request().method();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/projects/p')return route.fulfill({json:{id:'p',labels:[{code:'fire',display_name:'明火'}]}});
  if(path==='/api/v19/projects/p/import/jobs/up-1'&&method==='GET')return route.fulfill({json:current});
  if(path==='/api/v19/projects/p/import/jobs'&&method==='GET'){
   listCalls.push(url.search);
   if(failList)return route.fulfill({status:503,json:{detail:'历史服务暂不可用'}});
   return route.fulfill({json:{ok:true,items:[current]}});
  }
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/materials/zip');
 const uploadDialog=page.getByRole('dialog',{name:'上传素材',exact:true});
 await expect(uploadDialog).toBeVisible();
 await expect(uploadDialog.getByRole('tab',{name:'ZIP 导入',exact:true})).toHaveAttribute('aria-selected','true');
 await expect(page.getByRole('button',{name:'选择文件',exact:true})).toBeEnabled();
 const row=page.getByRole('row').filter({hasText:'raw-dataset.zip'});
 await expect(row.getByText('正在解压与入库',{exact:true})).toBeVisible();
 await expect(row.getByRole('progressbar')).toHaveAttribute('aria-valuenow','40');
 await uxSample(page,'zip-progress');
 // The durable runtime keeps polling the one existing v19 list endpoint.
 await expect.poll(()=>listCalls.length,{timeout:4000}).toBeGreaterThanOrEqual(2);
 // The page reads the runtime's in-memory snapshot; it has no separate list owner.
 const snapshot=await page.evaluate(()=>(window as unknown as {ZipImportRuntime?:{snapshot?:()=>{jobs:unknown[]}}}).ZipImportRuntime?.snapshot?.());
 expect(snapshot?.jobs?.length).toBe(1);
 await expect(page.getByRole('link',{name:'完整 ZIP 工作台',exact:true})).toHaveCount(0);
 // Manual refresh goes through runtime.reconcile, not a second fetch implementation.
 const before=listCalls.length;
 await page.getByRole('button',{name:'刷新任务',exact:true}).click();
 await expect.poll(()=>listCalls.length).toBeGreaterThan(before);
 current=job({status:'done',stage:'done',progress:100,report:{imported_images:2,annotated_images:0,failed:0}});
 await expect(row.getByText('导入完成',{exact:true})).toBeVisible({timeout:8000});
 await expect(page.getByText('已入库 2 张',{exact:true})).toBeVisible();
 const open=row.getByRole('button',{name:'查看任务',exact:true});
 for(const [width,height] of [[1440,900],[390,844]]){
  await page.setViewportSize({width,height});
  await open.click();
  const dialog=page.getByRole('dialog',{name:'ZIP 导入详情'});
  await expect(dialog).toContainText('已入库 2 张');
  await expect(dialog.getByText('导入完成',{exact:true})).toBeVisible();
  await expect(dialog.getByRole('progressbar')).toHaveCount(0);
  await expect(dialog.getByRole('button',{name:'查看入库素材'})).toBeVisible();
  await expect(page.locator('.native-zip-modal')).toHaveCount(0);
  await page.screenshot({path:info.outputPath(`zip-detail-${width}x${height}.png`),animations:'disabled'});
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
 }
 failList=true;
 await page.getByRole('button',{name:'刷新任务',exact:true}).click();
 await expect(page.getByText('下方为上次可用记录，请刷新核对。')).toBeVisible();
 await expect(row.getByText('导入完成',{exact:true})).toBeVisible();
 failList=false;
 await page.getByRole('button',{name:'刷新任务',exact:true}).click();
 await expect(page.getByText('下方为上次可用记录，请刷新核对。')).toHaveCount(0);
});

test('leaving the native ZIP page destroys the runtime poller and stops list requests',async({page})=>{
 const listCalls:string[]=[];
 await assets(page);
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/projects/p')return route.fulfill({json:{id:'p',labels:[]}});
  if(path==='/api/v19/projects/p/import/jobs'){listCalls.push(path);return route.fulfill({json:{ok:true,items:[job()]}})}
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/materials/zip');
 await expect(page.getByRole('row').filter({hasText:'raw-dataset.zip'})).toBeVisible();
 await expect.poll(()=>listCalls.length,{timeout:4000}).toBeGreaterThanOrEqual(2);
 await page.goto('/app/#/projects/p/nodes');
 await expect(page.getByRole('heading',{level:1,name:'算力与节点',exact:true})).toBeVisible();
 const frozen=listCalls.length;
 await page.waitForTimeout(1600);
 expect(listCalls.length).toBe(frozen);
 const runtime=await page.evaluate(()=>Boolean((window as unknown as {ZipImportRuntime?:unknown}).ZipImportRuntime));
 expect(runtime).toBe(false);
});

test('ZIP task deep link opens native progress and cancellation verifies the same task',async({page},info)=>{
 let current=job(),posts=0;
 await assets(page);
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/projects/p')return route.fulfill({json:{id:'p',labels:[]}});
  if(path==='/api/v19/projects/p/import/jobs')return route.fulfill({json:{items:[current]}});
  if(path==='/api/v19/projects/p/import/jobs/up-1')return route.fulfill({json:current});
  if(path==='/api/v19/projects/p/import/jobs/up-1/cancel'&&route.request().method()==='POST'){
   posts++;
   current=job({status:'cancelled'});
   return route.fulfill({json:current});
  }
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 page.on('dialog',()=>{throw new Error('Vue ZIP cancellation opened a browser dialog')});
 await page.goto('/app/#/projects/p/materials/zip?job=up-1');
 const detail=page.getByRole('dialog',{name:'ZIP 导入详情'});
 await expect(detail.getByRole('progressbar')).toHaveAttribute('aria-valuenow','40');
 await expect(page.locator('.native-zip-modal')).toHaveCount(0);
 await page.keyboard.press('Escape');
 const row=page.getByRole('row',{name:/raw-dataset.zip/});
 await row.getByRole('button',{name:'取消任务',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'取消 ZIP 导入'});
 await expect(dialog).toContainText('raw-dataset.zip');
 await dialog.getByRole('button',{name:'返回',exact:true}).click();
 expect(posts).toBe(0);
 await row.getByRole('button',{name:'取消任务',exact:true}).click();
 for(const [width,height] of [[1440,900],[390,844]]){
  await page.setViewportSize({width,height});
  await expect(dialog.getByRole('button',{name:'确认取消任务'})).toBeInViewport();
  await page.screenshot({path:info.outputPath(`zip-cancel-${width}x${height}.png`),animations:'disabled'});
 }
 await dialog.getByRole('button',{name:'确认取消任务'}).click();
 await expect(row.getByText('已取消',{exact:true})).toBeVisible();
 expect(posts).toBe(1);
 await page.reload();
 await expect(detail.getByText('已取消',{exact:true})).toBeVisible();
 await expect(detail.getByRole('progressbar')).toHaveCount(0);
 expect(posts).toBe(1);
});

test('upload and receipt surfaces keep the project-scoped entry points',async({page})=>{
 await assets(page);
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname;
  expect(route.request().method()).toBe('GET');
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v19/projects/p/import/jobs')return route.fulfill({json:{ok:true,items:[job()]}});
  if(path==='/api/v61/storage-sources')return route.fulfill({json:{items:[{id:'default_local',name:'平台本地存储',type:'local',enabled:true,is_default:true,config:{},health_status:'HEALTHY',secret_configured:false}]}});
  return route.fulfill({json:{ok:true,items:[],labels:[]}});
 });
 await page.goto('/app/#/projects/p/materials/tasks');
 await expect(page.getByRole('heading',{name:'图片上传回执',exact:true})).toBeVisible();
 await expect(page.getByRole('row',{name:/raw-dataset.zip/})).toBeVisible();
 await uxSample(page,'upload-task-receipts');
 await page.getByRole('button',{name:'上传图片',exact:true}).click();
 await expect(page).toHaveURL(/projects\/p\/materials\?.*upload=1/);
 const uploadDialog=page.getByRole('dialog',{name:'上传素材',exact:true});
 await expect(uploadDialog).toBeVisible();
 await expect(uploadDialog.getByRole('tab',{name:'图片上传',exact:true})).toHaveAttribute('aria-selected','true');
 await expect(page.getByRole('link',{name:'完整上传工作台'})).toHaveCount(0);
 await expect(page.locator('.uppy-Dashboard')).toBeVisible();
 await uxSample(page,'material-upload');
});
