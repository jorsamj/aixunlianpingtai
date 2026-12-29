<script setup lang="ts">
import {computed, nextTick, onMounted, onUnmounted, reactive, ref, watch} from 'vue';
import {ElMessageBox} from 'element-plus';
import {Connection, Edit, MoreFilled, Refresh} from '@element-plus/icons-vue';
import {useRoute,useRouter} from 'vue-router';
import {buildStorageSourcePayload, STORAGE_TYPE_LABELS} from '../../../static/modules/storage.js';
import {request} from './http';
import {useWorkspace} from './main';
import {legacyUrl} from './navigation';
import StorageRescan from './StorageRescan.vue';
import StorageImport from './StorageImport.vue';
import {storageAddress, storageError, storageHealthLabel, storageResponseUnknown, storageSourcesUrl, storageSourceUrl, type StorageSource} from './storage-management';

const {projectId} = defineProps<{projectId: string}>();
const workspace=useWorkspace();
const storageLegacyHref = legacyUrl(projectId, '存储配置');
const route=useRoute(),router=useRouter();
const sections={sources:'存储源',archive:'产物归档',lifecycle:'容量与生命周期',imports:'导入任务'};
const currentSection=computed(()=>Object.hasOwn(sections,String(route.query.section))?String(route.query.section):'sources');
function setSection(section:string){
  void router.replace({query:{...route.query,section:section==='sources'?undefined:section}});
}
const project = encodeURIComponent(projectId);
const scope = new AbortController();
const sources = ref<StorageSource[]>([]);
const loading = ref(false);
const busy = ref(false);
const error = ref('');
const readError = ref('');
const sourcesUpdated = ref('');
const notice = ref('');
const editOpen = ref(false);
const editing = ref<StorageSource>();
const editorBody = ref<HTMLFormElement|null>(null);
const editorSaveScroll = ref<number|null>(null);
const scanSource = ref<StorageSource>();
const importOpen = ref(false);
const importRecoveryId = ref('');
function importRecoveryKey(){
  if(!workspace.actorKey||!projectId)return '';
  return 'storage-import-recovery:v1:'+JSON.stringify([workspace.actorKey,projectId]);
}
function readImportRecovery(){
  if(!workspace.actorKey||!projectId)return '';
  try{
    const raw=sessionStorage.getItem(importRecoveryKey());
    if(!raw)return '';
    const record=JSON.parse(raw);
    if(!record||record.version!==1||typeof record.task_id!=='string')return '';
    return record.task_id.trim();
  }catch{return ''}
}
function syncImportRecovery(){importRecoveryId.value=readImportRecovery()}
watch(()=>[workspace.actorKey,projectId],syncImportRecovery,{immediate:true});
const reviewSource = ref<StorageSource>();
const refsCount = ref<number>();
const refsError = ref('');
const diagnostics = ref<string>();
interface LifecycleSummary {
  ok: boolean;
  project_id: string;
  sampled_at?: string;
  metrics?: Record<string, {value?: number | null; scope?: string}>;
}
interface ArtifactStorageSummary {
  ok?: boolean;
  config?: {storage_source_id?: string; root_prefix?: string; auto_upload_enabled?: boolean};
  artifact_storage?: {endpoint?: string; bucket?: string; public_base_url?: string; credential_configured?: boolean};
}
const sampled = ref<LifecycleSummary>();
const artifacts = ref<ArtifactStorageSummary>();
const artifactsError = ref('');
const artifactsLoading = ref(false);
const lifecycleLabels = {
  original_index_logical_bytes: '原素材索引逻辑量',
  gt_index_logical_bytes: 'GT 索引逻辑量',
  thumbnail_cache_logical_bytes: '缩略图缓存逻辑量',
  shared_cache_logical_bytes: '共享素材缓存逻辑量',
  worker_workspace_logical_bytes: 'Worker 临时空间逻辑量',
  reclaimable_logical_bytes: '可回收逻辑量',
  cleanup_pending_tasks: '待清理任务',
  cleanup_failed_tasks: '清理失败任务',
};
function humanBytes(value:number){
  if(!Number.isFinite(value)||value<0)return '未获取';
  const units=['B','KB','MB','GB','TB'];let index=0;let size=value;
  while(size>=1024&&index<4){size/=1024;index++}
  return `${size.toFixed(index?1:0)} ${units[index]}`;
}
const sourceSummary = computed(()=>{
  const list = sources.value;
  return {
    total: list.length,
    enabled: list.filter(row=>row.enabled).length,
    secrets: list.filter(row=>row.secret_configured).length,
    unchecked: list.filter(row=>!row.health_status||row.health_status==='UNKNOWN').length,
  };
});
const healthTone=(status?:string)=>status==='OK'||status==='HEALTHY'?'success':status==='UNKNOWN'||!status?'info':'danger';
const lifecycle = computed(() => Object.entries(lifecycleLabels).map(([key, label]) => {
  const metric = sampled.value?.metrics?.[key];
  const tasks = key.endsWith('_tasks');
  return {key, label, tasks, scope: metric?.scope || '—',
    value: typeof metric?.value === 'number'
      ? `${metric.value.toLocaleString()} ${tasks ? '项' : 'B'}${tasks ? '' : ' · ' + humanBytes(metric.value)}`
      : '未获取'};
}));
const usageLoading = ref(false);
const usageError = ref('');const freshForm = () => ({
  name: '', type: 'local', enabled: true, root: '', endpoint: '', bucket: '', region: '',
  public_base_url: '', prefix: '', base_url: '', namespace: '', use_ssl: true,
  protect_existing_objects: true, access_key_id: '', access_key_secret: '', secret_access_key: '', token: '',
});
const form = reactive(freshForm());
const nameError=computed(()=>error.value==='请输入存储源名称。');
const credentialError=computed(()=>error.value==='AccessKey 和 Secret 必须同时填写。');
const configFields = computed<{key: 'root'|'endpoint'|'bucket'|'region'|'public_base_url'|'prefix'|'base_url'|'namespace'; label: string}[]>(() => {
  if (form.type === 'oss') return [
    {key: 'endpoint', label: 'Endpoint'}, {key: 'bucket', label: 'Bucket'},
    {key: 'public_base_url', label: '外网地址'}, {key: 'prefix', label: '素材目录'},
  ];
  if (form.type === 's3') return [
    {key: 'endpoint', label: 'Endpoint'}, {key: 'region', label: 'Region'},
    {key: 'bucket', label: 'Bucket'}, {key: 'prefix', label: 'Prefix'},
  ];
  if (form.type === 'remote') return [
    {key: 'base_url', label: '服务器地址'}, {key: 'namespace', label: '命名空间'}, {key: 'root', label: '根目录'},
  ];
  return [{key: 'root', label: '根目录'}];
});

function clearCredentials() {
  form.access_key_id = '';
  form.access_key_secret = '';
  form.secret_access_key = '';
  form.token = '';
}
function elementBody(){return editorBody.value?.closest<HTMLElement>('.el-dialog__body')}
function preserveEditorScroll(position:number){
  const body=elementBody();
  if(!body?.isConnected)return;
  void nextTick(()=>{
    if(body.isConnected)body.scrollTop=Math.min(position,Math.max(0,body.scrollHeight-body.clientHeight));
  });
}
function changeType(){
  const position=elementBody()?.scrollTop??0;
  clearCredentials();
  preserveEditorScroll(position);
}
function rememberEditorSaveScroll(){editorSaveScroll.value=elementBody()?.scrollTop??null}
function openEditor(source?: StorageSource) {
  editing.value = source;
  editorSaveScroll.value = null;
  Object.assign(form, freshForm());
  if (source) Object.assign(form, {name: source.name, type: source.type, enabled: source.enabled});
  error.value = '';
  notice.value = '';
  editOpen.value = true;
  void resetEditorScroll();
}
async function resetEditorScroll() {
  await nextTick();
  const body = elementBody();
  if (body) body.scrollTop = 0;
}
function closeEditor() {
  clearCredentials();
  editing.value = undefined;
}
async function load() {
  if (loading.value) return;
  loading.value = true;
  try {
    const result = await request<{items: StorageSource[]}>(storageSourcesUrl, {signal: scope.signal});
    if (!Array.isArray(result.items)) throw new Error('Invalid storage source response');
    sources.value = result.items;
    readError.value = '';
    sourcesUpdated.value = new Date().toLocaleTimeString('zh-CN',{hour12:false});
  } catch (cause) {
    if (!scope.signal.aborted) readError.value = storageError(cause, '读取存储来源失败');
  } finally {
    loading.value = false;
  }
}
async function mutate(url: string, options: RequestInit, label: string, valid: (result: unknown) => boolean) {
  if (busy.value || loading.value) return false;
  busy.value = true;
  error.value = '';
  notice.value = '';
  try {
    const result = await request(url, options);
    if (!valid(result)) throw new Error('Unverified storage mutation');
    notice.value = `${label}已完成。`;
    return true;
  } catch (cause) {
    if (!scope.signal.aborted) error.value = storageResponseUnknown(cause)
      ? `${label}结果未知。请核对当前列表及连接状态后再操作。`
      : storageError(cause, `${label}失败`);
    return false;
  } finally {
    if (!scope.signal.aborted) await load();
    busy.value = false;
  }
}
async function save() {
  if (busy.value || loading.value) return;
  const source = editing.value;
  const editorContainer = elementBody();
  const readingPosition = editorSaveScroll.value ?? editorContainer?.scrollTop ?? 0;
  editorSaveScroll.value = null;
  let payload: ReturnType<typeof buildStorageSourcePayload>;
  try {
    payload = buildStorageSourcePayload(form);
  } catch {
    error.value = 'AccessKey 和 Secret 必须同时填写。';
    preserveEditorScroll(readingPosition);
    return;
  }
  if (!payload.name) {
    error.value = '请输入存储源名称。';
    preserveEditorScroll(readingPosition);
    return;
  }
  // Omit config on PATCH so existing storage identity and all config fields stay intact.
  const body = source
    ? {name: payload.name, ...(payload.enabled !== source.enabled ? {enabled: payload.enabled} : {}), credentials: payload.credentials}
    : payload;
  const saved = await mutate(source ? storageSourceUrl(source.id) : storageSourcesUrl,
    {method: source ? 'PATCH' : 'POST', body: JSON.stringify(body)}, '保存配置', result => {
      const row = result as Partial<StorageSource>;
      return !!row?.id && (!source || row.id === source.id) && row.name === payload.name;
    });
  if (saved) {
    clearCredentials();
    editOpen.value = false;
  } else preserveEditorScroll(readingPosition);
}
async function testConnection(source: StorageSource) {
  try {
    await ElMessageBox.confirm('此操作会在存储源写入、读取并删除测试对象。', `测试连接 · ${source.name}`);
  } catch {
    return;
  }
  if (scope.signal.aborted) return;
  await mutate(storageSourceUrl(source.id) + '/test', {method: 'POST'}, '连接与读写删除测试', result => {
    const row = result as {ok?: boolean; source?: StorageSource};
    return row?.ok === true && row.source?.id === source.id;
  });
}
function setDefault(source: StorageSource) {
  void mutate(storageSourceUrl(source.id) + '/default', {method: 'POST'}, '设置默认存储',
    result => (result as StorageSource)?.id === source.id && (result as StorageSource)?.is_default === true);
}
function toggle(source: StorageSource) {
  const enabled = !source.enabled;
  void mutate(storageSourceUrl(source.id), {method: 'PATCH', body: JSON.stringify({enabled})},
    enabled ? '启用存储源' : '停用存储源',
    result => (result as StorageSource)?.id === source.id && (result as StorageSource)?.enabled === enabled);
}
async function removeSource(source: StorageSource) {
  try {
    await ElMessageBox.prompt(`输入存储源名称“${source.name}”确认删除。删除资格与原服务引用保护由服务端执行。`, '删除存储来源', {
      confirmButtonText: '删除', cancelButtonText: '取消', inputPattern: new RegExp(`^${source.name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}$`), inputErrorMessage: '名称不一致',
    });
  } catch { return; }
  if (scope.signal.aborted) return;
  await mutate(storageSourceUrl(source.id), {method: 'DELETE'}, '删除存储来源',
    result => (result as {ok?: boolean; deleted_id?: string})?.ok === true && (result as {deleted_id?: string}).deleted_id === source.id);
}
async function readReferences(source: StorageSource) {
  reviewSource.value = source;
  refsCount.value = undefined;
  refsError.value = '';
  const query = new URLSearchParams({storage_source_id: source.id, page: '1', page_size: '1', reader_view: 'true'});
  try {
    const data = await request<{total: number; project_id?: string}>(`/api/v61/projects/${project}/materials?${query}`, {signal: scope.signal});
    if (data.project_id !== projectId || !Number.isInteger(data.total)) throw new Error('Invalid material reference response');
    if (reviewSource.value?.id === source.id) refsCount.value = data.total;
  } catch (cause) {
    if (reviewSource.value?.id === source.id && !scope.signal.aborted) refsError.value = storageError(cause, '读取项目素材引用失败');
  }
}
async function readUsage() {
  if (usageLoading.value) return;
  usageLoading.value = true;
  usageError.value = '';
  try {
    const data = await request<LifecycleSummary>(`/api/v62/projects/${project}/storage/lifecycle-summary`, {signal: scope.signal});
    if (data.ok !== true || data.project_id !== projectId) throw new Error('Invalid lifecycle response');
    sampled.value = data;
  } catch (cause) {
    if (!scope.signal.aborted) usageError.value = storageError(cause, '读取存储占用失败');
  } finally {
    usageLoading.value = false;
  }
}
async function readArtifactStorage() {
  if (artifactsLoading.value) return;
  artifactsLoading.value = true;
  artifactsError.value = '';
  try {
    const data = await request<ArtifactStorageSummary>('/api/v64/model-artifacts/config', {signal: scope.signal});
    if (data.ok !== true || !data.config) throw new Error('Invalid artifact storage configuration');
    artifacts.value = data;
  } catch (cause) {
    if (!scope.signal.aborted) artifactsError.value = storageError(cause, '读取算法产物归档配置失败');
  } finally {
    artifactsLoading.value = false;
  }
}
async function readDiagnostics() {
  try {
    const data = await request<{task?: {status?: string; result?: {scanned_images?: number; affected_images?: number; scan_failures?: number}}}>(`/api/v62/projects/${project}/material-integrity/audits/latest`, {signal: scope.signal});
    const task = data.task;
    diagnostics.value = task
      ? [task.status, task.result ? `已核验 ${task.result.scanned_images ?? '—'} 张，受影响 ${task.result.affected_images ?? '—'} 张，无法核验 ${task.result.scan_failures ?? '—'} 张` : ''].filter(Boolean).join(' · ')
      : '尚无素材完整性审计记录。';
  } catch (cause) {
    if (!scope.signal.aborted) diagnostics.value = storageError(cause, '读取素材完整性审计失败');
  }
}
onMounted(() => { void load(); void readUsage(); void readArtifactStorage(); });
onUnmounted(() => { scope.abort(); clearCredentials(); });
</script>

<template>
  <section aria-label="存储管理" :aria-busy="loading||busy||artifactsLoading||usageLoading">
    <nav class="workspace-section-nav" aria-label="存储管理分区">
      <el-button v-for="(title,key) in sections" :key="key" text :aria-current="currentSection===key?'page':undefined" @click="setSection(key)">{{title}}</el-button>
    </nav>
    <section class="version-panel" v-loading="loading" :data-section-active="currentSection==='sources'" aria-label="素材存储">
      <header>
        <div><h2>素材存储</h2></div>
        <div>
          <el-button class="workspace-action-secondary" :icon="Refresh" title="刷新当前项目的存储源列表" :loading="loading" :disabled="busy" @click="load">刷新存储源</el-button>
          <el-button type="primary" :disabled="busy||loading" @click="openEditor()">新增存储源</el-button>
          <el-button :disabled="busy || loading" @click="importOpen = true">从存储导入素材</el-button>
        </div>
      </header>
      <el-alert v-if="readError && !editOpen" :title="readError" type="error" :closable="false"/>
      <p v-if="readError&&sources.length" class="storage-read-stale" role="status">当前显示上次成功读取的存储来源快照（{{sourcesUpdated||'读取时间未提供'}}）；本次刷新失败，列表可能不是最新。</p>
      <el-alert v-if="error && !editOpen" :title="error" type="error" :closable="false"/>
      <el-alert v-if="notice" :title="notice" type="success" :closable="false"/>
      <dl v-if="sources.length" class="storage-summary workspace-inline-facts" aria-label="存储源概览">
        <div><dt>存储源</dt><dd>{{ sourceSummary.total }}</dd></div>
        <div><dt>已启用</dt><dd>{{ sourceSummary.enabled }}</dd></div>
        <div><dt>已配置密钥</dt><dd>{{ sourceSummary.secrets }}</dd></div>
        <div><dt>健康未检测</dt><dd :class="{warn:sourceSummary.unchecked>0}">{{ sourceSummary.unchecked }}</dd></div>
      </dl>
      <el-table :data="sources" row-key="id" empty-text="暂无存储源">
        <el-table-column label="存储源名称" min-width="190">
          <template #default="{row}"><b>{{ row.name }}</b><small>{{ row.id }}{{ row.is_default ? ' · 默认存储' : '' }}</small></template>
        </el-table-column>
        <el-table-column label="类型" width="132">
          <template #default="{row}">{{ STORAGE_TYPE_LABELS[row.type] || row.type }}</template>
        </el-table-column>
        <el-table-column label="容量" width="140" align="center" header-align="center">
          <template #default><span class="storage-empty">未提供</span></template>
        </el-table-column>
        <el-table-column label="状态" min-width="170" align="center" header-align="center">
          <template #default="{row}">
            <div class="storage-status-cell">
              <el-tag :type="row.enabled ? 'success' : 'info'" effect="plain" size="small">{{ row.enabled ? '已启用' : '已停用' }}</el-tag>
              <el-tag :type="healthTone(row.health_status)" effect="plain" size="small" :title="row.health_status">{{ storageHealthLabel(row.health_status) }}</el-tag>
            </div>
            <small>{{ row.last_checked_at ? String(row.last_checked_at).replace('T',' ').replace('Z','').slice(0,19) : '最近检测未记录' }}</small>
            <small>{{ row.secret_configured ? '已配置密钥' : '未配置密钥' }}</small>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="310" align="right" header-align="right">
          <template #default="{row}">
            <div class="storage-row-actions">
            <el-button class="workspace-action-secondary storage-test-action" :icon="Connection" :disabled="busy || loading" @click="testConnection(row)">测试连接</el-button>
            <el-button class="workspace-action-secondary" :icon="Edit" :disabled="busy || loading" @click="openEditor(row)">编辑</el-button>
            <el-dropdown trigger="click" :disabled="busy||loading">
              <el-button class="workspace-action-ghost" :icon="MoreFilled" :aria-label="`更多操作 ${row.name}`">更多</el-button>
              <template #dropdown><el-dropdown-menu>
                <el-dropdown-item v-if="row.enabled&&!row.is_default" @click="setDefault(row)">设为默认</el-dropdown-item>
                <el-dropdown-item @click="readReferences(row)">查看引用</el-dropdown-item>
                <el-dropdown-item v-if="row.enabled" @click="scanSource=row">重新扫描 / 恢复</el-dropdown-item>
                <el-dropdown-item v-if="row.id!=='default_local'" divided @click="toggle(row)">{{ row.enabled?'停用':'启用' }}</el-dropdown-item>
                <el-dropdown-item v-if="row.id!=='default_local'&&!row.is_default" @click="removeSource(row)">删除来源</el-dropdown-item>
              </el-dropdown-menu></template>
            </el-dropdown>
            </div>
          </template>
        </el-table-column>
      </el-table>
      <p></p>
      <el-alert v-if="reviewSource" :title="`${reviewSource.name} · 当前项目素材索引引用 ${refsCount ?? '未获取'} 条`"
        :description="refsError || '全局引用和删除资格由原服务在执行时核查。'" :closable="false"/>
    </section>
    <section class="version-panel" :data-section-active="currentSection==='archive'" aria-label="算法产物归档">
      <header><div><h2>算法产物归档</h2><h3>训练模型及转换结果</h3></div>
        <div><el-button :icon="Refresh" :loading="artifactsLoading" @click="readArtifactStorage">刷新归档配置</el-button>
          </div>
      </header>
      <el-alert v-if="artifactsError" :title="artifactsError" type="error" :closable="false"/>
      <dl v-if="artifacts?.config" class="readonly-facts">
        <dt>存储源</dt><dd>{{ artifacts.config.storage_source_id || '—' }}</dd>
        <dt>归档根目录</dt><dd>{{ storageAddress(artifacts.config.root_prefix) }}</dd>
        <dt>Endpoint / Bucket</dt><dd>{{ storageAddress(artifacts.artifact_storage?.endpoint) }} / {{ storageAddress(artifacts.artifact_storage?.bucket) }}</dd>
        <dt>自动归档</dt><dd>{{ artifacts.config.auto_upload_enabled === false ? '已停用' : '已启用' }}</dd>
        <dt>凭据</dt><dd>{{ artifacts.artifact_storage?.credential_configured ? '已配置' : '未显示配置记录' }}</dd>
      </dl>
    </section>
    <section class="version-panel" v-loading="usageLoading" :data-section-active="currentSection==='lifecycle'" aria-label="存储生命周期占用">
      <header><div><h2>存储生命周期占用</h2><h3>各项为对应范围的逻辑量，分别读取。</h3></div>
        <el-button :loading="usageLoading" @click="readUsage">刷新占用信息</el-button>
      </header>
      <el-alert v-if="usageError" :title="usageError" type="error" :closable="false"/>
      <p class="storage-note">逻辑量来自服务端采样，不等于物理文件大小；“可回收逻辑量”不代表已确认释放，物理释放需由原服务执行并回执。</p>
      <h3>逻辑占用</h3>
      <el-table :data="lifecycle.filter(row=>!row.tasks)" row-key="key">
        <el-table-column prop="label" label="项目" min-width="170" show-overflow-tooltip/>
        <el-table-column prop="value" label="逻辑量" min-width="200" show-overflow-tooltip/>
        <el-table-column prop="scope" label="采样范围" min-width="245" show-overflow-tooltip/>
      </el-table>
      <h3>清理任务</h3>
      <el-table :data="lifecycle.filter(row=>row.tasks)" row-key="key" empty-text="暂无清理任务统计">
        <el-table-column prop="label" label="项目" min-width="170" show-overflow-tooltip/>
        <el-table-column prop="value" label="任务数" min-width="120" show-overflow-tooltip/>
        <el-table-column prop="scope" label="采样范围" min-width="245" show-overflow-tooltip/>
      </el-table>
      <small>采样时间 {{ sampled?.sampled_at || '未获取' }}</small>
    </section>
    <section class="version-panel" :data-section-active="currentSection==='lifecycle'" aria-label="素材完整性诊断">
      <header><div><h2>素材完整性诊断</h2><h3>读取当前项目的最近审计</h3></div>
        <div><el-button @click="readDiagnostics">读取最近审计</el-button>
          </div>
      </header>
      <p v-if="diagnostics" role="status">{{ diagnostics }}</p>
    </section>
    <section class="version-panel workspace-desktop-zone" :data-section-active="currentSection==='imports'" aria-label="存储导入任务">
      <header>
        <h2>从存储导入素材</h2>
        <div>
          <el-button v-if="importRecoveryId" class="workspace-action-soft" :disabled="busy||loading" @click="importOpen=true">查看原导入任务</el-button>
          <el-button type="primary" :disabled="busy||loading" @click="importOpen=true">开始导入</el-button></div>
      </header>
      <p v-if="importRecoveryId" class="storage-note">已记录原导入任务 <code>{{ importRecoveryId }}</code>，刷新后可在这里重新核验，不会自动重扫。</p>
    </section>
    <el-dialog align-center v-model="editOpen" :title="editing ? '编辑存储源' : '新增存储源'" width="min(680px, 94vw)"
      :close-on-click-modal="!busy" :close-on-press-escape="!busy" :show-close="!busy" @opened="resetEditorScroll" @closed="closeEditor">
      <form ref="editorBody" class="algorithm-form" @submit.prevent="save">
        <fieldset class="storage-form-group">
          <legend>连接与类型</legend>
          <label>名称<el-input v-model="form.name" aria-label="名称" :disabled="busy"/></label>
          <p v-if="nameError" class="storage-field-error" role="alert">{{ error }}</p>
          <label>类型<el-select v-model="form.type" aria-label="类型" :disabled="!!editing || busy" @change="changeType">
            <el-option v-for="(label, type) in STORAGE_TYPE_LABELS" :key="type" :label="label" :value="type"/>
          </el-select></label>
        </fieldset>
        <fieldset v-if="!editing" class="storage-form-group">
          <legend>路径与适用配置</legend>
          <label v-for="field in configFields" :key="field.key">{{ field.label }}
            <el-input v-model="form[field.key]" :aria-label="field.label" :disabled="busy"/>
          </label>
          <el-checkbox v-if="form.type === 's3'" v-model="form.use_ssl" :disabled="busy">使用 SSL</el-checkbox>
          <el-checkbox v-if="form.type === 'oss' || form.type === 's3'" v-model="form.protect_existing_objects" :disabled="busy">禁止平台写入覆盖已有对象</el-checkbox>
        </fieldset>
        <fieldset v-if="form.type === 'oss' || form.type === 's3' || form.type === 'remote'" class="storage-form-group">
          <legend>访问凭据</legend>
          <template v-if="form.type === 'oss' || form.type === 's3'">
            <label>AccessKey ID<el-input v-model="form.access_key_id" type="password" autocomplete="new-password" aria-label="AccessKey ID" :disabled="busy"/></label>
            <label>AccessKey Secret
              <el-input v-if="form.type === 'oss'" v-model="form.access_key_secret" type="password" autocomplete="new-password" aria-label="AccessKey Secret" :disabled="busy"/>
              <el-input v-else v-model="form.secret_access_key" type="password" autocomplete="new-password" aria-label="AccessKey Secret" :disabled="busy"/>
            </label>
          </template>
          <label v-if="form.type === 'remote'">API Token<el-input v-model="form.token" type="password" autocomplete="new-password" aria-label="API Token" :disabled="busy"/></label>
          <p v-if="credentialError" class="storage-field-error" role="alert">{{ error }}</p>
          <small v-if="editing?.secret_configured">留空表示继续使用原凭据。</small>
        </fieldset>
        <div class="storage-enabled-field"><el-checkbox v-model="form.enabled" :disabled="editing?.id === 'default_local' || busy">启用该存储源</el-checkbox></div>
        <el-alert v-if="error&&!nameError&&!credentialError" :title="error" type="error" :closable="false"/>
      </form>
      <template #footer>
        <div class="storage-editor-actions">
          <el-button :disabled="busy" @click="editOpen = false">取消</el-button>
          <el-button type="primary" :loading="busy" :disabled="loading" @mousedown="rememberEditorSaveScroll" @click="save">保存</el-button>
        </div>
      </template>
    </el-dialog>
 <StorageRescan v-if="scanSource" :key="scanSource.id" :source="scanSource" :project-id="projectId" :legacy="storageLegacyHref" @close="scanSource = undefined"/>
    <StorageImport v-model="importOpen" :project-id="projectId" :sources="sources" @imported="load" @recovery-change="syncImportRecovery"/>
  </section>
</template>

<style scoped>
.el-table small {
  display: block;
  color: var(--workspace-muted, #666);
  overflow-wrap: anywhere;
}
.storage-address{display:block;min-width:0;overflow-wrap:anywhere;word-break:break-word;line-height:1.5;white-space:normal}
.storage-row-actions{display:flex;align-items:center;justify-content:flex-end;flex-wrap:nowrap;gap:6px;min-width:0}
.storage-status-cell{display:flex;align-items:center;justify-content:center;flex-wrap:wrap;gap:4px}
.storage-form-group{display:grid;gap:10px;min-inline-size:0;margin:0;padding:10px 12px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-control)}
.storage-form-group>legend{padding-inline:4px;font-size:12px;font-weight:650;color:var(--ui-text-secondary)}
.storage-form-group>label{display:grid;gap:5px;min-inline-size:0}
.storage-field-error{margin:0;font-size:12px;line-height:1.5;color:var(--ui-danger)}
.storage-read-stale{margin:0 0 10px;color:var(--ui-danger);font-size:12px;line-height:1.6}
.storage-enabled-field{display:flex;align-items:center;min-width:0;margin:0}
.storage-enabled-field :deep(.el-checkbox){display:inline-flex;align-items:center;min-height:22px;white-space:nowrap}
.storage-enabled-field :deep(.el-checkbox__label){white-space:nowrap;line-height:1.4}
.storage-editor-actions{display:flex;justify-content:flex-end;align-items:center;gap:8px;width:100%}
.storage-editor-actions :deep(.el-button+.el-button){margin-inline-start:0}
.storage-row-actions :deep(.el-button){margin:0}
.storage-row-actions :deep(.el-button+.el-button){margin-inline-start:0}
.storage-row-actions :deep(.el-dropdown){flex:none}
.storage-test-action{--action-bg:var(--ui-status-success-bg);--action-ink:var(--ui-success);--action-border:var(--ui-border);--action-hover:var(--ui-status-success-bg);--action-hover-ink:var(--ui-success)}
.storage-empty{color:var(--ui-text-secondary);font-size:12px}
.version-panel header {
  flex-wrap: wrap;
  gap: 12px;
}
.version-panel header > div:last-child {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.version-panel header .el-button + .el-button {
  margin-left: 0;
}
.storage-summary {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
  gap: 0;
  margin: 12px 0;
  padding: 10px 4px;
  border: 1px solid var(--ui-border-soft);
  border-radius: var(--ui-radius-panel);
  background: var(--ui-surface);
}
.storage-summary > div {
  min-width: 0;
  padding: 4px 12px;
  border-inline-start: 1px solid var(--ui-border-soft);
}
.storage-summary > div:first-child {
  border-inline-start: 0;
}
.storage-summary dt {
  font-size: 12px;
  color: var(--workspace-subtle, #686872);
}
.storage-summary dd {
  margin: 4px 0 0;
  font-size: 20px;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
}
.storage-summary dd.warn {
  color: var(--el-color-warning);
}
@media(min-width:1000px){
 .storage-summary.workspace-inline-facts{display:flex;flex-wrap:wrap;gap:8px 20px;padding:0;border:0;background:transparent}
 .storage-summary.workspace-inline-facts>div{display:flex;align-items:baseline;gap:6px;border:0;padding:0}
 .storage-summary.workspace-inline-facts dd{font-size:14px;margin:0}
}
.storage-note {
  margin: 0 0 12px;
  font-size: 12px;
  color: var(--workspace-muted, #52525b);
}
.version-panel h3 {
  margin: 16px 0 6px;
  font-size: 13px;
  color: var(--workspace-muted, #52525b);
  font-weight: 600;
}
.version-panel header { gap: 16px; flex-wrap: wrap; }
.version-panel :deep(.el-alert) { margin-block: 12px; }
</style>
