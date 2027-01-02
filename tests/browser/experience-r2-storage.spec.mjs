import {test, expect} from '@playwright/test';
import {chromium} from 'playwright';
import {mkdtempSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';

test('R2 storage management columns and four-step rescan dialog keep safe defaults', async ({page, request}, info) => {
  test.setTimeout(120_000);
  const created = await request.post('/api/projects', {
    data: {name: '体验整改 R2 重扫隔离验收', labels: [
      {code: 'fire', display_name: '明火'}, {code: 'smoke', display_name: '烟雾'},
    ]},
  });
  expect(created.ok()).toBe(true);
  const projectId = (await created.json()).id;
  const source = {id: 'local-demo', name: '本地隔离存储', type: 'local', enabled: true, is_default: true,
    health_status: 'OK', last_checked_at: '2026-12-18T02:00:00Z', secret_configured: false, config: {root: '/controlled/demo'}};
  const taskId = 'a1b2c3d4e5f6';
  let createdTask = false;
  let accepted = false;
  const scanTask = (acceptedNow) => ({
    task_id: taskId, project_id: projectId, status: acceptedNow ? 'SUCCEEDED' : 'AWAITING_CONFIRMATION',
    accepted: acceptedNow, execution_mode: 'local', import_format: 'yolo', worker_id: 'worker-r2',
    counts: {NEW: 3, CHANGED: 1, MISSING: 2, UNCHANGED: 4, INVALID: 1},
    annotation_counts: {ANNOTATION_NEW: 4, ANNOTATION_INVALID: 1, ANNOTATION_CONFLICT: 1},
    examples: {NEW: ['incoming/new-1.jpg'], ANNOTATION_INVALID: ['incoming/new-1.jpg']},
    external_classes: [
      {class_id: 0, name: 'fire', image_count: 3, box_count: 10},
      {class_id: 1, name: 'smoke', image_count: 2, box_count: 4},
    ],
    quality: {boxes: 14, issues: {bad_box: 1}},
    applied: acceptedNow ? 3 : 0, annotation_applied: acceptedNow ? 10 : 0,
  });
  await page.route('**/api/v61/storage-sources', route => {
    if (route.request().method() !== 'GET') return route.continue();
    return route.fulfill({json: {items: [source]}});
  });
  await page.route('**/api/v62/projects/*/storage/lifecycle-summary', route => route.fulfill({json: {
    ok: true, project_id: projectId, sampled_at: '2026-12-18T02:00:00Z',
    metrics: {
      original_index_logical_bytes: {value: 102400, scope: '项目素材索引'},
      gt_index_logical_bytes: {value: 4096, scope: '正式标注索引'},
      reclaimable_logical_bytes: {value: 0, scope: '可由原服务回收的逻辑量'},
    },
  }}));
  await page.route('**/api/v64/model-artifacts/config', route => route.fulfill({json: {
    ok: true, config: {storage_source_id: 'local-demo', root_prefix: 'artifacts', auto_upload_enabled: true},
    artifact_storage: {endpoint: '', bucket: '', credential_configured: false},
  }}));
  const base = `/api/v61/projects/${projectId}`;
  await page.route(`**${base}/storage-sources/local-demo/rescans/preflight`, route => route.fulfill({json: {
    local_available: true, agent_available: false, local_supported_formats: ['images', 'yolo', 'coco', 'voc'],
    agent_supported_formats: [], eligible_nodes: [],
  }}));
  await page.route(`**${base}/storage-sources/local-demo/rescans`, route => {
    if (route.request().method() !== 'POST') return route.continue();
    createdTask = true;
    return route.fulfill({status: 202, json: scanTask(false)});
  });
  await page.route(`**${base}/storage-rescans/${taskId}`, route => route.fulfill({json: scanTask(accepted)}));
  await page.route(`**${base}/storage-rescans/${taskId}/confirm`, route => {
    accepted = true;
    return route.fulfill({status: 202, json: scanTask(true)});
  });

  await page.setViewportSize({width: 1440, height: 900});
  await page.goto(`/app/#/projects/${projectId}/storage`);
  const row = page.locator('.el-table__row').filter({hasText: '本地隔离存储'}).first();
  await expect(row).toBeVisible({timeout: 30000});
  for (const header of ['存储源名称', '类型', '容量', '状态', '操作']) {
    await expect(page.getByRole('columnheader', {name: header, exact: true})).toBeVisible();
  }
  const sourcesPanel = page.getByRole('region', {name: '素材存储', exact: true});
  await expect(sourcesPanel.getByRole('button', {name: '新增存储源', exact: true})).toBeVisible();
  await expect(sourcesPanel.getByRole('button', {name: '刷新存储源', exact: true})).toBeVisible();
  await expect(row.getByRole('button', {name: '测试连接', exact: true})).toHaveClass(/workspace-action-secondary/);
  await expect(row.getByRole('button', {name: '编辑', exact: true})).toHaveClass(/workspace-action-secondary/);
  await page.screenshot({path: info.outputPath('experience-r2-storage-management-1440x900.png'), animations: 'disabled'});

  await row.getByRole('button', {name: '更多操作 本地隔离存储', exact: true}).click();
  await page.getByRole('menuitem', {name: '重新扫描 / 恢复', exact: true}).click();
  const dialog = page.getByRole('dialog', {name: /存储源重新扫描/});
  await expect(dialog).toBeVisible();
  const panel = page.locator('.el-dialog').filter({has: page.locator('.el-dialog__title').filter({hasText: '存储源重新扫描'})});
  await expect.poll(async () => {
    const box = await panel.boundingBox();
    return box && Math.abs(box.x + box.width / 2 - 720) <= 2 && Math.abs(box.y + box.height / 2 - 450) <= 2;
  }).toBe(true);
  await expect(dialog.getByRole('heading', {name: '扫描配置', exact: true})).toBeVisible();
  await expect(dialog.getByRole('navigation', {name: '存储重扫步骤'})).toContainText('扫描配置');
  for (const name of ['差异确认', '类别映射', '应用结果']) {
    await expect(dialog.getByRole('heading', {name, exact: true})).toBeHidden();
  }
  await expect(dialog.getByRole('button', {name: '开始扫描', exact: true})).toBeEnabled({timeout: 30000});
  await page.screenshot({path: info.outputPath('experience-r2-storage-rescan-step1-config-1440x900.png'), animations: 'disabled'});

  await dialog.getByRole('button', {name: '开始扫描', exact: true}).click();
  await expect.poll(() => createdTask).toBe(true);
  await expect(dialog.getByRole('heading', {name: '差异确认', exact: true})).toBeVisible({timeout: 30000});
  await expect(dialog.getByRole('heading', {name: '扫描配置', exact: true})).toBeHidden();
  const card = dialog.locator('.rescan-section').filter({hasText: '差异确认'});
  await expect(card.getByText('新增图片', {exact: true})).toBeVisible();
  await expect(card.getByText('变化图片', {exact: true})).toBeVisible();
  await expect(card.getByText('缺失图片', {exact: true})).toBeVisible();
  await expect(card.getByText('标注异常', {exact: true})).toBeVisible();
  await expect(card.locator('.rescan-other-counts')).toHaveCount(1);
  await expect(card.locator('.rescan-other-differences')).toBeHidden();
  await card.locator('.rescan-other-counts summary').click();
  await expect(card.locator('.rescan-other-differences')).toHaveText('未变图片 4 · 异常图片 1 · 新增标注 4 · 标注冲突 1');
  const otherCountsText = await card.locator('.rescan-other-differences').innerText();
  for (const duplicated of ['新增图片', '变化图片', '缺失图片', '标注异常']) {
    expect(otherCountsText).not.toContain(duplicated);
  }
  for (const label of ['外部标注删除时清空平台标注', '覆盖与平台人工修改冲突的标注']) {
    await expect(card.locator('.el-checkbox').filter({hasText: label}).locator('input')).not.toBeChecked();
  }
  await expect(card.getByText('已确认标注质量报告', {exact: false})).toBeVisible();
  await expect(card.locator('.rescan-quality .el-checkbox input')).not.toBeChecked();
  await page.screenshot({path: info.outputPath('experience-r2-storage-rescan-step2-difference-1440x900.png'), animations: 'disabled'});

  await card.locator('.rescan-quality .el-checkbox').click();
  await expect(card.locator('.rescan-quality .el-checkbox input')).toBeChecked();
  await dialog.getByRole('button', {name: '下一步', exact: true}).click();
  await expect(dialog.getByRole('heading', {name: '类别映射', exact: true})).toBeVisible();
  const mappingCard = dialog.locator('.rescan-section').filter({hasText: '类别映射'});
  await expect(mappingCard).toContainText('fire');
  await expect(mappingCard).toContainText('smoke');
  await expect(mappingCard).toContainText('2 / 2 已映射');
  await page.screenshot({path: info.outputPath('experience-r2-storage-rescan-step3-mapping-1440x900.png'), animations: 'disabled'});

  await page.getByRole('dialog', {name: /存储源重新扫描/}).getByRole('button', {name: '确认应用', exact: true}).click();
  await expect(page.getByRole('heading', {name: '应用结果', exact: true})).toBeVisible({timeout: 30000});
  await expect(page.getByText('已应用图片项', {exact: true})).toBeVisible();
  await expect(page.getByRole('dialog', {name: /存储源重新扫描/})).toContainText('3');
  await page.screenshot({path: info.outputPath('experience-r2-storage-rescan-step4-result-1440x900.png'), animations: 'disabled'});
});

async function checkStorageEditorZoom(request, info, zoom) {
  test.setTimeout(180_000);
  const created = await request.post('/api/projects', {data: {name: `存储源弹窗真实缩放 ${zoom}`, labels: []}});
  expect(created.ok(), await created.text()).toBe(true);
  const projectId = (await created.json()).id;
  const origin = new URL((await request.get('/api/health')).url()).origin;
  const longSource = {id: 'oss-editor-long', name: '华东生产素材对象存储主源（超长名称保存在隔离夹具中）', type: 'oss', enabled: true,
    is_default: false, health_status: 'AVAILABLE', secret_configured: true,
    config: {endpoint: 'https://oss-cn-hangzhou-long-endpoint-for-storage-editor.example.invalid', bucket: 'long-bucket-name-for-editor',
      public_base_url: 'https://long-public-base-url-for-storage-editor.example.invalid', prefix: 'changlian/materials/2026/long-prefix/'}};
  const directory = mkdtempSync(join(tmpdir(), 'storage-editor-real-chrome-zoom-'));
  const edits = [];
  let context;
  try {
    context = await chromium.launchPersistentContext(join(directory, 'profile'), {channel: 'chrome', viewport: {width: 1280, height: 720}});
    const page = context.pages()[0];
    const settings = await context.newPage();
    await settings.goto('chrome://settings/appearance', {waitUntil: 'domcontentloaded'});
    await settings.evaluate(value => chrome.settingsPrivate.setDefaultZoom(value), zoom);
    await expect.poll(() => page.evaluate(() => devicePixelRatio)).toBe(zoom);
    await expect.poll(async () => Math.abs(await page.evaluate(() => innerWidth) - 1280 / zoom)).toBeLessThan(1);

    await page.route('**/api/v61/storage-sources', route => route.request().method() === 'GET'
      ? route.fulfill({json: {items: [longSource]}}) : route.continue());
    await page.route('**/api/v61/storage-sources/oss-editor-long', route => {
      if (route.request().method() !== 'PATCH') return route.continue();
      edits.push(route.request().postDataJSON());
      return route.fulfill({status: 503, json: {detail: '隔离保存失败'}});
    });
    await page.route('**/api/v62/projects/*/storage/lifecycle-summary', route => route.fulfill({json: {ok: true, project_id: projectId,
      sampled_at: '2026-12-20T03:00:00Z', metrics: {original_index_logical_bytes: {value: 102400, scope: '项目素材索引'}}}}));
    await page.route('**/api/v64/model-artifacts/config', route => route.fulfill({json: {ok: true,
      config: {storage_source_id: 'oss-editor-long', root_prefix: 'artifacts'}, artifact_storage: {endpoint: '', bucket: '', credential_configured: false}}}));

    await page.goto(`${origin}/app/#/projects/${projectId}/storage`);
    const row = page.locator('.el-table__row').filter({hasText: longSource.name}).first();
    await expect(row).toBeVisible({timeout: 30000});
    const newButton = page.getByRole('button', {name: '新增存储源', exact: true});
    const bodyOf = dialog => dialog.locator('.el-dialog__body');
    const inBody = async (dialog, locator) => {
      const body = await bodyOf(dialog).boundingBox();
      const target = await locator.boundingBox();
      expect(body).not.toBeNull(); expect(target).not.toBeNull();
      return target.y >= body.y - 1 && target.y + target.height <= body.y + body.height + 1;
    };
    const scrollTop = dialog => bodyOf(dialog).evaluate(element => element.scrollTop);

    await newButton.click();
    let dialog = page.getByRole('dialog', {name: '新增存储源', exact: true});
    await expect(dialog).toBeVisible();
    const body = bodyOf(dialog);
    await expect.poll(() => body.evaluate(element => element.clientHeight)).toBeGreaterThan(0);
    await dialog.locator('.storage-form-group').first().locator('.el-select').click();
    await page.getByRole('option', {name: '阿里云 OSS', exact: true}).click();
    await expect(dialog.getByText('访问凭据', {exact: true})).toBeVisible();
    await body.hover();
    await page.mouse.wheel(0, 3000);
    await expect.poll(() => scrollTop(dialog)).toBeGreaterThan(0);
    const firstScroll = await scrollTop(dialog);
    await dialog.locator('.el-dialog__footer').getByRole('button', {name: '取消', exact: true}).click();
    await expect(dialog).toBeHidden();

    await newButton.click();
    dialog = page.getByRole('dialog', {name: '新增存储源', exact: true});
    await expect(dialog).toBeVisible();
    await expect.poll(() => scrollTop(dialog)).toBe(0);
    const nameField = dialog.getByLabel('名称', {exact: true});
    await expect.poll(() => inBody(dialog, nameField)).toBe(true);
    const cancel = dialog.locator('.el-dialog__footer').getByRole('button', {name: '取消', exact: true});
    const save = dialog.locator('.el-dialog__footer').getByRole('button', {name: '保存', exact: true});
    await expect(cancel).toBeInViewport();
    await expect(save).toBeInViewport();
    const enabledLayout = await dialog.locator('.storage-enabled-field').evaluate(element => {
      const label = element.querySelector('.el-checkbox__label');
      const inner = element.querySelector('.el-checkbox__inner');
      if (!label || !inner) throw new Error('missing enabled checkbox layout');
      const range = document.createRange(); range.selectNodeContents(label);
      const labelRect = label.getBoundingClientRect(), boxRect = inner.getBoundingClientRect();
      return {lines: new Set([...range.getClientRects()].filter(rect => rect.width > 0).map(rect => Math.round(rect.top))).size,
        labelCenter: labelRect.top + labelRect.height / 2, boxCenter: boxRect.top + boxRect.height / 2};
    });
    expect(enabledLayout.lines).toBe(1);
    expect(Math.abs(enabledLayout.labelCenter - enabledLayout.boxCenter)).toBeLessThan(3);
    const newReopen = {bodyScrollTop: await scrollTop(dialog), nameInBody: await inBody(dialog, nameField),
      bodyHeight: await bodyOf(dialog).evaluate(element => element.clientHeight),
      bodyScrollHeight: await bodyOf(dialog).evaluate(element => element.scrollHeight),
      cancelInViewport: await cancel.evaluate(element => {const rect = element.getBoundingClientRect(); return rect.top >= 0 && rect.bottom <= innerHeight;}),
      saveInViewport: await save.evaluate(element => {const rect = element.getBoundingClientRect(); return rect.top >= 0 && rect.bottom <= innerHeight;}), enabledLayout};
    expect(newReopen.bodyScrollTop).toBe(0);
    expect(newReopen.nameInBody).toBe(true);
    expect(newReopen.cancelInViewport).toBe(true);
    expect(newReopen.saveInViewport).toBe(true);
    const pct = Math.round(zoom * 100);
    await page.screenshot({path: info.outputPath(`storage-editor-reopen-top-${pct}pct-1280x720.png`), animations: 'disabled'});
    await cancel.click();
    await expect(dialog).toBeHidden();

    const editButton = row.getByRole('button', {name: '编辑', exact: true});
    await editButton.click();
    dialog = page.getByRole('dialog', {name: '编辑存储源', exact: true});
    await expect(dialog).toBeVisible();
    await expect(dialog).toContainText('留空表示继续使用原凭据。');
    const editBody = bodyOf(dialog);
    await editBody.hover();
    await page.mouse.wheel(0, 3000);
    await expect.poll(() => scrollTop(dialog)).toBeGreaterThan(0);
    const editFirstScroll = await scrollTop(dialog);
    await dialog.locator('.el-dialog__footer').getByRole('button', {name: '取消', exact: true}).click();
    await expect(dialog).toBeHidden();

    await editButton.click();
    dialog = page.getByRole('dialog', {name: '编辑存储源', exact: true});
    await expect(dialog).toBeVisible();
    await expect.poll(() => scrollTop(dialog)).toBe(0);
    await expect.poll(() => inBody(dialog, dialog.getByLabel('名称', {exact: true}))).toBe(true);
    const editReopen = {bodyScrollTop: await scrollTop(dialog), nameInBody: true,
      bodyHeight: await bodyOf(dialog).evaluate(element => element.clientHeight),
      bodyScrollHeight: await bodyOf(dialog).evaluate(element => element.scrollHeight)};
    const editedName = '华东生产素材对象存储主源（编辑后名称保留）';
    const nameInput = dialog.getByLabel('名称', {exact: true});
    const keyInput = dialog.getByLabel('AccessKey ID', {exact: true});
    const secretInput = dialog.getByLabel('AccessKey Secret', {exact: true});
    await nameInput.fill(editedName);
    await keyInput.fill('isolated-access-key');
    await secretInput.fill('isolated-secret-value');
    await bodyOf(dialog).hover();
    await page.mouse.wheel(0, 3000);
    await expect.poll(() => scrollTop(dialog)).toBeGreaterThan(0);
    const scrollBeforeFailure = await scrollTop(dialog);
    const patchRequest = page.waitForRequest(request => request.method() === 'PATCH' && request.url().endsWith('/v61/storage-sources/oss-editor-long'));
    const editSave = dialog.locator('.el-dialog__footer').getByRole('button', {name: '保存', exact: true});
    const editSaveBounds=await editSave.boundingBox();
    await page.mouse.click(editSaveBounds.x+editSaveBounds.width/2,editSaveBounds.y+editSaveBounds.height/2);
    await patchRequest;
    await expect(dialog).toContainText('保存配置结果未知。请核对当前列表及连接状态后再操作。', {timeout: 15000});
    await expect(dialog).toBeVisible();
    expect(edits).toEqual([{name: editedName, credentials: {access_key_id: 'isolated-access-key', access_key_secret: 'isolated-secret-value'}}]);
    await expect(nameInput).toHaveValue(editedName);
    await expect(keyInput).toHaveValue('isolated-access-key');
    await expect(secretInput).toHaveValue('isolated-secret-value');
    const scrollAfterFailure = await scrollTop(dialog);
    expect(scrollAfterFailure).toBe(scrollBeforeFailure);
    await expect(dialog.locator('.el-dialog__footer').getByRole('button', {name: '保存', exact: true})).toBeEnabled();
    const geometry = {zoom, dpr: await page.evaluate(() => devicePixelRatio), innerWidth: await page.evaluate(() => innerWidth), innerHeight: await page.evaluate(() => innerHeight),
      firstOpen: {bodyScrollTopBeforeCancel: firstScroll}, newReopen, editFirstOpen: {bodyScrollTopBeforeCancel: editFirstScroll}, editReopen,
      saveFailure: {edits, name: await nameInput.inputValue(), accessKeyId: await keyInput.inputValue(), accessKeySecretPresent: (await secretInput.inputValue()) === 'isolated-secret-value',
        bodyScrollTopBefore: scrollBeforeFailure, bodyScrollTopAfter: scrollAfterFailure}};
    writeFileSync(info.outputPath(`storage-editor-${pct}pct-geometry.json`), JSON.stringify(geometry, null, 2));
    await page.screenshot({path: info.outputPath(`storage-editor-save-failure-${pct}pct-1280x720.png`), animations: 'disabled'});
    await dialog.locator('.el-dialog__footer').getByRole('button', {name: '取消', exact: true}).click();
    await expect(dialog).toBeHidden();
    await editButton.click();
    dialog = page.getByRole('dialog', {name: '编辑存储源', exact: true});
    await expect(dialog).toBeVisible();
    await expect.poll(() => scrollTop(dialog)).toBe(0);
    await expect(dialog.getByLabel('AccessKey ID', {exact: true})).toHaveValue('');
    await expect(dialog.getByLabel('AccessKey Secret', {exact: true})).toHaveValue('');
  } finally {
    await context?.close();
  }
}

for (const zoom of [1.25, 1.5]) {
  test(`B storage editor reopens at the first field and keeps a failed credential draft at real Chrome ${zoom * 100} percent zoom`, async ({request}, info) => {
    await checkStorageEditorZoom(request, info, zoom);
  });
}
