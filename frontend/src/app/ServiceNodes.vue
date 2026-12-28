<script setup lang="ts">
import {onBeforeUnmount} from 'vue';
import {useRouter} from 'vue-router';
import type {PreviewContext} from '../types/catalog';
import PilotServiceNodes from '../views/ServiceNodesOverview.vue';
import {request} from './http';
import '../styles/theme.css';
// Native entry for the shared node overview and its existing management actions.
const props=defineProps<{projectId:string}>();
const router=useRouter(),controller=new AbortController();
onBeforeUnmount(()=>controller.abort());
const context:PreviewContext={
  signal:controller.signal,
  projectId:props.projectId,
  get:<T,>(url:string,options?:{signal?:AbortSignal})=>request<T>(url,options),
  post:<T,>(url:string,body:unknown)=>request<T>(url,{method:'POST',body:JSON.stringify(body),signal:controller.signal}),
  delete:<T,>(url:string)=>request<T>(url,{method:'DELETE',signal:controller.signal}),
  patch:<T,>(url:string,body:unknown)=>request<T>(url,{method:'PATCH',body:JSON.stringify(body),signal:controller.signal}),
  returnToManagement:()=>void router.push({name:'service-nodes-native',params:{projectId:props.projectId}}),
};
</script>
<template><PilotServiceNodes :context="context" shell-heading/></template>
