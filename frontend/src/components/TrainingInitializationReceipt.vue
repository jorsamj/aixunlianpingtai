<script setup lang="ts">
import {computed,ref} from 'vue';
import type {ModelInitializationEvidence} from '../api/training-reader';
import ReadOnlyFacts from './ReadOnlyFacts.vue';

const props=defineProps<{evidence:ModelInitializationEvidence|null;loading:boolean;error:string}>();
defineEmits<{refresh:[]}>();

const statuses:Record<string,{label:string;tone:'success'|'danger'|'warning'|'info'}>={
  verified:{label:'已核验',tone:'success'},
  failed:{label:'初始化失败',tone:'danger'},
  invalid_evidence:{label:'证据缺失或未通过核验',tone:'warning'},
  historical:{label:'历史任务不适用',tone:'info'},
  initializing:{label:'正在初始化',tone:'info'},
  pending:{label:'等待初始化回执',tone:'info'},
};
const strategies:Record<string,string>={
  auto:'自动选择',full_inherit:'完整继承',mapped_transfer:'按类别映射迁移',
  reset_class_outputs:'迁移通用权重并重置类别输出',scratch:'从零训练',
};
const kinds:Record<string,string>={
  mother_model:'母模型',previous_version:'上一版本',architecture_only:'仅使用网络结构',
};
const results:Record<string,string>={
  FULL_ROW:'完整迁移',BIAS_ONLY:'仅迁移偏置',NOT_COMPATIBLE:'不兼容',NEW_INITIALIZED:'新初始化',
};
const sourceNames:Record<string,string>={task_artifact:'任务产物',task_result:'任务结果'};
const plan=computed(()=>props.evidence?.plan);
const receipt=computed(()=>props.evidence?.status==='verified'?props.evidence.receipt:null);
const verifiedPlan=computed(()=>plan.value?.plan_digest===receipt.value?.plan_digest?plan.value:null);
const status=computed(()=>statuses[props.evidence?.status||'']||{label:'核验状态未知',tone:'info' as const});
const query=ref('');
const matchingClasses=computed(()=>{
  const rows=receipt.value?.class_results||[];
  const needle=query.value.trim().toLowerCase();
  if(!needle)return rows;
  return rows.filter(row=>[row.target_class_id,row.target_code,row.target_output_name,
    row.source_class_id,row.source_name,results[row.result]]
    .some(value=>value!=null&&String(value).toLowerCase().includes(needle)));
});
const planFacts=computed<[string,unknown][]>(()=>plan.value?[
  ['请求策略',strategies[plan.value.requested_strategy]],
  ['计划策略',strategies[plan.value.resolved_strategy]],
  ['计划来源',plan.value.source_label||kinds[plan.value.source_kind]],
  ['计划类别',`来源 ${plan.value.source_nc} 类，目标 ${plan.value.target_nc} 类`],
  ['计划映射',`映射 ${plan.value.mapped_class_count} 类，新初始化 ${plan.value.new_class_count} 类`],
  ['计划摘要',plan.value.plan_digest],
]:[]);
const receiptFacts=computed<[string,unknown][]>(()=>receipt.value?[
  ['实际初始化策略',strategies[receipt.value.actual_strategy||'']],
  ['来源模型',verifiedPlan.value?.source_label],
  ['实际来源类型',kinds[receipt.value.source_kind||verifiedPlan.value?.source_kind||'']],
  ['来源权重 SHA-256',receipt.value.source_sha256],
  ['执行尝试',receipt.value.execution_attempt],
  ...(receipt.value.execution_generation==null?[]:[
    ['远程执行代次',receipt.value.execution_generation] as [string,unknown],
  ]),
  ['证据来源',sourceNames[props.evidence?.source||'']],
  ['回执摘要',receipt.value.receipt_digest],
]:[]);
</script>

<template>
  <div class="initialization-panel">
    <header>
      <div class="initialization-heading">
        <h3>模型初始化回执</h3>
        <el-tag v-if="evidence" :type="status.tone" effect="plain">{{ status.label }}</el-tag>
      </div>
      <el-button size="small" :loading="loading" @click="$emit('refresh')">刷新回执</el-button>
    </header>
    <p v-if="loading" role="status">正在读取初始化证据…</p>
    <p v-else-if="error" role="alert" class="initialization-error">{{ error }}</p>
    <template v-else-if="evidence">
      <template v-if="receipt">
        <ReadOnlyFacts :fields="receiptFacts"/>
        <details v-if="receipt.class_results.length">
          <summary>类别执行结果（{{ receipt.class_results.length }} 类）</summary>
          <el-input v-if="receipt.class_results.length>8" v-model="query" size="small"
            clearable aria-label="搜索类别执行结果" placeholder="搜索类别名称、ID 或执行结果"/>
          <p v-if="!matchingClasses.length">没有匹配的类别</p>
          <div v-else class="initialization-table" tabindex="0" role="region" aria-label="类别执行结果">
            <table>
              <thead><tr><th scope="col">目标类别</th><th scope="col">来源类别</th><th scope="col">执行结果</th></tr></thead>
              <tbody>
                <tr v-for="row in matchingClasses" :key="row.target_class_id">
                  <th scope="row">
                    <span>#{{ row.target_class_id }} {{ row.target_output_name || row.target_code }}</span>
                    <small v-if="row.target_output_name && row.target_output_name!==row.target_code">{{ row.target_code }}</small>
                  </th>
                  <td>{{ row.source_class_id==null?'无来源类别':`#${row.source_class_id} ${row.source_name||'未提供名称'}` }}</td>
                  <td>{{ results[row.result]||'未知结果' }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </details>
      </template>
      <p v-else-if="evidence.status==='historical'">该任务创建时尚未启用初始化回执。</p>
      <p v-else-if="evidence.status==='invalid_evidence'||evidence.status==='failed'">
        当前执行尝试 {{ evidence.attempt }}。{{ evidence.verification?.code || '未取得可核验的回执。' }}
      </p>
      <details v-if="plan">
        <summary>冻结的初始化计划</summary>
        <ReadOnlyFacts :fields="planFacts"/>
      </details>
    </template>
  </div>
</template>

<style scoped>
.initialization-panel {
  display:grid;
  gap:var(--ui-space-3);
  min-width:0;
  padding:var(--ui-space-4);
  border:1px solid var(--workspace-line);
  border-radius:var(--workspace-radius);
  background:var(--workspace-surface);
  overflow-wrap:anywhere;
}
header,.initialization-heading { display:flex;align-items:center;gap:var(--ui-space-2);flex-wrap:wrap }
header { justify-content:space-between }
h3,p { margin:0 }
h3 { font-size:14px }
p { font-size:13px;color:var(--workspace-muted) }
.initialization-error { color:var(--el-color-danger-dark-2) }
.initialization-panel :deep(.readonly-facts) { margin:0 }
.initialization-panel :deep(.readonly-facts dt),small { color:var(--workspace-muted) }
details { border-top:1px solid var(--workspace-line);padding-top:var(--ui-space-2) }
summary { cursor:pointer;font-weight:600 }
details[open] > :not(summary) { margin-top:var(--ui-space-2) }
.initialization-table { overflow:auto;max-block-size:320px;border:1px solid var(--workspace-line);border-radius:var(--ui-radius-control) }
table { width:100%;min-width:280px;border-collapse:collapse;table-layout:fixed;font-size:12px;text-align:left }
thead { position:sticky;top:0;background:var(--workspace-page) }
th,td { padding:var(--ui-space-2);border-bottom:1px solid var(--workspace-line);vertical-align:top }
tbody tr:last-child > * { border-bottom:0 }
small { display:block;font-weight:400 }
</style>
