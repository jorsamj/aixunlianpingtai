<script setup lang="ts">
import {computed,nextTick,onMounted,onUnmounted,ref} from 'vue';
import {useRoute,useRouter} from 'vue-router';
import {useReadScope} from '../composables/useReadScope';
import {getReviewTask,type ReviewTask} from '../api/ai-review';
import {adoptReviewed,confirmIteration,freezeFeedbackCandidates,isDigest,loadMiningMaterials,readFeedbackCandidates,readIteration,readMiningHistory,readReviewed,readTrainingSource,startMining} from '../api/training-iteration';
import type {FeedbackSample,IterationView,MiningSample,MiningTask,ReviewedSample} from '../api/training-iteration';
import MaterialPreview from '../components/MaterialPreview.vue';
import {readWorkspaceSession,useWorkspace,workspaceActorKey} from './main';

const props=defineProps<{projectId:string;algorithmId:string;versionId:string;evaluationId:string;dialogMode?:boolean}>();
const address={projectId:props.projectId,algorithmId:props.algorithmId,versionId:props.versionId};
const route=useRoute(),router=useRouter(),actor=useWorkspace().actorKey;
const controller=new AbortController(),reads=useReadScope(controller);
const activeTab=ref<'mine'|'history'>('mine');
const view=ref<IterationView>(),eligible=ref<MiningSample[]>([]),selected=ref(new Map<string,string>());
const eligibleCursors=ref<string[]>([]),eligibleNext=ref(''),eligibleScanned=ref(0);
const history=ref<MiningTask[]>([]),historyCursors=ref<string[]>([]),historyNext=ref(''),historyUnverified=ref(0);
const task=ref<ReviewTask>(),taskId=ref(''),taskInput=ref(''),reviewed=ref<ReviewedSample[]>([]),more=ref(false),offset=ref(0);
const miningChoices=ref<ReviewedSample[]>([]),feedback=ref<FeedbackSample[]>([]),feedbackChoices=ref<FeedbackSample[]>([]);
const truncated=ref(false),writing=ref(false),error=ref(''),notice=ref(''),consent=ref(false),copied=ref('');
const scope='mining-request:'+JSON.stringify([actor,...Object.values(address),props.evaluationId]);
interface MiningRequest {image_ids:string[];source:'existing';request_key:string;expected_model_sha256:string;expected_source_hashes:Record<string,string>}
const pending=ref<MiningRequest>();
const current=computed(()=>view.value?.current_version_id===props.versionId);
const actionCode=computed(()=>view.value?.decision.decision==='needs_data'?'supplement_data'
  :view.value?.decision.decision==='continue_training'?'continue_training':undefined);
const actionNames={supplement_data:'补充数据',continue_training:'继续训练'};
const canSupplement=computed(()=>current.value&&view.value?.action?.action==='supplement_data'&&view.value.action.status==='confirmed');
const canOpenTraining=computed(()=>current.value&&(view.value?.action?.action==='continue_training'||!!view.value?.candidate_set));
const states:Record<string,string>={QUEUED:'排队中',RUNNING:'运行中',AWAITING_CONFIRMATION:'待人工审核',
  SUCCEEDED:'已完成',FAILED:'失败',CANCEL_REQUESTED:'正在取消',CANCELLED:'已取消'};
const params={projectId:props.projectId};
const taskLink=computed(()=>({name:'ai-review-native',params:{...params,taskId:taskId.value}}));
const selectedPage=computed(()=>eligible.value.filter(row=>selected.value.has(row.image_id)).map(row=>row.image_id));
const canSelectPage=computed(()=>selected.value.size-selectedPage.value.length+eligible.value.length<=500);
const reviewedName=(row:ReviewedSample)=>row.evidence?.original_filename||row.image_id;
const shortDigest=(value?:string,head=10,tail=6)=>{const raw=String(value||'');return raw.length>head+tail+1?`${raw.slice(0,head)}…${raw.slice(-tail)}`:raw||'未提供'};
function candidateMedia(row:{image_id:string;filename?:string;content_sha256?:string}){
  return {
    id:row.image_id,filename:row.filename||row.image_id,content_sha256:row.content_sha256||'',
    thumbnail_url:`/api/v61/projects/${encodeURIComponent(props.projectId)}/materials/${encodeURIComponent(row.image_id)}/content/thumbnail`,
    content_url:`/api/v61/projects/${encodeURIComponent(props.projectId)}/materials/${encodeURIComponent(row.image_id)}/content`,
  };
}
const reviewedMedia=(row:ReviewedSample)=>candidateMedia({image_id:row.image_id,filename:reviewedName(row),
  content_sha256:row.evidence?.input_sha256||row.input_sha256||''});
type IterationViewer={queue:'eligible'|'reviewed';index:number};
const viewer=ref<IterationViewer|null>(null),viewerBusy=ref(false),viewerError=ref('');
const viewerVisible=ref(false);
let viewerToken=0,closingViewer:{key:string}|null=null;
const viewerRows=computed<Array<MiningSample|ReviewedSample>>(()=>viewer.value?(viewer.value.queue==='eligible'?eligible.value:reviewed.value):[]);
const viewerItem=computed(()=>viewer.value?viewerRows.value[viewer.value.index]:undefined);
const viewerMedia=computed(()=>{
  const row=viewerItem.value;if(!row||!viewer.value)return candidateMedia({image_id:'',filename:''});
  return viewer.value.queue==='eligible'?candidateMedia(row as MiningSample):reviewedMedia(row as ReviewedSample);
});
const viewerName=computed(()=>{
  const row=viewerItem.value;if(!row||!viewer.value)return '困难样本图片';
  return viewer.value.queue==='eligible'?String((row as MiningSample).filename||row.image_id):reviewedName(row as ReviewedSample);
});
const viewerCanPrev=computed(()=>!!viewer.value&&(viewer.value.index>0||(viewer.value.queue==='eligible'?eligibleCursors.value.length>1:offset.value>0)));
const viewerCanNext=computed(()=>!!viewer.value&&(viewer.value.index<viewerRows.value.length-1||(viewer.value.queue==='eligible'?!!eligibleNext.value:more.value)));
const viewerKey=computed(()=>viewer.value&&viewerItem.value?`${viewer.value.queue}:${viewerItem.value.image_id}`:'');
function openViewer(queue:'eligible'|'reviewed',index:number){
  const row=(queue==='eligible'?eligible.value:reviewed.value)[index];if(!row)return;
  viewerToken++;viewerBusy.value=false;closingViewer=null;viewerError.value='';viewer.value={queue,index};viewerVisible.value=true;
}
function beginViewerClose(){
  if(!viewer.value||!viewerVisible.value)return;
  closingViewer={key:viewerKey.value};viewerVisible.value=false;viewerToken++;viewerBusy.value=false;
}
function finishViewerClose(){
  const closing=closingViewer;if(!closing||viewerKey.value!==closing.key)return;
  closingViewer=null;viewerToken++;viewerBusy.value=false;viewerError.value='';viewer.value=null;viewerVisible.value=false;
  void nextTick(()=>{
    const key=closing.key;
    const button=Array.from(document.querySelectorAll<HTMLElement>('[data-iteration-viewer]')).find(node=>node.dataset.iterationViewer===key);
    if(button?.isConnected)button.focus({preventScroll:true});
  });
}
async function moveViewer(direction:-1|1){
  const current=viewer.value;if(!current||viewerBusy.value||writing.value)return;
  if(direction<0?!viewerCanPrev.value:!viewerCanNext.value)return;
  viewerError.value='';
  const rows=viewerRows.value;
  if(direction>0&&current.index<rows.length-1||direction<0&&current.index>0){
    viewer.value={...current,index:current.index+direction};return;
  }
  const token=++viewerToken;viewerBusy.value=true;
  try{
    if(current.queue==='eligible'){
      const before={rows:eligible.value,cursors:[...eligibleCursors.value],next:eligibleNext.value,scanned:eligibleScanned.value};
      await loadEligible(direction>0?eligibleCursors.value.length:eligibleCursors.value.length-2);
      if(token!==viewerToken||viewer.value!==current)return;
      if(reads.errors.eligible||!eligible.value.length){
        eligible.value=before.rows;eligibleCursors.value=before.cursors;eligibleNext.value=before.next;eligibleScanned.value=before.scanned;
        viewerError.value=reads.errors.eligible||'相邻批次没有可浏览的素材，已保留当前图片。';return;
      }
      viewer.value={...current,index:direction>0?0:eligible.value.length-1};
    }else{
      const before={rows:reviewed.value,offset:offset.value,more:more.value,consent:consent.value};
      await previewReviewed(direction>0?offset.value+24:Math.max(0,offset.value-24),true);
      if(token!==viewerToken||viewer.value!==current)return;
      if(reads.errors.reviewed||!reviewed.value.length){
        reviewed.value=before.rows;offset.value=before.offset;more.value=before.more;consent.value=before.consent;
        viewerError.value=reads.errors.reviewed||'相邻批次没有可浏览的候选，已保留当前图片。';return;
      }
      viewer.value={...current,index:direction>0?0:reviewed.value.length-1};
    }
  } finally{if(token===viewerToken)viewerBusy.value=false}
}
function viewerShortcut(event:KeyboardEvent){
  if(!viewer.value||event.defaultPrevented||event.isComposing||event.ctrlKey||event.metaKey||event.altKey||event.shiftKey)return;
  if(event.key!=='ArrowLeft'&&event.key!=='ArrowRight'||viewerBusy.value||writing.value)return;
  const dialog=document.querySelector<HTMLElement>('.iteration-viewer-dialog');
  if(!dialog||dialog.getClientRects().length===0)return;
  const active=document.activeElement;
  if(active instanceof HTMLElement&&active!==document.body&&!dialog.contains(active))return;
  const target=event.target instanceof HTMLElement?event.target:null;
  if(target?.closest('input,textarea,select,[contenteditable="true"],[role="textbox"],[role="combobox"],[role="spinbutton"]'))return;
  event.preventDefault();void moveViewer(event.key==='ArrowLeft'?-1:1);
}
async function copyDigest(value?:string,label=''){
  if(!value)return;
  try{await navigator.clipboard.writeText(value);copied.value=label}catch{copied.value=''}
}
function load(){
  return reads.run('iteration',signal=>readIteration(address,signal),value=>{
    if(value.evaluation_id!==props.evaluationId)throw new Error('冻结评测已变化，请重新打开报告');
    view.value=value;
  });
}
async function write(action:()=>Promise<void>){
  if(writing.value)return;
  writing.value=true;error.value='';notice.value='';
  try{
    if(!actor||workspaceActorKey(await readWorkspaceSession(controller.signal))!==actor)throw new Error('会话已变化，请重新打开报告');
    await action();
  }catch(cause){if(!controller.signal.aborted)error.value=(cause as Error).message}
  finally{writing.value=false}
}
function confirmDecision(){
  const decision=view.value?.decision.decision_id,code=actionCode.value;
  if(!current.value||!isDigest(decision)||!code||!window.confirm('确认'+actionNames[code]+'建议？本次确认只保存决策。'))return;
  return write(async()=>{await confirmIteration(address,code,decision,controller.signal);await load()});
}
function loadEligible(page=0){
  const cursor=page===eligibleCursors.value.length?eligibleNext.value:eligibleCursors.value[page]||'';
  return reads.run('eligible',signal=>loadMiningMaterials(address,cursor,signal),result=>{
    if(result.display_items?.length!==result.items.length||result.items.length>100||
      result.has_more!==!!result.next_cursor||(result.next_cursor&&result.next_cursor===cursor)||
      result.display_items.some((row,index)=>row.image_id!==result.items[index]||!isDigest(row.content_sha256)))
      throw new Error('挖掘范围缺少可信素材身份');
    eligible.value=result.display_items;
    eligibleCursors.value=[...eligibleCursors.value.slice(0,page),cursor];
    eligibleNext.value=result.next_cursor||'';
    eligibleScanned.value=result.scanned;
  });
}
function selectEligible(keys:string[]){
  const updated=new Map(selected.value),checked=new Set(keys);
  for(const row of eligible.value){
    if(!checked.has(row.image_id))updated.delete(row.image_id);
    else if(!updated.has(row.image_id))updated.set(row.image_id,row.content_sha256);
  }
  if(updated.size<=500)selected.value=updated;
}
function loadHistory(page=0){
  const cursor=page===historyCursors.value.length?historyNext.value:historyCursors.value[page]||'';
  return reads.run('history',signal=>readMiningHistory(address,cursor,signal),result=>{
    if(result.items.length>40||result.has_more!==!!result.next_cursor||(result.next_cursor&&result.next_cursor===cursor)||
      result.items.some(row=>!/^hm[a-f0-9]{14}$/.test(row.task_id)||!isDigest(row.model_sha256)))
      throw new Error('任务历史缺少可信来源');
    history.value=result.items;
    historyCursors.value=[...historyCursors.value.slice(0,page),cursor];
    historyNext.value=result.next_cursor||'';
    historyUnverified.value=result.unverified;
  });
}
function createMining(){
  if(!pending.value&&(!selected.value.size||!isDigest(view.value?.model_sha256)))return;
  if(!window.confirm(pending.value?'按原素材摘要重试原请求？':'创建所选素材的困难样本挖掘任务？'))return;
  return write(async()=>{
    let packet=pending.value;
    if(!packet){
      packet={image_ids:[...selected.value.keys()],source:'existing',
        request_key:Array.from(crypto.getRandomValues(new Uint8Array(16)),byte=>byte.toString(16).padStart(2,'0')).join(''),
        expected_model_sha256:view.value!.model_sha256,
        expected_source_hashes:Object.fromEntries(selected.value)};
      sessionStorage.setItem(scope,JSON.stringify(packet));pending.value=packet;
    }
    const receipt=await startMining(address,{...packet},controller.signal);
    const id=receipt.id||receipt.task_id;
    if(!id||!/^hm[a-f0-9]{14}$/.test(id))throw new Error('挖掘任务回执身份缺失');
    sessionStorage.setItem(scope+':task',id);sessionStorage.removeItem(scope);pending.value=undefined;
    taskInput.value=id;
    await Promise.all([findTask(),loadHistory()]);
  });
}
function findTask(){
  const id=taskInput.value.trim();
  if(!/^hm[a-f0-9]{14}$/.test(id))return;
  if(taskId.value!==id){
    reads.cancel('reviewed');taskId.value='';task.value=undefined;miningChoices.value=[];
    reviewed.value=[];offset.value=0;more.value=false;consent.value=false;
  }
  return reads.run('task',signal=>getReviewTask({projectId:props.projectId,taskId:id},signal),value=>{task.value=value;taskId.value=id});
}
function previewReviewed(start=0,preserveConsent=false){
  if(!taskId.value)return;
  return reads.run('reviewed',signal=>readReviewed(address,taskId.value,start,signal),value=>{
    if(value.ok!==true||value.items.length>24)throw new Error('审核候选范围无法核验');
    reviewed.value=value.items;more.value=value.has_more;offset.value=start;if(!preserveConsent)consent.value=false;
  });
}
function loadFeedback(){
  return reads.run('feedback',signal=>readFeedbackCandidates(address,signal),value=>{
    if(value.action_id!==view.value?.action?.action_id||value.items.length>500)throw new Error('补数候选与已确认决策不一致');
    feedback.value=value.items;truncated.value=value.truncated;feedbackChoices.value=[];consent.value=false;
  });
}
function selectReviewed(rows:ReviewedSample[]){
  const byId=new Map(miningChoices.value.map(row=>[row.image_id,row]));
  for(const row of reviewed.value)byId.delete(row.image_id);
  for(const row of rows)if(row.eligible&&isDigest(row.candidate_digest))byId.set(row.image_id,row);
  miningChoices.value=[...byId.values()];consent.value=false;
}
function freeze(fromMining:boolean){
  if(!consent.value||!canSupplement.value||view.value?.candidate_set)return;
  return write(async()=>{
    try{
      if(fromMining){
        const rows=miningChoices.value;
        if(!rows.length||rows.length>50||rows.some(row=>!isDigest(row.candidate_digest)))return;
        await adoptReviewed(address,taskId.value,rows.map(row=>({image_id:row.image_id,candidate_digest:row.candidate_digest!})),controller.signal);
      }else{
        const rows=feedbackChoices.value;
        if(!rows.length||rows.some(row=>!row.eligible||!isDigest(row.candidate_digest)))return;
        await freezeFeedbackCandidates(address,rows.map(row=>({feedback_id:row.feedback_id,candidate_digest:row.candidate_digest})),controller.signal);
      }
    }finally{
      consent.value=false;
      await load();
    }
    if(view.value?.candidate_set)notice.value='已读取原版本的冻结补数回执。';
  });
}
function openTraining(){
  const value=view.value,action=value?.action;
  if(!value||!action||!canOpenTraining.value)return;
  const source={...address,actionId:action.action_id,evaluationId:value.evaluation_id,candidateSetId:value.candidate_set?.candidate_set_id||''};
  try{
    readTrainingSource(value,source);
    void router.push({name:'training-create',params,query:{algorithm:props.algorithmId,source_version:props.versionId,
      evaluation:source.evaluationId,action:source.actionId,supplement:source.candidateSetId||undefined,
      back:route.fullPath,dialog:'1',...(typeof route.query.returnTo==='string'?{returnTo:route.query.returnTo}:{})}});
  }catch(cause){error.value=(cause as Error).message}
}
onMounted(()=>{
  try{
    const saved=sessionStorage.getItem(scope);
    if(saved)pending.value=JSON.parse(saved);
    taskInput.value=sessionStorage.getItem(scope+':task')||'';
  }catch{error.value='原困难样本记录无法读取'}
  void load();
  if(taskInput.value)void findTask();
  window.addEventListener('keydown',viewerShortcut);
});
onUnmounted(()=>{window.removeEventListener('keydown',viewerShortcut);controller.abort()});
</script>

<template>
 <section class="iteration">
  <header class="iteration-head">
   <div v-if="!dialogMode"><h3>困难样本与继续训练</h3><p class="iteration-hint">挖掘非 Test 素材、核验已审核候选，并冻结为原版本的补数范围。</p></div>
   <span v-else class="iteration-hint">核对原决策、补数回执及来源模型</span>
   <el-button :loading="reads.busy.iteration" :disabled="writing" @click="load">核对原决策与补数记录</el-button>
  </header>
  <el-alert v-if="error||reads.errors.iteration" :title="error||reads.errors.iteration" type="error" :closable="false"/>
  <p v-if="notice" role="status">{{notice}}</p>
  <p v-if="view&&!current" class="iteration-warning">当前报告为历史版本。</p>
  <div v-if="view" class="iteration-summary" aria-label="困难样本任务状态">
   <span v-if="actionCode" class="summary-fact"><span>评测建议</span><strong>{{actionNames[actionCode]}} · {{view.decision.weak_labels?.join('、')||'无额外标签'}}</strong></span>
   <span class="summary-fact"><span>任务状态</span><strong>{{taskId?(task?(states[task.status]||task.status):'待核验'):'未核验'}}</strong></span>
   <span class="summary-fact"><span>已采纳</span><strong>{{view.candidate_set?`${view.candidate_set.material_ids.length} 张`:'未冻结'}}</strong></span>
   <span class="summary-fact summary-sha"><span>来源模型</span><code :title="view.model_sha256">{{shortDigest(view.model_sha256)}}</code><el-button link size="small" :disabled="!view.model_sha256" @click="copyDigest(view.model_sha256,'source')">{{copied==='source'?'已复制':'复制'}}</el-button></span>
   <p v-if="view.candidate_set" class="iteration-receipt">原补数回执 {{view.candidate_set.candidate_set_id}} · {{view.candidate_set.material_ids.length}} 张</p>
  </div>
  <div v-if="actionCode&&view" class="iteration-actions iteration-decision">
   <el-button v-if="current&&!view.action" :disabled="writing" @click="confirmDecision">确认{{actionNames[actionCode]}}建议</el-button>
   <el-button v-if="canOpenTraining" type="primary" :disabled="writing" @click="openTraining">{{view.candidate_set?'使用已冻结补数进入训练':'带来源继续训练'}}</el-button>
  </div>
  <nav v-if="view" class="iteration-tabs" role="tablist" aria-label="困难样本工作区">
   <button type="button" role="tab" :aria-selected="activeTab==='mine'" :class="{active:activeTab==='mine'}" @click="activeTab='mine'">挖掘可补充素材</button>
   <button type="button" role="tab" :aria-selected="activeTab==='history'" :class="{active:activeTab==='history'}" @click="activeTab='history'">任务历史与核验</button>
  </nav>
  <section v-if="view&&activeTab==='mine'" class="iteration-panel" role="tabpanel" aria-label="挖掘可补充素材">
   <header class="iteration-panel-head"><h4>挖掘可补充素材</h4><span v-if="selected.size" class="iteration-count">已选 {{selected.size}} / 500 张</span></header>
   <p>冻结 Test 的问题样本可在评测中复核。挖掘范围由原服务按素材和内容摘要排除历史 Test。</p>
   <div class="iteration-actions">
    <el-button :loading="reads.busy.eligible" :disabled="writing||!!pending" @click="loadEligible()">读取可挖掘素材</el-button>
    <el-button :loading="writing" :disabled="!pending&&!selected.size" @click="createMining">{{pending?'重试原挖掘请求':'挖掘所选素材'}}</el-button>
    <span v-if="pending">原请求待核验 · {{pending.image_ids.length}} 张</span>
    <el-button v-if="selected.size&&!pending" :disabled="writing" @click="selected.clear()">清空选择</el-button>
    <el-checkbox v-if="eligible.length" :model-value="selectedPage.length===eligible.length" :disabled="!!pending||writing||!canSelectPage"
     @change="(checked:unknown)=>selectEligible(checked?eligible.map(row=>row.image_id):[])">选中当前批次</el-checkbox>
   </div>
   <el-alert v-if="reads.errors.eligible" :title="reads.errors.eligible" type="warning" :closable="false"/>
   <el-checkbox-group v-if="eligible.length" :model-value="selectedPage" class="candidate-grid" :disabled="!!pending||writing"
    @change="(keys:string[])=>selectEligible(keys)">
    <div v-for="(row,index) in eligible" :key="row.image_id" class="candidate-row">
     <MaterialPreview class="candidate-media" :image="candidateMedia(row)" :project-id="projectId" framed passive :show-boxes="false"/>
     <div class="candidate-body">
      <el-checkbox :value="row.image_id" :disabled="selected.size>=500&&!selected.has(row.image_id)">
       <span class="candidate-name" :title="row.filename||row.image_id">{{row.filename||row.image_id}}</span>
      </el-checkbox>
      <div class="candidate-meta"><code :title="row.content_sha256">{{shortDigest(row.content_sha256)}}</code>
       <el-button link size="small" @click.stop="copyDigest(row.content_sha256,'eligible:'+row.image_id)">{{copied==='eligible:'+row.image_id?'已复制':'复制摘要'}}</el-button>
       <el-button link size="small" :data-iteration-viewer="'eligible:'+row.image_id" :aria-label="`查看图片 ${row.filename||row.image_id}`" @click.stop="openViewer('eligible',index)">查看图片</el-button>
      </div>
     </div>
    </div>
   </el-checkbox-group>
   <p v-else-if="!reads.busy.eligible" class="iteration-empty">尚未读取可挖掘素材。</p>
   <div v-if="eligibleCursors.length" class="iteration-pager">
    <span>第 {{eligibleCursors.length}} 批 · 已检查 {{eligibleScanned}} 张 · 可挖掘 {{eligible.length}} 张</span>
    <div class="pager-buttons">
     <el-button :disabled="eligibleCursors.length<2||reads.busy.eligible||writing||!!pending" @click="loadEligible(eligibleCursors.length-2)">上一批素材</el-button>
     <el-button :disabled="!eligibleNext||reads.busy.eligible||writing||!!pending" @click="loadEligible(eligibleCursors.length)">下一批素材</el-button>
    </div>
   </div>
  </section>
  <section v-if="view&&activeTab==='history'" class="iteration-panel" role="tabpanel" aria-label="任务历史与核验">
   <header class="iteration-panel-head">
    <h4>挖掘任务历史与核验</h4>
    <el-button :loading="reads.busy.history" :disabled="writing" @click="loadHistory()">读取挖掘任务历史</el-button>
   </header>
   <div v-if="historyCursors.length" class="iteration-pager">
    <span>第 {{historyCursors.length}} 批 · {{history.length}} 条任务</span>
    <div class="pager-buttons">
     <el-button :disabled="historyCursors.length<2||reads.busy.history||writing" @click="loadHistory(historyCursors.length-2)">上一批任务</el-button>
     <el-button :disabled="!historyNext||reads.busy.history||writing" @click="loadHistory(historyCursors.length)">下一批任务</el-button>
    </div>
   </div>
   <el-alert v-if="reads.errors.history" :title="reads.errors.history" type="warning" :closable="false"/>
   <p v-if="historyUnverified">本批存在 {{historyUnverified}} 条来源无法核验的挖掘记录。</p>
   <div v-if="history.length" class="history-list">
    <button v-for="row in history" :key="row.task_id" type="button" class="history-row" :disabled="writing||reads.busy.task"
     @click="taskInput=row.task_id;findTask()">
     <code :title="row.task_id">{{shortDigest(row.task_id,14,6)}}</code>
     <time :datetime="row.created_at">{{row.created_at}}</time>
     <span>{{states[row.status]||row.status}}</span>
    </button>
   </div>
   <form class="task-verify" @submit.prevent="findTask">
    <el-input v-model="taskInput" aria-label="困难样本任务 ID" placeholder="困难样本任务 ID" :disabled="writing"/>
    <div class="task-verify-actions">
     <el-button native-type="submit" :loading="reads.busy.task">核验任务</el-button>
     <el-button v-if="task?.status==='SUCCEEDED'" :loading="reads.busy.reviewed" @click="previewReviewed(0)">读取已审核候选</el-button>
     <router-link v-if="taskId&&task?.status==='AWAITING_CONFIRMATION'" :to="taskLink">人工审核候选</router-link>
     <span v-if="task" class="iteration-count">{{states[task.status]||task.status}}<template v-if="task.phase"> · {{task.phase}}</template></span>
    </div>
   </form>
   <el-alert v-if="reads.errors.task||reads.errors.reviewed" :title="reads.errors.task||reads.errors.reviewed" type="warning" :closable="false"/>
   <div v-if="reviewed.length||offset" class="reviewed-head">
    <h4>已审核候选</h4>
    <span class="iteration-count">待采纳已选 {{miningChoices.length}} / 50 张</span>
   </div>
   <template v-if="reviewed.length||offset">
    <el-checkbox-group class="iteration-list candidate-grid" :model-value="miningChoices.map(row=>row.image_id)"
     @change="(keys:string[])=>selectReviewed(reviewed.filter(row=>keys.includes(row.image_id)))">
     <div v-for="(row,index) in reviewed" :key="row.image_id" class="candidate-row" :class="{ineligible:!row.eligible}">
      <MaterialPreview class="candidate-media" :image="reviewedMedia(row)" :project-id="projectId" framed passive :show-boxes="false"/>
      <div class="candidate-body">
       <p class="candidate-file" :title="reviewedName(row)">{{reviewedName(row)}}</p>
       <el-checkbox :value="row.image_id" :disabled="!row.eligible||writing||!!view.candidate_set" :aria-label="`选择 ${reviewedName(row)}`">
        <span class="candidate-id" :title="row.image_id">{{row.image_id}}</span>
       </el-checkbox>
       <p class="candidate-status" :class="{blocked:!row.eligible}">{{row.eligible?'正式 GT 已审核':(row.reason||'未通过资格核验')}}</p>
      <div class="candidate-meta">
       <template v-if="row.candidate_digest">
        <code :title="row.candidate_digest">{{shortDigest(row.candidate_digest)}}</code>
        <el-button link size="small" @click.stop="copyDigest(row.candidate_digest,'reviewed:'+row.image_id)">{{copied==='reviewed:'+row.image_id?'已复制':'复制摘要'}}</el-button>
       </template>
       <el-button link size="small" :data-iteration-viewer="'reviewed:'+row.image_id" :aria-label="`查看图片 ${reviewedName(row)}`" @click.stop="openViewer('reviewed',index)">查看图片</el-button>
       </div>
      </div>
     </div>
    </el-checkbox-group>
    <div class="iteration-pager">
     <span>本批 {{reviewed.length}} 条</span>
     <div class="pager-buttons">
      <el-button :disabled="!offset||reads.busy.reviewed" @click="previewReviewed(Math.max(0,offset-24))">上一批</el-button>
      <el-button :disabled="!more||reads.busy.reviewed" @click="previewReviewed(offset+24)">下一批</el-button>
     </div>
    </div>
   </template>
   <p v-else-if="task?.status==='SUCCEEDED'&&!reads.busy.reviewed" class="iteration-empty">尚未读取已审核候选。</p>
  </section>
  <section v-if="canSupplement&&!view?.candidate_set&&activeTab==='history'" class="iteration-panel" role="tabpanel" aria-label="确认补充范围">
   <header class="iteration-panel-head"><h4>确认补充范围</h4><span class="iteration-count">待采纳已选 {{miningChoices.length}} / 50 张</span></header>
   <div class="iteration-actions">
    <el-button :loading="reads.busy.feedback" @click="loadFeedback">读取已确认反馈</el-button>
    <el-alert v-if="reads.errors.feedback" :title="reads.errors.feedback" type="warning" :closable="false"/>
    <p v-if="truncated">本次展示前 500 条已确认反馈。</p>
   </div>
   <el-table v-if="feedback.length" :data="feedback" row-key="feedback_id" max-height="280"
    @selection-change="(rows:FeedbackSample[])=>{feedbackChoices=rows;consent=false}">
    <el-table-column type="selection" :selectable="(row:FeedbackSample)=>row.eligible&&!writing"/>
    <el-table-column prop="material_id" label="素材" min-width="130"/>
    <el-table-column label="准入原因" min-width="180"><template #default="{row}">{{row.eligible?'正式 GT 已核验':row.reason_codes.join('、')}}</template></el-table-column>
    <el-table-column label="正式标注" min-width="100"><template #default="{row}">
      <router-link v-if="row.material_id&&!row.eligible&&row.reason_codes.includes('ANNOTATION_REQUIRED')" :to="{name:'formal-annotation',params,query:{image:row.material_id}}">打开标注</router-link>
    </template></el-table-column>
   </el-table>
   <el-checkbox v-if="miningChoices.length||feedbackChoices.length" v-model="consent" :disabled="writing">已核对范围，确认冻结所选补数候选</el-checkbox>
   <div class="iteration-actions">
    <el-button type="primary" :loading="writing" :disabled="!consent||!miningChoices.length||miningChoices.length>50||!!feedbackChoices.length" @click="freeze(true)">采纳已审核挖掘样本（{{miningChoices.length}}/50）</el-button>
    <el-button :loading="writing" :disabled="!consent||!feedbackChoices.length||!!miningChoices.length" @click="freeze(false)">冻结选中反馈（{{feedbackChoices.length}}）</el-button>
   </div>
  </section>
  <!-- Legacy feedback and pagination actions are intentionally kept in their original owners. -->
  <el-dialog :model-value="!!viewer&&viewerVisible" title="困难样本图片连续查看" width="min(960px,calc(100vw - 48px))"
   align-center append-to-body class="iteration-viewer-dialog" :close-on-click-modal="false" @close="beginViewerClose" @closed="finishViewerClose">
   <div v-if="viewerItem&&viewer" class="iteration-viewer-stage">
    <div class="iteration-viewer-head"><strong>{{viewerName}}</strong><span>{{viewer.queue==='eligible'?'挖掘可补充素材':'已审核候选'}} · 第 {{viewer.index+1}} / {{viewerRows.length}} 张</span></div>
    <MaterialPreview :key="viewerKey" :image="viewerMedia" :project-id="projectId" full :show-boxes="false"/>
   </div>
   <el-alert v-if="viewerError" :title="viewerError" type="warning" :closable="false"/>
   <template #footer>
    <div class="iteration-viewer-actions">
     <el-button :disabled="!viewerCanPrev||viewerBusy||writing" @click="moveViewer(-1)">上一张</el-button>
     <span role="status">第 {{ viewer?(viewer.index+1):0 }} 张 / 本批 {{viewerRows.length}} 张</span>
     <el-button :disabled="!viewerCanNext||viewerBusy||writing" @click="moveViewer(1)">下一张</el-button>
     <el-button @click="beginViewerClose">关闭</el-button>
    </div>
   </template>
  </el-dialog>
 </section>
</template>

<style scoped>
.iteration{display:grid;gap:10px;min-width:0}
.iteration-head{display:flex;gap:12px;align-items:flex-start;justify-content:space-between;flex-wrap:wrap}
.iteration-head h3{margin:0;font-size:17px;line-height:1.35}
.iteration-hint{margin:3px 0 0;color:var(--workspace-muted);font-size:12px;line-height:1.5;overflow-wrap:anywhere}
.iteration-tabs{display:flex;align-items:center;gap:6px;min-width:0;overflow-x:auto;border-bottom:1px solid var(--ui-border-soft);margin-block:2px 4px}
.iteration-tabs button{flex:none;min-height:36px;padding:0 12px;border:0;border-bottom:2px solid transparent;background:transparent;color:var(--ui-text-secondary);font:inherit;font-size:13px;cursor:pointer}
.iteration-tabs button:hover{color:var(--ui-text);background:var(--ui-action-neutral-hover)}
.iteration-tabs button.active{color:var(--ui-primary-strong);border-bottom-color:var(--ui-primary);font-weight:650}
.iteration-tabs button:focus-visible{outline:2px solid var(--ui-focus);outline-offset:-2px}
.iteration h4,.iteration p{margin:0;overflow-wrap:anywhere}
.iteration>p,.iteration-panel>p{font-size:12.5px;line-height:1.6;color:var(--workspace-muted)}
.iteration-warning{color:var(--el-color-warning-dark-2);font-size:12px}
.iteration-summary{display:flex;flex-wrap:wrap;gap:7px 18px;align-items:center;padding:10px 12px;border:1px solid var(--el-border-color-lighter);border-radius:8px;background:var(--workspace-surface,#fff);min-width:0}
.summary-fact{display:flex;align-items:center;gap:6px;min-width:0;font-size:12px}
.summary-fact>span:first-child{color:var(--workspace-muted);white-space:nowrap}
.summary-fact strong{font-weight:600;white-space:nowrap}
.summary-sha code{font-size:11px;overflow-wrap:anywhere}
.iteration-receipt{flex-basis:100%;padding-top:6px;border-top:1px dashed var(--el-border-color-lighter);font-size:12px;color:var(--workspace-muted);overflow-wrap:anywhere}
.iteration-actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap;min-width:0}
.iteration-actions .el-input{width:min(100%,260px)}
.iteration-actions .el-button{margin-left:0}
.iteration-decision{justify-content:flex-start}
.iteration-panel{display:grid;gap:8px;min-width:0;border:1px solid var(--el-border-color-light);padding:12px 14px;border-radius:8px}
.iteration-panel-head,.reviewed-head{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;min-width:0}
.iteration-panel-head h4,.reviewed-head h4{font-size:14px;line-height:1.35}
.iteration-count{font-size:12px;color:var(--workspace-muted);white-space:nowrap}
.iteration-panel>p{font-size:12px;line-height:1.55;color:var(--workspace-muted)}
.iteration-empty{font-size:12px;color:var(--workspace-muted)}
.candidate-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:6px;max-height:320px;overflow:auto;padding:2px;min-width:0}
.candidate-row{display:flex;align-items:flex-start;gap:8px;min-width:0;padding:6px 8px;border:1px solid var(--el-border-color-lighter);border-radius:7px;background:var(--workspace-surface,#fff)}
.candidate-row.ineligible{background:var(--el-fill-color-lighter,#fafafa)}
.candidate-media{width:56px;flex:none;border-radius:6px;overflow:hidden}
.candidate-media :deep(.media-scroll){max-height:none}
.candidate-media :deep(.media-failed){min-height:0;padding:2px;font-size:10px;text-align:center}
.candidate-body{min-width:0;display:grid;gap:2px;flex:1}
.candidate-body .el-checkbox{height:auto;margin-right:0;align-items:flex-start;min-width:0}
.candidate-body .el-checkbox :deep(.el-checkbox__label){white-space:normal;line-height:1.35;overflow-wrap:anywhere;padding-left:6px;font-size:12px}
.candidate-name,.candidate-id,.candidate-file{display:block;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:12.5px}
.candidate-name{font-weight:600}
.candidate-id{color:var(--workspace-muted);font-size:11px}
.candidate-file{font-weight:600;color:var(--workspace-ink)}
.candidate-status{font-size:11.5px;line-height:1.4;color:var(--workspace-muted)}
.candidate-status.blocked{color:var(--el-color-warning-dark-2,#b45309)}
.candidate-meta{display:flex;align-items:center;gap:6px;min-width:0;flex-wrap:wrap}
.candidate-meta code{font-size:10.5px;color:var(--workspace-muted);overflow-wrap:anywhere}
.candidate-meta .el-button{margin-left:0}
.iteration-pager{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;font-size:12px;color:var(--workspace-muted)}
.pager-buttons{display:flex;gap:6px;align-items:center;flex-wrap:wrap}
.pager-buttons .el-button{margin-left:0}
.history-list{display:grid;gap:4px;max-height:160px;overflow:auto}
.history-row{display:flex;gap:10px;align-items:center;justify-content:space-between;min-width:0;padding:4px 6px;border:1px solid var(--el-border-color-lighter);border-radius:6px;background:var(--workspace-surface,#fff);font-size:12px;cursor:pointer;text-align:left}
.history-row:hover{border-color:var(--el-color-primary-light-5)}
.history-row:disabled{cursor:default;opacity:.7}
.history-row code{font-size:11px;overflow-wrap:anywhere}
.task-verify{display:grid;gap:6px;min-width:0}
.task-verify-actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap;min-width:0}
.task-verify-actions .el-button{margin-left:0}
.iteration-panel .el-alert{min-width:0}
@media(max-width:760px){.candidate-grid{grid-template-columns:minmax(0,1fr)}.iteration-panel-head,.iteration-pager,.task-verify-actions{align-items:flex-start}.candidate-media{width:48px}}
.iteration-viewer-stage{display:grid;gap:10px;min-width:0}
.iteration-viewer-head{display:flex;align-items:baseline;justify-content:space-between;gap:10px;flex-wrap:wrap;min-width:0}
.iteration-viewer-head span{color:var(--workspace-muted);font-size:12px}
.iteration-viewer-stage :deep(.material-media.full){max-block-size:64dvh;overflow:auto}
.iteration-viewer-actions{display:flex;align-items:center;justify-content:flex-end;gap:8px;flex-wrap:wrap}
.iteration-viewer-actions span{color:var(--workspace-muted);font-size:12px}
.iteration-viewer-actions :deep(.el-button){margin:0}
</style>
