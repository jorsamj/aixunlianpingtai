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

test('reselecting a delegated ZIP on the native page stays read-only and never uploads or cancels the original task',async({page},info)=>{
 const archive=Buffer.from('UEsDBBQAAAAAANBsnl2DFtyMAQAAAAEAAAAIAAAAbm90ZS50eHh4UEsBAhQAFAAAAAAA0GyeXYMW3IwBAAAAAQAAAAgAAAAAAAAAAAAAAIABAAAAAG5vdGUudHh0UEsFBgAAAAABAAEANgAAACcAAAAAAA==','base64');
 const writes:string[]=[];
 const existing={...job({id:'old-worker',file_name:'old-worker.zip',status:'merging',stage:'正在合并 ZIP 分片',progress:35,upload_id:'old-worker',message:'所有分片已上传，已进入独立导入 Worker 队列等待合并；页面可以关闭'}),finalize_execution_owner:undefined};
 await assets(page);
 await page.route('**/api/**',route=>{
  const request=route.request(),path=new URL(request.url()).pathname,method=request.method();
  if(method!=='GET')writes.push(`${method} ${path}`);
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/projects/p')return route.fulfill({json:{id:'p',labels:[]}});
  if(path==='/api/v61/storage-sources')return route.fulfill({json:{items:[{id:'default_local',name:'平台本地存储',type:'local',enabled:true,is_default:true,config:{},health_status:'HEALTHY',secret_configured:false}]}});
  if(path==='/api/v19/projects/p/import/jobs')return route.fulfill({json:{ok:true,items:[existing]}});
  if(path==='/api/v19/projects/p/import/jobs/old-worker')return route.fulfill({json:existing});
  if(path==='/api/v19/projects/p/datasets/default/import/uploads'&&method==='POST'){
   const body=request.postDataJSON();
   expect(body).toMatchObject({file_name:'old-worker.zip',resume_upload_id:''});
   expect(body.folder_confirmation).toBe(true);
   return route.fulfill({json:{ok:true,upload_id:'old-worker',part_size:4*1024*1024,completed_parts:[],total_parts:1,status:'uploading',upload_progress:0,file_size:Number(body.file_size),job:existing}});
  }
  return route.fulfill({json:{ok:true,items:[],labels:[]}});
 });
 await page.goto('/app/#/projects/p/materials/zip');
 const dialog=page.getByRole('dialog',{name:'上传素材',exact:true});
 await expect(dialog).toBeVisible();
 await dialog.getByRole('tab',{name:'ZIP 导入',exact:true}).click();
 const panel=dialog.getByRole('tabpanel',{name:'ZIP 导入',exact:true});
 const fileInput=panel.locator('input[aria-label="选择 ZIP 文件"]');
 await expect(panel.getByRole('button',{name:'选择文件',exact:true})).toBeEnabled({timeout:30000});
 await fileInput.setInputFiles({name:'old-worker.zip',mimeType:'application/zip',buffer:archive});
 await expect(panel.locator('.zip-file').filter({hasText:'old-worker.zip'})).toHaveAttribute('data-phase','ready');
 await panel.getByRole('button',{name:'上传待传文件',exact:true}).click();
 await expect(panel.getByRole('alert').filter({hasText:/原任务/})).toBeVisible();
 await expect(panel.getByRole('row').filter({hasText:'old-worker.zip'})).toContainText('服务端合并');
 expect(writes.filter(line=>line.includes('/parts/'))).toEqual([]);
 expect(writes.filter(line=>line.endsWith('/complete'))).toEqual([]);
 expect(writes.filter(line=>line.includes('/cancel'))).toEqual([]);
 expect(writes.filter(line=>line.endsWith('/datasets/default/import/uploads'))).toHaveLength(1);
 await page.screenshot({path:info.outputPath('zip-delegated-reselect.png'),animations:'disabled'});
});

test('reselecting a cancelling uploading ZIP on the native page stays read-only and never sends PUT complete or cancel',async({page})=>{
 const archive=Buffer.from('UEsDBBQAAAAAANBsnl2DFtyMAQAAAAEAAAAIAAAAbm90ZS50eHh4UEsBAhQAFAAAAAAA0GyeXYMW3IwBAAAAAQAAAAgAAAAAAAAAAAAAAIABAAAAAG5vdGUudHh0UEsFBgAAAAABAAEANgAAACcAAAAAAA==','base64');
 const writes:string[]=[];
 const existing={...job({id:'cancel-worker',file_name:'cancel-worker.zip',status:'uploading',stage:'正在上传 ZIP',progress:42,upload_id:'cancel-worker',cancel_requested:true,message:'正在取消原 ZIP 任务'}),finalize_execution_owner:undefined};
 await assets(page);
 await page.route('**/api/**',route=>{
  const request=route.request(),path=new URL(request.url()).pathname,method=request.method();
  if(method!=='GET')writes.push(`${method} ${path}`);
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/projects/p')return route.fulfill({json:{id:'p',labels:[]}});
  if(path==='/api/v61/storage-sources')return route.fulfill({json:{items:[{id:'default_local',name:'平台本地存储',type:'local',enabled:true,is_default:true,config:{},health_status:'HEALTHY',secret_configured:false}]}});
  if(path==='/api/v19/projects/p/import/jobs')return route.fulfill({json:{ok:true,items:[existing]}});
  if(path==='/api/v19/projects/p/import/jobs/cancel-worker')return route.fulfill({json:existing});
  if(path==='/api/v19/projects/p/datasets/default/import/uploads'&&method==='POST'){
   const body=request.postDataJSON();
   expect(body).toMatchObject({file_name:'cancel-worker.zip',resume_upload_id:''});
   return route.fulfill({json:{ok:true,upload_id:'cancel-worker',part_size:4*1024*1024,completed_parts:[],total_parts:1,status:'uploading',upload_progress:42,file_size:Number(body.file_size),job:existing}});
  }
  return route.fulfill({json:{ok:true,items:[],labels:[]}});
 });
 await page.goto('/app/#/projects/p/materials/zip');
 const dialog=page.getByRole('dialog',{name:'上传素材',exact:true});
 await expect(dialog).toBeVisible();
 await dialog.getByRole('tab',{name:'ZIP 导入',exact:true}).click();
 const panel=dialog.getByRole('tabpanel',{name:'ZIP 导入',exact:true});
 const fileInput=panel.locator('input[aria-label="选择 ZIP 文件"]');
 await expect(panel.getByRole('button',{name:'选择文件',exact:true})).toBeEnabled({timeout:30000});
 await fileInput.setInputFiles({name:'cancel-worker.zip',mimeType:'application/zip',buffer:archive});
 await expect(panel.locator('.zip-file').filter({hasText:'cancel-worker.zip'})).toHaveAttribute('data-phase','ready');
 await panel.getByRole('button',{name:'上传待传文件',exact:true}).click();
 await expect(panel.getByRole('alert').filter({hasText:/原任务/})).toBeVisible();
 await expect(panel.getByRole('row').filter({hasText:'cancel-worker.zip'})).toContainText('正在上传 ZIP');
 expect(writes.filter(line=>line.includes('/parts/'))).toEqual([]);
 expect(writes.filter(line=>line.endsWith('/complete'))).toEqual([]);
 expect(writes.filter(line=>line.includes('/cancel'))).toEqual([]);
 expect(writes.filter(line=>line.endsWith('/datasets/default/import/uploads'))).toHaveLength(1);
});

test('fresh ordinary ZIP selection after a paused negative-pool task sends its own purpose and leaves the original task untouched',async({page},info)=>{
 const archive=Buffer.from('UEsDBBQAAAAAANBsnl2DFtyMAQAAAAEAAAAIAAAAbm90ZS50eHh4UEsBAhQAFAAAAAAA0GyeXYMW3IwBAAAAAQAAAAgAAAAAAAAAAAAAAIABAAAAAG5vdGUudHh0UEsFBgAAAAABAAEANgAAACcAAAAAAA==','base64');
 const writes:string[]=[];
 const paused={...job({id:'neg-task',file_name:'shared.zip',status:'paused',stage:'已暂停，等待继续上传',progress:20,upload_id:'neg-task',upload_algorithm_id:'algA',upload_sample_type:'negative',upload_classification_requested:false,folder_confirmation_requested:false})};
 let uploadBody:any=null;
 const completed:any[]=[];
 await assets(page);
 await page.route('**/api/**',route=>{
  const request=route.request(),path=new URL(request.url()).pathname,method=request.method();
  if(method!=='GET')writes.push(`${method} ${path}`);
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/projects/p')return route.fulfill({json:{id:'p',labels:[]}});
  if(path==='/api/v61/storage-sources')return route.fulfill({json:{items:[{id:'default_local',name:'平台本地存储',type:'local',enabled:true,is_default:true,config:{},health_status:'HEALTHY',secret_configured:false}]}});
  if(path==='/api/v19/projects/p/import/jobs')return route.fulfill({json:{ok:true,items:[paused]}});
  if(path==='/api/v19/projects/p/import/jobs/neg-task')return route.fulfill({json:paused});
  if(path==='/api/v19/projects/p/datasets/default/import/uploads'&&method==='POST'){
   uploadBody=request.postDataJSON();
   return route.fulfill({json:{ok:true,upload_id:'ordinary-new',part_size:4*1024*1024,completed_parts:[],total_parts:1,status:'uploading',upload_progress:0,file_size:Number(uploadBody.file_size),job:{...job({id:'ordinary-new',file_name:'shared.zip',status:'uploading',stage:'正在上传 ZIP',progress:0,upload_id:'ordinary-new',folder_confirmation_requested:true,signed_impact_requested:true}),upload_algorithm_id:undefined}}});
  }
  if(path==='/api/v19/projects/p/import/uploads/ordinary-new/parts/0'&&method==='PUT')return route.fulfill({json:{ok:true,status:'uploading',completed_parts:[0],total_parts:1,upload_progress:100,received_bytes:26,file_size:26}});
  if(path==='/api/v19/projects/p/import/uploads/ordinary-new/complete'&&method==='POST'){
   const selected={...job({id:'ordinary-new',file_name:'shared.zip',status:'selecting',stage:'上传与校验完成',progress:48,upload_id:'ordinary-new',folder_confirmation_requested:true,signed_impact_requested:true})};
   completed.push(selected);
   return route.fulfill({status:202,json:selected});
  }
  return route.fulfill({json:{ok:true,items:[],labels:[]}});
 });
 await page.goto('/app/#/projects/p/materials/zip');
 const dialog=page.getByRole('dialog',{name:'上传素材',exact:true});
 await expect(dialog).toBeVisible();
 await dialog.getByRole('tab',{name:'ZIP 导入',exact:true}).click();
 const panel=dialog.getByRole('tabpanel',{name:'ZIP 导入',exact:true});
 const fileInput=panel.locator('input[aria-label="选择 ZIP 文件"]');
 await expect(panel.getByRole('button',{name:'选择文件',exact:true})).toBeEnabled({timeout:30000});
 await fileInput.setInputFiles({name:'shared.zip',mimeType:'application/zip',buffer:archive});
 await expect(panel.locator('.zip-file').filter({hasText:'shared.zip'})).toHaveAttribute('data-phase','ready');
 await panel.getByRole('button',{name:'上传待传文件',exact:true}).click();
 await expect.poll(()=>completed.length,{timeout:10000}).toBe(1);
 expect(uploadBody).toMatchObject({file_name:'shared.zip',resume_upload_id:'',folder_confirmation:true,signed_impact:true});
 expect(uploadBody.algorithm_id).toBeUndefined();
 expect(uploadBody.sample_classification).toBeUndefined();
 expect(writes.some(line=>line.includes('/neg-task/cancel'))).toBe(false);
 expect(writes.some(line=>line.includes('/neg-task/parts'))).toBe(false);
 await expect(panel.getByRole('row').filter({hasText:'已暂停'})).toContainText('shared.zip');
 await page.screenshot({path:info.outputPath('zip-cross-purpose-new-task.png'),animations:'disabled'});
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

test('closing material upload keeps pending ZIP files and existing task rows on reopen',async({page})=>{
 const writes:string[]=[];
 const archive=Buffer.from('UEsDBBQAAAAAANBsnl2DFtyMAQAAAAEAAAAIAAAAbm90ZS50eHR4UEsBAhQAFAAAAAAA0GyeXYMW3IwBAAAAAQAAAAgAAAAAAAAAAAAAAIABAAAAAG5vdGUudHh0UEsFBgAAAAABAAEANgAAACcAAAAAAA==','base64');
 await assets(page);
 await page.route('**/api/**',route=>{
  const request=route.request(),path=new URL(request.url()).pathname;
  if(request.method()!=='GET')writes.push(`${request.method()} ${path}`);
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'fixture'}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/projects/p')return route.fulfill({json:{id:'p',labels:[]}});
  if(path==='/api/v61/storage-sources')return route.fulfill({json:{items:[{id:'default_local',name:'平台本地存储',type:'local',enabled:true,is_default:true,config:{},health_status:'HEALTHY',secret_configured:false}]}});
  if(path==='/api/v19/projects/p/import/jobs')return route.fulfill({json:{ok:true,items:[job({id:'existing-task',file_name:'existing-task.zip',status:'done',stage:'done',progress:100})]}});
  if(path.endsWith('/materials/ids'))return route.fulfill({json:{items:[],total:0,repository_revision:1}});
  if(path.endsWith('/materials'))return route.fulfill({json:{ok:true,project_id:'p',page:1,page_size:48,total:0,total_pages:0,has_next:false,repository_revision:1,items:[]}});
  if(path.endsWith('/status-counts'))return route.fulfill({json:{total:0,annotated:0,boxes:0,unprocessed:0,processed:0,revision:1}});
  if(path.endsWith('/annotation-counts'))return route.fulfill({json:{total:0,annotated:0,unannotated:0,confirmed_empty:0,unknown:0}});
  if(path.endsWith('/labels'))return route.fulfill({json:{items:[]}});
  return route.fulfill({json:{ok:true,items:[],labels:[]}});
 });
 await page.goto('/app/#/projects/p/materials');
 await page.getByRole('button',{name:'上传素材',exact:true}).click();
 let dialog=page.getByRole('dialog',{name:'上传素材',exact:true});
 await expect(dialog).toBeVisible();
 await dialog.getByRole('tab',{name:'ZIP 导入',exact:true}).click();
 let zipPanel=dialog.getByRole('tabpanel',{name:'ZIP 导入',exact:true});
 await expect(zipPanel.getByRole('button',{name:'选择文件',exact:true})).toBeEnabled({timeout:30000});
 await zipPanel.locator('input[aria-label="选择 ZIP 文件"]').setInputFiles({name:'pending-dataset.zip',mimeType:'application/zip',buffer:archive});
 await expect(zipPanel.locator('.zip-file').filter({hasText:'pending-dataset.zip'})).toHaveAttribute('data-phase','ready');
 await expect(zipPanel.locator('.zip-file')).toHaveCount(1);
 await expect(zipPanel.getByRole('row').filter({hasText:'existing-task.zip'})).toBeVisible();
 await dialog.getByRole('button',{name:'关闭',exact:true}).click();
 await expect(dialog).toBeHidden();
 await page.getByRole('button',{name:'上传素材',exact:true}).click();
 dialog=page.getByRole('dialog',{name:'上传素材',exact:true});
 await expect(dialog).toBeVisible();
 await dialog.getByRole('tab',{name:'ZIP 导入',exact:true}).click();
 zipPanel=dialog.getByRole('tabpanel',{name:'ZIP 导入',exact:true});
 await expect(zipPanel.locator('.zip-file').filter({hasText:'pending-dataset.zip'})).toBeVisible();
 await expect(zipPanel.locator('.zip-file')).toHaveCount(1);
 await expect(zipPanel.getByRole('row').filter({hasText:'existing-task.zip'})).toBeVisible();
 expect(writes).toEqual([]);
});
