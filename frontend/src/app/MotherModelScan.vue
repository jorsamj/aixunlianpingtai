<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue';
import { useReadScope } from '../composables/useReadScope';
import { request } from './http';

interface ScanTask {
  task_id: string;
  status: string;
  result?: { status: string; diagnostics?: { code: string; message: string }[]; skipped_entries?: number };
}

interface CandidatePage {
  items: { candidate_id: string | null; name: string; size_bytes: number }[];
  total: number;
  has_next: boolean;
}

interface OperationResult {
  succeeded: number; failed: number; skipped: number; pending: number;
  items: { candidate_id: string; name: string; status: string; reason?: string }[];
}

interface RegistrationTask {
  task_id: string; status: string; result?: OperationResult; operation?: OperationResult;
}

const storageKey = 'mother-model-scan-task';
const registrationKey = 'mother-model-registration-task';
const lifetime = new AbortController();
const reads = useReadScope(lifetime);
onBeforeUnmount(() => lifetime.abort());
const taskId = ref(sessionStorage.getItem(storageKey) || '');
const task = ref<ScanTask>();
const candidates = ref<CandidatePage>();
const page = ref(1);
const root = ref('');
const search = ref('');
const query = ref('');
const selected = ref<Set<string>>(new Set());
const filtered = ref(false);
const confirmed = ref(false);
const operationId = ref(sessionStorage.getItem(registrationKey) || '');
const operation = ref<RegistrationTask>();
const operationResults = computed(() => operation.value?.result || operation.value?.operation);
const registering = ref(false);
let registrationRequest = '';
let admissionKey = '';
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
    `/api/v63/base-models/discovered/scans/${encodeURIComponent(id)}/items?page=${next}&q=${encodeURIComponent(query.value)}`, { signal },
  ), value => {
    if (taskId.value !== id) return;
    page.value = next;
    candidates.value = value;
  });
}

function clearSelection() {
  selected.value = new Set();
  filtered.value = false;
  confirmed.value = false;
}

function searchCandidates() {
  query.value = search.value.trim();
  clearSelection();
  void loadCandidates();
}

function selectPage() {
  for (const item of candidates.value?.items || []) {
    if (!item.candidate_id) continue;
    if (filtered.value) selected.value.delete(item.candidate_id);
    else selected.value.add(item.candidate_id);
  }
}

function toggleCandidate(id: string) {
  if (selected.value.has(id)) selected.value.delete(id);
  else selected.value.add(id);
}

async function loadOperation() {
  const id = operationId.value;
  if (!id) return;
  await reads.run('operation', signal => request<RegistrationTask>(
    `/api/resource-discovery/tasks/${encodeURIComponent(id)}`, { signal },
  ), value => {
    if (operationId.value === id) operation.value = value;
  });
}

async function register() {
  const scanId = taskId.value;
  if (!scanId || !confirmed.value || registering.value) return;
  const ids = [...selected.value].sort();
  const payload = { ownership: 'mother_model', selection: filtered.value ? 'filtered' : 'explicit',
    candidate_ids: filtered.value ? [] : ids, excluded_ids: filtered.value ? ids : [], query: query.value };
  const fingerprint = JSON.stringify([scanId, payload]);
  if (registrationRequest !== fingerprint) {
    registrationRequest = fingerprint;
    admissionKey = Array.from(crypto.getRandomValues(new Uint32Array(4)), value => value.toString(16).padStart(8, '0')).join('');
  }
  registering.value = true;
  submitError.value = '';
  try {
    const response = await request<RegistrationTask>(`/api/v63/base-models/discovered/scans/${encodeURIComponent(scanId)}/register`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: lifetime.signal,
      body: JSON.stringify({ ...payload, idempotency_key: admissionKey }),
    });
    if (!response.task_id) throw new Error('服务端未返回登记任务编号');
    operationId.value = response.task_id;
    sessionStorage.setItem(registrationKey, response.task_id);
    operation.value = response;
    clearSelection();
  } catch (error) {
    if (!lifetime.signal.aborted) submitError.value = (error as Error).message;
  } finally {
    registering.value = false;
  }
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
    clearSelection();
  } catch (error) {
    if (!lifetime.signal.aborted) submitError.value = (error as Error).message;
  } finally {
    submitting.value = false;
  }
}

void loadTask();
void loadOperation();
</script>

<template>
  <section class="env-card" aria-label="本机母模型扫描">
    <header class="env-card-head"><h3>本机母模型扫描</h3></header>
    <div class="env-actions">
      <el-input v-model="root" aria-label="已配置的导入目录" placeholder="留空扫描默认母模型目录" />
      <el-button :loading="submitting" :disabled="reads.busy.scan || registering" @click="scan">扫描授权目录</el-button>
      <el-button :disabled="!taskId || submitting" :loading="reads.busy.scan" @click="loadTask">刷新扫描结果</el-button>
    </div>
    <p v-if="task" role="status">中心 Worker · {{ labels[task.status] || task.status }}</p>
    <el-alert v-if="submitError || reads.errors.scan || reads.errors.candidates || reads.errors.operation"
      :title="submitError || reads.errors.scan || reads.errors.candidates || reads.errors.operation" type="error" :closable="false" />
    <ul v-if="task?.result?.diagnostics?.length">
      <li v-for="(entry, index) in task.result.diagnostics" :key="`${entry.code}-${index}`">{{ entry.message }}</li>
    </ul>
    <p v-if="task?.result?.skipped_entries">跳过 {{ task.result.skipped_entries }} 项</p>
    <template v-if="candidates">
      <h4>待处理模型</h4>
      <div class="env-actions">
        <el-input v-model="search" maxlength="160" aria-label="查找待处理模型" placeholder="文件名" @keyup.enter="searchCandidates" />
        <el-button @click="searchCandidates">查询</el-button>
      </div>
      <p>当前范围有 {{ candidates.total }} 个未登记候选。候选归属和安全资格待确认。</p>
      <el-table v-if="candidates.total" :data="candidates.items" size="small">
        <el-table-column label="选择" width="65"><template #default="{ row }">
          <el-checkbox v-if="row.candidate_id" :aria-label="`选择 ${row.name}`" :model-value="filtered !== selected.has(row.candidate_id)"
            @change="toggleCandidate(row.candidate_id)" />
        </template></el-table-column>
        <el-table-column prop="name" label="文件" />
        <el-table-column prop="size_bytes" label="大小（字节）" width="150" />
      </el-table>
      <div v-if="candidates.has_next || page > 1" class="env-actions">
        <el-button :disabled="page <= 1 || reads.busy.candidates" @click="loadCandidates(page - 1)">上一页</el-button>
        <el-button :disabled="!candidates.has_next || reads.busy.candidates" @click="loadCandidates(page + 1)">下一页</el-button>
      </div>
      <div v-if="candidates.total" class="env-actions">
        <el-button @click="selectPage">选择本页</el-button>
        <el-button @click="clearSelection(); filtered = true">选择筛选结果</el-button>
        <el-button @click="clearSelection">清除选择</el-button>
        <span>{{ filtered ? `筛选结果，排除 ${selected.size} 项` : `已选择 ${selected.size} 项` }}</span>
      </div>
      <div v-if="filtered || selected.size" class="env-actions">
        <el-checkbox v-model="confirmed">确认所选权重属于通用母模型</el-checkbox>
        <el-button :loading="registering" :disabled="!confirmed || submitting" @click="register">登记所选模型</el-button>
      </div>
    </template>
    <div v-if="operationId" class="env-actions">
      <el-button :loading="reads.busy.operation" @click="loadOperation(); loadCandidates(page)">刷新登记结果</el-button>
      <span v-if="operationResults">登记成功 {{ operationResults.succeeded }}，失败 {{ operationResults.failed }}，跳过 {{ operationResults.skipped }}，待处理 {{ operationResults.pending }}</span>
    </div>
    <ul v-if="operationResults?.items.length">
      <li v-for="item in operationResults.items" :key="item.candidate_id">{{ item.name }} · {{ item.reason || (item.status === 'SUCCEEDED' ? '已登记' : item.status) }}</li>
    </ul>
  </section>
</template>

<style scoped>
.env-actions { display: flex; flex-wrap: wrap; gap: .5rem; margin-block: .5rem; }
.env-actions :deep(.el-input) { max-width: 24rem; }
</style>
