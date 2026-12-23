import {test,expect} from '@playwright/test';
import {execFileSync} from 'node:child_process';
import {existsSync,readdirSync} from 'node:fs';
import {join} from 'node:path';
import {tmpdir} from 'node:os';

const worker=String.raw`
import app, sys
from platform_core.task_runtime import ArtifactStore, FencedTaskRepository, Scheduler
from platform_core.worker_registry import build_worker_registration
runtime = app.DATA_DIR / 'task_runtime'
repo = FencedTaskRepository(runtime / 'tasks.sqlite3')
artifacts = ArtifactStore(runtime / 'artifacts')
handlers, capabilities = build_worker_registration(app.DATA_DIR, {'materials'})
scheduler = Scheduler(repo, artifacts, 'isolated-browser-cleaning', handlers, capabilities)
assert scheduler.run_once()
task = repo.get(sys.argv[1])
assert task.status.value == 'SUCCEEDED', (task.status.value, task.error)
`;

const retainedBytes=String.raw`
import hashlib, json, sys
from pathlib import Path
root = Path(sys.argv[1]) / 'projects' / sys.argv[2]
requested = set(sys.argv[3:])
print(json.dumps(sorted({digest for path in root.rglob('*.png') if path.is_file()
                        if (digest := hashlib.sha256(path.read_bytes()).hexdigest()) in requested})))
`;
const corruptImage=String.raw`
import hashlib, sys
from pathlib import Path
root = Path(sys.argv[1]) / 'projects' / sys.argv[2]
target = sys.argv[3]
for path in root.rglob('*'):
    if not path.is_file():
        continue
    try:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        continue
    if digest == target:
        path.write_bytes(b'corrupted-image-bytes')
        print('CORRUPTED ' + str(path))
        break
else:
    raise SystemExit('IMAGE_FILE_NOT_FOUND')
`;
const workerAllowPartial=String.raw`
import app, sys
from platform_core.task_runtime import ArtifactStore, FencedTaskRepository, Scheduler
from platform_core.worker_registry import build_worker_registration
runtime = app.DATA_DIR / 'task_runtime'
repo = FencedTaskRepository(runtime / 'tasks.sqlite3')
artifacts = ArtifactStore(runtime / 'artifacts')
handlers, capabilities = build_worker_registration(app.DATA_DIR, {'materials'})
scheduler = Scheduler(repo, artifacts, 'isolated-browser-cleaning', handlers, capabilities)
assert scheduler.run_once()
task = repo.get(sys.argv[1])
assert task.status.value in ('SUCCEEDED', 'PARTIAL_SUCCESS'), (task.status.value, task.error)
`;

function deferred(){
  let resolve,reject;
  const promise=new Promise((ok,fail)=>{resolve=ok;reject=fail});
  return {promise,resolve,reject};
}

for(const outcome of ['keep','delete','delete-lost-ack'])test({
  keep:'Embedded AI task entry reaches the same native cleaning workspace and real worker keep receipt',
  delete:'cleaning deletion cancellation and formal receipt preserve the other materials and original bytes',
  'delete-lost-ack':'cleaning verifies original completion after the deletion confirmation ACK is lost',
}[outcome],async({page,request},info)=>{
  const remove=outcome!=='keep';
  await page.setViewportSize({width:1280,height:720});
  const setup=await request.post('/api/projects',{data:{name:'正式清洗隔离范围',labels:[{code:'person'}]}});
  expect(setup.ok()).toBe(true);
  const project=(await setup.json()).id;
  const names=remove?['clean-selected.png','clean-keep.png','clean-outside.png']:['clean-selected.png','clean-outside.png'];
  const images=[];
  for(const [i,name] of names.entries()){
    const buffer=execFileSync('python',['-c',
      "from PIL import Image,ImageDraw; import sys; i=int(sys.argv[1]); im=Image.new('RGB',(160,120),'#aec4d0'); ImageDraw.Draw(im).rectangle((12+i*20,14,94,98),fill='#bc7c42'); im.save(sys.stdout.buffer,format='PNG')",
      String(i)]);
    const upload=await request.post(`/api/projects/${project}/images`,{multipart:{
      dataset_id:'default',files:{name,mimeType:'image/png',buffer},
    }});
    expect(upload.ok()).toBe(true);
    images.push((await upload.json()).uploaded[0]);
  }
  const roots=readdirSync(tmpdir()).filter(name=>name.startsWith('xjalgo-browser-'))
    .map(name=>join(tmpdir(),name)).filter(path=>existsSync(join(path,'projects',project,'meta.json')));
  expect(roots).toHaveLength(1);
  const base=`/api/v47/projects/${project}/clean-tasks`;
  const runWorker=task=>execFileSync('python',['-c',worker,task],{encoding:'utf8',timeout:30000,
    env:{...process.env,MC_TRAIN_DATA_DIR:roots[0],MC_PLATFORM_VERSION:'browser-test',YOLO_CONFIG_DIR:join(roots[0],'ultralytics')}});
  const scope=images.slice(0,-1).map(image=>image.id);
  if(outcome==='keep'){
    await page.route('**/api/v53/bootstrap/snapshot**',route=>{
      const url=new URL(route.request().url());
      url.searchParams.set('preferred_project_id',project);
      return route.fallback({url:url.toString()});
    });
    await page.goto('/?vue_ai_tasks=1');
    await expect.poll(()=>page.evaluate(()=>Boolean(window.state?.uiReady||(typeof state!=='undefined'&&state.uiReady)))).toBe(true);
    await expect.poll(()=>page.evaluate(()=>window.state?.project?.id||(typeof state!=='undefined'?state.project?.id:''))).toBe(project);
    await page.evaluate(()=>window.setPage('AI标注任务正式浏览'));
    const directory=page.locator('section.ai-tasks');
    await expect(directory).toBeVisible({timeout:30000});
    await directory.getByRole('link',{name:'自动清洗任务',exact:true}).click();
    await expect(page).toHaveURL(new RegExp(`/app/#/projects/${project}/ai/cleaning\\?returnTo=`));
    await expect(page.locator('section.cleaning')).toBeVisible();
    await expect(page.getByRole('button',{name:/^返回旧版/})).toBeVisible();
    await expect(page.getByRole('tab',{name:'AI 标注任务',exact:true})).toBeVisible();
  }else{
    await page.goto(`/app/#/projects/${project}/ai/cleaning`);
  }
  await page.getByRole('button',{name:'创建自动清洗任务',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'创建自动清洗任务',exact:true});
  await dialog.getByText('选定图片',{exact:true}).click();
  await dialog.getByText(names[0],{exact:true}).click();
  if(remove)await dialog.getByText(names[1],{exact:true}).click();
  await expect(dialog.getByText(`最终匹配 ${scope.length} 张`,{exact:true})).toBeVisible();
  const create=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname===base);
  await dialog.getByRole('button',{name:'开始清洗',exact:true}).click();
  const receipt=await create;
  expect(receipt.ok(),await receipt.text()).toBe(true);
  const task=(await receipt.json()).id;
  expect(receipt.request().postDataJSON().selection_spec.image_ids.sort()).toEqual([...scope].sort());
  runWorker(task);
  const result=await request.get(`${base}/${task}/result`);
  expect(result.ok()).toBe(true);
  const scanned=await result.json();
  expect(scanned.task.status).toBe('awaiting_confirmation');
  expect(scanned.result.items.map(row=>row.image_id).sort()).toEqual([...scope].sort());
  await page.getByRole('button',{name:'刷新任务',exact:true}).click();
  const keep=page.getByRole('button',{name:'保留全部并确认',exact:true});
  await expect(keep).toBeVisible();
  await expect(page.getByRole('img',{name:names[0],exact:true})).toHaveJSProperty('naturalWidth',160);
  await expect(page.getByRole('link',{name:names[0],exact:true})).toHaveAttribute('href',
    `/api/v61/projects/${project}/materials/${images[0].id}/content?expected_sha256=${images[0].content_sha256}`);
  const createdTime=page.locator('time').first();
  await expect(createdTime).toHaveText(/^\d{4}\/\d{2}\/\d{2} \d{2}:\d{2}$/);
  await page.screenshot({path:info.outputPath('cleaning-real-worker-review-1280x720.png'),animations:'disabled'});
  if(remove){
    const batch=`/api/v62/projects/${project}/material-batches`;
    const observe=pathname=>page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname===pathname);
    const mutations=[];
    page.on('request',req=>{
      if(req.method()==='POST'&&[batch,`${base}/${task}/confirm`].includes(new URL(req.url()).pathname))mutations.push(req);
    });
    const before=images.map(image=>image.content_sha256).sort();
    const bytes=()=>JSON.parse(execFileSync('python',['-c',retainedBytes,roots[0],project,...before],{encoding:'utf8'}));
    expect(bytes()).toEqual(before);
    const removeCandidate=page.getByRole('checkbox',{name:`选择 ${names[0]}`,exact:true});
    const keepCandidate=page.getByRole('checkbox',{name:`选择 ${names[1]}`,exact:true});
    await expect(removeCandidate).not.toBeChecked();
    await expect(keepCandidate).not.toBeChecked();
    await expect(page.getByRole('button',{name:'预检删除已选 0 张',exact:true})).toBeDisabled();
    await page.getByRole('row',{name:new RegExp(names[0])}).locator('.el-checkbox').click();
    await expect(removeCandidate).toBeChecked();
    const preflight=page.getByRole('button',{name:'预检删除已选 1 张',exact:true});
    const deletion=page.getByRole('dialog',{name:'清洗素材删除',exact:true});
    await preflight.click();
    await expect(deletion.getByText(/保留原图字节/)).toBeVisible();
    await deletion.getByRole('button',{name:'关闭',exact:true}).last().click();
    await expect(deletion).toBeHidden();
    expect(mutations).toHaveLength(0);
    const estimate=observe(`${batch}/estimate`);
    await preflight.click();
    const preview=await (await estimate).json();
    expect(preview.count).toBe(1);
    const plan=preview.deletion_preview.plan_id;
    const accepted=observe(batch);
    await deletion.getByRole('button',{name:'确认删除',exact:true}).click();
    expect(await (await accepted).json()).toMatchObject({task_id:plan,project_id:project,operation:'DELETE_INDEX'});
    runWorker(plan);
    const original=await request.get(`${batch}/${plan}/results`);
    expect(original.ok()).toBe(true);
    expect((await original.json()).items).toEqual([expect.objectContaining({image_id:images[0].id,item_state:'succeeded'})]);
    await page.reload();
    await page.getByRole('button',{name:'详情',exact:true}).first().click();
    await page.getByRole('button',{name:'核验删除回执',exact:true}).click();
    await expect(page.getByText(/已删除 1 · 失败 0/)).toBeVisible();
    const removalStatus=page.getByRole('status').filter({hasText:/删除状态/});
    await expect(removalStatus).toContainText('删除状态 已完成');
    await expect(removalStatus.locator('span')).toHaveAttribute('title',/^(SUCCEEDED|COMPLETED)$/);
    const finalPath=`${base}/${task}/confirm`;
    const confirmButton=page.getByRole('button',{name:'核对删除任务并确认其余素材',exact:true});
    const expected={ok:true,deletion_plan_id:plan,processed_ids:[images[1].id]};
    if(outcome==='delete-lost-ack'){
      const loss=deferred();
      let finalConfirmPosts=0,lostAckSettled=false;
      page.on('request',req=>{
        if(req.method()==='POST'&&new URL(req.url()).pathname===finalPath)finalConfirmPosts++;
      });
      const afterLossList=page.waitForResponse(response=>lostAckSettled&&response.ok()
        &&response.request().method()==='GET'&&new URL(response.url()).pathname===base);
      const afterLossResult=page.waitForResponse(response=>lostAckSettled&&response.ok()
        &&response.request().method()==='GET'&&new URL(response.url()).pathname===`${base}/${task}/result`);
      await page.route(`**${finalPath}`,async route=>{
        try{
          const response=await route.fetch();
          expect(response.ok(),await response.text()).toBe(true);
          expect(await response.json()).toMatchObject(expected);
          await route.abort('failed');
          loss.resolve();
        }catch(error){loss.reject(error);throw error}
      },{times:1});
      await confirmButton.click();
      await loss.promise;
      lostAckSettled=true;
      const completed=await request.get(`${base}/${task}/result`);
      expect(completed.ok(),await completed.text()).toBe(true);
      expect((await completed.json()).task).toMatchObject({id:task,status:'done'});
      await Promise.all([afterLossList,afterLossResult]);
      const refreshButton=page.getByRole('button',{name:'刷新任务',exact:true});
      await expect(refreshButton).not.toHaveClass(/is-loading/);
      await expect(page.getByText('确认结果待核对，请刷新任务。',{exact:true}).first()).toBeVisible({timeout:15000});
      await page.screenshot({path:info.outputPath('cleaning-confirmation-unknown-1280x720.png'),animations:'disabled'});
      const manualRefresh=page.waitForResponse(response=>response.ok()
        &&response.request().method()==='GET'&&new URL(response.url()).pathname===base);
      await Promise.all([refreshButton.click(),manualRefresh]);
      await expect(page.getByText('确认结果待核对，请刷新任务。',{exact:true})).toHaveCount(0);
      expect(finalConfirmPosts).toBe(1);
    }else{
      const confirm=observe(finalPath);
      await confirmButton.click();
      expect(await (await confirm).json()).toMatchObject(expected);
      await expect(page.getByText(/已确认其余 1 张/)).toBeVisible();
    }
    expect(mutations.map(req=>new URL(req.url()).pathname)).toEqual([`${base}/${task}/confirm`,batch,`${base}/${task}/confirm`]);
    const rows=(await (await request.get(`/api/v61/projects/${project}/materials`)).json()).items;
    expect(rows.find(row=>row.id===images[0].id)).toBeUndefined();
    expect(rows.find(row=>row.id===images[1].id)).toMatchObject({processing_status:'processed',content_sha256:images[1].content_sha256});
    expect(rows.find(row=>row.id===images[2].id)).toMatchObject({processing_status:images[2].processing_status,content_sha256:images[2].content_sha256});
    expect(bytes()).toEqual(before);
    return;
  }
  const consent=page.waitForEvent('dialog',{predicate:item=>item.type()==='confirm'&&item.message().startsWith('确认保留本次全部素材')});
  const confirmation=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname===`${base}/${task}/confirm`);
  await Promise.all([keep.click(),consent.then(item=>item.accept())]);
  expect(await (await confirmation).json()).toMatchObject({ok:true,processed_ids:[images[0].id]});
  await expect(page.getByText('已确认清洗，1 张素材进入已处理。',{exact:true})).toBeVisible();
  const materials=await request.get(`/api/v61/projects/${project}/materials`);
  expect(materials.ok()).toBe(true);
  const rows=(await materials.json()).items;
  expect(rows.find(row=>row.id===images[0].id)).toMatchObject({processing_status:'processed',content_sha256:images[0].content_sha256});
  expect(rows.find(row=>row.id===images[1].id)).toMatchObject({processing_status:images[1].processing_status,content_sha256:images[1].content_sha256});
});

test('cleaning partial worker failure preserves succeeded evidence and retries without faking success',async({page,request},info)=>{
  await page.setViewportSize({width:1280,height:720});
  const setup=await request.post('/api/projects',{data:{name:'正式清洗部分失败',labels:[{code:'person'}]}});
  expect(setup.ok()).toBe(true);
  const project=(await setup.json()).id;
  const names=['partial-ok.png','partial-failed.png','partial-outside.png'];
  const images=[];
  for(const [i,name] of names.entries()){
    const buffer=execFileSync('python',['-c',
      "from PIL import Image,ImageDraw; import sys; i=int(sys.argv[1]); im=Image.new('RGB',(160,120),'#aec4d0'); ImageDraw.Draw(im).rectangle((12+i*20,14,94,98),fill='#bc7c42'); im.save(sys.stdout.buffer,format='PNG')",
      String(i)]);
    const upload=await request.post(`/api/projects/${project}/images`,{multipart:{
      dataset_id:'default',files:{name,mimeType:'image/png',buffer},
    }});
    expect(upload.ok()).toBe(true);
    images.push((await upload.json()).uploaded[0]);
  }
  const roots=readdirSync(tmpdir()).filter(name=>name.startsWith('xjalgo-browser-'))
    .map(name=>join(tmpdir(),name)).filter(path=>existsSync(join(path,'projects',project,'meta.json')));
  expect(roots).toHaveLength(1);
  const base=`/api/v47/projects/${project}/clean-tasks`;
  const runWorker=task=>execFileSync('python',['-c',workerAllowPartial,task],{encoding:'utf8',timeout:30000,
    env:{...process.env,MC_TRAIN_DATA_DIR:roots[0],MC_PLATFORM_VERSION:'browser-test',YOLO_CONFIG_DIR:join(roots[0],'ultralytics')}});
  await page.goto(`/app/#/projects/${project}/ai/cleaning`);
  await page.getByRole('button',{name:'创建自动清洗任务',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'创建自动清洗任务',exact:true});
  await dialog.getByText('选定图片',{exact:true}).click();
  await dialog.getByText(names[0],{exact:true}).click();
  await dialog.getByText(names[1],{exact:true}).click();
  const create=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname===base);
  await dialog.getByRole('button',{name:'开始清洗',exact:true}).click();
  const receipt=await create;
  expect(receipt.ok(),await receipt.text()).toBe(true);
  const task=(await receipt.json()).id;
  // The stored bytes of the second selected image change after registration, so
  // the real worker must fail that item only and keep the first one's evidence.
  execFileSync('python',['-c',corruptImage,roots[0],project,images[1].content_sha256],{encoding:'utf8'});
  runWorker(task);
  const result=await request.get(`${base}/${task}/result`);
  expect(result.ok(),await result.text()).toBe(true);
  const body=await result.json();
  expect(body.task).toMatchObject({id:task,status:'failed',stage:'partial_success'});
  const succeeded=body.result.items.find(item=>item.image_id===images[0].id);
  const failed=body.result.items.find(item=>item.image_id===images[1].id);
  expect(succeeded).toMatchObject({status:'succeeded',item_state:'succeeded'});
  expect(failed).toMatchObject({status:'failed',item_state:'failed'});
  expect(String(failed.item_error||'')).toContain('本地文件已发生变化');
  await page.getByRole('button',{name:'刷新任务',exact:true}).click();
  await expect(page.getByText('部分失败，请重试',{exact:true}).first()).toBeVisible();
  await expect(page.getByRole('button',{name:'重试失败项',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'查看失败详情',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'查看失败详情',exact:true}).click();
  await expect(page.getByText(/本地文件已发生变化/).first()).toBeVisible();
  await page.screenshot({path:info.outputPath('cleaning-partial-failure-1280x720.png'),animations:'disabled'});
  const retry=page.waitForResponse(response=>response.request().method()==='POST'
    &&new URL(response.url()).pathname===`/api/v62/projects/${project}/material-batches/${task}/retry`);
  await page.getByRole('button',{name:'重试失败项',exact:true}).click();
  const retried=await retry;
  expect(retried.ok(),await retried.text()).toBe(true);
  expect(await retried.json()).toMatchObject({task_id:task,project_id:project,operation:'CLEAN'});
  // A retried task must not fabricate success: the same changed bytes still fail
  // while the untouched item remains succeeded.
  runWorker(task);
  const again=await (await request.get(`${base}/${task}/result`)).json();
  expect(again.task).toMatchObject({id:task,status:'failed',stage:'partial_success'});
  expect(again.result.items.find(item=>item.image_id===images[0].id).item_state).toBe('succeeded');
  expect(again.result.items.find(item=>item.image_id===images[1].id).item_state).toBe('failed');
});

test('cleaning keep confirmation ACK loss verifies the original completion after refresh',async({page,request},info)=>{
  await page.setViewportSize({width:1280,height:720});
  const setup=await request.post('/api/projects',{data:{name:'正式清洗保留丢ACK',labels:[{code:'person'}]}});
  expect(setup.ok()).toBe(true);
  const project=(await setup.json()).id;
  const images=[];
  for(const [i,name] of ['keep-ack.png','keep-ack-outside.png'].entries()){
    const buffer=execFileSync('python',['-c',
      "from PIL import Image,ImageDraw; import sys; i=int(sys.argv[1]); im=Image.new('RGB',(160,120),'#aec4d0'); ImageDraw.Draw(im).rectangle((12+i*20,14,94,98),fill='#bc7c42'); im.save(sys.stdout.buffer,format='PNG')",
      String(i)]);
    const upload=await request.post(`/api/projects/${project}/images`,{multipart:{
      dataset_id:'default',files:{name,mimeType:'image/png',buffer},
    }});
    expect(upload.ok()).toBe(true);
    images.push((await upload.json()).uploaded[0]);
  }
  const roots=readdirSync(tmpdir()).filter(name=>name.startsWith('xjalgo-browser-'))
    .map(name=>join(tmpdir(),name)).filter(path=>existsSync(join(path,'projects',project,'meta.json')));
  expect(roots).toHaveLength(1);
  const base=`/api/v47/projects/${project}/clean-tasks`;
  const runWorker=task=>execFileSync('python',['-c',worker,task],{encoding:'utf8',timeout:30000,
    env:{...process.env,MC_TRAIN_DATA_DIR:roots[0],MC_PLATFORM_VERSION:'browser-test',YOLO_CONFIG_DIR:join(roots[0],'ultralytics')}});
  await page.goto(`/app/#/projects/${project}/ai/cleaning`);
  await page.getByRole('button',{name:'创建自动清洗任务',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'创建自动清洗任务',exact:true});
  await dialog.getByText('选定图片',{exact:true}).click();
  await dialog.getByText('keep-ack.png',{exact:true}).click();
  const create=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname===base);
  await dialog.getByRole('button',{name:'开始清洗',exact:true}).click();
  const receipt=await create;
  expect(receipt.ok(),await receipt.text()).toBe(true);
  const task=(await receipt.json()).id;
  runWorker(task);
  await page.getByRole('button',{name:'刷新任务',exact:true}).click();
  const keep=page.getByRole('button',{name:'保留全部并确认',exact:true});
  await expect(keep).toBeVisible();
  const finalPath=`${base}/${task}/confirm`;
  let confirmPosts=0;
  page.on('request',req=>{
    if(req.method()==='POST'&&new URL(req.url()).pathname===finalPath)confirmPosts++;
  });
  const loss=deferred();
  let lostAckSettled=false;
  const afterLossList=page.waitForResponse(response=>lostAckSettled&&response.ok()
    &&response.request().method()==='GET'&&new URL(response.url()).pathname===base);
  const afterLossResult=page.waitForResponse(response=>lostAckSettled&&response.ok()
    &&response.request().method()==='GET'&&new URL(response.url()).pathname===`${base}/${task}/result`);
  await page.route(`**${finalPath}`,async route=>{
    try{
      const response=await route.fetch();
      expect(response.ok(),await response.text()).toBe(true);
      expect(await response.json()).toMatchObject({ok:true,processed_ids:[images[0].id]});
      await route.abort('failed');
      loss.resolve();
    }catch(error){loss.reject(error);throw error}
  },{times:1});
  const consent=page.waitForEvent('dialog',{predicate:item=>item.type()==='confirm'&&item.message().startsWith('确认保留本次全部素材')});
  await Promise.all([keep.click(),consent.then(item=>item.accept())]);
  // The response was lost after the server committed the confirmation. The page
  // must verify the original completion on refresh instead of re-POSTing.
  await loss.promise;
  lostAckSettled=true;
  const completed=await request.get(`${base}/${task}/result`);
  expect(completed.ok(),await completed.text()).toBe(true);
  expect((await completed.json()).task).toMatchObject({id:task,status:'done'});
  await Promise.all([afterLossList,afterLossResult]);
  const refreshButton=page.getByRole('button',{name:'刷新任务',exact:true});
  await expect(refreshButton).not.toHaveClass(/is-loading/);
  await expect(page.getByText('确认结果待核对，请刷新任务。',{exact:true})).toHaveCount(0);
  const manualRefresh=page.waitForResponse(response=>response.ok()
    &&response.request().method()==='GET'&&new URL(response.url()).pathname===base);
  const [manualPage]=await Promise.all([manualRefresh,refreshButton.click()]);
  expect((await manualPage.json()).items.find(row=>row.id===task)).toMatchObject({id:task,status:'done'});
  await expect(page.getByText('确认结果待核对，请刷新任务。',{exact:true})).toHaveCount(0);
  await expect(page.getByText(/已完成/).first()).toBeVisible();
  const rows=(await (await request.get(`/api/v61/projects/${project}/materials`)).json()).items;
  expect(rows.find(row=>row.id===images[0].id)).toMatchObject({
    processing_status:'processed',content_sha256:images[0].content_sha256,
  });
  await expect(page.getByRole('button',{name:'保留全部并确认',exact:true})).toHaveCount(0);
  expect(confirmPosts).toBe(1);
  await page.reload();
  await expect(page.getByText(/已完成/).first()).toBeVisible();
  expect(confirmPosts).toBe(1);
  await page.screenshot({path:info.outputPath('cleaning-keep-ack-verified-1280x720.png'),animations:'disabled'});
});
