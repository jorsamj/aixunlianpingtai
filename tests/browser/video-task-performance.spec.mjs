import {test, expect} from '@playwright/test';
import {execFileSync, spawn} from 'node:child_process';
import {mkdtempSync, readFileSync} from 'node:fs';
import {createServer} from 'node:net';
import {tmpdir} from 'node:os';
import {join} from 'node:path';

test('Legacy and Vue preview real video frames before confirming a filtered batch', async ({page,request}) => {
  const data=mkdtempSync(join(tmpdir(),'xjalgo-video-preview-'));
  const socket=createServer();
  await new Promise(resolve=>socket.listen(0,'127.0.0.1',resolve));
  const {port}=socket.address();
  await new Promise(resolve=>socket.close(resolve));
  const origin=`http://127.0.0.1:${port}`;
  const env={...process.env,MC_TRAIN_DATA_DIR:data,MC_PLATFORM_VERSION:'browser-test',MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS:'1'};
  const server=spawn('python',['-m','uvicorn','app:app','--host','127.0.0.1','--port',String(port)],{env,windowsHide:true,stdio:'ignore'});
  try{
    await expect.poll(async()=>{try{return (await request.get(origin+'/api/health')).status();}catch{return 0;}},{timeout:30000}).toBe(200);
    const projectResponse=await request.post(origin+'/api/projects',{data:{name:'isolated preview video',labels:[]}});
    expect(projectResponse.ok()).toBe(true);
    const {id:project}=await projectResponse.json();
    await page.route('**/api/v53/bootstrap/snapshot**',route=>{
      const url=new URL(route.request().url());url.searchParams.set('preferred_project_id',project);
      return route.continue({url:url.toString()});
    });
    const source=join(data,'fixture.avi');
    execFileSync('python',['-c',`import cv2, numpy as np, sys
writer=cv2.VideoWriter(sys.argv[1], cv2.VideoWriter_fourcc(*'MJPG'), 6.0, (64,48))
assert writer.isOpened()
for index in range(12): writer.write(np.full((48,64,3),index*15,dtype=np.uint8))
writer.release()`,source],{timeout:20000});
    const runWorker=()=>execFileSync('python',['-c',`from pathlib import Path
import sys
from platform_core.task_runtime import ArtifactStore,Scheduler,TaskKind,TaskRepository
from platform_core.video_tasks import VideoFrameHandler
data=Path(sys.argv[1]); root=data/'task_runtime'
scheduler=Scheduler(TaskRepository(root/'tasks.sqlite3'),ArtifactStore(root/'artifacts'),'browser-video-worker',
                    {TaskKind.VIDEO_FRAMES:VideoFrameHandler(data)},{'opencv'})
assert scheduler.run_once()`,data],{timeout:20000});
    await page.goto(origin+'/');
    await expect.poll(()=>page.evaluate(()=>state.project?.id||'')).toBe(project);
    await page.evaluate(()=>window.setPage('视频切帧'));
    await page.getByRole('button',{name:/创建切帧任务/}).click();
    await expect(page.getByLabel('入库方式')).toHaveValue('preview');
    await page.locator('#vf424File').setInputFiles({name:'fixture.avi',mimeType:'video/x-msvideo',buffer:readFileSync(source)});
    await page.locator('#vf424Mode').selectOption('fixed_count');
    await page.locator('#vf424Fixed').fill('5');
    const creation=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname.endsWith('/video-tasks'));
    await page.getByRole('button',{name:'创建任务',exact:true}).click();
    const receipt=await creation;
    expect(receipt.status()).toBe(202);
    const {task_id:taskId}=await receipt.json();
    runWorker();
    await page.evaluate(()=>window.refreshVideo424Delta());
    await page.locator(`[data-task-id="${taskId}"]`).getByRole('button',{name:'详情'}).click();
    const legacy=page.getByRole('region',{name:'暂存切帧结果'});
    await expect(legacy.getByRole('status')).toContainText('已抽取 5 张 · 待确认入库');
    await expect(legacy.locator('img').first()).toHaveJSProperty('complete',true);
    const materials=`${origin}/api/v61/projects/${project}/materials?source_batch_id=${taskId}`;
    expect((await (await request.get(materials)).json()).total).toBe(0);
    await page.goto(`${origin}/app/#/projects/${project}/video-tasks`);
    await page.getByRole('row').filter({hasText:taskId}).getByRole('button',{name:'详情'}).click();
    const vue=page.getByRole('region',{name:'暂存切帧结果'});
    await expect(vue.getByRole('status')).toContainText('待确认入库');
    await vue.getByRole('button',{name:'选择全部暂存帧'}).click();
    await vue.getByRole('checkbox',{name:'源帧 0'}).uncheck();
    await expect(vue.getByText(/已选 4 张/)).toBeVisible();
    const confirmation=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname.endsWith('/staged-frames/confirm'));
    await vue.getByRole('button',{name:'确认所选帧入库'}).click();
    expect((await confirmation).status()).toBe(202);
    runWorker();
    await vue.getByRole('button',{name:'刷新入库状态'}).click();
    await expect(vue.getByRole('status')).toContainText('已入库 4 · 失败 0 · 已排除 1');
    await expect(vue.getByRole('link',{name:'查看该视频入库素材'})).toHaveAttribute('href',new RegExp(`source_batch_id=${taskId}$`));
    expect((await (await request.get(materials)).json()).total).toBe(4);
  }finally{server.kill();}
});

test('video progress delta keeps row and progress nodes stable', async ({page}) => {
  const pageErrors = [];
  page.on('pageerror', error => pageErrors.push(error));

  await page.goto('/');
  await expect(page.locator('#title')).toBeVisible({timeout: 15_000});
  await expect.poll(async () => page.evaluate(() => state.project?.id || ''), {timeout: 15_000}).not.toBe('');
  const projectId = await page.evaluate(() => state.project?.id);
  expect(projectId).toBeTruthy();
  const encoded = encodeURIComponent(projectId);

  let progress = 10;
  let updatedAt = '2026-09-22T00:00:01Z';
  await page.route(`**/api/v33/projects/${encoded}/video-tasks`, async route => {
    if (route.request().method() !== 'GET') return route.continue();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({items: [{
        id:'video-perf-1',
        video_name:'progress.mp4',
        status:'RUNNING',
        task_status:'RUNNING',
        phase:'extracting',
        progress_percent:progress,
        progress,
        current_item:String(Math.round(progress)),
        result:{extracted_frames:Math.round(progress / 2)},
        mode:'fixed_count',
        fixed_count:50,
        split:'train',
        created_at:'2026-09-22T00:00:00Z',
        updated_at:updatedAt,
      }]}),
    });
  });

  await page.evaluate(() => window.setPage('视频切帧'));
  const row = page.locator('[data-task-id="video-perf-1"]');
  await expect(row).toBeVisible({timeout: 10_000});
  await expect(row).toContainText('10%');

  await page.evaluate(() => {
    window.__videoStableRow = document.querySelector('[data-task-id="video-perf-1"]');
    window.__videoStableProgress = window.__videoStableRow?.querySelector('.progress424 i') || null;
  });

  progress = 46;
  updatedAt = '2026-09-22T00:00:02Z';
  await page.evaluate(() => window.refreshVideo424Delta());
  await expect(row).toContainText('46%');
  await expect(row.locator('.progress424 i')).toHaveAttribute('data-progress', '46.00');

  expect(await page.evaluate(() => ({
    row: window.__videoStableRow === document.querySelector('[data-task-id="video-perf-1"]'),
    progress: window.__videoStableProgress === document.querySelector('[data-task-id="video-perf-1"] .progress424 i'),
  }))).toEqual({row:true, progress:true});
  expect(pageErrors).toEqual([]);
});


test('video page revisit reuses the recent task snapshot without another list request', async ({page}) => {
  let listGets = 0;
  await page.route('**/api/v33/projects/*/video-tasks', async route => {
    if (route.request().method() !== 'GET') return route.continue();
    listGets += 1;
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({items: [{
        id:'video-cache-1',
        video_name:'cached.mp4',
        status:'DONE',
        task_status:'SUCCEEDED',
        phase:'done',
        progress_percent:100,
        progress:100,
        result:{extracted_frames:12},
        mode:'fixed_count',
        fixed_count:12,
        split:'train',
        created_at:'2026-09-23T00:00:00Z',
        updated_at:'2026-09-23T00:00:01Z',
      }]}),
    });
  });

  await page.goto('/');
  await expect(page.locator('#title')).toBeVisible({timeout:15_000});
  await page.evaluate(() => window.setPage('视频切帧'));
  await expect(page.locator('[data-task-id="video-cache-1"]')).toBeVisible({timeout:10_000});
  await expect.poll(() => listGets).toBeGreaterThan(0);
  const firstVisitGets = listGets;

  await page.evaluate(() => window.setPage('工作台'));
  await expect(page.locator('#title')).toContainText('总览');
  await page.evaluate(() => window.setPage('视频切帧'));
  await expect(page.locator('[data-task-id="video-cache-1"]')).toBeVisible();
  await page.waitForTimeout(150);
  expect(listGets).toBe(firstVisitGets);
});
