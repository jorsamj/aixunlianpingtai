import {withRequestDeadline} from './api.js?v=20261021s';
import {trainingResourceUnavailableReason} from './training-create-hydration.js?v=4226518';
import {normalizeTrainingImgszSource} from './training-draft.js?v=42.25.628';

function required(value, message) {
  if (value === null || value === undefined || String(value).trim() === '') throw new Error(message);
  return value;
}

const TRAINING_TASK_ID_PATTERN = /^train_[0-9a-f]{16,32}$/;

export function isCanonicalTrainingTaskId(value) {
  return TRAINING_TASK_ID_PATTERN.test(String(value || '').trim());
}

export function createCanonicalTrainingTaskId({
  cryptoSource = globalThis.crypto,
  random = Math.random,
} = {}) {
  const taskId = globalThis.BrowserCapabilityRuntime?.createClientId?.(
    'train_', 24, {cryptoSource, random},
  );
  if (!isCanonicalTrainingTaskId(taskId)) {
    throw new Error('训练任务 ID 生成失败，请刷新页面后重试');
  }
  return taskId;
}

export function normalizeTrainingPrecision(value) {
  const precision = String(value || 'auto').trim().toLowerCase();
  return ['auto', 'fp16', 'fp32'].includes(precision) ? precision : 'auto';
}

function integerParameter(value, fallback, label) {
  const raw = value === null || value === undefined || value === '' ? fallback : value;
  const parsed = Number(raw);
  if (!Number.isInteger(parsed)) throw new Error(`${label}必须是整数`);
  return parsed;
}

export function formatTrainingValidationError(body = {}) {
  let detail = body?.detail;
  if (typeof detail === 'string') {
    try { detail = JSON.parse(detail); } catch (_) { return detail; }
  }
  if (!Array.isArray(detail)) return '';
  return detail.map(item => {
    const path = (item?.loc || []).filter(part => String(part) !== 'body').join('.');
    const message = String(item?.msg || '格式不正确');
    return `${path || '请求参数'}：${message}`;
  }).join('；');
}

export function validatePreparedMotherModel({draft, target} = {}) {
  // Current training version is the only allowed iteration base. The selected
  // mother checkpoint matters only when there is no previous version.
  if (String(draft?.baseVersionId || '').trim()) return true;
  if (!Array.isArray(target?.base_models)) return true; // legacy standalone builder
  const selected = String(draft?.config?.model || '').trim();
  const scoped = (Array.isArray(target.algorithm_base_models) ? target.algorithm_base_models : [])
    .filter(model => model?.source === 'algorithm_upload' && model.trainable === true
      && model.algorithm_scope?.project_id
      && model.algorithm_scope?.algorithm_id === draft?.algorithmId);
  const available = [...target.base_models, ...scoped].some(model =>
    String(model?.value || '') === selected
    && String(model?.model_status || '').toUpperCase() === 'FOUND'
    && model?.trainable !== false
    && (/\.pt$/i.test(selected) || /^asset:pt_[0-9a-f]{24}$/.test(selected))
  );
  if (!available) throw new Error('首次训练母模型尚未预置；请先到训练资源上传并选择已就绪的 .pt 权重');
  return true;
}

// The sole predefined-mode policy. No resource resolution is done in the browser:
// the assigned Worker owns final Batch/Workers/Cache decisions at execution time.
export function trainingModePreset(mode, hasPrevious = false) {
  const iteration = Boolean(hasPrevious);
  switch (String(mode || 'full')) {
    case 'quick': return {epochs: iteration ? 20 : 30, imgsz: 640};
    case 'complex': return {epochs: iteration ? 150 : 250, imgsz: 800};
    case 'full': return {epochs: 250, imgsz: 800, workers: 12};
    default: return null;
  }
}

/**
 * FP-05: platform presets are owned by the server (`/api/training_options`).
 * Prefer the server value when it is complete, otherwise fall back to the local
 * policy so an older platform build still creates a valid task. A partial or
 * non-numeric server preset is never applied.
 */
export function trainingModePresetFrom(mode, hasPrevious = false, serverPresets = null) {
  const modes = serverPresets && typeof serverPresets === 'object' ? serverPresets.modes : null;
  const entry = modes && typeof modes === 'object' ? modes[String(mode || 'full')] : null;
  const candidate = entry && typeof entry === 'object' ? entry[hasPrevious ? 'iteration' : 'first'] : null;
  if (candidate && typeof candidate === 'object') {
    const epochs = Number(candidate.epochs);
    const imgsz = Number(candidate.imgsz);
    if (Number.isInteger(epochs) && epochs > 0 && Number.isInteger(imgsz) && imgsz > 0) {
      const preset = {epochs, imgsz};
      const workers = Number(candidate.workers);
      if (candidate.workers !== undefined && Number.isInteger(workers) && workers >= 0) preset.workers = workers;
      const resource = entry && typeof entry === 'object' ? entry.resource : null;
      if (resource && typeof resource === 'object'
          && ['balanced', 'performance', 'stability'].includes(String(resource.profile || ''))) {
        preset.resourceProfile = String(resource.profile);
      }
      return {...preset, ...presetExtras(candidate)};
    }
  }
  return trainingModePreset(mode, hasPrevious);
}

/**
 * CLOSE-03: copy the supported template fields of one preset stage. Only
 * values the training request already accepts are copied; a malformed value is
 * dropped instead of being submitted, so the platform default still applies.
 */
function presetExtras(candidate) {
  const extra = {};
  const bounded = {patience: [1, 500], lr0: [0, 1], weight_decay: [0, 1],
    mosaic: [0, 1], fliplr: [0, 1], hsv_s: [0, 1], degrees: [0, 180]};
  for (const [key, [low, high]] of Object.entries(bounded)) {
    const value = Number(candidate[key]);
    if (candidate[key] !== undefined && Number.isFinite(value) && value >= low && value <= high) {
      extra[key] = value;
    }
  }
  if (candidate.time === null) extra.time = null;
  else if (candidate.time !== undefined) {
    const time = Number(candidate.time);
    if (Number.isFinite(time) && time >= 0) extra.time = time;
  }
  if (typeof candidate.early_stopping_enabled === 'boolean') {
    extra.early_stopping_enabled = candidate.early_stopping_enabled;
  }
  if (typeof candidate.amp === 'boolean') extra.amp = candidate.amp;
  if (['auto', 'fp16', 'bf16', 'fp32'].includes(String(candidate.precision || ''))) {
    extra.precision = String(candidate.precision);
  }
  if (typeof candidate.optimizer === 'string' && candidate.optimizer) {
    extra.optimizer = candidate.optimizer;
  }
  const resource = candidate.resource;
  if (resource && typeof resource === 'object'
      && ['balanced', 'performance', 'stability'].includes(String(resource.profile || ''))) {
    extra.resourceProfile = String(resource.profile);
  }
  return extra;
}

export function normalizeTrainingTimeLimit(value) {
  if (value == null || String(value).trim() === '') return null;
  const hours = Number(value);
  if (hours === 0) return null;
  if (!Number.isFinite(hours) || hours < 0.1 || hours > 720) {
    throw new Error('最长训练时长须为 0.1～720 小时；填写 0 或留空表示不限制');
  }
  return hours;
}

export function trainingEffectiveImgsz({draft, preset, algorithm} = {}) {
  const source = normalizeTrainingImgszSource(draft?.imgszSource, 'default');
  const rawValue = draft?.config?.imgsz;
  const rawMissing = rawValue === null || rawValue === undefined
    || (typeof rawValue === 'string' && rawValue.trim() === '');
  const raw = typeof rawValue === 'number' ? rawValue
    : (rawMissing ? Number.NaN : Number(rawValue));
  const rawValid = Number.isInteger(raw) && raw >= 32 && raw <= 4096;
  const presetSize = Number(preset?.imgsz);
  const presetValid = Number.isInteger(presetSize) && presetSize >= 32 && presetSize <= 4096;
  const hasPreset = Boolean(preset && presetValid);
  const invalid = () => new Error('图像尺寸 imgsz 必须是 32~4096 的整数');
  if (source === 'user') {
    if (rawMissing) throw new Error('图像尺寸 imgsz 为必填项，请输入 32~4096 的整数，或点击恢复默认');
    if (!rawValid) throw invalid();
    return raw;
  }
  if (source === 'unknown' || source === 'inherited') {
    if (!rawMissing) {
      if (!rawValid) throw invalid();
      return raw;
    }
  }
  if (hasPreset) return presetSize;
  if (!rawMissing) {
    if (!rawValid) throw invalid();
    return raw;
  }
  const fallback = Number(algorithm?.default_imgsz);
  return Number.isInteger(fallback) && fallback >= 32 && fallback <= 4096 ? fallback : 640;
}

export function buildTrainingEngineParameters({draft, target, algorithm, preset: presetOverride} = {}) {
  if (!draft) throw new Error('训练草稿尚未就绪，请关闭训练窗口后重新打开。');
  required(target?.id, '请选择可用训练资源');
  required(algorithm?.key, '请选择可用训练算法');
  validatePreparedMotherModel({draft,target});

  const rawConfig = draft.config || {};
  const mode = String(draft.trainingMode || (draft.resource?.strategy === 'manual' ? 'custom' : 'full'));
  // CLOSE-03: the caller may inject the server-owned template stage; the local
  // policy stays only as the fallback for an older platform.
  const preset = presetOverride === undefined
    ? trainingModePreset(mode, Boolean(draft.baseVersionId))
    : presetOverride;
  // Presets never inherit hidden manual/advanced values from a previous custom
  // task or an old dialog session. Keep the explicitly selected mother model and precision;
  // existing optimizer, augmentation and quality defaults remain canonical here.
  // Image size provenance is explicit metadata on the canonical draft: values that
  // equal the default/preset (including 640/800) are never guessed as manual.
  const imgsz = trainingEffectiveImgsz({draft, preset, algorithm});
  if (!Number.isInteger(imgsz) || imgsz < 32 || imgsz > 4096) {
    throw new Error('图像尺寸 imgsz 必须是 32~4096 的整数');
  }
  // The template stage owns epochs/size/workers and the advanced values the page
  // applied from it; an explicit post-apply edit is carried by rawConfig.
  const config = preset
    ? {...rawConfig, model: rawConfig.model,
       imgsz,
       epochs: preset.epochs,
       workers: preset.workers ?? rawConfig.workers,
       stop_threshold: .90, eval_interval: 10, eval_metric: 'map50'}
    : {...rawConfig, imgsz};
  return {
    framework: target.framework === 'paddle' ? 'paddle' : 'ultralytics',
    target: target.type === 'server' ? 'remote' : 'local',
    server_id: target.server_id,
    algorithm: algorithm.key || '',
    model: config.model || algorithm.base_model || '',
    epochs: preset?.epochs ?? config.epochs ?? (draft.baseVersionId ? 80 : (algorithm.default_epochs ?? 150)),
    imgsz,
    batch: integerParameter(draft.resource?.batch ?? config.batch ?? algorithm.default_batch, 8, 'Batch'),
    device: draft.resource?.device || config.device || 'auto',
    include_empty: false,
    patience: config.patience ?? 40,
    early_stopping_enabled: config.early_stopping_enabled === true,
    time: normalizeTrainingTimeLimit(config.time),
    precision: normalizeTrainingPrecision(config.precision),
    workers: integerParameter(draft.resource?.workers ?? preset?.workers ?? config.workers, 0, 'Workers'),
    optimizer: config.optimizer || 'auto',
    lr0: config.lr0 ?? .01,
    lrf: config.lrf ?? .01,
    momentum: config.momentum ?? .937,
    weight_decay: config.weight_decay ?? .0005,
    warmup_epochs: config.warmup_epochs ?? 3,
    close_mosaic: config.close_mosaic ?? 10,
    mosaic: config.mosaic ?? 1,
    mixup: config.mixup ?? 0,
    hsv_h: config.hsv_h ?? .015,
    hsv_s: config.hsv_s ?? .7,
    hsv_v: config.hsv_v ?? .4,
    degrees: config.degrees ?? 0,
    translate: config.translate ?? .1,
    scale: config.scale ?? .5,
    shear: config.shear ?? 0,
    perspective: config.perspective ?? 0,
    flipud: config.flipud ?? 0,
    fliplr: config.fliplr ?? .5,
    cache: draft.resource?.cache ?? config.cache ?? false,
    pretrained: config.pretrained !== false,
    amp: normalizeTrainingPrecision(config.precision) === 'fp32' ? false : normalizeTrainingPrecision(config.precision) === 'fp16' ? true : config.amp !== false,
    single_cls: Boolean(config.single_cls),
    rect: Boolean(config.rect),
    cos_lr: Boolean(config.cos_lr),
    freeze: config.freeze ?? 0,
    multi_scale: config.multi_scale ?? 0,
    save_period: config.save_period ?? -1,
    seed: config.seed ?? 0,
    deterministic: config.deterministic !== false,
    val_max_samples: config.val_max_samples ?? 0,
    eval_interval: config.eval_interval ?? 0,
    eval_metric: config.eval_metric || 'map50',
    continue_threshold: config.continue_threshold ?? 0,
    stop_threshold: config.stop_threshold ?? 0,
    auto_convert_targets: config.auto_convert_targets || [],
    ai_intervention_enabled: false,
    resource_strategy: preset ? 'auto' : (draft.resource?.strategy || config.resource_strategy || 'manual'),
    resource_profile: preset
      ? (preset.resourceProfile || 'performance')
      : (draft.resource?.profile || config.resource_profile || 'performance'),
    gpu_policy: 'exclusive',
  };
}

export function buildTrainingStartPayload({draft, target, algorithm, trainingDraftToRequest, serverPresets} = {}) {
  if (typeof trainingDraftToRequest !== 'function') throw new Error('训练请求构建器不可用');
  const mode = String(draft?.trainingMode || (draft?.resource?.strategy === 'manual' ? 'custom' : 'full'));
  const presetOverride = serverPresets
    ? trainingModePresetFrom(mode, Boolean(draft?.baseVersionId), serverPresets)
    : undefined;
  const parameters = buildTrainingEngineParameters({draft, target, algorithm, preset: presetOverride});
  const payload = trainingDraftToRequest(draft, parameters);
  // The draft normalizer deliberately pins automatic modes to 'performance' for
  // legacy drafts. A server template is the authority that may choose balanced or
  // stability, so it is applied after normalization, never guessed here.
  if (presetOverride && presetOverride.resourceProfile) {
    payload.resource_profile = presetOverride.resourceProfile;
  }
  return payload;
}

export function validateTrainingDevice(draft, devices = [], target = null) {
  if (target?.scheduler_owned === true) {
    return {id: 'auto', type: 'scheduler', available: true};
  }
  const device = String(draft?.resource?.device || '').trim();
  if (!device) throw new Error('请选择可用训练设备');
  const match = (devices || []).find(row => String(row?.id || '') === device);
  if (!match || match.available === false) {
    throw new Error('当前训练设备不可用，请重新打开训练窗口并选择可用设备');
  }
  return match;
}

export const TRAINING_ADMISSION_ISSUE_NAMES = Object.freeze({
  missing_annotation:'缺少正式标注', partial_review_scope:'标签审核范围不完整',
  stale_ground_truth:'标注与当前图片不一致', material_unavailable:'素材不可读取',
  duplicate_annotation_conflict:'同图不同GT冲突', content_hash_leakage:'Train / Val / Test 内容交叉',
});

export function collectTrainingAdmissionBlockers({draft,base,target,benchmarkStatus,compatibility,
  submitting=false,externalReadiness,additional=[]}={}) {
  const blockers=[];
  const add=(code,message,{transient=false,count=null,...details}={})=>blockers.push({code,message,transient,count,...details});
  if(submitting)add('submitting','训练任务正在创建，请等待服务端确认',{transient:true});
  if(!String(draft?.algorithmId||'').trim())add('algorithm','请选择有效算法');
  if(draft?.benchmarkReuseEnabled&&benchmarkStatus?.loading)add('benchmark-loading','正在读取固定Test基准',{transient:true});
  if(draft?.benchmarkReuseEnabled&&benchmarkStatus?.load_error)add('benchmark-error',String(benchmarkStatus.load_error));
  if((draft?.trainSelectionRef?Number(draft.trainSelectionCount||0):(draft?.materialIds||[]).length)<2)add('materials','至少需要2张有效训练素材',{count:(draft?.materialIds||[]).length});
  if(base?.blocked)add('iteration','历史算法没有成功且成果有效的可迭代版本，请核对模型版本');
  if(!base?.hasPrevious&&Array.isArray(target?.base_models)){
    try{validatePreparedMotherModel({draft,target})}catch(error){add('mother-model-not-ready',error.message||'母模型未就绪')}
  }
  if(compatibility!=null&&compatibility?.ready!==true){
    if(compatibility?.error)add('material-compatibility-error',`训练素材检查失败：${compatibility.error}，可重新检查`);
    else add('material-compatibility-loading','正在检查训练素材，请稍候',{transient:true});
  }
  if(compatibility?.ready===true&&Number(compatibility.issue_count||0)>0){
    const raw=compatibility.affected_image_count;
    const count=raw!==undefined&&raw!==null&&Number.isFinite(Number(raw))?Number(raw):null;
    add('material-compatibility',count===null?'训练素材存在未处理问题':`本次有 ${count} 张素材不符合训练条件`,{count,issue_count:Number(compatibility.issue_count)});
    for(const [code,value] of Object.entries(compatibility.issue_counts||{}))if(Number(value)>0){
      const labelText=(compatibility.effective_label_codes||[]).join('、');
      const message=code==='partial_review_scope'&&labelText?`${value} 张素材尚未确认是否包含 ${labelText}`:TRAINING_ADMISSION_ISSUE_NAMES[code]||`其他素材问题（${code}）`;
      add(code,message,{count:Number(value),count_unit:'问题条目'});
    }
  }
  if(externalReadiness?.ready===false)add(externalReadiness.reason||'external-master-data',externalReadiness.message||'畅联云算法主数据尚未就绪，请重新同步');
  for(const item of additional)if(item?.code&&!blockers.some(row=>row.code===item.code||row.message===item.message))add(item.code,item.message||item.code,item);
  return blockers;
}

export function trainingSubmitReadiness(options={}) {
  const first=collectTrainingAdmissionBlockers(options)[0];
  return first?{ready:false,reason:first.code}:{ready:true,reason:''};
}

export function supplementCandidateContext({asset, draft, base} = {}) {
  if (!asset || !draft) return null;
  const versionId = String(
    draft.baseVersionId
    || base?.versionId
    || asset.current_version_id
    || ''
  ).trim();
  const version = (asset.versions || []).find(row =>
    String(row?.id || row?.version_id || '').trim() === versionId
  );
  const candidateSet = version?.supplement_data_candidate_set;
  const candidateSetId = String(candidateSet?.candidate_set_id || '').trim().toLowerCase();
  if (!candidateSetId) return null;
  if (!/^[0-9a-f]{64}$/.test(candidateSetId)) {
    throw new Error('补数据 Candidate Set 状态异常，请刷新算法版本后重试');
  }
  const candidateIds = [...new Set(
    (candidateSet?.material_ids || []).map(value => String(value || '').trim()).filter(Boolean)
  )];
  const selectedIds = new Set([
    ...(draft.materialIds || []),
    ...(draft.testMaterialIds || []),
  ].map(value => String(value || '').trim()).filter(Boolean));
  const adoptedMaterialIds = candidateIds.filter(id => selectedIds.has(id));
  return {
    candidateSetId,
    versionId,
    sourceCandidateCount: candidateIds.length,
    adoptedMaterialIds,
    adoptedCount: adoptedMaterialIds.length,
    active: adoptedMaterialIds.length > 0,
  };
}

export function benchmarkReuseContext({asset, draft, base, benchmark} = {}) {
  if (!draft?.benchmarkReuseEnabled) return null;
  if (!asset || !draft) throw new Error('固定评测基准所属算法不存在，请刷新后重试');
  if (!benchmark || benchmark.loading) throw new Error('固定评测基准正在校验，请稍后再提交训练');
  if (benchmark.load_error) throw new Error(benchmark.reason || '固定评测基准读取失败，请刷新后重试');
  if (benchmark.available !== true) throw new Error(benchmark.reason || '当前版本没有可复用的固定评测基准');
  const algorithmId = String(asset.id || '').trim();
  if (String(benchmark.algorithm_id || '').trim() !== algorithmId) {
    throw new Error('固定评测基准所属算法已变化，请重新打开训练窗口');
  }
  const currentVersionId = String(asset.current_version_id || '').trim();
  const sourceVersionId = String(benchmark.source_version_id || '').trim();
  const draftVersionId = String(draft.baseVersionId || base?.versionId || currentVersionId || '').trim();
  if (!sourceVersionId || !currentVersionId || sourceVersionId !== currentVersionId
      || (draftVersionId && draftVersionId !== sourceVersionId)) {
    throw new Error('固定评测基准来源版本已变化，请重新打开训练窗口');
  }
  const scopeId = String(benchmark.scope_id || '').trim().toLowerCase();
  if (!/^[0-9a-f]{64}$/.test(scopeId)) throw new Error('固定评测基准 Scope 状态异常，请重新评测后再训练');
  if (String(benchmark.binding_level || '') !== 'bundle_verified') {
    throw new Error('当前评测基准未绑定已校验 Test Bundle，不能用于严格复用');
  }
  const testImageCount = Number(benchmark.test_image_count || 0);
  if (!Number.isInteger(testImageCount) || testImageCount <= 0) {
    throw new Error('固定评测基准试验素材数量异常，请重新评测后再训练');
  }
  return {
    algorithmId,
    sourceVersionId,
    scopeId,
    snapshotId: String(benchmark.snapshot_id || '').trim(),
    testImageCount,
    bindingLevel: 'bundle_verified',
  };
}

const CREATED_TRAINING_STATUSES = new Set(['QUEUED', 'WAITING_RESOURCE', 'RUNNING', 'PAUSED']);
// A repository lookup proves persistence even if execution has already ended.
const PERSISTED_TRAINING_STATUSES = new Set([...CREATED_TRAINING_STATUSES,'AWAITING_CONFIRMATION','PARTIAL_SUCCESS','SUCCEEDED','CANCEL_REQUESTED','CANCELLED','FAILED','BLOCKED_BY_ENVIRONMENT','BLOCKED_BY_HARDWARE']);

const TRAINING_SUBMIT_PRESENTATIONS = Object.freeze({
  configuration: Object.freeze({
    tone: 'working', activeStep: 0, completedSteps: 0,
    title: '正在校验训练配置', detail: '正在核验训练设备与算法版本',
  }),
  materials: Object.freeze({
    tone: 'working', activeStep: 1, completedSteps: 1,
    title: '正在核验训练素材', detail: '正在确认素材、标签与训练范围',
  }),
  submit: Object.freeze({
    tone: 'working', activeStep: 2, completedSteps: 2,
    title: '正在提交训练任务', detail: '服务端正在创建可恢复的持久任务',
  }),
  success: Object.freeze({
    tone: 'success', activeStep: 2, completedSteps: 3,
    title: '训练任务创建成功', detail: '任务已持久化，执行状态请在训练任务列表查看',
  }),
});

export function trainingSubmitPresentation(stage, options = {}) {
  const value = String(stage || 'idle');
  if (value === 'blocked') return {tone:'error',activeStep:1,completedSteps:1,title:'训练暂不可开始',detail:'请查看完整阻塞原因，调整配置后重新检查',retrySafe:true};
  if (value === 'checking-negatives') return {...TRAINING_SUBMIT_PRESENTATIONS.materials,title:'正在核验本次目标负样本',detail:'必要时请确认图片不含所选目标；原图与正式标注保持不变'};
  if (value === 'checking-materials') return {...TRAINING_SUBMIT_PRESENTATIONS.materials,title:'正在检查训练素材、标签与 GT'};
  if (value === 'verifying') return {tone:'working',activeStep:2,completedSteps:2,title:'正在确认创建结果',detail:'创建请求已中断，正在按原任务 ID 核对持久化结果'};
  if (value === 'created') return {...TRAINING_SUBMIT_PRESENTATIONS.success};
  if (value === 'failed') {
    const failedAt = String(options.failedAt || '');
    const fallback = trainingSubmitPresentation(failedAt || 'sync-draft');
    const uncertain = options.outcomeUncertain === true;
    const taskId = String(options.taskId || '').trim();
    return {
      tone: uncertain ? 'uncertain' : 'error',
      activeStep: fallback.activeStep,
      completedSteps: fallback.completedSteps,
      title: uncertain ? '创建结果暂未确认' : '训练任务未创建',
      detail: uncertain
        ? `创建结果尚未确认：${String(options.error || '网络连接中断')}。请先到任务列表核对 ${taskId || '本次任务 ID'}，不要重复提交。`
        : String(options.error || '请检查训练配置后重试'),
      retrySafe: !uncertain,
      taskId,
    };
  }
  if (value === 'build-payload') return {...TRAINING_SUBMIT_PRESENTATIONS.materials};
  if (value === 'posting') return {...TRAINING_SUBMIT_PRESENTATIONS.submit};
  return {...TRAINING_SUBMIT_PRESENTATIONS.configuration};
}

export function validateTrainingCreatedResponse(body, expectedTaskId = '', expectedIdentity = {}) {
  const task = body?.task;
  const taskId = String(task?.task_id || '').trim();
  const kind = String(task?.kind || task?.task_type || '').trim().toUpperCase();
  const taskType = String(task?.task_type || task?.kind || '').trim().toUpperCase();
  const status = String(task?.status || '').trim().toUpperCase();
  if (body?.ok !== true || !taskId || kind !== 'TRAINING' || taskType !== 'TRAINING' || !(expectedIdentity.persistedLookup?PERSISTED_TRAINING_STATUSES:CREATED_TRAINING_STATUSES).has(status)) {
    throw new Error('训练创建响应缺少正式任务身份，请保留当前窗口并重试');
  }
  const expected = String(expectedTaskId || '').trim();
  if (expected && taskId !== expected) {
    throw new Error(`训练创建返回的任务身份不一致：期望 ${expected}，实际 ${taskId}`);
  }
  for (const [field, expectedValue] of [['project_id', expectedIdentity.projectId], ['algorithm_id', expectedIdentity.algorithmId]]) {
    const actual = String(task[field] || (field === 'algorithm_id' ? task.algorithm_asset_id : '') || '').trim();
    if (expectedValue && (field === 'project_id' || actual) && actual !== String(expectedValue)) {
      throw new Error('训练创建返回的项目或算法身份不一致，请查询任务状态');
    }
  }
  return task;
}
function renderSupplementCandidateSummary(context) {
  if (typeof document === 'undefined') return;
  const root = document.querySelector?.('.train-v3-summary');
  if (!root) return;
  let card = root.querySelector?.('[data-supplement-candidate-summary]') || null;
  if (!context?.candidateSetId) {
    card?.remove?.();
    return;
  }
  if (!card) {
    card = document.createElement?.('div');
    if (!card) return;
    card.dataset.supplementCandidateSummary = 'true';
    const label = document.createElement('span');
    label.textContent = '反馈补数据';
    const value = document.createElement('b');
    value.dataset.supplementCandidateValue = 'true';
    card.append(label, value);
    root.append(card);
  }
  const value = card.querySelector?.('[data-supplement-candidate-value]');
  if (value) value.textContent = String(context.adoptedCount) + ' / ' + String(context.sourceCandidateCount) + ' 张';
  card.title = context.active
    ? '提交训练时由后端再次核验候选素材与标注，最终采用范围以 Snapshot 为准'
    : '当前训练素材未包含已冻结反馈候选';
}
export const TRANSFER_STRATEGY_LABELS = Object.freeze({
  full_inherit: '完整继承',
  mapped_transfer: '智能迁移',
  reset_class_outputs: '通用权重迁移',
  scratch: '从零训练',
});

export function trainingTransferSummary(preview) {
  if (!preview || typeof preview !== 'object') return null;
  const strategy = String(preview.resolved_strategy || '');
  // No resolved strategy means the server has no verified plan to show yet.
  if (!strategy) return null;
  const source = preview.source || {};
  const target = preview.target || {};
  const mapped = Number(preview.mapped_class_count || 0);
  const fresh = Number(preview.new_class_count || 0);
  return {
    strategy,
    strategyLabel: TRANSFER_STRATEGY_LABELS[strategy] || strategy || '待核验',
    sourceLabel: String(source.label || source.asset_id || '当前来源模型'),
    sourceNc: Number(source.nc || 0),
    targetNc: Number(target.nc || 0),
    mapped,
    fresh,
    explanation: String(preview.explanation || ''),
    planDigest: String(preview.plan_digest || ''),
  };
}

function transferSourceLabel(row) {
  if (row?.decision === 'new') return '学习新类别';
  if (row?.status !== 'mapped') return '学习新类别（无自动匹配）';
  return `来源 ${row.source_name || ''}（#${row.source_class_id}）`;
}

function renderTransferSourceEditor(card, state, summary) {
  const target = state?.editing;
  if (!target) {
    card.querySelector?.('[data-transfer-source-editor]')?.remove?.();
    return;
  }
  let editor = card.querySelector?.('[data-transfer-source-editor]');
  if (!editor) {
    editor = document.createElement('div');
    editor.dataset.transferSourceEditor = 'true';
    editor.className = 'transfer-source-editor';
    card.insertBefore?.(editor, card.querySelector?.('[data-transfer-plan-table]') || null);
  }
  const sources = Array.isArray(state?.preview?.source_classes) ? state.preview.source_classes : [];
  const title = document.createElement('div');
  title.className = 'transfer-source-title';
  title.textContent = `为「${target}」选择来源类别：` + '目标类别只能是本次训练标签，来源必须来自当前模型。';
  const filter = document.createElement('input');
  filter.type = 'search';
  filter.placeholder = '搜索来源类别名称';
  filter.dataset.transferSourceFilter = 'true';
  filter.value = String(state?.sourceFilter || '');
  const list = document.createElement('div');
  list.className = 'transfer-source-list';
  list.dataset.transferSourceList = 'true';
  const options = [
    {value: 'auto', text: '自动匹配（推荐）：按名称自动对应来源类别'},
    {value: 'new', text: '学习新类别：不继承任何来源类别输出'},
    ...sources.map(row => ({value: String(row.class_id), text: `${row.name} · #${row.class_id}`})),
  ].filter(option => !state.sourceFilter
    || option.text.toLowerCase().includes(String(state.sourceFilter).toLowerCase()));
  list.replaceChildren(...options.map(option => {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'transfer-source-option';
    button.dataset.transferSourcePick = option.value;
    button.textContent = option.text;
    return button;
  }));
  if (!options.length) {
    const empty = document.createElement('span');
    empty.className = 'transfer-source-empty';
    empty.textContent = '没有匹配的来源类别';
    list.append(empty);
  }
  const confirm = document.createElement('div');
  confirm.className = 'transfer-source-confirm';
  confirm.textContent = '不同名称的映射表示两个类别业务语义相同，仅用于迁移兼容的类别参数。';
  editor.replaceChildren(title, filter, list, confirm);
}

function bindTransferPlanDelegation(card, handlers) {
  if (card.dataset.transferPlanBound === 'true') return;
  card.dataset.transferPlanBound = 'true';
  card.addEventListener('click', event => {
    const pick = event.target?.closest?.('[data-transfer-source-pick]');
    if (pick) {
      event.preventDefault();
      handlers.onPick?.(card.dataset.transferEditingTarget || '', pick.dataset.transferSourcePick);
      return;
    }
    const edit = event.target?.closest?.('[data-transfer-source-edit]');
    if (edit) {
      event.preventDefault();
      handlers.onEdit?.(edit.dataset.transferSourceEdit);
    }
  });
  card.addEventListener('input', event => {
    if (event.target?.matches?.('[data-transfer-source-filter]')) {
      handlers.onFilter?.(event.target.value);
    }
  });
}

function renderTransferPlanSummary(state) {
  if (typeof document === 'undefined') return;
  const root = document.querySelector?.('.train-v3-summary');
  if (!root) return;
  const existing = root.querySelector?.('[data-transfer-plan-summary]') || null;
  const summary = trainingTransferSummary(state?.preview);
  if (!summary) {
    existing?.remove?.();
    return;
  }
  let card = existing;
  if (!card) {
    card = document.createElement('details');
    card.dataset.transferPlanSummary = 'true';
    card.className = 'train-transfer-plan';
    const head = document.createElement('summary');
    head.dataset.transferPlanHead = 'true';
    const table = document.createElement('table');
    table.dataset.transferPlanTable = 'true';
    card.append(head, table);
    root.append(card);
  }
  if (state.handlers) bindTransferPlanDelegation(card, state.handlers);
  // Strategy control: the strategy is a real draft field that flows into the
  // creation request; it is not a display-only button.
  let strategyRow = card.querySelector?.('[data-transfer-strategy-row]');
  if (!strategyRow) {
    strategyRow = document.createElement('div');
    strategyRow.dataset.transferStrategyRow = 'true';
    strategyRow.className = 'transfer-strategy-row';
    const label = document.createElement('span');
    label.textContent = '初始化策略';
    const select = document.createElement('select');
    select.dataset.transferStrategy = 'true';
    select.innerHTML = [
      ['auto', '智能迁移（推荐）'],
      ['reset_class_outputs', '通用权重迁移（不继承类别输出）'],
      ['scratch', '从零训练（不加载来源权重）'],
    ].map(([value, text]) => `<option value="${value}">${text}</option>`).join('');
    select.addEventListener('change', () => state.handlers?.onStrategy?.(select.value));
    strategyRow.append(label, select);
    card.insertBefore?.(strategyRow, card.querySelector?.('[data-transfer-plan-table]') || null);
  }
  const strategySelect = strategyRow.querySelector?.('[data-transfer-strategy]');
  if (strategySelect && strategySelect.value !== String(state.strategy || 'auto')) {
    strategySelect.value = String(state.strategy || 'auto');
  }
  if (state.handlers?.hasPrevious) {
    // Version inheritance forbids scratch; the option stays visible but is not
    // selectable, so the user sees why instead of hitting a server error.
    const scratchOption = strategySelect?.querySelector?.('option[value="scratch"]');
    if (scratchOption) scratchOption.disabled = true;
  }
  const head = card.querySelector?.('[data-transfer-plan-head]');
  if (head) {
    head.textContent =
      `模型初始化：${summary.strategyLabel} · 目标 ${summary.targetNc} 类 · `
      + (summary.mapped ? `计划继承 ${summary.mapped} 类` : '无类别继承')
      + (summary.fresh ? ` · 新初始化 ${summary.fresh} 类` : '')
      + (state?.sourceChanged ? ' · 来源模型已变化，类别映射需重新确认' : '');
    card.title = summary.explanation;
  }
  if (state?.sourceChanged) card.dataset.transferSourceChanged = 'true';
  else delete card.dataset.transferSourceChanged;
  const table = card.querySelector?.('[data-transfer-plan-table]');
  if (table) {
    const rows = (state.preview.classes || []).map(row => {
      const label = String(row.target_output_name || row.target_code || '');
      const button = `<button type="button" class="transfer-source-button" `
        + `data-transfer-source-edit="${String(row.target_code || '')}">`
        + `${transferSourceLabel(row)}</button>`;
      return `<tr><td>${label}</td><td>${row.target_class_id}</td><td>${button}</td></tr>`;
    });
    table.innerHTML =
      '<thead><tr><th>目标标签</th><th>Class ID</th><th>计划处理</th></tr></thead>'
      + `<tbody>${rows.join('')}</tbody>`;
  }
  card.dataset.transferEditingTarget = String(state.editing || '');
  renderTransferSourceEditor(card, state, summary);
  if (!summary.mapped) {
    card.open = Boolean(state?.expanded);
  }
}

export function installTrainingSubmitRuntime({
  getState,
  projectId,
  trainingDraftRuntime,
  trainingDraftToRequest,
  reloadRelated,
  renderAlgorithms,
  trainingTaskRuntime,
  materialSummaryRuntime,
  closeModal,
  notify,
  admissionMode = 'synchronous',
} = {}) {
  if (typeof window === 'undefined') return null;
  if (window.__trainingSubmitRuntimeInstalled) return window.TrainingSubmitRuntime;
  if (!trainingDraftRuntime?.sync || typeof trainingDraftToRequest !== 'function') {
    throw new Error('TrainingSubmitRuntime missing canonical draft dependencies');
  }

  const originalSubmit = window.submitTrain429;
  let destroyed = false;
  let submitting = false;
  let lastStage = 'idle';
  let lastError = '';
  let lastPresentation = null;
  let serverRejection = null;
  let submissionRoot = null;
  let submissionButton = null;
  // UI request receipts only: the TaskRepository remains execution truth.
  const uncertainSubmissions = new Map();
  const receiptKey = (pid, algorithmId = '') => `training-create-pending:${pid}${algorithmId ? `:${algorithmId}` : ''}`;
  function currentDraftAlgorithmId() {
    return String((getState?.() || {}).trainingDraft?.algorithmId || '').trim();
  }
  // MM-TRANSFER: the plan preview is server-resolved and read-only here. It is
  // debounced and bounded so it can never block or slow down submission, and a
  // failure only hides the card (the creation path re-validates everything).
  const transferPlanState = {key: '', requestId: 0, loading: false, preview: null, error: '', timer: null, editing: '', sourceFilter: '', mappings: [], handlers: null};
  function transferPlanMappings(draft) {
    // Three-state decision rows: auto (no row), mapped (confirmed source), new
    // (explicitly learn from scratch). Rows that cannot be expressed are kept so
    // the server can reject them instead of silently training a different model.
    const rows = Array.isArray(draft?.config?.base_label_mapping) ? draft.config.base_label_mapping : [];
    return rows
      .filter(row => row && String(row.target_code || '').trim())
      .map(row => {
        const target_code = String(row.target_code || '').trim();
        const mode = String(row.mode || '').trim().toLowerCase();
        if (mode === 'new') return {mode: 'new', target_code};
        if (Number.isInteger(Number(row.source_class_id))
            && String(row.source_class_id ?? '') !== '') {
          return {mode: 'mapped', target_code, source_class_id: Number(row.source_class_id)};
        }
        return {...row, target_code};
      })
      .filter(row => row.mode !== 'auto');
  }
  function setTransferPlanMapping(targetCode, decision) {
    const draft = (getState?.() || {}).trainingDraft || {};
    const target = String(targetCode || '').trim();
    const current = transferPlanMappings(draft).filter(row => String(row.target_code) !== target);
    const value = String(decision ?? '').trim();
    if (value === 'new') current.push({mode: 'new', target_code: target});
    else if (value !== '' && value !== 'auto') {
      const identity = transferPlanState.preview?.source || {};
      const sourceAsset = String(identity.asset_id || identity.base_version_id || '').trim();
      current.push({
        mode: 'mapped', target_code: target, source_class_id: Number(value),
        // Bind the row to the source it was chosen against so a changed model can
        // never replay the same class id (server-side rejection, not guesswork).
        ...(sourceAsset ? {source_asset_id: sourceAsset} : {}),
        ...(String(identity.sha256 || '').trim()
          ? {source_sha256: String(identity.sha256).trim()} : {}),
      });
    }
    trainingDraftRuntime?.update?.({config: {base_label_mapping: current}});
    transferPlanState.key = '';
    transferPlanState.editing = '';
    transferPlanState.sourceFilter = '';
  }
  transferPlanState.handlers = {
    onEdit: targetCode => {
      transferPlanState.editing = transferPlanState.editing === targetCode ? '' : String(targetCode || '');
      transferPlanState.sourceFilter = '';
      renderTransferPlanSummary(transferPlanState);
    },
    onPick: (targetCode, sourceClassId) => {
      try { setTransferPlanMapping(targetCode, sourceClassId); }
      catch (error) { console.warn('training transfer mapping update failed', error); }
    },
    onStrategy: value => {
      const strategy = String(value || 'auto');
      try {
        trainingDraftRuntime?.update?.({config: {transfer_strategy: strategy}});
        transferPlanState.key = '';
        transferPlanState.strategy = strategy;
        transferPlanState.editing = '';
        transferPlanState.sourceFilter = '';
      } catch (error) { console.warn('training transfer strategy update failed', error); }
    },
    hasPrevious: false,
    onFilter: value => {
      transferPlanState.sourceFilter = String(value || '');
      const card = document.querySelector?.('[data-transfer-plan-summary]');
      if (card) renderTransferSourceEditor(card, transferPlanState, trainingTransferSummary(transferPlanState.preview));
    },
  };
  function transferPlanStrategy(draft) {
    return String(draft?.config?.transfer_strategy || 'auto').trim() || 'auto';
  }
  function transferPlanKey(draft) {
    return [
      String(projectId?.() || ''),
      currentDraftAlgorithmId(),
      String(draft?.model || draft?.config?.model || ''),
      (draft?.newLabelCodes || []).join(','),
      String(draft?.baseVersionId || ''),
      String(draft?.config?.transfer_strategy || 'auto'),
      draft?.config?.pretrained !== false,
      JSON.stringify(draft?.advancedLabelConfig || []),
      JSON.stringify(transferPlanMappings(draft)),
    ].join('|');
  }
  function setManagedTimer(callback, delay) {
    // Real timers in the browser; a test harness may provide only the global
    // timer functions, so resolve them explicitly instead of assuming window.
    if (typeof window !== 'undefined' && typeof window.setTimeout === 'function') {
      return {owner: window, id: window.setTimeout(callback, delay)};
    }
    if (typeof setTimeout === 'function') return {owner: null, id: setTimeout(callback, delay)};
    return null;
  }
  function clearManagedTimer(timer) {
    if (!timer) return;
    if (timer.owner && typeof timer.owner.clearTimeout === 'function') {
      timer.owner.clearTimeout(timer.id);
      return;
    }
    if (typeof clearTimeout === 'function') clearTimeout(timer.id);
  }
  function scheduleTransferPlanRefresh() {
    if (typeof window === 'undefined' && typeof setTimeout !== 'function') return;
    clearManagedTimer(transferPlanState.timer);
    transferPlanState.timer = setManagedTimer(() => {
      transferPlanState.timer = null;
      void refreshTransferPlanSummary();
    }, 280);
  }
  async function refreshTransferPlanSummary() {
    const draft = (getState?.() || {}).trainingDraft || {};
    const pid = String(projectId?.() || '');
    const aid = currentDraftAlgorithmId();
    const model = String(draft.model || draft.config?.model || '').trim();
    if (!pid || !aid || !model) {
      ++transferPlanState.requestId;
      transferPlanState.loading = false;
      transferPlanState.preview = null;
      transferPlanState.key = '';
      renderTransferPlanSummary(transferPlanState);
      return;
    }
    const key = transferPlanKey(draft);
    if (key === transferPlanState.key && (transferPlanState.preview || transferPlanState.loading)) {
      renderTransferPlanSummary(transferPlanState);
      return;
    }
    transferPlanState.key = key;
    transferPlanState.preview = null;
    const requestId = ++transferPlanState.requestId;
    transferPlanState.loading = true;
    transferPlanState.error = '';
    try {
      // Explicit user mappings must be re-evaluated by the same server owner, so
      // the preview request carries them once any exist (POST); otherwise the
      // plain GET covers the automatic plan.
      const mappings = transferPlanMappings(draft);
      const advanced = draft.advancedLabelConfig || [];
      const usePost = Boolean(mappings.length || advanced.length || draft.config?.pretrained === false);
      const query = new URLSearchParams({
        model,
        train_labels: (draft.newLabelCodes || []).join(','),
        base_version_id: String(draft.baseVersionId || ''),
        transfer_strategy: String(draft.config?.transfer_strategy || 'auto'),
      });
      const endpoint = `/api/v62/projects/${encodeURIComponent(pid)}/algorithms/${encodeURIComponent(aid)}/transfer-plan`;
      const response = await withRequestDeadline(signal => window.fetch(
        usePost ? endpoint : `${endpoint}?${query}`,
        usePost
          ? {
            method: 'POST',
            headers: {Accept: 'application/json', 'Content-Type': 'application/json'},
            body: JSON.stringify({
              model,
              train_labels: draft.newLabelCodes || [],
              base_version_id: String(draft.baseVersionId || ''),
              transfer_strategy: String(draft.config?.transfer_strategy || 'auto'),
              // The create request's other initialization inputs travel with the
              // preview so one server owner resolves both paths identically.
              advanced_label_config: advanced,
              pretrained: draft.config?.pretrained !== false,
              base_label_mapping: mappings,
            }),
            signal,
          }
          : {headers: {Accept: 'application/json'}, signal},
      ), {timeoutMs: 12000, label: '模型初始化预览'});
      if (requestId !== transferPlanState.requestId) return;
      if (!response.ok) throw new Error(`模型初始化预览失败（HTTP ${response.status}）`);
      const body = await response.json();
      if (requestId !== transferPlanState.requestId
          || key !== transferPlanKey((getState?.() || {}).trainingDraft)) return;
      const nextPreview = body?.preview || null;
      // A different source checkpoint invalidates the user's manual rows: the
      // same class id may mean something else on another model, so those choices
      // must be confirmed again instead of being silently applied.
      const sourceKey = nextPreview
        ? `${nextPreview.source?.asset_id || ''}|${nextPreview.source?.base_version_id || ''}|${nextPreview.source?.nc ?? ''}`
        : '';
      const previousSourceKey = transferPlanState.sourceKey || '';
      if (previousSourceKey && sourceKey && previousSourceKey !== sourceKey
          && transferPlanMappings(draft).length) {
        try {
          trainingDraftRuntime?.update?.({config: {base_label_mapping: []}});
          transferPlanState.sourceChanged = true;
        } catch (mappingError) {
          console.warn('training transfer mapping reset failed', mappingError);
        }
      }
      transferPlanState.sourceKey = sourceKey;
      transferPlanState.strategy = transferPlanStrategy(draft);
      transferPlanState.preview = nextPreview;
    } catch (error) {
      if (requestId !== transferPlanState.requestId) return;
      transferPlanState.preview = null;
      transferPlanState.error = String(error?.message || error);
      console.warn('training transfer plan preview unavailable', error);
    } finally {
      if (requestId === transferPlanState.requestId) {
        transferPlanState.loading = false;
        renderTransferPlanSummary(transferPlanState);
      }
    }
  }
  function pendingOutcome(algorithmId = currentDraftAlgorithmId()) {
    const pid=String(projectId?.()||'');
    const aid=String(algorithmId||'').trim();
    const memoryKey=`${pid}:${aid}`;
    if(!aid){
      for(const [key,value] of uncertainSubmissions){
        if(key.startsWith(`${pid}:`)&&value?.taskId)return value;
      }
      try{
        const prefix=receiptKey(pid)+':';
        for(let index=0;index<Number(window.sessionStorage?.length||0);index++){
          const key=String(window.sessionStorage?.key(index)||'');
          if(!key.startsWith(prefix))continue;
          const saved=JSON.parse(window.sessionStorage?.getItem(key)||'null');
          if(saved?.projectId===pid&&isCanonicalTrainingTaskId(saved.taskId)&&typeof saved.algorithmId==='string'){
            uncertainSubmissions.set(`${pid}:${saved.algorithmId}`,saved);
            uncertainSubmissions.set(`${pid}:`,saved);
            return saved;
          }
        }
      }catch(error){console.warn('training creation receipts unavailable',error);}
    }
    if(!uncertainSubmissions.has(memoryKey)){
      let receipt=null;
      try{
        for(const storageKey of [receiptKey(pid,aid), receiptKey(pid)]){
          const saved=JSON.parse(window.sessionStorage?.getItem(storageKey)||'null');
          if(saved?.projectId===pid && isCanonicalTrainingTaskId(saved.taskId)
              && typeof saved.algorithmId==='string' && (!aid || saved.algorithmId===aid)){
            receipt=saved;break;
          }
        }
      }catch(error){console.warn('training creation receipt unavailable',error);}
      uncertainSubmissions.set(memoryKey,receipt);
    }
    return uncertainSubmissions.get(memoryKey);
  }
  function rememberPending(project,algorithmId,taskId) {
    const pid=String(project),aid=String(algorithmId||''),receipt={projectId:pid,algorithmId:aid,taskId};
    uncertainSubmissions.set(`${pid}:${aid}`,receipt);
    try{window.sessionStorage?.setItem(receiptKey(pid,aid),JSON.stringify(receipt));}
    catch(error){console.warn('training creation receipt could not be saved',error);}
  }
  function clearPending(project, algorithmId = '') {
    const pid=String(project),aid=String(algorithmId||'');
    uncertainSubmissions.set(`${pid}:${aid}`,null);
    try{
      window.sessionStorage?.removeItem(receiptKey(pid,aid));
      if(aid){
        const legacy=JSON.parse(window.sessionStorage?.getItem(receiptKey(pid))||'null');
        if(legacy?.algorithmId===aid)window.sessionStorage?.removeItem(receiptKey(pid));
      }else{
        window.sessionStorage?.removeItem(receiptKey(pid));
      }
    }
    catch(error){console.warn('training creation receipt could not be cleared',error);}
  }
  const createdTaskIds = new Set();
  let submittedProjectId = '';
  let submittedAlgorithmId = '';
  let admissionOperation = null;
  function admissionSignature() {
    return JSON.stringify([(getState?.()||{}).trainingDraft||trainingDraftRuntime.current?.()||{},
      document.getElementById?.('tr429Target')?.value||'',document.getElementById?.('tr429Alg')?.value||'']);
  }
  function admissionIsCurrent(operation=admissionOperation) {
    return !!operation&&!destroyed&&String(projectId?.()||'')===operation.projectId
      &&document.querySelector?.('.train429-create')===operation.root&&operation.root?.isConnected!==false
      &&String(document.getElementById?.('tr429TaskId')?.value||'')===operation.taskId
      &&admissionSignature()===operation.signature&&ownsSubmissionModal();
  }
  function cancelStaleCheck() {
    if(admissionOperation&&lastStage!=='posting'&&!admissionIsCurrent())admissionOperation.controller.abort();
  }


  function ownsSubmissionModal() {
    if (destroyed || (submittedProjectId && String(projectId?.()||'')!==String(submittedProjectId))) return false;
    const currentRoot = document.querySelector?.('.train429-create');
    if (submissionRoot) {
      if (submissionRoot.isConnected === false || currentRoot !== submissionRoot) return false;
      const owner = submissionRoot.closest?.('[role=dialog],.modal');
      if (owner) {
        const layers = [...(document.querySelectorAll?.('.v424-modal-layer') || [])];
        const top = layers.at(-1) || document.getElementById?.('modal');
        if (top !== owner || owner.classList?.contains('hidden')) return false;
      }
      return true;
    }
    return !!submissionButton && document.querySelector?.('.train429-create .train428-footer .btn.primary') === submissionButton;
  }

  function notifyUser(message) {
    try { notify?.(message); }
    catch(error) { console.error('training notification failed',error); }
  }

  function readJsonWithSignal(response, signal) {
    return new Promise((resolve,reject)=>{
      let settled=false;
      const finish=(callback,value)=>{
        if(settled)return;settled=true;signal?.removeEventListener?.('abort',onAbort);callback(value);
      };
      const onAbort=()=>finish(reject,Object.assign(new Error('请求已取消'),{name:'AbortError'}));
      if(signal?.aborted)return onAbort();
      signal?.addEventListener?.('abort',onAbort,{once:true});
      response.json().then(value=>finish(resolve,value),error=>finish(reject,error));
    });
  }
  function closeCreatedModal() {
    try {
      if (!ownsSubmissionModal() || (admissionOperation&&!admissionIsCurrent())) return;
      closeModal?.();
    }
    catch(error) { console.error('training modal close failed',error); }
  }

  function refreshCreatedLists(pid, taskId = '') {
    Promise.resolve().then(() => {
      if (destroyed || String(projectId?.() || '') !== String(pid)) return;
      return reloadRelated?.();
    }).then(() => {
      if (!destroyed && String(projectId?.() || '') === String(pid)) renderAlgorithms?.();
    }).catch(refreshError => {
      console.warn?.('training task created but list refresh failed', refreshError);
      const activeForm = document.querySelector?.('.train429-create');
      if (!destroyed && String(projectId?.() || '') === String(pid)
          && (!activeForm || (activeForm === submissionRoot
            && String(document.getElementById?.('tr429TaskId')?.value || '') === String(taskId)))) {
        notifyUser('训练任务已创建；列表刷新失败，请稍后手动刷新查看');
      }
    });
  }
  const SUBMIT_STAGE_TEXT = Object.freeze({
    idle: '开始训练',
    'sync-draft': '正在检查训练条件…',
    'checking-materials': '正在检查训练条件…',
    'validate-version': '正在核验算法版本…',
    'resolve-algorithm': '正在核验算法主数据…',
    'resolve-target': '正在核验训练资源…',
    'resolve-engine': '正在核验训练引擎…',
    'validate-device': '正在核验训练设备…',
    'build-payload': '正在整理训练素材与参数…',
    posting: '正在创建训练任务…',
    created: '训练任务已创建',
  });

  function submitButton() {
    if (submitting && !ownsSubmissionModal()) return null;
    if (typeof document === 'undefined') return null;
    const primary = document.querySelector?.('.train429-create .train428-footer .btn.primary');
    if (primary) return primary;
    const buttons = [...(document.querySelectorAll?.('.train429-create button') || [])];
    return buttons.find(button => /开始训练|正在.*训练|持久任务|训练任务已创建/.test(String(button.textContent || ''))) || null;
  }

  function renderPendingActions(panel) {
    let pending=null;
    try{pending=pendingOutcome();}catch(_){return;}
    if(!pending || !panel)return;
    if(!panel.querySelector?.('[data-training-query-result]')){
      const query=document.createElement('button');query.type='button';query.className='btn';query.dataset.trainingQueryResult='1';query.textContent='查询任务状态';
      query.addEventListener('click',()=>{void verifyPendingTask();});panel.append(query);
    }
    if(!panel.querySelector?.('[data-training-view-tasks]')){
      const view=document.createElement('button');view.type='button';view.className='btn';view.dataset.trainingViewTasks='1';view.textContent='查看训练任务列表';
      view.addEventListener('click',()=>{
        if(!ownsSubmissionModal() || typeof window.setPage!=='function')return;
        try{closeModal?.();window.setPage('训练任务');}
        catch(error){console.error('training task navigation failed',error);notifyUser('任务列表打开失败，请从导航重新进入');}
      });panel.append(view);
    }
  }

  function renderSubmitFeedback(stage, options = {}) {
    const root = stage !== 'idle' && !ownsSubmissionModal() ? null : document.querySelector?.('.train429-create');
    const panel = root?.querySelector?.('[data-training-submit-feedback]');
    if (stage === 'idle') {
      if (panel) {
        panel.hidden = true;
        panel.removeAttribute?.('data-tone');
      }
      root?.classList?.remove?.('training-submit-active', 'training-submit-complete', 'training-submit-failed');
      return null;
    }
    const presentation = trainingSubmitPresentation(stage, options);
    lastPresentation = presentation;
    if (!panel) return presentation;
    if(presentation.tone==='uncertain')renderPendingActions(panel);
    panel.hidden = false;
    panel.dataset.tone = presentation.tone;
    panel.setAttribute?.('aria-busy', presentation.tone === 'working' ? 'true' : 'false');
    const title = panel.querySelector?.('[data-training-submit-title]');
    const detail = panel.querySelector?.('[data-training-submit-detail]');
    if (title) title.textContent = presentation.title;
    if (detail) detail.textContent = presentation.detail;
    [...(panel.querySelectorAll?.('[data-training-submit-step]') || [])].forEach((item, index) => {
      const status = index < presentation.completedSteps ? 'done' : presentation.tone==='working' && index === presentation.activeStep ? 'active' : 'pending';
      item.dataset.status = status;
      item.setAttribute?.('aria-current', status === 'active' ? 'step' : 'false');
    });
    root?.classList?.toggle?.('training-submit-active', presentation.tone === 'working');
    root?.classList?.toggle?.('training-submit-complete', presentation.tone === 'success');
    root?.classList?.toggle?.('training-submit-failed', ['error', 'uncertain'].includes(presentation.tone));
    return presentation;
  }

  function setSubmitStage(stage, options = {}) {
    lastStage = String(stage || 'idle');
    renderSubmitFeedback(lastStage, options);
    const button = submitButton();
    if (!button) return lastStage;
    if (!button.dataset.trainingSubmitIdleText) {
      button.dataset.trainingSubmitIdleText = String(button.textContent || '开始训练');
    }
    button.dataset.trainingSubmitStage = lastStage;
    button.textContent = submitting
      ? (lastStage==='verifying'?'正在确认创建结果…':lastStage==='posting'?'正在创建训练任务…':lastStage==='created'?'训练任务已创建':'正在检查训练条件…')
      : button.dataset.trainingSubmitIdleText;
    if (typeof button.setAttribute === 'function') button.setAttribute('aria-busy', submitting ? 'true' : 'false');
    return lastStage;
  }

  function updateReadiness({checked=false,reset=false,compatibilityOverride=undefined}={}) {
    cancelStaleCheck();
    const currentRoot = document.querySelector?.('.train429-create') || null;
    if (!submitting && currentRoot && currentRoot !== submissionRoot) {
      if(pendingOutcome()){
        const pending=pendingOutcome();
        submissionRoot=currentRoot;
        submissionButton=currentRoot.querySelector?.('.train428-footer .btn.primary')||null;
        submittedProjectId=pending.projectId;submittedAlgorithmId=pending.algorithmId;
        lastStage='failed';
        renderSubmitFeedback('failed',{taskId:pending.taskId,outcomeUncertain:true,error:'前一次创建请求尚未确认，请先查询原任务'});
      }else{
        lastStage = 'idle';lastError = '';lastPresentation = null;
      }
    }
    const state = getState?.() || {};
    const draft = state.trainingDraft || trainingDraftRuntime.current?.() || trainingDraftRuntime.sync();
    const base = trainingDraftRuntime.base?.() || state.trainingDraftBase || {};
    const benchmarkStatus = String(state.trainingBenchmarkReuse?.algorithm_id || '') === String(draft?.algorithmId || '')
      ? state.trainingBenchmarkReuse
      : null;
    const compatibility = compatibilityOverride===undefined
      ? materialSummaryRuntime?.compatibilityFor?.(draft) : compatibilityOverride;
    const selectedTargetId = document.getElementById?.('tr429Target')?.value || '';
    const selectedTarget = (state.targets || []).find(row => String(row?.id || '') === String(selectedTargetId));
    const asset = (state.algorithms || []).find(row=>String(row?.id||'')===String(draft?.algorithmId||''));
    const externalReadiness = asset ? window.ExternalAlgorithmPlatformRuntime?.trainingReadiness?.(asset.id) : null;
    const additional=[];
    const add=(code,error,transient=false)=>additional.push({code,message:String(error?.message||error),transient});
    const resourceLoad=currentRoot?.dataset?.workbenchMounted==='true'&&String(state.trainingCreationLoading?.projectId||'')===String(projectId?.()||'')?state.trainingCreationLoading?.resources:null;
    // A background revalidation may be loading/failed while the previously
    // loaded target is still usable. Only the absence of a usable selected
    // target should stop a training creation.
    const selectedTargetUsable=Boolean(selectedTarget&&String(selectedTarget.status||'').toLowerCase()==='ready'&&
      Array.isArray(selectedTarget.algorithms)&&selectedTarget.algorithms.length);
    if(draft?.algorithmId&&!asset)add('algorithm-unavailable','当前算法身份不存在，请刷新算法列表');
    if(!projectId?.())add('project-unavailable','当前项目不可用，请重新选择项目');
    if(!selectedTargetUsable){
      const loading=resourceLoad?.status==='loading';
      add(loading?'resource-loading':'resource-unavailable',
        loading?'训练资源正在读取，完成后自动恢复':
          (resourceLoad?.status==='error'&&resourceLoad?.error)||trainingResourceUnavailableReason(state.targets||[]),
        loading);
    }
    if(selectedTarget){
      const engineKey=document.getElementById?.('tr429Alg')?.value||'';
      const engine=(selectedTarget.algorithms||[]).find(row=>String(row.key)===String(engineKey))||(selectedTarget.algorithms||[])[0];
      if(!engine)add('engine-unavailable','当前资源没有可用训练引擎');
      try{validateTrainingDevice(draft,state.trainingDevicesV3?.options||[],selectedTarget)}catch(error){add('device-unavailable',error)}
      if(engine)try{buildTrainingEngineParameters({draft,target:selectedTarget,algorithm:engine})}catch(error){
        add('training-config',error);
      }
    }
    if(draft?.benchmarkReuseEnabled&&!benchmarkStatus?.loading){
      try{benchmarkReuseContext({asset,draft,base,benchmark:benchmarkStatus});if((draft.testMaterialIds||[]).length||draft.testSelectionRef)add('fixed-test-conflict','复用固定Test基准时不能同时选择独立Test素材')}
      catch(error){add('fixed-test-benchmark',error)}
    }
    if(draft?.splitMode==='independent_test_set'&&!draft?.benchmarkReuseEnabled&&!(draft.testMaterialIds||[]).length&&!draft.testSelectionRef)add('independent-test-insufficient','独立Test素材不足，请补充后重新预检');
    if(serverRejection?.root!==currentRoot||serverRejection?.signature!==admissionSignature())serverRejection=null;
    if(serverRejection)add(serverRejection.code,serverRejection.message);
    const blockers=collectTrainingAdmissionBlockers({draft,base,target:selectedTarget,benchmarkStatus,compatibility,submitting,externalReadiness,additional});
    if(pendingOutcome()){
      blockers.unshift({code:'outcome-uncertain',message:'创建结果尚未确认，请先查询原任务，不能盲目重试',transient:true,count:null});
    }
    const readiness={ready:!blockers.length,reason:blockers[0]?.code||'',blockers,
      checking:blockers.some(row=>row.transient),signature:JSON.stringify([draft,blockers])};
    materialSummaryRuntime?.updateAdmissionDiagnosis?.({root:currentRoot,
      taskId:String(document.getElementById?.('tr429TaskId')?.value||''),projectId:String(projectId?.()||''),
      draft,algorithmName:asset?.name||'',readiness,checked,reset,signature:admissionSignature()});
    let supplementContext = null;
    try {
      supplementContext = supplementCandidateContext({asset, draft, base});
    } catch (_) {
      supplementContext = null;
    }
    renderSupplementCandidateSummary(supplementContext);
    try { scheduleTransferPlanRefresh(); }
    catch (error) { console.warn('training transfer plan preview schedule failed', error); }
    const button = submitButton();
    if (button) {
      button.disabled = submitting || Boolean(pendingOutcome()) || !selectedTargetUsable;
      button.setAttribute?.('aria-busy',submitting?'true':'false');
      button.dataset.trainingSubmitOwner = 'TrainingSubmitRuntime';
      button.dataset.trainingSubmitReason = readiness.reason;
      if (!submitting && lastStage === 'created') setSubmitStage('created');
      else if (!submitting && lastStage === 'failed') button.textContent=pendingOutcome()?.taskId?'结果待确认':'重新检查';
      else if (!submitting && lastStage === 'blocked') button.textContent=button.dataset.trainingSubmitIdleText||'开始训练';
      else if (!submitting) setSubmitStage('idle');
    }
    return readiness;
  }

  function restoreSubmissionUI() {
    let readinessRestored=false;
    try { updateReadiness(); readinessRestored=true; }
    catch (error) {
      console.error('training readiness recovery failed', error);
      try { notifyUser(`训练创建状态恢复失败：${String(error?.message || error)}`); }
      catch (notifyError) { console.error('training readiness recovery notice failed', notifyError); }
    }
    if (!ownsSubmissionModal()) return;
    const button=submissionButton;
    let pendingTask='';
    try{pendingTask=String(pendingOutcome()?.taskId||'');}catch(_){pendingTask='';}
    if(button){
      if(!readinessRestored)button.disabled=Boolean(pendingTask);
      button.setAttribute?.('aria-busy','false');
      button.classList?.remove?.('loading');
      button.textContent=pendingTask?'结果待确认':lastStage==='created'?(button.dataset.trainingSubmitIdleText||'开始训练'):lastStage==='failed'?'重新检查':button.dataset.trainingSubmitIdleText||'开始训练';
    }
    submissionRoot?.classList?.remove?.('training-submit-active');
    submissionRoot?.classList?.toggle?.('training-submit-failed',lastStage==='failed');
    const panel=submissionRoot?.querySelector?.('[data-training-submit-feedback]');
    panel?.setAttribute?.('aria-busy','false');
    if(panel && lastStage==='idle')panel.hidden=true;
    if(panel && lastStage==='failed'){
      panel.hidden=false;panel.dataset.tone=pendingTask?'uncertain':'error';
      const title=panel.querySelector?.('[data-training-submit-title]');
      const detail=panel.querySelector?.('[data-training-submit-detail]');
      if(title)title.textContent=pendingTask?'创建结果暂未确认':'训练任务创建失败';
      if(detail)detail.textContent=['error','uncertain'].includes(lastPresentation?.tone)?lastPresentation.detail:lastError;
      panel.querySelectorAll?.('[data-training-submit-step]').forEach(item=>{if(item.dataset.status==='active')item.dataset.status='pending';});
      renderPendingActions(panel);
    }
  }

  async function resolveTrainingCreateRecovery(pid, aid, taskId) {
    const query = `algorithm_id=${encodeURIComponent(aid)}`;
    return withRequestDeadline(async signal => {
      const response = await window.fetch(
        `/api/v62/projects/${encodeURIComponent(pid)}/training-create-recovery/${encodeURIComponent(taskId)}?${query}`,
        {headers: {Accept: 'application/json'}, signal},
      );
      if (!response.ok) {
        const text = await response.text().catch(() => '');
        throw Object.assign(new Error(`训练创建结果核验失败（HTTP ${response.status}）${text ? `：${text.slice(0, 500)}` : ''}`), {
          code: `HTTP_${response.status}`, httpStatus: response.status,
        });
      }
      return readJsonWithSignal(response, signal);
    }, {label: '训练创建结果核验'});
  }

  async function releaseTrainingCreateIdentity(pid, aid, taskId) {
    const query = `algorithm_id=${encodeURIComponent(aid)}`;
    return withRequestDeadline(async signal => {
      const response = await window.fetch(
        `/api/v62/projects/${encodeURIComponent(pid)}/training-create-recovery/${encodeURIComponent(taskId)}/release?${query}`,
        {method: 'POST', headers: {Accept: 'application/json'}, signal},
      );
      if (!response.ok) {
        const text = await response.text().catch(() => '');
        throw Object.assign(new Error(`训练创建身份退役失败（HTTP ${response.status}）${text ? `：${text.slice(0, 500)}` : ''}`), {
          code: `HTTP_${response.status}`, httpStatus: response.status,
        });
      }
      return readJsonWithSignal(response, signal);
    }, {label: '训练创建身份退役'});
  }

  async function verifyPendingTask() {
    if(submitting || !pendingOutcome()?.taskId || !ownsSubmissionModal())return null;
    const pending=pendingOutcome();
    const taskId=pending.taskId,pid=pending.projectId,aid=pending.algorithmId;
    submitting=true;
    try{
      setSubmitStage('verifying');
      const recovery=await resolveTrainingCreateRecovery(pid,aid,taskId);
      const state=String(recovery?.state||'unknown');
      if(state==='created'){
        const task=validateTrainingCreatedResponse({ok:true,task:recovery.task||recovery},taskId,{
          projectId:pid,algorithmId:aid,persistedLookup:true,
        });
        const sameTaskForm=ownsSubmissionModal()&&String(document.getElementById?.('tr429TaskId')?.value||'')===taskId;
        createdTaskIds.add(taskId);clearPending(pid,aid);lastStage=sameTaskForm?'created':'idle';
        if(String(projectId?.()||'')===String(pid))trainingTaskRuntime?.acceptCreatedTask?.(task,{recoveredAfterNetworkError:true});
        if(sameTaskForm)closeCreatedModal();
        refreshCreatedLists(pid,taskId);
        if(sameTaskForm)notifyUser(`已确认训练任务创建 · ${taskId} · 当前状态 ${task.status}`);
        return task;
      }
      if(state==='deleted'){
        clearPending(pid,aid);
        const input=document.getElementById?.('tr429TaskId');
        if(input&&String(input.value||'')===taskId)input.value=createCanonicalTrainingTaskId();
        const message=String(recovery?.message||'原训练任务已删除，可以重新创建训练任务；请使用新的任务 ID');
        lastStage='failed';lastError=message;lastPresentation=trainingSubmitPresentation('failed',{
          error:message,failedAt:'recovery',outcomeUncertain:false,taskId,
        });
        if(ownsSubmissionModal()){setSubmitStage('failed',{error:message,failedAt:'recovery',outcomeUncertain:false,taskId});notifyUser(message)}
        return recovery;
      }
      if(state==='not_created'){
        const released=await releaseTrainingCreateIdentity(pid,aid,taskId);
        if(released?.can_clear_pending===true&&['released','deleted','not_created'].includes(String(released.state))){
          clearPending(pid,aid);
          const input=document.getElementById?.('tr429TaskId');
          if(input&&String(input.value||'')===taskId)input.value=createCanonicalTrainingTaskId();
          const message=String(released.message||'原创建身份已退役，可以重新创建训练任务；请使用新的任务 ID');
          lastStage='failed';lastError=message;lastPresentation=trainingSubmitPresentation('failed',{
            error:message,failedAt:'recovery',outcomeUncertain:false,taskId,
          });
          if(ownsSubmissionModal()){setSubmitStage('failed',{error:message,failedAt:'recovery',outcomeUncertain:false,taskId});notifyUser(message)}
          return released;
        }
        const message=String(released?.message||'原创建身份仍在核验，暂不能解除保护');
        lastStage='failed';lastError=message;lastPresentation=trainingSubmitPresentation('failed',{
          error:message,failedAt:'recovery',outcomeUncertain:true,taskId,
        });
        if(ownsSubmissionModal()){setSubmitStage('failed',{error:message,failedAt:'recovery',outcomeUncertain:true,taskId});notifyUser(message)}
        return released;
      }
      const message=String(recovery?.message||'训练创建仍在受理中，请稍后再次核验原任务');
      lastStage='failed';lastError=message;lastPresentation=trainingSubmitPresentation('failed',{
        error:message,failedAt:'recovery',outcomeUncertain:true,taskId,
      });
      if(ownsSubmissionModal()){setSubmitStage('failed',{error:message,failedAt:'recovery',outcomeUncertain:true,taskId});notifyUser(message)}
      return recovery;
    }catch(error){
      console.warn('training task status query failed',error);
      if(createdTaskIds.has(taskId)){
        const sameTaskForm=ownsSubmissionModal()&&String(document.getElementById?.('tr429TaskId')?.value||'')===taskId;
        lastStage=sameTaskForm?'created':'idle';if(sameTaskForm)closeCreatedModal();refreshCreatedLists(pid,taskId);
        return {task_id:taskId};
      }
      const sameTaskForm=ownsSubmissionModal()&&String(document.getElementById?.('tr429TaskId')?.value||'')===taskId;
      if(!sameTaskForm){lastStage='idle';lastError='';return null;}
      lastStage='failed';lastError=String(error?.message||error);
      lastPresentation=trainingSubmitPresentation('failed',{error:lastError,failedAt:'posting',outcomeUncertain:true,taskId});
      if(ownsSubmissionModal())notifyUser(lastError);
      return null;
    }finally{submitting=false;restoreSubmissionUI();}
  }

  const submit = async function () {
    if (destroyed) throw new Error('训练提交模块已销毁');
    if (submitting) {
      notifyUser('训练任务正在创建，请勿重复提交');
      return null;
    }
    const plannedId = String(document.getElementById?.('tr429TaskId')?.value || '').trim();
    if (createdTaskIds.has(plannedId)) {
      notifyUser(`训练任务已创建，请在任务列表查看 ${plannedId}`);
      return null;
    }
    try {
      if (pendingOutcome()) {
        notifyUser(`创建结果尚未确认，请先在任务列表查询 ${pendingOutcome()?.taskId}，不要重复创建`);
        return null;
      }
    } catch (error) {
      lastStage='failed';
      lastError=String(error?.message || error || '训练创建状态读取失败');
      try {
        setSubmitStage('failed',{error:lastError,failedAt:'initial-state',taskId:plannedId});
      } catch (_) {}
      notifyUser(lastError);
      return null;
    }
    const workbench=document.querySelector?.('.train429-create');
    if(workbench?.dataset?.workbenchMounted==='true'&&workbench.dataset.trainingStep!=='3'){
      window.setTrainingWorkbenchStep?.(3);notifyUser('请在确认创建步骤核对本次配置后，再点击开始训练');return null;
    }
    submittedProjectId=String(projectId?.()||'');
    submissionRoot = document.querySelector?.('.train429-create') || null;
    submissionButton = document.querySelector?.('.train429-create .train428-footer .btn.primary') || null;
    submitting = true;
    lastError = '';
    lastPresentation = null;
    serverRejection = null;
    let submittedTaskId = '';
    let responseReceived = false;
    let responseStatus = 0;
    let rejectionBodyDecoded = false;
    let creationAccepted = false;
    try {
      const currentTarget=()=>{
        const state=getState?.()||{},id=String(document.getElementById?.('tr429Target')?.value||'');
        return (state.targets||[]).find(row=>String(row?.id||'')===id&&String(row?.status||'').toLowerCase()==='ready'
          &&Array.isArray(row.algorithms)&&row.algorithms.length);
      };
      if(submissionRoot?.dataset?.workbenchMounted==='true'&&!currentTarget()){
        // An initially empty hidden selector is not proof that the GPU/Agent
        // disappeared. Join the canonical resource GET (or retry one failed
        // read) before determining whether the real environment is unusable.
        setSubmitStage('sync-draft');
        const ownerRoot=submissionRoot,ownerTask=plannedId;
        const hydrator=window.TrainingCreateHydrationRuntime;
        try{
          if(hydrator?.hydrateOptions)await hydrator.hydrateOptions({force:true,requireTrainable:true});
        }catch(error){
          if(ownsSubmissionModal()){
            notifyUser(`训练资源读取失败：${String(error?.message||error)}；请检查资源连接后重试`);
            window.focusTrainingWorkbenchField?.('resource');
          }
          return null;
        }
        if(!ownsSubmissionModal()||submissionRoot!==ownerRoot
          ||String(document.getElementById?.('tr429TaskId')?.value||'')!==ownerTask)return null;
        window.applyTrainingCreationResources?.();
        if(!currentTarget()){
          const state=getState?.()||{},reason=state.trainingCreationLoading?.resources?.error
            ||trainingResourceUnavailableReason(state.targets);
          notifyUser(reason);
          window.focusTrainingWorkbenchField?.('resource');
          return null;
        }
      }
      setSubmitStage('sync-draft');
      updateReadiness({reset:true});
      setSubmitStage('sync-draft');
      const state = getState?.() || {};
      const draft = trainingDraftRuntime.sync();
      if (!draft) throw new Error('训练草稿尚未就绪，请关闭训练窗口后重新打开。');
      if(admissionMode==='background'&&!submissionRoot?.querySelector?.('#tr429BackgroundScopeConfirm')?.checked){
        setSubmitStage('blocked');
        notifyUser('请先核对本次训练素材及标签范围，并勾选“全部确认本次训练素材均可用于本算法训练”。');
        return null;
      }
      const operation={root:submissionRoot,taskId:plannedId,projectId:String(projectId?.()||''),signature:admissionSignature(),controller:new AbortController()};
      admissionOperation=operation;
      const showBlockers=(readiness,{compatibilityOverride=undefined}={})=>{
        const blockers=readiness.blockers.filter(row=>!row.transient);
        if(!blockers.length)return false;
        setSubmitStage('blocked');updateReadiness({checked:true,compatibilityOverride});
        if(!materialSummaryRuntime?.openAdmissionDiagnosis?.())notifyUser(blockers.map(row=>row.message).join('；'));
        return true;
      };
      const localAdmission=updateReadiness();
      if(draft.benchmarkReuseEnabled&&localAdmission.blockers.some(row=>['fixed-test-benchmark','benchmark-error'].includes(row.code))){
        showBlockers(localAdmission);return null;
      }
      if(draft.benchmarkReuseEnabled&&localAdmission.blockers.some(row=>row.code==='benchmark-loading'))throw new Error('固定Test基准仍在读取，检查尚未完成，请稍后重新检查');
      setSubmitStage('checking-materials');
      let checkedCompatibility;
      if(admissionMode==='background'){
        // The TRAINING_PREPARE child is the sole authoritative admission
        // checkpoint. Do not block the POST on large GT scans or a negative
        // preview; any missing review/GT fails the queued parent closed.
        const immediate=updateReadiness({compatibilityOverride:null});
        if(showBlockers(immediate,{compatibilityOverride:null}))return null;
        const pending=immediate.blockers.filter(row=>row.transient&&row.code!=='submitting');
        if(pending.length)throw new Error(pending.map(row=>row.message).join('；'));
      }else{
      if(materialSummaryRuntime?.refreshCompatibility){
        checkedCompatibility=await materialSummaryRuntime.refreshCompatibility({force:true,signal:operation.controller.signal});
        if(!admissionIsCurrent(operation))throw Object.assign(new Error('训练配置或窗口已变化，本次检查已取消'),{name:'AbortError'});
        if(!checkedCompatibility){const truth=materialSummaryRuntime.compatibilityFor?.(draft);throw new Error(truth?.error||'训练准入检查未完成，请重新检查');}
        if(checkedCompatibility.compatible===false&&!checkedCompatibility.skipped&&!Number(checkedCompatibility.issue_count||0))throw new Error('训练准入检查未完成：未获得明确通过结果，请重新检查');
      }
      // Only a missing task-level absence receipt may be addressed by the
      // final sample confirmation. Genuine GT, duplicate and leakage issues
      // must reach the existing diagnosis before any confirmation dialog.
      const issueCounts=checkedCompatibility?.issue_counts||{};
      const hardIssue=Number(checkedCompatibility?.issue_count||0)>0&&(
        !Object.keys(issueCounts).length||Object.entries(issueCounts).some(
          ([code,count])=>Number(count)>0&&!['partial_review_scope','missing_annotation'].includes(code)));
      if(hardIssue){
        if(showBlockers(updateReadiness({compatibilityOverride:{...checkedCompatibility,ready:true}})))return null;
        throw new Error('训练素材存在不能通过样本确认解决的问题，请先修复正式 GT');
      }
      setSubmitStage('checking-negatives');
      let negativeReceiptIssued=false;
      if(materialSummaryRuntime?.confirmPendingNegatives){
        const signature=admissionSignature();
        // No admission operation owns a nested confirmation layer. Capture again after it closes.
        admissionOperation=null;
        const valid=()=>ownsSubmissionModal()&&admissionSignature()===signature;
        const confirmation=await materialSummaryRuntime.confirmPendingNegatives({draft,root:submissionRoot,isCurrent:valid});
        if(!(confirmation===true||confirmation?.accepted===true)||!valid())return null;
        negativeReceiptIssued=confirmation?.receiptIssued===true;
        admissionOperation=operation;
      }
      // A newly issued task-local receipt can resolve a partial-review-scope
      // blocker. A preview with pending GT review does not issue a receipt;
      // keep the verified blockers rather than repeating an identical request.
      if(negativeReceiptIssued&&Number(checkedCompatibility?.issue_count||0)>0&&materialSummaryRuntime?.refreshCompatibility){
        setSubmitStage('checking-materials');
        checkedCompatibility=await materialSummaryRuntime.refreshCompatibility({force:true,signal:operation.controller.signal});
        if(!admissionIsCurrent(operation))throw Object.assign(new Error('训练配置或窗口已变化，本次检查已取消'),{name:'AbortError'});
        if(!checkedCompatibility)throw new Error('样本确认后的训练准入复检未完成，请重试');
      }
      // Use the fresh, signature-checked response for this submission. Other
      // background decorators may briefly expose a loading compatibility
      // snapshot; they must not invalidate an already verified admission.
      const admission=updateReadiness({compatibilityOverride:checkedCompatibility
        ? {...checkedCompatibility,ready:true} : undefined});
      if(showBlockers(admission))return null;
      if(admission.blockers.some(row=>row.transient&&row.code!=='submitting'))throw new Error('训练条件检查尚未完成，请等待基础配置就绪后重新检查');
      }


      setSubmitStage('validate-version');
      const base = trainingDraftRuntime.base?.() || state.trainingDraftBase || {};
      if (base.blocked) {
        throw new Error('该算法已有版本，但没有成功且可继续训练的版本；平台不会回退母算法。');
      }

      setSubmitStage('resolve-algorithm');
      const asset = (state.algorithms || []).find(row => String(row?.id || '') === String(draft.algorithmId || ''));
      if (!asset) throw new Error('当前训练算法不存在，请刷新算法列表后重试');
      const externalReadiness = window.ExternalAlgorithmPlatformRuntime?.trainingReadiness?.(asset.id);
      if (externalReadiness?.ready === false) {
        throw new Error(externalReadiness.message || '当前畅联云算法主数据未就绪，请重新同步后再训练');
      }
      const benchmarkContext = benchmarkReuseContext({asset, draft, base, benchmark: state.trainingBenchmarkReuse});

      setSubmitStage('resolve-target');
      const targetId = document.getElementById('tr429Target')?.value || '';
      const target = (state.targets || []).find(row => String(row?.id || '') === String(targetId));
      if (!target) throw new Error('训练资源不可用，请重新打开训练窗口');

      setSubmitStage('resolve-engine');
      const algorithmKey = document.getElementById('tr429Alg')?.value || '';
      const algorithm = (target.algorithms || []).find(row => String(row?.key || '') === String(algorithmKey))
        || (target.algorithms || [])[0];
      if (!algorithm) throw new Error('训练算法不可用，请重新选择训练资源');

      setSubmitStage('validate-device');
      validateTrainingDevice(draft, state.trainingDevicesV3?.options || [], target);
      setSubmitStage('build-payload');
      const payload = buildTrainingStartPayload({draft, target, algorithm, trainingDraftToRequest});
      if(admissionMode==='background'){
        payload.admission_mode='background';
        payload.review_all_training_backgrounds=true;
      }
      if (benchmarkContext) {
        if ((draft.testMaterialIds || []).length || draft.testSelectionRef) throw new Error('复用固定评测基准时不能同时选择前端独立试验素材');
        delete payload.test_image_ids;
        delete payload.experiment_percent;
        payload.benchmark_source_version_id = benchmarkContext.sourceVersionId;
        payload.benchmark_scope_id = benchmarkContext.scopeId;
      }
      const supplementContext = supplementCandidateContext({asset, draft, base});
      if (supplementContext?.active) {
        payload.supplement_candidate_set_id = supplementContext.candidateSetId;
      }
      const iterationAction = state.trainingIterationAction;
      let iterationTaskId = '';
      if (iterationAction) {
        const source = iterationAction.source || {};
        const currentId = String(asset.current_version_id || '');
        const version = (asset.versions || []).find(row => String(row.id || '') === currentId);
        const stored = version?.confirmed_iteration_action;
        const sameSource = ['algorithm_id', 'version_id', 'decision_id', 'evaluation_id', 'dataset_revision_id', 'snapshot_id']
          .every(key => String(source[key] || '') === String(stored?.source?.[key] || ''));
        if (
          iterationAction.action !== 'continue_training' || iterationAction.status !== 'confirmed'
          || iterationAction.automatic_execution !== false
          || !currentId || String(source.algorithm_id || '') !== String(asset.id || '')
          || String(source.version_id || '') !== currentId
          || String(draft.baseVersionId || base.versionId || '') !== currentId
          || !source.decision_id || !source.evaluation_id
          || source.decision_id !== version?.iteration_decision?.decision_id
          || source.evaluation_id !== version?.iteration_decision?.evaluation_id
          || source.evaluation_id !== version?.evaluation?.evaluation_id
          || !stored || stored.action_id !== iterationAction.action_id
          || stored.status !== 'confirmed' || stored.action !== 'continue_training' || !sameSource
        ) {
          throw new Error('迭代动作已过期或与当前训练草稿不一致，请从当前版本独立评测重新确认继续训练');
        }
        payload.iteration_action = {
          action_id: String(iterationAction.action_id || ''),
          decision_id: String(iterationAction.source?.decision_id || ''),
          evaluation_id: String(iterationAction.source?.evaluation_id || ''),
          version_id: String(iterationAction.source?.version_id || ''),
          dataset_revision_id: String(iterationAction.source?.dataset_revision_id || ''),
          snapshot_id: String(iterationAction.source?.snapshot_id || ''),
        };
        iterationTaskId = String(iterationAction.training_draft?.task_id || '').trim();
        if (!isCanonicalTrainingTaskId(iterationTaskId)) {
          throw new Error('历史迭代任务 ID 格式异常');
        }
      }
      const externalAnalysisId = window.ExternalAlgorithmPlatformRuntime?.selectedAnalysisId?.(asset.id) || '';
      if (externalAnalysisId) payload.external_analysis_id = externalAnalysisId;
      const plannedTaskId = String(document.getElementById('tr429TaskId')?.value || '').trim();
      if (iterationTaskId) payload.task_id = iterationTaskId;
      else {
        if (!isCanonicalTrainingTaskId(plannedTaskId)) {
          throw new Error('训练任务 ID 格式异常，请关闭训练窗口后重新打开');
        }
        payload.task_id = plannedTaskId;
      }
      const pid = projectId?.();
      submittedProjectId = pid;
      submittedAlgorithmId = asset.id;
      if (!pid) throw new Error('当前项目不可用，请刷新页面后重试');

      if(!admissionIsCurrent(operation))throw Object.assign(new Error('训练配置或窗口已变化，本次检查已取消'),{name:'AbortError'});
      if(checkedCompatibility){
        payload.expected_material_revision=checkedCompatibility.material_revision;
        payload.expected_annotation_revision=checkedCompatibility.annotation_revision;
      }

      setSubmitStage('posting');
      submittedTaskId = String(payload.task_id || '');
      rememberPending(pid,asset.id,submittedTaskId);
      const body = await withRequestDeadline(async signal => {
      const response = await window.fetch(`/api/v12/projects/${pid}/train/start`, {
        method: 'POST',
        signal,
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(payload),
      });
      responseReceived = true;
      responseStatus = Number(response.status) || 0;
      if (!response.ok) {
        const raw = await response.text();
        let body = {};
        try {
          body = JSON.parse(raw);
          rejectionBodyDecoded = Boolean(body) && typeof body === 'object' && !Array.isArray(body);
        } catch (_) { body = {detail: raw}; }
        const detail=body.detail;
        const message=body.message||detail?.message||(typeof detail==='string'?detail:'')||`训练任务创建失败（HTTP ${response.status}）`;
        const validationDetail = body.code === 'VALIDATION_ERROR' ? formatTrainingValidationError(body) : '';
        throw Object.assign(new Error(validationDetail?`${message}：${validationDetail}`:String(message)),{code:body.code||detail?.code||`HTTP_${response.status}`,detail,solution:body.solution||detail?.solution||'',serverRejected:true,httpStatus:response.status});
      }
      creationAccepted = true;
      return await readJsonWithSignal(response, signal);
      }, {label: '训练创建', mutation:true});
      const createdTask = validateTrainingCreatedResponse(body, payload.task_id, {projectId: pid, algorithmId: asset.id});
      const notifyOriginalForm = admissionIsCurrent();
      createdTaskIds.add(createdTask.task_id);
      clearPending(pid,asset.id);
      if(admissionIsCurrent())setSubmitStage('created');
      else{lastStage='idle';lastError='';lastPresentation=null;}
      const currentProjectMatches = !destroyed && String(projectId?.() || '') === String(pid);
      if (currentProjectMatches && payload.iteration_action && state.trainingIterationAction) {
        state.trainingIterationAction = null;
      }

      if (currentProjectMatches) trainingTaskRuntime?.acceptCreatedTask?.(createdTask, {
        algorithmId: asset.id,
        algorithmName: String(asset.name || '已删除算法'),
        framework: String(payload.framework || target.framework || ''),
        queuePriority: payload.queue_priority,
      });
      if (currentProjectMatches) {
        state.alg428Expanded = state.alg428Expanded || {};
        state.alg428Expanded[asset.id] = true;
      }
      const selection = body?.selection && typeof body.selection === 'object' ? body.selection : null;
      let createdMessage = `训练任务已进入后台队列 · ${createdTask.task_id}`;
      if(admissionMode==='background')createdMessage += ' · 正在后台核验素材，未通过时不会启动训练';
      if (selection && Number.isFinite(Number(selection.effective_train_count))) {
        createdMessage += ` · 本轮有效 ${Math.max(0, Number(selection.effective_train_count))} 张`;
      }
      if (selection && Number(selection.pending_annotation_count || 0) > 0) {
        createdMessage += ` · 待标注 ${Math.max(0, Number(selection.pending_annotation_count))} 张已保留`;
      }
      if (notifyOriginalForm) {
        closeCreatedModal();
        notifyUser(createdMessage);
      }
      refreshCreatedLists(pid,createdTask.task_id);
      return body;
    } catch (error) {
      if(submittedTaskId&&createdTaskIds.has(submittedTaskId)){
        console.error('training created; completion callback failed',error);
        const sameTaskForm=admissionIsCurrent();
        lastStage=sameTaskForm?'created':'idle';
        if(sameTaskForm)closeCreatedModal();
        refreshCreatedLists(submittedProjectId,submittedTaskId);
        return {ok:true,task_id:submittedTaskId};
      }
      if(error?.name==='AbortError'&&lastStage!=='posting')return null;
      lastError = String(error?.message || error || '未知训练提交错误');
      const failedAt = lastStage;
      let currentErrorView=ownsSubmissionModal();
      try{if(admissionOperation)currentErrorView=admissionIsCurrent();}
      catch(contextError){console.error('training error context unavailable',contextError);}
      if(error?.serverRejected&&[400,409,422].includes(error.httpStatus)&&admissionOperation&&currentErrorView)serverRejection={root:submissionRoot,signature:admissionOperation.signature,code:error.code,message:lastError};
      let outcomeUncertain = failedAt === 'posting' && (!responseReceived || !rejectionBodyDecoded || creationAccepted || responseStatus>=500 || Number(error?.httpStatus)>=500 || error?.code==='TRAINING_CREATE_IN_PROGRESS');
      if(outcomeUncertain)serverRejection=null;
      else if(submittedTaskId)clearPending(submittedProjectId,submittedAlgorithmId);
      if (outcomeUncertain && submittedTaskId) {
        rememberPending(submittedProjectId,submittedAlgorithmId,submittedTaskId);
        try {
          setSubmitStage('verifying');
          const pid = submittedProjectId;
          const recovery = await resolveTrainingCreateRecovery(pid, submittedAlgorithmId, submittedTaskId);
          const recoveryState = String(recovery?.state || 'unknown');
          if (recoveryState === 'created') {
            const createdTask = validateTrainingCreatedResponse(
              {ok: true, task: recovery.task || recovery}, submittedTaskId,
              {projectId: pid, algorithmId: submittedAlgorithmId, persistedLookup: true},
            );
            const notifyOriginalForm=admissionIsCurrent();
            createdTaskIds.add(createdTask.task_id);clearPending(pid,submittedAlgorithmId);
            if(admissionIsCurrent())setSubmitStage('created');
            else{lastStage='idle';lastError='';lastPresentation=null;}
            if (!destroyed && String(projectId?.() || '') === String(pid)) {
              trainingTaskRuntime?.acceptCreatedTask?.(createdTask, {recoveredAfterNetworkError: true});
            }
            if (notifyOriginalForm) {
              closeCreatedModal();
              notifyUser(`已确认训练任务创建 · ${createdTask.task_id} · 当前状态 ${createdTask.status}`);
            }
            refreshCreatedLists(pid,createdTask.task_id);
            return {ok: true, task: createdTask, recovered: true};
          }
          if (recoveryState === 'deleted') {
            clearPending(pid,submittedAlgorithmId);
            const input=document.getElementById?.('tr429TaskId');
            if(input&&String(input.value||'')===submittedTaskId)input.value=createCanonicalTrainingTaskId();
            const message=String(recovery?.message||'原训练任务已删除，可以重新创建训练任务；请使用新的任务 ID');
            outcomeUncertain=false;lastStage='failed';lastError=message;
            lastPresentation=trainingSubmitPresentation('failed',{error:message,failedAt:'recovery',outcomeUncertain:false,taskId:submittedTaskId});
            if(ownsSubmissionModal()){setSubmitStage('failed',{error:message,failedAt:'recovery',outcomeUncertain:false,taskId:submittedTaskId});notifyUser(message)}
            return null;
          }
          if (recoveryState === 'not_created') {
            const released=await releaseTrainingCreateIdentity(pid,submittedAlgorithmId,submittedTaskId).catch(()=>null);
            if(released?.can_clear_pending===true&&['released','deleted','not_created'].includes(String(released.state))){
              clearPending(pid,submittedAlgorithmId);
              const input=document.getElementById?.('tr429TaskId');
              if(input&&String(input.value||'')===submittedTaskId)input.value=createCanonicalTrainingTaskId();
              const message=String(released.message||'原创建身份已退役，可以重新创建训练任务；请使用新的任务 ID');
              outcomeUncertain=false;lastStage='failed';lastError=message;
              lastPresentation=trainingSubmitPresentation('failed',{error:message,failedAt:'recovery',outcomeUncertain:false,taskId:submittedTaskId});
              if(ownsSubmissionModal()){setSubmitStage('failed',{error:message,failedAt:'recovery',outcomeUncertain:false,taskId:submittedTaskId});notifyUser(message)}
              return null;
            }
            lastError=String(released?.message||'原创建身份仍在核验，暂不能解除保护');
          }
          outcomeUncertain=true;
          lastError=String(lastError||recovery?.message||'训练创建仍在正式受理中，请稍后再次核验');
        } catch (verificationError) {
          if(createdTaskIds.has(submittedTaskId)){
            console.error('training verified; completion callback failed',verificationError);
            if(admissionIsCurrent())closeCreatedModal();
            refreshCreatedLists(submittedProjectId,submittedTaskId);return {ok:true,task_id:submittedTaskId};
          }
          console.warn('training creation verification failed', verificationError);
          outcomeUncertain = true;
        }
      }
      if (outcomeUncertain) rememberPending(submittedProjectId,submittedAlgorithmId,submittedTaskId);
      try{if(admissionOperation)currentErrorView=admissionIsCurrent();}
      catch(contextError){console.error('training final error context unavailable',contextError);}
      if(!currentErrorView || !ownsSubmissionModal()){lastStage='idle';lastError='';return null;}
      try {
        setSubmitStage('failed', {error:lastError,failedAt,taskId:submittedTaskId,outcomeUncertain});
        updateReadiness({reset:!serverRejection});
        if(!outcomeUncertain)window.focusTrainingWorkbenchField?.(error?.field||error?.message||lastError);
      } catch (presentationError) {
        console.error('training failure presentation failed',presentationError);
        lastStage='failed';
      }
      if(error?.serverRejected&&serverRejection&&ownsSubmissionModal()){
        try{updateReadiness({checked:true});materialSummaryRuntime?.openAdmissionDiagnosis?.();}
        catch(diagnosisError){console.error('training diagnosis presentation failed',diagnosisError);}
      }
      if(ownsSubmissionModal())notifyUser(['error','uncertain'].includes(lastPresentation?.tone)?lastPresentation.detail:lastError);
      return null;
    } finally {
      admissionOperation=null;
      submitting = false;
      restoreSubmissionUI();
    }
  };
  submit.__trainingSubmitRuntime = true;
  submit.__trainingSubmitOriginal = originalSubmit;
  window.submitTrain429 = submit;

  const runtime = {
    build: 'training-submit-422596',
    admissionMode,
    submit,
    createTaskId: createCanonicalTrainingTaskId,
    modePreset: trainingModePreset,
    isCanonicalTaskId: isCanonicalTrainingTaskId,
    updateReadiness,
    verifyPendingTask,
    cancelStaleCheck,
    clearAdmissionError:()=>{serverRejection=null;},
    isSubmitting: () => submitting,
    state: () => ({submitting, networkOwner: true, readiness: updateReadiness(), lastStage, lastError, presentation: lastPresentation}),
    destroy() {
      submitting=false;lastStage='idle';
      restoreSubmissionUI();
      destroyed = true;
      admissionOperation?.controller.abort();
      // Drop the pending preview debounce and invalidate any in-flight response.
      clearManagedTimer(transferPlanState.timer);
      transferPlanState.timer = null;
      transferPlanState.requestId += 1;
      transferPlanState.preview = null;
      document.querySelector?.('[data-transfer-plan-summary]')?.remove?.();
      if (window.submitTrain429 === submit) window.submitTrain429 = originalSubmit;
      if (window.TrainingSubmitRuntime === runtime) window.TrainingSubmitRuntime = null;
      window.__trainingSubmitRuntimeInstalled = false;
    },
  };
  window.TrainingSubmitRuntime = runtime;
  window.__trainingSubmitRuntimeInstalled = true;
  updateReadiness();
  return runtime;
}
