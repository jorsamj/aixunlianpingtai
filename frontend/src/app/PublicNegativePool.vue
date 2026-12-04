<script setup lang="ts">
import {computed,onBeforeUnmount,ref} from 'vue';
import {useWorkspace} from './main';
import MaterialPreview from '../components/MaterialPreview.vue';
import type {MaterialRow} from '../types/materials';
import {request} from './http';

type Category={id:string;name:string;enabled:boolean};
type PoolRow=MaterialRow&{negative_pool?:{categories?:Category[];review_status?:string}};
type Packet={operation_kind:'negative_pool.members.v2';operation_id:string;expected_revision:string;action:'add'|'remove'|'set';image_ids:string[];category_ids:string[];categories_only:boolean};
type Receipt={project_id:string;operation_id:string;operation_kind:string;action:string;affected:number;negative_pool_revision:string};
const {projectId}=defineProps<{projectId:string}>();
const project=encodeURIComponent(projectId),account=useWorkspace().username;
const base=`/api/v61/projects/${project}/negative-pool`;
const key=account?'public-negative-pool:'+JSON.stringify([account,projectId]):'';
const controller=new AbortController();
onBeforeUnmount(()=>controller.abort());
const categories=ref<Category[]>([]),rows=ref<PoolRow[]>([]),selected=ref<string[]>([]),assigned=ref<string[]>([]);
const page=ref(1),total=ref(0),revision=ref('0'),query=ref(''),category=ref(''),review=ref(''),catalog=ref(false);
const editing=ref(''),categoryName=ref(''),busy=ref(false),error=ref(''),message=ref(''),pending=ref<Packet|null>(null);
const confirmation=ref<Packet['action']|null>(null);
const visibleNames=computed(()=>rows.value.filter(row=>selected.value.includes(row.id)).map(row=>row.filename));
try{if(key)pending.value=JSON.parse(sessionStorage.getItem(key)||'null')}catch{}
async function run(action:()=>Promise<void>){
 if(busy.value)return;
 busy.value=true;error.value='';message.value='';
 try{await action()}catch(cause){if(!controller.signal.aborted)error.value=(cause as Error).message}
 finally{busy.value=false}
}
async function fetchCategories(){
 categories.value=(await request<{items:Category[]}>(base+'/categories',{signal:controller.signal})).items;
}
async function fetchRows(){
 const q=new URLSearchParams({reader_view:'true',page:String(page.value),page_size:'48',query:query.value});
 if(!catalog.value&&category.value)q.set('category_id',category.value);
 if(!catalog.value&&review.value)q.set('review_status',review.value);
 const result=await request<{project_id:string;items:PoolRow[];total:number;negative_pool_revision?:string}>(
   (catalog.value?`/api/v61/projects/${project}/materials`:base)+'?'+q,{signal:controller.signal});
 if(result.project_id!==projectId)throw new Error('素材项目不一致');
 rows.value=result.items;total.value=result.total;
 if(result.negative_pool_revision)revision.value=result.negative_pool_revision;
 else {
  const current=await request<{project_id:string;negative_pool_revision:string}>(base+'?reader_view=true&page=1&page_size=1',{signal:controller.signal});
  if(current.project_id!==projectId)throw new Error('负样本池项目不一致');
  revision.value=current.negative_pool_revision;
 }
}
function browse(pageNumber?:number){
 void run(async()=>{
  if(pageNumber===undefined)selected.value=[];
  page.value=pageNumber??1;await fetchRows();
 });
}
function operationId(){return Array.from(crypto.getRandomValues(new Uint8Array(16)),byte=>byte.toString(16).padStart(2,'0')).join('')}
function journal(packet:Packet|null){
 if(!key)throw new Error('无法确认当前登录账号，不能保存公共池操作回执');
 if(packet)sessionStorage.setItem(key,JSON.stringify(packet));
 else sessionStorage.removeItem(key);
 pending.value=packet;
}
async function accept(result:Receipt,packet:Packet){
 if(result.project_id!==projectId||result.operation_id!==packet.operation_id||result.operation_kind!=='negative_pool.members.v2'||result.action!==packet.action||!/^\d+$/.test(result.negative_pool_revision))
  throw new Error('回执身份异常，结果待确认');
 journal(null);
 if(controller.signal.aborted)return;
 await fetchRows();
 selected.value=[];
 message.value='操作已核实';
}
function execute(){
 const action=confirmation.value;
 if(!action||pending.value||!selected.value.length)return;
 void run(async()=>{
  const packet:Packet={operation_kind:'negative_pool.members.v2',action,image_ids:[...selected.value],expected_revision:revision.value,operation_id:operationId(),
    categories_only:action==='set',category_ids:action==='remove'?[]:[...assigned.value]};
  journal(packet);confirmation.value=null;
  let result:Receipt;
  try{result=await request<Receipt>(base+'/members',{method:'POST',body:JSON.stringify(packet)});}
  catch(cause){
   if([400,401,403,409,422].includes(Number((cause as {httpStatus?:number}).httpStatus)))journal(null);
   throw cause;
  }
  await accept(result,packet);
 });
}
function recover(){
 const packet=pending.value;
 if(packet)void run(async()=>accept(await request<Receipt>(base+'/operations/'+encodeURIComponent(packet.operation_id)+'?operation_kind=negative_pool.members.v2',{signal:controller.signal}),packet));
}
function saveCategory(){
 if(!categoryName.value.trim())return;
 void run(async()=>{
  await request(base+'/categories'+(editing.value?'/'+encodeURIComponent(editing.value):''),{
   method:editing.value?'PATCH':'POST',body:JSON.stringify({name:categoryName.value.trim()}),
  });
  editing.value='';categoryName.value='';
  await fetchCategories();await fetchRows();
 });
}
void run(async()=>{await fetchCategories();await fetchRows()});
const reviewName:Record<string,string>={confirmed_empty:'已确认无目标',annotated:'已标注',unannotated:'未标注',partial:'范围不完整',stale:'待复核',needs_review:'待审核'};
</script>

<template>
 <section class="project-pool">
  <header aria-label="负样本池导航"><router-link :to="{name:'materials',params:{projectId}}">返回素材库</router-link>
   <router-link :to="{name:'algorithm-negative-pool',params:{projectId}}">算法负样本池</router-link></header>
  <p>分类用于管理素材。训练角色按当前任务的正式 GT 和确认凭证核验。</p>
  <el-alert v-if="error" :title="error" type="error" :closable="false"/>
  <p v-if="message" role="status">{{message}}</p>
  <div v-if="pending"><el-button :disabled="busy" @click="recover">查询待确认操作回执</el-button></div>
  <form class="pool-query material-pool-controls" @submit.prevent="browse()">
   <el-select v-model="catalog" aria-label="浏览范围" @change="browse()"><el-option :value="false" label="公共池"/><el-option :value="true" label="从素材库选择入池"/></el-select>
   <el-input v-model="query" aria-label="搜索素材" placeholder="搜索素材名称"/>
   <el-select v-if="!catalog" v-model="category" aria-label="分类筛选"><el-option value="" label="全部分类"/><el-option v-for="row in categories" :key="row.id" :value="row.id" :label="row.name"/></el-select>
   <el-select v-if="!catalog" v-model="review" aria-label="审核状态"><el-option value="" label="全部状态"/><el-option value="confirmed_empty" label="已确认无目标"/><el-option value="annotated" label="已标注"/><el-option value="unannotated" label="未标注"/><el-option value="stale" label="待复核"/></el-select>
   <el-button type="primary" native-type="submit" :disabled="busy">查询</el-button>
  </form>
  <details class="material-pool-controls"><summary>维护分类</summary>
   <form @submit.prevent="saveCategory">
    <el-select v-model="editing" aria-label="编辑分类" @change="categoryName=categories.find(row=>row.id===editing)?.name||''">
     <el-option value="" label="新建分类"/><el-option v-for="row in categories" :key="row.id" :label="row.name" :value="row.id"/>
    </el-select>
    <el-input v-model="categoryName" aria-label="分类名称" placeholder="分类名称"/>
    <el-button native-type="submit" :disabled="busy||!!pending">保存分类</el-button>
   </form>
  </details>
  <div class="pool-tools pool-selection material-pool-controls">
   <strong>已选 {{selected.length}} 张</strong>
   <el-button :disabled="busy || !selected.length" @click="selected=[]">清除选择</el-button>
   <el-select v-model="assigned" multiple collapse-tags aria-label="操作分类" placeholder="选择要设置的分类">
    <el-option v-for="row in categories.filter(row=>row.enabled)" :key="row.id" :label="row.name" :value="row.id"/>
   </el-select>
   <el-button v-if="catalog" :disabled="busy||!!pending||!selected.length" @click="confirmation='add'">加入公共池</el-button>
   <template v-else><el-button :disabled="busy||!!pending||!selected.length" @click="confirmation='set'">替换所选素材分类</el-button><el-button type="danger" plain :disabled="busy||!!pending||!selected.length" @click="confirmation='remove'">移出公共池</el-button></template>
  </div>
  <el-checkbox-group v-model="selected" :max="200">
   <div v-loading="busy" class="pool-grid material-pool-gallery">
    <article v-for="row in rows" :key="row.id" :class="{selectedMember:selected.includes(row.id)}">
     <MaterialPreview framed :image="row" :project-id="projectId" :boxes="row.annotation_preview"/>
     <el-checkbox :value="row.id">{{row.filename}}</el-checkbox>
     <p><el-tag size="small" effect="plain">{{reviewName[row.negative_pool?.review_status||row.annotation_state||'']||'状态待核验'}}</el-tag> {{row.negative_pool?.categories?.map(c=>c.name).join('、')||'未分类'}}</p>
    </article>
   </div>
  </el-checkbox-group>
  <el-empty v-if="!busy&&!rows.length" description="当前条件下没有素材"/>
  <div class="pool-tools"><el-button :disabled="busy||page<=1" @click="browse(page-1)">上一页</el-button><span>第 {{page}} 页 · 共 {{total}} 张</span><el-button :disabled="busy||page*48>=total" @click="browse(page+1)">下一页</el-button></div>
  <el-dialog :model-value="!!confirmation" title="确认公共池操作" @close="confirmation=null"><p>已选 {{selected.length}} 张<span v-if="selected.length>visibleNames.length">，其中 {{selected.length-visibleNames.length}} 张来自其他页</span>。</p><p v-if="visibleNames.length">{{visibleNames.join('、')}}</p><p v-if="confirmation==='set'">当前选择的分类将替换这些素材的原分类。</p><template #footer><el-button @click="confirmation=null">取消</el-button><el-button :type="confirmation==='remove'?'danger':'primary'" @click="execute">确认</el-button></template></el-dialog>
 </section>
</template>
<style scoped>
.project-pool{min-width:0}.project-pool header,.project-pool form,.pool-tools{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:12px 0}.project-pool :deep(.el-input),.project-pool :deep(.el-select){width:190px}.pool-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(185px,1fr));gap:12px}.pool-grid article{border:1px solid var(--ui-border,#e2e8f0);border-radius:8px;padding:8px;min-width:0;overflow-wrap:anywhere}
.pool-query,.pool-selection{padding:10px 12px;background:var(--workspace-surface,#fff);border:1px solid var(--ui-border,#e2e8f0);border-radius:8px}
.pool-grid article.selectedMember{border-color:var(--ui-primary,#2563eb);background:var(--ui-primary-soft,#eff6ff)}
.pool-grid article p{margin:5px 0;font-size:12px}.pool-grid :deep(.el-checkbox__label){white-space:normal;overflow-wrap:anywhere}
.pool-selection{background:var(--workspace-surface);gap:var(--ui-space-2)}
.pool-selection strong{color:var(--ui-primary-strong)}
.pool-selection :deep(.el-button),.pool-query :deep(.el-button){margin:0}
.pool-query :deep(.el-input){flex:1;min-width:min(180px,100%)}
.pool-grid article{background:var(--workspace-surface)}
</style>
