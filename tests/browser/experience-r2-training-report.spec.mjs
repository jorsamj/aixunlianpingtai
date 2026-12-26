import {chromium, test, expect} from '@playwright/test';
import {mkdtempSync, rmSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';

function canvasReadings(canvases) {
  return canvases.evaluateAll(nodes => nodes.map(canvas => {
    const rect = canvas.getBoundingClientRect();
    const reading = {width: canvas.width, height: canvas.height, cssWidth: rect.width, cssHeight: rect.height, painted: 0};
    if (rect.width <= 0 || rect.height <= 0 || !canvas.width || !canvas.height) return reading;
    try {
      const context = canvas.getContext('2d');
      if (!context) return {...reading, error: 'canvas context unavailable'};
      const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
      const stepX = Math.max(2, Math.floor(canvas.width / 128));
      const stepY = Math.max(2, Math.floor(canvas.height / 64));
      for (let y = 0; y < canvas.height; y += stepY) {
        for (let x = 0; x < canvas.width; x += stepX) {
          if (pixels[(y * canvas.width + x) * 4 + 3] > 0) reading.painted++;
        }
      }
    } catch (error) {
      reading.error = String(error);
    }
    return reading;
  }));
}

async function expectTrendChartsPainted(report, info) {
  const canvases = report.locator('.report-trend-panel .chart canvas');
  await expect(canvases.first()).toBeVisible({timeout: 30_000});
  await expect.poll(async () => (await canvasReadings(canvases))
    .some(reading => reading.painted > 0 && reading.cssWidth > 0 && reading.cssHeight > 0), {timeout: 30_000}).toBe(true);
  const readings = await canvasReadings(canvases);
  writeFileSync(info.outputPath('training-report-chart-readiness.json'), JSON.stringify(readings, null, 2));
}

test('R2 training report keeps metrics clear and moves initialization receipt into trace tab', async ({page, request, context}, info) => {
  test.setTimeout(120_000);
  await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  const created = await request.post('/api/projects', {data: {name: '体验整改 R2 报告隔离验收'}});
  expect(created.ok()).toBe(true);
  const projectId = (await created.json()).id;
  const jobId = 'r2-job';
  const reportResponse = {
    ok: true, project_id: projectId, job_id: jobId, algorithm_id: 'algo-r2', version_id: 'v-r2-3',
    state: 'AVAILABLE', source: 'DURABLE_FINALIZED', message: '训练已完成，实际指标来自归档模型验证。',
    timing: {timing_status: 'verified', first_started_at: '2026-12-17T03:00:00Z', wall_finished_at: '2026-12-17T04:30:00Z',
      wall_elapsed_seconds: 5400, active_training_seconds: 3600, active_training_seconds_complete: true,
      attempt_started_at: '2026-12-17T03:20:00Z', attempt_elapsed_seconds: 4200},
    configuration: {epochs: 50, imgsz: 640, batch: 16}, actual_parameters: {epochs: 50, imgsz: 640, batch: 16},
    result: {status: 'succeeded', completion_reason: 'completed', requested_epochs: 50, final_epoch: 50,
      best_epoch: 42, training_outcome: 'completed', started_at: '2026-12-17T03:20:00Z',
      finished_at: '2026-12-17T04:30:00Z', elapsed_seconds: 4200, snapshot_id: 'snap-r2-demo',
      dataset_revision_id: 'dataset-r2-demo'},
    val_metrics: {precision: 0.934, recall: 0.921, map50: 0.938, map50_95: 0.731},
    best_metrics: {precision: 0.941, recall: 0.928, map50: 0.947, map50_95: 0.742},
    test_metrics: {precision: 0.912, recall: 0.904, map50: 0.921, map50_95: 0.708},
    final_metrics: {precision: 0.934, recall: 0.921, map50: 0.938, map50_95: 0.731},
    test_status: 'completed', metric_source: 'report', best_checkpoint_epoch: 42,
    model_binding: {basis: 'archived_checkpoint', identity: 'archived_checkpoint', archived_phase: 'training', current_attempt: 1,
      best: {file_name: 'best.pt', checkpoint_epoch: 42, phase: 'training', identity: 'archived_checkpoint', size_bytes: 1234567},
      last: {file_name: 'last.pt', checkpoint_epoch: 50, phase: 'training', identity: 'recorded_save', size_bytes: 1234568}},
    quality_status: 'passed', warnings: [],
    sample_distribution: {train: {positive: 100, confirmed_negative: 20}, validation: {positive: 20, confirmed_negative: 5},
      test: {positive: 20, confirmed_negative: 5}},
    fixed_zip_split: {state: 'VERIFIED', input_freeze_id: 'freeze-r2-demo', counts: {train: 120, validation: 25, test: 25}, sources: {}},
    history: [
      {epoch: 1, precision: 0.8, recall: 0.79, map50: 0.82, map50_95: 0.62, val_box_loss: 0.22, duration_seconds: 36},
      {epoch: 10, precision: 0.87, recall: 0.85, map50: 0.9, map50_95: 0.7, val_box_loss: 0.14, duration_seconds: 34},
      {epoch: 42, precision: 0.941, recall: 0.928, map50: 0.947, map50_95: 0.742, val_box_loss: 0.08, duration_seconds: 35},
      {epoch: 50, precision: 0.934, recall: 0.921, map50: 0.938, map50_95: 0.731, val_box_loss: 0.09, duration_seconds: 35},
    ],
    history_offset: 0, history_limit: 100, history_total: 4, history_has_next: false,
    evaluation_summary: {status: 'succeeded', image_count: 25, ground_truth_box_count: 48, prediction_box_count: 45, error_sample_count: 4},
  };
  await page.route('**/api/v44/projects/*/jobs/r2-job/report?*', route => route.fulfill({json: reportResponse}));
  const versionDetail = {
    ok: true, project_id: projectId, algorithm_id: 'algo-r2',
    version: {id: 'v-r2-3', algorithm_id: 'algo-r2', version_name: 'V3', version_no: 'V3', framework: 'ultralytics',
      training_status: 'succeeded', training_job_id: jobId, source_type: 'TRAINING',
      created_at: '2026-12-17T04:35:00Z', finished_at: '2026-12-17T04:30:00Z',
      model_file: {file_name: 'best.pt', size_bytes: 1234567, sha256: 'b'.repeat(64)},
      metrics: {map50: 0.947, map50_95: 0.742}, val_metrics: {precision: 0.941, recall: 0.928, map50: 0.947, map50_95: 0.742},
      test_metrics: {precision: 0.912, recall: 0.904, map50: 0.921, map50_95: 0.708},
      training_parameters: {epochs: 50, batch: 16, imgsz: 640},
      parent_version_id: 'v-r2-parent', base_version_id: 'v-r2-top-base',
      training_lineage: {base: {version_id: 'v-r2-lineage-base', version_name: 'V2', model: 'yolo11n.pt', selection_reason: '母模型升级'},
        execution: {mode: 'train', requested_device: 'cpu', actual_device: 'cpu'},
        parameters: {requested: {epochs: 50}, actual: {epochs: 50}},
        artifacts: [{file_name: 'best.pt', sha256: 'b'.repeat(64), size_bytes: 1234567, artifact_kind: 'original'}]}},
    artifacts: {items: [{artifact_id: 'art-r2-1', artifact_kind: 'original', file_name: 'best.pt',
      storage_status: 'uploaded', sha256: 'b'.repeat(64), size_bytes: 1234567}], total: 1, truncated: false},
  };
  await page.route('**/api/v12/projects/*/algorithms/algo-r2?*', route => route.fulfill({json: versionDetail}));

  await page.setViewportSize({width: 1440, height: 900});
  const reportUrl = `/app/#/projects/${projectId}/training/reports/${jobId}`;
  await page.goto(reportUrl);
  const report = page.getByRole('region', {name: '训练报告', exact: true});
  await expect(report).toBeVisible({timeout: 30000});
  await expect(report.getByRole('button', {name: '查看模型初始化回执', exact: true})).toHaveCount(0);
  for (const tab of ['训练概况', '训练过程', '独立评测', '样本诊断', '训练溯源']) {
    await expect(report.getByRole('button', {name: tab, exact: true})).toBeVisible();
  }
  await expect(report.getByRole('button', {name: '训练溯源', exact: true})).toHaveCount(1);
  await expect(report.getByRole('button', {name: /独立评测/}).first()).toBeVisible();
  await expect(report).toContainText('训练结果');
  await expect(report).toContainText('mAP50');
  await expect(report).toContainText('归档 best.pt 指标');
  await expect(report.getByRole('region', {name: '主要训练趋势'})).toBeVisible();
  await expectTrendChartsPainted(report, info);
  await expect(report.locator('.report-artifacts')).toContainText('best.pt');
  await page.screenshot({path: info.outputPath('experience-r2-training-report-overview-1440x900.png'), animations: 'disabled'});

  await report.getByRole('button', {name: '训练溯源', exact: true}).click();
  const identity=report.getByRole('region',{name:'身份与来源',exact:true});
  await expect(identity).toBeVisible({timeout: 30000});
  const receipt = identity.getByRole('link', {name: '查看模型初始化回执', exact: true});
  await expect(receipt).toBeVisible();
  await expect(receipt).toHaveAttribute('href', /training\/tasks\?.*task=r2-job/);
  const tracePanel = report.getByRole('region', {name: '训练溯源', exact: true});
  await expect(tracePanel).toContainText('训练快照');
  await expect(tracePanel).toContainText('训练基座版本名称');
  await expect(tracePanel).not.toContainText('未记录详细训练溯源');
  await expect(tracePanel).not.toContainText('未记录版本关系或详细血缘');
  const relation = tracePanel.getByRole('region', {name: '版本关系', exact: true});
  const lineage = tracePanel.getByRole('region', {name: '版本血缘', exact: true});
  await expect(relation).toBeVisible();
  await expect(lineage).toBeVisible();
  await expect(tracePanel).toContainText('版本关系来自版本记录，训练基座来自训练溯源');
  await expect(relation).toContainText('记录父版本 ID');
  await expect(relation).toContainText('记录基础版本 ID');
  await expect(relation).toContainText('v-r2-parent');
  await expect(relation).toContainText('v-r2-top-base');
  await expect(relation).not.toContainText('v-r2-lineage-base');
  await expect(lineage).toContainText('训练基座版本 ID');
  await expect(lineage).toContainText('v-r2-lineage-base');
  await expect(lineage).not.toContainText('v-r2-top-base');
  const copiedValues = new Map();
  for (const [label, value] of [
    ['复制记录父版本 ID', 'v-r2-parent'],
    ['复制记录基础版本 ID', 'v-r2-top-base'],
    ['复制训练基座版本 ID', 'v-r2-lineage-base'],
  ]) {
    const copy = tracePanel.getByRole('button', {name: label, exact: true});
    await expect(copy).toBeVisible();
    await copy.click();
    await expect(copy).toHaveText('已复制');
    copiedValues.set(label, await page.evaluate(() => navigator.clipboard.readText()));
    expect(copiedValues.get(label)).toBe(value);
  }
  await expect(tracePanel.getByRole('button', {name: '查看记录父版本报告', exact: true})).toBeVisible();
  const topBaseReport = tracePanel.getByRole('button', {name: '查看记录基础版本报告', exact: true});
  await expect(topBaseReport).toBeVisible();
  await page.screenshot({path: info.outputPath('experience-r2-training-report-trace-1440x900.png'), animations: 'disabled'});
  await page.screenshot({path: info.outputPath('training-lineage-complete-1440x900.png'), animations: 'disabled'});

  // The report jump uses the top-level base version ID, not the nested lineage ID.
  await topBaseReport.click();
  await expect.poll(() => {
    const hash = new URL(page.url()).hash;
    return new URLSearchParams(hash.split('?')[1] || '').get('version');
  }).toBe('v-r2-top-base');
  expect(new URL(page.url()).hash).not.toContain('v-r2-lineage-base');

  // Only the nested training lineage base version is recorded.
  delete versionDetail.version.parent_version_id;
  delete versionDetail.version.base_version_id;
  await page.goto(reportUrl);
  const nestedReport = page.getByRole('region', {name: '训练报告', exact: true});
  await expect(nestedReport).toBeVisible({timeout: 30000});
  await nestedReport.getByRole('button', {name: '训练溯源', exact: true}).click();
  const nestedTrace = nestedReport.getByRole('region', {name: '训练溯源', exact: true});
  await expect(nestedTrace.getByRole('region', {name: '版本关系', exact: true})).toHaveCount(0);
  const nestedLineage = nestedTrace.getByRole('region', {name: '版本血缘', exact: true});
  await expect(nestedLineage).toBeVisible();
  await expect(nestedLineage).toContainText('训练基座版本 ID');
  await expect(nestedLineage.getByText('v-r2-lineage-base', {exact: true})).toHaveCount(1);
  await expect(nestedTrace).not.toContainText('未记录详细训练溯源');
  await expect(nestedTrace).not.toContainText('未记录版本关系或详细血缘');
  await expect(nestedTrace.getByRole('button', {name: '复制记录基础版本 ID', exact: true})).toHaveCount(0);
  await page.screenshot({path: info.outputPath('training-lineage-nested-only-1440x900.png'), animations: 'disabled'});

  // Top-level parent/base relations are trusted persisted fields and remain
  // actionable even when detailed training_lineage was not recorded.
  versionDetail.version.training_lineage = {};
  versionDetail.version.parent_version_id = 'v-r2-parent';
  versionDetail.version.base_version_id = 'v-r2-top-base';
  await page.reload();
  const topReport = page.getByRole('region', {name: '训练报告', exact: true});
  await expect(topReport).toBeVisible({timeout: 30000});
  await topReport.getByRole('button', {name: '训练溯源', exact: true}).click();
  const topTrace = topReport.getByRole('region', {name: '训练溯源', exact: true});
  await expect(topTrace).toContainText('记录父版本 ID');
  await expect(topTrace).toContainText('记录基础版本 ID');
  await expect(topTrace).toContainText('v-r2-parent');
  await expect(topTrace).toContainText('v-r2-top-base');
  await expect(topTrace.getByRole('region', {name: '版本血缘', exact: true})).toHaveCount(0);
  await expect(topTrace.getByText('未记录详细训练溯源', {exact: true})).toHaveCount(1);
  await expect(topTrace).not.toContainText('未记录版本关系或详细血缘');
  await expect(topReport.getByRole('button', {name: '复制记录父版本 ID', exact: true})).toBeVisible();
  await expect(topReport.getByRole('button', {name: '复制记录基础版本 ID', exact: true})).toBeVisible();
  await expect(topReport.getByRole('button', {name: '查看记录父版本报告', exact: true})).toBeVisible();
  await expect(topReport.getByRole('button', {name: '查看记录基础版本报告', exact: true})).toBeVisible();
  await page.screenshot({path: info.outputPath('training-lineage-top-level-relations-only-1440x900.png'), animations: 'disabled'});

  // Neither detailed lineage nor top-level relation evidence exists.
  delete versionDetail.version.parent_version_id;
  delete versionDetail.version.base_version_id;
  await page.reload();
  const missingReport = page.getByRole('region', {name: '训练报告', exact: true});
  await expect(missingReport).toBeVisible({timeout: 30000});
  await missingReport.getByRole('button', {name: '训练溯源', exact: true}).click();
  const missingTrace = missingReport.getByRole('region', {name: '训练溯源', exact: true});
  await expect(missingTrace.getByText('未记录版本关系或详细血缘', {exact: true})).toHaveCount(1);
  await expect(missingTrace.locator('.trace-lineage-missing')).toHaveCount(1);
  await expect(missingTrace.getByRole('region', {name: '版本关系', exact: true})).toHaveCount(0);
  await expect(missingTrace.getByRole('region', {name: '版本血缘', exact: true})).toHaveCount(0);
  await expect(missingReport.getByRole('button', {name: '复制记录父版本 ID', exact: true})).toHaveCount(0);
  await expect(missingReport.getByRole('button', {name: '复制记录基础版本 ID', exact: true})).toHaveCount(0);
  await expect(missingReport.getByRole('button', {name: '复制训练基座版本 ID', exact: true})).toHaveCount(0);
  await expect(missingReport.getByRole('button', {name: '查看记录父版本报告', exact: true})).toHaveCount(0);
  await expect(missingReport.getByRole('button', {name: '查看记录基础版本报告', exact: true})).toHaveCount(0);
  await page.screenshot({path: info.outputPath('training-lineage-missing-1440x900.png'), animations: 'disabled'});

  const origin=new URL(page.url()).origin;
  const directory=mkdtempSync(join(tmpdir(),'training-report-real-zoom-'));
  const zoomContext=await chromium.launchPersistentContext(join(directory,'profile'),{
    channel:'chrome',viewport:{width:1280,height:720},
  });
  try{
    const zoomPage=zoomContext.pages()[0];
    await zoomPage.route('**/api/v44/projects/*/jobs/r2-job/report?*',route=>route.fulfill({json:reportResponse}));
    await zoomPage.route('**/api/v12/projects/*/algorithms/algo-r2?*',route=>route.fulfill({json:versionDetail}));
    const settings=await zoomContext.newPage();
    await settings.goto('chrome://settings/appearance',{waitUntil:'domcontentloaded'});
    await settings.evaluate(value=>chrome.settingsPrivate.setDefaultZoom(value),1.5);
    await expect.poll(()=>zoomPage.evaluate(()=>devicePixelRatio)).toBe(1.5);
    await zoomPage.bringToFront();
    await expect.poll(async()=>Math.abs(await zoomPage.evaluate(()=>innerWidth)-1280/1.5)).toBeLessThan(1);
    await expect.poll(async()=>Math.abs(await zoomPage.evaluate(()=>innerHeight)-720/1.5)).toBeLessThan(1);
    await zoomPage.goto(`${origin}${reportUrl}`);
    const zoomReport=zoomPage.getByRole('region',{name:'训练报告',exact:true});
    await expect(zoomReport).toBeVisible({timeout:30000});
    await zoomReport.getByRole('button',{name:'训练溯源',exact:true}).click();
    const zoomIdentity=zoomReport.getByRole('region',{name:'身份与来源',exact:true});
    await expect(zoomIdentity).toBeVisible({timeout:30000});
    await expect(zoomIdentity).toContainText('algo-r2');
    await expect(zoomIdentity).toContainText('r2-job');
    await expect(zoomIdentity).toContainText('v-r2-3');
    const zoomTrace=zoomReport.getByRole('region',{name:'训练溯源',exact:true});
    const missingNote=zoomTrace.getByText('未记录版本关系或详细血缘',{exact:true});
    await expect(missingNote).toHaveCount(1);
    await expect(zoomTrace.locator('.trace-lineage-missing')).toHaveCount(1);
    await expect(zoomTrace.getByRole('region',{name:'版本关系',exact:true})).toHaveCount(0);
    await expect(zoomTrace.getByRole('region',{name:'版本血缘',exact:true})).toHaveCount(0);
    for(const name of [
      '复制记录父版本 ID','复制记录基础版本 ID','复制训练基座版本 ID',
      '查看记录父版本报告','查看记录基础版本报告',
    ]){
      await expect(zoomReport.getByRole('button',{name,exact:true})).toHaveCount(0);
    }
    const reportDialog=zoomPage.getByRole('dialog',{name:'训练报告与评测',exact:true});
    const closeReport=reportDialog.getByRole('button',{name:'关闭此对话框',exact:true});
    await expect(reportDialog).toBeVisible();
    await expect(closeReport).toBeVisible();
    await expect(closeReport).toBeEnabled();
    await expect(closeReport).toBeInViewport();
    await missingNote.scrollIntoViewIfNeeded();
    await expect(missingNote).toBeInViewport();
    const viewport=await zoomPage.evaluate(()=>({
      width:innerWidth,height:innerHeight,dpr:devicePixelRatio,scrollX,scrollY,
      documentWidth:document.documentElement.scrollWidth,
      documentClientWidth:document.documentElement.clientWidth,
    }));
    expect(viewport.dpr).toBe(1.5);
    expect(Math.abs(viewport.width-1280/1.5)).toBeLessThan(1);
    expect(Math.abs(viewport.height-720/1.5)).toBeLessThan(1);
    expect(viewport.documentWidth).toBeLessThanOrEqual(viewport.width+1);
    const screenshotSession=await zoomContext.newCDPSession(zoomPage);
    const shot=await screenshotSession.send('Page.captureScreenshot',{
      format:'png',fromSurface:true,captureBeyondViewport:false,
    });
    await screenshotSession.detach();
    writeFileSync(info.outputPath('training-lineage-missing-real-zoom-150pct-1280x720.png'),Buffer.from(shot.data,'base64'));
    writeFileSync(info.outputPath('training-lineage-missing-real-zoom-150pct-geometry.json'),JSON.stringify({
      viewport,version_identity:{id:'v-r2-3',job:'r2-job',algorithm:'algo-r2'},
      missing_note_count:1,close_button:await closeReport.boundingBox(),
      tabs:['训练概况','训练过程','独立评测','样本诊断','训练溯源'],
    },null,2));
    await closeReport.click();
    await expect(reportDialog).toBeHidden();
    await expect(zoomPage).toHaveURL(new RegExp(`/projects/${projectId}/training/tasks`));
    await expect(zoomPage.getByRole('heading',{name:'训练任务',exact:true})).toBeVisible();
  }finally{
    await zoomContext.close();
    rmSync(directory,{recursive:true,force:true,maxRetries:3,retryDelay:100});
  }
});
