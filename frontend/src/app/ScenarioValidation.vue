<script setup lang="ts">
import {onBeforeUnmount,onMounted,ref} from 'vue';
import {useRouter} from 'vue-router';
import PageHeader from '../components/PageHeader.vue';
import {request} from './http';
const props=defineProps<{projectId:string}>();
const router=useRouter(),controller=new AbortController();
const items=ref<Record<string,unknown>[]>([]),next=ref(''),busy=ref(false),error=ref(''),notice=ref('');
const detail=ref<Record<string,unknown>|null>(null),detailId=ref(''),detailBusy=ref(false),detailError=ref('');
const createOpen=ref(false),algorithms=ref<Record<string,unknown>[]>([]),algorithmId=ref(''),versions=ref<Record<string,unknown>[]>([]),versionId=ref(''),modelLabel=ref(''),conf=ref(0.25),inspectImage=ref<File|null>(null),createBusy=ref(false);
const id=(row:Record<string,unknown>)=>String(row.task_id||row.id||'');
const status=(row:Record<string,unknown>)=>String(row.status||'UNKNOWN');
async function load(cursor=''){
  if(busy.value)return;busy.value=true;error.value='';
  try{const value=await request<{ok:boolean;project_id:string;items:Record<string,unknown>[];next_cursor?:string}>(`/api/v61/projects/${encodeURIComponent(props.projectId)}/deployment-tests?limit=50${cursor?`&cursor=${encodeURIComponent(cursor)}`:''}`,{signal:controller.signal});if(!value.ok||value.project_id!==props.projectId)throw new Error('场景实测响应身份不一致');items.value=value.items||[];next.value=value.next_cursor||'';}
  catch(e){if(!controller.signal.aborted)error.value=e instanceof Error?e.message:'读取失败'}
  finally{busy.value=false}
}
async function loadAlgorithms(){
  try{const value=await request<{items?:Record<string,unknown>[]}>(`/api/v12/projects/${encodeURIComponent(props.projectId)}/algorithms?asset_view=true&page=1&page_size=100`,{signal:controller.signal});algorithms.value=value.items||[];}
  catch(e){if(!controller.signal.aborted)error.value=`读取算法失败：${e instanceof Error?e.message:'未知错误'}`}
}
async function loadVersions(){
  versions.value=[];versionId.value='';
  if(!algorithmId.value)return;
  try{const value=await request<{items?:Record<string,unknown>[]}>(`/api/v12/projects/${encodeURIComponent(props.projectId)}/algorithms/${encodeURIComponent(algorithmId.value)}?asset_view=true&page=1&page_size=100`,{signal:controller.signal});versions.value=(value.items||[]).filter(row=>String(row.training_status||'').toLowerCase()==='done'||row.artifact_verified===true);
    const current=versions.value.find(row=>String(row.id)===String((algorithms.value.find(a=>String(a.id)===algorithmId.value)||{}).current_version_id));
    versionId.value=String((current||versions.value[0]||{}).id||'');
    modelLabel.value=String((current||versions.value[0]||{}).version_name||'场景实测');
  }catch(e){if(!controller.signal.aborted)error.value=`读取模型版本失败：${e instanceof Error?e.message:'未知错误'}`}
}
async function act(row:Record<string,unknown>,kind:'retry'|'cancel'|'feedback-evidence'){
  const task=id(row);if(!task||busy.value)return;busy.value=true;notice.value='';error.value='';
  const root=kind==='feedback-evidence'?`/api/v64/projects/${encodeURIComponent(props.projectId)}/deployment-tests/${encodeURIComponent(task)}/feedback-evidence`:`/api/v61/projects/${encodeURIComponent(props.projectId)}/deployment-tests/${encodeURIComponent(task)}/${kind}`;
  try{const value=await request<Record<string,unknown>>(root,{method:'POST',signal:controller.signal});notice.value=kind==='retry'?`已提交重试：${task}`:kind==='cancel'?`已请求取消：${task}`:`已生成抽检反馈证据：${String(value.prediction_id||'已受理')}`;busy.value=false;await load();}
  catch(e){if(!controller.signal.aborted)error.value=e instanceof Error?e.message:'操作失败'}
  finally{busy.value=false}
}
function chooseInspectImage(event:Event){const input=event.target as HTMLInputElement;inspectImage.value=input.files?.[0]||null;}
async function openDetail(row:Record<string,unknown>){
  const task=id(row);if(!task)return;detailId.value=task;detail.value=null;detailError.value='';detailBusy.value=true;
  try{const value=await request<Record<string,unknown>>(`/api/v61/projects/${encodeURIComponent(props.projectId)}/deployment-tests/${encodeURIComponent(task)}`,{signal:controller.signal});if(String(value.task_id||value.id||'')!==task)throw new Error('场景任务详情身份不一致');detail.value=value;}
  catch(e){if(!controller.signal.aborted)detailError.value=e instanceof Error?e.message:'读取详情失败'}
  finally{detailBusy.value=false}
}
function closeDetail(){detail.value=null;detailId.value='';detailError.value='';}
function resultFacts(value:Record<string,unknown>|null){const result=value?.result;return result&&typeof result==='object'&&!Array.isArray(result)?Object.entries(result as Record<string,unknown>):[];}
async function createTest(){
  if(createBusy.value||!inspectImage.value||!algorithmId.value||!versionId.value)return;
  createBusy.value=true;error.value='';notice.value='';
  const creationId=crypto.randomUUID(),body=new FormData();
  body.append('creation_id',creationId);
  body.append('file',inspectImage.value);body.append('model_scope','scenario');body.append('model_source','algorithm_version');
  body.append('algorithm_id',algorithmId.value);body.append('version_id',versionId.value);body.append('model_name',modelLabel.value||'场景实测');
  body.append('model_label',modelLabel.value||'场景实测');body.append('inference_framework','ultralytics');body.append('conf',String(conf.value));
  try{const value=await request<Record<string,unknown>>(`/api/v61/projects/${encodeURIComponent(props.projectId)}/deployment-tests`,{method:'POST',body,signal:controller.signal});notice.value=`场景检测已受理：${String(value.task_id||value.id||'请刷新列表核对')}`;createOpen.value=false;inspectImage.value=null;await load();}
  catch(e){if(!controller.signal.aborted){const cause=e instanceof Error?e.message:'创建场景检测失败';try{const creation=await request<Record<string,unknown>>(`/api/v61/projects/${encodeURIComponent(props.projectId)}/deployment-test-creations/${encodeURIComponent(creationId)}`,{signal:controller.signal});notice.value=`创建结果未知，已读取原创建身份：${JSON.stringify(creation)}`;}catch{error.value=cause}}}
  finally{createBusy.value=false}
}
function back(){router.push({name:'quality-centre',params:{projectId:props.projectId}})}
onMounted(()=>{void load();void loadAlgorithms();});onBeforeUnmount(()=>controller.abort());
</script>
<template><main class="scenario-validation"><PageHeader title="场景实测" eyebrow="质量中心 / 场景实测" description="选择正式算法版本与待检测图片，读取既有部署检测任务、结果与反馈入口；本页不启动 GPU。" badge="原生任务视图" @back="back"/>
<div class="scenario-actions"><el-button type="primary" plain :disabled="busy" @click="createOpen=!createOpen">新建场景检测</el-button><el-button :loading="busy" @click="load()">刷新</el-button><router-link :to="{name:'quality-centre',params:{projectId}}">返回质量中心</router-link></div>
<div v-if="createOpen" class="scenario-create" role="group" aria-label="新建场景检测"><p>使用既有部署检测合同；提交后由原任务队列执行，本页不直接启动 GPU。</p><label>算法<el-select v-model="algorithmId" aria-label="算法" placeholder="选择算法" @change="loadVersions"><el-option v-for="row in algorithms" :key="String(row.id)" :label="String(row.name||row.id)" :value="String(row.id)"/></el-select></label><label>模型版本<el-select v-model="versionId" aria-label="模型版本" placeholder="选择已成功训练版本" :disabled="!versions.length"><el-option v-for="row in versions" :key="String(row.id)" :label="String(row.version_name||row.id)" :value="String(row.id)"/></el-select></label><label>模型标签<el-input v-model="modelLabel" aria-label="模型标签"/></label><label>待检测图片<input type="file" accept="image/*" aria-label="待检测图片" @change="chooseInspectImage"/></label><label>置信度<el-input-number v-model="conf" :min="0.01" :max="1" :step="0.01" aria-label="置信度"/></label><p v-if="algorithmId&&!versions.length">当前算法没有已成功训练且已核验的版本，不能进入场景实测。</p><el-button type="primary" :loading="createBusy" :disabled="!inspectImage||!algorithmId||!versionId" @click="createTest">提交检测任务</el-button></div>
<el-alert v-if="error" :title="error" type="error" :closable="false"/><p v-if="notice" role="status">{{notice}}</p>
<el-table v-loading="busy" :data="items" row-key="task_id" empty-text="暂无可读取的场景检测任务"><el-table-column prop="task_id" label="任务 ID" min-width="220"/><el-table-column label="状态" min-width="110"><template #default="{row}">{{status(row)}}</template></el-table-column><el-table-column label="模型" min-width="150"><template #default="{row}">{{row.model_name||row.model_label||'未提供'}}</template></el-table-column><el-table-column label="结果" min-width="170"><template #default="{row}">{{row.status==='SUCCEEDED'?(row.result_summary||'检测完成'):'未提供'}}</template></el-table-column><el-table-column label="操作" min-width="320"><template #default="{row}"><el-button link @click="openDetail(row)">详情</el-button><el-button link :disabled="busy" @click="act(row,'retry')">重试</el-button><el-button link :disabled="busy||!['QUEUED','RUNNING'].includes(status(row))" @click="act(row,'cancel')">取消</el-button><el-button link :disabled="busy||!['SUCCEEDED','PARTIAL_SUCCESS'].includes(status(row))" @click="act(row,'feedback-evidence')">生成反馈证据</el-button></template></el-table-column></el-table>
<el-drawer :model-value="!!detailId" title="场景检测详情" size="min(640px,100vw)" @close="closeDetail"><el-skeleton v-if="detailBusy" :rows="6" animated/><el-alert v-else-if="detailError" :title="detailError" type="error" :closable="false"/><template v-else-if="detail"><ReadOnlyFacts :fields="[['任务 ID',detail.task_id],['状态',detail.status],['阶段',detail.phase],['进度',detail.progress_percent],['模型',detail.model_name||detail.model_label],['失败原因',detail.error]]"/><p v-if="detail.input_image_url"><a :href="String(detail.input_image_url)" target="_blank" rel="noopener">查看待检测原图</a></p><h3>检测结果</h3><ReadOnlyFacts :fields="resultFacts(detail)"/><details v-if="detail.result"><summary>查看原始结果</summary><pre>{{detail.result}}</pre></details><p v-else>服务端尚未返回检测结果。</p></template></el-drawer><footer><el-button :disabled="!next||busy" @click="load(next)">下一页</el-button></footer>
</main></template>
