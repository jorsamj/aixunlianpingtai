import {chromium, expect, test} from '@playwright/test';
import {execFileSync, spawn} from 'node:child_process';
import {mkdtempSync} from 'node:fs';
import {createServer} from 'node:net';
import {tmpdir} from 'node:os';
import {join} from 'node:path';

const seed = `
from contextlib import closing
from dataclasses import replace
import sys

import app
from platform_core.task_runtime import TaskKind, TaskRecord, TaskStatus
from platform_core.task_runtime.repository import _to_values

project = sys.argv[1]
repository = app.shared_task_repository()
records = (
    replace(TaskRecord.new(f'wall-{i:04}', project, TaskKind.TRAINING, 'request.json', 'test:scale', priority=37),
            status=TaskStatus.SUCCEEDED, stage='finished', progress=100)
    for i in range(1501)
)
with closing(repository._connect()) as connection, connection:
    values = _to_values(TaskRecord.new('schema', project, TaskKind.TRAINING, 'request.json', 'test:scale'))
    columns = ','.join(values)
    placeholders = ','.join('?' for _ in values)
    sql = f'INSERT INTO tasks ({columns}) VALUES ({placeholders})'
    connection.executemany(sql, (tuple(_to_values(task).values()) for task in records))
    for name, owner, kind in [('prepare-scale', project, TaskKind.TRAINING_PREPARE),
                               ('foreign-scale', 'another-project', TaskKind.TRAINING)]:
        task = TaskRecord.new(name, owner, kind, 'request.json', 'test:scale')
        connection.execute(sql, tuple(_to_values(task).values()))
app.shared_task_artifacts().atomic_write_json('wall-0000', 'request.json', {
    'asset_algorithm_id': 'archived-vision', 'asset_algorithm_name': '历史产线检测'
})
for index in range(1481, 1501):
    app.shared_task_artifacts().atomic_write_json(f'wall-{index:04}', 'request.json', {
        'asset_algorithm_id': 'inspection-line', 'asset_algorithm_name': '产线入口人员及防护装备检测',
        'task_name': f'固定相机回归 · 批次 {index}',
    })
app.write_json(app.project_dir(project) / 'jobs' / 'wall-0000' / 'job.json', {
    'id': 'wall-0000', 'asset_algorithm_id': 'archived-vision', 'status': 'finished',
    'completed_epochs': 2, 'best_epoch': 1,
    'training_report': {
        'metrics': {'precision': 0, 'recall': 0.65, 'map50': 0.82},
        'best_metrics': {'map50': 0.91},
        'history': [{'epoch': 1, 'map50': 0.91}, {'epoch': 2, 'map50': 0.82}]
    },
    'evaluation': {'status': 'succeeded', 'metrics': {'map50': 0.73}},
})
app.write_json(app.project_dir(project) / 'jobs' / 'index.json', [
    {'id': 'legacy-only-scale', 'task_name': '旧流程报告', 'status': 'done'},
    {'id': 'wall-0000', 'task_name': '检查低序号归档记录', 'status': 'failed'},
])
`;

test('the real desktop training wall pages 1500+ tasks with scoped history and detail', async ({request}, info) => {
  const directory=mkdtempSync(join(tmpdir(),'training-wall-browser-'));
  const socket=createServer();
  await new Promise(resolve=>socket.listen(0,'127.0.0.1',resolve));
  const {port}=socket.address();
  await new Promise(resolve=>socket.close(resolve));
  const origin=`http://127.0.0.1:${port}`;
  const env={...process.env,MC_TRAIN_DATA_DIR:directory,MC_PLATFORM_VERSION:'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS:'1',YOLO_CONFIG_DIR:join(directory,'ultralytics')};
  const server=spawn('python',['-m','uvicorn','app:app','--host','127.0.0.1','--port',String(port)],
    {env,windowsHide:true,stdio:'ignore'});
  let context;
  try {
    await expect.poll(async()=>{
      try{return (await request.get(origin+'/api/health')).status()}catch{return 0}
    },{timeout:20000}).toBe(200);
    const created=await request.post(origin+'/api/projects',{data:{name:'训练任务规模隔离',labels:[{code:'person'}]}});
    expect(created.ok()).toBe(true);
    const project=(await created.json()).id;
    execFileSync('python',['-c',seed,project],{env,timeout:20000});
    context=await chromium.launchPersistentContext(join(directory,'chrome-pc'),{
      channel:'chrome',viewport:{width:1280,height:720},
    });
    const page=context.pages()[0];
    const starts=[];
    page.on('response',response=>{
      const url=new URL(response.url());
      if(url.pathname===`/api/v62/projects/${project}/tasks`&&url.searchParams.get('wall_view')==='true')starts.push(response);
    });
    const url=`${origin}/app/#/projects/${project}/training/tasks`;
    await page.goto(url);
    await expect(page.getByText('本页 20 条 · 共 1502 条',{exact:true})).toBeVisible();
    await page.screenshot({path:info.outputPath('training-wall-dense-1280x720.png'),animations:'disabled'});
    await page.getByRole('button',{name:'收起菜单',exact:true}).click();
    await expect(page.getByRole('button',{name:'展开菜单',exact:true})).toBeVisible();
    await page.screenshot({path:info.outputPath('training-wall-collapsed-1280x720.png'),animations:'disabled'});
    await page.getByRole('button',{name:'展开菜单',exact:true}).click();
    const first=await starts[0].json();
    expect(first.counts).toMatchObject({all:1502,completed:1502,failed:0});
    await page.getByRole('button',{name:'下一页',exact:true}).click();
    await expect.poll(async()=>starts.at(-1)?.json().then(page=>page.offset)).toBe(20);
    await page.goBack();
    await expect.poll(async()=>starts.at(-1)?.json().then(page=>page.offset)).toBe(0);
    await page.goForward();
    await expect.poll(async()=>starts.at(-1)?.json().then(page=>page.offset)).toBe(20);
    const prefix=first.next_cursor.split('.').slice(0,2).join('.');
    await page.goto(`${url}?cursor=${encodeURIComponent(prefix+'.1500')}`);
    await expect(page.getByText('本页 2 条 · 共 1502 条',{exact:true})).toBeVisible();
    await expect(page.getByRole('button',{name:'下一页',exact:true})).toBeDisabled();
    await page.reload();
    await expect(page.getByText('本页 2 条 · 共 1502 条',{exact:true})).toBeVisible();
    await page.getByRole('textbox',{name:'搜索任务 ID 或阶段'}).fill('低序号归档');
    await page.getByRole('button',{name:'查询',exact:true}).click();
    await expect(page.getByText('本页 1 条 · 共 1 条',{exact:true})).toBeVisible();
    expect((await starts.at(-1).json()).items[0]).toMatchObject({task_id:'wall-0000',status:'SUCCEEDED',queue_priority:37});
    await page.screenshot({path:info.outputPath('training-wall-exact-search-1280x720.png'),animations:'disabled'});
    await page.getByRole('row').filter({hasText:'wall-0000'}).getByRole('button',{name:'详情',exact:true}).click();
    const detail=page.getByRole('dialog',{name:'任务详情',exact:true});
    await expect(detail).toBeVisible();
    await detail.getByRole('button',{name:'训练报告',exact:true}).click();
    const report=page.getByRole('dialog',{name:'训练报告与评测',exact:true});
    await report.getByText('冻结样本分布与完整技术证据',{exact:true}).click();
    await expect(report.getByRole('heading',{name:'Val 指标',exact:true})).toBeVisible();
    const validation=report.locator('section').filter({has:page.getByRole('heading',{name:'Val 指标',exact:true})}).last();
    const independent=report.locator('section').filter({has:page.getByRole('heading',{name:'独立 Test 指标',exact:true})}).last();
    const reportScroll=report.locator('.report-scroll');
    await expect(reportScroll).toBeVisible();
    await expect(reportScroll).toHaveCSS('overflow-y','auto');
    await expect(validation.getByText('0',{exact:true})).toBeVisible();
    await expect(validation.getByText('0.82',{exact:true})).toBeVisible();
    const independentMetric=independent.getByText('0.73',{exact:true});
    await expect(independentMetric).toBeVisible();
    await expect(independent.getByRole('heading',{name:'独立 Test 指标',exact:true})).toBeVisible();
    await independentMetric.scrollIntoViewIfNeeded();
    await expect(independentMetric).toBeInViewport();
    await expect(independent.getByText('未提供',{exact:true}).first()).toBeVisible();
    await page.screenshot({path:info.outputPath('training-wall-historical-report-1280x720.png'),animations:'disabled'});
    await page.goto(`${url}?cursor=${encodeURIComponent(prefix+'.1500')}`);
    await expect(page.getByText('本页 2 条 · 共 1502 条',{exact:true})).toBeVisible();
    for(const [width,height] of [[1280,720],[1366,768],[1440,900],[1920,1080]]){
      await page.setViewportSize({width,height});
      await page.screenshot({path:info.outputPath(`training-wall-last-page-${width}x${height}.png`),animations:'disabled'});
    }
    await page.setViewportSize({width:1280,height:720});
    const settings=await context.newPage();
    await settings.goto('chrome://settings/appearance',{waitUntil:'domcontentloaded'});
    for(const zoom of [1.25,1.5]){
      await settings.evaluate(value=>chrome.settingsPrivate.setDefaultZoom(value),zoom);
      await expect.poll(()=>page.evaluate(()=>devicePixelRatio)).toBe(zoom);
      await page.bringToFront();
      await expect.poll(async()=>Math.abs(await page.evaluate(()=>innerWidth)-1280/zoom)).toBeLessThan(1);
      await expect(page.getByRole('button',{name:'上一页',exact:true})).toBeInViewport();
      await page.screenshot({path:info.outputPath(`training-wall-last-page-1280x720-zoom-${zoom*100}.png`),animations:'disabled'});
      // At 125%/150% (<=1100px CSS) the task ID column is intentionally hidden.
      // The history row keeps its user-visible name and the row-scoped accessible
      // identity of its existing overflow action; locate that same row by them.
      const lastRow=page.getByRole('row').filter({has:page.getByRole('button',{name:'更多任务操作：legacy-only-scale',exact:true})});
      await expect(lastRow).toHaveCount(1);
      await expect(lastRow).toContainText('旧流程报告');
      const legacyDetail=lastRow.getByRole('button',{name:'详情',exact:true});
      await expect(legacyDetail).toHaveCount(1);
      await expect(legacyDetail).toBeEnabled();
      const scopeStart=Date.now();
      const located={rows:await lastRow.count(),details:await legacyDetail.count()};
      console.log('[training-wall-scope]',JSON.stringify({zoom,phase:'before-scroll',located,row_name:'旧流程报告',identity:'更多任务操作：legacy-only-scale',elapsed_ms:Date.now()-scopeStart}));
      await legacyDetail.evaluate(node=>node.scrollIntoView({block:'center',inline:'center'}));
      console.log('[training-wall-scope]',JSON.stringify({zoom,phase:'after-scroll',elapsed_ms:Date.now()-scopeStart}));
      await expect(legacyDetail).toBeInViewport({ratio:1});
      await expect(page.getByRole('button',{name:'上一页',exact:true})).toBeInViewport();
      await legacyDetail.click();
      const legacyDialog=page.getByRole('dialog',{name:'任务详情',exact:true});
      await expect(legacyDialog).toBeVisible();
      await expect(legacyDialog.getByRole('heading',{name:'legacy-only-scale',exact:true})).toBeVisible();
      await expect(legacyDialog).toContainText('历史任务来自旧版任务摘要');
      // Opening a task dialog installs its focus trap asynchronously and runs a
      // 0.2s enter animation. Wait for that real state instead of pressing Escape
      // while the new dialog is still entering.
      await expect.poll(()=>page.evaluate(()=>{
        const dialog=document.querySelector('.el-overlay-dialog[aria-label="任务详情"]');
        const overlay=dialog?.closest('.el-overlay');
        return !!dialog&&!!overlay&&!overlay.classList.contains('dialog-fade-enter-active')&&dialog.contains(document.activeElement);
      })).toBe(true);
      console.log('[training-wall-scope]',JSON.stringify({zoom,phase:'dialog-ready'}));
      await page.keyboard.press('Escape');
      await expect(legacyDialog).toBeHidden();
      await expect.poll(()=>page.evaluate(()=>new URLSearchParams(location.hash.split('?')[1]||'').get('task'))).toBeNull();
      const afterCloseQuery=new URLSearchParams(page.url().split('#')[1]?.split('?')[1]||'');
      expect(afterCloseQuery.get('cursor')).toBe(prefix+'.1500');
      await expect(legacyDetail).toBeFocused();
      await expect(page.getByText('本页 2 条 · 共 1502 条',{exact:true})).toBeVisible();
      await expect.poll(()=>page.evaluate(()=>document.body.classList.contains('el-popup-parent--hidden'))).toBe(false);
    }
    await page.goto(url);
    await expect(page.getByText('本页 20 条 · 共 1502 条',{exact:true})).toBeVisible();
    const rows=page.getByRole('row').filter({has:page.getByRole('button',{name:'详情',exact:true})});
    await expect(rows).toHaveCount(20);
    const lastDetails=rows.last().getByRole('button',{name:'详情',exact:true});
    const tableScroll=page.locator('.training-tasks > .el-table .el-table__body-wrapper .el-scrollbar__wrap');
    expect(await tableScroll.evaluate(node=>node.scrollHeight>node.clientHeight)).toBe(true);
    await tableScroll.evaluate(node=>{node.scrollTop=node.scrollHeight});
    await expect(lastDetails).toBeInViewport({ratio:1});
    await expect(page.getByRole('heading',{name:'训练任务',exact:true})).toBeInViewport({ratio:1});
    await expect(page.getByRole('button',{name:'下一页',exact:true})).toBeInViewport();
    await page.screenshot({path:info.outputPath('training-wall-dense-last-action-1280x720-zoom-150.png'),animations:'disabled'});
    await lastDetails.click();
    await expect(page.getByRole('dialog',{name:'任务详情',exact:true})).toBeVisible();
    for(const response of starts){
      expect(response.ok()).toBe(true);
      expect((await response.json()).items.length).toBeLessThanOrEqual(20);
    }
  } finally {
    try{await context?.close()}finally{server.kill()}
  }
});
