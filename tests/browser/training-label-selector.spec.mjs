import {returnToTrainingConfiguration} from './helpers/training-admission.mjs';
import {test, expect} from '@playwright/test';

const visualOutput = process.env.CODEX_VISUAL_OUTPUT_DIR || '';
const visualPath = name => visualOutput ? `${visualOutput}/${name}` : test.info().outputPath(name);

async function revealPickerAction(picker,name) {
  const button=picker.getByRole('button',{name,exact:true,includeHidden:true});
  const disclosure=button.locator('xpath=ancestor::details[1]');
  if(await disclosure.count() && !await disclosure.first().evaluate(node=>node.open)) {
    await disclosure.first().locator(':scope > summary').click();
  }
  return button;
}

async function selectIsolatedTestProject(page, projectId) {
  await page.route('**/api/v53/bootstrap/snapshot**', async route => {
    const url = new URL(route.request().url());
    url.searchParams.set('preferred_project_id', projectId);
    await route.continue({url: url.toString()});
  });
}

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

async function seedProject(request) {
  const project = await (await request.post('/api/projects', {data: {
    name: `标签选择-${Date.now()}`,
    labels: [
      {code: 'fire', display_name: '明火'},
      {code: 'smoke', display_name: '烟雾'},
      {code: 'vest', display_name: '反光背心'},
    ],
  }})).json();
  const images = [];
  for (const [name, label, color] of [
    ['fire-a.bmp', 'fire', [190, 70, 50]],
    ['smoke-a.bmp', 'smoke', [80, 90, 190]],
    ['smoke-b.bmp', 'smoke', [70, 160, 90]],
  ]) {
    const upload = await request.post(`/api/projects/${project.id}/images`, {multipart: {
      dataset_id: 'default', files: {name, mimeType: 'image/bmp', buffer: bmp(100, 80, color)},
    }});
    const image = (await upload.json()).uploaded[0];
    images.push(image);
    const save = await request.post(`/api/projects/${project.id}/annotations/${image.id}`, {data: {boxes: [{
      class_id: label === 'fire' ? 0 : 1,
      label,
      x1: 10, y1: 10, x2: 70, y2: 60,
    }], expected_version: image.annotation_version, source_content_sha256: image.content_sha256}});
    expect(save.ok()).toBeTruthy();
  }
  const created = await (await request.post(`/api/v12/projects/${project.id}/algorithms`, {data: {
    name: '烟火标签算法', industry: '工业安全', algorithm_type: 'yolo_ultralytics', remark: '',
  }})).json();
  return {project, imageIds: images.map(item => item.id), algorithmId: created.algorithm.id};
}

test('training dialog uses canonical wrapper-free label lifecycle and sole submit path', async ({page, request}) => {
  const {project, imageIds, algorithmId} = await seedProject(request);
  let submitted;

  await page.route('**/api/training_options**', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({targets: [{
      id: 'browser-ultralytics', name: '浏览器测试 Ultralytics', type: 'local', framework: 'ultralytics', status: 'ready',
      algorithms: [{key: 'yolo_detect', name: 'Ultralytics Detect', base_model: 'yolo11n.pt', default_epochs: 10, default_imgsz: 640, default_batch: 2}],
      base_models: [{value: 'yolo11n.pt', label: 'YOLO11n', model_status: 'FOUND'}],
    }]})
  }));
  await page.route('**/api/v62/training-devices', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({recommended: 'cpu', options: [{id: 'cpu', label: 'CPU', available: true}]}),
  }));
  await page.route('**/api/system/recommendation', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ok: true, recommendation: {
      device: 'cpu', batch: 2, workers: 0, precision: 'auto', safe_batch_max: 32,
    }}),
  }));
  await page.route('**/api/v62/projects/*/training-materials/compatibility', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      compatible: true, issue_count: 0, items: [], issue_counts: {},
      filtered_count: 0, next_cursor: null,
    }),
  }));
  await page.route(`**/api/v12/projects/${project.id}/train/start`, async route => {
    submitted = route.request().postDataJSON();
    await new Promise(resolve => setTimeout(resolve, 1800));
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ok: true, task: {
        task_id: submitted.task_id,
        project_id: project.id,
        kind: 'TRAINING',
        task_type: 'TRAINING',
        status: 'QUEUED',
        persisted_status: 'QUEUED',
        phase: 'queued',
        progress_percent: 0,
      }}),
    });
  });

  await selectIsolatedTestProject(page, project.id);
  await page.addInitScript(() => {
    // This suite exercises the legacy synchronous negative-confirmation path.
    window.MC_TRAIN_ADMISSION_MODE = 'synchronous';
    localStorage.setItem('mc_train_ui_state_v34', JSON.stringify({page: '算法列表'}));
  });

  await page.goto('/');
  await page.setViewportSize({width: 1366, height: 768});
  await expect.poll(async () => page.evaluate(() => window.TrainingDraftRuntime?.build || null))
    .toBe('training-draft-runtime-422519');
  await expect.poll(async () => page.evaluate(() => window.TrainingLabelRuntime?.build || null))
    .toBe('module-4226464');
  await expect.poll(async () => page.evaluate(() => window.TrainingSubmitRuntime?.build || ''))
    .toMatch(/^training-submit-\d+$/);
  expect(await page.evaluate(() => ({
    draftOwnsNetwork: window.TrainingDraftRuntime.state().networkOwner,
    draftOwnsClassicWrapper: window.TrainingDraftRuntime.state().classicWrapperOwner,
    labelOwnsClassicWrapper: window.TrainingLabelRuntime.state().classicWrapperOwner,
    labelOwnsTimers: window.TrainingLabelRuntime.state().timerOwner,
    submitOwnsNetwork: window.TrainingSubmitRuntime.state().networkOwner,
  }))).toEqual({
    draftOwnsNetwork: false,
    draftOwnsClassicWrapper: false,
    labelOwnsClassicWrapper: false,
    labelOwnsTimers: false,
    submitOwnsNetwork: true,
  });

  await page.getByRole('button', {name: /算法库/}).click();
  const card = page.locator('.alg428-card', {hasText: '烟火标签算法'});
  let finishInitialBaseRead;
  const initialBaseGate = new Promise(resolve => {finishInitialBaseRead = resolve;});
  await page.route('**/base-resolution', async route => {
    await initialBaseGate;
    await route.fallback();
  }, {times: 1});
  await card.getByRole('button', {name: '训练'}).click();
  const dialog = page.getByRole('dialog', {name: '创建训练任务'});
  await expect(dialog).toBeVisible({timeout: 10_000});
  await expect(dialog.locator('#tr429MotherModel')).toBeDisabled();
  await returnToTrainingConfiguration(page);
  finishInitialBaseRead();
  await expect(dialog.locator('#tr429MotherModel')).toHaveValue('yolo11n.pt');
  await returnToTrainingConfiguration(page);
  await expect(dialog.locator('.train-create-saas')).toBeVisible();
  await expect(dialog.locator('.train-create-layout')).toBeVisible();
  await expect(dialog.locator('.train-create-left')).toBeVisible();
  await expect(dialog.locator('.train-create-right')).toBeVisible();
  await expect(dialog.locator('#trainUiSummary')).toBeVisible();
  await expect(dialog.locator('.train-v3-mode-option')).toHaveCount(4);
  await expect(dialog.locator('[data-mode="full"]')).toHaveAttribute('aria-pressed', 'true');
  await expect(dialog.locator('#trainUiLabelSlot')).toBeVisible();

  await dialog.getByRole('button', {name: '选择训练素材'}).click();
  const picker = page.getByRole('dialog', {name: '选择本次训练素材'});
  await (await revealPickerAction(picker,'全选全部可用素材')).click();
  await expect(picker.locator('#trV3PickerCount')).toContainText(`已选 ${imageIds.length} 张`);
  await picker.getByRole('button', {name: '确认选择'}).click();
  await expect(dialog).toBeVisible();

  const labels = dialog.locator('#trainingLabelContractPanel');
  await expect(labels).toContainText('明火');
  await expect(labels).toContainText('烟雾');
  await expect(labels).toHaveCSS('display', 'block');
  await expect(dialog.locator('.train-ui-labels-card #trainingLabelContractPanel')).toBeVisible();
  const fire = labels.locator('input[data-training-label-code="fire"]');
  const smoke = labels.locator('input[data-training-label-code="smoke"]');
  await expect(fire).not.toBeChecked();
  await expect(smoke).not.toBeChecked();
  const vest = labels.locator('input[data-training-label-code="vest"]');
  await expect(vest).toHaveCount(0); // Active catalog label without selected GT positive.
  await fire.check();

  await dialog.locator('details.train-create-split-details > summary').click();
  await dialog.locator('#trV3Experiment').fill('35');
  await dialog.locator('#trV3Validation').fill('18');
  await dialog.locator('#tr429Priority').fill('7');
  await expect(dialog.locator('#trV3GpuPolicy')).toHaveValue('exclusive');

  await dialog.locator('[data-training-step-next]').click();
  await dialog.locator('[data-mode="custom"]').click();
  await expect(dialog.locator('#trV3ManualBatch')).toBeVisible();
  const settings = dialog.locator('#trainWorkbenchParameters');
  await settings.locator('details').filter({has:page.locator('#ts428Epoch')}).locator('summary').click();
  await settings.locator('#ts428Epoch').fill('30');
  await settings.locator('details').filter({has:page.locator('#ts428Opt')}).locator('summary').click();
  await expect(settings.locator('#ts428Lr0')).toBeDisabled();
  await settings.locator('#ts428Opt').selectOption('AdamW');
  await expect(settings.locator('#ts428Lr0')).toBeEnabled();
  for(const id of ['ts428FlipUD','ts428FlipLR','ts428Rect'])await expect(settings.locator('#'+id)).toHaveCount(1);
  await settings.locator('details').filter({has:page.locator('#ts428Cache')}).locator('summary').click();
  await settings.locator('#ts428Cache').selectOption('False');
  await expect(page.getByRole('dialog',{name:'训练配置设置'})).toHaveCount(0);
  await expect(dialog).toBeVisible();
  await dialog.locator('#trV3ManualBatch').fill('16');
  await dialog.locator('#trV3ManualWorkers').fill('4');
  await expect(dialog.locator('#trainUiSummary')).toContainText('YOLO11n');
  await expect(dialog.locator('#trainUiSummary')).toContainText('30');
  await expect(dialog.locator('#trainUiSummary')).toContainText('16');
  await expect(dialog.locator('#trainUiSummary')).toContainText('AdamW');

  await expect.poll(async () => page.evaluate(() => ({
    algorithmId: state.trainingDraft?.algorithmId,
    materials: state.trainingDraft?.materialIds || [],
    labels: state.trainingDraft?.newLabelCodes || [],
    experiment: state.trainingDraft?.experimentPercent,
    validation: state.trainingDraft?.validationPercent,
    priority: state.trainingDraft?.priority,
    strategy: state.trainingDraft?.resource?.strategy,
    device: state.trainingDraft?.resource?.device,
    gpuPolicy: state.trainingDraft?.resource?.gpuPolicy,
    epochs: state.trainingDraft?.config?.epochs,
    batch: state.trainingDraft?.resource?.batch,
    workers: state.trainingDraft?.resource?.workers,
    cache: state.trainingDraft?.resource?.cache,
    optimizer: state.trainingDraft?.config?.optimizer,
    retiredLabelMirror: Object.hasOwn(state, 'trainingLabelSelected'),
    retiredSplitMirror: Object.hasOwn(state, 'trainSplitV3'),
  }))).toEqual({
    algorithmId,
    materials: imageIds,
    labels: ['fire'],
    experiment: 35,
    validation: 18,
    priority: 7,
    strategy: 'manual',
    device: 'cpu',
    gpuPolicy: 'exclusive',
    epochs: 30,
    batch: 16,
    workers: 4,
    cache: false,
    optimizer: 'AdamW',
    retiredLabelMirror: false,
    retiredSplitMirror: false,
  });

  await page.evaluate(() => {
    state.train428AlgorithmId = 'stale-algorithm';
    state.train429Selected = new Set(['stale-material']);
    state.train428Config = {device: 'stale-device', batch: 1, workers: 0, cache: true, optimizer: 'SGD'};
    window.TrainingDraftRuntime.sync();
  });
  expect(await page.evaluate(() => ({
    algorithmId: state.trainingDraft.algorithmId,
    materials: state.trainingDraft.materialIds,
    device: state.trainingDraft.resource.device,
    batch: state.trainingDraft.resource.batch,
    optimizer: state.trainingDraft.config.optimizer,
  }))).toEqual({algorithmId, materials: imageIds, device: 'cpu', batch: 16, optimizer: 'AdamW'});
  await dialog.locator('[data-training-step-next]').click();
  await expect(dialog.locator('#trainWorkbenchConfirmation')).toContainText('尚未分配');
  await expect(dialog.getByRole('button', {name: '开始训练'})).toBeEnabled();
  expect(await dialog.getByRole('button', {name: '开始训练'}).getAttribute('data-training-submit-owner')).toBe('TrainingSubmitRuntime');

  submitted = undefined;
  await page.evaluate(async projectId => {
    await fetch(`/api/v12/projects/${projectId}/train/start`, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({algorithm_asset_id: 'raw-caller', train_image_ids: ['raw-id'], train_labels: ['raw-label']}),
    });
  }, project.id);
  await expect.poll(() => submitted).toBeTruthy();
  expect(submitted).toEqual({algorithm_asset_id: 'raw-caller', train_image_ids: ['raw-id'], train_labels: ['raw-label']});

  submitted = undefined;
  expect(await page.evaluate(() => window.submitTrain429?.__trainingSubmitRuntime === true)).toBe(true);
  await dialog.getByRole('button', {name: '开始训练'}).click();
  const negativeConfirmation=page.getByRole('dialog',{name:'确认本次训练样本',exact:true});
  await expect(negativeConfirmation).toContainText('2 张候选负样本需要人工确认');
  expect(submitted).toBeUndefined();
  await negativeConfirmation.getByRole('button',{name:'确认并创建',exact:true}).click();
  const feedback = dialog.locator('[data-training-submit-feedback]');
  await expect(feedback).toBeVisible();
  await expect(feedback).toHaveAttribute('data-tone', 'working');
  await expect(feedback).toContainText('正在提交训练任务');
  await expect(feedback).toHaveCSS('opacity', '1');
  await page.screenshot({path: visualPath('training-create-working.png'), fullPage: true});
  await expect(dialog).not.toBeVisible();
  await expect(page.locator('#toast')).toContainText('训练任务已进入后台队列');
  await page.screenshot({path: visualPath('training-create-success.png'), fullPage: true});
  await expect.poll(async () => {
    if (submitted) return 'submitted';
    const runtime = await page.evaluate(() => window.TrainingSubmitRuntime?.state?.() || null);
    const toast = await page.locator('#toast').textContent();
    if (runtime?.lastError) return `${runtime.lastStage}: ${runtime.lastError} | toast=${toast || ''}`;
    return `waiting:${runtime?.lastStage || 'none'} | toast=${toast || ''}`;
  }).toBe('submitted');

  expect(submitted.algorithm_asset_id).toBe(algorithmId);
  expect(submitted.train_image_ids).toEqual(imageIds);
  expect(submitted.train_labels).toEqual(['fire']);
  expect(submitted.experiment_percent).toBe(35);
  expect(submitted.validation_percent).toBe(18);
  expect(submitted.queue_priority).toBe(7);
  expect(submitted.training_mode).toBe('custom');
  expect(submitted.resource_strategy).toBe('manual');
  expect(submitted.device).toBe('cpu');

  expect(submitted.gpu_policy).toBe('exclusive');
  expect(submitted.epochs).toBe(30);
  expect(submitted.batch).toBe(16);
  expect(submitted.workers).toBe(4);
  expect(submitted.cache).toBe('False');
  expect(submitted.optimizer).toBe('AdamW');
  expect(submitted.framework).toBe('ultralytics');
  expect(submitted.algorithm).toBe('yolo_detect');
  expect(submitted.ai_intervention_enabled).toBe(false);
  await expect(page.locator('#toast')).toContainText('训练任务已进入后台队列');

  await page.getByRole('button', {name: /算法库/}).click();
  const secondCard = page.locator('.alg428-card', {hasText: '烟火标签算法'});
  await secondCard.getByRole('button', {name: '训练'}).click();
  const secondDialog = page.getByRole('dialog', {name: '创建训练任务'});
  await expect(secondDialog).toBeVisible({timeout: 10_000});
  await expect(secondDialog.locator('#tr429MotherModel')).toHaveValue('yolo11n.pt');
  await returnToTrainingConfiguration(page);
  await secondDialog.getByRole('button', {name: '选择训练素材'}).click();
  const secondPicker = page.getByRole('dialog', {name: '选择本次训练素材'});
  let releaseBulk;
  const bulkGate = new Promise(resolve => {releaseBulk = resolve;});
  await page.route('**/training-materials/bulk-selection', async route => {await bulkGate;await route.fallback();});
  await (await revealPickerAction(secondPicker,'全选全部可用素材')).click();
  await expect(secondPicker.getByRole('button', {name: '确认选择'})).toBeDisabled();
  releaseBulk();
  await expect(secondPicker.locator('#trV3PickerCount')).toContainText(`已选 ${imageIds.length} 张`);
  await secondPicker.getByRole('button', {name: '确认选择'}).click();

  const secondLabels = secondDialog.locator('#trainingLabelContractPanel');
  await expect(secondLabels.locator('input[data-training-label-code="fire"]')).not.toBeChecked();
  await expect(secondLabels.locator('input[data-training-label-code="smoke"]')).not.toBeChecked();
  await expect.poll(async () => page.evaluate(() => state.trainingDraft?.newLabelCodes || [])).toEqual([]);

  await page.evaluate(() => window.closeModal());
  await secondCard.getByRole('button', {name: '训练'}).click();
  const failureDialog = page.getByRole('dialog', {name: '创建训练任务'});
  await expect(failureDialog).toBeVisible();
  await expect(failureDialog.locator('#tr429MotherModel')).toHaveValue('yolo11n.pt');
  await returnToTrainingConfiguration(page);
  await page.evaluate(() => {
    window.setTrainingWorkbenchStep(3);
    document.getElementById('tr429TaskId').value = 'invalid-task-id';
    void window.TrainingSubmitRuntime.submit();
  });
  const failure = failureDialog.locator('[data-training-submit-feedback]');
  await expect(failure).toHaveAttribute('data-tone', 'error');
  await expect(failure).toContainText('训练暂不可开始');
  const blockers = page.getByRole('dialog', {name: '训练暂不可开始'});
  await expect(blockers.locator('[data-admission-code="materials"]')).toContainText('至少需要2张有效训练素材');
  await blockers.getByRole('button', {name: '返回训练配置', exact: true}).click();
  await expect(failure).toHaveCSS('opacity', '1');
  await page.screenshot({path: visualPath('training-create-failure.png'), fullPage: true});
  for (const viewport of [
    {width: 1920, height: 1080}, {width: 1440, height: 900},
    {width: 1366, height: 768}, {width: 375, height: 812},
  ]) {
    await page.setViewportSize(viewport);
    const bounds = await failure.evaluate(element => {
      const rect = element.getBoundingClientRect();
      return {left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom, pageWidth: document.documentElement.clientWidth, pageHeight: document.documentElement.clientHeight};
    });
    expect(bounds.left).toBeGreaterThanOrEqual(0);
    expect(bounds.right).toBeLessThanOrEqual(bounds.pageWidth);
    expect(bounds.top).toBeGreaterThanOrEqual(0);
    expect(bounds.bottom).toBeLessThanOrEqual(bounds.pageHeight);
  }
  await page.emulateMedia({reducedMotion: 'reduce'});
  await expect(failure).toHaveCSS('animation-name', 'none');
});
