import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

const base = (overrides: Record<string, unknown> = {}) => ({
  epochs: 30, imgsz: 640, workers: 12, precision: 'auto', amp: true, patience: 40,
  early_stopping_enabled: false, time: 1.5, optimizer: 'auto', lr0: 0.01,
  weight_decay: 0.0005, mosaic: 1, fliplr: 0.5, hsv_s: 0.7, degrees: 0, ...overrides,
});
const initialModes = () => ({
  quick: {first: base(), iteration: base(), resource: {strategy: 'auto', profile: 'performance'}},
  full: {first: base(), iteration: base(), resource: {strategy: 'auto', profile: 'performance'}},
  complex: {first: base(), iteration: base(), resource: {strategy: 'auto', profile: 'performance'}},
});

async function mount(page: any, configModes = initialModes()) {
  await page.route('**/app/**', (route: any) => {
    const name = new URL(route.request().url()).pathname.slice('/app/'.length) || 'index.html';
    return route.fulfill({path: resolve('../static/vue-app', name),
      contentType: name.endsWith('.js') ? 'text/javascript' : name.endsWith('.css') ? 'text/css' : 'text/html'});
  });
  const state = {config: {schema_version: 2, revision: '3', updated_at: '2026-12-06T10:00:00Z',
    updated_by: '管理员', modes: configModes}, pendingRead: null as any, releaseRead: null as any,
    saved: [] as any[], reads: 0, puts: 0};
  const defaults = {schema_version: 2, revision: 0, updated_at: '', updated_by: '', modes: initialModes()};
  await page.route('**/api/**', async (route: any) => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/auth/session') return route.fulfill({json: {authenticated: true, user: {username: '管理员'}}});
    if (path === '/api/projects') return route.fulfill({json: [{id: 'p', name: '隔离项目'}]});
    if (path === '/api/training-presets' && route.request().method() === 'GET') {
      state.reads++;
      if (state.pendingRead) await state.pendingRead;
      return route.fulfill({json: {ok: true, can_edit: true, actor: '管理员', config: state.config, defaults}});
    }
    if (path === '/api/training-presets' && route.request().method() === 'PUT') {
      state.puts++;
      const body = route.request().postDataJSON();
      state.saved.push(body);
      state.config = {schema_version: 2, revision: String(Number(body.expected_revision) + 1),
        updated_at: '2026-12-06T10:05:00Z', updated_by: '管理员', modes: body.modes};
      return route.fulfill({json: {ok: true, config: state.config}});
    }
    return route.fulfill({status: 404, json: {detail: `unexpected ${path}`}});
  });
  return state;
}

function fieldInput(page: any, mode: string, stage: string, label: string) {
  const card = page.locator(`[aria-label="${mode} · ${stage}"]`);
  const labels: Record<string, string> = {
    weight_decay: '权重衰减 weight_decay', time: '最长训练时长 time（小时）', lr0: '初始学习率 lr0',
    mosaic: 'Mosaic 拼接增强', fliplr: '水平翻转 fliplr', hsv_s: 'HSV 饱和度 hsv_s', degrees: '旋转角度 degrees',
  };
  return card.getByText(labels[label] ?? label, {exact: true}).locator('xpath=ancestor::label[1]').locator('input');
}

const modes = [
  ['快速训练', 'quick', '首次训练', 'first'],
  ['快速训练', 'quick', '迭代训练', 'iteration'],
  ['完整训练', 'full', '首次训练', 'first'],
  ['完整训练', 'full', '迭代训练', 'iteration'],
  ['复杂训练', 'complex', '首次训练', 'first'],
  ['复杂训练', 'complex', '迭代训练', 'iteration'],
] as const;

test('P1-11 all training modes and stages preserve field-specific precision through keyboard, save/reload and defaults reset', async ({page}, info) => {
  const state = await mount(page);
  await page.setViewportSize({width: 1440, height: 900});
  await page.goto('/app/#/projects/p/training-presets');
  await expect(page.getByText('版本 3', {exact: true})).toBeVisible();
  await page.locator('.el-tab-pane:visible').getByText('优化器与学习率', {exact: true}).click();
  await page.locator('.el-tab-pane:visible').getByText('数据增强', {exact: true}).click();
  for (const [modeLabel, , stageLabel] of modes) {
    await page.getByRole('tab', {name: modeLabel, exact: true}).click();
    await page.locator('.el-tab-pane:visible .preset-stage-switch button').filter({hasText: stageLabel}).click();
    await expect(fieldInput(page, modeLabel, stageLabel, 'weight_decay')).toHaveValue('0.0005');
    await expect(fieldInput(page, modeLabel, stageLabel, 'time')).toHaveValue('1.5');
    await expect(fieldInput(page, modeLabel, stageLabel, 'lr0')).toHaveValue('0.010');
    await expect(fieldInput(page, modeLabel, stageLabel, 'mosaic')).toHaveValue('1.00');
    await expect(fieldInput(page, modeLabel, stageLabel, 'fliplr')).toHaveValue('0.50');
    await expect(fieldInput(page, modeLabel, stageLabel, 'hsv_s')).toHaveValue('0.70');
  await expect(fieldInput(page, modeLabel, stageLabel, 'degrees')).toHaveValue('0');
  }
  await page.getByRole('tab', {name: '完整训练', exact: true}).click();
  await page.locator('.el-tab-pane:visible .preset-stage-switch button').filter({hasText: '首次训练'}).click();
  const wd = fieldInput(page, '完整训练', '首次训练', 'weight_decay');
  const time = fieldInput(page, '完整训练', '首次训练', 'time');
  await wd.focus();
  await wd.press('ArrowUp');
  await expect.poll(async () => Number(await wd.inputValue())).toBeCloseTo(0.001, 8);
  await wd.press('ArrowDown');
  await expect.poll(async () => Number(await wd.inputValue())).toBeCloseTo(0.0005, 8);
  await time.fill('1.5');
  await time.press('ArrowUp');
  await expect.poll(async () => Number(await time.inputValue())).toBeCloseTo(2.0, 8);
  await time.press('ArrowDown');
  await expect.poll(async () => Number(await time.inputValue())).toBeCloseTo(1.5, 8);
  // With actual persisted changed values: 0.0005 ArrowUp -> 0.001; time1.5 ArrowUp -> 2.0.
  for (const [modeLabel, key, stageLabel, stage] of modes) {
    await page.getByRole('tab', {name: modeLabel, exact: true}).click();
    await page.locator('.el-tab-pane:visible .preset-stage-switch button').filter({hasText: stageLabel}).click();
    const w = fieldInput(page, modeLabel, stageLabel, 'weight_decay');
    const t = fieldInput(page, modeLabel, stageLabel, 'time');
    await w.fill('0.0005');
    await w.press('ArrowUp');
    await w.blur();
    await t.fill('1.5');
    await t.press('ArrowUp');
    await t.press('Tab');
    await expect.poll(async () => Number(await w.inputValue())).toBeCloseTo(0.001, 8);
    await expect.poll(async () => Number(await t.inputValue())).toBeCloseTo(2.0, 8);
  }
  await expect(page.getByText('有未保存的修改')).toBeVisible();
  await page.getByRole('button', {name: '保存训练策略', exact: true}).click();
  await expect(page.getByText('训练策略已保存；新创建的任务将使用该版本。')).toBeVisible();
  await expect(page.getByText('版本 4', {exact: true})).toBeVisible();
  expect(state.saved[0].expected_revision).toBe(3);
  for (const [, key, , stage] of modes) {
    expect(state.saved[0].modes[key][stage].weight_decay).toBeCloseTo(0.001, 10);
    expect(state.saved[0].modes[key][stage].time).toBeCloseTo(2.0, 10);
  }
  await page.screenshot({path: info.outputPath('training-presets-precision-1440x900.png'), animations: 'disabled'});
  await page.getByRole('button', {name: '恢复平台默认值', exact: true}).click();
  await expect(page.getByText('有未保存的修改')).toBeVisible();
  await expect(fieldInput(page, '复杂训练', '迭代训练', 'weight_decay')).toHaveValue('0.0005');
  await expect(fieldInput(page, '复杂训练', '迭代训练', 'time')).toHaveValue('1.5');
  await page.getByRole('button', {name: '保存训练策略', exact: true}).click();
  await expect(page.getByText('版本 5', {exact: true})).toBeVisible();
  for (const [, key, , stage] of modes) {
    expect(state.saved[1].modes[key][stage].weight_decay).toBeCloseTo(0.0005, 10);
    expect(state.saved[1].modes[key][stage].time).toBeCloseTo(1.5, 10);
  }
  await page.reload();
  await page.locator('.el-tab-pane:visible').getByText('优化器与学习率', {exact: true}).click();
  await page.getByRole('tab', {name: '复杂训练', exact: true}).click();
  await page.locator('.el-tab-pane:visible .preset-stage-switch button').filter({hasText: '迭代训练'}).click();
  await expect(fieldInput(page, '复杂训练', '迭代训练', 'weight_decay')).toHaveValue('0.0005');
  await expect(fieldInput(page, '复杂训练', '迭代训练', 'time')).toHaveValue('1.5');
});

test('P1-11 time keeps null, zero and legal 0.5h decimals distinct', async ({page}) => {
  const configured = initialModes();
  configured.quick.first.time = null as any;
  configured.quick.iteration.time = 0;
  const state = await mount(page, configured);
  await page.setViewportSize({width: 1440, height: 900});
  await page.goto('/app/#/projects/p/training-presets');
  await page.getByRole('tab', {name: '快速训练', exact: true}).click();
  await page.locator('.el-tab-pane:visible .preset-stage-switch button').filter({hasText: '首次训练'}).click();
  const firstTime = fieldInput(page, '快速训练', '首次训练', 'time');
  const iterationTime = fieldInput(page, '快速训练', '迭代训练', 'time');
  await expect(firstTime).toHaveValue('');
  await page.locator('.el-tab-pane:visible .preset-stage-switch button').filter({hasText: '迭代训练'}).click();
  await expect(iterationTime).toHaveValue('0.0');
  await page.locator('.el-tab-pane:visible .preset-stage-switch button').filter({hasText: '首次训练'}).click();
  await firstTime.fill('0.5');
  await firstTime.blur();
  await expect(firstTime).toHaveValue('0.5');
  await expect(page.getByText('有未保存的修改')).toBeVisible();
  await page.getByRole('button', {name: '保存训练策略', exact: true}).click();
  await expect(page.getByText('版本 4', {exact: true})).toBeVisible();
  expect(state.saved[0].modes.quick.first.time).toBe(0.5);
  expect(state.saved[0].modes.quick.iteration.time).toBe(0);
  // Clearing the field must stay null/unset rather than silently becoming 0.
  await firstTime.fill('');
  await firstTime.blur();
  await expect(firstTime).toHaveValue('');
  await page.getByRole('button', {name: '保存训练策略', exact: true}).click();
  await expect(page.getByText('版本 5', {exact: true})).toBeVisible();
  expect(state.saved[1].modes.quick.first.time).toBeNull();
  expect(state.saved[1].modes.quick.iteration.time).toBe(0);
  // Explicit zero stays numeric zero and remains distinct from null.
  await firstTime.fill('0');
  await firstTime.blur();
  await expect(firstTime).toHaveValue('0.0');
  await page.getByRole('button', {name: '保存训练策略', exact: true}).click();
  await expect(page.getByText('版本 6', {exact: true})).toBeVisible();
  expect(state.saved[2].modes.quick.first.time).toBe(0);
  await page.reload();
  await page.getByRole('tab', {name: '快速训练', exact: true}).click();
  await expect(fieldInput(page, '快速训练', '首次训练', 'time')).toHaveValue('0.0');
  await page.locator('.el-tab-pane:visible .preset-stage-switch button').filter({hasText: '迭代训练'}).click();
  await expect(fieldInput(page, '快速训练', '迭代训练', 'time')).toHaveValue('0.0');
});
