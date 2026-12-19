import test from 'node:test';
import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';

import {annotationTaskView, annotationStageStatistics, buildCandidateDecisions} from '../../static/modules/annotation-task-view.js';
test('execution metrics distinguish absent historical evidence from current measured values',()=>{
  assert.equal(annotationTaskView({}).executionText,'');
  const view=annotationTaskView({generation_execution:{concurrency:2,images_per_second:3,p50_ms:50,p95_ms:90,retries:1}});
  assert.match(view.executionText,/并发上限 2.*3 图\/秒.*P50 50 ms.*P95 90 ms.*重试 1/);
});

test('stage statistics show durable journal counts only and distinguish missing projections', () => {
  assert.equal(annotationStageStatistics({}), null);
  const task = {stage_statistics: {total: 10, success: 6, empty: 2, failed: 2,
    accepted: 5, rejected: 1, unreviewed: 2, boxes: 13, gt_committed: 3}};
  assert.deepEqual(annotationStageStatistics(task), {generated: 8, boxes: 13, failed: 2, pending: 2,
    reviewed: 6, accepted: 5, rejected: 1, gtCommitted: 3, total: 10});
  assert.equal(annotationStageStatistics({stage_statistics: {...task.stage_statistics, gt_committed: 9}}), null);
  assert.equal(annotationStageStatistics({stage_statistics: {...task.stage_statistics, boxes: undefined}}), null);
  assert.equal(annotationStageStatistics({stage_statistics: {...task.stage_statistics, boxes: -1}}), null);
  const app = readFileSync(new URL('../../static/app.js', import.meta.url), 'utf8');
  assert.match(app, /候选图 \$\{stats\.generated\} · 候选框 \$\{stats\.boxes\} · 失败/);
  assert.match(app, /采用 \$\{stats\.accepted\} · 拒绝 \$\{stats\.rejected\} · 待审/);
  assert.match(app, /GT 历史提交记录 \$\{stats\.gtCommitted\}/);
});

test('GT current-state inspection is opt-in, bounded and visibly labels unknown evidence', () => {
  const app = readFileSync(new URL('../../static/app.js', import.meta.url), 'utf8');
  assert.match(app, /onclick="openAiGtAudit60\('/);
  assert.match(app, /window\.openAiGtAudit60=async function\(taskId,cursor=''/);
  assert.match(app, /new URLSearchParams\(\{limit:'50'\}\)/);
  assert.match(app, /\/gt-audit\?\$\{query\}/);
  assert.match(app, /证据不足，无法确认/);
  const listStart = app.indexOf('function taskRow(task)');
  assert.ok(listStart > 0);
  assert.doesNotMatch(app.slice(listStart, listStart + 2000), /gt-audit/);
});

test('annotation task view exposes truthful progress and review action', () => {
  const running = annotationTaskView({status: 'RUNNING', progress: 31.7, completed_count: 38, total_count: 120, failed_count: 7});
  assert.equal(running.progressText, '38 / 120');
  assert.equal(running.percent, 31.7);
  assert.equal(running.canCancel, true);
  assert.equal(running.canReview, false);
  const waiting = annotationTaskView({status: 'AWAITING_CONFIRMATION', summary: {total: 120, failed: 7, boxes: 93}});
  assert.equal(waiting.canReview, true);
  assert.equal(waiting.failed, 7);
});

test('failed or cancelled generation keeps saved candidates and exposes mutually safe recovery actions', () => {
  const interrupted = annotationTaskView({status:'CANCELLED',accepted:false,
    total_count:100,completed_count:7,failed_count:2,
    summary:{total:7,success:4,empty:1,failed:2}});
  assert.equal(interrupted.generated,5);
  assert.equal(interrupted.remaining,93);
  assert.equal(interrupted.canRecoverReview,true);
  assert.equal(interrupted.canRetry,true);
  assert.equal(interrupted.canReview,false);
  const partial = annotationTaskView({status:'AWAITING_CONFIRMATION',accepted:null,
    total_count:100,completed_count:7,failed_count:2,summary:{total:7,success:5,failed:2}});
  assert.equal(partial.canRetry,true);
  assert.equal(partial.canReview,true);
  const alreadyReviewed = annotationTaskView({status:'CANCELLED',accepted:true,
    total_count:100,completed_count:7,summary:{success:5,accepted:5}});
  assert.equal(alreadyReviewed.canRetry,false);
  assert.equal(alreadyReviewed.canRecoverReview,false);
  const finished = annotationTaskView({status:'SUCCEEDED',accepted:false,completed_count:7,total_count:7});
  assert.equal(finished.canRetry,false);
  const app=readFileSync(new URL('../../static/app.js',import.meta.url),'utf8');
  assert.match(app,/review-completed/);
  assert.match(app,/审核已完成部分/);
  assert.match(app,/补跑失败\/未处理/);
});

test('candidate decisions explicitly retain both accepts and rejects', () => {
  const payload = buildCandidateDecisions([
    {image_id: 'a', accepted: true},
    {image_id: 'b', accepted: false},
    {image_id: 'failed', status: 'failed', accepted: true}
  ]);
  assert.deepEqual(payload, {
    decisions: [{image_id: 'a', accepted: true}, {image_id: 'b', accepted: false}],
    reject_unmentioned: true,
    commit: true
  });
});


test('annotation queue number is visible only when backend proves exactness', () => {
  const exact = annotationTaskView({
    task_status: 'WAITING_RESOURCE', status: 'completed',
    resource_queue_position: 2, resource_queue_position_exact: true,
    resource_wait_reason: 'VISION_CAPACITY_BUSY',
  });
  assert.equal(exact.status, 'WAITING_RESOURCE');
  assert.equal(exact.runtimeText, '资源队列第 2 位 · VISION_CAPACITY_BUSY');

  const inexact = annotationTaskView({
    status: 'QUEUED', resource_queue_position: 2, resource_queue_position_exact: false,
  });
  assert.equal(inexact.runtimeText, '');
});


test('annotation recovery execution is surfaced from durable attempt truth', () => {
  const recovery = annotationTaskView({
    task_status: 'RUNNING', status: 'RUNNING', attempt: 3,
    worker_id: 'annotation-worker-2', progress_percent: 48,
    completed_count: 24, total_count: 50,
  });
  assert.equal(recovery.status, 'RUNNING');
  assert.equal(recovery.attempt, 3);
  assert.equal(recovery.runtimeText, '恢复执行 · 第 3 次执行 · Worker annotation-worker-2');
  assert.equal(recovery.percent, 48);
  assert.equal(recovery.canCancel, true);
});

test('review commit stages are explicit and remain active', () => {
  const queued = annotationTaskView({
    status: 'QUEUED', stage: 'review_queued', progress: 70,
    completed_count: 20, total_count: 20,
  });
  assert.equal(queued.statusText, '等待标注入库');
  assert.equal(queued.canReview, false);
  assert.equal(queued.active, true);

  const applying = annotationTaskView({
    status: 'RUNNING', phase: 'APPLYING_REVIEW', progress: 84,
    current_item: '正在统一标签并写入正式标注 12/20',
    completed_count: 20, total_count: 20,
  });
  assert.equal(applying.statusText, '统一标签并入库');
  assert.match(applying.runtimeText, /12\/20/);
  assert.equal(applying.percent, 84);
});

test('terminal task truth wins over a stale review phase', () => {
  const partial = annotationTaskView({
    status: 'PARTIAL_SUCCESS', phase: 'APPLYING_REVIEW',
    current_item: '正在统一标签并写入正式标注 1/1',
    completed_count: 2, total_count: 2, failed_count: 1,
    summary: {success: 1, failed: 1, accepted: 1, gt_committed: 1},
  });
  assert.equal(partial.statusText, '部分成功');
  assert.equal(partial.runtimeText, '');
  assert.equal(partial.failed, 1);
  assert.equal(partial.remaining, 0);
  const succeeded = annotationTaskView({
    status: 'SUCCEEDED', phase: 'REVIEW_QUEUED', current_item: '正在统一标签并写入正式标注 2/2',
    completed_count: 2, total_count: 2, summary: {success: 2, accepted: 2, gt_committed: 2},
  });
  assert.equal(succeeded.statusText, '已完成');
  assert.equal(succeeded.runtimeText, '');
});


test('hard-sample signals reuse the canonical review owner rather than a second annotation UI', () => {
  const app = readFileSync(new URL('../../static/app.js', import.meta.url), 'utf8');
  assert.match(app, /if\(filter==='hard'\)/);
  assert.match(app, /hard_sample_signals/);
  assert.match(app, /原因待确认/);
  assert.match(app, /setAiReviewFilter60\('hard'\)/);
});

test('failed generation remains retryable with saved human decisions before formal finalization',()=>{const task={status:'FAILED',accepted:null,total_count:2,completed_count:2,failed_count:1,summary:{success:1,failed:1,accepted:1}};assert.equal(annotationTaskView(task).canRetry,true);assert.equal(annotationTaskView({...task,accepted:true}).canRetry,false)});
