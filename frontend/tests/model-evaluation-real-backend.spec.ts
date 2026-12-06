/**
 * FINAL-2: the real Vue app against a real isolated FastAPI evaluation backend.
 *
 * Every business call in this scenario hits the real owners: the built Vue app is
 * served by the isolated server, the SEL picker freezes through the real
 * selection-union, eligibility/preview_digest/create go through ModelEvaluationService
 * and TaskRepository, the Task is claimed and executed by the real WorkerContext and
 * ModelEvaluationHandler with a deterministic predictor, the report and the original
 * image are read from that real run.
 *
 * The server is test-only (tools/test_model_evaluation_server.py): isolated temp data,
 * loopback only, admission enabled by that isolated configuration. A deterministic
 * predictor is used - this is not a real PT/GPU inference acceptance.
 */
import {createServer} from 'node:net';
import {spawn, type ChildProcess} from 'node:child_process';
import {test, expect, type Locator, type Page} from '@playwright/test';

let child: ChildProcess | undefined;
let base = process.env.MC_EVAL_ACCEPTANCE_URL || '';

async function freePort(): Promise<number> {
  const server = createServer();
  await new Promise<void>(resolve => server.listen(0, '127.0.0.1', () => resolve()));
  const port = (server.address() as {port: number}).port;
  await new Promise(resolve => server.close(resolve));
  return port;
}

async function waitForHealth(url: string): Promise<void> {
  for (let attempt = 0; attempt < 160; attempt += 1) {
    try {
      const response = await fetch(url + '/api/health');
      if (response.ok) return;
    } catch {
      // not ready yet
    }
    await new Promise(resolve => setTimeout(resolve, 250));
  }
  throw new Error('isolated evaluation server did not become healthy');
}

test.beforeAll(async () => {
  if (base) return;
  const port = await freePort();
  base = `http://127.0.0.1:${port}`;
  let stderr = '';
  child = spawn('python', ['tools/test_model_evaluation_server.py'], {
    cwd: '..', env: {...process.env, MC_EVAL_ACCEPTANCE_PORT: String(port)},
    stdio: ['ignore', 'ignore', 'pipe'],
  });
  child.stderr?.on('data', chunk => { stderr += String(chunk); });
  try {
    await waitForHealth(base);
  } catch (error) {
    throw new Error(`${String(error)}\n${stderr}`);
  }
});

test.afterAll(async () => {
  child?.kill();
  child = undefined;
});

/** Pick a model version, retrying the real gesture when the popper drops it. */
async function selectVersion(workspace: Locator, name: string) {
  const page = workspace.page();
  const tag = workspace.locator('.version-select .el-tag').filter({hasText: name}).first();
  for (let attempt = 0; attempt < 3; attempt += 1) {
    if (await tag.isVisible().catch(() => false)) return;
    await workspace.locator('.version-select').first().click();
    const option = page.locator('.el-select-dropdown:visible .el-select-dropdown__item')
      .filter({hasText: name}).first();
    await option.waitFor({state: 'visible', timeout: 5000}).catch(() => {});
    if (await option.isVisible().catch(() => false)) await option.click();
    await page.keyboard.press('Escape');
    await page.waitForTimeout(150);
  }
  await expect(tag).toBeVisible();
}

/** Tick exactly one material row (never the table's select-all checkbox). */
async function tickMaterial(picker: Locator, filename: string) {
  const row = picker.locator('.el-table__row').filter({hasText: filename}).first();
  await expect(row).toBeVisible();
  await row.locator('.el-checkbox').click();
}

async function switchSource(picker: Locator, label: string, expectFile: string) {
  const page = picker.page();
  await picker.locator('.el-select').filter({hasText: /普通素材|项目公共负样本池|当前算法负样本池/})
    .first().click();
  await page.getByRole('option', {name: label, exact: true}).click();
  await expect(picker.locator('.el-table__row').filter({hasText: expectFile}).first())
    .toBeVisible();
}

test('the browser drives a real freeze, worker run and report end to end', async ({page, request}) => {
  test.setTimeout(180_000);
  if (process.env.MC_EVAL_DEBUG) {
    page.on('response', response => {
      if (response.status() >= 400) console.log('HTTP', response.status(), response.url());
    });
    page.on('requestfailed', failed => {
      console.log('FAILED', failed.url(), failed.failure()?.errorText);
    });
  }
  await page.goto(`${base}/app/#/projects/demo/algorithms/demo-alg/versions/v1/report?tab=evaluation`);
  await expect(page.getByRole('button', {name: '新建独立评测', exact: true}).first()).toBeVisible();
  await page.getByRole('button', {name: '新建独立评测', exact: true}).first().click();
  const workspace = page.locator('.evaluation-workspace:visible').first();
  await expect(workspace).toBeVisible();
  await workspace.getByRole('textbox', {name: '评测名称'}).first().fill('隔离真实链路验收');
  await selectVersion(workspace, '验收 V1');

  // Select ten real members across the three official sources.
  await workspace.getByRole('button', {name: '选择评测素材'}).click();
  const picker = page.locator('.evaluation-material-dialog:visible').first();
  await expect(picker).toBeVisible();
  const checkboxes = picker.locator('.el-checkbox');
  await expect.poll(() => checkboxes.count()).toBeGreaterThanOrEqual(8);
  for (let index = 0; index < 8; index += 1) {
    await tickMaterial(picker, `ord-0${index}.png`);
  }
  await switchSource(picker, '项目公共负样本池', 'neg-project.png');
  await tickMaterial(picker, 'neg-project.png');
  await switchSource(picker, '当前算法负样本池', 'neg-algorithm.png');
  await tickMaterial(picker, 'neg-algorithm.png');
  await expect(picker.getByText(/已选 10 张/)).toBeVisible();
  await expect(picker.getByRole('button', {name: /确认评测素材（冻结 10 张）/})).toBeEnabled();
  await page.screenshot({path: '../test-results/vue-catalog/real-backend-picker.png',
    fullPage: true, animations: 'disabled'});
  await picker.getByRole('button', {name: /确认评测素材（冻结 10 张）/}).click();
  await expect(workspace.getByText(/已确认 10 张/)).toBeVisible();

  // Real qualification + preview_digest.
  await workspace.getByRole('button', {name: '检查素材资格'}).click();
  await expect(workspace.getByText(/已生成确认摘要/)).toBeVisible();
  await expect(workspace.locator('.count').filter({hasText: '最终可评测'})
    .locator('.count-value')).toHaveText('10');
  await expect(workspace.locator('.count').filter({hasText: '合法负样本'})
    .locator('.count-value')).toHaveText('2');
  await page.screenshot({path: '../test-results/vue-catalog/real-backend-preview.png',
    fullPage: true, animations: 'disabled'});

  // Real isolated creation through the TaskRepository.
  await workspace.getByRole('button', {name: '发起独立评测'}).click();
  const historyUrl = `${base}/api/v65/projects/demo/algorithms/demo-alg/model-evaluations`;
  await expect.poll(async () => {
    const page = await (await request.get(historyUrl)).json();
    return page.total === 1 && Boolean(page.items?.[0]?.task_id);
  }, {timeout: 30_000}).toBe(true);
  const listed = await (await request.get(historyUrl)).json();
  expect(listed.total).toBe(1);
  expect(listed.items[0].task_id).toBeTruthy();
  const evaluationId = listed.items[0].evaluation_id;
  const members = await (await request.get(
    `${base}/api/_test/evaluation/${evaluationId}/members`)).json();
  // Exactly the ten ticked members were frozen: no spare material leaked in.
  const expected = [
    'ord-00', 'ord-01', 'ord-02', 'ord-03', 'ord-04', 'ord-05', 'ord-06', 'ord-07',
    'neg-project', 'neg-algorithm',
  ].sort();
  expect([...members.image_ids].sort()).toEqual(expected);

  // The real worker executes the claimed Task, then the Task reaches success.
  const ran = await request.post(`${base}/api/_test/run-evaluation/${listed.items[0].task_id}`);
  expect(ran.ok()).toBe(true);
  expect((await ran.json()).status).toBe('SUCCEEDED');

  await workspace.getByRole('button', {name: '刷新', exact: true}).first().click();
  const history = workspace.getByRole('region', {name: '评测历史'});
  await expect(history.getByText('已完成')).toBeVisible();
  await page.screenshot({path: '../test-results/vue-catalog/real-backend-history.png',
    fullPage: true, animations: 'disabled'});

  // The report is read from the executed run, with the real original image.
  await history.getByRole('button', {name: '查看报告', exact: true}).click();
  const report = page.locator('.evaluation-report');
  await expect(report.getByRole('heading', {name: '隔离真实链路验收'})).toBeVisible();
  await expect(report.getByText('素材数量').locator('..')).toContainText('10');
  // Real metrics from the deterministic run: 8 real GT boxes, one deterministic miss
  // and two confirmed-empty materials -> TP 7 / FP 3 / FN 1.
  await expect(report.getByText('7 / 3 / 1')).toBeVisible();
  await expect(report.getByText(/全部错误样本 3 张 · 已保留可查看 3 张/)).toBeVisible();
  const sample = report.locator('.sample-grid .sample').filter({hasText: 'FN 1'}).first();
  await expect(sample.getByText('FP 1 · FN 1')).toBeVisible();
  await sample.getByRole('button', {name: /放大原图并显示 GT \/ 预测框/}).click();
  // Real GT and prediction overlays are drawn from the frozen box evidence.
  await expect.poll(() => sample.locator('.box').count(), {timeout: 15_000})
    .toBeGreaterThanOrEqual(2);
  await expect(sample.locator('.box.prediction').first()).toBeVisible();
  const natural = await sample.locator('img').evaluate((node: HTMLImageElement) => ({
    width: node.naturalWidth, height: node.naturalHeight,
  }));
  expect(natural).toEqual({width: 320, height: 240});
  await page.screenshot({path: '../test-results/vue-catalog/real-backend-report.png',
    fullPage: true, animations: 'disabled'});
});
