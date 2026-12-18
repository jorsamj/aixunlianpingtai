import {test, expect} from '@playwright/test';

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
  await expect(page.locator('.app-page-actions').getByRole('button', {name: '新增存储源', exact: true})).toBeVisible();
  await expect(page.locator('.app-page-actions').getByRole('button', {name: '刷新', exact: true})).toBeVisible();
  await expect(row.getByRole('button', {name: '测试连接', exact: true})).toHaveClass(/workspace-action-secondary/);
  await expect(row.getByRole('button', {name: '编辑', exact: true})).toHaveClass(/workspace-action-secondary/);
  await page.screenshot({path: info.outputPath('experience-r2-storage-management-1440x900.png'), animations: 'disabled'});

  await row.getByRole('button', {name: '更多操作 本地隔离存储', exact: true}).click();
  await page.getByRole('menuitem', {name: '重新扫描 / 恢复', exact: true}).click();
  const dialog = page.getByRole('dialog', {name: /存储源重新扫描/});
  await expect(dialog).toBeVisible();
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
