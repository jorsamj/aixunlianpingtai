import { chromium, expect, test, type Page } from '@playwright/test';
import {uxSample} from './ux-sample-evidence';
import { resolve } from 'node:path';
import { writeFileSync } from 'node:fs';

test('model initialization follows the current training task', async ({page}) => {
  const planDigest='a'.repeat(64), receiptDigest='b'.repeat(64), sourceSha='c'.repeat(64);
  const plan={plan_digest:planDigest,requested_strategy:'auto',resolved_strategy:'mapped_transfer',
    source_label:'母模型 80 类权重',source_kind:'mother_model',source_nc:80,target_nc:2,
    mapped_class_count:1,new_class_count:1};
  const classes=[
    {target_class_id:0,target_code:'person',target_output_name:'人员',source_class_id:0,source_name:'person',result:'BIAS_ONLY'},
    {target_class_id:1,target_code:'spark',target_output_name:'火花',source_class_id:null,source_name:null,result:'NEW_INITIALIZED'},
  ];
  const queries:string[]=[];
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),
      contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'changlian',user:{username:'测试'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'工业检测项目'}]});
    const base='/api/v62/projects/p/tasks';
    if(path===base)return route.fulfill({json:{ok:true,project_id:'p',items:[],next_cursor:null,filter_options:{}}});
    const match=path.match(/^\/api\/v62\/projects\/p\/tasks\/(verified|history|invalid|prepare)(\/model-initialization)?$/);
    if(!match)return route.fulfill({status:404,json:{detail:'未提供其他证据'}});
    const taskId=match[1];
    if(!match[2])return route.fulfill({json:{ok:true,project_id:'p',task:{
      project_id:'p',task_id:taskId,algorithm_name:'光学外观检测',kind:taskId==='prepare'?'TRAINING_PREPARE':'TRAINING',
      status:'SUCCEEDED',
    }}});
    expect(route.request().method()).toBe('GET');
    queries.push(taskId);
    const historical=taskId==='history';
    const verified=taskId==='verified';
    return route.fulfill({json:{ok:true,task_id:taskId,status:historical?'historical':verified?'verified':'invalid_evidence',
      available:!historical,source:historical?'':'task_artifact',attempt:historical?0:2,
      contract:{status:historical?'historical':'managed',source:'frozen_payload'},plan:historical?null:plan,
      verification:{valid:verified,code:verified?'':historical?'TRANSFER_RECEIPT_MISSING':'TRANSFER_RECEIPT_ATTEMPT_MISMATCH'},
      receipt:historical?null:{task_id:taskId,status:'verified',plan_digest:planDigest,receipt_digest:receiptDigest,
        source_kind:'mother_model',source_sha256:sourceSha,execution_attempt:verified?2:1,actual_strategy:'mapped_transfer',class_results:classes},
    }});
  });
  const entry='/app/#/projects/p/training/tasks?task=';
  const dialog=page.getByRole('dialog',{name:'任务详情'});
  const panel=dialog.getByRole('region',{name:'模型初始化回执',exact:true});
  await page.goto(entry+'verified');
  await dialog.getByRole('tab',{name:'数据与配置'}).click();
  await expect(panel.getByText('已核验',{exact:true})).toBeVisible();
  await expect(panel.getByText(sourceSha,{exact:true})).toBeVisible();
  await panel.getByText('类别执行结果（2 类）',{exact:true}).click();
  await expect(panel.getByRole('row',{name:/人员.*person.*仅迁移偏置/})).toBeVisible();
  await expect(panel.getByRole('row',{name:/火花.*spark.*无来源类别.*新初始化/})).toBeVisible();
  await panel.getByText('冻结的初始化计划',{exact:true}).click();
  await expect(panel.getByText(planDigest,{exact:true})).toBeVisible();
  await uxSample(page,'training-initialization-verified');
  await panel.getByRole('button',{name:'刷新回执'}).click();
  await expect.poll(()=>queries.filter(id=>id==='verified').length).toBe(2);

  await page.goto(entry+'invalid');
  await dialog.getByRole('tab',{name:'数据与配置'}).click();
  await expect(panel.getByText('证据缺失或未通过核验',{exact:true})).toBeVisible();
  await expect(panel.getByText('TRANSFER_RECEIPT_ATTEMPT_MISMATCH',{exact:false})).toBeVisible();
  await expect(panel.getByText(sourceSha,{exact:true})).toHaveCount(0);
  await expect(panel.getByRole('table')).toHaveCount(0);
  await uxSample(page,'training-initialization-unverified');

  await page.goto(entry+'history');
  await dialog.getByRole('tab',{name:'数据与配置'}).click();
  await expect(panel.getByText('历史任务不适用',{exact:true})).toBeVisible();
  await expect(panel.getByText('冻结的初始化计划',{exact:true})).toHaveCount(0);
  await page.goto(entry+'prepare');
  await expect(dialog.getByRole('heading',{name:'光学外观检测',exact:true})).toBeVisible();
  await expect(panel).toHaveCount(0);
  expect(queries).not.toContain('prepare');
});


test('native training tasks preserve cursor, detail identity and cancellation truth', async ({page}) => {
  const requests: string[] = [];
  const parent = {project_id:'p',task_id:'t',kind:'TRAINING',status:'CANCEL_REQUESTED',phase:'cancelling',
    progress_percent:100,worker_id:'worker-1',resource_key:'training:auto',error:'等待进程退出',related_task_id:'trainprep_t'};
  const child = {project_id:'p',task_id:'trainprep_t',kind:'TRAINING_PREPARE',status:'SUCCEEDED',related_task_id:'t'};
  await page.route('**/app/**', route => {
    const path = new URL(route.request().url()).pathname.slice(5) || 'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),
      contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**', route => {
    const url = new URL(route.request().url());
    const path = url.pathname;
    requests.push(path);
    expect(route.request().method()).toBe('GET');
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'测试'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v62/projects/p/tasks'){
      expect(url.searchParams.get('reader_view')).toBe('true');
      expect(url.searchParams.get('limit')).toBe('20');
      expect(url.searchParams.get('query')).toBe('train');
      const next = url.searchParams.get('cursor')==='next';
      return route.fulfill({json:{ok:true,project_id:'p',items:[next?child:parent],
        next_cursor:next?null:'next',filter_options:{status:['QUEUED','CANCEL_REQUESTED'],kind:['TRAINING','TRAINING_PREPARE']}}});
    }
    if(path.endsWith('/jobs/t/log'))return route.fulfill({contentType:'text/plain',body:'checkpoint log'});
    const task = path.endsWith('/trainprep_t') ? child : path.endsWith('/foreign') ? {...parent,task_id:'foreign',project_id:'q'} : parent;
    return route.fulfill({json:{ok:true,project_id:'p',task}});
  });

  await page.goto('/app/#/projects/p/training/tasks?query=train');
  // The authority is CANCEL_REQUESTED at 100%: the same task row must show the
  // in-flight cancellation status and its localized phase, never a success label.
  const parentRow=page.getByRole('row').filter({has:page.getByRole('checkbox',{name:'选择当前行',exact:true})});
  await expect(parentRow).toHaveCount(1);
  await expect(parentRow.getByRole('cell',{name:'已请求取消',exact:true})).toBeVisible();
  const progressCell=parentRow.locator('.task-progress-cell');
  await expect(progressCell).toBeVisible();
  await expect(progressCell.locator('.task-progress-phase')).toHaveText('正在停止');
  await expect(progressCell.locator('.task-progress-pct')).toHaveText('100%');
  await expect(progressCell).not.toHaveClass(/is-complete/);
  await expect(parentRow.getByRole('cell',{name:'已完成',exact:true})).toHaveCount(0);
  await page.getByRole('button',{name:'下一页'}).click();
  await expect(page.getByRole('cell',{name:'trainprep_t',exact:true})).toBeVisible();
  await expect(page).toHaveURL(/cursor=next/);
  await page.getByRole('button',{name:'详情',exact:true}).click();
  const drawer = page.getByRole('dialog',{name:'任务详情'});
  await drawer.getByRole('button',{name:'更多任务操作'}).click();
  await page.getByRole('menuitem',{name:'打开准备子任务'}).click();
  await expect(drawer).toContainText('worker-1');
  await expect(drawer).toContainText('training:auto');
  await expect(drawer).toContainText('等待进程退出');
  await drawer.getByRole('tab',{name:'日志与诊断'}).click();
  await expect(drawer.getByRole('region',{name:'训练日志'})).toContainText('checkpoint log');
  await expect(drawer.getByRole('link',{name:'前往停止任务'})).toHaveCount(0);
  // Low-frequency legacy bridges live in 更多任务操作; the header keeps its primary actions.
  await drawer.getByRole('button',{name:'更多任务操作'}).click();
  await expect(page.getByRole('link',{name:/完整任务操作与恢复/})).toHaveCount(0);
  await page.reload();
  await expect(drawer).toContainText('已请求取消 (CANCEL_REQUESTED)');
  await page.goto('/app/#/projects/p/training/tasks?query=train&task=foreign');
  await expect(drawer).toContainText('任务详情身份不一致');
  expect(requests).not.toContain('/api/projects/p/jobs/foreign/log');
});


test('native training stop requires confirmation and never reports CANCEL_REQUESTED as cancelled', async ({page}, info) => {
  const task = {project_id:'p',task_id:'t',kind:'TRAINING',status:'RUNNING',phase:'training',progress_percent:40};
  let stops = 0;
  await page.route('**/app/**', route => {
    const path = new URL(route.request().url()).pathname.slice(5) || 'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),
      contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**', route => {
    const url = new URL(route.request().url()), path = url.pathname, method = route.request().method();
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'测试'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v62/projects/p/tasks'&&method==='GET')
      return route.fulfill({json:{ok:true,project_id:'p',items:[task],next_cursor:null,
        filter_options:{status:['RUNNING','CANCEL_REQUESTED'],kind:['TRAINING']}}});
    if(path==='/api/v62/projects/p/tasks/t/cancel'&&method==='POST'){
      stops += 1;
      return route.fulfill({status:202,json:{...task,status:'CANCEL_REQUESTED',phase:'cancelling'}});
    }
    if(path==='/api/v62/projects/p/training-tasks/t/recovery')
      return route.fulfill({json:{ok:true,recovery:{task_id:'t',project_id:'p',task_status:'RUNNING',
        available:false,recoverable:false,checkpoint_available:false,recovery_action:null}}});
    if(path==='/api/v62/projects/p/tasks/t'&&method==='GET')
      return route.fulfill({json:{ok:true,project_id:'p',task}});
    if(path.endsWith('/jobs/t/log'))return route.fulfill({contentType:'text/plain',body:''});
    return route.fulfill({status:404,json:{detail:'unhandled'}});
  });
  await page.setViewportSize({width:1440,height:900});
  await page.goto('/app/#/projects/p/training/tasks');
  const tasksHeading=page.locator('.training-tasks-heading');
  await expect(tasksHeading.getByRole('heading',{name:'训练任务',exact:true})).toBeVisible();
  await expect(tasksHeading.getByRole('button',{name:'新建训练',exact:true})).toBeVisible();
  await expect(tasksHeading.getByRole('button',{name:/批量操作|退出批量/})).toBeVisible();
  await expect(page.locator('#workspace-page-actions .el-button')).toHaveCount(0);
  await expect(page.getByRole('heading',{name:'训练任务',exact:true})).toHaveCount(1);
  await page.screenshot({path:info.outputPath('ux-training-local-heading-1440x900.png'),animations:'disabled'});
  await page.goto('/app/#/projects/p/training/tasks?task=t');
  const drawer = page.getByRole('dialog',{name:'任务详情'});
  await expect(drawer.getByRole('button',{name:'停止任务',exact:true})).toBeVisible();
  expect(stops).toBe(0);
  page.on('dialog', dialog => dialog.accept());
  await drawer.getByRole('button',{name:'停止任务',exact:true}).click();
  await expect(drawer).toContainText('停止请求已记录', {timeout:10000});
  expect(stops).toBe(1);
  await expect(drawer).toContainText('已请求取消 (CANCEL_REQUESTED)');
  await expect(drawer).not.toContainText('已取消 (CANCELLED)');
});

test('the curves tab names the real stage instead of one empty chart', async ({page}) => {
  const queued = {project_id:'p',task_id:'q',kind:'TRAINING',status:'QUEUED',phase:'training_input_pending',attempt:0};
  const running = {project_id:'p',task_id:'r',kind:'TRAINING',status:'RUNNING',phase:'training',attempt:2,retry_of:'q'};
  await page.route('**/app/**', route => {
    const path = new URL(route.request().url()).pathname.slice(5) || 'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),
      contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'测试'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v62/projects/p/tasks')return route.fulfill({json:{ok:true,project_id:'p',
      items:[queued,running],next_cursor:null,filter_options:{status:['QUEUED','RUNNING'],kind:['TRAINING']}}});
    if(path==='/api/v62/projects/p/tasks/q')return route.fulfill({json:{ok:true,project_id:'p',task:queued}});
    if(path==='/api/v62/projects/p/tasks/r')return route.fulfill({json:{ok:true,project_id:'p',task:running}});
    if(path==='/api/v62/projects/p/training-tasks/q/recovery'||path==='/api/v62/projects/p/training-tasks/r/recovery')
      return route.fulfill({json:{ok:true,recovery:{}}});
    if(path.startsWith('/api/projects/p/jobs/')){
      const id=path.split('/')[4]||'q';
      return route.fulfill({json:{id,task_id:id,project_id:'p',runtime_metrics:{epochs:[]}}});
    }
    if(path.includes('/jobs/')&&path.endsWith('/report')){
      const id=path.split('/')[6]||'q';
      return route.fulfill({json:{ok:true,project_id:'p',job_id:id,algorithm_id:'',version_id:'',
        state:'NOT_GENERATED',history:[],history_total:0,result:{status:'QUEUED'}}});
    }
    return route.fulfill({status:404,json:{detail:'unhandled'}});
  });
  await page.goto('/app/#/projects/p/training/tasks?task=q');
  const drawer = page.getByRole('dialog',{name:'任务详情'});
  await expect(drawer.getByRole('tab',{name:'训练曲线'})).toBeVisible();
  await expect(drawer.getByText('任务尚未开始训练，暂无已记录的 Epoch 指标；开始后会按 Epoch 追加。')).toBeVisible();
  await page.goto('/app/#/projects/p/training/tasks?task=r');
  await expect(page.getByRole('dialog',{name:'任务详情'})).toContainText('训练已开始，但还没有记录到第一个 Epoch 指标');
  // The real current attempt and its retry origin stay visible, not inferred.
  await expect(page.getByRole('dialog',{name:'任务详情'})).toContainText('执行尝试');
  await expect(page.getByRole('dialog',{name:'任务详情'})).toContainText('重试自');
});


test('native training recovery posts only a server-authorized checkpoint revalidation', async ({page}) => {
  const task = {project_id:'p',task_id:'t',kind:'TRAINING',status:'FAILED',phase:'final_validation',
    error:'final validation failed'};
  let posts = 0, payload = null;
  await page.route('**/app/**', route => {
    const path = new URL(route.request().url()).pathname.slice(5) || 'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),
      contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**', route => {
    const url = new URL(route.request().url()), path = url.pathname, method = route.request().method();
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'测试'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v62/projects/p/tasks'&&method==='GET')
      return route.fulfill({json:{ok:true,project_id:'p',items:[task],next_cursor:null,
        filter_options:{status:['FAILED'],kind:['TRAINING']}}});
    if(path==='/api/v62/projects/p/training-tasks/t/recovery'&&method==='GET')
      return route.fulfill({json:{ok:true,recovery:{task_id:'t',project_id:'p',task_status:'FAILED',
        available:true,recoverable:true,checkpoint_available:true,
        recovery_action:'revalidate_checkpoint',failure_stage:'final_validation'}}});
    if(path==='/api/v62/projects/p/training-tasks/t/recovery'&&method==='POST'){
      posts += 1; payload = route.request().postDataJSON();
      return route.fulfill({status:202,json:{ok:true,task_id:'t',status:'FAILED',
        stage:'recovery_queued',attempt:2,recovery_requested:true,recovery_action:'revalidate_checkpoint'}});
    }
    if(path==='/api/v62/projects/p/tasks/t'&&method==='GET')
      return route.fulfill({json:{ok:true,project_id:'p',task}});
    if(path.endsWith('/jobs/t/log'))return route.fulfill({contentType:'text/plain',body:''});
    return route.fulfill({status:404,json:{detail:'unhandled'}});
  });
  await page.goto('/app/#/projects/p/training/tasks?task=t');
  const drawer = page.getByRole('dialog',{name:'任务详情'});
  await expect(drawer).toContainText('FAILED');
  const failure = drawer.getByRole('region',{name:'当前任务状态'});
  await expect(failure).toContainText('最终模型验证失败');
  await expect(failure).toContainText('查看最终验证日志与诊断，确认失败原因后决定是否恢复或重试。');
  await expect(failure).not.toContainText('final validation failed');
  await expect(failure).toBeInViewport();
  await uxSample(page,'training-task-failed');
  const recover = drawer.getByRole('button',{name:'恢复结果校验',exact:true});
  await expect(recover).toBeVisible({timeout:10000});
  await drawer.getByRole('tab',{name:'日志与诊断'}).click();
  const technical=drawer.locator('details.detail-config').filter({hasText:'技术诊断'});
  const rawError=technical.getByText('final validation failed',{exact:true});
  await expect(technical).toBeVisible();
  await expect(technical).not.toHaveAttribute('open');
  await expect(rawError).toBeHidden();
  const technicalSummary=technical.locator('summary');
  await technicalSummary.click();
  await expect(technical).toHaveAttribute('open');
  await expect(rawError).toBeVisible();
  await technicalSummary.click();
  await expect(technical).not.toHaveAttribute('open');
  await expect(rawError).toBeHidden();
  await drawer.getByRole('tab',{name:'数据与配置'}).click();
  expect(posts).toBe(0);
  page.on('dialog', dialog => dialog.accept());
  await recover.click();
  await expect(drawer).toContainText('恢复请求已受理', {timeout:10000});
  expect(posts).toBe(1);
  expect(payload).toEqual({action:'revalidate_checkpoint'});
  await page.reload();
  await expect(drawer).toContainText('恢复结果仍待核验。');
  await expect(recover).toBeDisabled();
  expect(posts).toBe(1);
  await expect(drawer).toContainText('FAILED');
});

test('training task durations keep second-level truth for 0, 1, 42, 59, 60 and 61 seconds', async ({page}) => {
  const rows=[
    {project_id:'p',task_id:'sec-0',kind:'TRAINING',algorithm_name:'0 秒任务',status:'SUCCEEDED',phase:'validation',progress_percent:100,started_at:'2026-12-23T01:00:00Z',finished_at:'2026-12-23T01:00:00Z'},
    {project_id:'p',task_id:'sec-1',kind:'TRAINING',algorithm_name:'1 秒任务',status:'SUCCEEDED',phase:'validation',progress_percent:100,started_at:'2026-12-23T01:00:00Z',finished_at:'2026-12-23T01:00:01Z'},
    {project_id:'p',task_id:'sec-42',kind:'TRAINING',algorithm_name:'42 秒任务',status:'SUCCEEDED',phase:'validation',progress_percent:100,started_at:'2026-12-23T01:00:00Z',finished_at:'2026-12-23T01:00:42Z'},
    {project_id:'p',task_id:'sec-59',kind:'TRAINING',algorithm_name:'59 秒任务',status:'SUCCEEDED',phase:'validation',progress_percent:100,started_at:'2026-12-23T01:00:00Z',finished_at:'2026-12-23T01:00:59Z'},
    {project_id:'p',task_id:'sec-60',kind:'TRAINING',algorithm_name:'60 秒任务',status:'SUCCEEDED',phase:'validation',progress_percent:100,started_at:'2026-12-23T01:00:00Z',finished_at:'2026-12-23T01:01:00Z'},
    {project_id:'p',task_id:'sec-61',kind:'TRAINING',algorithm_name:'61 秒任务',status:'SUCCEEDED',phase:'validation',progress_percent:100,started_at:'2026-12-23T01:00:00Z',finished_at:'2026-12-23T01:01:01Z'},
    {project_id:'p',task_id:'eta-42',kind:'TRAINING',algorithm_name:'ETA 42 秒任务',status:'RUNNING',phase:'training',progress_percent:40,started_at:'2026-12-23T01:00:00Z',training_display_progress:{phase:'training',eta_seconds:42}},
  ];
  await serveApp(page);
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'测试'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v62/projects/p/tasks')return route.fulfill({json:{ok:true,project_id:'p',items:rows,next_cursor:null,filter_options:{status:['RUNNING','SUCCEEDED'],kind:['TRAINING']}}});
    if(path==='/api/v62/projects/p/tasks/eta-42')return route.fulfill({json:{ok:true,project_id:'p',task:rows[6]}});
    if(path==='/api/v62/projects/p/training-tasks/eta-42/recovery')return route.fulfill({json:{ok:true,project_id:'p',recovery:{task_id:'eta-42',project_id:'p',task_status:'RUNNING',available:false,recoverable:false}}});
    if(path==='/api/projects/p/jobs/eta-42')return route.fulfill({json:{id:'eta-42',project_id:'p',runtime_metrics:{epochs:[]}}});
    if(path==='/api/projects/p/jobs/eta-42/log')return route.fulfill({contentType:'text/plain',body:''});
    if(path==='/api/projects/p/jobs/eta-42/report')return route.fulfill({status:404,json:{detail:'未生成报告'}});
    if(path==='/api/v62/projects/p/tasks/eta-42/model-initialization')return route.fulfill({status:404,json:{detail:'未提供'}});
    return route.fulfill({status:404,json:{detail:'unhandled '+path}});
  });
  await page.setViewportSize({width:1440,height:900});
  await page.goto('/app/#/projects/p/training/tasks');
  const table=page.locator('.training-tasks .el-table');
  const row=(id:string)=>table.locator('.el-table__body-wrapper tr').filter({hasText:id});
  await expect(row('sec-0')).toContainText('终态 0 秒');
  await expect(row('sec-1')).toContainText('终态 1 秒');
  await expect(row('sec-42')).toContainText('终态 42 秒');
  await expect(row('sec-59')).toContainText('终态 59 秒');
  await expect(row('sec-60')).toContainText('终态 1 分钟');
  await expect(row('sec-61')).toContainText('终态 1 分钟 1 秒');
  await expect(row('eta-42').getByText('约 42 秒',{exact:true})).toBeVisible();
  await expect(row('eta-42').getByText('约 42 秒',{exact:true})).toHaveAttribute('title','约 42 秒（服务端训练 ETA）');
  await row('eta-42').getByRole('button',{name:'详情',exact:true}).click();
  const detail=page.getByRole('dialog',{name:'任务详情'});
  await expect(detail.getByRole('region',{name:'当前任务状态'})).toContainText('约 42 秒（服务端训练 ETA）');
  await page.keyboard.press('Escape');
});

async function serveApp(page) {
  await page.route('**/app/**', route => {
    const path = new URL(route.request().url()).pathname.slice(5) || 'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),
      contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
}

test('late recovery truth from the previous task never updates the current task', async ({page}) => {
  const a = {project_id:'p',task_id:'a',kind:'TRAINING',status:'FAILED',phase:'final_validation'};
  const b = {project_id:'p',task_id:'b',kind:'TRAINING',status:'RUNNING',phase:'training',progress_percent:12};
  await serveApp(page);
  await page.route('**/api/**', async route => {
    const url = new URL(route.request().url()), path = url.pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'测试'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v62/projects/p/tasks')return route.fulfill({json:{ok:true,project_id:'p',items:[a,b],
      next_cursor:null,filter_options:{status:['FAILED','RUNNING'],kind:['TRAINING']}}});
    if(path.endsWith('/jobs/a/log')||path.endsWith('/jobs/b/log'))
      return route.fulfill({contentType:'text/plain',body:''});
    if(path==='/api/v62/projects/p/training-tasks/a/recovery'){
      await new Promise(resolve => setTimeout(resolve, 1500));
      try {
        return await route.fulfill({json:{ok:true,recovery:{task_id:'a',project_id:'p',task_status:'FAILED',
          available:true,recoverable:true,checkpoint_available:true,
          recovery_action:'revalidate_checkpoint'}}});
      } catch { return; }
    }
    if(path==='/api/v62/projects/p/training-tasks/b/recovery')
      return route.fulfill({json:{ok:true,recovery:{task_id:'b',project_id:'p',task_status:'RUNNING',
        available:false,recoverable:false,checkpoint_available:false,recovery_action:null}}});
    if(path==='/api/v62/projects/p/tasks/a')return route.fulfill({json:{ok:true,project_id:'p',task:a}});
    if(path==='/api/v62/projects/p/tasks/b')return route.fulfill({json:{ok:true,project_id:'p',task:b}});
    return route.fulfill({status:404,json:{detail:'unhandled'}});
  });

  const slow = page.waitForRequest(request =>
    new URL(request.url()).pathname.endsWith('/training-tasks/a/recovery'));
  await page.goto('/app/#/projects/p/training/tasks?task=a');
  const drawer = page.getByRole('dialog',{name:'任务详情'});
  await slow;
  await page.goto('/app/#/projects/p/training/tasks?task=b');
  await expect(drawer).toContainText('RUNNING');
  await page.waitForTimeout(2500);
  await expect(drawer).toContainText('RUNNING');
  await expect(drawer).not.toContainText('服务端确认可恢复');
  await expect(drawer.getByRole('button',{name:'恢复结果校验',exact:true})).toHaveCount(0);
});

test('pause accepts only the original task action receipt and preserves ambiguous writes', async ({page}) => {
  await serveApp(page);
  const time='2026-12-11T09:00:00Z';
  const responses=[
    {status:200,json:{ok:true,id:'valid',status:'paused',paused_at:time}},
    {status:202,json:{id:'accepted',status:'paused',paused_at:time}},
    {status:409,json:{detail:'任务已经变化'}},
    {status:200,json:{ok:false,id:'false',status:'paused',paused_at:time}},
    {status:200,json:{ok:true,id:'missing',status:'paused'}},
    {status:200,json:{id:'other',status:'paused',paused_at:time}},
    {status:503,json:{detail:'结果未知'}},
  ];
  const ids=['valid','accepted','rejected','false','missing','mismatch','unavailable','offline'];
  const rows=ids.map(task_id=>({task_id,project_id:'p',kind:'TRAINING',status:'RUNNING'}));
  const writes:string[]=[];
  await page.route('**/api/**', route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'测试'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v62/projects/p/tasks')return route.fulfill({json:{ok:true,project_id:'p',items:rows,next_cursor:null,filter_options:{}}});
    const matched=path.match(/\/tasks\/([^/]+)$/);
    if(matched)return route.fulfill({json:{ok:true,project_id:'p',task:rows.find(row=>row.task_id===matched[1])}});
    if(path.endsWith('/pause')){
      const id=path.split('/').at(-2)!;
      writes.push(id);
      const response=responses[ids.indexOf(id)];
      return response?route.fulfill(response):route.abort('connectionreset');
    }
    return route.fulfill({status:404,json:{detail:'unhandled'}});
  });
  const routeTo=(id:string)=>'/app/#/projects/p/training/tasks?task='+id;
  for(const id of ids){
    await page.goto(routeTo(id));
    const drawer=page.getByRole('dialog',{name:'任务详情'});
    const pause=drawer.getByRole('button',{name:'暂停训练',exact:true});
    await expect(pause).toBeEnabled();
    await pause.click();
    if(id==='valid'||id==='accepted')await expect(drawer).toContainText('暂停请求已受理');
    else if(id==='rejected')await expect(drawer).toContainText('暂停请求未受理');
    else{
      await expect(drawer).toContainText('暂停结果待核验');
      await page.reload();
      await expect(pause).toBeDisabled();
      const verify=drawer.getByRole('button',{name:'查询原任务状态'});
      await expect(verify).toBeVisible();
      if(id==='offline'){
        rows.find(row=>row.task_id===id)!.status='PAUSED';
        await verify.click();
        await expect(drawer).toContainText('当前状态无法关联本次写入');
        await expect(drawer.getByRole('button',{name:'继续训练',exact:true})).toBeDisabled();
      }
    }
  }
  expect(writes).toEqual(ids);
});

test('an unconfirmed stop keeps the same task identity and reconciles without a second POST', async ({page}) => {
  const task = {project_id:'p',task_id:'stop-lost',kind:'TRAINING',status:'RUNNING',phase:'training',progress_percent:30};
  let stops = 0, gets = 0, stopSent = false;
  await serveApp(page);
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'测试'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v62/projects/p/tasks')return route.fulfill({json:{ok:true,project_id:'p',items:[task],
      next_cursor:null,filter_options:{status:['RUNNING'],kind:['TRAINING']}}});
    if(path==='/api/v62/projects/p/tasks/stop-lost/cancel'){
      stops += 1; stopSent = true;
      return route.fulfill({status:503,json:{detail:'gateway lost the cancel receipt'}});
    }
    if(path==='/api/v62/projects/p/tasks/stop-lost'){
      gets += 1;
      const status = !stopSent ? 'RUNNING' : gets >= 3 ? 'CANCELLED' : 'CANCEL_REQUESTED';
      return route.fulfill({json:{ok:true,project_id:'p',task:{...task,status,
        phase:status==='CANCELLED'?'cancelled':status==='CANCEL_REQUESTED'?'cancelling':'training'}}});
    }
    if(path==='/api/v62/projects/p/training-tasks/stop-lost/recovery')
      return route.fulfill({json:{ok:true,recovery:{task_id:'stop-lost',project_id:'p',task_status:'RUNNING',
        available:false,recoverable:false,checkpoint_available:false,recovery_action:null}}});
    if(path.endsWith('/jobs/stop-lost/log'))return route.fulfill({contentType:'text/plain',body:''});
    return route.fulfill({status:404,json:{detail:'unhandled'}});
  });
  await page.goto('/app/#/projects/p/training/tasks?task=stop-lost');
  const drawer = page.getByRole('dialog',{name:'任务详情'});
  await expect(drawer.getByRole('button',{name:'停止任务',exact:true})).toBeVisible();
  page.on('dialog', dialog => dialog.accept());
  await drawer.getByRole('button',{name:'停止任务',exact:true}).click();
  await expect(drawer).toContainText('停止状态待核验', {timeout:10000});
  await uxSample(page,'training-task-stop-unknown');
  await expect(drawer).not.toContainText('已取消 (CANCELLED)');
  const pending = drawer.getByRole('button',{name:'停止待核验',exact:true});
  await expect(pending).toBeDisabled();
  await pending.click({force:true});
  expect(stops).toBe(1);
  await expect(drawer).toContainText('已取消 (CANCELLED)', {timeout:20000});
  expect(stops).toBe(1);
});

for (const receiptStatus of [503, 200]) {
test(`an unconfirmed recovery POST (${receiptStatus}) is not retried and is reconciled against the original task`, async ({page}) => {
  const failed = {project_id:'p',task_id:'recover-lost',kind:'TRAINING',status:'FAILED',phase:'final_validation'};
  let posts = 0, allow = true, current = {...failed};
  await serveApp(page);
  await page.route('**/api/**', route => {
    const method = route.request().method(), path = new URL(route.request().url()).pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'测试'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v62/projects/p/tasks')return route.fulfill({json:{ok:true,project_id:'p',items:[current],
      next_cursor:null,filter_options:{status:['FAILED','QUEUED'],kind:['TRAINING']}}});
    if(path==='/api/v62/projects/p/training-tasks/recover-lost/recovery'&&method==='POST'){
      posts += 1;
      return route.fulfill({status:receiptStatus,json:receiptStatus===503
        ? {detail:'recovery receipt unavailable'}
        : {ok:true,task_id:'recover-lost',status:'FAILED',recovery_requested:false,
          recovery_action:'revalidate_checkpoint'}});
    }
    if(path==='/api/v62/projects/p/training-tasks/recover-lost/recovery')
      return route.fulfill({json:{ok:true,recovery:{task_id:'recover-lost',project_id:'p',
        task_status:current.status,available:allow,recoverable:allow,checkpoint_available:allow,
        recovery_action:allow?'revalidate_checkpoint':null}}});
    if(path==='/api/v62/projects/p/tasks/recover-lost')
      return route.fulfill({json:{ok:true,project_id:'p',task:current}});
    if(path.endsWith('/jobs/recover-lost/log'))return route.fulfill({contentType:'text/plain',body:''});
    return route.fulfill({status:404,json:{detail:'unhandled'}});
  });
  await page.goto('/app/#/projects/p/training/tasks?task=recover-lost');
  const drawer = page.getByRole('dialog',{name:'任务详情'});
  const recover = drawer.getByRole('button',{name:'恢复结果校验',exact:true});
  await expect(recover).toBeVisible();
  page.on('dialog', dialog => dialog.accept());
  await recover.click();
  await expect(drawer).toContainText('恢复请求结果待核验', {timeout:10000});
  expect(posts).toBe(1);
  await expect(recover).toHaveCount(0);
  await expect(drawer.getByRole('button',{name:'核验恢复状态',exact:true})).toBeVisible();

  allow = false;
  current = {...failed,status:'QUEUED',phase:'queued'};
  await drawer.getByRole('button',{name:'核验恢复状态',exact:true}).click();
  await expect(drawer).toContainText('QUEUED', {timeout:10000});
  await expect(drawer.getByRole('button',{name:'恢复结果校验',exact:true})).toHaveCount(0);
  expect(posts).toBe(1);
});
}


test('training task overview presents authoritative state at common viewports', async ({page}) => {
  let task: Record<string, unknown>;
  let revision=0;
  await serveApp(page);
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname;
    if(path==='/api/auth/session') return route.fulfill({json:{authenticated:true,user:{username:'测试'}}});
    if(path==='/api/projects') return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v62/projects/p/tasks') return route.fulfill({json:{ok:true,project_id:'p',items:[task],next_cursor:null,filter_options:{status:[task.status],kind:['TRAINING']}}});
    if(path==='/api/v62/projects/p/tasks/t') return route.fulfill({json:{ok:true,project_id:'p',task}});
    if(path.endsWith('/recovery')) return route.fulfill({json:{ok:true,recovery:{task_id:'t',project_id:'p',task_status:task.status,available:false,recoverable:false}}});
    if(path.endsWith('/jobs/t/log')) return route.fulfill({contentType:'text/plain',body:''});
    return route.fulfill({status:404,json:{detail:'unhandled'}});
  });
  const scenarios = [
    {status:'QUEUED',resource_wait_reason:'等待调度资源'},
    {status:'WAITING_RESOURCE',resource_wait_reason:'等待空闲设备'},
    {status:'RUNNING',phase:'training',progress_percent:40,current_epoch:4,total_epochs:10,worker_id:'隔离节点 A',resource_key:'GPU 0',training_display_progress:{phase:'training',eta_seconds:420}},
    {status:'SUCCEEDED',algorithm_id:'a',version_id:'v1'},
  ];
  for(const viewport of [{width:1280,height:720},{width:1440,height:900},{width:1920,height:1080}]) {
    await page.setViewportSize(viewport);
    for(const scenario of scenarios) {
      task = {project_id:'p',task_id:'t',algorithm_name:'园区巡检检测',kind:'TRAINING',...scenario};
      await page.goto('/app/?fixture='+ ++revision +'#/projects/p/training/tasks?task=t');
      const drawer = page.getByRole('dialog',{name:'任务详情'});
      const overview = drawer.getByRole('region',{name:'当前任务状态'});
      await expect(overview).toBeVisible();
      if(scenario.resource_wait_reason) await expect(overview).toContainText(scenario.resource_wait_reason);
      if(scenario.status==='RUNNING') {
        await expect(overview).toContainText('Epoch');
        await expect(overview).toContainText('40%');
        await expect(overview).toContainText('预计剩余');
      }
      if(scenario.status==='SUCCEEDED') {
        await expect(overview.getByRole('link',{name:'查看版本'})).toBeVisible();
        await expect(overview.getByRole('button',{name:'训练报告'})).toBeVisible();
      }
      await drawer.getByRole('tab',{name:'日志与诊断'}).click();
      await expect(drawer.locator('summary').filter({hasText:'技术诊断'})).toBeVisible();
      if(viewport.width===1280) await uxSample(page,`training-task-${scenario.status.toLowerCase()}`);
    }
  }
});

test('training task table keeps progress, elapsed, ETA and actions readable at desktop and narrowed widths',async({page},info)=>{
  test.setTimeout(120_000);
  const rows=[
    {project_id:'p',task_id:'t-running',kind:'TRAINING',algorithm_name:'安全帽识别',status:'RUNNING',phase:'training',progress_percent:40,created_at:'2026-12-23T01:00:00Z',started_at:'2026-12-23T01:00:00Z',queue_priority:30,worker_id:'GPU 节点 A',resource_key:'训练 GPU',training_display_progress:{phase:'training',eta_seconds:420}},
    {project_id:'p',task_id:'t-wait',kind:'TRAINING',algorithm_name:'人员闯入',status:'WAITING_RESOURCE',phase:'waiting_resource',progress_percent:0,queue_priority:50},
    {project_id:'p',task_id:'t-failed',kind:'TRAINING',algorithm_name:'明火检测',status:'FAILED',phase:'final_validation',progress_percent:70,error:'ENOSPC: no space left on device',created_at:'2026-12-22T08:00:00Z'},
    {project_id:'p',task_id:'t-done',kind:'TRAINING',algorithm_name:'车辆计数',status:'SUCCEEDED',phase:'validation',progress_percent:100,started_at:'2026-12-22T07:00:00Z',finished_at:'2026-12-22T08:00:00Z',version_id:'v3'},
  ];
  await serveApp(page);
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'测试'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v62/projects/p/tasks')return route.fulfill({json:{ok:true,project_id:'p',items:rows,next_cursor:null,filter_options:{status:['RUNNING','WAITING_RESOURCE','FAILED','SUCCEEDED'],kind:['TRAINING']}}});
    if(path==='/api/v62/projects/p/tasks/t-running')return route.fulfill({json:{ok:true,project_id:'p',task:rows[0]}});
    if(path==='/api/v62/projects/p/training-tasks/t-running/recovery')return route.fulfill({json:{ok:true,project_id:'p',recovery:{task_id:'t-running',project_id:'p',task_status:'RUNNING',available:false,recoverable:false}}});
    if(path==='/api/projects/p/jobs/t-running')return route.fulfill({json:{id:'t-running',project_id:'p',runtime_metrics:{epochs:[]}}});
    if(path==='/api/projects/p/jobs/t-running/log')return route.fulfill({contentType:'text/plain',body:'epoch 4 loss 0.12'});
    if(path==='/api/projects/p/jobs/t-running/report')return route.fulfill({json:{ok:true,project_id:'p',job_id:'t-running',algorithm_id:'',version_id:'',state:'NOT_GENERATED',history:[]}});
    if(path==='/api/v62/projects/p/tasks/t-running/model-initialization')return route.fulfill({status:404,json:{detail:'未提供初始化回执'}});
    return route.fulfill({status:404,json:{detail:'unhandled'}});
  });
  await page.setViewportSize({width:1440,height:900});
  await page.goto('/app/#/projects/p/training/tasks');
  const table=page.locator('.training-tasks .el-table');
  const headings=table.locator('.el-table__header-wrapper th .cell');
  await expect(headings).toContainText(['状态','进度 / 阶段','耗时','预计剩余','操作']);
  for(const label of ['类型','优先级','运行设备','创建时间'])await expect(headings.filter({hasText:label})).toHaveCount(0);
  for(const label of ['状态','进度 / 阶段','耗时','预计剩余','操作'])await expect(table.getByRole('columnheader',{name:label,exact:true})).toBeInViewport();
  const running=table.locator('.el-table__body-wrapper tr').filter({hasText:'t-running'});
  await expect(running.locator('.task-progress-phase')).toHaveText('模型训练');
  await expect(running.locator('.task-progress-pct')).toHaveText('40%');
  await expect(running.locator('.task-progress-cell')).toBeVisible();
  await expect(running).not.toContainText(' · training');
  await expect(running.getByText('约 7 分',{exact:true})).toBeVisible();
  await expect(running.getByText('约 7 分',{exact:true})).toHaveAttribute('title','约 7 分（服务端训练 ETA）');
  const headerGeometry=await table.locator('.el-table__header-wrapper th').evaluateAll(nodes=>nodes.map(node=>{
    const box=node.getBoundingClientRect(),cell=node.querySelector('.cell') as HTMLElement|null;
    return {text:(node as HTMLElement).innerText.trim(),left:box.left,right:box.right,
      clientHeight:cell?.clientHeight||0,scrollHeight:cell?.scrollHeight||0,whiteSpace:cell?getComputedStyle(cell).whiteSpace:''};
  }));
  for(const header of headerGeometry)expect(header.scrollHeight).toBeLessThanOrEqual(header.clientHeight+1);
  expect(headerGeometry.every(header=>header.whiteSpace==='nowrap')).toBe(true);
  const etaBox=headerGeometry.find(row=>row.text==='预计剩余');
  const actionBox=headerGeometry.find(row=>row.text==='操作');
  expect(etaBox&&actionBox&&etaBox.right<=actionBox.left+1).toBe(true);
  expect(await table.locator('.el-table__body-wrapper .el-scrollbar__wrap').evaluate(node=>({scroll:node.scrollWidth,client:node.clientWidth}))).toMatchObject({scroll:expect.any(Number),client:expect.any(Number)});
  const desktopOverflow=await table.locator('.el-table__body-wrapper .el-scrollbar__wrap').evaluate(node=>node.scrollWidth-node.clientWidth);
  expect(desktopOverflow).toBeLessThanOrEqual(1);
  const desktopActionFit=await table.locator('.el-table__body-wrapper .task-row-actions').first().evaluate(node=>{
    const group=node as HTMLElement,cell=group.closest('td') as HTMLElement|null;
    const box=group.getBoundingClientRect(),cellBox=cell?.getBoundingClientRect();
    return {left:box.left,right:box.right,cellRight:cellBox?.right??0,
      buttons:Array.from(group.querySelectorAll('button')).map(button=>{const box=button.getBoundingClientRect();return {left:box.left,right:box.right}})};
  });
  expect(desktopActionFit.buttons.every(button=>button.left>=desktopActionFit.left-1&&button.right<=desktopActionFit.right+1)).toBe(true);
  expect(desktopActionFit.right).toBeLessThanOrEqual(desktopActionFit.cellRight-11);
  await page.screenshot({path:info.outputPath('training-task-table-compact-1440x900.png'),animations:'disabled'});
  await table.locator('.el-table__body-wrapper tr').filter({hasText:'t-running'}).getByRole('button',{name:'详情',exact:true}).click();
  const detail=page.getByRole('dialog',{name:'任务详情'});
  await expect(detail).toBeVisible();
  await expect(detail.getByRole('region',{name:'当前任务状态'})).toContainText('队列优先级 30');
  await expect(detail.getByRole('region',{name:'当前任务状态'})).toContainText('GPU 节点 A');
  await detail.getByRole('tab',{name:'日志与诊断',exact:true}).click();
  const technical=detail.locator('details.detail-config');
  await technical.locator('summary').click();
  for(const text of ['t-running','TRAINING','2026-12-23T01:00:00Z','GPU 节点 A','训练 GPU']){
    await expect(technical).toContainText(text);
  }
  await expect(detail.getByRole('region',{name:'训练日志'})).toContainText('epoch 4 loss 0.12');
  await page.keyboard.press('Escape');
  await expect(detail).toBeHidden();
  for(const width of [1024,853]){
    await page.setViewportSize({width,height:720});
    await expect(page.locator('.training-scroll-hint')).toBeVisible();
    const overflow=await table.locator('.el-table__body-wrapper .el-scrollbar__wrap').evaluate(node=>node.scrollWidth-node.clientWidth);
    expect(overflow).toBeGreaterThan(0);
    await expect(table.getByRole('columnheader',{name:'任务 ID',exact:true})).toHaveCount(0);
    await table.locator('.el-table__body-wrapper .el-scrollbar__wrap').evaluate(node=>{node.scrollLeft=node.scrollWidth});
    await expect(table.locator('.el-table__body-wrapper tr').filter({hasText:'安全帽识别'}).getByText('约 7 分',{exact:true})).toBeInViewport();
  }
  await page.setViewportSize({width:1920,height:1080});
  await expect(table.locator('.el-table__header-wrapper th .cell')).toContainText(['任务 ID','类型','优先级','运行设备','创建时间']);
});

for(const zoom of [1.25,1.5]){
  test(`training task actions and data fields stay reachable at real Chrome ${Math.round(zoom*100)} percent zoom`,async({},info)=>{
    test.setTimeout(120_000);
    const context=await chromium.launchPersistentContext(info.outputPath('profile-'+zoom),{channel:'chrome',viewport:{width:1280,height:720}});
    try{
      const page=context.pages()[0];
      const settings=await context.newPage();
      await settings.goto('chrome://settings/appearance',{waitUntil:'domcontentloaded'});
      await settings.evaluate(value=>chrome.settingsPrivate.setDefaultZoom(value),zoom);
      await expect.poll(()=>page.evaluate(()=>devicePixelRatio)).toBe(zoom);
      await expect.poll(async()=>Math.abs(await page.evaluate(()=>innerWidth)-1280/zoom)).toBeLessThan(1);
      const rows=[
        {project_id:'p',task_id:'t-running',kind:'TRAINING',algorithm_name:'安全帽识别',task_name:'园区巡检第五轮训练',status:'RUNNING',phase:'training',progress_percent:40,created_at:'2026-12-23T01:00:00Z',started_at:'2026-12-23T01:00:00Z',queue_priority:30,worker_id:'GPU 节点 A',resource_key:'训练 GPU',training_display_progress:{phase:'training',eta_seconds:420}},
        {project_id:'p',task_id:'t-wait',kind:'TRAINING',algorithm_name:'人员闯入',status:'WAITING_RESOURCE',phase:'waiting_resource',progress_percent:0,created_at:'2026-12-23T00:30:00Z',queue_priority:50},
        {project_id:'p',task_id:'t-failed',kind:'TRAINING',algorithm_name:'明火检测',status:'FAILED',phase:'final_validation',progress_percent:70,created_at:'2026-12-22T08:00:00Z',error:'ENOSPC: no space left on device'},
        {project_id:'p',task_id:'t-done',kind:'TRAINING',algorithm_name:'车辆计数',status:'SUCCEEDED',phase:'validation',progress_percent:100,created_at:'2026-12-22T07:00:00Z',started_at:'2026-12-22T07:00:00Z',finished_at:'2026-12-22T08:00:00Z',version_id:'v3',queue_priority:10,worker_id:'GPU 节点 B'},
      ];
      await serveApp(page);
      await page.route('**/api/**',route=>{
        const path=new URL(route.request().url()).pathname;
        if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'测试'}}});
        if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
        if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.614'}});
        if(path==='/api/v62/projects/p/tasks')return route.fulfill({json:{ok:true,project_id:'p',items:rows,next_cursor:null,filter_options:{status:['RUNNING','WAITING_RESOURCE','FAILED','SUCCEEDED'],kind:['TRAINING']}}});
        if(path==='/api/v62/projects/p/tasks/t-running')return route.fulfill({json:{ok:true,project_id:'p',task:rows[0]}});
        if(path==='/api/v62/projects/p/training-tasks/t-running/recovery')return route.fulfill({json:{ok:true,project_id:'p',recovery:{task_id:'t-running',project_id:'p',task_status:'RUNNING',available:false,recoverable:false}}});
        if(path==='/api/projects/p/jobs/t-running')return route.fulfill({json:{id:'t-running',project_id:'p',runtime_metrics:{epochs:[]}}});
        if(path==='/api/projects/p/jobs/t-running/log')return route.fulfill({contentType:'text/plain',body:'epoch 4 loss 0.12'});
        if(path==='/api/projects/p/jobs/t-running/report')return route.fulfill({json:{ok:true,project_id:'p',job_id:'t-running',algorithm_id:'',version_id:'',state:'NOT_GENERATED',history:[]}});
        if(path==='/api/v62/projects/p/tasks/t-running/model-initialization')return route.fulfill({status:404,json:{detail:'未提供初始化回执'}});
        return route.fulfill({status:404,json:{detail:'unhandled'}});
      });
      await page.goto('/app/#/projects/p/training/tasks');
      const table=page.locator('.training-tasks .el-table');
      await expect(table.locator('.el-table__body-wrapper tr')).toHaveCount(4);
      await expect(page.locator('.shell-navigation')).not.toHaveClass(/rail-collapsed/);
      await expect(page.locator('.training-scroll-hint')).toBeVisible();
      for(const label of ['任务 ID','类型','优先级','运行设备','创建时间'])await expect(table.getByRole('columnheader',{name:label,exact:true})).toHaveCount(0);
      for(const label of ['操作'])await expect(table.getByRole('columnheader',{name:label,exact:true})).toBeInViewport();
      const initial=await page.evaluate(()=>{
        const rect=(node:Element)=>{const box=node.getBoundingClientRect();return {left:box.left,right:box.right,top:box.top,bottom:box.bottom,width:box.width,height:box.height}};
        const table=document.querySelector('.training-tasks .el-table') as HTMLElement;
        const wrap=table.querySelector('.el-table__body-wrapper .el-scrollbar__wrap') as HTMLElement;
        const rows=Array.from(table.querySelectorAll('.el-table__body-wrapper tbody tr'));
        const action=rows[0].querySelector('.task-row-actions') as HTMLElement;
        const actionCell=action.closest('td') as HTMLElement;
        const buttons=Array.from(action.querySelectorAll('button'));
        const more=buttons.find(button=>button.getAttribute('aria-label')?.startsWith('更多任务操作')) as HTMLElement;
        const moreBox=more.getBoundingClientRect();
        const hitNode=document.elementFromPoint(moreBox.left+moreBox.width/2,moreBox.top+moreBox.height/2);
        const footer=document.querySelector('.training-tasks > footer') as HTMLElement;
        const headers=Array.from(table.querySelectorAll('.el-table__header-wrapper th')).map(node=>{
          const cell=node.querySelector('.cell') as HTMLElement;
          return {text:(node as HTMLElement).innerText.trim(),rect:rect(node),clientHeight:cell.clientHeight,scrollHeight:cell.scrollHeight,whiteSpace:getComputedStyle(cell).whiteSpace};
        });
        const cells=Array.from(rows[0].querySelectorAll('td'));
        const elapsed=headers.findIndex(header=>header.text==='耗时');
        const elapsedCell=cells[elapsed],elapsedSpan=elapsedCell.querySelector('span')||elapsedCell;
        const elapsedInner=elapsedCell.querySelector('.cell') as HTMLElement;
        const elapsedRect=elapsedSpan.getBoundingClientRect(),innerRect=elapsedInner.getBoundingClientRect();
        const columns=[{label:'耗时',textLeft:elapsedRect.left,textRight:elapsedRect.right,text:elapsedCell.textContent?.trim()||'',
          innerLeft:innerRect.left,innerRight:innerRect.right,innerWidth:innerRect.width,innerClass:elapsedInner.className,
          innerOverflow:getComputedStyle(elapsedInner).overflow,innerTextOverflow:getComputedStyle(elapsedInner).textOverflow,
          innerWhiteSpace:getComputedStyle(elapsedInner).whiteSpace,title:elapsedSpan.getAttribute('title')}];
        const columnLayouts=['算法 / 任务','状态','进度 / 阶段'].map(label=>{
          const index=headers.findIndex(header=>header.text===label),td=cells[index],inner=td.querySelector('.cell') as HTMLElement;
          return {label,clientWidth:inner.clientWidth,scrollWidth:inner.scrollWidth,text:(td as HTMLElement).innerText.replace(/\s+/g,' ').trim(),
            rect:rect(inner)};
        });
        return {
          viewport:{width:innerWidth,height:innerHeight,dpr:devicePixelRatio},
          rootOverflow:document.documentElement.scrollWidth-document.documentElement.clientWidth,
          table:rect(table),wrap:{scrollWidth:wrap.scrollWidth,clientWidth:wrap.clientWidth,scrollLeft:wrap.scrollLeft},
          actionGroup:rect(action),actionCell:rect(actionCell),
          actionButtons:buttons.map(button=>({label:button.getAttribute('aria-label')||button.textContent?.trim()||'',rect:rect(button)})),
          hitAtMore:hitNode?.closest('button')?.getAttribute('aria-label')||null,
          hitDebug:{tag:hitNode?.tagName||null,className:hitNode?.className||null,aria:hitNode?.getAttribute('aria-label')||null,
            center:{x:moreBox.left+moreBox.width/2,y:moreBox.top+moreBox.height/2},more:rect(more)},
          footer:{rect:rect(footer),position:getComputedStyle(footer).position},
          headers,columns,columnLayouts,rowHeights:rows.map(row=>(row as HTMLElement).getBoundingClientRect().height),
        };
      });
      writeFileSync(info.outputPath(`training-task-fields-${Math.round(zoom*100)}pct-initial.json`),JSON.stringify(initial,null,2));
      expect(initial.viewport.dpr).toBe(zoom);
      expect(Math.abs(initial.viewport.width-1280/zoom)).toBeLessThan(1);
      expect(initial.viewport.height).toBe(Math.round(720/zoom));
      expect(initial.rootOverflow).toBeLessThanOrEqual(1);
      expect(initial.wrap.scrollWidth-initial.wrap.clientWidth).toBeGreaterThan(0);
      expect(initial.headers.every(header=>header.scrollHeight<=header.clientHeight+1)).toBe(true);
      expect(initial.headers.every(header=>header.whiteSpace==='nowrap')).toBe(true);
      for(const layout of initial.columnLayouts)expect(layout.scrollWidth,JSON.stringify(layout)).toBeLessThanOrEqual(layout.clientWidth+1);
      const initialElapsed=initial.columns[0];
      expect(initialElapsed.textLeft).toBeGreaterThanOrEqual(initial.table.left-1);
      expect(initialElapsed.innerRight).toBeLessThanOrEqual(initial.actionCell.left-1);
      expect(initialElapsed.innerTextOverflow).toBe('ellipsis');
      expect(initialElapsed.innerWhiteSpace).toBe('nowrap');
      expect(initialElapsed.title).toContain(initialElapsed.text);
      expect(initialElapsed.title).toContain('自然经过时间');
      expect(initial.actionButtons).toHaveLength(2);
      expect(initial.actionButtons.every(button=>button.rect.left>=initial.actionGroup.left-1&&button.rect.right<=initial.actionGroup.right+1)).toBe(true);
      expect(initial.actionGroup.right).toBeLessThanOrEqual(initial.actionCell.right-11);
      expect(initial.actionButtons[1].rect.right).toBeLessThanOrEqual(initial.table.right-10);
      expect(initial.hitAtMore,JSON.stringify(initial.hitDebug)).toBe('更多任务操作：t-running');
      expect(initial.footer.position).toBe('static');
      expect(initial.footer.rect.top).toBeGreaterThanOrEqual(initial.table.bottom-1);
      await expect(page.getByRole('button',{name:'上一页',exact:true})).toBeInViewport({ratio:0.99});
      await expect(page.getByRole('button',{name:'下一页',exact:true})).toBeInViewport({ratio:0.99});
      await page.screenshot({path:info.outputPath(`training-task-fields-${Math.round(zoom*100)}pct-initial.png`),animations:'disabled'});
      const more=table.locator('.el-table__body-wrapper tr').filter({hasText:'安全帽识别'}).getByRole('button',{name:'更多任务操作：t-running',exact:true});
      await more.click();
      await expect(page.getByRole('menuitem',{name:'复制任务 ID',exact:true})).toBeVisible();
      await page.keyboard.press('Escape');
      const wrap=table.locator('.el-table__body-wrapper .el-scrollbar__wrap');
      await wrap.evaluate((node:HTMLElement)=>{node.scrollLeft=node.scrollWidth});
      await expect.poll(()=>wrap.evaluate((node:HTMLElement)=>node.scrollLeft)).toBeGreaterThan(0);
      await expect.poll(()=>table.locator('.el-table__header-wrapper').evaluate((node:HTMLElement)=>node.scrollLeft)).toBeGreaterThan(0);
      const scrolled=await page.evaluate(()=>{
        const table=document.querySelector('.training-tasks .el-table') as HTMLElement;
        const wrap=table.querySelector('.el-table__body-wrapper .el-scrollbar__wrap') as HTMLElement;
        const head=table.querySelector('.el-table__header-wrapper') as HTMLElement;
        const headers=Array.from(table.querySelectorAll('.el-table__header-wrapper th'));
        const action=headers.find(node=>(node as HTMLElement).innerText.trim()==='操作') as HTMLElement;
        const firstRow=table.querySelector('.el-table__body-wrapper tbody tr') as HTMLElement;
        const cells=Array.from(firstRow.querySelectorAll('td'));
        const columns=['耗时','预计剩余'].map(label=>{
          const index=headers.findIndex(node=>(node as HTMLElement).innerText.trim()===label);
          const cell=cells[index],text=cell.querySelector('span')||cell;
          const cellBox=cell.getBoundingClientRect(),textBox=text.getBoundingClientRect();
          return {label,cellLeft:cellBox.left,cellRight:cellBox.right,textLeft:textBox.left,textRight:textBox.right,text:cell.textContent?.trim()||''};
        });
        return {bodyScrollLeft:wrap.scrollLeft,headerScrollLeft:head.scrollLeft,actionLeft:action.getBoundingClientRect().left,
          tableLeft:table.getBoundingClientRect().left,columns};
      });
      expect(Math.abs(scrolled.bodyScrollLeft-scrolled.headerScrollLeft)).toBeLessThan(1);
      for(const column of scrolled.columns){
        expect(column.cellLeft).toBeGreaterThanOrEqual(scrolled.tableLeft-1);
        expect(column.cellRight).toBeLessThanOrEqual(scrolled.actionLeft+1);
        expect(column.textLeft).toBeGreaterThanOrEqual(scrolled.tableLeft-1);
        expect(column.textRight).toBeLessThanOrEqual(scrolled.actionLeft-1);
      }
      writeFileSync(info.outputPath(`training-task-fields-${Math.round(zoom*100)}pct.json`),JSON.stringify({initial,scrolled},null,2));
      await page.screenshot({path:info.outputPath(`training-task-fields-${Math.round(zoom*100)}pct-scrolled.png`),animations:'disabled'});
      await table.locator('.el-table__body-wrapper tr').filter({hasText:'安全帽识别'}).getByRole('button',{name:'详情',exact:true}).click();
      const detail=page.getByRole('dialog',{name:'任务详情'});
      await expect(detail).toBeVisible();
      await expect(detail.getByRole('region',{name:'当前任务状态'})).toContainText('队列优先级 30');
      await detail.getByRole('tab',{name:'日志与诊断',exact:true}).click();
      const technical=detail.locator('details.detail-config');
      await technical.locator('summary').click();
      for(const text of ['t-running','TRAINING','2026-12-23T01:00:00Z','GPU 节点 A','训练 GPU']){
        await expect(technical).toContainText(text);
      }
      await page.screenshot({path:info.outputPath(`training-task-fields-${Math.round(zoom*100)}pct-detail.png`),animations:'disabled'});
    }finally{await context.close();}
  });
}

test('training detail and report are independent overlays with scoped history', async ({page},info) => {
  await serveApp(page);
  const row={task_id:'t',project_id:'p',kind:'TRAINING',status:'RUNNING',algorithm_name:'园区巡检检测',worker_id:'隔离节点 A'};
  const list='/app/#/projects/p/training/tasks?query=t';
  await page.route('**/api/**',route=>{
    const {pathname,searchParams}=new URL(route.request().url());
    if(pathname==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'测试'}}});
    if(pathname==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离工业项目'}]});
    if(pathname==='/api/v62/projects/p/tasks')return route.fulfill({json:{ok:true,project_id:'p',items:[row],next_cursor:null,filter_options:{}}});
    if(pathname==='/api/v62/projects/p/tasks/t')return route.fulfill({json:{ok:true,project_id:'p',task:row}});
    if(pathname==='/api/projects/p/jobs/t'){
      expect(searchParams.get('include_history')).toBe('true');
      return route.fulfill({json:{id:'t',project_id:'p',runtime_metrics:{epochs:[{epoch:1,map50:0.42}],latest:{gpu_utilization:28}}}});
    }
    if(pathname.endsWith('/jobs/t/log'))return route.fulfill({contentType:'text/plain',body:'epoch 1 · metrics saved'});
    if(pathname.endsWith('/jobs/t/report'))return route.fulfill({json:{ok:true,project_id:'p',job_id:'t',algorithm_id:'a',version_id:'v',state:'AVAILABLE',source:'隔离报告',history:[{epoch:1,map50:0.42}]}});
    return route.fulfill({status:404,json:{detail:'未配置证据'}});
  });
  for(const [width,height] of [[1440,900],[390,844]]){
    await page.setViewportSize({width,height});
    await page.goto(list);
    const screenshot=(name:string)=>page.screenshot({path:info.outputPath('vue-'+name+'-'+width+'x'+height+'.png'),animations:'disabled'});
    const detail=page.getByRole('dialog',{name:'任务详情',exact:true});
    const report=page.getByRole('dialog',{name:'训练报告与评测',exact:true});
    await expect(page.getByRole('cell',{name:'园区巡检检测',exact:true})).toBeVisible();
    await screenshot('task-list');
    await page.getByRole('button',{name:'详情',exact:true}).click();
    await expect(detail.locator('.training-workflow-dialog.el-dialog')).toBeVisible();
    await expect(detail.getByRole('img',{name:'Val 指标（原记录数值）'})).toBeVisible();
    await expect(detail.getByText('已读取曲线最高 Val mAP50')).toContainText('42.0%');
    await expect(detail.locator('.task-identity code')).toHaveText('t');
    await screenshot('curves');
    await detail.getByRole('tab',{name:'训练资源'}).click();
    await expect(detail.getByRole('tabpanel')).toContainText('28');
    await screenshot('resources');
    await detail.getByRole('tab',{name:'日志与诊断'}).click();
    await expect(detail.getByRole('region',{name:'训练日志'})).toContainText('epoch 1 · metrics saved');
    await screenshot('diagnostics');
    const detailURL=page.url();
    await detail.getByRole('button',{name:'训练报告'}).click();
    await expect(report.locator('.report-source')).toContainText('隔离报告');
    await expect(page).toHaveURL(detailURL+'&report=t');
    await screenshot('report');
    await report.getByRole('button',{name:'关闭此对话框',exact:true}).click();
    await expect(report).toBeHidden();
    await expect(detail.getByRole('tab',{name:'日志与诊断'})).toHaveAttribute('aria-selected','true');
    await page.keyboard.press('Escape');
    await expect(detail).toBeHidden();
    await expect(page).toHaveURL(/training\/tasks\?query=t$/);
    await page.getByRole('button',{name:'更多任务操作：t'}).click();
    await page.getByRole('menuitem',{name:'训练报告'}).click();
    await expect(report).toBeVisible();
    await expect(page).toHaveURL(/training\/tasks\?query=t&report=t$/);
    await expect(report.locator('.report-source')).toContainText('隔离报告');
    await expect(report.getByRole('button',{name:'训练溯源',exact:true})).toBeEnabled();
    await report.getByRole('button',{name:'训练溯源',exact:true}).click();
    await report.getByRole('link',{name:'查看模型初始化回执'}).click();
    await expect(report).toBeHidden();
    await expect(detail.getByRole('tab',{name:'数据与配置'})).toHaveAttribute('aria-selected','true');
  }
});

test('training list distinguishes initial loading, empty, and failed refresh',async({page},info)=>{
  await serveApp(page);
  let release=()=>{}, releaseRefresh=()=>{}, holdRefresh=false, fail=false;
  const first=new Promise<void>(resolve=>release=resolve);
  await page.route('**/api/**',async route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'测试'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v62/projects/p/tasks'){
      await first;
      if(holdRefresh)await new Promise<void>(resolve=>{releaseRefresh=resolve});
      if(fail)return route.fulfill({status:503,json:{detail:'读取任务失败'}});
      return route.fulfill({json:{ok:true,project_id:'p',items:[],next_cursor:null,filter_options:{}}});
    }
    return route.fulfill({status:404,json:{detail:'unhandled'}});
  });
  await page.setViewportSize({width:1440,height:900});
  await page.goto('/app/#/projects/p/training/tasks');
  await expect(page.getByRole('status').filter({hasText:'正在读取训练任务'})).toBeVisible();
  await expect(page.getByText('本页 0 条')).toHaveCount(0);
  release();
  await expect(page.getByText('暂无任务',{exact:true})).toBeVisible();
  await expect(page.getByText('正在读取训练任务')).toHaveCount(0);
  await page.screenshot({path:info.outputPath('vue-empty-1440x900.png'),animations:'disabled'});
  fail=true;
  const refresh=page.getByRole('button',{name:'刷新任务'});
  const beforeLoading=await refresh.boundingBox();
  holdRefresh=true;
  await refresh.click();
  await expect(refresh).toHaveClass(/is-loading/);
  await expect(refresh).toBeDisabled();
  const duringLoading=await refresh.boundingBox();
  expect(beforeLoading&&duringLoading&&Math.abs(duringLoading.width-beforeLoading.width)).toBeLessThanOrEqual(1);
  holdRefresh=false;
  releaseRefresh();
  await expect(refresh).not.toHaveClass(/is-loading/);
  await expect(refresh).toBeEnabled();
  await expect(page.getByRole('alert').filter({hasText:'读取任务失败'})).toBeVisible();
  await expect(page.getByText('暂无任务',{exact:true})).toBeVisible();
  await expect(page.getByText('更新失败，以下为上次成功读取的结果。')).toBeVisible();
  fail=false;
  await refresh.click();
  await expect(page.getByRole('alert').filter({hasText:'读取任务失败'})).toHaveCount(0);
  await expect(page.getByText('暂无任务',{exact:true})).toBeVisible();
});

test('training job groups and facets cover the project beyond the first page',async({page},info)=>{
  await serveApp(page);
  const job=(id:string,status:string,algorithm:string,priority:number)=>({id,task_id:id,project_id:'p',kind:'TRAINING',
    task_status:status,status,asset_algorithm_id:algorithm,asset_algorithm_name:algorithm==='a'?'焊缝巡检':'管线巡检',
    task_name:'样本 '+id,queue_priority:priority,priority_scheme:'lower_number_first'});
  const jobs=[
    job('running','RUNNING','a',20),job('paused','PAUSED','a',20),
    ...Array.from({length:21},(_,i)=>job('queue-'+i,'QUEUED','a',50)),job('waiting','WAITING_RESOURCE','b',77),
    job('finished','SUCCEEDED','b',50),job('failed','FAILED','b',77),job('stopped','CANCELLED','a',50),
  ];
  await page.route('**/api/**',route=>{
    const url=new URL(route.request().url());
    if(url.pathname==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'测试'}}});
    if(url.pathname==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(url.pathname==='/api/projects/p/jobs'){
      expect(url.searchParams.get('summary_only')).toBe('true');
      return route.fulfill({json:jobs});
    }
    if(url.pathname==='/api/v62/projects/p/tasks'){
      expect(url.searchParams.get('wall_view')).toBe('true');
      const group=url.searchParams.get('group')||'all', algorithm=url.searchParams.get('algorithm');
      const priority=url.searchParams.get('priority'), query=url.searchParams.get('query');
      const groups:Record<string,string[]>={running:['RUNNING','PAUSED'],queued:['QUEUED','WAITING_RESOURCE'],
        completed:['SUCCEEDED'],failed:['FAILED'],stopped:['CANCELLED']};
      const matched=jobs.filter(row=>(group==='all'||groups[group].includes(row.status))&&
        (!algorithm||row.asset_algorithm_id===algorithm)&&(!priority||String(row.queue_priority)===priority)&&
        (!query||row.task_name.includes(query))).sort((left,right)=>left.status==='WAITING_RESOURCE'?-1:right.status==='WAITING_RESOURCE'?1:0);
      const offset=Number(url.searchParams.get('cursor')||0);
      return route.fulfill({json:{ok:true,project_id:'p',items:matched.slice(offset,offset+20),total:matched.length,
        counts:{all:27,running:2,queued:22,completed:1,failed:1,stopped:1},
        algorithms:{a:'焊缝巡检',b:'管线巡检'},priorities:[20,50,77],
        next_cursor:offset+20<matched.length?'20':null,previous_cursor:null,filter_options:{}}});
    }
    return route.fulfill({status:404,json:{detail:'unhandled'}});
  });
  await page.setViewportSize({width:1440,height:900});
  await page.goto('/app/#/projects/p/training/tasks');
  const groups=page.getByRole('navigation',{name:'训练任务状态分组'});
  for(const label of ['全部 27','进行中 2','排队中 22','已完成 1','失败 1','已停止 1'])
    await expect(groups.getByRole('button',{name:label,exact:true})).toBeVisible();
  for(const [group,id] of [['进行中','paused'],['已完成','finished'],['失败','failed'],['已停止','stopped'],['排队中','waiting']]){
    await groups.getByRole('button',{name:new RegExp('^'+group)}).click();
    await expect(groups.getByRole('button',{name:new RegExp('^'+group)})).toHaveAttribute('aria-pressed','true');
    await expect(page.getByRole('cell',{name:id,exact:true})).toBeVisible();
    await page.screenshot({path:info.outputPath('vue-group-'+id+'-1440x900.png'),animations:'disabled'});
  }
  await page.getByRole('button',{name:'下一页',exact:true}).click();
  await expect(page).toHaveURL(/cursor=20/);
  await expect(page.getByText('本页 2 条')).toBeVisible();
  await page.getByRole('combobox',{name:'所属算法'}).click();
  await page.getByRole('option',{name:'管线巡检',exact:true}).click();
  await page.getByRole('combobox',{name:'优先级'}).press('ArrowDown');
  await page.getByRole('option',{name:'77',exact:true}).click();
  await page.getByRole('textbox',{name:/搜索任务 ID/}).fill('样本 waiting');
  await page.getByRole('button',{name:'查询',exact:true}).click();
  await expect(page).toHaveURL(/group=queued.*algorithm=b.*priority=77/);
  await expect(page.getByText('本页 1 条')).toBeVisible();
  await expect(page.getByRole('cell',{name:'waiting',exact:true})).toBeVisible();
  await page.screenshot({path:info.outputPath('vue-combined-1440x900.png'),animations:'disabled'});
  await page.setViewportSize({width:390,height:844});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.screenshot({path:info.outputPath('vue-combined-390x844.png'),animations:'disabled'});
  await page.getByRole('button',{name:'重置'}).click();
  await expect(page).toHaveURL(/training\/tasks$/);
  await expect(groups.getByRole('button',{name:'全部 27'})).toHaveAttribute('aria-pressed','true');
});

test('training lifecycle bulk actions journal partial, failed and unknown receipts across refresh', async({page},info)=>{
  await serveApp(page);
  const states:Record<string,string>={one:'RUNNING',two:'RUNNING',done:'SUCCEEDED'};
  const rows=()=>Object.entries(states).map(([id,status])=>({id,task_id:id,project_id:'p',kind:'TRAINING',status}));
  const writes:string[]=[];
  let allowStop=false, failAllResumes=false;
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    const method=route.request().method();
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'测试'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/projects/p/jobs')return route.fulfill({json:rows()});
    if(path==='/api/v62/projects/p/tasks'){
      const second=new URL(route.request().url()).searchParams.get('cursor')==='next';
      return route.fulfill({json:{ok:true,project_id:'p',items:rows().filter(row=>second?row.id==='two':row.id!=='two'),
        next_cursor:second?null:'next',filter_options:{}}});
    }
    const id=path.split('/').at(-1)!;
    if(method==='GET'&&states[id])return route.fulfill({json:{ok:true,project_id:'p',task:rows().find(row=>row.id===id)}});
    if(method==='POST'){
      const taskId=path.split('/').at(-2)!;
      writes.push(taskId+':'+id);
      if(id==='pause'&&taskId==='two')return route.fulfill({status:409,json:{detail:'任务已经变化'}});
      if(id==='resume'&&failAllResumes)return route.fulfill({status:409,json:{detail:'暂不允许继续'}});
      if(id==='cancel'&&!allowStop)return route.fulfill({status:503,json:{detail:'停止结果未知'}});
      states[taskId]=id==='pause'?'PAUSED':id==='resume'?'RUNNING':'CANCELLED';
      const time='2026-12-11T09:00:00Z';
      if(id==='pause'||id==='resume')return route.fulfill({json:{id:taskId,
        ...(id==='pause'?{status:'paused',paused_at:time}:{status:'running',resumed_at:time})}});
      return route.fulfill({json:rows().find(row=>row.id===taskId)});
    }
    return route.fulfill({status:404,json:{detail:'unhandled'}});
  });
  page.on('dialog',dialog=>dialog.accept());
  await page.setViewportSize({width:1440,height:900});
  await page.goto('/app/#/projects/p/training/tasks');
  const checkbox=(id:string)=>page.getByRole('checkbox',{name:'选择训练任务 '+id,exact:true});
  const journal=page.getByRole('region',{name:'批量任务回执'});
  await page.getByRole('button',{name:'批量操作',exact:true}).click();
  await expect(checkbox('done')).toBeDisabled();
  await checkbox('one').press('Space');
  await expect(checkbox('one')).toBeChecked();
  await page.getByRole('button',{name:'下一页',exact:true}).click();
  await checkbox('two').press('Space');
  await expect(checkbox('two')).toBeChecked();
  await page.screenshot({path:info.outputPath('vue-batch-1440x900.png'),animations:'disabled'});
  await page.getByRole('button',{name:'批量暂停（2）'}).click();
  await expect(journal).toContainText('已核验 1 · 未执行或拒绝 1 · 待核验 0');
  await checkbox('two').press('Space');
  await expect(checkbox('two')).not.toBeChecked();
  await page.getByRole('button',{name:'上一页',exact:true}).click();
  await checkbox('one').press('Space');
  await expect(checkbox('one')).toBeChecked();
  failAllResumes=true;
  await page.getByRole('button',{name:'批量继续（1）'}).click();
  await expect(journal).toContainText('已核验 0 · 未执行或拒绝 1 · 待核验 0');
  failAllResumes=false;
  await page.getByRole('button',{name:'批量继续（1）'}).click();
  await expect(journal).toContainText('已核验 1 · 未执行或拒绝 0 · 待核验 0');
  await page.setViewportSize({width:390,height:844});
  await checkbox('one').press('Space');
  await expect(checkbox('one')).toBeChecked();
  await page.getByRole('button',{name:'批量停止（1）'}).click();
  await expect(journal).toContainText('待核验 1');
  await expect(page.getByRole('button',{name:'批量停止（1）'})).toBeDisabled();
  await page.screenshot({path:info.outputPath('vue-batch-390x844.png'),animations:'disabled'});
  // At 390px the task-ID column is intentionally hidden; the selection checkbox
  // keeps the same accessible identity for this row without restoring that column.
  const row=page.getByRole('row').filter({has:checkbox('one')});
  await expect(row).toHaveCount(1);
  const detailButton=row.getByRole('button',{name:'详情',exact:true});
  await expect(detailButton).toBeVisible();
  await detailButton.click();
  const detail=page.getByRole('dialog',{name:'任务详情'});
  await expect(detail.getByRole('button',{name:'停止任务',exact:true})).toBeDisabled();
  await expect(detail.getByRole('button',{name:'暂停训练',exact:true})).toBeDisabled();
  await page.screenshot({path:info.outputPath('vue-batch-detail-390x844.png'),animations:'disabled'});
  expect(writes).toHaveLength(5);
  await page.keyboard.press('Escape');
  await expect(detail).toBeHidden();
  await page.reload();
  await expect(journal).toContainText('待核验 1');
  expect(writes).toEqual(['one:pause','two:pause','one:resume','one:resume','one:cancel']);
  states.one='CANCELLED';allowStop=true;
  await journal.getByRole('button',{name:'核验原任务状态'}).click();
  await expect(journal).toContainText('已核验 1 · 未执行或拒绝 0 · 待核验 0');
  expect(writes).toHaveLength(5);
});

test('training task rows use one-line Chinese issue summaries and keep full raw errors in detail',async({page},info)=>{
  const long='详细信息 '.repeat(50);
  const tasks=[
    {project_id:'p',task_id:'bad-space',kind:'TRAINING',algorithm_name:'磁盘巡检',status:'FAILED',phase:'training',
      progress_percent:40,error:`ENOSPC: no space left on device, write ${long}`},
    {project_id:'p',task_id:'bad-cuda',kind:'TRAINING',algorithm_name:'显存巡检',status:'FAILED',phase:'training',
      progress_percent:55,error:`CUDA out of memory. Tried to allocate ${long}`},
    {project_id:'p',task_id:'bad-unknown',kind:'TRAINING',algorithm_name:'未知故障',status:'FAILED',phase:'training',
      progress_percent:61,error:`E_ISOLATED_FUTURE_CODE: ${long}`},
  ];
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),
      contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v62/projects/p/tasks')return route.fulfill({json:{ok:true,project_id:'p',items:tasks,
      next_cursor:null,filter_options:{status:['FAILED'],kind:['TRAINING']}}});
    const detail=path.match(/^\/api\/v62\/projects\/p\/tasks\/([^/]+)$/);
    if(detail){
      const task=tasks.find(row=>row.task_id===detail[1]);
      return task?route.fulfill({json:{ok:true,project_id:'p',task}}):route.fulfill({status:404,json:{detail:'not found'}});
    }
    if(path==='/api/v62/projects/p/training-tasks/bad-space/recovery')
      return route.fulfill({json:{ok:true,recovery:{task_id:'bad-space',project_id:'p',task_status:'FAILED',available:false,recoverable:false}}});
    if(path==='/api/projects/p/jobs/bad-space/log')return route.fulfill({contentType:'text/plain',body:'isolated training log'});
    return route.fulfill({status:404,json:{detail:'unhandled '+path}});
  });
  await page.setViewportSize({width:1440,height:900});
  await page.goto('/app/#/projects/p/training/tasks');
  const rows=page.locator('.el-table__body-wrapper .el-table__row');
  await expect(rows).toHaveCount(3);
  await expect(rows.filter({hasText:'bad-space'})).toContainText('磁盘空间不足');
  await expect(rows.filter({hasText:'bad-cuda'})).toContainText('显存或内存不足');
  await expect(rows.filter({hasText:'bad-unknown'})).toContainText('执行异常，查看详情核对原文');
  for(const forbidden of ['ENOSPC','CUDA out of memory','E_ISOLATED_FUTURE_CODE','详细信息 详细信息']){
    await expect(page.locator('.el-table__body-wrapper')).not.toContainText(forbidden);
  }
  const heights=await rows.evaluateAll(nodes=>nodes.map(node=>node.getBoundingClientRect().height));
  expect(Math.max(...heights)-Math.min(...heights)).toBeLessThanOrEqual(2);
  await page.screenshot({path:info.outputPath('training-task-row-issue-1440x900.png'),animations:'disabled'});
  const bad=rows.filter({hasText:'bad-space'});
  await bad.getByRole('button',{name:'详情',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'任务详情'});
  await expect(dialog).toContainText('ENOSPC: no space left on device, write');
  await expect(dialog).toContainText('详细信息 详细信息');
});

test('top report closes alone and same-document hash navigation reopens task detail with one-Escape focus', async ({page},info) => {
  await serveApp(page);
  const normal={project_id:'p',task_id:'normal-task',kind:'TRAINING',status:'SUCCEEDED',task_name:'普通任务',algorithm_name:'测试算法',progress_percent:100};
  const legacy={project_id:'p',task_id:'legacy-only-scale',kind:'TRAINING',status:'SUCCEEDED',legacy_only:true,report_job_id:'legacy-only-scale',task_name:'旧流程报告',progress_percent:null};
  await page.route('**/api/**',route=>{
    const url=new URL(route.request().url()),path=url.pathname,method=route.request().method();
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.615'}});
    if(path==='/api/v62/projects/p/tasks'&&method==='GET'){
      const tail=url.searchParams.get('cursor')==='wall.test.1500';
      return route.fulfill({json:{ok:true,project_id:'p',items:tail?[legacy]:[normal],next_cursor:null,previous_cursor:null,total:1502,
        counts:{all:1502,completed:1502,running:0,queued:0,failed:0,stopped:0},algorithms:{},priorities:[],filter_options:{},offset:tail?1500:0}});
    }
    if(path==='/api/v62/projects/p/tasks/normal-task'&&method==='GET')return route.fulfill({json:{ok:true,project_id:'p',task:normal}});
    return route.fulfill({status:404,json:{detail:'unhandled '+method+' '+path}});
  });
  await page.setViewportSize({width:1280,height:720});
  await page.goto('/app/#/projects/p/training/tasks');
  await page.getByRole('row').filter({hasText:'普通任务'}).getByRole('button',{name:'详情',exact:true}).click();
  const detail=page.getByRole('dialog',{name:'任务详情',exact:true});
  await expect(detail).toBeVisible();
  await detail.getByRole('button',{name:'训练报告',exact:true}).click();
  const report=page.getByRole('dialog',{name:'训练报告与评测',exact:true});
  await expect(report).toBeVisible();
  await expect.poll(()=>report.evaluate(node=>!node.closest('.el-overlay')?.classList.contains('dialog-fade-enter-active'))).toBe(true);
  // A top-level report owns Escape first; the detail stays visible and keeps the lock.
  await page.keyboard.press('Escape');
  await expect(report).toBeHidden();
  await expect(detail).toBeVisible();
  await expect.poll(()=>page.evaluate(()=>document.body.classList.contains('el-popup-parent--hidden'))).toBe(true);
  // Leave the report open while the app changes its own hash to another cursor page.
  await detail.getByRole('button',{name:'训练报告',exact:true}).click();
  await expect(report).toBeVisible();
  await expect.poll(()=>report.evaluate(node=>!node.closest('.el-overlay')?.classList.contains('dialog-fade-enter-active'))).toBe(true);
  await page.evaluate(()=>{(window as any).__keepTrainingWallDocument=true});
  await page.goto('/app/#/projects/p/training/tasks?cursor=wall.test.1500');
  await expect(page.getByText('本页 1 条 · 共 1502 条',{exact:true})).toBeVisible();
  expect(await page.evaluate(()=>(window as any).__keepTrainingWallDocument===true)).toBe(true);
  await expect(detail).toBeHidden();
  await expect(report).toBeHidden();
  await expect.poll(()=>page.evaluate(()=>document.body.classList.contains('el-popup-parent--hidden'))).toBe(false);
  const row=page.getByRole('row').filter({has:page.getByRole('button',{name:'更多任务操作：legacy-only-scale',exact:true})});
  await expect(row).toHaveCount(1);
  const legacyDetail=row.getByRole('button',{name:'详情',exact:true});
  await legacyDetail.click();
  const legacyDialog=page.getByRole('dialog',{name:'任务详情',exact:true});
  await expect(legacyDialog.getByRole('heading',{name:'legacy-only-scale',exact:true})).toBeVisible();
  await expect(legacyDialog).toContainText('历史任务来自旧版任务摘要');
  await expect.poll(()=>page.evaluate(()=>{
    const dialog=document.querySelector('.el-overlay-dialog[aria-label="任务详情"]');const overlay=dialog?.closest('.el-overlay');
    return !!dialog&&!!overlay&&!overlay.classList.contains('dialog-fade-enter-active')&&dialog.contains(document.activeElement);
  })).toBe(true);
  await page.screenshot({path:info.outputPath('training-detail-after-hash-ready-1280x720.png'),animations:'disabled'});
  await page.keyboard.press('Escape');
  await expect(legacyDialog).toBeHidden();
  await expect.poll(()=>page.evaluate(()=>new URLSearchParams(location.hash.split('?')[1]||'').get('task'))).toBeNull();
  expect(new URLSearchParams(page.url().split('#')[1]?.split('?')[1]||'').get('cursor')).toBe('wall.test.1500');
  await expect(legacyDetail).toBeFocused();
  await expect.poll(()=>page.evaluate(()=>document.body.classList.contains('el-popup-parent--hidden'))).toBe(false);
});

async function lateDeletionFixture(page:Page,outcome:'success'|'rejected'|'unknown'){
  const rows:Record<string,unknown>[]=['alpha','beta'].map(task_id=>({task_id,project_id:'p',kind:'TRAINING',status:'SUCCEEDED',progress_percent:100}));
  let release=()=>{};const gate=new Promise<void>(resolve=>{release=resolve});
  const writes:string[]=[];let listRequests=0;
  await serveApp(page);
  await page.route('**/api/**',async route=>{
    const request=route.request(),url=new URL(request.url()),path=url.pathname,method=request.method();
    if(method!=='GET'){
      writes.push(method+' '+path);
      if(method==='DELETE'&&path==='/api/v12/projects/p/jobs/alpha'){
        await gate;
        if(outcome==='success'){
          const index=rows.findIndex(row=>row.task_id==='alpha');
          if(index>=0)rows.splice(index,1);
          return route.fulfill({json:{ok:true}});
        }
        if(outcome==='rejected')return route.fulfill({status:409,json:{detail:'任务记录受保护，不能删除'}});
        return route.fulfill({status:503,json:{detail:'删除结果未知'}});
      }
      return route.abort();
    }
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v62/projects/p/tasks'){
      listRequests++;
      return route.fulfill({json:{ok:true,project_id:'p',items:rows.map(row=>({...row})),next_cursor:null,
        filter_options:{status:['SUCCEEDED'],kind:['TRAINING']},counts:{all:rows.length,completed:rows.length,running:0,queued:0,failed:0,stopped:0},algorithms:{},priorities:[]}});
    }
    const detail=path.match(/^\/api\/v62\/projects\/p\/tasks\/([^/]+)$/);
    if(detail){
      const row=rows.find(item=>item.task_id===detail[1]);
      return row?route.fulfill({json:{ok:true,project_id:'p',task:row}}):route.fulfill({status:404,json:{detail:'任务不存在'}});
    }
    return route.fulfill({status:404,json:{detail:'fixture'}});
  });
  await page.goto('/app/#/projects/p/training/tasks?task=alpha');
  const drawer=page.getByRole('dialog',{name:'任务详情',exact:true});
  await expect(drawer.getByRole('heading',{name:'alpha',exact:true})).toBeVisible();
  return {rows,writes,release:(()=>release()),listRequests:()=>listRequests,drawer};
}

function lateDeletionTask(page:Page){
  return new URLSearchParams(page.url().split('#')[1]?.split('?')[1]||'').get('task');
}

async function requestLateDeletion(page:Page,drawer:ReturnType<Page['getByRole']>,accept=true){
  const trigger=drawer.getByRole('button',{name:'更多任务操作',exact:true});
  const remove=page.getByRole('menuitem',{name:'删除任务记录',exact:true});
  await trigger.click();
  const handleConfirmation=page.waitForEvent('dialog').then(async dialog=>{
    const message=dialog.message();
    if(accept)await dialog.accept();
    else await dialog.dismiss();
    return message;
  });
  const [message]=await Promise.all([handleConfirmation,remove.click()]);
  expect(message).toContain('确认删除这条已结束训练任务记录');
  await expect(remove).toBeHidden();
  await expect(trigger).toBeFocused();
}

test('late deletion success after switching to Beta preserves Beta detail and refreshes authoritative list',async({page},info)=>{
  const f=await lateDeletionFixture(page,'success');
  await requestLateDeletion(page,f.drawer,false);
  // Cancelling the existing confirmation writes nothing and keeps Alpha open.
  await expect(f.drawer.getByRole('heading',{name:'alpha',exact:true})).toBeVisible();
  expect(f.writes.length).toBe(0);
  await requestLateDeletion(page,f.drawer);
  await expect.poll(()=>f.writes.length).toBe(1);
  await page.keyboard.press('Escape');
  await expect(f.drawer).toBeHidden();
  await page.getByRole('row').filter({hasText:'beta'}).getByRole('button',{name:'详情',exact:true}).click();
  await expect(f.drawer.getByRole('heading',{name:'beta',exact:true})).toBeVisible();
  expect(lateDeletionTask(page)).toBe('beta');
  await page.screenshot({path:info.outputPath('late-deletion-beta-open.png'),animations:'disabled'});
  const list=page.waitForResponse(response=>response.url().includes('/api/v62/projects/p/tasks?')&&response.request().method()==='GET');
  f.release();
  await list;
  await expect(f.drawer.getByRole('heading',{name:'beta',exact:true})).toBeVisible();
  expect(lateDeletionTask(page)).toBe('beta');
  await expect(f.drawer).toBeVisible();
  await expect(page.getByText('已结束的训练任务记录已删除；已生成的算法版本不受影响。')).toHaveCount(0);
  await expect(page.getByRole('row').filter({hasText:'alpha'})).toHaveCount(0);
  await expect(page.getByRole('row').filter({hasText:'beta'})).toHaveCount(1);
  expect(f.writes.filter(item=>item.startsWith('DELETE '))).toEqual(['DELETE /api/v12/projects/p/jobs/alpha']);
  expect(f.listRequests()).toBeGreaterThan(1);
});

test('late deletion success cannot close a later reopened detail of the same task id',async({page},info)=>{
  const f=await lateDeletionFixture(page,'success');
  await requestLateDeletion(page,f.drawer);
  await expect.poll(()=>f.writes.length).toBe(1);
  await page.keyboard.press('Escape');
  await expect(f.drawer).toBeHidden();
  await page.getByRole('row').filter({hasText:'alpha'}).getByRole('button',{name:'详情',exact:true}).click();
  await expect(f.drawer.getByRole('heading',{name:'alpha',exact:true})).toBeVisible();
  await page.screenshot({path:info.outputPath('late-deletion-alpha-reopened.png'),animations:'disabled'});
  const list=page.waitForResponse(response=>response.url().includes('/api/v62/projects/p/tasks?')&&response.request().method()==='GET');
  f.release();
  await list;
  await expect(f.drawer.getByRole('heading',{name:'alpha',exact:true})).toBeVisible();
  await expect(f.drawer).toBeVisible();
  expect(lateDeletionTask(page)).toBe('alpha');
  await expect(page.getByText('已结束的训练任务记录已删除；已生成的算法版本不受影响。')).toBeVisible();
  await expect(page.getByRole('row').filter({hasText:'alpha'})).toHaveCount(0);
});

for(const outcome of ['rejected','unknown'] as const){
  test(`late deletion ${outcome} stays on Alpha's identity and never reissues the write`,async({page},info)=>{
    const f=await lateDeletionFixture(page,outcome);
    await requestLateDeletion(page,f.drawer);
    await expect.poll(()=>f.writes.length).toBe(1);
    await page.keyboard.press('Escape');
    await expect(f.drawer).toBeHidden();
    await page.getByRole('row').filter({hasText:'beta'}).getByRole('button',{name:'详情',exact:true}).click();
    await expect(f.drawer.getByRole('heading',{name:'beta',exact:true})).toBeVisible();
    const list=page.waitForResponse(response=>response.url().includes('/api/v62/projects/p/tasks?')&&response.request().method()==='GET');
    f.release();
    await list;
    await expect(f.drawer.getByRole('heading',{name:'beta',exact:true})).toBeVisible();
    await expect(f.drawer).toBeVisible();
    expect(lateDeletionTask(page)).toBe('beta');
    await expect(page.getByRole('row').filter({hasText:'alpha'})).toHaveCount(1);
    await expect(page.getByRole('row').filter({hasText:'beta'})).toHaveCount(1);
    if(outcome==='rejected'){
      await expect(page.getByText('删除任务记录请求未受理：任务记录受保护，不能删除')).toHaveCount(0);
    }else{
      await expect(page.getByText(/删除任务记录结果待核验/)).toHaveCount(0);
    }
    await page.screenshot({path:info.outputPath(`late-deletion-${outcome}-beta.png`),animations:'disabled'});
    await page.keyboard.press('Escape');
    await expect(f.drawer).toBeHidden();
    await page.getByRole('row').filter({hasText:'alpha'}).getByRole('button',{name:'详情',exact:true}).click();
    await expect(f.drawer.getByRole('heading',{name:'alpha',exact:true})).toBeVisible();
    if(outcome==='rejected'){
      await expect(page.getByText('删除任务记录请求未受理：任务记录受保护，不能删除')).toBeVisible();
    }else{
      await expect(page.getByText(/删除任务记录结果待核验/)).toBeVisible();
    }
    expect(f.writes.filter(item=>item.startsWith('DELETE '))).toEqual(['DELETE /api/v12/projects/p/jobs/alpha']);
  });
}
