<script setup lang="ts">
import {nextTick,onBeforeUnmount,onMounted,ref} from 'vue';

// Primary-page actions belong to the application title row. The empty fallback
// keeps this component harmless in standalone previews that do not have a shell.
const host=ref<HTMLElement|null>(null);
let frame=0;
function resolve(){host.value=document.getElementById('workspace-page-actions');if(!host.value)frame=requestAnimationFrame(resolve)}
onMounted(()=>{resolve();if(!host.value&&typeof requestAnimationFrame==='function')void nextTick(resolve)});
onBeforeUnmount(()=>{if(frame&&typeof cancelAnimationFrame==='function')cancelAnimationFrame(frame)});
</script>
<template>
  <Teleport v-if="host" :to="host"><slot/></Teleport>
</template>
