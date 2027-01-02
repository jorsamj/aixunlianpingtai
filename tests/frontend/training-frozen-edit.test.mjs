import test from 'node:test';
import assert from 'node:assert/strict';
import {
  changeFrozenExclusions, confirmedFrozenExclusions, confirmFrozenEdit, frozenEdit,
  pendingFrozenEdit, settledFrozenEdit,
} from '../../static/modules/training-draft.js';

const revision = {
  repository_revision: 1, annotation_revision: 1, usage_revision: 1,
  negative_pool_revision: 1, negative_confirmation_revision: 1,
};
const members = Array.from({length: 8}, (_, index) => 'm' + (index + 1));

function session(edit, {failFirst = false} = {}) {
  let current = edit, requests = 0, fail = failFirst;
  const calls = [];
  const confirm = (options = {}) => confirmFrozenEdit(current, {role: 'train'}, {
    write: value => { current = value; },
    requestId: () => 'request-' + (++requests),
    derive: async body => {
      calls.push(body);
      if (fail) { fail = false; throw new TypeError('connection reset'); }
      const ids = members.filter(id => !body.excluded_image_ids.includes(id));
      return {selection_ref: 'child-' + body.request_id, parent_ref: current.parent.selection_ref,
        role: body.role, count: ids.length};
    },
    ...options,
  });
  return {confirm, calls, get current() { return current; }, set current(value) { current = value; }};
}

test('a confirmed receipt is reused only for the exact exclusion list it froze', async () => {
  const s = session(frozenEdit({selection_ref: 'trainselection_parent', count: 8}, revision));
  s.current = changeFrozenExclusions(s.current, ['m8']);
  const confirmed = await s.confirm();
  assert.equal(confirmed.count, 7);
  assert.equal(settledFrozenEdit(s.current).count, 7);
  assert.deepEqual(confirmedFrozenExclusions(s.current), ['m8']);

  const edited = changeFrozenExclusions(s.current, []);
  assert.equal(settledFrozenEdit(edited), null);
  assert.deepEqual(confirmedFrozenExclusions(edited), ['m8']);
});

test('an expired parent refuses a newer edit instead of returning the older receipt', async () => {
  const s = session(frozenEdit({selection_ref: 'trainselection_parent', count: 8}, revision));
  s.current = changeFrozenExclusions(s.current, ['m8']);
  await s.confirm();
  s.current = changeFrozenExclusions(s.current, []);
  const calls = s.calls.length;

  await assert.rejects(s.confirm({parentExpired: true}), /原冻结范围已过期.*尚未确认的排除修改无法提交/);
  assert.equal(s.calls.length, calls);

  const receipt = await s.confirm({parentExpired: false});
  assert.equal(s.calls.length, calls + 1);
  assert.deepEqual(s.calls.at(-1).excluded_image_ids, []);
  assert.equal(receipt.count, 8);
});

test('an already-sent confirmation is still released after the parent expires', async () => {
  const s = session(frozenEdit({selection_ref: 'trainselection_parent', count: 8}, revision), {failFirst: true});
  s.current = changeFrozenExclusions(s.current, ['m8']);
  await assert.rejects(s.confirm(), TypeError);
  assert.equal(pendingFrozenEdit(s.current), true);
  const first = s.calls[0].request_id;

  const receipt = await s.confirm({parentExpired: true});
  assert.equal(s.calls.length, 2);
  assert.equal(s.calls[1].request_id, first);
  assert.equal(receipt.count, 7);
  assert.equal(pendingFrozenEdit(s.current), false);
  assert.equal(settledFrozenEdit(s.current).count, 7);
});

test('a fresh Train freeze without exclusions still reuses the parent reference', async () => {
  const s = session(frozenEdit({selection_ref: 'trainselection_parent', count: 8}, revision));
  const receipt = await s.confirm({parentExpired: false});
  assert.equal(receipt.selection_ref, 'trainselection_parent');
  assert.equal(s.calls.length, 0);
  assert.equal(s.current.confirmed, null);
});
