<script setup lang="ts">
import {ref} from 'vue';
import {ElDatePicker,ElDialog,ElDrawer,ElInputNumber,ElTabs,ElTabPane,ElPopover,ElTooltip} from 'element-plus';
import 'element-plus/es/components/date-picker/style/css';
import 'element-plus/theme-chalk/el-input-number.css';
import 'element-plus/theme-chalk/el-dialog.css';
import 'element-plus/theme-chalk/el-tabs.css';
import 'element-plus/theme-chalk/el-tab-pane.css';
import 'element-plus/theme-chalk/el-popover.css';
import 'element-plus/theme-chalk/el-tooltip.css';
import OverflowActionMenu from './OverflowActionMenu.vue';
import WorkspaceBackButton from './WorkspaceBackButton.vue';
import WorkspaceStatus from './WorkspaceStatus.vue';

const selected=ref<string[]>(['低照度巡检与高反光表面检测 · 验证集 2026.12']);
const date=ref(''), amount=ref(1), dialog=ref(false), dialogSize=ref<'S'|'M'|'L'|'XL'>('M'), tab=ref('overview');
const exampleDialog=ref(false), exampleDrawer=ref(false);
const page=ref(2);
const options=['低照度巡检与高反光表面检测 · 验证集 2026.12','室外交通流量 · 独立 Test','密集目标 · 训练素材'];
const rows=[
  {name:'吸烟检测 v3',state:'已标注 · 2框',target:'720 × 480'},
  {name:'低照度走廊 2026-12',state:'待审核',target:'1280 × 720'},
  {name:'高反光表面 01',state:'已确认无目标 · 0框',target:'640 × 480'},
];
const dialogWidths={S:'480px',M:'680px',L:'940px',XL:'1200px'};
function openSize(size:'S'|'M'|'L'|'XL'){dialogSize.value=size;dialog.value=true}
</script>
<template>
 <section class="gallery" aria-label="控件预览">
  <header class="gallery-heading">
   <div><p class="gallery-eyebrow">研发与验收预览</p><h2>共享组件与状态</h2><p>用于集中核对按钮、表单、菜单、弹窗、表格、状态及空异常反馈。该区域不是正式业务菜单。</p></div>
   <el-tag type="info" effect="plain">Design System · 04</el-tag>
  </header>
  <el-tabs v-model="tab">
   <el-tab-pane label="按钮与表单" name="overview">
    <section class="demo-block" aria-label="按钮状态矩阵">
     <h3>按钮状态矩阵</h3>
     <p>普通高度 36px；表格内 30px；所有等级保持相同圆角、图标间距和焦点边界。焦点由键盘触发。</p>
     <div class="button-state-grid">
      <div class="button-state"><span class="control-state-label">Primary 主要</span><el-button type="primary">主要操作</el-button></div>
      <div class="button-state"><span class="control-state-label">Secondary 次级</span><el-button class="workspace-action-secondary">次级操作</el-button></div>
      <div class="button-state"><span class="control-state-label">Soft 轻量</span><el-button class="workspace-action-soft">查看详情</el-button></div>
      <div class="button-state"><span class="control-state-label">Ghost 辅助</span><el-button class="workspace-action-ghost">辅助操作</el-button></div>
      <div class="button-state"><span class="control-state-label">Danger 危险</span><el-button type="danger" plain>删除</el-button></div>
      <div class="button-state"><span class="control-state-label">Icon 图标</span><el-button class="workspace-action-icon" aria-label="图标更多">···</el-button></div>
      <div class="button-state"><span class="control-state-label">Disabled 禁用</span><el-button type="primary" disabled>不可用</el-button></div>
      <div class="button-state"><span class="control-state-label">Disabled · 无权限</span><el-button disabled>无权限</el-button></div>
      <div class="button-state"><span class="control-state-label">Disabled · Soft</span><el-button class="workspace-action-soft" disabled>仅查看</el-button></div>
      <div class="button-state"><span class="control-state-label">Loading 提交</span><el-button type="primary" loading>提交中</el-button></div>
      <div class="button-state"><span class="control-state-label">Loading · 普通</span><el-button loading>读取中</el-button></div>
      <div class="button-state"><span class="control-state-label">Focus 键盘焦点</span><el-button class="workspace-action-secondary" data-gallery-focus>焦点操作</el-button></div>
      <div class="button-state"><span class="control-state-label">普通 Dropdown</span><el-dropdown trigger="click"><el-button>更多操作</el-button><template #dropdown><el-dropdown-menu><el-dropdown-item>示例操作</el-dropdown-item><el-dropdown-item disabled>不可用操作</el-dropdown-item></el-dropdown-menu></template></el-dropdown></div>
      <div class="button-state"><span class="control-state-label">危险菜单项</span><OverflowActionMenu label="危险菜单示例"><el-dropdown-item>普通菜单项</el-dropdown-item><el-dropdown-item divided class="workspace-menu-danger">危险操作</el-dropdown-item></OverflowActionMenu></div>
     </div>
     <WorkspaceBackButton label="返回素材库"/>
    </section>
    <section class="demo-block" aria-label="输入控件">
     <h3>输入与选择</h3>
     <div class="fields">
      <label>素材名称<el-input model-value="吸烟检测 01.jpg" aria-label="素材名称" clearable/></label>
      <label>数据范围<el-select v-model="selected" multiple filterable clearable collapse-tags placeholder="搜索数据范围" aria-label="搜索并多选"><el-option v-for="item in options" :key="item" :label="item" :value="item"/><el-option label="已归档测试集 · 无可用版本" value="disabled" disabled/></el-select></label>
      <label>日期<el-date-picker v-model="date" type="date" placeholder="选择日期" aria-label="日期"/></label>
      <label>数量<el-input-number v-model="amount" :min="0" aria-label="数量"/></label>
     </div>
    </section>
    <section class="demo-block" aria-label="菜单与浮层">
     <h3>菜单与浮层</h3>
     <div class="actions">
      <el-popover title="筛选条件" :width="300" trigger="click"><template #reference><el-button>筛选</el-button></template><p>标签、批次、质量状态与日期等条件收在筛选浮层中，点击“应用”才改变真实范围。</p></el-popover>
      <el-tooltip content="禁用原因：缺少项目权限" placement="top"><span><el-button disabled>禁用操作</el-button></span></el-tooltip>
     </div>
     <div class="actions">
      <el-popover title="提示" content="这是一段本地示例说明。" trigger="click"><template #reference><el-button>查看说明</el-button></template></el-popover>
      <el-tooltip content="控件提示" placement="top"><el-button>悬停提示</el-button></el-tooltip>
      <el-button @click="exampleDialog=true">打开对话框</el-button>
      <el-button @click="exampleDrawer=true">打开抽屉</el-button>
     </div>
    </section>
   </el-tab-pane>
   <el-tab-pane label="状态" name="table">
    <section class="demo-block">
     <h3>状态</h3>
     <div class="actions">
      <WorkspaceStatus tone="success" label="已标注"/>
      <WorkspaceStatus tone="ready" label="已就绪"/>
      <WorkspaceStatus tone="running" label="运行中"/>
      <WorkspaceStatus tone="pending" label="排队中"/>
      <WorkspaceStatus tone="warning" label="待审核"/>
      <WorkspaceStatus tone="failed" label="失败"/>
      <WorkspaceStatus tone="disabled" label="已停用"/>
      <WorkspaceStatus tone="unknown" label="状态未知"/>
     </div>
    </section>
    <section class="demo-block">
     <h3>表格、批量选择与分页</h3>
     <el-table :data="rows" row-key="name" style="width:100%">
      <el-table-column type="selection" width="44"/>
      <el-table-column label="素材" min-width="200"><template #default="{row}"><strong>{{row.name}}</strong><small class="demo-secondary">{{row.target}}</small></template></el-table-column>
      <el-table-column label="状态" min-width="150"><template #default="{row}"><WorkspaceStatus :tone="row.state==='待审核'?'warning':row.state.includes('无目标')?'ready':'success'" :label="row.state"/></template></el-table-column>
      <el-table-column label="操作" width="180"><template #default><el-button class="workspace-action-soft">查看详情</el-button><OverflowActionMenu label="更多表格操作"><el-dropdown-item>重新检查</el-dropdown-item><el-dropdown-item divided class="workspace-menu-danger">删除</el-dropdown-item></OverflowActionMenu></template></el-table-column>
     </el-table>
     <div class="demo-batch-bar" role="region" aria-label="批量操作示例"><span>已选 12 张 · 跨页选择</span><div><el-button class="workspace-action-soft">人工标注</el-button><el-button class="workspace-action-soft">AI 预标注</el-button><el-button type="danger" plain>删除</el-button></div></div>
     <el-pagination v-model:current-page="page" :page-size="48" :total="912" layout="prev, pager, next, jumper" :pager-count="7"/>
    </section>
    <section class="demo-block">
     <h3>加载、空数据与错误</h3>
     <el-skeleton :rows="2" animated/>
     <el-empty description="当前条件下没有素材"/>
     <el-alert title="示例错误状态：读取失败，请重试。" type="error" :closable="false" show-icon/>
    </section>
   </el-tab-pane>
   <el-tab-pane label="弹窗" name="dialog">
    <section class="demo-block">
     <h3>业务弹窗尺寸</h3>
     <p>S 用于确认和短表单；M 用于普通配置；L 用于复杂交付或转换；XL 用于报告和图片工作区。</p>
     <div class="actions"><el-button @click="openSize('S')">S 弹窗</el-button><el-button @click="openSize('M')">M 弹窗</el-button><el-button @click="openSize('L')">L 弹窗</el-button><el-button @click="openSize('XL')">XL 弹窗</el-button></div>
     <div class="dialog-preview"><span>弹窗结构</span><strong>固定 Header / 唯一可滚动 Body / 固定 Footer</strong><p>宽度随视口收缩；高缩放时内容滚动，关闭 X、Esc 与取消复用同一离开保护。</p></div>
    </section>
   </el-tab-pane>
  </el-tabs>
  <el-dialog v-model="dialog" :title="`共享业务弹窗 · ${dialogSize}`" :width="`min(${dialogWidths[dialogSize]},calc(100vw - 48px))`" align-center append-to-body :close-on-click-modal="false">
   <p>此预览仅使用本地状态。Header、Body、Footer 固定分层，Body 是唯一滚动区。</p>
   <div class="dialog-filler"><p v-for="index in 6" :key="index">可滚动业务内容 {{index}}。关闭弹窗时应恢复触发按钮的焦点。</p></div>
   <template #footer><el-button @click="dialog=false">取消</el-button><el-button type="primary" @click="dialog=false">确认</el-button></template>
  </el-dialog>
  <el-dialog v-model="exampleDialog" title="示例对话框" width="min(480px,calc(100vw - 32px))" append-to-body align-center>
   <p>此预览仅使用本地状态。</p>
   <template #footer><el-button @click="exampleDialog=false">取消</el-button><el-button type="primary" @click="exampleDialog=false">确定</el-button></template>
  </el-dialog>
  <el-drawer v-model="exampleDrawer" title="示例抽屉" append-to-body size="min(480px,100vw)">
   <p>此预览仅使用本地状态。</p>
  </el-drawer>
 </section>
</template>
<style scoped>
.gallery{padding:24px;margin:16px 0;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-dialog);background:var(--ui-surface);box-shadow:var(--ui-shadow-panel)}
.gallery-heading{display:flex;align-items:flex-start;justify-content:space-between;gap:16px;margin-bottom:16px}
.gallery-heading h2{margin:2px 0 6px;font-size:22px;font-weight:600}
.gallery-heading p{margin:0;color:var(--ui-text-secondary);font-size:13px;line-height:1.6;max-width:820px}
.gallery-eyebrow{color:var(--ui-primary-strong)!important;font-size:12px;font-weight:600}
.demo-block{padding:16px 0;border-top:1px solid var(--ui-border-soft);min-width:0}
.demo-block h3{margin:0 0 8px;font-size:15px;font-weight:600}
.demo-block>p{margin:0 0 12px;color:var(--ui-text-secondary);font-size:13px;line-height:1.6}
.fields{display:flex;flex-wrap:wrap;gap:16px}
.fields label{display:grid;gap:6px;min-width:210px;color:var(--ui-text-secondary);font-size:12px}
.fields label:first-child{flex:1 1 260px}
.fields :deep(.el-select),.fields :deep(.el-date-editor),.fields :deep(.el-input-number){width:100%}
.actions{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:10px 0}
.actions :deep(.el-button){margin:0}
.button-state-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px 14px;align-items:start;margin-top:10px}
.button-state{display:grid;gap:6px;min-width:0}
.control-state-label{color:var(--ui-text-secondary);font-size:11px;line-height:1.4;font-weight:600}
.button-state :deep(.el-button){margin:0;width:fit-content;max-width:100%}
.button-state :deep(.el-dropdown){display:inline-flex;max-width:100%}
.demo-secondary{display:block;color:var(--ui-text-secondary);font-size:12px;margin-top:2px}
.demo-batch-bar{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin:12px 0;padding:10px 12px;border:1px solid var(--ui-shell-selected-border);border-radius:10px;background:var(--ui-primary-soft);font-size:13px}
.demo-batch-bar>div{display:flex;flex-wrap:wrap;gap:6px}
.demo-batch-bar :deep(.el-button){margin:0}
.dialog-preview{display:grid;gap:5px;margin-top:12px;padding:14px;border:1px solid var(--ui-border-soft);border-radius:10px;background:var(--ui-field-bg)}
.dialog-preview span{color:var(--ui-text-secondary);font-size:12px}
.dialog-preview strong{font-size:14px}
.dialog-preview p{margin:0;color:var(--ui-text-secondary);font-size:12px;line-height:1.6}
.dialog-filler p{margin:10px 0;color:var(--ui-text-secondary);font-size:13px}
.gallery :deep(.el-tabs__header){margin-bottom:8px}
@media(max-width:680px){.gallery{padding:16px}.gallery-heading{flex-direction:column}.fields label{min-width:100%;flex-basis:100%}.demo-batch-bar{align-items:flex-start;flex-direction:column}}
</style>
