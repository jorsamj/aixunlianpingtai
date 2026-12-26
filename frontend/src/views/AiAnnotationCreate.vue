<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,ref,shallowRef,watch} from 'vue';
import type {AiAnnotationCreateContext} from '../types/ai-annotation-create';
import ReadOnlyFacts from '../components/ReadOnlyFacts.vue';
const props=defineProps<{context:AiAnnotationCreateContext;standalone?:boolean;dialogMode?:boolean}>(),s=shallowRef(props.context.snapshot());
const scrollBody=ref<HTMLElement>(),materials=ref<HTMLElement>(),configuration=ref<HTMLElement>(),advanced=ref<HTMLElement>(),hydration=ref<HTMLElement>(),confirmation=ref<HTMLElement>(),footer=ref<HTMLElement>(),recovery=ref<HTMLElement>();
const steps=[{id:1,title:'素材范围',description:'选择图片与跨页范围'},{id:2,title:'模型与配置',description:'模型、标签与推理设置'},{id:3,title:'核对与创建',description:'确认范围与实际推理配置'}];
const disabled=computed(()=>Boolean(s.value.busy)||props.context.signal.aborted);
const protocol=computed(()=>s.value.inferenceProtocol==='wevisone_detection'?'WeVisOne Detection Query':s.value.inferenceProtocol==='generic_prompt'?'通用视觉 Prompt':'以已选模型的配置为准');
const sameVerifiedScope=computed(()=>s.value.step===3&&s.value.confirmationReady===true&&!s.value.selectionPending
  &&!s.value.pending&&!s.value.busy&&!s.value.loading&&!s.value.error
  &&typeof s.value.selectedCount==='number'&&Number.isSafeInteger(s.value.selectedCount)&&s.value.selectedCount>0
  &&typeof s.value.confirmedCount==='number'&&Number.isSafeInteger(s.value.confirmedCount)&&s.value.confirmedCount>0
  &&s.value.selectedCount===s.value.confirmedCount);
const summaryFacts=computed<[string,unknown][]>(()=>{
 const rows:[string,unknown][]=[];
 if(!sameVerifiedScope.value){
  rows.push(['已选素材',s.value.selectedCount]);
  if(typeof s.value.confirmedCount==='number')rows.push(['已核对素材',s.value.confirmedCount]);
  else if(s.value.step===3&&typeof s.value.selectedCount==='number')rows.push(['已核对素材','待核验']);
 }
 if(s.value.excludedCount)rows.push(['跨页排除数量',s.value.excludedCount]);
 if(s.value.addedCount)rows.push(['已明确追加数量',s.value.addedCount]);
 rows.push(['模型服务',s.value.modelName],['置信度阈值',s.value.threshold]);
 if(s.value.step!==3)rows.push(['已选标签',s.value.labelCodes===undefined?undefined:`${s.value.labelCodes.length} 个`]);
 if(s.value.referenceCount)rows.push(['参考图',s.value.referenceCount]);
 return rows;
});
watch(()=>s.value.step,()=>void nextTick(()=>{if(scrollBody.value)scrollBody.value.scrollTop=0}));
let alive=true,stop:(()=>void)|undefined;
const nodes:HTMLElement[]=[];
function dispose(){stop?.();stop=undefined;for(const node of nodes){if([materials.value,configuration.value,advanced.value,hydration.value,confirmation.value,footer.value,recovery.value].some(host=>host?.contains(node)))node.remove()}nodes.length=0;props.context.signal.removeEventListener('abort',dispose)}
onMounted(()=>{
 if(props.context.signal.aborted)return;
 const slots=props.context.slots;
 if(slots){
 const bindings:[[HTMLElement|undefined,HTMLElement|undefined],...[HTMLElement|undefined,HTMLElement|undefined][]]=[[materials.value,slots.materials],[configuration.value,slots.configuration],[advanced.value,slots.advanced],[hydration.value,slots.hydration],[confirmation.value,slots.confirmation],[footer.value,slots.footer],[recovery.value,slots.recovery]];
 for(const [host,node] of bindings)if(host&&node){host.appendChild(node);nodes.push(node)}
 }
 stop=props.context.subscribe(value=>{if(alive&&!props.context.signal.aborted)s.value=value});
 props.context.signal.addEventListener('abort',dispose,{once:true});
});
onBeforeUnmount(()=>{alive=false;dispose()});
</script>
<template><section class="vue-ai-annotation-create" :class="{standalone,'dialog-mode':dialogMode}" aria-label="AI 标注创建工作台" :aria-busy="s.busy||s.loading">
 <header v-if="!dialogMode" class="create-heading"><div><small v-if="!standalone">智能标注 / 创建任务</small><h2 v-if="!standalone||s.taskName">{{ s.taskName||'创建 AI 标注任务' }}</h2><p v-if="!standalone">项目 {{ s.projectId }}</p></div><div v-if="!standalone" class="heading-actions"><el-button :disabled="disabled" @click="context.actions.legacy()">旧版创建（兼容）</el-button><el-button :disabled="context.signal.aborted" @click="context.actions.close()">关闭</el-button></div></header>
 <nav class="create-steps" aria-label="AI 标注创建步骤"><el-button v-for="item in steps" :key="item.id" text :class="['create-step-button',{'is-active':s.step===item.id}]" :aria-current="s.step===item.id?'step':undefined" :title="item.description" :disabled="disabled" @click="context.actions.step(item.id)"><span class="step-index">{{ item.id }}</span><span class="step-title">{{ item.title }}</span></el-button></nav>
 <div ref="scrollBody" class="create-scroll"><div ref="hydration" class="hydration-slot" data-ai-annotation-create-slot="hydration"></div><div v-if="s.error" class="create-message error" role="alert">{{ s.error }}</div>
  <div v-if="s.pending" class="create-message pending" role="status"><strong>创建结果待核验</strong><p>{{ s.pending.message||'请先查询已有请求的结果，再决定后续操作。' }}</p><details v-if="s.pending.requestId||s.pending.state"><summary>请求记录</summary><ReadOnlyFacts :fields="[['请求 ID',s.pending.requestId],['状态',s.pending.state]]"/></details></div>
  <div class="create-layout" :class="{'standalone-confirmation':standalone&&s.step===3}"><div class="create-main">
   <section v-show="s.step===1" class="create-step" aria-label="待标注素材范围"><div ref="materials" data-ai-annotation-create-slot="materials"><slot name="materials"/></div></section>
   <section v-show="s.step===2" class="create-step" aria-label="模型服务标签与推理配置"><div class="protocol-note"><strong>{{ protocol }}</strong><p v-if="s.inferenceProtocol==='wevisone_detection'">本任务使用模型配置中的 Detection Query；通用 Prompt 不参与该服务推理。</p></div><div ref="configuration" data-ai-annotation-create-slot="configuration"><slot name="configuration"/></div><div ref="advanced" data-ai-annotation-create-slot="advanced"><slot name="advanced"/></div></section>
   <section v-show="s.step===3" class="create-step" aria-label="AI 标注最终核对"><div v-if="!s.pending&&!s.confirmationReady" class="confirmation-heading"><h3>核对本次任务</h3><p>请在底栏核对素材范围、模型服务与标签。</p></div><div ref="confirmation" data-ai-annotation-create-slot="confirmation"><slot name="confirmation"/></div></section>
  </div><aside class="create-summary" aria-label="当前 AI 标注配置摘要">
   <h3>创建摘要</h3>
   <ReadOnlyFacts :fields="summaryFacts"/>
   <details v-if="s.labelCodes?.length" class="summary-label-list"><summary>已选标签（{{ s.labelCodes.length }}）</summary><p>{{ s.labelCodes.join('、') }}</p></details>
   <p v-if="s.referenceCount" class="summary-note">参考素材已记录，当前不会作为模型输入。</p>
   <p class="summary-note">候选结果经人工审核后写入正式标注。</p>
   <div v-if="$slots.preview" class="create-preview-slot" data-ai-annotation-create-slot="preview"><slot name="preview"/></div>
   <details class="technical-evidence">
     <summary>模型与范围明细</summary>
     <ReadOnlyFacts :fields="[['原冻结基线数量',s.frozenCount],['提供方',s.providerName],['推理协议',protocol],['参考图数量',s.referenceCount],['冻结选择引用',s.selectionRef]]"/>
     <dl v-if="s.detectionQueries?.length"><template v-for="(row,index) in s.detectionQueries" :key="index"><dt>{{ row.code }}</dt><dd>{{ row.query }}<small v-if="row.source">{{ row.source }}</small></dd></template></dl>
    </details>
   </aside></div><div ref="recovery" data-ai-annotation-create-slot="recovery"><slot name="recovery"/></div><p v-if="s.status" class="create-message" role="status">{{ s.status }}</p>
 </div>
 <footer ref="footer" class="create-footer" data-ai-annotation-create-slot="footer" aria-label="原 AI 标注创建操作"><slot name="footer"/></footer>
</section></template>
<style scoped>
:global(.ai-create-workbench[data-vue-ai-create="true"]){display:block!important;grid-template-columns:none!important;grid-template-rows:none!important;gap:0!important;padding:0!important;min-width:0}.vue-ai-annotation-create{display:flex;flex-direction:column;width:100%;min-width:0;min-height:0;max-height:calc(100dvh - 150px);background:var(--el-bg-color,#fff);color:var(--el-text-color-primary,#303133);grid-column:1/-1;overflow:hidden}.create-heading{display:flex;align-items:flex-start;justify-content:space-between;gap:16px;padding:16px 20px;border-bottom:1px solid var(--el-border-color-lighter,#ebeef5);flex-shrink:0}.create-heading h2{font-size:19px;margin:5px 0;overflow-wrap:anywhere}.create-heading small,.create-heading p{font-size:12px;margin:0;color:var(--el-text-color-secondary,#777)}.heading-actions{display:flex;gap:8px;flex-wrap:wrap}.heading-actions :deep(.el-button){margin:0}.create-steps{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;padding:12px 20px;border-bottom:1px solid var(--el-border-color-lighter,#ebeef5);flex-shrink:0}.create-steps :deep(.el-button){margin:0;padding:10px;height:auto;justify-content:flex-start;text-align:left}.create-steps :deep(.el-button>span){display:flex;gap:10px;align-items:center;white-space:normal}.create-steps strong{display:block;font-size:13px}.create-steps small{display:block;font-size:11px;margin-top:4px;font-weight:400;line-height:1.5}.step-index{font-size:18px;min-width:18px}.create-scroll{overflow:auto;min-height:0;flex:1}.create-layout{display:grid;grid-template-columns:minmax(0,1fr) minmax(240px,285px);gap:18px;align-items:start;padding:18px;background:var(--el-fill-color-lighter,#fafafa)}.create-main,.create-step{min-width:0}.create-step :deep(.ai-create-configuration){display:block;width:100%;padding:0;min-width:0}.create-step :deep(.ai-create-section),.create-step :deep(.ai-create-advanced){margin:0 0 14px;max-width:100%;min-width:0}.create-step :deep(input),.create-step :deep(select),.create-step :deep(textarea){max-width:100%;box-sizing:border-box}.create-step :deep(.ai-create-models){grid-template-columns:repeat(auto-fit,minmax(min(240px,100%),1fr))}.create-step :deep(.ai-create-label-grid){max-height:350px;overflow:auto}.create-step :deep(pre){white-space:pre-wrap;overflow-wrap:anywhere;max-width:100%}.hydration-slot:empty{display:none}.hydration-slot :deep(.ai-create-hydration){margin:10px 18px}.create-summary{padding:15px;border:1px solid var(--el-border-color-lighter,#ebeef5);border-radius:8px;background:var(--el-bg-color,#fff);min-width:0;overflow-wrap:anywhere}.create-summary h3{font-size:15px;margin:0 0 12px}.create-summary :deep(.readonly-facts){font-size:12px;grid-template-columns:minmax(90px,.8fr) minmax(0,1.2fr);gap:8px}.summary-note{font-size:12px;line-height:1.7;color:var(--el-text-color-secondary,#777)}.technical-evidence{padding-top:10px;border-top:1px solid var(--el-border-color-lighter,#ebeef5);font-size:12px}.technical-evidence summary{cursor:pointer;margin-bottom:10px}.technical-evidence dl{display:grid;grid-template-columns:minmax(60px,.6fr) minmax(0,1.4fr);gap:8px}.technical-evidence dd{margin:0;overflow-wrap:anywhere}.technical-evidence dd small{display:block;margin-top:4px;color:var(--el-text-color-secondary,#777)}.protocol-note,.confirmation-heading{border:1px solid var(--el-border-color-lighter,#ebeef5);border-radius:8px;padding:12px;margin-bottom:14px;background:var(--el-bg-color,#fff);font-size:13px}.protocol-note p,.confirmation-heading p{margin:5px 0 0;line-height:1.6;color:var(--el-text-color-secondary,#777)}.confirmation-heading h3{font-size:16px;margin:0}.create-message{padding:10px 18px;font-size:13px;line-height:1.6;overflow-wrap:anywhere;margin:0}.create-message p{margin:5px 0}.error{color:var(--el-color-danger,#f56c6c);background:var(--el-color-danger-light-9,#fef0f0)}.pending{background:var(--el-color-warning-light-9,#fdf6ec)}.create-footer{padding:12px 18px;border-top:1px solid var(--el-border-color-lighter,#ebeef5);flex-shrink:0;background:var(--el-bg-color,#fff)}.create-footer :deep(.ai-create-footer){margin:0;padding:0;border:0;display:flex;justify-content:space-between;gap:12px;align-items:center;flex-wrap:wrap}.create-footer :deep(.row){flex-wrap:wrap}.create-footer :deep(.btn){white-space:normal}.create-footer:empty{display:none}
@media(max-width:1000px){.create-layout{grid-template-columns:minmax(0,1fr) 235px;gap:12px;padding:12px}.create-summary{padding:12px}.create-heading{padding:12px}.create-steps{padding:10px 12px}.create-steps small{display:none}}
@media(max-width:760px){.vue-ai-annotation-create{max-height:calc(100dvh - 125px)}.create-layout{grid-template-columns:minmax(0,1fr)}.create-heading{flex-wrap:wrap;gap:8px}.create-heading h2{font-size:16px}.create-steps{gap:6px}.create-steps :deep(.el-button){padding:8px 5px}.create-steps :deep(.el-button>span){gap:5px}.create-steps strong{font-size:12px}.step-index{font-size:15px;min-width:14px}.create-step :deep(.form.two){grid-template-columns:minmax(0,1fr)}.create-footer{padding:10px 12px}.create-footer :deep(.ai-create-footer>span){font-size:12px}}
.create-summary{position:sticky;top:0}.create-summary h3{padding-bottom:8px;border-bottom:1px solid var(--ui-border,#e2e8f0)}
.standalone.vue-ai-annotation-create{max-height:calc(100dvh - 104px);border-radius:var(--ui-radius-panel);border:1px solid var(--workspace-line)}
.vue-ai-annotation-create.dialog-mode{flex:0 1 auto;min-block-size:0}
.vue-ai-annotation-create.dialog-mode>.create-scroll{flex:1 1 auto;min-block-size:0;overflow-block:auto}
.vue-ai-annotation-create.dialog-mode>.create-footer{position:relative;z-index:2;flex:0 0 auto}
@media(min-width:761px){
 .standalone-confirmation{grid-template-columns:minmax(0,1fr);gap:var(--ui-space-2)}
 .standalone-confirmation .create-summary :deep(.readonly-facts){grid-template-columns:repeat(2,minmax(95px,max-content) minmax(0,1fr));column-gap:var(--ui-space-3)}
 .standalone-confirmation .confirmation-heading{margin-bottom:var(--ui-space-2)}
}
.standalone .create-heading{padding:8px var(--ui-space-4);align-items:center}
.standalone .create-heading>div:first-child:empty{display:none}
.standalone .create-heading .heading-actions{margin-inline-start:auto}
.create-steps :deep(.el-button.is-plain){border-color:var(--workspace-line)}
.create-footer{border-color:var(--workspace-line);box-shadow:var(--ui-shadow-panel)}
@supports(backdrop-filter:blur(6px)){.create-footer{background:var(--ui-frost);backdrop-filter:blur(6px)}}
.create-steps{display:flex;align-items:center;gap:24px;padding:10px 20px;border-bottom:1px solid var(--ui-border-soft);flex-shrink:0;overflow-x:auto}
.create-steps :deep(.el-button){margin:0;padding:3px 0 8px;min-height:32px;height:auto;border:0;border-bottom:2px solid transparent;border-radius:0;background:transparent;color:var(--ui-text-secondary);justify-content:flex-start;text-align:left;box-shadow:none}
.create-steps :deep(.el-button.is-text:not(.is-disabled):hover),
.create-steps :deep(.el-button.is-text:not(.is-disabled):focus-visible){background:transparent;color:var(--ui-text)}
.create-steps :deep(.el-button.create-step-button.is-active){border-bottom-color:var(--ui-primary);color:var(--ui-primary-strong);font-weight:650}
.create-steps :deep(.el-button>span){display:inline-flex;gap:7px;align-items:center;white-space:nowrap}
.step-index{display:inline-grid;place-items:center;min-width:20px;height:20px;padding:0 5px;border-radius:999px;background:var(--ui-surface-muted);font-size:11px;font-weight:600}
.create-step-button.is-active .step-index{background:var(--ui-primary-soft);color:var(--ui-primary-strong)}
.step-title{font-size:13px;line-height:1.4;font-weight:500}
.create-step-button.is-active .step-title{font-weight:650}
.create-preview-slot{margin-top:12px;padding-top:12px;border-top:1px solid var(--ui-border-soft);min-width:0}
.create-preview-slot:empty{display:none}
@media(max-width:1000px){.create-steps{gap:18px;padding:9px 12px}}
@media(max-width:760px){.create-steps{gap:12px;padding:8px 12px}.create-steps :deep(.el-button){padding:3px 0 7px}.step-title{font-size:12px}.step-index{min-width:18px;height:18px}}
.summary-label-list{margin:8px 0 0;font-size:12px}
.summary-label-list summary{cursor:pointer;color:var(--ui-text-secondary)}
.summary-label-list p{margin:6px 0 0;line-height:1.65;overflow-wrap:anywhere}
</style>
