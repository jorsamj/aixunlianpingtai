<script setup lang="ts">
import {computed,nextTick,reactive,ref,shallowRef,onBeforeUnmount,useId,watch} from 'vue';
import {useRoute,useRouter} from 'vue-router';
import type {ButtonInstance} from 'element-plus';
import {Cpu, Files, Search, Setting} from '@element-plus/icons-vue';
import {request} from './http';
import {readWorkspaceSession,useWorkspace,workspaceActorKey} from './main';
import {trainingBrowserScope} from './training-browser-scope';
import TrainingMaterials from './TrainingMaterials.vue';
import ModelTransferPlan from './ModelTransferPlan.vue';
import TrainingAdvancedLabels from './TrainingAdvancedLabels.vue';
import TrainingHistoricalMaterials from './TrainingHistoricalMaterials.vue';
import TrainingCreationConfirmation from './TrainingCreationConfirmation.vue';
import TrainingAlgorithmPicker from './TrainingAlgorithmPicker.vue';
import {previewMatchesOutputLabels,type AdvancedOutputLabel,type TransferPreview} from './training-output-labels';
import {removeResolvedTrainingMaterials} from '../../../static/modules/training-material-summary-runtime.js';
import {createTrainingDraft,trainingConfigurationDefaults,trainingInheritedDefaults,trainingInheritedActual,trainingDraftToRequest,normalizeTrainingImgszSource,trainingImgszSourceLabel} from '../../../static/modules/training-draft.js';
import {trainingModePreset,trainingModePresetFrom,buildTrainingStartPayload,validateTrainingDevice,trainingEffectiveImgsz} from '../../../static/modules/training-submit.js';
import * as trainingApi from './training-api';
import {localizedReason,verificationReasonText,verificationStatusLabel} from './verification-reasons';
import {isDigest,readIteration,readTrainingSource,type IterationSource} from '../api/training-iteration';
const props=defineProps<{embedded?:boolean;algorithm?:string}>();
const emit=defineEmits<{algorithm:[id:string];created:[id:string];viewTask:[id:string];cancel:[]}>();
const step=ref(1);
const stepHeading=ref<HTMLElement>();
const creationScroll=ref<HTMLElement>();
const formId=useId();
const steps=['数据与模型','训练方案','确认创建'];
function changeStep(next:number){
 if(next<1||next>3||busy.value)return;
 if(next>step.value){
  const blocker=splitPercentError.value;
  if(blocker){error.value=blocker;return;}
 }
 step.value=next;
 void nextTick(()=>{
  stepHeading.value?.focus();
  if(creationScroll.value)creationScroll.value.scrollTop=0;
 });
}
const router=useRouter();
const route=useRoute(),projectId=String(route.params.projectId),algorithmId=String(props.algorithm??(route.params.algorithmId||route.query.algorithm||''));
const workspace=useWorkspace();
const actorKey=workspace.actorKey;
const projectDisplayName=computed(()=>workspace.projects?.find((row:any)=>String(row.id)===projectId)?.name||projectId);
const sourceQuery=(key:string)=>typeof route.query[key]==='string'?String(route.query[key]):'';
const requestedSource=sourceQuery('source_version')||sourceQuery('action')||sourceQuery('evaluation')||sourceQuery('supplement');
const source:IterationSource|undefined=requestedSource?{projectId,algorithmId,versionId:sourceQuery('source_version'),
 actionId:sourceQuery('action'),evaluationId:sourceQuery('evaluation'),candidateSetId:sourceQuery('supplement')}:undefined;
const receiptScope=trainingBrowserScope(actorKey,projectId,algorithmId,source);
const legacyReceiptScope=JSON.stringify(source
  ? [workspace.username,projectId,algorithmId,source.actionId,source.candidateSetId]
  : [workspace.username,projectId,algorithmId]);
const legacyReceiptWarning=ref(false);
const hasCurrentReceipt=ref(false);
const legacyReceipt=ref<{raw:string;key:string;receipt:{projectId:string;algorithmId:string;taskId:string}}|null>(null);
const legacyState=ref<'idle'|'checking'|'created'|'released'|'deleted'|'not_created'|'in_progress'|'unknown'|'invalid'>('idle');
const legacyMessage=ref('');
const legacyDecision=ref<any>(null);
const legacyBlocking=computed(()=>legacyReceiptWarning.value&&!hasCurrentReceipt.value&&
  !['created','released','deleted'].includes(legacyState.value));
const legacyClearable=computed(()=>['created','released','deleted'].includes(legacyState.value)&&
  legacyDecision.value?.canClearPending===true);
function readLegacyTrainingReceipt(){
  legacyReceiptWarning.value=false;legacyReceipt.value=null;legacyState.value='idle';legacyMessage.value='';
  legacyDecision.value=null;
  const key='training-create-pending:'+legacyReceiptScope;
  let raw:string|null=null;
  try{raw=sessionStorage.getItem(key)}catch{
    legacyReceiptWarning.value=true;legacyState.value='invalid';
    legacyMessage.value='无法读取历史训练回执，已保持安全阻断。';return;
  }
  if(raw===null)return;
  legacyReceiptWarning.value=true;
  try{
    const value=JSON.parse(raw) as Record<string,unknown>|null;
    if(!value||value.projectId!==projectId||value.algorithmId!==algorithmId||
      typeof value.taskId!=='string'||!/^train_[A-Za-z0-9]+$/.test(value.taskId))throw new Error();
    legacyReceipt.value={raw,key,receipt:{projectId,algorithmId,taskId:value.taskId}};
    legacyMessage.value='检测到旧版本训练回执；请先只读核对原任务，再决定是否清除已确认结束的本地旧回执。';
  }catch{
    legacyState.value='invalid';
    legacyMessage.value='历史训练回执已损坏或身份不完整，已保留原记录；不会覆盖或删除。';
  }
}
async function checkLegacyTrainingReceipt(){
  const legacy=legacyReceipt.value;
  if(!legacy||legacyState.value==='checking')return;
  legacyState.value='checking';legacyMessage.value='';legacyDecision.value=null;
  try{
    const decision=await trainingApi.inspectLegacyTrainingReceipt(projectId,legacy.receipt,controller.signal);
    if(controller.signal.aborted)return;
    if(sessionStorage.getItem(legacy.key)!==legacy.raw)throw new Error('历史回执已变化，请重新核对');
    legacyDecision.value=decision;
    const state=String(decision.state||'unknown');
    legacyState.value=(['created','released','deleted','not_created','in_progress','unknown'].includes(state)?state:'unknown') as any;
    if(state==='created'){
      legacyMessage.value='已核对到原训练任务，可查看原任务；确认后可清除该本地旧回执。';
    }else if(state==='released'||state==='deleted'){
      legacyMessage.value=decision.message||'原申请已正式结束，可确认后清除该本地旧回执。';
    }else if(state==='not_created'){
      legacyMessage.value='原训练任务尚未创建；历史回执缺少服务端申请人归属，不提供自动释放或清除，请保留并核对。';
    }else{
      legacyMessage.value=decision.message||'原申请仍在处理或结果未知，已保留原回执，请稍后重新检查。';
    }
  }catch(cause){
    if(controller.signal.aborted)return;
    legacyState.value='unknown';
    legacyMessage.value=`核对失败：${(cause as Error)?.message||'读取失败'}。原历史回执已保留。`;
  }
}
function clearLegacyTrainingReceipt(){
  const legacy=legacyReceipt.value;
  if(!legacy||!legacyClearable.value)return;
  try{
    if(sessionStorage.getItem(legacy.key)!==legacy.raw)throw new Error();
    sessionStorage.removeItem(legacy.key);
    if(sessionStorage.getItem(legacy.key)!==null)throw new Error();
    legacyReceiptWarning.value=false;legacyReceipt.value=null;legacyState.value='idle';
    legacyDecision.value=null;legacyMessage.value='已清除已确认原任务的本地旧训练回执。';
  }catch{legacyMessage.value='旧回执未清除成功，请刷新后重新核对。'}
}
const choosingAlgorithm=ref(!algorithmId);
function switchAlgorithm(id:string){if(props.embedded){emit('algorithm',id);return;}void router.push({path:`/projects/${encodeURIComponent(projectId)}/training/create`,query:{algorithm:id}});}
const controller=new AbortController();
const pickerApply=shallowRef<AbortController|null>(null),pickerError=ref('');
onBeforeUnmount(()=>{controller.abort();pickerApply.value?.abort()});
const asset=ref<any>(null),targets=ref<any[]>([]),devices=ref<any[]>([]),targetId=ref(''),engineKey=ref(''),busy=ref(false),error=ref(''),notice=ref(''),ready=ref(false),picker=ref<'train'|'test'|'negative'|'robustness'|null>(null),taskId=ref(''),stage=ref('idle'),result=ref<any>(null);
type DeviceLoadState='idle'|'loading'|'ready'|'failed'|'unavailable';
type RegionLoadState='idle'|'loading'|'ready'|'failed';
const deviceState=ref<DeviceLoadState>('idle'),deviceError=ref('');
const assetState=ref<RegionLoadState>('idle'),assetError=ref('');
const baseState=ref<RegionLoadState>('idle'),baseError=ref('');
const optionsState=ref<RegionLoadState>('idle'),optionsError=ref('');
const benchmarkState=ref<RegionLoadState>('idle');
const sourceState=ref<RegionLoadState>('idle'),sourceError=ref('');
let deviceRequestEpoch=0;
let formInitializedEpoch=0;
const draft=reactive(createTrainingDraft({algorithmId})),train=ref<any>({ids:[],count:0}),test=ref<any>({ids:[],count:0}),labels=ref<string[]>([]);
type PickerSelection={ids:string[];count:number;reference?:string;summary?:any;revision?:any;positiveReference?:string;positiveCount?:number};
const positive=ref<PickerSelection>({ids:[],count:0}),negative=ref<PickerSelection>({ids:[],count:0});
const historicalEvidence=ref<{versionId:string;taskId:string;snapshotId:string;count:number;positiveRef:string}|null>(null);
const poolEvidence=ref<Awaited<ReturnType<typeof trainingApi.previewTrainingNegatives>>|null>(null);
const pretrainedBases=ref<any[]>([]);
const baseResolution=ref<any>(null),confirmedBaseIdentity=ref<trainingApi.TrainingBaseIdentity|null>(null),baseBlocked=ref<{code:string;message:string;solution:string}|null>(null),baseMode=ref<"authoritative"|"blocked"|"mother">("mother"),serverPresets=ref<any>(null);
const creationBase=computed<any>(()=>baseResolution.value?.creation_base||null);
const draftScope=computed(()=>JSON.stringify([receiptScope,creationBase.value?.version_id||'']));
const draftStorageKey=computed(()=>'native-training:'+draftScope.value);
const unionStorageKey=computed(()=>'training-selection-union:'+draftScope.value);
const splitPercentStorageKey=computed(()=>'native-training-split-percentages:'+draftScope.value);
const DEFAULT_SPLIT_PERCENT=20;
type SplitPercentMemory={validationPercent:number|null;experimentPercent:number|null};
let splitPercentMemory:SplitPercentMemory={validationPercent:null,experimentPercent:null};
function validSplitPercent(value:unknown):number|null{
 if(value===null||value===undefined||value==='')return null;
 const parsed=Number(value);
 return Number.isFinite(parsed)&&parsed>0&&parsed<100?parsed:null;
}
function loadSplitPercentMemory(){
 try{
  const saved=JSON.parse(sessionStorage.getItem(splitPercentStorageKey.value)||'null');
  splitPercentMemory={validationPercent:validSplitPercent(saved?.validationPercent),experimentPercent:validSplitPercent(saved?.experimentPercent)};
 }catch{splitPercentMemory={validationPercent:null,experimentPercent:null};}
}
function saveSplitPercentMemory(){try{sessionStorage.setItem(splitPercentStorageKey.value,JSON.stringify(splitPercentMemory))}catch{/* The draft itself still works when session storage is unavailable. */}}
function rememberSplitPercents(source:any){
 const validation=validSplitPercent(source?.validationPercent);
 const experiment=validSplitPercent(source?.experimentPercent);
 if(validation!==null)splitPercentMemory.validationPercent=validation;
 if(experiment!==null)splitPercentMemory.experimentPercent=experiment;
 saveSplitPercentMemory();
}
function normalizedSplitPercents(mode:string,source:any){
 const validation=validSplitPercent(source?.validationPercent)??splitPercentMemory.validationPercent??DEFAULT_SPLIT_PERCENT;
 const experiment=validSplitPercent(source?.experimentPercent)??splitPercentMemory.experimentPercent??DEFAULT_SPLIT_PERCENT;
 if(mode==='fixed_zip_train_val_test')return {validationPercent:null,experimentPercent:null};
 if(mode==='independent_test_set')return {validationPercent:validation,experimentPercent:null};
 return {validationPercent:validation,experimentPercent:experiment};
}
function applySplitPercents(source:any,mode=draft.splitMode){
 rememberSplitPercents(source);
 const next=normalizedSplitPercents(mode,source);
 draft.validationPercent=next.validationPercent as any;
 draft.experimentPercent=next.experimentPercent as any;
}
const splitPercentError=computed(()=>{
 if(draft.splitMode==='fixed_zip_train_val_test')return '';
 const validation=validSplitPercent(draft.validationPercent);
 if(validation===null)return 'Val 比例必须大于 0 且小于 100';
 if(draft.splitMode==='random_test_from_training_pool'){
  const experiment=validSplitPercent(draft.experimentPercent);
  if(experiment===null)return 'Test 比例必须大于 0 且小于 100';
  if(validation+experiment>=100)return 'Train 比例必须大于 0；请调整 Val 与 Test 比例（合计须小于 100）';
 }
 return '';
});
let lastSplitPercentBlock='';
watch(splitPercentError,value=>{
 if(value)lastSplitPercentBlock=value;
 else if(error.value&&error.value===lastSplitPercentBlock)error.value='';
});
watch(error,value=>{if(value)notice.value='';});
const testSelectionStorageKey=computed(()=>'native-training-independent-test:'+draftScope.value);
type TestSelectionMemory={ids:string[];reference:string;count:number;revision:any};
let testSelectionMemory:TestSelectionMemory|null=null;
function loadTestSelectionMemory(){
 try{
  const saved=JSON.parse(sessionStorage.getItem(testSelectionStorageKey.value)||'null');
  if(!saved||!Array.isArray(saved.ids)||typeof saved.reference!=='string'||!Number.isFinite(Number(saved.count))||Number(saved.count)<0){testSelectionMemory=null;return;}
  testSelectionMemory={ids:saved.ids.map(String),reference:saved.reference,count:Number(saved.count),revision:saved.revision||null};
 }catch{testSelectionMemory=null;}
}
function saveTestSelectionMemory(){
 try{
  if(testSelectionMemory)sessionStorage.setItem(testSelectionStorageKey.value,JSON.stringify(testSelectionMemory));
  else sessionStorage.removeItem(testSelectionStorageKey.value);
 }catch{}
}
function rememberTestSelection(){
 if(draft.splitMode!=='independent_test_set')return;
 const value=test.value;
 if(value&&(value.count||value.reference||(value.ids&&value.ids.length))){
  testSelectionMemory={ids:[...(value.ids||[])],reference:String(value.reference||''),count:Number(value.count||0),revision:value.revision||null};
 }else testSelectionMemory=null;
 saveTestSelectionMemory();
}
function restoreTestSelectionMemory(){
 if(draft.splitMode!=='independent_test_set'||draft.testMaterialIds.length||draft.testSelectionRef||!testSelectionMemory)return false;
 test.value={ids:[...testSelectionMemory.ids],reference:testSelectionMemory.reference,count:testSelectionMemory.count,revision:testSelectionMemory.revision};
 draft.testMaterialIds=[...testSelectionMemory.ids];
 draft.testSelectionRef=testSelectionMemory.reference;
 draft.testSelectionCount=testSelectionMemory.count;
 return true;
}
async function revalidateRestoredTestSelection(){
 const value=test.value;
 if(draft.splitMode!=='independent_test_set'||!value||(!value.ids?.length&&!value.reference))return;
 const snapshot=JSON.stringify(value);
 try{
  const result=await trainingApi.verifyTrainingSelection(projectId,{
   ...identity.value,role:'test',algorithm_asset_id:algorithmId,
   ...(value.reference?{test_selection_ref:value.reference}:{image_ids:value.ids}),
  },value.revision||{},value.count,controller.signal);
  if(controller.signal.aborted||snapshot!==JSON.stringify(test.value)||draft.splitMode!=='independent_test_set')return;
  test.value={...value,summary:result};
 }catch(cause){
  if(controller.signal.aborted||snapshot!==JSON.stringify(test.value)||draft.splitMode!=='independent_test_set')return;
  test.value={ids:[],count:0};
  draft.testMaterialIds=[];draft.testSelectionRef='';draft.testSelectionCount=0;
  testSelectionMemory=null;saveTestSelectionMemory();
  error.value='原独立 Test 选择复核未通过，请重新选择：'+(cause as Error).message;
 }
}
// A blocked base is a dead end without a way to inspect the real PT/version state,
// so the block points at the owners that can actually diagnose or re-verify it.
const projectRoute=computed(()=>`/app/#/projects/${encodeURIComponent(projectId)}`);
const algorithmsRoute=computed(()=>`${projectRoute.value}/algorithms`);
const environmentsRoute=computed(()=>`${projectRoute.value}/nodes/environments?section=assets`);
const platformIntegrationRoute=computed(()=>`${projectRoute.value}/platform-integration`);
const externalAlgorithm=computed(()=>['EXTERNAL','EXTERNAL_IMPORT'].includes(String(asset.value?.source_type||'').toUpperCase()));
const algorithmHasVersions=computed(()=>Boolean((asset.value?.versions||[]).length));
const latestVersion=computed(()=>baseResolution.value?.latest_version);
const currentVersionName=computed(()=>{
  const id=asset.value?.current_version_id;
  return (asset.value?.versions||[]).find((row:any)=>String(row.id||row.version_id)===String(id))?.version_name||id;
});
const stageLabel=computed(()=>({idle:'草稿',checking:'正在核验',unknown:'创建结果待核验',created:'训练任务已受理'}[stage.value]||stage.value));
const recoveryResult=ref<trainingApi.TrainingCreationRecoveryResult|null>(null);
function recoveryStateLabel(state:string){
 return ({created:'已创建',in_progress:'仍在处理',unknown:'结果待确认',not_created:'未创建（需解除）',released:'已解除',deleted:'已删除'} as Record<string,string>)[state]||state;
}
function applyRecoveryResult(result:trainingApi.TrainingCreationRecoveryResult|null){
 if(!result||result.receiptCurrent===false)return;
 if(result.state==='created'&&result.task){
  recoveryResult.value=result;
  taskId.value=String(result.task.task_id||result.receipt.taskId);
  stage.value='created';
  finalConfirm.value=false;
  error.value='';
  notice.value='';
  return;
 }
 if((result.state==='released'||result.state==='deleted')&&result.canClearPending&&result.receiptCleared){
  recoveryResult.value=null;
  taskId.value='';
  stage.value='idle';
  finalConfirm.value=false;
  error.value='';
  notice.value=result.message||(result.state==='deleted'?'原训练任务已删除，可重新确认创建。':'原创建身份已解除，可重新确认创建。');
  return;
 }
 recoveryResult.value=result;
 stage.value='unknown';
 taskId.value=result.receipt.taskId;
 finalConfirm.value=false;
 error.value=result.state==='deleted'?(result.message||'原训练任务已删除，但相关保护尚未解除'):'';
}
function baseFileName(value:any){
  const raw=String(value||'').trim();
  return raw?raw.split(/[\\/]/).pop()||'':'';
}
const inheritedBaseVersion=computed<any>(()=>{
  const id=String(creationBase.value?.version_id||'');
  return id?(asset.value?.versions||[]).find((row:any)=>String(row.id||row.version_id)===id)||null:null;
});
const inheritedBasePt=computed<any>(()=>{
  const id=String(creationBase.value?.version_id||'');
  return id?pretrainedBases.value.find((row:any)=>String(row.version_id)===id)||null:null;
});
const inheritedBaseFacts=computed(()=>{
  const row=inheritedBaseVersion.value||{},pt=inheritedBasePt.value||{};
  const versionId=String(creationBase.value?.version_id||'');
  const modelFile=externalAlgorithm.value
    ? (baseFileName(row.pretrained_model_path)||baseFileName(row.model_name)||'未取得')
    : (baseFileName(row.stored_path)||String(row.model_name||'')||baseFileName(row.model_path)||'未取得');
  const framework=String(row.pretrained_framework||row.framework||'').trim()||'未取得';
  const task=String(pt.task||row.pretrained_task||row.task||'').trim()||'未取得';
  const status=externalAlgorithm.value
    ? (pt.ready===true?'已就绪':pt.security_status?verificationStatusLabel(pt.security_status):'未取得')
    : (row.training_status?String(row.training_status):row.artifact_verified?'已验证':'未取得');
  return {
    versionId,
    versionLabel:String(row.version_name||versionId||'未取得')+(row.version_no?` · v${row.version_no}`:''),
    modelFile,framework,task,status,
    labels:inheritedLabelCodes.value,
    classCount:inheritedLabelCodes.value.length||Number(pt.class_count||row.class_count||0)||0,
    sha:String(pt.sha256||row.pretrained_sha256||'').trim(),
    weightId:String(pt.source_weight_id||row.pretrained_source_weight_id||'').trim(),
    externalVersionNo:String(row.external_version_no||row.version_no||'').trim(),
    productId:String(row.external_product_id||row.product_id||'').trim(),
    libraryHref:`${algorithmsRoute.value}?algorithm=${encodeURIComponent(algorithmId)}&version=${encodeURIComponent(versionId)}`,
  };
});
const selectedMotherLabel=computed(()=>{
  const reference=String(draft.config.model||'');
  if(!reference)return '';
  const row=motherOptions.value.find((item:any)=>String(item.value||'')===reference);
  return row?String(row.name||row.value||''):'';
});
const baseSummaryLabel=computed(()=>{
  if(baseMode.value==='authoritative')return inheritedBaseFacts.value.versionLabel;
  // A friendly mother-model name leads; the raw asset reference stays available as a
  // separate technical line so the formal identity is never lost.
  return selectedMotherLabel.value||draft.config.model||'尚未选择';
});
const motherOptions=computed(()=>{
  const publicRows=(target.value?.base_models||[]).filter((row:any)=>row.trainable===true&&row.source!=='algorithm_upload');
  const scopedRows=(target.value?.algorithm_base_models||[]).filter((row:any)=>row.trainable===true&&
    row.source==='algorithm_upload'&&row.algorithm_scope?.project_id===projectId&&row.algorithm_scope?.algorithm_id===algorithmId);
  return [...publicRows,...scopedRows];
});
const motherSourceLabel=(row:any)=>row.source==='algorithm_upload'?'算法专属':row.source==='controller_discovery'?'本地检测':row.source==='upload'?'用户上传':row.source==='preinstalled'?'本机预置':'本机资源';
// Inherited label evidence comes from the frozen base version itself; nothing is
// removed just because the current material selection does not cover a class.
const inheritedLabelCodes=computed<string[]>(()=>{
  const id=String(draft.baseVersionId||'');
  if(!id)return [];
  const row=(asset.value?.versions||[]).find((item:any)=>String(item.id||item.version_id||'')===id)||{};
  const schema=(row.label_schema||[]).map((item:any)=>String(item?.code||item?.name||item||'')).filter(Boolean);
  return schema.length?schema:(row.train_labels||[]).map((code:any)=>String(code)).filter(Boolean);
});
const addedLabelCodes=computed(()=>draft.newLabelCodes.filter((code:string)=>!inheritedLabelCodes.value.includes(code)));
const conflictingLabelCodes=computed(()=>draft.newLabelCodes.filter((code:string)=>inheritedLabelCodes.value.includes(code)));
const platformMissingLabelCodes=computed(()=>draft.newLabelCodes.filter((code:string)=>!projectLabels.value.includes(code)));
// Parameter provenance: report only what the platform can actually prove. A
// preset mode is the formal template; in custom mode a value equal to the base
// version default is inherited, otherwise it is the user's own setting.
const inheritedDefaults=computed<any>(()=>trainingInheritedDefaults(asset.value||{}));
// Real parameters recorded by the base version itself; empty means "未取得".
const inheritedActual=computed<Record<string,any>>(()=>trainingInheritedActual(asset.value||{},String(draft.baseVersionId||'')));
function validImageSize(value:unknown){const size=typeof value==='string'&&value.trim()===''?Number.NaN:Number(value);return Number.isInteger(size)&&size>=32&&size<=4096;}
const target=computed(()=>targets.value.find(row=>String(row.id)===targetId.value)),engine=computed(()=>target.value?.algorithms?.find((row:any)=>String(row.key)===engineKey.value)),base=computed(()=>trainingApi.formalTrainingBase(creationBase.value)),preset=computed(()=>trainingModePresetFrom(draft.trainingMode,Boolean(draft.baseVersionId),serverPresets.value));
const imgszSourceKey=computed(()=>normalizeTrainingImgszSource(draft.imgszSource,'default'));
const imgszSourceLabel=computed(()=>ready.value&&optionsState.value==='ready'?trainingImgszSourceLabel(draft.imgszSource):'待确认');
const effectiveImgszState=computed(()=>{
 if(!ready.value||optionsState.value!=='ready')return {pending:true,value:null as number|null,source:imgszSourceKey.value,error:''};
 try{return {pending:false,value:trainingEffectiveImgsz({draft,preset:preset.value,algorithm:engine.value}),source:imgszSourceKey.value,error:''};}
 catch(error){return {pending:false,value:null as number|null,source:imgszSourceKey.value,error:(error as Error).message};}
});
const parameterSources=computed(()=>{
  const custom=draft.trainingMode==='custom',pending=effectiveImgszState.value.pending;
  const origin=(value:any,inherited:any)=>pending?'读取中':(!custom?'平台预设':(inherited!==undefined&&inherited===value?'继承基座':'用户设置'));
  const effectiveEpochs=pending?'待确认':(preset.value?.epochs??draft.config.epochs??(draft.baseVersionId?80:150));
  const effectiveSize=pending?'待确认':(effectiveImgszState.value.value!==null?String(effectiveImgszState.value.value):'无效');
  return [
    {label:'精度',value:pending?'待确认':String(draft.config.precision||'auto'),source:origin(draft.config.precision||'auto',undefined)},
    {label:'AMP',value:pending?'待确认':(draft.config.amp?'开启':'关闭'),source:origin(draft.config.amp,inheritedDefaults.value.amp)},
    {label:'图像尺寸',value:effectiveSize,source:pending?'读取中':imgszSourceLabel.value},
    {label:'Epochs',value:String(effectiveEpochs),source:origin(effectiveEpochs,inheritedDefaults.value.epochs)},
    {label:'基座历史精度',value:String(inheritedActual.value.effective_precision||inheritedActual.value.runtime_precision||inheritedActual.value.precision||'未取得'),source:'继承基座（历史 actual）'},
    {label:'基座历史 epochs',value:String(inheritedActual.value.epochs??'未取得'),source:'继承基座（历史 actual）'},
  ];
});
const trainingModeLabels:Record<string,string>={quick:'快速',full:'完整',complex:'复杂',custom:'自定义'};
const trainingModeOrder=['quick','full','complex','custom'] as const;
const trainingModeDescriptions:Record<string,string>={quick:'适合快速验证训练效果',full:'适合正式训练',complex:'保留更充分的复杂训练配置',custom:'自行调整训练参数'};
function sourceShortLabel(source:string){return source==='user'?'手动':source==='inherited'?'继承':source==='unknown'?'旧草稿':source==='preset'?'方案':'默认';}
const modeCards=computed(()=>trainingModeOrder.map(mode=>{
 const row=mode==='custom'?null:trainingModePresetFrom(mode,Boolean(draft.baseVersionId),serverPresets.value);
 const effective=effectiveImgszState.value;
 let params:string;
 if(effective.pending){
  params=mode==='custom'?'方案参数读取中…':'Epochs / 图像尺寸读取中…';
 }else if(mode==='custom'){
  const overridden=['user','inherited','unknown'].includes(effective.source);
  params=overridden
   ?`可调整 Epochs / 图像尺寸 / 资源参数 · 本次 ${effective.value??'无效'}（${sourceShortLabel(effective.source)}）`
   :'可调整 Epochs / 图像尺寸 / 资源参数';
 }else{
  const defaultSummary=`Epochs ${row?.epochs??'—'} · 图像尺寸 ${row?.imgsz??'—'}${row?.workers!=null?` · Workers ${row.workers}`:''}`;
  const overridden=['user','inherited','unknown'].includes(effective.source);
  params=mode===draft.trainingMode&&overridden
   ?`Epochs ${row?.epochs??'—'} · 默认 ${row?.imgsz??'—'} · 本次 ${effective.value??'无效'}（${sourceShortLabel(effective.source)}）${row?.workers!=null?` · Workers ${row.workers}`:''}`
   :defaultSummary;
 }
 return {mode,label:trainingModeLabels[mode],description:trainingModeDescriptions[mode],params,selected:draft.trainingMode===mode};
}));
function setTrainingMode(mode:string){if(busy.value||draft.trainingMode===mode)return;draft.trainingMode=mode as any;changeMode();}
function setImgszValue(value:number|null|undefined){draft.config.imgsz=value as any;draft.imgszSource='user';}
function resetImgszDefault(){
 const inherited=trainingInheritedDefaults(asset.value||{})?.imgsz;
 const presetSize=validImageSize(preset.value?.imgsz)?Number(preset.value?.imgsz):null;
 if(preset.value&&presetSize!==null){
  draft.imgszSource='preset';draft.config.imgsz=presetSize;
 }else if(validImageSize(inherited)){
  draft.imgszSource='inherited';draft.config.imgsz=Number(inherited);
 }else{
  draft.imgszSource='default';
  draft.config.imgsz=validImageSize(engine.value?.default_imgsz)?Number(engine.value?.default_imgsz):640;
 }
}
const keyParamCards=computed(()=>{
 const row=preset.value,pending=effectiveImgszState.value.pending,imgsz=effectiveImgszState.value;
 const deviceLabel=devices.value.find((item:any)=>String(item.id)===String(draft.resource.device))?.label||draft.resource.device||'自动';
 const imgszValue=pending?'待确认':(imgsz.value!==null?`${imgsz.value} px`:((draft.config.imgsz===null||draft.config.imgsz===undefined||draft.config.imgsz==='')&&imgsz.source==='user'?'未填写（必填）':'无效尺寸'));
 return [
  {label:'Epochs',value:pending?'待确认':(row?.epochs??draft.config.epochs??'待确认'),note:''},
  {label:'图像尺寸',value:imgszValue,note:pending?'读取中':(imgsz.error||imgszSourceLabel.value),invalid:!pending&&imgsz.value===null},
  {label:'Batch',value:pending?'待确认':(draft.resource.batch??(draft.trainingMode==='custom'?'待填写':'自动调度')),note:''},
  {label:'Workers',value:pending?'待确认':(draft.resource.workers??row?.workers??(draft.trainingMode==='custom'?'待填写':'自动调度')),note:''},
  {label:'设备',value:pending?'待确认':deviceLabel,note:''},
  {label:'精度',value:pending?'待确认':(draft.config.precision||'auto'),note:''},
  {label:'早停',value:pending?'待确认':(draft.config.early_stopping_enabled?`启用 · 耐心 ${draft.config.patience??'—'}`:'关闭'),note:''},
 ];
});
// Step 3 confirms the real submitted scope, not a decorative summary: split mode,
// frozen material references, base identity and the common parameters that the
// server will receive.
type ConfirmField=[string,unknown];
const confirmGroups=computed<{title:string;fields:ConfirmField[]}[]>(()=>{
  const splitModeLabels:Record<string,string>={random_test_from_training_pool:'训练池随机 Test',independent_test_set:'独立 Test',fixed_zip_train_val_test:'按 ZIP 来源固定划分'};
  const baseSource=baseMode.value==='authoritative'
    ?(externalAlgorithm.value
      ?`新畅联正式 PT${inheritedBaseFacts.value.weightId?` · 权重 ${inheritedBaseFacts.value.weightId}`:''}${inheritedBaseFacts.value.sha?` · SHA ${inheritedBaseFacts.value.sha.slice(0,12)}…`:''}`
      :`正式继承版本 ${inheritedBaseFacts.value.versionLabel}`)
    :baseMode.value==='mother'?`母模型 ${baseSummaryLabel.value}`:'正式训练基座未通过校验';
  const trainSummary=train.value.summary||{};
  const pendingCount=trainSummary.pending_annotation_count ?? poolEvidence.value?.pending_count;
  const eligibleCount=trainSummary.selection_validation?.eligible_count ?? trainSummary.matched_count;
  const metric=(label:string)=>keyParamCards.value.find(row=>row.label===label)?.value;
  return [
    {title:'算法与训练基座',fields:[
      ['当前项目',projectDisplayName.value],
      ['训练算法',asset.value?.name||algorithmId],
      ['训练类型',draft.baseVersionId?'迭代训练':'首次训练'],
      ['训练基座',baseSummaryLabel.value],
      ['基座来源',baseSource],
      ['训练模式',trainingModeLabels[draft.trainingMode]||draft.trainingMode],
    ]},
    {title:'素材与划分',fields:[
      ['Train 素材',draft.splitMode==='fixed_zip_train_val_test'
        ?`${draft.zipSourceJobIds.length} 个 ZIP 来源`:`${train.value.count} 张`],
      ['正样本数量',`${Number(positive.value.count||0)} 张${positive.value.reference?'（冻结引用）':''}`],
      ['已确认负样本数量',`${Number(negative.value.count||0)} 张`],
      ['待正式核验数量',pendingCount===undefined||pendingCount===null?'以服务端冻结核验为准':`${Number(pendingCount)} 张`],
      ['合并去重后数量',eligibleCount===undefined||eligibleCount===null?`${train.value.count} 张（以服务端正式处理为准）`:`${Number(eligibleCount)} 张`],
      ['正式 GT 标签',draft.newLabelCodes.join('、')||'继承版本合同'],
      ['划分方式',splitModeLabels[draft.splitMode]||draft.splitMode],
      ['Val',draft.splitMode==='fixed_zip_train_val_test'?'按 ZIP 来源固定划分':`${draft.validationPercent}%`],
      ['Test',draft.splitMode==='independent_test_set'?`${test.value.count} 张`
        :draft.splitMode==='random_test_from_training_pool'?`${draft.experimentPercent}%`:'按 ZIP 来源固定划分'],
      ['历史素材策略',draft.history_policy==='include_history'?'包含历史素材':'仅本算法新素材'],
      ['历史素材复用',historicalEvidence.value&&historicalEvidence.value.positiveRef===positive.value.reference?`复用 ${historicalEvidence.value.count} 张（来源任务 ${historicalEvidence.value.taskId}）`:'未复用历史素材'],
      ['固定 Test 基准',draft.benchmarkReuseEnabled?`复用版本 ${benchmark.value?.source_version_id||'当前版本'}`:'不复用'],
      ['素材冻结引用',draft.trainSelectionRef||positive.value.reference||draft.testSelectionRef||''],
    ]},
    {title:'训练参数',fields:[
      ['Epochs',metric('Epochs')],
      ['图像尺寸',`${metric('图像尺寸')||'待确认'}（${imgszSourceLabel.value}）`],
      ['Batch',metric('Batch')],
      ['Workers',metric('Workers')],
      ['精度',metric('精度')],
      ['早停策略',metric('早停')],
    ]},
    {title:'算力与自动转换',fields:[
      ['运行资源',target.value?.name||'尚未选择'],
      ['设备',devices.value.find((row:any)=>String(row.id)===String(draft.resource.device))?.label||draft.resource.device||'自动'],
      ['资源策略',draft.trainingMode==='custom'?'手动资源':'自动调度'],
      ['队列优先级',draft.priority],
      ['自动转换目标',(draft.config.auto_convert_targets||[]).join('、')||'不自动转换'],
    ]},
  ];
});
function motherModelUnavailable(row:any){
  if(target.value?.type==='local'&&target.value.environment_status&&target.value.environment_status!=='AVAILABLE')return '本机训练环境尚不可用';
  if(row.public_mother_eligible===false)return row.public_mother_code==='PUBLIC_ELIGIBILITY_UNREGISTERED'?'未登记为公共母模型，请先登记并核对来源':'未取得公共母模型资格';
  if(row.model_status!=='FOUND'||row.trainable===false)return row.local_usage?.message||row.validation_error||'母模型尚未取得可训练资格';
  return '';
}
function applyCreationBase(resolution:any){
  const creation=resolution?.creation_base;
  if(resolution&&creation?.allowed===true){
    baseBlocked.value=null;
    if(String(creation.version_id||'')){
      baseMode.value='authoritative';
      draft.baseVersionId=String(creation.version_id);
    }else{
      baseMode.value='mother';
      draft.baseVersionId='';
    }
    return;
  }
  baseMode.value='blocked';
  draft.baseVersionId='';
  const reason=String(resolution?.blocked_reason||'');
  const detail=String(resolution?.latest_block_detail||'');
  const text:Record<string,string>={
    LATEST_NOT_TRAINABLE:`最新版本 ${resolution?.latest_version?.version_name||resolution?.latest_version?.version_id||''} 尚未就绪或未通过安全验证，不能自动改用更旧版本或母模型。${detail?'（'+detail+'）':''}`,
    NO_TRAINABLE_VERSION:`已有历史版本，但没有可用于训练的版本。${detail?'（'+detail+'）':''}`,
    VERSION_ORDER_UNKNOWN:'无法确定最新业务版本顺序，请先核对版本号后再创建训练。',
    NO_HISTORY:'该算法尚无可继承的正式版本，且无法确认首次训练准入。',
  };
  baseBlocked.value={
    code:String(creation?.code||'TRAINING_BASE_READ_FAILED'),
    message:text[reason]||String(creation?.message||'无法读取正式训练基座，已阻断训练创建'),
    solution:String(creation?.solution||'请刷新训练创建页；不会回退到旧 PT 或通用母模型。'),
  };
}
const identity=computed(()=>({algorithm_asset_id:algorithmId,base_version_id:draft.baseVersionId,train_labels:draft.newLabelCodes,framework:target.value?.framework||'ultralytics',model:draft.config.model||engine.value?.base_model||'',history_policy:draft.history_policy}));
const transferPreview=ref<TransferPreview|null>(null);
const transferFramework=computed(()=>target.value?.framework==='paddle'?'paddle':'ultralytics');
const effectiveTransferModel=computed(()=>String(draft.config.model||engine.value?.base_model||''));
watch([targetId,engineKey,effectiveTransferModel],()=>{
  if(!ready.value)return;
  draft.config.base_label_mapping=[];
  transferPreview.value=null;
});
const outputLabelScope=computed(()=>JSON.stringify([
  draft.baseVersionId,targetId.value,engineKey.value,transferFramework.value,effectiveTransferModel.value,
  draft.newLabelCodes,draft.config.transfer_strategy||'auto',draft.config.pretrained!==false,
  draft.config.base_label_mapping||[],
]));
const advancedLabels=computed<AdvancedOutputLabel[]>(()=>draft.advancedLabelConfig);
function applyOutputLabels(config:AdvancedOutputLabel[]){
  transferPreview.value=null;
  draft.advancedLabelConfig=config;
}
function requireConfirmedOutputLabels(){
  if(advancedLabels.value.length&&!previewMatchesOutputLabels(transferPreview.value,advancedLabels.value)){
    throw new Error('高级输出标签尚未通过当前模型迁移计划核验，请等待结果或恢复默认。');
  }
}
const numericFields=[['epochs','Epochs'],['imgsz','图像尺寸'],['patience','早停耐心'],['time','最长训练小时'],['lr0','初始学习率'],['lrf','最终学习率系数'],['momentum','动量'],['weight_decay','权重衰减'],['warmup_epochs','预热轮数'],['close_mosaic','关闭 Mosaic 轮数'],['mosaic','Mosaic'],['mixup','MixUp'],['hsv_h','HSV H'],['hsv_s','HSV S'],['hsv_v','HSV V'],['degrees','旋转'],['translate','平移'],['scale','缩放'],['shear','剪切'],['perspective','透视'],['flipud','上下翻转'],['fliplr','左右翻转'],['freeze','冻结层数'],['multi_scale','多尺度'],['save_period','保存周期'],['seed','随机种子'],['val_max_samples','验证样本上限'],['eval_interval','评测间隔'],['continue_threshold','继续阈值'],['stop_threshold','停止阈值']];
const booleanFields=[['early_stopping_enabled','启用早停'],['pretrained','预训练'],['amp','AMP'],['single_cls','单类别'],['rect','矩形训练'],['cos_lr','余弦学习率'],['deterministic','确定性']];
const defaults=trainingConfigurationDefaults(),recommendation=ref<any>(null);
void trainingApi.loadTrainingRecommendation(controller.signal).then(value=>{if(!controller.signal.aborted)recommendation.value=value}).catch(()=>{});
function robustnessMode(){if(draft.robustness_policy.mode==='enabled'){draft.robustness_policy={selection:{mode:'ratio',ratio:20,count:100,image_ids:[]},copies:1,seed:0,presets:['bt601_limited','bt601_full','bt709_limited','bt709_full'],...draft.robustness_policy};}}

function changeMode(){
 const source=normalizeTrainingImgszSource(draft.imgszSource,'default');
 const preserveSource=source==='user'||source==='unknown'||source==='inherited';
 const preserved=draft.config.imgsz;
 const preservedValid=validImageSize(preserved)&&!['',null,undefined].includes(preserved as any);
 Object.assign(draft,createTrainingDraft({...draft,trainingMode:draft.trainingMode}));
 if(preset.value){
  Object.assign(draft.config,trainingInheritedDefaults(asset.value),preset.value);
  if(preserveSource){
   draft.config.imgsz=preserved;
   draft.imgszSource=source;
  }else{
   draft.config.imgsz=Number(preset.value.imgsz)||Number(engine.value?.default_imgsz)||640;
   draft.imgszSource='preset';
  }
 }else{
  if(preserveSource){
   draft.config.imgsz=preserved;
   draft.imgszSource=source;
  }else if(preservedValid){
   draft.config.imgsz=preserved;
   draft.imgszSource=source;
  }else if(validImageSize(trainingInheritedDefaults(asset.value)?.imgsz)){
   draft.config.imgsz=Number(trainingInheritedDefaults(asset.value).imgsz);
   draft.imgszSource='inherited';
  }else{
   draft.config.imgsz=Number(engine.value?.default_imgsz)||640;
   draft.imgszSource='default';
  }
  if(draft.trainingMode==='custom'){
   // 只补空值；用户已填写的数值不做静默改写，非法值由 assertManualResources 明确提示。
   const manual=trainingConfigurationDefaults();
   draft.resource.batch??=manual.batch;
   draft.resource.workers??=manual.workers;
   draft.resource.cache??=manual.cache;
  }
 }
}
const diagnosis=ref<any>(null),diagnosisSelected=ref<string[]>([]),resolvedExclusion=ref<any>(null),exclusionConfirmed=ref(false),diagnosisSignature=ref('');
const previewSignature=ref('');
const fixedSources=ref<any[]>([]),fixedNext=ref<number|null>(0),fixedPreview=ref<any>(null),fixedSignature=ref(''),fixedRequestId=ref(''),projectLabels=ref<string[]>([]);
const fixedRoleRows=computed(()=>[['train','Train'],['validation','Val'],['test','Test']].map(([key,role])=>{const row=fixedPreview.value?.roles?.[key]||{};return {role,total:row.total||0,positive:row.positive||0,negative:row.confirmed_negative||0,pending:row.pending_confirmation||0,ineligible:row.ineligible||0}}));
const fixedScope=computed(()=>({...identity.value,zip_source_job_ids:draft.zipSourceJobIds}));
async function loadFixedSources(){if(fixedNext.value===null)return;try{const r=await trainingApi.fixedZipSources(projectId,fixedNext.value,controller.signal);fixedSources.value.push(...r.items);fixedNext.value=r.next_offset??null}catch(e){error.value=(e as Error).message}}
async function loadProjectLabels(){try{const r=await request<any>(`/api/v12/projects/${encodeURIComponent(projectId)}/labels`,{signal:controller.signal});projectLabels.value=(r.items||[]).map((x:any)=>typeof x==='string'?x:x.code).filter(Boolean)}catch(e){error.value=(e as Error).message}}
async function previewFixed(){busy.value=true;error.value='';try{const signature=JSON.stringify(fixedScope.value);const result=await trainingApi.previewFixedZip(projectId,{...fixedScope.value,review_all_training_backgrounds:backgroundConfirmed.value},controller.signal);if(signature!==JSON.stringify(fixedScope.value))throw new Error('选择已变化，请重新预览');fixedPreview.value=result;fixedSignature.value=signature;const key='fixed-freeze:'+draftScope.value;let saved:any=null;try{saved=JSON.parse(sessionStorage.getItem(key)||'null')}catch{};fixedRequestId.value=saved?.signature===signature&&saved?.digest===result.preview_digest?saved.id:trainingApi.trainingSelectionRequestId();sessionStorage.setItem(key,JSON.stringify({signature,digest:result.preview_digest,id:fixedRequestId.value}));}catch(e){error.value=(e as Error).message}finally{busy.value=false}}

const benchmark=ref<any>(null),backgroundConfirmed=ref(false),negativePreview=ref<any>(null),negativeConfirmed=ref(false),negativeReceipt=ref<string[]>([]),negativeReceiptKey=ref(''),finalConfirm=ref(false),preview=ref<any>(null);
const receiptRecoveryButton=ref<ButtonInstance>();
const backgroundConfirmationScope=ref('');
// A task-level negative receipt is bound to the exact negative member set it was confirmed for.
const negativeReceiptCurrent=computed(()=>negativeReceipt.value.length>0&&negativeReceiptKey.value===negative.value.ids.slice().sort().join(','));
const historicalScopeBlocked=computed(()=>draft.history_policy!=='include_history'&&
  Boolean(positive.value.reference||negative.value.reference||test.value.reference||draft.trainSelectionRef));
watch(()=>JSON.stringify(fixedScope.value),()=>{fixedPreview.value=null;fixedSignature.value='';finalConfirm.value=false});
function sortedScopeIds(values:unknown){
  return [...new Set((Array.isArray(values)?values:[]).map(value=>String(value)))].sort();
}
function selectionScope(value:any){
  if(!value)return null;
  const summary=value.summary;
  return {
    ids:sortedScopeIds(value.ids), count:Number(value.count||0), reference:String(value.reference||''),
    positiveReference:String(value.positiveReference||''), positiveCount:Number(value.positiveCount??0),
    summary:summary?{
      requested_count:Number(summary.requested_count||0), matched_count:Number(summary.matched_count||0),
      eligible_count:Number(summary.eligible_count||0), pending_annotation_count:Number(summary.pending_annotation_count||0),
      selection_reference:summary.selection_reference===true,
      positive_label_codes:sortedScopeIds(summary.positive_label_codes),
      label_counts:Object.fromEntries(Object.entries(summary.label_counts||{}).sort(([left],[right])=>left.localeCompare(right))),
      selection_validation:summary.selection_validation||null,
    }:null,
  };
}
const trainingScopeIdentity=computed(()=>JSON.stringify({
  projectId, algorithmId, algorithmAssetId:asset.value?.id||'', baseMode:baseMode.value,
  baseVersionId:draft.baseVersionId, targetId:targetId.value, engineKey:engineKey.value,
  framework:target.value?.framework||'', motherModel:effectiveTransferModel.value,
  outputLabels:advancedLabels.value, transferStrategy:draft.config.transfer_strategy||'auto',
  transferPretrained:draft.config.pretrained!==false, baseLabelMapping:draft.config.base_label_mapping||[],
  splitMode:draft.splitMode, validationPercent:draft.validationPercent??null,
  experimentPercent:draft.experimentPercent??null, benchmarkReuse:draft.benchmarkReuseEnabled===true,
  historyPolicy:draft.history_policy,
  historicalSource:source?{versionId:source.versionId,evaluationId:source.evaluationId,candidateSetId:source.candidateSetId||''}:null,
  historicalEvidence:historicalEvidence.value,
  targetLabels:sortedScopeIds(draft.newLabelCodes),
  trainIds:sortedScopeIds(draft.materialIds), trainReference:String(draft.trainSelectionRef||''),
  trainCount:Number(draft.trainSelectionCount||0), trainSelection:selectionScope(train.value),
  positiveSelection:selectionScope(positive.value), negativeSelection:selectionScope(negative.value),
  testIds:sortedScopeIds(draft.testMaterialIds), testReference:String(draft.testSelectionRef||''),
  testCount:Number(draft.testSelectionCount||0), testSelection:selectionScope(test.value),
  zipSourceJobIds:sortedScopeIds(draft.zipSourceJobIds),
  duplicateReview:draft.duplicateReview||null, robustness:draft.robustness_policy||null,
}));
function invalidateTrainingScopeConfirmations(){
  backgroundConfirmed.value=false;
  backgroundConfirmationScope.value='';
  negativePreview.value=null;
  negativeConfirmed.value=false;
  poolEvidence.value=null;
  negativeReceipt.value=[];
  negativeReceiptKey.value='';
  diagnosis.value=null;
  diagnosisSignature.value='';
  diagnosisSelected.value=[];
  resolvedExclusion.value=null;
  exclusionConfirmed.value=false;
  finalConfirm.value=false;
  preview.value=null;
  previewSignature.value='';
  fixedPreview.value=null;
  fixedSignature.value='';
  fixedRequestId.value='';
}
function setBackgroundConfirmation(value:boolean|string|number){
  if(Boolean(value)){
    backgroundConfirmationScope.value=trainingScopeIdentity.value;
    backgroundConfirmed.value=true;
  }else{
    backgroundConfirmed.value=false;
    backgroundConfirmationScope.value='';
  }
}
function chooseTarget(){
  engineKey.value=target.value?.algorithms?.[0]?.key||'';
  draft.config.model=baseMode.value==='mother'?motherOptions.value[0]?.value||'':engine.value?.base_model||'';
  if(draft.config.imgsz==null)draft.config.imgsz=engine.value?.default_imgsz||640;
}
type SelectionContext = {
  identity: typeof identity.value;
  revision: trainingApi.TrainingRevision;
  forceReference?: boolean;
  sourceKey?: string;
};
async function mergeSelections(nextPositive:PickerSelection,nextNegative:PickerSelection,context?:SelectionContext,signal=controller.signal){
 if(!context?.forceReference&&!nextNegative.count&&(!nextPositive.reference||!nextPositive.ids.length))return nextPositive;
 const ids=[...new Set([...nextPositive.ids,...nextNegative.ids])];
 const selectionIdentity=context?.identity||identity.value;
 const testImageIds=[...draft.testMaterialIds].sort(),testSelectionRef=draft.testSelectionRef;
 const journalKey=unionStorageKey.value+(context?.sourceKey?':historical-train':'');
 const revision=context?.revision||await trainingApi.trainingMaterialRevision(projectId,algorithmId,signal);
 signal.throwIfAborted();
 let references:Awaited<ReturnType<typeof trainingApi.combineTrainingSelections>>|undefined;
 if(context?.forceReference||nextPositive.reference||nextNegative.reference){
  const scope={...selectionIdentity,train_labels:[...selectionIdentity.train_labels].sort(),
    positive_ref:nextPositive.reference,positive_ids:nextPositive.reference?[]:[...nextPositive.ids].sort(),
    positive_extra_ids:nextPositive.reference?[...nextPositive.ids].sort():[],
    negative_ref:nextNegative.reference,negative_ids:[...nextNegative.ids].sort(),
    test_image_ids:testImageIds,expected_revisions:revision,
    ...(context&&testSelectionRef?{test_selection_ref:testSelectionRef}:{})};
  const key=context?.sourceKey?JSON.stringify([context.sourceKey,scope]):JSON.stringify(scope);
  const previous=JSON.parse(sessionStorage.getItem(journalKey)||'null');
  const id=previous?.key===key?previous.id:trainingApi.trainingSelectionRequestId();
  // Save before POST so a lost response or reload can reuse the server receipt.
  sessionStorage.setItem(journalKey,JSON.stringify({key,id}));
  references=await trainingApi.combineTrainingSelections(projectId,{...scope,request_id:id},signal);
  signal.throwIfAborted();
  if(context&&!references.selection_ref)throw new Error('未获得正式冻结引用，请重新核验。');
 }
 const scope=references?{train_selection_ref:references.selection_ref}:{image_ids:ids};
 const summary=await trainingApi.summarizeTrainingSelection(projectId,{...selectionIdentity,...scope,role:'train',summary_only:true},signal);
 const count=references?.count??ids.length;
 if(summary.matched_count!==count||summary.requested_count!==count||(context&&references&&summary.selection_reference!==true)){
  throw new Error('合并素材数量或冻结证据已变化，请重新选择');
 }
 return {ids:references?[]:ids,reference:references?.selection_ref,count,summary,revision,
   positiveReference:references?.positive_selection_ref,
   positiveCount:references?.positive_count};
}
async function applyHistoricalTrain(selection:trainingApi.HistoricalTrainPick){
 if(busy.value||historicalScopeBlocked.value||selection.versionId!==draft.baseVersionId){
  throw new Error('当前训练范围已变化，请重新选择历史 Train。');
 }
 const signature=JSON.stringify([draft,identity.value,positive.value,negative.value,test.value]);
 const context={identity:{...identity.value,history_policy:'include_history'},revision:selection.revision};
 busy.value=true;
 try{
  const nextPositive=await mergeSelections({...positive.value,
   ids:[...new Set([...positive.value.ids,...selection.ids])]}, {ids:[],count:0}, {
    ...context,forceReference:true,sourceKey:JSON.stringify([selection.versionId,selection.taskId,selection.snapshotId]),
  });
  if(!nextPositive.reference)throw new Error('未获得正式冻结引用，请重新核验。');
  const combined=await mergeSelections(nextPositive,negative.value,context);
  if(controller.signal.aborted||signature!==JSON.stringify([draft,identity.value,positive.value,negative.value,test.value])){
   throw new Error('训练草稿已变化，请重新选择历史 Train。');
  }
  draft.history_policy='include_history';
  positive.value=nextPositive;
  setTrain(combined);
  historicalEvidence.value={versionId:selection.versionId, taskId:selection.taskId, snapshotId:selection.snapshotId,
   count:selection.ids.length, positiveRef:nextPositive.reference};
 }finally{busy.value=false;}
}
function setTrain(value:PickerSelection){
 train.value=value;
 draft.materialIds=value.ids;
 draft.trainSelectionRef=value.reference||'';
  draft.trainSelectionCount=value.count;
  labels.value=value.summary?.positive_label_codes||[];
  draft.newLabelCodes=draft.newLabelCodes.filter((code:string)=>labels.value.includes(code));
}
async function verifyTrainTestIsolation(nextTrain:PickerSelection,signal:AbortSignal){
 if(draft.splitMode!=='independent_test_set'||(!nextTrain.reference&&!nextTrain.ids.length))return;
 const testRef=draft.testSelectionRef,testIds=[...draft.testMaterialIds];
 if(!testRef&&!testIds.length)return;
 const selectionIdentity=identity.value;
 if(nextTrain.reference&&testRef){
  const journalKey=unionStorageKey.value+':independent-test-check';
  const testCount=Number(draft.testSelectionCount||test.value.count||0);
  const revision=await trainingApi.trainingMaterialRevision(projectId,algorithmId,signal);
  signal.throwIfAborted();
  const scope={...selectionIdentity,role:'test',train_selection_ref:nextTrain.reference,
    source_refs:[{kind:'ordinary',selection_ref:testRef}],expected_revisions:revision};
  const key=JSON.stringify(scope);
  const stored=JSON.parse(sessionStorage.getItem(journalKey)||'null');
  const requestId=stored?.key===key&&stored.id?stored.id:trainingApi.trainingSelectionRequestId();
  sessionStorage.setItem(journalKey,JSON.stringify({key,id:requestId}));
  const verified=await trainingApi.combineTrainingSelections(projectId,{...scope,request_id:requestId},signal);
  if(!verified.selection_ref||!verified.count||(testCount&&verified.count!==testCount)){
   throw new Error('独立 Test 核验范围已变化，请重新选择');
  }
  return;
 }
 const reference=nextTrain.reference||testRef;
 if(reference){
  const matches=await trainingApi.findSelectionMembers(projectId,{
    ...selectionIdentity,role:nextTrain.reference?'train':'test',selection_ref:reference,
  },nextTrain.reference?testIds:nextTrain.ids,signal);
  if(matches.size)throw new Error('独立 Test 与训练素材不能重叠');
  return;
 }
 const heldOut=new Set(testIds);
 if(nextTrain.ids.some(id=>heldOut.has(id)))throw new Error('独立 Test 与训练素材不能重叠');
}
function closeMaterialPicker(){
 if(pickerApply.value){
  pickerApply.value.abort();
  pickerApply.value=null;
  busy.value=false;
 }
 pickerError.value='';
 picker.value=null;
}
async function selected(value:PickerSelection){
 const role=picker.value;
 if(!role||busy.value||controller.signal.aborted)return;
 if(role==='robustness'){draft.robustness_policy.selection.image_ids=value.ids;picker.value=null;return}
 if(role==='test'){test.value=value;draft.testMaterialIds=value.ids;draft.testSelectionRef=value.reference||'';draft.testSelectionCount=value.count;rememberTestSelection();picker.value=null;return}
 const apply=new AbortController();
 const scope=trainingScopeIdentity.value;
 pickerApply.value=apply;
 const current=()=>!apply.signal.aborted&&pickerApply.value===apply&&picker.value===role;
 busy.value=true;
 error.value='';
 pickerError.value='';
 try{
  const nextPositive=role==='train'?value:positive.value;
  const nextNegative=role==='negative'?value:negative.value;
  const combined=await mergeSelections(nextPositive,nextNegative,undefined,apply.signal);
  if(!current())return;
  if(scope!==trainingScopeIdentity.value)throw new Error('训练范围已变化，请重新选择素材');
  await verifyTrainTestIsolation(combined,apply.signal);
  if(!current())return;
  if(scope!==trainingScopeIdentity.value)throw new Error('训练范围已变化，请重新选择素材');
  if(role==='train')historicalEvidence.value=null;
  positive.value=nextPositive;
  negative.value=nextNegative;
  setTrain(combined);
  picker.value=null;
 }catch(cause){if(current())pickerError.value=(cause as Error).message}
 finally{if(pickerApply.value===apply){pickerApply.value=null;busy.value=false}}
}
async function checkPool(){
 busy.value=true;
 poolEvidence.value=null;
 try{
  const verified=await trainingApi.previewTrainingNegatives(projectId,{...identity.value,image_ids:negative.value.ids},controller.signal);
  if(!controller.signal.aborted)poolEvidence.value=verified;
 }catch(cause){if(!controller.signal.aborted)error.value=(cause as Error).message}
 finally{busy.value=false}
}
function payload(){return buildTrainingStartPayload({draft:{...draft,...normalizedSplitPercents(draft.splitMode,draft)},target:target.value,algorithm:engine.value,trainingDraftToRequest,serverPresets:serverPresets.value});}
// 自定义模式的手动资源必须符合正式合同；不合格时明确提示，绝不静默改写用户填写值。
function assertManualResources(){
 if(draft.trainingMode!=='custom'||draft.resource.strategy!=='manual')return;
 const batch=Number(draft.resource.batch),workers=Number(draft.resource.workers);
 if(!Number.isInteger(batch)||batch<1||batch>4096)throw new Error('自定义 Batch 必须是 1~4096 的整数');
 // 与正式 API 一致：workers 只要求非负；目标资源上限由正式资源策略与运行环境核验，
 // 不在此处硬编码 CPU 夹具的上限（A800 等目标允许更大的 workers）。
 if(!Number.isInteger(workers)||workers<0)throw new Error('自定义 Workers 必须是大于等于 0 的整数');
}
async function loadSource(epoch=loadEpoch){
 if(!source)return;
 if(!source.versionId||!isDigest(source.actionId)||!isDigest(source.evaluationId)
    ||(source.candidateSetId&&!isDigest(source.candidateSetId))||source.versionId!==draft.baseVersionId)
  throw new Error('训练来源链接不完整或当前版本已变化，请返回原评测');
 const view=await readIteration(source,controller.signal);if(epoch!==loadEpoch)return;
 readTrainingSource(view,source);
 if(benchmark.value?.available&&benchmark.value.source_version_id===source.versionId){
  draft.benchmarkReuseEnabled=true;
  if(draft.splitMode==='fixed_zip_train_val_test'||draft.testMaterialIds.length)
    throw new Error('来源基准与当前草稿 Test 条件冲突，请从评测重新进入');
 }
 if(!source.candidateSetId)return;
 const candidates=view.candidate_set!.material_ids;
 if(draft.trainSelectionRef){
  if(candidates.length>2000)throw new Error('来源补充素材超过2000张，请先在来源范围筛选后再补数');
  const sourcePositiveRef=positive.value.reference||'';
  if(!sourcePositiveRef)throw new Error('当前草稿缺少独立正样本引用，请重新选择正样本组后再补数');
  const next={ids:candidates,reference:sourcePositiveRef,count:positive.value.count};
  const value=await mergeSelections(next,negative.value);
  if(epoch!==loadEpoch)return;
  const positiveRef=value.positiveReference||(!negative.value.count?value.reference:'');
  if(!positiveRef)throw new Error('来源补数未能保留独立正样本引用，请重新核验');
  positive.value={ids:[],reference:positiveRef,count:value.positiveReference?(value.positiveCount??value.count):value.count};
  setTrain(value);
  return;
 }
 const ids=[...new Set([...positive.value.ids,...candidates])];
 const next={ids,count:ids.length};
 const value=await mergeSelections(next,negative.value);
 if(epoch!==loadEpoch)return;
 positive.value=next;
 setTrain(value);
}

let loadEpoch=0;
async function refreshTrainingDevices(epoch=loadEpoch){
 const requestId=++deviceRequestEpoch;
 deviceState.value='loading';
 deviceError.value='';
 try{
  const response=await trainingApi.loadTrainingDevices(controller.signal);
  if(controller.signal.aborted||requestId!==deviceRequestEpoch||epoch!==loadEpoch)return;
  if(response.ok===false){
   devices.value=[];
   deviceState.value='unavailable';
   deviceError.value=String(response.error||'训练环境或设备不可用，请重试读取');
   return;
  }
  devices.value=Array.isArray(response.options)?response.options:[];
  deviceState.value='ready';
  if(['训练设备仍在读取，完成后才能核验或提交','训练设备暂不可用，请重试读取后再核验或提交','训练设备读取失败，请重试读取后再核验或提交'].includes(error.value))error.value='';
 }catch(cause){
  if(controller.signal.aborted||requestId!==deviceRequestEpoch||epoch!==loadEpoch)return;
  devices.value=[];
  deviceState.value='failed';
  deviceError.value=String((cause as Error)?.message||cause||'训练设备读取失败');
 }
}
function retryTrainingDevices(){void refreshTrainingDevices(loadEpoch);}
function finalActionBlocker(){
 if(!ready.value)return '训练配置尚未完成初始化，请稍候';
 if(assetState.value!=='ready'||!asset.value)return assetError.value||'训练算法身份尚未读取完成';
 if(optionsState.value!=='ready')return optionsError.value||'训练资源尚未读取完成';
 if(baseMode.value==='blocked'||baseBlocked.value)return baseBlocked.value?.message||'正式训练基座尚未就绪';
 if(source&&sourceState.value!=='ready')return sourceState.value==='failed'?(sourceError.value||'训练来源读取失败'):'训练来源仍在读取，完成后才能核验或提交';
 if(target.value?.scheduler_owned!==true&&deviceState.value!=='ready'){
  if(deviceState.value==='idle'||deviceState.value==='loading')return '训练设备仍在读取，完成后才能核验或提交';
  if(deviceState.value==='unavailable')return '训练设备暂不可用，请重试读取后再核验或提交';
  return '训练设备读取失败，请重试读取后再核验或提交';
 }
 try{validateTrainingDevice(draft,devices.value,target.value)}catch(cause){return String((cause as Error)?.message||cause||'当前训练设备不可用')}
 return '';
}
function assertFinalActionReady(){
 const blocker=finalActionBlocker();
 if(blocker)throw new Error(blocker);
}
function initializeFormAfterCore(){
 confirmedBaseIdentity.value=baseResolution.value
   ?trainingApi.trainingBaseIdentity(projectId,algorithmId,asset.value,baseResolution.value.creation_base)
   :null;
 applyCreationBase(baseResolution.value);
 const inherited=trainingInheritedDefaults(asset.value);
 Object.assign(draft.config,defaults,{imgsz:null},inherited);
 draft.imgszSource=validImageSize(inherited?.imgsz)?'inherited':'default';
 targetId.value=targets.value.find(row=>row.status==='ready')?.id||'';
 chooseTarget();
 changeMode();
 restoreTrainingDraft();
}
async function loadAssetRegion(epoch:number,signal:AbortSignal,current:()=>boolean){
 assetState.value='loading';assetError.value='';
 try{
  const response=await request<{algorithm:any}>(`/api/v12/projects/${encodeURIComponent(projectId)}/algorithms/${encodeURIComponent(algorithmId)}`,{signal});
  if(!current())return false;
  asset.value=response.algorithm;assetState.value='ready';return true;
 }catch(cause){
  if(current()){assetState.value='failed';assetError.value=(cause as Error)?.message||String(cause||'训练算法读取失败');}
  return false;
 }
}
async function loadBaseRegion(epoch:number,signal:AbortSignal,current:()=>boolean){
 baseState.value='loading';baseError.value='';
 try{
  const resolution=await trainingApi.loadTrainingBaseResolution(projectId,algorithmId,signal);
  if(!current())return false;
  baseResolution.value=resolution;baseState.value='ready';return true;
 }catch(cause){
  if(current()){
   baseResolution.value=null;
   applyCreationBase(null);
   baseState.value='failed';
   baseError.value=baseBlocked.value?.message||(cause as Error)?.message||'正式训练基座读取失败';
  }
  return false;
 }
}
async function loadOptionsRegion(epoch:number,signal:AbortSignal,current:()=>boolean){
 optionsState.value='loading';optionsError.value='';
 try{
  const options=await trainingApi.loadTrainingOptions(projectId,algorithmId,signal);
  if(!current())return false;
  targets.value=options.targets||[];
  serverPresets.value=options.training_presets||null;
  optionsState.value='ready';return true;
 }catch(cause){
  if(current()){
   targets.value=[];
   optionsState.value='failed';
   optionsError.value=(cause as Error)?.message||String(cause||'训练资源读取失败');
  }
  return false;
 }
}
async function loadBenchmarkRegion(epoch:number,signal:AbortSignal,current:()=>boolean){
 benchmarkState.value='loading';
 try{
  const view=await trainingApi.loadTrainingBenchmark(projectId,algorithmId,signal);
  if(!current())return;
  benchmark.value=view;benchmarkState.value='ready';
 }catch(cause){
  if(!current())return;
  benchmark.value={available:false,reason:'固定 Test 基准读取失败，请刷新后再启用复用：'+((cause as Error)?.message||String(cause||''))};
  benchmarkState.value='failed';
 }
}
async function loadSourceTracked(epoch:number){
 if(!source){sourceState.value='idle';return;}
 sourceState.value='loading';sourceError.value='';
 try{
  if(!source.versionId||!isDigest(source.actionId)||!isDigest(source.evaluationId)
     ||(source.candidateSetId&&!isDigest(source.candidateSetId))||source.versionId!==draft.baseVersionId)
   throw new Error('训练来源链接不完整或当前版本已变化，请返回原评测');
  await loadSource(epoch);
  if(epoch!==loadEpoch||controller.signal.aborted)return;
  sourceState.value='ready';
 }catch(cause){
  if(epoch===loadEpoch&&!controller.signal.aborted){
   sourceState.value='failed';
   sourceError.value=(cause as Error)?.message||String(cause||'训练来源读取失败');
   error.value=sourceError.value;
  }
 }
}
async function retryAssetRegion(){
 if(busy.value)return;
 const epoch=(loadEpoch||1),signal=controller.signal,current=()=>epoch===loadEpoch&&!signal.aborted;
 busy.value=true;error.value='';
 try{
  await loadAssetRegion(epoch,signal,current);
  if(current()&&assetState.value==='ready'&&optionsState.value==='ready'&&!ready.value){
   initializeFormAfterCore();ready.value=true;void loadSourceTracked(epoch);
  }
 }finally{if(current())busy.value=false}
}
async function retryBaseRegion(){
 if(busy.value)return;
 const epoch=(loadEpoch||1),signal=controller.signal,current=()=>epoch===loadEpoch&&!signal.aborted;
 busy.value=true;error.value='';
 try{
  if(await loadBaseRegion(epoch,signal,current)&&current()){
   confirmedBaseIdentity.value=baseResolution.value
     ?trainingApi.trainingBaseIdentity(projectId,algorithmId,asset.value,baseResolution.value.creation_base):null;
   applyCreationBase(baseResolution.value);
   if(ready.value)finalConfirm.value=false;
  }
 }finally{if(current())busy.value=false}
}
async function retryOptionsRegion(){
 if(busy.value)return;
 const epoch=(loadEpoch||1),signal=controller.signal,current=()=>epoch===loadEpoch&&!signal.aborted;
 busy.value=true;error.value='';
 try{
  await loadOptionsRegion(epoch,signal,current);
  if(current()&&assetState.value==='ready'&&optionsState.value==='ready'&&!ready.value){
   initializeFormAfterCore();ready.value=true;void loadSourceTracked(epoch);
  }
 }finally{if(current())busy.value=false}
}
async function retryBenchmarkRegion(){
 if(busy.value)return;
 const epoch=(loadEpoch||1),signal=controller.signal,current=()=>epoch===loadEpoch&&!signal.aborted;
 await loadBenchmarkRegion(epoch,signal,current);
}
function retrySourceRegion(){
 if(!source||busy.value)return;
 error.value='';
 void loadSourceTracked(loadEpoch||1);
}
async function load(){
 if(!algorithmId){ready.value=false;busy.value=false;return;}
 const epoch=++loadEpoch,signal=controller.signal;
 const current=()=>epoch===loadEpoch&&!signal.aborted;
 const baseRoot=`/api/v63/external-algorithm-platform/projects/${encodeURIComponent(projectId)}/algorithms/${encodeURIComponent(algorithmId)}`;
 busy.value=true;ready.value=false;error.value='';notice.value='';recoveryResult.value=null;
 // Receipt/journal protection is established synchronously before any network
 // wait, so loading optimizations can never open a duplicate-create window.
 try{
  if(trainingApi.pendingTrainingCreation(projectId,receiptScope)){stage.value='unknown';hasCurrentReceipt.value=true}
  else hasCurrentReceipt.value=false;
  readLegacyTrainingReceipt();
 }catch(journalError){stage.value='unknown';error.value=(journalError as Error).message;}
 assetError.value='';baseError.value='';optionsError.value='';sourceError.value='';
 void refreshTrainingDevices(epoch);
 void request<{items?:any[]}>(`${baseRoot}/pretrained-bases`,{signal})
  .then(result=>{if(current())pretrainedBases.value=result.items||[]})
  .catch(()=>{if(current())pretrainedBases.value=[]});
 void loadBenchmarkRegion(epoch,signal,current);
 try{
  await Promise.all([
   loadAssetRegion(epoch,signal,current),
   loadBaseRegion(epoch,signal,current),
   loadOptionsRegion(epoch,signal,current),
  ]);
  if(!current())return;
  if(assetState.value==='ready'&&optionsState.value==='ready'){
   initializeFormAfterCore();
   ready.value=true;
   void loadSourceTracked(epoch);
  }else{
   error.value=assetError.value||optionsError.value||'训练配置初始化未完成，请重试读取';
  }
 }catch(cause){
  if(current())error.value=(cause as Error).message;
 }finally{
  if(current())busy.value=false;
 }
}
function restoreTrainingDraft(){
 try{
  loadSplitPercentMemory();
  loadTestSelectionMemory();
  const saved=JSON.parse(sessionStorage.getItem(draftStorageKey.value)||'null');
  if(saved?.draft?.algorithmId!==algorithmId)return;
  const savedHasSize=saved.draft?.config&&Object.hasOwn(saved.draft.config,'imgsz')
    &&saved.draft.config.imgsz!==null&&saved.draft.config.imgsz!==undefined&&saved.draft.config.imgsz!=='';
  const currentSize=draft.config.imgsz,currentSource=draft.imgszSource;
  const restored=createTrainingDraft(saved.draft);
  Object.assign(draft,restored);
  draft.config={...defaults,...restored.config};
  if(!savedHasSize&&restored.imgszSource==='default'){
   draft.config.imgsz=currentSize;
   draft.imgszSource=currentSource;
  }
  draft.baseVersionId=baseMode.value==='authoritative'?String(creationBase.value?.version_id||''):'';
  applySplitPercents(saved.draft,draft.splitMode);
  if(saved.targetId){
   targetId.value=targets.value.some(row=>row.id===saved.targetId)?saved.targetId:'';
   engineKey.value=target.value?.algorithms?.some((row:any)=>row.key===saved.engineKey)?saved.engineKey:'';
  }
  train.value=saved.train||train.value;
  positive.value=saved.positive||train.value;
  negative.value=saved.negative||negative.value;
  test.value=saved.test||test.value;
  labels.value=train.value.summary?.positive_label_codes||[];
  if(draft.splitMode==='independent_test_set'){
   if(draft.testMaterialIds.length||draft.testSelectionRef){
    testSelectionMemory={ids:[...draft.testMaterialIds],reference:draft.testSelectionRef||'',count:Number(draft.testSelectionCount||0),revision:saved.test?.revision||null};
    saveTestSelectionMemory();
   }else if(testSelectionMemory)restoreTestSelectionMemory();
  }
  if(saved.outputLabelScope!==outputLabelScope.value)draft.advancedLabelConfig=[];
  if(saved.historicalEvidence?.versionId===draft.baseVersionId&&saved.historicalEvidence.positiveRef
    &&saved.historicalEvidence.positiveRef===positive.value.reference)historicalEvidence.value=saved.historicalEvidence;
 }catch{/* Unreadable local drafts cannot override verified initialization. */}
}
function inspect(){
 if(busy.value||legacyBlocking.value||stage.value!=='idle')return;
 try{
  assertFinalActionReady();
  requireConfirmedOutputLabels();
  assertManualResources();
  applySplitPercents(draft,draft.splitMode);
  if(splitPercentError.value)throw new Error(splitPercentError.value);
  if(source&&benchmark.value?.available&&benchmark.value.source_version_id===source.versionId&&
    (!draft.benchmarkReuseEnabled||draft.splitMode==='fixed_zip_train_val_test'||draft.testMaterialIds.length||draft.testSelectionRef)){
   throw new Error('请保留来源版本的固定 Test 基准');
  }
  if(draft.splitMode==='fixed_zip_train_val_test'&&
    (!fixedPreview.value||fixedSignature.value!==JSON.stringify(fixedScope.value)||fixedPreview.value.issue_count||fixedPreview.value.conflict_count)){
   throw new Error('请先完成无问题的固定 ZIP 划分预览');
  }
  preview.value=payload();
  previewSignature.value=JSON.stringify(draft);
  finalConfirm.value=true;
  error.value='';
 }catch(e){error.value=(e as Error).message;}
}
async function diagnose(){notice.value='';busy.value=true;try{const signature=JSON.stringify(draft);const response=await trainingApi.trainingCompatibility(projectId,{...payload(),...identity.value,limit:50},controller.signal);if(controller.signal.aborted||JSON.stringify(draft)!==signature)return;diagnosis.value=response;diagnosisSignature.value=signature;diagnosisSelected.value=[];}catch(e){error.value=(e as Error).message}finally{busy.value=false}}
async function resolveExclusion(){notice.value='';if(draft.trainSelectionRef||!diagnosisSelected.value.length)return;if((diagnosis.value?.items||[]).some((row:any)=>row.issue_type==='content_hash_leakage'&&diagnosisSelected.value.includes(row.image_id))){error.value='内容重叠需要审核 Train / Test 角色调整';return;}busy.value=true;try{if(JSON.stringify(draft)!==diagnosisSignature.value)throw new Error('草稿已变化，请重新诊断');const response:any=await trainingApi.trainingCompatibility(projectId,{...payload(),...identity.value,selection_action:'RESOLVE_SELECTION',expected_material_revision:diagnosis.value.material_revision,expected_annotation_revision:diagnosis.value.annotation_revision,selection:{image_ids:diagnosisSelected.value}},controller.signal);if(controller.signal.aborted||JSON.stringify(draft)!==diagnosisSignature.value)return;resolvedExclusion.value=response;exclusionConfirmed.value=false;}catch(e){error.value=(e as Error).message}finally{busy.value=false}}
async function applyExclusion(){if(!resolvedExclusion.value||!exclusionConfirmed.value)return;notice.value='';busy.value=true;try{if(JSON.stringify(draft)!==diagnosisSignature.value)throw new Error('草稿已变化，请重新诊断');const beforeScope=trainingScopeIdentity.value;removeResolvedTrainingMaterials({update:(patch:any)=>Object.assign(draft,patch)},draft,resolvedExclusion.value.matching_image_ids,resolvedExclusion.value);for(const selection of [positive,negative]){const ids=selection.value.ids.filter(id=>draft.materialIds.includes(id));selection.value={...selection.value,ids,count:ids.length};}train.value={...train.value,ids:[...draft.materialIds],count:draft.materialIds.length,summary:null};test.value={...test.value,ids:[...draft.testMaterialIds],count:draft.testMaterialIds.length,summary:null};if(trainingScopeIdentity.value!==beforeScope)invalidateTrainingScopeConfirmations();resolvedExclusion.value=null;for(const role of ['train','test'] as const){const selection=role==='train'?train:test;if(!selection.value.count)continue;const revision=await trainingApi.trainingMaterialRevision(projectId,algorithmId,controller.signal);const summary=await trainingApi.verifyTrainingSelection(projectId,{...identity.value,algorithm_asset_id:algorithmId,role,image_ids:selection.value.ids},revision,selection.value.count,controller.signal);if(controller.signal.aborted)return;selection.value={...selection.value,revision,summary};}diagnosis.value=null;backgroundConfirmed.value=false;negativePreview.value=null;negativeConfirmed.value=false;poolEvidence.value=null;diagnosisSignature.value='';diagnosisSelected.value=[];resolvedExclusion.value=null;exclusionConfirmed.value=false;finalConfirm.value=false;error.value='';notice.value='已审计调整本次选择；创建前将重新执行全部准入核验';}catch(e){notice.value='';error.value=(e as Error).message}finally{busy.value=false}}
function negativeScope(){
 return {...payload(),
  // The canonical start payload drops explicit ids when a frozen selection reference is used;
  // the split-request validators behind the negative owners still require the member ids.
  train_image_ids:draft.materialIds,
  test_image_ids:draft.testMaterialIds,
  image_ids:draft.trainSelectionRef?negative.value.ids:draft.materialIds,
  rebind_train_reference:negative.value.count?positive.value.reference:undefined};
}
// The negative evidence owners consume a frozen train selection by reference, so the
// browser never materializes the whole frozen member list; only the small explicit
// negative additions travel with the request.
async function negativeEvidenceScope(){
 const base=negativeScope();
 const scope={...payload()};
 if(draft.trainSelectionRef){
  scope.train_selection_ref=draft.trainSelectionRef;
  scope.train_image_ids=[...new Set([...((negative.value.ids||[]) as string[])])];
 }else{
  scope.train_image_ids=[...new Set([...((draft.materialIds||[]) as string[]),...negative.value.ids])];
 }
 scope.test_image_ids=[...((draft.testMaterialIds||[]) as string[])];
 // The independent Test reference belongs to the previewed scope too, so a Test
 // change between preview and confirmation must invalidate the old receipt.
 if(draft.testSelectionRef)scope.test_selection_ref=draft.testSelectionRef;
 scope.image_ids=base.image_ids;
 scope.rebind_train_reference=base.rebind_train_reference;
 return scope;
}
async function previewNegatives(){
 busy.value=true;
 try{negativePreview.value=await trainingApi.previewTrainingNegatives(projectId,await negativeEvidenceScope(),controller.signal);negativeConfirmed.value=false}
 catch(cause){error.value=(cause as Error).message}
 finally{busy.value=false}
}
async function confirmNegatives(){
 if(!negativeConfirmed.value||!negativePreview.value)return;
 busy.value=true;
  try{
  const receipt=await trainingApi.confirmTrainingNegatives(projectId,await negativeEvidenceScope(),negativePreview.value.proof_digest,controller.signal);
  negativePreview.value=null;
  if(positive.value.reference){
   if(!receipt.selection_ref||receipt.count!==positive.value.count)throw new Error('确认已保存，旧冻结引用已失效。请重新冻结正样本范围后合并。');
   positive.value={...positive.value,reference:receipt.selection_ref};
  }
  setTrain(await mergeSelections(positive.value,negative.value));
  negativeReceipt.value=[...(receipt.receipt_ids||[])];
  negativeReceiptKey.value=negative.value.ids.slice().sort().join(',');
  error.value='';
 }catch(cause){error.value=(cause as Error).message}
 finally{busy.value=false}
}
async function verifySession(){
 const session=await readWorkspaceSession(controller.signal);
 if(!actorKey||workspaceActorKey(session)!==actorKey){
  finalConfirm.value=false;
  throw new Error('登录账号已变化，请刷新后重新进入训练创建。');
 }
}
function assertBackgroundScopeCurrent(){
 if(backgroundConfirmed.value&&backgroundConfirmationScope.value!==trainingScopeIdentity.value){
  invalidateTrainingScopeConfirmations();
  throw new Error('训练实际范围已变化，原背景核验确认已失效；请重新预览并确认。');
 }
}
async function submit(){
 if(busy.value||legacyBlocking.value||!finalConfirm.value||stage.value!=='idle')return;
 try{assertFinalActionReady();assertBackgroundScopeCurrent();}catch(cause){finalConfirm.value=false;error.value=(cause as Error).message;return;}
 if(JSON.stringify(draft)!==previewSignature.value){finalConfirm.value=false;error.value='草稿已变化，请重新预览确认';return;}
 const signature=JSON.stringify(draft);
 const submittedBackground=backgroundConfirmed.value;
 const submittedBackgroundScope=backgroundConfirmationScope.value;
 error.value='';
 busy.value=true;
 try{
  await verifySession();
  try{assertFinalActionReady();assertBackgroundScopeCurrent();}catch(cause){finalConfirm.value=false;throw cause;}
  if(JSON.stringify(draft)!==signature)throw new Error('草稿已变化，请重新预览确认');
  if(submittedBackground&&(!backgroundConfirmed.value||backgroundConfirmationScope.value!==submittedBackgroundScope||trainingScopeIdentity.value!==submittedBackgroundScope)){
   invalidateTrainingScopeConfirmations();
   throw new Error('训练实际范围已变化，原背景核验确认已失效；请重新预览并确认。');
  }
  requireConfirmedOutputLabels();
  stage.value='checking';
  recoveryResult.value=null;
  result.value=await trainingApi.submitNativeTraining({
   projectId,receiptScope,source,asset:asset.value,draft:JSON.parse(signature),target:target.value,engine:engine.value,devices:devices.value,
   trainSummary:train.value.summary,trainRevision:train.value.revision,testSummary:test.value.summary,testRevision:test.value.revision,
   backgroundConfirmed:submittedBackground,benchmark:benchmark.value,fixedPreview:fixedPreview.value,fixedRequestId:fixedRequestId.value,serverPresets:serverPresets.value,expectedBaseIdentity:confirmedBaseIdentity.value,
   stillCurrent:()=>!controller.signal.aborted&&JSON.stringify(draft)===signature&&
    (!submittedBackground||(backgroundConfirmed.value&&backgroundConfirmationScope.value===submittedBackgroundScope&&trainingScopeIdentity.value===submittedBackgroundScope)),
   signal:controller.signal,
  });
  taskId.value=result.value.task_id;stage.value='created';finalConfirm.value=false;
 }catch(e){
  error.value=(e as Error).message;
  try{stage.value=trainingApi.pendingTrainingCreation(projectId,receiptScope)?'unknown':'idle';}catch(journalError){stage.value='unknown';error.value=(journalError as Error).message;}
  if(stage.value==='unknown'||(e as any)?.recoveredState)finalConfirm.value=false;
 }finally{busy.value=false}
}
function focusReceiptRecovery(){
 if(stage.value==='unknown')receiptRecoveryButton.value?.ref?.focus();
}
async function recover(){
 if(busy.value)return;
 busy.value=true;
 try{
  await verifySession();
  const result=await trainingApi.reconcileTrainingCreation(projectId,controller.signal,receiptScope);
  if(result)applyRecoveryResult(result);
 }catch(e){error.value=(e as Error).message;}
 finally{busy.value=false;}
}
async function releaseCreationIdentity(){
 if(busy.value)return;
 busy.value=true;error.value='';
 try{
  await verifySession();
  const result=await trainingApi.releaseTrainingCreationIdentity(projectId,controller.signal,receiptScope);
  applyRecoveryResult(result);
 }catch(e){
  const message=(e as Error)?.message||'解除结果尚未确认';
  const originalReceipt=(e as {trainingReceipt?:any})?.trainingReceipt;
  // A lost/failed release response must be re-queried by its original identity;
  // never blindly resend the release POST or start a new training. reconcile
  // applies the same formal receipt cleanup as manual recovery after identity checks.
  try{await verifySession();}catch(sessionError){error.value=(sessionError as Error).message;return;}
  try{
   const result=await trainingApi.reconcileTrainingCreation(projectId,controller.signal,receiptScope,originalReceipt);
   if(result){
    applyRecoveryResult(result);
    if(result.state==='not_created')error.value='解除未创建记录的响应尚未确认：'+message;
   }else error.value=message;
  }catch(reconcileError){error.value='解除结果待核验：'+((reconcileError as Error)?.message||message);}
 }finally{busy.value=false;}
}
watch(()=>draft.splitMode,(mode,previous)=>{
 if(previous==='independent_test_set'&&mode!=='independent_test_set')rememberTestSelection();
 rememberSplitPercents(draft);
 const normalized=createTrainingDraft({...draft,validationPercent:null,experimentPercent:null});
 draft.testMaterialIds=normalized.testMaterialIds;draft.testSelectionRef=normalized.testSelectionRef;draft.testSelectionCount=normalized.testSelectionCount;
 const percents=normalizedSplitPercents(mode,draft);draft.experimentPercent=percents.experimentPercent as any;draft.validationPercent=percents.validationPercent as any;
 if(mode!=='independent_test_set')test.value={ids:[],count:0};
 else if(restoreTestSelectionMemory())void revalidateRestoredTestSelection();
 if(mode==='fixed_zip_train_val_test'){if(!fixedSources.value.length)void loadFixedSources();if(!projectLabels.value.length)void loadProjectLabels();}
});
watch(test,value=>{if(draft.splitMode==='independent_test_set'&&ready.value)rememberTestSelection()},{deep:true});
watch(trainingScopeIdentity,(value,previous)=>{if(!ready.value||value===previous)return;invalidateTrainingScopeConfirmations();},{flush:'sync'});
watch(()=>JSON.stringify(draft),value=>{if(finalConfirm.value&&value!==previewSignature.value)finalConfirm.value=false;});
watch(outputLabelScope,()=>{if(ready.value&&advancedLabels.value.length)applyOutputLabels([])});
watch(()=>JSON.stringify({draft,train:train.value,positive:positive.value,negative:negative.value,test:test.value,targetId:targetId.value,engineKey:engineKey.value,outputLabelScope:outputLabelScope.value,historicalEvidence:historicalEvidence.value}),value=>{if(!ready.value)return;rememberSplitPercents(draft);try{sessionStorage.setItem(draftStorageKey.value,value)}catch{} });
watch(stage,value=>{
 if(props.embedded&&(value==='unknown'||value==='created'))step.value=3;
 if(value==='created'&&taskId.value)emit('created',taskId.value);
});
defineExpose({isCloseBlocked:()=>stage.value==='checking'});
void load();
</script>
<template>
<section class="native-training-create" :class="{'is-embedded':embedded}" :aria-label="embedded?undefined:'创建训练任务'">
  <div v-if="embedded&&baseMode==='authoritative'&&draft.baseVersionId" class="creation-iteration">
    <span>迭代起点</span><div><strong>{{asset?.current_version_id===draft.baseVersionId?'从当前版本继续':'继承版本'}}：{{inheritedBaseFacts.versionLabel}}</strong>
     <small v-if="inheritedBaseFacts.modelFile">{{inheritedBaseFacts.modelFile}}</small></div>
  </div>
  <ol v-if="embedded" class="creation-steps" aria-label="训练创建步骤">
    <li v-for="(label,index) in steps" :key="label" :aria-current="step===index+1?'step':undefined">
      <button type="button" :disabled="busy||!ready||stage!=='idle'" :aria-pressed="step===index+1"
        @click="changeStep(index+1)"><span>{{index+1}}</span> {{label}}</button>
    </li>
  </ol>
 <div ref="creationScroll" class="creation-scroll">
  <h2 v-if="embedded" ref="stepHeading" class="creation-step-heading workspace-sr-only" tabindex="-1">{{steps[step-1]}}</h2>
  <header class="training-identity">
    <div>
      <span class="identity-caption">训练算法</span>
      <h2>{{asset?.name||(assetState==='loading'?'正在读取训练算法…':algorithmId||'选择训练算法')}}</h2>
      <p v-if="!embedded&&baseMode==='authoritative'&&draft.baseVersionId">继承 {{inheritedBaseFacts.versionLabel}}</p>
      <p v-if="source">来源版本 {{source.versionId}} · 冻结评测 {{source.evaluationId}}<template v-if="source.candidateSetId"> · 补数回执 {{source.candidateSetId}}</template></p>
      <p v-if="assetState==='loading'" class="region-loading" role="status" data-region="asset">正在读取算法身份…</p>
      <p v-else-if="assetState==='failed'" class="region-error" role="alert" data-region="asset"><span>{{assetError||'训练算法读取失败'}}</span><el-button link type="primary" :disabled="busy" @click="retryAssetRegion">重试读取算法</el-button></p>
      <p v-if="source&&sourceState==='loading'" class="region-loading" role="status" data-region="source">正在读取训练来源上下文…</p>
      <p v-else-if="source&&sourceState==='failed'" class="region-error" role="alert" data-region="source"><span>{{sourceError||'训练来源读取失败'}}</span><el-button link type="primary" :disabled="busy" @click="retrySourceRegion">重试读取来源</el-button></p>
    </div>
    <el-button v-if="!source&&algorithmId" :icon="Search" @click="choosingAlgorithm=true">切换算法</el-button>
  </header>
  <TrainingAlgorithmPicker v-if="!source||!algorithmId" v-model="choosingAlgorithm"
    :project-id="projectId" :algorithm-id="algorithmId" @select="switchAlgorithm"/>
  <el-alert v-if="inheritedBaseVersion&&externalAlgorithm" title="新畅联正式 PT 预训练" type="info" :closable="false">当前基座来自该算法最新正式有效 PT，将以预训练权重重新开始训练，不执行断点恢复；类别顺序已由服务端核验。</el-alert>
<section v-if="legacyReceiptWarning" class="training-journal-warning" aria-label="历史训练回执核对">
  <el-alert :title="legacyMessage||'检测到旧版本训练回执，请先核对原操作。'" type="warning" :closable="false"/>
  <div class="pending-actions" style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px">
    <el-button v-if="legacyReceipt" size="small" :loading="legacyState==='checking'" @click="checkLegacyTrainingReceipt">核对历史回执</el-button>
    <a v-if="legacyState==='created'&&legacyDecision?.task?.task_id"
      :href="`/app/#/projects/${encodeURIComponent(projectId)}/training/tasks?task=${encodeURIComponent(legacyDecision.task.task_id)}`">查看原训练任务</a>
    <el-button v-if="legacyClearable" size="small" @click="clearLegacyTrainingReceipt">清除已确认原任务的本地旧回执</el-button>
  </div>
</section>
<el-alert v-if="error&&!finalConfirm" :title="error" type="error" :closable="false"/><el-alert v-if="notice&&!error&&!finalConfirm" :title="notice" type="success" :closable="false" role="status"/><div v-if="stage==='unknown'" class="training-recovery-panel" role="status" data-training-recovery><h3>训练创建结果待核验</h3><p>{{ recoveryResult?.message || '训练创建请求结果尚未确认，系统不会自动重复创建；请核验原任务状态。' }}</p><p v-if="recoveryResult">原任务 {{ recoveryResult.receipt.taskId }} · 状态 {{ recoveryStateLabel(recoveryResult.state) }}<template v-if="recoveryResult.prepareStatus"> · 准备任务 {{ recoveryResult.prepareStatus }}</template></p><p v-if="recoveryResult?.state==='not_created'">后端未发现原任务，但必须先完成未创建身份解除。解除操作不会自动发起新训练，成功后可使用新的任务 ID 重新确认。</p><p v-else-if="recoveryResult?.state==='in_progress'||recoveryResult?.state==='unknown'">原任务尚未完成或无法可靠判断，当前禁止重复创建；请稍后再次核验，不会自动轮询。</p><p v-else-if="recoveryResult?.state==='deleted'">原任务已删除，但活动准备或保护尚未解除，当前不能重新创建。</p><div v-if="recoveryResult?.state==='not_created'" class="recovery-actions"><el-button type="primary" :disabled="busy" :loading="busy" @click="releaseCreationIdentity">解除未创建记录</el-button><small>将退役原任务 {{ recoveryResult.receipt.taskId }}，不会复用该任务 ID 发起新训练。</small></div><el-button v-if="!embedded" size="small" :disabled="busy" @click="emit('cancel')">关闭</el-button></div><div v-if="baseBlocked&&!error" class="base-block" role="alert"><el-alert :title="baseBlocked.message" type="warning" :closable="false"/><p class="base-block-code">错误码：{{baseBlocked.code}}</p><p v-if="baseBlocked.solution" class="base-block-solution">{{baseBlocked.solution}}</p><p class="base-block-actions">可核对真实状态：<a :href="algorithmsRoute">算法库中的版本与 PT 记录</a><a :href="environmentsRoute">训练环境与母模型校验</a><a v-if="externalAlgorithm" :href="platformIntegrationRoute">平台对接重新同步</a></p></div><el-button v-if="error&&!busy&&!finalConfirm" size="small" @click="load">重新读取初始化</el-button><!-- The draft owns training-parameter validation (inspect/submit + server admission). Native
     constraint validation must never block the submit event: Element Plus renders number inputs with
     step="1", so decimal custom hyper-parameters (lr0, lrf, momentum…) inside the collapsed advanced
     section would silently prevent "核验并创建训练" from running at all. -->
<el-form :id="formId" :disabled="busy||!ready" label-position="top" novalidate @submit.prevent="embedded&&step<3?changeStep(step+1):inspect()"><div class="training-layout" :class="{'creation-single':embedded&&step===3}">
<div class="training-main">
<section v-show="!embedded||step===1" aria-label="模型与训练资源"><h2><el-icon><Cpu /></el-icon>模型与训练资源</h2>
  <div v-if="baseState==='loading'" class="region-loading" role="status" data-region="base">正在读取正式训练基座…</div>
  <div v-else-if="baseState==='failed'" class="region-error" role="alert" data-region="base"><span>{{baseError||'正式训练基座读取失败'}}</span><el-button size="small" :disabled="busy" @click="retryBaseRegion">重试读取基座</el-button></div>
  <div v-if="optionsState==='loading'" class="region-loading" role="status" data-region="resources">正在读取训练资源…</div>
  <div v-else-if="optionsState==='failed'" class="region-error" role="alert" data-region="resources"><span>{{optionsError||'训练资源读取失败'}}</span><el-button size="small" :disabled="busy" @click="retryOptionsRegion">重试读取资源</el-button></div>
  <div v-if="baseMode==='authoritative'" class="base-card" aria-label="自动继承训练基座"><div class="base-card-head"><strong>自动继承训练基座</strong><span>自动继承，无需选择模型文件</span></div><dl class="base-facts"><div><dt>训练算法</dt><dd>{{asset?.name||algorithmId}}</dd></div><div><dt>算法来源</dt><dd>{{externalAlgorithm?'新畅联':'本平台'}}</dd></div><div><dt>正式继承版本</dt><dd>{{inheritedBaseFacts.versionLabel}}</dd></div><div><dt>模型文件</dt><dd class="mono">{{inheritedBaseFacts.modelFile}}</dd></div><div><dt>{{externalAlgorithm?'PT 下载及校验状态':'模型产物状态'}}</dt><dd>{{inheritedBaseFacts.status}}</dd></div><div><dt>模型框架</dt><dd>{{inheritedBaseFacts.framework}} · {{inheritedBaseFacts.task}}</dd></div><div><dt>继承标签</dt><dd>{{inheritedBaseFacts.classCount}} 类<template v-if="inheritedBaseFacts.labels.length"> · {{inheritedBaseFacts.labels.slice(0,8).join('、')}}{{inheritedBaseFacts.labels.length>8?'…':''}}</template></dd></div></dl><el-collapse class="base-technical"><el-collapse-item title="技术详情" name="base-technical"><dl class="base-facts"><div><dt>版本 ID</dt><dd class="mono">{{inheritedBaseFacts.versionId}}</dd></div><div v-if="inheritedBaseFacts.externalVersionNo"><dt>业务版本号</dt><dd>{{inheritedBaseFacts.externalVersionNo}}</dd></div><div v-if="inheritedBaseFacts.productId"><dt>外部产品 ID</dt><dd class="mono">{{inheritedBaseFacts.productId}}</dd></div><div v-if="inheritedBaseFacts.weightId"><dt>权重 ID</dt><dd class="mono">{{inheritedBaseFacts.weightId}}</dd></div><div v-if="inheritedBaseFacts.sha"><dt>SHA256</dt><dd class="mono">{{inheritedBaseFacts.sha}}</dd></div></dl><a :href="inheritedBaseFacts.libraryHref">在算法库查看该版本</a></el-collapse-item></el-collapse></div>
  <div class="form-grid" :class="{'inherited-resource-grid':baseMode==='authoritative'}">
   <el-form-item label="训练资源">
    <el-select v-model="targetId" @change="chooseTarget">
     <el-option v-for="row in targets" :key="row.id" :value="row.id" :label="row.name||row.id" :disabled="row.status!=='ready'"/>
    </el-select>
   </el-form-item>
   <el-form-item label="算法引擎">
    <el-select v-model="engineKey" :disabled="base.hasPrevious">
     <el-option v-for="row in target?.algorithms||[]" :key="row.key" :value="row.key" :label="row.name||row.key"/>
    </el-select>
   </el-form-item>
   <el-form-item v-if="baseMode==='mother'" label="母模型">
    <el-select v-model="draft.config.model" filterable placeholder="选择母模型">
     <el-option v-for="row in motherOptions" :key="row.value" :value="row.value" :label="(row.name||row.value)+' · '+motherSourceLabel(row)">
      <div class="mother-model-option"><strong>{{row.name||row.value}}</strong><span>{{motherSourceLabel(row)}} · {{row.source==='algorithm_upload'?'已通过安全校验':'已取得公共使用资格'}}</span></div>
     </el-option>
    </el-select>
   </el-form-item>

  </div>
  <div class="training-resource-notes">
   <p v-if="optionsState==='ready'&&!targets.some(row=>row.status==='ready')" class="base-warning">
    当前没有通过可用性核验的训练资源<template v-if="targets.some(row=>row.type==='local'&&row.environment_status&&row.environment_status!=='AVAILABLE')">，请检查本机训练环境</template>。
   </p>
   <template v-if="baseMode==='mother'">
    <p v-if="ready&&baseState==='ready'&&optionsState==='ready'&&!motherOptions.length" class="base-warning">暂无可用母模型，请先登记并完成安全校验与来源核对。</p>
    <details class="base-hint"><summary>母模型资格说明</summary>
     <p>首训可选具有公共资格的母模型。新畅联算法首次训练时也可使用该算法自己的已核验 PT。</p>
    </details>
   </template>
  </div>
</section>
<section v-show="!embedded||step===1"><h2><el-icon><Files /></el-icon>Train / Val / Test</h2><div class="split-fields"><el-form-item label="划分模式"><el-select v-model="draft.splitMode"><el-option value="random_test_from_training_pool" label="训练池随机 Test"/><el-option value="independent_test_set" label="独立 Test"/><el-option value="fixed_zip_train_val_test" label="按 ZIP 来源固定划分"/></el-select></el-form-item></div><template v-if="draft.splitMode==='fixed_zip_train_val_test'"><p>选择已归集的 ZIP 来源；未指定用途素材不会参与训练。</p><el-checkbox-group v-model="draft.zipSourceJobIds"><div v-for="source in fixedSources" :key="source.job_id"><el-checkbox :value="source.job_id">{{source.job_id}} · {{source.image_count}} 张</el-checkbox></div></el-checkbox-group><el-button v-if="fixedNext!==null" @click="loadFixedSources">加载更多来源</el-button><h3>正式 GT 标签</h3><el-checkbox-group v-model="draft.newLabelCodes"><el-checkbox v-for="code in projectLabels" :key="code" :value="code">{{code}}</el-checkbox></el-checkbox-group><el-checkbox :model-value="backgroundConfirmed" @update:model-value="setBackgroundConfirmation">我确认审核本次训练范围内全部背景素材</el-checkbox><el-button @click="previewFixed" :disabled="!draft.zipSourceJobIds.length">预览固定划分</el-button><div v-if="fixedPreview" aria-label="固定划分核验结果"><el-table :data="fixedRoleRows"><el-table-column prop="role" label="角色"/><el-table-column prop="total" label="素材"/><el-table-column prop="positive" label="正样本"/><el-table-column prop="negative" label="已确认负样本"/><el-table-column prop="pending" label="待确认"/><el-table-column prop="ineligible" label="资格不足"/></el-table><p>未指定 {{fixedPreview.unassigned}} 张 · 问题 {{fixedPreview.issue_count}} · 冲突 {{fixedPreview.conflict_count}}</p><ul v-if="fixedPreview.problems?.length"><li v-for="(problem,index) in fixedPreview.problems" :key="index">{{problem}}</li></ul></div></template><template v-else><div class="training-material-actions" role="group" aria-label="训练素材操作"><el-button class="material-primary-action" :title="`选择训练素材（当前正样本组 ${positive.count} 张）`" @click="picker='train'"><span aria-hidden="true">选素材</span><span class="action-count" aria-hidden="true">{{positive.count}}</span><span class="workspace-sr-only">选择训练素材 · 正样本组 {{positive.count}} 张</span></el-button><TrainingHistoricalMaterials v-if="draft.baseVersionId" :project-id="projectId" :algorithm-id="algorithmId"
    :version-id="draft.baseVersionId" :new-labels="draft.newLabelCodes" :disabled="busy||historicalScopeBlocked||stage==='unknown'||stage==='created'"
    :apply-selection="applyHistoricalTrain" />
  <el-button :title="`从公共池添加负样本（当前 ${negative.count} 张）`" @click="picker='negative'"><span aria-hidden="true">加公共负样本</span><span class="action-count" aria-hidden="true">{{negative.count}}</span><span class="workspace-sr-only">从公共池添加负样本 · {{negative.count}} 张</span></el-button></div><div class="training-material-summary" aria-label="训练素材数量汇总"><span>正样本 <strong>{{positive.count}}</strong> 张</span><span>负样本 <strong>{{negative.count}}</strong> 张</span><span>最终确认 {{train.count}} 张 · 合并后 {{train.count}} 张（去重）</span></div><p class="material-role-note">正式角色以当前目标标签核验为准。</p>
  <p v-if="historicalScopeBlocked&&draft.baseVersionId">当前冻结选择使用「仅本算法新素材」策略。清除原冻结选择后可加入上一版本训练素材。</p>
  <p v-if="historicalEvidence&&historicalEvidence.positiveRef===positive.reference&&historicalEvidence.versionId===draft.baseVersionId"
    role="status">本次确认复用历史 Train {{historicalEvidence.count}} 张 · 来源任务 {{historicalEvidence.taskId}}</p>
  <el-button v-if="negative.count&&!negative.reference" @click="checkPool">核验公共池负样本资格</el-button><p v-if="negative.reference">已通过角色筛选并冻结 {{negative.count}} 张负样本；提交时复核引用证据。</p><p v-if="poolEvidence">目标正样本 {{poolEvidence.counts.positive}} · 已确认负样本 {{poolEvidence.counts.confirmed_negative}} · 待确认 {{poolEvidence.pending_count}} · 待审核 {{poolEvidence.counts.pending_review}}</p><template v-if="negative.count&&!negativeReceiptCurrent"><div class="negative-task-confirmation"><el-button @click="previewNegatives" :disabled="busy">核验任务级负样本回执</el-button><template v-if="negativePreview"><p>本次将确认 {{negativePreview.counts?.confirmed_negative ?? 0}} 张任务级正式负样本（Train-only，不进入 Val 或独立 Test）。</p><el-checkbox v-model="negativeConfirmed">我确认在目标算法上下文中正式确认本次负样本</el-checkbox><el-button type="primary" :disabled="!negativeConfirmed||busy" @click="confirmNegatives">确认负样本范围</el-button></template></div></template><p v-else-if="negativeReceiptCurrent" role="status">已写入 {{negativeReceipt.length}} 条任务级正式负样本回执。</p><div class="split-configuration" role="group" aria-label="训练与评测分配"><el-form-item label="历史素材复用"><el-select v-model="draft.history_policy" :disabled="train.count>0"><el-option value="new_for_algorithm" label="仅本算法新素材"/><el-option value="include_history" label="包含历史"/></el-select></el-form-item><el-form-item label="Val 比例 %"><el-input-number v-model="draft.validationPercent" :min="1" :max="99"/></el-form-item><el-form-item v-if="draft.splitMode==='random_test_from_training_pool'" label="Test 比例 %"><el-input-number v-model="draft.experimentPercent" :min="1" :max="99"/></el-form-item><el-form-item v-else label="独立测试集"><el-button @click="picker='test'">选择独立 Test · {{test.count}} 张</el-button></el-form-item></div><p>Train 比例 {{100-draft.validationPercent-(draft.splitMode==='random_test_from_training_pool'?draft.experimentPercent:0)}}%；独立 Test 与训练素材不得重叠。</p><el-alert v-if="splitPercentError" :title="splitPercentError" type="error" :closable="false" role="alert"/><h3>正式 GT 标签</h3><p>标签来自已选素材的服务器正式标注摘要；选择素材后可选。</p><el-checkbox-group v-model="draft.newLabelCodes"><el-checkbox v-for="code in labels" :key="code" :value="code">{{code}}</el-checkbox></el-checkbox-group></template></section><div v-show="!embedded||step===2" class="creation-plan">
  <section class="creation-plan-controls" aria-label="训练模式与设备">
    <h2><el-icon><Cpu /></el-icon>训练模式与设备</h2>
    <div class="form-grid">
      <el-form-item label="队列优先级">
        <el-input-number v-model="draft.priority" :min="1" :max="999" :step="1" :precision="0"/>
        <small class="priority-hint">同一队列内，数值越小优先级越高。</small>
      </el-form-item>
      <el-form-item label="训练方案" class="training-mode-field">
        <div class="training-mode-cards" role="radiogroup" aria-label="训练方案">
          <button v-for="card in modeCards" :key="card.mode" type="button" class="training-mode-card" :class="{selected:card.selected}"
            role="radio" :aria-checked="card.selected" :data-mode="card.mode" :disabled="busy||!ready" @click="setTrainingMode(card.mode)">
            <span class="mode-card-head"><strong>{{card.label}}</strong><span v-if="card.selected" class="mode-card-selected">已选</span></span>
            <span class="mode-card-desc">{{card.description}}</span>
            <span class="mode-card-params">{{card.params}}</span>
          </button>
        </div>
      </el-form-item>
      <el-form-item label="设备" :data-device-state="deviceState">
        <el-select v-model="draft.resource.device" :disabled="busy||deviceState!=='ready'" aria-label="训练设备">
          <el-option value="auto" label="自动"/>
          <el-option v-for="row in devices" :key="row.id" :value="row.id" :label="row.label" :disabled="row.available===false"/>
        </el-select>
        <p v-if="deviceState==='idle'||deviceState==='loading'" class="device-read-state" role="status">正在读取训练设备，完成后选择…</p>
        <div v-else-if="deviceState==='failed'||deviceState==='unavailable'" class="device-read-state device-read-error" role="alert">
          <span>{{deviceState==='unavailable'?'训练设备暂不可用：':'训练设备读取失败：'}}{{deviceError||'请重试读取'}}</span>
          <el-button link type="primary" native-type="button" :disabled="busy" @click="retryTrainingDevices">重试读取</el-button>
        </div>
      </el-form-item>
    </div>
  </section>
<section class="training-key-params" aria-label="关键训练参数">
  <header><h3>关键参数</h3><span>{{effectiveImgszState.pending?'正在读取方案参数…':`当前方案：${trainingModeLabels[draft.trainingMode]||draft.trainingMode} · 图像尺寸来源：${imgszSourceLabel}`}}</span></header>
  <div class="key-param-grid">
    <div v-for="item in keyParamCards" :key="item.label" class="key-param-card" :class="{invalid:item.invalid}" :data-param="item.label">
      <span>{{item.label}}</span><strong>{{item.value}}</strong>
      <small v-if="item.note">{{item.note}}</small>
      <el-button v-if="item.label==='图像尺寸'&&(imgszSourceKey==='user'||imgszSourceKey==='unknown'||item.invalid)" link type="primary" size="small" :disabled="busy||!ready" @click="resetImgszDefault">恢复默认</el-button>
    </div>
  </div>
</section>
<section v-if="draft.trainingMode==='custom'" aria-label="常用训练参数">
<h2><el-icon><Setting /></el-icon>常用训练参数</h2>
<div class="form-grid">
  <el-form-item label="Epochs"><el-input-number v-model="draft.config.epochs" :min="1" :max="2000"/></el-form-item>
  <el-form-item label="图像尺寸"><div class="imgsz-field"><el-input-number :model-value="draft.config.imgsz as any" :step="32" @update:model-value="setImgszValue"/><small class="imgsz-source">来源：{{imgszSourceLabel}}</small></div></el-form-item>
  <el-form-item label="早停耐心"><el-input-number v-model="draft.config.patience" :min="0"/></el-form-item>
</div>
</section>
<details class="training-advanced"><summary>高级参数 · {{draft.trainingMode==='custom'?'自定义值生效':'预设模式由正式策略决定参数'}}</summary><div class="form-grid">
<el-form-item label="资源策略档位"><el-select v-model="draft.resource.profile" :disabled="draft.trainingMode!=='custom'"><el-option value="performance" label="性能优先"/><el-option value="balanced" label="均衡"/><el-option value="stability" label="稳定优先"/></el-select></el-form-item>
<el-form-item label="精度"><el-select v-model="draft.config.precision"><el-option value="auto" label="自动"/><el-option value="fp16" label="FP16"/><el-option value="fp32" label="FP32"/></el-select></el-form-item>

<details class="parameter-source-details"><summary>参数来源（展开查看）</summary><ul class="parameter-sources"><li v-for="item in parameterSources" :key="item.label">{{item.label}}：{{item.value}} · {{item.source}}</li><li>权重 dtype：{{inheritedActual.weight_dtype||inheritedActual.model_dtype||'未取得（服务端尚未记录该基座的训练权重精度）'}}</li></ul></details>
<el-form-item v-for="[key,label] in (draft.trainingMode==='custom'?numericFields.slice(3):numericFields)" :key="key" :label="label"><el-input-number v-model="draft.config[key]" :disabled="draft.trainingMode!=='custom'"/></el-form-item><el-form-item label="Batch"><el-input-number v-model="draft.resource.batch" :disabled="draft.trainingMode!=='custom'"/></el-form-item><el-form-item label="Workers"><el-input-number v-model="draft.resource.workers" :disabled="draft.trainingMode!=='custom'"/></el-form-item><el-form-item label="Cache"><el-select v-model="draft.resource.cache" :disabled="draft.trainingMode!=='custom'"><el-option v-for="value in ['False','True','ram','disk']" :key="value" :value="value" :label="value"/></el-select></el-form-item><el-form-item label="评测指标"><el-select v-model="draft.config.eval_metric" :disabled="draft.trainingMode!=='custom'"><el-option value="map50" label="mAP50"/><el-option value="map50_95" label="mAP50-95"/></el-select></el-form-item><el-form-item label="Optimizer"><el-input v-model="draft.config.optimizer" :disabled="draft.trainingMode!=='custom'"/></el-form-item><el-checkbox v-for="[key,label] in booleanFields" :key="key" v-model="draft.config[key]" :disabled="draft.trainingMode!=='custom'">{{label}}</el-checkbox></div></details><details class="training-advanced"><summary>跨设备颜色鲁棒性</summary><p v-if="draft.splitMode==='fixed_zip_train_val_test'">固定 ZIP 划分使用已确认的原始成员。若全局启用了增强，请关闭本任务的跨设备颜色鲁棒性。</p><p v-else>仅训练集生成增强副本，Val 与 Test 保留原图；实际增强数量以 Worker 回执为准。</p><el-select v-model="draft.robustness_policy.mode" @change="robustnessMode"><el-option value="inherit" label="继承全局默认"/><el-option value="enabled" label="本任务启用"/><el-option value="disabled" label="本任务禁用"/></el-select><template v-if="draft.robustness_policy.mode==='enabled'"><el-select v-model="draft.robustness_policy.selection.mode"><el-option value="ratio" label="按训练集比例"/><el-option value="count" label="按数量"/><el-option value="manual" label="手动选图"/></el-select><el-input-number v-if="draft.robustness_policy.selection.mode==='ratio'" v-model="draft.robustness_policy.selection.ratio" :min="1" :max="100"/><el-input-number v-if="draft.robustness_policy.selection.mode==='count'" v-model="draft.robustness_policy.selection.count" :min="1"/><div v-if="draft.robustness_policy.selection.mode==='manual'"><el-button :disabled="!train.count" @click="picker='robustness'">选择训练范围内增强原图</el-button><span>已选 {{draft.robustness_policy.selection.image_ids?.length||0}} 张</span></div><el-form-item label="每图副本数"><el-input-number v-model="draft.robustness_policy.copies" :min="1" :max="3"/></el-form-item><el-form-item label="随机种子"><el-input-number v-model="draft.robustness_policy.seed" :min="0"/></el-form-item><el-checkbox-group v-model="draft.robustness_policy.presets"><el-checkbox v-for="value in ['bt601_limited','bt601_full','bt709_limited','bt709_full']" :key="value" :value="value">{{value}}</el-checkbox></el-checkbox-group></template></details><details class="training-advanced"><summary>训练结束自动转换</summary><el-checkbox-group v-model="draft.config.auto_convert_targets"><el-checkbox value="ascend">华为 Atlas</el-checkbox><el-checkbox value="rockchip">瑞芯微</el-checkbox><el-checkbox value="sophon">算能</el-checkbox></el-checkbox-group></details><section v-if="draft.splitMode!=='fixed_zip_train_val_test'"><h2>正式素材诊断</h2><el-button :disabled="busy||!train.count" @click="diagnose">执行正式素材诊断</el-button><template v-if="diagnosis"><p>问题 {{diagnosis.issue_count||0}} 项；每次最多展示 50 项。内容重叠须回到 Train / Test 选择调整，不提供直接排除。</p><el-checkbox-group v-model="diagnosisSelected"><div v-for="row in (diagnosis.items||[])" :key="row.image_id+':'+row.issue_type"><el-checkbox :value="row.image_id" :disabled="!!draft.trainSelectionRef||(diagnosis.items||[]).some((item:any)=>item.image_id===row.image_id&&item.issue_type==='content_hash_leakage')">{{row.filename||row.image_id}} · {{row.issue_type}}</el-checkbox></div></el-checkbox-group><el-button :disabled="busy||!!draft.trainSelectionRef||!diagnosisSelected.length" @click="resolveExclusion">核验人工选择的排除范围</el-button></template><el-dialog align-center append-to-body :model-value="!!resolvedExclusion" title="确认仅调整本次训练选择" :close-on-click-modal="false" @close="resolvedExclusion=null"><p>将从本次 Train / Test 选择排除 {{resolvedExclusion?.matching_image_ids?.length||0}} 张；保留素材库、正式 GT 与历史证据。</p><el-checkbox v-model="exclusionConfirmed">我已审核上述问题，确认仅从本次训练选择中排除</el-checkbox><template #footer><el-button @click="resolvedExclusion=null">取消</el-button><el-button :disabled="!exclusionConfirmed||busy" @click="applyExclusion">确认排除并重新核验</el-button></template></el-dialog></section><section v-if="draft.splitMode!=='fixed_zip_train_val_test'"><h2>评测与背景核验</h2><p v-if="benchmarkState==='loading'" class="region-loading" role="status" data-region="benchmark">正在读取固定 Test 基准…</p><div v-else-if="benchmarkState==='failed'" class="region-error" role="alert" data-region="benchmark"><span>{{benchmark?.reason||'固定 Test 基准读取失败'}}</span><el-button link type="primary" :disabled="busy" @click="retryBenchmarkRegion">重试读取基准</el-button></div><p v-if="recommendation">实时建议仅作参考，不覆盖当前草稿：{{ recommendation.recommendation||recommendation }}</p><el-checkbox v-model="draft.benchmarkReuseEnabled" :disabled="!benchmark?.available||!!source">复用当前版本基准 Test · {{benchmark?.test_image_count||0}} 张</el-checkbox><p v-if="benchmarkState!=='failed'">{{benchmark?.reason}}</p><el-checkbox :model-value="backgroundConfirmed" @update:model-value="setBackgroundConfirmation">我确认审核本次训练范围内全部背景素材，允许后台正式资格核验</el-checkbox><el-button @click="previewNegatives" :disabled="busy||!train.count||(!!draft.trainSelectionRef&&(!negative.count||!!negative.reference))">预览待确认负样本证据</el-button><template v-if="negativePreview"><p>待确认 {{negativePreview.pending_count}} 张</p><ul><li v-for="row in negativePreview.pending_preview" :key="row.image_id">{{row.filename||row.image_id}}</li></ul><el-checkbox v-model="negativeConfirmed">我已人工核对当前标签目标不存在，确认以上负样本证据</el-checkbox><el-button :disabled="busy||!negativeConfirmed" @click="confirmNegatives">确认负样本</el-button></template></section></div></div>
<aside class="training-summary" aria-label="训练摘要">
  <h2><el-icon><Setting /></el-icon>本次训练摘要</h2>
  <p v-if="!ready" class="summary-loading" role="status">正在读取训练配置…</p>
  <dl v-else>
    <div v-if="currentVersionName"><dt>当前使用版本</dt><dd>{{currentVersionName}}</dd></div>
    <div v-if="latestVersion&&currentVersionName!==(latestVersion.version_name||latestVersion.version_id)"><dt>最新业务版本</dt><dd>{{latestVersion.version_name||latestVersion.version_id}}</dd></div>
    <div><dt>本次训练基座</dt><dd>{{baseSummaryLabel}}</dd></div>
    <div v-if="baseMode==='mother'&&draft.config.model&&selectedMotherLabel&&selectedMotherLabel!==draft.config.model"><dt>母模型资产引用</dt><dd class="workspace-ellipsis" :title="draft.config.model"><code>{{draft.config.model}}</code></dd></div>
    <div><dt>运行资源</dt><dd>{{target?.name||'尚未选择'}}</dd></div>
    <template v-if="embedded">
      <div><dt>训练算法</dt><dd>{{asset?.name||algorithmId}}</dd></div>
      <div><dt>队列优先级</dt><dd>{{draft.priority??'未设置'}}</dd></div>
      <div><dt>设备策略</dt><dd>{{devices.find(row=>row.id===draft.resource.device)?.label||draft.resource.device||'自动'}}</dd></div>
      <div v-for="item in parameterSources.filter(item=>['图像尺寸','Epochs','精度'].includes(item.label))" :key="item.label"><dt>{{item.label}}</dt><dd>{{item.value??'未指定'}}</dd></div>
      <div v-if="draft.splitMode!=='fixed_zip_train_val_test'"><dt>Val 比例</dt><dd>{{draft.validationPercent}}%</dd></div>
      <div v-if="draft.splitMode==='random_test_from_training_pool'"><dt>Test 比例</dt><dd>{{draft.experimentPercent}}%</dd></div>
      <div v-if="fixedPreview"><dt>固定划分预检</dt><dd>{{fixedPreview.issue_count||0}} 项问题 · {{fixedPreview.conflict_count||0}} 项冲突</dd></div>
      <div v-else-if="diagnosis"><dt>素材诊断</dt><dd>{{diagnosis.issue_count||0}} 项问题</dd></div>
    </template>
    <div v-if="draft.splitMode==='fixed_zip_train_val_test'"><dt>固定 ZIP 来源</dt><dd>{{draft.zipSourceJobIds.length}} 项</dd></div>
    <div v-else><dt>已选训练素材</dt><dd>{{train.count}} 张</dd></div>
    <div v-if="draft.splitMode==='independent_test_set'"><dt>独立 Test</dt><dd>{{test.count}} 张</dd></div>
    <div v-if="draft.newLabelCodes.length"><dt>正式 GT 标签</dt><dd>{{draft.newLabelCodes.length}} 项</dd></div>
    <div v-if="draft.baseVersionId"><dt>继承标签</dt><dd>{{inheritedLabelCodes.length}} 项<template v-if="inheritedLabelCodes.length"> · 不会因未选素材而删除</template></dd></div>
    <div v-if="addedLabelCodes.length"><dt>本次新增</dt><dd>{{addedLabelCodes.join('、')}}</dd></div>
    <div v-if="conflictingLabelCodes.length" class="warn"><dt>映射冲突</dt><dd>{{conflictingLabelCodes.join('、')}} 已由基座继承，请勿重复新增</dd></div>
    <div v-if="platformMissingLabelCodes.length" class="warn"><dt>平台缺失</dt><dd>{{platformMissingLabelCodes.join('、')}} 尚未在项目标签库登记</dd></div>
  </dl>
  <div v-show="ready&&(!embedded||step===1)">
  <ModelTransferPlan
    :project-id="projectId" :algorithm-id="algorithmId" :model="effectiveTransferModel" :framework="transferFramework"
    :train-labels="draft.newLabelCodes" :base-version-id="draft.baseVersionId"
    :advanced-label-config="advancedLabels"
    :pretrained="draft.config.pretrained !== false"
    :strategy="String(draft.config.transfer_strategy || 'auto')"
    :mappings="Array.isArray(draft.config.base_label_mapping) ? draft.config.base_label_mapping : []"
    :has-previous-version="Boolean(draft.baseVersionId)"
    @update:strategy="value => draft.config.transfer_strategy = value"
    @update:mappings="value => draft.config.base_label_mapping = value" @preview="transferPreview = $event"/>
  <TrainingAdvancedLabels :project-id="projectId" :algorithm-id="algorithmId" :base-version-id="draft.baseVersionId"
    :preview="transferPreview" :config="advancedLabels" @apply="applyOutputLabels"/>
  <details v-if="inheritedLabelCodes.length" class="training-inherited-labels"><summary>继承标签顺序（来自训练基座）</summary><ol><li v-for="code in inheritedLabelCodes" :key="code">{{code}}</li></ol><p>类别顺序以基座为准；新增标签追加在后，平台不会因本次素材未覆盖而删除继承类别。</p></details>
  </div>
  <p v-if="ready" class="summary-status" role="status">{{stage==='idle'?'提交前核验训练资格与素材范围':stageLabel}}</p>
</aside>
</div>
<TrainingCreationConfirmation :open="finalConfirm" :busy="busy" :groups="confirmGroups" :preview="preview" :error="error"
 @dismiss="finalConfirm=false" @confirm="submit" @closed="focusReceiptRecovery"/>
<footer v-if="!embedded"><el-button v-if="stage==='unknown'" ref="receiptRecoveryButton" :disabled="busy" :loading="busy" @click="recover">核验原任务结果</el-button><el-button type="primary" native-type="submit" :disabled="busy||!ready||legacyBlocking||stage==='unknown'||stage==='created'">核验并创建训练</el-button><a v-if="stage==='created'" :href="'/app/#/projects/'+encodeURIComponent(projectId)+'/training/tasks?task='+encodeURIComponent(taskId)">查看训练任务</a><span v-if="taskId">任务 {{taskId}} · {{stageLabel}}</span></footer></el-form><el-dialog append-to-body :model-value="!!picker" title="选择训练素材" width="min(1180px, calc(100vw - 24px))" align-center :close-on-click-modal="false" @close="closeMaterialPicker"><TrainingMaterials v-if="picker" :key="picker" :applying="!!pickerApply" :apply-error="pickerError" :project-id="projectId" :draft-scope="draftScope" :identity="identity" :role="picker==='test'?'test':'train'" :pool-only="picker==='negative'" :positive-only="picker==='train'" :explicit-only="picker==='robustness'" :hide-full-workbench="!!source" :train-scope="{reference:draft.trainSelectionRef,ids:draft.materialIds,count:draft.trainSelectionCount}" :allowed-reference="picker==='robustness'?draft.trainSelectionRef:undefined" :allowed-ids="picker==='robustness'&&!draft.trainSelectionRef?draft.materialIds:undefined" :initial="picker==='robustness'?{ids:draft.robustness_policy.selection.image_ids||[],count:draft.robustness_policy.selection.image_ids?.length||0}:picker==='train'?positive:picker==='negative'?negative:test" @confirm="selected" @cancel="closeMaterialPicker"/></el-dialog></div><footer v-if="embedded" class="creation-footer">
 <el-button class="creation-cancel" :disabled="stage==='checking'" @click="emit('cancel')">{{stage==='created'?'关闭':'取消'}}</el-button>
 <el-button v-if="step>1&&stage==='idle'" :disabled="busy||!ready" @click="changeStep(step-1)">上一步</el-button>
 <el-button v-if="step<3" type="primary" :disabled="busy||!ready" @click="changeStep(step+1)">下一步</el-button>
 <el-button v-else-if="stage==='unknown'" ref="receiptRecoveryButton" :disabled="busy" :loading="busy" @click="recover">核验原任务结果</el-button>
 <el-button v-else-if="stage==='created'" type="primary" :disabled="busy" @click="emit('viewTask',taskId)">查看训练任务</el-button>
 <el-button v-else type="primary" native-type="submit" :form="formId" :disabled="busy||!ready||legacyBlocking">核验并创建训练</el-button>
 <span v-if="taskId" role="status">任务 {{taskId}} · {{stageLabel}}</span>
</footer></section></template>
<style scoped>
.training-mode-field{grid-column:1/-1}
.training-mode-cards{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;width:100%}
.training-mode-card{display:grid;gap:4px;text-align:start;min-width:0;min-height:86px;padding:10px;border:1px solid var(--ui-border);border-radius:var(--ui-radius-control);background:var(--ui-surface);color:var(--ui-text-secondary);font:inherit;cursor:pointer;transition:border-color var(--ui-motion-fast) var(--ui-ease),background-color var(--ui-motion-fast) var(--ui-ease)}
.training-mode-card:hover:enabled{border-color:var(--ui-control-hover-border);background:var(--ui-action-neutral-hover)}
.training-mode-card.selected,.training-mode-card[aria-checked="true"]{border-color:var(--ui-primary);background:var(--ui-primary-soft);color:var(--ui-text);box-shadow:0 0 0 1px var(--ui-primary)}
.training-mode-card:focus-visible{outline:2px solid var(--ui-focus);outline-offset:2px}
.training-mode-card:disabled{cursor:default;opacity:.72}
.mode-card-head{display:flex;align-items:center;justify-content:space-between;gap:6px}
.mode-card-head strong{font-size:14px;color:var(--ui-text)}
.mode-card-selected{font-size:11px;font-weight:600;color:var(--ui-primary-strong)}
.mode-card-desc{font-size:12px;line-height:1.45;overflow-wrap:anywhere}
.mode-card-params{font-size:12px;font-weight:600;line-height:1.45;color:var(--ui-text-secondary);overflow-wrap:anywhere}
.training-key-params{display:grid;gap:8px;padding:12px 14px;border:1px solid var(--el-border-color-lighter);border-radius:var(--el-border-radius-base);background:var(--workspace-surface)}
.training-key-params header{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:4px 12px}
.training-key-params h3{margin:0;font-size:14px}
.training-key-params header span{font-size:12px;color:var(--workspace-muted)}
.key-param-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,120px),1fr));gap:8px}
.key-param-card{display:grid;gap:3px;min-width:0;padding:8px 10px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-control);background:var(--workspace-page)}
.key-param-card>span{font-size:12px;color:var(--workspace-muted)}
.key-param-card>strong{font-size:14px;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
.key-param-card>small{font-size:11px;color:var(--workspace-muted)}
.key-param-card.invalid{border-color:var(--el-color-danger-light-5);background:var(--el-color-danger-light-9)}
.key-param-card.invalid small{color:var(--el-color-danger)}
.imgsz-field{display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px}
.imgsz-source{font-size:12px;color:var(--workspace-muted)}
.parameter-source-details{margin:4px 0 0;font-size:12px;color:var(--workspace-muted)}
.parameter-source-details summary{cursor:pointer}
.training-material-actions{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.training-material-actions :deep(.el-button){margin:0}
.material-primary-action{font-weight:600}
.action-count{display:inline-flex;align-items:center;justify-content:center;min-width:18px;height:18px;margin-inline-start:5px;padding:0 5px;border-radius:9px;background:var(--el-fill-color-dark);color:var(--ui-text-secondary);font-size:11px;font-variant-numeric:tabular-nums}
.training-material-summary{display:flex;flex-wrap:wrap;gap:6px 16px;margin:8px 0 0;font-size:13px;color:var(--ui-text-secondary);font-variant-numeric:tabular-nums}
.training-material-summary strong{color:var(--ui-text)}
.material-role-note{margin:6px 0 0;font-size:12px;color:var(--ui-text-secondary)}
@media(max-width:720px){.training-mode-cards{grid-template-columns:repeat(2,minmax(0,1fr))}}
.creation-single .training-main:empty{display:none}
@media(min-width:800px){.creation-single .training-summary dl{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));column-gap:24px}}

.creation-iteration{display:flex;align-items:center;gap:12px;padding:8px 12px;margin-bottom:12px;border:1px solid var(--ui-border);border-radius:8px;background:var(--workspace-page);font-size:13px}
.creation-iteration span,.creation-iteration small{color:var(--workspace-muted)}
.creation-iteration small{display:block;overflow-wrap:anywhere}
.creation-steps{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;list-style:none;margin:0 0 12px;padding:0 0 12px;border-bottom:1px solid var(--ui-border);color:var(--workspace-text-secondary,#475569)}
.creation-steps button{width:100%;min-height:42px;display:flex;justify-content:center;align-items:center;gap:6px;padding:4px 8px;border:1px solid var(--ui-border);border-radius:7px;background:var(--workspace-page);color:inherit;font:inherit;font-weight:600;cursor:pointer}
.creation-steps button[aria-pressed="true"]{color:var(--ui-primary-strong);border-color:var(--ui-primary);background:var(--ui-primary-soft)}
.creation-steps button:enabled:hover{background:var(--ui-action-neutral-hover)}
.creation-steps button:focus-visible{outline:2px solid var(--ui-focus);outline-offset:2px}
.creation-steps button:disabled{cursor:default}
.creation-steps button:disabled:not([aria-pressed="true"]){background:var(--ui-surface-muted);color:var(--ui-text-secondary);border-color:var(--ui-border-soft)}
.creation-steps span{font-variant-numeric:tabular-nums}
.native-training-create .creation-step-heading{font-size:18px;margin:14px 0 8px}
.creation-plan{display:grid;gap:16px}
.priority-hint{display:block;flex-basis:100%;color:var(--workspace-muted)}
.creation-plan-controls{padding:14px;background:var(--workspace-surface);border:1px solid var(--el-border-color-lighter);border-radius:var(--el-border-radius-base)}
.creation-single.training-layout{grid-template-columns:minmax(0,1fr)}
.native-training-create .creation-footer{justify-content:flex-end;padding:12px 0 max(8px,env(safe-area-inset-bottom));background:var(--el-bg-color)}
.creation-cancel{margin-inline-end:auto}

.native-training-create { max-width: 1440px; margin: auto; min-width: 0; }
.training-journal-warning { margin-bottom:var(--ui-space-3); }
.training-recovery-panel{display:grid;gap:6px;margin:0 0 12px;padding:10px 12px;border:1px solid var(--ui-border);border-radius:var(--ui-radius-control);background:var(--workspace-page);font-size:13px;line-height:1.55}
.training-recovery-panel h3{margin:0;font-size:14px}
.training-recovery-panel p{margin:0;overflow-wrap:anywhere}
.recovery-actions{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.recovery-actions small{font-size:12px;color:var(--workspace-muted)}
.region-loading { margin:6px 0; padding:7px 10px; border:1px dashed var(--ui-border-soft); border-radius:var(--ui-radius-control); background:var(--workspace-page); color:var(--workspace-muted); font-size:12px; }
.region-error { display:flex; flex-wrap:wrap; align-items:center; gap:6px 10px; margin:6px 0; padding:7px 10px; border:1px solid var(--el-color-danger-light-5); border-radius:var(--ui-radius-control); background:var(--el-color-danger-light-9); color:var(--el-color-danger-dark-2); font-size:12px; overflow-wrap:anywhere; }
.training-identity { display:flex;align-items:flex-start;justify-content:space-between;gap:16px;border-bottom:1px solid var(--workspace-line);padding-block:4px 16px;margin-bottom:16px; }
.training-identity h2 { margin:3px 0 0;font-size:23px;letter-spacing:-.025em;overflow-wrap:anywhere; }
.training-identity p { margin:5px 0 0;font-size:13px; }
.identity-caption { color:var(--workspace-muted);font-size:12px;font-weight:600; }
.training-layout { display:grid;grid-template-columns:minmax(0,1fr) clamp(220px,23%,290px);gap:16px;align-items:start;margin-top:12px; }
.training-main, .training-summary { min-width:0; }
.training-summary { position:sticky;top:calc(var(--ui-shell-header) + var(--ui-space-3));background:var(--workspace-surface);border:1px solid var(--ui-border-soft);border-radius:var(--workspace-radius);padding:var(--ui-space-4);box-shadow:var(--ui-shadow-panel); }
.training-summary dl { margin:0; }
.training-summary dl div { display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.18fr);align-items:baseline;gap:var(--ui-space-2);padding:var(--ui-space-2) 0;border-block-start:1px solid var(--ui-border-soft); }
.training-summary dt { color:var(--workspace-muted);font-size:12px; }
.training-summary dd { margin:0;font-size:var(--ui-font-secondary);font-weight:600;overflow-wrap:anywhere;font-variant-numeric:tabular-nums;text-align:end; }
.training-summary dt { min-width:0; }
.training-summary .summary-status { margin:4px 0 0;border-radius:6px;padding:9px 10px;background:var(--workspace-page);font-size:12px; }
.training-summary .summary-loading { margin:4px 0 0;border-radius:6px;padding:9px 10px;background:var(--workspace-page);font-size:12px;color:var(--workspace-muted); }
.training-summary dl div.warn dd { color:var(--el-color-warning-dark-2); }
.training-inherited-labels { margin:10px 0 0;font-size:12px;color:var(--workspace-muted); }
.training-inherited-labels summary { cursor:pointer;font-weight:600;color:var(--workspace-text); }
.training-inherited-labels ol { margin:8px 0 0;padding-left:20px;display:grid;gap:2px;max-height:180px;overflow:auto; }
.training-inherited-labels p { margin:6px 0 0;line-height:1.6; }
.parameter-sources { margin:0;padding-left:18px;font-size:12px;line-height:1.7;color:var(--workspace-muted); }
.base-block-actions { margin:6px 0 0;font-size:12px;line-height:1.7;color:var(--workspace-muted); }
.base-block-actions a { margin-left:10px;color:var(--el-color-primary);text-decoration:none; }
.base-block-actions a:hover { text-decoration:underline; }
.base-card { margin:0 0 12px;padding:12px 14px;border:1px solid var(--el-border-color);border-radius:8px;background:var(--el-fill-color-blank); }
.base-card-head { display:flex;flex-wrap:wrap;gap:6px 12px;align-items:baseline;margin-bottom:8px; }
.base-card-head span { font-size:12px;color:var(--workspace-muted); }
.base-facts { display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,220px),1fr));gap:6px 18px;margin:0; }
.base-facts dt { font-size:12px;color:var(--workspace-muted); }
.base-facts dd { margin:2px 0 0;font-size:13px;overflow-wrap:anywhere; }
.base-facts .mono { font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12px; }
.training-resource-notes { display:grid;gap:var(--ui-space-1); }
.base-hint { margin:0;font-size:12px;color:var(--workspace-muted); }
.base-hint p { margin:6px 0 0; }
.training-resource-notes .base-warning {
  margin:0;padding:6px 9px;border-radius:var(--ui-radius-control);
  background:var(--el-color-warning-light-9);color:var(--ui-warning);font-size:12px;
}
.base-block-code, .base-block-solution { margin:4px 0 0;font-size:12px;color:var(--workspace-muted);overflow-wrap:anywhere; }
.base-technical { margin-top:8px; }
.env-upload { display:flex;flex-direction:column;align-items:flex-start;gap:6px;margin-top:8px;font-size:12px;cursor:pointer; }
.env-upload input { max-width:100%; }
.base-unavailable { margin:0 0 10px;font-size:12px;line-height:1.6;color:var(--el-color-warning-dark-2); }
.base-unavailable span { display:inline-block;margin-right:10px; }
.native-training-create h2:not(.training-identity h2) { font-size:16px;margin:0 0 12px;display:flex;align-items:center;gap:8px; }
.native-training-create p { color:var(--workspace-muted);overflow-wrap:anywhere; }
.form-grid { display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,155px),1fr));gap:0 12px; }
.form-grid :deep(.el-select) { width:100%; }
.split-fields { max-width:290px; }
.split-configuration { display:grid;grid-template-columns:minmax(175px,230px) minmax(145px,155px) minmax(145px,auto);align-items:start;gap:0 16px;margin-top:12px; }
@media(max-width:800px) { .split-configuration { grid-template-columns:repeat(auto-fit,minmax(min(100%,145px),1fr));gap:0 12px; } }

.training-main > section, .training-main > details, section.inline-algorithm-picker { min-width:0;background:var(--workspace-surface);padding:16px;margin-block:0 12px;border:1px solid var(--workspace-line);border-radius:var(--workspace-radius); }
.training-advanced[open] summary { margin-bottom:14px; }
.native-training-create summary { font-weight:600;cursor:pointer; }
.native-training-create footer { position:sticky;bottom:0;z-index:2;background:var(--workspace-surface,#fff);border-top:1px solid var(--workspace-line);display:flex;flex-wrap:wrap;gap:8px 12px;align-items:center;padding:10px 12px;margin-top:4px; }
.native-training-create.is-embedded{display:flex;flex:1;flex-direction:column;min-height:0;min-width:0;margin:0}
.is-embedded .creation-scroll{flex:1;overflow:auto;min-height:0;overscroll-behavior:contain}
.is-embedded .training-summary{top:0;background:var(--workspace-page);box-shadow:none}
.is-embedded .training-summary dd{text-align:right}
.native-training-create.is-embedded .creation-footer{position:static;margin-top:0;flex-shrink:0}
@media(max-width:600px){
 .creation-steps{gap:4px;padding-inline:8px}
 .creation-steps button{font-size:12px;padding-inline:4px;gap:3px}
 .creation-iteration{margin-inline:8px}
 .is-embedded .creation-scroll{padding:12px}
 .native-training-create.is-embedded .creation-footer{padding:8px 12px max(8px,env(safe-area-inset-bottom));gap:6px}
 .creation-footer :deep(.el-button + .el-button){margin-left:0}
}
@supports (backdrop-filter:blur(8px)) {
  .native-training-create footer { background:color-mix(in srgb,var(--workspace-surface,#fff) 90%,transparent);backdrop-filter:blur(8px); }
}
@media (max-width:1000px) { .training-layout { grid-template-columns:minmax(0,1fr); } .training-summary { position:static; } }
.mother-model-option { display:flex; align-items:center; gap:12px; min-width:0; }
.mother-model-option strong, .mother-model-option span { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.mother-model-option span { margin-left:auto; color:var(--workspace-muted, #606266); font-size:12px; }
</style>

<style scoped>
.training-identity { padding-bottom:12px; margin-bottom:12px; }
.training-layout { gap:12px; }
.training-main > section, .training-main > details { padding:14px; margin-bottom:10px; }
.training-main > section:first-child .form-grid { grid-template-columns:repeat(3,minmax(0,1fr)); }
.training-main > section:first-child .inherited-resource-grid { grid-template-columns:repeat(auto-fit,minmax(min(100%,160px),1fr)); }
.training-main :deep(.el-form-item) { margin-bottom:14px; }
.device-read-state { margin:4px 0 0; color:var(--workspace-muted); font-size:12px; line-height:1.5; }
.device-read-error { display:flex; align-items:center; flex-wrap:wrap; gap:6px; color:var(--el-color-danger); }
.device-read-error .el-button { padding:0; height:auto; }
.training-main :deep(.el-form-item__label) { line-height:1.4; padding-bottom:5px; }
.training-main :deep(.el-checkbox) {
  align-items:flex-start;max-inline-size:100%;block-size:auto;min-block-size:var(--ui-control-height);
  padding-block:5px;white-space:normal;line-height:1.5;
}
.training-main :deep(.el-checkbox__input) { flex:none;margin-block-start:.2em; }
.training-main :deep(.el-checkbox__label) { min-inline-size:0;white-space:normal;overflow-wrap:anywhere; }
.training-summary { padding:14px; }
.training-summary dl div { padding:7px 0; gap:3px; }
.training-summary dd { line-height:1.4; }
.training-summary .summary-status { line-height:1.5; }
.native-training-create summary:focus-visible { outline:2px solid var(--el-color-primary); outline-offset:3px; }
@media(max-width:800px) { .training-main > section:first-child .form-grid { grid-template-columns:repeat(auto-fit,minmax(min(100%,155px),1fr)); } }
</style>
