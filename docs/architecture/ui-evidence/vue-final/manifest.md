# Vue Final 代表性 UI 截图清单

更新日期：2026-12-16（Asia/Shanghai）。

- 截图生成方式：实际构建后的独立 Vue SPA / Embedded 页面；普通页面使用真实 Chrome 与隔离 HTTP 夹具；训练创建弹窗使用真实 Chrome 浏览器缩放 125%/150%（`chrome.settingsPrivate.setDefaultZoom`，真实 `devicePixelRatio`），不使用 CSS zoom 冒充。
- 本轮视觉整改的页面源码对应提交：`8ad8a5e3b304ce996d6bf96e2e061e73af078b83`；训练报告语义修复与合法配置真实 150% 创建场景的页面/测试源码提交：`bbdc4ae7ca19f0e5445d8d73a6d54a1b099f7e03`；统一 Vue 正式工作区入口、返回来源、Embedded 原生素材/ZIP 入口与新质量恢复链接的源码提交：`87d861c5b132584a2ed2f85722493a6d094b4264`；未修改的 AI 失败导出截图仍来自 `2b94f0dab026c149bb3ee0102ea4f3a6c7ccea96`。逐图见 `source_commit_sha`。
- 表中 `source_commit_sha` 是截图生成时页面/测试源码对应的提交；截图在提交前生成但内容与对应提交一致，随后只追加文档/证据，未再改所截页面源码。
- 隔离夹具：全部为合成测试夹具（HTTP mock 或隔离测试服务器），不含真实用户数据、生产素材、生产数据库、真实凭据、真实第三方账户或私有生产地址。
- 这些仓库截图是便于直接读取的代表图；完整视觉证据以精确 SHA 的 GitHub Actions Artifact 为准（`vue-catalog-preview-<sha>`、`ai-annotation-ui-<sha>-shard-*`、`p1z-workbench-<sha>`）。

> **2026-12-16 本轮补充（VUE-FINAL-PRODUCT-RECTIFICATION）**：页面与测试源码主提交 `43f4e99e296e26768d44341484800813e98b58ca`；后续返回优先级与素材多标签筛选补修源码提交 `e967c4ce2`、`33f623458`；截图生成源码 SHA 保留对应行记录。追加 11 张本轮整改截图后，仓库截图共 34 张；此前 23 张未改动，旧表格行的源码 SHA 保持历史真实值。新截图全部来自隔离测试服务器/合成夹具，不含真实客户资料；视觉仍待 GPT 目视。

| 文件 | 页面 | 宿主 | 路由 / 入口 | 视口 / 图片 | 浏览器缩放 | 业务状态 | 夹具类型 | 生成源码 SHA |
|---|---|---|---|---|---|---|---|---|
| `ai-tasks-embedded-readonly-1280x720-z100.png` | AI 标注任务目录 | Embedded 内嵌 Vue | `/ai-fixture?vue_ai_tasks=1` | 1280×720 | 100% | 只读任务目录；失败标签使用危险状态色；新建/任务工作区/清洗/详情/审核与更多菜单保持 | 隔离 HTTP 夹具 | `8ad8a5e3b304ce996d6bf96e2e061e73af078b83` |
| `ai-task-export-spa-failure-evidence-1440x900-z100.png` | AI 任务详情与失败记录导出 | 独立 SPA | `/app/#/projects/p/ai/tasks` | 1440×900 | 100% | 非空详情弹窗、3 条失败记录、导出菜单、历史诊断字段（本轮未改，沿用） | 隔离 HTTP 夹具 | `2b94f0dab026c149bb3ee0102ea4f3a6c7ccea96` |
| `conversion-detail-spa-finished-1280x720-z100.png` | 转换任务详情 | 独立 SPA | `/app/#/projects/p/conversions/job-1` | 视口 1280×720 / 整页 1280×1688 | 100% | 紧凑多列概况、质量准入摘要前置、详细证据折叠、产物与技术信息保持可查 | 隔离 HTTP 夹具 | `8ad8a5e3b304ce996d6bf96e2e061e73af078b83` |
| `training-presets-spa-configured-1440x900-z100.png` | 训练策略 | 独立 SPA | `/app/#/projects/p/training-presets` | 视口 1440×900 / 整页 1440×1940 | 100% | 参数分组保留；patience/early_stopping 同组相邻本地网格；原始 ISO 更新时间可见 | 隔离 HTTP 夹具 | `8ad8a5e3b304ce996d6bf96e2e061e73af078b83` |
| `model-delivery-spa-pending-1280x720-z100.png` | 模型交付工作台 | 独立 SPA | `/app/#/projects/p/algorithms/a/versions/v/delivery` | 1280×720 | 100% | 预检通过明确为“仅预检，尚未发布”；自动当前交付角色中文化；Artifact/Weight/SHA 紧凑且可复制 | 隔离 HTTP 夹具 | `8ad8a5e3b304ce996d6bf96e2e061e73af078b83` |
| `training-report-spa-receipt-1440x900-z100.png` | 训练报告 | 独立 SPA | `/app/#/projects/p/training/tasks?query=needle&status=SUCCEEDED` → 训练报告 | 1440×900 | 100% | 成功训练摘要：独立 Test、归档 best.pt 指标（归档 Epoch 3）与最终 Epoch 分开呈现；归档轮次=真实归档轮次；best.pt/last.pt 身份独立展示 | **隔离 HTTP 夹具（合成指标，非真实训练结果）** | `bbdc4ae7ca19f0e5445d8d73a6d54a1b099f7e03` |
| `training-report-spa-trace-1280x720-z100.png` | 训练报告训练溯源 | 独立 SPA | 同一训练报告 → 训练溯源 | 1280×720 | 100% | 身份/冻结基准与版本关系/血缘分栏；长 SHA 省略且可复制；无 `[object Object]` | **隔离 HTTP 夹具（合成指标，非真实训练结果）** | `bbdc4ae7ca19f0e5445d8d73a6d54a1b099f7e03` |
| `hard-sample-review-spa-1440x900-z100.png` | 困难样本与下一轮训练（待采纳） | 独立 SPA | 独立评测 → 困难样本与继续训练 | 1440×900 | 100% | 任务状态/已选数量摘要；可挖掘素材与已审核候选带素材预览、文件名/ID、资格/选择状态；部分采纳确认前 | 隔离 HTTP 夹具（合成任务/候选） | `8ad8a5e3b304ce996d6bf96e2e061e73af078b83` |
| `hard-sample-partial-adoption-spa-1440x900-z100.png` | 困难样本与下一轮训练（部分采纳回执） | 独立 SPA | 同上 | 1440×900 | 100% | 只采纳所选候选后显示原补数回执 `cs1 · 1 张` 与继续训练入口；不再显示采纳入口 | 隔离 HTTP 夹具（合成任务/候选） | `8ad8a5e3b304ce996d6bf96e2e061e73af078b83` |
| `pc-create-dialog-1280x720-browserzoom-125.png` | 训练创建三步弹窗（步骤1） | 独立 SPA | 训练任务 → 新建训练 → 选择算法 | 1280×720 | **真实 Chrome 125%** | 实际 Skeleton 消失，模型/素材业务表单加载完成 | 真实 Chrome + 隔离测试服务器（合成算法/素材） | `8ad8a5e3b304ce996d6bf96e2e061e73af078b83` |
| `pc-create-dialog-1280x720-browserzoom-150.png` | 训练创建三步弹窗（步骤1） | 独立 SPA | 同上 | 1280×720 | **真实 Chrome 150%** | 实际 Skeleton 消失，模型/素材业务表单加载完成（非空壳） | 真实 Chrome + 隔离测试服务器（合成算法/素材） | `8ad8a5e3b304ce996d6bf96e2e061e73af078b83` |
| `pc-create-dialog-actions-1280x720-browserzoom-125.png` | 训练创建弹窗底部操作区 | 独立 SPA | 同上 → 滚动到弹窗内部底部 | 1280×720 | **真实 Chrome 125%** | 弹窗内部滚动；取消与下一步实际可达 | 真实 Chrome + 隔离测试服务器（合成算法/素材） | `8ad8a5e3b304ce996d6bf96e2e061e73af078b83` |
| `pc-create-dialog-actions-1280x720-browserzoom-150.png` | 训练创建弹窗底部操作区 | 独立 SPA | 同上 | 1280×720 | **真实 Chrome 150%** | 弹窗内部滚动；取消与下一步实际可达 | 真实 Chrome + 隔离测试服务器（合成算法/素材） | `8ad8a5e3b304ce996d6bf96e2e061e73af078b83` |
| `pc-create-dialog-step3-1280x720-browserzoom-150.png` | 训练创建三步弹窗（步骤3） | 独立 SPA | 同上 → 下一步 ×2 → 确认创建 | 1280×720 | **真实 Chrome 150%** | 三步真实业务表单；步骤标题焦点切换；确认创建摘要可见 | 真实 Chrome + 隔离测试服务器（合成算法/素材） | `8ad8a5e3b304ce996d6bf96e2e061e73af078b83` |
| `pc-create-dialog-valid-1280x720-zoom-150.png` | 训练创建三步弹窗（合法配置步骤1） | 独立 SPA | 训练任务 → 新建训练 → 选择算法 | 1280×720 | **真实 Chrome 150%** | 已选择合规 CPU 资源、合法母模型乙和两张已标注/就绪素材，选择 person 正式标签；Skeleton 消失，内部滚动区与底部取消/下一步可达 | 真实 Chrome + 隔离测试服务器（**真实已标注/就绪素材**；合法母模型/资源 HTTP 夹具；不提交训练/不启动 Worker） | `bbdc4ae7ca19f0e5445d8d73a6d54a1b099f7e03` |
| `pc-create-dialog-valid-actions-1280x720-zoom-150.png` | 合法训练创建弹窗底部操作区 | 独立 SPA | 同一合法配置 → 内部滚动到底 | 1280×720 | **真实 Chrome 150%** | 真实内部滚动，取消/下一步在视口内，确认前无提交 | 真实 Chrome + 隔离测试服务器（**真实已标注/就绪素材**；合法母模型/资源 HTTP 夹具；不提交训练/不启动 Worker） | `bbdc4ae7ca19f0e5445d8d73a6d54a1b099f7e03` |
| `pc-create-dialog-valid-confirm-1280x720-zoom-150.png` | 合法训练创建确认页（步骤3） | 独立 SPA | 同一合法配置 → 下一步 ×2 | 1280×720 | **真实 Chrome 150%** | 到达“确认创建”；训练摘要显示合法母模型乙、合规 CPU 资源、已选 2 张训练素材、正式 GT 标签 1 项；未提交训练 | 真实 Chrome + 隔离测试服务器（**真实已标注/就绪素材**；合法母模型/资源 HTTP 夹具；不提交训练/不启动 Worker） | `bbdc4ae7ca19f0e5445d8d73a6d54a1b099f7e03` |
| `legacy-native-workspace-entry-1440x900.png` | Legacy 顶栏正式工作区入口 | Legacy | `/` → 顶栏入口（当前页“训练任务”） | 1440×900 | 100% | Legacy 页面保留原业务，同时新增“正式 Vue 工作区”入口；点击进入正式 SPA | 隔离测试服务器 / 真实隔离项目与算法数据 | `87d861c5b132584a2ed2f85722493a6d094b4264` |
| `vue-native-return-entry-1440x900.png` | 正式 SPA 跨宿主返回入口 | 独立 SPA | `/app/#/projects/{id}/training/tasks?returnTo=…` | 1440×900 | 100% | 从 Legacy 入口进入正式训练任务工作区；SPA 顶栏提供“返回原业务入口”，返回目标保持原项目/页面 | 隔离测试服务器 / 真实隔离项目与算法数据 | `87d861c5b132584a2ed2f85722493a6d094b4264` |
| `vue-cross-host-return-source-1366x768.png` | 算法库正式工作区返回来源 | 独立 SPA | `/app/#/projects/{id}/algorithms?returnTo=…` | 1366×768 | 100% | 从跨宿主入口进入算法库；页面可见“返回来源”，保留目标算法上下文与合法返回路径 | 隔离测试服务器 / 真实隔离项目与算法创建数据 | `87d861c5b132584a2ed2f85722493a6d094b4264` |
| `embedded-material-library-native-entries-1440x900.png` | Embedded 素材库正式工作区入口 | Embedded 内嵌 Vue | `/material-fixture?vue_material_library=1` | 1440×900 | 100% | 只读素材库保留原选择/筛选/详情，同时提供进入正式素材库、正式上传、正式 ZIP 导入、原生标注与原生标签管理入口 | 隔离 HTTP 夹具（合成素材与缩略图） | `87d861c5b132584a2ed2f85722493a6d094b4264` |
| `legacy-evaluation-native-workspaces-1440x900.png` | Legacy 独立评测正式入口 | Legacy | `/` → 版本评测弹窗（跨宿主入口） | 1440×900 | 100% | 旧评测弹窗保留原能力，新增“正式评测工作区”和“正式困难样本工作区”入口；携带项目、算法、版本与返回上下文 | 隔离 HTTP 夹具（评测指标与样本夹具） | `87d861c5b132584a2ed2f85722493a6d094b4264` |
| `quality-centre-task-recovery-1280x720.png` | 质量中心训练任务与恢复入口 | 独立 SPA | `/app/#/projects/{id}/quality` → 训练与评测 | 1280×720 | 100% | 失败训练任务直接显示“查看恢复资格”；进入原训练任务详情核验恢复资格，不绕过服务端权限/恢复门禁 | 隔离测试服务器 + 训练列表 HTTP 夹具（失败任务） | `87d861c5b132584a2ed2f85722493a6d094b4264` |
| `material-rectification-grid-1440x900.png` | 素材库 | 独立 SPA | `/app/#/projects/{id}/materials` | 1440×900 | 100% | 非空 12 张素材（4 已标注各 2 框、2 已确认无目标、6 待标注）；六状态 Tab、紧凑筛选、六列图库；顶部仅上传素材与更多操作 | 隔离测试服务器 + 合成 BMP 素材 | `43f4e99e296e26768d44341484800813e98b58ca` |
| `material-rectification-grid-1280x720.png` | 素材库 | 独立 SPA | 同上 | 1280×720 | 100% | 1280×720 紧凑网格（5 列），无横向溢出 | 隔离测试服务器 + 合成 BMP 素材 | `43f4e99e296e26768d44341484800813e98b58ca` |
| `material-rectification-list-1440x900.png` | 素材库列表 | 独立 SPA | 同上 → 列表视图 | 1440×900 | 100% | 列表模式：紧凑行，文件名、标注状态、标签或框数、来源、更新时间、操作 | 隔离测试服务器 + 合成 BMP 素材 | `43f4e99e296e26768d44341484800813e98b58ca` |
| `material-rectification-filter-1440x900.png` | 素材筛选弹层 | 独立 SPA | 同上 → 筛选 | 1440×900 | 100% | 紧凑筛选弹层：标签、ZIP 或导入批次、质量状态、数据集、日期与应用/重置 | 隔离测试服务器 + 合成 BMP 素材 | `43f4e99e296e26768d44341484800813e98b58ca` |
| `material-rectification-upload-dialog-1440x900.png` | 上传素材入口 | 独立 SPA | 同上 → 上传素材 | 1440×900 | 100% | 弹窗含保存位置来源选择、上传图片与上传 ZIP 两个正式后续入口 | 隔离测试服务器 + 存储来源 | `43f4e99e296e26768d44341484800813e98b58ca` |
| `material-rectification-selection-1440x900.png` | 素材选择与底部批量栏 | 独立 SPA | 同上 → 勾选 2 张 | 1440×900 | 100% | 已选 2 张、跨页选择、清除选择；底部提供人工标注、AI 预标注、质量检查、更多操作、删除 | 隔离测试服务器 + 合成 BMP 素材 | `43f4e99e296e26768d44341484800813e98b58ca` |
| `material-rectification-detail-1440x900.png` | 素材详情 | 独立 SPA | 同上 → 图片详情 | 1440×900 | 100% | 详情抽屉显示标注状态、框数、标签、来源、历史使用入口，技术详情折叠 | 隔离测试服务器 + 合成 BMP 素材 | `43f4e99e296e26768d44341484800813e98b58ca` |
| `workspace-unified-back-upload-1440x900.png` | 素材上传页统一返回 | 独立 SPA | `/app/#/projects/{id}/materials/upload` + `back` + `returnTo` | 1440×900 | 100% | 标题左侧“返回素材库”；跨宿主兼容返回“返回旧版素材库”；Uppy 上传界面已加载 | 隔离测试服务器 + 存储来源 | `43f4e99e296e26768d44341484800813e98b58ca` |
| `embedded-material-library-more-1440x900.png` | Embedded 素材库 | Embedded 内嵌 Vue | `/?vue_material_library=1` → 素材库预览，更多操作菜单展开 | 1440×900 | 100% | 顶部仅“上传素材”和“更多操作”；菜单收口数据集目录、负样本池、标签管理、刷新与显式旧版兼容工具 | 隔离测试服务器 + 合成 BMP 素材 | `43f4e99e296e26768d44341484800813e98b58ca` |
| `training-wall-dense-1280x720.png` | 训练任务工作台 | 独立 SPA | `/app/#/projects/{id}/training/tasks` | 1280×720 | 100% | 1500+ 隔离训练任务墙；顶部仅“新建训练”和“批量操作”，无完整旧版工作台入口 | 隔离测试服务器 + 合成任务夹具 | `43f4e99e296e26768d44341484800813e98b58ca` |
| `pc-zoom-materials-1280x720-zoom-150.png` | 真实 Chrome 150% 素材库 | 独立 SPA | `/app/#/projects/{id}/materials` | 1280×720（真实缩放150%，innerWidth 853） | **真实 Chrome 150%** | 真实缩放后素材网格自适应，无横向溢出；顶部操作可达（2 张合成素材） | 真实 Chrome + 隔离测试服务器 + 合成素材 | `43f4e99e296e26768d44341484800813e98b58ca` |

## 精确 SHA CI Artifact 证据

此前精确 SHA `d54ceb1338255bb42e70bac6f3ec087a02e33ca9`：Push 2/2 SUCCESS、PR 21/22 SUCCESS，FRS `49718028975` SUCCESS；唯一失败为 Node Agent Executor 的 `test_formal_training_runners_through_dual_slot_loop`（Windows SQLite busy 与测试 20s 截止），代码未改、单用例本地复验通过，历史失败保留；详见主台账。

更早由 GPT 核验的 `4826711a4ecbc8e6f2838dd4de935a44ade7a953`：Push 1/1、PR 22/22，合计 **23/23 SUCCESS**；FRS Run `49618509726` 六个 Job 全部 SUCCESS，浏览器 465 passed（shard 1/2/3 = 159/158/148）、frontend 193 passed、P1Z SUCCESS。对应 Artifact：

- 用户/GPT 核验的 `4826711a4` Artifacts：Vue 页面证据 `16918069495`、shard-1 `16918383724`、shard-2 `16917174515`、shard-3 `16919545335`、P1Z `16916549963`、Vue 性能 `16916233885`、字体 `16917426545`。

此前 `c73fd546e5fc38c3713303cba3b658acb8db8528` 的 FRS Run `49591031145` 也全部 SUCCESS，其 Artifact 作为历史证据保留：

- `vue-catalog-preview-c73fd546e5fc38c3713303cba3b658acb8db8528`：ID `16906082034`
- `ai-annotation-ui-c73fd546e5fc38c3713303cba3b658acb8db8528-shard-1`：ID `16906296694`
- `ai-annotation-ui-c73fd546e5fc38c3713303cba3b658acb8db8528-shard-2`：ID `16907565616`（GPT 已下载并目视 125%/150% 真实缩放与训练创建截图）
- `ai-annotation-ui-c73fd546e5fc38c3713303cba3b658acb8db8528-shard-3`：ID `16904254253`
- `p1z-workbench-c73fd546e5fc38c3713303cba3b658acb8db8528`：ID `16905728702`
- `vue-app-perf-c73fd546e5fc38c3713303cba3b658acb8db8528`：ID `16905019287`
- `browser-fonts-c73fd546e5fc38c3713303cba3b658acb8db8528`：ID `16902604802`

本轮统一 Vue 入口/返回截图源码提交 `87d861c5b132584a2ed2f85722493a6d094b4264` 与随后台账提交的 FRS 由本次最终推送触发；其 Artifact 名称按最终推送 SHA 生成（`vue-catalog-preview-<final-sha>`、`ai-annotation-ui-<final-sha>-shard-1/2/3`、`p1z-workbench-<final-sha>`），精确编号在最终交付回执中按新 Run 记录，不把旧 SHA 的 Artifact 冒充新 SHA。训练报告成功截图是明确标记的隔离合成夹具，非真实训练指标；真实 hosted 训练证据仍在精确 SHA 的 shard Artifact 中。

`tests/browser/pc-layout-matrix.spec.mjs` 的高缩放截图文件名仍为 `pc-zoom-<route>-1280x720-zoom-<125|150>.png`；前轮创建弹窗截图为 `pc-create-dialog-1280x720-zoom-<125|150>.png`、`pc-create-dialog-actions-1280x720-zoom-<125|150>.png` 与 `pc-create-dialog-step3-1280x720-zoom-150.png`；本轮新增合法配置代表性场景 `pc-create-dialog-valid-1280x720-zoom-150.png`、`pc-create-dialog-valid-actions-1280x720-zoom-150.png` 与 `pc-create-dialog-valid-confirm-1280x720-zoom-150.png`，现有 `pc-create-dialog-*.png` glob 已覆盖，未另建工作流或 Artifact 机制。本轮统一 Vue 入口/返回的六张新截图由现有 Chromium/隔离测试输出产生，复用现有 Artifact 与仓库清单，不新建截图系统。

## 尚未截图 / 仍需人工目视

- 母模型扫描与安装弹窗、训练详情完整弹窗、ZIP 确认、人工标注/AI 审核复杂弹窗的本轮新增精修未全部重新截图；沿用精确历史 Artifact 或由最新 FRS Run 补齐。
- 仓库截图共 34 张；本轮新增 11 张素材库、统一返回、Embedded 与训练任务整改截图，未重复上传旧 23 张未修改内容；清单逐图记录源码 SHA、视口、缩放与合成夹具类型。新截图待 GPT 独立目视复核；本模型会话无图像输入能力，只核对尺寸、非空、来源和界面断言，视觉最终判断保持 `VISUAL_NOT_VERIFIED`。
