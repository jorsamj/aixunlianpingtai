<script setup lang="ts">
import {computed} from 'vue';
import {useRoute,useRouter} from 'vue-router';
import TrainingCreate from './TrainingCreate.vue';
import TrainingCreateDialog from './TrainingCreateDialog.vue';

const route=useRoute(),router=useRouter();
const projectId=String(route.params.projectId);
const algorithm=computed(()=>typeof route.query.algorithm==='string'?route.query.algorithm:'');
function selectAlgorithm(id:string){
  void router.replace({query:{...route.query,algorithm:id}});
}
function viewTask(id:string){
  void router.push({name:'training-tasks',params:{projectId},query:{task:id}});
}
function close(){
  const back=route.query.back;
  if(typeof back==='string'&&back.startsWith('/projects/')){
    const target=router.resolve(back);
    if(target.params.projectId===projectId&&target.name!=='training-create'&&target.name!=='not-found'){
      void router.push(target.fullPath);
      return;
    }
  }
  void router.push({name:'training-tasks',params:{projectId}});
}
</script>

<template>
 <TrainingCreateDialog v-if="route.query.dialog==='1'" visible :algorithm="algorithm"
   @algorithm="selectAlgorithm" @close="close" @view-task="viewTask"/>
 <TrainingCreate v-else/>
</template>
