<script setup lang="ts">
import {onBeforeUnmount,reactive,ref} from 'vue';
import {useRouter} from 'vue-router';
import ModelDelivery from '../views/ModelDelivery.vue';
import {request} from './http';
import {legacyUrl} from './navigation';
import {deliveryPresentationSnapshot} from '../../../static/modules/external-algorithm-publish.js';
import type {ModelDeliveryContext,ModelDeliverySnapshot} from '../types/model-delivery';

const props=defineProps<{projectId:string;algorithmId:string;versionId:string}>();
const router=useRouter(),controller=new AbortController();
const listeners=new Set<(snapshot:ModelDeliverySnapshot)=>void>();
const state=reactive<Record<string,unknown>>({projectId:props.projectId,algorithmId:props.algorithmId,versionId:props.versionId,status:null,platformMode:'local',busy:'',error:'',message:'',uncertain:false,awaitingReadback:false,algorithmName:'',versionName:''});
const loaded=ref(false);
const journalKey=`native-model-delivery:v1:${props.projectId}:${props.algorithmId}:${props.versionId}`;
function readJournal(){try{return localStorage.getItem(journalKey)!==null}catch{return false}}
function saveJournal(){const raw=JSON.stringify({projectId:props.projectId,algorithmId:props.algorithmId,versionId:props.versionId,state:'UNKNOWN'});localStorage.setItem(journalKey,raw);if(localStorage.getItem(journalKey)!==raw)throw new Error('交付恢复记录未保存，本次未提交')}
function clearJournal(){localStorage.removeItem(journalKey);if(localStorage.getItem(journalKey)!==null)throw new Error('交付结果已核验，恢复记录尚未清除')}
state.uncertain=readJournal();
function publishSnapshot(){return deliveryPresentationSnapshot(state)}
function notify(){const value=publishSnapshot();for(const listener of listeners)listener(value)}
const endpoint=`/api/v64/external-publish/projects/${encodeURIComponent(props.projectId)}/algorithms/${encodeURIComponent(props.algorithmId)}/versions/${encodeURIComponent(props.versionId)}`;
async function load(){
  if(controller.signal.aborted)return;
  state.busy='checking';state.error='';notify();
  try{
    const status=await request<Record<string,unknown>>(endpoint,{signal:controller.signal});
    if(controller.signal.aborted)return;
    state.status=status;loaded.value=true;
    if(state.uncertain&&(status.publication as Record<string,unknown>|undefined)?.status==='PUBLISHED'&&status.requires_sync===false){clearJournal();state.uncertain=false}
    else if(state.awaitingReadback&&status.requires_sync===false){clearJournal();state.awaitingReadback=false;state.message='交付状态已由原发布接口确认'}
  }catch(cause){if(!controller.signal.aborted)state.error=cause instanceof Error?cause.message:'读取交付状态失败'}
  finally{if(!controller.signal.aborted){state.busy='';notify()}}
}
async function publish(){
  if(state.uncertain||state.busy||state.awaitingReadback)return;
  if(!window.confirm('确认按当前交付范围提交同步？提交结果未知时不会自动重试，必须先核验原发布状态。'))return;
  try{saveJournal()}catch(cause){state.error=cause instanceof Error?cause.message:'交付恢复记录不可用';state.uncertain=true;notify();return}
  state.busy='publishing';state.error='';state.awaitingReadback=true;notify();
  try{
    await request(`${endpoint}/publish`,{method:'POST',signal:controller.signal});
    state.message='交付请求已返回；最终状态以原发布接口读回为准。';
  }catch(cause){
    state.error=cause instanceof Error?cause.message:'交付请求结果未知；请先核验原发布状态，不会自动重试';
    state.uncertain=true;
  }finally{
    state.busy='';state.awaitingReadback=false;notify();
    await load();
  }
}
const bridge:ModelDeliveryContext={
  signal:controller.signal,
  snapshot:publishSnapshot,
  subscribe(listener){listeners.add(listener);listener(publishSnapshot());return()=>{listeners.delete(listener)}},
  actions:{
    refresh:load,
    publish,
    close:()=>router.push({name:'algorithms',params:{projectId:props.projectId}}),
    legacy:()=>{location.assign(legacyUrl(props.projectId,'算法列表',props.algorithmId,props.versionId,'delivery'))},
    configure:()=>{location.assign(legacyUrl(props.projectId,'平台对接'))},
    storage:()=>{location.assign(legacyUrl(props.projectId,'存储配置'))},
  },
};
void load();
onBeforeUnmount(()=>controller.abort());
</script>
<template><el-skeleton v-if="!loaded&&!state.error" :rows="6" animated/><el-alert v-else-if="!loaded" :title="String(state.error)" type="error" :closable="false"/><ModelDelivery v-else :context="bridge"/></template>
