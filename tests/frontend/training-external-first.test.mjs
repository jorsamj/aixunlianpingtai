import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const create = readFileSync(new URL('../../frontend/src/app/TrainingCreate.vue', import.meta.url), 'utf8');

test('external no-version training uses the normal public mother selector', () => {
  assert.match(create, /baseMode=ref<"authoritative"\|"blocked"\|"mother">/);
  assert.match(create, /baseMode\.value='mother'/);
  assert.match(create, /placeholder="选择公共母模型"/);
  assert.doesNotMatch(create, /baseMode==='scoped'/);
  assert.doesNotMatch(create, /uploadScopedPt|applyScopedModelChoice|该算法专属 PT/);
  assert.doesNotMatch(create, /只能使用本算法专属 PT/);
});
