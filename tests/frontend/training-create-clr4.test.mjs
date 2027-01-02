import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
import {resolve} from 'node:path';
import ts from '../../frontend/node_modules/typescript/lib/typescript.js';
import {
  createTrainingDraft, trainingDraftToRequest,
  normalizeTrainingImgszSource, trainingImgszSourceLabel,
} from '../../static/modules/training-draft.js';
import {
  buildTrainingEngineParameters, buildTrainingStartPayload, trainingEffectiveImgsz,
  trainingModePresetFrom,
} from '../../static/modules/training-submit.js';

const target = {
  id: 'gpu-local', type: 'local', framework: 'ultralytics', status: 'ready',
  algorithms: [{key: 'yolo_detect', base_model: 'yolo11n.pt', default_imgsz: 640}],
};
const algorithm = target.algorithms[0];
const baseDraft = (extra = {}) => createTrainingDraft({
  algorithmId: 'a', materialIds: ['img-1'], newLabelCodes: ['smoke'],
  ...extra,
});

test('CL-R4-TRAIN T26/T27/T28 server and built-in presets own defaults while source metadata stays explicit', () => {
  const specs = [['quick', 30, 20, 640], ['full', 250, 250, 800], ['complex', 250, 150, 800]];
  for (const [mode, firstEpochs, iterEpochs, imgsz] of specs) {
    for (const [baseVersionId, epochs] of [['', firstEpochs], ['prev', iterEpochs]]) {
      const d = baseDraft({trainingMode: mode, baseVersionId});
      const payload = buildTrainingStartPayload({draft: d, target, algorithm, trainingDraftToRequest});
      assert.equal(payload.training_mode, mode);
      assert.equal(payload.epochs, epochs);
      assert.equal(payload.imgsz, imgsz);
      assert.equal(d.imgszSource, 'default');
    }
  }
  const serverPresets = {modes: {quick: {first: {epochs: 11, imgsz: 544}, iteration: {epochs: 7, imgsz: 576}}}};
  const serverFirst = buildTrainingStartPayload({
    draft: baseDraft({trainingMode: 'quick'}), target, algorithm, trainingDraftToRequest, serverPresets,
  });
  assert.equal(serverFirst.epochs, 11);
  assert.equal(serverFirst.imgsz, 544);
  const serverIter = buildTrainingStartPayload({
    draft: baseDraft({trainingMode: 'quick', baseVersionId: 'prev'}), target, algorithm, trainingDraftToRequest, serverPresets,
  });
  assert.equal(serverIter.epochs, 7);
  assert.equal(serverIter.imgsz, 576);
});

test('CL-R4-TRAIN T29/T30/T31/T32/T33/T34/T35 explicit 640 and image size provenance', () => {
  // T30 manual 640 survives switching to full mode (never equals-default guessing).
  const manual640 = baseDraft({trainingMode: 'full', imgszSource: 'user', config: {model: 'custom.pt', imgsz: 640}});
  const manualPayload = buildTrainingStartPayload({draft: manual640, target, algorithm, trainingDraftToRequest});
  assert.equal(manualPayload.imgsz, 640);
  assert.equal(Object.hasOwn(manualPayload, 'imgszSource'), false);
  assert.equal(Object.hasOwn(manualPayload, 'imgsz_source'), false);
  // T31 960 changed back to 640 remains user intent.
  const changedBack = createTrainingDraft({...manual640, config: {model: 'custom.pt', imgsz: 640}});
  assert.equal(changedBack.imgszSource, 'user');
  assert.equal(buildTrainingEngineParameters({draft: changedBack, target, algorithm}).imgsz, 640);
  // T32 960 -> 800 equals a preset but remains user intent.
  const explicit800 = baseDraft({trainingMode: 'full', imgszSource: 'user', config: {model: 'custom.pt', imgsz: 800}});
  const payload800 = buildTrainingStartPayload({draft: explicit800, target, algorithm, trainingDraftToRequest});
  assert.equal(payload800.imgsz, 800);
  // T33 reset to default follows the active preset again.
  const resetDefault = baseDraft({trainingMode: 'full', imgszSource: 'preset', config: {model: 'custom.pt', imgsz: 640}});
  assert.equal(buildTrainingStartPayload({draft: resetDefault, target, algorithm, trainingDraftToRequest}).imgsz, 800);
  // T34 inherited base value is distinct from user override and follows custom when no preset applies.
  const inherited = baseDraft({trainingMode: 'custom', imgszSource: 'inherited', resource: {strategy: 'manual', batch: 8, workers: 0, cache: false}, config: {model: 'custom.pt', imgsz: 640}});
  assert.equal(buildTrainingStartPayload({draft: inherited, target, algorithm, trainingDraftToRequest}).imgsz, 640);
  assert.equal(trainingImgszSourceLabel('inherited'), '继承基座');
  assert.equal(trainingEffectiveImgsz({draft: inherited, preset: null, algorithm}), 640);
  // T35 old draft without provenance is unknown, preserves usable value and is not guessed from 640/800.
  const oldDraft = createTrainingDraft({algorithmId: 'a', materialIds: ['img-1'], newLabelCodes: ['smoke'], trainingMode: 'full', config: {model: 'custom.pt', imgsz: 640}});
  assert.equal(oldDraft.imgszSource, 'unknown');
  assert.equal(buildTrainingStartPayload({draft: oldDraft, target, algorithm, trainingDraftToRequest}).imgsz, 640);
  assert.equal(normalizeTrainingImgszSource('invalid', 'default'), 'default');
  assert.match(trainingImgszSourceLabel('unknown'), /来源未知/);
});

test('CL-R4-TRAIN T36/T37/T38/T40 zero/false/automatic values and invalid sizes keep canonical constraints', () => {
  const zeroFalse = baseDraft({
    trainingMode: 'custom',
    resource: {strategy: 'manual', profile: 'balanced', device: 'auto', gpuPolicy: 'exclusive', batch: 1, workers: 0, cache: false},
    config: {model: 'custom.pt', precision: 'fp32', amp: true, early_stopping_enabled: false, time: 0, patience: 0, imgsz: 640},
  });
  const payload = buildTrainingStartPayload({draft: zeroFalse, target, algorithm, trainingDraftToRequest});
  assert.equal(payload.workers, 0);
  assert.equal(payload.cache, 'False');
  assert.equal(payload.amp, false);
  assert.equal(payload.precision, 'fp32');
  assert.equal(payload.early_stopping_enabled, false);
  assert.equal(payload.time, null);
  const fp16 = baseDraft({trainingMode: 'custom', resource: {strategy: 'manual', batch: 8, workers: 0, cache: false}, config: {model: 'custom.pt', precision: 'fp16', amp: true}});
  assert.equal(buildTrainingStartPayload({draft: fp16, target, algorithm, trainingDraftToRequest}).amp, true);
  const automatic = baseDraft({trainingMode: 'full', config: {model: 'custom.pt'}});
  const automaticPayload = buildTrainingStartPayload({draft: automatic, target, algorithm, trainingDraftToRequest});
  assert.equal(automaticPayload.resource_strategy, 'auto');
  assert.equal(automaticPayload.batch, 8);
  assert.equal(automaticPayload.workers, 12);
  assert.throws(() => buildTrainingStartPayload({
    draft: baseDraft({trainingMode: 'custom', resource: {strategy: 'manual', batch: 8, workers: 0, cache: false}, config: {model: 'custom.pt', imgsz: 16, imgszSource: 'user'}}),
    target, algorithm, trainingDraftToRequest,
  }), /图像尺寸/);
  assert.equal(trainingModePresetFrom('quick', false, null).imgsz, 640);
});

function asDataModule(source, name) {
  const code = ts.transpileModule(source, {compilerOptions: {module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022}}).outputText;
  return 'data:text/javascript;base64,' + Buffer.from(code + '\n//# sourceURL=' + name + '\n//' + Math.random()).toString('base64');
}
async function api(request) {
  globalThis.__clr4TrainingRequest = request;
  const transport = 'const request=(...args)=>globalThis.__clr4TrainingRequest(...args);';
  const iteration = readFileSync('frontend/src/api/training-iteration.ts', 'utf8')
    .replace("import {request} from '../app/http';", transport);
  let source = readFileSync('frontend/src/app/training-api.ts', 'utf8')
    .replace("import {request} from './http';", transport)
    .replace("'../api/training-iteration'", JSON.stringify(asDataModule(iteration, 'training-iteration-clr4.mjs')));
  source = source.replaceAll('../../../static/modules/', pathToFileURL(resolve('static/modules')).href + '/');
  return import(asDataModule(source, 'training-api-clr4.mjs'));
}
function recoveryFixture() {
  const values = new Map();
  globalThis.sessionStorage = {getItem: k => values.get(k) || null, setItem: (k, v) => values.set(k, v), removeItem: k => values.delete(k)};
  const revision = {repository_revision: 1, annotation_revision: 1, usage_revision: 1, negative_pool_revision: 1, negative_confirmation_revision: 1};
  const taskId = 'train_' + 'a'.repeat(32);
  let queryResult = {ok: true, project_id: 'p', algorithm_id: 'a', task_id: taskId, state: 'in_progress', can_clear_pending: false, reuse_task_id: false, message: '仍在处理'};
  let releaseResult = null;
  let queryCalls = 0, releaseCalls = 0, postCalls = 0, releaseError = null;
  const request = async (url, options = {}) => {
    if (String(url).includes('/training-create-recovery/') && String(url).includes('/release')) { releaseCalls++; if (releaseError) throw releaseError; return typeof releaseResult === 'function' ? releaseResult() : releaseResult; }
    if (String(url).includes('/training-create-recovery/')) {
      queryCalls++;
      const requestedTask = decodeURIComponent(String(url).split('/training-create-recovery/')[1].split('/')[0].split('?')[0]);
      const value = typeof queryResult === 'function' ? queryResult(requestedTask) : queryResult;
      if (value instanceof Error) throw value;
      return value;
    }
    if (String(url).endsWith('/train/start')) { postCalls++; return {ok: true, task: {task_id: JSON.parse(options.body).task_id, kind: 'TRAINING', status: 'QUEUED', project_id: 'p', algorithm_id: 'a'}}; }
    if (String(url).endsWith('/algorithms/a')) return {ok: true, algorithm: {id: 'a', source_type: 'local', versions: []}};
    if (String(url).endsWith('/base-resolution')) return {ok: true, project_id: 'p', algorithm_id: 'a', creation_base: {allowed: true, version_id: '', code: '', message: '', solution: ''}};
    if (String(url).includes('/revision')) return revision;
    if (String(url).endsWith('/selection-summary')) {
      let count = 1;
      try {
        const body = JSON.parse(options.body || '{}');
        count = Array.isArray(body.image_ids) ? body.image_ids.length : (body.train_selection_ref ? 2 : 1);
      } catch {}
      return {...revision, requested_count: count, matched_count: count, eligible_count: count, positive_label_codes: ['smoke'], selection_validation: {...revision, requested_count: count, eligible_count: count, excluded_count: 0, unknown_count: 0}};
    }
    if (String(url).endsWith('/compatibility')) return {compatible: true, issue_count: 0, issue_counts: {}, material_revision: 1, annotation_revision: 1};
    throw Object.assign(new Error('unexpected ' + url), {httpStatus: 404});
  };
  const engine = {key: 'yolo_detect'};
  const target = {id: 'cpu', status: 'ready', framework: 'ultralytics', type: 'local', algorithms: [engine], base_models: [{value: 'yolo11n.pt', model_status: 'FOUND'}]};
  const options = {
    projectId: 'p', asset: {id: 'a', source_type: 'local', versions: []}, target, engine,
    devices: [{id: 'cpu', available: true}], draft: createTrainingDraft({algorithmId: 'a', materialIds: ['img'], newLabelCodes: ['smoke'], config: {model: 'yolo11n.pt'}, resource: {device: 'cpu'}}),
    trainSummary: {...revision}, trainRevision: revision,
    expectedBaseIdentity: {projectId: 'p', algorithmId: 'a', versionId: '', digest: '', weightId: '', allowed: true}, stillCurrent: () => true,
  };
  return {taskId, options, request, get queryCalls() {return queryCalls}, get releaseCalls() {return releaseCalls}, get postCalls() {return postCalls},
    setQuery: (value) => {queryResult = value}, setRelease: (value) => {releaseResult = value}, setReleaseError: (value) => {releaseError = value}};
}

test('CL-R4-TRAIN T51/T52 recovery contract keeps receipt for in_progress/unknown and only clears on created', async () => {
  const f = recoveryFixture();
  const service = await api(f.request);
  f.options.draft = createTrainingDraft({...f.options.draft});
  globalThis.fetch = async () => new Response(JSON.stringify({detail: 'lost'}), {status: 503});
  const receipt = {projectId: 'p', algorithmId: 'a', taskId: f.taskId};
  globalThis.sessionStorage.setItem('training-create-pending:p', JSON.stringify(receipt));
  const progress = await service.queryTrainingCreationRecovery('p');
  assert.equal(progress.state, 'in_progress');
  assert.equal(service.pendingTrainingCreation('p').taskId, f.taskId);
  f.setQuery({ok: true, project_id: 'p', algorithm_id: 'a', task_id: f.taskId, state: 'unknown', can_clear_pending: false, reuse_task_id: false, message: '仍未知'});
  const unknown = await service.reconcileTrainingCreation('p');
  assert.equal(unknown.state, 'unknown');
  assert.equal(service.pendingTrainingCreation('p').taskId, f.taskId);
  f.setQuery({ok: true, project_id: 'p', algorithm_id: 'a', task_id: f.taskId, state: 'created', can_clear_pending: true, reuse_task_id: true, message: '已创建', task: {task_id: f.taskId, kind: 'TRAINING', status: 'QUEUED', project_id: 'p', algorithm_id: 'a'}});
  const created = await service.reconcileTrainingCreation('p');
  assert.equal(created.state, 'created');
  assert.equal(created.task.task_id, f.taskId);
  assert.equal(service.pendingTrainingCreation('p'), null);
  assert.equal(f.postCalls, 0);
});

test('CL-R4-TRAIN T53/T54/T55/T56/T57 not_created requires release; release clears only on released and never posts training', async () => {
  const f = recoveryFixture();
  const service = await api(f.request);
  const receipt = {projectId: 'p', algorithmId: 'a', taskId: f.taskId};
  globalThis.sessionStorage.setItem('training-create-pending:p', JSON.stringify(receipt));
  f.setQuery({ok: true, project_id: 'p', algorithm_id: 'a', task_id: f.taskId, state: 'not_created', can_clear_pending: false, release_required: true, reuse_task_id: false, message: '必须解除'});
  const notCreated = await service.reconcileTrainingCreation('p');
  assert.equal(notCreated.state, 'not_created');
  assert.equal(notCreated.releaseRequired, true);
  assert.equal(service.pendingTrainingCreation('p').taskId, f.taskId);
  const lost = Object.assign(new Error('response lost'), {outcome: 'UNKNOWN'});
  f.setReleaseError(lost);
  await assert.rejects(service.releaseTrainingCreationIdentity('p'), /response lost/);
  assert.equal(service.pendingTrainingCreation('p').taskId, f.taskId);
  assert.equal(f.releaseCalls, 1);
  assert.equal(f.postCalls, 0);
  f.setReleaseError(null);
  f.setRelease({ok: true, project_id: 'p', algorithm_id: 'a', task_id: f.taskId, state: 'released', can_clear_pending: true, reuse_task_id: false, message: '已解除'});
  const released = await service.releaseTrainingCreationIdentity('p');
  assert.equal(released.state, 'released');
  assert.equal(service.pendingTrainingCreation('p'), null);
  assert.equal(f.postCalls, 0);
  // release returning in_progress/deleted protection never clears
  globalThis.sessionStorage.setItem('training-create-pending:p', JSON.stringify({...receipt, taskId: 'train_' + 'b'.repeat(32)}));
  f.setRelease({ok: true, project_id: 'p', algorithm_id: 'a', task_id: 'train_' + 'b'.repeat(32), state: 'in_progress', can_clear_pending: false, reuse_task_id: false, message: '准备仍活动'});
  const blocked = await service.releaseTrainingCreationIdentity('p');
  assert.equal(blocked.state, 'in_progress');
  assert.ok(service.pendingTrainingCreation('p'));
  // T55: if the original task appears during release, recover it without creating another task.
  const createdTaskId = 'train_' + 'c'.repeat(32);
  globalThis.sessionStorage.setItem('training-create-pending:p', JSON.stringify({...receipt, taskId: createdTaskId}));
  f.setRelease({ok: true, project_id: 'p', algorithm_id: 'a', task_id: createdTaskId, state: 'created', can_clear_pending: true, reuse_task_id: true, message: '训练任务已创建', task: {task_id: createdTaskId, kind: 'TRAINING', status: 'QUEUED', project_id: 'p', algorithm_id: 'a'}});
  const createdDuringRelease = await service.releaseTrainingCreationIdentity('p');
  assert.equal(createdDuringRelease.state, 'created');
  assert.equal(createdDuringRelease.task.task_id, createdTaskId);
  assert.equal(service.pendingTrainingCreation('p'), null);
  assert.equal(f.postCalls, 0);
});

test('CL-R4-TRAIN T61/T63/T64/T65/T66 inherited and explicit image sizes stay truthful across modes', () => {
  const preset = (mode, hasPrevious = true) => mode === 'custom' ? null : trainingModePresetFrom(mode, hasPrevious, null);
  const inherited = createTrainingDraft({
    algorithmId: 'a', materialIds: ['img-1'], newLabelCodes: ['smoke'],
    trainingMode: 'quick', imgszSource: 'inherited',
    config: {model: 'custom.pt', imgsz: 800, precision: 'fp32', amp: false},
  });
  for (const mode of ['quick', 'complex', 'custom', 'full']) {
    const draft = createTrainingDraft({...inherited, trainingMode: mode});
    const activePreset = preset(mode, true);
    assert.equal(trainingEffectiveImgsz({draft, preset: activePreset, algorithm}), 800);
    const payload = buildTrainingStartPayload({draft, target, algorithm, trainingDraftToRequest});
    assert.equal(payload.training_mode, mode);
    assert.equal(payload.imgsz, 800);
    assert.equal(payload.precision, 'fp32');
    assert.equal(payload.amp, false);
  }
  // T63 user explicit 640 beats inherited 800 and the full preset 800.
  const user640 = createTrainingDraft({...inherited, imgszSource: 'user', config: {...inherited.config, imgsz: 640}});
  assert.equal(trainingEffectiveImgsz({draft: user640, preset: preset('full', true), algorithm}), 640);
  assert.equal(buildTrainingStartPayload({draft: user640, target, algorithm, trainingDraftToRequest}).imgsz, 640);
  // T64 960 changed back to 640 remains explicit user intent even with full preset 800.
  const changedBack = createTrainingDraft({...user640, config: {...user640.config, imgsz: 640}});
  assert.equal(changedBack.imgszSource, 'user');
  assert.equal(buildTrainingStartPayload({draft: changedBack, target, algorithm, trainingDraftToRequest}).imgsz, 640);
  // T65 without inheritance and without a manual value, follow the active server/built-in preset.
  const fresh = createTrainingDraft({
    algorithmId: 'a', materialIds: ['img-1'], newLabelCodes: ['smoke'],
    trainingMode: 'quick', imgszSource: 'default', config: {model: 'custom.pt'},
  });
  assert.equal(trainingEffectiveImgsz({draft: fresh, preset: preset('quick', false), algorithm}), 640);
  const serverQuick = {modes: {quick: {first: {epochs: 11, imgsz: 544}, iteration: {epochs: 7, imgsz: 576}}}};
  const serverPreset = trainingModePresetFrom('quick', false, serverQuick);
  assert.equal(buildTrainingStartPayload({draft: fresh, target, algorithm, trainingDraftToRequest, serverPresets: serverQuick}).imgsz, 544);
  assert.equal(trainingEffectiveImgsz({draft: fresh, preset: serverPreset, algorithm}), 544);
  // T66 custom mode with inheritance: the inherited value is the real reset default, not the old user value.
  const customManual = createTrainingDraft({
    algorithmId: 'a', materialIds: ['img-1'], newLabelCodes: ['smoke'],
    trainingMode: 'custom', imgszSource: 'user',
    resource: {strategy: 'manual', batch: 8, workers: 0, cache: false},
    config: {model: 'custom.pt', imgsz: 960},
  });
  assert.equal(buildTrainingStartPayload({draft: customManual, target, algorithm, trainingDraftToRequest}).imgsz, 960);
  const resetInherited = createTrainingDraft({...customManual, imgszSource: 'inherited', config: {...customManual.config, imgsz: 800}});
  assert.equal(trainingEffectiveImgsz({draft: resetInherited, preset: null, algorithm}), 800);
  assert.equal(trainingImgszSourceLabel(resetInherited.imgszSource), '继承基座');
});

test('CL-R4-TRAIN T67 explicit illegal image sizes fail closed instead of silently falling back', () => {
  const invalid = [null, undefined, '', 0, -10, 640.5, Number.NaN, 'not-a-number', 16, 4097];
  for (const value of invalid) {
    const draft = createTrainingDraft({
      algorithmId: 'a', materialIds: ['img-1'], newLabelCodes: ['smoke'],
      trainingMode: 'custom', imgszSource: 'user',
      resource: {strategy: 'manual', batch: 8, workers: 0, cache: false},
      config: {model: 'custom.pt', imgsz: value},
    });
    assert.throws(() => trainingEffectiveImgsz({draft, preset: null, algorithm}), /图像尺寸/);
    assert.throws(() => buildTrainingStartPayload({draft, target, algorithm, trainingDraftToRequest}), /图像尺寸/);
  }
  for (const value of [640, 800, 960]) {
    const draft = createTrainingDraft({
      algorithmId: 'a', materialIds: ['img-1'], newLabelCodes: ['smoke'],
      trainingMode: 'custom', imgszSource: 'user',
      resource: {strategy: 'manual', batch: 8, workers: 0, cache: false},
      config: {model: 'custom.pt', imgsz: value},
    });
    assert.equal(buildTrainingStartPayload({draft, target, algorithm, trainingDraftToRequest}).imgsz, value);
  }
  const oldIllegal = createTrainingDraft({
    algorithmId: 'a', materialIds: ['img-1'], newLabelCodes: ['smoke'],
    trainingMode: 'custom', resource: {strategy: 'manual', batch: 8, workers: 0, cache: false},
    config: {model: 'custom.pt', imgsz: 0},
  });
  assert.equal(oldIllegal.imgszSource, 'unknown');
  assert.throws(() => trainingEffectiveImgsz({draft: oldIllegal, preset: null, algorithm}), /图像尺寸/);
  const userIllegalWithPreset = createTrainingDraft({
    algorithmId: 'a', materialIds: ['img-1'], newLabelCodes: ['smoke'],
    trainingMode: 'quick', imgszSource: 'user', config: {model: 'custom.pt', imgsz: 640.5},
  });
  assert.throws(() => trainingEffectiveImgsz({
    draft: userIllegalWithPreset, preset: trainingModePresetFrom('quick', false, null), algorithm,
  }), /图像尺寸/);
});

test('CL-R4-TRAIN T58/T59 identity mismatch and malformed recovery response keep receipt', async () => {
  const f = recoveryFixture();
  const baseRequest = f.request;
  const legacyWouldClear = async (url, options) => {
    if (String(url).includes('/tasks/')) return {task: {task_id: f.taskId, kind: 'TRAINING', status: 'QUEUED', project_id: 'p', algorithm_id: 'a'}};
    return baseRequest(url, options);
  };
  const service = await api(legacyWouldClear);
  globalThis.sessionStorage.setItem('training-create-pending:p', JSON.stringify({projectId: 'p', algorithmId: 'a', taskId: f.taskId}));
  f.setQuery({ok: true, project_id: 'p', algorithm_id: 'other', task_id: f.taskId, state: 'created', can_clear_pending: true, task: {}});
  await assert.rejects(service.queryTrainingCreationRecovery('p'), /身份不一致/);
  assert.equal(service.pendingTrainingCreation('p').taskId, f.taskId);
  f.setQuery({ok: true, project_id: 'p', algorithm_id: 'a', task_id: f.taskId, state: 'created', can_clear_pending: true, task: null});
  await assert.rejects(service.queryTrainingCreationRecovery('p'), /缺少任务身份/);
  assert.equal(service.pendingTrainingCreation('p').taskId, f.taskId);
  f.setQuery({ok: true, project_id: 'p', algorithm_id: 'a', task_id: f.taskId, state: 'surprise'});
  await assert.rejects(service.queryTrainingCreationRecovery('p'), /状态无效/);
  assert.ok(service.pendingTrainingCreation('p'));
});

test('CL-R4-TRAIN T60 an in-flight old recovery result cannot clear a newly replaced receipt', async () => {
  const f = recoveryFixture();
  let resolveLegacy;
  const transport = async (url, options = {}) => {
    if (String(url).includes('/training-create-recovery/')) {
      return new Promise(resolve => { resolveLegacy = resolve; });
    }
    return f.request(url, options);
  };
  const service = await api(transport);
  globalThis.sessionStorage.setItem('training-create-pending:p', JSON.stringify({projectId: 'p', algorithmId: 'a', taskId: f.taskId}));
  const pending = service.reconcileTrainingCreation('p');
  const replacement = 'train_' + 'b'.repeat(32);
  globalThis.sessionStorage.setItem('training-create-pending:p', JSON.stringify({projectId: 'p', algorithmId: 'a', taskId: replacement}));
  resolveLegacy({ok: true, project_id: 'p', algorithm_id: 'a', task_id: f.taskId, state: 'created', can_clear_pending: true, reuse_task_id: true, task: {task_id: f.taskId, kind: 'TRAINING', status: 'QUEUED', project_id: 'p', algorithm_id: 'a'}});
  const old = await pending;
  assert.equal(old.state, 'created');
  assert.equal(JSON.parse(globalThis.sessionStorage.getItem('training-create-pending:p')).taskId, replacement);
});

function submitRecoveryFixture({status = 503, body = null, onStart = null, networkError = false} = {}) {
  const f = recoveryFixture();
  f.options.draft = createTrainingDraft({...f.options.draft, materialIds: ['img-1', 'img-2']});
  let fetchPosts = 0;
  globalThis.fetch = async (url, init = {}) => {
    if (String(url).endsWith('/train/start')) {
      fetchPosts++;
      const payload = JSON.parse(String(init.body || '{}'));
      if (onStart) await onStart(payload);
      if (networkError) throw new TypeError('network response lost');
      if (status >= 200 && status < 300) {
        return new Response(JSON.stringify({ok: true, task: {
          task_id: payload.task_id, kind: 'TRAINING', task_type: 'TRAINING',
          status: 'QUEUED', project_id: 'p', algorithm_id: 'a',
        }}), {status});
      }
      return new Response(JSON.stringify(body || {detail: '网关响应丢失'}), {status});
    }
    throw new Error('unexpected fetch ' + url);
  };
  Object.defineProperty(f, 'fetchPosts', {get: () => fetchPosts});
  return f;
}

test('CL-R4-TRAIN T68/T69/T70 submit 503 auto recovery never treats deleted/released as created and recovers real created task', async () => {
  for (const [state, message] of [['deleted', '原训练任务已删除'], ['released', '原创建身份已解除']]) {
    const f = submitRecoveryFixture();
    const service = await api(f.request);
    f.setQuery(taskId => ({ok: true, project_id: 'p', algorithm_id: 'a', task_id: taskId, state, can_clear_pending: true, reuse_task_id: false, message}));
    await assert.rejects(service.submitNativeTraining(f.options), new RegExp(message));
    assert.equal(f.fetchPosts, 1);
    assert.equal(f.queryCalls, 1);
    assert.equal(f.releaseCalls, 0);
    assert.equal(f.postCalls, 0);
    assert.equal(service.pendingTrainingCreation('p'), null);
    assert.equal(globalThis.sessionStorage.getItem('training-create-pending:p'), null);
  }
  const f = submitRecoveryFixture();
  const service = await api(f.request);
  let recoveredTask = '';
  f.setQuery(taskId => {
    recoveredTask = taskId;
    return {ok: true, project_id: 'p', algorithm_id: 'a', task_id: taskId, state: 'created', can_clear_pending: true, reuse_task_id: true, message: '训练任务已创建',
      task: {task_id: taskId, kind: 'TRAINING', task_type: 'TRAINING', status: 'QUEUED', project_id: 'p', algorithm_id: 'a'}};
  });
  const task = await service.submitNativeTraining(f.options);
  assert.equal(task.task_id, recoveredTask);
  assert.equal(f.fetchPosts, 1);
  assert.equal(f.queryCalls, 1);
  assert.equal(service.pendingTrainingCreation('p'), null);
});

test('CL-R4-TRAIN T71/T72/T73 lost release response re-queries and applies only verified state cleanup', async () => {
  let f = recoveryFixture();
  let service = await api(f.request);
  const receipt = {projectId: 'p', algorithmId: 'a', taskId: f.taskId};
  globalThis.sessionStorage.setItem('training-create-pending:p', JSON.stringify(receipt));
  f.setReleaseError(Object.assign(new Error('response lost'), {outcome: 'UNKNOWN'}));
  f.setQuery({ok: true, project_id: 'p', algorithm_id: 'a', task_id: f.taskId, state: 'deleted', can_clear_pending: true, reuse_task_id: false, message: '原任务已删除，可重新创建'});
  await assert.rejects(service.releaseTrainingCreationIdentity('p'), /response lost/);
  assert.ok(service.pendingTrainingCreation('p'));
  assert.ok(globalThis.sessionStorage.getItem('training-create-pending:p'));
  const deleted = await service.reconcileTrainingCreation('p');
  assert.equal(deleted.state, 'deleted');
  assert.equal(deleted.receiptCurrent, true);
  assert.equal(deleted.receiptCleared, true);
  assert.equal(service.pendingTrainingCreation('p'), null);
  assert.equal(globalThis.sessionStorage.getItem('training-create-pending:p'), null);
  assert.equal(f.releaseCalls, 1);
  assert.equal(f.postCalls, 0);

  f = recoveryFixture();
  service = await api(f.request);
  globalThis.sessionStorage.setItem('training-create-pending:p', JSON.stringify(receipt));
  f.setReleaseError(new Error('response lost'));
  f.setQuery({ok: true, project_id: 'p', algorithm_id: 'a', task_id: f.taskId, state: 'created', can_clear_pending: true, reuse_task_id: true, message: '训练任务已创建',
    task: {task_id: f.taskId, kind: 'TRAINING', task_type: 'TRAINING', status: 'QUEUED', project_id: 'p', algorithm_id: 'a'}});
  await assert.rejects(service.releaseTrainingCreationIdentity('p'), /response lost/);
  const created = await service.reconcileTrainingCreation('p');
  assert.equal(created.state, 'created');
  assert.equal(created.task.task_id, f.taskId);
  assert.equal(created.receiptCleared, true);
  assert.equal(service.pendingTrainingCreation('p'), null);
  assert.equal(f.releaseCalls, 1);

  f = recoveryFixture();
  service = await api(f.request);
  globalThis.sessionStorage.setItem('training-create-pending:p', JSON.stringify(receipt));
  f.setReleaseError(new Error('response lost'));
  f.setQuery({ok: true, project_id: 'p', algorithm_id: 'a', task_id: f.taskId, state: 'in_progress', can_clear_pending: false, reuse_task_id: false, message: '仍在处理'});
  await assert.rejects(service.releaseTrainingCreationIdentity('p'), /response lost/);
  const still = await service.reconcileTrainingCreation('p');
  assert.equal(still.state, 'in_progress');
  assert.equal(still.receiptCleared, false);
  assert.equal(still.receiptCurrent, true);
  assert.ok(service.pendingTrainingCreation('p'));
  assert.ok(globalThis.sessionStorage.getItem('training-create-pending:p'));
  assert.equal(f.releaseCalls, 1);
  assert.equal(f.postCalls, 0);
});

test('CL-R4-TRAIN T74 old in-flight release result cannot unlock or clear a newly replaced receipt', async () => {
  const f = recoveryFixture();
  let resolveRelease;
  const transport = async (url, options = {}) => {
    if (String(url).includes('/training-create-recovery/') && String(url).includes('/release')) {
      return new Promise(resolve => { resolveRelease = resolve; });
    }
    return f.request(url, options);
  };
  const service = await api(transport);
  const oldReceipt = {projectId: 'p', algorithmId: 'a', taskId: f.taskId};
  const replacement = {projectId: 'p', algorithmId: 'a', taskId: 'train_' + 'b'.repeat(32)};
  globalThis.sessionStorage.setItem('training-create-pending:p', JSON.stringify(oldReceipt));
  const pendingRelease = service.releaseTrainingCreationIdentity('p');
  globalThis.sessionStorage.setItem('training-create-pending:p', JSON.stringify(replacement));
  resolveRelease({ok: true, project_id: 'p', algorithm_id: 'a', task_id: f.taskId, state: 'released', can_clear_pending: true, reuse_task_id: false, message: '已解除'});
  const stale = await pendingRelease;
  assert.equal(stale.state, 'released');
  assert.equal(stale.receiptCurrent, false);
  assert.equal(stale.receiptCleared, false);
  assert.equal(JSON.parse(globalThis.sessionStorage.getItem('training-create-pending:p')).taskId, replacement.taskId);
});

test('CL-R4-TRAIN T75 retired continue-training source task identity cannot be reused for a new create', async () => {
  const f = submitRecoveryFixture();
  const baseRequest = f.request;
  const sourceTaskId = 'train_' + 'f'.repeat(24);
  const iterationReport = {
    ok: true, project_id: 'p', algorithm_id: 'a', version_id: 'prior', current_version_id: 'prior',
    model_sha256: 'b'.repeat(64), evaluation_id: 'c'.repeat(64),
    decision: {decision_id: 'd'.repeat(64), decision: 'continue_training'},
    action: {
      action_id: 'e'.repeat(64), action: 'continue_training', status: 'confirmed', automatic_execution: false,
      source: {decision_id: 'd'.repeat(64), evaluation_id: 'c'.repeat(64), algorithm_id: 'a', version_id: 'prior', dataset_revision_id: '', snapshot_id: 'snap'},
      training_draft: {task_id: sourceTaskId},
    },
    candidate_set: null,
  };
  const request = async (url, options = {}) => {
    if (String(url).includes('/evaluation/report')) return iterationReport;
    if (String(url).endsWith('/base-resolution')) return {ok: true, project_id: 'p', algorithm_id: 'a', creation_base: {allowed: true, version_id: 'prior', code: '', message: '', solution: ''}};
    return baseRequest(url, options);
  };
  f.setQuery(taskId => taskId === sourceTaskId
    ? {ok: true, project_id: 'p', algorithm_id: 'a', task_id: taskId, state: 'deleted', can_clear_pending: true, reuse_task_id: false, message: '原继续训练任务身份已退役'}
    : {ok: true, project_id: 'p', algorithm_id: 'a', task_id: taskId, state: 'not_created', can_clear_pending: false, release_required: true, reuse_task_id: false, message: '未创建'});
  f.options.asset = {...f.options.asset, versions: [{id: 'prior', version_id: 'prior', training_status: 'succeeded', artifact_verified: true, trainable: true}]};
  f.options.expectedBaseIdentity = {...f.options.expectedBaseIdentity, versionId: 'prior'};
  f.options.source = {projectId: 'p', algorithmId: 'a', versionId: 'prior', actionId: 'e'.repeat(64), evaluationId: 'c'.repeat(64), candidateSetId: ''};
  f.options.draft = createTrainingDraft({...f.options.draft, baseVersionId: 'prior', materialIds: ['img-1', 'img-2']});
  const service = await api(request);
  await assert.rejects(service.submitNativeTraining(f.options), /退役|删除/);
  assert.equal(f.fetchPosts, 0);
  assert.equal(f.postCalls, 0);
});

const replacementReceipt = {projectId: 'p', algorithmId: 'a', taskId: 'train_' + 'b'.repeat(32)};
const replacementRaw = JSON.stringify(replacementReceipt);

test('CL-R4-TRAIN T81/T82 stale deleted/released recovery cannot delete a replacement receipt', async () => {
  for (const [state, message] of [['deleted', '原训练任务已删除'], ['released', '原创建身份已解除']]) {
    const f = submitRecoveryFixture();
    const service = await api(f.request);
    let replaced = false;
    f.setQuery(taskId => {
      if (!replaced) {
        replaced = true;
        globalThis.sessionStorage.setItem('training-create-pending:p', replacementRaw);
      }
      return {ok: true, project_id: 'p', algorithm_id: 'a', task_id: taskId, state, can_clear_pending: true, reuse_task_id: false, message};
    });
    let failure = null;
    try { await service.submitNativeTraining(f.options); } catch (error) { failure = error; }
    assert.ok(failure);
    assert.doesNotMatch(failure.message, new RegExp(message));
    assert.equal(f.fetchPosts, 1);
    assert.equal(f.queryCalls, 1);
    assert.equal(globalThis.sessionStorage.getItem('training-create-pending:p'), replacementRaw);
    assert.equal(service.pendingTrainingCreation('p').taskId, replacementReceipt.taskId);
  }
});

test('CL-R4-TRAIN T83 stale created recovery cannot switch current state to the old task', async () => {
  const f = submitRecoveryFixture();
  const service = await api(f.request);
  let replaced = false;
  f.setQuery(taskId => {
    if (!replaced) {
      replaced = true;
      globalThis.sessionStorage.setItem('training-create-pending:p', replacementRaw);
    }
    return {ok: true, project_id: 'p', algorithm_id: 'a', task_id: taskId, state: 'created', can_clear_pending: true, reuse_task_id: true, message: '训练任务已创建',
      task: {task_id: taskId, kind: 'TRAINING', task_type: 'TRAINING', status: 'QUEUED', project_id: 'p', algorithm_id: 'a'}};
  });
  let result = null, failure = null;
  try { result = await service.submitNativeTraining(f.options); } catch (error) { failure = error; }
  assert.equal(result, null);
  assert.ok(failure);
  assert.equal(globalThis.sessionStorage.getItem('training-create-pending:p'), replacementRaw);
  assert.equal(service.pendingTrainingCreation('p').taskId, replacementReceipt.taskId);
});

test('CL-R4-TRAIN T84 a successful old POST cannot clear a replacement receipt', async () => {
  const f = submitRecoveryFixture({
    status: 202,
    onStart: () => globalThis.sessionStorage.setItem('training-create-pending:p', replacementRaw),
  });
  const service = await api(f.request);
  let result = null, failure = null;
  try { result = await service.submitNativeTraining(f.options); } catch (error) { failure = error; }
  assert.equal(result, null);
  assert.ok(failure);
  assert.match(failure.message, /回执|核验/);
  assert.equal(globalThis.sessionStorage.getItem('training-create-pending:p'), replacementRaw);
  assert.equal(service.pendingTrainingCreation('p').taskId, replacementReceipt.taskId);
});

test('CL-R4-TRAIN T85 definite rejection cannot clear a replacement receipt', async () => {
  const f = submitRecoveryFixture({
    status: 422,
    body: {detail: '素材资格已变化'},
    onStart: () => globalThis.sessionStorage.setItem('training-create-pending:p', replacementRaw),
  });
  const service = await api(f.request);
  await assert.rejects(service.submitNativeTraining(f.options), /素材资格已变化/);
  assert.equal(globalThis.sessionStorage.getItem('training-create-pending:p'), replacementRaw);
  assert.equal(service.pendingTrainingCreation('p').taskId, replacementReceipt.taskId);
});

test('CL-R4-TRAIN T86 matching memory and persistent receipts still recover and clear normally', async () => {
  const f = submitRecoveryFixture();
  const service = await api(f.request);
  let recoveredTask = '';
  f.setQuery(taskId => {
    recoveredTask = taskId;
    return {ok: true, project_id: 'p', algorithm_id: 'a', task_id: taskId, state: 'created', can_clear_pending: true, reuse_task_id: true, message: '训练任务已创建',
      task: {task_id: taskId, kind: 'TRAINING', task_type: 'TRAINING', status: 'QUEUED', project_id: 'p', algorithm_id: 'a'}};
  });
  const task = await service.submitNativeTraining(f.options);
  assert.equal(task.task_id, recoveredTask);
  assert.equal(service.pendingTrainingCreation('p'), null);
  assert.equal(globalThis.sessionStorage.getItem('training-create-pending:p'), null);

  const g = submitRecoveryFixture();
  const second = await api(g.request);
  g.setQuery(taskId => ({ok: true, project_id: 'p', algorithm_id: 'a', task_id: taskId, state: 'deleted', can_clear_pending: true, reuse_task_id: false, message: '原训练任务已删除'}));
  await assert.rejects(second.submitNativeTraining(g.options), /原训练任务已删除/);
  assert.equal(second.pendingTrainingCreation('p'), null);
  assert.equal(globalThis.sessionStorage.getItem('training-create-pending:p'), null);
});

test('CL-R4-TRAIN T87 memory/persistent mismatch, corrupt/read failure and cleanup failure stay blocked', async () => {
  // memory A, persistent empty
  let f = submitRecoveryFixture({onStart: () => globalThis.sessionStorage.removeItem('training-create-pending:p')});
  let service = await api(f.request);
  await assert.rejects(service.submitNativeTraining(f.options));
  assert.throws(() => service.pendingTrainingCreation('p'), /不一致|不可读取|核验/);
  await assert.rejects(service.submitNativeTraining(f.options));
  assert.equal(f.fetchPosts, 1);

  // memory A, persistent corrupt
  f = submitRecoveryFixture({onStart: () => globalThis.sessionStorage.setItem('training-create-pending:p', '{broken')});
  service = await api(f.request);
  await assert.rejects(service.submitNativeTraining(f.options));
  assert.throws(() => service.pendingTrainingCreation('p'), /不一致|不可读取|核验/);
  assert.equal(globalThis.sessionStorage.getItem('training-create-pending:p'), '{broken');

  // memory A, persistent read failure
  f = submitRecoveryFixture({onStart: () => { globalThis.sessionStorage.getItem = () => { throw new Error('denied read'); }; }});
  service = await api(f.request);
  await assert.rejects(service.submitNativeTraining(f.options));
  assert.throws(() => service.pendingTrainingCreation('p'), /不一致|不可读取|核验/);

  // memory A, persistent deletion failure
  f = submitRecoveryFixture();
  service = await api(f.request);
  let expectedA = '';
  f.setQuery(taskId => {
    expectedA = taskId;
    return {ok: true, project_id: 'p', algorithm_id: 'a', task_id: taskId, state: 'deleted', can_clear_pending: true, reuse_task_id: false, message: '原训练任务已删除'};
  });
  globalThis.sessionStorage.removeItem = () => { throw new Error('denied remove'); };
  await assert.rejects(service.submitNativeTraining(f.options), /待核验|清理失败|原回执/);
  assert.equal(service.pendingTrainingCreation('p').taskId, expectedA);
  assert.equal(JSON.parse(globalThis.sessionStorage.getItem('training-create-pending:p')).taskId, expectedA);
  await assert.rejects(service.submitNativeTraining(f.options));
  assert.equal(f.fetchPosts, 1);

  // fresh module, memory empty, persistent corrupt
  const g = recoveryFixture();
  const fresh = await api(g.request);
  globalThis.sessionStorage.setItem('training-create-pending:p', '{broken');
  assert.throws(() => fresh.pendingTrainingCreation('p'), /不可读取|核验/);

  // actor/scope keys are isolated and scope metadata mismatch cannot clear another scope
  const scoped = recoveryFixture();
  const scopedService = await api(scoped.request);
  const keyA = 'training-create-pending:scope-A';
  const keyB = 'training-create-pending:scope-B';
  globalThis.sessionStorage.setItem(keyA, JSON.stringify({...replacementReceipt, taskId: scoped.taskId, scope: 'scope-A'}));
  globalThis.sessionStorage.setItem(keyB, JSON.stringify({...replacementReceipt, scope: 'scope-B'}));
  scoped.setQuery({ok: true, project_id: 'p', algorithm_id: 'a', task_id: scoped.taskId, state: 'deleted', can_clear_pending: true, reuse_task_id: false, message: '原任务已删除'});
  const cleared = await scopedService.reconcileTrainingCreation('p', undefined, 'scope-A');
  assert.equal(cleared.receiptCurrent, true);
  assert.equal(cleared.receiptCleared, true);
  assert.equal(globalThis.sessionStorage.getItem(keyA), null);
  assert.equal(JSON.parse(globalThis.sessionStorage.getItem(keyB)).scope, 'scope-B');
});

test('CL-R4-TRAIN T88 fresh module with empty memory recovers from persisted receipt', async () => {
  const f = recoveryFixture();
  globalThis.sessionStorage.setItem('training-create-pending:p', JSON.stringify({projectId: 'p', algorithmId: 'a', taskId: f.taskId}));
  const freshService = await api(f.request);
  f.setQuery({ok: true, project_id: 'p', algorithm_id: 'a', task_id: f.taskId, state: 'created', can_clear_pending: true, reuse_task_id: true, message: '训练任务已创建',
    task: {task_id: f.taskId, kind: 'TRAINING', task_type: 'TRAINING', status: 'QUEUED', project_id: 'p', algorithm_id: 'a'}});
  const result = await freshService.reconcileTrainingCreation('p');
  assert.equal(result.receiptCurrent, true);
  assert.equal(result.receiptCleared, true);
  assert.equal(result.task.task_id, f.taskId);
  assert.equal(freshService.pendingTrainingCreation('p'), null);
  assert.equal(globalThis.sessionStorage.getItem('training-create-pending:p'), null);
});

test('CL-R4-FINAL-01 A POST A in flight receipt replaced by B; A 503; created B is never queried or returned', async () => {
  const f = submitRecoveryFixture({
    onStart: () => globalThis.sessionStorage.setItem('training-create-pending:p', replacementRaw),
  });
  const service = await api(f.request);
  const queried = [];
  f.setQuery(taskId => {
    queried.push(taskId);
    return {ok: true, project_id: 'p', algorithm_id: 'a', task_id: taskId, state: 'created', can_clear_pending: true, reuse_task_id: true, message: '训练任务已创建',
      task: {task_id: taskId, kind: 'TRAINING', task_type: 'TRAINING', status: 'QUEUED', project_id: 'p', algorithm_id: 'a'}};
  });
  let result = null, failure = null;
  try { result = await service.submitNativeTraining(f.options); } catch (error) { failure = error; }
  assert.equal(result, null);
  assert.ok(failure);
  assert.match(failure.message, /回执已变化|核验当前待处理/);
  assert.equal(f.fetchPosts, 1);
  assert.equal(f.postCalls, 0);
  assert.equal(f.releaseCalls, 0);
  assert.equal(f.queryCalls, 0);
  assert.deepEqual(queried, []);
  assert.equal(globalThis.sessionStorage.getItem('training-create-pending:p'), replacementRaw);
  assert.equal(service.pendingTrainingCreation('p').taskId, replacementReceipt.taskId);
});

test('CL-R4-FINAL-01 B POST A in flight receipt replaced by B; A 503; deleted B is never queried, used or cleared', async () => {
  const f = submitRecoveryFixture({
    onStart: () => globalThis.sessionStorage.setItem('training-create-pending:p', replacementRaw),
  });
  const service = await api(f.request);
  const queried = [];
  f.setQuery(taskId => {
    queried.push(taskId);
    return {ok: true, project_id: 'p', algorithm_id: 'a', task_id: taskId, state: 'deleted', can_clear_pending: true, reuse_task_id: false, message: '原训练任务已删除'};
  });
  let failure = null;
  try { await service.submitNativeTraining(f.options); } catch (error) { failure = error; }
  assert.ok(failure);
  assert.doesNotMatch(failure.message, /原训练任务已删除/);
  assert.match(failure.message, /回执已变化|核验当前待处理/);
  assert.equal(f.fetchPosts, 1);
  assert.equal(f.postCalls, 0);
  assert.equal(f.releaseCalls, 0);
  assert.equal(f.queryCalls, 0);
  assert.deepEqual(queried, []);
  assert.equal(globalThis.sessionStorage.getItem('training-create-pending:p'), replacementRaw);
  assert.equal(service.pendingTrainingCreation('p').taskId, replacementReceipt.taskId);
});

test('CL-R4-FINAL-01 C POST A in flight receipt replaced by B; A network exception never queries B or clears it', async () => {
  const f = submitRecoveryFixture({
    networkError: true,
    onStart: () => globalThis.sessionStorage.setItem('training-create-pending:p', replacementRaw),
  });
  const service = await api(f.request);
  const queried = [];
  f.setQuery(taskId => {
    queried.push(taskId);
    return {ok: true, project_id: 'p', algorithm_id: 'a', task_id: taskId, state: 'created', can_clear_pending: true, reuse_task_id: true, message: '训练任务已创建',
      task: {task_id: taskId, kind: 'TRAINING', task_type: 'TRAINING', status: 'QUEUED', project_id: 'p', algorithm_id: 'a'}};
  });
  let result = null, failure = null;
  try { result = await service.submitNativeTraining(f.options); } catch (error) { failure = error; }
  assert.equal(result, null);
  assert.ok(failure);
  assert.match(failure.message, /回执已变化|核验当前待处理/);
  assert.equal(f.fetchPosts, 1);
  assert.equal(f.postCalls, 0);
  assert.equal(f.releaseCalls, 0);
  assert.equal(f.queryCalls, 0);
  assert.deepEqual(queried, []);
  assert.equal(globalThis.sessionStorage.getItem('training-create-pending:p'), replacementRaw);
  assert.equal(service.pendingTrainingCreation('p').taskId, replacementReceipt.taskId);
});

test('CL-R4-FINAL-01 D POST A in flight original receipt cleared; A 503 stays blocked without recovery or release', async () => {
  const f = submitRecoveryFixture({
    onStart: () => globalThis.sessionStorage.removeItem('training-create-pending:p'),
  });
  const service = await api(f.request);
  const queried = [];
  f.setQuery(taskId => {
    queried.push(taskId);
    return {ok: true, project_id: 'p', algorithm_id: 'a', task_id: taskId, state: 'created', can_clear_pending: true, reuse_task_id: true, message: '训练任务已创建',
      task: {task_id: taskId, kind: 'TRAINING', task_type: 'TRAINING', status: 'QUEUED', project_id: 'p', algorithm_id: 'a'}};
  });
  let failure = null;
  try { await service.submitNativeTraining(f.options); } catch (error) { failure = error; }
  assert.ok(failure);
  assert.match(failure.message, /回执已变化|核验当前待处理/);
  assert.equal(f.fetchPosts, 1);
  assert.equal(f.postCalls, 0);
  assert.equal(f.releaseCalls, 0);
  assert.equal(f.queryCalls, 0);
  assert.deepEqual(queried, []);
  assert.equal(globalThis.sessionStorage.getItem('training-create-pending:p'), null);
  assert.throws(() => service.pendingTrainingCreation('p'), /不一致|不可读取|核验/);
});

test('CL-R4-FINAL-01 E original A unchanged still auto-recovers created A after 503', async () => {
  const f = submitRecoveryFixture();
  const service = await api(f.request);
  const queried = [];
  let expectedA = '';
  f.setQuery(taskId => {
    queried.push(taskId);
    expectedA = taskId;
    return {ok: true, project_id: 'p', algorithm_id: 'a', task_id: taskId, state: 'created', can_clear_pending: true, reuse_task_id: true, message: '训练任务已创建',
      task: {task_id: taskId, kind: 'TRAINING', task_type: 'TRAINING', status: 'QUEUED', project_id: 'p', algorithm_id: 'a'}};
  });
  const task = await service.submitNativeTraining(f.options);
  assert.equal(task.task_id, expectedA);
  assert.deepEqual(queried, [expectedA]);
  assert.equal(f.fetchPosts, 1);
  assert.equal(f.queryCalls, 1);
  assert.equal(f.postCalls, 0);
  assert.equal(f.releaseCalls, 0);
  assert.equal(service.pendingTrainingCreation('p'), null);
  assert.equal(globalThis.sessionStorage.getItem('training-create-pending:p'), null);
});

test('CL-R4-FINAL-01 F recovery GET A already in flight when receipt changes to B keeps prior GET-in-flight protection', async () => {
  const f = submitRecoveryFixture();
  const service = await api(f.request);
  const queried = [];
  let replaced = false, expectedA = '';
  f.setQuery(taskId => {
    queried.push(taskId);
    expectedA = taskId;
    if (!replaced) {
      replaced = true;
      globalThis.sessionStorage.setItem('training-create-pending:p', replacementRaw);
    }
    return {ok: true, project_id: 'p', algorithm_id: 'a', task_id: taskId, state: 'deleted', can_clear_pending: true, reuse_task_id: false, message: '原训练任务已删除'};
  });
  let failure = null;
  try { await service.submitNativeTraining(f.options); } catch (error) { failure = error; }
  assert.ok(failure);
  assert.match(failure.message, /回执已变化|核验当前待处理/);
  assert.deepEqual(queried, [expectedA]);
  assert.equal(f.fetchPosts, 1);
  assert.equal(f.queryCalls, 1);
  assert.equal(f.postCalls, 0);
  assert.equal(f.releaseCalls, 0);
  assert.equal(globalThis.sessionStorage.getItem('training-create-pending:p'), replacementRaw);
  assert.equal(service.pendingTrainingCreation('p').taskId, replacementReceipt.taskId);
});

test('CL-R4-M02 inspect legacy username receipt is read-only and preserves formal states', async () => {
  const values = new Map();
  globalThis.sessionStorage = {getItem: k => values.get(k) ?? null, setItem: (k, v) => values.set(k, v), removeItem: k => values.delete(k)};
  const taskId = 'train_' + 'c'.repeat(32);
  let calls = [], result = null;
  const service = await api(async (url, options = {}) => {
    calls.push([String(url), options.method || 'GET']);
    if (String(url).includes('/release')) throw new Error('unexpected release');
    return result;
  });
  const legacy = {projectId: 'p', algorithmId: 'a', taskId};
  result = {ok: true, project_id: 'p', algorithm_id: 'a', task_id: taskId, state: 'created', can_clear_pending: true, reuse_task_id: true, task: {task_id: taskId, project_id: 'p', algorithm_id: 'a', kind: 'TRAINING', status: 'SUCCEEDED'}};
  const created = await service.inspectLegacyTrainingReceipt('p', legacy);
  assert.equal(created.state, 'created');
  assert.equal(created.task.task_id, taskId);
  assert.equal(values.size, 0);
  for (const state of ['deleted', 'released', 'not_created', 'in_progress', 'unknown']) {
    result = {ok: true, project_id: 'p', algorithm_id: 'a', task_id: taskId, state, can_clear_pending: state === 'deleted' || state === 'released', reuse_task_id: false};
    const decision = await service.inspectLegacyTrainingReceipt('p', legacy);
    assert.equal(decision.state, state);
  }
  assert.ok(calls.every(([url, method]) => url.includes('/training-create-recovery/' + taskId) && method === 'GET'));
  assert.equal(values.size, 0);
  result = {ok: true, project_id: 'other', algorithm_id: 'a', task_id: taskId, state: 'created', task: {task_id: taskId, project_id: 'other', kind: 'TRAINING'}};
  await assert.rejects(() => service.inspectLegacyTrainingReceipt('p', legacy), /身份不一致|缺少|recovery/);
  await assert.rejects(() => service.inspectLegacyTrainingReceipt('p', {projectId: 'p', algorithmId: 'a', taskId: 'bad'}), /身份不完整/);
});
