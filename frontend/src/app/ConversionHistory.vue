<script setup lang="ts">
import {computed,onBeforeUnmount} from 'vue';
import {useRoute,useRouter} from 'vue-router';
import type {BrowseContext,BrowseMemory} from '../types/model-browse';
import PilotConversionHistory from '../views/ConversionHistory.vue';
import {request} from './http';
import '../styles/theme.css';
// Native wrapper: reuse the existing read-only pilot view/owner instead of
// duplicating conversion-history reads, filters, pagination or the drawer.
const props=defineProps<{projectId:string;algorithmId:string;versionId:string;embeddedInLibrary?:boolean}>();
const route=useRoute(),router=useRouter(),controller=new AbortController();
onBeforeUnmount(()=>controller.abort());
const query=(key:string)=>typeof route.query[key]==='string'?String(route.query[key]):undefined;
const selectedJobId=computed(()=>props.embeddedInLibrary&&typeof route.query.conversion_job==='string'?route.query.conversion_job:'');
const selectedDetailTab=computed(()=>props.embeddedInLibrary&&typeof route.query.conversion_detail_tab==='string'?route.query.conversion_detail_tab:'');
const memory:BrowseMemory={selection:{algorithmId:props.algorithmId,versionId:props.versionId,
  algorithmName:query('algorithm_name'),versionName:query('version_name')}};
const context:BrowseContext={
  projectId:props.projectId,memory,signal:controller.signal,
  get:<T,>(url:string,options?:{signal?:AbortSignal})=>request<T>(url,options),
  returnToManagement:()=>void router.push({name:'algorithms',params:{projectId:props.projectId}}),
  returnToAssets:()=>void router.push({name:'algorithms',params:{projectId:props.projectId},
    query:{algorithm:props.algorithmId,version:props.versionId}}),
  openLegacy:()=>void router.push({name:'algorithms',params:{projectId:props.projectId},query:{algorithm:props.algorithmId,version:props.versionId}}),
  openConversionCreate:(selection)=>{
    if(props.embeddedInLibrary){
      void router.replace({query:{...route.query,convert_version:selection.versionId,conversion_job:undefined,conversion_detail_tab:undefined,
        ...(selection.algorithmName?{algorithm_name:selection.algorithmName}:{}),
        ...(selection.versionName?{version_name:selection.versionName}:{})}});
      return;
    }
    void router.push({name:'conversion-create-native',params:{projectId:props.projectId},
      query:{algorithm:selection.algorithmId,version:selection.versionId,
        ...(selection.algorithmName?{algorithm_name:selection.algorithmName}:{}),
        ...(selection.versionName?{version_name:selection.versionName}:{})}});
  },
  openConversionDetail:(jobId,options)=>{
    if(props.embeddedInLibrary){
      void router.replace({query:{...route.query,conversion_job:jobId,conversion_detail_tab:undefined}});
      return;
    }
    void router.push({name:'conversion-detail-native',params:{projectId:props.projectId,jobId},
      query:{algorithm:props.algorithmId,version:props.versionId,
        ...(options?.qualityOpen?{conversion_quality_open:'1'}:{}),
        ...(query('algorithm_name')?{algorithm_name:String(query('algorithm_name'))}:{}),
      ...(query('version_name')?{version_name:String(query('version_name'))}:{})}});
  },
  openConversionLog:(jobId)=>{
    if(props.embeddedInLibrary){
      void router.replace({query:{...route.query,conversion_job:jobId,conversion_detail_tab:'logs'}});
      return;
    }
    void router.push({name:'conversion-detail-native',params:{projectId:props.projectId,jobId},
      query:{algorithm:props.algorithmId,version:props.versionId,conversion_detail_tab:'logs',
        ...(query('algorithm_name')?{algorithm_name:String(query('algorithm_name'))}:{}),
        ...(query('version_name')?{version_name:String(query('version_name'))}:{})}});
  },
  closeConversionDetail:props.embeddedInLibrary?()=>{
    void router.replace({query:{...route.query,conversion_job:undefined,conversion_detail_tab:undefined}});
  }:undefined,
  setConversionDetailTab:props.embeddedInLibrary?(tab:string)=>{
    void router.replace({query:{...route.query,...(tab==='result'?{conversion_detail_tab:undefined}:{conversion_detail_tab:tab})}});
  }:undefined,
  openHistory:(selection)=>void router.push({name:'version-conversions',params:{projectId:props.projectId,
    algorithmId:selection.algorithmId,versionId:selection.versionId},
    query:{algorithm_name:selection.algorithmName,version_name:selection.versionName}}),
};
</script>
<template><PilotConversionHistory :context="context" shell-heading :inline-detail="!!props.embeddedInLibrary"
  :selected-job-id="selectedJobId" :selected-detail-tab="selectedDetailTab"/></template>
