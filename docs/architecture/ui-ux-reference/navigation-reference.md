# 导航与参考证据索引

取证日期为 2026-12-11，Chrome 1440×900，DPR 1。证据包位于 `test-results/vue-product-design-02.zip`。包内 `references.json` 记录请求 URL、实际落地 URL、访问结果和截图文件；公网参考与隔离项目截图分目录。截图用于研发对照。Git 保存来源、决策及证据索引。

| 优先级 | 实际参考 | 截图 | 采用与边界 |
|---|---|---|---|
| 1 | [Semi Design Navigation](https://semi.design/zh-CN/navigation/navigation) | `semi-navigation.png` | 侧栏按任务域分组，折叠图标有名称；保留 Legacy 菜单和既有角色可见性 |
| 2 | [Ant Design Pro 演示](https://preview.pro.ant.design/welcome/) | `ant-pro.png` | 全局导航负责浏览目标，页面负责创建和批量动作；面包屑沿业务去向 |
| 3 | [Linear](https://linear.app/) 与 [Inbox](https://linear.app/docs/inbox) | `linear.png`、`linear-inbox.png` | 左侧与画布保持清晰节奏，轻按钮只在对应区域强调，使用平台自己的字号、品牌和蓝色 |
| 4 | [Vercel Dashboard](https://vercel.com/dashboard) 与 [Runtime Logs](https://vercel.com/docs/logs/runtime) | `vercel-dashboard.png`、`vercel-logs.png` | Dashboard 实际跳转登录，截图只证明访问限制。技术任务与日志结构参照可公开读取的官方文档 |
| 5 | [shadcn/ui Blocks](https://ui.shadcn.com/blocks) 与 [Sidebar](https://ui.shadcn.com/blocks/sidebar) | `shadcn.png`、`shadcn-sidebar.png` | 只借鉴分组与紧凑间距。继续在 Vue 和 Element Plus 中实现 |
| 6 | [SaaSUI B2B 示例](https://www.saasui.design/b2b-saas-ui-design) | `saasui.png` | 作真实 B2B 场景检查资料，按使用情境比较数据、设置和工作流 |

距页面最近的返回与对象名称相连，Shell 保留一级导航和所属域。算法库的独立详情和素材轴线已具备所需职责，不再添加第二层通用侧栏。下一次导航调整继续使用实际页面在三档桌面对照，并覆盖折叠、项目切换和键盘。

Semi 组件补充截图覆盖 Breadcrumb、Button、Dropdown、Popover、Tag、Badge、Table、SideSheet、Empty 与 Tooltip，均在同日 Chrome 中取得。对应文件为 `semi-breadcrumb.png`、`semi-button.png`、`semi-dropdown.png`、`semi-popover.png`、`semi-tag.png`、`semi-badge.png`、`semi-table-filter.png`、`semi-side-sheet.png`、`semi-empty.png`、`semi-tooltip.png`。组件实际 URL 见包内索引。

## 模块映射

| 模块 | 参考与应用边界 |
|---|---|
| 算法库 | Ant Design Pro 的页面结构与 Linear 的轻操作，保留算法卡片 |
| 训练任务、母模型管理、算力与节点 | Ant Design Pro 的查询和详情、Vercel 公开资料的技术状态与运行记录 |
| 素材库 | Linear 的结果附近筛选和 Semi 的标签，已完成首批撤销交互 |
| 公共负样本池 | Semi 的分类、多选及状态表现，继续使用原业务资格判断 |
| 人工标注与母模型评测 | 现有专业画布、结果对照与正式操作，外部资料仅辅助检查工作区布局 |
| 模型转换 | Vercel 公开部署与日志资料，按项目保留转换状态、证据阶段和硬件资格 |
| 平台对接 | Ant Design Pro 的查询、详情和操作分区，保留原配置和回执 |
