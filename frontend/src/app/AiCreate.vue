<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,reactive,ref,shallowRef,watch} from 'vue';
import {onBeforeRouteLeave,useRoute,useRouter} from 'vue-router';
import AiAnnotationCreate from '../views/AiAnnotationCreate.vue';
import MaterialPreview from '../components/MaterialPreview.vue';
import {getReviewLabels,type ReviewLabel} from '../api/ai-review';
import {aiCreateInputs,aiMaterialMembership,createAiTask,previewAiImage,readAiCreateReceipt,summarizeAiMaterials,renderAiPrompt,
  type AiCreateBody,type AiCreateModel,type AiCreatePrompt,type CreatePreview} from '../api/ai-annotation-create';
import {useAiCreateMaterials} from '../composables/useAiCreateMaterials';
import {useReadScope} from '../composables/useReadScope';
import {browseError} from '../api/model-browse';
import type {AiAnnotationCreateContext,AiAnnotationCreateSnapshot} from '../types/ai-annotation-create';
import type {MaterialFilters,MaterialRow} from '../types/materials';
import type {AiTask} from '../types/ai-tasks';
import {readWorkspaceSession,useWorkspace,workspaceActorKey} from './main';
import {request} from './http';

const route=useRoute(),router=useRouter(),projectId=String(route.params.projectId);
const props=defineProps<{dialogMode?:boolean}>();
const emit=defineEmits<{cancel:[]}>();
const controller=new AbortController(),reads=useReadScope(controller);
const project={projectId};
const taskList={name:'ai-tasks',params:project};
const workspace=useWorkspace(),actorKey=workspace.actorKey;
const journal='ai-create-operation:'+encodeURIComponent(projectId);
const rules=/^[A-Za-z0-9_-]{12,80}$/;
const pending=ref(''),journalProblem=ref(''),submitting=ref(false),recovering=ref(false),error=ref('');
const step=ref(1);
const configured=reactive({name:'AI自动标注-'+new Date().toLocaleString(),model:'',template:'',labels:[] as string[],
  threshold:0.45 as number|undefined,overwrite:false,prompt:'',instruction:''});
const models=shallowRef<AiCreateModel[]>([]),templates=shallowRef<AiCreatePrompt[]>([]),labels=shallowRef<ReviewLabel[]>([]);
const selectedModel=computed(()=>models.value.find(model=>model.id===configured.model));
const dedicated=computed(()=>(selectedModel.value?.provider_adapter||selectedModel.value?.provider_type)==='wevisone_vl');
const materialFilters:MaterialFilters={query:'',labels:[],annotation_state:'',processing_status:'',quality_status:'',storage_source_id:'',source_batch_id:'',created_from:'',created_to:''};
for(const key of Object.keys(materialFilters) as (keyof MaterialFilters)[]){
  if(key==='labels')continue;
  const value=route.query[key];if(typeof value==='string')materialFilters[key]=value;
}
const routeLabel=route.query.label;
materialFilters.labels=[...new Set((Array.isArray(routeLabel)?routeLabel:typeof routeLabel==='string'?[routeLabel]:[]).filter((value):value is string=>typeof value==='string'&&!!value.trim()))];
const batch=ref(typeof route.query.zip_batch==='string'&&/^[0-9a-f]{10}$/.test(route.query.zip_batch)?route.query.zip_batch:'');
const filters=reactive({...materialFilters});
const inherited=history.state?.aiCreateSelection;
const fromSelected=route.query.material_scope==='selected';
const fromFrozen=route.query.material_scope==='frozen';
const scopeOwned=!!actorKey&&inherited?.actorKey===actorKey&&inherited?.projectId===projectId;
const initialIds:string[]=fromSelected&&scopeOwned
  &&Array.isArray(inherited.imageIds)&&inherited.imageIds.length<=50000
  &&inherited.imageIds.every((id:unknown)=>typeof id==='string'&&!!id)?inherited.imageIds:[];
const restored=fromFrozen&&scopeOwned&&typeof inherited.frozen?.selection_ref==='string'&&inherited.frozen.selection_ref
  &&Number.isSafeInteger(inherited.frozen.count)&&Number.isSafeInteger(inherited.frozen.repository_revision)
  &&Array.isArray(inherited.exclusions)&&inherited.exclusions.length<=10000
  &&new Set(inherited.exclusions).size===inherited.exclusions.length&&inherited.frozen.count>inherited.exclusions.length
  &&inherited.exclusions.every((id:unknown)=>typeof id==='string'&&!!id)
  ?{frozen:inherited.frozen,exclusions:inherited.exclusions}:undefined;
const handoffMissing=ref((fromSelected&&!initialIds.length)||(fromFrozen&&!restored));
const materials=useAiCreateMaterials(projectId,controller,materialFilters,initialIds,restored);
const {page,busy:scopeBusy,count,canFreeze,frozen,excluded,error:scopeError}=materials;
const referenceIds=shallowRef(new Set<string>()),referenceCache=shallowRef(new Map<string,MaterialRow>()),previewId=ref(''),preview=shallowRef<CreatePreview>();
const referenceRows=computed(()=>[...referenceIds.value].map(id=>referenceCache.value.get(id)).filter((row):row is MaterialRow=>!!row).map(row=>{
  const base=`/api/v61/projects/${encodeURIComponent(projectId)}/materials/${encodeURIComponent(row.id)}/content`;
  return {...row,content_url:row.content_url||base,thumbnail_url:row.thumbnail_url||`${base}/thumbnail?edge=384`};
}));
const trialOpen=ref(false),trialRoot=ref<HTMLElement>(),trialError=ref('');
watch([trialRoot,preview],async ([root,result],_,onCleanup)=>{
  if(!root||!result)return;
  const trial=new AbortController();
  let dispose:(()=>void)|undefined;
  onCleanup(()=>{trial.abort();dispose?.()});
  trialError.value='';
  try{
    const {mountTrial}=await import('../../../static/modules/annotation-trial.js');
    if(trial.signal.aborted)return;
    const project=encodeURIComponent(projectId);
    const image={...result.image,url:`/api/v61/projects/${project}/materials/${encodeURIComponent(result.image.id)}/content`};
    dispose=await mountTrial(root,{...result,image},{
      labels:labels.value.filter(label=>configured.labels.includes(label.code))
        .map(label=>({code:label.code,display_name_zh:label.display_name})),
      compareUrl:`/api/v60/projects/${project}/annotation-preview/compare`,
      active:()=>trialOpen.value&&preview.value===result&&workspace.actorKey===actorKey,
      signal:trial.signal,request,
    });
    if(trial.signal.aborted)dispose();
  }catch(cause){if(!trial.signal.aborted)trialError.value=browseError(cause)}
},{flush:'post'});
const configLocked=computed(()=>submitting.value||recovering.value||!!pending.value||!!journalProblem.value
  ||!actorKey||workspace.actorKey!==actorKey);
const confirmed=shallowRef<AiCreateBody>();
const scopeCount=ref<number>();
const scopeRevision=ref<number>();
const stateCounts=shallowRef<Record<string,number>>();
const editable=computed(()=>!!selectedModel.value&&configured.labels.length>0&&configured.labels.length<=100
  &&configured.labels.every(code=>labels.value.some(label=>label.code===code))
  &&configured.threshold!==undefined&&Number.isFinite(configured.threshold)&&configured.threshold>=0&&configured.threshold<=1);
const stateNames:Record<string,string>={unannotated:'未标注',annotated:'已标注',partial:'范围不完整',confirmed_empty:'已确认无目标'};
function loadInputs(){
  return reads.run('inputs',async signal=>{
    const [[modelData,promptData],catalog]=await Promise.all([aiCreateInputs(signal),getReviewLabels(projectId,signal)]);
    return {models:modelData.items.filter(model=>model.enabled!==false),prompts:promptData.items,catalog};
  },data=>{
    models.value=data.models;templates.value=data.prompts;labels.value=data.catalog;
    if(!models.value.some(model=>model.id===configured.model))configured.model=(data.models.find(model=>model.default_for_annotation)||data.models[0])?.id||'';
  });
}
function chooseTemplate(value:string){
  const template=templates.value.find(item=>item.id===value);
  if(template?.model_config_id&&models.value.some(model=>model.id===template.model_config_id))configured.model=template.model_config_id;
  if(template?.labels?.length)configured.labels=template.labels.filter(code=>labels.value.some(label=>label.code===code));
  configured.prompt='';
}
const defaultPrompt=computed(()=>templates.value.find(item=>item.id===configured.template)?.prompt
  ||selectedModel.value?.annotation_prompt_template||'');
const effectivePrompt=computed(()=>configured.prompt.trim()||defaultPrompt.value);
const promptText=shallowRef('');
function renderPrompt(){
  if(configLocked.value||dedicated.value||!editable.value||!effectivePrompt.value)return;
  promptText.value='';
  const input={prompt:effectivePrompt.value,labels:labels.value.filter(label=>configured.labels.includes(label.code))
    .map(label=>({code:label.code,display_name_zh:label.display_name||label.code})),
    image_width:640,image_height:480,business_instruction:configured.instruction.trim()};
  void reads.run('prompt',signal=>renderAiPrompt(input,signal),value=>{promptText.value=value.rendered_prompt});
}
function scopedBatch(){
  return batch.value.trim()&&/^[0-9a-f]{10}$/.test(batch.value.trim())?batch.value.trim():'';
}
function loadMaterials(number=1){
  if(configLocked.value||scopeBusy.value)return;
  const source=scopedBatch();
  void materials.load(number,{...filters,source_batch_id:source||filters.source_batch_id,
    annotation_state:source?'unannotated':filters.annotation_state});
}
function toggleReference(id:string){
  const item=page.value?.items.find(row=>row.id===id);
  if(configLocked.value||!item)return;
  const next=new Set(referenceIds.value);
  const cache=new Map(referenceCache.value);
  if(next.has(id)){next.delete(id);cache.delete(id)}else{next.add(id);cache.set(id,item)}
  referenceIds.value=next;
  referenceCache.value=cache;
}
function build():AiCreateBody{
  if(!editable.value||configured.threshold===undefined)throw new Error('请选择启用的模型、有效标签和 0 到 1 的置信度。');
  const selection=materials.input(),source=scopedBatch();
  if(batch.value.trim()&&!source)throw new Error('请输入有效的 ZIP 导入批次编号。');
  if(source&&count.value)throw new Error('ZIP 批次与逐图或冻结选择不能同时提交，请先清除选择。');
  return {image_ids:source?[]:selection.image_ids,
    ...(source?{source_batch_id:source}:selection.previous_ref?{selection_ref:selection.previous_ref,excluded_image_ids:selection.excluded_image_ids}:{}),
    labels_text:configured.labels.join('、'),model_config_id:configured.model,
    prompt_template_id:dedicated.value?null:configured.template||null,
    prompt_override:dedicated.value?'':configured.prompt.trim(),
    business_instruction:dedicated.value?'':configured.instruction.trim(),
    threshold:configured.threshold,overwrite:configured.overwrite,
    reference_image_ids:dedicated.value?[]:[...referenceIds.value],task_name:configured.name.trim()||'AI自动标注任务'};
}
const stepOneReady=computed(()=>!configLocked.value&&!handoffMissing.value&&!scopeBusy.value&&(count.value>0||!!frozen.value||!!scopedBatch()));
const stepTwoReady=computed(()=>!configLocked.value&&!handoffMissing.value&&!scopeBusy.value&&editable.value);
const footerScopeText=computed(()=>{
  const source=scopedBatch();
  if(batch.value.trim())return source?`ZIP 批次 ${source}`:'ZIP 批次待核对';
  if(frozen.value)return `冻结范围 ${frozen.value.count} 张${excluded.value.size?`，排除 ${excluded.value.size} 张`:''}`;
  return count.value?`已选 ${count.value} 张${excluded.value.size?`，排除 ${excluded.value.size} 张`:''}`:'尚未选择素材';
});
function previousStep(){
  if(step.value<=1||submitting.value||recovering.value||pending.value||journalProblem.value)return;
  confirmed.value=undefined;scopeCount.value=undefined;stateCounts.value=undefined;
  context.actions.step(Math.max(1,step.value-1));
}
function nextStep(){
  if(step.value!==1||!stepOneReady.value)return;
  context.actions.step(2);
}
function cancelCreate(){
  if(props.dialogMode){emit('cancel');return}
  closeCreate();
}
function readJournal(){
  try{
    const raw=localStorage.getItem(journal);
    if(!raw){pending.value='';journalProblem.value='';return}
    const saved=JSON.parse(raw);
    if(saved.project_id!==projectId||typeof saved.request_id!=='string'||!rules.test(saved.request_id))
      throw new Error('invalid journal');
    if(saved.actor_key&&saved.actor_key!==actorKey){
      pending.value='';
      journalProblem.value='此项目有其他操作者尚未核对的创建记录，请由原操作者核对。';
      return;
    }
    pending.value=saved.request_id;journalProblem.value='';
  }catch{journalProblem.value='创建记录无法核验，请恢复浏览器存储后重试。'}
}
function clearJournal(id:string){
  readJournal();
  if(journalProblem.value||pending.value!==id)throw new Error('创建记录已变化，请重新核对。');
  localStorage.removeItem(journal);
  readJournal();
  if(journalProblem.value||pending.value)throw new Error('创建记录暂未清除，请重新核对。');
}
function journalChanged(event:StorageEvent){if(event.key===journal||event.key===null)readJournal()}
async function verifyActor(){
  if(!actorKey||workspace.actorKey!==actorKey
      ||workspaceActorKey(await readWorkspaceSession(controller.signal))!==actorKey||controller.signal.aborted)
    throw new Error('登录账号已变化，请刷新页面后重新核对。');
}
function withJournalLock<T>(work:()=>T):Promise<T>{
  return navigator.locks?navigator.locks.request(journal,()=>work()):Promise.resolve(work());
}
async function finish(task:AiTask,id:string){
  await withJournalLock(()=>clearJournal(id));
  submitting.value=false;
  if(!controller.signal.aborted)await router.push({...taskList,query:{created:task.id}});
}
async function verify(){
  if(recovering.value||submitting.value)return;
  readJournal();
  const id=pending.value;
  if(!id||journalProblem.value)return;
  recovering.value=true;error.value='';
  try{
    await verifyActor();
    const task=await readAiCreateReceipt(projectId,id,controller.signal);
    if(!controller.signal.aborted)await finish(task,id);
  }catch(cause){
    if(controller.signal.aborted)return;
    error.value=(cause as {httpStatus?:number}).httpStatus===404
      ?'暂未找到原请求回执，请稍后再核对。':browseError(cause);
  }finally{recovering.value=false}
}
async function prepare(){
  if(configLocked.value||handoffMissing.value||scopeBusy.value||reads.busy.summary)return;
  error.value='';
  try{
    const body=build();
    if(!body.source_batch_id&&!count.value)throw new Error('请选择本次任务的素材。');
    if(body.source_batch_id){
      // The signed-off ZIP report and current GT decide the final scope on the server.
      scopeCount.value=undefined;stateCounts.value=undefined;confirmed.value=body;step.value=3;return;
    }
    const selection=materials.input();
    await reads.run('summary',signal=>summarizeAiMaterials(projectId,selection,signal),summary=>{
      if(JSON.stringify(build())!==JSON.stringify(body)||summary.count!==count.value||summary.count<1)
        throw new Error('配置或素材范围已变化，请重新核对。');
      if(restored&&selection.previous_ref===restored.frozen.selection_ref&&summary.repository_revision!==restored.frozen.repository_revision)
        throw new Error('继承的素材范围版本已变化，请返回素材库重新全选。');
      scopeCount.value=summary.count;scopeRevision.value=summary.repository_revision;stateCounts.value=summary.state_counts;confirmed.value=body;step.value=3;
    });
  }catch(cause){error.value=browseError(cause)}
}
async function create(){
  if(configLocked.value||handoffMissing.value||!confirmed.value||scopeBusy.value||reads.busy.summary||reads.busy.preview)return;
  readJournal();
  if(configLocked.value)return;
  error.value='';
  let id='';
  let sent=false;
  submitting.value=true;
  try{
    await verifyActor();
    const current=build();
    if(JSON.stringify(current)!==JSON.stringify(confirmed.value))throw new Error('配置已变化，请重新核对。');
    if(current.selection_ref){
      const checked=await summarizeAiMaterials(projectId,materials.input(),controller.signal);
      if(checked.count!==scopeCount.value||checked.repository_revision!==scopeRevision.value){
        confirmed.value=undefined;throw new Error('素材已变化，请重新核对范围。');
      }
    }
    id='ai-'+Array.from(crypto.getRandomValues(new Uint8Array(16)),byte=>byte.toString(16).padStart(2,'0')).join('');
    await withJournalLock(()=>{
      if(controller.signal.aborted)throw new Error('当前页面已退出，请重新核对。');
      readJournal();
      if(pending.value||journalProblem.value)throw new Error('已有创建记录，请先核对。');
      localStorage.setItem(journal,JSON.stringify({project_id:projectId,request_id:id,actor_key:actorKey}));
      readJournal();
      if(journalProblem.value||pending.value!==id)throw new Error('无法可靠保存创建记录，本次未提交。');
    });
    sent=true;
    const task=await createAiTask(projectId,{...current,request_id:id});
    if(!controller.signal.aborted)await finish(task,id);
  }catch(cause){
    if(controller.signal.aborted)return;
    const status=(cause as {httpStatus?:number}).httpStatus;
    if(sent&&[400,422].includes(status??0)){
      try{await withJournalLock(()=>clearJournal(id))}catch{/* The original record stays blocked. */}
      confirmed.value=undefined;
      error.value=browseError(cause);
    }else if(!pending.value)error.value=sent?'创建结果待核对，请读取原请求回执。':browseError(cause);
  }finally{submitting.value=false}
}
function runPreview(){
  if(configLocked.value||reads.busy.preview||!previewId.value)return;
  error.value='';preview.value=undefined;
  try{
    const body=build(),id=previewId.value;
    void reads.run('preview',async signal=>{
      await verifyActor();
      if(!body.source_batch_id&&!body.image_ids.includes(id)){
        const ref=body.selection_ref;
        if(!ref||body.excluded_image_ids?.includes(id)||!(await aiMaterialMembership(projectId,ref,[id],signal)).includes(id))
          throw new Error('请选择本次任务中的一张素材试跑。');
      }
      if(signal.aborted)throw new DOMException('已取消','AbortError');
      return previewAiImage(projectId,body,id,signal);
    },result=>{preview.value=result});
  }catch(cause){error.value=browseError(cause)}
}
const previewImage=computed(()=>preview.value?{...preview.value.image,
  content_url:`/api/v61/projects/${encodeURIComponent(projectId)}/materials/${encodeURIComponent(preview.value.image.id)}/content`}:undefined);
watch([()=>JSON.stringify(configured),frozen,count,excluded,batch,referenceIds,previewId],()=>{
  trialOpen.value=false;
  confirmed.value=undefined;scopeCount.value=undefined;stateCounts.value=undefined;
  reads.cancel('summary');reads.cancel('preview');reads.cancel('prompt');preview.value=undefined;promptText.value='';
});
const snapshot=computed<AiAnnotationCreateSnapshot>(()=>({
  projectId,step:step.value,taskName:configured.name,modelName:selectedModel.value?.name||selectedModel.value?.model_name,
  providerName:selectedModel.value?.provider_adapter||selectedModel.value?.provider_type,
  inferenceProtocol:selectedModel.value?(dedicated.value?'wevisone_detection':'generic_prompt'):'unknown',
  selectedCount:batch.value?undefined:count.value,confirmedCount:scopeCount.value,frozenCount:frozen.value?.count,
  excludedCount:excluded.value.size,labelCodes:configured.labels,threshold:configured.threshold,referenceCount:dedicated.value?0:referenceIds.value.size,
  busy:submitting.value||recovering.value,loading:scopeBusy.value||!!reads.busy.inputs,confirmationReady:!!confirmed.value,
  error:error.value||journalProblem.value||scopeError.value||reads.errors.inputs||reads.errors.summary||reads.errors.preview,
  pending:pending.value?{requestId:pending.value,message:'请核对原请求回执。'}:null,
  detectionQueries:dedicated.value?configured.labels.map(code=>({code,query:selectedModel.value?.wevisone_label_queries?.[code]||code})):undefined,
}));
const context:AiAnnotationCreateContext={signal:controller.signal,snapshot:()=>snapshot.value,
  subscribe:listener=>watch(snapshot,listener,{immediate:true}),
  actions:{step:value=>{step.value=value},close:closeCreate,legacy:()=>undefined}};
function closeCreate(){
  const back=typeof route.query.back==='string'?route.query.back:'';
  if(back.startsWith('/projects/')){
    try{
      const target=router.resolve(back);
      if(target.params.projectId===projectId){void router.push(target);return}
    }catch{/* Invalid legacy return targets fall back to the task directory. */}
  }
  void router.push(taskList);
}
onBeforeRouteLeave(()=>!submitting.value);
defineExpose({hasActiveWork:()=>submitting.value||recovering.value||!!pending.value});
function beforeLeave(event:Event){if(submitting.value)event.preventDefault();}
onMounted(()=>{
  readJournal();if(pending.value)step.value=3;
  window.addEventListener('storage',journalChanged);
  window.addEventListener('workspace-before-leave',beforeLeave);
  void loadInputs();
  if(!configLocked.value)loadMaterials();
});
onBeforeUnmount(()=>{window.removeEventListener('storage',journalChanged);window.removeEventListener('workspace-before-leave',beforeLeave);controller.abort()});
</script>

<template>
  <AiAnnotationCreate standalone :context="context">
    <template #materials>
      <el-alert v-if="handoffMissing" title="无法读取原已选范围，请返回素材库重新进入。" type="warning" :closable="false"/>
      <p v-else-if="fromSelected">已从素材库带入 {{ initialIds.length }} 张已选素材。筛选只改变浏览范围。</p>
      <p v-else-if="fromFrozen&&frozen">已继承素材库冻结范围及排除项。查询只改变浏览范围。</p>
      <p v-else-if="route.query.material_scope==='filters'">已带入素材库筛选条件，请选择本次任务素材。</p>
      <p v-if="count||excluded.size||frozen" class="create-scope-summary" role="status">
        已选 {{count}} 张<template v-if="frozen">（冻结引用 {{frozen.count}} 张）</template><template v-if="excluded.size"> · 手动排除 {{excluded.size}} 张</template><template v-if="page"> · 当前页 {{page.items.length}} / 共 {{page.total}} 张</template>
      </p>
      <el-button v-if="handoffMissing" @click="handoffMissing=false">按当前筛选条件重新选择</el-button>
      <form class="create-fields" @submit.prevent="loadMaterials()">
        <label>图片名称<el-input v-model="filters.query" :disabled="configLocked"/></label>
        <label>素材标签<el-select v-model="filters.labels" aria-label="素材标签" multiple collapse-tags clearable filterable :disabled="configLocked">
          <el-option v-for="item in labels" :key="item.code" :label="item.display_name||item.code" :value="item.code"/>
        </el-select></label>
        <label>标注状态<el-select v-model="filters.annotation_state" clearable :disabled="configLocked">
          <el-option v-for="(name,state) in stateNames" :key="state" :label="name" :value="state"/>
        </el-select></label>
        <label>ZIP 导入批次（可选）<el-input v-model="batch" maxlength="10" :disabled="configLocked" placeholder="已完成的导入批次编号"/></label>
        <el-button native-type="submit" :disabled="configLocked||scopeBusy">查询素材</el-button>
      </form>
      <p v-if="batch">按批次创建只处理导入报告中的待标注素材。</p>
      <p v-else-if="!canFreeze">当前来源或质量筛选只支持逐张或本页选取。</p>
      <div class="create-actions material-scope-actions" role="group" aria-label="素材范围操作">
        <el-button :disabled="configLocked||scopeBusy||!page?.items.length||!!batch" @click="materials.selectPage">选本页</el-button>
        <el-button :disabled="configLocked||scopeBusy||!page?.total||!canFreeze||!!batch" @click="materials.freeze">冻结全部筛选结果</el-button>
        <el-button :disabled="configLocked||scopeBusy||!count&&!frozen" @click="materials.clear">清除选择</el-button>
      </div>
      <el-empty v-if="page&&!page.items.length&&!scopeBusy" description="当前条件下没有可浏览的素材" :image-size="72"/>
      <div v-else class="material-choice">
        <article v-for="item in page?.items" :key="item.id" :class="{chosen:materials.isSelected(item.id)}">
          <MaterialPreview framed :image="item" :project-id="projectId" :show-boxes="false"/>
          <el-checkbox :model-value="materials.isSelected(item.id)" :disabled="configLocked||scopeBusy||!!batch"
            @change="(value:unknown)=>materials.setSelected(item.id,value===true)">{{ item.filename }}</el-checkbox>
          <el-button link :disabled="configLocked||scopeBusy||(!batch&&!materials.isSelected(item.id))" @click="previewId=item.id;step=2">试跑此图</el-button>
          <el-button v-if="!dedicated&&item.annotation_state==='annotated'" link :disabled="configLocked"
            @click="toggleReference(item.id)">{{ referenceIds.has(item.id)?'移除参考':'设为参考' }}</el-button>
        </article>
      </div>
      <p v-if="!dedicated && referenceIds.size" class="reference-note" role="status">参考素材只记录在任务配置中，当前模型接口不会读取这些图片。</p>
      <div v-if="page" class="create-actions"><el-button :disabled="configLocked||scopeBusy||page.page<=1" @click="materials.load(page.page-1)">上一页</el-button>
        <span>第 {{ page.page }} 页 / {{ page.total_pages }} 页</span>
        <el-button :disabled="configLocked||scopeBusy||!page.has_next" @click="materials.load(page.page+1)">下一页</el-button></div>
    </template>
    <template #configuration>
      <div class="create-fields">
        <label>任务名称<el-input v-model="configured.name" :disabled="configLocked"/></label>
        <label>视觉模型<el-select v-model="configured.model" aria-label="视觉模型" placeholder="搜索视觉模型" filterable :disabled="configLocked" @change="configured.prompt=''">
          <el-option v-for="item in models" :key="item.id" :label="item.name||item.model_name||item.id" :value="item.id"/>
        </el-select></label>
        <label>审核标签<el-select v-model="configured.labels" aria-label="审核标签" multiple collapse-tags filterable :multiple-limit="100" :disabled="configLocked">
          <el-option v-for="item in labels" :key="item.code" :label="`${item.display_name||item.code} · ${item.code}`" :value="item.code"/>
        </el-select></label>
        <label>置信度阈值<el-input-number v-model="configured.threshold" :min="0" :max="1" :step="0.05" :disabled="configLocked"/></label>
        <label v-if="!dedicated">提示词模板<el-select v-model="configured.template" aria-label="提示词模板" clearable placeholder="使用模型默认提示词" :disabled="configLocked" @change="chooseTemplate">
          <el-option v-for="item in templates" :key="item.id" :label="`${item.name} · v${item.version||1}`" :value="item.id"/>
        </el-select></label>
        <el-checkbox v-model="configured.overwrite" :disabled="configLocked">允许为已有标注素材生成候选</el-checkbox>
      </div>
      <el-button v-if="reads.errors.inputs" :disabled="configLocked" @click="loadInputs">重试配置读取</el-button>
    </template>
    <template #advanced>
      <details v-if="!dedicated" class="advanced-prompt">
        <summary>提示词和业务要求</summary>
        <label>提示词覆盖<el-input v-model="configured.prompt" type="textarea" :rows="4" maxlength="12000" :placeholder="defaultPrompt||'使用默认提示词'" :disabled="configLocked"/></label>
        <label>业务要求<el-input v-model="configured.instruction" type="textarea" :rows="2" :disabled="configLocked"/></label>
        <el-button :loading="reads.busy.prompt" :disabled="configLocked||!editable||!effectivePrompt" @click="renderPrompt">渲染提示词</el-button>
        <p v-if="!effectivePrompt">任务将使用服务端默认提示词。</p>
        <p v-if="reads.errors.prompt" role="alert">{{ reads.errors.prompt }}</p>
        <pre v-if="promptText" class="rendered-prompt">{{ promptText }}</pre>
      </details>
    </template>
    <template #preview>
      <div v-if="step===2" class="create-preview">
        <section class="reference-panel" aria-label="参考图">
          <h4>参考图 <small>{{ referenceIds.size }} 张</small></h4>
          <div v-if="referenceRows.length" class="reference-grid">
            <figure v-for="item in referenceRows" :key="item.id" class="reference-item">
              <MaterialPreview framed :image="item" :project-id="projectId" :show-boxes="false"/>
              <figcaption class="workspace-ellipsis" :title="item.filename">{{ item.filename }}</figcaption>
            </figure>
          </div>
          <p v-else class="reference-note">{{ referenceIds.size?'当前页未包含参考素材；参考 ID 已保留。':'尚未选择参考图。' }}</p>
        </section>
        <section v-if="previewId" class="trial-panel" aria-label="单图试跑">
          <h4>单图试跑</h4>
          <div class="create-actions create-preview-actions">
            <el-button :loading="reads.busy.preview" :disabled="configLocked||!editable" @click="runPreview">运行单图试跑</el-button>
            <el-button v-if="reads.busy.preview" @click="reads.cancel('preview')">取消等待</el-button>
          </div>
          <section v-if="preview&&previewImage" class="trial-result" aria-label="单图试跑结果">
            <p>{{ preview.boxes.length }} 个候选框 · {{ preview.latency_ms }} ms</p>
            <MaterialPreview :image="previewImage" :boxes="preview.boxes" :project-id="projectId" full/>
            <el-button @click="trialOpen=true">打开高级试跑对比</el-button>
            <el-dialog v-model="trialOpen" title="高级试跑对比" width="min(1120px, 96vw)" destroy-on-close>
              <el-alert v-if="trialError" type="error" :closable="false" :title="trialError" />
              <div v-if="trialOpen" ref="trialRoot" class="advanced-trial" />
            </el-dialog>
          </section>
        </section>
      </div>
    </template>
    <template #confirmation>
      <div v-if="confirmed" class="confirmation-scope">
        <p v-if="confirmed.source_batch_id">来源 ZIP 批次 {{ confirmed.source_batch_id }}。创建时按原导入报告与正式标注确定范围。</p>
        <ul v-else class="confirmation-counts" aria-label="已核对素材状态"><li v-for="(total,state) in stateCounts" :key="state">{{ stateNames[state]||state }} <strong>{{ total }} 张</strong></li></ul>
        <p v-if="!dedicated">提示词 {{ confirmed.prompt_override ? '本次覆盖' : confirmed.prompt_template_id ? '已选模板' : '模型默认' }}</p>
        <p v-if="confirmed.overwrite">允许为已有标注的素材生成候选。</p>
      </div>
    </template>
    <template #footer>
      <div class="create-actions create-footer-actions">
        <span class="create-footer-scope" role="status">已选范围：{{ footerScopeText }}</span>
        <template v-if="journalProblem">
          <el-button @click="readJournal">重新读取创建记录</el-button>
          <el-button :disabled="submitting||recovering" @click="cancelCreate">取消</el-button>
        </template>
        <template v-else-if="pending">
          <el-button type="primary" :loading="recovering" :disabled="submitting||!!journalProblem" @click="verify">核对原请求</el-button>
          <el-button disabled title="结果待核验，请先核对原请求状态">取消</el-button>
        </template>
        <template v-else>
          <el-button :disabled="step===1||configLocked" @click="previousStep">上一步</el-button>
          <el-button v-if="step===1" :disabled="!stepOneReady" @click="nextStep">下一步</el-button>
          <el-button v-else-if="step===2" :loading="reads.busy.summary" :disabled="!stepTwoReady" @click="prepare">下一步</el-button>
          <el-button v-else type="primary" :disabled="configLocked||!confirmed||!!reads.busy.preview" @click="create">确认创建任务</el-button>
          <el-button :disabled="submitting||recovering||!!pending" @click="cancelCreate">取消</el-button>
        </template>
      </div>
    </template>
  </AiAnnotationCreate>
</template>

<style scoped>
.create-fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;align-items:end}
.create-fields label,.advanced-prompt label{display:grid;gap:6px;font-size:13px}.create-fields .el-select{width:100%}
.create-actions{display:flex;align-items:center;flex-wrap:wrap;gap:8px;margin:12px 0;font-size:13px}
.create-actions :deep(.el-button){margin:0}.create-scope-summary{margin:0 0 8px;padding:8px 12px;border-radius:6px;background:var(--ui-field-bg);font-size:12px;color:var(--ui-text-secondary);overflow-wrap:anywhere}.material-choice{display:grid;grid-template-columns:repeat(auto-fill,minmax(152px,1fr));gap:10px}
.material-choice article{min-width:0;border:1px solid var(--el-border-color);border-radius:6px;padding:8px}
.material-choice :deep(.el-checkbox){max-width:100%}.material-choice :deep(.el-checkbox__label){overflow:hidden;text-overflow:ellipsis}
.rendered-prompt{max-height:240px;overflow:auto;white-space:pre-wrap}.advanced-prompt{margin-top:16px}.advanced-prompt label{margin-top:10px}
.advanced-trial{max-height:70vh;overflow:auto}.advanced-trial :deep(.row){display:flex;flex-wrap:wrap;gap:6px;margin:8px 0}
.advanced-trial :deep(.btn){background:var(--ui-surface);border:1px solid var(--ui-border);border-radius:var(--ui-radius-control);color:var(--ui-text);padding:5px 9px;cursor:pointer}
.material-choice article.chosen{border-color:var(--ui-primary,#315be8);background:var(--workspace-surface);box-shadow:0 0 0 1px var(--ui-primary,#315be8)}
.reference-note{font-size:13px;color:var(--ui-text-secondary,#475569)}
.material-scope-actions{padding:var(--ui-space-2);border-block:1px solid var(--workspace-line)}
.material-choice article{background:var(--workspace-surface);border-radius:var(--ui-radius-panel)}
@media(min-width:761px){
 .confirmation-scope{display:flex;flex-wrap:wrap;align-items:baseline;gap:var(--ui-space-2) var(--ui-space-3);font-size:13px;overflow-wrap:anywhere}
 .confirmation-scope p,.confirmation-counts{margin:0}
 .confirmation-counts{display:flex;flex-wrap:wrap;gap:var(--ui-space-2) var(--ui-space-3);padding:0;list-style:none}
}
.create-footer-actions{margin:0;width:100%;justify-content:flex-end;gap:8px}
.create-footer-scope{margin-inline-end:auto;color:var(--ui-text-secondary);font-size:12px;line-height:1.5;overflow-wrap:anywhere}
.create-preview{display:grid;gap:12px;min-width:0}
.create-preview h4{margin:0 0 6px;font-size:13px;color:var(--ui-text)}
.create-preview h4 small{margin-inline-start:4px;color:var(--ui-text-secondary);font-size:11px;font-weight:400}
.reference-panel,.trial-panel{min-width:0;padding:10px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-panel);background:var(--ui-surface)}
.reference-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
.reference-item{min-width:0;margin:0}
.reference-item figcaption{margin-top:4px;color:var(--ui-text-secondary);font-size:11px}
.create-preview-actions{margin:0}
.trial-result{display:grid;gap:8px;margin-top:8px;min-width:0}
.trial-result p{margin:0;color:var(--ui-text-secondary);font-size:12px}
.trial-result :deep(.material-media){max-width:100%}
.trial-result :deep(.media-scroll){max-height:280px}
@media(max-width:600px){.create-footer-scope{flex-basis:100%;margin-inline-end:0}}
</style>
