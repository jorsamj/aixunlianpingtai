<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref,shallowRef} from 'vue';
import type {DeliveryAsset,ModelDeliveryContext} from '../types/model-delivery';
import ReadOnlyFacts from '../components/ReadOnlyFacts.vue';
import OverflowActionMenu from '../components/OverflowActionMenu.vue';
const props=defineProps<{context:ModelDeliveryContext}>(),s=shallowRef(props.context.snapshot());
let alive=true,stop:(()=>void)|undefined;
const busy=computed(()=>Boolean(s.value.busy)||props.context.signal.aborted);
const canPublish=computed(()=>s.value.canPublish===true&&!busy.value&&!s.value.uncertain&&!s.value.awaitingReadback);
const partial=computed(()=>s.value.weightStatus?.toUpperCase()==='PARTIAL'||s.value.versionStatus?.toUpperCase()==='PARTIAL');
const mode=computed(()=>s.value.mode?({local:'本地管理',external:'外部交付'}[s.value.mode.toLowerCase()]||s.value.mode):'原交付模式未提供');
const historyOpen=ref(false);
const currentStage=computed(()=>{
  if(s.value.uncertain)return '发布结果尚未确认';
  if(s.value.awaitingReadback)return '等待发布状态读回';
  if(String(s.value.versionStatus||'').toUpperCase()==='PUBLISHED'){
    return s.value.requiresSync===false?'交付完成':'版本已登记，权重待交付';
  }
  if(s.value.preflight?.ready===true)return '预检通过，尚未发布';
  if(s.value.preflight?.ready===false)return '发布预检未通过';
  return '正在读取交付状态';
});
const blockers=computed(()=>{
  const items:string[]=[];
  if(s.value.uncertain)items.push('发布请求结果未知，先核验原发布状态与 Version / Weight 身份，不能重复提交。');
  if(s.value.awaitingReadback)items.push('发布请求已返回，最终结果仍待原 Owner 读回。');
  if(s.value.preflight?.ready===false&&s.value.preflight.message)items.push(s.value.preflight.message);
  const review=s.value.current.filter(row=>row.reviewRequired);
  if(review.length)items.push(`${review.length} 份权重需要人工核对身份或映射，不能把远端已登记当作已读回确认。`);
  return items;
});
const nextStep=computed(()=>{
  if(s.value.uncertain)return '查询原发布状态';
  if(s.value.awaitingReadback)return '等待状态读回';
  if(s.value.preflight?.ready===false)return '先完成发布预检与映射';
  if(s.value.canPublish)return '核对交付范围后确认同步';
  if(String(s.value.versionStatus||'').toUpperCase()==='PUBLISHED'&&s.value.requiresSync===false)return '核对历史发布记录或关闭窗口';
  return '刷新状态，核对当前资产';
});
const historyRows=computed(()=>[...s.value.current,...s.value.historical]);
const statusLabels:Record<string,string>={DRAFT:'草稿',PENDING:'待同步',PUBLISHED:'已发布',SYNCED:'已同步',PARTIAL:'部分交付',UNKNOWN:'待确认',FAILED:'失败',BLOCKED:'已阻止',BLOCKED_CONFIG:'配置未通过',SKIPPED:'已跳过',NOT_SYNCED:'未同步',NOT_PUBLISHED:'未发布',COMPLETED:'已完成',UPLOADED:'已上传',READY:'就绪',AVAILABLE:'可用',NOT_VERIFIED:'未验证',VERIFIED:'已验证',IDENTITY_VERIFIED:'身份已验证',PENDING_VERIFICATION:'待验证',RECORDED:'已记录',REVIEW_REQUIRED:'需人工核对'};
const statusLabel=(value?:string)=>{const raw=String(value||'');return statusLabels[raw.toUpperCase()]||raw||'未提供'};
const roleLabels:Record<string,string>={CONFIRMED_OWNER:'当前交付',AUTOMATIC_CURRENT:'自动当前交付',HISTORICAL:'历史成果',SINGLE_CANDIDATE:'自动交付候选',UNVERIFIED:'未验证登记',UNSELECTED:'未选中'};
const roleLabel=(value?:string)=>{const raw=String(value||'');return roleLabels[raw.toUpperCase()]||raw||'交付角色未提供'};
const tagText=(value:string[]|null|undefined)=>!Array.isArray(value)?'未记录':value.length?value.join('、'):'已记录空类别集合';
const fields=(row:DeliveryAsset):[string,unknown][]=>[['Artifact ID',row.artifactId],['Weight ID',row.weightId],['同步状态',statusLabel(row.status)],['OSS 上传状态',statusLabel(row.storageStatus)],['远端身份验证',statusLabel(row.identityStatus)],['算力分类 ID',row.computePlatformId],['芯片',row.chipCode],['SHA256',row.sha256],['大小（字节）',row.sizeBytes]];
function dispose(){stop?.();stop=undefined;props.context.signal.removeEventListener('abort',dispose)}
onMounted(()=>{if(props.context.signal.aborted)return;stop=props.context.subscribe(value=>{if(alive&&!props.context.signal.aborted)s.value=value});props.context.signal.addEventListener('abort',dispose,{once:true})});
onBeforeUnmount(()=>{alive=false;dispose()});
</script>
<template><section class="model-delivery" aria-label="模型交付工作台" :aria-busy="Boolean(s.busy)">
 <header class="delivery-header"><div><small>单版本模型交付</small><h2>{{ s.algorithmName||s.algorithmId }}</h2><p>{{ s.versionName||s.versionId }} · 项目 {{ s.projectId }} · {{ mode }}</p></div><div class="header-actions"><el-tag effect="plain" :type="currentStage==='交付完成'?'success':currentStage.includes('待核验')||currentStage.includes('尚未确认')||currentStage.includes('未通过')?'danger':currentStage.includes('尚未发布')?'info':'warning'">{{ currentStage }}</el-tag></div></header>
 <div class="delivery-status" aria-label="当前交付阶段">
  <div><span>当前阶段</span><strong>{{ currentStage }}</strong></div>
  <div><span>版本登记</span><strong>{{ statusLabel(s.versionStatus) }}</strong></div>
  <div><span>权重交付</span><strong>{{ statusLabel(s.weightStatus) }}</strong></div>
  <div><span>本次资产</span><strong>{{ s.currentTotal??s.current.length }}</strong></div>
 </div>
 <el-alert v-if="s.error" :title="s.error" type="error" :closable="false"/>
 <el-alert v-if="partial" title="部分交付" type="warning" :closable="false"><p>Version 登记与各 Weight 状态分别核验；保留原已完成事实和待处理项。</p></el-alert>
 <section v-if="blockers.length||nextStep" class="delivery-next" aria-label="阻断与下一步">
  <div><h3>当前需要你先处理</h3><ul v-if="blockers.length"><li v-for="item in blockers" :key="item">{{ item }}</li></ul><p v-else>当前没有已识别的发布阻断。</p><p v-if="s.message" class="delivery-message" role="status">{{ s.message }}</p></div>
  <div class="delivery-next-action"><span>下一步</span><strong>{{ nextStep }}</strong></div>
 </section>
 <section class="delivery-admission" aria-label="原发布准入"><div><strong>{{ s.preflight?.ready===true?'原发布预检通过':s.preflight?.ready===false?'原发布预检尚未通过':'正在读取发布准入事实' }}</strong><el-tag v-if="s.preflight?.ready===true" size="small" effect="plain" class="admission-tag">仅预检，尚未发布</el-tag></div><p class="admission-note">{{ s.preflight?.message || (s.preflight?.ready===true?'预检通过只表示可以提交；Version 登记与 Weight 是否实际发布以当前状态和原 Owner 读回为准。':'预检未通过的原因以原发布 Owner 返回为准。') }}</p></section>
 <main class="delivery-assets" aria-label="当前版本模型资产"><div class="section-heading"><h3>本次交付资产</h3><span>文件、目标、大小与同步/交付状态</span></div>
  <p v-if="!s.current.length" class="delivery-empty">{{ s.busy?'正在读取当前资产与交付状态…':'当前未提供可交付资产；不能据此认定上传或发布完成。' }}</p>
  <el-table v-else :data="s.current" row-key="artifactId" max-height="460" empty-text="当前版本没有可交付资产">
   <el-table-column type="expand" width="42"><template #default="{row}"><div class="delivery-technical"><ReadOnlyFacts compact two-column :truncate="['Artifact ID','Weight ID','SHA256']" :fields="fields(row)"/><p>请求记录、提交回执、远端读回是不同证据；远端未返回类别不表示已验证。</p></div></template></el-table-column>
   <el-table-column label="产物文件" min-width="200"><template #default="{row}"><strong class="workspace-ellipsis" :title="row.fileName||row.artifactId">{{row.fileName||row.artifactId||'名称未提供'}}</strong><small class="delivery-secondary">{{row.metadata?.width||'未知'}} × {{row.metadata?.height||'未知'}} · {{row.metadata?.yoloVersion||'框架未记录'}}</small></template></el-table-column>
   <el-table-column label="目标 / 交付" min-width="150"><template #default="{row}"><span>{{row.target||'目标未提供'}}</span><small class="delivery-secondary">{{row.chipCode||'通用'}} · {{roleLabel(row.role)}}</small></template></el-table-column>
   <el-table-column label="大小" width="95"><template #default="{row}">{{row.sizeBytes==null?'未提供':row.sizeBytes+' B'}}</template></el-table-column>
   <el-table-column label="同步状态" min-width="140"><template #default="{row}"><el-tag type="info" effect="plain">{{statusLabel(row.status)}}</el-tag><small v-if="row.reviewRequired" class="delivery-warning">需人工核对身份</small><small v-if="row.lastError" class="delivery-error">{{row.lastError}}</small></template></el-table-column>
   <el-table-column label="交付状态" min-width="170"><template #default="{row}"><span>{{roleLabel(row.role)}}</span><small class="delivery-secondary">OSS {{statusLabel(row.storageStatus)}} · 身份 {{statusLabel(row.identityStatus)}}</small><small v-if="row.note" class="delivery-secondary">{{row.note}}</small></template></el-table-column>
  </el-table>
  <p v-if="s.truncated" class="delivery-footnote">当前为有界资产摘要；本次读取未包含全部历史记录。</p>
 </main>
 <footer class="delivery-footer"><p>OSS 上传、Version 登记、Weight 同步及目标硬件验证分别记录。查询状态不会发布；只有明确确认才由原 Owner 提交。</p><div class="header-actions">
  <el-button :disabled="busy" :loading="s.busy==='checking'" @click="context.actions.refresh()">刷新状态</el-button>
  <OverflowActionMenu label="更多交付操作">
   <el-dropdown-item v-if="context.actions.remoteCheck" :disabled="busy||s.uncertain||s.awaitingReadback" @click="context.actions.remoteCheck()">核对远端状态</el-dropdown-item>
   <el-dropdown-item @click="historyOpen=true">发布记录</el-dropdown-item>
   <el-dropdown-item v-if="context.actions.configure" divided @click="context.actions.configure()">平台对接配置</el-dropdown-item>
   <el-dropdown-item v-if="context.actions.storage" @click="context.actions.storage()">模型产物存储配置</el-dropdown-item>
   <el-dropdown-item v-if="context.actions.rollback" divided class="workspace-menu-danger" @click="context.actions.rollback()">回退上一版本</el-dropdown-item>
  </OverflowActionMenu>
  <el-button v-if="context.actions.close" :disabled="context.signal.aborted" @click="context.actions.close()">返回</el-button>
  <el-button type="primary" :disabled="!canPublish" :loading="s.busy==='publishing'" @click="context.actions.publish()">确认同步到新畅联</el-button>
 </div></footer>
 <el-dialog v-model="historyOpen" title="发布记录" width="min(900px,calc(100vw - 48px))" align-center append-to-body>
  <p>当前交付 {{s.current.length}} 份 · 历史成果 {{s.historicalTotal??s.historical.length}} 份。历史成果不参与本次同步。</p>
  <el-table :data="historyRows" row-key="artifactId" max-height="440" empty-text="当前没有可显示的发布记录">
   <el-table-column label="文件" min-width="190"><template #default="{row}"><strong class="workspace-ellipsis">{{row.fileName||row.artifactId||'名称未提供'}}</strong><small class="delivery-secondary">{{row.target||'目标未提供'}}</small></template></el-table-column>
   <el-table-column label="交付角色" width="130"><template #default="{row}">{{roleLabel(row.role)}}</template></el-table-column>
   <el-table-column label="状态" min-width="150"><template #default="{row}">{{statusLabel(row.status)}} · {{roleLabel(row.role)}}</template></el-table-column>
   <el-table-column label="证据" min-width="170"><template #default="{row}"><small class="delivery-secondary">Weight {{row.weightId||'未确认'}}</small><small class="delivery-secondary">Artifact {{row.artifactId||'未登记'}}</small></template></el-table-column>
  </el-table>
  <template #footer><el-button @click="historyOpen=false">关闭</el-button></template>
 </el-dialog>
</section></template>
<style scoped>
.model-delivery{display:flex;flex-direction:column;min-width:0;background:var(--el-bg-color,#fff);color:var(--el-text-color-primary,#303133)}.delivery-header{display:flex;align-items:center;justify-content:space-between;gap:16px;padding:18px 20px;border-bottom:1px solid var(--el-border-color-lighter,#ebeef5)}.delivery-header h2{font-size:20px;margin:5px 0}.delivery-header p,.delivery-header small{margin:0;font-size:12px;line-height:1.6;color:var(--el-text-color-secondary,#777);overflow-wrap:anywhere}.header-actions{display:flex;gap:8px;flex-wrap:wrap;align-items:center}.header-actions :deep(.el-button){margin:0}.delivery-overview{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;padding:16px 20px;background:var(--el-fill-color-lighter,#fafafa)}.delivery-overview section{border:1px solid var(--el-border-color-lighter,#ebeef5);padding:12px;background:var(--el-bg-color,#fff);border-radius:8px;min-width:0}.delivery-overview span{display:block;font-size:12px;color:var(--el-text-color-secondary,#777)}.delivery-overview strong{display:block;margin-top:7px;font-size:16px;overflow-wrap:anywhere}.delivery-notice{padding:12px 20px;font-size:13px;line-height:1.6;overflow-wrap:anywhere}.delivery-notice p{margin:4px 0 0}.warning{background:var(--el-color-warning-light-9,#fdf6ec)}.error{background:var(--el-color-danger-light-9,#fef0f0);color:var(--el-color-danger,#f56c6c)}.delivery-admission{padding:14px 20px;border-bottom:1px solid var(--el-border-color-lighter,#ebeef5);font-size:13px;line-height:1.6}.delivery-admission p{margin:5px 0 10px}.delivery-assets{padding:16px 20px;min-width:0}.section-heading{display:flex;justify-content:space-between;gap:12px;align-items:baseline;margin-bottom:14px}.section-heading h3{font-size:16px;margin:0}.section-heading span{font-size:12px;color:var(--el-text-color-secondary,#777)}.delivery-asset{border:1px solid var(--el-border-color-lighter,#ebeef5);border-radius:8px;padding:16px;margin-bottom:14px;overflow-wrap:anywhere}.delivery-asset>header{display:flex;justify-content:space-between;gap:12px;align-items:flex-start;margin-bottom:14px}.delivery-asset h4{font-size:14px;margin:0 0 6px}.delivery-asset header p{font-size:12px;color:var(--el-text-color-secondary,#777);margin:0}.delivery-asset :deep(.readonly-facts){font-size:13px;grid-template-columns:minmax(120px,.7fr) minmax(0,1.3fr)}.delivery-asset :deep(dd){overflow-wrap:anywhere}.asset-review{padding:9px;background:var(--el-color-warning-light-9,#fdf6ec);font-size:12px}.asset-error{color:var(--el-color-danger,#f56c6c);font-size:13px}.delivery-evidence{border-top:1px solid var(--el-border-color-lighter,#ebeef5);padding-top:12px;margin-top:12px;font-size:12px}.delivery-evidence summary{cursor:pointer;font-weight:600;margin-bottom:10px}.delivery-evidence p,.delivery-footnote{color:var(--el-text-color-secondary,#777);font-size:12px;line-height:1.6}.delivery-history{margin:0 20px 18px;padding:12px;border:1px solid var(--el-border-color-lighter,#ebeef5);border-radius:8px;font-size:13px}.delivery-history summary{cursor:pointer}.delivery-history article{border-top:1px solid var(--el-border-color-lighter,#ebeef5);padding-top:8px;margin-top:12px;overflow-wrap:anywhere}.delivery-footer{border-top:1px solid var(--el-border-color-lighter,#ebeef5);padding:14px 20px;display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap}.delivery-footer>p{font-size:12px;line-height:1.6;color:var(--el-text-color-secondary,#777);flex:1;min-width:230px;margin:0}
@media(max-width:900px){.delivery-overview{grid-template-columns:repeat(2,minmax(0,1fr))}.delivery-header{align-items:flex-start;flex-wrap:wrap}.delivery-footer .header-actions{width:100%;justify-content:flex-end}}@media(max-width:600px){.delivery-header,.delivery-assets,.delivery-admission,.delivery-notice,.delivery-footer{padding:12px}.delivery-overview{padding:12px;gap:8px}.delivery-overview strong{font-size:14px}.section-heading{flex-direction:column;gap:5px}.delivery-asset{padding:12px}.delivery-asset :deep(.readonly-facts){grid-template-columns:minmax(100px,.8fr) minmax(0,1.2fr);font-size:12px}.delivery-history{margin:0 12px 12px}}
.delivery-header>div,.delivery-asset>header>div{min-width:0}
.delivery-header h2,.delivery-asset h4{overflow-wrap:anywhere}
.admission-tag{margin-left:8px;vertical-align:middle}
.admission-note{font-size:12px;color:var(--el-text-color-secondary,#777)}
.delivery-asset :deep(.readonly-facts.twoColumn){grid-template-columns:minmax(72px,.7fr) minmax(0,1.5fr) minmax(72px,.7fr) minmax(0,1.5fr);gap:4px 10px;font-size:12px}
.delivery-status{display:grid;grid-template-columns:1.25fr 1fr 1fr .8fr;gap:12px;padding:16px 20px;background:var(--ui-surface-muted)}
.delivery-status>div{min-width:0;padding:10px 12px;border:1px solid var(--ui-border);border-radius:10px;background:var(--ui-surface)}
.delivery-status span{display:block;color:var(--ui-text-secondary);font-size:12px}
.delivery-status strong{display:block;margin-top:6px;font-size:15px;overflow-wrap:anywhere}
.delivery-next{display:flex;align-items:flex-start;justify-content:space-between;gap:16px;padding:14px 20px;border-bottom:1px solid var(--ui-border-soft)}
.delivery-next h3{margin:0 0 6px;font-size:14px}
.delivery-next ul{margin:0;padding-inline-start:18px;color:var(--ui-warning);font-size:13px;line-height:1.7}
.delivery-next p{margin:0;color:var(--ui-text-secondary);font-size:13px}
.delivery-message{margin-top:6px!important;color:var(--ui-success)!important}
.delivery-next-action{flex:none;display:grid;gap:4px;text-align:end}
.delivery-next-action span{color:var(--ui-text-secondary);font-size:12px}
.delivery-next-action strong{font-size:13px;color:var(--ui-text)}
.delivery-admission>div:first-child{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.delivery-secondary{display:block;margin-top:2px;color:var(--ui-text-secondary);font-size:12px;overflow-wrap:anywhere}
.delivery-warning{display:block;margin-top:3px;color:var(--ui-warning);font-size:12px}
.delivery-error{display:block;margin-top:3px;color:var(--ui-danger);font-size:12px;overflow-wrap:anywhere}
.delivery-technical{display:grid;gap:6px;padding:4px 12px 8px;min-width:0}
.delivery-technical p{margin:0;color:var(--ui-text-secondary);font-size:12px}
.delivery-empty{margin:0;padding:18px;border:1px dashed var(--ui-border);border-radius:10px;color:var(--ui-text-secondary);font-size:13px;text-align:center}
.delivery-assets :deep(.el-table){border:1px solid var(--ui-border-soft);border-radius:10px}
@media(max-width:900px){.delivery-status{grid-template-columns:repeat(2,minmax(0,1fr))}.delivery-next{flex-direction:column}.delivery-next-action{text-align:start}}
@media(max-width:600px){.delivery-status{grid-template-columns:minmax(0,1fr)}.delivery-next{padding:12px}.delivery-status{padding:12px}}
</style>
