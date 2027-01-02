import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const read = path => readFileSync(new URL('../../' + path, import.meta.url), 'utf8');

test('Vue exposes real MLU370 family dictionary models while Legacy keeps its single family entry and S4 compatibility', () => {
  const vue = read('frontend/src/app/ConversionCreate.vue');
  assert.match(vue, /function isMlu370ChipRow/);
  assert.match(vue, /return rows\.filter\(row=>isMlu370ChipRow\(row\)\)/);
  assert.doesNotMatch(vue, /usable\.flatMap\(item=>item\.resources\)/);
  assert.doesNotMatch(vue, /if\(isMlu370ChipRow\(row\)\)return 'MLU370'/);
  assert.match(vue, /MLU370 离线编译/);
  assert.doesNotMatch(vue, /sdk_code\|\|candidate\.id\)\.toLowerCase\(\)!=='mlu370-s4'/);

  const source = read('static/app.js');
  assert.match(source, /function isMlu370ChipRow428/);
  assert.match(source, /label:'MLU370'/);
  assert.doesNotMatch(source, /MLU370-S4 使用管理员登记的/);
  const slice = source.slice(
    source.indexOf('  function mlu370Family428'),
    source.indexOf('  function conversionChipEvidence428'),
  );
  const state = {conv428Catalog: {chips: [
    {id: 's4', vendor_id: 'cam', name: 'MLU370-S4', code: 'MLU370-S4', sdk_code: 'mlu370-s4', enabled: true},
    {id: 's8', vendor_id: 'cam', name: 'MLU370-S8', code: 'MLU370-S8', sdk_code: 'mlu370-s8', enabled: true},
    {id: 'x8', vendor_id: 'cam', name: 'MLU370-X8', code: 'MLU370-X8', sdk_code: 'mlu370-x8', enabled: true},
    {id: 'other', vendor_id: 'cam', name: 'MLU590', code: 'MLU590', sdk_code: 'mlu590', enabled: true},
  ]}};
  const context = {
    state,
    document: {querySelector: () => ({dataset: {vendorId: 'cam'}})},
  };
  context.window = context;
  vm.runInNewContext(slice, context);
  const plain = value => JSON.parse(JSON.stringify(value));
  const options = context.conversionChipOptions428('cambricon', {});
  assert.deepEqual(plain(options), [{value: 's4', label: 'MLU370', enabled: true}]);
  // A dictionary that already persisted only the legacy S4 row still selects it.
  state.conv428Catalog.chips = [state.conv428Catalog.chips[0]];
  assert.deepEqual(plain(context.conversionChipOptions428('cambricon', {})), [
    {value: 's4', label: 'MLU370', enabled: true},
  ]);
});
