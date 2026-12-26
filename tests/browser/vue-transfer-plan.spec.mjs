import {test, expect} from '@playwright/test';

const MOTHER = {
  value: 'pt_vue_mother', name: 'vue-mother.pt', label: '母模型 yolo11n',
  model_status: 'FOUND', trainable: true, public_mother_eligible: true, source: 'upload',
  framework: 'ultralytics', names: ['fire', 'smoke'], nc: 2,
  verification_method: 'official_release_sha256', validation_status: 'VERIFIED',
};
const PREVIEW = {
  resolved_strategy: 'mapped_transfer', requested_strategy: 'auto',
  explanation: '来源模型 2 类，本次目标 1 类；其中 1 个类别可继承。',
  mapped_class_count: 1, new_class_count: 0, plan_digest: 'vue-plan-digest',
  source: {label: '母模型 yolo11n', asset_id: 'pt_vue_mother', nc: 2, kind: 'mother_model'},
  target: {nc: 1},
  source_classes: [{class_id: 0, name: 'fire'}, {class_id: 1, name: 'smoke'}],
  classes: [{target_class_id: 0, target_code: 'fire', target_output_name: 'fire',
    source_class_id: 0, source_name: 'fire', status: 'mapped', decision: 'automatic'}],
};

test('Vue transfer panel resolves the plan and records the user decision', async ({page, request}, info) => {
  const project = await (await request.post('/api/projects', {
    data: {name: `Vue迁移面板-${Date.now()}`, labels: [{code: 'fire', display_name: '明火'}]},
  })).json();
  const algorithm = (await (await request.post(
    `/api/v12/projects/${project.id}/algorithms`,
    {data: {name: `Vue迁移算法-${Date.now()}`, algorithm_type: 'yolo_ultralytics'}},
  )).json()).algorithm;

  const planBodies = [];
  await page.route('**/transfer-plan**', async route => {
    const body = route.request().postDataJSON?.() || {};
    planBodies.push(body);
    const next = JSON.parse(JSON.stringify(PREVIEW));
    for (const row of body.base_label_mapping || []) {
      const target = next.classes.find(item => item.target_code === row.target_code);
      if (target && row.mode === 'new') {
        target.status = 'newly_initialized';
        target.decision = 'new';
        target.source_class_id = null;
        target.source_name = null;
      }
    }
    next.mapped_class_count = next.classes.filter(item => item.status === 'mapped').length;
    next.new_class_count = next.classes.length - next.mapped_class_count;
    await route.fulfill({status: 200, contentType: 'application/json',
      body: JSON.stringify({ok: true, preview: next})});
  });
  await page.route('**/api/auth/session', route => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({authenticated: true, user: {username: 'browser'}}),
  }));
  await page.route('**/api/training_options**', route => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({targets: [{id: 'vue-ultralytics', name: 'Vue Ultralytics',
      type: 'local', framework: 'ultralytics', status: 'ready',
      algorithms: [{key: 'yolo_detect', name: 'Ultralytics Detect', base_model: MOTHER.name}],
      base_models: [MOTHER]}]}),
  }));

  await page.goto(`/app/#/projects/${project.id}/training/create?algorithm=${algorithm.id}`);
  const panel = page.locator('[data-vue-model-transfer-plan]');
  await expect(panel).toBeVisible({timeout: 20_000});
  await expect(panel.locator('.mtp-facts')).toContainText('智能迁移', {timeout: 20_000});
  await expect(panel.locator('.mtp-facts')).toContainText('2 类');
  await expect(panel.locator('.mtp-facts')).toContainText('计划继承');
  expect(planBodies.length).toBeGreaterThan(0);

  // The strategy control writes through the shared draft into the preview request.
  const strategy=panel.getByRole('combobox',{name:'初始化策略'});
  await strategy.press('ArrowDown');
  await page.getByRole('option',{name:'通用权重迁移（不继承类别输出）'}).click();
  await expect.poll(() => planBodies.at(-1)?.transfer_strategy || '')
    .toBe('reset_class_outputs');
  await strategy.press('ArrowDown');
  await page.getByRole('option',{name:'智能迁移（推荐）'}).click();

  // Per-target decision: the row offers 自动匹配 / 学习新类别 / real source classes.
  const rowSelect = panel.getByRole('combobox',{name:'fire 的来源类别'});
  await expect(panel.locator('.mtp-table')).toContainText('自动匹配');
  await rowSelect.press('ArrowDown');
  await expect(page.getByRole('option',{name:'smoke · #1',exact:true})).toBeVisible();
  await rowSelect.fill('Smoke');
  await expect(page.getByRole('option',{name:'fire · #0',exact:true})).toHaveCount(0);
  await page.setViewportSize({width:1440,height:900});
  await page.screenshot({path:info.outputPath('transfer-class-search-1440x900.png'),animations:'disabled'});
  await rowSelect.fill('');
  await page.getByRole('option',{name:'学习新类别',exact:true}).click();
  await expect.poll(() => JSON.stringify(planBodies.at(-1)?.base_label_mapping || []))
    .toContain('"mode":"new"');
  await expect.poll(() => JSON.stringify(planBodies.at(-1)?.base_label_mapping || []))
    .toContain('"target_code":"fire"');
  await expect(panel).toContainText('学习新类别');
});
