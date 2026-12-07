import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const app = readFileSync(new URL('../../static/app.js', import.meta.url), 'utf8');
const hydration = readFileSync(new URL('../../static/modules/training-create-hydration.js', import.meta.url), 'utf8');
const resourceDiscovery = readFileSync(new URL('../../static/modules/resource-discovery.js', import.meta.url), 'utf8');
const draftRuntime = readFileSync(new URL('../../static/modules/training-draft-runtime.js', import.meta.url), 'utf8');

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
  const draft = readFileSync(new URL('../../static/modules/training-draft.js', import.meta.url), 'utf8');
  assert.match(app, /tr429BaseLabelMapping/);
  assert.match(app, /selectBaseLabelMapping429/);
  assert.match(app, /base_label_mapping/);
  assert.match(draft, /base_label_mapping/);
});
