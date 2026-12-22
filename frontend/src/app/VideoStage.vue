<script setup lang="ts">
import {computed, onBeforeUnmount, ref} from 'vue';
import {useReadScope} from '../composables/useReadScope';
import MaterialPreview from '../components/MaterialPreview.vue';
import NegativeCategorySelect from '../components/NegativeCategorySelect.vue';
import type {PoolCategory} from '../types/negative-pool';
import {request} from './http';
import {readWorkspaceSession,useWorkspace,workspaceActorKey} from './main';

const {projectId, taskId, split, footerTarget} = defineProps<{projectId:string;taskId:string;split:string;footerTarget?:HTMLElement}>();
const desktopViewport=window.matchMedia('(min-width: 800px)');
const desktop=ref(desktopViewport.matches);
const updateViewport=(event:MediaQueryListEvent)=>{desktop.value=event.matches};
desktopViewport.addEventListener('change',updateViewport);
const lifetime = new AbortController();
const actor=useWorkspace().actorKey;
const journalKey='video-stage-confirm:'+JSON.stringify([actor,projectId,taskId]);
const pending=ref(''),checkedEmpty=ref(false),storageError=ref(false);
try{pending.value=sessionStorage.getItem(journalKey)||''}catch{storageError.value=true}
const reads = useReadScope(lifetime);
onBeforeUnmount(() => {
  lifetime.abort();
  desktopViewport.removeEventListener('change',updateViewport);
});
const base = `/api/v33/projects/${encodeURIComponent(projectId)}/video-tasks/${encodeURIComponent(taskId)}/staged-frames`;
const labelsUrl = `/api/projects/${encodeURIComponent(projectId)}`;
const categoriesUrl = `/api/v61/projects/${encodeURIComponent(projectId)}/negative-pool/categories`;
const materialUrl = `#/projects/${encodeURIComponent(projectId)}/materials?source_batch_id=${encodeURIComponent(taskId)}`;

interface Frame {frame_index:number;frame_time_seconds:number;state:string;error?:string;size_bytes:number}
interface FramePage {items:Frame[];revision:string;total:number;next_offset:number|null;
  ingestion?:{status:string;result?:{ingested_frames:number;failed_frames:number;excluded_frames:number}}|null}
const page = ref<FramePage>();
const offset = ref(0);
const activeFrame = ref<Frame>();
const selected = ref(new Set<number>());
const all = ref(false);
const purpose = ref<'unclassified'|'positive'|'negative'>('unclassified');
const label = ref(''), category = ref(''), affirmative = ref(false);
const labels = ref<{code:string;name:string}[]>([]), categories = ref<PoolCategory[]>([]);
const submitting = ref(false), error = ref('');
const frozen = computed(() => Boolean(page.value?.ingestion));
const selectedCount = computed(() => all.value ? (page.value?.total || 0) - selected.value.size : selected.value.size);
const canConfirm = computed(() => selectedCount.value > 0 && (purpose.value === 'unclassified'
  || (purpose.value === 'positive' && !!label.value) || (purpose.value === 'negative' && !!category.value && affirmative.value)));
const stateLabels:Record<string,string> = {
  PENDING_CONFIRMATION:'待确认', IMPORTED:'已入库', FAILED:'入库失败', EXCLUDED:'已排除',
};
const statusLabels:Record<string,string> = {
  QUEUED:'等待入库', RUNNING:'正在入库', SUCCEEDED:'入库完成', PARTIAL_SUCCESS:'部分入库', FAILED:'入库失败', CANCELLED:'入库已停止',
};
const picture = (frame:Frame) => ({id:String(frame.frame_index),filename:`源帧 ${frame.frame_index}`});
const activeAt = computed(() => page.value?.items.findIndex(row => row.frame_index === activeFrame.value?.frame_index) ?? -1);
const canPreviousFrame = computed(() => activeAt.value > 0 || (activeAt.value === 0 && offset.value > 0));
const canNextFrame = computed(() => activeAt.value >= 0 && (activeAt.value < (page.value?.items.length || 0) - 1 || page.value?.next_offset !== null));

function load(next = offset.value) {
  return reads.run('frames', signal => request<FramePage>(`${base}?offset=${next}`,{signal}), value => {
    if (page.value && value.revision !== page.value.revision) clearSelection();
    page.value = value;
    offset.value = next;
    checkedEmpty.value=!!pending.value&&!value.ingestion;
    if(value.ingestion&&pending.value){
      try{sessionStorage.removeItem(journalKey);pending.value=''}catch{storageError.value=true}
    }
  });
}
function clearSelection() { selected.value = new Set(); all.value = false; }
async function stepActive(delta:number){
  if(reads.busy.frames||!activeFrame.value||activeAt.value<0)return;
  const items=page.value?.items||[];
  const adjacent=items[activeAt.value+delta];
  if(adjacent){activeFrame.value=adjacent;return}
  if(delta>0){
    const target=page.value?.next_offset;
    if(typeof target!=='number')return;
    await load(target);
    if(offset.value===target&&page.value?.items[0])activeFrame.value=page.value.items[0];
  }else if(offset.value>0){
    const target=Math.max(0,offset.value-24);
    await load(target);
    if(offset.value===target)activeFrame.value=page.value?.items.at(-1);
  }
}
function selectPage() {
  for (const row of page.value?.items || []) {
    if (all.value) selected.value.delete(row.frame_index);
    else selected.value.add(row.frame_index);
  }
}
function toggle(index:number) {
  if (selected.value.has(index)) selected.value.delete(index);
  else selected.value.add(index);
}
async function loadPurpose() {
  label.value = ''; category.value = ''; affirmative.value = false;
  if (purpose.value === 'positive' && !labels.value.length) {
    await reads.run('labels', signal => request<{project?:{labels?:Array<string|{code:string;display_name?:string;status?:string;active?:boolean}>}}>(labelsUrl,{signal}), value => {
      labels.value = (value.project?.labels || []).filter(row=>typeof row==='string'||(row.active!==false&&(!row.status||row.status==='active')))
        .map(row=>typeof row==='string'?{code:row,name:row}:{code:row.code,name:row.display_name||row.code});
    });
  }
  if (purpose.value === 'negative' && !categories.value.length) {
    await reads.run('categories', signal => request<{items:PoolCategory[]}>(categoriesUrl,{signal}), value => {
      categories.value = value.items;
    });
  }
}
async function submit(retry=false,recover=false) {
  if (!page.value || submitting.value || storageError.value || (recover&&(!pending.value||!checkedEmpty.value||frozen.value))
    || (!retry&&!recover&&(frozen.value||pending.value||!canConfirm.value))) return;
  submitting.value = true;
  error.value = '';
  try {
    if(!actor||workspaceActorKey(await readWorkspaceSession(lifetime.signal))!==actor)throw new Error('会话已变化，请重新打开切帧结果');
    const body = retry ? undefined : recover ? pending.value : JSON.stringify({manifest_revision:page.value.revision,purpose:purpose.value,
      selection:{mode:all.value?'filtered':'explicit',frame_indices:all.value?[]:[...selected.value],
        excluded_frame_indices:all.value?[...selected.value]:[]},
      label_codes:purpose.value==='positive'?[label.value]:[],category_ids:purpose.value==='negative'?[category.value]:[],
      affirmative_negative:purpose.value==='negative'&&affirmative.value});
    if(body){
      if(JSON.parse(body).manifest_revision!==page.value.revision)throw new Error('原入库范围版本已变化，请核对任务记录');
      sessionStorage.setItem(journalKey,body);pending.value=body;checkedEmpty.value=false;
    }
    await request(`${base}/${retry?'retry':'confirm'}`, {method:'POST',headers:{'Content-Type':'application/json'},body,signal:lifetime.signal});
  } catch (cause) {
    if (!lifetime.signal.aborted){
      const failure=cause as Error&{httpStatus?:number};
      if(!recover&&!retry&&[400,401,403,422].includes(failure.httpStatus||0)){
        try{sessionStorage.removeItem(journalKey);pending.value=''}catch{storageError.value=true}
      }
      error.value=failure.message;
    }
  } finally {
    submitting.value = false;
    if (!lifetime.signal.aborted) await load();
  }
}

void load();
</script>

<template>
  <section aria-label="暂存切帧结果" class="video-stage">
    <div class="stage-actions stage-heading">
      <p v-if="page" role="status">已抽取 {{page.total}} 张 · {{page.ingestion?statusLabels[page.ingestion.status]||page.ingestion.status:'待确认入库'}}
        <template v-if="page.ingestion?.result"> · 已入库 {{page.ingestion.result.ingested_frames}} · 失败 {{page.ingestion.result.failed_frames}} · 已排除 {{page.ingestion.result.excluded_frames}}</template>
      </p>
      <strong v-else>暂存切帧结果</strong>
      <el-button size="small" :loading="reads.busy.frames" @click="load()">刷新入库状态</el-button>
      <a v-if="page?.ingestion?.result?.ingested_frames" :href="materialUrl">查看该视频入库素材</a>
    </div>
    <el-alert v-if="error||reads.errors.frames||reads.errors.labels||reads.errors.categories" type="error" :closable="false"
      :title="error||reads.errors.frames||reads.errors.labels||reads.errors.categories" />
    <el-alert v-if="storageError" type="error" title="无法保存入库核验记录，请检查浏览器存储。" :closable="false" />
    <el-alert v-if="pending&&!frozen" type="warning" title="原入库请求待核验" :closable="false">
      <p>先查询原任务。未查到入库记录时，只能使用原范围和用途再次提交。</p>
      <el-button :disabled="submitting||reads.busy.frames" @click="load()">核对原入库请求</el-button>
      <el-button v-if="checkedEmpty" :disabled="submitting||reads.busy.frames||storageError" @click="submit(false,true)">重试原入库请求</el-button>
    </el-alert>
    <el-button v-if="page?.ingestion&&['FAILED','PARTIAL_SUCCESS','CANCELLED'].includes(page.ingestion.status)" :loading="submitting" @click="submit(true)">重试未完成入库</el-button>
    <div v-if="page && !frozen && !pending" class="stage-actions">
      <el-button size="small" @click="selectPage">选择本页</el-button>
      <el-button size="small" @click="clearSelection(); all=true">选择全部暂存帧</el-button>
      <el-button size="small" @click="clearSelection">取消选择</el-button>
      <span>已选 {{selectedCount}} 张<span v-if="all">，排除 {{selected.size}} 张</span></span>
    </div>
    <div class="frame-grid">
      <article v-for="frame in page?.items||[]" :key="frame.frame_index">
        <MaterialPreview :image="picture(frame)" :project-id="projectId" :staged-frame="{taskId,frameIndex:frame.frame_index}" :show-boxes="false" framed />
        <label v-if="!frozen&&!pending"><input type="checkbox" :checked="all!==selected.has(frame.frame_index)" @change="toggle(frame.frame_index)"> 源帧 {{frame.frame_index}}</label>
        <span v-else>源帧 {{frame.frame_index}} · {{stateLabels[frame.state]||frame.state}}</span>
        <span>{{frame.frame_time_seconds.toFixed(3)}} 秒</span>
        <small v-if="frame.error">{{frame.error}}</small>
        <div class="stage-actions"><el-button link @click="activeFrame=frame">查看详情</el-button><a :href="`${base}/${frame.frame_index}/content?download=true`">下载</a></div>
      </article>
    </div>
    <div v-if="page" class="stage-actions">
      <el-button size="small" :disabled="!offset||reads.busy.frames" @click="load(Math.max(0,offset-24))">上一页</el-button>
      <el-button size="small" :disabled="page.next_offset===null||reads.busy.frames" @click="load(page.next_offset??offset)">下一页</el-button>
    </div>
    <Teleport :to="footerTarget||'body'" :disabled="!desktop||!footerTarget">
    <div v-if="page&&!frozen&&!pending" class="stage-actions stage-confirm">
      <label>入库用途 <el-select v-model="purpose" aria-label="入库用途" @change="loadPurpose"><el-option label="原始待处理素材" value="unclassified" /><el-option label="正样本待标注" value="positive" /><el-option v-if="split!=='test'" label="负样本" value="negative" /></el-select></label>
      <label v-if="purpose==='positive'">目标标签 <el-select v-model="label" aria-label="目标标签" placeholder="搜索标签" clearable value-on-clear="" filterable><el-option v-for="option in labels" :key="option.code" :label="option.name" :value="option.code" /></el-select></label>
      <template v-if="purpose==='negative'">
        <label>负样本分类 <NegativeCategorySelect v-model="category" :categories="categories" label="负样本分类"
          placeholder="搜索分类" assign :loading="reads.busy.categories" :read-error="reads.errors.categories"/></label>
        <label><input v-model="affirmative" type="checkbox"> 已核对所选帧，不含需保留的标注目标</label>
      </template>
      <el-button type="primary" :loading="submitting" :disabled="!canConfirm||storageError" @click="submit()">确认所选帧入库</el-button>
    </div>
    </Teleport>
    <div v-if="activeFrame" role="group" aria-label="暂存帧图片详情">
      <div class="stage-actions">
        <strong>源帧 {{activeFrame.frame_index}} · {{activeFrame.frame_time_seconds.toFixed(3)}} 秒</strong>
        <el-button :disabled="!canPreviousFrame||reads.busy.frames" @click="stepActive(-1)">上一帧</el-button>
        <el-button :disabled="!canNextFrame||reads.busy.frames" @click="stepActive(1)">下一帧</el-button>
        <el-button @click="activeFrame=undefined">关闭图片详情</el-button>
      </div>
      <p v-if="activeFrame.error" class="frame-error" role="status">帧状态：{{ activeFrame.error }}</p>
      <MaterialPreview :image="picture(activeFrame)" :project-id="projectId" :staged-frame="{taskId,frameIndex:activeFrame.frame_index}" :show-boxes="false" full />
    </div>
  </section>
</template>

<style scoped>
.video-stage { display: grid; gap: .65rem; margin-top: 1rem; }
.stage-actions { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem; }
.frame-grid { display: grid; grid-template-columns: repeat(auto-fill,minmax(130px,1fr)); gap: .7rem; }
.frame-grid article { display: grid; gap: .3rem; padding: .5rem; border: 1px solid var(--ui-border); border-radius: 8px; }
.frame-grid article:has(input:checked) { border-color: var(--el-color-primary); background: var(--el-color-primary-light-9); }
.frame-grid :deep(.material-media) { --media-frame: 4 / 3; }
.stage-confirm label:has(.el-select) { display:grid; gap:4px; flex:0 1 180px; min-width:145px; font-size:13px; }
.stage-confirm { align-items:end; padding: .8rem; border: 1px solid var(--ui-border); border-radius: 8px; background: var(--el-fill-color-light); }
.frame-error{margin:0;color:var(--el-color-danger);font-size:13px;line-height:1.5;overflow-wrap:anywhere}
</style>

<style scoped>
.video-stage { gap: .8rem; }
.stage-heading [role="status"] { margin: 0; line-height: 1.6; overflow-wrap: anywhere; }
.stage-actions :deep(.el-button + .el-button) { margin-left: 0; }
.frame-grid article { min-width: 0; background: var(--el-bg-color); align-content: start; }
.frame-grid article label, .frame-grid article span, .frame-grid article small { overflow-wrap: anywhere; line-height: 1.5; }
.frame-grid article small { color: var(--el-color-danger); }
.frame-grid article .stage-actions { justify-content: space-between; }
.stage-confirm { gap: .75rem; }
.stage-confirm label { line-height: 1.5; }
@media (min-width: 800px) {
  .stage-confirm { justify-content: flex-end; align-items: center; padding: 0; border: 0; background: none; }
  .stage-confirm label:has(.el-select) {
    grid-template-columns: max-content minmax(135px,1fr);
    align-items: center;
    gap: .5rem;
    flex-basis: 240px;
  }
}
@media (min-width: 800px) and (max-width: 1050px) {
  .video-stage { margin-top: .5rem; gap: .5rem; }
  .frame-grid { grid-template-columns: repeat(auto-fill,minmax(170px,1fr)); gap: .5rem; }
}
@media (max-width: 600px) { .frame-grid { grid-template-columns: repeat(auto-fill,minmax(120px,1fr)); } .stage-confirm label:has(.el-select) { flex: 1 1 100%; } }
</style>
