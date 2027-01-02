<script setup lang="ts">
import {computed} from 'vue';
import type {ServiceNode} from '../types/service-nodes';
import {heartbeatAgeText,nodeStatusMeta} from '../../../static/modules/service-node-runtime.js';
import ResourceMeter from './ResourceMeter.vue';
import OverflowActionMenu from './OverflowActionMenu.vue';
const props=defineProps<{node:ServiceNode;selected?:boolean;variant?:'compact'|'full'}>();
const emit=defineEmits<{select:[nodeId:string];view:[nodeId:string];edit:[nodeId:string];delete:[nodeId:string];connect:[nodeId:string];rotate:[nodeId:string]}>();
const full=computed(()=>props.variant==='full');
function selectByKeyboard(event:KeyboardEvent,nodeId:string){
 if(full.value||event.target!==event.currentTarget)return;
 event.preventDefault();
 emit('select',nodeId);
}
function selectByPointer(event:MouseEvent,nodeId:string){
 if(full.value)return;
 const target=event.target;
 if(target instanceof Element&&target!==event.currentTarget){
  const interactive=target.closest('summary,button,a,input,select,textarea,label,[role="button"],[tabindex]');
  if(interactive&&interactive!==event.currentTarget)return;
 }
 emit('select',nodeId);
}
function bytes(value?:number){if(typeof value!=='number'||!Number.isFinite(value)||value<0)return '未上报';const units=['B','KB','MB','GB','TB'];let i=0;while(value>=1024&&i<4){value/=1024;i++}return `${value.toFixed(i?1:0)} ${units[i]}`}
const groups=[['allowed_capabilities','管理员允许的能力'],['reported_capabilities','Agent 实际上报能力'],['effective_capabilities','当前有效能力']] as const;
// Heartbeat age is the only connectivity evidence in this snapshot; a stale
// heartbeat is shown as a fact, never as a schedulability decision.
const heartbeat=computed(()=>{
 const {heartbeat_age_seconds,status}=props.node;
 return {text:heartbeatAgeText(heartbeat_age_seconds,status),stale:status==='OFFLINE'};
});
const gpus=computed(()=>props.node.resources?.gpu?.gpus||[]);
const busyGpus=computed(()=>gpus.value.filter(gpu=>(gpu.utilization_percent||0)>0||(gpu.memory_used_bytes||0)>0).length);
const workers=computed(()=>Array.isArray(props.node.workers)?props.node.workers:[]);
const hasWorkerEvidence=computed(()=>Array.isArray(props.node.workers));
const onlineWorkers=computed(()=>workers.value.filter(worker=>worker.online===true).length);
const workerSummary=computed(()=>{
 if(!hasWorkerEvidence.value)return '未提供 Worker 证据';
 if(!workers.value.length)return 'Worker 0/0（已上报为空）';
 const state=onlineWorkers.value===workers.value.length?'在线':onlineWorkers.value===0?'全部离线':'部分在线';
 return `Worker ${onlineWorkers.value}/${workers.value.length} ${state}`;
});
const durableTasks=computed(()=>props.node.durable_tasks||[]);
const reportedTasks=computed(()=>props.node.reported_active_tasks||[]);
const nodeName=computed(()=>props.node.display_name||props.node.node_id);
const gpuSummary=computed(()=>{
 if(props.node.resources?.gpu?.error)return 'GPU 信息异常';
 if(!gpus.value.length)return '未上报 GPU';
 const names=[...new Set(gpus.value.map(gpu=>gpu.name).filter((name):name is string=>!!name))];
 return `${gpus.value.length} 张${names.length?` · ${names.slice(0,2).join(' / ')}${names.length>2?' 等':''}`:''}`;
});
const placement=computed(()=>{
 const value=String((props.node as unknown as {placement?:string}).placement||'');
 return value==='center'?'中心':value==='edge'?'边缘':value==='unclassified'?'位置未分类':value||'位置未上报';
});
const connection=computed(()=>props.node.connection_mode==='local'?'本机 Agent':props.node.connection_mode==='agent'?'远程 Agent':'连接类型未上报');
const cpuText=computed(()=>typeof props.node.resources?.cpu?.usage_percent==='number'?`${Math.round(props.node.resources.cpu.usage_percent)}%`:'未上报');
const memoryText=computed(()=>typeof props.node.resources?.memory?.usage_percent==='number'?`${Math.round(props.node.resources.memory.usage_percent)}%`:'未上报');
function openMenu(event:Event){event.stopPropagation()}
// Central durable tasks and Agent-reported tasks are different sources. Without a
// proven global identity (and with late reports possible) they stay separate
// counts instead of being merged into an exact execution total.
const cuda=computed(()=>props.node.runtime?.cuda_available===true?'CUDA 已上报可用'
  :props.node.runtime?.cuda_available===false?'CUDA 已上报不可用'
  :props.node.runtime?.cuda_version?`CUDA ${props.node.runtime.cuda_version}（可用性未核验）`:'运行环境未上报');
</script>
<template>
<article v-if="!full" class="node-card node-card-compact" :class="{selected:selected===true}" :aria-label="node.display_name||node.node_id" :aria-current="selected===true?'true':undefined" tabindex="0" @click="selectByPointer($event,node.node_id)" @keydown.enter="selectByKeyboard($event,node.node_id)" @keydown.space="selectByKeyboard($event,node.node_id)">
 <header>
  <div class="node-card-title"><h2 :title="nodeName">{{ nodeName }}</h2><small :title="node.node_id">{{ node.node_id }}</small></div>
  <el-tag :type="node.status==='ONLINE'?'success':node.status==='OFFLINE'?'warning':'info'" effect="plain">{{ nodeStatusMeta(node.status).label }}</el-tag>
 </header>
 <dl class="node-compact-facts">
  <div><dt>位置 / 连接</dt><dd>{{ placement }} · {{ connection }}</dd></div>
  <div><dt>心跳</dt><dd :class="{stale:heartbeat.stale}">{{ heartbeat.text }}</dd></div>
  <div><dt>算力</dt><dd :title="gpuSummary">{{ gpuSummary }}</dd></div>
  <div><dt>CPU / 内存</dt><dd>{{ cpuText }} / {{ memoryText }}<small v-if="!node.resources?.cpu || !node.resources?.memory"> · 数据未全上报</small></dd></div>
  <div><dt>Worker</dt><dd>{{ workerSummary }}</dd></div>
  <div><dt>任务</dt><dd>中央 {{ durableTasks.length }} · 上报 {{ reportedTasks.length }}</dd></div>
  <div v-if="node.last_error" class="node-compact-error"><dt>异常</dt><dd>存在异常，详情查看</dd></div>
 </dl>
 <div class="node-card-actions">
  <el-button class="workspace-action-soft node-detail-button" size="small" @click.stop="emit('view',node.node_id)">查看详情</el-button>
  <span class="node-card-quick" @click="openMenu">
   <el-button size="small" class="workspace-action-soft" :aria-label="`编辑节点 ${nodeName}`" @click.stop="emit('edit',node.node_id)">编辑</el-button>
   <el-button size="small" type="danger" plain :aria-label="`删除节点 ${nodeName}`" @click.stop="emit('delete',node.node_id)">删除</el-button>
  </span>
  <OverflowActionMenu :label="`更多操作：${nodeName}`">
   <el-dropdown-item @click="emit('connect',node.node_id)">连接测试</el-dropdown-item>
   <el-dropdown-item @click="emit('rotate',node.node_id)">轮换令牌</el-dropdown-item>
  </OverflowActionMenu>
 </div>
</article>
<article v-else class="node-card node-card-full" :aria-label="node.display_name||node.node_id">
 <header><div><h2>{{ node.display_name||'未命名节点' }}</h2><small :title="node.node_id">{{ node.node_id }}</small></div><el-tag :type="node.status==='ONLINE'?'success':'info'" effect="plain">{{ nodeStatusMeta(node.status).label }}</el-tag></header>
 <p class="node-summary">
  <span :class="{stale:heartbeat.stale}">心跳 {{ heartbeat.text }}</span>
  <span>{{ cuda }}</span>
  <span>GPU {{ gpus.length }} 张{{ busyGpus?` · 占用 ${busyGpus}`:'' }}</span>
  <span>Worker {{ onlineWorkers }}/{{ workers.length }}</span>
  <span>任务 中央 {{ durableTasks.length }} · Agent 上报 {{ reportedTasks.length }}</span>
  <span>调度准入：需独立证据</span>
 </p>
 <section class="node-capabilities"><div v-for="[key,label] in groups" :key="key" :aria-label="label"><span>{{ label }}</span><div><el-tag v-for="cap in node[key]||[]" :key="cap" type="info" effect="plain">{{ cap }}</el-tag><small v-if="!node[key]?.length">{{ key==='effective_capabilities'?'暂无有效能力':key==='allowed_capabilities'?'未授权能力':'未上报能力' }}</small></div></div><div aria-label="当前可调度能力"><span>当前可调度能力</span><div><small>未提供独立调度准入证据</small></div></div></section>
 <div class="node-meters"><ResourceMeter label="CPU 使用率" :value="node.resources?.cpu?.usage_percent" :detail="`${node.resources?.cpu?.physical_cores??'未上报'} 物理核 / ${node.resources?.cpu?.logical_cores??'未上报'} 逻辑核`"/><ResourceMeter label="内存使用率" :value="node.resources?.memory?.usage_percent" :detail="`${bytes(node.resources?.memory?.used_bytes)} / ${bytes(node.resources?.memory?.total_bytes)}，可用 ${bytes(node.resources?.memory?.available_bytes)}`"/></div>
 <section class="node-gpus" aria-label="已上报 GPU 信息"><h3>已上报 GPU</h3><p v-if="!node.resources?.gpu?.gpus?.length">未上报 GPU 设备信息</p><p v-if="node.resources?.gpu?.error">{{ node.resources.gpu.error }}</p><div v-for="(gpu,index) in node.resources?.gpu?.gpus||[]" :key="gpu.id||index" class="node-device"><strong>{{ gpu.name||'设备名称未上报' }}</strong><small>{{ gpu.id||`上报序号 ${gpu.index??index}` }}</small><ResourceMeter label="GPU 使用率" :value="gpu.utilization_percent" :detail="`显存 ${bytes(gpu.memory_used_bytes)} / ${bytes(gpu.memory_total_bytes)}，空闲 ${bytes(gpu.memory_free_bytes)}`"/></div></section>
 <p class="node-footnote">设备与能力来自已有心跳快照，在线不代表训练准入；NPU 等未有统一上报证据的设备仍未核验。</p>
 <details class="node-task-detail" open><summary>任务占用与 Worker · {{ node.durable_tasks?.length??'未知' }} 项持久任务</summary><p v-if="!node.durable_tasks?.length">当前快照未列出执行中持久任务。</p><p v-for="task in node.durable_tasks||[]" :key="task.task_id">{{ task.kind }} · {{ task.task_id }} · {{ task.stage||task.status||'阶段未上报' }} · {{ typeof task.progress==='number'?task.progress+'%':'进度未上报' }}</p><p v-for="worker in node.workers||[]" :key="worker.worker_id">Worker {{ worker.worker_id }} · {{ worker.online===true?'在线':worker.online===false?'离线':'未核验' }} · {{ worker.roles?.join(' / ') }}</p><p v-for="(task,index) in node.reported_active_tasks||[]" :key="index">Agent 上报占用：{{ task.task_id }} · {{ task.kind }} · {{ task.status||task.stage }}</p><p>磁盘空闲 {{ bytes(node.resources?.disk?.free_bytes) }} / {{ bytes(node.resources?.disk?.total_bytes) }}</p><p>PyTorch {{ node.runtime?.torch_version||'未上报' }} · CUDA {{ node.runtime?.cuda_version||'未上报' }} · CUDA 可用 {{ node.runtime?.cuda_available===true?'已上报为是':node.runtime?.cuda_available===false?'已上报为否':'未核验' }}</p></details>
 <details class="node-task-detail" open><summary>连接与版本详情</summary>
  <dl class="node-meta">
   <div><dt>连接类型</dt><dd>{{ node.connection_mode==='local'?'本地 Agent':node.connection_mode==='agent'?'远程 Agent':'未上报' }}</dd></div>
   <div><dt>节点地址</dt><dd :title="node.agent_url||''">{{ node.agent_url||'未登记（仅心跳）' }}</dd></div>
   <div><dt>操作系统 / CPU 架构</dt><dd>{{ node.os_name||'系统未上报' }} / {{ node.architecture||'架构未上报' }}</dd></div>
   <div><dt>最近心跳</dt><dd>{{ node.last_heartbeat_at||'未上报' }}</dd></div>
   <div><dt>Agent 版本</dt><dd>{{ node.agent_version||'未上报' }}<small v-if="node.build_id"> / {{ node.build_id }}</small></dd></div>
  </dl>
 </details>
 <el-alert v-if="node.last_error" :title="node.last_error" type="warning" :closable="false"/>
</article>
</template>
<style scoped>
.node-summary{display:flex;flex-wrap:wrap;gap:4px 12px;margin:0 0 10px;font-size:12px;color:var(--workspace-muted,#52525b)}
.node-card>header small{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.node-card:focus-visible{outline:2px solid var(--workspace-focus-ring,#2563eb);outline-offset:2px}
.node-card.selected{box-shadow:0 0 0 2px var(--workspace-focus-ring,#2563eb)}
.node-summary span{white-space:nowrap}
.node-summary .stale{color:var(--el-color-warning)}
.node-card-compact{display:flex;flex-direction:column;gap:10px;padding:14px;border:1px solid var(--ui-border-soft,var(--workspace-line));border-radius:var(--ui-radius-panel,10px);background:var(--workspace-surface);min-width:0;overflow-wrap:anywhere;transition:border-color .15s ease,box-shadow .15s ease}
.node-card-compact>header{display:flex;align-items:flex-start;justify-content:space-between;gap:10px}
.node-card-title{min-width:0}
.node-card-title h2{margin:0;font-size:15px;line-height:1.35;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.node-card-title small{display:block;margin-top:2px;font-size:11px;color:var(--workspace-muted,#52525b);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.node-compact-facts{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px 12px;margin:0;min-width:0}
.node-compact-facts>div{min-width:0}
.node-compact-facts dt{font-size:11px;color:var(--workspace-muted,#52525b);line-height:1.35}
.node-compact-facts dd{margin:1px 0 0;font-size:12px;line-height:1.4;color:var(--ui-text,#18181b);overflow-wrap:anywhere}
.node-compact-facts dd small{color:var(--workspace-muted,#52525b);font-size:11px}
.node-compact-facts dd.stale{color:var(--el-color-warning)}
.node-compact-error dd{color:var(--el-color-warning)}
.node-card-actions{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-top:auto}
.node-card-actions .el-button{margin:0}
.node-card-quick{display:inline-flex;align-items:center;gap:4px;transition:opacity .15s ease}
@media(hover:hover){
 .node-card-compact .node-card-quick{opacity:0;pointer-events:none}
 .node-card-compact:hover .node-card-quick,.node-card-compact:focus-within .node-card-quick{opacity:1;pointer-events:auto}
}
@media(hover:none){.node-card-compact .node-card-quick{opacity:1;pointer-events:auto}}
.node-detail-button{margin-inline-end:auto!important}
@media(max-width:620px){.node-compact-facts{grid-template-columns:1fr 1fr}.node-card-compact{padding:12px}}
</style>
