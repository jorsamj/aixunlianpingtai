<script setup lang="ts">
import {onBeforeUnmount,ref,onMounted} from 'vue';
import {request} from '../app/http';
import {retryVersionCleanup,type VersionOperation} from '../api/algorithm-lifecycle';
import {browseError} from '../api/model-browse';

const props=defineProps<{projectId:string;algorithmId:string;algorithmName:string;mode:'deletion'|'history'}>();
const emit=defineEmits<{close:[]}>();
const scope=new AbortController();
onBeforeUnmount(()=>scope.abort());
const base=`/api/v12/projects/${encodeURIComponent(props.projectId)}/algorithms/${encodeURIComponent(props.algorithmId)}`;
type Identity={project_id:string;algorithm_id:string};
type Admission=Identity&{allowed:boolean;code:string;message:string;version_count?:number;current_version_id?:string;version_operation_count?:number};
type Row={id:string;action:VersionOperation['action'];deleted_version_id:string;from_version_id?:string;to_version_id?:string;cleanup_status:VersionOperation['cleanup_status'];created_at?:string};
const admission=ref<Admission>(), rows=ref<Row[]>([]),offset=ref(0),total=ref(0),busy=ref(false),error=ref(''),notice=ref('');
const awaitingProof=ref(false);
const size=20;
const status:Record<string,string>={cleanup_completed:'清理完成',cleanup_pending:'待清理',cleanup_failed:'清理失败'};
function verify(value:Identity){
  if(value.project_id!==props.projectId||value.algorithm_id!==props.algorithmId)throw new Error('算法响应身份不一致');
}
async function load(start=0){
  if(busy.value)return;
  error.value='';busy.value=true;
  try{
    if(props.mode==='deletion'){
      const value=await request<Admission>(base+'/deletion-preflight',{signal:scope.signal});
      verify(value);admission.value=value;
    }else{
      const value=await request<Identity&{items:Row[];total:number}>(base+'/version-operations?'+new URLSearchParams({offset:String(start),limit:String(size)}),{signal:scope.signal});
      verify(value);
      if(!Array.isArray(value.items)||value.items.length>size||value.items.some(row=>!row.id))throw new Error('版本操作回执分页无效');
      rows.value=value.items;total.value=value.total;offset.value=start;
      awaitingProof.value=false;
    }
  }catch(cause){if(!scope.signal.aborted)error.value=browseError(cause)}
  finally{busy.value=false}
}
async function retry(row:Row){
  if(busy.value||awaitingProof.value||!['cleanup_pending','cleanup_failed'].includes(row.cleanup_status))return;
  if(!window.confirm(`确认按原回执重试版本 ${row.deleted_version_id} 的产物清理？`))return;
  error.value='';notice.value='';busy.value=true;
  try{
    const receipt=await retryVersionCleanup(props.projectId,{...row,algorithm_id:props.algorithmId,operation_id:row.id});
    if(scope.signal.aborted)return;
    notice.value=status[receipt.cleanup_status]||'清理回执待核验';
    if(receipt.cleanup_errors?.length)error.value=receipt.cleanup_errors.map(item=>browseError(new Error(item))).join('；');
    rows.value=rows.value.map(item=>item.id===row.id?{...item,cleanup_status:receipt.cleanup_status}:item);
  }catch(cause){if(!scope.signal.aborted){awaitingProof.value=true;error.value='清理结果待核验。'+browseError(cause)}}
  finally{busy.value=false}
}
onMounted(()=>void load());
</script>

<template>
 <el-dialog align-center :model-value="true" :title="mode==='deletion'?'删除算法检查':'版本操作历史'" width="min(860px,94vw)"
  :close-on-click-modal="false" :show-close="!busy" :close-on-press-escape="!busy" @close="emit('close')">
  <div class="catalog-ops">
   <header class="catalog-ops-identity">
    <div class="catalog-ops-heading"><span class="catalog-ops-kicker">算法身份</span><strong>{{algorithmName||'未命名算法'}}</strong><code>{{algorithmId}}</code></div>
    <p class="catalog-ops-hint">{{mode==='history'?'只读查看版本回退、退役记录与产物清理回执。':'只读检查算法删除条件；未满足的证据与阻断项不会被执行。'}}</p>
   </header>
   <el-alert v-if="error" :title="error" type="error" :closable="false"/>
   <p v-if="notice" role="status" class="catalog-ops-notice">{{notice}}</p>
   <template v-if="mode==='deletion'&&admission">
    <el-alert type="warning" :title="admission.message" :closable="false"/>
    <dl v-if="admission.version_count!==undefined" class="catalog-ops-facts">
     <div><dt>模型版本</dt><dd>{{admission.version_count}}</dd></div>
     <div><dt>版本历史</dt><dd>{{admission.version_operation_count}}</dd></div>
     <div><dt>当前版本</dt><dd>{{admission.current_version_id||'无'}}</dd></div>
    </dl>
   </template>
   <el-table v-if="mode==='history'" class="catalog-ops-table" v-loading="busy" :data="rows" row-key="id" empty-text="暂无版本操作记录" max-height="380">
    <el-table-column label="操作" min-width="150"><template #default="{row}"><strong>{{row.action==='rollback_and_delete'?'回退并退役':'退役版本'}}</strong><small class="catalog-ops-mono">{{row.id}}</small></template></el-table-column>
    <el-table-column label="退役版本" min-width="110"><template #default="{row}"><code>{{row.deleted_version_id}}</code></template></el-table-column>
    <el-table-column label="回退目标" min-width="110"><template #default="{row}"><code>{{row.to_version_id||'无'}}</code></template></el-table-column>
    <el-table-column label="时间" min-width="150"><template #default="{row}">{{row.created_at||'未提供'}}</template></el-table-column>
    <el-table-column label="产物清理" min-width="140"><template #default="{row}"><el-tag :type="row.cleanup_status==='cleanup_completed'?'success':row.cleanup_status==='cleanup_failed'?'danger':'warning'" effect="plain">{{status[row.cleanup_status]||'待核验'}}</el-tag>
     <el-button v-if="['cleanup_pending','cleanup_failed'].includes(row.cleanup_status)" link type="primary" :disabled="busy||awaitingProof" @click="retry(row)">重试清理</el-button>
    </template></el-table-column>
   </el-table>
  </div>
  <template #footer>
   <el-button v-if="mode==='history'" :disabled="busy||offset<=0" @click="load(offset-size)">上一页</el-button>
   <el-button v-if="mode==='history'" :disabled="busy||offset+size>=total" @click="load(offset+size)">下一页</el-button>
   <el-button class="workspace-action-secondary" :loading="busy" @click="load(offset)">刷新</el-button>
   <el-button @click="emit('close')">关闭</el-button>
  </template>
 </el-dialog>
</template>

<style scoped>
.catalog-ops { display:grid; gap:var(--ui-space-3); min-width:0; }
.catalog-ops-identity { display:grid; gap:4px; padding:12px 14px; border:1px solid var(--ui-border-soft); border-radius:var(--ui-radius-panel); background:var(--ui-surface); }
.catalog-ops-heading { display:flex; align-items:center; flex-wrap:wrap; gap:6px 8px; min-width:0; }
.catalog-ops-kicker { color:var(--ui-primary-strong); font-size:11px; font-weight:700; letter-spacing:.06em; }
.catalog-ops-heading strong { color:var(--ui-text); font-size:15px; font-weight:var(--ui-weight-heading); overflow-wrap:anywhere; }
.catalog-ops-heading code, .catalog-ops-mono { color:var(--ui-text-secondary); font-family:var(--ui-font-code); font-size:11px; overflow-wrap:anywhere; }
.catalog-ops-mono { display:block; margin-top:2px; }
.catalog-ops-hint { margin:0; color:var(--ui-text-secondary); font-size:var(--ui-font-small); line-height:1.5; }
.catalog-ops-notice { margin:0; padding:8px 10px; border-radius:var(--ui-radius-control); background:var(--ui-surface-muted); color:var(--ui-text); font-size:var(--ui-font-secondary); }
.catalog-ops-table { border:1px solid var(--ui-border-soft); border-radius:var(--ui-radius-control); overflow:hidden; }
.catalog-ops-table code { color:var(--ui-text); font-family:var(--ui-font-code); font-size:12px; overflow-wrap:anywhere; }
.catalog-ops-facts { margin:0; display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:8px 14px; padding:10px 12px; border:1px solid var(--ui-border-soft); border-radius:var(--ui-radius-control); background:var(--ui-surface-muted); }
.catalog-ops-facts dt { color:var(--ui-text-secondary); font-size:var(--ui-font-small); }
.catalog-ops-facts dd { margin:2px 0 0; color:var(--ui-text); font-size:var(--ui-font-secondary); font-weight:var(--ui-weight-label); font-variant-numeric:tabular-nums; overflow-wrap:anywhere; }
@media(max-width:600px){ .catalog-ops-facts { grid-template-columns:1fr; } }
</style>
