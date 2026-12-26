<script setup lang="ts">
import {computed,h,nextTick,onBeforeUnmount,onMounted,ref,shallowRef,watch} from 'vue';
import {ElMessageBox} from 'element-plus';
import type {ZipImagePurpose,ZipImportRuntime,ZipImportSnapshotJob,ZipReviewBox,ZipReviewSample,ZipReviewSnapshot} from '../../../static/modules/zip-import-runtime.js';
import NegativeCategorySelect from '../components/NegativeCategorySelect.vue';
import MaterialPreview from '../components/MaterialPreview.vue';
import {request} from './http';

const props=defineProps<{job:ZipImportSnapshotJob;runtime:ZipImportRuntime;projectId:string}>();
const emit=defineEmits<{close:[];accepted:[]}>();
const draft=shallowRef<ZipReviewSnapshot|null>(null);
const loading=ref(true),submitting=ref(false),error=ref(''),confirming=ref(false);
const query=ref(''),search=ref(''),page=ref(1),pageSize=ref(10);
const onlyUnresolved=ref(false),mappingSection=ref<HTMLElement>();
type Editor={key:string;kind:'label'|'class'|'group'|'sample'};
const selected=ref<string[]>([]),editor=ref<Editor|null>(null),editorInput=ref(''),editorError=ref('');
const bulkLabel=ref('');
const groupingSection=ref<HTMLElement>();
const sampleClass=ref(''),sampleName=ref(''),samples=ref<ZipReviewSample[]>([]),sampleError=ref('');
const sampleLoading=ref(false);
let previewRequest=0;
const id=props.job.id;
const base=`/api/v19/projects/${encodeURIComponent(props.projectId)}/import/jobs/${encodeURIComponent(id)}`;
type ScannedImage={path:string;annotation_state:string;split?:string};
interface ImpactPreview {
  impact_token:string;
  impact:{importable_images:number;positive:number;negative:number;unclassified:number;
    conflicts:number;excluded_paths:number;archive_duplicates:number;existing_duplicates:number};
}
const impact=shallowRef<ImpactPreview>();
const imagePurposes=computed(()=>draft.value?.imagePurposes||{});
const showImageThumbnails=ref(false);
const coveredOnPage=ref(false);
const visibleScannedImages=computed(()=>coveredOnPage.value
  ?scannedImages.value.filter(row=>Boolean(imagePurposes.value[row.path]))
  :scannedImages.value);
const imagesOpen=ref(false),imagesLoading=ref(false),imagesQuery=ref(''),imagesOffset=ref(0),imagesTotal=ref(0);
const scannedImages=shallowRef<ScannedImage[]>([]),imagesError=ref('');
const limit=20;
let imageRead=0;
let imageController:AbortController|undefined;
const individualPreview=shallowRef<ScannedImage>();
onBeforeUnmount(()=>{imageRead++;imageController?.abort()});
watch(imagesOpen,open=>{if(!open){imageRead++;imageController?.abort();imagesLoading.value=false;individualPreview.value=undefined}});
const purposeNames:Record<string,string>={MISSING_SIDECAR:'缺失 TXT',EMPTY_SIDECAR:'空 TXT',INVALID_ANNOTATION:'标注损坏'};
const classPurpose=(key:string)=>draft.value?.classPurposes[key]?.purpose||'positive';
const groupPurpose=(key:string)=>draft.value?.groupPurposes[key]?.purpose||'unclassified';
const needsMapping=(key:string)=>classPurpose(key)==='negative'
  ? !draft.value?.classPurposes[key]?.category_id : !draft.value?.mapping[key];
const filtered=computed(()=>{
  const needle=query.value.toLowerCase();
  return draft.value?.rows.filter(row=>(!onlyUnresolved.value||needsMapping(row.classId))
    &&(row.name.toLowerCase().includes(needle)||row.classId.toLowerCase().includes(needle)))||[];
});
const pageCount=computed(()=>Math.max(1,Math.ceil(filtered.value.length/pageSize.value)));
const rows=computed(()=>filtered.value.slice((page.value-1)*pageSize.value,page.value*pageSize.value));
const groups=computed(()=>draft.value?.folders?.rows.flatMap(folder=>(folder.annotation_groups||[]).map(group=>({folder,group})))||[]);
const labelOptions=computed(()=>draft.value?.labels.map(label=>({value:label.code,label:label.display_name||label.code}))||[]);
function optionsFor(key:string){
  const staged=draft.value?.pendingCreate[key];
  return staged&&!labelOptions.value.some(option=>option.value===staged)
    ? [...labelOptions.value,{value:staged,label:staged}] : labelOptions.value;
}
const unresolved=computed(()=>draft.value?.rows.filter(row=>needsMapping(row.classId)).length||0);
const categoryNames=computed(()=>new Map(draft.value?.categories.map(item=>[item.id,item.name])));
const labelNames=computed(()=>new Map(labelOptions.value.map(item=>[item.value,item.label])));
function mappedTarget(key:string){
 const rule=draft.value?.classPurposes[key], code=draft.value?.mapping[key];
 if(rule?.purpose==='negative')return categoryNames.value.get(rule.category_id||'')||rule.category_id||'待选择';
 return code?labelNames.value.get(code)||code:'待选择';
}
const selectedOnPage=computed(()=>rows.value.filter(row=>selected.value.includes(row.classId)).length);
const entirePageSelected=computed(()=>rows.value.length>0&&rows.value.length===selectedOnPage.value);
const missingCategory=computed(()=>Object.values(draft.value?.groupPurposes||{}).some(rule=>rule.purpose==='negative'&&!rule.category_id));
const canConfirm=computed(()=>!!draft.value&&!loading.value&&!submitting.value&&!draft.value.pending&&!draft.value.conflict
  &&!draft.value.draftError
  &&!unresolved.value&&!missingCategory.value&&!Object.values(imagePurposes.value).some(rule=>rule.purpose==='negative'&&!rule.category_id)
  &&(!draft.value.folderRequired||draft.value.folders?.total!=null&&!draft.value.folders.error));
watch(pageSize,()=>{page.value=1});
watch(pageCount,total=>{page.value=Math.min(page.value,total)});
function sync(){draft.value=props.runtime.reviewSnapshot(id)}
function edit(work:()=>void){work();sync();impact.value=undefined;confirming.value=false}
async function loadImages(offset=0){
  const digest=draft.value?.scanDigest;
  if(!digest)return;
  const read=++imageRead;
  imageController?.abort();
  const controller=new AbortController();
  imageController=controller;
  scannedImages.value=[];
  imagesLoading.value=true;imagesError.value='';
  try{
    const response=await request<{items:ScannedImage[];total:number;offset:number;scan_digest:string}>(
      `${base}/impact-images?${new URLSearchParams({offset:String(offset),limit:String(limit),query:imagesQuery.value})}`,
      {signal:controller.signal});
    if(read!==imageRead)return;
    if(response.scan_digest!==digest||props.runtime.reviewSnapshot(id)?.scanDigest!==digest){
      throw new Error('扫描记录已变化，请重新打开原任务。');
    }
    scannedImages.value=response.items;imagesTotal.value=response.total;imagesOffset.value=response.offset;
  }catch(cause){if(read===imageRead)imagesError.value=(cause as Error).message}
  finally{if(read===imageRead)imagesLoading.value=false}
}
async function authorizeLabels(labels:{code:string;name:string}[]){
  try{
    await ElMessageBox.confirm(h('div',[
      h('p',`将正式登记 ${labels.length} 个平台标签。稍后取消导入也会保留这些标签。`),
      h('ul',{style:{maxHeight:'180px',overflow:'auto',overflowWrap:'anywhere'}},
        labels.map(({code,name})=>h('li',{key:code},name===code?code:`${name}（${code}）`))),
    ]),'正式创建标签',{confirmButtonText:'创建标签',cancelButtonText:'返回映射',type:'warning',
      closeOnClickModal:false,customClass:'zip-label-consent'});
    return true;
  }catch{return false}
}
function changeImagePurpose(path:string,purpose:string){
  if(!purpose)props.runtime.setZipImagePurpose(id,path,null);
  else {
    if(!['positive','negative','unclassified','exclude'].includes(purpose))return;
    if(!imagePurposes.value[path]&&Object.keys(imagePurposes.value).length>=500){
      imagesError.value='一次最多覆盖 500 张逐图用途，请按类别或文件夹设置其余图片。';return;
    }
    props.runtime.setZipImagePurpose(id,path,{purpose:purpose as ZipImagePurpose['purpose'],category_id:''});
  }
  sync();
  impact.value=undefined;
}
function changeImageCategory(path:string,category:string){
  props.runtime.setZipImagePurpose(id,path,{purpose:'negative',category_id:category});
  sync();
  impact.value=undefined;
}
async function reviewImpact(){
  if(!canConfirm.value)return;
  if(!draft.value?.modern){confirming.value=true;return}
  submitting.value=true;error.value='';impact.value=undefined;
  try{
    const result=await props.runtime.confirmLabels(id,{previewOnly:true,authorizeLabels}) as ImpactPreview|null;
    if(!result)return;
    if(!result?.impact_token||!result.impact)throw new Error('未收到正式影响预检');
    impact.value=result;confirming.value=true;sync();
  }catch(cause){error.value=(cause as Error).message}
  finally{submitting.value=false}
}
async function load(offset=0){
  loading.value=true;error.value='';
  try{
    sync();
    await Promise.all([props.runtime.loadZipCategories(),draft.value?.folderRequired&&props.runtime.loadFolderPage(id,offset)]);
    sync();
  }catch(cause){error.value=(cause as Error).message}
  finally{loading.value=false}
}
async function verify(){
  if(submitting.value)return;
  submitting.value=true;error.value='';
  try{
    const job=await props.runtime.openTask(id,{present:false});
    if(!job||job.status==='unknown'){error.value=job?.error||'原任务状态暂不可核验';return}
    if(job.status!=='selecting'){emit('accepted');return}
    sync();
  }catch(cause){error.value=(cause as Error).message}
  finally{submitting.value=false}
}
async function submit(){
  if(!canConfirm.value||(draft.value?.modern&&!impact.value))return;
  submitting.value=true;error.value='';
  try{
    const receipt=await props.runtime.confirmLabels(id,{impactToken:impact.value?.impact_token,authorizeLabels});
    if(receipt)emit('accepted');
    else {submitting.value=false;await verify()}
  }catch(cause){sync();if(draft.value?.modern){confirming.value=false;impact.value=undefined}error.value=(cause as Error).message}
  finally{submitting.value=false}
}
function openEditor(key:string,kind:Editor['kind']){
  editor.value={key,kind};editorInput.value='';editorError.value='';
}
async function saveEditor(){
  const target=editor.value,input=editorInput.value.trim();
  if(!target||submitting.value||!input)return;
  submitting.value=true;editorError.value='';
  try{
    if(target.kind==='label'){
      edit(()=>props.runtime.stageNewLabel(id,target.key,input));
      if(draft.value?.mapping[target.key]!==input)throw new Error('请输入有效的英文标签编码。');
    }
    else {await props.runtime.createReviewCategory(id,target.key,target.kind,input);sync()}
    editor.value=null;
  }catch(cause){editorError.value=(cause as Error).message}
  finally{submitting.value=false}
}
function updateSampleCategories(next:string[]){
  const previous=draft.value?.sample.categories||[];
  edit(()=>{
    for(const code of previous)if(!next.includes(code))props.runtime.toggleSampleChoice(id,'negative',code,false);
    for(const code of next)if(!previous.includes(code))props.runtime.toggleSampleChoice(id,'negative',code,true);
  });
}
function applyBulkLabel(){
  if(!bulkLabel.value)return;
  edit(()=>{
    for(const key of selected.value)if(classPurpose(key)==='positive')props.runtime.setLabelMapping(id,key,bulkLabel.value);
    selected.value=[];bulkLabel.value='';
  });
}
function setPageSelection(checked:boolean){
  const pageIds=new Set(rows.value.map(row=>row.classId));
  selected.value=checked?[...new Set([...selected.value,...pageIds])]:selected.value.filter(key=>!pageIds.has(key));
}
function setBulkPurpose(purpose:'positive'|'negative'){
  edit(()=>{
    for(const key of selected.value)if(classPurpose(key)!==purpose)props.runtime.setZipPurpose(id,key,'class',purpose);
    selected.value=[];
  });
}
async function showUnresolved(){
  onlyUnresolved.value=true;query.value='';search.value='';page.value=1;
  await nextTick();
  mappingSection.value?.scrollIntoView({block:'nearest'});
  mappingSection.value?.focus({preventScroll:true});
}
function rowAction(key:string,action:string){
  if(action==='source')edit(()=>props.runtime.useSourceLabel(id,key));
  else if(action==='label'||action==='class')openEditor(key,action);
}
function closePreview(){previewRequest++;sampleClass.value=''}
async function preview(key:string,name:string){
  const request=++previewRequest;
  sampleClass.value=key;sampleName.value=name;samples.value=[];sampleError.value='';
  sampleLoading.value=true;
  try{
    const result=await props.runtime.readReviewSamples(id,key);
    if(request===previewRequest)samples.value=result.filter(row=>row.preview_url?.startsWith(base+'/'));
  }catch(cause){if(request===previewRequest)sampleError.value=(cause as Error).message}
  finally{if(request===previewRequest)sampleLoading.value=false}
}
function overlay(box:ZipReviewBox){
  const x=Math.max(0,Math.min(1,Number(box.cx||0)-Number(box.w||0)/2));
  const y=Math.max(0,Math.min(1,Number(box.cy||0)-Number(box.h||0)/2));
  return {left:`${x*100}%`,top:`${y*100}%`,width:`${Math.min(1-x,Math.max(0,Number(box.w||0)))*100}%`,
    height:`${Math.min(1-y,Math.max(0,Number(box.h||0)))*100}%`};
}
const value=(event:Event)=>(event.target as HTMLInputElement).value;
const checked=(event:Event)=>(event.target as HTMLInputElement).checked;
onMounted(()=>void load());
</script>

<template>
 <el-dialog :model-value="true" title="ZIP 导入确认" align-center width="min(1180px, calc(100vw - 32px))"
   class="zip-vue-review" :close-on-click-modal="false" :close-on-press-escape="!submitting" :show-close="!submitting" @close="emit('close')">
  <section class="zip-label-confirm" :data-review-key="id">
   <header class="review-head"><strong class="workspace-ellipsis" :title="job.file_name||id">{{job.file_name||id}}</strong>
    <el-popover trigger="click" placement="bottom-start" :width="260">
     <template #reference><el-button link>任务详情</el-button></template>
     <p>任务 ID</p><input class="review-task-id" aria-label="任务 ID" :value="id" readonly @focus="($event.target as HTMLInputElement).select()"/>
    </el-popover>
   </header>
   <ol class="review-steps" aria-label="ZIP 导入步骤">
    <li><span aria-label="已完成">✓</span>上传与解析</li>
    <li :aria-current="confirming?undefined:'step'"><span>2</span>映射与用途</li>
    <li :aria-current="confirming?'step':undefined"><span>3</span>确认导入</li>
   </ol>
   <el-alert v-if="error" :title="error" type="error" :closable="false"/>
   <el-alert v-if="draft?.pending" title="原导入请求待核验" type="warning" :closable="false">
    <el-button :loading="submitting" @click="verify">核验原任务</el-button>
   </el-alert>
   <el-alert v-if="draft?.conflict" title="原始类别或路径冲突，请修正 ZIP 后重新上传" type="error" :closable="false"/>
   <el-skeleton v-if="loading&&!draft" :rows="5" animated/>
   <template v-if="draft">
    <div class="review-workspace">
     <aside class="review-evidence" aria-label="解析摘要">
      <h3>解析摘要</h3>
      <dl class="review-summary">
       <div><dt>有效图片</dt><dd>{{draft.imageCount??'待核验'}}</dd></div>
       <div><dt>原始类别</dt><dd>{{draft.rows.length}}</dd></div>
       <div><dt>文件夹</dt><dd>{{draft.folders?.total??'待核验'}}</dd></div>
       <div><dt>待确认类别</dt><dd>{{unresolved}}</dd></div>
      </dl>
      <el-button v-if="unresolved&&!confirming" link type="primary" @click="showUnresolved">定位待确认类别</el-button>
      <el-button v-if="draft.folderRequired&&!confirming" link @click="groupingSection?.scrollIntoView({block:'start'})">查看目录归集</el-button>
      <p v-if="missingCategory">有无标注分组待选分类。</p>
      <p v-if="!impact">用途数量待正式核验</p>
     </aside>
     <main class="review-editor">
    <template v-if="!confirming">
     <section v-if="draft.rows.length" ref="mappingSection" class="review-section" tabindex="-1" aria-label="标签统一">
      <h3>标签统一</h3>
      <form class="review-actions" @submit.prevent="query=search.trim();page=1">
       <el-input v-model="search" aria-label="搜索原始标签" placeholder="搜索原始标签或类别 ID" clearable @clear="query='';page=1"/>
       <el-button native-type="submit">搜索</el-button>
       <el-button @click="edit(()=>runtime.previewOriginalLabels(id))">一键使用原始标签</el-button>
       <el-button v-if="onlyUnresolved" link @click="onlyUnresolved=false;page=1">显示全部类别</el-button>
      </form>
      <div v-if="selected.length" class="review-actions review-bulk" aria-label="批量操作">
       <span>已选 {{selected.length}} 项</span>
       <el-select-v2 v-model="bulkLabel" filterable aria-label="批量匹配平台标签" placeholder="选择平台标签" :options="labelOptions"/>
       <el-button :disabled="!bulkLabel||!selected.some(key=>classPurpose(key)==='positive')" @click="applyBulkLabel">映射选中正样本</el-button>
       <el-dropdown v-if="draft.modern" trigger="click" @command="setBulkPurpose">
        <el-button>批量用途</el-button>
        <template #dropdown><el-dropdown-menu>
         <el-dropdown-item command="positive">将选中项设为正样本</el-dropdown-item>
         <el-dropdown-item command="negative">将选中项设为负样本</el-dropdown-item>
        </el-dropdown-menu></template>
       </el-dropdown>
       <el-button link @click="selected=[]">清除选择</el-button>
      </div>
      <div class="review-table-scroll">
       <table class="review-mapping" aria-label="ZIP 标签映射">
        <colgroup><col class="select-col"><col><col class="counts-col"><col class="purpose-col"><col class="target-col"><col class="actions-col"></colgroup>
        <thead><tr>
         <th scope="col"><input type="checkbox" aria-label="全选本页类别" :checked="entirePageSelected"
           :indeterminate.prop="selectedOnPage>0&&!entirePageSelected" :disabled="!rows.length" @change="setPageSelection(checked($event))"></th>
         <th scope="col">原始类别</th><th scope="col">图片／框数量</th><th scope="col">素材用途</th><th scope="col">目标标签／分类</th><th scope="col">操作</th>
        </tr></thead>
        <tbody>
         <tr v-for="row in rows" :key="row.classId" data-zip-class :data-source-name="row.name">
          <td><input v-model="selected" type="checkbox" :value="row.classId" aria-label="批量选择"></td>
          <td><strong class="workspace-ellipsis" :title="row.name">{{row.name}}</strong>
           <small class="workspace-ellipsis" :title="row.classId">ID {{row.classId}}{{draft.pendingCreate[row.classId]?' · 待创建':''}}</small></td>
          <td class="review-counts">{{row.imageCount}} 张 / {{row.boxCount}} 框</td>
          <td>
           <select v-if="draft.modern" aria-label="原始类别用途" :value="classPurpose(row.classId)" @change="edit(()=>runtime.setZipPurpose(id,row.classId,'class',value($event)))">
            <option value="positive">正样本</option><option value="negative">负样本</option>
           </select>
           <span v-else>正样本</span>
          </td>
          <td>
           <NegativeCategorySelect v-if="classPurpose(row.classId)==='negative'" label="负样本分类" placeholder="选择负样本分类" assign :categories="draft.categories"
             :model-value="draft.classPurposes[row.classId]?.category_id||''"
             @update:model-value="code=>edit(()=>runtime.setZipPurposeCategory(id,row.classId,'class',code))"/>
           <el-select-v2 v-else data-zip-target aria-label="匹配平台标签" placeholder="选择平台标签" filterable clearable
             value-on-clear="" :options="optionsFor(row.classId)" :model-value="draft.mapping[row.classId]||''"
             :title="optionsFor(row.classId).find(option=>option.value===draft?.mapping[row.classId])?.label"
             @update:model-value="(code:string)=>edit(()=>runtime.setLabelMapping(id,row.classId,code))"/>
           <span v-if="draft.pendingCreate[row.classId]" class="workspace-sr-only" role="status">确认导入时将新建 {{draft.pendingCreate[row.classId]}}</span>
          </td>
          <td><div class="review-row-actions">
           <el-button link @click="preview(row.classId,row.name)">查看样本</el-button>
           <el-dropdown trigger="click" @command="(action:string)=>rowAction(row.classId,action)">
            <el-button link aria-label="更多操作">更多</el-button>
            <template #dropdown><el-dropdown-menu>
             <el-dropdown-item v-if="classPurpose(row.classId)==='negative'" command="class" :disabled="submitting">新建负样本分类</el-dropdown-item>
             <template v-else>
              <el-dropdown-item command="source">使用原标签</el-dropdown-item>
              <el-dropdown-item command="label">新建平台标签</el-dropdown-item>
             </template>
            </el-dropdown-menu></template>
           </el-dropdown>
          </div></td>
         </tr>
         <tr v-if="!rows.length"><td colspan="6" class="review-no-results">没有匹配的原始类别</td></tr>
        </tbody>
       </table>
      </div>
      <nav class="review-actions review-pager" aria-label="ZIP 外部标签映射分页">
       <label>每页条数 <select v-model.number="pageSize" aria-label="每页条数"><option :value="10">10</option><option :value="25">25</option><option :value="50">50</option></select></label>
       <el-button :disabled="page<=1" @click="page--">上一页</el-button><span>{{page}} / {{pageCount}}</span><el-button :disabled="page>=pageCount" @click="page++">下一页</el-button>
      </nav>
     </section>
     <section v-if="draft.modern" class="review-section" aria-label="逐图用途">
      <div class="review-actions">
       <el-button @click="imagesOpen=true;loadImages()">逐图用途</el-button>
       <span v-if="Object.keys(imagePurposes).length">已覆盖 {{Object.keys(imagePurposes).length}} 张</span>
      </div>
     </section>
     <section v-if="draft.folderRequired" ref="groupingSection" class="review-section review-grouping">
      <h3>{{draft.modern?'文件夹归集与无标注图片':'文件夹归集'}}</h3>
      <el-alert v-if="draft.folders?.error" :title="draft.folders.error" type="error"><el-button @click="load(draft.folders?.offset)">重试</el-button></el-alert>
      <template v-if="draft.modern">
       <p v-if="!groups.length&&!loading">当前页没有无标注分组。</p>
       <article v-for="{folder,group} in groups" :key="group.group_id" class="review-row" data-zip-unannotated-group>
        <div><strong class="workspace-ellipsis" :title="folder.folder_path">{{folder.folder_path==='.'?'ZIP 根目录':folder.folder_path}}</strong><small>{{purposeNames[group.state]||group.state}} · {{group.image_count}} 张</small>
         <a :href="`${base}/groups/${encodeURIComponent(group.group_id)}/sample-content`" target="_blank" rel="noopener">
          <img class="group-preview" :src="`${base}/groups/${encodeURIComponent(group.group_id)}/sample-content`" :alt="group.example_path||'分组样本'">
         </a>
        </div>
        <select aria-label="无标注图片用途" :value="groupPurpose(group.group_id)" @change="edit(()=>runtime.setZipPurpose(id,group.group_id,'group',value($event)))">
         <option value="unclassified">原始待处理素材</option><option value="positive">正样本候选 · 待标注</option>
         <option v-if="group.state!=='INVALID_ANNOTATION'" value="negative">负样本</option>
        </select>
        <div v-if="groupPurpose(group.group_id)==='negative'">
         <NegativeCategorySelect label="负样本分类" placeholder="选择负样本分类" assign :categories="draft.categories"
           :model-value="draft.groupPurposes[group.group_id]?.category_id||''"
           @update:model-value="code=>edit(()=>runtime.setZipPurposeCategory(id,group.group_id,'group',code))"/>
         <el-button link :disabled="submitting" @click="openEditor(group.group_id,'group')">新建负样本分类</el-button>
        </div>
       </article>
      </template>
      <article v-for="folder in (draft.modern?[]:draft.folders?.rows||[])" :key="folder.folder_key" class="review-row">
       <strong class="workspace-ellipsis" :title="folder.folder_path">{{folder.folder_path}}</strong>
       <select aria-label="文件夹数据用途" :value="draft.rules[folder.folder_key]?.usage_intent" @change="edit(()=>runtime.changeFolder(id,folder.folder_key,'usage_intent',value($event)))">
        <option value="">选择数据用途</option><option value="train">Train</option><option value="val">Val</option><option value="test">Test</option><option value="unassigned">未指定</option>
       </select>
       <div><select aria-label="文件夹样本用途" :value="draft.rules[folder.folder_key]?.sample_type" @change="edit(()=>runtime.changeFolder(id,folder.folder_key,'sample_type',value($event)))">
        <option value="">选择样本用途</option><option value="positive">正样本</option><option value="negative">负样本</option><option v-if="!folder.annotated_count" value="unclassified">稍后处理</option>
       </select>
        <label v-for="label in (draft.rules[folder.folder_key]?.sample_type==='positive'?draft.labels:[])" :key="label.code">
         <input type="checkbox" :checked="draft.rules[folder.folder_key]?.intended_label_codes.includes(label.code)" @change="edit(()=>runtime.changeFolder(id,folder.folder_key,'intended_label_codes',checked($event)?[...draft!.rules[folder.folder_key].intended_label_codes,label.code]:draft!.rules[folder.folder_key].intended_label_codes.filter(code=>code!==label.code)))">{{label.code}}
        </label>
        <NegativeCategorySelect v-if="draft.rules[folder.folder_key]?.sample_type==='negative'" label="文件夹负样本分类"
          placeholder="选择负样本分类" assign multiple :categories="draft.categories"
          :model-value="draft.rules[folder.folder_key]?.negative_category_ids||[]"
          @update:model-value="codes=>edit(()=>runtime.changeFolder(id,folder.folder_key,'negative_category_ids',codes))"/>
       </div>
      </article>
      <nav v-if="draft.folders" class="review-actions" aria-label="ZIP 文件夹分页">
       <el-button :disabled="loading||!draft.folders.offset" @click="load(Math.max(0,draft.folders.offset-50))">上一页</el-button>
       <span>共 {{draft.folders.total??'待核验'}} 个目录</span><el-button :disabled="loading||draft.folders.next==null" @click="load(draft.folders.next??0)">下一页</el-button>
      </nav>
     </section>
     <section v-else-if="draft.sampleRequired" class="review-section">
      <h3>素材用途</h3>
      <select aria-label="素材用途" :value="draft.sample.kind" @change="edit(()=>runtime.setSampleKind(id,value($event)))">
       <option value="">选择素材用途</option><option value="unclassified">稍后处理</option><option value="positive">正样本</option><option value="negative">负样本</option>
      </select>
      <label v-for="label in (draft.sample.kind==='positive'?draft.labels:[])" :key="label.code">
       <input type="checkbox" :checked="draft.sample.labels.includes(label.code)" @change="edit(()=>runtime.toggleSampleChoice(id,'positive',label.code,checked($event)))">{{label.code}}
      </label>
      <template v-if="draft.sample.kind==='negative'">
       <NegativeCategorySelect label="负样本分类" placeholder="选择负样本分类" assign multiple
         :categories="draft.categories" :model-value="draft.sample.categories" @update:model-value="updateSampleCategories"/>
       <el-button link :disabled="submitting" @click="openEditor('sample','sample')">新建负样本分类</el-button>
      </template>
     </section>
    </template>
    <section v-else class="review-section" aria-label="导入范围">
     <h3>导入范围</h3>
     <dl v-if="impact" class="workspace-inline-facts impact-summary" aria-label="正式影响预检">
      <div><dt>可导入</dt><dd>{{impact.impact.importable_images}}</dd></div>
      <div><dt>正样本</dt><dd>{{impact.impact.positive}}</dd></div>
      <div><dt>负样本</dt><dd>{{impact.impact.negative}}</dd></div>
      <div><dt>待处理</dt><dd>{{impact.impact.unclassified}}</dd></div>
      <div><dt>重复</dt><dd>{{impact.impact.archive_duplicates+impact.impact.existing_duplicates}}</dd></div>
      <div><dt>排除</dt><dd>{{impact.impact.excluded_paths}}</dd></div>
      <div><dt>冲突</dt><dd>{{impact.impact.conflicts}}</dd></div>
     </dl>
     <el-alert v-else title="实际导入影响尚未核验" type="info" :closable="false" description="图片去重、正负样本数量及冲突以导入结果为准。"/>
     <el-table v-if="draft.rows.length" :data="draft.rows" row-key="classId" max-height="min(42vh,420px)" aria-label="已选类别映射">
      <el-table-column prop="name" label="原始类别" min-width="150" show-overflow-tooltip/>
      <el-table-column label="用途" width="92"><template #default="{row}">{{classPurpose(row.classId)==='negative'?'负样本':'正样本'}}</template></el-table-column>
      <el-table-column label="目标标签或分类" min-width="160" show-overflow-tooltip><template #default="{row}">{{mappedTarget(row.classId)}}</template></el-table-column>
      <el-table-column v-if="Object.keys(draft.pendingCreate).length" label="标签状态" width="114"><template #default="{row}">{{draft.pendingCreate[row.classId]?'待新建':'—'}}</template></el-table-column>
     </el-table>
     <el-button v-if="draft.folderRequired" link @click="confirming=false; nextTick(()=>groupingSection?.scrollIntoView({block:'start'}))">查看与修改目录归集</el-button>
    </section>
     </main>
    </div>
   </template>
  </section>
  <template #footer>
   <el-button :disabled="submitting" aria-label="关闭窗口" @click="emit('close')">稍后处理</el-button>
   <el-button v-if="confirming" :disabled="submitting" @click="confirming=false">返回映射</el-button>
   <span v-if="draft?.draftError" class="review-staged" role="alert">{{draft.draftError}}</span>
   <span v-else-if="!confirming&&draft?.modern&&Object.keys(draft.pendingCreate).length" class="review-staged">新标签需单独确认创建</span>
   <el-button v-if="!confirming" type="primary" :disabled="!canConfirm" :loading="submitting" @click="reviewImpact">核对导入范围</el-button>
   <el-button v-else type="primary" data-zip-confirm-button :disabled="!canConfirm" :loading="submitting" @click="submit">确认导入</el-button>
  </template>
  <el-dialog v-model="imagesOpen" append-to-body title="逐图用途" width="min(840px,94vw)" align-center>
   <section v-if="draft" class="review-section">
    <form class="review-actions" @submit.prevent="loadImages()">
     <el-input v-model="imagesQuery" aria-label="搜索 ZIP 图片路径" clearable maxlength="200"/>
     <el-button native-type="submit" :loading="imagesLoading">搜索</el-button>
     <el-checkbox v-model="showImageThumbnails">显示缩略图</el-checkbox>
     <el-checkbox v-model="coveredOnPage">仅本页已覆盖</el-checkbox>
    </form>
    <el-alert v-if="imagesError" :title="imagesError" type="error" :closable="false"/>
    <el-table :data="visibleScannedImages" row-key="path" v-loading="imagesLoading" max-height="48vh"
      :empty-text="coveredOnPage?'本页没有已覆盖图片':'未找到图片'" aria-label="ZIP 扫描图片">
     <el-table-column v-if="showImageThumbnails" label="缩略图" width="84">
      <template #default="{row}">
       <MaterialPreview class="zip-scan-thumbnail" :image="{id:row.path,filename:row.path}" :project-id="projectId"
         :zip-scan="{jobId:id,path:row.path,digest:draft?.scanDigest||''}" :show-boxes="false" framed passive />
      </template>
     </el-table-column>
     <el-table-column prop="path" label="图片路径" min-width="210" show-overflow-tooltip>
      <template #default="{row}">
       <el-button link type="primary" :title="row.path" @click="individualPreview=row">{{row.path}}</el-button>
      </template>
     </el-table-column>
     <el-table-column label="标注证据" width="104"><template #default="{row}">{{row.annotation_state==='VALID_GT'?'有效标注':purposeNames[row.annotation_state]||'待核验'}}</template></el-table-column>
     <el-table-column label="用途" width="150"><template #default="{row}">
      <select :aria-label="`逐图用途 ${row.path}`" :value="imagePurposes[row.path]?.purpose||''" @change="changeImagePurpose(row.path,value($event))">
       <option value="">沿用映射</option><option value="positive" :disabled="row.annotation_state==='INVALID_ANNOTATION'">正样本</option>
       <option value="negative" :disabled="row.split==='test'||row.annotation_state==='INVALID_ANNOTATION'">负样本</option>
       <option value="unclassified">稍后处理</option><option value="exclude">排除</option>
      </select>
     </template></el-table-column>
     <el-table-column label="负样本分类" min-width="160"><template #default="{row}">
      <NegativeCategorySelect v-if="imagePurposes[row.path]?.purpose==='negative'" :label="`逐图分类 ${row.path}`"
       :categories="draft.categories" assign :model-value="imagePurposes[row.path]?.category_id||''"
       @update:model-value="category=>changeImageCategory(row.path,category)"/>
      <span v-else>—</span>
     </template></el-table-column>
    </el-table>
    <nav class="review-actions" aria-label="逐图用途分页">
     <el-button :disabled="!imagesOffset||imagesLoading" @click="loadImages(imagesOffset-limit)">上一页</el-button>
     <span>共 {{imagesTotal}} 张</span>
     <el-button :disabled="imagesOffset+limit>=imagesTotal||imagesLoading" @click="loadImages(imagesOffset+limit)">下一页</el-button>
    </nav>
   </section>
   <template #footer><el-button type="primary" @click="imagesOpen=false">完成</el-button></template>
  </el-dialog>
  <el-dialog :model-value="!!individualPreview" append-to-body title="扫描原图" width="min(760px,92vw)" align-center @close="individualPreview=undefined">
   <div v-if="individualPreview" class="individual-preview">
    <p>{{individualPreview.path}}</p>
    <MaterialPreview :image="{id:individualPreview.path,filename:individualPreview.path}" :project-id="projectId"
      :zip-scan="{jobId:id,path:individualPreview.path,digest:draft?.scanDigest||''}" :show-boxes="false" full />
   </div>
  </el-dialog>
  <el-dialog :model-value="!!sampleClass" append-to-body title="原图与标注" width="min(760px, 92vw)" align-center @close="closePreview">
   <section class="review-section" aria-label="样本内容">
    <h3 class="workspace-ellipsis" :title="sampleName">{{sampleName}}</h3>
    <p v-if="sampleError" role="alert">{{sampleError}}</p>
    <p v-else-if="sampleLoading" role="status">正在读取样本</p>
    <p v-else-if="!samples.length" role="status">当前类别没有可预览的样本</p>
    <div class="review-samples"><article v-for="item in samples" :key="item.preview_url">
     <a :href="item.preview_url" target="_blank" rel="noopener"><span><img :src="item.preview_url" :alt="item.filename||'原图'">
      <i v-for="(box,index) in (item.bboxes||[item.bbox]).filter(Boolean).slice(0,256)" :key="index" :style="overlay(box!)"/></span></a>
     <small class="workspace-ellipsis" :title="item.filename">{{item.filename}}</small>
    </article></div>
   </section>
  </el-dialog>
  <el-dialog :model-value="!!editor" append-to-body :title="editor?.kind==='label'?'新建平台标签':'新建负样本分类'"
    width="440px" :close-on-click-modal="false" :close-on-press-escape="!submitting" :show-close="!submitting" @close="editor=null">
   <form class="review-section" @submit.prevent="saveEditor">
    <el-input v-model="editorInput" :aria-label="editor?.kind==='label'?'英文标签编码':'新分类名称'" :disabled="submitting"/>
    <el-alert v-if="editorError" :title="editorError" type="error" :closable="false"/>
    <div class="review-actions">
     <el-button :disabled="submitting" @click="editor=null">取消</el-button>
     <el-button native-type="submit" type="primary" :loading="submitting" :disabled="!editorInput.trim()">{{editor?.kind==='label'?'加入待创建':'保存分类'}}</el-button>
    </div>
   </form>
  </el-dialog>
 </el-dialog>
</template>

<style scoped>
:global(.el-message-box.zip-label-consent){width:min(480px,calc(100vw - 32px))}
.individual-preview p{margin:0 0 12px;overflow-wrap:anywhere}
.individual-preview :deep(.material-media){--media-fit-height:54vh}
.individual-preview :deep(.media-scroll){max-height:54vh}
.zip-label-confirm{display:grid;gap:12px;min-width:0}
.review-head,.review-actions{display:flex;align-items:center;gap:8px;min-width:0}
.review-actions{flex-wrap:wrap}
.review-head strong{flex:0 1 auto;min-width:0;font-size:16px}
.review-head small,.review-row small,.review-mapping small{color:var(--ui-text-secondary)}
.review-head small,.review-steps li{white-space:nowrap;font-size:12px}
.review-steps{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin:0;padding:0 0 10px;border-bottom:1px solid var(--ui-border);list-style:none}
.review-steps li{display:flex;align-items:center;gap:6px;color:var(--ui-text-secondary)}
.review-steps li:not(:last-child)::after{content:"";flex:1;height:1px;margin-inline:4px;background:var(--ui-border)}
.review-steps span{display:grid;place-items:center;flex:0 0 22px;height:22px;border-radius:50%;background:var(--ui-bg)}
.review-steps li[aria-current=step]{color:var(--ui-primary-strong);font-weight:650}
.review-head,.review-steps{position:sticky;top:-16px;z-index:2;background:var(--ui-surface)}
.review-head{min-height:28px}
.review-steps{top:12px}
.review-workspace{display:grid;grid-template-columns:minmax(0,1fr) 206px;gap:16px;align-items:start}
.review-editor{grid-column:1;grid-row:1;min-width:0}
.review-evidence{grid-column:2;grid-row:1;position:sticky;top:56px;border:1px solid var(--ui-border);border-radius:var(--ui-radius-control);padding:14px}
.review-evidence h3,.review-section h3{margin:0;font-size:15px;font-weight:650}
.review-evidence p{font-size:12px;color:var(--ui-text-secondary);margin:10px 0 0}
.review-evidence>.el-button{margin-top:8px}
.review-summary{margin:8px 0 0}
.review-summary>div{display:flex;align-items:baseline;justify-content:space-between;gap:12px;padding:8px 0;border-bottom:1px solid var(--ui-border-soft);white-space:nowrap}
.review-summary dt{font-size:13px;color:var(--ui-text-secondary)}
.review-summary dd{margin:0;font-weight:650;font-variant-numeric:tabular-nums}
.review-section{display:grid;gap:10px;min-width:0}
.review-section+.review-section{margin-top:16px}
.review-actions .el-input{width:min(275px,100%);min-width:0}
.review-pager{position:sticky;bottom:0;z-index:2;padding-block:8px;background:var(--ui-bg,#fff);border-top:1px solid var(--ui-border-soft);box-shadow:0 -8px 12px -12px var(--ui-shadow-color,rgba(15,23,42,.22))}
.review-actions>.el-button,.review-row-actions>.el-button{margin-inline-start:0}
.review-bulk{padding:8px;background:var(--ui-bg);border-radius:var(--ui-radius-control)}
.review-bulk .el-select{width:172px}
.review-table-scroll{min-width:0;max-block-size:clamp(126px,calc(100dvh - 472px),540px);overflow:auto;overscroll-behavior:contain;border:1px solid var(--ui-border);border-radius:var(--ui-radius-control)}
.review-mapping{width:100%;min-width:665px;table-layout:fixed;border-collapse:collapse;font-size:13px}
.review-mapping .select-col{width:36px}
.review-mapping .counts-col{width:106px}
.review-mapping .purpose-col{width:106px}
.review-mapping .target-col{width:27%}
.review-mapping .actions-col{width:122px}
.review-mapping :is(td,th){vertical-align:middle;text-align:start;padding:0 8px;border-bottom:1px solid var(--ui-border-soft)}
.review-mapping th{position:sticky;top:0;z-index:1;height:40px;background:var(--ui-bg);color:var(--ui-text-secondary);white-space:nowrap}
.review-mapping td{height:52px}
.review-mapping tbody tr:last-child td{border-bottom:0}
.review-mapping :is(td,th):first-child{text-align:center}
.review-mapping input[type=checkbox]{margin:0;vertical-align:middle}
.review-mapping small{font-size:11px;margin-top:2px}
.review-counts,.review-actions nav,.review-actions label{white-space:nowrap;font-variant-numeric:tabular-nums}
.review-mapping .review-no-results{text-align:center;color:var(--ui-text-secondary)}
.review-row-actions{display:flex;align-items:center;gap:8px;white-space:nowrap}
.review-mapping td>select,.review-row>select{width:100%}
.review-mapping :deep(.el-select__wrapper),.review-row :deep(.el-select__wrapper){min-height:34px}
select{max-width:100%;height:34px;color:var(--ui-text);background:var(--ui-surface);border:1px solid var(--ui-border);border-radius:var(--ui-radius-control);padding-inline:8px}
.review-row{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,160px) minmax(0,1.2fr);align-items:center;gap:12px;padding:8px 10px;border-top:1px solid var(--ui-border)}
.review-row>div{display:grid;align-content:start;gap:5px;min-width:0}
.review-row>div>.el-button{justify-self:start}
.review-samples{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,225px),1fr));gap:12px}
.review-samples span{position:relative;display:inline-block;max-width:100%}
.review-samples img,.group-preview{display:block;max-width:100%;object-fit:contain}
.review-samples img{max-height:380px}
.group-preview{max-height:125px}
.review-samples i{position:absolute;border:2px solid var(--ui-danger);pointer-events:none}
.review-task-id{width:100%;padding:8px;border:1px solid var(--ui-border);border-radius:var(--ui-radius-control)}
.review-grouping{scroll-margin-top:92px}
.review-head{gap:12px}
.review-head strong{max-width:70%}
.review-evidence>.el-button + .el-button{margin-inline-start:0}
.impact-summary{display:flex;flex-wrap:wrap;gap:8px 16px}
.impact-summary>div{display:flex;gap:6px;white-space:nowrap}
.impact-summary dd{margin:0;font-weight:650}
.review-staged{margin-inline-end:10px;font-size:12px;color:var(--ui-text-secondary)}
.zip-scan-thumbnail{--media-frame:4 / 3}
@media(min-width:760px) and (max-width:1100px){
 .zip-label-confirm,.review-section{gap:6px}
 .review-steps{padding-bottom:5px}
 .review-workspace{grid-template-columns:minmax(0,1fr) 152px;gap:10px}
 .review-evidence{padding:10px}
 .review-summary>div{gap:6px;padding:6px 0}
 .review-mapping{min-width:602px}
 .review-mapping .counts-col{width:91px}
 .review-mapping .purpose-col{width:90px}
 .review-mapping .actions-col{width:113px}
 .review-mapping :is(td,th){padding-inline:6px}
 .review-row-actions{gap:6px}
 :global(.zip-vue-review.el-dialog){max-height:calc(100dvh - 24px)}
 :global(.zip-vue-review>.el-dialog__header){padding-block:12px}
 :global(.zip-vue-review>.el-dialog__body){padding-block:6px}
 :global(.zip-vue-review>.el-dialog__footer){padding-block:10px}
  .review-table-scroll{min-block-size:146px}
  .review-pager{padding-block:6px}
}
@media(max-width:759px){
 .review-workspace{grid-template-columns:minmax(0,1fr)}
 .review-evidence{grid-column:1;grid-row:1;position:static}
 .review-editor{grid-row:2}
 .review-summary{display:grid;grid-template-columns:repeat(auto-fit,minmax(132px,1fr));column-gap:16px}
}
@media(max-width:700px){.review-row{grid-template-columns:1fr}.review-actions{gap:5px}}
</style>
