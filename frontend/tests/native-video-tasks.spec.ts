import {uxSample} from './ux-sample-evidence';
import {expect, test} from '@playwright/test';
import {resolve} from 'node:path';
import {createHash} from 'node:crypto';

for (const alreadyAccepted of [true, false]) {
test(`native video tasks recover ${alreadyAccepted ? 'an accepted' : 'an unregistered'} upload after reload`, async ({page}, info) => {
  const api = '/api/v33/projects/p/video-tasks';
  const task = {id: 'frame-task', project_id: 'p', kind: 'VIDEO_FRAMES', video_name: 'fixture.mp4', split: 'unassigned', mode: 'fixed_count',
    fixed_count: 50, dataset_id: 'default', status: 'QUEUED', progress: 0};
  let created = false;
  let stopped = false;
  let submissions=0, lookups=0, requestId='';
  let recoveryState = 'IN_FLIGHT';
  let multipart = '';
  const fields = new Map<string, string | File>();
  await page.route('**/app/**', route => {
    const name = new URL(route.request().url()).pathname.slice('/app/'.length) || 'index.html';
    return route.fulfill({path: resolve('../static/vue-app', name),
      contentType: name.endsWith('.js') ? 'text/javascript' : name.endsWith('.css') ? 'text/css' : 'text/html'});
  });
  await page.route('**/api/**', async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === '/api/auth/session') return route.fulfill({json: {authenticated: true, user: {username: '隔离用户'}}});
    if (path === '/api/projects') return route.fulfill({json: [{id: 'p', name: '项目 P'}]});
    if (path === api && request.method() === 'POST') {
      multipart = request.headers()['content-type'];
      const response = new Response(request.postDataBuffer(), {headers: {'content-type': multipart}});
      (await response.formData()).forEach((value, key) => fields.set(key, value));
      const supplied = String(fields.get('request_id') || '');
      if (submissions) expect(supplied).toBe(requestId);
      requestId = supplied;
      submissions++;
      created = alreadyAccepted || submissions > 1;
      if (submissions === 1) return route.abort();
      return route.fulfill({status: 202, json: {...task, request_id:requestId}});
    }
    if(path===api+'/by-request/'+requestId && requestId){
      lookups++;
      return route.fulfill({json:created ? {request_id:requestId,state:'ACCEPTED',task} : {request_id:requestId,state:recoveryState}});
    }
    const record = stopped ? {...task, status: 'CANCELLED'} : task;
    if (path === api) return route.fulfill({json: {items: created ? [record] : []}});
    if (path === api + '/frame-task/stop' && request.method() === 'POST') {
      stopped = true;
      return route.fulfill({json: {...task, status: 'CANCELLED'}});
    }
    if (path === api + '/frame-task') return route.fulfill({json: record});
    return route.fulfill({status: 404, json: {detail: 'unexpected ' + path}});
  });
  const entry = '/app/#/projects/p/algorithms';
  await page.goto(alreadyAccepted ? entry : 'http://training.test' + entry);
  if (!alreadyAccepted) await expect.poll(() => page.evaluate(() => globalThis.isSecureContext || !!crypto.subtle)).toBe(false);
  await page.getByRole('link', {name: '视频切帧', exact: true}).click();
  await expect(page).toHaveURL(/video-tasks$/);
  const videoHeading=page.locator('.video-tasks-heading');
  await expect(videoHeading.getByRole('heading',{name:'视频切帧',exact:true})).toBeVisible();
  await expect(videoHeading.getByRole('button',{name:'创建切帧任务',exact:true})).toBeVisible();
  await expect(page.locator('#workspace-page-actions .el-button')).toHaveCount(0);
  await expect(page.getByRole('heading',{name:'视频切帧',exact:true})).toHaveCount(1);
  const refreshVideo=page.locator('.video-workspace .page-toolbar').getByRole('button',{name:'刷新任务',exact:true});
  await expect(refreshVideo).toBeVisible();
  await expect(refreshVideo.locator('.el-icon')).toHaveCount(1);
  if(!alreadyAccepted)await page.screenshot({path:info.outputPath('ux-video-local-heading-1440x900.png'),animations:'disabled'});
  await expect(page.getByText('暂无切帧任务')).toBeVisible();
  await page.getByRole('button', {name: '创建切帧任务', exact: true}).click();
  const dialog = page.getByRole('dialog', {name: '创建切帧任务'});
  await dialog.getByLabel('上传视频文件').setInputFiles({name: 'fixture.mp4', mimeType: 'video/mp4', buffer: Buffer.from('video')});
  await expect(dialog.locator('[aria-label="已选视频文件"]')).toContainText('fixture.mp4');
  await expect(dialog.locator('[aria-label="已选视频文件"]')).toContainText('5 B');
  const sampling=page.getByRole('combobox',{name:'切帧方式',exact:true});
  await dialog.locator('.el-select__wrapper').filter({has:sampling}).click();
  await page.getByRole('option',{name:'按固定帧数',exact:true}).click();
  await expect(dialog.locator('.frame-estimate')).toContainText('设置目标数量 50 张');
  await expect(dialog.locator('.frame-estimate')).toContainText('服务端有效上限 5000 张（暂存预览单次上限 5000 张）');
  await expect(dialog.locator('.frame-estimate')).toContainText('预计最多 50 张');
  await dialog.getByRole('button', {name: '创建任务', exact: true}).click();
  await expect(dialog.getByText('创建结果未知，请按原请求核对。')).toBeVisible();
  const persisted = await page.evaluate(() => {
    const key = Object.keys(sessionStorage).find(value => value.startsWith('video-create:'))!;
    return JSON.parse(sessionStorage.getItem(key)!).fingerprint;
  });
  const chunkHash = createHash('sha256').update('video').digest();
  expect(persisted).toBe(createHash('sha256').update(chunkHash).digest('hex'));
  await page.reload();
  await expect.poll(()=>lookups).toBe(1);
  expect(submissions).toBe(1);
  if (!alreadyAccepted) {
    await expect(page.getByText('原请求正在登记，请稍后核对原请求。')).toBeVisible();
    await expect(page.getByRole('button', {name:'重试同一请求'})).toHaveCount(0);
    await expect(page.getByRole('button', {name:'创建切帧任务'})).toBeDisabled();
    recoveryState = 'UNREGISTERED';
    await page.getByRole('button', {name:'核对原请求'}).click();
    const original = page.getByLabel('重新选择原视频（fixture.mp4）');
    const retry = page.getByRole('button', {name:'重试同一请求'});
    await original.setInputFiles({name:'fixture.mp4', mimeType:'video/mp4', buffer:Buffer.from('other')});
    await retry.click();
    await expect(page.getByText('所选视频与原请求的文件不一致，请重新选择原视频。')).toBeVisible();
    expect(submissions).toBe(1);
    await original.setInputFiles({name:'fixture.mp4', mimeType:'video/mp4', buffer:Buffer.from('video')});
    await retry.click();
    await expect.poll(() => submissions).toBe(2);
  }
  const row = page.getByRole('row', {name: /fixture.mp4/});
  await expect(row).toContainText('排队中');
  expect(multipart).toMatch(/^multipart\/form-data; boundary=/);
  expect(Object.fromEntries([...fields].filter(([key]) => key !== 'video' && key !== 'request_id'))).toEqual({
    split: 'unassigned', dataset_id: 'default', backend: 'auto', mode: 'fixed_count', fixed_count: '50',
    ingestion_mode: 'preview',
  });
  expect(requestId).toMatch(/^[A-Za-z0-9_-]{12,80}$/);
  expect((fields.get('video') as File).name).toBe('fixture.mp4');
  await row.getByRole('button', {name: '停止'}).click();
  await expect(row).toContainText('已停止');
  await expect(row).toContainText('未设置最大切帧数量，以源视频有效帧为限');
  await row.getByRole('button', {name: '详情'}).click();
  const detail = page.getByRole('dialog', {name: '切帧任务详情'});
  await expect(detail).toContainText('已停止');
  if(alreadyAccepted)await uxSample(page,'video-task-detail');
  await expect(detail.getByRole('link', {name: '查看素材库'})).toHaveAttribute('href', /materials$/);
});
}

test('video task limits distinguish configured targets, maximum frames and preview cap',async({page})=>{
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 const api='/api/v33/projects/p/video-tasks';
 const previewTask={id:'preview-capped',project_id:'p',kind:'VIDEO_FRAMES',video_name:'preview.mp4',split:'unassigned',dataset_id:'default',
  mode:'fixed_count',fixed_count:8000,max_frames:3000,ingestion_mode:'preview',status:'QUEUED',progress:0};
 const autoTask={id:'auto-limited',project_id:'p',kind:'VIDEO_FRAMES',video_name:'auto.mp4',split:'unassigned',dataset_id:'default',
  mode:'interval_seconds',interval_seconds:1,max_frames:120,status:'QUEUED',progress:0};
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path===api)return route.fulfill({json:{items:[previewTask,autoTask]}});
  if(path===api+'/'+previewTask.id)return route.fulfill({json:previewTask});
  if(path===api+'/'+autoTask.id)return route.fulfill({json:autoTask});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/video-tasks');
 const previewRow=page.getByRole('row',{name:/preview\.mp4/});
 await expect(previewRow).toContainText('固定抽取 8000 帧');
 await expect(previewRow).toContainText('暂存预览本次最多 3000 张（已设置上限 3000 张，预览上限 5000 张）');
 const autoRow=page.getByRole('row',{name:/auto\.mp4/});
 await expect(autoRow).toContainText('设置最大切帧数量 120 张');
 await page.getByRole('button',{name:'创建切帧任务',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'创建切帧任务'});
 await dialog.getByLabel('上传视频文件').setInputFiles({name:'fixture.mp4',mimeType:'video/mp4',buffer:Buffer.from('video')});
 const sampling=page.getByRole('combobox',{name:'切帧方式',exact:true});
 await dialog.locator('.el-select__wrapper').filter({has:sampling}).click();
 await page.getByRole('option',{name:'按固定帧数',exact:true}).click();
 await dialog.getByLabel('固定抽取帧数').fill('8000');
 const estimate= dialog.locator('.frame-estimate');
 await expect(estimate).toContainText('设置目标数量 8000 张');
 await expect(estimate).toContainText('当前目标超过暂存预览上限，无法提交');
 await expect(estimate).toContainText('暂存预览单次上限 5000 张');
 const mode=page.getByRole('combobox',{name:'入库方式',exact:true});
 await dialog.locator('.el-select__wrapper').filter({has:mode}).click();
 await page.getByRole('option',{name:'自动入库',exact:true}).click();
 await expect(estimate).toContainText('未设置额外最大切帧数量');
 await expect(estimate).toContainText('预计最多 8000 张');
 await expect(estimate).not.toContainText('暂存预览单次上限');
});

test('video upload reports real transfer bytes and cancellation preserves the original request identity',async({page},info)=>{
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 let postCount=0,requestId='',receiptLookups=0,releasePost!:()=>void;
 const postGate=new Promise<void>(resolve=>{releasePost=resolve});
 await page.route('**/api/**',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v33/projects/p/video-tasks'&&request.method()==='POST'){
   postCount++;await postGate;
   return route.fulfill({status:202,json:{id:'upload-task',project_id:'p',kind:'VIDEO_FRAMES',video_name:'fixture.mp4',split:'unassigned',dataset_id:'default',status:'QUEUED',progress:0,request_id:requestId}});
  }
  const match=path.match(/\/video-tasks\/by-request\/([^/]+)$/);
  if(match){receiptLookups++;requestId=decodeURIComponent(match[1]);return route.fulfill({json:{request_id:requestId,state:'IN_FLIGHT'}})}
  if(path==='/api/v33/projects/p/video-tasks')return route.fulfill({json:{items:[]}});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/algorithms');
 await page.getByRole('link',{name:'视频切帧',exact:true}).click();
 await page.getByRole('button',{name:'创建切帧任务',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'创建切帧任务'});
 await page.setViewportSize({width:1440,height:900});
 await page.screenshot({path:info.outputPath('video-create-1440x900.png'),animations:'disabled'});
 await page.setViewportSize({width:768,height:820});
 await page.screenshot({path:info.outputPath('video-create-768x820.png'),animations:'disabled'});
 await page.setViewportSize({width:1440,height:900});
 await dialog.locator('.video-source').evaluate(element=>{const data=new DataTransfer();data.items.add(new File([new Uint8Array(2*1024*1024).fill(7)],'fixture.mp4',{type:'video/mp4'}));element.dispatchEvent(new DragEvent('dragover',{bubbles:true,cancelable:true,dataTransfer:data}));element.dispatchEvent(new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:data}));});
 await expect(dialog.locator('[aria-label="已选视频文件"]')).toContainText('fixture.mp4');
 await dialog.getByRole('button',{name:'创建任务',exact:true}).click();
 const progress=dialog.locator('.video-upload-progress');
 await expect(progress).toContainText('正在传输视频');
 await expect(progress).toContainText('B/秒');
 await expect(dialog.getByRole('button',{name:'取消上传并核对',exact:true})).toBeEnabled();
 await dialog.getByRole('button',{name:'取消上传并核对',exact:true}).click();
 await expect(dialog).toContainText('服务器受理状态未知');
 await expect(dialog.getByRole('button',{name:'核对原请求',exact:true})).toBeEnabled();
 await dialog.getByRole('button',{name:'核对原请求',exact:true}).click();
 await expect.poll(()=>receiptLookups).toBe(1);
 expect(postCount).toBe(1);
 expect(requestId).toMatch(/^video_[a-f0-9]{32}$/);
 releasePost();
});

test('completed video tasks keep paged frame ownership and zoomable history frames', async ({page}) => {
  await page.route('**/app/**', route => {
    const name = new URL(route.request().url()).pathname.slice('/app/'.length) || 'index.html';
    return route.fulfill({path: resolve('../static/vue-app', name),
      contentType: name.endsWith('.js') ? 'text/javascript' : name.endsWith('.css') ? 'text/css' : 'text/html'});
  });
  const api = '/api/v33/projects/p/video-tasks';
  const autoFrames = Array.from({length: 30}, (_, index) => ({
    image_id: `auto-frame-${index}`, stored_name: `auto-frame-${index}.jpg`, sha256: 'a'.repeat(64), source_frame_index: index,
  }));
  const autoTask = {id: 'auto-30', project_id: 'p', kind: 'VIDEO_FRAMES', video_name: '自动入库-30.mp4', split: 'unassigned',
    dataset_id: 'default', mode: 'fixed_count', fixed_count: 30, status: 'SUCCEEDED', progress: 100,
    result: {extracted_frames: 31, expected_frames: 31, output_ref: 'frames', materials: autoFrames}};
  const previewTask = {id: 'preview-30', project_id: 'p', kind: 'VIDEO_FRAMES', video_name: '预览后入库-30.mp4', split: 'unassigned',
    dataset_id: 'default', mode: 'fixed_count', fixed_count: 30, status: 'SUCCEEDED', progress: 100,
    result: {ingestion_mode: 'preview', extracted_frames: 30, expected_frames: 30, manifest_ref: 'manifest.json', manifest_revision: 'rev-1'}};
  const previewFrames = Array.from({length: 30}, (_, index) => ({frame_index: index, frame_time_seconds: index / 2,
    size_bytes: 4096, state: index === 26 ? 'FAILED' : 'PENDING_CONFIRMATION', ...(index === 26 ? {error: '源帧文件缺失'} : {})}));
  const svg = Buffer.from('<svg xmlns="http://www.w3.org/2000/svg" width="96" height="72"><rect width="96" height="72" fill="#5079bc"/></svg>');
  let stagedPage = 0;
  let failedFrameReads = 0;
  await page.route('**/api/**', route => {
    const request=route.request(),url=new URL(request.url()),path=url.pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path===api)return route.fulfill({json:{items:[autoTask,previewTask]}});
    if(path===api+'/auto-30')return route.fulfill({json:autoTask});
    if(path===api+'/preview-30')return route.fulfill({json:previewTask});
    if(path===api+'/preview-30/staged-frames'){
      const offset=Number(url.searchParams.get('offset')||0);stagedPage++;
      const items=previewFrames.slice(offset,offset+24);
      const next=offset+items.length<previewFrames.length?offset+items.length:null;
      return route.fulfill({json:{revision:'rev-1',total:30,next_offset:next,items,ingestion:null}});
    }
    if(path.startsWith(api+'/preview-30/staged-frames/')&&path.endsWith('/content'))
      return route.fulfill({contentType:'image/svg+xml',body:svg});
    if(path.startsWith('/api/v61/projects/p/materials/auto-frame-')&&path.endsWith('/content/thumbnail')){
      if(path.endsWith('/auto-frame-4/content/thumbnail')&&failedFrameReads++===0)return route.fulfill({status:404,body:'帧缩略图缺失'});
      return route.fulfill({contentType:'image/svg+xml',body:svg});
    }
    if(path.startsWith('/api/v61/projects/p/materials/auto-frame-')&&path.endsWith('/content'))
      return route.fulfill({contentType:'image/svg+xml',body:svg});
    return route.fulfill({status:404,json:{detail:'unexpected '+path}});
  });
  await page.goto('/app/#/projects/p/video-tasks');
  const autoRow=page.getByRole('row',{name:/自动入库-30\.mp4/});
  await expect(autoRow).toBeVisible();
  await autoRow.getByRole('button',{name:'详情',exact:true}).click();
  let detail=page.getByRole('dialog',{name:'切帧任务详情'});
  let history=detail.getByRole('region',{name:'历史切帧图像'});
  await expect(history.getByRole('status')).toContainText('任务状态：已完成');
  await expect(history.getByRole('status')).toContainText('任务记录已生成 31 张');
  await expect(history.getByRole('status')).toContainText('可查看历史帧 30 张');
  await expect(history.getByRole('status')).toContainText('第 1 / 3 页');
  await expect(history.getByRole('alert').filter({hasText:'有 1 张已生成帧不在历史帧清单中'})).toBeVisible();
  const historyCards=history.locator('.history-frame-grid article');
  await expect(historyCards).toHaveCount(12);
  await expect(historyCards.first()).toContainText('源帧 0');
  await expect(historyCards.last()).toContainText('源帧 11');
  const missing=historyCards.filter({hasText:'源帧 4'});
  await expect(missing.getByText('图片读取失败')).toBeVisible();
  const retryFrame=missing.getByRole('button',{name:'重试图片'});
  await expect(retryFrame).toBeVisible();
  await retryFrame.click();
  await expect(missing.getByText('图片读取失败')).toHaveCount(0);
  await expect(missing.getByRole('button',{name:/预览 .*源帧 4/})).toBeVisible();
  expect(failedFrameReads).toBe(2);
  await history.getByRole('button',{name:'下一页',exact:true}).click();
  await expect(history).toContainText('第 2 / 3 页');
  await expect(historyCards.last()).toContainText('源帧 23');
  await history.getByRole('button',{name:'下一页',exact:true}).click();
  await expect(history).toContainText('第 3 / 3 页');
  await expect(historyCards).toHaveCount(6);
  await expect(historyCards.first()).toContainText('源帧 24');
  await expect(historyCards.last()).toContainText('源帧 29');
  await expect(history.getByRole('button',{name:'下一页',exact:true})).toBeDisabled();
  await historyCards.filter({hasText:'源帧 24'}).getByRole('button',{name:/预览 .*源帧 24/}).click();
  const viewer=history.getByRole('group',{name:'历史帧放大查看'});
  await expect(viewer).toContainText('源帧 24 · 25 / 30');
  await expect(viewer.getByRole('button',{name:'放大图片'})).toBeVisible();
  await viewer.getByRole('button',{name:'下一帧',exact:true}).click();
  await expect(viewer).toContainText('源帧 25 · 26 / 30');
  await viewer.getByRole('button',{name:'上一帧',exact:true}).click();
  await expect(viewer).toContainText('源帧 24 · 25 / 30');
  await viewer.getByRole('button',{name:'关闭放大查看',exact:true}).click();
  await expect(viewer).toHaveCount(0);
  await expect(history).toContainText('第 3 / 3 页');
  await page.keyboard.press('Escape');
  await expect(detail).toHaveCount(0);

  const previewRow=page.getByRole('row',{name:/预览后入库-30\.mp4/});
  await previewRow.getByRole('button',{name:'查看帧与入库',exact:true}).click();
  detail=page.getByRole('dialog',{name:'切帧任务详情'});
  const staged=detail.getByRole('region',{name:'暂存切帧结果'});
  await expect(staged.getByRole('status')).toContainText('已抽取 30 张 · 待确认入库');
  const stagedCards=staged.locator('.frame-grid article');
  await expect(stagedCards).toHaveCount(24);
  await expect(stagedCards.last()).toContainText('源帧 23');
  await stagedCards.last().getByRole('button',{name:'查看详情',exact:true}).click();
  let frameViewer=staged.getByRole('group',{name:'暂存帧图片详情'});
  await expect(frameViewer).toContainText('源帧 23');
  const pageWrite=page.waitForRequest(request=>request.method()==='GET'&&new URL(request.url()).pathname===api+'/preview-30/staged-frames'&&new URL(request.url()).searchParams.get('offset')==='24');
  await frameViewer.getByRole('button',{name:'下一帧',exact:true}).click();
  await pageWrite;
  await expect(frameViewer).toContainText('源帧 24');
  const pageRead=page.waitForRequest(request=>request.method()==='GET'&&new URL(request.url()).pathname===api+'/preview-30/staged-frames'&&new URL(request.url()).searchParams.get('offset')==='0');
  await frameViewer.getByRole('button',{name:'上一帧',exact:true}).click();
  await pageRead;
  await expect(frameViewer).toContainText('源帧 23');
  await frameViewer.getByRole('button',{name:'关闭图片详情',exact:true}).click();
  await expect(frameViewer).toHaveCount(0);
  await expect(stagedCards).toHaveCount(24);
  await staged.getByRole('button',{name:'下一页',exact:true}).click();
  await expect(stagedCards).toHaveCount(6);
  await expect(stagedCards.last()).toContainText('源帧 29');
  await expect(stagedCards.filter({hasText:'源帧 26'})).toContainText('源帧文件缺失');
  await page.keyboard.press('Escape');
  await expect(detail).toHaveCount(0);

  await autoRow.getByRole('button',{name:'详情',exact:true}).click();
  detail=page.getByRole('dialog',{name:'切帧任务详情'});
  history=detail.getByRole('region',{name:'历史切帧图像'});
  await expect(history.getByRole('status')).toContainText('第 1 / 3 页');
  await expect(history.getByRole('group',{name:'历史帧放大查看'})).toHaveCount(0);
  expect(stagedPage).toBeGreaterThanOrEqual(4);
});

test('video frame viewer crosses page boundary, zooms, and restores original page scroll and opener focus',async({page},info)=>{
 await page.setViewportSize({width:1440,height:900});
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 const api='/api/v33/projects/p/video-tasks';
 const frames=Array.from({length:30},(_,index)=>({image_id:`focus-frame-${index}`,stored_name:`focus-frame-${index}.jpg`,sha256:'b'.repeat(64),source_frame_index:index}));
 const task={id:'focus-30',project_id:'p',kind:'VIDEO_FRAMES',video_name:'焦点返回-30.mp4',split:'unassigned',dataset_id:'default',
  mode:'fixed_count',fixed_count:30,status:'SUCCEEDED',progress:100,result:{extracted_frames:30,expected_frames:30,output_ref:'frames',materials:frames}};
 const svg=Buffer.from('<svg xmlns="http://www.w3.org/2000/svg" width="96" height="72"><rect width="96" height="72" fill="#5079bc"/></svg>');
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path===api)return route.fulfill({json:{items:[task]}});
  if(path===api+'/focus-30')return route.fulfill({json:task});
  if(path.startsWith('/api/v61/projects/p/materials/focus-frame-'))return route.fulfill({contentType:'image/svg+xml',body:svg});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/video-tasks');
 await page.getByRole('row',{name:/焦点返回-30\.mp4/}).getByRole('button',{name:'详情',exact:true}).click();
 const detail=page.getByRole('dialog',{name:'切帧任务详情'});
 const history=detail.getByRole('region',{name:'历史切帧图像'});
 await expect(history).toContainText('第 1 / 3 页');
 const opener=history.locator('.history-frame-grid article').filter({hasText:'源帧 11'}).getByRole('button',{name:/预览 .*源帧 11/});
 await opener.scrollIntoViewIfNeeded();
 const scrollerBefore=await page.evaluate(()=>{
  const findScroller=(start:Element|null)=>{for(let node=start;node;node=node.parentElement){const style=getComputedStyle(node);if(/(auto|scroll)/.test(style.overflowY)&&node.scrollHeight>node.clientHeight+2)return node;}return (document.scrollingElement||document.documentElement) as HTMLElement;};
  const target=document.querySelector('[aria-label="历史切帧图像"] .media-open-button');
  const host=findScroller(target);
  const max=Math.max(0,host.scrollHeight-host.clientHeight);
  const wanted=Math.min(max,Math.max(20,host.scrollTop+20));
  host.scrollTop=wanted;return {top:host.scrollTop,max};
 });
 await expect.poll(()=>page.evaluate(()=>{
  for(let node=document.querySelector('[aria-label="历史切帧图像"] .media-open-button');node;node=node.parentElement){const style=getComputedStyle(node);if(/(auto|scroll)/.test(style.overflowY)&&node.scrollHeight>node.clientHeight+2)return (node as HTMLElement).scrollTop;}return window.scrollY;
 })).toBe(scrollerBefore.top);
 await opener.click();
 const viewer=history.getByRole('group',{name:'历史帧放大查看'});
 await expect(viewer).toContainText('源帧 11 · 12 / 30');
 await expect(history).toContainText('第 1 / 3 页');
 if(scrollerBefore.max>10)await page.evaluate(()=>{
  for(let node=document.querySelector('[aria-label="历史帧放大查看"]');node;node=node.parentElement){const style=getComputedStyle(node);if(/(auto|scroll)/.test(style.overflowY)&&node.scrollHeight>node.clientHeight+2){(node as HTMLElement).scrollTop=Math.max(0,(node as HTMLElement).scrollTop-15);break;}}
 });
 await viewer.getByRole('button',{name:'下一帧',exact:true}).click();
 await expect(viewer).toContainText('源帧 12 · 13 / 30');
 await expect(history).toContainText('第 1 / 3 页');
 await viewer.getByRole('button',{name:'放大图片'}).click();
 await expect(viewer.getByText('125%',{exact:true})).toBeVisible();
 await viewer.getByRole('button',{name:'上一帧',exact:true}).click();
 await expect(viewer).toContainText('源帧 11 · 12 / 30');
 await viewer.getByRole('button',{name:'关闭放大查看',exact:true}).click();
 await expect(viewer).toHaveCount(0);
 await expect(history).toContainText('第 1 / 3 页');
 await expect.poll(()=>page.evaluate(()=>document.activeElement?.getAttribute('aria-label')||'')).toContain('源帧 11');
 if(scrollerBefore.max>10)await expect.poll(()=>page.evaluate(()=>{
  for(let node=document.querySelector('[aria-label="历史切帧图像"] .media-open-button');node;node=node.parentElement){const style=getComputedStyle(node);if(/(auto|scroll)/.test(style.overflowY)&&node.scrollHeight>node.clientHeight+2)return (node as HTMLElement).scrollTop;}return window.scrollY;
 })).toBe(scrollerBefore.top);
 await history.getByRole('button',{name:'下一页',exact:true}).click();
 await expect(history).toContainText('第 2 / 3 页');
 await expect(history.locator('.history-frame-grid article').last()).toContainText('源帧 23');
 await page.screenshot({path:info.outputPath('video-history-page2-after-return.png'),animations:'disabled'});
});

test('video tasks distinguish unknown frame counts from true zero and keep rapid detail responses bound to current task',async({page})=>{
 const api='/api/v33/projects/p/video-tasks';
 const base={project_id:'p',kind:'VIDEO_FRAMES',split:'unassigned',dataset_id:'default',mode:'fixed_count',fixed_count:30,status:'SUCCEEDED',progress:100};
 const frame=(id:string,index:number)=>({image_id:id,stored_name:`${id}.jpg`,sha256:'c'.repeat(64),source_frame_index:index});
 const unknown={...base,id:'unknown-count',video_name:'未知帧数.mp4',result:{materials:[frame('unknown-frame-0',0)]}};
 const nullCount={...base,id:'null-count',video_name:'空计数.mp4',result:{extracted_frames:null,materials:[frame('null-frame-0',0)]}};
 const zero={...base,id:'zero-count',video_name:'真实零帧.mp4',result:{extracted_frames:0,expected_frames:0,materials:[]}};
 const taskA={...base,id:'switch-a',video_name:'旧A延迟.mp4',result:{extracted_frames:0,materials:[]}};
 const taskB={...base,id:'switch-b',video_name:'切换B.mp4',result:{extracted_frames:0,materials:[]}};
 const tasks=[unknown,nullCount,zero,taskA,taskB];
 let aReads=0,releaseA!:()=>void;
 const heldA=new Promise<void>(resolve=>{releaseA=resolve});
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path===api)return route.fulfill({json:{items:tasks}});
  if(path===api+'/unknown-count')return route.fulfill({json:unknown});
  if(path===api+'/null-count')return route.fulfill({json:nullCount});
  if(path===api+'/zero-count')return route.fulfill({json:zero});
  if(path===api+'/switch-a'){
   aReads++;
   if(aReads===1){await heldA;return route.fulfill({json:{...taskA,video_name:'旧A延迟回包.mp4'}});}
   return route.fulfill({json:{...taskA,video_name:'最新A.mp4'}});
  }
  if(path===api+'/switch-b')return route.fulfill({json:{...taskB,video_name:'切换B最新.mp4'}});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/video-tasks');
 for(const [name,text] of [['未知帧数.mp4','帧数未提供'],['空计数.mp4','帧数未提供'],['真实零帧.mp4','0 张']]){
  const row=page.getByRole('row',{name:new RegExp(name)});
  await expect(row).toContainText(text);
 }
 const summary=page.locator('.video-summary');
 await expect(summary).not.toContainText('已生成 0 帧');
 await expect(summary).toContainText('部分帧数未提供');
 await page.getByRole('row',{name:/未知帧数\.mp4/}).getByRole('button',{name:'详情',exact:true}).click();
 let detail=page.getByRole('dialog',{name:'切帧任务详情'});
 await expect(detail.locator('.video-facts')).toContainText('已生成未提供');
 await expect(detail.getByRole('region',{name:'历史切帧图像'}).getByRole('status')).toContainText('任务记录已生成 未提供');
 await expect(detail.getByRole('region',{name:'历史切帧图像'})).not.toContainText('任务记录已生成 0 张');
 await page.keyboard.press('Escape');
 await expect(detail).toHaveCount(0);
 await page.getByRole('row',{name:/真实零帧\.mp4/}).getByRole('button',{name:'详情',exact:true}).click();
 detail=page.getByRole('dialog',{name:'切帧任务详情'});
 await expect(detail.locator('.video-facts')).toContainText('已生成0 张');
 const zeroHistory=detail.getByRole('region',{name:'历史切帧图像'});
 await expect(zeroHistory.getByRole('status')).toContainText('任务记录已生成 0 张');
 await expect(zeroHistory.getByRole('status')).toContainText('可查看历史帧 0 张');
 await expect(zeroHistory.getByRole('alert')).toContainText('没有可读取的帧清单');
 await page.keyboard.press('Escape');
 await expect(detail).toHaveCount(0);

 await page.getByRole('row',{name:/旧A延迟\.mp4/}).getByRole('button',{name:'详情',exact:true}).click();
 detail=page.getByRole('dialog',{name:'切帧任务详情'});
 await expect.poll(()=>aReads).toBe(1);
 await page.keyboard.press('Escape');
 await expect(detail).toHaveCount(0);
 await page.getByRole('row',{name:/切换B\.mp4/}).getByRole('button',{name:'详情',exact:true}).click();
 detail=page.getByRole('dialog',{name:'切帧任务详情'});
 await expect(detail).toContainText('切换B最新.mp4');
 await page.keyboard.press('Escape');
 await expect(detail).toHaveCount(0);
 await page.getByRole('row',{name:/旧A延迟\.mp4/}).getByRole('button',{name:'详情',exact:true}).click();
 detail=page.getByRole('dialog',{name:'切帧任务详情'});
 await expect(detail).toContainText('最新A.mp4');
 await expect.poll(()=>aReads).toBe(2);
 releaseA();
 await page.waitForTimeout(180);
 await expect(detail).toContainText('最新A.mp4');
 await expect(detail).not.toContainText('旧A延迟回包.mp4');
});
