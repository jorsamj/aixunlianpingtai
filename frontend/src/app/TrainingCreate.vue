<script setup lang="ts">
import {computed,reactive,ref,onBeforeUnmount,watch} from 'vue';
import {useRoute,useRouter} from 'vue-router';
import {ElDialog} from 'element-plus';
import {Cpu, Files, Search, Setting} from '@element-plus/icons-vue';
import {request} from './http';
import {useWorkspace} from './main';
import TrainingMaterials from './TrainingMaterials.vue';
import {removeResolvedTrainingMaterials} from '../../../static/modules/training-material-summary-runtime.js';
import {createTrainingDraft,trainingConfigurationDefaults,trainingInheritedDefaults,trainingInheritedActual,trainingBaseVersionFromAlgorithm,trainingDraftToRequest} from '../../../static/modules/training-draft.js';
import {trainingModePreset,trainingModePresetFrom,buildTrainingStartPayload} from '../../../static/modules/training-submit.js';
import * as trainingApi from './training-api';
import {localizedReason,verificationReasonText,verificationStatusLabel} from './verification-reasons';
import {isDigest,readIteration,readTrainingSource,type IterationSource} from '../api/training-iteration';
const router=useRouter();
const route=useRoute(),projectId=String(route.params.projectId),algorithmId=String(route.params.algorithmId||route.query.algorithm||'');
const username=useWorkspace().username;
const sourceQuery=(key:string)=>typeof route.query[key]==='string'?String(route.query[key]):'';
const requestedSource=sourceQuery('source_version')||sourceQuery('action')||sourceQuery('evaluation')||sourceQuery('supplement');
const source:IterationSource|undefined=requestedSource?{projectId,algorithmId,versionId:sourceQuery('source_version'),
 actionId:sourceQuery('action'),evaluationId:sourceQuery('evaluation'),candidateSetId:sourceQuery('supplement')}:undefined;
const draftScope=JSON.stringify(source?[username,projectId,algorithmId,source.actionId,source.candidateSetId]:[username,projectId,algorithmId]);
const draftStorageKey='native-training:'+draftScope;
const unionStorageKey='training-selection-union:'+JSON.stringify([useWorkspace().username,projectId,algorithmId]);
let savedDraft:any=null;try{savedDraft=JSON.parse(sessionStorage.getItem(draftStorageKey)||'null')}catch{}
type AlgorithmOption={id:string;name?:string};
const algorithmOptions=ref<AlgorithmOption[]>([]),algorithmQuery=ref(''),algorithmPage=ref(1),algorithmTotal=ref(0);
const choosingAlgorithm=ref(!algorithmId),algorithmBusy=ref(false),algorithmError=ref('');
let algorithmRequest=0;
async function searchAlgorithms(){
 const requestId=++algorithmRequest;
 algorithmBusy.value=true;
 algorithmError.value='';
 try{
  const result=await request<{items:AlgorithmOption[];total:number}>(`/api/v12/projects/${encodeURIComponent(projectId)}/algorithms?summary_only=true&asset_view=true&page=${algorithmPage.value}&page_size=20&query=${encodeURIComponent(algorithmQuery.value.trim())}`,{signal:controller.signal});
  if(requestId!==algorithmRequest||controller.signal.aborted)return;
  algorithmOptions.value=result.items||[];
  algorithmTotal.value=result.total||0;
 }catch(e){
  if(requestId===algorithmRequest&&!controller.signal.aborted)algorithmError.value=(e as Error).message;
 }finally{
  if(requestId===algorithmRequest)algorithmBusy.value=false;
 }
}
function changeAlgorithmPage(page:number){algorithmPage.value=page;void searchAlgorithms();}
function openAlgorithmPicker(){
 choosingAlgorithm.value=true;
 if(!algorithmOptions.value.length&&!algorithmBusy.value)void searchAlgorithms();
}
function switchAlgorithm(id:string){void router.push({path:`/projects/${encodeURIComponent(projectId)}/training/create`,query:{algorithm:id}});}
const controller=new AbortController();onBeforeUnmount(()=>controller.abort());
const asset=ref<any>(null),targets=ref<any[]>([]),devices=ref<any[]>([]),targetId=ref(''),engineKey=ref(''),busy=ref(false),error=ref(''),ready=ref(false),picker=ref<'train'|'test'|'negative'|'robustness'|null>(null),taskId=ref(''),stage=ref('idle'),result=ref<any>(null);
const draft=reactive(createTrainingDraft({algorithmId})),train=ref<any>({ids:[],count:0}),test=ref<any>({ids:[],count:0}),labels=ref<string[]>([]);
type PickerSelection={ids:string[];count:number;reference?:string;summary?:any;revision?:any;positiveReference?:string;positiveCount?:number};
const positive=ref<PickerSelection>({ids:[],count:0}),negative=ref<PickerSelection>({ids:[],count:0});
const poolEvidence=ref<Awaited<ReturnType<typeof trainingApi.previewTrainingNegatives>>|null>(null);
const pretrainedBases=ref<any[]>([]);
const baseResolution=ref<any>(null),baseBlocked=ref<{code:string;message:string;solution:string}|null>(null),baseMode=ref<"authoritative"|"blocked"|"mother"|"scoped">("mother"),serverPresets=ref<any>(null);
const scopedPtBusy=ref(false),scopedPtError=ref(''),scopedPtNotice=ref(''),scopedPtVerifying=ref('');
const creationBase=computed<any>(()=>baseResolution.value?.creation_base||null);
// A blocked base is a dead end without a way to inspect the real PT/version state,
// so the block points at the owners that can actually diagnose or re-verify it.
const projectRoute=computed(()=>`/app/#/projects/${encodeURIComponent(projectId)}`);
const algorithmsRoute=computed(()=>`${projectRoute.value}/algorithms`);
const environmentsRoute=computed(()=>`${projectRoute.value}/nodes/environments`);
const platformIntegrationRoute=computed(()=>`${projectRoute.value}/platform-integration`);
const externalAlgorithm=computed(()=>['EXTERNAL','EXTERNAL_IMPORT'].includes(String(asset.value?.source_type||'').toUpperCase()));
const algorithmHasVersions=computed(()=>Boolean((asset.value?.versions||[]).length));
const latestVersion=computed(()=>baseResolution.value?.latest_version);
const currentVersionName=computed(()=>{
  const id=asset.value?.current_version_id;
  return (asset.value?.versions||[]).find((row:any)=>String(row.id||row.version_id)===String(id))?.version_name||id;
});
const stageLabel=computed(()=>({idle:'草稿',checking:'正在核验',unknown:'创建结果待核验',created:'训练任务已受理'}[stage.value]||stage.value));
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
const baseSummaryLabel=computed(()=>{
  if(baseMode.value==='authoritative')return inheritedBaseFacts.value.versionLabel;
  if(baseMode.value==='scoped'){
    const row=scopedPtRows.value.find((item:any)=>item.value===draft.config.model);
    return row?`${row.name}（${verificationStatusLabel(row.validation_status)}）`:'尚未选择（需先上传并安全校验算法专属 PT）';
  }
  return draft.config.model||'尚未选择';
});
const scopedPtRows=computed(()=>((target.value?.base_models||[]) as any[]).filter((row:any)=>row.source==='algorithm_upload'&&row.algorithm_scope?.algorithm_id===algorithmId));
const motherOptions=computed(()=>((target.value?.base_models||[]) as any[]).filter((row:any)=>row.trainable===true&&row.source!=='algorithm_upload'));
const motherSourceLabel=(row:any)=>row.source==='controller_discovery'?'本地检测':row.source==='upload'?'用户上传':row.source==='preinstalled'?'本机预置':'本机资源';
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
const parameterSources=computed(()=>{
  const custom=draft.trainingMode==='custom';
  const origin=(value:any,inherited:any)=>!custom?'平台预设':(inherited!==undefined&&inherited===value?'继承基座':'用户设置');
  return [
    {label:'精度',value:String(draft.config.precision||'auto'),source:!custom?'平台预设':(String(draft.config.precision||'auto')==='auto'?'Worker 自动解析':'用户设置')},
    {label:'AMP',value:draft.config.amp?'开启':'关闭',source:origin(draft.config.amp,inheritedDefaults.value.amp)},
    {label:'图像尺寸',value:String(draft.config.imgsz),source:origin(draft.config.imgsz,inheritedDefaults.value.imgsz)},
    {label:'Epochs',value:String(draft.config.epochs),source:origin(draft.config.epochs,inheritedDefaults.value.epochs)},
    {label:'基座历史精度',value:String(inheritedActual.value.effective_precision||inheritedActual.value.runtime_precision||inheritedActual.value.precision||'未取得'),source:'继承基座（历史 actual）'},
    {label:'基座历史 epochs',value:String(inheritedActual.value.epochs??'未取得'),source:'继承基座（历史 actual）'},
  ];
});
const target=computed(()=>targets.value.find(row=>String(row.id)===targetId.value)),engine=computed(()=>target.value?.algorithms?.find((row:any)=>String(row.key)===engineKey.value)),base=computed(()=>trainingBaseVersionFromAlgorithm(asset.value||{})),preset=computed(()=>trainingModePresetFrom(draft.trainingMode,Boolean(draft.baseVersionId),serverPresets.value));
function motherModelUnavailable(row:any){
  if(target.value?.type==='local'&&target.value.environment_status&&target.value.environment_status!=='AVAILABLE')return '本机训练环境尚不可用';
  if(row.source==='algorithm_upload')return row.trainable===true?'':'该算法专属 PT 待安全校验';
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
    }else if(externalAlgorithm.value&&!algorithmHasVersions.value){
      baseMode.value='scoped';
      draft.baseVersionId='';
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
function applyScopedModelChoice(){
  if(baseMode.value!=='scoped'||!scopedPtRows.value.length)return;
  const ready=scopedPtRows.value.find((row:any)=>row.trainable===true);
  const selected=ready||scopedPtRows.value[0];
  if(selected)draft.config.model=selected.value;
}
async function refreshBaseState(){
  try{
    let resolution:any=null;
    try{
      resolution=await request(`/api/v63/external-algorithm-platform/projects/${encodeURIComponent(projectId)}/algorithms/${encodeURIComponent(algorithmId)}/base-resolution`,{signal:controller.signal});
    }catch{resolution=null;}
    baseResolution.value=resolution;
    applyCreationBase(resolution);
    const pb:any=await request(`/api/v63/external-algorithm-platform/projects/${encodeURIComponent(projectId)}/algorithms/${encodeURIComponent(algorithmId)}/pretrained-bases`,{signal:controller.signal}).catch(()=>({items:[]}));
    pretrainedBases.value=pb.items||[];
    const options:any=await trainingApi.loadTrainingOptions(projectId,algorithmId,controller.signal);
    targets.value=options.targets||targets.value;
    serverPresets.value=options.training_presets||serverPresets.value;
    if(!target.value)targetId.value=targets.value.find(row=>row.status==='ready')?.id||'';
    applyScopedModelChoice();
  }catch(e){scopedPtError.value=(e as Error).message}
}
async function uploadScopedPt(event:Event){
  const input=event.target as HTMLInputElement,file=input.files?.[0];
  if(!file)return;
  const form=new FormData();
  form.append('file',file);
  form.append('project_id',projectId);
  form.append('algorithm_id',algorithmId);
  scopedPtBusy.value=true;scopedPtError.value='';scopedPtNotice.value='';
  try{
    const result:any=await request('/api/v63/base-models/upload',{method:'POST',body:form});
    scopedPtNotice.value=`已登记该算法专属 PT：${result.name}（${verificationStatusLabel(result.validation_status)}）`;
    await refreshBaseState();
  }catch(e){scopedPtError.value=(e as Error).message}
  finally{scopedPtBusy.value=false;input.value='';}
}
async function verifyScopedPt(assetId:string){
  scopedPtVerifying.value=assetId;scopedPtError.value='';
  try{
    await request(`/api/v63/base-models/assets/${encodeURIComponent(assetId)}/verify`,{method:'POST',body:JSON.stringify({})});
    scopedPtNotice.value='已受理安全校验；完成后刷新校验状态。';
    await refreshBaseState();
  }catch(e){scopedPtError.value=(e as Error).message}
  finally{scopedPtVerifying.value='';}
}
const identity=computed(()=>({algorithm_asset_id:algorithmId,base_version_id:draft.baseVersionId,train_labels:draft.newLabelCodes,framework:target.value?.framework||'ultralytics',model:draft.config.model||engine.value?.base_model||'',history_policy:draft.history_policy}));
const numericFields=[['epochs','Epochs'],['imgsz','图像尺寸'],['patience','早停耐心'],['time','最长训练小时'],['lr0','初始学习率'],['lrf','最终学习率系数'],['momentum','动量'],['weight_decay','权重衰减'],['warmup_epochs','预热轮数'],['close_mosaic','关闭 Mosaic 轮数'],['mosaic','Mosaic'],['mixup','MixUp'],['hsv_h','HSV H'],['hsv_s','HSV S'],['hsv_v','HSV V'],['degrees','旋转'],['translate','平移'],['scale','缩放'],['shear','剪切'],['perspective','透视'],['flipud','上下翻转'],['fliplr','左右翻转'],['freeze','冻结层数'],['multi_scale','多尺度'],['save_period','保存周期'],['seed','随机种子'],['val_max_samples','验证样本上限'],['eval_interval','评测间隔'],['continue_threshold','继续阈值'],['stop_threshold','停止阈值']];
const booleanFields=[['early_stopping_enabled','启用早停'],['pretrained','预训练'],['amp','AMP'],['single_cls','单类别'],['rect','矩形训练'],['cos_lr','余弦学习率'],['deterministic','确定性']];
const defaults=trainingConfigurationDefaults(),recommendation=ref<any>(null);
void trainingApi.loadTrainingRecommendation(controller.signal).then(value=>{if(!controller.signal.aborted)recommendation.value=value}).catch(()=>{});
function robustnessMode(){if(draft.robustness_policy.mode==='enabled'){draft.robustness_policy={selection:{mode:'ratio',ratio:20,count:100,image_ids:[]},copies:1,seed:0,presets:['bt601_limited','bt601_full','bt709_limited','bt709_full'],...draft.robustness_policy};}}

function changeMode(){const selectedSize=Number(draft.config.imgsz),explicitSize=Number.isInteger(selectedSize)&&selectedSize>0&&selectedSize!==640;Object.assign(draft,createTrainingDraft({...draft,trainingMode:draft.trainingMode}));if(preset.value){Object.assign(draft.config,trainingInheritedDefaults(asset.value),preset.value);if(explicitSize)draft.config.imgsz=selectedSize;}else{draft.resource.batch??=draft.config.batch;draft.resource.workers??=draft.config.workers;draft.resource.cache??=draft.config.cache;}}
const diagnosis=ref<any>(null),diagnosisSelected=ref<string[]>([]),resolvedExclusion=ref<any>(null),exclusionConfirmed=ref(false),diagnosisSignature=ref('');
const previewSignature=ref('');
const fixedSources=ref<any[]>([]),fixedNext=ref<number|null>(0),fixedPreview=ref<any>(null),fixedSignature=ref(''),fixedRequestId=ref(''),projectLabels=ref<string[]>([]);
const fixedRoleRows=computed(()=>[['train','Train'],['validation','Val'],['test','Test']].map(([key,role])=>{const row=fixedPreview.value?.roles?.[key]||{};return {role,total:row.total||0,positive:row.positive||0,negative:row.confirmed_negative||0,pending:row.pending_confirmation||0,ineligible:row.ineligible||0}}));
const fixedScope=computed(()=>({...identity.value,zip_source_job_ids:draft.zipSourceJobIds,review_all_training_backgrounds:backgroundConfirmed.value}));
async function loadFixedSources(){if(fixedNext.value===null)return;try{const r=await trainingApi.fixedZipSources(projectId,fixedNext.value,controller.signal);fixedSources.value.push(...r.items);fixedNext.value=r.next_offset??null}catch(e){error.value=(e as Error).message}}
async function loadProjectLabels(){try{const r=await request<any>(`/api/v12/projects/${encodeURIComponent(projectId)}/labels`,{signal:controller.signal});projectLabels.value=(r.items||[]).map((x:any)=>typeof x==='string'?x:x.code).filter(Boolean)}catch(e){error.value=(e as Error).message}}
async function previewFixed(){busy.value=true;error.value='';try{const signature=JSON.stringify(fixedScope.value);const result=await trainingApi.previewFixedZip(projectId,fixedScope.value,controller.signal);if(signature!==JSON.stringify(fixedScope.value))throw new Error('选择已变化，请重新预览');fixedPreview.value=result;fixedSignature.value=signature;const key='fixed-freeze:'+draftScope;let saved:any=null;try{saved=JSON.parse(sessionStorage.getItem(key)||'null')}catch{};fixedRequestId.value=saved?.signature===signature&&saved?.digest===result.preview_digest?saved.id:trainingApi.trainingSelectionRequestId();sessionStorage.setItem(key,JSON.stringify({signature,digest:result.preview_digest,id:fixedRequestId.value}));}catch(e){error.value=(e as Error).message}finally{busy.value=false}}

const benchmark=ref<any>(null),backgroundConfirmed=ref(false),negativePreview=ref<any>(null),negativeConfirmed=ref(false),finalConfirm=ref(false),preview=ref<any>(null);
watch(()=>JSON.stringify(fixedScope.value),()=>{fixedPreview.value=null;fixedSignature.value='';finalConfirm.value=false});
function chooseTarget(){engineKey.value=target.value?.algorithms?.[0]?.key||'';draft.config.model=engine.value?.base_model||'';if(draft.config.imgsz==null)draft.config.imgsz=engine.value?.default_imgsz||640;}
async function mergeSelections(nextPositive:PickerSelection,nextNegative:PickerSelection){
 if(!nextNegative.count&&!nextPositive.reference)return nextPositive;
 if(!nextNegative.count&&nextPositive.reference&&!nextPositive.ids.length)return nextPositive;
 const ids=[...new Set([...nextPositive.ids,...nextNegative.ids])];
 const revision=await trainingApi.trainingMaterialRevision(projectId,algorithmId,controller.signal);
 let references:Awaited<ReturnType<typeof trainingApi.combineTrainingSelections>>|undefined;
 if(nextPositive.reference||nextNegative.reference){
  const scope={...identity.value,train_labels:[...identity.value.train_labels].sort(),
    positive_ref:nextPositive.reference,positive_ids:nextPositive.reference?[]:[...nextPositive.ids].sort(),
    positive_extra_ids:nextPositive.reference?[...nextPositive.ids].sort():[],
    negative_ref:nextNegative.reference,negative_ids:[...nextNegative.ids].sort(),
    test_image_ids:[...draft.testMaterialIds].sort(),expected_revisions:revision};
  const key=JSON.stringify(scope);
  const previous=JSON.parse(sessionStorage.getItem(unionStorageKey)||'null');
  const id=previous?.key===key?previous.id:trainingApi.trainingSelectionRequestId();
  // Save before POST so a lost response or reload can reuse the server receipt.
  sessionStorage.setItem(unionStorageKey,JSON.stringify({key,id}));
  references=await trainingApi.combineTrainingSelections(projectId,{...scope,request_id:id},controller.signal);
 }
 const scope=references?{train_selection_ref:references.selection_ref}:{image_ids:ids};
 const summary=await trainingApi.summarizeTrainingSelection(projectId,{...identity.value,...scope,role:'train',summary_only:true},controller.signal);
 const count=references?.count??ids.length;
 if(summary.matched_count!==count||summary.requested_count!==count)throw new Error('合并素材数量已变化，请重新选择');
 return {ids:references?[]:ids,reference:references?.selection_ref,count,summary,revision,
   positiveReference:references?.positive_selection_ref,
   positiveCount:references?.positive_count};
}
function setTrain(value:PickerSelection){
 train.value=value;
 draft.materialIds=value.ids;
 draft.trainSelectionRef=value.reference||'';
 draft.trainSelectionCount=value.count;
 labels.value=value.summary?.positive_label_codes||[];
 draft.newLabelCodes=draft.newLabelCodes.filter((code:string)=>labels.value.includes(code));
}
async function selected(value:PickerSelection){
 if(controller.signal.aborted)return;
 if(picker.value==='robustness'){draft.robustness_policy.selection.image_ids=value.ids;picker.value=null;return}
 if(picker.value==='test'){test.value=value;draft.testMaterialIds=value.ids;draft.testSelectionRef=value.reference||'';draft.testSelectionCount=value.count;picker.value=null;return}
 if(busy.value)return;
 busy.value=true;
 error.value='';
 try{
  const nextPositive=picker.value==='train'?value:positive.value;
  const nextNegative=picker.value==='negative'?value:negative.value;
  const combined=await mergeSelections(nextPositive,nextNegative);
  if(controller.signal.aborted)return;
  positive.value=nextPositive;
  negative.value=nextNegative;
  setTrain(combined);
  picker.value=null;
 }catch(cause){if(!controller.signal.aborted)error.value=(cause as Error).message}
 finally{busy.value=false}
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
function payload(){return buildTrainingStartPayload({draft,target:target.value,algorithm:engine.value,trainingDraftToRequest,serverPresets:serverPresets.value});}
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
async function load(){const epoch=++loadEpoch;busy.value=true;try{if(!algorithmId){await searchAlgorithms();return;}const response=await request<any>(`/api/v12/projects/${encodeURIComponent(projectId)}/algorithms/${encodeURIComponent(algorithmId)}`,{signal:controller.signal});if(epoch!==loadEpoch)return;asset.value=response.algorithm;try{const pb:any=await request(`/api/v63/external-algorithm-platform/projects/${encodeURIComponent(projectId)}/algorithms/${encodeURIComponent(algorithmId)}/pretrained-bases`,{signal:controller.signal});pretrainedBases.value=pb.items||[];}catch{pretrainedBases.value=[];}let resolution:any=null;try{resolution=await request(`/api/v63/external-algorithm-platform/projects/${encodeURIComponent(projectId)}/algorithms/${encodeURIComponent(algorithmId)}/base-resolution`,{signal:controller.signal});}catch{resolution=null;}if(epoch!==loadEpoch)return;baseResolution.value=resolution;applyCreationBase(resolution);Object.assign(draft.config,defaults,{imgsz:null},trainingInheritedDefaults(asset.value));const [options,deviceResult,benchmarkView]:any=await Promise.all([trainingApi.loadTrainingOptions(projectId,algorithmId,controller.signal),trainingApi.loadTrainingDevices(controller.signal),trainingApi.loadTrainingBenchmark(projectId,algorithmId,controller.signal).catch((cause:Error)=>({available:false,reason:'固定 Test 基准读取失败，请刷新后再启用复用：'+cause.message}))]);if(epoch!==loadEpoch)return;targets.value=options.targets||[];serverPresets.value=options.training_presets||null;targetId.value=targets.value.find(row=>row.status==='ready')?.id||'';chooseTarget();applyScopedModelChoice();devices.value=deviceResult.options||[];changeMode();benchmark.value=benchmarkView;try{const saved=savedDraft;if(saved?.draft?.algorithmId===algorithmId){Object.assign(draft,createTrainingDraft(saved.draft));if(baseMode.value==='authoritative'){draft.baseVersionId=String(creationBase.value?.version_id||'');}else{draft.baseVersionId='';}if(saved.targetId){targetId.value=targets.value.some(t=>t.id===saved.targetId)?saved.targetId:'';engineKey.value=target.value?.algorithms?.some((a:any)=>a.key===saved.engineKey)?saved.engineKey:'';}train.value=saved.train||train.value;positive.value=saved.positive||train.value;negative.value=saved.negative||negative.value;test.value=saved.test||test.value;labels.value=train.value.summary?.positive_label_codes||[];}}catch{}await loadSource(epoch);if(epoch!==loadEpoch)return;if(trainingApi.pendingTrainingCreation(projectId,draftScope))stage.value='unknown';ready.value=true;}catch(e){if(epoch===loadEpoch)error.value=(e as Error).message}finally{if(epoch===loadEpoch)busy.value=false}}
async function inspect(){try{if(source&&benchmark.value?.available&&benchmark.value.source_version_id===source.versionId&&(!draft.benchmarkReuseEnabled||draft.splitMode==='fixed_zip_train_val_test'||draft.testMaterialIds.length||draft.testSelectionRef))throw new Error('请保留来源版本的固定 Test 基准');if(draft.splitMode==='fixed_zip_train_val_test'&&(!fixedPreview.value||fixedSignature.value!==JSON.stringify(fixedScope.value)||fixedPreview.value.issue_count||fixedPreview.value.conflict_count))throw new Error('请先完成无问题的固定 ZIP 划分预览');preview.value=payload();previewSignature.value=JSON.stringify(draft);finalConfirm.value=true;error.value='';}catch(e){error.value=(e as Error).message}}
async function diagnose(){busy.value=true;try{const signature=JSON.stringify(draft);const response=await trainingApi.trainingCompatibility(projectId,{...payload(),...identity.value,limit:50},controller.signal);if(controller.signal.aborted||JSON.stringify(draft)!==signature)return;diagnosis.value=response;diagnosisSignature.value=signature;diagnosisSelected.value=[];}catch(e){error.value=(e as Error).message}finally{busy.value=false}}
async function resolveExclusion(){if(draft.trainSelectionRef||!diagnosisSelected.value.length)return;if((diagnosis.value?.items||[]).some((row:any)=>row.issue_type==='content_hash_leakage'&&diagnosisSelected.value.includes(row.image_id))){error.value='内容重叠需要审核 Train / Test 角色调整';return;}busy.value=true;try{if(JSON.stringify(draft)!==diagnosisSignature.value)throw new Error('草稿已变化，请重新诊断');const response:any=await trainingApi.trainingCompatibility(projectId,{...payload(),...identity.value,selection_action:'RESOLVE_SELECTION',expected_material_revision:diagnosis.value.material_revision,expected_annotation_revision:diagnosis.value.annotation_revision,selection:{image_ids:diagnosisSelected.value}},controller.signal);if(controller.signal.aborted||JSON.stringify(draft)!==diagnosisSignature.value)return;resolvedExclusion.value=response;exclusionConfirmed.value=false;}catch(e){error.value=(e as Error).message}finally{busy.value=false}}
async function applyExclusion(){if(!resolvedExclusion.value||!exclusionConfirmed.value)return;busy.value=true;try{if(JSON.stringify(draft)!==diagnosisSignature.value)throw new Error('草稿已变化，请重新诊断');removeResolvedTrainingMaterials({update:(patch:any)=>Object.assign(draft,patch)},draft,resolvedExclusion.value.matching_image_ids,resolvedExclusion.value);for(const selection of [positive,negative]){const ids=selection.value.ids.filter(id=>draft.materialIds.includes(id));selection.value={...selection.value,ids,count:ids.length};}train.value={...train.value,ids:[...draft.materialIds],count:draft.materialIds.length,summary:null};test.value={...test.value,ids:[...draft.testMaterialIds],count:draft.testMaterialIds.length,summary:null};resolvedExclusion.value=null;for(const role of ['train','test'] as const){const selection=role==='train'?train:test;if(!selection.value.count)continue;const revision=await trainingApi.trainingMaterialRevision(projectId,algorithmId,controller.signal);const summary=await trainingApi.verifyTrainingSelection(projectId,{...identity.value,algorithm_asset_id:algorithmId,role,image_ids:selection.value.ids},revision,selection.value.count,controller.signal);if(controller.signal.aborted)return;selection.value={...selection.value,revision,summary};}diagnosis.value=null;error.value='已审计调整本次选择；创建前将重新执行全部准入核验';}catch(e){error.value=(e as Error).message}finally{busy.value=false}}
function negativeScope(){
 return {...identity.value,test_image_ids:draft.testMaterialIds,
   image_ids:draft.trainSelectionRef?negative.value.ids:draft.materialIds,
   rebind_train_reference:negative.value.count?positive.value.reference:undefined};
}
async function previewNegatives(){
 busy.value=true;
 try{negativePreview.value=await trainingApi.previewTrainingNegatives(projectId,negativeScope(),controller.signal);negativeConfirmed.value=false}
 catch(cause){error.value=(cause as Error).message}
 finally{busy.value=false}
}
async function confirmNegatives(){
 if(!negativeConfirmed.value||!negativePreview.value)return;
 busy.value=true;
 try{
  const receipt=await trainingApi.confirmTrainingNegatives(projectId,negativeScope(),negativePreview.value.proof_digest,controller.signal);
  negativePreview.value=null;
  if(positive.value.reference){
   if(!receipt.selection_ref||receipt.count!==positive.value.count)throw new Error('确认已保存，旧冻结引用已失效。请重新冻结正样本范围后合并。');
   positive.value={...positive.value,reference:receipt.selection_ref};
  }
  setTrain(await mergeSelections(positive.value,negative.value));
  error.value='';
 }catch(cause){error.value=(cause as Error).message}
 finally{busy.value=false}
}
async function submit(){if(!finalConfirm.value)return;if(JSON.stringify(draft)!==previewSignature.value){finalConfirm.value=false;error.value='草稿已变化，请重新预览确认';return;}busy.value=true;const signature=JSON.stringify(draft);try{stage.value='checking';result.value=await trainingApi.submitNativeTraining({projectId,receiptScope:draftScope,source,asset:asset.value,draft:JSON.parse(signature),target:target.value,engine:engine.value,devices:devices.value,trainSummary:train.value.summary,trainRevision:train.value.revision,testSummary:test.value.summary,testRevision:test.value.revision,backgroundConfirmed:backgroundConfirmed.value,benchmark:benchmark.value,fixedPreview:fixedPreview.value,fixedRequestId:fixedRequestId.value,serverPresets:serverPresets.value,stillCurrent:()=>!controller.signal.aborted&&JSON.stringify(draft)===signature,signal:controller.signal});taskId.value=result.value.task_id;stage.value='created';finalConfirm.value=false;}catch(e){error.value=(e as Error).message;try{stage.value=trainingApi.pendingTrainingCreation(projectId,draftScope)?'unknown':'idle';}catch(journalError){stage.value='unknown';error.value=(journalError as Error).message;}}finally{busy.value=false}}
async function recover(){busy.value=true;try{result.value=await trainingApi.recoverNativeTraining(projectId,controller.signal,draftScope);if(result.value){taskId.value=result.value.task_id;stage.value='created';}}catch(e){error.value=(e as Error).message}finally{busy.value=false}}
watch(()=>draft.splitMode,()=>{const normalized=createTrainingDraft(draft);draft.testMaterialIds=normalized.testMaterialIds;draft.testSelectionRef=normalized.testSelectionRef;draft.testSelectionCount=normalized.testSelectionCount;draft.experimentPercent=normalized.experimentPercent;draft.validationPercent=normalized.validationPercent;if(draft.splitMode!=='independent_test_set')test.value={ids:[],count:0};if(draft.splitMode==='fixed_zip_train_val_test'){if(!fixedSources.value.length)void loadFixedSources();if(!projectLabels.value.length)void loadProjectLabels();}});
watch(()=>JSON.stringify(draft),()=>{negativePreview.value=null;negativeConfirmed.value=false;poolEvidence.value=null;if(finalConfirm.value&&JSON.stringify(draft)!==previewSignature.value)finalConfirm.value=false;});
watch(()=>JSON.stringify({draft,train:train.value,positive:positive.value,negative:negative.value,test:test.value,targetId:targetId.value,engineKey:engineKey.value}),value=>{if(!ready.value)return;try{sessionStorage.setItem(draftStorageKey,value)}catch{} });
void load();
</script>
<template>
<section class="native-training-create" aria-label="创建训练任务">
  <header class="training-identity">
    <div>
      <span class="identity-caption">训练算法</span>
      <h2>{{asset?.name||algorithmId||'选择训练算法'}}</h2>
      <p v-if="baseMode==='authoritative'&&draft.baseVersionId">继承 {{inheritedBaseFacts.versionLabel}}</p>
      <p v-if="source">来源版本 {{source.versionId}} · 冻结评测 {{source.evaluationId}}<template v-if="source.candidateSetId"> · 补数回执 {{source.candidateSetId}}</template></p>
    </div>
    <el-button v-if="!source&&algorithmId" :icon="Search" @click="openAlgorithmPicker">切换算法</el-button>
  </header>
  <component v-if="!source||!algorithmId" :is="algorithmId?ElDialog:'section'"
    v-bind="algorithmId?{modelValue:choosingAlgorithm,title:'选择训练算法',width:'min(560px, 95vw)'}:{class:'inline-algorithm-picker',ariaLabel:'选择训练算法'}"
    @update:model-value="choosingAlgorithm=$event">
    <div class="algorithm-picker">
      <form class="algorithm-search" @submit.prevent="changeAlgorithmPage(1)">
        <el-input v-model="algorithmQuery" aria-label="搜索算法" placeholder="输入算法名称或 ID" clearable/>
        <el-button :icon="Search" native-type="submit" :loading="algorithmBusy">搜索</el-button>
      </form>
      <el-alert v-if="algorithmError" :title="algorithmError" type="error" :closable="false"/>
      <div v-loading="algorithmBusy" class="algorithm-options" aria-label="算法搜索结果">
        <button v-for="row in algorithmOptions" :key="row.id" type="button" class="algorithm-option" :disabled="row.id===algorithmId||algorithmBusy||!!algorithmError" @click="switchAlgorithm(row.id)">
          <span><strong>{{row.name||row.id}}</strong><small v-if="row.name&&row.name!==row.id">{{row.id}}</small></span>
          <span v-if="row.id===algorithmId" class="current-algorithm">当前算法</span>
        </button>
        <el-empty v-if="!algorithmBusy&&!algorithmError&&!algorithmOptions.length" description="没有匹配的算法" :image-size="64"/>
      </div>
      <div v-if="algorithmTotal>20" class="algorithm-pages">
        <span>共 {{algorithmTotal}} 项</span>
        <el-pagination layout="prev, pager, next" :current-page="algorithmPage" :total="algorithmTotal" :page-size="20" :disabled="algorithmBusy||!!algorithmError" @current-change="changeAlgorithmPage"/>
      </div>
    </div>
  </component>
  <el-alert v-if="inheritedBaseVersion&&externalAlgorithm" title="新畅联正式 PT 预训练" type="info" :closable="false">当前基座来自该算法最新正式有效 PT，将以预训练权重重新开始训练，不执行断点恢复；类别顺序已由服务端核验。</el-alert>
<el-alert v-if="error" :title="error" type="error" :closable="false"/><div v-if="baseBlocked&&!error" class="base-block" role="alert"><el-alert :title="baseBlocked.message" type="warning" :closable="false"/><p class="base-block-code">错误码：{{baseBlocked.code}}</p><p v-if="baseBlocked.solution" class="base-block-solution">{{baseBlocked.solution}}</p><p class="base-block-actions">可核对真实状态：<a :href="algorithmsRoute">算法库中的版本与 PT 记录</a><a :href="environmentsRoute">训练环境与母模型校验</a><a v-if="externalAlgorithm" :href="platformIntegrationRoute">平台对接重新同步</a></p></div><el-button v-if="error&&!busy" size="small" @click="load">重新读取初始化</el-button><el-skeleton v-if="busy&&!ready" :rows="8" animated/><template v-if="ready"><el-form :disabled="busy" label-position="top" @submit.prevent="inspect"><div class="training-layout">
<div class="training-main">
<section aria-label="模型与训练资源"><h2><el-icon><Cpu /></el-icon>模型与训练资源</h2><div class="form-grid"><el-form-item label="训练资源"><el-select v-model="targetId" @change="chooseTarget"><el-option v-for="row in targets" :key="row.id" :value="row.id" :label="row.name||row.id" :disabled="row.status!=='ready'"/></el-select><p v-if="!targets.some(row=>row.status==='ready')">当前没有通过可用性核验的训练资源<template v-if="targets.some(row=>row.type==='local'&&row.environment_status&&row.environment_status!=='AVAILABLE')">，请检查本机训练环境</template>。</p></el-form-item><div v-if="baseMode==='authoritative'" class="base-card" aria-label="自动继承训练基座"><div class="base-card-head"><strong>自动继承训练基座</strong><span>自动继承，无需选择模型文件</span></div><dl class="base-facts"><div><dt>训练算法</dt><dd>{{asset?.name||algorithmId}}</dd></div><div><dt>算法来源</dt><dd>{{externalAlgorithm?'新畅联':'本平台'}}</dd></div><div><dt>正式继承版本</dt><dd>{{inheritedBaseFacts.versionLabel}}</dd></div><div><dt>模型文件</dt><dd class="mono">{{inheritedBaseFacts.modelFile}}</dd></div><div><dt>{{externalAlgorithm?'PT 下载及校验状态':'模型产物状态'}}</dt><dd>{{inheritedBaseFacts.status}}</dd></div><div><dt>模型框架</dt><dd>{{inheritedBaseFacts.framework}} · {{inheritedBaseFacts.task}}</dd></div><div><dt>继承标签</dt><dd>{{inheritedBaseFacts.classCount}} 类<template v-if="inheritedBaseFacts.labels.length"> · {{inheritedBaseFacts.labels.slice(0,8).join('、')}}{{inheritedBaseFacts.labels.length>8?'…':''}}</template></dd></div></dl><el-collapse class="base-technical"><el-collapse-item title="技术详情" name="base-technical"><dl class="base-facts"><div><dt>版本 ID</dt><dd class="mono">{{inheritedBaseFacts.versionId}}</dd></div><div v-if="inheritedBaseFacts.externalVersionNo"><dt>业务版本号</dt><dd>{{inheritedBaseFacts.externalVersionNo}}</dd></div><div v-if="inheritedBaseFacts.productId"><dt>外部产品 ID</dt><dd class="mono">{{inheritedBaseFacts.productId}}</dd></div><div v-if="inheritedBaseFacts.weightId"><dt>权重 ID</dt><dd class="mono">{{inheritedBaseFacts.weightId}}</dd></div><div v-if="inheritedBaseFacts.sha"><dt>SHA256</dt><dd class="mono">{{inheritedBaseFacts.sha}}</dd></div></dl><a :href="inheritedBaseFacts.libraryHref">在算法库查看该版本</a></el-collapse-item></el-collapse></div><el-form-item label="算法引擎"><el-select v-model="engineKey" :disabled="base.hasPrevious"><el-option v-for="row in target?.algorithms||[]" :key="row.key" :value="row.key" :label="row.name||row.key"/></el-select></el-form-item><template v-if="baseMode==='mother'"><el-form-item label="母模型"><el-select v-model="draft.config.model" placeholder="选择公共母模型"><el-option v-for="row in motherOptions" :key="row.value" :value="row.value" :label="(row.name||row.value)+' · '+motherSourceLabel(row)"><div class="mother-model-option"><strong>{{row.name||row.value}}</strong><span>{{motherSourceLabel(row)}} · 已取得公共使用资格</span></div></el-option></el-select><p class="base-hint">仅展示取得公共使用资格的母模型（本地检测 / 用户上传）。新畅联 PT 与其他算法专属 PT 不会出现在这里。</p><p v-if="!motherOptions.length" class="base-warning">暂无可用的公共母模型，请先在训练环境登记并完成安全校验与来源核对。</p></el-form-item></template><template v-if="baseMode==='scoped'"><div class="base-card" aria-label="该算法专属 PT"><div class="base-card-head"><strong>该算法专属 PT</strong><span>该新畅联算法尚无历史版本，只能使用本算法专属 PT</span></div><p class="base-hint">不会使用公共母模型池或其他算法权重；上传后须完成正式安全校验才能训练。</p><label class="env-upload">上传该算法专属 PT<input type="file" accept=".pt" :disabled="scopedPtBusy" @change="uploadScopedPt"/></label><p v-if="scopedPtError" class="base-warning">{{scopedPtError}}</p><p v-if="scopedPtNotice" class="base-hint">{{scopedPtNotice}}</p><ul v-if="scopedPtRows.length" class="scoped-pt-list"><li v-for="row in scopedPtRows" :key="row.asset_id"><span>{{row.name}} · {{verificationStatusLabel(row.validation_status)}}<template v-if="row.validation_error"> · {{verificationReasonText(row.validation_error)}}</template></span><el-button v-if="!row.trainable" link type="primary" size="small" :loading="scopedPtVerifying===row.asset_id" @click="verifyScopedPt(row.asset_id)">安全校验</el-button><el-tag v-else type="success" size="small" effect="plain">可用于训练</el-tag></li></ul><el-button link size="small" @click="refreshBaseState">刷新校验状态</el-button></div></template><el-form-item label="训练模式"><el-select v-model="draft.trainingMode" @change="changeMode"><el-option value="quick" label="快速"/><el-option value="full" label="完整"/><el-option value="complex" label="复杂"/><el-option value="custom" label="自定义"/></el-select></el-form-item><el-form-item label="设备"><el-select v-model="draft.resource.device"><el-option value="auto" label="自动"/><el-option v-for="row in devices" :key="row.id" :value="row.id" :label="row.label" :disabled="row.available===false"/></el-select></el-form-item></div></section><section><h2><el-icon><Files /></el-icon>Train / Val / Test</h2><div class="split-fields"><el-form-item label="划分模式"><el-select v-model="draft.splitMode"><el-option value="random_test_from_training_pool" label="训练池随机 Test"/><el-option value="independent_test_set" label="独立 Test"/><el-option value="fixed_zip_train_val_test" label="按 ZIP 来源固定划分"/></el-select></el-form-item></div><template v-if="draft.splitMode==='fixed_zip_train_val_test'"><p>选择已归集的 ZIP 来源；未指定用途素材不会参与训练。</p><el-checkbox-group v-model="draft.zipSourceJobIds"><div v-for="source in fixedSources" :key="source.job_id"><el-checkbox :value="source.job_id">{{source.job_id}} · {{source.image_count}} 张</el-checkbox></div></el-checkbox-group><el-button v-if="fixedNext!==null" @click="loadFixedSources">加载更多来源</el-button><h3>正式 GT 标签</h3><el-checkbox-group v-model="draft.newLabelCodes"><el-checkbox v-for="code in projectLabels" :key="code" :value="code">{{code}}</el-checkbox></el-checkbox-group><el-checkbox v-model="backgroundConfirmed">我确认审核本次训练范围内全部背景素材</el-checkbox><el-button @click="previewFixed" :disabled="!draft.zipSourceJobIds.length">预览固定划分</el-button><div v-if="fixedPreview" aria-label="固定划分核验结果"><el-table :data="fixedRoleRows"><el-table-column prop="role" label="角色"/><el-table-column prop="total" label="素材"/><el-table-column prop="positive" label="正样本"/><el-table-column prop="negative" label="已确认负样本"/><el-table-column prop="pending" label="待确认"/><el-table-column prop="ineligible" label="资格不足"/></el-table><p>未指定 {{fixedPreview.unassigned}} 张 · 问题 {{fixedPreview.issue_count}} · 冲突 {{fixedPreview.conflict_count}}</p><ul v-if="fixedPreview.problems?.length"><li v-for="(problem,index) in fixedPreview.problems" :key="index">{{problem}}</li></ul></div></template><template v-else><el-button @click="picker='train'">选择训练素材 · 正样本组 {{positive.count}} 张</el-button><el-button @click="picker='negative'">从公共池添加负样本 · {{negative.count}} 张</el-button><p>合并后 {{train.count}} 张（去重）；正式角色以当前目标标签核验为准。</p><el-button v-if="negative.count&&!negative.reference" @click="checkPool">核验公共池负样本资格</el-button><p v-if="negative.reference">已通过角色筛选并冻结 {{negative.count}} 张负样本；提交时复核引用证据。</p><p v-if="poolEvidence">目标正样本 {{poolEvidence.counts.positive}} · 已确认负样本 {{poolEvidence.counts.confirmed_negative}} · 待确认 {{poolEvidence.pending_count}} · 待审核 {{poolEvidence.counts.pending_review}}</p><div class="split-configuration" role="group" aria-label="训练与评测分配"><el-form-item label="历史素材复用"><el-select v-model="draft.history_policy" :disabled="train.count>0"><el-option value="new_for_algorithm" label="仅本算法新素材"/><el-option value="include_history" label="包含历史"/></el-select></el-form-item><el-form-item label="Val 比例 %"><el-input-number v-model="draft.validationPercent" :min="1" :max="99"/></el-form-item><el-form-item v-if="draft.splitMode==='random_test_from_training_pool'" label="Test 比例 %"><el-input-number v-model="draft.experimentPercent" :min="1" :max="99"/></el-form-item><el-form-item v-else label="独立测试集"><el-button @click="picker='test'">选择独立 Test · {{test.count}} 张</el-button></el-form-item></div><p>Train 比例 {{100-draft.validationPercent-(draft.splitMode==='random_test_from_training_pool'?draft.experimentPercent:0)}}%；独立 Test 与训练素材不得重叠。</p><h3>正式 GT 标签</h3><p>标签来自已选素材的服务器正式标注摘要；选择素材后可选。</p><el-checkbox-group v-model="draft.newLabelCodes"><el-checkbox v-for="code in labels" :key="code" :value="code">{{code}}</el-checkbox></el-checkbox-group></template></section><section v-if="draft.trainingMode==='custom'" aria-label="常用训练参数">
<h2><el-icon><Setting /></el-icon>常用训练参数</h2>
<div class="form-grid"><el-form-item v-for="[key,label] in numericFields.slice(0,3)" :key="key" :label="label"><el-input-number v-model="draft.config[key]"/></el-form-item></div>
</section>
<details class="training-advanced"><summary>高级参数 · {{draft.trainingMode==='custom'?'自定义值生效':'预设模式由正式策略决定参数'}}</summary><div class="form-grid">
<el-form-item label="资源策略档位"><el-select v-model="draft.resource.profile" :disabled="draft.trainingMode!=='custom'"><el-option value="performance" label="性能优先"/><el-option value="balanced" label="均衡"/><el-option value="stability" label="稳定优先"/></el-select></el-form-item>
<el-form-item label="精度"><el-select v-model="draft.config.precision"><el-option value="auto" label="自动"/><el-option value="fp16" label="FP16"/><el-option value="fp32" label="FP32"/></el-select></el-form-item>
<el-form-item label="队列优先级"><el-input-number v-model="draft.priority" :min="1" :max="999"/></el-form-item>
<el-form-item label="参数来源"><ul class="parameter-sources"><li v-for="item in parameterSources" :key="item.label">{{item.label}}：{{item.value}} · {{item.source}}</li><li>权重 dtype：{{inheritedActual.weight_dtype||inheritedActual.model_dtype||'未取得（服务端尚未记录该基座的训练权重精度）'}}</li></ul></el-form-item>
<el-form-item v-for="[key,label] in (draft.trainingMode==='custom'?numericFields.slice(3):numericFields)" :key="key" :label="label"><el-input-number v-model="draft.config[key]" :disabled="draft.trainingMode!=='custom'"/></el-form-item><el-form-item label="Batch"><el-input-number v-model="draft.resource.batch" :disabled="draft.trainingMode!=='custom'"/></el-form-item><el-form-item label="Workers"><el-input-number v-model="draft.resource.workers" :disabled="draft.trainingMode!=='custom'"/></el-form-item><el-form-item label="Cache"><el-select v-model="draft.resource.cache" :disabled="draft.trainingMode!=='custom'"><el-option v-for="value in ['False','True','ram','disk']" :key="value" :value="value" :label="value"/></el-select></el-form-item><el-form-item label="评测指标"><el-select v-model="draft.config.eval_metric" :disabled="draft.trainingMode!=='custom'"><el-option value="map50" label="mAP50"/><el-option value="map50_95" label="mAP50-95"/></el-select></el-form-item><el-form-item label="Optimizer"><el-input v-model="draft.config.optimizer" :disabled="draft.trainingMode!=='custom'"/></el-form-item><el-checkbox v-for="[key,label] in booleanFields" :key="key" v-model="draft.config[key]" :disabled="draft.trainingMode!=='custom'">{{label}}</el-checkbox></div></details><details class="training-advanced"><summary>跨设备颜色鲁棒性</summary><p v-if="draft.splitMode==='fixed_zip_train_val_test'">固定 ZIP 划分使用已确认的原始成员。若全局启用了增强，请关闭本任务的跨设备颜色鲁棒性。</p><p v-else>仅训练集生成增强副本，Val 与 Test 保留原图；实际增强数量以 Worker 回执为准。</p><el-select v-model="draft.robustness_policy.mode" @change="robustnessMode"><el-option value="inherit" label="继承全局默认"/><el-option value="enabled" label="本任务启用"/><el-option value="disabled" label="本任务禁用"/></el-select><template v-if="draft.robustness_policy.mode==='enabled'"><el-select v-model="draft.robustness_policy.selection.mode"><el-option value="ratio" label="按训练集比例"/><el-option value="count" label="按数量"/><el-option value="manual" label="手动选图"/></el-select><el-input-number v-if="draft.robustness_policy.selection.mode==='ratio'" v-model="draft.robustness_policy.selection.ratio" :min="1" :max="100"/><el-input-number v-if="draft.robustness_policy.selection.mode==='count'" v-model="draft.robustness_policy.selection.count" :min="1"/><div v-if="draft.robustness_policy.selection.mode==='manual'"><el-button :disabled="!train.count" @click="picker='robustness'">选择训练范围内增强原图</el-button><span>已选 {{draft.robustness_policy.selection.image_ids?.length||0}} 张</span></div><el-form-item label="每图副本数"><el-input-number v-model="draft.robustness_policy.copies" :min="1" :max="3"/></el-form-item><el-form-item label="随机种子"><el-input-number v-model="draft.robustness_policy.seed" :min="0"/></el-form-item><el-checkbox-group v-model="draft.robustness_policy.presets"><el-checkbox v-for="value in ['bt601_limited','bt601_full','bt709_limited','bt709_full']" :key="value" :value="value">{{value}}</el-checkbox></el-checkbox-group></template></details><details class="training-advanced"><summary>训练结束自动转换</summary><el-checkbox-group v-model="draft.config.auto_convert_targets"><el-checkbox value="ascend">华为 Atlas</el-checkbox><el-checkbox value="rockchip">瑞芯微</el-checkbox><el-checkbox value="sophon">算能</el-checkbox></el-checkbox-group></details><section v-if="draft.splitMode!=='fixed_zip_train_val_test'"><h2>正式素材诊断</h2><el-button :disabled="busy||!train.count" @click="diagnose">执行正式素材诊断</el-button><template v-if="diagnosis"><p>问题 {{diagnosis.issue_count||0}} 项；每次最多展示 50 项。内容重叠须回到 Train / Test 选择调整，不提供直接排除。</p><el-checkbox-group v-model="diagnosisSelected"><div v-for="row in (diagnosis.items||[])" :key="row.image_id+':'+row.issue_type"><el-checkbox :value="row.image_id" :disabled="!!draft.trainSelectionRef||(diagnosis.items||[]).some((item:any)=>item.image_id===row.image_id&&item.issue_type==='content_hash_leakage')">{{row.filename||row.image_id}} · {{row.issue_type}}</el-checkbox></div></el-checkbox-group><el-button :disabled="busy||!!draft.trainSelectionRef||!diagnosisSelected.length" @click="resolveExclusion">核验人工选择的排除范围</el-button></template><el-dialog :model-value="!!resolvedExclusion" title="确认仅调整本次训练选择" :close-on-click-modal="false" @close="resolvedExclusion=null"><p>将从本次 Train / Test 选择排除 {{resolvedExclusion?.matching_image_ids?.length||0}} 张；保留素材库、正式 GT 与历史证据。</p><el-checkbox v-model="exclusionConfirmed">我已审核上述问题，确认仅从本次训练选择中排除</el-checkbox><template #footer><el-button @click="resolvedExclusion=null">取消</el-button><el-button :disabled="!exclusionConfirmed||busy" @click="applyExclusion">确认排除并重新核验</el-button></template></el-dialog></section><section v-if="draft.splitMode!=='fixed_zip_train_val_test'"><h2>评测与背景核验</h2><p v-if="recommendation">实时建议仅作参考，不覆盖当前草稿：{{ recommendation.recommendation||recommendation }}</p><el-checkbox v-model="draft.benchmarkReuseEnabled" :disabled="!benchmark?.available||!!source">复用当前版本基准 Test · {{benchmark?.test_image_count||0}} 张</el-checkbox><p>{{benchmark?.reason}}</p><el-checkbox v-model="backgroundConfirmed">我确认审核本次训练范围内全部背景素材，允许后台正式资格核验</el-checkbox><el-button @click="previewNegatives" :disabled="busy||!train.count||(!!draft.trainSelectionRef&&(!negative.count||!!negative.reference))">预览待确认负样本证据</el-button><template v-if="negativePreview"><p>待确认 {{negativePreview.pending_count}} 张</p><ul><li v-for="row in negativePreview.pending_preview" :key="row.image_id">{{row.filename||row.image_id}}</li></ul><el-checkbox v-model="negativeConfirmed">我已人工核对当前标签目标不存在，确认以上负样本证据</el-checkbox><el-button :disabled="busy||!negativeConfirmed" @click="confirmNegatives">确认负样本</el-button></template></section></div>
<aside class="training-summary" aria-label="训练摘要">
  <h2><el-icon><Setting /></el-icon>训练摘要</h2>
  <dl>
    <div v-if="currentVersionName"><dt>当前使用版本</dt><dd>{{currentVersionName}}</dd></div>
    <div v-if="latestVersion&&currentVersionName!==(latestVersion.version_name||latestVersion.version_id)"><dt>最新业务版本</dt><dd>{{latestVersion.version_name||latestVersion.version_id}}</dd></div>
    <div><dt>本次训练基座</dt><dd>{{baseSummaryLabel}}</dd></div>
    <div><dt>运行资源</dt><dd>{{target?.name||'尚未选择'}}</dd></div>
    <div v-if="draft.splitMode==='fixed_zip_train_val_test'"><dt>固定 ZIP 来源</dt><dd>{{draft.zipSourceJobIds.length}} 项</dd></div>
    <div v-else><dt>已选训练素材</dt><dd>{{train.count}} 张</dd></div>
    <div v-if="draft.splitMode==='independent_test_set'"><dt>独立 Test</dt><dd>{{test.count}} 张</dd></div>
    <div v-if="draft.newLabelCodes.length"><dt>正式 GT 标签</dt><dd>{{draft.newLabelCodes.length}} 项</dd></div>
    <div v-if="draft.baseVersionId"><dt>继承标签</dt><dd>{{inheritedLabelCodes.length}} 项<template v-if="inheritedLabelCodes.length"> · 不会因未选素材而删除</template></dd></div>
    <div v-if="addedLabelCodes.length"><dt>本次新增</dt><dd>{{addedLabelCodes.join('、')}}</dd></div>
    <div v-if="conflictingLabelCodes.length" class="warn"><dt>映射冲突</dt><dd>{{conflictingLabelCodes.join('、')}} 已由基座继承，请勿重复新增</dd></div>
    <div v-if="platformMissingLabelCodes.length" class="warn"><dt>平台缺失</dt><dd>{{platformMissingLabelCodes.join('、')}} 尚未在项目标签库登记</dd></div>
  </dl>
  <details v-if="inheritedLabelCodes.length" class="training-inherited-labels"><summary>继承标签顺序（来自训练基座）</summary><ol><li v-for="code in inheritedLabelCodes" :key="code">{{code}}</li></ol><p>类别顺序以基座为准；新增标签追加在后，平台不会因本次素材未覆盖而删除继承类别。</p></details>
  <p class="summary-status" role="status">{{stage==='idle'?'提交前核验训练资格与素材范围':stageLabel}}</p>
</aside>
</div>
<el-dialog v-model="finalConfirm" title="确认本次训练" :close-on-click-modal="false"><p>素材 {{train.count}} 张；标签 {{draft.newLabelCodes.join('、')||'继承版本合同'}}；实际 Worker 与冻结划分在任务创建后确认。</p><details class="training-confirm-evidence"><summary>查看本次核验证据</summary><pre>{{JSON.stringify(preview,null,2)}}</pre></details><template #footer><el-button @click="finalConfirm=false" :disabled="busy">返回修改</el-button><el-button type="primary" @click="submit" :loading="busy">确认核验并创建</el-button></template></el-dialog><footer><el-button v-if="stage==='unknown'" :disabled="busy" @click="recover">核验原任务结果</el-button><el-button type="primary" native-type="submit" :disabled="busy||stage==='unknown'||stage==='created'">核验并创建训练</el-button><a v-if="stage==='created'" :href="'/app/#/projects/'+encodeURIComponent(projectId)+'/training/tasks?task='+encodeURIComponent(taskId)">查看训练任务</a><span v-if="taskId">任务 {{taskId}} · {{stageLabel}}</span></footer></el-form><el-dialog :model-value="!!picker" width="90%" :close-on-click-modal="false" @close="picker=null"><TrainingMaterials v-if="picker" :key="picker" :project-id="projectId" :draft-scope="draftScope" :identity="identity" :role="picker==='test'?'test':'train'" :pool-only="picker==='negative'" :positive-only="picker==='train'" :explicit-only="picker==='robustness'" :hide-full-workbench="!!source" :train-scope="{reference:draft.trainSelectionRef,ids:draft.materialIds,count:draft.trainSelectionCount}" :allowed-reference="picker==='robustness'?draft.trainSelectionRef:undefined" :allowed-ids="picker==='robustness'&&!draft.trainSelectionRef?draft.materialIds:undefined" :initial="picker==='robustness'?{ids:draft.robustness_policy.selection.image_ids||[],count:draft.robustness_policy.selection.image_ids?.length||0}:picker==='train'?positive:picker==='negative'?negative:test" @confirm="selected" @cancel="picker=null"/></el-dialog></template></section></template>
<style scoped>
.native-training-create { max-width: 1440px; margin: auto; min-width: 0; }
.training-identity { display:flex;align-items:flex-start;justify-content:space-between;gap:16px;border-bottom:1px solid var(--workspace-line);padding-block:4px 16px;margin-bottom:16px; }
.training-identity h2 { margin:3px 0 0;font-size:23px;letter-spacing:-.025em;overflow-wrap:anywhere; }
.training-identity p { margin:5px 0 0;font-size:13px; }
.identity-caption { color:var(--workspace-muted);font-size:12px;font-weight:600; }
.training-layout { display:grid;grid-template-columns:minmax(0,1fr) clamp(220px,23%,290px);gap:16px;align-items:start;margin-top:12px; }
.training-main, .training-summary { min-width:0; }
.training-summary { position:sticky;top:16px;background:var(--workspace-surface);border:1px solid var(--workspace-line);border-radius:var(--workspace-radius);padding:16px; }
.training-summary dl { margin:0; }
.training-summary dl div { display:grid;gap:4px;padding:10px 0;border-top:1px solid var(--workspace-line); }
.training-summary dt { color:var(--workspace-muted);font-size:12px; }
.training-summary dd { margin:0;font-weight:600;overflow-wrap:anywhere; }
.training-summary .summary-status { margin:4px 0 0;border-radius:6px;padding:9px 10px;background:var(--workspace-page);font-size:12px; }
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
.base-hint { margin:6px 0 0;font-size:12px;color:var(--workspace-muted); }
.base-warning { margin:6px 0 0;font-size:12px;color:var(--el-color-warning-dark-2); }
.base-block-code, .base-block-solution { margin:4px 0 0;font-size:12px;color:var(--workspace-muted);overflow-wrap:anywhere; }
.base-technical { margin-top:8px; }
.scoped-pt-list { margin:8px 0;padding:0;list-style:none; }
.scoped-pt-list li { display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center;padding:4px 0;font-size:12px;border-bottom:1px solid var(--el-border-color-lighter); }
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
@supports (backdrop-filter:blur(8px)) {
  .native-training-create footer { background:color-mix(in srgb,var(--workspace-surface,#fff) 90%,transparent);backdrop-filter:blur(8px); }
}
.algorithm-picker { display:grid;gap:10px; }
.algorithm-search { display:flex;gap:8px; }
.algorithm-options { min-height:56px;max-height:min(42vh,320px);overflow:auto;display:grid;align-content:start;gap:3px; }
.algorithm-option { display:flex;justify-content:space-between;align-items:center;gap:10px;text-align:left;background:transparent;color:var(--workspace-text);border:1px solid transparent;border-radius:8px;padding:8px 10px;cursor:pointer; }
.algorithm-option span:first-child { min-width:0;display:grid;gap:2px; }
.algorithm-option strong,.algorithm-option small { overflow:hidden;text-overflow:ellipsis;white-space:nowrap; }
.algorithm-option small,.current-algorithm,.algorithm-pages { color:var(--workspace-muted);font-size:12px; }
.algorithm-option:disabled { cursor:default; }
.algorithm-option:not(:disabled):hover,.algorithm-option:focus-visible { border-color:var(--workspace-line);background:var(--workspace-page); }
.algorithm-pages { display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap; }
@media (max-width:1000px) { .training-layout { grid-template-columns:minmax(0,1fr); } .training-summary { position:static; } }
.mother-model-option { display:flex; align-items:center; gap:12px; min-width:0; }
.mother-model-option strong, .mother-model-option span { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.mother-model-option span { margin-left:auto; color:var(--workspace-muted, #606266); font-size:12px; }
.training-confirm-evidence summary { color: var(--workspace-muted); }
.training-confirm-evidence pre { white-space: pre-wrap; overflow-wrap: anywhere; font-size: 12px; }
</style>

<style scoped>
.training-identity { padding-bottom:12px; margin-bottom:12px; }
.training-layout { gap:12px; }
.training-main > section, .training-main > details { padding:14px; margin-bottom:10px; }
.training-main > section:first-child .form-grid { grid-template-columns:repeat(3,minmax(0,1fr)); }
.training-main :deep(.el-form-item) { margin-bottom:14px; }
.training-main :deep(.el-form-item__label) { line-height:1.4; padding-bottom:5px; }
.training-summary { padding:14px; }
.training-summary dl div { padding:7px 0; gap:3px; }
.training-summary dd { line-height:1.4; }
.training-summary .summary-status { line-height:1.5; }
.native-training-create summary:focus-visible { outline:2px solid var(--el-color-primary); outline-offset:3px; }
@media(max-width:800px) { .training-main > section:first-child .form-grid { grid-template-columns:repeat(auto-fit,minmax(min(100%,155px),1fr)); } }
</style>
