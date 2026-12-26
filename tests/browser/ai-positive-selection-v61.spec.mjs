import {expect, test} from '@playwright/test';
import {execFileSync} from 'node:child_process';

function image(color) {
  return execFileSync('python', ['-c', String.raw`
import io, sys
from PIL import Image
Image.new('RGB', (128, 96), sys.argv[1]).save(sys.stdout.buffer, format='PNG')
`, color]);
}

async function upload(request, projectId, name, buffer) {
  const response = await request.post(`/api/projects/${projectId}/images`, {multipart: {
    dataset_id: 'default', files: {name, mimeType: 'image/png', buffer},
  }});
  expect(response.ok(), await response.text()).toBe(true);
  return (await response.json()).uploaded[0];
}

async function annotate(request, projectId, material, label = 'part') {
  const response = await request.post(`/api/projects/${projectId}/annotations/${material.id}`, {data: {
    boxes: [{class_id: 0, label, x1: 18, y1: 16, x2: 104, y2: 78}],
    annotation_state: 'annotated', reviewed_label_codes: [label],
    expected_version: material.annotation_version, source_content_sha256: material.content_sha256,
  }});
  expect(response.ok(), await response.text()).toBe(true);
}

function requestMode(request) {
  try { return request.postDataJSON()?.mode; } catch { return undefined; }
}

test('R2 v61 positive material selection freezes across pages, edits pages/singles, and consumes one final reference', async ({page, request}, info) => {
  test.setTimeout(240_000);
  const created = await request.post('/api/projects', {data: {
    name: `v61 positive material selection ${Date.now()}`,
    labels: [{code: 'part', display_name: '零件'}, {code: 'bolt', display_name: '螺栓'}],
  }});
  expect(created.ok(), await created.text()).toBe(true);
  const projectId = (await created.json()).id;
  const modelName = `v61 selection model ${Date.now()}`;
  const model = await request.post('/api/v35/model-configs', {data: {
    name: modelName, provider_type: 'local_openai', provider_adapter: 'local_openai', model_kind: 'vlm',
    base_url: 'http://fixture.invalid', model_name: 'vision-v61', enabled: true,
  }});
  expect(model.ok(), await model.text()).toBe(true);

  const positivePng = image('#5b7fa6');
  const positives = [];
  for (let index = 1; index <= 49; index++) {
    const material = await upload(request, projectId, `v61-positive-${String(index).padStart(2, '0')}.png`, positivePng);
    await annotate(request, projectId, material, 'part');
    positives.push(material);
  }
  const materialBase = `/api/v61/projects/${projectId}/materials`;
  const pageOne = await request.get(materialBase, {params: {
    reader_view: 'true', page: '1', page_size: '48', sample_kind: 'positive',
  }});
  expect(pageOne.ok(), await pageOne.text()).toBe(true);
  const pageOneBody = await pageOne.json();
  expect(pageOneBody.total).toBe(49);
  expect(pageOneBody.total_pages).toBe(2);
  const revision = pageOneBody.repository_revision;
  expect(Number.isSafeInteger(revision)).toBe(true);

  await page.setViewportSize({width: 1280, height: 720});
  await page.goto(`/app/#/projects/${projectId}/materials?sample_kind=positive`);
  await expect(page.locator('.material-card')).toHaveCount(48);
  await expect(page.getByRole('tab', {name: '正样本', exact: true})).toHaveAttribute('aria-selected', 'true');
  await page.getByRole('button', {name: '下一页', exact: true}).click();
  await expect(page.locator('.material-card')).toHaveCount(1);
  await expect(page.locator('.material-card')).toContainText('v61-positive-49.png');
  await page.screenshot({path: info.outputPath('v61-material-cross-page-second-page-1280x720.png'), animations: 'disabled'});

  await page.getByRole('button', {name: '更多选择', exact: true}).click();
  await page.getByRole('menuitem', {name: '全选筛选结果', exact: true}).click();
  await expect(page.locator('.selection-count')).toContainText('已选 49 张');
  await page.locator('.material-card').filter({hasText: 'v61-positive-49.png'}).locator('label.el-checkbox').click();
  await expect(page.locator('.selection-count')).toContainText('已选 48 张');
  await expect(page.locator('.selection-count')).toContainText('已排除 1 张');
  await expect(page.locator('.material-card').filter({hasText: 'v61-positive-49.png'}).getByRole('checkbox')).not.toBeChecked();
  await page.screenshot({path: info.outputPath('v61-material-cross-page-full-selection-1280x720.png'), animations: 'disabled'});

  const filteredResponsePromise = page.waitForResponse(response => {
    const url = new URL(response.url());
    return response.request().method() === 'POST' && url.pathname.endsWith('/annotation-selections')
      && requestMode(response.request()) === 'filtered';
  });
  const filteredRequestPromise = page.waitForRequest(request => {
    const url = new URL(request.url());
    return request.method() === 'POST' && url.pathname.endsWith('/annotation-selections')
      && requestMode(request) === 'filtered';
  });
  await page.getByRole('button', {name: 'AI 预标注', exact: true}).click();
  const filteredResponse = await filteredResponsePromise;
  const filteredRequest = await filteredRequestPromise;
  expect(filteredResponse.status()).toBe(200);
  const filteredBody = await filteredResponse.json();
  const filteredPayload = filteredRequest.postDataJSON();
  expect(filteredPayload).toMatchObject({mode: 'filtered', expected_repository_revision: revision});
  expect(filteredPayload.filters.sample_kind).toBe('positive');
  expect(filteredPayload.excluded_image_ids).toEqual([positives[48].id]);
  expect(filteredBody).toMatchObject({project_id: projectId, count: 49, repository_revision: revision,
    excluded_count: 1, effective_count: 48, mode: 'filtered', version: 1});
  expect(filteredBody.request_id).toBe(filteredPayload.request_id);
  const baselineRef = filteredBody.selection_ref;
  expect(baselineRef).toMatch(/^trainselection_[0-9a-f]{32}$/);

  const dialog = page.getByRole('dialog', {name: '创建 AI 自动标注任务', exact: true});
  await expect(dialog).toBeVisible({timeout: 30000});
  await expect(page).toHaveURL(/material_scope=frozen/);
  const summary = dialog.locator('.create-scope-summary');
  await expect(summary).toContainText('已选 48 张');
  await expect(summary).toContainText('已排除 1 张');
  await expect(summary).toContainText('已冻结基线 49 张');
  const firstRow = dialog.locator('article').filter({hasText: 'v61-positive-01.png'});
  await expect(firstRow).toBeVisible();
  await expect(firstRow.getByRole('checkbox')).toBeChecked();
  await page.screenshot({path: info.outputPath('v61-cross-page-initial-frozen-1280x720.png'), animations: 'disabled'});

  // One explicit baseline member: cancel, inspect, then restore it.
  await firstRow.locator('.el-checkbox').click();
  await expect(firstRow.getByRole('checkbox')).not.toBeChecked();
  await expect(summary).toContainText('已选 47 张');
  await expect(summary).toContainText('已排除 2 张');
  await page.screenshot({path: info.outputPath('v61-single-exclude-1280x720.png'), animations: 'disabled'});
  await firstRow.locator('.el-checkbox').click();
  await expect(firstRow.getByRole('checkbox')).toBeChecked();
  await expect(summary).toContainText('已选 48 张');
  await expect(summary).toContainText('已排除 1 张');
  await page.screenshot({path: info.outputPath('v61-single-restore-1280x720.png'), animations: 'disabled'});

  // Group actions apply to the current page only; the other page stays selected.
  await dialog.getByRole('button', {name: '取消本页', exact: true}).click();
  await expect(summary).toContainText('已选 0 张');
  await expect(summary).toContainText('已排除 49 张');
  await expect(dialog.getByRole('checkbox', {name: 'v61-positive-01.png', exact: true})).not.toBeChecked();
  await page.screenshot({path: info.outputPath('v61-page-exclude-1280x720.png'), animations: 'disabled'});
  await dialog.getByRole('button', {name: '选本页', exact: true}).click();
  await expect(summary).toContainText('已选 48 张');
  await expect(summary).toContainText('已排除 1 张');

  // New positive material uploaded after the freeze is not auto-added. It
  // only appears after an explicit list refresh, and selecting it is a
  // deliberate addition to the original baseline.
  const extras = [];
  for (const suffix of 'ab') {
    const material = await upload(request, projectId, `v61-extra-${suffix}.png`, positivePng);
    await annotate(request, projectId, material, 'part');
    extras.push(material);
  }
  await expect(summary).toContainText('已选 48 张');
  const revisionRead = await request.get(materialBase + '/ids', {params: {
    sample_kind: 'positive', narrow: 'true', limit: '1',
  }});
  expect(revisionRead.ok(), await revisionRead.text()).toBe(true);
  const revisionAfterAdd = (await revisionRead.json()).repository_revision;
  expect(revisionAfterAdd).not.toBe(revision);

  // Switch the browse filter and explicitly add only the two matching extras.
  const query = dialog.getByRole('textbox', {name: '图片名称', exact: true});
  const queryButton = dialog.getByRole('button', {name: '查询素材', exact: true});
  await query.fill('v61-extra');
  await queryButton.click();
  await expect(dialog.locator('article')).toHaveCount(2);
  await expect(dialog.locator('article')).toContainText(['v61-extra-a.png', 'v61-extra-b.png']);
  await expect(summary).toContainText('已选 48 张');
  await expect(dialog.locator('article').getByRole('checkbox').first()).not.toBeChecked();
  await dialog.getByRole('button', {name: '选本页', exact: true}).click();
  await expect(summary).toContainText('已选 50 张');
  await expect(summary).toContainText('已排除 1 张');
  await expect(summary).toContainText('已明确追加 2 张');
  await page.screenshot({path: info.outputPath('v61-filter-explicit-add-page-1280x720.png'), animations: 'disabled'});

  // Return to the original filter page; the excluded baseline member is still
  // excluded, and re-checking it on the second page restores it without a duplicate count.
  await query.fill('v61-positive');
  await queryButton.click();
  await expect(dialog.locator('article')).toHaveCount(48);
  await dialog.getByRole('button', {name: '下一页', exact: true}).click();
  await expect(dialog.locator('article')).toHaveCount(1);
  await expect(dialog.locator('article')).toContainText('v61-positive-49.png');
  await expect(dialog.locator('article').getByRole('checkbox')).not.toBeChecked();
  await dialog.locator('article').locator('.el-checkbox').click();
  await expect(dialog.locator('article').getByRole('checkbox')).toBeChecked();
  await expect(summary).toContainText('已选 51 张');
  await expect(summary).toContainText('已排除 0 张');
  await expect(summary).toContainText('已明确追加 2 张');

  await page.getByText('模型与配置', {exact: true}).click();
  await page.getByRole('radio', {name: modelName, exact: true}).click();
  await page.getByRole('button', {name: '零件 part', exact: true}).click();
  const firstEditResponsePromise = page.waitForResponse(response => {
    const url = new URL(response.url());
    return response.request().method() === 'POST' && url.pathname.endsWith('/annotation-selections')
      && requestMode(response.request()) === 'edited';
  });
  await dialog.getByRole('button', {name: '下一步', exact: true}).click();
  const firstEditResponse = await firstEditResponsePromise;
  expect(firstEditResponse.status()).toBe(200);
  const firstEdit = await firstEditResponse.json();
  const firstEditPayload = firstEditResponse.request().postDataJSON();
  expect(firstEditPayload).toMatchObject({mode: 'edited', expected_repository_revision: revisionAfterAdd,
    previous_ref: baselineRef, excluded_image_ids: [], added_image_ids: extras.map(row => row.id)});
  expect(firstEdit).toMatchObject({project_id: projectId, previous_ref: baselineRef, count: 51,
    repository_revision: revisionAfterAdd, added_count: 2, excluded_count: 0, mode: 'edited', version: 1});
  expect(firstEdit.request_id).toBe(firstEditPayload.request_id);
  const firstFinalRef = firstEdit.selection_ref;
  await expect(dialog.getByRole('button', {name: '确认创建任务', exact: true})).toBeVisible();
  const confirmCounts = dialog.locator('.confirmation-counts');
  await expect(confirmCounts).toBeVisible();
  await expect(confirmCounts).toContainText('范围不完整 51 张');
  await page.screenshot({path: info.outputPath('v61-final-review-summary-before-change-1280x720.png'), animations: 'disabled'});

  // Going back and changing the already checked range clears that confirmation.
  // The next review must publish a different request/reference, never reuse
  // the old final reference for a changed member scope.
  await dialog.getByRole('button', {name: '上一步', exact: true}).click();
  await dialog.getByRole('button', {name: '上一步', exact: true}).click();
  await expect(summary).toContainText('已选 51 张');
  const secondPageRow = dialog.locator('article').filter({hasText: 'v61-positive-49.png'});
  await expect(secondPageRow.getByRole('checkbox')).toBeChecked();
  await secondPageRow.locator('.el-checkbox').click();
  await expect(secondPageRow.getByRole('checkbox')).not.toBeChecked();
  await expect(page.getByRole('button', {name: '确认创建任务', exact: true})).toHaveCount(0);
  await expect(summary).toContainText('已选 50 张');
  await expect(summary).toContainText('已排除 1 张');
  await page.getByText('模型与配置', {exact: true}).click();
  const secondEditResponsePromise = page.waitForResponse(response => {
    const url = new URL(response.url());
    return response.request().method() === 'POST' && url.pathname.endsWith('/annotation-selections')
      && requestMode(response.request()) === 'edited';
  });
  await dialog.getByRole('button', {name: '下一步', exact: true}).click();
  const secondEditResponse = await secondEditResponsePromise;
  expect(secondEditResponse.status()).toBe(200);
  const secondEdit = await secondEditResponse.json();
  const secondEditPayload = secondEditResponse.request().postDataJSON();
  expect(secondEditPayload).toMatchObject({mode: 'edited', expected_repository_revision: revisionAfterAdd,
    previous_ref: baselineRef, excluded_image_ids: [positives[48].id], added_image_ids: extras.map(row => row.id)});
  expect(secondEditPayload.request_id).not.toBe(firstEditPayload.request_id);
  expect(secondEdit.selection_ref).not.toBe(firstFinalRef);
  expect(secondEdit).toMatchObject({project_id: projectId, previous_ref: baselineRef, count: 50,
    repository_revision: revisionAfterAdd, added_count: 2, excluded_count: 1, mode: 'edited', version: 1});
  const finalRef = secondEdit.selection_ref;
  await expect(dialog.getByRole('button', {name: '确认创建任务', exact: true})).toBeVisible();
  await expect(dialog.locator('.confirmation-counts')).toContainText('范围不完整 50 张');
  await page.screenshot({path: info.outputPath('v61-final-review-summary-1280x720.png'), animations: 'disabled'});

  const creates = [];
  page.on('request', request => {
    const url = new URL(request.url());
    if (request.method() === 'POST' && url.pathname.endsWith('/annotation-tasks')) creates.push(request);
  });
  const createResponsePromise = page.waitForResponse(response => {
    const url = new URL(response.url());
    return response.request().method() === 'POST' && url.pathname.endsWith('/annotation-tasks');
  });
  await dialog.getByRole('button', {name: '确认创建任务', exact: true}).click();
  const createResponse = await createResponsePromise;
  expect(createResponse.status()).toBe(202);
  const task = await createResponse.json();
  expect(task.project_id).toBe(projectId);
  expect(creates).toHaveLength(1);
  const taskPayload = createResponse.request().postDataJSON();
  expect(taskPayload.selection_ref).toBe(finalRef);
  expect(taskPayload.image_ids).toEqual([]);
  expect(taskPayload).not.toHaveProperty('excluded_image_ids');
  expect(taskPayload.labels_text).toContain('part');
  await expect(page).toHaveURL(new RegExp(`/ai/tasks\\?created=${encodeURIComponent(task.id)}`));
  const accepted = await request.get(`/api/v60/projects/${projectId}/annotation-tasks/${task.id}`);
  expect(accepted.ok(), await accepted.text()).toBe(true);
  expect((await accepted.json()).id).toBe(task.id);
});

test('R2 v61 AI create page can itself freeze a positive filtered scope', async ({page, request}, info) => {
  test.setTimeout(120_000);
  const created = await request.post('/api/projects', {data: {
    name: `v61 AI create filter ${Date.now()}`,
    labels: [{code: 'part', display_name: '零件'}],
  }});
  expect(created.ok(), await created.text()).toBe(true);
  const projectId = (await created.json()).id;
  await request.post('/api/v35/model-configs', {data: {
    name: `v61 filter model ${Date.now()}`, provider_type: 'local_openai', provider_adapter: 'local_openai',
    model_kind: 'vlm', base_url: 'http://fixture.invalid', model_name: 'vision-v61', enabled: true,
  }});
  const png = image('#6c8fb5');
  const positives = [];
  for (let index = 1; index <= 3; index++) {
    const material = await upload(request, projectId, `v61-filter-${index}.png`, png);
    await annotate(request, projectId, material);
    positives.push(material);
  }
  const unannotated = await upload(request, projectId, 'v61-filter-unannotated.png', png);

  await page.setViewportSize({width: 1280, height: 720});
  await page.goto(`/app/#/projects/${projectId}/materials?sample_kind=positive`);
  await expect(page.locator('.material-card')).toHaveCount(3);
  // No full-filter selection in the library: opening AI create carries only
  // the active positive filter (through an explicit single selected item),
  // and clearing that selection leaves the freeze to the dialog.
  const firstCard = page.locator('.material-card').filter({hasText: 'v61-filter-1.png'});
  await firstCard.getByRole('button', {name: '更多操作 v61-filter-1.png', exact: true}).click();
  await page.getByRole('menuitem', {name: 'AI 预标注', exact: true}).click();
  const dialog = page.getByRole('dialog', {name: '创建 AI 自动标注任务', exact: true});
  await expect(dialog).toBeVisible({timeout: 30000});
  await expect(page).toHaveURL(/material_scope=selected/);
  await expect(dialog.getByText('已从素材库带入 1 张已选素材。筛选只改变浏览范围。', {exact: true})).toBeVisible();
  await dialog.getByRole('button', {name: '清除选择', exact: true}).click();
  const summary = dialog.locator('.create-scope-summary');
  await expect(dialog.getByRole('checkbox', {name: 'v61-filter-1.png', exact: true})).toBeEnabled();
  const freezeResponsePromise = page.waitForResponse(response => {
    const url = new URL(response.url());
    return response.request().method() === 'POST' && url.pathname.endsWith('/annotation-selections')
      && requestMode(response.request()) === 'filtered';
  });
  await dialog.getByRole('button', {name: '冻结全部筛选结果', exact: true}).click();
  const freezeResponse = await freezeResponsePromise;
  expect(freezeResponse.status()).toBe(200);
  const receipt = await freezeResponse.json();
  expect(receipt).toMatchObject({count: 3, mode: 'filtered'});
  expect(freezeResponse.request().postDataJSON().filters.sample_kind).toBe('positive');
  await expect(dialog.getByRole('checkbox', {name: 'v61-filter-1.png', exact: true})).toBeChecked();
  await expect(dialog.getByRole('checkbox', {name: 'v61-filter-2.png', exact: true})).toBeChecked();
  await expect(dialog.getByRole('checkbox', {name: 'v61-filter-3.png', exact: true})).toBeChecked();
  await expect(summary).toContainText('已选 3 张');
  await expect(summary).toContainText('已冻结基线 3 张');
  await expect(dialog.getByText(unannotated.filename, {exact: true})).toHaveCount(0);
  await page.screenshot({path: info.outputPath('v61-ai-create-inside-positive-freeze-1280x720.png'), animations: 'disabled'});

  // A second explicit freeze with a narrower filter is a replacement. It must
  // confirm first, stay unchanged on cancel, and replace only after success.
  const filterName = dialog.getByRole('textbox', {name: '图片名称', exact: true});
  await filterName.fill('v61-filter-1');
  await dialog.getByRole('button', {name: '查询素材', exact: true}).click();
  await expect(dialog.locator('article')).toHaveCount(1);
  await expect(dialog.locator('article').getByRole('checkbox')).toBeChecked();
  let replacementPrompt = '';
  const dismissPrompt = new Promise(resolve => {
    page.once('dialog', async current => {
      replacementPrompt = current.message();
      await current.dismiss();
      resolve();
    });
  });
  await dialog.getByRole('button', {name: '冻结全部筛选结果', exact: true}).click();
  await dismissPrompt;
  expect(replacementPrompt).toContain('替换');
  await expect(summary).toContainText('已选 3 张');
  await expect(summary).toContainText('已冻结基线 3 张');
  const acceptPrompt = new Promise(resolve => {
    page.once('dialog', async current => { await current.accept(); resolve(); });
  });
  const replacedResponse = page.waitForResponse(response => {
    const url = new URL(response.url());
    return response.request().method() === 'POST' && url.pathname.endsWith('/annotation-selections')
      && requestMode(response.request()) === 'filtered';
  });
  await dialog.getByRole('button', {name: '冻结全部筛选结果', exact: true}).click();
  await acceptPrompt;
  const replacementResponse = await replacedResponse;
  expect(replacementResponse.status()).toBe(200);
  expect((await replacementResponse.json()).count).toBe(1);
  await expect(summary).toContainText('已选 1 张');
  await expect(summary).toContainText('已冻结基线 1 张');

  await dialog.getByRole('button', {name: '取消', exact: true}).click();
  await expect(dialog).toBeHidden();
});
