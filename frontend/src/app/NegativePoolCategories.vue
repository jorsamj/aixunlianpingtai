<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref,watch} from 'vue';
import {ElMessage} from 'element-plus';
import {request} from './http';
import {readWorkspaceSession,useWorkspace,workspaceActorKey} from './main';
import type {PoolCategory} from '../types/negative-pool';

// Reuses the existing v61 negative-pool category owner (GET/POST/PATCH). The
// category list lives in the workbench parent so the member filter sees the same data.
interface PendingWrite{intentId:string;operation:'create'|'rename'|'enable'|'disable';targetId:string;targetName:string;submitted:{name?:string;enabled?:boolean};at:string;revision?:string}
interface CategoryReceipt extends PoolCategory {
  operation_id:string;operation_kind:string;project_id:string;action:string;previous_revision:string;negative_pool_revision:string;
}
const props=defineProps<{projectId:string;categories:PoolCategory[];loading:boolean;readError:string;revision:string}>();
const emit=defineEmits<{refresh:[]}>();
const saving=ref(false),writeError=ref('');
const workspace=useWorkspace();
const controller=new AbortController();
const pendingWrite=ref<PendingWrite|null>(null),journalError=ref('');
const journalKey=computed(()=>workspace.actorKey&&`negative-pool-category:v1:${encodeURIComponent(workspace.actorKey)}:${encodeURIComponent(props.projectId)}`);
const blocked=computed(()=>saving.value||props.loading||!!props.readError||!props.revision||!!journalError.value||!!pendingWrite.value);
const creating=ref(false),query=ref(''),statusFilter=ref(''),page=ref(1),pageSize=20;
const draftName=ref(''),editing=ref(''),editName=ref('');
const root=()=>`/api/v61/projects/${encodeURIComponent(props.projectId)}/negative-pool/categories`;
const categoryReceiptUrl=(id:string)=>`/api/v61/projects/${encodeURIComponent(props.projectId)}/negative-pool/category-operations/${encodeURIComponent(id)}`;
const enabledOf=(row:PoolCategory)=>row.enabled!==false&&row.enabled!==0;
// The v61 PATCH returns the stored row: SQLite keeps `enabled` as 1/0 and the repo
// type is boolean|number. A receipt is only accepted with an explicit, matching
// value; a missing/null field is never read as "enabled".
const confirmedEnabled=(value:PoolCategory['enabled'])=>(value===true||value===1)?true:(value===false||value===0)?false:null;
const definite=(status?:number)=>status===400||status===404||status===422;
const filtered=computed(()=>props.categories.filter(row=>
  (!statusFilter.value||(statusFilter.value==='enabled')===enabledOf(row))
  &&row.name.toLocaleLowerCase().includes(query.value.trim().toLocaleLowerCase())));
const visible=computed(()=>filtered.value.slice((page.value-1)*pageSize,page.value*pageSize));
watch([query,statusFilter],()=>{page.value=1});
watch(()=>filtered.value.length,total=>{page.value=Math.min(page.value,Math.max(1,Math.ceil(total/pageSize)))});
function readJournal(){
  try{
    const key=journalKey.value;
    pendingWrite.value=key?JSON.parse(localStorage.getItem(key)||'null'):null;
    journalError.value=key?'':'无法确认当前登录账号';
  }catch{journalError.value='无法读取分类写入记录，分类写入已暂停。'}
}
function onStorage(event:StorageEvent){if(!event.key||event.key===journalKey.value)readJournal()}
watch(journalKey,readJournal,{immediate:true});
onMounted(()=>window.addEventListener('storage',onStorage));
onBeforeUnmount(()=>{
  controller.abort();
  window.removeEventListener('storage',onStorage);
});
// A reload requested while the parent is already reading must not be dropped.
const pendingReload=ref(false);
function refresh(){
  if(props.loading){pendingReload.value=true;return}
  emit('refresh');
}
watch(()=>props.loading,(value:boolean)=>{
  if(value)return;
  if(pendingReload.value){pendingReload.value=false;emit('refresh')}
});
const pendingText=computed(()=>{
  const pending=pendingWrite.value;
  if(!pending)return '';
  const operation={create:'新增分类',rename:'改名',enable:'启用',disable:'停用'}[pending.operation];
  const submitted=[pending.submitted.name!==undefined?`name=${pending.submitted.name}`:'',pending.submitted.enabled!==undefined?`enabled=${pending.submitted.enabled}`:''].filter(Boolean).join('、');
  return `${operation} · ${pending.targetId?`${pending.targetName}（${pending.targetId}）`:`${pending.targetName}（尚未分配 ID）`} · 提交字段 ${submitted||'未提供'} · ${pending.at}`;
});
function acceptReceipt(record:PendingWrite,key:string,row:CategoryReceipt){
  if(!row||typeof row.id!=='string'||!row.id||row.operation_kind!=='negative_pool.category.v1'
      ||row.operation_id!==record.intentId||row.project_id!==props.projectId
      ||!record.revision||row.previous_revision!==record.revision
      ||row.negative_pool_revision!==String(BigInt(record.revision)+1n)
      ||row.action!==(record.operation==='create'?'create':'update')
      ||(record.targetId&&row.id!==record.targetId)
      ||(record.submitted.name!==undefined&&row.name!==record.submitted.name)
      ||(record.submitted.enabled!==undefined&&confirmedEnabled(row.enabled)!==record.submitted.enabled))
    throw new Error('回执未确认原操作和分类身份。');
  if(!clearJournal(record,key))return;
  if(record.operation==='create'){draftName.value='';creating.value=false}
  editing.value='';
  writeError.value='';
  ElMessage.success(record.operation==='create'?'已新增分类':'已更新分类');
  refresh();
}
function clearJournal(record:PendingWrite,key:string){
  if(key!==journalKey.value||controller.signal.aborted
      ||localStorage.getItem(key)!==JSON.stringify(record))return false;
  localStorage.removeItem(key);
  readJournal();
  return true;
}
async function verifyReceipt(){
  const record=pendingWrite.value,key=journalKey.value,actor=workspace.actorKey;
  if(saving.value||!record?.revision||!key)return;
  saving.value=true;
  writeError.value='';
  try{
    if(!actor||workspaceActorKey(await readWorkspaceSession(controller.signal))!==actor||key!==journalKey.value)return;
    const row=await request<CategoryReceipt>(categoryReceiptUrl(record.intentId),{
      signal:controller.signal,cache:'no-store',
    });
    acceptReceipt(record,key,row);
  }catch(cause){
    if(key===journalKey.value&&!controller.signal.aborted){
      const failure=cause as Error & {httpStatus?:number};
      writeError.value=failure.httpStatus===404?'尚未查到原操作回执，写入仍待核验。':failure.message;
    }
  }finally{saving.value=false}
}
async function write(pending:Omit<PendingWrite,'at'|'intentId'|'revision'>){
  if(blocked.value)return;
  const actor=workspace.actorKey,key=journalKey.value;
  saving.value=true;writeError.value='';
  const intentId=Array.from(crypto.getRandomValues(new Uint8Array(16)),byte=>byte.toString(16).padStart(2,'0')).join('');
  const record:PendingWrite={...pending,intentId,revision:props.revision,at:new Date().toLocaleString('zh-CN',{hour12:false,timeZone:'Asia/Shanghai'})};
  const encoded=JSON.stringify(record);
  const current=()=>key===journalKey.value&&!controller.signal.aborted;
  async function submit(){
    if(!current()||!actor||workspaceActorKey(await readWorkspaceSession(controller.signal))!==actor||!current())
      throw new Error('登录账号或项目已变化，请重新打开分类管理。');
    readJournal();
    if(pendingWrite.value||journalError.value)return;
    localStorage.setItem(key,encoded);
    pendingWrite.value=record;
    try{
      const row=await request<CategoryReceipt>(pending.targetId?`${root()}/${encodeURIComponent(pending.targetId)}`:root(),{
        method:pending.targetId?'PATCH':'POST',signal:controller.signal,
        body:JSON.stringify({...record.submitted,operation_id:intentId,expected_revision:record.revision}),
      });
      acceptReceipt(record,key,row);
    }catch(cause){
      const failure=cause as Error & {httpStatus?:number;outcome?:string;code?:string};
      if(failure.outcome!=='UNKNOWN'&&(definite(failure.httpStatus)||failure.code==='CATEGORY_REVISION_CHANGED')){
        clearJournal(record,key);
        if(failure.code==='CATEGORY_REVISION_CHANGED'&&current())refresh();
      }
      if(current())writeError.value=failure.message;
    }
  }
  try{
    if(navigator.locks)await navigator.locks.request(key,{signal:controller.signal},submit);
    else await submit();
  }catch(cause){
    if(current()){readJournal();writeError.value=(cause as Error).message}
  }finally{saving.value=false}
}
function create(){
  const name=draftName.value.trim();
  if(!name||saving.value)return;
  void write({operation:'create',targetId:'',targetName:name,submitted:{name}});
}
function patch(row:PoolCategory,body:{name?:string;enabled?:boolean}){
  if(saving.value)return;
  const operation:'rename'|'enable'|'disable'=body.name!==undefined?'rename':body.enabled?'enable':'disable';
  void write({operation,targetId:row.id,targetName:row.name,
      submitted:body});
}
function startEdit(row:PoolCategory){editing.value=row.id;editName.value=row.name}
function saveEdit(row:PoolCategory){
  const name=editName.value.trim();
  if(!name||name===row.name){editing.value='';return}
  patch(row,{name});
}</script>

<template>
 <section class="pool-categories" aria-label="分类列表">
  <el-alert v-if="writeError" :title="writeError" type="error" :closable="false"/>
  <el-alert v-if="readError" :title="`分类读取失败：${readError}`" type="warning" :closable="false"/>
  <el-alert v-if="journalError" :title="journalError" type="warning" :closable="false"/>
  <p v-if="pendingWrite" class="pool-category-pending" role="alert">待核验写入 · {{pendingText}}。列表刷新仅供查看，分类写入已暂停。
    <el-button v-if="pendingWrite.revision" link type="primary" :loading="saving" @click="verifyReceipt">查原操作回执</el-button>
  </p>
  <p v-else-if="!revision&&!loading&&!readError" class="pool-category-note">当前接口未提供可核验回执，分类写入不可用。</p>
  <p v-if="readError&&!categories.length" class="pool-category-note">读取失败，当前没有可信分类列表。</p>
  <p v-else-if="readError" class="pool-category-note">读取失败，下方为上次成功读取的分类状态。</p>
  <div class="pool-category-create">
    <el-input v-model="query" aria-label="搜索分类" placeholder="搜索分类" clearable/>
    <el-select v-model="statusFilter" aria-label="分类状态" placeholder="全部状态" class="category-status">
      <el-option value="" label="全部状态"/><el-option value="enabled" label="已启用"/><el-option value="disabled" label="已停用"/>
    </el-select>
    <el-button :loading="loading" :disabled="saving" @click="refresh">刷新</el-button>
    <el-button type="primary" :disabled="blocked" @click="creating=true">新增分类</el-button>
  </div>
  <el-dialog align-center v-model="creating" append-to-body title="新增分类" width="440px" :close-on-click-modal="false">
    <form @submit.prevent="create">
      <el-input v-model="draftName" aria-label="新分类名称" placeholder="新分类名称（1–100 字）" maxlength="100" :disabled="blocked"/>
      <el-alert v-if="writeError" :title="writeError" type="error" :closable="false"/>
      <div class="pool-category-create">
        <el-button @click="creating=false">取消</el-button>
        <el-button native-type="submit" type="primary" :loading="saving" :disabled="!draftName.trim()||blocked">保存分类</el-button>
      </div>
    </form>
  </el-dialog>
  <el-table :data="visible" row-key="id" size="small" :empty-text="categories.length?'没有匹配的分类':'暂无负样本分类'" max-height="min(52vh, 520px)">
    <el-table-column label="分类" min-width="170">
      <template #default="{row}">
        <el-input v-if="editing===row.id" v-model="editName" aria-label="分类名称" maxlength="100" :disabled="saving" @keyup.enter="saveEdit(row)"/>
        <strong v-else class="workspace-ellipsis" :title="row.name">{{row.name}}</strong>
      </template>
    </el-table-column>
    <el-table-column label="引用素材" width="100"><template #default="{row}">{{typeof row.material_count==='number'?row.material_count:'未提供'}}</template></el-table-column>
    <el-table-column label="状态" width="90"><template #default="{row}"><el-tag :type="enabledOf(row)?'success':'info'" effect="plain" size="small">{{enabledOf(row)?'启用':'停用'}}</el-tag></template></el-table-column>
    <el-table-column label="操作" width="180">
      <template #default="{row}">
        <el-button v-if="editing===row.id" link :loading="saving" :disabled="blocked" @click="saveEdit(row)">保存</el-button>
        <el-button v-else link :disabled="blocked" @click="startEdit(row)">改名</el-button>
        <el-button v-if="editing===row.id" link :disabled="saving" @click="editing=''">取消</el-button>
        <el-popconfirm v-if="enabledOf(row)" title="停用此分类？已有引用保留。" confirm-button-text="确认停用" cancel-button-text="取消" @confirm="patch(row,{enabled:false})">
          <template #reference><el-button link :disabled="blocked">停用</el-button></template>
        </el-popconfirm>
        <el-button v-else link :disabled="blocked" @click="patch(row,{enabled:true})">启用</el-button>
      </template>
    </el-table-column>
  </el-table>
  <el-pagination v-model:current-page="page" :page-size="pageSize" :total="filtered.length" layout="total, prev, pager, next"/>
 </section>
</template>

<style scoped>
.pool-categories{min-width:0}
.pool-categories :deep(.el-pagination){margin-top:10px}
.pool-category-create{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:10px 0}
.pool-category-create .el-input{width:min(100%,260px)}
.category-status{width:130px}
.pool-category-create .el-button--primary{margin-inline-start:auto}
.pool-category-note{margin:8px 0 0;font-size:12px;color:var(--workspace-muted,#52525b)}
.pool-category-pending{margin:8px 0 0;font-size:12px;color:var(--el-color-warning)}
</style>
