import fs from 'node:fs';
import {test,expect} from '@playwright/test';

async function setup(page,request,{enabled=true,queued=false}={}) {
  const project=await(await request.post('/api/projects',{data:{name:`智能分析隔离-${Date.now()}`,labels:[{code:'object',display_name:'目标',color:'#2563eb'}]}})).json();
  await page.route('**/api/v53/bootstrap/snapshot**',route=>{const url=new URL(route.request().url());url.searchParams.set('preferred_project_id',project.id);return route.continue({url:String(url)});});
  await page.addInitScript(()=>localStorage.setItem('mc_train_ui_state_v34',JSON.stringify({page:'数据集'})));
  let creates=0,reviews=[],failCreate=false,task=null,taskGets=0;
  const issue={issue_id:'issue-one',image_id:'image-one',related_image_id:null,issue_type:'suspected_annotation',review_token:'token-one',stale:false,review_valid:false,generation:1,evidence:{missing_count:1},inputs:{'image-one':{gt_boxes:[{id:'gt1',label:'object',class_id:0,x1:5,y1:5,x2:40,y2:40}],pred_boxes:[]}}};
  const pageResult={items:[issue],total:1,offset:0,limit:25,review_counts:{confirmed_issue:reviews.length},checks:{},generation:1};
  await page.route(`**/api/v62/projects/${project.id}/smart-material-audit**`,async route=>{
    const url=new URL(route.request().url()),path=url.pathname;
    if(path.endsWith('/status'))return route.fulfill({json:{enabled,max_images:1000,message:enabled?'隔离分析可用':'智能分析未启用，原业务不受影响'}});
    if(path.endsWith('/models'))return route.fulfill({json:{items:[],next_cursor:null}});
    if(path.endsWith('/estimate'))return route.fulfill({json:{operation:'SMART_AUDIT',count:120,selection_spec:{scope:'FILTERED',filters:{},repository_revision:1}}});
    if(path.endsWith('/review')){const body=route.request().postDataJSON();reviews.push(body);issue.review={...body,actor_id:'controlled-reviewer',reviewed_at:'2026-10-26T01:01:00Z'};issue.review_valid=true;return route.fulfill({json:issue});}
    if(path.endsWith('/findings'))return route.fulfill({json:{...pageResult,generation:task?.attempt||1,review_counts:{confirmed_issue:reviews.length}}});
    if(/\/findings\/[^/]+$/.test(path)){
      const id=decodeURIComponent(path.split('/').pop());
      const item=pageResult.items.find(row=>row.issue_id===id)||issue;
      return route.fulfill({json:{...item,generation:task?.attempt||1}});
    }
    if(route.request().method()==='POST'){creates++;if(failCreate)return route.fulfill({status:503,json:{detail:{message:'隔离引擎不可用'}}});task={task_id:'smart-browser',kind:'MATERIAL_BATCH',project_id:project.id,operation:'SMART_AUDIT',status:queued?'QUEUED':'SUCCEEDED',processed:queued?0:120,total:120,attempt:1,result_ready:!queued,updated_at:'2026-10-26T01:00:00Z',smart_audit_summary:queued?{}:{checks:{visual_similarity:{status:'completed',checked:120},mistakenness:{status:'not_checked',reason:'无可信预测'}}}};return route.fulfill({status:202,json:task});}
    return route.fallback();
  });
  await page.route(`**/api/v62/projects/${project.id}/material-batches**`,route=>{if(!route.request().url().includes('?'))taskGets++;return route.fulfill({json:route.request().url().includes('?')?{items:task?[{...task}]:[],next_cursor:null}:{...task}});});
  await page.route('**/materials/image-one/content',route=>route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="100" height="80"><rect width="100" height="80" fill="#e2e8f0"/></svg>'}));
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto('/');await expect.poll(()=>page.evaluate(()=>Boolean(window.SmartMaterialAuditRuntime&&state.uiReady))).toBe(true);
  return {project,errors,issue,pageResult,creates:()=>creates,reviews:()=>reviews,gets:()=>taskGets,fail(){failCreate=true;},task:()=>task};
}

test('active smart task keeps its existing poll key across navigation into labels',async({page,request})=>{
  const fixture=await setup(page,request,{queued:true});
  await page.getByRole('button',{name:'智能质量分析',exact:true}).click();const panel=page.locator('.smart-material-audit');await expect(panel.locator('[data-create]')).toBeEnabled();page.once('dialog',dialog=>dialog.accept());await panel.locator('[data-create]').click();
  await expect(panel.locator('[data-status]')).toContainText('排队中');await expect.poll(()=>fixture.gets()).toBeGreaterThan(0);
  await page.keyboard.press('Escape');await expect(panel).not.toBeVisible();await page.evaluate(()=>setPage('标签管理'));
  expect(await page.evaluate(()=>window.PollRegistryRuntime.snapshot().some(row=>row.key==='material-batch:smart-browser'))).toBe(true);
  const before=fixture.gets();Object.assign(fixture.task(),{status:'SUCCEEDED',processed:120,result_ready:true,updated_at:'2026-10-26T02:00:00Z'});
  await expect.poll(()=>fixture.gets()).toBeGreaterThan(before);
  await expect.poll(()=>page.evaluate(()=>window.PollRegistryRuntime.snapshot().some(row=>row.key==='material-batch:smart-browser'))).toBe(false);
  expect(fixture.errors).toEqual([]);
});

test('smart audit OFF has no startup requests and original material/label pages remain usable',async({page,request})=>{
  const calls=[];page.on('request',req=>{if(req.url().includes('/api/v62/')&&req.url().includes('/smart-material-audit'))calls.push(req.url());});
  const fixture=await setup(page,request,{enabled:false});expect(calls).toHaveLength(0);
  await page.getByRole('button',{name:'智能质量分析',exact:true}).click();
  const panel=page.locator('.smart-material-audit');await expect(panel.locator('[data-status]')).toContainText('未启用');
  await expect(panel.locator('[data-create]')).toBeDisabled();expect(fixture.creates()).toBe(0);
  await page.keyboard.press('Escape');await expect(panel).not.toBeVisible();
  await page.evaluate(()=>setPage('标签管理'));await expect(page.locator('#view')).toContainText('标签');expect(fixture.errors).toEqual([]);
});

test('smart audit retry invalidates delayed old details and second image retry preserves its identity',async({page,request})=>{
  const fixture=await setup(page,request);fixture.issue.related_image_id='image-two';fixture.issue.inputs['image-two']={gt_boxes:[],pred_boxes:[]};
  let secondLoads=0;
  await page.route('**/materials/image-two/content',route=>{secondLoads++;return secondLoads===1?route.fulfill({status:404}):route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="60" height="100"><rect width="60" height="100" fill="blue"/></svg>'});});
  await page.getByRole('button',{name:'智能质量分析',exact:true}).click();const panel=page.locator('.smart-material-audit');await expect(panel.locator('[data-create]')).toBeEnabled();page.once('dialog',dialog=>dialog.accept());await panel.locator('[data-create]').click();
  const failedImage=panel.locator('[data-detail] img').nth(1);await expect(failedImage).toHaveAttribute('alt','原图暂不可用；点击重试');await failedImage.click();await expect.poll(()=>secondLoads).toBe(2);await expect(failedImage).toHaveAttribute('src',/image-two\/content$/);
  let release;const pending=new Promise(resolve=>release=resolve);let started=false;
  await page.route('**/smart-material-audit/smart-browser/findings/issue-one',async route=>{started=true;await pending;await route.fulfill({json:{...fixture.issue,generation:1}});});
  await panel.locator('[data-issue]').click();await expect.poll(()=>started).toBe(true);
  // The original repository clears result_ref immediately, but increments attempt only on claim.
  await page.evaluate(task=>window.SmartMaterialAuditRuntime.onTask({...task,attempt:1,status:'QUEUED',result_ready:false,updated_at:'2026-10-26T02:00:00Z'}),fixture.task());
  release();await expect(panel.locator('[data-review]')).toBeEmpty();await expect(panel.locator('[data-detail]')).toBeEmpty();
  await page.evaluate(task=>window.SmartMaterialAuditRuntime.onTask({...task,task_id:'unselected-task',attempt:3,status:'SUCCEEDED',updated_at:'2026-10-26T03:00:00Z'}),fixture.task());
  await expect(panel.locator('[data-status]')).toContainText('排队中');
  await page.evaluate(task=>window.SmartMaterialAuditRuntime.onTask({...task,attempt:2,status:'RUNNING',result_ready:false,updated_at:'2026-10-26T04:00:00Z'}),fixture.task());
  await expect(panel.locator('[data-review]')).toBeEmpty();expect(fixture.reviews()).toHaveLength(0);expect(fixture.errors).toEqual([]);
});

test('smart audit ON uses original submission owner, real DOM pagination, readonly GT layers and review',async({page,request},testInfo)=>{
  await page.setViewportSize({width:1920,height:1080});const fixture=await setup(page,request);
  await page.getByRole('button',{name:'智能质量分析',exact:true}).click();const panel=page.locator('.smart-material-audit');
  await expect(panel.locator('[data-create]')).toBeEnabled();await panel.locator('[data-estimate]').click();await expect(panel.locator('[data-status]')).toContainText('120 张');
  page.once('dialog',dialog=>dialog.accept());await panel.locator('[data-create]').click();await expect(panel.locator('[data-issues]')).toContainText('疑似错标');expect(fixture.creates()).toBe(1);
  await expect(panel.locator('[data-checks]')).toContainText('未检查');await expect(panel.locator('[data-next]')).toBeDisabled();
  await expect(panel.locator('[data-cancel]')).not.toBeVisible();await expect(panel.locator('[data-retry]')).not.toBeVisible();
  await expect(panel.locator('.sma-world svg')).toHaveCount(1);await panel.getByRole('checkbox',{name:'GT',exact:true}).uncheck();await panel.getByRole('checkbox',{name:'GT',exact:true}).check();
  await panel.getByRole('button',{name:'放大',exact:true}).click();await panel.getByRole('button',{name:'适应窗口'}).click();
  await panel.getByRole('button',{name:'确认存在问题',exact:true}).click();await expect.poll(()=>fixture.reviews().length).toBe(1);expect(fixture.reviews()[0].expected_review_token).toBe('token-one');
  await expect(panel.locator('[data-review]')).toContainText('controlled-reviewer');
  await page.screenshot({path:testInfo.outputPath('smart-audit-1920.png'),fullPage:true});
  await page.setViewportSize({width:1366,height:768});expect(await panel.evaluate(el=>el.scrollWidth<=el.clientWidth+1)).toBe(true);
  await page.screenshot({path:testInfo.outputPath('smart-audit-1366.png'),fullPage:true});
  await page.keyboard.press('Escape');await expect(panel).not.toBeVisible();expect(fixture.errors).toEqual([]);
});

test('smart audit failed admission is recoverable and late status after close cannot reopen a modal',async({page,request})=>{
  const fixture=await setup(page,request);fixture.fail();await page.getByRole('button',{name:'智能质量分析',exact:true}).click();
  const panel=page.locator('.smart-material-audit');await expect(panel.locator('[data-create]')).toBeEnabled();
  await page.evaluate(()=>window.SmartMaterialAuditRuntime.onTask({task_id:'previous-view-task',project_id:state.project.id,operation:'SMART_AUDIT',attempt:1,status:'SUCCEEDED'}));
  await expect(panel.locator('[data-status]')).toContainText('隔离分析可用');
  page.once('dialog',dialog=>dialog.accept());await panel.locator('[data-create]').click();await expect(panel.locator('[data-status]')).toContainText('引擎不可用');await expect(panel.locator('[data-create]')).toBeEnabled();
  await page.keyboard.press('Escape');await expect(panel).not.toBeVisible();
  await page.evaluate(()=>{modal('其他业务','<button>仍可操作</button>');window.SmartMaterialAuditRuntime.onTask({task_id:'late',project_id:state.project.id,operation:'SMART_AUDIT',status:'SUCCEEDED'});});
  await expect(page.getByRole('button',{name:'仍可操作',exact:true})).toBeVisible();await expect(page.locator('.smart-material-audit')).toHaveCount(0);expect(fixture.errors).toEqual([]);
});

test('smart review enters the original annotation editor and records corrected only after its real GT save',async({page,request},testInfo)=>{
  const fixture=await setup(page,request);
  const width=100,height=80,row=300,buffer=Buffer.alloc(54+row*height);buffer.fill(140,54);buffer.write('BM');buffer.writeUInt32LE(buffer.length,2);buffer.writeUInt32LE(54,10);buffer.writeUInt32LE(40,14);buffer.writeInt32LE(width,18);buffer.writeInt32LE(height,22);buffer.writeUInt16LE(1,26);buffer.writeUInt16LE(24,28);buffer.writeUInt32LE(row*height,34);
  const uploaded=await request.post(`/api/projects/${fixture.project.id}/images`,{multipart:{dataset_id:'default',files:{name:'review-original.bmp',mimeType:'image/bmp',buffer}}});expect(uploaded.ok()).toBeTruthy();
  const image=(await uploaded.json()).uploaded[0];fixture.issue.image_id=image.id;fixture.issue.inputs={[image.id]:{gt_boxes:[],pred_boxes:[]}};
  await request.post(`/api/v52/projects/${fixture.project.id}/images/mark-ready`,{data:{image_ids:[image.id]}});
  await page.evaluate(async()=>{state.annotationQueue414=['prior-queue'];await setPage('标签管理');});
  await page.getByRole('button',{name:'智能质量建议与人工复核',exact:true}).click();const panel=page.locator('.smart-material-audit');await expect(panel.locator('[data-create]')).toBeEnabled();page.once('dialog',dialog=>dialog.accept());await panel.locator('[data-create]').click();
  await expect(page.locator('[data-smart-audit-label-summary]')).toContainText('待复核');
  await panel.getByRole('button',{name:'打开原标注工作台'}).click();const dialog=page.getByRole('dialog',{name:'图片标注工作台',exact:true});await expect(dialog).toBeVisible();
  await expect.poll(()=>page.evaluate(()=>Boolean(state.annotationEditor?.snapshot&&!state.annotationHydrating420&&!state.annotationEditor.snapshot().locked))).toBe(true);
  const rect=await dialog.locator('#annImg').boundingBox();await page.mouse.move(rect.x+rect.width*.2,rect.y+rect.height*.2);await page.mouse.down();await page.mouse.move(rect.x+rect.width*.65,rect.y+rect.height*.65,{steps:8});await page.mouse.up();
  await expect.poll(()=>page.evaluate(()=>state.ann.boxes.length)).toBe(1);await expect(dialog.locator('#annStage .a9s-annotation:is([data-id],.selected)')).toHaveCount(1);
  const saved=page.waitForResponse(res=>res.request().method()==='POST'&&res.url().endsWith(`/annotations/${image.id}`));await page.evaluate(()=>saveAnn(true));expect((await saved).ok()).toBeTruthy();
  await expect.poll(()=>fixture.reviews().some(r=>r.verdict==='corrected')).toBe(true);expect(fixture.reviews().at(-1).expected_generation).toBe(1);
  await page.evaluate(()=>closeModal());await expect(dialog).not.toBeVisible();expect(await page.evaluate(()=>state.annotationQueue414)).toEqual([]);
  await page.screenshot({path:testInfo.outputPath('smart-review-original-editor.png'),fullPage:true});expect(fixture.errors).toEqual([]);
});

test('Vue smart audit puts state and scope first, prioritizes loaded evidence, GT overlay and review at 1440', async ({page,request}, testInfo) => {
  test.setTimeout(180_000);
  await page.setViewportSize({width:1440,height:900});
  const fixture=await setup(page,request,{enabled:true});
  const projectId=fixture.project.id, origin=new URL(page.url()).origin;
  fixture.issue.inputs['image-one'].gt_boxes=[{label:'object',class_id:0,x1:5,y1:5,x2:40,y2:45}];
  fixture.issue.inputs['image-one'].pred_boxes=[{label:'object',class_id:0,x1:55,y1:20,x2:90,y2:70,confidence:0.9}];
  const second={...fixture.issue,issue_id:'issue-two',image_id:'image-two',related_image_id:null,review_token:'token-two',review_valid:false,review:null,stale:false,evidence:{possible_missing:2},inputs:{'image-two':{filename:'image-two.png',gt_boxes:[{label:'object',class_id:0,x1:10,y1:10,x2:50,y2:50}],pred_boxes:[{label:'object',class_id:0,x1:20,y1:20,x2:60,y2:60,confidence:0.8}]}}};
  fixture.pageResult.items.push(second);fixture.pageResult.total=26;
  fixture.pageResult.checks={mistakenness:{status:'not_checked',reason:'无可信预测'}};
  fixture.pageResult.annotation_summary={suspected_images:2,possible_missing_boxes:3,possible_spurious_boxes:2,annotation_not_checked_images:118};

  const taskId='smart_'+'a'.repeat(32);
  const task={id:taskId,task_id:taskId,project_id:projectId,operation:'SMART_AUDIT',status:'SUCCEEDED',attempt:2,result_ready:true,processed:120,total:120,updated_at:'2026-12-20T03:00:00Z',smart_audit_progress:null,error_examples:[],result:{}};
  let creates=0;const createBodies=[];
  await page.route(new RegExp(`/api/v62/projects/${projectId}/smart-material-audit(?:\\?|$)`),async route=>{
    if(route.request().method()!=='POST')return route.fallback();
    creates++;createBodies.push(route.request().postDataJSON());
    return route.fulfill({status:202,json:task});
  });
  await page.route(new RegExp(`/api/v62/projects/${projectId}/material-batches/${taskId}(?:\\?|$)`),route=>route.fulfill({json:task}));
  await page.route(new RegExp(`/api/v62/projects/${projectId}/smart-material-audit/models\\?`),route=>route.fulfill({json:{items:[{algorithm_id:'alg-a',version_id:'v1',label:'可信评测 v1'}],next_cursor:null}}));
  await page.route(new RegExp(`/api/v62/projects/${projectId}/smart-material-audit/${taskId}/findings\\?`),route=>{
    const url=new URL(route.request().url()),offset=Number(url.searchParams.get('offset')||0);
    return route.fulfill({json:{...fixture.pageResult,task_id:taskId,project_id:projectId,offset,limit:25,generation:2,items:offset===0?fixture.pageResult.items:[second]}});
  });
  await page.route(/\/api\/v61\/projects\/[^/]+\/materials\/(image-one|image-two)\/content(?:\/thumbnail)?(?:\?.*)?$/,route=>{
    const id=route.request().url().includes('/image-two/')?'image-two':'image-one';
    const width=id==='image-one'?100:120,height=id==='image-one'?80:90;
    return route.fulfill({contentType:'image/svg+xml',body:`<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}"><rect width="${width}" height="${height}" fill="#cbd5e1"/><rect x="10" y="10" width="40" height="40" fill="#93c5fd"/></svg>`});
  });

  await page.goto(`/app/#/projects/${projectId}/quality?tab=audit&back=${encodeURIComponent(`/projects/${projectId}/materials`)}`);
  const root=page.locator('.smart-audit');
  await expect(root).toBeVisible();
  await expect(page.locator('.audit-state-title')).toContainText('分析状态');
  await expect(page.locator('.audit-state-title .el-tag')).toHaveText('已启用');
  await expect(root).toContainText('分析结论供人工复核，正式标注由标注台保存。');
  await expect(root).not.toContainText('分析在后台任务中执行');
  const initial=await page.evaluate(()=>{
    const root=document.querySelector('.smart-audit');
    if(!root)throw new Error('missing audit root');
    const state=root.querySelector('.audit-state-row'),scope=root.querySelector('.audit-scope-row'),copy=root.querySelector('.audit-scope-copy'),controls=scope?.querySelector('.audit-actions'),model=root.querySelector('[data-audit-model-settings]');
    const follows=(left,right)=>Boolean(left&&right&&(left.compareDocumentPosition(right)&Node.DOCUMENT_POSITION_FOLLOWING));
    return {stateBeforeScope:follows(state,scope),scopeBeforeControls:follows(copy,controls),modelOpen:model instanceof HTMLDetailsElement?model.open:false,
      stateTop:state?.getBoundingClientRect().top??0,scopeTop:scope?.getBoundingClientRect().top??0,controlsTop:controls?.getBoundingClientRect().top??0};
  });
  expect(initial.stateBeforeScope).toBe(true);
  expect(initial.scopeBeforeControls).toBe(true);
  expect(initial.modelOpen).toBe(true);
  expect(initial.stateTop).toBeLessThan(initial.scopeTop);
  expect(initial.scopeTop).toBeLessThanOrEqual(initial.controlsTop+1);

  const modelsLoaded=page.waitForResponse(response=>response.ok()&&response.url().includes('/smart-material-audit/models?'));
  await page.getByRole('button',{name:'读取可信评测版本',exact:true}).click();
  await modelsLoaded;
  await page.locator('.audit-model-panel .el-select').click();
  await page.getByRole('option',{name:'可信评测 v1',exact:true}).click();
  await expect(page.locator('[data-audit-model-settings] summary')).toContainText('可信评测 v1');
  const estimateDone=page.waitForResponse(response=>response.url().includes('/smart-material-audit/estimate')&&response.ok());
  await page.getByRole('button',{name:'预览分析范围',exact:true}).click();
  await estimateDone;
  await expect(page.locator('.audit-scope-copy')).toContainText('本次范围 120 张');

  page.once('dialog',dialog=>dialog.accept());
  const created=page.waitForResponse(response=>response.request().method()==='POST'&&/\/smart-material-audit(?:\?|$)/.test(response.url()));
  await page.getByRole('button',{name:'创建只读分析',exact:true}).click();
  await created;
  expect(creates).toBe(1);
  expect(createBodies[0].options).toEqual({algorithm_id:'alg-a',version_id:'v1'});
  expect(createBodies[0].selection_spec).toEqual({scope:'FILTERED',filters:{},repository_revision:1});
  await expect(page.locator('.audit-results')).toBeVisible();
  await expect.poll(()=>page.locator('[data-audit-model-settings]').evaluate(element=>element.open)).toBe(false);
  await expect(page.locator('[data-audit-model-settings] summary')).toContainText('可信评测 v1');
  await expect(page.locator('.audit-result-context')).toContainText('本次范围 120 张');
  await page.getByRole('button',{name:'读取候选',exact:true}).click();
  await expect(page.locator('.audit-row')).toHaveCount(2);
  await expect(page.locator('.audit-checks')).toContainText('未检查');
  await expect(page.locator('.audit-result-tools')).toContainText('候选 26 条');
  await page.locator('.audit-row').first().click();
  await expect(page.locator('.audit-detail-head h4')).toHaveText('疑似错标');
  await expect.poll(()=>page.locator('.audit-images img').first().evaluate(image=>image.complete&&image.naturalWidth)).toBe(100);
  await expect(page.locator('.audit-images .box-layer rect')).toHaveCount(2);
  await expect(page.locator('.audit-detail')).toContainText('当前证据摘要');
  await expect(page.locator('.audit-review-actions')).toContainText('确认存在问题');

  const geometry=await page.evaluate(()=>{
    const root=document.querySelector('.smart-audit'),list=document.querySelector('.audit-list'),detail=document.querySelector('.audit-detail'),review=document.querySelector('.audit-review-actions'),image=document.querySelector('.audit-images figure');
    if(!root||!list||!detail||!review||!image)throw new Error('missing audit result geometry');
    const rect=element=>{const value=element.getBoundingClientRect();return {left:value.left,right:value.right,top:value.top,bottom:value.bottom,width:value.width,height:value.height}};
    const bounds=rect(review),detailBounds=rect(detail),listBounds=rect(list),imageBounds=rect(image);
    return {viewport:{width:innerWidth,height:innerHeight,dpr:devicePixelRatio},document:{scrollWidth:document.documentElement.scrollWidth,clientWidth:document.documentElement.clientWidth,scrollHeight:document.documentElement.scrollHeight},root:{scrollWidth:root.scrollWidth,clientWidth:root.clientWidth},
      list:listBounds,detail:detailBounds,image:imageBounds,review:bounds,reviewInDetail:bounds.left>=detailBounds.left-1&&bounds.right<=detailBounds.right+1,reviewVisibleInViewport:bounds.top>=0&&bounds.bottom<=innerHeight,
      selectedCandidate:document.querySelector('.audit-row.active')?.textContent?.trim(),gtRects:document.querySelectorAll('.audit-images .box-layer rect').length,
      loadedImage:{complete:document.querySelector('.audit-images img')?.complete,naturalWidth:document.querySelector('.audit-images img')?.naturalWidth}};
  });
  fs.writeFileSync(testInfo.outputPath('smart-audit-vue-layout-1440x900.json'),JSON.stringify(geometry,null,2));
  expect(geometry.document.scrollWidth).toBeLessThanOrEqual(geometry.viewport.width+1);
  expect(geometry.root.scrollWidth).toBeLessThanOrEqual(geometry.root.clientWidth+1);
  expect(geometry.detail.left).toBeGreaterThanOrEqual(geometry.list.right-1);
  expect(geometry.reviewInDetail).toBe(true);
  expect(geometry.reviewVisibleInViewport).toBe(true);
  expect(geometry.loadedImage.naturalWidth).toBe(100);
  await page.screenshot({path:testInfo.outputPath('smart-audit-vue-result-1440x900.png'),animations:'disabled'});

  await page.locator('.audit-row').nth(1).click();
  await expect(page.locator('.audit-images figcaption')).toContainText('image-two.png');
  await expect.poll(()=>page.locator('.audit-images img').first().evaluate(image=>image.complete&&image.naturalWidth)).toBe(120);
  await page.getByRole('button',{name:'下一页',exact:true}).click();
  await expect(page.locator('.audit-result-tools')).toContainText('第 2 页');
  await expect(page.locator('.audit-row')).toHaveCount(1);
  await page.getByRole('button',{name:'上一页',exact:true}).click();
  await expect(page.locator('.audit-result-tools')).toContainText('第 1 页');
  await expect(page.locator('.audit-row')).toHaveCount(2);

  await page.locator('.audit-row').first().click();
  page.once('dialog',dialog=>dialog.accept());
  const reviewDone=page.waitForResponse(response=>response.request().method()==='POST'&&response.url().endsWith('/review'));
  await page.getByRole('button',{name:'确认存在问题',exact:true}).click();
  await reviewDone;
  expect(fixture.reviews()).toHaveLength(1);
  expect(fixture.reviews()[0].expected_generation).toBe(2);
  expect(fixture.reviews()[0].expected_review_token).toBe('token-one');

  fixture.issue.stale=true;fixture.issue.review_valid=false;fixture.pageResult.historical_generation=true;
  await page.getByRole('button',{name:'读取候选',exact:true}).click();
  await expect(page.locator('.audit-results')).toContainText('当前展示历史代际结果');
  await expect(page.locator('.audit-row').first()).toContainText('证据已变化，需复核');
  await page.locator('.audit-row').first().click();
  await expect(page.locator('.audit-detail')).toContainText('原图或正式标注证据已改变');
  await expect(page.locator('.audit-images .box-layer rect')).toHaveCount(0);
  await expect(page.locator('.audit-images img')).toBeVisible();
  await page.screenshot({path:testInfo.outputPath('smart-audit-vue-stale-1440x900.png'),animations:'disabled'});
  const backButton=page.getByRole('button',{name:'返回素材库',exact:true});
  await expect(backButton).toBeVisible();
  await backButton.click();
  await expect(page).toHaveURL(new RegExp(`/app/#/projects/${projectId}/materials`));
  expect(fixture.errors).toEqual([]);
});

test('Vue smart audit shows disabled configuration without write actions and keeps range visible', async ({page,request}, testInfo) => {
  await page.setViewportSize({width:1440,height:900});
  const fixture=await setup(page,request,{enabled:false});
  await page.goto(`/app/#/projects/${fixture.project.id}/quality?tab=audit`);
  const root=page.locator('.smart-audit');
  await expect(root).toBeVisible();
  await expect(page.locator('.audit-state-title .el-tag')).toHaveText('未启用');
  await expect(root).toContainText('智能分析未启用，原业务不受影响');
  await expect(root).toContainText('当前范围');
  await expect(page.getByRole('button',{name:'预览分析范围',exact:true})).toBeDisabled();
  await expect(page.getByRole('button',{name:'创建只读分析',exact:true})).toBeDisabled();
  await expect(page.locator('.audit-results')).toHaveCount(0);
  expect(fixture.creates()).toBe(0);
  await page.screenshot({path:testInfo.outputPath('smart-audit-vue-disabled-1440x900.png'),animations:'disabled'});
  expect(fixture.errors).toEqual([]);
});
