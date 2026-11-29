<script setup lang="ts">
import {onBeforeUnmount,onMounted,ref} from 'vue';
import {useRouter} from 'vue-router';
import PageHeader from '../components/PageHeader.vue';
import {request} from './http';
const props=defineProps<{projectId:string}>();
const router=useRouter(),controller=new AbortController();
const items=ref<Record<string,unknown>[]>([]),next=ref(''),busy=ref(false),error=ref(''),notice=ref('');
const id=(row:Record<string,unknown>)=>String(row.task_id||row.id||'');
const status=(row:Record<string,unknown>)=>String(row.status||'UNKNOWN');
async function load(cursor=''){
  if(busy.value)return;busy.value=true;error.value='';
  try{const value=await request<{ok:boolean;project_id:string;items:Record<string,unknown>[];next_cursor?:string}>(`/api/v61/projects/${encodeURIComponent(props.projectId)}/deployment-tests?limit=50${cursor?`&cursor=${encodeURIComponent(cursor)}`:''}`,{signal:controller.signal});if(!value.ok||value.project_id!==props.projectId)throw new Error('场景实测响应身份不一致');items.value=value.items||[];next.value=value.next_cursor||'';}
  catch(e){if(!controller.signal.aborted)error.value=e instanceof Error?e.message:'读取失败'}
  finally{busy.value=false}
}
async function act(row:Record<string,unknown>,kind:'retry'|'cancel'|'feedback-evidence'){
  const task=id(row);if(!task||busy.value)return;busy.value=true;notice.value='';error.value='';
  try{const value=await request<Record<string,unknown>>(`/api/v61/projects/${encodeURIComponent(props.projectId)}/deployment-tests/${encodeURIComponent(task)}/${kind}`,{method:'POST',signal:controller.signal});notice.value=kind==='retry'?`已提交重试：${task}`:kind==='cancel'?`已请求取消：${task}`:`已生成抽检反馈证据：${String(value.prediction_id||'已受理')}`;await load();}
  catch(e){if(!controller.signal.aborted)error.value=e instanceof Error?e.message:'操作失败'}
  finally{busy.value=false}
}
function back(){router.push({name:'quality-centre',params:{projectId:props.projectId}})}
onMounted(()=>void load());onBeforeUnmount(()=>controller.abort());
</script>
<template><main class="scenario-validation"><PageHeader title="场景实测" eyebrow="质量中心 / 场景实测" description="读取既有部署检测任务、结果与反馈入口；本页不启动 GPU，也不修改生产场景。" badge="原生任务视图" @back="back"/>
<div class="scenario-actions"><el-button :loading="busy" @click="load()">刷新</el-button><router-link :to="{name:'quality-centre',params:{projectId}}">返回质量中心</router-link></div>
<el-alert v-if="error" :title="error" type="error" :closable="false"/><p v-if="notice" role="status">{{notice}}</p>
<el-table v-loading="busy" :data="items" row-key="task_id" empty-text="暂无可读取的场景检测任务"><el-table-column prop="task_id" label="任务 ID" min-width="220"/><el-table-column label="状态" min-width="110"><template #default="{row}">{{status(row)}}</template></el-table-column><el-table-column label="模型" min-width="150"><template #default="{row}">{{row.model_name||row.model_label||'未提供'}}</template></el-table-column><el-table-column label="结果" min-width="170"><template #default="{row}">{{row.status==='SUCCEEDED'?(row.result_summary||'检测完成'):'未提供'}}</template></el-table-column><el-table-column label="操作" min-width="260"><template #default="{row}"><el-button link :disabled="busy" @click="act(row,'retry')">重试</el-button><el-button link :disabled="busy||!['QUEUED','RUNNING'].includes(status(row))" @click="act(row,'cancel')">取消</el-button><el-button link :disabled="busy||!['SUCCEEDED','PARTIAL_SUCCESS'].includes(status(row))" @click="act(row,'feedback-evidence')">生成反馈证据</el-button></template></el-table-column></el-table>
<footer><el-button :disabled="!next||busy" @click="load(next)">下一页</el-button></footer>
</main></template>
