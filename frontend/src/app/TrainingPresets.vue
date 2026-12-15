<template>
  <section class="preset-page" aria-label="训练策略配置">
    <header class="preset-head">
      <div>
        <p class="preset-hint">快速、完整、复杂三种训练模式由平台统一维护；创建训练时按模式读取并冻结到任务中，之后修改模板不会改变已创建的任务。</p>
      </div>
      <div class="preset-meta">
        <span>版本 {{ config?.revision || '—' }}</span>
        <span v-if="config?.updated_at">更新于 {{ config.updated_at }}</span>
        <span v-if="config?.updated_by">操作者 {{ config.updated_by }}</span>
        <el-tag v-if="!canEdit" type="info">只读：当前账号无配置权限</el-tag>
      </div>
    </header>

    <el-alert v-if="error" :title="error" type="error" :closable="false" class="preset-alert"/>
    <el-alert v-if="notice" :title="notice" type="success" :closable="false" class="preset-alert"/>
    <el-alert v-if="conflict" title="训练策略已被其他管理员修改，请重新读取后再保存。" type="warning" :closable="false" class="preset-alert">
      <el-button size="small" @click="load">重新读取</el-button>
    </el-alert>

    <div class="preset-toolbar">
      <el-button :loading="busy" @click="load">刷新</el-button>
      <el-button :disabled="!canEdit || busy" @click="resetDefaults">恢复平台默认值</el-button>
      <el-button type="primary" :disabled="!canEdit || busy || !dirty" :loading="saving" @click="save">保存训练策略</el-button>
      <span class="preset-dirty" v-if="dirty">有未保存的修改</span>
    </div>

    <el-tabs v-model="mode" class="preset-tabs">
      <el-tab-pane v-for="row in modeTabs" :key="row.key" :label="row.label" :name="row.key">
        <section v-for="stage in stages" :key="stage.key" class="preset-card" :aria-label="`${row.label} · ${stage.label}`">
          <header class="preset-card-head">
            <h2>{{ stage.label }}</h2>
            <small>{{ stage.detail }}</small>
          </header>
          <div v-for="group in groupedFields" :key="group.key" class="preset-group">
            <h3>{{ group.label }}</h3>
            <div class="preset-grid">
              <label v-for="field in group.fields" :key="field.key" class="preset-field">
                <span>{{ field.label }}</span>
                <el-input-number
                  v-if="field.type === 'int' || field.type === 'float' || field.type === 'time'"
                  v-model="draft.modes[row.key][stage.key][field.key]"
                  :min="field.min" :max="field.max" :step="field.step || 1"
                  :precision="field.type === 'float' ? 3 : 0"
                  :disabled="!canEdit || saving"
                  controls-position="right"/>
                <el-select
                  v-else-if="field.type === 'choice'"
                  v-model="draft.modes[row.key][stage.key][field.key]"
                  :disabled="!canEdit || saving">
                  <el-option v-for="option in field.options" :key="option" :label="option" :value="option"/>
                </el-select>
                <el-switch
                  v-else
                  v-model="draft.modes[row.key][stage.key][field.key]"
                  :disabled="!canEdit || saving"/>
                <small class="preset-field-hint">{{ field.hint }}</small>
              </label>
              <label v-if="group.key==='resource'" class="preset-field">
                <span>资源档位</span>
                <el-select v-model="draft.modes[row.key].resource.profile" :disabled="!canEdit || saving">
                  <el-option label="性能优先" value="performance"/>
                  <el-option label="均衡" value="balanced"/>
                  <el-option label="稳定优先" value="stability"/>
                </el-select>
                <small class="preset-field-hint">任务领取时仍由 Worker 按节点剩余资源安全解析，模板不固定覆盖资源结果。</small>
              </label>
            </div>
          </div>
        </section>
      </el-tab-pane>
    </el-tabs>
  </section>
</template>

<script setup lang="ts">
import {computed,onMounted,reactive,ref} from 'vue';
import {request} from './http';

const mode=ref<'quick'|'full'|'complex'>('full');
const config=ref<any>(null),defaults=ref<any>(null),draft=ref<any>({modes:{}});
const canEdit=ref(false),busy=ref(false),saving=ref(false),error=ref(''),notice=ref(''),conflict=ref(false);
const dirty=computed(()=>JSON.stringify(draft.value?.modes||{})!==JSON.stringify(config.value?.modes||{}));
const modeTabs=[{key:'quick',label:'快速训练'},{key:'full',label:'完整训练'},{key:'complex',label:'复杂训练'}];
const stages=[
  {key:'first',label:'首次训练',detail:'算法还没有正式版本时使用'},
  {key:'iteration',label:'迭代训练',detail:'继承正式当前有效版本时使用'},
];
const fields=[
  {key:'epochs',label:'Epochs',type:'int',min:1,max:2000,hint:'本次训练最大轮数'},
  {key:'imgsz',label:'图像尺寸',type:'int',min:32,max:4096,step:32,hint:'必须是 32 的倍数'},
  {key:'workers',label:'DataLoader Workers',type:'int',min:0,max:64,hint:'默认数据加载线程数'},
  {key:'precision',label:'精度',type:'choice',options:['auto','fp16','bf16','fp32'],hint:'任务实际精度以创建页冻结值为准'},
  {key:'amp',label:'AMP',type:'bool',hint:'fp32 精度下必须关闭'},
  {key:'patience',label:'早停耐心',type:'int',min:1,max:500,hint:'连续无提升的最大轮数'},
  {key:'early_stopping_enabled',label:'启用早停',type:'bool',hint:'达到耐心后提前结束'},
  {key:'time',label:'最长训练时长（小时）',type:'time',min:0,max:100000,step:0.5,hint:'0 表示不限制'},
  {key:'optimizer',label:'优化器',type:'choice',options:['auto','SGD','Adam','AdamW','Adamax','NAdam','RAdam','RMSProp'],hint:'auto 交给 Ultralytics 选择'},
  {key:'lr0',label:'初始学习率',type:'float',min:0,max:1,step:0.001,hint:'lr0'},
  {key:'weight_decay',label:'权重衰减',type:'float',min:0,max:1,step:0.0005,hint:'weight_decay'},
  {key:'mosaic',label:'Mosaic',type:'float',min:0,max:1,step:0.05,hint:'0～1'},
  {key:'fliplr',label:'左右翻转',type:'float',min:0,max:1,step:0.05,hint:'0～1'},
  {key:'hsv_s',label:'HSV 饱和度',type:'float',min:0,max:1,step:0.05,hint:'0～1'},
  {key:'degrees',label:'旋转角度',type:'float',min:0,max:180,step:1,hint:'0～180'},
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

async function load(){
  busy.value=true;error.value='';notice.value='';conflict.value=false;
  try{
    const response=await request<any>('/api/training-presets');
    if(response?.ok!==true||!response.config?.modes)throw new Error('训练策略响应格式无效');
    config.value=response.config;defaults.value=response.defaults;canEdit.value=response.can_edit===true;
    draft.value=clone(response.config);
  }catch(cause){error.value=(cause as Error).message}
  finally{busy.value=false}
}

function resetDefaults(){
  if(!defaults.value?.modes){error.value='默认值尚未读取';return}
  draft.value=clone({...draft.value,modes:defaults.value.modes});
  notice.value='已恢复默认值，保存后生效。';
}

async function save(){
  if(!canEdit.value)return;
  saving.value=true;error.value='';notice.value='';conflict.value=false;
  try{
    const response=await request<any>('/api/training-presets',{method:'PUT',body:JSON.stringify({
      expected_revision:Number(config.value?.revision||0),modes:draft.value.modes,
    })});
    if(response?.ok!==true)throw new Error('训练策略保存失败');
    config.value=response.config;draft.value=clone(response.config);
    notice.value='训练策略已保存；新创建的任务将使用该版本。';
  }catch(cause){
    const message=(cause as Error).message;
    error.value=message;
    if(message.includes('其他管理员'))conflict.value=true;
  }finally{saving.value=false}
}

onMounted(()=>{void load()});
</script>

<style scoped>
.preset-page{display:grid;gap:14px;padding:16px 20px 32px}
.preset-head{display:flex;flex-wrap:wrap;gap:12px;justify-content:space-between;align-items:flex-start}
.preset-hint{margin:0;max-width:760px;color:var(--workspace-muted,#52525b);line-height:1.6;font-size:13px}
.preset-meta{display:flex;flex-wrap:wrap;gap:10px;align-items:center;color:var(--workspace-muted,#52525b);font-size:12px}
.preset-toolbar{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
.preset-dirty{font-size:12px;color:#b45309}
.preset-tabs{background:var(--workspace-surface,#fff);border:1px solid var(--workspace-line,#e4e4e7);border-radius:10px;padding:8px 16px 16px}
.preset-card{padding:12px 0;border-top:1px dashed var(--workspace-line,#e4e4e7)}
.preset-card:first-of-type{border-top:0}
.preset-card-head{display:flex;gap:10px;align-items:baseline;margin-bottom:10px}
.preset-card-head h2{margin:0;font-size:15px}
.preset-card-head small{color:var(--workspace-muted,#52525b)}
.preset-group{margin-top:12px}
.preset-group>h3{margin:0 0 8px;font-size:13px;color:var(--workspace-muted,#52525b);font-weight:600}
.preset-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px 16px}
.preset-field{display:grid;gap:4px;font-size:13px}
.preset-field>span{color:var(--workspace-text,#18181b)}
.preset-field-hint{color:var(--workspace-muted,#71717a);font-size:11px;line-height:1.5}
.preset-alert{max-width:980px}
</style>
