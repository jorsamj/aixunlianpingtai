<script setup lang="ts">
import {ref} from 'vue';
import {ElDatePicker,ElInputNumber,ElDialog,ElTabs,ElTabPane,ElPopover,ElTooltip} from 'element-plus';
import 'element-plus/es/components/date-picker/style/css';
import 'element-plus/theme-chalk/el-input-number.css';
import 'element-plus/theme-chalk/el-dialog.css';
import 'element-plus/theme-chalk/el-tabs.css';
import 'element-plus/theme-chalk/el-tab-pane.css';
import 'element-plus/theme-chalk/el-popover.css';
import 'element-plus/theme-chalk/el-tooltip.css';
const selected=ref<string[]>([]), date=ref(''), amount=ref(1), dialog=ref(false), drawer=ref(false), tab=ref('controls');
const options=['低照度巡检与高反光表面检测 · 验证集 2026.12','室外交通流量 · 独立 Test','密集目标 · 训练素材'];
</script>
<template>
<section class="gallery" aria-label="控件预览">
  <h2>控件预览</h2>
  <el-tabs v-model="tab"><el-tab-pane label="输入与操作" name="controls">
    <div class="fields"><label>数据范围<el-select v-model="selected" multiple filterable collapse-tags placeholder="搜索数据范围" aria-label="搜索并多选"><el-option v-for="item in options" :key="item" :label="item" :value="item"/><el-option label="已归档测试集 · 无可用版本" value="disabled" disabled/></el-select></label><label>日期<el-date-picker v-model="date" type="date" placeholder="选择日期" aria-label="日期"/></label><label>数量<el-input-number v-model="amount" :min="0" aria-label="数量"/></label></div>
    <div class="actions"><el-dropdown trigger="click"><el-button>更多操作</el-button><template #dropdown><el-dropdown-menu><el-dropdown-item>示例操作</el-dropdown-item></el-dropdown-menu></template></el-dropdown><el-popover title="提示" content="这是一段本地示例说明。" trigger="click"><template #reference><el-button>查看说明</el-button></template></el-popover><el-tooltip content="控件提示" placement="top"><el-button>悬停提示</el-button></el-tooltip><el-button @click="dialog=true">打开对话框</el-button><el-button @click="drawer=true">打开抽屉</el-button></div>
  </el-tab-pane><el-tab-pane label="状态" name="status"><el-skeleton :rows="2" animated/><el-alert title="示例错误状态" type="error" :closable="false" show-icon/></el-tab-pane></el-tabs>
  <el-dialog v-model="dialog" title="示例对话框" width="min(480px, calc(100vw - 32px))" append-to-body align-center><p>此预览仅使用本地状态。</p><template #footer><el-button @click="dialog=false">取消</el-button><el-button type="primary" @click="dialog=false">确定</el-button></template></el-dialog>
  <el-drawer v-model="drawer" title="示例抽屉" append-to-body size="min(480px,100vw)"><p>此预览仅使用本地状态。</p></el-drawer>
</section>
</template>
<style scoped>
.gallery{padding:var(--ui-space-6);margin:var(--ui-space-4) 0;border:1px solid var(--workspace-line);border-radius:var(--ui-radius-dialog);background:var(--workspace-surface);box-shadow:var(--ui-shadow-panel)}.gallery h2{margin:0 0 12px}.fields{display:flex;flex-wrap:wrap;gap:16px}.fields label{display:flex;flex-direction:column;gap:6px;min-width:210px}.fields label:first-child{width:min(100%,340px)}.actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:16px}
</style>
