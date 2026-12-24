<script setup lang="ts">
import {computed,nextTick,onMounted,onUnmounted,ref} from 'vue';
import MaterialPreview from '../components/MaterialPreview.vue';
import type {MaterialRow} from '../types/materials';
import type {VideoResultMaterial} from '../api/video-tasks';

const props=defineProps<{
  projectId:string;
  taskId:string;
  videoName?:string;
  taskStatus:string;
  frames:VideoResultMaterial[];
  reportedFrames?:unknown;
}>();
const pageSize=12;
const page=ref(1),activeId=ref('');
const opener=ref<HTMLElement|null>(null),scrollHost=ref<HTMLElement|null>(null),openerScroll=ref(0);
const frames=computed(()=>{
  const seen=new Set<string>();
  return props.frames.map((frame,index)=>({...frame,id:String(frame.image_id||''),
    order:Number.isFinite(Number(frame.source_frame_index))?Number(frame.source_frame_index):Number.MAX_SAFE_INTEGER,
    fallback:index})).filter(frame=>{
    if(!frame.id||seen.has(frame.id))return false;
    seen.add(frame.id);return true;
  }).sort((left,right)=>left.order-right.order||left.fallback-right.fallback);
});
const total=computed(()=>frames.value.length);
const pages=computed(()=>Math.max(1,Math.ceil(total.value/pageSize)));
const visible=computed(()=>frames.value.slice((page.value-1)*pageSize,page.value*pageSize));
const activeIndex=computed(()=>frames.value.findIndex(frame=>frame.id===activeId.value));
const active=computed(()=>activeIndex.value>=0?frames.value[activeIndex.value]:null);
const reported=computed(()=>{
  const value=props.reportedFrames;
  return typeof value==='number'&&Number.isSafeInteger(value)&&value>=0?value:null;
});
const missing=computed(()=>reported.value!==null&&reported.value>total.value?reported.value-total.value:0);
const mismatch=computed(()=>reported.value!==null&&reported.value<total.value);
const pageLabel=computed(()=>`第 ${page.value} / ${pages.value} 页`);

function frameIndex(frame:VideoResultMaterial){
  const value=Number(frame.source_frame_index);
  return Number.isSafeInteger(value)&&value>=0?String(value):'未记录';
}
function picture(frame:VideoResultMaterial&{id:string}):MaterialRow{
  const project=encodeURIComponent(props.projectId),id=encodeURIComponent(frame.id);
  return {id:frame.id,filename:`${props.videoName||'视频'} · 源帧 ${frameIndex(frame)}`,
    thumbnail_url:`/api/v61/projects/${project}/materials/${id}/content/thumbnail`,
    content_url:`/api/v61/projects/${project}/materials/${id}/content`,
    content_sha256:frame.sha256||'',width:0,height:0};
}
function scrollParent(start:HTMLElement|null){
  for(let node=start?.parentElement||null;node;node=node.parentElement){
    const style=getComputedStyle(node);
    if(/(auto|scroll)/.test(style.overflowY)&&node.scrollHeight>node.clientHeight+2)return node;
  }
  return document.scrollingElement as HTMLElement|null;
}
function openFrame(id:string){
  const focused=document.activeElement;
  opener.value=focused instanceof HTMLElement&&focused.isConnected?focused:null;
  scrollHost.value=scrollParent(opener.value);
  openerScroll.value=scrollHost.value?.scrollTop??0;
  activeId.value=id;
}
function closeFrame(){
  const target=opener.value,host=scrollHost.value,top=openerScroll.value;
  activeId.value='';
  opener.value=null;scrollHost.value=null;openerScroll.value=0;
  void nextTick(()=>{
    if(host&&top>=0)host.scrollTop=top;
    if(target?.isConnected)target.focus({preventScroll:true});
  });
}
function viewerKeydown(event:KeyboardEvent){
  if(event.key!=='Escape'||!activeId.value)return;
  event.preventDefault();event.stopPropagation();event.stopImmediatePropagation();
  closeFrame();
}
onMounted(()=>window.addEventListener('keydown',viewerKeydown,true));
onUnmounted(()=>window.removeEventListener('keydown',viewerKeydown,true));
function stepFrame(delta:number){
  const next=activeIndex.value+delta;
  if(next<0||next>=frames.value.length)return;
  activeId.value=frames.value[next].id;
}
function nextPage(){if(page.value<pages.value)page.value++}
function previousPage(){if(page.value>1)page.value--}
</script>

<template>
 <section class="video-history-frames" aria-label="历史切帧图像">
  <p role="status">任务状态：{{ taskStatus }} · 任务记录已生成 {{ reported !== null ? `${reported} 张` : '未提供' }} · 可查看历史帧 {{ total }} 张 · {{ pageLabel }}</p>
  <el-alert v-if="!total" type="warning" :closable="false" title="该历史任务没有可读取的帧清单"
    :description="`任务记录已生成 ${reported ?? '未提供'} 张，但未保留可读取的历史帧对象。请回到素材库核对已入库结果。`"/>
  <el-alert v-else-if="missing" type="warning" :closable="false" :title="`有 ${missing} 张已生成帧不在历史帧清单中`"
    description="仅展示服务端结果记录的真实帧对象，未用其他任务或当前帧补齐。"/>
  <el-alert v-else-if="mismatch" type="warning" :closable="false" title="历史帧清单数量大于任务生成计数，请核对结果记录"/>
  <div v-if="total" class="history-frame-grid">
   <article v-for="frame in visible" :key="frame.id" :class="{active:frame.id===activeId}">
    <MaterialPreview :image="picture(frame)" :project-id="projectId" :show-boxes="false" framed openable @open="openFrame(frame.id)"/>
    <strong>源帧 {{ frameIndex(frame) }}</strong>
    <small>历史帧对象 {{ frame.id }}</small>
   </article>
  </div>
  <div v-if="total" class="history-pager">
   <el-button size="small" :disabled="page<=1" @click="previousPage">上一页</el-button>
   <span>{{ pageLabel }} · 共 {{ total }} 张</span>
   <el-button size="small" :disabled="page>=pages" @click="nextPage">下一页</el-button>
  </div>
  <div v-if="active" class="history-frame-viewer" role="group" aria-label="历史帧放大查看">
   <div class="history-frame-viewer-head">
    <strong>源帧 {{ frameIndex(active) }} · {{ activeIndex+1 }} / {{ total }}</strong>
    <div>
     <el-button size="small" :disabled="activeIndex<=0" @click="stepFrame(-1)">上一帧</el-button>
     <el-button size="small" :disabled="activeIndex>=total-1" @click="stepFrame(1)">下一帧</el-button>
     <el-button size="small" @click="closeFrame">关闭放大查看</el-button>
    </div>
   </div>
   <MaterialPreview :image="picture(active)" :project-id="projectId" :show-boxes="false" full native-size/>
  </div>
 </section>
</template>

<style scoped>
.video-history-frames{display:grid;gap:12px;margin-top:16px;min-width:0}
.video-history-frames>p{margin:0;font-size:13px;line-height:1.6;color:var(--workspace-muted);font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
.history-frame-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:12px;min-width:0}
.history-frame-grid article{display:grid;align-content:start;gap:3px;min-width:0;padding:8px;border:1px solid var(--workspace-line);border-radius:8px;background:var(--workspace-surface)}
.history-frame-grid article.active{border-color:var(--el-color-primary);background:var(--el-color-primary-light-9)}
.history-frame-grid strong,.history-frame-grid small{display:block;min-width:0;overflow-wrap:anywhere;line-height:1.5}
.history-frame-grid small{color:var(--workspace-muted);font-size:12px}
.history-pager{display:flex;align-items:center;justify-content:center;gap:12px;flex-wrap:wrap;font-size:13px;font-variant-numeric:tabular-nums}
.history-frame-viewer{display:grid;gap:10px;padding:12px;border:1px solid var(--workspace-line);border-radius:10px;background:var(--workspace-page);min-width:0}
.history-frame-viewer-head{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.history-frame-viewer-head>div{display:flex;gap:6px;flex-wrap:wrap}
.history-frame-viewer-head :deep(.el-button+.el-button){margin-left:0}
@media(max-width:600px){.history-frame-grid{grid-template-columns:repeat(auto-fill,minmax(120px,1fr));gap:8px}}
</style>
