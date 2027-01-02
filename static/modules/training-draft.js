function unique(values) {
  return [...new Set((values || []).map(value => String(value || '').trim()).filter(Boolean))];
}

function numberOr(value, fallback) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}

function trainingCacheRequestValue(value) {
  if (value === true) return 'True';
  if (value === false || value === null || value === undefined || value === '') return 'False';
  const normalized = String(value).trim().toLowerCase();
  if (['true', '1', 'yes', 'on'].includes(normalized)) return 'True';
  if (['false', '0', 'no', 'off', 'none'].includes(normalized)) return 'False';
  if (normalized === 'ram' || normalized === 'disk') return normalized;
  throw new Error('Cache 只支持 False / True / ram / disk');
}

function successfulVersion(version) {
  const status = String(version?.training_status || '').trim().toUpperCase();
  return ['SUCCEEDED', 'PARTIAL_SUCCESS', 'DONE', 'FINISHED', 'COMPLETED'].includes(status)
    && version?.artifact_verified === true
    && version?.trainable !== false;
}

function versionSortKey(version) {
  return String(version?.finished_at || version?.created_at || version?.version_name || '');
}

export function trainingBaseVersionFromAlgorithm(algorithm = {}) {
  const versions = [...(algorithm?.versions || [])]
    .sort((a, b) => versionSortKey(b).localeCompare(versionSortKey(a)));
  if (!versions.length) {
    return {hasAny: false, hasPrevious: false, blocked: false, versionId: ''};
  }

  const currentVersionId = String(algorithm?.current_version_id || '').trim();
  const previous = currentVersionId
    ? versions.find(version => String(version?.id || version?.version_id || '').trim() === currentVersionId) || null
    : versions.find(successfulVersion) || null;
  if (!previous || !successfulVersion(previous)) {
    return {hasAny: true, hasPrevious: false, blocked: true, versionId: ''};
  }
  return {
    hasAny: true,
    hasPrevious: true,
    blocked: false,
    versionId: String(previous.id || previous.version_id || '').trim(),
  };
}

export function trainingInheritedDefaults(algorithm={}) {
  const base=trainingBaseVersionFromAlgorithm(algorithm);
  if(!base.hasPrevious)return {};
  const version=algorithm.versions.find(row=>String(row.id||row.version_id)===base.versionId);
  const actual=version?.training_lineage?.parameters?.actual||version?.training_report?.actual_train_params||version?.report?.actual_train_params||{};
  const precision=String(actual.effective_precision||actual.runtime_precision||actual.precision||'').toLowerCase();
  const size=actual.imgsz;
  return {...(['fp16','fp32'].includes(precision)?{precision,amp:precision==='fp16'}:{}),...(Number.isInteger(size)&&size>=32&&size<=4096?{imgsz:size}:{})};
}

/**
 * FP-02: the inherited base version's real recorded training parameters.
 * Returns only what that version actually recorded; callers must show 未取得
 * instead of inventing a precision/dtype the platform never observed.
 */
export function trainingInheritedActual(algorithm={}, versionId='') {
  const id=String(versionId||'').trim();
  if(!id||!algorithm||typeof algorithm!=='object'||!Array.isArray(algorithm.versions))return {};
  const version=algorithm.versions.find(row=>String(row?.id||row?.version_id||'')===id);
  const actual=version?.training_lineage?.parameters?.actual||version?.training_report?.actual_train_params||version?.report?.actual_train_params;
  return actual&&typeof actual==='object'&&!Array.isArray(actual)?{...actual}:{};
}

export const TRAINING_IMGSZ_SOURCES = Object.freeze(['default','preset','inherited','user','unknown']);

export function normalizeTrainingImgszSource(value, fallback = 'default') {
  const source = String(value || '').trim();
  return TRAINING_IMGSZ_SOURCES.includes(source) ? source : fallback;
}

export function trainingImgszSourceLabel(value) {
  switch (normalizeTrainingImgszSource(value, 'unknown')) {
    case 'default': return '系统默认';
    case 'preset': return '训练方案';
    case 'inherited': return '继承基座';
    case 'user': return '用户设置';
    default: return '来源未知（旧草稿，请核对）';
  }
}

export function createTrainingDraft(values = {}) {
  const splitMode = String(values.splitMode || 'random_test_from_training_pool');
  if (!['random_test_from_training_pool', 'independent_test_set', 'fixed_zip_train_val_test'].includes(splitMode)) {
    throw new Error('不支持的训练素材切分方式');
  }

  // Existing manual drafts remain valid without a mode field. New create UI
  // explicitly selects full; the mode belongs to this canonical draft.
  const legacyManualInput = values.resource?.strategy === 'manual'
    || (values.trainingMode == null && values.resource != null
      && values.resource.strategy == null
      && ['batch', 'workers', 'cache'].some(key => values.resource[key] != null));
  const requestedMode = String(values.trainingMode || (legacyManualInput ? 'custom' : 'full'));
  const trainingMode = ['quick', 'full', 'complex', 'custom'].includes(requestedMode) ? requestedMode : 'full';
  const automaticMode = trainingMode !== 'custom';
  const materialIds = unique(values.materialIds);
  const testMaterialIds = splitMode === 'independent_test_set' ? unique(values.testMaterialIds) : [];
  const configuredSize = values.config && Object.hasOwn(values.config, 'imgsz')
    && values.config.imgsz !== null && values.config.imgsz !== undefined && values.config.imgsz !== '';
  const imgszSource = normalizeTrainingImgszSource(values.imgszSource, configuredSize ? 'unknown' : 'default');

  return {
    trainingMode,
    imgszSource,
    algorithmId: String(values.algorithmId || '').trim(),
    baseVersionId: String(values.baseVersionId || '').trim(),
    materialIds,
    trainSelectionRef:String(values.trainSelectionRef || ''),
    trainSelectionCount:Math.max(0,Number(values.trainSelectionCount || 0)),
    testMaterialIds,
    testSelectionRef:splitMode === 'independent_test_set' ? String(values.testSelectionRef || '') : '',
    testSelectionCount:splitMode === 'independent_test_set' ? Math.max(0,Number(values.testSelectionCount || 0)) : 0,
    ...(values.duplicateReview ? {duplicateReview: {
      ...(values.duplicateReview.review_kind==='EXPLICIT_SELECTION_ADJUSTMENT'?{review_kind:'EXPLICIT_SELECTION_ADJUSTMENT'}:{}),
      original_train_image_ids: unique(values.duplicateReview.original_train_image_ids),
      original_test_image_ids: unique(values.duplicateReview.original_test_image_ids),
      excluded_image_ids: unique(values.duplicateReview.excluded_image_ids),
      material_revision: Number(values.duplicateReview.material_revision),
      annotation_revision: Number(values.duplicateReview.annotation_revision),
    }} : {}),
    splitMode,
    zipSourceJobIds: unique(values.zipSourceJobIds),
    experimentPercent: splitMode === 'random_test_from_training_pool'
      ? numberOr(values.experimentPercent ?? 20, 20)
      : null,
    validationPercent: splitMode === 'fixed_zip_train_val_test' ? null : numberOr(values.validationPercent, 20),
    newLabelCodes: unique(values.newLabelCodes),
    advancedLabelConfig: Array.isArray(values.advancedLabelConfig)
      ? values.advancedLabelConfig.map(item => ({
          code: String(item?.code || ''),
          class_id: Number(item?.class_id),
          output_name: String(item?.output_name || ''),
        })).filter(item => item.code)
      : [],
    benchmarkReuseEnabled: Boolean(values.benchmarkReuseEnabled),
    history_policy: String(values.history_policy || 'new_for_algorithm'),
    robustness_policy: JSON.parse(JSON.stringify(values.robustness_policy || {mode:'inherit'})),
    resource: {
      // Only manual custom training can carry the batch/worker/cache controls; a stale
    // "auto" left by a previously selected preset must not reach the create API.
    strategy: automaticMode ? 'auto' : 'manual',
      profile: automaticMode ? 'performance' : String(values.resource?.profile || 'performance'),
      device: String(values.resource?.device || 'auto'),
      // Legacy auto must not override the single-physical-GPU reservation contract.
      gpuPolicy: 'exclusive',
      batch: automaticMode ? null : (values.resource?.batch ?? null),
      workers: automaticMode ? null : (values.resource?.workers ?? null),
      cache: automaticMode ? null : (values.resource?.cache ?? null),
    },
    config: {...(values.config || {})},
    priority: numberOr(values.priority, 50),
  };
}

export const frozenRevisionKeys = ['repository_revision','annotation_revision','usage_revision','negative_pool_revision','negative_confirmation_revision'];

export function frozenEdit(parent, revision) {
  return {parent, revision, excluded: [], attempt: null, confirmed: null};
}

export function changeFrozenExclusions(edit, ids) {
  const excluded = [...new Set(ids)].sort();
  if (excluded.length > 2000) throw new Error('最多排除 2,000 张素材。请缩小筛选范围后重新冻结。');
  return {...edit, excluded};
}

export function frozenEditKey(actor, project, identity, role, kind) {
  return 'training-frozen-edit:' + JSON.stringify([actor,project,identity.algorithm_asset_id,
    identity.base_version_id || '',identity.framework || '',identity.history_policy || 'new_for_algorithm',role,kind]);
}

export function readFrozenEdit(storage, key) {
  try {
    const value = JSON.parse(storage.getItem(key) || 'null');
    if (value?.parent?.selection_ref && Number.isSafeInteger(value.parent.count) &&
        value.parent.count > 0 && value.revision && Array.isArray(value.excluded) &&
        value.excluded.length <= 2000) return value;
  } catch {}
  return null;
}

export function pendingFrozenEdit(edit) {
  return !!edit?.attempt && edit.attempt.key === JSON.stringify(edit.excluded) && edit.confirmed?.key !== edit.attempt.key;
}

export function settledFrozenEdit(edit) {
  // A receipt only covers the exact exclusion list it was derived from. A later
  // tentative edit must never be answered with an older, wider receipt, even
  // when the parent reference has expired and no new confirmation is possible.
  return edit?.confirmed && edit.confirmed.key === JSON.stringify(edit.excluded) ? edit.confirmed.receipt : null;
}

export function confirmedFrozenExclusions(edit) {
  if (!edit?.confirmed) return null;
  try {
    const value = JSON.parse(edit.confirmed.key);
    return Array.isArray(value) ? value : null;
  } catch {
    return null;
  }
}

export function frozenEditError(error, edit) {
  if (error?.httpStatus === 409) return '素材证据已更新，请重新冻结后确认。已确认范围仍保留供核验。';
  if (pendingFrozenEdit(edit) && (error instanceof TypeError || error instanceof SyntaxError || error?.code === 'REQUEST_TIMEOUT')) {
    return '确认结果待核验。再次点击确认将查询同一次操作。';
  }
  return error?.message || '冻结范围核验失败，请重试。';
}

export async function confirmFrozenEdit(edit, identity, {derive, write, requestId, parentExpired = false}) {
  const count = edit.parent.count - edit.excluded.length;
  if (count <= 0) throw new Error('请至少保留一张素材。');
  const key = JSON.stringify(edit.excluded);
  if (edit.confirmed?.key === key) return edit.confirmed.receipt;
  // An expired parent can still release a confirmation that was already sent,
  // but it can never confirm a newer exclusion list. Refuse instead of falling
  // back to an older receipt that silently drops the unconfirmed edit.
  if (parentExpired) {
    if (!pendingFrozenEdit(edit)) {
      throw new Error('原冻结范围已过期，尚未确认的排除修改无法提交。请改用已确认范围，或清空后重新冻结。');
    }
  } else if (identity.role === 'train' && !edit.excluded.length && !edit.confirmed && !edit.attempt) {
    return edit.parent;
  }
  const attempt = edit.attempt?.key === key ? edit.attempt : {key,id:requestId()};
  // Persist the intent before sending. Losing the response must never
  // silently allocate another request for the same range.
  const pending = {...edit,attempt};
  write(pending);
  const receipt = await derive({...identity,parent_ref:edit.parent.selection_ref,excluded_image_ids:edit.excluded,
    expected_revisions:edit.revision,confirm:true,request_id:attempt.id});
  if (receipt.parent_ref !== edit.parent.selection_ref || receipt.role !== identity.role ||
      receipt.count !== count || !receipt.selection_ref) throw new Error('冻结范围回执未通过核验，请重试原确认。');
  write({...pending,confirmed:{key,receipt}});
  return receipt;
}

export function trainingDraftToRequest(draft, parameters = {}) {
  const normalized = createTrainingDraft(draft);
  if (!normalized.algorithmId) throw new Error('请选择训练算法');
  if (normalized.splitMode !== 'fixed_zip_train_val_test' && !normalized.materialIds.length && !normalized.trainSelectionRef) throw new Error('请选择训练素材');
  if (!normalized.baseVersionId && !normalized.newLabelCodes.length) {
    throw new Error('首次训练至少选择一个训练标签');
  }
  if (normalized.splitMode !== 'fixed_zip_train_val_test' && !(normalized.validationPercent > 0 && normalized.validationPercent < 100)) {
    throw new Error('验证集比例必须在 0 到 100 之间');
  }
  if (normalized.splitMode === 'random_test_from_training_pool'
      && !(normalized.experimentPercent > 0 && normalized.experimentPercent < 100)) {
    throw new Error('试验集比例必须在 0 到 100 之间');
  }
  if (normalized.splitMode === 'random_test_from_training_pool' && normalized.validationPercent + normalized.experimentPercent >= 100) {
    throw new Error('训练集比例必须大于 0；请调整验证集和试验集比例');
  }
  if (normalized.splitMode === 'independent_test_set' && !normalized.testMaterialIds.length && !normalized.testSelectionRef) {
    throw new Error('请选择独立试验素材');
  }
  const trainIdSet = normalized.testMaterialIds.length ? new Set(normalized.materialIds) : null;
  const overlap = normalized.testMaterialIds.filter(id => trainIdSet.has(id));
  if (overlap.length) throw new Error('训练素材与独立试验素材不能重复');
  if (!Number.isInteger(normalized.priority) || normalized.priority < 1 || normalized.priority > 999) {
    throw new Error('任务优先级必须是 1~999 的整数');
  }

  if (normalized.splitMode === 'fixed_zip_train_val_test' && !normalized.zipSourceJobIds.length) throw new Error('请选择 ZIP 来源');
  // Three-state class decisions: auto (no override row), mapped (confirmed
  // source), new (explicitly learn from scratch). A partial set is legal; the
  // server plan decides the remaining classes. Rows that cannot be expressed are
  // passed through unchanged so the server rejects them with a coded error -
  // silently dropping a user's mapping would train a different model.
  const baseMapping = Array.isArray(normalized.config?.base_label_mapping)
    ? normalized.config.base_label_mapping.filter(row => row && typeof row === 'object') : [];
  const serializedMapping = [];
  for (const row of baseMapping) {
    const target = String(row.target_code || '').trim();
    if (!target) { serializedMapping.push({...row}); continue; }
    const mode = String(row.mode || '').trim().toLowerCase();
    if (mode === 'auto') continue;
    if (mode === 'new') {
      if (row.source_class_id !== undefined && row.source_class_id !== null && row.source_class_id !== '') {
        serializedMapping.push({...row});
        continue;
      }
      serializedMapping.push({mode: 'new', target_code: target});
      continue;
    }
    const sourceId = row.source_class_id;
    if (Number.isInteger(sourceId) && sourceId >= 0) {
      const identity = {};
      if (String(row.source_asset_id || '').trim()) {
        identity.source_asset_id = String(row.source_asset_id).trim();
      }
      if (String(row.source_sha256 || '').trim()) {
        identity.source_sha256 = String(row.source_sha256).trim().toLowerCase();
      }
      serializedMapping.push({
        mode: 'mapped',
        target_code: target,
        source_class_id: sourceId,
        ...(String(row.source_name || '').trim() ? {source_name: String(row.source_name).trim()} : {}),
        ...identity,
      });
      continue;
    }
    serializedMapping.push({...row});
  }
  const baseMappingRequest = serializedMapping.length ? {base_label_mapping: serializedMapping} : {};
  const request = {
    ...parameters,
    algorithm_asset_id: normalized.algorithmId,
    base_version_id: normalized.baseVersionId,
    training_mode: normalized.trainingMode,
    history_policy: normalized.history_policy,
    robustness_policy: normalized.robustness_policy,
    split_mode: normalized.splitMode,
    train_image_ids: normalized.trainSelectionRef ? [] : normalized.materialIds,
    ...(normalized.trainSelectionRef?{train_selection_ref:normalized.trainSelectionRef}:{}),
    test_image_ids: normalized.testSelectionRef ? [] : normalized.testMaterialIds,
    ...(normalized.testSelectionRef?{test_selection_ref:normalized.testSelectionRef}:{}),
    experiment_percent: normalized.experimentPercent,
    validation_percent: normalized.validationPercent,
    train_labels: normalized.newLabelCodes,
    ...(Array.isArray(normalized.advancedLabelConfig) && normalized.advancedLabelConfig.length
      ? {advanced_label_config: normalized.advancedLabelConfig} : {}),
    ...baseMappingRequest,
    ...(String(normalized.config?.transfer_strategy || '').trim()
      ? {transfer_strategy: String(normalized.config.transfer_strategy).trim()} : {}),
    resource_strategy: normalized.resource.strategy,
    resource_profile: normalized.resource.profile,
    device: normalized.resource.device,
    gpu_policy: normalized.resource.gpuPolicy,
    queue_priority: normalized.priority,
  };
  if (normalized.splitMode === 'fixed_zip_train_val_test') {
    delete request.train_image_ids; delete request.test_image_ids; delete request.train_selection_ref;
    request.zip_source_job_ids = normalized.zipSourceJobIds;
  }
  if (normalized.resource.batch != null) request.batch = normalized.resource.batch;
  if (normalized.duplicateReview && normalized.splitMode !== 'fixed_zip_train_val_test') {
    request.duplicate_review = normalized.duplicateReview;
    request.expected_material_revision = normalized.duplicateReview.material_revision;
    request.expected_annotation_revision = normalized.duplicateReview.annotation_revision;
  }
  if (normalized.resource.workers != null) request.workers = normalized.resource.workers;
  if (normalized.resource.cache != null) request.cache = normalized.resource.cache;
  if (Object.hasOwn(request, 'cache')) request.cache = trainingCacheRequestValue(request.cache);
  return request;
}

export function trainingConfigurationDefaults() {
  return {
    model: '', epochs: 150, time: null, imgsz: 640, batch: 8,
    device: 'auto', precision: 'auto', optimizer: 'auto', patience: 40,
    early_stopping_enabled: false, workers: 0,
    lr0: .01, lrf: .01, momentum: .937, weight_decay: .0005, warmup_epochs: 3,
    close_mosaic: 10, mosaic: 1, mixup: 0, hsv_h: .015, hsv_s: .7, hsv_v: .4,
    degrees: 0, translate: .1, scale: .5, shear: 0, perspective: 0, flipud: 0, fliplr: .5,
    cache: 'False', pretrained: true, amp: true, rect: false, cos_lr: false,
    freeze: 0, multi_scale: 0, save_period: -1, seed: 0, deterministic: true,
    eval_interval: 10, eval_metric: 'map50', continue_threshold: 0, stop_threshold: .90,
    val_max_samples: 0, queue_priority: 50, auto_convert_targets: [],
  };
}
