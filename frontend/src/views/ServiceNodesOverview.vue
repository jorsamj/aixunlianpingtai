<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref,watch} from 'vue';
import {ElMessageBox} from 'element-plus';
import {Refresh} from '@element-plus/icons-vue';
import type {PreviewContext} from '../types/catalog';
import type {ServiceNode,ServiceNodeList} from '../types/service-nodes';
import WorkspaceBackButton from '../components/WorkspaceBackButton.vue';
import ServiceNodeCard from '../components/ServiceNodeCard.vue';
import {heartbeatAgeText,nodeStatusMeta} from '../../../static/modules/service-node-runtime.js';
const props=defineProps<{context:PreviewContext;shellHeading?:boolean}>();
const nodes=ref<ServiceNode[]>([]),query=ref(''),status=ref(''),capability=ref(''),error=ref(''),busy=ref(false),loaded=ref(false),updated=ref('');
const actionNode=ref(''),actionBusy=ref(''),actionResult=ref(''),rotatedToken=ref(''),rotatedNode=ref('');
const detailNodeId=ref('');
let selectionEpoch=0,deleteConfirming=false;
const detailNode=computed(()=>nodes.value.find(row=>row.node_id===detailNodeId.value)||null);
const nodeEdit=ref<{node_id:string;display_name:string;connection_mode:string;placement:string;agent_url:string}|null>(null),nodeEditInvalid=ref(''),nodeSaving=ref(false),nodeCreate=ref<{node_id:string;display_name:string;connection_mode:string;placement:string;agent_url:string}|null>(null);
const rotationKey=`scenario-rotation:${props.context.projectId||'unknown'}`;
const rotationPending=ref<{node:string;baseline?:number;state:string}|null>(null);
const rotationCorrupt=ref(false);
function saveRotationPending(){try{rotationPending.value?sessionStorage.setItem(rotationKey,JSON.stringify(rotationPending.value)):sessionStorage.removeItem(rotationKey);return true}catch{return false}}
function loadRotationPending(){
  let raw: string | null;
  try { raw = sessionStorage.getItem(rotationKey); } catch { rotationPending.value=null; rotationCorrupt.value=true; return; }
  if (raw === null) return;
  try {
    const value=JSON.parse(raw);
    if(!value||typeof value.node!=='string'||!value.node.trim()
       ||typeof value.baseline!=='number'||!Number.isSafeInteger(value.baseline)||value.baseline<0
       ||!['UNKNOWN','ROTATED_TOKEN_LOST'].includes(String(value.state)))throw new Error('invalid rotation record');
    rotationPending.value={node:value.node,baseline:value.baseline,state:String(value.state)};
  } catch { rotationPending.value=null; rotationCorrupt.value=true; }
}

async function clearRotationPending(){
  if(actionBusy.value){actionResult.value='核验或轮换进行中，不能并发清除';return}
  if(rotationPending.value?.state==='UNKNOWN'){actionResult.value='轮换状态仍未知，不能直接清除；请先核验权威版本';return}
  const wasCorrupt=rotationCorrupt.value;
  const target=rotationPending.value?.node||'';
  if(wasCorrupt||rotationPending.value?.state==='ROTATED_TOKEN_LOST'){
    try{await ElMessageBox.confirm(
      wasCorrupt
        ? '本地轮换记录损坏。清除记录不代表原请求未执行，也不解除对真实节点状态的核验要求。'
        : '权威版本已变化但一次性令牌不可恢复。清除待核验记录不代表原请求可被撤销；后续重新轮换会使当前 Agent 令牌再次失效。',
      wasCorrupt?'确认清除损坏记录':'确认轮换影响',
      {type:'warning',confirmButtonText:'确认影响并清除',cancelButtonText:'取消'},
    );}catch{return}
  }
  if(actionBusy.value||(rotationPending.value?.node||'')!==target||rotationCorrupt.value!==wasCorrupt){
    actionResult.value='轮换状态已变化，清除已取消';return
  }
  try{sessionStorage.removeItem(rotationKey)}catch{actionResult.value='无法清除轮换记录，保持失败关闭';return}
  rotationPending.value=null;rotationCorrupt.value=false;
  actionResult.value='已清除本地轮换记录；这不证明原轮换未执行。';
}
async function verifyRotation(){
  if(!rotationPending.value||actionBusy.value)return;
  const target=rotationPending.value.node;
  actionBusy.value='verify-rotation';
  try{
    const response=await props.context.get<ServiceNodeList>('/api/v63/service-nodes');
    if(!Array.isArray(response.items))throw new Error('节点响应格式无效');
    nodes.value=response.items;loaded.value=true;reconcileActionTarget(nodes.value);reconcileNodeEdit(nodes.value);
    if(rotationPending.value?.node!==target)return;
    const row=nodes.value.find(value=>value.node_id===target);
    const current=row?.token_version,baseline=rotationPending.value.baseline;
    if(!row||typeof current!=='number'||!Number.isSafeInteger(current)||current<0
       ||typeof baseline!=='number'||!Number.isSafeInteger(baseline)||baseline<0||current<baseline){
      rotationPending.value={...rotationPending.value,state:'UNKNOWN'};
    } else if(current>baseline){
      rotationPending.value={...rotationPending.value,state:'ROTATED_TOKEN_LOST'};
    } else {
      rotationPending.value={...rotationPending.value,state:'UNKNOWN'};
    }
    saveRotationPending();
    actionResult.value=rotationPending.value.state==='ROTATED_TOKEN_LOST'?'权威 token_version 已变化，但无证据归因于本次请求；一次性令牌不可恢复，禁止自动重轮换。':'权威 token_version 未变化或不可核验，只能说明未观察到变化，不能证明旧请求未执行，保持未知。';
  }catch(e){if([401,403].includes((e as {httpStatus?:number}).httpStatus||0)){nodes.value=[];clearActionTarget()}if(rotationPending.value?.node===target){rotationPending.value={...rotationPending.value,state:'UNKNOWN'};saveRotationPending();}if(actionNode.value===target)actionResult.value=`核验轮换状态失败，保持未知：${e instanceof Error?e.message:'未知错误'}`}
  finally{actionBusy.value=''}
}

let controller:AbortController|undefined,alive=true,refreshTimer:number|undefined;
const capabilities=computed(()=>[...new Set(nodes.value.flatMap(node=>[...(node.allowed_capabilities||[]),...(node.reported_capabilities||[]),...(node.effective_capabilities||[])]))].sort());
const filtered=computed(()=>nodes.value.filter(node=>(!query.value||`${node.node_id} ${node.display_name||''}`.toLocaleLowerCase().includes(query.value.toLocaleLowerCase()))&&(!status.value||node.status===status.value)&&(!capability.value||[...(node.allowed_capabilities||[]),...(node.reported_capabilities||[]),...(node.effective_capabilities||[])].includes(capability.value))));
// Aggregates are derived from the same bounded snapshot; no extra request and no
// schedulability claim beyond the reported evidence.
const summary=computed(()=>{
 const list=nodes.value;
 const stale=list.filter(node=>node.status==='ONLINE'&&typeof node.heartbeat_age_seconds==='number'&&node.heartbeat_age_seconds>=300).length;
 // Two task sources are reported separately: a cross-source global identity and
 // late-report ownership are not proven, so they are never summed into one total.
 const centralTasks=list.reduce((sum,node)=>sum+(node.durable_tasks||[]).length,0);
 const reportedTasks=list.reduce((sum,node)=>sum+(node.reported_active_tasks||[]).length,0);
 return {
  total:list.length,
  online:list.filter(node=>node.status==='ONLINE').length,
  stale,
  gpu:list.reduce((sum,node)=>sum+(node.resources?.gpu?.gpus?.length||0),0),
  cuda:list.filter(node=>node.runtime?.cuda_available===true).length,
  centralTasks,
  reportedTasks,
 };
});
async function load(){
 if(busy.value||!alive)return;controller=new AbortController();const current=controller;busy.value=true;error.value='';
 try{const response=await props.context.get<ServiceNodeList>('/api/v63/service-nodes',{signal:current.signal});if(!alive||current.signal.aborted)return;if(!Array.isArray(response.items)||response.items.some(node=>typeof node?.node_id!=='string'))throw new Error('节点响应格式无效');nodes.value=response.items;loaded.value=true;updated.value=new Date().toLocaleTimeString('zh-CN',{hour12:false});reconcileActionTarget(nodes.value);reconcileNodeEdit(nodes.value)}
 catch(e){if(alive&&!current.signal.aborted){error.value=e instanceof Error?e.message:'读取失败';if([401,403].includes((e as {httpStatus?:number}).httpStatus||0)){nodes.value=[];clearActionTarget();if(nodeEdit.value)nodeEditInvalid.value='节点读取权限失效，原编辑表单已停用；请重新授权并重新读取节点。'}}}
 finally{if(alive&&controller===current)busy.value=false}
}
function clearActionFeedback(){actionResult.value='';rotatedToken.value='';rotatedNode.value=''}
function clearActionTarget(){selectionEpoch++;actionNode.value='';detailNodeId.value='';clearActionFeedback()}
function reconcileActionTarget(items:ServiceNode[]){
 if(actionNode.value&&!items.some(node=>node.node_id===actionNode.value)){selectionEpoch++;clearActionTarget()}
 if(detailNodeId.value&&!items.some(node=>node.node_id===detailNodeId.value))detailNodeId.value=''
}
function reconcileNodeEdit(items:ServiceNode[]){
 const edit=nodeEdit.value;if(edit&&!items.some(node=>node.node_id===edit.node_id))nodeEditInvalid.value=`节点 ${edit.node_id} 已不在最新节点列表中，原编辑表单已停用；请关闭后重新读取。`
}
function openDetailNode(nodeId:string){
 if(!nodeId||actionBusy.value||!nodes.value.some(node=>node.node_id===nodeId))return;
 detailNodeId.value=nodeId;rotatedToken.value='';rotatedNode.value='';
}
async function runNodeAction(kind:'connectivity-test'|'rotate-token',targetNodeId?:string){
  const requested=targetNodeId||actionNode.value;
  if(!requested||actionBusy.value||!props.context.post||!nodes.value.some(row=>row.node_id===requested))return;
  if(targetNodeId&&actionNode.value!==targetNodeId)chooseActionNode(targetNodeId);
  if(actionNode.value!==requested)return;
  const node=requested,token=selectionEpoch;
  const targetAvailable=()=>selectionEpoch===token&&actionNode.value===node&&nodes.value.some(row=>row.node_id===node);
  if(kind==='rotate-token'){
    if(rotationCorrupt.value){actionResult.value='轮换恢复记录损坏，失败关闭；请先显式清除损坏记录，再核对权威状态';return}
    if(rotationPending.value){actionResult.value=`存在待核验轮换：${rotationPending.value.node}（${rotationPending.value.state}），请先核验并明确处理`;return}
    try{await ElMessageBox.confirm(`轮换节点“${node}”的 Agent 令牌？旧令牌会立即失效，使用旧令牌的 Agent 将无法继续上报，直到配置新令牌。`,'轮换节点令牌',{type:'warning',confirmButtonText:'轮换',cancelButtonText:'取消'});}catch{return}
    if(actionBusy.value||!alive||props.context.signal.aborted||selectionEpoch!==token||actionNode.value!==node||!nodes.value.some(row=>row.node_id===node))return;
  }
  actionBusy.value=kind;actionResult.value='';rotatedToken.value='';rotatedNode.value='';
  const baselineVersion=kind==='rotate-token'?nodes.value.find(row=>row.node_id===node)?.token_version:undefined;
  if(kind==='rotate-token'){
    if(typeof baselineVersion!=='number'||!Number.isSafeInteger(baselineVersion)||baselineVersion<0){actionResult.value='缺少合法 baseline token_version，已停止轮换';actionBusy.value='';return}
    rotationPending.value={node,baseline:baselineVersion,state:'UNKNOWN'};
    if(!saveRotationPending()){rotationPending.value=null;actionResult.value='无法保存待核验轮换身份，已停止轮换请求';actionBusy.value='';return}
  }
  try{
    const result=await props.context.post<Record<string,unknown>>(`/api/v63/service-nodes/${encodeURIComponent(node)}/${kind}`,{});
    if(kind==='rotate-token'){
      if(!targetAvailable())throw new Error('节点已切换，旧令牌响应已丢弃');
      const payload=result as {node?:{node_id?:string;token_version?:number};agent_token?:string;token_version?:number};
      if(payload.node?.node_id!==node)throw new Error('轮换响应节点身份不一致');
      if(!payload.agent_token)throw new Error('轮换响应未返回一次性令牌');
      rotationPending.value=null;saveRotationPending();rotatedNode.value=node;rotatedToken.value=payload.agent_token;
      actionResult.value=`节点 ${node} 令牌已轮换，令牌版本 ${payload.token_version??payload.node?.token_version??'未提供'}。新令牌只显示一次，请立即配置到 Agent；关闭或切换节点后清除。`;
    }else{
      if(!targetAvailable())return;
      const payload=result as {network_tested?:boolean;network_reachable?:boolean;network_error?:string;heartbeat_online?:boolean;heartbeat_status?:string;heartbeat_age_seconds?:number|null;authentication_status?:string;node_id?:string};
      if(payload.node_id&&payload.node_id!==node)throw new Error('连接测试响应节点身份不一致');
      const network=payload.network_tested!==true?'网络未测试':payload.network_reachable===true?'网络可达':payload.network_reachable===false?'网络不可达':'网络结果未知';
      const heartbeat=payload.heartbeat_online===true?'心跳在线':nodeStatusMeta(payload.heartbeat_status).label;
      const age=heartbeatAgeText(payload.heartbeat_age_seconds,payload.heartbeat_status);
      const authentication=payload.authentication_status==='NOT_CHECKED'?' · 本次未校验 Agent 认证':'';
      actionResult.value=`节点 ${node} 连接测试：${network} · ${heartbeat} · ${age}${payload.network_error?` · ${payload.network_error}`:''}${authentication}`;
    }
  }catch(e){if(kind==='rotate-token'){rotationPending.value={node,baseline:baselineVersion,state:'UNKNOWN'};saveRotationPending();if(targetAvailable())actionResult.value=`令牌轮换结果未知：${e instanceof Error?e.message:'未知错误'}。原令牌版本 ${baselineVersion??'未提供'}；已记录待核验，禁止直接重复轮换。`;}else if(targetAvailable())actionResult.value=`连接测试失败：${e instanceof Error?e.message:'未知错误'}`;}
  finally{actionBusy.value=''}
}
async function deleteNode(targetNodeId?:string){
  const requested=targetNodeId||actionNode.value;
  if(!requested||actionBusy.value||deleteConfirming||!props.context.delete||!nodes.value.some(row=>row.node_id===requested))return;
  if(targetNodeId&&actionNode.value!==targetNodeId)chooseActionNode(targetNodeId);
  if(actionNode.value!==requested)return;
  const node=requested,token=selectionEpoch;
  deleteConfirming=true;
  try{
    try{await ElMessageBox.confirm(`删除节点登记“${node}”？活动任务、租约或服务端保护存在时将被拒绝。`,'删除节点',{type:'warning',confirmButtonText:'删除',cancelButtonText:'取消'});}catch{return}
    if(actionBusy.value||!alive||props.context.signal.aborted||selectionEpoch!==token||actionNode.value!==node||!nodes.value.some(row=>row.node_id===node))return;
    actionBusy.value='delete';actionResult.value='';rotatedToken.value='';
    try{const result=await props.context.delete<{ok?:boolean;node_id?:string}>(`/api/v63/service-nodes/${encodeURIComponent(node)}`);if(result?.ok!==true||result.node_id!==node)throw new Error('删除响应节点身份不一致');if(detailNodeId.value===node)detailNodeId.value='';noticeSuccess(node);}
    catch(e){if(actionNode.value===node&&nodes.value.some(row=>row.node_id===node))actionResult.value=`删除节点失败：${e instanceof Error?e.message:'未知错误'}`}
    finally{actionBusy.value=''}
  }finally{deleteConfirming=false}
}
async function createNode(){
  if(!nodeCreate.value||nodeSaving.value||!props.context.post)return;
  nodeSaving.value=true;actionResult.value='';rotatedToken.value='';rotatedNode.value='';
  const body={...nodeCreate.value,agent_url:nodeCreate.value.agent_url.trim()};
  try{const result=await props.context.post<{node?:{node_id?:string};agent_token?:string;token_version?:number}>(`/api/v63/service-nodes`,body);const nodeId=String(result?.node?.node_id||'');if(!nodeId||nodeId!==body.node_id)throw new Error('创建响应缺少匹配的节点身份');if(!result.agent_token)throw new Error('创建响应未返回一次性令牌');rotatedNode.value=nodeId;rotatedToken.value=result.agent_token;actionResult.value=`节点 ${nodeId} 已创建，令牌版本 ${result.token_version??'未提供'}。新令牌只显示一次。`;nodeCreate.value=null;await load();}
  catch(e){actionResult.value=`创建节点失败：${e instanceof Error?e.message:'未知错误'}`}
  finally{nodeSaving.value=false}
}
function openNodeEdit(targetNodeId?:string){
  const requested=targetNodeId||actionNode.value;
  if(!requested||actionBusy.value)return;
  if(targetNodeId&&actionNode.value!==targetNodeId)chooseActionNode(targetNodeId);
  if(actionNode.value!==requested)return;
  const node=nodes.value.find(row=>row.node_id===requested);if(!node)return;
  nodeEditInvalid.value='';
  nodeEdit.value={node_id:node.node_id,display_name:node.display_name||node.node_id,connection_mode:node.connection_mode||'agent',placement:node.placement||'unclassified',agent_url:node.agent_url||''};
}
async function saveNodeEdit(){
  if(!nodeEdit.value||nodeEditInvalid.value||nodeSaving.value||!props.context.patch)return;
  nodeSaving.value=true;actionResult.value='';
  const edit=nodeEdit.value;
  const current=()=>nodeEdit.value?.node_id===edit.node_id&&!nodeEditInvalid.value&&actionNode.value===edit.node_id&&nodes.value.some(row=>row.node_id===edit.node_id);
  if(!alive||props.context.signal.aborted||!current()){nodeEditInvalid.value=`节点 ${edit.node_id} 已失效，原编辑表单已停用；请关闭后重新读取。`;nodeSaving.value=false;return}
  try{const result=await props.context.patch<{node_id?:string}>(`/api/v63/service-nodes/${encodeURIComponent(edit.node_id)}`,{display_name:edit.display_name,connection_mode:edit.connection_mode,placement:edit.placement,agent_url:edit.agent_url.trim()});if(result?.node_id!==edit.node_id)throw new Error('保存响应节点身份不一致');if(!current())return;actionResult.value=`节点 ${edit.node_id} 配置已保存。`;nodeEdit.value=null;await load();}
  catch(e){if(nodeEdit.value?.node_id===edit.node_id&&!nodeEditInvalid.value)actionResult.value=`保存节点配置失败：${e instanceof Error?e.message:'未知错误'}`}
  finally{nodeSaving.value=false}
}
function noticeSuccess(node:string){actionResult.value=`节点 ${node} 已删除。`;selectionEpoch++;actionNode.value='';void load();}
async function copyRotatedToken(){
  if(!rotatedToken.value)return;
  try{await navigator.clipboard.writeText(rotatedToken.value);actionResult.value='一次性令牌已复制到剪贴板；关闭或切换节点后清除。';}catch{actionResult.value='复制失败，请手动选择令牌文本。'}
}
// Installation guidance uses the real Agent entry point and flags, so an operator
// can register the node without guessing. The center address is this page's origin.
const controlPlane=computed(()=>typeof window==='undefined'?'':window.location.origin);
const agentCommand=computed(()=>['python node_agent.py',
  `--control-plane ${controlPlane.value||'<中心地址>'}`,
  `--node-id ${rotatedNode.value||'<node-id>'}`,
  `--token ${rotatedToken.value||'<一次性令牌>'}`,
  '--data-dir <节点数据目录>',
  '--capabilities training.prepare'].join(' '));
async function copyAgentCommand(){
  if(!agentCommand.value)return;
  try{await navigator.clipboard.writeText(agentCommand.value);actionResult.value='启动命令已复制；令牌只显示一次，请立即配置到节点。';}catch{actionResult.value='复制失败，请手动选择命令文本。'}
}
watch(actionNode,(node,previous)=>{rotatedToken.value='';rotatedNode.value='';if(node&&node!==previous)actionResult.value='';});
function chooseActionNode(nodeId:string){if(actionBusy.value||actionNode.value===nodeId)return;selectionEpoch++;actionNode.value=nodeId}
function startRefresh(){if(refreshTimer!==undefined)return;refreshTimer=window.setInterval(()=>{if(document.visibilityState==='visible')void load()},30_000)}
function stopRefresh(){if(refreshTimer!==undefined){window.clearInterval(refreshTimer);refreshTimer=undefined}}
function onVisibilityChange(){if(document.visibilityState==='visible')void load()}
function dispose(){rotatedToken.value='';rotatedNode.value='';detailNodeId.value='';alive=false;selectionEpoch++;stopRefresh();document.removeEventListener('visibilitychange',onVisibilityChange);controller?.abort();props.context.signal.removeEventListener('abort',dispose)}
onMounted(()=>{loadRotationPending();props.context.signal.addEventListener('abort',dispose,{once:true});document.addEventListener('visibilitychange',onVisibilityChange);startRefresh();void load()});onUnmounted(dispose);
</script>
<template><section class="catalog-preview node-overview" aria-label="服务节点只读总览" :aria-busy="busy||!!actionBusy||nodeSaving">
 <header v-show="!shellHeading" class="node-page-heading">
  <div v-if="!shellHeading" class="node-page-heading-main"><WorkspaceBackButton label="返回服务节点与算力" @click="context.returnToManagement"/><div><p class="preview-eyebrow">计算资源 / 服务节点</p><h1>服务节点与算力</h1><p>查看节点心跳、资源与已上报能力。</p></div></div>
  <Teleport to="#workspace-page-actions" :disabled="!shellHeading">
   <div class="node-heading-actions">
    <el-button class="workspace-action-ghost" :icon="Refresh" :loading="busy" @click="load">刷新节点</el-button>
    <el-button type="primary" :disabled="!!actionBusy||!context.post" @click="nodeCreate={node_id:'',display_name:'',connection_mode:'agent',placement:'unclassified',agent_url:''}">新增节点</el-button>
   </div>
  </Teleport>
 </header>
 <div v-if="context.openResource||context.openConfiguration" class="preview-actions resource-entries"><el-button v-if="context.openResource" @click="context.openResource('training')">训练资源与环境</el-button><el-button v-if="context.openResource" @click="context.openResource('conversion')">转换资源与环境</el-button><el-button v-if="context.openResource" @click="context.openResource('models')">AI 模型服务</el-button><el-button v-if="context.openResource" @click="context.openResource('nodes')">完整节点管理</el-button><el-button v-if="context.openConfiguration" @click="context.openConfiguration()">配置中心</el-button></div>
  <div class="node-toolbar"><router-link class="node-env-link" :to="{name:'training-environments-native',params:{projectId:context.projectId}}">训练环境与母模型</router-link><el-input v-model="query" aria-label="搜索节点" placeholder="搜索节点名称或 ID" clearable/><el-select v-model="status" aria-label="节点状态" placeholder="全部状态"><el-option label="全部状态" value=""/><el-option label="在线" value="ONLINE"/><el-option label="离线" value="OFFLINE"/><el-option label="已停用" value="DISABLED"/><el-option label="未收到心跳" value="NEVER_CONNECTED"/></el-select><el-select v-model="capability" aria-label="节点能力" placeholder="全部能力"><el-option label="全部能力" value=""/><el-option v-for="item in capabilities" :key="item" :label="item" :value="item"/></el-select></div>
 <div class="node-actions" role="group" aria-label="单节点操作"><span class="node-action-label">单节点操作</span><el-select :model-value="actionNode" :disabled="!!actionBusy" aria-label="选择操作节点" placeholder="选择一个节点" size="small" @update:model-value="chooseActionNode"><el-option v-for="node in nodes" :key="node.node_id" :label="node.display_name||node.node_id" :value="node.node_id"/></el-select><span class="node-selection-count" aria-live="polite">已选择 {{actionNode?1:0}} 个节点（单选）</span><el-button size="small" :disabled="!actionNode||!!actionBusy||!context.post" :loading="actionBusy==='connectivity-test'" @click="runNodeAction('connectivity-test')">连接测试</el-button><el-button size="small" type="warning" plain :disabled="!actionNode||!!actionBusy||!context.post" :loading="actionBusy==='rotate-token'" @click="runNodeAction('rotate-token')">轮换令牌</el-button><el-button size="small" :disabled="!actionNode||!!actionBusy||!context.patch" @click="openNodeEdit()">编辑节点</el-button><el-button size="small" type="danger" plain :disabled="!actionNode||!!actionBusy||!context.delete" :loading="actionBusy==='delete'" @click="deleteNode()">删除节点</el-button></div><p v-if="actionResult" role="status" class="node-action-result">{{actionResult}}</p><div v-if="rotationCorrupt" class="node-token-once"><el-alert title="轮换恢复记录损坏，失败关闭；这不证明原轮换未执行" type="error" :closable="false"/><el-button size="small" @click="clearRotationPending">清除损坏记录</el-button></div><div v-if="rotationPending" class="node-token-once"><el-alert :title="`待核验轮换：${rotationPending.node}（${rotationPending.state}）`" type="warning" :closable="false"/><el-button size="small" :loading="actionBusy==='verify-rotation'" @click="verifyRotation">核验轮换状态</el-button><el-button size="small" @click="clearRotationPending">确认已处理并清除</el-button></div><div v-if="rotatedToken&&rotatedNode" class="node-token-once"><el-input :model-value="rotatedToken" readonly aria-label="一次性 Agent 令牌"/><el-button size="small" @click="copyRotatedToken">复制令牌</el-button></div><details v-if="rotatedToken&&rotatedNode" class="agent-guide"><summary>Agent 安装注册指引</summary><ol><li>在目标服务器准备好本平台代码与 Python 3.12 环境（入口为仓库根目录的 <code>node_agent.py</code>）。</li><li>用刚生成的一次性令牌启动 Agent，令牌只显示一次：</li></ol><pre>{{agentCommand}}</pre><el-button size="small" @click="copyAgentCommand">复制启动命令</el-button><p>中心地址取自当前页面来源；若 Agent 经反向代理或 NAT 单向连出，请改成它能访问到的中心地址，并可在节点配置中留空 Agent 地址——此时中心只按心跳判断在线，不会把无法反向探测当作离线。</p><p>Agent 以固定间隔上报心跳与资源；训练资格还取决于该节点的能力、训练环境探测与调度证据，本页不推断。</p></details>
<div class="node-query-summary"><span>当前筛选 {{ filtered.length }} / {{ loaded?nodes.length:'—' }} 个节点</span><span>{{ updated?'快照读取于 '+updated:'尚未读取快照' }} · 每 30 秒自动更新（页面可见时）</span></div>
 <dl v-if="loaded&&nodes.length" class="node-fleet-summary" aria-label="算力概览">
  <div><dt>节点</dt><dd>{{ summary.total }}</dd></div>
  <div><dt>在线</dt><dd>{{ summary.online }}</dd></div>
  <div><dt>心跳超 5 分钟</dt><dd :class="{warn:summary.stale>0}">{{ summary.stale }}</dd></div>
  <div><dt>已上报 GPU</dt><dd>{{ summary.gpu }}</dd></div>
  <div><dt>CUDA 已上报可用</dt><dd>{{ summary.cuda }}</dd></div>
  <div><dt>中央持久任务</dt><dd>{{ summary.centralTasks }}</dd></div><div><dt>Agent 上报任务</dt><dd>{{ summary.reportedTasks }}</dd></div>
 </dl>
 <p v-if="loaded&&nodes.length" class="node-fleet-note">在线与心跳只说明连接证据；中央持久任务与 Agent 上报任务来自不同来源，未合并为精确执行总数；可调度、环境就绪与 GPU 可训练资格需各自的服务端证据，本页不推断。</p>
 <el-alert v-if="error" :title="error" type="error" :closable="false"/>
 <p v-if="error&&loaded&&nodes.length" class="node-stale-note" role="status">当前显示上次成功读取的节点快照（{{updated||'读取时间未提供'}}）；本次刷新失败，节点列表可能不是最新。</p>
 <el-skeleton v-if="busy&&!loaded" :rows="8" animated/>
 <el-empty v-else-if="!error&&!filtered.length" :description="nodes.length?'没有匹配的服务节点':'暂无已登记的服务节点'"/>
<div class="node-card-grid" :aria-busy="busy"><div v-for="node in filtered" :key="node.node_id" class="node-card-item"><el-button class="node-card-select" size="small" :type="actionNode===node.node_id?'primary':'default'" plain :aria-pressed="actionNode===node.node_id" :disabled="!!actionBusy" @click="chooseActionNode(node.node_id)">{{actionNode===node.node_id?'当前操作节点':'选择为操作节点'}}</el-button><ServiceNodeCard :node="node" :selected="actionNode===node.node_id" @select="chooseActionNode" @view="openDetailNode" @edit="openNodeEdit" @delete="deleteNode" @connect="id=>runNodeAction('connectivity-test',id)" @rotate="id=>runNodeAction('rotate-token',id)"/></div></div>
<el-dialog :model-value="!!nodeCreate" title="新增服务节点" width="min(520px,95vw)" :close-on-click-modal="!nodeSaving" @close="nodeCreate=null"><template v-if="nodeCreate"><label>节点 ID<el-input v-model="nodeCreate.node_id" aria-label="节点 ID"/></label><label>显示名称<el-input v-model="nodeCreate.display_name" aria-label="显示名称"/></label><label>连接模式<el-select v-model="nodeCreate.connection_mode" aria-label="连接模式"><el-option label="本机" value="local"/><el-option label="Agent" value="agent"/></el-select></label><label>部署位置<el-select v-model="nodeCreate.placement" aria-label="部署位置"><el-option label="中心" value="center"/><el-option label="边缘" value="edge"/><el-option label="未分类" value="unclassified"/></el-select></label><label>Agent 地址<el-input v-model="nodeCreate.agent_url" aria-label="Agent 地址" placeholder="http://10.0.0.12:8722"/></label><p class="node-hint">Agent 地址用于中心主动探测连通性。仅经 NAT 单向连出的节点可留空：心跳仍能证明在线，但中心无法主动探测网络。创建后一次性令牌只显示一次，请立即配置到该节点的 Agent。</p><el-button type="primary" :loading="nodeSaving" :disabled="!nodeCreate.node_id.trim()" @click="createNode">创建节点</el-button></template></el-dialog>
<el-dialog :model-value="!!nodeEdit" title="编辑节点配置" width="min(520px,95vw)" :close-on-click-modal="!nodeSaving" @close="nodeEdit=null"><template v-if="nodeEdit"><p>节点 {{nodeEdit.node_id}}</p><el-alert v-if="nodeEditInvalid" :title="nodeEditInvalid" type="warning" :closable="false"/><label>显示名称<el-input v-model="nodeEdit.display_name" aria-label="显示名称"/></label><label>连接模式<el-select v-model="nodeEdit.connection_mode" aria-label="连接模式"><el-option label="本机" value="local"/><el-option label="Agent" value="agent"/></el-select></label><label>部署位置<el-select v-model="nodeEdit.placement" aria-label="部署位置"><el-option label="中心" value="center"/><el-option label="边缘" value="edge"/><el-option label="未分类" value="unclassified"/></el-select></label><label>Agent 地址<el-input v-model="nodeEdit.agent_url" aria-label="Agent 地址" placeholder="http://10.0.0.12:8722"/></label><p class="node-hint">留空表示该 Agent 只主动上报心跳，中心不做反向探测；此时“连接测试”只展示心跳与认证证据，不把无法探测当作离线。</p><p v-if="actionResult" role="status">{{actionResult}}</p><el-button type="primary" :loading="nodeSaving" :disabled="!!nodeEditInvalid||nodeSaving" @click="saveNodeEdit">保存</el-button></template></el-dialog>
<el-dialog :model-value="!!detailNode" :title="`节点详情 · ${detailNode?.display_name||detailNode?.node_id||''}`" width="min(880px,calc(100vw - 32px))" align-center append-to-body :close-on-click-modal="false" @close="detailNodeId=''">
  <template v-if="detailNode"><ServiceNodeCard :node="detailNode" variant="full"/></template>
  <template #footer>
   <el-button @click="detailNodeId=''">关闭</el-button>
   <el-button v-if="detailNode" :disabled="!!actionBusy||!context.post" @click="runNodeAction('connectivity-test',detailNodeId)">连接测试</el-button>
   <el-button v-if="detailNode" :disabled="!!actionBusy||!context.post" @click="runNodeAction('rotate-token',detailNodeId)">轮换令牌</el-button>
   <el-button v-if="detailNode" :disabled="!!actionBusy||!context.patch" @click="openNodeEdit(detailNodeId)">编辑节点</el-button>
   <el-button v-if="detailNode" type="danger" plain :disabled="!!actionBusy||!context.delete" @click="deleteNode(detailNodeId)">删除节点</el-button>
  </template>
 </el-dialog></section></template>
<style scoped>
.node-fleet-summary{display:grid;grid-template-columns:repeat(auto-fit,minmax(118px,1fr));gap:0;margin:0 0 8px;padding:10px 4px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-panel);background:var(--ui-surface);font-variant-numeric:tabular-nums}
.node-fleet-summary>div{min-width:0;padding:4px 12px;border-inline-start:1px solid var(--ui-border-soft)}
.node-fleet-summary>div:first-child{border-inline-start:0}
.node-fleet-summary dt{overflow-wrap:anywhere}
.node-fleet-summary dt{font-size:12px;color:var(--workspace-subtle,#686872)}
.node-fleet-summary dd{margin:4px 0 0;font-size:20px;font-weight:650;font-variant-numeric:tabular-nums}
.node-fleet-summary dd.warn{color:var(--el-color-warning)}
.node-fleet-note{margin:0 0 12px;font-size:12px;color:var(--workspace-muted,#52525b)}
.node-stale-note{margin:0 0 10px;color:var(--ui-danger);font-size:12px;line-height:1.6}
.node-hint{margin:2px 0 10px;font-size:12px;line-height:1.6;color:var(--workspace-muted,#52525b)}
.agent-guide{margin:10px 0 0;padding:12px 14px;border:1px solid var(--workspace-line,#e4e4e7);border-radius:8px;font-size:12px;line-height:1.7;color:var(--workspace-muted,#52525b)}
.agent-guide summary{cursor:pointer;font-weight:600;color:var(--workspace-text,#18181b)}
.agent-guide ol{margin:8px 0;padding-left:20px}
.agent-guide pre{margin:8px 0;padding:10px 12px;background:var(--workspace-page,#f4f4f5);border-radius:6px;overflow:auto;font-size:12px;color:var(--workspace-text,#18181b);white-space:pre-wrap;overflow-wrap:anywhere}
.agent-guide p{margin:6px 0 0}
.agent-guide code{font-size:12px}
.node-page-heading{display:flex;align-items:center;justify-content:space-between;gap:20px;margin:0 0 20px}.node-page-heading-main{display:flex;align-items:center;gap:16px;min-width:0;flex-wrap:wrap}.node-page-heading-main>div{min-width:0}.node-page-heading h1{margin:0;font-size:24px;line-height:1.3;color:var(--workspace-text,#18181b)}.node-page-heading p:last-child{margin:5px 0 0;color:var(--workspace-muted,#52525b);font-size:13px}.node-heading-actions{display:flex;align-items:center;gap:10px;flex:none}.node-overview .node-toolbar{grid-template-columns:auto minmax(0,1fr) minmax(150px,180px) minmax(170px,210px);gap:10px;padding:12px 14px}.node-overview .node-actions{display:flex;align-items:center;flex-wrap:wrap;gap:8px;margin:12px 0}.node-action-label{font-size:12px;font-weight:600;color:var(--workspace-text,#18181b)}.node-overview .node-actions>.el-select{width:220px}.node-selection-count{font-size:12px;color:var(--workspace-muted,#52525b);font-variant-numeric:tabular-nums}.node-overview .node-query-summary{padding:12px 2px}.node-overview .node-card-item{min-width:0}.node-card-select{margin:0 0 8px}.node-overview .node-card[aria-current="true"]{border-color:var(--workspace-focus-ring,#2563eb);box-shadow:0 0 0 2px var(--workspace-focus-ring,#2563eb)}
@media(max-width:900px){.node-overview .node-toolbar{grid-template-columns:minmax(150px,1fr) minmax(200px,1.4fr)}.node-overview .node-toolbar>.el-input{grid-column:auto}.node-overview .node-toolbar>.el-button{grid-column:auto;justify-self:stretch}}
@media(max-width:620px){.node-page-heading{align-items:flex-start;flex-direction:column}.node-heading-actions{width:100%}.node-heading-actions>.el-button{flex:1}.node-overview .node-toolbar{grid-template-columns:1fr}.node-overview .node-toolbar>.el-input{grid-column:auto}.node-overview .node-actions>.el-select{width:100%}.node-overview .node-actions>*{max-width:100%}}
.node-overview .node-card-grid{grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:14px;align-items:stretch}
.node-overview .node-card-item{display:flex;flex-direction:column;min-width:0}
.node-overview .node-card-item>.node-card{flex:1}
.node-overview .node-card-select{--workspace-action-height:26px;min-height:26px;height:26px;margin:0 0 4px;padding:0 8px;font-size:11px;align-self:flex-start;opacity:.72}
.node-overview .node-card-item:hover .node-card-select,.node-overview .node-card-item:focus-within .node-card-select{opacity:1}
.node-overview .node-actions{gap:6px;margin:8px 0;padding:8px 10px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-control);background:var(--ui-surface)}
.node-overview .node-actions>.el-select{width:190px}
.node-overview .node-actions .el-button{margin:0}
@media(max-width:900px){.node-overview .node-card-grid{grid-template-columns:repeat(auto-fill,minmax(230px,1fr))}}
@media(max-width:620px){.node-overview .node-card-grid{grid-template-columns:1fr}.node-overview .node-actions{padding:8px}}
</style>
