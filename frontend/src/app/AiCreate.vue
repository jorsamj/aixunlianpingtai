<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,reactive,ref,shallowRef,watch} from 'vue';
import {onBeforeRouteLeave,useRoute,useRouter} from 'vue-router';
import AiAnnotationCreate from '../views/AiAnnotationCreate.vue';
import MaterialPreview from '../components/MaterialPreview.vue';
import {getReviewLabels,type ReviewLabel} from '../api/ai-review';
import {aiCreateInputs,createAiTask,freezeAiMaterialsEdited,previewAiImage,readAiCreateReceipt,readAiSelectionReceipt,summarizeAiMaterials,renderAiPrompt,isAiSelectionReceipt,isLegacyAiFrozen,
  type AiCreateBody,type AiCreateModel,type AiCreatePrompt,type AiSelectionReceipt,type LegacyAiFrozen,type CreatePreview} from '../api/ai-annotation-create';
import {useAiCreateMaterials} from '../composables/useAiCreateMaterials';
import {clearAiSelectionJournal,editedJournalMatchesReceipt,hasVerifiedSelectionReceipt,isDefiniteAiSelectionRejection,materialFiltersFromAiSelection,readAiSelectionJournal,rememberVerifiedSelectionReceipt,saveAiSelectionJournal,type AiEditedSelectionJournal} from '../api/ai-selection-journal';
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
const modelSearch=ref(''),labelSearch=ref('');
function isDedicatedModel(model:AiCreateModel){return (model.provider_adapter||model.provider_type)==='wevisone_vl'}
function modelTypeLabel(model:AiCreateModel){return isDedicatedModel(model)?'WeVisOne 专用':'通用视觉'}
function modelProviderCode(model:AiCreateModel){return model.provider_adapter||model.provider_type||'接口类型未提供'}
function labelDisplayName(code:string){return labels.value.find(label=>label.code===code)?.display_name||code}
const filteredModels=computed(()=>{
  const term=modelSearch.value.trim().toLowerCase();
  return term?models.value.filter(model=>[model.name,model.model_name,model.id].some(value=>String(value||'').toLowerCase().includes(term))):models.value;
});
const modelKeyboardCurrent=computed(()=>filteredModels.value.some(model=>model.id===configured.model)?configured.model:filteredModels.value[0]?.id||'');
const filteredLabels=computed(()=>{
  const term=labelSearch.value.trim().toLowerCase();
  return term?labels.value.filter(label=>[label.code,label.display_name].some(value=>String(value||'').toLowerCase().includes(term))):labels.value;
});
const selectedTemplate=computed(()=>templates.value.find(template=>template.id===configured.template));
const selectedTemplateSummary=computed(()=>{
  const template=selectedTemplate.value;
  if(!template)return '';
  const boundModel=template.model_config_id?models.value.find(model=>model.id===template.model_config_id)?.name||template.model_config_id:'未绑定模型';
  const boundLabels=template.labels?.length?template.labels.map(labelDisplayName).join('、'):'未绑定标签';
  return `v${template.version||1} · 模型 ${boundModel} · 标签 ${boundLabels}`;
});
function chooseModel(id:string){
  if(configLocked.value||configured.model===id)return;
  configured.model=id;
  configured.prompt='';
  const template=selectedTemplate.value;
  if(template?.model_config_id&&template.model_config_id!==id)configured.template='';
}
function moveModelRadio(event:KeyboardEvent,delta:number){
  if(configLocked.value||!filteredModels.value.length)return;
  const root=(event.currentTarget as HTMLElement).closest('.model-choice-grid');
  const buttons=[...(root?.querySelectorAll<HTMLButtonElement>('[role="radio"]:not([disabled])')||[])];
  const current=buttons.indexOf(event.currentTarget as HTMLButtonElement);
  if(current<0)return;
  const next=buttons[(current+delta+buttons.length)%buttons.length];
  const item=filteredModels.value.find(model=>model.id===next.dataset.modelId);
  if(!item)return;
  chooseModel(item.id);
  next.focus();
}
function toggleLabel(code:string){
  if(configLocked.value||!labels.value.some(label=>label.code===code))return;
  const chosen=configured.labels;
  if(chosen.includes(code))configured.labels=chosen.filter(value=>value!==code);
  else if(chosen.length<100)configured.labels=[...chosen,code];
}
const materialFilters:MaterialFilters={query:'',labels:[],annotation_state:'',sample_kind:'',processing_status:'',quality_status:'',storage_source_id:'',source_batch_id:'',created_from:'',created_to:''};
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
const routeInitialIds:string[]=fromSelected&&scopeOwned
  &&Array.isArray(inherited.imageIds)&&inherited.imageIds.length<=50000
  &&inherited.imageIds.every((id:unknown)=>typeof id==='string'&&!!id)?inherited.imageIds:[];
const inheritedExclusions=Array.isArray(inherited?.exclusions)?inherited.exclusions:[];
const validInheritedExclusions=inheritedExclusions.length<=10000
  &&new Set(inheritedExclusions).size===inheritedExclusions.length
  &&inheritedExclusions.every((id:unknown)=>typeof id==='string'&&!!id);
const restoredV61=fromFrozen&&scopeOwned&&validInheritedExclusions
  &&isAiSelectionReceipt(projectId,inherited?.frozen)&&inherited.frozen.mode==='filtered'
  &&inheritedExclusions.length<=inherited.frozen.count
  ?{kind:'v61' as const,frozen:inherited.frozen as AiSelectionReceipt,exclusions:inheritedExclusions as string[]}:undefined;
const restoredV60=fromFrozen&&scopeOwned&&validInheritedExclusions
  &&isLegacyAiFrozen(inherited?.frozen)&&inheritedExclusions.length<=inherited.frozen.count
  ?{kind:'v60' as const,frozen:inherited.frozen as LegacyAiFrozen,exclusions:inheritedExclusions as string[]}:undefined;
const pendingEditedLookup=actorKey?readAiSelectionJournal('edited',projectId,actorKey):{state:'none' as const};
const pendingEditedRaw=pendingEditedLookup.state==='pending'?pendingEditedLookup.journal:undefined;
const pendingEdited=pendingEditedRaw&&isAiSelectionReceipt(projectId,pendingEditedRaw.baseline)
  &&pendingEditedRaw.baseline.mode==='filtered'?pendingEditedRaw:undefined;
const pendingEditedProblem=ref(pendingEditedLookup.state==='foreign'||pendingEditedLookup.state==='invalid'
  ?pendingEditedLookup.message:(pendingEditedRaw&&!pendingEdited?'待核编辑记录缺少可信的 v61 基线，请重新进入。':''));
const initialIds:string[]=pendingEdited?pendingEdited.added_image_ids:routeInitialIds;
const restored=pendingEdited
  ?{kind:'v61' as const,frozen:pendingEdited.baseline,exclusions:pendingEdited.excluded_image_ids,fromPendingEdited:true}
  :(restoredV61??restoredV60);
const pendingDialogLookup=actorKey?readAiSelectionJournal('dialog-filtered',projectId,actorKey):{state:'none' as const};
const pendingDialogJournal=pendingDialogLookup.state==='pending'?pendingDialogLookup.journal:undefined;
const restoredConfiguration=pendingEdited?.configuration
  ??(pendingDialogJournal?.snapshot?.configuration);
if(restoredConfiguration)Object.assign(configured,{...restoredConfiguration,labels:[...restoredConfiguration.labels]});
if(pendingEdited?.baseline.filters)Object.assign(filters,materialFiltersFromAiSelection(pendingEdited.baseline.filters));
else if(pendingDialogJournal?.filters)Object.assign(filters,materialFiltersFromAiSelection(pendingDialogJournal.filters));
const handoffMissing=ref((fromSelected&&!initialIds.length)||(!pendingEdited&&!pendingDialogJournal&&fromFrozen&&!restored)||!!pendingEditedProblem.value);
const inheritedNeedsRead=!!restored&&restored.kind==='v61'&&!pendingEdited&&!pendingDialogJournal
  &&!hasVerifiedSelectionReceipt(projectId,restored.frozen.selection_ref);
const restorePending=ref(inheritedNeedsRead),restoreError=ref('');
const materials=useAiCreateMaterials(projectId,controller,materialFilters,initialIds,
  pendingEdited?{frozen:pendingEdited.baseline,exclusions:pendingEdited.excluded_image_ids,selectionVersion:pendingEdited.selection_version}:restored,actorKey);
const {page,busy:scopeBusy,count,canFreeze,freezeBlockReason,frozen,legacyFrozen,excluded,selected,error:scopeError,hasDelta,selectionVersion,invalidateEditedDraft,nextEditedRequest,finalToken,acceptsFinalReceipt,
  appliedFilters,pendingFreeze,pendingFilterProblem,verifyPendingFilter,discardPendingFilter}=materials;
const referenceIds=shallowRef(new Set<string>()),referenceCache=shallowRef(new Map<string,MaterialRow>()),previewId=ref(''),preview=shallowRef<CreatePreview>();
const restoredReferenceIds=pendingEdited?.reference_ids??pendingDialogJournal?.snapshot?.reference_ids??[];
if(restoredReferenceIds.length)referenceIds.value=new Set(restoredReferenceIds);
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
const pendingEdit=shallowRef<AiEditedSelectionJournal|undefined>(pendingEdited);
const selectionRecovering=ref(false);
const selectionBlocked=computed(()=>!!pendingFilterProblem.value||!!pendingEditedProblem.value);
const configLocked=computed(()=>submitting.value||recovering.value||!!pending.value||!!journalProblem.value||restorePending.value
  ||selectionBlocked.value||!actorKey||workspace.actorKey!==actorKey);
const confirmed=shallowRef<AiCreateBody>();
const finalReceipt=shallowRef<AiSelectionReceipt>();
const selectionPending=computed(()=>!!pendingEdit.value||!!pendingFreeze.value||selectionRecovering.value);
const pendingSelectionId=computed(()=>pendingEdit.value?.request_id||pendingFreeze.value?.request_id||'');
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
function configFields(){
  if(!editable.value||configured.threshold===undefined)throw new Error('请选择启用的模型、有效标签和 0 到 1 的置信度。');
  return {
    labels_text:configured.labels.join('、'),model_config_id:configured.model,
    prompt_template_id:dedicated.value?null:configured.template||null,
    prompt_override:dedicated.value?'':configured.prompt.trim(),
    business_instruction:dedicated.value?'':configured.instruction.trim(),
    threshold:configured.threshold,overwrite:configured.overwrite,
    reference_image_ids:dedicated.value?[]:[...referenceIds.value],task_name:configured.name.trim()||'AI自动标注任务',
  };
}
function freezeSelection(){
  void materials.freeze({configuration:{name:configured.name,model:configured.model,template:configured.template,
    labels:[...configured.labels],threshold:configured.threshold,overwrite:configured.overwrite,prompt:configured.prompt,
    instruction:configured.instruction},reference_ids:[...referenceIds.value]});
}
function build(finalRef?:string):AiCreateBody{
  const config=configFields();
  const selection=materials.input(),source=scopedBatch();
  if(batch.value.trim()&&!source)throw new Error('请输入有效的 ZIP 导入批次编号。');
  if(source&&count.value)throw new Error('ZIP 批次与逐图或冻结选择不能同时提交，请先清除选择。');
  if(legacyFrozen.value){
    if(!selection.previous_ref)throw new Error('旧版冻结引用已失效，请返回素材库重新选择。');
    return {image_ids:selection.image_ids,
      ...selection.previous_ref?{selection_ref:selection.previous_ref,excluded_image_ids:selection.excluded_image_ids}:{},
      ...config};
  }
  const baselineRef=frozen.value?.selection_ref;
  const resolvedRef=source?undefined:finalRef??(baselineRef&&!hasDelta.value?baselineRef:undefined);
  if(baselineRef&&!source&&!resolvedRef)throw new Error('当前素材范围有尚未核对的变更，请重新核对后再创建任务。');
  return {
    image_ids:source||resolvedRef?[]:selection.image_ids,
    ...(source?{source_batch_id:source}:resolvedRef?{selection_ref:resolvedRef}:{}),
    ...config,
  };
}
function previewBody():AiCreateBody{
  return {image_ids:[previewId.value],...(scopedBatch()?{source_batch_id:scopedBatch()}:{}),...configFields()};
}
const stepOneReady=computed(()=>!configLocked.value&&!handoffMissing.value&&!scopeBusy.value&&(count.value>0||!!scopedBatch()));
const stepTwoReady=computed(()=>!configLocked.value&&!handoffMissing.value&&!scopeBusy.value&&editable.value&&(count.value>0||!!scopedBatch()));
const confirmedTotal=computed(()=>finalReceipt.value?.count??scopeCount.value);
const sameVerifiedScope=computed(()=>step.value===3&&!!confirmed.value&&!pending.value&&!selectionPending.value&&!submitting.value&&!recovering.value
  &&!handoffMissing.value&&!restorePending.value&&!journalProblem.value&&!error.value&&!scopeBusy.value&&!reads.busy.summary
  &&!scopeError.value&&!pendingFilterProblem.value&&!pendingEditedProblem.value&&!reads.errors.summary
  &&typeof count.value==='number'&&Number.isSafeInteger(count.value)&&count.value>0
  &&typeof confirmedTotal.value==='number'&&Number.isSafeInteger(confirmedTotal.value)&&confirmedTotal.value>0
  &&count.value===confirmedTotal.value);
const footerScopeText=computed(()=>{
  const source=scopedBatch();
  if(batch.value.trim())return source?`ZIP 批次 ${source}`:'ZIP 批次待核对';
  if(sameVerifiedScope.value)return `已核对 ${confirmedTotal.value} 张`;
  if(frozen.value){
    const frozenCount=finalReceipt.value?.count??frozen.value.count;
    return `已选 ${count.value} 张 · 已排除 ${excluded.value.size} 张 · 已冻结${finalReceipt.value?'':'基线'} ${frozenCount} 张${finalReceipt.value?'（服务端回执）':'（原回执；当前编辑尚未发布）'}`;
  }
  if(step.value===3&&confirmed.value){
    const verifiedCount=typeof confirmedTotal.value==='number'?`已核对 ${confirmedTotal.value} 张`:'已核对数量待核验';
    return `已选 ${count.value} 张 · ${verifiedCount}`;
  }
  return count.value?`已选 ${count.value} 张${selected.value.size?` · 已明确追加 ${selected.value.size} 张`:''}`:'尚未选择素材';
});
function previousStep(){
  if(step.value<=1||submitting.value||recovering.value||pending.value||journalProblem.value)return;
  // Going back must not let the abandoned "next" read apply a stale receipt
  // over the page the operator is now viewing. Any saved selection journal
  // remains available for explicit verification or discard.
  reads.cancel('summary');
  confirmed.value=undefined;finalReceipt.value=undefined;scopeCount.value=undefined;stateCounts.value=undefined;
  reads.errors.summary='';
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
function selectionStamp(){
  return JSON.stringify({selection:materials.input(),configured,referenceIds:[...referenceIds.value],batch:batch.value});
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
function sameIdSet(actual:Iterable<string>,expected:string[]){
  const left=[...new Set(actual)].sort(),right=[...new Set(expected)].sort();
  return left.length===right.length&&left.every((value,index)=>value===right[index]);
}
function editedSnapshotMatches(journal:AiEditedSelectionJournal){
  if(legacyFrozen.value||!frozen.value||frozen.value.selection_ref!==journal.previous_ref)return false;
  if(selectionVersion.value!==journal.selection_version||count.value!==journal.expected_count)return false;
  if(!sameIdSet(selected.value,journal.added_image_ids)||!sameIdSet(excluded.value,journal.excluded_image_ids))return false;
  return frozen.value.count===journal.baseline.count
    &&frozen.value.repository_revision===journal.baseline.repository_revision;
}
function editedJournalSnapshot(){
  return {name:configured.name,model:configured.model,template:configured.template,labels:[...configured.labels],
    threshold:configured.threshold,overwrite:configured.overwrite,prompt:configured.prompt,instruction:configured.instruction};
}
async function verifyPendingEdited(){
  if(selectionRecovering.value||!pendingEdit.value||submitting.value||recovering.value)return;
  const journal=pendingEdit.value;
  selectionRecovering.value=true;error.value='';reads.errors.summary='';
  try{
    await verifyActor();
    let receipt:AiSelectionReceipt;
    try{
      receipt=await readAiSelectionReceipt(projectId,journal.request_id,controller.signal);
    }catch(cause){
      if(controller.signal.aborted)return;
      error.value=(cause as {httpStatus?:number}).httpStatus===404
        ?'冻结结果待核对：暂未找到原冻结回执，原请求仍保留；请稍后再次“核对原冻结”。'
        :browseError(cause);
      return;
    }
    if(!editedJournalMatchesReceipt(journal,receipt)||!editedSnapshotMatches(journal))
      throw new Error('原冻结回执属于先前的选择或与保存的请求不一致，未应用；可保留当前选择或放弃原冻结。');
    const body=build(receipt.selection_ref);
    clearAiSelectionJournal('edited',projectId,journal.request_id);
    pendingEdit.value=undefined;
    finalReceipt.value=receipt;
    scopeCount.value=receipt.count;scopeRevision.value=receipt.repository_revision;stateCounts.value=receipt.state_counts;
    confirmed.value=body;step.value=3;
  }catch(cause){
    if(!controller.signal.aborted)error.value=browseError(cause);
  }finally{selectionRecovering.value=false}
}
function discardPendingEdited(){
  if(selectionRecovering.value||!pendingEdit.value)return;
  const id=pendingEdit.value.request_id;
  try{clearAiSelectionJournal('edited',projectId,id)}catch(cause){error.value=browseError(cause);return;}
  pendingEdit.value=undefined;invalidateEditedDraft();
  error.value='已明确放弃原冻结待核对；当前选择仍保留，可重新核对发布。';
}
async function verifyPendingSelection(){
  if(pendingEdit.value){await verifyPendingEdited();return;}
  if(pendingFreeze.value)await verifyPendingFilter();
}
function discardPendingSelection(){
  if(pendingEdit.value){discardPendingEdited();return;}
  if(pendingFreeze.value)discardPendingFilter();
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
  if(pendingFilterProblem.value||pendingEditedProblem.value){
    error.value=pendingFilterProblem.value||pendingEditedProblem.value;return;
  }
  if(pendingFreeze.value){await verifyPendingFilter();return;}
  if(pendingEdit.value){await verifyPendingEdited();return;}
  try{
    if(!scopedBatch()&&!count.value)throw new Error('请选择本次任务的素材。');
    const stamp=selectionStamp(),version=selectionVersion.value;
    const baseline=frozen.value;
    const checkStable=()=>{
      if(selectionVersion.value!==version||selectionStamp()!==stamp)throw new Error('配置或素材范围已变化，请重新核对。');
    };
    if(scopedBatch()){
      // The signed-off ZIP report and current GT decide the final scope on the server.
      checkStable();scopeCount.value=undefined;stateCounts.value=undefined;finalReceipt.value=undefined;
      confirmed.value=build();step.value=3;return;
    }
    if(baseline&&legacyFrozen.value){
      await reads.run('summary',signal=>summarizeAiMaterials(projectId,materials.input(),signal),summary=>{
        checkStable();
        if(summary.count!==count.value||summary.count<1)throw new Error('配置或素材范围已变化，请重新核对。');
        if(summary.repository_revision!==baseline.repository_revision)
          throw new Error('继承的素材范围版本已变化，请返回素材库重新全选。');
        finalReceipt.value=undefined;
        scopeCount.value=summary.count;scopeRevision.value=summary.repository_revision;stateCounts.value=summary.state_counts;
        confirmed.value=build();step.value=3;
      });
      return;
    }
    if(baseline&&!legacyFrozen.value&&!hasDelta.value){
      await reads.run('summary',signal=>summarizeAiMaterials(projectId,
        {image_ids:[],previous_ref:baseline.selection_ref,excluded_image_ids:[]},signal),summary=>{
        checkStable();
        if(summary.count!==count.value||summary.count!==baseline.count)throw new Error('配置或素材范围已变化，请重新核对。');
        if(summary.repository_revision!==baseline.repository_revision)
          throw new Error(restored?'继承的素材范围版本已变化，请返回素材库重新全选。':'已冻结基线版本已变化，请刷新当前筛选并重新核对。');
        finalReceipt.value=baseline as AiSelectionReceipt;
        scopeCount.value=summary.count;scopeRevision.value=summary.repository_revision;stateCounts.value=summary.state_counts;
        confirmed.value=build(baseline.selection_ref);step.value=3;
      });
      return;
    }
    if(baseline&&!legacyFrozen.value){
      const request=nextEditedRequest();
      if(!request)throw new Error('当前素材范围尚未形成可核对的增量。');
      const token=finalToken();
      const journal:AiEditedSelectionJournal={version:1,kind:'edited',operation:'edited',
        request_id:request.request_id,project_id:projectId,actor_key:actorKey,
        expected_repository_revision:request.expected_repository_revision,expected_count:count.value,
        created_at:Date.now(),previous_ref:request.previous_ref,added_image_ids:[...(request.added_image_ids||[])],
        excluded_image_ids:[...(request.excluded_image_ids||[])],selection_version:selectionVersion.value,
        baseline:baseline as AiSelectionReceipt,configuration:editedJournalSnapshot(),reference_ids:[...referenceIds.value]};
      await reads.run('summary',async signal=>{
        saveAiSelectionJournal(journal);
        pendingEdit.value=journal;
        let receipt:AiSelectionReceipt;
        try{
          receipt=await freezeAiMaterialsEdited(projectId,request,signal);
        }catch(cause){
          if(signal.aborted)throw cause;
          if(isDefiniteAiSelectionRejection(cause)){
            try{clearAiSelectionJournal('edited',projectId,request.request_id);pendingEdit.value=undefined;invalidateEditedDraft()}
            catch(clearCause){throw clearCause}
            throw cause;
          }
          try{
            receipt=await readAiSelectionReceipt(projectId,request.request_id,signal);
          }catch(readCause){
            if((readCause as {httpStatus?:number}).httpStatus===404)
              throw new Error('冻结结果待核对：暂未找到原冻结回执，原请求仍保留；请稍后再次“核对原冻结”。');
            throw readCause;
          }
        }
        if(!acceptsFinalReceipt(receipt,token)||!editedJournalMatchesReceipt(journal,receipt))
          throw new Error('素材范围回执与当前编辑不匹配，未应用；原请求仍待核对。');
        return receipt;
      },receipt=>{
        checkStable();
        if(receipt.count!==count.value||receipt.previous_ref!==baseline.selection_ref
          ||receipt.repository_revision!==request.expected_repository_revision||!editedSnapshotMatches(journal))
          throw new Error('素材范围回执与当前核对范围不一致，请重新核对。');
        clearAiSelectionJournal('edited',projectId,journal.request_id);
        pendingEdit.value=undefined;
        finalReceipt.value=receipt;
        scopeCount.value=receipt.count;scopeRevision.value=receipt.repository_revision;stateCounts.value=receipt.state_counts;
        confirmed.value=build(receipt.selection_ref);step.value=3;
      });
      return;
    }
    const selection=materials.input();
    await reads.run('summary',signal=>summarizeAiMaterials(projectId,selection,signal),summary=>{
      checkStable();
      if(summary.count!==count.value||summary.count<1)throw new Error('配置或素材范围已变化，请重新核对。');
      scopeCount.value=summary.count;scopeRevision.value=summary.repository_revision;stateCounts.value=summary.state_counts;
      confirmed.value=build();step.value=3;
    });
  }catch(cause){error.value=browseError(cause)}
}
async function create(){
  if(configLocked.value||handoffMissing.value||!confirmed.value||scopeBusy.value||reads.busy.summary||reads.busy.preview||selectionPending.value)return;
  readJournal();
  if(configLocked.value)return;
  error.value='';
  let id='';
  let sent=false;
  submitting.value=true;
  try{
    await verifyActor();
    const current=build(confirmed.value.selection_ref);
    if(JSON.stringify(current)!==JSON.stringify(confirmed.value))throw new Error('配置已变化，请重新核对。');
    if(current.selection_ref){
      const checked=await summarizeAiMaterials(projectId,materials.input(),controller.signal);
      if(checked.count!==scopeCount.value||checked.repository_revision!==scopeRevision.value){
        confirmed.value=undefined;finalReceipt.value=undefined;throw new Error('素材已变化，请重新核对范围。');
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
      confirmed.value=undefined;finalReceipt.value=undefined;
      error.value=browseError(cause);
    }else if(!pending.value)error.value=sent?'创建结果待核对，请读取原请求回执。':browseError(cause);
  }finally{submitting.value=false}
}
function runPreview(){
  if(configLocked.value||reads.busy.preview||!previewId.value)return;
  error.value='';preview.value=undefined;
  try{
    const body=previewBody(),id=previewId.value;
    void reads.run('preview',async signal=>{
      await verifyActor();
      if(!body.source_batch_id&&!materials.isSelected(id))throw new Error('请选择本次任务中的一张素材试跑。');
      if(signal.aborted)throw new DOMException('已取消','AbortError');
      return previewAiImage(projectId,body,id,signal);
    },result=>{preview.value=result});
  }catch(cause){error.value=browseError(cause)}
}
const previewImage=computed(()=>preview.value?{...preview.value.image,
  content_url:`/api/v61/projects/${encodeURIComponent(projectId)}/materials/${encodeURIComponent(preview.value.image.id)}/content`}:undefined);
watch([()=>JSON.stringify(configured),frozen,count,excluded,selected,selectionVersion,batch,referenceIds,previewId],()=>{
  trialOpen.value=false;
  confirmed.value=undefined;finalReceipt.value=undefined;scopeCount.value=undefined;stateCounts.value=undefined;
  reads.cancel('summary');reads.cancel('preview');reads.cancel('prompt');preview.value=undefined;promptText.value='';
});
const snapshot=computed<AiAnnotationCreateSnapshot>(()=>({
  projectId,step:step.value,taskName:configured.name,modelName:selectedModel.value?.name||selectedModel.value?.model_name,
  providerName:selectedModel.value?.provider_adapter||selectedModel.value?.provider_type,
  inferenceProtocol:selectedModel.value?(dedicated.value?'wevisone_detection':'generic_prompt'):'unknown',
  selectedCount:batch.value?undefined:count.value,confirmedCount:confirmedTotal.value,frozenCount:frozen.value?.count,
  addedCount:frozen.value?selected.value.size:undefined,
  excludedCount:excluded.value.size,labelCodes:configured.labels,threshold:configured.threshold,referenceCount:dedicated.value?0:referenceIds.value.size,
  busy:submitting.value||recovering.value||selectionRecovering.value,loading:restorePending.value||scopeBusy.value||!!reads.busy.inputs,confirmationReady:!!confirmed.value,
  selectionPending:selectionPending.value,
  error:error.value||journalProblem.value||scopeError.value||pendingFilterProblem.value||pendingEditedProblem.value||reads.errors.inputs||reads.errors.summary||reads.errors.preview,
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
defineExpose({hasActiveWork:()=>submitting.value||recovering.value||!!pending.value||selectionPending.value});
function beforeLeave(event:Event){if(submitting.value)event.preventDefault();}
function stableJson(value:unknown){
  return JSON.stringify(value,(_,item)=>item&&typeof item==='object'&&!Array.isArray(item)
    ?Object.fromEntries(Object.entries(item).sort()):item);
}
async function verifyInheritedReceipt(){
  if(restored?.kind!=='v61'||!restoredV61)return;
  const expected=restoredV61.frozen;
  try{
    await verifyActor();
    if(controller.signal.aborted)return;
    const checked=await readAiSelectionReceipt(projectId,expected.request_id,controller.signal);
    if(checked.project_id!==projectId||checked.request_id!==expected.request_id
      ||checked.selection_ref!==expected.selection_ref||checked.mode!=='filtered'
      ||checked.version!==expected.version||checked.request_type!==expected.request_type
      ||checked.repository_revision!==expected.repository_revision||checked.count!==expected.count
      ||checked.sha256!==expected.sha256||checked.excluded_count!==expected.excluded_count
      ||checked.effective_count!==expected.effective_count
      ||stableJson(checked.state_counts)!==stableJson(expected.state_counts)
      ||stableJson(checked.filters)!==stableJson(expected.filters))
      throw new Error('继承的冻结回执与服务端原回执不一致，请返回素材库重新进入。');
    if(controller.signal.aborted)return;
    restoreError.value='';restorePending.value=false;
    rememberVerifiedSelectionReceipt(projectId,expected.selection_ref);
    loadMaterials();
  }catch(cause){
    if(controller.signal.aborted)return;
    restorePending.value=false;
    restoreError.value=browseError(cause);
    handoffMissing.value=true;
    materials.clear();
  }
}
function resumeWithoutInherited(){
  handoffMissing.value=false;restoreError.value='';
  if(!page.value&&!configLocked.value)loadMaterials();
}
onMounted(()=>{
  readJournal();if(pending.value)step.value=3;
  window.addEventListener('storage',journalChanged);
  window.addEventListener('workspace-before-leave',beforeLeave);
  void loadInputs();
  if(inheritedNeedsRead)void verifyInheritedReceipt();
  else if(!configLocked.value)loadMaterials();
});
onBeforeUnmount(()=>{window.removeEventListener('storage',journalChanged);window.removeEventListener('workspace-before-leave',beforeLeave);controller.abort()});
</script>

<template>
  <AiAnnotationCreate standalone :dialog-mode="props.dialogMode" :context="context">
    <template #materials>
      <el-alert v-if="restorePending" title="正在核对继承的 v61 冻结回执…" type="info" :closable="false"/>
      <el-alert v-else-if="handoffMissing" :title="restoreError||'无法读取原已选范围，请返回素材库重新进入。'" type="warning" :closable="false"/>
      <p v-else-if="fromSelected">已从素材库带入 {{ initialIds.length }} 张已选素材。筛选只改变浏览范围。</p>
      <p v-else-if="fromFrozen&&frozen">已继承素材库冻结范围及排除项。查询只改变浏览范围。</p>
      <p v-else-if="route.query.material_scope==='filters'">已带入素材库筛选条件，请选择本次任务素材。</p>
      <p v-if="count||excluded.size||frozen" class="create-scope-summary" role="status">
        已选 {{count}} 张
        <template v-if="frozen"> · 已排除 {{excluded.size}} 张 · <template v-if="finalReceipt">已冻结 {{finalReceipt.count}} 张（服务端回执）</template><template v-else>已冻结基线 {{frozen.count}} 张（原回执）</template></template>
        <template v-if="selected.size"> · 已明确追加 {{selected.size}} 张</template>
        <template v-if="page"> · 当前页 {{page.items.length}} / 共 {{page.total}} 张</template>
      </p>
      <el-button v-if="handoffMissing" @click="resumeWithoutInherited">按当前筛选条件重新选择</el-button>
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
      <p v-else-if="!canFreeze">{{ freezeBlockReason }}</p>
      <div class="create-actions material-scope-actions" role="group" aria-label="素材范围操作">
        <el-button :disabled="configLocked||scopeBusy||!page?.items.length||!!batch" @click="materials.selectPage">选本页</el-button>
        <el-button :disabled="configLocked||scopeBusy||!page?.items.length||!!batch" @click="materials.unselectPage">取消本页</el-button>
        <el-button :disabled="configLocked||scopeBusy||!page?.total||!canFreeze||!!batch" @click="freezeSelection">冻结全部筛选结果</el-button>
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
    <template #recovery>
      <div v-if="selectionPending" class="create-message pending" role="status">
        <strong>冻结结果待核对</strong>
        <p>原请求 {{ pendingSelectionId }}；只按原身份读取回执，未重新发送冻结请求。</p>
      </div>
    </template>
    <template #configuration>
      <div class="create-fields create-config-fields">
        <label>任务名称<el-input v-model="configured.name" :disabled="configLocked"/></label>
        <label>置信度阈值<el-input-number v-model="configured.threshold" :min="0" :max="1" :step="0.05" :disabled="configLocked"/></label>
        <label v-if="!dedicated">提示词模板<el-select v-model="configured.template" aria-label="提示词模板" clearable placeholder="使用模型默认提示词" :disabled="configLocked" @change="chooseTemplate">
          <el-option v-for="item in templates" :key="item.id" :label="`${item.name} · v${item.version||1}`" :value="item.id"/>
        </el-select></label>
        <el-checkbox v-model="configured.overwrite" :disabled="configLocked">允许为已有标注素材生成候选</el-checkbox>
      </div>
      <p v-if="!dedicated&&selectedTemplateSummary" class="template-binding">{{ selectedTemplateSummary }}</p>
      <section class="choice-section" aria-label="选择模型">
        <header class="choice-heading"><div><h4>选择模型</h4><p>单选。默认模型标记来自当前模型配置。</p></div><span>{{ selectedModel?.name||selectedModel?.model_name||'尚未选择' }}</span></header>
        <el-input v-model="modelSearch" class="choice-search" aria-label="搜索模型" placeholder="搜索模型名称或类型" clearable :disabled="configLocked"/>
        <div class="model-choice-grid" role="radiogroup" aria-label="视觉模型">
          <button v-for="item in filteredModels" :key="item.id" type="button" role="radio" :aria-checked="configured.model===item.id"
            :data-model-id="item.id" :tabindex="modelKeyboardCurrent===item.id?0:-1"
            :aria-label="item.name||item.model_name||item.id" :class="['model-choice',{selected:configured.model===item.id}]" :disabled="configLocked" @click="chooseModel(item.id)"
            @keydown.left.prevent="moveModelRadio($event,-1)" @keydown.up.prevent="moveModelRadio($event,-1)"
            @keydown.right.prevent="moveModelRadio($event,1)" @keydown.down.prevent="moveModelRadio($event,1)">
            <span class="choice-radio" aria-hidden="true">{{ configured.model===item.id?'●':'○' }}</span>
            <span class="model-choice-copy">
              <strong>{{ item.name||item.model_name||item.id }}</strong>
              <small>{{ item.model_name||'模型名称未提供' }} · {{ modelTypeLabel(item) }}</small>
              <small class="provider-code">{{ modelProviderCode(item) }}</small>
            </span>
            <el-tag v-if="item.default_for_annotation" type="primary" effect="plain" size="small">默认</el-tag>
          </button>
          <p v-if="!filteredModels.length" class="choice-empty">{{ modelSearch.trim()?'没有匹配的模型':'当前没有可用模型' }}</p>
        </div>
      </section>
      <section class="choice-section" aria-label="审核标签">
        <header class="choice-heading"><div><h4>审核标签</h4><p>从项目正式标签库选择，可多选。</p></div><span>已选 {{ configured.labels.length }} / 100</span></header>
        <el-input v-model="labelSearch" class="choice-search" aria-label="搜索标签" placeholder="搜索标签名称或 code" clearable :disabled="configLocked"/>
        <div class="label-choice-grid" role="group" aria-label="审核标签">
          <button v-for="item in filteredLabels" :key="item.code" type="button" :aria-pressed="configured.labels.includes(item.code)"
            :class="['label-choice',{selected:configured.labels.includes(item.code)}]"
            :disabled="configLocked||(!configured.labels.includes(item.code)&&configured.labels.length>=100)" @click="toggleLabel(item.code)">
            <span class="choice-check" aria-hidden="true">{{ configured.labels.includes(item.code)?'✓':'+' }}</span>
            <span class="label-choice-copy"><strong>{{ item.display_name||item.code }}</strong><code>{{ item.code }}</code></span>
          </button>
          <p v-if="!filteredLabels.length" class="choice-empty">{{ labelSearch.trim()?'没有匹配的标签':'项目尚未维护正式标签' }}</p>
        </div>
      </section>
      <el-button v-if="reads.errors.inputs" :disabled="configLocked" @click="loadInputs">重试配置读取</el-button>
    </template>
    <template #advanced>
      <details v-if="!dedicated" class="advanced-prompt">
        <summary>提示词和业务要求</summary>
        <div class="prompt-heading"><span>提示词覆盖</span><el-button class="workspace-action-ghost" :disabled="configLocked||!configured.prompt" @click="configured.prompt=''">恢复默认提示词</el-button></div>
        <label><el-input v-model="configured.prompt" aria-label="提示词覆盖" type="textarea" :rows="4" maxlength="12000" :placeholder="defaultPrompt||'使用默认提示词'" :disabled="configLocked"/></label>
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
        <template v-if="selectionPending">
          <el-button :disabled="step===1||selectionRecovering||scopeBusy" @click="previousStep">上一步</el-button>
          <el-button type="primary" :loading="selectionRecovering||scopeBusy" :disabled="submitting||recovering||!!pending" @click="verifyPendingSelection">核对原冻结</el-button>
          <el-button :disabled="submitting||recovering||selectionRecovering||scopeBusy" @click="discardPendingSelection">放弃原冻结</el-button>
          <el-button :disabled="submitting||recovering||selectionRecovering" @click="cancelCreate">取消</el-button>
        </template>
        <template v-else-if="journalProblem">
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
.create-config-fields{grid-template-columns:minmax(210px,1.4fr) minmax(150px,.7fr) minmax(190px,1fr);align-items:end}
.create-config-fields>.el-checkbox{grid-column:1/-1;min-height:36px;margin:0;display:flex;align-items:center}
.template-binding{margin:8px 0 0;color:var(--ui-text-secondary);font-size:12px;line-height:1.5;overflow-wrap:anywhere}
.choice-section{display:grid;gap:10px;min-inline-size:0;margin-top:14px;padding-top:14px;border-top:1px solid var(--ui-border-soft)}
.choice-heading{display:flex;align-items:flex-start;justify-content:space-between;gap:10px;flex-wrap:wrap}
.choice-heading h4{margin:0;font-size:14px;color:var(--ui-text)}
.choice-heading p{margin:3px 0 0;color:var(--ui-text-secondary);font-size:12px}
.choice-heading>span{color:var(--ui-text-secondary);font-size:12px}
.choice-search{max-inline-size:320px}
.model-choice-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,230px),1fr));gap:8px}
.model-choice,.label-choice{display:flex;align-items:flex-start;gap:8px;min-inline-size:0;border:1px solid var(--ui-border);border-radius:var(--ui-radius-control);background:var(--ui-surface);color:var(--ui-text);font:inherit;text-align:left;cursor:pointer;transition:border-color var(--ui-motion-fast) var(--ui-ease),background-color var(--ui-motion-fast) var(--ui-ease)}
.model-choice{min-block-size:82px;padding:10px;width:100%}
.model-choice:hover:not(:disabled),.label-choice:hover:not(:disabled){border-color:var(--ui-shell-selected-border);background:var(--ui-action-neutral-hover)}
.model-choice.selected,.label-choice.selected{border-color:var(--ui-primary);background:var(--ui-primary-soft);box-shadow:0 0 0 1px var(--ui-primary)}
.model-choice:focus-visible,.label-choice:focus-visible{outline:2px solid var(--ui-focus);outline-offset:2px}
.model-choice:disabled,.label-choice:disabled{opacity:.55;cursor:not-allowed}
.choice-radio,.choice-check{display:inline-grid;place-items:center;flex:none;inline-size:22px;block-size:22px;border-radius:50%;color:var(--ui-primary-strong);font-size:12px;font-weight:700}
.choice-check{border-radius:6px;background:var(--ui-surface-muted)}
.model-choice.selected .choice-radio{background:var(--ui-primary-soft)}
.label-choice.selected .choice-check{background:var(--ui-primary);color:#fff}
.model-choice-copy,.label-choice-copy{display:grid;gap:2px;min-width:0;flex:1 1 auto}
.model-choice-copy strong,.label-choice-copy strong{font-size:13px;line-height:1.4;overflow-wrap:anywhere}
.model-choice-copy small{color:var(--ui-text-secondary);font-size:11.5px;line-height:1.4;overflow-wrap:anywhere}
.model-choice-copy .provider-code{font-family:var(--ui-font-code);font-size:10.5px}
.model-choice>.el-tag{flex:none;margin:0;justify-self:end}
.label-choice-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,154px),1fr));gap:8px;max-block-size:280px;overflow:auto;padding:2px}
.label-choice{min-block-size:48px;padding:8px 9px;width:100%}
.label-choice-copy code{color:var(--ui-text-secondary);font-size:11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.choice-empty{grid-column:1/-1;margin:6px 0;color:var(--ui-text-secondary);font-size:12px}
.prompt-heading{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-top:10px;font-size:13px;font-weight:600}
.prompt-heading .el-button{margin:0;--workspace-action-height:28px;font-size:12px}
.advanced-prompt label{margin-top:0}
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
@media(max-width:1000px){.create-config-fields{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:600px){.create-footer-scope{flex-basis:100%;margin-inline-end:0}.create-config-fields{grid-template-columns:minmax(0,1fr)}.choice-search{max-inline-size:none}}
</style>
