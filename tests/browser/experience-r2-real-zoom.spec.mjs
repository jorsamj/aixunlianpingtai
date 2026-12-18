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
      has_next: false, complete: true, filter_options: {}, items: [{id: 'conv-zoom', target: 'onnx', target_name: 'ONNX',
        status: 'SUCCEEDED', stage: 'completed', progress: 100, created_at: '2026-12-18T02:00:00Z', outputs: []}],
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
