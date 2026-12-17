# 畅联云算法训练平台｜Vue 全量迁移

> 2026-12-17 10:55 · CL-AI-PRODUCT-DESIGN-SYSTEM-FINAL（最新；本块优先于下方全部块；本地实现与定向验证完成，新 SHA CI 待收、视觉待 GPT 目视）。
>
> - **恢复基线与提交**：由远端 `1a63b921aba5d12cf6e948c951bedf4aaf0cc184`（历史 FRS `49781025656` FAILURE，历史结果不复用）恢复；本地已完成提交 `f3a0c20f89371d3627e9a991a6a78abdc51f4ccf`、`a2b8e5aa9cb73b01361f7732ac3bf14cb7349411`，以及设计色、共享控件与验证补修 `0749559337256bbf306e6032eb4967f022e7c00c`、`a717cc0a6eb86b51b0f068306536f5353c6e8234`、`c677064aa4f9815a8e02a8494bc1fd6f397bd584`、`2854bd45664a15299fb7d7d1daf7b053be84068e`、`4446132e7380dbb1aabdadc55ffa6b9a1957e1a2`。VERSION 保持 `42.24.592`，PR #18 保持 Open Draft，分支保持 `feature/external-algorithm-publishing`；四份受保护文档哈希核对一致；未改 main、未合并、未创建 Release/Tag、未 force push。
> - **设计系统**：正式设计规范见 `docs/architecture/design-system/MASTER.md`；唯一变量源为 `frontend/src/styles/workspace-tokens.css`，共享按钮、菜单、焦点、Teleport 弹层、表单、状态标签、统一返回与对话框/抽屉实现见 `workspace-controls.css`。全站统一主题主色 `#315BE8`、正文 `#182230`、背景 `#F4F6FA`；检查并清理残留的旧蓝色为主的选中态、焦点、按钮悬停和图表系列色回退值（`074955933`）。普通业务按钮不显示默认蓝色下划线；保留下载/样本等真实内容链接。共享控件三视口、Teleport dialog/drawer/date-picker 与品牌 token 通过 `catalog-preview` 真实浏览器验证。
> - **算法库弹窗体系**：算法详情、版本详情、转换配置、转换记录、转换详情、模型交付、训练报告、独立评测与困难样本均从算法库背景通过居中业务弹窗/嵌套 query 层打开；父层保留，焦点在关闭嵌套层时恢复；算法列表筛选、深链、刷新、关闭均保留。对应回归覆盖 `vue-algorithm-library-visual`、`vue-algorithm-receipt`、`native-conversion-history`、`native-model-delivery`、`native-model-delivery-rollback` 与 `algorithm-report-scope`。
> - **素材库与上传**：六状态 Tab、服务端多标签筛选、已生效筛选 chips 与筛选草稿分离、来源即时筛选、大图/标准/紧凑密度、普通浏览隐藏复选框、悬停/焦点/多选显示、跨页选择、分页与跳页、底部批量栏占位防遮挡、紧凑列表与标注状态、`annotation-counts` 真实范围统计以紧凑弹层恢复（读取失败/缺失不显示为 0）、图片优先详情弹窗、正式销毁/删除合同均保留。上传改为紧凑业务弹窗，保留保存位置、Uppy 图片上传、ZIP 导入、批次/请求身份、待核验保护；上传完成后“查看已上传素材”关闭弹窗并通过宿主选中刚上传素材；Embedded 素材库复用同一图库、选择与按钮规范。
> - **AI 任务与清洗**：AI 任务目录/自动清洗任务统一 Tab 入口与“自动标注及清洗”标题；创建任务以 XL 弹窗承载，保留冻结范围、标签、模型配置、真实任务创建与原请求恢复；详情/审核/清洗真实回执与失败导出保留；原生审核三栏工作台未改成单栏；清洗页面由继承范围直接打开配置弹窗。清理正常业务中的重复旧版入口。
> - **训练报告与策略**：训练报告保留训练概况、训练过程、独立评测、样本诊断、训练溯源五个 Tab；概况首屏改为实际报告状态/训练结果来源与四项核心指标来源切换，归档完整指标、归档绑定证据、版本保存指标与困难样本证据折叠保留，归档 best.pt、历史最佳、最终 Epoch、独立 Test 的身份与语义未混合；归档 Epoch 缺失不借用历史/EarlyStopping，最终 Epoch 不做非法回退。训练策略保留首次/迭代训练、参数分组、高级参数、默认值与未保存/保存保护。
> - **剩余正常业务接管**：存储重扫的非图片质量报告、类别映射与正式同步确认已在 Vue `StorageRescan` + `LabelMappingReview` 中完成并覆盖 YOLO/COCO/VOC；`旧版存储配置（兼容）`仅作为可选显式兼容入口保留，不再是正常业务必经路径。外部发布远端状态核对已在 SPA `ExternalPublish` / `ModelDelivery` 实现，合法回退通过模型交付的合法当前版本动作进入既有算法生命周期 Owner；未自动发布、未自动修复远端，旧版发布宿主仅保留兼容路径。新测试 `native-external-publish`、`native-model-delivery-rollback` 与既有 `storage-source`、`external-algorithm-publish` 已验证。
> - **全站与构建**：复核残留旧蓝色/共享交互，修正 9 个组件的旧品牌色回退；共享控件预览多选补可清除以支持三视口采集；其余业务 Owner 未变。`npm run build --prefix frontend` 通过（130 个本地资源）。
> - **定向前端验证**：受影响前端合同全部通过（包含 app-shell、catalog、label、素材库/选择/删除、AI 任务与审核/导出、转换历史/配置、训练报告/策略/训练创建、负样本池、服务节点、平台对接、模型交付、存储导入等；分批定向执行，未在本地执行全量 pytest/全量 Playwright/真实 CPU 训练/20k-30k 压测）。浏览器定向回归（原失败集合及本轮涉及的 upload、真实删除、算法库视觉、素材视觉、材料工作流、清洗、存储、外部发布等）在隔离环境通过。原 FRS 基线 `49781025656` 的 50 项失败（39 frontend + 11 browser-navigation）对应失败用例均已在本地定向复跑中覆盖并修复；原有通过用例未全部在本地重复执行，50 项整体由最终精确 SHA 的 CI 再验；未以旧 SHA CI 作为本轮通过证据。
> - **截图与验收状态**：`docs/architecture/ui-evidence/vue-final/` 新增 64 张真实浏览器截图，旧 34 张保留，共 98 张；manifest 逐组记录源码/测试 SHA、视口、100% 浏览器缩放、夹具与采集测试。截图来自实际构建的 SPA/Embedded/Legacy 页面、隔离测试服务器或合成 HTTP 夹具；本模型无图像输入，只核对 PNG 非空/尺寸、来源、DOM/业务状态与测试断言。`SOFTWARE_ACCEPTANCE=IMPLEMENTED / LOCALLY_VERIFIED / CI_PENDING`；`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`；`FIELD_ACCEPTANCE=BLOCKED / 独立授权`。最终源码/证据提交推送后仅查询一次精确 SHA CI/Artifact，不轮询，不把旧 SHA 绿灯冒充新 SHA 通过。

> 2026-12-16 18:20 · VUE-FINAL-PRODUCT-RECTIFICATION（定向交付；本块优先于下方全部块；CI 待收、视觉待审）。
>
> - **基线不可倒流**：开工远端/本地 HEAD 为 `c4be6d59a12d594155c4214e88a284c8dd6393d0`；本轮主源码与定向测试提交 `43f4e99e296e26768d44341484800813e98b58ca`；后续返回优先级补修提交 `e967c4ce2`，素材标签服务端多选补修提交 `33f623458`。VERSION 保持 `42.24.592`，PR #18 保持 Open Draft，开发仍为 `feature/external-algorithm-publishing`；未改 main、未合并、未创建 Release/Tag、未 force push。
> - **实际产品实现**：正式素材库按产品设计恢复六个状态 Tab、服务端真实筛选（含标签多选）/分页、紧凑网格与列表、统一上传弹窗（保存位置来源选择 + 上传图片/Uppy 或上传 ZIP/ZipImport）、选择与底部批量栏、详情抽屉、素材改名/单张或批量删除/清空项目正式预检与原请求保护。六个 Tab 使用 v61 `annotation_state` 和 `processing_status` 真实筛选，未用当前页客户端假造；仍按服务端 48 张分页。Embedded 素材库复用同组件并收口为“上传素材”+“更多操作”，写操作进入正式 SPA。
> - **统一返回与上下文**：共享 `WorkspaceBackButton` 置于 SPA 标题左侧；业务父页和跨宿主兼容来源分开显示，移除了右上角全局返回和页面重复返回。TrainingTasks 的查询更新、材料页、报告及子页传播白名单 `returnTo`/`back`；新增 cancelable `workspace-before-leave`，继续复用原 `onBeforeRouteLeave`/`onBeforeRouteUpdate`/`beforeunload`/`workspace-before-logout` 与上传、标注、AI 审核、标签、训练待核保护。合法跨宿主返回集中到侧栏“旧版兼容入口”。
> - **正常业务 Legacy 入口清理**：Algorithms、QualityCentre、Materials、MaterialUpload、ZipImport、TrainingTasks、NativeTrainingReport、NativeEvaluation、AiCreate/AiReview、NativeCleaning、ConversionCreate/Detail、PlatformIntegration、AiConfiguration、ExternalPublish、ChangLianData、TrainingEnvironments、StorageManagement、ServiceNodes/CatalogPreview 等移除分散的旧版工作台/原页面重复入口；上传确认中的智能审计桥接改走正式质量中心审计并携带范围，清洗进度改走正式 NativeCleaning。未改服务端业务 Owner 或权限。
> - **仍依赖 Legacy 的已核实业务（不隐瞒）**：（1）`legacy_only` 旧任务摘要的旧版停止、恢复、删除等旧任务操作，仍从详情内显式兼容入口进入旧任务页（正常 Durable Task 不使用；Vue 已可读旧任务详情/报告/恢复资格）；（2）存储重新扫描中非图片格式的标注质量报告、类别映射、同步确认仍走“旧版存储配置（兼容）”；（3）外部发布的远端对账/回退能力仍由旧版提供，正式 Vue 已覆盖状态读取、预检和发布。
> - **本地验证（不等于 CI或视觉通过）**：`frontend npm run build`（`vue-tsc` + Vite + 离线资源检查）通过；受影响前端合同 27 passed（多标签补修后复跑素材相关 10 passed）；浏览器定向 `vue-material-filter-visual` 2 passed、`native-image-upload` 目标用例 1 passed、`native-zip-import` 1 passed、`material-workflows` 标注队列/返回目标用例 1 passed、`vue-algorithm-library-visual` 1 passed、`vue-algorithm-receipt` 1 passed、`training-wall-scale` 1 passed、`cleaning-real-worker-receipt` 5 passed、真实 Chrome 125%/150% `pc-layout-matrix` 目标用例 1 passed。未本地执行全量 pytest/全量 Playwright/真实 CPU 训练/20k/30k 压测；重型回归继续交 GitHub-hosted Workflow。
> - **真实截图证据**：`docs/architecture/ui-evidence/vue-final/` 现 34 张（本轮新增 11 张，旧 23 张未改）：默认非空网格、1280×720、列表、筛选弹层、上传弹窗、选中批量栏、详情、统一返回+跨宿主入口、 Embedded 收口、训练任务墙、真实 Chrome 150% 素材库；manifest 记录源码 SHA、视口、缩放和合成夹具类型。本模型无图像输入，截图非空/尺寸/来源/断言已核对，视觉判断待 GPT；新 SHA 的 CI 与 Artifact 一旦完成按最终回执记录，不引用旧 SHA 绿灯。
> - **不扩编号口径**：本轮不以关闭编号为目标，不把上一轮 31/42 当作软件完整或正式冻结。SOFTWARE_ACCEPTANCE=`IMPLEMENTED / LOCALLY_VERIFIED / CI_PENDING`；PRODUCT_VISUAL_ACCEPTANCE=`VISUAL_NOT_VERIFIED`；FIELD_ACCEPTANCE=`BLOCKED / 独立授权`。正式冻结、合并、部署均未执行；继续本轮收尾即可。

## 当前状态

> 2026-12-16 14:20 · VUE-FINAL-PRODUCT-CLOSE（本块优先于下方全部块；统一 Vue 产品架构裁决已执行，最终推送 CI/视觉待审）。
>
> - **起点与真实 CI**：`d54ceb1338255bb42e70bac6f3ec087a02e33ca9`，Push 2/2 SUCCESS、PR 21/22 SUCCESS，FRS `49718028975` SUCCESS；唯一失败是 Node Agent Executor Run `49718040856` Job `153154501097` 的 `test_formal_training_runners_through_dual_slot_loop`（1069 passed/1 failed/18 skipped，`assert {"a","b"} <= set(started)`，started 为空，同时有 SQLite busy retries=2/1 日志）。同一 Node Agent 代码在上一已知精确 SHA 已通过；本次仅失败于 Windows 双槽位测试，本地单用例复验 **1 passed（7.41s）**。未修改 scheduler/TaskRepository/Worker/Agent 执行安全核心，未增加 timeout、删除断言、跳过用例或放宽资源保护；仅凭日志无法绑定具体任务事务，代码与日志证据指向 Windows 环境/调度时序，历史 FAILURE 保留，不宣称已修复该 Job。
> - **正式产品架构裁决已执行**：正常产品使用唯一正式 Vue SPA 工作区；Legacy/Embedded 保留合法入口、兼容和应急回退；不再要求每项业务在三宿主独立实现重复组件/状态机。业务功能范围不缩减、原数据安全/业务 Owner/权限/资格不降低。原三宿主独立重复实现条款按产品裁决登记 `N/A_BY_DESIGN`；业务合同仍须在 SPA 真实完成，未把 N/A 当业务通过。
> - **本轮实际代码交付**（源码提交 `87d861c5b132584a2ed2f85722493a6d094b4264`）：Legacy 顶栏新增全局“正式 Vue 工作区”入口（按当前项目/页面映射正式 SPA，并携带 returnTo）；SPA 全局顶栏新增安全“返回原业务入口”；Algorithms、MotherModelEvaluation、AiCreate、Labels、FormalAnnotations、ConversionDetail、NativeTrainingReport、Materials、ZipImport 接入 `safeReturnHref` 返回来源并保留原有业务按钮；Embedded MaterialLibrary 增加正式素材库、上传、ZIP 导入入口；Legacy 独立评测弹窗增加“正式评测工作区”“正式困难样本工作区”入口（带项目/算法/版本/returnTo）；SPA QualityCentre 训练列表增加失败任务“查看恢复资格”直达原训练任务详情；G12.4 接受同一原生清洗工作区，独立 Embedded 清洗组件不再重复建设。未删除任何 Legacy/Embedded 入口或回退，未改后端业务 Owner、API/数据库/训练执行安全合同。
> - **验证**：`frontend npm run build` 通过（127 个本地资源）；`node --check static/app.js` 通过；受影响浏览器定向 `algorithm-report-scope`、`vue-algorithm-receipt`、`training-evaluation-diagnostics` 3 passed；质量中心 `overview-tabs` 1 passed；前端受影响定向 16 passed，素材库/标签/AI 创建定向 5 passed，追加入口截图断言后素材/标签复跑 4 passed。未跑全量 pytest/全量 Playwright/真实训练；重型验证继续交 GitHub-hosted。
> - **测试补强**：`algorithm-report-scope` 实测 Legacy 顶栏点击进入正式 SPA 并显示全局返回入口；`vue-algorithm-receipt` 实测 `returnTo` 下“返回来源”链接；`training-evaluation-diagnostics` 实测旧评测弹窗两处正式工作区 href；`material-library` 实测进入正式素材库/ZIP 的入口；`label-management` 实测标签返回来源；`overview-tabs` 实测失败训练任务“查看恢复资格”链接。
> - **清册重新裁决（不再以42/42作为唯一完成判断）**：**31 项业务软件/宿主合同满足** = 既有正式关闭 20 项（G01.1、G02.1、G04.2、G06.1、G07.1、G07.2、G10.1、G11.1、G12.1、G12.2、G12.3、G12.5、G13.1、G15.1、G16.1、G17.1、G17.2、G18.1、G19.1、G22.1）+ 本轮统一 Vue 后满足 11 项（G02.2、G03.1、G05.1、G06.2、G08.1、G09.1、G10.2、G12.4、G14.1、G19.2、G20.1）。**剩余 11 项**：现场/硬件 7 项（G04.1、G21.1、G21.2、G22.2、G23.1、G24.1、RC.2）、视觉 2 项（R21.1、R21.2）、最终 CI 门禁 1 项（RC.1）、明确延期 1 项（G05.2）。其中 G21.1—G24.1 的**可隔离软件子合同**已有转换质量/数值/候选交付链、模型资产/交付回执、平台映射/芯片字典、存储归档恢复/活跃引用、环境安装受理/原回执等实现与现有测试/CI 证据；本轮未发现需要继续开发的已证实软件缺口，整体仍按现场边界不关闭。G04.1 真实公共 PT 授权、RC.2 生产安全保留独立授权。
> - **不适用重复宿主（产品裁决，非业务 N/A）**：G03.1 Embedded 独立版本管理、G05.1 Embedded 独立母模型评测、G12.4 Embedded 独立清洗组件、G20.1 Embedded 独立困难样本工作区，以及三宿主独立重复实现条款（G02.2/G06.2/G08.1/G09.1/G10.2/G14.1/G19.2/G22.2 等的旧宿主实现要求）登记 `N/A_BY_DESIGN`；这些业务的正式 SPA 能力和合法入口/权限/身份/返回上下文已保留并验证。引用图仅记录的实际模型消费仍单列后续模型/provider 能力专项。
> - **统一 Vue 入口结论**：Legacy/Embedded 的正式业务入口可保证当前项目、当前会话/权限、算法/任务/版本或素材筛选身份及 `returnTo`；SPA 全局与页面级返回均通过 `safeReturnHref` 校验，拒绝外源/API/app 自身路径。正常业务不再必须使用 Legacy 才能完成；原 Legacy/Embedded 能力仅作为兼容或应急回退保留。
> - **截图/证据**：仓库 `docs/architecture/ui-evidence/vue-final/` 当前 **23 张**，本轮新增 6 张（Legacy 顶栏入口、SPA 全局返回、算法库返回来源、Embedded 素材库原生入口、Legacy 评测原生入口、质量中心失败任务恢复入口），未重复上传未修改的 17 张；manifest 记录源码 SHA、视口、业务状态与夹具类型。新增截图待 GPT 目视；真实最终 SHA 的 Artifact 由最终推送 FRS 生成，旧 SHA 的 Artifact 不冒充。
> - **三状态与停止判断**：SOFTWARE_ACCEPTANCE=`IN_PROGRESS / CI_PENDING`（31/42 业务软件/宿主合同满足；覆盖 12 项优先业务；无已知受阻的正式 SPA 正常业务；最终代码/台账 SHA 的 CI 待结果）；PRODUCT_VISUAL_ACCEPTANCE=`VISUAL_NOT_VERIFIED / PARTIAL`（新 6 张入口/返回截图、R21 全量独立视觉待 GPT）；FIELD_ACCEPTANCE=`BLOCKED / 独立授权`。当前按授权范围内可执行软件已实际交付，进入 `SOFTWARE_FREEZE_CANDIDATE_PENDING_REVIEW` 待审；不是正式冻结、不是 42/42，也不替代产品/视觉/现场验收。PR #18 保持 Open Draft，VERSION `42.24.592`。

> 2026-12-16 12:05 · VUE-FINAL-ACCEPTANCE-CLOSE（本块优先于下方全部块；最终 SHA CI 与 GPT 目视待审）。
>
> - **核验起点**：`4826711a4ecbc8e6f2838dd4de935a44ade7a953`，Push 1/1、PR 22/22，合计 23/23 SUCCESS；FRS `49618509726` 六 Job SUCCESS，browser 465 passed、frontend 193 passed、P1Z SUCCESS。Artifact：Vue 页面 `16918069495`、shard-1 `16918383724`、shard-2 `16917174515`、shard-3 `16919545335`、P1Z `16916549963`、性能 `16916233885`、字体 `16917426545`。不等待、不重复触发该 SHA。
> - **本轮实际代码/证据提交** `bbdc4ae7ca19f0e5445d8d73a6d54a1b099f7e03`（训练报告摘要语义修复、真实 Chrome 150% 合法训练创建场景、对应回归与新截图）；台账/证据提交 SHA 以最终交付回执为准。`frontend npm run build` 通过；`native-training-report.spec.ts` 2 passed；`pc-layout-matrix.spec.mjs -g "valid training configuration"` 1 passed（11.8s）。没有重跑 17 路由矩阵、没有提交真实训练/Worker、没有修改后端训练指标计算。最终 SHA 的 FRS 由本次推送触发，结果待回执。
> - **G18.1 报告摘要语义修复**：`bestEpoch` 原在 `archived_checkpoint` 指标下会回退到历史 `result.best_epoch`；现归档指标只使用真实 `best_checkpoint_epoch`，缺失显示“归档 Epoch 未提供”，不借用历史/EarlyStopping 轮次。历史最佳指标按读取层实际行使用 `best_checkpoint_epoch ?? result.best_epoch`，摘要/报告标题区分归档与历史；`finalEpoch` 仅使用正式 `result.final_epoch`，移除 UI 对 `completed_epochs/current_epoch` 的额外回退，非终态缺失保持未知。修复只在前端报告投影，未改后端训练指标计算。
> - **150% 合法训练创建**：新增独立场景使用真实已标注且已就绪素材、合法母模型/资源夹具；真实 Chrome 150% 下实际选择合规 CPU 资源、合法母模型乙、两张训练素材与 person 正式 GT 标签，到达确认页，确认摘要显示所选内容；验证内部滚动及取消/下一步可达；未提交训练。生成 `pc-create-dialog-valid-1280x720-zoom-150.png`、`pc-create-dialog-valid-actions-1280x720-zoom-150.png`、`pc-create-dialog-valid-confirm-1280x720-zoom-150.png`。原有 17 路由矩阵未重跑。
> - **关闭清册重新核对：20/42，数字保留但组成纠正**。原 16 项继续关闭；**G15.1、G18.1 保留关闭**；本轮**新增 G17.2**（原合同仅独立 Vue 训练读取投影：真实 hosted 训练链已证明实际 attempt/日志，任务详情的轮询/身份保护与报告分页偏移有测试，Node Agent 日志偏移转发为既有执行核心源码且未改；执行安全核心仍独立授权，未扩大 Legacy/Embedded 宿主范围）与 **G11.1**（多来源冻结、参考图记录、actor/既有配置权限均有真实/定向证据；参考图实际模型消费不声称，单列产品/模型边界）；**撤销 G03.1、G20.1**（原合同分别要求三宿主/Embedded，目前只有独立 Vue 完整操作及 Embedded 入口/回退证据；在产品正式批准统一 Vue 工作区口径前不能按原三宿主关闭）。剩余 22 项分类：C=11（G02.2、G03.1、G05.1、G06.2、G08.1、G10.2、G12.4、G14.1、G19.2、G20.1、RC.1）、D=3（G09.1、R21.1、R21.2）、E=7（G04.1、G21.1、G21.2、G22.2、G23.1、G24.1、RC.2）、F=1（G05.2）。
> - **逐项待关闭动作**：G02.2 失败任务恢复/权限的 SPA 路径已实现，缺原三宿主组合与权限验收；G03.1 版本备注/回退/引用保护在独立 Vue 完整，Embedded 只有进入原生版本详情的入口，缺在宿主操作；G05.1 母模型同图历史/取消/CSV 在独立 Vue 完整，Embedded 未挂载；G06.2 部分删除/冻结/成员读回在 SPA/API 已有，缺 Embedded 与组合验收；G08.1 代码已有跨账号待核提示与无 Web Locks 回退，缺同源三宿主比较、跨账号未知确认和无 Web Locks 的组合浏览器证据；G10.2 独立 Vue 跨页队列与迟到读取已过，缺 Embedded 正式标注宿主；G12.4 独立 Vue 真实 Worker/ACK 已过，Embedded 独立清洗挂载/`N/A_BY_DESIGN` 待产品；G14.1 标签目录/统一/审计与后端标签完整性证据已具备，缺跨页正式治理、批量修复原回执的完整 UI 收口及 Embedded 宿主；G19.2 取消/原回执与非法 Test 服务端拒绝已有证据，缺原三宿主/UI 配对；G20.1 难样本部分采纳/冻结与 Test 永久排除有证据，缺 Embedded 宿主依据；RC.1 为最终新 SHA CI/P1Z/PC 门禁；D=3 中 G09.1 缺三宿主停止/恢复/全帧高缩放，R21 为全量视觉/缩放，非功能按钮缺失。
> - **E/F 拆分**：G21.1（转换质量/数值/正式候选与转换交付链）、G21.2（隔离 Artifact/交付质量/Weight 回执）、G22.2（权限/芯片字典/映射读回）、G23.1（隔离归档/恢复/活跃引用/ACK）、G24.1（环境/安装受理/原回执）的可隔离软件子合同**已有现有测试与 CI 证据**（如 `test_model_conversion_quality.py`、`test_conversion_numeric_consistency.py`、`test_conversion_tasks.py`、`test_conversion_delivery_chain.py`、`test_model_artifacts.py`、`test_delivery_quality_read_only.py`、`test_storage_source_lifecycle.py`、`test_storage_import_worker.py`、`test_legacy_archive_cas.py`、`test_agent_model_install_runtime.py`，以及现有 `native-model-delivery`、`native-platform-integration`、`native-training-environments`、`storage-source` 等浏览器用例；最新 23/23 PR/Push 成功。**真实 BM1688/BModel 板端、生产 OSS/新畅联发布、生产存储、真实 Agent/GPU/SDK 与 RC.2 生产安全仍为独立现场授权，不把软件绿灯写成现场通过。G04.1 真实公共 PT 授权同样为现场边界。** 42 项整数仍不把 E 子合同冒充关闭。G05.2 保持明确延期。
> - **产品裁决表（原三宿主不擅自改口径；以下为待用户决定的新验收范围，不是既成关闭）**：
>
> | 合同/编号 | 原宿主与当前实际路径 | 完整操作 / 权限与返回 | 建议用户裁决的范围 | 保留的兼容能力 |
> |---|---|---|---|---|
> | G03.1 | 三宿主；独立 Vue 版本备注、回退、引用保护完整；Embedded `ModelAssets` 提供“进入原生版本详情”入口 | 独立 Vue 完整；入口携带原项目/返回上下文；Embedded 内无独立备注/回退操作 | 接受“唯一原生 Vue 工作区 + Legacy/Embedded 合法入口/回退”口径，或在 Embedded 再挂载完整版本操作 | Legacy 回退、Embedded 只读模型资产与只读详情、现有原生版本库 |
> | G05.1 | 三宿主；独立 Vue 母模型评测历史/取消/CSV/同图对照完整；Legacy 母模型评测页保留并带原生入口 | 独立 Vue 完整；Legacy 入口带项目和返回；Embedded 未挂载独立页 | 接受原生工作区 + 入口口径，或批准独立 Embedded 页面 | Legacy 母模型评测兼容入口/原页面 |
> | G12.4 | 独立 Vue、Embedded 清洗；AI 任务只读目录已能携带项目/returnTo 进入同一原生清洗工作区，真实 Worker/ACK 已过 | 独立 Vue 完整；Embedded 只读目录入口可用；Embedded 独立清洗页未挂载 | 将 Embedded 独立清洗正式登记 `N/A_BY_DESIGN` 并接受原生入口，或要求挂载独立 Embedded 清洗页 | 原 Legacy 清洗与 AI 任务入口、原生清洗工作区 |
> | G20.1 | 独立 Vue + Embedded 困难样本；独立 Vue 报告内部分采纳/冻结/永久排除完整；Embedded 仅有入口路径 | 独立 Vue 完整；Embedded 独立困难样本宿主未证明 | 接受原生报告/嵌入式报告对话框为唯一工作区，或要求 Embedded 独立挂载 | Legacy 困难样本/评测回退入口 |
> | G02.2/G06.2/G08.1/G09.1/G10.2/G14.1/G19.2/G22.2 | 原合同多为三宿主或 Vue+Embedded；独立 Vue 的恢复/删除/视频/ZIP/标注/标签/评测/平台配置功能已实现并各有既有测试；Legacy/Embedded 保留兼容入口 | 独立 Vue 主路径可用；原宿主内的完整操作或组合证据未全量；入口权限/返回身份沿用原合同 | 逐项接受唯一原生 Vue 工作区 + Legacy/Embedded 入口/回退作为新验收范围，或指定仍需在 Embedded 内挂载的合同 | 所有 Legacy/Embedded 原入口、只读页和兼容回退，不删除 |
> | G11.1（剩余边界） | 多来源冻结与参考图记录/权限软件合同已关闭；参考图只记录，当前模型接口不读取参考图 | 记录与取回完整；实际模型消费无证据 | 决定是否接受“参考图仅记录”作为最终产品边界，或另立模型/provider 消费能力需求 | 原始参考图 ID 与权限/actor 证据、Legacy/SPA/Embedded 入口 |
> | G05.2 | 母模型评测正式 GT/人工复核/生成指标/重试 | 既有能力保留；明确延期 | 维持延期或正式立项 | 历史只读与兼容入口 |
>
> - **三状态与裁决**：SOFTWARE_ACCEPTANCE=`CI_PENDING / IN_PROGRESS`（新代码 `bbdc4ae7` 本地 build/定向通过；最终台账提交的 FRS 在推送后查询一次，未等待；20/42 正式关闭；无新增已证实的正常 SPA 业务不可用，但原宿主/产品范围与特定组合证据仍未闭合）；PRODUCT_VISUAL_ACCEPTANCE=`VISUAL_NOT_VERIFIED / PARTIAL`（17 张仓库截图，新增报告摘要/合法 150% 场景待 GPT 目视）；FIELD_ACCEPTANCE=`BLOCKED / 独立授权`。最终提交为 `SOFTWARE_FREEZE_CANDIDATE_PENDING_REVIEW` 待审候选：不正式冻结、不宣布 42/42、不替代现场/产品裁决；PR #18 保持 Open Draft，VERSION `42.24.592`。

> 2026-12-16 02:35 · VUE-FINAL-GPT-REVIEW-REMEDIATION（本块优先于下方全部块；本轮提交 CI 待结果、GPT 目视待复核）。
>
> - GPT 已实际核验上一精确 SHA `c73fd546e5fc38c3713303cba3b658acb8db8528`：Push 6/6、PR 22/22，合计 **28/28 SUCCESS**；FRS `49591031145` 六 Job 全部 SUCCESS，browser-navigation (1)(2)(3) 为 159/158/148、合计 **465 passed**，frontend **192 passed**，P1Z SUCCESS。该 Run 的 Artifact 清单已读取；本轮未等待或重复触发该 SHA。
> - 本轮视觉整改代码/截图提交：`8ad8a5e3b304ce996d6bf96e2e061e73af078b83`；测试断言补充提交：`9064483d60b2b3f9be7b6342ca09b2d720137180`。最终台账/证据提交 SHA 以最终交付回执为准；其 FRS 由本次推送触发（`CI_PENDING`，不等待）。
> - **视觉整改**：`TrainingIteration.vue` 复用 `MaterialPreview` 与既有 v61 素材内容/缩略图读取合同，候选展示文件名、预览、审核状态、资格与选择，数量/分页/任务核验分组并保留原采纳 Owner 与永久排除；`ConversionDetail.vue` 增加紧凑结果/质量摘要网格、折叠详细证据并保留全部技术字段；`NativeTrainingReport.vue` 增加成功训练结果摘要（独立 Test、最佳/最终 Epoch、best.pt/last.pt 身份）并重排溯源为两列、去重重复身份字段、长 SHA 截断可复制；`TrainingPresets.vue` 固定 patience/early_stopping 局部网格并保留原始 ISO 更新时间；`ModelDelivery.vue` 区分“仅预检/尚未发布”、补充 AUTOMATIC_CURRENT 中文化与紧凑可复制资产身份；`AiAnnotationTasks.vue` 失败状态使用危险色；其他既有业务与 API 未改。
> - **PC 缩放证据**：`pc-layout-matrix.spec.mjs` 等待 Skeleton 消失、实际模型/素材表单加载，验证内部滚动、底部取消/下一步、两步真实业务表单、步骤焦点与关闭后焦点恢复；本地真实 Chrome 125%/150% 用例 **1 passed（35.8s）**。没有另建缩放系统或重做 17 路由矩阵；新创建弹窗截图在 125/150 下均非 Skeleton/空壳。
> - **本地轻量验证**：`native-training-report.spec.ts` 2 passed（含隔离成功报告、真实素材预览与部分采纳）；转换/策略/交付/AI 任务目标前端测试合计 **21 passed**；补充断言后交付/AI 任务 **5 passed**；标签完整性与 durable remap **35 passed**；`npm run build` 通过。未执行全量 pytest/Playwright/真实训练/大规模压力测试。
> - **截图**：`docs/architecture/ui-evidence/vue-final/` 共 **14 张**，manifest 已更新（逐图记录源码 SHA、视口、浏览器缩放、夹具类型与入口）。训练报告成功图明确是隔离合成夹具，不是真实训练指标；真实 hosted 训练证据仍在精确 SHA Artifact 中。此前 c73 Artifact 编号与真实 125/150 缩放 Artifact `16907565616` 已写入 manifest；本轮新 SHA 的 Artifact 由新 Run 生成，不冒充旧编号。
> - **清册重新计算：20/42**。新增软件关闭：**G03.1**（hosted 版本备注/当前版本删除拒绝/回退原回执，配合 Legacy/SPA 回退与 handoff 证据）、**G15.1**（专属 PT 真实隔离首训全链随 c73 FRS 通过）、**G18.1**（真实 best/last/独立 Test 权重与归档证据、报告 best/final/Test 与样本诊断软件合同关闭；产品目视另列）、**G20.1**（部分采纳 UI/原回执与永久排除 Owner 证据闭合）。仍未整体关闭 **22 项**（保守分类 C=11、D=3、E=7、F=1）：G02.2/G05.1/G06.2/G08.1/G10.2/G11.1/G12.4/G14.1/G17.2/G19.2/RC.1（C）、G09.1/R21.1/R21.2（D）、G04.1/G21.1/G21.2/G22.2/G23.1/G24.1/RC.2（E）、G05.2（F）。G14.1 本地夹具 35 passed 已修复，但不在当前 FRS 清单且原跨页/Embedded 正式治理未全量收口；G19.2 服务端非法 Test 预览/负例测试通过，但原三宿主/UI 配对范围未齐；G17.2 真实训练日志/attempt 已过 c73，但 Legacy/Embedded 实景与偏移边界未齐。
> - **三状态**：SOFTWARE_ACCEPTANCE=`CI_PENDING`（本轮新代码/证据 SHA 的 FRS 结果待收取；上一 SHA c73 已由 GPT 核验 28/28 SUCCESS；G12.4 产品裁决与剩余 C/D/E/F 未完成）；PRODUCT_VISUAL_ACCEPTANCE=`VISUAL_NOT_VERIFIED / PARTIAL`（14 张仓库截图与新增成功报告夹具待 GPT 目视，R21 未全量）；FIELD_ACCEPTANCE=`BLOCKED / 独立授权`（生产、真实 GPU/硬件、Agent/SDK、OSS、新畅联及 BM1688）。
> - **最终候选裁决**：`SOFTWARE_FREEZE_CANDIDATE_PENDING_REVIEW`。这是最终定点整改后的待审候选，不是正式冻结、不是 42/42，也不代表现场或硬件通过；PR #18 保持 Open Draft。

> 2026-12-16 00:22 · VUE-FINAL-SOFTWARE-DELIVERY（本块优先于下方 31 块；最终证据收口/冻结候选待审）。
>
> - 起始基线 `b72bda01d4808429bd4ef2fbf2cf64086dd8dc20`；本轮远端提交从 `d42a10107` 至 `506df4a5b`（21 个提交），当前远端/PR head 为 `506df4a5bafaf130452d7c99ae61edc27a60bdef`；本地另有 G14.1 标签夹具修复 `b90cccf56`（`test_label_integrity.py` + `test_durable_label_remap.py` **35 passed**）待最终证据提交一起推送。VERSION `42.24.592`；PR #18 Open Draft。`506df4a5b` 的 FRS `49585708230` 已于 16:10:38Z 触发，待最终读取（不写成通过）；历史 FAILURE 全部保留。
> - **CI 历史失败保留与定位**：`2b94f0dab` FRS `49558807987` 完成 FAILURE，仅 browser-navigation (2) 的专属 PT 用例失败（157 passed/1 failed；frontend、nav1、nav3、P1Z 成功）；失败点已从 verify 后移到 `training_options` 环境未选择，修复在 `8b9e158d9`。`046362d0e` FRS `49561081299` 也以 FAILURE 结束（该 SHA 尚无环境选择修复），历史记录保留。`b72bda01d` FRS `49537916936` FAILURE 不变。
> - **P0-01 G15.1 根因与修复**：单资产 `POST /api/v63/base-models/assets/{asset_id}/verify` 由 Web 进程内的 fenced 沙箱探针执行，不创建 `RESOURCE_DISCOVERY` 任务；旧用例误执行资源发现调度器并 `assert scheduler.run_once()`。现用例绑定实际 verify 响应的 `asset_id`/`sha256`/`algorithm_scope`/`validation_started_at`，不再借用无关任务；复用原 hosted CPU 训练夹具并补充初始化 `status/verified/task_id/source_sha256/plan_digest`、快照/冻结素材身份以及正式详情 `project_id`/`algorithm_id`/`artifact_verified` 断言。未改 Scheduler/TaskRepository/Worker 安全核心。本地 `node --check` 通过；hosted-only 用例本地按安全边界跳过，需精确 SHA 的 FRS shard 2 结果，未记 `CI_PASS`。
> - **G15.1 真实 CI 二阶段失败定位**：`2b94f0dab` 的 FRS `49558807987` browser-navigation (2) Job `152592727690` 仍只有该用例失败（157 passed/1 failed）。日志显示 verify 已成功完成，新失败点移到 `training_options` 断言（`target` 为 warning）；根因是隔离 Web 进程未先调用 `/api/ultralytics_env/select`，`runtime_status` 非 AVAILABLE。已按公共母模型链的同一显式环境选择补齐 `input.python`，不改变准入门槛或任何生产合同；该失败记录保留，最新 SHA 的 FRS 结果以完成后的精确 Run 为准。
> - **G15.1 CI 三阶段失败定位**：`8b9e158d9` 的 FRS `49564716926` 完成 FAILURE，仅 browser-navigation (2) Job `152613887394` 的该用例失败（其余 Job/P1Z 成功）；验证与环境选择均已通过，新失败为训练创建 JSON 同时携带 `split_mode=independent_test_set` 与 `experiment_percent=20`，服务端按既有合同返回 400 `独立试验集模式不能设置 experiment_percent`。这是测试夹具错误；由于冻结请求模型默认 `experiment_percent=20.0`，夹具必须显式提交 `experiment_percent:null`（与正常 UI 的独立 Test 草稿一致），保留 `validation_percent=20`；未放宽服务端任何参数合同。
> - **G15.1 CI 四阶段失败定位**：`fd118e17f` 的 FRS `49570159887` 完成 FAILURE，仅 browser-navigation (2) Job `152636116867` 的该用例失败（frontend、nav1、nav3、P1Z 成功）。训练创建已成功受理并进入 TRAINING_PREPARE；prepare 按既有合同拒绝“独立试验素材必须具备正式 Ground Truth，以下素材仍待标注: 1b931215f0d54c3d”。根因是夹具对第 5 张独立 Test 图片只上传并 mark-ready，循环中 `continue` 跳过了它的 GT 写入。已改为 5 张图片全部写入 person 正式 GT 后 mark-ready；服务端拒绝逻辑正确，未放宽。历史 FAILURE 保留。
> - **G18.1 证据增强（复用同一次 hosted 训练，不新增训练）**：`mother-model-training-chain.spec.mjs` 的 train 证据新增独立 Test `evaluation.model_sha256`，并断言它等于归档 primary 推理权重（存在 best 时取 best，否则 last）的 SHA。`last.pt` 现已由训练记录器按真实 `save_model` 保存记录自身 epoch/phase/fitness/path/size/mtime（`last_checkpoint_history`），并记录 Ultralytics `final_eval` 对 `last.pt` 的 strip_optimizer 重写（`rewritten_by_final_eval`、来源 epoch）；`checkpoint_binding(role="last")` 与训练归档/Worker 均使用该独立身份，last.pt 不再借用 best epoch，也不再固定为未绑定。真实 CPU 集成测试 **10 passed（含 tiny real CPU）**、checkpoint provenance **24 passed**、training reader **15 passed**；`NativeTrainingReport.vue` 的“归档模型绑定证据”现显示 last.pt 身份/保存轮次/阶段/Fitness 及 final_eval 重写说明，`native-training-report.spec.ts` 本地 **1 passed（8.5s）** 验证。hosted 训练链的 train 证据现断言 `archive.last.checkpoint_epoch == latest_epoch`；最新精确 SHA 的 hosted 结果仍待收口，不提前关闭 G18.1。
> - **G15.1/G18.1 CI 五阶段定位**：`1956b3fbb` 的 FRS `49575747797` 完成 FAILURE，仅 browser-navigation (2) Job `152658294418` 失败（frontend、nav1、nav3、P1Z 成功）。真实训练与 last.pt 绑定已完成，previous assertions passed；失败来自新增测试断言把 `telemetry['latest_epoch']`（实际为 epoch 记录 dict）直接 `int()`，属测试取值错误。已改为读取 `latest_epoch['epoch']`，不改生产代码、不放宽断言；历史 FAILURE 保留。
> - **G15.1/G18.1 CI 六阶段定位**：`a9b80c4dd` 的 FRS `49580792567` 完成 FAILURE，仅 browser-navigation (2) Job `152671656940` 失败（frontend、nav1、nav3、P1Z 成功；158 中 156 passed、2 failed）。公共链真实训练已通过新增 last.pt 绑定断言并进入报告 UI；两项失败均属测试夹具/断言适配：（1）公共链报告对话框原用未限定的身份正则同时命中 best 与 last 两个合法“保存后最终校验副本（权重未变）”，新 UI 显示 last.pt 身份是正确行为，已改为按 `归档身份`、`最近权重身份` 和 `最近权重保存轮次=1` 分别断言（比原断言更具体）；（2）专属链 prepare 诊断脚本无条件读取 `payload['train_selection_ref']`，而显式 train_image_ids 的首训没有该字段，已改为 `payload.get('train_selection_ref')`，prepare 本身已按原合同 SUCCEEDED。未改生产代码、未放宽规则；历史 FAILURE 保留，新提交待精确 CI。
> - **G15.1/G18.1 CI 七阶段定位**：`506df4a5b` 的 FRS `49585708230` 完成 FAILURE，仅 browser-navigation (2) Job `152689220928` 失败（157 passed / 1 failed；frontend、nav1、nav3、P1Z 成功）。公共链已通过；专属链 prepare 已 SUCCEEDED，真实训练 Worker 以 `ValueError: frozen algorithm-scoped PT is not owned by this algorithm` 拒绝执行。根因是执行期 `TrainingHandler.run` 的 `_assert_prepare_mother_model_identity` 以 `payload.get('project_id')` 校验资产 scope，而冻结训练 payload 不携带该字段；改为以 `context.task.project_id`（任务权威项目）校验，保留直接调用方的 payload 兼容参数，未放宽资产归属/许可证/VERIFIED/可训练性检查。新增回归在 `test_mother_model_preinstall.py`，本地整文件 **72 passed**；这是生产代码修复，尚需新精确 SHA CI 验证，历史 FAILURE 保留。
> - **P0-02 AI 失败全量导出一致性修复**：删除 full 分支对 `ok/project_id/task_id` 的前端覆盖；旧 full 合同无响应身份字段时，其身份来源明确为请求路径 + 服务端 `_require_annotation_review_task` 任务绑定。服务端返回 `ok=false`、不一致 `project_id`/`task_id` 一律拒绝；缺少或非法 `review_revision` 拒绝；游标必须等于 offset+items.length 且不超过 total；`task_error` 与零失败区分；行级身份仍拒绝。客户端仅保留旧合同既有的行 `task_id` 展示投影。`native-ai-task-export.spec.ts` 11 passed；新增 `tests/frontend/native-ai-task-write-owner.test.mjs` full 身份回归（本地 Node 20 不能加载 TS；`2b94f0dab` 与 `8b9e158d9` 的 FRS frontend Job 单元测试步骤已成功）；新增真实隔离 v60 Owner 跨页 101 条导出用例，实际读取下载的 CSV/JSON，验证 BOM、公式注入防护与 `error_history`/`response_summary`/`allowed_labels`/`configured_queries`/追踪号，本地 **1 passed（11.7s）**，已随 `fdf6e4230`/`046362d0e` 等提交进入精确 CI 范围，最新 SHA 结果待收口。
> - **安全与诊断数据**：复用既有 v60 Owner 脱敏/白名单（`_failure_evidence`、`_public_error`、候选接口剥离 `diagnostics`）；本轮不重写脱敏系统。后端既有测试 `test_annotation_task_service` 脱敏/响应摘要 **2 passed**；专属 PT 作用域/跨算法拒绝既有测试 **4 passed**。
> - **G19.2/G20.1 服务端永久排除复核（本地既有 Owner 证据）**：未新增代码，复核既有服务端测试 **8 passed**。`test_model_evaluation` 证明正式评测资格排除 historically exposed 素材（`historically_exposed_image_ids`，`eligible_image_ids` 不含该素材）并区分 `assumed_unseen`/`verified_independent`；`test_training_material_usage` 证明同内容 parent/derived 子版本、development role、已观测 Test 的永久排除及 Train/Val 重复使用阻断；`test_negative_pool_source_contract` 证明普通 Test 入口拒绝池成员及内容 SHA 别名。G19.2/G20.1 仍不提前关闭：等待最新精确 SHA CI，G20.1 的难样本部分采纳 UI/冻结证据和 G19.2 的三宿主/UI 范围仍按原合同待收口。
> - **G19.2 评测预览拒绝与 G20.1 采纳 Owner 补核（本地既有测试）**：`test_evaluation_selection_bridge.py` **2 passed**：祖先训练暴露在评测预览阶段即被排除（`excluded_historical_exposure=1`），未知祖先证据不会宣称 verified independence；`test_hard_sample_mining_api.py` **8 passed**：难样本采纳/原任务/原选择与重复请求语义。两项均未改生产代码；G19.2/G20.1 仍不提前关闭，等待最新精确 SHA CI 与三宿主/产品范围收口。
> - **G20.1 难样本部分采纳 UI 证据（新增）**：`native-training-report.spec.ts` 通过真实 SPA 报告/困难样本 UI，核验 SUCCEEDED 挖掘任务、读取已审核候选，检查不合资格候选（train-b）禁用，只选择 train-a 一个已审核候选并确认，断言 POST `/hard-sample-mining/{task}/adopt` 仅包含所选 `{image_id,train-a,candidate_digest}` 且 `confirmed:true`；刷新后显示原补数回执 `cs1 · 1 张`、采纳入口消失。本地 **1 passed（8.6s）**，并生成 `vue-report-hard-sample-partial-1440x900.png` 代表截图。服务端永久排除证据已在上方复核；G20.1 最新精确 CI 与最终关闭仍待收口。
> - **G14.1 标签完整性夹具修复（仅测试）**：本地运行 `tests/api/test_label_integrity.py` + `test_durable_label_remap.py` 为 **35 passed**（修复前 8 failed/27 passed）。根因是旧夹具通过 `AnnotationRepository.upsert` 直接写入未激活历史孤儿标签，被现行正式 GT 标签校验（inactive/missing labels）拒绝；现用 `_historical_labels` 临时通过真实 guarded owner 激活历史目录完成写入后恢复当前项目目录，重复 GT 审计测试以 `project_material=False` 写入历史冲突注释供审计读取。未降低生产标签校验、未改断言标准；该文件不在当前 FRS 运行清单内，G14.1 仍不整体关闭（三宿主/产品/最新 CI 收口）。
> - **P0-03 Embedded AI 与正常入口**：`AiAnnotationTasks.vue` 删除同一操作重复按钮；正常操作统一为“新建任务 / 任务工作区 / 清洗任务 / 查看详情 / 进入审核”，Legacy 创建、审核、管理统一收进 `OverflowActionMenu` 保持可达；`nativeWorkspaceHref` 复用共享 URL 构建，新增 `safeReturnHref` 同源业务路径校验（拒绝协议相对、反斜杠/控制字符、`/api`、`/app`、`/static`），`AiTasks.vue` 与 `MaterialLibrary` 复用该合同。`ai-tasks.spec.ts` + `native-ai-task-export.spec.ts` 合计 **12 passed**。Embedded 清洗入口已指向同一正式原生清洗工作区并携带项目与返回上下文；独立 Embedded 清洗挂载仍待产品裁决，不关闭 G12.4 整体。
> - **P0-03 返回来源与真实清洗入口（补充）**：`AiReview.vue`、`NativeCleaning.vue` 现在消费同源校验后的 `returnTo` 并提供“返回来源”，避免从 Embedded 进入后丢失来源上下文；`native-ai-review.spec.mjs` 新增非法/合法 returnTo 回归，AI 任务/审核定向浏览器测试 **18 passed**。`cleaning-real-worker-receipt.spec.mjs` 的 keep 用例改为从 Embedded AI 任务目录（真实 Legacy 宿主 + `vue_ai_tasks=1`）点击“清洗任务”进入同一原生清洗工作区，在相同项目/会话下创建真实清洗任务、执行真实 worker、确认保留并核对原回执与返回来源，本地 **1 passed（14.0s）**。这证明真实业务接管路径，不把 Embedded 独立挂载冒充已通过；G12.4 整体与独立挂载产品裁决仍未关闭。
> - **UI 定点精修**：`ConversionDetail` 删除与 Shell 重复的页面标题，业务状态/阶段/时间中文化，紧凑概况并前置转换产物，数值一致性/检测一致性/硬件验收/准入分层保留，技术 ID/原始状态/日志/Manifest 折叠且不删字段；`TrainingPresets` 强化分组层级、双语参数名、控件宽度、粘性保存栏与内联保存反馈，不改变参数/默认值/权限/保存合同；`ModelDelivery` 将 DRAFT/PENDING/PUBLISHED/PARTIAL/UNKNOWN 等普通用户状态中文化，保留发布准入、Artifact/Weight 绑定与幂等合同。定向 `native-conversion-history`/`native-model-delivery`/`training-presets-config` 等本地合计 **15 passed**（与 AI 任务/导出合计 **27 passed**，build exit 0）。
> - **名称统一**：SPA AI 任务详情的重试按钮统一为“重试任务”，受理反馈统一为“重试请求已受理，任务状态以服务端为准”；仍使用原 `/retry`、原状态门控与原回执。定向 AI 任务/导出/目录测试 **15 passed**（本地），build exit 0。
> - **截图证据补齐**：FRS browser Artifact glob 新增 `pc-zoom-*.png`（修正上一轮 shard Artifact 找不到 17 路由高缩放截图的路径遗漏），并补 conversion-detail/training-presets/model-delivery/ai-tasks 文件名；`vue-catalog-preview-<sha>` 仍上传整个 `test-results/vue-catalog/`。新增 `docs/architecture/ui-evidence/vue-final/` **8 张**代表截图与 manifest（首批 5 张生成源码 `2b94f0dab`，后续训练报告/难样本 3 张对应 `df9c5de09`；本模型无图像输入，尺寸/非空/来源已核对，最终视觉判断保持 `VISUAL_NOT_VERIFIED` 待 GPT）。Artifact 精确编号以最终回执为准，不写虚构 Run/Artifact ID。
> - **清册口径不变**：仍 **16/42**；本轮不把 G15.1、G03.1 或其他 C 类项提前关闭，待最新精确 SHA 的 hosted 结果与人工目视后按原口径裁决。**SOFTWARE_ACCEPTANCE=IN_PROGRESS/CI_PENDING**（`506df4a5b` 的 FRS 在专属首训 Worker 暴露并已本地修复资产归属校验；新精确 SHA 的正式 CI 尚未收口；G12.4 产品裁决、剩余 C/D 未完成）；**PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED/PARTIAL**（新截图与 R21 未全量）；**FIELD_ACCEPTANCE=BLOCKED/独立授权**（生产、真实 GPU/硬件、Agent、SDK、OSS、新畅联、BM1688）。

> 2026-12-15 18:50 · VUE-FINAL-NATIVE-TAKEOVER（本块优先于下方 30 块；进行中）。
>
> - 基线 `5f60296fc1a7a394f5df7625580d73075041e935`；GPT 已核验 FRS `49505555060` 六个 Job 全 SUCCESS（含 P1Z），PR 22/22；不等待该 Run。
> - **P0 已落地**：独立 SPA `AiTasks.vue` 失败诊断新增全量 CSV/JSON 导出；`ai-task-export.ts` 复用 v60 候选 Owner，多页校验 project/task/status/total/revision/cursor/重复记录，保留 `error_history` 等历史证据；支持进度、取消、无失败/分页失败/403 不入文件、关闭详情中止旧导出。`native-ai-task-export.spec.ts` 8 passed，相关 AI 任务测试合计 13 passed；build exit 0。
> - **Embedded 首批入口**：`AiAnnotationTasks.vue` 保留只读目录预览，新增原生 AI 任务/创建/清洗入口（project + returnTo + spa_handoff 返回页）；`MaterialLibrary` 只读预览新增原生标注链接，Legacy 原入口保留；对应浏览器测试通过。其余 Embedded 只读页继续逐项核查，不宣称全部收口。
> - **Embedded 入口扩展**：`MaterialLibrary` 增加原生标签管理入口，`ConversionHistory` 增加原生转换任务详情入口，`ModelAssets` 版本详情增加原生版本详情入口；Legacy 母模型评测页新增原生母模型评测工作区入口；均带 project/returnTo，Legacy 原入口保留。`model-browse.spec.ts` 2 passed、`material-library.spec.ts` 1 passed、`mother-model-evaluation.spec.mjs` 1 passed。
> - **真实 Chrome 缩放证据增强**：`pc-layout-matrix.spec.mjs` 新增 17 路由 × 125%/150% 真缩放矩阵（含训练创建弹窗和非沉浸路由两侧栏），使用 `chrome.settingsPrivate.setDefaultZoom` 并断言 DPR/宽度；本地 1 passed（41.2s），`2aceb49b4` FRS `49530229400` SUCCESS。R21 仍因三宿主、母模型扫描缩放及转换详情/交付等未全量而保持部分。
> - **Embedded AI 审核入口**：`AiAnnotationTasks.vue` 对等待确认任务新增直达 `/app/#/projects/:projectId/ai/tasks/:taskId/review` 的“原生审核/进入原生审核”链接，带 returnTo；原 Legacy 审核兼容入口保留。
> - **Embedded AI 任务详情入口**：只读目录新增“原生详情/原生任务详情”，进入 `/app/#/projects/:projectId/ai/tasks?task=:taskId`；SPA 支持任务 query 深链，读取原 v60 详情与失败分页。AI 导出测试 9 passed。
> - **G15.1 软件验收脚手架（hosted-only）**：新增隔离 YOLO11n 专属 PT 托管用例，覆盖 scoped upload、验证、training_options、首训 admission、PREPARE、真实单轮 CPU 训练、初始化 source SHA、best/last SHA 与正式版本归档；本地按安全边界跳过，尚未取得 hosted CI，不记通过。
> - 清册关闭仍 16/42；G12.4/G15.1 仍为关闭候选；下一步 G15.1 专属 PT 软件链、C 类证据、真实缩放与必要视觉。
> - **清册口径修正**：VUE-30 的 A=0 不能继续沿用。VUE-FINAL 实际发现两项功能缺口：AI 全量失败导出缺失、Embedded 只读目录正常业务依赖 Legacy；现均已补齐/接入原生 Vue 入口。修复后仍按原 42 项合同保持 16/42，不把功能补齐伪造为关闭项。
> - **VUE-FINAL 三状态（最新）**：SOFTWARE_ACCEPTANCE=IN_PROGRESS（导出、Embedded 入口、真实缩放已有新增证据；G15.1 hosted 专属 PT、G12.4 产品裁决、剩余 C/D 和最新精确 CI 未完成）；PRODUCT_VISUAL_ACCEPTANCE=PARTIAL（当前构建新截图待 GPT 人工目视，R21 未全量）；FIELD_ACCEPTANCE=BLOCKED/独立授权（生产、真实 GPU/硬件、Agent、SDK、OSS、新畅联、BM1688）。

> 2026-12-15 15:55 · VUE-MIGRATION-30-SOFTWARE-ACCEPTANCE（本块优先于下方 29 块；进行中）。
>
> - 基线 `17b298b71c59e62b6fb20a9eb0521c84ba737212` 已由 GPT 独立核验：FRS `49461143326` 六个 Job 全部 SUCCESS，nav1 158、nav2 156、nav3 148，合计 462/0；Push/PR 合计 37/37 SUCCESS。该 SHA 可作为软件门禁基线，不再等待。
> - GPT 已实际查看 17b 的 Artifact `16842998114`/`16842698514`/`16842748414`：Embedded 结束整批确认与任务终态基础视觉通过；SPA 确认结构保持不变；ZIP 保留现有结构；素材库列为下一阶段重点；母模型评测需真实非空多模型/实际预测框/多页截图；报告可继续轻量压缩但不做大范围重构。
> - 本轮后续视觉最小整改：Embedded 确认统一五项统计、默认焦点取消、Tab 约束、Esc 取消并回焦；素材库收紧批量区、取消整卡淡蓝填充、收紧辅助信息并放大首屏图片框；补充 1280×720 素材、迁移中心、AI 任务、转换详情、上传任务中心及母模型评测截图收集。`b163d9d42`、`6d9dcd4f1`、`5125db3ed`、`a29c37326` 等后续提交的精确 CI 尚待收口，不写成 `CI_PASS`。
> - **42 项清册复核（VUE-30 复核口径）**：保留正式关闭 **G01.1（provider/撤权/项目 ACL）** 与 **G12.2（部分成功/CAS/失败项恢复/Embedded 转池撤销）**，累计 **16/42**。G01.1 证据为同名不同 provider 会话隔离、logout 全续租吊销、直接 API 拒绝（auth 28 passed）及跨项目/跨 actor 读写 404（`test_ai_review_workbench.py`），均在 `17b298b71` 的 37/37 Workflow SUCCESS 范围内；G12.2 证据为 17b/6d9 FRS 全绿、SPA/Embedded 结束整批、CAS 409、失败项恢复、真实转池/撤销/原回执与逐图补审限制。**重新打开 G12.4 与 G15.1 为关闭候选**：G12.4 独立 Vue 真实 Worker/ACK 已通过，独立原生入口 `/projects/:projectId/ai/cleaning` 存在，但 Embedded 清洗未挂载，`N/A_BY_DESIGN` 仍待产品确认（不得把 Embedded 未覆盖当作通过）；G15.1 公共 PT 首训、公共链与继承链已通过，但合法专属 PT 的实际首训/真实权重授权初始化证据未收齐，仅服务端准入口径不足。G18.1/G03.1/R21 等仍需各自视觉、权限或缩放证据；G05.2 为 F，RC.2 与真实硬件项为 E。未删除历史 FAILURE，不降低关闭条件。
> - **剩余 26 项保守分类**：A=0、B=0；C=14（G02.2、G03.1、G05.1、G06.2、G08.1、G10.2、G11.1、G12.4、G14.1、G15.1、G17.2、G19.2、G20.1、RC.1）；D=4（G09.1、G18.1、R21.1、R21.2）；E=7（G04.1、G21.1、G21.2、G22.2、G23.1、G24.1、RC.2）；F=1（G05.2）。分类不改变关闭口径，C/D 不写成通过。
> - **VUE-30 三状态**：SOFTWARE_ACCEPTANCE=IN_PROGRESS（关闭 16/42；A=0/B=0/C=14/D=4/E=7/F=1）；PRODUCT_VISUAL_ACCEPTANCE=PARTIAL（本轮三个 UI 改动与既有选中态截图待人工目视，R21 真缩放整站未全量）；FIELD_ACCEPTANCE=BLOCKED/独立授权（生产、真实硬件、真实 Agent/SDK 与安全核心）。
> - **软件/现场拆分**：G21.1/G21.2/G22.2/G23.1/G24.1 的软件子合同继续按 C 收口（隔离转换、Artifact/OSS/Weight、配置映射、归档恢复/活跃引用、环境安装受理与原回执），真实 BM1688、生产 OSS/新畅联、真实外部写入、生产存储、真实 Agent/SDK 硬件仍为 E；G04.1 公共 PT 授权 E 与安全扫描/PREPARE 软件合同分开；RC.2 生产安全 E，软件精确 CI 归 RC.1。软件通过不得写成现场通过。
> - **动作级 Legacy（已更新）**：独立 SPA `AiTasks.vue` 创建/详情/审核/失败图重试与**全量失败 CSV/JSON 导出均为原生**；Embedded `AiAnnotationTasks.vue` 仍为只读目录预览，但已有原生 AI 任务/创建/清洗入口（保留 Legacy 兼容入口）；`MaterialLibrary` 只读预览已有原生标注入口。其余保留 `LEGACY_COMPATIBLE`/`IMMERSIVE` 或未挂载页面产品裁决，不删除、不冒充接管。
> - 旧 `96cdbe76c` 与 `5c9048359` 等更早绿灯保留为历史证据，不外推。视觉仍 `VISUAL_NOT_VERIFIED`，不宣称 42/42。

> 2026-12-15 03:05 · VUE-MIGRATION-28 独立审计整改（已被上方 29 块取代）。
>
> - 基线 `a7cd63700`；`96cdbe76c` 的 FRS `49365209589` **整体 SUCCESS**：nav1 158 passed（实际执行 `embedded-ai-review-finish.spec.mjs`）、nav2 156 passed（实际执行 `native-ai-review-finish.spec.mjs`）、frontend SUCCESS；Artifact `16798940534`/`16797749422` 实际包含三张结束整批截图。`5aad9cf9f`（报告矩阵、SHA 复制、PC 矩阵、跨任务/404 测试）、`cdff020a2`（cleaning 显式刷新、版本血缘）、`53ca66eb8`（Embedded per-image 禁用断言）已推送；其精确 SHA 的 FRS 以最终回执为准。
> - `native-ai-review-finish.spec.mjs`、`embedded-ai-review-finish.spec.mjs` 已进入现有 FRS `browser-navigation` 清单，未新增 Workflow；两个截图 glob 已加入现有 Artifact。
> - `a7cd63700` 的 FRS 失败已由 trace 定位为 cleaning 丢 ACK 后 UI 隐藏待核对提示；POST 实际到达服务端返回 200，修复为待核对标记始终可见、仅在显式刷新且任务 done 后清除。历史 SHA 保持 FAILURE。
> - Embedded `AiReviewWorkbench` 已增加结束整批与直接撤销转池；SPA/Embedded 共用正式 `/decisions`、CandidateStore、GT 与 TaskRepository 终态；逐图补审禁用整批。
> - 视觉仍 `VISUAL_NOT_VERIFIED`；G12.2 三宿主/角色矩阵、G18.1 人工目视、R21 真实 125/150% 缩放未关闭；台账不宣称 42/42。

> 2026-12-15 01:30 · VUE-MIGRATION-27-R2（已被上方 28 块取代）。
>
> - 最后完整绿灯代码 SHA `12c61e67a`（FRS `49348484778` **SUCCESS**，全部 Job 通过）；其后 `92bf4a5e3`（损坏恢复记录出口）与 `bfc5130e4`（质量中心重试 + 证据文档）尚未取得同等 FRS 结论。PR #18 保持 Open Draft，不把文档 SHA 当作代码 SHA；VERSION `42.24.592`，唯一开发分支不变。
> - **P0-A 血缘根因已核实并修正**：FRS 失败断言读取了 Schema v1 不存在的扁平 `lineage.base_version_id`；真实字段是 `training_lineage.base.version_id`。本轮不改后端，只把浏览器链改为先输出第二版本诊断、精确断言嵌套基座、版本行顶层投影、冻结计划来源与归档权重 SHA、初始化回执任务/计划摘要，并把当前版本 DELETE 收紧为正式 409 `ALGORITHM_CURRENT_VERSION_DELETE_FORBIDDEN`。单测 `test_training_lineage`/`test_training_lineage_identity` 13 passed；`9c331fa12` 的 FRS shard 2 真实训练链 Job `151831648753` SUCCESS，证明嵌套基座、第二版本、当前版本拒绝与回退回执在 hosted 真实 CPU 链通过。
> - **G12.2 独立 Vue“结束整批”已补齐**：复用既有 `/annotation-tasks/{task}/decisions`（保留已采用、按服务端规则拒绝未决、恢复正式提交），确认弹窗显示已入库/已采用待提交/未决/已拒绝/失败数量；本地请求身份先持久化，丢 ACK 只查原回执不重复 POST；逐图补审策略下不提供该操作（服务端本来禁止整批拒绝未查看分页）。真实隔离 FastAPI + 真实 annotation worker 的 `native-ai-review-finish` 1 passed（取消不产生 POST、丢 ACK 按原回执恢复、终态 `PARTIAL_SUCCESS`、`gt_committed=1`、`failed=1`）。G12.2 三宿主/Embedded 其余范围仍未关闭。
> - **G18.1 报告 UI 精修**：Embedded 不再重复父层标题；记录与计时合并为紧凑双列事实；状态/ISO 时间转中文业务语义；`ReadOnlyFacts` 新增 compact/twoColumn/truncate 变体，只有 SHA/ID 省略且完整文本仍可选择复制；训练溯源按 Schema v1 读取 `base.version_id`、归档权重 SHA 与真实参数，不再渲染 `[object Object]`。`native-training-report` 带真实嵌套血缘夹具 1280×720 通过且无页面横向溢出。视觉仍 `VISUAL_NOT_VERIFIED`。
> - **训练任务与创建精修**：详情把报告/刷新/更多与暂停/继续/插队/停止合并为单一工具栏，删除记录收入菜单并保留确认；结果态改用紧凑事实网格。创建第三步改为展示真实算法/基座/资源/模式/设备/Train-Val-Test/标签/常用参数/素材冻结引用。`training-tasks-native` 15 passed、`native-training` 18 passed。
> - **PC 几何矩阵加强**：每条路由等待自身 ready 标记而非固定 sleep；创建弹窗增加纵向边界与固定底栏可达断言；桌面侧栏收起控件缺失即失败。本地 `pc-layout-matrix` 1 passed（8 路由 × 4 视口，25s）。真实 Chrome 125/150% 缩放仍 `NOT_VERIFIED`。
> - **CI 观察**：`12c61e67a` 的 FRS `49348484778` **整体 SUCCESS**：prepare、frontend `151863095592`、nav1 `151863095516`、nav2 `151863095751`（含真实训练链）、nav3 `151863095529` 全部通过；该 SHA 含 P0-A 嵌套血缘、G12.2 结束整批、报告/任务/创建精修与 PC 矩阵。`9c331fa12` 的 Remote Training Runtime `49339730268` SUCCESS、FRS shard 2 `151831648753` SUCCESS。`bfc5130e4` 的 FRS `49352468563` 为 156 passed / 1 failed，仅 cleaning 删除确认丢 ACK 文本未出现；同一测试在 `12c` 与本地均通过，改动不涉及 cleaning，按 flaky 记录，bfc 保持 `CI_PENDING`。`92bf4a5e3` 仍未收口；不把任何旧 SHA 绿灯外推。
> - **关闭口径不变**：开发者台账仍 14/42；G15.1/G03.1/G18.1/G12.2/R21 的关闭等待本轮精确 SHA 的 FRS、Artifact 与人工目视，不以本地通过替代。
>
> 2026-12-14 17:xx 历史状态（已被上方 12-15 块取代）。

### 动作级接管矩阵（VUE-MIGRATION-27-R2 源码入口 + 已执行浏览器链）

依赖类别只用：`NATIVE`、`LEGACY_COMPATIBLE`（历史合法回退）、`LEGACY_REQUIRED`（正常业务仍需旧页）、`ADAPTER`、`IMMERSIVE`、`N/A_PENDING_PRODUCT`。本表不把“链接存在”当缺陷，也不把未执行的三宿主/角色组合写成通过。

| 页面/动作 | Vue 实际入口 | 正常操作现状 | 依赖类别 | 剩余 |
|---|---|---|---|---|
| 算法库：版本备注/回退/删除/转换/交付/报告 | `Algorithms.vue`、`ModelDeliveryNative.vue`、`ConversionHistory.vue` | 版本列表、备注核验、回退确认、删除、转换与交付入口均在 Vue；原“完整算法管理”保留 | `NATIVE` + `LEGACY_COMPATIBLE` | 角色/三宿主组合未全量执行 |
| 训练任务：列表/详情/暂停/继续/插队/停止/删除/恢复/报告 | `TrainingTasks.vue`、`training-actions.ts` | 原生动作与确认、未知回执核验、日志/初始化回执/报告弹窗均在 Vue；原完整任务操作保留 | `NATIVE` + `LEGACY_COMPATIBLE` | 现场 Worker 与跨设备批量未执行 |
| 训练创建三步/素材选择/冻结引用/第三步确认 | `TrainingCreate.vue`、`TrainingMaterials.vue` | 第一步数据与基座、第二步参数、第三步真实范围确认；字段/默认值/草稿/跨页选择保留 | `NATIVE` | 真实 125/150% 缩放未验证 |
| 训练报告五 pane/溯源/评测样本 | `NativeTrainingReport.vue`、`NativeReportCharts.vue`、`NativeEvaluation.vue` | 概况/过程/独立评测/样本/溯源原生；嵌套血缘与初始化证据已修正；原报告/溯源入口保留 | `NATIVE` + `LEGACY_COMPATIBLE` | 非空报告人工目视、1280/1920 新证据 |
| AI 审核：单图决定/正式入库/结束整批/转池/消歧 | `AiReview.vue`、`ai-review.ts`、`stores/ai-review*.ts`、Embedded `AiReviewWorkbench.vue` | 单图、批量正式入库、结束整批、转池、消歧均为原生；结束整批与转池撤销已由 SPA/Embedded 真实 worker/回执验证；Embedded 使用独立确认弹窗并经原 Legacy Owner 执行 | `IMMERSIVE`（SPA 路由）+ `ADAPTER`（Embedded） | 三宿主/角色矩阵与最新完整视觉人工复核 |
| 素材库/上传/ZIP/上传任务/删除/标注入口 | `Materials.vue`、`MaterialUpload.vue`、`ZipImport.vue`、`UploadTasks.vue` | 原生图库、上传、ZIP、任务中心、批量删除与人工标注入口；原上传治理为兼容回退 | `NATIVE` + `LEGACY_COMPATIBLE` | 20k 级与真实生产存储未执行 |
| 负样本池/公共池/算法池 | `PublicNegativePool.vue`、`AlgorithmNegativePool.vue`、`NegativePoolCategories.vue` | 原生筛选、入池/移出、跨页选择与回执 | `NATIVE` | 并发/大池组合未全量执行 |
| AI 任务/创建/清洗/配置/Prompt | `AiTasks.vue`、`AiCreate.vue`、`NativeCleaning.vue`、`AiConfiguration.vue`、`AiPromptSettings.vue`；Embedded `AiAnnotationTasks.vue` | 独立 SPA 原生创建、任务读回、失败图片重试、**全量失败 CSV/JSON 导出**、清洗确认与恢复、Prompt 版本与拒绝删除；Embedded 保留只读目录预览并新增原生 AI 任务/创建/清洗入口（Legacy 原入口兼容） | `NATIVE`（Legacy 兼容回退保留） | Embedded 目录本身仍是只读预览；G12.4 原宿主范围由产品确认 |
| 母模型评测/场景实测/质量中心 | `MotherModelEvaluation.vue`、`ScenarioValidation.vue`、`QualityCentre.vue` | 原生评测、样本对照、取消回执、质量下钻 | `NATIVE` | 正式 GT 写入/人工复核延期；三宿主证据 |
| 视频切帧/节点/环境/训练策略/转换环境 | `VideoTasks.vue`、`ServiceNodes.vue`、`TrainingEnvironments.vue`、`TrainingPresets.vue`、`ConversionEnvironment.vue` | 原生任务/停止/恢复、节点扫描、环境安装受理、策略编辑、转换资源 | `NATIVE` | 真实 Agent/SDK/硬件为 `FIELD_PENDING`/`HARDWARE_PENDING` |
| 转换创建/历史/详情/交付/外部发布 | `ConversionCreate.vue`、`ConversionHistory.vue`、`ConversionDetail.vue`、`ExternalPublish.vue`、`ModelDeliveryNative.vue` | 原生创建、证据分层、交付回执与错误；原转换/交付入口保留 | `NATIVE` + `LEGACY_COMPATIBLE` | 真实 OSS/新畅联发布禁止执行 |
| 平台对接/畅联数据/迁移中心/存储管理 | `PlatformIntegration.vue`、`ChangLianData.vue`、`MigrationCenter.vue`、`ExternalMigration.vue`、`StorageManagement.vue` | 原生配置保存/测试/同步/映射/迁移读回/存储来源；原数据查看保留 | `NATIVE` + `LEGACY_COMPATIBLE` | 生产同步与删除禁止执行 |
| AI 算法底座演示入口 | `WorkspaceNavigation.vue` | 独立演示系统，非正常业务路由 | `LEGACY_COMPATIBLE` | 产品决定是否保留 |
| Embedded 宿主挂载清单 | `static/modules/catalog-preview-runtime.js` | 只覆盖已登记页面；未挂载页面不等于通过 | `ADAPTER` / `N/A_PENDING_PRODUCT` | 三宿主同条件与产品裁决 |

>
> - 最新远端/PR Head：`213a75b40`（代码交付 `213a75b40`）。该 SHA 的 **28 个 Workflow 全部 SUCCESS（0 失败）**，含 Release Regression、Remote Training Runtime（真实 CPU）、Training Final Validation Hardening、Frontend Runtime Stabilization 六个 Job（真实训练链 + 报告 UI + 日志/attempt + 质量中心）、AI Annotation Recovery、Changlian Auth、Training Input Integrity 等。
> - **已关闭 14/42**：本轮新增 **G13.1**、**G02.1**。G02.1 由真实隔离后端 Chrome 证据关闭：同一项目 3 素材/1 已标注 → 覆盖率 33%、质量中心分母一致、素材下钻只含本项目真实文件且保留真实 material identity、跨项目素材不计入分母。其余 28 项：G18.1 为**关闭候选**（业务/浏览器/五份证据全通过，截图待人工目视）；G05.2 DEFERRED、RC.2 独立授权阻断；G04.1 维持 `CONTRACT_PASS / REAL_PRETRAINED_FIXTURE_PENDING`。
> - G17.2 证据增强：真实训练链在任务详情「日志与诊断」读取到真实训练日志（含 Ultralytics 输出），并断言 `执行尝试=1`、`重试自=未提供`；Legacy/Embedded 宿主实景仍缺，保持 PARTIAL。
> - **G15.1 托管链进展**：继承第二训练已在托管链真实创建并执行、生成第二版本（`867933606` shard 2），剩余为血缘断言、当前版本删除拒绝与回退回执；链通过后再记录完整 CI 证据（类别顺序/初始化回执仍待补则保持 PARTIAL）。
> - **G19.2 Test 选择器行为**：独立 Test 选择器仍会列出 Train 素材（资格由行/选择与服务端判定处理），不是隐藏式拒绝；非法 Test 拒绝以既有 API 选择测试为准，UI 侧保留负样本排除断言。
> - **G12.2 独立 Vue 差异（待产品裁决）**：真实混合任务在独立 Vue 审核页可显示 `失败 1` 与失败占位，成功候选可经“正式入库已选 → 确认写入正式 GT”单独入库（`gt_committed=1`，失败项不变）；但该页面**没有“结束整批”入口**，提交后任务停留在 `AWAITING_CONFIRMATION`（`unreviewed=0`、`failed=1`），而 Legacy 工作台可用“结束整批并拒绝其余未决候选”落定 `PARTIAL_SUCCESS`。新增操作入口属产品级改动，未擅自实施，待产品/GPT 裁决。
> - **G12.2 部分成功（Legacy 工作台，本地通过，CI 待验）**：真实隔离后端 + 真实 annotation worker；任务含 1 个成功候选与 1 个失败成员，审核台显示 `待处理 1 张 / 失败 1` 与真实失败原因，成功候选可单独入库；结束整批后由真实 worker 落定 `PARTIAL_SUCCESS`，`summary.gt_committed=1`、`summary.failed=1`，失败成员不被当作成功。
> - **G19.2 评测取消（部分）**：真实隔离后端 + Chrome 创建 pending 母模型评测批次，UI「取消批次」→ 二次确认 → 取消回执 `{ok:true,cancelled:1}`，刷新后显示服务端原状态（已取消/取消中）且不再提供二次取消；本地通过（18.4s），**非法 Test 拒绝仍未覆盖**，故不关闭。
> - **PC 布局矩阵（CI 已绿）**：`pc-layout-matrix.spec.mjs` 覆盖 8 条主路由 × 1280×720/1366×768/1440×900/1920×1080 与侧栏收起/展开，断言页面横向溢出 ≤1px、主内容右边界在视口内、侧栏可达且在视口内；本地通过，FRS `49260160330`（`e8716092b`）SUCCESS。该门禁只证明几何，不替代人工视觉验收。
> - **G15.1/G03.1 第二版本与回退（CI 待验）**：真实训练链在首训后再次从该版本继承创建第二训练（断言自动继承基座、无母模型选择、`base_version_id`、PREPARE 的继承计划与真实第二版本 `training_lineage.base_version_id`），随后通过算法库“回退”操作删除当前第二版本、回到第一版本，并核验原操作回执（`rollback_and_delete`、`deleted_version_id`、`current_version_id`）。
> - **G12.4 证据增强（独立 Vue 真实 worker）**：`cleaning-real-worker-receipt.spec.mjs` 新增部分失败与保留确认丢 ACK 两项，本地 5/5、FRS `49254669156` SUCCESS；部分失败只失败损坏素材、保留成功证据并提供重试，重试后仍真实失败不伪造成功；丢 ACK 后刷新核对 done、素材已处理且确认 POST 仅一次。清洗页不在 Embedded 挂载清单，`N/A_BY_DESIGN` 待产品确认。
> - **G03.1 证据增强（CI 待验）**：真实训练链新增版本备注写入/刷新读回，以及“当前版本”普通 DELETE 拒绝与版本仍可读断言；回退需第二版本，仍未覆盖。
> - **G01.1 证据增强**：新增同名不同 provider 独立会话单测（sid/provider 不同，撤销 local 不影响 changlian）；撤权后读/写 401 已有真实浏览器证据。
> - 中央归档绑定增加远端保护：远端结果的 run dir 不在控制端本地时，保留 worker 已记录的 `model_archive`/`best_metrics`，不再用未绑定结果覆盖。
> - G18.1 证据：FRS Artifact `16722064564`（另 `16729989532` 为绿跑）含 `training-report-nonempty-1280x720.png`、`training-detail-restored-1280x720.png` 与五份 verified JSON；`model_archive.best.identity=post_save_rewrite`、epoch=1、SHA/size 与归档一致、`metrics_basis=archived_best_checkpoint_validation`、`metric_source=report`、真实 Test 计数。**当前模型无图像输入能力，本人未能目视截图**；视觉状态保持 `VISUAL_NOT_VERIFIED`，由 GPT/人工凭 Artifact 审计后再关闭。
> - 本轮浏览器链连续捕获三个真实缺陷：采样线程覆盖 summary、final_eval 回调未派发、硬化训练在 strip 后杀进程导致归档代码不执行；最终归档绑定已集中到任务 finalization，覆盖普通、硬化与远端三条路径。
> - Embedded 宿主口径（产品裁决）：原要求三宿主的页面必须三宿主验收；不在 `catalog-preview-runtime.js` 挂载清单不等于通过。明确不属于 Embedded 范围的页面只能标 `N/A_BY_DESIGN` 并给出业务理由与 Legacy 回退，未经产品确认保持 PARTIAL。
> - Legacy 依赖：独立 Vue 仍保留合法历史回退入口（任务完整操作、停止任务原页面、完整训练溯源、完整审核工作台等）；不得删除冒充原生化。
> - 现场/硬件边界：生产、真实 GPU/Agent/OSS/新畅联、BM1688 = `FIELD_PENDING` / `HARDWARE_PENDING`；任务执行安全核心与生产操作维持独立授权。

| 项目 | 当前证据 |
|---|---|
| 唯一开发分支 | `feature/external-algorithm-publishing` |
| VUE-MIGRATION-26 | 进行中。P0-A 训练真值、P0-B checkpoint/归档绑定、P0-C attempt 隔离与 final_eval、G13.1 模板引用/坐标、G18.1 报告绑定与真实浏览器流程已提交；原 42 项分母不变。 |
| VUE-MIGRATION-25 | 交接基线 `df147845`，本地 `e84b7861`（Prompt 模板锁与引用核验）保留。 |
| VUE-MIGRATION-24 | 进行中。24A（报告 best/final 分离、重试 attempt 遥测隔离、0 与缺失语义）、24C（冻结 Test 成员服务端校验）、24G（训练摘要与任务详情操作层级）已提交。原 42 项分母不变。 |
| VUE-MIGRATION-23-CLOSE | 基线 `48dc33bd8c71192617643e39e0b156b46ee95382`，Push 1 成功 1 失败、PR 22 成功、P1Z SKIPPED。当前实测 UI 构建 `82e4fa5fd0f3ee4afc0ff3d5ecd446db3048ad8e`。RC **IN_PROGRESS**。 |
| VUE-MIGRATION-22 | 基线 `4de14de29e7d6563342e43d32ddfce3245148a27`，Push 2 成功 1 失败，PR 22 成功，P1Z 成功。当前 PC 实测构建 `17e3864787243f10572877ccae6c5f2297e2a7b9`。RC **IN_PROGRESS**。 |
| VUE-MIGRATION-21 | 开工远端 `6ce1d770a7286b2e8d45f87237c5b02794c51ab1`，PR 22 成功，Push 5 成功 1 失败，P1Z 通过。原 `bb0de0500cfb3df921c1eee7acac495c8328dd47` 已按原 SHA 正常快进推送。独立 Vue 与 Embedded 本轮离线构建 `34de795664712328a0ecd47e0669a198f3222de9`。精确交付 SHA 的托管结果独立核验，RC **IN_PROGRESS**。 |
| VUE-MIGRATION-20 | 开工本地及远端为 `0006229913b6657edd533acd6d11fc20bf140a9d`。基线 PR 22/22，前端 Push 导航分片 2 为 149 通过、1 失败，P1Z 在该 SHA 成功。独立 Vue 与 Embedded 最新本地离线构建 `d01883a625f5174b2a826f2d4fb626062bcc064e`。交付工作流按包含本台账的精确 SHA 核验。RC **IN_PROGRESS**。 |
| VUE-MIGRATION-19 | 开工本地与远端均为 `975decc280e2d3c60b2acaa80c32cfbc694397bb`。本轮最后一次独立 Vue 离线构建 `5d290cd1fcef2ceb91bae09901973ac87de796ff`。 |
| 已验证代码点 | `bf8da0af0efaa211723cf79f9b2e2b9d117494e7` 的混合任务托管 Job 成功。`ce16acbfcd3a5433c544a0de234274201c765c5a` 增加正式 AI 审核跨页与原回执隔离 Chrome 证据。 |
| 稳定基线 | VERSION `42.24.592`，PR #18 Draft。 |
| 已实施批次 / 在研 | 19A–19E 的验证、逐项状态和证据索引见末节。RC 状态 **IN_PROGRESS**。 |
| CI 证据 | 开工基线 Push 3 成功、3 失败，PR 21 成功、1 失败。基线 P1Z 实际通过。`02975b8d` 的登录 Push/PR 和混合任务 Push 已通过；Linux Chrome 后续失败及修订证据见 19A。精确交付提交的验证以其工作流为准。 |
| 业务与视觉阻断 | Agent、GPU、外部推理、BM1688、真实远端交付为 FIELD_PENDING。任务执行安全核心与生产操作维持独立授权。 |
| 待收口 | 公共与专属母模型完整 Linux 链、核心跨页业务、评测与交付剩余合同、真实角色及三宿主矩阵。每域具体动作见 19B–19E。 |
| 已确认延期 | MLIR 单独续转。母模型评测正式 GT 写入、人工复核、生成指标报告和重试保持现行关闭，历史指标报告保留只读入口 |
| 待裁决 | 正式默认入口切换、生产发布与现场验证单独授权 |

### VUE-MIGRATION-08 · G06–G12 当前增量

| 域 | 本轮证据 | 状态和余项 |
|---|---|---|
| G06 素材库 | 同一隔离项目 Legacy、Embedded、Vue 的 Chrome 双视口；修复 Embedded 筛选图标尺寸。 | PARTIAL。显式选材的过期修订与跨端批量治理待补。 |
| G07 负样本池 | 公共成员选择仅在匹配账号、项目、筛选及素材、GT、池三种修订时恢复。原回执与后端合同定向验证。 | PARTIAL。素材目录入池选择、实际页面增删改逐成员读回、2 万规模与算法池未完成。 |
| G08 图片、ZIP | 最近 50 条镜像有范围说明与完整工作台入口；ZIP 定向及后端小样文件提取通过。 | PARTIAL。标签与用途沿用原弹层，原生替换和图像至 ZIP 端到端未完成。 |
| G09 视频切帧 | 后端验证同原请求与上传身份复用。 | PARTIAL。本轮未验证 Chrome 真实切帧、拒绝及恢复。 |
| G10 人工标注 | 正式提交前必须成功保存待核记录，Chrome 覆盖存储失败无 POST、原保存回执待核和恢复。 | PARTIAL。Chrome 使用 HTTP 替身，实际正式 GT/CAS 回读仍待验证。 |
| G11 AI 创建 | 本轮未改写 AI 创建流程。 | FIELD_PENDING。现场模型与 Worker 暂缺；隔离流程亦待验。 |
| G12 AI 审核与清洗 | 隔离 API 验证草稿冲突、冻结 Revision 过期、选中候选确认后正式 GT。 | PARTIAL。AI 全链路、清洗和真实 Element Plus 弹层键盘组合待验。 |

### P0 训练任务交互回归 · BATCH 01/02

基线为 `80ced0ba7d4987c915c847589c1ae00e92531a0a`，开工时本地、远端一致且工作区干净。以下证据针对训练任务正式入口。

| 功能 | Legacy 结构与触发 | 基线 Vue 差异 | 本批处理 |
|---|---|---|---|
| 任务列表 | `training-task-visibility-runtime.js` 的 `trainingShellHtml`，专页、状态分组及批量栏 | 专页仍在，原生列表使用 v62 游标，分组筛选及部分批量动作仅在完整入口 | 保留独立页面、原生列表及完整入口；分组、算法、优先级与批量动作待继续核对 |
| 新建训练 | `static/app.js` 的 `openTrainingCreateDialog429` 和 `setTrainingWorkbenchStep`，从列表打开三步弹窗 | 列表按钮跳到 `/training/create`，同时呈现全部表单 | 列表就地打开三步 Dialog，复用同一草稿与提交组件，保留历史深链 |
| 任务详情 | `training-recovery-runtime.js` 的 `trainingRecoveryDetailModel` 及详情覆盖层 | URL 任务身份仍在，渲染为右侧 Drawer | 保留任务深链与 v62 请求，恢复覆盖式 Dialog 和四个标签 |
| 训练曲线 | 详情的曲线标签读取带历史的任务快照 | Vue 只在独立报告展示图表 | 详情曲线标签复用 Vue 图表和报告读取；活动任务实时曲线继续核对 |
| 日志 | 同一详情的「日志与诊断」标签，以任务 ID 读文本 | Drawer 中堆叠日志和技术诊断 | 恢复专属标签，保留日志刷新、上次成功结果和失败诊断 |
| 训练报告 | `trainingReportCore425` 在单独的 `modal('训练报告')` 读取报告 | 列表与详情跳到报告路由 | 列表、详情均就地打开独立报告，关闭后恢复原上下文；其他入口及历史深链继续核对 |
| 素材选择 | `openTrainMaterialPickerV3` 使用独立选择层，角色分开 | Vue 已有 `TrainingMaterials` 和独立弹窗 | 继续复用选择器、冻结和排除回执，将弹层挂载到正文并保留原角色 |
| 失败恢复 | 覆盖层从恢复证据决定可否执行，按原任务回读 | Vue 已复用任务恢复 Owner，诊断在 Drawer 下方 | 保留授权、确认、Checkpoint 证据和原任务核验，切回对应标签 |

本批 Chrome 定向用例 `native training: overlay`、`model initialization follows the current training task`、`native training tasks preserve cursor, detail identity and cancellation truth`、`training detail retains previous logs and distinguishes evidence from recovery permission` 共 4 项通过，使用隔离 HTTP 替身。类型检查与独立 SPA 构建通过。截图在 `test-results/training-architecture-batch02`，覆盖创建三步，第三步为 390×844。Legacy 同条件截图、活动任务曲线与完整批量操作尚待验收。

### P0 训练任务交互回归 · BATCH 03

详情仍由 v62 正式任务读取负责状态。活动详情在浏览器可见时定向刷新当前任务，关闭、身份变化或卸载时清除计时和读请求。曲线、资源采样补用 Legacy 已在用的单任务 GET 历史投影，核对任务及可用项目身份；历史报告仍走 v44 正式读取。报告关闭后保留详情选中标签，从报告回读初始化回执会定位到同任务的「数据与配置」。未修改后端路由、恢复资格和幂等。隔离 Chrome 三项通过，覆盖活动曲线、资源、日志与诊断、报告返回、同任务回执跳转和授权恢复。类型检查及构建通过。BATCH 02 远端已核验为 `e263fe55cc0c2ef16e5b052d357f5e794ae4ec23`，准确 SHA 首查尚无 Run。

### P0 训练任务交互回归 · BATCH 04

同一隔离 FastAPI、同账号项目、同算法元数据和 DPR 1，Chrome 在 1440×900 与 390×844 对照 Legacy/Vue 列表和创建三步。两端共用训练资源、设备与建议替身。视觉审查发现 Vue 弹窗在左上，已修正为居中并实测边界，限制正文高度独立滚动。设备和训练模式归入第二步，第三步集中展示方案与已知素材证据，取消及下一步可从底部触达。补充的 Vue 详情、曲线、日志、报告及跨页素材选择截图来自单独的 HTTP 替身。定向 Chrome 三项通过，增加素材选择器截图断言后单独复跑创建用例通过；类型检查和 SPA 构建通过。

证据包 `test-results/training-architecture-evidence.zip`，SHA256 `48EFD790E435217DB3677CB3B225C149480F78656497CC449365ACAA96709CD6`。资料包含配对截图及接口采样记录，以及标记为替身的详情/报告和素材测试截图。Legacy 详情与报告的配对证据见下段。BATCH 03 远端为 `0cefd1423f16233b789f4eeb0e1d258e6c1b2ebc`，首查前端 CI 进行中。 [BATCH 03 CI](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48728328434)

#### 详情与报告的同条件补验

使用同一项目、同一训练任务身份和相同曲线/日志/报告 HTTP 替身，在 1440×900 和 390×844 取证 Legacy 与 Vue 的详情、日志、报告，Chrome 实际渲染并查看。对照后为 Vue 摘要补齐始终可见的任务 ID、服务端提供的终态进度，以及明确标注为「已读取曲线最高」的 Val mAP50 与 Epoch。证据 `test-results/training-architecture-history-evidence.zip`，SHA256 `65F2B2BA7B5CB2B766D29BB9206F4F5106AED5D3F60D32204889E90165DEFF70`。三项 Chrome 定向用例通过，含任务游标与身份、常用视口提交状态、详情与报告层叠。该隔离测试不包含真实训练。BATCH 04 样式提交 `76c1eb40a148acd7333c315cecf9ae5e5d1ff992` 已推送，准确 SHA 首查尚未返回 Run。

### P0 训练任务 · BATCH 05A

开工本地与远端均为 `4a7efa1af914ce921146ee595d6b1e6254f73701`，包含 `e263fe55`、`0cefd142`、`76c1eb40`、`4a7efa1a`，工作区干净。Push Run 48729883993 前端测试在 `native-training-report.spec.ts:59` 未找到「查看模型初始化回执」链接。恢复同项目、同报告任务的实际可导航链接，普通点击打开原任务的「数据与配置」。报告 ID 与页签存入当前列表路由，刷新恢复报告与评测，关闭保留列表和详情上下文。列表初次读取单独显示状态，成功空结果才显示空态和 0 条，失败保留已读结果，筛选、分页期间避免遮罩和误选。现有读取取消及请求期限合同继续复用。 [失败 Job](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48729883993/job/149796542276)

类型检查、独立 SPA 构建和三项隔离 Chrome 用例通过，包含原 CI 失败用例。空态截图见 `test-results/batch05a`，使用 HTTP 替身。全量分组、筛选及批量操作在后续 BATCH 05B，优先级及报告字段验收在 BATCH 05C。

### P0 训练任务 · BATCH 05B

状态组复用 Legacy 的分类规则，从项目正式 jobs 摘要计算六组数量，排除独立准备任务，区别于当前页条数。列的现有 v62 游标入口仍可访问，组合筛选以完整摘要应用算法 ID、实际优先级和搜索，在筛选后再分页。切换分组清除旧游标，重置返回默认列表。窄屏取消右列固定，让状态和 ID 同时可见，表格内部滚动。

Legacy 批量选择跨页保留；其暂停、继续和停止调用正式单项 Owner，只有删除有正式批量接口。Vue 批量操作逐项读取 v62 确认资格，再在原项目和操作者的会话台账记录原任务身份、状态及结果。每项只发一次，服务端目标状态单独回读，失败和待核验分别保留；刷新只核验原任务。沿用 v48 暂停/继续与原生 v62 停止、批量删除合同，保留「完整训练任务工作台」。该实现提供逐项回执，无跨任务原子事务；若需跨设备共享批次或服务端动作级幂等，需独立后端批次契约。

独立 SPA、类型检查、59 项 Legacy Node 定向用例、4 项 Chrome 定向用例通过。隔离 Chrome 覆盖分组计数、跨页组合筛选、空态、失败保留、跨页选择、暂停部分成功、继续完全失败和成功、停止回执未知及刷新只查证。Legacy/Vue 使用同隔离后端和相同 HTTP 任务替身在 1440×900 与 390×844 核对，已查看手机列表与批量回执。证据包 `test-results/batch05b-evidence.zip`，SHA256 `45C68B02E8579C4FB68E8A1096BF4CF4DD208075CF8A6A461D9E81FAB41683BE`。05A 远端首查未返回 CI Run。
### P0 训练任务 · BATCH 05C

保留原任务草稿的默认优先级 50、范围 1–999 和正式创建 `queue_priority`，把输入移出折叠区并在确认摘要展示。仅扩展 v62 和 Legacy jobs 摘要的只读优先级投影，读取持久 TaskRecord，未改写排队、创建或调度。现有真实隔离后端的任务、报告和初始化回执 GET 均核对，Chrome 读取隔离登记任务的优先级 50。定向 pytest 将 TaskRecord 设为 37，核对 v62 列表、详情及摘要一致。HTTP 替身另验证从表单默认 50 改到 37、确认摘要、单次实际 POST Payload 和用原 Task ID 回读。隔离环境未执行真实训练。

报告保留概况、Precision、Recall、mAP50、mAP50-95、最佳 Epoch、曲线、角色分布和版本溯源。Val、独立 Test、已存版本指标和已读取曲线观测分开；零值保留，缺失显示未提供。补齐正式版本登记产物摘要和按需 Checkpoint 只读取证，异常样本仍进入原独立评测 Owner。详情明确分开任务提交配置和已记录执行信息。原报告、产物和任务身份的回退入口保留。

本地验证包括类型检查、独立 SPA 构建、5 项定向 Chrome、详情最终版复跑、1 项定向 pytest 及 Node 24 的 8 项生命周期与日志用例。证据包 `test-results/batch05c-evidence.zip`，SHA256 `C3A5BEB274F605FD8A2EB129ACB0ACC86764467EB71AA92AC3215ABE06BCC597`，含 05A 空态、Legacy/Vue 同条件优先级对照、Vue 替身优先级回执及真实隔离报告/初始化回执截图。主模型已查看。05A `832003bf8491119ed503135dec0483b8a597ee71` 与 05B `0b4457a3321e991c87ecc45fad6cddc5b7967dd0` 已推送，首查均未返回 Run。现场 Worker 执行、Checkpoint 恢复、跨角色权限与真实超时场景仍待核验。
### VUE-UX-DESIGN-03 · CI 基线修复

开工核对本地、远端均为 `bc819fcfe58382105c4aa6f9ca65630067d8065f`，工作区干净。基线 Push 和 PR 均已完成且失败。PR 的 Chrome 日志确认芯片原生选择器重绘后为不可见，原 Run 未上传 Trace 与截图，附件仅保留在 GitHub Runner。已在隔离环境取得同流程修复前 Trace，并核对修复后可见控件、截图和 Trace。平台对接父壳保持同项目中的厂商面板，由发布模块保留开合状态。保存、失败、恢复与平台重绘均复用原接口和映射回执。测试操作带名称的可见原生选择器，保留三次写入尝试、草稿、版本与既有远端映射断言。原五项 Chrome 测试与 51 项相关 Node 测试通过。PR 工作流改用测试输出路径并保留截图和 Trace，以供新 Run 取证。 [基线 PR Job](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48713112660/job/149741021152)

基线 Push 还暴露两个前端测试不匹配。畅联云只读测试补充公共 Shell 的版本接口夹具，转换测试改用算法名称的真实链接。两项定向 Chrome 替身测试通过。所有取证不调用外部发布、线上存储或真实算力。证据位于 `test-results/vue-design03-publish-before/`、`test-results/vue-design03-publish-after/` 与 `test-results/vue-design03-ci-regressions/`。本段首个提交为修复实现。 [基线 Push Job](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48713103558/job/149741092948)

证据归档 `test-results/vue-design03-vendor-evidence.zip`，含原流程本地 Trace、修复后 5 项 Trace 和发布映射截图。SHA256 `81D63BEB1EB71CE6FBBBCD4720FC0D3CA148606262C51EAA225B999A502E68D8`。

### VUE-DESIGN-03A · 全局导航与基础控件

侧栏统一背景与页脚、降低选中边界对比、保留主色指示线，行箭头跟随当前、悬浮和键盘焦点。顶栏让项目选择优先，版本与账号改为轻量信息，刷新/退出名称保留。窄屏采用显式菜单触发与两列分组，当前路由、权限、顺序和所有 16 个导航目标沿用原合同。进入沉浸式工作台继续使用原非粘性顶栏。侧栏变宽和展开图标使用现有变动时间及减少动态效果变量。

控件核对按已有 Token 与 Element Plus 入口进行。Button、Select、Cascader、Dropdown、Popover、Tooltip 沿用原键盘和浮层。DatePicker、Dialog、Drawer、MessageBox 沿用既有定位和局部滚动，新增 MessageBox 关闭与分页项的显式焦点。Table、Tag、Badge、Empty、Loading、Alert 都沿用当前数据和反馈语义。本次隔离实测覆盖项目选择长名称、导航 Hover、展开折叠、键盘回焦和沉浸式深链；其余控件组合及全部角色逐项实测待补。

`vue-shell-visual.spec.mjs` 使用同一隔离 FastAPI、项目、Chrome 会话、DPR 1 与相同字体加载条件。在 1366×768、1440×900、1920×1080 与 390×844 取得 Legacy、基线 `bc819fcf` Vue 和候选 Vue 的 67 张截图。桌面三个窗口取正常、悬浮、键盘、分组关闭、整个侧栏收起，补充长项目名称、项目切换与手机菜单。Legacy 在该角色没有可见项目选择器，通过其既有首选项目读取进入同一第二项目以作画面对比。主模型已查看 Legacy、基线、候选及窄屏。归档 `test-results/vue-design03-navigation-evidence.zip`，SHA256 `F56670A7B172289E218183EC1C3F609D98B80FD10B04DEE5410A53E4FA619816`。该段引入提交对应导航实现。

### VUE-DESIGN-03B · 母模型详情与训练摘要首批

母模型详情加宽桌面可读区，文件与来源元数据用对齐布局，SHA 作为独立技术信息，保留既有独立的安全核验及公共资格。按原始 ID 或名称筛选时显示当前匹配数及已读取类别数。训练资源摘要把名值对对齐，保留基座、Train/Val/Test、标签与实际执行证据的原字段。没有改动任务、训练数据、模型资格、正式标签和回执合同。该段引入提交对应首批实现。

真实隔离 FastAPI 的 `/api/v63/base-models/assets` 提供测试登记资产元数据。使用同一会话、同一夹具在 1440×900 和 390×844 比较修改前后，校验仍显示待校验，查询原始 ID 1 得到原类别和匹配 1/4。主模型已看对照和手机结果。另有四项定向 Chrome 替身验证，覆盖母模型校验与资格区分、首次外部算法、历史 Train 和冻结范围回执。类型检查、前端构建通过。证据包 `test-results/vue-design03b-training-evidence.zip`，SHA256 `EACD82C1AC19482A7D8745F47C344580236223165283EDA7DE61BA432697CAF4`。其中训练页为替身，资产读取使用正式隔离 API，未验证实际模型、训练执行或硬件。03B 剩余视觉场景及 03C–03F 尚待逐批取证。

## 产品目标与资料归属

畅联云面向工业视觉算法团队，覆盖素材、标注、训练、评测、转换和模型交付。独立 Vue SPA `/app/` 最终应能完整承接所有正式业务及深链接。Legacy `/` 是迁移基准与回退入口，Legacy 内嵌 Vue 还需独立验证宿主挂载、卸载、状态与样式。原生业务使用 Vue Router、Pinia、Element Plus 和现有正式 API，不以 iframe、Legacy DOM、整包旧脚本、跳转或 mock 作为全量交付。待 E1–E8 和人工验收通过后准备可逆切换，生产发布、合并与回退执行遵守单独授权。

本文件是 Vue 专项的唯一实时进度台账。[产品需求与当前状态](PRODUCT_REQUIREMENTS_AND_CURRENT_STATE.md) 管理全平台需求，[既有功能保留](EXISTING_FEATURE_PRESERVATION.md) 记录入口差异，[既有 Vue 台账](VUE_PRODUCT_LEDGER_20261129.md) 与 [M0 功能/API 矩阵](VUE_M0_FUNCTION_API_MATRIX_20261118.md) 提供历史定位。

- [R21 累计独立审计原件](../archive/VUE_UI_UX_全量独立审计总报告_R21.md)。首标题为 R16，R21 在 3857–4503 行。SHA256 `3974EE9D21F8F99BB3F2382C1D4AE68C840CE31152D190A8E4FC415F9DE5FC74`。
- [R21 实施总指令原件](../archive/CODEX_VUE_FULL_MIGRATION_R21_正式实施总指令.md)。归档文件名将下载名中的百分号编码还原为中文。SHA256 `3258D020A32B0C73FED96C82DA435867F5298FCFE9C82744DF56FCF246E90BCB`。其中新建 Vue 分支及新 PR 的安排已被最新启动要求覆盖。所有专项提交放在长期开发分支。

## 正式需求与安全红线

- 保留菜单名、顺序、角色与动作路径。算法库保持卡片，素材库保留正式人工标注，AI 审核保留三栏与批量正式 GT 入库。覆盖新增、编辑、删除、审核、取消、导出、隐藏入口、快捷键、权限、网络失败、部分成功、未知回执与刷新恢复。
- 按 R21 G01–G24、C01–C36、OF01–OF20、UX01–UX12、V01–V12 实施和验收。使用明晰的视觉层级、密集但可读的表格、图片操作优先的专业工作台、有限毛玻璃及统一浮层。覆盖常见桌面、窄窗、长内容、高缩放、键盘、焦点、对比度、减少动态效果、加载与真实错误。
- 保持项目、账号与 provider、权限、版本、任务和操作身份。读请求使用既有取消与 scope，写请求冻结确认范围与身份，未知时查询原回执。使用原 API、HTTP/业务错误码、幂等和服务端权威读回。不得持久化凭据。
- 仅正式 AnnotationRepository 写 GT，候选、预测、草稿、已确认负样本和未标注分开。保持 CandidateStore、草稿与审核 CAS、批量回执及引用保护。冻结 SEL 跨页集合与 PREPARE 消费一致。公共负样本池仅 Train，历史 Train 终身禁止进入同算法独立 Test，含 SHA 别名，冻结 Test 不回流。保留退役与真实素材/存储字节保护。
- 首训使用合格公共母模型或合法算法专属 PT，已有版本继承合法正式指针。保留模型 SHA、类别原始 ID、输出名、TransferPlan、实际初始化回执、参数默认值、Train/Val/Test 分离及首次纯负样本限制。任务安全仍由现有 Repo/Scheduler/Agent/Supervisor/Worker 的 attempt、lease、fencing、CAS、可信停止和不可变 Payload 负责。
- SQLite 为正式业务 Owner，PG 仅既有读取投影。转换复用正式 Manifest、Artifact、输入输出绑定、补充验证、ONNX/BModel 续验、真实图片晋升、OSS 与新畅联回执。编译、数值、检测、质量准入、硬件与交付各自举证，缺少硬件证据保持 FIELD_PENDING。

## 设计系统与决策

实际 token 取自 `frontend/src/styles/workspace-tokens.css`，Element Plus 映射与 `workspace-controls.css` 同步使用。既有 [前端设计规范](../FRONTEND_DESIGN_SYSTEM.md) 提供组件语义参考，数值以实际源文件为准。

### VUE-UX-ACTION-HIERARCHY-01

页级操作通常只有一个 Primary，配对的次操作用 Secondary，独立动作按上下文用 Tertiary。常用的对象动作保留直达，详情使用对象名称链接，说明、按范围刷新的控件和原工作台入口用文本或 Ghost。对象的低频动作进入 `OverflowActionMenu`，菜单使用既有 Element Plus 浮层、键盘导航和回焦，图标与可访问名称一致。危险项在菜单中独立分组并复用原确认或回执。批量动作随符合条件的选择出现，已发请求的核对入口独立于临时选择。共享 Status 继续按服务端含义显示。以下频率是根据操作在工作流中的位置估计，当前没有使用遥测。

| 模块 | 原主要入口 | 操作频率及重要性 | 去向、状态及功能保留 |
|---|---|---|---|
| 算法库 | 训练、详情、报告、更多、完整管理、查询、两处刷新 | 训练与新增高；详情中；报告与管理按需 | 训练直达，名称进入独立详情。报告、编辑和删除在更多，删除仍经原流程。完整管理保留 Legacy 链接，刷新统一到页头。已整改 |
| 训练任务 | 新建、查询、刷新、详情、训练报告、批量删除 | 新建与读取高；终态选中后按需删除 | 新建 Primary，查询 Secondary，列表刷新减重，报告保留在行菜单及详情，批量条随选择。已整改 |
| 素材库 | 上传、标注、ZIP、AI、目录、负样本池、治理、刷新 | 上传和查阅高；分类、治理按需 | 上传保留主操作。标注、ZIP、AI 降权。治理工作台、安全审核、标签与算法负样本池归入更多，正式链接保留。已整改 |
| 公共负样本池 | 分类、查询、加入、替换、移出、待核回执 | 查阅高；写操作仅选中后，回执低频但关键 | 保留侧栏筛选及类别管理，批量加入/替换/移出按选择出现，核验原操作独立。已整改 |
| 视频切帧 | 创建、刷新、详情、停止、核对原请求 | 创建及详情高；停止与核验关键 | 刷新任务降权，原详情、停止与恢复保留。已调整 |
| 自动标注 | 创建、清洗、查询、刷新、进度、继续、审核 | 创建、看进度、审核高；继续受状态限制 | 保留创建、进度和审核入口，继续在原详情可达，查询/刷新降权。已整改 |
| 人工标注 | 完整工作台、标签、查询、上一张/下一张、保存 | 画布操作与保存高 | 保留现有工作台分组和模式，原入口已核对 |
| 标签管理 | 目录、统一、审计、查询、新增、删改 | 目录与查询高；统一/删除低频但关键 | 目录选择/查询与新增使用不同强调程度，统一及删除保留。已调整 |
| 母模型管理 | 上传、资产、环境、清单、安装、复制 | 浏览高；变更与安装按需 | 区分各刷新范围，历史补齐及复制降权，原安装流程保留。已调整 |
| 母模型评测 | 新建、刷新、切图、取消、导出 | 切图与看结果高；导出及取消按需 | CSV 降权，危险取消独立显示，既有画布操作保留。已调整 |
| 模型转换 | 创建、重试原请求、预检、取消、核验 | 创建和详情高；重试与核验关键 | 保留唯一创建主动作及原确认，原入口已核对 |
| 转换日志 | 查询记录、刷新记录、详情刷新、刷新日志 | 查询中；日志按需 | 查询 Secondary，记录与日志按真实范围使用 Ghost。已调整 |
| 算力与节点 | 节点刷新、连接测试、编辑、增删、轮换 | 查看高；变更、轮换低频但关键 | 突出新增，读取降权。原作用域、权限、确认与回执保留。已调整 |
| AI 辅助配置 | 新增、原配置、刷新、保存、删除 | 新增/保存高；原配置与诊断按需 | 新增保留 Primary，原入口转链接，刷新只指向视觉模型。已调整 |
| 存储管理 | 新增、读取、导入、探测、引用、删除 | 新增及浏览高；探测及删除关键 | 新增保留 Primary，分区刷新分开，存储源刷新降权。已调整 |
| 平台对接 | 同步、编辑配置、核验、日志与对账 | 按流程保存/同步为主；日志和回执按需 | 配置、日志及对账刷新降权并区分作用域，业务动作保留。已调整 |
| 畅联云数据 | 读取云端、同步设置、重试、复制 | 读云端高；复制与重试按需 | 整体读失败提供明确重载，复制和局部读取降权。已调整 |
| 其他迁移模块 | 总览、质量中心、上传任务、ZIP、交付、迁移 | 各模块任务级操作按需，确认和回执关键 | 核对各入口与分区负责人。当前阶段维持各工作流，剩余逐页回归按迁移矩阵 |

ACTION-01、ACTION-03 使用现有 `?algorithm=` 深链接作为独立详情，保留列表筛选、分页和版本相关的回链。详情承接基本信息、模型版本、已有训练报告与版本历史。菜单触发只占一个图标位，名称链接和训练不会触发整卡交互。ACTION-02 清册及 ACTION-04/05 的具体改动见上表。ACTION-06 报告分别登记真实隔离浏览器和替身测试，完整上线验收待补。

ACTION-01 通过 `vue-algorithm-library-visual.spec.mjs` 与 `vue-algorithm-receipt.spec.mjs` 的真实隔离 FastAPI/Chrome 定向验证。1366×768、1440×900、1920×1080 的卡片、名称键盘导航、独立详情、更多、报告及空版本都有截图。无训练资格与失败状态仅由明确标注的只读替身提供。版本详情、转换入口、版本备注和丢失回执恢复另有定向替身测试。主模型已查看三档截图。最终证据 `test-results/vue-action-01-final-algorithm.zip`，SHA256 `7A10AA98382765AFB5F0AE545B18794530DE5D86DE2EF308E3FB951B334D3745`。本记录引入提交对应 ACTION-01/03，表中其他实现以 ACTION-04/05 后续提交及取证记录为准。

ACTION-04 使用真实隔离 FastAPI 验证训练任务、素材库、公共负样本池、AI 标注任务与视频切帧。训练列表的终态记录来自隔离仓库夹具，未调用训练执行器。公共负样本池使用照片与正式隔离查询，选中才显示批量栏、移出沿用确认。素材空状态收起选择栏，选中后显示排除及清除，键盘打开治理工作台保留同项目身份。AI 与视频的正式隔离列表为空，仅作为页面操作层级与原列表读取的证据。主模型已经查看上述截图。证据 `test-results/vue-action-hierarchy-representative.zip`，SHA256 `B276020EACD551878E4841EE418C1B87C05B47AE8BC92F9881E880E9400B019A`，另有 `vue-action04-training.zip` 与 `vue-action04-negative-pool.zip`。素材四项定向替身回归通过，包括实际选择、跨页状态、详情和恢复。该段引入提交对应 ACTION-04。

ACTION-05 调整母模型管理与评测、标签、转换日志、节点、AI 辅助配置、存储、平台对接、畅联云数据的操作层级。母模型资产、评测、畅联云记录、标签目录和平台对接五项定向 Chrome 替身测试通过。ACTION-06 的真实 Shell 比对与工作区重载通过，前端构建、离线资源检查、`vue-tsc` 和定向回归通过。真实业务证据限于各记录列出的隔离数据和操作，其他迁移页面的角色组合、真实设备及生产验收继续待核。该段引入提交对应 ACTION-05。

ACTION 的 Git HTTPS 传输超时后，通过 GitHub Git 数据 API 核对并上传相同的 Git 对象，使用非强制快进更新。三个提交的原 SHA 保留。精确 SHA `bfde9cc95800f9d3949d953a48ac7c4cf2edf5d1` 的失败 Job 只涉及静态测试断言及其产物依赖。训练初始化原接口仍由服务端计算，静态测试核对框架是 payload 字段，并验证实际传入的生效模型与框架。AI 的续跑依然只在业务允许时从详情发起，测试核对详情按钮及方法的两层权威准入。两份定向测试共 9 项通过。[GitHub Actions Job](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48706166438/job/149718000225)

### VUE-UX-PRODUCT-DESIGN-02 外部参考与首批落地

2026-12-11 按指定优先级实际打开 Semi Design、Ant Design Pro、Linear、Vercel、shadcn/ui 与 SaaSUI。Vercel Dashboard 重定向至登入页面，部署和运行日志参考其公开官方文档。参考组件、实际 URL、截图日期、访问限制、平台的模块映射和设计决定见 [参考档案](ui-ux-reference/navigation-reference.md)。继续使用既有 Vue、Element Plus 和项目 Token。

首批将 Semi 的可移除标签和 Linear 的已应用筛选提示落到正式素材库，维持原数据集和文件浏览身份。根据 Ant Design Pro 的表单与结果分区，把筛选标签置于查询与结果之间。删除某条件时仅用上次已应用的其他条件读取，键盘焦点回到搜索框，结果由原 v61 GET 更新。

实际 Chrome 用同一套数据集夹具比较 `project-comparison` 的 1440×900 前后图，比较的是标签和工具栏，图片为替身。另有真实隔离 FastAPI 的 `vue-material-filter-visual.spec.mjs`，确认移除名称条件后标签仍留在原请求、URL 与界面，并按键盘顺序回焦。两项素材定向替身测试、前端构建和类型检查通过。证据包 `test-results/vue-product-design-02.zip` SHA256 `E71383B2C0C486997C042E6E4FE0A3C6E00B55FD48BE3B4E966C888BEC54A836`，包括外部参考、同条件前后截图和真实隔离截图。现有 CI 设计证据阶段纳入这个定向测试。该条引入提交对应此批，其他模块的参考规则随各自代码批次实施。

| 范围 | 基线与决策 |
|---|---|
| 色彩与字体 | 页面 #F6F7FA，白色面板，边线 #DEE4ED，正文 #172033，辅助 #596579，主色 #2563EB。成功、警告、错误配文字。Inter / 微软雅黑 / Noto Sans CJK SC / 系统回退，12/14/21px 基线，行高 1.5 |
| 布局与留白 | 4px 步长，16–24px 页边距，8px 控件/面板圆角、16px 弹层圆角、34px 控件、16px 图标。训练分步、表格工具栏对齐，三栏只在专业操作所需处使用，各区根据内容定高 |
| 毛玻璃与动效 | 既有 92% 白色与 4px blur 令牌用于浮层，下方正文、图片、画布保持清晰。需验实色回退。140/200ms 与 reduced-motion，控件状态变化优先 |
| 公共控件及浮层 | Element Plus 与既有共享组件。下拉支持搜索、长项、禁用原因、键盘、定位与回焦。弹窗与抽屉遵循任务上下文，顶部和底部稳定，正文局部滚动，Escape 作用于顶层，提交未知时保留身份 |
| 表格、图库和工作台 | 紧凑表格与局部横滚，重要值可复制。图库懒加载、稳定分页和跨页选择。Annotorious/Panzoom 复用同一坐标与快捷键，AI 审核分开候选/预测/GT，图表复用 ECharts |
| 响应式与可访问性 | 1366×768、1440×900、1920×1080 及 R21 视口与缩放矩阵。长中文、文件名、SHA、嵌套弹层不得遮住操作。焦点可见、回焦、语义标签、实际背景对比、320px 常规内容可重排，二维工作台局部滚动 |
| 视觉基准 | 现有 token 与历史截图用于定位。当前 SHA 上的同夹具 Legacy/SPA/Embedded 基准待录入，每幅图关联入口、窗口、DPR、状态和 CI Artifact |

## G01–G24 迁移矩阵

SPA 路由基于 `frontend/src/app/main.ts`，表内省略 `/app/#/projects/:projectId`。Legacy 列为产品入口，子动作和 Embedded 仍须逐项验真。以下为起始 SHA 的发现索引，默认迁移 PARTIAL、UI/UX 与测试待验证、实现 SHA 待逐动作记录。API/Owner 列用于定位正式模块，具体动词、权限及回执应在该动作验收时登记。

| 域与审计证据 | Legacy 入口 | SPA 当前入口 | API / Owner | 差异或下一项 |
|---|---|---|---|---|
| G01 · R20 H/S | 登录、项目、主导航 | 工作区壳与项目路由 | `/api/auth/session`、`/api/projects`、会话 Owner | 非 JSON 响应、账号切换、撤权及错误恢复 |
| G02 · R10 SA / R17 | 总览、质量中心 | `/overview`、`/quality` | v53 快照、任务摘要、素材质量 | 智能审计及指标钻取 |
| G03 · R10 LC | 算法库 | `/algorithms` | v12 Algorithm Catalog | 各版本治理与正式回执 |
| G04 · R13 M/D/E、R16 | 训练环境、母模型管理 | `/nodes/environments` 同路由四个页签 | `/api/v63/base-models/assets`、`/public-eligibility`、原扫描/登记/安装 Owner | 15B 隔离 API 验原安装受理，跨 provider 拒绝，浏览器夹具验跨刷新查证。隔离扫描以临时目录验正式 Owner。扫描登记完整 Chrome 及现场 Agent 待验。 |
| G05 · R16 E、R19 | 母模型评测 | `/quality/mother-model-evaluations?batch=…` | v62 母模型评测、冻结图片、评测任务与结果 Owner | PARTIAL，原生创建、历史、同图分页对照与结果读取已接通。真实浏览器与评测 Worker 联动待验 |
| G06 · R12、R17 | 素材库 | `/materials` | v61 素材列表与治理预检、现有 SEL | 15A 真隔离浏览器验五张上传身份、返回原范围和原删除预检。部分删除精确余二。数据集归属沿用 14F 证据。大规模冻结消费及全状态视觉待核。 |
| G07 · R14 N、R15 N | 公共负样本池 | `/materials/negative-pool` 预检与影响确认 | v61 `members/preflight`、`members`、`operations/{operation_id}`、分类事务及 AnnotationRepository | 15A/B 真实写后读回算法成员、原分类请求及 100/300 分类。停用后保留多分类关联。大型图库权限变体、全宿主配对待验。 |
| G08 · R10 Z | 上传、ZIP 导入 | `/materials/upload`、`/materials/zip`、`/materials/tasks` | Uppy、v55 原上传回执、v19 签名影响及素材入库 Owner | 15B 实测逐图用途、改范围或修订需重签、正式素材和负样本精确读回。尚需补未提交草稿跨刷新及入队后冲突的重新核验入口。 |
| G09 · R11 VD | 视频切帧 | `/video-tasks` | v33 切帧/暂存任务 | 15D 用隔离本地 Worker 与生成的小型 AVI 真实切帧。Legacy/原生预览、勾选四张、排除一张、确认及原回执通过。三种取样全部异常态与权限待验。 |
| G10 · R12、R17 | 素材库人工标注 | `/materials/annotate` | AnnotationRepository、Annotorious | 15D 实读人员与头盔两框、边缘、撤销、重做及 Ctrl+S，并重新打开。既有数据集队列权限沿用。批量队列、跨 Tab 冲突和角色组合仍待验。 |
| G11 · R10 A | 自动标注创建 | `/ai/create` | AI 预标注与冻结素材选择 | 参考图、模型 Prompt、回执 本轮未追加正式 AI 创建写入验收。 |
| G12 · R10 CL、R19 | AI 任务、审核、清洗 | `/ai/tasks`、`/ai/tasks/:taskId/review`、`/ai/cleaning` | CandidateStore、v60 审核、正式 GT | 15D 隔离候选 CAS、选中正式 GT 和本地围栏清洗 Worker 定向通过。浏览器清洗排除与原计划为 HTTP 夹具。角色、候选多页和真实外部推理待验。 |
| G13 · R11 AM、R20 F | AI 辅助配置 | `/ai-configuration` | v35、SecretStore、Prompt | 15F 隔离 Chrome 保存、刷新、编辑读回、凭据不可见、删除保护及停用。真实模型连接、坐标诊断、模板业务和角色组合待验。 |
| G14 · R11 LG | 标签管理 | `/labels` | 标签目录、引用审计与 GT 修复 | 批量影响范围及修复回执 |
| G15 · R12–R16、R19 | 训练创建 | `/training/create`、`/training-presets` | TrainReq、SEL、TransferPlan、训练预设 | 15A 选材页外总数与完整工作台深链通过。15E 无历史时拒绝恢复非法基座的草稿通过夹具。有效草稿整链、正式初始化与角色组合待验。 |
| G16 · R14 H、R16 H | 迭代训练、历史 Train | `/training/create` 及算法版本入口 | 正式版本、Train Snapshot、PREPARE | 15E 夹具验精确历史 Train 重新核对、冻结引用提交与外部历史只读基座。真实 Chrome 到 PREPARE 和历史权限待验。 |
| G17 · R12、R17 | 训练任务 | `/training/tasks` 详情及报告深链 | TaskRepository、状态与任务摘要、`/api/v62/projects/{project_id}/tasks/{task_id}/model-initialization` | 初始化回执已接入，区分计划与已核验执行；有界历史、ETA、暂停恢复继续核对 |
| G18 · R12、R17 | 训练与版本报告 | `/training/reports/:jobId`、版本 `/report` | 报告、Artifact、评测读模型 | 15C 主报告与独立评测、Val/Test 深链通过夹具。真实完成/缺失报告与 best/final 对照仍需配对取证。 |
| G19 · R9、R17 | 算法评测、场景实测 | `/scenario-validation`、报告内评测 | 部署场景实测、独立评测 Owner | 15C 冻结 Test 身份、已有版本选择和打开评测回归夹具通过。真实执行、离线历史恢复及全权限待验。 |
| G20 · R15 H、R16 H | 在线反馈、难样本 | 场景实测和训练入口关联 | v64 困难样本、在线反馈 Owner | 服务端隔离测试通过原候选、采纳及进入冻结训练溯源。真实 Chrome 来源版本、部分采纳及独立 Test 的组合待验。 |
| G21 · R16 H、R20 C | 转换创建、历史、验证与交付 | `/conversions/new`、`/conversions/:jobId`、版本转换/交付 | v39、MODEL_CONVERSION、Manifest、Artifact | 15C 历史抽屉、验证、分发及证据按需呈现。HTTP 夹具复验旧链接、原案恢复和 SHA。实际质量准入、交付回执和硬件保持待现场。 |
| G22 · R9、R20 P | 畅联云数据、平台对接、迁移 | `/changlian-data`、`/external-publish`、`/platform-integration`、`/migration-center` | v63/v64 对接、发布、迁移 | 15C 四分区与旧深链、配置保存及回滚夹具通过。正式对账字典、多租户权限及远端写查证待验。 |
| G23 · R9、R20 F | 存储管理 | `/storage` | v61 Storage Sources | 15C 保留扫描、导入质量与索引确认，HTTP 夹具验证原请求。正式未知凭据、引用变动与物理回收保持待验。 |
| G24 · R9、R17 | 算力与节点、转换环境 | `/nodes`、`/nodes/environments`、`/conversion-environment` | v63 Service Nodes、v39 环境及厂商芯片字典 | 15B 安装受理可按原操作查证。Agent 心跳、离线安装恢复与真实硬件未实测。 |

## R21 整改与验收记录

### VUE-GLOBAL-DESIGN-QUALITY 全站设计验收

沿用上方 G01–G24 的页面与正式 Owner 清册。本表追踪同一主台账内的视觉与交互证据。每个页面验收需核对五列中的具体维度，分别记录功能、UI、UX、视觉、真实业务、CI、现场状态及准确 SHA。空白证据或“待核”表示本专项尚未完成该页面所列维度。共享样式覆盖独立 SPA 和原 Vue 预览的 Element Plus 控件，逐页验收仍按实际入口记录。R21 C01–C36、OF01–OF20、UX01–UX12 为覆盖范围。

| 域 · 页面（Legacy → 独立 Vue） | 布局、层级、留白、字体、颜色 | 控件、下拉、弹窗、抽屉、磨砂、图标、图表 | 正常/异常、操作流畅度、响应式、防溢出、可访问性 | 状态、截图、实现与 CI |
|---|---|---|---|---|
| G01 · 登录、项目、应用框架 → `/login`、`/app/` | 框架同数据对照。登录页待核 | 品牌、侧栏、顶栏、版本、项目选择器。登录控件待核 | 16 个路由目标、键盘、深链、项目切换、401；三桌面及 390px。登录细节及实际缩放待核 | 框架 UI/UX 和视觉已定向核验，`f3dc4db9`；会话 `e1656621` |
| G02 · 总览、质量中心 → `/overview`、`/quality` | 待核 | 指标图和钻取待核 | 待核 | 已有页面，视觉待核 |
| G03 · 算法库 → `/algorithms` | 2026-12-11 的上一版由用户判定视觉不合格。二次整改压低边框、分组、字体与动作强调 | 按钮、可训练与训练状态、筛选、浮层、折叠侧栏已复核 | 真实隔离查询与三档桌面，失败状态单独标记为替身 | LOCALLY_VERIFIED，用户复验与全站验收待补 |
| G04 · 训练资源、母模型管理 → `/nodes/environments` | 资产页分离搜索及动作，详情单轨收缩 | 资格、安全、长类别及摘要在真实详情核验 | 390px 冷开及桌面缩窄均定向通过；窄屏表格保留内部横滚，安装仍待现场 | PARTIAL，见资产与训练创建批 |
| G05 · 质量中心母模型评测 → `/quality/mother-model-evaluations` | 队列、暗色画布、运行对照四尺寸已审 | 分页、缩放、全屏、历史报告及脱敏技术细节 | 同图、跨页、缩放、零检测与窄屏；错误和长内容扩展待核 | UI/UX 定向、视觉已审。浏览器替身，真实 Worker FIELD_PENDING，`f3dc4db9` |
| G06 · 数据集 → `/materials` | 图库文件名、来源折叠、滚动中的选择栏已调整 | 实图、网格/列表、详情返回与人工标注入口已定向复核 | 三档桌面与 390px 的真实隔离项目截图；治理弹层及全量操作待核 | PARTIAL |
| G07 · 公共负样本池 → `/materials/negative-pool` | 分类列长名称、首图位置与卡片状态已调整 | 分类筛选、选择及正式确认入口保留 | 三档桌面与 390px 的真实隔离项目截图，分页、隔离和未知回执另有四项替身测试 | PARTIAL |
| G08 · 图片上传、ZIP 导入、任务 → `/materials/upload`、`/materials/zip`、`/materials/tasks` | 列表、上传及映射待视觉复核 | Uppy、筛选及确认弹层待核 | ZIP 混合入库与图片回执已隔离业务核验，其余待核 | PARTIAL |
| G09 · 视频切帧 → `/video-tasks` | 参数、暂存预览待核 | 上传、进度及失败操作待核 | 真实切帧及过滤归集定向通过 | PARTIAL |
| G10 · 正式人工标注 → `/materials/annotate` | 画布、标签面板及连续操作待核 | 图层、快捷键、变更面板待核 | 数据集队列定向，完整保存与草稿待核 | PARTIAL |
| G11 · AI 预标注创建 → `/ai/create` | 预标注创建工作台待核 | 模型、Prompt、选材和参考图待核 | 正式待核 | PARTIAL |
| G12 · AI 任务、审核、清洗 → `/ai/tasks`、`/ai/tasks/:taskId/review`、`/ai/cleaning` | 三栏广度待对照 | 画布、候选、GT、审核面板待核 | 真实草稿保存、冲突、接续与单图 GT 已定向验证 | PARTIAL |
| G13 · AI 辅助配置 → `/ai-configuration` | 待核 | 配置表单、保存确认待核 | 待核 | 视觉待核 |
| G14 · 标签管理 → `/labels` | 待核 | 分类、颜色、表格与风险确认待核 | 待核 | 视觉待核 |
| G15 · 训练创建、训练策略 → `/training/create`、`/training-presets` | 首训资源、提示及长复选项已定向整改，高级配置冷开已取证 | 正式公共候选默认、身份、资源和资格说明已核验 | 三桌面及 390px，无历史本地与新畅联首次迁移预览；已核验最小默认合同，真实 GPU 待验 | PARTIAL，`ccc3d5bd` 及资产与训练创建批 |
| G16 · 版本继续训练 → `/training/create?source_version=…` | 历史 Train 分页、快照、小屏已定向 | 正式冻结及确认待整体复核 | 保护成员、跨页、引用定向，Worker 待验 | PARTIAL，`ccc3d5bd` |
| G17 · 训练任务 → `/training/tasks` | 任务列表、详情待核 | 日志、进度、初始化和恢复待核 | 定向初始化回执，其他待核 | PARTIAL |
| G18 · 训练报告、版本报告 → `/training/reports/:jobId`、版本 `/report` | 待核 | 指标、类别、图例待核 | 缺少指标、真实回执待核 | 视觉待核 |
| G19 · 算法评测、场景实测 → `/scenario-validation`、报告内评测 | 待核 | 准入口径、冻结、对照图与证据待核 | 待核 | 视觉待核 |
| G20 · 在线反馈与难样本 → 场景实测及训练入口 | 待核 | 难样本选择与反馈待核 | 来源、部分采纳与隔离待核 | PARTIAL |
| G21 · 模型转换 → `/conversions/new`、`/conversions/:jobId`、版本转换与交付 | 恢复动作与回执已做代表截图，完整任务页待核 | 检查点、诊断、确认已定向，证据对比待核 | 三恢复场景 Chrome，隔离 SDK 及真实硬件仍待验 | PARTIAL，`3feedaa3` |
| G22 · 畅联云数据、发布、对接、迁移 → `/changlian-data`、`/external-publish`、`/platform-integration`、`/migration-center` | 待核 | 对接字段、选择及状态待核 | 待核 | 视觉待核 |
| G23 · 存储管理 → `/storage` | 待核 | 凭据、扫描、导入及危险确认待核 | 待核 | 视觉待核 |
| G24 · 节点、转换环境 → `/nodes`、`/conversion-environment` | 待核 | 芯片、资源与安装状态待核 | 待核 | 视觉待核 |

实施依次为 VUE-DESIGN-01 框架（按 VUE-SHELL-VISUAL 的实机证据）、02 Token 与公共控件、03 算法/母模型/训练、04 素材/公共池/导入、05 标注/AI/评测、06 任务/报告/转换/对接/系统、07 全站响应式及细节收口。本专项随各业务批交付。现阶段代表页面的视觉通过范围以实际报告和尺寸为准。

#### VUE-DESIGN-02 公共控件首批

`workspace-tokens.css` 定义弹层圆角、34px 下拉选项、行距、Hover、禁用对比及 8px 局部模糊。通过 `workspace-controls.css` 应用到 Element Plus 的选择器、级联、操作菜单、Popover、Dialog、Drawer 和 MessageBox。轻量毛玻璃限于小型浮层和操作区，浏览器不支持时使用不透明表面。多选标签截断限制在控件内，级联列在浮层内横向滚动，保留菜单键盘导航和原焦点恢复。弹窗正文独立滚动，关闭按钮保留可见焦点。

已有定向证据为算法类型下拉的方向键展开、Escape 关闭、焦点与视口边界，及高级标签、母模型评测、BM1688 诊断确认继续通过。UI/UX 验收在上述入口定向通过，其他 R21 C01–C36 状态、长列表、弹层嵌套、实际浏览器缩放及全部业务页待按矩阵逐项补证。本条引入提交对应实现。

#### P0-VUE-VISUAL-REWORK 算法库

用户判定前一版 1440×900 的算法库风格不合格；该版保留为对比图，停止作为推广样板。P0 使用含三条工业算法的同一隔离项目逐屏对照 Legacy、前一版 Vue、当前候选。当前项目页将标题、说明和主要动作放在一起，搜索和高频筛选靠前，外部分类可展开，排序与指标口径靠近结果。卡片左侧显示身份、来源与备注，中间连续排列正式版本、mAP50、训练次数和必要状态，右侧区分训练、详情、报告及更多。取消每项指标的独立方框，缺失指标保持明确，零值保留。卡片保留全部原有入口、Owner、筛选参数和正式回执。刷新只在首读使用骨架，后续加载保留上次列表。筛选偏好按账号与项目保存。

公共按钮在桌面标准 34px，列表动作可使用 32px，默认、主、次、文字、图标、危险及分裂按钮共享圆角、字重、间距和反馈 Token。常用算法筛选优先朝工具栏上方展开并按视口翻转，键盘打开和 Escape 关闭回焦沿用 Element Plus。新增表单使用 560×418.5px 的居中弹窗，保留编辑及版本详情的抽屉。左栏当前位置增加独立指示线，顶部项目、版本和账号仍沿用正式来源。

`vue-algorithm-library-visual.spec.mjs` 与 `vue-shell-visual.spec.mjs` 使用真实隔离 FastAPI 与 Chrome，两项通过。取证覆盖 1366×768、1440×900、1920×1080，以及标注为等效 125%／150% 的 CSS 视口。三条正式隔离记录用于同条件视觉对照，随后使用 12 条记录验证分页。覆盖正常、Hover、键盘焦点、组合搜索、下拉无结果、弹窗、详情、更多和 Legacy 管理入口。新的下拉浮层在所验桌面视口不盖住第一张算法卡片的名称。主模型检查了前后截图，最终版三张卡片均为 97px 且 Hover 不改高度。另有原生算法 CRUD 和服务端筛选/版本备注定向通过。证据包 `test-results/vue-algorithm-p0-visual-evidence.zip` 保存全部状态。本条引入提交为 P0 实现。现有 `Frontend Runtime Stabilization` 的 `p1z-workbench-{SHA}` Artifact 定义收录框架和算法库运行证据。

该版 2026-12-11 1366×768 截图由用户判定视觉不合格，作为二次整改的对照记录。

#### P0-VISUAL-POLISH-02 算法库与公共控件

算法库保留 Shell 的单一 H1。卡片使用身份、指标及操作三个区块，区块间靠留白和列对齐。默认 L2，Hover 边界由 #E8ECF2 变为 #B9CDEA、阴影加深且上移 2px，三档桌面均为 106px 卡片高度。减少动效时去除上移。L0 页面、L1 面板、L4 下拉、Popover、Dialog 和 Drawer 均有独立表面层次。

按钮体系将新增映射为 Primary、完整管理和查询为 Secondary、训练为 Soft Primary、详情为 Tertiary、报告为 Ghost、更多为 Icon，危险操作保留 Danger。分裂按钮、加载、禁用和键盘焦点沿用 Element Plus。共享 Status 的八种语义都配可见文字和低饱和度底色，行业、来源及框架为普通元数据。母模型资产、评测与共享任务状态采用同一组件。设计参考 [Carbon 按钮](https://www.carbondesignsystem.com/building-blocks/core/components/button/guidelines)、[Carbon 状态](https://v10.carbondesignsystem.com/patterns/status-indicator-pattern/) 与 [Ant Design](https://github.com/ant-design/ant-design/blob/master/DESIGN.md)，保留 Legacy 品牌、壳和中性色。

前端离线构建与 `vue-tsc` 通过。Chrome 的 `vue-algorithm-library-visual.spec.mjs` 连接真实隔离 FastAPI，1366×768、1440×900、1920×1080 截取默认、卡片与按钮 Hover、筛选、更多、侧栏折叠、分页及弹窗。可训练与尚未训练使用隔离记录，失败样式通过标明测试替身的只读响应独立取证。主模型查看了正常、浮层和失败图。证据包 `test-results/vue-algorithm-polish-02.zip`，SHA256 `135BDDE7FADB5B330CC36FF31BE87BDAEAD5A1C8F432536DA09EEC995349AF81`。另有母模型资产、评测、素材、人工标注入口、AI 审核、训练报告与训练任务的 6 项定向替身测试通过。真实 Worker、实际浏览器缩放及全部迁移页面逐项视觉仍待核验。该条目的引入提交为实现提交。

#### VUE-DESIGN-03 母模型资产与训练创建

母模型列表分离资产动作、搜索、数量与环境状态。资产详情清楚区分安全校验和公共资格，正文保留单一对话框滚动。修复 390px 详情被长 SHA、历史资格表和超长第 79 类撑宽的问题。真实隔离页冷打开与从 1440px 缩小两种情况均核验，详情正文滚动宽度等于 364px 可视宽度，仍保留表格局部横滚。

训练创建将说明移出资源输入网格，资格说明可展开，长期字段采用可折行复选。390px 下页面从 459px 溢出恢复为 390px，实际点选通过。无历史首次训练默认选服务端列表中的首个可训练公共资产，用户已保存的明确选择沿用已有草稿。Chrome 使用真实隔离本地登录，验证本地与新畅联两条路径的首次 TransferPlan 原请求均与 Legacy 选中正式资产一致。7 项定向 Chrome 验证覆盖正式资格呈现、取消回执、普通训练、高级输出、冻结链路、无法继承时的阻断和外部首训。测试未运行训练或节点安装。

截图索引 `test-results/vue-r22-g04-g15-p0-recheck/`，包括 `g04-detail-latest-*-390x844.png`、`g15-default-{native,legacy}-{local,external}-1440x900.png` 与原 API 对照 `g15-default-parity.json`。本条引入提交对应实现，完整资产表窄屏、训练策略、初始化现场与真实 GPU 状态待验。

保留历史 ID 与固定 SHA。记录分类为已修复、当前仍存在、已部分整改、待验证风险、历史结论已失效、产品设计建议、明确延期、待用户确认。新增动作记录使用 `域.页面.区域.动作.入口`，登记路由/控件/权限、API/Owner、读回、实现 SHA、迁移/UI/UX/测试状态、截图与剩余项。

#### VUE-DESIGN-04 素材图库与公共池

素材库将来源、数据集与质量细节收进卡片内现有信息组，照片与文件名优先。长名称保留完整可访问名称和提示。已选时工具栏随图库滚动留在顶栏下方。公共池分类列按名称与数量分列，窄窗与长名称不覆盖数量，卡片的入池与审核信息可换行。单项与批量入口和原回执沿用现有 Vue 实现。

实际 Chrome 连接隔离 FastAPI，使用六张照片与记录，核对 1366×768、1440×900、1920×1080、390×844。素材网格、列表、详情、原人工标注入口和选择恢复已定向验证。选择栏滚动 529px 时顶边 y80，仍位于 y72 的全局顶栏下方。公共池的长类别、停用状态、确认弹窗和横向溢出已检查。另有 `public-negative-pool.spec.ts` 四项浏览器替身测试，覆盖分页与读请求竞态、初次读取错误、分类和未知写入回执。证据包 `test-results/vue-g06-materials-visual-evidence.zip` 与 `test-results/vue-g07-pool-visual-evidence.zip`。该条目的引入提交为实现提交。更完整的工作台整改进入 VUE-ASSET-WORKSPACE-01。

#### VUE-ASSET-WORKSPACE-01 素材库专业工作台

2026-12-11 补充需求以图像为中心，覆盖素材库、负样本池、数据集、入库、标注、批量工具和历史证据。按用户最新回复限定在前端 UI、UX 和验证。待核字段以现有 API 提供的信息为准，浏览器只渲染当前页，原始比例、已确认选择、排除及项目与账号身份由既有合同提供。

| 批次与状态 | 原入口、已核现状及接续 |
|---|---|
| ASSET-01 · PARTIAL | `/materials` 与 Legacy 素材入口复用正式 v61 素材读 API，`reader_view` 单页 48。比较名称、标注、标签、质量、批次、来源、日期与数据集深链。图片 URL 与详情的项目及素材 ID 都需匹配。尚待把权限、空错、滚动和每项操作补齐为逐条证据 |
| ASSET-02 · PARTIAL | 素材库网格与列表、按数据集恢复和 `/materials/negative-pool` 分类已有实现。图片卡片接入公共表面与标注状态，查询和重置使用次要按钮。下一步核查数据集导航、筛选已选条件逐项清除及触屏密度 |
| ASSET-03 · PARTIAL | 复用 `MaterialPreview.vue` 及 `MaterialLibrary.vue`。桌面详情以左侧大画布和右侧来源信息为主，小窗单列。缩略图保持比例，点击和键盘均可打开详情。当前页内切换原图，沿用正式详情 GET 与过期响应保护；比例、适应、1:1、全屏使用同一预览。历史使用仍经 v62 原记录读取。下一步补异常图片和无权限取证 |
| ASSET-04 · PARTIAL | 页内选择、反选、排除、过滤全集用现有选择与版本检查；未知写入用原操作 ID。负样本池成员与分类使用现有 v61 回执。可达性、跨页、刷新恢复已有定向证据，批量部分成功、只恢复失败项与角色组合继续核查 |
| ASSET-05 · PARTIAL | 上传及 ZIP 复用上传和 v55 回执；视频使用 v33 任务。正式标注、AI 审核、训练、母模型评测、算法版本与报告沿用各自 Owner。未标注、已确认无目标、负样本资格分别展示。大规模与现场权限待验 |
| ASSET-06 · PARTIAL | 当前材料使用定向浏览器与真实隔离照片。完整操作与 21 万规模通过现有 CI 或单独批准的现场证据验收 |

设计参考从同一筛选空间进入素材详情的工作流，保留畅联云原图片及标注层。 [Cloudinary DAM](https://cloudinary.com/documentation/dam_digital_asset_management) · [搜索](https://cloudinary.com/documentation/dam_media_asset_search) · [素材详情](https://cloudinary.com/documentation/dam_manage_individual_assets) · [Material 3](https://m3.material.io/)

主模型实看 1440×900 和 390×844 的实际图片及标注框。针对素材首批实现，真实 Chrome 连接隔离 FastAPI 及六张照片，1366×768、1440×900、1920×1080、390×844 验证适应视口时保留全图、标注框与原图等比例。1440 下适应宽 450px、125% 宽 562.5px、1:1 宽 512px，放大后可滚动到边缘。实测 SHA 绑定原图、页内从第 1 张切第 2 张再返回、退出详情后仍保留网格与已选。截图证据 `test-results/vue-g06-asset-preview.zip`，SHA256 `0F9AE6B921D26C4040EB8E2BD8B1E2E7DB986224B9525B086E020A53CA1B641D`。

前端构建、离线资产校验和 `vue-tsc` 通过。`native-material-selection.spec.ts` 与 `native-materials.spec.ts` 共四项定向 Chrome 替身测试通过，包括键盘打开原图、1:1、详情导航及选择恢复。母模型评测、训练创建、转换入口与节点授权的四项定向 Chrome 替身测试通过。本批代码、验证与范围来自该条目的引入提交。完整材料专项保持 PARTIAL。

| 记录 | 起始处置 | 证据或下一步 |
|---|---|---|
| R20-H01/H02/H03 · 3671–3675 | 已修复 | `185d9381036c63e22bb880c7d8e3f07ffec49d70`。浏览器回归与实际后端回执见下 |
| R20-S01–S05、C01–C05、P01–P04、F01–F06 | 待逐项复核 | 确认本 SHA 的作用域和原回执，隔离环境注入异常 |
| R13–R16 母模型与高级标签、R19 评测 | 已有部分整改证据，待逐项核对 | 参见研发接续入口与报告对应 SHA。Legacy 修复与 SPA 验收分别登记 |
| R18 164 测试及 47 PNG、R19 历史 CI | 历史证据 | 清册、实际运行、mock 和当前运行分别登记 |
| R21 G/C/OF/UX/V/E | 产品设计与验收要求 | 来源索引见原件 R21.1–R21.8。逐动作 DISCOVER → DESIGN → VERIFY |
| MLIR 单独续转 | 明确延期 | ONNX / BModel 正式续验仍在 G21 范围 |

## 开发批次

| 批次 | 状态 | 实际进度与下一项 |
|---|---|---|
| VUE-00 设计及基线 | PARTIAL | 原件归档及接续入口 `64ad14638098cba225d147891d2c22e680f707d5`。24 域起始矩阵及 token 已登记，继续补逐动作清册和同夹具三端基准 |
| VUE-01 公共基础设施 | PARTIAL | R20-H01/H02/H03 已修。训练草稿和转换回执隔离、扫描账号、跨标签页登录退出信号、项目撤权和晚到读取消已通过定向验证。旧待核回执和普通配置编辑保护待补 |
| VUE-02 母模型与训练 | PARTIAL | VUE-02D 精确历史 Train 与高级输出标签已接入并通过定向测试。真实 GPU 初始化、正式训练回执及三端视觉矩阵待验 |
| VUE-03 素材与负样本 | PARTIAL | 公共池恢复从原 ID 获取正式回执。回执已核实、读列表失败时独立展示状态并暂缓成员写入。SEL、GT 转入、导入与视频继续核对 |
| VUE-04 标注与 AI | PARTIAL | VUE-04A 数据集标注队列范围已接线。三栏画布完整验收、正式 GT、VUE-04B 审核/配置/标签待继续 |
| VUE-05 算法、任务及评测 | PARTIAL | VUE-05A 原生母模型工作台已实现。其他版本、任务、报告、反馈及独立算法评测按正式证据验收 |
| VUE-06 转换及系统管理 | NOT_STARTED | 续验、晋升、正式交付、存储与节点 |
| VUE-07 细节及遗漏 | NOT_STARTED | C/OF/UX/V、动态入口、三端、性能与无障碍 |
| VUE-08 全量验收及切换 | NOT_STARTED | E1 业务、E2 安全、E3 操作、E4 视觉、E5 溢出、E6 性能、E7 可信测试、E8 可追溯；随后准备可逆切换 |

状态分别使用 NOT_STARTED、IN_PROGRESS、IMPLEMENTED、PARTIAL、CI_PENDING、VERIFIED、FIELD_PENDING、BLOCKED、DEFERRED。每批在本表或关联记录登记实现 SHA、CI、后续动作。构建、CI、浏览器视觉、API/Worker 正式读回及现场是独立证据。

## 验收证据、Skills 和接续

### VUE-MASS-02-CLOSE · VUE-05A 母模型评测

G05 · 质量中心的母模型评测入口进入独立 SPA。项目与批次深链分别支持历史或当前批次。按正式模型和输入尺寸构建多运行，沿用上传、冻结、幂等创建、取消、CSV 和历史指标报告只读 API。浏览器保存同账号及项目的原请求，手动重放时使用同一幂等键。结果图像读取会核对实际字节长度及 SHA-256；画框前核对模型、计划、执行尝试、图片 SHA 和尺寸。支持第 24 张后的跨页对照，轮询按运行变化刷新结果。画布采用原 MaterialPreview，切换同图运行时保留缩放。

- 使用 `ui-ux-pro-max` 的信息分组及键盘交互规范，复用现有工作区色彩、间距、Element Plus 和素材预览。Chrome 1440×900 实图检查了图像主区、同图运行切换和零检测状态。截图索引 `mother-evaluation-result-1440x900.png`。浏览器使用 API 替身，隔离 FastAPI 定向通过幂等创建、取消、CSV 和关闭策略 4 项，前端适配器定向通过 4 项。
- 正式 API 展示已冻结的服务端文件名，当前 Owner 在创建后可能返回存储文件名。仍需真实 Worker、多模型现场与三端视觉证据。执行提交为本条引入提交，CI 以推送的准确 SHA 为准。

### VUE-MASS-02-CLOSE · VUE-06 BM1688 原生恢复

G21 · 转换任务详情按正式资格显示 ONNX、BModel 或诊断图片操作。沿用转换创建及原请求查询，保持原失败任务独立，新任务用正式回执深链。诊断输入按现行数量、尺寸及内容要求确认，原请求恢复核对图片顺序与摘要。真实检查点核验、候选晋升和交付归属维持现行 Worker 与发布 Owner。

- Chrome 3 条定向用例验证重载、原 ID 查回、跨项目拒绝、缺少资格、重复图片与 390×844 视口。浏览器使用正式 API 形状的替身。隔离后端通过 `test_local_sophon_resume_rejects_other_project_before_reading_checkpoint`、`test_worker_resumes_bmodel_without_export_or_compilation`、`test_sophon_candidate_does_not_enter_artifact_oss_or_external_publish_owners` 共 5 项。截图索引 `sophon-{onnx,bmodel,diagnostic}-receipt.png` 和 `sophon-diagnostic-confirmation.png`。
- 状态 PARTIAL。检查点尝试及摘要的安全读取、结构化数值差异、Artifact/OSS/Weight 独立回执与完整隔离端到端待补。现场硬件仍为 HARDWARE_PENDING，MLIR 单独续转继续延期。本条引入提交对应实现，远端 CI 待核。

### VUE-MASS-02-CLOSE · VUE-01C 扫描回执身份

G01/G04 · Legacy 和独立 SPA 共用系统级母模型回执键，按 provider、账号主体、系统及业务范围保存。操作前从会话 Owner 读取当前身份，恢复后核对任务 ID。原项目切换无需迁移系统级回执。无归属的旧键继续保留，原生页提示由有权操作的管理员核对。

- `native-mother-model-scan-session.spec.ts` 在 Chrome 验证同名不同 provider 的旧回执无法自动恢复，旧页面发起新写入被拦截。API 响应使用替身。真实隔离 FastAPI 与 Worker 的 `mother-model scan submits the real bounded task and restores its receipt after reload` 通过，覆盖 Legacy 发起扫描、登记，Vue 同身份读取两种原回执及复用正式安全校验。
- 状态 PARTIAL。系统任务读接口返回系统范围和任务类型，缺少旧任务原账号的归属证据，旧键不能自动认领。全站跨标签页会话同步、撤销项目权限、旧训练及转换回执和普通配置编辑保护待继续。本条引入提交对应实现，远端 CI 待核。

### VUE-MASS-02-CLOSE · VUE-01C 跨标签页会话

工作区在账号登录退出通知、窗口重新获得焦点、可见性变化和浏览器恢复时从正式会话及项目列表核验权限。通知没有账号、凭据或项目数据，也不新增认证定时器。核验期间暂停当前工作区交互。Provider 或账号主体变化时卸载旧页面并重载深链，原项目被移除时立即卸载并跳到拒绝页。旧任务状态及待核回执由各业务 Owner 继续管理。

`app-shell.spec.ts` 定向通过跨标签页变化及主动切项目，覆盖服务端项目撤销、挂起的旧读取被取消、同名不同 provider 的页面切换和拒绝保留旧项目。使用隔离 API 替身。已有真实隔离 Chrome 验证项目切换与未知项目拒绝。生产统一登录、所有已发出写操作、旧回执认领和普通配置编辑保护仍待验证。原实现 `e1656621`，P0 SHA 的登录合同发现存储方式与项目约束冲突，后续改为只发送空消息的 BroadcastChannel，原登录合同 10 项和跨标签页 Chrome 定向复验均通过，以本条最后更新的提交对应修复。

### VUE-MASS-02-CLOSE · VUE-02D 高级输出标签及历史 Train

高级标签编辑复用正式 TransferPlan，显示基座 class ID、原名、canonical 和实际输出。锁定的继承顺序按后端计划处理。修改后旧预览失效，预检、兼容性及训练请求使用同一配置。精确历史 Train 按继承版本读取任务和 Snapshot 的分页成员，确认前重新核查原页、摘要及资格，按相同版本向量调用现有选择冻结接口。训练提交携带正式冻结引用。草稿保存 Snapshot 身份，通用冻结 Owner 仍沿用既有基座版本上下文。

- Chrome 定向 4 项通过，覆盖普通训练、传输计划竞态、高级输出标签、精确历史 Train 跨页选择与正式冻结请求。浏览器使用 API 替身。正式高级标签/PREPARE 隔离测试 4 项、历史 Snapshot API 5 项、草稿测试 3 项通过。截图 `training-output-labels-{390x844,1280x720,1440x900}.png` 和 `training-historical-train-{390x844,1280x720}.png`，窄屏已核对输入框、分页和冻结按钮。
- 状态 PARTIAL。实际 GPU 执行和初始化回执为 FIELD_PENDING。已有初始化回执组件沿用。本条引入提交对应实现，远端 CI 待核。

### VUE-MASS-02-CLOSE · VUE-03E ZIP 与视频真实隔离验证

使用真实 Chrome、隔离 FastAPI、正式 Uppy/ZIP Owner，`annotated ZIP maps two original classes and preserves real boxes and labels`、`ZIP label pager, search and staged creation work before mixed-purpose import` 两项通过，覆盖标签搜索分页、确认前待创建、空 TXT、正负用途及真实入库。使用真实隔离后端与小型视频，`Legacy and Vue preview real video frames before confirming a filtered batch` 通过，核对实际切帧、预览、排除、回执与实存素材。

状态 PARTIAL。三种切帧模式、异常及取消、归集剩余场景、SEL 与公共池真实闭环仍需逐项验证。已通过场景沿用既有实现。

### VUE-SHELL-VISUAL 公共框架与母模型评测

原生 `WorkspaceNavigation` 使用现有正式菜单矩阵及路由，复用 Legacy 实测的 244/76 px 侧栏、39 px 渐变品牌徽记和 72 px 毛玻璃顶栏。菜单分组、灰蓝图标、浅蓝选中层及白色图标底板取自本项目视觉语言。将高级菜单开关放在对应区域前，并把 AI 算法底座、版本和收起动作固定在底部。顶栏统一面包屑、项目选择器、正式版本、账号、刷新和退出。沉浸页顶栏保持正常文档流，避免覆盖工作台检查面板。将色彩、字号、间距、控件圆角、浮层及焦点统一到工作区 Token。

母模型工作台使用暗色适应画布、缩略图队列、位置及尺寸、跨页同图对照、缩放、全屏、置信度筛选和折叠运行身份。只为可见的小图预取已核验内容，总并发至多 2，单页缓存离开即回收，超过 1 MiB 的图在选中时读取原图。图片、检测框与结果状态继续按正式证据绘制。

- `tests/browser/vue-shell-visual.spec.mjs` 使用同一隔离 FastAPI、项目、DPR 1 与展开状态，对照 1366×768、1440×900、1920×1080，另验 390×844。核对普通、选中、Hover、键盘焦点、两类收起、AI 算法底座、顶栏和页脚。逐一核对 16 个导航目标，实际操作深链刷新、切换项目、未知项目拒绝。截图与计算样式进入本地 `test-results/vue-shell-visual-evidence.zip`。
- `frontend/tests/native-mother-model-evaluation.spec.ts` 在四档视口核对图框、分页、同图切换、缩放及无横向溢出。照片是 NASA 公共领域素材，检测结果及请求回执为测试夹具。截图索引 `mother-evaluation-result-{1366x768,1440x900,1920x1080,390x844}.png`。
- `app-shell.spec.ts` 四项定向通过，覆盖项目切换、旧请求取消、两种 401 和未登录深链。AI 审核真实隔离回归曾发现 768px 时固定顶栏遮挡检查面板。沉浸页修正后，`native-ai-review-decision.spec.mjs` 原场景通过，覆盖原回执、真实候选和正式 GT。另一个真实草稿 API 的 Annotorious 保存、丢失回执与冲突用例通过。F 批其余业务保持 PARTIAL。
- 使用 ui-ux-pro-max 查询状态、层级、导航与密度，结合 Frontend Design、Vue Best Practices、Frontend UI Engineering 和 Playwright 核查。代码及截图证据位于本条引入的提交及本地证据包。其他业务的完整三端检查继续按各批记录。

### VUE-MASS-03 前置复核

先补齐 VUE-00 至 VUE-06 的原生业务缺口。已交付 `66e848ac` 与 `64d66161`。精确 SHA `64d66161` 的首次前端 Workflow 查询为 queued。[Frontend Runtime Stabilization](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48595046684)

同一 SPA 构建执行 `native-video-tasks.spec.ts` 和 `native-zip-import-ownership.spec.ts`，Chromium 定向 5 项通过。API 替身验证已受理与未登记视频请求刷新恢复、原请求重试、ZIP 单一持久 Owner 与离页停止轮询、上传入口的项目隔离。保留已有实现。此证据范围不含真实视频切帧、ZIP 归集及三端视觉验收。

### VUE-FIX 日志传输回归

推送恢复使用单次 Git 命令指定 GitHub 解析地址，证书及主机名仍正常验证。标准 `Headers.get()` 验证实际 Accept，保留调用方自定义值。训练任务、转换日志和评测报告使用共享 text 读取。恢复短、单行、可显示的纯文本业务错误，网关 HTML、路径及凭据类诊断保留 HTTP 通用提示，JSON 错误和 UNKNOWN 合同继续使用原入口。Node 24 定向日志合约 5 项及 Chrome SPA 401/403/502/204 3 项通过。Chrome 场景使用 API 替身。SPA 离线构建核验 115 项本地资源。此提交修复前置单测失败，保留 Artifact 验收要求。

### VUE-01B 训练草稿及转换原请求隔离

R20-S01/S02 · SPA 训练创建的浏览器作用域包含 provider 和账号主体、项目、算法、来源版本、评测、候选集和动作。草稿与冻结选择另按正式继承基座版本分开。待核验任务保留原 task ID，同一来源入口可以查询。旧的仅 username 回执保留原记录，入口阻止重复创建并引导通过正式任务核对，暂未提供旧键自动迁移或释放。训练创建和原任务核对先校验当前会话。隔离 Chrome 验证同名不同 provider 不恢复对方草稿、同一身份可恢复、旧回执仍保留；截图 `training-legacy-receipt-1440x900.png`。

R20-S03/C01–C05 · SPA 转换创建的 original request ID 按 actor 与项目保存，先持久化再创建。旧项目级键及损坏记录保留并提示核对。转换 408/429/网关、核验与重试互斥、配置变化立即失效。创建及原请求操作先核对当前会话。Chrome 用例验证 429 保留同 ID，换 provider 阻断回读，正确身份查询原请求且只发出一次创建 POST。上述浏览器链路使用 API 替身；真正的多标签页及时撤权与正式旧日志处置仍待验。

### VUE-02B 训练环境与母模型资产

G04 · `/app/#/projects/:projectId/nodes/environments` 将原页面组织为训练环境、母模型资产、本机扫描、节点与安装四个页签，保留原入口和既有动作。母模型列表分别显示安全、公共资格及本机状态。详情展示摘要与可检索原始类别、待核历史版本和节点证据。重新核对和经确认的摘要补齐复用正式资格接口，按资产 ID 验证回执，独立显示资产刷新。上传明确区分登记、内容复用、安全核验和公共资格。

Chrome 使用 API 替身验证资产资格回执、节点能力、安装取消和手动探测。已查看 1440×900、DPR 1 的 `mother-assets-1440x900.png` 与 `mother-eligibility-pending-1440x900.png`。真实隔离后端资格测试 2 项通过。另在 Chrome 加真实隔离 FastAPI 与资源发现 Worker 验证 Legacy 发起扫描、登记、刷新恢复，随后切换 SPA 扫描页签读取同一回执并执行预期拒绝的安全校验。资产 UI 通过上述定向验收，64/65、扫描账号隔离、完整安装回执、全视口视觉及真实节点仍未核验。

### VUE-02C 训练模型初始化证据

训练任务详情通过现有任务查询 Owner 读取正式初始化回执。仅核验通过的回执呈现实际策略、来源摘要、执行 attempt 及逐类结果。冻结计划单独折叠展示，历史任务、等待和证据异常均有明确状态。训练报告以已绑定的任务 ID 进入原生详情。准备任务不请求训练回执。主模型已查看 `training-initialization-verified-1440x900.png` 和 `training-initialization-unverified-1440x900.png`，抽屉保留既有焦点与关闭操作。

Chrome 使用 API 替身验证任务切换、旧响应失效、已核验/未核验、报告深链与准备任务。回执读取 Node 单测 2 项以及真实隔离后端回执测试 2 项通过，后者用测试产物验证签名、任务目录与历史语义。没有执行实际训练，生产 Worker 与现场 GPU 仍为 FIELD_PENDING。

VUE-02C 类别映射补充：策略和逐类决策复用 Element Plus 控件，来源选择可检索原始名称与 ID。自动匹配保留正式结果声明，显式映射和学习新类别仍按既有请求录入。模型或继承版本切换会清除原来源的显式映射。Chrome 的独立 API 场景通过，真实隔离后端只用于登记项目和算法，资源和预览为替身。已查看 `transfer-class-search-1440x900.png`，DPR 1。正式高级输出标签、80 类高缩放工作台和精确历史 Train 仍待验。

### VUE-01 HTTP 与算法创建回执

代码与证据由同一 Git 提交保存，可用 `git log -1 -- frontend/src/app/http.ts` 定位确切实现 SHA。R20-H01/H02/H03 在 `app-shell.spec.ts` 验证 HTML/空 401 保留深链、403 detail 对象、HTML 502 和 JSON 契约收到 204。旧代码的 401 与 detail 回归各失败一次，当前通过。算法 CRUD 与未知写入 mock 回归通过。SPA 离线构建核验 115 项本地资源，仍有既有大 chunk 提示。

`tests/browser/vue-algorithm-receipt.spec.mjs` 在真实本地 Chrome 和 `tools/test_server.py` 的隔离持久化后端通过。算法创建由正式 API 完成，Playwright 只在提交落库后替换返回为 HTML 502。刷新保留待核，按原算法 ID GET 核对响应中的 ID 与名称，新增按钮恢复，全流程仅一次 POST。截图位于该测试输出目录，`native-algorithm-unknown-1440x900.png` 和 `native-algorithm-verified-1366x768.png`，独立 SPA，DPR 1。人工复核确认未知状态和主要按钮可达，1366 宽工具条换行。GitHub Actions Run/Job 待精确 SHA 查询。暂无生产、Legacy 或嵌入的本次运行证据。

### VUE-02 母模型选择与继承基座

实现与本记录同提交，可用 `git log -1 -- frontend/src/app/ModelTransferPlan.vue` 定位。起始页面发出两次训练选项读取，旧预览在切换后的防抖窗口仍可写回。保留资源区正式候选，启用下拉搜索，复用现有 token。预览在输入变化和卸载时取消；旧请求的成功、失败及结束状态均丢弃。继承版本、来源、摘要和算法库深链保留。展开技术详情后，版本证据横向排布并自然折行，资源/训练模式等控件单独排布。

- `frontend/tests/native-training.spec.ts` 4 项定向 Playwright 通过（首训、预览竞态、继承、无版本外部算法）。竞态与单一请求、基座宽度均有修复前失败证据。API 使用测试替身。
- `tests/browser/vue-transfer-plan.spec.mjs` 在真实隔离后端完成项目与算法登记及浏览器策略/映射操作。会话、资源选项和 TransferPlan 响应为替身。正式 TransferPlan 逻辑的 `tests/unit/test_training_transfer_plan.py` 37 项通过。前端契约测试 `model-transfer-plan-vue.test.mjs` 4 项通过。
- 已查看独立 SPA `test-results/vue-catalog/training-base-inherited-{1366x768,1440x900,1920x1080}.png`（DPR 1、展开技术详情）及 `training-transfer-preview-1440x900.png`（面板裁图）。继承详情占用主栏宽度，长 SHA 折行，三档无文档横向滚动。1366×768 展开详情后，资源控件需继续滚动。保留后续核对普通与高缩放视口、专业映射控件、标签与真实任务回执。

### VUE-03 公共负样本池回执

实现与本记录同提交，可用 `git log -1 -- frontend/src/app/PublicNegativePool.vue` 定位。收到匹配 project、operation ID、kind、action 与 revision 的回执后，先结清原待核记录并清除旧选择，再独立刷新图库。刷新失败时保留已核实状态与上次列表，新成员操作须等待成功的列表读取。隔离 Chrome 执行 `public-negative-pool.spec.ts` 3 项通过，包含回执已取得但随后列表请求收到 503 的回归，同链路只有一次 POST。使用 API 与缩略图替身。已查看 `test-results/vue-catalog/public-pool-verified-refresh-failed-1440x900.png`，独立 SPA、DPR 1，列表可见、操作禁用，查询按钮可用。继续核对正式 API 的 GT 影响预检及真实部分回执。

### VUE-03B 素材数据集范围

G06 · 素材库 URL 读取、更新和全选恢复使用同一数据集条件，同数据集恢复排除项，切换数据集不复用原筛选选择。清空筛选同步移除数据集。治理预检复用正式 SEL 范围，AI 冻结不支持数据集条件时保留当前选择并提示。Chrome 定向浏览器 2 项通过，使用 API 替身，包含修复前深链不读数据集的回归。已查看恢复数据集后批量治理预检 `materials-dataset-restored-1440x900.png`，DPR 1。隔离后端数据集范围与计数／修订校验 2 项通过。

### VUE-03C 公共负样本池正式标注转入

G07 · 转入前使用正式标注预检。确认弹窗显示素材、有标注的图片、目标框数量及标注版本。只有用户确认后提交既定版本及 operation ID。回执按 provider、主体与项目保存，成员已入池但标注尚待清理时保留原请求，可查询或按同 ID、同版本恢复，已核实与图库刷新结果分别呈现。旧无 provider 记录保留并提示核对，暂未提供自动迁移。

Chrome 使用 API 替身验证预检、版本确认、已入池待清理、原 ID 恢复及随后图库刷新失败。真实隔离后端 `test_negative_pool_public_contract.py` 定向 3 项通过，覆盖拒绝清理更新后的正式 GT、部分失败恢复及历史证据。已查看独立 SPA 1440×900、DPR 1 的 `public-pool-gt-confirmation-1440x900.png` 与 `public-pool-gt-pending-1440x900.png`。尚无浏览器联通真实 GT 写入的本轮证据，生产操作未执行。

### VUE-04A 人工标注队列范围

G10 · 标注工作台读取素材库传入的数据集身份，队列和下一张继续使用该数据集的 v61 素材范围，写入仍由既有正式标注 Owner 处理。Chrome 使用 API、源图与标注替身验证打开深链、同队列下一张和既有标注画布。修复前队列会混入其他数据集。已查看 `formal-annotation-dataset-queue-1440x900.png`，DPR 1，队列、图像、框和底栏可见。既有素材工作台浏览器用例同时覆盖了 CAS 写入与回执恢复。三端完整视觉及真实正式 GT 写入待验。

### VUE-03D 图片上传原请求核验

G08 · Uppy、上传会话锁及 v55 上传回执保持同一 Owner。浏览器核验回执的批次身份，跨范围响应不得解除待核锁；项目切换或卸载取消回执读取，并避免写回已离开的作用域。待核时只保留一个可操作的核验入口。Chrome 加真实隔离 FastAPI 验证：错 ID 的成功响应及无回执都保持锁，收到真正匹配回执才恢复上传界面，浏览器没有自动 POST 文件。另验证了连接丢失后的原 ID 恢复。错 ID 由 Playwright 注入，正常入库与正式回执由真实后端提供。1440×900 截图为 `upload-unmatched-receipt-1440x900.png`，DPR 1。ZIP、视频和完整跨端验收仍待做。

- 证据记录精确 SHA、测试名与结果、Actions Run / Job、入口 / 状态 / 视口 / DPR、截图/trace、人工视觉结论、请求和读回、测试替身范围及限制。保留在既有 CI Artifact 或隔离测试证据目录，仓库只保存索引。
- ui-ux-pro-max 的数据密集型工作台及键盘、可读性设计检查已用于基线选择。沿用项目中文字体、中性色与既有蓝色，运营型落地页、外链字体和多强调色不纳入工作台。Frontend Design 用于保持训练/图像的专业操作布局，Vue Best Practices 用于复用现有状态与传输边界。
- 主模型负责设计、复杂业务、安全、架构和最终截图/代码审查。低风险清册、控件及定向测试可按实际权限分派给 Terra/Luna 等模型。当前由主模型执行，索引、哈希与路径比对使用脚本。
- 每批执行实际开发、定向测试、真实浏览器及人工视审、更新本页、提交并推送。推送后仅查一次准确 SHA，下一次有效更新补录实际 CI。接续先核对远端 HEAD 和工作区，再读本页、相关原始审计 ID、当前实现和 CI。

---

## GPT 独立验收 · BATCH 05A–05C 与 BATCH 05D–05F 接续（2026-12-11）

### 1. 当前证据与验收裁决

- 核验对象：`3eceeaa53701050234ae12366d853f4e8ad48103`（以下简称 3eceeaa）。PR #18 Open Draft，未合并，目标 `refactor/frontend-runtime-stabilization`；`VERSION.txt=42.24.592`。
- 该精确 SHA 的 GitHub Actions：Push 28/28 SUCCESS，PR 22/22 SUCCESS，0 FAILURE、0 queued/in_progress；这指返回的工作流运行数，不是所有业务用例数。Frontend Runtime Stabilization [Push Run 48741714947](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48741714947)，6/6 Job SUCCESS；frontend Job 149835498954 日志记录 `168 passed (8.6m)`，原报告回执失败已通过。该前端工作流当前只监听 push/workflow_dispatch，不存在同名 PR Run；不将 Push 结果冒充 PR 事件结果，也不为重复触发而擅改 CI。
- 开发报告：05A `832003bf`，05B `0b4457a3`，05C `3eceeaa5`；本地 clean 是开发者报告，GPT 未读取本地 Git 工作区。远端 HEAD 已独立核验。
- 上传的原主台账字节的 Git blob SHA 为 `f8c518f9ad4dab02559158835bec01cb6e33713b`，与上述 SHA 上仓库文件的 blob 一致。
- `batch05b-evidence.zip`：36 个文件项，CRC 检查通过，SHA256 `45c68b02e8579c4fb68e8a1096bf4cf4dd208075cf8a6a461d9e81fab41683be`。`batch05c-evidence.zip`：68 个文件项，CRC 检查通过，SHA256 `c3a5beb274f605fd8a2eb129acb0acc86764467eb71aa92ac3215abe06bcc597`。均与原台账登记值一致。GPT 已读取 JSON 回执，并查看列表/分组、创建第二/三步、隔离列表/报告/初始化的代表性 Legacy/Vue 对照原图汇总；不是每一张截图都逐像素核对。
- `batch05b-matched/receipt.json` 明确任务列表及状态为同一套 HTTP 替身。`batch05c-matched/receipt.json` 明确算法元数据为真实隔离 API，硬件、训练选项和推荐为替身。`batch05c-isolated/receipt.json` 明确为隔离登记数据的 GET，无真实训练或任务状态写入。此 JSON 中 tasks 返回20条、jobs摘要返回25条；这本身可由分页造成，不能当作数据丢失证明。`knownTask` 在多个记录中为 false，未定义该字段判定逻辑，不能将其直接认定为身份验证失败，也不能把该字段当成成功身份绑定证明。JSON 未单列 model-initialization 请求；初始化截图和开发报告不替代原请求与响应身份、摘要、attempt 的正式证据。
- 05A：IMPLEMENTED / CI_PASS；报告普通点击回执和 Loading/Empty/Error 定向测试通过，深链接及独立浮层完整性待补。05B：IMPLEMENTED / CI_PASS / PARTIAL；六组、组合筛选、跨页生命周期已实现；列表查询范围及互斥需修。05C：IMPLEMENTED / CI_PASS / PARTIAL；优先级及报告字段已有投影和测试，实际调度与 Checkpoint 恢复仍 FIELD_PENDING。整体 G15–G18 PARTIAL；全站 G01–G24 不得因本次 CI 全绿标记为 VERIFIED。

### 2. 源码发现、优先级及依据（固定 SHA）

| ID | 级别 | 确认状态 | 代码/证据 | 整改及验收 |
|---|---|---|---|---|
| T05-01 | P1 | 双查询路径已确认，具体历史任务丢失待隔离复现 | `TrainingTasks.vue:73–118,213–225` 的 `useJobFilters`、`projectTrainingPage`、`loadList`；`platform_core/task_runtime/query_api.py:25–43,190–205`；`training_management_service.py:56–70` | 默认 v62 TaskRepository 含 TRAINING/PREPARE，组合筛选走 jobs 摘要且投影为 TRAINING；点击全部/查询会改变路径，显式 PREPARE 时反而忽略 group/algorithm/priority。定义统一主任务范围、准备任务关联与明确类型筛选；验证 Legacy-only、Durable-only、同 ID、准备任务、跨项目。既有 Legacy-only 详情与生命周期 Owner 仍要可达，不做无依据迁移、不伪造 TaskRecord。筛选、分页、计数及权限一致。 |
| T05-02 | P1 | 单项/批量缺少共享互斥已确认，实际重复写入待测试 | `TrainingTasks.vue:287–310,501–535,561–592,714–775`；`useTrainingLifecycleBatch.ts` | 批量 pending 存储后，详情单项 stop/pause/resume/promote 等没有完整消费同一任务的 pending。反方向也需核查：单项 UNKNOWN、恢复/删除与批量的冲突。建立按 actor/project/task/action 的统一写入保护，进行中与待核验不同；同一任务拒绝重复/冲突，未涉及任务可安全操作，不能覆盖旧 pending。保留正式 Owner。 |
| T05-03 | P1/P2 | 目标状态与动作回执概念混用风险 | `useTrainingLifecycleBatch.ts` 的 `targetObserved/observe/start/verify` | 单纯 GET 到目标状态不能证明是本次请求导致；保持“已观察目标状态”与“服务端已确认本次动作”不同。检查 408/429/5xx/断网、身份变化、存储失败、重放、终态变化；不自动补发 UNKNOWN POST，不把未到目标误判为失败。跨标签页/设备或持久幂等需要正式服务端契约，当前不擅自扩需求。 |
| T05-04 | P2 | 游标链仅组件内存已确认 | `TrainingTasks.vue:118,616–625` | v62 cursor 与摘要 offset 语义不同；筛选和切换范围不能复用旧 cursor。至少 3 页（最好 4 页）、刷新连续返回、前进后退、弹窗返回、权限变更、空末页。保持项目/查询/排序作用域，不能用臆造 cursor。 |
| T05-05 | P2 | 优先级两套字段处理已确认；异常记录顺序待实测 | `TrainingTasks.vue:85,101–115`；`static/modules/training-task-runtime.js:180–214` | 显示和筛选优先 canonical_queue_priority，排序按 queue_priority+priority_scheme 换算。建立共享规范化，保留 1–999、50 默认、真实队列位置优先和 Legacy 映射，检验历史字段、缺失和持久优先级不一致。未提供不得伪造；不修改 Scheduler。 |
| T05-06 | P2 | 可导航 href 不含 detail=data 已确认 | `NativeTrainingReport.vue:33–40,228` | 普通点击拦截会定位数据配置，Ctrl/中键/复制链接/新标签页走真实 href 却仅带 task。真实链接应完整携带项目、任务、目标 Tab，保留旧深链兼容。更新原断言为更强的语义而非删除。 |
| T05-07 | P2 | 分组摘要独立请求错误缺少明确反馈待实测 | `TrainingTasks.vue:81,95–97,213–225,788–819` | 区分列表与摘要读取、旧数据时间、未知分组计数、局部重试；保留最后可信结果；切换 scope 不显示前项目统计。检查显示态 PAUSED/WAITING_RESOURCE 与查询底层枚举的映射，不假设同名即同语义。 |
| T05-08 | P2 | Legacy/Vue 视觉差异实际存在 | 对照证据包 05B matched list/group；05C matched create-plan/confirm | Vue 列表默认更偏任务 ID 和技术信息；Legacy 有明显名称、阶段进度、分组与独立表格面板。Vue 桌面筛选、分页和底部留白层级不同；390px Vue 首屏显示 ID、类型、状态，算法/操作需横滚。创建第二步由 Legacy 卡片选择+右侧持续摘要变为 Vue 下拉/折叠与单列，第三步 Vue 名值表占大宽度但信息密度不佳。不是像素级对齐。优先业务对象、进度、状态和动作；恢复有价值的卡片/摘要、明确对齐、合理留白，不复制无益的旧布局。 |
| T05-09 | P1 验收门禁 | FIELD_PENDING，不等同已证实缺陷 | 05C 隔离 GET receipt；05B 替身 Chrome | 受控 Worker 的真实暂停、继续、停止、权限、真实 Checkpoint 资格与恢复、创建实际优先级/调度、原任务与 attempt 回执尚未证明。环境不具备则保留 FIELD_PENDING，禁止用生产替代隔离验证。 |

参考固定 SHA 源文件：
- https://github.com/jorsamj/aixunlianpingtai/blob/3eceeaa53701050234ae12366d853f4e8ad48103/frontend/src/app/TrainingTasks.vue
- https://github.com/jorsamj/aixunlianpingtai/blob/3eceeaa53701050234ae12366d853f4e8ad48103/frontend/src/composables/useTrainingLifecycleBatch.ts
- https://github.com/jorsamj/aixunlianpingtai/blob/3eceeaa53701050234ae12366d853f4e8ad48103/frontend/src/app/NativeTrainingReport.vue
- https://github.com/jorsamj/aixunlianpingtai/blob/3eceeaa53701050234ae12366d853f4e8ad48103/platform_core/task_runtime/query_api.py
- https://github.com/jorsamj/aixunlianpingtai/blob/3eceeaa53701050234ae12366d853f4e8ad48103/static/modules/training-task-runtime.js

### 3. 下一轮 Codex 完整执行指令（可直接复制，或让 Codex 读本节）

你是畅联云算法训练平台主开发，GPT 为独立审计/验收负责人。执行 BATCH 05D–05F，一轮内尽可能完成三个相互关联的批次，每批独立提交并推送。以本文件及 R21、EXISTING_FEATURE_PRESERVATION.md 为正式范围，先核对远端实际 HEAD 与工作区；审计基线 3eceeaa53701050234ae12366d853f4e8ad48103 已取得 Push 28/28、PR 22/22、前端 168 passed。不得重复开发已实现的 05A–05C。若 HEAD 更新，先比较差异，已修复项仅复验。

#### 05D · 正式任务读取与身份统一（T05-01、04、05、07）

1. 对照 Legacy `static/modules/training-task-visibility-runtime.js`、`training-task-runtime.js`、v62 TaskRepository 与 jobs summary Owner，先用实际隔离 SQLite 登记至少 Legacy-only、Durable-only、同一任务双来源、独立 PREPARE/关联父任务、其他项目、旧优先级记录、终态/活动态。证明当前问题或注明不可复现。不能用两个接口返回同一组 HTTP fixtures 代替本测试。
2. 明确训练主任务与准备任务范围：六组计数应以同一正式主任务集合为基准；独立 PREPARE 不应混计，显式类型筛选必须可读，且所选组合条件要有效或明确禁用并解释。默认列表/点击全部/搜索/组合/重置/刷新之间不得无提示改变主任务身份集合。若保留兼容读投影，按权威 ID 去重并明确状态、历史、权限优先级；正式 v62 任务不伪造，历史兼容任务不得提供不可用按钮，详情/报告/原 Owner 必须可达。优先扩展/复用现有正式查询 Owner，不新建第二份任务状态库，不做破坏性历史迁移，不直接从浏览器扫描 jobs 文件，不前端无界拉取多页。保持稳定分页、筛选前后总数口径清晰，性能按现有1000历史任务目标有界验证。
3. 统一 canonical 优先级显示/筛选/排序；精确资源队列位置仍优先，Legacy 数值换算及原调度合同不变。检查显示态和持久态过滤映射。列表与分组摘要错误独立，计数不可用显示未知，旧值注明上次成功，支持局部重试。
4. 完整分页恢复：三至四页、浏览器刷新、上一页/下一页、back/forward、列表弹窗开关、切换查询、空末页、旧游标与项目隔离。避免 opaque cursor 和 offset 相互误用。
5. 验收：真实隔离 API/SQLite 测试＋现有 Playwright 定向回归；检查 Legacy/Vue 主任务 ID 集合、各过滤与统计、详情/报告和资格读回。不要删除历史覆盖；如果原测试假定两套数据源一致，增强断言并保留原行为覆盖。提交 `BATCH-05D ...`，更新台账及证据索引，正常 push。

#### 05E · 操作互斥与受控 Worker 验收（T05-02、03、09）

1. 沿用 v48/v62 正式生命周期、恢复及删除 Owner、权限/lease/attempt/fencing/CAS；不得绕过 Scheduler/Worker，禁止把直接修改状态字段冒充执行。建立统一的项目+actor+task_id 写入准入；批量进行时保护实际涉及身份，单任务和批量互斥；待核时只保护冲突任务，其他任务可以正常操作，不能通过新批覆盖原 pending 记录。确认后再写，发 POST 前记录身份。单项、批量、回执查询、任务恢复、插队、删除等方法与 UI 双层检查。无权限/身份不匹配必须在服务端拒绝，前端不是授权边界。
2. 同一任务批量停止503/断网后，从详情再点停止/暂停/继续/删除不得重复写；反向单项未知时批量也不能覆盖。测试网络超时、408/429、4xx 明确拒绝、5xx/断网、请求取消、服务端提交成功但客户端丢回执、部分成功/全部失败、planned 未发送、pending 恢复、重复点击、切换账号/provider/project、刷新、存储不可用。按已发送请求原身份读取，不盲重试；明确“观察到目标状态”并不等价于“本次动作已被服务端证明”，不得声称跨任务原子事务、跨设备恢复或全局幂等。必要时限制/标记不能验证的边界，保留正式工作台。跨设备持久批次系统如需新增，列为独立产品架构事项，不在本批擅自大改。
3. 用既有授权隔离 Worker/测试执行器及正式 Owner 验证真实状态写入/读回、pause/resume/stop 的实际进程行为、Checkpoint 可恢复/缺失/摘要不一致/其他项目、真实 attempt 身份和权限组合、实际优先级调度。若仅有隔离登记、mock Worker 或 CPU 测试执行器，应分别标注，不冒充真实 GPU 或生产训练。无环境时列出具体 FIELD_PENDING，继续可完成的代码和 CI，不阻塞后续视觉批，不启动生产 Worker。
4. 验收实际 POST 次数、同任务原 ID、账号/项目权限、进程状态及对应日志/回执。保留原测试，增加能复现缺陷的最小回归。提交 `BATCH-05E ...`，更新同一主台账、push。

#### 05F · UI/UX、真实深链与报告完整性收口（T05-06、08，G15–G18）

1. 恢复 Legacy 成熟布局及专业交互而非只凑字段。状态分组清晰、筛选区有独立表面及已应用条件、列表表头与列对齐、算法/任务名称为首要识别信息、任务 ID 作为次级信息可复制、进度/阶段/状态/优先级/剩余时间口径清晰，操作按钮重点突出、批量回执就地可展开，分页明确页码/游标和范围。避免列表首屏呈现无关技术 ID、大片空白、机械堆叠和过窄控件。390px 下允许表格内部横滚，但名称/状态/主要操作必须容易触达，整页不横溢；长名称和 SHA 使用可访问完整值及 tooltip。不得隐藏已有正式入口。
2. 创建三步保留弹窗，不跳页。第二步恢复易懂的训练模式选择卡片、资源/优先级/训练设置的明确区块，保留右侧/窄屏折叠的方案摘要；高级参数可折叠但常用参数直接可找。第三步摘要用清晰双区/适度单列分组，素材来源、角色、模型、关键超参及优先级可确认；请求配置和实际执行不混写。保留全部现有字段、原草稿/冻结/回执逻辑，勿重复改优先级 Owner。
3. 详情四 Tab、报告独立弹窗、来源返回、Esc 层级、焦点恢复。初始化回执链接 href 本身携带 `detail=data` 语义，普通点击、Ctrl/中键/复制链接、新窗口、刷新都回原任务；保留旧 URL，不删除原 CI 检测，增强路由与 DOM 断言。报告按 Val/Test/版本/历史/曲线观测/计划/实际区分，Precision/Recall/mAP50/mAP50-95/Epoch/最佳值/角色/产物/Checkpoint/异常样本/溯源/独立评测保持真实可读；0 与缺失分开。核对实际初始化 API 路径、响应 task_id/project_id、状态、attempt、SHA/核验字段；证据 JSON 不只写 200 或含义不明的 knownTask。
4. 使用现有 workspace token、Element Plus 共享控件、可用的 ui-ux-pro-max/Frontend Design skill（只有环境实际存在才记录使用）。限定毛玻璃在弹层/浮层/顶栏，正文图表和数据清晰；按钮层级、边框、圆角、间距、色彩、字体、Hover/Focus、动效/reduced-motion、Loading/Empty/Error、局部刷新与空末页统一。桌面 1440×900、390×844 必验；建议同批覆盖 1366×768、1920×1080、长内容及125%/150%实际或注明等效缩放；Legacy/SPA 同账号项目/数据/DPR/字体，逐动作截图与实看，不止截图存在。若嵌入入口可用，补宿主挂载/卸载及同数据复验；否则保留 PARTIAL。
5. 输出新证据包（明确固定 SHA、路径、视口、DPR、API 来源、请求/响应身份、测试名、截图/trace、SHA256 和人工视觉结论）；基线图及历史证据不覆盖。提交 `BATCH-05F ...`，更新主台账 G15–G18 对应矩阵、全局当前状态及历史分批证据，push。

#### 全批共同红线、CI 和回执

- 开发只在 `feature/external-algorithm-publishing`，PR #18 保持 Open Draft、现有 base；VERSION 42.24.592 不变；禁止合并/关闭、强推、破坏性操作、删除已有测试/入口。不要部署 A800、改生产数据库、真实新畅联发布或 BM1688 现场转换。
- 维护历史 Train 对独立 Test 终身排除（含 SHA 别名）、负样本 Train-only、首次纯负样本阻断、选中集/负样本池及冻结 SEL、TransferPlan/标签顺序、首训和继承基座、外部身份与产物/回执。仅修与本批相关 Owner，避免范围扩大。
- 本地执行必要类型检查、构建、最小定向复现/Chrome；全量回归尽量交现有 GitHub CI。每批独立 commit 与普通 push；精确 SHA 分开查 Push/PR；旧 SHA 不能替代新 SHA。仅 CI 等待时可以停，明确 run、job、sha 和待验证项，不制造无关提交。
- `docs/architecture/VUE_FULL_MIGRATION_MASTER.md` 是唯一 Vue 实时主台账。合并本节的独立审计内容，更新顶端最新 HEAD/CI、G17/G18 与有关矩阵，保留旧记录与旧截图，勿将 PARTIAL/FIELD_PENDING 改 VERIFIED。若上传版与最新仓库有差异，逐项追加，不覆盖更新的远端历史。
- 最终回执逐批列起始/最终 SHA、工作区、改动文件、缺陷 ID、复现与修复证据、实际 API/Worker/权限/浏览器测试结果、GitHub Run/Job/截图包和未完成项。无 Worker 环境/无证据直接写 BLOCKED/FIELD_PENDING；不以 mock 冒充真实业务。
- 05D–05F 完成后，GPT 独立复查代码与准确 SHA 的 CI，不要自行宣告全站 Vue 迁移完成。后续按 G01–G24 逐域验收，优先 G06–G12 素材/负样本/标注/AI/ZIP（已有部分实现），随后 G04/G05/G15/G16/G19/G20 与 G21–G24，现有 G02/G03/G13/G14 同样不得漏掉。具体优先级随下一次正式审计决定。

### 4. 台账写入说明

本轮 GPT 只读 GitHub、核对上传证据并生成本地完整主台账更新稿，未直接创建远端提交，避免与 Codex 的开发分支写入竞争。上游 3eceeaa 的原记录全部保留，下方新增审计及接续计划；该稿不代表新代码或新 CI 已产生。由 Codex 下一批按实际远端内容追加并正常提交。

### BATCH 05D · 统一训练读取

以 3eceeaa 为基线合入 GPT 审计。Vue 统一使用 v62 训练列表投影。实际 SQLite 定向测试覆盖 62 个训练身份、历史记录、重复身份、准备任务、异项目和四页往返，2 项通过。定向 Chrome 2 项通过，类型检查与离线构建通过。聚合上限 1200 个持久训练或准备记录，越界明确报错并保留完整工作台。1000 条性能和真实浏览器前进后退矩阵尚待取证。

### BATCH 05E · 同任务写入保护

单项操作在 POST 前按账号、项目、任务写入会话记录。批量待核身份阻止详情重复提交；单项待核也阻止同任务批量写。观察到目标态与服务端证明本次动作分开。Chrome 四项通过，包含批量停止 503 后详情暂停和停止均禁用且无新增 POST。Worker、GPU、真实 attempt、权限组合和 Checkpoint 恢复 FIELD_PENDING；跨设备和跨标签页无服务端互斥保证。

### BATCH 05F · 训练体验与真实深链

训练列表首列显示算法与任务，窄屏保留状态和固定操作，ID 仍可见且可从更多操作复制。创建第二步使用可键盘操作的模式选项及并列摘要，确认摘要在宽屏双列。报告回执 href 自带 detail=data，Chrome 直接访问链接验证进入原项目、原任务的数据与配置。初始化 API 追加响应项目身份，隔离 GET 记录任务、项目、状态、attempt、验证和可用摘要。历史任务没有真实初始化摘要，报告记录明确为历史。

Chrome 最终定向 4 项通过，类型检查通过。1440×900 与 390×844 同账号项目对照，列表和训练选项使用共同替身，另有真实隔离读取。已实看列表和创建截图。证据包 test-results/batch05def-evidence.zip，SHA256 D9F2528B51335B6B50023D11960E26FC3334FC1474DE70A34386B9267192441C。05D 2eb87f5e 首查仍有 Push 与 PR 在跑；05E 459f3faa 首查 Push 与 PR 排队。G15–G18 保留 PARTIAL。待核事项含 1000 条实测、完整分页浏览器矩阵、独立分组错误重试、全部网络与权限组合、嵌入宿主、缩放以及受控 Worker/真实 Checkpoint。投影超过 1200 个持久任务时需回完整工作台。

---

## GPT 独立验收 · BATCH 05D–05F 与下一阶段 G06–G12（2026-12-11）

### 1. 核验范围与裁决

- 固定 SHA `49ef1718f51e00e07010fad14705d28c468b2dde`。GitHub PR #18 Open Draft、未合并，head `feature/external-algorithm-publishing`、base `refactor/frontend-runtime-stabilization`；VERSION.txt 实际为 42.24.592。相对 `3eceeaa53701050234ae12366d853f4e8ad48103` ahead 3 / behind 0，12 个文件变化。开发者报告本地 clean，GPT 未访问开发者本地 Git。
- 本次 GitHub 查询返回精确 SHA Push 2 Run（1 success、1 in_progress），PR 22 Run（21 success、1 in_progress），0 failure。仍运行 [Push Frontend Runtime Stabilization 48750639645](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48750639645)、[PR Remote Training Runtime 48750648277](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48750648277)。不将前一 SHA 的 28 Push、22 PR 全绿继承；不假定本次 Push 仅有 2 项为漏跑，须核对工作流触发条件。状态 CI_PENDING。
- 上传 MD 原始 Git blob `aae73a005d7722019a0c6becce6a3621cab73050`，515 个 CRLF 规范化 LF 后为 `3c3dad1524fda166653314b18cf8bbd4006cee95`，与远端相同。ZIP 48 项，CRC 通过，SHA256 `d9f2528b51335b6b50023d11960e26fc3334fc1474de70a34386b9267192441c` 与台账相同。三批 .last-run.json 为 passed，但不单独证明测试具体数量。GPT 查看 16 张 matched 桌面/移动端配对截图汇总；未重跑本地测试或逐像素比对全部附件。
- matched receipt 证明同隔离 FastAPI、DPR 1、算法元数据正式接口、任务列表/硬件/选项/推荐 HTTP 替身。isolated receipt 只含隔离登记的 GET，任务列表请求 `reader_view=true&limit=20` 不含 `wall_view=true`。新初始化回执项目和 task 匹配，status historical，attempt 0，planDigest/receiptDigest null，verification.valid=false，TRANSFER_RECEIPT_MISSING。不能证明实际训练初始化、Checkpoint、调度或新 wall 浏览器真实闭环。
- T05-06 定向通过：真实 href 带 detail=data，保留历史深链。T05-01/02/03/04/05/07/08 部分完成。T05-09 FIELD_PENDING。G15–G18 仍 PARTIAL，暂不继续反复重构训练页面；必须处理下述真实安全缺口，现场和剩余视觉验收单独挂账。全站仍 PARTIAL。

### 2. 训练剩余缺陷与证据

| ID | 等级 | 证据/状态 | 必须处理 |
|---|---|---|---|
| T05-10 | P1 | TrainingTasks.vue 279–331：observeSingle 仅 stop/pause/resume 可结清；delete/promote/recover unknown 无对应结清路径。292–295 仅按 HTTP 状态认定拒绝，未像 batch 检查 outcome UNKNOWN。 | 用原 Owner 的删除状态、恢复状态与明确操作证据结清；不能把 404 当作删除证明，不能仅凭队列位置证明插队；不盲重试。验证 UNKNOWN 409、网络错误、刷新、错误身份与损坏存储。无正式可用证据时保留待核并提供安全人工核对，不新增伪回执。 |
| T05-11 | P1 | TrainingTasks.vue 300–318、572–601：恢复 POST 成功即 clear journal，之后仅组件内存 recoveryPendingTaskId；真实服务端能否拦重复尚未验证。runTrainingLifecycleAction 返回 Record 未校验实际业务回执；recover 只核对 task_id/ok。 | 持久保留已受理未完成状态直到正式证据结清；与未知状态区分。检查真实响应合同与任务身份，不将 2xx/目标状态冒充动作成功。|
| T05-12 | P1 性能验收 | training_wall_reader.py 41–78：每次全量有界读 100/页、逐任务读 payload（training_reader_views.py 67–80 最多32KiB/项），分批版本引用及队列位置；1200 上限仅持久任务，jobs(project) 另需核实；未证明慢。 | 隔离真实 1000 主任务+准备任务、1200/1201 边界、历史来源、同 ID/异项目；记录 cold/warm 列表/筛选/分页/刷新 p50/p95、SQL/文件 IO 数和内存，禁止静默截断。若需优化优先既有 Owner 的索引/有界摘要；不新建任务状态库、不改 Scheduler。 |
| T05-13 | P2 | TrainingTasks.vue 255、useTrainingLifecycleBatch.ts 62：任何待核批次全局锁新批次；会话 journal 只有一个。 | 保留不覆盖旧记录的保护；评估按任务冲突的多批次恢复是否能复用正式契约，未具备时明确提示限制和单项可用性，不为解除锁删除旧证据。跨标签页/设备契约单独决策，不宣称全局互斥。 |
| T05-14 | P2 验收 | isolated receipt 未带 wall_view；62 身份测试为隔离 SQLite/定向，不是完整浏览器。 | 真实隔离 Chrome 访问实际新 wall 参数，核对主任务集合、同 ID、Legacy-only 原详情、准备任务显式筛选、组合条件、四页刷新/前进后退/弹窗返回、列表故障旧数据与重试。|
| T05-15 | P2 台账 | 顶部当前状态与底部 05D–F 不同步，G15–18 矩阵未逐项更新。 | 更新顶部、矩阵、CI 与对应 SHA，旧历史保留。 |

附：training_wall_reader.py 9–16 对旧优先级归一化，68–78 durable 投影来自 task.priority；应实测不同 priority_scheme、缺失、队列位置、时间排序和显示态；79–91 分组主任务与显式准备任务口径要清楚。Vue 列表筛选用同一路径已改善，分组和列表不再两套 HTTP，但应明确联合失败及重试语义，不为原“独立重试”要求再造第二个数据源。游标为作用域哈希+offset，非不可变快照；活动记录变化时核对不丢不重的真实保证/提示。

固定 SHA 源码：
- https://github.com/jorsamj/aixunlianpingtai/blob/49ef1718f51e00e07010fad14705d28c468b2dde/frontend/src/app/TrainingTasks.vue
- https://github.com/jorsamj/aixunlianpingtai/blob/49ef1718f51e00e07010fad14705d28c468b2dde/platform_core/training_wall_reader.py
- https://github.com/jorsamj/aixunlianpingtai/blob/49ef1718f51e00e07010fad14705d28c468b2dde/frontend/src/composables/useTrainingLifecycleBatch.ts
- https://github.com/jorsamj/aixunlianpingtai/blob/49ef1718f51e00e07010fad14705d28c468b2dde/frontend/src/api/training-actions.ts

视觉：列表首列与窄屏固定操作有明显改善，第二步并列摘要、第三步双列合理。仍不同于 Legacy 独立面板与进度条、解释性训练模式卡片；Vue 窄屏名称截断，需可方便查看完整值。确认摘要应区分业务身份、模型/数据和技术配置。保持当前改善，不整体重做。嵌入式、高缩放、长内容、真实 Worker 与完整报告仍未验收。

### 3. 下一阶段源码预审（不是 G06–G12 全量验收）

| ID | 范围 | 固定 SHA 发现 | 裁决与验收 |
|---|---|---|---|
| A06-01 | G06 素材范围 | views/MaterialLibrary.vue 102–113 search 清除 filteredAll/excluded/revision，但保留 explicit selected；145–150 详情上一/下一张仅当前页。app/Materials.vue 20–44、70–93 将显式选中保存到 actor/project，filtered 另按条件恢复。 | 跨筛选保留明确选中可能是有意设计，不当作已证实缺陷。需显示当前页/其他页/其他筛选选择，确认写入精确范围；详情跨页是否为 Legacy 合同先核查后实现；选中与筛选全选不可混用。|
| A06-02 | G06 冻结/治理 | Materials.vue locationFor material-ai 对若干条件明确阻断，material-clean/治理另有 scope 合同；MaterialLibrary startDelete FILTERED 传 filters/exclusions，需沿 useMaterialDelete 及正式预检检查 revision 是否与用户原选集绑定。 | 不扩大范围、不悄悄丢条件，不能为了“可用”去掉限制；支持条件须由正式 API 合同证明。分别测 20k/30k、21万素材的有界页、排除、SEL freeze/consume、筛选变化和历史 Test 红线。 |
| A07-01 | G07 公共池 | PublicNegativePool.vue 62–112、208–260：公共池与从素材库入池共用 selected（200 上限），切换 catalog/category 直接 browse，不清理或分隔选中；确认提示其他页，但未区别另一个浏览域。 | 已确认代码共用选择，未复现真实误操作。定义同域跨页保留、跨域明确清理/分域或确认，确保入池/替换/移出不误用隐藏范围；保留原待核操作。刷新/返回/筛选时选择恢复和跨分类按正式合同。 |
| A07-02 | G07 公共池 | PublicNegativePool.vue 49–60、196 附近：初次顺序 fetchCategories 后 loadRows，分类读取抛错可使图库读取不执行。成员分页存在加载遮罩；确认时列表、版本、分类变化需查回。 | 分类与图库独立错误/重试（不把未知分类伪成空），过期结果不可操作，禁止频繁整体重绘；验证正式预检/CAS、GT 清理版本、部分成功、原 operation ID 恢复、跨项目和 Train-only。 |
| A08-01 | G08 ZIP | ZipImport.vue 45–99、147–166、175–218：仍使用 Legacy runtime、globalThis shim、innerHTML 生成弹窗、生命周期安装/恢复。 | 已确认不是全原生 Vue。保留 Uppy 与正式 ZipImportRuntime 数据/业务 Owner，渐进迁移展示层为 Vue/Element Plus；不得复制第二个任务/上传 Owner；旧模态兼容入口保留到真正等价。验证宿主切换、卸载、焦点、未完成上传、无重复轮询/写入。 |
| A08-02 | G08 ZIP | ZipImport.vue 45、109–119：MAX_JOBS=50、snapshot.jobs.slice(0,MAX_JOBS)；loadJobs 仅在列表空时显示错误，非空时可能静默保留旧列表。 | 50 条之外的可见性/查询/正式历史入口须明确，核实 runtime 的真实分页能力；不得无界加载；已有记录读取失败应明确 stale、可重试，不能伪装成功。 |
| A10-01 | G10 人工标注 | FormalAnnotations.vue 48–100：同数据集页、跨页、写后刷新；需核查过滤后原图离开队列、目标身份切换、草稿保护。 | 已有实现不重复做；真实隔离图+GT/CAS/保存下一张/撤销冲突、跨页、未保存、同名账号、长标签和键盘/画布缩放完整复验。 |
| A12-01 | G12 AI 审核 | AiReview.vue 23–140：冻结范围、GT 正式入库、切 scope 重置、会话可见性和快捷键；需进一步查 store、NativeReviewTransfer 等正式路径。 | 当前是待验风险而非已证实缺陷。三栏、候选/预测/GT 分离、批量确认范围、原 request ID、冲突、真实入库回读、未保存编辑不丢；快捷键不应穿透顶层弹窗。 |

源码链接均固定在当前 SHA，路径：
- frontend/src/views/MaterialLibrary.vue、frontend/src/app/Materials.vue
- frontend/src/app/PublicNegativePool.vue、frontend/src/app/NegativePoolCategories.vue、frontend/src/app/AlgorithmNegativePool.vue
- frontend/src/app/ZipImport.vue、frontend/src/app/MaterialUpload.vue、frontend/src/app/VideoTasks.vue、frontend/src/app/VideoStage.vue
- frontend/src/app/FormalAnnotations.vue、frontend/src/app/FormalAnnotationEditor.vue、frontend/src/app/AiReview.vue、frontend/src/app/NativeCleaning.vue、frontend/src/views/AiAnnotationCreate.vue、frontend/src/views/AiAnnotationTasks.vue

### 4. Codex 下一轮正式执行指令（05G + ASSET/ANNOTATION 批次）

你是主开发，GPT 为独立审计负责人。先 fetch 确认远端 HEAD；以 49ef1718 为已审基线，实际更新则比较，读取本台账及 R21、EXISTING_FEATURE_PRESERVATION.md、产品需求。上一轮 05D–F 已有实现，不重复建设。先查询精确 SHA Push/PR 和失败 job 日志；只修真实失败，不弱化已有测试。工作区非 clean 时保护现有改动，不 reset/force。每批独立 commit、普通 push、台账记录及必要定向测试，尽量同一会话完成下列相互关联工作；如果只剩 CI 排队可停止。以下为产品开发优先级，不是要求无证据地重写所有模块。

#### 05G · 训练剩余安全收口（小批次）

- 优先 T05-10/11：统一原任务操作记录的完整生命周期，持久区分未发送/已受理/未知/观察目标状态/正式确认/拒绝。原 Owner 验证 delete/promote/recover，不能在恢复请求受理后丢 pending；确认实际业务拒绝与 UNKNOWN 区别、刷新/切换/存储损坏失败关闭、错 ID。不可查清的请求保留原身份及可达核验路径，不盲发、不加虚假成功字段、不新造跨设备幂等系统。
- T05-12/14：在现有隔离测试/CI 做 1000 历史任务规模及 1200/1201 上限、真实 wall API Chrome 读回、分页恢复和错误；有证据的性能问题才优化。T05-13 挂账或小改安全提示，保持不覆盖旧 journal；T05-15 更新台账。真实 Worker/Checkpoint/实际调度/attempt 保留 FIELD_PENDING，不部署、不为现场阻断后续开发。训练视觉小修仅必要的名称、进度和模式说明，不全面再设计。

#### ASSET-07A · G06/G07 素材和公共/算法负样本池

- 逐动作对照 Legacy、独立 Vue、Embedded：数据集导航/目录、组合查询、状态计数、筛选标签、分页、网格/列表、图片比例、懒加载、错误图片、原图、详情、标注框、历史角色、批量选择/取消/反选/跨页/全筛选/排除/恢复/导出/改名/归集/删除/治理、算法负样本、公共池分类/成员/预检/回执。以原功能清册为准，未确认的动作先发现而非杜撰。已存在的直接复验。保持图片主导的专业 DAM 工作台，缩略图不裁信息，名称、标注与负样本资格、分类、入池时间可见；工具栏固定适度，窄屏折叠侧栏和筛选，弹窗稳定，合理留白。
- 重点 A06-01/02、A07-01/02。用户明确反对选中丢失、切页刷新、显示不全。定义跨页/跨筛选/跨域选择语义和可见计数，选择范围不可静默扩大；同域保留，跨域防误用。删除/归集/入池/训练/AI 使用正式 Owner，冻结前验证修订和身份、只用选中集/负样本池；负样本仅 Train，历史 Train 永久禁止进入同算法独立 Test（含 SHA alias）。不得清空正式 GT 来换取 UI 成功；只允许既有经确认的原版本 GT 转换。验证真实 SQLite/Chrome 写后读回、未知回执、部分成功、权限/跨项目。
- 大规模用现有 SEL/CI 证据和必要定向补测（20k/30k 多来源、21万素材目标），不无界获取图片或在 DOM 渲染全集。提交 ASSET-07A，证据截图、请求和正式范围、实际性能；未完成分列。

#### ASSET-07B · G08/G09 图片上传、ZIP、视频切帧

- 先补 A08-02 历史任务、错误保留、局部刷新与正式分页。A08-01 渐进迁移 ZIP 的展示层，优先高频标签映射/正负用途确认、稍后处理、错误/取消/恢复弹窗；保留同一 Uppy/ZipImportRuntime Owner 与原请求、文件摘要和会话，禁止两个上传/轮询执行器。实测嵌入宿主离开再进入不污染全局状态；若无法安全替换所有 Legacy shim，本批明确保留兼容范围与后续清册，不标原生完成。
- 真实小型图片/ZIP/视频隔离入库。ZIP 无标注评测集仍可见；空 TXT/缺标签/正负混合/原目录/标签 ID/稍后处理、实际导入数量、回执和素材来源一致。视频按原有三种模式、时间段/帧率、预览/筛选/排除/归集、失败取消和原 ID 恢复，不能只在 mock 模式下通过；不得将负样本用于独立 Test。UI 专业一致：上传队列阶段、每文件进度、重试、回执与历史任务、空错和恢复。提交 ASSET-07B。

#### ANNOTATION-07C · G10/G11/G12 人工标注、AI 创建/审核/清洗

- 核对人工标注与 Legacy 逐动作清册，保留原画布比例、目标框/类别、拖拽缩放、平移/快捷键、保存/保存下一张/确认无目标、撤销、标签选择、草稿与正式 GT 分层、跨页队列身份。测试真实图片和 AnnotationRepository/CAS 写后读回，不能以候选结果或草稿冒充正式 GT。未保存/提交未知时跳转、关闭、切图/项目、退出账号均保护，冲突按原版本恢复。
- AI 创建：正式可用模型、Prompt、参考图、选材冻结、范围继承、已选数量、重复提交/未知回执。AI 审核保持专业三栏（素材队列/主画布/审核与证据）；候选、预测、正式 GT、已确认无目标及未标注区分。逐图及批量正式确认、过滤全集与跨页排除、歧义/转移/清洗、不采纳/继续、部分成功和原 ID 恢复；不能让审核快捷键穿透确认弹层。复用 CandidateStore/AnnotationRepository、草稿审核 CAS 和正式业务接口。真实隔离 Chrome + 正式 GT 回读；未调用真实模型/Worker 分开注明。提交 ANNOTATION-07C。

#### 共同视觉与验收要求

- 以 Legacy 成熟工作流为基准，不复制低效视觉；保持菜单、弹窗/抽屉语义、按钮、全部权限与入口。使用现有 workspace token/Element Plus、实际可用 ui-ux-pro-max/Frontend Design/Vue Best Practices/Playwright 等 skills（仅记录真实使用），毛玻璃用于浮层/顶栏，画布和图片清晰。统一 4px 间距、16–24px 留白、明确主次按钮、危险确认、浅边界、动效/减少动态、键盘与焦点。不得溢出、工具条不盖图、弹窗底栏可达。1440×900、390×844 必验，1366×768、1920×1080、真实或明确等效125%/150%缩放及 Embedded 逐步补齐；同数据、账号、DPR、字体，实看截图而非仅文件存在。
- 每域记录 G/C/OF/UX/V/E 对应动作、API/Owner、权限、实际读写、截图/trace、测试名及精确 SHA；正常、空、失败、未知、部分成功、长内容、撤权、旧响应、刷新返回。不得删除已有测试或 Legacy 回退入口；不得把 mock、测试登记、构建、CI 或现场混为一谈。保留 G04/G05、G13/G14、G15–G20、G21–G24、G01/G02/G03 的后续全量验收，未核查不改 VERIFIED。
- 只在 feature/external-algorithm-publishing，PR #18 保持 Open Draft/base 不变，VERSION 42.24.592；不 merge/close/tag/force push、不部署 A800、不改生产数据、不真实发布新畅联、不做现场 BM1688。保留全部原有 SEL/GT、母模型资格/继承/TransferPlan/标签顺序、任务和产物安全红线。全量测试交 GitHub CI，局部最小复现、类型检查/构建、真实隔离定向；仅剩 CI 可停止，准确 SHA 的 Push 与 PR 分开报告。
- 唯一主台账 docs/architecture/VUE_FULL_MIGRATION_MASTER.md：保留原历史，本节追加并更新当前状态、G矩阵、批次状态，不另开平行总报告。最终报告逐批 SHA、实际改动、缺陷 ID、证据路径和 SHA256、测试/CI、残留；没有证据就 PARTIAL/FIELD_PENDING。GPT 本次仅只读核验与生成下载稿，未向 GitHub 写入；由开发者核对最新远端后合并，避免覆盖新历史。

### 05G · 训练写入保护

基线 49ef1718 实查 Push 2/2、PR 22/22 成功。UNKNOWN 409 继续保留单项待核，损坏存储阻断写入，恢复受理刷新后保持同任务锁，删除只以正式删除登记结清；插队及恢复无充分证据时保留待核并提供原 Owner 查询。类型检查、离线构建和三项定向 Chrome 通过。千条规模、全量 wall 浏览闭环、真实 Worker 与 attempt 仍待验收。

### ASSET-07A · 选择范围和分类降级

公共池和素材库跨域切换清除选择与入池预检，同域跨页继续保留。分类和图库独立加载，分类失败可重试；素材库区分当前页和不在当前页的显式选择。定向 Chrome 2 项通过，含分类 503、跨域清除和旧响应。真实隔离 Chrome 查看 1440×900 / 390×844；证据包 test-results/asset07a-evidence.zip，SHA256 3A2629D75878D8D00854FE17252EAD43D968A2CB79D09C81AFFAC71A8483E1E1。正式成员写后读回、GT/CAS、算法池及全量范围性能仍待复验。

### ASSET-07B · ZIP 历史显示与重试

同一 Uppy/ZipImportRuntime Owner，Vue 对已加载任务按十条展示，最多五十条。手工刷新失败显示旧记录与重试，完整工作台继续可达。Chrome ZIP 定向 3 项通过，覆盖刷新 503 后保留记录、重试、卸载停轮询和项目入口。已查看真实隔离 Chrome 的 ZIP 空态。后端全历史分页、原生标签与用途弹窗、真实图片/ZIP/视频导入及 Embedding 仍待验证。

### ANNOTATION-07C · 窄屏画布与审核弹层

人工标注在窄屏折叠素材队列，全宽画布保留原缩放、切图和保存 Owner。AI 审核在可见模态期间暂停全局快捷键。类型检查与构建通过。定向 Chrome 3 项通过：AI 审核分页、候选检查和弹层快捷键，视频上传两种回执恢复。已实看真实隔离人工标注收展、ZIP 空态及 HTTP 替身审核三栏。证据 test-results/annotation07c-evidence.zip，SHA256 47C74AA3E5ECF96586B5E5CFD7B26AB6B67D14EFBCDA79899CE941953361743C。未验证真实 GT/CAS 写入、AI 创建和清洗闭环、真实模型、全量 Legacy 配对及 Embedded。状态 PARTIAL。

### 2026-12-11 · 批次提交与 CI 首查

| 批次 | 实施 SHA | Push | PR 首查 |
|---|---|---|---|
| 05G | `0c922c6dffba80cffc48b0f1065690a758141759` | [排队](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48754829851) | 12 成功、7 运行、3 排队 |
| ASSET-07A | `e645bed7a29baf6a2b4a92ee6b7ed4229cc1aa3b` | [排队](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48755428432) | 12 成功、3 运行、7 排队 |
| ASSET-07B | `c8c9d1f7e43cf3750a153754e34a9eff903876b0` | [排队](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48756173668) | 1 成功、20 排队、其余尚未返回 |
| ANNOTATION-07C | `d29b25b460f760527343a9b97d5e07f361872e00` | [排队](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48756952301) | 1 运行、21 排队 |

05G 补核正式恢复响应字段。仅在请求标记和动作均匹配时展示已受理；同任务的 HTTP 200 缺少受理凭证时保持原任务待核。类型检查、离线构建及真实 Chrome 的三项 HTTP 替身回归通过，覆盖合法受理、503 和 200 缺少受理凭证。补交提交的精确 CI 结果待核。

## VUE-MIGRATION-08 · 2026-12-11

- **05H** `c37b40e7acb82a2043cbc5f65a6c470b585a6ed6` 及其后置证据保护提交。v48 `runTrainingLifecycleAction` 按暂停、继续、插队各自的任务记录字段判断回执。详情内显示反馈，单条未知回执不会仅因列表状态变化就清除。Chrome 使用 HTTP 替身覆盖 200、202、409、503、断网、错配、回执缺字段与刷新。恢复接口的 `completion_handshake` 来自 `failure.json` 失败描述；现有投影没有绑定原受理 attempt 的成功凭证，继续保留锁、查询原任务并标注终态待核。真实 Worker 和 Checkpoint FIELD_PENDING。
- **ASSET-08A** `344f31b45cac58fe7ce1fa1d08610e2c92e7d4aa`。选择只在读取公共成员的项目、主体、筛选以及素材、标注、池修订匹配后恢复；缺少修订不持久化。Chrome 验证刷新恢复、池修订变化、跨域和原 operation ID 恢复。现有负样本和素材并发定向后端测试通过。素材目录入池选择、浏览器真实增删改成员核验及 SEL 大规模验证继续 PARTIAL。
- **ASSET-08B** `1fb4187e7666d58e53fa27b78fec74bb3d1edfd1`。v19 任务历史未提供服务端分页参数，页面明确近 50 条镜像范围，由原 Runtime 保持联网所有权。单 Owner 定向测试 5/5，Chrome 2 项通过。后端小样验证 ZIP 所选文件提取、确认空标注语义和视频上传任务幂等；原生标签及用途弹层、浏览器真实导入依旧 PARTIAL。
- **ANNOTATION-08C** `92445e2fb9812b03a67c8062ee173033687be6a9`。无法保存请求日志时阻断正式写入。Chrome 验证失败期间无 POST，恢复后仍只发送一次，保留原 CAS 路径。隔离 API 验证 AI 草稿冲突、冻结过期与人工确认后的选中目标正式 GT。人工 GT 的真实浏览器验收、AI 创建和清洗闭环仍为 PARTIAL。
- **UX-08D**。同一隔离项目、账号、DPR 1、合成素材，Chrome 手工查看 Legacy、Embedded、Vue 两视口。Embedded 筛选图标由裸 SVG 固定在文字尺寸，两种视口复拍通过，无整页横向溢出。Embedded 的统计提示仍显示只读入口限制。其余工作台三端对照待补。证据 `test-results/vue-migration08-visual-evidence.zip`，SHA256 `0934C51BEEA9CC3496D6FDC8FB8E2788E720C3CA714C9559D973AB0C2C71E054`。

本地类型检查和离线构建通过。窄范围 Node 定向 8 项、后端 pytest 28 项通过。基线 a93a18a9 的前端 Push Job 有 1/1912 单测失败，阻止构建，随后 Artifact 报告缺文件。修复刷新源码断言并保留单 Runtime 验证。最终 SHA 以 GitHub 首查为准。

## VUE-MIGRATION-09 · 2026-12-11

| 批次 | 提交 | 证据和未完成项 |
|---|---|---|
| 09A | `4bf6bdb5ead4ad8d3babb9faf0c573616277231c` | 检查点分支在现有 Worker 写入带 task、project、attempt、检查点 SHA 的受执行身份保护证据。成功投影同时校验权威终态及 result ref，旧 attempt、错任务、错项目和缺凭证在定向测试中拒绝。现行 `TaskRepository.retry` 缺少 operation ID 与预期 attempt 的原子绑定；受理锁继续保留，现场 Worker/Checkpoint 为 FIELD_PENDING。 |
| 09B · G06/G07 | `5eb5087f9fc8bcbae843d330fa41a405352fe226` | 公共池按原写入修订和显式 ID 独立读回。隔离 HTTP/SQLite 验证批量加入、改分类、移除、幂等回放及旧修订 409。Chrome HTTP 替身验证成员错配时不解除待核。素材目录显式选材沿用项目账号槽位，读取到同一正式修订后才恢复。20k/30k 完整引用消费用例均已收集，规模执行交现有 CI。真实并行更新与端到端浏览器增删改待验。 |
| 09D · G10/G11/G12 | `de59ba5e5a23e57a42ff08f7e55c4d0740f8e6f1` | 人工标注 CAS 应答后独立读回当前原图代际、版本、标注范围和框，核对后才释放待核和继续下一张。实际隔离 FastAPI 检查正式版本及框持久化，Chrome 以 HTTP 替身覆盖成功应答后旧读、断网及刷新。AI 创建、审核与清洗完整业务链仍待验，实际模型/Worker 为 FIELD_PENDING。 |
| 09C · G08/G09 | `38a12b784598f958e862e69bc377d82e34902676` | 原 Runtime 继续唯一取数，Vue 原生呈现任务进度、结果和失败。完成状态去除残留的旧进度。Chrome 双视口核对结果和 Escape；最近 50 条仍有明确范围。原生标签、用途及文件夹归集未迁，真实 ZIP/视频导入本轮未验。 |
| 09E · G06–G12 | 清洗工具栏与本次台账同提交 | 导航和操作独立排列，刷新降为辅助，窄屏仍保留回原工作台链接。隔离 FastAPI 合成项目用 Chrome 捕获 16 个 Vue 入口的 1440×900、390×844 共 32 张截图，未检测到整页横向溢出。已查看代表页面、清洗前后及 ZIP 双视口。AI 审核详情、训练详情/报告及完整 Legacy、Embedded 配对待验。 |

TypeScript、Vite 离线构建、Node ZIP owner 定向 5 项、Chrome 定向 7 项均通过。pytest 分组 44、2、19 全部通过，其中正式标注 HTTP 路径有一次复验。生产环境、GPU 和真实 Worker 均未用于验收。

证据包 `test-results/vue-migration09-evidence.zip`，SHA256 `B1406F174AC01E665270CE5D52245BD90A397289568D67043BA4276C4500F045`。工作台截图来自真实隔离 FastAPI，ZIP 回执截图使用 HTTP 替身。

## R19 · A0/A1 与 A2 增量

- **基线** `d360ee8dbbc9ce3101f50bfe2852b09760d239f8`。GitHub 返回 Push 1 失败，PR 21 成功、1 失败。失败日志确认 ZIP `openTask(taskId)` 旧签名断言，以及图片上传后 5 张、删除结算后 2 张的选择回归。P1Z 依赖 `frontend` 成功，新 HEAD 仍需托管 CI 实际执行。
- **10A 素材与池入口** `f79950b01cf4a0543c609fb451fa5dabec95bde6`。上传和任务中心写统一的 ID/revision 对象，素材库与算法池按同一协议读取，并通过已有成员汇总接口核对明确 ID。缺修订的旧数组无恢复资格。删除只移除有逐项成功证据的成员，终态按最新目录查证剩余 ID。真实隔离上传核对 5 个回执 ID、池往返与删除预检范围。隔离 Worker 中注入两项失败，核对退役 1 项、恢复 2 项以及游标重复和范围错配保持待核。
- **10A／10D ZIP 增量** `90d749a3ad0dd8514f0fc893a271963591905cd5`。原 Runtime 按原任务 ID 读回，Vue 深链打开原生详情，取消确认只向原任务提交。Node 和 Chrome 覆盖原 Legacy 行为、Vue 进度与终态、Escape、核验失败、取消与刷新。隔离小 ZIP 已用现有标签确认入口验证正式入库。标签映射、混合用途、逐张用途和文件夹归集仍经过既有确认工作台，10D 保持 PARTIAL。
- **A2 母模型目录** 本段同提交。R19 01/02 作为桌面表格、四项摘要与手机清单参考。五项筛选依据已读取资产字段，页面注明摘要统计的是读取范围。03/04 详情保持当前证据区，移动端用例保证关闭控件可见。训练创建内的母模型校验链接增加资产页签深链，原无参数环境入口仍有效。上传和扫描专用交互、安装绑定及训练草稿往返继续 PARTIAL。目录截图使用隔离 HTTP 替身，记录 1440×900 整改前后和 390×844 整改后。
- **剩余**。10B 在 `training_recovery_api.py` 调用 `TaskRepository.retry`，当前只在终态 CAS 下重排任务，缺少操作 ID 与原/目标 attempt 的原子结清。安全核心改动保留独立授权边界，真实 Worker 与 Checkpoint 为 FIELD_PENDING。10C 公共池并发、跨标签页、20k/30k 精确 SHA CI 待补。10E 保留 09D 的人工 GT CAS 与读回，完整 AI 候选、消歧、清洗和恢复待验。10F 仅完成新证据采集的部分范围，旧 09 包曾可列目录，随后被根目录 Playwright 清理默认产物目录时一并移除。
- **本轮视觉包** `R19-visual-evidence.zip` SHA256 `F5AA47638CF5337719DED0580A97F18C2C68854F12308F6325C450569DA4A9CA`。含母模型目录和资格详情、真实隔离上传后的素材库、ZIP 详情和取消，以及 R19 对应目标图。素材库前后截图分别使用旧 JPEG 测试数据和可解码的合成图，用于比较布局与操作可达性。图库全量视觉及 17 的映射/用途确认仍待补齐。
- **A3 窄屏图库** 本段同提交。390 像素视口保留上传、ZIP 和标注动作可见，目录、任务和治理收进同一可展开区域。批量工具按需展开，首行两张等比图进入首屏。定向用例使用可解码的隔离 JPEG，继续核对上传的 5 个正式 ID、池往返、上传任务入口和删除预检。公共池视觉、图库全状态和工作台三端对照继续 PARTIAL。
- **10E 定向复核**。精确本地 `c3371633` 的 Chrome HTTP 替身四项通过，涵盖切项目时拒绝错配候选、正式入库范围约束、清洗跨页全选与排除、原清洗剔除计划身份。真实模型、Worker 和完整清洗闭环保留 FIELD_PENDING / PARTIAL。


## VUE-MIGRATION-11 · 2026-12-12

- **11A** `6ec93894`。取消测试对齐 Vue 显式确认后的 `skipConfirm=true` 原任务调用。任务中心深链先读回原任务。没有待确认标记的旧任务继续显示详情，避免被卡在空确认页。
- **11B** `48930a35`。工作台直接消费 ZIP Runtime 的审阅读模型，保留分片与任务 Owner，去除 Vue 的 innerHTML 和全局弹窗桥。隔离浏览器验证标签分页、新建标签、正负混合、空 TXT、缺失 TXT、原任务 ID 与 3 个正式成员的读回。保留完整旧工作台维护回退。单图用途、正式影响预检和完整续传浏览器矩阵待补。
- **11C** `89913c40`。样例 01–05、21 对应目录、四状态四页签、确认上传及资产固定安装。安装 POST 的可选摘要由既有 API 校验，摘要过期在查节点前拒绝。正式隔离 UAT 的本机包探测在 30 秒超时，摘要防护的定向 HTTP 用例通过。扫描完整交互、未知安装跨刷新、训练草稿往返与真实 Agent 待验。
- **11D** `4526efde`。样例 06/07/23 对应桌面大图、窄屏双列、卡片低频动作及正式详情 Owner 的页外查看；48 项 HTTP 替身图库验证布局和页外读取。公共池独立重整和双标签并发仍待开发。
- **11E**。检查素材库往返原标注台、CAS 应答后独立读回、断网及旧目录修订。完整 CandidateStore 与清洗闭环及模型现场证据仍待补。
- **证据**。本轮 ZIP、母模型与素材目录的截图和 manifest 放在独立证据包 `R19-migration11-evidence.zip`。HTTP 替身、隔离真实后端和 R19 目标图分别登记。匹配夹具的全套整改前与 Embedded 对照仍未完成。


## VUE-MIGRATION-12 · 2026-12-12

- **12A** `9d5bd9b2`。Vue ZIP 完成回调仅刷新当前项目标签，Legacy 保留按项目和页面限定的标签、素材刷新。宿主对象保留，离页仅摘除当前实例。44 项 Node 测试及宿主 Chrome 验证通过。SEL 定向测试核对一个正式引用、一个配额、无暂存或失败发布、原请求重放及后续权威拒绝。
- **规模证据**。开工 SHA 的 Remote Training Runtime 中，用户独立核验 Ubuntu 同组 45/45、Windows 同组 44/45，失败为配额竞争断言。20k/30k 用例验证有序完整冻结、摘要、重放和引用 Payload 校验。该参数化用例未实际运行大规模 PREPARE handler。该组另有 10,000→9,500 的 PREPARE 隔离消费用例。P1Z 新 SHA 仍待 CI。
- **12B** `820c9cf4`。R19 17 实现桌面双区、摘要、初始样本与固定底栏，真实小 ZIP 混合结果定向通过。现有 API 的逐图路径只用于限定成员，不能表达逐图用途或签名影响预检，本次保留原正式合同。
- **12C** `4fd6f4e3`。统一普通与详情安装入口的 SHA256，按登录主体持久化待核范围，408/429、409 与未知回执保持保护。HTTP 替身复验 429 后刷新且仅一个 POST。缺少按客户端 ID 查原操作的服务端协议，未知记录不能仅用相似列表项结清。扫描、传输实际百分比及训练草稿往返待补。
- **12D** `558f2c5f` 及后续验证。公共负样本池使用正式素材详情和原图查看。真实隔离浏览器验证两个标签页、旧池修订 409、失败无回执、精确 ID 正式读回及刷新。多分类跨域和部分成功仍待专项验收。
- **12E / 12F 定向回归**。三项隔离 API 测试覆盖候选草稿 CAS、原转移请求恢复和 TRAINING_PREPARE 修订漂移保护。未新增清洗或其它业务域实现。执行安全核心保持独立授权。
- **视觉证据**。`R19-migration12-evidence.zip` 记录 ZIP 17 和公共池 08/09 的实测状态、视口及夹具。截图构建时含待提交修改，未形成同夹具的全套前后或 Embedded 对照。

## VUE-MIGRATION-13 · 2026-12-12

- **基线** `597e378f299b619a5931ecd142ead1f563244feb`。开工时本地、远端一致，工作区干净。Push 的 ZIP Import Durable Runtime 和 Label Normalization Contract 已成功，Frontend Runtime Stabilization 当时进行中。PR 的 Remote Training Runtime 后续核实 4 个 Job 均成功，包含 Ubuntu 和 Windows preparation-contract。 [基线 P1Z 相关运行](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48907209837)
- **13A–13C · LOCALLY_VERIFIED**。`e8ceab79`、`0d11e058`、`764c0d6d`。公共池四列图库、筛选标签、跨页已选复核和分类管理弹窗落地。分类选择器同时覆盖算法池、训练、ZIP、AI 审核转池及视频帧归类。算法浏览显式请求 `membership_scope=algorithm`，后端在分页和计数前按实际成员关系过滤。既有项目级浏览继续读取全部公共成员。分类新增、改名、停用均有 API 读回，已关联类别停用后两条关联仍保留。双页旧修订返回 409，失败操作没有成员回执，最终正式读回确认成员移出。300 个分类、失败恢复与跨页竞态另有 HTTP 夹具验证。
- **13D · LOCALLY_VERIFIED**。`e5f6402c`。训练负样本在原选材弹窗内按图库展示，公共池和算法池冻结记录分别恢复。定向测试核对 `confirmed_negative` 与 Train 请求、独立来源冻结、排除、补充、正式合并和丢失回执后原请求重放。大规模 PREPARE 证据仍按准确 CI 和既有隔离用例口径记录。
- **13E · PARTIAL**。`a9a3bcd4`、`3b33ebe5`。紧凑映射、批量设置、可搜索目标、按需新建及样本框预览落地。两条真实隔离浏览器用例分别读回两张图三框和三张混合用途图十框，并验证原任务恢复、正式标签和空／缺失 TXT。逐图用途和签名预检为 `BLOCKED`，当前 `V19ImportStartReq` 的 `selected_paths` 只约束成员，服务端在提交时从类别／分组规则生成 `image_rules`，缺少独立逐图意图字段以及与最终写入绑定的已签名影响回执。
- **13F · PARTIAL**。干净截图检出及 SPA 构建 `ff39ca009846646f209afc326245f16201fad402`。隔离后端浏览器 4 项、HTTP 夹具浏览器 10 项、隔离 API 3 项通过。证据包 `R19-migration13-PC-evidence-ff39ca00.zip` SHA256 `D7F5F990F1AF4F7DE7A3071EA64001AA6639F8C75578FD70017123A0ED4DD652`。包括图库和 ZIP 的 1366×768、1440×900、1920×1080，公共池侧栏两态共用同一夹具，48 张可解码图、正式四页与页外原图。Embedded 算法池和训练截图来自 HTTP 夹具。仍缺同数据整改前对照、125%／150% 真浏览器缩放及完整分类规模和异常态矩阵。
- **待核与接续**。分类写入在请求前按 provider、账号及项目保存本地操作身份，成功列表读取只供核对现状。若要结清未知结果，分类 Owner 需在原事务内保存绑定请求身份和修订的回执，并按同一身份查询。当前 v61 分类写入没有该合同，待核继续保留。既有分类 DELETE 语义本轮未改。13G 的 AI 转池夹具验证了原范围、排除、回执查询及撤销，人工标注、清洗、母模型安装原操作查证、扫描登记、训练草稿往返及其余业务仍待完整收口。真实 Agent、Worker、GPU、BM1688 保持 `FIELD_PENDING`。

### 紧急补充 · PC 表格与控件

- ZIP 改为六列语义表格，52px 常规行、本页全选和半选、跨页选择、按需批量栏、独立样本预览。右侧纵向摘要只显示服务端已读取的扫描证据，待确认类别可直接定位。工作台正文与表格分别滚动，分页和确认按钮在缩放场景保持可见。
- 共享 PC 样式统一表头和分页的收缩规则。算法库、标签、母模型、训练任务、公共池、算法池、分类管理与训练选材调整相应列宽、长名称提示或控件位置。1280×720 实际查看后，继续压缩算法池算法查询栏与训练选材工具栏，并固定训练选材底部操作。
- `ec768984ac82bf0692ad808dcdf528219a996928` 的类型检查、离线构建、真实隔离浏览器 4 项和工作台夹具浏览器 7 项通过。训练选材在测试夹具修正 `757042c2` 后再通过 1 项。ZIP 和公共池覆盖 1280×720、1366×768、1440×900、1920×1080。ZIP 在 1280×720 的 Chrome 临时配置中实测 125%／150% 浏览器缩放，断言 CSS 宽度、DPR、首行和分页边界。旧截图显示 150% 时表格落入底栏下，改版后同夹具取证显示表格及分页均在底栏上方。其余页面为定向普通视口检查。
- 证据包 `R19-migration13-PC-layout-ec768984.zip` 包含 40 张截图，SHA256 `6FFAAB237A3AEE1FC6B4A6450C4DFEB8CB4B1F0D22CDCC53FFE9020A67020400`。`manifest.json` 逐图记录检出 SHA、像素、浏览器缩放及证据类别。逐图用途、正式签名影响预检与其余迁移验收仍为 PARTIAL。
- 前一推送 `1a4dac4f658eb6dd4466b3cbf95ff935ef8f37cf` 的 Training Material Picker 失败。Chrome Job 的 `static/vue-app` 未构建，导致 SPA 入口无法挂载。`0b6ab790` 在现有 Job 中补齐离线构建步骤，新 SHA 以托管 CI 为准。 [失败 Job](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48911833375/job/150428898170)

## VUE-MIGRATION-14 · 2026-12-12

| 批次 | 实现与定向证据 | 状态和边界 |
|---|---|---|
| 14A | `dda3cd0e` 按基线失败日志和本地 trace 核对 DOM、素材仓库修订及 v48 暂停、插队正式回执。补足四个用例依赖的字段和入口定位。重跑四项均通过，保留原受理确认、未知结果和不重复提交断言。 | LOCALLY_VERIFIED。托管前端和 P1Z 按精确交付提交查证。 |
| 14B–C · G07/G15 | `5c5a8bac`、`00e2467f`、`a3f52cb2`、`3c56b7ce`、`3c054b07`。公共池紧凑四列、分类停用明确确认。算法池用有界远程选择器，修复 Embedded 浮层组件注册，原生导航有清晰间距。训练选择首排、分页和确认同屏，复杂来源进范围详情。公共池隔离 48 图四页、跨页选中、正式原图和旧池修订得到验证。算法池以同一隔离 API 读取 48 个成员。训练选材以 48 图四页 HTTP 夹具验证跨页、冻结与补选，100/300 分类为 HTTP 夹具。 | LOCALLY_VERIFIED，分类规模的正式 API 验证、三种宿主全状态配对及非 ZIP 真缩放仍为 PARTIAL。 |
| 14D · G08 | `019a0b94`、`278eec0f`、`a6b6a79f`。六列映射保留，确认表展示原始类别、实际目标标签/分类和新建状态。目录归集可定位，任务 ID 在详情复制。四组 PC 视口复拍，1280×720 的 Chrome 125% / 150% 真缩放下两条映射记录、分页和底栏完整可见。隔离 API 复验两张正式标注图及三张混合用途图写后读回、空 TXT 与缺失 TXT。 | PARTIAL。当前 v19 无独立逐图用途意图，也无与写入绑定的签名影响预检。页面明确待核验，不将类别计数当去重后实际图片数。 |
| 14E · G03/G04/G14/G17 | `79da367c`、`da201f94`。算法库保留卡片，限定宽屏内容跨度。母模型工具同排，安全校验和公共资格区分。标签轻量概要，80/300 条夹具检查末页及长名，引用保护回归通过。训练详情保留四页签和独立报告，技术诊断与工作日志分开。 | PARTIAL。母模型扫描/安装、训练草稿往返及真实活跃任务的完整验收仍待补。 |
| 14F · G12/G23 | `d158511c` 清除旧清洗预检失败，范围变化和重新预检后以新结果为准。定向覆盖预检 503、有效新预检、排除及原剔除计划。 `48616e50` 修复存储导入阶段枚举与邻列重叠、缺值显示。定向核对原扫描、质量确认、类别映射与索引确认请求。 | LOCALLY_VERIFIED。真实清洗 Worker、正式存储和生产数据为 FIELD_PENDING。 |
| 14F · 其它业务 | 实际隔离 Chrome 验证人工标注画布和确认无目标后的正式读回。HTTP 夹具复核登录、总览/质量、素材数据集移入核验、视频上传任务原身份恢复、AI 创建冻结与原请求恢复、历史 Train 精确冻结、外部历史版本继承、报告、母模型评测、独立评测冻结、转换历史、交付待核、平台对接和节点。 | PARTIAL。仍需补 G01–G24 全状态与未覆盖的 AI 配置、难样本、正式模型/节点等业务证据。 |

PC 证据包 `R19-migration14-PC-3c054b07.zip` 含 139 张图，SHA256 `83ACF7D5EF04418CA9411F9B21F495C850F09F69AEA9ED4D37E810D8013B1F97`。清单逐张记录检出 SHA、图像尺寸、浏览器视口、缩放、证据类别和图片摘要，SHA256 与 ZIP CRC 均核对。首轮实际查看后修复训练分页遮挡、Embedded 浮层、ZIP 高缩放裁切、母模型工具栏、算法池导航和存储状态挤列，复拍查看代表页面。R13 截图配对的任务 ID 与项目 ID 由隔离环境重新生成，训练密集夹具和 R13 两图数据有差异。手机端未纳入验收。整体保持 PARTIAL。

14F 的 G06 补验 `0be4f829` 将范围单选与预检、执行拆成两行。四个 PC 视口配对取证，查看 1280×720 前后，原数据集修订、选择修订、断网后按原请求 ID 核对及逐项结果均通过。独立定向覆盖场景检测读取、AI 转池原预检与回执恢复、母模型缺安装能力和未知回执。补充包 `R19-migration14-PC-dataset-0be4f829.zip` 含 12 张数据集与 AI 创建截图，SHA256 `7B048363E5F32C03685B34B0F574C0FC6BE5C5E4CFBBA134A95B35BE82EC4C37`。

## VUE-MIGRATION-15 · 2026-12-12

- **15A · LOCALLY_VERIFIED**。起始 `0147a29db1b9bac4c4937c7e88806b74df7139d4` 的导航分片 2 一项失败，frontend 两项失败，P1Z 跳过。复现后统一算法池继承选择计数 DOM，真实隔离 Chrome 校验五个原上传回执 ID、原修订、进入与返回、删除预检、入池请求的精确成员、原操作回执和正式池成员读回。原上传及入池各只 POST 一次。丢上传回执和部分删除另有原隔离用例通过。训练选材两项定向用例通过，确认展开范围可达原深链，并以短页验证显示服务端总数。已查看五图写后截图。 [起始 Push](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48936310134)
- **15B · G07 · LOCALLY_VERIFIED**。在现有 SQLite 负样本池事务中复用原操作证据表，类别新增、改名与启停采用账号/provider、项目、原操作 ID、请求字段和修订绑定。原操作 GET 可恢复，列表刷新不解锁，旧浏览器日志仍保持待核。相同操作重放、不同意图冲突、跨账号/provider/项目隔离及失效修订验证通过。隔离 FastAPI + Chrome 注册 100/300 条，验证末页、中文键盘检索、长名称、丢响应后按原件查证、重复名称、停用后多分类关联读回。原 HTTP 夹具和 API 12 项通过。PostgreSQL 不开启新增回执合同，旧调用保持原接口。
- **15C · G18/G19/G21/G22/G23 · LOCALLY_VERIFIED**。训练报告区分主导航、独立评测二级视图和动作，保留跨任务打开及原报告和溯源；类别表压缩列宽并固定诊断。转换详情优先身份/进度、验证与交付，原始状态、源模型 SHA 与复制保留。平台对接四分区，连接双列；存储按来源、归档、生命周期和导入分区，保留原危险动作与引用保护。HTTP 夹具核查报告和冻结证据、转换旧/新入口、配置保存回滚、存储扫描及原确认请求。实际查看首屏后修复主按钮文字对比、诊断动作裁切。交付和真实远端平台仍 FIELD_PENDING。
- **15B · G08 · LOCALLY_VERIFIED**。原 v19 Owner 提供逐图正负、待处理与排除，有界扫描列表沿用原任务。Vue 现代分片任务要求正式影响预检。签名绑定账号/provider、项目、任务、源 ZIP 与扫描摘要、映射与逐图意图、标签身份、分类/素材修订，有效期十分钟。入队与最终素材事务两处核验。保留旧任务合同，预检已启用的任务不能退回无签名确认。负样本关联仍由原分类 Owner 独立提交、报告和恢复。真实 Chrome 覆盖三图混合、缺失 TXT 逐图入池、空 TXT、无签名/改意图/修订变化拒绝、排除预检、重签与原任务重放，读回三张正式素材和精确负样本 ID/分类；人工标注与原标签写入渠道保持。
- **15B/15E · G04/G24 · LOCALLY_VERIFIED**。现有母模型安装受理支持账号/provider、原操作 ID、资产、节点和 SHA256 绑定，保存同一不可变安装请求。等价在途任务复用形成自己的查证回执，同一操作改意图拒绝。隔离 API 证明原任务只有一条、相同提交与原 GET 返回同一身份、跨 provider 查证拒绝、摘要过期在查节点前拒绝。HTTP 夹具复核 429、跨刷新只读恢复；未核验到受理记录时保持待核。旧无 ID 调用兼容。Agent 分发、传输及现场安装资格为 FIELD_PENDING。
- **15D · G10/G12 · LOCALLY_VERIFIED**。用可辨识照片在实际隔离 Chrome 绘制人员与头盔两个框，其中一个贴近边缘，撤销、重做、快捷保存后从正式 API 读回两类并重新打开。清洗仅重排范围、规则及确认动作，保留单独删除确认。隔离后端的正式 AI 指定范围写入、实际清洗 Worker 与浏览器跨页排除/原删除计划定向通过。真实外部模型和完整异步业务矩阵待验。
- **15D/15E · G09/G15/G16 · LOCALLY_VERIFIED**。在干净应用构建 `3982b5e1` 上复验 ZIP、100/300 类和 Legacy/原生视频三条隔离 Chrome。实际本地 Worker 从小型生成视频切出五帧，原生按范围排除一帧、正式写后读回。训练与母模型四条夹具验证原 provider、账号会话、历史 Train 精确冻结提交、无历史拒绝非法草稿和外部继承基座只读。母模型隔离扫描使用临时目录。
- **15F · G13/G20 · LOCALLY_VERIFIED**。`3982b5e1`、`39e3df8e`。AI 辅助配置折叠安全说明，保留诊断、编辑、停用与删除。查看 1280×720 截图后收紧行内动作并以自然语言显示协议，再用 Chrome 复拍确认。真实隔离配置保存、刷新及重新编辑，读回隐藏凭据。服务端拒绝删除有冻结引用风险的配置，停用后原配置精确读回。G20 在隔离服务验证原候选及冻结训练溯源，浏览器端的版本切换、部分采纳和独立 Test 组合仍待验证。
- **PC 截图证据**。`R19-migration15-PC-39e3df8e.zip` 含 63 张图，SHA256 `E581FD4555A1B106C1F8D0CE1FEF53ADC94BE9170A9E349914879EC9FFA9ECBF`。逐图校验 SHA256 和 ZIP CRC，清单区分隔离真实 API、生成视频、本地照片和 HTTP 夹具，分别标注关联变更、可确定的干净检出、图片尺寸及真缩放。ZIP 覆盖四个 PC 视口及映射真缩放；以 1280×720 检查确认、分类末页、视频、AI 配置、转换和人工标注等关键状态。母模型、报告/对接/存储的真实权限与历史、其它页面高缩放同条件配对仍为 PARTIAL。

## VUE-MIGRATION-16 · 2026-12-12

- **16A · R15-01 – 06**。`6464b524`。安装测试以本次新增 ID 集合核对唯一系统任务、两个操作 ID、不同请求、跨账号/provider 和原回执。训练用例在慢正式基座响应完成前验证草稿仍为空，完成后建立合法默认并复验整个草稿对象及唯一提交。浏览器 runner 使用临时随机 Fernet 密钥和隔离加密文件，保留 Keyring/SecretStore 安全合同。Node 定向 48 条通过，训练创建与真实 AI 凭据 Chrome 两条通过。母模型同文件本地两项通过，另一本地 Ultralytics 探测 30 秒超时，按对应 GitHub 任务确认。 [开工前端失败](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48945521130) [16A Push](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48948574235)
- **16B · R15-Z01 – 05**。`9d9804e9` 的新标签在独立明确确认后登记，Chrome 取消后 GET 核对不存在。现代分片任务签名由服务端标记，共用 Runtime 的 Legacy/Embedded 在标记任务中核对正式影响。旧持久任务及直接兼容上传入口维持其原判定。Vue 本地草稿按账号/provider、项目、任务、源 ZIP 与扫描摘要保存，四类意图恢复，令牌不持久化。逐图列表和原图验证扫描身份，原图字节与扫描 SHA256 对齐。预检本身不发 start。提交异常的 408/425/429、未知语义及传输失败保留待核，原任务 GET 判定后续动作。受控真实 Worker证明签名有效受理后分类修订变化，清理成功且无素材入库才可由原账号恢复原任务，旧签名拒绝，重签后精确入库一次。终态和已写入恢复拒绝继续走原 Owner。分页投影只构造当前页，读取 JSON 扫描源和精确总数仍为线性，峰值内存与更大规模证据待补。
- **16C**。`104e95af`。真实 SQLite 两个分类写共用修订，单一胜者、失败无回执、同操作重放和异账号不可读均通过。定向 7 条覆盖公共非默认母模型、原始类别顺序、HTTP 冻结 Train 到真实 PREPARE、游标隔离及 1200/1201 条终态投影。1200/1201 是投影边界，真实游标为小集。扫描登记至有效草稿往返的全链浏览器仍未合并为同一证据。
- **16D/16E**。`d8e69191`。视频预览在桌面将正式确认放到详情底栏，使用原 Stage 的选择范围、用途和受理状态。三个采样模式的实际本地 Worker 核对精确帧号/时间，真实 API 预览、坏视频、候选批量失败后原回执和 GT 冲突、AI 模板快照、G20 反馈链为定向隔离证据。无现场 GPU、Agent 与真实外部推理。
- **历史截图订正**。R15 证据包第 51 图 `http-fixture/integration/platform-integration-zones-1440x900.png`，SHA256 `7d657a2e804c86fef9bf2e4ea721f73790e7b4117613dac76ca942d8c6b0e724`，归类为 R14 历史基线。其它缺构建 SHA 的 R15 图仍是历史证据，不能推定为当前构建。
- **16B/E 补证**。`4ad439f3`、`64450c44`、`8428c0a9`、`7bded945`。现代分片即使客户端省略标记也必须签名，按原冻结合同恢复，两个 Chrome 标签页共用原任务的提交锁。实际原 POST 受理后模拟 429，另一页拒绝重复提交，原任务正式成员、GT 和分类读回。只读打开草稿不推进修订。241 项真实 ZIP 扫描核对末页、查询、摘要及每页上限，峰值内存和更大样本需继续验证。
- **16C/D 补证**。Legacy 无版本选择非默认公共母模型、继承只读 PT 及反馈冻结溯源的三个浏览器定向用例通过。母模型隔离扫描、受控登记、变化拒绝和不合格隔离通过，安全校验通过的模型训练入门另有 16C 正式 PREPARE API。AI 创建 `9a22c61c` 验证冻结选材、参考图排除、Prompt 覆盖及同请求回执，队列只有一条。实际外部推理未执行。
- **16E 新视觉与权限证据**。`a1d6bc80`、`c884199d` 将视频确认缩成一行并复拍；1280×720 真 125%／150% 验证固定底栏以及正文帧操作可同时访问。存储 `71a0c09e` 的正式引用拒绝验证原来源存在、素材引用身份和文件字节不变，拒绝物理回收的已有隔离用例也通过。API 验证匿名管理拒绝、现行均权已认证身份、跨项目素材拒绝及合法内容读取。
- **16E PC 证据包**。`R19-migration16-PC-aed651ef.zip` SHA256 `51AB2E2371EEA8C3DBE4A912D87A80B641725DFA20A590DFA07512E026EC5D62`。17 图逐一核对 CRC 与 SHA256。清单逐图列实际 SPA 构建 SHA、PC 尺寸、真缩放和证据来源。ZIP、视频均覆盖四种 PC 视口并实际查看 1280×720 的代表终态，视频底栏与 ZIP 映射有真 125%／150%。ZIP 标签确认首拍过宽，限定为 480px 后复拍。独立原图同项目签名会话可以读取，未登录被 401 拒绝，跨项目不可读取。

### 16F · 逐域未合格动作和证据边界

下表对应原 G01–G24 与原 R21 C/OF/UX/V/E 清册。可引用的历史正式证据仍挂在原清册。本轮没有做过的角色、入口和宿主组合保留未验证。

| 域及入口 | 可复核的本轮状态 | RC 仍欠的动作 |
|---|---|---|
| G01 · 会话/主导航 | 本轮无新增角色结论 | 登录后切换账号/provider，撤权后原 URL 与正式读写都拒绝，三宿主同角色复验。 |
| G02 · 总览/质量 | 沿用历史页面证据 | 非空指标核对来源与钻取，注入加载失败并从原筛选恢复，核对服务端拒绝。 |
| G03 · 算法库 | 沿用卡片和 CRUD 证据 | 版本备注、回退与删除保护，原操作回执，长名称与 125/150% 可达性。 |
| G04 · 训练资源/母模型 | LOCALLY_VERIFIED 安装受理隔离修复及相同操作回执 | 两进程安装受理、真实扫描登记和安全校验后同账号浏览器选入草稿。安装执行 FIELD_PENDING。 |
| G05 · 母模型评测 | 读取与冻结沿用历史 | 非空历史同图跨页、原取消回执和合法结果；正式 GT、人工复核、指标生成、重试为已明确延期。 |
| G06 · 素材库 | 沿用 15A 五个上传成员和 14F 数据集证据 | 批量治理实际权限、三宿主，真实有界查询及大规模 SEL/PREPARE 在既有 CI 取证。 |
| G07 · 公共/算法负样本池 | LOCALLY_VERIFIED SQLite 并发分类，沿用 100/300 | 分类跨 Tab、算法池权限、停用后成员保留与 Train-only 组合，PostgreSQL 能力继续关闭。 |
| G08 · ZIP 上传/任务详情 | LOCALLY_VERIFIED 独立同意、刷新草稿、原图、签名、零写入重签、双 Tab 阻止重复 POST 与 429 查原任务 | 标签登记部分成功/未知回执、三宿主同数据与更大扫描内存。旧直接兼容协议仍有独立入口。 |
| G09 · 视频切帧 | LOCALLY_VERIFIED 三种本地实际采样、坏源、暂存确认、真实 125%/150% 底栏 | 正负用途实际入库读回组合、停止与恢复跨宿主及其余页的缩放状态。 |
| G10 · 素材人工标注 | 沿用照片两框和快捷键正式读回 | 两页以上队列、未保存提示与保存继续、跨 Tab CAS、嵌套焦点和角色。 |
| G11 · AI 创建 | LOCALLY_VERIFIED 正式队列冻选、排除、参考图、模板版本、覆盖 Prompt 与原回执 | 真实浏览器将多来源冻结、参考图和受理失败恢复连成同一链；真实推理 FIELD_PENDING。 |
| G12 · AI 审核/清洗 | LOCALLY_VERIFIED 批量正式 GT 冲突/恢复与既有本地受控清洗 | 审核三栏真实跨页、部分成功读回、绝歧义转池和清洗整链 Chrome 及角色。 |
| G13 · AI 配置 | LOCALLY_VERIFIED 临时加密保存、刷新与引用保护 | Prompt 模板端到端、实际账号权限、坐标诊断；模型连接 FIELD_PENDING。 |
| G14 · 标签管理 | 沿用上轮密集目录和引用 | 批量影响、合并/改名/删除的拒绝与原修复回执。 |
| G15 · 训练创建 | LOCALLY_VERIFIED 慢默认基座、正式母模型类别和 PREPARE | 首训与外部空版本、取消返回和刷新后有效专属基座草稿在同一浏览器走到正式受理。 |
| G16 · 迭代训练 | LOCALLY_VERIFIED 冻结历史 Train 到 PREPARE | 跨版本来源权限、历史 Train 的 SHA 别名被独立 Test 拒绝的浏览器证据。 |
| G17 · 训练任务 | LOCALLY_VERIFIED 1200/1201 历史投影、小集数据库游标 | `training_wall_reader.py:50` 的正式聚合在超过 1200 条时返回 409，需有界分页与真实过滤计数。原操作/attempt、错误和实际日志视图待验。执行安全核心授权阻断，GPU FIELD_PENDING。 |
| G18 · 报告 | 沿用报告/评测导航和夹具 | 真实非空报告、曲线及非零/零/缺失、best/final 区分、历史引用与钻取。 |
| G19 · 独立评测 | 沿用冻结与版本选择夹具 | 真实评测样本/诊断/跨页、任务原回执、非法 Test 范围拒绝。 |
| G20 · 难样本 | LOCALLY_VERIFIED 服务端反馈、正式采纳和训练溯源 | Chrome 核对来源版本、部分采纳、训练冻结与独立 Test 拒绝。 |
| G21 · 转换/交付 | 沿用历史抽屉的原身份及快照 | 正式质量准入、续验、候选图片晋升和交付原回执。真实硬件 FIELD_PENDING，MLIR 单独续转已延期。 |
| G22 · 对接/迁移 | 沿用四分区及旧深链夹具 | 正式字典、对账、权限、原提交查证、浏览器来回导航。真实远端写 FIELD_PENDING。 |
| G23 · 存储 | LOCALLY_VERIFIED 正式引用保护与源文件读回，沿用四分区夹具 | 正式未知凭据、归档与原请求回执、同项目角色及浏览器恢复。 |
| G24 · 节点/环境 | LOCALLY_VERIFIED 原操作安装受理 | 心跳、节点权限、环境与芯片字典。真实 Agent、BM1688 FIELD_PENDING。 |

C、OF、UX、V、E 的全量通过尚无证据。ZIP 映射与视频详情以 PC 真缩放取证，其它工作台及 ZIP 新弹层真缩放仍待补。默认入口切换、生产发布与合并需独立授权。

## VUE-MIGRATION-17 · 2026-12-12

开工远端和本地均为 `d5c96dd3913b4c51412f5ad8f254c2740c8fa718`。开工失败记录分别来自 Push 前端与 ZIP Durable Runtime，三个失败 Job 日志已核对；P1Z 为 SKIPPED。PR #18 保持 Draft，VERSION 为 `42.24.592`。

| 批次 | 已开发及本地隔离证据 | 仍待核的动作 |
|---|---|---|
| 17A | Legacy Chrome 补实际正式签名确认。三个并发上传的原任务保持独立，逐项确认后等正式入库，再为下一任务取签名，仍断言单次 POST、真实 GT、拒绝及迟到弹窗。提交前校验本地待核记录，Chrome 模拟持久化拒绝后原任务保持 selecting、零 start。恢复动作归入共享 Runtime，原修订世代决定是否解除待核。Vue Chrome 注入实际标签登记成功但浏览器断线，正式目录读回、一次写入及随后签名预检通过。241 张真实小 ZIP 的有界分页复验通过；30,000 行持久扫描元数据搭配两张真实 ZIP 图片的测试交现有 GitHub-hosted workflow。 | 多个新标签一部分受理后失败、两名账号并发恢复、正式写入后禁恢复的多入口实测、三宿主用同一真实数据操作、30k 增量性能和 CI 门禁。 |
| 17B | 去除 1200 条拒读门槛。正式读层按每批 100 条读取 Durable，总数、去重、过滤、稳定排序和分页由请求内临时 SQLite 投影执行。浏览器仅加载当前页，当前页最多 100 条才查询资源队列位置。实际隔离 API 和 Chrome 覆盖 1502 个主任务、准备任务、双来源同 ID、旧列表、搜索、第 76 页、刷新、前进后退及详情和报告。 | 首次及重复读取仍需遍历项目摘要，游标为按条件绑定的实时偏移，活动变更无快照保证。缺少生产形态的 p95 与峰值 RSS，以及 Legacy/Embedded 同规模视觉证据。 |
| 17C | 外部无版本算法的可训练选项明确加入同项目、同算法、通过核验的专属模型；公共模型继续可选，历史继承通过既有入口。显式切换训练目标、引擎或模型时清除基于旧基座的显式映射与预检。三个定向后端用例及两条共享提交/选项检查通过。 | 同账号浏览器从正式扫描、登记、安全校验、合法选用、非默认草稿刷新、SEL 以及受控真实 PREPARE 完成连贯证据。跨 provider、历史 SHA 别名 Chrome、不同操作 ID 安装受理并发仍待录。安装执行与 GPU 为 FIELD_PENDING。 |
| 17D | G12 复验真实 CandidateStore、原草稿 CAS、转池、撤销和正式 GT；G14 复验标签重映射只由 Worker 写入、并发人工 GT 保护、重试幂等和标签代码引用保护；G18 标签页读取实际隔离存储的非空历史记录，Val Precision 0、Val mAP50 0.82、独立 Test mAP50 0.73 与指标缺失分别核对；G19 复验实际诊断读取冻结身份和内容漂移拒绝；G23 复验活跃导入阻止来源变更及写失败保留原凭据。 | 其余 G01–G24 的逐动作清册如下。历史报告的合成数值用于验证展示口径，独立评测执行与结果生成另验。 |
| 17E | 独立 Vue 的 ZIP 映射和逐图用途、视频确认、训练任务列表及报告完成定向截图审查。逐图用途按需显示当前页缩略图，可只看本页已覆盖项；原图继续按扫描摘要取背书。视频高缩放压缩重复状态和头部信息，使用实际 Worker 抽帧，真 125%/150% 检查图像、详情和底栏。训练列表在高缩放下保留分页。 | 正常、异常、无数据及未知回执遍历全 C/OF/UX/V/E，实际权限、三宿主同输入、其它工作台真缩放和多弹窗焦点仍需逐项登记。 |

### 17F · 当前逐动作余项

以上是本轮新增与复验，本表列出各域还缺的操作。上节 16F 的证据保留其原构建及范围。

| 域 | 当前尚需正式证据 |
|---|---|
| G01 | 本地及新畅联同名身份、退出和撤权、旧请求到达、刷新深链、三宿主的请求和菜单权限。 |
| G02 | 非空总览的指标分母、钻取、失败保留旧值、恢复和跨项目拒绝。 |
| G03 | 版本备注、回退、删除引用保护、操作回执和卡片长名称真缩放。 |
| G04 | 用合法小型 PT 同一浏览器完成扫描至训练使用；双进程安装受理和摘要失效拒绝，真实 Agent 安装 FIELD_PENDING。 |
| G05 | 同图历史评测跨页、原取消和 CSV 回执、零检测和缺结果区分。母模型评测写正式 GT、人工复核、生成指标及重试为已明确延期。 |
| G06 | 同一角色在三宿主筛选、排除、跨页冻结；删除部分成功、原请求和有界读取。大规模实际签名与 PREPARE 分别取证。 |
| G07 | 分类跨 Tab、跨算法拒绝、停用保留多分类成员、GT 清理 CAS 和正式 Train-only 组合。 |
| G08 | 17A 表内的标签部分结果、恢复竞态、三宿主同数据及 30,000 行扫描 CI。 |
| G09 | 正、负、未处理三种入库归集的完整精确读回，停止、恢复、原回执三宿主对照。 |
| G10 | 真实照片连续两页、保存继续、撤销重做、跨 Tab CAS、快捷键和嵌套焦点。 |
| G11 | 同浏览器多来源冻结、参考图、模板版本及覆盖 Prompt、受理异常后核验原请求。真实模型推理 FIELD_PENDING。 |
| G12 | 跨页批量正式 GT 部分成功、冲突与恢复、清洗原计划及受控 Worker 闭环、实际角色与快捷键。 |
| G13 | Prompt 模板生命周期与引用快照、坐标诊断和实际角色边界。外部模型连接 FIELD_PENDING。 |
| G14 | 隔离 Chrome 已验证长中文显示名修改保留类别 ID，删除的原请求在服务端成功而浏览器断线时只发送一次 DELETE，按原 ID 核对并读回治理记录。尚缺引用中标签的 Chrome 删除拒绝、批量影响与合并、原修复回执及高缩放选择器。 |
| G15 | 同浏览器选非默认合资格基座、取消返回及刷新、正式 SEL 冻结、确认受理和原任务定位。 |
| G16 | 同浏览器来源版本和权限、历史 Train 成员及 SHA 别名 Test 拒绝、PREPARE 结果读回。 |
| G17 | Legacy/Embedded 千条同规模、历史日志/资源/曲线的真实终态与原 attempt 异常；TaskRepository/Scheduler 等执行安全核心为授权阻断。 |
| G18 | 非空正式报告的真实曲线、版本血缘、best/final 产物、诊断样本链接和跨宿主；指标展示的隔离持久数据已记录。 |
| G19 | 正式独立评测冻结、非法 Test 拒绝、诊断跨页、版本身份、受控执行和原回执。 |
| G20 | Chrome 核对真实来源版本、正式采纳部分成功、候选与 GT 区分、训练冻结、独立 Test 排除。 |
| G21 | 质量准入、候选图片晋升、ONNX/BModel 原证据和交付回执。真实 BM1688、远端交付 FIELD_PENDING，MLIR 单独续转延期。 |
| G22 | 正式字典、对账和权限、原提交查证、四区往返。真实外部发布 FIELD_PENDING。 |
| G23 | 未知凭据、正式归档和原请求回执，跨宿主浏览器恢复。 |
| G24 | 隔离节点心跳、权限、环境与芯片字典、安装受理原回执。真实 Agent、GPU、BM1688 FIELD_PENDING。 |

PC 证据包 `R19-migration17-PC-2ef03f01.zip`，SHA256 `0af31f61126db6902a5a42dd6c16d703781700913b7064128bd614ffdc29f394`。28 张图已查看，CRC、文件 SHA256、像素尺寸与清单逐项核对。训练列表、训练报告和标签目录来自构建 `2ef03f0137bb650d2e7657e00599f27a41d3d2d5`。ZIP 与视频来自本轮较早构建 `fa4b2200ed2415a8aca774ecc85739fcd1cedc03`，清单标为历史构建证据。训练任务、ZIP 映射和视频确认覆盖四档 PC 及 Chrome 真 125%/150%。标签未知回执和训练报告为 1280×720 定向状态。两次调整后分别复拍分页、帧预览、报告首屏和标签待核弹窗。

RC 状态为 IN_PROGRESS。精确交付 SHA 的 Push、PR 与 P1Z 真执行均须 success，已授权非现场关键动作须有正式证据。没有现场或授权证据的动作继续保持各自状态。

## VUE-MIGRATION-18 · 2026-12-12

### 已执行动作及证据

| 动作 ID | Owner、输入及读回 | 状态 |
|---|---|---|
| R17-C01 | 实际 Chrome 复现第 2 页 j20 转换详情。Trace 与 DOM 证实数值、发布均为「未提供」，文件不存在，旧文案已迁移到键值项。新用例以详情身份、指定证据字段、硬件未通过和 SHA 验证，保留只读与分页返回断言。 | 本地通过，CI 以交付 SHA 为准。 |
| R17-C02 | 同一选择器实测公共模型和本项目、本算法已核验 PT；异项目、异算法、未核验选项均不可选。保留继承路径。Chrome 使用 HTTP 接口夹具，服务端隔离资格证据沿用 R17。 | 本地合同通过，CI_PENDING。 |
| R17-Z01 | v19 原恢复入口要求发送预期入队代际，在原有锁内比较失败的同一任务、代际、账号、清理完成及零写入证据。隔离真实 Worker 两次因修订漂移失败，第一代旧请求返回 409 且第二代保持；异账号、重放和正式入库后恢复均拒绝。最终重签、原图片摘要入库一次。旧无参恢复请求返回 422。 | 隔离正式通过。 |
| R17-Z02 | 待核登记记录核对原账号和名称。目录对账只证明标签身份、名称和活跃性。Chrome 证实第一标签正式登记并保留，第二标签响应丢失后再核验无重复 POST。显式改用既有标签后，原签名 ZIP 入库并读回两个正确 GT 标签。 | 部分登记隔离正式通过，跨账号同名及跨浏览器待核配对仍待验。 |
| R17-Z03 | ZIP 起始日志读异常作为待核处理。隔离 Chrome 模拟读取失败，原任务保持 selecting，零 start。启动状态和代际合为一次存储写入，迟到回执只更新原记录。旧日志继续读取，缺代际的旧记录保留待核。恢复日志在首个 POST 前写入并核验。 | 读写异常定向通过，无 Web Locks 的跨进程覆盖仍待验。 |
| R17-Z04 | 复用 R17 30,000 行元数据 GitHub 通过证据。 | 三宿主同源 ZIP 等价业务对照未验。 |
| R17-M01 | 同一 Chrome 对真实生成的小型 PT 扫描、选择、登记及校验。Windows 实际返回 `PT_SANDBOX_NOT_CONFIGURED`，无资产被认定已通过校验。已有 Linux CI 新增正式 bubblewrap 后续接训路径，继续约束非默认 PT、取消和刷新、SEL、独立 Test、Train-only、TransferPlan 与受控 PREPARE。 | 本地阻断于正式验证器。Linux 完整链 CI_PENDING。 |
| R18-G09-01 | 真实小视频和 OpenCV Worker 核对正、负、待处理三种用途。正用途保留意向标签，负用途要求确认并读回原分类，均保持 GT 未标注。重复同意图取得同一原任务，改用途 409。待处理覆盖部分执行失败及原任务重试。 | 隔离正式通过，三宿主浏览器配对待验。 |
| R18-G11-01、R18-G13-01 | 独立 Vue 在一个浏览器内冻结两个筛选来源，带正式参考图、模板 v1 和任务 Prompt 覆盖。队列 POST 实际 202 后丢响应，刷新并按原 request ID 查询，只产生一项任务。修改到 v2 后回读原任务存储，素材 ID、参考图、模板版本和 Prompt 指纹身份一致；无外部推理。 | 隔离正式通过。 |
| R18-G12-02 | 独立 Vue 清洗明确选择 1 张，服务端预检与实际受控中央 Worker 都返回同一张图。正式确认保留后回执精确包含原 ID，未选素材处理状态和两张图片的内容摘要保持一致。 | 隔离正式通过。 |
| R18-G06-01、R18-G07-01、R18-G14-01 | 定向核对部分素材删除重试、分类成员身份和修订、转池回执从部分写入继续。G14 批量修复以历史活动目录准备旧 GT，恢复当前目录后实际 Worker 修复两图；同一图片只增一次版本，作用域与映射证据从原任务读回。 | 隔离 API 通过，三宿主浏览器待验。 |
| R17-T01 | 保留请求级 SQLite 投影。托管 CI 新增 1506 条 Durable 混合状态、Legacy-only、双来源、无请求和有效请求文件、多资源队列、相同时间、其它项目与实时偏移。记录 cold、两并发读取的 p50/p95、采样 RSS、SQL 次数与实际 Payload 文件读取次数。 | 已实现待 GitHub-hosted CI。未填写未实测数值。 |
| R18-G17-01 | 1280×720 Chrome 真 125%/150%，末页第二条可达。150% 首次发现外层页头随滚动偏移，改为表格内部滚动并预留分页空间。复拍验证当前页 20 行的末行可进入详情，同时页头及分页可见。 | 隔离 Chrome 通过。 |
| R18-G01-01 | Chrome 使用真实本地登录，检查原项目可读和正式创建权限、HTTP-only 会话、刷新及退出。退出后在另一隔离请求上下文使用原会话验证项目 GET、POST 均 401，原生深链返回登录。 | 隔离正式通过，本地与新畅联同名、跨角色矩阵仍待验。 |
| R18-G03-01、G12-01、G19-01、G20-01、G21-01、G23-01 | 复用定向 API/Owner 验证。版本备注与回退、活跃转换阻断、实际清洗 Worker、评测冻结受理与取消、普通训练不能消费评测 cohort、报告绑定唯一评测、反馈到冻结的溯源、转换数值资格与摘要漂移保护、无效发布操作 ID、活跃校准与存储保护。 | 16 条本地定向通过。证据限对应 API 或服务，跨宿主和其余正式业务仍按下表。 |

### 18F · 当前 24 域矩阵

| 域 | 已验动作、欠项及边界 |
|---|---|
| G01 | 本地退出撤权和原生深链隔离正式通过；同名不同 provider、三宿主权限对照已实现待验。 |
| G02 | 非空指标分母、钻取和读失败恢复已实现待验。 |
| G03 | 版本备注、回退与活跃转换防护隔离 API 通过；Chrome 版本回执与三宿主待验。 |
| G04 | 合法小 PT 扫描及 Windows fail-closed 正式通过；Linux 全链 CI_PENDING。真实 Agent 安装 FIELD_PENDING。 |
| G05 | 历史同图非空跨页、取消和 CSV 已实现待验。正式 GT、人工复核、生成指标与重试明确 DEFERRED。 |
| G06 | 跨页筛选、排除、冻结、部分删除及三宿主成员读回已实现待验。 |
| G07 | 保留 17C 正式 SQLite 分类证据；跨 Tab、跨算法、停用后多分类和 GT 清理 Train-only 组合待验。 |
| G08 | Z01、部分标签登记及日志读取保护隔离正式通过；异账号待核及三宿主对照待验。 |
| G09 | 三用途与原入库任务隔离正式通过；三宿主停止、恢复及高缩放全帧操作待验。 |
| G10 | 连续两页、保存继续、未保存保护、撤销与跨 Tab CAS 的完整浏览器链待验。 |
| G11 | R18-G11-01 浏览器正式通过；其它身份、权限和三宿主待验。真实外部推理 FIELD_PENDING。 |
| G12 | 同浏览器清洗预检、Worker、原范围与保留回执隔离正式通过；AI 审核批量正式 GT、跨页部分成功、冲突与撤销待验。 |
| G13 | Prompt 编辑版本与运行中的原快照正式通过；目录删除保护、坐标诊断及实际账号权限待验。外部模型连接 FIELD_PENDING。 |
| G14 | 批量修复计划与实际 Worker 原回执隔离通过，沿用长名改名和删除原回执。批量影响、合并和引用拒绝的 Chrome 仍待验。 |
| G15 | C02 选择器本地合同通过，公共非默认 PT 到正式受理与准备 CI_PENDING；合法算法专属 PT 同浏览器链待验。 |
| G16 | 历史继承、SHA 别名与同一算法 Test 永久排除的浏览器全链待验，保留此前隔离 API 证据。 |
| G17 | 1200 上限已移除，R17 仍有效；混合性能 CI_PENDING。真实曲线与日志回执仍待验。执行核心授权 BLOCKED。 |
| G18 | C01 只读详情与缺证据通过浏览器夹具验证，G18 训练报告真实曲线、版本血缘与 best/final 产物仍待验。 |
| G19 | 合法冻结、普通训练拒绝评测 cohort、原报告身份及取消在隔离 Owner/API 通过；受控运行和浏览器诊断跨页待验。 |
| G20 | 反馈到训练冻结正式 API 通过；Chrome 来源版本、部分采纳、独立 Test 排除串接待验。 |
| G21 | 数值准入和项目摘要检查定向通过；候选晋升、ONNX/BModel 原产物及交付回执待验。BM1688 与真实交付 FIELD_PENDING，MLIR 续转 DEFERRED。 |
| G22 | 对接字典、对账、权限和原提交查证待验。真实新畅联发布 FIELD_PENDING。 |
| G23 | 源删除与活跃校准保护、SQL 写失败保持原凭据通过；归档/恢复、未知凭据及原操作回执待验。 |
| G24 | 节点与芯片字典及真实隔离心跳待验。真实 GPU、Agent、BM1688 FIELD_PENDING。 |

证据包 `R19-migration18-PC-formal-evidence.zip`，SHA256 `e4572afbeabacc0579815ec3b58078137d41228a03b7160a458cc121610c3fd8`。4 张 1280×720 截图分别记录母模型扫描、AI 原请求待核、真实清洗 Worker 和训练表格真 150% 的页内末行。已逐张查看，清单含对应实际构建 SHA、尺寸、图片 SHA256 与来源。AI 待核状态移除重复提示后复拍；清洗列表使用短日期和单行任务名后复拍；训练任务限定表格内部滚动后复拍。

本地定向 Chrome、API、Node 或离线构建均不替代交付提交的 Push、PR 与 P1Z 门禁。R21 全矩阵尚未验收，本轮不处理手机端或生产切换。

## VUE-MIGRATION-19 · 2026-12-12

### 19A · 精确 CI 与母模型

- 开工 SHA `975decc280e2d3c60b2acaa80c32cfbc694397bb`。前端 `frontend` Job、导航 1/3 与 P1Z 成功，导航 2 因 Linux 沙箱不可执行失败。ZIP 四 Job 成功。 [基线前端](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48970385890) [基线 P1Z](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48970385890/job/150623143796)
- `02975b8d` **CI_PASS（对应 Job）**。登录 Job 安装独立 Vue 依赖，构建并以现有离线检查器验证。三条本地 Chrome 回归与托管 Push/PR 成功，原会话 GET/POST 401、退出深链和 session cookie 断言保留。 [Push](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48974494601) [PR](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48974499785)
- `02975b8d` **CI_PASS（对应 Job）**。1506 Durable 主任务、Legacy-only 和双源去重，另含 PREPARE、异项目、实时偏移和等待资源展示。两并发十次热请求 p50 1452.0 ms、p95 1539.4 ms，冷请求 674.0 ms。采样峰值 221986816 B，起始 208171008 B。首次任务库 SELECT 19 次、临时投影 SELECT 20 次和文件读取 1426 次，全部 12 次投影任务库 SELECT 231 次、投影 SELECT 240 次，文件读取共 1426 次。范围是旧 `request.json`，digest-bound Payload 单独测量待验，十次样本的 p95 接近最大值。 [测量日志](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48974494539/job/150632624732)
- `02975b8d` Linux 的 AppArmor 安装限 GitHub 临时 Runner 的系统 bubblewrap 可执行文件。Hosted Chrome 到达两份正式 VERIFIED 公共 PT，正式训练 options 返回同 SHA 和 `discovered-*` 登记名。该 SHA 导航 2 的后续片段错误使用扫描文件名，**CI_FAILED**。`00b04876` 用正式 options 的 SHA 和登记名绑定非默认 PT，完整浏览器 PREPARE 尚待精确 SHA 成功。Windows 通过 fail-closed 断言，本机正式沙箱不可用。 [Linux 沙箱及浏览器日志](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48974494563/job/150632698906)
- `77148068` PR 22 成功，Push 登录成功，前端 **CI_FAILED**，P1Z **SKIPPED**。`633197e3` 更新三项已确认失败。清洗页 fixture 改为第二页由用户显式选择，保留分页、计划和回执断言。扫描回执断言使用统一状态区的原数量，两项均已用本地 Chrome 复验。Linux 已进入可选非默认正式 PT 的步骤，原脚本误先跳到第二步再打开第一步选材。测试改走第三步取消、刷新返回及保留模型、素材、独立 Test，再提交；正式 PREPARE 仍 **CI_PENDING**。 [Push 前端](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48977590939)
- `bf8da0af` 的混合测量 Job **CI_PASS**。1506 条主任务中 12 条使用正式 Artifact Owner 生成的 digest-bound Payload。两并发十次热请求 p50 805.4 ms、p95 832.9 ms，冷请求 353.7 ms。采样峰值 217919488 B，起始 207872000 B。首次任务库 SELECT 19 次、投影 SELECT 20 次，旧 `request.json` 读取 1414 次、正式摘要验证 12 次。12 次投影累计任务库 SELECT 231 次、投影 SELECT 240 次、旧文件读取 1414 次、摘要验证 144 次。不同 Runner 的独立短样本分别保留。 [混合 Payload 测量](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48980428376/job/150651752500)

### 19B–19D · G01–G24 具体动作

| 域 | 正式证据 / 状态 | 仍需验证的明确动作 |
|---|---|---|
| G01 | **正式通过（隔离 Chrome）** 本地登录、刷新、退出、原会话 GET/POST 401、直接 Vue 深链返回登录。托管登录 Push/PR 见 19A。 | **已实现待验** 同名不同 provider、撤权后的延迟读、三宿主按实际角色的菜单/API 对照。 |
| G02 | **正式通过（隔离 Chrome）** 总览读取真实项目三条素材与一份 GT。陌生项目的快照准备时有界重读；普通断线显示错误并保留 50.0%，第三张图写入后重试为 33.3%。另一个项目的图不计入分母，算法库钻取显示本项目算法。 | **已实现待验** 质量中心非空指标、钻取明细、工程环境下实际失败任务与恢复。 |
| G03 | **正式通过（隔离 API）** 版本回退、确认目标版本成为迭代基座、活跃转换拒绝变更。保留 R18 版本备注证据。 | **已实现待验** 同浏览器版本备注、回退原回执、长名称真缩放及三宿主。 |
| G04 | **正式通过（隔离 Linux 部分链）** 两份真实生成 PT 扫描、登记、沙箱校验和公共资格。Windows 缺沙箱时拒绝。 | **CI_PENDING** 公共 PT 至完整浏览器 PREPARE。**FIELD_PENDING** 实际 Agent 安装。 |
| G05 | **正式通过（隔离 Owner/API）** 多结果分片分页、拒绝其它 attempt 的分片，单运行取消不影响其它运行。保留历史只读评测入口。 | **已实现待验** 同图非空跨页、取消及 CSV 的完整 Chrome；正式 GT、人工复核、生成指标和重试 **DEFERRED**。 |
| G06 | **正式通过（隔离 API）** 有界素材选择跨页访问、页外历史成员与 Test 权限核验。R18 仍有部分删除原回执证据。 | **已实现待验** 同浏览器跨页筛选、排除、冻结与部分删除读回串接；20k/30k 引用真实消费与 10k PREPARE 各自登记。 |
| G07 | **正式通过（隔离 API）** 同修订并发只产生一条分类回执；新的 GT 修订阻止旧转池计划；正式负样本及内容别名拒绝进入独立 Test。 | **已实现待验** 浏览器跨 Tab 分类、停用保留多分类、跨算法拒绝与训练消费配对。 |
| G08 | **正式通过（历史隔离证据）** ZIP 恢复代际、部分登记、日志失败保护与 30k 扫描元数据。 | **已实现待验** 同源三宿主回读、跨账号同名、无 Web Locks 的多浏览器原请求。 |
| G09 | **正式通过（历史隔离证据）** 视频三用途与正式 Worker 原回执。 | **已实现待验** 三宿主暂停/恢复，全帧高缩放勾选、下载、底栏。 |
| G10 | **正式通过（Legacy Chrome 和正式 GT API）** 连续图片切换自动保存，键盘撤销与重做，两标签页的同修订提交第二次 409。GT 原箱、版本和请求原图 SHA 与首次写入一致。 | **已实现待验** 超过单页图片的连续标注、错项目/迟到读完整组合及 Embedded 对照。 |
| G11 | **正式通过（隔离 Chrome）** 正式双来源冻结，原受理 ACK 丢失后只核对原任务，原模板及 Prompt 快照读回。Legacy 与 Vue 合同均只记录参考图，未扩展外部模型请求。 | **已实现待验** 三宿主与权限角色组合。外部模型推理 **FIELD_PENDING**。 |
| G12 | **正式通过（隔离 Chrome 与 Worker）** 清洗候选不预选删除；取消预检零写入；手选一图进入正式索引删除，刷新核回原任务，只有范围内剩余图成为已处理，范围外状态及三张原图字节不变。AI 审核使用 25 张实体图片和真实 CandidateStore，跨两页手选两图，仅两图写入正式 GT。受理响应丢失后按原请求读取回执，无二次 POST；未选图和原图摘要一致。 | **已实现待验** 清洗删除部分失败及确认 ACK 丢失；AI 审核批量部分成功、CAS、只恢复失败候选及转池撤销串接。 |
| G13 | **正式通过（隔离 Chrome）** Prompt 保存、版本改变后的原任务模板及覆盖快照。 | **已实现待验** 删除保护、坐标诊断、真实授权范围；外部连接 **FIELD_PENDING**。 |
| G14 | **正式通过（隔离 Chrome/API）** 被正式 GT 引用仍保留原类别 ID，正式删除拒绝且 GT 不变；未知删除响应核对原目录无二次 DELETE。历史 GT 由当时有效目录写入，现行审计能找到最终有效合并目标，孤儿无默认目标。 | **已实现待验** 大范围影响与合并、批量修复原回执的跨页 Chrome。 |
| G15 | **正式通过（隔离 API）** 无外部历史版本公共/专属资格、跨算法与项目身份校验、PREPARE 核查约束。同步 API 与真实准备路径均返回首次纯负样本的稳定拒绝码，请求无主任务、准备任务或遗留 job。同步测试采用隔离的预登记资格夹具，Linux 验证器用例仍实际校验真实 PT。 | **CI_PENDING** 公共 PT 同浏览器训练与最新负样本拒绝回归；**已实现待验** 合法专属 PT 同浏览器完整链。 |
| G16 | **正式通过（隔离定向）** 必须继承当前正式版本，内容 SHA 跨角色冲突拒绝；负样本池同组留在 Train。 | **已实现待验** 同浏览器历史模型继承、原类 ID/顺序、TransferPlan 摘要及同算法终身排除同图别名。 |
| G17 | **CI_PASS（对应 Job）** 旧文件及含 digest-bound Payload 的两次混合测量见 19A。历史正式训练列表已证 1500+ 分页及 150% 内部滚动。 | **已实现待验** 真实 attempt、日志与动态偏移视觉。任务执行核心 **授权 BLOCKED**。 |
| G18 | **定向通过（读取 Owner 夹具）** Durable 正式结果优先，Val 与独立 Test、真实 0 与缺失、有效训练时间与自然耗时分开；R17 报告夹具保留来源标签。 | **已实现待验** 正式训练产生的非空曲线、best/final 实际产物摘要、版本血缘与样本诊断。 |
| G19 | **正式通过（受控隔离 Owner）** 合法冻结到报告、原回执回放、固定集合比较，祖先 Train 在预检排除，负样本池拒绝。Worker 用确定性预测器，指标仅证明业务合同。 | **已实现待验** 实际模型诊断、多页、0 与缺失、取消和原回执的同浏览器闭环。 |
| G20 | **正式通过（隔离 API）** 困难样本审核后正式 GT 进入训练冻结，保留来源溯源。已审核的采纳范围仍绑定原候选集，保护冻结 Test。 | **已实现待验** Chrome 部分采纳、来源版本与正式 Test 排除配对。 |
| G21 | **正式通过（隔离 API/Chrome 局部）** 数值验证入队幂等、产物摘要变更拒绝、正式芯片字典保存至旧转换表单选用 BM1684 FP32。 | **已实现待验** 实图候选晋升、ONNX/BModel 原产物证据和 Artifact/OSS/Weight 原操作回执。板端和真实交付 **FIELD_PENDING**，MLIR 单独续转 **DEFERRED**。 |
| G22 | **正式通过（Vue Chrome 与实际 API）** 四区中同步、迁移、发布入口切换，ONNX 映射修订写入和读回，第二 Tab 旧修订 409，刷新对账为有界无副作用读取。实际隔离项目的对账为空。 | **已实现待验** 非空归属对账、其它授权角色和真实芯片绑定。真实新畅联发布 **FIELD_PENDING**。 |
| G23 | **正式通过（Chrome/API 局部）** 真实隔离本地源创建、健康检查、移除，活跃导入拒绝危险改动并允许更名。 | **已实现待验** 真实归档恢复、原请求 ACK 丢失、未知凭据与历史活跃引用组合。 |
| G24 | **正式通过（隔离 API）** 节点登记、有效凭据心跳、错误及已轮换凭据 401、能力交集和禁用读回；安装旧资产 SHA 拒绝、原操作二次查证仍为同一任务。 | **已实现待验** Chrome 环境/芯片字典全链及安装受理双进程。真实 Agent、GPU、BM1688 **FIELD_PENDING**。 |

### 19E · PC 证据及 RC 门禁

- 本地 `npm run build --prefix frontend` 含类型检查、离线构建及 125 个本地资源校验。证据包 `R19-migration19-PC-evidence.zip` 包含 16 张已逐张查看截图和 SHA256 清单，包 SHA256 `33aaa1dac58a640710e312a18fcf50e19f102ebf39afdf9eae4799dacdcadd7c`。`a5226846` 是历史构建，包含四尺寸母模型扫描与 1280×720 AI、清洗、标签、标注。`77148068` 是母模型高缩放修复构建，1280×720 Chrome 真 125%/150%、侧栏展开和收起全部保留，检测无横向裁切，安全校验按钮可经滚动全部进入视口。`74667ea2` 为平台映射及只读对账截图构建，1280×720 检查映射表无横向滚动、目标与操作均可见。`bf8da0af` 为 Legacy AI 跨页正式 GT 原回执截图源码。`5d290cd1` 为总览断线后重读真实指标构建。生成素材、丢 ACK 测试及现场沙箱边界见证据清单。
- R21 的 C01–C36、OF01–OF20、UX01–UX12、V01–V12、E1–E8 全矩阵仍待验。本增量仅覆盖上述动作及 G01–G24 表项所列证据，三宿主同条件和所有工作台真缩放尚无完整证据。状态 **IN_PROGRESS**。精确交付 SHA 的 Push、PR、P1Z 与未关闭的非现场关键业务仍为 RC 门禁。

## VUE-MIGRATION-20 · 正式动作与剩余门禁

正式隔离证据按宿主与 Owner 生效。下列含 G01–G24、R21 和 RC 共 42 个记录单元。5 个动作完成本地正式核验，分别为 G10.1、G12.1、G12.3、G12.5、G22.1。其余 37 个记录单元为待验或有独立门禁，其中 G05.2 已明确延期、RC.2 维持授权阻断。全量 RC 门槛按交付 SHA 核验。

| 动作 | 宿主及正式 Owner | 本轮结果和余项 |
|---|---|---|
| G01.1 同名不同 provider、撤权后的读与直接 API 拒绝 | 三宿主，认证及项目 ACL | **CLOSED（provider 独立会话、logout 全续租吊销、直接 API 拒绝、跨项目/跨 actor 读写 404；17b 37/37 Workflow 全绿）**。 |
| G02.1 质量任务指标分母、明细钻取 | 独立 Vue，质量中心 | 已实现待验。 |
| G02.2 失败任务恢复、权限 | 三宿主，原任务 Owner | 已实现待验，执行安全核心改动独立授权。 |
| G03.1 版本备注、回退原回执、引用保护 | 三宿主，算法版本库 | 已实现待验，待同浏览器完成正式回执读回。 |
| G04.1 公共合法 PT 扫描至真实 PREPARE | 独立 Vue，母模型安全扫描及 TrainingPrepare | CI 待验证。已确认原失败源自入口错选算法池，修复见 20A。 |
| G04.2 合法专属 PT、跨项目及跨算法拒绝 | 独立 Vue，母模型资格与项目 ACL | 已实现待验，需正式 Linux 沙箱。同权重 Agent 安装仍现场待验。 |
| G05.1 同图历史跨页、原取消及 CSV | 三宿主，母模型评测 | 已实现待验。 |
| G05.2 正式 GT、人工复核、生成指标、重试 | 母模型评测 | 明确延期，保留历史只读。 |
| G06.1 跨页排除、冻结及读回 | 独立 Vue、Embedded，选择引用 | 已实现待验。大集合引用消费和 PREPARE 需各自证据。 |
| G06.2 部分删除、冻结计划与成员读回 | 独立 Vue、Embedded，正式素材删除 Owner | 已实现待验。 |
| G07.1 公共池默认、显式算法池、跨来源去重 | 独立 Vue，正式负样本池及选材 | 定向本地验证通过。正式 Linux 读回及训练消费仍待 CI，暂不关闭此项。 |
| G07.2 分类并发、停用后多分类保留、跨算法拒绝 | 三宿主，正式负样本治理 | 已实现待验。 |
| G08.1 同源三宿主比较、跨账号未知确认、无 Web Locks | ZIP 写入 Owner | 已实现待验。沿用历史签名、30k 元数据和代际证据。 |
| G09.1 停止、跨宿主恢复、全帧高缩放可达 | 三宿主，视频任务及正式入库 | 已实现待验。三用途历史已验证。 |
| G10.1 保存继续、未保存保护、跨 Tab CAS | 独立 Vue，Annotorious 和 AnnotationRepository | 本地正式通过。两个真实图像，实际 GT 读回，旧 Tab 409 后仍为新版本。 |
| G10.2 跨页队列、Embedded、迟到读取 | Vue 与 Embedded，正式人工标注 | 已实现待验。G10.1 跨图证据只在同页队列内。 |
| G11.1 多来源冻结、参考图记录与权限对照 | 三宿主，AI 创建与既有配置权限 | 已实现待验。参考图仅记录，真实模型消费无证据。 |
| G12.1 跨页选两图、正式 GT、丢 ACK 原请求核验 | Legacy、独立 Vue、Embedded，CandidateStore / AnnotationRepository | 三宿主本地正式通过。核对单次写入、所选两图及未选图原状。 |
| G12.2 部分成功、CAS、失败项恢复、Embedded 转池撤销 | 独立 Vue、Embedded，正式审核及转池回执 | **CLOSED（17b FRS 49461143326 + 6d9 FRS 49465637726 SUCCESS；SPA/Embedded 结束整批、五项统计、焦点取消、转池撤销/回执均覆盖）**。 |
| G12.3 清洗选定删除、保留其余素材及原字节 | 独立 Vue，受控真实 Worker、原计划及素材删除 Owner | 本地正式通过。缩略图绑定扫描 SHA，原图按 SHA 读取。 |
| G12.4 清洗部分失败及确认 ACK 丢失 | 独立 Vue、Embedded，原清洗回执 | **关闭候选**：独立 Vue 真实 Worker 部分失败/ACK 丢失通过；Embedded 原清洗页仍未挂载，但 AI 任务只读目录已提供原生清洗入口（项目与 returnTo 已验证）；`N/A_BY_DESIGN` 仍待产品正式确认，不把未覆盖当通过。 |
| G12.5 转入公共负样本池、按原操作撤销 | 独立 Vue，CandidateStore 与正式负样本池 | 本地正式通过。核对原请求 ID、成员实际加入与移除、候选转出筛选清空、原图 SHA 与正式 GT 不变。 |
| G13.1 模板删除引用保护、坐标诊断、权限 | 三宿主，模板及诊断 | 已实现待验。真实外部推理现场待验。 |
| G14.1 跨页影响、批量修复原回执及合并类别 ID | 独立 Vue、Embedded，正式标签治理 | 已实现待验。沿用引用保护历史证据。 |
| G15.1 首训公共及专属 PT、续用已有版本 | 独立 Vue，SEL 冻结和 TrainingPrepare | **关闭候选**：公共 PT 首训与继承链通过；合法专属 PT 的真实首训/权重授权初始化证据未收齐，仅服务端准入口径不足。 |
| G16.1 历史 Train 和 SHA 别名永久拒绝进入 Test，原 class ID 顺序和 TransferPlan | 独立 Vue，训练选材及 TrainingPrepare | 已实现待验，需同浏览器链精确读回。 |
| G17.1 高比例摘要 Payload 与持续读取 | 请求级投影，既有 GitHub 托管工作流 | 第 21 轮确认 `6ce1d770` 的隔离性能门禁 CI_PASS。1506 Durable 主任务、1 Legacy-only、1069 个绑定摘要的 Payload，双并发 30 热读，342.1／835.3／891.3ms。详见 21A。 |
| G17.2 实际 attempt、日志和实时偏移 | 独立 Vue，训练读取投影 | 已实现待验。执行安全核心独立授权。 |
| G18.1 真实训练曲线、best/final、版本血缘与样本诊断 | 独立 Vue，训练报告及产物 Owner | 已实现待验，缺隔离实际训练产物的完整浏览器读回。 |
| G19.1 固定 Test、实际模型输出、多页诊断、零和缺失 | 独立 Vue，独立评测 | 已实现待验，确定性预测合同证据限于合同。 |
| G19.2 取消、原回执与无效 Test 拒绝 | 三宿主，评测任务及固定集合 | 已实现待验，需正式浏览器链配对证据。 |
| G20.1 来源版本、部分采纳、冻结及 Test 永久排除 | 独立 Vue、Embedded，难样本与训练对应 Owner | 已实现待验。 |
| G21.1 实图质量、候选晋升、原 ONNX/BModel 产物 | 独立 Vue，转换及证据库 | 已实现待验。实际 BM1688 板端现场待验，MLIR 单独续转明确延期。 |
| G21.2 Artifact/OSS/Weight 原回执 | 独立 Vue，模型交付及存储 | 已实现待验，需隔离原回执；生产交付现场待验。 |
| G22.1 非空本地模型归属对账，确认纯读 | 独立 Vue，平台发布归属读取 | 本地正式通过，真实可执行 ONNX，读取前后原 SHA 一致。 |
| G22.2 授权角色、芯片字典及映射原请求 | 三宿主，平台配置 | 映射版本实际冲突及读回通过；其余动作已实现待验。真实新畅联发布现场待验。 |
| G23.1 隔离归档及恢复、ACK、凭据、活跃引用 | 独立 Vue，存储及产物 Owner | 已实现待验，缺有活动引用的原归档和恢复浏览器对照。 |
| G24.1 环境、芯片字典、安装受理及原回执 | 独立 Vue，环境目录、安装任务 Owner | 已实现待验。Agent、GPU、真实硬件现场待验。 |
| R21.1 四分辨率、125%/150% 和两侧栏 | 独立 Vue，PC 浏览器 | 母模型扫描全部指定分辨率、缩放和侧栏状态通过；整站矩阵待验。 |
| R21.2 Embedded、长文本、异常、焦点、滚动 | 三宿主，PC 浏览器 | 各宿主正式业务与视觉应分别登记；C01–C36、OF01–OF20、UX01–UX12、V01–V12、E1–E8 沿用本台账现有条目，缺本轮完整映射。 |
| RC.1 精确交付 SHA 的 Push、PR、P1Z 与 PC 门禁 | GitHub 托管 CI 与验收 | 当前 IN_PROGRESS。 |
| RC.2 生产与执行安全红线 | 生产环境、任务执行安全 Owner | 独立授权阻断。生产默认入口保持试点合同。 |

### 20A–20E 证据索引

- 20A，`e663124509afa67d17561d2b9ce9d8fbff78860e`。基线真实入池回执 affected=1，公共成员 `a92997e0017f4eba`。实际选材 POST 发送 `negative_pool_scope=algorithm`，响应空页，界面因此不可选中。改为公共默认，保留算法显式切换、已确认的草稿按原来源恢复及跨来源冻结、去重和 Test 禁池。3 项定向 Chrome 及离线构建通过，真实 Linux 沙箱链待托管验证。[失败分片](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48983962082/job/150663159973)
- 20B，`1656e5a32c0aacfc79fbba53ea6cdd952d3f7fd5`。复用真实隔离项目、CandidateStore、正式 GT 和权限路径；推理后的候选由夹具生成。旧请求回执测试在正式写入后丢弃 ACK。人工标注单独读回新 GT、SHA 和旧 Tab 409。
- 20C，`61d4a48d87ff842b860922d6a9a8e450b41b60df`。复用 1506 durable 主任务和 1 个 Legacy-only，绑定摘要的有效 Payload 从 12 份提高至 1069 份，30 热读和两次初始读逐次核计验证次数。测量交现有托管 Job，未改 Scheduler。历史短样本数据不作为生产 SLO。
- 20D，`fad80333fac992e0d2412e4bf006ec55cb845d8c`。真实 ONNX 在 CPU 输出 0.75，平台对账显示一条未归属模型，读回 SHA 未变化。证据覆盖对账，不覆盖模型转换、晋升或远端交付。
- 20E，`ae0a70d47ef7e9eda9d6a2ad40770139c373e2fe`。PC 标题和扫描控件紧凑布局、清洗 SHA 绑定缩略图、AI 审核前说明、对接状态及总览错误层级。离线构建校验 126 项本地资源。截图来自隔离项目 Chrome；最终截图清单见本节后续记录。

`ae0a70d47ef7e9eda9d6a2ad40770139c373e2fe` 隔离 Chrome 6 项定向用例全部通过。实看发现 Embedded 换页后遮住新页首图，`d01883a625f5174b2a826f2d4fb626062bcc064e` 改为在新页回到顶部，重新离线构建与定向 Chrome 通过，截图复核首图与标注框完整。其余截图是上一构建证据，相关独立 Vue、Legacy 页面及其业务文件在这两个构建之间无变化。

以下路径相对于本机临时目录，文件未提交。使用隔离项目授权操作者。母模型扫描为两个本机登记且待校验的合法测试权重，Windows 缺少 Linux 沙箱时正确禁用使用，截图只证明 PC 布局。Chrome 设置真缩放以页面 DPR 和 CSS 视口共同核验；动作实际滚动到安全校验按钮。其余截图只证明对应视口及业务状态。旧版 Embedded 裁切截图已由下方修正图替代。

| 截图文件 | 宿主与场景 | SHA256 |
|---|---|---|
| `r20-zoom\mother-model-pending-1280x720-zoom-100-collapsed.png` | 独立 Vue，分辨率、真缩放和侧栏见文件名 | `3a57b28414f28cb7e652637da00d1f286edcca311499f430d994a54bbacd335d` |
| `r20-zoom\mother-model-pending-1280x720-zoom-100-expanded.png` | 独立 Vue，分辨率、真缩放和侧栏见文件名 | `75594093a059ccbd722df4ed12e1dd272e85b45e27c7ee99b500e3a852db217a` |
| `r20-zoom\mother-model-pending-1280x720-zoom-125-collapsed.png` | 独立 Vue，分辨率、真缩放和侧栏见文件名 | `196311906895d44bc626b5e74b319da404d8c21f68c8b1ef52ff6e9c3bba0454` |
| `r20-zoom\mother-model-pending-1280x720-zoom-125-expanded.png` | 独立 Vue，分辨率、真缩放和侧栏见文件名 | `ba5a03d0b166dab7ef9f40d28257aa02fbef021cce4f9dd3ad92d552b377ac45` |
| `r20-zoom\mother-model-pending-1280x720-zoom-150-collapsed.png` | 独立 Vue，分辨率、真缩放和侧栏见文件名 | `437ba47a7bd485a835c73184403cdb0b3dfa08b915bf4fcb14cd6ac61e3ca23f` |
| `r20-zoom\mother-model-pending-1280x720-zoom-150-expanded.png` | 独立 Vue，分辨率、真缩放和侧栏见文件名 | `bddeb254023bca112675a6cdfad55c62bb0fc048e0473b0a5748f052a80e6819` |
| `r20-zoom\mother-model-pending-1366x768-zoom-100-collapsed.png` | 独立 Vue，分辨率、真缩放和侧栏见文件名 | `eb96aeea0fdf0a027f2601abfa8b0b393e038efa2cb21141faaf9311f7ce05e0` |
| `r20-zoom\mother-model-pending-1366x768-zoom-100-expanded.png` | 独立 Vue，分辨率、真缩放和侧栏见文件名 | `b34919f42888cb8125cacab5437e57979964cf91d81d1b24bc0630526d37e39d` |
| `r20-zoom\mother-model-pending-1440x900-zoom-100-collapsed.png` | 独立 Vue，分辨率、真缩放和侧栏见文件名 | `3cb00c43b6ce043614696e674267eb90e40a822f9454c71e30a2eadf25de916a` |
| `r20-zoom\mother-model-pending-1440x900-zoom-100-expanded.png` | 独立 Vue，分辨率、真缩放和侧栏见文件名 | `60da4587b651fa40c56a384c6b1754306ec22de1af6c4979a08c7a1af98a365b` |
| `r20-zoom\mother-model-pending-1920x1080-zoom-100-collapsed.png` | 独立 Vue，分辨率、真缩放和侧栏见文件名 | `4c2d2ecc7e68caeb3f0dea09fe4edaa2262b744f04afd5446617c459b952d303` |
| `r20-zoom\mother-model-pending-1920x1080-zoom-100-expanded.png` | 独立 Vue，分辨率、真缩放和侧栏见文件名 | `0cf88000457853a5a390b201a6ef7c2a67de6fa887ee33e168abc6db23d40c75` |
| `r20-verified\ai-review-api-roundtrip-Le-f1742-ted-candidates-to-formal-GT\ai-review-cross-page-formal-gt-legacy.png` | Legacy，1280×720，100% | `61cf43988c0b63e9b2d1b6d10bda10603981431873facde600b6417ee8509dab` |
| `r20-verified\ai-review-api-roundtrip-Vu-9ff8d-ted-candidates-to-formal-GT\ai-review-cross-page-formal-gt-vue.png` | 独立 Vue，1280×720，100% | `0fa3cee5c89e3b74a14216263a7c36f2239ac5a74d9853ace0b3da876cf44002` |
| `r20-verified\cleaning-real-worker-recei-081b5-aterials-and-original-bytes\cleaning-real-worker-review-1280x720.png` | 独立 Vue，1280×720，100% | `ea209cab022e9b885a357fe84ba4677b2ed427d691fe86e6070142788e03f5f1` |
| `r20-verified\external-algorithm-platfor-beb2b-onciliation-stays-read-only\platform-mapping-1280x720.png` | 独立 Vue，1280×720，100% | `abc9d163c983ecd9f04f09466e1ef2e9839c26afce77f0593781bd1f96ae9ea3` |
| `r20-verified\external-algorithm-platfor-beb2b-onciliation-stays-read-only\platform-reconciliation-1280x720.png` | 独立 Vue，1280×720，100% | `62cee0a8b714ff8be79ab9e741707ef829835785ac4f04ceb32abcae129faeb0` |
| `r20-verified\material-workflows-Vue-for-8093d-same-GT-against-a-stale-tab\vue-formal-annotation-cas.png` | 独立 Vue，标注冲突 | `bc62d3af61997591bdae3f8b61a4427385d64d13b3ea7bf96559f72c14a64f48` |
| `r20-embedded-final\ai-review-api-roundtrip-Em-0a6c9-ted-candidates-to-formal-GT\ai-review-cross-page-formal-gt-embedded.png` | Embedded，1280×720，100%，分页整改后 | `387c49cb20c980928b3958ea82ec89af2fea16be7a37d9f8779f2edf7889b8cf` |
| `r20-review-transfer\ai-review-api-roundtrip-Vu-9ff8d-ted-candidates-to-formal-GT\vue-review-formal-transfer.png` | 独立 Vue，1280×720，100%，正式转池回执；构建 `d01883a625f5174b2a826f2d4fb626062bcc064e`，后续仅扩充验证 | `dea0f859dfc750c03cc6faa5c813701d239eb8d34b39d1a0e6245b7fc571a957` |

## VUE-MIGRATION-21 · 核心业务集中核验

沿用原 42 个编号及关闭条件。新增关闭 **G17.1 隔离性能门禁**。累计 5 项本地正式核验和 1 项历史精确 SHA 的专题 CI 门禁通过，仍有 36 项未达相应关闭条件，其中 G05.2 已明确延期，RC.2 继续独立授权。G12.1 的三宿主本地验证与托管门禁独立。应用发布门槛仍为 IN_PROGRESS。

| 原编号 | 本轮实证与剩余动作 |
|---|---|
| G04.1、G07.1 | `03faa9c8` 使用正式分页 `membership_scope`。隔离 API 定向通过，公共池会员与算法池范围分别验证；Windows 浏览器履行 sandbox fail-closed 后跳过 Linux 训练段。公共 PT 登记名、模型 SHA、五张 Train、一张独立 Test、一张 Train-only 和 PREPARE 原回执尚待 Linux 托管日志，禁止当成本地通过。G04.2、G15.1、G16.1 的专属、无版本、继承与历史 SHA 别名完整链仍待验。 |
| G12.1 | 精确基线 `6ce1d770` 的分片 1 trace 中 `catalog-preview.js` 和 CSS 均 404，本地只提供独立 SPA 时复现同一挂载失败。全量离线双构建后，Legacy、独立 Vue、Embedded 3 个定向 Chrome 通过。Embedded 验证真实 catalog manifest 动态入口及三个资源 HTTP 200，保留 25 张跨页、两张正式 GT、未选 GT 原状、掉 ACK 只读原请求、一次写入及首图验证。新提交托管门禁仍待结果。 |
| G12.5 | 原提交 `bb0de050` 已正常推送，独立 Vue 再验正式转池及同请求撤销。池成员实际变化，原 SHA 和正式 GT 不变。 |
| G17.1 | [Algorithm SQL Store Job 150683443698](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48990426947/job/150683443698) 在 `6ce1d770` 成功。1506 Durable 加 1 Legacy-only，1069 摘要绑定，双并发 30 热读，冷 342.1ms，p50 835.3ms，p95 891.3ms，RSS 206426112→220811264 B，最大热响应 12388 B。32 次读取验证 34208 个摘要。这是隔离性能证据，样本、执行核心和生产 SLO 口径保持原合同。 |
| G18.1、G19.1 | `70c1458e` 验证实际 CPU 一轮训练，读取真实 `results.csv` 及 `best.pt` 和 `last.pt`，训练曲线由现有报告读取层投影。使用正式评测推理器和评分器对独立留出测试夹具实跑，person mAP50 为 0.0，fire 无测试真值为 null，原图与 checkpoint SHA 不变。该实验走 TransferPlan 训练适配器及推理评分，缺正式 TRAINING 任务版本归档和独立 Test 冻结、完整正式浏览器报告及多页诊断。G17.2、G19.2、G20.1 本轮未完成。 |
| G21.1、G21.2 | 现有部署 Worker 的真实 PT→ONNX 同图数值和检测比较通过，另验证 FP16 证据进入质量预检，`hardware_verified=false`。FP32 ONNX SHA `1a721ba15757f5e2aa41569beb0fbc6c93e9fd598523658fa639d694b9aca2ea`，FP16 ONNX SHA `186c07b8f9fd543b239f25bcebba6b08ccb2cbdf68ff2bbdf26a12709fa9bd15`。正式候选晋升、Artifact/Weight 原回执仍待验。BM1688 实件/板端、真实 OSS、真实新畅联发布保留现场边界。 |
| G23.1、G24.1 | 隔离正式存储仍有活跃素材引用时拒绝删除，定向通过。安装过期 SHA 拒绝、同 ID 原回执、重复意图及跨 provider 查询隔离通过既有合同用例，受控用例替代模型和节点探针。正式归档恢复、双进程真实受理和真实 Agent 执行仍分别待验。 |
| G10.2 | `87f959bf` 独立 Vue Chrome，49 张真实存储素材和 48 张正式队列页，保存第 48 张后到第二页，核对新图解码尺寸和 SHA、正式 GT 及另一 Tab 409。Embedded 与迟到读取仍待验。 |
| G12.4 | `7d19bd57` 真 Worker 完成删除计划，确认 POST 正式写入后丢弃 ACK，刷新按原清洗任务查到 done，未产生第二次确认提交；核对未选素材、保留成员、原字节 SHA。部分失败组合仍待验。 |
| G14.1 | 独立 Vue 标签定向用例实证改名保留原 class ID，重读同一删除回执。跨页合并影响和批量修复未关闭。 |
| R21.1、R21.2 | 实看 Chrome 新图，覆盖四档 PC、1280 真 125%/150% 和两侧栏，含 Legacy、独立 Vue、Embedded。修复场景实测的重复标题和返回入口，并把缺失训练报告提示提升至首屏，保留有效报告指标及原操作。缺非空正式训练报告、独立评测、转换交付和角色矩阵的完整 PC 门禁。已有 C/OF/UX/V/E 索引与未测组合继续保留。 |
| 其余原编号 | 前表各项缺口维持原状态，现场与任务执行核心仍独立授权。 |

21A 基线证据：[Embedded 分片](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48990426939/job/150683532361)、[母模型分片](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48990426939/job/150683532336)、[P1Z](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48990426939/job/150687013698)。P1Z 仅对应基线 SHA。

21E 审计包 `VUE-MIGRATION-21-PC-20261213.zip` 在共享工作区交付，含 21 张本轮 Chrome 截图、4 份真实 CPU/ONNX 证据文件及 manifest。包 SHA256 `3abc009b3d4f8bf8fe960b8a8f33b5b81616a78c00088f9845510d59c0a0a74b`。逐图区分实际构建、场景、尺寸、CSS 视口、真缩放和宿主。整改前对照和最新构建分目录保存。

## VUE-MIGRATION-22 · 正式资格、同源转换与 PC 操作

沿用原 42 项，维持原关闭 6 项 G10.1、G12.1、G12.3、G12.5、G17.1、G22.1。其余 36 项原关闭条件尚未满足，其中 G05.2 明确延期、RC.2 独立授权。

| 批次与原编号 | 证据及未关闭范围 |
|---|---|
| 22A · G04.1 / G07.1 | 基线 [失败分片](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48996922301/job/150704328062) 的项目池选材返回空集合。`7c677fce` 用正式就绪及负样本审核接口绑定版本、训练标签及原图 SHA；Windows 定向已执行到公共池审核成功和零框真值读回，PT 安全检查继续 fail-closed。Linux 沙箱及 PREPARE 精确成员仍需 CI；专属、外部首训、继承、历史 SHA 别名尚未关闭。 |
| 22B · G18.1 / G19.1 | `f03fb0f2` 断言 Train、Val、留出图 SHA 隔离，实际 CPU 适配器训练与评分通过，并纳入现有托管分片，保留真实 checkpoint 和曲线证据。正式 TRAINING 主任务、版本归档、固定 Test、报告分页和难样本冻结仍缺正式端到端证据。 |
| 22C · G21.1 / G21.2 | `d7ff45ba` 同源同图数值回归通过。另使用 22B 实际 best.pt（SHA `2724970a48bac39b1558597e9ab277ed80c819e94c6c3cd8f8195d39c6fcd394`）运行正式转换工具的隔离作业，FP32 报告 consistent，FP16 报告 difference_detected，保留原报告。既有质量门禁的拒绝用例和本地正式 Artifact 读取用例通过。该 checkpoint 尚无正式版本绑定，未晋升或发布。正式候选、Weight/OSS 原回执、归档恢复、安装受理仍待验。 |
| 22D · G06.1 / G10.2 / G12.2 / G14.1 | PC 独立 Vue 实测明确选择进入两张专属队列，返回恢复筛选和选中；跨页 CAS 与候选跨页 GT/原回执均定向通过，另有选择排除、治理和目录的 UI 合同验证。负样本转池部分失败恢复测试通过。两项标签修复旧夹具在准备阶段被正式活跃标签保护拒绝，未放宽规则，合并及批量修复仍待正式核验。Legacy、Embedded 的新增 PC 操作未完成。 |
| 22E · R21.1 / R21.2 | 独立 Vue 素材库四档 PC、Chrome 真 125%/150% 和两侧栏，AI 审核 1280 下 100%/125%/150%，实看 12 张新图并对照 2 张历史图。标签、操作分层和正式队列变更可见。全站、三宿主及非空正式训练/交付仍缺 PC 证据。 |
| RC.1 | 精确基线 P1Z 成功。最新交付按其精确 SHA 查询，未把基线成功转移到新提交。 |

证据包 `VUE-MIGRATION-22-PC-20261213.zip` 共 14 张截图及 6 份证据，SHA256 `0ecf8eaff47f3555e4605b12e816c93c58243927cc1b56a9009aef3f46b57a6f`。内外 manifest 与各成员哈希已核验。

## VUE-MIGRATION-23-CLOSE · 业务与 PC 收口证据

保持原 42 项关闭条件。关闭 6 项 G10.1、G12.1、G12.3、G12.5、G17.1、G22.1，36 项尚未关闭。

| 批次与原编号 | 正式证据与余项 |
|---|---|
| A · G04.1 / G07.1 / G08.1 / G11.1 | `d43ed064` 按现行 AI 标注按钮和真实 ZIP 菜单入口通过定向 Chrome，保留原请求与入库。训练冻结后提交仍要求背景审核确认，测试在第二步真实勾选并核验提交字段；Windows 验证资格及沙箱拒绝，Linux 实际 202、PREPARE、精确成员和 TransferPlan 等待托管。专属、继承和历史 SHA 链保留原余项。 |
| B · G17.2 / G18.1 / G19.1 / G19.2 / G20.1 | `1287be7c`、`82e4fa5f` 将同一 Linux 浏览器链接入现行 `task_worker.py --roles training --once`，仅 GitHub 托管隔离环境，限定 CPU、1 epoch、96px，并校验 attempt、冻结、正式训练版本、best/last 摘要、报告曲线和固定 Test。用例本地未执行训练段，不能认定归档或固定 Test 通过。多页诊断、难样本迭代冻结和非法 Test 组合仍待验。 |
| C · G21.1 / G21.2 | `b682a355` 在原比较器输出候选置信度排序、精确并列数及实际候选索引交集；区分输入框越界与还原越界。重放 R22 实件，FP32 每图排序相同、保留索引交集 29；FP16 排序不同，每图相邻并列由 162 增至 186、保留索引交集 2。全部拒绝原因是输入框超界，FP32 116、FP16 132，当前阈值及准入结果未改变。FP16 仍阻断，FP32 尚无正式版本、Artifact 和类别合同，晋升、隔离 OSS/Weight、归档恢复与现场仍待验。 |
| D · G06.1 / G10.2 / G14.1 | 逐张标注绑定账号、项目、浏览器队列令牌。真实 Chrome 验证明确两张成员、刷新、返回保留筛选及选中，以及新选中后旧路线拒绝。筛选全选仍保留正式批量范围，逐张标注要求明确勾选。正式标注保护不变。两个标签修复用例用正式项目目录和标注 Owner 建立历史数据，验证合并、一次正式范围冻结、外部 CAS，以及拒绝直写非活跃标签。跨页正式治理和 Embedded 等原关闭条件仍待验。 |
| E · R21.1 / R21.2 | 独立 Vue 素材库四档 PC、真 125%/150% 及两侧栏；AI 审核 1280 下三种真缩放。合并重复快捷筛选、增加可搜索标签名，收起空批量区和旧审核工作台入口。实看 14 张新图，同一隔离项目的 R22 两张高缩放图作为历史对照。全站 G01–G24、三宿主及正式训练/评测/交付 PC 门禁尚未完成。 |

证据包 `VUE-MIGRATION-23-CLOSE-PC-20261213.zip` 共 16 张截图及 2 份重放报告。SHA256 `8aeee60f7624776b46c77635794ceeb1db579489f4619ed2b6a29342e134920f`。已核对 manifest 和成员哈希。基线 P1Z 为 SKIPPED；新交付 SHA 的状态独立核验。

## VUE-MIGRATION-23-CLOSE-CONTINUE · 23A 精确 SHA 结果与判定

基线 `caed8c70` 的 7 项失败已按真实交互裁决，不再以旧按钮/旧占位满足测试。

| 精确 SHA | 实际结果 | 裁决 |
|---|---|---|
| `caed8c70`（基线） | frontend 单元 1914/1（`native-app-entry-contract.test.mjs:30`）；nav1 3 失败（素材删除 5 处「已选 0 张」）；nav2 3 失败（训练确认 + 两处素材删除）；nav3、PR 22/22 通过；P1Z SKIPPED | CI_FAILED |
| `9d10b2da` | 单元与 Vue 构建通过；Chrome 验收 167 通过 / 7 失败（全部为旧占位与旧文案断言）；nav1 SUCCESS；nav3 SUCCESS；nav2 151 通过 / 1 失败（仅训练链）；P1Z 因 frontend 失败而 SKIPPED | CI_FAILED，失败集合已收敛 |
| `69939064` | prepare SUCCESS；frontend SUCCESS（单元 + 双构建 + Chrome 验收全部通过）；nav1 SUCCESS；nav3 SUCCESS；nav2 FAILURE（`Real Chrome runtime regressions` 仅剩 `mother-model-training-chain.spec.mjs:106`）；P1Z 首次实际执行：`One isolated P1Z real-entry acceptance` SUCCESS，`Native AI single-image review against the real API`（`native-ai-review-decision.spec.mjs`/`native-ai-review-draft.spec.mjs`）FAILURE，后续设计证据步骤 SKIPPED | CI_FAILED（2 个真实失败点，已精确到步骤与文件） |
| `c8be7d07` | 仅追加本台账与 handoff 的 23A 证据，应用源码与 `69939064` 相同；精确 SHA 状态独立核验，不继承上一条 | 文档提交 |

训练创建确认阻断根因（实测，非猜测）：`TrainingCreate.vue` 的 `<el-form>` 未声明 `novalidate`，Element Plus 将 `el-input-number` 渲染为原生 `input[type=number] step="1"`；自定义模式下 `lr0/lrf/momentum/...` 的小数默认值落在折叠的高级参数区内，触发原生 `stepMismatch`，Chrome 拒绝派发 submit（trace 记录 10 次 `An invalid form control with name='' is not focusable.`，无 `POST /train/start`，无确认弹窗，无任何错误提示）。`9d10b2da` 由草稿自身承担准入校验（`inspect`/`submit` + 服务端准入），保留原 202、PREPARE、冻结成员、TransferPlan 与 SHA 断言。

素材库与审核的 PC 收口：删除成功后不再渲染空选择面（`已选 0 张` 及空批量栏），`9d10b2da` 的删除用例改为断言真实契约——已删行消失、无选择计数、无删除所选操作、显式选择存储被清理；`69939064` 同步修正 5 个前端验收用例，并把「完整审核工作台」保留为低频「其他入口」回退链接（同一 legacy 页面与项目范围），不作为常驻按钮。素材库统计合并为单一「当前范围」行（含共 N 张、已标注、未标注、已确认无目标、未知），移除整项目重复统计与仅紧凑模式的快捷状态块，`status-counts` 轮询随之移除；卡片与详情统一「标注」文案。

定向本地验证（L3，Windows，隔离静态宿主）：`native-material-selection`、`native-materials` 5/5；`native-ai-review`、`native-ai-review-bulk` 12/12 与 3/3；`native-ai-tasks`、`native-ai-create`、`app-shell` 全部通过；`native-training` 18/18；`node --test tests/frontend/native-app-entry-contract.test.mjs` 3/3；`vue-tsc --noEmit` 通过；`npm run build --prefix frontend` 双构建与离线校验通过。上述为独立 Vue 静态宿主证据，不等于正式后端或三宿主验收。

剩余余项（本轮未推进项，不冒充通过）：23B 正式 202/PREPARE/实际 TRAINING/版本归档/固定 Test 在 `9d10b2da` 仍未执行到（确认门禁此前阻断）；23C 无新增实件，FP16 继续阻断、FP32 仍无正式版本/Artifact/类别合同；23D 各业务域未开展新验证；23E 未生成新截图。

## VUE-MIGRATION-23-CLOSE-CONTINUE · 本轮证据与现场边界

- 开工：HEAD = 远端 `caed8c70`，工作区干净，无 Codex 未提交/未推送遗留；四份受保护未跟踪文档未触碰。
- 精确 SHA CI 事实：`9d10b2da` nav2 的 `Verify real CPU training history and held-out model scoring` 步骤 SUCCESS（真实 CPU 适配器在托管隔离环境实际执行），但浏览器训练链在确认门禁前失败，因此正式训练、版本归档、best/last、报告与固定 Test 仍为 NOT_VERIFIED。
- 无法实际查看截图的限制：当前执行模型无图像输入能力，本轮新增截图无法由主 Agent 目视复核；PC 视觉验收（R21.1/R21.2）需要具备图像能力的执行者复核托管截图产物，或由用户确认。DOM/计算样式级断言与精确 SHA 日志为当前可提供的最高等级证据。
- 现场与独立授权边界保持不变：真实 BM1688、生产 GPU、生产 Agent、真实 OSS、真实新畅联发布、生产库与 Task 执行安全核心均未触碰；RC.2 继续 BLOCKED。
### 23A 收口（第二轮接续）

- `69939064` 实测两处剩余失败的真实根因（非猜测）：
  1. `mother-model-training-chain.spec.mjs:317` 收到 `BAD_REQUEST: 自定义训练模式必须使用手动资源策略`。确认弹窗已正常打开、submit 已派发（前一阻断已解除），但 `createTrainingDraft` 允许把预设模式遗留的 `resource.strategy='auto'` 带入自定义模式，而 `platform_core/training_create_api.py:206-211` 明确要求 `custom → manual`、`manual → 1≤batch≤4096`。`e76fba42` 在草稿规范化层强制 `custom → manual` 并加入单元回归（`tests/frontend/training-draft.test.mjs`，90/90 通过）。
  2. `native-ai-review-decision.spec.mjs` 仍在断言被删除的「已选 0 张」与可用的「清空选择」按钮。`c3ed2e72` 改为断言该状态下没有选择面、没有正式入库动作、没有清空动作（本地真实隔离后端 Chrome 2/2 通过，含 draft 用例）。
- `c3ed2e72` 已推送，精确 SHA 的 Frontend Runtime Stabilization（frontend / nav1 / nav2 / nav3 / P1Z）状态待独立核验，不继承 `69939064` 结论。
### 23A 第二轮结果（精确 SHA `c3ed2e72` / `f9667b10`）

- `c3ed2e72`：frontend SUCCESS（单元、双构建、Chrome 验收）；nav1 SUCCESS；nav3 SUCCESS；**P1Z SUCCESS**（`One isolated P1Z real-entry acceptance`、`Native AI single-image review against the real API`、设计证据采集均通过）；nav2 FAILURE，但训练链已由 `POST /train/start` 的 400 推进到 **PREPARE 阶段**，实际错误为 `RemoteTrainingPreparationError: 以下显式提交的正式负样本无法证明属于目标算法: ef8e9ce1b3f04742`。
- 根因：`TrainingCreate.vue` 定义了 `previewNegatives` / `confirmNegatives`，但没有任何控件绑定它们；公共池负样本只能被“应用”，任务级正式负样本回执（`/negative-preview` + `/confirm-negatives`，`AnnotationRepository.confirm_task_negatives`）从未写入，因此 PREPARE 按合同拒绝。
- `f9667b10`：在训练创建中补出「核验任务级负样本回执 → 勾选确认 → 确认负样本范围」的真实正式入口，回执与确切负样本成员集绑定，训练链用例改为断言真实回执并读回「已写入 1 条」；`vue-tsc --noEmit` 通过。精确 SHA CI：frontend SUCCESS，整体 FAILURE，nav2 仍有失败（失败点待下一轮按 `f9667b10` 的 nav2 日志确认，不得沿用 `c3ed2e72` 结论）。
### 23A 第三轮：训练链根因链（精确 SHA 逐段）

`69939064` 起，训练链的失败被逐段前移并均落到真实合同，不是夹具问题：

1. `69939064`：`POST /train/start` 400「自定义训练模式必须使用手动资源策略」→ `e76fba42` 草稿层强制 `custom → manual`。
2. `c3ed2e72`：submit 成功，`PREPARE` 抛 `TRAINING_NEGATIVE_ALGORITHM_ATTRIBUTION_MISSING`（公共池负样本无任务级回执）→ `f9667b10` 补出「核验任务级负样本回执 → 显式勾选 → 确认负样本范围」，走既有 `/negative-preview` 与 `/confirm-negatives`。
3. `f9667b10`：预览未出现 → `156513c8` 改为断言预览响应体，取得真实 422 `train_image_ids 不能为空`。
4. `156513c8`：`negativeScope()` 未携带规范 split 字段 → `aca618b5` 以 `payload()` 为基线。
5. `aca618b5`：仍为同一 422，因冻结选择引用时规范 start payload 会删除 `train_image_ids`/`test_image_ids`（`static/modules/training-draft.js:327`），而负样本 Owner 的 SplitRequest 校验要求显式成员 → `f0ef5cf2` 显式补充两组成员 ID。

`f0ef5cf2` 已推送，精确 SHA 的 Frontend Runtime Stabilization 待核验。`156513c8`/`aca618b5` 的 nav1/nav3/P1Z/frontend 均通过，唯一失败项始终是 `mother-model-training-chain.spec.mjs`。

## VUE-MIGRATION-23-CLOSE-FINAL · 23A/23B 真实链路逐段收口（2026-12-13）

基线 `aa2d1348`（GPT 独立核验：nav2 151 passed / 1 failed，失败为 `mother-model-training-chain.spec.mjs` 的 PREPARE 后父任务断言）。本轮按真实合同逐段前移，全部失败点均由 CI 实测给出，不靠猜测。

### 精确 SHA 逐段事实

| 精确 SHA | 实测结果 | 处置 |
|---|---|---|
| `79b1cfc1` | nav2 151/1：PREPARE 阶段全部断言通过，失败点前移到 `JSON.parse(python(prepare,...))`，报 `SyntaxError: Unexpected token '资'` | `4840a41c` 把 `resolve_resources` 的 `[资源决议]` 诊断改走 stderr，浏览器链只读 stdout 最后一个 JSON 文档 |
| `4840a41c` | nav2 151/1：真实训练已领取并执行，任务 `FAILED`，错误 `ValueError: evaluation predict_imgsz is invalid` | `65b45484`：正式盲测下限收敛为 `FORMAL_BLIND_EVALUATION_MIN_IMGSZ=128`，`train_worker.py`/`checkpoint_validation_worker.py` 的盲测推理与回执统一提升到该下限，不再让已成功训练因小尺寸评测失败 |
| `65b45484` | nav2 151/1：PREPARE `SUCCEEDED`、父任务 `QUEUED`/`queued`/`capabilities=["training.ultralytics"]`/`resource_key="training:cpu"`、`training.ready` 回执一致、`training_input_state=READY`；真实训练 `SUCCEEDED`，版本血缘、`snapshot_id`、`artifact_verified`、best/last SHA256 与 `verified_models` 全部通过；失败点为 `training_report['history']` `KeyError` | `44037dae`：reader 报告在自带 history 缺失时回退到任务遥测 Owner，并把 Ultralytics 键拍平为报告历史合同，附 `history_source` 如实标注 |
| `65b45484` | `v42.25 Release Regression` 1 failed / 420 passed，唯一失败为既有源守卫仍要求 `imgsz=int(args.imgsz)` | `28ac833b`：守卫改为断言两个 worker 的 `blind_imgsz = max(训练尺寸, 下限)` 且回执记录该下限 |

### 23C/23D/23E 本轮实件

- `e84c9e1d`：坐标合同拆分——`auto_label.adapt_coordinates` 新增显式 `clip`（默认 `reject`，AI 候选路径语义不变），检测验证允许合法画布边缘裁剪并报告 `coordinate_clipping`；padding-only、反向、零面积、非有限、错误 scale/padding 仍拒绝；`numeric_consistency` 输出 `coordinate_clipped` 与 `original_coordinates.clipped`。
- `bd532829`：负样本证据改为服务端消费冻结引用（`train_selection_ref` 在同一 `selection_context` 围栏内展开），前端不再分页物化 2 万级成员；`5228fa20` 进一步把冻结 Test 引用纳入任务级负样本证明摘要，切换 Test 范围即令旧 proof 失效（409）。
- `5228fa20` 的 `Remote Training Runtime`（push Run 49122867843）**SUCCESS**：新增三个冻结引用/Test 绑定用例在 Linux CI 实际执行通过。
- `1c47d683`：训练证据写成真实文件 `verified-training-archive.json`（build_sha、报告身份、评测身份）并纳入 shard-2 Artifact。
- 23E 沿用现有 `p1z-workbench-<sha>`、`vue-catalog-preview-<sha>`、`ai-annotation-ui-<sha>-shard-1/2/3` Artifact；本执行模型无图像输入能力，视觉结论保持 `VISUAL_NOT_VERIFIED`。

### 原 42 项判定

- 本轮**不新增**分母，**不降低**原关闭标准；G04.1/G18.1 的关闭判定以「同一条浏览器链完整通过」为前提，待 `44037dae` 分片 2 实际结果确认后再写入。
- G06.1/G07.1 的「大集合引用消费、正式 Linux 读回、训练消费」已取得本条 23D 实件与 Linux CI 通过证据，但原标准要求的跨页排除/冻结/成员读回实景证据仍按原口径判定，不提前关闭。
- FP16 继续阻断、BM1688 保持 `HARDWARE_PENDING`、RC.2 保持独立授权阻断。

### 23B 正式编排闭环通过（精确 SHA `44037dae`）

Run 49125802458（Frontend Runtime Stabilization，push，SHA `44037daed4ae96d12fa0d1cf046eb19d81005a4a`）：

| Job | 结果 |
|---|---|
| prepare-browser-environment | SUCCESS |
| frontend（单元、双构建、Chrome 验收、隔离截图） | SUCCESS（15:19:16） |
| browser-navigation (1) | SUCCESS |
| **browser-navigation (2)**（152 项，含真实训练链） | **SUCCESS（15:23:31）** |
| browser-navigation (3) | SUCCESS |
| P1Z（`p1z-workbench-44037dae…` ≥12 MB） | 已产出 Artifact |

同 SHA 另三个 Workflow 亦 SUCCESS：`Training Input Integrity`（49125807524）、`Remote Conversion Runtime`（49125807603）、`Task Runtime Truth`（49125807410）。

Artifact（GPT 可直接取用目视/证据审查）：

- `ai-annotation-ui-44037daed4ae96d12fa0d1cf046eb19d81005a4a-shard-2`，ID `16681875846`：`verified-training-input.json`、`verified-training-archive.json`、`mother-model-*.png`（四档视口/恢复草稿/已准备任务）；
- `ai-annotation-ui-…-shard-1`，ID `16681063562`；
- `p1z-workbench-44037daed4ae96d12fa0d1cf046eb19d81005a4a`，ID `16680988900`；
- `vue-catalog-preview-44037daed4ae96d12fa0d1cf046eb19d81005a4a`，ID `16681561600`；
- `vue-app-perf-…`，ID `16681302819`；`browser-fonts-…`，ID `16681126536`。

### 本轮编号判定（按原关闭标准，不扩分母）

**G04.1 CONTRACT_PASS / REAL_PRETRAINED_FIXTURE_PENDING（独立审计后降级，不按完整关闭计）**

- 原需求：公共合法 PT 扫描至真实 PREPARE；Owner：独立 Vue 母模型安全扫描 + TrainingPrepare。
- 已证明（合同与流程）：同一次真实 Chrome 链；`POST /api/v63/base-models/discovered/scan` 202 → 登记得到 2 个 `VERIFIED`/`trainable`/`public_mother_eligible` 资产 → 选择**非默认**母模型 → `POST /train/start` 202 → PREPARE 子任务 `SUCCEEDED`（attempt=1）→ 父任务 `QUEUED`/`stage=queued`/`capabilities=["training.ultralytics"]`/`resource_key="training:cpu"`、`training_input_state=READY`；Artifact `16681875846`。
- **不能证明**：真实官方预训练母模型的公共资格与预训练权重继承。当前夹具为 `YOLO('yolo11n.yaml')` 随机初始化 PT（类别名为 "0"…"79"），只能证明 PT 结构、安全沙箱、登记与 PREPARE；证据文件已显式写入 `fixture_kind=synthetic_yolo11n_yaml` 与 `pretrained_fixture=REAL_PRETRAINED_FIXTURE_PENDING`，不得描述为真实预训练母模型。
- 补齐条件：固定来源/固定 SHA 的官方预训练 PT（如 `yolo11n.pt`）完成扫描→登记→沙箱→非默认选择→PREPARE→真实类别名/ID 与 TransferPlan 读回，方可按完整关闭计。
- 未验证边界（不属 G04.1）：专属/同权重 PT、跨项目与跨算法拒绝（G04.2）、现场 Agent 安装。

**G18.1 PARTIAL（真实曲线/产物已通过，样本诊断仍待显式证据）**

- 已验证：真实 CPU 训练 `SUCCEEDED`；`training_lineage.task_id`、`snapshot_id`、`artifact_verified=True`、best/last 权重实际文件 SHA256 与 `verified_models` 逐条一致；正式报告 `GET /api/v44/.../report?reader_view=true` 返回 `job_id`/`version_id` 与 `history:[{epoch:1}]`，曲线来自任务遥测 Owner（`history_source=telemetry`，新增拍平与来源标注）；固定 Test 评测 `status=succeeded`、`image_count=1`、`benchmark_scope.test_image_count=1`、`binding_level=bundle_verified`、`protocol.predict_imgsz=128`（正式盲测下限）。
- 未验证：`error_samples` 样本诊断在正式报告中的显式断言、best epoch 与 final epoch 的分离断言。按原标准保持 PARTIAL，不提前关闭。

## VUE-MIGRATION-24 · Legacy 依赖分级（有效状态）

原则：**存在 Legacy 链接不等于迁移失败**；只有「Vue 已部分实现、正常业务仍需跳回 Legacy」或「Vue 未实现」才计入待补。禁止删除合法的历史回退入口。

| 业务域 | Vue 原生实际承接（证据） | Legacy 入口角色 | 分级 |
|---|---|---|---|
| 训练创建 | 三步弹窗、正式 202、PREPARE/READY、冻结引用（`44037dae` CI） | 无必需回退 | A |
| 训练任务 | 列表/详情四 Tab、暂停/继续/停止/恢复/核验（`training-tasks-native` 本地 8 项通过；本批把低频回退收进「更多任务操作」） | 完整任务操作、停止任务**原页面**（历史回退，语义不同） | A |
| 训练报告 | 曲线/best/final/独立评测/样本诊断/溯源入口；真实非空报告已 CI 读回 | 「完整训练溯源 / 原训练溯源」= 历史深链 | A |
| AI 任务 / 审核 / 清洗 | 三栏审核、批量 GT、真实清洗 Worker 与原回执 | 「完整审核工作台 / 完整清洗工作台」= 历史回退 | A |
| 素材库 / 上传 / ZIP / 标注 | 浏览、直接标注、ZIP 6 列复核、批量与恢复 | 「完整上传工作台」= 历史回退 | A（上传正式确认路径本批未重验 → 见下） |
| 负样本池（公共/算法） | 原生池页与分类治理 | 原池入口 = 历史回退 | A（成员逐成员读回本批未重验） |
| 算法库 / 版本 / 报告 | 卡片式算法库、版本详情、版本报告、回退 | 版本 `conversion/delivery/lineage` 原页 = 历史与深度操作回退 | A |
| 转换 | 创建、详情、历史、环境四页 | 「完整转换工作台」= 历史回退 | A（正式产物交付见 24F） |
| 交付与发布 | `ModelDeliveryNative`、`ExternalPublish` | 「完整新畅联交付工作台」= 历史回退 | A（现场发布 FIELD_PENDING） |
| 节点与环境 | `ServiceNodes`、`TrainingEnvironments`、`ConversionEnvironment` | 原部署资源页 = 历史回退 | 尚未核实（轮换/安装受理未逐项重验） |
| 平台对接 / 迁移 | `PlatformIntegration`、`ExternalMigration`、`MigrationCenter` | 原平台对接工作台 = 历史回退 | 尚未核实 |
| 存储 | `StorageManagement` | 原存储配置页 = 历史回退 | 尚未核实（非空归档场景待验） |
| 畅联云数据 | `ChangLianData` | 「原数据查看」= 历史只读回退 | A |
| 视频切帧 | `VideoTasks` | 原切帧工作台 = 历史回退 | 尚未核实（暂停/停止后已生成帧与用途归集待验） |
| 场景验证 / 困难样本 | `ScenarioValidation`、训练报告的困难样本入口 | 历史评测回执 | 尚未核实 |

- **B/C 类待补**（正常业务仍需 Legacy 的项）本清单尚未确认存在；在 24A–24F 逐批实测中如发现，按域补齐并在本表更新。
- 「尚未核实」不得作为通过；每项须在对应批次取得真实浏览器证据后改为 A 或 B/C。
- 本次不新增分母，不另建台账；本表即 Legacy 依赖的有效状态。

### 24G/24A/24C 本轮已交付（有效）

- 训练摘要以真实母模型名称领衔，原始资产引用降为可查看的独立技术行；Embedded 步骤标题不再与步骤条重复（`70811974`）。
- 任务详情底部技术链接与重复停止入口收进「更多任务操作」；准备子任务 ID 以数据行展示、支持查看（`70811974`）。
- 报告新增「最终 Epoch 记录」与 `best≠final` 明示、缺失态声明「缺失不等于 0」；新增 `final_metrics`、`metric_source`、`final_epoch`（`cc96e600`）。
- 遥测按最新 attempt 隔离、重复 epoch 去重保留最后记录、分页边界显式（`cc96e600` 单测 15 项）。
- 负样本证明对冻结 Test 做服务端真实校验（project/算法/基座/角色/五个 revision/成员），并绑定展开成员（`e426dcc8`）。

### 24G 本轮 UI 实件（有效）

- 训练任务「训练曲线」按真实阶段给出不同空态：排队/等待资源/训练中未出首个 epoch/失败/取消/无记录，不再所有状态共用同一空图表（`d6aea25a`）。
- 任务详情显示真实「执行尝试」与「重试自」，用于区分当前与历史 attempt（`e8606386`）。
- 训练摘要以真实母模型名领衔，`asset:` 原始引用降为独立技术行且 `title` 可查看；Embedded 步骤标题不再与步骤条重复（`70811974`）。
- 任务详情底部技术链接与重复停止入口收进「更多任务操作」；准备子任务 ID 改为数据行（`70811974`）。
- 报告新增「最终 Epoch 记录」「最佳≠最终」明示与缺失态声明；「样本诊断」显示已记录评测计数（0 保持 0）（`cc96e600`、`4f7b0f78`）。
- 遥测库不可读时保持明确缺失态，报告其他可信数据仍可读（`8ebd4566`）。
- 终态任务的 `final_epoch` 按既有 `reports.py` 口径回退到最后记录的 epoch（`5d586643`），非终态保持 None；`best_epoch` 在 handler 未复制 `training_metrics` 时从同一条遥测补齐（`716847a2`），绝不由行序推断。
- 报告页 UI 断言：最终 Epoch 记录/最佳≠最终明示/样本诊断计数（`ad322e2f`）。
- 真实 CI 证实缺口（`c8293090` Run 49138177447 分片 2，151 passed / 1 failed）：链级断言 `metric_source` 实测为 `missing`，即 handler 未复制 `training_metrics` 时报告丢失 best 记录 —— 与 `716847a2` 的修复方向完全一致；同一轮 `frontend` Job SUCCESS。

### 24B 本轮判定

**G04.2 关闭（软件可验证部分全部满足；Agent 安装属 G24.1 现场边界）**

- 原需求：合法专属 PT 可作首训基座；其他项目、其他算法及同权重复用必须拒绝；不能只依赖前端隐藏。
- 正式 Owner：`app._ready_ultralytics_mother_model`、`platform_core.mother_model_assets`（asset/scope/eligibility）、`training_options` 投影。
- 实际证据：
  - `tests/api/test_mother_model_preinstall.py` **72 passed**：公共母模型对两个外部算法均可准入；专属 PT 未校验 → `TRAINING_MOTHER_MODEL_NOT_VERIFIED`；校验后**本算法**准入、**其他算法** → `TRAINING_ALGORITHM_PT_SCOPE_REQUIRED`；跨项目切换后 `algorithm_base_models` 消失；专属 PT 从不出现在公共首训选项；同一 SHA 再次上传 → 409（不因 SHA 相同获得跨项目公共资格）。
  - 真实 Linux 沙箱登记：`44037dae` Run 49125802458 分片 2 的 `Install the production checkpoint probe sandbox` + 链路断言 `validation_status=VERIFIED`、`trainable`、`public_mother_eligible`。
- 未覆盖（另一编号）：同权重 Agent 现场安装 = G24.1 `FIELD_PENDING`。

**G15.1 保持 PARTIAL**

- 公共链首训（公共母模型 → PREPARE → 训练）已 `CI_PASS`（同上 Run）。
- 专属 PT 首训的服务端准入口径已由上述 API 证据覆盖。
- 仍缺：同一算法已有正式版本时「续用已有版本」的真实创建 + PREPARE 读回（版本 ID、权重 SHA、类别顺序、TransferPlan、初始化回执）的浏览器/HTTP 证据；`tests/unit/test_training_create_payload.py` 仅覆盖冻结 payload 的 `effective_base_version_id`，不足以证明整链。按原标准不关闭。

### 24C 本轮判定

**G06.1 关闭（原注明的两项缺口 + 宿主维度均已取证）**

- 服务端合同证据：`tests/api/test_w10_negative_closed_loop.py::test_cross_page_freeze_and_exclusion_produce_the_exact_member_set` —— 120 名真实隔离成员冻结后按 50/50/20 **三次分页**取回，成员集合与顺序精确、无重复无缺失；跨页排除 8 名（含首页与末页成员）后派生引用 `count=112`，`read_selection` 读回与期望完全一致；正式 revision 失配时派生被 409 拒绝且要求重新选择。
- 「大集合引用消费」：服务端按冻结引用展开（`bd532829`），浏览器不再物化成员（`selectionMemberIds` 已移除），负样本证明与 Test 成员校验均走服务端（`e426dcc8`）；Linux CI 通过。
- 「PREPARE 需各自证据」：`44037dae` 绿色链的 PREPARE 实际消费 `train_selection_ref` 并冻结成员。
- 宿主维度（**修正此前判断**）：`frontend/tests/training-picker.spec.ts` 的 `/picker-fixture` 通过 `preview.mountTrainingPicker` 从 **`static/vue-catalog/catalog-preview.js`（Embedded 构建）** 挂载，并由 Legacy 页面壳的 `TrainingMaterialPickerRuntime.open('train')` 驱动 —— 即同一组 4 个场景（跨页草稿、受限引用、Legacy 池来源、联合丢响应恢复）同时覆盖 **Legacy + Embedded**；独立 Vue `/app/` 由 `native-training.spec.ts` 的选材弹窗用例覆盖。本地复跑 `training-picker` 关键场景 1 passed（6.3s），`frontend` Job 在 `d3966e5a`/`c8293090` 均 SUCCESS。
- 结论：原条件（跨页排除、冻结、读回、选择引用、双宿主）全部满足，关闭；历史 20k/30k 规模证据继续保留引用。

**G07.2 关闭（三项条件 + 双宿主证据齐备）**

- 分类并发：`tests/unit/test_negative_pool.py::test_concurrent_member_operations_cannot_share_one_revision`（同一 revision 的两个并发提交只产生一个回执）。
- 停用后多分类保留：`test_disabling_one_category_keeps_the_other_membership` —— 素材同属两类，停用其一时两条关联都保留、`joined_at` 不变、类目表以 `enabled=0` 保留该分类、重新启用后关联恢复且不新增记录。
- 跨算法拒绝：`tests/unit/test_negative_pool_algorithm_queries.py` + `test_w10_negative_closed_loop.py::test_algorithm_pool_scope_gates_negative_filters_and_selection_union`。
- 宿主证据：独立 Vue `/app/` 由 `frontend/tests/public-negative-pool.spec.ts` 覆盖（服务端真值分页与慢读不覆盖、分类读取失败不渲染成空池、300 虚拟化分类含停用项、未决管理写保留）；Legacy + Embedded 由 `frontend/tests/negative-pool.spec.ts` 通过 `vue_negative_pool=1` 的 catalog 构建覆盖（加入/移出、原回执恢复、真实图片加载、算法切换）。
- 本地复跑：上述两套件 **5 passed（14.9s）**；`test_negative_pool.py` **44 passed**；`Training Material Picker` Linux CI 已列入该套件。
- 结论：原条件全部满足，关闭。

**G07.1 关闭（原注明的两项 CI 缺口已补齐）**

- 公共池默认、显式算法池、跨来源去重：`tests/api/test_w10_negative_closed_loop.py` 的算法池 scope/union 用例（显式算法池只在目标算法可见、项目公共池默认范围、普通+两池联合去重）+ `tests/unit/test_negative_pool.py` 的 OR 分类/未分类/跨来源去重/冻结只收已确认负样本。
- 「正式 Linux 读回」：`Training Material Picker` Run 49139247280（SHA `dd88784a`，含本轮全部 24C 改动）**SUCCESS**，其 pytest 列表明确包含 `tests/unit/test_negative_pool.py`、`tests/api/test_training_material_picker_api.py`、`tests/unit/test_training_selection_reference.py`，并有「Frozen 20k/30k HTTP freeze-summary-create-Worker」专项。
- 「训练消费」：`44037dae` 绿色链中，公共池正式负样本经任务级回执进入 Train，PREPARE 冻结并实际消费。
- 结论：原关闭条件满足，关闭（历史 20k/30k 规模证据继续保留）。

**G16.1 关闭（历史 Train/别名拒绝、类别顺序与 TransferPlan 均有正式证据）**

- 历史 Train 与内容/SHA 别名永久拒绝进入 Test：`tests/api/test_negative_pool_source_contract.py::test_ordinary_test_entrance_refuses_foreign_pool_members_and_content_aliases`、`tests/unit/test_training_create_payload.py::test_a_content_alias_of_a_pool_member_is_refused_as_the_independent_test_set`、`tests/unit/test_training_material_usage.py` 历史索引、`tests/unit/test_training_history_gate.py`。
- 原 class ID 顺序：`tests/api/test_training_request.py::test_explicit_mother_mapping_freezes_mother_class_order_through_http_and_prepare` 经真实 HTTP + PREPARE 断言 `frozen.label_contract.model_class_order == ["water","fire","smoke"]`；另有 `test_training_label_mapping.py`/`test_ultralytics_transfer.py` 的类别搬移合同。
- TransferPlan 与精确划分读回：`44037dae` 绿色链的 `verified-training-input.json` 断言 `payload.label_contract.transfer_plan.source.sha256 == 母模型 SHA`，并精确读回 `train_image_ids`/`test_image_ids`/`train_only_image_ids`（负样本仅在 Train）。
- CI：`Training Input Integrity` 在 `44037dae`/`725e727c` SUCCESS；上述 pytest 均在对应 Linux Job 内执行。
- 结论：原条件满足，关闭。

**G19.1 关闭（固定 Test、真实模型输出、多页诊断、零与缺失均有正式证据）**

- 固定 Test：`44037dae` 绿色链断言 `evaluation.benchmark_scope.test_image_count=1`、`binding_level=bundle_verified`，且 `protocol.predict_imgsz=128`（正式下限）。
- 实际模型输出：同一链中 `task_worker.py --once` 真实推理并按隐藏 GT 评分，`evaluation.status=succeeded`、`image_count=1`；不是确定性替身。
- 多页诊断与冻结预览身份：Embedded `frontend/tests/report-detail.spec.ts` 断言 FP/FN 有界分页、下一页、冻结图片 URL 含 `expected_evaluation_id`/`expected_image_id`/`expected_sha256` 且 `naturalWidth=640`；独立 Vue 由 `native-training-report.spec.ts` 覆盖。
- 零与缺失：`tests/unit/test_training_evaluation.py` 的 0 保留与 `predict_imgsz` 边界、报告页「未提供」断言；`tests/api/test_training_ground_truth_gate.py` 的 `class_coverage.train_labels_without_test_positive` 明确「无 Test 正样本」语义。
- 分页与身份：报告 reader 的 `history_total/offset/limit/has_next` 与评测分页合同单测 + 上述浏览器断言。
- 结论：原条件满足，关闭。

**G13.1 仍 PARTIAL（本轮补齐真实缺陷：模板删除引用保护）**

- 实测缺陷：`DELETE /api/v35/prompt-templates/{id}` 原先**无条件删除**，即使活动 AI 标注任务在创建时已冻结该 `prompt_template_id`（`annotation_task_service.py` 把该字段写入任务载荷）。
- 修复：`AiConfigurationService.v35_delete_prompt_template` 现先查活动引用；`app._v35_active_prompt_template_references` 以只读方式按 `AI_ANNOTATION` 活动状态（QUEUED/RUNNING/AWAITING_CONFIRMATION/CANCEL_REQUESTED）分页扫描任务载荷中的冻结模板 ID；存在引用 → 409 `AI_PROMPT_TEMPLATE_REFERENCES_ACTIVE`，扫描超过 500 条活动任务 → 409 `AI_PROMPT_TEMPLATE_REFERENCES_UNVERIFIED`（fail-closed，不猜）。
- 回归：`tests/api/test_prompt_templates.py` 2 passed（有引用拒绝且模板仍在；无引用时原删除合同不变）。
- 仍缺：坐标诊断的浏览器实景（宽高/坐标空间/错误坐标拒绝，服务端已有 `test_annotation_coordinate_contract.py` 64 项）、模板版本冻结在旧任务中的 UI 读回、角色与直接 API 权限的三宿主取证。按原标准不关闭。

**G17.2 保持 PARTIAL（软件可验证面已覆盖，真实后端实景仍缺）**

- 已实现并取证：任务详情显示真实「执行尝试」「重试自」与「准备子任务 ID」（`e8606386`/`70811974`）；「训练曲线」按排队/等待资源/运行中未出首 epoch/失败/取消/无记录给出不同空态（`d6aea25a`）；日志读取为整段替换而非追加，且回调以 `param('task')` 与 `task.value.task_id` 双重校验，旧任务日志不会写入新任务；切换任务会 `stopPolling` 并 abort 旧轮询。
- 本地 Chrome：`frontend/tests/training-tasks-native.spec.ts` **15 passed**（含游标、详情身份、取消真值、恢复、暂停 CAS、迟到恢复、尝试与空态）。
- 仍缺：真实后端任务的 attempt/日志/实时偏移三宿主实景截图；执行安全核心相关改动仍为独立授权。### 2026-12-14 · 独立审计后的定点修复（best_epoch 真实来源）

**根因（独立复现，非采信）**
- `BaseTrainer`（Ultralytics 8.4.127）**没有** `best_epoch` 属性；`_do_train` 调 `self.stopper(epoch + 1, self.fitness)`，`EarlyStopping.__call__` 把该 **1-based** 值写入 `self.best_epoch`（初值 0），随后才触发 `on_fit_epoch_end`。
- 平台旧代码 `getattr(trainer, 'best_epoch', None)` 永远取不到值，+1 也从未执行 → 遥测 summary 无 `best_epoch` → 报告 `metric_source='missing'`，与 CI 实测一致。
- 同仓 `train_worker.py` 早已按 `stopper.best_epoch` 的 1-based 语义处理 patience，本次把 `training_metrics.py` 对齐到同一事实源。

**修复**
- 新增 `_trainer_best_epoch(trainer)`：优先 `trainer.stopper.best_epoch`（>0 才记录，0 视为未知）；保留显式 0-based `trainer.best_epoch` 的兼容分支。
- `on_epoch_end` 以该函数写入 `self.resolved['best_epoch']`，保留 attempt 绑定、epoch 去重与 summary 持久化。
- 报告读取层不放宽：`metric_source` 仍要求 report|history；`best_metrics`/`final_metrics` 只按记录的 best/final 行取值。

**测试（真实 Recorder，不预置伪造值）**
- 新增 `tests/unit/test_training_metrics_best_epoch.py`（5 项）：真实 `EarlyStopping` 的 1-based 记录、后一次改进记录更晚 epoch、`best_epoch=0` 保持未知、`val=False`（fitness None）不得伪造、attempt 与 epoch 行绑定。
- `tests/unit/test_training_reader_views.py` 新增「真实 EarlyStopping → Recorder SQLite → 正式报告」端到端用例（16 项合计）。

**证据先行（P0-C）**
- `mother-model-training-chain.spec.mjs` 改为：训练成功后先写 `verified-training-archive.json`、`verified-model-artifacts.json`（含 `fixture_kind`/`pretrained_fixture`）、`verified-test-evaluation.json`；随后才读正式报告，报告结果（成功或失败原因）单独写 `verified-report-reader.json`，报告失败不吞掉已完成的训练/模型/评测证据。
- CI Artifact 路径新增上述三份报告前证据与报告读取文件。

## VUE-MIGRATION-26 · 训练真值、checkpoint 绑定与 G13.1/G18.1 收口

### 开工保护（原目录，未重新 clone）

- 分支 `feature/external-algorithm-publishing`，本地 HEAD `e84b7861`（ahead 1），远端 `df147845`，工作区干净。
- 四份受保护未跟踪文档 SHA256 与 AGENTS.md 完全一致；`VERSION.txt` 保持 `42.24.592`；未执行 reset/clean/stash/rebase/merge。
- `e84b7861` 的 Prompt 模板锁整改完整保留并在本轮继续加固。

### P0-A · AI 追加训练轮次真值（已关闭）

- 根因一：`publish_ai_continuation_epoch_progress` 在调用 Recorder 时使用未定义的 `base`（NameError）。
- 根因二：`_trainer_total_epochs` 忽略 `epoch_offset`，把「本阶段计划」当成累计目标，导致第一轮报 `11/11` 而不是 `11/12`，总轮次随当前 epoch 变化。
- 修复：初始化 `base/extra`；累计目标 = `offset + 本阶段计划`；`phase_total = total - base`；测试替身改为真实 Recorder 合同（`epoch_offset`/`phase`/`final_eval_active`），保留原断言；新增真实 Recorder 用例验证 10+2 轮的 `11/12`、早停只记录实际完成轮次、`final_eval` 不写入 epoch 行。
- 证据：本地 11 passed；`9d216149` 的 **v42.25 Release Regression Run `49201379647` SUCCESS**（原两个失败用例通过）。

### P0-B · best.pt 与正式报告严格绑定

- Recorder 记录每次真实 `save_model` 后的 checkpoint 身份：累计/阶段轮次、保存时模型自身 `fitness`（优先 `trainer.fitness`）、路径、size、mtime_ns、attempt；弱阶段被拒绝时仍保留该阶段自己的保存证据。
- 未知 fitness 不能覆盖已证明的更强历史最佳；内存 `best_checkpoint_epoch/phase` 与 SQLite 严格一致（不再无条件写内存）。
- 每阶段 `final_validations` 独立保存并绑定被验证的权重文件；`final_validation` 仅作兼容的最近值。
- `train_worker` 归档时用 `checkpoint_binding` 把最终 `best.pt` 绑定到真实保存事件，写入 `training_report.model_archive`（含 selection_rule、archived_phase、best/last、history_best、phase_checkpoints、final_validations）。
- 只有主归档文件确实是 best 时才写 `training_report.best_metrics`（对归档文件真实 `val` 的结果），并写 `metrics_basis`；仅有 last 时不得冒充 best。
- **final_eval 重写发现的真实语义冲突**：Ultralytics 8.4.127 `final_eval` 在验证前先对 `best.pt` 执行 `strip_optimizer`，归档字节不再是保存瞬间的同一版本，旧的 size/mtime 身份会失配。现由 `record_final_validation` 记录来源保存轮的 epoch/fitness 与 `rewritten_by_final_eval` 标记，`checkpoint_binding` 将该副本绑定回真实保存轮次（`identity=final_validation_model`、`evidence=final_validation`），而不是宣布未绑定或猜测轮次；报告显式展示该重写事实。新增 unit 用例与真实 CPU 合同断言覆盖该路径。
- **真实浏览器链捕获的第二个生产缺陷**：Recorder 后台采样线程（以及 `close()` 的最后一次采样）用 `dict(self.resolved, latest=...)` 整体替换 summary，抹掉 `final_validation`、`checkpoint_history`、`final_validations`、`best_checkpoint_*`。`mother-model-training-chain` 在 `73ba09e1` 实测报 `final validation evidence missing`。修复为读入既有 summary 后合并采样遥测，证据在每次采样和关闭后仍保留；新增 unit 用例在记录证据后直接调用 `sample()` 断言全部事实存活。此前 Remote Training Runtime 的真实 CPU 用例未启动采样线程，因此未暴露该缺陷。
- **同一浏览器链的第三个缺陷（回调未派发）**：修复采样覆盖后，托管运行仍报 `final validation evidence missing`，但诊断显示 `recorder_capabilities` 两项均为 True、`checkpoint_history`/`best_epoch`/`best_checkpoint_epoch` 均存在且没有多余 epoch 行——说明 `final_eval` 的 `on_fit_epoch_end` 回调在该 trainer 上并未被派发。现由 `_guard_final_eval` 在真实 `final_eval` 返回后直接记录验证证据（仅当 `best.pt` 存在，与 Ultralytics 行为一致），不再依赖回调派发；项目回调在 guarded 重入时只抑制 epoch 发布。新增“无任何 on_fit_epoch_end 回调”的 unit 用例证明证据仍写入，续训阶段同样覆盖。
- 报告读取层新增 `model_binding`：`basis=archived_checkpoint` 时以归档保存轮次为准；归档无法绑定时 `best_checkpoint_epoch=null` 并给出警告，不回退 EarlyStopping 轮次；历史任务保留 `legacy_summary` 兼容语义。
- 新增 `tests/unit/test_training_checkpoint_provenance.py`（15 项）：并列 fitness、弱/强阶段、零 fitness、未知 fitness、保存失败、未重写、文件被改写、每阶段 final validation、早停计划/实际、attempt 隔离、同 attempt 重启、reader 绑定与未绑定。以上均通过。
- 真实 CPU 训练取证已加入 `tests/integration/test_training_metrics_best_epoch_contract.py`（CI）：真实 `YOLO` 训练后断言归档 `best.pt` 绑定 `recorded_save`、epoch=1、`last.pt` 不得声称保存轮次、`final_validations` 的 size/mtime 与归档文件一致、`recorder_capabilities` 两项包装均为 True。本地未执行该真实训练（遵守本机硬件保护），由 Remote Training Runtime 执行。
- 浏览器证据新增：`verified-model-artifacts.json` 写入 `model_archive`/`metrics_basis`/`recorder_capabilities`；`verified-report-reader.json` 写入 `model_binding`。

### P0-C · attempt 隔离与 final_eval

- 同一 SQLite 由 attempt=1、attempt=2 复用时，新 attempt 启动即把旧 attempt 的 `best_*/best_checkpoint_*/final_validation(s)/checkpoint_history` 移入 `previous_attempts`（有界 10）并清空；旧 epoch 行保留且 `read_metrics` 仍按最新 attempt 过滤。
- attempt=2 无最佳时保持未知，不继承 attempt=1 的 `best_epoch/fitness`；同一 attempt 的 Worker 重启保留身份。
- `bind_trainer` 持久化 `recorder_capabilities`，证明 `final_eval` 包装与 `save_model` 包装真实安装；未安装时报告不会声称 final validation/checkpoint 证据。
- `final_eval` 仍只记录验证证据，不增加训练轮次、不触发 AI 补样/门禁/进度。

### P0-E · G13.1（关闭候选）

- 实测缺陷：活动任务输入读取失败时，旧扫描把它当作「无引用」继续删除（fail-open）。现改为 `AI_PROMPT_TEMPLATE_REFERENCES_UNVERIFIED` 409；缺少引用核验能力同样 fail-closed。
- 锁超时改为 `AI_PROMPT_TEMPLATE_LIBRARY_BUSY` 409，`with` 保证释放；锁内复查引用。
- 冻结模板快照自包含：模板后续更新或删除不改变已提交任务的有效提示词与 `version_id`；无快照的任务遇到已删除模板返回 `AI_PROMPT_NOT_FOUND`，不得静默改用其它提示词。
- 坐标诊断新增真实服务合同用例（`test_ai_coordinate_validation.py` 4 项）：样本返回 `unverified` 回执（sample SHA/revision/过期/框数），人工确认必须同时匹配 receipt/revision/sample SHA，过期与空框拒绝，回执消费后不可重放，legacy 坐标合同在推理前拒绝。
- 权限：断言 `/api/v35/prompt-templates*` 与 `verify/confirm-coordinates` 均要求会话（非 public/machine）。
- 新增测试已纳入既有 `AI Annotation Recovery` Workflow（未创建新 Workflow）；推送 `dd7250d5` 后取精确 SHA 结果。

### P0-D · G18.1（关闭候选，待浏览器 Artifact）

- 正式报告新增「归档模型绑定证据」面板：指标来源、归档身份/阶段/文件/大小、真实保存轮次与阶段、保存 Fitness、最近权重；历史最高指标单独折叠并明确「不等同于归档模型指标」；各阶段真实保存记录可展开。
- 最佳指标标题在绑定成功时改为「归档 best.pt 指标（归档 Epoch N）」，未绑定时明确未知。
- 报告记录区显示当前执行尝试；Val/Test、best/final、0 与缺失、请求/实际参数、版本血缘、样本诊断保持原所有者。
- `mother-model-training-chain.spec.mjs` 在真实 CPU 训练与 API 报告读取后追加产品流程：任务列表 → 任务详情（保持「数据与配置」Tab）→ 独立报告弹窗 → 断言 Val/Test、归档绑定、归档 best 指标 → 截图 `training-report-nonempty-1280x720.png` → 关闭报告 → 恢复原详情 Tab → 截图 `training-detail-restored-1280x720.png`。
- 当前 FRS Run `49201595094` 仍 queued；截图尚未人工查看，视觉状态保持 `VISUAL_NOT_VERIFIED`。

### 本地验证（真实执行）

- `pytest -q tests/unit/test_training_ai_continuation_progress.py tests/unit/test_training_metrics_phase_contract.py tests/unit/test_training_reader_views.py`：41 passed。
- `pytest -q tests/unit/test_training_checkpoint_provenance.py`：15 passed（首轮 13 passed/2 断言修正后全绿）。
- `tests/api/test_prompt_templates.py + tests/unit/test_annotation_runtime.py`：21 passed。
- `tests/unit/test_ai_coordinate_validation.py`：4 passed。
- `tests/unit/test_changlian_login_auth.py + prompt/annotation/coordinate`：46 passed。
- `npm run build --prefix frontend`：类型检查 + 独立/Embedded 双构建通过，校验 126 项本地资源。
- 全量训练 unit 扫查（非全仓）：786 passed / 22 failed / 5 skipped；22 项失败均为既有 Windows 环境问题（`test_training_bundle_cache.py` 21 项长路径 WinError 206、`test_training_material_picker_history_sql.py` 1 项 `file:///` SQLite URI），与本轮改动无关；`test_training_startup_performance_contract.py` 另有 1 项既有 Windows worker 上限失败。以上不冒充通过。

### 精确 SHA CI（最终）

- `bfa4f735`：Algorithm SQL Store Run `49200543910` SUCCESS；v42.25 Release Regression Run `49200544149` SUCCESS。
- `9d216149`：v42.25 Release Regression Run `49201379647` SUCCESS（原两个失败用例 + 包装能力断言）。
- `2aca79e8`：v42.25 Release Regression Run `49204044965` SUCCESS。
- `73ba09e1`：Release Regression `49205703015`、Remote Training Runtime `49205703123`（真实 CPU + final_eval 重写绑定）、Algorithm SQL Store `49205703003`、Training Final Validation Hardening `49205703110`、AI Annotation Recovery `49205709663`（模板引用/坐标/冻结版本）、Local and ChangLian Login Auth `49205709712` 全部 **SUCCESS**。
- `64de065a2`：FRS `frontend` Job SUCCESS（新增 `ai-prompt-library.spec.ts`：模板版本/version_id/更新时间读回 + 活动引用拒绝删除可见）；同 Run 的 browser-navigation(2) 因当时的采样覆盖缺陷失败，已由后续修复取代。
- `756a0ccdd`（中央归档绑定）：Release Regression `49218518072`、Remote Training Runtime `49218517867`/`49218528492`、Algorithm SQL Store、Training Final Validation Hardening 全部 **SUCCESS**。
- `e9bc9c0c0`（仅关闭按钮选择器）：FRS Run `49223388143` 六个 Job 全 **SUCCESS**（shard 2 真实 CPU 训练 + 归档/报告/UI 闭环）。
- `e113c0112`（G17.2 日志/attempt + G02.1 真实质量中心）：该 SHA **23 个 Workflow 全部 SUCCESS（0 失败）**；FRS Run `49242570083` 六个 Job 全 SUCCESS，shard 2 真实训练链同时通过日志/attempt 与质量中心分母/下钻断言；Artifact `16729989532`。
- `213a75b40`（中央归档绑定远端保护）：该 SHA **28 个 Workflow 全部 SUCCESS（0 失败）**；Release Regression、Remote Training Runtime `49248601711`、Training Final Validation Hardening、FRS `49248591492` 六 Job 全 SUCCESS。
- G18.1 Artifact `16722064564` / `16729989532`：截图与五份 verified JSON 已下载核验；截图内容待人工/GPT 目视，视觉状态 `VISUAL_NOT_VERIFIED`。

### 最终判定

- **G13.1 关闭（13/42）**：模板引用读取失败 fail-closed（`AI_PROMPT_TEMPLATE_REFERENCES_UNVERIFIED`）；锁超时 `AI_PROMPT_TEMPLATE_LIBRARY_BUSY` 409 且必释放；冻结模板快照自包含、版本不变；无快照任务遇已删除模板拒绝；坐标样本回执/确认/过期/空框/重放/legacy 合同用例；AI 配置治理路由会话权限；模板版本/version_id/更新时间读回 UI 用例。证据：`49205709663`、`49205709712`、`64de065a2` FRS frontend、`e9bc9c0c0` FRS。真实外部推理现场仍属 FIELD 证据，不影响本项软件/浏览器关闭条件。
- **G02.1 关闭（14/42）**：真实隔离后端 Chrome（`tests/browser/overview-tabs.spec.mjs`，FRS `49242570083` shard 2）验证总览与质量中心同一项目分母：3 素材/1 已标注 → 覆盖率 100%→50%→33.3% 重试保留旧值、跨项目素材不计入；质量中心覆盖率 `aria-valuenow=33`、素材与标注页切换「全部」后只列出本项目真实文件、素材详情下钻保留真实 material identity、另一项目文件不出现。原 G02.1 关条件（指标分母、明细钻取）满足；失败恢复/权限属 G02.2，仍 PARTIAL。
- **G17.2 证据增强（仍 PARTIAL）**：真实训练链 `mother-model-training-chain` 在任务详情「日志与诊断」读取真实 `train.log`（含 Ultralytics 输出），`执行尝试=1`、`重试自=未提供`；切换/迟到读取身份保护沿用既有本地 Chrome 证据。仍缺 Legacy/Embedded 宿主真实 attempt/日志实景，故不关闭。
- **G18.1 关闭候选**：真实 CPU 训练 → 归档绑定 → 正式报告 → 浏览器列表/详情/报告/关闭恢复 全链在 `e9bc9c0c0` 与 `e113c0112` FRS SUCCESS；证据 Artifact `16722064564`/`16729989532`。报告读取为 `metric_source=report`、`best_metrics`/`final_metrics` 真实 0 值、`model_binding.identity=post_save_rewrite`、`checkpoint_epoch=1`、归档 SHA/size 一致、`history_source=telemetry`、Test 评测 `succeeded/image_count=1` 且 `predict_imgsz=128`。**唯一未完成**：截图的人工目视（本会话模型无图像输入）；在 GPT/人工凭 Artifact 审计前不写成已关闭。
- 三个真实缺陷均由托管真实链暴露并已修复：采样线程覆盖 summary；final_eval 回调未派发（改为守卫直接记录）；硬化运行在 `strip_optimizer` 后终止 worker（归档绑定移至任务 finalization，覆盖两条路径）。
- 远端结果保护：远端 run dir 不在控制端本地时，finalization 保留 worker 已记录的 `model_archive`/`best_metrics`，不再以未绑定结果覆盖；普通/硬化本地路径仍由 finalization 计算并校验。

### 后悔药与边界

- 未修改 VERSION、未关闭/合并 PR #18、未强推、未部署、未触碰生产数据/模型/硬件、未修改执行安全核心。
- 未下载预训练权重、未传递生产 best.pt、未读取生产服务器模型；G04.1 仍 `REAL_PRETRAINED_FIXTURE_PENDING`，FP16 一致性仍 BLOCKED。

## 2026-12-17 · GPT 视觉验收退回后的定点收口

- 基线：仍为 `feature/external-algorithm-publishing`、PR #18（Open Draft）、VERSION `42.24.592`；远端旧 HEAD `6d5c6c230759289bb6adc86c4ca6f5dd05877dea` 的旧 CI 结果不作为本轮证据。UI 实现提交 `5c28119f8803c391a4d6388f8ebbcc373fe60e8b`；截图/回归测试提交 `4345caa592021305e6c4d026a37abb5fb3fdb8ff` 与素材分页遮挡断言提交 `762bf4e4a800837d95eaf98981e08ac3296e7391`。
- 已落的 UI 收口：素材库重复标题/卡片元信息/底部 sticky dock；素材详情业务与折叠技术信息；素材上传 Uppy 就绪与“图片上传/ZIP 导入”页签；转换详情结果/质量验证/执行日志页签；训练报告对话框滚动/Tabs 完整可见与默认概况折叠；模型交付唯一 Footer、单一状态与“回退本地版本”；外部发布算法库弹窗入口与本地/远端/差异/下一步摘要；AI 任务目录嵌入页头；AI 创建紧凑步骤与右侧参考/试跑；AI 审核左队列/中画布/右检查栏；AI 自动清洗原生控件统一；存储重扫四区域及安全默认；共享按钮状态矩阵与 PageHeader 可选返回。
- 语义与合同：未新增真实远端交付版本回退；原后端合同当前未开放 CHANG_LIAN 远端版本删除/回退，已登记为不支持；现有“回退本地版本”仅回退本平台当前版本指针。外部发布记录恢复/核对仍使用原发布身份与只读核对，不等同版本回退。素材冻结/排除、GT/Test 隔离、转换质量事实、训练报告分栏、存储重扫危险选项默认关闭与确认门禁均保留。
- 本地验证：`npm run build --prefix frontend` 通过；定向前端与根浏览器测试覆盖上述改动、真实 Chrome 125%/150% ZIP 映射分页器、真实 Uppy ZIP 导入、AI 审核/创建、转换/模型交付/外部发布、存储重扫、共享控件和源码合同；重型训练链、1500+ 任务墙、65 张上传等未在本机重复，交 GitHub-hosted CI。
- 证据：旧 98 张截图保留，本轮在 `docs/architecture/ui-evidence/vue-final/` 追加 27 张新图并更新 `manifest.md`；包含等待真实图片/预览加载后的素材截图与真实 Chrome 125%/150% ZIP 映射分页器截图。本会话无图像输入能力，`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`；`SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / CI_PENDING`；真实现场与硬件仍 `FIELD_ACCEPTANCE=BLOCKED / 独立授权`。未改 VERSION、未合并/关闭 PR、未部署、未执行真实训练、真实转换、真实外部发布或生产数据操作。
