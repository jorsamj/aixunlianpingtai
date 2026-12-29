import {test, expect} from '@playwright/test';
import {execFileSync, spawn} from 'node:child_process';
import {mkdtempSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createServer} from 'node:net';

const JPEG = Buffer.from('/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAoHBwgHBgoICAgLCgoLDhgQDg0NDh0VFhEYIx8lJCIfIiEmKzcvJik0KSEiMEExNDk7Pj4+JS5ESUM8SDc9Pjv/2wBDAQoLCw4NDhwQEBw7KCIoOzs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozv/wAARCADwAUADASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwD1CiiitDMKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooA//2Q==', 'base64');

function freePort() {
  return new Promise(resolve => {
    const socket = createServer();
    socket.listen(0, '127.0.0.1', () => {
      const {port} = socket.address();
      socket.close(() => resolve(port));
    });
  });
}
async function startIsolated(env) {
  const port = await freePort();
  const origin = `http://127.0.0.1:${port}`;
  const child = spawn('python', ['-m', 'uvicorn', 'app:app', '--host', '127.0.0.1',
    '--port', String(port), '--log-level', 'info'], {env, stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true});
  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('isolated server startup timeout')), 40000);
    child.once('exit', code => { clearTimeout(timer); reject(new Error(`isolated server exited ${code}`)); });
    const onData = chunk => { if (String(chunk).includes('Uvicorn running on')) { clearTimeout(timer); resolve(); } };
    child.stdout.on('data', onData);
    child.stderr.on('data', onData);
  });
  return {origin, child};
}
async function newProject(request, origin, name) {
  return (await request.post(origin + '/api/projects', {
    data: {name, labels: [{code: 'fire', display_name: '明火'}]},
  })).json();
}
function files(count, prefix = 'upload') {
  return Array.from({length: count}, (_, index) => ({
    name: `${prefix}-${String(index).padStart(3, '0')}.jpg`, mimeType: 'image/jpeg', buffer: JPEG,
  }));
}
async function openUpload(page, origin, projectId) {
  await page.goto(`${origin}/app/#/projects/${projectId}/materials`);
  await page.getByRole('button', {name: '上传素材', exact: true}).click({timeout: 15000});
  const upload = page.getByRole('dialog', {name: '上传素材', exact: true});
  await expect(upload).toBeVisible({timeout: 30000});
  await expect(upload.getByRole('tab', {name: '图片上传'})).toHaveAttribute('aria-selected', 'true');
  await expect(page.locator('.uppy-Dashboard')).toBeVisible({timeout: 45000});
  await expect(page.locator('.uppy-Dashboard input[type=file]').first()).toBeAttached();
}
async function chooseAndUpload(page, rows) {
  await page.locator('.uppy-Dashboard input[type=file]').first().setInputFiles(rows);
  const upload = page.locator('.uppy-StatusBar-actionBtn--upload');
  await expect(upload).toBeVisible({timeout: 15000});
  await upload.click();
}
const session = page => page.evaluate(() => {
  const key = Object.keys(localStorage).find(name => name.startsWith('material-upload-session:'));
  return key ? JSON.parse(localStorage.getItem(key)) : null;
});

test('native Vue uploads five images through the original request_id runtime and confirmation owner', async ({page, request}, info) => {
  test.setTimeout(180_000);
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-native-upload-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child} = await startIsolated(env);
  const external = [];
  const uploadPosts = [], poolPosts = [];
  page.on('request', req => {
    const url = new URL(req.url());
    if (req.method() === 'POST' && /^\/api\/projects\/[^/]+\/images$/.test(url.pathname)) uploadPosts.push(req);
    if (req.method() === 'POST' && url.pathname.endsWith('/negative-pool/members')) poolPosts.push(req);
    if (!['http:', 'https:'].includes(url.protocol)) return;
    if (url.hostname !== '127.0.0.1' && url.hostname !== 'localhost') external.push(url.href);
  });
  try {
    const project = await newProject(request, origin, '原生图片上传');
    await openUpload(page, origin, project.id);
    const sample = execFileSync('python', ['-c', `
from PIL import Image, ImageDraw
import sys
image = Image.new("RGB", (96, 64), "#bccad5")
draw = ImageDraw.Draw(image)
draw.rectangle((0, 38, 96, 64), fill="#687b84")
draw.rectangle((7, 8, 28, 38), fill="#455e73", outline="#d9e3ea")
draw.rectangle((68, 8, 89, 38), fill="#455e73", outline="#d9e3ea")
draw.rectangle((36, 32, 61, 52), fill="#c59249", outline="#6e4927")
image.save(sys.stdout.buffer, "JPEG")
`]);
    await chooseAndUpload(page, files(5).map(file=>({...file,buffer:sample})));
    await expect(page.getByText(/服务器已确认 5 \/ 5 张/)).toBeVisible({timeout: 90000});
    await expect(page.locator('.upload-confirmation')).toContainText('等待处理', {timeout: 30000});
    await expect(page.locator('.upload-confirmation .uc-summary')).toContainText(/等待处理\s*5\s*张/);
    await expect(page.locator('.upload-confirmation .uc-card img').first()).toHaveJSProperty('complete', true);
    expect(await page.locator('.upload-confirmation .uc-card img').first().evaluate(image => image.naturalWidth)).toBeGreaterThan(0);
    await page.screenshot({path:info.outputPath('confirmed-upload-receipt.png'),animations:'disabled'});
    await expect(page.locator('.uppy-Dashboard')).toBeHidden();
    await expect(page.locator('.upload-progress')).toHaveCount(0);
    await expect(page.getByText(/原上传请求尚未核验/)).toHaveCount(0);
    const stored = await session(page);
    expect(stored.status).toBe('SUCCEEDED');
    expect(stored.requestIds).toHaveLength(1);
    expect(stored.batchIds).toEqual([stored.requestIds[0]]);
    const receipt = await (await request.get(
      `${origin}/api/v55/projects/${project.id}/upload-batches/${stored.requestIds[0]}`)).json();
    expect(receipt.upload_request_status).toBe('SUCCEEDED');
    expect(receipt.items).toHaveLength(5);
    const list = await (await request.get(
      `${origin}/api/v61/projects/${project.id}/materials?reader_view=true&page=1&page_size=48`)).json();
    expect(list.total).toBe(5);
    const ids = receipt.items.map(item => item.image?.id || item.image_id).sort();
    expect(ids).toEqual(list.items.map(item => item.id).sort());
    await page.getByRole('button', {name: '查看已上传素材（5 张）', exact: true}).click();
    await expect(page).toHaveURL(new RegExp(`/projects/${project.id}/materials$`));
    await expect(page.getByText(/已选 5 张/)).toBeVisible({timeout: 30000});
    for (const item of list.items)
      await expect(page.getByRole('checkbox', {name: `选择 ${item.filename}`})).toBeChecked();
    const poolPath = `${origin}/app/#/projects/${project.id}/materials/algorithm-negative-pool`;
    const selectionSummary = page.waitForResponse(response => response.request().method() === 'POST' &&
      new URL(response.url()).pathname.endsWith('/annotation-selections/summary'));
    await page.goto(poolPath);
    const summary = await selectionSummary;
    expect(summary.ok()).toBe(true);
    expect(summary.request().postDataJSON().image_ids.sort()).toEqual(ids);
    expect(await summary.json()).toMatchObject({count:5, repository_revision:list.repository_revision});
    await expect(page.getByTestId('pool-inherited-selection')).toHaveText('素材库已选 5 张');
    await page.getByRole('button', {name:'返回素材库', exact:true}).click();
    await expect(page.getByText(/已选 5 张/)).toBeVisible();
    const viewports = process.env.MC_PC_LAYOUT_ONLY === '1' ? [[1440,900]] : [[390,844],[1440,900]];
    for (const [width,height] of viewports) {
      await page.setViewportSize({width,height});
      if (width === 390) {
        const images = page.locator('.material-results .material-card img');
        await expect(images.first()).toBeInViewport({ratio:0.15});
        await expect(images.nth(1)).toBeInViewport({ratio:0.15});
        await expect.poll(() => images.first().evaluate(img => img.naturalWidth)).toBeGreaterThan(0);
        await expect(page.getByRole('button', {name:'删除所选 5 张',exact:true})).toBeVisible();
        await page.evaluate(() => window.scrollTo(0,0));
      }
      await page.screenshot({path:info.outputPath(`materials-uploaded-${width}x${height}.png`),animations:'disabled'});
    }
    const estimate = page.waitForRequest(req => req.method() === 'POST' &&
      new URL(req.url()).pathname.endsWith('/material-batches/estimate'));
    await page.getByRole('button', {name:'删除所选 5 张', exact:true}).click();
    expect((await estimate).postDataJSON().selection_spec.image_ids.sort()).toEqual(ids);
    const algorithmName = '五张素材范围核对';
    const created = await request.post(`${origin}/api/v12/projects/${project.id}/algorithms`,
      {data:{name:algorithmName, algorithm_type:'yolo_ultralytics'}});
    expect(created.ok()).toBe(true);
    const algorithmId = (await created.json()).algorithm.id;
    const poolApi = `${origin}/api/v61/projects/${project.id}/negative-pool`;
    const scopedPool = `${poolApi}?membership_scope=algorithm&algorithm_id=${algorithmId}`;
    const before = await (await request.get(scopedPool)).json();
    await page.goto(poolPath);
    await page.getByRole('button',{name:'选择算法',exact:true}).click();
    await page.getByRole('button',{name:algorithmName,exact:true}).click();
    await expect(page.getByTestId('pool-inherited-selection')).toHaveText('素材库已选 5 张');
    await page.getByRole('button',{name:'加入已选素材',exact:true}).click();
    await page.getByRole('button',{name:'确认加入',exact:true}).click();
    await expect(page.getByRole('checkbox',{name:/^选择池素材 /})).toHaveCount(5);
    expect(poolPosts).toHaveLength(1);
    const packet = poolPosts[0].postDataJSON();
    expect(packet).toMatchObject({action:'add',algorithm_id:algorithmId,expected_revision:before.negative_pool_revision});
    expect(packet.image_ids.sort()).toEqual(ids);
    const operation = await request.get(`${poolApi}/operations/${packet.operation_id}?algorithm_id=${algorithmId}`);
    expect(operation.ok()).toBe(true);
    expect(await operation.json()).toMatchObject({operation_id:packet.operation_id,added:5});
    const after = await (await request.get(scopedPool)).json();
    expect(after.items.map(item=>item.id).sort()).toEqual(ids);
    for (const item of list.items) {
      const card = page.locator('.pool-grid article').filter({hasText:item.filename});
      await expect(card).toBeVisible();
      await expect(card.getByRole('checkbox',{name:`选择池素材 ${item.filename}`})).not.toBeChecked();
    }
    await page.screenshot({path:info.outputPath('five-confirmed-algorithm-members-1440x900.png'),animations:'disabled'});
    expect(uploadPosts).toHaveLength(1);
    expect(external).toEqual([]);
  } finally { child.kill(); }
});

test('the native image uploader shows one untallied progress bar until the original response arrives', async ({page, request}, info) => {
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-native-upload-pending-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child} = await startIsolated(env);
  let release;
  const gate = new Promise(resolve => { release=resolve; });
  try {
    const project = await newProject(request, origin, '图片回执延迟');
    let serverResponse;
    await page.route(`**/api/projects/${project.id}/images`, async route => {
      serverResponse = await route.fetch();
      await gate;
      await route.fulfill({response:serverResponse}).catch(() => {});
    });
    await openUpload(page, origin, project.id);
    await chooseAndUpload(page, files(2, 'pending'));
    await expect.poll(() => serverResponse?.status()).toBe(200);
    const progress=page.getByRole('progressbar', {name:'服务端确认进度'});
    await expect(progress).toBeVisible();
    await expect(progress).toHaveAttribute('aria-valuenow','0');
    await expect(page.locator('.uppy-StatusBar')).toBeVisible();
    await expect(page.locator('.uppy-StatusBar-progress')).toBeHidden();
    await expect(page.locator('.uppy-StatusBar-status')).toBeHidden();
    await expect(page.locator('.uppy-Dashboard')).toBeVisible();
    await expect(page.locator('.upload-progress').getByRole('status')).toContainText(/正在上传图片|正在确认上传结果/);
    await expect(page.locator('.upload-progress')).toContainText('服务器已确认 0 / 2 张');
    await expect(page.locator('.upload-result')).toHaveCount(0);
    await page.screenshot({path:info.outputPath('waiting-for-upload-response.png'),animations:'disabled'});
    release();
    await expect(page.locator('.upload-result')).toHaveText('服务器已确认 2 / 2 张 · 成功 2 · 失败 0');
    await expect(progress).toHaveCount(0);
    await expect(page.getByRole('heading',{name:'确认素材用途'})).toBeVisible();
    await expect(page.getByRole('button',{name:'继续处理上传确认'})).toHaveCount(0);
  } finally {
    release();
    child.kill();
  }
});

test('a partially failed server batch keeps the confirmed successes and exposes failures', async ({page, request}) => {
  test.setTimeout(180_000);
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-native-upload-fail-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child} = await startIsolated(env);
  try {
    const project = await newProject(request, origin, '原生图片部分失败');
    await openUpload(page, origin, project.id);
    await chooseAndUpload(page, [...files(2, 'good'), {name: 'bad.jpg', mimeType: 'image/jpeg',
      buffer: Buffer.from('this is not a real image')}]);
    await expect(page.getByText(/服务器已确认 3 \/ 3 张/)).toBeVisible({timeout: 90000});
    await expect(page.getByText(/失败 1/).first()).toBeVisible();
    await expect(page.locator('.failed')).toContainText('bad.jpg');
    await page.getByRole('button', {name: '重试失败文件', exact: true}).click();
    await expect(page.locator('.uppy-Dashboard')).toBeVisible({timeout: 30000});
    await expect(page.getByText(/仅允许重试服务器已确认失败的文件名/)).toBeVisible();
    await expect(page.locator('.upload-confirmation')).toContainText('bad.jpg');
    const stored = await session(page);
    expect(stored.failed).toBe(1);
    const receipt = await (await request.get(
      `${origin}/api/v55/projects/${project.id}/upload-batches/${stored.requestIds[0]}`)).json();
    expect(receipt.items).toHaveLength(2);
    expect(receipt.upload_failed).toHaveLength(1);
    expect(receipt.upload_failed[0].name).toBe('bad.jpg');
  } finally { child.kill(); }
});

test('a lost upload response is recovered by the original request_id without a second upload', async ({page, request}) => {
  test.setTimeout(180_000);
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-native-upload-recover-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child} = await startIsolated(env);
  try {
    const project = await newProject(request, origin, '原生图片响应丢失');
    let posts = 0, receipts = 0;
    page.on('request', req => {
      const url = new URL(req.url());
      if (req.method() === 'POST' && url.pathname === `/api/projects/${project.id}/images`) posts += 1;
      if (req.method() === 'GET' && url.pathname.includes('/upload-batches/')) receipts += 1;
    });
    let dropped = false;
    await page.route('**/api/projects/*/images', async route => {
      if (dropped) return route.continue();
      dropped = true;
      await route.fetch();
      return route.abort();
    });
    await openUpload(page, origin, project.id);
    await chooseAndUpload(page, files(3, 'recover'));
    await expect(page.getByText(/服务器已确认 3 \/ 3 张/)).toBeVisible({timeout: 120000});
    await expect(page.getByText(/失败 0/).first()).toBeVisible();
    await expect(page.locator('.uppy-Dashboard')).toBeHidden();
    await expect(page.locator('.upload-progress')).toHaveCount(0);
    await expect(page.locator('.upload-confirmation')).toContainText('等待处理', {timeout: 30000});
    expect(posts).toBe(1);
    expect(receipts).toBeGreaterThanOrEqual(1);
    const list = await (await request.get(
      `${origin}/api/v61/projects/${project.id}/materials?reader_view=true&page=1&page_size=48`)).json();
    expect(list.total).toBe(3);
    const stored = await session(page);
    expect(stored.status).toBe('SUCCEEDED');
    expect(stored.requestIds).toHaveLength(1);
  } finally { child.kill(); }
});

test('switching projects never shows the previous project upload progress', async ({page, request}) => {
  test.setTimeout(180_000);
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-native-upload-switch-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child} = await startIsolated(env);
  try {
    const first = await newProject(request, origin, '上传项目一');
    const second = await newProject(request, origin, '上传项目二');
    await openUpload(page, origin, first.id);
    await chooseAndUpload(page, files(1, 'first'));
    await expect(page.getByText(/服务器已确认 1 \/ 1 张/)).toBeVisible({timeout: 90000});
    await expect(page.getByRole('button', {name: '查看已上传素材（1 张）', exact: true})).toBeVisible();

    await page.goto(`${origin}/app/?switch=${second.id}#/projects/${second.id}/materials/upload`);
    await expect(page.locator('.uppy-Dashboard')).toBeVisible({timeout: 45000});
    await expect(page.locator('.upload-progress')).toHaveCount(0);
    await expect(page.getByText(/服务器已确认 1 \/ 1 张/)).toHaveCount(0);
    await expect(page.getByRole('button', {name: /查看已上传素材/})).toHaveCount(0);
    const sessions = await page.evaluate(() => Object.keys(localStorage)
      .filter(key => key.startsWith('material-upload-session:')));
    expect(sessions).toHaveLength(1);
    expect(sessions[0]).toContain('material-upload-session:v2:');
    expect(sessions[0]).toContain(first.id);
  } finally { child.kill(); }
});

test('two tabs of the same account and project cannot upload over each other', async ({page, context, request}) => {
  test.setTimeout(240_000);
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-native-upload-tabs-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child} = await startIsolated(env);
  let second;
  try {
    const project = await newProject(request, origin, '双标签页上传');
    await page.route('**/api/projects/*/images', async route => {
      await new Promise(resolve => setTimeout(resolve, 800));
      return route.continue();
    });
    await openUpload(page, origin, project.id);
    await page.locator('.uppy-Dashboard input[type=file]').first().setInputFiles(files(65, 'tab-a'));
    second = await context.newPage();
    let secondPosts = 0;
    second.on('request', req => {
      const url = new URL(req.url());
      if (req.method() === 'POST' && url.pathname === `/api/projects/${project.id}/images`) secondPosts += 1;
    });
    await openUpload(second, origin, project.id);
    await second.locator('.uppy-Dashboard input[type=file]').first().setInputFiles(files(1, 'tab-b'));
    const firstUpload = page.locator('.uppy-StatusBar-actionBtn--upload');
    await expect(firstUpload).toBeVisible({timeout: 15000});
    await firstUpload.click();
    const secondUpload = second.locator('.uppy-StatusBar-actionBtn--upload');
    await expect(secondUpload).toBeVisible({timeout: 15000});
    await secondUpload.click();
    await expect(second.getByText(/另一个标签页正在/)).toBeVisible({timeout: 30000});
    expect(secondPosts).toBe(0);
    await expect(page.getByText(/服务器已确认 65 \/ 65 张/)).toBeVisible({timeout: 180000});
  } finally {
    await second?.close().catch(() => {});
    child.kill();
  }
});

test('a second tab without a completed batch cannot offer fresh while another upload owns the identity', async ({page, context, request}) => {
  test.setTimeout(240_000);
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-native-upload-fresh-tabs-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child} = await startIsolated(env);
  let second;
  let releaseFirstRequest;
  try {
    const project = await newProject(request, origin, '双标签清除保护');
    let signalFirstRequest;
    const firstRequestStarted = new Promise(resolve => { signalFirstRequest = resolve; });
    const firstRequestHeld = new Promise(resolve => { releaseFirstRequest = resolve; });
    let heldFirstRequest = false;
    await page.route('**/api/projects/*/images', async route => {
      if (route.request().method() !== 'POST') return route.continue();
      if (!heldFirstRequest) {
        heldFirstRequest = true;
        signalFirstRequest();
        await firstRequestHeld;
      }
      return route.continue();
    });
    await openUpload(page, origin, project.id);
    await page.locator('.uppy-Dashboard input[type=file]').first().setInputFiles(files(65, 'fresh-a'));
    second = await context.newPage();
    await openUpload(second, origin, project.id);
    const start = page.locator('.uppy-StatusBar-actionBtn--upload');
    await expect(start).toBeVisible({timeout: 15000});
    await start.click();
    await firstRequestStarted;
    await expect.poll(()=>page.evaluate(()=>Object.entries(localStorage)
      .filter(([key])=>key.startsWith('material-upload-session:v2:'))
      .some(([,value])=>{try{return JSON.parse(value).status==='UPLOADING'}catch{return false}}))).toBe(true);
    await expect(second.getByRole('button', {name: '再选一批', exact: true})).toHaveCount(0);
    const stillActive = await second.evaluate(() => Object.entries(localStorage)
      .filter(([key]) => key.startsWith('material-upload-session:v2:'))
      .map(([, value]) => JSON.parse(value).status));
    expect(stillActive).toContain('UPLOADING');
    releaseFirstRequest();
    await expect(page.getByText(/服务器已确认 65 \/ 65 张/)).toBeVisible({timeout: 180000});
  } finally {
    releaseFirstRequest?.();
    await second?.close().catch(() => {});
    child.kill();
  }
});

test('a second tab cannot switch the current pointer while another upload owns it', async ({page, context, request}) => {
  test.setTimeout(240_000);
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-native-upload-switch-tabs-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child} = await startIsolated(env);
  let second;
  try {
    const project = await newProject(request, origin, '双标签切换保护');
    const auth = await (await request.get(origin + '/api/auth/session')).json();
    const actorKey = JSON.stringify([auth.provider || '', auth.user?.username || '']);
    const indexKey = `material-upload-index:v1:${encodeURIComponent(actorKey)}:${encodeURIComponent(project.id)}`;
    await page.route('**/api/projects/*/images', async route => {
      await new Promise(resolve => setTimeout(resolve, 900));
      return route.continue();
    });
    await openUpload(page, origin, project.id);
    await page.evaluate(([key, projectId]) => localStorage.setItem(key, JSON.stringify([{
      id: 'history-batch-0001', totalFiles: 1, requestIds: ['history-batch-0001'],
      batchIds: ['history-batch-0001'], status: 'SUCCEEDED', failed: 0, pendingDecision: 0,
      confirmationState: 'DONE', createdAt: new Date().toISOString(), updatedAt: new Date().toISOString(),
    }])), [indexKey, project.id]);
    await page.locator('.uppy-Dashboard input[type=file]').first().setInputFiles(files(65, 'switch-a'));
    const start = page.locator('.uppy-StatusBar-actionBtn--upload');
    await expect(start).toBeVisible({timeout: 15000});
    await start.click();

    second = await context.newPage();
    await second.goto(`${origin}/app/#/projects/${project.id}/materials/tasks`);
    const historyRow = second.getByRole('row').filter({hasText: 'history-batch-0001'});
    await expect(historyRow).toBeVisible({timeout: 45000});
    await historyRow.getByRole('button', {name: '核验 / 继续处理'}).click();
    await expect(second.getByText(/另一个标签页正在修改同一账号/)).toBeVisible({timeout: 30000});
    const active = await second.evaluate(() => Object.entries(localStorage)
      .filter(([key]) => key.startsWith('material-upload-session:v2:'))
      .map(([, value]) => JSON.parse(value).requestIds));
    expect(active.length).toBeGreaterThan(0);
    expect(active.flat()).not.toContain('history-batch-0001');
    await expect(page.getByText(/服务器已确认 65 \/ 65 张/)).toBeVisible({timeout: 180000});
  } finally {
    await second?.close().catch(() => {});
    child.kill();
  }
});

test('without Web Locks an upload stops without posting and the fresh action is not offered', async ({page, request}) => {
  test.setTimeout(150_000);
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-native-upload-no-locks-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child} = await startIsolated(env);
  try {
    const project = await newProject(request, origin, '并发保护降级');
    let posts = 0;
    page.on('request', req => {
      const url = new URL(req.url());
      if (req.method() === 'POST' && url.pathname === `/api/projects/${project.id}/images`) posts += 1;
    });
    await page.addInitScript(() => {
      Object.defineProperty(navigator, 'locks', {value: undefined, configurable: true});
    });
    await openUpload(page, origin, project.id);
    await chooseAndUpload(page, files(1, 'no-locks'));
    await expect(page.getByText(/不支持上传并发保护/)).toBeVisible({timeout: 30000});
    expect(posts).toBe(0);
    await expect(page.getByRole('button', {name: '再选一批', exact: true})).toHaveCount(0);
    await expect(page.getByText(/不支持上传并发保护/)).toBeVisible();
  } finally { child.kill(); }
});

test('more than 64 images are split into two original request ids', async ({page, request}) => {
  test.setTimeout(240_000);
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-native-upload-chunks-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child} = await startIsolated(env);
  try {
    const project = await newProject(request, origin, '原生图片分批');
    const postBodies = [];
    page.on('request', req => {
      const url = new URL(req.url());
      if (req.method() === 'POST' && url.pathname === `/api/projects/${project.id}/images`)
        postBodies.push(req.postData() || '');
    });
    await openUpload(page, origin, project.id);
    await chooseAndUpload(page, files(65, 'chunk'));
    await expect(page.getByText(/服务器已确认 65 \/ 65 张/)).toBeVisible({timeout: 180000});
    expect(postBodies).toHaveLength(2);
    const stored = await session(page);
    expect(stored.requestIds).toHaveLength(2);
    expect(new Set(stored.requestIds).size).toBe(2);
    expect(stored.status).toBe('SUCCEEDED');
    const itemCounts = [];
    for (const requestId of stored.requestIds) {
      const receipt = await (await request.get(
        `${origin}/api/v55/projects/${project.id}/upload-batches/${requestId}`)).json();
      expect(receipt.upload_request_status).toBe('SUCCEEDED');
      itemCounts.push(receipt.items.length);
    }
    expect(itemCounts.sort((a, b) => a - b)).toEqual([1, 64]);
    const list = await (await request.get(
      `${origin}/api/v61/projects/${project.id}/materials?reader_view=true&page=1&page_size=48`)).json();
    expect(list.total).toBe(65);
  } finally { child.kill(); }
});

async function actorKeyFor(request, origin) {
  const session = await (await request.get(origin + '/api/auth/session')).json();
  return JSON.stringify([session.provider || '', session.user?.username || '']);
}
function sessionKey(actorKey, projectId) {
  return `material-upload-session:v2:${encodeURIComponent(actorKey)}:${encodeURIComponent(projectId)}`;
}

test('an unresolved upload request blocks new uploads until the server proves its receipt', async ({page, request}, info) => {
  test.setTimeout(180_000);
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-native-upload-block-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child} = await startIsolated(env);
  try {
    const project = await newProject(request, origin, '上传身份阻断');
    const actorKey = await actorKeyFor(request, origin);
    const key = sessionKey(actorKey, project.id);
    const requestId = 'up-blocked-0001';
    await page.addInitScript(([storageKey, value]) => localStorage.setItem(storageKey, value), [key,
      JSON.stringify({projectId: project.id, owner: actorKey, totalFiles: 2, requestIds: [requestId],
        batchIds: [], status: 'UNKNOWN', failed: 0, requestSeed: 'up-blocked',
        createdAt: new Date().toISOString(), updatedAt: new Date().toISOString()})]);
    let posts = 0;
    page.on('request', req => {
      const url = new URL(req.url());
      if (req.method() === 'POST' && url.pathname === `/api/projects/${project.id}/images`) posts += 1;
    });
    await page.goto(`${origin}/app/#/projects/${project.id}/materials/upload`);
    await expect(page.getByText('原上传请求尚未核验', {exact: false}).first()).toBeVisible({timeout: 45000});
    await expect(page.locator('.uppy-Dashboard')).toHaveCount(0);
    await expect(page.getByRole('button', {name: '再选一批', exact: true})).toHaveCount(0);
    await expect(page.getByRole('button', {name: '核验原上传请求', exact: true})).toHaveCount(1);
    await expect(page.getByRole('button', {name: '重新加载上传界面', exact: true})).toHaveCount(0);
    const batchRoute=`**/api/v55/projects/${project.id}/upload-batches/${requestId}`;
    await page.route(batchRoute,route=>route.fulfill({json:{
      id:'another-upload',project_id:project.id,upload_request_status:'SUCCEEDED',items:[],
    }}),{times:1});
    await page.getByRole('button', {name: '核验原上传请求', exact: true}).first().click();
    await expect(page.getByText(/保持待核验/)).toBeVisible({timeout:30000});
    await expect(page.locator('.uppy-Dashboard')).toHaveCount(0);
    await page.setViewportSize({width:1440,height:900});
    await page.screenshot({path:info.outputPath('upload-unmatched-receipt-1440x900.png'),animations:'disabled'});
    await page.getByRole('button', {name: '核验原上传请求', exact: true}).first().click();
    await expect(page.getByText(/保持待核验|没有回执/)).toBeVisible({timeout: 30000});
    expect(posts).toBe(0);
    expect(await page.evaluate(storageKey => localStorage.getItem(storageKey), key)).not.toBeNull();

    const proven = await request.post(`${origin}/api/projects/${project.id}/images`, {
      multipart: {files: {name: 'proven.jpg', mimeType: 'image/jpeg', buffer: JPEG},
        dataset_id: 'default', upload_request_id: requestId},
    });
    expect(proven.ok()).toBeTruthy();
    await page.getByRole('button', {name: '核验原上传请求', exact: true}).first().click();
    await expect(page.locator('.uppy-Dashboard')).toBeVisible({timeout: 45000});
    const stored = await page.evaluate(storageKey => JSON.parse(localStorage.getItem(storageKey)), key);
    expect(stored.status).toBe('SUCCEEDED');
    expect(posts).toBe(0);
  } finally { child.kill(); }
});

test('a browser that cannot persist upload identity sends no image POST', async ({page, request}) => {
  test.setTimeout(150_000);
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-native-upload-storage-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child} = await startIsolated(env);
  try {
    const project = await newProject(request, origin, '上传存储失败');
    let posts = 0;
    page.on('request', req => {
      const url = new URL(req.url());
      if (req.method() === 'POST' && url.pathname === `/api/projects/${project.id}/images`) posts += 1;
    });
    await page.addInitScript(() => {
      const original = Storage.prototype.setItem;
      Storage.prototype.setItem = function (key, value) {
        if (String(key).startsWith('material-upload-session:v2:')) throw new Error('quota');
        return original.call(this, key, value);
      };
    });
    await openUpload(page, origin, project.id);
    await chooseAndUpload(page, files(1, 'storage'));
    await expect(page.getByText(/无法保存上传请求身份/, {exact: false})).toBeVisible({timeout: 30000});
    expect(posts).toBe(0);
    expect(await page.evaluate(() => Object.keys(localStorage)
      .some(key => key.startsWith('material-upload-session:v2:')))).toBe(false);
  } finally { child.kill(); }
});

test('two upload sessions are indexed while another account and owner-less legacy data stay hidden', async ({page, request}) => {
  test.setTimeout(240_000);
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-native-upload-index-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child} = await startIsolated(env);
  try {
    const project = await newProject(request, origin, '上传会话索引');
    await openUpload(page, origin, project.id);
    await chooseAndUpload(page, files(1, 'first'));
    await expect(page.getByText(/服务器已确认 1 \/ 1 张/)).toBeVisible({timeout: 90000});
    await expect(page.locator('.upload-result')).toHaveText('服务器已确认 1 / 1 张 · 成功 1 · 失败 0');
    await expect(page.locator('.uppy-Dashboard')).toBeHidden({timeout: 30000});
    await expect(page.locator('.upload-progress')).toHaveCount(0);
    await expect(page.locator('.upload-confirmation')).toContainText('等待处理', {timeout: 30000});
    const firstId = (await session(page)).requestIds[0];
    await page.getByRole('button', {name: '再选一批', exact: true}).click();
    await expect(page.locator('.uppy-Dashboard')).toBeVisible({timeout: 45000});
    await expect(page.locator('.upload-result')).toHaveCount(0);
    await chooseAndUpload(page, files(1, 'second'));
    await expect(page.getByText(/服务器已确认 1 \/ 1 张/)).toBeVisible({timeout: 90000});
    await expect(page.locator('.upload-result')).toHaveText('服务器已确认 1 / 1 张 · 成功 1 · 失败 0');
    await expect(page.locator('.uppy-Dashboard')).toBeHidden({timeout: 30000});
    await expect(page.locator('.upload-progress')).toHaveCount(0);
    await expect(page.locator('.upload-confirmation')).toContainText('等待处理', {timeout: 30000});
    const secondId = (await session(page)).requestIds[0];
    expect(secondId).not.toBe(firstId);
    for (const requestId of [firstId, secondId]) {
      const receipt = await (await request.get(
        `${origin}/api/v55/projects/${project.id}/upload-batches/${requestId}`)).json();
      expect(receipt.upload_request_status).toBe('SUCCEEDED');
      expect(receipt.items).toHaveLength(1);
    }

    const actorKey = await actorKeyFor(request, origin);
    const indexKey = `material-upload-index:v1:${encodeURIComponent(actorKey)}:${encodeURIComponent(project.id)}`;
    const index = await page.evaluate(key => JSON.parse(localStorage.getItem(key) || '[]'), indexKey);
    expect(index.length).toBe(2);
    expect(new Set(index.flatMap(row => row.requestIds)).size).toBe(2);

    const legacyKey = `material-upload-session:${project.id}`;
    await page.evaluate(([legacy, other]) => {
      localStorage.setItem(legacy, JSON.stringify({projectId: other.projectId, totalFiles: 1,
        requestIds: ['legacy-unowned-0001'], batchIds: [], status: 'UNKNOWN', failed: 0}));
      localStorage.setItem(other.key, JSON.stringify({projectId: other.projectId,
        owner: other.owner, totalFiles: 1, requestIds: ['other-account-0001'], batchIds: [],
        status: 'SUCCEEDED', failed: 0}));
    }, [legacyKey, {projectId: project.id, key: sessionKey('["test","other-account"]', project.id),
      owner: '["test","other-account"]'}]);
    await page.goto(`${origin}/app/?index=1#/projects/${project.id}/materials/tasks`);
    await expect(page.getByRole('heading', {name: '上传任务', level: 1})).toBeVisible({timeout: 45000});
    await expect(page.getByRole('row').filter({hasText: '图片上传批次'})).toHaveCount(2, {timeout: 30000});
    await expect(page.getByText('legacy-unowned-0001')).toHaveCount(0);
    await expect(page.getByText('other-account-0001')).toHaveCount(0);
  } finally { child.kill(); }
});
