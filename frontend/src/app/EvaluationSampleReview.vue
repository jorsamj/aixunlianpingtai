<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref} from 'vue';
import {request} from './http';
import {readWorkspaceSession,useWorkspace,workspaceActorKey} from './main';
import {browseError} from '../api/model-browse';
import EvaluationSamplePreview from './EvaluationSamplePreview.vue';

const props=defineProps<{projectId:string;algorithmId:string;versionId:string;evaluationId:string;imageId:string;imageSha:string;filename:string;previewUrl:string;sample:Record<string,unknown>;canPrevious?:boolean;canNext?:boolean;navBusy?:boolean;navError?:string}>();
const emit=defineEmits<{close:[];closed:[];navigate:[direction:-1|1]}>();
const controller=new AbortController();
onBeforeUnmount(()=>controller.abort());
const actor=useWorkspace().actorKey;
const key='evaluation-review:'+JSON.stringify([actor,props.projectId,props.algorithmId,props.versionId,props.evaluationId,props.imageId]);
const url='/api/v12/projects/'+[props.projectId,'algorithms',props.algorithmId,'versions',props.versionId,'evaluation','review'].map(encodeURIComponent).join('/');
const identity={expected_evaluation_id:props.evaluationId,image_id:props.imageId};
type Feedback={id:string;project_id:string;algorithm_id:string;version_id:string;input_sha256:string;status:string;note:string;
  source:{source_channel:string;external_source:string;external_sample_id:string};result:{review_observation?:string;frozen_test_protected?:boolean;formal_gt_changed?:boolean}};
const choices={model_error:'模型错误',gt_error:'标注疑点',model_correct:'模型结果正确',hard_sample:'困难样本',unknown:'待进一步核对'};
const observation=ref<keyof typeof choices|''>(''),note=ref(''),error=ref(''),busy=ref(false),unknown=ref(false),ready=ref(false);
const receipt=ref<Feedback|null>(null);
const baselineObservation=ref<keyof typeof choices|''>(''),baselineNote=ref('');
const dirty=computed(()=>observation.value!==baselineObservation.value||note.value!==baselineNote.value);
const serverObservation=(value:unknown):keyof typeof choices|''=>typeof value==='string'&&Object.prototype.hasOwnProperty.call(choices,value)?value as keyof typeof choices:'';
function verify(value:Feedback){
  if(!value.id||value.project_id!==props.projectId||value.algorithm_id!==props.algorithmId||value.version_id!==props.versionId
    ||value.input_sha256!==props.imageSha||value.source?.source_channel!=='evaluation'
    ||value.source.external_source!==props.evaluationId||value.source.external_sample_id!==props.imageId
    ||(value.status==='confirmed'&&(value.result?.frozen_test_protected!==true||value.result.formal_gt_changed!==false)))
    throw new Error('复核回执与冻结样本身份不一致');
  return value;
}
function remember(value:boolean){
  if(value)sessionStorage.setItem(key,'pending');
  else sessionStorage.removeItem(key);
  unknown.value=value;
}
async function read(){
  if(busy.value)return;
  const hadLocalDraft=dirty.value;
  busy.value=true;error.value='';
  try{
    unknown.value=sessionStorage.getItem(key)==='pending';
    const result=await request<{ok:boolean;feedback:Feedback|null}>(url+'?'+new URLSearchParams(identity),{signal:controller.signal});
    if(result.ok!==true)throw new Error('复核记录暂不可核验');
    if(result.feedback){
      const verified=verify(result.feedback);
      receipt.value=verified;
      const persisted=serverObservation(verified.result.review_observation);
      const terminal=verified.status==='confirmed';
      if(terminal||!hadLocalDraft){observation.value=persisted;note.value=verified.note}
      baselineObservation.value=persisted;baselineNote.value=verified.note;
      remember(false);
    }else{
      receipt.value=null;
      // An empty answer or a read failure never confirms a local draft. Leave
      // baseline, inputs and the unknown marker exactly as they were.
    }
    ready.value=true;
  }catch(cause){if(!controller.signal.aborted)error.value=browseError(cause)}
  finally{busy.value=false}
}
async function save(){
  if(busy.value||!ready.value||unknown.value||!observation.value||receipt.value?.status==='confirmed')return;
  busy.value=true;error.value='';
  let sent=false;
  try{
    if(!actor||workspaceActorKey(await readWorkspaceSession(controller.signal))!==actor)throw new Error('会话已变化，请重新打开报告');
    remember(true);sent=true;
    const value=await request<{ok:boolean;feedback:Feedback;frozen_test_protected:boolean;automatic_execution:boolean}>(url,{
      method:'POST',signal:controller.signal,body:JSON.stringify({...identity,observation:observation.value,note:note.value}),
    });
    if(!value.ok||value.frozen_test_protected!==true||value.automatic_execution!==false)throw new Error('复核保护回执不完整');
    const verified=verify(value.feedback),submitted=observation.value,persisted=serverObservation(verified.result.review_observation);
    const different=submitted!=='unknown'&&persisted!==submitted;
    receipt.value=verified;observation.value=persisted;note.value=verified.note;
    remember(false);
    baselineObservation.value=persisted;baselineNote.value=verified.note;
    if(different)error.value='服务端已有不同复核结论，以下为持久记录。';
  }catch(cause){
    const status=(cause as {httpStatus?:number})?.httpStatus;
    if(!controller.signal.aborted){if(sent&&status&&status>=400&&status<500)remember(false);error.value=browseError(cause)}
  }finally{busy.value=false}
}
function navigateBlocked(direction:-1|1){
  if(busy.value||props.navBusy||unknown.value||!(direction<0?props.canPrevious:props.canNext))return true;
  return false;
}
function requestNavigate(direction:-1|1){
  if(navigateBlocked(direction))return;
  if(dirty.value&&!window.confirm('当前复核意见或说明尚未提交，切换后本次修改会丢弃。确定切换到相邻样本？'))return;
  emit('navigate',direction);
}
function requestClose(done:()=>void){
  if(busy.value)return;
  if(dirty.value&&!window.confirm('当前复核意见或说明尚未提交，关闭后本次修改会丢弃。确定关闭复核？'))return;
  done();
}
function onKeydown(event:KeyboardEvent){
  if(event.defaultPrevented||event.isComposing||event.ctrlKey||event.metaKey||event.altKey||event.shiftKey)return;
  if(event.key!=='ArrowLeft'&&event.key!=='ArrowRight')return;
  const dialog=document.querySelector<HTMLElement>('.evaluation-review-dialog');
  if(!dialog||dialog.getClientRects().length===0)return;
  const active=document.activeElement;
  if(active instanceof HTMLElement&&active!==document.body&&!dialog.contains(active))return;
  const target=event.target instanceof HTMLElement?event.target:null;
  if(target?.closest('input,textarea,select,[contenteditable="true"],[role="textbox"],[role="combobox"],[role="spinbutton"],.el-select,.el-popper'))return;
  event.preventDefault();
  requestNavigate(event.key==='ArrowLeft'?-1:1);
}
onMounted(()=>{window.addEventListener('keydown',onKeydown);void read()});
onBeforeUnmount(()=>window.removeEventListener('keydown',onKeydown));
</script>

<template>
 <el-dialog :model-value="true" title="独立 Test 样本复核" width="min(1040px,calc(100vw - 32px))" align-center
  class="evaluation-review-dialog" :close-on-click-modal="false" :close-on-press-escape="!busy" :show-close="!busy"
  :before-close="requestClose" @close="emit('close')" @closed="emit('closed')">
  <div class="evaluation-review-layout">
   <section class="evaluation-review-preview" aria-label="当前冻结样本图片与框级诊断">
    <div class="evaluation-review-sample-head"><strong>{{filename}}</strong><span>{{imageId}}</span></div>
    <EvaluationSamplePreview :key="previewUrl" :src="previewUrl" :sample="sample" :expanded="true"/>
    <p v-if="sample.boxes_truncated||sample.gt_boxes_truncated||sample.pred_boxes_truncated">框证据已截断。</p>
    <details class="evaluation-review-raw"><summary>查看原始框级证据</summary><pre>{{ {gt:sample.gt_boxes,predictions:sample.pred_boxes} }}</pre></details>
    <p class="evaluation-review-sha">已校验内容 SHA <code>{{imageSha}}</code></p>
   </section>
   <section class="evaluation-review-form" aria-label="样本复核表单">
    <p>复核意见单独保存。冻结 Test、正式标注和训练数据保持原样。</p>
    <el-alert v-if="error" :title="error" type="error" :closable="false"/>
    <el-alert v-if="navError" :title="navError" type="warning" :closable="false"/>
    <p v-if="unknown" role="status">提交结果待核验。请读取原复核记录。</p>
    <p v-if="receipt" role="status">回执 {{receipt.id}} ·
     {{ receipt.status==='confirmed' ? choices[receipt.result.review_observation as keyof typeof choices]||'已确认' : '意见已记录，待复核' }}
    </p>
    <template v-if="ready&&!unknown&&receipt?.status!=='confirmed'">
     <el-select v-model="observation" aria-label="复核结论" placeholder="选择复核结论" :disabled="busy" style="width:100%">
      <el-option v-for="(label,value) in choices" :key="value" :label="label" :value="value"/>
     </el-select>
     <el-input v-model="note" aria-label="复核说明" type="textarea" maxlength="1000" :disabled="busy" placeholder="补充说明" style="margin-top:12px"/>
    </template>
    <p v-else-if="receipt?.note">{{receipt.note}}</p>
   </section>
  </div>
  <template #footer>
   <el-button :disabled="!canPrevious||busy||navBusy||unknown" @click="requestNavigate(-1)">上一张</el-button>
   <el-button :disabled="!canNext||busy||navBusy||unknown" @click="requestNavigate(1)">下一张</el-button>
   <el-button :loading="busy" @click="read">核对原回执</el-button>
   <el-button v-if="ready&&!unknown&&receipt?.status!=='confirmed'" type="primary" :disabled="busy||!observation" @click="save">确认提交复核</el-button>
  </template>
 </el-dialog>
</template>

<style>
.el-dialog.evaluation-review-dialog{display:flex;flex-direction:column;max-height:calc(100dvh - 32px);margin-block:16px;overflow:hidden}
.el-dialog.evaluation-review-dialog>.el-dialog__header{flex:0 0 auto}
.el-dialog.evaluation-review-dialog>.el-dialog__body{flex:1 1 auto;min-height:0;overflow:auto}
.evaluation-review-layout{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(300px,.9fr);gap:16px;align-items:start;min-width:0}
.evaluation-review-preview,.evaluation-review-form{min-width:0}
.evaluation-review-preview .image-frame img{max-width:100%;max-height:min(52dvh,420px);object-fit:contain}
.evaluation-review-preview pre{max-height:180px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere}
.evaluation-review-sample-head{display:flex;align-items:baseline;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:8px}
.evaluation-review-sample-head span{color:var(--workspace-muted,#64748b);font-size:12px;overflow-wrap:anywhere}
.evaluation-review-form{display:grid;gap:10px;min-width:0}
.evaluation-review-form p{margin:0;overflow-wrap:anywhere}
.evaluation-review-sha{color:var(--workspace-muted,#64748b);font-size:12px;overflow-wrap:anywhere}
.evaluation-review-sha code{overflow-wrap:anywhere}
@media(max-width:760px){.evaluation-review-layout{grid-template-columns:minmax(0,1fr)}.evaluation-review-preview .image-frame img{max-height:38dvh}}
</style>
