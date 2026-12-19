# 畅联云算法训练平台｜主设计系统 MASTER

> 权威视觉规范：CL-AI-PRODUCT-DESIGN-SYSTEM-FINAL。业务功能保留与验收仍以
> `docs/architecture/VUE_FULL_MIGRATION_MASTER.md`、`docs/architecture/EXISTING_FEATURE_PRESERVATION.md` 为准。
> 本文件只定义界面语言与共享控件合同；与旧版 UI/UX 文档中的颜色、字号、模板冲突时，以本文件为准。

## 1. 产品气质

Professional AI Workspace。高级浅色、冷灰蓝、克制、精致、清晰、高效。
借鉴 Linear 的壳层与信息组织、shadcn/ui 的控件状态、FiftyOne 的图库、CVAT 的标注工作台、
W&B 的训练报告、IBM Carbon 的表格与批量操作。最终只保留畅联云自己的语言，不拼接品牌皮肤。

禁止：花哨渐变、装饰性动画、同质化大圆角卡片、每层重复边框、全站毛玻璃、裸文字链接冒充业务按钮、
仅用颜色表达状态、技术 ID 干扰正常操作。

## 2. Token（唯一入口）

唯一实现：`frontend/src/styles/workspace-tokens.css`。Element Plus 变量只映射到该语义层。
组件不得硬编码品牌色、状态色或重复覆盖 `--el-color-primary`。

| 语义 | 值 |
|---|---|
| 页面背景 `--ui-bg` | `#F4F6FA` |
| 内容表面 `--ui-surface` | `#FFFFFF` |
| 次级表面 `--ui-surface-muted` | `#EDF2F8` |
| 正文 `--ui-text` | `#182230` |
| 辅助文字 `--ui-text-secondary` | `#64748B` |
| 普通边框 `--ui-border` | `#DCE3ED` |
| 悬停背景 `--ui-control-hover` | `#EAF0FC` |
| 品牌主色 `--ui-primary` | `#315BE8` |
| 主色 Hover `--ui-primary-strong` | `#254FD2` |
| 主色 Active `--ui-primary-active` | `#1C40B4` |
| 成功 `--ui-success` | `#16835D` |
| 警告 `--ui-warning` | `#B7791F` |
| 失败 `--ui-danger` | `#D14343` |
| 未知/中性 `--ui-status-unknown` | `#64748B` |

圆角：按钮/输入 8px，面板 12px，业务弹窗 16px，菜单/Popover 10px。
阴影：普通表面以轻边框为主；调用 `--ui-shadow-panel/float/dialog`，不逐卡片叠加厚阴影。
间距只使用 4/8/12/16/24/32/40px；页面边距 20–24px；区块 16px；控件内部 8–12px。

字体：离线系统/中文字体栈。页面标题 22px/600，弹窗标题 18px/600，区域标题 15–16px/600，
正文 14px，辅助 12–13px。数字、指标、时间使用 `font-variant-numeric: tabular-nums`。

动效：普通 120–180ms，弹窗 180–240ms，禁止弹跳和 hover 改尺寸；尊重 `prefers-reduced-motion`。
毛玻璃只用于导航壳、弹窗遮罩、固定工具栏、Popover。表格、表单、指标、图片画布保持清晰实面。

## 3. 按钮

| 等级 | 用途 | 实现 |
|---|---|---|
| Primary | 当前业务区唯一主操作 | `el-button type="primary"` |
| Secondary | 返回、取消、刷新、筛选应用 | `workspace-action-secondary` |
| Soft | 查看、编辑、局部业务动作 | `workspace-action-soft` |
| Ghost/Tertiary | 低频辅助动作 | `workspace-action-ghost` / `workspace-action-tertiary` |
| Icon | 更多、关闭、缩放、复制 | `workspace-action-icon` + `aria-label` + `title` |
| Danger | 删除、停止、回退 | `type="danger"` / `plain` |

普通高度 34–36px，表格行内 28–30px，图标 30–34px。图标 14–16px，图标与文字间距 6–8px，
水平 padding 12–16px，同一区域基线一致。必须覆盖 default/hover/active/focus-visible/disabled/loading/danger。
loading 保留尺寸，提交中防重复提交；禁用必须有真实权限/资格依据，必要时 Tooltip 说明原因。

链接与真实导航允许使用 `RouterLink`/`a`，但必须呈现统一按钮或菜单项外观，禁止浏览器默认蓝色下划线。

## 4. 菜单与覆盖层

更多菜单统一 `OverflowActionMenu` 或一致 `el-dropdown`，菜单项至少 32px 高、文字深灰、左右留白统一、
危险项独立分组。菜单及 Select/DatePicker/Tooltip/Popover/MessageBox 会被 Teleport 到 body，
样式必须由全局 `workspace-controls.css` 负责，不能依赖局部 scoped CSS。

`el-dropdown-menu__item` 内的 `a` 必须继承文字色、去除 hover 下划线；键盘上下移动、Enter 确认、Esc 关闭。
菜单不得被父容器 overflow 裁切。

## 5. 弹窗体系

算法库是背景工作区；算法详情、版本详情、转换配置/记录/详情、模型交付、训练报告、独立评测、
困难样本、场景验证等均以居中业务弹窗承载，保留背景列表身份和筛选状态。

尺寸：S 440–480px，M 640–720px，L 900–1000px，XL 1120–1280px。统一：

```css
width: min(var(--workspace-dialog-width), calc(100vw - 48px));
max-height: calc(100dvh - 48px);
```

Header/Footer 固定不滚动，Body 是唯一滚动区并设置 `min-height: 0; overflow: auto`。
Header 有标题、必要对象身份、状态、足够大的关闭按钮。Footer 按真实需要决定。
关闭 X、Esc、取消、返回上一层、路由切换必须复用同一未保存保护；不能重复确认。
业务状态保留优先于 destroy-on-close；上传 Runtime 不得因弹窗销毁丢失。

## 6. 页面模板

- A 列表管理：页头 → 筛选 → 主表面 → 分页。
- B 图库浏览：页头 → 状态 Tab/筛选 → 图片网格/列表 → 分页 → 仅在选中时出现的批量栏。
- C 专业编辑：工具区 → 画布/队列/属性三栏或无干扰画布。
- D 任务详情：状态摘要 → 进度 → 主要操作 → Tab 分层证据。
- E 配置表单：分组折叠 → 两至三列对齐网格 → 固定保存栏。
- F 报告分析：状态摘要 → 核心指标 → 一个主趋势 → 分 Tab 的详细证据。

每页只有一个 H1。页头左侧标题与必要说明，右侧主操作；每区只有一个最主要蓝色按钮。
空数据、加载、失败、未知、禁用、提交中、部分成功等状态不得伪装为 0 或成功。

## 7. 返回与导航

一级页面使用侧栏切换，不显示多余返回。二级页面在标题左侧显示一个真实实体 button：
`← 返回素材库`、`← 返回训练任务`、`← 返回算法库`；必须有边框、高度、Hover、Focus、箭头及明确业务名。
正常标题区只保留一个主要返回。真实跨宿主兼容来源放入低频“更多”菜单或兼容入口，不并列第二个返回。

沿业务链传播白名单 query（项目、算法、版本、任务、素材、分页、筛选、多标签 label 数组、layout、Tab）。
不机械复制全部 query。切换项目/账号清理旧上下文。继续使用 `safeReturnHref` 安全校验。

## 8. 状态与可访问性

状态同时使用文字/图标/颜色；成功=#16835D，警告=#B7791F，失败=#D14343，未知/中性=#64748B。
按钮、菜单、Tab、分页、弹窗关闭、返回必须有 `:focus-visible` 2px outline。
图库多选：普通浏览复选框不常驻，hover/键盘焦点/选择模式下显示，已选保持勾选与主色边框；
隐藏视觉不得破坏键盘访问和 aria。

滚动：页面无横向溢出；表格可在自身内部横向滚动；弹窗 Footer、分页、批量栏、菜单不被遮挡。
长文件名单行省略，SHA 可复制且不撑破布局。

## 9. 模块级特殊要求

- 算法库：背景为卡片列表；详情以版本管理为核心；训练报告/评测/转换/交付为独立弹窗。
  转换详情按转换结果→质量验证→执行日志分层，明确“编译≠数值一致≠检测一致≠硬件通过”。
  模型交付突出当前阶段、是否可发布、阻断原因、下一步；Artifact/SHA/OSS 收进技术证据。
- 素材库：图片优先；大图/标准/紧凑密度；默认标准；状态与框数一行紧凑；批量栏只在有选择时出现，
  与分页共同处于内容底部且不遮挡最后一排。素材详情为 XL 图片查看弹窗：画布 65–75%，
  右侧信息 25–35%，深冷灰画布 `#17212E`，保留缩放/平移/适应/原图/全屏/框开关/上一张/下一张/原图/历史。
- 上传：素材库顶部只允许“上传素材”“更多操作”；统一紧凑上传弹窗内提供图片上传/ZIP 导入，
  保留 Uppy/原 Runtime/任务恢复；网络完成与服务器入库确认分别显示。
- AI：自动标注及清洗目录使用 AI 标注任务/自动清洗任务两个业务 Tab；创建/详情居中弹窗；
  审核为左队列/中画布/右候选三栏，候选与正式 GT 严格区分。
- 训练报告：XL 弹窗，五个 Tab（概况/过程/独立评测/样本诊断/溯源）；单一主趋势图，
  指标来源切换后明确标注归档 Val/历史最佳/最终 Epoch，不混用。
- 训练策略：首次/迭代二级切换；参数分组折叠；错误定位展开对应组；不改变序列化及默认值。

## 10. 组件与源码约束

共享职责：PageHeader、WorkspaceBackButton、OverflowActionMenu、Dialog、StatusTag/WorkspaceStatus、
FilterBar/Popover、Pagination、MaterialPreview、ReadOnlyFacts、MaterialBatchPanel、BatchToolbar、Tabs、FormSection。
已有能力优先完善，不重复造 Viewer/Store/路由框架/上传框架。
Teleport 浮层统一全局样式。禁止用全站 `a { text-decoration:none }` 误伤第三方画布、Uppy、图表。

研发展示区使用现有 `ControlGallery`/CatalogPreview 预览入口，不新增生产业务菜单。
