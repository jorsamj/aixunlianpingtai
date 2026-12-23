import {test, expect} from '@playwright/test';

test('R2 algorithm library: version list, persistent conversion and shared sync dialog', async ({page, request}, info) => {
  test.setTimeout(120_000);
  const created = await request.post('/api/projects', {
    data: {name: '体验整改 R2 算法隔离验收', labels: [{code: 'fire', display_name: '明火'}]},
  });
  expect(created.ok()).toBe(true);
  const projectId = (await created.json()).id;
  const algorithm = {
    id: 'algo-r2', name: '明火检测', algorithm_type: 'yolo_ultralytics', industry: '安全生产',
    source_type: 'internal', current_version_id: 'v-r2-3', current_version: {id: 'v-r2-3', version_name: 'V3'},
    version_count: 3, map50_percent: 92.6, successful_training_count: 8, trainable: true,
    updated_at: '2026-12-17T09:30:00Z', remark: '隔离验收算法，用于检查版本操作和转换入口。',
  };
  const versions = [
    {id: 'v-r2-3', algorithm_id: 'algo-r2', version_name: 'V3', version_no: 'V3', framework: 'ultralytics',
      training_status: 'succeeded', training_job_id: 'job-r2-3', has_model: true, has_evaluation: true,
      created_at: '2026-12-17T08:00:00Z', remark: '当前版本'},
    {id: 'v-r2-2', algorithm_id: 'algo-r2', version_name: 'V2', version_no: 'V2', framework: 'ultralytics',
      training_status: 'succeeded', training_job_id: 'job-r2-2', has_model: true, has_evaluation: true,
      created_at: '2026-12-15T08:00:00Z'},
    {id: 'v-r2-1', algorithm_id: 'algo-r2', version_name: 'V1', version_no: 'V1', framework: 'ultralytics',
      training_status: 'succeeded', training_job_id: 'job-r2-1', has_model: false, has_evaluation: true,
      created_at: '2026-12-12T08:00:00Z'},
  ];
  const listUrl = `/api/v12/projects/${projectId}/algorithms`;
  await page.route('**/api/v12/projects/*/algorithms?*', route => {
    const url = new URL(route.request().url());
    return route.fulfill({json: {ok: true, project_id: projectId, items: [algorithm], total: 1, page: 1,
      page_size: 10, filter_options: {algorithm_type: [], industry: [], source_type: [], training_state: [], sort: []}, categories: []}});
  });
  await page.route('**/api/v12/projects/*/algorithms/algo-r2?*', route => {
    const url = new URL(route.request().url());
    if (url.searchParams.has('version_id')) return route.continue();
    return route.fulfill({json: {ok: true, project_id: projectId, items: versions, total: versions.length, page: 1,
      page_size: 20, algorithm, versions_deferred: false, latest_created_version: {id: 'v-r2-3', version_name: 'V3'}}});
  });
  await page.route('**/api/v42/projects/*/algorithms/algo-r2/versions/v-r2-3/deployments?*', route => route.fulfill({json: {
    ok: true, project_id: projectId, algorithm_id: 'algo-r2', version_id: 'v-r2-3',
    version: {id: 'v-r2-3', version_name: 'V3', source_type: 'internal'}, page: 1, page_size: 20, total: 2,
    has_next: false, complete: true, filter_options: {},
    items: [
      {id: 'conv-r2-1', target: 'sophon', target_name: '算能 BM1688', status: 'succeeded', stage: 'completed',
        progress: 100, created_at: '2026-12-17T09:00:00Z', source_name: 'V3 best.pt', validation_status: 'passed',
        numeric_status: 'matched', hardware_verified: false, publication_status: 'not_published', outputs: []},
      {id: 'conv-r2-2', target: 'rknn', target_name: '瑞芯微 RKNN', status: 'running', stage: 'converting',
        progress: 65, created_at: '2026-12-17T09:10:00Z', source_name: 'V3 best.pt', outputs: []},
    ],
  }}));
  let syncReads = 0;
  await page.route('**/api/v63/external-algorithm-platform/sync-operation?project_id=*', route => {
    syncReads += 1;
    return route.fulfill({json: {ok: true, operation: {operation_id: 'sync-r2-demo', project_id: projectId,
      status: 'running', sync_type: 'manual', current_phase: 'fetch_analyses', processed_products: 2,
      total_products: 5, success_count: 2, error_count: 0}}});
  });
  await page.route('**/api/v63/external-algorithm-platform/sync-history?limit=20', route => route.fulfill({json: {ok: true, items: []}}));

  const path = `/app/#/projects/${projectId}/algorithms`;
  await page.setViewportSize({width: 1440, height: 900});
  await page.goto(path);
  const card = page.locator('.algorithm-card');
  await expect(card).toHaveCount(1);
  await expect(card).toContainText('明火检测');
  await expect(page.locator('.algorithm-library-heading').getByRole('button', {name: '同步畅联云', exact: true})).toBeVisible();
  await expect(page.locator('.algorithm-library-heading').getByRole('button', {name: '新增算法', exact: true})).toBeVisible();
  await page.screenshot({path: info.outputPath('experience-r2-algorithm-library-wide-1440x900.png'), animations: 'disabled'});

  const versionRead = page.waitForResponse(response => {
    const url = new URL(response.url());
    return response.ok() && url.pathname === `${listUrl}/algo-r2` && url.searchParams.get('asset_view') === 'true';
  });
  await card.getByRole('link', {name: '明火检测', exact: true}).click();
  expect((await versionRead).ok()).toBe(true);
  const detail = page.getByRole('dialog', {name: '明火检测', exact: true});
  await expect(detail).toBeVisible();
  const rows = detail.locator('.el-table__row');
  await expect(rows).toHaveCount(3);
  for (const label of ['详情', '训练报告', '转换', '模型交付']) {
    await expect(rows.first().getByRole('button', {name: label, exact: true})).toBeVisible();
  }
  await expect(rows.first().getByRole('button', {name: '训练报告', exact: true})).toHaveClass(/workspace-action-soft/);
  for (const label of ['详情', '转换', '模型交付']) {
    await expect(rows.first().getByRole('button', {name: label, exact: true})).toHaveClass(/workspace-action-secondary/);
  }
  const operationHeader=detail.locator('.el-table__header th').last();
  await expect(operationHeader).toContainText('操作');
  expect(await operationHeader.evaluate(el=>getComputedStyle(el).textAlign)).toBe('right');
  await expect(rows.first().locator('.algorithm-version-actions')).toHaveCSS('justify-content',/end$/);
  const actionRights=await rows.locator('.algorithm-version-actions').evaluateAll(els=>els.map(el=>el.getBoundingClientRect().right));
  expect(Math.max(...actionRights)-Math.min(...actionRights)).toBeLessThan(1.5);
  await expect(rows.first().getByRole('button', {name: '版本操作：V3', exact: true})).toBeVisible();
  await expect(rows.first().getByRole('button', {name: '训练溯源', exact: true})).toHaveCount(0);
  await expect(detail.getByRole('button', {name: '创建转换', exact: true})).toHaveCount(0);
  await expect(detail).toContainText('当前版本');
  await expect(detail).toContainText('V3');
  await page.screenshot({path: info.outputPath('experience-r2-algorithm-versions-1440x900.png'), animations: 'disabled'});

  const conversionRead = page.waitForResponse(response => {
    const url = new URL(response.url());
    return response.ok() && url.pathname.includes('/algo-r2/versions/v-r2-3/deployments');
  });
  await rows.filter({hasText: 'V3'}).getByRole('button', {name: '转换', exact: true}).click();
  expect((await conversionRead).ok()).toBe(true);
  const conversion = page.getByRole('dialog', {name: '转换记录', exact: true});
  await expect(conversion).toBeVisible();
  await expect(conversion.getByRole('button', {name: '刷新', exact: true})).toBeVisible();
  await expect(conversion.getByRole('button', {name: '新建转换', exact: true})).toBeVisible();
  await expect(conversion).toContainText('算能 BM1688');
  await expect(conversion).toContainText('瑞芯微 RKNN');
  await page.screenshot({path: info.outputPath('experience-r2-conversion-records-dialog-1440x900.png'), animations: 'disabled'});
  const conversionRows=conversion.locator('.el-table__row');
  await expect(conversionRows).toHaveCount(2);
  const conversionMore=conversionRows.first().getByRole('button', {name: '更多操作：conv-r2-1', exact: true});
  await conversionMore.scrollIntoViewIfNeeded();
  await expect(conversionMore).toBeVisible();
  const conversionTable=await conversion.locator('.el-table').boundingBox();
  const conversionMoreBox=await conversionMore.boundingBox();
  expect(conversionTable && conversionMoreBox && conversionMoreBox.x >= conversionTable.x - 1
    && conversionMoreBox.x + conversionMoreBox.width <= conversionTable.x + conversionTable.width + 1).toBe(true);
  await conversionMore.click();
  const rowMenu=page.getByRole('menu').last();
  await expect(rowMenu).toBeVisible();
  await expect(rowMenu.getByRole('menuitem', {name: '查看详情', exact: true})).toBeVisible();
  await expect(rowMenu.getByRole('menuitem', {name: '任务日志', exact: true})).toBeVisible();
  const rowMenuBox=await rowMenu.boundingBox();
  const rowMenuViewport=await page.evaluate(()=>({width:innerWidth,height:innerHeight}));
  expect(rowMenuBox && rowMenuBox.x >= -1 && rowMenuBox.y >= -1 && rowMenuBox.x + rowMenuBox.width <= rowMenuViewport.width + 1
    && rowMenuBox.y + rowMenuBox.height <= rowMenuViewport.height + 1).toBe(true);
  await page.screenshot({path: info.outputPath('experience-r2-conversion-row-menu-1440x900.png'), animations: 'disabled'});
  await page.keyboard.press('Escape');
  await expect(rowMenu).toBeHidden();
  await expect(conversion).toBeVisible();
  await expect(conversionMore).toBeFocused();
  await conversionRows.first().getByRole('button', {name: '查看转换conv-r2-1详情', exact: true}).click();
  const conversionDetail=page.getByRole('dialog', {name: '转换任务详情', exact: true});
  await expect(conversionDetail).toBeVisible();
  await conversionDetail.getByRole('button', {name: '关闭', exact: true}).click();
  await expect(conversionDetail).toBeHidden();
  await expect(conversion).toBeVisible();
  await expect(conversion.getByRole('button', {name: '新建转换', exact: true})).toBeVisible();
  await conversion.getByRole('button', {name: '关闭', exact: true}).click();
  await expect(conversion).toBeHidden();
  await detail.getByRole('button', {name: '关闭', exact: true}).click();
  await expect(detail).toBeHidden();

  const syncButton = page.locator('.algorithm-library-heading').getByRole('button', {name: '同步畅联云', exact: true});
  await expect(syncButton).toBeVisible();
  await syncButton.click();
  const sync = page.getByRole('dialog', {name: '同步畅联云', exact: true});
  await expect(sync).toBeVisible();
  await expect(sync).toContainText('正在同步算法数据');
  await expect(sync).toContainText('已处理算法产品');
  await expect(sync).toContainText('2 / 5');
  await expect(sync.getByText('算法产品读取进度')).toBeVisible();
  expect(syncReads).toBeGreaterThan(0);
  await page.screenshot({path: info.outputPath('experience-r2-sync-dialog-1440x900.png'), animations: 'disabled'});
  await sync.getByRole('button', {name: '最小化', exact: true}).first().click();
  await expect(sync).toBeHidden();
  const bar = page.getByRole('button', {name: '畅联云同步任务，展开同步弹窗', exact: true});
  await expect(bar).toBeVisible();
  await expect(bar).toContainText('正在同步');
  await page.screenshot({path: info.outputPath('experience-r2-sync-minimized-bar-1440x900.png'), animations: 'disabled'});
  await bar.click();
  await expect(sync).toBeVisible();
  await expect(sync.getByRole('button', {name: '最小化', exact: true}).first()).toBeVisible();
});
