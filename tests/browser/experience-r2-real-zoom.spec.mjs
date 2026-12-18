import {test, expect} from '@playwright/test';
import {chromium} from 'playwright';
import {mkdtempSync} from 'node:fs';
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
      action: document.querySelector('.app-page-actions')?.getBoundingClientRect().toJSON(),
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
    await expect(rowMenu.getByRole('menuitem', {name: '查看详情', exact: true})).toBeVisible();
    await expect(rowMenu.getByRole('menuitem', {name: '任务日志', exact: true})).toBeVisible();
    const menuBox=await rowMenu.boundingBox();
    const rowMenuViewport=await page.evaluate(()=>({width:innerWidth,height:innerHeight}));
    expect(menuBox && menuBox.x >= -1 && menuBox.y >= -1 && menuBox.x + menuBox.width <= rowMenuViewport.width + 1
      && menuBox.y + menuBox.height <= rowMenuViewport.height + 1).toBe(true);
    await page.screenshot({path: info.outputPath(`experience-r2-conversion-record-menu-${Math.round(zoom * 100)}pct-1280x720.png`), animations: 'disabled'});
    await page.keyboard.press('Escape');
    await expect(rowMenu).toBeHidden();
    await expect(history).toBeVisible();
    await expect(rowMore).toBeFocused();
    await recordRows.first().getByRole('button', {name: '查看转换conv-zoom详情', exact: true}).click();
    const conversionDetail=page.getByRole('dialog', {name: '转换任务详情', exact: true});
    await expect(conversionDetail).toBeVisible();
    await conversionDetail.getByRole('button', {name: '关闭', exact: true}).click();
    await expect(conversionDetail).toBeHidden();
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
    await page.screenshot({path: info.outputPath(`experience-r2-final-ai-create-long-detail-${Math.round(zoom * 100)}pct-1280x720.png`), animations: 'disabled'});
    await page.screenshot({path: info.outputPath(`experience-r2-ai-create-step2-${Math.round(zoom * 100)}pct-1280x720.png`), animations: 'disabled'});
    await next.focus();
    await page.keyboard.press('Enter');
    await expect(dialog.getByRole('button', {name: '确认创建任务', exact: true})).toBeVisible({timeout: 30000});
    await expect(dialog.getByRole('button', {name: '确认创建任务', exact: true})).toBeInViewport();
    await expect(dialog.getByRole('button', {name: '上一步', exact: true})).toBeInViewport();
    await expect(dialog.getByRole('button', {name: '取消', exact: true})).toBeInViewport();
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
