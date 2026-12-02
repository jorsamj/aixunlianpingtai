<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue';
import { useReadScope } from '../composables/useReadScope';
import { request } from './http';

interface ScanTask {
  task_id: string;
  status: string;
  result?: { status: string; diagnostics?: { code: string; message: string }[]; skipped_entries?: number };
}

interface CandidatePage {
  items: { name: string; size_bytes: number }[];
  total: number;
  has_next: boolean;
}

const storageKey = 'mother-model-scan-task';
const lifetime = new AbortController();
const reads = useReadScope(lifetime);
onBeforeUnmount(() => lifetime.abort());
const taskId = ref(sessionStorage.getItem(storageKey) || '');
const task = ref<ScanTask>();
const candidates = ref<CandidatePage>();
const page = ref(1);
const root = ref('');
const submitting = ref(false);
const submitError = ref('');
const labels: Record<string, string> = {
  QUEUED: '等待中心 Worker', RUNNING: '中心 Worker 扫描中', SUCCEEDED: '扫描完成',
  PARTIAL_SUCCESS: '扫描部分完成', FAILED: '扫描失败', CANCELLED: '扫描已取消',
  CANCEL_REQUESTED: '正在取消',
};

async function loadCandidates(next = 1) {
  const id = taskId.value;
  await reads.run('candidates', signal => request<CandidatePage>(
    `/api/v63/base-models/discovered/scans/${encodeURIComponent(id)}/items?page=${next}`, { signal },
  ), value => {
    if (taskId.value !== id) return;
    page.value = next;
    candidates.value = value;
  });
}

async function loadTask() {
  const id = taskId.value;
  if (!id) return;
  await reads.run('scan', signal => request<ScanTask>(
    `/api/resource-discovery/tasks/${encodeURIComponent(id)}`, { signal },
  ), value => {
    if (value.task_id === id && taskId.value === id) task.value = value;
  });
  if (task.value?.task_id === id && task.value.result) await loadCandidates(page.value);
}

async function scan() {
  submitting.value = true;
  submitError.value = '';
  try {
    const value = await request<ScanTask>('/api/v63/base-models/discovered/scan', {
      method: 'POST', signal: lifetime.signal, headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ roots: root.value.trim() ? [root.value.trim()] : [] }),
    });
    if (!value.task_id) throw new Error('服务端未返回扫描任务编号');
    taskId.value = value.task_id;
    sessionStorage.setItem(storageKey, value.task_id);
    task.value = value;
    candidates.value = undefined;
    page.value = 1;
  } catch (error) {
    if (!lifetime.signal.aborted) submitError.value = (error as Error).message;
  } finally {
    submitting.value = false;
  }
}

void loadTask();
</script>

<template>
  <section class="env-card" aria-label="本机母模型扫描">
    <header class="env-card-head"><h3>本机母模型扫描</h3></header>
    <div class="env-actions">
      <el-input v-model="root" aria-label="已配置的导入目录" placeholder="留空扫描默认母模型目录" />
      <el-button :loading="submitting" :disabled="reads.busy.scan" @click="scan">扫描授权目录</el-button>
      <el-button :disabled="!taskId || submitting" :loading="reads.busy.scan" @click="loadTask">刷新扫描结果</el-button>
    </div>
    <p v-if="task" role="status">中心 Worker · {{ labels[task.status] || task.status }}</p>
    <el-alert v-if="submitError || reads.errors.scan || reads.errors.candidates"
      :title="submitError || reads.errors.scan || reads.errors.candidates" type="error" :closable="false" />
    <ul v-if="task?.result?.diagnostics?.length">
      <li v-for="(entry, index) in task.result.diagnostics" :key="`${entry.code}-${index}`">{{ entry.message }}</li>
    </ul>
    <p v-if="task?.result?.skipped_entries">跳过 {{ task.result.skipped_entries }} 项</p>
    <template v-if="candidates">
      <p>共发现 {{ candidates.total }} 个未登记候选。候选归属和安全资格待确认。</p>
      <el-table v-if="candidates.total" :data="candidates.items" size="small">
        <el-table-column prop="name" label="文件" />
        <el-table-column prop="size_bytes" label="大小（字节）" width="150" />
      </el-table>
      <div v-if="candidates.has_next || page > 1" class="env-actions">
        <el-button :disabled="page <= 1 || reads.busy.candidates" @click="loadCandidates(page - 1)">上一页</el-button>
        <el-button :disabled="!candidates.has_next || reads.busy.candidates" @click="loadCandidates(page + 1)">下一页</el-button>
      </div>
    </template>
  </section>
</template>

<style scoped>
.env-actions { display: flex; flex-wrap: wrap; gap: .5rem; margin-block: .5rem; }
.env-actions :deep(.el-input) { max-width: 24rem; }
</style>
