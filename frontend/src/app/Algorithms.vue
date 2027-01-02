<script setup lang="ts">
import {Aim, Check, InfoFilled, Refresh, Search} from '@element-plus/icons-vue';
import {computed,nextTick,onMounted,onUnmounted,reactive,ref,watch} from 'vue';
import {useRoute,useRouter,type LocationQuery,type LocationQueryRaw} from 'vue-router';
import {modelBrowseApi,browseError} from '../api/model-browse';
import {algorithmManagementApi,type AlgorithmForm,type AlgorithmBasic} from '../api/algorithm-management';
import {deletedVersion,retryVersionCleanup,type LifecycleTarget,type VersionOperation} from '../api/algorithm-lifecycle';
import type {AlgorithmSummary,ModelVersion,Paged,VersionPage,VersionDetail} from '../types/model-browse';
import {useReadScope} from '../composables/useReadScope';
import AlgorithmLifecycleDialog from '../components/AlgorithmLifecycleDialog.vue';
import AlgorithmCatalogOperations from '../components/AlgorithmCatalogOperations.vue';
import AlgorithmRetirementDiagnostics from '../components/AlgorithmRetirementDiagnostics.vue';
import AlgorithmReport from '../components/AlgorithmReport.vue';
import ModelVersionDetails from '../components/ModelVersionDetails.vue';
import ReadOnlyFacts from '../components/ReadOnlyFacts.vue';
import AlgorithmActionsMenu from '../components/AlgorithmActionsMenu.vue';
import AlgorithmCategoryPicker from '../components/AlgorithmCategoryPicker.vue';
import OverflowActionMenu from '../components/OverflowActionMenu.vue';
import WorkspaceStatus, {type StatusTone} from '../components/WorkspaceStatus.vue';
import ChanglianSyncDialog from './ChanglianSyncDialog.vue';
import {request} from './http';
import {loadConversionJob} from '../api/conversion-jobs';
import {useWorkspace} from './main';
import {useChanglianSync} from './changlian-sync';
import {scheduleModalLockRelease} from './modal-lock';
import {createAsyncView} from './async-view';
const ConversionCreate=createAsyncView(()=>import('./ConversionCreate.vue'),'新建转换');
const ConversionHistoryView=createAsyncView(()=>import('./ConversionHistory.vue'),'转换记录');
const ModelDeliveryView=createAsyncView(()=>import('./ModelDeliveryNative.vue'),'模型交付');
const ExternalPublishView=createAsyncView(()=>import('./ExternalPublish.vue'),'外部发布');
const VersionReportView=createAsyncView(()=>import('./NativeTrainingReport.vue'),'训练报告');
const route=useRoute(),router=useRouter(),projectId=String(route.params.projectId),scope=new AbortController();
const workspace=useWorkspace();
const sync=useChanglianSync(projectId,workspace.actorKey);
const syncDialog=ref(false);
onMounted(()=>sync.resume());
onUnmounted(()=>{scope.abort();sync.stop()});
// Reuse the existing project-scoped algorithm journal format; it is not business truth.
type PendingWrite={algorithmId:string;versionId?:undefined;body:AlgorithmForm}|{algorithmId:string;versionId:string;body:{remark:string}};
const pendingKey='cl_vue_algorithm_pending_v1:'+projectId,pending=ref<PendingWrite|null>(null),pendingError=ref(''),checking=ref(false),checkId=ref('');
try{
 const stored=JSON.parse(sessionStorage.getItem(pendingKey)||'null');
 if(stored){
  const versionWrite=Object.hasOwn(stored,'versionId');
  const keys=versionWrite?['remark']:['name','remark','industry','algorithm_type'];
  if(typeof stored.algorithmId!=='string'||(versionWrite&&(!stored.algorithmId||typeof stored.versionId!=='string'||!stored.versionId))||!stored.body||!keys.every(key=>typeof stored.body[key]==='string')||Object.keys(stored.body).length!==keys.length)throw new Error('待核记录无效');
  pending.value=stored;
  checkId.value=stored.algorithmId;
 }
}catch{pendingError.value='待核记录无法读取，请核对原记录；本页暂不提交。'}
const unconfirmed=computed(()=>!!pending.value||!!pendingError.value);
function savePending(value:PendingWrite|null){if(value)sessionStorage.setItem(pendingKey,JSON.stringify(value));else sessionStorage.removeItem(pendingKey);pending.value=value}
const owner={projectId,algorithmLibrary:true,algorithmPageSize:10,get:<T,>(url:string,options?:{signal?:AbortSignal})=>request<T>(url,options),
 async writeAlgorithm(method:'POST'|'PUT',id:string,body:AlgorithmForm){const result=await request<{ok:boolean;algorithm:{id:string}}>(`/api/v12/projects/${encodeURIComponent(projectId)}/algorithms${id?'/'+encodeURIComponent(id):''}?asset_view=true`,{method,body:JSON.stringify(body)});if(result.ok&&result.algorithm?.id&&(!id||id===result.algorithm.id)){savePending({algorithmId:result.algorithm.id,body});checkId.value=result.algorithm.id}return result}};
const api=modelBrowseApi(owner),management=algorithmManagementApi(owner),reads=useReadScope(scope);
const filterKeys=['query','algorithm_type','industry','source_type','training_state','category_ids','sort'] as const;
const filterLabels={query:'搜索',algorithm_type:'算法类型',industry:'行业',source_type:'来源',training_state:'训练状态',category_ids:'算法品目',sort:'排序'};
const algorithmTypeLabel=(type:string)=>type==='yolo_ultralytics'?'YOLO / Ultralytics':type;
const trainingLabels:Record<string,string>={all:'全部',trainable:'可训练',training:'训练中',trained:'已有训练版本',untrained:'尚未训练',blocked:'不可训练'};
const sourceLabels:Record<string,string>={internal:'本平台',external:'外部平台'};
const sortLabels:Record<string,string>={comprehensive:'综合排序',updated:'最近更新',training:'训练次数',metric:'mAP50',created:'最近创建',name:'名称升序',name_desc:'名称降序'};
const statusLabels:Record<string,string>={queued:'排队中',waiting:'等待资源',pending:'等待提交',starting:'启动中',running:'训练中',training:'训练中',paused:'已暂停',succeeded:'已训练',success:'已训练',completed:'已训练',failed:'训练失败',error:'训练失败',canceled:'已取消',cancelled:'已取消',stopped:'已停止'};
const defaults={query:'',algorithm_type:'',industry:'',source_type:'',training_state:'all',category_ids:'',sort:'comprehensive',page:1};
function routeFilters(routeQuery:LocationQuery){
 const result={...defaults};
 for(const key of filterKeys){if(typeof routeQuery[key]==='string'&&routeQuery[key])result[key]=routeQuery[key]}
 const page=Number(routeQuery.page);
 if(Number.isSafeInteger(page)&&page>0)result.page=page;
 return result;
}
const filterStorageKey='cl_vue_algorithm_library_filters_v2:'+JSON.stringify([useWorkspace().actorKey,projectId]);
const appliedFilters=computed(()=>routeFilters(route.query));
const filters=reactive({...appliedFilters.value});
const appliedTags=computed(()=>filterKeys.flatMap(key=>{
 const value=appliedFilters.value[key];
 if(value===defaults[key])return [];
 const labels=key==='source_type'?sourceLabels:key==='training_state'?trainingLabels:key==='sort'?sortLabels:undefined;
 const text=key==='category_ids'?value.split(',').map(id=>algorithms.value?.categories?.find(item=>String(item.id)===id)?.name||id).join('、')
   :key==='algorithm_type'?algorithmTypeLabel(value):labels?.[value]||value;
 return [{key,label:filterLabels[key]+' · '+text}];
}));
function external(algorithm:AlgorithmSummary){return algorithm.source_type?.toLowerCase()==='external'}
function canRetireVersion(algorithm:AlgorithmSummary){return !external(algorithm)||algorithm.provider_type?.toUpperCase()!=='CHANG_LIAN'}
function canOpenExternalPublish(algorithm:AlgorithmSummary){return external(algorithm)&&algorithm.provider_type?.toUpperCase()==='CHANG_LIAN'}
function sourceLabel(algorithm:AlgorithmSummary){
 if(!external(algorithm))return '本平台';
 return algorithm.source_name||(algorithm.provider_type?.toUpperCase()==='CHANG_LIAN'?'新畅联':'外部平台');
}
function stateLabel(status?:string|null){return status?statusLabels[status.toLowerCase()]||'状态未知':'未提供'}
const trainingTones:Partial<Record<string,StatusTone>>={
 failed:'failed',error:'failed',succeeded:'success',success:'success',completed:'success',
 running:'running',training:'running',starting:'running',queued:'pending',waiting:'pending',pending:'pending',
 paused:'warning',cancelled:'disabled',canceled:'disabled',stopped:'disabled',
};
function trainingTone(status?:string|null):StatusTone{
 return trainingTones[status?.toLowerCase()||'']||'unknown';
}
function algorithmTone(algorithm:AlgorithmSummary):StatusTone{
 if(algorithm.training_status)return trainingTone(algorithm.training_status);
 if(algorithm.trainable===false)return 'disabled';
 return algorithm.current_version?'ready':'pending';
}
function algorithmState(algorithm:AlgorithmSummary){
 if(algorithm.training_status)return stateLabel(algorithm.training_status);
 if(algorithm.trainable===false)return '不可训练';
 if(algorithm.current_version)return '可继续迭代';
 return '尚未训练';
}
function dateLabel(value?:string){return value?value.replace('T',' ').slice(0,19):'未提供'}
function integrationTarget(){return {name:'platform-integration',params:{projectId},query:{algorithm:selected.value,back:route.fullPath}};}
function trainingTarget(id:string){return {name:'training-create',params:{projectId},query:{algorithm:id,back:route.fullPath,dialog:'1'}};}
function versionReport(algorithmId:string,versionId:string,evaluation=false){
 return {name:'version-report',params:{projectId,algorithmId,versionId},query:{tab:evaluation?'evaluation':undefined,back:route.fullPath}};
}
const algorithms=ref<Paged<AlgorithmSummary>|null>(null),versions=ref<VersionPage|null>(null),detail=ref<VersionDetail|null>(null),basic=ref<AlgorithmBasic|null>(null);
const selected=computed(()=>String(route.query.algorithm||'')),versionPage=ref(1),drawer=ref(false),editing=ref(false),editingFromDetail=ref(false),editingId=ref(''),saving=ref(false),writeError=ref('');
const versionWorkspaceBusy=ref(false);
const lifecycleTarget=ref<LifecycleTarget|null>(null);
const catalogOperations=ref<{id:string;name:string;mode:'deletion'|'history'}>();
const retirement=ref<{algorithmId:string;algorithmName?:string;currentVersionId?:string;versionId?:string}>();
function closeRetirement(){
 retirement.value=undefined;
 if(route.query.retirement)void router.replace({query:{...route.query,retirement:undefined}});
}
const reportTarget=ref<string>();
const lifecycleKey='algorithm-lifecycle:'+JSON.stringify([useWorkspace().actorKey,projectId]);
const lifecyclePending=ref<LifecycleTarget|null>(null),lifecycleStorageProblem=ref(false);
try{
 const value=JSON.parse(sessionStorage.getItem(lifecycleKey)||'null');
 if(value!==null){
  if(!['rollback','version-delete'].includes(value.action)||typeof value.algorithmId!=='string'||!value.algorithmId
   ||typeof value.algorithmName!=='string'||typeof value.versionId!=='string'||!value.versionId
   ||typeof value.versionName!=='string'||(value.action==='rollback'&&(typeof value.currentVersionId!=='string'||!value.currentVersionId)))
   throw new Error('待核内容无效');
  lifecyclePending.value=value;
 }
}catch{lifecycleStorageProblem.value=true}
function saveLifecycle(value:LifecycleTarget|null){
 if(value)sessionStorage.setItem(lifecycleKey,JSON.stringify(value));
 else sessionStorage.removeItem(lifecycleKey);
 lifecyclePending.value=value;
}
const lifecycleNotice=ref<{message:string;receipt:VersionOperation}|null>(null);
const cleanupBusy=ref(false),cleanupError=ref('');
const incompleteCleanup=computed(()=>!!lifecycleNotice.value?.receipt&&lifecycleNotice.value.receipt.cleanup_status!=='cleanup_completed');
const cleanupDetails=computed(()=>{
 const receipt=lifecycleNotice.value?.receipt;
 if(cleanupError.value)return cleanupError.value;
 if(!incompleteCleanup.value||!receipt)return '';
 const status=receipt.cleanup_status==='cleanup_failed'?'部分产物清理失败。':'产物清理尚未确认完成。';
 return status+(receipt.cleanup_errors||[]).map(message=>browseError(new Error(message))).join('；');
});
function openVersionLifecycle(action:'version-delete'|'rollback',version:ModelVersion){
 rememberLayerFocus();
 const algorithm=versions.value?.algorithm;
 if(unconfirmed.value||saving.value||cleanupBusy.value||lifecyclePending.value||lifecycleStorageProblem.value
  ||!algorithm||algorithm.id!==selected.value||version.algorithm_id!==algorithm.id||
  !canRetireVersion(algorithm)||algorithm.current_version_id===version.id)return;
 const identity={algorithmId:algorithm.id,algorithmName:algorithm.name,versionId:version.id,versionName:version.version_name||version.id};
 if(action==='rollback'){
  if(!algorithm.current_version_id)return;
  lifecycleTarget.value={...identity,action,currentVersionId:algorithm.current_version_id};
 }else lifecycleTarget.value={...identity,action};
 lifecycleNotice.value=null;
}
async function lifecycleCompleted(target:LifecycleTarget,message:string,receipt:VersionOperation){
 lifecycleTarget.value=null;
 cleanupError.value='';
 lifecycleNotice.value={message,receipt};
 if(selected.value===target.algorithmId){
  if(route.query.version===deletedVersion(target))await router.replace({query:{...route.query,version:undefined}});
  if(selected.value===target.algorithmId)loadVersions();
 }
 load();
}
async function retryCleanup(){
 const notice=lifecycleNotice.value;
 if(!notice?.receipt||!incompleteCleanup.value||cleanupBusy.value)return;
 cleanupBusy.value=true;
 cleanupError.value='';
 try{
  const receipt=await retryVersionCleanup(projectId,notice.receipt);
  if(!scope.signal.aborted)lifecycleNotice.value={message:notice.message,receipt};
 }catch(cause){if(!scope.signal.aborted)cleanupError.value=browseError(cause)}
 finally{cleanupBusy.value=false}
}
const readOnlyAlgorithm=computed(()=>!!editingId.value&&(!basic.value?.editable||basic.value.source_type?.toUpperCase()==='EXTERNAL'));
const form=reactive<AlgorithmForm>({name:'',remark:'',industry:'',algorithm_type:''});
let searchTimer:number|undefined;
onUnmounted(()=>window.clearTimeout(searchTimer));
function load(showCached=false){
 const options={...appliedFilters.value};
 void reads.run('algorithms',signal=>api.algorithms(options,signal),value=>{algorithms.value=value},{
  projectId,group:'algorithms',identity:JSON.stringify(options),ttlMs:60_000,showCached,
 });
}
function filterQuery(next:typeof defaults){
 const query={...route.query};
 for(const key of filterKeys)query[key]=next[key]===defaults[key]?null:next[key];
 for(const key of filterKeys)if(query[key]===null)delete query[key];
 delete query.status;
 if(next.page===1)delete query.page;else query.page=String(next.page);
 return query;
}
function applyFilters(next:typeof defaults){
 window.clearTimeout(searchTimer);
 const query=filterQuery(next);
 delete query.algorithm;
 delete query.version;
 delete query.version_page;
 Object.assign(filters,next);
 void router.push({query});
}
function search(page=1){applyFilters({...filters,page})}
function scheduleAlgorithmSearch(){
 window.clearTimeout(searchTimer);
 searchTimer=window.setTimeout(()=>search(),300);
}
function applyCategorySelection(value:string[]){applyFilters({...appliedFilters.value,category_ids:value.join(','),page:1})}
function paginate(page:number){applyFilters({...appliedFilters.value,page})}
function clearTag(key:typeof filterKeys[number]){applyFilters({...appliedFilters.value,[key]:defaults[key],page:1})}
function toggleTrainable(){
 const training_state=filters.training_state==='trainable'?'all':'trainable';
 filters.training_state=training_state;
 applyFilters({...filters,training_state,page:1});
}
function algorithmTarget(id?:string){
 return {query:{...wipeNestedQuery({...route.query}),algorithm:id,version:undefined,version_page:undefined,convert_version:undefined,retirement:undefined}};
}
function choose(id:string){void router.push(algorithmTarget(id))}
function activateAlgorithm(event:MouseEvent,id:string){
 const target=event.target instanceof Element?event.target:null;
 if(target?.closest('a,button,input,select,textarea,[role="menu"],[contenteditable="true"],.el-dropdown,.el-popper'))return;
 choose(id);
}
function canOpenDeliveryFor(row:ModelVersion){
 const algorithm=versions.value?.algorithm||selectedAlgorithm.value;
 return !!row.has_model||(!!algorithm&&canOpenExternalPublish(algorithm));
}
function synced(){load();if(selected.value)loadVersions()}
const detailHeading=ref<HTMLElement>(),currentLink=ref('');
watch(selected,async(id,previous)=>{
 if(previous)currentLink.value=previous;
 await nextTick();
 if(id){detailHeading.value?.focus();return}
 const link=document.getElementById('algorithm-link-'+currentLink.value);
 (link||document.querySelector<HTMLElement>('.algorithm-library input'))?.focus();
});
function loadVersions(showCached=false){
 const algorithmId=selected.value,requestedPage=versionPage.value;
 if(algorithmId)void reads.run('versions',signal=>api.versions(algorithmId,requestedPage,signal),value=>{
 const lastPage=Math.max(1,Math.ceil(value.total/value.page_size));
 if(!reads.cached.versions&&versionPage.value>lastPage){changeVersionPage(lastPage);return}
 versions.value=value;
 },{projectId,group:'versions',identity:JSON.stringify([algorithmId,requestedPage]),ttlMs:60_000,showCached});
}
// The newest created version is returned by the version page owner as a bounded
// whole-algorithm identity, so paging never renames it and no extra report read is
// issued per page.
const latestCreated=computed(()=>versions.value?.latest_created_version??null);
function changeVersionPage(value:number){void router.push({query:{...route.query,version_page:value===1?undefined:String(value)}})}
const versionRemark=ref(''),versionSaveError=ref('');
// Lineage names come from the already loaded version page; no extra request and no
// inference from version naming.
const versionNames=computed(()=>Object.fromEntries((versions.value?.items||[]).map(row=>[row.id,row.version_name||row.id])));
const selectedAlgorithm=computed(()=>algorithms.value?.items.find(algorithm=>algorithm.id===selected.value)||versions.value?.algorithm);
function algorithmFacts(algorithm:AlgorithmSummary):[string,unknown][]{
 const facts:[string,unknown][]=[['算法 ID',algorithm.id],['更新时间',dateLabel(algorithm.updated_at)]];
 if(external(algorithm))facts.push(
  ['产品 ID',algorithm.external_product_id],
  ['品目 ID',algorithm.external_category_id],
  ['外部状态',algorithm.external_status||(algorithm.external_active===true?'已启用':algorithm.external_active===false?'已停用':'未提供')],
 );
 return facts;
}
const canEditVersion=computed(()=>!!selectedAlgorithm.value&&selectedAlgorithm.value.id===detail.value?.algorithm_id);
// Lineage-related versions are resolved on demand by their real ids, at most two
// bounded reads per opened version, and never by scanning the whole history.
const lineageNames=ref<Record<string,string>>({});
async function resolveLineageNames(value:VersionDetail){
  const ids=[value.version.base_version_id,value.version.parent_version_id]
    .filter((id):id is string=>!!id&&!versionNames.value[id]&&!lineageNames.value[id]);
  for(const id of [...new Set(ids)].slice(0,2)){
    try{
      const fetched=await api.detail(value.algorithm_id,id,scope.signal);
      lineageNames.value={...lineageNames.value,[id]:fetched.version.version_name||id};
    }catch{/* a missing lineage version stays unresolved instead of being guessed */}
  }
}
function setDetail(value:VersionDetail){
  detail.value=value;versionRemark.value=value.version.remark||'';
  void resolveLineageNames(value);
}
const conversionEntry=ref<{algorithm:string;version:string}>();
const conversionOpen=computed(()=>Boolean(selected.value&&typeof route.query.convert_version==='string'&&route.query.convert_version));
const conversionsVersion=computed(()=>typeof route.query.conversions==='string'?route.query.conversions:'');
const conversionJob=computed(()=>typeof route.query.conversion_job==='string'?route.query.conversion_job:'');
const legacyConversionVersion=ref('');
watch([selected,conversionsVersion,conversionJob,()=>route.query.version],([algorithm,version,job,queryVersion],_previous,onCleanup)=>{
 legacyConversionVersion.value='';
 if(!algorithm||!job||version||(typeof queryVersion==='string'&&queryVersion))return;
 const controller=new AbortController();
 onCleanup(()=>controller.abort());
 void loadConversionJob(projectId,job,controller.signal).then(value=>{
  if(controller.signal.aborted)return;
  const trace=value.source_trace||{};
  const traceVersion=typeof trace.version_id==='string'?trace.version_id:'';
  const traceAlgorithm=typeof trace.algorithm_id==='string'?trace.algorithm_id:'';
  if(traceVersion&&(!traceAlgorithm||traceAlgorithm===algorithm))legacyConversionVersion.value=traceVersion;
 }).catch(()=>{});
},{immediate:true});
const effectiveConversionsVersion=computed(()=>conversionsVersion.value||(conversionJob.value?(typeof route.query.version==='string'&&route.query.version?route.query.version:legacyConversionVersion.value):''));
const inlineConversionOpen=computed(()=>activeLayer.value==='conversions'&&!!conversionJob.value);
const deliveryVersion=computed(()=>typeof route.query.delivery_version==='string'?route.query.delivery_version:'');
const externalPublishVersion=computed(()=>typeof route.query.external_publish_version==='string'?route.query.external_publish_version:'');
const reportVersion=computed(()=>typeof route.query.report_version==='string'?route.query.report_version:'');
const reportEvaluation=computed(()=>route.query.report_tab==='evaluation');
const activeLayer=computed<'algorithm-report'|'conversions'|'report'|'delivery'|'external-publish'|'convert'|'version'|'algorithm'|'algorithm-editor'|'catalog-operations'|'retirement'|'lifecycle'|''>(()=>{
 if(lifecycleTarget.value)return 'lifecycle';
 if(reportTarget.value)return 'algorithm-report';
 if(catalogOperations.value)return 'catalog-operations';
 if(retirement.value)return 'retirement';
 if(editing.value)return 'algorithm-editor';
 if(!selected.value)return '';
 if(effectiveConversionsVersion.value)return 'conversions';
 if(reportVersion.value)return 'report';
  if(externalPublishVersion.value)return 'external-publish';
  if(deliveryVersion.value)return 'delivery';
 if(conversionOpen.value)return 'convert';
 if(typeof route.query.version==='string'&&route.query.version)return 'version';
 return 'algorithm';
});
const versionFrameworks=computed(()=>[...new Set((versions.value?.items||[]).map(row=>row.framework).filter((value):value is string=>!!value))]);
const layerDepth:Record<string,number>={library:0,algorithm:1,version:2,conversions:3,report:4,delivery:4,'external-publish':4,convert:4,'algorithm-report':4,'algorithm-editor':6,'catalog-operations':4,retirement:4,lifecycle:5};
const layerFocus=new Map<string,HTMLElement>();
function rememberLayerFocus(preferred?:HTMLElement){
 const layer=activeLayer.value||'library',element=preferred??document.activeElement;
 if(element instanceof HTMLElement&&element.isConnected)layerFocus.set(layer,element);
}
function openCatalogOperations(entry:{id:string;name:string;mode:'deletion'|'history'}){
 rememberLayerFocus();
 catalogOperations.value=entry;
}
function openRetirement(target:{algorithmId:string;algorithmName?:string;currentVersionId?:string;versionId?:string}){
 rememberLayerFocus();
 retirement.value=target;
}
watch(activeLayer,async(next,previous)=>{
 if(next===previous)return;
 const nextKey=next||'library',previousKey=previous||'library';
 if((layerDepth[nextKey]??0)>=(layerDepth[previousKey]??0))return;
 await nextTick();
 let attempts=24;
 const restore=()=>{
  const target=layerFocus.get(nextKey);
  if(target?.isConnected&&target.offsetParent!==null){target.focus({preventScroll:true});return}
  if(attempts-->0)window.requestAnimationFrame(restore);
 };
 window.requestAnimationFrame(restore);
});
const deliveryRollback=computed(()=>{
 const algorithm=selectedAlgorithm.value,current=deliveryVersion.value;
 if(!algorithm||!current||algorithm.current_version_id!==current||!canRetireVersion(algorithm))return null;
 const target=algorithm.rollback_target_version_id;
 if(!target||target===current)return null;
 const targetVersion=versions.value?.items.find(row=>row.id===target);
 return {
  action:'rollback' as const,algorithmId:algorithm.id,algorithmName:algorithm.name,
  versionId:target,versionName:targetVersion?.version_name||target,currentVersionId:current,
 };
});
function nestedQuery(patch:Record<string,string|undefined>){
 const query={...route.query,...patch} as LocationQueryRaw;
 if('report_version' in patch&&!patch.report_version)query.report_legacy_back=undefined;
 for(const [key,value] of Object.entries(query))if(value===undefined||value===''||value===null)delete query[key];
 void router.push({query});
}
function wipeNestedQuery(query:LocationQueryRaw){
 for(const key of ['conversions','conversion_job','conversion_detail_tab','delivery_version','external_publish_version','report_version','report_tab','view','issue','convert_version','report_legacy_back'])delete query[key];
 return query;
}
 function openConversions(versionId:string){rememberLayerFocus();nestedQuery({conversions:versionId,conversion_job:undefined,conversion_detail_tab:undefined,convert_version:undefined,external_publish_version:undefined})}
function openDelivery(versionId:string){rememberLayerFocus();nestedQuery({delivery_version:versionId,external_publish_version:undefined})}
type VersionReportMode={evaluation?:boolean;tab?:'evaluation'|'trace'|'iteration'};
function openVersionReport(versionId:string,mode:boolean|VersionReportMode=false){
 rememberLayerFocus();
 const options:VersionReportMode=typeof mode==='boolean'?{evaluation:mode}:mode;
 const tab=options.tab==='trace'?'trace':options.tab==='evaluation'||options.tab==='iteration'?'evaluation':options.evaluation?'evaluation':undefined;
 nestedQuery({report_version:versionId,report_tab:tab,view:options.tab==='iteration'?'iteration':undefined,issue:undefined,external_publish_version:undefined});
}
 function closeConversions(){nestedQuery({conversions:undefined,conversion_job:undefined,conversion_detail_tab:undefined})}
function closeDelivery(){nestedQuery({delivery_version:undefined})}
function openExternalPublish(versionId:string){
 rememberLayerFocus();
 nestedQuery({external_publish_version:versionId,delivery_version:undefined,conversions:undefined,conversion_job:undefined,report_version:undefined,report_tab:undefined,view:undefined,issue:undefined,convert_version:undefined});
}
function closeExternalPublish(){nestedQuery({external_publish_version:undefined})}
function openDeliveryRollback(){
 if(!deliveryRollback.value||saving.value||lifecyclePending.value||lifecycleStorageProblem.value)return;
 const target=deliveryRollback.value;
 closeDelivery();
 lifecycleTarget.value=target;
 lifecycleNotice.value=null;
}
function openVersionFromReport(versionId:string){
 nestedQuery({report_version:undefined,report_tab:undefined,view:undefined,issue:undefined,external_publish_version:undefined,version:versionId});
}
function openConversionsFromReport(versionId:string){
 nestedQuery({report_version:undefined,report_tab:undefined,view:undefined,issue:undefined,external_publish_version:undefined,conversions:versionId,conversion_job:undefined,conversion_detail_tab:undefined});
}
function openDeliveryFromReport(versionId:string){
 nestedQuery({report_version:undefined,report_tab:undefined,view:undefined,issue:undefined,external_publish_version:undefined,delivery_version:versionId});
}
 function openReportFromAlgorithmReport(versionId:string,evaluation=false){
 reportTarget.value=undefined;
 openVersionReport(versionId,evaluation);
}
 function viewReportReceipt(jobId:string){
  if(!jobId)return;
  void router.push({name:'training-tasks',params:{projectId},query:{task:jobId,detail:'data'}});
 }
 function switchReportJob(jobId:string){
  if(!jobId)return;
  void router.push({name:'training-tasks',params:{projectId},query:{report:jobId}});
 }
 function closeVersionReport(){
  const back=route.query.report_legacy_back==='1'&&typeof route.query.back==='string'?route.query.back:'';
  if(back.startsWith('/projects/')){
   try{const target=router.resolve(back);if(target.params.projectId===projectId){void router.replace(target);return}}catch{/* Fall back to the normal report-layer close. */}
  }
  nestedQuery({report_version:undefined,report_tab:undefined,view:undefined,issue:undefined});
 }
function closeAlgorithmDetail(){
 const query=wipeNestedQuery({...route.query});
 for(const key of ['algorithm','version','version_page','convert_version','retirement'])delete query[key];
 void router.replace({query});
}
function openCreateConversion(versionId:string,algorithmName?:string,versionName?:string){
 rememberLayerFocus();
 nestedQuery({convert_version:versionId,external_publish_version:undefined,...(algorithmName?{algorithm_name:algorithmName}:{}),...(versionName?{version_name:versionName}:{})});
}
function finishCloseAlgorithm(done:()=>void){closeAlgorithmDetail();done()}
function finishCloseVersion(done:()=>void){if(saving.value||versionWorkspaceBusy.value)return;closeDetail();done()}
function finishCloseConversions(done:()=>void){closeConversions();done()}
function finishCloseDelivery(done:()=>void){closeDelivery();done()}
function finishCloseExternalPublish(done:()=>void){closeExternalPublish();done()}
function finishCloseReport(done:()=>void){closeVersionReport();done()}
watch([selected,()=>route.query.convert_version],([algorithm,version])=>{
 if(algorithm&&typeof version==='string'&&version)conversionEntry.value={algorithm,version};
 else if(conversionEntry.value?.algorithm!==algorithm)conversionEntry.value=undefined;
},{immediate:true});
function closeConversion(){
 void router.replace({query:{...route.query,convert_version:undefined}});
}
function versionDetail(id:string){rememberLayerFocus();void router.push({query:{...route.query,version:id}})}
function versionDownload(algorithmId:string,versionId:string){
 return `/api/v12/projects/${encodeURIComponent(projectId)}/algorithms/${encodeURIComponent(algorithmId)}/versions/${encodeURIComponent(versionId)}/download`;
}
function loadVersionDetail(id:string){
 drawer.value=true;
 detail.value=null;
 versionSaveError.value='';
 void reads.run('detail',signal=>api.detail(selected.value,id,signal),setDetail);
}
function closeDetail(){
 if(route.query.version)void router.push({query:{...route.query,version:undefined}});
}
async function saveVersionRemark(){
 if(saving.value||unconfirmed.value||!canEditVersion.value||!detail.value||detail.value.algorithm_id!==selected.value)return;
 const algorithmId=detail.value.algorithm_id,versionId=detail.value.version.id,remark=versionRemark.value;
 try{savePending({algorithmId,versionId,body:{remark}});checkId.value=algorithmId}
 catch{pendingError.value='待核记录无法保存，本次未提交。';return}
 saving.value=true;
 versionSaveError.value='';
 try{
  try{
   const url='/api/v12/projects/'+encodeURIComponent(projectId)+'/algorithms/'+encodeURIComponent(algorithmId)+'/versions/'+encodeURIComponent(versionId)+'?asset_view=true';
   const result=await request<{ok:boolean}>(url,{method:'PUT',body:JSON.stringify({remark})});
   if(result.ok!==true)throw new Error('模型版本写入结果尚未核验');
  }catch(cause){
   const status=(cause as {httpStatus?:number}).httpStatus;
   if(status&&[400,401,403,404,409,422].includes(status))savePending(null);
   throw cause;
  }
  const saved=await api.detail(algorithmId,versionId,scope.signal);
  if(saved.version.remark!==remark)throw new Error('版本备注与提交内容不同，请核验后再操作。');
  savePending(null);
  if(scope.signal.aborted)return;
  if(drawer.value&&selected.value===algorithmId&&detail.value?.version.id===versionId)setDetail(saved);
  load();
  if(selected.value===algorithmId)loadVersions();
 }catch(cause){if(!scope.signal.aborted)versionSaveError.value=browseError(cause)}
 finally{saving.value=false}
}
function edit(id='',fromDetail=false){
 const detail=[...document.querySelectorAll<HTMLElement>('.algorithm-detail-dialog')].find(element=>element.offsetParent!==null);
 const name=selectedAlgorithm.value?.name||id;
 const opener=detail?[...detail.querySelectorAll<HTMLElement>('button[aria-label]')].find(button=>button.getAttribute('aria-label')===`更多操作：${name}`)
  :document.querySelector(`#algorithm-link-${CSS.escape(id)}`)?.closest('.algorithm-card')?.querySelector<HTMLElement>('.algorithm-card-actions button[aria-label]');
 rememberLayerFocus(opener??undefined);
 editingFromDetail.value=fromDetail;
 reads.cancel('basic');editing.value=true;editingId.value=id;basic.value=null;writeError.value='';Object.assign(form,{name:'',remark:'',industry:'',algorithm_type:''});if(id)void reads.run('basic',signal=>management.basic(id,signal),value=>{basic.value=value;Object.assign(form,{name:value.name,remark:value.remark||'',industry:value.industry||'',algorithm_type:value.algorithm_type||''})})}
function focusEditorOnOpened(){
 const editor=[...document.querySelectorAll<HTMLElement>('.algorithm-editor')].find(element=>element.getClientRects().length>0&&getComputedStyle(element).display!=='none');
 if(!editor)return;
 const active=document.activeElement,disabledInside=active instanceof HTMLButtonElement||active instanceof HTMLInputElement||active instanceof HTMLTextAreaElement||active instanceof HTMLSelectElement?active.disabled:false;
 if(editor.contains(active)&&!disabledInside)return;
 const first=editor.querySelector<HTMLElement>('input:not([disabled]),textarea:not([disabled]),button:not([disabled]):not(.el-dialog__headerbtn)');
 (first??editor).focus({preventScroll:true});
}
let editorFocusTimer:number|undefined;
function focusEditorOnOpen(){
 if(editorFocusTimer!==undefined)window.clearTimeout(editorFocusTimer);
 editorFocusTimer=window.setTimeout(()=>{editorFocusTimer=undefined;focusEditorOnOpened()},0);
}
watch(saving,isSaving=>{if(isSaving)focusEditorOnOpen()});
onUnmounted(()=>{if(editorFocusTimer!==undefined)window.clearTimeout(editorFocusTimer)});
async function save(){
 if(saving.value||unconfirmed.value||readOnlyAlgorithm.value)return;
 if(!form.name.trim()){writeError.value='请填写算法名称';return}
 const body={...form,name:form.name.trim(),industry:form.industry.trim(),algorithm_type:form.algorithm_type.trim()};
 try{savePending({algorithmId:editingId.value,body});checkId.value=editingId.value}catch{pendingError.value='待核记录无法保存，本次未提交。';return}
 saving.value=true;writeError.value='';
 try{const saved=await management.save(editingId.value,body,scope.signal);savePending(null);if(scope.signal.aborted)return;editing.value=false;load();if(selected.value===saved.id)loadVersions();else choose(saved.id)}
 catch(cause){if((cause as {writeRejected?:boolean}).writeRejected){try{savePending(null)}catch{pendingError.value='待核记录无法清除，请核对后再操作。'}}if(!scope.signal.aborted)writeError.value=browseError(cause)}
 finally{saving.value=false}
}
async function verifyPending(){
 const savedPending=pending.value,id=savedPending?.algorithmId||checkId.value.trim();if(!savedPending||!id||checking.value)return;
 checking.value=true;pendingError.value='';
 try{
  if(savedPending.versionId!==undefined){
   const saved=await api.detail(id,savedPending.versionId,scope.signal);
   if(scope.signal.aborted)return;
 if(saved.version.remark!==savedPending.body.remark)throw new Error('权威版本备注与待核内容不同，请核对原记录。');
   savePending(null);
   if(selected.value===id&&detail.value?.version.id===savedPending.versionId)setDetail(saved);
  }else{
   const saved=await management.basic(id,scope.signal);
   if(scope.signal.aborted)return;
 if(Object.keys(savedPending.body).some(key=>saved[key as keyof AlgorithmForm]!==savedPending.body[key as keyof AlgorithmForm]))throw new Error('权威记录与待核内容不同，请核对原记录。');
   savePending(null);
  }
  editing.value=false;load();
  if(selected.value===id)loadVersions();else choose(id);
 }catch(cause){if(!scope.signal.aborted)pendingError.value=browseError(cause)}
 finally{checking.value=false}

}
async function initializeFilters(){
 if(![...filterKeys,'page'].some(key=>key in route.query)){
  try{
   const stored=JSON.parse(sessionStorage.getItem(filterStorageKey)||'null');
   if(stored&&typeof stored==='object'){
    const restored=routeFilters(stored);
    if(JSON.stringify(restored)!==JSON.stringify(appliedFilters.value)){
     const failure=await router.replace({query:filterQuery(restored)});
     if(!failure)return;
    }
   }
  }catch{/* Storage is optional. */}
 }
 if(scope.signal.aborted)return;
 persistFilters(JSON.stringify(appliedFilters.value));
}
function persistFilters(value:string){
 window.clearTimeout(searchTimer);
 Object.assign(filters,appliedFilters.value);
 try{sessionStorage.setItem(filterStorageKey,value)}catch{/* The current URL still holds the filters. */}
 load(true);
}
void initializeFilters();
watch(()=>JSON.stringify(appliedFilters.value),persistFilters);
watch([selected,()=>route.query.version_page],()=>{
 reads.cancel('versions');
 versions.value=null;
 const page=Number(route.query.version_page);
 versionPage.value=Number.isSafeInteger(page)&&page>0?page:1;
 loadVersions(true);
},{immediate:true});
watch([versions,selected,()=>route.query.retirement],([page,id,intent])=>{
 if(!page||page.algorithm.id!==id||canRetireVersion(page.algorithm)||typeof intent!=='string'||!intent)return;
 const current=page.algorithm.current_version_id||undefined;
 retirement.value={algorithmId:id,algorithmName:page.algorithm.name,currentVersionId:current,versionId:intent==='status'||intent===current?undefined:intent};
});
watch([selected,()=>route.query.version],([algorithm,version])=>{
 reads.cancel('detail');
 drawer.value=false;
 if(algorithm&&typeof version==='string'&&version)loadVersionDetail(version);
},{immediate:true});
</script>
<template><section class="algorithm-library" aria-label="算法库卡片管理">
  <header class="algorithm-library-heading">
   <div class="algorithm-library-title">
    <h1>算法库</h1>
   </div>
   <div class="algorithm-toolbar">
    <el-button class="workspace-action-secondary sync-library-action" :icon="Refresh"
     :class="{'sync-spinning':sync.syncActive.value}" @click="syncDialog=true">
     {{sync.syncActive.value?'同步畅联云 · 正在同步':'同步畅联云'}}
    </el-button>
    <el-button type="primary" :disabled="unconfirmed" @click="edit()">新增算法</el-button>
   </div>
  </header>
 <el-alert v-if="lifecycleStorageProblem" title="版本操作待核记录无法读取，请核对原记录。" type="error" :closable="false"/>
 <el-alert v-if="lifecyclePending && !lifecycleTarget" title="版本操作待核对。" type="warning" :closable="false">
  <el-button @click="lifecycleTarget=lifecyclePending">核对版本操作</el-button>
 </el-alert>
 <el-alert v-if="lifecycleNotice" :title="lifecycleNotice.message" :type="incompleteCleanup?'warning':'success'" :closable="!cleanupBusy" @close="lifecycleNotice=null">
  <p v-if="cleanupDetails">{{ cleanupDetails }}</p>
  <el-button v-if="incompleteCleanup" :loading="cleanupBusy" @click="retryCleanup">重试产物清理</el-button>
 </el-alert>
 <div v-if="unconfirmed"><el-alert title="保存结果尚未核验，请先核对，勿重复提交。" type="warning" :closable="false"/><p v-if="pending?.versionId">待核算法 {{ pending.algorithmId }} · 版本 {{ pending.versionId }}</p><p v-else-if="pending">{{ pending.algorithmId?'编辑或创建回执已记录，将读取该算法核对。':'创建回执未返回算法 ID，请核对原记录后填写对应 ID。' }}</p><el-input v-if="pending" v-model="checkId" aria-label="待核算法 ID" placeholder="待核算法 ID" :disabled="!!pending.algorithmId||checking"/><el-button v-if="pending" :loading="checking" :disabled="!(pending.algorithmId||checkId.trim())" @click="verifyPending">核对保存结果</el-button><el-alert v-if="pendingError" :title="pendingError" type="error" :closable="false"/></div>
  <form class="algorithm-filters workspace-panel" @submit.prevent="search()">
  <div class="algorithm-query-row">
   <el-input v-model="filters.query" aria-label="搜索算法" placeholder="搜索算法名称 / ID" :prefix-icon="Search" clearable @input="scheduleAlgorithmSearch"/>
   <AlgorithmCategoryPicker :model-value="appliedFilters.category_ids?appliedFilters.category_ids.split(',').filter(Boolean):[]" :categories="algorithms?.categories||[]" :actor-key="workspace.actorKey" :project-id="projectId" @apply="applyCategorySelection"/>
   <el-button :aria-pressed="filters.training_state==='trainable'" :icon="Check" class="algorithm-trainable-toggle workspace-action-secondary" @click="toggleTrainable">仅看可训练</el-button>
   <div class="algorithm-filter-actions">
    <el-button native-type="submit" :loading="reads.busy.algorithms" class="workspace-action-secondary">查询</el-button>
    <el-button class="workspace-action-ghost" @click="applyFilters({...defaults})">重置</el-button>
   </div>
  </div>
  <div class="algorithm-filter-list">
  <el-select v-for="key in ['algorithm_type','industry'] as const" :key="key" v-model="filters[key]" :aria-label="filterLabels[key]" :placeholder="filterLabels[key]" placement="top-start" :fallback-placements="['bottom-start']" filterable clearable @change="search()">
   <el-option label="全部" value=""/><el-option v-for="value in algorithms?.filter_options?.[key]||[]" :key="value" :label="key==='algorithm_type'?algorithmTypeLabel(value):value" :value="value"/>
  </el-select>
  <el-select v-model="filters.source_type" aria-label="来源" placeholder="来源" placement="top-start" :fallback-placements="['bottom-start']" clearable @change="search()">
   <el-option label="全部来源" value=""/><el-option v-for="(label,value) in sourceLabels" :key="value" :label="label" :value="value"/>
  </el-select>
  <el-select v-model="filters.training_state" aria-label="训练状态" placement="top-start" :fallback-placements="['bottom-start']" @change="search()">
   <el-option v-for="(label,value) in trainingLabels" :key="value" :label="value==='all'?'全部训练状态':label" :value="value"/>
  </el-select>
  </div>
 </form>
 <div class="algorithm-results-bar">
  <div class="algorithm-filter-meta">
   <span v-if="algorithms" class="algorithm-result-count" aria-live="polite">共 <strong>{{algorithms.total}}</strong> 个算法</span>
   <el-tag v-for="tag in appliedTags" :key="tag.key" closable @close="clearTag(tag.key)">{{ tag.label }}</el-tag>
   <el-button v-if="appliedTags.length" link @click="applyFilters({...defaults})">清空筛选</el-button>
  </div>
  <div class="algorithm-result-tools">
   <el-select v-model="filters.sort" aria-label="排序" placement="top-start" :fallback-placements="['bottom-start']" @change="search()">
    <el-option v-for="(label,value) in sortLabels" :key="value" :label="label" :value="value"/>
   </el-select>
   <el-tooltip content="卡片显示当前版本保存的 mAP50。指标可能来自训练 Val 或独立评测，不同基准不可直接比较。" placement="top-end">
    <el-button class="algorithm-metric-note" link :icon="InfoFilled">指标口径</el-button>
   </el-tooltip>
  </div>
 </div>
 <el-alert v-if="reads.errors.algorithms" :title="reads.errors.algorithms"
  :description="algorithms?'保留上次读取成功的算法列表。':''" type="error" :closable="false"/>
 <p v-else-if="reads.cached.algorithms" role="status">正在更新算法 · 显示上次读取结果</p>
 <el-skeleton v-if="!algorithms&&reads.busy.algorithms" :rows="6" animated/>
 <div v-else class="algorithm-cards" :aria-busy="reads.busy.algorithms">
  <article v-for="algorithm in algorithms?.items||[]" :key="algorithm.id" class="algorithm-card workspace-elevated-card"
   @click="activateAlgorithm($event,algorithm.id)">
   <div class="algorithm-card-overview">
    <div class="algorithm-identity">
     <span class="algorithm-mark" :class="{'algorithm-mark-external':external(algorithm)}" aria-hidden="true">
      <el-icon v-if="external(algorithm)"><Aim/></el-icon>
      <template v-else>{{ (typeof algorithm.name==='string'?Array.from(algorithm.name.trim())[0]:'')||'算' }}</template>
     </span>
     <div class="algorithm-copy"><h2><router-link :id="'algorithm-link-'+algorithm.id" class="algorithm-title-link workspace-ellipsis" :title="algorithm.name" :to="algorithmTarget(algorithm.id)" @click="rememberLayerFocus()">{{ algorithm.name }}</router-link></h2>
     <div class="algorithm-identity-meta">
      <span v-if="algorithm.algorithm_type">{{algorithmTypeLabel(algorithm.algorithm_type)}}</span>
      <span>{{sourceLabel(algorithm)}}</span>
      <span v-if="algorithm.industry">{{algorithm.industry}}</span>
      <span v-if="algorithm.version_count!=null">{{algorithm.version_count}} 个版本</span>
     </div>
     <p v-if="algorithm.remark" class="algorithm-meta algorithm-card-remark" :title="algorithm.remark">{{ algorithm.remark }}</p>
     </div>
    </div>
    <div class="algorithm-summary" aria-label="版本与训练">
     <dl class="algorithm-metrics">
      <div><dt>当前版本</dt>
       <dd v-if="algorithm.current_version?.version_name||algorithm.current_version_id" :title="algorithm.current_version?.version_name||algorithm.current_version_id">{{algorithm.current_version?.version_name||algorithm.current_version_id}}</dd>
       <dd v-else class="algorithm-metric-missing">未设置</dd>
      </div>
      <div><dt>当前版本 mAP50</dt><dd v-if="algorithm.map50_percent!=null" class="algorithm-metric-value">{{algorithm.map50_percent.toFixed(1)}}%</dd><dd v-else class="algorithm-metric-missing">暂无指标</dd></div>
      <div><dt>成功训练</dt><dd v-if="algorithm.successful_training_count!=null" class="algorithm-metric-value">{{algorithm.successful_training_count}} <span>次</span></dd><dd v-else class="algorithm-metric-missing">未提供</dd></div>
      <div><dt>最新创建</dt><dd v-if="algorithm.latest_created_version?.id" :title="algorithm.latest_created_version.version_name||algorithm.latest_created_version.id">{{algorithm.latest_created_version.version_name||algorithm.latest_created_version.id}}</dd><dd v-else class="algorithm-metric-missing">未提供</dd></div>
     </dl>
    </div>
    <footer>
     <div class="algorithm-card-status">
      <WorkspaceStatus v-if="algorithm.training_status||(!algorithm.current_version&&!algorithm.current_version_id&&algorithm.trainable!==false)" :tone="algorithmTone(algorithm)" :label="algorithmState(algorithm)"/>
      <WorkspaceStatus :tone="algorithm.trainable===true?'ready':algorithm.trainable===false?'disabled':'unknown'"
       :label="algorithm.trainable===true?'可训练':algorithm.trainable===false?'不可训练':'训练条件未提供'" :title="algorithm.trainability_message"/>
      <small v-if="algorithm.updated_at" class="algorithm-update">更新于 {{ dateLabel(algorithm.updated_at) }}</small>
     </div>
     <div class="algorithm-card-actions">
     <el-button v-if="algorithm.trainable===true" class="workspace-action-soft" tag="router-link" :to="trainingTarget(algorithm.id)">训练</el-button>
     <AlgorithmActionsMenu :name="algorithm.name" :external="external(algorithm)" :edit-disabled="unconfirmed"
        :integration-to="integrationTarget()" @report="reportTarget=algorithm.id" @edit="edit(algorithm.id)"
       @remove="openCatalogOperations({id:algorithm.id,name:algorithm.name,mode:'deletion'})"/>
     </div>
    </footer>
    <p v-if="algorithm.trainable===false&&algorithm.trainability_message" class="algorithm-blocked">{{ algorithm.trainability_message }}</p>
   </div>
  </article>
 </div>
 <el-empty v-if="algorithms&&!algorithms.items.length" description="暂无匹配算法"/>
  <div v-if="algorithms" class="pagination"><el-pagination :current-page="appliedFilters.page" :page-size="10" :total="algorithms.total" layout="prev, pager, next" @current-change="paginate"/></div>
    <el-dialog :model-value="activeLayer==='algorithm'||(activeLayer==='algorithm-editor'&&editingFromDetail)" :title="selectedAlgorithm?.name||'未命名算法'" width="min(1180px,calc(100vw - 48px))" align-center append-to-body
   class="algorithm-detail-dialog" :close-on-click-modal="false" :before-close="finishCloseAlgorithm" @closed="scheduleModalLockRelease">
   <section class="algorithm-detail" aria-label="算法详情与版本">
    <div class="algorithm-detail-hero">
     <div v-if="selectedAlgorithm" class="algorithm-detail-identity">
      <div class="algorithm-detail-name-row">
       <span class="algorithm-kicker">算法身份</span>
       <strong class="algorithm-detail-name">{{ selectedAlgorithm.name||'未命名算法' }}</strong>
       <code class="algorithm-detail-id">{{ selectedAlgorithm.id }}</code>
      </div>
      <div class="algorithm-detail-summary" aria-label="算法业务概览">
       <WorkspaceStatus :tone="algorithmTone(selectedAlgorithm)" :label="algorithmState(selectedAlgorithm)"/>
       <span>{{ algorithmTypeLabel(selectedAlgorithm.algorithm_type||'') }} · 当前版本 {{ selectedAlgorithm.current_version?.version_name||selectedAlgorithm.current_version_id||'未提供' }} ·
       模型版本 {{ versions?.total??selectedAlgorithm.version_count??'未提供' }} 个 · 框架 {{ versionFrameworks.join(' / ')||'未提供' }}</span>
      </div>
     </div>
     <div v-if="selectedAlgorithm" class="algorithm-toolbar">
      <el-button v-if="selectedAlgorithm.trainable===true" type="primary" @click="router.push(trainingTarget(selected))">训练</el-button>
      <AlgorithmActionsMenu :name="selectedAlgorithm.name" :external="external(selectedAlgorithm)" :edit-disabled="unconfirmed"
        :integration-to="integrationTarget()" @report="reportTarget=selectedAlgorithm.id" @edit="edit(selectedAlgorithm.id,true)"
       @remove="openCatalogOperations({id:selectedAlgorithm.id,name:selectedAlgorithm.name,mode:'deletion'})"/>
     </div>
    </div>
    <details v-if="selectedAlgorithm" class="algorithm-metadata"><summary>技术信息</summary>
     <p v-if="selectedAlgorithm.remark" class="algorithm-remark">{{ selectedAlgorithm.remark }}</p>
     <ReadOnlyFacts :fields="algorithmFacts(selectedAlgorithm)"/>
    </details>
    <header class="algorithm-versions-head"><div><span class="algorithm-section-kicker">版本记录</span><h3>模型版本</h3>
     <p v-if="versions" class="algorithm-versions-meta">共 {{ versions.total }} 个版本 · 当前版本 {{ selectedAlgorithm?.current_version?.version_name||selectedAlgorithm?.current_version_id||'未提供' }}<template v-if="latestCreated?.id"> · 最新创建 {{ latestCreated?.version_name||latestCreated?.id }}</template></p></div>
     <div v-if="versions" class="algorithm-versions-tools">
      <el-button class="workspace-action-secondary" @click="openCatalogOperations({id:versions.algorithm.id,name:versions.algorithm.name,mode:'history'})">版本操作历史</el-button>
      <el-button v-if="!canRetireVersion(versions.algorithm)" class="workspace-action-ghost" @click="openRetirement({algorithmId:versions.algorithm.id,algorithmName:versions.algorithm.name})">外部退役诊断</el-button>
     </div>
    </header>
    <el-alert v-if="reads.errors.versions" :title="reads.errors.versions" type="error" :closable="false"/>
    <el-table class="algorithm-versions-table" :data="versions?.items||[]" row-key="id" v-loading="reads.busy.versions" empty-text="暂无版本" max-height="360">
     <el-table-column label="模型版本" min-width="165"><template #default="{row}"><strong>{{ row.version_name||row.id }}</strong><el-tag v-if="versions?.algorithm.current_version_id===row.id" type="info">当前版本</el-tag><el-tag v-if="latestCreated?.id===row.id" type="info" effect="plain">最新创建</el-tag><small class="version-id">{{ row.id }}</small></template></el-table-column>
     <el-table-column label="训练状态" min-width="100"><template #default="{row}"><WorkspaceStatus :tone="trainingTone(row.training_status)" :label="stateLabel(row.training_status)"/></template></el-table-column>
     <el-table-column prop="framework" label="框架" min-width="90"/>
     <el-table-column label="操作" min-width="320" align="right" header-align="right"><template #default="{row}">
      <div class="algorithm-version-actions">
       <el-button class="workspace-action-secondary" @click="versionDetail(row.id)">详情</el-button>
       <el-button class="workspace-action-soft" @click="openVersionReport(row.id)">训练报告</el-button>
       <el-button class="workspace-action-secondary" @click="openConversions(row.id)">转换</el-button>
       <el-tooltip :disabled="canOpenDeliveryFor(row)" content="当前版本没有可交付的模型产物" placement="top">
        <span><el-button class="workspace-action-secondary" :disabled="!canOpenDeliveryFor(row)"
         @click="openDelivery(row.id)">模型交付</el-button></span>
       </el-tooltip>
       <OverflowActionMenu :label="`版本操作：${row.version_name||row.id}`">
         <el-dropdown-item @click="openVersionReport(row.id,{tab:'trace'})">训练溯源</el-dropdown-item>
         <el-dropdown-item v-if="row.has_evaluation" @click="openVersionReport(row.id,true)">独立评测</el-dropdown-item>
         <el-dropdown-item v-if="row.job_id" @click="router.push({name:'training-tasks',params:{projectId},query:{query:row.job_id}})">训练任务</el-dropdown-item>
         <el-dropdown-item v-if="canOpenExternalPublish(versions?.algorithm||selectedAlgorithm||{id:selected,name:''})" @click="openExternalPublish(row.id)">外部发布</el-dropdown-item>
         <el-dropdown-item @click="openVersionReport(row.id,{tab:'iteration'})">困难样本与继续训练</el-dropdown-item>
         <el-dropdown-item v-if="row.has_model"><a tabindex="-1" :href="versionDownload(selected,row.id)" target="_blank" rel="noopener">下载模型</a></el-dropdown-item>
         <template v-if="versions&&canRetireVersion(versions.algorithm)&&versions.algorithm.current_version_id!==row.id">
          <el-dropdown-item v-if="versions.algorithm.rollback_target_version_id===row.id" divided :disabled="unconfirmed||saving||cleanupBusy||reads.busy.versions||!!lifecyclePending||lifecycleStorageProblem" @click="openVersionLifecycle('rollback',row)">回退本地版本</el-dropdown-item>
          <el-dropdown-item divided :disabled="unconfirmed||saving||cleanupBusy||reads.busy.versions||!!lifecyclePending||lifecycleStorageProblem" @click="openVersionLifecycle('version-delete',row)">删除版本</el-dropdown-item>
         </template>
         <el-dropdown-item v-else-if="versions&&!canRetireVersion(versions.algorithm)&&versions.algorithm.current_version_id!==row.id" divided
          @click="openRetirement({algorithmId:selected,algorithmName:versions.algorithm.name,currentVersionId:versions.algorithm.current_version_id||undefined,versionId:row.id})">退役预检</el-dropdown-item>
       </OverflowActionMenu>
      </div>
     </template></el-table-column>
    </el-table>
    <el-pagination v-if="versions&&versions.total>20" :current-page="versionPage" :page-size="20" :total="versions.total" layout="prev, pager, next" @current-change="changeVersionPage"/>
   </section>
   <template #footer><el-button @click="closeAlgorithmDetail">关闭</el-button></template>
  </el-dialog>
 <el-dialog v-model="editing" class="algorithm-editor" append-to-body align-center
  :title="editingId?(readOnlyAlgorithm?'算法基本信息':'编辑算法'):'新增算法'"
  width="min(620px,calc(100vw - 48px))"
  :close-on-click-modal="!saving" :show-close="!saving" :close-on-press-escape="!saving" @open="focusEditorOnOpen" @opened="focusEditorOnOpened" @closed="scheduleModalLockRelease">
  <el-alert v-if="writeError||reads.errors.basic" :title="writeError||reads.errors.basic" type="error" :closable="false"/>
  <el-skeleton v-if="reads.busy.basic" :rows="5"/>
  <form v-else-if="!reads.errors.basic" id="algorithm-editor-form" class="algorithm-form" @submit.prevent="save">
   <label><span>算法名称 <span v-if="!readOnlyAlgorithm" class="required-marker" aria-hidden="true">*</span></span><el-input v-model="form.name" aria-label="算法名称" :required="!readOnlyAlgorithm" maxlength="160" :disabled="saving||readOnlyAlgorithm"/></label>
   <div class="algorithm-form-columns">
    <label>行业 / 分类<el-input v-model="form.industry" aria-label="行业分类" maxlength="160" :disabled="saving||readOnlyAlgorithm"/></label>
    <label>算法类型<el-input v-model="form.algorithm_type" aria-label="算法类型标识" maxlength="160" :disabled="saving||readOnlyAlgorithm"/></label>
   </div>
   <label>备注<el-input v-model="form.remark" aria-label="算法备注" type="textarea" :rows="4" maxlength="4000" :disabled="saving||readOnlyAlgorithm"/></label>
   <details v-if="basic" class="algorithm-metadata"><summary>{{readOnlyAlgorithm?'外部同步详情':'技术详情'}}</summary>
    <ReadOnlyFacts v-if="basic" :fields="[['算法 ID',basic.id],['来源',basic.source_type],['当前版本 ID',basic.current_version_id],['创建时间',basic.created_at],['更新时间',basic.updated_at]]"/><ReadOnlyFacts v-if="basic?.source_type?.toUpperCase()==='EXTERNAL'" :fields="[['提供方',basic.provider_type],['外部产品 ID',basic.external_product_id],['产品编码',basic.external_product_code],['品目 ID',basic.external_category_id],['默认分析 ID',basic.external_analysis_id],['启用状态',basic.external_active==null?null:!!basic.external_active],['同步时间',basic.external_last_synced_at],['主数据摘要',basic.external_master_data_digest]]"/>
   </details>
  </form>
  <template #footer>
   <el-button :disabled="saving" @click="editing=false">{{readOnlyAlgorithm?'关闭':'取消'}}</el-button>
   <el-button v-if="!readOnlyAlgorithm" native-type="submit" form="algorithm-editor-form" type="primary" :loading="saving" :disabled="unconfirmed||reads.busy.basic||!!reads.errors.basic">保存并核验</el-button>
  </template>
 </el-dialog>
 <el-dialog :model-value="activeLayer==='version'" title="模型版本详情" width="min(880px,calc(100vw - 48px))" align-center append-to-body
  class="version-detail-dialog" :show-close="!saving&&!versionWorkspaceBusy" :close-on-click-modal="!saving&&!versionWorkspaceBusy" :close-on-press-escape="!saving&&!versionWorkspaceBusy" :before-close="finishCloseVersion">
  <el-skeleton v-if="reads.busy.detail" :rows="8"/>
  <el-alert v-else-if="reads.errors.detail" :title="reads.errors.detail" type="error"/>
  <template v-else-if="detail">
<ModelVersionDetails :detail="detail" dialog-host :version-names="{...versionNames,...lineageNames}" :project-id="projectId" :actor-key="workspace.actorKey" :back="route.fullPath" @workspace-guard="versionWorkspaceBusy=$event"
    @open-training-report="openVersionReport(detail.version.id)" @open-evaluation="openVersionReport(detail.version.id,true)"
    @open-conversion-create="openCreateConversion(detail.version.id,selectedAlgorithm?.name,detail.version.version_name)"
    @open-conversions="openConversions(detail.version.id)" @open-delivery="openDelivery(detail.version.id)"/>
   <form class="algorithm-form version-remark-form" @submit.prevent="saveVersionRemark">
    <label>版本备注<el-input v-model="versionRemark" aria-label="版本备注" type="textarea" :readonly="!canEditVersion" :disabled="saving"/></label>
    <el-alert v-if="versionSaveError" :title="versionSaveError" type="error" :closable="false"/>
    <el-button v-if="canEditVersion" native-type="submit" type="primary" :loading="saving" :disabled="unconfirmed||versionRemark===(detail.version.remark||'')">保存版本备注并核验</el-button>
   </form>
  </template>
  <template #footer>
   <el-button :disabled="saving||versionWorkspaceBusy" @click="closeDetail">关闭</el-button>
  </template>
 </el-dialog>
 <el-dialog :model-value="activeLayer==='conversions'" title="转换记录" width="min(1120px,calc(100vw - 48px))" align-center append-to-body
  class="conversion-history-dialog" :close-on-click-modal="false" :close-on-press-escape="!inlineConversionOpen" :before-close="finishCloseConversions">
  <ConversionHistoryView v-if="effectiveConversionsVersion&&selected" :key="selected+':'+effectiveConversionsVersion" :project-id="projectId"
   :algorithm-id="selected" :version-id="effectiveConversionsVersion" embedded-in-library/>
  <template #footer><el-button @click="closeConversions">关闭</el-button></template>
 </el-dialog>
 <el-dialog :model-value="activeLayer==='delivery'" title="模型交付" width="min(1120px,calc(100vw - 48px))" align-center append-to-body
  class="model-delivery-dialog" :close-on-click-modal="false" :before-close="finishCloseDelivery">
 <ModelDeliveryView v-if="deliveryVersion&&selected" :key="selected+':'+deliveryVersion" :project-id="projectId"
   :algorithm-id="selected" :version-id="deliveryVersion" :can-rollback="!!deliveryRollback" dialog-mode
   @rollback="openDeliveryRollback" @close="closeDelivery"/>
 </el-dialog>
 <el-dialog :model-value="activeLayer==='external-publish'" title="外部发布" width="min(1240px,calc(100vw - 48px))" align-center append-to-body
  class="external-publish-dialog" :close-on-click-modal="false" :before-close="finishCloseExternalPublish">
  <ExternalPublishView v-if="externalPublishVersion&&selected" :key="selected+':'+externalPublishVersion" :project-id="projectId"
   :fixed-version-id="externalPublishVersion" embedded/>
  <template #footer><el-button @click="closeExternalPublish">关闭</el-button></template>
 </el-dialog>
 <el-dialog :model-value="activeLayer==='report'" title="训练报告与评测" width="min(1240px,calc(100vw - 48px))"
  align-center append-to-body class="training-report-dialog" :close-on-click-modal="false" :before-close="finishCloseReport">
  <VersionReportView v-if="reportVersion&&selected" :key="selected+':'+reportVersion+':'+(reportEvaluation?'evaluation':'overview')"
   embedded dialog-host :algorithm-id="selected" :version-id="reportVersion"
   @open-version="openVersionFromReport" @open-conversions="openConversionsFromReport" @open-delivery="openDeliveryFromReport"
   @view-task="viewReportReceipt" @change-job="switchReportJob"/>
  <template #footer><el-button @click="closeVersionReport">关闭</el-button></template>
 </el-dialog>
 <AlgorithmLifecycleDialog v-if="lifecycleTarget" :project-id="projectId" :target="lifecycleTarget"
  :recovering="!!lifecyclePending" :save-intent="saveLifecycle" @close="lifecycleTarget=null" @completed="lifecycleCompleted"/>
 <AlgorithmCatalogOperations v-if="catalogOperations" :key="catalogOperations.id+catalogOperations.mode" :project-id="projectId"
  :algorithm-id="catalogOperations.id" :algorithm-name="catalogOperations.name" :mode="catalogOperations.mode" @close="catalogOperations=undefined"/>
 <AlgorithmRetirementDiagnostics v-if="retirement" :key="retirement.algorithmId+':'+(retirement.versionId||'')"
  :project-id="projectId" v-bind="retirement" @close="closeRetirement"/>
<AlgorithmReport v-if="reportTarget" :key="reportTarget" :project-id="projectId" :algorithm-id="reportTarget"
:back="route.fullPath" dialog-host @open-version-report="openReportFromAlgorithmReport" @close="reportTarget=undefined"/>
 <ConversionCreate v-if="conversionEntry" :key="conversionEntry.algorithm+':'+conversionEntry.version"
  :project-id="projectId" :source-algorithm="conversionEntry.algorithm" :source-version="conversionEntry.version"
  embedded :visible="conversionOpen" @close="closeConversion"/>
 <ChanglianSyncDialog v-model="syncDialog" :project-id="projectId" :actor-key="workspace.actorKey" @synced="synced"/>
</section></template>

<style scoped>
.algorithm-library { padding-block-end:var(--ui-space-6); }
.algorithm-library-heading{display:flex;align-items:center;justify-content:space-between;gap:var(--ui-space-4);margin-block-end:var(--ui-space-4);flex-wrap:wrap}
.algorithm-library-title{min-width:0}
.algorithm-library-title h1{margin:0;font-size:var(--ui-font-heading);line-height:1.3;font-weight:var(--ui-weight-heading)}
.algorithm-toolbar { display:flex;flex:none;flex-wrap:wrap;justify-content:flex-end;gap:var(--ui-space-2); }
.algorithm-toolbar .el-button + .el-button { margin: 0; }
.sync-spinning .el-icon { animation:algorithm-sync-spin 1.4s linear infinite; }
@keyframes algorithm-sync-spin { to { transform:rotate(360deg); } }
.algorithm-filter-actions { display:flex; gap:var(--ui-space-2); }
.algorithm-filter-actions .el-button + .el-button { margin: 0; }
.algorithm-filter-actions .el-button:first-child { min-inline-size:72px; }
.algorithm-filters {
  display:grid;gap:var(--ui-space-2);padding:var(--ui-space-3) var(--ui-space-4);
  margin-block-end:var(--ui-space-3);
}
.algorithm-filters :deep(.el-input__wrapper), .algorithm-filters :deep(.el-select__wrapper) { background:var(--ui-field-bg); }
.algorithm-filters :deep(.el-input__wrapper.is-focus), .algorithm-filters :deep(.el-select__wrapper.is-focused) { background:var(--ui-surface); }
.algorithm-query-row { display:grid;grid-template-columns:minmax(180px,1.6fr) minmax(160px,1fr) auto auto;gap:var(--ui-space-2);align-items:center; }
.algorithm-trainable-toggle{min-inline-size:116px;justify-content:center}
.algorithm-trainable-toggle[aria-pressed=true] {
  --action-ink:#fff;--action-bg:var(--ui-primary);--action-border:var(--ui-primary);
  --action-hover:var(--ui-action-primary-hover);--action-hover-ink:#fff;
  --action-active:var(--ui-action-primary-active);
  font-weight:600;
}
.algorithm-trainable-toggle[aria-pressed=false] :deep(.el-icon){position:relative;opacity:1}
.algorithm-trainable-toggle[aria-pressed=false] :deep(.el-icon svg){visibility:hidden}
.algorithm-trainable-toggle[aria-pressed=false] :deep(.el-icon)::after{
  content:"";position:absolute;inset:1px;box-sizing:border-box;border:1.5px solid currentColor;border-radius:50%;
}
.algorithm-filter-list { display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:var(--ui-space-2);align-items:center; }
.algorithm-query-row>.el-input,.algorithm-filter-list :is(.el-select,.el-cascader),.algorithm-filter-list :deep(.el-cascader .el-input){width:100%;min-inline-size:0;}
.algorithm-results-bar,.algorithm-result-tools{display:flex;align-items:center;gap:var(--ui-space-2);flex-wrap:wrap;}
.algorithm-results-bar{justify-content:space-between;margin-block-end:var(--ui-space-2);}
.algorithm-result-tools .el-select{inline-size:128px;}
.algorithm-result-tools .el-button+.el-button{margin:0;}
.algorithm-result-count{color:var(--ui-text-secondary);font-size:var(--ui-font-secondary);}
.algorithm-result-count strong{color:var(--ui-text);font-variant-numeric:tabular-nums;}
.algorithm-filter-meta{display:flex;align-items:center;flex-wrap:wrap;gap:var(--ui-space-1) var(--ui-space-2);}
.algorithm-cards { display:grid;grid-template-columns:minmax(0,1fr);gap:var(--ui-space-3); }
.algorithm-card { min-inline-size:0; cursor:pointer; }
.algorithm-metric-note { color:var(--workspace-muted); }

.algorithm-card-overview {
  display: grid;
  grid-template-columns:minmax(0,3fr) minmax(0,7fr) minmax(150px,2fr);
  align-items:start;
  gap:clamp(16px,2.2vw,30px);
  min-block-size:104px;
  padding:var(--ui-space-4);
}
.algorithm-identity { min-width: 0; display: flex; align-items: start; gap: 10px; }
.algorithm-copy { min-width: 0; }
.algorithm-mark { display:grid;place-items:center;flex:0 0 40px;height:40px;border-radius:var(--ui-radius-control);background:var(--ui-primary-soft);color:var(--ui-primary-strong);font-size:var(--ui-font-card);font-weight:600; }
.algorithm-mark-external{background:var(--ui-surface-muted);}
.algorithm-card-remark { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.algorithm-update { color:var(--ui-text-meta);font-size:var(--ui-font-small);font-variant-numeric:tabular-nums; }
.algorithm-form-columns { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: var(--ui-space-3); }
.required-marker { color: var(--ui-danger); }
.version-related { display:flex;align-items:center;flex-wrap:wrap;gap:8px;margin-top: 14px; border: 1px solid var(--ui-border); border-radius: var(--ui-radius-panel); padding: var(--ui-space-3); }
.version-related h3 { margin: 0 0 6px; font-size: 14px; }
.version-related .el-button { margin: 0; }
.algorithm-card h2 { margin:0 0 5px;overflow-wrap:anywhere;font-size:var(--ui-font-card);font-weight:600;line-height:1.35; }
.algorithm-title-link {color:var(--ui-text);text-decoration:none;}
.algorithm-title-link:hover {color:var(--ui-primary-strong);text-decoration:none;}
.algorithm-management-link,.algorithm-back {align-self:center;color:var(--ui-text-secondary);font-size:var(--ui-font-secondary);text-decoration:underline;text-underline-offset:.18em;}
.algorithm-management-link {margin-inline-end:var(--ui-space-2);}
.algorithm-detail {margin-block-start:0;padding:0;display:grid;gap:var(--ui-space-3);}
.algorithm-detail-hero {display:flex;align-items:flex-start;justify-content:space-between;gap:var(--ui-space-4);padding:14px 16px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-panel);background:var(--ui-surface);flex-wrap:wrap;}
.algorithm-detail-identity {display:grid;gap:8px;min-width:0;flex:1 1 420px;}
.algorithm-detail-name-row {display:flex;align-items:center;flex-wrap:wrap;gap:8px;min-width:0;}
.algorithm-kicker,.algorithm-section-kicker {color:var(--ui-primary-strong);font-size:11px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;}
.algorithm-detail-name {min-width:0;color:var(--ui-text);font-size:17px;font-weight:var(--ui-weight-heading);line-height:1.35;overflow-wrap:anywhere;}
.algorithm-detail-id {color:var(--ui-text-secondary);font-family:var(--ui-font-code);font-size:11px;overflow-wrap:anywhere;}
.algorithm-detail-heading {display:flex;align-items:center;justify-content:space-between;gap:var(--ui-space-3);margin-block:0 var(--ui-space-3);flex-wrap:wrap;}
.algorithm-detail-summary {display:flex;align-items:center;flex-wrap:wrap;gap:4px 8px;margin:0;min-width:0;color:var(--ui-text-secondary);font-size:13px;line-height:1.5;overflow-wrap:anywhere;}
.algorithm-detail .algorithm-toolbar {flex-shrink:1;}
.algorithm-detail .algorithm-metadata {margin-block:0;}
.algorithm-versions-head {display:flex;align-items:flex-end;justify-content:space-between;gap:12px;border-top:1px solid var(--ui-border-soft);padding-top:14px;flex-wrap:wrap;}
.algorithm-versions-head>div:first-child {display:grid;gap:2px;min-width:0;}
.algorithm-versions-head h3 {margin:0;color:var(--ui-text);font-size:var(--ui-font-card);font-weight:var(--ui-weight-card);}
.algorithm-versions-meta {margin:0;color:var(--ui-text-secondary);font-size:var(--ui-font-small);line-height:1.45;overflow-wrap:anywhere;}
.algorithm-versions-tools {display:flex;align-items:center;flex-wrap:wrap;gap:8px;}
.algorithm-versions-tools .el-button {margin:0;}
.algorithm-versions-table {border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-control);overflow:hidden;}
.algorithm-identity-meta{display:flex;flex-wrap:wrap;gap:2px 7px;color:var(--ui-text-meta);font-size:var(--ui-font-small);}
.algorithm-identity-meta span+span::before{display:inline-block;content:"";inline-size:3px;block-size:3px;border-radius:50%;background:currentColor;margin-inline-end:7px;vertical-align:middle;}
.algorithm-meta, .algorithm-blocked { margin:6px 0 0;font-size:var(--ui-font-secondary);color:var(--ui-text-secondary); }
.algorithm-remark, .algorithm-blocked { white-space:pre-wrap;overflow-wrap:anywhere; }
.algorithm-blocked { grid-column:1/-1;margin:0;color:var(--ui-status-warning);line-height:1.5; }
.algorithm-summary { min-width:0; }
.algorithm-card .algorithm-metrics { display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px 12px;margin:0; }
.algorithm-card .algorithm-metrics > div { display:grid;align-content:start;gap:4px;min-width:0; }
.algorithm-metrics dt { color:var(--ui-text-meta);font-size:var(--ui-font-small); }
.algorithm-metrics dd { margin:0;font-size:var(--ui-font-secondary);font-weight:600;font-variant-numeric:tabular-nums;overflow-wrap:anywhere;line-height:1.25; }
.algorithm-metrics dd.algorithm-metric-value { font-size:var(--ui-font-metric); }
.algorithm-metrics .algorithm-metric-value > span,.algorithm-metrics dd.algorithm-metric-missing {
  color:var(--ui-text-meta);font-size:var(--ui-font-small);font-weight:400;
}
.algorithm-version-actions > a { color: var(--ui-primary-strong); font-weight: 550; }
.algorithm-detail > header { color: var(--workspace-ink); margin:0; }
.algorithm-detail > header h3 { margin:0;font-size:var(--ui-font-card);font-weight:var(--ui-weight-card); }
.algorithm-detail :deep(.el-table) { border: 1px solid var(--workspace-line); border-radius: var(--ui-radius-control); }

.algorithm-card footer {
  display:grid;align-content:center;gap:var(--ui-space-2);justify-content:stretch;
  margin:0;padding:0;border:0;
}
.algorithm-card-status,.algorithm-card-actions{display:flex;align-items:center;flex-wrap:wrap;justify-content:flex-end;gap:5px;}
.algorithm-card-actions{--workspace-action-height:var(--ui-action-compact-height);--workspace-action-inline:8px;}
.algorithm-card-actions .el-button{font-size:var(--ui-font-secondary);}
@media(min-width:1200px){.algorithm-card-overview{gap:20px}}
.algorithm-card-actions .workspace-action-icon{padding-inline:0;}
.algorithm-card footer .el-button { margin: 0; }
.version-panel header { flex-wrap: wrap; }
.version-panel header span { margin-inline-end: 8px; }
.algorithm-metadata { margin-block: 0 10px; color: var(--ui-text-secondary); font-size: 12px; }
.algorithm-metadata summary { cursor: pointer; width: fit-content; }
.algorithm-version-actions { display:flex;flex-wrap:wrap;align-items:center;justify-content:flex-end;gap:6px; }
.algorithm-version-actions :deep(.el-button + .el-button) { margin: 0; }
.algorithm-version-actions :deep(.el-button){min-block-size:30px;padding-inline:9px;font-size:12px;}
.version-id { margin-top:4px;font-family:var(--ui-font-code); }
.algorithm-library .pagination {justify-content:flex-end;margin-block:14px 0;}
@media (min-width:761px) and (max-width:1150px) {
  .algorithm-filter-list{grid-template-columns:repeat(2,minmax(0,1fr));}
  .algorithm-query-row{grid-template-columns:minmax(160px,1.4fr) minmax(150px,1fr) auto auto;}
  .algorithm-card-overview{grid-template-columns:minmax(155px,1fr) minmax(0,1.1fr);}
  .algorithm-card footer{grid-column:1/-1;}
}
@media (max-width:760px) {
  .algorithm-library-heading{align-items:flex-start;flex-wrap:wrap;}
  .algorithm-toolbar{justify-content:flex-start;}
  .algorithm-filter-list{grid-template-columns:repeat(2,minmax(0,1fr));}
  .algorithm-query-row{grid-template-columns:minmax(0,1fr) auto;}
  .algorithm-query-row>.el-input{grid-column:1/-1;}
  .algorithm-query-row :deep(.algorithm-category-picker){grid-column:1/-1;}
  .algorithm-query-row :deep(.category-selected-tags){display:none;}
  .algorithm-query-row .algorithm-filter-actions{justify-content:flex-end;}
  .algorithm-card-overview { grid-template-columns: minmax(0, 1fr); }
  .algorithm-card .algorithm-metrics { grid-template-columns:repeat(2,minmax(0,1fr)); }
  .algorithm-card-status,.algorithm-card-actions{justify-content:flex-start;}
}
@media (prefers-reduced-motion: reduce) { .sync-spinning .el-icon { animation:none; } }
</style>
