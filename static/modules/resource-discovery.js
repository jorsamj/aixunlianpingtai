import {canonicalTaskPhase, canonicalTaskStatus, isCanonicalTaskActive} from './task-runtime-truth.js';
import {motherModelReceiptKeys} from './mother-model-receipts.js';

const SUCCESS_TASK_STATUSES = new Set(['SUCCEEDED', 'PARTIAL_SUCCESS']);
const RESOURCE_CACHE_TTL_MS = 5 * 60 * 1000;

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, character => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  })[character]);
}

function status(value) {
  return String(value || '').trim().toUpperCase();
}

function moduleLine(name, value, includeOps = false) {
  const module = value && typeof value === 'object' ? value : {};
  const error = module.error?.message || module.ops_error?.message || '';
  const state = module.ok && (!includeOps || module.ops_ok) ? 'ok' : 'err';
  const version = module.version ? ` ${escapeHtml(module.version)}` : '';
  return `<span class="rd-module ${state}"><b>${escapeHtml(name)}</b>${version}${error ? `<em>${escapeHtml(error)}</em>` : ''}</span>`;
}

function environmentReason(candidate, index) {
  if (status(candidate.status) !== 'AVAILABLE') return '环境未通过完整导入与 TorchVision Ops 检测';
  if (candidate.cuda_available) return index === 0 ? '推荐：CUDA 可用且环境完整' : 'CUDA 可用环境';
  return index === 0 ? '推荐：当前可用环境中排序最高' : '可用于 CPU 训练与普通验证';
}

function bytes(value) {
  const size = Number(value) || 0;
  if (size < 1024) return `${size} B`;
  if (size < 1024 ** 2) return `${(size / 1024).toFixed(1)} KB`;
  if (size < 1024 ** 3) return `${(size / 1024 ** 2).toFixed(1)} MB`;
  return `${(size / 1024 ** 3).toFixed(1)} GB`;
}

function dateText(value) {
  if (!value) return '尚未检测';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString('zh-CN');
}

const MOTHER_MODEL_VERIFY_ERRORS = {
  PT_SANDBOX_NOT_CONFIGURED:'服务器缺少 Linux 隔离校验工具，请管理员配置 bwrap',
  PT_VERIFY_PYTHON_NOT_CONFIGURED:'独立校验 Python 不存在或不可执行，请管理员检查运行环境',
  PT_PYTHON_RUNTIME_NOT_ISOLATABLE:'当前 Python 位于隔离屏蔽目录，请配置受控的独立校验环境',
  PT_SANDBOX_NOT_EXECUTABLE:'Linux 隔离命名空间无法启动，请管理员核查服务器权限',
  PT_SANDBOX_MOUNT_TARGET_UNAVAILABLE:'PT安全校验环境启动失败：服务器隔离挂载目录无法创建（只读文件系统）。请检查部署前置条件后重新校验',
  PT_SANDBOX_MOUNT_TARGET_MISSING:'PT安全校验环境启动失败：隔离挂载目标不存在。请检查部署前置条件后重新校验',
  PT_SANDBOX_MOUNT_TARGET_UNSAFE:'PT安全校验环境启动失败：隔离挂载目标不是普通目录。请管理员核查服务器目录后重新校验',
  PT_SANDBOX_MOUNT_INSPECT_FAILED:'PT安全校验环境启动失败：无法确认隔离挂载目录状态。请管理员核查目录权限后重新校验',
  PT_SANDBOX_MOUNT_FAILED:'PT安全校验环境挂载失败。请管理员核查 bwrap 挂载配置后重新校验',
  PT_SANDBOX_MOUNT_STATE_CHANGED:'PT安全校验环境在启动期间发生变化，已安全中止；请稍后重新校验',
  PT_SANDBOX_PYTHON_NOT_EXECUTABLE:'PT安全校验环境启动失败：校验 Python 无法执行。请管理员核查解释器路径后重新校验',
  PT_VERIFY_DEPENDENCY_MISSING:'隔离校验环境缺少 PyTorch/Ultralytics 依赖',
  PT_VERIFY_TIMEOUT:'本次模型校验超时；文件已保留，可稍后重试',
  PT_VERIFY_OUTPUT_LIMIT:'模型校验产生异常大量输出，已安全中止',
  PT_VERIFY_INTERRUPTED:'上次校验因服务中断未完成，可重新校验，无需上传',
  PT_MODEL_LOAD_FAILED:'模型在隔离环境中加载失败，请检查权重兼容性',
  PT_TASK_NOT_DETECT:'当前母模型仅支持 YOLO 目标检测任务',
  PT_SHA256_CHANGED:'模型文件内容已变化，需要重新上传'
};

function motherModelVerifyReason(code) {
  const key=String(code||'');
  return MOTHER_MODEL_VERIFY_ERRORS[key]||key||'暂无详细诊断';
}

function discoveryScopeLabel(task) {
  const scope = String(task.discovery_scope || '').trim().toLowerCase();
  if (scope === 'full') return '全机（仅本地文件系统）';
  if (scope === 'directory') return '指定目录';
  if (scope === 'fast') return '指定环境快速检测';
  if (scope === 'auto') return '自动检测';
  return scope || '未返回';
}

function discoveryFailureMessage(task) {
  const taskStatus = canonicalTaskStatus(task);
  if (taskStatus === 'CANCELLED') return '任务已取消，扫描已停止；已完成的扫描计数仅用于诊断。';
  const raw = String(task.error?.message || task.error || '').trim();
  const normalized = raw.toLocaleLowerCase();
  if (normalized.includes('requires at least one explicit root') || normalized.includes('no safe local scan roots')) {
    return '当前未发现可安全扫描的本地文件系统根目录。网络盘和虚拟文件系统不会自动纳入扫描；请确认本机磁盘已正确挂载后重试。';
  }
  if (normalized.includes('permission') || normalized.includes('access is denied') || normalized.includes('permission denied')) {
    return '资源检测因路径权限不足失败。请确认 Worker 对目标目录具有读取权限后重试；网络盘和虚拟文件系统不会因提权而自动纳入扫描。';
  }
  return '资源检测失败。请根据任务日志中的失败阶段与错误代码排查；如涉及路径访问，请确认目录存在且 Worker 具有读取权限后重试。';
}

function progressBody(task, kind) {
  const metrics = task.metrics || task;
  const environment = kind === 'environment';
  const taskStatus = canonicalTaskStatus(task);
  const roots = Array.isArray(task.scan_roots) ? task.scan_roots.filter(Boolean) : [];
  const permissionErrors = Number(metrics.permission_errors) || 0;
  const terminalMessage = taskStatus === 'FAILED' || taskStatus === 'CANCELLED' ? discoveryFailureMessage(task) : '';
  const active = isCanonicalTaskActive(task);
  const shape = [active ? 1 : 0, environment ? 'env' : 'model', roots.length, permissionErrors ? 1 : 0, terminalMessage ? 1 : 0].join(':');
  return `<div class="rd-task" id="resourceDiscoveryTask" data-task-id="${escapeHtml(task.id || task.task_id || '')}" data-rd-shape="${shape}">
    <div class="rd-task-state"><span data-rd-field="status" class="pill ${SUCCESS_TASK_STATUSES.has(taskStatus) ? 'ok' : taskStatus === 'FAILED' ? 'err' : taskStatus === 'CANCELLED' ? 'warn' : 'run'}">${escapeHtml(taskStatus || 'QUEUED')}</span><b data-rd-field="phase">${escapeHtml(canonicalTaskPhase(task) || '等待 Worker 领取')}</b></div>
    ${active ? '<div class="rd-indeterminate"><i></i></div>' : ''}
    <div class="rd-current"><span>扫描范围</span><b data-rd-field="scope">${escapeHtml(discoveryScopeLabel(task))}</b></div>
    ${roots.length ? `<div class="rd-current"><span>实际扫描根目录（任务创建时已冻结，共 ${roots.length} 个）</span><code>${roots.map(root => escapeHtml(root)).join('<br>')}</code></div>` : ''}
    <div class="rd-task-counts"><div><span>已扫描目录</span><b data-rd-field="scanned_dirs">${Number(metrics.scanned_dirs) || 0}</b></div>${environment ? `<div><span>Python 候选</span><b data-rd-field="python_candidates">${Number(metrics.python_candidates) || 0}</b></div><div><span>已验证环境</span><b data-rd-field="validated_environments">${Number(metrics.validated_environments) || 0}</b></div>` : `<div><span>发现模型</span><b data-rd-field="models_found">${Number(metrics.models_found) || 0}</b></div>`}<div><span>权限失败</span><b data-rd-field="permission_errors">${permissionErrors}</b></div></div>
    <div class="rd-current"><span>当前路径</span><code data-rd-field="current_item">${escapeHtml(task.current_item || metrics.current_item || '等待扫描')}</code></div>
    ${permissionErrors ? '<div class="hint">部分目录因权限不足已跳过；如果关键目录未被扫描，请为 Worker 补充只读权限后重试。</div>' : ''}
    ${terminalMessage ? `<div class="error-box422"><b>${taskStatus === 'CANCELLED' ? '任务已取消' : '检测失败'}</b><span>${escapeHtml(terminalMessage)}</span></div>` : ''}
    <div class="row end"><button class="btn" onclick="closeModal()">关闭</button></div>
  </div>`;
}

export function patchResourceDiscoveryProgress(current, task, kind) {
  if (!current) return false;
  const holder = document.createElement('div');
  holder.innerHTML = progressBody(task, kind).trim();
  const next = holder.firstElementChild;
  if (!next) return false;
  if (current.dataset.rdShape !== next.dataset.rdShape) {
    current.dataset.rdShape = next.dataset.rdShape || '';
    current.innerHTML = next.innerHTML;
    return true;
  }
  for (const nextField of next.querySelectorAll('[data-rd-field]')) {
    const key = nextField.dataset.rdField;
    const currentField = current.querySelector(`[data-rd-field="${key}"]`);
    if (!currentField) continue;
    currentField.textContent = nextField.textContent;
    if (key === 'status') currentField.className = nextField.className;
  }
  return true;
}


export function installResourceDiscoveryRuntime(dependencies = {}) {
  if (window.ResourceDiscoveryRuntime?.installed) return window.ResourceDiscoveryRuntime;

  const request = dependencies.request;
  const notify = dependencies.notify || (() => {});
  const showModal = dependencies.modal;
  const refreshApplication = dependencies.refresh || (async () => {});
  const invalidateTrainingOptions = () => window.TrainingCreateHydrationRuntime?.invalidateOptions?.();
  const getPage = dependencies.getPage || (() => '');
  const registry = dependencies.pollRegistry || window.PollRegistryRuntime;
  if (typeof request !== 'function' || typeof showModal !== 'function' || !registry?.startTimeout || !registry?.clear) return null;

  const renderBase = dependencies.renderBase || (() => window.renderResourceBasePage?.());
  const runtime = {
    installed: true,
    environments: [],
    activeEnvironment: {},
    environmentMeta: {},
    officialModels: [],
    preparedModels: [],
    assetModels: [],
    verificationEnvironment: {},
    nodeInventories: [],
    installations: [],
    models: [],
    modelMeta: {},
    modelCursor: null,
    modelNextCursor: null,
    modelCursorStack: [],
    cacheGeneration: 0,
    cacheLoadedAt: 0,
    cacheRefreshPromise: null,
    pollControllers: new Set()
  };

  function environmentCards() {
    const activePath = String(runtime.activeEnvironment?.python_path || '').toLocaleLowerCase();
    if (!runtime.environments.length) return '<div class="empty">缓存中尚未发现 Python / Ultralytics 环境。点击“一键检测”启动后台发现。</div>';
    return runtime.environments.map((candidate, index) => {
      const available = status(candidate.status) === 'AVAILABLE';
      const candidatePath = String(candidate.python_path || candidate.python_executable || '');
      const selected = activePath && candidatePath.toLocaleLowerCase() === activePath;
      const gpuNames = Array.isArray(candidate.gpu_names) ? candidate.gpu_names.join('、') : '';
      return `<article class="rd-env-card ${available ? 'available' : 'unavailable'} ${selected ? 'selected' : ''}">
        <header><div><b>Python ${escapeHtml(candidate.python_version || '-')}</b><span>${escapeHtml(environmentReason(candidate, index))}</span></div><span class="pill ${available ? 'ok' : 'err'}">${available ? 'AVAILABLE' : '不可用'}</span></header>
        <code title="${escapeHtml(candidatePath)}">${escapeHtml(candidatePath || '未返回 Python 路径')}</code>
        <div class="rd-runtime-facts"><span><b>${candidate.cuda_available ? 'CUDA' : 'CPU'}</b>${candidate.cuda_available ? ` · ${Number(candidate.gpu_count) || 0} 张 GPU` : ' · 未检测到 CUDA'}</span><span>${escapeHtml(gpuNames || '无 GPU 信息')}</span></div>
        <div class="rd-modules">${moduleLine('Ultralytics', candidate.ultralytics)}${moduleLine('Torch', candidate.torch)}${moduleLine('TorchVision', candidate.torchvision, true)}</div>
        <footer><span>${selected ? '当前训练环境' : escapeHtml((candidate.sources || []).join('、') || '本机发现')}</span>${available && !selected ? `<button class="btn mini primary" onclick="selectResourceEnvironment(${index})">确认使用此环境</button>` : ''}</footer>
      </article>`;
    }).join('');
  }

  function officialModelRows() {
    if (!runtime.officialModels.length) return '';
    return `<div class="rd-official-models"><b>官方基础模型</b>${runtime.officialModels.map(model => {
      const found = status(model.model_status) === 'FOUND' || Boolean(model.found);
      const failed = Boolean(model.download_error || model.error);
      const text = found ? '已发现' : failed ? '下载失败' : model.downloadable ? '未预置 · 请先上传' : '未发现';
      return `<span class="pill ${found ? 'ok' : failed ? 'err' : 'warn'}" title="${escapeHtml(model.note || model.download_error || model.error || '')}">${escapeHtml(model.value || model.label || '')} · ${text}</span>`;
    }).join('')}</div>`;
  }

  function preparedMotherModels() {
    const rows = runtime.preparedModels;
    const summary = rows.length
      ? rows.map(model => `<article class="item"><div><b>${escapeHtml(model.name || model.label || '')}</b><div class="item-sub">${bytes(model.size_bytes)} · ${model.trainable===false?'等待安全校验':'本机权重'}</div></div><span class="pill ${model.trainable===false?'warn':'ok'}">${model.trainable===false?'待校验':'已预置'}</span></article>`).join('')
      : '<div class="empty">尚未预置母模型。先将官方 YOLO11n/s/m 或可信自定义 .pt 权重下载到电脑，再从这里上传；训练任务不会自动从 GitHub 下载。</div>';
    return `<div class="rd-cache-head"><div><b>训练母模型库</b><span>持久存储 · 只选择本机真实存在的 .pt · 上传后可用于 GPU 集群</span></div>
        <div class="row"><input id="rdMotherModelFile" data-file426="1" type="file" accept=".pt" style="display:none" onchange="uploadResourceMotherModel(this)">
        <button class="btn primary small" onclick="document.getElementById('rdMotherModelFile')?.click()">上传母模型 .pt</button></div></div>
        <div class="item-sub">仅上传可信来源权重。首次训练须经过独立隔离验证；上传完成不代表模型可以运行。</div><div class="card-list">${summary}</div>`;
  }

  function motherModelManagement() {
    const rows=runtime.assetModels||[];
    const verifier=runtime.verificationEnvironment||{};
    const envConfigured=status(verifier.status)==='CONFIGURED';
    const verifierNotice=`<div class="mother-model-verifier-status" role="status"><span class="pill ${envConfigured?'ok':'warn'}">${envConfigured?'校验运行环境已配置':'自定义模型校验环境待配置'}</span><span>官方可信 YOLO11n/s/m 权重按发布 SHA256 自动校验；其他 .pt 仍须隔离校验。${envConfigured?'现有 Python 与隔离工具已定位。':escapeHtml(motherModelVerifyReason(verifier.code||'PT_SANDBOX_NOT_CONFIGURED'))}</span></div>`;
    const inventory=runtime.nodeInventories||[];
    const nodes=inventory.filter(node=>node.install_available===true);
    const distributionReason=!inventory.length?'没有配置远程分发节点':!inventory.some(node=>node.online===true)?'远程 Agent 均不在线':'在线 Agent 未启用模型安装能力';
    const installRows=runtime.installations||[];
    const items=rows.map(row=>{
      const publicReady=row.public_mother_eligible===true;
      const ready=publicReady&&status(row.validation_status)==='VERIFIED'&&row.trainable===true&&!String(row.local_usage?.status||'').startsWith('FILE_');
      const names=Array.isArray(row.names)?row.names:[];
      const preview=names.slice(0,8).map((name,index)=>`<span><b>${index}</b> ${escapeHtml(name)}</span>`).join('');
      const currentStatus=status(row.validation_status);
      const state=!publicReady?(row.public_mother_code==='PUBLIC_ELIGIBILITY_UNPROVEN'?'公共资格待核验':'未取得公共资格'):currentStatus==='VERIFIED'?(row.verification_method==='official_release_sha256'?'官方哈希已核对':'安全校验通过'):currentStatus==='CHECKING'?'正在隔离校验':currentStatus==='SANDBOX_UNAVAILABLE'?'校验环境不可用':currentStatus==='INTERRUPTED'?'校验已中断':currentStatus==='FAILED'?'校验失败':currentStatus==='INCOMPATIBLE'?'模型类型不兼容':currentStatus==='INVALID'?'模型校验失败':'文件已登记 · 待校验';
      const installs=installRows.filter(item=>item.asset_id===row.asset_id);
      const installed=installs.filter(item=>item.installed);
      const pending=installs.find(item=>['QUEUED','RUNNING','CANCEL_REQUESTED'].includes(status(item.status)));
      const failed=installs.find(item=>status(item.status)==='FAILED');
      const installText=pending?`远程分发中 · 节点 ${escapeHtml(pending.node_id)} · ${Math.round(Number(pending.progress)||0)}%`:installed.length?`已分发到 ${installed.length} 个节点（Agent SHA256 已核对）`:failed?`远程分发失败 · ${escapeHtml(failed.error||failed.node_id||'')}`:'尚未分发到远程节点';
      const disabledReason=!publicReady?'公共资格尚未确认，不能安装或参与训练':!ready?(row.local_usage?.status?.startsWith('FILE_')?row.local_usage.message:'模型尚未通过安全校验'):!nodes.length?distributionReason:'';
      const localMessage=!publicReady
        ? (String(row.local_usage?.status||'').startsWith('FILE_')?row.local_usage.message:'文件本机存在；公共资格未通过，不能直接用于训练')
        : !ready
          ? (String(row.local_usage?.status||'').startsWith('FILE_')?row.local_usage.message:'安全校验或训练兼容性未通过，不能直接用于训练')
          : (row.local_usage?.message||'本机使用状态未核验');
      const select=nodes.map(node=>`<option value="${escapeHtml(node.node_id)}">${escapeHtml(node.display_name||node.node_id)}</option>`).join('');
      const unproven=(row.public_unproven_versions||[]).slice(0,3).map(item=>`${item.algorithm_name||item.algorithm_id||'算法'} / ${item.version_name||item.version_id||'版本'}${item.model_name?` / ${item.model_name}`:''}`).join('、');
      const publicBlock=!publicReady&&row.public_mother_code?`<div class="mother-model-public-block"><b>${escapeHtml(row.public_mother_code)}</b><p>${escapeHtml(row.public_mother_detail||'公共资格暂不可确认')}</p>${unproven?`<small>涉及：${escapeHtml(unproven)}</small>`:''}<button class="btn mini" data-asset-id="${escapeHtml(row.asset_id)}" onclick="recheckResourceMotherPublic(this)">补齐历史摘要并重新核对</button></div>`:'';
      return `<article class="mother-model-row"><div class="mother-model-row-head"><div><strong>${escapeHtml(row.name)}</strong><small>${bytes(row.size_bytes)} · SHA256 ${escapeHtml(String(row.sha256||'').slice(0,16))}… · 管理端</small></div><span class="pill ${ready?'ok':'warn'}">${escapeHtml(state)}</span></div>
        <div class="mother-model-categories">${preview||'<span>原始类别尚未验证</span>'}${names.length>8?`<small>等 ${names.length} 类</small>`:''}</div>
        <div class="mother-model-row-foot"><span>${escapeHtml(row.validation_error?motherModelVerifyReason(row.validation_error):`${row.framework||'未验证框架'} · ${row.task||'未验证任务类型'}`)}${row.validation_error?` <small>(${escapeHtml(row.validation_error)})</small>`:''}</span><button class="btn mini" ${currentStatus==='CHECKING'?'disabled':''} onclick="verifyResourceMotherModel('${escapeHtml(row.asset_id)}')">${ready?'重新验证':'安全校验'}</button></div>
        <p>${escapeHtml(localMessage)}</p>${publicBlock}
        <div class="mother-model-install"><span>${installText}${disabledReason?` · ${escapeHtml(disabledReason)}`:''}</span><div><select aria-label="安装目标服务器" ${disabledReason?'disabled':''}>${select||'<option value="">无可用远程分发目标</option>'}</select><button class="btn mini primary" data-asset-id="${escapeHtml(row.asset_id)}" onclick="installResourceMotherModel(this)" ${disabledReason?'disabled':''}>安装至节点</button>${pending?`<button class="btn mini" data-task-id="${escapeHtml(pending.task_id)}" onclick="cancelResourceMotherInstall(this)">取消当前安装</button>`:''}</div></div></article>`;
    }).join('');
    const remoteNodes=(runtime.nodeInventories||[]).map(node=>{
      const online=node.online===true;
      const discovered=Array.isArray(node.items)?node.items:[];
      const models=discovered.map(model=>`<div class="mother-model-node-file"><div><b>${escapeHtml(model.name||'')}</b><small title="${escapeHtml(model.path||'')}">${escapeHtml(model.path||'')}</small></div><span>${bytes(model.size_bytes)}</span><span class="pill warn">待验证</span></div>`).join('');
      const message=node.status_message||'扫描状态未知';
      const diagnostics=(node.diagnostics||[]).map(row=>`<li>${escapeHtml(row.message)}${row.path?` · ${escapeHtml(row.path)}`:''}</li>`).join('');
      return `<article class="mother-model-node"><header><div><strong>${escapeHtml(node.display_name||node.node_id)}</strong><small>Agent · ${escapeHtml(node.node_id||'')} · ${escapeHtml(node.scanned_at||'未扫描')}</small></div><span class="pill ${online?'ok':'warn'}">${online?'在线':'离线'}</span></header><p>${escapeHtml(message)}${node.truncated?' · 清单已截断':''}${node.skipped_entries>0?` · 跳过 ${escapeHtml(String(node.skipped_entries))} 项`:''}</p>${diagnostics?`<ul>${diagnostics}</ul>`:''}${models?`<div class="mother-model-node-files">${models}</div>`:''}</article>`;
    }).join('');
    const localDiscovered=(runtime.models||[]).filter(row=>String(row.format||'').toLowerCase()==='pt').slice(0,12);
    const controllerDiscovery=localDiscovered.map(row=>`<div class="mother-model-node-file"><div><b>${escapeHtml(row.name||'')}</b><small title="${escapeHtml(row.path||'')}">${escapeHtml(row.path||'')}</small></div><span>${bytes(row.size_bytes)}</span><button class="btn mini" data-model-path="${escapeHtml(row.path||'')}" onclick="registerDiscoveredResourceModel(this)">登记</button></div>`).join('');
    return `<section class="mother-model-management" aria-label="母模型管理"><header class="mother-model-management-head"><div><span class="mother-model-kicker">模型资产</span><h2>母模型管理</h2><p>统一登记基础权重，核验原始类别后用于首次训练。模型文件与 Worker 节点副本分别管理。</p></div><div class="mother-model-actions"><input id="rdMotherManageFile" data-file426="1" type="file" accept=".pt" style="display:none" onchange="uploadResourceMotherModel(this)"><button class="btn primary" onclick="document.getElementById('rdMotherManageFile')?.click()">上传 .pt 模型</button><button class="btn" onclick="refreshResourceDiscoveryCache()">刷新状态</button></div></header>
      <div class="mother-model-summary"><strong>${rows.length} <small>个已登记模型</small></strong><span>隔离检验不会在 Web 进程执行不可信 PyTorch 反序列化；不同哈希不会覆盖同名权重。</span></div>
      ${verifierNotice}<div class="mother-model-list">${items||'<div class="empty">尚无已登记的母模型。点击右上角上传已有 YOLO .pt；上传后先安全校验，再在算法首次训练选择。</div>'}</div>
      <div class="mother-model-discovery"><b>管理端已发现</b><span>仅展示上次目录扫描缓存中的 .pt，手动登记后进入上述资产列表；检测不会自动上传。</span></div>
      <button class="btn mini" onclick="openResourceMotherScan()">本机母模型扫描</button>
      <div class="mother-model-node-files">${controllerDiscovery||'<div class="empty">当前页暂无发现的 .pt。可在训练资源的本机模型区域扫描指定目录。</div>'}</div>
      <div class="mother-model-discovery"><b>节点模型发现</b><span>管理端可在“训练环境”使用已有目录检测。远程 Agent 仅后台扫描它被授权的模型目录，发现不代表安装或可训练。</span></div>
      <div class="mother-model-node-list">${remoteNodes||'<div class="empty">还没有已登记的远程 Agent 节点。请先在“算力与节点”配置服务器。</div>'}</div></section>`;
  }

  function modelRows() {
    if (!runtime.models.length) return '<div class="empty">缓存中尚未发现模型文件。可指定目录扫描，或启动全机扫描。</div>';
    return `<div class="table-wrap"><table class="table rd-model-table"><thead><tr><th>模型</th><th>格式</th><th>大小</th><th>来源</th><th>修改时间</th><th>操作</th></tr></thead><tbody>${runtime.models.map(model => `<tr><td><b>${escapeHtml(model.name || '')}</b><code title="${escapeHtml(model.path || '')}">${escapeHtml(model.path || '')}</code></td><td>${escapeHtml(model.format || '')}</td><td>${bytes(model.size_bytes)}</td><td>${escapeHtml(model.volume || '-')}</td><td>${escapeHtml(model.modified_at || model.updated_at || '-')}</td><td>${String(model.format || '').toLowerCase()==='pt'?`<button class="btn mini" data-model-path="${escapeHtml(model.path||'')}" onclick="registerDiscoveredResourceModel(this)">登记母模型</button>`:'—'}</td></tr>`).join('')}</tbody></table></div>`;
  }

  function renderCachePanel() {
    const root = document.getElementById('resourceDiscoveryCache');
    if (!root) return;
    root.innerHTML = `${motherModelManagement()}<div class="rd-cache-head"><div><b>本机资源发现</b><span>读取上次成功缓存；刷新页面不会重新扫描全机。</span></div><button class="btn small" onclick="refreshResourceDiscoveryCache()">刷新缓存</button></div>
      <section class="rd-cache-section" data-rd-prepared-models>${preparedMotherModels()}</section>
      <section class="rd-cache-section"><header><div><b>Ultralytics 环境</b><span>上次检测：${escapeHtml(dateText(runtime.environmentMeta.updated_at))} · 来源 ${escapeHtml(runtime.environmentMeta.scan_id || '历史配置')}</span></div><button class="btn small" onclick="deepDetectResourceEnvironment()">全机深度检测</button></header>${environmentCards()}${officialModelRows()}</section>
      <section class="rd-cache-section"><header><div><b>本机模型</b><span>共 ${Number(runtime.modelMeta.total) || 0} 个 · 上次检测：${escapeHtml(dateText(runtime.modelMeta.updated_at))} · 来源 ${escapeHtml(runtime.modelMeta.scan_id || '历史缓存')}</span></div></header>${modelRows()}<footer class="rd-pager"><button class="btn mini" ${runtime.modelCursorStack.length ? '' : 'disabled'} onclick="resourceModelsPage(-1)">上一页</button><span>本页 ${runtime.models.length} 个</span><button class="btn mini" ${runtime.modelNextCursor ? '' : 'disabled'} onclick="resourceModelsPage(1)">下一页</button></footer></section>`;
  }

  async function loadEnvironmentCache() {
    const [environment, baseModels, assets, inventory, installs] = await Promise.all([
      request('/api/ultralytics_env'),
      request('/api/base_models'),
      request('/api/v63/base-models/assets'),
      request('/api/v63/base-models/node-inventory').catch(() => ({items:[]})),
      request('/api/v63/base-models/installations').catch(() => ({items:[]}))
    ]);
    runtime.assetModels=assets?.items||[];
    runtime.verificationEnvironment=assets?.verification_environment||{};
    runtime.nodeInventories=inventory?.items||[];
    runtime.installations=installs?.items||[];
    runtime.environments = [...(environment?.candidates || environment?.items || [])];
    runtime.activeEnvironment = environment?.active || {};
    const activePath = String(runtime.activeEnvironment.python_path || runtime.activeEnvironment.python_executable || '').toLocaleLowerCase();
    if (activePath && !runtime.environments.some(candidate => String(candidate.python_path || candidate.python_executable || '').toLocaleLowerCase() === activePath)) runtime.environments.unshift(runtime.activeEnvironment);
    runtime.environmentMeta = environment || {};
    runtime.officialModels = (baseModels?.items || []).filter(model => model.source === 'official');
    runtime.preparedModels = (baseModels?.items || []).filter(model => model.source === 'preinstalled' && model.model_status === 'FOUND');
  }

  async function loadModelCache(cursor = runtime.modelCursor) {
    const query = new URLSearchParams({limit: '100'});
    if (cursor) query.set('cursor', cursor);
    const response = await request(`/api/local_models?${query}`);
    runtime.models = response?.items || [];
    runtime.modelMeta = response || {};
    runtime.modelCursor = cursor || null;
    runtime.modelNextCursor = response?.next_cursor || null;
  }

  async function refreshCache(resetModels = true, {force = false} = {}) {
    const age = Date.now() - Number(runtime.cacheLoadedAt || 0);
    if (!force && runtime.cacheLoadedAt > 0 && age >= 0 && age < RESOURCE_CACHE_TTL_MS) {
      if (getPage() === '训练资源') renderCachePanel();
      return runtime;
    }
    if (runtime.cacheRefreshPromise) return runtime.cacheRefreshPromise;
    const generation = ++runtime.cacheGeneration;
    if (resetModels) {
      runtime.modelCursor = null;
      runtime.modelCursorStack = [];
    }
    runtime.cacheRefreshPromise = (async () => {
      try {
        await Promise.all([loadEnvironmentCache(), loadModelCache(runtime.modelCursor)]);
        runtime.cacheLoadedAt = Date.now();
        if (generation === runtime.cacheGeneration && getPage() === '训练资源') renderCachePanel();
        return runtime;
      } catch (error) {
        if (generation === runtime.cacheGeneration) notify(error.message || '读取本机资源缓存失败');
        return null;
      } finally {
        runtime.cacheRefreshPromise = null;
      }
    })();
    return runtime.cacheRefreshPromise;
  }

  function enhanceResourcePage() {
    const cards = [...document.querySelectorAll('.resource-actions .quick-card')];
    const ultralyticsCard = cards.find(card => card.querySelector('.quick-title')?.textContent.includes('Ultralytics'));
    const modelsCard = cards.find(card => card.querySelector('.quick-title')?.textContent.includes('模型目录'));
    if (ultralyticsCard) {
      const row = ultralyticsCard.querySelector('.row');
      if (row) row.innerHTML = '<button class="btn primary small" onclick="detectUltra()">检测指定目录</button><button class="btn soft small" onclick="quickUltraDetect()">一键检测</button>';
      if (!ultralyticsCard.querySelector('.rd-card-note')) ultralyticsCard.insertAdjacentHTML('beforeend', '<div class="item-sub rd-card-note">环境检测与模型文件相互独立；没有 yolo11n.pt 不影响环境可用性。</div>');
    }
    if (modelsCard) {
      const oldButton = modelsCard.querySelector('button');
      oldButton?.remove();
      if (!modelsCard.querySelector('.rd-model-actions')) modelsCard.insertAdjacentHTML('beforeend', '<div class="row rd-model-actions"><button class="btn small" onclick="scanModels()">扫描指定目录</button><button class="btn soft small" onclick="scanAllModels()">全机扫描模型</button></div>');
    }
    const layout = document.querySelector('.resource-layout');
    if (layout && !document.getElementById('resourceDiscoveryCache')) layout.insertAdjacentHTML('beforeend', '<section class="panel"><div class="panel-body" id="resourceDiscoveryCache"><div class="loading">正在读取本机资源缓存…</div></div></section>');
    renderCachePanel();
  }

  function watchModalClose(taskId, controller) {
    const observer = new MutationObserver(() => {
      const current = document.getElementById('resourceDiscoveryTask');
      if (!current || current.dataset.taskId !== String(taskId)) controller.abort();
    });
    observer.observe(document.body, {childList: true, subtree: true});
    controller.signal.addEventListener('abort', () => observer.disconnect(), {once: true});
  }

  async function pollTask(initial, kind) {
    let task = initial;
    const taskId = task.id || task.task_id;
    if (!taskId) throw new Error('后台任务未返回 task_id');
    const pollKey = `resource-discovery:${taskId}`;
    showModal(kind === 'environment' ? '检测本机 Ultralytics 环境' : '扫描本机模型', progressBody(task, kind), true);
    const root = document.getElementById('resourceDiscoveryTask');
    const controller = new AbortController();
    runtime.pollControllers.add(controller);
    if (root) watchModalClose(taskId, controller);

    return new Promise(resolve => {
      let settled = false;
      const cleanup = value => {
        if (settled) return;
        settled = true;
        registry.clear(pollKey);
        runtime.pollControllers.delete(controller);
        if (!controller.signal.aborted) controller.abort();
        resolve(value);
      };
      const finish = async () => {
        if (controller.signal.aborted) return cleanup(null);
        if (SUCCESS_TASK_STATUSES.has(canonicalTaskStatus(task))) {
          await refreshCache(true, {force: true});
          notify(kind === 'environment' ? '环境检测完成，请确认要使用的环境' : '模型扫描完成');
        } else if (canonicalTaskStatus(task) === 'FAILED') {
          notify(discoveryFailureMessage(task), 'error');
        } else if (canonicalTaskStatus(task) === 'CANCELLED') {
          notify(discoveryFailureMessage(task), 'info');
        }
        cleanup(task);
      };
      const tick = async () => {
        if (controller.signal.aborted) return cleanup(null);
        try {
          task = await request(`/api/resource-discovery/tasks/${encodeURIComponent(taskId)}`, {signal: controller.signal});
          const live = document.getElementById('resourceDiscoveryTask');
          if (!live || live.dataset.taskId !== String(taskId)) return cleanup(null);
          patchResourceDiscoveryProgress(live, task, kind);
          if (isCanonicalTaskActive(task)) registry.startTimeout(pollKey, '训练资源', tick, 1100);
          else await finish();
        } catch (error) {
          if (error?.name !== 'AbortError') notify(error.message || '读取检测进度失败');
          cleanup(null);
        }
      };
      controller.signal.addEventListener('abort', () => {
        registry.clear(pollKey);
        runtime.pollControllers.delete(controller);
        if (!settled) {
          settled = true;
          resolve(null);
        }
      }, {once: true});
      if (isCanonicalTaskActive(task)) registry.startTimeout(pollKey, '训练资源', tick, 1100);
      else void finish();
    });
  }

  async function createTask(endpoint, payload, kind) {
    try {
      const task = await request(endpoint, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)});
      return pollTask(task, kind);
    } catch (error) {
      notify(error.message || '创建资源检测任务失败');
      return null;
    }
  }

  runtime.detectEnvironment = ({scope = 'auto', roots = []} = {}) => createTask('/api/ultralytics_env/detect', {scope, roots}, 'environment');
  runtime.scanModels = ({scope = 'directory', roots = []} = {}) => createTask('/api/local_models/scan', {scope, roots}, 'models');
  runtime.refreshCache = refreshCache;
  runtime.uploadMotherModel = async input => {
    const file = input?.files?.[0];
    if (!file) return null;
    if (!/\.pt$/i.test(file.name)) { input.value=''; notify('请选择 .pt 权重文件'); return null; }
    if (file.size > 1024 * 1024 * 1024) { input.value=''; notify('母模型最大允许 1 GiB'); return null; }
    const form = new FormData();
    form.append('file', file);
    input.disabled = true;
    try {
      notify('母模型正在上传并校验，请勿重复提交');
      const result = await request('/api/v63/base-models/upload', {method:'POST',body:form});
      if (result?.ok !== true || result?.model_status !== 'FOUND') throw new Error('服务器未确认母模型预置成功');
      runtime.cacheLoadedAt = 0;
      await refreshCache(true, {force:true});
      invalidateTrainingOptions();
      await refreshApplication();
      if(result.pending_public)notify(`母模型 ${result.name} 已保存为待核验资产：${result.public_mother_detail||'历史版本摘要不足'}。请点击“补齐历史摘要并重新核对”，确认公共资格后才能训练`);else notify(result.validation_status==='VERIFIED'?`母模型 ${result.name} 已匹配官方可信 SHA256，校验通过；首次训练可直接选择`:`母模型 ${result.name} 已入库；请点击“安全校验”，通过后才能用于首次训练`);
      return result;
    } catch (error) {
      notify(error?.message || '上传母模型失败');
      return null;
    } finally {
      input.disabled = false;
      input.value = '';
    }
  };
  window.uploadResourceMotherModel = input => runtime.uploadMotherModel(input);
  window.verifyResourceMotherModel = async assetId => {
    const key=String(assetId||'');
    if(!/^pt_[0-9a-f]{24}$/.test(key))return notify('母模型资产身份无效');
    try{
      const started=await request(`/api/v63/base-models/assets/${encodeURIComponent(key)}/verify`,{method:'POST'});
      if(!started?.accepted)throw new Error('服务端未接受校验');
      notify('已提交隔离安全校验，可继续操作其他页面');
      runtime.cacheLoadedAt=0;
      await refreshCache(false,{force:true});
      let count=0;
      const poll=async()=>{
        if(getPage()!=='训练资源'||++count>40)return;
        try{const response=await request('/api/v63/base-models/assets');runtime.assetModels=response?.items||[];runtime.verificationEnvironment=response?.verification_environment||{};renderCachePanel();const row=runtime.assetModels.find(item=>item.asset_id===key);if(row&&status(row.validation_status)!=='CHECKING'){if(status(row.validation_status)==='VERIFIED'){invalidateTrainingOptions();await refreshApplication()}return notify(status(row.validation_status)==='VERIFIED'?'母模型校验通过，首次训练时可选':`校验未通过：${motherModelVerifyReason(row.validation_error||row.validation_status)}`)}}catch(_){return}
        registry.startTimeout(`mother-model-${key}`,['训练资源'],poll,1100);
      };
      registry.startTimeout(`mother-model-${key}`,['训练资源'],poll,1100);
    }catch(error){notify(error.message||'母模型校验提交失败')}
  };

  window.recheckResourceMotherPublic = async button => {
    const assetId=String(button?.dataset?.assetId||'');
    if(!/^pt_[0-9a-f]{24}$/.test(assetId))return notify('母模型资产身份无效');
    button.disabled=true;
    try{
      notify('正在按已有 ModelArtifact / 真实文件补齐历史摘要并重新核对公共资格');
      const result=await request(`/api/v63/base-models/assets/${encodeURIComponent(assetId)}/public-eligibility?backfill=true`,{method:'POST'});
      runtime.cacheLoadedAt=0;
      await refreshCache(false,{force:true});
      invalidateTrainingOptions();
      if(result?.public_mother_eligible===true){
        await refreshApplication();
        notify('公共资格已恢复；请继续完成安全校验后再用于训练');
      }else{
        const failed=(result?.backfill_failures||[]).length;
        notify(`公共资格仍未确认：${result?.detail||'历史版本摘要不足'}${failed?`；${failed} 个版本无法从已有产物补齐`:''}`);
      }
    }catch(error){notify(error.message||'公共资格重新核对失败')}
    finally{button.disabled=false}
  };

  window.installResourceMotherModel = async button => {
    const assetId=String(button?.dataset?.assetId||'');
    const nodeId=String(button?.closest('.mother-model-install')?.querySelector('select')?.value||'');
    if(!/^pt_[0-9a-f]{24}$/.test(assetId)||!nodeId)return notify('请选择已验证母模型和在线 Worker 节点');
    button.disabled=true;
    try{
      const result=await request(`/api/v63/base-models/assets/${encodeURIComponent(assetId)}/install`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({node_id:nodeId})});
      if(!result?.ok||!result?.task_id)throw new Error('节点安装任务没有成功创建');
      notify(result.deduplicated?'该模型正在安装，无需重复提交':'已提交节点安装任务；传输和校验在后台进行');
      runtime.cacheLoadedAt=0;
      await refreshCache(false,{force:true});
      const taskId=String(result.task_id);
      let attempts=0;
      const poll=async()=>{
        if(getPage()!=='训练资源'||++attempts>180)return;
        try{
          const response=await request('/api/v63/base-models/installations');
          runtime.installations=response?.items||[];
          renderCachePanel();
          const task=runtime.installations.find(item=>item.task_id===taskId);
          if(task&&!['QUEUED','RUNNING','CANCEL_REQUESTED'].includes(status(task.status))){
            return notify(task.installed?'节点文件安装成功，SHA256 校验一致':`安装未完成：${task.error||task.status}`);
          }
        }catch(_){return}
        registry.startTimeout(`model-install-${taskId}`,['训练资源'],poll,2500);
      };
      registry.startTimeout(`model-install-${taskId}`,['训练资源'],poll,2500);
    }catch(error){notify(error?.message||'无法提交模型安装任务')}
    finally{button.disabled=false}
  };

  window.cancelResourceMotherInstall = async button => {
    const taskId=String(button?.dataset?.taskId||'');
    if(!/^minstall_[0-9a-f]{32}$/.test(taskId))return notify('安装任务编号无效');
    button.disabled=true;
    try{
      await request(`/api/v63/base-models/installations/${encodeURIComponent(taskId)}/cancel`,{method:'POST'});
      notify('已提交取消安装请求；传输中的 Agent 将停止并清理临时文件');
      runtime.cacheLoadedAt=0;
      await refreshCache(false,{force:true});
    }catch(error){notify(error?.message||'取消安装失败')}
    finally{button.disabled=false}
  };

  window.registerDiscoveredResourceModel = async button => {
    const path=String(button?.dataset?.modelPath||'');
    if(!path)return notify('未提供有效的本机模型路径');
    button.disabled=true;
    try{
      const result=await request('/api/v63/base-models/discovered/register',{method:'POST',body:JSON.stringify({path}),headers:{'Content-Type':'application/json'}});
      if(!result?.ok||!result?.asset_id)throw new Error('管理端未确认登记结果');
      notify('发现的模型已登记；完成安全校验后才能用于首次训练');
      await refreshCache(true,{force:true});
    }catch(error){notify(error?.message||'登记模型失败')}
    finally{button.disabled=false}
  };

  window.quickUltraDetect = () => runtime.detectEnvironment({scope: 'auto'});
  window.deepDetectResourceEnvironment = () => runtime.detectEnvironment({scope: 'full'});
  window.detectUltra = () => {
    const root = document.getElementById('uroot')?.value.trim() || '';
    return runtime.detectEnvironment(root ? {scope: 'fast', roots: [root]} : {scope: 'auto'});
  };
  window.scanModels = () => {
    const root = document.getElementById('scanRoot')?.value.trim() || '';
    if (!root) return notify('请先填写要扫描的模型目录');
    return runtime.scanModels({scope: 'directory', roots: [root]});
  };
  window.scanAllModels = () => runtime.scanModels({scope: 'full'});
  const motherSelection = {ids:new Set(), filtered:false, query:'', validationStatus:'', pending:false, page:1, admission:'', fingerprint:''};
  const motherScopes = new WeakMap();
  async function readMotherScope(modal) {
    if (!modal) return null;
    const expected = motherScopes.get(modal);
    const current = motherModelReceiptKeys(await request('/api/auth/session', {cache:'no-store'}));
    if (!current || (expected && expected.scan !== current.scan) || !modal.isConnected)
      throw new Error('当前会话已变化，请重新打开母模型扫描。');
    motherScopes.set(modal, current);
    return current;
  }
  function resetMotherSelection() {
    motherSelection.ids.clear();
    motherSelection.filtered = false;
  }
  function renderMotherSelection(modal) {
    const summary = modal.querySelector('[data-mother-selection]');
    if (!summary) return;
    const {ids, filtered} = motherSelection;
    summary.textContent = filtered ? `筛选结果，排除 ${ids.size} 项` : `已选择 ${ids.size} 项`;
    modal.querySelectorAll('[data-mother-candidate]').forEach(input => {
      input.checked = filtered !== ids.has(input.dataset.motherCandidate);
    });
    const approved = motherSelection.pending || modal.querySelector('[data-mother-confirm]')?.checked;
    modal.querySelectorAll('[data-mother-register]').forEach(button => { button.disabled = !approved || !(filtered || ids.size); });
  }
  window.openResourceMotherScan = async () => {
    showModal('本机母模型扫描', `<div id="resourceMotherScan"><div class="row"><input aria-label="已配置的导入目录" placeholder="留空扫描默认母模型目录"><button class="btn primary" onclick="createResourceMotherScan(this)">扫描授权目录</button><button class="btn" onclick="switchResourceMotherCandidates(false)">扫描候选</button><button class="btn" onclick="switchResourceMotherCandidates(true)">已登记待校验</button><button class="btn" onclick="readResourceMotherScan(1)">刷新扫描结果</button></div><div data-scan-result role="status"></div><div data-mother-operation></div></div>`, true);
    const modal = document.getElementById('resourceMotherScan');
    resetMotherSelection();
    Object.assign(motherSelection,{query:'',validationStatus:'',pending:false,page:1,admission:'',fingerprint:''});
    try {
      const scope = await readMotherScope(modal);
      if (scope && sessionStorage.getItem(scope.scan)) void window.readResourceMotherScan(1);
      if (scope && sessionStorage.getItem(scope.registration)) void window.readResourceMotherRegistration();
    } catch (error) {
      if (modal?.isConnected) modal.querySelector('[data-scan-result]').textContent = error.message;
    }
  };
  window.createResourceMotherScan = async button => {
    const modal = button.closest('#resourceMotherScan');
    const output = modal?.querySelector('[data-scan-result]');
    if (!output || button.disabled) return;
    const root = modal.querySelector('input')?.value.trim() || '';
    button.disabled = true;
    try {
      const scope = await readMotherScope(modal);
      const scan = await request('/api/v63/base-models/discovered/scan', {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({roots: root ? [root] : []}),
      });
      if (!scan.task_id) throw new Error('服务端未返回扫描任务编号');
      sessionStorage.setItem(scope.scan, scan.task_id);
      resetMotherSelection();
      motherSelection.query = '';
      motherSelection.pending = false;
      if (output.isConnected) await window.readResourceMotherScan(1);
    } catch (error) {
      output.textContent = error.message || '扫描受理结果未知';
    } finally {
      button.disabled = false;
    }
  };
  window.readResourceMotherScan = async page => {
    page = Number(page) || 1;
    const pending = motherSelection.pending;
    const modal = document.getElementById('resourceMotherScan');
    const output = modal?.querySelector('[data-scan-result]');
    if (!output) return;
    let scope;
    try { scope = await readMotherScope(modal); }
    catch (error) { if (output.isConnected) output.textContent = error.message; return; }
    const id = sessionStorage.getItem(scope.scan);
    if (!id && !pending) { output.textContent = '尚未提交本机母模型扫描'; return; }
    const readId = String(Number(output.dataset.readId || 0) + 1);
    output.dataset.readId = readId;
    const isCurrent = () => output.isConnected && output.dataset.readId === readId
      && id === sessionStorage.getItem(scope.scan) && pending === motherSelection.pending;
    const key = encodeURIComponent(id || '');
    try {
      const task = pending ? null : await request(`/api/resource-discovery/tasks/${key}`);
      if (!isCurrent()) return;
      const state = task ? canonicalTaskStatus(task) : '';
      const labels = {QUEUED:'等待中心 Worker',RUNNING:'中心 Worker 扫描中',SUCCEEDED:'扫描完成',PARTIAL_SUCCESS:'扫描部分完成',FAILED:'扫描失败',CANCELLED:'扫描已取消',CANCEL_REQUESTED:'正在取消'};
      const label = labels[state] || state || '状态未知';
      if (task) output.textContent = `中心 Worker · ${label}`;
      if (!pending && !task?.result) return;
      const endpoint = pending ? '/api/v63/base-models/pending-assets' : `/api/v63/base-models/discovered/scans/${key}/items`;
      const query = new URLSearchParams({page:String(page),q:motherSelection.query});
      if (pending) query.set('status',motherSelection.validationStatus);
      const candidates = await request(`${endpoint}?${query}`);
      if (!isCurrent()) return;
      motherSelection.page = page;
      const diagnostics = (task?.result?.diagnostics || []).map(row => `<li>${escapeHtml(row.message)}${row.path ? ` · ${escapeHtml(row.path)}` : ''}</li>`).join('');
      const models = candidates.items.map(row => {
        const key = row.asset_id || row.candidate_id;
        const evidence = pending ? ` · ${escapeHtml(row.source)} · ${escapeHtml(row.sha256?.slice(0,12))} · ${escapeHtml(row.validation_status)}${row.validation_error?` · ${escapeHtml(row.validation_error)}`:''}` : '';
        return `<li><label>${key ? `<input type="checkbox" data-mother-candidate="${escapeHtml(key)}" onchange="changeResourceMotherSelection(this)"> ` : ''}${escapeHtml(row.name)} · ${bytes(row.size_bytes)}${evidence}</label></li>`;
      }).join('');
      const statuses = [['','全部待处理状态'],['UNVERIFIED','待校验'],['FAILED','校验失败'],['INVALID','权重无效'],['INTERRUPTED','校验中断']];
      const statusFilter = pending ? `<select data-mother-validation aria-label="校验状态">${statuses.map(([value,text])=>`<option value="${value}" ${value===motherSelection.validationStatus?'selected':''}>${text}</option>`).join('')}</select>` : '';
      const actions = pending
        ? '<button class="btn primary" data-mother-register disabled onclick="registerResourceMotherCandidates(this,\'verify\')">安全校验所选模型</button>'
        : '<label><input type="checkbox" data-mother-confirm onchange="changeResourceMotherSelection(this)"> 确认所选权重属于通用母模型</label><button class="btn primary" data-mother-register disabled onclick="registerResourceMotherCandidates(this,\'register\')">登记所选模型</button><button class="btn" data-mother-register disabled onclick="registerResourceMotherCandidates(this,\'register_and_verify\')">登记并安全校验</button>';
      output.innerHTML = `${task?`<p>中心 Worker · ${escapeHtml(label)}${task.result.skipped_entries > 0 ? ` · 跳过 ${escapeHtml(task.result.skipped_entries)} 项` : ''}</p>`:''}${diagnostics ? `<ul>${diagnostics}</ul>` : ''}
        <h3>待处理模型</h3><div class="row"><input data-mother-query maxlength="160" aria-label="查找待处理模型" value="${escapeHtml(motherSelection.query)}" placeholder="文件名">${statusFilter}<button class="btn" onclick="filterResourceMotherCandidates(this)">查询</button></div>
        <p>当前有 ${escapeHtml(candidates.total)} 个${pending?'已登记待校验模型。':'未登记候选。候选归属和安全资格待确认。'}</p>${models ? `<ul>${models}</ul>` : ''}${page > 1 ? `<button class="btn" onclick="readResourceMotherScan(${page-1})">上一页</button>` : ''}${candidates.has_next ? `<button class="btn" onclick="readResourceMotherScan(${page+1})">下一页</button>` : ''}
        ${candidates.total ? `<div class="row"><button class="btn" onclick="selectResourceMotherCandidates(this,1)">选择本页</button><button class="btn" onclick="selectResourceMotherCandidates(this,2)">选择筛选结果</button><button class="btn" onclick="selectResourceMotherCandidates(this,0)">清除选择</button><span data-mother-selection></span></div><div class="row">${actions}</div>` : ''}`;
      renderMotherSelection(output);
    } catch (error) {
      if (isCurrent()) output.textContent = error.message || '读取扫描结果失败';
    }
  };
  window.switchResourceMotherCandidates = pending => {
    motherSelection.pending = pending;
    motherSelection.query = '';
    motherSelection.validationStatus = '';
    resetMotherSelection();
    void window.readResourceMotherScan(1);
  };
  window.filterResourceMotherCandidates = button => {
    const modal = button.closest('#resourceMotherScan');
    motherSelection.query = modal.querySelector('[data-mother-query]').value.trim();
    motherSelection.validationStatus = modal.querySelector('[data-mother-validation]')?.value || '';
    resetMotherSelection();
    void window.readResourceMotherScan(1);
  };
  window.changeResourceMotherSelection = input => {
    const key = input.dataset.motherCandidate;
    if (key) {
      if (motherSelection.filtered !== input.checked) motherSelection.ids.add(key);
      else motherSelection.ids.delete(key);
    }
    renderMotherSelection(input.closest('#resourceMotherScan'));
  };
  window.selectResourceMotherCandidates = (button, mode) => {
    const modal = button.closest('#resourceMotherScan');
    if (mode === 1) {
      modal.querySelectorAll('[data-mother-candidate]').forEach(input => {
        if (motherSelection.filtered) motherSelection.ids.delete(input.dataset.motherCandidate);
        else motherSelection.ids.add(input.dataset.motherCandidate);
      });
    } else {
      resetMotherSelection();
      motherSelection.filtered = mode === 2;
    }
    const confirmation = modal.querySelector('[data-mother-confirm]');
    if (confirmation) confirmation.checked = false;
    renderMotherSelection(modal);
  };
  window.registerResourceMotherCandidates = async (button, action) => {
    const modal = button.closest('#resourceMotherScan');
    const output = modal.querySelector('[data-mother-operation]');
    const expected = motherScopes.get(modal);
    const id = expected && sessionStorage.getItem(expected.scan);
    const verify = action === 'verify';
    if (button.disabled || (!verify && (!id || !modal.querySelector('[data-mother-confirm]')?.checked))) return;
    const keys = [...motherSelection.ids].sort();
    const selected = motherSelection.filtered ? [] : keys;
    const payload = {selection:motherSelection.filtered?'filtered':'explicit',excluded_ids:motherSelection.filtered?keys:[],query:motherSelection.query,
      ...(verify?{asset_ids:selected,status:motherSelection.validationStatus}:{ownership:'mother_model',candidate_ids:selected,action})};
    const endpoint = verify ? '/api/v63/base-models/pending-assets/verify' : `/api/v63/base-models/discovered/scans/${encodeURIComponent(id)}/register`;
    const fingerprint = JSON.stringify([endpoint,payload]);
    if (motherSelection.fingerprint !== fingerprint) {
      motherSelection.fingerprint = fingerprint;
      motherSelection.admission = Array.from(crypto.getRandomValues(new Uint32Array(4)), value => value.toString(16).padStart(8,'0')).join('');
    }
    button.disabled = true;
    try {
      const scope = await readMotherScope(modal);
      const task = await request(endpoint, {
        method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...payload,idempotency_key:motherSelection.admission}),
      });
      if (!task.task_id) throw new Error('服务端未返回登记任务编号');
      sessionStorage.setItem(scope.registration,task.task_id);
      resetMotherSelection();
      if (output.isConnected) await window.readResourceMotherRegistration();
    } catch (error) {
      output.textContent = error.message || '登记受理结果未知';
    } finally {
      renderMotherSelection(modal);
    }
  };
  window.readResourceMotherRegistration = async (reloadCandidates=false) => {
    const modal = document.getElementById('resourceMotherScan');
    const output = modal?.querySelector('[data-mother-operation]');
    if (!output) return;
    try {
      const scope = await readMotherScope(modal);
      const id = sessionStorage.getItem(scope.registration);
      if (!id) return;
      const task = await request(`/api/resource-discovery/tasks/${encodeURIComponent(id)}`);
      if (!output.isConnected || id !== sessionStorage.getItem(scope.registration) || task.task_id !== id) return;
      const result = task.result || task.operation;
      if (task.result) motherSelection.fingerprint = '';
      const label = task.operation_type === 'mother_model_verification' ? '校验' : '登记';
      const details = (result?.items || []).map(row => `<li>${escapeHtml(row.name)} · ${escapeHtml(row.reason || (row.status==='SUCCEEDED'?'已登记':row.status))}</li>`).join('');
      output.innerHTML = `<button class="btn" onclick="readResourceMotherRegistration(true)">刷新${label}结果</button>${result ? `<p>${label}成功 ${escapeHtml(result.succeeded)}，失败 ${escapeHtml(result.failed)}，跳过 ${escapeHtml(result.skipped)}，待处理 ${escapeHtml(result.pending)}</p>` : ''}${details ? `<ul>${details}</ul>` : ''}`;
      if (reloadCandidates) await window.readResourceMotherScan(motherSelection.page);
    } catch (error) {
      if (output.isConnected) output.textContent = error.message;
    }
  };
  window.refreshResourceDiscoveryCache = () => refreshCache(true, {force: true});
  window.selectResourceEnvironment = async index => {
    const candidate = runtime.environments[Number(index)];
    if (!candidate || status(candidate.status) !== 'AVAILABLE') return notify('该环境不可用，无法启用');
    try {
      await request('/api/ultralytics_env/select', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({python_path: candidate.python_path || candidate.python_executable, root: candidate.root || '', yolo_path: candidate.yolo_path || ''})});
      window.invalidateTrainingDeviceCacheV3?.();
      notify('已启用所选 Ultralytics 环境');
      await refreshApplication();
      await refreshCache(true, {force: true});
    } catch (error) {
      notify(error.message || '启用环境失败');
    }
  };
  window.resourceModelsPage = async direction => {
    if (Number(direction) > 0 && runtime.modelNextCursor) {
      runtime.modelCursorStack.push(runtime.modelCursor);
      runtime.modelCursor = runtime.modelNextCursor;
    } else if (Number(direction) < 0 && runtime.modelCursorStack.length) {
      runtime.modelCursor = runtime.modelCursorStack.pop() || null;
    } else return;
    try {
      await loadModelCache(runtime.modelCursor);
      renderCachePanel();
    } catch (error) {
      notify(error.message || '读取模型缓存失败');
    }
  };

  window.renderResources = function resourceDiscoveryRenderResources() {
    renderBase?.();
    enhanceResourcePage();
    void refreshCache(true);
  };
  runtime.render = window.renderResources;
  window.ResourceDiscoveryRuntime = runtime;
  if (getPage() === '训练资源') window.renderResources();
  return runtime;
}
