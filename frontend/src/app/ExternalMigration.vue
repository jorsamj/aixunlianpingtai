<script setup lang="ts">
import {computed, onBeforeUnmount, ref, watch} from 'vue';
import {useReadScope} from '../composables/useReadScope';
import {request} from './http';
import {readWorkspaceSession, useWorkspace, workspaceActorKey} from './main';

const props = defineProps<{projectId: string}>();
const workspace = useWorkspace();
const controller = new AbortController();
const reads = useReadScope(controller);
const path = '/api/v63/external-algorithm-platform/migration';
const projectQuery = computed(() => '?project_id=' + encodeURIComponent(props.projectId));
const storageKey = computed(() => 'external-migration:' + JSON.stringify([workspace.actorKey, props.projectId]));
interface Product {product_id: string; name?: string; state?: string}
interface Source {connection: {provider: string; base_url: string}; items: Product[]}
interface Plan {project_id: string; revision: string; task_id: string; can_start: boolean; counts: Record<string, number>; items: Product[]}
interface MigrationTask {
  task_id: string; project_id: string; status: string; stage: string; error?: string;
  metrics?: Record<string, number>;
  result?: {metadata: Record<string, number>; weights: Record<string, number>};
}
const source = ref<Source>();
const selection = ref<string[]>([]);
const plan = ref<Plan>();
const taskId = ref('');
const task = ref<MigrationTask>();
const action = ref('');
const error = ref('');
const isActive = computed(() => ['QUEUED', 'RUNNING', 'CANCEL_REQUESTED'].includes(task.value?.status || ''));
const labels: Record<string, string> = {
  algorithms_new:'待新增算法', algorithms_existing:'已存在算法', versions_new:'待新增版本',
  versions_existing:'已存在版本', weights_to_download:'待下载 Weight', weights_reusable:'可复用文件',
  content_changed:'内容变化', conflicts:'身份冲突', unknown:'无法核验', remote_missing:'远端缺失',
  retired_versions:'受退役保护的版本', metadata_synced:'元数据同步完成', checking_plan:'复核预检',
  syncing_metadata:'同步元数据', downloading_weights:'下载或归档 Weight', committed:'结果已保存',
  QUEUED:'等待 Worker', RUNNING:'运行中', CANCEL_REQUESTED:'正在取消', CANCELLED:'已取消',
  SUCCEEDED:'完成', PARTIAL_SUCCESS:'部分成功', FAILED:'失败', NEW:'待新增', EXISTING:'已存在',
  IDENTITY_CONFLICT:'身份冲突', REMOTE_MISSING:'远端缺失', versions_imported:'已导入版本',
  master_data_pending:'等待主数据对齐的算法', connection_conflicts:'连接身份冲突',
  downloaded:'已下载', storage_uploaded:'已归档', remaining:'剩余', unclassified:'待分类',
  storage_unconfigured:'未配置归档', local_missing:'本地文件缺失', storage_failed:'归档失败',
  failed:'失败', done:'已完成', skipped:'已跳过', versions:'已处理版本',
};
const label = (value: string) => labels[value] || value;
const publicError = (cause: unknown) => String(cause instanceof Error ? cause.message : cause)
  .replace(/https?:\/\/\S+|(?:[A-Za-z]:[\\/]|\/)[^\s，。]+/g, '[地址已隐藏]')
  .replace(/(?:Bearer\s+|(?:token|password|secret|api[_-]?key)\s*[:=]\s*)[^\s,;]+/gi, '[凭据已隐藏]')
  .slice(0, 280);

let timer: ReturnType<typeof setTimeout> | undefined;
function stopTimer() { clearTimeout(timer); }
onBeforeUnmount(() => { stopTimer(); controller.abort(); });
const endpoint = (suffix: string) => path + suffix + projectQuery.value;
const taskPath = (id: string) => '/tasks/' + encodeURIComponent(id);

function showTask(receipt: MigrationTask, id: string) {
  if (receipt.task_id !== id || receipt.project_id !== props.projectId) throw new Error('迁移回执身份不一致');
  task.value = receipt;
  stopTimer();
  if (isActive.value) timer = setTimeout(() => { void refresh(); }, 2500);
}
async function refresh() {
  const id = taskId.value;
  if (!id) return;
  await reads.run('task', signal => request<MigrationTask>(endpoint(taskPath(id)), {signal}),
    receipt => { if (taskId.value === id) { error.value = ''; showTask(receipt, id); } });
}
async function load() {
  stopTimer();
  for (const key of ['source', 'plan', 'task']) reads.cancel(key);
  selection.value = [];
  plan.value = undefined;
  source.value = undefined;
  task.value = undefined;
  taskId.value = '';
  error.value = '';
  if (!workspace.actorKey) return;
  try { taskId.value = sessionStorage.getItem(storageKey.value) || ''; } catch { /* writes require a receipt journal */ }
  await Promise.all([
    reads.run('source', signal => request<Source>(endpoint('/products'), {signal}, 120000), data => { source.value = data; }),
    refresh(),
  ]);
}
watch(() => [workspace.actorKey, props.projectId], () => { void load(); }, {immediate:true});
watch(selection, () => { reads.cancel('plan'); plan.value = undefined; }, {flush:'sync'});

async function preflight() {
  const product_ids = [...selection.value];
  plan.value = undefined;
  await reads.run('plan', signal => request<Plan>(endpoint('/preflight'), {
    signal, method:'POST', body:JSON.stringify({product_ids}),
  }, 120000), result => {
    if (result.project_id !== props.projectId) throw new Error('预检回执项目不一致');
    plan.value = result;
  });
}
async function mutate(kind: 'start'|'cancel'|'retry') {
  const selectedPlan = plan.value;
  const id = kind === 'start' ? selectedPlan?.task_id : taskId.value;
  const actor = workspace.actorKey, project = props.projectId, key = storageKey.value;
  if (action.value || !id || !actor || (kind === 'start' && !selectedPlan?.can_start)) return;
  action.value = kind;
  stopTimer();
  reads.cancel('task');
  error.value = '';
  try {
    const session = await readWorkspaceSession(controller.signal);
    if (workspaceActorKey(session) !== actor || workspace.actorKey !== actor || props.projectId !== project) {
      throw new Error('会话已变化，请重新打开迁移页');
    }
    if (kind === 'start') {
      if (plan.value !== selectedPlan) return;
      sessionStorage.setItem(key, id);
      if (taskId.value !== id) task.value = undefined;
      taskId.value = id;
    }
    const result = await request<MigrationTask>(endpoint(kind === 'start' ? '/tasks' : taskPath(id) + '/' + kind), {
      method:'POST', signal:controller.signal,
      ...(kind === 'start' ? {body:JSON.stringify({product_ids:selection.value, revision:selectedPlan!.revision})} : {}),
    });
    if (workspace.actorKey === actor && props.projectId === project) showTask(result, id);
  } catch (cause) {
    if (!controller.signal.aborted && workspace.actorKey === actor && props.projectId === project) {
      error.value = publicError(cause);
      if (taskId.value) void refresh();
    }
  } finally { action.value = ''; }
}
</script>

<template>
  <div class="migration">
    <header>
      <router-link :to="{name:'platform-integration', params:{projectId}}">返回平台对接</router-link>
      <el-button :loading="reads.busy.source" :disabled="!!action" @click="load">刷新连接</el-button>
    </header>
    <p v-if="error || reads.errors.source || reads.errors.plan || reads.errors.task" role="alert">
      {{ error || publicError(reads.errors.source || reads.errors.plan || reads.errors.task) }}
    </p>
    <section v-if="source">
      <h2>迁移范围</h2>
      <p>来源 {{ source.connection.provider }} · {{ source.connection.base_url }}</p>
      <p>目标 当前项目 {{ projectId }}</p>
      <el-select v-model="selection" :disabled="!!action || isActive" multiple filterable clearable :multiple-limit="32"
        aria-label="选择算法产品" placeholder="选择算法产品">
        <el-option v-for="item in source.items" :key="item.product_id" :label="item.name + ' · ' + item.product_id" :value="item.product_id"/>
      </el-select>
      <el-button :disabled="!selection.length || !!action || isActive" :loading="reads.busy.plan" @click="preflight">只读预检</el-button>
    </section>
    <section v-if="plan">
      <h2>迁移预检</h2>
      <dl><div v-for="(count, name) in plan.counts" :key="name"><dt>{{ label(name) }}</dt><dd>{{ count }}</dd></div></dl>
      <ul><li v-for="item in plan.items" :key="item.product_id">{{ item.name || item.product_id }} · {{ label(item.state || '') }}</li></ul>
      <el-button type="primary" :loading="action === 'start'"
        :disabled="!plan.can_start || !!action || isActive || taskId === plan.task_id" @click="mutate('start')">确认迁移</el-button>
      <p v-if="!plan.can_start">请处理身份冲突或核对远端缺失后重新预检。</p>
    </section>
    <section v-if="taskId">
      <h2>迁移任务</h2>
      <p>{{ taskId }} · {{ label(task?.status || '等待查询回执') }}<span v-if="task?.stage"> · {{ label(task.stage) }}</span></p>
      <p v-if="task?.error" role="alert">{{ publicError(task.error) }}</p>
      <dl v-if="task?.metrics"><div v-for="(count, name) in task.metrics" v-show="typeof count === 'number'" :key="name"><dt>{{ label(name) }}</dt><dd>{{ count }}</dd></div></dl>
      <el-button :loading="reads.busy.task" :disabled="!!action" @click="refresh">查询原任务</el-button>
      <el-button v-if="['QUEUED','RUNNING'].includes(task?.status || '')" :disabled="!!action" @click="mutate('cancel')">取消迁移</el-button>
      <el-button v-if="['FAILED','PARTIAL_SUCCESS','CANCELLED'].includes(task?.status || '')" :disabled="!!action" @click="mutate('retry')">继续原任务</el-button>
      <div v-if="task?.result">
        <h3>迁移报告</h3>
        <dl><div v-for="(count, name) in task.result.metadata" :key="name"><dt>{{ label(name) }}</dt><dd>{{ count }}</dd></div></dl>
        <dl><div v-for="(count, name) in task.result.weights" :key="name"><dt>{{ label(name) }}</dt><dd>{{ count }}</dd></div></dl>
      </div>
    </section>
  </div>
</template>

<style scoped>
.migration { display: grid; gap: 16px; padding: 24px; color: #1f2329; }
header { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
h2, h3 { margin: 0 0 12px; font-size: 16px; }
section { min-width: 0; padding: 16px; border: 1px solid #e5e6eb; border-radius: 8px; }
.el-select { width: min(420px, 100%); margin: 0 12px 8px 0; }
dl { display: flex; flex-wrap: wrap; gap: 8px 24px; }
dl div { display: flex; align-items: baseline; gap: 8px; }
dt { color: #555; }
dd { margin: 0; font-weight: 600; }
p { overflow-wrap: anywhere; }
[role="alert"] { color: #a52820; }
.migration :deep(.el-alert) { margin-block: 12px; }
.migration section { margin-block: 16px; }
</style>
