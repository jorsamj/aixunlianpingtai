import assert from 'node:assert/strict';
import test from 'node:test';

import { TRANSFER_STRATEGY_LABELS, trainingTransferSummary } from '../../static/modules/training-submit.js';

test('transfer preview summary keeps the server strategy and counts as-is', () => {
  const summary = trainingTransferSummary({
    resolved_strategy: 'mapped_transfer',
    mapped_class_count: 1,
    new_class_count: 2,
    plan_digest: 'digest',
    explanation: '来源模型 80 类，本次目标 3 类；其中 1 个类别可继承。',
    source: {kind: 'mother_model', label: 'yolo11s.pt', nc: 80},
    target: {nc: 3, classes: []},
  });
  assert.equal(summary.strategy, 'mapped_transfer');
  assert.equal(summary.strategyLabel, '智能迁移');
  assert.equal(summary.sourceLabel, 'yolo11s.pt');
  assert.equal(summary.sourceNc, 80);
  assert.equal(summary.targetNc, 3);
  assert.equal(summary.mapped, 1);
  assert.equal(summary.fresh, 2);
  assert.equal(summary.planDigest, 'digest');
  // A class-count difference is normal, never presented as an error.
  assert.doesNotMatch(summary.explanation, /错误|失败|异常/);
});

test('transfer summary labels every resolved strategy and ignores empty previews', () => {
  for (const [strategy, label] of Object.entries(TRANSFER_STRATEGY_LABELS)) {
    const summary = trainingTransferSummary({resolved_strategy: strategy, source: {}, target: {}});
    assert.equal(summary.strategyLabel, label);
  }
  assert.equal(trainingTransferSummary(null), null);
  assert.equal(trainingTransferSummary({}), null);
});
