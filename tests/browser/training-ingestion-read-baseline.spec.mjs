import {test, expect} from '@playwright/test';
import {execFileSync, spawn} from 'node:child_process';
import {mkdirSync, mkdtempSync, readFileSync, statSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createServer} from 'node:net';
import os from 'node:os';
import {createHash} from 'node:crypto';

const PYTHON = 'python';
const TASK_ID = 'baseline-zip-import';
const ZIP_IMAGES = Number(process.env.MC_BASELINE_ZIP_IMAGES || 300);
const V19_ZIP_IMAGES = Number(process.env.MC_BASELINE_V19_IMAGES || 300);
const ZIP_PROFILE_IMAGES = Number(process.env.MC_ZIP_PROFILE_IMAGES || 0);
const ZIP_PROFILE_PART_SIZE = 4 * 1024 * 1024;
const ZIP_PROFILE_TARGET_BYTES = Number(process.env.MC_ZIP_PROFILE_TARGET_BYTES
  || (24 * 4 * 1024 * 1024 + 2 * 1024 * 1024));

function parseServerTiming(value) {
  const stages = {};
  for (const part of String(value || '').split(',')) {
    const match = /^\s*([\w.-]+);dur=([0-9.]+)\s*$/.exec(part);
    if (match) stages[match[1]] = Number(match[2]);
  }
  return stages;
}

function parseServerTraces(logs) {
  const records = new Map();
  for (const line of logs.join('').split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed.startsWith('{')) continue;
    try {
      const record = JSON.parse(trimmed);
      if (record && typeof record.request_id === 'string' && typeof record.endpoint === 'string'
          && Array.isArray(record.windows)) records.set(record.request_id, record);
    } catch {}
  }
  return records;
}

function parseWorkerDiagnostics(stderr) {
  const events = [], windows = [];
  for (const line of String(stderr || '').split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed.startsWith('{')) continue;
    try {
      const record = JSON.parse(trimmed);
      if (record?.kind === 'event' && typeof record.name === 'string') events.push(record);
      else if (record?.kind === 'window' && typeof record.name === 'string') windows.push(record);
    } catch {}
  }
  return {events, windows};
}

function sanitizeDiagnosticError(value) {
  if (typeof value !== 'string' || !value.trim()) return null;
  return value.split(/\r?\n/)[0]
    .replace(/(?:[A-Za-z]:\\|\\\\)[^\s"'<>]+|\/[^\s"'<>]+/g, '<path>')
    .slice(0, 240);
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

function startWorker(data, env) {
  const startedAt = Date.now();
  const child = spawn(PYTHON, ['task_worker.py', '--data-dir', data, '--roles', 'storage', '--once'], {
    env: {...env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
      MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', MC_PERFORMANCE_DIAGNOSTICS: '1'},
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
  return {projectId: project.id, algorithmId: algorithm.id, project};
}

async function checkSpaPreflight(browser, request, origin, info) {
  const result = {ok: false, checkedAt: new Date().toISOString(), reason: null,
    entry: null, moduleScripts: [], browser: null};
  const reasons = [];
  let context = null, page = null;
  let requests = new Map(), apiRequests = [], consoleErrors = [], pageErrors = [], requestFailures = [];
  let navigationStatus = null, navigationError = null, mounted = false, visibleText = '';
  try {
    const health = await request.get(origin + '/api/health', {timeout: 15000});
    result.healthStatus = health.status();
    if (health.status() !== 200) reasons.push(`SPA_PREFLIGHT_HEALTH_HTTP_${health.status()}`);
    let scripts = [];
    try {
      const entryResponse = await request.get(origin + '/app/', {timeout: 15000});
      const raw = await entryResponse.body();
      const html = raw.toString('utf8');
      scripts = [...html.matchAll(/<script\b[^>]*\bsrc=["']([^"']+\.js)["'][^>]*>/g)].map(match => match[1]);
      result.entry = {status: entryResponse.status(), contentType: entryResponse.headers()['content-type'] || null,
        bytes: raw.length, hasAppMount: /<div\b[^>]*\bid=["']app["']/.test(html), moduleScripts: scripts};
      if (entryResponse.status() !== 200 || !result.entry.hasAppMount || !scripts.length) {
        reasons.push(`SPA_ENTRY_INVALID: /app/ HTTP ${entryResponse.status()}, appMount=${result.entry.hasAppMount}, moduleScripts=${scripts.length}`);
      }
    } catch (error) {
      reasons.push(`SPA_ENTRY_CHECK_ERROR: ${String(error?.message || error).slice(0, 500)}`);
    }
    for (const src of scripts) {
      try {
        if (!src.startsWith('/app/')) {
          result.moduleScripts.push({src, ok: false, reason: 'not_local_to_app'});
          continue;
        }
        const response = await request.get(origin + src, {timeout: 15000});
        const body = await response.body();
        result.moduleScripts.push({src, status: response.status(), bytes: body.length,
          contentType: response.headers()['content-type'] || null,
          javascript: /javascript|ecmascript/i.test(response.headers()['content-type'] || '')});
      } catch (error) {
        result.moduleScripts.push({src, ok: false, error: String(error?.message || error).slice(0, 300)});
      }
    }
    if (scripts.length && (!result.moduleScripts.length || result.moduleScripts.some(script => !script.src?.startsWith('/app/')
      || script.status !== 200 || !script.javascript || !script.bytes))) {
      reasons.push('SPA_LOCAL_JS_INVALID: ' + JSON.stringify(result.moduleScripts));
    }

    context = await browser.newContext();
    page = await context.newPage();
    page.on('request', req => {
      if (!req.url().startsWith(origin + '/api/')) return;
      const row = {method: req.method(), pathname: new URL(req.url()).pathname,
        startedAt: Date.now(), finishedAt: null, status: null};
      requests.set(req, row);
      apiRequests.push(row);
    });
    page.on('response', response => {
      const row = requests.get(response.request());
      if (row) { row.finishedAt = Date.now(); row.status = response.status(); }
    });
    page.on('requestfailed', req => {
      if (req.url().startsWith(origin + '/api/') || req.url().startsWith(origin + '/app/'))
        requestFailures.push({pathname: new URL(req.url()).pathname, failure: req.failure()?.errorText || 'requestfailed'});
    });
    page.on('pageerror', error => pageErrors.push(String(error?.message || error).slice(0, 500)));
    page.on('console', message => {
      if (message.type() === 'error') consoleErrors.push(String(message.text()).slice(0, 500));
    });
    try {
      const navigation = await page.goto(origin + '/app/', {waitUntil: 'domcontentloaded', timeout: 20000});
      navigationStatus = navigation?.status() ?? null;
    } catch (error) {
      navigationError = String(error?.message || error).slice(0, 500);
    }
    const deadline = Date.now() + 15000;
    while (!navigationError && !reasons.length && Date.now() < deadline) {
      try { mounted = await page.evaluate(() => Boolean(document.querySelector('.application-shell'))); }
      catch {}
      if (mounted) break;
      await page.waitForTimeout(100);
    }
    if (reasons.length) {
      await page.waitForTimeout(250);
      try { mounted = await page.evaluate(() => Boolean(document.querySelector('.application-shell'))); } catch {}
    }
    await page.waitForTimeout(150);
    try { visibleText = (await page.locator('body').innerText()).slice(0, 400); } catch {}
    result.browser = {navigationStatus, navigationError, finalUrl: page.url(), mounted,
      apiRequests: apiRequests.slice(0, 40),
      consoleErrors: [...new Set(consoleErrors)].slice(0, 10),
      pageErrors: [...new Set(pageErrors)].slice(0, 10),
      requestFailures: requestFailures.slice(0, 10), visibleText};
    if (navigationError) reasons.push(`SPA_BROWSER_NAVIGATION_FAILED: ${navigationError}`);
    if (!mounted) reasons.push('SPA_MOUNT_MISSING: .application-shell not observed');
    if (!apiRequests.length) reasons.push('SPA_REAL_API_MISSING: no /api/ request observed');
    if (pageErrors.length) reasons.push(`SPA_PAGE_ERRORS: ${pageErrors.length}`);
    result.ok = reasons.length === 0;
    if (!result.ok) {
      result.reason = reasons.join('; ');
      try { await page.screenshot({path: info.outputPath('test-failed-preflight.png')}); } catch {}
    }
    await context.close();
    return result;
  } catch (error) {
    result.reason = `SPA_PREFLIGHT_EXCEPTION: ${String(error?.message || error).slice(0, 1000)}`;
    if (page) {
      try { await page.screenshot({path: info.outputPath('test-failed-preflight.png')}); } catch {}
    }
    if (context) { try { await context.close(); } catch {} }
    return result;
  }
}

async function measureAction(context, origin, scenario, action, hashPath, ready, onRequest = null) {
  const page = await context.newPage();
  const startedAt = Date.now();
  if (action === 'create') {
    await page.addInitScript(() => {
      const samples = {shellVisibleAt: null, configOperableAt: null, verifyButtonVisibleClickableAt: null};
      window.__trainingCreateBaselineSamples = samples;
      const visible = element => Boolean(element && element.getClientRects().length
        && getComputedStyle(element).visibility !== 'hidden');
      const timer = setInterval(() => {
        const shell = document.querySelector('.native-training-create');
        if (samples.shellVisibleAt == null && visible(shell)) samples.shellVisibleAt = Date.now();
        const layout = document.querySelector('.training-layout');
        if (samples.configOperableAt == null && visible(layout)) {
          const controls = [...layout.querySelectorAll(
            'button:not([disabled]), input:not([disabled]):not([type=hidden]), textarea:not([disabled]), select:not([disabled])',
          )];
          if (controls.some(element => visible(element) && !/核验并创建训练/.test(element.textContent || '')))
            samples.configOperableAt = Date.now();
        }
        const submit = [...document.querySelectorAll('button')]
          .find(element => element.textContent?.trim() === '核验并创建训练');
        if (samples.verifyButtonVisibleClickableAt == null && visible(submit) && !submit.disabled
          && submit.getAttribute('aria-disabled') !== 'true') samples.verifyButtonVisibleClickableAt = Date.now();
        if (Object.values(samples).every(Number.isFinite)) clearInterval(timer);
      }, 20);
      window.addEventListener('beforeunload', () => clearInterval(timer), {once: true});
    });
  }
  const pending = new Map();
  const work = [];
  const samples = [];
  let deviceRuntime = null;
  page.on('request', request => {
    if (!request.url().startsWith(origin + '/api/')) return;
    const url = new URL(request.url());
    const headers = request.headers();
    pending.set(request, {scenario, action, method: request.method(), pathname: url.pathname,
      query: url.search, startedAt: Date.now(),
      credentialHeaders: {authorization: Boolean(headers.authorization), cookie: Boolean(headers.cookie)}});
    if (request.method() === 'GET') onRequest?.();
  });
  page.on('requestfailed', request => {
    const base = pending.get(request);
    if (!base) return;
    samples.push({...base, finishedAt: Date.now(), status: null, failure: request.failure()?.errorText || 'requestfailed',
      bytes: null, serverTiming: null, serverRequestId: null});
    pending.delete(request);
  });
  page.on('response', response => {
    const request = response.request();
    const base = pending.get(request);
    if (!base) return;
    work.push((async () => {
      let bytes = null, finishedAt = Date.now();
      try {
        const body = await response.body();
        bytes = body.length;
        finishedAt = Date.now();
        if (new URL(response.url()).pathname.endsWith('/training-devices')) {
          let payload = null;
          try { payload = JSON.parse(body.toString('utf8')); } catch {}
          if (payload && typeof payload === 'object') {
            const options = Array.isArray(payload.options) ? payload.options : [];
            const cpu = options.find(option => option && option.id === 'cpu');
            deviceRuntime = {readCompletedAt: finishedAt, status: response.status(),
              ok: payload.ok === true, torchVersion: payload.torch_version ?? null,
              ultralyticsVersion: payload.ultralytics_version ?? null,
              cudaAvailable: payload.cuda_available === true,
              deviceCount: Number(payload.device_count) || 0,
              cpuAvailable: cpu?.available === true, cpuOptionPresent: Boolean(cpu),
              recommended: payload.recommended ?? null,
              errorSummary: sanitizeDiagnosticError(payload.error)};
          }
        }
      } catch {}
      const headers = response.headers();
      samples.push({...base, finishedAt, status: response.status(), failure: null, bytes,
        serverRequestId: headers['x-request-id'] || null,
        serverTiming: parseServerTiming(headers['server-timing'] || '')});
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
  let readyAt = Date.now();
  let createSamples = null;
  if (action === 'create' && error === null) {
    await page.waitForFunction(() => window.__trainingCreateBaselineSamples
      && Number.isFinite(window.__trainingCreateBaselineSamples.verifyButtonVisibleClickableAt),
    {timeout: 1000}).catch(() => {});
    try { createSamples = await page.evaluate(() => window.__trainingCreateBaselineSamples || null); } catch {}
    if (Number.isFinite(createSamples?.verifyButtonVisibleClickableAt)) readyAt = createSamples.verifyButtonVisibleClickableAt;
    // The decoupled forecast UI is usable before the independent device GET
    // settles. Observe the real terminal state (ready or explicit error) only
    // for the device timestamp; do not assume a loading/failed device succeeded.
    await page.waitForFunction(() => {
      const field = document.querySelector('[data-device-state]');
      const state = field?.getAttribute('data-device-state');
      return Boolean(state && state !== 'idle' && state !== 'loading');
    }, {timeout: 60000}).catch(() => {});
  }
  await page.waitForTimeout(100);
  await Promise.all(work);
  for (const base of pending.values()) {
    samples.push({...base, finishedAt: null, status: null, failure: 'still_pending_at_measurement_end',
      bytes: null, serverTiming: null, serverRequestId: null});
  }
  const at = value => Number.isFinite(value) ? {absoluteMs: value, relativeMs: Number((value - startedAt).toFixed(3))} : null;
  const lifecycle = action === 'create' && createSamples ? {
    startedAt, shellVisible: at(createSamples.shellVisibleAt),
    configOperable: at(createSamples.configOperableAt),
    deviceReadCompleted: deviceRuntime ? at(deviceRuntime.readCompletedAt) : null,
    verifyButtonVisibleClickable: at(createSamples.verifyButtonVisibleClickableAt),
    deviceRuntime,
    statesObserved: {shellVisible: createSamples.shellVisibleAt !== null,
      configOperable: createSamples.configOperableAt !== null,
      deviceReadCompleted: deviceRuntime !== null,
      verifyButtonVisibleClickable: createSamples.verifyButtonVisibleClickableAt !== null},
  } : null;
  await page.close();
  return {scenario, action, error, errorBody, startedAt, readyAt, actionableMs: readyAt - startedAt,
    lifecycle, deviceRuntime, samples: samples.sort((a, b) => a.startedAt - b.startedAt)};
}

async function measureScenario(browser, origin, {projectId, algorithmId}, scenario, {createFirst = false, onRequest = null} = {}) {
  const context = await browser.newContext();
  const actions = [];
  const reads = {
    algorithms: {
      path: `/projects/${projectId}/algorithms`,
      ready: async page => {
        await page.locator('.algorithm-card').first().waitFor({state: 'visible', timeout: 30000});
      },
    },
    tasks: {
      path: `/projects/${projectId}/training/tasks`,
      ready: async page => {
        await page.locator('.training-tasks').waitFor({state: 'visible', timeout: 30000});
        await page.locator('.training-tasks footer').waitFor({state: 'visible', timeout: 30000});
      },
    },
    create: {
      path: `/projects/${projectId}/training/create?algorithm=${encodeURIComponent(algorithmId)}`,
      ready: async page => {
        await page.locator('.training-layout').waitFor({state: 'visible', timeout: 45000});
        const create = page.getByRole('button', {name: '核验并创建训练', exact: true});
        await create.waitFor({state: 'visible', timeout: 45000});
        await expect(create).toBeEnabled({timeout: 45000});
      },
    },
  };
  for (const name of createFirst ? ['create', 'algorithms', 'tasks'] : ['algorithms', 'tasks', 'create']) {
    actions.push(await measureAction(context, origin, scenario, name, reads[name].path, reads[name].ready, onRequest));
  }
  await context.close();
  return actions;
}

function overlapSummary(actions, windows) {
  const usable = windows.filter(window => Number.isFinite(window.wall_start_ms)
    && Number.isFinite(window.wall_end_ms) && window.wall_start_ms < window.wall_end_ms
    && window.completed !== false);
  const rows = actions.flatMap(action => action.samples.filter(sample =>
    Number.isFinite(sample.startedAt) && Number.isFinite(sample.finishedAt)
    && usable.some(window => sample.startedAt < window.wall_end_ms && sample.finishedAt > window.wall_start_ms)
  ).map(sample => ({action: action.action, method: sample.method, pathname: sample.pathname,
    startedAt: sample.startedAt, finishedAt: sample.finishedAt, status: sample.status})));
  return {windows: usable, count: rows.length, readRequests: rows};
}

function readOverlapSummary(actions, windows) {
  const usable = windows.filter(window => Number.isFinite(window.wall_start_ms)
    && Number.isFinite(window.wall_end_ms) && window.wall_start_ms < window.wall_end_ms
    && window.completed !== false);
  const rows = actions.flatMap(action => action.samples
    .filter(sample => sample.method === 'GET' && Number.isFinite(sample.startedAt)
      && Number.isFinite(sample.finishedAt)
      && usable.some(window => sample.startedAt < window.wall_end_ms && sample.finishedAt > window.wall_start_ms))
    .map(sample => ({action: action.action, method: sample.method, pathname: sample.pathname,
      query: sample.query || '', status: sample.status,
      startedAt: sample.startedAt, finishedAt: sample.finishedAt,
      credentialHeaders: sample.credentialHeaders || null})));
  const session = rows.filter(row => /\/api\/(?:auth\/session|system\/version)$/.test(row.pathname)
    || row.pathname === '/api/projects');
  const business = rows.filter(row => !session.includes(row));
  const unique = new Map();
  for (const row of business) {
    const key = `${row.method} ${row.pathname}${row.query || ''}`;
    if (!unique.has(key)) unique.set(key, row);
  }
  return {usableWindowCount: usable.length, count: rows.length, getCount: rows.length,
    sessionRequestCount: session.length, sessionRequests: session,
    uniqueBusinessGetCount: unique.size, uniqueBusinessGets: [...unique.values()],
    allOverlapGets: rows};
}

function readTaskRecord(dbPath, taskId) {
  const rowJson = execFileSync(PYTHON, ['-c', [
    'import json, sqlite3, sys',
    'db, task_id = sys.argv[1], sys.argv[2]',
    'connection = sqlite3.connect(db)',
    'connection.row_factory = sqlite3.Row',
    'row = connection.execute("SELECT task_id,project_id,kind,status,attempt,result_ref,worker_id,error,finished_at FROM tasks WHERE task_id=?", (task_id,)).fetchone()',
    'print(json.dumps(dict(row) if row else None, ensure_ascii=False))',
  ].join('\n'), dbPath, taskId], {encoding: 'utf8'});
  return JSON.parse(rowJson.trim());
}

function buildWorkerLifetime(role, run, diagnostic, targetTaskId = TASK_ID) {
  const event = name => diagnostic.events.find(entry => entry.name === name);
  const entered = event('worker.process_entered');
  const claimBegin = event('worker.claim_begin');
  const claimed = diagnostic.events.find(entry => entry.name === 'worker.task_claimed'
    && entry.identity?.task_id === targetTaskId);
  const difference = (left, right) => Number.isFinite(left) && Number.isFinite(right)
    ? Number((left - right).toFixed(3)) : null;
  return {role, exit_code: run.code, spawned_at: run.startedAt, exited_at: run.endedAt,
    process_entered_at: entered?.wall_ms ?? null, claim_begun_at: claimBegin?.wall_ms ?? null,
    claimed_at: claimed?.wall_ms ?? null, claim_identity: claimed?.identity ?? null,
    lifetime_ms: run.endedAt - run.startedAt,
    spawn_to_process_entered_ms: difference(entered?.wall_ms, run.startedAt),
    process_entered_to_claim_begin_ms: difference(claimBegin?.wall_ms, entered?.wall_ms),
    claim_duration_ms: difference(claimed?.wall_ms, claimBegin?.wall_ms),
    process_entered_to_exit_ms: difference(run.endedAt, entered?.wall_ms)};
}

function finalizeReport(report, logs) {
  const traces = parseServerTraces(logs);
  const uploadScenario = report.scenarios?.find(scenario => scenario.scenario === 'image-upload');
  if (uploadScenario?.ingestion) {
    const info = uploadScenario.ingestion;
    for (const row of info.httpRequests || []) {
      const trace = row.serverRequestId ? traces.get(row.serverRequestId) : null;
      row.serverTrace = trace ? {request_id: trace.request_id, endpoint: trace.endpoint,
        status_code: trace.status_code, request_bytes: trace.request_bytes,
        response_bytes: trace.response_bytes, headers_ms: trace.headers_ms, total_ms: trace.total_ms,
        sql_cumulative_ms: trace.sql_cumulative_ms ?? null,
        sqlite_lock_wait_ms: trace.sqlite_lock_wait_ms ?? null,
        stages_ms: trace.stages_ms, windows: trace.windows} : null;
    }
    uploadScenario.upload_http_window = (info.httpRequests || []).filter(row =>
      Number.isFinite(row.startedAt) && Number.isFinite(row.finishedAt)).map(row => ({
      request_id: row.serverRequestId || null, upload_request_id: row.batchId || null,
      project_id: uploadScenario.projectId, method: 'POST',
      pathname: `/api/projects/${uploadScenario.projectId}/images`,
      wall_start_ms: row.startedAt, wall_end_ms: row.finishedAt,
      duration_ms: row.finishedAt - row.startedAt, status: row.status,
      response_bytes: row.responseBytes, server_headers_ms: row.serverTiming?.total ?? null,
      server_total_ms: row.serverTrace?.total_ms ?? null,
      sql_cumulative_ms: row.serverTrace?.sql_cumulative_ms ?? null,
      sqlite_lock_wait_ms: row.serverTrace?.sqlite_lock_wait_ms ?? null,
    }));
    const ownerWrite = [];
    for (const row of info.httpRequests || []) {
      const trace = row.serverRequestId ? traces.get(row.serverRequestId) : null;
      if (!trace) continue;
      for (const observed of trace.windows || []) {
        if (observed.name !== 'upload.owner.write' || observed.completed !== true) continue;
        ownerWrite.push({...observed, server_request_id: trace.request_id,
          upload_request_id: row.batchId || null, project_id: uploadScenario.projectId});
      }
    }
    uploadScenario.upload_owner_write_window = ownerWrite;
    uploadScenario.upload_clock_basis = 'epoch-ms wall on the same runner (browser Date.now vs server time_ns/1e6); monotonic fields are per-process perf_counter_ns deltas only';
    uploadScenario.overlap_upload_http_window = overlapSummary(uploadScenario.actions, uploadScenario.upload_http_window);
    uploadScenario.overlap_upload_owner_write_window = overlapSummary(uploadScenario.actions, ownerWrite);
    uploadScenario.coarse_upload_http_handler_estimate_overlap = overlapSummary(
      uploadScenario.actions,
      (info.httpRequests || []).filter(row => Number.isFinite(row.finishedAt) && Number.isFinite(row.serverTiming?.total))
        .map(row => ({wall_start_ms: row.finishedAt - row.serverTiming.total, wall_end_ms: row.finishedAt, completed: true})),
    );
    uploadScenario.coarse_upload_http_handler_estimate_overlap.notBusinessEvidence = true;
  }

  const zipScenario = report.scenarios?.find(scenario => scenario.scenario === 'zip-worker');
  if (zipScenario?.ingestion) {
    const info = zipScenario.ingestion;
    const scanDiagnostic = parseWorkerDiagnostics(info.scanWorker.stderr || '');
    const workDiagnostic = parseWorkerDiagnostics(info.workWorker.stderr || '');
    info.workerDiagnostics = {scan: scanDiagnostic, work: workDiagnostic};
    delete info.scanWorker.stderr;
    delete info.workWorker.stderr;
    zipScenario.zip_worker_lifetime = [
      buildWorkerLifetime('scan', info.scanWorker, scanDiagnostic),
      buildWorkerLifetime('work', info.workWorker, workDiagnostic),
    ];
    zipScenario.zip_worker_clock_basis = 'epoch-ms wall from Node spawn and Python time_ns/1e6; per-process monotonic_ns and duration_ms from perf_counter_ns';
    const byWall = new Map();
    const addWindow = raw => {
      if (!raw || raw.completed !== true) return;
      const key = `${raw.name}|${raw.wall_start_ms}`;
      if (!byWall.has(key)) byWall.set(key, {...raw,
        worker_role: raw.name === 'zip.import_write' ? 'work' : 'scan',
        clock_basis: 'server time_ns/1e6 epoch wall; perf_counter_ns duration'});
    };
    for (const raw of info.timings.windows || []) addWindow(raw);
    for (const raw of [...scanDiagnostic.windows, ...workDiagnostic.windows]) addWindow(raw);
    const phaseWindows = [...byWall.values()].filter(raw =>
      raw.identity?.task_id === TASK_ID && Number.isInteger(raw.identity?.attempt));
    for (const lifetime of zipScenario.zip_worker_lifetime) {
      if (Number.isFinite(lifetime.spawned_at) && Number.isFinite(lifetime.process_entered_at)
        && lifetime.process_entered_at > lifetime.spawned_at) {
        phaseWindows.push({kind: 'derived_window', name: 'zip.worker_process_startup',
          worker_role: lifetime.role, wall_start_ms: lifetime.spawned_at,
          wall_end_ms: lifetime.process_entered_at,
          duration_ms: Number((lifetime.process_entered_at - lifetime.spawned_at).toFixed(3)),
          completed: true, source: 'Node spawn -> worker.process_entered'});
      }
      if (Number.isFinite(lifetime.claim_begun_at) && Number.isFinite(lifetime.claimed_at)
        && lifetime.claimed_at > lifetime.claim_begun_at) {
        phaseWindows.push({kind: 'derived_window', name: 'zip.worker_claim',
          worker_role: lifetime.role, wall_start_ms: lifetime.claim_begun_at,
          wall_end_ms: lifetime.claimed_at,
          duration_ms: Number((lifetime.claimed_at - lifetime.claim_begun_at).toFixed(3)),
          completed: true, source: 'worker.claim_begin -> worker.task_claimed',
          claim_identity: lifetime.claim_identity});
      }
    }
    const scanCycle = phaseWindows.find(raw => raw.name === 'zip.scan');
    const confirmedAt = Date.parse(info.confirmation.confirmed_at || '');
    const scanWaitedFrom = Math.max(scanCycle?.wall_end_ms ?? NaN,
      info.scanWorker?.endedAt ?? NaN);
    if (Number.isFinite(scanWaitedFrom) && Number.isFinite(confirmedAt) && confirmedAt >= scanWaitedFrom) {
      phaseWindows.push({kind: 'derived_window', name: 'zip.awaiting_confirmation',
        worker_role: 'between_workers', wall_start_ms: scanWaitedFrom,
        wall_end_ms: confirmedAt, duration_ms: Number((confirmedAt - scanWaitedFrom).toFixed(3)),
        completed: true, source: 'max(zip.scan.wall_end_ms, scanWorker.exit) -> confirmation.confirmed_at'});
    }
    zipScenario.zip_import_phase_windows = phaseWindows;
    const byPhase = {};
    for (const name of [...new Set(phaseWindows.map(raw => raw.name))]) {
      byPhase[name] = overlapSummary(zipScenario.actions, phaseWindows.filter(raw => raw.name === name));
    }
    zipScenario.overlap_zip_import_phase_windows = byPhase;
    const workLifetime = zipScenario.zip_worker_lifetime.find(raw => raw.role === 'work');
    zipScenario.coarse_zip_worker_lifetime_overlap = workLifetime ? overlapSummary(zipScenario.actions,
      [{wall_start_ms: workLifetime.spawned_at, wall_end_ms: workLifetime.exited_at, completed: true}]) : null;
    if (zipScenario.coarse_zip_worker_lifetime_overlap)
      zipScenario.coarse_zip_worker_lifetime_overlap.notBusinessEvidence = true;
  }
  const v19Scenario = report.scenarios?.find(scenario => scenario.scenario === 'v19-multipart-finalize');
  if (v19Scenario?.ingestion) {
    const info = v19Scenario.ingestion;
    const diagnostic = parseWorkerDiagnostics(info.worker.stderr || '');
    info.workerDiagnostics = diagnostic;
    delete info.worker.stderr;
    v19Scenario.worker_lifetime = buildWorkerLifetime('v19-finalize', info.worker, diagnostic, info.taskId);
    const stageWindows = info.timings?.windows || [];
    v19Scenario.v19_finalize_phase_windows = stageWindows;
    v19Scenario.overlap_v19_finalize_phase_windows = Object.fromEntries(
      [...new Set(stageWindows.map(window => window.name))].map(name => [
        name, readOverlapSummary(v19Scenario.actions, stageWindows.filter(window => window.name === name)),
      ]),
    );
    v19Scenario.session_request_overlap = readOverlapSummary(v19Scenario.actions,
      stageWindows.filter(window => window.completed === true));
    v19Scenario.coarse_v19_worker_lifetime_overlap = readOverlapSummary(v19Scenario.actions,
      [{wall_start_ms: info.worker.startedAt, wall_end_ms: info.worker.endedAt, completed: true}]);
    v19Scenario.coarse_v19_worker_lifetime_overlap.notBusinessEvidence = true;
    v19Scenario.v19_confirmed_import = null;
    if (info.confirmed) {
      const confirmed = info.confirmed;
      const serverStandalone = parseWorkerDiagnostics((logs || []).join(''));
      const confirmedWindowNames = ['v19.confirmed.fifo_wait', 'v19.confirmed.fifo_recheck',
        'v19.confirmed.import_write'];
      const standaloneWindows = serverStandalone.windows.filter(window =>
        window.completed === true && window.identity?.project_id === v19Scenario.projectId
        && window.identity?.upload_id === info.uploadId && confirmedWindowNames.includes(window.name));
      const startTrace = confirmed.startServerRequestId ? traces.get(confirmed.startServerRequestId) : null;
      const startAcceptWindows = (startTrace?.windows || []).filter(window =>
        window.name === 'v19.confirmed.start_accept' && window.identity?.upload_id === info.uploadId);
      const windowsFor = name => standaloneWindows.filter(window => window.name === name);
      const overlapFor = name => readOverlapSummary(confirmed.actions || [], windowsFor(name));
      const writeWindows = windowsFor('v19.confirmed.import_write');
      const writeReadActions = (confirmed.writeReadRuns || []).flatMap(run => run.actions || []).filter(action => !action.error);
      v19Scenario.v19_confirmed_import = {
        clock_basis: 'epoch-ms server time_ns wall; browser read samples use Node Date.now on the same runner',
        start_at: confirmed.confirmStartedAt,
        start_http_trace: startTrace ? {request_id: startTrace.request_id, endpoint: startTrace.endpoint,
          status_code: startTrace.status_code, total_ms: startTrace.total_ms, headers_ms: startTrace.headers_ms,
          request_bytes: startTrace.request_bytes, response_bytes: startTrace.response_bytes,
          sql_cumulative_ms: startTrace.sql_cumulative_ms ?? null, stages_ms: startTrace.stages_ms} : null,
        start_accept_windows: startAcceptWindows,
        start_accept_overlap: readOverlapSummary(confirmed.actions || [], startAcceptWindows),
        confirmed_phase_windows: Object.fromEntries(confirmedWindowNames.map(name =>
          [name, windowsFor(name)])),
        confirmed_phase_overlap: Object.fromEntries(confirmedWindowNames.map(name =>
          [name, overlapFor(name)])),
        confirmed_write_phase_overlap: readOverlapSummary(writeReadActions, writeWindows),
        confirmed_write_read_runs: (confirmed.writeReadRuns || []).map(run => ({
          threshold: run.threshold, phase_progress_at_start: run.phaseProgress, startedAt: run.startedAt,
          actions: (run.actions || []).map(action => ({action: action.action, error: action.error ?? null,
            actionableMs: action.actionableMs ?? null, sampleCount: (action.samples || []).length})),
        })),
        confirmed_phase_timeline: confirmed.phaseTimeline || [],
        action_timing_relative_to_confirm_ms: Object.fromEntries((confirmed.actions || []).map(action =>
          [action.action, action.readyAt != null ? action.readyAt - confirmed.confirmStartedAt : null])),
        response_timing: {startRequestSeenAt: confirmed.startRequestSeenAt,
          startResponseAt: confirmed.startResponseAt, startResponseReceivedAt: confirmed.startResponseReceivedAt,
          startResponseStatus: confirmed.startResponseStatus, terminalSeenAt: confirmed.terminal?.seenAt ?? null},
        ack: confirmed.ack, terminal: confirmed.terminal,
        materials_total_before: info.formalWrites?.materialTotal ?? null,
        materials_total_after: confirmed.materialsTotalAfter,
        material_list_projected_boxes_total_after: confirmed.materialListProjectedBoxesTotalAfter,
        confirm_dialog_message: confirmed.confirmDialogMessage,
        worker_lifetime: 'NOT_APPLICABLE_IN_PROCESS_THREAD: confirmed import runs in an existing in-process v19 thread; only measured stage windows, no fabricated OS process lifetime',
      };
      v19Scenario.v19_import_write_after_confirmation = readOverlapSummary(writeReadActions, writeWindows);
    }
  }
  report.clockBasis = {
    wall: 'epoch milliseconds: browser Date.now and server time_ns()/1e6 on the same runner',
    monotonic: 'perf_counter_ns process-local start/end; duration_ms only, not compared across processes',
  };
  const samples = (report.scenarios || []).flatMap(scenario => (scenario.actions || []).flatMap(action => action.samples || []));
  const createActions = (report.scenarios || []).map(scenario =>
    ({scenario: scenario.scenario, action: scenario.actions?.find(action => action.action === 'create') || null}));
  const upload = report.scenarios?.find(scenario => scenario.scenario === 'image-upload');
  const zip = report.scenarios?.find(scenario => scenario.scenario === 'zip-worker');
  const v19 = report.scenarios?.find(scenario => scenario.scenario === 'v19-multipart-finalize');
  const uploadBusinessCount = upload?.overlap_upload_owner_write_window?.count ?? 0;
  const zipBusinessCount = zip?.overlap_zip_import_phase_windows?.['zip.import_write']?.count ?? 0;
  report.summary = {
    perAction: ['algorithms', 'tasks', 'create'].map(action => {
      const values = (report.scenarios || []).map(scenario => scenario.actions?.find(row => row.action === action)?.actionableMs ?? null);
      const finite = values.filter(Number.isFinite);
      return {action, valuesMs: values, minMs: finite.length ? Math.min(...finite) : null,
        maxMs: finite.length ? Math.max(...finite) : null};
    }),
    lifecycle: createActions.map(({scenario, action}) => ({scenario,
      lifecycle: action?.lifecycle || null, action_observed: Boolean(action),
      action_error: action?.error ?? null})),
    requestOutcomes: {apiSamples: samples.length,
      status2xx: samples.filter(row => Number.isInteger(row.status) && row.status >= 200 && row.status < 300).length,
      statusOther: samples.filter(row => Number.isInteger(row.status) && row.status >= 400).length,
      requestFailed: samples.filter(row => row.failure && row.failure !== 'still_pending_at_measurement_end').length,
      stillPendingAtMeasurementEnd: samples.filter(row => row.failure === 'still_pending_at_measurement_end').length,
      nonSuccess: samples.filter(row => row.failure || !Number.isInteger(row.status) || row.status < 200 || row.status >= 300)
        .map(row => ({action: row.action, method: row.method, pathname: row.pathname, status: row.status, failure: row.failure}))},
    overlap: {
      upload_http_window: upload?.overlap_upload_http_window?.count ?? null,
      upload_owner_write_window: upload ? uploadBusinessCount : null,
      zip_worker_lifetime: zip?.coarse_zip_worker_lifetime_overlap?.count ?? null,
      zip_import_phase_windows: zip ? Object.fromEntries(Object.entries(zip.overlap_zip_import_phase_windows || {})
        .map(([name, value]) => [name, value.count])) : null,
    },
    overlapValidity: {image: uploadBusinessCount > 0, zip: zipBusinessCount > 0},
    v19MultipartFinalize: v19 ? {
      identity: v19.ingestion.identity,
      worker: v19.ingestion.worker,
      task: v19.ingestion.task,
      result: v19.ingestion.result,
      phaseOverlap: v19.overlap_v19_finalize_phase_windows,
      sessionRequestOverlap: v19.session_request_overlap,
      coarseWorkerLifetimeOverlap: v19.coarse_v19_worker_lifetime_overlap,
      originalPopup: v19.ingestion.popup,
      formalWrites: v19.ingestion.formalWrites,
    } : null,
    v19ConfirmedImport: v19?.v19_confirmed_import ? {
      startAt: v19.v19_confirmed_import.start_at,
      terminal: v19.v19_confirmed_import.terminal,
      materialsTotalAfter: v19.v19_confirmed_import.materials_total_after,
      materialListProjectedBoxesTotalAfter: v19.v19_confirmed_import.material_list_projected_boxes_total_after,
      confirmedPhaseWindows: Object.fromEntries(Object.entries(v19.v19_confirmed_import.confirmed_phase_windows || {})
        .map(([name, rows]) => [name, rows.length])),
      confirmedPhaseWindowRaw: v19.v19_confirmed_import.confirmed_phase_windows,
      confirmedPhaseOverlap: v19.v19_confirmed_import.confirmed_phase_overlap,
      startAcceptOverlap: v19.v19_confirmed_import.start_accept_overlap,
      writeOverlap: v19.v19_confirmed_import.confirmed_write_phase_overlap,
      actionTimingRelativeToConfirmMs: v19.v19_confirmed_import.action_timing_relative_to_confirm_ms,
      responseTiming: v19.v19_confirmed_import.response_timing,
      confirmDialogMessage: v19.v19_confirmed_import.confirm_dialog_message,
    } : null,
    deviceRuntime: createActions.map(({scenario, action}) => ({scenario,
      status: action?.deviceRuntime?.ok === true && action?.deviceRuntime?.cpuAvailable === true ? 'CPU_DEVICE_RUNTIME_OK' : 'DEVICE_RUNTIME_UNAVAILABLE',
      observed: action?.deviceRuntime || null})),
    acceptance: {
      spaPreflight: report.preflight?.ok === true,
      originalThreeScenarios: (report.scenarios || []).length >= 3
        && report.scenarios.slice(0, 3).map(scenario => scenario.scenario).join(',') === 'idle,image-upload,zip-worker',
      v19MultipartFinalizeScenario: (report.scenarios || []).length === 4,
      actionsWithoutObservedError: (report.scenarios || []).length === 4
        && report.scenarios.every(scenario => (scenario.actions || []).length === 3
          && scenario.actions.every(action => action.error === null)),
      createLifecycleObserved: createActions.length === 4
        && createActions.every(({action}) => action?.lifecycle?.statesObserved?.shellVisible === true
          && action?.lifecycle?.statesObserved?.configOperable === true
          && action?.lifecycle?.statesObserved?.deviceReadCompleted === true
          && action?.lifecycle?.statesObserved?.verifyButtonVisibleClickable === true),
      deviceRuntimeOk: createActions.length === 4
        && createActions.every(({action}) => action?.deviceRuntime?.ok === true
          && action?.deviceRuntime?.cpuAvailable === true),
      decoupledConfigBeforeDeviceRead: createActions.length === 4
        && createActions.every(({action}) => {
          const lifecycle = action?.lifecycle;
          return Number.isFinite(lifecycle?.configOperable?.absoluteMs)
            && Number.isFinite(lifecycle?.deviceReadCompleted?.absoluteMs)
            && lifecycle.configOperable.absoluteMs < lifecycle.deviceReadCompleted.absoluteMs;
        }),
      v19MultipartFinalizeStoppedAtSelecting: Boolean(v19?.ingestion?.popup?.visible === true
        && v19?.ingestion?.popup?.serverStatus === 'selecting'
        && v19?.ingestion?.jobAfter?.status === 'selecting'
        && v19?.ingestion?.result?.scan_ready === true),
      v19NoAutomaticStartMaterialOrGt: Boolean(v19?.ingestion?.jobAfter?.status === 'selecting'
        && v19?.ingestion?.formalWrites?.materialTotal === 0
        && v19?.ingestion?.formalWrites?.annotationTotal === 0
        && !v19?.ingestion?.formalWrites?.reportPresent),
    },
  };
  report.summary.overlapValidity.image = report.summary.overlapValidity.image === true;
  report.summary.overlapValidity.zip = report.summary.overlapValidity.zip === true;
  return report;
}

test('training page reads under idle, real image ingestion and real ZIP Worker execution', async ({browser, request}, info) => {
  test.setTimeout(300_000);
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-ingest-read-baseline-'));
  const serverImportDir = join(data, 'server-imports');
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', MC_PERFORMANCE_DIAGNOSTICS: '1',
    MC_SERVER_IMPORT_DIR: serverImportDir, YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child, logs} = await startServer(env);
  const report = {schema: 'training-ingestion-read-baseline/v4', baselineSha:
    execFileSync('git', ['rev-parse', 'HEAD'], {encoding: 'utf8'}).trim(),
    version: readFileSync('VERSION.txt', 'utf8').trim(),
    environment: {platform: process.platform, arch: process.arch, node: process.version,
      cpus: os.cpus().length, browser: browser.version(), diagnosticsOptIn: true},
    fixture: {projects: 4, algorithmsPerProject: 1, initialMaterials: 0, initialTrainingTasks: 0,
      uploadImages: Number(process.env.MC_BASELINE_UPLOAD_IMAGES || 80), zipImages: ZIP_IMAGES,
      v19MultipartImages: V19_ZIP_IMAGES, v19MultipartParts: 2},
    preflight: null, failure: null, scenarios: []};

  let testFailure = null;
  try {
    report.preflight = await checkSpaPreflight(browser, request, origin, info);
    if (!report.preflight.ok) throw new Error(`SPA_PREFLIGHT_FAILED: ${report.preflight.reason}`);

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
    const uploadResponseWork = [];
    uploadPage.on('request', req => {
      if (req.method() === 'POST' && new URL(req.url()).pathname === `/api/projects/${upload.projectId}/images`) {
        const row = {startedAt: Date.now(), finishedAt: null, status: null, serverTiming: null,
          responseBytes: null, serverRequestId: null, batchId: null, uploadRequestId: null};
        uploadRequests.set(req, row);
        uploadHttp.push(row);
      }
    });
    uploadPage.on('response', resp => {
      const row = uploadRequests.get(resp.request());
      if (!row) return;
      row.finishedAt = Date.now(); row.status = resp.status();
      row.serverTiming = parseServerTiming(resp.headers()['server-timing'] || '');
      row.serverRequestId = resp.headers()['x-request-id'] || null;
      const length = Number(resp.headers()['content-length']);
      row.responseBytes = Number.isFinite(length) ? length : null;
      uploadResponseWork.push(resp.json().then(payload => {
        row.batchId = typeof payload?.batch_id === 'string' ? payload.batch_id : null;
        row.uploadRequestId = row.batchId;
      }).catch(() => {}));
    });
    await uploadPage.locator('.uppy-Dashboard input[type=file]').first().setInputFiles(uploadFiles);
    const uploadButton = uploadPage.locator('.uppy-StatusBar-actionBtn--upload');
    await expect(uploadButton).toBeVisible({timeout: 15000});
    // Start the independent read measurements at the same time as the real
    // user upload click. Waiting for uploadHttp[0] before opening the
    // read pages preserved the old coupled-form assumption that a slow
    // device GET would still be pending; the decoupled form can render in
    // sub-second time, so that wait made the read pages miss the real
    // owner writes. This is measurement scheduling only: no request,
    // workload, write window or overlap acceptance is delayed or weakened.
    // This exact ordering passed hosted source 5214f539 (run 50511474182,
    // artifact 17319655882) with real upload owner overlap=5 and ZIP
    // import_write overlap=1 while config was usable well before device
    // completion; the later mother-model test-only fix is unrelated to this
    // measurement and must not invalidate its raw evidence. The same
    // create-first overlap now runs for both upload and ZIP scenarios.
    const uploadActionsPromise = measureScenario(browser, origin, upload, 'image-upload', {createFirst: true});
    await uploadButton.click();
    await expect.poll(() => uploadHttp[0]?.startedAt ?? null, {timeout: 30000}).not.toBeNull();
    const uploadScenario = {scenario: 'image-upload', projectId: upload.projectId,
      algorithmId: upload.algorithmId};
    report.scenarios.push(uploadScenario);
    uploadScenario.actions = await uploadActionsPromise;
    await expect(uploadPage.getByText(new RegExp(`服务器已确认 ${uploadCount} \\/ ${uploadCount} 张`))).toBeVisible({timeout: 120000});
    await expect(uploadPage.locator('.upload-confirmation .uc-summary')).toContainText(new RegExp(`等待处理\\s*${uploadCount}\\s*张`), {timeout: 30000});
    await expect(uploadPage.locator('.upload-result')).toContainText(new RegExp(`成功\\s*${uploadCount}\\s*.*失败\\s*0`));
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
    await Promise.all(uploadResponseWork);
    for (const row of uploadHttp) {
      const receipt = receipts.find(item => item.requestId === row.batchId || item.requestId === row.uploadRequestId);
      if (receipt) row.uploadRequestId = receipt.requestId;
    }
    const materialPage = await (await request.get(`${origin}/api/v61/projects/${upload.projectId}/materials?reader_view=true&page=1&page_size=48`)).json();
    const uploadInfo = {startedAt: uploadHttp[0]?.startedAt ?? null, finishedAt: uploadHttp.at(-1)?.finishedAt ?? null,
      httpRequests: uploadHttp, receipts,
      successfulMembers: receipts.reduce((sum, row) => sum + row.manifestMembers, 0),
      failedMembers: receipts.reduce((sum, row) => sum + row.failedMembers, 0),
      materialTotal: materialPage.total,
      materialSampleIds: (materialPage.items || []).slice(0, 5).map(item => item.id)};
    uploadScenario.ingestion = uploadInfo;
    await uploadContext.close();
    console.log('BASELINE_UPLOAD', JSON.stringify(uploadInfo));

    // 3. Real durable server-ZIP task: scan via Worker process, confirm, then let a
    // second Worker process perform the real extraction/indexing phases.
    const zip = await createProject(request, origin, '并发基线-ZIP-入库');
    const common = ['tools/seed_server_zip_baseline_fixture.py', '--data-dir', data,
      '--project-id', zip.projectId, '--task-id', TASK_ID, '--images', String(ZIP_IMAGES)];
    execFileSync(PYTHON, [...common, '--action', 'seed'], {env, stdio: 'ignore'});
    const scanWorker = startWorker(data, env);
    const scanRun = await scanWorker.promise;
    const taskUrl = `${origin}/api/v62/projects/${zip.projectId}/tasks/${TASK_ID}`;
    await expect.poll(async () => (await (await request.get(taskUrl)).json()).status, {timeout: 30000})
      .toBe('AWAITING_CONFIRMATION');
    execFileSync(PYTHON, [...common, '--action', 'confirm'], {env, stdio: 'ignore'});
    const workWorker = startWorker(data, env);
    // In the ZIP scenario start with the real TrainingCreate read. Its device
    // GET is a real observed read (not a synthetic delay) and remains in
    // flight across the Worker's actual import_write windows. The shorter
    // algorithm read raced that phase boundary (5214 passed, 894 missed)
    // once decoupling made the read page faster; desktop task reads follow
    // the same real 3-action measurement without changing windows/gates.
    const zipActions = await measureScenario(browser, origin, zip, 'zip-worker', {createFirst: true});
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
    const zipInfo = {taskId: TASK_ID, scanWorker: {exitCode: scanRun.code, startedAt: scanRun.startedAt, endedAt: scanRun.endedAt,
      stderr: scanRun.stderr},
      workWorker: {exitCode: workRun.code, startedAt: workRun.startedAt, endedAt: workRun.endedAt,
        stderr: workRun.stderr},
      terminalStatus: finalTask.status, terminalTask: finalTask,
      timings, timingsOrigin: 'scan/extract/publish import-timings.json retained after the second Worker run',
      scanResult, scanFinal, confirmation,
      importedMembers: scanFinal.imported, scanDuplicates: scanFinal.duplicates,
      materialTotal: zipMaterials.total,
      materialSampleIds: (zipMaterials.items || []).slice(0, 5).map(item => item.id)};
    const zipScenario = {scenario: 'zip-worker', projectId: zip.projectId, algorithmId: zip.algorithmId,
      actions: zipActions, ingestion: zipInfo};
    report.scenarios.push(zipScenario);
    console.log('BASELINE_ZIP', JSON.stringify({scenario: 'zip-worker', scanMs: scanRun.endedAt - scanRun.startedAt,
      workMs: workRun.endedAt - workRun.startedAt, taskStatus: finalTask.status,
      actions: zipActions.map(a => ({action: a.action, actionableMs: a.actionableMs, error: a.error, requests: a.samples.length})),
      timings: timings.stages, materialTotal: zipMaterials.total}));

    // 4. The formal browser v19 multipart route on a newly accepted default
    // local upload. Upload real parts before readings; start the independent
    // Worker after complete without delays, then read TrainingCreate through
    // its real pages until the original ZIP popup reports selecting.
    const v19 = await createProject(request, origin, '并发基线-浏览器multipart-finalize');
    const v19Context = await browser.newContext();
    const v19Api = v19Context.request;
    const v19Archive = execFileSync(PYTHON, ['-c', [
      'from PIL import Image',
      'import io, sys, zipfile',
      'count = int(sys.argv[1])',
      'out = io.BytesIO()',
      "with zipfile.ZipFile(out, 'w', compression=zipfile.ZIP_STORED) as archive:",
      '    for index in range(count):',
      "        image = Image.new('RGB', (240, 180), (index % 251, (index * 7) % 251, (index * 13) % 251))",
      '        encoded = io.BytesIO()',
      "        image.save(encoded, format='JPEG', quality=70)",
      "        archive.writestr(f'images/train/{index:04d}.jpg', encoded.getvalue())",
      "        archive.writestr(f'labels/train/{index:04d}.txt', '0 0.5 0.5 0.2 0.2')",
      "    archive.writestr('data.yaml', 'train: images/train\\nnames: [fire]\\n')",
      "    archive.writestr('raw-padding.bin', bytes(4 * 1024 * 1024 + 4096))",
      'sys.stdout.buffer.write(out.getvalue())',
    ].join('\n'), String(V19_ZIP_IMAGES)], {maxBuffer: 32 * 1024 * 1024});
    const v19PartSize = 4 * 1024 * 1024;
    const v19Base = `${origin}/api/v19/projects/${v19.projectId}`;
    const v19UploadStartedAt = Date.now();
    const sessionResponse = await v19Api.post(v19Base + '/datasets/default/import/uploads', {
      data: {file_name: 'baseline-browser-v19.zip', file_size: v19Archive.length,
        fingerprint: 'baseline-browser-v19', part_size: v19PartSize},
    });
    expect(sessionResponse.ok(), await sessionResponse.text()).toBe(true);
    const session = await sessionResponse.json();
    const uploadId = session.upload_id;
    expect(typeof uploadId).toBe('string');
    expect(session.total_parts).toBeGreaterThanOrEqual(2);
    const uploadedParts = [];
    for (let index = 0; index < session.total_parts; index += 1) {
      const start = index * v19PartSize;
      const end = Math.min(v19Archive.length, start + v19PartSize);
      const partStartedAt = Date.now();
      const partResponse = await v19Api.put(`${v19Base}/import/uploads/${uploadId}/parts/${index}`, {
        data: v19Archive.subarray(start, end),
        headers: {'Content-Type': 'application/octet-stream'},
        timeout: 60000,
      });
      expect(partResponse.ok(), await partResponse.text()).toBe(true);
      uploadedParts.push({index, bytes: end - start, startedAt: partStartedAt, finishedAt: Date.now(),
        status: partResponse.status()});
    }
    const v19UploadFinishedAt = Date.now();
    const sharedSelectingContext = await browser.newContext();
    const selectingPage = await sharedSelectingContext.newPage();
    await selectingPage.goto(origin, {waitUntil: 'domcontentloaded'});
    await expect.poll(() => selectingPage.evaluate(() => Boolean(state.uiReady && window.ZipImportRuntime
      && typeof window.ZipImportRuntime.reconcile === 'function'
      && typeof window.ZipImportRuntime.openTask === 'function')), {timeout: 30000}).toBe(true);

    // The real reads begin first, with no artificial delay in requests or
    // Worker. complete is the next normal browser HTTP operation and is
    // followed immediately by spawning the real storage Worker.
    const v19ActionsPromise = measureScenario(browser, origin, v19, 'v19-multipart-finalize', {createFirst: true});
    const completeStartedAt = Date.now();
    const completeResponse = await v19Api.post(`${v19Base}/import/uploads/${uploadId}/complete`);
    const completeFinishedAt = Date.now();
    expect(completeResponse.status(), await completeResponse.text()).toBe(202);
    const completeJob = await completeResponse.json();
    const expectedTaskId = 'v19-finalize-' + createHash('sha256')
      .update(`${v19.projectId}\0${uploadId}`).digest('hex').slice(0, 32);
    const jobAfterComplete = JSON.parse(readFileSync(join(data, 'projects', v19.projectId,
      'import_jobs', uploadId, 'job.json'), 'utf8'));
    expect(jobAfterComplete.id).toBe(uploadId);
    expect(jobAfterComplete.finalize_execution_owner).toBe('worker');
    expect(jobAfterComplete.finalize_task_id).toBe(expectedTaskId);
    expect(completeJob.status).toBe('merging');
    expect(completeJob.id).toBe(uploadId);
    expect(completeJob.finalize_execution_owner).toBeUndefined();
    expect(completeJob.finalize_task_id).toBeUndefined();

    const v19Worker = startWorker(data, env);
    const v19WorkerRun = await v19Worker.promise;
    const v19Actions = await v19ActionsPromise;
    const taskArtifacts = join(data, 'task_runtime', 'artifacts', expectedTaskId);
    const v19Timings = JSON.parse(readFileSync(join(taskArtifacts, 'finalize', 'timings.json'), 'utf8'));
    const v19Result = JSON.parse(readFileSync(join(taskArtifacts, 'finalize', 'result.json'), 'utf8'));
    const v19Task = readTaskRecord(join(data, 'task_runtime', 'tasks.sqlite3'), expectedTaskId);
    const jobAfterWorker = JSON.parse(readFileSync(join(data, 'projects', v19.projectId,
      'import_jobs', uploadId, 'job.json'), 'utf8'));
    expect(jobAfterWorker.status).toBe('selecting');
    expect(jobAfterWorker.phase).toBe('WAITING_CONFIRMATION');
    expect(v19Result.finalize_task_id).toBe(expectedTaskId);
    expect(v19Result.upload_id).toBe(uploadId);
    expect(v19Result.project_id).toBe(v19.projectId);
    expect(v19Result.execution_owner).toBe('worker');
    expect(v19Result.scan_ready).toBe(true);
    expect(v19Result.worker_pid).not.toBe(process.pid);
    expect(v19Task?.task_id).toBe(expectedTaskId);
    expect(v19Task?.project_id).toBe(v19.projectId);
    expect(v19Task?.kind).toBe('MATERIAL_IMPORT');
    expect(v19Task?.status).toBe('AWAITING_CONFIRMATION');
    expect(v19Task?.attempt).toBe(1);
    expect(v19Task?.result_ref).toBe('finalize/result.json');
    // The repository clears the live worker_id after a completed attempt;
    // the immutable finalize result retains the worker_id that executed it.
    expect(v19Task?.worker_id == null).toBe(true);
    expect(typeof v19Result.worker_id).toBe('string');
    expect(v19Result.worker_id.length).toBeGreaterThan(0);
    expect(v19Timings.windows.every(window => window.identity?.project_id === v19.projectId
      && window.identity?.upload_id === uploadId && window.identity?.task_id === expectedTaskId)).toBe(true);
    expect([...new Set(v19Timings.windows.map(window => window.name))].sort()).toEqual([
      'v19.finalize.merge', 'v19.finalize.scan', 'v19.finalize.to_selecting', 'v19.finalize.verify',
    ]);

    // Original ZIP popup is the user-visible authority. Reconcile reads the
    // same server job; no start is posted and no formal material/GT is written.
    // Bind the classic workspace now that its bootstrap has long settled; the
    // workspace defaults to another existing project when several are present.
    await selectingPage.evaluate(project => { state.project = project; }, v19.project);
    const openedOriginalTask = await selectingPage.evaluate(async id => {
      await window.ZipImportRuntime.reconcile('baseline-v19');
      const opened = await window.ZipImportRuntime.openTask(id);
      return opened ? {id: opened.id || null, status: opened.status || null,
        stage: opened.stage || null, message: opened.message || null} : null;
    }, uploadId);
    let popup = null;
    await expect.poll(async () => {
      popup = await selectingPage.evaluate(id => {
        const root = document.querySelector(`.zip411[data-zip-runtime="1"][data-zip-job="${id}"]`);
        const shown = Boolean(root && root.getClientRects().length);
        const live = (typeof state !== 'undefined' && state.import411) || {};
        return {visible: shown, domJobId: root?.getAttribute('data-zip-job') || null,
          jobId: live.jobId || null, serverStatus: live.serverStatus || null,
          stage: document.querySelector('.zip411 #zipDurableStage')?.textContent || live.stage || null,
          message: document.querySelector('.zip411 #zipDurableMsg')?.textContent || live.message || null};
      }, uploadId);
      return popup.visible && popup.serverStatus === 'selecting';
    }, {timeout: 30000}).toBe(true);
    const jobAfterPopup = await (await v19Api.get(`${v19Base}/import/jobs/${uploadId}`)).json();
    const v19Materials = await (await v19Api.get(`${origin}/api/v61/projects/${v19.projectId}/materials?reader_view=true&page=1&page_size=48`)).json();
    expect(jobAfterPopup.status).toBe('selecting');
    expect(jobAfterPopup.finalize_execution_owner).toBeUndefined();
    expect(jobAfterPopup.finalize_task_id).toBeUndefined();
    expect(v19Materials.total).toBe(0);
    const formalReportPresent = Boolean(jobAfterWorker.report?.imported_images || jobAfterWorker.formal_commit_completed
      || jobAfterWorker.status === 'running' || jobAfterWorker.status === 'done');
    expect(formalReportPresent).toBe(false);
    const originalLabelButton = selectingPage.getByRole('button', {name: '一键使用原始标签', exact: true});
    await expect(originalLabelButton).toBeVisible({timeout: 10000});
    await originalLabelButton.click();
    const sampleChoice = await selectingPage.evaluate(id => {
      window.ZipImportRuntime.setSampleKind(id, 'positive');
      window.ZipImportRuntime.toggleSampleChoice(id, 'positive', 'fire', true);
      return window.ZipImportRuntime.reviewSnapshot(id)?.sample || null;
    }, uploadId);
    expect(sampleChoice?.kind).toBe('positive');
    expect(sampleChoice?.labels).toContain('fire');
    // The original user-visible confirmation path, now after selecting.  Start
    // an independent set of real TrainingCreate business GETs first so the
    // confirmed worker's actual write window can be observed concurrently.
    let notifyFirstRead;
    const firstReadStarted = new Promise(resolve => { notifyFirstRead = resolve; });
    let firstReadNotified = false;
    const v19ConfirmedActionsPromise = measureScenario(browser, origin, v19, 'v19-confirmed-import',
      {createFirst: true, onRequest: () => {
        if (!firstReadNotified) { firstReadNotified = true; notifyFirstRead(); }
      }});
    await firstReadStarted;
    let confirmDialogMessage = '';
    let startRequestSeenAt = null;
    selectingPage.on('request', request => {
      if (request.method() === 'POST' && new URL(request.url()).pathname
          === `/api/v19/projects/${v19.projectId}/import/jobs/${uploadId}/start`) startRequestSeenAt = Date.now();
    });
    selectingPage.once('dialog', async dialog => {
      confirmDialogMessage = dialog.message();
      await dialog.accept();
    });
    const confirmButton = selectingPage.locator('[data-zip-confirm-button]:visible').first();
    await confirmButton.scrollIntoViewIfNeeded();
    await expect(confirmButton).toBeEnabled({timeout: 30000});
    const startRequestPromise = selectingPage.waitForRequest(request => request.method() === 'POST'
      && new URL(request.url()).pathname === `/api/v19/projects/${v19.projectId}/import/jobs/${uploadId}/start`);
    const startResponsePromise = selectingPage.waitForResponse(response => response.request().method() === 'POST'
      && new URL(response.url()).pathname === `/api/v19/projects/${v19.projectId}/import/jobs/${uploadId}/start`);
    const confirmStartedAt = Date.now();
    await confirmButton.click();
    await startRequestPromise;
    const startResponseAt = Date.now();
    const startResponse = await startResponsePromise;
    const startResponseReceivedAt = Date.now();
    expect(startResponse.status(), await startResponse.text()).toBe(200);
    const startAck = await startResponse.json();
    expect(startAck.id).toBe(uploadId);
    expect(startAck.status).toBe('running');
    let confirmedJob = null;
    let confirmedJobSeenAt = null;
    const confirmedPhaseTimeline = [];
    const pendingWriteReads = [];
    const writeReadRuns = [];
    const writeThresholds = [20, 55, 85];
    for (let index = 0; index < 600; index += 1) {
      const observed = await v19Api.get(`${v19Base}/import/jobs/${uploadId}`);
      expect(observed.ok(), await observed.text()).toBe(true);
      confirmedJob = await observed.json();
      const phaseProgress = Number(confirmedJob.phase_progress);
      confirmedPhaseTimeline.push({at: Date.now(), status: confirmedJob.status,
        phase: confirmedJob.phase || null, progress: confirmedJob.progress ?? null,
        phaseProgress: Number.isFinite(phaseProgress) ? phaseProgress : null,
        phaseCompleted: confirmedJob.phase_completed ?? null,
        phaseTotal: confirmedJob.phase_total ?? null});
      if (confirmedJob.status === 'running' && confirmedJob.phase === 'ANNOTATION_PARSE'
          && Number.isFinite(phaseProgress)) {
        for (const threshold of writeThresholds) {
          if (phaseProgress < threshold || pendingWriteReads.some(run => run.threshold === threshold)) continue;
          const startedAt = Date.now();
          pendingWriteReads.push({threshold, phaseProgress, startedAt,
            promise: measureScenario(browser, origin, v19, `v19-confirmed-write-${threshold}`,
              {createFirst: true}).catch(error => [{error: String(error?.message || error), samples: []}])});
        }
      }
      if (['done', 'failed', 'cancelled', 'canceled'].includes(confirmedJob.status)) {
        confirmedJobSeenAt = Date.now();
        break;
      }
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    expect(confirmedJob?.status).toBe('done');
    for (const run of pendingWriteReads) {
      writeReadRuns.push({threshold: run.threshold, phaseProgress: run.phaseProgress,
        startedAt: run.startedAt, actions: await run.promise});
    }
    const v19ConfirmedActions = await v19ConfirmedActionsPromise;
    const confirmedMaterials = await (await v19Api.get(
      `${origin}/api/v61/projects/${v19.projectId}/materials?reader_view=true&page=1&page_size=48`)).json();
    expect(confirmedMaterials.total).toBe(V19_ZIP_IMAGES);
    const confirmedJobReport = confirmedJob.report || {};
    const v19ConfirmedInfo = {
      confirmStartedAt, confirmDialogMessage, startRequestSeenAt,
      startResponseAt, startResponseReceivedAt, startResponseStatus: startResponse.status(),
      startServerRequestId: startResponse.headers()['x-request-id'] || null,
      ack: {id: startAck.id, status: startAck.status, phase: startAck.phase || null,
        progress: startAck.progress ?? null, queue_position: startAck.queue_position ?? null},
      terminal: {status: confirmedJob.status, phase: confirmedJob.phase || null,
        progress: confirmedJob.progress ?? null, seenAt: confirmedJobSeenAt,
        importedImages: confirmedJobReport.imported_images ?? null,
        annotatedImages: confirmedJobReport.annotated_images ?? null,
        boxes: confirmedJobReport.boxes ?? null,
        failed: confirmedJobReport.failed ?? null,
        skipped: confirmedJobReport.skipped ?? null, error: confirmedJob.error || null},
      materialsTotalAfter: confirmedMaterials.total,
      materialListProjectedBoxesTotalAfter: (confirmedMaterials.items || []).reduce((sum, row) => sum + (Number(row.boxes_total) || 0), 0),
      actions: v19ConfirmedActions,
      phaseTimeline: confirmedPhaseTimeline,
      writeReadRuns,
    };
    const v19Info = {uploadId, uploadStartedAt: v19UploadStartedAt, uploadedParts, uploadFinishedAt: v19UploadFinishedAt,
      complete: {startedAt: completeStartedAt, finishedAt: completeFinishedAt,
        status: completeResponse.status(), job: completeJob},
      identity: {uploadId, completeJobId: completeJob.id, jobAfterWorkerId: jobAfterWorker.id,
        taskId: expectedTaskId, expectedTaskId, timingWindowsTaskIds: [...new Set(v19Timings.windows.map(w => w.identity?.task_id))],
        resultTaskId: v19Result.finalize_task_id, dbTaskId: v19Task?.task_id},
      worker: {exitCode: v19WorkerRun.code, startedAt: v19WorkerRun.startedAt, endedAt: v19WorkerRun.endedAt,
        stderr: v19WorkerRun.stderr},
      timings: v19Timings, result: v19Result, task: v19Task, jobAfter: jobAfterWorker,
      confirmed: v19ConfirmedInfo,
      openedOriginalTask,
      popup, jobAfterPopup, formalWrites: {materialTotal: v19Materials.total,
        annotationTotal: (v19Materials.items || []).reduce((sum, row) => sum + (Number(row.boxes_total) || 0), 0),
        reportPresent: formalReportPresent}, startedAt: v19UploadStartedAt};
    const v19Scenario = {scenario: 'v19-multipart-finalize', projectId: v19.projectId,
      algorithmId: v19.algorithmId, actions: v19Actions, ingestion: v19Info};
    report.scenarios.push(v19Scenario);
    console.log('BASELINE_V19_MULTIPART_FINALIZE', JSON.stringify({
      scenario: 'v19-multipart-finalize', uploadId, taskId: expectedTaskId,
      workerMs: v19WorkerRun.endedAt - v19WorkerRun.startedAt, workerExitCode: v19WorkerRun.code,
      jobStatus: jobAfterWorker.status, popup, materialTotal: v19Materials.total,
      timings: v19Timings.windows.map(window => ({name: window.name, durationMs: window.duration_ms})),
      actions: v19Actions.map(action => ({action: action.action, actionableMs: action.actionableMs,
        error: action.error, requests: action.samples.length})),
    }));
    await sharedSelectingContext.close();
    await v19Context.close();
  } catch (error) {
    testFailure = error;
    report.failure = {name: error?.name || 'Error',
      message: String(error?.message || error).slice(0, 3000)};
  } finally {
    let reportError = null;
    try {
      finalizeReport(report, logs);
      const out = info.outputPath('training-ingestion-baseline.json');
      writeFileSync(out, JSON.stringify(report, null, 2));
      await info.attach('training-ingestion-baseline',
        {body: JSON.stringify(report, null, 2), contentType: 'application/json'});
      console.log('BASELINE_SUMMARY', JSON.stringify(report.summary));
    } catch (error) {
      reportError = error;
      console.error('BASELINE_REPORT_ERROR', String(error?.message || error));
    }
    try { child.kill(); } catch {}
    if (!testFailure && reportError) testFailure = reportError;
  }
  if (testFailure) throw testFailure;
  expect(report.preflight?.ok).toBe(true);
  expect(report.scenarios).toHaveLength(4);
  expect(report.scenarios.flatMap(scenario => scenario.actions).every(action => action.error === null)).toBe(true);
  expect(report.summary.acceptance.deviceRuntimeOk, 'DEVICE_RUNTIME_UNAVAILABLE').toBe(true);
  expect(report.summary.acceptance.createLifecycleObserved).toBe(true);
  expect(report.summary.acceptance.decoupledConfigBeforeDeviceRead, 'DECOUPLED_CONFIG_NOT_BEFORE_DEVICE').toBe(true);
  expect(report.summary.overlapValidity.image, 'INVALID_OVERLAP: upload.owner.write').toBe(true);
  expect(report.summary.overlapValidity.zip, 'INVALID_OVERLAP: zip.import_write').toBe(true);
  expect(report.summary.acceptance.v19MultipartFinalizeStoppedAtSelecting,
    'V19_MULTIPART_FINALIZE_NOT_AT_SELECTING').toBe(true);
  expect(report.summary.acceptance.v19NoAutomaticStartMaterialOrGt,
    'V19_MULTIPART_FINALIZE_WROTE_OR_AUTOSTARTED').toBe(true);
});

function profilePercentile(sorted, fraction) {
  if (!sorted.length) return null;
  const index = Math.min(sorted.length - 1, Math.max(0, Math.ceil(sorted.length * fraction) - 1));
  return sorted[index];
}

function profileStats(rows, valueOf = row => row.durationMs, bytesOf = row => row.bytes || 0) {
  const values = rows.map(valueOf).filter(Number.isFinite).sort((left, right) => left - right);
  const totalMs = values.reduce((sum, value) => sum + value, 0);
  const bytes = rows.reduce((sum, row) => sum + Number(bytesOf(row) || 0), 0);
  const round = value => Number(value.toFixed(3));
  return {
    samples: values.length,
    totalMs: round(totalMs),
    meanMs: values.length ? round(totalMs / values.length) : null,
    p50Ms: profilePercentile(values, 0.5) == null ? null : round(profilePercentile(values, 0.5)),
    p95Ms: profilePercentile(values, 0.95) == null ? null : round(profilePercentile(values, 0.95)),
    bytes,
    mibPerSecond: totalMs > 0 ? round((bytes / 1024 / 1024) / (totalMs / 1000)) : null,
    perSecond: totalMs > 0 ? round(values.length / (totalMs / 1000)) : null,
  };
}

function profilePairMarks(events, base) {
  const starts = new Map();
  const samples = [];
  for (const event of events) {
    const index = event?.identity?.image_index;
    if (!Number.isInteger(index)) continue;
    if (event.name === `${base}.begin`) starts.set(index, event);
    if (event.name === `${base}.end` && starts.has(index)) {
      const begin = starts.get(index);
      samples.push({image_index: index,
        durationMs: Number(((event.monotonic_ns - begin.monotonic_ns) / 1e6).toFixed(3))});
    }
  }
  return samples.sort((left, right) => left.image_index - right.image_index);
}

function profileRanges(rows, total, valueOf = row => row.durationMs) {
  const ranges = [
    {name: '1-300', first: 1, last: 300},
    {name: '701-1000', first: 701, last: 1000},
    {name: '1001-1300', first: 1001, last: 1300},
    {name: '1301-end', first: 1301, last: total},
  ];
  return ranges.map(range => {
    const selected = rows.filter(row => row.image_index >= range.first && row.image_index <= range.last);
    const stats = profileStats(selected, valueOf, row => 0);
    return {...range, ...stats, imagesPerSecond: stats.perSecond};
  });
}

test('ZIP multipart late-stage throughput profile', async ({request}, info) => {
  test.skip(!ZIP_PROFILE_IMAGES, 'opt-in MC_ZIP_PROFILE_IMAGES is required for the hosted-only profile');
  test.setTimeout(1_500_000);
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-zip-stage-profile-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', MC_PERFORMANCE_DIAGNOSTICS: '1',
    MC_SERVER_IMPORT_DIR: join(data, 'server-imports'), YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const report = {
    schema: 'zip-stage-profile/v1',
    baselineSha: execFileSync('git', ['rev-parse', 'HEAD'], {encoding: 'utf8'}).trim(),
    version: readFileSync('VERSION.txt', 'utf8').trim(),
    generatedAt: new Date().toISOString(),
    environment: {platform: process.platform, arch: process.arch, node: process.version, cpus: os.cpus().length},
    fixture: {requestedImages: ZIP_PROFILE_IMAGES, partSizeBytes: ZIP_PROFILE_PART_SIZE,
      targetArchiveBytes: ZIP_PROFILE_TARGET_BYTES, compression: 'ZIP_STORED',
      image: '240x180 JPEG quality 70, deterministic RGB', label: 'one YOLO box, names:[fire]'},
    failure: null,
  };
  let server = null;
  let failure = null;
  try {
    server = await startServer(env);
    const {origin, logs, child} = server;
    const project = await createProject(request, origin, 'ZIP阶段吞吐基线');
    const base = `${origin}/api/v19/projects/${project.projectId}`;
    const archivePath = join(data, 'zip-stage-profile.zip');
    const archiveResult = JSON.parse(execFileSync(PYTHON, ['-c', [
      'from PIL import Image',
      'import io, json, os, sys, zipfile',
      'count = int(sys.argv[1]); path = sys.argv[2]; target = int(sys.argv[3])',
      "with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_STORED) as archive:",
      '    for index in range(count):',
      "        image = Image.new('RGB', (240, 180), (index % 251, (index * 7) % 251, (index * 13) % 251))",
      '        encoded = io.BytesIO()',
      "        image.save(encoded, format='JPEG', quality=70)",
      "        archive.writestr(f'images/train/{index:04d}.jpg', encoded.getvalue())",
      "        archive.writestr(f'labels/train/{index:04d}.txt', '0 0.5 0.5 0.2 0.2')",
      "    archive.writestr('data.yaml', 'train: images/train' + chr(10) + 'names: [fire]' + chr(10))",
      'base = os.path.getsize(path)',
      'padding = max(0, target - base - 180)',
      "with zipfile.ZipFile(path, 'a', compression=zipfile.ZIP_STORED) as archive:",
      "    info = zipfile.ZipInfo('profile-tail-padding.bin')",
      '    info.compress_type = zipfile.ZIP_STORED',
      "    with archive.open(info, 'w') as sink:",
      '        chunk = bytes(1024 * 1024)',
      '        while padding >= len(chunk):',
      '            sink.write(chunk); padding -= len(chunk)',
      '        if padding: sink.write(bytes(padding))',
      "print(json.dumps({'images': count, 'bytes': os.path.getsize(path), 'target': target}))",
    ].join('\n'), String(ZIP_PROFILE_IMAGES), archivePath, String(ZIP_PROFILE_TARGET_BYTES)],
    {encoding: 'utf8', maxBuffer: 1024 * 1024}));
    const archive = readFileSync(archivePath);
    const expectedParts = Math.ceil(archive.length / ZIP_PROFILE_PART_SIZE);
    report.fixture.archiveBytes = archive.length;
    report.fixture.parts = expectedParts;
    expect(archiveResult.images).toBe(ZIP_PROFILE_IMAGES);
    expect(archive.length).toBe(statSync(archivePath).size);
    if (ZIP_PROFILE_IMAGES >= 1301) expect(expectedParts).toBe(25);

    const sessionResponse = await request.post(base + '/datasets/default/import/uploads', {
      data: {file_name: 'zip-stage-profile.zip', file_size: archive.length,
        fingerprint: 'zip-stage-profile', part_size: ZIP_PROFILE_PART_SIZE},
      timeout: 60000,
    });
    const sessionRaw = await sessionResponse.text();
    expect(sessionResponse.ok(), sessionRaw).toBe(true);
    const session = JSON.parse(sessionRaw);
    expect(session.total_parts).toBe(expectedParts);
    const uploadId = session.upload_id;
    const uploadStartedAt = Date.now();
    const uploadedParts = [];
    const retries = [];
    const putPart = async (index, label) => {
      const start = index * ZIP_PROFILE_PART_SIZE;
      const end = Math.min(archive.length, start + ZIP_PROFILE_PART_SIZE);
      const began = process.hrtime.bigint();
      const response = await request.put(`${base}/import/uploads/${uploadId}/parts/${index}`, {
        data: archive.subarray(start, end), headers: {'Content-Type': 'application/octet-stream'}, timeout: 120000,
      });
      const elapsedMs = Number(process.hrtime.bigint() - began) / 1e6;
      const raw = await response.text();
      expect(response.ok(), raw).toBe(true);
      const payload = JSON.parse(raw);
      const row = {index, label, bytes: end - start, status: response.status(),
        completedAt: Date.now(), clientMs: Number(elapsedMs.toFixed(3)),
        serverRequestId: response.headers()['x-request-id'] || null,
        serverTiming: parseServerTiming(response.headers()['server-timing'] || ''),
        completedParts: Array.isArray(payload.completed_parts) ? payload.completed_parts.length : null,
        receivedBytes: typeof payload.received_bytes === 'number' ? payload.received_bytes : null,
        totalParts: typeof payload.total_parts === 'number' ? payload.total_parts : null,
        uploadProgress: typeof payload.upload_progress === 'number' ? payload.upload_progress : null,
      };
      return {row, payload};
    };
    for (let index = 0; index < expectedParts; index += 1) {
      const {row, payload} = await putPart(index, 'transfer');
      expect(row.completedParts).toBe(index + 1);
      expect(row.receivedBytes).toBe(Math.min(archive.length, (index + 1) * ZIP_PROFILE_PART_SIZE));
      expect(row.totalParts).toBe(expectedParts);
      expect(payload.completed_parts).toEqual(Array.from({length: index + 1}, (_, item) => item));
      uploadedParts.push(row);
      if (index === 0) {
        const retry = await putPart(0, 'retry');
        expect(retry.row.completedParts).toBe(1);
        expect(retry.row.receivedBytes).toBe(ZIP_PROFILE_PART_SIZE);
        expect(retry.row.totalParts).toBe(expectedParts);
        retries.push(retry.row);
      }
    }
    const uploadFinishedAt = Date.now();
    expect(uploadedParts.at(-1).receivedBytes).toBe(archive.length);
    expect(uploadedParts.filter(row => row.bytes === ZIP_PROFILE_PART_SIZE)).toHaveLength(expectedParts - 1);
    expect(uploadedParts.at(-1).bytes).toBeLessThan(ZIP_PROFILE_PART_SIZE);
    await new Promise(resolve => setTimeout(resolve, 150));
    const traces = parseServerTraces(logs);
    for (const row of [...uploadedParts, ...retries]) {
      const trace = traces.get(row.serverRequestId);
      expect(trace, `missing server trace for part ${row.index} ${row.label}`).toBeTruthy();
      row.serverTrace = trace;
      row.serverTotalMs = trace.total_ms ?? null;
      row.ackLockMs = Number.isFinite(trace.stages_ms?.['zip.multipart.ack_lock'])
        ? trace.stages_ms['zip.multipart.ack_lock'] : null;
      row.entryLockMs = Number.isFinite(trace.stages_ms?.['zip.multipart.entry_lock'])
        ? trace.stages_ms['zip.multipart.entry_lock'] : null;
      row.recheckLockMs = Number.isFinite(trace.stages_ms?.['zip.multipart.recheck_lock'])
        ? trace.stages_ms['zip.multipart.recheck_lock'] : null;
      row.metaReads = trace.counts?.['zip.multipart.meta_reads'] ?? null;
      row.partProbes = trace.counts?.['zip.multipart.part_probes'] ?? null;
      row.partStats = trace.counts?.['zip.multipart.part_stats'] ?? null;
    }
    const equalParts = uploadedParts.filter(row => row.bytes === ZIP_PROFILE_PART_SIZE);
    const third = Math.ceil(equalParts.length / 3);
    const partBuckets = {
      early: equalParts.slice(0, third),
      middle: equalParts.slice(third, third * 2),
      late: equalParts.slice(third * 2),
      tail: uploadedParts.filter(row => row.bytes < ZIP_PROFILE_PART_SIZE),
    };
    report.transfer = {
      uploadId, uploadStartedAt, uploadFinishedAt, wallMs: uploadFinishedAt - uploadStartedAt,
      bytes: archive.length, totalParts: expectedParts, retries: retries.length,
      retry: retries[0] ? {index: retries[0].index, completedParts: retries[0].completedParts,
        receivedBytes: retries[0].receivedBytes, serverTotalMs: retries[0].serverTotalMs,
        ackLockMs: retries[0].ackLockMs, metaReads: retries[0].metaReads,
        partProbes: retries[0].partProbes, partStats: retries[0].partStats} : null,
      buckets: Object.fromEntries(Object.entries(partBuckets).map(([name, rows]) => [name, {
        ...profileStats(rows, row => row.clientMs, row => row.bytes),
        serverTotalMs: profileStats(rows, row => row.serverTotalMs, row => row.bytes),
        ackLockMs: profileStats(rows, row => row.ackLockMs, row => row.bytes),
        entryLockMs: profileStats(rows, row => row.entryLockMs, row => row.bytes),
        recheckLockMs: profileStats(rows, row => row.recheckLockMs, row => row.bytes),
        metaReads: profileStats(rows, row => row.metaReads, row => 0),
        partProbes: profileStats(rows, row => row.partProbes, row => 0),
        partStats: profileStats(rows, row => row.partStats, row => 0),
      }])),
      parts: uploadedParts,
    };

    const completeBegan = process.hrtime.bigint();
    const completeStartedAt = Date.now();
    const completeResponse = await request.post(`${base}/import/uploads/${uploadId}/complete`, {timeout: 60000});
    const completeFinishedAt = Date.now();
    const completeMs = Number(process.hrtime.bigint() - completeBegan) / 1e6;
    const completeRaw = await completeResponse.text();
    expect(completeResponse.status(), completeRaw).toBe(202);
    const completeJob = JSON.parse(completeRaw);
    expect(completeJob.status).toBe('merging');
    expect(completeJob.id).toBe(uploadId);
    const expectedTaskId = 'v19-finalize-' + createHash('sha256')
      .update(`${project.projectId}\0${uploadId}`).digest('hex').slice(0, 32);
    const jobAfterComplete = JSON.parse(readFileSync(join(data, 'projects', project.projectId,
      'import_jobs', uploadId, 'job.json'), 'utf8'));
    expect(jobAfterComplete.id).toBe(uploadId);
    expect(jobAfterComplete.finalize_task_id).toBe(expectedTaskId);
    expect(jobAfterComplete.finalize_execution_owner).toBe('worker');
    report.preconfirm = {
      uploadId, jobId: jobAfterComplete.id, finalizeTaskId: expectedTaskId,
      complete: {status: completeResponse.status(), startedAt: completeStartedAt,
        finishedAt: completeFinishedAt, clientMs: Number(completeMs.toFixed(3)),
        serverTiming: parseServerTiming(completeResponse.headers()['server-timing'] || ''),
        serverRequestId: completeResponse.headers()['x-request-id'] || null},
    };

    const workerStartedAt = Date.now();
    const finalizeWorker = startWorker(data, env);
    const finalizeRun = await finalizeWorker.promise;
    const finalizeFinishedAt = Date.now();
    const taskArtifacts = join(data, 'task_runtime', 'artifacts', expectedTaskId);
    const finalizeTimings = JSON.parse(readFileSync(join(taskArtifacts, 'finalize', 'timings.json'), 'utf8'));
    const finalizeResult = JSON.parse(readFileSync(join(taskArtifacts, 'finalize', 'result.json'), 'utf8'));
    const jobAfterWorker = JSON.parse(readFileSync(join(data, 'projects', project.projectId,
      'import_jobs', uploadId, 'job.json'), 'utf8'));
    expect(jobAfterWorker.id).toBe(uploadId);
    expect(jobAfterWorker.status).toBe('selecting');
    expect(finalizeResult.finalize_task_id).toBe(expectedTaskId);
    expect(finalizeResult.upload_id).toBe(uploadId);
    expect(finalizeResult.project_id).toBe(project.projectId);
    expect(finalizeResult.scan_ready).toBe(true);
    expect(finalizeTimings.windows.map(window => window.name).sort()).toEqual([
      'v19.finalize.merge', 'v19.finalize.scan', 'v19.finalize.to_selecting', 'v19.finalize.verify',
    ]);
    const finalizeWindow = name => finalizeTimings.windows.find(window => window.name === name);
    const finalizeDiagnostics = parseWorkerDiagnostics(finalizeRun.stderr);
    report.preconfirm.finalize = {
      worker: {exitCode: finalizeRun.code, startedAt: workerStartedAt, endedAt: finalizeFinishedAt,
        wallMs: finalizeFinishedAt - workerStartedAt},
      windows: Object.fromEntries(finalizeTimings.windows.map(window =>
        [window.name, {durationMs: window.duration_ms, completed: window.completed,
          wallStartMs: window.wall_start_ms, wallEndMs: window.wall_end_ms}])),
      totalToSelectingMs: finalizeWindow('v19.finalize.to_selecting').duration_ms,
      scanCheckpoints: finalizeDiagnostics.events.filter(event =>
        String(event.name || '').startsWith('v19.scan.')).map(event => ({
        name: event.name, wallMs: event.wall_ms, monotonicNs: event.monotonic_ns,
        ...event.identity,
      })),
    };

    const startPayload = {label_mapping: {'0': 'fire'}, sample_type: 'positive',
      intended_label_codes: ['fire'], selected_paths: [], create_labels: []};
    const startBegan = process.hrtime.bigint();
    const startResponse = await request.post(`${base}/import/jobs/${uploadId}/start`, {
      data: startPayload, timeout: 60000,
    });
    const startMs = Number(process.hrtime.bigint() - startBegan) / 1e6;
    const startRaw = await startResponse.text();
    expect(startResponse.status(), startRaw).toBe(200);
    const startAck = JSON.parse(startRaw);
    expect(startAck.id).toBe(uploadId);
    expect(startAck.status).toBe('running');
    const pollStartedAt = Date.now();
    let finalJob = null;
    let previousSignature = '';
    const phaseTimeline = [];
    while (Date.now() - pollStartedAt < 900000) {
      const response = await request.get(`${base}/import/jobs/${uploadId}`, {timeout: 60000});
      expect(response.ok()).toBe(true);
      const job = await response.json();
      const signature = [job.status, job.phase, job.processed, job.phase_completed, job.phase_total].join('|');
      if (signature !== previousSignature) {
        phaseTimeline.push({atMs: Date.now() - pollStartedAt, status: job.status, phase: job.phase || null,
          processed: job.processed ?? null, phaseCompleted: job.phase_completed ?? null,
          phaseTotal: job.phase_total ?? null, progress: job.progress ?? null});
        previousSignature = signature;
      }
      if (['done', 'failed', 'cancelled', 'canceled'].includes(job.status)) {
        finalJob = job;
        break;
      }
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    expect(finalJob, 'ZIP confirmed import polling timed out').toBeTruthy();
    expect(finalJob.status, JSON.stringify(finalJob.error || finalJob.message || '')).toBe('done');
    const doneAt = Date.now();
    const finalJobFile = JSON.parse(readFileSync(join(data, 'projects', project.projectId,
      'import_jobs', uploadId, 'job.json'), 'utf8'));
    expect(finalJobFile.id).toBe(uploadId);
    expect(finalJobFile.status).toBe('done');
    expect(finalJobFile.report?.imported_images).toBe(ZIP_PROFILE_IMAGES);
    expect(finalJobFile.report?.annotated_images).toBe(ZIP_PROFILE_IMAGES);
    expect(finalJobFile.report?.boxes).toBe(ZIP_PROFILE_IMAGES);
    expect(finalJobFile.report?.skipped_images || 0).toBe(0);
    expect(finalJobFile.report?.missing_images || 0).toBe(0);
    expect(finalJobFile.report?.invalid_boxes || 0).toBe(0);
    expect(finalJobFile.report?.skipped_labels || 0).toBe(0);
    expect(finalJobFile.report?.unmatched_labels || 0).toBe(0);
    expect(finalJobFile.image_count).toBe(ZIP_PROFILE_IMAGES);
    expect(finalJobFile.selected_count).toBe(ZIP_PROFILE_IMAGES);
    const allMaterials = [];
    let materialTotal = null;
    for (let page = 1; page <= 100; page += 1) {
      const response = await request.get(`${origin}/api/v61/projects/${project.projectId}/materials?reader_view=true&page=${page}&page_size=48`);
      expect(response.ok()).toBe(true);
      const pageBody = await response.json();
      materialTotal = pageBody.total;
      const items = pageBody.items || [];
      allMaterials.push(...items);
      if (!items.length || allMaterials.length >= materialTotal) break;
    }
    expect(materialTotal).toBe(ZIP_PROFILE_IMAGES);
    expect(allMaterials).toHaveLength(ZIP_PROFILE_IMAGES);
    const materialBoxesTotal = allMaterials.reduce((sum, row) => sum + Number(row.box_count || 0), 0);
    const materialAnnotatedTotal = allMaterials.filter(row =>
      row.annotated === true && row.annotation_state === 'annotated').length;
    expect(materialAnnotatedTotal).toBe(ZIP_PROFILE_IMAGES);
    expect(materialBoxesTotal).toBe(ZIP_PROFILE_IMAGES);
    await new Promise(resolve => setTimeout(resolve, 150));
    const confirmedDiagnostics = parseWorkerDiagnostics(logs.join(''));
    const confirmedEvents = confirmedDiagnostics.events.filter(event =>
      String(event.name || '').startsWith('v19.annotation.')
      || String(event.name || '').startsWith('v19.confirmed.'));
    const confirmedWindows = confirmedDiagnostics.windows.filter(window =>
      String(window.name || '').startsWith('v19.annotation.')
      || String(window.name || '').startsWith('v19.confirmed.')
      || window.name === 'zip.import_write');
    const imageTotalRows = profilePairMarks(confirmedEvents, 'v19.annotation.image');
    const imageInfoRows = profilePairMarks(confirmedEvents, 'v19.annotation.image_info');
    const datasetGateRows = profilePairMarks(confirmedEvents, 'v19.annotation.dataset_gate');
    const windowRows = windowName => confirmedWindows
      .filter(window => window.name === windowName && Number.isInteger(window.identity?.image_index))
      .map(window => ({image_index: window.identity.image_index, durationMs: window.duration_ms,
        bytes: 0}));
    const uploadRows = windowRows('v19.annotation.storage_upload');
    const boxRows = windowRows('v19.annotation.build_boxes');
    const annotationsRows = confirmedWindows
      .filter(window => window.name === 'v19.confirmed.import_write')
      .map(window => ({durationMs: window.duration_ms, bytes: 0,
        taskId: window.identity?.task_id ?? null, attempt: window.identity?.attempt ?? null}));
    const expectedProfileSamples = Array.from({length: ZIP_PROFILE_IMAGES}, (_, index) => index + 1)
      .filter(index => index <= 300 || (index >= 701 && index <= 1000)
        || (index >= 1001 && index <= 1300) || index >= 1301).length;
    expect(imageTotalRows).toHaveLength(expectedProfileSamples);
    const imageRanges = profileRanges(imageTotalRows, ZIP_PROFILE_IMAGES);
    const subRanges = {
      imageInfo: profileRanges(imageInfoRows, ZIP_PROFILE_IMAGES),
      storageUpload: profileRanges(uploadRows, ZIP_PROFILE_IMAGES),
      buildBoxes: profileRanges(boxRows, ZIP_PROFILE_IMAGES),
      datasetGate: profileRanges(datasetGateRows, ZIP_PROFILE_IMAGES),
    };
    const wholeStats = selected => profileStats(selected, row => row.durationMs, row => 0);
    const windowsOf = name => confirmedWindows.filter(window => window.name === name);
    const eventPairs = base => profilePairMarks(confirmedEvents, base);
    const confirmedEventWindow = name => {
      const begin = confirmedEvents.find(event => event.name === `${name}.begin`);
      const end = confirmedEvents.find(event => event.name === `${name}.end`);
      return begin && end ? Number(((end.monotonic_ns - begin.monotonic_ns) / 1e6).toFixed(3)) : null;
    };
    report.confirmed = {
      start: {status: startResponse.status(), clientMs: Number(startMs.toFixed(3)),
        serverTiming: parseServerTiming(startResponse.headers()['server-timing'] || ''),
        serverRequestId: startResponse.headers()['x-request-id'] || null},
      pollStartedAt, doneAt,
      pollWallMs: doneAt - pollStartedAt,
      output: {status: finalJobFile.status, importedImages: finalJobFile.report?.imported_images ?? null,
        annotatedImages: finalJobFile.report?.annotated_images ?? null, boxes: finalJobFile.report?.boxes ?? null,
        failed: finalJobFile.report?.failed ?? null, skipped: finalJobFile.report?.skipped ?? null,
        skippedImages: finalJobFile.report?.skipped_images ?? null,
        missingImages: finalJobFile.report?.missing_images ?? null,
        invalidBoxes: finalJobFile.report?.invalid_boxes ?? null,
        skippedLabels: finalJobFile.report?.skipped_labels ?? null,
        unmatchedLabels: finalJobFile.report?.unmatched_labels ?? null,
        duplicateExistingImages: finalJobFile.report?.duplicate_existing_images ?? null,
        duplicateZipImages: finalJobFile.report?.duplicate_zip_images ?? null,
        sourceImageCount: finalJobFile.image_count ?? null,
        selectedCount: finalJobFile.selected_count ?? null,
        scanKind: finalJobFile.scan_kind ?? null,
        uploadClassificationStatus: finalJobFile.report?.upload_classification_status ?? null,
        processingSeconds: finalJobFile.processing_seconds ?? null,
        materialTotal, materialAnnotatedTotal, materialBoxesTotal, finalizeTaskId: finalJobFile.finalize_task_id,
        uploadId: finalJobFile.id, reportKeys: Object.keys(finalJobFile.report || {}),
      },
      phaseTimeline,
      lifecycle: {
        fifoWaitMs: windowsOf('v19.confirmed.fifo_wait').reduce((sum, row) => sum + row.duration_ms, 0),
        fifoRecheckMs: windowsOf('v19.confirmed.fifo_recheck').reduce((sum, row) => sum + row.duration_ms, 0),
        extractMs: confirmedEventWindow('v19.confirmed.extract'),
        annotationParseMs: confirmedEventWindow('v19.confirmed.annotation_parse'),
        importWriteMs: windowsOf('v19.confirmed.import_write').reduce((sum, row) => sum + row.duration_ms, 0),
        classificationMs: confirmedEventWindow('v19.confirmed.classification'),
        reportWriteMs: confirmedEventWindow('v19.confirmed.report_write'),
      },
      perImage: {ranges: imageRanges, subRanges,
        measuredWindowSamples: {imageInfo: imageInfoRows.length, storageUpload: uploadRows.length,
          buildBoxes: boxRows.length, datasetGate: datasetGateRows.length}},
      indexWriteWindows: annotationsRows,
      indexWriteStats: wholeStats(annotationsRows),
      // Raw diagnostic scalars only; these never contain image bytes or filenames.
      raw: {events: confirmedEvents,
        windows: confirmedWindows.filter(window => !String(window.name || '').startsWith('zip.multipart.'))},
    };
    expect(finalJobFile.finalize_task_id).toBe(expectedTaskId);
    if (ZIP_PROFILE_IMAGES >= 1301) {
      expect(imageRanges.every(range => range.samples > 0 && range.imagesPerSecond > 0)).toBe(true);
    }
  } catch (error) {
    failure = error;
    report.failure = {name: error?.name || 'Error', message: String(error?.message || error).slice(0, 4000)};
  } finally {
    if (server) {
      try {
        const diagnostics = parseWorkerDiagnostics(server.logs.join(''));
        report.diagnosticRows = {events: diagnostics.events.length, windows: diagnostics.windows.length};
        report.serverDiagnostics = {events: diagnostics.events.filter(event =>
          String(event.name || '').startsWith('v19.')).slice(-100),
        windows: diagnostics.windows.filter(window => String(window.name || '').startsWith('v19.')).slice(-200)};
      } catch (error) {
        report.diagnosticParseError = String(error?.message || error).slice(0, 300);
      }
      try { server.child.kill(); } catch {}
    }
    try {
      writeFileSync(info.outputPath('zip-stage-profile.json'), JSON.stringify(report, null, 2));
      await info.attach('zip-stage-profile', {body: JSON.stringify(report), contentType: 'application/json'});
    } catch (reportError) {
      if (!failure) failure = reportError;
      console.error('ZIP_STAGE_PROFILE_REPORT_ERROR', String(reportError?.message || reportError));
    }
  }
  if (failure) throw failure;
});
