# Vue Final 代表性 UI 截图清单

更新日期：2026-12-15（Asia/Shanghai）。

- 截图真实生成方式：实际构建后的独立 Vue SPA / Embedded 页面，真实 Chrome 1280×720 或 1440×900，CSS 缩放 100%，由 `frontend/tests` 下的现有隔离浏览器用例截取。
- 首批 5 张截图生成时工作树对应的 UI 源码：`2b94f0dab026c149bb3ee0102ea4f3a6c7ccea96`（后续只追加真实后端导出用例与文档/证据，未再修改这些页面的 UI 源码）；后续训练报告/难样本截图生成对应 `df9c5de09`，逐行见 `source_commit_sha`。
- 截图归档提交 SHA：以本轮最终交付回执中的证据提交 SHA 为准；本清单不把证据提交 SHA 冒充截图生成时的源码 SHA。
- 表中每个 `source_commit_sha` 是截图生成时工作树内容对应的代码提交；截图在提交前生成但内容与对应提交一致，后续只追加文档/证据，未修改所截页面源码。
- 隔离夹具：全部为合成测试夹具（HTTP mock 或隔离服务），不含真实用户数据、生产素材、生产数据库、真实凭据、真实第三方账户或私有生产地址。
- 这些仓库截图是便于直接读取的少量代表图；完整视觉证据以精确 SHA 的 GitHub Actions Artifact 为准（Frontend Runtime Stabilization 的 `vue-catalog-preview-<sha>` 与 `ai-annotation-ui-<sha>-shard-*`）。

| 文件 | 页面 | 宿主 | 路由 | 分辨率 | 浏览器缩放 | 业务状态 | 夹具类型 | 生成源码 SHA |
|---|---|---|---|---|---|---|---|---|
| `ai-tasks-embedded-readonly-1280x720-z100.png` | AI 标注任务目录 | Embedded 内嵌 Vue | `/ai-fixture?vue_ai_tasks=1` | 1280×720 | 100% | 只读任务目录；一条隔离任务；新建/任务工作区/清洗/查看详情/审核入口与更多菜单 | 隔离 HTTP 夹具 | `2b94f0dab` |
| `ai-task-export-spa-failure-evidence-1440x900-z100.png` | AI 任务详情与失败记录导出 | 独立 SPA | `/app/#/projects/p/ai/tasks` | 1440×900 | 100% | 非空详情弹窗、3 条失败记录、导出菜单、历史诊断字段 | 隔离 HTTP 夹具 | `2b94f0dab` |
| `conversion-detail-spa-finished-1280x720-z100.png` | 转换任务详情 | 独立 SPA | `/app/#/projects/p/conversions/job-1` | 1280×720 | 100% | 已完成转换；紧凑概况、转换产物前置、中文状态/时间、技术诊断折叠 | 隔离 HTTP 夹具 | `2b94f0dab` |
| `training-presets-spa-configured-1440x900-z100.png` | 训练策略 | 独立 SPA | `/app/#/projects/p/training-presets` | 1440×900 | 100% | 管理员已保存策略；参数分组、双语标签、粘性操作栏、内联保存反馈 | 隔离 HTTP 夹具 | `2b94f0dab` |
| `model-delivery-spa-pending-1280x720-z100.png` | 模型交付工作台 | 独立 SPA | `/app/#/projects/p/algorithms/a/versions/v/delivery` | 1280×720 | 100% | 待同步交付资产；中文 DRAFT/PENDING 等状态、长文件名、准入与身份证据 | 隔离 HTTP 夹具 | `2b94f0dab` |
| `training-report-spa-receipt-1440x900-z100.png` | 训练报告 | 独立 SPA | `/app/#/projects/p/training/tasks?query=needle&status=FAILED` → 训练报告 | 1440×900 | 100% | 已记录报告、模型产物、Checkpoint 核验入口 | 隔离 HTTP 夹具 | `df9c5de09` |
| `training-report-spa-trace-1280x720-z100.png` | 训练报告训练溯源 | 独立 SPA | 同一训练报告 → 训练溯源 | 1280×720 | 100% | 嵌套版本血缘、模型产物身份、无 `[object Object]` | 隔离 HTTP 夹具 | `df9c5de09` |
| `hard-sample-partial-adoption-spa-1440x900-z100.png` | 困难样本与业务冻结 | 独立 SPA | 独立评测 → 困难样本与继续训练 | 1440×900 | 100% | 已审核挖掘候选部分选择、确认与原补数回执 `cs1 · 1 张` | 隔离 HTTP 夹具 | `df9c5de09` |

## 精确 SHA CI Artifact 证据

CI Artifact 的 Workflow Run ID、Artifact ID、Artifact 名称与包含的图片清单在最终交付回执中按精确 SHA 给出；未取得 Run/Artifact 证据时不在此写入虚构编号。`tests/browser/pc-layout-matrix.spec.mjs` 生成的高缩放截图文件名为 `pc-zoom-<route>-1280x720-zoom-<125|150>.png`，工作流已补齐该 glob，避免上一轮 shard Artifact 找不到缩放截图。

## 尚未截图 / 仍需人工目视

- 母模型扫描与安装弹窗、训练详情完整弹窗、ZIP 确认、人工标注/AI 审核复杂弹窗的本轮新增精修未全部重新截图；沿用精确历史 Artifact 或由最新 FRS Run 补齐。
- 上述图片为本模型文本会话无法直接目视查看（无图像输入能力），只做了尺寸、非空与来源核对；视觉最终判断保持 `VISUAL_NOT_VERIFIED`，由 GPT 独立目视。
