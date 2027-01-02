import {test, expect} from '@playwright/test';

test('quality centre keeps its own record behind task and version report dialogs', async ({page, request}, info) => {
  test.setTimeout(120_000);
  const created = await request.post('/api/projects', {data: {name: '补充体验质量报告隔离验收'}});
  expect(created.ok()).toBe(true);
  const projectId = (await created.json()).id;
  const task = {task_id: 'q-task', project_id: projectId, kind: 'TRAINING', status: 'SUCCEEDED',
    algorithm_name: '质量报告算法', algorithm_id: 'q-alg', version_id: 'q-ver', report_job_id: 'q-job'};
  await page.route('**/api/v53/bootstrap/snapshot?*', route => route.fulfill({json: {
    ok: true, project: {id: projectId}, material_summary: {total: 2, annotated: 1, boxes: 4},
    generated_at: '2026-12-18T06:00:00Z',
  }}));
  await page.route('**/api/v62/projects/*/tasks?*', route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/summary')) return route.fallback();
    return route.fulfill({json: {ok: true, project_id: projectId, items: [task], next_cursor: null, filter_options: {}}});
  });
  await page.route('**/api/v44/projects/*/jobs/q-job/report?*', route => route.fulfill({json: {
    ok: true, project_id: projectId, job_id: 'q-job', algorithm_id: 'q-alg', version_id: 'q-ver',
    state: 'AVAILABLE', source: 'DURABLE_FINALIZED', history: [],
    result: {status: 'succeeded', completion_reason: 'completed', final_epoch: 1, best_epoch: 1},
  }}));
  await page.route('**/api/v12/projects/*/algorithms/q-alg?*', route => route.fulfill({json: {
    ok: true, project_id: projectId, algorithm: {id: 'q-alg', name: '质量报告算法'},
    version: {id: 'q-ver', algorithm_id: 'q-alg', version_name: 'V1', training_job_id: 'q-job'},
    artifacts: {items: [], total: 0, truncated: false},
  }}));

  await page.setViewportSize({width: 1440, height: 900});
  await page.goto(`/app/#/projects/${projectId}/quality?tab=training`);
  const row = page.getByRole('row').filter({hasText: '质量报告算法'});
  await expect(row).toBeVisible({timeout: 30000});
  const taskReport = row.getByRole('button', {name: '训练报告与评测', exact: true});
  await taskReport.click();
  const report = page.getByRole('dialog', {name: '训练报告与评测', exact: true});
  await expect(report).toBeVisible();
  await expect(page).toHaveURL(/\/quality\?tab=training&report=q-job/);
  await expect(report.getByRole('region', {name: '训练报告', exact: true})).toBeVisible({timeout: 30000});
  await page.screenshot({path: info.outputPath('experience-r2-quality-centre-report-dialog-1440x900.png'), animations: 'disabled'});

  await page.reload();
  await expect(report).toBeVisible({timeout: 30000});
  await report.getByRole('button', {name: '关闭', exact: true}).click();
  await expect(report).toBeHidden();
  await expect(page).toHaveURL(/\/quality\?tab=training$/);

  const fp = row.getByRole('button', {name: 'FP 误检', exact: true});
  await fp.click();
  await expect(report).toBeVisible();
  await expect(page).toHaveURL(/report_version=q-ver/);
  await expect(page).toHaveURL(/view=samples/);
  await expect(page).toHaveURL(/issue=fp/);
  await report.getByRole('button', {name: '关闭', exact: true}).click();
  await expect(report).toBeHidden();
  await expect(page).toHaveURL(/\/quality\?tab=training$/);
  await expect(fp).toBeFocused();
});
