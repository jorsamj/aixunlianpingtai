<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue';
import { useReadScope } from '../composables/useReadScope';
import { request } from './http';
import { readWorkspaceSession, useWorkspace, workspaceActorKey } from './main';
import { motherModelReceiptKeys } from '../../../static/modules/mother-model-receipts.js';
import { verificationReasonText, verificationStatusLabel } from './verification-reasons';

interface ScanTask {
  task_id: string;
  status: string;
  result?: { status: string; diagnostics?: { code: string; message: string }[]; skipped_entries?: number };
}

interface CandidatePage {
  items: { candidate_id: string | null; asset_id?: string; name: string; size_bytes: number; source?: string;
    sha256?: string; validation_status?: string; validation_error?: string }[];
  total: number;
  has_next: boolean;
}

interface OperationResult {
  succeeded: number; failed: number; skipped: number; pending: number;
  items: { candidate_id: string; name: string; status: string; reason?: string }[];
}

interface RegistrationTask {
  task_id: string; status: string; operation_type?: string; result?: OperationResult; operation?: OperationResult;
}

const actor = useWorkspace().actorKey;
const [provider, username] = actor ? JSON.parse(actor) as [string, string] : ['', ''];
const keys = motherModelReceiptKeys({authenticated:!!actor,provider,user:{username}});
const lifetime = new AbortController();
const reads = useReadScope(lifetime);
onBeforeUnmount(() => lifetime.abort());
const taskId = ref(keys ? sessionStorage.getItem(keys.scan) || '' : '');
const task = ref<ScanTask>();
const candidates = ref<CandidatePage>();
const pendingAssets = ref(false);
const validationFilter = ref('');
const page = ref(1);
const root = ref('');
const search = ref('');
const query = ref('');
const selected = ref<Set<string>>(new Set());
const filtered = ref(false);
const confirmed = ref(false);
const operationId = ref(keys ? sessionStorage.getItem(keys.registration) || '' : '');
const operation = ref<RegistrationTask>();
const operationResults = computed(() => operation.value?.result || operation.value?.operation);
const registering = ref(false);
let registrationRequest = '';
let admissionKey = '';
const submitting = ref(false);
const submitError = ref('');
const hasUnscopedReceipt = !!(sessionStorage.getItem('mother-model-scan-task')
  || sessionStorage.getItem('mother-model-registration-task'));
const labels: Record<string, string> = {
  QUEUED: '等待中心 Worker', RUNNING: '中心 Worker 扫描中', SUCCEEDED: '扫描完成',
  PARTIAL_SUCCESS: '扫描部分完成', FAILED: '扫描失败', CANCELLED: '扫描已取消',
  CANCEL_REQUESTED: '正在取消',
};
const sizeFormat = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 1 });
function displaySize(bytes: number) {
  if (bytes >= 1024 ** 3) return `${sizeFormat.format(bytes / 1024 ** 3)} GiB`;
  if (bytes >= 1024 ** 2) return `${sizeFormat.format(bytes / 1024 ** 2)} MiB`;
  if (bytes >= 1024) return `${sizeFormat.format(bytes / 1024)} KiB`;
  return `${bytes} B`;
}

async function verifyActor(signal: AbortSignal) {
  if (!keys || workspaceActorKey(await readWorkspaceSession(signal)) !== actor) {
    throw new Error('当前会话已变化，请刷新后重新打开母模型扫描。');
  }
  return keys;
}

async function read<T>(endpoint: string, signal: AbortSignal) {
  await verifyActor(signal);
  return request<T>(endpoint, {signal});
}

async function loadCandidates(next = 1) {
  const id = taskId.value;
  const pending = pendingAssets.value;
  if (!id && !pending) return;
  const endpoint = pending ? '/api/v63/base-models/pending-assets'
    : `/api/v63/base-models/discovered/scans/${encodeURIComponent(id)}/items`;
  const filter = pending ? `&status=${encodeURIComponent(validationFilter.value)}` : '';
  await reads.run('candidates', signal => read<CandidatePage>(
    `${endpoint}?page=${next}&q=${encodeURIComponent(query.value)}${filter}`, signal,
  ), value => {
    if (taskId.value !== id || pendingAssets.value !== pending) return;
    page.value = next;
    candidates.value = pending ? {...value, items:value.items.map(row=>({...row,candidate_id:row.asset_id||null}))} : value;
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

function switchCandidates(pending: boolean) {
  pendingAssets.value = pending;
  candidates.value = undefined;
  search.value = '';
  validationFilter.value = '';
  searchCandidates();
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
  await reads.run('operation', signal => read<RegistrationTask>(
    `/api/resource-discovery/tasks/${encodeURIComponent(id)}`, signal,
  ), value => {
    if (operationId.value === id && value.task_id === id) {
      operation.value = value;
      if (value.result) registrationRequest = '';
    }
  });
}

async function register(action: 'register'|'register_and_verify'|'verify') {
  const scanId = taskId.value;
  const verify = action === 'verify';
  if ((!verify && (!scanId || !confirmed.value)) || registering.value) return;
  const ids = [...selected.value].sort();
  const payload = { selection: filtered.value ? 'filtered' : 'explicit', excluded_ids: filtered.value ? ids : [], query: query.value,
    ...(verify ? {asset_ids: filtered.value ? [] : ids, status:validationFilter.value}
      : {candidate_ids:filtered.value ? [] : ids, ownership:'mother_model', action}) };
  const endpoint = verify ? '/api/v63/base-models/pending-assets/verify'
    : `/api/v63/base-models/discovered/scans/${encodeURIComponent(scanId)}/register`;
  const fingerprint = JSON.stringify([endpoint, payload]);
  if (registrationRequest !== fingerprint) {
    registrationRequest = fingerprint;
    admissionKey = Array.from(crypto.getRandomValues(new Uint32Array(4)), value => value.toString(16).padStart(8, '0')).join('');
  }
  registering.value = true;
  submitError.value = '';
  try {
    const scope = await verifyActor(lifetime.signal);
    const response = await request<RegistrationTask>(endpoint, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: lifetime.signal,
      body: JSON.stringify({ ...payload, idempotency_key: admissionKey }),
    });
    if (!response.task_id) throw new Error('服务端未返回登记任务编号');
    operationId.value = response.task_id;
    sessionStorage.setItem(scope.registration, response.task_id);
    operation.value = response;
    if (response.result) registrationRequest = '';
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
  await reads.run('scan', signal => read<ScanTask>(
    `/api/resource-discovery/tasks/${encodeURIComponent(id)}`, signal,
  ), value => {
    if (value.task_id === id && taskId.value === id) task.value = value;
  });
  if (task.value?.task_id === id && task.value.result) await loadCandidates(page.value);
}

async function scan() {
  submitting.value = true;
  submitError.value = '';
  try {
    const scope = await verifyActor(lifetime.signal);
    const value = await request<ScanTask>('/api/v63/base-models/discovered/scan', {
      method: 'POST', signal: lifetime.signal, headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ roots: root.value.trim() ? [root.value.trim()] : [] }),
    });
    if (!value.task_id) throw new Error('服务端未返回扫描任务编号');
    taskId.value = value.task_id;
    sessionStorage.setItem(scope.scan, value.task_id);
    task.value = value;
    candidates.value = undefined;
    pendingAssets.value = false;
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
    <el-alert v-if="hasUnscopedReceipt" title="此标签页有旧版扫描或登记记录。请由有权操作的管理员核对原任务。" type="info" :closable="false" />
    <div class="env-actions scan-toolbar">
      <el-input v-model="root" aria-label="已配置的导入目录" placeholder="留空扫描默认母模型目录" />
      <el-button :loading="submitting" :disabled="reads.busy.scan || registering" @click="scan">扫描授权目录</el-button>
      <el-button :disabled="!taskId || submitting" :loading="reads.busy.scan" @click="loadTask">刷新扫描结果</el-button>
    </div>
    <el-alert v-if="submitError || reads.errors.scan || reads.errors.candidates || reads.errors.operation"
      :title="submitError || reads.errors.scan || reads.errors.candidates || reads.errors.operation" type="error" :closable="false" />
    <section class="scan-results" aria-label="扫描结果及待校验模型">
      <div class="scan-result-heading">
        <h4>{{ pendingAssets ? '已登记待校验' : '扫描结果' }}</h4>
        <p v-if="task || candidates" role="status">
          <span v-if="task">中心 Worker · {{ labels[task.status] || task.status }}</span>
          <span v-if="candidates">{{ candidates.total }} 个{{ pendingAssets ? '待校验模型' : '未登记候选' }}</span>
          <span v-if="task?.result?.skipped_entries">跳过 {{ task.result.skipped_entries }} 项</span>
        </p>
      </div>
      <div class="env-actions">
        <el-button :disabled="!task?.result || !pendingAssets" @click="switchCandidates(false)">扫描候选</el-button>
        <el-button :disabled="pendingAssets" @click="switchCandidates(true)">已登记待校验</el-button>
      </div>
    <ul v-if="task?.result?.diagnostics?.length">
      <li v-for="(entry, index) in task.result.diagnostics" :key="`${entry.code}-${index}`">{{ entry.message }}</li>
    </ul>
    <template v-if="candidates">
      <div class="env-actions scan-filters">
        <el-input v-model="search" maxlength="160" aria-label="查找待处理模型" placeholder="文件名" @keyup.enter="searchCandidates" />
        <el-select v-if="pendingAssets" v-model="validationFilter" aria-label="校验状态" placeholder="校验状态" @change="searchCandidates">
          <el-option label="全部待处理状态" value="" />
          <el-option label="待校验" value="UNVERIFIED" />
          <el-option label="校验失败" value="FAILED" />
          <el-option label="权重无效" value="INVALID" />
          <el-option label="校验中断" value="INTERRUPTED" />
        </el-select>
        <el-button @click="searchCandidates">查询</el-button>
      </div>
      <el-table v-if="candidates.total" :data="candidates.items" size="small" max-height="400">
        <el-table-column label="选择" width="58"><template #default="{ row }">
          <el-checkbox v-if="row.candidate_id" :aria-label="`选择 ${row.name}`" :model-value="filtered !== selected.has(row.candidate_id)"
            @change="toggleCandidate(row.candidate_id)" />
        </template></el-table-column>
        <el-table-column label="文件" min-width="145"><template #default="{row}">
          <span class="scan-cell-text" :title="row.name">{{ row.name }}</span>
          <small v-if="pendingAssets && (row.source || row.sha256)" class="scan-cell-text scan-detail"
            :title="[row.source, row.sha256].filter(Boolean).join(' · ')">
            {{ row.source === 'controller_discovery' ? '本机扫描' : row.source }}<template v-if="row.sha256"> · {{ row.sha256.slice(0,12) }}</template>
          </small>
        </template></el-table-column>
        <el-table-column label="大小" width="90" align="right"><template #default="{row}">
          <span :title="`${row.size_bytes.toLocaleString('zh-CN')} 字节`">{{ displaySize(row.size_bytes) }}</span>
        </template></el-table-column>
        <el-table-column v-if="pendingAssets" label="校验状态" min-width="160"><template #default="{row}">
          <span>{{ verificationStatusLabel(row.validation_status) }}</span>
          <small v-if="row.validation_error" class="scan-detail scan-reason">{{ verificationReasonText(row.validation_error) }}</small>
        </template></el-table-column>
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
      <div v-if="filtered || selected.size" class="env-actions scan-next-action">
        <el-button v-if="pendingAssets" :loading="registering" @click="register('verify')">安全校验所选模型</el-button>
        <template v-else>
          <el-checkbox v-model="confirmed">确认所选权重属于通用母模型</el-checkbox>
          <el-button :loading="registering" :disabled="!confirmed || submitting" @click="register('register')">登记所选模型</el-button>
          <el-button type="primary" :loading="registering" :disabled="!confirmed || submitting" @click="register('register_and_verify')">登记并安全校验</el-button>
        </template>
      </div>
    </template>
    </section>
    <div v-if="operationId" class="env-actions">
      <el-button :loading="reads.busy.operation" @click="loadOperation(); loadCandidates(page)">刷新{{ operation?.operation_type==='mother_model_verification'?'校验':'登记' }}结果</el-button>
      <span v-if="operationResults">{{ operation?.operation_type==='mother_model_verification'?'校验':'登记' }}成功 {{ operationResults.succeeded }}，失败 {{ operationResults.failed }}，跳过 {{ operationResults.skipped }}，待处理 {{ operationResults.pending }}</span>
    </div>
    <ul v-if="operationResults?.items.length">
      <li v-for="item in operationResults.items" :key="item.candidate_id">{{ item.name }} · {{ item.reason || (item.status === 'SUCCEEDED' ? '已登记' : item.status) }}</li>
    </ul>
  </section>
</template>

<style scoped>
.env-actions { display: flex; flex-wrap: wrap; gap: .5rem; margin-block: .5rem; }
.env-actions :deep(.el-input) { max-width: 24rem; }
.env-actions :deep(.el-button) { margin: 0; }
.scan-cell-text { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.scan-detail { color: var(--workspace-muted); }
.scan-reason { display: block; line-height: 1.4; overflow-wrap: anywhere; }
@media (min-width: 740px) {
  .scan-toolbar :deep(.el-input) { flex: 1 1 9rem; min-width: 8rem; }
  .scan-toolbar :deep(.el-button) { flex: none; }
  .scan-results { margin-block: var(--ui-space-3); padding: var(--ui-space-3); border: 1px solid var(--workspace-line); border-radius: var(--ui-radius-panel); }
  .scan-result-heading, .scan-result-heading p { display: flex; flex-wrap: wrap; align-items: baseline; gap: var(--ui-space-2) var(--ui-space-3); }
  .scan-result-heading h4, .scan-result-heading p { margin: 0; }
  .scan-result-heading p { color: var(--workspace-muted); font-size: 13px; }
  .scan-filters :deep(.el-input) { flex: 1 1 10rem; min-width: 8rem; }
  .scan-filters :deep(.el-select) { flex: 0 1 11rem; min-width: 8rem; }
  .scan-next-action { border-top: 1px solid var(--workspace-line); padding-top: var(--ui-space-2); }
}
</style>
