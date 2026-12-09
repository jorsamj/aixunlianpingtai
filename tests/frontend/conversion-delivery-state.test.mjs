// Delivery truth projection: four independent facts, never merged (CONV-P0-D).
import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';

const require = createRequire(import.meta.url);
const source = fs.readFileSync(
  new URL('../../static/modules/conversion-delivery-state.js', import.meta.url), 'utf8');

// The module is a browser classic script; evaluate it with a bare global scope.
const sandbox = {window: {}};
new Function('window', 'module', source)(sandbox.window, undefined);
const {deliveryChainState} = sandbox.window.ConversionDeliveryState;

const stateOf = (rows, label) => rows.find(row => row.label === label)?.state;

test('a verified manifest and a requested publish stay separate facts', () => {
  const rows = deliveryChainState({
    manifest_integrity: {status: 'digest_verified'},
    delivery_chain: {
      artifact_registration: {status: 'registered', artifacts_registered: 2,
        artifact_ids: ['art-1', 'art-2']},
      publish_request: {status: 'requested'},
    },
    hardware_verified: false,
  });
  assert.deepEqual(rows.map(row => row.label), [
    '产物清单完整性', '模型产物登记', '新畅联发布请求', '真实硬件验证']);
  assert.equal(stateOf(rows, '产物清单完整性'), 'ok');
  assert.equal(stateOf(rows, '模型产物登记'), 'ok');
  assert.match(rows.find(row => row.label === '模型产物登记').value, /2 个产物/);
  assert.equal(stateOf(rows, '新畅联发布请求'), 'ok');
  // Compilation/registration success never upgrades real hardware verification.
  assert.equal(stateOf(rows, '真实硬件验证'), 'unknown');
  assert.match(rows.at(-1).value, /软件模拟不等同板端/);
});

test('an empty registration is never shown as registered', () => {
  for (const status of ['no_matching_artifacts', 'version_missing']) {
    const rows = deliveryChainState({
      manifest_integrity: {status: 'digest_verified'},
      delivery_chain: {artifact_registration: {status, artifacts_registered: 0,
        reason: status === 'version_missing' ? '目标算法版本不存在，未登记任何产物' : '当前转换任务没有可登记的正式产物'}},
    });
    const row = rows.find(item => item.label === '模型产物登记');
    assert.equal(row.state, 'blocked', status);
    assert.match(row.value, /未登记任何产物|没有可登记的正式产物/, status);
  }
  const retired = deliveryChainState({
    manifest_integrity: {status: 'digest_verified'},
    delivery_chain: {artifact_registration: {status: 'version_retired', artifacts_registered: 0,
      reason: '目标版本处于退休或删除中，禁止重新登记产物'}},
  }).find(item => item.label === '模型产物登记');
  assert.equal(retired.state, 'unknown');
  assert.match(retired.value, /版本已退休/);
});

test('a broken manifest blocks delivery even when the publish request exists', () => {
  const rows = deliveryChainState({
    manifest_integrity: {status: 'digest_mismatch'},
    delivery_chain: {
      artifact_registration: {status: 'failed', error_code: 'ValueError',
        reason: 'manifest_digest 与不可变字段重算结果不一致'},
      publish_request: {status: 'not_requested', reason: '自动发布未启用'},
    },
    hardware_verified: false,
  });
  assert.equal(stateOf(rows, '产物清单完整性'), 'blocked');
  assert.equal(stateOf(rows, '模型产物登记'), 'blocked');
  assert.match(rows.find(row => row.label === '模型产物登记').value, /重算结果不一致/);
  // "Not requested" is not a failure and must not read like one.
  assert.equal(stateOf(rows, '新畅联发布请求'), 'skip');
  assert.match(rows.find(row => row.label === '新畅联发布请求').value, /未请求自动发布/);
});

test('an unbound conversion says so instead of pretending to be queued', () => {
  const rows = deliveryChainState({
    manifest_integrity: {status: 'digest_recorded'},
    delivery_chain: {artifact_registration: {status: 'not_bound', reason: '转换任务未绑定正式算法版本'}},
  });
  assert.equal(stateOf(rows, '产物清单完整性'), 'pending');
  assert.equal(stateOf(rows, '模型产物登记'), 'unknown');
  assert.match(rows.find(row => row.label === '模型产物登记').value, /未绑定正式版本/);
  assert.equal(stateOf(rows, '真实硬件验证'), 'unknown');
});

test('legacy manifests and recorded hardware results are reported honestly', () => {
  const rows = deliveryChainState({
    manifest_integrity: {status: 'legacy_unverified_digest'},
    hardware_verified: true,
  });
  assert.equal(stateOf(rows, '产物清单完整性'), 'unknown');
  assert.equal(stateOf(rows, '真实硬件验证'), 'ok');
});

test('records without delivery facts render nothing', () => {
  assert.deepEqual(deliveryChainState(null), []);
  assert.deepEqual(deliveryChainState({}), []);
  assert.deepEqual(deliveryChainState({delivery_chain: {publish_request: {status: 'unknown'}}}), []);
});

test('the workbench renders the projection without owning the mapping', () => {
  const ui = fs.readFileSync(
    new URL('../../static/modules/conversion-workbench-ui.js', import.meta.url), 'utf8');
  assert.match(ui, /window\.ConversionDeliveryState\?\.deliveryChainState/);
  assert.match(ui, /data-conversion-delivery/);
  assert.match(ui, /dataset\.deliveryState/);
  const indexPath = fileURLToPath(new URL('../../static/index.html', import.meta.url));
  const index = fs.readFileSync(indexPath, 'utf8');
  assert.match(index, /conversion-delivery-state\.js/);
  assert.ok(index.indexOf('conversion-delivery-state.js') < index.indexOf('conversion-workbench-ui.js'));
});
