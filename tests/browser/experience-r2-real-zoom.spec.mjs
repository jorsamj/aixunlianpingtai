import {test, expect} from '@playwright/test';
import {chromium} from 'playwright';
import {execFileSync} from 'node:child_process';
import {mkdtempSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';

async function checkZoom(request, info, zoom) {
  test.setTimeout(120_000);
  const created = await request.post('/api/projects', {data: {name: '体验整改 R2 真实缩放隔离验收'}});
  expect(created.ok()).toBe(true);
  const projectId = (await created.json()).id;
  const origin = new URL((await request.get('/api/health')).url()).origin;
  const algorithm = {id: 'algo-zoom', name: '真实缩放验收算法', algorithm_type: 'yolo_ultralytics', industry: '安全生产',
    source_type: 'internal', current_version_id: 'v-zoom', current_version: {id: 'v-zoom', version_name: 'V1'},
    version_count: 1, map50_percent: 91.2, successful_training_count: 2, trainable: true, updated_at: '2026-12-18T02:00:00Z'};
  const versions = [{id: 'v-zoom', algorithm_id: 'algo-zoom', version_name: 'V1', version_no: 'V1',
    framework: 'ultralytics', training_status: 'SUCCEEDED', training_job_id: 'job-zoom', has_model: true, has_evaluation: false}];
  const directory = mkdtempSync(join(tmpdir(), 'r2-real-chrome-zoom-'));
  let context;
  try {
    context = await chromium.launchPersistentContext(join(directory, 'profile'), {channel: 'chrome', viewport: {width: 1280, height: 720}});
    const page = context.pages()[0];
    const settings = await context.newPage();
    await settings.goto('chrome://settings/appearance', {waitUntil: 'domcontentloaded'});
    await settings.evaluate(value => chrome.settingsPrivate.setDefaultZoom(value), zoom);
    await expect.poll(() => page.evaluate(() => devicePixelRatio)).toBe(zoom);
    await expect.poll(async () => Math.abs(await page.evaluate(() => innerWidth) - 1280 / zoom)).toBeLessThan(1);
    await page.route('**/api/v12/projects/*/algorithms?*', route => route.fulfill({json: {
      ok: true, project_id: projectId, items: [algorithm], total: 1, page: 1, page_size: 10,
      filter_options: {algorithm_type: [], industry: [], source_type: [], training_state: [], sort: []}, categories: [],
    }}));
    await page.route('**/api/v12/projects/*/algorithms/algo-zoom?*', route => route.fulfill({json: {
      ok: true, project_id: projectId, algorithm, items: versions, total: 1, page: 1, page_size: 20,
      versions_deferred: false, latest_created_version: {id: 'v-zoom', version_name: 'V1'},
    }}));
    await page.route('**/api/v42/projects/*/algorithms/algo-zoom/versions/v-zoom/deployments?*', route => route.fulfill({json: {
      ok: true, project_id: projectId, algorithm_id: 'algo-zoom', version_id: 'v-zoom',
      version: {id: 'v-zoom', version_name: 'V1', source_type: 'internal'}, page: 1, page_size: 20, total: 1,
      has_next: false, complete: true, filter_options: {}, items: [
        {id: 'conv-zoom', target: 'onnx', target_name: 'ONNX', status: 'SUCCEEDED', stage: 'completed',
          progress: 100, created_at: '2026-12-18T02:00:00Z', outputs: []},
        {id: 'conv-zoom-rknn', target: 'rknn', target_name: 'RKNN', status: 'RUNNING', stage: 'converting',
          progress: 35, created_at: '2026-12-18T03:00:00Z', outputs: []},
      ],
    }}));
    await page.route('**/api/v39/projects/*/deploy/jobs/conv-zoom', route => route.fulfill({json: {
      id: 'conv-zoom', project_id: projectId, target: 'onnx', target_name: 'ONNX', status: 'SUCCEEDED',
      stage: 'completed', progress: 100, task_status: 'SUCCEEDED', durable_status: 'SUCCEEDED',
      conversion_status: 'completed', validation_status: 'passed', numeric_status: 'matched',
      publication_status: 'recorded', runtime_verified: true, hardware_verified: false,
      source_name: '版本 V1', resource_name: '隔离转换资源', worker_id: 'worker-zoom',
      created_at: '2026-12-18T02:00:00Z', started_at: '2026-12-18T02:00:10Z', finished_at: '2026-12-18T02:01:00Z',
      source_identity: {source_id: 'source-zoom', sha256: 'a'.repeat(64), algorithm_id: 'algo-zoom', version_id: 'v-zoom'},
      params: {precision: 'fp16'}, requested_params: {precision: 'fp16'}, execution_evidence: {},
      outputs: [], outputs_truncated: false, error: null, message: null, resource_wait_reason: null,
    }}));
    await page.goto(`${origin}/app/#/projects/${projectId}/algorithms`);
    await expect(page.locator('.algorithm-card')).toHaveCount(1);
    await expect(page.locator('.algorithm-card')).toContainText('真实缩放验收算法');
    const geometry = await page.evaluate(() => ({
      dpr: devicePixelRatio, innerWidth, innerHeight,
      overflow: document.documentElement.scrollWidth - innerWidth,
      cards: [...document.querySelectorAll('.algorithm-card')].map(card => {
        const bounds = card.getBoundingClientRect();
        return {left: bounds.left, right: bounds.right, width: bounds.width, top: bounds.top};
      }),
      header: document.querySelector('.app-header')?.getBoundingClientRect().toJSON(),
      action: document.querySelector('.algorithm-library-heading .algorithm-toolbar')?.getBoundingClientRect().toJSON(),
    }));
    expect(geometry.dpr).toBe(zoom);
    expect(Math.abs(geometry.innerWidth - 1280 / zoom)).toBeLessThan(1);
    expect(geometry.overflow).toBeLessThanOrEqual(1);
    expect(geometry.cards).toHaveLength(1);
    expect(geometry.cards[0].left).toBeGreaterThanOrEqual(0);
    expect(geometry.cards[0].right).toBeLessThanOrEqual(geometry.innerWidth + 1);
    expect(geometry.action?.right || 0).toBeLessThanOrEqual(geometry.innerWidth + 1);
    await info.attach('r2-real-zoom-geometry.json', {body: JSON.stringify(geometry, null, 2), contentType: 'application/json'});
    const selectWidths = await page.locator('.algorithm-filter-list .el-select').evaluateAll(els => els.map(el => el.getBoundingClientRect().width));
    expect(selectWidths).toHaveLength(4);
    for (const width of selectWidths) expect(width).toBeGreaterThan(120);
    await expect(page.locator('.algorithm-filter-list .el-select').filter({has: page.getByRole('combobox', {name: '来源', exact: true})})).toContainText('来源');
    await page.getByRole('button', {name: /^(收起菜单|展开菜单)$/}).click();
    await expect.poll(() => page.getByRole('button', {name: /^(收起菜单|展开菜单)$/}).getAttribute('aria-label')).not.toBeNull();
    const collapsedGeometry = await page.evaluate(() => ({
      overflow: document.documentElement.scrollWidth - innerWidth,
      selectWidths: [...document.querySelectorAll('.algorithm-filter-list .el-select')].map(el => el.getBoundingClientRect().width),
    }));
    expect(collapsedGeometry.overflow).toBeLessThanOrEqual(1);
    for (const width of collapsedGeometry.selectWidths) expect(width).toBeGreaterThan(120);
    await page.screenshot({path: info.outputPath(`experience-r2-algorithm-library-${Math.round(zoom * 100)}pct-1280x720.png`), animations: 'disabled'});
    await page.getByRole('link', {name: '真实缩放验收算法', exact: true}).click();
    const detail = page.getByRole('dialog', {name: '真实缩放验收算法', exact: true});
    await expect(detail).toBeVisible();
    const row = detail.locator('.el-table__row').first();
    await expect(row).toBeVisible();
    await row.getByRole('button', {name: '版本操作：V1', exact: true}).click();
    const menu = page.getByRole('menu').last();
    await expect(menu).toBeVisible();
    const menuBounds = await menu.boundingBox();
    const viewport = await page.evaluate(() => ({width: innerWidth, height: innerHeight}));
    expect(menuBounds && menuBounds.x >= 0 && menuBounds.x + menuBounds.width <= viewport.width + 1).toBe(true);
    await row.getByRole('button', {name: '版本操作：V1', exact: true}).click();
    await expect(menu).toBeHidden();
    await row.getByRole('button', {name: '转换', exact: true}).click();
    const history = page.getByRole('dialog', {name: '转换记录', exact: true});
    await expect(history).toBeVisible();
    const newConversion = history.getByRole('button', {name: '新建转换', exact: true});
    const historyBounds = await history.boundingBox();
    const actionBounds = await newConversion.boundingBox();
    expect(historyBounds && actionBounds && actionBounds.x + actionBounds.width <= historyBounds.x + historyBounds.width + 1).toBe(true);
    expect(await newConversion.evaluate(el => getComputedStyle(el.querySelector('span') || el).color)).toBe('rgb(255, 255, 255)');
    const recordRows=history.locator('.el-table__row');
    await expect(recordRows).toHaveCount(2);
    const rowMore=recordRows.first().getByRole('button', {name: '更多操作：conv-zoom', exact: true});
    await rowMore.scrollIntoViewIfNeeded();
    await expect(rowMore).toBeVisible();
    const tableBounds=await history.locator('.el-table').boundingBox();
    const moreBounds=await rowMore.boundingBox();
    expect(moreBounds && tableBounds && moreBounds.x >= tableBounds.x - 1 && moreBounds.x + moreBounds.width <= tableBounds.x + tableBounds.width + 1).toBe(true);
    await rowMore.click();
    const rowMenu=page.getByRole('menu').last();
    await expect(rowMenu).toBeVisible();
    await expect(rowMenu.getByRole('menuitem', {name: '任务日志', exact: true})).toBeVisible();
    await expect(rowMenu.getByRole('menuitem', {name: '查看详情', exact: true})).toHaveCount(0);
    const menuBox=await rowMenu.boundingBox();
    const rowMenuViewport=await page.evaluate(()=>({width:innerWidth,height:innerHeight}));
    expect(menuBox && menuBox.x >= -1 && menuBox.y >= -1 && menuBox.x + menuBox.width <= rowMenuViewport.width + 1
      && menuBox.y + menuBox.height <= rowMenuViewport.height + 1).toBe(true);
    await page.screenshot({path: info.outputPath(`experience-r2-conversion-record-menu-${Math.round(zoom * 100)}pct-1280x720.png`), animations: 'disabled'});
    await page.keyboard.press('Escape');
    await expect(rowMenu).toBeHidden();
    await expect(history).toBeVisible();
    await expect(rowMore).toBeFocused();
    const inlineDetailTrigger=recordRows.first().getByRole('button', {name: '查看转换conv-zoom详情', exact: true});
    await inlineDetailTrigger.scrollIntoViewIfNeeded();
    await expect(inlineDetailTrigger).toBeVisible();
    await expect(inlineDetailTrigger).toBeInViewport();
    await expect(inlineDetailTrigger).toHaveAttribute('aria-expanded', 'false');
    await inlineDetailTrigger.click();
    await expect(page).toHaveURL(/conversion_job=conv-zoom/);
    await expect(page.getByRole('dialog', {name: '转换任务详情', exact: true})).toHaveCount(0);
    await expect(history).toBeVisible();
    const inlineDetail=history.locator('.conversion-detail-panel.embedded');
    await expect(inlineDetail).toHaveCount(1);
    await expect(inlineDetail).toBeVisible();
    const inlineProgress=inlineDetail.getByRole('region', {name: '转换任务进度'});
    await expect(inlineProgress).toBeVisible();
    await expect(inlineProgress).toContainText('100%');
    await expect(inlineDetail).toContainText('任务 conv-zoom');
    const inlineGeometry=await history.evaluate(node=>{
      const dialog=node.getBoundingClientRect();
      const panel=node.querySelector('.conversion-detail-panel.embedded')?.getBoundingClientRect();
      const body=node.querySelector('.el-dialog__body');
      return {
        dialog:{left:dialog.left,right:dialog.right,top:dialog.top,bottom:dialog.bottom},
        panel:panel?{left:panel.left,right:panel.right,top:panel.top,bottom:panel.bottom}:null,
        bodyOverflow:body?body.scrollWidth-body.clientWidth:0,
        documentOverflow:document.documentElement.scrollWidth-innerWidth,
      };
    });
    expect(inlineGeometry.panel, 'inline conversion detail geometry').not.toBeNull();
    expect(inlineGeometry.panel.left).toBeGreaterThanOrEqual(inlineGeometry.dialog.left-1);
    expect(inlineGeometry.panel.right).toBeLessThanOrEqual(inlineGeometry.dialog.right+1);
    expect(inlineGeometry.bodyOverflow).toBeLessThanOrEqual(1);
    expect(inlineGeometry.documentOverflow).toBeLessThanOrEqual(1);
    await expect(newConversion).toBeVisible();
    await expect(inlineDetailTrigger).toHaveAttribute('aria-expanded', 'true');
    await expect(inlineDetailTrigger).toHaveText('收起');
    await inlineDetailTrigger.focus();
    await page.keyboard.press('Enter');
    await expect(page).not.toHaveURL(/conversion_job=conv-zoom/);
    await expect(inlineDetail).toHaveCount(0);
    await expect(inlineDetailTrigger).toHaveAttribute('aria-expanded', 'false');
    await expect(inlineDetailTrigger).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(/conversion_job=conv-zoom/);
    await expect(inlineDetail).toBeVisible();
    await inlineDetailTrigger.click();
    await expect(page).not.toHaveURL(/conversion_job=conv-zoom/);
    await expect(inlineDetail).toHaveCount(0);
    await expect(history).toBeVisible();
    await expect(newConversion).toBeVisible();
    await page.screenshot({path: info.outputPath(`experience-r2-conversion-records-${Math.round(zoom * 100)}pct-1280x720.png`), animations: 'disabled'});
  } finally {
    await context?.close();
  }
}

for (const zoom of [1.25, 1.5]) {
  test(`R2 algorithm library remains single-column at real Chrome ${zoom * 100} percent zoom`, async ({request}, info) => {
    await checkZoom(request, info, zoom);
  });
}

async function checkAiCreateZoom(request, info, zoom) {
  test.setTimeout(180_000);
  const created = await request.post('/api/projects', {data: {name: `体验整改 R2 真实缩放 AI 创建 ${zoom}`,
    labels: [{code: 'fire', display_name: '明火'}, {code: 'smoke', display_name: '烟雾'}]}});
  expect(created.ok(), await created.text()).toBe(true);
  const projectId = (await created.json()).id;
  const origin = new URL((await request.get('/api/health')).url()).origin;
  const modelName = `体验验收视觉模型 ${zoom}`;
  const model = await request.post('/api/v35/model-configs', {data: {name: modelName,
    provider_type: 'local_openai', provider_adapter: 'local_openai', model_kind: 'vlm',
    base_url: 'http://fixture.invalid', model_name: 'vision-r2', enabled: true}});
  expect(model.ok(), await model.text()).toBe(true);
  const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+nmZcAAAAASUVORK5CYII=', 'base64');
  for (const name of ['zoom-a.png', 'zoom-b.png']) {
    const uploaded = await request.post(`/api/projects/${projectId}/images`, {multipart: {
      dataset_id: 'default', files: {name, mimeType: 'image/png', buffer: png},
    }});
    expect(uploaded.ok(), await uploaded.text()).toBe(true);
  }
  const directory = mkdtempSync(join(tmpdir(), 'r2-real-chrome-ai-zoom-'));
  let context;
  try {
    context = await chromium.launchPersistentContext(join(directory, 'profile'), {channel: 'chrome', viewport: {width: 1280, height: 720}});
    const page = context.pages()[0];
    const settings = await context.newPage();
    await settings.goto('chrome://settings/appearance', {waitUntil: 'domcontentloaded'});
    await settings.evaluate(value => chrome.settingsPrivate.setDefaultZoom(value), zoom);
    await expect.poll(() => page.evaluate(() => devicePixelRatio)).toBe(zoom);
    await expect.poll(async () => Math.abs(await page.evaluate(() => innerWidth) - 1280 / zoom)).toBeLessThan(1);
    await page.goto(`${origin}/app/#/projects/${projectId}/ai/create`);
    const dialog = page.getByRole('dialog', {name: '创建 AI 自动标注任务', exact: true});
    await expect(dialog).toBeVisible({timeout: 30000});
    const scope = page.getByRole('region', {name: '待标注素材范围'});
    await expect(scope.getByText('zoom-a.png', {exact: true})).toBeVisible({timeout: 30000});
    const row = scope.locator('article').filter({hasText: 'zoom-a.png'});
    await row.locator('.el-checkbox').click();
    await expect(row.getByRole('checkbox', {name: 'zoom-a.png', exact: true})).toBeChecked();
    let next = dialog.getByRole('button', {name: '下一步', exact: true});
    await expect(next).toBeInViewport();
    await expect(dialog.getByRole('button', {name: '取消', exact: true})).toBeInViewport();
    await page.screenshot({path: info.outputPath(`experience-r2-ai-create-step1-${Math.round(zoom * 100)}pct-1280x720.png`), animations: 'disabled'});
    await next.focus();
    await page.keyboard.press('Tab');
    await expect(dialog.getByRole('button', {name: '取消', exact: true})).toBeFocused();
    await page.keyboard.press('Shift+Tab');
    await expect(next).toBeFocused();
    await page.keyboard.press('Enter');
    const modelCard = page.getByRole('radio', {name: modelName, exact: true});
    await expect(modelCard).toBeVisible({timeout: 30000});
    await modelCard.click();
    await page.getByRole('button', {name: '明火 fire', exact: true}).click();
    await page.getByRole('button', {name: '烟雾 smoke', exact: true}).click();
    await expect(page.getByRole('region', {name: '审核标签'})).toContainText('已选 2 / 100');
    await page.getByText('提示词和业务要求', {exact: true}).click();
    await expect(page.getByRole('button', {name: '恢复默认提示词', exact: true})).toBeVisible();
    await page.getByRole('textbox', {name: '搜索标签', exact: true}).scrollIntoViewIfNeeded();
    next = dialog.getByRole('button', {name: '下一步', exact: true});
    await expect(next).toBeInViewport();
    await expect(dialog.getByRole('button', {name: '上一步', exact: true})).toBeInViewport();
    await expect(dialog.getByRole('button', {name: '取消', exact: true})).toBeInViewport();
    const longDetail=await page.evaluate(()=>{
      const rect=document.querySelector('.ai-create-dialog')?.getBoundingClientRect();
      const footer=document.querySelector('.ai-create-dialog .create-footer')?.getBoundingClientRect();
      const scroller=document.querySelector('.ai-create-dialog .create-scroll');
      return {scrollHeight:scroller?.scrollHeight??0,clientHeight:scroller?.clientHeight??0,
        dialogBottom:rect?.bottom??Infinity,footerBottom:footer?.bottom??Infinity,viewportHeight:innerHeight};
    });
    expect(longDetail.scrollHeight).toBeGreaterThan(longDetail.clientHeight+1);
    expect(longDetail.dialogBottom).toBeLessThanOrEqual(longDetail.viewportHeight+1);
    expect(longDetail.footerBottom).toBeLessThanOrEqual(longDetail.viewportHeight+1);
    const aiGeometry=await dialog.evaluate(node=>{
      const rect=element=>{const box=element.getBoundingClientRect();return {left:box.left,right:box.right,top:box.top,bottom:box.bottom,width:box.width,height:box.height}};
      const body=node.querySelector('.el-dialog__body');
      const scroller=node.querySelector('.create-scroll');
      const header=node.querySelector('.el-dialog__header');
      const close=node.querySelector('.el-dialog__headerbtn');
      return {
        viewport:{width:innerWidth,height:innerHeight,dpr:devicePixelRatio},
        document:{clientWidth:document.documentElement.clientWidth,scrollWidth:document.documentElement.scrollWidth},
        dialog:{...rect(node),clientWidth:node.clientWidth,scrollWidth:node.scrollWidth},
        header:rect(header),close:rect(close),
        body:{...rect(body),overflowY:getComputedStyle(body).overflowY},
        scroller:{...rect(scroller),overflowY:getComputedStyle(scroller).overflowY,overflowX:getComputedStyle(scroller).overflowX,
          scrollTop:scroller.scrollTop,scrollHeight:scroller.scrollHeight,clientHeight:scroller.clientHeight,scrollWidth:scroller.scrollWidth,clientWidth:scroller.clientWidth},
      };
    });
    expect(Math.abs(aiGeometry.viewport.dpr-zoom)).toBeLessThan(0.001);
    expect(Math.abs(aiGeometry.viewport.width-1280/zoom)).toBeLessThan(1);
    expect(aiGeometry.document.scrollWidth).toBeLessThanOrEqual(aiGeometry.document.clientWidth+1);
    expect(aiGeometry.dialog.scrollWidth).toBeLessThanOrEqual(aiGeometry.dialog.clientWidth+1);
    expect(aiGeometry.dialog.left).toBeGreaterThanOrEqual(-1);
    expect(aiGeometry.dialog.right).toBeLessThanOrEqual(aiGeometry.viewport.width+1);
    expect(aiGeometry.dialog.top).toBeGreaterThanOrEqual(-1);
    expect(aiGeometry.dialog.bottom).toBeLessThanOrEqual(aiGeometry.viewport.height+1);
    expect(aiGeometry.header.top).toBeGreaterThanOrEqual(0);
    expect(aiGeometry.header.bottom).toBeLessThanOrEqual(aiGeometry.viewport.height+1);
    expect(aiGeometry.close.right).toBeLessThanOrEqual(aiGeometry.viewport.width+1);
    expect(aiGeometry.close.bottom).toBeLessThanOrEqual(aiGeometry.viewport.height+1);
    expect(aiGeometry.body.overflowY).toBe('hidden');
    expect(['auto','scroll']).toContain(aiGeometry.scroller.overflowY);
    expect(aiGeometry.scroller.scrollWidth).toBeLessThanOrEqual(aiGeometry.scroller.clientWidth+1);
    expect(aiGeometry.scroller.scrollHeight).toBeGreaterThan(aiGeometry.scroller.clientHeight+1);
    await expect(dialog.locator('.el-dialog__headerbtn')).toBeInViewport();
    writeFileSync(info.outputPath(`ai-create-step2-${Math.round(zoom*100)}pct-zoom-geometry.json`),JSON.stringify(aiGeometry,null,2));
    await page.screenshot({path: info.outputPath(`experience-r2-final-ai-create-long-detail-${Math.round(zoom * 100)}pct-1280x720.png`), animations: 'disabled'});
    await page.screenshot({path: info.outputPath(`experience-r2-ai-create-step2-${Math.round(zoom * 100)}pct-1280x720.png`), animations: 'disabled'});
    await next.focus();
    await page.keyboard.press('Enter');
    await expect(dialog.getByRole('button', {name: '确认创建任务', exact: true})).toBeVisible({timeout: 30000});
    await expect(dialog.getByRole('button', {name: '确认创建任务', exact: true})).toBeInViewport();
    await expect(dialog.getByRole('button', {name: '上一步', exact: true})).toBeInViewport();
    await expect(dialog.getByRole('button', {name: '取消', exact: true})).toBeInViewport();
    await expect(dialog.locator('.create-footer-scope')).toHaveText('已选范围：已核对 1 张');
    await expect(dialog.locator('.create-summary')).not.toContainText('已选素材');
    await page.screenshot({path: info.outputPath(`experience-r2-ai-create-step3-${Math.round(zoom * 100)}pct-1280x720.png`), animations: 'disabled'});
  } finally {
    await context?.close();
  }
}

for (const zoom of [1.25, 1.5]) {
  test(`R2 AI create footer stays visible across steps at real Chrome ${zoom * 100} percent zoom`, async ({request}, info) => {
    await checkAiCreateZoom(request, info, zoom);
  });
}

function zoomImage(color) {
  return execFileSync('python', ['-c', String.raw`
import sys
from PIL import Image
Image.new('RGB', (160, 112), sys.argv[1]).save(sys.stdout.buffer, format='PNG')
`, color]);
}

async function checkTrainingReportZoom(request, info, zoom) {
  test.setTimeout(180_000);
  const created = await request.post('/api/projects', {data: {name: `体验整改 R2 真实缩放训练报告 ${zoom}`}});
  expect(created.ok(), await created.text()).toBe(true);
  const projectId = (await created.json()).id;
  const origin = new URL((await request.get('/api/health')).url()).origin;
  const jobId = 'r2-zoom-job';
  const parentId = 'v-r2-zoom-parent-record-20261220-long-source-field-0001';
  const topBaseId = 'v-r2-zoom-top-base-record-20261220-long-source-field-0002';
  const lineageBaseId = 'v-r2-zoom-training-lineage-base-20261220-long-source-field-0003';
  const reportResponse = {
    ok: true, project_id: projectId, job_id: jobId, algorithm_id: 'algo-r2', version_id: 'v-r2-zoom-3',
    state: 'AVAILABLE', source: 'DURABLE_FINALIZED', message: '训练已完成，实际指标来自归档模型验证。',
    timing: {timing_status: 'verified', first_started_at: '2026-12-17T03:00:00Z', wall_finished_at: '2026-12-17T04:30:00Z',
      wall_elapsed_seconds: 5400, active_training_seconds: 3600, active_training_seconds_complete: true,
      attempt_started_at: '2026-12-17T03:20:00Z', attempt_elapsed_seconds: 4200},
    configuration: {epochs: 50, imgsz: 640, batch: 16}, actual_parameters: {epochs: 50, imgsz: 640, batch: 16},
    result: {status: 'succeeded', completion_reason: 'completed', requested_epochs: 50, final_epoch: 50,
      best_epoch: 42, training_outcome: 'completed', started_at: '2026-12-17T03:20:00Z',
      finished_at: '2026-12-17T04:30:00Z', elapsed_seconds: 4200, snapshot_id: 'snap-r2-zoom-demo',
      dataset_revision_id: 'dataset-r2-zoom-demo'},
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
    fixed_zip_split: {state: 'VERIFIED', input_freeze_id: 'freeze-r2-zoom-demo', counts: {train: 120, validation: 25, test: 25}, sources: {}},
    history: [
      {epoch: 1, precision: 0.8, recall: 0.79, map50: 0.82, map50_95: 0.62, val_box_loss: 0.22, duration_seconds: 36},
      {epoch: 42, precision: 0.941, recall: 0.928, map50: 0.947, map50_95: 0.742, val_box_loss: 0.08, duration_seconds: 35},
      {epoch: 50, precision: 0.934, recall: 0.921, map50: 0.938, map50_95: 0.731, val_box_loss: 0.09, duration_seconds: 35},
    ],
    history_offset: 0, history_limit: 100, history_total: 3, history_has_next: false,
    evaluation_summary: {status: 'succeeded', image_count: 25, ground_truth_box_count: 48, prediction_box_count: 45, error_sample_count: 4},
  };
  const versionDetail = {
    ok: true, project_id: projectId, algorithm_id: 'algo-r2',
    version: {id: 'v-r2-zoom-3', algorithm_id: 'algo-r2', version_name: 'V3', version_no: 'V3', framework: 'ultralytics',
      training_status: 'succeeded', training_job_id: jobId, source_type: 'TRAINING',
      created_at: '2026-12-17T04:35:00Z', finished_at: '2026-12-17T04:30:00Z',
      model_file: {file_name: 'best.pt', size_bytes: 1234567, sha256: 'b'.repeat(64)},
      metrics: {map50: 0.947, map50_95: 0.742}, val_metrics: {precision: 0.941, recall: 0.928, map50: 0.947, map50_95: 0.742},
      test_metrics: {precision: 0.912, recall: 0.904, map50: 0.921, map50_95: 0.708},
      training_parameters: {epochs: 50, batch: 16, imgsz: 640},
      parent_version_id: parentId, base_version_id: topBaseId,
      training_lineage: {base: {version_id: lineageBaseId, version_name: '历史训练基座候选版本来源记录-长名称-0003',
        model: 'yolo11n.pt', selection_reason: '来自训练溯源记录的训练基座选择原因'},
        execution: {mode: 'train', requested_device: 'cpu', actual_device: 'cpu'},
        parameters: {requested: {epochs: 50}, actual: {epochs: 50}},
        artifacts: [{file_name: 'best.pt', sha256: 'b'.repeat(64), size_bytes: 1234567, artifact_kind: 'original'}]}},
    artifacts: {items: [{artifact_id: 'art-r2-zoom-1', artifact_kind: 'original', file_name: 'best.pt',
      storage_status: 'uploaded', sha256: 'b'.repeat(64), size_bytes: 1234567}], total: 1, truncated: false},
  };
  const directory = mkdtempSync(join(tmpdir(), 'r2-real-chrome-report-zoom-'));
  let context;
  try {
    context = await chromium.launchPersistentContext(join(directory, 'profile'), {channel: 'chrome', viewport: {width: 1280, height: 720}});
    const page = context.pages()[0];
    const settings = await context.newPage();
    await settings.goto('chrome://settings/appearance', {waitUntil: 'domcontentloaded'});
    await settings.evaluate(value => chrome.settingsPrivate.setDefaultZoom(value), zoom);
    await expect.poll(() => page.evaluate(() => devicePixelRatio)).toBe(zoom);
    await expect.poll(async () => Math.abs(await page.evaluate(() => innerWidth) - 1280 / zoom)).toBeLessThan(1);
    await page.route('**/api/v44/projects/*/jobs/r2-zoom-job/report?*', route => route.fulfill({json: reportResponse}));
    await page.route('**/api/v12/projects/*/algorithms/algo-r2?*', route => route.fulfill({json: versionDetail}));
    const sidebar = page.locator('aside[aria-label="应用侧栏"]');
    if (zoom === 1.5) {
      await page.goto(`${origin}/app/#/projects/${projectId}/training/tasks`);
      await expect(sidebar).toBeVisible();
      await expect(page.getByRole('heading', {name: '训练任务', exact: true})).toBeVisible();
      await page.getByRole('button', {name: '收起菜单', exact: true}).click();
      await expect(sidebar).toHaveClass(/rail-collapsed/);
    }
    await page.goto(`${origin}/app/#/projects/${projectId}/training/reports/${jobId}`);
    const dialog = page.locator('.el-dialog.training-report-dialog');
    await expect(dialog).toBeVisible({timeout: 30_000});
    await expect(sidebar).toBeVisible();
    await expect(sidebar).toHaveClass(zoom === 1.5 ? /rail-collapsed/ : /^(?!.*rail-collapsed).*$/);
    const report = dialog.getByRole('region', {name: '训练报告', exact: true});
    await expect(report).toBeVisible({timeout: 30_000});
    await report.getByRole('button', {name: '训练溯源', exact: true}).click();
    const tracePanel = report.getByRole('region', {name: '训练溯源', exact: true});
    const relation = tracePanel.getByRole('region', {name: '版本关系', exact: true});
    const lineage = tracePanel.getByRole('region', {name: '版本血缘', exact: true});
    await expect(relation).toBeVisible();
    await expect(lineage).toBeVisible();
    await expect(tracePanel).toContainText('版本关系来自版本记录，训练基座来自训练溯源');
    await expect(relation).toContainText(parentId);
    await expect(relation).toContainText(topBaseId);
    await expect(lineage).toContainText(lineageBaseId);
    await expect(tracePanel.getByRole('button', {name: '复制记录基础版本 ID', exact: true})).toBeVisible();
    await expect(tracePanel.getByRole('button', {name: '复制训练基座版本 ID', exact: true})).toBeVisible();
    const geometry = await dialog.evaluate(node => {
      const rect = element => {
        const bounds = element.getBoundingClientRect();
        return {left: bounds.left, right: bounds.right, top: bounds.top, bottom: bounds.bottom, width: bounds.width, height: bounds.height};
      };
      const scroll = node.querySelector('.report-scroll');
      const body = node.querySelector('.el-dialog__body');
      return {
        viewport: {width: innerWidth, height: innerHeight, dpr: devicePixelRatio},
        document: {clientWidth: document.documentElement.clientWidth, scrollWidth: document.documentElement.scrollWidth},
        dialog: {...rect(node), clientWidth: node.clientWidth, scrollWidth: node.scrollWidth},
        header: rect(node.querySelector('.el-dialog__header')),
        close: rect(node.querySelector('.el-dialog__headerbtn')),
        body: {...rect(body), overflowY: getComputedStyle(body).overflowY, scrollTop: body.scrollTop, scrollHeight: body.scrollHeight, clientHeight: body.clientHeight},
        scroll: {...rect(scroll), overflowY: getComputedStyle(scroll).overflowY, overflowX: getComputedStyle(scroll).overflowX,
          scrollTop: scroll.scrollTop, scrollHeight: scroll.scrollHeight, clientHeight: scroll.clientHeight,
          scrollWidth: scroll.scrollWidth, clientWidth: scroll.clientWidth},
      };
    });
    writeFileSync(info.outputPath(`training-report-trace-${Math.round(zoom * 100)}pct-zoom-geometry.json`), JSON.stringify(geometry, null, 2));
    expect(Math.abs(geometry.viewport.dpr - zoom)).toBeLessThan(0.001);
    expect(Math.abs(geometry.viewport.width - 1280 / zoom)).toBeLessThan(1);
    expect(geometry.document.scrollWidth).toBeLessThanOrEqual(geometry.document.clientWidth + 1);
    expect(geometry.dialog.scrollWidth).toBeLessThanOrEqual(geometry.dialog.clientWidth + 1);
    expect(geometry.dialog.left).toBeGreaterThanOrEqual(-1);
    expect(geometry.dialog.right).toBeLessThanOrEqual(geometry.viewport.width + 1);
    expect(geometry.dialog.top).toBeGreaterThanOrEqual(-1);
    expect(geometry.dialog.bottom).toBeLessThanOrEqual(geometry.viewport.height + 1);
    expect(geometry.close.left).toBeGreaterThanOrEqual(0);
    expect(geometry.close.right).toBeLessThanOrEqual(geometry.viewport.width + 1);
    expect(geometry.close.top).toBeGreaterThanOrEqual(0);
    expect(geometry.close.bottom).toBeLessThanOrEqual(geometry.viewport.height + 1);
    expect(geometry.header.top).toBeGreaterThanOrEqual(0);
    expect(geometry.header.bottom).toBeLessThanOrEqual(geometry.viewport.height + 1);
    expect(geometry.scroll.scrollWidth).toBeLessThanOrEqual(geometry.scroll.clientWidth + 1);
    expect(geometry.scroll.scrollHeight).toBeGreaterThan(geometry.scroll.clientHeight + 1);
    expect(['auto', 'scroll']).toContain(geometry.scroll.overflowY);
    expect(geometry.body.overflowY).toBe('hidden');
    await expect(dialog.locator('.el-dialog__headerbtn')).toBeInViewport();
    await expect(dialog.getByRole('button', {name: '重新读取', exact: true})).toBeInViewport();
    const scroll = report.locator('.report-scroll');
    const scrollBox = await scroll.boundingBox();
    expect(scrollBox).not.toBeNull();
    await page.mouse.move(scrollBox.x + scrollBox.width / 2, scrollBox.y + scrollBox.height / 2);
    await page.mouse.wheel(0, 220);
    await expect.poll(() => scroll.evaluate(element => element.scrollTop)).toBeGreaterThan(0);
    const afterWheel = await page.evaluate(() => ({bodyScrollTop: document.querySelector('.training-report-dialog .el-dialog__body').scrollTop,
      windowScrollY: window.scrollY}));
    expect(afterWheel.bodyScrollTop).toBe(0);
    expect(afterWheel.windowScrollY).toBe(0);
    const relationBox = await relation.boundingBox();
    const scrollBoxNow = await scroll.boundingBox();
    expect(relationBox).not.toBeNull();
    expect(scrollBoxNow).not.toBeNull();
    await scroll.evaluate((element, delta) => { element.scrollTop += delta; }, relationBox.y - scrollBoxNow.y - 8);
    await expect.poll(() => scroll.evaluate(element => element.scrollTop)).toBeGreaterThan(0);
    await expect(relation).toBeInViewport();
    await expect(lineage.getByText('训练基座版本 ID', {exact: true})).toBeInViewport();
    const afterAlign = await page.evaluate(() => {
      const scrollNode = document.querySelector('.training-report-dialog .report-scroll');
      const relationNode = scrollNode.querySelector('[aria-label="版本关系"]');
      const lineageNode = scrollNode.querySelector('[aria-label="版本血缘"]');
      const rect = element => {
        const bounds = element.getBoundingClientRect();
        return {left: bounds.left, right: bounds.right, top: bounds.top, bottom: bounds.bottom, width: bounds.width, height: bounds.height};
      };
      return {scrollTop: scrollNode.scrollTop, viewport: {width: innerWidth, height: innerHeight},
        scroll: rect(scrollNode), relation: rect(relationNode), lineage: rect(lineageNode)};
    });
    writeFileSync(info.outputPath(`training-report-trace-${Math.round(zoom * 100)}pct-zoom-geometry.json`), JSON.stringify({geometry, afterWheel, afterAlign}, null, 2));
    await page.screenshot({path: info.outputPath(`experience-r2-training-report-trace-${Math.round(zoom * 100)}pct-1280x720.png`), animations: 'disabled'});
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
  } finally {
    await context?.close();
  }
}

for (const zoom of [1.25, 1.5]) {
  test(`R2 training report trace stays readable at real Chrome ${zoom * 100} percent zoom`, async ({request}, info) => {
    await checkTrainingReportZoom(request, info, zoom);
  });
}

async function checkMaterialDetailZoom(request, info, zoom) {
  test.setTimeout(180_000);
  const created = await request.post('/api/projects', {data: {name: `体验整改 R2 真实缩放素材详情 ${zoom}`, labels: []}});
  expect(created.ok(), await created.text()).toBe(true);
  const projectId = (await created.json()).id;
  const origin = new URL((await request.get('/api/health')).url()).origin;
  const filename = `交通现场_多角度采样_真实缩放素材详情长文件名_20261220_${Math.round(zoom * 100)}pct_original.jpg`;
  const uploaded = await request.post(`/api/projects/${projectId}/images`, {multipart: {
    dataset_id: 'default', files: {name: filename, mimeType: 'image/png', buffer: zoomImage('#5079bc')},
  }});
  expect(uploaded.ok(), await uploaded.text()).toBe(true);
  const directory = mkdtempSync(join(tmpdir(), 'r2-real-chrome-material-zoom-'));
  let context;
  try {
    context = await chromium.launchPersistentContext(join(directory, 'profile'), {channel: 'chrome', viewport: {width: 1280, height: 720}});
    const page = context.pages()[0];
    const settings = await context.newPage();
    await settings.goto('chrome://settings/appearance', {waitUntil: 'domcontentloaded'});
    await settings.evaluate(value => chrome.settingsPrivate.setDefaultZoom(value), zoom);
    await expect.poll(() => page.evaluate(() => devicePixelRatio)).toBe(zoom);
    await expect.poll(async () => Math.abs(await page.evaluate(() => innerWidth) - 1280 / zoom)).toBeLessThan(1);
    await page.goto(`${origin}/app/#/projects/${projectId}/materials`);
    const sidebar = page.locator('aside[aria-label="应用侧栏"]');
    await expect(sidebar).toBeVisible();
    if (zoom === 1.5) {
      await page.getByRole('button', {name: '收起菜单', exact: true}).click();
      await expect(sidebar).toHaveClass(/rail-collapsed/);
    } else {
      await expect(sidebar).not.toHaveClass(/rail-collapsed/);
    }
    const card = page.locator('.material-card');
    await expect(card).toHaveCount(1);
    await expect(card).toContainText('交通现场_多角度采样_真实缩放素材详情长文件名');
    const screenPositions = async label => page.evaluate(label => {
      const rect = element => {
        if (!element) return null;
        const bounds = element.getBoundingClientRect();
        return {left: bounds.left, right: bounds.right, top: bounds.top, bottom: bounds.bottom, width: bounds.width, height: bounds.height};
      };
      const dialog = document.querySelector('.material-detail-dialog');
      const body = dialog?.querySelector('.el-dialog__body');
      const footer = dialog?.querySelector('.el-dialog__footer');
      const overlay = dialog?.closest('.el-overlay-dialog');
      const viewport = window.visualViewport;
      return {
        label,
        scrollX,
        scrollY,
        document: {scrollTop: document.documentElement.scrollTop, scrollHeight: document.documentElement.scrollHeight, clientHeight: document.documentElement.clientHeight},
        visualViewport: viewport ? {offsetTop: viewport.offsetTop, pageTop: viewport.pageTop, height: viewport.height, scale: viewport.scale} : null,
        background: {
          main: rect(document.querySelector('main')),
          materialLibrary: rect(document.querySelector('.material-library')),
          card: rect(document.querySelector('.material-card')),
        },
        overlay: rect(overlay),
        dialog: rect(dialog),
        title: rect(dialog?.querySelector('.detail-dialog-title h2')),
        body: body ? {...rect(body), scrollTop: body.scrollTop, scrollHeight: body.scrollHeight, clientHeight: body.clientHeight} : null,
        footer: rect(footer),
        footerButtons: footer ? [...footer.querySelectorAll('button')].map(button => ({text: button.innerText.trim(), ...rect(button)})) : [],
      };
    }, label);
    const positions = [await screenPositions('page-ready')];
    await card.hover();
    positions.push(await screenPositions('after-hover'));
    const previewButton = card.getByRole('button', {name: `预览 ${filename}`, exact: true});
    await previewButton.click();
    const detail = page.getByRole('dialog', {name: filename, exact: true});
    await expect(detail).toBeVisible({timeout: 30_000});
    // At Chrome 150% the real viewport screenshot is offset when the background
    // page is scrolled (observed at the hover/click actions above). The dialog
    // is fixed and its layout is unchanged; reset only the evidence backdrop.
    await page.evaluate(() => window.scrollTo(0, 0));
    await expect.poll(() => page.evaluate(() => scrollY)).toBe(0);
    positions.push(await screenPositions('opened'));
    await detail.getByRole('tab', {name: '素材信息', exact: true}).click();
    const panel = detail.getByRole('tabpanel', {name: '素材信息', exact: true});
    await expect(panel).toContainText('原始素材');
    positions.push(await screenPositions('material-info'));
    const technical = panel.locator('.detail-technical').first();
    await technical.locator('summary').filter({hasText: '技术详情'}).click();
    await expect(technical).toContainText('数据集 ID');
    positions.push(await screenPositions('technical-open'));
    const datasetCopy = panel.getByRole('button', {name: '复制数据集 ID', exact: true});
    await expect(datasetCopy).toBeVisible();
    await datasetCopy.evaluate(target => {
      const scroller = target.closest('.el-dialog__body');
      const targetRect = target.getBoundingClientRect();
      const scrollerRect = scroller.getBoundingClientRect();
      scroller.scrollTop += targetRect.top - scrollerRect.top - Math.floor((scroller.clientHeight - targetRect.height) / 2);
    });
    positions.push(await screenPositions('copy-visible'));
    writeFileSync(info.outputPath(`material-detail-${Math.round(zoom * 100)}pct-positions.json`), JSON.stringify(positions, null, 2));
    for(const label of ['opened','material-info','technical-open','copy-visible']){
      const position=positions.find(item=>item.label===label);
      expect(position.scrollY,`${label} background window scrollY`).toBe(0);
      expect(position.document.scrollTop,`${label} document scrollTop`).toBe(0);
      expect(position.visualViewport.pageTop,`${label} visual viewport pageTop`).toBe(0);
      expect(position.dialog.top,`${label} dialog top`).toBeGreaterThanOrEqual(-1);
      expect(position.dialog.bottom,`${label} dialog bottom`).toBeLessThanOrEqual(position.visualViewport.height+1);
      expect(position.title.top,`${label} title top`).toBeGreaterThanOrEqual(0);
      expect(position.title.bottom,`${label} title bottom`).toBeLessThanOrEqual(position.visualViewport.height+1);
      expect(position.footer.top,`${label} footer top`).toBeGreaterThanOrEqual(0);
      expect(position.footer.bottom,`${label} footer bottom`).toBeLessThanOrEqual(position.visualViewport.height+1);
    }
    await expect(datasetCopy).toBeInViewport();
    await expect(detail.getByRole('button', {name: '关闭', exact: true})).toBeInViewport();
    await expect(detail.getByRole('button', {name: '标注', exact: true})).toBeInViewport();
    await expect(detail.getByRole('button', {name: '删除该素材', exact: true})).toBeInViewport();
    const dialog = page.locator('.el-dialog.material-detail-dialog');
    const geometry = await dialog.evaluate(node => {
      const rect = element => {
        const bounds = element.getBoundingClientRect();
        return {left: bounds.left, right: bounds.right, top: bounds.top, bottom: bounds.bottom, width: bounds.width, height: bounds.height};
      };
      const body = node.querySelector('.el-dialog__body');
      const sidebarNode = node.querySelector('.detail-sidebar');
      const panelNode = node.querySelector('.detail-tab-panel[role="tabpanel"]');
      const footer = node.querySelector('.el-dialog__footer');
      return {
        viewport: {width: innerWidth, height: innerHeight, dpr: devicePixelRatio},
        document: {clientWidth: document.documentElement.clientWidth, scrollWidth: document.documentElement.scrollWidth},
        dialog: {...rect(node), clientWidth: node.clientWidth, scrollWidth: node.scrollWidth},
        title: rect(node.querySelector('.detail-dialog-title h2')),
        close: rect(node.querySelector('.el-dialog__headerbtn')),
        footer: rect(footer),
        body: {...rect(body), overflowY: getComputedStyle(body).overflowY, scrollTop: body.scrollTop, scrollHeight: body.scrollHeight, clientHeight: body.clientHeight, scrollWidth: body.scrollWidth, clientWidth: body.clientWidth},
        sidebar: {...rect(sidebarNode), overflowY: getComputedStyle(sidebarNode).overflowY, overflowX: getComputedStyle(sidebarNode).overflowX,
          scrollTop: sidebarNode.scrollTop, scrollHeight: sidebarNode.scrollHeight, clientHeight: sidebarNode.clientHeight, scrollWidth: sidebarNode.scrollWidth, clientWidth: sidebarNode.clientWidth},
        panel: {...rect(panelNode), scrollWidth: panelNode.scrollWidth, clientWidth: panelNode.clientWidth},
        buttons: [...footer.querySelectorAll('button')].map(button => ({text: button.innerText.trim(), ...rect(button)})),
      };
    });
    expect(Math.abs(geometry.viewport.dpr - zoom)).toBeLessThan(0.001);
    expect(Math.abs(geometry.viewport.width - 1280 / zoom)).toBeLessThan(1);
    expect(geometry.document.scrollWidth).toBeLessThanOrEqual(geometry.document.clientWidth + 1);
    expect(geometry.dialog.clientWidth).toBeLessThanOrEqual(geometry.document.clientWidth + 1);
    expect(geometry.dialog.scrollWidth).toBeLessThanOrEqual(geometry.dialog.clientWidth + 1);
    expect(geometry.body.scrollWidth).toBeLessThanOrEqual(geometry.body.clientWidth + 1);
    expect(geometry.sidebar.scrollWidth).toBeLessThanOrEqual(geometry.sidebar.clientWidth + 1);
    expect(geometry.panel.scrollWidth).toBeLessThanOrEqual(geometry.panel.clientWidth + 1);
    expect(geometry.body.overflowY).toBe('auto');
    expect(geometry.body.scrollHeight).toBeGreaterThan(geometry.body.clientHeight + 1);
    expect(geometry.body.scrollTop).toBeGreaterThan(0);
    expect(geometry.sidebar.overflowY).toBe('visible');
    expect(geometry.sidebar.scrollTop).toBe(0);
    expect(geometry.sidebar.scrollHeight).toBeLessThanOrEqual(geometry.sidebar.clientHeight + 1);
    expect(geometry.dialog.left).toBeGreaterThanOrEqual(-1);
    expect(geometry.dialog.right).toBeLessThanOrEqual(geometry.viewport.width + 1);
    expect(geometry.dialog.top).toBeGreaterThanOrEqual(-1);
    expect(geometry.dialog.bottom).toBeLessThanOrEqual(geometry.viewport.height + 1);
    expect(geometry.close.left).toBeGreaterThanOrEqual(0);
    expect(geometry.close.right).toBeLessThanOrEqual(geometry.viewport.width + 1);
    expect(geometry.close.top).toBeGreaterThanOrEqual(0);
    expect(geometry.close.bottom).toBeLessThanOrEqual(geometry.viewport.height + 1);
    for (const label of ['删除该素材', '关闭', '标注']) {
      const button = geometry.buttons.find(candidate => candidate.text === label);
      expect(button, `${label} must remain in the footer`).toBeTruthy();
      expect(button.left).toBeGreaterThanOrEqual(0);
      expect(button.right).toBeLessThanOrEqual(geometry.viewport.width + 1);
      expect(button.top).toBeGreaterThanOrEqual(0);
      expect(button.bottom).toBeLessThanOrEqual(geometry.viewport.height + 1);
    }
    await expect(dialog.locator('.el-dialog__headerbtn')).toBeInViewport();
    writeFileSync(info.outputPath(`material-detail-technical-${Math.round(zoom * 100)}pct-zoom-geometry.json`), JSON.stringify(geometry, null, 2));
    await page.screenshot({path: info.outputPath(`experience-r2-material-detail-technical-${Math.round(zoom * 100)}pct-1280x720.png`), animations: 'disabled'});
    expect(await page.evaluate(() => scrollY)).toBe(0);
    await page.keyboard.press('Escape');
    await expect(detail).toBeHidden();
    await expect(previewButton).toBeFocused();
  } finally {
    await context?.close();
  }
}

for (const zoom of [1.25, 1.5]) {
  test(`R2 material detail technical information stays readable at real Chrome ${zoom * 100} percent zoom`, async ({request}, info) => {
    await checkMaterialDetailZoom(request, info, zoom);
  });
}

async function checkSmartAuditZoom(request, info, zoom) {
  test.setTimeout(120_000);
  const created=await request.post('/api/projects',{data:{name:`素材审计真实缩放 ${zoom}`}});
  expect(created.ok()).toBe(true);
  const projectId=(await created.json()).id;
  const origin=new URL((await request.get('/api/health')).url()).origin;
  const directory=mkdtempSync(join(tmpdir(),'material-audit-real-chrome-zoom-'));
  let context;
  try {
    context=await chromium.launchPersistentContext(join(directory,'profile'),{channel:'chrome',viewport:{width:1280,height:720}});
    const page=context.pages()[0];
    const settings=await context.newPage();
    await settings.goto('chrome://settings/appearance',{waitUntil:'domcontentloaded'});
    await settings.evaluate(value=>chrome.settingsPrivate.setDefaultZoom(value),zoom);
    await expect.poll(()=>page.evaluate(()=>devicePixelRatio)).toBe(zoom);
    await expect.poll(async()=>Math.abs(await page.evaluate(()=>innerWidth)-1280/zoom)).toBeLessThan(1);

    const taskId='smart_'+'b'.repeat(32);
    const issue={issue_id:'issue-one',image_id:'image-one',related_image_id:null,issue_type:'suspected_annotation',review_token:'token-one',stale:false,review_valid:false,requires_confirmation:true,evidence:{possible_missing:1,reason:'模型与GT存在差异，仅为疑似问题，需人工复核'},inputs:{'image-one':{filename:'zoom-audit.png',gt_boxes:[{label:'object',class_id:0,x1:5,y1:5,x2:40,y2:45}],pred_boxes:[{label:'object',class_id:0,x1:55,y1:20,x2:90,y2:70}]}}};
    const task={id:taskId,task_id:taskId,project_id:projectId,operation:'SMART_AUDIT',status:'SUCCEEDED',attempt:2,result_ready:true,processed:120,total:120,updated_at:'2026-12-20T03:00:00Z',smart_audit_progress:null,error_examples:[]};
    let creates=0;
    await page.route('**/api/v53/bootstrap/snapshot**',async route=>{const url=new URL(route.request().url());url.searchParams.set('preferred_project_id',projectId);await route.fallback({url:url.toString()});});
    await page.route(new RegExp(`/api/v62/projects/${projectId}/smart-material-audit/status$`),route=>route.fulfill({json:{enabled:true,max_images:1000,message:'隔离分析可用',feature:'visual'}}));
    await page.route(new RegExp(`/api/v62/projects/${projectId}/smart-material-audit/estimate$`),route=>route.fulfill({json:{operation:'SMART_AUDIT',count:120,max_images:1000,selection_spec:{scope:'FILTERED',filters:{},repository_revision:1}}}));
    await page.route(new RegExp(`/api/v62/projects/${projectId}/smart-material-audit(?:\\?|$)`),route=>{
      if(route.request().method()!=='POST')return route.fallback();
      creates++;
      return route.fulfill({status:202,json:task});
    });
    await page.route(new RegExp(`/api/v62/projects/${projectId}/material-batches/${taskId}(?:\\?|$)`),route=>route.fulfill({json:task}));
    await page.route(new RegExp(`/api/v62/projects/${projectId}/smart-material-audit/${taskId}/findings\\?`),route=>route.fulfill({json:{task_id:taskId,project_id:projectId,items:[issue],total:1,offset:0,limit:25,generation:2,review_counts:{confirmed_issue:0},checks:{mistakenness:{status:'not_checked',reason:'无可信预测'}},annotation_summary:{suspected_images:1,possible_missing_boxes:1,possible_spurious_boxes:0,annotation_not_checked_images:119}}}));
    await page.route(new RegExp(`/api/v62/projects/${projectId}/smart-material-audit/${taskId}/findings/issue-one(?:\\?|$)`),route=>route.fulfill({json:{...issue,generation:2}}));
    await page.route(/\/api\/v61\/projects\/[^/]+\/materials\/image-one\/content(?:\/thumbnail)?(?:\?.*)?$/,route=>route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="160" height="112"><rect width="160" height="112" fill="#cbd5e1"/><rect x="5" y="5" width="35" height="40" fill="#93c5fd"/><rect x="55" y="20" width="35" height="50" fill="#fca5a5"/></svg>'}));

    await page.goto(`${origin}/app/#/projects/${projectId}/quality?tab=audit&back=${encodeURIComponent(`/projects/${projectId}/materials`)}`);
    await expect(page.locator('.smart-audit')).toBeVisible({timeout:30000});
    await page.getByRole('button',{name:'预览分析范围',exact:true}).click();
    await expect(page.locator('.audit-scope-copy')).toContainText('本次范围 120 张');
    page.once('dialog',dialog=>dialog.accept());
    await page.getByRole('button',{name:'创建只读分析',exact:true}).click();
    await expect(page.locator('.audit-results')).toBeVisible();
    expect(creates).toBe(1);
    await page.getByRole('button',{name:'读取候选',exact:true}).click();
    await expect(page.locator('.audit-row')).toHaveCount(1);
    await page.locator('.audit-row').first().click();
    await expect.poll(()=>page.locator('.audit-images img').first().evaluate(image=>image.complete&&image.naturalWidth)).toBe(160);
    await expect(page.locator('.audit-images .box-layer rect')).toHaveCount(2);

    const geometry=await page.evaluate(()=>{
      const root=document.querySelector('.smart-audit'),detail=document.querySelector('.audit-detail'),review=document.querySelector('.audit-review-actions'),image=document.querySelector('.audit-images figure');
      if(!root||!detail||!review||!image)throw new Error('missing zoom audit geometry');
      const rect=element=>{const value=element.getBoundingClientRect();return {left:value.left,right:value.right,top:value.top,bottom:value.bottom,width:value.width,height:value.height}};
      return {viewport:{width:innerWidth,height:innerHeight,dpr:devicePixelRatio},document:{scrollWidth:document.documentElement.scrollWidth,clientWidth:document.documentElement.clientWidth,scrollHeight:document.documentElement.scrollHeight},
        root:{scrollWidth:root.scrollWidth,clientWidth:root.clientWidth},detail:rect(detail),image:rect(image),review:rect(review),
        reviewInsideDetail:rect(review).left>=rect(detail).left-1&&rect(review).right<=rect(detail).right+1,
        reviewVisibleBeforeScroll:rect(review).top>=0&&rect(review).bottom<=innerHeight,
        loadedImage:{complete:document.querySelector('.audit-images img')?.complete,naturalWidth:document.querySelector('.audit-images img')?.naturalWidth},gtRects:document.querySelectorAll('.audit-images .box-layer rect').length};
    });
    writeFileSync(info.outputPath('smart-audit-vue-150pct-zoom-geometry.json'),JSON.stringify(geometry,null,2));
    expect(geometry.viewport.dpr).toBe(zoom);
    expect(geometry.document.scrollWidth).toBeLessThanOrEqual(geometry.viewport.width+1);
    expect(geometry.root.scrollWidth).toBeLessThanOrEqual(geometry.root.clientWidth+1);
    expect(geometry.reviewInsideDetail).toBe(true);
    expect(geometry.loadedImage.naturalWidth).toBe(160);
    expect(geometry.gtRects).toBe(2);
    await page.locator('.audit-detail').scrollIntoViewIfNeeded();
    await expect(page.locator('.audit-review-actions').getByRole('button',{name:'确认存在问题',exact:true})).toBeInViewport();
    await expect(page.locator('.audit-images img')).toBeVisible();
    await page.screenshot({path:info.outputPath('smart-audit-vue-result-150pct-1280x720.png'),animations:'disabled'});
  } finally {
    await context?.close();
  }
}

test('A smart audit candidate and review stay in the detail workspace at real Chrome 150 percent zoom', async ({request}, info) => {
  await checkSmartAuditZoom(request, info, 1.5);
});
