import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

import {
  createTrainingDraft,
  trainingBaseVersionFromAlgorithm,
  trainingDraftToRequest,
} from '../../static/modules/training-draft.js';

test('explicit duplicate exclusion audit survives canonical draft and final request normalization', () => {
  const duplicateReview = {original_train_image_ids:['a','b','c'],original_test_image_ids:[],excluded_image_ids:['b'],material_revision:12,annotation_revision:7};
  const draft=createTrainingDraft({algorithmId:'alg',materialIds:['a','c'],newLabelCodes:['target'],duplicateReview});
  assert.deepEqual(draft.duplicateReview,duplicateReview);
  const request=trainingDraftToRequest(draft);
  assert.deepEqual(request.duplicate_review,duplicateReview);
  assert.equal(request.expected_material_revision,12);
  assert.equal(request.expected_annotation_revision,7);
});

test('canonical draft deduplicates materials and only stores explicit user label choices', () => {
  const draft = createTrainingDraft({
    algorithmId: 'alg-1',
    materialIds: ['a', 'a', 'b'],
    newLabelCodes: ['smoke', 'person', 'person'],
  });
  assert.deepEqual(draft.materialIds, ['a', 'b']);
  assert.deepEqual(draft.newLabelCodes, ['smoke', 'person']);
  assert.equal('inheritedLabelCodes' in draft, false);
  assert.equal('effectiveLabelCodes' in draft, false);
  assert.equal('inheritancePending' in draft, false);
});

test('base version identity follows latest successful verified trainable version without reading labels', () => {
  const base = trainingBaseVersionFromAlgorithm({
    versions: [
      {id: 'failed-new', created_at: '2026-09-11T03:00:00Z', training_status: 'FAILED', artifact_verified: false},
      {id: 'good-old', created_at: '2026-09-10T03:00:00Z', training_status: 'SUCCEEDED', artifact_verified: true, trainable: true,
       label_schema: [{class_id: 0, code: 'fire'}]},
    ],
  });
  assert.equal(base.versionId, 'good-old');
  assert.equal(base.hasPrevious, true);
  assert.equal('codes' in base, false);
});

test('explicit current version remains the base identity after rollback', () => {
  const base = trainingBaseVersionFromAlgorithm({
    current_version_id: 'v3',
    versions: [
      {id: 'v5', created_at: '2026-09-12T03:00:00Z', training_status: 'SUCCEEDED', artifact_verified: true, trainable: true},
      {id: 'v3', created_at: '2026-09-10T03:00:00Z', training_status: 'SUCCEEDED', artifact_verified: true, trainable: true},
    ],
  });
  assert.equal(base.versionId, 'v3');
});

test('versions without a successful trainable base are blocked without guessing label history', () => {
  const base = trainingBaseVersionFromAlgorithm({
    versions: [{id: 'failed', training_status: 'FAILED', artifact_verified: false}],
  });
  assert.equal(base.hasAny, true);
  assert.equal(base.hasPrevious, false);
  assert.equal(base.blocked, true);
  assert.equal('codes' in base, false);
});

test('empty canonical draft has safe defaults and no label-history state', () => {
  const draft = createTrainingDraft();
  assert.equal(draft.algorithmId, '');
  assert.equal(draft.baseVersionId, '');
  assert.deepEqual(draft.materialIds, []);
  assert.deepEqual(draft.testMaterialIds, []);
  assert.deepEqual(draft.newLabelCodes, []);
  assert.equal(draft.splitMode, 'random_test_from_training_pool');
  assert.equal(draft.experimentPercent, 20);
  assert.equal(draft.validationPercent, 20);
  assert.deepEqual(draft.resource, {
    strategy: 'auto', profile: 'performance', device: 'auto', gpuPolicy: 'exclusive', batch: null, workers: null, cache: null,
  });
  assert.equal(draft.priority, 50);
});

test('request submits only explicit labels while server owns inherited and merged schema', () => {
  const request = trainingDraftToRequest(createTrainingDraft({
    algorithmId: 'alg-1',
    baseVersionId: 'v1',
    materialIds: ['a', 'b'],
    newLabelCodes: ['person'],
    resource: {strategy: 'manual', device: '0', batch: 16, workers: 4, cache: false},
    priority: 30,
  }));
  assert.equal(request.algorithm_asset_id, 'alg-1');
  assert.equal(request.base_version_id, 'v1');
  assert.deepEqual(request.train_image_ids, ['a', 'b']);
  assert.deepEqual(request.train_labels, ['person']);
  assert.equal(request.batch, 16);
  assert.equal(request.workers, 4);
  assert.equal(request.cache, 'False');
  assert.equal(request.queue_priority, 30);
});

test('frozen 22015-image selection submits its reference, labels and base version without expanding browser IDs', () => {
  const reference='trainselection_'+'a'.repeat(32);
  const request=trainingDraftToRequest(createTrainingDraft({
    algorithmId:'alg-1',baseVersionId:'version-1',materialIds:[],
    trainSelectionRef:reference,trainSelectionCount:22015,newLabelCodes:['person'],
  }),{framework:'ultralytics'});
  assert.equal(request.train_selection_ref,reference);
  assert.deepEqual(request.train_image_ids,[]);
  assert.deepEqual(request.train_labels,['person']);
  assert.equal(request.base_version_id,'version-1');
});

test('iteration may submit zero explicit new labels because server owns previous schema', () => {
  const request = trainingDraftToRequest(createTrainingDraft({
    algorithmId: 'alg-1',
    baseVersionId: 'v1',
    materialIds: ['a', 'b'],
    newLabelCodes: [],
  }));
  assert.deepEqual(request.train_labels, []);
});

test('first training still requires at least one explicit material label', () => {
  assert.throws(() => trainingDraftToRequest(createTrainingDraft({
    algorithmId: 'alg-1',
    materialIds: ['a', 'b'],
    newLabelCodes: [],
  })), /首次训练至少选择一个训练标签/);
});

test('retired shared GPU draft state normalizes to exclusive GPU ownership', () => {
  assert.equal(createTrainingDraft({resource: {gpuPolicy: 'shared'}}).resource.gpuPolicy, 'exclusive');
  assert.equal(createTrainingDraft({resource: {gpuPolicy: 'exclusive'}}).resource.gpuPolicy, 'exclusive');
});

test('request serializes cache into backend string contract', () => {
  const base = {algorithmId: 'alg-1', materialIds: ['a', 'b'], newLabelCodes: ['fire']};
  for (const [cache, expected] of [[false, 'False'], [true, 'True'], ['False', 'False'], ['True', 'True'], ['ram', 'ram'], ['disk', 'disk']]) {
    assert.equal(trainingDraftToRequest(createTrainingDraft({...base, resource: {cache}})).cache, expected);
  }
});

test('draft request rejects overlapping independent test materials', () => {
  assert.throws(() => trainingDraftToRequest(createTrainingDraft({
    algorithmId: 'alg-1',
    baseVersionId: 'v1',
    materialIds: ['a', 'b'],
    testMaterialIds: ['b', 'c'],
    splitMode: 'independent_test_set',
  })), /不能重复/);
});

test('draft request preserves 1-999 integer priority contract', () => {
  const base = {algorithmId: 'alg-1', materialIds: ['a', 'b'], newLabelCodes: ['fire']};
  for (const priority of [0, 1000, 1.5]) {
    assert.throws(() => trainingDraftToRequest(createTrainingDraft({...base, priority})), /1~999 的整数/);
  }
  assert.equal(trainingDraftToRequest(createTrainingDraft({...base, priority: 1})).queue_priority, 1);
  assert.equal(trainingDraftToRequest(createTrainingDraft({...base, priority: 999})).queue_priority, 999);
});


test('mode lives in canonical draft; preset selection drops hidden manual overrides', () => {
  const preset = createTrainingDraft({
    trainingMode:'full',
    resource:{strategy:'manual',batch:128,workers:8,cache:'ram',gpuPolicy:'shared'},
  });
  assert.equal(preset.trainingMode, 'full');
  assert.equal(preset.resource.strategy, 'auto');
  assert.equal(preset.resource.profile, 'performance');
  assert.equal(preset.resource.batch, null);
  assert.equal(preset.resource.workers, null);
  assert.equal(preset.resource.cache, null);
  assert.equal(preset.resource.gpuPolicy, 'exclusive');
  const legacy = createTrainingDraft({resource:{strategy:'manual',batch:64,workers:0,cache:false}});
  assert.equal(legacy.trainingMode, 'custom');
  assert.equal(legacy.resource.batch, 64);
  assert.equal(legacy.resource.workers, 0);
  assert.equal(legacy.resource.cache, false);
  // Switching a preset draft into 自定义 must not keep the preset "auto" strategy that the
  // create API rejects for custom mode.
  const switched = createTrainingDraft({...preset, trainingMode:'custom', resource:{...preset.resource, batch:8}});
  assert.equal(switched.resource.strategy, 'manual');
  assert.equal(trainingDraftToRequest({...switched, algorithmId:'alg-1', materialIds:['m1'], newLabelCodes:['fire']}).resource_strategy, 'manual');
});

test('preset draft still retains explicit labels and version base without remapping', () => {
  const d = createTrainingDraft({
    trainingMode:'complex',algorithmId:'a',baseVersionId:'v2',
    materialIds:['im1','im2'],newLabelCodes:['fire','smoke'],
  });
  const request = trainingDraftToRequest(d,{epochs:150,imgsz:800});
  assert.deepEqual(request.train_labels,['fire','smoke']);
  assert.equal(request.training_mode,'complex');
  assert.deepEqual(request.train_image_ids,['im1','im2']);
  assert.equal(d.baseVersionId,'v2');
});

test('iteration defaults inherit only selected valid version actual precision and image size',async()=>{
 const {trainingInheritedDefaults}=await import('../../static/modules/training-draft.js');
 const version={id:'v3',training_status:'done',artifact_verified:true,stored_path:'best.pt',training_lineage:{parameters:{actual:{effective_precision:'fp32',imgsz:800}}}};
 const algorithm={current_version_id:'v3',versions:[version]};
 assert.deepEqual(trainingInheritedDefaults(algorithm),{precision:'fp32',amp:false,imgsz:800});
 assert.deepEqual(trainingInheritedDefaults({...algorithm,versions:[{...version,training_lineage:{parameters:{requested:{precision:'fp16',imgsz:640}}}}]}),{});
 assert.deepEqual(trainingInheritedDefaults({versions:[]}),{});
});


test('20k explicit train and independent Test selections validate overlap without quadratic membership scans', () => {
  const materialIds=Array.from({length:20000},(_,i)=>'train-'+i);
  const testMaterialIds=Array.from({length:20000},(_,i)=>'test-'+i);
  const start=performance.now();
  const request=trainingDraftToRequest(createTrainingDraft({
    algorithmId:'alg-scale',baseVersionId:'version-scale',materialIds,testMaterialIds,
    splitMode:'independent_test_set',
  }));
  const elapsedMs=performance.now()-start;
  assert.equal(request.train_image_ids.length,20000);
  assert.equal(request.test_image_ids.length,20000);
  assert.deepEqual(request.train_image_ids.slice(0,2),['train-0','train-1']);
  assert.deepEqual(request.test_image_ids.slice(-2),['test-19998','test-19999']);
  assert.ok(elapsedMs<1500,'20k disjoint sets should validate without nested linear scans: '+elapsedMs.toFixed(1)+'ms');
  assert.throws(()=>trainingDraftToRequest(createTrainingDraft({
    algorithmId:'alg-scale',baseVersionId:'version-scale',materialIds,
    testMaterialIds:[...testMaterialIds,'train-19999'],splitMode:'independent_test_set',
  })),/不能重复/);
});


test('returning from independent Test restores the original random Test default without accepting explicit zero',()=>{
 const independent=createTrainingDraft({splitMode:'independent_test_set',experimentPercent:20});
 assert.equal(independent.experimentPercent,null);
 const random=createTrainingDraft({...independent,splitMode:'random_test_from_training_pool',testMaterialIds:[]});
 assert.equal(random.experimentPercent,createTrainingDraft().experimentPercent);
 assert.equal(createTrainingDraft({experimentPercent:0}).experimentPercent,0);
});

test('advanced label config survives draft normalization and request projection', () => {
  const advancedLabelConfig = [
    {code: 'smoke', class_id: 0, output_name: 'Smoke'},
    {code: 'fire', class_id: 1, output_name: 'Fire'},
  ];
  const draft = createTrainingDraft({
    algorithmId: 'alg-advanced', materialIds: ['a', 'b'],
    newLabelCodes: ['fire', 'smoke'], advancedLabelConfig,
  });
  assert.deepEqual(draft.advancedLabelConfig, advancedLabelConfig);
  const request = trainingDraftToRequest(draft);
  assert.deepEqual(request.advanced_label_config, advancedLabelConfig);
  assert.deepEqual(request.train_labels, ['fire', 'smoke']);
});

test('advanced label UI exposes collapsed table, quick actions and persistence contract', () => {
  const source = readFileSync(new URL('../../static/app.js', import.meta.url), 'utf8');
  assert.match(source, /id="trainAdvancedLabels429"/);
  assert.match(source, /data-advanced-label-rows/);
  assert.match(source, /data-advanced-output/);
  assert.match(source, /applyAdvancedLabelCase429/);
  assert.match(source, /training-advanced-labels:/);
  assert.match(source, /renderAdvancedLabels429/);
});

test('untouched training draft does not submit advanced label config', () => {
  const request = trainingDraftToRequest(createTrainingDraft({
    algorithmId: 'alg-plain', materialIds: ['a'], newLabelCodes: ['fire'],
  }));
  assert.equal('advanced_label_config' in request, false);
});
