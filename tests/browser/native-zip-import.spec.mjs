import {test, expect} from '@playwright/test';
import {spawn} from 'node:child_process';
import {mkdirSync, mkdtempSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join, resolve} from 'node:path';
import {createServer} from 'node:net';

import {zipFixtureImage} from './helpers/uppy-zip.mjs';

function freePort() {
  return new Promise(resolve => {
    const socket = createServer();
    socket.listen(0, '127.0.0.1', () => {
      const {port} = socket.address();
      socket.close(() => resolve(port));
    });
  });
}
function crc32(buffer) {
  let table = crc32.table;
  if (!table) {
    table = crc32.table = [];
    for (let n = 0; n < 256; n += 1) {
      let c = n;
      for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      table[n] = c >>> 0;
    }
  }
  let crc = 0xffffffff;
  for (const byte of buffer) crc = table[(crc ^ byte) & 0xff] ^ (crc >>> 8);
  return (crc ^ 0xffffffff) >>> 0;
}
function storedZip(entries) {
  const locals = [], centrals = [];
  let offset = 0;
  for (const entry of entries) {
    const name = Buffer.from(entry.name, 'utf8');
    const crc = crc32(entry.buffer);
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0); local.writeUInt16LE(20, 4); local.writeUInt16LE(0, 6);
    local.writeUInt16LE(0, 8); local.writeUInt16LE(0, 10); local.writeUInt16LE(0, 12);
    local.writeUInt32LE(crc, 14); local.writeUInt32LE(entry.buffer.length, 18);
    local.writeUInt32LE(entry.buffer.length, 22); local.writeUInt16LE(name.length, 26);
    local.writeUInt16LE(0, 28);
    locals.push(local, name, entry.buffer);
    const central = Buffer.alloc(46);
    central.writeUInt32LE(0x02014b50, 0); central.writeUInt16LE(20, 4); central.writeUInt16LE(20, 6);
    central.writeUInt16LE(0, 8); central.writeUInt16LE(0, 10); central.writeUInt16LE(0, 12);
    central.writeUInt16LE(0, 14); central.writeUInt32LE(crc, 16);
    central.writeUInt32LE(entry.buffer.length, 20); central.writeUInt32LE(entry.buffer.length, 24);
    central.writeUInt16LE(name.length, 28); central.writeUInt16LE(0, 30); central.writeUInt16LE(0, 32);
    central.writeUInt16LE(0, 34); central.writeUInt16LE(0, 36); central.writeUInt32LE(0, 38);
    central.writeUInt32LE(offset, 42);
    centrals.push(central, name);
    offset += local.length + name.length + entry.buffer.length;
  }
  const centralBuffer = Buffer.concat(centrals);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0); end.writeUInt16LE(0, 4); end.writeUInt16LE(0, 6);
  end.writeUInt16LE(entries.length, 8); end.writeUInt16LE(entries.length, 10);
  end.writeUInt32LE(centralBuffer.length, 12); end.writeUInt32LE(offset, 16); end.writeUInt16LE(0, 20);
  return Buffer.concat([...locals, centralBuffer, end]);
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
  const worker = spawn('python', ['task_worker.py', '--data-dir', env.MC_TRAIN_DATA_DIR, '--roles', 'storage', '--worker-id', `browser-storage-${process.pid}-${port}`], {env, stdio: 'ignore', windowsHide: true});
  child.worker = worker;
  return {origin, child};
}

test('native Vue opens the real Uppy ZIP dashboard, confirms raw labels and imports through the existing owner', async ({page, request}) => {
  test.setTimeout(240_000);
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-native-zip-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child} = await startIsolated(env);
  try {
    const project = await (await request.post(origin + '/api/projects', {
      data: {name: '原生 ZIP 导入', labels: [{code: 'fire', display_name: '明火'}]},
    })).json();
    await page.goto(`${origin}/app/#/projects/${project.id}/materials`);
    await page.getByRole('button', {name: '上传素材', exact: true}).click();
    const uploadDialog = page.getByRole('dialog', {name: '上传素材', exact: true});
    await uploadDialog.getByRole('tab',{name:'ZIP 导入',exact:true}).click();
    const zipPanel=uploadDialog.getByRole('tabpanel',{name:'ZIP 导入',exact:true});
    await expect(zipPanel).toBeVisible();
    await expect(zipPanel.getByText('平台本地存储',{exact:true})).toBeVisible();
    expect(page.url()).not.toContain('/materials/zip');
    await expect(zipPanel.getByRole('button',{name:'选择文件',exact:true})).toBeEnabled({timeout: 45000});

    const archive = storedZip([
      {name: 'one.jpg', buffer: zipFixtureImage('one')},
      {name: 'two.jpg', buffer: zipFixtureImage('two')},
    ]);
    await zipPanel.locator('input[aria-label="选择 ZIP 文件"]').setInputFiles({
      name: 'raw-dataset.zip', mimeType: 'application/zip', buffer: archive,
    });
    const upload = zipPanel.getByRole('button',{name:'上传待传文件',exact:true});
    await expect(upload).toBeVisible({timeout: 15000});
    await upload.click();

    await expect(page.locator('#native-zip-modal-root [role="dialog"]')).toBeVisible({timeout: 90000});
    await expect(page.locator('#native-zip-modal-root')).toContainText('映射与用途');
    const taskRow = page.getByRole('row').filter({hasText:'raw-dataset.zip'});
    await expect(taskRow.getByText('等待标签确认')).toBeVisible();
    await expect(taskRow.locator('details')).not.toHaveAttribute('open', '');
    const modal = page.locator('#native-zip-modal-root');
    await expect(modal.getByRole('combobox',{name:'无标注图片用途'})).toHaveValue('unclassified');
    await modal.getByRole('button',{name:'核对导入范围',exact:true}).click();
    const confirm = modal.locator('[data-zip-confirm-button]');
    await expect(confirm).toBeEnabled({timeout: 15000});
    await expect(confirm).toContainText('确认导入');
    await confirm.click();

    await expect.poll(async () => {
      const result = await (await request.get(
        `${origin}/api/v19/projects/${project.id}/import/jobs`)).json();
      return result.items?.[0]?.status;
    }, {timeout: 120000}).toBe('done');
    const jobs = await (await request.get(
      `${origin}/api/v19/projects/${project.id}/import/jobs`)).json();
    const job = jobs.items[0];
    expect(job.report.imported_images).toBe(2);
    expect(job.report.boxes).toBe(0);
    await taskRow.getByText('任务详情', {exact:true}).click();
    await expect(taskRow.getByText('任务编号 '+job.id)).toBeVisible();
    await expect(page.getByText(/导入完成/).first()).toBeVisible({timeout: 30000});
    await expect(page.getByText(/已入库 2 张/)).toBeVisible();
    const list = await (await request.get(
      `${origin}/api/v61/projects/${project.id}/materials?reader_view=true&page=1&page_size=48`)).json();
    expect(list.total).toBe(2);
  } finally { child.kill(); child.worker?.kill(); }
});

test('formal ZIP upload stays actionable across reopen, drag/drop, removal and the multipart first-request sequence', async ({page, request}) => {
  test.setTimeout(240_000);
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-native-zip-readiness-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child} = await startIsolated(env);
  const requests = [];
  page.on('request', req => {
    const url = new URL(req.url());
    if (!url.pathname.startsWith('/api/v19/projects/')) return;
    if (!/\/(?:datasets\/default\/import\/uploads|import\/uploads\/[^/]+\/(?:parts\/\d+|complete|pause|resume)|import\/jobs\/[^/]+\/(?:cancel|impact-preview|start))$/.test(url.pathname)) return;
    requests.push({method: req.method(), path: url.pathname, at: Date.now()});
  });
  try {
    const project = await (await request.post(origin + '/api/projects', {
      data: {name: 'ZIP 按钮可用性矩阵', labels: [{code: 'fire', display_name: '明火'}]},
    })).json();
    await page.setViewportSize({width: 1440, height: 900});
    await page.goto(`${origin}/app/#/projects/${project.id}/materials`);
    await page.getByRole('button', {name: '上传素材', exact: true}).click();
    let uploadDialog = page.getByRole('dialog', {name: '上传素材', exact: true});
    await uploadDialog.getByRole('tab', {name: 'ZIP 导入', exact: true}).click();
    let zipPanel = uploadDialog.getByRole('tabpanel', {name: 'ZIP 导入', exact: true});
    await expect(zipPanel.getByRole('button', {name: '选择文件', exact: true})).toBeEnabled({timeout: 45000});
    const evidence = {kind: 'ISOLATED_BACKEND_BROWSER', origin, project_id: project.id,
      snapshots: {}, requests: [], job: null, materials_total: null};
    evidence.snapshots.first_open = {select_enabled: true, files: 0,
      upload_button_present: await zipPanel.getByRole('button', {name: '上传待传文件', exact: true}).count() === 1};

    await page.getByRole('dialog', {name: '上传素材', exact: true}).getByRole('button', {name: '关闭', exact: true}).click();
    await expect(uploadDialog).toBeHidden();
    await page.getByRole('button', {name: '上传素材', exact: true}).click();
    uploadDialog = page.getByRole('dialog', {name: '上传素材', exact: true});
    await uploadDialog.getByRole('tab', {name: 'ZIP 导入', exact: true}).click();
    zipPanel = uploadDialog.getByRole('tabpanel', {name: 'ZIP 导入', exact: true});
    await expect(zipPanel.getByRole('button', {name: '选择文件', exact: true})).toBeEnabled({timeout: 45000});
    evidence.snapshots.reopened = {select_enabled: true, files: 0};

    const archive = storedZip([
      {name: 'one.jpg', buffer: zipFixtureImage('one')},
      {name: 'two.jpg', buffer: zipFixtureImage('two')},
    ]);
    await page.evaluate(({base64, name}) => {
      const binary = atob(base64);
      const bytes = new Uint8Array(binary.length);
      for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
      const transfer = new DataTransfer();
      transfer.items.add(new File([bytes], name, {type: 'application/zip', lastModified: 1700000000000}));
      const target = document.querySelector('.zip-drop');
      target.dispatchEvent(new DragEvent('dragover', {bubbles: true, cancelable: true, dataTransfer: transfer}));
      target.dispatchEvent(new DragEvent('drop', {bubbles: true, cancelable: true, dataTransfer: transfer}));
    }, {base64: archive.toString('base64'), name: 'gray-check.zip'});
    const file = zipPanel.locator('.zip-file').filter({hasText: 'gray-check.zip'});
    await expect(file).toHaveAttribute('data-phase', 'ready', {timeout: 15000});
    const uploadButton = zipPanel.getByRole('button', {name: '上传待传文件', exact: true});
    await expect(uploadButton).toBeEnabled();
    expect(requests.filter(row => row.method === 'POST' && row.path.endsWith('/datasets/default/import/uploads'))).toHaveLength(0);
    evidence.snapshots.dragged_ready = {file_phase: await file.getAttribute('data-phase'),
      upload_enabled: await uploadButton.isEnabled(), first_upload_request_sent: false};

    await file.getByRole('button', {name: '移除', exact: true}).click();
    await expect(file).toHaveCount(0);
    await expect(uploadButton).toHaveCount(0);
    evidence.snapshots.removed = {files: await zipPanel.locator('.zip-file').count(),
      upload_button_present: await uploadButton.count() === 1};
    await zipPanel.locator('input[aria-label="选择 ZIP 文件"]').setInputFiles({
      name: 'gray-check.zip', mimeType: 'application/zip', buffer: archive,
    });
    await expect(zipPanel.locator('.zip-file').filter({hasText: 'gray-check.zip'}))
      .toHaveAttribute('data-phase', 'ready', {timeout: 15000});
    await expect(uploadButton).toBeEnabled();
    evidence.snapshots.reselected_ready = {file_phase: 'ready', upload_enabled: true};

    await uploadButton.click();
    await expect.poll(() => requests.filter(row =>
      row.method === 'POST' && row.path.endsWith('/datasets/default/import/uploads')).length,
    {timeout: 20000}).toBe(1);
    const jobsUrl = `${origin}/api/v19/projects/${project.id}/import/jobs`;
    await expect.poll(async () => {
      const body = await (await request.get(jobsUrl)).json();
      return body.items?.[0]?.status;
    }, {timeout: 90000}).toBe('selecting');
    expect(requests.some(row => row.method === 'PUT' && /\/import\/uploads\/[^/]+\/parts\/0$/.test(row.path))).toBe(true);
    expect(requests.some(row => row.method === 'POST' && /\/import\/uploads\/[^/]+\/complete$/.test(row.path))).toBe(true);
    evidence.snapshots.uploading = {first_request_path: requests.find(row => row.method === 'POST')?.path,
      part_put: true, complete_post: true};

    const modal = page.locator('#native-zip-modal-root');
    await expect(modal.getByRole('dialog')).toBeVisible({timeout: 90000});
    await expect(modal.getByRole('combobox', {name: '无标注图片用途'})).toHaveValue('unclassified');
    await modal.getByRole('button', {name: '核对导入范围', exact: true}).click();
    const confirm = modal.locator('[data-zip-confirm-button]');
    await expect(confirm).toBeEnabled({timeout: 15000});
    await confirm.click();
    await expect.poll(async () => {
      const body = await (await request.get(jobsUrl)).json();
      return body.items?.[0]?.status;
    }, {timeout: 120000}).toBe('done');
    const finished = await (await request.get(jobsUrl)).json();
    const job = finished.items?.[0];
    const list = await (await request.get(
      `${origin}/api/v61/projects/${project.id}/materials?reader_view=true&page=1&page_size=48`)).json();
    expect(job.report.imported_images).toBe(2);
    expect(job.report.boxes).toBe(0);
    expect(list.total).toBe(2);
    evidence.job = {id: job.id, file_name: job.file_name, status: job.status,
      imported_images: job.report.imported_images, boxes: job.report.boxes};
    evidence.materials_total = list.total;
    evidence.requests = requests;
    expect(requests.findIndex(row => row.path.endsWith('/datasets/default/import/uploads')))
      .toBeLessThan(requests.findIndex(row => row.path.endsWith('/complete')));
    expect(requests.findIndex(row => row.path.endsWith('/complete')))
      .toBeLessThan(requests.findIndex(row => row.path.endsWith('/start')));
    const dir = resolve('artifacts/test-runs/upload-zip-regression');
    mkdirSync(dir, {recursive: true});
    writeFileSync(join(dir, 'zip-readiness.json'), JSON.stringify(evidence, null, 2), 'utf8');
    await page.screenshot({path: join(dir, 'zip-done-1440x900.png'), animations: 'disabled'});
  } finally { child.kill(); child.worker?.kill(); }
});

test('mixed ZIP selection keeps a valid uppercase archive and rejects an empty archive locally', async ({page, request}, info) => {
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-native-zip-mixed-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child} = await startIsolated(env);
  const validName = '样本 A.ZIP';
  const storedName = '样本_A.ZIP';
  const sessionRequests = [];
  page.on('request', req => {
    if (req.method() === 'POST' && new URL(req.url()).pathname.endsWith('/datasets/default/import/uploads')) {
      sessionRequests.push(req.postDataJSON().file_name);
    }
  });
  try {
    const created = await request.post(origin + '/api/projects', {
      data: {name: 'ZIP 混合文件回归', labels: [{code: 'part', display_name: '零件'}]},
    });
    expect(created.ok()).toBe(true);
    const project = await created.json();
    await page.goto(`${origin}/app/#/projects/${project.id}/materials/zip`);
    const dialog = page.getByRole('dialog', {name: '上传素材', exact: true});
    const tab = dialog.getByRole('tabpanel', {name: 'ZIP 导入', exact: true});
    await expect(tab.getByRole('button', {name: '选择文件', exact: true})).toBeEnabled();
    await tab.getByLabel('选择 ZIP 文件').setInputFiles([
      {name: validName, mimeType: 'application/octet-stream', buffer: storedZip([
        {name: 'one.jpg', buffer: zipFixtureImage('one')},
      ])},
      {name: 'empty.zip', mimeType: 'application/zip', buffer: Buffer.alloc(0)},
      {name: 'not-an-archive.txt', mimeType: 'text/plain', buffer: Buffer.from('invalid extension')},
    ]);
    const files = tab.getByRole('list', {name: '本地文件传输'});
    await expect(files.locator('.zip-file').filter({hasText: validName})).toHaveAttribute('data-phase', 'ready');
    await expect(files.locator('.zip-file').filter({hasText: 'not-an-archive.txt'})).toHaveCount(0);
    expect(sessionRequests).toEqual([]);
    await tab.getByRole('button', {name: '上传待传文件', exact: true}).click();
    const rejected = files.locator('.zip-file').filter({hasText: 'empty.zip'});
    await expect(rejected).toHaveAttribute('data-phase', 'failed');
    await expect(rejected).toContainText('文件为空，无法上传');
    await expect.poll(async () => {
      const response = await request.get(`${origin}/api/v19/projects/${project.id}/import/jobs`);
      const {items} = await response.json();
      return items?.map(job => [job.file_name, job.status]);
    }).toEqual([[storedName, 'selecting']]);
    expect(sessionRequests).toEqual([validName]);
    writeFileSync(info.outputPath('zip-mixed-selection.json'), JSON.stringify({
      accepted: validName, storedName, sessionRequests, rejected: ['empty.zip', 'not-an-archive.txt'], serverStatus: 'selecting',
    }, null, 2));
  } finally { child.kill(); child.worker?.kill(); }
});

test('ZIP readiness waits for adapter initialization, fails closed and recovers after reload', async ({page, request}) => {
  test.setTimeout(240_000);
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-native-zip-init-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child} = await startIsolated(env);
  let releaseInit;
  const initGate = new Promise(resolveGate => {releaseInit = resolveGate});
  let adapterRequests = 0, failAdapter = false;
  await page.route('**/static/vendor/uppy/uppy.min.mjs', async route => {
    adapterRequests += 1;
    if (adapterRequests === 1) await initGate;
    if (failAdapter) return route.abort('failed');
    return route.continue();
  });
  try {
    const project = await (await request.post(origin + '/api/projects', {
      data: {name: 'ZIP 适配器初始化恢复', labels: [{code: 'fire', display_name: '明火'}]},
    })).json();
    await page.setViewportSize({width: 1440, height: 900});
    await page.goto(`${origin}/app/#/projects/${project.id}/materials`);
    await page.getByRole('button', {name: '上传素材', exact: true}).click();
    const uploadDialog = page.getByRole('dialog', {name: '上传素材', exact: true});
    await uploadDialog.getByRole('tab', {name: 'ZIP 导入', exact: true}).click();
    const zipPanel = uploadDialog.getByRole('tabpanel', {name: 'ZIP 导入', exact: true});
    await expect.poll(() => adapterRequests, {timeout: 15000}).toBe(1);
    await expect(zipPanel.getByRole('button', {name: '选择文件', exact: true})).toBeDisabled();

    releaseInit();
    await expect(zipPanel.getByRole('button', {name: '选择文件', exact: true})).toBeEnabled({timeout: 45000});

    failAdapter = true;
    await page.reload();
    await page.getByRole('button', {name: '上传素材', exact: true}).click();
    const failedDialog = page.getByRole('dialog', {name: '上传素材', exact: true});
    await failedDialog.getByRole('tab', {name: 'ZIP 导入', exact: true}).click();
    const failedPanel = failedDialog.getByRole('tabpanel', {name: 'ZIP 导入', exact: true});
    await expect(failedPanel.getByText(/ZIP 上传界面加载失败/)).toBeVisible({timeout: 45000});
    await expect(failedPanel.getByRole('button', {name: '选择文件', exact: true})).toBeDisabled();
    await expect(failedPanel.locator('.zip-file')).toHaveCount(0);

    failAdapter = false;
    await page.reload();
    await page.getByRole('button', {name: '上传素材', exact: true}).click();
    const recoveredDialog = page.getByRole('dialog', {name: '上传素材', exact: true});
    await recoveredDialog.getByRole('tab', {name: 'ZIP 导入', exact: true}).click();
    const recoveredPanel = recoveredDialog.getByRole('tabpanel', {name: 'ZIP 导入', exact: true});
    await expect(recoveredPanel.getByRole('button', {name: '选择文件', exact: true})).toBeEnabled({timeout: 45000});
    const dir = resolve('artifacts/test-runs/upload-zip-regression');
    mkdirSync(dir, {recursive: true});
    writeFileSync(join(dir, 'zip-initialization.json'), JSON.stringify({
      kind: 'ISOLATED_BACKEND_BROWSER', origin, project_id: project.id, adapter_requests: adapterRequests,
      delayed_initialization: {select_disabled_while_loading: true, select_enabled_after_load: true},
      initialization_failure: {error_visible: true, select_disabled: true, files_staged: 0},
      recovery: {after_reload_select_enabled: true},
    }, null, 2), 'utf8');
  } finally { releaseInit(); child.kill(); child.worker?.kill(); }
});
