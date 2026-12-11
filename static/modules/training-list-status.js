import {canonicalTaskStatus,trainingDisplayStatus} from './task-runtime-truth.js?v=422424';

const TERMINAL_STATUSES = new Set([
  'done',
  'finished',
  'completed',
  'succeeded',
  'success',
  'failed',
  'stopped',
  'cancelled',
  'canceled',
  'blocked_by_environment',
  'blocked_by_hardware',
]);
export function statusBucket(job) {
  const status = trainingDisplayStatus(job);
  if (['running', 'starting', 'pausing', 'paused', 'resuming', 'stopping', 'cancel_requested'].includes(status)) return 'running';
  if (['queued', 'waiting', 'pending'].includes(status)) return 'queued';
  if (['done', 'finished', 'completed', 'succeeded', 'success'].includes(status)) return 'completed';
  if (['failed', 'blocked_by_environment', 'blocked_by_hardware'].includes(status)) return 'failed';
  if (['stopped', 'cancelled', 'canceled'].includes(status)) return 'stopped';
  return TERMINAL_STATUSES.has(status) ? 'stopped' : 'queued';
}

export function trainingTaskStatusCounts(jobs = []) {
  const result = {all: 0, running: 0, queued: 0, completed: 0, failed: 0, stopped: 0};
  for (const job of Array.isArray(jobs) ? jobs : []) {
    result.all += 1;
    result[statusBucket(job)] += 1;
  }
  return result;
}


export const groupStatus = canonicalTaskStatus;
