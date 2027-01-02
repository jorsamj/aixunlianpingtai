import {test,expect,type Page} from '@playwright/test';
import {fixture} from './fixture';

async function setup(page:Page){
 const requests:{method:string;path:string;query:string}[]=[];let denied=false,hold=false,holdAlgorithms=false,holdVersions=false,holdHistory=false;
 let releaseAlgorithms=()=>{};
 let releaseVersions=()=>{};
 let releaseHistory=()=>{};
 const algorithms=Array.from({length:23},(_,i)=>({id:`a${i}`,name:`算法 ${String(i).padStart(2,'0')}`,algorithm_type:'yolo_ultralytics',industry:'安全',source_type:'LOCAL',status:'active',versions_deferred:true,version_count:22,current_version_id:`v${i}-0`,current_version:{id:`v${i}-0`,version_name:'当前版本'},created_at:'2026-11-01'}));
 const versions=(aid:string)=>Array.from({length:22},(_,i)=>({id:`v${aid.slice(1)}-${i}`,algorithm_id:aid,version_name:i===0?'当前版本':`历史版本 ${i}`,training_status:'SUCCEEDED',framework:'ultralytics',artifact_verified:true,model_file:{file_name:'best.pt',extension:'pt',availability:'UNVERIFIED'},metrics:{map50:i===0?0:null},test_metrics:{map50:0.72}}));
 await page.route('**/model-fixture*',route=>route.fulfill({contentType:'text/html',body:fixture}));
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url()),path=url.pathname;requests.push({method:route.request().method(),path,query:url.search});
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'原会话用户'}}});
  if(holdAlgorithms&&/^\/api\/(v12|v42)\/projects\/[^/]+\/algorithms$/.test(path))await new Promise<void>(resolve=>{releaseAlgorithms=resolve});
  if(denied&&path.includes('/algorithms'))return route.fulfill({status:403,json:{code:'FORBIDDEN',message:'没有模型读取权限'}});
  const match=path.match(/^\/api\/(v12|v42)\/projects\/([^/]+)\/algorithms(?:\/([^/]+))?(?:\/versions\/([^/]+)\/deployments)?$/);
  if(match){
   const [,api,project,aid,vid]=match,index=Number(url.searchParams.get('page')||1),version=url.searchParams.get('version_id');
   if(holdVersions&&api==='v12'&&aid&&!vid&&!version)await new Promise<void>(resolve=>{releaseVersions=resolve});
   if(holdHistory&&api==='v42')await new Promise<void>(resolve=>{releaseHistory=resolve});
   if(hold&&version)await new Promise(resolve=>setTimeout(resolve,700));
   if(api==='v42'){
    const rows=Array.from({length:105},(_,i)=>({id:`j${i}`,status:i%2?'failed':'done',target:'onnx',target_name:'ONNX',stage:'任务结束',progress:i%2?null:100,created_at:'2026-11-15',params:{chip:'rk3568',precision:'fp16',csc_preset:'none'},source_identity:{algorithm_id:aid,version_id:vid,sha256:'immutable-source-sha'},outputs:[{file_name:'model.onnx',exists:false}],numeric_status:null,publication_status:null,hardware_verified:false,validation_status:'unverified',error:i%2?'编译依赖缺失':''}));
    return route.fulfill({json:{ok:true,project_id:project,algorithm_id:aid,version_id:vid,version:{id:vid,algorithm_id:aid},items:rows.slice((index-1)*20,index*20),total:105,page:index,page_size:20,complete:true,filter_options:{status:['done','failed'],target:['onnx'],chip:['rk3568'],precision:['fp16'],csc:['none']}}});
   }
   if(!aid){let rows=project==='q'?[{...algorithms[0],id:'q-alg',name:'新项目算法'}]:algorithms;const query=url.searchParams.get('query');if(query)rows=rows.filter(row=>row.name.includes(query));return route.fulfill({json:{ok:true,project_id:project,items:rows.slice((index-1)*20,index*20),total:rows.length,page:index,page_size:20,filter_options:{algorithm_type:['yolo_ultralytics'],industry:['安全'],source_type:['LOCAL'],status:['active']}}})}
   if(version){const row=versions(aid).find(row=>row.id===version);return route.fulfill({json:{ok:true,project_id:project,algorithm_id:aid,version:{...row,classes:['smoke'],class_count:1,training_job_id:'saved-task',training_parameters:{epochs:50,dynamic:false},training_lineage:{base_version_id:'base-stable'},model_metadata:{image_width:640,image_height:640},metrics:{map50:null},val_metrics:{map50:0},test_metrics:{map50:.72}},artifacts:{items:[{artifact_id:'original-artifact',artifact_kind:'original',file_name:'best.pt',storage_status:'PENDING'},{artifact_id:'converted-artifact',artifact_kind:'converted',file_name:'model.onnx',conversion_job_id:'j0',storage_status:'UPLOADED'}],total:2,truncated:false}}})}
   const rows=versions(aid);return route.fulfill({json:{ok:true,project_id:project,algorithm:algorithms.find(row=>row.id===aid)||{id:aid,name:'新项目算法'},items:rows.slice((index-1)*20,index*20),total:22,page:index,page_size:20,versions_deferred:false}});
  }
  return route.fulfill({json:{ok:true,items:[],page:1,page_size:10,total:0,revision:1,templates:[]}});
 });
 await page.goto('/model-fixture?vue_model_assets=1');await page.waitForFunction(()=>window.fixtureReady);await page.evaluate(()=>window.setPage('模型资产只读浏览'));await expect(page.getByRole('heading',{name:'模型资产与算法版本',exact:true})).toBeVisible();
 return {requests,setDenied:(v:boolean)=>denied=v,setHold:(v:boolean)=>hold=v,setHoldAlgorithms:(v:boolean)=>holdAlgorithms=v,releaseAlgorithms:()=>releaseAlgorithms(),setHoldVersions:(v:boolean)=>holdVersions=v,releaseVersions:()=>releaseVersions(),setHoldHistory:(v:boolean)=>holdHistory=v,releaseHistory:()=>releaseHistory()};
}

test('summary, lazy versions and evidence details lead into paged version history with preserved context',async({page})=>{
 const errors:string[]=[];page.on('pageerror',error=>errors.push(error.message));const h=await setup(page);
 await expect(page.getByText('尚未读取版本，请先选择算法',{exact:true})).toBeVisible();expect(h.requests.filter(row=>row.path.includes('/algorithms/')&&row.path.startsWith('/api/v12')).length).toBe(0);
 await page.getByRole('button',{name:'选择算法算法 00',exact:true}).click();await expect(page.getByRole('region',{name:'模型版本列表',exact:true}).getByText('当前版本',{exact:true})).toHaveCount(2);
 expect(h.requests.filter(row=>row.query.includes('version_id=')).length).toBe(0);
 const refreshVersions=page.getByRole('button',{name:'刷新版本',exact:true});
 const beforeVersionLoading=await refreshVersions.boundingBox();
 h.setHoldVersions(true);
 await refreshVersions.click();
 await expect(refreshVersions).toHaveClass(/is-loading/);
 await expect(refreshVersions).toBeDisabled();
 const duringVersionLoading=await refreshVersions.boundingBox();
 expect(beforeVersionLoading&&duringVersionLoading&&Math.abs(duringVersionLoading.width-beforeVersionLoading.width)).toBeLessThanOrEqual(1);
 h.setHoldVersions(false);
 h.releaseVersions();
 await expect(refreshVersions).not.toHaveClass(/is-loading/);
 await expect(refreshVersions).toBeEnabled();
 await expect(page.getByRole('region',{name:'模型版本列表',exact:true}).getByText('当前版本',{exact:true})).toHaveCount(2);
 await page.getByRole('button',{name:'查看版本v0-0详情',exact:true}).click();
 await expect(page.getByRole('link',{name:'进入原生版本详情',exact:true})).toHaveAttribute('href',/\/app\/#\/projects\/p\/algorithms\?algorithm=a0&version=v0-0/);
 const metrics=page.getByRole('region',{name:'质量指标',exact:true});
 // Assert the primary summary directly under each metric group; raw stored
 // metrics stay in the separate collapsed "查看原始指标" disclosure.
 await expect(metrics.getByRole('region',{name:'版本保存指标',exact:true}).locator(':scope > .evidence-note')).toHaveText('未提供');
 await expect(metrics.getByRole('region',{name:'Val 指标',exact:true}).locator(':scope > .readonly-facts .fact-text')).toHaveText('0');
 await expect(metrics.getByRole('region',{name:'Test / 独立评测指标',exact:true}).locator(':scope > .readonly-facts .fact-text')).toHaveText('0.72');
 const assets=page.getByRole('region',{name:'模型资产',exact:true});
 await expect(assets.getByText('没有匹配的登记记录；未执行存储扫描。',{exact:true})).toHaveCount(0);
 const converted=assets.getByRole('article',{name:'model.onnx',exact:true});
 await expect(converted.getByText('转换产物',{exact:true})).toBeVisible();
 await expect(converted.getByText('已上传',{exact:true})).toBeVisible();
 await expect(converted.getByText('converted-artifact',{exact:true})).toBeHidden();
 await converted.getByText('资产技术详情',{exact:true}).click();
 await expect(converted.getByText('converted-artifact',{exact:true})).toBeVisible();
 await expect(page.getByText('未核验，请使用原授权入口',{exact:true})).toBeHidden();
 await page.getByText('技术详情与诊断',{exact:true}).click();
  // Flat legacy lineage remains readable beside schema-v1 nested fields.
  await expect(page.getByText('base-stable',{exact:true})).toBeVisible();
 await expect(page.getByText('未核验，请使用原授权入口',{exact:true})).toBeVisible();
 await page.getByRole('button',{name:'查看转换历史',exact:true}).click();await expect(page.getByText('共 105 条 · 当前版本范围',{exact:true})).toBeVisible();expect(h.requests.filter(row=>row.path.endsWith('/deployments')).length).toBe(1);
 const list=page.getByRole('region',{name:'版本转换记录列表',exact:true});
 const refreshHistory=page.getByRole('button',{name:'刷新',exact:true});
 const beforeHistoryLoading=await refreshHistory.boundingBox();
 h.setHoldHistory(true);
 await refreshHistory.click();
 await expect(refreshHistory).toHaveClass(/is-loading/);
 await expect(refreshHistory).toBeDisabled();
 const duringHistoryLoading=await refreshHistory.boundingBox();
 expect(beforeHistoryLoading&&duringHistoryLoading&&Math.abs(duringHistoryLoading.width-beforeHistoryLoading.width)).toBeLessThanOrEqual(1);
 h.setHoldHistory(false);
 h.releaseHistory();
 await expect(refreshHistory).not.toHaveClass(/is-loading/);
 await expect(refreshHistory).toBeEnabled();
 await expect(page.getByText('共 105 条 · 当前版本范围',{exact:true})).toBeVisible();
 await list.locator('.btn-next').click();
 await list.getByRole('button',{name:'查看转换j20详情',exact:true}).click();
 const evidence=page.getByRole('dialog',{name:'转换任务诊断与证据',exact:true});
 await expect(evidence.getByRole('link',{name:'原生转换任务详情',exact:true})).toHaveAttribute('href',/\/app\/#\/projects\/p\/conversions\/j20\?returnTo=/);
 const fact=(label:RegExp)=>evidence.locator('dt').filter({hasText:label}).locator('xpath=following-sibling::dd[1]');
 await expect(fact(/^数值一致性状态$/).first()).toHaveText('未提供');
 await expect(fact(/^发布状态$/).first()).toHaveText('未提供');
 await expect(fact(/^目标硬件验证$/)).toHaveText('未记录通过');
 await expect(fact(/^文件存在$/)).toHaveText('文件不存在');
 await evidence.getByText('任务身份',{exact:true}).click();
 await expect(fact(/^转换记录 ID$/)).toHaveText('j20');
 await evidence.getByText('源模型身份与摘要',{exact:true}).click();
 await expect(fact(/^SHA256$/).first()).toHaveText('immutable-source-sha');
 await evidence.getByRole('button',{name:'返回当前记录列表',exact:true}).click();
 for(const width of [1366,768]){await page.setViewportSize({width,height:1000});await expect.poll(()=>page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);await page.screenshot({path:`../test-results/vue-catalog/conversion-history-${width}.png`,fullPage:true,animations:'disabled'})}
 await page.getByRole('button',{name:'返回版本浏览',exact:true}).click();await page.getByRole('button',{name:'查看版本v0-0转换历史',exact:true}).click();await expect(page.getByRole('button',{name:'查看转换j20详情',exact:true})).toBeVisible();expect(h.requests.filter(row=>row.path.endsWith('/deployments')).at(-1)?.query).toContain('page=2');
 await page.getByRole('button',{name:'返回版本浏览',exact:true}).click();
 for(const width of [1366,768]){await page.setViewportSize({width,height:1000});await expect.poll(()=>page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);await page.screenshot({path:`../test-results/vue-catalog/model-assets-${width}.png`,fullPage:true,animations:'disabled'})}
 expect(h.requests.every(row=>row.method==='GET')).toBe(true);expect(h.requests.some(row=>row.path.startsWith('/api/v64')||row.path.includes('report'))).toBe(false);expect(errors).toEqual([]);
});

test('project switch cancels old version detail and does not reuse old project records; errors remain distinct',async({page})=>{
 const h=await setup(page);await page.getByRole('button',{name:'选择算法算法 00',exact:true}).click();await expect(page.getByRole('button',{name:'查看版本v0-0详情',exact:true})).toBeVisible();h.setHold(true);let aborted=false;page.on('requestfailed',request=>{if(request.url().includes('version_id='))aborted=true});await page.getByRole('button',{name:'查看版本v0-0详情',exact:true}).click();await page.evaluate(()=>{window.state.project={id:'q'};window.setPage('模型资产只读浏览')});await expect(page.getByRole('button',{name:'选择算法新项目算法',exact:true})).toBeVisible();await expect(page.getByText('尚未读取版本，请先选择算法',{exact:true})).toBeVisible();await expect.poll(()=>aborted).toBe(true);await expect(page.locator('.evidence-details')).toHaveCount(0);
  const refreshAlgorithms=page.getByRole('button',{name:'刷新算法',exact:true});
  const beforeLoading=await refreshAlgorithms.boundingBox();
  h.setHoldAlgorithms(true);h.setDenied(true);
  await refreshAlgorithms.click();
  await expect(refreshAlgorithms).toHaveClass(/is-loading/);
  await expect(refreshAlgorithms).toBeDisabled();
  const duringLoading=await refreshAlgorithms.boundingBox();
  expect(beforeLoading&&duringLoading&&Math.abs(duringLoading.width-beforeLoading.width)).toBeLessThanOrEqual(1);
  h.setHoldAlgorithms(false);h.releaseAlgorithms();
  await expect(refreshAlgorithms).not.toHaveClass(/is-loading/);
  await expect(refreshAlgorithms).toBeEnabled();
  await expect(page.getByText('没有模型读取权限',{exact:true})).toBeVisible();await expect(page.getByText('暂无匹配算法',{exact:true})).toHaveCount(0);
  h.setDenied(false);
  await refreshAlgorithms.click();
  await expect(page.getByRole('button',{name:'选择算法新项目算法',exact:true})).toBeVisible();
});
