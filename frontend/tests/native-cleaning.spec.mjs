import {uxSample} from './ux-sample-evidence.ts';
import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

test('清洗跨页全选在预检和创建使用相同手动排除范围', async ({page}) => {
  const project = 'clean-selection';
  const root = '/api/v47/projects/' + project;
  let preview, creation, failNextPreflight=false;
  await page.route('**/app/**', route => {
    const name = new URL(route.request().url()).pathname.slice('/app/'.length) || 'index.html';
    return route.fulfill({path:resolve('../static/vue-app',name),
      contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**', route => {
    const request = route.request();
    const {pathname, searchParams} = new URL(request.url());
    if(pathname==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'reviewer'}}});
    if(pathname==='/api/projects')return route.fulfill({json:[{id:project,name:'测试项目'}]});
    if(pathname===`/api/projects/${project}/datasets`)return route.fulfill({json:{project_id:project,items:[{id:'survey',name:'采集数据集'}]}});
    if(pathname===`/api/v61/projects/${project}/materials`){
      const number=Number(searchParams.get('page'));
      return route.fulfill({json:{ok:true,project_id:project,page:number,total_pages:2,
        items:[{id:'frame-'+number,filename:'第 '+number+' 页照片.jpg'}]}});
    }
    if(pathname===root+'/clean-runtime/preflight'){
      preview=request.postDataJSON();
      if(failNextPreflight){
        failNextPreflight=false;
        return route.fulfill({status:503,json:{detail:'范围暂时无法核对'}});
      }
      return route.fulfill({json:{selected_count:49-(preview.selection_spec?.excluded_image_ids?.length||0),
        repository_revision:12,agent_available:false}});
    }
    if(pathname===root+'/clean-tasks'&&request.method()==='POST'){
      creation=request.postDataJSON();
      return route.fulfill({json:{id:'clean-created',name:'隔离清洗',status:'queued'}});
    }
    if(pathname===root+'/clean-tasks')return route.fulfill({json:{items:[]}});
    return route.fulfill({status:404,json:{detail:'unexpected '+pathname}});
  });
  await page.goto(`/app/#/projects/${project}/ai/cleaning`);
  await expect(page.locator('#workspace-page-actions .el-button')).toHaveCount(0);
  await expect(page.locator('.cleaning-head-actions').getByRole('button',{name:'创建自动清洗任务',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'创建自动清洗任务',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'创建自动清洗任务'});
  await dialog.locator('label').filter({hasText:'选定图片'}).click();
  await dialog.getByRole('combobox',{name:'清洗数据集'}).press('ArrowDown');
  await page.getByRole('option',{name:'采集数据集'}).click();
  await dialog.getByRole('button',{name:'全选当前筛选结果'}).click();
  const first=dialog.getByText('第 1 页照片.jpg',{exact:true});
  await first.click();
  await expect(dialog).toContainText('最终匹配 48 张');
  await dialog.locator('.el-pager').getByText('2',{exact:true}).click();
  const second=dialog.getByText('第 2 页照片.jpg',{exact:true});
  failNextPreflight=true;
  await second.click();
  await expect(dialog.getByRole('alert')).toContainText('范围暂时无法核对');
  await expect(dialog.getByRole('button',{name:'开始清洗',exact:true})).toBeDisabled();
  await second.click();
  await expect(dialog).toContainText('最终匹配 48 张');
  await expect(dialog.getByRole('alert')).toHaveCount(0);
  await second.click();
  await expect(dialog).toContainText('最终匹配 47 张');
  await uxSample(page,'cleaning-scope-confirmation');
  expect(preview.selection_spec).toEqual({scope:'FILTERED',filters:{dataset_id:'survey'},excluded_image_ids:['frame-1','frame-2']});
  await dialog.getByRole('button',{name:'开始清洗',exact:true}).click();
  await expect(dialog).toBeHidden();
  expect(creation.selection_spec).toEqual({...preview.selection_spec,repository_revision:12});
});

test('清洗剔除先登记原删除计划，其余清洗确认只传排除项',async({page})=>{
  const project='clean-project',cleanId='clean-task',plan='delete-plan',image='needs-review';
  const writes=[], reads=[];
  let deleted=false,confirmed=false,failSuggested=false,failAudit=false;
  const auditRequests=[];
  const clean=()=>({id:cleanId,name:'清洗隔离任务',status:confirmed?'done':'awaiting_confirmation',progress:100,
    processed_images:2,total_images:2,flagged_images:1});
  const deletion={id:plan,task_id:plan,project_id:project,operation:'DELETE_INDEX',status:'QUEUED',total:1};
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),
      contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/auth/session',route=>route.fulfill({json:{authenticated:true,provider:'local',user:{username:'reviewer'}}}));
  await page.route('**/api/projects',route=>route.fulfill({json:[{id:project,name:'测试项目'}]}));
  await page.route(`**/api/v47/projects/${project}/clean-tasks**`,route=>{
    const {pathname:path,searchParams}=new URL(route.request().url());
    if(path.endsWith('/result')){
      const pageNumber=Number(searchParams.get('page')), filter=searchParams.get('review_filter');
      if(filter==='suggested'&&failSuggested)return route.fulfill({status:503,json:{detail:'复核范围暂不可用'}});
      const initial=searchParams.get('include_suggested_ids')==='true';
      reads.push([pageNumber,filter,initial]);
      expect(searchParams.get('page_size')).toBe('20');
      const recommended={image_id:image,filename:'复核照片.jpg',status:'success',suggest_delete:true,
        issues:[{code:'quality',name:'质量异常'}]};
      const items=pageNumber===2||filter==='suggested'?[recommended]:Array.from({length:20},(_,index)=>({
        image_id:'failed-'+index,filename:'失败照片 '+index,status:'failed',issues:[],
      }));
      return route.fulfill({json:{task:clean(),result:{items,page:pageNumber,page_size:20,total:filter==='suggested'?1:21,
        scanned:22,suggested:1,failed:20,issue_options:[['quality','质量异常']],...(initial?{suggested_ids:[image]}:{})}}});
    }
    if(path.endsWith('/annotation-audit')){
      const auditPage=Number(searchParams.get('page')||1);
      auditRequests.push(auditPage);
      if(failAudit)return route.fulfill({status:503,json:{detail:'标注审计暂不可用'}});
      return route.fulfill({json:{enabled:true,audited_images:2,review_images:21,warning_count:3,
        issue_counts:{quality:2},provenance_counts:{manual:2},class_balance:[{label:'零件',count:2}],
        heatmap:{cells:[1,2,3]},items:[{image_id:'audit-image',issues:[{name:'质量问题'}]}]}});
    }
    if(path.endsWith('/confirm')){
      const body=route.request().postDataJSON();
      if(body.validate_only){
        expect(deleted).toBe(false);
        writes.push(['verify',body]);
        return route.fulfill({json:{ok:true,deletion_plan_id:plan,processed_ids:[]}});
      }
      expect(deleted).toBe(true);
      writes.push(['clean',body]);
      confirmed=true;
      return route.fulfill({json:{ok:true,deletion_plan_id:plan,processed_ids:['kept']}});
    }
    return route.fulfill({json:{items:[clean()]}});
  });
  await page.route(`**/api/v62/projects/${project}/material-batches**`,route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/estimate')){
      writes.push(['preview',route.request().postDataJSON()]);
      return route.fulfill({json:{supported:true,count:1,selection_spec:{scope:'SELECTED',image_ids:[image],repository_revision:3},
        deletion_preview:{plan_id:plan,confirmation_credential:'fixture',gt_count:0,current_test_count:0,
          historical_reference_count:0,active_reference_count:0}}});
    }
    if(route.request().method()==='POST'){
      writes.push(['delete',route.request().postDataJSON()]);deleted=true;
      return route.fulfill({status:202,json:deletion});
    }
    return route.fulfill({json:deletion});
  });
  await page.goto(`/app/#/projects/${project}/ai/cleaning?task_id=${cleanId}`);
  await expect(page.getByRole('button',{name:'预检删除已选 0 张'})).toBeDisabled();
  await expect(page.getByText('复核照片.jpg')).toHaveCount(0);
  const secondPage=page.locator('.el-pager').getByText('2',{exact:true});
  await secondPage.click();
  await expect(page.getByText('复核照片.jpg')).toBeVisible();
  const candidate=page.getByRole('checkbox',{name:'选择 复核照片.jpg'});
  await expect(candidate).not.toBeChecked();
  await page.getByRole('row',{name:/复核照片.jpg/}).locator('.el-checkbox').click();
  await expect(candidate).toBeChecked();
  expect(reads.slice(0,2)).toEqual([[1,'all',false],[2,'all',false]]);
  const reviewRange=page.getByRole('combobox',{name:'复核范围'});
  const reviewRangeControl=page.locator('.el-select__wrapper').filter({has:reviewRange});
  await reviewRangeControl.click();
  await page.getByRole('option',{name:'建议剔除',exact:true}).click();
  await expect(secondPage).toHaveCount(0);
  await expect(candidate).toBeChecked();
  expect(reads[2]).toEqual([1,'suggested',false]);
  await reviewRangeControl.click();
  await page.getByRole('option',{name:'全部复核项',exact:true}).click();
  await expect(page.getByText('失败照片 0',{exact:true})).toBeVisible();
  failSuggested=true;
  await reviewRangeControl.click();
  await page.getByRole('option',{name:'建议剔除',exact:true}).click();
  const staleResult=page.locator('.cleaning-result-note.error');
  await expect(staleResult).toContainText('当前显示上次成功读取的清洗复核结果（上次成功第 1 页）；本次读取第 1 页失败，结果可能不是最新');
  await expect(page.getByText('失败照片 0',{exact:true})).toBeVisible();
  await expect(page.getByText('复核照片.jpg',{exact:true})).toHaveCount(0);
  await expect(page.getByRole('button',{name:'预检删除已选 1 张',exact:true})).toBeDisabled();
  await expect(page.getByRole('checkbox',{name:/选择 失败照片 0/})).toBeDisabled();
  failSuggested=false;
  await page.getByRole('button',{name:'重试读取第 1 页',exact:true}).click();
  await expect(staleResult).toHaveCount(0);
  await expect(page.getByText('复核照片.jpg',{exact:true})).toBeVisible();
  await expect(candidate).toBeChecked();
  await expect(candidate).toBeEnabled();
  await expect(page.getByRole('button',{name:'预检删除已选 1 张',exact:true})).toBeEnabled();
  await page.getByRole('button',{name:'预检删除已选 1 张'}).click();
  const dialog=page.getByRole('dialog',{name:'清洗素材删除'});
  await expect(dialog).toContainText('保留原图字节');
  expect(writes.map(([step])=>step)).toEqual(['preview']);
  await dialog.getByRole('button',{name:'确认删除',exact:true}).click();
  await expect(dialog).toContainText(plan);
  await dialog.getByRole('button',{name:'关闭',exact:true}).last().click();
  const receiptButton=page.getByRole('button',{name:'核验删除回执',exact:true});
  const receipt=page.getByRole('status').filter({hasText:'删除状态'});
  for(const [raw,label] of [['QUEUED','排队中'],['RUNNING','执行中'],['PARTIAL_SUCCESS','部分成功'],['FAILED','失败'],['CANCELLED','已取消'],['UNMAPPED_NEW','状态待核对']]){
    deletion.status=raw;
    await receiptButton.click();
    await expect(receipt).toContainText(`删除状态 ${label}`);
    await expect(receipt.locator('span')).toHaveAttribute('title',raw);
  }
  await page.getByRole('button',{name:'核对删除任务并确认其余素材'}).click();
  await expect(page.getByText(/已确认其余 1 张/)).toBeVisible();
  expect(writes).toEqual([
    ['preview',{operation:'DELETE_INDEX',selection_spec:{scope:'SELECTED',image_ids:[image]},options:{}}],
    ['verify',{delete_ids:[],skip_image_ids:[image],deletion_plan_id:plan,validate_only:true}],
    ['delete',{operation:'DELETE_INDEX',selection_spec:{scope:'SELECTED',image_ids:[image],repository_revision:3},
      options:{deletion_plan_id:plan,confirmation_credential:'fixture'}}],
    ['clean',{delete_ids:[],skip_image_ids:[image],deletion_plan_id:plan}],
  ]);
  failAudit=true;
  await page.getByRole('tab',{name:'标注质量',exact:true}).click();
  const auditAlert=page.getByRole('alert').filter({hasText:'标注质量审计读取失败'});
  await expect(auditAlert).toContainText('标注审计暂不可用');
  const retryInitial=page.getByRole('button',{name:'读取标注审计',exact:true});
  await expect(retryInitial).toBeVisible();
  failAudit=false;
  await retryInitial.click();
  await expect(page.getByText('正式已标注 2 张 · 需复核 21 张 · 警告 3 条',{exact:true})).toBeVisible();
  await expect(auditAlert).toHaveCount(0);
  const auditRow=page.getByText('audit-image',{exact:true});
  await expect(auditRow).toBeVisible();
  failAudit=true;
  await page.locator('.el-pager').getByText('2',{exact:true}).click();
  await expect(auditAlert).toBeVisible();
  const staleAudit=page.getByRole('status').filter({hasText:'当前显示上次成功读取的标注质量审计'});
  await expect(staleAudit).toContainText('第 1 页');
  await expect(staleAudit).toContainText('本次读取失败，审计结果可能不是最新');
  await expect(auditRow).toBeVisible();
  failAudit=false;
  await page.getByRole('button',{name:'重试读取标注审计',exact:true}).click();
  await expect(staleAudit).toHaveCount(0);
  await expect(auditAlert).toHaveCount(0);
  await expect(auditRow).toBeVisible();
  expect(auditRequests).toEqual([1,1,2,2]);
});

test('清洗复核结果按实际请求身份重试，旧页失败时暂停依赖结果的操作',async({page},info)=>{
  const project='clean-result-identity',taskId='clean-result-task';
  const task={id:taskId,name:'清洗身份任务',status:'awaiting_confirmation',progress:100,processed_images:41,total_images:41,flagged_images:41};
  const requests=[],mutating=[],dialogs=[];
  let failFirst=true,failPage2=true;
  page.on('request',request=>{if(request.method()!=='GET')mutating.push(request.method()+' '+new URL(request.url()).pathname)});
  page.on('dialog',async dialog=>{dialogs.push(dialog.message());await dialog.dismiss()});
  const pageOne=[{image_id:'chosen-1',name:'已选照片',filename:'chosen-1.jpg',suggest_delete:true,issues:[]},
    ...Array.from({length:19},(_,index)=>({image_id:'p1-'+index,name:'第一页照片 '+index,filename:'first-'+index+'.jpg',status:'failed',issues:[]}))];
  const pageTwo=Array.from({length:20},(_,index)=>({image_id:'p2-'+index,name:'第二页照片 '+index,filename:'second-'+index+'.jpg',status:'failed',issues:[]}));
  const result=(pageNumber)=>({task,result:{items:pageNumber===2?pageTwo:pageOne,page:pageNumber,page_size:20,total:41,
    scanned:41,suggested:1,failed:40,issue_options:[['quality','质量异常']]}});
  await page.route('**/app/**',route=>{
    const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',route=>{
    const url=new URL(route.request().url()),path=url.pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'reviewer'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:project,name:'测试项目'}]});
    const root='/api/v47/projects/'+project+'/clean-tasks',prefix=root+'/'+taskId;
    if(path===root)return route.fulfill({json:{items:[task]}});
    if(path===prefix+'/result'){
      const pageNumber=Number(url.searchParams.get('page'));
      const request={taskId,page:pageNumber,review:url.searchParams.get('review_filter')||'',issue:url.searchParams.get('issue_code')||''};
      requests.push(request);
      if(pageNumber===1&&failFirst)return route.fulfill({status:503,json:{detail:'首次复核结果暂不可用'}});
      if(pageNumber===2&&failPage2)return route.fulfill({status:503,json:{detail:'第二页复核结果暂不可用'}});
      return route.fulfill({json:result(pageNumber)});
    }
    return route.fulfill({status:404,json:{detail:'unexpected '+path}});
  });
  await page.goto(`/app/#/projects/${project}/ai/cleaning?task_id=${taskId}`);
  await page.setViewportSize({width:1440,height:900});
  const failure=page.locator('.cleaning-result-error');
  await expect(failure).toContainText('首次复核结果暂不可用');
  await page.screenshot({path:info.outputPath('after-cleaning-first-fail-1440x900.png'),animations:'disabled'});
  const firstRetry=page.getByRole('button',{name:'重试读取第 1 页',exact:true});
  await expect(firstRetry).toBeVisible();
  await expect(page.getByRole('checkbox',{name:/^选择 /})).toHaveCount(0);
  expect(requests).toEqual([{taskId,page:1,review:'all',issue:''}]);
  expect(mutating).toEqual([]);
  failFirst=false;
  await firstRetry.click();
  await expect(page.getByText('已选照片',{exact:true})).toBeVisible();
  expect(requests[1]).toEqual(requests[0]);
  const chosenRow=page.getByRole('row',{name:/已选照片/});
  await chosenRow.locator('.el-checkbox').click();
  await expect(page.getByRole('button',{name:'预检删除已选 1 张',exact:true})).toBeEnabled();
  const secondPage=page.locator('.el-pager').getByText('2',{exact:true});
  await secondPage.scrollIntoViewIfNeeded();
  await expect.poll(()=>page.evaluate(()=>Math.round(window.scrollY))).toBeGreaterThan(200);
  await page.screenshot({path:info.outputPath('after-cleaning-long-list-before-page2-1440x900.png'),animations:'disabled'});
  await secondPage.click();
  await expect(failure).toContainText('第二页复核结果暂不可用');
  await expect.poll(()=>requests.at(-1)).toEqual({taskId,page:2,review:'all',issue:''});
  const stale=page.locator('.cleaning-result-note.error');
  await expect(stale).toContainText('上次成功第 1 页');
  await expect(stale).toContainText('本次读取第 2 页失败，结果可能不是最新');
  await expect(page.getByText('已选照片',{exact:true})).toBeVisible();
  await expect(page.getByText('第二页照片 0',{exact:true})).toHaveCount(0);
  const errorPanel=page.locator('.cleaning-result-error');
  const errorPanelBox=await errorPanel.boundingBox();
  expect(errorPanelBox).not.toBeNull();
  expect(errorPanelBox.y).toBeGreaterThanOrEqual(0);
  expect(errorPanelBox.y+errorPanelBox.height).toBeLessThanOrEqual(900);
  const retrySecond=page.getByRole('button',{name:'重试读取第 2 页',exact:true});
  await expect(retrySecond).toBeInViewport();
  expect(await page.evaluate(()=>Math.round(window.scrollY))).toBeGreaterThan(200);
  await page.screenshot({path:info.outputPath('after-cleaning-stale-page2-1440x900.png'),animations:'disabled'});
  const keep=page.getByRole('button',{name:'保留全部并确认',exact:true});
  const preflight=page.getByRole('button',{name:'预检删除已选 1 张',exact:true});
  await expect(keep).toBeDisabled();
  await expect(preflight).toBeDisabled();
  await expect(page.getByRole('checkbox',{name:'选择 第一页照片 0',exact:true})).toBeDisabled();
  expect(dialogs).toEqual([]);
  expect(mutating).toEqual([]);
  await expect(page.getByRole('button',{name:'预检删除已选 1 张',exact:true})).toBeVisible();
  failPage2=false;
  await retrySecond.click();
  await expect(page.getByText('第二页照片 0',{exact:true})).toBeVisible();
  await expect(page.getByText('已选照片',{exact:true})).toHaveCount(0);
  await expect(failure).toHaveCount(0);
  await expect(stale).toHaveCount(0);
  await expect(keep).toBeEnabled();
  await expect(preflight).toBeEnabled();
  await expect(page.getByRole('checkbox',{name:'选择 第二页照片 0',exact:true})).toBeEnabled();
  await page.screenshot({path:info.outputPath('after-cleaning-page2-recovered-1440x900.png'),animations:'disabled'});
  await expect.poll(()=>requests.at(-1)).toEqual({taskId,page:2,review:'all',issue:''});
  expect(mutating).toEqual([]);
});

test('清洗复核筛选快速切换和切任务时隔离迟到响应与错误',async({page})=>{
  const project='clean-result-race';
  const tasks=[{id:'task-a',name:'任务甲',status:'awaiting_confirmation',progress:100,processed_images:2,total_images:2,flagged_images:2},
    {id:'task-b',name:'任务乙',status:'awaiting_confirmation',progress:100,processed_images:1,total_images:1,flagged_images:1}];
  const requests=[],mutating=[];
  let deferSuggested=false,suggestedStarted=false,releaseSuggested=()=>{};
  let deferAAll=false,aAllStarted=false,releaseAAll=()=>{};
  page.on('request',request=>{if(request.method()!=='GET')mutating.push(request.method()+' '+new URL(request.url()).pathname)});
  const result=(task,review)=>({task,result:{items:[{image_id:`${task.id}-${review}`,name:`${task.id} ${review} 复核照片`,
    filename:`${task.id}-${review}.jpg`,status:'failed',issues:[]}],page:1,page_size:20,total:1,scanned:1,suggested:0,failed:1,issue_options:[['quality','质量异常']]}});
  await page.route('**/app/**',route=>{
    const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',async route=>{
    const url=new URL(route.request().url()),path=url.pathname,root='/api/v47/projects/'+project+'/clean-tasks';
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'reviewer'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:project,name:'测试项目'}]});
    if(path===root)return route.fulfill({json:{items:tasks}});
    const match=path.match(/^\/api\/v47\/projects\/clean-result-race\/clean-tasks\/(task-[ab])\/result$/);
    if(match){
      const taskId=match[1],task=tasks.find(row=>row.id===taskId);
      const review=url.searchParams.get('review_filter')||'';
      requests.push({taskId,page:Number(url.searchParams.get('page')),review,issue:url.searchParams.get('issue_code')||''});
      if(taskId==='task-a'&&review==='suggested'&&deferSuggested){
        deferSuggested=false;suggestedStarted=true;
        await new Promise(resolve=>{releaseSuggested=resolve});
        return route.fulfill({json:result(task,review)});
      }
      if(taskId==='task-a'&&review==='all'&&deferAAll){
        deferAAll=false;aAllStarted=true;
        await new Promise(resolve=>{releaseAAll=resolve});
        return route.fulfill({status:503,json:{detail:'切换前旧任务失败'}});
      }
      return route.fulfill({json:result(task,review)});
    }
    return route.fulfill({status:404,json:{detail:'unexpected '+path}});
  });
  await page.goto(`/app/#/projects/${project}/ai/cleaning?task_id=task-a`);
  await expect(page.getByText('task-a all 复核照片',{exact:true})).toBeVisible();
  const range=page.getByRole('combobox',{name:'复核范围'});
  const rangeControl=page.locator('.el-select__wrapper').filter({has:range});
  deferSuggested=true;
  await rangeControl.click();
  await page.getByRole('option',{name:'建议剔除',exact:true}).click();
  await expect.poll(()=>suggestedStarted).toBe(true);
  await rangeControl.click();
  await page.getByRole('option',{name:'扫描失败',exact:true}).click();
  await expect(page.getByText('task-a failed 复核照片',{exact:true})).toBeVisible();
  releaseSuggested();
  await page.waitForTimeout(100);
  await expect(page.getByText('task-a failed 复核照片',{exact:true})).toBeVisible();
  await expect(page.getByText('task-a suggested 复核照片',{exact:true})).toHaveCount(0);
  await expect(page.locator('.cleaning-result-error')).toHaveCount(0);
  expect(requests.slice(-2).map(row=>row.review)).toEqual(['suggested','failed']);
  deferAAll=true;
  await rangeControl.click();
  await page.getByRole('option',{name:'全部复核项',exact:true}).click();
  await expect.poll(()=>aAllStarted).toBe(true);
  await page.getByRole('row').filter({hasText:'任务乙'}).getByRole('button',{name:'详情',exact:true}).click();
  await expect(page.getByText('task-b all 复核照片',{exact:true})).toBeVisible();
  releaseAAll();
  await page.waitForTimeout(100);
  await expect(page.getByText('task-b all 复核照片',{exact:true})).toBeVisible();
  await expect(page.getByText('task-a all 复核照片',{exact:true})).toHaveCount(0);
  await expect(page.getByText('task-a failed 复核照片',{exact:true})).toHaveCount(0);
  await expect(page.locator('.cleaning-result-error')).toHaveCount(0);
  expect(requests.at(-1)?.taskId).toBe('task-b');
  expect(mutating).toEqual([]);
});

for(const outcome of ['success','partial','failure','unknown']){
 test(`cleaning keep confirmation renders the real ${outcome} execution outcome without duplicate writes`,async({page})=>{
  const project='clean-confirm-run',taskId='clean-confirm-task',root='/api/v47/projects/'+project,base=root+'/clean-tasks';
  let status='awaiting_confirmation',confirmPosts=0,listGets=0;
  const task=()=>({id:taskId,name:'清洗执行回执任务',status,status_text:status==='done'?'已完成':'待确认',progress:100,processed_images:2,total_images:2,flagged_images:2});
  const result=()=>({task:task(),result:{items:[{image_id:'img-keep',name:'保留照片.jpg',filename:'保留照片.jpg',status:'succeeded',issues:[]}],
   page:1,page_size:20,total:1,scanned:2,suggested:1,failed:0,issue_options:[['quality','质量异常']]}});
  await page.route('**/app/**',route=>{
   const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
   return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',async route=>{
   const request=route.request(),url=new URL(request.url()),path=url.pathname;
   if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'隔离用户'}}});
   if(path==='/api/projects')return route.fulfill({json:[{id:project,name:'隔离项目'}]});
   if(path===base&&request.method()==='GET'){listGets++;return route.fulfill({json:{items:[task()]}});}
   if(path===base+'/'+taskId+'/result')return route.fulfill({json:result()});
   if(path===base+'/'+taskId+'/confirm'&&request.method()==='POST'){
    confirmPosts++;
    if(outcome==='success'){status='done';return route.fulfill({json:{ok:true,processed_ids:['img-keep']}});}
    if(outcome==='partial')return route.fulfill({json:{ok:false,processed_ids:['img-keep'],failed_items:[{id:'img-failed',errors:['目标删除失败']}]}});
    if(outcome==='failure')return route.fulfill({json:{ok:false,processed_ids:[],failed_items:[{id:'img-failed',errors:['目标删除失败']}]}});
    return route.abort('failed');
   }
   return route.fulfill({status:404,json:{detail:'unexpected '+path}});
  });
  await page.goto(`/app/#/projects/${project}/ai/cleaning?task_id=${taskId}`);
  const keep=page.getByRole('button',{name:'保留全部并确认',exact:true});
  await expect(keep).toBeEnabled();
  page.once('dialog',dialog=>void dialog.accept());
  await keep.click();
  await expect.poll(()=>confirmPosts).toBe(1);
  if(outcome==='success'){
   await expect(page.getByText('已确认清洗，1 张素材进入已处理。',{exact:true})).toBeVisible();
   await expect(keep).toHaveCount(0);
   await expect(page.getByRole('row').filter({hasText:'清洗执行回执任务'})).toContainText('已完成');
  }else if(outcome==='partial'){
   await expect(page.locator('.el-alert--success, .el-alert--warning, .el-alert--error')).toContainText('部分成功：1 张素材进入已处理，1 项失败');
   await expect(page.getByText('清洗确认回执无效',{exact:false})).toHaveCount(0);
   await expect(keep).toBeEnabled();
  }else if(outcome==='failure'){
   await expect(page.locator('.el-alert--error')).toContainText('清洗确认失败：1 项失败');
   await expect(page.getByText('清洗确认回执无效',{exact:false})).toHaveCount(0);
   await expect(keep).toBeEnabled();
  }else{
   await expect(page.getByText('确认结果待核对，请刷新任务。',{exact:true})).toBeVisible();
   await expect(keep).toBeDisabled();
   status='done';
   const refreshed=page.waitForResponse(response=>response.request().method()==='GET'&&new URL(response.url()).pathname===base);
   await page.getByRole('button',{name:'刷新任务',exact:true}).click();
   await refreshed;
   await expect(page.getByText('确认结果待核对，请刷新任务。',{exact:true})).toHaveCount(0);
   await expect(page.getByRole('row').filter({hasText:'清洗执行回执任务'})).toContainText('已完成');
  }
  await page.waitForTimeout(200);
  expect(confirmPosts).toBe(1);
  expect(listGets).toBeGreaterThanOrEqual(outcome==='unknown'?2:2);
 });
}
