import {chromium,expect,test,type Page} from '@playwright/test';
import {mkdtempSync,writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {createHash} from 'node:crypto';

async function assets(page:Page){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
}
const deployment={id:'job-1',target:'rknn',target_name:'RKNN',status:'done',stage:'finished',progress:100,
 task_id:'conv-task',task_status:'SUCCEEDED',durable_status:'SUCCEEDED',conversion_status:'completed',
 validation_status:'passed',numeric_status:'matched',publication_status:'recorded',runtime_verified:true,hardware_verified:true,
 source_name:'版本 V1',resource_name:'隔离转换资源',worker_id:'worker-1',
 created_at:'2026-11-24T08:00:00',started_at:'2026-11-24T08:01:00',finished_at:'2026-11-24T08:05:00',
 source_identity:{source_id:'source-1',sha256:'a'.repeat(64),algorithm_id:'a',version_id:'v'},
 params:{chip:'rk3588',precision:'fp16',sdk_version:'2.3.0',csc:'0'},
 requested_params:{chip:'rk3588',precision:'int8'},execution_evidence:{node_id:'node-1'},hardware_verification:{status:'verified',verified:true,chip:'rk3588'},
 outputs:[{file_name:'model.rknn',exists:true,sha256:'b'.repeat(64),size_mb:1.5,size_bytes:1572864,validation_status:'passed'}],
 outputs_truncated:false,error:null,message:null,resource_wait_reason:null};
const historyPage={ok:true,project_id:'p',algorithm_id:'a',version_id:'v',version:{id:'v',version_name:'版本 V1'},
 total:1,page:1,page_size:20,complete:true,filter_options:{status:['done'],target:['rknn'],chip:['rk3588'],precision:['fp16'],csc:['0']},
 diagnostics:[],items:[deployment]};

test('native conversion detail reads bound numeric history without creating validation',async({page})=>{
 await assets(page);
 const endpoint='/api/v39/projects/p/deploy/jobs/job-1';
 const recent={id:'nv_previous',conversion_job_id:'job-1',task:{task_id:'nv_previous',project_id:'p',kind:'MODEL_CONVERSION',status:'SUCCEEDED'},result:{verdict:'consistent',sample_count:3}};
 let historyReads=0;
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname;
  expect(route.request().method()).toBe('GET');
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path===endpoint)return route.fulfill({json:{...deployment,project_id:'p',source_trace:deployment.source_identity}});
  if(path===endpoint+'/log')return route.fulfill({contentType:'text/plain',body:'转换完成'});
  if(path===endpoint+'/numeric-validations'){
   historyReads++;
   return route.fulfill({json:{ok:true,items:[historyReads===1?recent:{...recent,conversion_job_id:'other'}]}});
  }
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/conversions/job-1');
 const qualitySummary=page.getByRole('region',{name:'质量准入摘要'});
 await expect(qualitySummary).toBeVisible();
 const progress=page.getByRole('region',{name:'转换任务进度'});
 await expect(progress.getByText('100%',{exact:true})).toHaveCount(1);
 await expect(progress.getByText('任务状态 已完成',{exact:true})).toHaveCount(0);
 await expect(progress.getByRole('progressbar',{name:'完成百分比'})).toHaveAttribute('aria-valuenow','100');
 await expect(qualitySummary.locator('.admission-status')).toContainText('正式交付准入');
 await expect(qualitySummary.locator('.admission-status')).toContainText('不允许（未满足正式交付准入）');
 await page.setViewportSize({width:1280,height:720});
 await page.screenshot({path:'../test-results/vue-catalog/conversion-detail-1280x720.png',fullPage:true,animations:'disabled'});
 const resultsTab=page.getByRole('tab',{name:'转换结果',exact:true});
 const logsTab=page.getByRole('tab',{name:'执行日志',exact:true});
 const qualityTab=page.getByRole('tab',{name:'质量验证',exact:true});
 await resultsTab.focus();
 await page.keyboard.press('ArrowLeft');
 await expect(logsTab).toBeFocused();
 await expect(logsTab).toHaveAttribute('aria-selected','true');
 await expect(page.getByRole('tabpanel',{name:'执行日志',exact:true})).toBeVisible();
 await page.screenshot({path:test.info().outputPath('conversion-log-keyboard-focus.png'),animations:'disabled'});
 await expect(page.getByRole('heading',{name:'源模型身份'})).toBeVisible();
 await expect(page.getByText('a'.repeat(64),{exact:true})).toBeVisible();
 await expect(page.locator('details.technical-disclosure').first()).not.toHaveAttribute('open','');
 expect(historyReads).toBe(0);
 await page.keyboard.press('Home');
 await expect(resultsTab).toBeFocused();
 await page.keyboard.press('ArrowRight');
 await expect(qualityTab).toBeFocused();
 await expect(resultsTab).toHaveAttribute('tabindex','-1');
 await page.keyboard.press('Tab');
 await expect(page.getByRole('tabpanel',{name:'质量验证',exact:true})).toBeFocused();
 await page.getByRole('button',{name:'读取数值验证历史'}).click();
 await expect(page.getByRole('row').filter({hasText:'nv_previous'})).toContainText('consistent');
 await page.getByRole('button',{name:'刷新数值验证历史'}).click();
 await expect(page.getByText('数值验证历史响应身份不一致',{exact:true})).toBeVisible();
 await expect(page.getByRole('row').filter({hasText:'nv_previous'})).toHaveCount(0);
});

test('native numeric validation sends the original multipart contract and recovers a lost receipt by ID after reload',async({page})=>{
 await assets(page);
 const endpoint='/api/v39/projects/p/deploy/jobs/job-1';
 let writes=0;
 let verificationId='',readbacks=0;
 await page.route('**/api/**',route=>{
  const request=route.request();
  const path=new URL(request.url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path===endpoint)return route.fulfill({json:{...deployment,project_id:'p',source_name:'frozen.pt',outputs:[{rel:'artifacts/model.onnx'}]}});
  if(path===endpoint+'/log')return route.fulfill({contentType:'text/plain',body:'转换完成'});
  if(path===endpoint+'/numeric-validations'&&request.method()==='POST'){
   expect(request.headers()['content-type']).toContain('multipart/form-data');
   expect(request.postData()).toContain('filename="sample.png"');
   expect(request.postData()).toContain('name="request_id"');
   expect(request.postData()).toContain('name="confidence"');
   expect(request.postData()).toContain('name="nms_iou"');
   const requestId=/name="request_id"\r\n\r\n([A-Za-z0-9_-]+)/.exec(request.postData()||'')?.[1];
   expect(requestId).toBeTruthy();
   verificationId='nv_'+createHash('sha256').update(`p:job-1:${requestId}`).digest('hex').slice(0,24);
   writes++;
   return route.abort();
  }
  if(path.startsWith(endpoint+'/numeric-validations/')&&request.method()==='GET'){
   expect(path.split('/').at(-1)).toBe(verificationId);
   readbacks++;
   return route.fulfill({json:{ok:true,id:verificationId,conversion_job_id:'job-1',
    task:{task_id:verificationId,project_id:'p',kind:'MODEL_CONVERSION',status:'SUCCEEDED'},
    result:{verdict:'consistent',raw_verdict:'consistent',detection_status:'unavailable',sample_count:1}}});
  }
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/conversions/job-1');
 await page.getByRole('tab',{name:'质量验证',exact:true}).click();
 await page.getByLabel('验证图片').setInputFiles({name:'sample.png',mimeType:'image/png',buffer:Buffer.from('fixture')});
 await page.getByRole('button',{name:'开始数值验证'}).click();
 expect(writes).toBe(0);
 await page.getByRole('button',{name:'确认发起验证'}).click();
 await expect(page.getByText('数值验证提交回执未知。')).toBeVisible();
 await page.reload();
 await page.getByRole('tab',{name:'质量验证',exact:true}).click();
 await expect.poll(()=>readbacks).toBe(1);
 await expect(page.getByRole('button',{name:'刷新验证报告'})).toBeVisible();
 await expect(page.getByText('unavailable',{exact:true})).toBeVisible();
 expect(verificationId).toMatch(/^nv_[a-f0-9]{24}$/);
 expect(writes).toBe(1);
});

test('native numeric validation resumes the same ordered samples on plain LAN HTTP',async({page})=>{
 await assets(page);
 const endpoint='/api/v39/projects/p/deploy/jobs/job-1';
 const validations=endpoint+'/numeric-validations';
 const files=['first','second'].map(text=>({name:text+'.png',mimeType:'image/png',buffer:Buffer.from(text)}));
 const digests=files.map(file=>createHash('sha256').update(file.buffer).digest('hex')).join(',');
 let writes=0,readbacks=0,requestId='',verificationId='';
 await page.route('**/api/**',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path===endpoint)return route.fulfill({json:{...deployment,project_id:'p',source_name:'frozen.pt',outputs:[{rel:'artifacts/model.onnx'}]}});
  if(path===endpoint+'/log')return route.fulfill({contentType:'text/plain',body:'转换完成'});
  if(path===validations&&request.method()==='POST'){
   const body=await new Response(request.postDataBuffer(),{headers:{'content-type':request.headers()['content-type']}}).formData();
   expect(body.get('sample_sha256')).toBe(digests);
   expect(body.get('confidence')).toBe('0.25');
   expect(body.get('nms_iou')).toBe('0.7');
   const supplied=String(body.get('request_id')||'');
   expect(supplied).toMatch(/^[A-Za-z0-9_-]{12,80}$/);
   if(writes===0){
    requestId=supplied;
    verificationId='nv_'+createHash('sha256').update(`p:job-1:${requestId}`).digest('hex').slice(0,24);
   }
   expect(supplied).toBe(requestId);
   writes++;
   if(writes===1)return route.abort();
   return route.fulfill({json:{ok:true,id:verificationId,conversion_job_id:'job-1',
    task:{task_id:verificationId,project_id:'p',kind:'MODEL_CONVERSION',status:'SUCCEEDED'},
    result:{verdict:'consistent',sample_count:2}}});
  }
  if(path===validations+'/by-request/'+requestId){
   readbacks++;
   return route.fulfill({status:404,json:{detail:'尚未登记'}});
  }
  if(path===validations)return route.fulfill({json:{ok:true,items:[]}});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('http://training.test/app/#/projects/p/conversions/job-1');
 await page.getByRole('tab',{name:'质量验证',exact:true}).click();
 await expect.poll(()=>page.evaluate(()=>globalThis.isSecureContext||!!crypto.subtle)).toBe(false);
 await page.getByLabel('验证图片').setInputFiles(files);
 await page.getByRole('button',{name:'开始数值验证'}).click();
 await page.getByRole('button',{name:'确认发起验证'}).click();
 await expect(page.getByText('数值验证提交回执未知。')).toBeVisible();
 await page.reload();
 await page.getByRole('tab',{name:'质量验证',exact:true}).click();
 await expect.poll(()=>readbacks).toBe(1);
 expect(writes).toBe(1);
 const original=page.getByLabel('按原顺序重选验证图片');
 const retry=page.getByRole('button',{name:'核对图片并重试原请求'});
 page.on('dialog',dialog=>dialog.accept());
 await original.setInputFiles([...files].reverse());
 await retry.click();
 await expect(page.getByText('图片内容或顺序与原请求不同')).toBeVisible();
 expect(writes).toBe(1);
 await original.setInputFiles(files);
 await retry.click();
 await expect(page.getByRole('button',{name:'刷新验证报告'})).toBeVisible();
 expect(writes).toBe(2);
});

test('native conversion stop requires confirmation and reads server state after a lost response',async({page})=>{
 await assets(page);
 const endpoint='/api/v39/projects/p/deploy/jobs/job-1';
 let stops=0;
 let stopped=false;
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path===endpoint+'/stop'){
   expect(route.request().method()).toBe('POST');
   stops++;
   return route.abort();
  }
  expect(route.request().method()).toBe('GET');
  if(path===endpoint)return route.fulfill({json:{...deployment,project_id:'p',source_id:'source-1',status:stopped?'stopped':'running'}});
  if(path===endpoint+'/log')return route.fulfill({contentType:'text/plain',body:'转换日志'});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/conversions/job-1');
 await page.getByRole('button',{name:'停止转换',exact:true}).click();
 const confirm=page.getByRole('dialog',{name:'停止转换'});
 await expect(confirm).toContainText('job-1');
 expect(stops).toBe(0);
 await confirm.getByRole('button',{name:'确认停止转换'}).click();
 await expect(page.getByText('停止回执未知。请刷新并核对当前任务状态。',{exact:true})).toBeVisible();
 await expect(page.getByRole('button',{name:'停止转换',exact:true})).toHaveCount(0);
 stopped=true;
 await page.getByRole('button',{name:'刷新',exact:true}).click();
 await expect(page.getByText('转换任务已停止',{exact:true})).toBeVisible();
 expect(stops).toBe(1);
});

test('native conversion history reuses the pilot read-only view against the v42 asset projection',async({page})=>{
 const writes:string[]=[];page.on('request',r=>{if(!['GET','HEAD'].includes(r.method()))writes.push(r.method()+' '+new URL(r.url()).pathname)});
 const offline={...deployment,id:'mm-offline',target:'cambricon',target_name:'寒武纪 MagicMind',status:'blocked_by_hardware',
  stage:'等待目标硬件验证',hardware_verified:false,runtime_verified:false,params:{chip:'mlu370-s4',precision:'fp16',sdk_version:'1.14.2'},
  outputs:[{...deployment.outputs[0],file_name:'mlu370-s4-fp16.mm_model'}]};
 await assets(page);
 await page.route('**/api/**',route=>{
  const url=new URL(route.request().url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v42/projects/p/algorithms/a/versions/v/deployments'){
   expect(url.searchParams.get('asset_view')).toBe('true');
   expect(url.searchParams.get('page')).toBe('1');
   expect(url.searchParams.get('page_size')).toBe('20');
   return route.fulfill({json:{...historyPage,total:2,items:[deployment,offline],
    filter_options:{...historyPage.filter_options,status:['done','blocked_by_hardware']}}});
  }
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/algorithms/a/versions/v/conversions?algorithm_name='+encodeURIComponent('算法 A')+'&version_name='+encodeURIComponent('版本 V1'));
 await expect(page.getByRole('heading',{name:'转换记录与诊断',exact:true})).toHaveText('转换记录与诊断');
 await expect(page.locator('.browse-context strong')).toHaveText('算法 A');
 const jobRow=(id:string)=>page.getByRole('row').filter({has:page.getByRole('button',{name:`查看转换${id}详情`,exact:true})});
 await expect(jobRow('job-1')).toBeVisible();
 await expect(jobRow('job-1')).toContainText('RKNN');
 const offlineRow=page.getByRole('row').filter({has:page.getByRole('button',{name:'查看转换mm-offline详情',exact:true})});
 await expect(offlineRow.getByText('硬件待验证',{exact:true})).toBeVisible();
 await expect(offlineRow.getByText('等待目标硬件验证',{exact:true})).toBeVisible();
 await expect(offlineRow.locator('.el-tag')).toHaveClass(/el-tag--warning/);
 await expect(page.getByText('共 2 条 · 当前版本范围',{exact:true})).toBeVisible();
 const statusFilter=page.getByRole('combobox',{name:'转换状态',exact:true});
 await page.locator('.el-select__wrapper').filter({has:statusFilter}).click();
 await expect(page.getByRole('option',{name:'硬件待验证',exact:true})).toBeVisible();
 await statusFilter.press('Escape');
 await page.screenshot({path:test.info().outputPath('conversion-history-hardware-pending.png'),animations:'disabled'});
 // T2-C: creation is native now; the read-only pilot list still owns the records.
   await expect(page.getByRole('button',{name:'新建转换',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'完整版本转换与验证',exact:true})).toHaveCount(0);
  await page.getByRole('button',{name:'查看转换job-1详情',exact:true}).click();
  await expect(page).toHaveURL(/\/app\/#\/projects\/p\/conversions\/job-1/);
  expect(writes).toEqual([]);
});

test('algorithm library keeps conversion creation and opens the matching version history',async({page},info)=>{
 await assets(page);
 let logReads=0;
 const algorithm={id:'a',name:'算法 A',algorithm_type:'yolo_ultralytics',source_type:'local',trainable:true,version_count:1,current_version_id:'v',current_version:{id:'v',version_name:'版本 V1'},editable:true};
 const version={id:'v',algorithm_id:'a',version_name:'版本 V1',training_status:'SUCCEEDED',framework:'ultralytics',has_model:true};
 await page.route('**/api/**',route=>{
  const url=new URL(route.request().url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{ok:true,project_id:'p',items:[algorithm],total:1,page:1,page_size:10,filter_options:{algorithm_type:['yolo_ultralytics'],industry:[]}}});
  if(path==='/api/v12/projects/p/algorithms/a')return route.fulfill({json:{ok:true,project_id:'p',algorithm,items:[version],total:1,page:1,page_size:20,versions_deferred:false}});
  if(path==='/api/v42/projects/p/algorithms/a/versions/v/deployments')return route.fulfill({json:historyPage});
  const job='/api/v39/projects/p/deploy/jobs/job-1';
  if(path===job)return route.fulfill({json:{...deployment,project_id:'p',source_trace:deployment.source_identity}});
  if(path===job+'/log'){logReads++;return route.fulfill({contentType:'text/plain',body:'转换完成'})}
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/algorithms');
 await page.getByRole('link',{name:'算法 A',exact:true}).click();
 const row=page.getByRole('row',{name:/版本 V1/});
 const historyButton=row.getByRole('button',{name:'转换',exact:true});
 await expect(historyButton).toBeVisible();
 await expect(row.getByRole('button',{name:'创建转换',exact:true})).toHaveCount(0);
 await historyButton.click();
 await expect(page).toHaveURL(/algorithms\?.*conversions=v/);
  const historyDialog=page.getByRole('dialog',{name:'转换记录',exact:true});
  await expect(historyDialog).toBeVisible();
  await expect(historyDialog.getByRole('button',{name:'新建转换',exact:true})).toBeVisible();
  const nativeJobRow=historyDialog.getByRole('row').filter({has:page.getByRole('button',{name:'查看转换job-1详情',exact:true})});
  await expect(nativeJobRow).toBeVisible();
  await expect(historyDialog.locator('.conversion-training-overview')).not.toHaveAttribute('open','');
  await page.setViewportSize({width:1440,height:900});
  await page.screenshot({path:info.outputPath('algorithm-library-conversion-history-1440x900.png'),animations:'disabled'});
  await historyDialog.getByRole('button',{name:'查看转换job-1详情',exact:true}).click();
  await expect(page).toHaveURL(/conversion_job=job-1/);
  await expect(page.getByRole('dialog',{name:'转换任务详情',exact:true})).toHaveCount(0);
  const inlineProgress=historyDialog.getByRole('region',{name:'转换任务进度'});
  await expect(inlineProgress).toBeVisible();
  await expect(inlineProgress.getByText('100%',{exact:true})).toHaveCount(1);
  await expect(historyDialog.getByRole('tab',{name:'转换结果',exact:true})).toBeVisible();
  expect(logReads).toBe(0);
  await page.screenshot({path:info.outputPath('algorithm-library-conversion-detail-1440x900.png'),animations:'disabled'});
  await historyDialog.getByRole('tab',{name:'执行日志',exact:true}).click();
  await expect(historyDialog.getByRole('heading',{name:'源模型身份',exact:true})).toBeVisible();
  await expect.poll(()=>logReads).toBe(1);
  await historyDialog.locator('details.technical-disclosure').filter({hasText:'查看转换日志'}).locator('summary').click();
  await expect(historyDialog.locator('pre.log')).toContainText('转换完成');
  await historyDialog.getByRole('button',{name:'查看转换job-1详情',exact:true}).click();
  await expect(page).not.toHaveURL(/conversion_job=job-1/);
  await expect(historyDialog.getByRole('button',{name:'查看转换job-1详情',exact:true})).toBeFocused();
  await expect(nativeJobRow).toBeVisible();
 });

test('algorithm library conversion history dialog binds the selected version and does not show the previous version records after switching',async({page})=>{
 await assets(page);
 const versions=[
  {id:'v',algorithm_id:'a',version_name:'版本 V1',training_status:'SUCCEEDED',framework:'ultralytics',has_model:true},
  {id:'v2',algorithm_id:'a',version_name:'版本 V2',training_status:'SUCCEEDED',framework:'ultralytics',has_model:true},
 ];
 const algorithm={id:'a',name:'算法 A',algorithm_type:'yolo_ultralytics',source_type:'local',trainable:true,version_count:2,
  current_version_id:'v2',current_version:{id:'v2',version_name:'版本 V2'},editable:true};
 const historyRequests:string[]=[];
 const versionPage=(versionId:string,versionName:string,jobId:string)=>({...historyPage,
  version_id:versionId,version:{id:versionId,version_name:versionName},total:1,
  items:[{...deployment,id:jobId,source_identity:{...deployment.source_identity,algorithm_id:'a',version_id:versionId}}]});
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{ok:true,project_id:'p',items:[algorithm],total:1,page:1,page_size:10,filter_options:{algorithm_type:['yolo_ultralytics'],industry:[]}}});
  if(path==='/api/v12/projects/p/algorithms/a')return route.fulfill({json:{ok:true,project_id:'p',algorithm,items:versions,total:2,page:1,page_size:20,versions_deferred:false}});
  if(path.startsWith('/api/v42/projects/p/algorithms/a/versions/')&&path.endsWith('/deployments')){
   const versionId=path.split('/').at(-2)!;
   historyRequests.push(versionId);
   return route.fulfill({json:versionId==='v'?versionPage('v','版本 V1','job-v'):versionPage('v2','版本 V2','job-v2')});
  }
  if(path==='/api/v42/projects/p/algorithms/a/training-totals')return route.fulfill({json:{project_id:'p',algorithm_id:'a',successful_training_count:1,total_epochs:10,training_material_count:1,unique_training_material_count:1,training_time_seconds:null}});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/algorithms');
 await page.getByRole('link',{name:'算法 A',exact:true}).click();
 const detailDialog=page.getByRole('dialog',{name:'算法 A',exact:true});
 await expect(detailDialog).toBeVisible();
 await detailDialog.getByRole('row',{name:/版本 V1/}).getByRole('button',{name:'转换',exact:true}).click();
 const historyDialog=page.getByRole('dialog',{name:'转换记录',exact:true});
 await expect(historyDialog).toBeVisible();
 await expect(page).toHaveURL(/algorithm=a&conversions=v$/);
 await expect(historyDialog.getByRole('button',{name:'查看转换job-v详情',exact:true})).toBeVisible();
 await expect(historyDialog.getByRole('button',{name:'查看转换job-v2详情',exact:true})).toHaveCount(0);
 await expect(historyDialog.locator('.conversion-record-identity strong')).toHaveText('a');
 await expect(historyDialog.locator('.conversion-record-identity span')).toHaveText('v');
 expect(historyRequests).toEqual(['v']);
 await historyDialog.getByRole('button',{name:'关闭',exact:true}).click();
 await expect(historyDialog).toBeHidden();
 await expect(page).not.toHaveURL(/conversions=/);
 await detailDialog.getByRole('row',{name:/版本 V2/}).getByRole('button',{name:'转换',exact:true}).click();
 await expect(historyDialog).toBeVisible();
 await expect(page).toHaveURL(/algorithm=a&conversions=v2$/);
 await expect(historyDialog.getByRole('button',{name:'查看转换job-v2详情',exact:true})).toBeVisible();
 await expect(historyDialog.getByRole('button',{name:'查看转换job-v详情',exact:true})).toHaveCount(0);
 await expect(historyDialog.locator('.conversion-record-identity strong')).toHaveText('a');
 await expect(historyDialog.locator('.conversion-record-identity span')).toHaveText('v2');
 expect(historyRequests).toEqual(['v','v2']);
});


test('imported external conversion pages reset to page one when the filter is submitted',async({page})=>{
 await assets(page);
 const imports=Array.from({length:40},(_,index)=>({
  id:`ext-${index+1}`,source:'changlian_import',status:'imported',algorithm_id:'a',version_id:'v',
  target:'onnx',format:'onnx',chip_code:'',file_name:`m${index+1}.onnx`,sha256:'a'.repeat(64),size_bytes:10,
  storage_status:'UPLOADED',available:true,external_version_id:'9001',external_weight_id:`w${index+1}`,
  external_created_at:'2026-11-30T02:00:00Z',
  created_at:`2026-12-01T00:${String(index%60).padStart(2,'0')}:00+00:00`,
 }));
 const requested:string[]=[];
 await page.route('**/api/**',route=>{
  const url=new URL(route.request().url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v42/projects/p/algorithms/a/versions/v/deployments'){
   const importPage=Number(url.searchParams.get('import_page')||'1');
   requested.push(`${url.searchParams.get('page')}|${url.searchParams.get('import_page')}`);
   const start=(importPage-1)*20;
   return route.fulfill({json:{...historyPage,
    version:{...historyPage.version,source_type:'EXTERNAL_IMPORT'},
    page:Number(url.searchParams.get('page')||'1'),
    external_imports:{items:imports.slice(start,start+20),total:imports.length,
     page:importPage,page_size:20,complete:true,has_more:start+20<imports.length}}});
  }
  if(path.endsWith('/versions/v/external-weights'))return route.fulfill({json:{items:[{
   weight_id:'w-failed',file_name:'unavailable.rknn',processing_status:'DOWNLOAD_FAILED',
   processing_label:'下载失败',processing_reason:'下载服务未返回文件',
  }]}});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/algorithms/a/versions/v/conversions?algorithm_name='+encodeURIComponent('算法 A')+'&version_name='+encodeURIComponent('版本 V1'));
 const section=page.locator('.conversion-imports');
 await expect(section).toBeVisible();
 await expect(section).not.toHaveAttribute('open','');
 await section.locator('summary').click();
 await expect(section.getByRole('row').filter({hasText:'m1.onnx'})).toContainText('9001 / w1');
 await expect(section.getByRole('row').filter({hasText:'m1.onnx'})).toContainText('2026-11-30T02:00:00Z');
 await expect(page.getByText(/unavailable\.rknn.*下载失败/)).toContainText('下载服务未返回文件');
 await expect.poll(()=>requested.at(-1)).toBe('1|1');
 // Walk to the second page of imported artifacts.
 await section.getByRole('button',{name:'下一页'}).click();
 await expect.poll(()=>requested.at(-1)).toBe('1|2');
 await expect(section).toContainText('第 2');
 // Submitting a filter must reset both pagers, not only the local one.
 await page.locator('.history-filters input[type=date]').first().fill('2026-12-01');
 await page.locator('.history-filters button[type=submit]').click();
 await expect.poll(()=>requested.at(-1)).toBe('1|1');
 await expect(section).toContainText('第 1');
});

test('conversion history shows recorded version facts and hides an empty imported artifacts area',async({page})=>{
 await assets(page);
 let releaseTotals!:()=>void;
 const totalsReady=new Promise<void>(resolve=>{releaseTotals=resolve});
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v42/projects/p/algorithms/a/training-totals')return totalsReady.then(()=>route.fulfill({json:{
   project_id:'p',algorithm_id:'a',successful_training_count:3,total_epochs:128,training_material_count:480,
   unique_training_material_count:350,training_time_seconds:null,
  }}));
  if(path==='/api/v42/projects/p/algorithms/a/versions/v/deployments')return route.fulfill({json:{...historyPage,
   version:{...historyPage.version,training_parameters:{epochs:80,imgsz:768,batch:16},training_lineage:{training_material_count:240,total_epochs:72}},
   external_imports:{items:[],total:0,page:1,page_size:20,has_more:false}}});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/algorithms/a/versions/v/conversions?algorithm_name='+encodeURIComponent('算法 A')+'&version_name='+encodeURIComponent('版本 V1'));
 const trainingOverview=page.locator('.conversion-training-overview');
 await expect(trainingOverview).not.toHaveAttribute('open','');
 await trainingOverview.locator('summary').click();
 const overview=page.getByRole('region',{name:'版本训练概况'});
 await expect(overview).toBeVisible();
 await expect(overview).toContainText('算法 A');
 await expect(overview).toContainText('版本 V1');
 await expect(overview).toContainText('累计训练次数未记录');
 await expect(overview).toContainText('累计训练轮次72');
 await expect(overview).toContainText('训练素材240');
 await expect(overview).toContainText('去重素材未记录');
 await expect(overview).toContainText('输入尺寸768');
 await expect(page.locator('.conversion-imports')).toHaveCount(0);
 const table=page.getByRole('region',{name:'版本转换记录列表'});
 await expect(table.getByRole('columnheader',{name:'目标 / 精度',exact:true})).toBeVisible();
 await expect(table.getByRole('columnheader',{name:'执行状态',exact:true})).toBeVisible();
 await expect(table.getByRole('columnheader',{name:'进度',exact:true})).toBeVisible();
 await expect(table).toContainText('4 分 0 秒');
 const totals=page.getByRole('region',{name:'整个算法累计训练'});
 await expect(totals).toHaveAttribute('aria-busy','true');
 releaseTotals();
 await expect(totals).toHaveAttribute('aria-busy','false');
 await expect(totals).toContainText('成功训练次数3 次');
 await expect(totals).toContainText('完成轮次128 轮');
 await expect(totals).toContainText('累计训练素材480 张');
 await expect(totals).toContainText('去重训练素材350 张');
 await expect(totals).toContainText('有效训练时长未记录');
});


test('conversion selectors preserve source identity and invalidate parameters when switching formats',async({page})=>{
 await assets(page);
 const sourceId='version::a::v';
 const root='/api/v39/projects/p/deploy';
 const algorithm={id:'a',name:'设备巡检',algorithm_type:'yolo_ultralytics',source_type:'local',trainable:true,version_count:1,current_version_id:'v',current_version:{id:'v',version_name:'版本 V1'},editable:true};
 const version={id:'v',algorithm_id:'a',version_name:'版本 V1',training_status:'SUCCEEDED',framework:'ultralytics',has_model:true};
 const resolved:Record<string,unknown>[]=[];
 const created:Record<string,unknown>[]=[];
 let lookups=0;
 let provider='changlian';
 let sourceReads=0;
 await page.route('**/api/**',route=>{
  const request=route.request(),url=new URL(request.url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider,user:{username:'operator'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{ok:true,project_id:'p',items:[algorithm],total:1,page:1,page_size:10}});
  if(path==='/api/v12/projects/p/algorithms/a')return route.fulfill({json:{ok:true,project_id:'p',algorithm,items:[version],total:1,page:1,page_size:20,versions_deferred:false}});
  if(path==='/api/v39/deploy/catalog')return route.fulfill({json:{
   templates:[{id:'tpl',name:'RKNN',adapter:'rockchip',implemented:true,advanced_fields:[]}],
   vendors:[{id:'rv',name:'瑞芯微',template_id:'tpl',enabled:true}],
   chips:[{id:'rk',name:'RK3588',vendor_id:'rv',sdk_code:'rk3588',enabled:true}],
   chip_capabilities:{rk:{allowed_precisions:['fp16','int8']}},
  }});
  if(path==='/api/v39/deploy/resources'){
   expect(url.searchParams.get('detect_missing')).toBe('false');
   return route.fulfill({json:{ok:true,items:[
    {id:'onnx',name:'ONNX CPU 导出',kind:'onnx',status:'ready'},
    {id:'rknn',name:'RKNN 工具链 · 生产线巡检与边缘推理适配环境（隔离验证）',kind:'rockchip',version:'2.3.0',status:'ready'},
    {id:'offline',name:'RKNN 备用环境',kind:'rockchip',status:'unavailable',message:'未安装对应 SDK'},
   ]}});
  }
  if(path===root+'/source-models'){
   sourceReads++;
   if(sourceReads===1)return route.fulfill({status:403,json:{detail:'源模型列表无权读取'}});
   return route.fulfill({json:{ok:true,items:[
    {id:sourceId,kind:'algorithm_version',label:'巡检检测模型',algorithm_name:'设备巡检',version_name:'版本 V1',framework:'Ultralytics',size_mb:12},
    {id:'version::a::v2',kind:'algorithm_version',label:'巡检检测模型',algorithm_name:'设备巡检',version_name:'版本 V2（补充夜间低照度样本与密集目标）',framework:'Ultralytics'},
   ]}});
  }
  if(path===root+'/resolve'){
   expect(request.method()).toBe('POST');
   const body=request.postDataJSON();
   resolved.push(body);
   return route.fulfill({json:{ready:true,status:'convertible',allowed_precisions:body.target==='rockchip'?['fp16','int8']:['fp32'],params:body.target==='rockchip'?{...body.params,precision:body.params.precision??'fp32',input_width:640}:{}}});
  }
  if(path.startsWith(root+'/jobs/by-request/')){
   expect(request.method()).toBe('GET');
   expect(decodeURIComponent(path.split('/').at(-1)!)).toBe(created[0].request_id);
   lookups++;
   return route.fulfill({json:{ok:true,found:false,pending:true}});
  }
  if(path===root+'/job-requests'&&request.method()==='POST'){
   const body=request.postDataJSON();
   return route.fulfill({json:{ok:true,state:'registered',project_id:'p',request_id:body.request_id,request_identity:'a'.repeat(64)}});
  }
  if(path===root+'/jobs'&&request.method()==='POST'){
   created.push(request.postDataJSON());
   return route.fulfill({status:429,body:'gateway response',contentType:'text/plain'});
  }
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 const conversionDialog=()=>page.getByRole('dialog',{name:'创建模型转换',exact:true});
 const combo=(name:string)=>conversionDialog().getByRole('combobox',{name,exact:true});
 const options=(name:string)=>page.getByRole('listbox',{name,exact:true});
 const trigger=(name:string)=>conversionDialog().locator('.el-select__wrapper').filter({has:page.getByRole('combobox',{name,exact:true})});
 async function expectSelectClosed(name:string){
  await expect(combo(name)).toHaveAttribute('aria-expanded','false');
  await expect(options(name)).toBeHidden();
 }
 async function closeSelect(name:string){
  await combo(name).press('Escape');
  await expectSelectClosed(name);
 }
 async function choose(field:string,option:string|RegExp){
  await trigger(field).click();
  await options(field).getByRole('option',{name:option}).click();
  await expectSelectClosed(field);
 }
 const evidence=process.env.MC_UI3E_EVIDENCE;
 async function capture(scene:string,opened?:string){
  if(!evidence)return;
  const initialViewport=page.viewportSize();
  for(const [width,height] of [[1280,720],[1440,900],[1920,1080]]){
   await page.setViewportSize({width,height});
   if(opened){
    await combo(opened).click();
    await expect(combo(opened)).toHaveAttribute('aria-expanded','true');
    await expect(options(opened)).toBeVisible();
    const bounds=await options(opened).boundingBox();
    expect(bounds).not.toBeNull();
    expect(bounds!.x).toBeGreaterThanOrEqual(0);
    expect(bounds!.x+bounds!.width).toBeLessThanOrEqual(width+1);
    expect(bounds!.y+bounds!.height).toBeLessThanOrEqual(height+1);
   }
   expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
   const submitBounds=await page.getByRole('button',{name:'创建转换任务',exact:true}).boundingBox();
   expect(submitBounds).not.toBeNull();
   expect(submitBounds!.y+submitBounds!.height).toBeLessThanOrEqual(height);
   const visible=await page.getByRole('button',{name:'创建转换任务',exact:true}).evaluate(el=>{
    const rect=el.getBoundingClientRect(),hit=document.elementFromPoint(rect.x+rect.width/2,rect.y+rect.height/2);
    return !!hit&&el.contains(hit);
   });
   expect(visible).toBe(true);
   await page.screenshot({path:resolve(evidence,scene+'-'+width+'x'+height+'.png'),animations:'disabled'});
   if(opened)await closeSelect(opened);
  }
  if(initialViewport)await page.setViewportSize(initialViewport);
 }
 await page.goto('/app/#/projects/p/algorithms');
 await page.getByRole('link',{name:'设备巡检',exact:true}).click();
 const launcher=page.getByRole('row',{name:/版本 V1/}).getByRole('button',{name:'转换',exact:true});
 await launcher.click();
 const records=page.getByRole('dialog',{name:'转换记录',exact:true});
 await expect(records).toBeVisible();
 await records.getByRole('button',{name:'新建转换',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'创建模型转换'});
 await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('heading',{name:'创建模型转换'})).toBeVisible();
   await expect(page).toHaveURL(/algorithms\?algorithm=a&conversions=v&convert_version=v/);
  // A rejected source read is a recoverable error, never the successful-empty state.
  const sourceFailure=dialog.getByRole('alert').filter({hasText:'源模型读取失败'});
  await expect(sourceFailure).toContainText('源模型列表无权读取');
  await expect(dialog.getByText('当前项目没有可转换的源模型。',{exact:true})).toHaveCount(0);
  await expect(combo('源模型')).toHaveCount(0);
  expect(sourceReads).toBe(1);
  await dialog.getByRole('button',{name:'重新读取',exact:true}).click();
  await expect(sourceFailure).toHaveCount(0);
  await expect(combo('源模型')).toBeVisible();
  await expect(trigger('源模型')).toContainText('巡检检测模型');
  await expect(trigger('源模型')).toContainText('版本 V1');
  expect(sourceReads).toBe(2);
  await combo('源模型').click();
 await combo('源模型').fill('低照度');
 await expect(page.getByRole('option',{name:/版本 V2/})).toBeVisible();
 await expect(page.getByRole('option',{name:/版本 V1/})).toHaveCount(0);
 await combo('源模型').press('Escape');
 // Element Plus clears a populated filter before Escape dismisses the list.
 await expect(combo('源模型')).toHaveValue('');
 await expect(combo('源模型')).toHaveAttribute('aria-expanded','true');
 const visibleSource=options('源模型').getByRole('option',{name:/版本 V1/});
 await expect(visibleSource).toBeVisible();
 await expect.poll(()=>visibleSource.evaluate(option=>{
  const menu=option.closest('.el-popper')?.getBoundingClientRect();
  const item=option.getBoundingClientRect();
  return !!menu&&item.left>=menu.left-1&&item.right<=menu.right+1;
 })).toBe(true);
 await closeSelect('源模型');
 await expect(dialog).toBeVisible();
 await expect(combo('源模型')).toBeFocused();
 await capture('source-expanded','源模型');
 await choose('目标格式',/RKNN/);
 await expect(combo('目标芯片')).toBeDisabled();
 await choose('目标厂商','瑞芯微');
 await trigger('目标芯片').click();
 await expect(options('目标芯片').getByRole('option',{name:'RK3588'})).toBeVisible();
 await trigger('转换资源').click();
 await expectSelectClosed('目标芯片');
 await expect(combo('转换资源')).toBeFocused();
 await expect(options('转换资源').getByRole('option',{name:/备用环境.*未安装对应 SDK/})).toBeDisabled();
 await closeSelect('转换资源');
 await choose('目标芯片','RK3588');
 await capture('resource-expanded','转换资源');
 await choose('转换资源',/工具链/);
 await choose('转换精度','INT8');
 await expect.poll(()=>resolved.at(-1)).toMatchObject({
  source_id:sourceId,target:'rockchip',resource_id:'rknn',params:{local_vendor_id:'rv',local_chip_id:'rk',precision:'int8'},
 });
 await expect(dialog.getByText('配置通过',{exact:true})).toBeVisible();
 await dialog.getByText('实际参数与技术详情',{exact:true}).click();
 await expect(dialog.getByRole('heading',{name:'实际转换参数'})).toBeVisible();
 await expect(dialog.getByRole('complementary',{name:'配置检查'})).toContainText('int8');
 await capture('resolved-rknn');
 await dialog.getByText('高级参数',{exact:true}).click();
 await page.getByRole('textbox',{name:'输入尺寸'}).fill('31');
 await expect(page.getByText(/尺寸必须为 32 的倍数/)).toBeVisible();
 const submit=page.getByRole('button',{name:'创建转换任务',exact:true});
 await expect(submit).toBeDisabled();
 await page.getByRole('textbox',{name:'输入尺寸'}).fill('640');
 await dialog.getByRole('button',{name:'关闭',exact:true}).click();
 await expect(dialog).toBeHidden();
 const newConversion=records.getByRole('button',{name:'新建转换',exact:true});
 await expect(newConversion).toBeFocused();
 await newConversion.click();
 await expect(dialog.getByRole('textbox',{name:'输入尺寸'})).toHaveValue('640');
 await page.getByRole('textbox',{name:'输入尺寸'}).clear();
 await choose('目标格式',/ONNX/);
 await expect(combo('目标芯片')).toHaveCount(0);
 await choose('转换资源','ONNX CPU 导出');
 await expect.poll(()=>resolved.at(-1)).toEqual({source_id:sourceId,target:'onnx',resource_id:'onnx',params:{}});
 await expect(dialog.getByText('配置通过',{exact:true})).toBeVisible();
 await expect(dialog.getByText('配置未通过',{exact:true})).toHaveCount(0);
 await capture('resolved-onnx');
 const confirmation=page.getByRole('checkbox',{name:/我已核对源模型/});
 await expect(confirmation).toBeEnabled();
 await dialog.getByText('我已核对源模型、转换资源和解析参数。',{exact:true}).click();
 await expect(confirmation).toBeChecked();
 await submit.click();
 await expect(page.getByText(/转换创建结果待核验：未收到有效回执/)).toBeVisible();
 await expect(submit).toBeDisabled();
 expect(created).toHaveLength(1);
 expect(created[0]).toMatchObject({source_id:sourceId,target:'onnx',resource_id:'onnx',params:{},request_id:expect.any(String)});
 const verify=dialog.getByRole('button',{name:'核验原请求',exact:true});
 await expect(verify).toBeVisible();
 await capture('receipt-unknown');
 provider='local';
 await verify.click();
 await expect(dialog.getByText(/登录账号已变化/)).toBeVisible();
 expect(lookups).toBe(0);
 provider='changlian';
 await verify.click();
 await expect(dialog.getByText('服务器正在准备该转换请求，请稍后继续核验。')).toBeVisible();
 expect(lookups).toBe(1);
 expect(created).toHaveLength(1);
});

test('conversion retry and verification keep original task A/V1 identity while entered from B/V2',async({page})=>{
 const root='/api/v39/projects/p/deploy';
 const sources=[
  {id:'version::a::v1',kind:'algorithm_version',label:'A 源模型',algorithm_id:'a',algorithm_name:'算法A',version_id:'v1',version_name:'版本 V1',framework:'Ultralytics',size_mb:12},
  {id:'version::b::v2',kind:'algorithm_version',label:'B 源模型',algorithm_id:'b',algorithm_name:'算法B',version_id:'v2',version_name:'版本 V2',framework:'Ultralytics',size_mb:12},
 ];
 let provider='local',phase='retry',posts:any[]=[],lookups=0,detailReads=0;
 const jobs=new Map<string,any>();
 const jobFor=(id:string,source:any,requestId='')=>({id,project_id:'p',source_id:source.id,source_name:source.label,request_id:requestId,
  source_trace:{source_id:source.id,algorithm_id:source.algorithm_id,version_id:source.version_id,sha256:'a'.repeat(64)},
  target:'onnx',resource_id:'onnx',status:'queued',stage:'等待启动',progress:0,created_at:'2026-12-31T00:00:00',updated_at:'2026-12-31T00:00:00'});
 const installRoutes=async()=>{
  await assets(page);
  await page.route('**/api/**',route=>{
   const request=route.request(),url=new URL(request.url()),path=url.pathname,method=request.method();
   if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider,user:{username:'operator'}}});
   if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
   if(path==='/api/system/version')return route.fulfill({json:{version:'fixture'}});
   if(path==='/api/v39/deploy/catalog')return route.fulfill({json:{templates:[],vendors:[],chips:[],chip_capabilities:{}}});
   if(path==='/api/v39/deploy/resources'||path===root+'/resources')return route.fulfill({json:{ok:true,items:[{id:'onnx',name:'ONNX CPU 导出',kind:'onnx',status:'ready'}]}});
   if(path===root+'/source-models')return route.fulfill({json:{ok:true,items:sources}});
   if(path===root+'/resolve')return route.fulfill({json:{ready:true,status:'convertible',allowed_precisions:['fp32'],params:{}}});
   if(path===root+'/job-requests'&&method==='POST'){
    const body=request.postDataJSON();
    return route.fulfill({json:{ok:true,state:'registered',project_id:'p',request_id:body.request_id,request_identity:'a'.repeat(64)}});
   }
   if(path===root+'/jobs'&&method==='POST'){
    const body=request.postDataJSON();posts.push(body);
    if(phase==='retry'&&posts.length===1)return route.fulfill({status:429,body:'gateway response',contentType:'text/plain'});
    if(phase==='verify'&&posts.length===3)return route.fulfill({status:429,body:'gateway response',contentType:'text/plain'});
    const created=jobFor('jobA',sources[0],body.request_id);
    jobs.set('jobA',created);
    return route.fulfill({json:{ok:true,job:created}});
   }
   if(path.startsWith(root+'/jobs/by-request/')){
    lookups++;
    const id=decodeURIComponent(path.split('/').at(-1)!);
    const expected=posts[2]?.request_id;
    if(id===expected){
     const found=jobFor('jobA-verify',sources[0],expected);
     jobs.set('jobA-verify',found);
     return route.fulfill({json:{ok:true,found:true,pending:false,job:found}});
    }
    return route.fulfill({json:{ok:true,found:false,pending:false}});
   }
   if(path===root+'/jobs/jobA'||path===root+'/jobs/jobA-verify'){
    detailReads++;
    const id=path.slice(root.length+'/jobs/'.length);
    return route.fulfill({json:jobs.get(id)||jobFor(id,sources[0])});
   }
   if(path.endsWith('/log'))return route.fulfill({body:'',contentType:'text/plain'});
   return route.fulfill({status:404,json:{detail:'unexpected '+path}});
  });
 };
 const submitOnCreatePage=async(algorithm:string,version:string)=>{
  await page.goto(`/app/#/projects/p/conversions/new?algorithm=${algorithm}&version=${version}`);
  const resourceCombo=page.getByRole('combobox',{name:'转换资源',exact:true});
  await resourceCombo.click();
  await page.getByRole('option',{name:/ONNX CPU 导出/}).click({timeout:5000});
  await expect(page.getByText('配置通过',{exact:true})).toBeVisible();
  const confirmation=page.getByRole('checkbox',{name:/我已核对源模型/});
  await page.locator('label.el-checkbox').filter({hasText:'我已核对源模型'}).click();
  await expect(confirmation).toBeChecked();
  await page.getByRole('button',{name:'创建转换任务',exact:true}).click();
 };
 await installRoutes();
 // Original submission on A/V1 loses its response; the receipt stays pending.
 await submitOnCreatePage('a','v1');
 await expect(page.getByText(/转换创建结果待核验/)).toBeVisible();
 expect(posts).toHaveLength(1);
 const originalRequestId=posts[0].request_id;
 // Enter B/V2; a changed account cannot use the old receipt.
 await page.goto('/app/#/projects/p/conversions/new?algorithm=b&version=v2');
 expect(page.url()).toContain('algorithm=b');
 await expect(page.getByRole('button',{name:'按原请求安全重试',exact:true})).toBeVisible();
 provider='changlian';
 await page.getByRole('button',{name:'按原请求安全重试',exact:true}).click();
 await expect(page.getByText(/登录账号已变化/)).toBeVisible();
 expect(posts).toHaveLength(1);
 // Restore the original account: retry uses the original request ID and lands on task A/V1.
 provider='local';
 await page.getByRole('button',{name:'按原请求安全重试',exact:true}).click();
 await expect(page).toHaveURL(/\/conversions\/jobA\?/);
 const retryQuery=new URL(page.url().split('#')[1]||'', 'http://local').searchParams;
 expect(retryQuery.get('algorithm')).toBe('a');
 expect(retryQuery.get('version')).toBe('v1');
 expect(retryQuery.get('algorithm_name')).toBe('算法A');
 expect(retryQuery.get('version_name')).toBe('版本 V1');
 expect(retryQuery.get('algorithm_name')).not.toContain('算法B');
 expect(posts[1].request_id).toBe(originalRequestId);
 expect(posts[1].source_id).toBe('version::a::v1');
 await expect(page.getByRole('heading',{name:/转换任务 jobA/})).toBeVisible();
 await expect(page.getByText(/算法 a · 版本 v1/)).toBeVisible();
 const back=page.getByRole('button',{name:'返回转换记录',exact:true});
 await expect(back).toBeVisible();
 await page.screenshot({path:resolve('../artifacts/test-runs/cl-r4-conversion-retry-source-identity.png'),animations:'disabled'});
 await back.click();
 await expect(page).toHaveURL(/algorithms\/a\/versions\/v1\/conversions/);
 await expect(page).not.toHaveURL(/algorithms\/b\/versions\/v2/);

 // Verify path (no second create POST): found original task also lands on the same A/V1 identity.
 phase='verify';
 await submitOnCreatePage('a','v1');
 await expect(page.getByText(/转换创建结果待核验/)).toBeVisible();
 expect(posts).toHaveLength(3);
 await page.goto('/app/#/projects/p/conversions/new?algorithm=b&version=v2');
 expect(page.url()).toContain('algorithm=b');
 await expect(page.getByRole('button',{name:'核验原请求',exact:true})).toBeVisible();
 await page.getByRole('button',{name:'核验原请求',exact:true}).click();
 await expect(page).toHaveURL(/\/conversions\/jobA-verify\?/);
 const verifyQuery=new URL(page.url().split('#')[1]||'', 'http://local').searchParams;
 expect(verifyQuery.get('algorithm')).toBe('a');
 expect(verifyQuery.get('version')).toBe('v1');
 expect(verifyQuery.get('algorithm_name')).toBe('算法A');
 expect(posts).toHaveLength(3);
 expect(lookups).toBeGreaterThanOrEqual(1);
 await expect(page.getByRole('heading',{name:/转换任务 jobA-verify/})).toBeVisible();

 // First-create success uses the same identity source and navigation.
 await submitOnCreatePage('a','v1');
 await expect(page).toHaveURL(/\/conversions\/jobA\?/);
 const firstQuery=new URL(page.url().split('#')[1]||'', 'http://local').searchParams;
 expect(firstQuery.get('algorithm')).toBe('a');
 expect(firstQuery.get('version')).toBe('v1');
 expect(firstQuery.get('algorithm_name')).toBe('算法A');
 expect(posts).toHaveLength(4);
 await expect(page.getByRole('heading',{name:/转换任务 jobA/})).toBeVisible();
});

test('source model read separates timeout, confirmed empty and unqualified version without substituting identity',async({page})=>{
 await assets(page);
 await page.clock.install();
 const root='/api/v39/projects/p/deploy';
 const wanted='version::a::v';
 let mode:'timeout'|'empty'|'blocked'='timeout',reads=0;
 let heldRoute:import('@playwright/test').Route|null=null;
 await page.route('**/api/**',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v39/deploy/catalog')return route.fulfill({json:{templates:[],vendors:[],chips:[]}});
  if(path==='/api/v39/deploy/resources')return route.fulfill({json:{ok:true,items:[]}});
  if(path===root+'/source-models'){
   reads++;
   if(mode==='timeout'){heldRoute=route;return;}
   if(mode==='blocked')return route.fulfill({json:{ok:true,items:[
    {id:'version::a::other',kind:'algorithm_version',label:'其他模型',algorithm_name:'设备巡检',version_name:'版本 V2'},
   ],blocked:[{id:wanted,algorithm_id:'a',version_id:'v',blocked_message:'该版本缺少合格的转换产物',blocked_action:'回到版本详情验证产物'}]}});
   return route.fulfill({json:{ok:true,items:[],blocked:[]}});
  }
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 const dialog=()=>page.locator('.conversion-workspace');
 await page.goto(`/app/#/projects/p/conversions/new?algorithm=a&version=v`);
 await expect(dialog()).toBeVisible();
 await expect(dialog().getByRole('status').filter({hasText:'正在读取源模型'})).toBeVisible();
 expect(reads).toBe(1);
 await page.clock.fastForward(31000);
 const sourceError=dialog().getByRole('alert').filter({hasText:'源模型读取超时'});
 await expect(sourceError).toContainText('请求超时');
 await expect(dialog().getByText('当前项目没有可转换的源模型。',{exact:true})).toHaveCount(0);
 await expect(dialog().getByRole('combobox',{name:'源模型',exact:true})).toHaveCount(0);
 if(heldRoute)await heldRoute.abort('timedout').catch(()=>{});
 mode='empty';
 await dialog().getByRole('button',{name:'重新读取',exact:true}).click();
 await expect(sourceError).toHaveCount(0);
 await expect(dialog().getByRole('alert').filter({hasText:'指定的源模型版本没有可转换的模型文件'})).toBeVisible();
 await expect(dialog().getByText('当前项目没有可转换的源模型。',{exact:true})).toHaveCount(0);
 expect(reads).toBe(2);
 await page.goto('/app/#/projects/p/conversions/new');
 await page.reload();
 await expect(dialog()).toBeVisible();
 await expect(dialog().getByText('当前项目没有可转换的源模型。',{exact:true})).toBeVisible();
 await expect(dialog().getByRole('button',{name:'重新读取',exact:true})).toHaveCount(0);
 expect(reads).toBe(3);
 mode='blocked';
 await page.goto(`/app/#/projects/p/conversions/new?algorithm=a&version=v`);
 await page.reload();
 await expect(dialog()).toBeVisible();
 await expect(dialog().getByRole('alert').filter({hasText:'该版本缺少合格的转换产物'})).toContainText('回到版本详情验证产物');
 await expect(dialog().getByRole('combobox',{name:'源模型',exact:true})).toHaveValue('');
 await expect(dialog().getByRole('option',{name:/版本 V2/})).toHaveCount(0);
 expect(reads).toBe(4);
});

function conversionStatusFixture(){
 const history={...historyPage,total:6,filter_options:{status:['done','running','queued','mystery_state'],target:['rknn'],chip:['rk3588'],precision:['fp16'],csc:['0']},items:[
  {...deployment,id:'job-success',status:'done',stage:'completed',progress:100,task_status:'SUCCEEDED'},
  {...deployment,id:'job-progress',status:'running',stage:'converting',progress:62,task_status:'RUNNING'},
  {...deployment,id:'job-unknown',status:'mystery_state',stage:'mystery_stage',progress:40},
  {...deployment,id:'job-no-progress',status:'queued',stage:'resource_waiting',progress:null},
  {...deployment,id:'job-zero',status:'queued',stage:'queued',progress:0},
  {...deployment,id:'job-missing',status:undefined,stage:undefined,progress:undefined},
 ]};
 return history as any;
}

async function routeConversionStatuses(page:Page,history:any){
 await page.route('**/api/**',route=>{
  const url=new URL(route.request().url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v42/projects/p/algorithms/a/versions/v/deployments'){
   expect(url.searchParams.get('asset_view')).toBe('true');
   expect(url.searchParams.get('page')).toBe('1');
   expect(url.searchParams.get('page_size')).toBe('20');
   return route.fulfill({json:history});
  }
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
}

test('conversion history shows Chinese execution state and verified stage names with raw evidence kept',async({page},info)=>{
 await assets(page);
 const history=conversionStatusFixture();await routeConversionStatuses(page,history);
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/algorithms/a/versions/v/conversions?algorithm_name='+encodeURIComponent('算法 A')+'&version_name='+encodeURIComponent('版本 V1'));
 await expect(page.getByRole('heading',{name:'转换记录与诊断',exact:true})).toBeVisible();
 const row=(id:string)=>page.getByRole('row').filter({has:page.getByRole('button',{name:`查看转换${id}详情`,exact:true})});
 const statusCell=(id:string)=>row(id).locator('.el-tag').locator('xpath=ancestor::td[1]');
 const progressCell=(id:string)=>row(id).locator('td').filter({hasText:/%|未提供/}).last();
 await expect(statusCell('job-success')).toContainText('已完成');
 const progress=statusCell('job-progress');
 await expect(progress.locator('.el-tag')).toHaveText('执行中');
 await expect(progress).toContainText('转换中');
 await expect(progressCell('job-progress')).toContainText('62%');
 const unknown=statusCell('job-unknown');
 await expect(unknown.locator('.el-tag')).toHaveText('状态待核验');
 await expect(unknown.locator('.el-tag')).toHaveAttribute('title','mystery_state');
 await expect(unknown.locator('span[title="mystery_stage"]')).toHaveText('阶段待核验');
 await expect(unknown).toContainText('阶段待核验');
 await expect(progressCell('job-unknown')).toContainText('40%');
 await expect(statusCell('job-no-progress')).toContainText('等待资源');
 await expect(progressCell('job-no-progress')).toContainText('未提供');
 await expect(statusCell('job-zero')).toContainText('排队中');
 await expect(progressCell('job-zero')).toContainText('0%');
 const missing=statusCell('job-missing');
 await expect(missing.locator('.el-tag')).toHaveText('未提供');
 await expect(missing.locator('.browse-secondary')).toHaveText('未提供');
 await expect(page.getByRole('button',{name:'查看转换job-success详情',exact:true})).toBeVisible();
 await expect(page.getByRole('button',{name:'更多操作：job-success',exact:true})).toBeVisible();
 await page.locator('.history-filters .el-select').first().click();
 await expect(page.getByRole('option',{name:'mystery_state',exact:true})).toBeVisible();
 await page.getByRole('option',{name:'mystery_state',exact:true}).click();
 const request=page.waitForRequest(req=>new URL(req.url()).pathname==='/api/v42/projects/p/algorithms/a/versions/v/deployments'&&new URL(req.url()).searchParams.get('status')==='mystery_state');
 await page.getByRole('button',{name:'查询记录',exact:true}).click();
 const sent=new URL((await request).url());
 expect(sent.searchParams.get('asset_view')).toBe('true');expect(sent.searchParams.get('page')).toBe('1');expect(sent.searchParams.get('page_size')).toBe('20');
 expect(sent.searchParams.get('status')).toBe('mystery_state');
 await page.screenshot({path:info.outputPath('conversion-history-statuses-1440x900.png'),animations:'disabled'});
});

test('conversion history row actions stay reachable and row menu opens at real Chrome 150 percent zoom',async({},info)=>{
 test.setTimeout(60_000);
 const directory=mkdtempSync(join(tmpdir(),'conversion-history-real-zoom-'));
 const context=await chromium.launchPersistentContext(join(directory,'profile'),{channel:'chrome',viewport:{width:1280,height:720}});
 try{
  const page=context.pages()[0];const settings=await context.newPage();
  await settings.goto('chrome://settings/appearance',{waitUntil:'domcontentloaded'});
  await settings.evaluate(value=>chrome.settingsPrivate.setDefaultZoom(value),1.5);
  await expect.poll(()=>page.evaluate(()=>devicePixelRatio)).toBe(1.5);
  await expect.poll(async()=>Math.abs(await page.evaluate(()=>innerWidth)-1280/1.5)).toBeLessThan(1);
  await assets(page);await routeConversionStatuses(page,conversionStatusFixture());
  await page.goto('http://127.0.0.1:8027/app/#/projects/p/algorithms/a/versions/v/conversions?algorithm_name='+encodeURIComponent('算法 A')+'&version_name='+encodeURIComponent('版本 V1'));
  await expect(page.getByRole('heading',{name:'转换记录与诊断',exact:true})).toBeVisible({timeout:30000});
  const menuButton=page.getByRole('button',{name:'更多操作：job-success',exact:true});
  await menuButton.evaluate(element=>element.scrollIntoView({block:'center',inline:'nearest'}));
  await expect(menuButton).toBeInViewport();
  await menuButton.click();
  const visibleMenu=page.locator('[role="menu"]:visible');
  await expect(visibleMenu).toHaveCount(1);
  const menuItems=visibleMenu.getByRole('menuitem');
  await expect(menuItems.getByText('任务日志',{exact:true})).toBeVisible();
  const menuBox=await visibleMenu.boundingBox();
  const triggerBox=await menuButton.boundingBox();
  expect(triggerBox).not.toBeNull();
  const itemBoxes=await menuItems.evaluateAll(nodes=>nodes.map(node=>{
    const r=node.getBoundingClientRect();
    return {left:r.left,top:r.top,right:r.right,bottom:r.bottom,width:r.width,height:r.height};
  }));
  expect(menuBox).not.toBeNull();
  const viewport=await page.evaluate(()=>({width:innerWidth,height:innerHeight,dpr:devicePixelRatio,scrollX,scrollY,documentWidth:document.documentElement.scrollWidth}));
  const within=(box:{left:number;top:number;right:number;bottom:number})=>
    box.left>=0&&box.top>=0&&box.right<=viewport.width+1&&box.bottom<=viewport.height+1;
  writeFileSync(info.outputPath('conversion-history-row-menu-150pct-geometry.json'),JSON.stringify({
    viewport,trigger:triggerBox,menu:menuBox,items:itemBoxes,
  },null,2));
  expect(viewport.dpr).toBe(1.5);
  expect(viewport.documentWidth).toBeLessThanOrEqual(viewport.width+1);
  expect(within({left:triggerBox!.x,top:triggerBox!.y,right:triggerBox!.x+triggerBox!.width,bottom:triggerBox!.y+triggerBox!.height})).toBe(true);
  expect(within({left:menuBox!.x,top:menuBox!.y,right:menuBox!.x+menuBox!.width,bottom:menuBox!.y+menuBox!.height})).toBe(true);
  expect(itemBoxes.length).toBeGreaterThan(0);
  expect(itemBoxes.every(within)).toBe(true);
  await expect(menuItems.first()).toBeInViewport();
  await expect(menuItems.last()).toBeInViewport();
  const screenshotSession=await context.newCDPSession(page);
  const screenshot=await screenshotSession.send('Page.captureScreenshot',{
    format:'png',fromSurface:true,captureBeyondViewport:false,
  });
  await screenshotSession.detach();
  writeFileSync(info.outputPath('conversion-history-row-menu-150pct-1280x720.png'),Buffer.from(screenshot.data,'base64'));
  const detailItem=menuItems.getByText('任务日志',{exact:true});
  const detailBox=await detailItem.boundingBox();
  expect(detailBox).not.toBeNull();
  await page.mouse.click(detailBox!.x+detailBox!.width/2,detailBox!.y+detailBox!.height/2);
  await expect(page).toHaveURL(/\/app\/#\/projects\/p\/conversions\/job-success\?.*conversion_detail_tab=logs/);
 }finally{await context.close();}
});

const inlineAlgorithm={id:'a',name:'算法 A',algorithm_type:'yolo_ultralytics',source_type:'local',trainable:true,version_count:1,current_version_id:'v',current_version:{id:'v',version_name:'版本 V1'},editable:true};
const inlineVersion={id:'v',algorithm_id:'a',version_name:'版本 V1',training_status:'SUCCEEDED',framework:'ultralytics',has_model:true,training_job_id:'t'};
const inlineGlobalRoutes=async(page:Page,options:{onApi?:(route:any,url:URL,path:string)=>boolean|Promise<boolean|void>|void;history?:Record<string,unknown>}={})=>{
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url()),path=url.pathname;
  if(options.onApi&&await options.onApi(route,url,path))return;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{ok:true,project_id:'p',items:[inlineAlgorithm],total:1,page:1,page_size:10,filter_options:{algorithm_type:['yolo_ultralytics'],industry:[]}}});
  if(path==='/api/v12/projects/p/algorithms/a'){
   if(url.searchParams.get('version_id'))return route.fulfill({json:{ok:true,project_id:'p',algorithm_id:'a',version:{...inlineVersion,training_lineage:{task_id:'t',snapshot_id:'snap-1'}},artifacts:{items:[],total:0,truncated:false}}});
   return route.fulfill({json:{ok:true,project_id:'p',algorithm:inlineAlgorithm,items:[inlineVersion],total:1,page:1,page_size:20,versions_deferred:false}});
  }
  if(path==='/api/v42/projects/p/algorithms/a/training-totals')return route.fulfill({json:{project_id:'p',algorithm_id:'a',successful_training_count:2,total_epochs:80,training_material_count:200,unique_training_material_count:180,training_time_seconds:null}});
  if(path==='/api/v42/projects/p/algorithms/a/versions/v/deployments')return route.fulfill({json:{...historyPage,items:[deployment],total:1,...(options.history||{})}});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
};
const inlineJob=(id:string,overrides:Record<string,unknown>={})=>({...deployment,id,project_id:'p',source_trace:{source_id:'source-1',sha256:'a'.repeat(64),algorithm_id:'a',version_id:'v'},...overrides});
async function openAlgorithmConversionDialog(page:Page){
 await page.goto('/app/#/projects/p/algorithms');
 await page.getByRole('link',{name:'算法 A',exact:true}).click();
 await page.getByRole('row',{name:/版本 V1/}).getByRole('button',{name:'转换',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'转换记录',exact:true});
 await expect(dialog).toBeVisible();
 return dialog;
}
async function captureHistoryEvidence(page:Page,name:string){
 const directory=process.env.CONVERSION_HISTORY_EVIDENCE_DIR;
 if(!directory)return;
 const initial=page.viewportSize();
 for(const viewport of [{width:1440,height:900},{width:1366,height:768}]){
  await page.setViewportSize(viewport);
  await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>resolve(null))));
  await page.screenshot({path:join(resolve(directory),`${name}-${viewport.width}x${viewport.height}.png`),animations:'disabled'});
 }
 if(initial)await page.setViewportSize(initial);
}

test('embedded conversion record expands tasks inline with lazy logs, failure summary, outputs and recoverable focus',async({page})=>{
 await assets(page);
 const jobs:Record<string,any>={
  'job-run':inlineJob('job-run',{status:'running',stage:'converting',progress:35,task_status:'RUNNING',message:'正在转换',error:null,started_at:'2026-11-24T08:01:00',finished_at:null,outputs:[]}),
  'job-fail':inlineJob('job-fail',{status:'failed',stage:'failed',progress:60,task_status:'FAILED',hardware_verified:false,error:'SOPHON_TRANSFORM_NUMERIC_FAILED: 坐标最大误差超过预算',message:null,started_at:'2026-11-24T08:01:00',finished_at:'2026-11-24T08:03:00',outputs:[]}),
  'job-done':inlineJob('job-done',{status:'done',stage:'finished',progress:100,task_status:'SUCCEEDED',outputs:[
    {name:'model.rknn',rel:'artifacts/model.rknn',exists:true,sha256:'b'.repeat(64),size_mb:1.5,size_bytes:1572864,validation_status:'passed'},
    {name:'README.md',rel:'README.md',exists:true,sha256:'c'.repeat(64),size_mb:0.1,size_bytes:100,validation_status:'recorded'},
  ]}),
  'job-zero':inlineJob('job-zero',{status:'queued',stage:'queued',progress:0,task_status:'QUEUED',started_at:null,finished_at:null,outputs:[]}),
  'job-wait':inlineJob('job-wait',{status:'queued',stage:'resource_waiting',progress:null,task_status:'QUEUED',resource_wait_reason:'等待 RKNN 资源',started_at:null,finished_at:null,outputs:[]}),
 };
 const summaryItems=()=>Object.values(jobs).map(row=>({...row,outputs:row.id==='job-done'?[
   {file_name:'model.rknn',exists:true,sha256:'b'.repeat(64),size_mb:1.5,size_bytes:1572864,validation_status:'passed'},
   {file_name:'README.md',exists:true,sha256:'c'.repeat(64),size_mb:0.1,size_bytes:100,validation_status:'recorded'},
 ]:[]}));
 const logReads:Record<string,number>={};let stopPosts=0;
 await inlineGlobalRoutes(page,{onApi:(route,url,path)=>{
  const prefix='/api/v39/projects/p/deploy/jobs/';
  if(!path.startsWith(prefix))return false;
  const rest=path.slice(prefix.length),id=rest.split('/')[0];
  if(rest.endsWith('/stop')&&route.request().method()==='POST'){
   stopPosts++;
   jobs[id]={...jobs[id],status:'stopped',stage:'stopped',task_status:'CANCELLED',finished_at:'2026-11-24T08:05:00'};
   return route.fulfill({json:{ok:true}}).then(()=>true);
  }
  if(rest.endsWith('/log')){logReads[id]=(logReads[id]||0)+1;return route.fulfill({contentType:'text/plain',body:`日志 ${id} 完成`}).then(()=>true)}
  if(jobs[id])return route.fulfill({json:jobs[id]}).then(()=>true);
  return false;
 },history:{get filter_options(){return historyPage.filter_options},get items(){return summaryItems()},get total(){return summaryItems().length}}});
 await page.setViewportSize({width:1440,height:900});
 const dialog=await openAlgorithmConversionDialog(page);
 await expect(page.getByRole('dialog',{name:'转换任务详情',exact:true})).toHaveCount(0);
 await expect(dialog.getByRole('columnheader',{name:'目标 / 精度',exact:true})).toBeVisible();
 await expect(dialog.getByRole('columnheader',{name:'执行状态',exact:true})).toBeVisible();
 await expect(dialog.getByRole('columnheader',{name:'进度',exact:true})).toBeVisible();
 await expect(dialog.getByRole('columnheader',{name:'执行耗时 / 资源',exact:true})).toBeVisible();
 const row=(id:string)=>dialog.getByRole('row').filter({has:page.getByRole('button',{name:`查看转换${id}详情`,exact:true})});
 await expect(row('job-run').getByText('35%',{exact:true})).toBeVisible();
 await expect(row('job-run').getByRole('progressbar')).toHaveAttribute('aria-valuenow','35');
 await expect(row('job-zero').getByText('0%',{exact:true})).toBeVisible();
 await expect(row('job-wait')).toContainText('未提供');
 await expect(row('job-wait').getByRole('progressbar')).toHaveCount(0);
 await expect(row('job-fail')).toContainText('SOPHON_TRANSFORM_NUMERIC_FAILED');
 await expect(dialog.locator('.conversion-training-overview')).not.toHaveAttribute('open','');
 await expect(dialog.locator('.conversion-record-head')).not.toContainText('项目 p');
 await captureHistoryEvidence(page,'conversion-list-first-screen');
 await dialog.locator('.conversion-training-overview summary').click();
 await expect(dialog.getByRole('region',{name:'版本训练概况'})).toContainText('项目 p');
 await expect(dialog.getByRole('region',{name:'整个算法累计训练'})).toContainText('成功训练次数2 次');
 await row('job-run').getByRole('button',{name:'查看转换job-run详情',exact:true}).click();
 await expect(page).toHaveURL(/conversion_job=job-run/);
 await expect(dialog.locator('.conversion-detail-panel.embedded')).toHaveCount(1);
 let inline=dialog.locator('.conversion-detail-panel.embedded');
 await expect(inline.getByRole('region',{name:'转换任务进度'})).toContainText('35%');
 await expect(inline.getByRole('button',{name:'停止转换',exact:true})).toBeVisible();
 expect(logReads['job-run']||0).toBe(0);
 await captureHistoryEvidence(page,'conversion-running-expanded');
 await inline.getByRole('button',{name:'停止转换',exact:true}).click();
 const stopDialog=page.getByRole('dialog',{name:'停止转换',exact:true});
 await expect(stopDialog).toBeVisible();
 await page.keyboard.press('Escape');
 await expect(stopDialog).toHaveCount(0);
 await expect(inline).toBeVisible();
 await expect(dialog).toBeVisible();
 await inline.getByRole('button',{name:'停止转换',exact:true}).click();
 await stopDialog.getByRole('button',{name:'确认停止转换',exact:true}).click();
 await expect.poll(()=>stopPosts).toBe(1);
 await expect(inline.getByText('转换任务已停止',{exact:true})).toBeVisible();
 await expect(inline.getByRole('button',{name:'停止转换',exact:true})).toHaveCount(0);
 await expect(row('job-run')).toContainText('已停止');
 await row('job-fail').getByRole('button',{name:'查看转换job-fail详情',exact:true}).click();
 await expect(page).toHaveURL(/conversion_job=job-fail/);
 await expect(dialog.locator('.conversion-detail-panel.embedded')).toHaveCount(1);
 inline=dialog.locator('.conversion-detail-panel.embedded');
 await expect(inline.getByText(/转换错误：SOPHON_TRANSFORM_NUMERIC_FAILED/)).toBeVisible();
 await expect(inline.getByText('没有提供产物证据，不能据此生成下载链接。',{exact:true})).toBeVisible();
 expect(logReads['job-fail']||0).toBe(0);
 await inline.getByRole('tab',{name:'执行日志',exact:true}).click();
 await expect.poll(()=>logReads['job-fail']||0).toBe(1);
 await inline.locator('details.technical-disclosure').filter({hasText:'查看转换日志'}).locator('summary').click();
 await expect(inline.locator('pre.log')).toContainText('日志 job-fail 完成');
 await captureHistoryEvidence(page,'conversion-failure-log');
 await row('job-done').getByRole('button',{name:'查看转换job-done详情',exact:true}).click();
 await expect(page).toHaveURL(/conversion_job=job-done/);
 inline=dialog.locator('.conversion-detail-panel.embedded');
 const download=inline.getByRole('link',{name:'归档下载',exact:true});
 await expect(download).toHaveCount(1);
 await expect(download).toHaveAttribute('href',/job-done\/artifact\?rel=artifacts%2Fmodel\.rknn/);
 await expect(inline.getByRole('row').filter({hasText:'README.md'}).getByRole('link')).toHaveCount(0);
 await captureHistoryEvidence(page,'conversion-terminal-result');
 for(const viewport of [{width:1440,height:900},{width:1366,height:768}]){
  await page.setViewportSize(viewport);
  const box=await dialog.boundingBox();
  expect(box).not.toBeNull();
  expect(box!.x).toBeGreaterThanOrEqual(0);
  expect(box!.y).toBeGreaterThanOrEqual(0);
  expect(box!.x+box!.width).toBeLessThanOrEqual(viewport.width+1);
  expect(box!.y+box!.height).toBeLessThanOrEqual(viewport.height+1);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)).toBe(true);
  const body=dialog.locator('.el-dialog__body');
  expect(await body.evaluate(el=>el.scrollWidth<=el.clientWidth+1)).toBe(true);
  await body.evaluate(el=>{el.scrollTop=0});
  await expect(dialog.locator('.el-dialog__headerbtn')).toBeVisible();
  await expect(dialog.getByRole('button',{name:'新建转换',exact:true})).toBeInViewport();
 }
 await page.setViewportSize({width:1440,height:900});
 await inline.getByRole('tab',{name:'转换结果',exact:true}).focus();
 await page.keyboard.press('Escape');
 await expect(page).not.toHaveURL(/conversion_job=job-done/);
 await expect(dialog).toBeVisible();
 await expect(row('job-done').getByRole('button',{name:'查看转换job-done详情',exact:true})).toBeFocused();
 await page.keyboard.press('Escape');
 await expect(dialog).not.toBeVisible();
 await expect(page.getByRole('row',{name:/版本 V1/}).getByRole('button',{name:'转换',exact:true})).toBeFocused();
});

test('embedded conversion polling follows server state, stops after terminal and keeps last trusted snapshot on failure',async({page})=>{
 test.setTimeout(45_000);
 await assets(page);
 let job:any=inlineJob('job-live',{status:'queued',stage:'resource_waiting',progress:null,task_status:'QUEUED',resource_wait_reason:'等待 RKNN 资源',started_at:null,finished_at:null,outputs:[]});
 let jobReads=0,listReads=0,stopPosts=0,failJobReads=false;
 const summary=()=>({...job,outputs:[]});
 await inlineGlobalRoutes(page,{onApi:(route,url,path)=>{
  if(path==='/api/v42/projects/p/algorithms/a/versions/v/deployments'){listReads++;return route.fulfill({json:{...historyPage,items:[summary()],total:1}}).then(()=>true)}
  const prefix='/api/v39/projects/p/deploy/jobs/job-live';
  if(path===prefix){
   jobReads++;
   if(failJobReads)return route.fulfill({status:503,json:{detail:'任务读取失败'}}).then(()=>true);
   return route.fulfill({json:job}).then(()=>true);
  }
  if(path===prefix+'/stop'&&route.request().method()==='POST'){
   stopPosts++;
   job={...job,status:'stopped',stage:'stopped',progress:35,task_status:'CANCELLED',finished_at:'2026-11-24T08:05:00'};
   return route.fulfill({json:{ok:true}}).then(()=>true);
  }
  if(path===prefix+'/log')return route.fulfill({contentType:'text/plain',body:'live log'}).then(()=>true);
  if(path===prefix+'/numeric-validations')return route.fulfill({json:{ok:true,items:[]}}).then(()=>true);
  return false;
 }});
 const dialog=await openAlgorithmConversionDialog(page);
 const row=dialog.getByRole('row').filter({has:page.getByRole('button',{name:'查看转换job-live详情',exact:true})});
 await expect(row).toContainText('等待资源');
 await row.getByRole('button',{name:'查看转换job-live详情',exact:true}).click();
 const panel=()=>dialog.locator('.conversion-detail-panel.embedded');
 await expect(panel().getByRole('region',{name:'转换任务进度'})).toContainText('等待资源');
 await expect(panel().locator('.progress-percent')).toHaveText('未提供');
 await expect(panel().getByRole('progressbar')).toHaveCount(0);
 job={...job,status:'running',stage:'converting',progress:35,task_status:'RUNNING',started_at:'2026-11-24T08:01:00'};
 await expect.poll(()=>panel().locator('.progress-percent').innerText(),{timeout:7000}).toBe('35%');
 await expect(panel().getByRole('progressbar')).toHaveAttribute('aria-valuenow','35');
 failJobReads=true;
 await panel().getByRole('button',{name:'刷新任务',exact:true}).click();
 await expect(panel().getByText('任务读取失败',{exact:true})).toBeVisible();
 await expect(panel().getByText('以下为上次成功读取的快照，不能作为最新状态。',{exact:true})).toBeVisible();
 await expect(panel().locator('.progress-percent')).toHaveText('35%');
 failJobReads=false;
 await panel().getByRole('button',{name:'刷新任务',exact:true}).click();
 await expect(panel().getByText('任务读取失败',{exact:true})).toHaveCount(0);
 await expect(panel().locator('.progress-percent')).toHaveText('35%');
 await panel().getByRole('button',{name:'停止转换',exact:true}).click();
 await page.getByRole('dialog',{name:'停止转换',exact:true}).getByRole('button',{name:'确认停止转换',exact:true}).click();
 await expect.poll(()=>stopPosts).toBe(1);
 await expect(panel().getByText('转换任务已停止',{exact:true})).toBeVisible();
 await expect(panel().getByRole('button',{name:'停止转换',exact:true})).toHaveCount(0);
 await expect(row).toContainText('已停止');
 await page.waitForTimeout(3500);
 const readsAfterTerminal=jobReads,listReadsAfterTerminal=listReads;
 await page.waitForTimeout(3500);
 expect(jobReads).toBe(readsAfterTerminal);
 expect(listReads).toBe(listReadsAfterTerminal);
});

test('embedded conversion drops a late response from the previous task and validates off-page deep links by project and version',async({page})=>{
 test.setTimeout(45_000);
 await assets(page);
 const lateJob=inlineJob('job-a',{status:'failed',stage:'failed',progress:60,task_status:'FAILED',error:'旧任务失败原因不应覆盖',outputs:[]});
 const liveJob=inlineJob('job-b',{status:'running',stage:'converting',progress:42,task_status:'RUNNING',outputs:[]});
 const offJob=inlineJob('job-off',{status:'done',stage:'finished',progress:100,task_status:'SUCCEEDED',outputs:[{name:'model.rknn',rel:'artifacts/model.rknn',exists:true}]});
 const foreignJob=inlineJob('job-foreign',{status:'failed',stage:'failed',progress:20,task_status:'FAILED',error:'foreign',source_trace:{source_id:'source-1',sha256:'a'.repeat(64),algorithm_id:'a',version_id:'v2'},outputs:[]});
 let visibleItems:any[]=[liveJob,lateJob];
 let releaseLate!:()=>void;
 const lateGate=new Promise<void>(resolve=>{releaseLate=resolve});
 const logReads:Record<string,number>={},detailReads:Record<string,number>={};
 await inlineGlobalRoutes(page,{onApi:async(route,url,path)=>{
  if(path==='/api/v42/projects/p/algorithms/a/versions/v/deployments')return route.fulfill({json:{...historyPage,items:visibleItems,total:visibleItems.length}}).then(()=>true);
  const prefix='/api/v39/projects/p/deploy/jobs/';
  if(!path.startsWith(prefix))return false;
  const rest=path.slice(prefix.length),id=rest.split('/')[0];
  if(rest.endsWith('/log')){logReads[id]=(logReads[id]||0)+1;return route.fulfill({contentType:'text/plain',body:`日志 ${id}`}).then(()=>true)}
  if(id==='job-a'){detailReads[id]=(detailReads[id]||0)+1;await lateGate;if(route.request().isNavigationRequest?.())return false;try{await route.fulfill({json:lateJob})}catch{/* request aborted when the task was switched */}return true}
  if(id==='job-b'){detailReads[id]=(detailReads[id]||0)+1;return route.fulfill({json:liveJob}).then(()=>true)}
  if(id==='job-off'){detailReads[id]=(detailReads[id]||0)+1;return route.fulfill({json:offJob}).then(()=>true)}
  if(id==='job-foreign'){detailReads[id]=(detailReads[id]||0)+1;return route.fulfill({json:foreignJob}).then(()=>true)}
  return false;
 }});
 const dialog=await openAlgorithmConversionDialog(page);
 const rowButton=(id:string)=>dialog.getByRole('button',{name:`查看转换${id}详情`,exact:true});
 await rowButton('job-a').click();
 await expect(dialog.locator('.conversion-detail-panel.embedded .el-skeleton')).toBeVisible();
 await rowButton('job-b').click();
 await expect(page).toHaveURL(/conversion_job=job-b/);
 const panel=()=>dialog.locator('.conversion-detail-panel.embedded');
 await expect(panel()).toContainText('任务 job-b');
 await expect(panel().getByRole('progressbar')).toHaveAttribute('aria-valuenow','42');
 releaseLate();
 await page.waitForTimeout(250);
 await expect(panel()).toHaveCount(1);
 await expect(panel()).toContainText('任务 job-b');
 await expect(panel()).toContainText('42%');
 await expect(panel()).not.toContainText('旧任务失败原因不应覆盖');
 expect(logReads['job-a']||0).toBe(0);
 expect(detailReads['job-a']).toBe(1);
 // Off-page linked task with matching project/version: inline panel is shown outside the table without selecting another row.
 visibleItems=[liveJob,lateJob];
 await page.goto('about:blank');
 await page.goto('/app/#/projects/p/algorithms?algorithm=a&conversions=v&algorithm_name='+encodeURIComponent('算法 A')+'&version_name='+encodeURIComponent('版本 V1')+'&conversion_job=job-off&conversion_detail_tab=logs');
 const offDialog=page.getByRole('dialog',{name:'转换记录',exact:true});
 await expect(offDialog).toBeVisible();
 const linked=offDialog.getByRole('region',{name:'链接转换任务'});
 await expect(linked).toBeVisible();
 await expect(linked).toContainText('链接任务 job-off 不在当前页');
 await expect(linked.locator('.conversion-detail-panel.embedded')).toContainText('任务 job-off');
 await expect(linked.getByRole('tab',{name:'执行日志',exact:true})).toHaveAttribute('aria-selected','true');
 await expect.poll(()=>logReads['job-off']||0).toBe(1);
 await expect(offDialog.getByRole('button',{name:'查看转换job-b详情',exact:true})).toHaveAttribute('aria-expanded','false');
 await expect(offDialog.locator('tr.is-conversion-selected')).toHaveCount(0);
 expect(detailReads['job-b']).toBe(1);
 // Off-page linked task that does not belong to the current version is rejected explicitly.
 await page.goto('about:blank');
 await page.goto('/app/#/projects/p/algorithms?algorithm=a&conversions=v&algorithm_name='+encodeURIComponent('算法 A')+'&version_name='+encodeURIComponent('版本 V1')+'&conversion_job=job-foreign&conversion_detail_tab=logs');
 const foreignDialog=page.getByRole('dialog',{name:'转换记录',exact:true});
 await expect(foreignDialog).toBeVisible();
 await expect(foreignDialog.getByRole('region',{name:'链接转换任务'})).toContainText('不属于当前项目下的算法版本');
 await expect(foreignDialog.getByRole('region',{name:'链接转换任务'}).getByRole('region',{name:'转换任务进度'})).toHaveCount(0);
 await expect(foreignDialog.locator('tr.is-conversion-selected')).toHaveCount(0);
 // Legacy algorithm-library deep link with conversion_job only resolves the version from the task identity.
 visibleItems=[offJob];
 await page.goto('about:blank');
 await page.goto('/app/#/projects/p/algorithms?algorithm=a&conversion_job=job-off&conversion_detail_tab=logs');
 const legacyDialog=page.getByRole('dialog',{name:'转换记录',exact:true});
 await expect(legacyDialog).toBeVisible();
 await expect(legacyDialog.locator('.conversion-detail-panel.embedded')).toContainText('任务 job-off');
 await expect(legacyDialog.getByRole('tab',{name:'执行日志',exact:true})).toHaveAttribute('aria-selected','true');
});

test('embedded conversion list keeps last trusted snapshot on read failure and restores filter state after new conversion',async({page})=>{
 test.setTimeout(45_000);
 await assets(page);
 let deployments=0,lastQuery='',failList=false;
 await inlineGlobalRoutes(page,{onApi:(route,url,path)=>{
  if(path==='/api/v42/projects/p/algorithms/a/versions/v/deployments'){
   deployments++;lastQuery=url.search;
   if(failList)return route.fulfill({status:503,json:{detail:'读取转换列表失败'}}).then(()=>true);
   return route.fulfill({json:{...historyPage,total:1,items:[deployment]}}).then(()=>true);
  }
  if(path==='/api/v39/deploy/catalog')return route.fulfill({json:{templates:[{id:'tpl',name:'RKNN',adapter:'rockchip',implemented:true,advanced_fields:[]}],vendors:[{id:'rv',name:'瑞芯微',template_id:'tpl',enabled:true}],chips:[{id:'rk',name:'RK3588',vendor_id:'rv',sdk_code:'rk3588',enabled:true}],chip_capabilities:{rk:{allowed_precisions:['fp16','int8']}}}}).then(()=>true);
  if(path==='/api/v39/deploy/resources')return route.fulfill({json:{ok:true,items:[{id:'rknn',name:'RKNN 工具链',kind:'rockchip',status:'ready'}]}}).then(()=>true);
  if(path==='/api/v39/projects/p/deploy/source-models')return route.fulfill({json:{ok:true,items:[{id:'version::a::v',kind:'algorithm_version',label:'版本 V1',algorithm_name:'算法 A',version_name:'版本 V1',framework:'Ultralytics',size_mb:12}],blocked:[]}}).then(()=>true);
  if(path==='/api/v44/projects/p/jobs/t/report')return route.fulfill({json:{ok:true,project_id:'p',job_id:'t',algorithm_id:'a',version_id:'v',state:'AVAILABLE',val_metrics:{},test_metrics:{},best_metrics:{},final_metrics:{},metric_source:'missing',result:{status:'SUCCEEDED',final_epoch:1},best_checkpoint_epoch:1,history_offset:0,history_total:0,history:[],history_has_next:false}}).then(()=>true);
  return false;
 }});
 await page.goto('/app/#/projects/p/algorithms?algorithm=a&report_version=v&algorithm_name='+encodeURIComponent('算法 A')+'&version_name='+encodeURIComponent('版本 V1'));
 const reportDialog=page.getByRole('dialog',{name:'训练报告与评测',exact:true});
 await expect(reportDialog).toBeVisible();
 await reportDialog.getByRole('button',{name:'训练溯源',exact:true}).click();
 const records=reportDialog.getByRole('button',{name:'转换记录',exact:true});
 await expect(records).toBeVisible();
 await records.click();
 const dialog=page.getByRole('dialog',{name:'转换记录',exact:true});
 await expect(dialog).toBeVisible();
 await expect(page).not.toHaveURL(/report_version=v/);
 const row=dialog.getByRole('row').filter({has:page.getByRole('button',{name:'查看转换job-1详情',exact:true})});
 await expect(row).toBeVisible();
 failList=true;
 await dialog.getByRole('button',{name:'刷新',exact:true}).click();
 await expect(dialog.getByText('读取转换列表失败',{exact:false})).toBeVisible();
 await expect(dialog.getByText('以下为上次成功读取的快照，不能作为最新状态，请重试刷新。',{exact:true})).toBeVisible();
 await expect(row).toBeVisible();
 failList=false;
 const readsBeforeRetry=deployments;
 await dialog.getByRole('button',{name:'刷新',exact:true}).click();
 await expect.poll(()=>deployments).toBeGreaterThan(readsBeforeRetry);
 await expect(dialog.getByText('读取转换列表失败',{exact:false})).toHaveCount(0);
 await expect(row).toBeVisible();
 const statusFilter=dialog.getByRole('combobox',{name:'转换状态',exact:true});
 await statusFilter.locator('xpath=ancestor::div[contains(@class,"el-select__wrapper")][1]').click();
 await page.getByRole('option',{name:'已结束',exact:true}).click();
 await expect.poll(()=>lastQuery).toContain('status=done');
 await dialog.getByRole('button',{name:'新建转换',exact:true}).click();
 const createDialog=page.getByRole('dialog',{name:'创建模型转换',exact:true});
 await expect(createDialog).toBeVisible();
 await expect(page).toHaveURL(/convert_version=v/);
 await createDialog.getByRole('button',{name:'关闭',exact:true}).click();
 await expect(createDialog).not.toBeVisible();
 await expect(dialog).toBeVisible();
 await expect(dialog.locator('.history-filters .el-select__wrapper').first()).toContainText('已结束');
 await expect(row).toBeVisible();
 expect(lastQuery).toContain('status=done');
});
