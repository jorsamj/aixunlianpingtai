// 母模型评测（独立业务）：真实批量推理、多模型对比与人工复核。
// 本模块只负责表现与交互；资格、冻结计划、任务与结果全部由正式服务端 Owner 负责。
const API = (projectId, suffix = '') =>
  `/api/v62/projects/${encodeURIComponent(projectId)}/mother-model-evaluations${suffix}`;

const state = {
  projectId: '',
  open: false,
  tab: 'history',
  models: [],
  batches: [],
  batch: null,
  runId: '',
  sampleIndex: 0,
  samplePage: 1,
  pageSize: 60,
  total: 0,
  offset: 0,
  hasNext: false,
  hasPrevious: false,
  confidence: 0.25,
  iou: 0.70,
  samples: [],
  reviews: {},
  files: [],
  selected: new Set(),
  categories: '',
  imgsz: 640,
  busy: false,
  metricsHtml: '',
  metricRange: 'full',
  metricMode: 'comparable',
  metricRun: '',
  report: null,
  reports: [],
  reportsHtml: '',
  gtMode: false,
  gtCategory: '',
  pendingGt: [],
  savedGt: [],
  dragBox: null,
  gtAnnotatedCount: 0,
  error: '',
  timer: null,
  requestId: 0,
};

let root = null;
let sequence = 0;

const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => (
  {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[ch]));

/**
 * The current Legacy project.
 *
 * `app.js` declares its store as a top-level `const`, which never becomes a property of
 * `window`; the only formal way to read the selection is the exported `pid()` helper (a
 * function declaration in the same classic script, so it is reachable on `window`). A
 * DOM/state fallback keeps older pages working, and an empty value must never be sent to
 * the server.
 */
function projectId() {
  const fromLegacy = typeof window.pid === 'function' ? window.pid() : '';
  const fromWindowState = window.state?.project?.id;
  const fromModule = state.projectId;
  return String(fromLegacy || fromWindowState || fromModule || '').trim();
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    credentials: 'same-origin',
    ...options,
    headers: {'Accept': 'application/json', ...(options.body instanceof FormData
      ? {} : {'Content-Type': 'application/json'}), ...(options.headers || {})},
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const message = body?.message || body?.detail || `请求失败（HTTP ${response.status}）`;
    const error = new Error(message);
    error.code = body?.code || '';
    throw error;
  }
  return body;
}

function labels() {
  return String(state.categories || '')
    .split(/[,，\s]+/).map(item => item.trim()).filter(Boolean);
}

function statusText(status) {
  return ({
    pending: '排队中', running: '执行中', succeeded: '已完成', failed: '失败',
    cancelled: '已取消', partial: '部分完成',
  })[status] || status || '未知';
}

function shell() {
  return root?.querySelector?.('[data-mmeval-body]') || null;
}

// -- rendering ---------------------------------------------------------
function historyHtml() {
  if (!state.batches.length) {
    return '<p class="mmeval-empty">还没有母模型评测记录。先新建一次评测来验证母模型的真实检测表现。</p>';
  }
  const rows = state.batches.map(batch => `
    <tr data-mmeval-open="${esc(batch.batch_id)}">
      <td>${esc(batch.name)}</td>
      <td>${(batch.runs || []).length}</td>
      <td>${Number(batch.sample_count || 0)}</td>
      <td>${batch.mode === 'metrics' ? '正式指标' : '检测与复核'}</td>
      <td>${esc(String(batch.created_at || '').replace('T', ' ').slice(0, 19))}</td>
      <td><i class="mmeval-state ${esc(batch.status)}">${esc(statusText(batch.status))}</i></td>
      <td>${Number(batch.reviewed_sample_count || 0)}</td>
      <td><button class="btn mini" data-mmeval-open="${esc(batch.batch_id)}">查看详情</button></td>
    </tr>`).join('');
  return `<table class="mmeval-table"><thead><tr><th>评测名称</th><th>模型数</th><th>素材数</th>
    <th>评测方式</th><th>创建时间</th><th>状态</th><th>已复核</th><th></th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

function newHtml() {
  const models = state.models.length ? state.models.map(model => `
    <label class="mmeval-model" data-mmeval-model-row>
      <input type="checkbox" data-mmeval-model="${esc(model.asset_id)}"
        ${state.selected.has(model.asset_id) ? 'checked' : ''}>
      <span><b>${esc(model.label)}</b><em>${esc(model.source || '本地')} · ${Number(model.nc || 0)} 类 ·
        ${esc(model.verification_method || '已核验')}</em></span>
    </label>`).join('') : '<p class="mmeval-empty">当前没有通过安全核验的公共母模型。</p>';
  return `<div class="mmeval-new">
    <section><h4>1. 评测素材</h4>
      <p class="mmeval-hint">这些图片只属于本次母模型评测，不会写入训练素材库或算法评测集。</p>
      <input type="file" accept="image/*" multiple data-mmeval-files>
      <span data-mmeval-file-count>${state.files.length ? `已选择 ${state.files.length} 张` : '未选择图片'}</span>
    </section>
    <section><h4>2. 母模型</h4>${models}</section>
    <section><h4>3. 推理参数</h4>
      <label class="mmeval-field"><span>输入尺寸</span>
        <select data-mmeval-imgsz>
          ${[320, 480, 640, 800, 960, 1280].map(size => `<option value="${size}"
            ${Number(state.imgsz) === size ? 'selected' : ''}>${size}</option>`).join('')}
        </select>
      </label>
      <label class="mmeval-field"><span>置信度</span>
        <input type="number" data-mmeval-confidence min="0.01" max="0.99" step="0.01"
          value="${Number(state.confidence) || 0.25}"></label>
      <label class="mmeval-field"><span>NMS IoU</span>
        <input type="number" data-mmeval-iou min="0.1" max="0.95" step="0.05"
          value="${Number(state.iou) || 0.70}"></label>
      <label>评测类别（逗号分隔，用于模型类别语义对照）
        <input data-mmeval-categories value="${esc(state.categories)}" placeholder="person, fire">
      </label>
      <p class="mmeval-hint">置信度 0.25、NMS IoU 0.70 仅用于查看；正式指标计算会使用更低阈值并单独标注。</p>
      <p class="mmeval-hint">首次部署范围：可选模型、上传图片、真实推理、查看检测框与多模型比较；
        GT 保存、人工复核与正式指标报告暂时关闭，历史记录仍可查看。</p>
    </section>
    <section><h4>4. 开始评测</h4>
      <p class="mmeval-hint">每个模型与尺寸组合对应一个正式后台任务，共享同一批冻结素材。</p>
      <button class="btn primary" data-mmeval-create ${state.busy ? 'disabled' : ''}>
        ${state.busy ? '正在提交…' : '开始评测'}</button>
    </section>
  </div>`;
}

function runTabsHtml() {
  const runs = state.batch?.runs || [];
  return runs.map(run => `<button class="btn mini ${run.run_id === state.runId ? 'primary' : 'soft'}"
    data-mmeval-run="${esc(run.run_id)}">${esc(run.label)} · ${Number(run.params?.imgsz || 0)}px</button>`).join('');
}

function runSummaryHtml() {
  const run = (state.batch?.runs || []).find(row => row.run_id === state.runId);
  if (!run) return '';
  const summary = run.summary || {};
  const review = summary.review || {};
  return `<div class="mmeval-run-summary">
    <span>${esc(run.label)}</span>
    <b>${esc(statusText(run.status))}</b>
    <span>尺寸 ${Number(run.params?.imgsz || 0)}px</span>
    <span>设备 CPU</span>
    <span>完成 ${Number(summary.processed_count || 0)}/${Number(summary.sample_count || 0)}</span>
    <span>失败 ${Number(summary.failed_count || 0)}</span>
    <span>检测框 ${Number(summary.detection_count || 0)}</span>
    <span>耗时 ${summary.total_ms == null ? '未上报' : Math.round(summary.total_ms) + ' ms'}</span>
    <span>已复核 ${Number(review.reviewed || 0)} · 未复核 ${Number(review.unreviewed || 0)}</span>
    <label class="mmeval-compare"><input type="checkbox" data-mmeval-compare
      ${state.compareAll ? 'checked' : ''}> 对比全部运行</label>
    <select data-mmeval-metric-range title="比较范围">
      <option value="full" ${(state.metricRange || 'full') === 'full' ? 'selected' : ''}>完整目标类别</option>
      <option value="common" ${state.metricRange === 'common' ? 'selected' : ''}>共同支持类别</option>
    </select>
    <button class="btn mini" data-mmeval-metrics disabled
      title="该版本暂不开放正式指标报告创建">生成正式指标报告（暂未开放）</button>
    <span data-mmeval-metrics-slot class="mmeval-metrics-slot">${reportHtml()}</span>
    <span data-mmeval-reports-slot class="mmeval-metrics-slot">${state.reportsHtml || ''}</span>
    ${run.status === 'pending' || run.status === 'running'
      ? '<button class="btn mini" data-mmeval-cancel>取消该运行</button>' : ''}
    ${run.status === 'cancelling'
      ? '<button class="btn mini" data-mmeval-cancel disabled>取消中…</button>' : ''}
    ${run.status === 'failed' || run.status === 'cancelled'
      ? '<button class="btn mini" data-mmeval-retry disabled '
        + 'title="该版本暂不开放重试">重试（暂未开放）</button>' : ''}
    <button class="btn mini" data-mmeval-export>导出检测明细</button>
  </div>
  <div class="mmeval-run-categories">
    ${(run.category_mapping?.unsupported_categories || []).length
      ? `<span class="warn">该模型不支持评测类别：${esc((run.category_mapping.unsupported_categories || []).join('、'))}</span>`
      : ''}
    ${summary.metrics ? '' : '<span class="mmeval-hint">尚未计算正式指标；需要先为该批次建立独立 GT（已标注或确认空目标）。</span>'}
  </div>`;
}

function sampleHtml() {
  const row = state.samples[state.sampleIndex];
  if (!row) return '<p class="mmeval-empty">该运行还没有可查看的检测结果。</p>';
  const run = (state.batch?.runs || []).find(item => item.run_id === state.runId);
  const sample = (state.batch?.samples || []).find(item => item.sample_id === row.sample_id) || {};
  const review = row.review || {};
  const boxes = visibleDetections(row).map(box => `
    <li><b>${esc(box.class_name || ('class ' + box.class_id))}</b>
      <span>${(Number(box.confidence) * 100).toFixed(1)}%</span>
      <code>${(box.xyxy || []).map(value => Math.round(value)).join(', ')}</code></li>`).join('');
  return `<div class="mmeval-workbench">
    <div class="mmeval-viewer">
      <img data-mmeval-image src="${API(projectId(), `/datasets/${encodeURIComponent(sample.dataset_id || state.batch.dataset_id || '')}/samples/${encodeURIComponent(row.sample_id)}/image`)}"
        alt="${esc(sample.filename || row.sample_id)}">
      <canvas data-mmeval-canvas width="${Number(row.width) || 1}"
        height="${Number(row.height) || 1}"
        ${state.gtMode ? 'data-mmeval-gt-canvas="1"' : ''}></canvas>
      <p class="mmeval-hint">${esc(sample.filename || row.sample_id)} ·
        ${Number(row.width || sample.width || 0)}×${Number(row.height || sample.height || 0)} ·
        原图像素坐标</p>
    </div>
    <div class="mmeval-side">
      ${state.sampleMatched === false
      ? '<p class="mmeval-hint warn">该模型没有这张图片的结果，已显示本模型第 '
        + (state.sampleIndex + 1) + ' 张，请勿据此对比同一图片。</p>' : ''}
    <h4>检测结果（显示 ${visibleDetections(row).length} 个框 ·
      共 ${(row.detections || []).length} 个预测，低于查看阈值的仍保留用于正式指标）</h4>
      ${row.status === 'failed'
        ? `<p class="mmeval-error">推理失败：${esc(row.error || '未知错误')}</p>`
        : (boxes ? `<ul class="mmeval-boxes">${boxes}</ul>`
          : '<p class="mmeval-hint">该图片没有检测到目标（这是真实结果，不代表模型一定正确）。</p>')}
      <h4>人工复核</h4>
      <div class="mmeval-review">
        ${[['correct', '正确'], ['false_positive', '误报'], ['false_negative', '漏报'],
           ['both', '误报及漏报'], ['unreviewed', '未复核']].map(([value, label]) => `
          <button class="btn mini ${review.state === value ? 'primary' : 'soft'}"
            data-mmeval-review="${value}" disabled
            title="该版本暂不开放人工复核">${label}</button>`).join('')}
      </div>
      <p class="mmeval-hint">首次部署暂不开放人工复核写入；已保存的历史复核仍可查看。</p>
      <p class="mmeval-hint">人工复核绑定当前模型运行与结果身份（${esc(String(run?.result_digest || '').slice(0, 8) || '未固化')}）。</p>
      <h4>独立评测 GT</h4>
      <div class="mmeval-gt-toolbar">
        <button class="btn mini ${state.gtMode ? 'primary' : 'soft'}" data-mmeval-gt-mode>
          ${state.gtMode ? '绘制中（拖拽画框）' : '绘制 GT'}</button>
        <select data-mmeval-gt-category>
          ${(state.batch.categories || []).map(code => `<option value="${esc(code)}"
            ${String(state.gtCategory || '') === String(code) ? 'selected' : ''}>${esc(code)}</option>`).join('')}
        </select>
        <button class="btn mini" data-mmeval-gt-undo ${state.pendingGt.length ? '' : 'disabled'}>撤销</button>
        <button class="btn mini" data-mmeval-gt-empty>确认无目标</button>
        <button class="btn mini primary" data-mmeval-gt-save disabled
          title="该版本暂不开放 GT 写入">保存 GT（暂未开放）</button>
      </div>
      <p class="mmeval-hint">当前 GT：${esc(gtStateText())} ·
        已绘制 ${state.pendingGt.length} 个框（仅用户确认后成为正式 GT，模型预测不会被自动采纳）。</p>
      <div class="mmeval-nav">
        <button class="btn mini" data-mmeval-prev ${state.sampleIndex <= 0
      && !state.hasPrevious ? 'disabled' : ''}>上一张</button>
        <span>${(state.offset || 0) + state.sampleIndex + 1} / ${state.total || state.samples.length}</span>
        <button class="btn mini" data-mmeval-next
          ${state.sampleIndex >= state.samples.length - 1
            && !state.hasNext ? 'disabled' : ''}>下一张</button>
        <button class="btn mini" data-mmeval-fullscreen>全屏</button>
      </div>
    </div>
  </div>`;
}

function detailHtml() {
  if (!state.batch) return '<p class="mmeval-empty">正在读取评测记录…</p>';
  return `<div class="mmeval-detail">
    <div class="mmeval-detail-head">
      <button class="btn mini" data-mmeval-back>返回历史</button>
      <b>${esc(state.batch.name)}</b>
      <i class="mmeval-state ${esc(state.batch.status)}">${esc(statusText(state.batch.status))}</i>
      <span>${Number(state.batch.sample_count || 0)} 张素材 · ${(state.batch.runs || []).length} 个运行</span>
    </div>
    <div class="mmeval-runs">${runTabsHtml()}</div>
    ${runSummaryHtml()}
    ${sampleHtml()}
  </div>`;
}

function render() {
  if (!root) return;
  const body = shell();
  if (!body) return;
  body.innerHTML = state.tab === 'new' ? newHtml()
    : (state.batch ? detailHtml() : historyHtml());
  if (state.error) {
    const alert = document.createElement('p');
    alert.className = 'mmeval-error';
    alert.dataset.mmevalError = '1';
    alert.textContent = state.error;
    body.prepend(alert);
  }
  drawBoxes();
  updateNativeEntry();
}

function updateNativeEntry() {
  const link = root?.querySelector?.('[data-mmeval-native]');
  if (!link) return;
  if (!state.projectId) {
    link.hidden = true;
    link.removeAttribute('href');
    return;
  }
  const base = new URL(window.location.href);
  base.hash = '';
  base.searchParams.set('spa_handoff', '1');
  base.searchParams.set('project_id', state.projectId);
  base.searchParams.set('page', '质量中心');
  link.hidden = false;
  link.href = `/app/#/projects/${encodeURIComponent(state.projectId)}/quality/mother-model-evaluations?returnTo=${encodeURIComponent(base.pathname + base.search)}`;
}

function gtStateText() {
  const row = state.samples[state.sampleIndex];
  if (!row) return '未选择样本';
  const saved = (state.batch?.ground_truth || {})[row.sample_id];
  if (!saved) return '尚未标注（不参与正式指标）';
  return ({annotated: '已标注', confirmed_empty: '已确认无目标', unannotated: '未标注'})[
    String(saved.state)] || String(saved.state);
}

/** The detections a user may see: same source, same threshold, everywhere. */
function visibleDetections(row) {
  const threshold = viewingThreshold();
  return (row?.detections || []).filter(box =>
    Number(box.confidence || 0) >= threshold);
}

/**
 * The threshold in force for the current run: the frozen inference confidence of the
 * run being viewed, not the value left in the create form.
 */
function viewingThreshold() {
  const run = (state.batch?.runs || []).find(item => item.run_id === state.runId);
  const frozen = Number(run?.params?.confidence);
  if (state.viewThreshold != null) return Number(state.viewThreshold);
  return Number.isFinite(frozen) ? frozen : Number(state.confidence) || 0.25;
}

function drawBoxes() {
  const canvas = root?.querySelector?.('[data-mmeval-canvas]');
  const image = root?.querySelector?.('[data-mmeval-image]');
  const row = state.samples[state.sampleIndex];
  if (!canvas || !image || !row) return;
  const drawOne = (context, scale, box, stroke, label) => {
    const [x1, y1, x2, y2] = box.xyxy || [];
    context.strokeStyle = stroke;
    context.beginPath();
    context.rect(x1 * scale, y1 * scale, (x2 - x1) * scale, (y2 - y1) * scale);
    context.stroke();
    if (!label) return;
    context.fillStyle = stroke;
    context.fillRect(x1 * scale, Math.max(0, y1 * scale - 16),
      context.measureText(label).width + 8, 16);
    context.fillStyle = '#fff';
    context.fillText(label, x1 * scale + 4, Math.max(12, y1 * scale - 4));
  };
  const paint = () => {
    // The canvas lives in original-pixel space; CSS scales it over the image, so
    // a letterboxed or resized preview can never shift a box.
    const naturalWidth = Number(row.width) || image.naturalWidth || 0;
    const naturalHeight = Number(row.height) || image.naturalHeight || 0;
    if (!naturalWidth || !naturalHeight) return;
    canvas.width = naturalWidth;
    canvas.height = naturalHeight;
    const context = canvas.getContext('2d');
    if (!context) return;
    context.clearRect(0, 0, naturalWidth, naturalHeight);
    context.lineWidth = Math.max(1, Math.round(naturalWidth / 320));
    context.font = `${Math.max(9, Math.round(naturalWidth / 28))}px sans-serif`;
    const scale = 1;
    for (const box of visibleDetections(row)) {
      drawOne(context, scale, box, '#3b82f6',
        `${box.class_name || box.class_id} ${(Number(box.confidence) * 100).toFixed(0)}%`);
    }
    // Saved GT (green) and the boxes the user has drawn but not saved (orange).
    for (const box of state.savedGt) {
      drawOne(context, scale, box, '#16a34a', `GT ${box.category || ''}`);
    }
    for (const box of state.pendingGt) {
      drawOne(context, scale, box, '#f59e0b', `新 GT ${box.category || ''}`);
    }
    if (state.dragBox) {
      const {x1, y1, x2, y2} = state.dragBox;
      context.strokeStyle = '#f59e0b';
      context.setLineDash([4, 3]);
      context.strokeRect(Math.min(x1, x2), Math.min(y1, y2),
        Math.abs(x2 - x1), Math.abs(y2 - y1));
      context.setLineDash([]);
    }
  };
  if (image.complete) paint();
  image.onload = paint;
}

function loadGtForSample() {
  const row = state.samples[state.sampleIndex];
  const saved = row ? (state.batch?.ground_truth || {})[row.sample_id] : null;
  state.savedGt = (saved?.boxes || []).map(box => ({category: box.category,
    xyxy: box.xyxy}));
  state.pendingGt = state.savedGt.map(box => ({...box}));
  state.gtMode = false;
  state.dragBox = null;
}

function canvasPoint(event) {
  const canvas = root?.querySelector?.('[data-mmeval-canvas]');
  if (!canvas || !canvas.width || !canvas.height) return null;
  const rect = canvas.getBoundingClientRect();
  if (!rect.width || !rect.height) return null;
  const scaleX = canvas.width / rect.width;
  const scaleY = canvas.height / rect.height;
  return {
    x: Math.max(0, Math.min(canvas.width, (event.clientX - rect.left) * scaleX)),
    y: Math.max(0, Math.min(canvas.height, (event.clientY - rect.top) * scaleY)),
  };
}

async function saveGroundTruth(stateValue) {
  const row = state.samples[state.sampleIndex];
  if (!row || !state.batch) return;
  const boxes = stateValue === 'confirmed_empty' ? [] : state.pendingGt
    .filter(box => Math.abs(box.xyxy[2] - box.xyxy[0]) >= 1
      && Math.abs(box.xyxy[3] - box.xyxy[1]) >= 1)
    .map(box => ({category: String(box.category || state.gtCategory
      || (state.batch.categories || [])[0] || ''), xyxy: box.xyxy}));
  try {
    const body = await api(API(projectId(),
      `/${encodeURIComponent(state.batch.batch_id)}/ground-truth`), {
      method: 'POST',
      body: JSON.stringify({sample_id: row.sample_id, state: stateValue,
        boxes, expected_revision: Number(state.batch.revision || 0)}),
    });
    state.batch.ground_truth = {...(state.batch.ground_truth || {}),
      [row.sample_id]: body.ground_truth};
    state.gtAnnotatedCount = body.gt_annotated_count;
    loadGtForSample();
    state.error = '';
  } catch (error) {
    state.error = String(error?.message || error);
  }
  render();
}

// -- data --------------------------------------------------------------
async function loadModels() {
  const body = await api(API(projectId(), '/models'));
  state.models = body.items || [];
}

async function loadHistory() {
  const body = await api(API(projectId(), '?limit=30'));
  state.batches = body.items || [];
}

async function openBatch(batchId, {reset = true} = {}) {
  const id = ++state.requestId;
  const body = await api(API(projectId(), `/${encodeURIComponent(batchId)}`));
  if (id !== state.requestId) return;
  state.batch = body.batch;
  if (reset) {
    state.runId = (state.batch.runs || [])[0]?.run_id || '';
    state.samplePage = 1;
    state.sampleIndex = 0;
    state.viewThreshold = null;
    state.samples = [];
    state.total = 0;
    state.offset = 0;
    state.hasNext = false;
    state.hasPrevious = false;
    state.tab = 'detail';
  } else if (!(state.batch.runs || []).some(row => row.run_id === state.runId)) {
    // Only fall back when the selected run actually disappeared.
    state.runId = (state.batch.runs || [])[0]?.run_id || '';
    state.samplePage = 1;
    state.sampleIndex = 0;
    state.samples = [];
  }
  render();
  if (reset || !state.samples.length) {
    await loadSamples();
  }
  schedulePoll();
}

async function loadSamples() {
  if (!state.batch || !state.runId) return;
  const id = ++state.requestId;
  const size = Number(state.pageSize) || 60;
  const page = Math.max(1, Number(state.samplePage) || 1);
  const body = await api(API(projectId(),
    `/${encodeURIComponent(state.batch.batch_id)}/runs/${encodeURIComponent(state.runId)}`
    + `/samples?page=${page}&page_size=${size}`));
  if (id !== state.requestId) return;
  state.samples = body.items || [];
  state.total = Number(body.total || 0);
  state.offset = Number(body.offset || 0);
  state.hasNext = Boolean(body.has_next);
  state.hasPrevious = Boolean(body.has_previous);
  state.pageSize = Number(body.page_size || size);
  state.samplePage = Number(body.page || page);
  if (state.sampleIndex >= state.samples.length) {
    state.sampleIndex = Math.max(0, state.samples.length - 1);
  }
  loadGtForSample();
  render();
}

/** Move one image forward/backward, crossing pages when needed. */
async function stepSample(delta) {
  const next = state.sampleIndex + delta;
  if (next >= 0 && next < state.samples.length) {
    state.sampleIndex = next;
    loadGtForSample();
    render();
    return;
  }
  if (delta > 0 && state.hasNext) {
    state.samplePage = (state.samplePage || 1) + 1;
    state.sampleIndex = 0;
    await loadSamples();
    return;
  }
  if (delta < 0 && state.hasPrevious) {
    state.samplePage = Math.max(1, (state.samplePage || 1) - 1);
    await loadSamples();
    state.sampleIndex = Math.max(0, state.samples.length - 1);
    loadGtForSample();
    render();
  }
}

function schedulePoll() {
  clearTimeout(state.timer);
  const status = String(state.batch?.status || '');
  if (!state.open || ['succeeded', 'failed', 'cancelled', 'partial'].includes(status)) return;
  state.timer = setTimeout(async () => {
    if (!state.open || !state.batch) return;
    try {
      await openBatch(state.batch.batch_id, {reset: false});
    } catch (error) {
      state.error = String(error?.message || error);
      render();
    }
  }, 4000);
}

function metricPct(value) {
  return value == null ? '未计算' : (Number(value) * 100).toFixed(1) + '%';
}

function metricNum(value) {
  return value == null ? '未计算' : Number(value).toFixed(3);
}

function reportRunRows(report, model, mode) {
  const sets = mode === 'individual'
    ? (report.individual_metrics || [])
    : (report.comparable_metrics || report.individual_metrics || []);
  const byRun = new Map(sets.map(row => [row.run?.run_id, row]));
  const predictions = new Map((report.predictions || []).map(row => [row.run_id, row]));
  return (report.runs || model || []).map(run => {
    const metrics = byRun.get(run.run_id) || {};
    const coverage = metrics.coverage || {};
    const prediction = predictions.get(run.run_id) || {};
    const total = Number(coverage.frozen_samples ?? coverage.sample_count ?? 0);
    const failed = Number(coverage.failed_samples || 0);
    const rate = total ? (failed / total * 100).toFixed(1) + '%' : '未计算';
    return `<tr data-mmeval-metric-row="${esc(run.run_id)}">
      <td class="mmeval-model">${esc(run.label || run.run_id)}</td>
      <td>${Number(run.imgsz || 0)}</td>
      <td>${esc(coverage.status || (report.evidence_status === 'legacy_unverified' ? '历史结果' : '已完成'))}</td>
      <td>${Number(coverage.evaluated_samples || 0)}</td>
      <td>${Number(coverage.failed_samples || 0)}</td>
      <td>${rate}</td>
      <td>${metricNum(metrics.map50)}</td>
      <td>${metricNum(metrics.map50_95)}</td>
      <td>${metrics.tp == null ? '—' : Number(metrics.tp)}</td>
      <td>${metrics.fp == null ? '—' : Number(metrics.fp)}</td>
      <td>${metrics.fn == null ? '—' : Number(metrics.fn)}</td>
      <td>${metricPct(metrics.precision)}</td>
      <td>${metricPct(metrics.recall)}</td>
      <td>${metricPct(metrics.f1)}</td>
    </tr>`;
  }).join('');
}

function categoryRows(metrics) {
  return Object.entries(metrics?.per_category || {}).map(([name, row]) => `
    <tr><td>${esc(name)}</td><td>${Number(row.gt_count || 0)}</td>
      <td>${Number(row.tp || 0)}</td><td>${Number(row.fp || 0)}</td>
      <td>${Number(row.fn || 0)}</td>
      <td>${metricPct(row.precision)}</td><td>${metricPct(row.recall)}</td>
      <td>${metricNum(row.ap50)}</td></tr>`).join('');
}

function metricDetail(report, mode) {
  const sets = mode === 'individual'
    ? (report.individual_metrics || []) : (report.comparable_metrics || []);
  if (!sets.length) return '';
  const selected = sets.find(row => row.run?.run_id === state.metricRun) || sets[0];
  return `<div class="mmeval-metric-detail">
    <p class="mmeval-hint">逐类别指标 · ${esc(selected.run?.label || '')} ·
      ${mode === 'individual' ? '该模型自身有效样本' : '共同有效样本'}</p>
    <table class="mmeval-table"><thead><tr><th>类别</th><th>GT</th><th>TP</th><th>FP</th>
      <th>FN</th><th>Precision</th><th>Recall</th><th>AP50</th></tr></thead>
      <tbody>${categoryRows(selected)}</tbody></table>
  </div>`;
}

async function loadMetrics() {
  if (!state.batch) return;
  try {
    // A formal metric report freezes the GT snapshot, the prediction identities and
    // the comparison protocol; a later GT edit never rewrites it.
    const body = await api(API(projectId(),
      `/${encodeURIComponent(state.batch.batch_id)}/metric-reports`), {
      method: 'POST',
      body: JSON.stringify({range: state.metricRange || 'full', confidence: 0.25,
        run_ids: state.compareAll ? (state.batch.runs || []).map(row => row.run_id)
          : (state.runId ? [state.runId] : [])}),
    });
    state.report = body.report || {};
  } catch (error) {
    state.metricsHtml = `<p class="mmeval-error">${esc(String(error?.message || error))}</p>`;
    render();
    return;
  }
  render();
}

function reportHtml() {
  const report = state.report;
  if (!report || !report.report_id) return state.metricsHtml || '';
  const scope = report.scope || {};
  const mode = state.metricMode || 'comparable';
  const common = Number(report.comparison_sample_count || 0);
  const runs = report.runs || [];
  const individual = report.individual_metrics || [];
  const perRun = mode === 'individual' ? individual : (report.comparable_metrics || []);
  const gtCount = Number(report.gt_sample_count || 0);
  const legacy = report.evidence_status === 'legacy_unverified';
  const emptyCommon = mode === 'comparable' && common === 0 && runs.length > 1;
  const table = reportRunRows({ ...report, runs: perRun.map(row => ({
    run_id: row.run?.run_id, label: row.run?.label, imgsz: row.run?.imgsz })) },
  runs, mode) || '';
  return `<div class="mmeval-metrics">
    <div class="mmeval-metric-head">
      <span class="mmeval-report-id">报告 ${esc(String(report.report_id).slice(0, 12))}</span>
      <span>合法 GT ${gtCount}</span>
      <span>共同有效样本 ${common}</span>
      <span>类别 ${esc(scope.range === 'common' ? '共同支持类别' : '完整目标类别')}：
        ${esc((scope.categories || []).join('、') || '无')}</span>
      ${(scope.excluded_categories || []).length
        ? `<span class="warn">排除 ${esc(scope.excluded_categories.join('、'))}</span>` : ''}
      <span class="mmeval-evidence${legacy ? ' warn' : ''}">${legacy
        ? '历史未核验结果（非正式证据）' : '正式证据'}</span>
      <button class="btn mini" data-mmeval-metric-mode="${mode === 'comparable'
        ? 'individual' : 'comparable'}">${mode === 'comparable'
        ? '查看个体指标' : '查看共同样本指标'}</button>
      <button class="btn mini" data-mmeval-reports>历史报告</button>
    </div>
    ${gtCount ? '' : '<p class="mmeval-empty">尚未完成合法 GT，无法计算可信指标。</p>'}
    ${emptyCommon ? '<p class="mmeval-empty">所选运行没有共同有效样本，当前不可比较。</p>' : ''}
    <div class="mmeval-metric-scroll">
      <table class="mmeval-table mmeval-compare-table">
        <thead><tr><th>模型</th><th>imgsz</th><th>状态</th><th>有效样本</th>
          <th>推理失败</th><th>失败率</th><th>mAP50</th><th>mAP50-95</th>
          <th>TP</th><th>FP</th><th>FN</th><th>Precision</th><th>Recall</th><th>F1</th></tr></thead>
        <tbody>${table}</tbody>
      </table>
    </div>
    ${metricDetail(report, mode)}
    <p class="mmeval-hint">${mode === 'individual'
      ? '当前为该模型自身有效样本上的个体指标。'
      : '当前为所选运行共同有效样本上的可比指标。'} 指标使用低置信度(0.001)全集与 0.50–0.95 IoU 协议。</p>
  </div>`;
}

async function loadReports() {
  if (!state.batch) return;
  try {
    const body = await api(API(projectId(),
      `/${encodeURIComponent(state.batch.batch_id)}/metric-reports`));
    state.reports = body.items || [];
    state.reportsHtml = `<div class="mmeval-reports">
      <div class="mmeval-metric-head"><span>历史指标报告</span>
        <button class="btn mini" data-mmeval-reports>收起</button></div>
      ${state.reports.length ? `<table class="mmeval-table"><thead><tr>
        <th>创建时间</th><th>范围</th><th>GT</th><th>共同样本</th><th>证据</th><th>报告</th>
        </tr></thead><tbody>${state.reports.map(row => `<tr>
          <td>${esc(String(row.created_at || '').replace('T', ' ').slice(0, 19))}</td>
          <td>${esc(row.range === 'common' ? '共同支持类别' : '完整目标类别')}</td>
          <td>${Number(row.gt_sample_count || 0)}</td>
          <td>${Number(row.common_sample_count || 0)}</td>
          <td>${esc(row.evidence_status || 'formal')}</td>
          <td><button class="btn mini" data-mmeval-report-id="${esc(row.report_id)}">查看</button></td>
        </tr>`).join('')}</tbody></table>`
      : '<p class="mmeval-empty">还没有正式指标报告。</p>'}
    </div>`;
  } catch (error) {
    state.reportsHtml = `<p class="mmeval-error">${esc(String(error?.message || error))}</p>`;
  }
  render();
}

async function openReport(reportId) {
  if (!state.batch || !reportId) return;
  try {
    // History is read-only: this must never trigger a new formal computation.
    const body = await api(API(projectId(),
      `/${encodeURIComponent(state.batch.batch_id)}/metric-reports/`
      + encodeURIComponent(reportId)));
    state.report = body.report || {};
    state.reportsHtml = '';
    state.metricMode = 'comparable';
    render();
  } catch (error) {
    state.metricsHtml = `<p class="mmeval-error">${esc(String(error?.message || error))}</p>`;
    render();
  }
}

async function createEvaluation() {
  const files = state.files;
  state.error = '';
  if (!files.length) { state.error = '请先选择评测图片'; render(); return; }
  if (!state.selected.size) { state.error = '请至少选择一个母模型'; render(); return; }
  state.busy = true;
  render();
  // One explicit create operation owns one identity: a lost response is replayed with
  // the same operation key, the same dataset and the same accepted upload receipts, so
  // no image is uploaded twice and no second batch is created.
  const operation = state.operation || (state.operation = {
    key: (globalThis.crypto?.randomUUID?.() || `op_${Date.now()}_${sequence}`),
    projectId: projectId(),
    datasetId: `ds_${(globalThis.crypto?.randomUUID?.() || String(Date.now()))
      .replace(/-/g, '').slice(0, 16)}`,
    name: `母模型评测 ${new Date().toLocaleString()}`,
    uploads: [],
    request: null,
  });
  if (operation.projectId !== projectId()) {
    // A different project may never reuse this operation's uploads or identity.
    state.operation = null;
    state.busy = false;
    state.error = '项目已切换，请重新发起评测';
    render();
    return;
  }
  try {
    if (!operation.uploads.length) {
      const form = new FormData();
      for (const file of files) form.append('files', file, file.name);
      const uploaded = await api(API(operation.projectId,
        `/datasets/${encodeURIComponent(operation.datasetId)}/samples`),
        {method: 'POST', body: form});
      operation.uploads = uploaded.accepted || [];
      operation.rejected = uploaded.rejected || [];
    }
    const samples = operation.uploads;
    if (!samples.length) throw new Error('没有任何图片通过校验');
    if (operation.rejected?.length) {
      state.error = `${operation.rejected.length} 张图片未通过校验，已跳过`;
    }
    // The first attempt freezes the complete request; a replay sends it verbatim.
    if (!operation.request) {
      const runs = [...state.selected].map(assetId => ({
        asset_id: assetId, imgsz: Number(state.imgsz),
        confidence: Number(state.confidence), iou: Number(state.iou)}));
      operation.request = {name: operation.name, idempotency_key: operation.key,
        dataset_id: operation.datasetId, samples,
        categories: labels(), runs};
    }
    const created = await api(API(operation.projectId, ''), {
      method: 'POST',
      body: JSON.stringify(operation.request),
    });
    if (operation.projectId !== projectId()) {
      // The user moved to another project while the request was in flight.
      state.operation = null;
      state.busy = false;
      state.error = '项目已切换，本次结果已丢弃';
      render();
      return;
    }
    state.files = [];
    state.operation = null;
    state.busy = false;
    await loadHistory();
    await openBatch(created.batch.batch_id);
  } catch (error) {
    state.busy = false;
    // The upload receipts and the operation key stay, so a retry after a timeout
    // replays instead of uploading again.
    state.error = String(error?.message || error);
    render();
  }
}

async function saveReview(stateValue) {
  const row = state.samples[state.sampleIndex];
  if (!row || !state.batch) return;
  try {
    const body = await api(API(projectId(),
      `/${encodeURIComponent(state.batch.batch_id)}/reviews`), {
      method: 'POST',
      body: JSON.stringify({run_id: state.runId, sample_id: row.sample_id,
        state: stateValue, expected_revision: Number(state.batch.revision || 0)}),
    });
    row.review = body.review;
    state.batch.reviewed_sample_count = body.reviewed_sample_count;
    render();
  } catch (error) {
    state.error = String(error?.message || error);
    render();
  }
}

// -- lifecycle ---------------------------------------------------------
function mount() {
  if (root) return root;
  root = document.createElement('div');
  root.className = 'mmeval-overlay';
  root.dataset.motherModelEvaluation = '1';
  root.innerHTML = `<div class="mmeval-panel" role="dialog" aria-modal="true" aria-label="母模型评测">
    <header class="mmeval-head">
      <div><h3>母模型评测</h3><p>用真实图片验证母模型的实际检测表现，帮助决定后续训练用哪个基座。</p></div>
      <nav class="mmeval-tabs">
        <button class="btn mini" data-mmeval-tab="history">历史评测</button>
        <button class="btn mini" data-mmeval-tab="new">新建评测</button>
        <a class="btn mini" data-mmeval-native hidden>原生母模型评测工作区</a>
        <button class="btn mini" data-mmeval-close>关闭</button>
      </nav>
    </header>
    <div class="mmeval-body" data-mmeval-body></div>
  </div>`;
  document.body.appendChild(root);
  root.addEventListener('click', onClick, true);
  root.addEventListener('change', onChange, true);
  root.addEventListener('pointerdown', onPointerDown, true);
  root.addEventListener('pointermove', onPointerMove, true);
  root.addEventListener('pointerup', onPointerUp, true);
  return root;
}

function close() {
  state.open = false;
  state.batch = null;
  state.samples = [];
  state.error = '';
  clearTimeout(state.timer);
  state.requestId += 1;
  root?.remove?.();
  root = null;
}

async function open() {
  if (state.open) return;
  state.open = true;
  const id = ++sequence;
  mount();
  render();
  const project = projectId();
  if (!project) {
    // Nothing is requested without a project: an empty id would produce "/projects//…".
    state.error = '请先在页头选择一个项目，再打开母模型评测。';
    render();
    return;
  }
  if (state.projectId && state.projectId !== project) {
    // Switching projects must never leak the previous project's batch, samples or
    // operation identity into the new context.
    state.batch = null;
    state.samples = [];
    state.total = 0;
    state.offset = 0;
    state.reports = [];
    state.reportsHtml = '';
    state.report = null;
    state.operation = null;
    state.error = '';
  }
  state.projectId = project;
  try {
    await Promise.all([loadModels(), loadHistory()]);
    if (id !== sequence) return;
    render();
  } catch (error) {
    state.error = String(error?.message || error);
    render();
  }
}

async function onClick(event) {
  const target = event.target.closest?.('button, input, select, [data-mmeval-metric-row]');
  if (!target) return;
  if (target.matches('[data-mmeval-metric-mode]')) {
    state.metricMode = target.getAttribute('data-mmeval-metric-mode') || 'comparable';
    render();
    return;
  }
  if (target.matches('[data-mmeval-reports]')) {
    if (state.reportsHtml) {
      state.reportsHtml = '';
      render();
    } else {
      state.metricMode = state.metricMode || 'comparable';
      await loadReports();
    }
    return;
  }
  if (target.matches('[data-mmeval-report-id]')) {
    await openReport(target.getAttribute('data-mmeval-report-id'));
    return;
  }
  if (target.matches('[data-mmeval-metric-row]')) {
    state.metricRun = target.getAttribute('data-mmeval-metric-row');
    render();
    return;
  }
  if (target.closest('[data-mmeval-close]')) { close(); return; }
  const tab = target.closest('[data-mmeval-tab]');
  if (tab) {
    state.tab = tab.dataset.mmevalTab;
    if (state.tab === 'history') { state.batch = null; clearTimeout(state.timer); }
    render();
    return;
  }
  const openButton = target.closest('[data-mmeval-open]');
  if (openButton) { await openBatch(openButton.dataset.mmevalOpen); return; }
  if (target.closest('[data-mmeval-back]')) {
    state.batch = null;
    clearTimeout(state.timer);
    state.tab = 'history';
    await loadHistory();
    render();
    return;
  }
  const run = target.closest('[data-mmeval-run]');
  if (run) {
    const wanted = state.samples[state.sampleIndex]?.sample_id || '';
    state.runId = run.dataset.mmevalRun;
    state.viewThreshold = null;
    state.samples = [];
    state.sampleIndex = 0;
    render();
    // Keep the current page so an image on page 2 or 3 is still found, and verify the
    // identity instead of silently showing a different picture.
    await loadSamples();
    let index = wanted
      ? state.samples.findIndex(row => row.sample_id === wanted) : -1;
    if (index < 0 && wanted && (state.samplePage || 1) > 1) {
      state.samplePage = 1;
      await loadSamples();
      index = state.samples.findIndex(row => row.sample_id === wanted);
    }
    state.sampleIndex = index >= 0 ? index : 0;
    state.sampleMatched = index >= 0;
    loadGtForSample();
    render();
    return;
  }
  if (target.closest('[data-mmeval-create]')) { await createEvaluation(); return; }
  if (target.closest('[data-mmeval-prev]')) {
    await stepSample(-1);
    return;
  }
  if (target.closest('[data-mmeval-next]')) {
    await stepSample(1);
    return;
  }
  const review = target.closest('[data-mmeval-review]');
  if (review) { await saveReview(review.dataset.mmevalReview); return; }
  if (target.closest('[data-mmeval-gt-mode]')) {
    state.gtMode = !state.gtMode;
    const canvas = root?.querySelector?.('[data-mmeval-canvas]');
    if (canvas) canvas.dataset.mmevalGtCanvas = state.gtMode ? '1' : '';
    render();
    return;
  }
  if (target.closest('[data-mmeval-gt-undo]')) {
    state.pendingGt = state.pendingGt.slice(0, -1);
    render();
    return;
  }
  if (target.closest('[data-mmeval-gt-empty]')) { await saveGroundTruth('confirmed_empty'); return; }
  if (target.closest('[data-mmeval-gt-save]')) {
    await saveGroundTruth(state.pendingGt.length ? 'annotated' : 'unannotated');
    return;
  }
  if (target.closest('[data-mmeval-fullscreen]')) {
    root?.querySelector?.('.mmeval-panel')?.classList?.toggle?.('is-fullscreen');
    return;
  }
  if (target.closest('[data-mmeval-metrics]')) { await loadMetrics(); return; }
  if (target.closest('[data-mmeval-cancel]')) {
    const button = target.closest('[data-mmeval-cancel]');
    if (button.hasAttribute('disabled')) return;
    button.setAttribute('disabled', 'disabled');
    try {
      // Cancelling one model must never stop the other runs in the batch.
      await api(API(projectId(), `/${encodeURIComponent(state.batch.batch_id)}/runs/`
        + `${encodeURIComponent(state.runId)}/cancel`),
        {method: 'POST', body: JSON.stringify({run_id: state.runId})});
      await openBatch(state.batch.batch_id);
    } catch (error) {
      button.removeAttribute('disabled');
      state.error = String(error?.message || error);
      render();
    }
    return;
  }
  if (target.closest('[data-mmeval-retry]')) {
    const button = target.closest('[data-mmeval-retry]');
    if (button.hasAttribute('disabled')) return;
    button.setAttribute('disabled', 'disabled');
    // One stable operation key per retry: a lost response replays the same run
    // instead of creating a second one.
    state.retryKeys = state.retryKeys || {};
    const runKey = `${state.batch.batch_id}:${state.runId}`;
    state.retryKeys[runKey] = state.retryKeys[runKey] || `retry_${Date.now().toString(36)}`;
    try {
      const body = await api(API(projectId(),
        `/${encodeURIComponent(state.batch.batch_id)}/runs/`
        + `${encodeURIComponent(state.runId)}/retry`), {
        method: 'POST',
        body: JSON.stringify({idempotency_key: state.retryKeys[runKey]}),
      });
      await openBatch(state.batch.batch_id);
      if (body?.run_id) {
        state.runId = body.run_id;
        state.sampleIndex = 0;
        await loadSamples();
      }
      render();
    } catch (error) {
      button.removeAttribute('disabled');
      state.error = String(error?.message || error);
      render();
    }
    return;
  }
  if (target.closest('[data-mmeval-export]')) {
    if (!state.batch) return;
    window.open(API(projectId(),
      `/${encodeURIComponent(state.batch.batch_id)}/runs/${encodeURIComponent(state.runId)}/export?format=csv`),
      '_blank', 'noopener');
  }
}

// -- GT drawing --------------------------------------------------------
function onPointerDown(event) {
  if (!state.gtMode || !event.target?.matches?.('[data-mmeval-canvas]')) return;
  const point = canvasPoint(event);
  if (!point) return;
  event.preventDefault();
  root?.querySelector?.('[data-mmeval-canvas]')?.setPointerCapture?.(event.pointerId);
  state.dragBox = {x1: point.x, y1: point.y, x2: point.x, y2: point.y};
}

function onPointerMove(event) {
  if (!state.dragBox) return;
  const point = canvasPoint(event);
  if (!point) return;
  state.dragBox.x2 = point.x;
  state.dragBox.y2 = point.y;
  drawBoxes();
}

function onPointerUp() {
  const box = state.dragBox;
  if (!box) return;
  state.dragBox = null;
  const width = Math.abs(box.x2 - box.x1);
  const height = Math.abs(box.y2 - box.y1);
  if (width < 2 || height < 2) { drawBoxes(); return; }
  const category = state.gtCategory
    || (state.batch?.categories || [])[0] || '';
  state.pendingGt = [...state.pendingGt, {
    category,
    xyxy: [Math.min(box.x1, box.x2), Math.min(box.y1, box.y2),
           Math.max(box.x1, box.x2), Math.max(box.y1, box.y2)],
  }];
  render();
}

function onChange(event) {
  const target = event.target;
  if (target.matches('[data-mmeval-files]')) {
    state.operation = null;
    state.files = Array.from(target.files || []);
    const count = root?.querySelector?.('[data-mmeval-file-count]');
    if (count) count.textContent = state.files.length ? `已选择 ${state.files.length} 张` : '未选择图片';
    return;
  }
  if (target.matches('[data-mmeval-model]')) {
    const assetId = target.dataset.mmevalModel;
    if (target.checked) state.selected.add(assetId); else state.selected.delete(assetId);
    return;
  }
  if (target.matches('[data-mmeval-imgsz]')) { state.imgsz = Number(target.value) || 640; return; }
  if (target.matches('[data-mmeval-gt-category]')) {
    state.gtCategory = String(target.value || '');
    return;
  }
  if (target.matches('[data-mmeval-compare]')) {
    state.compareAll = Boolean(target.checked);
    return;
  }
  if (target.matches('[data-mmeval-metric-range]')) {
    state.metricRange = target.value === 'common' ? 'common' : 'full';
    return;
  }
  if (target.matches('[data-mmeval-categories]')) { state.categories = target.value; }
  if (target.matches('[data-mmeval-confidence]')) {
    state.confidence = Math.min(0.99, Math.max(0.01, Number(target.value) || 0.25));
    render();
  }
  if (target.matches('[data-mmeval-iou]')) {
    state.iou = Math.min(0.95, Math.max(0.1, Number(target.value) || 0.45));
  }
}

window.MotherModelEvaluationRuntime = {open, close, deactivate: close,
  state: () => ({...state, files: state.files.length})};

export {open, close};
