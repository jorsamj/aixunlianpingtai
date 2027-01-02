<script setup lang="ts">
import {computed} from 'vue';
import {useRoute} from 'vue-router';
import ConversionDetailPanel from './ConversionDetailPanel.vue';
const props=defineProps<{projectId:string;jobId:string}>();
const route=useRoute();
const initialTab=computed(()=>{
  const tab=typeof route.query.conversion_detail_tab==='string'?route.query.conversion_detail_tab:'';
  return tab==='logs'?'logs':tab==='quality'?'quality':'result';
});
const qualityRequest=computed(()=>route.query.conversion_quality_open==='1'?1:0);
</script>
<template>
<section class="conversion-detail-page">
  <ConversionDetailPanel :project-id="props.projectId" :job-id="props.jobId" :initial-tab="initialTab" :quality-request="qualityRequest"/>
</section>
</template>
<style scoped>
.conversion-detail-page{padding:0;min-width:0}
</style>
