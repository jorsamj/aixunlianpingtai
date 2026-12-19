import {test, expect} from '@playwright/test';
import {execFileSync, spawn} from 'node:child_process';
import {mkdirSync, mkdtempSync, readFileSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createServer} from 'node:net';
import os from 'node:os';

const PYTHON = 'python';
const TASK_ID = 'baseline-zip-import';
const ZIP_IMAGES = Number(process.env.MC_BASELINE_ZIP_IMAGES || 300);

function parseServerTiming(value) {
  const stages = {};
  for (const part of String(value || '').split(',')) {
    const match = /^\s*([\w.-]+);dur=([0-9.]+)\s*$/.exec(part);
    if (match) stages[match[1]] = Number(match[2]);
  }
  return stages;
}

async function startServer(env) {
  const socket = createServer();
  await new Promise(resolve => socket.listen(0, '127.0.0.1', resolve));
  const port = socket.address().port;
  await new Promise(resolve => socket.close(resolve));
  const origin = `http://127.0.0.1:${port}`;
  const child = spawn(PYTHON, ['-m', 'uvicorn', 'app:app', '--host', '127.0.0.1', '--port', String(port), '--log-level', 'info'],
    {env, stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true});
  const logs = [];
  child.stdout.on('data', chunk => logs.push(String(chunk)));
  child.stderr.on('data', chunk => logs.push(String(chunk)));
  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('isolated baseline server startup timeout')), 40000);
    child.once('exit', code => { clearTimeout(timer); reject(new Error(`isolated baseline server exited ${code}: ${logs.join('').slice(-1000)}`)); });
    const check = () => {
      if (logs.join('').includes('Uvicorn running on')) { clearTimeout(timer); resolve(); }
    };
    child.stdout.on('data', check);
    child.stderr.on('data', check);
  });
  return {origin, child, logs};
}

function startWorker(data, serverImportDir) {
  const startedAt = Date.now();
  const child = spawn(PYTHON, ['task_worker.py', '--data-dir', data, '--roles', 'storage', '--once'], {
    env: {...process.env, MC_TRAIN_DATA_DIR: data, MC_SERVER_IMPORT_DIR: serverImportDir,
      MC_PLATFORM_VERSION: 'browser-test', MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1'},
    stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true,
  });
  let stdout = '', stderr = '';
  child.stdout.on('data', chunk => { stdout += String(chunk); });
  child.stderr.on('data', chunk => { stderr += String(chunk); });
  const promise = new Promise((resolve, reject) => {
    child.once('exit', code => {
      const endedAt = Date.now();
      if (code === 0) resolve({code, startedAt, endedAt, stdout, stderr});
      else reject(new Error(`baseline ZIP Worker exited ${code}: ${stderr.slice(-2000)}`));
    });
  });
  return {child, promise};
}

async function createProject(request, origin, name) {
  const response = await request.post(`${origin}/api/projects`, {data: {name, labels: [{code: 'fire', display_name: '明火'}]}});
  expect(response.ok()).toBe(true);
  const project = await response.json();
  const algorithmResponse = await request.post(`${origin}/api/v12/projects/${project.id}/algorithms`, {
    data: {name: '并发基线隔离算法', algorithm_type: 'yolo_ultralytics'},
  });
  expect(algorithmResponse.ok()).toBe(true);
  const algorithm = (await algorithmResponse.json()).algorithm;
  return {projectId: project.id, algorithmId: algorithm.id};
}

async function measureAction(context, origin, scenario, action, hashPath, ready) {
  const page = await context.newPage();
  const startedAt = Date.now();
  const pending = new Map();
  const work = [];
  const samples = [];
  page.on('request', request => {
    if (!request.url().startsWith(origin + '/api/')) return;
    const url = new URL(request.url());
    pending.set(request, {scenario, action, method: request.method(), pathname: url.pathname,
      query: url.search, startedAt: Date.now()});
  });
  page.on('requestfailed', request => {
    const base = pending.get(request);
    if (!base) return;
    samples.push({...base, finishedAt: Date.now(), status: null, failure: request.failure()?.errorText || 'requestfailed',
      bytes: null, serverTiming: null});
    pending.delete(request);
  });
  page.on('response', response => {
    const request = response.request();
    const base = pending.get(request);
    if (!base) return;
    const finishedAt = Date.now();
    work.push((async () => {
      let bytes = null;
      try { bytes = (await response.body()).length; } catch {}
      samples.push({...base, finishedAt, status: response.status(), failure: null, bytes,
        serverTiming: parseServerTiming(response.headers()['server-timing'] || '')});
      pending.delete(request);
    })());
  });
  let error = null, errorBody = null;
  try {
    await page.goto(origin + '/app/#' + hashPath, {waitUntil: 'domcontentloaded'});
    await ready(page);
  } catch (cause) {
    error = String(cause?.message || cause);
    try { errorBody = (await page.locator('body').innerText()).slice(0, 2000); } catch {}
  }
  const readyAt = Date.now();
  await page.waitForTimeout(100);
  await Promise.all(work);
  for (const base of pending.values()) {
    samples.push({...base, finishedAt: null, status: null, failure: 'still_pending_at_measurement_end',
      bytes: null, serverTiming: null});
  }
  await page.close();
  return {scenario, action, error, errorBody, startedAt, readyAt, actionableMs: readyAt - startedAt,
    samples: samples.sort((a, b) => a.startedAt - b.startedAt)};
}

async function measureScenario(browser, origin, {projectId, algorithmId}, scenario) {
  const context = await browser.newContext();
  const actions = [];
  actions.push(await measureAction(context, origin, scenario, 'algorithms',
    `/projects/${projectId}/algorithms`, async page => {
      await page.locator('.algorithm-card').first().waitFor({state: 'visible', timeout: 30000});
    }));
  actions.push(await measureAction(context, origin, scenario, 'tasks',
    `/projects/${projectId}/training/tasks`, async page => {
      await page.locator('.training-tasks').waitFor({state: 'visible', timeout: 30000});
      await page.locator('.training-tasks footer').waitFor({state: 'visible', timeout: 30000});
    }));
  actions.push(await measureAction(context, origin, scenario, 'create',
    `/projects/${projectId}/training/create?algorithm=${encodeURIComponent(algorithmId)}`, async page => {
      await page.locator('.training-layout').waitFor({state: 'visible', timeout: 45000});
      const create = page.getByRole('button', {name: '核验并创建训练', exact: true});
      await create.waitFor({state: 'visible', timeout: 45000});
      await expect(create).toBeEnabled({timeout: 45000});
    }));
  await context.close();
  return actions;
}

function overlapSummary(actions, windows) {
  const rows = actions.flatMap(action => action.samples.filter(sample =>
    Number.isFinite(sample.startedAt) && Number.isFinite(sample.finishedAt)
    && windows.some(window => sample.startedAt < window.endedAt && sample.finishedAt > window.startedAt)
  ).map(sample => ({action: action.action, method: sample.method, pathname: sample.pathname,
    startedAt: sample.startedAt, finishedAt: sample.finishedAt, status: sample.status})));
  return {windows, count: rows.length, readRequests: rows};
}

test('training page reads under idle, real image ingestion and real ZIP Worker execution', async ({browser, request}, info) => {
  test.setTimeout(300_000);
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-ingest-read-baseline-'));
  const serverImportDir = join(data, 'server-imports');
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', MC_PERFORMANCE_DIAGNOSTICS: '1',
    MC_SERVER_IMPORT_DIR: serverImportDir, YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child, logs} = await startServer(env);
  const report = {schema: 'training-ingestion-read-baseline/v2', baselineSha:
    execFileSync('git', ['rev-parse', 'HEAD'], {encoding: 'utf8'}).trim(),
    version: readFileSync('VERSION.txt', 'utf8').trim(),
    environment: {platform: process.platform, arch: process.arch, node: process.version,
      cpus: os.cpus().length, browser: browser.version(), diagnosticsOptIn: true},
    fixture: {projects: 3, algorithmsPerProject: 1, initialMaterials: 0, initialTrainingTasks: 0,
      uploadImages: Number(process.env.MC_BASELINE_UPLOAD_IMAGES || 80), zipImages: ZIP_IMAGES},
    scenarios: []};

  try {
    // 1. Idle: a fresh project with the same algorithm, history and browser configuration.
    const idle = await createProject(request, origin, '并发基线-空闲');
    const idleActions = await measureScenario(browser, origin, idle, 'idle');
    report.scenarios.push({scenario: 'idle', projectId: idle.projectId, algorithmId: idle.algorithmId,
      actions: idleActions});
    console.log('BASELINE_IDLE', JSON.stringify(idleActions.map(a => ({action: a.action, actionableMs: a.actionableMs, error: a.error, requests: a.samples.length}))));

    // 2. Real ordinary-image ingestion through the isolated real Uppy/HTTP owner.
    const upload = await createProject(request, origin, '并发基线-图片入库');
    const uploadContext = await browser.newContext();
    const uploadPage = await uploadContext.newPage();
    await uploadPage.goto(`${origin}/app/#/projects/${upload.projectId}/materials`);
    await uploadPage.getByRole('button', {name: '上传素材', exact: true}).click({timeout: 15000});
    const uploadDialog = uploadPage.getByRole('dialog', {name: '上传素材', exact: true});
    await expect(uploadDialog).toBeVisible({timeout: 30000});
    await expect(uploadPage.locator('.uppy-Dashboard')).toBeVisible({timeout: 45000});
    const sampleImage = execFileSync(PYTHON, ['-c', [
      'from PIL import Image, ImageDraw',
      'import sys',
      'image=Image.new("RGB",(128,96),"#9db4c0")',
      'draw=ImageDraw.Draw(image); draw.rectangle((4,4,124,92),outline="#27384a",width=2)',
      'image.save(sys.stdout.buffer,"JPEG",quality=70)',
    ].join('\n')]);
    const uploadCount = report.fixture.uploadImages;
    const uploadFiles = Array.from({length: uploadCount}, (_, index) => ({
      name: `baseline-image-${String(index).padStart(3, '0')}.jpg`, mimeType: 'image/jpeg', buffer: sampleImage,
    }));
    const uploadHttp = [];
    const uploadRequests = new Map();
    uploadPage.on('request', req => {
      if (req.method() === 'POST' && new URL(req.url()).pathname === `/api/projects/${upload.projectId}/images`) {
        const row = {startedAt: Date.now(), finishedAt: null, status: null, serverTiming: null, responseBytes: null};
        uploadRequests.set(req, row);
        uploadHttp.push(row);
      }
    });
    uploadPage.on('response', resp => {
      const row = uploadRequests.get(resp.request());
      if (!row) return;
      row.finishedAt = Date.now(); row.status = resp.status();
      row.serverTiming = parseServerTiming(resp.headers()['server-timing'] || '');
      const length = Number(resp.headers()['content-length']);
      row.responseBytes = Number.isFinite(length) ? length : null;
    });
    await uploadPage.locator('.uppy-Dashboard input[type=file]').first().setInputFiles(uploadFiles);
    const uploadButton = uploadPage.locator('.uppy-StatusBar-actionBtn--upload');
    await expect(uploadButton).toBeVisible({timeout: 15000});
    await uploadButton.click();
    await expect.poll(() => uploadHttp[0]?.startedAt ?? null, {timeout: 30000}).not.toBeNull();
    report.scenarios.push({scenario: 'image-upload', projectId: upload.projectId, algorithmId: upload.algorithmId,
      actions: await measureScenario(browser, origin, upload, 'image-upload')});
    await expect(uploadPage.getByText(new RegExp(`服务器已确认 ${uploadCount} \\/ ${uploadCount} 张`))).toBeVisible({timeout: 120000});
    await expect(uploadPage.locator('.upload-confirmation')).toContainText('成功入库', {timeout: 30000});
    await expect.poll(() => uploadHttp.at(-1)?.finishedAt ?? null, {timeout: 30000}).not.toBeNull();
    const stored = await uploadPage.evaluate(() => {
      const key = Object.keys(localStorage).find(name => name.startsWith('material-upload-session:'));
      return key ? JSON.parse(localStorage.getItem(key)) : null;
    });
    const receipts = [];
    for (const requestId of stored.requestIds || []) {
      const receiptResponse = await request.get(`${origin}/api/v55/projects/${upload.projectId}/upload-batches/${requestId}`);
      const receipt = await receiptResponse.json();
      receipts.push({requestId, responseStatus: receiptResponse.status(),
        requestStatus: receipt.upload_request_status,
        manifestMembers: (receipt.upload_request_manifest || []).length,
        preparedMembers: (receipt.upload_prepared_image_ids || []).length,
        failedMembers: (receipt.upload_failed || []).length,
        materialTotal: receipt.upload_material_total ?? null,
        elapsedSeconds: receipt.upload_elapsed_seconds ?? null,
        itemsReturned: (receipt.items || []).length});
    }
    const materialPage = await (await request.get(`${origin}/api/v61/projects/${upload.projectId}/materials?reader_view=true&page=1&page_size=48`)).json();
    const uploadHttpWindows = uploadHttp.filter(row => row.finishedAt !== null && Number.isFinite(row.serverTiming?.total))
      .map(row => ({startedAt: row.finishedAt - row.serverTiming.total, endedAt: row.finishedAt}));
    const uploadInfo = {startedAt: uploadHttp[0]?.startedAt ?? null, finishedAt: uploadHttp.at(-1)?.finishedAt ?? null,
      httpRequests: uploadHttp, receipts,
      successfulMembers: receipts.reduce((sum, row) => sum + row.manifestMembers, 0),
      failedMembers: receipts.reduce((sum, row) => sum + row.failedMembers, 0),
      materialTotal: materialPage.total,
      materialSampleIds: (materialPage.items || []).slice(0, 5).map(item => item.id)};
    const uploadScenario = report.scenarios.find(s => s.scenario === 'image-upload');
    uploadScenario.ingestion = uploadInfo;
    uploadScenario.overlapWithOwnerHandler = overlapSummary(uploadScenario.actions, uploadHttpWindows);
    await uploadContext.close();
    console.log('BASELINE_UPLOAD', JSON.stringify(uploadInfo));

    // 3. Real durable server-ZIP task: scan via Worker process, confirm, then let a
    // second Worker process perform the real extraction/indexing phases.
    const zip = await createProject(request, origin, '并发基线-ZIP-入库');
    const common = ['tools/seed_server_zip_baseline_fixture.py', '--data-dir', data,
      '--project-id', zip.projectId, '--task-id', TASK_ID, '--images', String(ZIP_IMAGES)];
    execFileSync(PYTHON, [...common, '--action', 'seed'], {env, stdio: 'ignore'});
    const scanWorker = startWorker(data, serverImportDir);
    const scanRun = await scanWorker.promise;
    const taskUrl = `${origin}/api/v62/projects/${zip.projectId}/tasks/${TASK_ID}`;
    await expect.poll(async () => (await (await request.get(taskUrl)).json()).status, {timeout: 30000})
      .toBe('AWAITING_CONFIRMATION');
    execFileSync(PYTHON, [...common, '--action', 'confirm'], {env, stdio: 'ignore'});
    const workWorker = startWorker(data, serverImportDir);
    const zipActions = await measureScenario(browser, origin, zip, 'zip-worker');
    const workRun = await workWorker.promise;
    await expect.poll(async () => (await (await request.get(taskUrl)).json()).status, {timeout: 60000})
      .toBe('SUCCEEDED');
    const finalTask = await (await request.get(taskUrl)).json();
    const artifactRoot = join(data, 'task_runtime', 'artifacts', TASK_ID);
    const timings = JSON.parse(readFileSync(join(artifactRoot, 'import-timings.json'), 'utf8'));
    const scanResult = JSON.parse(readFileSync(join(artifactRoot, 'scan', 'result.json'), 'utf8'));
    const scanFinal = JSON.parse(readFileSync(join(artifactRoot, 'scan', 'final.json'), 'utf8'));
    const confirmation = JSON.parse(readFileSync(join(artifactRoot, 'scan', 'confirmation.json'), 'utf8'));
    const zipMaterials = await (await request.get(`${origin}/api/v61/projects/${zip.projectId}/materials?reader_view=true&page=1&page_size=48`)).json();
    const zipInfo = {taskId: TASK_ID, scanWorker: {exitCode: scanRun.code, startedAt: scanRun.startedAt, endedAt: scanRun.endedAt},
      workWorker: {exitCode: workRun.code, startedAt: workRun.startedAt, endedAt: workRun.endedAt,
        stdoutTail: workRun.stdout.slice(-1000), stderrTail: workRun.stderr.slice(-1000)},
      terminalStatus: finalTask.status, terminalTask: finalTask,
      timings, timingsOrigin: 'scan/extract/publish import-timings.json retained after the second Worker run',
      scanResult, scanFinal, confirmation,
      importedMembers: scanFinal.imported, scanDuplicates: scanFinal.duplicates,
      materialTotal: zipMaterials.total,
      materialSampleIds: (zipMaterials.items || []).slice(0, 5).map(item => item.id)};
    const zipScenario = {scenario: 'zip-worker', projectId: zip.projectId, algorithmId: zip.algorithmId,
      actions: zipActions, ingestion: zipInfo,
      overlapWithWorkerProcess: overlapSummary(zipActions, [{startedAt: workRun.startedAt, endedAt: workRun.endedAt}])};
    zipScenario.overlapWithWorkerProcess.processIncludes = 'task_worker.py startup + task claim + real import/index execution until exit';
    report.scenarios.push(zipScenario);
    console.log('BASELINE_ZIP', JSON.stringify({scenario: 'zip-worker', scanMs: scanRun.endedAt - scanRun.startedAt,
      workMs: workRun.endedAt - workRun.startedAt, taskStatus: finalTask.status,
      actions: zipActions.map(a => ({action: a.action, actionableMs: a.actionableMs, error: a.error, requests: a.samples.length})),
      timings: timings.stages, materialTotal: zipMaterials.total}));
  } finally {
    child.kill();
  }
  const actionNames = ['algorithms', 'tasks', 'create'];
  report.summary = {
    perAction: actionNames.map(action => {
      const values = report.scenarios.map(scenario => scenario.actions.find(row => row.action === action)?.actionableMs ?? null);
      const finite = values.filter(Number.isFinite);
      return {action, valuesMs: values, minMs: finite.length ? Math.min(...finite) : null,
        maxMs: finite.length ? Math.max(...finite) : null};
    }),
    requestOutcomes: (() => {
      const samples = report.scenarios.flatMap(scenario => scenario.actions.flatMap(action => action.samples));
      return {apiSamples: samples.length,
        status2xx: samples.filter(row => Number.isInteger(row.status) && row.status >= 200 && row.status < 300).length,
        statusOther: samples.filter(row => Number.isInteger(row.status) && row.status >= 400).length,
        requestFailed: samples.filter(row => row.failure && row.failure !== 'still_pending_at_measurement_end').length,
        stillPendingAtMeasurementEnd: samples.filter(row => row.failure === 'still_pending_at_measurement_end').length,
        nonSuccess: samples.filter(row => row.failure || !Number.isInteger(row.status) || row.status < 200 || row.status >= 300)
          .map(row => ({action: row.action, method: row.method, pathname: row.pathname, status: row.status, failure: row.failure}))};
    })(),
    overlapValidity: {
      image: report.scenarios.find(scenario => scenario.scenario === 'image-upload')?.overlapWithOwnerHandler?.count > 0,
      zip: report.scenarios.find(scenario => scenario.scenario === 'zip-worker')?.overlapWithWorkerProcess?.count > 0,
    },
  };
  const out = info.outputPath('training-ingestion-baseline.json');
  writeFileSync(out, JSON.stringify(report, null, 2));
  await info.attach('training-ingestion-baseline', {body: JSON.stringify(report, null, 2), contentType: 'application/json'});
  console.log('BASELINE_SUMMARY', JSON.stringify(report.summary));
  expect(report.scenarios).toHaveLength(3);
  expect(report.scenarios.flatMap(scenario => scenario.actions).every(action => action.error === null)).toBe(true);
  expect(report.summary.overlapValidity.image).toBe(true);
  expect(report.summary.overlapValidity.zip).toBe(true);
});
