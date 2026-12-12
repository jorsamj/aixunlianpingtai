import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

import {
  createTrainingDraft,
  trainingDraftToRequest,
} from '../../static/modules/training-draft.js';

const app = readFileSync(new URL('../../static/app.js', import.meta.url), 'utf8');
const hydration = readFileSync(new URL('../../static/modules/training-create-hydration.js', import.meta.url), 'utf8');
const resourceDiscovery = readFileSync(new URL('../../static/modules/resource-discovery.js', import.meta.url), 'utf8');
const draftRuntime = readFileSync(new URL('../../static/modules/training-draft-runtime.js', import.meta.url), 'utf8');
const draftSource = readFileSync(new URL('../../static/modules/training-draft.js', import.meta.url), 'utf8');
const submitSource = readFileSync(new URL('../../static/modules/training-submit.js', import.meta.url), 'utf8');

function draft(overrides = {}) {
  return createTrainingDraft({
    algorithmId: 'alg-1',
    materialIds: ['img-1', 'img-2'],
    newLabelCodes: ['fire', 'smoke'],
    experimentPercent: 20,
    validationPercent: 20,
    resource: {strategy: 'manual', profile: 'balanced', device: '0', gpuPolicy: 'exclusive', batch: 16, workers: 4, cache: false},
    config: {
      model: 'custom.pt', epochs: 30, imgsz: 640, precision: 'fp16', optimizer: 'auto',
      lr0: .01, lrf: .01, momentum: .937, weight_decay: .0005,
      warmup_epochs: 3, close_mosaic: 10, mosaic: 1, mixup: 0,
      hsv_h: .015, hsv_s: .7, hsv_v: .4, degrees: 0, translate: .1,
      scale: .5, shear: 0, perspective: 0, flipud: 0, fliplr: .5,
      pretrained: true, amp: true, single_cls: false, rect: false,
      cos_lr: false, freeze: 0, multi_scale: 0, save_period: -1,
      seed: 0, deterministic: true, val_max_samples: 0, eval_interval: 0,
      eval_metric: 'map50', continue_threshold: 0, stop_threshold: 0,
      auto_convert_targets: [],
    },
    priority: 7,
    ...overrides,
  });
}

function parameters() {
  return {
    framework: 'ultralytics', model: 'custom.pt', imgsz: 640, epochs: 30, batch: 16,
    workers: 4, device: '0', queue_priority: 7,
  };
}

test('Legacy training opens the formal base resolution for the selected algorithm', () => {
  assert.match(app, /loadTrainingBaseResolution429/);
  assert.match(app, /base-resolution/);
  assert.match(app, /trainingBaseResolution/);
  assert.match(app, /tr429BaseVersionFacts/);
  assert.match(app, /trainingBaseRequestSeq/);
  assert.match(app, /requestToken/);
  assert.match(app, /继承 .*fileName/);
  assert.match(app, /正式有效 PT/);
});

test('Legacy option hydration is scoped to project + algorithm and cannot reuse another algorithm cache', () => {
  assert.match(hydration, /commonAlgorithmId/);
  assert.match(hydration, /contextKey = projectKey \+ ':' \+ requestedAlgorithm/);
  assert.match(hydration, /algorithm_id=\$\{encodeURIComponent\(requestedAlgorithm\)\}/);
  assert.match(hydration, /commonAlgorithmId === requestedAlgorithm/);
  assert.match(draftRuntime, /trainingBaseResolution/);
});

test('Legacy first-training model choice is retained when it is still in the qualified list', () => {
  const start = app.indexOf('window.trainAlg429=function()');
  const end = app.indexOf('window.refreshTrainCore429=', start);
  assert.ok(start !== -1 && end > start);
  const block = app.slice(start, end);
  assert.match(block, /models\.find\(m=>String\(m\.value\)===String\(c\.model\)\)/);
  assert.doesNotMatch(block, /c\.model\s*=\s*models\[0\]\.value\s*;/);
});

test('public mother catalog TTL and upload/recheck invalidation use the existing hydration owner', () => {
  assert.match(hydration, /invalidateOptions\(project = null\)/);
  assert.match(hydration, /age < Math\.max\(0, Number\(maxAgeMs\) \|\| 0\)/);
  assert.match(resourceDiscovery, /invalidateTrainingOptions/);
  assert.match(resourceDiscovery, /invalidateTrainingOptions\(\);/);
});

test('Legacy mother mapping UI sends an explicit one-to-one schema mapping', () => {
  assert.match(app, /tr429BaseLabelMapping/);
  assert.match(app, /selectBaseLabelMapping429/);
  assert.match(app, /base_label_mapping/);
  assert.match(draftSource, /base_label_mapping/);
});

test('Official mother identity reuses the formal verification evidence, never the file name or class count', () => {
  const start = app.indexOf('function isVerifiedOfficialMother429(row)');
  const end = app.indexOf('function baseLabelMappingFacts429(', start);
  assert.ok(start !== -1 && end > start);
  const block = app.slice(start, end);
  assert.match(block, /verification_method/);
  assert.match(block, /official_release_sha256/);
  assert.match(block, /validation_status/);
  assert.match(block, /public_mother_eligible/);
  assert.doesNotMatch(block, /yolo11|\.pt|\.name|nc\b/);
  assert.match(app, /different_class_count/);
  assert.match(app, /训练方式 自动类别适配/);
});

test('a legal partial user mapping is serialized into the creation request', () => {
  const request = trainingDraftToRequest(draft({
    config: {
      ...draft().config,
      base_label_mapping: [{source_class_id: 0, target_code: 'fire'}],
    },
  }), parameters());
  assert.deepEqual(request.base_label_mapping, [
    {mode: 'mapped', target_code: 'fire', source_class_id: 0}]);
});

test('an incomplete mapping is never silently completed or dropped', () => {
  const request = trainingDraftToRequest(draft({
    config: {
      ...draft().config,
      base_label_mapping: [{source_class_id: 3, target_code: 'smoke'}],
    },
  }), parameters());
  // The row the user actually chose survives; the server decides the rest.
  assert.deepEqual(request.base_label_mapping, [
    {mode: 'mapped', target_code: 'smoke', source_class_id: 3}]);
  assert.deepEqual(request.train_labels, ['fire', 'smoke']);
});

test('an explicit new decision is serialized without any source identity', () => {
  const request = trainingDraftToRequest(draft({
    config: {
      ...draft().config,
      base_label_mapping: [
        {mode: 'new', target_code: 'fire'},
        {mode: 'auto', target_code: 'smoke'},
      ],
    },
  }), parameters());
  assert.deepEqual(request.base_label_mapping, [{mode: 'new', target_code: 'fire'}]);
});

test('illegal mapping rows are forwarded so the server can reject them', () => {
  const cases = [
    [{source_class_id: 1, target_code: 'fire'}, {source_class_id: 1, target_code: 'smoke'}],
    [{source_class_id: 1, target_code: 'fire'}, {source_class_id: 2, target_code: 'fire'}],
    [{source_class_id: 1, target_code: 'not-this-task'}],
    [{mode: 'new', target_code: 'fire', source_class_id: 2}],
  ];
  for (const rows of cases) {
    const request = trainingDraftToRequest(draft({
      config: {...draft().config, base_label_mapping: rows},
    }), parameters());
    assert.ok(Array.isArray(request.base_label_mapping), JSON.stringify(rows));
    assert.equal(request.base_label_mapping.length, rows.length, JSON.stringify(rows));
  }
});

test('a category the user marks as new is not inherited by the preview', () => {
  // The three-state decision is a server contract; the form must be able to say
  // "auto", "mapped" or "new" without encoding new as a fake source id.
  assert.match(submitSource, /trainedTransferPlanStates|transferPlanMappings|data-transfer-source-pick/);
  assert.doesNotMatch(submitSource, /source_class_id: -1/);
});

test('the initialization strategy is a real request field', () => {
  const request = trainingDraftToRequest(draft({
    config: {...draft().config, transfer_strategy: 'reset_class_outputs'},
  }), parameters());
  assert.equal(request.transfer_strategy, 'reset_class_outputs');
  const defaulted = trainingDraftToRequest(draft(), parameters());
  assert.equal(defaulted.transfer_strategy, undefined);
});

test('the Legacy transfer card exposes the three formal strategies', () => {
  assert.match(submitSource, /data-transfer-strategy/);
  assert.match(submitSource, /智能迁移（推荐）/);
  assert.match(submitSource, /通用权重迁移（不继承类别输出）/);
  assert.match(submitSource, /从零训练（不加载来源权重）/);
  // Version inheritance disables the scratch option instead of failing later.
  assert.match(submitSource, /scratchOption\.disabled = true/);
});
