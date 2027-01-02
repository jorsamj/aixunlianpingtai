<template>
  <section class="preset-page" aria-label="训练策略配置">
    <header class="preset-head">
      <div>
        <p class="preset-hint">快速、完整、复杂三种训练模式由平台统一维护；创建训练时按模式读取并冻结到任务中，之后修改模板不会改变已创建的任务。创建页中的个人参数可单独调整，不改变本页全局策略。</p>
      </div>
      <div class="preset-meta">
        <span>版本 {{ config?.revision || '—' }}</span>
        <time v-if="config?.updated_at" :datetime="config.updated_at" :title="config.updated_at">更新于 {{ updatedText }}</time>
        <span v-if="config?.updated_by">操作者 {{ config.updated_by }}</span>
        <el-tag v-if="!permissionKnown&&busy" type="info">正在核验配置权限</el-tag>
        <el-tag v-else-if="!permissionKnown" type="warning">配置权限待核验</el-tag>
        <el-tag v-else-if="!canEdit" type="info">只读</el-tag>
        <el-tag v-else type="success">可编辑</el-tag>
      </div>
    </header>

    <el-alert v-if="error" :title="error" type="error" :closable="false" class="preset-alert" role="alert"/>
    <el-alert v-if="conflict" title="训练策略已被其他管理员修改，请重新读取后再保存。" type="warning" :closable="false" class="preset-alert" role="alert">
      <el-button size="small" @click="refresh">重新读取</el-button>
    </el-alert>
    <el-alert v-if="saveUnknown" title="保存结果尚未确认；请重新读取当前版本后再决定是否保存。" type="warning" :closable="false" class="preset-alert" role="alert">
      <el-button size="small" @click="refresh">重新读取</el-button>
    </el-alert>

    <div class="preset-toolbar" role="group" aria-label="训练策略操作">
      <div class="preset-feedback" aria-live="polite">
        <span class="preset-dirty" v-if="dirty">有未保存的修改</span>
        <span class="preset-saved" v-else-if="notice" role="status">{{ notice }}</span>
      </div>
      <div class="preset-actions">
        <el-button :loading="busy" :disabled="saving || busy" @click="refresh">刷新</el-button>
        <el-button :disabled="!canEdit || busy || saving || saveUnknown || conflict" @click="resetDefaults">恢复平台默认值</el-button>
        <el-button type="primary" :disabled="!canEdit || busy || saving || saveUnknown || conflict || !dirty" :loading="saving" @click="save">保存训练策略</el-button>
      </div>
    </div>

    <el-tabs v-model="mode" class="preset-tabs">
      <el-tab-pane v-for="row in modeTabs" :key="row.key" :label="row.label" :name="row.key">
        <div class="preset-stage-switch" role="tablist" :aria-label="`${row.label}训练阶段`">
          <button v-for="item in stages" :key="item.key" type="button" role="tab" :aria-selected="stage===item.key" :class="{active:stage===item.key}" @click="stage=item.key">
            <strong>{{ item.label }}</strong><small>{{ item.detail }}</small>
          </button>
        </div>
        <section class="preset-card" :aria-label="`${row.label} · ${stages.find(item=>item.key===stage)?.label}`">
          <header class="preset-card-head">
            <h2>{{ stages.find(item=>item.key===stage)?.label }}</h2>
            <small>{{ stages.find(item=>item.key===stage)?.detail }}</small>
          </header>
          <el-collapse v-model="openGroups" class="preset-groups">
            <el-collapse-item v-for="group in groupedFields" :key="group.key" :name="group.key" :title="group.label">
              <div :class="['preset-grid',group.key==='control'?'preset-control-grid':'']">
                <label v-for="field in group.fields" :key="field.key" class="preset-field">
                  <span>{{ field.label }}</span>
                  <el-input-number
                    v-if="field.type === 'int' || field.type === 'float' || field.type === 'time'"
                    v-model="draft.modes[row.key][stage][field.key]"
                    :min="field.min" :max="field.max" :step="field.step || 1"
                    :precision="field.precision ?? 0"
                    :disabled="!canEdit || saving || saveUnknown"
                    controls-position="right"/>
                  <el-select
                    v-else-if="field.type === 'choice'"
                    v-model="draft.modes[row.key][stage][field.key]"
                    :disabled="!canEdit || saving || saveUnknown">
                    <el-option v-for="option in field.options" :key="option" :label="option" :value="option"/>
                  </el-select>
                  <el-switch
                    v-else
                    v-model="draft.modes[row.key][stage][field.key]"
                    :disabled="!canEdit || saving || saveUnknown"/>
                  <small class="preset-field-hint">{{ field.hint }}</small>
                </label>
                <label v-if="group.key==='resource'" class="preset-field">
                  <span>资源档位</span>
                  <el-select v-model="draft.modes[row.key].resource.profile" :disabled="!canEdit || saving || saveUnknown">
                    <el-option label="性能优先" value="performance"/>
                    <el-option label="均衡" value="balanced"/>
                    <el-option label="稳定优先" value="stability"/>
                  </el-select>
                  <small class="preset-field-hint">任务领取时仍由 Worker 按节点剩余资源安全解析，模板不固定覆盖资源结果。</small>
                </label>
              </div>
            </el-collapse-item>
          </el-collapse>
        </section>
      </el-tab-pane>
    </el-tabs>
  </section>
</template>

<script setup lang="ts">
import {computed,onMounted,reactive,ref} from 'vue';
import {request} from './http';

const mode=ref<'quick'|'full'|'complex'>('full');
const stage=ref<'first'|'iteration'>('first');
const openGroups=ref<string[]>(['basic','control']);
const config=ref<any>(null),defaults=ref<any>(null),draft=ref<any>({modes:{}});
const canEdit=ref(false),permissionKnown=ref(false),busy=ref(false),saving=ref(false),error=ref(''),notice=ref(''),conflict=ref(false),saveUnknown=ref(false);
const dirty=computed(()=>JSON.stringify(draft.value?.modes||{})!==JSON.stringify(config.value?.modes||{}));
const updatedText=computed(()=>{
 const raw=String(config.value?.updated_at||'');
 if(!raw)return '';
 const value=new Date(raw);
 if(Number.isNaN(value.getTime()))return raw;
 const parts=new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).formatToParts(value);
 const pick=(type:string)=>parts.find(part=>part.type===type)?.value||'';
 return `${pick('year')}-${pick('month')}-${pick('day')} ${pick('hour')}:${pick('minute')}`;
});
const modeTabs=[{key:'quick',label:'快速训练'},{key:'full',label:'完整训练'},{key:'complex',label:'复杂训练'}];
const stages=[
  {key:'first',label:'首次训练',detail:'算法还没有正式版本时使用'},
  {key:'iteration',label:'迭代训练',detail:'继承正式当前有效版本时使用'},
] as const;
const fields=[
  {key:'epochs',label:'训练轮数 Epochs',type:'int',min:1,max:2000,hint:'本次训练最大轮数'},
  {key:'imgsz',label:'图像尺寸 imgsz',type:'int',min:32,max:4096,step:32,hint:'必须是 32 的倍数'},
  {key:'workers',label:'数据加载线程 Workers',type:'int',min:0,max:64,hint:'默认数据加载线程数'},
  {key:'precision',label:'训练精度 precision',type:'choice',options:['auto','fp16','bf16','fp32'],hint:'任务实际精度以创建页冻结值为准'},
  {key:'amp',label:'混合精度 AMP',type:'bool',hint:'fp32 精度下必须关闭'},
  {key:'patience',label:'早停耐心 patience',type:'int',min:1,max:500,hint:'连续无提升的最大轮数'},
  {key:'early_stopping_enabled',label:'启用早停 early_stopping',type:'bool',hint:'达到耐心后提前结束'},
  {key:'time',label:'最长训练时长 time（小时）',type:'time',min:0,max:100000,step:0.5,precision:1,hint:'0 表示不限制；空值保持未设置'},
  {key:'optimizer',label:'优化器 optimizer',type:'choice',options:['auto','SGD','Adam','AdamW','Adamax','NAdam','RAdam','RMSProp'],hint:'auto 交给 Ultralytics 选择'},
  {key:'lr0',label:'初始学习率 lr0',type:'float',min:0,max:1,step:0.001,precision:3,hint:'相对初始学习率'},
  {key:'weight_decay',label:'权重衰减 weight_decay',type:'float',min:0,max:1,step:0.0005,precision:4,hint:'权重衰减系数'},
  {key:'mosaic',label:'Mosaic 拼接增强',type:'float',min:0,max:1,step:0.05,precision:2,hint:'0～1'},
  {key:'fliplr',label:'水平翻转 fliplr',type:'float',min:0,max:1,step:0.05,precision:2,hint:'0～1'},
  {key:'hsv_s',label:'HSV 饱和度 hsv_s',type:'float',min:0,max:1,step:0.05,precision:2,hint:'0～1'},
  {key:'degrees',label:'旋转角度 degrees',type:'float',min:0,max:180,step:1,precision:0,hint:'0～180'},
];
const fieldGroups=[
  {key:'basic',label:'训练基础',keys:['epochs','imgsz','workers','precision','amp','time']},
  {key:'control',label:'训练控制',keys:['patience','early_stopping_enabled']},
  {key:'optimizer',label:'优化器与学习率',keys:['optimizer','lr0','weight_decay']},
  {key:'augment',label:'数据增强',keys:['mosaic','fliplr','hsv_s','degrees']},
  {key:'resource',label:'资源与调度',keys:[]},
];
const groupedFields=computed(()=>fieldGroups.map(group=>({...group,fields:fields.filter(field=>group.keys.includes(field.key))})));

function clone(value:any){return JSON.parse(JSON.stringify(value));}

let loadEpoch=0,saveEpoch=0;
function refresh(){
  if(saving.value||busy.value)return;
  if(dirty.value&&!window.confirm('当前有未保存的修改，刷新将丢弃这些修改。确定刷新吗？'))return;
  void load();
}
async function load(){
  if(saving.value||busy.value)return;
  const epoch=++loadEpoch;
  const before={canEdit:canEdit.value,permissionKnown:permissionKnown.value,notice:notice.value,error:error.value,conflict:conflict.value,saveUnknown:saveUnknown.value};
  busy.value=true;permissionKnown.value=false;canEdit.value=false;error.value='';notice.value='';conflict.value=false;saveUnknown.value=false;
  try{
    const response=await request<any>('/api/training-presets');
    if(epoch!==loadEpoch||saving.value)return;
    if(response?.ok!==true||!response.config?.modes)throw new Error('训练策略响应格式无效');
    const currentRevision=Number(config.value?.revision),incomingRevision=Number(response.config.revision);
    if(Number.isFinite(currentRevision)&&Number.isFinite(incomingRevision)&&incomingRevision<currentRevision){
      canEdit.value=before.canEdit;permissionKnown.value=before.permissionKnown;notice.value=before.notice;
      error.value=before.error;conflict.value=before.conflict;saveUnknown.value=before.saveUnknown;
      return;
    }
    config.value=response.config;defaults.value=response.defaults;canEdit.value=response.can_edit===true;
    permissionKnown.value=true;draft.value=clone(response.config);
  }catch(cause){
    if(epoch!==loadEpoch||saving.value)return;
    error.value=(cause as Error).message;
  }finally{if(epoch===loadEpoch)busy.value=false}
}

function resetDefaults(){
  if(!canEdit.value||busy.value||saving.value||saveUnknown.value||conflict.value)return;
  if(!defaults.value?.modes){error.value='默认值尚未读取';return}
  draft.value=clone({...draft.value,modes:defaults.value.modes});
  conflict.value=false;
  notice.value='已恢复默认值，保存后生效。';
}

async function save(){
  if(!canEdit.value||saving.value||busy.value||saveUnknown.value||conflict.value||!dirty.value)return;
  const token=++saveEpoch,expectedRevision=Number(config.value?.revision||0),submitted=clone(draft.value.modes);
  loadEpoch++;
  saving.value=true;error.value='';notice.value='';conflict.value=false;
  try{
    const response=await request<any>('/api/training-presets',{method:'PUT',body:JSON.stringify({
      expected_revision:expectedRevision,modes:submitted,
    })});
    if(token!==saveEpoch)return;
    if(response?.ok!==true||!response.config?.modes)throw new Error('训练策略保存响应格式无效');
    const savedRevision=Number(response.config.revision);
    if(!Number.isFinite(savedRevision)||savedRevision<=expectedRevision)throw new Error('训练策略保存回执版本无效');
    config.value=response.config;draft.value=clone(response.config);
    notice.value=`版本 ${savedRevision} · 训练策略已保存；新创建的任务将使用该版本。`;
  }catch(cause){
    if(token!==saveEpoch)return;
    const failure=cause as Error&{httpStatus?:number;outcome?:string};
    const message=failure.message||String(cause),status=failure.httpStatus;
    if(status===403){
      canEdit.value=false;permissionKnown.value=true;
      error.value='当前账号没有训练策略配置权限；全局策略保持只读。';
    }else if(status===409){
      error.value=message;conflict.value=true;
    }else if(typeof status==='number'&&status>=400&&status<500&&status!==408&&status!==429){
      error.value=message;
    }else{
      saveUnknown.value=true;
      error.value=`保存结果待核验：${message}`;
    }
  }finally{if(token===saveEpoch)saving.value=false}
}

onMounted(()=>{void load()});
</script>

<style scoped>
.preset-page{display:grid;gap:14px;padding:16px 20px 32px}
.preset-head{display:flex;flex-wrap:wrap;gap:12px;justify-content:space-between;align-items:flex-start}
.preset-hint{margin:0;max-width:760px;color:var(--workspace-muted,#52525b);line-height:1.6;font-size:13px}
.preset-meta{display:flex;flex-wrap:wrap;gap:10px;align-items:center;color:var(--workspace-muted,#52525b);font-size:12px}
.preset-toolbar{position:sticky;top:var(--ui-shell-header,52px);z-index:2;display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px 12px;align-items:center;padding:8px 10px;margin:0 -10px;background:var(--ui-frost,rgba(255,255,255,.92));border:1px solid var(--workspace-line,#e4e4e7);border-radius:10px;backdrop-filter:blur(var(--ui-blur-popover,10px))}
.preset-feedback{display:flex;align-items:center;min-height:20px;flex:1 1 180px;min-width:0}
.preset-actions{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-inline-start:auto}
.preset-toolbar :deep(.el-button){margin:0}
.preset-dirty{font-size:12px;color:var(--ui-warning,#b45309)}
.preset-saved{font-size:12px;color:var(--ui-success,#16a34a);overflow-wrap:anywhere}
.preset-tabs{background:var(--workspace-surface,#fff);border:1px solid var(--workspace-line,#e4e4e7);border-radius:10px;padding:8px 16px 16px}
.preset-stage-switch{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin:4px 0 12px}
.preset-stage-switch button{display:grid;gap:3px;text-align:start;min-width:0;min-height:54px;padding:9px 12px;border:1px solid var(--ui-border);border-radius:var(--ui-radius-control);background:var(--ui-surface);color:var(--ui-text-secondary);font:inherit;cursor:pointer}
.preset-stage-switch button:hover{background:var(--ui-action-neutral-hover)}
.preset-stage-switch button.active{border-color:var(--ui-shell-selected-border);background:var(--ui-primary-soft);color:var(--ui-primary-strong);box-shadow:0 0 0 1px var(--ui-shell-selected-border)}
.preset-stage-switch strong{font-size:13px;font-weight:600}
.preset-stage-switch small{font-size:12px;color:var(--ui-text-secondary)}
.preset-stage-switch button:focus-visible{outline:2px solid var(--ui-focus);outline-offset:2px}
.preset-groups{border:0}
.preset-groups :deep(.el-collapse-item__header){font-size:14px;font-weight:600;background:transparent}
.preset-groups :deep(.el-collapse-item__wrap){background:transparent}
.preset-groups :deep(.el-collapse-item__content){padding-bottom:14px}
.preset-card{padding:12px 0;border-top:1px dashed var(--workspace-line,#e4e4e7)}
.preset-card:first-of-type{border-top:0}
.preset-card-head{display:flex;gap:10px;align-items:baseline;margin-bottom:8px}
.preset-card-head h2{margin:0;font-size:16px;font-weight:700}
.preset-card-head small{color:var(--workspace-muted,#52525b)}
.preset-group{margin-top:14px;padding-left:12px;border-left:2px solid var(--ui-border,#dee4ed)}
.preset-group>h3{margin:0 0 10px;font-size:14px;color:var(--workspace-text,#18181b);font-weight:700;letter-spacing:.01em}
.preset-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px 16px;align-items:start}
.preset-control-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px 14px}
@media(min-width:1280px){.preset-grid{grid-template-columns:repeat(3,minmax(0,1fr))}.preset-control-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:760px){.preset-stage-switch{grid-template-columns:minmax(0,1fr)}.preset-control-grid{grid-template-columns:minmax(0,1fr)}}
.preset-field{display:grid;gap:5px;font-size:13px;min-width:0;align-content:start}
.preset-field>span{color:var(--workspace-text,#18181b);font-weight:600}
.preset-field :deep(.el-input-number){width:168px;max-width:100%;min-width:0}
.preset-field :deep(.el-select){width:232px;max-width:100%;min-width:0}
.preset-field-hint{color:var(--workspace-muted,#71717a);font-size:11px;line-height:1.5}
.preset-alert{max-width:980px}
</style>
