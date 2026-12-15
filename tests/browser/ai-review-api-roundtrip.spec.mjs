import {test,expect} from '@playwright/test';
import {spawn,execFileSync} from 'node:child_process';
import {existsSync,mkdtempSync,readFileSync,readdirSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createServer} from 'node:net';

test('真实API草稿刷新与转池撤销闭环（隔离候选，非模型实测）',async({page,request},info)=>{
 test.setTimeout(90000);
 const data=mkdtempSync(join(tmpdir(),'xjalgo-browser-review-'));
 const env={...process.env,MC_TRAIN_DATA_DIR:data,MC_PLATFORM_VERSION:'browser-test',MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS:'1',YOLO_CONFIG_DIR:join(data,'ultralytics')};
 const socket=createServer();await new Promise(resolve=>socket.listen(0,'127.0.0.1',resolve));const port=socket.address().port;await new Promise(resolve=>socket.close(resolve));
 const child=spawn('python',['-m','uvicorn','app:app','--host','127.0.0.1','--port',String(port),'--log-level','info'],{env,stdio:['ignore','pipe','pipe'],windowsHide:true});
 const ready=new Promise((resolve,reject)=>{const timer=setTimeout(()=>reject(new Error('isolated server startup timeout')),30000);child.once('exit',code=>{clearTimeout(timer);reject(new Error(`isolated server exited ${code}`))});const onData=data=>{if(String(data).includes('Uvicorn running on')){clearTimeout(timer);resolve()}};child.stdout.on('data',onData);child.stderr.on('data',onData)});
 const origin=`http://127.0.0.1:${port}`;
 try{
  await ready;
  await expect.poll(async()=>{try{return (await request.get(origin+'/api/health')).status()}catch{return 0}},{timeout:30000}).toBe(200);
  // Seed the isolated server's actual startup project so reload uses the same
  // project as the review route without rewriting application state in the test.
  let project;
  await expect.poll(async()=>{
    const snapshot=await request.get(origin+'/api/v53/bootstrap/snapshot');
    if(snapshot.ok())project=(await snapshot.json()).project;
    return !!project?.id;
  },{timeout:30000}).toBe(true);
  const label=await request.post(`${origin}/api/projects/${project.id}/labels`,{data:{label:'fire',display_name:'明火'}});expect(label.ok()).toBeTruthy();
  const image=execFileSync('python',['-c',"from PIL import Image;import io,sys;b=io.BytesIO();Image.new('RGB',(1280,960),'#dde5ed').save(b,format='JPEG');sys.stdout.buffer.write(b.getvalue())"]);
  const upload=await request.post(`${origin}/api/projects/${project.id}/images`,{multipart:{files:{name:'isolated-review.jpg',mimeType:'image/jpeg',buffer:image},dataset_id:'default'}});expect(upload.ok()).toBeTruthy();const row=(await upload.json()).uploaded[0];
  const seed=`import app\nfrom platform_core.task_runtime import TaskRecord,TaskKind,TaskStatus\nfrom platform_core.annotation_candidates import CandidateStore\nr=app.shared_task_repository();a=app.shared_task_artifacts();a.atomic_write_json('browser-review-real','request.json',{'image_ids':['${row.id}'],'labels':['fire']});r.create(TaskRecord.new('browser-review-real','${project.id}',TaskKind.AI_ANNOTATION,'request.json','isolated'));s=CandidateStore(a,task_id='browser-review-real');s.initialize(labels=['fire'],total_images=1);s.append_items([{'image_id':'${row.id}','status':'success','boxes':[{'id':'box-1','label':'fire','x1':100,'y1':200,'x2':400,'y2':700}],'width':1280,'height':960,'source_content_sha256':'${row.content_sha256}'}]);l=r.claim_next('fixture',{TaskKind.AI_ANNOTATION},set());r.finish(l.task.task_id,l.lease_token,TaskStatus.AWAITING_CONFIRMATION,'candidates/manifest.json');a.atomic_write_json('browser-review-failed','request.json',{'image_ids':['${row.id}'],'labels':['fire']});r.create(TaskRecord.new('browser-review-failed','${project.id}',TaskKind.AI_ANNOTATION,'request.json','isolated-failed'));f=CandidateStore(a,task_id='browser-review-failed');f.initialize(labels=['fire'],total_images=1);f.append_items([{'image_id':'${row.id}','status':'failed','boxes':[],'error':'隔离请求合同错误','error_code':'MODEL_REQUEST_CONTRACT_INVALID','error_stage':'model_request','http_status':422,'request_id':'isolated-request','attempt_count':1,'retry_suggestion':'检查query字段'}]);l=r.claim_next('fixture',{TaskKind.AI_ANNOTATION},set());r.finish(l.task.task_id,l.lease_token,TaskStatus.FAILED,'candidates/manifest.json')`;
  execFileSync('python',['-c',seed],{env});
  const cat=await request.post(`${origin}/api/v61/projects/${project.id}/negative-pool/categories`,{data:{name:'隔离人工审核'}});expect(cat.ok()).toBeTruthy();
  const reviewUrl=origin+'/#ai-review/browser-review-real';
  const verifyReviewProject=async()=>{
    await expect.poll(()=>page.evaluate(()=>typeof state==='undefined'||!state.__startupCanonicalPainted?null:state.project?.id)).toBe(project.id);
    await expect(page.locator('.ai66-candidate-card')).toHaveCount(1);
  };
  await page.goto(reviewUrl);await verifyReviewProject();
  await page.locator('.ai-candidate-stage').first().click();await page.locator('#ai60ReviewInspector').getByRole('button',{name:'编辑候选框',exact:true}).click();
  await expect(page.locator('#ai60EditStatus')).toContainText('候选草稿');await page.evaluate(()=>window.updateAiCandidateBox60(0,'x1','120'));await page.getByRole('button',{name:'保存候选修改',exact:true}).click();await expect(page.locator('#ai60EditStatus')).toContainText('版本 1');
  await page.reload();await verifyReviewProject();
  const base=`${origin}/api/v60/projects/${project.id}/annotation-tasks/browser-review-real`;
  const persisted=await (await request.get(base+'/candidates')).json();expect(persisted.items[0].draft_revision).toBe(1);expect(persisted.items[0].boxes[0].x1).toBe(120);expect(persisted.items[0].original_boxes[0].x1).toBe(100);
  await page.locator('.ai-review-select').check();await page.getByRole('button',{name:'转入负样本池',exact:true}).click();await page.getByRole('button',{name:'预检影响范围'}).click();await expect(page.locator('#ai60TransferResult')).toContainText('弃用 1 个候选框');await page.getByRole('button',{name:'确认转入可用 1 张'}).click();await expect(page.locator('#ai60TransferResult')).toContainText('已转入 1 张');await expect(page.locator('#ai60ApproveRemaining')).toHaveText('通过剩余全部 0 张（整批结束）');
  await page.locator('#ai60TransferPanel').evaluate(node=>node.hidden=true);
  // Transferred candidates are a low-frequency filter in the immersive workbench.
  // Exercise the actual visible "更多筛选" entry instead of clicking a closed details child.
  await page.locator('.ai-review-filter-more > summary').click();
  await expect(page.locator('[data-ai66-filter="transferred"]')).toBeVisible();
  await page.locator('[data-ai66-filter="transferred"]').click();
  await expect(page.locator('.ai66-candidate-card')).toHaveCount(1);
  await page.locator('.ai-candidate-stage').first().click();
  await page.getByRole('button',{name:'查看转出记录',exact:true}).click();
  await expect(page.locator('#ai60TransferPanel')).toContainText('范围 1 张，已记录 1 张');
  await expect(page.locator('#ai60TransferPanel')).toContainText('isolated-review.jpg');
  await page.getByRole('button',{name:'撤销本次转出'}).click();await expect(page.locator('#ai60ApproveRemaining')).toHaveText('通过剩余全部 1 张（整批结束）');await page.locator('#ai60TransferPanel').getByRole('button',{name:'关闭',exact:true}).click();await page.locator('[data-ai66-filter="all"]').click();
  await page.screenshot({path:info.outputPath('real-api-review-transfer.png'),fullPage:true});
  // The confirmed GT result is durable, visible, and cannot be selected again.
  page.on('dialog',dialog=>dialog.accept());
  await page.locator('.ai-review-select').check();
  await page.locator('#ai60ApproveSelected').click();
  await expect(page.locator('.ai66-candidate-card.gt-committed')).toHaveCount(1);
  await expect(page.locator('.ai-review-committed-mark')).toContainText('已同意 · 正式入库');
  await expect(page.locator('.ai-review-select')).toBeDisabled();
  await expect(page.locator('#ai60ReviewSummary')).toContainText('已正式入库 1 张');
  await page.locator('#ai60SelectFiltered').click();
  await expect(page.locator('#ai60SelectionCount')).toContainText('选中 0 张');
  await expect(page.locator('#ai60SelectionStatus')).toContainText('可操作 0 张，排除 1 张（已正式入库 1 张）');
  const committedResult=await (await request.get(base+'/candidates?filter=committed')).json();
  expect(committedResult.total).toBe(1);
  expect(committedResult.items[0].gt_committed).toBe(true);
  await page.reload();
  await verifyReviewProject();
  await expect(page.locator('.ai66-candidate-card.gt-committed')).toHaveCount(1);
  await expect(page.locator('.ai-review-select')).toBeDisabled();
  await page.locator('.ai-review-filter-more > summary').click();
  await page.locator('[data-ai66-filter="committed"]').click();
  await expect(page.locator('.ai66-candidate-card.gt-committed')).toHaveCount(1);
  await expect(page.locator('#ai60SelectFiltered')).toBeDisabled();
  await page.evaluate(()=>window.showAiTask60('browser-review-failed'));await expect(page.locator('[data-ai-failure-details]')).toContainText('HTTP 422');const download=page.waitForEvent('download');await page.locator('[data-ai-export-format="csv"]').click();expect((await download).suggestedFilename()).toBe('annotation-errors-browser-review-failed-1.csv');
 }finally{child.kill();}
});

for(const host of ['Legacy','Vue','Embedded'])test(`${host} real cross-page AI review commits only two selected candidates to formal GT`,async({page,request},info)=>{
 const created=await request.post('/api/projects',{data:{name:'跨页审核隔离证据',labels:[{code:'fire',display_name:'明火'}]}});
 expect(created.ok()).toBe(true);
 const project=(await created.json()).id,taskId='cross-page-review-'+project;
 const generated=JSON.parse(execFileSync('python',['-c',String.raw`
import base64,io,json
from PIL import Image,ImageDraw
images=[]
for index in range(25):
    image=Image.new('RGB',(160,120),'#d8dfe4')
    draw=ImageDraw.Draw(image)
    draw.rectangle((12,15,120,100),fill='#364b5a')
    draw.rectangle((30,25,85,80),fill=(140+index,65,32))
    draw.text((4,4),str(index),fill='black')
    out=io.BytesIO()
    image.save(out,'PNG')
    images.append(base64.b64encode(out.getvalue()).decode())
print(json.dumps(images))
`],{encoding:'utf8'}));
 const form=new FormData();form.set('dataset_id','default');
 generated.forEach((content,index)=>form.append('files',new Blob([Buffer.from(content,'base64')],{type:'image/png'}),`review-frame-${index}.png`));
 const upload=await request.post(`/api/projects/${project}/images`,{multipart:form});
 expect(upload.ok(),await upload.text()).toBe(true);
 const rows=(await upload.json()).uploaded;
 expect(rows).toHaveLength(25);
 const roots=readdirSync(tmpdir()).filter(name=>name.startsWith('xjalgo-browser-')).map(name=>join(tmpdir(),name))
  .filter(root=>existsSync(join(root,'projects',project,'meta.json')));
 expect(roots).toHaveLength(1);
 execFileSync('python',['-c',String.raw`
import app,json,sys
from dataclasses import replace
from platform_core.annotation_candidates import CandidateStore
from platform_core.task_runtime import TaskKind,TaskRecord,TaskStatus
task,project=sys.argv[1:]
materials=json.load(sys.stdin)
repo,artifacts=app.shared_task_repository(),app.shared_task_artifacts()
artifacts.atomic_write_json(task,'request.json',{'image_ids':[row['id'] for row in materials],'labels':['fire']})
store=CandidateStore(artifacts,task_id=task)
store.initialize(labels=['fire'],total_images=len(materials))
store.append_items([{'image_id':row['id'],'status':'success','width':160,'height':120,
   'source_content_sha256':row['content_sha256'],'boxes':[{'id':'candidate-1','label':'fire','x1':30,'y1':25,'x2':85,'y2':80}]}
   for row in materials])
# The candidate fixture starts after inference. The browser commits through the
# actual review router, CandidateStore and AnnotationRepository.
record=TaskRecord.new(task,project,TaskKind.AI_ANNOTATION,'request.json','isolated-review')
repo.create(replace(record,status=TaskStatus.AWAITING_CONFIRMATION,stage='awaiting_confirmation',result_ref='candidates/manifest.json'),artifacts=artifacts)
`,taskId,project],{input:JSON.stringify(rows),env:{...process.env,MC_TRAIN_DATA_DIR:roots[0],MC_PLATFORM_VERSION:'browser-test',YOLO_CONFIG_DIR:join(roots[0],'ultralytics')}});
 await page.route('**/api/v53/bootstrap/snapshot**',route=>{
  const url=new URL(route.request().url());url.searchParams.set('preferred_project_id',project);return route.fallback({url:url.toString()});
 });
 await page.setViewportSize({width:1280,height:720});
 const native=host==='Vue';
 const embedded=host==='Embedded';
 const workbench=page.locator('[data-vue-ai-review] .review-workbench');
 const catalogAssets=new Map();
 if(embedded)page.on('response',response=>{
  const path=new URL(response.url()).pathname;
  if(path.startsWith('/static/vue-catalog/'))catalogAssets.set(path,response.status());
 });
 await page.goto(native?`/app/#/projects/${project}/ai/tasks/${taskId}/review`:`/${embedded?'?vue_ai_review=1':''}#ai-review/${taskId}`);
 if(embedded){
  await expect(workbench).toBeVisible();
  const manifestResponse=await request.get('/static/vue-catalog/manifest.json');
  expect(manifestResponse.ok(),await manifestResponse.text()).toBe(true);
  const manifest=await manifestResponse.json();
  const entry=manifest['src/views/AiReviewWorkbench.vue'];
  expect(entry?.isDynamicEntry).toBe(true);
  for(const file of ['catalog-preview.js','catalog-preview.css',entry.file]){
   await expect.poll(()=>catalogAssets.get('/static/vue-catalog/'+file),{message:file}).toBe(200);
  }
 }
 const cards=embedded?workbench.locator('.candidate'):page.locator(native?'.review-candidate':'.ai66-candidate-card');
 const candidateName=card=>embedded?card.locator('.candidate-title strong').textContent():native?card.locator('.review-image-link').textContent():card.getAttribute('aria-label');
 await expect(cards).toHaveCount(24);
 const firstName=await candidateName(cards.first());
 await cards.first().getByRole('checkbox').check();
 const pagination=embedded?workbench.locator('.pagination'):native?page.locator('.review-pagination'):page.getByRole('navigation',{name:'AI标注审核分页'});
 await pagination.getByRole('button',{name:'下一页',exact:true}).click();
 await expect(cards).toHaveCount(1);
 if(embedded){
  await expect.poll(()=>workbench.locator('.review-body').evaluate(body=>body.scrollTop)).toBe(0);
  await expect.poll(()=>cards.first().locator('img').evaluate(img=>img.naturalWidth)).toBe(160);
 }
 const secondName=await candidateName(cards.first());
 const selected=[firstName,secondName].map(name=>rows.find(row=>name?.includes(row.filename)).id).sort();
 expect(new Set(selected).size).toBe(2);
 await cards.first().getByRole('checkbox').check();
 const approve=page.getByRole('button',{name:native?'正式入库已选 2 张':'确认入库已选 2 张',exact:true});
 await expect(approve).toBeEnabled();
 if(!native)page.once('dialog',dialog=>dialog.accept());
 const base=`/api/v60/projects/${project}/annotation-tasks/${taskId}`;
 const attempts=[];
 await page.route(`**${base}/decisions`,async route=>{
  if(route.request().method()!=='POST')return route.continue();
  attempts.push(route.request().postDataJSON());
  const response=await route.fetch();
  expect(response.ok(),await response.text()).toBe(true);
  expect((await response.json()).applied_images).toBe(2);
  await route.abort('failed');
 });
 const recovery=page.waitForResponse(response=>response.request().method()==='GET'&&
   new URL(response.url()).pathname.startsWith(`${base}/decisions/by-request/`));
 await approve.click();
 if(native){
  const confirmation=page.getByRole('dialog',{name:'确认正式 GT 入库'});
  await expect(confirmation).toContainText('选中 2 张');
  await confirmation.getByRole('button',{name:'确认写入正式 GT'}).click();
  await page.getByRole('button',{name:'核验原入库请求',exact:true}).click();
 }
 const receipt=await recovery;
 expect(receipt.ok(),await receipt.text()).toBe(true);
 expect(attempts).toHaveLength(1);
 expect(attempts[0].decisions.map(row=>row.image_id).sort()).toEqual(selected);
 expect(await receipt.json()).toMatchObject({request_id:attempts[0].request_id,status:'completed',result:{applied_images:2}});
 const recorded=await request.get(`${base}/candidates?filter=committed`);
 expect(recorded.ok()).toBe(true);
 expect((await recorded.json()).items.map(row=>row.image_id).sort()).toEqual(selected);
 for(const row of [rows.find(row=>row.id===selected[0]),rows.find(row=>row.id===selected[1]),rows.find(row=>!selected.includes(row.id))]){
  const gt=await request.get(`/api/projects/${project}/annotations/${row.id}`);
  expect(gt.ok()).toBe(true);
  const truth=await gt.json();
  expect(truth.image.content_sha256).toBe(row.content_sha256);
  expect(truth.boxes.map(box=>box.label)).toEqual(selected.includes(row.id)?['fire']:[]);
 }
 if(embedded)await expect(cards.first()).toContainText('已同意 · 正式入库');
 else await expect(page.getByText(native?/正式入库完成 · 2 张/:/已按所选范围正式入库 2 张/)).toBeVisible();
 await page.screenshot({path:info.outputPath(`ai-review-cross-page-formal-gt-${host.toLowerCase()}.png`),animations:'disabled'});
 if(native){
  const pool=`/api/v61/projects/${project}/negative-pool`;
  const category=await request.post(pool+'/categories',{data:{name:'隔离转池复核'}});
  expect(category.ok(),await category.text()).toBe(true);
  const uncommitted=rows.find(row=>!selected.includes(row.id)&&row.filename!=='review-frame-24.png');
  const candidate=cards.filter({hasText:uncommitted.filename});
  await pagination.getByRole('button',{name:'上一页',exact:true}).click();
  await candidate.getByRole('checkbox').check();
  await page.getByRole('button',{name:'已选转负样本池',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'转入负样本池',exact:true});
  await dialog.locator('.negative-category-select .el-select__wrapper').click({timeout:5000});
  await page.getByRole('option',{name:/隔离转池复核/}).click({timeout:5000});
  await dialog.getByRole('button',{name:'预检转池',exact:true}).click();
  await expect(dialog).toContainText('范围 1 张 · 可转池 1 张');
  await dialog.getByText('确认转池范围及候选框弃用',{exact:true}).click({timeout:5000});
  const transferAck=page.waitForResponse(response=>response.request().method()==='POST'&&response.url().endsWith(base+'/negative-transfer'));
  await dialog.getByRole('button',{name:'确认转池',exact:true}).click();
  const response=await transferAck;
  expect(response.ok(),await response.text()).toBe(true);
  const packet=response.request().postDataJSON();
  expect(packet.image_ids).toEqual([uncommitted.id]);
  expect(await response.json()).toMatchObject({request_id:packet.request_id,status:'completed'});
  const transferReceipt=await request.get(base+'/negative-transfer/'+packet.request_id,{params:{own:true}});
  expect(transferReceipt.ok(),await transferReceipt.text()).toBe(true);
  expect(await transferReceipt.json()).toMatchObject({request_id:packet.request_id,status:'completed',transferred:1});
  const readMembership=async()=>{
   const response=await request.get(pool+'/ids');
   expect(response.ok(),await response.text()).toBe(true);
   return (await response.json()).items;
  };
  expect(await readMembership()).toContain(uncommitted.id);
  await expect(dialog).toContainText('转池完成');
  await page.screenshot({path:info.outputPath('vue-review-formal-transfer.png'),animations:'disabled'});
  await dialog.getByText('确认按原回执核验撤销资格',{exact:true}).click({timeout:5000});
  const undoAck=page.waitForResponse(response=>response.request().method()==='POST'&&
   new URL(response.url()).pathname.endsWith(base+'/negative-transfer/'+packet.request_id+'/undo'));
  await dialog.getByRole('button',{name:'撤销转池',exact:true}).click();
  const undone=await undoAck;
  expect(undone.ok(),await undone.text()).toBe(true);
  await expect(dialog).toContainText('已撤销');
  expect(await readMembership()).not.toContain(uncommitted.id);
  const restored=await request.get(base+'/candidates?filter=transferred');
  expect(restored.ok(),await restored.text()).toBe(true);
  expect((await restored.json()).total).toBe(0);
  const gt=await request.get(`/api/projects/${project}/annotations/${uncommitted.id}`);
  expect(gt.ok(),await gt.text()).toBe(true);
  expect(await gt.json()).toMatchObject({image:{content_sha256:uncommitted.content_sha256},boxes:[]});
 }
 if(embedded){
  // Embedded now exposes the same transfer-undo owner; prove the direct control
  // against the real negative-pool membership, not only a rendered button.
  const pool=`/api/v61/projects/${project}/negative-pool`;
  const category=await request.post(pool+'/categories',{data:{name:'隔离Embedded转池'}});
  expect(category.ok(),await category.text()).toBe(true);
  const uncommitted=rows.find(row=>!selected.includes(row.id)&&row.filename!=='review-frame-24.png');
  const candidate=cards.filter({hasText:uncommitted.filename});
  await pagination.getByRole('button',{name:'上一页',exact:true}).click();
  await expect(candidate).toHaveCount(1);
  await candidate.getByRole('checkbox').check();
  await workbench.getByRole('button',{name:'转入负样本池',exact:true}).click();
  const panel=page.locator('#ai60TransferPanel');
  await expect(panel.getByRole('heading',{name:'转入负样本池'})).toBeVisible();
  await panel.locator('#ai60TransferCategory').selectOption({label:'隔离Embedded转池'});
  await panel.getByRole('button',{name:'预检影响范围',exact:true}).click();
  await expect(panel).toContainText('可转入 1 张');
  const transferAck=page.waitForResponse(response=>response.request().method()==='POST'&&response.url().endsWith(base+'/negative-transfer'));
  await panel.getByRole('button',{name:'确认转入可用 1 张',exact:true}).click();
  const response=await transferAck;
  expect(response.ok(),await response.text()).toBe(true);
  const packet=response.request().postDataJSON();
  expect(packet.image_ids).toEqual([uncommitted.id]);
  await expect(panel).toContainText('已转入 1 张');
  await expect(panel.getByRole('button',{name:'撤销本次转出',exact:true})).toBeVisible();
  await panel.getByRole('button',{name:'关闭回执',exact:true}).click();
  await expect(panel).toBeHidden();
  const readMembership=async()=>{
   const result=await request.get(pool+'/ids');
   expect(result.ok(),await result.text()).toBe(true);
   return (await result.json()).items;
  };
  expect(await readMembership()).toContain(uncommitted.id);
  await workbench.getByRole('button',{name:/已转池/}).click();
  const transferred=cards.filter({hasText:uncommitted.filename});
  await expect(transferred).toHaveCount(1);
  await transferred.getByRole('button',{name:'查看详情',exact:true}).click();
  page.once('dialog',dialog=>void dialog.accept());
  const undoAck=page.waitForResponse(response=>response.request().method()==='POST'&&
   new URL(response.url()).pathname.endsWith(base+'/negative-transfer/'+packet.request_id+'/undo'));
  await workbench.getByRole('button',{name:'撤销原转池',exact:true}).click();
  const undo=await undoAck;
  expect(undo.ok(),await undo.text()).toBe(true);
  expect(await readMembership()).not.toContain(uncommitted.id);
 }
});

test('真实v60 Owner 跨页导出 CSV 与 JSON 保留历史诊断（隔离后端）',async({page,request},info)=>{
 test.setTimeout(120000);
 const data=mkdtempSync(join(tmpdir(),'xjalgo-browser-export-'));
 const env={...process.env,MC_TRAIN_DATA_DIR:data,MC_PLATFORM_VERSION:'browser-test',
  MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS:'1',YOLO_CONFIG_DIR:join(data,'ultralytics')};
 const socket=createServer();
 await new Promise(resolve=>socket.listen(0,'127.0.0.1',resolve));
 const {port}=socket.address();
 await new Promise(resolve=>socket.close(resolve));
 const origin=`http://127.0.0.1:${port}`;
 const child=spawn('python',['-m','uvicorn','app:app','--host','127.0.0.1','--port',String(port)],
  {env,stdio:['ignore','pipe','pipe'],windowsHide:true});
 const ready=new Promise((resolve,reject)=>{
  const timer=setTimeout(()=>reject(new Error('isolated export server startup timeout')),30000);
  child.once('exit',code=>{clearTimeout(timer);reject(new Error(`isolated export server exited ${code}`))});
  const onData=chunk=>{if(String(chunk).includes('Uvicorn running on')){clearTimeout(timer);resolve()}};
  child.stdout.on('data',onData);child.stderr.on('data',onData);
 });
 try{
  await ready;
  await expect.poll(async()=>{try{return (await request.get(origin+'/api/health')).status()}catch{return 0}},{timeout:30000}).toBe(200);
  const created=await request.post(origin+'/api/projects',{data:{name:'导出真实Owner隔离',labels:[{code:'person',display_name:'行人'}]}});
  expect(created.ok(),await created.text()).toBe(true);
  const project=(await created.json()).id,task='export-owner-101';
  execFileSync('python',['-c',String.raw`
import app, sys
from dataclasses import replace
from platform_core.annotation_candidates import CandidateStore
from platform_core.task_runtime import TaskKind, TaskRecord, TaskStatus
project, task = sys.argv[1:]
repo, artifacts = app.shared_task_repository(), app.shared_task_artifacts()
items = []
for index in range(101):
    items.append({
        'image_id': f'failed-{index}', 'filename': f'导出失败-{index}.jpg', 'status': 'failed', 'boxes': [],
        'error': '=HYPERLINK("http://evil.example","点击")' if index == 0 else f'隔离失败 {index}',
        'error_code': 'MODEL_RESPONSE_INVALID', 'error_stage': 'response_parse', 'http_status': 422,
        'attempt_count': 2, 'retry_suggestion': '核对模型返回与标签配置。',
        'returned_label': 'person', 'allowed_labels': ['person', 'vehicle'],
        'configured_queries': {'person': 'person query', 'vehicle': 'vehicle query'},
        'label_match_status': 'rejected', 'parser_source': 'model', 'zero_box': False,
        'response_summary': {'parser_source': 'model', 'structured_box_count': 0},
        'request_trace_id': f'trace-{index}', 'request_id': f'req-{index}',
        'error_history': [{'error_code': 'MODEL_TIMEOUT', 'returned_label': 'person',
                           'request_trace_id': f'past-{index}', 'error': '历史超时'}],
    })
artifacts.atomic_write_json(task, 'request.json', {'image_ids': [row['image_id'] for row in items], 'labels': ['person']})
store = CandidateStore(artifacts, task_id=task)
store.initialize(labels=['person'], total_images=len(items))
store.append_items(items)
record = TaskRecord.new(task, project, TaskKind.AI_ANNOTATION, 'request.json', 'isolated-export')
repo.create(replace(record, status=TaskStatus.AWAITING_CONFIRMATION, stage='awaiting_confirmation',
                    result_ref='candidates/manifest.json'), artifacts=artifacts)
`,project,task],{env,encoding:'utf8'});
  await page.goto(`${origin}/app/#/projects/${project}/ai/tasks?task=${task}`);
  const drawer=page.getByRole('dialog',{name:'AI 标注任务：进度与写操作',exact:true});
  await expect(drawer).toBeVisible({timeout:30000});
  const exportButton=drawer.getByRole('button',{name:'导出全部失败记录',exact:true});
  await expect(exportButton).toBeVisible({timeout:30000});
  const csvDownload=page.waitForEvent('download');
  await exportButton.click();
  await page.getByRole('menuitem',{name:'导出 CSV',exact:true}).click();
  const csv=await csvDownload;
  expect(csv.suggestedFilename()).toBe(`annotation-errors-${task}-101.csv`);
  const csvText=readFileSync(await csv.path(),'utf8');
  expect(csvText.startsWith('\ufeff')).toBe(true);
  for(const field of ['task_id','image_id','request_trace_id','error_code','error_stage',
    'retry_suggestion','allowed_labels','configured_queries','response_summary','error_history'])
    expect(csvText).toContain(`"${field}"`);
  expect(csvText).toContain('"failed-0"');
  expect(csvText).toContain('"failed-100"');
  expect(csvText).toContain('"\'=HYPERLINK(""http://evil.example"",""点击"")"');
  expect(csvText).toContain('"past-0"');
  const jsonDownload=page.waitForEvent('download');
  await exportButton.click();
  await page.getByRole('menuitem',{name:'导出 JSON',exact:true}).click();
  const json=await jsonDownload;
  expect(json.suggestedFilename()).toBe(`annotation-errors-${task}-101.json`);
  const rows=JSON.parse(readFileSync(await json.path(),'utf8'));
  expect(rows).toHaveLength(101);
  expect(rows[0]).toMatchObject({task_id:task,image_id:'failed-0',
    error:'=HYPERLINK("http://evil.example","点击")',
    allowed_labels:['person','vehicle'],
    configured_queries:{person:'person query',vehicle:'vehicle query'},
    response_summary:{parser_source:'model',structured_box_count:0}});
  expect(rows[0].error_history[0]).toMatchObject({error_code:'MODEL_TIMEOUT',request_trace_id:'past-0'});
  expect(rows[100]).toMatchObject({task_id:task,image_id:'failed-100'});
 }finally{child.kill();}
});
