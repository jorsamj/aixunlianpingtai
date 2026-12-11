import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const component = readFileSync(
  new URL('../../frontend/src/app/ModelTransferPlan.vue', import.meta.url), 'utf8');
const create = readFileSync(
  new URL('../../frontend/src/app/TrainingCreate.vue', import.meta.url), 'utf8');

test('the Vue initialization panel reads the same formal preview contract', () => {
  assert.match(component, /\/transfer-plan/);
  assert.match(component, /base_label_mapping/);
  assert.match(component, /advanced_label_config/);
  assert.match(component, /transfer_strategy/);
  // The panel never computes a weight strategy of its own.
  assert.match(component, /framework: props\.framework \|\| 'ultralytics'/);
  assert.doesNotMatch(component, /YOLO\(|torch|state_dict|from ['"]ultralytics['"]/);
  assert.doesNotMatch(component, /output_name\s*or\s*display_name/);
});

test('the Vue panel exposes the three-state decision and the formal strategies', () => {
  for (const value of ['auto', 'new', 'mapped']) {
    assert.match(component, new RegExp(value));
  }
  assert.match(component, /自动匹配（推荐）/);
  assert.match(component, /学习新类别/);
  assert.match(component, /智能迁移（推荐）/);
  assert.match(component, /通用权重迁移（不继承类别输出）/);
  assert.match(component, /从零训练（不加载来源权重）/);
  assert.match(component, /update:strategy/);
  assert.match(component, /update:mappings/);
});

test('the Vue training workspace mounts the panel on the same draft fields', () => {
  assert.match(create, /import ModelTransferPlan from '\.\/ModelTransferPlan\.vue'/);
  assert.match(create, /<ModelTransferPlan/);
  assert.match(create, /draft\.config\.transfer_strategy/);
  assert.match(create, /draft\.config\.base_label_mapping/);
  assert.match(create, /has-previous-version/);
});

test('the resource section owns first-training model choice and the panel previews its value', () => {
  assert.match(create, /baseMode==='mother'/);
  assert.match(create, /v-model="draft\.config\.model"[^>]*filterable/);
  assert.match(create, /v-for="row in motherOptions"/);
  assert.match(create, /row\.trainable===true/);
  assert.match(create, /effectiveTransferModel=computed\(\(\)=>String\(draft\.config\.model\|\|engine\.value\?\.base_model\|\|''\)\)/);
  assert.match(create, /:model="effectiveTransferModel" :framework="transferFramework"/);
  assert.doesNotMatch(component, /\/api\/training_options|update:model/);
});
