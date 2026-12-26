import {test,expect} from '@playwright/test';
import {resolve} from 'node:path';

const SHA='a'.repeat(64);
const rows=[
  {id:'m1',filename:'m1.jpg',width:32,height:32,annotation_state:'annotated',annotation_preview:[]},
  {id:'m2',filename:'m2.jpg',width:32,height:32,annotation_state:'annotated',annotation_preview:[]},
];

test('dialog filtered freeze keeps the original request after a lost response and first GET 404, then applies once on recovery',async({page},info)=>{
  await page.route('**/app/**',route=>{
    const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
  });
  const posts:any[]=[];
  const getIds:string[]=[];
  let reads=0,receipt:any,membershipCalls=0,taskCreatePosts=0;
  await page.route('**/api/**',route=>{
    const url=new URL(route.request().url()),path=url.pathname,method=route.request().method();
    if(path.endsWith('/annotation-tasks')&&method==='POST'){
      taskCreatePosts++;
      return route.fulfill({status:409,json:{detail:'task creation must stay blocked while freeze is unverified'}});
    }
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'operator'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'Recovery project'}]});
    if(path.endsWith('/model-configs'))return route.fulfill({json:{items:[{id:'vision',default_for_annotation:true,name:'视觉模型'}]}});
    if(path.endsWith('/prompt-templates'))return route.fulfill({json:{items:[]}});
    if(path.endsWith('/labels'))return route.fulfill({json:{items:[{code:'fire',class_id:0,display_name:'明火'}]}});
    if(path.endsWith('/materials'))return route.fulfill({json:{ok:true,project_id:'p',page:1,page_size:48,total:2,total_pages:1,has_next:false,repository_revision:7,items:rows}});
    if(path.includes('/annotation-selections/by-request/')){
      const id=path.split('/').at(-1)!;getIds.push(id);reads++;
      if(reads===1||!receipt||receipt.request_id!==id)return route.fulfill({status:404,json:{detail:{code:'NOT_FOUND'}}});
      return route.fulfill({json:receipt});
    }
    if(path==='/api/v61/projects/p/annotation-selections'&&method==='POST'){
      const body=route.request().postDataJSON();posts.push(body);
      receipt={version:1,request_type:'ai_annotation_material_selection_v61',request_id:body.request_id,
        project_id:'p',selection_ref:'trainselection_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',count:2,repository_revision:7,
        state_counts:{annotated:2},sha256:SHA,mode:'filtered',filters:{},excluded_count:0,effective_count:2,candidate_count:2};
      return route.abort('failed');
    }
    if(path.endsWith('/annotation-selections/membership')){
      const body=route.request().postDataJSON();membershipCalls++;
      return route.fulfill({json:{items:body.image_ids.filter((id:string)=>id==='m1'||id==='m2')}});
    }
    if(path.includes('/materials/')&&/\/(content|thumbnail)$/.test(path))
      return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"/>'});
    return route.fulfill({json:{ok:true,items:[]}});
  });
  await page.setViewportSize({width:1280,height:720});
  await page.goto('/app/#/projects/p/materials?create=1&material_scope=filters');
  const dialog=page.getByRole('dialog',{name:'创建 AI 自动标注任务',exact:true});
  await expect(dialog).toBeVisible();
  await expect(dialog.locator('article')).toHaveCount(2);
  await dialog.getByRole('button',{name:'冻结全部筛选结果',exact:true}).click();
  await expect(dialog.getByRole('button',{name:'核对原冻结',exact:true})).toBeVisible();
  await page.screenshot({path:info.outputPath('v61-pending-dialog-filtered-1280x720.png'),animations:'disabled'});
  expect(posts).toHaveLength(1);
  expect(getIds).toEqual([posts[0].request_id]);
  const requestId=posts[0].request_id;
  expect(requestId).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
  expect(posts[0].expected_repository_revision).toBe(7);
  expect(posts[0].excluded_image_ids).toEqual([]);
  expect(posts[0].filters).toBeTruthy();
  const pendingMessage=dialog.locator('.create-message.pending');
  await expect(pendingMessage).toContainText('冻结结果待核对');
  await expect(pendingMessage).toContainText(`原请求 ${requestId}`);
  await expect(pendingMessage).toContainText('只按原身份读取回执，未重新发送冻结请求。');
  await expect(dialog.locator('.create-footer-scope')).toContainText('已选范围：尚未选择素材');
  await expect(dialog.getByText(/已核对 2 张|已冻结基线 2 张|已冻结 2 张/)).toHaveCount(0);
  await expect(dialog.getByRole('button',{name:'核对原冻结',exact:true})).toBeEnabled();
  await expect(dialog.getByRole('button',{name:'放弃原冻结',exact:true})).toBeVisible();
  await expect(dialog.getByRole('button',{name:'确认创建任务',exact:true})).toHaveCount(0);
  expect(taskCreatePosts).toBe(0);
  await page.reload();
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('button',{name:'核对原冻结',exact:true})).toBeVisible();
  expect(posts).toHaveLength(1);
  await dialog.getByRole('button',{name:'核对原冻结',exact:true}).click();
  await expect(dialog.locator('.create-scope-summary')).toContainText('已选 2 张');
  await expect(dialog.locator('.create-scope-summary')).toContainText('已排除 0 张');
  await expect(dialog.locator('.create-scope-summary')).toContainText('已冻结基线 2 张');
  await expect(dialog.locator('.create-scope-summary')).toContainText('（原回执）');
  await expect(dialog.locator('.create-footer-scope')).toContainText('已冻结基线 2 张（原回执；当前编辑尚未发布）');
  await expect(dialog.getByText('冻结结果待核对',{exact:true})).toHaveCount(0);
  await expect(dialog.getByRole('button',{name:'核对原冻结',exact:true})).toHaveCount(0);
  await expect(dialog.locator('article').getByRole('checkbox').first()).toBeChecked();
  await page.screenshot({path:info.outputPath('v61-recovered-dialog-filtered-applied-1280x720.png'),animations:'disabled'});
  expect(posts).toHaveLength(1);
  expect(getIds.length).toBe(2);
  expect(getIds.every(id=>id===requestId)).toBe(true);
  expect(membershipCalls).toBeGreaterThan(0);
  expect(taskCreatePosts).toBe(0);
});

test('edited final freeze preserves the original request across lost response, reload and manual verification',async({page},info)=>{
  await page.route('**/app/**',route=>{
    const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
  });
  const actorKey='["local","operator"]';
  const baseline:any={version:1,request_type:'ai_annotation_material_selection_v61',request_id:'11111111-1111-4111-8111-111111111111',
    project_id:'p',selection_ref:'trainselection_11111111111111111111111111111111',count:2,repository_revision:7,
    state_counts:{annotated:2},sha256:'1'.repeat(64),mode:'filtered',filters:{},excluded_count:0,effective_count:2,candidate_count:2};
  const editedPosts:any[]=[],editedGetIds:string[]=[],taskPosts:any[]=[];
  let reads=0,editedReceipt:any,editedPostCount=0,baselineReads=0;
  const rows=[{id:'m1',filename:'m1.jpg',width:32,height:32,annotation_state:'annotated',annotation_preview:[]},
    {id:'m2',filename:'m2.jpg',width:32,height:32,annotation_state:'annotated',annotation_preview:[]}];
  await page.route('**/api/**',route=>{
    const url=new URL(route.request().url()),path=url.pathname,method=route.request().method();
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'operator'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'Edited recovery project'}]});
    if(path.endsWith('/model-configs'))return route.fulfill({json:{items:[{id:'vision',name:'视觉模型',default_for_annotation:true,provider_type:'local_openai',provider_adapter:'local_openai'}]}});
    if(path.endsWith('/prompt-templates'))return route.fulfill({json:{items:[]}});
    if(path.endsWith('/labels'))return route.fulfill({json:{items:[{code:'fire',class_id:0,display_name:'明火'}]}});
    if(path.endsWith('/materials'))return route.fulfill({json:{ok:true,project_id:'p',page:1,page_size:48,total:2,total_pages:1,has_next:false,repository_revision:7,items:rows}});
    if(path.endsWith('/annotation-selections/membership')){
      const body=route.request().postDataJSON();
      return route.fulfill({json:{items:body.image_ids.filter((id:string)=>id==='m1'||id==='m2')}});
    }
    if(path.endsWith('/annotation-selections/summary')){
      const body=route.request().postDataJSON();
      expect(body).toEqual({image_ids:[],previous_ref:baseline.selection_ref,excluded_image_ids:['m1']});
      return route.fulfill({json:{count:1,repository_revision:7,state_counts:{annotated:1}}});
    }
    if(path.includes('/annotation-selections/by-request/')){
      const id=path.split('/').at(-1)!;
      if(id===baseline.request_id){baselineReads++;return route.fulfill({json:baseline})}
      editedGetIds.push(id);reads++;
      if(reads===1||!editedReceipt||editedReceipt.request_id!==id)return route.fulfill({status:404,json:{detail:{code:'NOT_FOUND'}}});
      return route.fulfill({json:editedReceipt});
    }
    if(path==='/api/v61/projects/p/annotation-selections'&&method==='POST'){
      const body=route.request().postDataJSON();
      if(body.mode==='filtered')return route.fulfill({json:baseline});
      editedPosts.push(body);editedPostCount++;
      editedReceipt={version:1,request_type:'ai_annotation_material_selection_v61',request_id:body.request_id,
        project_id:'p',selection_ref:'trainselection_22222222222222222222222222222222',count:1,repository_revision:7,
        state_counts:{annotated:1},sha256:'2'.repeat(64),mode:'edited',filters:{},previous_ref:baseline.selection_ref,
        baseline_revision:7,baseline_sha256:baseline.sha256,added_count:0,excluded_count:1,added_sha256:'3'.repeat(64),
        excluded_sha256:'4'.repeat(64)};
      return route.abort('failed');
    }
    if(path.endsWith('/annotation-tasks')&&method==='POST'){
      taskPosts.push(route.request().postDataJSON());
      return route.fulfill({status:202,json:{id:'edited-task',project_id:'p'}});
    }
    if(path.includes('/materials/')&&/\/(content|thumbnail)$/.test(path))
      return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"/>'});
    return route.fulfill({json:{ok:true,items:[]}});
  });
  await page.setViewportSize({width:1280,height:720});
  await page.goto('/app/#/projects/p/materials?create=1&material_scope=frozen');
  await page.evaluate(({baseline,actorKey})=>{
    history.replaceState({...history.state,aiCreateSelection:{projectId:'p',actorKey,imageIds:[],exclusions:[],frozen:baseline}},'');
  },{baseline,actorKey});
  await page.reload();
  const dialog=page.getByRole('dialog',{name:'创建 AI 自动标注任务',exact:true});
  await expect(dialog).toBeVisible();
  await expect(dialog.locator('.create-scope-summary')).toContainText('已冻结基线 2 张');
  expect(baselineReads).toBeGreaterThan(0);
  await dialog.locator('article').filter({hasText:'m1.jpg'}).locator('.el-checkbox').click();
  await expect(dialog.locator('.create-scope-summary')).toContainText('已选 1 张');
  await expect(dialog.locator('.create-scope-summary')).toContainText('已排除 1 张');
  await page.getByText('模型与配置',{exact:true}).click();
  await page.getByRole('radio',{name:'视觉模型',exact:true}).click();
  await page.getByRole('button',{name:'明火 fire',exact:true}).click();
  await dialog.getByRole('button',{name:'下一步',exact:true}).click();
  await expect(dialog.getByRole('button',{name:'核对原冻结',exact:true})).toBeVisible();
  await page.screenshot({path:info.outputPath('v61-pending-edited-1280x720.png'),animations:'disabled'});
  expect(editedPostCount).toBe(1);
  expect(editedGetIds).toEqual([editedPosts[0].request_id]);
  const requestId=editedPosts[0].request_id;
  // A successful GET still cannot apply the old receipt to an edited
  // selection from another generation.
  await dialog.getByRole('button',{name:'上一步',exact:true}).click();
  await dialog.locator('article').filter({hasText:'m1.jpg'}).locator('.el-checkbox').click();
  await expect(dialog.locator('.create-scope-summary')).toContainText('已选 2 张');
  await dialog.getByRole('button',{name:'核对原冻结',exact:true}).click();
  await expect(dialog.getByText('原冻结回执属于先前的选择或与保存的请求不一致，未应用；可保留当前选择或放弃原冻结。')).toBeVisible();
  await expect(dialog.getByRole('button',{name:'确认创建任务',exact:true})).toHaveCount(0);
  await expect(dialog.getByRole('button',{name:'核对原冻结',exact:true})).toBeVisible();
  expect(editedPostCount).toBe(1);
  expect(editedGetIds).toEqual([requestId,requestId]);
  const inputs=page.waitForResponse(response=>new URL(response.url()).pathname.endsWith('/model-configs'));
  const labelsLoaded=page.waitForResponse(response=>new URL(response.url()).pathname.endsWith('/labels'));
  await page.reload();
  await expect(dialog).toBeVisible();
  await inputs;await labelsLoaded;
  await expect(dialog.getByRole('button',{name:'核对原冻结',exact:true})).toBeVisible();
  await expect.poll(()=>dialog.locator('.create-scope-summary').innerText()).toContain('已选 1 张');
  await page.screenshot({path:info.outputPath('v61-pending-edited-reload-1280x720.png'),animations:'disabled'});
  expect(editedPostCount).toBe(1);
  await dialog.getByRole('button',{name:'核对原冻结',exact:true}).click();
  await expect(dialog.getByRole('button',{name:'确认创建任务',exact:true})).toBeVisible();
  await expect(dialog.locator('.confirmation-counts')).toContainText('已标注 1 张');
  await page.screenshot({path:info.outputPath('v61-recovered-edited-confirmation-1280x720.png'),animations:'disabled'});
  expect(editedPostCount).toBe(1);
  expect(editedGetIds).toEqual([requestId,requestId,requestId]);
  expect(editedReceipt.selection_ref).not.toBe(baseline.selection_ref);
  const created=page.waitForRequest(request=>request.method()==='POST'
    &&new URL(request.url()).pathname==='/api/v60/projects/p/annotation-tasks');
  await dialog.getByRole('button',{name:'确认创建任务',exact:true}).click();
  const packet=(await created).postDataJSON();
  expect(packet.selection_ref).toBe(editedReceipt.selection_ref);
  expect(packet.image_ids).toEqual([]);
  expect(packet).not.toHaveProperty('excluded_image_ids');
  await expect.poll(()=>taskPosts.length).toBe(1);
  await expect(page).toHaveURL(/\/ai\/tasks\?created=edited-task/);
});

test('material-library full-filter handoff recovers the original filtered request after reload',async({page},info)=>{
  await page.route('**/app/**',route=>{
    const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
  });
  const rows=['m1','m2'].map(id=>({id,filename:id+'.jpg',width:32,height:32,annotation_state:'annotated',annotation_preview:[],
    content_url:`/api/v61/projects/p/materials/${id}/content`,thumbnail_url:`/api/v61/projects/p/materials/${id}/content/thumbnail`}));
  let receipt:any,posts=0,reads=0;
  const getIds:string[]=[];
  await page.route('**/api/**',route=>{
    const url=new URL(route.request().url()),path=url.pathname,method=route.request().method();
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'operator'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'Material recovery project'}]});
    if(path.endsWith('/materials/ids'))return route.fulfill({json:{items:['m1'],total:2,repository_revision:7}});
    if(path.endsWith('/materials'))return route.fulfill({json:{ok:true,project_id:'p',page:1,page_size:48,total:2,total_pages:1,has_next:false,repository_revision:7,items:rows}});
    if(path.endsWith('/labels'))return route.fulfill({json:{items:[{code:'fire',class_id:0,display_name:'明火'}]}});
    if(path.endsWith('/model-configs'))return route.fulfill({json:{items:[{id:'vision',default_for_annotation:true,name:'视觉模型'}]}});
    if(path.endsWith('/prompt-templates'))return route.fulfill({json:{items:[]}});
    if(path.includes('/annotation-selections/by-request/')){
      const id=path.split('/').at(-1)!;getIds.push(id);reads++;
      if(reads===1||!receipt||receipt.request_id!==id)return route.fulfill({status:404,json:{detail:{code:'NOT_FOUND'}}});
      return route.fulfill({json:receipt});
    }
    if(path==='/api/v61/projects/p/annotation-selections'&&method==='POST'){
      posts++;
      const body=route.request().postDataJSON();
      receipt={version:1,request_type:'ai_annotation_material_selection_v61',request_id:body.request_id,
        project_id:'p',selection_ref:'trainselection_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',count:2,repository_revision:7,
        state_counts:{annotated:2},sha256:SHA,mode:'filtered',filters:{},excluded_count:0,effective_count:2,candidate_count:2};
      return route.abort('failed');
    }
    if(path.endsWith('/annotation-selections/membership')){
      const body=route.request().postDataJSON();
      return route.fulfill({json:{items:body.image_ids.filter((id:string)=>id==='m1'||id==='m2')}});
    }
    if(path.includes('/materials/')&&/\/(content|thumbnail)$/.test(path))
      return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"/>'});
    return route.fulfill({json:{ok:true,items:[]}});
  });
  await page.setViewportSize({width:1280,height:720});
  await page.goto('/app/#/projects/p/materials');
  await expect(page.locator('.material-card')).toHaveCount(2);
  await page.getByRole('button',{name:'更多选择',exact:true}).click();
  await page.getByRole('menuitem',{name:'全选筛选结果',exact:true}).click();
  await expect(page.locator('.selection-count')).toContainText('已选 2 张');
  await page.getByRole('button',{name:'AI 预标注',exact:true}).click();
  await expect(page.getByRole('button',{name:'核对原冻结',exact:true})).toBeVisible();
  expect(posts).toBe(1);
  expect(getIds).toEqual([receipt.request_id]);
  expect(reads).toBe(1);
  await page.reload();
  await expect(page.getByRole('button',{name:'核对原冻结',exact:true})).toBeVisible();
  await expect(page.locator('.selection-count')).toContainText('已选 2 张');
  await page.screenshot({path:info.outputPath('v61-pending-material-handoff-1280x720.png'),animations:'disabled'});
  expect(posts).toBe(1);
  await page.getByRole('button',{name:'核对原冻结',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'创建 AI 自动标注任务',exact:true});
  await expect(dialog).toBeVisible();
  await expect(dialog.locator('.create-scope-summary')).toContainText('已冻结基线 2 张');
  await expect(dialog.locator('article').getByRole('checkbox').first()).toBeChecked();
  await page.screenshot({path:info.outputPath('v61-recovered-material-handoff-dialog-1280x720.png'),animations:'disabled'});
  expect(posts).toBe(1);
  expect(getIds.length).toBeGreaterThanOrEqual(2);
  expect(getIds.every(id=>id===receipt.request_id)).toBe(true);
});
