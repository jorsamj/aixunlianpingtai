# Vue Final 代表性 UI 截图清单

更新日期：2026-12-17（Asia/Shanghai）；2026-12-16 原清单保留历史，最新补充见文末。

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
- 仓库截图共 34 张；本轮新增 11 张素材库、统一返回、Embedded 与训练任务整改截图，未重复上传旧 23 张未修改内容；清单逐图记录源码 SHA、视口、缩放与合成夹具类型。新截图待 GPT 独立目视复核；本模型会话无图像输入能力，只核对尺寸、非空、来源和界面断言，视觉最终判断保持 `VISUAL_NOT_VERIFIED`。（以上为 2026-12-16 时点；2026-12-17 追加后仓库共 98 张，见文末补充。）


## 2026-12-17 · CL-AI-PRODUCT-DESIGN-SYSTEM-FINAL 最终补充（最新）

- **当前目标与基线**：本专项在 `feature/external-algorithm-publishing`、PR #18（Open Draft）、VERSION `42.24.592` 下继续；远端起点仍为 `1a63b921aba5d12cf6e948c951bedf4aaf0cc184`（其 FRS `49781025656` FAILURE 为历史结果，未复用为通过）。本地已完成并提交 `f3a0c20f89371d3627e9a991a6a78abdc51f4ccf`、`a2b8e5aa9cb73b01361f7732ac3bf14cb7349411`，以及设计色、共享控件、截图采集与外部发布/回退测试补修 `0749559337256bbf306e6032eb4967f022e7c00c`、`a717cc0a6eb86b51b0f068306536f5353c6e8234`、`c677064aa4f9815a8e02a8494bc1fd6f397bd584`、`2854bd45664a15299fb7d7d1daf7b053be84068e`、`4446132e7380dbb1aabdadc55ffa6b9a1957e1a2`。本清单中的新增截图对应的页面/采集测试源码提交为 `4446132e7380dbb1aabdadc55ffa6b9a1957e1a2`（截图在证据提交前由同一工作树生成）。本次证据提交只追加截图与文档，不再改页面源码。
- **本轮新增**：64 张真实浏览器截图，目录旧 34 张全部保留，当前共 **98 张**。全部为实际构建后的 SPA / Embedded / Legacy 页面（真实 Chrome，逐图视口见下）；本轮新增图均为 **100% 浏览器默认缩放、`deviceScaleFactor=1`**，未使用 CSS zoom 或伪造缩放；未重新生成此前 125%/150% 浏览器缩放的旧图。全部使用合成 HTTP 夹具或隔离测试服务器，不含真实用户数据、生产数据库、生产素材、真实凭据或生产地址。未在本地执行全量 pytest / 全量 Playwright / 真实 CPU 训练 / 20k-30k 压测；重型回归交 GitHub-hosted。
- **软件状态（如实）**：本轮页面/测试代码 `npm run build --prefix frontend`、受影响的定向前端与浏览器合同已在隔离环境通过；不等于 GitHub-hosted CI 已通过。`SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / CI_PENDING`；`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`；`FIELD_ACCEPTANCE=BLOCKED / 独立授权`。本模型无图像输入能力，只验证 PNG 非空/尺寸、来源、DOM/业务状态与测试断言；最终视觉判断待 GPT 独立目视。
- **Workflow / Artifact / GitHub**：
  - 仓库分支：<https://github.com/jorsamj/aixunlianpingtai/tree/feature/external-algorithm-publishing>；PR #18：<https://github.com/jorsamj/aixunlianpingtai/pull/18>。
  - 现有工作流 `.github/workflows/frontend-runtime-stabilization.yml`（Frontend Runtime Stabilization）：<https://github.com/jorsamj/aixunlianpingtai/blob/4446132e7380dbb1aabdadc55ffa6b9a1957e1a2/.github/workflows/frontend-runtime-stabilization.yml>。本轮算法库/素材库真实浏览器证据由该工作流既有的 `vue-algorithm-library-visual.spec.mjs`、`vue-material-filter-visual.spec.mjs` 采集，现有 Artifact 名称沿用 `p1z-workbench-<sha>`（工作流中该 job 同时运行这些视觉用例）；前端定向测试截图/Artifact 沿用 `vue-catalog-preview-<sha>`；现有浏览器分片 Artifact 沿用 `ai-annotation-ui-<sha>-shard-*`。未新建第二套 Workflow、Artifact 或截图系统。
  - 本清单截图由本地隔离 Playwright 以同一精确工作树生成；新源码/测试提交的 CI 与精确 Artifact 编号在推送后查询一次并写入最终交付回执。**目前尚未取得 `4446132e7` 的 CI/Artifact 结果，不能声称其已通过或把这些图冒充为该 Run 的 Artifact。**
- **截图采集入口**（均为既有测试/浏览器配置，未新增截图框架）：`tests/browser/vue-algorithm-library-visual.spec.mjs`、`tests/browser/vue-material-filter-visual.spec.mjs`、`frontend/tests/catalog-preview.spec.ts`（`MC_UX_CONTROLS_EVIDENCE`）、`frontend/tests/native-ai-create.spec.ts`、`frontend/tests/native-ai-review.spec.mjs`、`frontend/tests/native-ai-task-actions.spec.ts`、`frontend/tests/native-cleaning.spec.mjs`、`frontend/tests/ai-tasks.spec.ts`、`frontend/tests/native-ai-task-export.spec.ts`、`frontend/tests/native-training-report.spec.ts`、`frontend/tests/training-presets-config.spec.ts`、`frontend/tests/native-conversion-history.spec.ts`（`MC_UI3E_EVIDENCE`）、`frontend/tests/native-model-delivery.spec.ts`、`frontend/tests/native-model-delivery-rollback.spec.ts`、`frontend/tests/native-external-publish.spec.ts`、`frontend/tests/storage-import.spec.ts`、`tests/browser/storage-source.spec.mjs`、`tests/browser/external-algorithm-publish.spec.mjs`。

### A. 算法库主视图与嵌套弹窗（12 张）

- 宿主与入口：独立 SPA，`/app/#/projects/{id}/algorithms`；弹窗态通过 `algorithm` / `version` / `report_version` / `conversions` / `conversion_job` 等既有 query 层打开，保持算法库卡片背景。采集测试为 `tests/browser/vue-algorithm-library-visual.spec.mjs`（前 10 张）与 `frontend/tests/native-conversion-history.spec.ts`（后 2 张）。前 10 张使用隔离测试服务器与真实隔离项目/3 个算法数据；后 2 张使用前端 HTTP 夹具（转换历史/详情）。源码/测试提交与缩放同上。

| 文件 | 视口 | 业务状态 |
|---|---|---|
| `final-algorithm-library-1366x768.png` | 1366×768 | 算法库总览；3 个非空算法卡片、筛选与状态 |
| `final-algorithm-library-1440x900.png` | 1440×900 | 算法库总览；标准桌面视口 |
| `final-algorithm-library-1920x1080.png` | 1920×1080 | 算法库总览；大屏视口 |
| `final-algorithm-library-hover-1440x900.png` | 1440×900 | 算法卡片悬停反馈 |
| `final-algorithm-library-more-menu-1440x900.png` | 1440×900 | 卡片“更多操作”菜单展开（算法报告/基本编辑/删除算法） |
| `final-algorithm-library-combined-filters-1440x900.png` | 1440×900 | 算法类型、行业与搜索组合筛选后仅保留目标算法 |
| `final-algorithm-library-create-1440x900.png` | 1440×900 | 新建本地算法弹窗 |
| `final-algorithm-library-details-1440x900.png` | 1440×900 | 算法详情与版本弹窗（算法库背景保留） |
| `final-algorithm-library-report-1440x900.png` | 1440×900 | 算法报告弹窗 |
| `final-algorithm-library-empty-1440x900.png` | 1440×900 | 搜索未登记算法后的空态 |
| `final-algorithm-library-conversion-history-1440x900.png` | 1440×900 | 算法库背景上的“转换记录”弹窗 |
| `final-algorithm-library-conversion-detail-1440x900.png` | 1440×900 | 从转换记录嵌套打开的“转换任务详情”弹窗 |

### B. 素材库、素材详情与上传（15 张）

- 主素材库（前 12 张）宿主为独立 SPA，默认入口 `/app/#/projects/{id}/materials`；隔离测试服务器提供 12 张合成 BMP 素材；采集测试 `tests/browser/vue-material-filter-visual.spec.mjs`。上传直达页（1 张）入口 `/materials/upload?back=…&returnTo=…`；Embedded 2 张入口 `/?vue_material_library=1 → 素材库正式浏览`。源码/测试提交与 100% 缩放同上。

| 文件 | 视口 | 业务状态 |
|---|---|---|
| `final-material-library-grid-1440x900.png` | 1440×900 | 12 张合成素材，标准 5 列网格，顶部仅“上传素材/更多操作”，状态 Tab 保留 |
| `final-material-library-grid-1280x720.png` | 1280×720 | 标准网格 4 列，无横向溢出 |
| `final-material-density-large-1440x900.png` | 1440×900 | 大图密度模式；普通浏览不常驻复选框 |
| `final-material-density-compact-1440x900.png` | 1440×900 | 紧凑密度模式 |
| `final-material-card-hover-1440x900.png` | 1440×900 | 卡片悬停，选择复选框按设计显示 |
| `final-material-library-list-1440x900.png` | 1440×900 | 列表模式；文件名、标注状态、标签/框数、来源、创建时间与操作 |
| `final-material-library-filter-1440x900.png` | 1440×900 | 筛选弹层：标签多选、导入批次、质量、数据集、日期、应用/取消/重置 |
| `final-material-filter-chips-1440x900.png` | 1440×900 | 多个已应用服务端筛选条件以 chips 显示 |
| `final-material-filter-chip-removed-1440x900.png` | 1440×900 | 键盘移除一个已应用条件，其余条件保留 |
| `final-material-library-selection-1440x900.png` | 1440×900 | 已选 2 张；底部批量栏显示跨页选择、排除与清除 |
| `final-material-library-detail-1440x900.png` | 1440×900 | 图片优先的素材详情弹窗：原图查看、缩放/平移、标注框与右侧信息栏 |
| `final-material-library-upload-dialog-1440x900.png` | 1440×900 | 紧凑上传业务弹窗：保存位置与“图片上传/ZIP 导入”页签 |
| `final-material-upload-return-1440x900.png` | 1440×900 | 上传直达页；单一主返回“返回素材库”，旧版兼容返回收进“更多兼容入口”（展开状态已断言） |
| `final-material-embedded-1440x900.png` | 1440×900 | Embedded 素材库复用同一只读图库与展示规范 |
| `final-material-embedded-more-1440x900.png` | 1440×900 | Embedded 素材库“更多操作”展开：数据集、负样本池、标签、旧版兼容治理 |

### C. 共享控件与 Teleport 浮层（4 张）

- 宿主为 Embedded Catalog Preview，入口 `/preview-fixture?vue_catalog_preview=1&ux_controls_preview=1`；前端 HTTP 合成夹具；采集测试 `frontend/tests/catalog-preview.spec.ts`（`MC_UX_CONTROLS_EVIDENCE`）。源码/测试提交与 100% 缩放同上。

| 文件 | 视口 | 业务状态 |
|---|---|---|
| `final-control-gallery-multiselect-1440x900.png` | 1440×900 | 共享控件展示页；数据范围多选列表展开（含可选/禁用项） |
| `final-shared-date-panel-1440x900.png` | 1440×900 | 共享日期选择面板展开，Teleport 主题与宽度约束 |
| `final-shared-dialog-1440x900.png` | 1440×900 | 共享示例对话框；外挂 Teleport，主色 `#315be8`，焦点返回验证 |
| `final-shared-drawer-1440x900.png` | 1440×900 | 共享示例抽屉；Teleport 主题与关闭后焦点返回验证 |

### D. AI 标注任务、创建、审核与自动清洗（7 张）

- 全部为隔离 HTTP 夹具（任务/素材/候选/模型配置/标注标签/清洗范围），真实 Chrome；源码/测试提交与 100% 缩放同上。

| 文件 | 宿主与入口 | 视口 | 采集测试 | 业务状态 |
|---|---|---|---|---|
| `final-ai-tasks-1280x720.png` | Embedded 内嵌 Vue；`/ai-fixture?vue_ai_tasks=1` | 1280×720 | `frontend/tests/ai-tasks.spec.ts` | 自动标注及清洗目录；统一 Tab、失败状态危险色、目录未暴露数值使失败/总数未知 |
| `final-ai-create-modal-1440x900.png` | 独立 SPA；`/app/#/projects/p/ai/tasks?create=1…` | 1440×900 | `frontend/tests/native-ai-create.spec.ts` | AI 标注任务创建弹窗；冻结大范围选择、审核标签选项与模型配置 |
| `final-ai-review-workbench-1440x900.png` | 独立 SPA；`/app/#/projects/review-project/ai/tasks/review-a/review` | 1440×900 | `frontend/tests/native-ai-review.spec.mjs` | AI 审核三栏工作台；密集候选与筛选、图片候选、批量动作 |
| `final-ai-review-workspace-1920.png` | 独立 SPA；同一审核工作台 | 1920×1080 | `frontend/tests/native-ai-review.spec.mjs` | 1920 宽视口布局 |
| `final-ai-task-detail-1440x900.png` | 独立 SPA；`/app/#/projects/p/ai/tasks` 任务详情 | 1440×900 | `frontend/tests/native-ai-task-actions.spec.ts` | AI 任务详情弹窗；真实进度、状态与操作 |
| `final-ai-task-export-1440x900.png` | 独立 SPA；AI 任务详情失败记录 | 1440×900 | `frontend/tests/native-ai-task-export.spec.ts` | 失败分页导出/诊断证据 |
| `final-ai-cleaning-1440x900.png` | 独立 SPA；`/app/#/projects/{id}/ai/cleaning` | 1440×900 | `frontend/tests/native-cleaning.spec.mjs` | 自动清洗任务创建范围确认与预检 |

### E. 训练报告与训练策略（11 张）

- 训练报告前 10 张：独立 SPA，`/training/tasks?query=needle&status=FAILED|SUCCEEDED → 训练报告` 及既有版本报告入口；采集测试 `frontend/tests/native-training-report.spec.ts`；前端 HTTP 夹具，全部为**合成指标/合成任务，非真实训练结果**。训练策略 1 张：独立 SPA，`/app/#/projects/p/training-presets`；采集测试 `frontend/tests/training-presets-config.spec.ts`；前端 HTTP 策略夹具。源码/测试提交与 100% 缩放同上。

| 文件 | 视口 | 业务状态 |
|---|---|---|
| `final-training-report-overview-1440x900.png` | 1440×900 | 训练概况首屏：报告状态/实际训练结果与来源可见，四项核心指标按来源切换，完整技术证据默认折叠 |
| `final-training-report-success-summary-1440x900.png` | 1440×900 | 成功训练夹具：归档 best.pt（Epoch 3）、最终 Epoch（Epoch 6）与独立 Test 分离展示 |
| `final-training-report-receipt-1440x900.png` | 1440×900 | 归档模型绑定证据展开；best.pt 与 last.pt 身份/保存轮次/阶段独立 |
| `final-training-report-history-1280x720.png` | 1280×720 | 训练过程 Tab：Val 指标趋势图与 Epoch 行（缺失显示未提供） |
| `final-training-report-evaluation-1280x720.png` | 1280×720 | 独立评测 Tab：冻结范围与评测协议可展开，评测完成状态 |
| `final-training-report-samples-1280x720.png` | 1280×720 | 样本诊断 Tab：评测图片数、已记录误差样本等真实计数 |
| `final-training-report-trace-1280x720.png` | 1280×720 | 训练溯源 Tab：身份、来源、基础版本与冻结证据 |
| `final-training-report-success-trace-1280x720.png` | 1280×720 | 成功夹具训练溯源；长 SHA 省略且可复制、无对象占位符 |
| `final-training-report-hard-sample-1440x900.png` | 1440×900 | 困难样本与继续训练 Tab：部分采纳回执与继续训练入口 |
| `final-training-report-hard-sample-review-1440x900.png` | 1440×900 | 困难样本已审核候选核对与采纳前状态 |
| `final-training-presets-1440x900.png` | 视口 1440×900 / 整页 1440×1038 | 训练策略页：首次/迭代训练切换，表单分组、高级参数与保存状态 |

### F. 转换配置、转换记录与转换详情（6 张）

- 独立 SPA，真实 Chrome，前端 HTTP 夹具；采集测试 `frontend/tests/native-conversion-history.spec.ts`（转换配置 5 张可使用 `MC_UI3E_EVIDENCE` 三视口，但本清单只取 1440×900）；源码/测试提交与 100% 缩放同上。

| 文件 | 视口 | 入口与业务状态 |
|---|---|---|
| `final-conversion-create-source-1440x900.png` | 1440×900 | 算法库背景上的“创建模型转换”弹窗；源模型下拉展开，仅可选有效版本 |
| `final-conversion-create-resource-1440x900.png` | 1440×900 | 目标芯片/转换资源配置下拉展开；不可用环境显示禁用原因 |
| `final-conversion-create-rknn-1440x900.png` | 1440×900 | RKNN/RK3588/工具链参数已解析，配置检查面板通过 |
| `final-conversion-create-onnx-1440x900.png` | 1440×900 | 切换 ONNX CPU 导出后不保留 RKNN 相关参数，解析到 ONNX 资源 |
| `final-conversion-create-receipt-unknown-1440x900.png` | 1440×900 | 转换创建回执丢失场景：保留原请求并显示“待核验”，不自动重复提交 |
| `final-conversion-detail-1280x720.png` | 视口 1280×720 / 整页 1280×1694 | 转换任务详情页（直接 SPA 入口）；源模型身份、产物与技术证据 |

### G. 模型交付与外部发布（4 张）

- 独立 SPA 或 Legacy 兼容入口，真实 Chrome；源码/测试提交与 100% 缩放同上。

| 文件 | 视口 | 宿主与路由 | 采集测试 | 业务状态 |
|---|---|---|---|---|
| `final-model-delivery-1280x720.png` | 1280×720 | 独立 SPA；`/app/#/projects/p/algorithms/a/versions/v/delivery` | `frontend/tests/native-model-delivery.spec.ts` | 模型交付页；当前阶段、阻断项、发布预检、产物表与确认入口 |
| `final-model-delivery-rollback-1440x900.png` | 1440×900 | 独立 SPA；算法库 `?algorithm=a&delivery_version=v` 弹窗 | `frontend/tests/native-model-delivery-rollback.spec.ts` | 模型交付弹窗；“更多交付操作”展开，合法当前版本显示“核对远端状态”和“回退上一版本” |
| `final-external-publish-confirm-1440x900.png` | 1440×900 | Legacy 宿主；`/` → 新畅联外部发布确认弹窗 | `tests/browser/external-algorithm-publish.spec.mjs`（隔离测试服务器 + 真实隔离项目/算法/版本） | 外部发布确认；保留核心身份、可选元数据与显式确认，未自动发布 |
| `final-external-publish-remote-check-1440x900.png` | 1440×900 | 独立 SPA；`/app/#/projects/p/external-publish?algorithm=a&version=v` | `frontend/tests/native-external-publish.spec.ts`（前端 HTTP 夹具） | 点击“核对远端状态”后显示远端对账完成；无任何 `/publish` 本地提交，原发布记录仍为权威 |

### H. 存储管理、导入与重扫（5 张）

- 前 4 张：独立 SPA，前端 HTTP 夹具；采集测试 `frontend/tests/storage-import.spec.ts`，路由为 `/app/#/projects/p/storage`（分区/导入弹窗）；第 5 张：独立 SPA，隔离测试服务器 + S3/重扫 HTTP 夹具（YOLO），采集测试 `tests/browser/storage-source.spec.mjs`。源码/测试提交与 100% 缩放同上。

| 文件 | 视口 | 业务状态 |
|---|---|---|
| `final-storage-management-1440x900.png` | 1440×900 | 存储管理连接分区；存储来源状态与服务端数据 |
| `final-storage-archive-1440x900.png` | 1440×900 | 产物归档分区 |
| `final-storage-lifecycle-1440x900.png` | 1440×900 | 容量与生命周期分区 |
| `final-storage-import-dialog-1440x900.png` | 1440×900 | 从存储导入素材向导；来源选择、扫描与待确认状态 |
| `final-storage-rescan-yolo-1440x900.png` | 1440×900 | 存储重扫弹窗；YOLO 类别映射、标注策略、质量报告确认与冲突策略可见；确认前状态 |

### 旧清单约定

- 以上 64 张为 2026-12-17 新增；本文件上方 2026-12-16 的 34 张及历史 SHA 未删除、未覆盖。当前仓库 PNG 共 98 张。
- 本模型无图像输入能力，不能对截图做真实目视验收；新增图仅核对了文件非空、PNG 尺寸（逐图视口与两张整页图的整页高度已在行内区分）、采集测试非空状态与服务端/前端数据来源，不把“测试通过或截图存在”写成 `VISUAL_PASS`。视觉验收保持 `VISUAL_NOT_VERIFIED`。
- 相同截图采集测试与 CI 工作流在最终推送后按其精确 SHA 的 GitHub Actions Run/Artifact 核对；此前 `1a63b921a` 的 FRS `49781025656` FAILURE 与更早的旧 SHA 绿灯均不作为本轮通过证据。

## 2026-12-17 · GPT 视觉验收退回后的定点收口补充（27 张新图，旧 98 张全部保留；4 张主图在 FRS Freeze 刷新）

- **本轮页面源码提交**：`5c28119f8803c391a4d6388f8ebbcc373fe60e8b`；**证据/回归测试提交**：`4345caa592021305e6c4d026a37abb5fb3fdb8ff`（新增多版本算法夹具与多处截图断言）；**素材分页器遮挡断言**：`762bf4e4a800837d95eaf98981e08ac3296e7391`。新图在上表 UI 源码、最终构建和上述截图测试上生成；旧 98 张 PNG 未删除、未覆盖，目录中现共 125 张 PNG。
- **本轮新增 27 张**：独立 SPA / Embedded / 真实 Chrome；全部使用隔离 HTTP 夹具或隔离测试服务器，素材、候选、任务、标签、版本与报告均为合成数据；无真实用户数据、生产素材、生产数据库、真实凭据、生产模型或对外发布。截图前等待了素材缩略图/原图、Uppy Dashboard/文件选择入口、训练报告对话框与 AI 预览的实际加载条件，未用固定 sleep 冒充加载完成。
- **2026-12-17 FRS Freeze 刷新**：页面/测试修复提交 `9810ba5173be83e1ec73c5d3c9dbdddf9c3e0d67`。下表 4 张主图（素材库网格、素材详情、训练报告默认概况与 Tabs、转换详情直接 SPA）在该提交后重新采集并原地更新；其余 23 张仍来自 `5c28119f...`，目录中 PNG 仍为 125 张，旧 98 张继续原样保留。
- **当前证据说明**：本轮以下新图为受修改页面的当前视觉依据；目录中旧 98 张仍保留为上轮历史记录。凡与本轮新图同功能的上一版素材库/上传/详情/转换详情/模型交付弹窗/外部发布/AI 任务目录/AI 创建/AI 审核/训练报告概况/存储重扫/控制画廊旧图，不再作为本轮整改后的视觉通过依据；`VISUAL_PASS` 仍保持未验证，需由有图像判断能力的验收方复核。
- **保留的旧视觉依据**：上轮未改的共享选择/日期/对话框/抽屉 4 张仍作为控制画廊原有浮层依据；本轮新增按钮状态与危险菜单两张。
- 由于本会话无图像输入能力，以下只核对真实采集测试、DOM 断言、PNG 尺寸与非空及来源边界，不宣称视觉通过。

| 文件 | 场景 | 入口 / 宿主 | 视口 / 缩放 | 采集测试 | 核验要点 | 合成夹具 | 页面源码 |
|---|---|---|---|---|---|---|---|
| `final-ai-tasks-spa-directory-1440x900.png` | AI 任务目录（正常任务、运行中、待审核、失败） | 独立 SPA `/app/#/projects/p/ai/tasks` | 1440×900 / 100% | `frontend/tests/native-ai-task-actions.spec.ts` | 代表性 SPA 目录；无“返回AI标注任务”自返按钮；查询为次级按钮；两项业务 Tab 下划线统一且选中项为实线边框 | HTTP 夹具（v60 列表） | `5c28119f...` |
| `final-ai-create-workbench-1440x900.png` | AI 标注创建步骤 2 | 独立 SPA 创建弹窗 | 1440×900 / 100% | `frontend/tests/native-ai-create.spec.ts` | 紧凑三步导航；左侧模型/标签/阈值/提示词配置；右侧真实参考图、单图试跑结果与紧凑范围摘要；上一步/下一步/取消底栏 | HTTP 夹具（SVG 合成图、模型配置与预览） | `5c28119f...` |
| `final-ai-review-three-column-1440x900.png` | AI 审核工作台三栏（密集候选） | 独立 SPA `/app/#/projects/review-project/ai/tasks/review-a/review` | 1440×900 / 100% | `frontend/tests/native-ai-review.spec.mjs` | 左 220–260px 候选队列独立滚动、中画布与上一张/下一张、右 280–340px 检查栏；24 张候选保持分页读取；右栏仍无 img 误加载 | HTTP 夹具（24 张合成候选） | `5c28119f...` |
| `final-ai-review-three-column-1920x1080.png` | AI 审核工作台三栏（大屏） | 同上 | 1920×1080 / 100% | `frontend/tests/native-ai-review.spec.mjs` | 1920 视口保留三栏列数与列宽约束；候选队列可滚动 | 同上 | `5c28119f...` |
| `final-conversion-detail-tabs-1280x720.png` | 转换任务详情（直接 SPA） | 独立 SPA `/app/#/projects/p/conversions/job-1` | 视口 1280×720 / 整页 1280×856 | `frontend/tests/native-conversion-history.spec.ts` | 默认“转换结果”Tab、质量准入摘要新增明确的“正式交付准入”状态；转换完成/数值/硬件状态并列但不替代交付准入；产物与技术折叠；不把质量呈现冒充通过 | 隔离 HTTP 夹具 | `9810ba51...` |
| `final-algorithm-library-conversion-detail-tabs-1440x900.png` | 算法库嵌套转换任务详情 | 独立 SPA 转换记录弹窗 | 1440×900 / 100% | `frontend/tests/native-conversion-history.spec.ts` | 算法库背景保留；弹窗内默认结果 Tab，执行日志中的源模型身份与技术证据可查 | 隔离 HTTP 夹具 | `5c28119f...` |
| `final-model-delivery-dialog-footer-1440x900.png` | 模型交付弹窗（唯一业务 Footer） | 独立 SPA 算法库 `?algorithm=a&delivery_version=v` | 1440×900 / 100% | `frontend/tests/native-model-delivery-rollback.spec.ts` | 页头仅对象身份；状态只在一处；阻断摘要、产物表与技术折叠；Footer 仅一组更多/刷新/关闭/确认同步；无外层重复关闭 | 隔离 HTTP 夹具 | `5c28119f...` |
| `final-model-delivery-rollback-local-1440x900.png` | 模型交付更多操作（回退语义） | 同上 | 1440×900 / 100% | `frontend/tests/native-model-delivery-rollback.spec.ts` | “更多交付操作”展开；合法本地算法显示“回退本地版本”与“核对远端状态”；弹窗内无本地版本回退假装远端交付版本回退 | 隔离 HTTP 夹具 | `5c28119f...` |
| `final-external-publish-dialog-1440x900.png` | 外部发布业务弹窗（算法库入口） | 独立 SPA 算法库版本操作 → 外部发布 | 1440×900 / 100% | `frontend/tests/native-external-publish.spec.ts` | 背景页面不替换；本地/远端状态、实际差异、下一步优先；技术详情折叠；无 `/publish` 提交 | 隔离 HTTP 夹具 | `5c28119f...` |
| `final-external-publish-direct-updated-1440x900.png` | 外部发布直达 URL 只读核对 | 独立 SPA `/app/#/projects/p/external-publish?algorithm=a&version=v` | 1440×900 / 100% | `frontend/tests/native-external-publish.spec.ts` | 直达入口保留合法可用；点击核对远端状态后显示原对账提示；无本地发布写入 | 隔离 HTTP 夹具 | `5c28119f...` |
| `final-algorithm-detail-versions-1440x900.png` | 算法详情多版本 | 独立 SPA `/app/#/projects/p/algorithms?algorithm=a` | 1440×900 / 100% | `frontend/tests/native-external-publish.spec.ts` | 算法详情显示版本 V1/V2 两行与版本操作；外部提供方 CHANG_LIAN 的“外部发布”入口可用于当前弹窗证据 | 隔离 HTTP 夹具（两版本） | `5c28119f...` |
| `final-training-report-tabs-1440x900.png` | 训练报告默认概况与 Tabs | 独立 SPA 训练报告弹窗 | 1440×900 / 100% | `frontend/tests/native-training-report.spec.ts` | 报告 Tabs 位于 Dialog Header 下方且在视口内（几何断言）；Dialog 仅保留标准关闭入口，报告内部重复“关闭报告”在 dialog-host 模式下隐藏；训练状态/结果/来源、四项指标、来源切换、趋势与精简产物保持；完整技术证据默认折叠 | 隔离 HTTP 夹具（合成指标与任务） | `9810ba51...` |
| `final-storage-rescan-config-difference-1440x900.png` | 存储重扫四区域（配置与差异） | 独立 SPA 存储管理 → 重新扫描 / 恢复 | 1440×900 / 100% | `frontend/tests/storage-import.spec.ts` | “扫描配置 / 差异确认 / 类别映射 / 应用结果”四区域；配置、差异事实与同步策略分区可读 | 隔离 HTTP 夹具（AWAITING_CONFIRMATION 任务） | `5c28119f...` |
| `final-storage-rescan-policies-1440x900.png` | 存储重扫危险策略默认状态 | 同上，滚动到外部标注策略 | 1440×900 / 100% | `frontend/tests/storage-import.spec.ts` | “清空平台标注”和“覆盖人工修改”默认未勾选，质量报告确认未勾选；未确认前“确认应用”禁用，无 `/confirm` 写请求 | 隔离 HTTP 夹具 | `5c28119f...` |
| `final-storage-rescan-mapping-application-1440x900.png` | 存储重扫类别映射与应用区 | 同上，滚动到类别映射 | 1440×900 / 100% | `frontend/tests/storage-import.spec.ts` | fire 自动映射、smoke 未映射的明确阻断；映射有效性驱动确认门槛；应用区保留轮次结果和原后端状态机 | 隔离 HTTP 夹具（2 个外部类别） | `5c28119f...` |
| `final-ai-cleaning-fieldsets-1440x900.png` | 自动清洗范围与规则表单 | 独立 SPA `/app/#/projects/p/ai/cleaning` | 1440×900 / 100% | `frontend/tests/native-cleaning.spec.mjs` | fieldset/legend、radio/checkbox、原生控件与按钮/边框/文字统一到工作区令牌；清洗流程与图片删除单独确认未改 | HTTP 夹具 | `5c28119f...` |
| `final-control-button-states-1440x900.png` | 共享按钮状态矩阵 | Embedded Catalog Preview `/preview-fixture?vue_catalog_preview=1&ux_controls_preview=1` | 1440×900 / 100% | `frontend/tests/catalog-preview.spec.ts`（`MC_UX_CONTROLS_EVIDENCE`） | Primary/Secondary/Soft/Ghost/Danger/Icon/Disabled/Loading/Focus 与普通 Dropdown/危险菜单入口；真实键盘焦点框；共享 Teleport 主题 | 隔离 HTTP 夹具 | `5c28119f...` |
| `final-control-danger-menu-1440x900.png` | 共享危险菜单项 | 同上，危险菜单展开 | 1440×900 / 100% | `frontend/tests/catalog-preview.spec.ts`（`MC_UX_CONTROLS_EVIDENCE`） | 真实 OverflowActionMenu 展开，危险菜单项使用 `workspace-menu-danger`；普通按钮与禁用/加载/焦点状态同时可见 | 隔离 HTTP 夹具 | `5c28119f...` |
| `final-material-library-grid-loaded-1440x900.png` | 素材库网格 | 独立 SPA `/app/#/projects/{id}/materials` | 1440×900 / 100% | `tests/browser/vue-material-filter-visual.spec.mjs` | 12 张合成 BMP；顶部重复标题移除，状态 Tabs 与上传/更多同排；截图前等待可视区全部卡片缩略图 `complete && naturalWidth>0`；5 列网格；卡片等高且长状态/框数单行省略，不再导致卡片底部额外换行（卡片高度差 ≤1px 断言） | 隔离测试服务器 + 合成 BMP | `9810ba51...` |
| `final-material-library-selection-pagination-1440x900.png` | 素材选择与底部分页器 | 同上，勾选 2 张 | 1440×900 / 100% | `tests/browser/vue-material-filter-visual.spec.mjs` | 已选 2 张，底部批量栏与分页器共享 sticky dock；分页器在视口内；滚到底部后最后一行素材在 dock 之上且不被遮挡（几何断言） | 隔离测试服务器 + 合成 BMP | `5c28119f...` |
| `final-material-library-detail-loaded-1440x900.png` | 素材详情（原图与真实框） | 同上，打开已标注素材详情 | 1440×900 / 100% | `tests/browser/vue-material-filter-visual.spec.mjs` | 原图 decode 完成（naturalWidth=480）、可见 2 个真实框、标注状态可见；默认仅业务信息，技术字段折叠；仍有使用记录入口；详情“编辑标注”改用既有 `workspace-action-soft` Token，不再残留饱和亮蓝主按钮 | 隔离测试服务器 + 合成 BMP | `9810ba51...` |
| `final-material-library-upload-uppy-1440x900.png` | 上传素材弹窗（图片上传 Tab） | 同上 → 上传素材 | 1440×900 / 100% | `tests/browser/vue-material-filter-visual.spec.mjs` | Tabs 在保存位置之前；Uppy Dashboard 在 `data-uppy-ready=true` 后截图，Browse/选择入口可见，初始无“再选一批”，无 0% 进度块 | 隔离测试服务器 + 存储来源夹具 | `5c28119f...` |
| `final-material-library-upload-zip-tab-1440x900.png` | 上传弹窗 ZIP 导入 Tab | 同上 → ZIP 导入 | 1440×900 / 100% | `tests/browser/vue-material-filter-visual.spec.mjs` | 页内 Tab 不跳转整页；“保存位置：平台本地存储”；真实 ZIP 上传界面加载后“选择文件”可用 | 隔离测试服务器 | `5c28119f...` |
| `final-material-embedded-updated-1440x900.png` | Embedded 素材库（更新后的紧凑布局） | Embedded `/` → `vue_material_library=1` → 素材库预览 | 1440×900 / 100% | `tests/browser/vue-material-filter-visual.spec.mjs` | 内嵌布局与 SPA 共享同一紧凑控件/Tabs；无重复素材库标题；可视缩略图已加载；保留正式上传/更多操作入口 | 隔离测试服务器 + 合成 BMP | `5c28119f...` |
| `final-material-upload-return-uppy-1440x900.png` | 独立上传页与跨宿主返回 | 独立 SPA `/materials/upload?back=…&returnTo=…` | 1440×900 / 100% | `tests/browser/vue-material-filter-visual.spec.mjs` | 单一主返回“返回素材库”，旧版兼容返回收口；Uppy 已加载后截图 | 隔离测试服务器 + 存储来源夹具 | `5c28119f...` |
| `final-zip-mapping-zoom-125-1280x720.png` | ZIP 类别映射分页器（真实 Chrome 125%） | 独立 SPA ZIP 导入确认弹窗 | 1280×720 视口 / **真实 Chrome 125%**（`devicePixelRatio=1.25`） | `tests/browser/native-zip-advanced.spec.mjs`（`--grep "ZIP label pager"`） | 分页器在弹窗 body 底部之上可见，标签映射表前两行不被裁切；非 CSS zoom 冒充 | 真实 Chrome + 隔离测试服务器 + 合成 ZIP | `5c28119f...` |
| `final-zip-mapping-zoom-150-1280x720.png` | ZIP 类别映射分页器（真实 Chrome 150%） | 同上 | 1280×720 视口 / **真实 Chrome 150%**（`devicePixelRatio=1.5`） | 同上 | 150% 真实缩放同样保持分页器在 body 底部之上、表格行可读且不越界 | 同上 | `5c28119f...` |

### 本轮新增的测试边界

- 前端定向测试（真实 Chrome，隔离 HTTP 夹具 / 隔离测试服务器）：`npm run build --prefix frontend`；`frontend` 的 AI 创建、AI 审核、AI 任务、转换详情、外部发布、模型交付回退、训练报告、训练策略、存储重扫、控制画廊、自动清洗、素材库与上传相关测试；以及执行截图采集的 32 个前端用例。
- 根浏览器定向测试：素材库真实隔离服务器/合成 BMP、ZIP 上传真实 Uppy/隔离服务器、ZIP 映射真实 Chrome 125%/150%、AI 审核 API 回环（5 项）与结束整批；上传 `fresh` 按钮可见性断言的两个轻量用例通过；重型 65 张上传、完整真实训练与 1500+ 任务墙本轮不在本机重跑，交 GitHub-hosted CI。
- 源码合同：`node --test tests/frontend/native-ai-task-page-contract.test.mjs tests/frontend/native-app-entry-contract.test.mjs`（8 通过）。
- 本轮未执行真实训练、真实转换/外部发布、真实硬件验证、生产部署或生产数据操作；7 项 P0 CI 失败的本地修复验证不等于远端 hosted CI 绿灯，最终以精确 SHA 的 GitHub Actions 为准。
- **FRS Freeze 复核**：在 `9810ba51...` 上 `npm run build --prefix frontend` 通过；仅运行受影响的轻量定向测试（素材库合同定位器、上传项目切换与完成批次动作、负样本确认后的新批次、训练报告单关闭入口与分层弹窗、转换详情交付准入、素材卡片等高/详情令牌）。1500+ 训练任务墙与真实训练链未在本机重跑，交精确 SHA 的 hosted CI。

## 2026-12-18 · CL-AI-PRODUCT-EXPERIENCE-R2（新增 24 张，原 125 张及旧真实 SHA 保持）

- 本轮产品源码提交：`ae075a508e6f4cb6ecf03f2760f63407db5645b9`。以下 24 张图均由实际构建后的独立 SPA 在隔离测试服务器 / HTTP mock 夹具采集，本提交后仅追加本证据段与截图文件，不改所截页面源码。
- 本轮仓库截图：`ui-evidence/vue-final/` 共 149 张 PNG（原 125 张未改动，新增同名前缀 `experience-r2-` 24 张）。采集脚本：`tests/browser/experience-r2-material.spec.mjs`、`experience-r2-algorithm.spec.mjs`、`experience-r2-ai-create.spec.mjs`、`experience-r2-storage.spec.mjs`、`experience-r2-training-report.spec.mjs`、`experience-r2-real-zoom.spec.mjs`。
- 除最后一张为真实 Chrome 缩放（`chrome.settingsPrivate.setDefaultZoom`，`devicePixelRatio=1.25`，物理视口 1280×720，CSS 视口 1024×576）外，其余为 1440×900、100% 浏览器缩放。图像只验证到 PNG 尺寸、文件字节、真实加载断言、DOM 几何与业务状态；**本模型无图像输入能力，未做肉眼审美判断：`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`**。
- 夹具均不含真实用户数据、生产素材、真实模型或真实训练/转换/外部同步。标注为 mock 的算法版本、转换记录、同步回执、重扫任务及训练报告指标只用于界面验收，不能作为真实业务结果或生产证据。

| 文件 | 页面 | 宿主 | 路由 / 入口 | 视口 / 浏览器缩放 | 业务状态 | 夹具类型 | 生成源码 SHA |
|---|---|---|---|---|---|---|---|
| `experience-r2-algorithm-library-wide-1440x900.png` | 算法库 | 独立 SPA | `/app/#/projects/:id/algorithms` | 1440×900 / 100% | 单列横向大卡片；标题区右侧“同步畅联云”“新增算法” | 隔离 HTTP mock；真实项目壳 | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |
| `experience-r2-algorithm-library-125pct-1280x720.png` | 算法库真实缩放 | 独立 SPA | 同上 | 1280×720 / **真实 Chrome 125%** | 单卡片仍不溢出，页头操作仍在视口内；记录 DPR 1.25、CSS 视口 1024×576 与几何 | 真实 Chrome + 隔离 HTTP mock | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |
| `experience-r2-algorithm-versions-1440x900.png` | 算法详情及版本列表 | 独立 SPA | 算法库卡片 → 模型版本 | 1440×900 / 100% | 非空 V1–V3；每行常驻详情、训练报告、转换、模型交付与更多菜单；当前版本标记清楚 | 隔离 HTTP mock（合成版本） | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |
| `experience-r2-conversion-records-dialog-1440x900.png` | 转换记录弹窗 | 独立 SPA 业务弹窗 | 版本行“转换” | 1440×900 / 100% | 标题“转换记录”、刷新与新建转换右置、合成 BM1688/RKNN 记录 | 隔离 HTTP mock（非真实转换） | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |
| `experience-r2-sync-dialog-1440x900.png` | 同步畅联云弹窗 | 独立 SPA 业务弹窗 | 算法库 → 同步畅联云 | 1440×900 / 100% | 运行中阶段、真实产品读取进度 2 / 5、最小化入口、不将子阶段冒充全流程百分比 | 隔离 HTTP mock（合成运行中回执） | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |
| `experience-r2-sync-minimized-bar-1440x900.png` | 最小化同步任务条 | 独立 SPA | 同步弹窗 → 最小化 | 1440×900 / 100% | 右下角浮动任务条保留原运行状态，可重新展开原弹窗 | 隔离 HTTP mock | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |
| `experience-r2-material-eight-tabs-1440x900.png` | 素材库八状态 Tab | 独立 SPA | `/app/#/projects/:id/materials` | 1440×900 / 100% | 八 Tab 可见：全部、正样本、负样本、待标注、待审核、已标注、未检查、已处理；标题区右侧上传素材/更多 | 独立测试服务器（隔离项目、合成 PNG/标注） | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |
| `experience-r2-material-positive-filter-1440x900.png` | 素材库正样本 | 独立 SPA | 素材状态 Tab → 正样本 | 1440×900 / 100% | 服务端 `sample_kind=positive`；仅真实正式 GT 两图，不包含 unannotated 与 confirmed_empty | 独立测试服务器（真实隔离素材/标注） | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |
| `experience-r2-material-negative-filter-1440x900.png` | 素材库负样本 | 独立 SPA | 素材状态 Tab → 负样本 | 1440×900 / 100% | 服务端 `sample_kind=negative`；仅 confirmed_empty 一图 | 独立测试服务器（真实隔离素材/标注） | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |
| `experience-r2-material-multi-label-filter-1440x900.png` | 多标签筛选 | 独立 SPA | 筛选 → 标签 | 1440×900 / 100% | 选择“零件”“螺栓”两个标签，已选标签可单项取消、清空、应用、取消 | 独立测试服务器 | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |
| `experience-r2-material-detail-annotation-1440x900.png` | 素材详情 → 标注信息 | 独立 SPA XL 弹窗 | 图库卡片 → 预览 | 1440×900 / 100% | 右侧三 Tab；默认标注信息含真实状态、标签、框数、最近标注、对象列表；Soft“标注”与关闭位置正确 | 独立测试服务器（合成标注） | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |
| `experience-r2-material-detail-material-info-1440x900.png` | 素材详情 → 素材信息 | 独立 SPA XL 弹窗 | 素材详情 → 素材信息 | 1440×900 / 100% | 紧凑事实尺寸、来源、存储、文件大小与时间；技术详情仍按需展开 | 独立测试服务器 | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |
| `experience-r2-upload-image-dialog-1440x900.png` | 上传素材弹窗（图片） | 独立 SPA 业务弹窗 | 素材库 → 上传素材 | 1440×900 / 100% | 背景素材库保留；紧凑弹窗，真实 Uppy 已加载（非空），图片/ZIP Tab、保存位置 | 孤立测试服务器 + 真实 Uppy 运行时 | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |
| `experience-r2-upload-zip-tab-1440x900.png` | 上传素材弹窗（ZIP） | 独立 SPA 业务弹窗 | 上传素材 → ZIP 导入 | 1440×900 / 100% | ZIP Tab 与真实 ZIP 导入面板，不替换背景页面 | 孤立测试服务器 | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |
| `experience-r2-ai-create-model-cards-1440x900.png` | AI 创建 → 模型选择卡片 | 独立 SPA | `/app/#/projects/:id/ai/create` → 模型与配置 | 1440×900 / 100% | 真实模型配置卡片，类型、绑定、默认标识；提示词模板联动 | 独立测试服务器（合成项目/材料/模型配置） | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |
| `experience-r2-ai-create-label-cards-1440x900.png` | AI 创建 → 审核标签卡片 | 独立 SPA | AI 创建 → 模型与配置 → 审核标签 | 1440×900 / 100% | 标签多选卡片，已选 2 / 100，真实 code 与中文名；保留模板、阈值和折叠高级参数 | 独立测试服务器 | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |
| `experience-r2-ai-create-config-preview-1440x900.png` | AI 创建配置及试跑入口 | 独立 SPA | AI 创建 → 模型与配置 → 展开提示词 | 1440×900 / 100% | 单图试跑入口、提示词恢复默认、模板绑定与预览配置可见 | 独立测试服务器（不宣称真实推理） | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |
| `experience-r2-training-report-overview-1440x900.png` | 训练报告概况 | 独立 SPA | `/app/#/projects/:id/training/reports/:jobId` | 1440×900 / 100% | 五项 Tab；归档 best.pt、独立 Test、Val 与趋势卡片；初始化回执不再占据概况 Tab | 隔离 HTTP mock（合成指标，非真实训练） | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |
| `experience-r2-training-report-trace-1440x900.png` | 训练报告训练溯源 | 独立 SPA | 训练报告 → 训练溯源 | 1440×900 / 100% | 初始化模型与回执为本 Tab 内入口；版本血缘、冻结基准、主产物 SHA 可查 | 隔离 HTTP mock（合成指标/血缘） | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |
| `experience-r2-storage-management-1440x900.png` | 存储管理 | 独立 SPA | `/app/#/projects/:id/storage` | 1440×900 / 100% | 标题区右侧刷新/新增；表头“存储源名称、类型、容量、状态、操作”；次级按钮与更多菜单 | 隔离 HTTP mock（真实项目壳；容量未提供） | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |
| `experience-r2-storage-rescan-step1-config-1440x900.png` | 存储重扫 → 第 1 步扫描配置 | 独立 SPA 业务弹窗 | 存储管理行 → 更多 → 重新扫描 / 恢复 | 1440×900 / 100% | 四步指示器；仅当前扫描配置主体可见；只读扫描说明与执行资源 | 隔离 HTTP mock（合成预检） | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |
| `experience-r2-storage-rescan-step2-difference-1440x900.png` | 存储重扫 → 第 2 步差异确认 | 独立 SPA 业务弹窗 | 重扫 → 第 2 步 | 1440×900 / 100% | 差异类别与数量以独立摘要块呈现；破坏性覆盖/清空默认未勾选 | 隔离 HTTP mock（合成扫描任务） | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |
| `experience-r2-storage-rescan-step3-mapping-1440x900.png` | 存储重扫 → 第 3 步类别映射 | 独立 SPA 业务弹窗 | 重扫 → 第 3 步 | 1440×900 / 100% | 外部类别 fire/smoke，2 / 2 已映射；底部上一步、确认应用 | 隔离 HTTP mock（合成映射） | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |
| `experience-r2-storage-rescan-step4-result-1440x900.png` | 存储重扫 → 第 4 步应用结果 | 独立 SPA 业务弹窗 | 重扫 → 确认应用 → 第 4 步 | 1440×900 / 100% | 回执展示任务状态、已应用图片/标注项及异常项；返回素材库 | 隔离 HTTP mock（合成完成回执，非真实应用） | `ae075a508e6f4cb6ecf03f2760f63407db5645b9` |

## 2026-12-18 · R2 弹窗与排版补充整改（新增 41 张，原 149 张保留，共 190 张）

- 本轮产品源码/测试提交：`0d31451f306ef30747079890fce59782ca86fbc4`（40 个功能/测试文件），证据与文档在其后的提交中。下表的 `source_commit_sha` 均为 `0d31451f306ef30747079890fce59782ca86fbc4`；截图文件均带 `experience-r2-supplement-` 前缀，保留原 `experience-r2-*` 24 张历史证据不覆盖。
- 采集方式：实际构建 SPA；`tests/browser/experience-r2-*.spec.mjs` 为隔离 HTTP mock/隔离测试服务器，`frontend/tests/native-training-report.spec.ts`、`native-external-publish.spec.ts` 为前端隔离 HTTP 夹具。mock 算法、转换记录、同步回执、重扫任务、训练报告与评测均为合成数据，不代表真实同步/训练/转换/发布/硬件通过。
- 真实缩放：本批 4 张缩放图来自真实 Chrome `chrome.settingsPrivate.setDefaultZoom`：`125pct`（DPR 1.25，物理 1280×720，CSS 1024×576）与 `150pct`（DPR 1.5）；其余为 1440×900/100% 或 1280×720/100%。视觉只核对到非空、尺寸、真实加载、DOM 几何与行为断言；本模型无图像输入，**`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`**。

| 文件（前缀 `experience-r2-supplement-`） | 页面 / 入口 | 视口与事实 |
|---|---|---|
| `experience-r2-ai-create-model-cards-1440x900.png`<br>`experience-r2-ai-create-label-cards-1440x900.png`<br>`experience-r2-ai-create-config-preview-1440x900.png` | 旧 `/ai/create` → Redirect 到 AI 任务背景的共享 `AiCreateDialog`；模型/标签/提示词与试跑 | 1440×900；同一弹窗标题、真实加载、模型卡片、标签卡片、右侧摘要与标签按需列表 |
| `experience-r2-algorithm-library-wide-1440x900.png`<br>`experience-r2-algorithm-versions-1440x900.png`<br>`experience-r2-conversion-records-dialog-1440x900.png`<br>`experience-r2-sync-dialog-1440x900.png`<br>`experience-r2-sync-minimized-bar-1440x900.png` | 算法库 → 版本详情（操作列右对齐）→ 转换记录弹窗/新建转换 → 同步弹窗（仅一个最小化） | 1440×900；版本行右对齐与五常驻入口，转换记录和同步弹窗为业务弹窗 |
| `experience-r2-algorithm-library-125pct-1280x720.png`<br>`experience-r2-algorithm-library-150pct-1280x720.png`<br>`experience-r2-conversion-records-125pct-1280x720.png`<br>`experience-r2-conversion-records-150pct-1280x720.png` | 算法库/真实缩放版本菜单与转换记录 | 真实 Chrome 125%/150%；四个来源下拉宽>120px、来源文案可读，更多菜单/转换记录按钮在视口边界内，新建转换文字高对比 |
| `experience-r2-material-eight-tabs-1440x900.png`<br>`experience-r2-material-positive-filter-1440x900.png`<br>`experience-r2-material-negative-filter-1440x900.png`<br>`experience-r2-material-multi-label-filter-1440x900.png`<br>`experience-r2-material-detail-annotation-1440x900.png`<br>`experience-r2-material-detail-material-info-1440x900.png`<br>`experience-r2-upload-image-dialog-1440x900.png`<br>`experience-r2-upload-zip-tab-1440x900.png` | 素材库八 Tab、正/负样本真实筛选、多标签与详情（素材信息含质量状态/数据集、字节可读）、上传弹窗（浏览文件按钮样式） | 1440×900；旧 `/materials/upload|zip` 仍保留素材库背景 + 上传弹窗；负样本文案“已确认无目标” |
| `experience-r2-storage-management-1440x900.png`<br>`experience-r2-storage-rescan-step1-config-1440x900.png`<br>`experience-r2-storage-rescan-step2-difference-1440x900.png`<br>`experience-r2-storage-rescan-step3-mapping-1440x900.png`<br>`experience-r2-storage-rescan-step4-result-1440x900.png` | 存储管理（列对齐/状态徽标整块/表单分组）及四步单阶段重扫弹窗（危险策略默认 false） | 1440×900；仍为隔离 HTTP mock，不宣称真实存储重扫 |
| `experience-r2-quality-centre-report-dialog-1440x900.png` | 质量中心 → 训练报告与评测弹窗，背景保留质量中心；关闭后回到原质量记录 | 1440×900；支持刷新/返回/焦点回触发按钮；任务与 FP/FN 报告为同一业务弹窗 |
| `experience-r2-training-report-overview-1440x900.png`<br>`experience-r2-training-report-trace-1440x900.png` | 旧 `/training/reports/:jobId` → 训练任务背景的共享报告弹窗；训练溯源“身份与来源”内的初始化回执 | 1440×900；合成训练报告，仅 UI/交互验收 |
| `vue-report-overview-1440x900.png`<br>`vue-report-receipt-1440x900.png`<br>`vue-report-trace-1280x720.png`<br>`vue-report-samples-1280x720.png`<br>`vue-report-history-1280x720.png`<br>`vue-report-evaluation-1280x720.png`<br>`vue-report-success-1440x900.png`<br>`vue-report-trace-success-1280x720.png` | 版本报告/报告 Tab（overview/history/evaluation/samples/trace）与成功样本；旧版本报告 deep link 走算法库背景 | 1440×900 或 1280×720；旧 `/versions/:id/report?tab=evaluation` 映射 report_tab 并保留 back 来源 |
| `vue-report-hard-sample-review-1440x900.png`<br>`vue-report-hard-sample-partial-1440x900.png` | 困难样本与继续训练业务弹窗：“挖掘可补充素材 / 任务历史与核验”双 Tab；部分采纳回执 | 1440×900；原 Test 排除、补数冻结与继续训练语义保留 |
| `external-publish-remote-check-1440x900.png`<br>`external-publish-dialog-1440x900.png`<br>`algorithm-detail-versions-1440x900.png` | 外部发布直接只读核对、算法库背景上的外部发布弹窗与版本详情上下文 | 1440×900；不提交本地发布写操作，保留原发布/外部 Owner |

## 2026-12-18 · R2 独立验收收尾整改（新增 19 张，原 190 张保留，共 209 张）

- 源码提交：C `db8a257e428897f97ae61897d2faa75e78426ad2`，D `e86777f6472be03d86fb17d9f4a00f8cef19e41c`，E `acfd66294478f875c65d00359dd09e170b1fd6ab`（A/B 无新增截图）。证据/文档提交紧随其后；所有截图来自隔离测试服务器或隔离 HTTP 夹具，训练/评测/困难样本为合成数据，不代表真实训练/推理/硬件通过。
- 采集命令：`tests/browser/experience-r2-ai-create.spec.mjs`、`experience-r2-algorithm.spec.mjs`、`experience-r2-real-zoom.spec.mjs`（1440×900；真实 Chrome 125%/150%，`chrome.settingsPrivate.setDefaultZoom`，DPR 1.25/1.5）；`frontend/tests/native-training-report.spec.ts`（1280×720 隔离前端夹具）。本会话没有独立视觉评审输入，只记录非空/尺寸/加载/DOM 几何和业务断言；`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`。

| 文件 | 页面 / 入口 | 视口与采集事实 | 业务状态 / 断言 | `source_commit_sha` |
|---|---|---|---|---|
| `experience-r2-ai-create-step3-1440x900.png` | AI 创建 → 确认页 | 1440×900 / 100% | 旧 `/ai/create` → AI 任务背景共享 `AiCreateDialog`；三步真实业务表单，确认 Footer“确认创建任务 / 上一步 / 取消”可见 | `db8a257e428897f97ae61897d2faa75e78426ad2` |
| `experience-r2-ai-create-step1-125pct-1280x720.png`<br>`experience-r2-ai-create-step2-125pct-1280x720.png`<br>`experience-r2-ai-create-step3-125pct-1280x720.png`<br>`experience-r2-ai-create-step1-150pct-1280x720.png`<br>`experience-r2-ai-create-step2-150pct-1280x720.png`<br>`experience-r2-ai-create-step3-150pct-1280x720.png` | AI 创建三步：素材 → 模型/标签/长配置 → 确认 | 物理 1280×720 真实 Chrome 125%/150%（DPR 1.25/1.5） | 长正文/提示词展开后 Footer 的下一步、上一步、取消在视口内；Tab/Shift+Tab → Enter 步进，确认页可见（隔离模型/图片夹具） | `db8a257e428897f97ae61897d2faa75e78426ad2` |
| `experience-r2-conversion-row-menu-1440x900.png`<br>`experience-r2-conversion-record-menu-125pct-1280x720.png`<br>`experience-r2-conversion-record-menu-150pct-1280x720.png` | 算法库 → 版本 → 转换记录 → 第二条记录行“更多” | 1440×900 / 真实 Chrome 125%、150% | 两条非空记录，滚到记录行；更多菜单（查看详情/任务日志）完整在视口内、按钮在表格内；Esc 后焦点回触发行、详情/关闭返回记录与新建转换仍可达 | `e86777f6472be03d86fb17d9f4a00f8cef19e41c` |
| `experience-r2-e-test-review-initial-1280x720.png`<br>`experience-r2-e-test-review-next-1280x720.png`<br>`experience-r2-e-test-review-cross-page-1280x720.png` | 独立 Test 样本复核 → 上一张/下一张、跨页 | 1280×720 / 100% 隔离前端夹具 | frame.png → ArrowRight frame-b.png → ArrowRight 跨 offset=20 frame-c.png；首尾禁用、筛选 `issue=low_confidence&sort=severity` 保留；脏草稿取消/接受确认和输入焦点保留在测试中 | `acfd66294478f875c65d00359dd09e170b1fd6ab` |
| `experience-r2-e-hard-sample-eligible-initial-1280x720.png`<br>`experience-r2-e-hard-sample-eligible-next-1280x720.png`<br>`experience-r2-e-hard-sample-eligible-cross-page-1280x720.png` | 困难样本 → 挖掘可补充素材连续查看 | 1280×720 / 100% 隔离前端夹具 | 待挖掘素材-a → b → 跨 cursor 页 c；MaterialPreview 图加载、首尾按钮禁用，关闭回当前查看项触发按钮；勾选保留 | `acfd66294478f875c65d00359dd09e170b1fd6ab` |
| `experience-r2-e-hard-sample-reviewed-initial-1280x720.png`<br>`experience-r2-e-hard-sample-reviewed-next-1280x720.png`<br>`experience-r2-e-hard-sample-reviewed-cross-page-1280x720.png` | 困难样本 → 已审核候选连续查看 | 1280×720 / 100% 隔离前端夹具 | 已审核候选-a → train-b → train-c → offset=24 已审核候选-d；跨页后返回 a，选择未变，关闭后回 a 触发按钮；既有采纳链与回执在本测试继续通过 | `acfd66294478f875c65d00359dd09e170b1fd6ab` |

## 2026-12-18 · R2 最后一轮整改（新增 11 张，原 209 张保留，共 220 张）

- 源码提交：P1 `e9120c1544929845760cb595a2372ec40fabcef5`；P2 `46042766e1cee10cb6d77330fbb02bd6efc07bd0`；仅测试补强 `dd4e9188e052e5150685fa3be2e4dd80963ffc89`。证据/文档提交在其后；所有截图为隔离 HTTP 夹具/隔离测试服务器合成数据（不宣称真实推理、训练或硬件）。复核截图为 1280×720 / 100%；AI 正常宽度为 1440×900 / 100%，另两张为真实 Chrome 125%/150%（DPR 1.25/1.5）。
- 本轮只做自动化非空/尺寸/真实加载/DOM 几何与业务断言；本会话无图像输入，未做独立人工目视，**`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`**。

| 文件 | 页面 / 入口 | 视口与采集事实 | 业务状态 / 断言 | `source_commit_sha` |
|---|---|---|---|---|
| `experience-r2-final-review-initial-1280x720.png`<br>`experience-r2-final-review-next-1280x720.png`<br>`experience-r2-final-review-cross-page-1280x720.png` | 独立 Test 样本复核弹窗 → 同页/跨页切换 | 1280×720 / 100% 隔离夹具 | 弹窗内真实加载已校验 frame.png → frame-b.png → 跨 offset=20 frame-c.png（不同合成 SVG 内容）；图片 src 的 evaluation_id/image_id/SHA 与标题/框级诊断同步；上一张/下一张/左右键一致 | `e9120c1544929845760cb595a2372ec40fabcef5` |
| `experience-r2-final-review-read-failure-1280x720.png`<br>`experience-r2-final-review-image-failure-1280x720.png` | 复核读取/图片失败状态 | 1280×720 / 100% | 503 相邻页保留当前 frame-b 与错误“已保留当前样本”，重试可到 frame-c；图片 503 显示冻结图片缺失状态，表单仍在；恢复后继续 | `e9120c1544929845760cb595a2372ec40fabcef5` |
| `experience-r2-final-review-draft-retained-1280x720.png`<br>`experience-r2-final-review-persisted-recheck-1280x720.png`<br>`experience-r2-final-review-confirmed-1280x720.png` | 复核草稿、原回执回读与终态 | 1280×720 / 100% | 填“模型错误”+说明 → 核对原回执空 → 取消切换后原草稿保留（无 POST）；i2 持久记录回读保留本地“模型结果正确”+“保留的未保存输入”；i3 confirmed 只读展示服务端“困难样本/已确认说明”，控件隐藏 | `e9120c1544929845760cb595a2372ec40fabcef5` |
| `experience-r2-final-ai-create-confirm-short-1440x900.png` | AI 创建确认页（短内容） | 1440×900 / 100% 隔离测试服务器 | step3 确认；dialog 高约 496.7px（原约 876px），footer 底与 dialog 底差 ≤8px，确认/上一步/取消在视口内 | `46042766e1cee10cb6d77330fbb02bd6efc07bd0` |
| `experience-r2-final-ai-create-long-detail-125pct-1280x720.png`<br>`experience-r2-final-ai-create-long-detail-150pct-1280x720.png` | AI 创建模型/标签长配置与提示词展开 | 真实 Chrome 125%/150%，物理 1280×720 | 展开 6 行提示词与标签后 `.create-scroll` scrollHeight>clientHeight；三步 Footer 与 dialog 在视口内，上/下一步可达 | `46042766e1cee10cb6d77330fbb02bd6efc07bd0` |

## 2026-12-19 · R2 CI 失败与复核图片收尾（新增 3 张，原 220 张保留，共 223 张）

- 采集提交/源码：测试与 fixture 提交 `81bdda03d636e101ece044d269f7e559baa907b4`；复核预览组件源码沿用 `e9120c1544929845760cb595a2372ec40fabcef5`（C 未改预览组件/容器）。采集命令：`frontend/tests/native-training-report.spec.ts --grep "native report preserves"`；实际视口 1280×720 / 100%，`frontend` 隔离 HTTP 夹具。
- **旧 1×1 证据边界**：`experience-r2-final-review-initial/next/cross-page-1280x720.png` 等上一批 1×1 SVG/1×1 metadata 截图仅证明当时弹窗、切换、错误、草稿状态与 DOM/交互路径；**不能支撑可读图像、形状可辨或框线与像素对齐验收**，保留为历史不覆写。新三张 `experience-r2-readable-review-*` 使用实际 640×360 元数据/SVG 与真实框线。
- 新夹具：同一份 `reviewFixtureSpecs` 生成 SVG、元数据、预览 URL 与 SHA；`createHash('sha256')` 对实际 UTF-8 SVG 字节计算。三张背景/颜色/形状/位置不同：初始蓝底（蓝圆角矩形+橙圆），同页下一张暖底（绿圆角块+红三角），跨页紫底（紫菱形+橙圆角块）；GT/预测框使用真实像素坐标，元数据 `image_width=640,image_height=360`。测试断言 naturalWidth/Height=640/360、渲染尺寸≥240×135 CSS、16:9、在复核图片区和 1280×720 视口内、2 个可见 `.box` 的百分比几何与 GT/预测像素坐标吻合、两开关可操作。
- 采样状态：初始 frame.png（id i）→ 同页 ArrowRight frame-b.png（id i2）→ 跨 offset=20 ArrowRight frame-c.png（id i3）；截图含顶层复核弹窗实际图像/框线、右侧复核表单、上一张/下一张/原回执 Footer。自动化几何已验，未独立人工目视（`VISUAL_NOT_VERIFIED`）。

| 文件 | 样本 / 形状 | 身份与尺寸 / 状态 | `source_commit_sha` |
|---|---|---|---|
| `experience-r2-readable-review-initial-1280x720.png` | 初始 `frame.png` / id `i`；蓝底、蓝圆角矩形（GT 像素框 64,50–266,276）、橙圆（预测 392,77–548,233，23.0%）；GT 漏检/预测误检 | 640×360 natural；1280×720 视口；有实际图像、框叠加与复核表单 | test/fixture `81bdda03d636e101ece044d269f7e559baa907b4`；组件 `e9120c15…` |
| `experience-r2-readable-review-next-1280x720.png` | 同页下一张 `frame-b.png` / id `i2`；暖底、绿圆角块（GT 347,165–599,296）、红三角（预测 48,84–176,232，31.0%） | 640×360 natural；1280×720 视口；标题/请求身份/图同步切换 | 同上 |
| `experience-r2-readable-review-cross-page-1280x720.png` | 跨 offset=20 `frame-c.png` / id `i3`；紫底、紫菱形（GT 292,48–588,280）、橙圆角块（预测 62,198–232,308，27.0%） | 640×360 natural；1280×720 视口；跨页同一冻结 evaluation id、标题/图/SHA/请求同步 | 同上 |

内容 SHA256（同时用于 `preview_url.expected_sha256`、`image_content_sha256`、持久 `input_sha256`）：`frame.png` `8d16223aba18c2ef2c58eef145756c9dcde44c2c040169baf2b04bd1efddf1f9`；`frame-b.png` `b1812ffbcd20004b06189b5294f9d93032269a4a364b3ebd062d376b537fbb1c`；`frame-c.png` `913ae4637e27d4fcf7684bd0e00d3c6d2d33235436cc6b9501314c41d67f5dcd`。

## 2026-12-19 · R2 v61 正样本跨页冻结与追加取消（新增 10 张，原 223 张保留，共 233 张）

- 采集源码：后端/合同/API 测试 `d6cbbd8be75ed1ec39ee55a9f8c26c03bd2df9f7`；前端 v61 状态/UI 与浏览器测试 `a7c7d1f1611abc55f48662881618c4a604d0a312`。采集命令：`npx playwright test --config playwright.config.mjs tests/browser/ai-positive-selection-v61.spec.mjs --reporter=line`（真实 Chrome，channel chrome，1280×720 视口、默认 DPR、1280×720 PNG）。隔离真实后端：新项目两层标签 part/bolt，49 张正式 `annotated` + box_count>0 正样本分两页（page_size 48，48+1）；冻结后另上传并正式标注 2 张正样本作明确追加；弹窗内冻结使用 3 张正样本与 1 张未标注。无假接口，CSS 证据为实际页面截图而非仅 DOM。
- 证据范围：覆盖素材库正样本 Tab 跨页全选/排除 → AI 创建弹窗初始冻结；逐张取消/恢复；取消本页与选本页（一次净变化）；换筛选后选本页追加 2 张；又换回原基线页在第二页重新勾选被排除项；改变已核对范围后必须重新发布确认；最终 edited 引用通过 v60 创建任务且只受理一次；另有 AI create 对话框内 `sample_kind=positive` 冻结与替换确认（取消不替换/接受才替换）。自动化验证到成员集合、数量、状态、请求体、一次任务、不同 request_id/selection_ref 与 revision 边界；**未独立人工目视**（`VISUAL_NOT_VERIFIED`）。
- 关键请求边界：初始 baseline `count=49`（完整筛选基线，manifest 实际成员全量，`excluded_count=1`、`effective_count=48`、`repository_revision` 原观测）；首次 edited 追加 2 张、排除 0 → `count=51`，request/baseline 不同；回到编辑取消第二页基线成员后再次确认 → 新 request_id / 新 selection_ref、`count=50`、`excluded_count=1`、`added_count=2`、`repository_revision` = 上传后的最新观测；UI 最终任务体 `image_ids=[]`、无 `excluded_image_ids`、只带最终 `selection_ref`，POST 一次 202。

| 文件 | 状态/可见证据 | `source_commit_sha` |
|---|---|---|
| `v61-material-cross-page-second-page-1280x720.png` | 正样本筛选第二页，仅最后一张 `v61-positive-49.png`；证明 49 张跨两页 | `a7c7d1f1611abc55f48662881618c4a604d0a312` |
| `v61-material-cross-page-full-selection-1280x720.png` | 第二页全选筛选结果后排除 1 张，素材库计数 `已选48 · 已排除1` | 同上 |
| `v61-cross-page-initial-frozen-1280x720.png` | 进入 AI 创建初始冻结：`已选48 · 已排除1 · 已冻结基线49`；当前页 checkbox 状态来自 baseline 成员核对 | 同上 |
| `v61-single-exclude-1280x720.png` | 逐张取消第一页基线成员：`已选47 · 已排除2`，该行 checkbox 未勾选 | 同上 |
| `v61-single-restore-1280x720.png` | 重新勾选同一基线成员后恢复 `已选48 · 已排除1`，没有重复计数 | 同上 |
| `v61-page-exclude-1280x720.png` | `取消本页` 一次排除当前页 48 张基线成员：`已选0 · 已排除49`，其他页保持、空范围暂不创建 | 同上 |
| `v61-filter-explicit-add-page-1280x720.png` | 换 query 到 `v61-extra` 只展示新素材，点 `选本页` 明确追加 2 张：`已选50 · 已排除1 · 已明确追加2` | 同上 |
| `v61-final-review-summary-before-change-1280x720.png` | 首次进入核对：edited `count51`、`范围不完整 51 张`；之后回编辑变更范围，此确认必须失效 | 同上 |
| `v61-final-review-summary-1280x720.png` | 返回原基线页在第二页重新勾回被排除项后又排除该基线成员，重新 edited `count50`、新 request/reference；当前摘要 `范围不完整 50 张` | 同上 |
| `v61-ai-create-inside-positive-freeze-1280x720.png` | AI 创建弹窗内（先单张进入后清除、选本页内冻结）以 `sample_kind=positive` 冻结 3 张，`已冻结基线3`；历史/未标注不进入 | 同上 |

本轮证据无需更改旧 1×1 复核图边界；原 220 张 + 上一轮 3 张可读复核 = 223 全部保留，新总 233。`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`（无独立人工目视）；`SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / CI_PENDING`；`FIELD_ACCEPTANCE=BLOCKED / 独立授权`。

## 2026-12-19 · R2 v61 冻结验收缺口整改 A–D（新增 7 张，原 233 张保留，共 240 张）

- 采集源码：本轮 C 提交 `04fa42c8b1bdf7cb574f102aa1222251b0b61d34`（frontend journal 与 Materials/AiCreate/useAiCreateMaterials 集成；B `1dc662158ee2e085f39c9b337ba8c269b7c081b3` 为 legacy 分流，D `d41ea6889b5212abfd24c1e8d5592ed7cd7a936e` 未改前端截图代码）。采集命令：`frontend/tests/native-ai-frozen-recovery.spec.ts`（隔离前端 Vite/Chrome 夹具，Node 24，3 passed，1280×720、DPR 1）。三个测试均在隔离 HTTP 路由内模拟服务端已发布但客户端响应丢失（`route.abort('failed')`）；第一次原 ID GET 返回 404，随后重新读取/刷新并手工“核对原冻结”命中同一 request_id；断言全程新 POST 仅 1 次、GET 使用同一 ID、成功只应用一次。edited 用例另有旧代次 GET 成功但不应用的断言；Materials 用例另有全选筛选交接与 reload 后 selection 恢复断言。
- 自动化证据只证明页面非空、尺寸/真实加载、DOM/请求/业务状态；本会话无独立图像输入，未做人工目视，`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`。`SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / CI_PENDING`；`FIELD_ACCEPTANCE=BLOCKED / 独立授权`。

| 文件 | 页面 / 入口 | 视口与采集事实 | 业务状态 / 断言 | `source_commit_sha` |
|---|---|---|---|---|
| `v61-pending-dialog-filtered-1280x720.png` | AI 创建弹窗 → filtered 冻结未知结果 | 1280×720 / 100%，隔离 HTTP | 首次 POST 响应丢失后点击原操作只保留待核验；原冻结请求和“核对原冻结 / 放弃原冻结”入口可见，未出现第二个 POST | `04fa42c8b1bdf7cb574f102aa1222251b0b61d34` |
| `v61-recovered-dialog-filtered-applied-1280x720.png` | AI 创建弹窗 → reload 后原 ID 核验成功 | 同上 | 首次 GET 404 后 reload 仍可操作；同一原 ID GET 命中后清除待核验并显示已冻结基线 2 张、页行 checkbox 已核对 | 同上 |
| `v61-pending-edited-1280x720.png` | AI 创建弹窗 → edited 最终核对未知结果 | 同上 | 最终 edited POST 响应丢失后旧编辑/配置保留，核对入口可见，POST 仍只有 1 次 | 同上 |
| `v61-pending-edited-reload-1280x720.png` | AI 创建弹窗 → edited reload 待核验 | 同上 | reload 恢复原 edited 基线/排除/配置，待核验入口与原请求 ID 仍在；未因 reload 新建 POST | 同上 |
| `v61-recovered-edited-confirmation-1280x720.png` | AI 创建弹窗 → edited 原 ID 核验后确认页 | 同上 | 原 ID GET 命中并确认后进入 step3（已标注 1 张），最终 v61 只带 selection_ref，不带 image_ids/excluded_image_ids；旧代次回执曾不应用 | 同上 |
| `v61-pending-material-handoff-1280x720.png` | 素材库全选 → AI 预标注 filtered 交接 reload 待核验 | 同上 | 素材库全选交接响应丢失、首次 GET 404 后 reload，筛选范围与待核验“核对原冻结”入口都保留；没有新 POST | 同上 |
| `v61-recovered-material-handoff-dialog-1280x720.png` | 素材库 → 原 ID 核验后 AI 创建弹窗 | 同上 | 原 ID GET 命中后进入 frozen 弹窗，显示已冻结基线 2 张，当前页 checkbox 已核对；同一次原 POST、同一 ID GET | 同上 |
