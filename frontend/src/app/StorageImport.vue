<template>
  <el-dialog align-center :model-value="modelValue" title="从存储导入素材" width="min(760px,96vw)"
   :close-on-click-modal="false" @update:model-value="close" @closed="reset">
    <div class="storage-import">
      <p class="si-hint">扫描存储源中的图片并建立素材索引；具有外部标注（YOLO）时先核对类别映射。扫描与入库由既有导入 Worker 执行，不绕过安全校验。</p>
      <el-alert v-if="error" :title="error" type="error" :closable="false"/>
      <el-alert v-if="notice" :title="notice" type="success" :closable="false"/>
      <el-alert v-if="recoveryWarning" :title="recoveryWarning" type="warning" :closable="false"/>
      <p v-if="recoveryId" class="si-hint si-recovery-identity">原导入任务 <code>{{ recoveryId }}</code> · {{ task ? statusLabel : recoveryChecking ? '正在核验' : error ? '无法核验' : '尚未核验' }}</p>
      <section class="si-form">
        <label>存储源
          <el-select v-model="sourceId" filterable placeholder="选择已启用的存储源" :disabled="running">
            <el-option v-for="row in enabledSources" :key="row.id" :label="`${row.name}（${row.type}）`" :value="row.id"/>
          </el-select>
        </label>
        <label>目录前缀<el-input v-model="prefix" placeholder="例如 datasets/fire（留空为根目录）" :disabled="running"/></label>
        <label class="si-inline">递归扫描<el-switch v-model="recursive" :disabled="running"/></label>
        <label>素材格式
          <el-select v-model="format" :disabled="running">
            <el-option label="自动识别" value="auto"/>
            <el-option label="仅图片" value="images"/>
            <el-option label="YOLO 标注" value="yolo"/>
          </el-select>
        </label>
        <label v-if="format==='yolo'">dataset.yaml（相对路径，可选）<el-input v-model="datasetYaml" placeholder="例如 data.yaml" :disabled="running"/></label>
      </section>
      <div class="si-actions">
        <el-button :disabled="running || recoveryBlocked || !sourceId" type="primary" @click="startScan">开始扫描</el-button>
        <el-button v-if="canConfirm" type="primary" :disabled="confirming || (hasQuality && !acceptQuality) || !mappingReady" @click="confirmImport">确认建立索引</el-button>
        <el-button v-if="recoveryId && !recoveryChecking" :disabled="running" @click="retryRecovery">再次查询原任务</el-button>
        <span v-if="running" class="si-running">正在处理，请稍候…</span>
      </div>
      <p v-if="recoveryBlocked" class="si-hint">原导入任务尚未结束或状态尚待核验；请先核对原任务，状态核实为终态后再开始新的导入。</p>
      <section v-if="task" class="si-task" aria-label="导入任务状态">
        <dl class="si-facts">
          <div><dt>状态</dt><dd>{{ statusLabel }}</dd></div>
          <div><dt>阶段</dt><dd :title="task.stage || undefined">{{ stageLabel }}</dd></div>
          <div><dt>进度</dt><dd>{{ progressLabel }}</dd></div>
          <div><dt>已扫描</dt><dd>{{ count('scanned_files', 'scanned') }}</dd></div>
          <div><dt>可导入</dt><dd>{{ count('importable_images', 'importable') }}</dd></div>
          <div><dt>重复/跳过</dt><dd>{{ count('duplicates', 'duplicates') }}</dd></div>
        </dl>
        <p v-if="task.error" class="si-error">{{ task.error }}</p>
        <el-alert v-if="confirmationUnknown" title="确认结果尚未确认；请只读核验原导入任务，不能重复提交确认。" type="warning" :closable="false" role="alert">
          <el-button size="small" :loading="recoveryChecking" @click="retryRecovery">核验原确认任务</el-button>
        </el-alert>
        <p v-if="task && taskDatasetYaml" class="si-hint si-dataset-resolved">任务实际解析的 dataset_yaml：<code>{{ taskDatasetYaml }}</code><template v-if="savedScopeForTask && normalizeDatasetYaml(savedScopeForTask.datasetYaml) && normalizeDatasetYaml(savedScopeForTask.datasetYaml)!==taskDatasetYaml"> · 原扫描请求：<code>{{ savedScopeForTask.datasetYaml }}</code></template></p>
        <p v-if="task && status==='AWAITING_CONFIRMATION' && task.import_format==='yolo' && !taskDatasetYaml && !savedScopeForTask" class="si-hint si-yaml-unverified" role="status">原任务未返回 dataset.yaml 解析路径，无法核实本次 YOLO 扫描范围；请点“再次查询原任务”，未核实前不能确认。脚本只读取原任务，不会自动重写。</p>
        <section v-if="quality" class="si-quality">
          <h4>标注数据质量</h4>
          <p>有效框 {{ quality.boxes ?? 0 }} · 已标注 {{ quality.annotation_status?.annotated ?? 0 }} · 确认空标注 {{ quality.annotation_status?.confirmed_empty ?? 0 }}</p>
          <el-checkbox v-if="canConfirm" v-model="acceptQuality">已查看并接受质量报告（无效标注行将跳过）</el-checkbox>
        </section>
        <section v-if="canConfirm && classes.length" class="si-mapping">
          <h4>外部类别映射</h4>
          <p v-if="labelLoading" class="si-hint">正在读取当前项目的平台标签…</p>
          <p v-else-if="labelError" class="si-error">{{ labelError }}</p>
          <p v-else-if="!mappingReady" class="si-error">外部类别未映射到平台标签，不能建立索引。</p>
          <div v-for="row in classes" :key="row.class_id ?? row.name" class="si-mapping-row">
            <span :title="String(row.name || row.class_id)">{{ row.name || row.class_id }}<small v-if="row.count !== undefined"> · {{ row.count }} 条</small></span>
            <el-select v-model="mapping[String(row.class_id ?? row.name)]" filterable clearable placeholder="选择平台标签">
              <el-option v-for="label in labels" :key="label.code" :label="label.code" :value="label.code"/>
            </el-select>
          </div>
        </section>
        <p v-if="task && status==='AWAITING_CONFIRMATION' && !taskScopeCurrent" class="si-hint si-scope-changed" role="status">当前{{ format==='yolo'&&task.import_format==='yolo'?'来源、目录、递归、格式或 dataset.yaml':'来源、目录、递归或格式' }}已不同于本次扫描任务；旧确认已禁用。请恢复原范围或重新扫描。</p>
<p v-if="!canConfirm && terminal && !error" class="si-hint">任务已结束；如需继续导入请重新扫描。</p>
        <p v-if="['SUCCEEDED','PARTIAL_SUCCESS'].includes(status) && task.storage_source_id" class="si-hint si-materials-link">
          <router-link :to="{name:'materials',params:{projectId},query:{storage_source_id:String(task.storage_source_id)}}">查看本存储源素材</router-link>
        </p>
      </section>
    </div>
    <template #footer><el-button @click="close(false)">关闭</el-button></template>
  </el-dialog>
</template>

<script setup lang="ts">
import {computed,onBeforeUnmount,reactive,ref,watch} from 'vue';
import {request} from './http';
import {useWorkspace} from './main';
import type {StorageSource} from './storage-management';

const props=defineProps<{modelValue:boolean;projectId:string;sources:StorageSource[]}>();
const emit=defineEmits<{(event:'update:modelValue',value:boolean):void;(event:'imported'):void;(event:'recovery-change'):void}>();
const workspace=useWorkspace();
const projectPath=()=>encodeURIComponent(props.projectId);
const recoveryRecordVersion=1;
const sourceId=ref(''),prefix=ref(''),recursive=ref(true),format=ref<'auto'|'images'|'yolo'>('auto'),datasetYaml=ref('');
const task=ref<Record<string, any>|null>(null),error=ref(''),notice=ref(''),recoveryWarning=ref('');
const scanning=ref(false),confirming=ref(false),polling=ref(false),recoveryChecking=ref(false),acceptQuality=ref(false);
const confirmationUnknown=ref(false),confirmationUnknownId=ref('');
const recoveryId=ref(''),recoverySettled=ref(false);
type StorageImportScope={taskId:string;sourceId:string;prefix:string;recursive:boolean;format:'auto'|'images'|'yolo';datasetYaml:string};
const recoveryScope=ref<StorageImportScope|null>(null);
const mapping=reactive<Record<string,string>>({});
const labels=ref<{code:string}[]>([]),labelsLoaded=ref(false),labelLoading=ref(false),labelError=ref('');
let timer:number|undefined;
let generation=0;
let controller:AbortController|undefined;
const enabledSources=computed(()=>props.sources.filter(row=>row.enabled!==false));
const running=computed(()=>scanning.value||confirming.value||polling.value||recoveryChecking.value||labelLoading.value);
const status=computed(()=>String(task.value?.status||'').toUpperCase());
const terminal=computed(()=>['SUCCEEDED','PARTIAL_SUCCESS','FAILED','CANCELLED','BLOCKED_BY_ENVIRONMENT'].includes(status.value));
const selectedScope=computed(()=>{
  const source=enabledSources.value.find(row=>row.id===sourceId.value);
  return JSON.stringify([String(source?.type||'').toLowerCase()==='local'?'directory_scan':'storage_scan','local',
    sourceId.value,prefix.value.trim(),recursive.value,format.value]);
});
const taskScope=computed(()=>{
  const value=task.value;
  if(!value||typeof value.mode!=='string'||typeof value.storage_source_id!=='string'
    ||typeof value.prefix!=='string'||typeof value.recursive!=='boolean'||typeof value.import_format!=='string')return '';
  return JSON.stringify([value.mode,String(value.execution_mode||'local'),value.storage_source_id,value.prefix,
    value.recursive,value.import_format]);
});
function normalizeDatasetYaml(value:unknown){
  return typeof value==='string'?value.trim().replace(/\\/g,'/').replace(/^\.\//,''):'';
}
const taskDatasetYaml=computed(()=>{
  if(!task.value||String(task.value.import_format||'').toLowerCase()!=='yolo')return '';
  const result=task.value.result as Record<string,any>|undefined;
  return normalizeDatasetYaml(result?.dataset_yaml);
});
const savedScopeForTask=computed(()=>{
  const saved=recoveryScope.value,id=String(task.value?.task_id||'');
  return saved&&id&&saved.taskId===id?saved:null;
});
const taskScopeCurrent=computed(()=>{
  if(!task.value||!taskScope.value||taskScope.value!==selectedScope.value)return false;
  if(String(task.value.import_format||'').toLowerCase()!=='yolo')return format.value!=='yolo';
  if(format.value!=='yolo')return false;
  const selected=normalizeDatasetYaml(datasetYaml.value),resolved=taskDatasetYaml.value;
  if(!selected)return false;
  if(resolved&&selected===resolved)return true;
  // A saved request may contain a host-absolute or user-form local path that
  // the worker canonically resolves into taskDatasetYaml. Only that exact
  // submitted value can be reused; an empty field is never guessed.
  return !!savedScopeForTask.value&&savedScopeForTask.value.format==='yolo'&&
    selected===normalizeDatasetYaml(savedScopeForTask.value.datasetYaml);
});
const canConfirm=computed(()=>status.value==='AWAITING_CONFIRMATION'&&taskScopeCurrent.value&&!confirmationUnknown.value);
const recoveryBlocked=computed(()=>Boolean(recoveryId.value)&&!recoverySettled.value);
const metrics=computed<Record<string, any>>(()=>({...((task.value?.metrics as Record<string, any>)||{}),...((task.value?.result as Record<string, any>)||{})}));
const quality=computed<Record<string, any>|null>(()=>{const value=(task.value?.result as Record<string, any>|undefined)?.quality;return value&&typeof value==='object'?value:null});
const hasQuality=computed(()=>Boolean(quality.value));
const classes=computed<Record<string, any>[]>(()=>{const rows=(task.value?.result as Record<string, any>|undefined)?.external_classes;return Array.isArray(rows)?rows.filter(row=>row&&typeof row==='object'):[]});
const validLabelCodes=computed(()=>new Set(labels.value.map(row=>row.code)));
const mappingReady=computed(()=>{
  if(!classes.value.length)return true;
  if(labelLoading.value||labelError.value||!labelsLoaded.value)return false;
  return classes.value.every(row=>{
    const code=String(mapping[String(row.class_id ?? row.name)]||'').trim();
    return !!code&&validLabelCodes.value.has(code);
  });
});
const statusLabel=computed(()=>{
  if(status.value==='RUNNING')return String(task.value?.stage??'').trim()==='importing'?'建立索引中':'扫描中';
  return {QUEUED:'排队中',AWAITING_CONFIRMATION:'待确认',SUCCEEDED:'已完成',PARTIAL_SUCCESS:'部分完成',FAILED:'失败',CANCELLED:'已取消',BLOCKED_BY_ENVIRONMENT:'环境阻塞'}[status.value]||status.value||'未提供';
});
const stageNames:Record<string,string>={
  queued:'排队',scanning:'扫描文件',awaiting_confirmation:'核对映射',importing:'建立索引',done:'结束',
};
const stageLabel=computed(()=>{
  const stage=String(task.value?.stage??'').trim();
  return stage?(stageNames[stage]??'见阶段详情'):'未提供';
});
const progressLabel=computed(()=>{
  const raw=task.value?.progress;
  const progress=Number(raw);
  return raw!=null&&raw!==''&&Number.isFinite(progress)?`${Math.round(progress*100)}%`:'—';
});
function count(...keys:string[]){
  for(const key of keys){
    const raw=metrics.value[key],value=Number(raw);
    if(raw!=null&&raw!==''&&Number.isFinite(value)&&value>=0)return value;
  }
  return '—';
}
function clearMappings(){for(const key of Object.keys(mapping))delete mapping[key]}
function stopPolling(){if(timer!==undefined){window.clearTimeout(timer);timer=undefined}polling.value=false}
function abortRead(){if(controller){controller.abort();controller=undefined}}
function cancelReads(){generation+=1;stopPolling();abortRead();recoveryChecking.value=false;labelLoading.value=false}
function freshSignal(){abortRead();controller=new AbortController();return controller.signal}
function close(value=false){cancelReads();emit('update:modelValue',value)}
function reset(){
  cancelReads();task.value=null;error.value='';notice.value='';recoveryWarning.value='';recoveryId.value='';recoveryScope.value=null;recoverySettled.value=false;acceptQuality.value=false;scanning.value=false;confirming.value=false;recoveryChecking.value=false;confirmationUnknown.value=false;confirmationUnknownId.value='';
  labels.value=[];labelsLoaded.value=false;labelError.value='';
  clearMappings();
}
async function loadLabels(fromGeneration=generation){
  if(fromGeneration!==generation||labelLoading.value)return false;
  if(labelsLoaded.value)return true;
  const actor=workspace.actorKey,scopeProject=props.projectId;
  labelLoading.value=true;labelError.value='';
  try{
    const result=await request<any>(`/api/v12/projects/${projectPath()}/labels`,{signal:freshSignal(),cache:'no-store'});
    if(fromGeneration!==generation||workspace.actorKey!==actor||props.projectId!==scopeProject)return false;
    const rows=result?.project?.labels??result?.items??result?.labels??[];
    labels.value=(Array.isArray(rows)?rows:[]).filter((row:any)=>typeof row==='string'||(String(row?.status||'active').trim().toLowerCase()==='active'&&row?.active!==false)).map((row:any)=>({code:String(typeof row==='string'?row:row?.code||'').trim()})).filter((row:{code:string})=>row.code);
    labelsLoaded.value=true;labelError.value='';return true;
  }catch(cause){
    if(fromGeneration===generation&&workspace.actorKey===actor&&props.projectId===scopeProject){
      labels.value=[];labelsLoaded.value=false;labelError.value=`平台标签读取失败：${(cause as Error).message||String(cause)}；请重新查询原任务后重试。`;
    }
    return false;
  }finally{
    if(fromGeneration===generation&&workspace.actorKey===actor&&props.projectId===scopeProject)labelLoading.value=false;
  }
}
function maybeLoadLabels(fromGeneration=generation){
  if(!canConfirm.value||!classes.value.length||labelsLoaded.value||labelLoading.value)return;
  void loadLabels(fromGeneration);
}
function validTask(value:any,expectedId?:string){
  return !!value&&typeof value==='object'&&typeof value.task_id==='string'&&value.task_id.trim().length>0
    &&value.project_id===props.projectId&&value.kind==='MATERIAL_IMPORT'
    &&(!expectedId||value.task_id===expectedId);
}
function applyTask(value:any,expectedId?:string){
  if(!value||typeof value!=='object')throw new Error('导入任务响应格式无效');
  if(!validTask(value,expectedId))throw new Error('导入任务响应身份不一致，已丢弃本次响应');
  task.value=value;
  if(confirmationUnknown.value&&confirmationUnknownId.value===String(value.task_id||'')){confirmationUnknown.value=false;confirmationUnknownId.value='';}
  if(taskScope.value){
    const scope=JSON.parse(taskScope.value);
    sourceId.value=scope[2];prefix.value=scope[3];recursive.value=scope[4];format.value=scope[5];
    if(format.value==='yolo'){
      const saved=savedScopeForTask.value;
      if(saved&&saved.format==='yolo')datasetYaml.value=saved.datasetYaml;
      else if(taskDatasetYaml.value)datasetYaml.value=taskDatasetYaml.value;
    }else datasetYaml.value='';
  }
  recoverySettled.value=terminal.value;
  error.value='';
  const rows=(value.result as Record<string,any>|undefined)?.external_classes;
  if(Array.isArray(rows)){
    for(const row of rows){
      if(!row||typeof row!=='object')continue;
      const key=String(row.class_id??row.name);
      const suggested=String(row.platform_code||row.mapped_code||'').trim();
      if(!mapping[key]&&suggested)mapping[key]=suggested;
    }
  }
  const nextStatus=String(value.status||'').toUpperCase();
  if(nextStatus==='SUCCEEDED'||nextStatus==='PARTIAL_SUCCESS'){
    const importedRaw=(value.result as Record<string,any>|undefined)?.imported;
    const imported=typeof importedRaw==='number'&&Number.isSafeInteger(importedRaw)&&importedRaw>=0?importedRaw:null;
    notice.value=imported!==null
      ?`素材索引已建立：${imported} 条`
      :'导入任务已结束；服务端未提供导入数量，请从素材列表核对实际结果。';
    emit('imported');
  }
}
function recoveryKey(){
  if(!workspace.actorKey||!props.projectId)return '';
  return 'storage-import-recovery:v1:'+JSON.stringify([workspace.actorKey,props.projectId]);
}
function readRecoveryRecord():{id:string;scope:StorageImportScope|null}{
  if(!workspace.actorKey||!props.projectId)return {id:'',scope:null};
  try{
    const raw=sessionStorage.getItem(recoveryKey());
    if(!raw)return {id:'',scope:null};
    const value=JSON.parse(raw);
    if(!value||value.version!==recoveryRecordVersion||typeof value.task_id!=='string')return {id:'',scope:null};
    const id=value.task_id.trim();
    const saved=value.scope;
    const scope=saved&&typeof saved==='object'&&saved.taskId===id&&typeof saved.sourceId==='string'&&
      typeof saved.prefix==='string'&&typeof saved.recursive==='boolean'&&
      ['auto','images','yolo'].includes(saved.format)&&typeof saved.datasetYaml==='string'
      ?{taskId:id,sourceId:saved.sourceId,prefix:saved.prefix,recursive:saved.recursive,
        format:saved.format as StorageImportScope['format'],datasetYaml:saved.datasetYaml}:null;
    return {id,scope};
  }catch{return {id:'',scope:null}}
}
function rememberRecovery(taskId:string,scope:StorageImportScope){
  if(!workspace.actorKey||!props.projectId){
    recoveryWarning.value='当前账号身份不可用，未保存刷新恢复记录；刷新恢复不可用，当前弹窗内任务仍可继续核对。';
    return false;
  }
  try{
    sessionStorage.setItem(recoveryKey(),JSON.stringify({version:recoveryRecordVersion,task_id:taskId,scope}));
    recoveryWarning.value='';emit('recovery-change');return true;
  }catch{
    recoveryWarning.value='浏览器未能保存原导入任务记录，刷新恢复不可用；当前弹窗内任务仍可继续核对。';
    return false;
  }
}
function schedule(fromGeneration=generation){
  stopPolling();
  if(fromGeneration!==generation||!task.value||terminal.value||status.value==='AWAITING_CONFIRMATION')return;
  polling.value=true;
  timer=window.setTimeout(()=>{void poll(fromGeneration)},2000);
}
async function poll(fromGeneration=generation){
  if(fromGeneration!==generation||!task.value)return;
  const id=String(task.value.task_id||''),actor=workspace.actorKey,scopeProject=props.projectId;
  let stop=false;
  try{
    const current=await request<any>(`/api/v61/projects/${projectPath()}/storage-imports/${encodeURIComponent(id)}`,{signal:freshSignal(),cache:'no-store'});
    if(fromGeneration!==generation||workspace.actorKey!==actor||props.projectId!==scopeProject)return;
    applyTask(current,id);
    maybeLoadLabels(fromGeneration);
  }catch(cause){
    if(fromGeneration!==generation||workspace.actorKey!==actor||props.projectId!==scopeProject)return;
    error.value=`无法核验原导入任务：${(cause as Error).message||String(cause)}`;
    stop=String((cause as Error).message||'').includes('身份不一致');
  }finally{
    if(fromGeneration===generation&&workspace.actorKey===actor&&props.projectId===scopeProject){
      polling.value=false;if(!stop)schedule(fromGeneration);
    }
  }
}
async function queryRecovery(fromGeneration:number,id:string){
  if(fromGeneration!==generation||!id)return;
  const actor=workspace.actorKey,scopeProject=props.projectId;
  recoveryChecking.value=true;error.value='';
  try{
    const current=await request<any>(`/api/v61/projects/${projectPath()}/storage-imports/${encodeURIComponent(id)}`,{signal:freshSignal(),cache:'no-store'});
    if(fromGeneration!==generation||workspace.actorKey!==actor||props.projectId!==scopeProject)return;
    applyTask(current,id);
    maybeLoadLabels(fromGeneration);
    schedule(fromGeneration);
  }catch(cause){
    if(fromGeneration!==generation||workspace.actorKey!==actor||props.projectId!==scopeProject)return;
    error.value=`无法核验原导入任务：${(cause as Error).message||String(cause)}`;
  }finally{
    if(fromGeneration===generation&&workspace.actorKey===actor&&props.projectId===scopeProject)recoveryChecking.value=false;
  }
}
function retryRecovery(){
  if(recoveryChecking.value||!recoveryId.value)return;
  void queryRecovery(generation,recoveryId.value);
}
function beginDialog(){
  const fromGeneration=generation;
  const record=readRecoveryRecord();
  recoveryId.value=record.id;
  recoveryScope.value=record.scope;
  if(record.id)void queryRecovery(fromGeneration,record.id);
}
async function startScan(){
  if(running.value||!sourceId.value)return;
  if(recoveryBlocked.value){error.value='原导入任务尚未结束或状态尚待核验，请先核对原任务状态后再开始新的导入。';return;}
  const actor=workspace.actorKey,scopeProject=props.projectId,fromGeneration=generation;
  scanning.value=true;error.value='';notice.value='';recoveryWarning.value='';task.value=null;acceptQuality.value=false;confirmationUnknown.value=false;confirmationUnknownId.value='';
  clearMappings();
  const submittedScope:StorageImportScope={
    taskId:'',sourceId:sourceId.value,prefix:prefix.value.trim(),recursive:recursive.value,
    format:format.value,datasetYaml:format.value==='yolo'?datasetYaml.value.trim():'',
  };
  try{
    const source=enabledSources.value.find(row=>row.id===sourceId.value);
    const mode=String(source?.type||'').toLowerCase()==='local'?'directory_scan':'storage_scan';
    if(format.value==='yolo')await loadLabels(fromGeneration);
    if(fromGeneration!==generation||workspace.actorKey!==actor||props.projectId!==scopeProject)return;
    const created=await request<any>(`/api/v61/projects/${projectPath()}/storage-imports/scan`,{signal:freshSignal(),method:'POST',body:JSON.stringify({
      mode,execution_mode:'local',storage_source_id:sourceId.value,prefix:prefix.value.trim(),
      recursive:recursive.value,import_format:format.value,
      ...(format.value==='yolo'&&datasetYaml.value.trim()?{dataset_yaml:datasetYaml.value.trim()}:{}),
    })});
    if(fromGeneration!==generation||workspace.actorKey!==actor||props.projectId!==scopeProject)return;
    if(!created?.task_id)throw new Error('导入任务未返回任务 ID');
    if(!validTask(created,created.task_id))throw new Error('导入任务响应身份不一致，已丢弃本次响应');
    submittedScope.taskId=created.task_id;
    recoveryScope.value=submittedScope;
    applyTask(created,created.task_id);
    maybeLoadLabels(fromGeneration);
    recoveryId.value=created.task_id;
    rememberRecovery(created.task_id,submittedScope);
    schedule(fromGeneration);
  }catch(cause){
    if(fromGeneration===generation&&workspace.actorKey===actor&&props.projectId===scopeProject)error.value=(cause as Error).message||String(cause);
  }finally{
    if(fromGeneration===generation&&workspace.actorKey===actor&&props.projectId===scopeProject)scanning.value=false;
  }
}
async function confirmImport(){
  if(!canConfirm.value||confirming.value)return;
  if(!mappingReady.value){
    error.value=labelLoading.value?'正在读取当前项目的平台标签，请稍候。':labelError.value||'外部类别未映射到有效平台标签，不能建立索引。';
    return;
  }
  const id=String(task.value?.task_id||''),actor=workspace.actorKey,scopeProject=props.projectId,fromGeneration=generation;
  const submittedScope=selectedScope.value,submittedYaml=normalizeDatasetYaml(datasetYaml.value);
  if(!id)return;
  confirming.value=true;error.value='';
  let sent=false;
  try{
    const label_mapping:Record<string,string>={};
    for(const row of classes.value){const key=String(row.class_id??row.name);const code=String(mapping[key]||'').trim();if(!code||!validLabelCodes.value.has(code))throw new Error(`请为外部类别 ${row.name||key} 选择有效的平台标签`);label_mapping[key]=code}
    sent=true;
    const updated=await request<any>(`/api/v61/projects/${projectPath()}/storage-imports/${encodeURIComponent(id)}/confirm`,{signal:freshSignal(),method:'POST',body:JSON.stringify({label_mapping,accept_quality_report:acceptQuality.value})});
    if(fromGeneration!==generation||workspace.actorKey!==actor||props.projectId!==scopeProject)return;
    if(task.value?.task_id!==id||selectedScope.value!==submittedScope||normalizeDatasetYaml(datasetYaml.value)!==submittedYaml){
      confirmationUnknown.value=true;confirmationUnknownId.value=id;
      error.value='确认结果待核验：当前显示范围已变化，原确认回执不会覆盖新的选择，请只读核验原导入任务。';
      return;
    }
    applyTask(updated,id);
    schedule(fromGeneration);
  }catch(cause){
    if(fromGeneration===generation&&workspace.actorKey===actor&&props.projectId===scopeProject){
      const failure=cause as Error&{httpStatus?:number;outcome?:string};
      const explicit=typeof failure.httpStatus==='number'&&failure.httpStatus>=400&&failure.httpStatus<500&&failure.httpStatus!==408&&failure.httpStatus!==429;
      if(sent&&!explicit){
        confirmationUnknown.value=true;confirmationUnknownId.value=id;
        error.value=`确认结果待核验：${failure.message||String(cause)}`;
      }else error.value=failure.message||String(cause);
    }
  }finally{
    if(fromGeneration===generation&&workspace.actorKey===actor&&props.projectId===scopeProject)confirming.value=false;
  }
}
const taskReviewScope=computed(()=>{
  if(!task.value)return '';
  const result=task.value.result as Record<string,any>|undefined;
  const rows=classes.value.map(row=>({
    key:String(row.class_id??row.name??''),name:String(row.name??''),count:row.count??null,
  })).sort((left,right)=>left.key.localeCompare(right.key));
  return JSON.stringify({
    format:String(task.value.import_format||''),
    dataset_yaml:taskDatasetYaml.value,
    quality:result?.quality??null,
    classes:rows,
  });
});
watch(taskReviewScope,(value,previous)=>{
  if(value===previous)return;
  acceptQuality.value=false;
  let previousRows:Record<string,{name?:string,count?:unknown}>={};
  try{
    const parsed=previous?JSON.parse(previous):{};
    if(Array.isArray(parsed.classes))previousRows=Object.fromEntries(parsed.classes.map((row:any)=>[String(row.key),row]));
  }catch{previousRows={};}
  const currentRows=Object.fromEntries(classes.value.map(row=>[
    String(row.class_id??row.name),{name:String(row.name??''),count:row.count??null},
  ]));
  for(const key of Object.keys(mapping)){
    const current=currentRows[key],before=previousRows[key];
    if(!current||!before||String(before.name??'')!==current.name)delete mapping[key];
  }
},{flush:'sync'});
watch(()=>props.modelValue,value=>{
  if(!value){cancelReads();return;}
  reset();
  beginDialog();
},{immediate:true});
watch(()=>[workspace.actorKey,props.projectId],()=>{
  labels.value=[];labelsLoaded.value=false;labelError.value='';labelLoading.value=false;
  if(!props.modelValue){cancelReads();return;}
  reset();
  beginDialog();
});
onBeforeUnmount(()=>{cancelReads()});
</script>

<style scoped>
.storage-import{display:grid;gap:12px}
.si-hint{margin:0;color:var(--workspace-muted,#52525b);font-size:12px;line-height:1.7}
.si-form{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px 14px;font-size:13px}
.si-form label{display:grid;gap:4px}
.si-inline{grid-template-columns:96px 64px;align-items:center}
.si-actions{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.si-running{color:var(--workspace-muted,#52525b);font-size:12px}
.si-task{display:grid;gap:10px;border-top:1px dashed var(--workspace-line,#e4e4e7);padding-top:12px}
.si-facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:8px;margin:0}
.si-facts div{display:grid;gap:2px;padding:8px 10px;border:1px solid var(--workspace-line,#e4e4e7);border-radius:8px}
.si-facts dt{font-size:11px;color:var(--workspace-muted,#71717a)}
.si-facts dd{margin:0;font-weight:600}
.si-error{margin:0;color:var(--el-color-danger)}
.si-quality h4,.si-mapping h4{margin:0 0 6px;font-size:13px}
.si-quality p{margin:0 0 6px;font-size:12px;color:var(--workspace-muted,#52525b)}
.si-mapping-row{display:grid;grid-template-columns:minmax(140px,1fr) 220px;gap:10px;align-items:center;margin-bottom:8px;font-size:13px}
.si-mapping-row small{color:var(--workspace-muted,#71717a)}
@media(min-width:1000px){
 .si-facts{grid-template-columns:repeat(6,minmax(0,1fr))}
 .si-facts div{min-width:0}
 .si-facts dd{overflow-wrap:anywhere}
 .si-mapping-row{grid-template-columns:minmax(0,1fr) 220px}
 .si-mapping-row>span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
}
</style>
