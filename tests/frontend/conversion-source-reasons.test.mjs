import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const create = readFileSync(new URL('../../frontend/src/app/ConversionCreate.vue', import.meta.url), 'utf8');
const api = readFileSync(new URL('../../frontend/src/api/conversion-jobs.ts', import.meta.url), 'utf8');
const details = readFileSync(new URL('../../frontend/src/components/ModelVersionDetails.vue', import.meta.url), 'utf8');

test('conversion source list consumes blocked reasons from the same backend contract', () => {
  assert.match(api, /items\?: ConversionSource\[\]; blocked\?: ConversionSource\[\]/);
  assert.match(create, /blockedSources=ref<ConversionSource\[\]>\(\[\]\)/);
  assert.match(create, /blockedSources\.value\.find\(row=>row\.id===wanted\)/);
  assert.match(create, /blocked\.blocked_message/);
  assert.match(create, /blocked\.blocked_action/);
  assert.match(create, /部分版本暂不可转换/);
});

test('algorithm version detail exposes conversion entry for stored or imported models', () => {
  assert.match(details, /name:'conversion-create-native'/);
  assert.match(details, /detail\.version\.has_model\|\|externalWeights\.length/);
});
