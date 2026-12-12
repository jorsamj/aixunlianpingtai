<script setup lang="ts">
import {computed,onMounted,ref,shallowRef,watch} from 'vue';
import type {ZipImportRuntime,ZipImportSnapshotJob,ZipReviewBox,ZipReviewSample,ZipReviewSnapshot} from '../../../static/modules/zip-import-runtime.js';
import NegativeCategorySelect from '../components/NegativeCategorySelect.vue';

const props=defineProps<{job:ZipImportSnapshotJob;runtime:ZipImportRuntime;projectId:string}>();
const emit=defineEmits<{close:[];accepted:[]}>();
const draft=shallowRef<ZipReviewSnapshot|null>(null);
const loading=ref(true),submitting=ref(false),error=ref(''),confirming=ref(false);
const query=ref(''),search=ref(''),page=ref(1),pageSize=ref(10);
type Editor={key:string;kind:'label'|'class'|'group'|'sample'};
const selected=ref<string[]>([]),editor=ref<Editor|null>(null),editorInput=ref(''),editorError=ref('');
const bulkLabel=ref('');
const sampleClass=ref(''),sampleName=ref(''),samples=ref<ZipReviewSample[]>([]),sampleError=ref('');
const sampleLoading=ref(false);
let previewRequest=0;
const id=props.job.id;
const base=`/api/v19/projects/${encodeURIComponent(props.projectId)}/import/jobs/${encodeURIComponent(id)}`;
const purposeNames:Record<string,string>={MISSING_SIDECAR:'缺失 TXT',EMPTY_SIDECAR:'空 TXT',INVALID_ANNOTATION:'标注损坏'};
const classPurpose=(key:string)=>draft.value?.classPurposes[key]?.purpose||'positive';
const groupPurpose=(key:string)=>draft.value?.groupPurposes[key]?.purpose||'unclassified';
const filtered=computed(()=>{
  const needle=query.value.toLowerCase();
  return draft.value?.rows.filter(row=>row.name.toLowerCase().includes(needle)||row.classId.toLowerCase().includes(needle))||[];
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
const unresolved=computed(()=>draft.value?.rows.filter(row=>classPurpose(row.classId)==='negative'
  ? !draft.value?.classPurposes[row.classId]?.category_id : !draft.value?.mapping[row.classId]).length||0);
const missingCategory=computed(()=>Object.values(draft.value?.groupPurposes||{}).some(rule=>rule.purpose==='negative'&&!rule.category_id));
const canConfirm=computed(()=>!!draft.value&&!loading.value&&!submitting.value&&!draft.value.pending&&!draft.value.conflict
  &&!unresolved.value&&!missingCategory.value&&(!draft.value.folderRequired||draft.value.folders?.total!=null&&!draft.value.folders.error));
watch(pageSize,()=>{page.value=1});
function sync(){draft.value=props.runtime.reviewSnapshot(id)}
function edit(work:()=>void){work();sync();confirming.value=false}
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
  if(!canConfirm.value)return;
  submitting.value=true;error.value='';
  try{
    const receipt=await props.runtime.confirmLabels(id);
    if(receipt)emit('accepted');
    else {submitting.value=false;await verify()}
  }catch(cause){sync();error.value=(cause as Error).message}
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
onMounted(async()=>{
  await load();
  const first=draft.value?.rows[0];
  if(first)void preview(first.classId,first.name);
});
</script>

<template>
 <el-dialog :model-value="true" title="ZIP 导入确认" align-center width="min(1180px, calc(100vw - 32px))"
   class="zip-vue-review" :close-on-click-modal="false" :close-on-press-escape="!submitting" :show-close="!submitting" @close="emit('close')">
  <section class="zip-label-confirm" :data-review-key="id">
   <header class="review-head"><strong>{{job.file_name||id}}</strong><small>任务 {{id}}</small></header>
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
      <details open><summary>解析摘要</summary>
    <dl class="review-summary"><div><dt>有效图片</dt><dd>{{draft.imageCount??'待核验'}}</dd></div><div><dt>原始类别</dt><dd>{{draft.rows.length}}</dd></div><div><dt>待确认类别</dt><dd>{{unresolved}}</dd></div></dl>
       <p v-if="draft.folders?.total!=null">目录 {{draft.folders.total}} 个</p>
       <p v-if="confirming">确认范围以当前任务的映射和用途为准。</p>
      </details>
     </aside>
     <main class="review-editor">
    <template v-if="!confirming">
     <section v-if="draft.rows.length" class="review-section">
      <h3>标签统一</h3>
      <section v-if="sampleClass" class="review-section" aria-label="原图与标注">
       <div class="review-actions"><strong>{{sampleName}} · 原始标注</strong><el-button link @click="sampleClass=''">收起</el-button></div>
       <p v-if="sampleError" role="alert">{{sampleError}}</p>
       <p v-else-if="sampleLoading" role="status">正在读取样本</p>
       <p v-else-if="!samples.length" role="status">当前类别没有可预览的样本</p>
       <div class="review-samples"><article v-for="item in samples" :key="item.preview_url">
        <a :href="item.preview_url" target="_blank" rel="noopener"><span><img :src="item.preview_url" :alt="item.filename||'原图'">
         <i v-for="(box,index) in (item.bboxes||[item.bbox]).filter(Boolean).slice(0,256)" :key="index" :style="overlay(box!)"/></span></a>
        <small>{{item.filename}}</small>
       </article></div>
      </section>
      <form class="review-actions" @submit.prevent="query=search.trim();page=1">
       <el-input v-model="search" aria-label="搜索原始标签" placeholder="搜索原始标签或类别 ID" clearable @clear="query='';page=1"/>
       <el-button native-type="submit">搜索</el-button><el-button @click="edit(()=>runtime.previewOriginalLabels(id))">一键使用原始标签</el-button>
      </form>
      <details><summary>批量操作</summary>
       <div class="review-actions review-bulk">
        <el-select-v2 v-model="bulkLabel" filterable aria-label="批量匹配平台标签" placeholder="选择平台标签" :options="labelOptions"/>
        <el-button :disabled="!bulkLabel||!selected.some(key=>classPurpose(key)==='positive')" @click="applyBulkLabel">映射选中正样本</el-button>
        <el-button v-if="draft.modern" :disabled="!selected.length" @click="edit(()=>{for(const key of selected)runtime.setZipPurpose(id,key,'class','negative');selected=[]})">将选中项设为负样本</el-button>
       </div>
      </details>
      <div class="review-row review-row-heading" :class="{'review-row-legacy':!draft.modern}"><span>原始类别</span><span v-if="draft.modern">素材用途</span><span>目标标签／分类</span></div>
      <article v-for="row in rows" :key="row.classId" class="review-row" :class="{'review-row-legacy':!draft.modern}" data-zip-class :data-source-name="row.name">
       <div class="review-source">
        <label><input v-model="selected" type="checkbox" :value="row.classId" aria-label="批量选择"><strong :title="row.name">{{row.name}}</strong></label>
        <small>ID {{row.classId}} · {{row.imageCount}} 张 · {{row.boxCount}} 框</small>
        <el-button link @click="preview(row.classId,row.name)">查看原图与框</el-button>
       </div>
       <select v-if="draft.modern" aria-label="原始类别用途" :value="classPurpose(row.classId)" @change="edit(()=>runtime.setZipPurpose(id,row.classId,'class',value($event)))">
        <option value="positive">正样本</option><option value="negative">负样本</option>
       </select>
       <div v-if="classPurpose(row.classId)==='negative'">
        <NegativeCategorySelect label="负样本分类" placeholder="选择负样本分类" assign :categories="draft.categories"
          :model-value="draft.classPurposes[row.classId]?.category_id||''"
          @update:model-value="code=>edit(()=>runtime.setZipPurposeCategory(id,row.classId,'class',code))"/>
        <el-button link :disabled="submitting" @click="openEditor(row.classId,'class')">新建负样本分类</el-button>
       </div>
       <div v-else>
        <el-select-v2 data-zip-target aria-label="匹配平台标签" placeholder="选择平台标签" filterable clearable
          value-on-clear="" :options="optionsFor(row.classId)" :model-value="draft.mapping[row.classId]||''"
          @update:model-value="(code:string)=>edit(()=>runtime.setLabelMapping(id,row.classId,code))"/>
        <div class="review-actions">
         <el-button link @click="edit(()=>runtime.useSourceLabel(id,row.classId))">使用原标签</el-button>
         <el-button link @click="openEditor(row.classId,'label')">新建平台标签</el-button>
        </div>
        <small v-if="draft.pendingCreate[row.classId]" role="status">确认导入时将新建 {{draft.pendingCreate[row.classId]}}</small>
       </div>
      </article>
      <nav class="review-actions" aria-label="ZIP 外部标签映射分页">
       <label>每页条数 <select v-model.number="pageSize" aria-label="每页条数"><option :value="10">10</option><option :value="25">25</option><option :value="50">50</option></select></label>
       <el-button :disabled="page<=1" @click="page--">上一页</el-button><span>{{page}} / {{pageCount}}</span><el-button :disabled="page>=pageCount" @click="page++">下一页</el-button>
      </nav>
     </section>
     <section v-if="draft.folderRequired" class="review-section">
      <h3>{{draft.modern?'文件夹归集与无标注图片':'文件夹归集'}}</h3>
      <el-alert v-if="draft.folders?.error" :title="draft.folders.error" type="error"><el-button @click="load(draft.folders?.offset)">重试</el-button></el-alert>
      <template v-if="draft.modern">
       <p v-if="!groups.length&&!loading">当前页没有无标注分组。</p>
       <article v-for="{folder,group} in groups" :key="group.group_id" class="review-row" data-zip-unannotated-group>
        <div><strong>{{folder.folder_path==='.'?'ZIP 根目录':folder.folder_path}}</strong><small>{{purposeNames[group.state]||group.state}} · {{group.image_count}} 张</small>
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
       <strong>{{folder.folder_path}}</strong>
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
     <p>任务 {{id}} 将按已确认的类别映射及用途提交。有标注素材保留经映射的原始框，无标注素材按所选用途处理。</p>
     <ul class="review-plan"><li v-for="row in draft.rows" :key="row.classId">{{row.name}} → {{classPurpose(row.classId)==='negative'?'负样本':draft.mapping[row.classId]}}</li></ul>
    </section>
     </main>
    </div>
   </template>
  </section>
  <template #footer>
   <el-button :disabled="submitting" aria-label="关闭窗口" @click="emit('close')">稍后处理</el-button>
   <el-button v-if="confirming" :disabled="submitting" @click="confirming=false">返回映射</el-button>
   <el-button v-if="!confirming" type="primary" :disabled="!canConfirm" @click="confirming=true">核对导入范围</el-button>
   <el-button v-else type="primary" data-zip-confirm-button :disabled="!canConfirm" :loading="submitting" @click="submit">确认用途并导入</el-button>
  </template>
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
.zip-label-confirm{display:grid;gap:12px;max-height:min(70dvh,680px);overflow:auto;padding:0 3px}
.review-head,.review-actions{display:flex;align-items:center;flex-wrap:wrap;gap:8px}
.review-head small,.review-row small{color:var(--ui-text-secondary);overflow-wrap:anywhere}
.review-head strong{overflow-wrap:anywhere;font-size:16px}
.review-steps{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px;margin:0;padding:0 0 8px;border-bottom:1px solid var(--ui-border);list-style:none}
.review-steps li{display:flex;align-items:center;gap:5px;min-width:0;font-size:12px;color:var(--ui-text-secondary)}
.review-steps span{display:grid;place-items:center;flex:0 0 20px;height:20px;border-radius:50%;background:var(--ui-bg)}
.review-steps li[aria-current=step]{color:var(--ui-primary-strong);font-weight:650}
.review-head,.review-steps{position:sticky;top:0;z-index:2;background:var(--ui-surface)}
.review-head{min-height:34px}
.review-steps{top:34px}
.review-workspace{display:grid;grid-template-columns:minmax(0,1fr) minmax(190px,24%);gap:16px;align-items:start}
.review-editor{grid-column:1;grid-row:1;min-width:0}
.review-evidence{grid-column:2;grid-row:1;position:sticky;top:84px;border:1px solid var(--ui-border);border-radius:var(--ui-radius-control);padding:12px}
.review-evidence summary{cursor:pointer;font-weight:600;margin-bottom:8px}
.review-evidence p{font-size:12px;color:var(--ui-text-secondary);margin:8px 0 0}
.review-summary{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin:0}
.review-summary>div{background:var(--ui-bg);border:1px solid var(--ui-border);border-radius:var(--ui-radius-control);padding:8px 5px}
.review-summary dt{font-size:12px}.review-summary dd{margin:0;font-weight:650}
.review-section{display:grid;gap:8px;min-width:0}.review-section h3{margin:0;font-size:15px}
.review-actions .el-input{width:min(280px,100%)}
.review-row{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,155px) minmax(0,1.2fr);align-items:start;gap:12px;padding:8px 10px;border-top:1px solid var(--ui-border);overflow-wrap:anywhere}
.review-row-legacy{grid-template-columns:minmax(0,1fr) minmax(0,1.2fr)}
.review-row-heading{background:var(--ui-bg);font-weight:600}
.review-row>.el-button,.review-row>div>.el-button{justify-self:start}
.review-actions>.el-button{margin-inline-start:0}
.review-bulk{padding:8px 0}.review-bulk .el-select{width:200px}
.review-row>div{display:grid;align-content:start;gap:5px;min-width:0}
.review-source label{display:flex;align-items:baseline;gap:8px}.review-source input{margin:0}
.review-source strong{overflow-wrap:anywhere}
.review-source small,.review-source>.el-button{margin-inline-start:21px}
.review-row :deep(.el-select__wrapper){min-height:34px}
select{max-width:100%;min-height:34px;color:var(--ui-text);background:var(--ui-surface);border:1px solid var(--ui-border);border-radius:var(--ui-radius-control);padding-inline:8px}
.review-samples{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px}
.review-samples span{position:relative;display:inline-block;max-width:100%}
.review-samples img,.group-preview{display:block;max-width:100%;max-height:150px;object-fit:contain}
.review-samples i{position:absolute;border:2px solid var(--ui-danger);pointer-events:none}
.review-plan{margin:0;padding-inline-start:1.3rem}
@media(max-width:700px){.review-workspace{display:flex;flex-direction:column;gap:10px}.review-editor,.review-evidence{width:100%;min-width:0}.review-evidence{position:static}.zip-label-confirm{max-height:62dvh}.review-row{grid-template-columns:1fr}.review-actions{gap:5px}}
</style>
