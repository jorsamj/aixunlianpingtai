import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

import {
  createTrainingDraft,
  trainingBaseVersionFromAlgorithm,
} from '../../static/modules/training-draft.js';
import {installTrainingDraftRuntime} from '../../static/modules/training-draft-runtime.js';

function dependencies() {
  return {createTrainingDraft, trainingBaseVersionFromAlgorithm};
}

function setupDom() {
  globalThis.document = {
    addEventListener() {},
    removeEventListener() {},
    getElementById() { return null; },
  };
}

function cleanup(runtime) {
  runtime?.destroy();
  delete globalThis.window;
  delete globalThis.document;
}

test('TrainingDraftRuntime is wrapper-free and leaves classic entrypoints untouched', () => {
  setupDom();
  const state = {
    trainingDraft: createTrainingDraft({algorithmId: 'alg-1', materialIds: ['a'], newLabelCodes: ['fire']}),
    algorithms: [{id: 'alg-1', versions: []}],
  };
  const originalStart = function startAlgorithmTraining429() {};
  const originalConfirm = function confirmTrainMaterialPickerV3() {};
  const originalSplit = function setTrainSplitModeV3() {};
  const originalSave = function saveTrainSettings428() {};
  globalThis.window = {
    fetch: async () => ({ok: true}),
    startAlgorithmTraining429: originalStart,
    confirmTrainMaterialPickerV3: originalConfirm,
    setTrainSplitModeV3: originalSplit,
    saveTrainSettings428: originalSave,
  };

  const runtime = installTrainingDraftRuntime({getState: () => state, ...dependencies()});
  assert.equal(window.startAlgorithmTraining429, originalStart);
  assert.equal(window.confirmTrainMaterialPickerV3, originalConfirm);
  assert.equal(window.setTrainSplitModeV3, originalSplit);
  assert.equal(window.saveTrainSettings428, originalSave);
  assert.equal(runtime.state().classicWrapperOwner, false);
  assert.equal(runtime.state().networkOwner, false);

  const source = readFileSync(new URL('../../static/modules/training-draft-runtime.js', import.meta.url), 'utf8');
  for (const token of ['wrapLegacyMutation', 'directMutationFor', 'mutationWrappers', 'startAlgorithmTraining429']) {
    assert.equal(source.includes(token), false);
  }

  cleanup(runtime);
});

test('app.js visible training entrypoint owns canonical reset before rendering the modal', () => {
  const app = readFileSync(new URL('../../static/app.js', import.meta.url), 'utf8');
  const algorithmList = readFileSync(new URL('../../static/modules/algorithm-list-runtime.js', import.meta.url), 'utf8');
  const dialogOwner = app.indexOf('window.openTrainingCreateDialog429=function(aid){const a=');
  const dialogAlias = app.indexOf('window.openTrainingCreateDialog423=window.openTrainingCreateDialog429;', dialogOwner);
  assert.ok(dialogOwner >= 0 && dialogAlias > dialogOwner);
  const dialogSource = app.slice(dialogOwner, dialogAlias);
  const canonicalWrite = dialogSource.indexOf("window.TrainingDraftRuntime?.update?.({algorithmId:String(aid),trainingMode:'full'");
  const resetEnd = canonicalWrite >= 0 ? dialogSource.indexOf("});", canonicalWrite) : -1;
  const canonicalReset = resetEnd > canonicalWrite ? dialogSource.slice(canonicalWrite, resetEnd) : '';
  const modalOpen = dialogSource.indexOf("modal('创建训练任务'");
  assert.ok(canonicalWrite >= 0 && canonicalReset && modalOpen > canonicalWrite);
  for (const token of ['materialIds:[]', 'newLabelCodes:[]', 'priority:50', "splitMode:'random_test_from_training_pool'"]) {
    assert.ok(canonicalReset.includes(token), `canonical reset must include ${token}`);
  }
  assert.match(dialogSource, /data-training-mode="full"/);
  assert.match(dialogSource, /id="trainUiLabelSlot"/);

  const canonicalOwner = app.indexOf('window.openTrainingCreateCanonical429=async function(aid)');
  const canonicalEnd = app.indexOf('window.startAlgorithmTraining429=window.openTrainingCreateCanonical429;', canonicalOwner);
  assert.ok(canonicalOwner >= 0 && canonicalEnd > canonicalOwner);
  assert.match(app.slice(canonicalOwner, canonicalEnd), /openTrainingCreateDialog429\?\.\(algorithmId\)/);
  assert.match(app, /window\.startAlgorithmTraining423=window\.openTrainingCreateCanonical429/);

  assert.match(algorithmList, /data-algorithm-train="\$\{esc\(algorithm\.id\)\}"/);
  assert.match(algorithmList, /onclick="startAlgorithmTraining429\('\$\{esc\(algorithm\.id\)\}'\)"/);
  assert.equal(algorithmList.includes('startAlgorithmTraining423'), false);
});

test('final classic picker split and settings actions own their canonical writes directly', () => {
  const app = readFileSync(new URL('../../static/app.js', import.meta.url), 'utf8');
  const picker = readFileSync(new URL('../../static/modules/training-material-picker-runtime.js', import.meta.url), 'utf8');
  const splitAt = app.lastIndexOf('window.setTrainSplitModeV3=mode=>{');
  const saveAt = app.lastIndexOf('window.saveTrainSettings428=function saveTrainingSettingsCanonical428(){');
  assert.equal(app.includes('window.confirmTrainMaterialPickerV3=function(){'), false);
  assert.match(picker, /window\.confirmTrainMaterialPickerV3 = function confirmPicker\(\)/);
  assert.match(picker, /trainingDraftRuntime\.update\(\{\.\.\.patch,trainSelectionRef:'',trainSelectionCount:0\}\)/);
  assert.ok(splitAt >= 0 && app.slice(splitAt, splitAt + 800).includes('TrainingDraftRuntime.update({splitMode'));
  assert.ok(saveAt >= 0 && app.slice(saveAt, saveAt + 1800).includes('TrainingDraftRuntime?.update?.({config:c})'));
});
