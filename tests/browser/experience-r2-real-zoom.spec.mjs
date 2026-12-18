import {test, expect} from '@playwright/test';
import {chromium} from 'playwright';
import {mkdtempSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';

test('R2 algorithm library remains single-column at real Chrome 125 percent zoom', async ({request}, info) => {
  test.setTimeout(120_000);
  const created = await request.post('/api/projects', {data: {name: '体验整改 R2 真实缩放隔离验收'}});
  expect(created.ok()).toBe(true);
  const projectId = (await created.json()).id;
  const origin = new URL((await request.get('/api/health')).url()).origin;
  const algorithm = {id: 'algo-zoom', name: '真实缩放验收算法', algorithm_type: 'yolo_ultralytics', industry: '安全生产',
    source_type: 'internal', current_version_id: 'v-zoom', current_version: {id: 'v-zoom', version_name: 'V1'},
    version_count: 1, map50_percent: 91.2, successful_training_count: 2, trainable: true, updated_at: '2026-12-18T02:00:00Z'};
  const directory = mkdtempSync(join(tmpdir(), 'r2-real-chrome-zoom-'));
  let context;
  try {
    context = await chromium.launchPersistentContext(join(directory, 'profile'), {channel: 'chrome', viewport: {width: 1280, height: 720}});
    const page = context.pages()[0];
    const settings = await context.newPage();
    await settings.goto('chrome://settings/appearance', {waitUntil: 'domcontentloaded'});
    await settings.evaluate(() => chrome.settingsPrivate.setDefaultZoom(1.25));
    await expect.poll(() => page.evaluate(() => devicePixelRatio)).toBe(1.25);
    await expect.poll(async () => Math.abs(await page.evaluate(() => innerWidth) - 1280 / 1.25)).toBeLessThan(1);
    await page.route('**/api/v12/projects/*/algorithms?*', route => route.fulfill({json: {
      ok: true, project_id: projectId, items: [algorithm], total: 1, page: 1, page_size: 10,
      filter_options: {algorithm_type: [], industry: [], source_type: [], training_state: [], sort: []}, categories: [],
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
    expect(geometry.dpr).toBe(1.25);
    expect(geometry.innerWidth).toBe(1024);
    expect(geometry.overflow).toBeLessThanOrEqual(1);
    expect(geometry.cards).toHaveLength(1);
    expect(geometry.cards[0].left).toBeGreaterThanOrEqual(0);
    expect(geometry.cards[0].right).toBeLessThanOrEqual(geometry.innerWidth + 1);
    expect(geometry.action?.right || 0).toBeLessThanOrEqual(geometry.innerWidth + 1);
    await info.attach('r2-real-zoom-geometry.json', {body: JSON.stringify(geometry, null, 2), contentType: 'application/json'});
    await page.screenshot({path: info.outputPath('experience-r2-algorithm-library-125pct-1280x720.png'), animations: 'disabled'});
  } finally {
    await context?.close();
  }
});
