<script setup lang="ts">
import {onBeforeUnmount,reactive,ref} from 'vue';
import {useRoute,useRouter} from 'vue-router';
import ModelDelivery from '../views/ModelDelivery.vue';
import {request} from './http';
import {deliveryPresentationSnapshot} from '../../../static/modules/external-algorithm-publish.js';
import type {ModelDeliveryContext,ModelDeliverySnapshot} from '../types/model-delivery';

const props=defineProps<{projectId:string;algorithmId:string;versionId:string;canRollback?:boolean;dialogMode?:boolean}>();
const emit=defineEmits<{rollback:[];close:[]}>();
const route=useRoute(),router=useRouter(),controller=new AbortController();
const listeners=new Set<(snapshot:ModelDeliverySnapshot)=>void>();
const state=reactive<Record<string,unknown>>({journal:undefined,projectId:props.projectId,algorithmId:props.algorithmId,versionId:props.versionId,status:null,platformMode:'local',busy:'',error:'',message:'',uncertain:false,awaitingReadback:false,algorithmName:'',versionName:''});
const loaded=ref(false),confirmation=ref(false);
let confirmedStatus:unknown;
const journalKey=`native-model-delivery:v1:${props.projectId}:${props.algorithmId}:${props.versionId}`;
function readJournal(){
  let raw:string|null
  try{raw=localStorage.getItem(journalKey)}catch{state.uncertain=true;state.error='交付恢复记录不可读；已阻止发布，请核对原发布状态';return 'UNREADABLE'}
  if(raw===null){state.uncertain=false;return 'ABSENT'}
  try{
    const value=JSON.parse(raw)
    if(!value||value.projectId!==props.projectId||value.algorithmId!==props.algorithmId||value.versionId!==props.versionId||value.state!=='UNKNOWN'||typeof value.requestId!=='string'||!value.requestId)throw new Error('invalid journal')
    state.journal=value;state.uncertain=true;return 'PRESENT'
  }catch{state.uncertain=true;state.error='交付恢复记录损坏；已阻止发布，请核对原发布状态';return 'INVALID'}
}
function saveJournal(){const before=state.status as Record<string,unknown>|null;const publication=(before?.publication as Record<string,unknown>|undefined)||{};const requestId=globalThis.crypto?.randomUUID?.()||`req-${Date.now()}-${Math.random().toString(16).slice(2)}`;const record={projectId:props.projectId,algorithmId:props.algorithmId,versionId:props.versionId,state:'UNKNOWN',requestId,beforeAttempts:Number(publication.attempts||0),beforeStatus:String(publication.status||''),beforeRequiresSync:before?.requires_sync!==false,createdAt:new Date().toISOString()};const raw=JSON.stringify(record);localStorage.setItem(journalKey,raw);if(localStorage.getItem(journalKey)!==raw)throw new Error('交付恢复记录未保存，本次未提交');state.journal=record}
function clearJournal(){localStorage.removeItem(journalKey);if(localStorage.getItem(journalKey)!==null)throw new Error('交付结果已核验，恢复记录尚未清除')}
state.journal=undefined;
readJournal();
function publishSnapshot(){return deliveryPresentationSnapshot(state)}
function notify(){const value=publishSnapshot();for(const listener of listeners)listener(value)}
const endpoint=`/api/v64/external-publish/projects/${encodeURIComponent(props.projectId)}/algorithms/${encodeURIComponent(props.algorithmId)}/versions/${encodeURIComponent(props.versionId)}`;
async function load(){
  if(controller.signal.aborted)return;
  state.busy='checking';if(!state.uncertain)state.error='';notify();
  try{
    const status=await request<Record<string,unknown>>(endpoint,{signal:controller.signal});
    if(controller.signal.aborted)return;
    state.status=status;loaded.value=true;
    const journal=state.journal as Record<string,unknown>|undefined;const publication=(status.publication as Record<string,unknown>|undefined)||{};const operationMatches=!!journal?.requestId&&String(publication.last_operation_id||'')===String(journal.requestId);
    if(state.uncertain&&status.requires_sync===false&&operationMatches){clearJournal();state.uncertain=false;state.journal=undefined}
    else if(state.awaitingReadback&&status.requires_sync===false){clearJournal();state.awaitingReadback=false;state.message='交付状态已由原发布接口确认'}
  }catch(cause){if(!controller.signal.aborted)state.error=cause instanceof Error?cause.message:'读取交付状态失败'}
  finally{if(!controller.signal.aborted){state.busy='';notify()}}
}
function canRequestPublish(){
  return !controller.signal.aborted&&!state.uncertain&&!state.busy&&!state.awaitingReadback&&publishSnapshot().canPublish===true;
}
function openConfirmation(){
  if(!canRequestPublish())return;
  confirmedStatus=state.status;
  confirmation.value=true;
}
async function publish(){
  if(!confirmation.value)return;
  confirmation.value=false;
  if(!canRequestPublish()||confirmedStatus!==state.status)return;
  try{saveJournal()}catch(cause){state.error=cause instanceof Error?cause.message:'交付恢复记录不可用';state.uncertain=true;notify();return}
  state.busy='publishing';state.error='';state.awaitingReadback=true;notify();
  try{
    const requestId=String((state.journal as Record<string,unknown>|undefined)?.requestId||'');
    await request(`${endpoint}/publish`,{method:'POST',signal:controller.signal,body:JSON.stringify({request_id:requestId})});
    state.message='交付请求已返回；最终状态以原发布接口读回为准。';
  }catch(cause){
    state.error=cause instanceof Error?cause.message:'交付请求结果未知；请先核验原发布状态，不会自动重试';
    state.uncertain=true;
  }finally{
    state.busy='';notify();
    await load();
  }
}
async function remoteCheck(){
  if(controller.signal.aborted||state.busy||state.uncertain||state.awaitingReadback)return;
  state.busy='checking';state.error='';
  let message='',error='';
  try{
    const result=await request<{ok:boolean;checked?:boolean;reason?:string;error?:string;message?:string}>(
      `${endpoint}/remote-check`,{method:'POST',signal:controller.signal});
    if(controller.signal.aborted)return;
    if(result.ok!==true||(result.checked===false&&result.reason!=='not_published')){
      error=result.error||result.message||'新畅联远端状态未核实；当前不视为通过。';
    }else{
      message=result.reason==='not_published'
        ?(result.message||'该版本尚未发布到新畅联，没有可核对的远端对象。')
        :'已核对新畅联远端版本与权重状态；差异以当前交付状态为准。';
    }
  }catch(cause){
    if(!controller.signal.aborted)error=cause instanceof Error?cause.message:'核对远端状态失败；当前状态保持未核实。';
  }finally{
    if(!controller.signal.aborted){
      state.busy='';notify();
      await load();
      if(error)state.error=error;
      if(message)state.message=message;
      notify();
    }
  }
}
const bridge:ModelDeliveryContext={
  signal:controller.signal,
  snapshot:publishSnapshot,
  subscribe(listener){listeners.add(listener);listener(publishSnapshot());return()=>{listeners.delete(listener)}},
  actions:{
    refresh:load,
    publish:openConfirmation,
    remoteCheck,
    ...(props.canRollback?{rollback:()=>emit('rollback')}:{}),
    ...(props.dialogMode?{close:()=>emit('close')}:{}),
    configure:()=>{void router.push({name:'platform-integration',params:{projectId:props.projectId},query:{back:route.fullPath}})},
    storage:()=>{void router.push({name:'storage-management',params:{projectId:props.projectId},query:{back:route.fullPath}})},
  },
};
void load();
onBeforeUnmount(()=>controller.abort());
</script>
<template>
  <el-skeleton v-if="!loaded&&!state.error" :rows="6" animated/>
  <el-alert v-else-if="!loaded" :title="String(state.error)" type="error" :closable="false"/>
  <ModelDelivery v-else :context="bridge"/>
  <el-dialog align-center v-model="confirmation" title="确认版本交付" width="min(500px, calc(100vw - 32px))" append-to-body :close-on-click-modal="false">
    <p>项目 {{ projectId }} · 算法 {{ algorithmId }} · 版本 {{ versionId }}</p>
    <el-alert title="将按当前版本的交付范围同步到新畅联。提交结果待核验时，需先查询交付状态。" type="info" :closable="false" />
    <template #footer>
      <el-button @click="confirmation=false">取消</el-button>
      <el-button type="primary" @click="publish">确认提交</el-button>
    </template>
  </el-dialog>
</template>
