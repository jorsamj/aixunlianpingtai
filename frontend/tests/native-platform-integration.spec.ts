import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

test('platform integration is grouped into overview, sync, publish and diagnostics',async({page})=>{
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/v63/external-algorithm-platform/config')return route.fulfill({json:{ok:true,config:{
   provider:'CHANG_LIAN',provider_name:'新畅联',base_url:'https://external.invalid',mode:'manual',
   enabled:true,sync_enabled:false,publish_enabled:false,last_synced_at:'2026-12-06T00:00:00Z',endpoints:{},
  }}});
  if(path==='/api/v64/external-publish/config')return route.fulfill({json:{ok:true,config:{
   revision:1,mapping_diagnostics:{},storage_sources:[],targets:{},
  }}});
  if(path==='/api/v63/external-algorithm-platform/interaction-logs/summary')return route.fulfill({json:{ok:true,summary:{
   hours:24,total:3,success:2,failed:1,unknown:0,avg_duration_ms:42,
  }}});
  if(path==='/api/v63/external-algorithm-platform/interaction-logs')return route.fulfill({json:{ok:true,items:[
   {log_id:'log-1',operation:'weight_create',stage:'request',status:'FAILED',method:'POST',
    endpoint:'https://external.invalid/api/weights',http_status:502,duration_ms:70,
    error_code:'EXTERNAL_UPSTREAM_FAILED',error_message:'上游返回 502',
    request:{access_secret:'super-secret-value'},response:{}}, 
   {log_id:'log-2',operation:'sync',stage:'response',status:'SUCCESS',method:'GET',
    endpoint:'https://external.invalid/api/sync',http_status:200,duration_ms:14,request:{},response:{}},
  ]}});
  if(path==='/api/v63/external-algorithm-platform/sync-history')return route.fulfill({json:{ok:true,items:[
   {operation_id:'sync-1',project_id:'p',status:'success',sync_type:'manual',current_phase:'completed',
    processed_products:3,total_products:3,finished_at:'2026-12-06T01:00:00Z'},
   {operation_id:'sync-2',project_id:'p',status:'partial',sync_type:'manual',current_phase:'completed',
    processed_products:2,total_products:3,finished_at:'2026-12-06T02:00:00Z',error:'部分产品同步失败'},
  ]}});
  if(path==='/api/v63/external-algorithm-platform/projects/p/external-weights/status')return route.fulfill({json:{
   ok:true,project_id:'p',storage_configured:true,
   counts:{DONE:1,NEEDS_DOWNLOAD:1,NEEDS_UPLOAD:0,STORAGE_UNCONFIGURED:0,LOCAL_MISSING:0,UNCLASSIFIED:0},
   items:[
    {weight_id:'w1',file_name:'pt-a.pt',version_id:'v1',algorithm_id:'a1',state:'NEEDS_DOWNLOAD'},
    {weight_id:'w2',file_name:'pt-b.pt',version_id:'v2',algorithm_id:'a1',state:'DONE',local_path:'/srv/pt-b.pt'},
   ],skipped_versions:[],demand:null,
  }});
  if(path==='/api/v12/projects/p/publish/pending')return route.fulfill({json:{ok:true,items:[
   {model_key:'project::deliverable.pt',name:'deliverable.pt',type:'pt',size_mb:12.5,created_at:'2026-12-06T00:00:00Z'},
  ],total:1,page:1,page_size:20,has_next:false}});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/platform-integration');
 const navigation=page.getByRole('navigation',{name:'平台对接分区'});
 const open=async(name:string)=>await navigation.getByRole('button',{name,exact:true}).click();
 await page.setViewportSize({width:1440,height:900});
 await expect(page.getByRole('heading',{name:'连接配置',exact:true})).toBeVisible();
 const diagnostics=page.locator('[aria-label="平台联调诊断"]');
 await expect(diagnostics.getByRole('button',{name:'测试已保存连接',exact:true})).toBeVisible();
 await expect(diagnostics.getByRole('button',{name:'读取联调诊断',exact:true})).toBeVisible();
 await expect(page.getByRole('heading',{name:'平台接口路径',exact:true})).toBeVisible();
 await expect(page.getByRole('link',{name:'旧版平台对接（兼容）',exact:true})).toHaveCount(0);
 await page.screenshot({path:'../test-results/vue-catalog/platform-connection-1440x900.png',animations:'disabled'});

 await open('发布与对账');
 const reconciliation=page.locator('[aria-label="平台发布对账"]');
 await expect(reconciliation).toBeVisible();
 await expect(reconciliation).toContainText('未归属算法版本的本地模型：');
 await expect(reconciliation).toContainText('deliverable.pt');
 await page.screenshot({path:'../test-results/vue-catalog/platform-publish-1440x900.png',animations:'disabled'});
 await open('迁移');
 await expect(page.getByRole('link',{name:'打开迁移工作台'})).toHaveAttribute('href',/migration/);
 await page.screenshot({path:'../test-results/vue-catalog/platform-migration-1440x900.png',animations:'disabled'});

 await open('同步与日志');
 await expect(page).toHaveURL(/section=sync/);
 await page.reload();
 await expect(navigation.getByRole('button',{name:'同步与日志'})).toHaveAttribute('aria-current','page');
 const logs=page.locator('[aria-label="平台交互日志"]');
 await expect(logs).toBeVisible();
 await expect(logs).toContainText('最近 24 小时：共 3 次');
 await expect(logs).toContainText('weight_create');
 await expect(logs).toContainText('EXTERNAL_UPSTREAM_FAILED');
 await expect(page.getByText('super-secret-value')).toHaveCount(0);
 await expect(page.locator('[aria-label="平台测试与同步"]').getByRole('button',{name:'测试已保存连接'})).toHaveCount(0);
 // Sync history is a real read-only server view inside 同步设置.
 const sync=page.locator('[aria-label="平台测试与同步"]');
 await expect(sync.getByText('最近同步历史',{exact:true})).toBeVisible();
 await expect(sync).toContainText('sync-1');
 await expect(sync).toContainText('sync-2');
 await expect(sync).toContainText('部分成功');
 await expect(sync).toContainText('部分产品同步失败');
 // PT download truth is shown as a read-only classification.
 await expect(sync.getByText('PT 下载状态',{exact:true})).toBeVisible();
 await expect(sync).toContainText('待下载 1');
 await expect(sync).toContainText('pt-a.pt');
 await expect(sync).toContainText('/srv/pt-b.pt');
 // Visual evidence for the final acceptance (uploaded with the CI artifacts).
 await page.setViewportSize({width:1440,height:900});
 await page.screenshot({path:'../test-results/vue-catalog/platform-sync-1440x900.png',animations:'disabled'});
});

test('auto sync and publish switches save with rollback on failure',async({page})=>{
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 let putCount=0,savedBody:any=null;
 const config=(sync=false,publish=false)=>({provider:'CHANG_LIAN',provider_name:'新畅联',
  base_url:'https://external.invalid',mode:'external',auto_sync_enabled:sync,auto_publish_enabled:publish,
  credential:{configured:true,backend:'本地安全存储'},
  credentials:{configured:true,available:true,backend:'vault',masked:'••••'},
  last_synced_at:'2026-12-06T00:00:00Z',endpoints:{}});
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  const method=route.request().method();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/v63/external-algorithm-platform/config'&&method==='GET')
   return route.fulfill({json:{ok:true,config:config(false,false)}});
  if(path==='/api/v63/external-algorithm-platform/config'&&method==='PUT'){
   putCount+=1;
   savedBody=route.request().postDataJSON();
   if(putCount===1)return route.fulfill({json:{ok:true,config:config(true,false)}});
   return route.fulfill({status:500,json:{detail:'外部平台暂时不可用'}});
  }
  if(path==='/api/v64/external-publish/config')return route.fulfill({json:{ok:true,config:{revision:1,mapping_diagnostics:{},storage_sources:[],targets:{}}}});
  if(path==='/api/v63/external-algorithm-platform/sync-history')return route.fulfill({json:{ok:true,items:[]}});
  if(path==='/api/v63/external-algorithm-platform/projects/p/external-weights/status')
   return route.fulfill({json:{ok:true,project_id:'p',storage_configured:false,counts:{},items:[]}});
  if(path==='/api/v63/external-algorithm-platform/interaction-logs/summary')return route.fulfill({json:{ok:true,summary:{hours:24,total:0,success:0,failed:0,unknown:0,avg_duration_ms:0}}});
  if(path==='/api/v63/external-algorithm-platform/interaction-logs')return route.fulfill({json:{ok:true,items:[]}});
  if(path==='/api/v12/projects/p/publish/pending')return route.fulfill({json:{ok:true,items:[],total:0,page:1,page_size:20,has_next:false}});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/platform-integration');
 const autoSync=page.locator('.auto-switch').filter({hasText:'自动同步'}).locator('.el-switch');
 const autoPublish=page.locator('.auto-switch').filter({hasText:'自动发布'}).locator('.el-switch');
 await expect(autoSync).toBeVisible();
 await expect(autoSync).toHaveClass(/is-disabled/);
 await expect(page.getByText(/当前生效：已关闭/).first()).toBeVisible();
 await page.getByRole('button',{name:'编辑配置',exact:true}).click();
 await expect(autoSync).not.toHaveClass(/is-disabled/);
 await autoSync.click();
 await expect(autoSync).toHaveClass(/is-checked/);
 await page.getByRole('button',{name:'保存配置',exact:true}).click();
 await expect(page.getByText('平台对接配置已保存并锁定，后续将持续使用此配置')).toBeVisible();
 expect(savedBody.auto_sync_enabled).toBe(true);
 expect(savedBody.auto_publish_enabled).toBe(false);
 await expect(page.getByText(/当前生效：已开启/).first()).toBeVisible();
 // The storage-source owner is now the Vue page, not the legacy shell.
 await expect(page.getByRole('link',{name:'存储管理',exact:true}).first())
   .toHaveAttribute('href',/\/projects\/p\/storage/);
 // A failed save rolls the switch back to the last server-accepted state.
 await page.getByRole('button',{name:'编辑配置',exact:true}).click();
 await autoPublish.click();
 await expect(autoPublish).toHaveClass(/is-checked/);
 await page.getByRole('button',{name:'保存配置',exact:true}).click();
 await expect(autoPublish).not.toHaveClass(/is-checked/);
 await expect(page.getByText(/外部平台暂时不可用/)).toBeVisible();
});
