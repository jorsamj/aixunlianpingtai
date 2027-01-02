import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

test('platform integration is grouped into overview, sync, publish and diagnostics',async({page})=>{
 let failConfig=false,failPublish=false,failPending=false,failLogs=false,failWeight=false,failHistory=false;
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/v63/external-algorithm-platform/config')return failConfig
   ?route.fulfill({status:503,json:{message:'平台配置暂不可用'}})
   :route.fulfill({json:{ok:true,config:{
    provider:'CHANG_LIAN',provider_name:'新畅联',base_url:'https://external.invalid',mode:'manual',
    enabled:true,sync_enabled:false,publish_enabled:false,last_synced_at:'2026-12-06T00:00:00Z',endpoints:{},
  }}});
  if(path==='/api/v64/external-publish/config')return failPublish
   ?route.fulfill({status:503,json:{message:'交付映射配置暂不可用'}})
   :route.fulfill({json:{ok:true,config:{
    revision:1,mapping_diagnostics:{},storage_sources:[],targets:{},
   }}});
  if(path==='/api/v63/external-algorithm-platform/interaction-logs/summary')return failLogs
   ?route.fulfill({status:503,json:{message:'交互日志汇总暂不可用'}})
   :route.fulfill({json:{ok:true,summary:{
    hours:24,total:3,success:2,failed:1,unknown:0,avg_duration_ms:42,
   }}});
  if(path==='/api/v63/external-algorithm-platform/interaction-logs')return failLogs
   ?route.fulfill({status:503,json:{message:'交互日志暂不可用'}})
   :route.fulfill({json:{ok:true,items:[
   {log_id:'log-1',operation:'weight_create',stage:'request',status:'FAILED',method:'POST',
    endpoint:'https://external.invalid/api/weights',http_status:502,duration_ms:70,
    error_code:'EXTERNAL_UPSTREAM_FAILED',error_message:'上游返回 502',
    request:{access_secret:'super-secret-value'},response:{}}, 
   {log_id:'log-2',operation:'sync',stage:'response',status:'SUCCESS',method:'GET',
    endpoint:'https://external.invalid/api/sync',http_status:200,duration_ms:14,request:{},response:{}},
   ]}});
  if(path==='/api/v63/external-algorithm-platform/sync-history')return failHistory
   ?route.fulfill({status:503,json:{message:'同步历史暂不可用'}})
   :route.fulfill({json:{ok:true,items:[
    {operation_id:'sync-1',project_id:'p',status:'success',sync_type:'manual',current_phase:'completed',
     processed_products:3,total_products:3,finished_at:'2026-12-06T01:00:00Z'},
    {operation_id:'sync-2',project_id:'p',status:'partial',sync_type:'manual',current_phase:'completed',
     processed_products:2,total_products:3,finished_at:'2026-12-06T02:00:00Z',error:'部分产品同步失败'},
   ]}});
  if(path==='/api/v63/external-algorithm-platform/projects/p/external-weights/status')return failWeight
   ?route.fulfill({status:503,json:{message:'PT 下载状态暂不可用'}})
   :route.fulfill({json:{
    ok:true,project_id:'p',storage_configured:true,
    counts:{DONE:1,NEEDS_DOWNLOAD:1,NEEDS_UPLOAD:0,STORAGE_UNCONFIGURED:0,LOCAL_MISSING:0,UNCLASSIFIED:0},
    items:[
     {weight_id:'w1',file_name:'pt-a.pt',version_id:'v1',algorithm_id:'a1',state:'NEEDS_DOWNLOAD'},
     {weight_id:'w2',file_name:'pt-b.pt',version_id:'v2',algorithm_id:'a1',state:'DONE',local_path:'/srv/pt-b.pt'},
    ],skipped_versions:[],demand:null,
   }});
  if(path==='/api/v12/projects/p/publish/pending')return failPending
   ?route.fulfill({status:503,json:{message:'发布对账暂不可用'}})
   :route.fulfill({json:{ok:true,items:[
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
 failHistory=true;
 const failedHistory=page.waitForResponse(response=>response.status()===503&&new URL(response.url()).pathname==='/api/v63/external-algorithm-platform/sync-history');
 await sync.getByRole('button',{name:'刷新同步历史',exact:true}).click();
 await failedHistory;
 const staleHistory=sync.locator('.platform-load-stale').filter({hasText:'同步历史快照'});
 await expect(staleHistory).toContainText('当前显示上次成功读取的同步历史快照');
 await expect(staleHistory).toContainText('本次刷新失败，同步历史可能不是最新');
 await expect(sync).toContainText('sync-1');
 await expect(sync).toContainText('部分成功');
 failHistory=false;
 const recoveredHistory=page.waitForResponse(response=>response.status()===200&&new URL(response.url()).pathname==='/api/v63/external-algorithm-platform/sync-history');
 await sync.getByRole('button',{name:'刷新同步历史',exact:true}).click();
 await recoveredHistory;
 await expect(staleHistory).toHaveCount(0);
 await expect(sync).toContainText('sync-1');
 await expect(sync).toContainText('部分产品同步失败');
 // PT download truth is shown as a read-only classification.
 await expect(sync.getByText('PT 下载状态',{exact:true})).toBeVisible();
 await expect(sync).toContainText('待下载 1');
 await expect(sync).toContainText('pt-a.pt');
 await expect(sync).toContainText('/srv/pt-b.pt');
 failWeight=true;
 const failedWeight=page.waitForResponse(response=>response.status()===503&&new URL(response.url()).pathname==='/api/v63/external-algorithm-platform/projects/p/external-weights/status');
 await sync.getByRole('button',{name:'刷新权重状态',exact:true}).click();
 await failedWeight;
 const staleWeight=sync.locator('.platform-load-stale').filter({hasText:'PT 下载状态'});
 await expect(staleWeight).toContainText('当前显示上次成功读取的 PT 下载状态');
 await expect(staleWeight).toContainText('本次刷新失败，权重状态可能不是最新');
 await expect(sync).toContainText('待下载 1');
 await expect(sync).toContainText('pt-a.pt');
 failWeight=false;
 const recoveredWeight=page.waitForResponse(response=>response.status()===200&&new URL(response.url()).pathname==='/api/v63/external-algorithm-platform/projects/p/external-weights/status');
 await sync.getByRole('button',{name:'刷新权重状态',exact:true}).click();
 await recoveredWeight;
 await expect(staleWeight).toHaveCount(0);
 await expect(sync).toContainText('待下载 1');
 await expect(sync).toContainText('pt-a.pt');
 failLogs=true;
 const logBase='/api/v63/external-algorithm-platform/interaction-logs';
 const failedSummary=page.waitForResponse(response=>response.status()===503&&new URL(response.url()).pathname===`${logBase}/summary`);
 const failedLogList=page.waitForResponse(response=>response.status()===503&&new URL(response.url()).pathname===logBase);
 await logs.getByRole('button',{name:'刷新日志',exact:true}).click();
 await Promise.all([failedSummary,failedLogList]);
 const staleSummary=logs.locator('.platform-load-stale').filter({hasText:'日志汇总'});
 const staleLogList=logs.locator('.platform-load-stale').filter({hasText:'交互日志快照'});
 await expect(staleSummary).toContainText('当前显示上次成功读取的日志汇总');
 await expect(staleSummary).toContainText('本次刷新失败，汇总可能不是最新');
 await expect(staleLogList).toContainText('当前显示上次成功读取的交互日志快照');
 await expect(staleLogList).toContainText('本次刷新失败，日志可能不是最新');
 await expect(logs).toContainText('weight_create');
 await expect(logs).toContainText('最近 24 小时：共 3 次');
 failLogs=false;
 const recoveredSummary=page.waitForResponse(response=>response.status()===200&&new URL(response.url()).pathname===`${logBase}/summary`);
 const recoveredLogList=page.waitForResponse(response=>response.status()===200&&new URL(response.url()).pathname===logBase);
 await logs.getByRole('button',{name:'刷新日志',exact:true}).click();
 await Promise.all([recoveredSummary,recoveredLogList]);
 await expect(logs.locator('.platform-load-stale')).toHaveCount(0);
 await expect(logs).toContainText('weight_create');
 await expect(logs).toContainText('最近 24 小时：共 3 次');
 // Visual evidence for the final acceptance (uploaded with the CI artifacts).
 await page.setViewportSize({width:1440,height:900});
 await page.screenshot({path:'../test-results/vue-catalog/platform-sync-1440x900.png',animations:'disabled'});
 await open('连接配置');
 const configPanel=page.locator('[aria-label="平台配置概览"]');
 await expect(configPanel).toContainText('新畅联');
 failConfig=true;
 const failedRefresh=page.waitForResponse(response=>response.status()===503&&new URL(response.url()).pathname==='/api/v63/external-algorithm-platform/config');
 await page.getByRole('button',{name:'刷新对接配置',exact:true}).click();
 await failedRefresh;
 const stale=page.locator('.platform-load-stale');
 await expect(stale).toContainText('当前显示上次成功读取的平台对接配置');
 await expect(stale).toContainText('本次刷新失败，配置可能不是最新');
 await expect(configPanel).toContainText('新畅联');
 failConfig=false;
 const recoveredRefresh=page.waitForResponse(response=>response.status()===200&&new URL(response.url()).pathname==='/api/v63/external-algorithm-platform/config');
 await page.getByRole('button',{name:'刷新对接配置',exact:true}).click();
 await recoveredRefresh;
 await expect(stale).toHaveCount(0);
 await expect(configPanel).toContainText('新畅联');
 failPublish=true;
 const failedPublish=page.waitForResponse(response=>response.status()===503&&new URL(response.url()).pathname==='/api/v64/external-publish/config');
 await page.getByRole('button',{name:'刷新对接配置',exact:true}).click();
 await failedPublish;
 await open('发布与对账');
 const mappingPanel=page.locator('[aria-label="交付映射配置（只读）"]');
 const staleMapping=mappingPanel.locator('.platform-load-stale');
 await expect(staleMapping).toContainText('当前显示上次成功读取的交付映射配置');
 await expect(staleMapping).toContainText('本次刷新失败，映射可能不是最新');
 await expect(mappingPanel.locator('details summary')).toBeVisible();
 failPublish=false;
 const recoveredPublish=page.waitForResponse(response=>response.status()===200&&new URL(response.url()).pathname==='/api/v64/external-publish/config');
 await page.getByRole('button',{name:'刷新对接配置',exact:true}).click();
 await recoveredPublish;
 await expect(staleMapping).toHaveCount(0);
 await expect(mappingPanel.locator('details summary')).toBeVisible();
 await expect(reconciliation).toContainText('deliverable.pt');
 failPending=true;
 const stalePending=reconciliation.locator('.platform-load-stale');
 const failedPending=page.waitForResponse(response=>response.status()===503&&new URL(response.url()).pathname==='/api/v12/projects/p/publish/pending');
 await reconciliation.getByRole('button',{name:'刷新对账',exact:true}).click();
 await failedPending;
 await expect(stalePending).toContainText('当前显示上次成功读取的发布对账快照');
 await expect(stalePending).toContainText('本次刷新失败，对账可能不是最新');
 await expect(reconciliation).toContainText('deliverable.pt');
 failPending=false;
 const recoveredPending=page.waitForResponse(response=>response.status()===200&&new URL(response.url()).pathname==='/api/v12/projects/p/publish/pending');
 await reconciliation.getByRole('button',{name:'刷新对账',exact:true}).click();
 await recoveredPending;
 await expect(stalePending).toHaveCount(0);
 await expect(reconciliation).toContainText('deliverable.pt');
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

test('delivery mapping editor uses business identity and keeps revision and bindings in the save contract',async({page},info)=>{
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 let savedConfig:any={
  publish_original_model:true,mapping_revision:7,mapping_history:[],version_list_by_product:'/api/products',weight_list_by_version:'/api/weights',updated_at:'2026-12-21T00:00:00Z',
  target_mappings:{'vendor:vendor-long':{compute_platform_id:'cp-1',chip_code:'rk3588',chip_mappings:{'local-chip-1':'remote-env-1'},enabled:true}},
 };
 const publishPayload=()=>({ok:true,config:savedConfig,storage_sources:[],compute_platforms:[{computePlatformId:'cp-1',computePlatformName:'华东生产算力环境'}],
   chip_dictionary:{targets:['rk3588','ascend910b']},local_catalog:{revision:4,vendors:[{id:'vendor-long',name:'华东生产巡检平台'}],chips:[{id:'local-chip-1',name:'本地 RK3588',vendor_id:'vendor-long',sdk_code:'rknn',enabled:true}]},
   mapping_diagnostics:{vendors:{'vendor-long':{status:'BOUND',reason:'隔离已绑定'}}}});
 let mappingSave:any=null;
 await page.route('**/api/**',async route=>{
  const request=route.request(),url=new URL(request.url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/v63/external-algorithm-platform/config')return route.fulfill({json:{ok:true,config:{provider:'CHANG_LIAN',provider_name:'新畅联',base_url:'https://external.invalid',mode:'manual',enabled:true,sync_enabled:false,publish_enabled:true,last_synced_at:null,endpoints:{}}}});
  if(path==='/api/v64/external-publish/config'){
   if(request.method()==='PUT'){mappingSave=request.postDataJSON();savedConfig={...savedConfig,mapping_revision:mappingSave.expected_revision+1,target_mappings:mappingSave.target_mappings};return route.fulfill({json:publishPayload()});}
   if(request.method()==='GET')return route.fulfill({json:publishPayload()});
  }
  if(path==='/api/v63/external-algorithm-platform/interaction-logs/summary')return route.fulfill({json:{ok:true,summary:{hours:24,total:0,success:0,failed:0,unknown:0,avg_duration_ms:0}}});
  if(path==='/api/v63/external-algorithm-platform/interaction-logs')return route.fulfill({json:{ok:true,items:[]}});
  if(path==='/api/v63/external-algorithm-platform/sync-history')return route.fulfill({json:{ok:true,items:[]}});
  if(path==='/api/v63/external-algorithm-platform/projects/p/external-weights/status')return route.fulfill({json:{ok:true,project_id:'p',storage_configured:false,counts:{},items:[]}});
  if(path==='/api/v12/projects/p/publish/pending')return route.fulfill({json:{ok:true,items:[],total:0,page:1,page_size:20,has_next:false}});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/platform-integration?section=publish');
 const navigation=page.getByRole('navigation',{name:'平台对接分区'});
 await navigation.getByRole('button',{name:'发布与对账',exact:true}).click();
 await expect(page.getByRole('heading',{name:'交付映射配置',exact:true})).toBeVisible({timeout:30000});
 const row=page.locator('.el-table__row').filter({hasText:'华东生产巡检平台'}).first();
 await expect(row).toBeVisible();
 await expect(row).toContainText('已启用');
 await row.getByRole('button',{name:'编辑目标',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'编辑交付映射',exact:true});
 await expect(dialog).toBeVisible();
 await expect(dialog).toContainText('华东生产巡检平台');
 await expect(dialog).not.toContainText('保存时携带当前 revision');
 await expect(dialog).toContainText('华东生产算力环境');
 await expect(dialog.getByText('本地 RK3588',{exact:false})).toBeVisible();
 await dialog.getByText('技术标识',{exact:true}).click();
 await expect(dialog).toContainText('vendor:vendor-long');
 await dialog.getByRole('button',{name:'高级 JSON',exact:true}).click();
 await expect(dialog.getByRole('textbox',{name:'芯片绑定 JSON',exact:true})).toHaveValue(/"local-chip-1": "remote-env-1"/);
 await page.screenshot({path:info.outputPath('platform-delivery-mapping-edit-1440x900.png'),animations:'disabled'});
 await dialog.getByRole('button',{name:'保存映射',exact:true}).click();
 await expect(dialog).toBeHidden();
 expect(mappingSave).toMatchObject({expected_revision:7,expected_catalog_revision:4,target_mappings:{'vendor:vendor-long':{compute_platform_id:'cp-1',chip_code:'rk3588',chip_mappings:{'local-chip-1':'remote-env-1'},enabled:true}}});
 await expect(page.getByText('映射 vendor:vendor-long 的目标与芯片编码已保存。')).toBeVisible();
});
