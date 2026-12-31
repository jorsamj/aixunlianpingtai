<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref,shallowRef} from 'vue';
import {onBeforeRouteLeave,onBeforeRouteUpdate,useRoute,useRouter} from 'vue-router';
import FormalAnnotationEditor from './FormalAnnotationEditor.vue';
import MaterialPreview from '../components/MaterialPreview.vue';
import {getReviewLabels,type ReviewLabel} from '../api/ai-review';
import {materialsApi} from '../api/materials';
import {useReadScope} from '../composables/useReadScope';
import type {MaterialFilters,MaterialPage} from '../types/materials';
import {request} from './http';
import {useWorkspace} from './main';
import {readAnnotationQueue} from './material-selection';
import {safeReturnHref} from '../views/native-workspace';

const route=useRoute(),router=useRouter(),projectId=String(route.params.projectId);
const returnToHref=computed(()=>safeReturnHref(route.query.returnTo));
const controller=new AbortController(),reads=useReadScope(controller),api=materialsApi({projectId,get:request,signal:controller.signal,memory:{}});
const filters:MaterialFilters={query:'',labels:[],annotation_state:'',sample_kind:'',processing_status:'',quality_status:'',storage_source_id:'',source_batch_id:'',created_from:'',created_to:'',dataset_id:''};
for(const key of Object.keys(filters) as (keyof MaterialFilters)[]){
  if(key==='labels')continue;
  const value=route.query[key];
  if(typeof value==='string')filters[key]=value;
}
const routeLabel=route.query.label;
filters.labels=[...new Set((Array.isArray(routeLabel)?routeLabel:typeof routeLabel==='string'?[routeLabel]:[]).filter((value):value is string=>typeof value==='string'&&!!value.trim()))];
if(typeof route.query.queue_query==='string')filters.query=route.query.queue_query;
if(typeof route.query.queue_state==='string')filters.annotation_state=route.query.queue_state;
const search=ref(filters.query),annotationState=ref(filters.annotation_state);
const active=computed(()=>typeof route.query.image==='string'?route.query.image:'');
const selectionOnly=typeof route.query.selected==='string';
let selectionIds:string[]=[];
if(selectionOnly){
  try{selectionIds=readAnnotationQueue(useWorkspace().actorKey,projectId,route.query.selected)}catch{/* Show the empty selection error below. */}
}
const start=Number(route.query.queue_page??(selectionOnly?1:route.query.page));
const pageNumber=ref(Number.isSafeInteger(start)&&start>0?start:1);
const queueSettling=ref(false),mobileQueueOpen=ref(false);
const page=shallowRef<MaterialPage>(),labels=shallowRef<ReviewLabel[]>();
const editor=ref<InstanceType<typeof FormalAnnotationEditor>>();
const index=computed(()=>page.value?.items.findIndex(row=>row.id===active.value)??-1);
const hasNext=computed(()=>index.value>=0&&!!page.value&&(index.value+1<page.value.items.length||page.value.has_next));
const queueStatus:Record<string,string>={annotated:'已标注',unannotated:'待标注',confirmed_empty:'已确认无目标',partial:'范围不完整',needs_review:'待审核'};
function returnQuery(){
  const query:Record<string,string|string[]>={};
  for(const key of ['query','annotation_state','sample_kind','processing_status','quality_status','storage_source_id','source_batch_id','created_from','created_to','dataset_id','page','layout','detail','return_scroll']){
    const value=route.query[key];if(typeof value==='string'&&value)query[key]=value;
  }
  const label=route.query.label;
  if(Array.isArray(label))query.label=label.filter((value):value is string=>typeof value==='string'&&!!value);
  else if(typeof label==='string'&&label)query.label=label;
  return query;
}
function select(id:string){
  if(id!==active.value)return router.replace({query:{...route.query,image:id}});
}
async function readQueue(query:MaterialFilters,number:number,signal:AbortSignal):Promise<MaterialPage>{
  if(!selectionOnly)return api.listAtOrBefore(query,number,signal);
  const pageSize=12,total=selectionIds.length,totalPages=Math.max(1,Math.ceil(total/pageSize));
  if(!total)throw new Error('当前标注选择不可恢复，请返回素材库重新选择。');
  const target=Math.min(number,totalPages);
  const items=await Promise.all(selectionIds.slice((target-1)*pageSize,target*pageSize).map(async id=>{
    const detail=await api.detail(id,signal);
    return detail.image;
  }));
  return {ok:true,project_id:projectId,items,total,page:target,page_size:pageSize,total_pages:totalPages,has_next:target<totalPages};
}
async function loadPage(number:number,edge?:'first'|'last',nextFilters=filters){
  let loaded:MaterialPage|undefined;
  await reads.run('page',signal=>readQueue(nextFilters,number,signal),result=>{loaded=result});
  if(!loaded||controller.signal.aborted)return;
  const target=edge==='last'?loaded.items.at(-1):(edge||!active.value?loaded.items[0]:undefined);
  const queueQuery={...route.query,image:target?.id??(edge?'':active.value),
    queue_query:nextFilters.query,queue_state:nextFilters.annotation_state,queue_page:String(loaded.page)};
  if(await router.replace({query:queueQuery})&&String(route.query.image||'')!==queueQuery.image)return;
  if(controller.signal.aborted)return;
  page.value=loaded;pageNumber.value=loaded.page;Object.assign(filters,nextFilters);
}
async function refreshAfterSave(id:string,advance:boolean,cleared:boolean){
  if(active.value!==id||queueSettling.value)return;
  queueSettling.value=true;
  const requested=pageNumber.value;
  const prior=page.value?.items||[];
  const oldIndex=prior.findIndex(row=>row.id===id);
  let fresh:MaterialPage|undefined;
  try{
    await reads.run('page',signal=>readQueue(filters,requested,signal),result=>{fresh=result});
    if(!fresh||controller.signal.aborted||active.value!==id)return;
    const current=fresh.items.findIndex(row=>row.id===id);
    page.value=fresh;pageNumber.value=fresh.page;
    if(current>=0){
      if(advance)await moveWithinFreshPage(current);
      return;
    }
    if(cleared&&!advance)return;
    const following=new Set(oldIndex<0?[]:prior.slice(oldIndex+1).map(row=>row.id));
    const next=fresh.items.find(row=>following.has(row.id))||fresh.items[0];
    await select(next?.id||'');
  }finally{queueSettling.value=false}
}
async function moveWithinFreshPage(current:number){
  const next=page.value?.items[current+1];
  if(next)await select(next.id);
  else if(page.value?.has_next)await loadPage(pageNumber.value+1,'first');
}
function navigate(delta:number){
  if(queueSettling.value||reads.busy.page||index.value<0||!page.value)return;
  const target=page.value.items[index.value+delta];
  if(target){select(target.id);return}
  if(delta<0&&pageNumber.value>1)changePage(-1,'last');
  if(delta>0&&page.value.has_next)changePage(1,'first');
}
function blockingOverlay(){
  return Array.from(document.querySelectorAll<HTMLElement>('.el-overlay,[role="alertdialog"],dialog[open],.el-message-box,.modal'))
    .some(layer=>!layer.closest('[hidden],[aria-hidden="true"],[inert]')&&layer.getClientRects().length>0&&getComputedStyle(layer).visibility!=='hidden');
}
function annotationShortcut(event:KeyboardEvent){
  if(event.defaultPrevented||event.isComposing||event.ctrlKey||event.metaKey||event.altKey)return;
  if(event.key!=='ArrowLeft'&&event.key!=='ArrowRight')return;
  if(queueSettling.value||reads.busy.page||index.value<0||!page.value||blockingOverlay())return;
  const target=event.target instanceof HTMLElement?event.target:null;
  if(target?.closest('input,textarea,select,[contenteditable="true"],[role="textbox"],[role="combobox"],[role="spinbutton"],.a9s-annotationlayer,.a9s-annotation,.editor-world'))return;
  event.preventDefault();
  void navigate(event.key==='ArrowLeft'?-1:1);
}
function changePage(delta:number,edge:'first'|'last'){
  if(queueSettling.value||reads.busy.page)return;
  void loadPage(pageNumber.value+delta,edge);
}
function searchQueue(){
  if(queueSettling.value||reads.busy.page)return;
  void loadPage(1,'first',{...filters,query:search.value.trim(),annotation_state:annotationState.value});
}
function loadLabels(){return reads.run('labels',signal=>getReviewLabels(projectId,signal),value=>{labels.value=value})}
async function back(){
  // An explicit ?back= (quality centre, report, sample review) keeps the user on
  // the page they came from; it only ever navigates, never moves samples.
  const source=typeof route.query.back==='string'?route.query.back:'';
  if(source.startsWith('/projects/')){
    const target=router.resolve(source);
    if(target.params.projectId===projectId){
      if(target.name==='materials'){
        const query={...target.query,return_scroll:returnQuery().return_scroll};
        if(selectionOnly&&selectionIds.length&&typeof route.query.selected==='string'){
          void router.push({path:target.path,query:{...query,annotation_return:route.query.selected}});
        }else void router.push({path:target.path,query});
      }else void router.push(source);
      return;
    }
  }
  if(returnToHref.value){
    if(!editor.value||await editor.value.settleForLeave()){
      if(window.dispatchEvent(new Event('workspace-before-leave',{cancelable:true})))window.location.assign(returnToHref.value);
    }
    return;
  }
  void router.push({name:'materials',params:{projectId},query:returnQuery()})
}
function beforeLogout(event:Event){if(editor.value&&!editor.value.mayLeave())event.preventDefault()}
onBeforeRouteLeave(async()=>editor.value?await editor.value.settleForLeave():true);
onBeforeRouteUpdate(async(to,from)=>
  (to.params.projectId===from.params.projectId&&to.query.image===from.query.image&&to.query.selected===from.query.selected)||(editor.value?await editor.value.settleForLeave():true));
onMounted(()=>{window.addEventListener('workspace-before-leave',beforeLogout);window.addEventListener('keydown',annotationShortcut);void loadLabels();void loadPage(pageNumber.value)});
onBeforeUnmount(()=>{window.removeEventListener('workspace-before-leave',beforeLogout);window.removeEventListener('keydown',annotationShortcut);controller.abort()});
</script>

<template>
  <div class="formal-workbench">
    <div class="mobile-queue-control">
      <el-button :aria-expanded="mobileQueueOpen" aria-controls="formal-material-queue"
        @click="mobileQueueOpen=!mobileQueueOpen">{{mobileQueueOpen?'收起素材队列':'展开素材队列'}}</el-button>
    </div>
    <aside id="formal-material-queue" class="formal-queue" :class="{'mobile-open':mobileQueueOpen}">
      <div class="queue-title"><h2>素材队列</h2><span v-if="page">{{page.total}} 张</span></div>
      <div class="queue-tools"><router-link class="queue-link" :to="{name:'labels',params:{projectId}}">标签管理</router-link></div>
      <form v-if="!selectionOnly" class="queue-filter" @submit.prevent="searchQueue">
        <el-input v-model="search" aria-label="队列名称" placeholder="搜索图片"/>
        <el-select v-model="annotationState" aria-label="队列标注状态">
          <el-option label="全部状态" value=""/><el-option label="待标注" value="unannotated"/>
          <el-option label="已标注" value="annotated"/><el-option label="已确认无目标" value="confirmed_empty"/>
          <el-option label="范围不完整" value="partial"/><el-option label="待审核" value="needs_review"/>
        </el-select>
        <el-button native-type="submit" :loading="reads.busy.page">查询</el-button>
      </form>
      <el-alert v-if="reads.errors.page" :title="reads.errors.page" type="error" :closable="false"/>
      <el-skeleton v-if="!page&&reads.busy.page" :rows="4" animated/>
      <div class="queue-list" v-else aria-label="可标注素材">
        <button v-for="item in page?.items" :key="item.id" type="button" :aria-current="item.id===active?'true':undefined"
          :aria-label="item.filename" :disabled="reads.busy.page||queueSettling" @click="select(item.id)">
          <MaterialPreview class="queue-thumb" framed passive :image="item" :project-id="projectId" :show-boxes="false" aria-hidden="true"/>
          <span><strong :title="item.filename">{{item.filename}}</strong><small>{{queueStatus[item.annotation_state||'']||'状态待核对'}}</small></span>
        </button>
      </div>
      <div class="queue-tools">
        <el-button :disabled="index<0||reads.busy.page||(index===0&&pageNumber===1)" @click="navigate(-1)">上一张</el-button>
        <el-button :disabled="!hasNext||reads.busy.page" @click="navigate(1)">下一张</el-button>
      </div>
      <div class="queue-tools">
        <el-button link :disabled="pageNumber<=1||reads.busy.page" @click="changePage(-1,'first')">上一页</el-button>
        <span>第 {{pageNumber}} 页</span>
        <el-button link :disabled="!page?.has_next||reads.busy.page" @click="changePage(1,'first')">下一页</el-button>
      </div>
    </aside>
    <section class="formal-stage">
      <FormalAnnotationEditor v-if="active&&labels&&(!selectionOnly||index>=0)" :key="active" ref="editor" :project-id="projectId"
        :image-id="active" :labels="labels" :has-next="hasNext" @back="back" @navigate="navigate" @settled="refreshAfterSave"/>
      <div v-else class="queue-empty">
        <el-alert v-if="reads.errors.labels" :title="reads.errors.labels" type="error" :closable="false"/>
        <el-button v-if="reads.errors.labels" @click="loadLabels">重试标签读取</el-button>
        <p v-else-if="reads.busy.labels||reads.busy.page" role="status">正在读取素材和标签…</p>
        <p v-else>当前范围没有可标注的图片。</p>
      </div>
    </section>
  </div>
</template>

<style scoped>
.mobile-queue-control{display:none}
@media(max-width:600px){
 .formal-workbench{display:flex!important;flex-direction:column;height:auto!important;min-height:0!important}
 .mobile-queue-control{display:block}
 .formal-queue:not(.mobile-open){display:none}
 .formal-queue.mobile-open{max-height:48dvh}
 .formal-stage{min-height: calc(100dvh - 210px)}
}

.formal-workbench{display:grid;grid-template-columns:clamp(160px,16vw,232px) minmax(0,1fr);gap:10px;height:calc(100dvh - 88px);min-height:520px}
.formal-stage,.formal-queue{min-height:0;min-width:0;background:var(--workspace-surface);border:1px solid var(--ui-border,#e2e8f0);border-radius:var(--workspace-radius);overflow:hidden}
.formal-queue{display:flex;flex-direction:column;gap:8px;padding:10px}.formal-queue h2{font-size:15px;margin:0}.queue-title{display:flex;align-items:center;justify-content:space-between}.queue-title span,.queue-list small{font-size:12px;color:var(--workspace-muted)}
.queue-list{flex:1;overflow:auto;scrollbar-gutter:stable}.queue-list button{display:grid;grid-template-columns:42px minmax(0,1fr);align-items:center;gap:7px;width:100%;min-height:46px;margin-block:1px;padding:4px;text-align:left;border:1px solid transparent;border-radius:6px;background:transparent;color:inherit;cursor:pointer}
.queue-list button:focus-visible{outline:2px solid var(--ui-focus,#315be8);outline-offset:-2px}.queue-list button:hover:not(:disabled){background:var(--workspace-hover)}
.queue-list button[aria-current=true]{background:var(--ui-primary-soft,#eef3ff);border-color:var(--ui-primary,#315be8);color:var(--ui-primary-strong,#254fd2)}
.queue-list strong,.queue-list small{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.queue-thumb{--media-frame:1;border-radius:4px}
.queue-thumb :deep(.media-failed){padding:0;font-size:0}.queue-tools{display:flex;align-items:center;gap:4px;flex-wrap:wrap}.queue-tools :deep(.el-button){margin:0}.queue-tools span{font-size:12px}
.queue-link{font-size:12px;color:var(--ui-primary-strong,#254fd2)}
.queue-tools:last-child{justify-content:space-between;border-top:1px solid var(--ui-border,#e2e8f0);padding-top:4px}
.queue-filter{display:grid;gap:6px}.queue-empty{padding:20px}.formal-stage :deep(.editor-canvas){background:var(--workspace-page)}
.queue-title{padding:2px 2px 6px;border-bottom:1px solid var(--workspace-line)}
.queue-title span{background:var(--workspace-page);padding:2px 6px;border-radius:var(--ui-radius-control);font-variant-numeric:tabular-nums}
.queue-list button{grid-template-columns:48px minmax(0,1fr);gap:8px;padding:5px}
.queue-list button[aria-current=true]{box-shadow:inset 2px 0 var(--ui-primary)}
</style>
