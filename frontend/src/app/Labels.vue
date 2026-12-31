<script setup lang="ts">
import {computed,onBeforeUnmount,ref,shallowRef} from 'vue';
import {onBeforeRouteLeave,useRoute,useRouter} from 'vue-router';
import {Refresh} from '@element-plus/icons-vue';
import {readLabels,removeLabel,type ProjectLabel} from '../api/label-management';
import {browseError} from '../api/model-browse';
import LabelEditor from '../components/LabelEditor.vue';
import LabelUnify from '../components/LabelUnify.vue';
import LabelAudit from '../components/LabelAudit.vue';
const route=useRoute(),router=useRouter(),projectId=String(route.params.projectId),controller=new AbortController();
const items=shallowRef<ProjectLabel[]>([]),governance=shallowRef<ProjectLabel[]>([]),busy=shallowRef(false),error=shallowRef(''),usageError=shallowRef(''),notice=shallowRef(''),usageReady=shallowRef(false);
const loaded=shallowRef(false);
const editing=shallowRef(false),selected=shallowRef<ProjectLabel|null>(null),writePending=shallowRef(false),unifyPending=shallowRef(false),deleting=shallowRef<ProjectLabel|null>(null),deleteBusy=shallowRef(false),deleteUnknown=shallowRef(false),deleteError=shallowRef('');
const search=ref(typeof route.query.query==='string'?route.query.query:''),page=shallowRef(1);
const filtered=computed(()=>items.value.filter(row=>`${row.code} ${row.display_name||''} ${(row.aliases||[]).join(' ')}`.toLowerCase().includes(search.value.trim().toLowerCase())));
const rows=computed(()=>filtered.value.slice((page.value-1)*50,page.value*50));
const auditBusy=ref(false);
const tab=computed({get:()=>route.query.tab==='unify'||route.query.tab==='audit'?route.query.tab:'catalog',set:(value:string)=>{if(!blocked.value)void router.replace({query:{...route.query,tab:value==='catalog'?undefined:value}})}});
const blocked=computed(()=>writePending.value||deleteUnknown.value||deleteBusy.value||unifyPending.value||auditBusy.value);
const previousDisabled=computed(()=>governance.value.filter(row=>row.status&&row.status!=='active').length);
function usageCount(value:unknown):value is number{return typeof value==='number'&&Number.isFinite(value)&&value>=0}
function usageState(row:ProjectLabel){
 if(!usageReady.value)return usageError.value?{label:'引用读取失败',tone:'error',title:usageError.value}:{label:'引用未读取',tone:'unread',title:'尚未读取当前项目的标签引用统计。'};
 const counts=[row.usage_images,row.usage_boxes,row.scope_images,row.affected_images];
 if(counts.some(value=>usageCount(value)&&value>0))return {label:'使用中',tone:'active',title:'服务端引用统计存在有效引用；删除资格仍由服务端引用保护判定。'};
 if(counts.every(usageCount))return {label:'未使用',tone:'idle',title:'服务端四项引用统计均明确为 0；不替代服务端删除校验。'};
 return {label:'引用数据不完整',tone:'unknown',title:'服务端缺少部分引用统计，不能据此判断标签未被引用。'};
}
function usageValue(value:unknown){return usageReady.value&&usageCount(value)?value.toLocaleString():'—'}
function usageTitle(row:ProjectLabel){
 if(!usageReady.value)return usageError.value||'尚未读取当前项目的标签引用统计。';
 const complete=[row.usage_images,row.usage_boxes,row.scope_images,row.affected_images].every(usageCount);
 return `引用图片合计 ${usageValue(row.affected_images)}；正式框图片 ${usageValue(row.usage_images)}；范围引用图片 ${usageValue(row.scope_images)}；正式框 ${usageValue(row.usage_boxes)}。${complete?'':'缺失或无效项不按 0 处理，不能据此判断标签未被引用。'}`;
}
let readController:AbortController|undefined;
async function load(usage=usageReady.value){
 readController?.abort();const c=new AbortController();readController=c;busy.value=true;error.value='';usageError.value='';
 try{const result=await readLabels(projectId,c.signal,usage);if(c.signal.aborted)return;items.value=result.items;governance.value=result.governance||[];usageReady.value=usage;loaded.value=true;if((page.value-1)*50>=filtered.value.length)page.value=1}
 catch(cause){if(!c.signal.aborted){const message=browseError(cause);error.value=message;if(usage){usageReady.value=false;usageError.value=message}}}finally{if(readController===c)busy.value=false}
}
function applySearch(){page.value=1;void router.replace({query:{...route.query,query:search.value.trim()||undefined}})}
function edit(row:ProjectLabel|null){if(blocked.value)return;selected.value=row;editing.value=true}
function saved(){editing.value=false;notice.value='标签已保存。';void load()}
function beginDelete(row:ProjectLabel){if(blocked.value)return;deleting.value=row;deleteError.value='';deleteUnknown.value=false}
async function verifyDelete(){
 if(!deleting.value)return;
 const result=await readLabels(projectId,controller.signal);
 if(result.items.some(row=>row.class_id===deleting.value?.class_id))throw new Error('该标签仍在有效目录中，请在原管理记录中核对删除结果，勿重复提交。');
 deleteUnknown.value=false;deleting.value=null;notice.value='标签已停用，历史类别 ID 保留。';void load();
}
async function remove(){
 if(!deleting.value||deleteBusy.value||deleteUnknown.value)return;
 deleteBusy.value=true;deleteError.value='';
 try{
  deleteUnknown.value=true;
  try{await removeLabel(projectId,deleting.value.class_id)}catch(cause){const status=(cause as {httpStatus?:number}).httpStatus;if(status&&[400,401,403,404,409,422].includes(status))deleteUnknown.value=false;throw cause}
  await verifyDelete();
 }catch(cause){if(!controller.signal.aborted&&!deleteUnknown.value)deleteError.value=browseError(cause)}finally{deleteBusy.value=false}
}
async function checkDeletion(){deleteBusy.value=true;deleteError.value='';try{await verifyDelete()}catch(cause){if(!controller.signal.aborted)deleteError.value=browseError(cause)}finally{deleteBusy.value=false}}
function openUnify(){if(blocked.value)return;tab.value='unify';if(!usageReady.value)void load(true)}
function beforeUnload(event:BeforeUnloadEvent){if(blocked.value){event.preventDefault();event.returnValue=''}}
function beforeLeave(event:Event){if(blocked.value)event.preventDefault();}
window.addEventListener('beforeunload',beforeUnload);
window.addEventListener('workspace-before-leave',beforeLeave);
onBeforeRouteLeave(()=>!blocked.value);
onBeforeUnmount(()=>{controller.abort();readController?.abort();window.removeEventListener('beforeunload',beforeUnload);window.removeEventListener('workspace-before-leave',beforeLeave)});
void load(tab.value==='unify');
</script>
<template><section class="labels-page" aria-label="标签管理">
<header class="labels-heading"><h1>标签管理</h1><el-button type="primary" :disabled="blocked" @click="edit(null)">新增标签</el-button></header>
<div class="page-toolbar"><div class="label-tabs" role="group" aria-label="标签工作区"><el-button :aria-pressed="tab==='catalog'" class="workspace-action-tertiary" :disabled="blocked" @click="tab='catalog'">标签目录</el-button><el-button :aria-pressed="tab==='unify'" class="workspace-action-tertiary" :disabled="blocked" @click="openUnify">统一历史标签</el-button><el-button :aria-pressed="tab==='audit'" class="workspace-action-tertiary" :disabled="blocked" @click="tab='audit'">标签审计与修复</el-button></div><div class="label-tools"><el-button class="workspace-action-ghost" :icon="Refresh" :disabled="blocked" @click="load()" :loading="busy" title="刷新当前项目标签目录">刷新标签</el-button></div></div>
 <el-alert v-if="error" :title="error" :description="usageError?'引用统计读取失败；当前不能根据缺失数据判断标签未被引用。':''" type="error" :closable="false"/><p v-if="notice" role="status">{{notice}}</p>
 <dl class="label-summary workspace-inline-facts" aria-label="标签概览"><div><dt>有效标签</dt><dd>{{loaded?items.length:'—'}}</dd></div><div><dt>历史停用</dt><dd>{{loaded?previousDisabled:'—'}}</dd></div><div><dt>当前筛选</dt><dd>{{loaded?filtered.length:'—'}}</dd></div><div><dt>引用统计</dt><dd>{{loaded?(usageError?'读取失败':usageReady?'已读取':'未读取'):'未读取'}}</dd></div></dl>
 <section v-show="tab==='catalog'" class="label-catalog"><form class="label-search" @submit.prevent="applySearch"><el-input v-model="search" aria-label="搜索标签" placeholder="搜索编码、名称或别名" clearable @clear="applySearch"/><el-button class="workspace-action-secondary" native-type="submit">查询</el-button><span v-if="previousDisabled">{{previousDisabled}} 个历史停用标签保留原类别 ID</span><el-button v-if="!usageReady" :loading="busy" @click="load(true)">读取引用统计</el-button></form>
 <el-table aria-label="标签及引用" :data="rows" row-key="class_id" v-loading="busy" empty-text="暂无匹配标签"><el-table-column label="标签" min-width="190"><template #default="{row}"><div class="label-identity"><i :style="{backgroundColor:row.color||'#737373'}"/><div class="label-name"><strong class="workspace-ellipsis" :title="row.display_name||row.code">{{row.display_name||row.code}}</strong><code class="workspace-ellipsis" :title="row.code">{{row.code}}</code></div></div></template></el-table-column><el-table-column label="使用状态" width="112"><template #default="{row}"><span class="label-usage" :class="'usage-'+usageState(row).tone" :title="usageState(row).title">{{usageState(row).label}}</span></template></el-table-column><el-table-column prop="class_id" label="类别 ID" width="95"/><el-table-column label="别名" min-width="160" show-overflow-tooltip><template #default="{row}">{{row.aliases?.join('、')||'—'}}</template></el-table-column><el-table-column prop="hotkey" label="快捷键" width="90"/><el-table-column label="引用素材 / 框" min-width="145"><template #default="{row}"><span :title="usageTitle(row)">{{usageValue(row.affected_images)}} / {{usageValue(row.usage_boxes)}}</span></template></el-table-column><el-table-column label="操作" width="150" fixed="right"><template #default="{row}"><div class="label-row-actions"><el-button link :disabled="blocked" @click="edit(row)">编辑</el-button><el-button link type="danger" :disabled="blocked" @click="beginDelete(row)">删除</el-button></div></template></el-table-column></el-table>
 <el-pagination v-if="filtered.length>50" v-model:current-page="page" :page-size="50" :total="filtered.length" layout="prev,pager,next"/>
 </section>
 <LabelUnify v-if="usageReady" v-show="tab==='unify'" :project-id="projectId" :labels="items" @settled="load(true)" @pending="unifyPending=$event"/><el-skeleton v-else-if="tab==='unify'&&busy" :rows="6"/>
 <LabelAudit v-if="tab==='audit'" :project-id="projectId" :labels="items" @busy="auditBusy=$event"/>
 <el-dialog align-center v-model="editing" :title="selected?'编辑标签':'新增标签'" width="min(520px,94vw)" :close-on-click-modal="false" :close-on-press-escape="!writePending" :show-close="!writePending" destroy-on-close><LabelEditor v-if="editing" :project-id="projectId" :label="selected" @saved="saved" @close="editing=false" @pending="writePending=$event"/></el-dialog>
 <el-dialog align-center :model-value="!!deleting" title="删除标签" width="min(520px,94vw)" :close-on-click-modal="false" :close-on-press-escape="!deleteBusy&&!deleteUnknown" :show-close="!deleteBusy&&!deleteUnknown" @close="deleting=null"><p>确认删除标签「{{deleting?.display_name||deleting?.code}}」？</p><p>正式标注、无目标范围或待审核反馈仍有引用时将拒绝删除；历史类别 ID 保留。</p><el-alert v-if="deleteError" :title="deleteError" type="error" :closable="false"/><el-alert v-if="deleteUnknown" title="删除结果待核对，请勿重复提交。" type="warning" :closable="false"/><template #footer><el-button :disabled="deleteBusy||deleteUnknown" @click="deleting=null">取消</el-button><el-button v-if="deleteUnknown" type="primary" :loading="deleteBusy" @click="checkDeletion">核对删除结果</el-button><el-button v-else type="danger" :loading="deleteBusy" @click="remove">确认删除</el-button></template></el-dialog>
</section></template>
<style scoped>
.labels-heading{display:flex;align-items:center;justify-content:space-between;gap:var(--ui-space-4);margin-block-end:var(--ui-space-4);flex-wrap:wrap}
.labels-heading h1{margin:0;font-size:var(--ui-font-heading);line-height:1.3;font-weight:var(--ui-weight-heading)}
.label-tabs :deep([aria-pressed="true"]){--action-bg:var(--ui-primary-soft);--action-ink:var(--ui-primary-strong);}
.label-tabs,.label-tools,.label-search{display:flex;align-items:center;flex-wrap:wrap;gap:8px}.labels-page :deep(.el-button+.el-button){margin-left:0}.label-catalog{background:var(--workspace-surface);border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-panel);padding:20px;box-shadow:var(--ui-shadow-panel)}.label-search{margin-bottom:14px}.label-search .el-input{width:280px}.label-search span{font-size:12px;color:var(--workspace-subtle,#686872)}.label-identity{display:flex;align-items:center;gap:10px}.label-identity i{width:10px;height:10px;border-radius:2px;flex-shrink:0}.label-identity code{display:block;font-size:12px;color:var(--workspace-subtle,#686872);overflow-wrap:anywhere}.labels-page :deep(.el-pagination){margin-top:18px}.labels-page>p{font-size:13px;color:var(--workspace-muted,#52525b)}.labels-page :deep(.el-dialog__body){max-height:calc(85dvh - 120px);overflow:auto}.label-summary{display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:0;margin:0 0 12px;padding:10px 4px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-panel);background:var(--ui-surface)}.label-summary>div{min-width:0;padding:4px 12px;border-inline-start:1px solid var(--ui-border-soft)}.label-summary>div:first-child{border-inline-start:0}.label-summary dt{font-size:12px;color:var(--ui-text-secondary)}.label-summary dd{margin:4px 0 0;font-size:18px;font-weight:600;font-variant-numeric:tabular-nums}@media(max-width:1366px){.page-toolbar{align-items:flex-start;flex-wrap:wrap}.label-catalog{padding:16px}}
.label-search{padding:0 0 12px;border-bottom:1px solid var(--ui-border,#e2e8f0)}
.label-name{min-width:0}.label-identity strong{color:var(--ui-text,#182235)}
.label-usage{display:inline-flex;align-items:center;padding:1px 8px;border:1px solid var(--ui-border);border-radius:999px;color:var(--ui-text-secondary);font-size:12px;white-space:nowrap}
.label-usage.usage-active{border-color:var(--ui-shell-selected-border);background:var(--ui-primary-soft);color:var(--ui-primary-strong);font-weight:600}
.label-usage.usage-idle{background:var(--ui-surface);color:var(--ui-text-secondary)}
.label-usage.usage-unread,.label-usage.usage-unknown{border-style:dashed;color:var(--ui-text-secondary)}
.label-usage.usage-error{border-color:var(--ui-status-failed);background:var(--ui-status-failed-bg);color:var(--ui-status-failed)}
.label-row-actions{display:flex;align-items:center;gap:var(--ui-space-2);flex-wrap:wrap}
.label-catalog{padding:var(--ui-space-3)}
.label-search .el-input{width:clamp(185px,32vw,360px)}
.label-search :deep(.el-button):last-child{margin-inline-start:auto}
.label-summary dd{font-variant-numeric:tabular-nums}
.label-identity code{color:var(--workspace-muted)}
@media(min-width:1000px){
 .label-summary.workspace-inline-facts{display:flex;flex-wrap:wrap;align-items:baseline;gap:8px 20px;margin-block:6px 12px;padding:0;border:0;background:transparent}
 .label-summary.workspace-inline-facts>div{display:flex;align-items:baseline;gap:6px;padding:0;background:none;border:0}
 .label-summary.workspace-inline-facts dd{margin:0;font-size:14px}
}
</style>
