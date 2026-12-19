import {test, expect} from '@playwright/test';
import {returnToTrainingConfiguration} from './helpers/training-admission.mjs';

function bmp(width = 100, height = 80, rgb = [90, 140, 210]) {
  const rowBytes = Math.ceil(width * 3 / 4) * 4;
  const buffer = Buffer.alloc(54 + rowBytes * height);
  buffer.write('BM', 0, 'ascii');
  buffer.writeUInt32LE(buffer.length, 2);
  buffer.writeUInt32LE(54, 10);
  buffer.writeUInt32LE(40, 14);
  buffer.writeInt32LE(width, 18);
  buffer.writeInt32LE(height, 22);
  buffer.writeUInt16LE(1, 26);
  buffer.writeUInt16LE(24, 28);
  buffer.writeUInt32LE(rowBytes * height, 34);
  for (let offset = 54; offset < buffer.length; offset += 3) {
    buffer[offset] = rgb[2]; buffer[offset + 1] = rgb[1]; buffer[offset + 2] = rgb[0];
  }
  return buffer;
}

const LABELS = ['fire', 'smoke'];
const MOTHER = {
  value: 'browser-mother.pt', name: 'browser-mother.pt', label: '浏览器母模型 yolo11n',
  model_status: 'FOUND', trainable: true, public_mother_eligible: true, source: 'upload',
  framework: 'ultralytics', names: ['fire', 'smoke', 'person'], nc: 3,
  verification_method: 'official_release_sha256', validation_status: 'VERIFIED',
};
const TRANSFER_PREVIEW = {
  resolved_strategy: 'mapped_transfer',
  requested_strategy: 'auto',
  explanation: '来源模型 3 类，本次目标 2 类；其中 1 个类别可继承，其余类别学习新的检测输出。',
  mapped_class_count: 1,
  new_class_count: 1,
  plan_digest: 'browser-plan-digest',
  source: {label: '浏览器母模型 yolo11n', asset_id: 'pt_browser', nc: 3, kind: 'mother_model'},
  target: {nc: 2},
  source_classes: [
    {class_id: 0, name: 'fire'}, {class_id: 1, name: 'smoke'}, {class_id: 2, name: 'person'},
  ],
  classes: [
    {target_class_id: 0, target_code: 'fire', target_output_name: 'fire',
     source_class_id: 0, source_name: 'fire', status: 'mapped', decision: 'automatic'},
    {target_class_id: 1, target_code: 'smoke', target_output_name: 'smoke',
     source_class_id: null, source_name: null, status: 'newly_initialized', decision: 'unmatched'},
  ],
};

async function mockEnvironment(page, project) {
  await page.route('**/api/training_options**', route => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({targets: [{
      id: 'browser-ultralytics', name: '浏览器测试 Ultralytics', type: 'local',
      framework: 'ultralytics', status: 'ready',
      algorithms: [{key: 'yolo_detect', name: 'Ultralytics Detect', base_model: MOTHER.name}],
      base_models: [MOTHER],
    }]}),
  }));
  await page.route('**/api/v62/training-devices', route => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({recommended: 'cpu', options: [{id: 'cpu', label: 'CPU', available: true}]}),
  }));
  await page.route('**/api/system/recommendation', route => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({ok: true, recommendation: {device: 'cpu', batch: 2, workers: 0, precision: 'auto', safe_batch_max: 32}}),
  }));
  await page.route('**/api/v62/projects/*/training-materials/compatibility', route => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({compatible: true, issue_count: 0, items: [], issue_counts: {}, filtered_count: 0, next_cursor: null}),
  }));
  // The plan preview is a server owner: stub its response, keep the real client
  // request/state/anchor logic under test.
  await page.route('**/transfer-plan**', async route => {
    const body = route.request().postDataJSON?.() || {};
    const rows = Array.isArray(body.base_label_mapping) ? body.base_label_mapping : [];
    const next = JSON.parse(JSON.stringify(TRANSFER_PREVIEW));
    for (const row of rows) {
      const target = next.classes.find(item => item.target_code === row.target_code);
      if (!target) continue;
      if (row.mode === 'new') {
        target.status = 'newly_initialized';
        target.decision = 'new';
        target.source_class_id = null;
        target.source_name = null;
      } else if (row.mode === 'mapped' || Number.isInteger(row.source_class_id)) {
        const source = next.source_classes.find(item => item.class_id === Number(row.source_class_id));
        target.status = 'mapped';
        target.decision = 'manual';
        target.source_class_id = source ? source.class_id : null;
        target.source_name = source ? source.name : null;
      }
    }
    next.mapped_class_count = next.classes.filter(item => item.status === 'mapped').length;
    next.new_class_count = next.classes.length - next.mapped_class_count;
    await route.fulfill({status: 200, contentType: 'application/json',
      body: JSON.stringify({ok: true, preview: next})});
  });
  await page.addInitScript(() => {
    window.MC_TRAIN_ADMISSION_MODE = 'synchronous';
    localStorage.setItem('mc_train_ui_state_v34', JSON.stringify({page: '算法列表'}));
  });
  await page.route('**/api/v53/bootstrap/snapshot**', async route => {
    const url = new URL(route.request().url());
    url.searchParams.set('preferred_project_id', project.id);
    await route.fallback({url: String(url)});
  });
}

async function seedProject(request) {
  const project = await (await request.post('/api/projects', {data: {
    name: `迁移计划浏览器验收-${Date.now()}`,
    labels: LABELS.map(code => ({code, display_name: code})),
  }})).json();
  const images = [];
  for (const [name, label, color] of [
    ['transfer-fire.bmp', 'fire', [190, 70, 50]],
    ['transfer-smoke.bmp', 'smoke', [70, 90, 190]],
  ]) {
    const upload = await request.post(`/api/projects/${project.id}/images`, {multipart: {
      dataset_id: 'default', files: {name, mimeType: 'image/bmp', buffer: bmp(100, 80, color)},
    }});
    const image = (await upload.json()).uploaded[0];
    images.push(image);
    const save = await request.post(`/api/projects/${project.id}/annotations/${image.id}`, {data: {
      boxes: [{class_id: LABELS.indexOf(label), label, x1: 10, y1: 10, x2: 70, y2: 60}],
      expected_version: image.annotation_version,
      source_content_sha256: image.content_sha256,
    }});
    expect(save.ok()).toBeTruthy();
  }
  const created = await (await request.post(`/api/v12/projects/${project.id}/algorithms`, {data: {
    name: `迁移计划实时算法-${Date.now()}`, industry: '工业安全',
    algorithm_type: 'yolo_ultralytics', remark: '',
  }})).json();
  return {project, imageIds: images.map(item => item.id), algorithmId: created.algorithm.id,
    algorithmName: created.algorithm.name};
}

async function openTraining(page, algorithmName) {
  await page.locator('[data-algorithm-card]', {hasText: algorithmName})
    .getByRole('button', {name: '训练', exact: true}).click();
  const dialog = page.getByRole('dialog', {name: '创建训练任务', exact: true});
  await expect(dialog).toBeVisible({timeout: 10_000});
  await returnToTrainingConfiguration(page);
  return dialog;
}

async function selectAllMaterials(page, dialog, count) {
  await dialog.getByRole('button', {name: '选择训练素材'}).click();
  const picker = page.getByRole('dialog', {name: '选择本次训练素材'});
  for (const button of await picker.getByRole('button').all()) {
    const text = (await button.innerText()).trim();
    if (text.startsWith('全选')) { await button.click(); break; }
  }
  await expect(picker.locator('#trV3PickerCount')).toContainText(`已选 ${count} 张`);
  await picker.getByRole('button', {name: '确认选择'}).click();
  await expect(dialog).toBeVisible();
}

test('Legacy transfer card resolves a plan and records explicit new classes', async ({page, request}) => {
  const {project, imageIds, algorithmName} = await seedProject(request);
  await mockEnvironment(page, project);
  await page.goto('/');
  await expect.poll(() => page.evaluate(() => state.uiReady === true)).toBe(true);

  const dialog = await openTraining(page, algorithmName);
  await selectAllMaterials(page, dialog, imageIds.length);
  // Labels and the source model are real form decisions in this modal.
  const labelPanel = dialog.locator('#trainingLabelContractPanel');
  for (const code of LABELS) {
    await labelPanel.locator(`input[data-training-label-code="${code}"]`).check();
  }
  await expect.poll(() => page.evaluate(() => (state.trainingDraft.newLabelCodes || []).length))
    .toBe(LABELS.length);
  await dialog.locator('#tr429MotherModel').selectOption(MOTHER.value);
  await expect.poll(() => page.evaluate(() => String(state.trainingDraft?.config?.model || '')))
    .toBe(MOTHER.value);

  const card = dialog.locator('[data-transfer-plan-summary]');
  const planCalls = [];
  page.on('request', req => {
    if (req.url().includes('transfer-plan')) planCalls.push(req.method() + ' ' + req.url());
  });
  await expect(card.locator('[data-transfer-plan-head]')).toContainText('智能迁移',
    {timeout: 20_000});
  expect(planCalls.length).toBeGreaterThan(0);
  await card.evaluate(node => { node.open = true; });
  await expect(card).toBeVisible({timeout: 15_000});
  await expect(card).toContainText('智能迁移');
  await expect(card).toContainText('计划继承 1 类');
  await expect(card).toContainText('新初始化 1 类');
  await expect(card.locator('[data-transfer-strategy]')).toBeVisible();

  // The strategy control writes the real draft field.
  await card.locator('[data-transfer-strategy]').selectOption('reset_class_outputs');
  await expect.poll(() => page.evaluate(() => state.trainingDraft.config.transfer_strategy))
    .toBe('reset_class_outputs');
  await card.locator('[data-transfer-strategy]').selectOption('auto');

  // Per-target three-state decision: open smoke's source editor and choose "new".
  await card.locator('[data-transfer-source-edit="smoke"]').click();
  const editor = card.locator('[data-transfer-source-editor]');
  await expect(editor).toBeVisible();
  await expect(editor).toContainText('自动匹配（推荐）');
  await expect(editor).toContainText('学习新类别');
  await expect(editor).toContainText('person');
  await page.locator('[data-transfer-source-filter]').fill('person');
  await expect(editor.locator('[data-transfer-source-pick]')).toHaveCount(1);
  await expect(editor.locator('[data-transfer-source-pick="2"]')).toContainText('person');
  await page.locator('[data-transfer-source-filter]').fill('');

  await page.locator('[data-transfer-source-pick="new"]').click();
  await expect.poll(() => page.evaluate(() =>
    (state.trainingDraft.config.base_label_mapping || [])
      .find(row => row.target_code === 'smoke')?.mode || ''))
    .toBe('new');

  const requestBody = await page.evaluate(() => window.PlatformCore.trainingDraft
    .trainingDraftToRequest(state.trainingDraft, {}));
  const smoke = (requestBody.base_label_mapping || []).find(row => row.target_code === 'smoke');
  expect(smoke).toEqual({mode: 'new', target_code: 'smoke'});
  expect(requestBody.transfer_strategy === 'auto' || requestBody.transfer_strategy === undefined)
    .toBeTruthy();

  // Restoring "auto" removes the override again, so the class follows the plan.
  await card.locator('[data-transfer-source-edit="smoke"]').click();
  await page.locator('[data-transfer-source-pick="auto"]').click();
  await expect.poll(() => page.evaluate(() =>
    (state.trainingDraft.config.base_label_mapping || [])
      .some(row => row.target_code === 'smoke')))
    .toBe(false);

  // A manual source binds the identity it was chosen against.
  await card.locator('[data-transfer-source-edit="smoke"]').click();
  await page.locator('[data-transfer-source-pick="2"]').click();
  const bound = await page.evaluate(() => (state.trainingDraft.config.base_label_mapping || [])
    .find(row => row.target_code === 'smoke'));
  expect(bound.source_class_id).toBe(2);
  expect(bound.source_asset_id).toBe('pt_browser');
});
