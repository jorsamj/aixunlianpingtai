import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const zip = readFileSync(new URL('../../static/modules/zip-import-runtime.js',import.meta.url), 'utf8');
const app = readFileSync(new URL('../../app.py',import.meta.url), 'utf8') + '\n' + readFileSync(new URL('../../platform_core/v19_import_runtime.py',import.meta.url), 'utf8');
const ingestionService = readFileSync(new URL('../../platform_core/material_ingestion_service.py',import.meta.url), 'utf8');
const css = readFileSync(new URL('../../static/styles.css',import.meta.url), 'utf8');
const training = readFileSync(new URL('../../static/app.js',import.meta.url), 'utf8');
const modalStyles = readFileSync(new URL('../../static/training-create-modal.css',import.meta.url), 'utf8');

test('ZIP source class offers real source image and box preview before manual mapping', () => {
  assert.match(zip,/showLabelSamples\(\$\{jsArg\(id\)\},\$\{jsArg\(row\.classId\)\},\$\{jsArg\(encodeURIComponent\(source\)\)\}\)/);
  assert.match(zip,/data-zip-class-samples/);
  assert.match(zip,/sample\.bboxes/);
  assert.match(zip,/label-mapping-sample-load-error/);
  assert.match(zip,/addEventListener\('error'/);
  assert.match(zip,/labelSampleOverlay\(bbox\|\|\{\}\)/);
  assert.match(zip,/classes\/\$\{encodeURIComponent\(String\(classId\)\)\}\/samples/);
  assert.match(zip,/classSampleCache/);
  assert.match(app,/def v19_label_samples\(/);
  assert.match(app,/def v19_label_sample_content\(/);
  assert.match(app,/v19_write_class_samples\(project_id, upload_id, scan_class_samples\)/);
  assert.match(ingestionService,/self\.dependencies\.v19_write_class_samples\(project_id, job_id, scan_class_samples\)/);
  assert.match(css,/\.label-mapping-sample-box/);
  const scopedPreview=css.match(/\.zip-label-confirm \.zip-label-workspace \.label-mapping-sample-panel:not\(\[hidden\]\)\{([^}]*)\}/);
  assert.ok(scopedPreview, 'ZIP sample viewer must be contained within its layout');
  assert.match(scopedPreview[1],/position:static/);
  assert.match(scopedPreview[1],/z-index:auto/);
  assert.match(scopedPreview[1],/width:100%/);
});

test('ZIP category mapping preserves preview while user decides destination', () => {
  assert.match(zip,/oldPanel\.remove\(\)/);
  assert.match(zip,/replaceWith\(oldPanel\)/);
  assert.match(zip,/const positive=positiveReview\(job,review\);\s*const label_mapping=buildManualLabelMapping\(positive\)/);
  assert.match(zip,/data-zip-confirm-button/);
  assert.doesNotMatch(zip,/automaticLabelGuess/);
});

test('training first-open exposes four modes and visible canonical labels without duplicate tech fields', () => {
  const start = training.indexOf('window.openTrainingCreateDialog429=function');
  const end = training.indexOf('window.openTrainingCreateDialog423=', start);
  assert.ok(start >= 0 && end > start);
  const creation = training.slice(start, end);
  for (const part of [
    'train-create-saas-v2', 'train-v3-mode-options',
    "setTrainingModeV3('quick')", "setTrainingModeV3('full')",
    "setTrainingModeV3('complex')", "setTrainingModeV3('custom')",
    'tr429MotherModel', 'tr429Priority', 'tr429Target', 'tr429TaskId',
    'trainUiLabelSlot', 'trainUiLabelSearch', '训练标签',
    '智能自动化调度', 'train350-auto-schedule',
  ]) assert.ok(creation.includes(part), part);
  assert.doesNotMatch(creation,/id="tr429QuickEpoch"/);
  assert.doesNotMatch(creation,/编辑全部训练参数/);
  assert.match(creation,/train-v3-internals" hidden/);
  assert.match(modalStyles,/\.training-create-modal-card/);
  assert.match(modalStyles,/training-label-choice b\{font-size:13px/);
  assert.match(training,/const labelPanel=document\.getElementById\('trainingLabelContractPanel'\)/);
  assert.match(training,/labelSlot\.appendChild\(labelPanel\)/);
});

test('ZIP labels have one batch source plan with explicit durable creation and readable evidence layout',()=>{
  assert.match(zip,/确认素材标签/);
  assert.match(zip,/一键使用原始标签/);
  assert.match(zip,/previewOriginalLabels/);
  assert.match(zip,/confirmOriginalLabels/);
  assert.match(zip,/planOriginalLabelMappings\(positiveReview\(job,review\),labelItems\(\)\)/);
  assert.match(zip,/review\.rows\.filter\(row=>purposeForClass\(job,row\.classId\)\?\.purpose!=='negative'\)/);
  const previewStart=zip.indexOf('function previewOriginalLabels(jobId)');
  const previewEnd=zip.indexOf('function cancelOriginalLabels(jobId)',previewStart);
  assert.ok(previewStart>=0&&previewEnd>previewStart,'ZIP original-label selection must exist');
  const preview=zip.slice(previewStart,previewEnd);
  assert.match(preview,/setLabelMapping\(review,item\.classId,item\.code\)/);
  assert.match(preview,/review\.pendingCreate\[item\.classId\]=item\.code/);
  assert.doesNotMatch(preview,/createPlatformLabel\(/,'selection must not create platform labels prematurely');
  const confirmStart=zip.indexOf('async function confirmLabels(jobId,');
  const confirmEnd=zip.indexOf('async function maybeStart(project)',confirmStart);
  assert.ok(confirmStart>=0&&confirmEnd>confirmStart,'ZIP final confirmation must exist');
  const confirmation=zip.slice(confirmStart,confirmEnd);
  assert.match(confirmation,/const positive=positiveReview\(job,review\);\s*const label_mapping=buildManualLabelMapping\(positive\)/);
  assert.match(confirmation,/for\(const row of positive\.rows\)/);
  const create=confirmation.indexOf('await createPlatformLabel(project,code,name,authorizedCodes.has(code))');
  const verify=confirmation.indexOf('verified.has(String(code))');
  const submit=confirmation.indexOf('await startZipJob(project,id,{fetchImpl,confirmation})');
  assert.ok(create>=0&&create<verify&&verify<submit,
    'final confirmation creates and verifies canonical labels before admitting the ZIP import');
  const previewBranch=confirmation.slice(confirmation.indexOf('if(previewOnly)'),submit);
  assert.match(confirmation,/const previewImpact=[\s\S]*?await fetchImpl\([\s\S]*?\/impact-preview/);
  assert.match(previewBranch,/return await previewImpact\(\)/);
  assert.match(previewBranch,/confirmation\.impact_token=impactToken/);
  assert.doesNotMatch(previewBranch,/await startZipJob\(/);
  assert.match(zip,/zip-label-workspace/);
  assert.match(css,/\.zip-label-confirm \.zip-label-workspace/);
});

test('ZIP labels have one direct mapping screen and pending formal creation summary',()=>{
  const markup=zip.slice(zip.indexOf('function labelMappingMarkup('),zip.indexOf('function dock()'));
  const rows=markup.slice(markup.indexOf('const rows=page.rows.map'),markup.indexOf('const activeCodes'));
  assert.ok(rows.includes('data-zip-class') && /<select[^>]*data-zip-target[^>]*setLabelMapping\(\$\{jsArg\(id\)\},\$\{jsArg\(row\.classId\)\},this\.value\)/.test(rows),
    'each source row selects its target directly by job and class ID');
  assert.ok(rows.includes('useSourceLabel(') && rows.includes('新建平台标签'),'rows retain both source-label and new-label actions');
  assert.ok(markup.includes('data-zip-confirm-button') && markup.includes('confirmLabels('),'the same screen submits the import');
  assert.match(zip,/确认导入时将新建/);
  assert.match(zip,/创建标签并导入/);
  assert.doesNotMatch(zip,/原始标签批量确认预览/);
  assert.doesNotMatch(zip,/完成手动调整/);
});
