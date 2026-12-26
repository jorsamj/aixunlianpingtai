<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,ref} from 'vue';
import {request} from './http';
import {releaseStaleModalLockIfIdle} from './modal-lock';
const props=defineProps<{projectId:string}>();
const controller=new AbortController();
const items=ref<Record<string,unknown>[]>([]),next=ref(''),busy=ref(false),error=ref(''),notice=ref('');
const detail=ref<Record<string,unknown>|null>(null),detailId=ref(''),detailBusy=ref(false),detailError=ref('');
const pendingCreations=ref<{id:string;status:string;batchId?:string;index?:number;side?:string;algorithmId?:string;versionId?:string;modelLabel?:string}[]>([]);
const pendingCorrupt=ref(false);
let detailReturnFocus:HTMLElement|null=null,detailLockTimer:number|undefined;
const pendingKey=`scenario-pending:${props.projectId}`;
function savePending(){try{sessionStorage.setItem(pendingKey,JSON.stringify({projectId:props.projectId,rows:pendingCreations.value}));return true}catch{return false}}
function loadPending(){
  try{
    const raw=sessionStorage.getItem(pendingKey);if(raw===null)return;
    const value=JSON.parse(raw);
    if(!value||value.projectId!==props.projectId||!Array.isArray(value.rows))throw new Error('pending scope mismatch');
    const rows=value.rows as {id?:unknown;status?:unknown;batchId?:unknown;index?:unknown;side?:unknown;algorithmId?:unknown;versionId?:unknown}[];
    if(rows.some(row=>!row||typeof row.id!=='string'||!row.id.trim()||!['PENDING','CREATED','NOT_CREATED'].includes(String(row.status))||typeof row.batchId!=='string'||!row.batchId.trim()||!Number.isInteger(row.index)||!['A','B'].includes(String(row.side))||typeof row.algorithmId!=='string'||!row.algorithmId.trim()||typeof row.versionId!=='string'||!row.versionId.trim()))throw new Error('pending record fields invalid');
    pendingCreations.value=rows as typeof pendingCreations.value;
  }catch{pendingCreations.value=[];pendingCorrupt.value=true}
}
const createOpen=ref(false),algorithms=ref<Record<string,unknown>[]>([]),algorithmId=ref(''),versions=ref<Record<string,unknown>[]>([]),versionId=ref(''),modelLabel=ref(''),conf=ref(0.25),inspectImages=ref<File[]>([]),createBusy=ref(false);
const algorithmQuery=ref(''),algorithmPage=ref(1),algorithmTotal=ref(0);
const mode=ref<'single'|'batch'|'compare'>('single'),secondAlgorithmId=ref(''),secondVersions=ref<Record<string,unknown>[]>([]),secondVersionId=ref(''),secondLabel=ref(''),envs=ref<Record<string,unknown>[]>([]),envId=ref('');
const id=(row:Record<string,unknown>)=>String(row.task_id||row.id||'');
const status=(row:Record<string,unknown>)=>String(row.status||'UNKNOWN');
const statusLabels:Record<string,string>={QUEUED:'排队中',RUNNING:'执行中',SUCCEEDED:'已完成',PARTIAL_SUCCESS:'部分成功',FAILED:'失败',CANCELLED:'已取消',UNKNOWN:'未知',PENDING:'待确认'};
const statusLabel=(row:Record<string,unknown>)=>statusLabels[status(row).toUpperCase()]||status(row);
function detectionRows(value:Record<string,unknown>|null){const result=value?.result;if(!result||typeof result!=='object')return null;const rows=(result as Record<string,unknown>).detections;return Array.isArray(rows)?rows as Record<string,unknown>[]:null;}
function detections(value:Record<string,unknown>|null){return detectionRows(value)||[];}
function batchMeta(row:Record<string,unknown>){return (row.detection_batch&&typeof row.detection_batch==='object')?(row.detection_batch as Record<string,unknown>):{};}
function compareImage(entry:{detail:Record<string,unknown>|null}){const detail=entry.detail;if(!detail)return '';const input=detail.input_image_url;if(typeof input==='string'&&input)return input;return resultImages(detail)[0]||'';}
function compareOverlay(entry:{detail:Record<string,unknown>|null}){const input=entry.detail?.input_image_url;return typeof input==='string'&&!!input;}
function setCompareImage(entry:{width?:number;height?:number},event:Event){const image=event.target as HTMLImageElement;if(image.naturalWidth>0&&image.naturalHeight>0){entry.width=image.naturalWidth;entry.height=image.naturalHeight;}}
function boxStyle(det:Record<string,unknown>,entry:{width?:number;height?:number}){if(!entry.width||!entry.height)return {};const num=(value:unknown)=>typeof value==='number'?value:0;return {left:`${num(det.x1)/entry.width*100}%`,top:`${num(det.y1)/entry.height*100}%`,width:`${(num(det.x2)-num(det.x1))/entry.width*100}%`,height:`${(num(det.y2)-num(det.y1))/entry.height*100}%`};}
function batchInfo(row:Record<string,unknown>){const batch=batchMeta(row);return `${String(batch.batch_id||'未提供')}${batch.side?' · '+String(batch.side)+' 侧':''}`;}
const compareOpen=ref(false),compareBusy=ref(false),compareBatch=ref(''),compareBatchId=ref(''),compareKey=ref(''),compareError=ref(''),compareRows=ref<{side:string;task:string;status:string;detail:Record<string,unknown>|null;error:string;width?:number;height?:number}[]>([]);
const compareKeys=computed(()=>{const batchId=compareBatchId.value;return [...new Set(items.value.map(value=>{const meta=batchMeta(value);return String(meta.batch_id||'')===batchId?`${batchId}:${Number(meta.item_index??0)}`:''}).filter(Boolean))].sort((left,right)=>Number(left.split(':')[1])-Number(right.split(':')[1]))});
const comparePosition=computed(()=>compareKeys.value.indexOf(compareKey.value));
const compareAvailable=(entry:{status:string;detail:Record<string,unknown>|null})=>!!entry.detail&&['SUCCEEDED','PARTIAL_SUCCESS'].includes(String(entry.status).toUpperCase())&&detectionRows(entry.detail)!==null;
const compareCounts=computed(()=>compareRows.value.map(entry=>({side:entry.side,count:compareAvailable(entry)?(detectionRows(entry.detail)||[]).length:null,status:entry.status})));
const compareLabels=computed(()=>compareRows.value.map(entry=>({side:entry.side,labels:compareAvailable(entry)?[...new Set((detectionRows(entry.detail)||[]).map(det=>String(det.label||'')).filter(Boolean))]:null})));
const compareLabelDiff=computed(()=>{if(compareLabels.value.length!==2)return '';const [left,right]=compareLabels.value;const leftLabels=left.labels,rightLabels=right.labels;if(!leftLabels||!rightLabels)return '';const onlyLeft=leftLabels.filter(label=>!rightLabels.includes(label));const onlyRight=rightLabels.filter(label=>!leftLabels.includes(label));return [...(onlyLeft.length?[`${left.side} 独有 ${onlyLeft.join('、')}`]:[]),...(onlyRight.length?[`${right.side} 独有 ${onlyRight.join('、')}`]:[])].join(' · ')||'无类别差异'});
let compareEpoch=0,listEpoch=0,algorithmEpoch=0,envEpoch=0;
async function load(cursor=''){
  if(busy.value)return;busy.value=true;error.value='';const epoch=++listEpoch;
  try{const value=await request<{ok:boolean;project_id:string;items:Record<string,unknown>[];next_cursor?:string}>(`/api/v61/projects/${encodeURIComponent(props.projectId)}/deployment-tests?limit=50${cursor?`&cursor=${encodeURIComponent(cursor)}`:''}`,{signal:controller.signal});if(epoch!==listEpoch)return;if(!value.ok||value.project_id!==props.projectId)throw new Error('场景实测响应身份不一致');items.value=value.items||[];next.value=value.next_cursor||'';}
  catch(e){if(epoch===listEpoch&&!controller.signal.aborted)error.value=e instanceof Error?e.message:'读取失败'}
  finally{if(epoch===listEpoch)busy.value=false}
}
async function loadEnvs(){const epoch=++envEpoch;try{const value=await request<{items?:Record<string,unknown>[]}>(`/api/v16/inference_envs`,{signal:controller.signal});if(epoch!==envEpoch)return;envs.value=value.items||[];const ready=envs.value.find(row=>row.status==='ready');envId.value=String(ready?.id||'');}catch(e){if(epoch===envEpoch&&!controller.signal.aborted)error.value=`读取推理环境失败：${e instanceof Error?e.message:'未知错误'}`}}
async function loadAlgorithms(){
  const epoch=++algorithmEpoch,page=algorithmPage.value,query=algorithmQuery.value;
  try{const value=await request<{items?:Record<string,unknown>[];total?:number}>(`/api/v12/projects/${encodeURIComponent(props.projectId)}/algorithms?summary_only=true&asset_view=true&page=${page}&page_size=20&query=${encodeURIComponent(query)}`,{signal:controller.signal});if(epoch!==algorithmEpoch||page!==algorithmPage.value||query!==algorithmQuery.value)return;algorithms.value=value.items||[];algorithmTotal.value=Number(value.total||0);}
  catch(e){if(epoch===algorithmEpoch&&!controller.signal.aborted)error.value=`读取算法失败：${e instanceof Error?e.message:'未知错误'}`}
}
function searchAlgorithms(){algorithmPage.value=1;algorithmId.value='';versions.value=[];versionId.value='';void loadAlgorithms()}
let versionEpoch=0,secondVersionEpoch=0;
async function loadVersions(value?:unknown){
  if(value!==undefined)algorithmId.value=String(value||'');
  const epoch=++versionEpoch;const requested=algorithmId.value;
  versions.value=[];versionId.value='';
  if(!algorithmId.value)return;
  try{const response=await request<{items?:Record<string,unknown>[]}>(`/api/v12/projects/${encodeURIComponent(props.projectId)}/algorithms/${encodeURIComponent(requested)}?asset_view=true&page=1&page_size=100`,{signal:controller.signal});if(epoch!==versionEpoch||algorithmId.value!==requested)return;versions.value=(response.items||[]).filter(row=>String(row.training_status||'').toLowerCase()==='done'||row.artifact_verified===true);
    const current=versions.value.find(row=>String(row.id)===String((algorithms.value.find(a=>String(a.id)===algorithmId.value)||{}).current_version_id));
    versionId.value=String((current||versions.value[0]||{}).id||'');
    modelLabel.value=String((current||versions.value[0]||{}).version_name||'场景实测');
  }catch(e){if(epoch===versionEpoch&&!controller.signal.aborted)error.value=`读取模型版本失败：${e instanceof Error?e.message:'未知错误'}`}
}
async function act(row:Record<string,unknown>,kind:'retry'|'cancel'|'feedback-evidence'){
  const task=id(row);if(!task||busy.value)return;busy.value=true;notice.value='';error.value='';
  const root=kind==='feedback-evidence'?`/api/v64/projects/${encodeURIComponent(props.projectId)}/deployment-tests/${encodeURIComponent(task)}/feedback-evidence`:`/api/v61/projects/${encodeURIComponent(props.projectId)}/deployment-tests/${encodeURIComponent(task)}/${kind}`;
  try{const value=await request<Record<string,unknown>>(root,{method:'POST',signal:controller.signal});notice.value=kind==='retry'?`已提交重试：${task}`:kind==='cancel'?`已请求取消：${task}`:`已生成抽检反馈证据：${String(value.prediction_id||'已受理')}`;busy.value=false;await load();}
  catch(e){if(!controller.signal.aborted)error.value=e instanceof Error?e.message:'操作失败'}
  finally{busy.value=false}
}
async function loadSecondVersions(value?:unknown){
  if(value!==undefined)secondAlgorithmId.value=String(value||'');
  const epoch=++secondVersionEpoch;const requested=secondAlgorithmId.value;
  secondVersions.value=[];secondVersionId.value='';
  if(!secondAlgorithmId.value)return;
  try{const response=await request<{items?:Record<string,unknown>[]}>(`/api/v12/projects/${encodeURIComponent(props.projectId)}/algorithms/${encodeURIComponent(requested)}?asset_view=true&page=1&page_size=100`,{signal:controller.signal});if(epoch!==secondVersionEpoch||secondAlgorithmId.value!==requested)return;secondVersions.value=(response.items||[]).filter(row=>String(row.training_status||'').toLowerCase()==='done'||row.artifact_verified===true);
    const current=secondVersions.value.find(row=>String(row.id)===String((algorithms.value.find(a=>String(a.id)===secondAlgorithmId.value)||{}).current_version_id));
    secondVersionId.value=String((current||secondVersions.value[0]||{}).id||'');secondLabel.value=String((current||secondVersions.value[0]||{}).version_name||'对比模型');
  }catch(e){if(epoch===secondVersionEpoch&&!controller.signal.aborted)error.value=`读取对比模型失败：${e instanceof Error?e.message:'未知错误'}`}
}
async function clearPending(){
  if(pendingCreations.value.some(row=>row.status==='PENDING')){error.value='仍有未核验(UNKNOWN/PENDING)身份，不能清除为已处理';return}
  const wasCorrupt=pendingCorrupt.value;
  if(wasCorrupt&&!window.confirm('本地待核验记录已损坏。清除它不代表原创建已核验或未创建；是否仅清除本地损坏记录？'))return;
  try{sessionStorage.removeItem(pendingKey)}catch{error.value='无法清除持久化的待核验记录；内存状态保持锁定，请修复存储后重试';return}
  pendingCreations.value=[];pendingCorrupt.value=false;
  error.value=wasCorrupt?'已清除损坏的本地记录；这不证明原创建已核验。':'已清除已确认未创建的记录；未自动重放任何创建。';
}
function chooseInspectImages(event:Event){const input=event.target as HTMLInputElement;inspectImages.value=Array.from(input.files||[]);}
async function createTest(){
  const files=inspectImages.value;
  if(createBusy.value||pendingCorrupt.value||!files.length||!algorithmId.value||!versionId.value)return;
  if(mode.value==='compare'&&(!secondAlgorithmId.value||!secondVersionId.value)){error.value='对比模式需要选择第二个算法和模型版本';return;}
  if(pendingCreations.value.length){error.value='存在原批次待核验/未处理身份，请先核验并明确处理后再创建新批次';return;}
  createBusy.value=true;error.value='';notice.value='';
  const batchId=crypto.randomUUID();
  const models=mode.value==='compare'?[{algorithmId:algorithmId.value,versionId:versionId.value,label:modelLabel.value||'A',side:'A'},{algorithmId:secondAlgorithmId.value,versionId:secondVersionId.value,label:secondLabel.value||'B',side:'B'}]:[{algorithmId:algorithmId.value,versionId:versionId.value,label:modelLabel.value||'场景实测',side:'A'}];
  let created=0,firstCreation='';
  const plans=[] as {id:string;batchId:string;index:number;side:string;algorithmId:string;versionId:string;modelLabel:string}[];
  for(let index=0;index<files.length;index++)for(const model of models)plans.push({id:crypto.randomUUID(),batchId,index,side:model.side,algorithmId:model.algorithmId,versionId:model.versionId,modelLabel:model.label});
  pendingCreations.value=plans.map(plan=>({...plan,status:'PENDING'}));
  if(!savePending()){createBusy.value=false;error.value='无法安全保存待核验创建身份，已停止提交';return;}
  try{
    let planIndex=0;
    for(let index=0;index<files.length;index++){
      for(const model of models){
        const plan=plans[planIndex++],creationId=plan.id;if(!firstCreation)firstCreation=creationId;
        const body=new FormData();body.append('creation_id',creationId);body.append('file',files[index]);
        body.append('model_scope','scenario');body.append('model_source','algorithm_version');
        body.append('algorithm_id',model.algorithmId);body.append('version_id',model.versionId);
        body.append('model_name',model.label);body.append('model_label',model.label);body.append('inference_framework','ultralytics');body.append('inference_env_id',envId.value);body.append('conf',String(conf.value));
        body.append('detection_batch_id',batchId);body.append('detection_item_index',String(index));body.append('detection_item_total',String(files.length));body.append('detection_side',model.side);body.append('detection_sides',mode.value==='compare'?'A,B':model.side);
        body.append('original_filename',files[index].name);
        const value=await request<Record<string,unknown>>(`/api/v61/projects/${encodeURIComponent(props.projectId)}/deployment-tests`,{method:'POST',body,signal:controller.signal});
        if(!value.task_id&&!value.id)throw new Error('检测创建未返回任务身份');created++;
      }
    }
    notice.value=`已受理 ${created} 个场景检测任务（批次 ${batchId}）。`;createOpen.value=false;inspectImages.value=[];pendingCreations.value=[];savePending();await load();
  }catch(e){if(!controller.signal.aborted){const cause=e instanceof Error?e.message:'创建场景检测失败';pendingCreations.value=plans.map((plan,index)=>({...plan,status:index<created?'CREATED':'PENDING'}));savePending();if(created){notice.value=`已受理 ${created} 个任务，后续失败：${cause}；已保留全部原创建身份。`;await load();}else{try{const creation=await request<Record<string,unknown>>(`/api/v61/projects/${encodeURIComponent(props.projectId)}/deployment-test-creations/${encodeURIComponent(firstCreation)}`,{signal:controller.signal});notice.value=`创建结果未知，已保留 ${plans.length} 个原创建身份；已读取首个创建：${JSON.stringify(creation)}`;}catch{error.value=cause}}}}
  finally{createBusy.value=false}
}
async function recoverCreation(){
  if(!pendingCreations.value.length||createBusy.value)return;
  createBusy.value=true;error.value='';let created=0,notCreated=0,unknown=0;
  try{
    const remaining=[] as typeof pendingCreations.value;
    for(const row of pendingCreations.value){
      if(row.status==='CREATED'){created++;continue}
      try{
        const state=await request<Record<string,unknown>>(`/api/v61/projects/${encodeURIComponent(props.projectId)}/deployment-test-creations/${encodeURIComponent(row.id)}`,{signal:controller.signal});
        const kind=String(state.creation_state||'');
        if(kind==='CREATED'){
          const taskId=String(state.task_id||(state.task as Record<string,unknown>|undefined)?.task_id||'');
          if(!taskId)throw new Error('CREATED 响应缺少任务身份');
          created++;
        }else if(kind==='NOT_CREATED'&&state.staged_input_available===true){
          const recovered=await request<Record<string,unknown>>(`/api/v61/projects/${encodeURIComponent(props.projectId)}/deployment-test-creations/${encodeURIComponent(row.id)}/recover`,{method:'POST',signal:controller.signal});
          if(!recovered.task_id&&!recovered.id)throw new Error('恢复响应缺少任务身份');
          created++;
        }else if(kind==='NOT_CREATED'){
          notCreated++;remaining.push({...row,status:'NOT_CREATED'});
        }else{
          unknown++;remaining.push({...row,status:'PENDING'});
        }
      }catch(e){if(controller.signal.aborted)return;unknown++;remaining.push({...row,status:'PENDING'});error.value=`${row.id} 核验失败：${e instanceof Error?e.message:'未知错误'}`}
    }
    pendingCreations.value=remaining;
    if(!savePending()){error.value='待核验身份保存失败，已保留内存状态；请勿刷新';return}
    notice.value=`原创建核验：已创建/已恢复 ${created}，确认未创建 ${notCreated}，仍未知 ${unknown}。`;
    if(!remaining.some(row=>row.status==='PENDING'))await load();
  }finally{createBusy.value=false}
}
let detailEpoch=0;
async function openCompare(row:Record<string,unknown>){
  const batch=batchMeta(row),batchId=String(batch.batch_id||'');
  if(!batchId){compareError.value='该任务没有批次身份，不能进行 A/B 对比';compareOpen.value=true;return}
  await openCompareByKey(batchId,Number(batch.item_index??0));
}
async function openCompareByKey(batchId:string,index:number){
  const epoch=++compareEpoch;
  compareBatchId.value=batchId;
  compareKey.value=`${batchId}:${index}`;
  let group=items.value.filter(value=>{const meta=batchMeta(value);return String(meta.batch_id||'')===batchId&&Number(meta.item_index??0)===index;});
  if(new Set(group.map(value=>String(batchMeta(value).side||''))).size<2){
    try{const page=await request<{ok:boolean;project_id:string;items:Record<string,unknown>[]}>(`/api/v61/projects/${encodeURIComponent(props.projectId)}/deployment-tests?limit=100`,{signal:controller.signal});if(epoch!==compareEpoch)return;if(!page.ok||page.project_id!==props.projectId)throw new Error('场景批次查询身份不一致');const extra=page.items.filter(value=>{const meta=batchMeta(value);return String(meta.batch_id||'')===batchId&&Number(meta.item_index??0)===index});const known=new Set(group.map(id));group=[...group,...extra.filter(value=>!known.has(id(value)))];}catch(e){if(epoch===compareEpoch)compareError.value=e instanceof Error?e.message:'跨页查询对侧任务失败'}
  }
  compareBatch.value=`${batchId} · 第 ${index+1} 张`;compareError.value='';compareOpen.value=true;compareBusy.value=true;
  compareRows.value=group.map(value=>({side:String(batchMeta(value).side||'未提供'),task:id(value),status:status(value),detail:null,error:''}));
  try{
    for(const entry of compareRows.value){
      try{const value=await request<Record<string,unknown>>(`/api/v61/projects/${encodeURIComponent(props.projectId)}/deployment-tests/${encodeURIComponent(entry.task)}`,{signal:controller.signal});if(epoch!==compareEpoch)return;if(String(value.task_id||value.id||'')!==entry.task)throw new Error('任务身份不一致');entry.detail=value;entry.status=String(value.status||entry.status);const side=String(batchMeta(value).side||'');if(side)entry.side=side;}
      catch(e){if(epoch===compareEpoch)entry.error=e instanceof Error?e.message:'读取失败'}
    }
    if(epoch===compareEpoch&&new Set(compareRows.value.map(value=>value.side)).size<2)compareError.value='当前批次仅找到单侧任务；另一侧可能未提交、未完成或不在当前页。';
  }finally{if(epoch===compareEpoch)compareBusy.value=false}
}
async function retryCompare(entry:{task:string;status:string}){
  compareOpen.value=false;
  await act({task_id:entry.task},'retry');
}
function shiftCompare(delta:number){
  const target=compareKeys.value[comparePosition.value+delta];
  if(!target)return;
  const [batchId,index]=target.split(':');
  void openCompareByKey(batchId,Number(index));
}
async function openDetail(row:Record<string,unknown>,event?:MouseEvent){
  if(event?.currentTarget instanceof HTMLElement)detailReturnFocus=event.currentTarget;
  const task=id(row);if(!task)return;const epoch=++detailEpoch;detailId.value=task;detail.value=null;detailError.value='';detailBusy.value=true;
  try{const value=await request<Record<string,unknown>>(`/api/v61/projects/${encodeURIComponent(props.projectId)}/deployment-tests/${encodeURIComponent(task)}`,{signal:controller.signal});if(epoch!==detailEpoch||detailId.value!==task)return;if(String(value.task_id||value.id||'')!==task)throw new Error('场景任务详情身份不一致');detail.value=value;}
  catch(e){if(!controller.signal.aborted&&epoch===detailEpoch)detailError.value=e instanceof Error?e.message:'读取详情失败'}
  finally{if(epoch===detailEpoch)detailBusy.value=false}
}
function retryDetail(){if(!detailId.value||detailBusy.value)return;void openDetail({task_id:detailId.value})}
function closeDetail(){
  detailEpoch++;detail.value=null;detailId.value='';detailError.value='';
  const target=detailReturnFocus;detailReturnFocus=null;
  if(target?.isConnected)void nextTick(()=>{if(!detailId.value)target.focus({preventScroll:true})});
}
function detailClosed(){
 if(detailId.value)return;
 // Wait past Element Plus's own 200ms lockscreen cleanup before checking the
 // final-close residue; a reopen in between is skipped by the detailId guard.
 if(detailLockTimer!==undefined)window.clearTimeout(detailLockTimer);
 detailLockTimer=window.setTimeout(()=>{detailLockTimer=undefined;if(!detailId.value)releaseStaleModalLockIfIdle()},240);
}
function resultFacts(value:Record<string,unknown>|null){const result=value?.result;return result&&typeof result==='object'&&!Array.isArray(result)?Object.entries(result as Record<string,unknown>):[];}
function resultImages(value:Record<string,unknown>|null){
  const result=value?.result;if(!result||typeof result!=='object')return [];
  const row=result as Record<string,unknown>;
  return ['result_image_url','output_image_url','annotated_image_url','image_url']
    .map(key=>row[key]).filter((url):url is string=>typeof url==='string'&&/^(\/api\/|https?:\/\/)/.test(url));
}
onMounted(()=>{loadPending();void load();void loadAlgorithms();void loadEnvs();});onBeforeUnmount(()=>{if(detailLockTimer!==undefined)window.clearTimeout(detailLockTimer);controller.abort()});
</script>
<template><main class="scenario-validation">
<div class="scenario-actions"><el-button type="primary" plain :disabled="busy" @click="createOpen=!createOpen">新建场景检测</el-button><el-button v-if="pendingCreations.length" :loading="createBusy" @click="recoverCreation">核验待确认创建（{{pendingCreations.length}}）</el-button><el-button v-if="pendingCorrupt || (pendingCreations.length && !pendingCreations.some(row => row.status === 'PENDING'))" @click="clearPending">清除已确认未创建记录</el-button><el-button :loading="busy" @click="load()">刷新</el-button></div>
<el-dialog v-model="createOpen" title="新建场景检测" width="min(760px,96vw)" :close-on-click-modal="false" :close-on-press-escape="!createBusy" :show-close="!createBusy">
<div class="scenario-create" role="group" aria-label="检测配置">
<fieldset class="scenario-fields" :disabled="createBusy"><label>模式<el-select v-model="mode" aria-label="检测模式"><el-option label="单图" value="single"/><el-option label="批量单模型" value="batch"/><el-option label="A/B 对比" value="compare"/></el-select></label><form class="scenario-search" @submit.prevent="searchAlgorithms"><el-input v-model="algorithmQuery" aria-label="搜索算法" placeholder="搜索算法"/><el-button native-type="submit">搜索</el-button></form><div class="scenario-search"><el-button :disabled="algorithmPage<=1" @click="algorithmPage--;algorithmId='';versions=[];versionId='';loadAlgorithms()">上一页算法</el-button><span>{{algorithmPage}} / {{Math.max(1,Math.ceil(algorithmTotal/20))}}</span><el-button :disabled="algorithmPage*20>=algorithmTotal" @click="algorithmPage++;algorithmId='';versions=[];versionId='';loadAlgorithms()">下一页算法</el-button></div><label>算法<el-select v-model="algorithmId" aria-label="算法" placeholder="选择算法" filterable @change="loadVersions"><el-option v-for="row in algorithms" :key="String(row.id)" :label="String(row.name||row.id)" :value="String(row.id)"/></el-select></label><label>模型版本<el-select v-model="versionId" aria-label="模型版本" placeholder="选择已成功训练版本" filterable :disabled="!versions.length"><el-option v-for="row in versions" :key="String(row.id)" :label="String(row.version_name||row.id)" :value="String(row.id)"/></el-select></label><label>模型标签<el-input v-model="modelLabel" aria-label="模型标签"/></label><template v-if="mode==='compare'"><label>对比算法<el-select v-model="secondAlgorithmId" aria-label="对比算法" placeholder="选择对比算法" @change="loadSecondVersions"><el-option v-for="row in algorithms" :key="String(row.id)" :label="String(row.name||row.id)" :value="String(row.id)"/></el-select></label><label>对比模型版本<el-select v-model="secondVersionId" aria-label="对比模型版本" placeholder="选择对比版本" :disabled="!secondVersions.length"><el-option v-for="row in secondVersions" :key="String(row.id)" :label="String(row.version_name||row.id)" :value="String(row.id)"/></el-select></label></template><label>待检测图片<input type="file" accept="image/*" :multiple="mode!=='single'" aria-label="待检测图片" @change="chooseInspectImages"/></label><label>推理环境<el-select v-model="envId" aria-label="推理环境" placeholder="选择推理环境" filterable><el-option v-for="row in envs" :key="String(row.id)" :label="`${String(row.name||row.id)}${row.status?' · '+String(row.status):''}`" :value="String(row.id)"/></el-select></label><label>置信度<el-input-number v-model="conf" :min="0.01" :max="1" :step="0.01" aria-label="置信度"/></label><p v-if="algorithmId&&!versions.length">当前算法没有已成功训练且已核验的版本，不能进入场景实测。</p></fieldset>
<el-alert v-if="error" :title="error" type="error" :closable="false"/>
</div>
<template #footer><el-button :disabled="createBusy" @click="createOpen=false">取消</el-button><el-button type="primary" :loading="createBusy" :disabled="!inspectImages.length||!algorithmId||!versionId" @click="createTest">提交检测任务</el-button></template>
</el-dialog>
<el-alert v-if="error&&!createOpen" :title="error" type="error" :closable="false"/><p v-if="notice" role="status">{{notice}}</p>
<el-table v-loading="busy" :data="items" row-key="task_id" empty-text="暂无可读取的场景检测任务"><el-table-column prop="task_id" label="任务 ID" min-width="220" show-overflow-tooltip/><el-table-column label="状态" min-width="110"><template #default="{row}">{{statusLabel(row)}}</template></el-table-column><el-table-column label="模型" min-width="150" show-overflow-tooltip><template #default="{row}">{{row.model_name||row.model_label||'未提供'}}</template></el-table-column><el-table-column label="批次 / 侧" min-width="180" show-overflow-tooltip><template #default="{row}">{{batchInfo(row)}}</template></el-table-column><el-table-column label="结果" min-width="170" show-overflow-tooltip><template #default="{row}">{{row.status==='SUCCEEDED'?(row.result_summary||'检测完成'):'未提供'}}</template></el-table-column><el-table-column label="操作" min-width="320"><template #default="{row}"><div class="scenario-row-actions"><el-button link @click="openDetail(row,$event)">详情</el-button><el-button link :disabled="!batchMeta(row).batch_id" @click="openCompare(row)">A/B 对比</el-button><el-button link :disabled="busy" @click="act(row,'retry')">重试</el-button><el-button link :disabled="busy||!['QUEUED','RUNNING'].includes(status(row))" @click="act(row,'cancel')">取消</el-button><el-button link :disabled="busy||!['SUCCEEDED','PARTIAL_SUCCESS'].includes(status(row))" @click="act(row,'feedback-evidence')">生成反馈证据</el-button></div></template></el-table-column></el-table>
<el-dialog v-model="compareOpen" title="A/B 检测结果对比" width="min(1100px,96vw)"><div class="compare-nav"><el-button size="small" :disabled="comparePosition<=0||compareBusy" @click="shiftCompare(-1)">上一张</el-button><el-button size="small" :disabled="comparePosition<0||comparePosition>=compareKeys.length-1||compareBusy" @click="shiftCompare(1)">下一张</el-button></div><p v-if="compareBatch">{{compareBatch}}</p><p v-if="!compareBusy && compareRows.length">检测数量：{{compareCounts.map(row=>`${row.side}=${row.count==null?'未提供':row.count}`).join(' / ')}}<template v-if="compareCounts.length===2&&compareCounts.every(row=>row.count!=null)"> · 差值 {{Math.abs((compareCounts[0].count as number)-(compareCounts[1].count as number))}}</template><template v-if="compareLabelDiff"> · 类别差异：{{compareLabelDiff}}</template></p><el-alert v-if="compareError" :title="compareError" type="warning" :closable="false"/><el-skeleton v-if="compareBusy" :rows="5" animated/><div v-else class="compare-grid" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:16px"><section v-for="entry in compareRows" :key="entry.task" :aria-label="`${entry.side} 侧结果`"><h3>{{entry.side}} 侧 · {{statusLabel(entry)}}</h3><el-button v-if="!['SUCCEEDED','PARTIAL_SUCCESS','QUEUED','RUNNING'].includes(entry.status)" size="small" @click="retryCompare(entry)">重试该侧</el-button><ReadOnlyFacts :fields="[['任务',entry.task],['模型',entry.detail?.model_name||entry.detail?.model_label],['失败原因',entry.detail?.error]]"/><el-alert v-if="entry.error" :title="entry.error" type="error" :closable="false"/><template v-else-if="entry.detail"><div v-if="compareImage(entry)" style="position:relative;display:inline-block;max-width:100%"><img :src="compareImage(entry)" alt="检测结果图" style="max-width:100%;max-height:280px" @load="setCompareImage(entry,$event)"/><span v-for="(det,index) in (compareOverlay(entry)?detections(entry.detail):[])" :key="index" :style="{position:'absolute',border:'2px solid #d9480f',boxSizing:'border-box',...boxStyle(det,entry)}"/></div><p>检测数量：{{detections(entry.detail).length}}</p><el-table v-if="detections(entry.detail).length" :data="detections(entry.detail)" size="small"><el-table-column prop="label" label="类别"/><el-table-column label="置信度" min-width="85"><template #default="{row:det}">{{typeof det.confidence==='number'?(det.confidence*100).toFixed(1)+'%':'未提供'}}</template></el-table-column><el-table-column label="框" min-width="150"><template #default="{row:det}">{{[det.x1,det.y1,det.x2,det.y2].every(v=>typeof v==='number')?`[${Math.round(det.x1)}, ${Math.round(det.y1)}, ${Math.round(det.x2)}, ${Math.round(det.y2)}]`:'未提供'}}</template></el-table-column></el-table><p v-else>未提供检测框。</p></template></section></div></el-dialog><el-drawer :model-value="!!detailId" title="场景检测详情" size="min(640px,100vw)" @close="closeDetail" @closed="detailClosed"><template v-if="detailBusy"><p role="status">正在读取场景检测详情…</p><el-skeleton :rows="6" animated/></template><template v-else-if="detailError"><el-alert :title="detailError" type="error" :closable="false"/><el-button size="small" :loading="detailBusy" @click="retryDetail">重试读取详情</el-button></template><template v-else-if="detail"><ReadOnlyFacts :fields="[['任务 ID',detail.task_id],['状态',detail.status],['阶段',detail.phase],['进度',detail.progress_percent],['模型',detail.model_name||detail.model_label],['失败原因',detail.error]]"/><p v-if="detail.input_image_url"><a :href="String(detail.input_image_url)" target="_blank" rel="noopener">查看待检测原图</a></p><h3>检测结果</h3><ReadOnlyFacts :fields="resultFacts(detail)"/><template v-if="detections(detail).length"><h4>检测明细（{{detections(detail).length}}）</h4><el-table :data="detections(detail)" size="small"><el-table-column prop="label" label="类别" min-width="90"/><el-table-column label="置信度" min-width="90"><template #default="{row}">{{typeof row.confidence==='number'?(row.confidence*100).toFixed(1)+'%':'未提供'}}</template></el-table-column><el-table-column label="框" min-width="170"><template #default="{row}">{{[row.x1,row.y1,row.x2,row.y2].every(v=>typeof v=== 'number')?`[${Math.round(row.x1)}, ${Math.round(row.y1)}, ${Math.round(row.x2)}, ${Math.round(row.y2)}]`:'未提供'}}</template></el-table-column></el-table></template><p v-else-if="detectionRows(detail)">检测数量 0：服务端返回空检测数组。</p><p v-else>未提供检测结果。</p><div v-if="resultImages(detail).length" class="scenario-result-images"><h4>结果图片</h4><p v-for="url in resultImages(detail)" :key="url"><a :href="url" target="_blank" rel="noopener"><img :src="url" alt="场景检测结果图" loading="lazy"/></a></p></div><details v-if="detail.result"><summary>查看原始结果</summary><pre>{{detail.result}}</pre></details><p v-else>服务端尚未返回检测结果。</p></template></el-drawer><footer><el-button :disabled="!next||busy" @click="load(next)">下一页</el-button></footer>
</main></template>

<style scoped>
.scenario-actions,.scenario-search,.compare-nav{display:flex;align-items:center;flex-wrap:wrap;gap:var(--ui-space-2);margin-bottom:var(--ui-space-3)}
.scenario-fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(180px,100%),1fr));align-items:start;gap:var(--ui-space-3);border:0;padding:0;margin:0}
.scenario-fields label{display:grid;gap:var(--ui-space-1);min-width:0;font-size:13px}
.scenario-fields .scenario-search{grid-column:1/-1;margin:0}
.scenario-fields .scenario-search .el-input{max-width:310px}
.scenario-fields p{grid-column:1/-1;margin:0;color:var(--ui-warning)}
.scenario-create>.el-alert{margin-top:var(--ui-space-3)}
.compare-grid>section{min-width:0;border:1px solid var(--workspace-line);border-radius:var(--ui-radius-panel);padding:var(--ui-space-3)}
.scenario-validation footer{margin-top:var(--ui-space-3)}
.scenario-row-actions{display:flex;flex-wrap:wrap;align-items:center;gap:2px 10px}
.scenario-row-actions :deep(.el-button){margin:0}
</style>
