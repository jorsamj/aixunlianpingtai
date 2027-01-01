import {returnToTrainingConfiguration} from './helpers/training-admission.mjs';
import {test, expect} from '@playwright/test';

async function revealPickerAction(picker,name) {
  const button=picker.getByRole('button',{name,exact:true,includeHidden:true});
  const disclosure=button.locator('xpath=ancestor::details[1]');
  if(await disclosure.count() && !await disclosure.first().evaluate(node=>node.open)) {
    await disclosure.first().locator(':scope > summary').click();
  }
  return button;
}

async function waitForCanonicalApp(page) {
  await expect.poll(
    () => page.evaluate(() => typeof window.setPage === 'function' && typeof state !== 'undefined' && state.uiReady === true),
    {timeout: 15_000},
  ).toBe(true);
}
async function selectIsolatedTestProject(page, projectId, pageName = '算法列表') {
  await page.route('**/api/v53/bootstrap/snapshot**', async route => {
    const url = new URL(route.request().url());
    url.searchParams.set('preferred_project_id', projectId);
    await route.fallback({url: url.toString()});
  });
  await page.addInitScript(savedPage => {
    localStorage.setItem('mc_train_ui_state_v34', JSON.stringify({page: savedPage}));
  }, pageName);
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

async function seedTrainingProject(request) {
  const project = await (await request.post('/api/projects', {data: {
    name: `训练浏览器-${Date.now()}`,
    labels: [{code: 'fire', display_name: '明火'}, {code: 'smoke', display_name: '烟雾'}]
  }})).json();
  const images = [];
  for (const [name, color] of [['train-a.bmp', [190, 70, 50]], ['train-b.bmp', [80, 90, 190]], ['test.bmp', [70, 160, 90]]]) {
    const upload = await request.post(`/api/projects/${project.id}/images`, {multipart: {
      dataset_id: 'default', files: {name, mimeType: 'image/bmp', buffer: bmp(100, 80, color)}
    }});
    images.push((await upload.json()).uploaded[0]);
  }
  for (const [index, image] of images.entries()) {
    await request.post(`/api/projects/${project.id}/annotations/${image.id}`, {data: {boxes: [{
      class_id: index, label: index ? 'smoke' : 'fire', x1: 10, y1: 10, x2: 70, y2: 60
    }], expected_version: image.annotation_version, source_content_sha256: image.content_sha256}});
    await request.patch(`/api/v12/projects/${project.id}/images/${image.id}`, {data: {split: index ? 'val' : 'train'}});
  }
  const algorithm = await (await request.post(`/api/v12/projects/${project.id}/algorithms`, {data: {
    name: '烟火迭代算法', industry: '工业安全', algorithm_type: 'yolo_ultralytics', remark: ''
  }})).json();
  const listed = await (await request.get(`/api/v12/projects/${project.id}/algorithms`)).json();
  return {project, algorithm: listed.items.find(item => item.id === algorithm.algorithm.id)};
}

async function routeReadyTrainingRuntime(page, defaultSize=640) {
  await page.route('**/api/training_options**', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({targets: [{
      id: 'browser-ultralytics',
      name: 'Browser Ultralytics',
      type: 'local',
      framework: 'ultralytics',
      status: 'ready',
      algorithms: [{
        key: 'yolo_detect',
        name: 'Ultralytics Detect',
        base_model: 'yolo11n.pt',
        default_epochs: 100,
        default_imgsz: defaultSize,
        default_batch: 8,
      }],
      base_models: [{value: 'yolo11n.pt', label: 'YOLO11n 目标检测', model_status: 'FOUND'}],
    }]}),
  }));
  await page.route('**/api/system/recommendation', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({device: 'cpu', batch: 8, workers: 0}),
  }));
  await page.route('**/api/v62/training-devices', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      recommended: 'cpu',
      options: [{id: 'cpu', label: 'CPU', available: true}],
    }),
  }));
  await page.route('**/api/v62/projects/*/training-materials/compatibility', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      compatible: true, issue_count: 0, items: [], issue_counts: {},
      filtered_count: 0, next_cursor: null,
    }),
  }));
}


async function expandTrainingAdvanced(trainingDialog) {
  await trainingDialog.locator('button[data-training-step="1"]').click();
  const split = trainingDialog.locator('details.train-create-split-details');
  if (await split.count() && !(await split.evaluate(element => element.open))) {
    await split.locator(':scope > summary').click();
  }
}

async function openTrainingSettings(page, trainingDialog) {
  await trainingDialog.locator('button[data-training-step="2"]').click();
  await trainingDialog.locator('[data-mode="custom"]').click();
  await expect(trainingDialog.locator('[data-mode="custom"]')).toHaveAttribute('aria-pressed','true');
  const settings=trainingDialog.locator('#trainWorkbenchParameters');
  await expect(settings).toBeVisible();
  await expect(settings.locator('.training-parameter-group')).toHaveCount(7);
  await expect(page.getByRole('dialog',{name:'训练配置设置'})).toHaveCount(0);
  return settings;
}

async function selectAllTrainingMaterials(page, trainingDialog) {
  await trainingDialog.locator('button[data-training-step="1"]').click();
  await trainingDialog.getByRole('button', {name: '选择训练素材'}).click();
  const picker = page.getByRole('dialog', {name: '选择本次训练素材'});
  const selectAll = await revealPickerAction(picker,'全选全部可用素材');
  await expect(selectAll).toBeEnabled();
  await selectAll.click();
  await expect(picker.locator('#trV3PickerCount')).toContainText(/已选 [1-9]\d* 张/);
  await picker.getByRole('button', {name: '确认选择'}).click();
  await expect(trainingDialog.locator('.train-v3-summary')).not.toContainText('本次训练素材0 张');
}

test('training dialog exposes iteration base, stacked quality charts, and report levels', async ({page, request}) => {
  const {project} = await seedTrainingProject(request);
  await routeReadyTrainingRuntime(page);
  await selectIsolatedTestProject(page, project.id, '算法列表');
  await page.goto('/');
  await waitForCanonicalApp(page);
  await page.getByRole('button', {name: /算法库/}).click();
  const algorithmCard = page.locator('[data-algorithm-card]', {hasText: '烟火迭代算法'});
  await expect(algorithmCard.getByRole('button', {name: '报告', exact: true})).toBeVisible({timeout: 20_000});
  await algorithmCard.getByRole('button', {name: '训练'}).click();

  const trainingDialog = page.getByRole('dialog', {name: '创建训练任务'});
  await expect(trainingDialog).toBeVisible();
  await returnToTrainingConfiguration(page);
  await expect(trainingDialog.locator('.train-v3-summary')).toContainText('本次训练素材0 张');
  await expandTrainingAdvanced(trainingDialog);
  await expect(trainingDialog.locator('#trainBaseModeLabelV3')).toContainText('首次训练');
  await expect(trainingDialog.locator('#tr429MotherModel')).toBeVisible();
  await expect(trainingDialog.getByText('从本次训练素材随机抽取试验集')).toBeVisible();
  await expect(trainingDialog.locator('#trV3Experiment')).toHaveValue('20');
  const priority = trainingDialog.locator('#tr429Priority');
  await expect(priority).toHaveAttribute('type', 'number');
  await expect(priority).toHaveAttribute('min', '1');
  await expect(priority).toHaveAttribute('max', '999');
  await expect(priority).toHaveValue('50');
  await expect(trainingDialog.locator('[data-mode="full"]')).toHaveAttribute('aria-pressed', 'true');
  await expect(trainingDialog.locator('#trainUiLabelSlot')).toBeVisible();
  const settingsDialog = await openTrainingSettings(page, trainingDialog);
  const advanced = settingsDialog.locator('details').filter({has:page.locator('#ts428Lrf')});
  await expect(advanced).not.toHaveAttribute('open', '');
  await advanced.locator(':scope > summary').click();
  await expect(settingsDialog.locator('#ts428Lrf')).toBeVisible();
  await trainingDialog.locator('button[data-training-step="1"]').click();
  await selectAllTrainingMaterials(page, trainingDialog);
  await trainingDialog.getByRole('button', {name: '数据质量', exact: true}).click();

  const qualityDialog = page.getByRole('dialog', {name: '训练素材 · 数据质量'});
  await expect(qualityDialog).toBeVisible();
  await expect(qualityDialog.locator('.quality414-radar')).toBeVisible();
  await expect(qualityDialog.getByText('质量维度')).toBeVisible();
  await expect(qualityDialog.getByText('标签分布')).toBeVisible();
  await expect(trainingDialog).toBeVisible();
  await qualityDialog.locator('.quality414 .row.end .btn').click();
  await trainingDialog.getByRole('button', {name: '取消'}).click();

  await algorithmCard.getByRole('button', {name: '报告', exact: true}).click();
  await expect(page.getByRole('dialog', {name: '算法综合训练报告'})).toBeVisible();
});

test('training submit sends the selected candidate pool and configured experiment percentage', async ({page, request}) => {
  // Exercise the explicitly supported legacy synchronous confirmation contract;
  // the default creation UI now uses a single-stage background-admission consent.
  await page.addInitScript(() => {window.MC_TRAIN_ADMISSION_MODE='synchronous'});
  const {project} = await seedTrainingProject(request);
  await routeReadyTrainingRuntime(page);
  let submitted;
  await page.route(`**/api/v12/projects/${project.id}/train/start`, async route => {
    submitted = route.request().postDataJSON();
    await route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({
      ok: true,
      task: {
        task_id: submitted.task_id,
        kind: 'TRAINING',
        task_type: 'TRAINING',
        status: 'QUEUED',
        persisted_status: 'QUEUED',
        phase: 'queued',
        progress_percent: 0,
      },
    })});
  });
  await selectIsolatedTestProject(page, project.id, '算法列表');
  await page.goto('/');
  await waitForCanonicalApp(page);
  await page.getByRole('button', {name: /算法库/}).click();
  const card = page.locator('[data-algorithm-card]', {hasText: '烟火迭代算法'});
  await card.getByRole('button', {name: '训练'}).click();
  const dialog = page.getByRole('dialog', {name: '创建训练任务'});
  await expect(dialog).toBeVisible();
  await returnToTrainingConfiguration(page);
  await expect(dialog.locator('.train-v3-summary')).toContainText('本次训练素材0 张');
  await selectAllTrainingMaterials(page, dialog);
  const fireLabel = dialog.locator('[data-training-label-code="fire"]');
  await expect(fireLabel).toBeVisible();
  await fireLabel.check();
  await expandTrainingAdvanced(dialog);
  await dialog.locator('#tr429Priority').fill('0');
  await dialog.locator('button[data-training-step="3"]').click();
  await dialog.locator('.train428-footer .btn.primary').click();
  const negativeConfirmation=page.getByRole('dialog',{name:'确认本次训练样本',exact:true});
  await expect(negativeConfirmation).toContainText('2 张候选负样本需要人工确认');
  expect(submitted).toBeUndefined();
  await negativeConfirmation.getByRole('button',{name:'确认并创建',exact:true}).click();
  await expect(page.locator('#toast')).toContainText('任务优先级必须是 1~999 的整数');
  expect(submitted).toBeUndefined();
  await dialog.locator('button[data-training-step="1"]').click();
  await dialog.locator('#trV3Experiment').fill('35');
  await dialog.locator('#tr429Priority').fill('7');
  const settings = await openTrainingSettings(page, dialog);
  await settings.locator('details').filter({has:page.locator('#ts428SingleCls')}).locator(':scope > summary').click();
  await settings.locator('#ts428SingleCls').check();
  await expect(settings.locator('#ts428SingleCls')).toBeChecked();
  await expect(dialog).toBeVisible();
  const postSubmitRequests = [];
  const capturePostSubmit = request => {
    const url = new URL(request.url());
    if (url.pathname.startsWith('/api/')) postSubmitRequests.push(`${request.method()} ${url.pathname}${url.search}`);
  };
  page.on('request', capturePostSubmit);
  await dialog.locator('button[data-training-step="3"]').click();
  await dialog.locator('.train428-footer .btn.primary').click();
  await expect.poll(() => submitted).toBeTruthy();
  await expect.poll(async () => page.evaluate(() =>
    window.PlatformCore?.runtime?.trainingSubmitRuntime?.state?.().submitting ?? true
  )).toBe(false);
  page.off('request', capturePostSubmit);
  expect(postSubmitRequests.some(value =>
    value.startsWith(`GET /api/projects/${project.id}/images`)
  )).toBe(false);
  expect(postSubmitRequests.some(value =>
    value.includes('/api/v53/bootstrap/snapshot?refresh=true')
  )).toBe(false);
  expect(submitted.experiment_percent).toBe(35);
  expect(submitted.split_mode).toBe('random_test_from_training_pool');
  expect(submitted.single_cls).toBe(true);
  expect(submitted.queue_priority).toBe(7);
  expect(submitted.selected_image_ids).toBeUndefined();
  expect(submitted.train_image_ids).toHaveLength(3);
});

test('training material selection does not depend on dataset groups and supports exact batch selection', async ({page, request}) => {
  const {project, algorithm} = await seedTrainingProject(request);
  await routeReadyTrainingRuntime(page);
  await selectIsolatedTestProject(page, project.id, '算法列表');
  await page.goto('/');
  await waitForCanonicalApp(page);
  await page.getByRole('button', {name: /算法库/}).click();
  await page.evaluate(async algorithmId => {
    state.datasets = [];
    await window.startAlgorithmTraining429(algorithmId);
  }, algorithm.id);
  const dialog = page.getByRole('dialog', {name: '创建训练任务'});
  await expect(dialog).toBeVisible();
  await returnToTrainingConfiguration(page);
  await expect(dialog.locator('.train-v3-summary')).toContainText('本次训练素材0 张');

  await dialog.getByRole('button', {name: '选择训练素材'}).click();
  const picker = page.getByRole('dialog', {name: '选择本次训练素材'});
  const checks = picker.getByRole('checkbox');
  await expect(checks).toHaveCount(3);
  await expect(checks.nth(0)).not.toBeChecked();
  await expect(checks.nth(1)).not.toBeChecked();
  await expect(checks.nth(2)).not.toBeChecked();

  await checks.nth(0).evaluate(element => {
    window.__trainingPickerFirstImage = element.closest('.train-v3-card').querySelector('img');
  });
  await checks.nth(0).check();
  expect(await picker.locator('.train-v3-card').nth(0).evaluate(card => (
    card.querySelector('img') === window.__trainingPickerFirstImage
  ))).toBe(true);
  await expect(picker.locator('#trV3PickerCount')).toContainText('已选 1 张');
  await (await revealPickerAction(picker,'全部不选')).click();
  await expect(picker.locator('#trV3PickerCount')).toContainText('已选 0 张');
  await picker.getByRole('button', {name: '明火'}).click();
  const selectFiltered = picker.locator('.train-v3-batch button[onclick*="select-filtered"]');
  await expect(selectFiltered).toBeVisible();
  await selectFiltered.click();
  await expect(picker.locator('#trV3PickerCount')).toContainText('本页 1 张 · 总数按需统计 · 已选 1 张');
  await (await revealPickerAction(picker,'全选全部可用素材')).click();
  await expect(picker.locator('#trV3PickerCount')).toContainText('已选 3 张');
  await (await revealPickerAction(picker,'全部不选')).click();
  await picker.getByRole('button', {name: '确认选择'}).click();

  await expect(dialog.locator('.train-v3-summary')).toContainText('本次训练素材0 张');
  await expect(dialog.locator('.train-ui-submit')).toBeEnabled();
});

test('versioned training locks the latest version and projects the current random split', async ({page, request}) => {
  const {project, algorithm} = await seedTrainingProject(request);
  // The former POST /versions "fixture" was deliberately retired in the
  // minimal-safe-launch contract: arbitrary local .pt bytes cannot become a
  // verified training version. Prove the real write endpoint stays closed.
  const manualVersion = await request.post(
    `/api/v12/projects/${project.id}/algorithms/${algorithm.id}/versions`,
    {data: {model_name: 'unverified.pt', model_source: 'local', local_path: '/tmp/unverified.pt'}},
  );
  expect(manualVersion.status()).toBe(409);

  // This browser test owns only the read-side version projection. Supply one
  // verified, successful version through the actual GET /algorithms response,
  // without manufacturing verified lineage in the server's persistent store.
  const latestVersion = {
    id: 'latest-version', version_name: 'v3',
    model_name: 'latest-best.pt', stored_path: 'browser-fixture/latest-best.pt',
    training_status: 'SUCCEEDED', artifact_verified: true, trainable: true,
    finished_at: '2026-10-08T08:00:00Z',
  };
  await page.route(`**/api/v12/projects/${project.id}/algorithms?summary_only=true`, async route => {
    if (route.request().method() !== 'GET') return route.continue();
    const response = await route.fetch();
    expect(response.ok()).toBeTruthy();
    const body = await response.json();
    await route.fulfill({response, json: {
      ...body,
      items: (body.items || []).map(item => item.id === algorithm.id
        ? {...item, current_version_id: latestVersion.id, versions: [latestVersion]}
        : item),
    }});
  });
  await page.route(`**/algorithms/${algorithm.id}/base-resolution`, route => route.fulfill({
    json: {ok: true, project_id: project.id, algorithm_id: algorithm.id, external: false,
      creation_base: {allowed: true, version_id: latestVersion.id,
        version_name: latestVersion.version_name, file_name: latestVersion.model_name,
        path: latestVersion.stored_path, size_bytes: 2048,
        source: '本平台训练产物', artifact_verified: true,
        training_status: 'SUCCEEDED', security_status: '', pretrained_ready: false},
      effective_base_version: {version_id: latestVersion.id, version_name: latestVersion.version_name}},
  }));
  await routeReadyTrainingRuntime(page);
  await page.route(`**/api/v54/projects/${project.id}/algorithms/${algorithm.id}/iteration-base?framework=ultralytics`, async route => {
    await new Promise(resolve => setTimeout(resolve, 1200));
    await route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, base: {
      version_id: 'latest-version', version_name: 'v3', model_name: 'latest-best.pt', path: 'C:/models/latest-best.pt'
    }})});
  });
  await selectIsolatedTestProject(page, project.id, '算法列表');
  // Both startup snapshot and project GET represent the same verified
  // algorithm-version identity; a GET-only fixture leaves startup stale.
  await page.route('**/api/v53/bootstrap/snapshot**', async route => {
    const url = new URL(route.request().url());
    url.searchParams.set('preferred_project_id', project.id);
    const response = await route.fetch({url: url.toString()});
    const snapshot = await response.json();
    await route.fulfill({response, json: {
      ...snapshot,
      algorithms: (snapshot.algorithms || []).map(item => item.id === algorithm.id
        ? {...item, current_version_id: latestVersion.id, versions: [latestVersion]}
        : item),
    }});
  });
  await page.goto('/');
  await waitForCanonicalApp(page);
  await page.getByRole('button', {name: /算法库/}).click();
  const card = page.locator('[data-algorithm-card]', {hasText: '烟火迭代算法'});
  await card.getByRole('button', {name: '训练'}).click();
  const dialog = page.getByRole('dialog', {name: '创建训练任务'});
  await expect(dialog).toBeVisible();
  await returnToTrainingConfiguration(page);

  await expect(dialog.locator('.train-v3-summary')).toContainText('本次训练素材0 张');
  await expandTrainingAdvanced(dialog);
  await expect(dialog.locator('#trainBaseModeLabelV3')).toContainText('继承当前有效模型版本');
  const motherModel = dialog.locator('#tr429MotherModel');
  await expect(motherModel).toBeDisabled();
  await expect(motherModel).toContainText('latest-best.pt');
  await expect(motherModel).toHaveValue('');
  expect(await motherModel.evaluate(select => select.selectedIndex)).toBe(0);
  // The historical draft can still carry its original pretrained name. A
  // late resource refresh must not use it to deselect the inherited best.pt.
  await page.evaluate(() => {
    window.TrainingDraftRuntime.update({config: {model: 'yolo11n.pt'}});
    window.applyTrainingCreationResources();
  });
  await expect(motherModel).toContainText('latest-best.pt');
  await expect(motherModel).toHaveValue('');
  expect(await motherModel.evaluate(select => select.selectedIndex)).toBe(0);
  await dialog.locator('button[data-training-step="2"]').click();
  // Full mode is the dialog default and the product contract is 250 epochs / 800 px.
  await expect(dialog.locator('#trainModeBriefV3')).toContainText('250 Epoch');
  await expect(dialog.locator('#trainModeBriefV3')).toContainText('800 px');
  await expect(dialog.locator('.train-v3-summary')).toContainText('随机抽取');
  const settings = await openTrainingSettings(page, dialog);
  await expect(settings.locator('#ts428Model')).toHaveCount(0);
  await expect(dialog.locator('#tr429MotherModel')).toBeDisabled();
  expect(await page.evaluate(()=>state.trainingDraft.baseVersionId)).toBe(latestVersion.id);
});

test('training queue displays numeric priorities and orders each resource by priority then FIFO', async ({page, request}) => {
  const project = await (await request.post('/api/projects', {data: {
    name: `优先级队列-${Date.now()}`, labels: [{code: 'target', display_name: '目标'}]
  }})).json();
  const queuedJobs = [
    {id: 'fifo-new', asset_algorithm_name: '同级后到', status: 'queued', resource_key: 'local:cpu', resource_pool_label: 'CPU', resource_queue_position: 3, resource_queue_position_exact: true, queue_priority: 7, priority_scheme: 'lower_number_first', queued_at: '2026-08-30T10:02:00Z'},
    {id: 'highest', asset_algorithm_name: '最高优先', status: 'queued', resource_key: 'local:cpu', resource_pool_label: 'CPU', resource_queue_position: 1, resource_queue_position_exact: true, queue_priority: 1, priority_scheme: 'lower_number_first', queued_at: '2026-08-30T10:03:00Z'},
    {id: 'fifo-old', asset_algorithm_name: '同级先到', status: 'queued', resource_key: 'local:cpu', resource_pool_label: 'CPU', resource_queue_position: 2, resource_queue_position_exact: true, queue_priority: 7, priority_scheme: 'lower_number_first', queued_at: '2026-08-30T10:01:00Z'}
  ];
  await page.route(`**/api/projects/${project.id}`, async route => {
    const response = await route.fetch();
    const body = await response.json();
    await route.fulfill({response, json: {...body, jobs: queuedJobs}});
  });
  await page.route(`**/api/projects/${project.id}/jobs`, route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify(queuedJobs),
  }));
  await selectIsolatedTestProject(page, project.id, '训练任务');
  await page.goto('/');
  await waitForCanonicalApp(page);
  await expect(page.locator('.nav-project')).toHaveCount(0);
  await expect.poll(() => page.evaluate(() => state.project?.id)).toBe(project.id);
  await expect.poll(async () => page.evaluate(() => typeof window.TrainingTaskRuntime?.refresh)).toBe('function');
  await page.evaluate(async () => {
    await window.setPage?.('训练任务');
    window.PollRegistryRuntime?.clear?.('training-jobs');
    clearInterval(state.jobPollTimer);
    state.jobPollTimer = null;
    await window.TrainingTaskRuntime.refresh({render: true, force: true, source: 'browser-test'});
  });

  const rows = page.locator('.train428-table tbody tr[data-job-id]');
  await expect(rows).toHaveCount(3);
  expect(await rows.locator('td:first-child .train428-taskname b').allTextContents()).toEqual(['最高优先', '同级先到', '同级后到']);
  await expect(rows.nth(0).locator('.train428-priority-number')).toHaveText('1');
  await expect(rows.nth(1).locator('.train428-priority-number')).toHaveText('7');
  await expect(rows.nth(0)).toContainText('CPU · 队列第 1 位');
  await expect(rows.nth(2)).toContainText('CPU · 队列第 3 位');
});


test('training report shows requested epochs actual epochs stop reason and target status', async ({page, request}) => {
  const {project} = await seedTrainingProject(request);
  await page.route(`**/api/v44/projects/${project.id}/jobs/target-stop-job/report`, route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      job: {
        id: 'target-stop-job',
        asset_algorithm_name: '烟火迭代算法',
        algorithm_name: 'Ultralytics Detect',
        status: 'done',
        training_outcome: 'target_reached',
        requested_epochs: 100,
        completed_epochs: 46,
        completion_reason: 'quality_target_reached',
        completion_message: '训练提前完成：map50 达到提前完成阈值 0.900，模型产物校验通过',
        quality_gate_reason: 'map50 达到提前完成阈值 0.900',
        quality_gate: {stop_threshold: 0.9},
        elapsed_text: '10分',
        models: ['best.pt'],
      },
      report: {
        metrics: {
          'metrics/precision(B)': 0.91,
          'metrics/recall(B)': 0.90,
          'metrics/mAP50(B)': 0.905,
          'metrics/mAP50-95(B)': 0.72,
        },
        per_class: [],
        weak_labels: [],
        history: [{epoch: 45, map50: 0.89}, {epoch: 46, map50: 0.905}],
        data_summary: {
          counts: {train: 80, val: 20, train_boxes: 120, val_boxes: 30},
          quality_gate: {eval_interval: 5, metric: 'map50', stage_eval_samples: 20},
        },
        configuration: {epochs: 100, model: 'yolo11n.pt'},
        error_samples: [],
      },
    }),
  }));
  await selectIsolatedTestProject(page, project.id, '算法列表');
  await page.goto('/');
  await waitForCanonicalApp(page);
  await expect.poll(async () => page.evaluate(() => state.uiReady === true)).toBe(true);

  await page.evaluate(() => window.trainingReport425('target-stop-job'));
  const report = page.getByRole('dialog', {name: '训练报告'});
  await expect(report).toBeVisible();
  const facts = report.locator('.report425-facts');
  await expect(facts.locator('div', {hasText: '最大轮次'}).locator('b')).toHaveText('100');
  await expect(facts.locator('div', {hasText: '实际轮次'}).locator('b')).toHaveText('46');
  await expect(facts.locator('div', {hasText: '停止原因'}).locator('b')).toHaveText('达到目标指标，提前完成');
  await expect(facts.locator('div', {hasText: '目标状态'}).locator('b')).toHaveText('已达标');
});


test('training precision remains visible and canonical across all four modes',async({page,request},testInfo)=>{
  const {project}=await seedTrainingProject(request);await routeReadyTrainingRuntime(page);
  await selectIsolatedTestProject(page,project.id);await page.goto('/');await waitForCanonicalApp(page);
  await page.locator('[data-algorithm-card]',{hasText:'烟火迭代算法'}).getByRole('button',{name:'训练',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'创建训练任务'}),precision=dialog.locator('#trV3ManualPrecision');
  await expect(dialog).toBeVisible();await returnToTrainingConfiguration(page);
  await dialog.locator('button[data-training-step="2"]').click();
  await expect(precision).toBeVisible();await expect(precision).toHaveValue('auto');
  await precision.selectOption('fp32');
  for(const mode of ['quick','complex','custom','full']){
    await dialog.locator(`[data-mode="${mode}"]`).click();
    await expect(precision).toBeVisible();await expect(precision).toHaveValue('fp32');
    expect(await page.evaluate(()=>state.trainingDraft.config.precision)).toBe('fp32');
    expect(await page.evaluate(()=>state.trainingDraft.config.amp)).toBe(false);
  }
  await expect(precision.locator('option')).toHaveText(['自动 AMP（推荐）','FP16 AMP','FP32 全精度']);
  await expect(precision.locator('option[value=bf16]')).toHaveCount(0);
  await precision.scrollIntoViewIfNeeded();
  await page.screenshot({path:testInfo.outputPath('training-precision.png')});
});


test('iteration inherits actual precision and size while mode switches preserve explicit choices',async({page,request})=>{
 const {project,algorithm}=await seedTrainingProject(request);await routeReadyTrainingRuntime(page);
 await selectIsolatedTestProject(page,project.id);await page.goto('/');await waitForCanonicalApp(page);
 await page.evaluate(id=>{const a=state.algorithms.find(row=>row.id===id);a.current_version_id='isolated-prior';a.versions=[{id:'isolated-prior',version_name:'隔离迭代来源',training_status:'succeeded',artifact_verified:true,trainable:true,training_lineage:{parameters:{actual:{effective_precision:'fp32',imgsz:800}}}}]},algorithm.id);
 await page.locator('[data-algorithm-card]',{hasText:'烟火迭代算法'}).getByRole('button',{name:'训练',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'创建训练任务'});
 await expect(dialog).toBeVisible();await returnToTrainingConfiguration(page);
 await dialog.locator('button[data-training-step="2"]').click();
 await expect(dialog.locator('#trV3ManualPrecision')).toHaveValue('fp32');
 expect(await page.evaluate(()=>state.trainingDraft.config.imgsz)).toBe(800);
 for(const mode of ['quick','complex','custom','full']){await dialog.locator(`[data-mode="${mode}"]`).click();expect(await page.evaluate(()=>state.trainingDraft.config.imgsz)).toBe(800);await expect(dialog.locator('#trV3ManualPrecision')).toHaveValue('fp32')}
 await page.evaluate(()=>{state.trainingDraft.config.imgsz=640});
 await dialog.locator('[data-mode="complex"]').click();expect(await page.evaluate(()=>state.trainingDraft.config.imgsz)).toBe(640);
});

test('iteration inherited 800 keeps a real input 960 to 640 explicit choice across modes',async({page,request})=>{
 const {project,algorithm}=await seedTrainingProject(request);await routeReadyTrainingRuntime(page);
 await selectIsolatedTestProject(page,project.id);await page.goto('/');await waitForCanonicalApp(page);
 await page.evaluate(id=>{const a=state.algorithms.find(row=>row.id===id);a.current_version_id='isolated-prior';a.versions=[{id:'isolated-prior',version_name:'隔离迭代来源',training_status:'succeeded',artifact_verified:true,trainable:true,training_lineage:{parameters:{actual:{effective_precision:'fp32',imgsz:800}}}}]},algorithm.id);
 await page.locator('[data-algorithm-card]',{hasText:'烟火迭代算法'}).getByRole('button',{name:'训练',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'创建训练任务'});
 await expect(dialog).toBeVisible();await returnToTrainingConfiguration(page);
 const settings=await openTrainingSettings(page,dialog);
 await settings.locator('details').filter({has:page.locator('#ts428Size')}).locator('summary').click();
 const size=settings.locator('#ts428Size');
 await expect(size).toHaveValue('800');
 await size.fill('960');await size.blur();
 await expect.poll(()=>page.evaluate(()=>state.trainingDraft.config.imgsz)).toBe(960);
 expect(await page.evaluate(()=>state.trainingDraft.imgszSource)).toBe('user');
 await size.fill('640');await size.blur();
 await expect.poll(()=>page.evaluate(()=>state.trainingDraft.config.imgsz)).toBe(640);
 expect(await page.evaluate(()=>state.trainingDraft.imgszSource)).toBe('user');
 for(const mode of ['full','quick','complex']){
  await dialog.locator(`[data-mode="${mode}"]`).click();
  expect(await page.evaluate(()=>state.trainingDraft.config.imgsz)).toBe(640);
  expect(await page.evaluate(()=>state.trainingDraft.imgszSource)).toBe('user');
 }
});


test('first training still adopts actual algorithm default when no inherited size exists',async({page,request})=>{
 const {project}=await seedTrainingProject(request);await routeReadyTrainingRuntime(page,1280);
 await selectIsolatedTestProject(page,project.id);await page.goto('/');await waitForCanonicalApp(page);
 await page.locator('[data-algorithm-card]',{hasText:'烟火迭代算法'}).getByRole('button',{name:'训练',exact:true}).click();
 await expect(page.getByRole('dialog',{name:'创建训练任务'})).toBeVisible();
 await returnToTrainingConfiguration(page);
 await expect.poll(()=>page.evaluate(()=>state.trainingDraft.config.imgsz)).toBe(1280);
});
