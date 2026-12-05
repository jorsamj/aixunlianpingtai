<script setup lang="ts">
/** One independent-evaluation Task, read through the existing task owners.
 *
 * The TaskRepository stays the only lifecycle authority: this panel only reads the
 * task truth and its durable log, and cancels through the same unified cancel
 * route every other task kind uses. It never invents progress or a status.
 */
import {computed, onBeforeUnmount, ref, watch} from 'vue';
import {browseError} from '../api/model-browse';
import {
  cancelEvaluationTask, readEvaluationTask, readEvaluationTaskLog,
  runStatusLabel, type EvaluationTaskTruth,
} from '../api/model-evaluation';
import {useReadScope} from '../composables/useReadScope';
import ReadOnlyFacts from './ReadOnlyFacts.vue';

const props = defineProps<{projectId: string; taskId: string; evaluationId?: string}>();
const emit = defineEmits<{close: []}>();

const controller = new AbortController();
onBeforeUnmount(() => controller.abort());
const reads = useReadScope(controller);
const task = ref<EvaluationTaskTruth>();
const log = ref('');
const cancelBusy = ref(false);
const notice = ref('');
const error = ref('');
const TERMINAL = new Set(['SUCCEEDED', 'FAILED', 'CANCELLED', 'PARTIAL_SUCCESS',
  'BLOCKED_BY_ENVIRONMENT', 'BLOCKED_BY_HARDWARE']);

const terminal = computed(() => TERMINAL.has(String(task.value?.status || '')));
const statusLabel = computed(() => runStatusLabel(String(task.value?.status || '')).text);
const progress = computed(() => {
  const value = Number(task.value?.progress);
  return Number.isFinite(value) ? Math.max(0, Math.min(100, value)) : null;
});

function load() {
  if (!props.taskId) return Promise.resolve();
  return reads.run('evaluation-task', signal => readEvaluationTask(props.projectId, props.taskId, signal),
    value => { task.value = value; });
}

function loadLog() {
  if (!props.taskId) return Promise.resolve();
  return reads.run('evaluation-task-log', signal => readEvaluationTaskLog(
    props.projectId, props.taskId, signal,
  ).then(text => text.slice(-120000)), value => { log.value = value; });
}

async function cancel() {
  if (!props.taskId || terminal.value) return;
  cancelBusy.value = true;
  notice.value = '';
  error.value = '';
  try {
    const value = await cancelEvaluationTask(props.projectId, props.taskId);
    task.value = value;
    notice.value = '已提交取消请求，终态以任务状态为准。';
    await load();
  } catch (failure) {
    error.value = browseError(failure);
  } finally {
    cancelBusy.value = false;
  }
}

watch(() => props.taskId, () => {
  task.value = undefined;
  log.value = '';
  void load();
  void loadLog();
}, {immediate: true});
</script>

<template>
  <el-drawer :model-value="true" :with-header="false" size="min(680px,100vw)"
    class="evaluation-task" @close="emit('close')">
    <div class="task-shell">
      <header class="task-head">
        <div>
          <p class="eyebrow">独立评测任务</p>
          <h2>{{ evaluationId ? '评测执行任务' : '任务详情' }}</h2>
          <p class="hint">{{ statusLabel }}<template v-if="progress !== null"> · {{ progress }}%</template></p>
        </div>
        <el-button text aria-label="关闭任务详情" @click="emit('close')">关闭</el-button>
      </header>

      <p v-if="error" role="alert" class="error">{{ error }}</p>
      <p v-if="reads.errors['evaluation-task']" role="alert" class="error">
        {{ browseError(new Error(reads.errors['evaluation-task'])) }}</p>
      <el-skeleton v-if="!task && reads.busy['evaluation-task']" :rows="3" animated/>

      <section v-if="task" class="task-card">
        <ReadOnlyFacts :fields="[
          ['任务状态', statusLabel],
          ['阶段', task.stage || '未提供'],
          ['进度', progress === null ? '未提供' : progress + '%'],
          ['创建时间', task.created_at || '未记录'],
          ['开始时间', task.started_at || '未记录'],
          ['结束时间', task.finished_at || '尚未结束'],
          ['尝试代次', task.attempt ?? '未记录'],
          ['失败原因', task.error || '无'],
        ]"/>
        <el-progress v-if="progress !== null" :percentage="progress" :show-text="false" :stroke-width="6"/>
        <div class="actions">
          <el-button type="danger" plain :disabled="terminal || cancelBusy" :loading="cancelBusy"
            @click="cancel">取消任务</el-button>
          <span v-if="terminal" class="hint">任务已结束，不能再次取消。</span>
        </div>
        <p v-if="notice" class="hint">{{ notice }}</p>
      </section>

      <section class="task-card">
        <header class="card-head"><h3>运行日志</h3>
          <el-button text :loading="reads.busy['evaluation-task-log']" @click="loadLog">刷新</el-button></header>
        <p v-if="reads.errors['evaluation-task-log']" role="alert" class="error">
          {{ browseError(new Error(reads.errors['evaluation-task-log'])) }}</p>
        <pre v-if="log" class="log">{{ log }}</pre>
        <p v-else-if="!reads.busy['evaluation-task-log']" class="hint">该任务尚未产生日志。</p>
      </section>
    </div>
  </el-drawer>
</template>

<style scoped>
.task-shell { display: flex; flex-direction: column; gap: var(--ui-space-3); }
.task-head { display: flex; justify-content: space-between; align-items: flex-start; gap: var(--ui-space-3); }
.task-head h2 { margin: 2px 0 4px; font-size: var(--ui-font-heading); font-weight: var(--ui-weight-heading); }
.eyebrow { margin: 0; font-size: var(--ui-font-small); color: var(--ui-text-secondary); letter-spacing: .04em; }
.task-card { border: 1px solid var(--ui-border); border-radius: var(--ui-radius-panel); background: var(--ui-surface); padding: var(--ui-space-3); display: flex; flex-direction: column; gap: var(--ui-space-2); }
.card-head { display: flex; align-items: center; justify-content: space-between; }
.card-head h3 { margin: 0; font-size: var(--ui-font-body); }
.actions { display: flex; align-items: center; gap: var(--ui-space-2); flex-wrap: wrap; }
.log { margin: 0; max-height: 360px; overflow: auto; padding: var(--ui-space-2); border-radius: var(--ui-radius-control); background: var(--ui-surface-muted); font-family: ui-monospace, monospace; font-size: 12px; white-space: pre-wrap; overflow-wrap: anywhere; }
.hint { margin: 0; font-size: var(--ui-font-small); color: var(--ui-text-secondary); }
.error { margin: 0; font-size: 13px; color: var(--ui-danger); }
</style>
