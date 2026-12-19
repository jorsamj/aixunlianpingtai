<script setup lang="ts">
import WorkspaceStatus, {type StatusTone} from '../components/WorkspaceStatus.vue';
import {computed,onBeforeUnmount,onMounted,reactive,ref,shallowRef,watch} from 'vue';
import {useRoute,useRouter} from 'vue-router';
import {ElMessageBox} from 'element-plus';
import {readWorkspaceSession,useWorkspace,workspaceActorKey} from './main';
import {useReadScope} from '../composables/useReadScope';
import MaterialPreview from '../components/MaterialPreview.vue';
import WorkspacePageActions from '../components/WorkspacePageActions.vue';
import {motherModelEvaluation,type EvaluationBatch,type EvaluationCreate,type EvaluationRun,
  type EvaluationSample,type EvaluationResult,type EvaluationMetricReport} from '../api/mother-model-evaluation';
import {browseError} from '../api/model-browse';

const {projectId}=defineProps<{projectId:string}>();
const api=motherModelEvaluation(projectId),route=useRoute(),router=useRouter();
const controller=new AbortController(),reads=useReadScope(controller);
const actor=useWorkspace().actorKey;
const journalKey='mother-model-evaluation:'+JSON.stringify([actor,projectId]);
const selectedBatch=computed(()=>typeof route.query.batch==='string'?route.query.batch:'');
const batch=shallowRef<EvaluationBatch>();
const history=shallowRef<EvaluationBatch[]>([]);
const reports=shallowRef<Awaited<ReturnType<typeof api.reports>>['items']>([]);
const report=shallowRef<EvaluationMetricReport>();
const reportsOpen=ref(false);
const cursor=ref(''),nextCursor=ref(''),previousCursors=ref<string[]>([]);
const models=shallowRef<Awaited<ReturnType<typeof api.models>>>();
const pending=shallowRef<EvaluationCreate>();
const journalError=ref('');
const statusLabels:Record<string,string>={
  creating:'正在登记',pending:'待执行',running:'运行中',succeeded:'已完成',failed:'失败',
  partial:'部分完成',partial_success:'部分完成',cancelling:'取消中',cancelled:'已取消',
};
const statusTones:Partial<Record<string,StatusTone>>={
  creating:'pending',pending:'pending',running:'running',succeeded:'success',failed:'failed',
  partial:'warning',partial_success:'warning',cancelling:'pending',cancelled:'disabled',
};
const active=(value:string)=>['creating','pending','running','cancelling'].includes(value);
const stoppable=(value:string)=>['pending','running'].includes(value);
const label=(value:string)=>statusLabels[value]||'状态未核实';
const formatTime=(value?:string)=>{
 if(!value)return '';
 const date=new Date(value);
 return Number.isNaN(date.getTime())?value:date.toLocaleString('zh-CN',{hour12:false,year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'});
};
const sampleIndex=ref(0),runId=ref('');
const sample=computed(()=>batch.value?.samples[sampleIndex.value]);
const run=computed(()=>batch.value?.runs.find(row=>row.run_id===runId.value));
const pageSize=24;
const samplePage=computed(()=>Math.floor(sampleIndex.value/pageSize)+1);
const queue=computed(()=>batch.value?.samples.slice((samplePage.value-1)*pageSize,samplePage.value*pageSize)||[]);
const resultRows=shallowRef<EvaluationResult[]>([]);
const result=computed(()=>resultRows.value.find(row=>row.sample_id===sample.value?.sample_id));
const evidence=ref<'published'|'legacy'|'missing'>('missing');
const queueRoot=ref<HTMLElement>();
const imageUrls=reactive(new Map<string,string>());
const imageErrors=reactive(new Map<string,string>());
const visibleSamples=new Map<string,EvaluationSample>();
const imageReads=new Map<string,AbortController>();
const imageKey=(item:EvaluationSample)=>JSON.stringify([item.dataset_id,item.sample_id,item.sha256]);
const selectedImageKey=computed(()=>sample.value?imageKey(sample.value):'');
const image=computed(()=>imageUrls.get(selectedImageKey.value));
const imageError=computed(()=>imageErrors.get(selectedImageKey.value));
// No resized media endpoint exists for frozen evaluation samples. Only warm
// visible, small originals, so the 24-row queue cannot fetch 24 × 20 MiB.
const canWarm=(item:EvaluationSample)=>item.size_bytes<=1024*1024&&item.width*item.height<=12_000_000;
const threshold=ref(0);
const resultAligned=computed(()=>!!sample.value&&!!result.value&&result.value.image_sha256===sample.value.sha256
  &&result.value.width===sample.value.width&&result.value.height===sample.value.height);
const boxes=computed(()=>{
  const row=result.value;
  if(!row||row.status!=='succeeded'||evidence.value!=='published'||!resultAligned.value)return [];
  return (row.detections||[]).filter(detection=>detection.confidence>=threshold.value).map(detection=>({
    x1:detection.xyxy[0],y1:detection.xyxy[1],x2:detection.xyxy[2],y2:detection.xyxy[3],
    name:detection.class_name||String(detection.class_id),confidence:Math.round(detection.confidence*100),
    label:`${detection.class_name||detection.class_id} ${(detection.confidence*100).toFixed(0)}%`,
  }));
});

const createOpen=ref(false),name=ref(''),categories=ref(''),files=shallowRef<File[]>([]);
const inputs=ref<Array<{asset_id:string;imgsz:number}>>([]);
const confidence=ref<number>(),iou=ref<number>();
const staged=shallowRef<{dataset_id:string;accepted:EvaluationSample[];rejected:{filename:string;error:string}[]}>();
const busy=ref(false),actionError=ref(''),notice=ref('');
const duplicates=computed(()=>new Set(inputs.value.map(row=>JSON.stringify(row))).size!==inputs.value.length);
const readyToCreate=computed(()=>!!staged.value?.accepted.length&&!!name.value.trim()&&inputs.value.length>0
  &&inputs.value.every(row=>!!row.asset_id)&&!duplicates.value&&confidence.value!=null&&iou.value!=null);

try{
  if(!actor)throw new Error();
  const saved=sessionStorage.getItem(journalKey);
  if(saved){
    const value=JSON.parse(saved);
    if(!value?.idempotency_key||!Array.isArray(value.samples)||!Array.isArray(value.runs))throw new Error();
    pending.value=value;
  }
}catch{journalError.value='评测创建记录无法读取。请先在历史批次核对原操作。'}

function loadHistory(at=cursor.value){
  return reads.run('history',signal=>api.history(at,signal),value=>{
    history.value=value.items;cursor.value=at;nextCursor.value=value.next_cursor||'';
  });
}
async function nextHistoryPage(){
  const old=cursor.value,target=nextCursor.value;
  if(!target||reads.busy.history)return;
  await loadHistory(target);
  if(cursor.value===target)previousCursors.value.push(old);
}
async function previousHistoryPage(){
  const target=previousCursors.value.at(-1);
  if(target==null||reads.busy.history)return;
  await loadHistory(target);
  if(cursor.value===target)previousCursors.value.pop();
}
function loadBatch(){
  const id=selectedBatch.value;
  if(!id||reads.busy.batch)return;
  return reads.run('batch',signal=>api.batch(id,signal),value=>{
    if(selectedBatch.value!==id)return;
    batch.value=value;
    if(!value.runs.some(row=>row.run_id===runId.value))runId.value=value.runs[0]?.run_id||'';
  });
}
function locationFor(id?:string){
  if(!id)void loadHistory();
  return router.push({name:'mother-model-evaluation',params:{projectId},query:id?{batch:id}:{}});
}
function showReports(event:Event){
  const id=selectedBatch.value;
  reportsOpen.value=(event.currentTarget as HTMLDetailsElement).open;
  if(reportsOpen.value&&id)
    void reads.run('reports',signal=>api.reports(id,signal),value=>{reports.value=value.items});
}
function showReport(reportId:string){
  const id=selectedBatch.value;
  if(!id)return;
  report.value=undefined;
  void reads.run('report',signal=>api.report(id,reportId,signal),value=>{report.value=value});
}
watch(selectedBatch,()=>{
  reads.cancel('batch');reads.cancel('reports');reads.cancel('report');
  reports.value=[];report.value=undefined;reportsOpen.value=false;
  batch.value=undefined;runId.value='';sampleIndex.value=0;actionError.value='';
  void loadBatch();
},{immediate:true});

watch(()=>[selectedBatch.value,runId.value,samplePage.value,run.value?.attempt,run.value?.status,
  run.value?.summary?.evidence?.result_digest],()=>{
  reads.cancel('results');resultRows.value=[];evidence.value='missing';
  const current=batch.value,chosen=run.value,page=samplePage.value;
  if(!current||!chosen)return;
  void reads.run('results',signal=>api.results(current.batch_id,chosen,page,pageSize,signal),value=>{
    resultRows.value=value.items;
    evidence.value=value.evidence.legacy?'legacy':value.evidence.published?'published':'missing';
  });
},{immediate:true});

function releaseImage(key:string){
  const url=imageUrls.get(key);
  if(url)URL.revokeObjectURL(url);
  imageUrls.delete(key);
}
function clearImages(){
  for(const request of imageReads.values())request.abort();
  imageReads.clear();visibleSamples.clear();imageErrors.clear();
  for(const key of imageUrls.keys())releaseImage(key);
}
function pumpImages(){
  if(controller.signal.aborted)return;
  const current=sample.value;
  const candidates=current?[current,...visibleSamples.values()]:[...visibleSamples.values()];
  for(const item of candidates){
    if(imageReads.size>=2)return;
    const key=imageKey(item);
    if(imageUrls.has(key)||imageErrors.has(key)||imageReads.has(key))continue;
    const request=new AbortController();
    imageReads.set(key,request);
    void api.image(item,request.signal).then(blob=>{
      if(!request.signal.aborted&&(canWarm(item)||selectedImageKey.value===key))
        imageUrls.set(key,URL.createObjectURL(blob));
    }).catch(error=>{
      if(!request.signal.aborted)imageErrors.set(key,browseError(error));
    }).finally(()=>{
      if(imageReads.get(key)===request){imageReads.delete(key);pumpImages()}
    });
  }
}
function retryImage(){imageErrors.delete(selectedImageKey.value);pumpImages()}
watch([selectedBatch,samplePage],clearImages);
watch(selectedImageKey,(key,oldKey)=>{
  const oldSample=queue.value.find(item=>imageKey(item)===oldKey);
  if(oldKey&&key!==oldKey&&(!oldSample||!canWarm(oldSample)))releaseImage(oldKey);
  const list=queueRoot.value,selected=list?.querySelector<HTMLElement>('[aria-current="true"]');
  if(list&&selected){
    const bottom=selected.offsetTop+selected.offsetHeight;
    if(selected.offsetTop<list.scrollTop)list.scrollTop=selected.offsetTop;
    else if(bottom>list.scrollTop+list.clientHeight)list.scrollTop=bottom-list.clientHeight;
  }
  pumpImages();
},{flush:'post'});
watch([queueRoot,()=>queue.value.map(imageKey).join(' ')],([root],_,onCleanup)=>{
  if(!root||typeof IntersectionObserver==='undefined')return;
  const byId=new Map(queue.value.filter(canWarm).map(item=>[item.sample_id,item]));
  let observing=true;
  const observer=new IntersectionObserver(entries=>{
    if(!observing)return;
    for(const entry of entries){
      const item=byId.get((entry.target as HTMLElement).dataset.sampleId||'');
      if(!item)continue;
      const key=imageKey(item);
      if(entry.isIntersecting)visibleSamples.set(key,item);
      else visibleSamples.delete(key);
    }
    pumpImages();
  },{root});
  for(const row of root.querySelectorAll('[data-sample-id]'))observer.observe(row);
  onCleanup(()=>{observing=false;observer.disconnect();visibleSamples.clear()});
},{flush:'post'});
function move(delta:number){
  if(!batch.value)return;
  sampleIndex.value=Math.max(0,Math.min(sampleIndex.value+delta,batch.value.samples.length-1));
}
function blockNavigationOverlay(){
  return Array.from(document.querySelectorAll<HTMLElement>('.el-overlay,[role="alertdialog"],dialog[open],.el-message-box,.modal'))
    .some(layer=>!layer.closest('[hidden],[aria-hidden="true"],[inert]')&&layer.getClientRects().length>0&&getComputedStyle(layer).visibility!=='hidden');
}
function evaluationSampleShortcut(event:KeyboardEvent){
  if(event.defaultPrevented||event.isComposing||event.ctrlKey||event.metaKey||event.altKey)return;
  if(event.key!=='ArrowLeft'&&event.key!=='ArrowRight')return;
  if(!batch.value||!batch.value.samples.length||createOpen.value||reportsOpen.value||blockNavigationOverlay())return;
  const target=event.target instanceof HTMLElement?event.target:null;
  if(target?.closest('input,textarea,select,[contenteditable="true"],[role="textbox"],[role="combobox"],[role="spinbutton"]'))return;
  event.preventDefault();
  move(event.key==='ArrowLeft'?-1:1);
}
function selectFiles(event:Event){
  const input=event.target as HTMLInputElement;
  const chosen=Array.from(input.files||[]);
  if(chosen.length>500){
    files.value=[];input.value='';actionError.value='每个批次最多 500 张诊断图片。';
  }else{files.value=chosen;actionError.value=''}
}
function addRun(){
  if(models.value&&inputs.value.length<models.value.limits.max_runs)
    inputs.value.push({asset_id:'',imgsz:models.value.limits.defaults.imgsz});
}
function openCreation(){
  actionError.value='';notice.value='';createOpen.value=true;
  if(models.value)return;
  void reads.run('models',api.models,value=>{
    models.value=value;
    confidence.value=value.limits.defaults.confidence;
    iou.value=value.limits.defaults.iou;
    addRun();
  });
}
async function verifyActor(){
  if(!actor||workspaceActorKey(await readWorkspaceSession(controller.signal))!==actor)
    throw new Error('登录账号已变化，请刷新后重新进入评测。');
}
async function action(work:()=>Promise<void>){
  if(busy.value||journalError.value)return;
  busy.value=true;actionError.value='';
  try{await verifyActor();await work()}
  catch(error){if(!controller.signal.aborted)actionError.value=browseError(error)}
  finally{busy.value=false}
}
function upload(){
  if(!files.value.length||staged.value)return;
  void action(async()=>{
    const bytes=crypto.getRandomValues(new Uint8Array(12));
    const dataset='ds_'+Array.from(bytes,byte=>byte.toString(16).padStart(2,'0')).join('');
    staged.value=await api.upload(dataset,files.value,controller.signal);
  });
}
function resetCreation(){
  staged.value=undefined;files.value=[];inputs.value=[];name.value='';categories.value='';addRun();
}
function submit(){
  if(!pending.value&&!readyToCreate.value)return;
  void action(async()=>{
    if(!pending.value){
      const bytes=crypto.getRandomValues(new Uint8Array(16));
      const request={idempotency_key:Array.from(bytes,byte=>byte.toString(16).padStart(2,'0')).join(''),
        name:name.value.trim(),dataset_id:staged.value!.dataset_id,samples:staged.value!.accepted,
        categories:[...new Set(categories.value.split(/[,，]/).map(value=>value.trim()).filter(Boolean))],
        runs:inputs.value.map(row=>({...row,confidence:confidence.value!,iou:iou.value!}))};
      sessionStorage.setItem(journalKey,JSON.stringify(request));
      pending.value=request;
    }
    const receipt=await api.create(pending.value,controller.signal);
    sessionStorage.removeItem(journalKey);
    pending.value=undefined;createOpen.value=false;resetCreation();
    await locationFor(receipt.batch.batch_id);
    notice.value='评测批次已受理。';
  });
}
async function cancel(chosen?:EvaluationRun){
  const id=selectedBatch.value;
  try{await ElMessageBox.confirm(chosen?`取消「${chosen.label}」的本次运行？`:'取消该批次中尚未完成的全部运行？','确认取消评测',{
    confirmButtonText:'确认取消',cancelButtonText:'返回',type:'warning',
  })}catch{return}
  if(!id||id!==selectedBatch.value)return;
  await action(async()=>{
    await api.cancel(id,chosen?.run_id,controller.signal);
    notice.value='取消请求已确认，实际状态以运行记录为准。';
    await loadBatch();
  });
}
function download(){
  const batchId=batch.value?.batch_id,currentRunId=run.value?.run_id;
  if(batchId&&currentRunId)void action(async()=>{
    const csv=await api.exportCsv(batchId,currentRunId,controller.signal);
    if(selectedBatch.value!==batchId||runId.value!==currentRunId)return;
    const url=URL.createObjectURL(new Blob(['\uFEFF',csv],{type:'text/csv;charset=utf-8'}));
    const link=document.createElement('a');
    link.href=url;link.download=`${currentRunId}.csv`;link.click();
    window.setTimeout(()=>URL.revokeObjectURL(url),1000);
  });
}
let poll:number;
onMounted(()=>{
  window.addEventListener('keydown',evaluationSampleShortcut);
  if(!selectedBatch.value)void loadHistory();
  poll=window.setInterval(()=>{
    if(!document.hidden&&batch.value&&active(batch.value.status))void loadBatch();
  },3500);
});
onBeforeUnmount(()=>{window.removeEventListener('keydown',evaluationSampleShortcut);window.clearInterval(poll);controller.abort();clearImages()});
</script>

<template>
 <section class="mme">
  <WorkspacePageActions v-if="!selectedBatch">
   <el-button type="primary" :disabled="!!pending||!!journalError" @click="openCreation">新建评测</el-button>
  </WorkspacePageActions>
  <header class="mme-bar">
   <div class="mme-nav">
    <el-button v-if="selectedBatch" link type="primary" @click="locationFor()">评测历史</el-button>
    <h2>{{ batch?.name||(selectedBatch?'评测批次':'评测历史') }}</h2>
    <WorkspaceStatus v-if="batch" :tone="statusTones[batch.status]||'unknown'" :label="label(batch.status)"/>
   </div>
   <div class="mme-actions">
    <el-button v-if="selectedBatch" class="workspace-action-ghost" :loading="reads.busy.batch" @click="loadBatch">刷新批次</el-button>
    <el-button v-else class="workspace-action-ghost" :loading="reads.busy.history" @click="loadHistory()">刷新历史</el-button>
    <el-button v-if="batch?.runs.some(row=>stoppable(row.status))" type="danger" plain :disabled="busy" @click="cancel()">取消批次</el-button>
  </div>
  </header>
  <el-alert v-if="journalError" :title="journalError" type="error" :closable="false"/>
  <el-alert v-if="notice" :title="notice" type="info" :closable="false"/>
  <div v-if="pending&&!createOpen" class="mme-pending">
    <span>评测创建结果待核验，已保留原请求。</span><el-button :loading="busy" @click="submit">按原请求恢复</el-button>
  </div>
  <el-alert v-if="!createOpen&&(actionError||reads.errors.batch||reads.errors.history)" :title="actionError||reads.errors.batch||reads.errors.history" type="error" :closable="false"/>
  <template v-if="!selectedBatch">
   <div class="mme-panel">
    <el-table :data="history" v-loading="reads.busy.history" empty-text="暂无评测批次">
     <el-table-column label="评测批次" prop="name" min-width="240" show-overflow-tooltip/>
     <el-table-column label="状态" min-width="115"><template #default="{row}"><WorkspaceStatus :tone="statusTones[row.status]||'unknown'" :label="label(row.status)"/></template></el-table-column>
     <el-table-column label="运行数" min-width="90"><template #default="{row}">{{ row.runs.length }}</template></el-table-column>
     <el-table-column label="图片数" prop="sample_count" min-width="90"/>
     <el-table-column label="创建时间" prop="created_at" min-width="190"><template #default="{row}">{{formatTime(row.created_at)}}</template></el-table-column>
     <el-table-column label="操作" width="120"><template #default="{row}">
      <el-button link type="primary" @click="locationFor(row.batch_id)">查看批次</el-button>
     </template></el-table-column>
    </el-table>
    <div class="mme-actions mme-pages">
     <el-button :disabled="!previousCursors.length||reads.busy.history" @click="previousHistoryPage">上一页</el-button>
     <el-button :disabled="!nextCursor||reads.busy.history" @click="nextHistoryPage">下一页</el-button>
    </div>
   </div>
  </template>
  <el-skeleton v-else-if="!batch&&reads.busy.batch" animated :rows="5"/>
  <div v-else-if="batch" class="mme-workbench">
   <aside class="mme-panel mme-queue" aria-label="冻结图片队列">
    <header class="mme-panel-header"><h3>图片队列</h3><small>{{ batch.sample_count }} 张</small></header>
    <div :key="samplePage" ref="queueRoot" class="mme-queue-list">
     <button v-for="(item,index) in queue" :key="item.sample_id" type="button"
       :data-sample-id="item.sample_id" :title="item.filename"
       :aria-current="sample?.sample_id===item.sample_id?'true':undefined"
       @click="sampleIndex=(samplePage-1)*pageSize+index">
      <span class="mme-thumb" aria-hidden="true">
       <img v-if="imageUrls.get(imageKey(item))" :src="imageUrls.get(imageKey(item))" alt="" decoding="async"/>
       <svg v-else viewBox="0 0 20 20" fill="none"><rect x="2.5" y="4" width="15" height="12" rx="2"/>
        <path d="M4 14l4-4 2.5 2.5 2-2 3.5 3.5"/><circle cx="13.5" cy="8" r=".8"/></svg>
      </span>
      <span class="mme-file">{{ item.filename }}</span>
     </button>
    </div>
    <div class="mme-actions mme-pages">
     <el-button size="small" aria-label="上一页图片" :disabled="samplePage===1" @click="sampleIndex=(samplePage-2)*pageSize">上一页</el-button>
     <el-button size="small" aria-label="下一页图片" :disabled="samplePage*pageSize>=batch.samples.length" @click="sampleIndex=samplePage*pageSize">下一页</el-button>
    </div>
   </aside>
   <div class="mme-panel mme-image">
    <header class="mme-bar mme-image-header">
     <div class="mme-image-name"><h3 :title="sample?.filename">{{ sample?.filename||'未取得冻结图片' }}</h3>
      <small v-if="sample">{{ sampleIndex+1 }} / {{ batch.samples.length }} <span aria-hidden="true">·</span> {{ sample.width }} × {{ sample.height }} px</small>
     </div>
     <div class="mme-actions"><el-button size="small" :disabled="sampleIndex===0" @click="move(-1)">上一张</el-button>
      <el-button size="small" :disabled="sampleIndex+1>=batch.samples.length" @click="move(1)">下一张</el-button></div>
    </header>
    <MaterialPreview v-if="sample&&image" :project-id="projectId" :verified-object-url="image"
     :image="{id:sample.sample_id,filename:sample.filename,width:sample.width,height:sample.height,content_sha256:sample.sha256}"
     :boxes="boxes" full workbench/>
    <div v-else class="mme-image-empty" role="status">
     <p>{{ imageError||(sample?'正在核对冻结图片':'未取得冻结图片') }}</p>
     <el-button v-if="imageError" @click="retryImage">重试图片</el-button>
    </div>
   </div>
   <aside class="mme-panel mme-inspector" aria-label="同图运行对照">
    <h3>运行对照</h3>
    <div class="mme-runs">
     <button v-for="item in batch.runs" :key="item.run_id" type="button" :aria-pressed="item.run_id===runId" @click="runId=item.run_id">
      <strong>{{item.label}} · {{item.params.imgsz}}</strong><small class="mme-run-state">{{label(item.status)}}</small>
     </button>
    </div>
    <template v-if="run">
     <h3 class="mme-inspector-title">当前图片结果</h3>
     <div class="mme-result" role="status">
      <span v-if="reads.busy.results">正在读取结果</span>
      <span v-else-if="reads.errors.results">{{reads.errors.results}}</span>
      <span v-else-if="evidence==='missing'||!result">未取得检测结果</span>
      <span v-else-if="evidence==='published'&&!resultAligned">结果与当前冻结图片身份不一致</span>
      <span v-else-if="result.status==='failed'">本图检测失败<span v-if="result.error"> · {{browseError(new Error(result.error))}}</span></span>
      <span v-else-if="result.status==='succeeded'&&result.detection_count===0">无检测结果</span>
      <span v-else-if="result.status==='succeeded'">{{result.detection_count}} 个检测结果<span v-if="boxes.length!==result.detection_count"> · 显示 {{boxes.length}} 个</span></span>
      <span v-else>结果状态未核实</span>
     </div>
     <p v-if="evidence==='legacy'" class="mme-note">历史记录，执行证据未核验。</p>
     <label class="mme-threshold">显示置信度 <el-input-number v-model="threshold" :min="0" :max="1" :step=".05" size="small"/></label>
     <ul v-if="boxes.length" class="mme-detections"><li v-for="(box,index) in boxes" :key="index">
      <span>{{box.name}}</span><strong>{{box.confidence}}%</strong>
     </li></ul>
     <details>
      <summary>运行身份与参数</summary>
      <dl><dt>模型 SHA-256</dt><dd>{{run.model_sha256||'未提供'}}</dd>
       <dt>执行尝试</dt><dd>{{run.attempt||'未取得'}}</dd>
       <dt>输入尺寸 / 置信度 / NMS IoU</dt><dd>{{run.params.imgsz}} / {{run.params.confidence}} / {{run.params.iou}}</dd>
       <dt>冻结图片 SHA-256</dt><dd>{{sample?.sha256||'未取得'}}</dd></dl>
      <p v-if="run.category_mapping?.unsupported_categories?.length">模型未覆盖 {{run.category_mapping.unsupported_categories.join('、')}}</p>
     </details>
     <el-button size="small" class="workspace-action-ghost" :disabled="busy||evidence==='missing'" @click="download">导出 CSV</el-button>
     <div v-if="stoppable(run.status)" class="mme-run-danger">
      <el-button size="small" type="danger" plain :disabled="busy" @click="cancel(run)">取消此运行</el-button>
     </div>
    </template>
   </aside>
  </div>
  <details v-if="batch" :key="batch.batch_id" class="mme-panel" @toggle="showReports">
   <summary>历史指标报告</summary>
   <p v-if="reads.errors.reports||reads.errors.report" role="alert">{{reads.errors.reports||reads.errors.report}}</p>
   <p v-else-if="reads.busy.reports||reads.busy.report" role="status">正在读取历史报告</p>
   <p v-else-if="reportsOpen&&!reports.length">暂无历史指标报告</p>
   <div v-if="reports.length" class="mme-actions">
    <el-button v-for="item in reports" :key="item.report_id" @click="showReport(item.report_id)">{{formatTime(item.created_at)||item.report_id}}</el-button>
   </div>
   <section v-if="report">
    <p>{{report.evidence_status==='formal'?'正式历史报告':'历史报告，证据待核验'}}
      · GT {{report.gt_sample_count??'未提供'}} · 共同比较范围 {{report.comparison_sample_count??'未提供'}}</p>
    <p v-if="report.scope?.categories?.length">报告类别 {{report.scope.categories.join('、')}}</p>
    <el-table :data="report.comparable_metrics?.length?report.comparable_metrics:report.individual_metrics||[]" size="small" empty-text="未提供指标">
     <el-table-column label="模型" prop="run.label" min-width="140"/>
     <el-table-column label="mAP50" prop="map50" min-width="95"/>
     <el-table-column label="mAP50–95" prop="map50_95" min-width="115"/>
     <el-table-column label="Precision" prop="precision" min-width="95"/>
     <el-table-column label="Recall" prop="recall" min-width="95"/>
    </el-table>
   </section>
  </details>
  <p class="mme-note">母模型检测用于基座选择。正式 GT、人工复核、生成指标报告和运行重试暂未开放。</p>
  <el-dialog v-model="createOpen" title="新建母模型评测" width="min(760px, calc(100vw - 24px))"
    :close-on-click-modal="false" :close-on-press-escape="!busy" :show-close="!busy" append-to-body>
   <el-alert v-if="actionError||reads.errors.models" :title="actionError||reads.errors.models" type="error" :closable="false"/>
   <el-form class="mme-form" label-position="top" :disabled="busy||!!pending">
    <el-form-item label="批次名称"><el-input v-model="name" aria-label="批次名称" maxlength="120"/></el-form-item>
    <fieldset>
     <legend>诊断图片</legend>
     <input v-if="!staged" aria-label="选择诊断图片" type="file" accept="image/*" multiple :disabled="busy" @change="selectFiles">
     <span v-if="!staged&&files.length">已选 {{files.length}} 张</span>
     <p v-if="staged" role="status">{{staged.accepted.length}} 张图片已取得上传回执</p>
     <details v-if="staged?.rejected.length"><summary>{{staged.rejected.length}} 张上传被拒绝</summary>
      <ul><li v-for="(item,index) in staged.rejected" :key="index">{{item.filename}} · {{item.error}}</li></ul>
     </details>
    </fieldset>
    <fieldset>
     <legend>母模型运行</legend>
     <div v-for="(input,index) in inputs" :key="index" class="mme-run-form">
      <el-select v-model="input.asset_id" filterable placeholder="搜索母模型" :aria-label="`母模型 ${index+1}`">
       <el-option v-for="item in models?.items" :key="item.asset_id" :label="item.label" :value="item.asset_id">
        <span>{{item.label}}</span> <small v-if="item.nc!=null">{{item.nc}} 类</small>
       </el-option>
      </el-select>
      <el-select v-model="input.imgsz" :aria-label="`输入尺寸 ${index+1}`">
       <el-option v-for="size in models?.limits.img_sizes" :key="size" :label="`${size} px`" :value="size"/>
      </el-select>
      <el-button :disabled="inputs.length===1" :aria-label="`移除运行 ${index+1}`" @click="inputs.splice(index,1)">移除</el-button>
     </div>
     <p v-if="duplicates" role="alert">同一母模型和输入尺寸的组合只能添加一次。</p>
     <el-button :disabled="!models||inputs.length>=models.limits.max_runs" @click="addRun">添加运行</el-button>
    </fieldset>
    <details v-if="models">
     <summary>类别对照与模型证据</summary>
     <el-form-item label="对照类别"><el-input v-model="categories" aria-label="对照类别" placeholder="逗号分隔，可留空"/></el-form-item>
     <template v-for="model in models.items.filter(item=>inputs.some(input=>input.asset_id===item.asset_id))" :key="model.asset_id">
      <p>{{model.label}} · {{model.verification_method||'已列入可评测模型'}}</p>
      <code>{{model.sha256}}</code>
      <p v-if="model.names?.length">{{model.names.map(item=>item.class_id+' '+item.name).join('、')}}</p>
     </template>
    </details>
    <div class="mme-actions">
     <el-form-item label="置信度"><el-input-number v-model="confidence" :min="0" :max="1" :step=".05" aria-label="置信度"/></el-form-item>
     <el-form-item label="NMS IoU"><el-input-number v-model="iou" :min="0" :max="1" :step=".05" aria-label="NMS IoU"/></el-form-item>
    </div>
   </el-form>
   <template #footer>
    <el-button :disabled="busy" @click="createOpen=false">关闭</el-button>
    <el-button v-if="pending" :loading="busy" @click="submit">按原请求恢复</el-button>
    <el-button v-else-if="!staged" type="primary" :loading="busy" :disabled="!files.length" @click="upload">上传并预检</el-button>
    <el-button v-else type="primary" :loading="busy" :disabled="!readyToCreate" @click="submit">确认创建评测</el-button>
   </template>
  </el-dialog>
 </section>
</template>

<style scoped>
.mme{display:grid;gap:var(--ui-space-3);min-width:0;container-type:inline-size}
.mme-bar,.mme-nav,.mme-actions,.mme-pending{display:flex;align-items:center;gap:var(--ui-space-2);flex-wrap:wrap}
.mme-bar{justify-content:space-between}
.mme-nav h2,.mme h3,.mme-note{margin:0;overflow-wrap:anywhere}
.mme-nav a{color:var(--ui-primary)}
.mme-nav h2{font-size:var(--ui-font-heading)}
.mme h3{font-size:var(--ui-font-body)}
.mme small,.mme-note,.mme dt{color:var(--ui-text-secondary)}
.mme-actions :deep(.el-button+.el-button){margin:0}
.mme-panel,.mme-pending{min-width:0;padding:var(--ui-space-3);border:1px solid var(--ui-border);border-radius:var(--ui-radius-panel);background:var(--ui-surface)}
.mme-workbench{display:grid;grid-template-columns:minmax(164px,.85fr) minmax(0,3.2fr) minmax(222px,1.08fr);gap:var(--ui-space-3);align-items:start;--mme-canvas-height:clamp(320px,53dvh,650px)}
.mme-queue,.mme-image,.mme-inspector,.mme-form,.mme-runs{display:grid;gap:var(--ui-space-2);min-width:0}
.mme-panel-header{display:flex;align-items:center;justify-content:space-between;gap:var(--ui-space-2);padding-bottom:4px}
.mme-panel-header small,.mme-image-header small{white-space:nowrap;font-variant-numeric:tabular-nums}
.mme-queue-list,.mme-detections{overflow:auto;min-width:0;scrollbar-width:thin}
.mme-queue-list{position:relative;max-height:var(--mme-canvas-height);overscroll-behavior:contain;display:grid;align-content:start;gap:3px}
.mme-queue-list button,.mme-runs button{background:var(--ui-surface);color:var(--ui-text);border:1px solid transparent;border-radius:var(--ui-radius-control);width:100%;text-align:left;cursor:pointer}
.mme-queue-list button{display:grid;grid-template-columns:46px minmax(0,1fr);align-items:center;gap:8px;padding:5px}
.mme-thumb{display:grid;place-items:center;width:46px;height:34px;border-radius:4px;overflow:hidden;background:var(--ui-surface-muted);color:var(--ui-text-secondary)}
.mme-thumb img{width:100%;height:100%;object-fit:cover}
.mme-thumb svg{width:17px;height:17px;stroke:currentColor;stroke-width:1.1}
.mme-file,.mme-image-header h3{overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.mme-image-name{min-width:0;flex:1 1 90px}
.mme-image-header small{display:block;margin-top:3px}
.mme-runs button{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:8px;border-color:var(--ui-border)}
.mme-runs strong{overflow-wrap:anywhere;font-size:var(--ui-font-small)}
.mme-run-state{white-space:nowrap}
.mme-queue-list button:hover,.mme-runs button:hover{background:var(--ui-surface-muted)}
.mme-queue-list button[aria-current],.mme-runs button[aria-pressed="true"]{background:#edf3fa;border-color:#aabbd1;color:#26496c}
.mme :is(.mme-queue-list button,.mme-runs button,summary):focus-visible{outline:2px solid var(--ui-focus);outline-offset:-2px}
.mme-image-empty{min-height:calc(var(--mme-canvas-height) + 45px);display:grid;place-content:center;justify-items:center;background:#202b3a;color:#e4eaf2;border-radius:var(--ui-radius-control);padding:12px;text-align:center;overflow-wrap:anywhere}
.mme-inspector-title{padding-top:var(--ui-space-2);border-top:1px solid var(--ui-border)}
.mme-inspector > .workspace-action-ghost{justify-self:start}
.mme-run-danger{border-block-start:1px solid var(--ui-border-soft);padding-block-start:var(--ui-space-2)}
.mme-result{padding:var(--ui-space-2);background:var(--ui-surface-muted);border-radius:var(--ui-radius-control);overflow-wrap:anywhere}
.mme-threshold{display:flex;gap:var(--ui-space-2);align-items:center;justify-content:space-between;flex-wrap:wrap;font-size:var(--ui-font-small)}
.mme-detections{max-height:132px;margin:0;padding:0;list-style:none}
.mme-detections li{display:flex;justify-content:space-between;gap:8px;padding:6px 4px;border-bottom:1px solid var(--ui-border);overflow-wrap:anywhere}
.mme-detections li strong{font-size:var(--ui-font-small);white-space:nowrap;font-variant-numeric:tabular-nums}
.mme summary{cursor:pointer}
.mme details,.mme-note{font-size:var(--ui-font-small)}
.mme details dd{margin:0 0 var(--ui-space-2);overflow-wrap:anywhere}
.mme-pages{margin-top:var(--ui-space-2)}
.mme-form fieldset{min-width:0;border:1px solid var(--ui-border);border-radius:var(--ui-radius-control);padding:var(--ui-space-3)}
.mme-form input[type=file]{max-width:100%}
.mme-form fieldset>span{margin-left:var(--ui-space-2)}
.mme-run-form{display:grid;grid-template-columns:minmax(0,1fr) 112px auto;gap:var(--ui-space-2);margin-bottom:var(--ui-space-2)}
@container(max-width:790px){
 .mme-workbench{grid-template-columns:minmax(152px,.85fr) minmax(0,3fr)}
 .mme-inspector{grid-column:2}
}
@container(max-width:560px){
 .mme-workbench{grid-template-columns:minmax(0,1fr);--mme-canvas-height:clamp(230px,45dvh,380px)}
 .mme-image{grid-row:1}
 .mme-inspector{grid-column:auto}
 .mme-queue-list{max-height:162px}
 .mme-pages{justify-content:flex-end}
 .mme-run-form{grid-template-columns:minmax(0,1fr)}
}
</style>
