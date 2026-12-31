<script setup lang="ts">
import {computed, onMounted, onUnmounted, reactive, ref, watch} from 'vue';
import {Refresh} from '@element-plus/icons-vue';
import {isActiveVideoTask, videoTaskFormValues} from '../../../static/modules/video-tasks.js';
import {videoCreationRequestId, videoFileFingerprint, videoTasks, type VideoResultMaterial, type VideoRecovery, type VideoTask, type VideoUploadProgress} from '../api/video-tasks';
import {readWorkspaceSession,useWorkspace,workspaceActorKey} from './main';
import VideoStage from './VideoStage.vue';
import VideoFrameGallery from './VideoFrameGallery.vue';

const {projectId} = defineProps<{projectId: string}>();
const api = videoTasks(projectId);
const statusTone = (status:string) => status === 'SUCCEEDED' ? 'success'
  : status === 'FAILED' ? 'danger'
  : ['CANCEL_REQUESTED','PARTIAL_SUCCESS'].includes(status) ? 'warning' : 'info';
const awaitingIngestion=(task:VideoTask)=>task.status==='SUCCEEDED'&&task.operation!=='ingest_staged_frames'&&task.result?.ingestion_mode==='preview';
function statusLabel(task:VideoTask){
  if(task.operation==='ingest_staged_frames'&&task.status==='RUNNING')return '正在入库';
  if(awaitingIngestion(task))return '切帧完成 · 查看入库';
  if(task.status==='RUNNING')return '切帧中';
  return task.statusText;
}
// Mutually exclusive business categories: a cancellation request is still
// stopping, never "already stopped", and it is not counted as a failure.
const taskBreakdown = computed(() => {
  const buckets = [
    {label:'排队', statuses:['QUEUED','WAITING_RESOURCE']},
    {label:'运行', statuses:['RUNNING','PREPARING']},
    {label:'正在停止', statuses:['CANCEL_REQUESTED']},
    {label:'已完成', statuses:['SUCCEEDED']},
    {label:'失败', statuses:['FAILED']},
    {label:'已停止', statuses:['CANCELLED']},
  ];
  const known = new Set(buckets.flatMap(bucket => bucket.statuses));
  const rowsValue = rows.value;
  return [
    ...buckets.map(bucket => ({label:bucket.label, count:rowsValue.filter(row => bucket.statuses.includes(row.status)).length})),
    {label:'其他状态', count:rowsValue.filter(row => !known.has(row.status)).length},
  ];
});
const scope = new AbortController();
const rows = ref<VideoTask[]>([]);
const cursors = ref(['']);
const next = ref('');
const loading = ref(false);
const error = ref('');
const detail = ref<VideoTask>();
const historicalFrames=computed<VideoResultMaterial[]|null>(()=>{
  const current=detail.value;
  if(!current||current.operation==='ingest_staged_frames'||current.result?.ingestion_mode==='preview'||current.status!=='SUCCEEDED')return null;
  return Array.isArray(current.result?.materials)?current.result.materials:[];
});
const detailWide=computed(()=>detail.value?.result?.ingestion_mode==='preview'||historicalFrames.value!==null);
const extractedSummary=computed(()=>{
  if(!rows.value.length)return '';
  const known=rows.value.filter(row=>row.extractedFramesKnown);
  const total=known.reduce((sum,row)=>sum+row.extractedFrames,0);
  return known.length===rows.value.length
    ?`已生成 ${total} 帧`
    :known.length?`已生成至少 ${total} 帧 · 部分帧数未提供`:'已生成帧数未提供';
});
const stagedFooter = ref<HTMLElement>();
const showDetail = ref(false);
const showCreate = ref(false);
const busy = ref(false);
const uncertain = ref(false);
const actor=useWorkspace().actorKey;
const createKey = 'video-create:' + JSON.stringify([actor, projectId]);
const pendingId=ref(''),receiptError=ref(''),checking=ref(false);
const receiptMessage = ref('');
const recoveryState = ref<VideoRecovery['state']>();
const createError = ref('');
type FormValues = ReturnType<typeof videoTaskFormValues>;
interface PendingVideo {
  requestId: string;
  name: string;
  size: number;
  fingerprint: string | null;
  split: string;
  values: FormValues;
}
const pendingRecord = ref<PendingVideo>();
const pendingFile = ref<File>();
const recoveryFile = ref<File>();
const canResubmit = computed(() => recoveryState.value === 'UNREGISTERED' || recoveryState.value === 'STAGED');
const requestIdPattern = /^[A-Za-z0-9_-]{12,80}$/;
try {
  const saved = sessionStorage.getItem(createKey);
  if (saved) {
    uncertain.value = true;
    if (requestIdPattern.test(saved)) {
      pendingId.value = saved;
    } else if (saved.startsWith('{')) {
      const record = JSON.parse(saved) as PendingVideo;
      if (typeof record.requestId === 'string' && requestIdPattern.test(record.requestId)) {
        pendingId.value = record.requestId;
        if (typeof record.name === 'string' && Number.isSafeInteger(record.size) && record.size >= 0 &&
            (record.fingerprint === null || /^[a-f0-9]{64}$/.test(record.fingerprint)) &&
            typeof record.split === 'string' && typeof record.values?.mode === 'string') {
          pendingRecord.value = record;
        }
      }
    }
    if (!pendingId.value) receiptError.value = '旧记录缺少请求 ID，请联系管理员核对原任务受理记录。';
  }
} catch { uncertain.value = true;receiptError.value='浏览器无法读取待核验记录。'; }
const stopping = ref('');
const file = ref<File>();
const isDraggingFile=ref(false);
const transferStarted=ref(false);
const transfer=reactive({loadedBytes:0,totalBytes:0,percent:0,bytesPerSecond:0});
let transferController:AbortController|undefined;
let transferSampleAt=0,transferSampleBytes=0;
const duration = ref(0);
const metadataUrl = ref('');
const splits = {unassigned: '未处理', train: '训练集', val: '验证集', test: '试验集'};
const initialForm = () => ({mode: 'interval_seconds', split: 'unassigned', intervalSeconds: 1, extractFps: 1, fixedCount: 50, maxFrames: 0, ingestionMode:'preview'});
const form = reactive(initialForm());
let timer: number | undefined;
let pendingRefresh: Promise<void> | undefined;
let detailEpoch=0;

function splitLabel(key: string) {
  return splits[key as keyof typeof splits] || key;
}
function formatDate(value?: string) {
  return value?.replace('T', ' ').slice(0, 19) || '—';
}
function clearMetadata() {
  if (metadataUrl.value) URL.revokeObjectURL(metadataUrl.value);
  metadataUrl.value = '';
  duration.value = 0;
}
function formatBytes(value:number){if(!Number.isFinite(value)||value<0)return '未知大小';if(value<1024)return `${value} B`;const units=['KB','MB','GB','TB'];let amount=value/1024,index=0;while(amount>=1024&&index<units.length-1){amount/=1024;index++}return `${amount.toFixed(1)} ${units[index]}`}
function setVideo(selected?:File){
  clearMetadata();
  file.value=selected;
  isDraggingFile.value=false;
  if(selected){
    if(!selected.type.startsWith('video/')&&!/\.(mp4|mov|m4v|webm|avi|mkv|mpeg|mpg)$/i.test(selected.name)){
      file.value=undefined;createError.value='请选择常见视频格式文件';return;
    }
    createError.value='';metadataUrl.value=URL.createObjectURL(selected);
  }
}
function chooseVideo(event:Event){setVideo((event.target as HTMLInputElement).files?.[0])}
function dropVideo(event:DragEvent){
  isDraggingFile.value=false;
  if(busy.value||uncertain.value)return;
  const selected=event.dataTransfer?.files?.[0];
  if(selected)setVideo(selected);
}
const configuredMaxFrames=computed(()=>Math.max(0,Math.floor(Number(form.maxFrames)||0)));
const previewFrameLimit=computed(()=>form.ingestionMode==='preview'?5000:0);
const effectiveFrameLimit=computed(()=>{
  const limits=[configuredMaxFrames.value,previewFrameLimit.value].filter(value=>value>0);
  return limits.length?Math.min(...limits):0;
});
function limitReason(limit:number){
  if(previewFrameLimit.value&&limit===previewFrameLimit.value)return '暂存预览单次上限 5000 张';
  if(configuredMaxFrames.value&&limit===configuredMaxFrames.value)return '已设置的最大切帧数量';
  return '';
}
const estimateText=computed(()=>{
  if(!file.value)return '选择视频后查看文件信息和帧数估算';
  const limit=effectiveFrameLimit.value;
  const limitNote=limit>0?`；服务端有效上限 ${limit} 张（${limitReason(limit)}）`:'；未设置额外最大切帧数量';
  if(form.mode==='fixed_count'){
    const target=Math.max(0,Math.floor(Number(form.fixedCount)||0));
    const exceeds=form.ingestionMode==='preview'&&target>5000;
    return `设置目标数量 ${target} 张${limitNote}；${exceeds?'当前目标超过暂存预览上限，无法提交':'预计最多 '+(limit>0?Math.min(target,limit):target)+' 张'}；实际有效帧数以任务结果为准`;
  }
  if(!duration.value)return `视频时长尚未读取，无法可靠估算帧数${limitNote}`;
  return `按视频时长粗略估算约 ${estimate.value} 张${limitNote}；实际有效帧数以任务结果为准`;
});
function taskLimitText(task:VideoTask){
  const configured=Math.max(0,Math.floor(Number(task.max_frames)||0));
  if(task.ingestion_mode==='preview'){
    const effective=Math.min(configured||5000,5000);
    return configured&&configured<5000
      ?`暂存预览本次最多 ${effective} 张（已设置上限 ${configured} 张，预览上限 5000 张）`
      :`暂存预览本次最多 ${effective} 张（预览上限 5000 张）`;
  }
  return configured?`设置最大切帧数量 ${configured} 张`:'未设置最大切帧数量，以源视频有效帧为限';
}
function recordUploadProgress(value:VideoUploadProgress){
  const now=performance.now(),loaded=Math.max(0,value.loadedBytes),total=value.totalBytes||file.value?.size||0;
  const elapsed=transferSampleAt?Math.max(1,now-transferSampleAt):1000;
  transfer.bytesPerSecond=loaded>=transferSampleBytes?(loaded-transferSampleBytes)/(elapsed/1000):0;
  transferSampleAt=now;transferSampleBytes=loaded;
  transfer.loadedBytes=loaded;transfer.totalBytes=total;
  transfer.percent=total?Math.min(100,Math.round(loaded/total*1000)/10):0;
}
function captureDuration(event: Event) {
  const value = (event.target as HTMLVideoElement).duration;
  duration.value = Number.isFinite(value) ? value : 0;
}
const estimate = computed(() => {
  const count = form.mode === 'fixed_count' ? form.fixedCount
    : form.mode === 'fps' ? duration.value * form.extractFps
    : duration.value / Math.max(0.05, form.intervalSeconds);
  const cap = effectiveFrameLimit.value;
  return Math.ceil(cap > 0 ? Math.min(cap, count) : count);
});

function scheduleRefresh() {
  window.clearTimeout(timer);
  if (!scope.signal.aborted && !document.hidden && rows.value.some(isActiveVideoTask)) {
    timer = window.setTimeout(() => void refresh(), error.value ? 5000 : 2000);
  }
}
function refresh(page = cursors.value) {
  if (scope.signal.aborted) return;
  return pendingRefresh ??= readPage(page).finally(() => {pendingRefresh = undefined});
}
async function readPage(page: string[]) {
  loading.value = true;
  window.clearTimeout(timer);
  try {
    const result = await api.list(page.at(-1) || '', scope.signal);
    rows.value = result.items;
    next.value = result.next;
    cursors.value = page;
    if (detail.value && showDetail.value) {
      detail.value = rows.value.find(row => row.id === detail.value?.id) || detail.value;
    }
    error.value = '';
  } catch (cause) {
    if (!scope.signal.aborted) error.value = (cause as Error).message;
  } finally {
    loading.value = false;
    scheduleRefresh();
  }
}
function visibilityChange() {
  if (document.hidden) window.clearTimeout(timer);
  else if (rows.value.some(isActiveVideoTask)) void refresh();
}
onMounted(() => {
  document.addEventListener('visibilitychange', visibilityChange);
  void refresh();
  if(pendingId.value)void checkReceipt();
});
onUnmounted(() => {
  scope.abort();
  window.clearTimeout(timer);
  document.removeEventListener('visibilitychange', visibilityChange);
  clearMetadata();
});

function openCreate() {
  file.value = undefined;
  createError.value = '';
  receiptMessage.value = '';
  Object.assign(form, initialForm());
  showCreate.value = true;
}
async function create() {
  if (busy.value || uncertain.value) return;
  if (!file.value) {
    createError.value = '请选择视频';
    return;
  }
  let values: ReturnType<typeof videoTaskFormValues>;
  try { values = videoTaskFormValues(form.mode, form); }
  catch (cause) { createError.value = (cause as Error).message; return; }
  createError.value='';
  const original = file.value;
  busy.value=true;
  try {
    const record = {requestId: videoCreationRequestId(), name: original.name, size: original.size,
      fingerprint: await videoFileFingerprint(original, scope.signal), split: form.split, values};
    if(!actor||workspaceActorKey(await readWorkspaceSession(scope.signal))!==actor)throw new Error('会话已变化，请重新打开切帧任务');
    if(scope.signal.aborted)return;
    sessionStorage.setItem(createKey, JSON.stringify(record));
    pendingId.value = record.requestId;
    pendingRecord.value = record;
    pendingFile.value = original;
    uncertain.value = true;
  } catch(cause) { createError.value=(cause as Error).message;return; }
  finally{busy.value=false}
  await submitPending(false);
}
function settleReceipt(){
  sessionStorage.removeItem(createKey);
  pendingId.value = '';
  pendingRecord.value = undefined;
  pendingFile.value = undefined;
  recoveryFile.value = undefined;
  recoveryState.value = undefined;
  uncertain.value = false;
}
function useReceipt(recovery: VideoRecovery) {
  recoveryState.value = recovery.state;
  switch (recovery.state) {
    case 'ACCEPTED':
    case 'TERMINAL':
      settleReceipt();
      receiptMessage.value = `原切帧任务${recovery.state === 'TERMINAL' ? '已结束' : '已受理'}（${recovery.task.statusText}）。`;
      showCreate.value = false;
      break;
    case 'RETIRED':
      settleReceipt();
      receiptMessage.value = '原切帧任务已退役。';
      showCreate.value = false;
      break;
    case 'IN_FLIGHT':
      receiptError.value = '原请求正在登记，请稍后核对原请求。';
      break;
    case 'UNREGISTERED':
      receiptError.value = '当前尚未登记原任务，原上传仍可能在途。可核对或用原文件重试同一请求。';
      break;
    case 'STAGED':
      receiptError.value = '原请求已暂存，任务尚未登记。可用原文件重试同一请求。';
      break;
    case 'UNVERIFIED_INPUT':
      receiptError.value = '后台保留了原视频，缺少冻结参数证据，请联系管理员核对。';
      break;
  }
  if (canResubmit.value && !pendingFile.value && !pendingRecord.value?.fingerprint) {
    receiptError.value += ' 当前记录缺少可核对的文件摘要，请联系管理员核对原上传。';
  }
}
async function submitPending(retrying:boolean){
  const pending = pendingRecord.value;
  const selected = pendingFile.value || recoveryFile.value;
  if (!pending || !selected || busy.value || checking.value || (retrying && !canResubmit.value)) return;
  busy.value=true;
  transferStarted.value=false;transfer.loadedBytes=0;transfer.totalBytes=selected.size;transfer.percent=0;transfer.bytesPerSecond=0;transferSampleAt=0;transferSampleBytes=0;
  const uploadController=new AbortController();transferController=uploadController;
  const abortFromPage=()=>uploadController.abort();
  scope.signal.addEventListener('abort',abortFromPage,{once:true});
  createError.value='';receiptError.value='';
  try{
    if (retrying) {
      if (!pendingFile.value && (selected.name !== pending.name || selected.size !== pending.size ||
          !pending.fingerprint || await videoFileFingerprint(selected, scope.signal) !== pending.fingerprint)) {
        receiptError.value = '所选视频与原请求的文件不一致，请重新选择原视频。';
        return;
      }
      if(workspaceActorKey(await readWorkspaceSession(scope.signal))!==actor)throw new Error('会话已变化，请重新打开切帧任务');
      useReceipt(await api.byRequest(pending.requestId, scope.signal));
      if (!canResubmit.value) {
        if (!uncertain.value) { await pendingRefresh; await refresh(['']); }
        return;
      }
    }
    recoveryState.value = undefined;
    transferStarted.value=true;
    await api.create(selected, pending.split, pending.values, pending.requestId, uploadController.signal,recordUploadProgress);
    settleReceipt();
    showCreate.value=false;
  }catch(cause){
    const failure=cause as Error&{httpStatus?:number};
    if(!scope.signal.aborted){
      if(!retrying&&failure.httpStatus&&[400,401,403,413,422].includes(failure.httpStatus)){
        try{settleReceipt()}catch{/* keep the original request locked */}
      }
      createError.value=uncertain.value?(failure.name==='AbortError'?'本地上传连接已取消，服务器受理状态未知；请核对原请求。':'创建结果未知，请按原请求核对。'):failure.message;
      if (uncertain.value) receiptError.value = createError.value;
    }
  }finally{scope.signal.removeEventListener('abort',abortFromPage);if(transferController===uploadController)transferController=undefined;busy.value=false}
  if(!scope.signal.aborted){await pendingRefresh;await refresh(['']);}
}
function cancelTransfer(){
  if(!transferStarted.value||!busy.value||!transferController)return;
  receiptError.value='已中断本地上传连接；服务器是否收到请求尚未确认，请先核对原请求，不要重新创建。';
  transferController.abort();
}
async function checkReceipt(){
  if(!pendingId.value||busy.value||checking.value)return;
  checking.value=true;receiptError.value='';
  try{
    if(!actor||workspaceActorKey(await readWorkspaceSession(scope.signal))!==actor)throw new Error('会话已变化，请重新打开切帧任务');
    useReceipt(await api.byRequest(pendingId.value,scope.signal));
    if (!uncertain.value) {
      await pendingRefresh;
      await refresh(['']);
    }
  }catch(cause){
    const failure=cause as Error&{httpStatus?:number};
    recoveryState.value = undefined;
    if(!scope.signal.aborted)receiptError.value=failure.httpStatus===404
      ?'暂未查到原请求回执，不能确定后台未受理。':failure.message;
  }finally{checking.value=false}
}
async function openDetail(task: VideoTask) {
  const epoch=++detailEpoch;
  detail.value = task;
  showDetail.value = true;
  try {
    const current = await api.detail(task.id, scope.signal);
    if (epoch===detailEpoch&&showDetail.value&&detail.value?.id === task.id) detail.value = current;
  } catch (cause) {
    if (!scope.signal.aborted&&epoch===detailEpoch&&showDetail.value&&detail.value?.id===task.id) error.value = (cause as Error).message;
  }
}
watch(showDetail,open=>{if(!open)detailEpoch++});
async function stop(task: VideoTask) {
  if (stopping.value) return;
  stopping.value = task.id;
  let message = '';
  try {
    await api.stop(task.id);
  } catch (cause) {
    message = (cause as Error).message;
  } finally {
    await pendingRefresh;
    await refresh();
    if (message && !scope.signal.aborted) error.value = message;
    stopping.value = '';
  }
}
</script>

<template>
  <section aria-label="切帧任务记录" class="video-workspace">
    <header class="video-tasks-heading">
      <div><h1>视频切帧</h1></div>
      <el-button type="primary" :disabled="uncertain" @click="openCreate">创建切帧任务</el-button>
    </header>
    <div class="page-toolbar">
      <div><el-button class="workspace-action-ghost" :icon="Refresh" :loading="loading" @click="refresh()">刷新任务</el-button>
        <router-link :to="{name:'materials', params:{projectId}}">查看素材库</router-link>
      </div>
    </div>
    <el-alert v-if="error" :title="error" type="error" :closable="false"/>
    <el-alert v-if="receiptMessage" :title="receiptMessage" type="info" :closable="false"/>
    <p v-if="rows.length" class="video-summary" aria-label="切帧任务概览">
      <span>本页 {{ rows.length }} 项</span>
      <span v-for="item in taskBreakdown" :key="item.label">{{ item.label }} {{ item.count }}</span>
      <span>{{ extractedSummary }}</span>
    </p>
    <el-alert v-if="uncertain" title="上次切帧创建结果待核验。" type="warning" :closable="false">
      <p v-if="receiptError">{{receiptError}}</p>
      <el-button v-if="pendingId" text :loading="checking" :disabled="busy" @click="checkReceipt">核对原请求</el-button>
      <label v-if="canResubmit && !pendingFile && pendingRecord?.fingerprint">
        重新选择原视频（{{pendingRecord.name}}）
        <input type="file" accept="video/*" :disabled="busy || checking"
          @change="recoveryFile = ($event.target as HTMLInputElement).files?.[0]">
      </label>
      <el-button v-if="canResubmit && (pendingFile || pendingRecord?.fingerprint)" text :loading="busy"
        :disabled="checking || (!pendingFile && !recoveryFile)" @click="submitPending(true)">重试同一请求</el-button>
    </el-alert>
    <el-table :data="rows" row-key="id" :empty-text="loading ? '正在读取切帧任务…' : '暂无切帧任务'">
      <el-table-column label="视频" min-width="160"><template #default="{row}">{{ row.video_name || '—' }}<small>{{ row.id }}</small></template></el-table-column>
      <el-table-column label="切帧方式" min-width="130"><template #default="{row}">{{ row.samplingText }}<small>{{ taskLimitText(row) }}</small></template></el-table-column>
      <el-table-column label="素材归属" min-width="92"><template #default="{row}">{{ splitLabel(row.split) }}</template></el-table-column>
      <el-table-column label="状态" min-width="143"><template #default="{row}"><el-tag :type="statusTone(row.status)" effect="plain" size="small">{{ statusLabel(row) }}</el-tag><small>{{ row.runtimeText }}</small></template></el-table-column>
      <el-table-column label="进度" min-width="135"><template #default="{row}">
        <el-progress v-if="row.progressKnown" :percentage="row.progress"/>
        <el-progress v-else-if="row.status==='RUNNING'" :percentage="0" :indeterminate="true" :show-text="false" aria-label="切帧进行中，百分比待上报"/>
        <small v-else>百分比未提供</small>
        <small>{{ row.extractedFramesKnown ? `${row.extractedFrames} 张` : '帧数未提供' }}</small>
      </template></el-table-column>
      <el-table-column label="当前帧" min-width="85"><template #default="{row}">{{ row.current_item || '—' }}</template></el-table-column>
      <el-table-column label="创建/完成" min-width="164"><template #default="{row}">{{ formatDate(row.created_at) }}<small>{{ formatDate(row.finished_at) }}</small></template></el-table-column>
      <el-table-column label="操作" min-width="133"><template #default="{row}">
        <el-button link :type="awaitingIngestion(row)?'primary':'default'" @click="openDetail(row)">{{ awaitingIngestion(row)?'查看帧与入库':'详情' }}</el-button>
        <el-button v-if="isActiveVideoTask(row)" text :disabled="row.status === 'CANCEL_REQUESTED'" :loading="stopping === row.id" @click="stop(row)">停止</el-button>
        <small v-if="row.error" class="task-error">{{ row.error }}</small>
      </template></el-table-column>
    </el-table>
    <p class="video-note">切帧成功只表示帧已写入任务输出；素材库正式入库、数据集归属与训练资格以素材库记录为准。</p>
    <div v-if="cursors.length > 1 || next" class="pagination">
      <el-button :disabled="loading || cursors.length === 1" @click="refresh(cursors.slice(0, -1))">上一页</el-button>
      <span>第 {{ cursors.length }} 页</span>
      <el-button :disabled="loading || !next" @click="refresh([...cursors, next])">下一页</el-button>
    </div>
    <el-dialog align-center v-model="showCreate" class="video-create-dialog" title="创建切帧任务" width="min(820px, 96vw)" destroy-on-close
      :show-close="!busy" :close-on-click-modal="!busy" :close-on-press-escape="!busy" @closed="clearMetadata">
      <form id="video-task-form" class="video-form" @submit.prevent="create">
        <label class="wide video-source" :class="{'is-dragging':isDraggingFile}" @dragover.prevent="isDraggingFile=true" @dragleave="isDraggingFile=false" @drop.prevent="dropVideo">
          <span class="video-source-title">上传视频文件</span><span class="video-source-hint">点击选择，或将单个视频拖到这里</span>
          <input :required="!file" type="file" accept="video/*,.mkv,.avi" aria-label="上传视频文件" :disabled="busy||uncertain" @change="chooseVideo">
        </label>
        <div v-if="file" class="wide video-file-facts" aria-label="已选视频文件">
          <div><span>文件</span><strong :title="file.name">{{file.name}}</strong></div>
          <div><span>大小</span><strong>{{formatBytes(file.size)}}</strong></div>
          <div><span>时长</span><strong>{{duration?`${duration.toFixed(1)} 秒`:'读取中或格式不支持'}}</strong></div>
          <el-button text :disabled="busy||uncertain" @click="setVideo(undefined)">移除</el-button>
        </div>
        <video v-if="metadataUrl" :key="metadataUrl" hidden preload="metadata" :src="metadataUrl" @loadedmetadata="captureDuration"/>
        <fieldset class="wide"><legend>切帧设置</legend>
        <label>切帧方式<el-select v-model="form.mode" aria-label="切帧方式" :disabled="busy"><el-option label="按时间间隔" value="interval_seconds" /><el-option label="按固定帧数" value="fixed_count" /><el-option-group label="高级"><el-option label="按每秒帧数" value="fps" /></el-option-group></el-select></label>
        <label v-if="form.mode === 'interval_seconds'">切帧间隔（秒）<input v-model.number="form.intervalSeconds" type="number" required min="0.05" step="any" :disabled="busy"></label>
        <label v-else-if="form.mode === 'fps'">每秒抽取帧数<input v-model.number="form.extractFps" type="number" required min="0.1" step="any" :disabled="busy"></label>
        <label v-else>固定抽取帧数<input v-model.number="form.fixedCount" type="number" required min="1" step="1" :disabled="busy"></label>
        <label>最大切帧数量（可选）<input v-model.number="form.maxFrames" type="number" min="0" step="1" :disabled="busy"></label>
        </fieldset>
        <fieldset class="wide"><legend>素材入库</legend>
          <label>入库方式<el-select v-model="form.ingestionMode" aria-label="入库方式" :disabled="busy"><el-option label="预览后确认入库" value="preview" /><el-option label="自动入库" value="auto" /></el-select></label>
          <label>素材归属<el-select v-model="form.split" aria-label="素材归属" :disabled="busy"><el-option v-for="(label, key) in splits" :key="key" :label="label" :value="key" /></el-select></label>
        </fieldset>
        <span class="wide frame-estimate">{{estimateText}}</span>
        <div v-if="busy" class="wide video-upload-progress" role="status" aria-live="polite">
          <div class="video-upload-progress-head"><strong>{{transferStarted?'正在传输视频':'正在计算文件摘要'}}</strong><span v-if="transferStarted&&transfer.totalBytes">{{transfer.percent}}%</span></div>
          <el-progress :percentage="Math.floor(transfer.percent)" :indeterminate="!transferStarted||!transfer.totalBytes" :stroke-width="7" :show-text="false"/>
          <p v-if="transferStarted">{{formatBytes(transfer.loadedBytes)}} / {{formatBytes(transfer.totalBytes)}} · {{formatBytes(transfer.bytesPerSecond)}}/秒</p>
          <p v-else>完成校验后将提交原切帧请求。</p>
        </div>
        <el-alert v-if="createError" class="wide" :title="createError" type="error" :closable="false"/>
      </form>
      <template #footer><el-button v-if="transferStarted&&busy" type="warning" @click="cancelTransfer">取消上传并核对</el-button><el-button :disabled="busy" @click="showCreate = false">取消</el-button><el-button v-if="uncertain&&pendingId" :loading="checking" :disabled="busy" @click="checkReceipt">核对原请求</el-button><el-button type="primary" native-type="submit" form="video-task-form" :disabled="uncertain" :loading="busy">创建任务</el-button></template>
    </el-dialog>
    <el-dialog align-center v-model="showDetail" title="切帧任务详情" :width="detailWide?'min(1000px, 94vw)':'min(620px, 94vw)'" destroy-on-close>
      <dl v-if="detail" class="readonly-facts video-facts" :class="{'video-staged-facts':detail.result?.ingestion_mode==='preview'}">
        <dt>视频</dt><dd>{{ detail.video_name }}</dd>
        <dt>状态</dt><dd>{{ detail.statusText }}</dd>
        <dt>素材归属</dt><dd>{{ splitLabel(detail.split) }}</dd>
        <dt>已生成</dt><dd>{{ detail.extractedFramesKnown ? `${detail.extractedFrames} 张` : '未提供' }}</dd>
        <dt>进度</dt><dd>{{ detail.progressKnown ? `${detail.progress}%` : '百分比未提供' }}</dd>
        <template v-if="detail.result?.expected_frames"><dt>预计帧数</dt><dd>{{ detail.result.expected_frames }} 张</dd></template>
        <template v-if="detail.result?.output_ref"><dt>输出目录</dt><dd>{{ detail.result.output_ref }}</dd></template>
      </dl>
      <el-alert v-if="detail?.error" :title="detail.error" type="error" :closable="false"/>
      <VideoStage v-if="showDetail&&detail?.result?.ingestion_mode==='preview'" :key="detail.id" :project-id="projectId" :task-id="detail.id" :split="detail.split" :footer-target="stagedFooter" />
      <VideoFrameGallery v-else-if="showDetail&&detail&&historicalFrames!==null" :key="detail.id" :project-id="projectId" :task-id="detail.id" :video-name="detail.video_name" :task-status="detail.statusText" :reported-frames="detail.extractedFramesKnown ? detail.extractedFrames : null" :frames="historicalFrames||[]" />
      <template #footer>
        <div v-if="detail?.result?.ingestion_mode==='preview'" ref="stagedFooter" class="video-staged-footer"></div>
        <el-button v-else tag="a" :href="$router.resolve({name:'materials', params:{projectId}, query:detail?.source_video_task_id?{source_batch_id:detail.source_video_task_id}:{}}).href">查看素材库</el-button>
      </template>
    </el-dialog>
  </section>
</template>

<style scoped>
.page-toolbar a {margin-inline: 12px; font-size: 14px;}
.video-tasks-heading{display:flex;align-items:center;justify-content:space-between;gap:var(--ui-space-4);margin-block-end:var(--ui-space-4);flex-wrap:wrap}
.video-tasks-heading h1{margin:0;font-size:var(--ui-font-heading);line-height:1.3;font-weight:var(--ui-weight-heading)}
.video-workspace :deep(.el-table) {border:1px solid var(--ui-border);border-radius:8px;}
.el-table small {display: block; color: var(--workspace-subtle, #686872); overflow-wrap: anywhere;}
.el-table .task-error {color: var(--el-color-danger);}
.video-summary {display: flex; flex-wrap: wrap; gap: 6px 14px; margin: 0 0 10px; font-size: 12px; color: var(--workspace-muted, #52525b);}
.video-summary span {white-space: nowrap;}
.video-facts {grid-template-columns: max-content minmax(0,1fr) max-content minmax(0,1fr);padding:10px 12px;background:var(--el-fill-color-light);border-radius:8px;}
.video-note {margin: 8px 0 0; font-size: 12px; color: var(--workspace-muted, #52525b);}
.video-form {display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px;}
.video-form label {display: grid; gap: 8px;}
.video-source {padding:12px;border:1px dashed var(--workspace-line);border-radius:8px;background:var(--el-fill-color-light);}
.video-source{min-height:116px;display:flex;flex-direction:column;justify-content:center;align-items:center;gap:8px;text-align:center;cursor:pointer;transition:border-color .15s ease,background-color .15s ease}.video-source.is-dragging{border-color:var(--el-color-primary);background:var(--el-color-primary-light-9)}.video-source-title{font-size:15px;font-weight:650;color:var(--workspace-text,#18181b)}.video-source-hint{font-size:13px;color:var(--workspace-muted,#52525b)}.video-file-facts{display:flex;align-items:center;flex-wrap:wrap;gap:10px 20px;padding:10px 12px;border:1px solid var(--ui-border);border-radius:8px;background:var(--el-fill-color-light)}.video-file-facts>div{display:grid;gap:3px;min-width:0}.video-file-facts span{font-size:11px;color:var(--workspace-muted,#52525b)}.video-file-facts strong{max-width:min(380px,70vw);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px}.video-file-facts>.el-button{margin-inline-start:auto}.frame-estimate{padding:10px 12px;border-radius:7px;background:var(--el-fill-color-light);color:var(--workspace-muted,#52525b);font-size:13px}.video-upload-progress{padding:12px;border:1px solid var(--ui-border);border-radius:8px;background:var(--el-fill-color-light)}.video-upload-progress-head{display:flex;justify-content:space-between;gap:12px;font-size:13px}.video-upload-progress p{margin:8px 0 0;font-size:12px;color:var(--workspace-muted,#52525b);font-variant-numeric:tabular-nums}.video-create-dialog :deep(.el-dialog__body){max-height:calc(100dvh - 220px);overflow-y:auto;overscroll-behavior:contain}
.video-form fieldset {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:0;padding:10px 12px 12px;border:1px solid var(--ui-border);border-radius:8px;}
.video-form legend {padding-inline:5px;font-weight:600;}
.video-form :deep(.el-select) { width:100%; }
.video-form input {min-width: 0; border: 1px solid var(--workspace-line, #d4d4d8); border-radius: 6px; padding: 8px; font: inherit;}
.wide {grid-column: 1/-1;}
@media(max-width:600px) {.video-form,.video-form fieldset {grid-template-columns: 1fr;}.video-facts {grid-template-columns:max-content minmax(0,1fr);}}
</style>

<style scoped>
.video-workspace :deep(.el-table th.el-table__cell) { background: var(--el-fill-color-light); }
.video-workspace :deep(.el-table .cell) { line-height: 1.55; overflow-wrap: anywhere; }
.video-summary { padding: 10px 12px; border: 1px solid var(--ui-border-soft); border-radius: var(--ui-radius-panel); background: var(--ui-surface); line-height: 1.5; font-variant-numeric: tabular-nums; }
.video-form fieldset { background: var(--el-bg-color); }
.video-form fieldset label { align-content: start; line-height: 1.5; }
.video-form > span { color: var(--workspace-muted, #52525b); font-size: 13px; line-height: 1.6; }
.video-form input:focus-visible { outline: 2px solid var(--el-color-primary); outline-offset: 2px; }
.video-facts dd { min-width: 0; overflow-wrap: anywhere; }
.video-note { line-height: 1.6; }
.video-staged-footer { flex: 1; width: 100%; text-align: start; }
@media (min-width:800px) and (max-width:1050px) {
  .video-staged-facts { grid-template-columns:repeat(3,max-content minmax(0,1fr)); padding:6px 8px; gap:4px 8px; }
}
@media(max-width:640px){.video-create-dialog :deep(.el-dialog__body){max-height:calc(100dvh - 180px)}.video-file-facts{align-items:flex-start;flex-direction:column}.video-file-facts>.el-button{margin-inline-start:0}.video-source{min-height:100px}}
</style>
