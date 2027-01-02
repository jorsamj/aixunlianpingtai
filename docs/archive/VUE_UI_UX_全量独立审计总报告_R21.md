# 畅联云算法训练平台｜Vue UI / UX 全量独立审计总报告 R16

**2026-12-10（UTC+8）｜固定 SHA `beb727f4a404fcd44978af5b064f89c2e83f9fdc`｜本轮审计结论：CI 全绿；全量产品及 UI/UX 验收仍未通过**

## R16.0 证据边界和当前有效台账规则

通过已连接的 GitHub 直接读取 PR #18、提交差异、精确 SHA workflow runs、5 个重点 run 的 Job/step 状态和指定源码文件。以 R15 文件的实际字节为底稿，保留全部原文，不把旧缺陷直接当成当前缺陷。相对 `fae5f944eb81ef9c831e8d64f83685cd084203e9` 新增23提交、27变更文件，独立 Vue 生产源码 `frontend/src/` 无变更；仅 frontend/tests/native-training.spec.ts 有变化。源代码统一链接前缀 https://github.com/jorsamj/aixunlianpingtai/blob/beb727f4a404fcd44978af5b064f89c2e83f9fdc/ 。

分类：P=已见修复/实现证据，D=确定源码差异或逻辑缺陷，R=需运行确认的风险，B=明确关闭或延期的功能，U=未取得证据，V=设计/产品建议。优先级是建议而非生产事故等级；只有经过真实 CI/最小反例/运行观察的事实可以标为相应证据，不做完成百分比。全站历史台账以本轮明确更新为准，其余条目仍须按最新 SHA 逐项复验。未修改仓库，未访问生产数据库、A800、外部新畅联、OSS，未执行真实 GPU、全仓构建或双端浏览器像素对照。通过源代码及 CI 证明的内容不等于现场验证。

## R16.1 最新 CI 与远程归档收口

Push 返回1次 SUCCESS；PR 返回22次 SUCCESS，合计23次、0 failure、0 in progress；非独立测试数量。重点 workflow：

| Run | 结果与已核验子证据 |
|---|---|
| 48513415002 Frontend Runtime Stabilization | 6 Jobs SUCCESS（prepare 149037201380、frontend 149037409028、3个 browser-navigation 149037409193/220/238、P1Z 149043959475）；Focused Vue preview Chrome interactions 与 3 个 Real Chrome runtime regressions step 均成功 |
| 48513424905 Remote Training Runtime | 4 Jobs SUCCESS：ultralytics-loader-contract 149037235449，api 149037235946，Windows 149037236022，Ubuntu 149037236036；两平台 Agent portable training subprocess lifecycle 均成功 |
| 48513424732 Node Agent Executor | 3 Jobs SUCCESS：Windows 149037235034、Ubuntu 149037235429、api 149037235633；Ubuntu 真 OS SIGKILL 恢复、POSIX 隔离和 nonroot systemd HTTP E2E steps 成功；Windows 的 Linux 专用步骤按条件跳过 |
| 48513424722 Training Input Integrity | Ubuntu 149037234939、Windows 149037235286 JPEG cache integrity 成功 |
| 48513424899 Remote Conversion Runtime | 5 Jobs SUCCESS；控制面、imported PT ONNX、Ubuntu/Windows Agent、real-chrome 均成功 |
| 48513424723 Online Feedback Runtime | workflow SUCCESS；未重新读取其全部 Job 日志 |

其余 PR workflow 均 SUCCESS：Video Frame Recovery 48513424785；GPU Runtime Truth 48513424670；Central Node Assignment 48513424603；Task Runtime Truth 48513424569；Resource Discovery SQLite Stability 48513424613；External Algorithm Platform 48513424661；Local and ChangLian Login Auth 48513424686；Agent Two Node Loopback HTTP Integration 48513424654；Algorithm PostgreSQL Runtime 48513424734；Label Normalization Contract 48513424656；Remote Cleaning Runtime 48513424718；AI Annotation Recovery 48513424696；Portable Deployment 48513424563；Remote RKNN Board Runtime Protocol 48513424597；Storage Cache Governance 48513424589；External Algorithm Publish 48513424692；Remote Material Import 48513424733。Run 链接格式 https://github.com/jorsamj/aixunlianpingtai/actions/runs/{id} 。本次查询没有名为 Algorithm SQL Store 的运行，不声称该特定 workflow 已独立通过。

R16-C01 P：`platform_core/node_agent_training_runtime.py:1967` 新增 `job_dir = Path(job_file).parent`，2228 读取初始化回执并关联 lease.generation；R15 NameError 根因已有修复，且前述 Linux/Windows workflow 成功。R15 三项红灯移出当前 CI 阻断表。R16-C02 P：`training_transfer_plan.py:583–665` 初始化回执验 digest/task/generation/plan；`remote_execution_transport.py:89–123` 验证入口及 `task_runtime/query_api.py:101–173` 查询验证；仍须实际不同模型/PT/A800 节点验证，不能把计划或 self-asserted status 当执行结果。R16-C03 U：未逐个读取全部成功 Job 日志与测试数；绿色 workflow 可包含条件性 skip，禁止用绿色宣称所有功能可用。

## R16.2 R15 母模型评测整改复核（E01–E24 交叉索引）

| R15 ID | R16 当前判定和证据 |
|---|---|
| E01 | P 独立素材及冻结计划保留；新样本服务端重读、任务尝试与结果摘要。|
| E02 | D 独立 Vue 原生母模型评测未承接；R15 已查无等价原生工作台，本轮27文件没有 Vue 生产源码变更。|
| E03 | P `mother_model_evaluation_results.py:~193–208` page_items 全局 offset 切片；125张/60每页最小表达式反例得到60/60/5，R15错误已修。|
| E04 | P Legacy JS:488–534 已支持服务端 total/offset/has_next/has_previous，上一下一跨页；快速点击/轮询竞争另列。|
| E05 | P 原 CSV 空 tuple.get 崩溃已修；新空框 CSV 少一列见 R16-E01。|
| E06 | P 原 complete_range 恒真已移除；API:~745–815 输出真实覆盖；正式报告创建关闭，不算交付。|
| E07 | P 结果读取 `read_run_result` 验证终态、ref、digest、task、attempt、plan、分片、成员数、成败计数；历史结果另标 legacy。|
| E08 | P Worker:190–212、235–285 读取同一 buffer 后校验 size/SHA 并推理私有临时副本；原推理证据错误窗口收敛；图片展示端未绑定冻结 digest 另列。|
| E09 | P API:480–500 服务端 resolve_sample 按项目/dataset/sample重新读真实文件；不接受任意客户端 storage_ref；仍需真实存储和成员登记边界验收。|
| E10 | P Worker:86–110 复制后再核对目标权重 size/SHA；R15 复制窗口有整改。|
| E11 | P Worker:337–340 全失败 FAILED、部分 PARTIAL_SUCCESS、全成功 SUCCEEDED。|
| E12 | P API:~229–259 CANCEL_REQUESTED/CANCELLING 显示 cancelling，单运行与整批取消分开；前端中文映射另列。|
| E13 | B API:616–625 人工复核写入无条件409，原成员/结果绑定问题以关闭防止，功能未完成。|
| E14 | B API:716–725 GT写入无条件409；store 308–399 有更完整验证但 HTTP 不可达，非完成。|
| E15 | B GT/复核写关闭；`_expected_revision` 仍允许缺失时使用当前 revision，不得直接解除关闭。|
| E16 | R 历史 review 统计仍按run聚合，需核对结果身份；只读历史不能伪装新正式复核。|
| E17 | P/R API:~320–570 先持久化 creating 批次、确定性 task id、reserve_batch、finish_creation，已有恢复结构；并发/取消/客户端持久化尚未穷举。|
| E18 | P/R JS:458–549 poll reset=false，通常保留 run/sample；切换与轮询共享 requestId 的竞态仍需验。|
| E19 | P/D JS:124–165 新增全局 confidence、iou 控件；仍只有一个全局 imgsz、未实现每模型多组合、历史分页及失败明细。|
| E20 | B/D 有 GT画框工具，但 API 保存拒绝，确认无目标仍可点击，非完成。|
| E21 | P JS:325–341 `visibleDetections` 用当前 run 阈值过滤；用户文案将 NMS IoU 错称仅查看参数，见新条目。|
| E22 | P/R 共同类别/完整类别与共同成功样本比较逻辑在报告创建实现中，但接口关闭；不得将不可达代码认作业务交付。|
| E23 | P 结果证据 Owner 新增独立 read_run_result，见 E07；旧结果不可作新正式证据。|
| E24 | U/P 测试文件大量新增，最新 workflow 绿；浏览器 test 用 route mock，两个真实CPU测试存在缺失PT时 skip；未读取其精确执行日志，不声称实测500张及多真实权重。|

## R16.3 明确延期的首发功能（四项）

| ID | API 源码 | 实际可用性 |
|---|---|---|
| R16-B01 | mother_model_evaluation_api.py:616–625 `MOTHER_EVAL_REVIEW_UNAVAILABLE` | 人工复核写入关闭；只读历史 |
| R16-B02 | 同:716–725 `MOTHER_EVAL_GT_WRITE_UNAVAILABLE` | 独立GT保存/确认空图关闭 |
| R16-B03 | 同:891–901 `MOTHER_EVAL_REPORT_CREATE_UNAVAILABLE` | 正式指标报告创建关闭；不等于所有历史指标读取关闭 |
| R16-B04 | 同:1120–1135 `MOTHER_EVAL_RETRY_UNAVAILABLE` | 失败/取消运行重试关闭 |

四处为正式 HTTP 无条件拒绝，而不是按钮美观问题。源文件后面有 unreachable 代码，不得按存在即完成。`tests/api/test_mother_model_evaluation_api.py` 中17处 `pytest.mark.skip` 明确标注 write closed 或 retry deferred（行138、170、239、333、541、768、866、947、1208、1240、1309、1403、1611、1838、1936、2017、2213）。2291、2317–2332 新测试明确验证关闭错误码；scheduler integration 153–155 同样检查拒绝。这里是源码 skip 声明数量，不是本轮实际 Job skip 统计。若用户正式批准首发只读/推理范围，可将这四项登记为批准延期；否则完整需求仍不满足。不允许为了齐功能直接删掉 raise 或恢复危险写入，先解决 CAS、正式成员/结果绑定、幂等和事务。

## R16.4 本轮新发现：母模型独立评测业务与 UI（E01–E23）

| ID | 证据 | 结论 / 建议 |
|---|---|---|
| R16-E01 | mother_model_evaluation_api.py:645–701 | D，P1：CSV header 17列；零框分支 `base + ["", "", "", "", "", ""]` 只补6列，而 box字段为7列。实际隔离计算 header=17、空框=16、非空=17。补齐，所有成功空图/失败行 roundtrip。原崩溃不再成立。|
| R16-E02 | store.py:405–478、API:480–500 | D，P1：上传 register_sample 保留用户 filename；resolve_sample 返回 `str(path.name)`（内部 sample_id+扩展名）；批次冻结采用 truth，原始文件名丢失。查看误报图、CSV 与原始监控图片无法按原名核对。服务端独立可信上传登记保留 original_filename；内部文件名/显示名分离。|
| R16-E03 | API:308–319、JS:227–229 | R，P0候选：图片查看直接 FileResponse 当前路径，不重新证明该图片与冻结推理时同一摘要。即使 Worker 已正确推理 A，后续同路径替换 B，浏览器可能在 B 上画 A 框。接口以 batch/run/sample 引用校验冻结 identity 或返回已冻结副本；最小置换故障注入。|
| R16-E04 | JS:254–270、976–990；API:716–725 | D，P1：GT 保存禁用，但绘制、类别、撤销及“确认无目标”仍开放；确认无目标 POST 必定被关闭接口拒绝。首次部署应整个编辑区变只读，明确原因；恢复正式合同后整体启用。|
| R16-E05 | JS:173–214 | D/V，P1：对比全部运行、比较范围仍可编辑，而报告创建禁用；没有可形成报告的业务结果。区分只读查看和可写新报告，不能展示误导性的操作。|
| R16-E06 | JS:92–97；API:~229–259 | D，P2：后端新增 cancelling/partial_success，statusText 未对应，可能出现裸英文。明确“取消中”“部分成功”“失败但有结果”等，不与批次 partial 混淆。|
| R16-E07 | JS:104–122、453–456；store.py:116–136 | D，P1：历史只取 limit=30，未消费 next_cursor/total，无翻页或搜索，30批后的历史不可从现有入口访问。|
| R16-E08 | store.py:116–136；API:573–580 | R，P1：状态筛选基于存储 status 而实际状态由 reconcile 后得到；创建已accepted但底层 status 可仍 pending。检查查询 succeeded/failed 是否遗漏真实已终态批次；以正式 Task 投影分页。|
| R16-E09 | JS:726–802、848–895 | R，P1：同操作上传回执/请求保留在模块内存，不持久化；页面刷新或进程重启丢失 operation.key/request；超时可能重复提交或重上传。应先登记操作身份并有 GET 核验/恢复，避免不确定时新建。|
| R16-E10 | JS:726–802 | D/R，P1：旧 operation.request 一旦生成重试按原请求发；但界面可改模型/文件/参数，缺少冻结摘要、显式放弃/核验旧操作路径。确认表单、重试旧批次和新建批次应区分，避免视觉新选择实际发旧请求。|
| R16-E11 | JS:736–777；API upload:271–307 | R，P1：上传成功但响应丢失时 uploads 仍空，下次重上传，上传本身没有本轮证明的逐文件稳定幂等回执。需测试丢响应及孤立素材清理，不宣称重复批次已复现。|
| R16-E12 | JS:872–885、448–456、63–68 | R，P0候选：跨项目重开时清 batch/reports/operation，但 files、selected、models、batches、categories 未一起重置；loadModels/loadHistory 无各自 project epoch 检查；无项目时 projectId 仍可回落旧 state。项目A选择、切B、旧慢响应/失败、创建前复验文件与模型归属，禁跨项目提交。|
| R16-E13 | JS:458–549、896–975 | R，P1：轮询、翻页、run切换共享 requestId；await 后 onClick/stepSample 仍继续读写全局数组；快速切换、关闭/重开、回历史过程中迟到响应可能修改新上下文。需 epoch 与取消请求、不可变当前身份。|
| R16-E14 | JS:726–802、848–858 | R，P1：关闭只递增 requestId，不取消 upload/create；create 后可 loadHistory/openBatch，关闭重开或用户更换项目时旧操作可能污染状态。需关闭后的后台提交回执仍在可核验位置，旧界面不得重开或覆盖当前。|
| R16-E15 | JS:124–165、771–778；evaluation.py:175–215 | D/V，P1：后端支持 model+imgsz 组合，前端全局尺寸且每个 asset 仅一个run，不支持同一模型多尺寸比较。需组合编辑器、限制8组、500张前置计数。|
| R16-E16 | JS:147–156；Worker `_predictor_for`:~115–155 | D，P1：NMS IoU 是实际推理抑制参数，会改变保留框；UI 将其和置信度一起称为仅查看，混淆冻结NMS、低conf推理、显示阈值。参数应明确分组；改变 NMS 应新建运行。|
| R16-E17 | JS:215–245、325–341 | D/V，P1：有原始预测但全部低于查看阈值时使用“没有检测到目标”字样；应显示“当前阈值下无可见框；另有N个低分预测”，不当作无目标真值。|
| R16-E18 | JS:173–214、API:~170–225 | R，P1：后端 summary.evidence.valid/published/legacy/code 不充分显示在当前运行摘要；无效证据被归零后易被当作真实0框/0成功。明确证据无效、待发布、历史未核验及真正零检测。|
| R16-E19 | JS:254–255；API reconcile:~229–259 | D/R，P1：复核说明读取 run.result_digest；创建时该字段为空，reconcile 新摘要在 run.summary.evidence.result_digest。需从权威字段显示，不能已正式结果仍称未固化。|
| R16-E20 | API:480–570；store.py:138–203 | R，P1：批次 reserve 先于任务，已有确定性ID；finish_creation 多请求并发、cancel 与未完成 creating 批次交错、已 accepted replay 是否重复修订仍需故障注入；不再重复宣称原来的先任务后批次错误。|
| R16-E21 | JS:757–802 | D/V，P1：rejected 只计数，成功创建后 error 可能被其他操作覆盖；未逐文件展示名称/原因、接受范围及确认。需导入结果预览并明确用户是否继续使用部分上传。|
| R16-E22 | API result read & report:~745–1025；官方Ultralytics文档 | U/V：正式报告仍关闭；恢复时应固定完整/共同类别、共同成功样本、GT版本、max_det/NMS/低conf/IoU、评测协议和模型 SHA。用同样预测验证 AP 与版本实际实现，不拿不同样本覆盖率的mAP直接排名。|
| R16-E23 | JS:896–975、单图 workbench 215–299 | V：当前为 run Tab 同图切换，不是并排双视图；建议真实同步缩放、固定同一张图、同一阈值、左右独立模型尺寸；加载/无匹配必须显式，不能把不同图片并排。|

隔离反例执行：Python `items=list(range(1,126)); [len(items[(p-1)*60:p*60]) for p in (1,2,3)]` -> `[60,60,5]`；`len(header)=17; len(base+['']*6)=16; len(base+[0,'fire',.7,1,2,3,4])=17`。仅验证源码等价表达式，非服务端端到端、非运行时完整 CSV。其他 R 类不冒称复现。

## R16.5 母模型资产、迁移计划与 Vue 当前有效缺陷

本轮27文件未改变这些 Vue/API 模块；复读 `ModelTransferPlan.vue`、`TrainingCreate.vue`、`training_transfer_api.py` 确认核心问题仍在。其余沿用 R15 M01–M15 的固定证据，待整体验收，不重复计新缺陷。

| ID | 当前证据/问题 | 整改边界 |
|---|---|---|
| R16-M01 | TrainingCreate.vue:115 仍排除 algorithm_upload | 首次专属PT合同与用户原需求存在冲突；公共母模型仍可供无版本算法使用，已有正式版本只读继承；禁止跨算法借用。|
| R16-M02 | ModelTransferPlan.vue:180–208 汇总所有 target 的 base_models，只排除 trainable===false | 采用当前资源和正式资格单一候选 Owner，去重、禁不合法模型；主配置区不重复选。|
| R16-M03 | ModelTransferPlan.vue:97–152 watch 清空 preview，load 对旧 preview 比较来源 | 实际切换前旧 preview 已丢，无法清旧 mapping；独立保存 source identity，切换时同步失效。|
| R16-M04 | 同处 debounce 280ms，requestId 在 load 开始才递增，model为空早退 | 旧请求能在 debounce 或清空间隙覆盖新状态；使用 watcher cleanup/epoch、abort、当前资源/模型/标签全身份。|
| R16-M05 | ModelTransferPlan.vue:106–116 发 advanced_label_config/pretrained；training_transfer_api.py:34–78、120–145 未转入 payload | P0候选：预览与正式初始化策略不一致；包括 pretrained=false=>scratch、高级输出名/类别顺序；统一正式解析 Owner，提交前绑定计划 digest。|
| R16-M06 | ModelTransferPlan.vue:165–169、250–267 | 自动匹配显示为具体source ID，混淆手工映射；80类原生下拉不易操作。统一可搜索组件、区分自动/显式/新学习。|
| R16-M07 | R15 M01/M02；TrainingEnvironments.vue 原资产列表未变 | 母模型管理缺公共资格重核、历史摘要补齐、原始类别/ID及验证方法、自动校验状态等已审计差异；恢复原业务路径。|
| R16-M08 | app.py 本机 qualified 与 cluster scheduler candidates R15 M04，R16 diff无 app.py | 候选目录不等同正式准入；统一资源过滤，不宣称后端已经可绕过。|
| R16-M09 | training_transfer_plan.py:583–665 新回执验证 | P：计划摘要/任务/执行generation 已强化，真实类行迁移、reset/scratch、继承类别输出名仍须真实PT验收。|

外部规范：Vue 官方 https://vuejs.org/guide/essentials/watchers.html 的 side-effect cleanup 说明过期异步请求需清理；具体 Vue 版本若不支持 onWatcherCleanup 应采用兼容 onCleanup/AbortController，不硬套 API。Ultralytics https://docs.ultralytics.com/modes/val 明确低置信度会影响 PR/mAP，且不同统计口径并不一定等同；此资料不是生产YOLO11版本验证。

## R16.6 负样本、历史 Train、在线反馈与转换（N/H 续审）

| ID | 证据/判断 |
|---|---|
| R16-N01 | R15 N01–N04 修复保留（当前差异无负样本 Owner 修改）。已有 clear_annotations+version+pending/completed/preflight，不能重新认作全无。|
| R16-N02 | R15 N05–N08：单张清理未发 annotation_versions；Legacy 批量未带 operation_id/revision；Vue PublicNegativePool Packet/Receipt 不消费新状态。此次没有修改相关文件，保持当前待整改。|
| R16-N03 | R15 N09–N10：GT 已保存但回执完成失败、同 operation_id 并发、部分成功显示；实际故障注入未做。|
| R16-N04 | R15 N11–N12：Vue仍有旧算法池入口；项目公共池 Train-only、本算法曾训练终身排除Test、独立评测不从公共负样本池取材的既定规则不可放宽。历史引用保留兼容。|
| R16-H01 | R15 H01–H03：Snapshot ID相等已修，内容摘要/Task身份/当前基座绑定及独立Vue历史 Train 选择器仍未闭合。R16未修改 picker API。|
| R16-H02 | hard_sample_mining.py:27–74（本轮重读）冻结Test ID/SHA保护；仅从 projects/snapshots 读取，images 以 image_id 对应；需证明所有正式 writer 的实际位置、字段和摘要身份。不能声称读取不足已经造成泄漏。|
| R16-H03 | 同:378–448：当前GT/任务/输入hash/模型hash核对；旧journal只有框数、标签、状态、来源时，同数同类框坐标变化风险仍在。证据标 unavailable_review_boxes_mutable，不能伪造预测。|
| R16-H04 | online_feedback_service.py:556–618：确认反馈检查状态、类型、拒绝 source_channel=evaluation 写GT/采纳训练，重新读取模型/版本/输入身份；P 保留。|
| R16-H05 | 同:618–705：仅未标注时采纳正确预测、不同正式GT拒绝覆盖；false_positive 需要显式确认、不能把有目标图直接变负样本；P。需验证当前启用标签集合变化和用户看到的确认范围是否同一。|
| R16-H06 | 同:556–568、~742–804：已confirmed直接返回旧回执，正式GT/素材patch/反馈finalize 分阶段；R 需验证同 request_id 不同内容/并发确认、反馈finalize失败后再确认能否证明同一影响范围。不要把“幂等”解释为任意新请求成功。|
| R16-H07 | 同:~736–758：已存在素材的 refs 读-改-写（保留最近50），并发两个反馈可能覆盖投影；R 需看正式 materials.patch 合同和事务，未证实实际丢失。历史反馈正式 Owner 不应以有界投影替代。|
| R16-H08 | 同:~750–768：needs_correction 将素材 processing_status=pending_decision，truth feedback 改 processed；R 验证已归集/既有正式GT/多反馈并发下是否改变不属于本操作的处理状态；不要把合法人工纠错待处理状态认作错误。|
| R16-H09 | conversion_manifest_audit.py:797–834 本轮重读：registered 还需目标后缀和 SHA，已有有效防空登记；但 conversion_job_id 缺失未拒，artifact_id空值会 append，任一匹配即 satisfied。R15 H10依然成立；实际正式 refresh owner 是否可返回异常需故障注入，不宣称真实错误交付。|
| R16-H10 | R15 H08/H09/H11：版本围栏、备份、写入意图、最终audit VALID已存在；R16无该模块变更，Remote Conversion Runtime绿色，不能替代真实BM1688数值+设备+远端登记/发布。|

## R16.7 当前产品/UI 设计收敛建议与全站验收矩阵

允许有限优化，不机械复制丑/拥挤旧页面，但不能擅自迁移弹窗为抽屉、减少业务入口、改变选中/分页/刷新/历史排除逻辑。视觉基准为固定 SHA 同环境真实 Legacy + Vue；新功能以现行业务合同和用户认可的设计为基准。母模型资产使用紧凑列表和详情；正式资格、安全校验、本机/节点安装三种状态分离；首次训练只选一次母模型；专业模型迁移与评测作为专用工作台，保留毛玻璃但不牺牲文字对比和性能。评测未开放区采用清晰只读状态，禁止让用户画框后才告知不能保存。所有禁用按钮应说明真正业务原因，不伪造在线/训练可用/发布完成。

| 业务域 | 必须覆盖的最终验收门（尚未执行全量） |
|---|---|
| 登录/项目/权限 | 切项目、权限、退出、刷新、深链接、失效会话、越权隔离 |
| 算法库 | 列表、搜索、版本展开、退役/回退、算法专属权重、正式源版本、发布/同步 |
| 素材与导入 | 普通/ZIP/视频/存储扫描、归集、标注有无、重复hash、批次恢复、2万/3万冻结选择 |
| 负样本池 | 分类/未分类、多筛选、跨页排除恢复、转入预检及版本确认、未知回执、历史正样本冲突、仅Train |
| 人工标注 | 图像定位、快捷键、缩放拖拽、框类别与GT revision、离开草稿、保存未知恢复 |
| AI预标注/清洗/审核 | 任务创建、运行、分页、跨页选择、复核、拒绝不合法GT、人工/自动责任划分 |
| 标签治理 | 别名、统计维度、统一入口、受引用删除保护、修复任务自动刷新 |
| 训练环境/节点 | 状态证据、安全校验、公共资格、扫描登记、安装进度/取消、离线原因 |
| 母模型/迁移 | 公共/专属/正式版本、资源切换、实际原始类别ID、输出名、auto/reset/scratch、计划/执行回执 |
| 训练创建/迭代 | 默认参数、选择器、历史Train、独立Test、终身排除、冻结引用、提交恢复、0=无限时长、数值精度 |
| 任务/训练报告 | 真实进度/剩余时间、失败/部分成功、取消/暂停、恢复、训练图表、实际初始化证据 |
| 独立算法评测 | Test隔离、分片、全图浏览、FP/FN、复核、正式指标/共同样本、导出、历史来源 |
| 母模型评测 | 500图/8组合、同图比较、样本/模型/结果摘要、零框/失败/取消、历史、正式GT/报告/重试延期门 |
| 转换/交付 | PT/ONNX/BMODEL身份、manifest及修复、编译与数值和实机分离、登记/回退/发布一致性 |
| 在线反馈/难样本 | 真实来源、版本/输入摘要、禁止冻结Test回流、GT一致性、审核与候选区分 |
| 全站视觉 | 逐控件静态清册、实际 DOM/事件、所有弹窗/抽屉、实际 CSS、边框/毛玻璃/颜色、动效、状态、键盘焦点、滚动和窄屏 |

前述是验收门，不是通过记录。执行最少组合：A. 125张分页及任意 page_size(24/60/100)；B. 零框/失败/真实检测CSV列和文件名；C. 评测开始后替换源图、推理后替换预览图、结果分片摘要错、执行attempt错；D. 四个关闭接口409、页面不能触发任何关闭写；E. 批次30/31/100条历史；F. 两模型同图、快速连续跨页/切换+poll+关闭；G. 项目A→B残留文件、慢请求、未登录/无项目；H. 上传响应丢失、创建响应丢失、刷新恢复、相同键不同请求、取消creating；I. pretrained false、高级标签大小写/ID变更、预览/正式plan digest对齐；J. 单张及批量转负样本，GT在确认后更新，部分回执/重放；K. 同标签同框数不同坐标反馈；L. 转换正式 artifact identity 空/错job/多产物/并发；M. 真实两模型CPU/GPU版本对照、BM1688数值和设备输出验收。禁止扩大测试为不必要的生产操作。

## R16.8 当前优先级（不是执行授权）

1. P0候选：评测原图预览和冻结身份一致性；跨项目创建状态隔离；迁移计划预览/正式合同一致性；负样本恢复边界和正式GT确认。优先做最小隔离复现再定级。
2. P1：母模型评测四项延期的产品范围确认、只读UI真实禁用；CSV列/文件名；历史分页/筛选；提交回执恢复、同图切换与轮询；母模型公共资格、模型候选与迁移映射。
3. P1：独立Vue母模型评测正式原生入口；历史Train、反馈、负样本、转换证据等未承接入口；不得用 Legacy 中的能力冒充 SPA 已完成。
4. P1/P2：统一视觉及专业工作台，完整双端实测；所有真实操作与安全状态先正确再美化。不要以首发延期替代用户完整需求。

本轮当前结论：R15三条CI红灯已解除，母模型评测部分严重逻辑缺陷实质修复，四项核心写功能明确关闭，仍有当前源码差异及风险。不能宣称项目全量完成。累计报告并非每个历史结论的最新现行缺陷表；请以本章复核和明确列出的未闭合事项为准。此次未逐行核对27个变化文件的全部内容或全仓全部旧文件，也未完成真实运行、视觉像素及生产验收；在线反馈复核覆盖 confirm 主链，不等同832行全审；转换1425行未穷举。实际未执行的验收项目不填 PASS。用户要求适度视觉优化，本轮给出设计规范，未直接改代码、未生成开发提示词或部署命令。

---

# 历史累计报告 R15 及之前（原始字节完整保留；旧状态不自动代表当前）

# 畅联云算法训练平台｜Vue UI / UX 全量独立审计总报告 R15

**2026-12-10（UTC+8）｜新一轮全量变更复核、母模型独立评测、模型初始化、数据治理及交付合同｜不予最终验收**

## R15.0 审计边界、基线及证据纪律

固定审计 SHA `fae5f944eb81ef9c831e8d64f83685cd084203e9`，PR #18 Open Draft；相对 R14 `5dfe68f49a2c6d697f216739064b131eeb63cf31` ahead 64，112 个文件变更。收尾再次读取 PR，HEAD 未变。所有源码定位基于此 SHA，而非历史报告行号。源码链接前缀： https://github.com/jorsamj/aixunlianpingtai/blob/fae5f944eb81ef9c831e8d64f83685cd084203e9/ 。R14 及此前原文保留，旧结论以本章复核结果为准。此次通过 GitHub connector 直接读取差异、文件内容、Job 日志与递归树；未拉取完整仓库到本地、未执行全仓测试、未操作生产数据库、OSS、A800、真实新畅联或 GPU，未修改仓库。未执行双端真实浏览器新旧像素对照。不得把新增测试文件、静态源码或绿色 workflow 当作生产证明。

分类：C=真实 CI 已失败；D=当前源码明确差异/逻辑缺陷；R=源码风险、需要故障注入/正式端到端确认；P=已有实现/修复证据，非最终验收；U=尚未核验；V=产品及设计建议。P0/P1/P2 是建议优先级，不代表生产事故已经发生。新业务没有历史等价页面时不得要求机械复制不存在的旧页面。以下行号为固定 SHA 读取的范围，个别大段范围取其包含证据的上下文。

### 变更清册摘要

| 模块 | 证据 |
|---|---|
| Vue | `frontend/src/app/ModelTransferPlan.vue` 新增292行；`TrainingCreate.vue` 增13行；另改 `frontend/tests/training-picker.spec.ts`；独立 Vue 核心源码变更范围很窄 |
| 评测 | mother_model_evaluation.py、_api.py、_metrics.py、_store.py、_tasks.py；旧版 JS/CSS；新 HTTP、浏览器、CPU integration 测试 |
| 初始化 | training_transfer_plan.py 736行、ultralytics_transfer.py 577行、training_transfer_api.py 146行、training_runtime_check.py 110行；本地/远程 Worker、创建、恢复、回执传输 |
| 数据 | SQLite/PG 负样本成员、正式 GT、转入预检与标注版本；素材导入、ZIP 重试、训练筛选、历史 Train |
| 转换 | conversion_manifest_audit.py 1424行，CLI 86行，模型产物登记及部署任务、Legacy delivery state；新增 audit、source manifest、conversion、delivery integration 测试 |
| 性能 | tools/benchmark_training_create.py 414行；不得把工具存在当作大规模性能通过 |

## R15.1 最新 CI（C01–C06）

精确 SHA 查询：Push 1 failure；PR 20 success、2 failure，合计23次 workflow 运行，非独立测试数量。Label Normalization Contract PR 48363927096、Storage Cache Governance PR 48363927109、Online Feedback Runtime PR 48363927191、Training Input Integrity PR 48363927373 成功。不能声称本 SHA 上 Algorithm SQL Store 已通过：本次返回的运行中未见该名称。失败 Job 逐个读取真实日志。

| ID | Run / Job | 日志证据 | 处理 |
|---|---|---|---|
| C01 | Remote Training Runtime 48363927151 / 148517649233 | Ubuntu 8 failed、131 passed、1 skipped；Agent portable training subprocess lifecycle；`NameError: name 'job_dir' is not defined` | P0 远程产物交付回归 |
| C02 | 同 run / 148517649486 | Windows 8 failed、130 passed、2 skipped；同 NameError | 同一根因，不重复计8个独立缺陷 |
| C03 | Node Agent Executor 48363927260 / 148517649081 | Linux 18 failed、1065 passed、5 skipped；包含真实子进程、HTTP E2E、hold release、双槽隔离、响应丢失 | P0，不可只修单个测试 |
| C04 | 同 run / 148517649626 | Windows 18 failed、1052 passed、18 skipped；同类失败，Windows termination 分支 | P0；恢复/隔离失败不全部直接归因同一根因，修复后复跑 |
| C05 | Frontend Runtime Stabilization 48363908204 / 148525551415 | Focused Vue preview Chrome interactions 7 failed，多次 `Unexpected API /api/v62/projects/p/algorithms/a/transfer-plan` | P1 CI 阻断；夹具未接新请求的证据，不足以认定所有7项均为运行产品缺陷 |
| C06 | 同 run / 148525551836 | browser-navigation(3) 139项中1 failed；training-base-mapping.spec.mjs:207、263；实际 mapping 多出 `mode: mapped` 两处 | 合同演进与测试断言差异；先证明前后端兼容，不能删除语义验收 |

远程 API 与 ultralytics-loader-contract 成功，Node Agent API 成功；Frontend 准备环境及 navigation(1)/(2) 成功，P1Z isolated acceptance skipped。禁止把这些局部通过掩盖失败。

直接定位：`platform_core/node_agent_training_runtime.py:1152` 的 `job_dir` 属于 `_prepare_project()` 内部；该方法在1535行返回 `project, job_dir / "job.json", worker, command`。调用者1900–1955行接收 `project, job_file, _worker, command`；结果归档2205行却使用 `job_dir / "model-initialization.json"`。当前远程成功结果归档中引用错误局部变量，CI NameError 与源码吻合。建议从已绑定的 `job_file.parent` 读取同一任务的初始化回执，继续保留归档校验、generation、lease fence、精确 SHA、初始化证据及中心结算，不吞异常或伪造成功。修后必须复跑 Linux/Windows 两个正式执行合同及 E2E，验证真实子进程、部分成功、响应丢失、独立双槽、hold release 和终态恢复。

CI 链接： https://github.com/jorsamj/aixunlianpingtai/actions/runs/48363927151 、 https://github.com/jorsamj/aixunlianpingtai/actions/runs/48363927260 、 https://github.com/jorsamj/aixunlianpingtai/actions/runs/48363908204 。

## R15.2 母模型资产与初始化合同（M01–M15）

| ID | 对象 / 证据 | 判断 / 整改验收 |
|---|---|---|
| M01 | TrainingEnvironments.vue:258–274，R13对照 static/modules/resource-discovery.js | D：Vue仍只有母模型名称、大小、来源、校验、本机状态、SHA及安全校验，没有独立公共资格、失败原因、历史摘要重核入口。不能把评测新功能算作修复。P1 |
| M02 | 同上 | D：未显示实际 nc、原始类别ID/名称、框架任务及验证方式的完整详情。保留独立安全校验及公共资格，不显示伪可训练。P1 |
| M03 | TrainingCreate.vue:115；app.py:6264–6289；历史 R13 后端合同 | D/R：首次候选仍排除 algorithm_upload。用户此前要求可登记本算法专属 PT；当前产品候选测试偏向公共模型。明确正式规则后改同一 Owner；不得跨算法借用、不得把专属 PT 设为公共。 |
| M04 | app.py:6390–6401 | D：集群目录仍读取 `_prepared_mother_model_rows()`，未复用本机算法级 `_qualified_public_rows()` 和已有版本清空规则。R14未修复。候选层风险，不宣称绕过正式准入。 |
| M05 | TrainingCreate.vue:403–414；ModelTransferPlan.vue:1–293 | P：新增真实迁移计划组件，正式预览 POST、三态类别决策、初始化策略与搜索；因此R13“完全没有映射交互”的结论必须更新为部分接入，不能原样列缺陷。 |
| M06 | TrainingCreate.vue 原母模型选择器；403–414；ModelTransferPlan.vue:210–232 | D/V：两个母模型选择位置，原主表单和侧栏原生 select，用户需要重复理解权重。保留单一选择 Owner，侧栏只显示计划结果/进入高级编辑。 |
| M07 | ModelTransferPlan.vue:180–208 | D：重新查询所有 targets 并拼接 base_models，不按当前选中的 target 过滤、不去重；仅排除 trainable===false，缺少本机选择器同等筛选。可出现重复或当前资源不可用候选。后端仍应 fail closed。 |
| M08 | ModelTransferPlan.vue:97–152 | D：watch 回调先将 preview 置 null 后 debounce；load 内用旧 preview 检测来源变化。正常切换时用于比较的旧身份已被清空，清空映射分支失去依据。保存独立 source identity（含 SHA/版本/资产），切换时同步清理、重算。 |
| M09 | 同上 | R：requestId 在 load 开始才递增，watch 到280ms debounce执行之间旧请求仍可覆盖当前空预览；model为空早退未使旧请求失效。测试 A 慢响应、B 切换、清空、组件卸载，不能显示旧权重计划。 |
| M10 | ModelTransferPlan.vue:106–116；training_transfer_api.py:34–78、120–145 | D：客户端发送 advanced_label_config、pretrained，服务端 preview payload 未转发；实际 `_attach_transfer_plan` 953–957将 pretrained=False 映射 scratch。预览与实际合同可能不同。完整传递并验证高级标签、初始化策略、身份和 digest，最终提交复核。 |
| M11 | ModelTransferPlan.vue:165–169 | R：自动匹配行返回 mapped source ID 时，select 显示该ID而不是 auto，容易混淆用户手工映射与自动推导。展示“自动匹配 → 某类”，显式决策可撤销。 |
| M12 | ModelTransferPlan.vue:72–92、250–267 | V：定义 editing/filter/filteredSources，但当前下拉遍历 sourceClasses；80类每行原生长选项，不够紧凑好用。用可搜索的统一控件，按类别ID、名称、归属过滤；不改变映射合同。 |
| M13 | ModelTransferPlan.vue:274–293 | V：局部硬编码背景/圆角/字体/原生 select，11px 提示、#8290a4表头与背景低对比风险；应统一公共主题，实际computed style及键盘焦点待验。不要破坏专业工作台。 |
| M14 | training_label_tasks.py:953–1004、1195–1265；training_transfer_plan.py:665–715 | P/R：新 formal plan、canonical schema digest、auto/reset/scratch 及预览投影。已有版本保留正式继承红线；来源版本 names 从 inherited code 构建，需用含不同 output_name 的真实 PT 确认每个分类行对应，不能仅用名称/类别数量证明检测头继承。 |
| M15 | ultralytics_transfer.py:408–437、473–548；tests/integration/test_training_transfer_real_cpu.py、test_transfer_initialization_receipt.py；Agent结果归档CI | P/C：实现迁移执行与初始化回执。存在CPU integration及unit测试文件，但本次未定位其独立实际运行结果；远程成功归档 NameError 明确阻断。不得把迁移计划称为实际执行。 |

模型初始化产品建议：主配置区只选一次训练资源和权重；有版本只读正式基座；显示模型来源、安全/公共资格、原始类别摘要。初始化方案作为可展开的专用区，默认智能迁移，摘要显示“计划继承/计划新初始化/未使用来源类别”；点击展开完整表格，项目 canonical 标签、目标输出名称、目标ID、来源ID/名称、自动/显式/新学习分别显示。reset、scratch 必须区分通用特征迁移与真正不加载来源；已有版本禁用不合法策略。预览状态 loading/invalid/stale/unavailable 区分，训练提交前冻结 plan_digest；Worker 实际初始化回执/迁移 tensor 与类别ID报告独立展示，不声称计划已执行。

外部参考：Ultralytics 官方 https://docs.ultralytics.com/guides/finetuning-guide 说明当前版本按 shape 迁移并可按名称映射兼容分类权重；该文档以较新模型为例，不能直接证明生产 YOLO11/具体安装版本支持同样行为，必须以实际版本与平台迁移 Owner 的真实CPU/GPU证据为准。

## R15.3 新增母模型独立评测专项（E01–E24）

设计目标：先用独立图片比较公共母模型，而不是先训练或把评测图混入训练库。现有独立存储、冻结计划、按模型运行的后台 Task、CPU 推理、检测框及人工复核属于有价值的新能力，应保留。每批最多500图、8运行组合、尺寸320/480/640/800/960/1280、默认查看conf 0.25、NMS 0.70、metric conf 0.001。以上为源码合同，不是现场吞吐测量。

| ID | 对象 / 证据 | 判断 |
|---|---|---|
| E01 | mother_model_evaluation.py:1–121；store.py:284–314 | P：独立样本、计划摘要、大小/尺寸及参数限制，不写算法版本；需真实跨域隔离验收。 |
| E02 | 递归树未截断；frontend/src/app/main.ts 未找到 mother evaluation route；仅 Legacy `static/modules/mother-model-evaluation.js` | D：独立Vue没有对应原生工作台证据。新增业务不能只在旧版使用。 |
| E03 | api.py:322–349；tasks.py:30–35 | D：分页以全局起点找shard，却以 page_size-1 作为 shard 内偏移；无法跨shard取页。125张/60每页反例见下。P1，评测完整性阻断。 |
| E04 | static JS:296–305、160–201、483–492 | D：界面固定请求 page=1&page_size=60，上一/下一只在当前数组内移动，500张合同与最多可浏览60张不一致。 |
| E05 | api.py:399–420（CSV逻辑） | D：无框样本 `boxes = [] or ((),)`；tuple不是None，随后 `.get` 抛AttributeError。零框、失败样本都可能阻断导出。P1。 |
| E06 | api.py:449–520 | D：`complete_range=bool((batch.get("mode")=="metrics") or True)` 恒真，即使失败/缺GT/缺shard；不能把覆盖不全称为完整。 |
| E07 | 同上 | D/R：只跳过失败及无GT样本后算指标，没有在此核对所有批次样本/运行身份/分片摘要完整性。应标明部分指标及可比条件；缺失结果不能当无预测。 |
| E08 | store.py:316–324；tasks.py:151–192 | D/R：sample_file只检查路径位于项目根内且存在，不核对冻结 SHA/size/dim；实际推理后回执仍填写计划中的 image_sha256。可造成证据与真实字节不一致。P0候选。 |
| E09 | api.py:224–246；evaluation.py:98–138 | D/R：创建接受客户端完整样本记录及storage_ref，normalize只校验字段格式，未见从独立上传登记Owner重读精确成员。要求服务端权威 ID -> immutable metadata，限定评测样本根；禁止以普通项目文件伪装独立样本。 |
| E10 | tasks.py:83–100 | R：模型源文件先hash后read_bytes复制；复制后未看到对本次写入临时/目标再次hash校验。源替换窗口、缓存文件校验与安全准入再核验需故障注入。 |
| E11 | tasks.py:135–224 | D：样本级失败被收集后，最终无条件返回 SUCCEEDED。全图推理失败也可能显示“成功”。定义全失败FAILED、部分成功PARTIAL或明确分离，不能掩盖失败数。 |
| E12 | api.py:133–152 | D：CANCEL_REQUESTED 映射成 cancelled，提前宣称取消完成；状态映射应保留取消中、真正终态、未知。 |
| E13 | store.py:173–215；api.py:351–371 | D/R：复核只核 run_id 存在，未核 sample_id 为该批实际样本/结果成员；记录 result_digest 来自run字段，客户端没有提交所见digest。可能污染计数或将复核绑定错误结果。 |
| E14 | store.py:225–278 | D：GT保存未校验sample_id属于冻结样本、category属于评测类别、坐标有限且在实际图片范围；非法GT进入计数并影响指标。禁止NaN/Infinity、越界、未知类别及无成员ID。 |
| E15 | api.py:351–371、430–447；store.py:182–184、255–258 | R：API使用本次处理时读取batch revision，而不是用户实际所见revision；同样本两窗口陈旧编辑可能后写覆盖。保留服务端CAS，客户端必须提交所见revision与结果身份。 |
| E16 | api.py:99–130、133–151；store.py:191–211 | R：统计从review map遍历，未核成员与当前result_digest；reviewed可能大于总数，unreviewed用max掩盖。需要验证实际可复核样本集合与唯一run/sample/result。 |
| E17 | api.py:224–307 | R：随机task ID逐一创建任务，再保存batch；还在任务创建后写 PLAN_REF（worker读取固定引用）。需验证队列立即消费/批量中途失败/回执丢失/重复POST；不能遗留无batch任务或不可恢复批次。 |
| E18 | static JS:307–321；282–294 | D：轮询调用openBatch重置 runId 为第一项、sampleIndex=0；多模型评测过程中用户翻到第二模型会被刷新打断。 |
| E19 | static JS:92–126、353–384 | D/V：新建只选全局一个尺寸，未接后端每run的conf/iou/组合功能；无正式模式选择、无上传失败明细（accepted取出但rejected未展示）。多模型多尺寸对比需共享素材、每run明确参数、分批上传及失败重试。 |
| E20 | static JS:160–201、385–401、322–350 | D：只有正确/误报/漏报等人工复核与计算正式指标，已检查工作台无独立GT标注/确认空图保存调用；不能把人工复核当GT。补独立标注工作台及GT读取、可编辑范围、版本确认。 |
| E21 | static JS:160–201、234–268；tasks.py:104–122 | D/R：Worker用metric_confidence=0.001保存检测结果；sampleHtml及框渲染需要实际执行查看阈值，当前已读列表遍历全部detections，无0.25过滤；需验证画框与列表一致，正式AP不受查看阈值影响。 |
| E22 | evaluation.py:140–175、175–215；api.py:461–505 | R：自动映射仅规范化名称，未接显式中英文映射；未支持类别不应与模型支持但漏检混淆，正式横向比较须显示共同类别覆盖。 |
| E23 | api.py:99–151、373–427、449–520 | R：读取 result/shard 需绑定task/plan digest、offset、预期数量、执行generation与终态；不能因本地文件存在就认为是当前正确执行的全部结果。 |
| E24 | tests/api/test_mother_model_evaluation_api.py:1–81；tests/integration/test_mother_model_evaluation_real_cpu.py 文件存在 | P/U：API夹具模拟权重 bytes 并登记安全状态，非真实推理；新CPU测试文件存在，但未逐个定位执行日志。不要声称A800、500张或多个真实母模型比较已验收。 |

### 三个隔离反例（实际执行，非完整HTTP测试）

用仓库读取到的分页计算、CSV分支、覆盖表达式，在本地Python使用纯内存样本复现；未加载服务、数据库或PT。125个样本、每个实际shard60：

| 页码/页大小 | 正确成员 | 当前表达式结果 |
|---|---|---|
| 1/60 | 1–60 | 1–60 |
| 2/60 | 61–120，共60 | 120，共1 |
| 3/60 | 121–125，共5 | 空 |
| 2/24 | 25–48 | 24–47 |
| 3/24 | 49–72 | 24–47（重复） |
| 4/24 | 73–96 | 84–107 |
| 1/100 | 1–100 | 1–60 |

CSV：`for box in ([] or ((),))` 后 `box.get('xyxy')` 实际报 `AttributeError: 'tuple' object has no attribute 'get'`。覆盖：review/metrics两种mode执行 `bool((mode=='metrics') or True)` 均为True。

### 产品设计建议（新增业务，不是假定旧版已有）

母模型评测入口从资产列表/详情进入，允许直接比较当前选中权重。工作台包含批次历史、新建向导、模型组合与参数、共享样本、复核/独立GT、指标/结果导出。模型对比优先同一图片并排或同步切换，每个模型可见原始类ID/名称、统一评测语义、真实检测框、推理耗时（仅实际测量字段）、阈值、输入尺寸及覆盖状态。图片横向与缩放、拖拽、上一/下一、跨页、键盘导航、筛选误报/漏报/失败/未复核。标注区独立于项目训练GT；禁止把模型预测直接当作真值。正式指标必须以同一冻结样本、同一GT版本、同一类别范围及协议比较；失败和不支持类别单列。切换模型/参数不丢失当前样本及复核上下文。不得为了漂亮改动证据合同。

## R15.4 公共负样本池及 GT 事务：R14 复核（N01–N12）

| ID | 证据 | 结论 |
|---|---|---|
| N01 | negative_pool.py:476–511；negative_pool_postgres.py:353–405 | P：clear_annotations、annotation_versions 纳入带确认操作身份，R14原“未绑定确认字段”已出现修复。 |
| N02 | negative_pool.py:598–718 | P：持久化 pending 后完成，同操作恢复、标注版本校验、旧 GT 证据；不再简单把池成员回执视为完成全部清理。 |
| N03 | negative_pool_postgres.py:414–477、598–688 | P/R：实现 pending/completed、重放续跑及正式GT版本检查；仍是分阶段提交而不是单一数据库事务。测试文件新增，Storage Cache Governance绿色，实际所有故障窗口未由本次独立执行。 |
| N04 | negative_pool_api.py:135–151 | P：新增 preflight接口读取当前冲突/版本；Legacy 批量 preflight已接入。 |
| N05 | static/modules/negative-pool-runtime.js:390–403 | D：单素材“清理当前标注”仍仅发 clear_annotations:true，不传 annotation_versions。后端有冲突时要求对应版本；旧池已有GT的修复入口会遇到新的拒绝。 |
| N06 | 同文件:255–348 | R：批量请求发版本证据，但实际请求未发送operation_id/expected_revision，不能消费新 Owner 的同操作ID恢复能力。部分失败/断网重试的正确结果须通过正式回执验证，而非池成员存在。 |
| N07 | 同文件:305–320 | D/R：错误列表仍用“整批未更改”描述非unknown错误；TRANSFER_PARTIAL可能已写入池成员。分类为待完成或待核验，不可误导。 |
| N08 | PublicNegativePool.vue:11–12、104–130 | D：仍旧 Packet/Receipt，无clear_annotations、annotation_versions、preflight、gt_conversion_status；无法正确承接新增转入确认，也不能把 pending receipt当终态。 |
| N09 | negative_pool.py:708–720；PG:667–688 | R：完成回执持久化异常被吞，仍返回 completed；发生GT写入成功但回执完成失败时，再次恢复的 cleared/evidence 可能为空，需故障注入并恢复真实旧证据；不能丢首次影响范围。 |
| N10 | PG:414–477 | R：读取prior的独立 probe 与随后正式写事务之间存在并发窗口；并发同ID的唯一约束/revision恢复需要真实PG验收，不能从普通成功测试推断。 |
| N11 | TrainingMaterials.vue:26–42，AlgorithmNegativePool.vue R14 | D/R：Vue仍暴露旧算法级负样本池来源；应收敛为单一公共入口，旧冻结引用保留兼容，明确不可重写历史。 |
| N12 | 负样本正式规则及历史快照 | U：所有负样本Train-only，负样本不得进入Test及独立评测，Train/Val划分中对背景的具体处理以正式合同为准，不能擅自扩展或放宽；本算法曾训练的素材终身不得进入该算法Test。需逐来源、别名hash、SQLite/PG、SEL冻结及Prepare验证，不能仅凭pool标记。 |

事务说明：PostgreSQL 官方文档 https://www.postgresql.org/docs/17/tutorial-transactions.html 明确事务的全有或全无与中间态不可见性。若正式Owner因跨存储分阶段提交而不能单事务完成，必须有明确持久化中间态、版本锁定、恢复协议及可观察性；不能要求以关闭保护换取绿CI。R14的错误已经部分收敛，当前不能再描述为“完全没有恢复机制”。

## R15.5 历史 Train、在线反馈、转换交付续审（H01–H11）

| ID | 证据 | 判断 |
|---|---|---|
| H01 | training_material_picker_api.py:1750–1778 | P：原允许缺失snapshot_id的条件已修正为必须等于版本声明，新增历史API测试。 |
| H02 | 同上 | R：声明ID相等不等于根据规范内容重算摘要，也不等于正式Task项目/算法绑定完整。需用篡改ids但保留ID、替换Task、过时继承版本验收。 |
| H03 | static/modules/training-material-picker-runtime.js R14；TrainingMaterials.vue 本轮检索无historical-train | D/U：专用历史Train工作台未见独立Vue接线；不能把一般包含历史筛选当作冻结上一版本成员复用。 |
| H04 | hard_sample_mining.py:27–74 | P/R：按project snapshots读取Test ID及摘要，阻止难样本回流；异常JSON fail closed。需验证所有正式Snapshot位置/身份、重复字节别名、项目vs算法保护边界、规模下扫描成本。 |
| H05 | hard_sample_mining.py:378–448 | P：已审核难样本反馈核对当前正式GT、原始内容hash、任务来源、模型hash；明确review boxes可变，不伪造历史预测，evidence标为unavailable。 |
| H06 | 同上:404–429 | R：老journal缺GT hash/version时只比box_count/labels/state/origin；相同标签数量但坐标变化仍可能被接受。不得把当前GT当当时已审核GT的证明。用完整旧回执证据区分，不能无依据补齐。 |
| H07 | Online Feedback Runtime 48363927191 | P/U：精确SHA工作流成功；本轮仅核对难样本反馈证据函数，未全面重新核验online_feedback_service.py全部832行及UI；后续补细化。 |
| H08 | conversion_manifest_audit.py:1175–1287 | P：版本围栏内重读操作、原始摘要保留、备份及写入意图，不能随意重封不可信Manifest。 |
| H09 | 同文件:797–834、1294–1353 | P：登记必须status=registered且存在对应目标产物后才完成，最后audit VALID；不再把no_matching_artifacts等当完成。这是此前P0收口的积极证据。 |
| H10 | 同文件:797–834 | R：匹配条件允许registration row的conversion_job_id缺失（只有非空且不同才拒绝），任一匹配即满足；需对照正式refresh owner的投影及多产物合同，不能用未知归属/空artifact_id证明已登记。未确认真实Owner可返回这种状态。 |
| H11 | 同文件:1294–1353 | U：Phase2登记与最终audit的多操作并发、退休版本/发布同步、阶段回退、真实BM1688数值和设备验证仍需独立故障注入；本次未完整审计1425行或真实执行转换CLI，不宣称专项全过。 |

## R15.6 下一阶段验收清册（未执行，按风险优先）

以下场景必须明确真实环境、fixture与mock边界。每条留存唯一 ID、代码 SHA、入口（Legacy/独立Vue/Agent/正式API）、角色、项目、数据与模型摘要、HTTP/任务回执、预期/实际、截图/trace及CI链接。不得用强制点击、改断言、假回执、跳过测试替代。先修P0，后做视觉批量验收。

| ID | 场景 | 判定标准 |
|---|---|---|
| A01 | Agent成功归档/无迁移计划旧任务 | 不出现NameError，真实best/last及合法初始化证据，旧合同兼容 |
| A02 | Agent部分成功/测试失败/响应丢失 | 部分成功不变FAILED；持久化回执恢复，不重复结算 |
| A03 | Agent Linux/Windows双槽隔离、lease过期、hold release | 一槽失败不污染另一槽，fencing保留；终态可恢复 |
| A04 | 七个Vue Chrome失败 | 新接口夹具具备正式合同，并验证真实预览响应、状态及请求；不忽略请求 |
| A05 | 第三方Fire/Smoke→cn_fire/cn_smoke | mode兼容，实际语义迁移一致；原测试覆盖不缩减 |
| A06 | 同一模型初训/已有版本，各本机与集群 | 候选统一；版本继承不可任意切换；公共资格撤销不显示可选 |
| A07 | 母模型A→B（同nc/不同sha） | 清掉A映射；无重复选择器/重复模型；B只接受合法来源 |
| A08 | A慢预览→B快切换→清空 | 无旧响应污染；加载、空、失效状态正确 |
| A09 | advanced输出名/类别ID与pretrained=false | 预览和冻结计划字段一致，实际执行与回执验证 |
| A10 | 真实YOLO11n/s/m及第三方检测头 | 逐tensor/类别验证真实初始化；不推断新版Ultralytics等同生产 |
| A11 | 母模型安全校验通过、公共资格未过 | UI明确阻断原因，可进入重核；不能直接训练 |
| A12 | 母模型评测125/500图 | 按24/60/100等页长精确成员无重叠遗漏，UI可看全量 |
| A13 | 评测零检测框及失败样本导出 | CSV/JSON完整，不抛异常，零框与失败分别记录 |
| A14 | 评测图片内容替换、大小/尺寸变更 | 推理前真实摘要匹配；拒绝伪证据 |
| A15 | 评测传入普通项目文件/伪样本ID/错误dataset | 拒绝非独立样本；只消费正式上传Owner |
| A16 | 权重校验后并发替换 | 拷贝后再次证明真实SHA，拒绝不符权重 |
| A17 | 评测批次创建第二个run异常、立即调度、响应丢失 | 无孤儿；批次及任务统一回执或补偿恢复，幂等 |
| A18 | 评测全部/部分推理失败、取消中 | 终态、失败样本与进度真实，不能假成功/假已取消 |
| A19 | 无GT、部分GT、完整GT、缺shard | 指标覆盖真实、部分可辨认；同一基准才可比较 |
| A20 | 伪GT成员、无效类别、非法坐标 | 不写入，不污染指标；返回明确错误 |
| A21 | 两窗口陈旧GT/复核；result_digest变化 | 拒绝陈旧编辑，复核绑定当前结果；旧记录保留 |
| A22 | 第二模型第N张时轮询 | 保持模型、样本、筛选、缩放，结果变化有明确提示 |
| A23 | 0.25查看阈值和0.001 AP阈值 | 画框/列表/统计一致，修改查看阈值不改变正式指标 |
| A24 | 8组合及500图，失败部分上传 | 确认限额与被拒文件，参数、任务、结果逐run可追溯 |
| A25 | 负样本批量与单图转入 | 版本预检、明确确认、历史保留、版本冲突不清新GT |
| A26 | SQLite/PG成员提交后GT失败 | 持久化pending，回执查询不冒完成，同ID恢复 |
| A27 | GT成功后回执完成失败 | 恢复完整首次清理证据，不能改写为0或吞失败 |
| A28 | 同ID并发及不同清理参数重放 | 只一份正式回执；不同身份拒绝；不重复清理新GT |
| A29 | Vue公共池断网、刷新、重进页面 | 可恢复原ID，不把pending当完成；分类、跨页选择保持 |
| A30 | 历史Train篡改snapshot、错项目task、旧继承版本 | 不返回伪可复用成员；原冻结成员、当前摘要/GT双核验 |
| A31 | 难样本同数量同标签不同坐标及Test别名 | 不伪造审核时的GT；Test保护不可绕过 |
| A32 | 转换登记空/错误job/空artifact_id/多产物缺失 | 正式deliverable未齐不完成，真实登记ID及hash一致 |
| A33 | 转换修复与退休/发布/并发重放 | 只允许可信修复，围栏与发布一致，实机/数值验证状态独立 |
| A34 | 新评测页面及迁移组件的视觉、键盘及缩放 | 同环境旧版对照或确认新设计；公共控件、毛玻璃、焦点/浮层不遮挡；真实截图与trace |

## R15.7 收口判断与下一批次

R15新增清册共 C01–06、M01–15、E01–24、N01–12、H01–11，合计68项（含CI重复根因、已有修复、明确差异、风险和待验，不是68个缺陷），新增34项拟执行验收。当前优先级：P0修Agent远程结果归档；独立评测样本权威与真实hash、评测指标覆盖及分页/导出、GT/复核身份；负样本恢复前端接线与回执故障；随后统一母模型候选/迁移计划正式Owner及参数、原生评测工作台和原资产管理、历史Train、交付证据。R14负样本版本确认/持久化pending已部分修复，R13映射已部分接入，不重做。用户要求仍为旧版业务及交互基线、局部优化、毛玻璃和全控件精确验收。保持业务正确性优先，视觉专项未完成。当前不予最终验收，未改代码、未部署；本轮为真实远端源码审计和CI日志+三个小型表达式反例，不是全站运行验收，也不是已完成112个文件逐行检查。尚未完全审计新增转换审计模块、完整在线反馈服务及所有历史UI/UX实际状态。无依据不得给完成率，不生成开发提示词。

---

# 历史累计原文（R14 及此前，原文完整保留）

# 畅联云算法训练平台｜Vue UI / UX 全量独立审计总报告 R14

**2026-12-09 UTC+8｜母模型续审、公共负样本及历史素材新增合同｜不予最终验收**

## R14.0 证据纪律、变更及 CI

固定 SHA `5dfe68f49a2c6d697f216739064b131eeb63cf31`；PR #18 Open Draft。相对 R13 `64ebd91ec6ed8f0f95fce4c9541c46993f842136` ahead 9，42 文件变更，`frontend/src/` 0 文件变更。源码链接前缀 https://github.com/jorsamj/aixunlianpingtai/blob/5dfe68f49a2c6d697f216739064b131eeb63cf31/ 。本文使用固定 SHA 的真实 GitHub connector 源码与日志，不将外部资料当作平台实现证据。R13 原文逐字保留，旧 SHA 的状态不替代新 SHA。

首次查询 Push 18：4 success、3 failure、3 in progress、8 queued；PR 21：3 in progress、18 queued。收尾再次查询 HEAD 未变：Push 18：6 success、3 failure、5 in progress、4 queued；PR 22：8 success、1 failure、4 in progress、9 queued。合计40次运行，14成功、4失败、9进行中、13排队。run 数量不是去重测试数。PR 新出现 Storage Cache Governance 48125478733 failure，尚未读取其具体失败 job 日志，不认定为第四个不同根因。

| Run / Job | 失败证据 | 判断 |
|---|---|---|
| 48125462956 / 147687127011 | Synthetic heavy-report read bounds；tests/performance/test_negative_pool_algorithm_queries.py:63，scope_kind 实际 project / 预期 requested_labels | C；公共池新合同明确变更，需检查调用方、性能约束和兼容入口后再更新断言 |
| 48125462918 / 147687126880 | tests/api/test_v19_label_mapping.py:759 test_v19_confirmed_folders_bind_real_sources_and_recover_only_pool_association；retry 后 pending=1 / 预期0，187 pass | C；ZIP 归类恢复链路回归，不直接取消冲突保护 |
| 48125462869 / 147687127042 | storage-source-postgres，U3 P0 shadow contracts；NegativePoolAnnotationConflict，56 pass、1 fail；后续拒绝跳过合同 step 失败 | C；真实 PostgreSQL workflow 失败，不能只验证 SQLite |
| 48125478733 | PR Storage Cache Governance failure | C/U；未读 job 日志，根因未确认 |

本轮 D=源码确认差异，R=源码风险/合同不一致，P=承接或保护，X=历史结论更新，U=缺少运行证据，S=设计建议，C=CI 失败。P0/P1 是建议整改等级，不代表已确认生产事故。本轮未运行真实 PostgreSQL 故障注入、未执行前后端全链路、未部署。新增矩阵按根因归类，不以数量冒充完成率。

## R14.1 母模型增量审计（M01–M14）

| ID | 判定 | 最新源码证据 | 整改/验收 |
|---|---|---|---|
| M01 | X/P | static/modules/training-labels.js:238 起保留仍合法的目标映射；空映射显式设 null，而非 delete | 修复旧版浅合并清除问题；检查切换模型、标签、训练模式、刷新后的请求 |
| M02 | P/R | static/modules/training-draft.js:253–283 仅提交完整且目标唯一的映射；未在此验证 source ID 完整唯一或源 SHA | 正式后端仍须拒绝非法映射；不将客户端过滤称为完整安全门 |
| M03 | P/R | static/app.js:5730–5805：切换无效母模型清除映射及高级配置；按验证方法、VERIFIED、trainable、public_mother_eligible 判断官方身份 | 不凭文件名识别官方；核对同名第三方和相同类数异语义 |
| M04 | P/U | tests/api/test_mother_model_preinstall.py:91–145 新增官方 identity/names/nc 投影与同名第三方测试；官方样本为 monkeypatch 摘要与合成 ZIP | 可证明合同测试设计，不能证明真实官方文件在 A800 成功训练 |
| M05 | P/U | tests/browser/training-base-mapping.spec.mjs:1–125 使用真实项目/素材/GT 创建，资源列表由 mockTrainingResources 模拟；新增319行 | 区分真实后端 GT 与模拟母模型目录；不得宣传真实 GPU 或真实 PT 全链路通过 |
| M06 | D/P1 | TrainingCreate.vue:114、376 不变，母模型选择器无 base_label_mapping、高级标签编辑等价 UI | R13 仍有效；新旧 UI 同一正式合同，禁止复制独立业务 Owner |
| M07 | R/P0候选 | app.py:6240–6298 本机目录对算法有版本清空；6382–6405 集群目录重新调用 _prepared_mother_model_rows()，未复用 prepared_models | 集群、local、legacy server 必须按同一算法基座准入投影；前端有版本时虽隐藏选择器，不能把 API 目录不一致当作已绕过正式创建 |
| M08 | R | app.py:6240 起 has_iteration_base 遍历项目全部算法；集群 ready 同时使用该布尔值 | A有可继承版本不应被显示为无版本 B 已具备可用基座；验证目标 readiness 与算法 readiness 的独立含义 |
| M09 | R | app.py:6382–6425 集群使用原始公共候选投影，未调用本机 _qualified_public_rows 的额外 invalidation marker 排除逻辑 | 构造 stale public boolean + 正式 marker；验证目录与创建一致，保留正式创建拒绝保护 |
| M10 | R | legacy server 健康缓存的 base_models 原样投影；TrainingCreate.vue 过滤 trainable===true，标签文案直接称取得公共资格 | 对缺 public_mother_eligible 或来源未证明的缓存项只显示待核验；不能凭缓存显示公共授权 |
| M11 | D/R | R13 专属 PT 冲突持续：app.py:5677–5704 有 scoped projection，但正式 local options 仅 public；当前 diff 未修此合同，测试仍保留“不显示专属”预期 | 按用户需求评审确认；本算法专属与公共分组，不串项目算法；已有版本只读继承 |
| M12 | R | TrainingCreate.vue:195–210 chooseTarget 设置 engine.base_model；load 在恢复草稿时可能保留旧 config.model；无新版母模型映射编辑 | 以实际候选 value（asset:pt_...）而非文件名选中；不在切换资源后静默保留旧 SHA/映射 |
| M13 | D/P1 | TrainingEnvironments.vue 未改；缺公共资格重核、原始类别完整详情、安装百分比、对应状态刷新 | R13 不是已修复项；不重复创建新缺陷 ID，沿用 R13 B/C/E 台账 |
| M14 | U/S | 当前 Ultralytics 官方在线文档存在 cls_remap 按类名迁移机制；仓库实际锁定版本及 A800 wheel 行为未在本轮复核 | 对大小写、非同名显式映射、80→2、同类数错序以实际版本做权重行和真实 GT 映射实验；不要直接从最新文档推断已安装版本行为 |

技术参考（外部建议而非本项目实测）：https://docs.ultralytics.com/guides/finetuning-guide 、https://docs.ultralytics.com/modes/train 、https://docs.ultralytics.com/reference/models/yolo/detect/train 。类别相同不等于语义相同；类别数量不同也不等于所有检测头参数均重建，需核对实际版本 transfer 逻辑。母模型原始 names、项目 canonical code、本次 class_id 与 output_name 分列，不允许静默重排。

## R14.2 公共负样本池：产品合同迁移（N01–N14）

新合同为项目公共负样本池，历史算法关联不再作为公共候选的排他条件。正式训练角色仍须逐任务核验；Train-only 和终身禁止进入本算法 Test 不变。删除历史管理关联不等于删除历史训练事实。清理当前 GT 是高风险显式操作，不能把它解释成普通的分类设置。

| ID | 判定 | 源码证据 | 整改/验收 |
|---|---|---|---|
| N01 | P/X | negative_pool_api.py:57–111 GET listing scope_kind='project'，effective_label_codes=[]；忽略历史 target_label 的目标过滤 | 旧测试断言变化需验证产品合同；保留性能上限 |
| N02 | R | negative_pool_api.py:113–117 /ids 仍调用 algorithm_scope；listing 不调用 | 列表与批量全选/ID 导出应同一公共范围；无效历史算法/外部 PT 不应阻断公共管理，权限另验 |
| N03 | P | negative_pool.py:282–340 与 negative_pool_postgres.py:190–220 取消其他算法关联对公共池的排斥 | 按两库验证旧 A 关联素材仍可由 B 的 Train 合法选择，GT 和 Test 资格另验 |
| N04 | P/R | SQLite:452 起、PG:361 起移出公共成员会清理历史算法管理关联，report_counts 可回传数量 | 确认旧冻结引用并不丢失其历史审计证据；检查还未消费的冻结引用如何阻断而不是静默变更 |
| N05 | D | AlgorithmNegativePool.vue:1–76 仍保留独立算法池路由和 legacy handoff；PublicNegativePool.vue:140 有算法池链接 | 既然新产品禁止新增专属池，应将旧入口收敛为只读历史管理/迁移，不直接删历史数据 |
| N06 | D/R | TrainingMaterials.vue:26–42 仍有 algorithm/project 两种负样本来源，poolOnly 且 ordinary 默认 algorithm | 对用户展示单一公共入口；旧引用兼容不得变成新任务默认来源 |
| N07 | P | TrainingMaterials.vue:26–30 明确 role=train 且非 model_evaluation 才允许池；后端 confirmed_negative_ids 增 require_zero_boxes（training_label_tasks.py:1413–1460） | 保留既有 Test 红线；不因公共池跨算法共享而放松历史排除 |
| N08 | P | negative_pool_api.py:79–100 reader_view 输出 annotation_state/has_target_boxes/target_box_count/requires_annotation_transfer | 页面可显示“历史标注冲突”；不直接把成员身份等同已确认负样本 |
| N09 | D/R P1 | PublicNegativePool.vue:10–14 PoolRow 未声明新冲突字段；execute:118 起请求无 clear_annotations，错误处理409清 journal | 无法走新的显式 GT 转入确认，不能仅补一个强制清空按钮 |
| N10 | D | static/modules/negative-pool-runtime.js:316–323 已有跨页选中及已有标注数量；367–369 已有单图清理确认 | Vue 增同等能力：预览具体素材及 GT 影响，保留历史，不自动删除 |
| N11 | D/R | static/modules/negative-pool-runtime.js:378 起负样本批量上传；公共池 Vue 仍依赖素材库选择路径 | 明确上传进度与统一素材库登记回执；新增公共池关联失败不得丢失上传身份 |
| N12 | P/R | negative_pool.py:605 起 category_ids OR、未分类无 link、日期范围等；Vue 当前 q 仅单 category/review | 补齐新旧筛选等价性；多分类/未分类/加入时间不是检测类别 |
| N13 | R | negative_pool_api.py:154–184 positive 允许空 label_codes（待标注）；negative 可无分类，但不能带目标 code | 核验普通上传/ZIP/负样本专用入口均可正常提交并提示非 GT；不强制编造目标标签 |
| N14 | R | negative_pool_api.py:186–189 categories/assign 无带 revision/operation 的正式协议字段 | 分类操作与转入 GT 必须分开；先验证实际调用链，再统一回执和并发冲突，不认定所有分类请求已越权 |

## R14.3 关键业务回执缺陷（T01–T10）

**核心证据：SQLite 和 PostgreSQL 的公共池转入均先提交成员及原始回执，再清理当前标注。SQLite 有生命周期锁，PG 则先读标注后进入池事务。两库恢复行为不同。以下均为源码顺序推导，不是本轮实际数据库故障注入。**

| ID | 判定 | 证据及具体风险 | 整改/验收 |
|---|---|---|---|
| T01 | R/P0候选 | negative_pool_postgres.py:300–339,425–477：读取 GT → 成员事务 → 落回执 → commit → annotation.upsert_many | 在两次提交之间断电/异常时存在成员已入池、GT 未清除的部分完成状态；采用同事务或可持久化恢复状态机 |
| T02 | R/P0候选 | PG:315–319 在操作重复时直接 return prior.result，早于清理步骤 | 同 operation_id 重放可能只返回成员回执，不能完成遗漏 GT 清理；模拟首次 commit 后故障，重放必须真正收口或明确部分完成 |
| T03 | R/P0候选 | SQLite negative_pool.py:106–149,514–569；_mutate 落回执后调用 upsert_many，重放返回 prior 后仍可能继续清理 | 与 PG 结果不等价；若重放时 GT 已更新，必须根据原确认版本与 digest 拒绝未经确认的清理 |
| T04 | R/P0候选 | SQLite:417–430、PG:248–253,276–292 回执 identity 未包含 clear_annotations | 同一 operation_id 的“不清理”和“允许清理”不能具有相同幂等身份；冻结确认语义及受影响 GT 版本，回执重放验证 |
| T05 | R/P1 | 两库均在回执写入之后向 result 增加 cleared_annotations/annotation_transfer/annotation_versions | 初次 HTTP 回执与 GET/重放持久回执可能不一致；最终事实必须正式持久化，并展示逐图失败 |
| T06 | R/P1 | negative_pool_api.py:45–48 将 ValueError 映射400；两库部分完成使用 TRANSFER_PARTIAL ValueError | 400 不应被客户端解释为整批未更改；返回结构化部分完成状态，禁止直接丢失待核验 journal |
| T07 | R/P1 | PublicNegativePool.vue:118–134 把400/409等清 journal；legacy negative-pool-runtime.js:275–313 错误批次可能写“整批未更改” | 必须保留准确的已入池/待清理/失败/已完成状态，不以 toast 取代正式回执 |
| T08 | R/P0候选 | PG:300–339 GT 在池事务前读取；真正清理使用 expected_version CAS | CAS 保护新 GT 不被静默覆盖，但部分提交仍需恢复；并发人工标注与批量转入，验证用户确认对应版本 |
| T09 | R/P1 | tests/api/test_negative_pool_public_contract.py:44–83 的 replay 未提供 operation_id；实际是再次发起操作，不覆盖持久化回执重放 | 增 SQLite/PG 同 UUID 重放、故障注入、回执丢失、GT 新版本、跨账号以及历史变更日志的正式验收 |
| T10 | R/P1 | 清理后的 annotation_scope=[] 与 confirmed_empty；源码注释明确不扩大任务目标确认范围 | 不能直接以“已清空标注”计入正式 Train 合格数量；仍须目标确认并在 PREPARE 重核 |

建议故障状态协议：RECEIVED → CONFIRMATION_VERIFIED → MEMBERSHIP_APPLIED → GT_CLEAR_PENDING → GT_CLEAR_APPLIED → VERIFIED；任何中断可按原 operation_id、冻结素材、GT revision 和内容摘要恢复。允许采用单事务实现而不引入多余状态；关键是不可把中间状态标记为最终成功。不要通过自动重新发送全新破坏性请求掩盖失败。

## R14.4 上一版本历史 Train 素材（H01–H12）

| ID | 判定 | 源码证据 | 整改/验收 |
|---|---|---|---|
| H01 | P | training_material_picker_api.py:1714–1736 新 GET /historical-train 要求 algorithm_asset_id/version_id，页大小1–100 | 历史素材从明确版本进入；无版本首次训练不可显示入口 |
| H02 | P | 1737–1773 从 version lineage/task_id 读取 Snapshot Train 列表，去重，保留顺序 | 禁止把整个项目“曾训练”当作同一继承版本的冻结 Train |
| H03 | R/P0候选 | 1754–1765：校验 snapshot_id 字符格式；只有文件内 snapshot_id 非空时才比较；未见该入口重算 Snapshot 摘要或正式 Task project/algorithm 归属 | 不能称为已验证不可变 Snapshot；使用正式 Snapshot 校验 Owner，验证缺 ID、错归属、同 ID 改内容；不自行重定义哈希规则 |
| H04 | R | 1737–1746 查指定版本是否属于算法，但不检查它是否等于正式当前继承版本 | 当前新入口展示应绑定正式 base-resolution；历史浏览权限与可直接复用资格分开 |
| H05 | P/R | 1774–1790 当前项目标签目录过滤未知 code；默认 snapshot label_schema | 补测标签合并/停用、迭代新增标签、output_name 不等于 canonical code、空或部分合法目标集合 |
| H06 | P | 1813–1849 逐页检查文件状态、历史 SHA、当前 SHA、公共池成员/别名、Test 保护、当前正式 GT | 保留每个不可复用原因；复用不能修改原 Snapshot 或 GT |
| H07 | R | 1804–1810 usage query OSError/ValueError 时退为 by_image_id 空；仍可能依赖其他 Test 保护 | 检查冻结 Test 证据完整性及未知状态；无权威历史证据时不要展示“可复用”最终资格 |
| H08 | R | 1757 起每次翻页读取整份 Snapshot，建立 train_ids、hashes、label_schema；后续分页才取素材 | 20k/30k 历史数据测读取时间、内存、翻页及重复 requests；不得以页面24张推断查询有界 |
| H09 | D | static/modules/training-material-picker-runtime.js:1920–2008 新增历史素材弹窗；Vue TrainingMaterials.vue 未调用 /historical-train | Vue 恢复上一版本精确复用入口，不能用笼统 include_history 替代 |
| H10 | R | legacy:1958–1988 load 无独立页请求序列，prev/next 在请求中无 busy gate，使用可变 page 渲染 | 快速翻页或响应乱序可能显示错页；使用请求 token/AbortController，页码跟服务端响应一致 |
| H11 | R | legacy:1993–2008 自动切换 history_policy='include_history' 后 addSelected，已冻结引用要求先清除 | 提前解释策略变化，保留正/负样本及独立 Test 引用；失败不得留半更新草稿；验证超过2000时的显式上限 |
| H12 | P/U | tests/api/test_historical_train_material_api.py:1–145 三个用例覆盖 changed/pool/test/not positive、缺 Snapshot、分页；fixture 使用固定 c*64，不验证真实 Snapshot digest | 新增真实训练归档 fixture、错 Task/project/version、篡改 Snapshot、并发 GT/池修订、PG、规模；现有测试源码不能证明完整冻结合同 |

## R14.5 适度视觉及交互调整建议（V01–V08）

| ID | 设计建议 | 不可破坏的原有行为 |
|---|---|---|
| V01 | 母模型管理表列：名称/架构/类别数、归属、验证、可用性；原始 class ID、SHA、路径、验证方法放详情 | 公共资格和安全校验分列，不把节点安装当训练准入 |
| V02 | 公共资格待核验行用简洁警示和“查看原因”，详情列出受影响项目/算法/版本，修复与安全校验分按钮 | 仅按正式后端证据补齐历史摘要，禁止手工伪造摘要 |
| V03 | 首次训练选择器可搜索、按公共/本算法专属分组；显示禁用原因、类别总数与模型大小 | 已有版本只读继承，不开放历史模型任意替换 |
| V04 | 公共池页面只保留统一业务入口，旧算法关联作为历史详情 | 不修改已冻结训练事实或 Test 红线 |
| V05 | 转入确认大弹窗：选择数、含 GT 数、目标框数、当前 GT 影响；逐图查看，单独明确确认 | 不静默清 GT；确认冻结版本，关闭/取消不执行写入 |
| V06 | 批量任务状态栏区分成员已写入、待清 GT、完成、失败、未提交 | 不使用“整批未更改”掩盖部分提交，不显示虚假成功数 |
| V07 | 上一版本历史 Train 使用图片网格+粘性底部操作条、上方只读基座和 Snapshot；本页合格/选中独立计数 | 禁用不可复用图并给原因；跨页选择与排除保持；失效成员重新核验 |
| V08 | 训练标签高级配置跟随模型选择，默认折叠、稳定布局、状态变更不重绘输入光标 | 同类数映射/类数不同迁移合同不混用；不改变 GT 身份 |

## R14.6 下一阶段正式验收矩阵（尚未执行）

| 场景 | 必须证明的事实 |
|---|---|
| M-UAT-01 本机、集群、旧服务器三个资源类型 | 同一算法版本状态下候选目录、资源状态和准入一致；无版本/已有版本/未知算法分开 |
| M-UAT-02 旧公共布尔值 + 已失效 marker | 列表拒绝选择且正式创建拒绝，刷新恢复，不自动改用其他模型 |
| M-UAT-03 算法专属资产 | 上传、验证、可选、同算法成功、其他算法拒绝、有版本拒绝；统一需求后才验收 |
| M-UAT-04 官方 n/s/m 与同名第三方 | 实际 bytes、SHA、names、验证方式真实，不以名字猜资格 |
| M-UAT-05 类别映射 | 2→2 正序/反序/大小写/中英显式；80→2；同类数不匹配；切换后 stale mapping 不进入请求 |
| M-UAT-06 高级名称继承 | canonical code / output_name / class_id 从真实 PT 到训练 YAML、评测、转换清单、交付一致 |
| M-UAT-07 安装 | 节点离线/能力关闭/文件变更/回执丢失/取消竞争，状态真实 |
| N-UAT-01 公共池跨算法 | 历史关联不排斥公共管理，Train 合格与 Test 排除仍按本算法事实判定 |
| N-UAT-02 当前 GT 冲突 | 未确认时完全无修改；确认后只写新空图 revision，旧 GT 可追溯；目标确认另验 |
| N-UAT-03 SQLite/PG 中断 | 在成员提交后、GT 清理前注入错误；同 operation_id 恢复；读回执不误报完成 |
| N-UAT-04 改动确认语义重放 | clear_annotations true/false、不同 GT revision、素材范围变化，同 ID 应冲突 |
| N-UAT-05 人工标注并发 | 新 GT 不被旧确认静默清空；部分完成须展示并可安全重新确认 |
| N-UAT-06 200/201、分页、批次停止 | 明确上限、跨页选择、剩余数，已提交批次保留；不可盲重发未知结果 |
| N-UAT-07 ZIP 归类重试 | 对本次真实 CI 失败用例修复后重新执行；保留原图、原正式 GT、文件夹用途与回执 |
| N-UAT-08 公共列表/IDs | 同条件返回相同成员；不依赖无关算法 report/最新外部 PT；权限/规模真实验证 |
| N-UAT-09 旧算法负样本引用 | 未消费冻结引用的资格复核、历史已消费记录保持；不能静默改引用成员 |
| H-UAT-01 Snapshot 身份 | 正常/缺失/篡改/同 ID 不同内容/跨项目跨算法 Task 拒绝，正式摘要 Owner 一致 |
| H-UAT-02 版本切换与回退 | 当前继承基座变化立即撤销旧选择、提示重核，不偷偷替换版本 |
| H-UAT-03 Test保护 | 当前算法终身排除、内容别名、冻结 Test、未知历史全覆盖；正式 PREPARE 二次验证 |
| H-UAT-04 20k/30k | 同一份历史 Snapshot 分页、快速乱序、刷新、跨页选择、参考冻结与排除；记录请求/内存/延迟 |
| H-UAT-05 标签治理及草稿 | 合并/停用/新增标签、正式 GT 修订、pool membership 变化、加入失败不污染其他选择 |
| UI-UAT-01 双入口对照 | 1440/1920及窄窗口；按钮、表单、弹窗、浮层、滚动、焦点、异常及恢复逐状态留证 |

## R14.7 结论及限制

本轮共58条分项（14+14+10+12+8），其中包含历史复核、已承接功能、源码差异、风险和设计建议，不是58个缺陷。新增22项验收场景为待执行。旧版增加功能不代表独立 Vue 已接入，测试源码存在不代表真实 GPU/现场验收。未修改任何仓库文件、未部署、未执行生产操作，未完整核对本轮 online_feedback/evaluation/hard_sample 新变更，未新增全站浏览器截图。CI仍有失败，母模型与新增公共池、历史 Train 合同未闭合，故不予验收。不生成开发提示词，先保留并补齐独立审计证据。

# 历史累计原文（R13及此前，完整保留）

# 畅联云算法训练平台｜Vue UI / UX 全量独立审计总报告 R13

**2026-12-08（UTC+8）｜母模型专项｜不予最终 UI/UX 验收。**

本轮聚焦母模型全生命周期；对 R12 后新增正式模型来源、标签合同与训练准入作增量核验，并保留全部 R1–R12 历史证据。只读审计，不修改仓库、不部署、不接触真实 GPU、OSS、新畅联或生产数据。优化属于建议，非用户授权的生产代码变更。

## R13.0 证据与范围

- 固定 SHA `64ebd91ec6ed8f0f95fce4c9541c46993f842136`；PR #18 Open Draft；相对 R12 `bae8f8138f1d0aa725fd6a20881c6c788c934359` ahead 26、behind 0。Git tree 查询未截断。
- 源码固定链接前缀：https://github.com/jorsamj/aixunlianpingtai/blob/64ebd91ec6ed8f0f95fce4c9541c46993f842136/ 。对照路径以下均相对仓库根目录。以固定提交为准，不用公开搜索替代已连接仓库证据。
- CI 查询返回 Push 6 SUCCESS；PR 22 SUCCESS，未返回失败、进行中或跳过。仅指当前 SHA 两类 workflow runs 快照，不代表所有历史工作流或所有功能独立验收。Frontend Runtime Stabilization：48066423797；Remote Training Runtime：48066423003（push）、48066440556（PR）；Training Input Integrity：48066422871（push）、48066441229（PR）。R12 旧失败不能再写成当前失败。
- 本轮证据包括实际读取的正式 Owner、路由、组件、旧版动态渲染代码、需求文档和测试源码；没有启动浏览器双端对照、没有重新运行整个 CI、没有取得所有 CI job 的逐项日志。测试源码的存在不等于该测试在该 SHA 已独立执行成功。
- D=源码确认的差异；P=源码承接/保护；R=风险或前后端合同不一致待实际运行验证；X=历史结论更新；U=证据不足；S=设计建议；F=隔离函数反例。严重性是整改建议，不等同已确认生产事故。每条编号描述一个审计面，不代表一个独立缺陷。
- 最新正式需求文档 `docs/architecture/PRODUCT_REQUIREMENTS_AND_CURRENT_STATE.md:43–44,71–75,89–115,138–154,301–325`：无版本算法可使用合格公共母模型；有版本强制继承；高级标签配置可选且不改变 GT；生产来源、发布关系、文件完整性、安全资格分离。文档中若干 CI_PENDING/生产待验属于历史记录，不能覆盖当前 CI 查询。用户此前要求无版本的新畅联算法能够登记并选择该算法自己的专属 PT；仓库当前候选目录另有明确的“只提供公共母模型”测试预期。此处保留为产品合同待统一，不擅自更改。

## R13.1 母模型产品对象、状态与不变量

| 业务对象 | 定义 | 正式 Owner / 证据 | 红线 |
|---|---|---|---|
| 公共母模型 | 官方或用户上传/本机登记，通过独立公共资格与安全验证 | mother_model_assets.py:474–593,944–1240,1487–1493 | 不能由其他算法的正式训练产物或外部业务 PT 改名而获得资格 |
| 算法专属上传 PT | 无版本新畅联算法的 project_id+algorithm_id 独占上传身份 | runtime_catalog_service.py:215–395；app.py:5558–5626,5677–5704 | 不能串算法、串项目或转公共资格；已有版本不能继续上传替代基座 |
| 已有正式版本 PT | 版本、权重、SHA、训练血缘及正式继承关系 | training_create_service.py:64–162,214–232；model_provenance.py | 本地遵守正式当前版本；外部最新有效业务 PT 不得静默降级；正式回退规则独立保留 |
| 发现候选文件 | 扫描报告中的物理文件身份 | mother_model_inventory.py:62–88,88–241；runtime_catalog_service.py:410–469 | 不代表已登记或可训练；不直接反序列化候选 |
| 节点副本 | 已安装/上报的特定节点文件 | node_agent_model_install_runtime.py:73–158；runtime_catalog_service.py:527–606 | 节点文件存在不代表公共资格，也不代表所有节点均可使用 |
| 模型输出类别合同 | class_id → canonical code → output_name | training_label_tasks.py；model_metadata.py:52–96 | 不改变项目 GT；不允许未经证明的检测头重排 |

状态须分成六轴：①文件身份（未发现/存在/缺失/不可读/已变化）；②安全校验（UNVERIFIED/CHECKING/VERIFIED/INVALID/INCOMPATIBLE/SANDBOX_UNAVAILABLE/FAILED/INTERRUPTED）；③使用授权（公共合格/来源待核/业务 PT 冲突/算法专属）；④任务类型兼容；⑤训练环境/节点可用；⑥训练基座绑定。每一轴证据分别显示，不能以一个绿色“可用”替代其余五轴。公开 PT 的可信范围是平台业务规则，不代表法律版权许可证明。

## R13.2 关键需求冲突与正式准入（A01–A10）

| ID | 判定 | 证据 / 差异 | 整改及验收 |
|---|---|---|---|
| A01 | P | app.py:5558–5626：非登记绝对路径、未验证资产、SHA 变化均拒绝；只允许合格公共或本算法合法专属 PT | 保持后端 fail-closed；不得以修改前端过滤替代真实校验 |
| A02 | D/R P0候选 | runtime_catalog_service.py:215–395 支持专属上传；app.py:5677–5704 具备专属候选投影；但 app.py:6240–6298 无版本外部算法分支仍取公共列表，测试 test_mother_model_preinstall.py:172–223 明确期望不出现 algorithm_upload | 产品规则统一：公共与本算法专属分组；若保留此前专属可选需求，必须同步修改正式目录、准入、测试；不能只改 Vue |
| A03 | D P1 | TrainingCreate.vue:114,376 过滤 algorithm_upload，且文案声明只展示公共母模型 | 若 A02 确定保留专属可选，支持同项目同算法专属候选；明确公共/专属身份，不显示他算法资产 |
| A04 | D/R P1 | TrainingEnvironments.vue:185–205 只 append file；runtime_catalog_api.py:83–91 支持 project_id/algorithm_id Form；所查 SPA 母模型与首次训练入口没有对应专属上传操作 | 专属上传由无版本新畅联算法上下文触发；不从通用公共上传误登记，不改变其他算法公共列表 |
| A05 | P | runtime_catalog_service.py:367–395 明确限制新畅联无版本；本地首次训练专属上传拒绝 | 覆盖本地/外部、零版本/有版本四象限；后端 scope 不可伪造 |
| A06 | P | training_create_service.py:64–162,214–232 已有版本不冻结公共母模型，外部最新不可用不降级 | UI 保持继承只读；阻断后链接到确切版本、PT 下载/安全核验 |
| A07 | R P0候选 | 本地 training_create_service.py:131–160 allowed 包含 reference_version_id 与 effective；最后返回正式 pointer 或 effective，需核对请求其它 allowed 项是否被静默纠正；不证明可任意选择历史版本 | 对正式回退、current 与 latest 分离、requested 非 current 场景做真实请求身份验收；返回必须与确认页一致 |
| A08 | R P1 | app.py:6240–6257 资源 ready 辅助判断扫描项目级其他算法 current，非本次算法单一事实；6383–6406 scheduler 也用项目级 has_iteration_base | 资源可用与当前算法基座资格分别展示；不可用算法不能借他算法存在使创建按钮误导 |
| A09 | R P1 | app.py:6390 调度器分支直接用 _prepared_mother_model_rows()，而本机分支使用按算法过滤的 _qualified_public_rows()；需验证同一算法切换资源后候选一致性 | 本机/集群/legacy server 各自正式目录都满足相同公共资格及版本边界；不得只靠 UI 隐藏 |
| A10 | U | 真实生产用户要求与最新 PR-07 文档、测试之间的最终产品裁决未提供；不能仅凭开发文档推翻用户需求 | 默认保留用户既有需求作为缺口；公共首训与专属首训边界待统一评审；不擅自改变安全红线 |

## R13.3 资产管理页面逐区域、逐字段审计（B01–B20）

旧版：`static/modules/resource-discovery.js:216–266`，上传、校验、公共重核、安装事件 `:452–543`。Vue：`frontend/src/app/TrainingEnvironments.vue:21–110,160–211,214–315`。旧版也有语义不足，不能机械复制。

| ID | 对象 | 判定 | 证据与产品整改 |
|---|---|---|---|
| B01 | 入口层级 | D/S | Vue 将训练环境、资产、扫描、节点、安装任务连续纵向堆放；旧版有专门母模型管理区。建议同一页面分“母模型资产 / 本机扫描 / 节点与安装”子 Tab；训练环境单独保留原入口；不增加跨页负担 |
| B02 | 页面项目提示 | R | Vue header 显示项目 ID；资产接口不含 project 参数且公共列表实际为平台全局。需区分全平台公共资产、当前项目专属资产及可见权限，不能让用户误认该列表属于当前项目 |
| B03 | 上传按钮 | D/S | 旧版隐藏 file input + 主按钮；Vue 260 原生 file input。恢复统一按钮样式和文件选择交互、明确上传不是训练 |
| B04 | 文件限制 | D/R | runtime_catalog_service.py:224–254 仅 ASCII 指定文件名规则、.pt、最小1024字节、最大1GiB；Vue 189 只验后缀。上传前提示实际限制；后端仍权威 |
| B05 | 上传进度 | R | Vue 190–205 只有 uploading 禁用，无逐字节进度与取消；建议可确定进度才显示百分比，否则不定进度；未知回执不得自动重传 |
| B06 | 复用提示 | P | Vue 校验 ok/asset_id/SHA/reused/status，能提示同内容复用；保留同名不同摘要拒绝 |
| B07 | 待公共资格上传回执 | D P1 | 后端返回 pending_public/public_mother_code/detail/unproven_versions（runtime_catalog_service.py:352–360）；Vue 上传响应类型未承接，旧版 459 有待核验提示。应显示“文件已登记，公共资格待核验”，不让用户误以为失败需再上传 |
| B08 | VERIFIED 提示 | D/R P1 | Vue 202 以 VERIFIED 推断官方摘要固定权重可直接引用；第三方重复上传已校验也可能返回 VERIFIED，且公共资格可能未通过。应依据 verification_method、public_mother_eligible、local_usage 分开说明 |
| B09 | 资产身份 | P | Vue 展示名称、asset_id、SHA 截断、大小；保持完整 SHA tooltip；建议详情可复制，不显示无授权绝对路径 |
| B10 | 公共资格列 | D P1 | 旧版 223–242；Vue 21–27,267–273 无 public_mother_eligible 显式列。恢复独立资格列、待核/不具备/专属/公共有效 |
| B11 | 资格具体原因 | D P1 | 旧版 publicBlock；Vue 只展示 validation_error。需呈现 public_mother_code/detail，分开安全校验错误与来源冲突 |
| B12 | 历史证据清单 | D P1 | 旧版显示前三项历史阻断；后端最多20条 unproven_versions。Vue 无明细与入口。建议专门抽屉列出项目、算法、版本、权重、原因和核对结果；截断需标识 |
| B13 | 重新核对 | D P1 | runtime_catalog_api.py:152–155、service:634–705；旧版 495 POST public-eligibility?backfill=true；Vue 无等价操作。恢复“重新核对资格”（默认不回填）与授权确认后的“补齐历史摘要并重新核对”；禁止前端直接修改资格 |
| B14 | 原始类别预览 | D P1 | 旧版 225–226 展示前8类 ID/names 及总数；Vue 资产表没有。至少展示类别数、前若干项，展开详情完整 class_id/name；明确未知不是0类 |
| B15 | 框架/任务类型 | D | 旧版 244；Vue 仅格式 .pt。恢复 framework/task/nc/verification_method；检测模型与其他任务类型区分 |
| B16 | 来源显示 | D/S | Vue 269 raw source；旧版也未完整区分专属。统一“官方可信摘要/本机登记/用户上传/算法专属”并保留原始代码详情；不要凭名称推断官方 |
| B17 | 本机使用状态 | D/R P1 | local_asset_status 300–322 只看文件与安全校验和环境，不看公共资格；Vue 271 直接显示本机可用，旧版 236–240 结合公共资格覆盖。应并列“本机文件/环境可用”和“业务训练资格”，后者必须有 scope 依据 |
| B18 | 安全校验按钮 | D/R | Vue 273 仅验证请求期间禁用，后台 CHECKING 可再次点击；后端 lock 幂等。旧版 244 CHECKING 禁用。恢复检查中状态，不错误承诺即时结束；不强制等待禁止离页 |
| B19 | 自动轮询 | D P1 | 旧版 482–487 最多40次、1100ms、离页停；Vue 160–184 仅重读一次及手动刷新。恢复可见页、活动任务、退避、离页中止的有限轮询；不可复制旧版网络异常直接停止后无恢复提示的不足 |
| B20 | 校验环境可用性 | D/R | API 返回 verification_environment；旧版 216 明确官方可信哈希与自定义沙箱差异。Vue 已读 assets 响应但所查资产模板无对应提示。应显示可读诊断，并保留显式训练环境探测，不入页自动执行重型探测 |

## R13.4 公共资格与权重来源治理（C01–C12）

| ID | 判定 | 核对结果 | 后续验证或建议 |
|---|---|---|---|
| C01 | P | mother_model_assets.py:944–1240 将安全与公共资格分开；正式训练产物及外部业务 PT SHA 冲突拒绝 | 不放开全局使用资格；同内容改名、复制文件仍拒绝 |
| C02 | P | runtime_catalog_service.py:273–359 对未知来源的公共上传允许 pending 保留，不直接授予资格 | 上传成功≠资格成功；刷新后应保持资产 ID 及待核验态 |
| C03 | P | mother_model_assets.py:474–593 身份锁防同 SHA 公共/专属互相改绑 | 同内容同 scope 幂等；跨 scope、公共↔专属冲突测试保留 |
| C04 | P | 634–705 重核接口可选择 backfill，最多对20个未证版本尝试从真实证据补齐，锁内复核 | 前端展示影响范围、成功/失败、仍待核验；权限与审计日志单独核验；非管理员不暴露写操作 |
| C05 | R P1 | 公共资格重核可能读取大量版本及文件，上传流程也可能执行历史身份查询；未测真实规模耗时 | 使用真实大型隔离库/受限夹具验证，展示明确正在核验；不能改成全局绕过 |
| C06 | P | model_provenance.py 提供 local_training/external_import/unknown 独立来源 Owner；母模型资格与训练基座引用 is_external_version | 外部算法已发布的本地训练版本，不可简单按算法来源当作外部 PT；同步不得覆盖生产来源 |
| C07 | R P1 | TrainingCreate.vue:66,89–107,373,376 继承卡片依据算法来源 externalAlgorithm 选择模型文件、PT状态与提示；最新正式模型来源和算法来源可能不同 | 对已发布本地训练版本、真正外部导入版本分别显示来源与发布；不以算法来源猜权重物理来源 |
| C08 | P | 版本快照/ModelArtifact/实际文件身份补齐；不通过虚构摘要解锁；未知历史身份保持 fail-closed | 沿用原正式 Owner 与证据；生产修复必须经审批，不在审计中执行 |
| C09 | R | _pending_mother_asset_rows 470–488 排除 VERIFIED，只列安全未验证或物理文件异常；公共资格待核且 VERIFIED 不属于该列表 | 另设“公共资格待核验”筛选，避免用户以为已登记待校验为空即全部可训练 |
| C10 | R | 旧版 publicBlock 对所有非公共且有 code 的记录都显示重核按钮；专属/明确冲突并非可通过回填转公共 | 仅 UNPROVEN 或可重核情况展示合适动作；已明确冲突/专属提供原因与正确业务入口 |
| C11 | P/R | verify_registered_asset:1773–1861 哈希前后核对、文件快照、锁、沙箱与公共资格独立回写；CHECKING 后后台 daemon 执行 | 进程重启时 INTERRUPTED 可恢复；必须验证离页后后台真实持续、刷新不变身份 |
| C12 | U | 生产历史缺少摘要、用户此前上传阻断、实际 A800/第三方 PT 状态无法从本轮仓库确认 | 不宣称当前生产问题已解决；用隔离复现和正式受控 UAT 证明 |

## R13.5 本机扫描、批量登记和批量校验（D01–D14）

| ID | 控件/链路 | 判定 | 证据与整改 |
|---|---|---|---|
| D01 | 扫描授权目录 | P | MotherModelScan.vue:168–185,198–201；inventory:62–88；仅显式扫描，默认目录由后端决定。保留根目录限制 |
| D02 | 扫描路径提示 | S | 文案仅“已配置的导入目录”。建议展示允许根目录只读列表/授权边界，不允许浏览任意系统目录 |
| D03 | 旧版扫描弹窗 → Vue 行内区域 | D/S | legacy resource-discovery.js:596–658；Vue 196–265。可使用大扫描抽屉或子 Tab，避免长页面内嵌全部业务；不要把批量工具塞小弹窗 |
| D04 | 候选与待校验切换 | P | Vue switchCandidates 重置筛选和选择，避免跨业务误提交；保留 |
| D05 | 文件路径区别 | D/R | Vue 候选表 234–235 只显示名称/大小；同名不同目录容易混淆。旧版管理端快捷登记展示路径。展示授权相对路径、mtime/身份摘要等后端真实字段；不能猜路径 |
| D06 | 批量选择 | P | Set + filtered 排除集合支持选择本页、筛选结果、清除；不得降级为仅当前页 |
| D07 | 跨页精确计数 | D/R | Vue 251 只显示“筛选结果，排除N项”，未显示预计总选中数；应提供 total−排除的服务端权威数量，并明确最多64项限制 |
| D08 | 最大批量64 | R P1 | service 516–520 限定1–64；Vue 248–258 允许全选且未见限制提示/分批预览。超过64应在提交前解释、按用户确认分批，不能后台自行扩权 |
| D09 | 扫描任务恢复 | R | Vue 29–46 sessionStorage 两个全局 key 未含 actor/project；服务端任务可能系统级，但会话隔离与存储禁用需验；未证明越权 | 
| D10 | 操作幂等 | P/R | Vue 135–146 按 fingerprint 创建 idempotency key，后端任务 ID+锁；key 仅内存，回执丢失后刷新可能无法复用原身份。补持久化最小请求证据及原任务核验，不盲重放 |
| D11 | 操作进度 | D/R | Vue 263–264 手动刷新及聚合计数；无活动任务自动轮询、逐项失败清单；建议有界轮询、失败明细和可核验原操作身份 |
| D12 | 已登记待校验筛选 | D/R | 217–225 缺 INCOMPATIBLE、SANDBOX_UNAVAILABLE、CHECKING 等独立选项；全部仍可看。完整状态字典与可执行动作矩阵，CHECKING 避免重复校验 |
| D13 | 所有状态区分 | P/S | 已展示 diagnostics/skipped_entries；建议明示 truncated、扫描范围、完成/部分成功、文件读取失败，不把“0”与“未查”混同 |
| D14 | 已发现快捷登记 | D | 旧版 255–262,559 对管理端已发现 .pt 提供单行登记，Vue 仅查到扫描任务批量登记；恢复等价快捷路径且必须复用正式 Owner，不绕过安全/归属 |

## R13.6 节点分发、安装、取消与回执（E01–E14）

| ID | 判定 | 证据 / 差异 | 整改与验证 |
|---|---|---|---|
| E01 | P | TrainingEnvironments.vue:50–67、runtime_catalog_service.py:527–558 分开未读取、无远程节点、Agent 离线、缺能力 | 保留具体禁用原因；用户单机 A800 不需要远端安装才能本机训练 |
| E02 | R P1 | Vue distributionStatus 先 any online，再 any install_available；若两字段来自不同节点，文字可能不准确；installTargets 同一节点 AND，实际禁用较严 | 统一以满足 AND 的节点清册给出原因，刷新后自动清理过期选择 |
| E03 | D P1 | 旧版每模型行内安装；Vue 296–299 另选模型与节点 | 建议行内“安装到节点”打开小型选择弹窗，预选当前资产；全局安装任务独立 Tab |
| E04 | D/R P1 | Vue installableAssets 60 只 VERIFIED+trainable；旧版 223–235 同时看公共资格与文件状态；后端 install API 只 _verified_mother_model_asset（会重算 SHA），没有本函数内的公共许可/作用域判断 | 先明确安装是否允许安全已验但公共待核/专属资产；旧版限制与 Vue/后端不一致属待裁决，不能直接断言泄漏；若允许专属分发需明确授权目的与训练准入隔离 |
| E05 | R | Vue 资产 selector 不看 local_usage.FILE_*，后端重新核对 SHA 拒绝 | 已知无文件/变化时禁用并指向重新校验；后端安全 gate 不变 |
| E06 | P/R | 安装端校验 Agent connection_mode/online/effective_capabilities，已有活动同资产同节点任务复用；去重只扫描最多100条活动候选且无明显同请求原子锁于该函数 | 大队列、并发同资产同节点及旧任务回执丢失需测试；不直接宣布重复任务已发生 |
| E07 | D/R | Vue 75–82 响应类型 ok/task_id 可选，未像旧版 516–519 核对存在，可能显示 undefined 受理 | 只对完整 ok/task_id/status 显示已受理；未知先查询原任务 |
| E08 | D | Vue 303–309 安装行显示 status/stage/error/回执，不显示 progress；旧版 231 显示进度 | 实际百分比、当前阶段与进度未知分开，切忌伪造百分比 |
| E09 | D | 旧版 526–536 轮询安装任务；Vue 安装提交后仅 loadInstallations 一次 | 可见且活动的任务自动刷新，错误退避，离页中止；不要刷新全站 |
| E10 | P | 取消使用 ElMessageBox，说明开始后未必撤回、最终看回执 | 保留两阶段取消；CANCEL_REQUESTED 显示正在取消，重复取消禁用或明确幂等 |
| E11 | P | node_agent_model_install_runtime.py:73–158 目标 SHA 文件名、已存在哈希核验、临时文件流式写入、fsync、大小和 SHA 验证、确认回执/lease/finalization | 不以传输完成或进度100%当作正式成功；实测异常、重试、目标冲突 |
| E12 | D | 旧版节点模型显示完整路径和诊断 path；Vue 287 仅名称/大小/未校验 | 恢复节点详情中经授权路径、扫描时间、来源、是否安装和可用资格；发现不等于安装 |
| E13 | D/S | Vue 285 用 truthy 统一在线/离线；若 backend 未提供布尔值则展示离线；状态词 raw | 三态在线/离线/未核验；本机/远程节点、安装能力分别标识 |
| E14 | P/U | 分页 next_cursor 已接线；是否可恢复任务、真实 A800 Agent 心跳及实机安装未执行 | 仅在隔离节点跑验收；禁止在生产上自动安装、启动/重启 Agent |

## R13.7 首次训练选择器、标签映射、摘要与继承（F01–F14）

| ID | 判定 | 证据与验收 |
|---|---|---|
| F01 | D | TrainingCreate.vue:114,376 下拉只显示 trainable，旧版 syncMotherModel429:5670–5710 保留已知 pending disabled 选项；但后端公共目录先过滤未授权者，不能只靠渲染解决。恢复不可用原因和管理跳转（非可选资产） |
| F02 | R P1 | Vue chooseTarget:200–201 将 config.model 默认设为 engine.base_model（字符串），候选通常 asset:pt_...；未见同步到实际合法资产的同等逻辑。旧版会自动归一合法选项。验证初始选择、同名、切换 target、恢复旧草稿；不能未经确认用其他权重替代 |
| F03 | R | Vue 114 仅 trainable===true/source 非 algorithm_upload；147–153 motherModelUnavailable 虽定义但下拉模板不调用。显式 model_status、公共资格、环境及作用域事实来自后端，避免将缺字段推断为公共 |
| F04 | D | Vue 376 选项只有名称及来源；缺类别数、架构、任务类型、SHA短摘要。恢复富选项与选中模型详情；相同文件名靠资产身份区分 |
| F05 | D P1 | TrainingCreate.vue 当前没有 base_label_mapping 编辑操作，旧版 syncMotherModel429 调 renderBaseLabelMapping429；最新后端要求同类检测头明确匹配，中文英文不自动猜语义 | 显式每个原始 ID/name 对目标 canonical code 一一映射；按正式后端预览核对；缺失/重复禁止创建 |
| F06 | D P1 | 独立 SPA 无高级 label_config 编辑区；共享 draft 具备高级字段、后端具备正式合同，不表示已接 UI | 保留旧版默认折叠，完整承接大小写、顺序、锁定、预览、恢复和错误定位 |
| F07 | X/P | 最新 training_label_tasks.py:790–870 增加严格整数以及 mother_head_locked；R12“只要有母模型 names 就一律禁止重排”已存在修补路径；需实际核对不同类别数量的 head-rebuild 合同和 caller 证据，不推断自动重排安全 |
| F08 | X/P | training_label_tasks.py:204–225 显式继承 historical output_name，修复 R12 发现继承丢失风险的对应路径。标签合并、追加类别、同名冲突仍需 end-to-end 核验 |
| F09 | P | 继承卡只读正式版本、来源、文件、类别、技术详情及算法库跳转；保留，不回退到公共母模型 |
| F10 | R | 技术详情只对部分外部字段展示；本地归档的实际选中 best/last、SHA、文件大小及 model_origin 需按最新 Owner 补充，禁止显示推测文件名 |
| F11 | R | Vue 首次训练模型变更及恢复草稿（TrainingCreate.vue:200–201,296–303）需联动清空已失效的高级标签/显式映射/预检；保留素材选择但重新确认身份，不能静默沿用旧配置 |
| F12 | R | shared validatePreparedMotherModel:53–70 可在未提供 base_models 时走 legacy standalone；正式 HTTP gate 保留。必须测试 target 缺失、字段不完整、过期草稿在进入最终确认前得到可读错误 |
| F13 | D/R | Vue 错误提示链接主要在正式基座 blocked；首次训练无公共资产文案提示去训练环境但非直接修复动作。添加准确路由及返回草稿，避免用户反复开关页面 |
| F14 | P/U | 创建时 freeze_training_mother_model 及 request_payload mother_model_asset SHA，测试源码覆盖 PREPARE 复核；本轮未执行真实训练，需确认 worker 仍消费同 SHA、role/GT 防泄漏不受影响 |

## R13.8 R12 历史严重问题修正：模型输出名与来源（G01–G05）

| ID | 状态 | 当前源码证据 | 仍需验收 |
|---|---|---|---|
| G01 | X/P | model_metadata.py:52–96 `frozen_label_identity` 独立生成 canonical、outputs，声明 label_codes 可按完整顺序匹配其中一种；frozen_weight_labels 返回 outputs。R12 的 `fire/smoke` 对 `Fire/Smoke` 直接冲突已补修 | tests/unit/test_advanced_label_metadata.py:1–39 新增同组断言；不得继续把 R12 反例写为当前已确认缺陷 |
| G02 | P | 同测试 41–77 覆盖无 output_name 兼容、转换 manifest、评测映射；版本/GT身份分离 | 真实 PT names、转换 label 文件、模型评测 canonical 映射、发布消费需生产外隔离闭环 |
| G03 | P/R | 新增 model_provenance.py、model_provenance_audit.py；当前母模型资格使用正式来源判定；最新需求文档 301–325 描述正式组合回归 | 逐项 CI job 证据、真实 A800、BM1688、真实新畅联/OSS 未独立验证；不能宣称均通过 |
| G04 | D/R | ConversionCreate.vue 在 R12 后修改，母模型相关来源文案需贯穿转换：来源、授权、发布、文件完整性四轴 | 本轮未逐项读取最新转换全部页面；保留 R12 转换审计，不宣称该模块收口 |
| G05 | R | 当前母模型原始 names 与目标类的传递不一定仅由 nc 决定；Ultralytics 新文档提及按名称重映射的新能力 | 必须锁定平台实际安装 Ultralytics 版本、参数和执行证据；不把最新官方文档能力自动等同现有 Worker 支持 |

## R13.9 产品设计方案（仅建议，不是实测效果）

### 页面信息架构

维持现有“算力与节点 / 训练环境与母模型”导航体系，不另造一个管理系统。建议在现有训练环境下形成明确的区域入口：训练运行环境、母模型资产、本机扫描、节点模型及安装任务。资产页为高频操作主区，训练运行环境维持显式检测，避免每次打开读取大模型或触发解释器探测。列表首屏提供“已登记 / 可作公共母模型 / 公共资格待核验 / 安全待校验 / 异常”统计，须来自后端或明确标注为当前结果集，不伪造全局统计。

### 母模型资产表格（推荐，而非盲目复制旧版卡片）

| 列 | 展示及交互 |
|---|---|
| 模型名称 | 主文字14px，次行架构/任务，长名称省略并支持查看完整值；ID 在详情 |
| 类别 | 2 类 / 80 类 / 未核验；展示 0: fire、1: smoke 及展开详情；不同模型不猜同类顺序 |
| 归属 | 公共 / 算法专属（项目、算法）/ 待核验；不是全部可用 |
| 安全校验 | 已验证/校验中/异常；官方固定摘要与隔离沙箱方法区分 |
| 公共资格 | 独立列；显示合格/待核/冲突/不适用；可点击具体原因 |
| 本机状态 | 文件/环境实际可用，不替代业务资格 |
| 节点 | 已核验安装数/安装中/未安装/未读取；不根据发现数量推断 |
| 操作 | 查看详情、按状态安全校验或资格核对；安装/复制/次要操作放更多菜单；危险操作须正式后端支持，不新增随意删除资产 |

上传按钮位于右上角；拖拽可作增强，但先展示文件名、大小、目标归属、禁止同名覆盖；进行中不定进度或真实进度，成功后定位原资产。对公共资格待核模型提供明确行动而非让用户找日志。母模型详情建议使用右侧抽屉，完整呈现 SHA、原始类别 ID、资格原因、来源链、节点副本；避免在列表横向堆出十余列。扫描用子 Tab 或较大抽屉；历史摘要补齐需专用确认，注明可能影响的版本及失败列表。安装选择使用 480–560px 小弹窗：当前资产只读、目标节点、状态与禁用原因，主按钮“提交安装任务”，不写“安装成功”。

### 首次训练和迭代训练界面

- 首次训练：选择权重区域内明确公共母模型（合格项）与当前算法专属 PT（若依用户需求保留该入口）；不展示其他算法 PT。搜索名称/架构、禁用项带原因。无可用项显示“前往母模型管理”并保留草稿。权重信息不另起不必要弹窗：选择器下面一行类别、任务、大小、摘要；“查看原始类别”展开。
- 新畅联无版本专属上传：在当前算法上下文展示“上传该算法专属 PT”；提交包含项目及算法 ID，上传后转安全校验状态，只有校验通过才能选择。已存在版本直接隐藏此上传入口并解释自动继承。
- 已有版本：保留只读继承卡片。区分算法归属、版本生产来源、业务版本号、实际 PT、文件状态、来源资格；可查看版本详情，不提供任意母模型下拉。外部最新 PT 未下载/未验证则明确阻断，不自动替换。
- 类别映射区：母模型原始 ID/名称和目标正式标签双栏；同类且检测头锁定时不得重排；新类数变化按正式重建证据允许配置。高级输出名称、类别顺序默认折叠；避免密集7列小字，标签编辑保留14px、列表12–13px，统一主次按钮层级。只有明确提交高级配置才冻结，不默认生成无意义字段。
- 错误呈现：公共资格、安全校验、文件状态、调度、训练合同分组，错误码置于可展开诊断。禁止用“暂无母模型”覆盖所有错误；不能因某个历史版本不明而诱导重复上传。

## R13.10 运行验收台账（拟执行，尚未实际跑）

以下是44个独立验收场景，按正式 API 与实际 SPA/Legacy 可见入口配对。每项记录 actor/project/algorithm、初始 asset SHA、请求/回执、渲染及错误、刷新/离页、最终服务端事实；涉及实际模型执行必须用隔离权重及环境。

| ID | 场景 | 验收判据 |
|---|---|---|
| U01 | 官方固定 SHA 权重 | 真实可信摘要通过，不执行未知反序列化；显示验证方法 |
| U02 | 官方同名但修改内容 | 不获得官方信任；同名覆盖拒绝 |
| U03 | 第三方 PT 安全校验 | UNVERIFIED→CHECKING→VERIFIED/真实失败；公共资格独立 |
| U04 | 不兼容模型任务类型 | 不可选择训练，具体原因可见 |
| U05 | 沙箱缺依赖/隔离不可用 | SANDBOX_UNAVAILABLE，不静默降级 |
| U06 | 文件损坏/变更/缺失 | 不可训练；重校验引导，后端哈希拒绝 |
| U07 | 断网上传未知回执 | 查询资产身份，同内容不重复；恢复明确 |
| U08 | 1GiB上限、过小、非法文件名 | 上传前提示与后端响应一致 |
| U09 | 同 SHA 改名复用 | 单资产身份；不同名不重复登记 |
| U10 | 同名不同 SHA | 不覆盖，不改变原资产 |
| U11 | 第三方公共资格 pending | 保留文件、身份、阻断原因；不能选作公共母模型 |
| U12 | pending 安全校验通过 | 不能把 VERIFIED 误当公共资格通过 |
| U13 | 历史摘要补齐成功 | 真实证据支持后恢复资格；原资产不用再上传 |
| U14 | 摘要补齐部分失败 | 未解决仍阻断，可见版本失败原因 |
| U15 | 已知外部业务 PT 改名上传 | 公共登记拒绝，不被文件名绕过 |
| U16 | 训练产物 best/last 重传 | 不能变为公共母模型 |
| U17 | 无版本本地算法 | 仅合格公共母模型 |
| U18 | 无版本新畅联算法公共首训 | 按当前仓库合同可使用公共母模型；若用户规则调整同步验收 |
| U19 | 无版本新畅联自身专属 PT | 按确认后的产品规则端到端可选；当前 API目录与UI缺口需关闭 |
| U20 | 不同项目/算法专属 PT | 不可见/不可选/提交拒绝，后端作用域检查 |
| U21 | 已有版本专属上传 | 拒绝替换，使用正式版本 |
| U22 | 本地正式回退 | 使用正式回退指针，不静默使用最新或任意旧 PT |
| U23 | 外部最新 PT 不可用 | 明确阻断，不回退其他 PT |
| U24 | 本地发布后外部历史同步 | model_origin 仍按正式证据保留；继承卡显示实际来源 |
| U25 | 首次打开资源默认模型 | 实际选中合法 asset ID；没有合法模型则不隐式选择 |
| U26 | 切换训练资源 | 不显示他算法或未授权模型；失效选择明确提示 |
| U27 | 切换算法/基座 | 清除不适用映射/高级配置与预检，不破坏正确草稿 |
| U28 | 相同两类名称大小写变化 | 项目 GT 不变，原始 ID 不变，输出名正确 |
| U29 | 中文/英文显式类别映射 | 一一映射且服务端确认，不猜语义 |
| U30 | 同类检测头错误重排 | UI提示并后端拒绝，无训练任务副作用 |
| U31 | 80类→少量目标类 | 按实际版本检测头重建/迁移合同，不强行套用80类 |
| U32 | 迭代继承并追加类别 | 原有 ID 与输出名称保留，新增类规则正确 |
| U33 | 训练产物及转换标签 | PT names/YAML/YOLO ID/元数据/转换 label 文件一致 |
| U34 | 独立评测语义映射 | canonical GT 对模型输出正确，生命周期 Test 排除红线不破坏 |
| U35 | 本机扫描无结果/受限目录 | 清楚区分空、权限、扫描错误；路径受授权限制 |
| U36 | 扫描跨页排除、64/65候选 | 精确计数、明确上限；不可无授权自动扩大 |
| U37 | 批量登记回执丢失/刷新 | 原请求身份可查，不创建重复资产或重复任务 |
| U38 | 安装节点离线/能力不足 | 禁用原因准确；单机本地训练不因此阻断 |
| U39 | 文件已核验但公共待核安装 | 按明确分发规则处理，不能以分发授予训练权限 |
| U40 | 安装到 Agent | 实际 SHA、size、lease、确认回执一致，成功后正确显示 |
| U41 | 安装中取消/重复请求 | 取消中/成功/失败如实区分；去重与回执恢复 |
| U42 | 离页、刷新、网络恢复 | 有界轮询、后台任务身份保留，不刷新丢选择 |
| U43 | 多角色/会话切换 | 权限、scope、恢复记录无串用；拒绝越权 |
| U44 | 1366×768/1920×1080/窄屏与键盘 | 选择器、弹窗、表格、长名称、禁用原因、焦点和滚动不溢出；新旧截图对比；不掩盖实际视觉缺陷 |

## R13.11 测试证据与技术参考

已读取测试清单/部分测试体：`tests/api/test_mother_model_preinstall.py`（至少包含公共/专属、并发、回填、历史摘要、不同产物身份、prepare gate等命名用例）；`tests/api/test_mother_model_registry_isolated.py`（沙箱、可信固定 SHA、修改哈希、CHECKING恢复等）；`tests/unit/test_training_base_admission.py`（首次、迭代、外部最新、指针与阻断）；`frontend/tests/native-training-environments.spec.ts` 当前看到3个命名用例：取消排队安装、真实探测目录和时间、节点无安装能力原因；`tests/frontend/native-training-create.test.mjs` 关注创建、回执、冻结、准入；`tests/unit/test_advanced_label_metadata.py` 包括 canonical/output 区分及下游合同。当前母模型前端测试源码并不能证明上述44场景均覆盖。不得为了绿灯移除真实安全测试，也不得把静态断言当运行证据。

外部依据（仅用于技术设计，不代替项目实际版本）：

- PyTorch `torch.load`：https://docs.pytorch.org/docs/stable/generated/torch.load.html ，不应直接加载不可信来源；https://docs.pytorch.org/docs/stable/notes/serialization ，weights_only 的限制及序列化安全。平台现有固定官方摘要及受保护沙箱应保留，不能只检查扩展名就加载。
- Ultralytics fine-tuning：https://docs.ultralytics.com/guides/finetuning-guide ，同类数时可能继承检测头，形状不匹配层重新初始化。按名称 remap 等能力受安装版本及参数约束，不直接假定当前 YOLO11 Worker 支持；https://docs.ultralytics.com/reference/models/yolo/detect/train 及 https://docs.ultralytics.com/usage/cfg 作为版本核对参考。
- Ultralytics dataset：https://docs.ultralytics.com/datasets/detect ，YOLO 数据集以 class index 对应 YAML names；需通过冻结合同确认 canonical GT 与模型输出名，不能通过字符串改名任意调换 class ID。

## R13.12 收口判断

本轮新增 A10+B20+C12+D14+E14+F14+G5 = 89 条编号化审计记录（包含 P/X/S/R/D/U，不是89个缺陷），44项待执行验收场景。最重要的整改是公共资格可解释且可恢复、专属 PT 的产品合同一致、母模型原始类别及显式映射完整、节点安装与训练授权独立。R12 模型元数据直接冲突已按当前源码与新增测试更新为“有修复证据，待完整链路验收”。前端 CI 当前绿色，但母模型 UI/UX 仍不通过。未取得真实双端浏览器、实际生产资产与节点状态、全量 CSS 及动效证据。未修改任何代码或实际生产环境。本轮将用户允许的视觉微调作为设计建议；专属可选需求与仓库最新公共首训目录矛盾不擅自裁决。历史审计结论仅对其对应 SHA 有效；下面完整附上 R12 与此前各轮，不应以历史红灯覆盖最新快照。

---

# 历史累计原文（R12及此前各轮，完整保留）

# 畅联云算法训练平台｜Vue UI / UX 全量独立审计总报告 R12

**2026-12-08（UTC+8）｜结论：最新前端 CI 红灯；独立 Vue SPA 不予最终验收。**

本轮从模块抽查扩展到完整 Vue SFC 清册、三种实际入口的边界、最新训练标签变更、跨层数据合同、公共交互基础设施及产品视觉微调方案。用户新增授权：觉得丑或明显降低效率的地方可以适度优化；本报告将其解释为允许在审计后的设计建议中微调，不是放开生产变更或大规模重构授权。没有修改仓库、版本、服务器或生产数据；不生成开发提示词。R11 及其所有累计内容逐字附在本文件后部，以最新章为准解释历史状态。

## R12.0 基线与证据纪律

- 仓库 `jorsamj/aixunlianpingtai`，分支 `feature/external-algorithm-publishing`，PR #18 Open Draft。
- R11 `74bd0619748f7afda888838da85f6d2444a69d5d` → R12 `bae8f8138f1d0aa725fd6a20881c6c788c934359`，ahead 2、behind 0。末次复核 HEAD 不变。
- Git tree 递归读取返回 2693 条条目，truncated=false；`frontend/src/` 179 个文件（各子目录计数相加），103 个 `.vue`：app 55、components 30、views 18。不是103个独立页面。`main.ts` 单独计1文件。所有103个 Vue SFC 已通过固定 SHA 读取；单次超量请求失败后分批读取成功。并非103个全部完成双端交互验收。
- D=直接源码差异；P=源码已承接；R=风险待运行验证；U=证据不足；N=新业务无旧等价基准；C=真实 CI；F=隔离纯函数反例；S=设计建议（非缺陷）；X=旧报告纠正。
- 除明确注明历史基线外，本章文件路径、行号均固定于 https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/ 。源码读取和 GitHub job 日志来自已连接仓库，不用公开搜索猜测私有源码。官方 Web 文档只作为控件/可访问性规范参考，不代替项目证据。
- 本轮未获得可访问双端浏览器、匹配的完整运行环境或真实交互截图。未运行全仓测试，没有验证生产发布链路，没有直接执行仓库中的 Python 模块（F01 使用复制的独立函数体）。不宣称全量验收完成；未给虚构完成百分比。

## R12.1 最新变更与 CI 根因

[比较两个基线](https://github.com/jorsamj/aixunlianpingtai/compare/74bd0619748f7afda888838da85f6d2444a69d5d...bae8f8138f1d0aa725fd6a20881c6c788c934359)

| 提交 | 变更内容 | 审计结论 |
|---|---|---|
| `69cdb5101d3d006341cc18d811a163f989069d1c` | 训练任务级高级标签合同、预检、YAML names、模型元数据及 checkpoint 类别名称 | 后端已存在新合同，但未完成版本写入及下游消费的一致性证明；见 F01 |
| `bae8f8138f1d0aa725fd6a20881c6c788c934359` | Legacy 折叠高级标签表格、排序、大小写、草稿 | 新增 UI 已有静态声明；独立 SPA 未同步；旧 UI 自身存在事件覆盖风险 |

14个变更文件：app.py、docs/architecture/AI_DEVELOPMENT_HANDOFF.md、platform_core/model_metadata.py、training_checkpoint_resume_tasks.py、training_create_api.py、training_label_tasks.py、training_tasks.py、static/app.js、static/modules/training-draft.js、training-labels.js、static/styles.css、tests/api/test_training_request.py、tests/frontend/training-draft.test.mjs、tests/unit/test_training_label_mapping.py。`frontend/src/` 零变更，不代表所有共享模块没有影响。

| 触发 | success | failure | skipped | 总数 |
|---|---:|---:|---:|---:|
| push | 28 | 1 | 1 | 30 |
| pull_request | 22 | 0 | 0 | 22 |
| 合计 | 50 | 1 | 1 | 52 |

[Frontend Runtime Stabilization 47992218505](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47992218505) 的 prepare-browser-environment 及三个 browser-navigation 分片成功，frontend job `147227077914` 失败，P1Z isolated real-entry acceptance 跳过。真实日志：Node 前端单测1870项，1869通过、1失败。失败位置 `tests/frontend/training-draft-direct-write.test.mjs:63,70–72`，测试名 `app.js visible training entrypoint owns canonical reset before rendering the modal`，断言 `canonicalWrite >= 0 && modalOpen > canonicalWrite`。原固定字符串期待 `newLabelCodes:[],priority:50`，新代码为 `newLabelCodes:[],advancedLabelConfig:[],priority:50`。源码仍显示 reset 在 modal 前；根因是断言匹配内容落后于新字段，不能因此声称运行时 reset 已坏。修复测试必须仍验证真实 canonical reset、原字段及新字段、位置先后和负例，不准放宽到无语义字符串。另一步 `Preserve offline preview assets and isolated screenshots` 因 `static/vue-catalog/` 无文件报错；当前失败流程未产出该资产，未核验重新构建能否解决。不能将其直接计为另一个独立产品缺陷。Label Normalization、Training Input Integrity、Remote Training Runtime 等查询为 success；但不能据此推导新功能全过程经过生产验证。

## R12.2 三种入口及路由所有权（不是两个主题皮肤）

| 入口 | 真实 owner | 审计原则 |
|---|---|---|
| `/` Legacy | `static/index.html` → `browser-runtime.js`、`app.js`、`main.mjs`、各 bootstrap/runtime | 最终注册/覆盖后的可达函数、DOM 和 CSS 才是旧基准。不要只看最早同名函数。 |
| Legacy 中的 Vue 嵌入 | `frontend/src/main.ts` 导出18个 mount，`static/modules/*-vue-runtime.js` 提供宿主 context | 可能只是宿主 slot 包装、代理原操作；保留安全 owner，禁止将其视觉覆盖误当独立SPA完成。 |
| `/app/#/projects/...` 独立 SPA | `frontend/src/app/main.ts` → `App.vue` 与异步 route components | 独立页面自行组合 API、草稿、路由、事件、弹窗。需要逐个验证，不能用原页面通过代替。 |

`frontend/src/app/main.ts:35–75` 直接声明39条路由，其中36个业务路径（包含同组件复用），另有根路径、legacy桥接、not-found。以下路径均以 `/projects/:projectId/` 为前缀（根和兜底除外），按原顺序建立入口编号。每条都必须覆盖直接进入、侧栏/上游进入、浏览器前进后退、项目切换、刷新、权限、未知项目和跨项目身份。

| ID | path suffix | component / route name |
|---|---|---|
| RT01 | algorithms | Algorithms / algorithms |
| RT02 | materials/negative-pool | PublicNegativePool / public-negative-pool |
| RT03 | materials/algorithm-negative-pool | AlgorithmNegativePool / algorithm-negative-pool |
| RT04 | materials | Materials / materials |
| RT05 | video-tasks | VideoTasks / video-tasks |
| RT06 | overview | Overview / overview |
| RT07 | quality | QualityCentre / quality-centre |
| RT08 | scenario-validation | ScenarioValidation / scenario-validation |
| RT09 | conversion-environment | ConversionEnvironment / conversion-environment |
| RT10 | ai-configuration | AiConfiguration / ai-configuration |
| RT11 | storage | StorageManagement / storage-management |
| RT12 | changlian-data | ChangLianData / changlian-data |
| RT13 | materials/annotate | FormalAnnotations / formal-annotation，immersive |
| RT14 | labels | Labels / labels |
| RT15 | materials/upload | MaterialUpload / material-upload |
| RT16 | materials/zip | ZipImport / material-zip-import |
| RT17 | materials/tasks | UploadTasks / upload-tasks |
| RT18 | training/tasks | TrainingTasks / training-tasks |
| RT19 | training/reports/:jobId | NativeTrainingReport / training-report |
| RT20 | algorithms/:algorithmId/versions/:versionId/report | NativeTrainingReport / version-report |
| RT21 | training/create | TrainingCreate / training-create |
| RT22 | ai/tasks | AiTasks / ai-tasks |
| RT23 | ai/create | AiCreate / ai-create |
| RT24 | ai/cleaning | NativeCleaning / native-cleaning |
| RT25 | ai/tasks/:taskId/review | AiReview / ai-review-native，immersive |
| RT26 | algorithms/:algorithmId/versions/:versionId/conversions | ConversionHistory / version-conversions |
| RT27 | algorithms/:algorithmId/versions/:versionId/delivery | ModelDeliveryNative / version-delivery-native |
| RT28 | conversions/new | ConversionCreate / conversion-create-native |
| RT29 | conversions/:jobId | ConversionDetail / conversion-detail-native |
| RT30 | nodes | ServiceNodes / service-nodes-native |
| RT31 | nodes/environments | TrainingEnvironments / training-environments-native |
| RT32 | training-presets | TrainingPresets / training-presets |
| RT33 | external-publish | ExternalPublish / external-publish-native |
| RT34 | platform-integration | PlatformIntegration / platform-integration |
| RT35 | platform-integration/migration | ExternalMigration / external-migration |
| RT36 | migration-center | MigrationCenter / migration-center |
| RT37 | legacy/:page | App.vue 实际渲染桥接卡，route render null |
| RT38 | / | 无项目占位及路由守卫 |
| RT39 | catch-all | not-found，非正常业务页 |

### 路由与跨入口新增核验事项

| ID | 证据 | 结论/验证 |
|---|---|---|
| NAV01 | static/index.html:8–25 | D 18条样式 link（实际有效样式还依赖模块导入与覆盖），Legacy专用训练、转换、AI、标签、素材、报告等样式需保留业务特征，不可以只复制公共CSS。 |
| NAV02 | frontend/src/app/main.ts:35–74，src/main.ts:42–62 | D 两个 Vue 入口对应不同 owner；`TrainingCreate`、`ConversionCreate` 同名不同文件，审计必须使用完整路径。 |
| NAV03 | App.vue:20–50,96–100 | R `route.fullPath` 仅用于 training-create，其余为 route.path；查询参数同路径变化时可能依赖 watch，需验证算法/版本/素材定位、返回URL及筛选恢复。 |
| NAV04 | App.vue:26–33 | R 项目切换以 projectLanding、previewTitle 或当前主菜单推导目标；版本详情应回合法项目入口，不能携带旧 project 的 version/task/source id。 |
| NAV05 | App.vue:66 | R 退出只对 immersive 发可取消事件；须核对非沉浸式正在编辑、写入未知态、已冻结请求的离开保护。不能直接删除会话证据。 |
| NAV06 | App.vue:71–96 与 static/index.html:41–57 | D 旧顶栏有 breadcrumb、pageDesc、version badge、全局刷新及会话状态；新版顶栏仅标题、项目、用户名、退出；具体实际可见性仍需旧生效CSS验证。不要一概把所有页面刷新替换为浏览器重载。 |
| NAV07 | navigation.ts:6–12，App.vue:75–82 | P/R 16个主菜单项（5组：2+2+4+5+3）及独立演示入口；高级开关同时控制系统与对接分组。验证展开/收起、跨路由高亮、刷新记忆和权限。 |
| NAV08 | navigation.ts:20–22，static/modules/vue-app-handoff.js:107–173 | P/R 显式 handoff URL 及回旧版 action；每个业务深链接核对 project/algorithm/version/task/action，不允许回到错误版本或旧筛选污染。 |
| NAV09 | views/TrainingCreate.vue:17–25,33–42；static/modules/training-create-vue-runtime.js:12–17 | P/R 嵌入式通过 appendChild 移动原步骤、footer，兼容新增 Legacy DOM 的可能性依赖宿主位置与生命周期；独立 SPA 不受该接线证明。需要验证插槽卸载后节点归还、监听器不重复。 |
| NAV10 | components/ControlGallery.vue | U 展示用弹窗/抽屉，不是业务入口；不把样例视觉和真实菜单验收混算。 |

## R12.3 最新高级标签配置专项：功能、交互、跨层合同

### F01（P0 阻断候选，隔离纯函数已复现）：改输出名称后正式版本元数据发生冲突

证据链：
1. `platform_core/training_label_tasks.py:845–858` 分离 `code`（项目/GT身份）、`class_id`（训练任务局部序号）、`output_name`（模型输出名），写入 effective schema 和 contract。
2. `platform_core/training_tasks.py:663–668,866–867` dataset YAML names 改用 output_name，YOLO txt 继续按 code 映射 class_id。这一分层方向正确。
3. 同文件 `3168–3177` 正式结果生成 frozen_label_codes 时仍取 code；`3233–3235,3374–3376` 将它与带 output_name 的 schema 一起落入结果/版本。
4. `platform_core/model_metadata.py:52–82` 新逻辑把 schema 的 output_name 列表与版本 label_codes 比较，相异即返回 None；`:85–88` 有 schema/codes 时不使用快照兜底；`:174–184` 无 labels 则标 CONFLICT（存在 schema/codes 时）。`external_algorithm_publish.py:2142,3664` 已调用 frozen_weight_labels，存在传播影响，但本轮没有执行转换发布全链路。

隔离复现实验：按固定 SHA 返回的源码复制 `frozen_weight_labels` 完整函数体到独立 Python 脚本；使用真实版本生产者的 code 列表构造规则构造最小字典，未导入全仓、未访问生产、未伪造训练结果。实际输出：

```text
version.label_codes = ['fire', 'smoke']
schema.output_name = ['Fire', 'Smoke']
frozen_weight_labels(version) = None
control without renamed outputs = ['fire', 'smoke']
```

因此，**至少该生产者投影和该消费者校验不相容已证实**，完整训练、转换、评测、外部发布实际错误传播仍待验收。不得直接把所有 label_codes 改成输出名称：GT、历史治理及报告仍可能依赖 canonical code。必须明确 canonical label_codes 与 model_output_names 独立、由同一冻结 schema 校验映射；分别检查正式 PT.names、转换标签文件、发布 JSON、评测预测 class_id→GT code、下一轮继承、断点续训及老版本兼容。使用合成小型任务完成结果落库及下游读模型验收，不能只验证 YAML 或模拟硬件成功。

### 新专项逐项核对（AL01–AL25）

| ID | 证据与当前事实 | 判定、影响及验收 |
|---|---|---|
| AL01 | static/app.js:5238–5261 新 `details` 默认折叠 | N/P 原始主标签选择保留，高级入口在标签之后；独立SPA没有该组件。 |
| AL02 | app/TrainingCreate.vue:376 附近只有正式GT复选框，406确认窗无映射摘要；全文件无 advancedLabelConfig 显式引用 | D/P0 独立SPA缺少新任务级映射的编辑入口、显示和确认；共享 draft 支持字段不代表 UI 已承接。 |
| AL03 | static/modules/training-draft.js:116–125,268–272，training-submit.js:248–262；app/training-api.ts:430 | P 共享草稿及 payload 支持新字段，后端消费通道存在；独立SPA可能透传恢复草稿中该字段，须防止隐式不可见配置。 |
| AL04 | static/app.js:5291–5321 用 newLabelCodes 生成行 | R/P0 迭代时只含新增标签或不选择新增标签；后端 effective 含继承类，要求完整覆盖。需从正式有效schema生成表，不以项目全标签或新增标签数组代替。 |
| AL05 | static/app.js:5350–5352 不论折叠状态，有 rows 就写入 advancedLabelConfig | R/P0 高级配置未主动启用也可能送入后端，改变默认训练行为。特别验证旧版普通首次训练、迭代新增标签、固定ZIP；默认未改时不可引入不必要阻断。 |
| AL06 | static/app.js:5388–5391 两个跟随按钮始终 disabled | D 两个按钮均未提供可用状态。应明确只在有可信母模型/上一版本合同的场景启用对应动作或显示实际锁定事实，不能做虚假可点按钮。 |
| AL07 | static/app.js:5370–5378 行 select、drag、上/下移未按继承锁定禁用 | D/R UI显示有效但后端可能因重排拒绝；按真实检测头关系锁定，首次异类数允许的重排另测。 |
| AL08 | training_label_tasks.py:638–651 区分类数不同 head rebuild；:837–844 只要 mother_original_names 非空就锁序，:1054–1057 无 relation 判断 | R/P0 疑似将不同类别数（原允许 head rebuild）也误限制为不可重排；必须实际构造已验证母模型、类别数不同并尝试改变顺序；不通过绕开同类头约束解决。 |
| AL09 | training_label_tasks.py:185–218 从 active catalog 重建 retained rows，未见 output_name 继承；:987、1052 默认非高级配置时不补 output_name | R/P0 上一版本 Fire/Smoke 的模型输出名称可能在下一轮回退为 fire/smoke；证明继承 output_name 的 owner，迁移与合并时处理语义。 |
| AL10 | training_label_tasks.py:824–836 比对 previous_schema 原始 code/id 前缀；:928–932 治理可合并旧标签 | R 历史合并、类别去重及新高级配置的前缀要求可能冲突；已有规则不得通过关闭治理或隐式类别交换绕过。 |
| AL11 | static/app.js:5375 input onchange 保存；:8383–8384 root input/change 排队刷新；:5367 body.innerHTML 全量替换 | R/P0 键入字符时刷新可能在 change 提交前销毁 input，丢失焦点或字符；复现连续输入 Fire、中文IME、光标中部编辑、按Tab、回车、点击下拉。仅能确认事件链，未实测浏览器。 |
| AL12 | static/app.js:5323–5329 save 每次重绘；:5387 preview 通过 innerHTML | R 编辑后焦点恢复、屏幕阅读器通知及选项展开不得闪烁；只更新当前行/响应式 keyed DOM，不要整表重建。 |
| AL13 | static/app.js:5405–5415 ID选择交换 occupant | P ID连续保持方向正确；UI需提示选择1会交换原占位项，而非新增重复ID；验证3类边界与撤销路径。 |
| AL14 | static/app.js:5417–5424 上下移动重新连续编号 | P 保留键盘可操作替代，首末按钮禁用；调整后焦点保持同一标签，明确新位置。 |
| AL15 | static/app.js:5426–5443 drag 全行、drop 前插、全局 advancedDragCode | R 取消拖动、拖出窗口、重复打开、跨控件拖动；dragend 清理并提供抓手和落点，不能拖动输入框就改变顺序。 |
| AL16 | static/app.js:5445–5457 title 只将首字符变大写，不降低其余字符 | D/N 文案“首字母大写”含义需明确定义：FIRE→FIRE 或 Fire。建议词首大写时仅其余字符变小写的行为明示；不可替用户改变特殊编码。 |
| AL17 | static/app.js:5331–5340 名称合法性 JS toLocaleLowerCase，后端:766–772 casefold、120字符上限 | R 前后端 Unicode 正规化、空格及上限存在潜在差异；非法值需按行标注，提交以前依服务端正式验证结果。 |
| AL18 | training_label_tasks.py:761,802 `int(raw.get('class_id'))` | F/R 数值转换允许 `int(0.9)==0`, `int(True)==1`，源码未显式拒绝 bool/非整数浮点。隔离 Python 证实转换行为，未提交真实HTTP；补 Pydantic/owner 边界负例，确保精确整数。 |
| AL19 | static/app.js:5294–5296 session key=project/algorithm/model | R 不含 actor、具体基座版本、schema revision；同浏览器切换账号或版本/映射，旧草稿不应静默恢复。不要删除待核验正式请求以清状态。 |
| AL20 | static/app.js:5302–5321 draft 空则恢复同key sessionStorage，验证仅成员和整数；training-labels.js:239 清 advancedLabelConfig | R 清空草稿后重读旧缓存可能恢复同标签集合旧名称/顺序。区分普通重新选择、重开、显式恢复默认、基座变化、标签revision变化。 |
| AL21 | static/app.js:5360–5365 母模型列只从 base_label_mapping 的 target_code/source_name 取值 | R 自动匹配或已有版本无映射时显示“—”；应取服务端冻结原始类别和证据，不应猜测模型类别。 |
| AL22 | static/app.js:5366–5377 valid 为整表级，各行同时显示有效或待修正 | S/R 无法定位哪一行名称重复/为空或序号锁定；需要行内消息、摘要、定位及键盘焦点。 |
| AL23 | static/styles.css:1998–2026 7列 table-layout:fixed，11px正文、26px输入、24px按钮；summary 默认marker移除 | S/R 右侧窄标签卡片可能挤压7列；建议折叠摘要+较宽内容区内联扩展，不新增不必要弹窗；宽度、文本溢出、点击区域实测。 |
| AL24 | app.py:7407–7425、7500附近结构/兼容 gate；测试覆盖大小写、重复名、同类母模型重排；新 UI测试仅源码 regex | P/U 有部分后端合同测试；缺少新真实DOM键入/拖动/排序/锁定/刷新及训练完成到发布消费的对等证据。必须检查精确请求体。 |
| AL25 | model_metadata.py:52–82、training_tasks.py:3168–3177、3374–3376 | F01 生产者与消费者命名语义冲突；优先级高于美化表格，不可只修前端。 |

## R12.4 公共交互、数据恢复与显示基础设施（新增深度核对）

| ID | 源码证据 | 判定与必要验收 |
|---|---|---|
| CORE01 | app/http.ts:3–8 仅 record.error、record.message、字符串 detail；code 只取顶层或 error | R/P0 FastAPI `detail:{code,message,solution}` 例如 TRAINING_LABEL_CONFIG_INVALID 可能丢失具体诊断；需验证 409/422 错误及 body，按正式错误 envelope 保留 code、message、solution，不显示泛化请求失败。 |
| CORE02 | app/http.ts:15–16 先 response.json 再处理 response.ok、401 | R 401 HTML/空 body/非法JSON 时可能先抛 SyntaxError 无登录跳转；需覆盖网络断开及写入未知态，不能把解析异常当明确拒绝。 |
| CORE03 | app/http.ts:20–34 text 日志单独 owner | P JSON 与日志读路径区分；测试401、500、空日志、大日志、取消和加载时长。 |
| CORE04 | composables/useReadScope.ts:6–13 每key取消上一读、仅存活时应用、finally 检查 controller | P 防止迟到读取覆盖；不同key相互依赖（算法→版本→详情）仍需检查共同身份和取消。 |
| CORE05 | useReadScope.ts:14 只监听 context.signal abort，未显式检测初始 aborted | R 对已取消context进入组合函数时验证不可继续读；不能把一个局部helper视为所有写入的生命周期保障。 |
| CORE06 | components/ReadOnlyFacts.vue:5 使用 shownValue，bool转是否，index key | P/R 明确0/false/null/空字符串、数组/对象、未核验与无数据区别；技术详情不能使用无语义 [object Object]。 |
| CORE07 | components/ResourceMeter.vue:4–6 无效数值/未知显示未上报，进度条宽度0但无meter role | P 不能把未上报视为利用率0；建议未知轨道用无数据样式及说明，真实0%明确展示；0/100/NaN/超范围实测。 |
| CORE08 | components/TaskStatusTag.vue:5–19 状态映射、RUNNING等 tone可能 undefined | D/R 统一文案与业务特定状态区分；禁止将 CANCEL_REQUESTED 显示为已取消，未知raw值提供中文说明与技术码。 |
| CORE09 | components/MaterialPreview.vue:15–35 imageKey含项目/图片/hash/url/retry，watch清zoom及旧解码 | P 防跨图旧框、身份错位；图片A慢、B快、hash变化、尺寸不符、404、解码失败逐项验。 |
| CORE10 | MaterialPreview.vue:25,37 过滤坐标有效性、SVG单色绿色、full才显示标签 | D/R 与旧版按类颜色、标签、框显隐对应情况逐页查；正式GT/候选/预测不得用同颜色假装同语义，保持比例与原图证据。 |
| CORE11 | MaterialPreview.vue:37 缩小/放大0.25–8、适应=1、无独立拖拽平移声明 | D/R 通用只读图预览不等于完整 Annotorious 工作台；验证鼠标滚轮、键盘缩放、滚动和复位，对原本具备交互的页面不能降级。 |
| CORE12 | MaterialPreview.vue:39–49 65vh、4:3容器、10px圆角及容器查询单位 | S/R 真实窄列、长宽比极端、浏览器缩放、行内详情下滚动和标签叠加测量；不能通过裁切图像隐藏标注。 |
| CORE13 | MaterialRename.vue:9–15,17–49 pending仅局部state；:63 可关闭 | R 未知改名回执关闭后可能不再保留 pending，需核对重开时是否读取正式现状、目标身份、幂等及旧请求延迟完成。不等同破坏原图。 |
| CORE14 | MaterialRename.vue:14 name限制与路径/控制字符、58 maxlength220 | P/R 名称编辑保留原文件说明；校验重复名、原名、空格、特殊字符和超长。 |
| CORE15 | MaterialRename.vue:62–66 使用 form 内 footer 而非 dialog slot | D/S 公共 `.el-dialog__footer` 固定布局不覆盖，窄窗口下底部可能滚动离屏；统一短表单对齐，需computed验证。 |
| CORE16 | MaterialAssignmentPanel.vue:46–49 UUID4；:85–121 原packet journaling、核验、404后重放 | P 保留请求身份及重放范围；严禁超时后新ID重发。 |
| CORE17 | MaterialAssignmentPanel.vue:72–83,156 预检回执异步；watch清estimate但无签名回查 | R 预检中目标/筛选/已选范围变化可能在晚回执写入后重新获得旧estimate；目标选项和冻结scope是否一致，必须用正式后端验证，不宣称已误操作。 |
| CORE18 | MaterialAssignmentPanel.vue:61–70 检查project、operation、task id、target | P/R 已校验部分身份；另查 request_id、选中范围精确成员、分页结果一致性；不是所有项目写入都已安全。 |
| CORE19 | MaterialAssignmentPanel.vue:147–154 损坏journal catch只展示 error | R 读取失败时是否阻断创建、提供正式核对；不允许以删除浏览器存储替代恢复。 |
| CORE20 | MaterialAssignmentPanel.vue:169 retry仅FAILED/CANCELLED；终态包含范围需对照后端 | R PARTIAL_SUCCESS是否存在可恢复剩余项、错误文案和重试资格；不得把全量重复提交当继续。 |
| CORE21 | MaterialBatchGovernance.vue:85–106 未知写入只记 'unknown'，完成核对允许原生confirm后清除 | R 恢复颗粒度低于AssignmentPanel原packet/UUID路径；未知状态必须能在任务中心证明原任务身份，不凭人工确认盲重发。保留安全锁，验证409/429/500/响应丢失。 |
| CORE22 | MaterialBatchGovernance.vue:97–98 所有4xx除408清pending（包括429）；AssignmentPanel明确排除429 | R 跨操作错误分类不一致；依据服务端拒绝合同判定，不把HTTP码一概视为未受理。 |
| CORE23 | MaterialBatchGovernance.vue:126–143 调整用途委托AssignmentPanel；ready另有预检 | P/R 两种用途不是相同操作；界面应清晰显示原/目标用途、影响成员、被排除数与任务结果，验证Test红线。 |
| CORE24 | ModelVersionDetails.vue:98–99,54–55 “重试待处理权重”实际确认文案全项目 | D/R 版本详情中的批量操作范围可超当前版本；按钮直接标“下载本项目待处理权重”，先预览范围；不可默认为当前版本操作。 |
| CORE25 | ModelVersionDetails.vue:107 只有weight.file_path且FAILED/REMOTE_CHANGED才重试 | R 权重尚未落本地导致 file_path 为空时是否应可重试，需要正式 API 字段语义证明；不直接放开未知远端文件。 |
| CORE26 | ModelVersionDetails.vue:93,124 技术及下载入口 | P/R 正式下载、评测、转换、交付不同资格；资产存储状态不可替代发布状态；classes截断前256、assets前20必须有可查全量的合法路径。 |
| CORE27 | AlgorithmRetirementDiagnostics.vue:194 确认退役 disabled | P/R 诊断抽屉本来仅预检，不是可执行删除入口；需验证真正的退役 owner及明确按钮禁用原因，不能为视觉好看直接启用危险操作。 |
| CORE28 | ConversionHardwareValidation.vue:36–39,89–104,203–245 | P/R 真实验证有原请求核验/图片hash/报告；数值验证与板端通过不能合并同一状态标签；关弹窗、切图、恢复、权限、取消以及硬件阻断均测。 |
| CORE29 | TrainingPresets.vue:79,29–65 | R 初始 draft.modes={}，模板直接读 draft.modes[row.key][stage.key]；无显式v-if配置就绪门。预设加载失败/首屏延迟/缺字段时应显示骨架或错误，不可渲染异常或默认替代正式配置。 |
| CORE30 | TrainingPresets.vue:43,95,98 | D 官方 Element Plus 要求 precision 不小于 step 小数位数；time步长0.5、precision0；weight_decay步长0.0005、precision3。修为按字段/合法值精度，实际保存结果需要验证。 |
| CORE31 | TrainingPresets.vue:58–65 资源档位每stage重复绑定 mode.resource.profile | S/R 用户可能以为首次与迭代独立，实际上同一值；应移到模式级共享设置，并明确影响范围，不能改变正式合同。 |
| CORE32 | TrainingPresets.vue:23–26,107–122 刷新/恢复默认覆盖draft；未见脏表单确认 | R 编辑后刷新/离开/切换项目可能丢弃修改；恢复默认应预览影响，保存前可以撤销。 |
| CORE33 | TrainingPresets.vue:24 reset 未因saving禁用，:23 refresh未因saving禁用；:124无saving重入guard | R 保存同时刷新/恢复默认存在覆盖风险，验证迟到响应、请求去重与revision冲突；按正式CAS处理。 |
| CORE34 | TrainingPresets.vue:12 canEdit初始false显示只读 | S/R 未读取权限不能宣称无权限；先加载骨架，真实只读再显示原因及角色。 |

## R12.5 整站 Vue 源码清册（103项，分层而非冒充运行验收）

使用固定 SHA 批量读取每个 SFC 文本，正则提取 `<el-button` 和 `<button`（列中 a+b 为分别声明数量，0+N表示原生按钮），`<el-dialog`、`<el-drawer`，并检查静态事件表达式和部分导入/委托关系。源码行数按 split newline 计，包含末尾空行、script/style等，不能当作有效代码量。标签计数可能包含注释、未到达分支；动态 component、v-for 展开、插槽、第三方组件内部交互、JS构造HTML、链接、下拉菜单、键盘、图表事件未合入按钮数。**零按钮声明不意味着无功能**，必须追到委托 owner。以下操作摘要是本轮从模板/事件中提取的审计起点，不是每个 handler 全部逻辑已验收，也不是独立问题数。每个组件的旧版有效对应、条件状态、DOM、样式、截图、真实API结果仍需补全。历史 R1–R11 记录可关联，但不得用历史截图替代新SHA。

### 独立 SPA 页面/子组件（55项，15292行，按钮586，Dialog 33，Drawer 4）

| 清册ID | 文件（frontend/src/app/） | 行数 | 按钮 | Dialog | Drawer | 操作/待核验入口摘要 |
|---|---|---:|---:|---:|---:|---|
| APP-01 | [AiConfiguration.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/AiConfiguration.vue) | 452 | 13 | 2 | 0 | 模型刷新、增编、测试诊断、启停、删除、提供商、凭据、人员/宿舍示例、描述增删、保存取消 |
| APP-02 | [AiCreate.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/AiCreate.vue) | 429 | 18 | 1 | 0 | 素材选择/冻结/清空/翻页、参考图、模型模板、Prompt渲染、预检、原请求核验、创建 |
| APP-03 | [AiModelDiagnostics.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/AiModelDiagnostics.vue) | 204 | 4 | 0 | 0 | 连接协议测试、容量证据、样本选择、坐标测试及人工确认 |
| APP-04 | [AiPromptSettings.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/AiPromptSettings.vue) | 170 | 7 | 1 | 0 | 新增编辑删除、重试、渲染预览、保存取消 |
| APP-05 | [AiReview.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/AiReview.vue) | 657 | 46+7 | 2 | 0 | 审核筛选、网格列表、批量冻结、歧义、转移、正式GT复核、回执恢复、封存重试、详情及分页 |
| APP-06 | [AiTasks.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/AiTasks.vue) | 267 | 19 | 1 | 0 | 查询刷新、详情、进审核、分页、取消重试、恢复审核、失败图片定位和重试 |
| APP-07 | [AlgorithmNegativePool.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/AlgorithmNegativePool.vue) | 76 | 0 | 0 | 0 | 路由链接及委托 NegativePool；不等于无业务控件 |
| APP-08 | [Algorithms.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/Algorithms.vue) | 649 | 21+1 | 0 | 2 | 算法搜索筛选、训练资格、展开、报告、编辑、版本历史/回退/删除、预检、备注、重试清理、分页 |
| APP-09 | [App.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/App.vue) | 104 | 2+2 | 0 | 0 | 项目切换、侧栏高级展开/收起、导航、退出、旧版跳转 |
| APP-10 | [ChangLianData.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/ChangLianData.vue) | 245 | 8 | 1 | 0 | 产品版本权重查询、详情刷新、字段及证据复制 |
| APP-11 | [ConversionCreate.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/ConversionCreate.vue) | 500 | 6 | 0 | 0 | 返回/关闭、精度、高级参数、目标解析、原请求核验/重试、提交 |
| APP-12 | [ConversionDetail.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/ConversionDetail.vue) | 470 | 14+1 | 2 | 0 | 刷新停止、数值验证选文件、回执核验重放、历史结果、日志、确认取消 |
| APP-13 | [ConversionEnvironment.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/ConversionEnvironment.vue) | 244 | 8 | 0 | 0 | 刷新本地探测、资源增编删、能力检查与完整验证、委托编辑器 |
| APP-14 | [ConversionHistory.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/ConversionHistory.vue) | 38 | 0 | 0 | 0 | 委托 views/ConversionHistory；检查委托回调与真实上下文 |
| APP-15 | [EvaluationSamplePreview.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/EvaluationSamplePreview.vue) | 82 | 0 | 0 | 0 | 2个input、样例渲染及交互；事件提取未命中不代表无行为 |
| APP-16 | [EvaluationSampleReview.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/EvaluationSampleReview.vue) | 92 | 2 | 1 | 0 | 读取及保存人工复核、选择结论、备注、关闭 |
| APP-17 | [ExternalMigration.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/ExternalMigration.vue) | 190 | 6 | 0 | 0 | 加载、预检、启动迁移、刷新、取消、重试 |
| APP-18 | [ExternalPublish.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/ExternalPublish.vue) | 290 | 8 | 0 | 0 | 算法版本选择及分页、发布状态、刷新、发布操作 |
| APP-19 | [FormalAnnotationEditor.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/FormalAnnotationEditor.vue) | 281 | 8 | 0 | 0 | 核验、重载、保存、重试原请求、确认及编辑器委托 |
| APP-20 | [FormalAnnotations.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/FormalAnnotations.vue) | 183 | 8+1 | 0 | 0 | 退出/返回、队列检索、选图、前后图、翻页、标签刷新 |
| APP-21 | [Labels.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/Labels.vue) | 76 | 12 | 2 | 0 | 目录/统一/审计、搜索统计、增编删、回执核验 |
| APP-22 | [MaterialUpload.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/MaterialUpload.vue) | 496 | 9 | 1 | 0 | 恢复会话、备用上传、失败重试、查看素材、继续确认、新会话及预览 |
| APP-23 | [Materials.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/Materials.vue) | 256 | 8 | 0 | 0 | 素材入口、上传任务、刷新、数据集、旧版管理、委托MaterialLibrary |
| APP-24 | [MigrationCenter.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/MigrationCenter.vue) | 39 | 7 | 0 | 0 | 检查目标、扫描、开始、取消、下载报告、恢复、失败项目重试 |
| APP-25 | [ModelDeliveryNative.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/ModelDeliveryNative.vue) | 102 | 2 | 1 | 0 | 确认取消及发布、委托交付视图 |
| APP-26 | [MotherModelScan.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/MotherModelScan.vue) | 276 | 14 | 0 | 0 | 扫描、任务刷新、候选筛选搜索、翻页、选页/全量/清空、登记与验证 |
| APP-27 | [NativeAiCandidateEditor.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/NativeAiCandidateEditor.vue) | 286 | 2 | 0 | 0 | 加载与关闭、委托 AnnotationEditor |
| APP-28 | [NativeCleaning.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/NativeCleaning.vue) | 583 | 26 | 2 | 0 | 创建、刷新、核验、任务详情、停止重试、审核保留/删除、回执、选材、范围分页 |
| APP-29 | [NativeEvaluation.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/NativeEvaluation.vue) | 104 | 17 | 0 | 0 | 评测工作台、筛选、分类FP/FN、曲线、复核、样例分页、版本对比 |
| APP-30 | [NativeReportCharts.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/NativeReportCharts.vue) | 122 | 0 | 0 | 0 | 图表选择器、图表切换及空态 |
| APP-31 | [NativeReviewAmbiguity.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/NativeReviewAmbiguity.vue) | 151 | 9 | 1 | 0 | 预检、刷新、重放、取消重试、清除、保存、冻结 |
| APP-32 | [NativeReviewTransfer.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/NativeReviewTransfer.vue) | 329 | 16 | 1 | 0 | 历史、原请求查询、分页、提交、撤销、算法选择、预检 |
| APP-33 | [NativeTrainingReport.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/NativeTrainingReport.vue) | 312 | 9 | 0 | 0 | 任务入口、刷新、报告Tab、轨迹、分页、TP/FP/FN样例 |
| APP-34 | [NegativePoolCategories.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/NegativePoolCategories.vue) | 143 | 7 | 0 | 0 | 新增、修改、启停、刷新、待核验清理 |
| APP-35 | [Overview.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/Overview.vue) | 236 | 4 | 0 | 0 | 核心概览、失败任务、训练、AI任务加载及路由 |
| APP-36 | [PlatformIntegration.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/PlatformIntegration.vue) | 646 | 16 | 1 | 0 | 读取编辑保存取消、同步、状态、映射启停/编辑、日志、对账、连接、诊断、高级映射 |
| APP-37 | [PublicNegativePool.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/PublicNegativePool.vue) | 211 | 13 | 2 | 0 | 恢复、筛选分类、管理分类、批量添加/设置/移除、翻页、确认 |
| APP-38 | [QualityCentre.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/QualityCentre.vue) | 184 | 7 | 0 | 0 | 概览、问题查询、可见检查、分页、训练及趋势 |
| APP-39 | [QualityCheckChart.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/QualityCheckChart.vue) | 33 | 0 | 0 | 0 | 图表组件与数据缺失/尺寸变化 |
| APP-40 | [ScenarioValidation.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/ScenarioValidation.vue) | 235 | 18 | 2 | 1 | 创建、回执恢复、算法及版本选择、图片、对比、详情、取消重试、证据及翻页 |
| APP-41 | [ServiceNodes.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/ServiceNodes.vue) | 25 | 0 | 0 | 0 | 委托 ServiceNodesOverview，不以0按钮误报 |
| APP-42 | [SmartAudit.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/SmartAudit.vue) | 328 | 15+1 | 0 | 0 | 审计预检/创建、模型、任务取消重试、发现列表、人工结论 |
| APP-43 | [StorageImport.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/StorageImport.vue) | 190 | 3 | 1 | 0 | 扫描、确认导入、关闭、源与筛选设置 |
| APP-44 | [StorageManagement.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/StorageManagement.vue) | 448 | 19 | 1 | 0 | 存储源增编删、测试、设默认、启停、引用、扫描、资产/使用量/诊断、凭据 |
| APP-45 | [StorageRescan.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/StorageRescan.vue) | 242 | 7 | 1 | 0 | 扫描、格式同步、预检、确认、刷新、取消 |
| APP-46 | [TrainingCreate.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/TrainingCreate.vue) | 492 | 20+1 | 3 | 0 | 算法、模型、训练模式、选材、固定ZIP、负样本、鲁棒性、诊断、排除、提交、恢复 |
| APP-47 | [TrainingEnvironments.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/TrainingEnvironments.vue) | 346 | 11 | 0 | 0 | 设备、母模型上传验证、节点库存、安装、取消、翻页 |
| APP-48 | [TrainingIteration.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/TrainingIteration.vue) | 280 | 19 | 0 | 0 | 迭代决策、补数、候选及历史、任务查找、反馈、冻结/解冻 |
| APP-49 | [TrainingMaterials.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/TrainingMaterials.vue) | 459 | 14 | 1 | 0 | 查询来源、全选/冻结/清空、已选集、恢复确认范围、排除、分页、确定取消 |
| APP-50 | [TrainingPresets.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/TrainingPresets.vue) | 164 | 4 | 0 | 0 | 刷新、默认值、保存；3模式×2阶段重复参数控件 |
| APP-51 | [TrainingTasks.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/TrainingTasks.vue) | 678 | 21 | 0 | 1 | 筛选、批量删除/核验、详情、暂停继续晋级停止删除、恢复结果、日志、关联任务 |
| APP-52 | [UploadTasks.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/UploadTasks.vue) | 214 | 8+1 | 0 | 0 | 返回素材、上传图片/ZIP、刷新、继续会话、查看结果 |
| APP-53 | [VideoStage.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/VideoStage.vue) | 193 | 12 | 0 | 0 | 暂存帧范围、刷新、回执重试、选页/全量/排除、图片详情、下载、入库用途 |
| APP-54 | [VideoTasks.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/VideoTasks.vue) | 440 | 12 | 2 | 0 | 刷新创建、原回执核对/选文件恢复、详情、停止、分页 |
| APP-55 | [ZipImport.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/app/ZipImport.vue) | 350 | 11+1 | 0 | 0 | 文件选择、上传启动、暂停继续、重试移除、历史、打开、取消、查看导入、恢复 |

### 共享组件（30项，3395行，按钮126，Dialog 12，Drawer 6）

| 清册ID | 文件（frontend/src/components/） | 行数 | 按钮 | Dialog | Drawer | 操作/待核验入口摘要 |
|---|---|---:|---:|---:|---:|---|
| COMPONENTS-01 | [AlgorithmCatalogOperations.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/AlgorithmCatalogOperations.vue) | 81 | 4 | 1 | 0 | 清理失败重试、分页、刷新、关闭 |
| COMPONENTS-02 | [AlgorithmEditor.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/AlgorithmEditor.vue) | 17 | 2 | 0 | 0 | 算法名称分类备注、保存取消 |
| COMPONENTS-03 | [AlgorithmLifecycleDialog.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/AlgorithmLifecycleDialog.vue) | 57 | 2 | 1 | 0 | 删除/回退确认、未知回执核验、关闭 |
| COMPONENTS-04 | [AlgorithmReport.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/AlgorithmReport.vue) | 128 | 2 | 1 | 0 | 读取报告、关联链接、关闭 |
| COMPONENTS-05 | [AlgorithmRetirementDiagnostics.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/AlgorithmRetirementDiagnostics.vue) | 252 | 4 | 0 | 1 | 退役方式、对象明细、预检、状态、关闭、禁用确认 |
| COMPONENTS-06 | [AnnotationEditor.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/AnnotationEditor.vue) | 100 | 17+1 | 0 | 0 | 模式、标签、撤销重做、显示过滤、缩放适应、全屏、重试、重分类、删除、保存 |
| COMPONENTS-07 | [CatalogEditor.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/CatalogEditor.vue) | 38 | 3 | 0 | 1 | 名称、SDK、身份、启停、引用、冲突重读、保存/删除确认 |
| COMPONENTS-08 | [CatalogReferences.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/CatalogReferences.vue) | 12 | 0 | 0 | 0 | 引用诊断折叠 |
| COMPONENTS-09 | [ControlGallery.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/ControlGallery.vue) | 28 | 7 | 1 | 1 | 控件展示、弹窗及抽屉；非业务验收 |
| COMPONENTS-10 | [ConversionHardwareValidation.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/ConversionHardwareValidation.vue) | 258 | 9 | 1 | 0 | 检查条件、报告、核验原验证请求、图片重放、板端验证、恢复及下载 |
| COMPONENTS-11 | [ConversionResourceEditor.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/ConversionResourceEditor.vue) | 68 | 2 | 1 | 0 | 资源位置/类型、服务地址、凭据、工具路径及保存取消 |
| COMPONENTS-12 | [EvaluationTaskPanel.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/EvaluationTaskPanel.vue) | 139 | 3 | 0 | 1 | 关闭、取消、日志刷新 |
| COMPONENTS-13 | [LabelAudit.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/LabelAudit.vue) | 291 | 18 | 2 | 0 | 完整性审计、历史、样例、映射/缩略图修复、取消重试、日志 |
| COMPONENTS-14 | [LabelEditor.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/LabelEditor.vue) | 51 | 3 | 0 | 0 | 编码名称别名快捷键颜色、保存核验取消 |
| COMPONENTS-15 | [LabelUnify.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/LabelUnify.vue) | 112 | 5 | 0 | 0 | 来源搜索/目标选择、预检及统一、刷新取消/恢复 |
| COMPONENTS-16 | [MaterialAssignmentPanel.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/MaterialAssignmentPanel.vue) | 190 | 9 | 0 | 0 | 范围、预检提交、核对原请求、重放、取消、重试、结果分页、完成 |
| COMPONENTS-17 | [MaterialBatchGovernance.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/MaterialBatchGovernance.vue) | 146 | 4 | 1 | 0 | 用途/无需清洗、范围、预检、提交、核验、完成 |
| COMPONENTS-18 | [MaterialDatasets.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/MaterialDatasets.vue) | 53 | 1 | 1 | 0 | 数据集目录、目的集、委托范围分配、刷新 |
| COMPONENTS-19 | [MaterialPreview.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/MaterialPreview.vue) | 51 | 0+4 | 0 | 0 | 缩放、适应、图片重试、尺寸及GT叠加 |
| COMPONENTS-20 | [MaterialRename.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/MaterialRename.vue) | 74 | 3 | 1 | 0 | 改名、核对未知回执、保存关闭 |
| COMPONENTS-21 | [ModelEvaluationReport.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/ModelEvaluationReport.vue) | 546 | 4 | 0 | 1 | 关闭、问题选择、样例展开、分页 |
| COMPONENTS-22 | [ModelEvaluationWorkspace.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/ModelEvaluationWorkspace.vue) | 443 | 13 | 1 | 1 | 选择冻结、预检、提交、评测历史筛选、对比、报告及任务详情 |
| COMPONENTS-23 | [ModelVersionDetails.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/ModelVersionDetails.vue) | 151 | 3 | 0 | 0 | 版本信息、外部权重刷新/批量重试/单件重试、下载及业务链接 |
| COMPONENTS-24 | [PageHeader.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/PageHeader.vue) | 6 | 1 | 0 | 0 | 返回完整管理 |
| COMPONENTS-25 | [PendingOperation.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/PendingOperation.vue) | 6 | 2 | 0 | 0 | 查询原操作回执、原请求恢复 |
| COMPONENTS-26 | [ReadOnlyFacts.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/ReadOnlyFacts.vue) | 6 | 0 | 0 | 0 | 键值事实呈现、布尔/缺失值 |
| COMPONENTS-27 | [ReportCharts.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/ReportCharts.vue) | 13 | 0 | 0 | 0 | 报告图表委托 |
| COMPONENTS-28 | [ResourceMeter.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/ResourceMeter.vue) | 7 | 0 | 0 | 0 | 资源百分比、未知值 |
| COMPONENTS-29 | [ServiceNodeCard.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/ServiceNodeCard.vue) | 51 | 0 | 0 | 0 | 资源卡、任务及Worker明细折叠 |
| COMPONENTS-30 | [TaskStatusTag.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/components/TaskStatusTag.vue) | 20 | 0 | 0 | 0 | 状态文案和颜色 |

### 嵌入或复用视图（18项，1311行，按钮236，Dialog 3，Drawer 7）

| 清册ID | 文件（frontend/src/views/） | 行数 | 按钮 | Dialog | Drawer | 操作/待核验入口摘要 |
|---|---|---:|---:|---:|---:|---|
| VIEWS-01 | [AiAnnotationCreate.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/views/AiAnnotationCreate.vue) | 62 | 3 | 0 | 0 | 旧版插槽创建步骤、返回原界面及关闭 |
| VIEWS-02 | [AiAnnotationTasks.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/views/AiAnnotationTasks.vue) | 30 | 14 | 0 | 1 | 任务查询、详情、审核、失败明细、回旧版、分页 |
| VIEWS-03 | [AiReviewWorkbench.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/views/AiReviewWorkbench.vue) | 42 | 0+25 | 0 | 0 | 宿主委托审核、批量冻结、歧义、转移、详情/预览、批准、分页 |
| VIEWS-04 | [CatalogPreview.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/views/CatalogPreview.vue) | 74 | 9 | 0 | 1 | 字典查询、新增编辑、选择、详情、下拉操作、分页 |
| VIEWS-05 | [ConfigurationCenter.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/views/ConfigurationCenter.vue) | 45 | 5 | 0 | 0 | 设置分组、搜索、入口、重置返回 |
| VIEWS-06 | [ConversionCreate.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/views/ConversionCreate.vue) | 41 | 2 | 0 | 0 | 原宿主转换表单插槽、返回与关闭 |
| VIEWS-07 | [ConversionHistory.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/views/ConversionHistory.vue) | 65 | 13 | 0 | 1 | 版本转换历史、外部导入分页、创建、旧版入口、日志、操作 |
| VIEWS-08 | [MaterialImportGovernance.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/views/MaterialImportGovernance.vue) | 23 | 11 | 0 | 0 | 图片/ZIP/确认/刷新、上传任务打开暂停继续取消核验 |
| VIEWS-09 | [MaterialLibrary.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/views/MaterialLibrary.vue) | 294 | 37 | 1 | 1 | 图库、搜索筛选、选择/排除、分页、重命名、详情、标注、删除、历史 |
| VIEWS-10 | [ModelAssets.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/views/ModelAssets.vue) | 48 | 20 | 0 | 2 | 模型算法列表、版本、编辑详情、转换发布报告、分页、旧版入口 |
| VIEWS-11 | [ModelDelivery.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/views/ModelDelivery.vue) | 38 | 7 | 0 | 0 | 原交付、关闭、配置、存储、刷新及发布 |
| VIEWS-12 | [NegativePool.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/views/NegativePool.vue) | 66 | 17 | 0 | 0 | 算法选择、分类过滤、选中集、添加移除、回执/重放、分页 |
| VIEWS-13 | [ProductWorkbench.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/views/ProductWorkbench.vue) | 81 | 5 | 0 | 0 | 工作台导航、训练/AI任务加载、报告 |
| VIEWS-14 | [ServiceNodesOverview.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/views/ServiceNodesOverview.vue) | 227 | 18 | 2 | 0 | 算力资源、节点、连接、令牌轮换、创建编辑删除、核验及复制命令 |
| VIEWS-15 | [TrainingCreate.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/views/TrainingCreate.vue) | 49 | 2 | 0 | 0 | 原宿主三步插槽与返回 |
| VIEWS-16 | [TrainingMaterialPicker.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/views/TrainingMaterialPicker.vue) | 38 | 17+1 | 0 | 0 | 筛选、排序、历史、标签、范围全选/冻结/排除、已选摘要、分页及确认 |
| VIEWS-17 | [TrainingReport.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/views/TrainingReport.vue) | 62 | 20 | 0 | 0 | 报告Tab、训练轨迹、样例、曲线、版本对比、旧版入口、分页 |
| VIEWS-18 | [TrainingTasks.vue](https://github.com/jorsamj/aixunlianpingtai/blob/bae8f8138f1d0aa725fd6a20881c6c788c934359/frontend/src/views/TrainingTasks.vue) | 26 | 10 | 0 | 1 | 训练查询、详情、报告、旧版日志/详情、分页 |

合计：103项，19,998行，948处按钮标签，48处 el-dialog、17处 el-drawer 声明。不是实际运行控件数量；例如动态 ElDialog、表格行和重复生成的模板参数不在静态总数中。

## R12.6 视觉微调：保留产品特征，修复拥挤、层级和可读性

本章为 S（设计建议）而非已观察到的运行画面。用户允许少量调整，故不再要求已明确获准的优化区域无条件零像素差异；仍然要求未获准的业务路径、原视觉、数据/安全合同与状态保持。旧版已成熟的布局、专用工作台、按钮位置优先保留。不得重做全站、全局增加毛玻璃或改成卡片堆叠；不同模块的合理信息密度应有差别。最终设计参数以旧版实际截图、computed styles、真实业务需要及用户验收为准，下列数值是建议初值，不冒充旧版测量值。

### A. 控件与视觉语言（逐属性规范）

| ID | 对象 | 微调建议与验收门槛 |
|---|---|---|
| DS01 | 主色/背景 | 保持原产品主色及背景基调；当前Vue token主色#2563EB、页面#F6F7FA、正文#172033；不要为了美观换主色，先查真实旧色。 |
| DS02 | 字体 | 普通操作14px、密集列表12–13px、标题18–22px作为建议；特殊ID可等宽12px，保持中文可读。禁止将大量操作压缩到10–11px。 |
| DS03 | 文本层级 | 主要信息用正文深色；次要说明用可读的灰色；占位符不能与禁用态混淆；ID长串采用可复制、可展开及tooltip，而非挤压关键字段。 |
| DS04 | 色彩语义 | 蓝主操作、绿成功、橙待核验/阻断、红失败/危险；每个状态同时有中文文案，避免只靠色区分；不把硬件阻断当失败或成功。 |
| DS05 | 主按钮 | 每个操作区域最多一个最重要的实心主按钮；次要操作描边或文本；危险按钮放入明确确认路径，不把删除设计成常规蓝按钮。 |
| DS06 | 行内按钮 | 频繁操作直接显示；低频诊断和危险项可归入菜单但不得隐藏常用入口。保持原有一键进入效率，不能统一强制再点更多。 |
| DS07 | 控件密度 | 建议普通按钮/输入32–36px、密集行内28–32px、图标点击区域原则上≥28×28px；至少按 WCAG 2.5.8 核对24×24px目标或合规间距及例外。实际以旧版密度为准。 |
| DS08 | 下拉框 | 可搜索、多选、清除、选中态、无匹配、加载、禁用原因、长选项、键盘、Escape及回焦都必须验收；宽度随内容与可视区限位，不做笨重超宽面板。 |
| DS09 | 输入框 | 统一可辨 hover/focus/error，数字步进按领域值；不要用placeholder代替字段名；错误信息贴字段，长错误说明可展开。 |
| DS10 | Tab | 保持明确选中指示与内容边界；同层级统一；独立路由与局部Tab不混淆；切换不无声丢草稿。 |
| DS11 | 边框 | 细边框分隔区域，避免每个字段套一层卡片；同区域以留白和小标题组织。控制硬阴影与多重边框。 |
| DS12 | 表格 | 行高与信息密度随模块；固定列谨慎、数字右对齐、状态稳定、动作列有明确边界；表头不重复；长内容截断时有完整查看。 |
| DS13 | 图表 | 颜色一致、图例位置一致、坐标单位明确、空与未提供有区别、tooltip可读；报告不能由等权重指标卡替代趋势、样例及正式评测。 |
| DS14 | 普通弹窗 | 建议确认/短表单420–560px，复杂表单640–800px；沿用旧任务的专用宽度。标题/正文滚动/底部操作分区；不强制每个弹窗全屏。 |
| DS15 | 大型工作台 | 素材选择、训练创建、报告、标注、审核保留旧版大尺寸专用工作区；尽量避免二层三层弹窗；原弹窗不应无理由变成独立路由，反之亦然。 |
| DS16 | 抽屉 | 适用于只读详情、诊断和快速检查；宽度与层级匹配。原专用大报告不能缩成一条狭窄抽屉。关闭后返回准确滚动、选中和焦点。 |
| DS17 | 遮罩与毛玻璃 | 当前token遮罩43%、blur 4px；只有原本适用的模态层才使用；禁止每层都叠加重度模糊导致性能下降。无遮罩的侧栏不能改为阻断式。 |
| DS18 | 动效 | 保持旧体验：建议快速120–160ms、进入160–220ms，统一 ease，重绘不闪烁；验证 prefers-reduced-motion、关闭后不残留浮层，实际动效需录制。 |
| DS19 | 加载/空/错误 | 首次读取使用与页面结构一致的骨架；刷新保留已有内容及更新时间；空态说明如何开始；出错显示重试且不误清正式选择；未知写入进入回执核验。 |
| DS20 | 焦点/键盘 | Tab序、Enter、Space、Escape、方向键、快捷键及关闭回焦；固定底栏不能遮挡焦点；危险操作提供适当初始焦点和明确确认，不能默认触发。 |
| DS21 | 响应式 | 重点1366×768、1920×1080、1280×720、1024×768；额外高缩放/窄宽度验证。不把移动端卡片形态强塞桌面工作台，不改变正式操作可达性。 |
| DS22 | 错误文案 | 面向业务人员：发生什么、影响范围、怎么办；错误码和原始证据折叠；不得误称保存成功/模型通过。 |

依据：[WCAG 2.2](https://www.w3.org/TR/WCAG/)、[Focus Not Obscured (Minimum)](https://www.w3.org/WAI/WCAG22/Understanding/focus-not-obscured-minimum)、[Combobox Pattern](https://www.w3.org/WAI/ARIA/apg/patterns/combobox/)、[Element Plus Input Number](https://element-plus.org/zh-CN/component/input-number)。可访问性标准是验收约束，产品风格建议则需用户确认，二者不得混为同一等级。

### B. 有源码依据的颜色与精度补查

取新高级标签区 `static/styles.css:1998–2026` 声明背景 #FBFCFD 及文字色，按 WCAG sRGB 相对亮度公式计算（假定不透明并且无其他覆盖，实际生效色待核验）：

| 声明前景 | 声明背景 | 对比度 | 判断 |
|---|---|---:|---|
| #94A3B8 | #FBFCFD | 2.50:1 | 空态/辅助小字如使用该组合，不达到普通文本4.5:1；建议#64748B或更深 |
| #64748B | #FBFCFD | 4.63:1 | 普通小字声明色达到4.5:1，但需核对真实背景/透明度 |
| #475569 | #FBFCFD | 7.38:1 | 适合摘要及重要说明 |
| #15803D | #FBFCFD | 4.88:1 | 成功色声明对比度可用，需配文案 |
| #B91C1C | #FBFCFD | 6.30:1 | 错误色声明对比度可用 |
| #596579 | #FFFFFF | 5.90:1 | Vue次要文本token示例可用 |
| #2563EB | #FFFFFF | 5.17:1 | Vue主色token示例可用 |
| #DEE4ED | #FFFFFF | 1.28:1 | 仅是边框声明对比度，不能直接判定整个控件违规；若边框是识别控件的唯一信息，需要核对3:1非文本对比约束。 |

训练策略 time 和 weight_decay 的精度冲突有 Element Plus 官方说明支撑，属于真实静态配置差异，而非个人审美。推荐按字段设置 precision，不以统一保留3位覆盖0.0005等合法值。将实际输入、增减、保存、重新读取、创建任务冻结值纳入同一验收。

### C. 模块级设计决策（不擅自改变功能）

| 模块/清册关联 | 允许的局部微调 | 必须保留及验证 |
|---|---|---|
| 外壳 App/Overview | 恢复易辨导航、面包屑、版本、刷新位置；总览强调真实任务与质量摘要，减少等权卡片堆叠 | 旧导航顺序、项目、权限、折叠及沉浸模式；保留实际操作入口 |
| 算法库 Algorithms | 紧凑列表、明确展开版本、对齐操作区、危险操作与正常训练分层；长名称单行省略配完整查看 | 原有创建/训练、版本详情、报告、回退、删除、转换、发布、备注和选中状态；不得强制改成卡片 |
| 版本详情 ModelVersionDetails | 以版本事实、模型、指标、资产、交付分组；把全项目权重操作标为全项目；技术ID可复制 | 模型源、冻结标签、转换/发布独立状态、下载真实资格、版本定位 |
| 训练创建 TrainingCreate | 保留旧三步及专用容器；摘要侧栏稳定；新增高级标签折叠区域不挤占正常选材 | 首次/迭代基座、Train/Val/Test、确认、请求身份、素材冻结；新场景可更改输出名，不默改GT |
| 高级标签配置 | 行列可读、锁定态及行内错误、类别ID选择/拖动/上下移同一owner、底部映射预览；建议宽度足够后才展表 | 明确 canonical code、display_name、model class ID、output_name、原始母模型类别；后端同头不重排、完整覆盖、草稿与最终回执 |
| 训练素材选择 TrainingMaterials / TrainingMaterialPicker | 保留旧筛选区、网格、列表、选择器大小、底部确认；已选/全量/排除摘要置于工具栏 | 跨页选择、参考引用、精确成员、历史终身排除、负样本Train-only、刷新保持 |
| 训练策略 TrainingPresets | 按模式展示首次/迭代两组参数，资源档位放模式共享区；单位明确、字段级精度、脏草稿 | 正式默认值、权限、revision CAS、快/全/复杂参数及历史任务不变 |
| 训练任务 TrainingTasks | 任务列表状态、进度、剩余时间及失败原因分层；详情保留原训练曲线、资源、数据配置、日志Tab | 真实进度、GPU资源、阶段、取消/暂停/继续、恢复、日志、报告和批量删除合同 |
| 训练报告 NativeTrainingReport | 图表主区域而非摘要平铺；按质量/训练/测试/样例/版本组织，长证据默认折叠 | 现有报告容器、曲线、TP/FP/FN、标签映射、冻结分割、独立评测及样例真实身份 |
| 独立评测 ModelEvaluationWorkspace/Report | 独立评测入口明确，筛选和样例分层，当前版本与比较版本清晰；同一行展示指标和差值 | 评测任务、冻结用途、终身排除、无标注ZIP可见、复核与补数；禁止把离线试验视为训练 |
| 素材库 Materials/MaterialLibrary | 保留旧过滤与卡片布局，筛选收纳仅低频项；批量操作固定一处、图片选中醒目、保留详情开窗语义 | 图库/列表、分页、缩略图、正式GT、历史、改名、用途、数据集、上传、删除、已选排除 |
| 负样本池 PublicNegativePool/NegativePool | 分类分组与图片浏览分区；搜索、全选和选择摘要稳定；选中与禁用态清楚 | 公共池/算法专属来源与历史、分类、添加/移除、真实用途、不可进入Test |
| 人工标注 FormalAnnotations/AnnotationEditor | 保留沉浸工作台，标签、图片、边框及工具条稳定；突出当前目标和快捷键 | Annotorious、缩放平移、撤销重做、队列、前后图、正式GT保存回执与草稿；不把预览当编辑器 |
| AI标注创建 AiCreate | 按素材、模型、标签、Prompt、试验预检组织；高级协议折叠，主要动作唯一突出 | 真实参考能力、模型协议、Prompt渲染/试验、素材冻结及任务原请求 |
| AI任务 AiTasks / AiReview | 任务列表简洁，审核工作台保留旧沉浸布局；正式/候选/原图语义色与图例分开 | 筛选、批量冻结、歧义、转移、回执、重试、正式GT提交及关闭恢复，不用普通确认弹窗替代工作台 |
| 清洗 NativeCleaning | 任务、候选、原因、结果分区；删除与保留动作视觉上明确，删除前显示准确范围 | 自动/人工清洗、预检、停止、重试、回执、成员验证、删除影响与误删防护 |
| 标签治理 Labels / LabelUnify / LabelAudit | 正样本图、负样本范围、框、受影响数分开；单行统一快捷路径保留，历史审计及真实预览分组 | 标签身份、颜色、别名、快捷键、合并/退役、审计与修复、防并发修改、后台任务 |
| 视频 VideoTasks/Stage | 保留三模式表单，估算、限制、目的地可读；暂存帧预览支持直接进入原图及明确返回 | 任务回执、停止、选择/排除、分页、冻结、正/负用途、确认和失败重试 |
| 图片/ZIP上传及 UploadTasks | 拖放、文件列表、进度、失败、确认分层；保持上传入口和历史任务连续 | 原会话、分块、暂停/继续/取消、精确文件确认、源批次定位、ZIP归集/稍后处理 |
| 质量中心/SmartAudit/ScenarioValidation | 明确质量检测、智能审计、场景验证三种不同能力；趋势和待办高优先级，技术证据可展开 | 真实质量统计、模型范围、报告、证据、重试/取消、反馈及新旧版本比较 |
| 节点 ServiceNodes / TrainingEnvironments | 在线/离线/未核验视觉区分；GPU资源与任务占用分组；灰色安装按钮说明具体阻断 | Agent心跳、设备、令牌、节点身份、母模型校验及安装任务，不伪造在线或硬件通过 |
| 转换环境 ConversionEnvironment | 资源类型、SDK能力、环境/板端状态分开；失败原因按阶段 | 实际SDK、节点资源、启用、连接、检测、工具路径、凭据；禁止弱化依赖预检 |
| 模型转换 ConversionCreate/Detail/History | 目标/芯片/精度/参数分组，参数默认与继承来源明确；任务详情显示输出、日志、数值与实机 | BM1688等真实能力、输出文件、冻结源PT、请求身份、数值验证与板端验证、失败恢复 |
| AI模型配置 AiConfiguration/Diagnostics/Prompt | 配置与诊断不丢原内联快速测试入口；高级坐标协议折叠；凭据限制说明清楚 | 连接、解析、容量、真实坐标验证、提供商、凭据保护、模板预览及原回执 |
| 存储 StorageManagement/Import/Rescan | 存储源、连接状态、用量、引用和导入任务分层，危险删除不放主按钮 | 本地/NAS/OSS、凭据、默认源、引用、重扫、导入范围、缓存与真实状态，不触真实生产 |
| 新畅联数据 ChangLianData | 产品→版本→权重的路径明确，字段可复制，技术数据折叠；保持列表上下文 | 外部ID、正式版本、权重记录、下载及映射证据，不猜版本号 |
| 平台对接 PlatformIntegration / ExternalPublish | 同步、测试、对账、映射编辑和发布资格分开；清晰显示目标平台与正式产物 | 外部映射、版本号、发布状态、回退联动、OSS真实一致性；不把预览当发布成功 |
| 迁移 MigrationCenter/ExternalMigration | 扫描、预检、确认、进度及失败重试按步骤；明确当前项目及目标 | 原迁移身份、确认范围、停止/继续、报告和历史记录；不自动启动生产迁移 |
| 字典 CatalogPreview/CatalogEditor | 列表、详情和编辑统一紧凑层级；引用阻断原因贴近动作 | 厂商/芯片/模板/SDK的稳定ID、引用保护、启停及冲突回执；不可替换正式转换能力判断 |

### D. 新高级标签建议布局（仅设计草案，非截图）

主训练页仍保留原训练标签区。默认折叠，标题右侧显示“沿用默认映射”或“已自定义 2 项”，不要默认生成并提交高级配置。展开后在足够宽的原训练区域内内联显示表格；若实际右栏不足，采用原容器内跨栏扩展，不强行把7列压在窄卡片中。保留主训练页不跳路由，只有经实测确实需要更大空间时才考虑单独编辑浮层。建议表格：排序抓手｜类别 ID｜项目标签（编码+中文名两行）｜模型输出名称（输入）｜基座类别（ID+名称）｜状态/错误。行内ID用可搜索选择或有限数字选择，显式标注交换位置；上/下移作键盘可用替代。

示例仅用于说明字段语义，并非真实模型类别证据：

| 顺序 | 项目标签 | 模型输出名称 | 基座类别 | 状态 |
|---:|---|---|---|---|
| 0 | fire / 明火 | Fire | 0 / Fire | 类别ID锁定；输出名可修改 |
| 1 | smoke / 烟雾 | Smoke | 1 / Smoke | 类别ID锁定；输出名可修改 |

快速大小写操作放一行，提供全部小写、全部大写、首字母大写、恢复默认，以及有证据时跟随母模型/上一版本。无适用证据时展示明确原因，不能永久灰色却宣称已完成。重排只在正式兼容场景允许；现有检测头对应语义ID不允许通过简单改YAML重排。首字母规则写明，不自动改项目标签。表格下展示 `0 → Fire, 1 → Smoke`，区分项目GT身份保持不变。最后一步确认摘要明确输出名称、顺序、模型基座及锁定状态，不让高级设置在确认页不可见。

## R12.7 全站运行验收闭环矩阵（待执行，不冒充已完成）

下面是将清册变为可执行验收的条件矩阵。每个清册文件需结合真实路由、委托owner和适用分支选择执行，不允许机械复制同一个截图或为每个组件编造不存在的状态。每条可见控件建立唯一业务ID：`route/owner/locator/action/condition`，同一组件复用需区分宿主和业务身份。保留证据：旧/新截图、DOM、computed styles、边界、前后选中、请求/回执、日志、动画轨迹和结果成员。用户认可的微调单独记录差异允许范围。

| ID | 场景 | 核验要求 |
|---|---|---|
| AC01 | 路由首次访问 | 正常数据、无项目、错误ID、未登录、无权限；主菜单正确、真实数据，不重定向到错误项目。 |
| AC02 | 路由回访 | 页内/跨页返回、浏览器前后进、同路径query变化；筛选、滚动、定位、选择恢复。 |
| AC03 | 项目/算法/版本切换 | 旧请求取消、目标身份明确；不跨项目读写和复用旧草稿。 |
| AC04 | 首次加载 | 低速、超时、失败、空数据；骨架不显示假统计，结束不闪烁。 |
| AC05 | 手动刷新 | 重复点击、自动轮询同时到达、可见/隐藏；不覆盖新筛选和选中。 |
| AC06 | 列表 | 空、1项、多页、长名称、未知状态、权限、排序、当前页删除最后1项。 |
| AC07 | 搜索 | 输入中/回车/清空/无结果/中文IME；迟到结果不覆盖新查询。 |
| AC08 | 过滤 | 单、多条件、日期、范围、重置、刷新、返回；过滤标签与实际查询一致。 |
| AC09 | 分页 | 页首尾、页大小、cursor失效、并发增删；总数口径和真实成员。 |
| AC10 | 单选/多选 | 鼠标、键盘、切页、全部选择、排除/恢复、清空、重复操作；真实ID而非仅计数。 |
| AC11 | 大范围冻结 | 2万/3万成员、不扩大规模测试；revision、排除、跨页、确认前后不可变引用。 |
| AC12 | 主要按钮 | 启用、loading、disabled、hover、focus、点击及重复点击；一次合法操作对应一次请求。 |
| AC13 | 次要/链接按钮 | 不能替代核心主操作；新标签页/下载/返回对应原路径，保留上下文。 |
| AC14 | 危险按钮 | 目标及范围可辨、确认/取消、并发、权限、后端拒绝；不得自动执行或强制点灰色。 |
| AC15 | 下拉/浮层 | 定位、可搜索、空、禁用原因、长选项、滚动、键盘、点击外部、Escape，验证回焦。 |
| AC16 | 数值 | 合法小数、负数/0、边界、非法字符、步进、精度、回读；不得静默更改参数。 |
| AC17 | 文本/Prompt | 长文本、空格、中文IME、换行、复制、粘贴、错误；焦点及光标稳定。 |
| AC18 | 复选/单选/开关 | 选中/未选/混合/不可用/读写权限；不能以视觉toggle替代服务端确认。 |
| AC19 | 拖拽排序 | 开始、落点、取消、跨容器、首末边界；等效键盘按钮，同一顺序owner。 |
| AC20 | Modal | 真实容器/尺寸、标题、遮罩、焦点陷阱、滚动、底部固定、关闭后回焦和上下文。 |
| AC21 | Drawer | 方向、宽高、滚动、关闭、背景交互及 focus；不被误当成编辑成功。 |
| AC22 | 嵌套层 | 下拉在弹窗内、图片在抽屉内、诊断及确认；遮罩、z-index、Esc只关最内层。 |
| AC23 | 关闭/离开 | 编辑中、保存中、未知回执、只读、普通取消；保护草稿及正式请求身份。 |
| AC24 | 动效 | 录制正常/快速关闭、重复打开、hover、动画禁用偏好，实际时长及终态无残留。 |
| AC25 | 视觉布局 | 1366/1920/1280/1024，125%/150%缩放；字体、边框、阴影、点击尺寸、文本溢出。 |
| AC26 | 图片 | 横竖/极端比例/缺失/解码失败/原图hash改变；框正确位置、显示/隐藏、原图不被误裁。 |
| AC27 | 图像交互 | 放大缩小、平移、适应、全屏、返回、焦点；区分只读预览与正式标注。 |
| AC28 | 标注编辑 | 新增框、改类、删除、撤销重做、快捷键、保存、失败、重新核验，正式GT一致。 |
| AC29 | 长任务 | queued/running/waiting_resource/partial/failed/succeeded/cancel_requested/cancelled/blocked；真实阶段、更新时间。 |
| AC30 | 任务恢复 | 受理成功但响应丢失、提交未受理、原请求核验、精确ID重放；不能通过清存储盲重发。 |
| AC31 | 错误返回 | 400/401/403/404/409/422/429/500、非JSON/空body/断网；对应正式业务分类。 |
| AC32 | 浏览器存储 | 不可写、损坏、旧格式、账号切换、刷新、重新打开；禁止假恢复或错误跨身份。 |
| AC33 | 批量写入 | 预检后范围改变、版本变化、迟到回执、部分成功、取消重试；核验精确成员、原目标、回执。 |
| AC34 | 凭据 | 掩码/保留/轮换/清除资格、冻结旧任务；不会展示明文或在错误日志泄露。 |
| AC35 | 文件上传 | 文件大小/类型、重复、断线、暂停/继续/恢复、取消、同名不同hash、回执、精确素材结果。 |
| AC36 | 训练标签 | 首次不同类数、同类头映射、已有版本、中文英文、大小写、空值/重复、精确ID、完整schema。 |
| AC37 | 训练/评测红线 | 来源仅选中集或负样本池；曾训练素材终身不得成为同算法Test；负样本Train-only；真实后端不只UI隐藏。 |
| AC38 | 模型产物 | YAML names、YOLO txt class id、PT.names、冻结schema、canonical GT、转换标签、发布JSON、评测及下一轮继承一致。 |
| AC39 | 转换/板端 | 环境、数值、硬件分别验证；不存在设备时显示阻断，绝不伪造执行。 |
| AC40 | 发布/退役/迁移 | 目标版本、产品、外部映射、产物与OSS一致；只隔离替身或已授权的测试端，禁止生产误操作。 |
| AC41 | 读权限 | 普通用户、只读、管理员、跨项目角色；菜单、直接URL、API均遵守权限。 |
| AC42 | 数据真实性 | 无数据、0、false、unknown、partial 分开；真实总数与当前页计数分开；不使用伪造示例冒充业务记录。 |
| AC43 | 无障碍 | 名称、role、状态、键盘、对比度、目标尺寸、焦点可见、非色彩唯一传递。 |
| AC44 | 性能 | 首次/回访网络、图片加载、轮询、渲染、长表格、缩放/动效；同环境与旧版比较，不用固定sleep掩盖。 |
| AC45 | 快照治理 | 基准固定SHA、浏览器、角色、数据、字体、DPR；差异图仅在用户许可区域可调整，未许可区域保留原特征；不得扩大mask、盲update-snapshots。 |

## R12.8 审计执行优先级及收口条件

**P0先验证/修复：** F01 输出名合同冲突；最新 CI 单测及预览资产阻断；独立SPA高级标签完整接线；默认高级配置不改变普通训练、继承类别与输出名称、基座显式映射及原请求恢复；训练和评测红线不能因美化调整而降低。P0候选中的具体运行风险需按场景复现，不能夸大为生产故障。

**P1：** 全站历史D/R条目按可达入口与正确owner归并；修正数字输入精度、预设加载与草稿、错误envelope、未知回执、权限及项目切换；重点高频素材库/训练/AI审核/标注/报告/转换的容器与高频操作效率。**P2：** 在业务承接正确后做用户授权的局部视觉优化，保持统一而不过度统一，重点是拥挤、对齐、文字、状态层级、下拉框、弹窗及动画。

本轮全 Vue SFC 已建立静态文件/操作清册；尚未完成全 Legacy 有效函数/动态事件唯一清册、103个组件每一条件分支的实际新旧对照、每个真实按钮点击、computed styles及像素/动效证据。未完成所有 API/组合函数/Pinia store 的全量审计；本轮只是对选定公共owner和高级标签合同深入验证。对报告中先前轮次的结论，仅可按各自固定SHA解释。当前前端 CI 的浏览器导航分片成功不等于独立 `/app/` 全量操作通过。最终验收须取得可复现的隔离双入口、固定源码和数据、真实浏览器交互证据，以及正式owner与下游一致性测试。**不通过当前版本的最终UI/UX验收。**

---

# 历史完整底稿 R11（以下原文逐字保留；历史CI与SHA不可替代R12）

# 畅联云算法训练平台｜Vue UI / UX 全量独立审计总报告 R11

**2026-12-08（UTC+8）｜结论：当前查询 CI 无失败；UI/UX 最终验收仍不通过。**

- 仓库：`jorsamj/aixunlianpingtai`；分支 `feature/external-algorithm-publishing`；PR #18 Open Draft。
- 本轮重新读取的 HEAD：`74bd0619748f7afda888838da85f6d2444a69d5d`，与 R10 一致。本文件首部是 R11 最新结论，其后完整保留用户提供的 R10（含 R1–R10）。历史 SHA、CI、条目和纠错均按原时点解释。
- 用户要求：真实旧版产品是 UI/UX 基准；逐页面、逐控件、逐弹窗、逐操作、逐状态还原；保留明确授权的新业务和安全合同；不能将改用 Vue 等同于重新设计。
- 本轮仅进行 GitHub 只读源码、CI 核对、历史报告校订及审计台账增补。没有提交代码、修改版本、部署、调用真实新畅联、操作生产数据/OSS/NAS 或创建 GPU 任务。没有取得同环境双端完整运行的新增像素、动效、网络或交互实测。
- 证据等级沿用 R10：D=直接源码差异；P=已确认源码承接；R=静态风险、未运行复现；U=证据不足；N=无已证实旧版对等基准的新业务；C=真实 CI 状态。以下记录包含历史条目的深化与纠错、现有能力、风险及新增差异，不是等量新增缺陷，不是运行验收结果。

## R11.0 基线、CI 与历史纠错

通过 GitHub PR 元数据重新确认 HEAD 未变。固定 SHA 查询返回 push 11 项（10 success、1 skipped）；pull_request 22 项（22 success）。合计32 success、1 skipped、0 failure、0 in_progress，仅为本次返回的 workflow run 记录，不是独立功能数，也不是全部 job 的数量。[Frontend Runtime Stabilization 47988439514](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47988439514) 已由 R10 的 in_progress 转为 success。R9 失败记录必须作为旧 SHA 历史保留；不得把本次 workflow 汇总解释成所有历史失败用例已经逐条复测，或认定本次 UI/UX 通过。

历史底稿 R9 位于 R10 文件后部，已经有视频、标签、AI 配置、转换环境、训练策略的初步控件矩阵。R11 不再把这些模块称作首次审计，而是进一步检查参数、具体事件、API 投影、状态转换及旧/新功能边界。R9 L05 必须明确修正：旧版新增标签虽然有快捷键输入及校验，但旧版 POST 不发送 hotkey，Vue POST 也不发送。该项是显示差异及旧交互无效输入问题，不是已证实的新增标签快捷键功能丢失。旧快捷键编辑功能应保持；如需新建时真正保存快捷键，应另核正式 API 合同。R3 对 AiConfiguration.vue 删除使用原生 confirm 的描述不适用于当前 SHA：当前使用 ElMessageBox.confirm；旧版 deleteModelConfigV35 使用原生 confirm。R9 对模型诊断的概括不能替代旧版编辑窗口内联测试的具体入口核对。

源码链接均以 `https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/` 为固定前缀。个别此前尝试的组件路径返回404，不当作功能缺失：例如 VideoStage 实际位于 app/VideoStage.vue，LabelAudit 实际位于 components/LabelAudit.vue。AiModelDiagnostics 的 components/ 候选路径返回404，本轮不将其内部行为标为已重新审完。不得将历史行号、旧未生效函数或同名函数覆盖关系当成最新实测。

## R11.1 视频切帧与暂存帧：从控件深入请求和状态（VD01–VD17）

证据：[旧版页面与增量刷新](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/static/app.js#L2994)、[旧版切帧表单、详情](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/static/app.js#L3008)、[旧版暂存帧](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/static/modules/video-tasks.js#L88)、[Vue 列表状态及轮询](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/app/VideoTasks.vue#L14)、[Vue 创建](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/app/VideoTasks.vue#L371)、[Vue 暂存帧请求](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/app/VideoStage.vue#L45)、[Vue 暂存帧模板及样式](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/app/VideoStage.vue#L115)。

| ID | 具体证据 | 判定及必须验证的操作 |
|---|---|---|
| VD01 | 旧 app.js:3008 interval step=.05、fps step=.1；VideoTasks:378–379 两者 step=any | D 参数步进机制不同，输入键盘/上下箭头/鼠标控件、0.05/0.1/边界及合法中间值分别验证；不擅自缩小后端允许值。 |
| VD02 | 旧 app.js:3008 和 Vue:93–95 默认 interval=1、fps=1、fixed=50、max=0、未处理、预览确认 | P 默认合同已对应，避免误报。三模式切换后恢复原输入、取消后再打开及提交的 mode 字段实测。 |
| VD03 | 旧 app.js:3010 最大帧数仅 max>0 时限制估算；Vue:119–124 预览模式估算最多5000 | D/P 新版显式估算上限。须核实共享正式后端上限及实际执行值；最大数量为0、4999、5000、5001以及自动入库切换。不能将旧版估算更大当成允许突破安全上限。 |
| VD04 | 旧 app.js:3010 每次创建 video 读取 metadata 并在 loaded 回调 revoke；Vue:105–118 切换文件及卸载清理 URL，computed 估算 | P/D 资源管理和响应方式不同；连续选A/B两个视频、选不支持格式、关闭/重开、改变模式。检查迟到 metadata 不覆盖新文件，失败提示不无限等待。 |
| VD05 | VideoTasks:24–36 任务数量由 rows 当前页计算 | R 核对实际汇总标识，当前页统计不是全项目计数；超过一页、混合 active/terminal 数据时必须检查数字的可理解性和准确口径，不宣称全量计数错误已复现。 |
| VD06 | 旧 app.js:3007 recent snapshot 与 VIDEO424_PAGE_ENTRY_REUSE_MS；Vue:160–169 每次 mount refresh，unmount 清理 | D/R 短时回访可能增加请求，须以相同权限和数据测首次、立即返回、超 TTL 返回；保留正式状态新鲜度。旧端已有快照规则，不机械套旧缓存导致过期资格。 |
| VD07 | Vue:127–158 仅当前 rows 有 active 时安排轮询；页面不可见取消计时 | P/R 有资源节制；如果其他页有活动任务而当前页没有，或外部新建任务，不应把当前页静止当项目无任务。核对主动刷新和项目状态提示。 |
| VD08 | Vue:133–135 `pendingRefresh ??= readPage(page)` | R 定时刷新和快速上一/下一页可能共用正在进行的同一个旧页 Promise；必须验证目标 cursor 真正改变，点击未执行时不能无提示。页面按钮 disabled/loading 可限制普通操作，故不宣称必现。 |
| VD09 | Vue:145–147 detail 开启时仅从当前页 rows 更新，找不到保留旧 detail | R 任务详情可能保留最后快照；分页/任务排序变化、详情打开时任务终态及原始身份核验。明确最后更新时间，不能宣称已实时刷新。 |
| VD10 | 旧 video-tasks.js:106–109 点击缩略图直接在新标签页开原帧；Vue VideoStage:142,147,163–166 改为详情按钮+同一弹窗内下方 full 预览 | D 这是具体交互容器变化，不是简单“都有详情”。逐项核对缩略图点击、查看详情后滚动定位、返回原图卡焦点、保留原选中及是否仍有打开原图需求；不得把下载替代预览。 |
| VD11 | 旧 video-tasks.js:108 固定 128×96 thumbnail 属性，:116 grid minmax(145px,1fr) gap=.5rem；Vue:173,176 minmax(130px,1fr) gap=.7rem 和 4:3，600px以下 min120 | D 网格密度、断点及尺寸声明不同；以真实生效宽高/裁切/图像清晰度判定，不将 min-width 当实际卡片宽度。 |
| VD12 | Vue VideoStage:27–31,45–64 selected/all/frozen；manifest revision 变化清空选择 | P 新安全机制保留。跨页选择3帧、全选排除2帧、同 revision 刷新、不同 revision 刷新、冻结后返回；验证成员而非只看数量。清除时必须明确告知用户，具体反馈待实测。 |
| VD13 | Vue:67–79 切用途即清空 label/category/affirmative，分别读取标签/启用分类 | P/R 安全重置有依据；检查正→负→正时无隐式复用旧确认，过时标签响应不会错误提供本次目标；失败后可见恢复路径；确认用途和选择的含义清晰。 |
| VD14 | 旧和 Vue 均在 split=test 时隐藏 negative；Vue:87–94 发送 manifest_revision、selection、label_codes、category_ids、affirmative_negative | P 正/负用途与冻结入库；Test不得引入负样本，不能只以 UI 隐藏当后端校验通过。应核对服务端入库任务真实成员，禁止以视频生成素材直接标记正式正样本 GT。 |
| VD15 | Vue:12–15,45–54,81–111 actor/project/task 作用域 journal；回读有 ingestion 即移除 pending | P/R 有原范围重试而非盲重发。仍需核实读取的 ingestion 对应本次正式回执、并发其他操作者提交、revision冲突；关闭详情与重开、sessionStorage 不可写、重复点击、断网。 |
| VD16 | Vue:151 上一页固定减24、下一页使用 next_offset | R 需比对 API 默认 limit 是否始终24，尤其最后一页、返回分页和服务端变更；本轮未断言分页必错。 |
| VD17 | Vue:119–133 状态刷新、批次入库素材直达、失败重试；:164 详情关闭；旧 video-tasks.js:112,122 同类业务入口 | P/D 保留批次身份，核验刷新后剩余失败帧、跳入素材库的 source_batch_id、前进/后退、下载与入库失败状态；预览是否在长列表中导致需要额外滚动，须实测。 |

视觉进一步记录：VideoStage.vue:170–191 有两段 scoped CSS，后段覆盖前段部分声明（例如 gap .65rem→.8rem）；卡片 padding=.5rem、8px圆角、选中边框采用 Element Plus primary、背景 primary-light-9；状态行8px圆角、背景 fill-light，确认栏8px圆角。旧版卡片由通用 card 样式和内联 grid 共同控制，不得仅比较两段局部声明得出真实像素结论。旧版八列表格、创建表单、modal、帧卡片、状态提示、详情卡、用途下拉的实际层级需逐项对照。

## R11.2 标签目录、统一、审计及历史修复（LG01–LG17）

证据：[旧目录、引用统计、批量统一](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/static/app.js#L6370)、[旧标签新增/编辑及请求](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/static/app.js#L6468)、[旧审计轮询及修复](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/static/app.js#L6300)、[Vue Labels](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/app/Labels.vue)、[Vue API](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/api/label-management.ts)、[Vue LabelEditor](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/components/LabelEditor.vue)、[Vue LabelAudit](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/components/LabelAudit.vue)。LabelUnify 单独保留 R9 已确认条目，本轮不重复声明已重新全文审阅。

| ID | 具体证据 | 判定及必须验证的操作 |
|---|---|---|
| LG01 | 旧 app.js:6387 三项统计 `usage_images`,`scope_images`,`usage_boxes`；Vue Labels:58 仅 `affected_images / usage_boxes`；API:5 类型仍含独立字段 | D 不只是列宽变化，统计维度被合并；从读取接口证据展示独立三项，unknown 不填0；精确统计同一标签兼有正样本及无目标范围的情况。 |
| LG02 | Labels:21–24,50 默认 load(false)，仅统一页进入时自动带 usage；旧 app.js:6377–6381 默认读取 usage（有 TTL） | D/P 需明确告诉用户当前是未读取还是确实零引用；Vue 额外“读取引用统计”按钮是性能策略，不能为复刻导致无界全库扫描。 |
| LG03 | Vue Labels:13–16 本地过滤所有已加载 items，分页每50条；查询参数在 applySearch 时更新 | P/R 新查询可保留；验证第2页输入搜索但未提交、清除、浏览器后退及 query 一致性；区分过滤文本实时变化与实际已应用筛选。旧无同等筛选不当作缺失。 |
| LG04 | 旧 app.js:6387,6440 行内统一按 classId 预选来源，已被引用才启用；Vue Labels:58 仅编辑、删除；统一另为 Tab | D 明确缺原路径，不是统一业务不存在。检查从某标签→预选该标签→目标→影响→提交/取消返回原页；零引用时禁用原因真实。 |
| LG05 | 旧 app.js:6473 新增及编辑均显示快捷键，maxlength=1；:6476 校验1–9；:6480 新建 POST 无 hotkey；Vue LabelEditor:44 仅编辑显示；API:19 新建也不发送 hotkey | D/P 纠正 R9 L05：旧新增字段显示不等于持久化能力，新版不显示可能避免无效输入。不能要求复刻旧错误。编辑时合法1–9、清空、重复快捷键、非法两位、后端错误及真实标注快捷键均需验。 |
| LG06 | 旧 app.js:6476 分隔 `[、,，;；\n]+`；LabelEditor:24–25 仅按换行分割并去重 | D 真实 payload 差异。输入 `a、b,c，d;e；f`、换行、重复、全空时分别核对 aliases 数组；不允许把多个历史别名静默保存成一个长字符串。是否允许标点作为别名字符以业务授权为准。 |
| LG07 | 旧 app.js:6473 原生 color input，默认 #ef4444、色块+编码+名称预览；Vue LabelEditor:43–45 el-color-picker、新建未设置自动配色 | D/P 保持正式自动配色合同；恢复视觉与预览须确认默认策略，不盲指定红色。原模板仅可证静态预览，未证实旧版实时联动。 |
| LG08 | Vue LabelEditor:11–19 使用 readLabels 核对 code、display_name、color（非空）、hotkey（编辑）、排序 aliases；:26–35 保存后回读 | P 新保存验证保留。核验原名称、中文名、大小写、颜色及别名保存，后端默认值、正式 class_id、网络回执丢失；新增不允许假造 ID 或按名称重排。 |
| LG09 | Vue LabelEditor:15 比较有 expected.color 时的实际颜色，编辑才核对 hotkey | R 核验清空颜色、自动配色、服务器规范化时是否误报失败；未知响应不能直接放行。关闭和页面退出必须保留真正写入状态。 |
| LG10 | Vue Labels:13–19,30–44,47–51 blocked 组合、删除前后回读及路由/浏览器离开保护 | P/R 保存、删除、统一、审计的 pending 必须各自保护；回读失败后，不得直接清记录解除。验证正常取消、保存失败、离开、项目切换和新页面重新进入。 |
| LG11 | 旧 app.js:6308–6326 Full Audit 经 PollRegistry 约850ms轮询，成功自动读 issues；Vue LabelAudit:191–196 mount读最新历史；:218 手动刷新状态，完整已读文件未见自动定时器 | D 明确操作方式差异；原审计由后台执行的业务仍存在，不能说审计任务消失。运行时验证 QUEUED→RUNNING→SUCCEEDED 自动更新、终态结果出现及避免过度轮询。 |
| LG12 | 旧 app.js:6361–6365 按 active_only 寻找审计恢复；Vue LabelAudit:191–195 取 records[0] | D/R 最新历史不必然是仍活跃审计；多个任务类型混合、最新任务已完成但早期任务还在运行时验证活动任务识别和取消入口。不能仅根据前端 active 判定后端会重复创建。 |
| LG13 | LabelAudit:203–209 创建未知状态可经历史任务和“已人工核对，开始新的完整性审计”恢复 | P/R 需确认人工核对的任务身份、作用域及终态证据，而非只看文案；断网、服务端已受理、刷新后找到原任务、找不到原任务、其他任务仍活动分别验证。 |
| LG14 | 旧 app.js:6290–6305 样例每12张、无 bbox 解释、失败提示和“换一批”；Vue LabelAudit:269–283 920px弹窗、骨架、错误、图+身份/来源、下一批 | P/D 查看样例不是缺失；核对 bbox 为空时说明、图片错误、长历史标签、最后一批、关闭重开。禁止用仅历史 class_id 猜真实旧标签语义。 |
| LG15 | 旧 app.js:6330–6350 预览修复和批量映射使用不同 modal；Vue LabelAudit:260–267 同一个650px条件弹窗 | D 承载及标题不同；重写正式GT与仅修复派生缩略图必须明显区分。检查不同请求、候选上限、服务端去重、并发拒绝和创建成功回执。 |
| LG16 | LabelAudit:224–235 折叠历史及更早/最新；:218–221 取消、重试、日志 | P 新历史可查及失败治理必须保留；使用不同操作类型、部分成功、取消中、环境阻断、无日志、分页后回读测试。新历史功能不是旧版缺陷，也不能代替原进度提示。 |
| LG17 | Labels:54–62 三个 Tab；LabelAudit:205,257 保留 legacyLabels/legacyIntegrity；旧 app.js:6371 标签页直接 openSmartMaterialAudit(source:labels) | D 原生业务闭合未证实。审核范围、历史异常样例、重复素材诊断、正式标注返回必须从实际入口逐一验证；不能用跳旧版算原生通过。 |

当前标签训练关系另行核验：标签目录中的稳定 project class_id、训练本次导出的连续 class_id、母模型原 class_id、显示名称与英文编码是不同概念。不能通过调整目录排序、改大小写或修改已有 class_id 代替训练专用映射。已有历史版本与正式 GT 必须保留，符合用户最新训练标签高级配置需求时，单独记录其为新业务合同（N），不虚构旧版同等 UI。R10/R9 的 `base_label_mapping` 与训练创建恢复缺口依然有效，见 R11.5。

## R11.3 AI 模型、凭据、诊断及 Prompt（AM01–AM14）

证据：[旧模型表格及页面](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/static/app.js#L3343)、[旧 M4 通用配置及测试](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/static/app.js#L1154)、[旧 Prompt 创建](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/static/app.js#L1765)、[Vue AiConfiguration](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/app/AiConfiguration.vue)、[Vue Prompt](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/app/AiPromptSettings.vue)。旧版存在多代模型配置函数，app.js:7617–7618 有重新绑定，本轮对已见的 M4 通用模板及正式 Vue owner 对照；专用 provider、后续覆盖、AiModelDiagnostics 子组件仍须实际核实活跃路径，不能直接将旧模板每一字段认作所有供应商均可达。

| ID | 具体证据 | 判定及必须验证的操作 |
|---|---|---|
| AM01 | 旧 app.js:3351 坐标验证为 verified/有 checked_at/尚未核验 三态；Vue:296 只有已人工确认/未确认 | D 区分已测试但待人工确认与从未测试；协议通过不是坐标通过，不能将未核验标成功。 |
| AM02 | 旧 app.js:3356 停用模型直接测试 disabled；Vue:308 测试与诊断入口未依 enabled 禁用 | D/P 诊断可以有只读查看价值；不要禁用整个诊断入口来复制旧测试禁用。需要具体核对真正发起推理的内层按钮禁用状态。 |
| AM03 | 旧 M4 app.js:1154 自动标注提示词 rows=8；Vue:346 rows=5 | D 表单声明差异，比较可见行数、真实高度、长提示词编辑、滚动、窄屏及对话框整体可用高度，不能仅改 rows 代替 computed style。 |
| AM04 | 旧通用 M4 配置窗含已保存模型容量证据、真实图片/目标标签、坐标核验及底部测试按钮；Vue:320–415 编辑窗未见同等直接操作，另设:417–419 测试与诊断窗 | D/P 业务可能迁至诊断窗口，不是功能全失；编辑中保存配置→连接→样例→坐标人工确认路径及点击数、返回上下文、是否只能测试已保存配置，必须逐个实操。 |
| AM05 | 旧 app.js:1189–1203 先检测未保存变更，内联结果存在时不弹叠层；无内联时打开协议测试 modal | D/U Vue 把编辑和诊断拆分，不能把独立诊断窗算作原编辑内联反馈等价。验证未保存编辑不被错误用于测试、旧结果归属模型及坐标证据版本。 |
| AM06 | Vue:74–92,99–111 编辑保留历史字段、切换 provider 有条件替换默认 URL，切 Ollama 清输入凭据 | P/R 区分用户自定义 URL 与预设 URL。A→B→A、空 URL、自定义 endpoint、Ollama、未知历史 provider，各自验证 draft、detect_url、协议字段与实际提交；不擅自删除历史兼容能力。 |
| AM07 | 旧通用 M4:1154 API Key 密码输入留空保留；Vue:332–339 已存密钥时替换/清除明确 disabled，说明冻结任务凭据保护 | D/N 最新安全语义优先；禁止恢复旧密钥覆盖或明文回显。不误报安全禁用为普通可点击性缺陷。核验停用原配置、新建配置、冻结任务身份及读取权限；只用模拟凭据。 |
| AM08 | Vue:113–134,350–358 最多100条 WeVisOne 描述、填宿舍示例替换当前 queryRows | P/R 描述新增/移除、空行、示例覆盖既有草稿、取消、重复标签/描述及最大数量，用户是否得到明确覆盖反馈需实测；不能让示例覆盖持久化原配置。 |
| AM09 | 旧 M4:1154 Advanced 坐标顺序/协议/结构化输出含专门帮助文本；Vue:360–408 多数采用简化 label 和选项 | D 关键信息解释的可见性与布局差异；检查原始像素/归一化/XYXY/YXYX/左上左下/原图处理图各分支；不可按模型名字自动推断坐标。 |
| AM10 | Vue:417–419 诊断独立 el-dialog，760px；编辑800px；旧 app.js:1193–1201 有内联与 modal 两条路径 | D/U 宿主、遮罩、焦点、测试中关闭及迟到回执需逐路径对照；子组件本轮未重新全文读取，不推断诊断内部缺项。 |
| AM11 | Vue:139–149 reloadModels 成功读取列表后将 modelWriteUnconfirmed=false；模板:263,309–311 | R 核验保存未知→读取列表→是否确实核对本次配置；列表成功返回不自动证明写入成功。测试服务端已保存/未保存、同名不同配置、取消后重开、刷新失败和重复操作。 |
| AM12 | 当前 Vue:231–250 删除通过 ElMessageBox.confirm；旧 app.js:1756 使用 window.confirm | D 纠正 R3 当前确认类型。比较确认文本、默认焦点、ESC、取消、确认后更新列表；不把采用哪一种控件本身当安全结论。 |
| AM13 | Prompt Vue:18–22 default fire/.5/internal 与旧相同；:80–89 预览使用640×480、标签 code→display_name_zh、空 business_instruction | P/R 保留预览新增能力；明确这不是实际待标注图片结果。修改 prompt/标签后应验证预览是否标记过期、保存的是原模板而非渲染结果、变量与真实尺寸正确替换。 |
| AM14 | Vue Prompt:45–79 run 失败后 busy=false；保存/删除依返回 id/ok，未见该组件持久化未知写入 journal | R 与模型配置和训练等安全回执策略分开；模拟 POST 已提交响应断开、编辑/删除失败、重试时是否重复创建。不能从组件单独断言服务端无幂等。 |

视觉声明（非测量）：AiConfiguration.vue:424–451 页面 gap18px、主面板 padding18px，540px以下12px；汇总卡 min110px、8px间距和圆角；表单网格 min250px、列间16px；专用描述行列比例及小屏一列；高级设置有12px padding、8px圆角，第二段 scoped CSS 使用主题 token 及补充换行。应依据真实旧版的 model-m4、model-catalogue 等专用视觉检查按钮组、提示文本、密钥区、容量卡、坐标适配区、真实样本、原始响应和状态徽标，而非默认统一表单。R9 的 Prompt rows=9→7、关联模型列等历史条目继续保留。

## R11.4 训练策略：新业务页面的数值合同与 UX（TP01–TP10）

证据：[TrainingPresets.vue 完整模板](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/app/TrainingPresets.vue#L1)、[字段及保存](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/app/TrainingPresets.vue#L87)。R9 未找到同等独立 legacy 页面，R11 继续按新增业务 N 审计，不能造出旧版训练策略截图或擅自删页。

| ID | 具体证据 | 判定及必须验证的操作 |
|---|---|---|
| TP01 | :29–43 template 直接访问 draft.modes[row.key][stage.key][field.key]；:79 初始化 {modes:{}}；:107–115 请求成功后才填充；未见模板加载门槛 | R 初次慢响应、失败、缺字段可能导致渲染异常；必须在冷启动、空接口、500、历史不完整配置等隔离场景检查，不能宣称实际页面白屏已复现。 |
| TP02 | :42–43 步长 field.step||1，precision 对 float=3、其他=0；:95 time step=.5 | R 0.5h、1.5h 等与整数显示精度声明冲突；验证真实 Element Plus 值及实际 PUT，不得四舍五入改变时长；0h“不限制”必须可持久化。 |
| TP03 | :43 float precision=3；:98 weight_decay step=.0005 | R 四位小数步进与三位显示精度声明冲突。测试0.0005、0.0015、默认真实值、增减一次、保存后读回、任务实际冻结值；不能凭 CSS 或标签值判断通过。 |
| TP04 | :89 imgsz step32，但 :42 未见额外 step-strictly | R 检验手工输入 801、800、32、4096 与后端拒绝、友好反馈；控制步长本身不是服务端32倍数校验。 |
| TP05 | :91–94 precision、amp、early_stopping_enabled 分别独立控件，:44–55 仅按权限/保存态禁用 | R 核验 fp32+AMP、关闭早停后 patience 的显示和冻结语义；不能仅靠 hint 文案当联动或验证。 |
| TP06 | :31–65 首次/迭代均渲染 resource.profile，实际 v-model 是同一个 mode 级字段 | P/R 两处资源选择共用值符合 mode 级合同的可能性，不能说配置分阶段独立。验证联动及是否误导，明确它属于全模式共享而非每阶段覆盖。 |
| TP07 | :22–26 刷新与恢复默认；:107–113 load 覆盖 draft，:118–121 默认仅本地修改 | R 有未保存提示，但未见此 owner 的丢弃确认。检查编辑后刷新、切 Tab、导航、恢复默认及取消；不得无提示丢合法修改或立即写服务端。 |
| TP08 | :23–25 工具栏 busy 与 saving 分离，保存 loading=saving，:125 save 仅显式检查 canEdit；load 未见并发取消 | R 验证保存中刷新/恢复默认、快速连续请求及迟到 GET/PUT；不能从静态声明直接断言可重复保存，Element Plus loading 可能防止常规点击。 |
| TP09 | :128–137 expected_revision 及冲突检测依错误文本含“其他管理员” | P/R 保留 CAS；HTTP409、其他语言、网络未知结果、成功但响应丢失等场景应明确阻断/核对，不能仅依文本或旧 revision 重试。 |
| TP10 | :78–85 初始 full 模式、三个 Tab；:144–162 10px tabs、卡片虚线分隔、min220px字段网格、11px hint | N/P 核对1440/1280/窄屏、长提示、只读、错误和无数据；平台统一风格的具体旧版资产需再确认，不是任意重设计许可。 |

## R11.5 最新训练合同复核与新需求边界（TC01–TC04）

证据：[TrainingCreate.vue:333–337](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/app/TrainingCreate.vue#L333)、[TrainingCreate.vue:373–381](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/app/TrainingCreate.vue#L373)、[training-api.ts:329–364](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/app/training-api.ts#L329)。

| ID | 证据与判断 | 必须验证 |
|---|---|---|
| TC01 | D/R R9/R10 正式 creation recovery/release 接线缺口仍然成立：recoverNativeTraining:356–364 读取任务 reader_view，验证成功后 clear；:334 recover 调用该函数，未见该路径处理正式未创建身份退役 | 真正未创建、创建中、已创建、已释放、网络未知、重复提交和刷新；不得直接清浏览器 journal 或盲重发。 |
| TC02 | D/R 正式 GT 标签区:376 为 checkbox-group 绑定 draft.newLabelCodes，旧版母模型映射及后端正式 TrainReq 已由 R8–R10 记录；当前重新读片段未见显式 class_id 对照控制 | 检查 smoke/fire、Smoke/Fire、类别顺序反转、重复目标、类别数不一致、继续训练的真实 model.names 和 dataset YAML。显示“类别顺序已由服务端核验”不等于前端已承接显式映射。 |
| TC03 | N 最新提出的隐藏高级标签配置：本次训练标签排序、0/1/2 对应、首字母大小写。旧版同等高级界面证据不足，不计历史 UI 缺失 | 需独立确定本次标签显示名/输出名/class_id映射、继承训练限制、正式GT稳定身份、数据导出、模型输出及新畅联交付的一致性；不改变全局标签或历史版本。当前未验证实现，不能标完成。 |
| TC04 | P/R :333 提交前 JSON draft 签名，:336 草稿变化使确认失效；:337 sessionStorage 恢复机制 | 保留正式草稿、冻结选材及预检；测试草稿变化、二次确认、跳页、标签映射变化和数据 revision 变化。签名的字段范围应覆盖真实新增合同；未读取完整 submit 链，不宣称全部已覆盖。 |

## R11.6 公共控件视觉：真实 CSS 声明逐属性索引（UI01–UI12）

证据：[workspace-tokens.css](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/styles/workspace-tokens.css)、[workspace-controls.css](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/styles/workspace-controls.css)。此处是当前 Vue 已声明样式和核验字段的索引，并非新旧像素报告。两套 Vue 入口共同加载、teleported 浮层也是适用对象；按实际加载顺序和覆盖规则检验。

| ID | 当前源码声明 | 验收对象与边界 |
|---|---|---|
| UI01 | tokens:2–14 背景 #f6f7fa、surface #fff、muted #eef1f6、正文 #172033、次级 #596579、边 #dee4ed、primary #2563eb、深 #1d4ed8、浅 #eff6ff；success #166534、warning #92400e、danger #b91c1c | D/U 不以一套新 token 代替旧版每个真实业务色调；比较正常、危险、选中、禁用、成功、待核验、背景渐变及颜色对比。 |
| UI02 | tokens:15–26 控件/面板8px、弹窗16px，Inter/Microsoft YaHei/Noto Sans CJK SC/system-ui，12/14/21px，行高1.5，字重550/650，控件34px，图标16px | D/U 字体实际回退、中文/英文混排、字重及按钮命中区域，不能把 CSS var 声明当字体真实已加载。 |
| UI03 | tokens:27–36 间距4/8/12/16/24/32px；gutter clamp(16px,1.8vw,24px)；panel/float/dialog 各自 shadow | U 核对旧版真实网格、卡片、边缘、空白、分割线和响应式，尤其旧专用面板不得统一改8px。 |
| UI04 | controls:4–20 focus-visible 2px outline offset2；输入 focus 1px inset+3px浅色 shadow，内部 outline:none；transition 两属性 | P/U 保留焦点可见性，对照鼠标/键盘、下拉关闭、输入错误、焦点移到 disabled、滚动容器裁切。 |
| UI05 | controls:22–32 表头与 hover token、9px单元格垂直 padding、600字重、tag 6px圆角，progress outer 背景 | U 各真实列表同数据核验行高、固定列、长ID省略、tooltip、进度动效及行 hover；不能凭样式截图评价完整业务。 |
| UI06 | controls:34–44 浅色 popper 12px圆角、surface背景及 float shadow、arrow pseudo element；深色使用8px token | U select/cascader/date-picker/tooltip/菜单分别检查层级、边界、箭头位置、遮挡、实际宽高及颜色。不能把一种浮层样式应用所有旧版专用浮层。 |
| UI07 | controls:45–74 下拉 padding4px、选项 radius4px、选中浅蓝、hover inset、disabled muted 及透明hover | U 逐控件打开、搜索、无匹配、多选、清空、长文本、禁用项、键盘导航、选中后关闭或保持。原生 select 与可搜索 combobox 不能只比外形。 |
| UI08 | tokens:37–42 scrim rgba(16,24,40,.43)、frost 白92%、blur4px、140ms/200ms、cubic-bezier(.2,.7,.3,1)；controls:76–79 overlay blur(var) | D/U 真实毛玻璃必须测背景、alpha、backdrop-filter、遮罩栈。旧版不同业务弹层 blur 值可能不同，不应该全局只加4px或统一扩大。 |
| UI09 | controls:80–100 普通 dialog margin-top=min(8dvh,64px)、max-width=100%-24px、max-height=100dvh-min(16dvh,128px)，header padding16/48/14/20，body16/20，内部滚动 | D/U 与旧版专用弹窗（例如训练创建94dvh）分别核对；标题/关闭按钮位置、滚动归属、背景滚动锁、短窗/长窗、嵌套和窗口缩放。 |
| UI10 | controls:103–114 footer 右对齐、wrap、gap8、padding12/20、边框；title17px/650；:132–140 footer 支持半透明+blur | U 验证实际 footer 是否始终可见、取消/确认顺序、sticky 与 flex区别、loading 时按钮位置不跳；背景透明并不证明视觉等价。 |
| UI11 | controls:117–131 drawer 圆角只作用起始/末端边，独立 shadow，body overflow:auto/overscroll contain | D/U 原应为 modal 的业务不能因 drawer 美化通过；对真正应为抽屉的功能比对方向、大小、打开/关闭动效及返回状态。 |
| UI12 | controls:142–151 zoom-in-top duration/easing；reduced-motion 下 dialog animation=.01ms、drawer/overlay/skeleton transition0；tokens:94–96 motion token0 | P/U 分别测 normal/reduced-motion、进入/离开起止、延迟、取消动画、快速连续开关；静态截图禁止动画不能证明动态相同。 |

## R11.7 追加高风险运行场景账本（尚未执行）

以下为根据本轮真实源码差异提炼的隔离执行场景，不是测试结果、不冒充已取得的浏览器证据。每个场景必须保存两端 UI 截图/trace/实际 DOM/CSS、真实请求与回执；新增业务无旧基准时单独验合同。

| 场景 | 操作与数据 | 通过条件 |
|---|---|---|
| X01 | 慢网首次进入训练策略，模拟完整 GET、延迟、500、缺 stage | 不白屏；loading/error 可恢复；旧配置不被错误覆盖 |
| X02 | time=0/0.5/1.5，weight_decay=.0005/.0015；保存重读并创建隔离任务 | 输入、显示、PUT、正式存储与冻结值完全一致 |
| X03 | 两管理员用同 revision 改训练策略；第三方请求保存后断网 | CAS拒绝过期；核对真实结果；不静默覆盖或无证据成功 |
| X04 | 编辑训练策略后刷新、恢复默认、切页及项目 | 明确草稿处理；未点击保存不写服务端 |
| X05 | 视频模式快速切换及上限5000边界 | 估算、共享校验、后端执行语义一致 |
| X06 | 选择两个不同时长视频后关闭重开 | 最新文件时长正确、无迟到结果污染；无残留 blob URL |
| X07 | 正运行视频任务轮询与分页同时触发 | 目标页、焦点、滚动、状态正确；没有隐式丢分页 |
| X08 | 暂存25+帧，选全量排除2张，再跨页查看/刷新 | 成员和计数精确，revision变化安全清除并反馈 |
| X09 | 视频正/负/未处理/Test 用途切换和重复确认 | Test不含负样本；正式任务只处理本次授权成员 |
| X10 | 视频入库请求受理后断网；关闭、重开，查真实回执 | 原请求范围一致，避免重复入库 |
| X11 | 标签有正样本、无目标范围、框数且存在重叠 | 三个统计维度准确可见，未知与0明确不同 |
| X12 | 别名混合分隔符及去重、大小写、快捷键1/9/非法、清空颜色 | 真实 API payload 与读回一致，无静默错误、无 class_id 重排 |
| X13 | 从标签列表逐行统一、批量统一、取消或返回 | 来源预选正确；保留过滤、页码、焦点及草稿；后端影响去重 |
| X14 | Full Audit 后台运行→成功/取消/部分成功/失败 | 当前活动身份正确、终态自动或明确刷新、真实报告出现 |
| X15 | 运行 Full Audit 途中刷新；有多个不同操作类型任务 | 恢复的是正确审计/修复任务，不误认最新终态为活动任务 |
| X16 | 历史样例无 bbox、历史 ID 和当前标签冲突 | 明确历史语义待人工判断，真实证据可查，不能自动推荐错误语义 |
| X17 | AI 模型停用时打开诊断，修改未保存参数后尝试测试 | 诊断读取允许范围明确，推理按真实权限和已保存配置，禁用原因准确 |
| X18 | provider A→B→A、切 Ollama、模拟历史凭据 | 不丢自定义合法 URL，不泄露密钥，不改已冻结任务凭据 |
| X19 | Prompt 新增/编辑/预览，修改标签和模板后保存，模拟响应断开 | 预览明确示例，持久化原模板；未知结果先核验，不盲重建 |
| X20 | 训练未创建身份、已创建身份、正在创建、已退役、迟到 POST | 正式 recovery/release 合同闭合；原身份禁止重复创建 |
| X21 | PT smoke/fire 与正式标签 Smoke/Fire，另设顺序反转和非法重复映射 | 显式类别 ID 映射与实际 dataset YAML、模型类别及冻结合同一致；不改全局GT |
| X22 | 叠加编辑窗/确认/下拉/tooltip，鼠标及键盘各自操作；正常与 reduced-motion | 焦点、遮罩、滚动、点击命中、返回、过渡均符合真实基准；无透明遮罩拦截 |

## R11.8 方法依据及终审边界

本次实际重新查阅 Playwright 官方 [Auto-waiting / actionability](https://playwright.dev/docs/actionability) 与 W3C [Combobox Pattern](https://www.w3.org/WAI/ARIA/apg/patterns/combobox/)。外部资料只作为验证方法，不作为私有项目源码或实测证明。普通点击必须验证控件真实可见、稳定、可接收事件、启用；`force:true` 不能代替实际点击验收。对可搜索下拉检查展开、键盘导航、Escape、值保留、焦点回退和可访问状态；不将全部自定义控件强行统一成 combobox。继续沿用 R10 同环境视觉、动效、请求和业务结果分开验收规则。

R11 编号共74条（17 VD + 17 LG + 14 AM + 10 TP + 4 TC + 12 UI），追加22个待执行场景。这74条含 R9/R10 深化、纠错、保留能力、风险及验证索引，不是74个新缺陷。未建立全站所有活跃控件/条件状态的完整分母，不能给出虚假百分比。当前未新增任何双端运行期复现；未实际测得像素差异、颜色值或动效时长；未逐 job 解包最新 CI 图像；部分候选源码路径404已披露；此前未取得可执行的完整隔离双端环境是阻断完整终审的关键。若继续只读源码，须针对实际 owner 和未闭合操作补证，而不是不断复制历史条目。最终仍需固定双端运行环境、同数据角色及字体、旧版真实入口排除 Vue handoff、全量实际控件和状态清册，完成同状态配对截图、CSS computed style、动效和真实操作回执。不能以增加报告篇幅代替这些证据。

**R11 结论：仍不予 UI/UX 最终验收。** 优先运行核验训练策略初始渲染与数值精度、正式训练恢复及类别映射、标签审计自动更新/历史任务恢复、别名投影、视频帧预览及分页、AI 配置内联测试路径与未知回执。当前所有已确认的视觉/交互差异均按最新正确业务合同修复；不制作开发提示词，不改变用户未授权的产品设计，不触碰生产。

---

# R1–R10 累计原文（完整保留，历史事实以对应 SHA 和日期为准）

以下内容为用户上传的 R10 原始文件，保持原文和顺序。最新状态及本轮纠错以 R11 首部为准。

# 畅联云算法训练平台｜Vue UI / UX 全量独立审计总报告 R10

**2026-12-08（UTC+8）｜最新结论：不予验收；运行期全量审计未闭合。**

- 仓库：`jorsamj/aixunlianpingtai`；分支 `feature/external-algorithm-publishing`；PR #18 Open Draft。
- 本轮固定 SHA：`74bd0619748f7afda888838da85f6d2444a69d5d`；前轮 `6ddd06d98b159d42819d59663ff7761da0bc332d`。
- 用户的验收目标：旧版真实产品是视觉、布局、颜色、色调、毛玻璃、渐变、阴影、边框、圆角、动效、按钮、下拉、所有弹窗及所有 UX 操作的基准；Vue 技术迁移不等于重设计。最新正确业务合同优先于旧版缺陷。
- 本文件为唯一累计底稿，R10 置于最前，后附完整 R9 原文（包含 R1–R9 历史记录）。历史章节各自的 SHA/CI/数量均是历史事实，不得当成当前状态；R9 原文件首部误保留 R8 元数据，本次统一以这里的 R10 首部为准。没有修改仓库、部署、真实外部调用、生产数据库、GPU 任务或正式 OSS/NAS 操作。
- 标记：D=源码可确认差异；P=已有承接；R=静态风险，未运行复现；U=证据不足/待确认；C=CI 独立阻断；N=新增能力/合同，不应寻找虚构旧版基准。D 不是运行通过证明。未在当前页面找到入口，不等于全平台绝对不存在。

## R10.0 最新提交与历史结论校正

[GitHub 比较](https://github.com/jorsamj/aixunlianpingtai/compare/6ddd06d98b159d42819d59663ff7761da0bc332d...74bd0619748f7afda888838da85f6d2444a69d5d)。远端新增十个提交，完整变更清单不含 `frontend/src/`：

| SHA | 实际提交内容（摘要） |
|---|---|
| 86924e40 | Sophon CI 依赖 tqdm、区分 numeric compare 能力 |
| 34f5578f | 正式注册恢复路由和 release 写权限 |
| d4174b1d | 浏览器恢复测试夹具接入正式恢复/退役 API |
| eb521ca7 | 母模型显式类别映射 HTTP/PREPARE/冻结 schema 测试 |
| 38012cdb | 隔离环境训练创建等待真实请求结束再断言关闭 |
| 288bf98e | 远程转换 CI 安装 tqdm |
| b10f5bc1 | 测试身份退役后的迟到 POST 不得创建 |
| b0e0db84 | 创建恢复与释放判定 owner 统一 |
| affba439 | 可提供参考能力的 SDK 数值预检失败时 fail closed |
| 74bd0619 | 测试类别映射投影到真实 dataset YAML 并拒绝冲突 |

必须更正历史 R8 对 Vue 质量中心 Tab 的描述：当前 `QualityCentre.vue:24,159–160` 实际含第四个“智能审计”Tab，已挂载 `SmartAudit`，不是只有三个，也不是智能审计整个功能缺失。当前旧版总览正式两个 Tab 的纠错继续有效。R10 所列业务差异仅限明确核对过的源码。

## R10.1 AI 自动标注创建及任务入口（A01–A16）

源码：[旧版创建](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/static/app.js#L5138)、[参考与试跑](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/static/app.js#L5150)、[Vue](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/app/AiCreate.vue#L319)。

| ID | 旧版 owner / 交互 | Vue owner / 当前证据 | 判定及验收 |
|---|---|---|---|
| A01 | app.js:5138 modal 创建 | AiCreate.vue 独立路由 main.ts:58 附近 | D 宿主、关闭返回、草稿、背景及滚动不等价 |
| A02 | app.js:5089/5138 输入后260ms搜索 | AiCreate:319–327 查询表单 | D 搜索触发、加载与取消对照 |
| A03 | app.js:5138 标注状态含partial | AiCreate:323–324 stateNames | U 逐值核查请求，不能把状态名等同于范围 |
| A04 | 素材图库与选材 | AiCreate:332–350 选本页、冻结全部、清除、分页 | P 保留服务端冻结、排除和正式身份 |
| A05 | app.js:5150 专用已选摘要 | AiCreate:281–285 摘要数据 | D/U 比较实际摘要布局、统计口径和位置 |
| A06 | app.js:5138 模型、标签专用选择区 | AiCreate:355–359 可搜索下拉/多选 | D 对照选择、标签过滤和选中态 |
| A07 | app.js:5090–5111,5153 参考图独立搜索/分页 | AiCreate:343–347 当前素材卡片设置参考 | D 独立参考图库入口未见；保留真实模型不读取参考图的说明 |
| A08 | app.js:4969,5138 恢复模板原文 | AiCreate:362–374 仅模板及渲染控件 | D 未见同等显式恢复按钮；不要清除未授权修改 |
| A09 | app.js:4971–4972 自动延迟预览 | AiCreate:107,374 手动renderPrompt | D 触发方式，需核对防过时响应及加载 |
| A10 | app.js:5138 Prompt rows=7 | AiCreate:372 rows=4 | D 控件高度声明差异，不代表最终像素值 |
| A11 | app.js:5138 threshold step=.01 default=.45 | AiCreate:29,361 step=.05 default=.45 | D 步长不同；手工输入精度及实际提交仍须实测 |
| A12 | app.js:5138 instruction maxlength=2000 | AiCreate:373 无同等 maxlength 声明 | D/U 前端控件差异，后端约束不推断 |
| A13 | app.js:5155 单图选择+试跑工作台 | AiCreate:342,380–391 单图试跑及1120px对比窗 | P/D 同图、候选框、取消等待、无正式写入，容器待对照 |
| A14 | 旧版创建提交前核验 | AiCreate:396–406 核对配置范围、确认创建 | P 真实回执、失败恢复，不可仅为减少点击删除安全核验 |
| A15 | 任务入口/原工作台 | AiTasks.vue:208,252 原完整自动标注/原工作台 | D 明确兼容链接；验证功能是否原生闭合，不直接推定全部缺失 |
| A16 | 单图/参考选择、配置变更 | AiCreate:275 watch invalidation | P/U 核验变更使原确认失效，刷新/路由返回、提交未知、无额外重复请求 |

## R10.2 自动清洗创建、图片及标注质量报告（CL01–CL17）

源码：[旧版卡片](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/static/app.js#L4776)、[旧版报告](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/static/app.js#L4861)、[Vue结果](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/app/NativeCleaning.vue#L442)、[Vue创建](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/app/NativeCleaning.vue#L525)。

| ID | 旧版 | Vue | 判定及验收 |
|---|---|---|---|
| CL01 | app.js:3608 创建专用范围卡片弹窗 | NativeCleaning:525–552 850px弹窗+radio/fieldset | D 承载仍是弹窗，视觉与范围选择方式不同 |
| CL02 | 全部/选定图片/选定标签 | NativeCleaning:535–550 三种范围 | P 逐个验证正式 annotation_state |
| CL03 | 选材范围 | NativeCleaning:537–545 复选框、页内全选反选、筛选全选、排除 | P/U 500排除上限需按合同验证，不能擅自放宽 |
| CL04 | 执行资源与调度 | NativeCleaning:553–563 local/agent、auto/node、normal/front/preempt | P 权限及资源可用性按真实服务端 |
| CL05 | app.js:4861–4883 专用详情 modal | NativeCleaning:423–500 页面内结果 | D 弹窗层级、关闭和返回状态改变 |
| CL06 | 图片/标注质量Tab带数量 | NativeCleaning:442,465 附近普通Tab | D 数量、标签、选中态还原 |
| CL07 | 扫描/通过/需复核/失败 四指标 | NativeCleaning:443 已扫描/建议剔除/失败 | D 指标不同；建议剔除≠全部需复核 |
| CL08 | 本次规则标签和问题分布数量百分比 | NativeCleaning:442–464 未见同等区域 | D 核验服务端口径，不用本页计数冒充全量 |
| CL09 | app.js:4776–4780 缩略图卡片、状态、来源、问题标签 | NativeCleaning:448–460 文件名链接和表格 | D 图像直接复核退化，回到原视觉结构 |
| CL10 | app.js:5936–5938 全选/反选装饰逻辑 | NativeCleaning:448–456 逐项checkbox | U 旧装饰正式可达性、范围及删除安全待核验；不能盲目全选危险项 |
| CL11 | 建议剔除默认选择、过滤不改变集合 | NativeCleaning:450–453 已选集合 | P/U 跨页、筛选及失败状态精确验证 |
| CL12 | 标注质量KPI含合法负样本 | NativeCleaning:465–479 摘要三个指标 | D 未见同等合法负样本指标，未知不可伪造0 |
| CL13 | Provenance标签、Class Balance条形、问题标签 | NativeCleaning:469–472 文字列表 | D 专用视觉统计差异 |
| CL14 | 5×5空间热力图专用 CSS | NativeCleaning:473 黑色透明度网格 | P/D 数据已有，色阶、图例和响应式对照 |
| CL15 | 标注质量逐图复核 | NativeCleaning:475–479 图片ID/问题表格 | D/U 原图、GT及返回标注入口核验 |
| CL16 | 人工确认剔除/保留 | NativeCleaning:483–520 正式删除计划、回执和保留 | P/N 保留最新安全预检、恢复、禁止默认删除 |
| CL17 | 列表/失败详情及重试 | NativeCleaning:403–438,500 完整/原任务链接 | P/D 已有停止、重试、日志；原生承接及返回状态需实测 |

## R10.3 智能素材质量分析（SA01–SA10）

源码：[旧版模块](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/static/modules/smart-material-audit.js#L147)、[Vue范围](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/app/SmartAudit.vue#L71)、[Vue详情](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/app/SmartAudit.vue#L270)。

| ID | 旧版 | Vue | 判定及验收 |
|---|---|---|---|
| SA01 | smart-material-audit.js:147–156 从材料/标签入口打开弹窗 | QualityCentre.vue:159–160 第四Tab 智能审计 | D 宿主、上下文不同；纠正R8三Tab遗漏 |
| SA02 | 同:151–156 FILTERED/ALL/SELECTED/CURRENT_PAGE | SmartAudit:71–78 固定 `{scope:'FILTERED',filters:{}}` | D/R 无用户范围控制；真实服务端选材集合未实测，禁止默认将全库当已选 |
| SA03 | 继承 imageIds/filters/pageIds | SmartAudit:71–78 无同等上下文参数 | D 从素材/标签进入需传准确选择身份，旧过滤语义不得混淆 |
| SA04 | 预览、创建、取消、重试、刷新 | SmartAudit:202–204,235–237 | P 保留只读、上限、冻结回执与取消 |
| SA05 | 可选可信模型证据 | SmartAudit:219–227 模型分页 | P 不选模型时漏检/泄漏相关检查未知，不伪造正常 |
| SA06 | smart-material-audit:111 GT/预测开关、缩放、适应窗口 | SmartAudit:276–280 原图 img+图注 | D 当前详情未见同等叠层或工具 |
| SA07 | smart-material-audit:103,138 高级评测/困难样本入口 | SmartAudit:282–285 正式标注、素材详情 | D 未见等价高级评测直达；身份和返回路径需核验 |
| SA08 | smart-material-audit:127 三种人工复核 | SmartAudit:288–293 三种+已保存修正 | P/N 新修正状态必须依赖新正式GT版本 |
| SA09 | 历史任务与标注摘要 | SmartAudit:230–268 当前任务、候选分页；旧版:60–84 | U 任务历史范围、刷新后恢复及来源页摘要仍需完整对照 |
| SA10 | 三栏专业分析工作台 | SmartAudit 当前候选/详情容器 | U 布局、滚动、图像比例、选中、加载与毛玻璃以实际运行值为准 |

SA02 是高优先级功能差异。并非声称服务端已经错误扫描全库；预检请求固定空筛选是事实，必须用隔离样本集合验证最终冻结成员。智能分析只读、不得自动改GT、删素材或改变训练准入。

## R10.4 ZIP 完整流程与兼容宿主（Z01–Z16）

源码：[Vue ZIP owner](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/app/ZipImport.vue#L58)、[旧Runtime映射](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/static/modules/zip-import-runtime.js#L701)、[完成后四操作](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/static/modules/zip-import-runtime.js#L770)。

**重要澄清：** Vue 在 `ZipImport.vue:6,8–10,183–205` 真实导入旧 `zip-review-presentation.css`、Uppy adapter 和 `installZipImportRuntime`。因此下列映射、归集及确认操作不能仅因 Vue SFC template 没有对应按钮就判为缺失。审计须追到共享 Runtime 实际分支及宿主回调；架构上这仍然是旧 DOM Runtime 的适配，不是全部原生 Vue 控件。共享业务 owner 可保留，最终是否保留这个 DOM 宿主是需明确的架构选择，不能重新引入整套旧页作为掩饰。

| ID | 核对对象 | 证据 | 判定/验收 |
|---|---|---|---|
| Z01 | 上传模式/暂停续传 | ZipImport:227–242,284；Uppy adapter | P/D 任务列表和上传控件已有，原弹窗及后台任务浮窗未证明等价 |
| Z02 | 唯一任务 owner | ZipImport:44–48,180–211；native-zip-import-ownership.spec.ts:16,53 | P 已有单owner、unmount清理测试；实际传输跨页存续另验 |
| Z03 | 原始类别、平台标签与搜索 | runtime:719–756 | P 共享实现；验证显式映射、无自动暗改标签 |
| Z04 | 原图和框样例 | runtime:1011–1040 | P 共享样例、缓存、失败标识；不能误报缺失 |
| Z05 | 正/负混合用途 | runtime:721–723,757 | P 核验负样本无错误标签合并、Train-only |
| Z06 | 无标注图片用途 | runtime:570–586 | P/U 真实无标注组、Test可见且不得错误当负样本 |
| Z07 | 文件夹归集、搜索多选和批量 | runtime:626–639 | P/U 目录分页、跨页选择及正式归集回执 |
| Z08 | 新建标签 | runtime:724–725 条件调用旧inline creator或待创建内联表单 | D/R Vue未见注册该旧全局函数，可能走另一承载方式；须实测，不判功能全失 |
| Z09 | 稍后处理/取消/确认 | runtime:704,765 | P/U 区分关闭、取消整个任务、真正提交；恢复同一任务 |
| Z10 | 新弹窗宿主 | ZipImport:58–98,333–341 | D 独立 fixed 遮罩、z3000、blur4、1120px上限；与旧版实际生效样式对照 |
| Z11 | 嵌套层/焦点 | ZipImport:69–97 root.replaceChildren、ESC、Tab循环、恢复触发焦点 | P/R 已有焦点处理；替换全部子层可能影响多级弹窗/返回；需实际可达性验证 |
| Z12 | 完成后 AI 预标注 | runtime:785–792 调用 window.createAiLabel429；ZipImport:52–53,150–154 无注册 | D/R 共享结果面板按钮与 SPA 路由未见适配；列表另有原生“生成 AI 候选”链接，不能说整个功能缺失 |
| Z13 | 完成后质量检查 | runtime:798–799 调用 showImportReview412 | R 适配未见；需核实同一批次范围的原生入口 |
| Z14 | 完成后人工标注 | runtime:795–797 调用 openImportManualAnnotation429 | R 适配未见；需核验批次身份及真实返回 |
| Z15 | 暂存素材库 | runtime:794 调用 setPage；ZipImport:152 仅 compat.page 赋值 | D/R 不是 router.push；需实测是否实际回素材库；列表 viewImported:145 是独立原生路径 |
| Z16 | 完成报告/归集重试/异常状态 | runtime:770–783；ZipImport:131–145,280–284 | P/U 查看原回执及逐组重试，不得重复入库或假称清理成功 |

Z12–15 必须直接点击**结果弹窗内**四个按钮验证，不得只测试任务表格里的另外一个可用链接。原来的后处理入口可保留新安全规则，不能静默退回旧版或丢失批次身份。

## R10.5 算法生命周期与版本回退（LC01–LC10）

源码：[旧版版本列表](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/static/modules/algorithm-list-runtime.js#L529)、[旧版回退](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/static/app.js#L117)、[Vue版本操作](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/app/Algorithms.vue#L488)、[删除预检](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/components/AlgorithmCatalogOperations.vue)。

| ID | 核对对象 | 证据/差异 | 判定及验收 |
|---|---|---|---|
| LC01 | 算法删除 | app.js:7395 delAlgorithm 提交 DELETE；Algorithms:463 删除算法打开 CatalogOperations | D 入口不同 |
| LC02 | 删除算法确认 | AlgorithmCatalogOperations:20–32 GET deletion-preflight，56–79 仅展示/刷新，无提交 DELETE | D/R 已查窗口无法提交删除；需在后端允许条件下实测；禁止绕过引用保护 |
| LC03 | 版本回退入口 | algorithm-list-runtime:539–540 回退直接按钮；Algorithms:502–503 更多菜单 | D 增加操作层级；只允许服务端指定合法相邻目标 |
| LC04 | 回退视觉 | app.js:118 version-rollback-flow 将删除→回到；AlgorithmLifecycleDialog:44–46 文本段落 | D 恢复版本关系视觉，不能误写目标版本 |
| LC05 | 回退请求 | algorithm-lifecycle.ts:49–53 expected_current_version_id / delete_current_version:true | P CAS及正式回执保持 |
| LC06 | 版本删除 | Vue更多菜单和确认弹窗 | P/U 仅合法非当前版本，训练、转换、部署及反馈引用保护 |
| LC07 | 外部退役预检 | algorithm-list-runtime:537–538 本来就链接 `/app/#/…retirement=…`；Algorithms:377–380,553 | P 旧版与Vue共享该组件，不得报成迁移丢失 |
| LC08 | 外部正式退役 | AlgorithmRetirementDiagnostics:47,190–197 明示未开放，确认按钮disabled | U 产品/后端执行授权独立核验；不能把安全禁用当普通UI缺陷或强行启用 |
| LC09 | 清理历史及重试 | AlgorithmCatalogOperations:39–48,65–78；algorithm-lifecycle.ts:37–42 | P 正式 operation_id、deleted_version_id 核验，失败可追溯，禁止盲目重复 |
| LC10 | 未知结果恢复 | Algorithms:127–148 actor/project scoped sessionStorage；LifecycleDialog:40–56 | P/U 需验证刷新/退出/项目切换/并发与清理结果；区分本地版本、外部版本及独占产物 |

版本回退与新畅联/OSS联动必须按最新正式安全合同处理。旧版历史文案不能证明远端执行已经开放，更不能在审计中实际删除任何模型/对象。

## R10.6 全局会话、权限、项目切换及异常路径（AU01–AU12）

源码：[App 外壳](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/app/App.vue#L22)、[Router](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/app/main.ts#L20)、[HTTP](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/frontend/src/app/http.ts)、[旧版页头](https://github.com/jorsamj/aixunlianpingtai/blob/74bd0619748f7afda888838da85f6d2444a69d5d/static/index.html#L45)。

| ID | 对象 | 当前事实 | 判定及验收 |
|---|---|---|---|
| AU01 | 登录 | main.ts:25–28 读取正式会话并复用 auth-session.js；http.ts:2 原登录页next | P 保留旧登录视觉及真实会话更新；不说登录页已迁移/丢失 |
| AU02 | 会话缓存 | main.ts:22–34 ready Promise 成功后复用 | P/R 不会每次导航都重新取项目；角色/项目权限动态变化的恢复需验证，不能推定越权 |
| AU03 | 用户身份显示 | static/index.html:52–55 头像、姓名、登录状态；App:90–91 头像图标+用户名 | D 恢复展示及状态，不展示敏感token |
| AU04 | 顶部刷新及版本号 | static/index.html:51,56；App:84–92 无同等全局控件 | D 恢复当前页刷新及正式版本来源，不显示硬编码版本 |
| AU05 | 项目下拉 | App:87–89 filterable选择 | P/U 旧版正式入口及是否存在项目切换等价基准需核验，保留项目权限 |
| AU06 | 项目切换路由 | App:22–33 landing/fallback，不携带原 query | P/U 防止跨项目使用旧实体ID是合理保护；验证返回、草稿、正在提交、上传等场景 |
| AU07 | 组件作用域 | App:101 RouterView key = route.path，训练创建用fullPath | P/R 项目/路由变化会重新挂载；同路径query变化的详情更新及退出未保存数据逐项验 |
| AU08 | 退出 | App:66 仅immersive时发workspace-before-logout；常规退出直接POST | R 其他表单草稿、未完成回执、后台任务退出保护需核验，不能推断数据已丢 |
| AU09 | 无项目/无权项目 | main.ts:36,74,77–82 根页、not-found、project校验 | P/U 核验错误态、无项目状态、重新登录，不能绕过服务端授权 |
| AU10 | 非JSON HTTP失败 | http.ts:15 先response.json，再:16判断401/错误；text版本先读取text | R 若401或502返回HTML/空体，可能跳过JSON分支登录/友好错误处理；需实测响应组合 |
| AU11 | 旧页兼容入口 | App:48,96–99 legacy-page；demo独立链接:79 | D/U 正式业务不能依赖原页才能完成；独立业务演示是否迁移需独立授权 |
| AU12 | 低权限/只读/错误路由 | main.ts:77–82，实际API各自写权限 | U 同角色核验按钮可见/禁用及403；禁止测试越权破坏生产，禁止把前端隐藏当授权 |

## R10.7 本轮路由再核对及全站验收账本

`frontend/src/app/main.ts:35–74` 的正式 route 名称重新核对如下，含首页和错误/兼容路径。不是每条路由的运行验收。此前 R4 路由计数口径保留历史，不把共享组件、嵌入式页面和独立SPA重复统计为唯一产品页面。

| 区域 | 实际命名路由 | 当前证据覆盖 |
|---|---|---|
| 算法 | algorithms, version-report, version-conversions, version-delivery-native | R1–R10 定向源审计 |
| 素材 | materials, public-negative-pool, algorithm-negative-pool, material-upload, material-zip-import, upload-tasks, formal-annotation, labels | R1–R10 定向源审计 |
| 任务 | training-tasks, training-create, training-report, ai-tasks, ai-create, native-cleaning, ai-review-native, video-tasks | R1–R10 定向源审计 |
| 质量 | overview, quality-centre, scenario-validation | R8/R10，独立评测嵌入报告/组件 |
| 转换 | conversion-environment, conversion-create-native, conversion-detail-native | R6/R9 |
| 资源 | service-nodes-native, training-environments-native, training-presets | R7/R9 |
| 配置 | ai-configuration, storage-management, changlian-data | R6/R7/R9 |
| 外部 | external-publish-native, platform-integration, external-migration, migration-center | R6/R7 |
| 其他 | legacy, not-found, 未命名首页 `/` | R10；legacy不是独立原生业务完成证据 |

跨页面操作必须记录来源、目标、作用域、容器类型（modal/drawer/popover/inline/route）、路由与query、可见条件、焦点、滚动、筛选、选中、草稿、请求 method/path/payload/response、取消及恢复。不得把组件数量当成功功能数，或以全量页面主菜单覆盖代替全量条件分支。

本轮 81 条编号记录（16+17+10+16+10+12），有 D/P/R/U/N 混合，不是81个确认缺陷；实际运行期未新增复现。前面的历史差异矩阵仍要继续用同环境取证归并，不能对每一项自动标记为已经运行验证。

## R10.8 最新 CI 真实快照

本轮查询固定 SHA：push 返回11项（9 success,1 skipped,1 in_progress）；pull_request 返回22项（21 success,1 in_progress）。仅为当时API返回的 workflow 集合，非所有可能的 workflow 或 job 分母。

- [Frontend Runtime Stabilization 47988439514](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47988439514)：进行中，R9的17失败是旧SHA，不能当成当前失败或宣称已全部解决。
- [Remote Conversion Runtime push 47988439552](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47988439552) 与 [PR 47988448509](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47988448509) 均成功。
- [Remote Training Runtime push 47988439565](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47988439565) 与 [PR 47988448070](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47988448070) 均成功。
- 本轮没有查到当前返回集合内失败项；不能宣称整个 CI 全绿。R9 SQL Store 路由白名单历史失败已出现相关提交修复，本轮未核验该特定 workflow 的最终结果。
- R9 的两个最新前端承接缺口仍需核对：`base_label_mapping`、正式 creation recovery/release。新增提交没有修改 frontend/src，后端 CI 修复不能自动视为 Vue 接线完成。

## R10.9 全量审计究竟还缺什么（执行台账，而非通过声明）

主要模块均已有至少定向源码审计；但真实旧版的活跃函数绑定、所有 CSS 覆盖顺序、所有条件态按钮和全部操作证据仍未形成完整闭合分母。必须区分“模块已阅读”和“每一控件每一状态已通过”。

| 审计门槛 | 当前证据 | 尚未完成的实际工作 |
|---|---|---|
| 基准身份 | 多轮固定SHA、文件树、旧CI轨迹 | 同一最新SHA真正旧入口与独立SPA、统一后端与夹具；旧入口内Vue handoff必须分开标记 |
| 页面及控件 | 103 Vue组件历史结构扫描、各轮具体记录 | 全部生效DOM、权限/数据/flags组合、嵌套和条件入口唯一清册；核实每个事件实际owner |
| CSS视觉 | 多种专用样式声明已定位 | 每项实际computed style、字体及加载、边界矩形、背景、伪元素、渐变、阴影、边框、backdrop-filter、z-index、滚动、hover/focus/active/disabled |
| 静态像素 | 历史53张CI截图、6组轨迹的代表性画面 | 一致OS/浏览器/字体/DPR/数据/窗口/状态下逐页与逐弹层原图、新图、diff；不以任意容差通过 |
| 动效 | 已识别原CSS动画与transition声明 | 开启动画的时长、延迟、缓动、位移、透明度、滚动及进度；静态截图禁动画不能代替 |
| UX/功能 | 控件级具体源码差异及历史网络证据 | 每条路径实操，包括重复点击、焦点返回、ESC、嵌套、返回列表/刷新/跨页/项目切换、异常/空/加载/未知/低权限；请求及回执逐个核实 |
| 安全 | 多个新合同已定位 | 训练选材及终身Test隔离、负样本Train-only、GT、SEL冻结、公共PT资格、类别映射、正式回执、版本退役及存储保护全部不可退化 |
| 性能 | 历史测试合同 | 真实分页、首次进入、短时间回访、长列表、任务轮询、取消过时响应；不能用无界加载换视觉一致 |
| 工程交付 | 当前远端固定SHA、CI快照 | 独立Vue真实业务路由闭合；保留旧版参照及回退；不允许用原页面/整个static/app.js伪装完成 |

外部技术参考（用于验收方法，不作为该项目已经通过的证据）：
- https://playwright.dev/docs/test-snapshots — 同环境比较、基准截图及差异。
- https://playwright.dev/docs/api/class-locatorassertions — animations、threshold 等截图属性。
- https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/ — 模态对话框焦点、关闭及键盘行为。
- https://www.w3.org/WAI/WCAG22/Techniques/html/H102 — 关闭后恢复触发焦点。

建议所有稳定像素默认零差异；阈值、遮罩或新需求导致例外必须有单项证据和授权。必须保持原有毛玻璃，不是给所有控件统一增加模糊，也不能为了严格复刻而恢复已确认的功能缺陷。对新增无旧页面的功能，使用真实旧版设计资产并标注需要用户确认的视觉方案。

**R10结论：** 当前可以确认多项源码层产品退化以及承接缺口，仍不予验收。没有取得当前SHA两套完整可执行服务、同环境逐状态截图、全量事件运行记录。此前尝试拉取完整仓库/运行轨迹服务受访问限制，当前工具可读源码和CI但未启动双端。没有新运行期实测，不宣称100%完成，不给无分母完成率，不编写开发提示词。

---

# R1–R9 历史累计底稿（完整保留原文件）

以下为 R9 文件的原文，包括其历史 R8 首部元数据。当前结论以 R10 首部与 R10.0、R10.8 为准，旧章节的历史时间、SHA、CI、结论及纠错记录保留追溯价值。

# 畅联云算法训练平台｜Vue UI / UX 全量独立审计总报告

**报告日期：2026-12-08｜整合版 R8｜结论：不予验收；全量运行审计尚未完成**

- 仓库：`jorsamj/aixunlianpingtai`；分支：`feature/external-algorithm-publishing`；PR #18：Open Draft。
- 历史证据基线：`9443aa89cabc4c205d748760a98544ac8b095621`。
- 最新核对的远端：`4549390680c77116ae0575517da7574b8902c601`。
- 范围：只读源码、CI、截图、轨迹及产品体验审计。未修改仓库、未部署、未操作真实新畅联、A800、生产数据库、正式 OSS/NAS。
- 本文为统一整合交接文件，完整保留 R7 及此前各轮历史内容，并在前部增加 R8 的最新基线、CI 快照和 46 项控件/行为对照；历史结论以较新章节覆盖。包含此前审计、路由清点及原始轨迹 CSV 数据的可读表格。图像和轨迹二进制证据通过原 CI Artifact 编号定位，并非本文件内嵌图片。此文件不是开发提示词，也不是最终验收通过证明。

## R8. 第八轮独立审计：总览、质量中心、场景实测、高级评测、报告（2026-12-08）

### R8.0 基线、证据口径及纠错

PR #18 HEAD `4549390680c77116ae0575517da7574b8902c601`，Open Draft。[R7→R8 实际差异](https://github.com/jorsamj/aixunlianpingtai/compare/aba76c280fb4259b5edd3f509705eb667e1c72c1...4549390680c77116ae0575517da7574b8902c601)。新增6个提交：ea535d6a（旧版正式版本基座及来源）、c30daec6（逐版本证据与 creation_base）、e6263a4e（CI夹具与CAS）、ef80d2fb（相对外部权重、缓存及摘要冲突）、e600ff2e（每个原始PT及stored_path角色）、45493906（显式母模型类别映射）。变更文件清单没有 frontend/src/；不能把旧版和后端的修复自动算为独立Vue承接完成。当前不评价生产修复效果。

D=源码可证差异（不意味着已运行复现）；S=已有能力；U=待运行/全链路/业务授权核验。以下46条记录不是46个已证实缺陷。所有链接均固定到本轮 SHA；本轮未新增双端运行证据。历史报告保留，较新证据覆盖旧结论。

**纠正历史记录：** 当前 `overview-tabs.js` L3–6 仅定义算法一张图、算力一张图两个Tab。历史“三个Tab”描述不作为当前基准。质量中心则有三个旧版Tab，二者不可混淆。旧版总览 L313–325 有连续三次点击切换演示模式的逻辑；演示数据必须明确标识，是否保留隐藏入口由用户确认，不可作为生产统计。旧版部分质量指标缺失时使用0的表现不自动复刻；未知数据必须按最新事实合同显示。

### R8.1 总览（10项）

依据：[旧版总览 L3](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/static/modules/overview-tabs.js#L3)、[L110](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/static/modules/overview-tabs.js#L110)、[L148](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/static/modules/overview-tabs.js#L148)、[Vue L97](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/frontend/src/app/Overview.vue#L97)。

| ID | 旧版 | Vue | 判定及验收 |
|---|---|---|---|
| R8-O01 | 两个总览Tab及标题、当前Tab刷新 | 算法生产总览及分区域刷新 | D：恢复双驾驶舱及当前视图状态 |
| R8-O02 | 算法资产全景介绍、五项KPI | 通用项目生产指标 | D：按真实数据恢复信息组织 |
| R8-O03 | 算法类型数量排行 | 未见同等区域 | D：核对完整排行及无数据状态 |
| R8-O04 | 行业场景分布 | 未见同等区域 | D：核对分类口径、条形布局 |
| R8-O05 | 模型质量排行与算法点击入口 | 未见同等排行 | D：点击身份与返回；不虚构指标 |
| R8-O06 | 算法资产清单、待评测标识 | 未见同等区 | D：保留原范围上限和真实状态 |
| R8-O07 | 待接入指标折叠区 | 未见同等结构 | D/U：缺乏事实源的指标保持未知 |
| R8-O08 | 算力一张图、部署位置四按钮 | 总览未见；节点页另有资源展示 | D：不得把另一个页面算作原总览 |
| R8-O09 | CPU/内存/磁盘/GPU及节点资源驾驶舱 | 近期失败、训练、AI标注等列表 | D/S：新事实能力存在；旧布局承接及额外新功能摆放需核准 |
| R8-O10 | 连续三次点击Tab切换样例数据 | 未见同等入口 | U：明确演示身份、刷新退出；是否迁移须用户确认 |

视觉资产：[overview-tabs.css L2–25](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/static/overview-tabs.css#L2)。头部圆角18px、padding 18px 22px、阴影0 8px 30px #0c23400a；Tab底色#eff3fa、按钮圆角9px、最小高42px、过渡140ms；KPI圆角15px、145°白至浅蓝渐变；栅格间距16px/KPI间距12px；排行条高9px、蓝绿渐变#4e7ce8→#48c1b4；资源渐变#5a91fa→#30c9ad；空状态浅蓝灰、虚线边框。均为源码声明，需测实际覆盖和响应式。

### R8.2 质量中心（7项）

依据：[旧版质量中心 L5542–5595](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/static/app.js#L5542)、[Vue L84–145](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/frontend/src/app/QualityCentre.vue#L84)。

| ID | 旧版 | Vue | 判定及验收 |
|---|---|---|---|
| R8-Q01 | 质量概览/场景算法实测/高级评测 | 质量概览/素材与标注/训练与评测；另有实测路由与旧版链接 | D：原信息架构不一致，不能直接用三个不同Tab替代 |
| R8-Q02 | 数据质量、素材数、有效框、算法平均质量、训练成功率五项KPI | 素材/已标注/框数及覆盖率 | D：核对旧指标的权威性、数值和未记录状态 |
| R8-Q03 | 数据质量雷达图及标注、标签、重复图、低分辨率、无效框、数据体量 | 本页检查图表，不是原全局雷达 | D：对齐指标口径，不以30张样本代替全库 |
| R8-Q04 | 算法质量雷达图 | 概览未见 | D：核对真实算法质量来源 |
| R8-Q05 | 主动开始计算质量指标、缓存及手动刷新 | 概况读取、局部刷新 | D/U：旧接口缓存语义及新读取机制分别验证，不恢复重查询阻塞 |
| R8-Q06 | 场景实测与高级评测在同页切换 | 场景独立路由，高级工作台旧版链接 | D：复刻Tab承载和返回/上下文 |
| R8-Q07 | 质量证据与标注入口 | Vue本页最多30张检查、人工标注与详情链接、近7天任务 | S：保留限定范围、真实统计及新安全成果；与旧工作流最小增量整合 |

### R8.3 场景实测（15项）

依据：[旧工作台 L731–740](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/static/modules/quality-detection-workbench.js#L731)、[三栏证据 L169](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/static/modules/quality-detection-workbench.js#L169)、[复核/反馈 L443](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/static/modules/quality-detection-workbench.js#L443)、[数值验证 L694](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/static/modules/quality-detection-workbench.js#L694)、[Vue创建 L96](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/frontend/src/app/ScenarioValidation.vue#L96)、[Vue界面 L210](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/frontend/src/app/ScenarioValidation.vue#L210)。

| ID | 旧版 | Vue | 判定及验收 |
|---|---|---|---|
| R8-S01 | 同页准确性评测、快速图片检测、转换一致性三个Tab | 新建检测弹窗及任务列表 | D：同一工作台三种模式不等同于单图/批量/A-B创建模式 |
| R8-S02 | A模型卡、添加/移除B模型、A/B/仅B切换 | 模式下拉和二模型表单 | D：对照条件显示及已选模型保持 |
| R8-S03 | 选择图片、选择文件夹 | 文件input及multiple | D：当前模板未见webkitdirectory及单独文件夹选择 |
| R8-S04 | 累加文件列表、逐项移除、清空本次、提交前预览 | chooseInspectImages直接替换数组 | D：原有操作路径和文件预览未承接；需测试重复文件处理 |
| R8-S05 | 批次进度、成功/失败、停止后续检测 | 创建期间createBusy、任务级取消 | D：停止后续提交与取消已提交任务不同；保留创建身份及恢复 |
| R8-S06 | 自动核验有限次数、可手动核验恢复 | 待确认创建身份及核验按钮 | S/U：保留最新回执安全，不把不同恢复方式直接当缺失 |
| R8-S07 | 历史批次列表、按批次查看结果 | 任务表及按批次打开A/B对比 | D/S：批次入口层级、列表状态需对照 |
| R8-S08 | 可信Test报告、逐类指标、完整独立评测入口 | 检测任务页未见准确性面板 | D：恢复正式评测与普通图片推理区分 |
| R8-S09 | 网格/列表、缩略图队列、分页、上下张 | A/B弹窗上下张及表格 | D/S：有上下张，不代表三栏队列等价 |
| R8-S10 | 类别/问题类型、预测框与GT开关、显示阈值 | 比较图与检测框表；未见同等筛选/显示控制 | D：无正式GT场景不得计算TP/FP/FN |
| R8-S11 | 放大、缩小、适应窗口；点框证据联动 | 结果图及框表，未见同等工具 | D：恢复画布、框选中状态、置信度、坐标 |
| R8-S12 | 正确/漏检/误检/框不准/类别错误五个主观复核按钮并POST批次复核 | ScenarioValidation模板未见对应按钮/复核请求 | D：原主观复核不是正式GT评测，也不是生成反馈证据 |
| R8-S13 | 抽检反馈生成证据后打开正式反馈工作台 | 生成反馈证据操作 | D/U：需验证反馈提交下游入口及业务结果，不能把生成等同提交 |
| R8-S14 | 转换一致性Tab，复用快速检测图，阈值/NMS IoU、历史报告 | 当前场景页未见；转换详情另有数值验证 | D：恢复原入口、图片复用及状态，不重复建API |
| R8-S15 | 失败侧重试、任务身份及数据范围 | 已有A/B失败侧重试、任务取消、正式版本选择 | S：保留成功版本准入、批次恢复及防重放，验证真实请求 |

视觉资产：[quality-detection-workbench.css L9–48](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/static/quality-detection-workbench.css#L9)。模型卡padding14×16、圆角12；控件36px/圆角8；六列指标、10px间距；三栏184px/minmax(0,1fr)/260px、最小高460、圆角12；队列两列、8px间距、padding12、最大高650；缩略图4:3、背景#eaf0f7、圆角4；图像分栏A/B，标题高32px；选中框明细#60a5fa边框、#eff6ff背景。实际生效/小窗口/动效待测。

### R8.4 高级评测、报告、独立Test（11项）

依据：[旧高级评测 L8–12](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/static/modules/advanced-evaluation.js#L8)、[L64–74](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/static/modules/advanced-evaluation.js#L64)、[旧训练报告 L474–484](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/static/modules/reports.js#L474)、[Vue训练报告 L176](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/frontend/src/app/NativeTrainingReport.vue#L176)、[Vue高级视图 L75](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/frontend/src/app/NativeEvaluation.vue#L75)、[独立评测工作台 L162](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/frontend/src/components/ModelEvaluationWorkspace.vue#L162)、[评测报告 L350](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/frontend/src/components/ModelEvaluationReport.vue#L350)。

| ID | 旧版 | Vue | 判定及验收 |
|---|---|---|---|
| R8-E01 | 模型深度评测顶层算法、成功版本选择器及冻结基准 | 以算法/版本/任务绑定的报告子视图 | D：保留原入口及版本切换；不可失去项目和正式身份 |
| R8-E02 | 数据可信度/错误诊断/版本对比/复核与迭代 | 类别指标/PR阈值曲线/混淆矩阵/样本/版本对比/困难样本 | D：原Tab分组不同；不是所有功能缺失 |
| R8-E03 | 冻结Test可信状态、历史隔离原因、分页证据卡及类别覆盖 | 冻结身份折叠信息，独立评测资格检查另有组件 | D/U：核对报告阶段历史隔离证据是否完整；不要混淆创建资格检查与既有报告 |
| R8-E04 | 错误诊断三栏、筛选/放缩/选框联动 | 样本预览、FP/FN过滤及详情展开 | D/S：GT与预测框独立开关已实现；未见同等三栏及放缩工具 |
| R8-E05 | 版本比较，按类别筛选及逐样本对比 | 版本选择、可比性核验、同基准比较已有 | S/U：检查逐样本改善/退步及原筛选交互；不可将不可比变成优劣结论 |
| R8-E06 | 复核与迭代工作台 | 独立Test复核570px弹窗、训练迭代入口 | D/S：已有回执核验和反馈能力；承载形式、返回及状态需比对 |
| R8-E07 | 原训练报告四Tab：概览、训练曲线、异常样本、数据与溯源 | 五按钮：训练概况、训练过程、独立评测、样本诊断、训练溯源 | D：还原原结构，保留新增独立评测合同 |
| R8-E08 | 复制ChatGPT分析材料、补充现场描述、预览完整分析文本 | NativeTrainingReport全文件未见同等复制/补充交互 | D：原为本地确定性组装、不上传；需同等Vue入口，不增加外部AI调用 |
| R8-E09 | 原算法报告四Tab与sticky栏 | AlgorithmReport弹窗、完整历史与标签统计仍旧版链接 | D：保留完整历史/标签统计、原Tab及固定栏 |
| R8-E10 | 原独立评测历史报告入口 | ModelEvaluationWorkspace 820px抽屉、ModelEvaluationReport 960px抽屉、选材弹窗 | S/U：新独立评测创建功能不应被历史报告替代；核对新增功能是否有用户认可的交互基准 |
| R8-E11 | 原曲线、混淆矩阵、样本图与报告可信说明 | ECharts真实采样图、冻结预览、截断提示 | S/U：保持真实指标；图例、颜色、字号、坐标轴、Tooltip、点击及缩放同数据实测；不能为像素复刻伪造曲线 |

[算法报告视觉CSS](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/static/algorithm-report-modal.css#L10)：四列统计、12px间距，卡片10px圆角；报告Tab sticky top -1px、gap18px；报告块padding19px 20px；双栏概览gap14px；标签双栏gap8px。Vue图表存在 animation:false 声明（NativeReportCharts），仅说明配置，不能据此判定旧版动效全部丢失。

### R8.5 最新母模型类别映射的承接（3项）

依据：[旧版类别映射 L5398–5436](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/static/app.js#L5398)、[旧版训练请求 L264](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/static/modules/training-draft.js#L264)、[Vue TrainingCreate](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/frontend/src/app/TrainingCreate.vue)、[Vue training-api](https://github.com/jorsamj/aixunlianpingtai/blob/4549390680c77116ae0575517da7574b8902c601/frontend/src/app/training-api.ts)。

| ID | 旧版新增 | Vue | 判定及验收 |
|---|---|---|---|
| R8-M01 | 按母模型原始class_id显示原始类别，目标标签唯一映射 | 未见对应模板/字段 | D：最新功能承接候选；核对原始类别顺序、不修改原PT和全局标签 |
| R8-M02 | 类别数不一致、重复目标、未完成映射时的明确反馈 | 当前组件无同名映射面板 | D/U：验证后端准入与Vue正常/异常分支，不能自行扩展提示；零历史正常不额外提示 |
| R8-M03 | base_label_mapping随训练draft配置发送 | 两个Vue相关文件未找到该字段 | D/U：需要真实payload及训练任务创建、PREPARE验证；不能仅凭关键词搜索证明任何API均不能传递 |

### R8.6 CI、审计边界及下一步

查询固定HEAD：push 返回19个workflow（15成功、4进行中），PR返回22个workflow（17成功、5进行中）。未见 failure，非全绿。[Frontend Runtime 47871198193](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47871198193)、[Remote Training 47871198228](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47871198228)、[PR Remote Training 47871213744](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47871213744) 均为本次查询时进行中。不能据此前SHA的绿色状态放行本SHA。

剩余深度专项：视频切帧、标签治理、AI模型及Prompt配置、转换环境及厂商芯片字典、训练策略；已做初步扫描不等于完成。全量旧版有效函数/入口矩阵、同数据双端逐操作、实际CSS覆盖值、所有浮层层级、图表视觉、静态逐像素和动态时间轴仍未闭合。仍不予Vue UI/UX验收。未改代码、未部署、未新建任务、未访问生产服务、未执行新浏览器测试。保留R1–R7全部原始历史章节，不用新的推断覆盖历史证据。

外部方法依据：[Playwright视觉比较](https://playwright.dev/docs/test-snapshots)、[Page截图动画参数](https://playwright.dev/docs/api/class-page#page-screenshot)。一致浏览器/OS/字体/分辨率/数据；静态像素基准与动态交互分别验收。它们是方法依据，不证明本项目已运行通过。

## R7. 第七轮独立审计：节点、环境、母模型、存储、迁移（2026-12-07）

### R7.0 基线和证据等级

PR #18 HEAD `aba76c280fb4259b5edd3f509705eb667e1c72c1`，Open Draft。相对 R6 前进一个提交 `fix(mother-model): reconcile historical version evidence instead of blocking all uploads`。[compare](https://github.com/jorsamj/aixunlianpingtai/compare/a72941cb6fa954b878ded23b3a761775b05a641b...aba76c280fb4259b5edd3f509705eb667e1c72c1)。实际变更涉及 mother_model_assets.py、runtime_catalog_api.py、runtime_catalog_service.py、旧版 resource-discovery.js、styles.css、测试与交接文档；没有 Vue 源文件修改。此次仅审计前端呈现与调用合同，不对生产母模型修复效果背书。

D=源码可证差异；S=已承接能力；U=待运行或业务适用性验证。以下48条是审计记录（不是48个已证实缺陷）。无本轮新双端运行截图、无生产操作、无代码修改。历史截图不代表该 SHA 当前运行效果。旧版多代 CSS 的最终生效值待测。

### R7.1 服务节点（12项）

依据：[旧卡片和表单 L158–200](https://github.com/jorsamj/aixunlianpingtai/blob/aba76c280fb4259b5edd3f509705eb667e1c72c1/static/modules/service-node-runtime.js#L158)、[旧页面渲染与轮询 L410](https://github.com/jorsamj/aixunlianpingtai/blob/aba76c280fb4259b5edd3f509705eb667e1c72c1/static/modules/service-node-runtime.js#L410)、[Vue创建编辑 L149](https://github.com/jorsamj/aixunlianpingtai/blob/aba76c280fb4259b5edd3f509705eb667e1c72c1/frontend/src/views/ServiceNodesOverview.vue#L149)、[Vue工具栏和表单 L193](https://github.com/jorsamj/aixunlianpingtai/blob/aba76c280fb4259b5edd3f509705eb667e1c72c1/frontend/src/views/ServiceNodesOverview.vue#L193)、[Vue卡片 L29](https://github.com/jorsamj/aixunlianpingtai/blob/aba76c280fb4259b5edd3f509705eb667e1c72c1/frontend/src/components/ServiceNodeCard.vue#L29)。

| ID | 旧版 | Vue | 判定及验收 |
|---|---|---|---|
| R7-N01 | 卡片内测试联通、编辑、停用/启用、轮换、删除 | 全局下拉选节点后执行 | D：恢复逐卡身份绑定、按钮顺序及结果归属；禁止作用于错误节点 |
| R7-N02 | 创建/编辑启用复选框 | 表单无对应字段 | D：验证原启停合同及禁用状态 |
| R7-N03 | 允许能力复选框组 | 创建编辑表单未见；patch仅四项基本字段 | D：P0候选，恢复显式能力选择，保持后端最小权限与fencing |
| R7-N04 | Rockchip快捷配置 | 未见对应按钮 | D：恢复条件显示、预设值、用户确认 |
| R7-N05 | 一次性Token专用窗口，复制Linux等命令 | 行内Token及折叠指引 | D/S：令牌安全仍保留；核对关闭后的清除、复制反馈、作用域 |
| R7-N06 | Rockchip doctor与systemd安装专用命令 | 未见对应入口 | D：核验预检、安装指引及版本兼容，不自动安装 |
| R7-N07 | 卡片网络测试状态及主机名 | 卡片未见同等字段，页面全局actionResult | D：结果按node_id持有，核验同时多节点状态 |
| R7-N08 | CPU、内存、磁盘三种资源计量 | CPU/内存计量；磁盘空闲放折叠区 | D：磁盘不是完全丢失，恢复原显示层级 |
| R7-N09 | GPU专用卡片与资源、Worker和任务双列 | GPU条与折叠任务段 | D/S：保留事实，核对尺寸、布局、滚动、颜色 |
| R7-N10 | Agent PID/RSS/线程、文件句柄、Rockchip运行时 | 卡片模板未见对应展示 | D：按实际遥测返回展示，缺失不能填0 |
| R7-N11 | 缓存快照与armPoll | Vue页面文案手动刷新 | D/U：核对整个宿主是否另有轮询，保持菜单、折叠、焦点与过期提示 |
| R7-N12 | 已允许/上报/有效能力，旧版标题当前可调度 | Vue显示能力组另明确调度准入证据不足 | S/U：不可把effective能力直接冒充正式调度资格；保留最新安全语义 |

视觉依据：[service-nodes.css](https://github.com/jorsamj/aixunlianpingtai/blob/aba76c280fb4259b5edd3f509705eb667e1c72c1/static/service-nodes.css#L1)：列表 auto-fit/minmax(560px,1fr)，间距16px；节点卡圆角16px、padding18px、阴影0 4px 18px rgba(15,23,42,.04)；页标题22px。均为声明，不是测量值。需比较窄屏、离线、未收到心跳、停用、网络失败、GPU空数据、任务展开、操作中、Token弹窗等状态。

### R7.2 训练环境与母模型（14项）

依据：[旧环境候选 L186](https://github.com/jorsamj/aixunlianpingtai/blob/aba76c280fb4259b5edd3f509705eb667e1c72c1/static/modules/resource-discovery.js#L186)、[旧母模型 L225–260](https://github.com/jorsamj/aixunlianpingtai/blob/aba76c280fb4259b5edd3f509705eb667e1c72c1/static/modules/resource-discovery.js#L225)、[旧扫描 L588](https://github.com/jorsamj/aixunlianpingtai/blob/aba76c280fb4259b5edd3f509705eb667e1c72c1/static/modules/resource-discovery.js#L588)、[Vue环境 L214](https://github.com/jorsamj/aixunlianpingtai/blob/aba76c280fb4259b5edd3f509705eb667e1c72c1/frontend/src/app/TrainingEnvironments.vue#L214)、[Vue安装 L292](https://github.com/jorsamj/aixunlianpingtai/blob/aba76c280fb4259b5edd3f509705eb667e1c72c1/frontend/src/app/TrainingEnvironments.vue#L292)、[Vue扫描 L199](https://github.com/jorsamj/aixunlianpingtai/blob/aba76c280fb4259b5edd3f509705eb667e1c72c1/frontend/src/app/MotherModelScan.vue#L199)。

| ID | 旧版 | Vue | 判定及验收 |
|---|---|---|---|
| R7-M01 | 环境候选卡、确认使用此环境 | 读取训练环境事实列表 | D：未见选择候选环境入口，核对当前正式环境切换合同 |
| R7-M02 | 指定目录检测、一键检测、全机深度检测 | 显式读取训练环境 | D：探测深度与入口不同，不得自动触发全机扫描 |
| R7-M03 | 指定目录/全机扫描模型及缓存分页 | 授权目录母模型扫描 | D/U：区分资源发现与受限母模型扫描，禁止越权路径 |
| R7-M04 | 母模型管理卡、摘要数量、来源和类别 | 资产表格 | D：还原信息结构、状态标签、操作位置 |
| R7-M05 | 类别ID与名称前8项、总类别、框架任务 | 资产表未见类别与框架任务展示 | D：保持真实模型映射，不以名称排序替代ID |
| R7-M06 | 已通过安全校验时重新验证 | 统一安全校验按钮 | D：核对不同状态文案、禁用及进行中 |
| R7-M07 | 每资产绑定目标节点、安装按钮和取消当前安装 | 独立安装区，先选资产和节点 | D/S：安装已承接，恢复卡片级交互和真实禁用原因 |
| R7-M08 | 每资产分发数量、进度、失败信息 | 安装任务列表 | D/S：聚合层级不同，必须保留节点SHA核验与回执 |
| R7-M09 | 本机发现列表可单项登记 | 扫描组件支持批量登记 | D/U：核验已缓存候选单项登记及返回路径 |
| R7-M10 | 本机扫描专用modal | MotherModelScan行内挂载 | D：恢复弹窗承载，保留扫描任务恢复 |
| R7-M11 | 候选/待校验切换、查询、分页、选择本页/筛选结果 | 同类按钮存在 | S：逐状态测试，不能报为缺失 |
| R7-M12 | 确认公共资格、登记及校验、结果刷新 | 同类操作存在 | S：必须保留隔离校验，不能绕过验证 |
| R7-M13 | 本提交新增公共资格阻断、原因、涉及历史版本、补齐历史摘要并重新核对 | 当前独立Vue资产表只展示validation_status/error和本机状态；未见公共资格专用操作 | D：新业务新增功能需要最小差异承接；优先核验，不能声称旧版从来就有此按钮 |
| R7-M14 | 节点发现按节点卡片，诊断、截断、跳过条目 | 节点清单表格 | D/U：字段及状态逐个运行对照，发现不等于安装或可训练 |

关键：本轮母模型公共资格修复是新提交，只能说明旧版表现层和后端发生修改。独立Vue尚未接入该新操作的源码证据，不代表所有上传必然失败。首次训练规则仍须按最新用户需求：确认零历史版本可用合格公共母模型，不添加正常状态提示；已有历史不可用不得降级。不得使用生产A800数据做破坏性测试。

### R7.3 存储配置、缓存和导入（16项）

依据：[旧四模式导入 L882–902](https://github.com/jorsamj/aixunlianpingtai/blob/aba76c280fb4259b5edd3f509705eb667e1c72c1/static/app.js#L882)、[旧重新扫描 L667](https://github.com/jorsamj/aixunlianpingtai/blob/aba76c280fb4259b5edd3f509705eb667e1c72c1/static/app.js#L667)、[旧Worker缓存 L236](https://github.com/jorsamj/aixunlianpingtai/blob/aba76c280fb4259b5edd3f509705eb667e1c72c1/static/modules/storage-cache-runtime.js#L236)、[Vue存储 L266](https://github.com/jorsamj/aixunlianpingtai/blob/aba76c280fb4259b5edd3f509705eb667e1c72c1/frontend/src/app/StorageManagement.vue#L266)、[Vue归档和占用 L314](https://github.com/jorsamj/aixunlianpingtai/blob/aba76c280fb4259b5edd3f509705eb667e1c72c1/frontend/src/app/StorageManagement.vue#L314)、[Vue导入 L1](https://github.com/jorsamj/aixunlianpingtai/blob/aba76c280fb4259b5edd3f509705eb667e1c72c1/frontend/src/app/StorageImport.vue#L1)、[Vue重新扫描 L190](https://github.com/jorsamj/aixunlianpingtai/blob/aba76c280fb4259b5edd3f509705eb667e1c72c1/frontend/src/app/StorageRescan.vue#L190)。

| ID | 旧版 | Vue | 判定及验收 |
|---|---|---|---|
| R7-S01 | 导入弹窗四个Tab | 单一通用扫描弹窗 | D：原四入口需完整承接 |
| R7-S02 | 浏览器上传Tab链接既有图片/ZIP流程 | 当前StorageImport无同等入口 | D：其他Vue页面有上传能力，不等于此入口等价 |
| R7-S03 | 对象存储目录、专用Prefix和远程素材节点说明 | 通用存储源、目录 | D/U：核对实际任务执行资源和短期读取合同 |
| R7-S04 | 本地目录扫描 | 通用扫描 | S/D：功能存在，原独立模式、默认值、提示待核验 |
| R7-S05 | 服务器ZIP，执行位置、目标存储、ZIP路径、目标目录 | 当前导入模板无该模式 | D：P0候选功能入口，核对其他Vue入口；不能覆盖原文件 |
| R7-S06 | 自动、图片、YOLO、COCO、VOC五格式 | 自动、图片、YOLO三项 | D：导入模板缺COCO/VOC；Rescan是不同操作不能代替导入 |
| R7-S07 | 递归扫描、YOLO YAML | 已存在 | S：核对显隐、默认值、路径边界 |
| R7-S08 | 关闭窗口后台继续 | Vue关闭调用close/reset | U：不能据此推定后端取消，核对任务恢复与全局浮窗 |
| R7-S09 | 导入质量、类别映射、确认建立索引 | 已实现质量确认和映射 | S/U：核对名称、颜色、样例、错误与安全回执 |
| R7-S10 | 新增/编辑、测试、默认、启停、删除 | 对应操作存在 | S：核对每种存储类型、引用保护和结果 |
| R7-S11 | 专用算法产物OSS配置、保存并测试、立即扫描上传 | 归档区域只读，操作跳旧版 | D：真实功能链未原生承接；保留凭据安全 |
| R7-S12 | 生命周期指标卡、旧快照及刷新提示 | 表格和采样时间 | D/U：数据语义保留，旧快照与失败提示逐状态比对 |
| R7-S13 | Worker缓存按node_id去重、占用、文件数、容量上限、TTL、快照时间 | 当前StorageManagement未见同等板块 | D：恢复可观测性，绝不跨节点累加容量 |
| R7-S14 | 重新扫描/恢复，执行资源、格式、样例、确认 | StorageRescan已实现相应弹窗 | S/U：针对COCO/VOC、执行位置和取消状态核验 |
| R7-S15 | 原素材完整性、重复异常入口 | 当前诊断区域仍跳旧版 | D：核查对应Vue工作台再接线 |
| R7-S16 | 存储管理按资源、空间缓存、兼容迁移分Tab | 当前纵向多个面板 | D：恢复原导航、筛选和状态记忆，保留安全业务新增 |

### R7.4 历史数据迁移中心（6项）

依据：[MigrationCenter.vue L16–34](https://github.com/jorsamj/aixunlianpingtai/blob/aba76c280fb4259b5edd3f509705eb667e1c72c1/frontend/src/app/MigrationCenter.vue#L16)。此处不是已找到旧版完整同功能对照，属于新增/边缘Vue流程的逻辑审计，不得虚构旧版UI。

| ID | 源码证据 | 判定与验证 |
|---|---|---|
| R7-G01 | start设置busy=true并await pollTask直到终态或结束循环；停止按钮要求!busy，cancelTask也拒绝busy | D/U：正常新建后持续轮询时停止按钮不可用，存在明确的静态条件冲突；初始并发加载可能改变busy，不能断言所有运行路径均不可停止 |
| R7-G02 | onMounted同时loadScan和恢复轮询；两者各自finally重置busy | U：可能在轮询仍运行时提前解锁，需隔离read/write/poll状态并定向验证，不以推断为运行复现 |
| R7-G03 | pollTask固定300次、每次等待2秒，无显式超时状态 | U：约10分钟基础等待加网络耗时；验证长任务、网络失败后的真实状态，不能宣称结束 |
| R7-G04 | 组件未见onUnmounted取消poll | U：检查离开、项目切换、恢复时旧请求和轮询是否继续，避免串任务 |
| R7-G05 | localStorage key仅按projectId，恢复时直接查询保存任务 | U：核验服务端用户/项目权限及前端切换隔离；不把前端键推断为越权漏洞 |
| R7-G06 | 继续迁移、重试失败项、报告下载已有 | S/U：验证原任务身份、已完成项目保留、回执恢复及按钮显隐；不涉及真实生产迁移 |

### R7.5 CI快照及下一步

本次实际查询：push 9个 workflow（8 success，1 in_progress）；pull_request 22个（22 success）。[Frontend Runtime Stabilization 47813907435](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47813907435) 进行中；[Remote Training Runtime 47813907355](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47813907355) 成功；[Storage Cache Governance 47813921357](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47813921357) 成功；[Node Agent Executor 47813921577](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47813921577) 成功。仅是此次查询返回的workflow运行数，不是job数，不代表视觉验收通过。

优先级候选（不是生产故障定级）：节点能力/启停、服务器ZIP和COCO/VOC导入入口、母模型公共资格新操作、迁移取消冲突。所有P0候选需以现行服务合同及隔离浏览器场景确认；不得恢复旧版不安全行为。

本轮继续使用Playwright官方视觉比较规范作为验收方法参考：[Visual comparisons](https://playwright.dev/docs/test-snapshots)、[PageAssertions](https://playwright.dev/docs/api/class-pageassertions)。统一字体、浏览器、数据及视口，静态像素与动态动效单独检查；没有实际运行就不能宣称像素通过。

仍需深入：总览、质量中心、场景实测、独立评测、视频切帧、标签、AI模型/Prompt、转换环境及训练策略的控件级对照，及全站有效CSS、全量操作、像素/动效实测。R7不是终审。继续保持历史章节作为固定SHA的证据，不把历史CI状态当作当前状态。

---

## R6. 第六轮独立审计：模型转换、交付、新畅联数据、平台对接（2026-12-07）

### R6.0 基线与证据口径

PR #18 经 GitHub connector 实际读取，HEAD 为 `a72941cb6fa954b878ded23b3a761775b05a641b`，Open Draft。相较 R5 的 `95c45c9a417d39c72605ddf69ccb1554bdfc6ed9` 前进两次提交：`8fa45a86`（转换失败清理串行化、可信 PT 安全证据）与 `a72941cb`（导入 PT 测试夹具标记安全验证）。[实际 compare](https://github.com/jorsamj/aixunlianpingtai/compare/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9...a72941cb6fa954b878ded23b3a761775b05a641b)。变更列表包括 conversion_management_service、version_retirement_preflight、相关测试和交接文档，无前端源码变更。因此前五轮 UI 源码结论并未被这两个提交修复，但后端转换业务需以新合同为准。

D = 已证实的源码差异；S = 已确认承接的能力；U = 运行期或业务适用性待证。D 不等于生产运行已复现，也不等于后端能力缺失。下列 42 条为控件/行为细分审计记录（含保留能力和风险，不是 42 个新缺陷）。本轮未修改代码、未提交、未部署、未访问真实新畅联或生产数据；未新增同环境浏览器对照。旧版模板如受 Vue Feature Flag 接管，必须以真实 legacy-only 路径验证。

### R6.1 模型转换创建：12项

源码定位：[旧版正式创建模板及字段](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/static/app.js#L7839)、[校准条件及数据集选项](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/static/app.js#L7531)、[旧版提交参数](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/static/app.js#L4028)、[Vue 提交](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/frontend/src/app/ConversionCreate.vue#L192)、[Vue 表单](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/frontend/src/app/ConversionCreate.vue#L277)、[旧版转换视觉样式](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/static/conversion-workbench.css#L40)。

| ID | 旧版 | 当前独立 Vue | 判定及验收 |
|---|---|---|---|
| R6-C01 | 新建版本转换由 modal 打开，原版本上下文在背后 | ConversionCreate 支持 embedded ElDialog，也支持独立 section 路由 | D/U：不能说 Vue 一律无弹窗；分别审计算法库、记录、嵌入式入口的实际宿主 |
| R6-C02 | 通用模型格式及硬件目标采用 radio 卡片，含格式描述及选中视觉 | 目标格式 el-select，厂商/芯片单独下拉 | D：还原卡片排列、选择区域、选中边框、禁用原因及目标对应关系 |
| R6-C03 | 源版本明确展示算法、版本、模型名、训练精度、输入尺寸、来源及类别 | 源模型选择器、配置检查侧栏 | D/S：已有源身份及检查；对照原字段层次、版本绑定和可转换资格，不能为复刻放宽 PT 可信验证 |
| R6-C04 | 资源选择并有检测当前资源、刷新资源按钮 | 资源下拉、重新检查配置 | D/U：配置解析不必然等价于重新探测环境；核对实际请求、权限、失败和状态回填 |
| R6-C05 | 校准数据集由正式数据集选项选择，选择当前数据集或默认项 | submit 固定 dataset_id:'default' | D/P0候选：可见的数据集选择合同未由此提交路径承接；用两个合法数据集验证真实提交身份 |
| R6-C06 | 校准分组下拉 | submit 固定 calibration_split:'train' | D：保留正式允许分组；不得因为旧版允许而绕开新版 Test 隔离及安全政策 |
| R6-C07 | 校准图片数量 1–1000，可输入，默认100，提交时约束范围 | submit 固定 calibration_count:100 | D：旧版可配置参数在此路径被固定，验证选择 37、128 等合法值及实际任务冻结；范围以正式合同为准 |
| R6-C08 | 旧 runtime 对 Rockchip/Sophon INT8 显示校准区域；特定目标参数位于主区域 | inputSize 和 advancedFields 放入“高级参数”，字段由模板驱动 | D/U：核对 INT8、ONNX、TensorRT、Sophon 各状态；必填参数不可在不可见区域静默缺失 |
| R6-C09 | ONNX Opset、Dynamic、Simplify；Sophon 宽高、通道、Mean/Scale/Letterbox；TensorRT workspace、batch、目标环境；CSC 预设和确认 | 动态模板字段、CSC 能力只读诊断；本轮未建立各模板完整映射 | U：不得一律报缺失；逐字段核对类型、默认值、步长、精度、联动、实际参数、来源及最终合同 |
| R6-C10 | 旧 runtime 以 target/vendor key 保存目标专属 advanced 值（app.js 7702） | targetId 改变时清空 advanced、精度及资源（269行） | D/U：状态机制不同；切换 A→B→A 验证是否丢合法草稿，禁止恢复不兼容参数 |
| R6-C11 | 创建受理后关闭创建窗，刷新当前版本转换记录并启动轮询（4053–4060） | 成功后 router.push(detailTarget(job.id))（192–204） | D：结果落点与返回路径不同；复核实际宿主和任务回执保持 |
| R6-C12 | 原请求禁重、按钮“正在创建转换任务…”及失败恢复 | 已有 pending journal、核验原请求、安全重试与合同确认 | S：不可误报完全缺失；原操作身份及后端失败清理合同必须保留，视觉/动效另验 |

**直接源码证据（重点）：** 旧版 app.js 4032 从三个校准控件取值；新版 ConversionCreate.vue 195 将三者固定于请求体顶层。这是可定位的前端提交合同差异，不是依据截图推测。不直接宣布实际转换结果错误、也不以恢复旧版规则为由允许违规样本。应在隔离环境以真实合法参数验证接口预检、创建与 Worker 消费。

### R6.2 转换记录与详情：8项

定位：[旧版工作台 detail 切换和菜单](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/static/modules/conversion-workbench-ui.js#L60)、[Vue 历史路由包装](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/frontend/src/app/ConversionHistory.vue)、[Vue 历史模板](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/frontend/src/views/ConversionHistory.vue#L41)、[Vue 详情](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/frontend/src/app/ConversionDetail.vue#L350)。

| ID | 旧版 | Vue | 判定及验收 |
|---|---|---|---|
| R6-H01 | 版本转换弹窗、状态概览条、状态快捷筛选 | 独立历史路由复用 pilot view、表单筛选 | D：同数据复刻数量、快捷筛选及空状态，真实统计不可改写 |
| R6-H02 | 高级筛选折叠；已激活条件返回时自动展开 | 平铺查询表单 | D：筛选位置、展开记忆、默认状态、返回状态 |
| R6-H03 | 详情在同一弹窗内容层切换，隐藏其他行 | 700px诊断抽屉，可再进入独立详情路由 | D：原操作形式和层数不同，核查关闭和返回 |
| R6-H04 | 退出详情恢复 modal scrollTop、焦点和详情展开前状态 | history wrapper 每次创建局部 BrowseMemory，详情 back 通过 router.push | D/U：返回筛选、页码、滚动、焦点丢失风险；实际浏览器验证，不宣称已复现 |
| R6-H05 | 行内“查看详情”及优先板端验证/验收报告、下载、数值验证或日志，其余收纳更多 | 历史行主要详情，抽屉再打开完整操作/详情 | D：逐状态核对删除、停止、日志、验证及下载操作入口；板端证据不可假造 |
| R6-H06 | 数值验证入口仅在对应产物和任务状态满足时出现 | 数值验证、文件重新选择、原请求核验、验证历史已实现 | S：保留文件身份及防重复、安全约束；还原入口、弹窗、结果展示 |
| R6-H07 | 完整配置、证据、产物、板端操作 | 详情展示归档下载、登记资产、执行证据、日志、实际/请求参数；明确部分完整 manifest 仍由原入口持有 | S/D：不是全部缺失；核对 20 个输出、80 个参数展示截断及完整证据访问，不能把截断误报成数据删除 |
| R6-H08 | 外部导入成果与本地转换任务按正式合同区分 | 历史独立展示新畅联导入产物和来源语义 | S：保留导入不等于本地转换/硬件验收；对照排序、分页、失败和原入口依赖 |

### R6.3 转换工作台视觉资产（源码声明，不是实测）

旧版 `static/conversion-workbench.css` 40–67 行：主栏+280px 侧栏、22px 间距；目标卡片三列、9px 间距、11px 圆角、最小65px高、160ms背景/边框/阴影过渡；选中色 #4d82e9，背景 #f4f8ff，1px淡蓝阴影；输入最小39px、9px圆角；提交栏 sticky bottom:0、rgba(255,255,255,.96)、backdrop-filter:blur(8px)、顶部1px边框；主按钮最小120×40px、10px圆角；右侧摘要 sticky top:12px，linear-gradient(145deg,#f9fbff,#f5f8ff)，16px圆角，18px内边距。历史列表14px圆角，行 hover 160ms 过渡；小按钮最小33px、9px圆角。必须核对 cascade、实际分辨率和交互状态，不能把声明当作 computed style。

### R6.4 模型交付：6项

定位：[旧版交付 UI 及状态](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/static/modules/external-algorithm-publish.js#L497)、[Vue Native wrapper](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/frontend/src/app/ModelDeliveryNative.vue#L75)、[Vue delivery view](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/frontend/src/views/ModelDelivery.vue#L18)、[发布浏览页](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/frontend/src/app/ExternalPublish.vue#L216)。

| ID | 旧版 | Vue | 判定及验收 |
|---|---|---|---|
| R6-D01 | 交付窗口按单版本组织本次权重、同步状态和人工核对 KPI | 独立 native wrapper+view，另有外部发布表格页 | D：还原原始窗口、进入方式、指标排布及返回位置 |
| R6-D02 | 底部刷新状态、关闭、确认同步到新畅联 | view 有查询、返回、确认同步，再打开500px确认弹窗 | D：确认层数不同；新安全要求优先，不能无授权移除必要确认 |
| R6-D03 | 配置入口由交付工作台处理 | Native wrapper configure/storage 直接 location.assign(legacyUrl) | D：正式 Vue 有原生配置页面，但这两条操作仍跳旧版；必须承接并保持版本上下文 |
| R6-D04 | 本次成果和历史成果分组、历史成果不参与同步 | 有历史成果 details、复用 deliveryPresentationSnapshot | S：保留现有业务语义，核对折叠、计数、行布局 |
| R6-D05 | 权重状态、类别同步事实、技术回执 | 已有同类事实、冻结/本地/提交/远端标签证据 | S：回执与远端读回不得混淆；字段显示方式和展开位置对照 |
| R6-D06 | 查询不提交、明确确认才写、未知状态查询原结果 | 已有原请求、pending journal、readback、发布阻断 | S：不得为了像素级复刻放宽写入安全或改为打开即发布 |

### R6.5 新畅联远端数据浏览：7项

定位：[旧版产品/版本展开树及统计](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/static/modules/changlian-data-browser.js#L260)、[旧版权重详情](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/static/modules/changlian-data-browser.js#L152)、[Vue 请求链](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/frontend/src/app/ChangLianData.vue#L55)、[Vue 模板](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/frontend/src/app/ChangLianData.vue#L123)。

| ID | 旧版 | Vue | 判定及验收 |
|---|---|---|---|
| R6-L01 | CL 标识、渐变/专用 hero、说明、手动刷新 | 普通页头、读取畅联云按钮、兼容入口 | D：完整复刻布局、文本、提示位置、加载状态 |
| R6-L02 | 算法产品、版本、权重/转换结果、读取状态四个统计项 | 三列表格，顶部最近读取时间，权重局部计数 | D：缺少同等全局统计结构；不得用尚未请求的版本/权重猜测计数 |
| R6-L03 | 产品 details 展开版本及权重卡片，产品显示品目/版本数/权重数 | 三列产品→版本→权重依次点选；产品只显示名称/ID、状态 | D：层级展示、可见字段、展开路径不同 |
| R6-L04 | 读取远端后呈现产品树，逐权重详情可按需查询 | 刷新拉启用/停用产品，点击产品请求版本，点击版本请求权重 | D/S：按需请求有价值，不为复刻改为无界拉取；须实现原交互外观和真实数据可用状态，验证次数、加载和缓存 |
| R6-L05 | 权重列表有查看详情和下载/打开链接 | 列表主要文件名称链接打开详情，下载链接位于详情 | D：下载路径和点击次数不同；仅使用合法远端链接 |
| R6-L06 | 权重详情专用 hero、状态卡、标签、分组字段、复制 | 840px级 ElDialog，字段分组、复制和 raw evidence、标签查询失败重试 | D/S：保留精确 ID、远端数据差异提示及标签证据，逐控件视觉对照 |
| R6-L07 | 初始页面不自动请求，手动刷新 | refresh 函数由按钮触发、未见 onMounted 自动 refresh | S：手动读取合同已有源码支持，网络计数需运行验证；不得打开页面就同步或写入 |

### R6.6 平台对接、厂商映射、同步及日志：9项

定位：[旧版平台 hero、总开关、六个 Tab](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/static/modules/external-algorithm-platform.js#L929)、[旧版实际总开关事件及同步详情](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/static/modules/external-algorithm-platform.js#L1451)、[Vue 保存模式](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/frontend/src/app/PlatformIntegration.vue#L275)、[Vue 页面](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/frontend/src/app/PlatformIntegration.vue#L396)、[旧版映射](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/static/modules/external-algorithm-publish.js#L258)、[旧版日志及详情](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/static/modules/model-artifact-runtime.js#L216)。

| ID | 旧版 | Vue | 判定及验收 |
|---|---|---|---|
| R6-P01 | 运行模式总开关：独立部署/外部对接，按钮实际调用 setIntegrationMode | external computed，save 中 mode = external.value ? 'external' : 'local'；仅自动同步、自动发布开关 | D/P0候选：当前页面未见模式切换控件，保存沿用原模式；不能拿两个自动化开关冒充总开关。运行验证双向切换、安全凭据保持及通信策略 |
| R6-P02 | 六个 Tab：概览、连接配置、数据同步、厂商对应表、接口契约、同步记录；activeTab 有状态记忆 | 对接概览、同步设置、发布配置、高级诊断纵向页面 | D：原分组、Tab、顶部布局、滚动、状态恢复被改变 |
| R6-P03 | 顶部直接测试连接、编辑/保存、立即同步；配置、来源、连接、主数据状态点 | 分区按钮、事实列表、独立刷新 | D：入口顺序、按钮状态、色彩、进度及同步结果必须对照 |
| R6-P04 | AccessSecret 显示按钮（仅针对输入控件）、保存后锁定 | 密码输入与不回显安全规则；未见输入显隐按钮 | D/U：验证权限与密钥安全合同；绝不能为了视觉对齐读取后端保存的明文 Secret |
| R6-P05 | 已同步主数据 details、同步记录详情按钮打开专用 modal | 同步历史最近20条表格，未见同等逐条详情按钮 | D：保留详情证据、步骤、明细及状态，按权限脱敏 |
| R6-P06 | 疑似删除/清理失败记录分页、详情、重新核实、安全重试 | 当前平台对接页面未见该专用操作区 | D/U：确认其他 Vue 模块是否承接；不宣称后端不存在，严禁未经授权执行真实清理 |
| R6-P07 | 通用映射与硬件厂商卡片/折叠、芯片绑定、拉取畅联云厂商 | 映射表、启停、560px编辑弹窗、芯片绑定、revision | D/S：保留稳定 ID、版本冲突和明确提交；核查厂商刷新、批量草稿、历史映射只读 |
| R6-P08 | 日志状态和操作类型筛选，详情抽屉、复制诊断信息 | 状态筛选及元数据表，无同等操作类型筛选或详情按钮 | D/U：只允许安全脱敏的诊断信息；不要求恢复敏感请求/响应体，核对原访问权限和复制内容 |
| R6-P09 | 同步和发布等操作有真实状态与原入口 | 已有同步 pending/对账、自动开关保存失败回滚、日志摘要和联调诊断 | S：保留 fail-closed、回执和凭据隔离；对账仅前20项时必须提供合法完整浏览路径 |

### R6.7 测试覆盖反查（真实读取，非运行测试）

旧版 [conversion-workbench-presentation.spec.mjs](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/tests/browser/conversion-workbench-presentation.spec.mjs#L3) 明确保护同层详情、筛选与服务端数量、返回列表、删除按钮、校准及 ONNX 字段在高级设置之外可见、CSC 在高级设置内，以及无关 DOM 变化不触发扫描。这些不是新设计意见，而是现有测试合同。

Vue [native-conversion-history.spec.ts](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/frontend/tests/native-conversion-history.spec.ts) 已保护数值验证历史、相同 multipart 请求恢复、LAN HTTP 文件恢复、停止确认、导入产物分页、目标参数切换及抽屉截图。 [native-model-delivery.spec.ts](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/frontend/tests/native-model-delivery.spec.ts) 已保护发布状态、未知结果 journal、旧 PUBLISHED 不冒充本次成功；[native-changlian-details.spec.ts](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/frontend/tests/native-changlian-details.spec.ts) 保护精确 int64 证据；[native-platform-integration.spec.ts](https://github.com/jorsamj/aixunlianpingtai/blob/a72941cb6fa954b878ded23b3a761775b05a641b/frontend/tests/native-platform-integration.spec.ts) 保护新版分区、自动开关与回滚。不得删除这些安全测试，也不得将保护新版分区的断言当作旧版 UI 等价证明。截图 animations:'disabled' 不是动效验收。

外部方法依据：Playwright 官方 https://playwright.dev/docs/test-snapshots 与 https://playwright.dev/docs/trace-viewer 说明同环境视觉比较和操作轨迹核验。仅用于验收方法，不用于证明本仓库功能事实。

### R6.8 CI 及下一步

本轮查询固定 SHA `a72941cb…`：push 返回2个 workflow run，1 success、1 queued；PR 返回22个，13 success、9 in_progress。此为查询时点的汇总，不是完整 job 数，不将 R5 的绿色结果继承到本 SHA。关键：[Remote Conversion Runtime push 47803970564](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47803970564) success；[Frontend Runtime Stabilization 47803970634](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47803970634) queued；[Remote Conversion PR 47803981424](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47803981424) in_progress；[External Algorithm Platform PR 47803981250](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47803981250) success。未重复轮询。

优先独立运行核验：①合法 INT8 校准数据集/分组/数量能否按选值创建并冻结；②平台总开关是否能从独立 Vue 完成双向切换；③转换记录/详情往返筛选、滚动、焦点及任务身份；④目标参数 A→B→A 草稿；⑤交付配置和存储跳转能否原生 Vue 保留上下文；⑥只读远端浏览的手动网络请求和权重证据。上述前两项列为 P0 候选，严重性待真实业务验证，不直接宣布生产阻断。

剩余尚需进一步控件级审计：算力节点、训练环境/母模型、存储及迁移、质量中心/场景实测、独立评测、总览、视频切帧、标签与 AI 配置等。仍缺统一运行环境、全控件清单分母、全部真实状态、computed CSS、同数据像素差异和动效时序。当前不予验收；R6 仅关闭本轮指定源码核对，不关闭全量 UI/UX 审计。


---

## R5. 第五轮独立审计（2026-12-07，最新结论优先）

### R5.0 基线及证据边界

- 本轮再次通过 GitHub PR #18 获取 HEAD：`95c45c9a417d39c72605ddf69ccb1554bdfc6ed9`，与 R4 一致，PR Open Draft。
- 本轮实际重新读取旧版素材、负样本、标注、审核源码以及对应 Vue 组件、模板、事件处理与宿主，不是将之前的结论重新排列。
- 以下 40 项对照记录采用 R4 的 D/S/U 证据标识。D 指源码可证实的控件、结构或行为差异，不代表后端一定没有能力，也不代表生产实测失败；S 指已找到保留能力；U 指尚需运行或确认最新业务合同。部分条目细化早期粗粒度发现，并非全部为新缺陷。
- 本轮没有运行两套完整系统，没有新增真实截图，没有修改代码，没有部署；仍然缺统一测试数据和可执行双端环境。不得宣称全量审计完成。

### R5.1 CI 状态更新（覆盖 R4 的 in_progress）

最新同 SHA 查询：push 29 个 workflow run 全部 success；pull_request 22 个 workflow run 全部 success。两类为事件维度，不是 51 个独立测试任务或独立功能通过率。关键 Run：

| Workflow | Run | 状态 |
|---|---|---|
| Frontend Runtime Stabilization push | [47792927253](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47792927253) | success |
| Remote Training Runtime push | [47792927674](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47792927674) | success |
| Remote Training Runtime PR | [47792939016](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47792939016) | success |
| External Algorithm Platform PR | [47792939192](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47792939192) | success |
| Node Agent Executor PR | [47792938894](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47792938894) | success |

因此，历史 9443aa89 的失败应当保留为历史证据，而不是当前红色 CI。此次仅核验 workflow 汇总，没有重新逐 job 解包新截图或证明首次训练真实 GPU 成功。绿色 CI 不等于像素和 UX 等价。

### R5.2 素材库及图片详情：13项控件级对照

源码定位（均固定最新 SHA）：[旧版素材库及批量操作 5676–5679](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/static/app.js#L5676)、[素材库模板 5730](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/static/app.js#L5730)、[素材分页及标签 runtime 382–453](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/static/modules/material-pagination-runtime.js#L382)、[旧版图片预览 12–24](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/static/modules/material-presentation.js#L12)、[MaterialLibrary 144–164](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/views/MaterialLibrary.vue#L144)、[MaterialPreview 1–51](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/components/MaterialPreview.vue)、[Materials 45–110](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/app/Materials.vue#L45)。

| ID | 旧版 | 当前独立 Vue | 判定及验收 |
|---|---|---|---|
| R5-M01 | 六个业务 Tab：全部素材、待标注、待审核、已标注、未检查、已处理 | 四个标注快捷按钮：全部标注状态、未标注、已标注、已确认无目标；更多条件含质量状态 | D 快捷入口和信息组织不同；按真实状态统计核对，不能将待审核混入普通未标注 |
| R5-M02 | 图片名称输入触发筛选 | 查询素材表单提交 | D 保留搜索触发方式及清空行为；实际防抖、请求次数待测 |
| R5-M03 | 存储来源下拉以来源名称显示，change 触发筛选 | 更多筛选中来源 ID 输入 | D 不应要求用户记内部 ID；核对空值及所有来源 |
| R5-M04 | 标签 chips、标签名称、清除标签；分页 runtime 负责候选渲染 | 任一标签编码输入框 | D 标签可视化选择不等价；旧版多标签逻辑须依当前正式服务验证 |
| R5-M05 | 网格、列表及标注框开关 | 已有网格、列表及标注框开关 | S 不误报缺失；仍需对照尺寸、图标、点击区域、记忆与图片裁切 |
| R5-M06 | 全页选择、反选、清空；筛选删除、批量 AI、人工、质量、负样本、导出 | 已有显式/筛选选择、反选及排除，删除治理、部分原入口和新路由 | S/D 逐入口对照，旧版导出选择清单在 materialBulk549 中真实存在；本轮未在当前 MaterialLibrary 批量工具栏找到同名入口，不宣称全站无导出 |
| R5-M07 | 图片详情使用 modal('图片详情',...) | 960px 级 el-drawer | D 交互容器不一致；保持背景列表及旧版焦点/滚动/层级 |
| R5-M08 | Panzoom 支持拖动平移、鼠标滚轮缩放 | MaterialPreview 使用滚动容器及 zoom ref，未实现 Panzoom 和 wheel 处理 | D 具体预览组件缺同等拖动及滚轮事件；不要与正式 AnnotationEditor 的几何内核混淆 |
| R5-M09 | 放大、缩小、适应、100% 四种操作，适应根据图片/视口尺寸计算，ResizeObserver 重新适应 | 加减按钮、适应=zoom 1；无单独 100% 控件 | D 适应与原始比例是不同语义；不能把 zoom=1 等价为原图 100% |
| R5-M10 | 预览内标注框和标签两个独立开关 | showBoxes 由属性控制，full 模板无独立标签开关 | D 不能用列表标注框开关替代详情内两种状态；验证 SVG 文本及标注坐标 |
| R5-M11 | 上一张、下一张，左右方向键，边界禁用，切换错误反馈 | MaterialPreview 无相邻导航事件；MaterialLibrary 抽屉模板未见同等上下张控制 | D 当前详情预览入口缺同等操作，不能推断其他编辑器没有导航 |
| R5-M12 | 标注信息、图片属性、来源与批次、开始/编辑标注、失败重试 | 抽屉包含正式标注、来源、历史使用、技术详情及重试图像 | S/D 数据安全部分已有承接；对照旧版详情布局及编辑入口，保留 SHA256 身份及尺寸不匹配保护 |
| R5-M13 | 原页码及分页机制 | 上一页/下一页、页数、每页数量文本；Materials 按 routeQuery 和记忆恢复 | D/S 控件差异；现有项目/actor sessionStorage、筛选范围、排除及详情记忆不可丢失；实际跨页恢复尚未执行 |

补充证据：旧版 `material-presentation.js` 10–11 的菜单使用 Floating UI 的 offset/flip/shift/autoUpdate，并实现 ArrowUp/Down、Home/End、Escape、外部点击、触发器移除自动关闭和焦点恢复。应将这些状态纳入素材操作菜单的真实对照；不能根据组件名直接断言所有 Vue 菜单均缺键盘支持。

### R5.3 负样本池：12项对照

源码：[旧版负样本池 125–133](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/static/modules/negative-pool-runtime.js#L125)、[从素材库加入 194起](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/static/modules/negative-pool-runtime.js#L194)、[审核与分类操作 244–289](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/static/modules/negative-pool-runtime.js#L244)、[NegativePool.vue 48–58](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/views/NegativePool.vue#L48)、[PublicNegativePool.vue 138–187](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/app/PublicNegativePool.vue#L138)。旧版历史项目池与当前正式公共池并非完全相同的数据实体，以下旧版控件主要对照算法池，公共池单独标明；不得混同两种角色或为了还原旧版放宽正式审核。

| ID | 旧版 | Vue | 判定及验收 |
|---|---|---|---|
| R5-N01 | 目标算法下拉含未指定算法的项目历史池 | 先搜索再选择算法，有算法分页；公共池独立页面 | D/S 结构变化；历史池是否仍应显示以最新公共池需求为准，不自动恢复过时数据语义 |
| R5-N02 | 目标范围多选，algorithm_contract 条件禁用 | 目标标签编码逗号分隔输入 | D 控件形态与条件约束须对照；保留正式算法目标范围，不能自行改标签 |
| R5-N03 | 负样本分类多选 | 算法池、公共池筛选均为单值分类；公共池设置分类支持多选 | D 筛选多选与设置多选不是同一能力 |
| R5-N04 | 原有目标标签多选 | 标注标签编码输入 | D 不要求用户手写编码 |
| R5-N05 | 加入时间 7天/30天及自定义起止 | 算法池仅 7/30 天快捷选择 | D 未见日期起止同等入口 |
| R5-N06 | 筛选与重置 | 算法池查询与刷新 | D 刷新不是重置；明确筛选状态、页数及选中状态的恢复合同 |
| R5-N07 | 选中本页、全选筛选结果、取消全选 | 算法池逐项选择、清除；`choose` 200 张上限；公共池 checkbox-group max=200 | D 选择方式及规模不同；上限可能是已授权安全机制，先核对真实服务合同，不直接移除 |
| R5-N08 | 批量设置、批量移除分类 | 算法池当前主工具栏加入/移出/清除；公共池替换分类 | D 当前算法池未见同等批量分类入口；替换分类与移除指定分类不同，跨池能力不能互相替代 |
| R5-N09 | 确认无本算法目标（逐图核实、范围与勾选）、加入训练草稿 | 算法池模板无同等按钮，存在完整审核与分类工作台入口 | D 需要承接正式审核及草稿 UX；不得仅凭无框或池身份认定正式负样本资格 |
| R5-N10 | 从素材库加入负样本池专用 modal，图库、搜索、分页、选中及确认 | 算法池依赖素材库明确选择再加入；公共池通过浏览范围切换 | D 原弹窗流程变化；不能用跳转及重新选材代替 |
| R5-N11 | 卡片查看详情按钮；来源与审核详情含原标签、分类停用状态、加入、审核、训练使用 | 算法池有资格和训练使用/入池记录 details，公共池有状态及分类 | D/S 业务信息部分已承接；两种池独立核验原有详情入口和状态文案 |
| R5-N12 | 加入/移出通过 modal；批量进度、失败、待核验、停止后续批次 | 算法池行内 confirm-panel，原回执及恢复；公共池 el-dialog | D/S 容器、反馈不同；保留操作 ID、项目/actor、重复提交保护和待核验记录 |

### R5.4 正式人工标注：7项对照

源码：[旧版标注工作台 8455–8474](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/static/app.js#L8455)、[显式全选未检查类别 8498起](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/static/app.js#L8498)、[FormalAnnotations 122–158](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/app/FormalAnnotations.vue#L122)、[AnnotationEditor 55–76](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/components/AnnotationEditor.vue#L55)、[FormalAnnotationEditor 244–265](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/app/FormalAnnotationEditor.vue#L244)。

| ID | 旧版 | Vue | 判定及验收 |
|---|---|---|---|
| R5-A01 | 专用 modal/card/layer 标注工作台 | immersive route，FormalAnnotations 与 AnnotationEditor 独立组合 | D 容器变化；比对队列宽度、画布点阵、遮罩及退出返回 |
| R5-A02 | 选择/编辑、绘制矩形框、移动图片、删除框、显隐 | 选择/编辑、画框、平移、撤销/重做、显隐、对象逐框删除 | S/D 基本编辑能力已存在，不可误报全部缺失；全局删除活动框的原位置与禁用规则待核 |
| R5-A03 | 按类别显示/隐藏独立折叠面板，另有显示类别选择 | 显示类别单选下拉和全局显示/隐藏 | D 旧版独立按类别可见性入口未见同等承接；复核多类别组合行为 |
| R5-A04 | 未检查类别面板，分别显示已审核与待审核，显式全选未检查类别 | 多选 filterable reviewed 控件；保存并确认审核 | D/S 正式审核能力在，但原有状态和显式全选入口改变；不得将所有标签默认勾选 |
| R5-A05 | 绘制标签区域、标注对象来源状态 | 标签搜索、色块、快捷键、对象列表 | S/D 新旧排列及待标注/正式来源状态逐项核验，不抹掉已有标签快捷键能力 |
| R5-A06 | 缩放、适应、100%、专业画布 | Vue 编辑器同样暴露 zoom、fit、resetZoom、全屏；不能套用 M08 普通图片预览缺陷 | S 两套组件分开审计，实际几何、比例、平移、图像错误、快捷键待测 |
| R5-A07 | 保存、审核、返回以及原工作台恢复 | 保存标注、保存并继续、核对保存结果、放弃草稿、重新载入，队列翻页和导航 | S/D 已有草稿和待核验保护；原操作顺序、退出确认、跨页定位及返回原筛选尚缺双端证据 |

### R5.5 AI 候选审核：8项对照

源码：[旧版审核工作台 9324–9369](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/static/app.js#L9324)、[旧版批量标签操作 9441起](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/static/app.js#L9441)、[AiReview 快捷键 113–122](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/app/AiReview.vue#L113)、[AiReview 245–330](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/app/AiReview.vue#L245)、[后台入库 355–435](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/app/AiReview.vue#L355)、[NativeReviewAmbiguity 107–147](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/app/NativeReviewAmbiguity.vue#L107)。

| ID | 旧版 | Vue | 判定及验收 |
|---|---|---|---|
| R5-R01 | 左筛选、图库、检查器及条件转池面板；固定底部审核操作 | 独立 immersive 宿主，候选结果、当前画布、筛选与入库操作区域 | D/U 结构不直接等价；需同数据对照三栏、滚动、底栏和毛玻璃；不凭源码判断实际像素 |
| R5-R02 | 小屏筛选图片按钮、网格/切换列表 | 网格和列表按钮已存在，需核对移动筛选开合 | S/D 不是图库缺失；保持原切换位置、图标及响应式 |
| R5-R03 | 五个常用筛选、更多筛选六项（已修改/已转出/已正式入库/已拒绝/低置信度/困难） | 通过 reviewFilters 分组显示，并带数量 | S/U 逐个值、排序、计数、选中与更多面板自动关闭待核验；本轮不宣称语义缺失 |
| R5-R04 | ←→选图、A采用、R拒绝、Alt+←→翻页 | J/K及方向键选图、A/R；shortcut 明确在 event.altKey 时 return | D 旧版 Alt+方向键翻页合同未在当前该处理器承接；可能存在别处处理，需检查全局监听与运行 |
| R5-R05 | 选择本页、取消本页选择两个入口 | 选择本页、全量冻结、清空选择等；未见取消本页选择独立按钮 | D 清空全选不等同保留其他页选择的取消本页；不能破坏冻结 selection ref |
| R5-R06 | 标签映射与批量统一、搜索英文/中文名、应用到已勾选图片 | 当前 AiReview 模板未见同等批量标签映射区域；IoU消歧是另一功能 | D/U 追踪正式候选批量标签 Owner 和最新需求，不以 IoU 消歧冒充批量统一；未认定后端能力缺失 |
| R5-R07 | 转入负样本池面板、选筛选结果用于转池、正式入库 | 明确存在冻结转池、单项/选择/回执入口、正式入库、批量后台入库 | S/D 已有安全能力；重点比较打开形式、用户路径、取消与回执恢复，不能改为无验证直接写 GT |
| R5-R08 | 底栏分页及整批任务操作，查询原审核结果 | 上一页/下一页、单次正式入库确认、后台入库预检/任务恢复、IoU预检与保存草稿 | S/U 每个整批结束、入库、取消、恢复按钮需要逐状态对应；不是单凭新增弹窗多就判为退化 |

### R5.6 继续审计边界及运行验收方法

R5 共 40 个细分记录（素材13、负样本12、人工标注7、AI审核8）。这些记录为可追溯审计条目，而不是 40 个确认缺陷或 40 个已运行通过的场景。保留 R4 全部业务和视觉资产结论；不得将公共池与算法池混同，不得将普通图片预览与专业标注画布混同，不得将筛选选择与冻结选择混同。

运行验收应使用同一浏览器版本、字体、视口、DPR、数据、用户及业务状态；逐页面采集静态图与实际 computed style，同时对原有交互逐个录制 trace、事件、请求及回执。Playwright 官方 [Visual comparisons](https://playwright.dev/docs/test-snapshots)、[Trace viewer](https://playwright.dev/docs/trace-viewer)、[Locator API](https://playwright.dev/docs/api/class-locator) 可为截图和坐标、操作记录提供工具支持。此处是验收方法，不是已执行的测试结果。动效需单独采集，禁止用禁用动画后的截图证明动画一致；毛玻璃须比较真实背景和透明度，不给所有组件机械添加 blur。

仍未闭合：转换、发布、新畅联数据、存储、节点、质量中心、视频切帧、标签管理及其他边缘业务的全部控件级清单；全量实际可达条件、CSS cascade/computed style、同环境像素差异、所有动效、逐操作网络及业务结果。未建立完整母集，不能给全站完成百分比。当前结论仍为**不予 UI/UX 最终验收**。本轮没有编写 DeepSeek 开发提示词。

---

## 0. 总结与审计约束（本节优先于后文历史记录）

用户要求旧版真实产品是唯一 UI/UX 基准：每个页面、弹窗、按钮、控件、功能、逻辑、颜色、色调、渐变、毛玻璃、阴影、边框、字体、图标、布局、动效、滚动、交互入口、操作顺序、状态反馈和返回恢复必须一致。唯一例外为用户明确授权的业务变化和必要安全机制，不得恢复已确认的旧业务缺陷。不得自行重新设计，不得以 Element Plus 默认样式、视觉相似度或 CI 通过替代验收。

本报告采用：D=源码可定位差异；R=已有真实 CI 截图/轨迹；S=已定位资产或合同；U=尚缺运行证据；F=指定 SHA 的真实失败。源码风险≠运行复现。历史记录保留其原始时点，不直接代表最新 HEAD。

### 0.1 最新变更与历史结论更新

GitHub [两提交比较](https://github.com/jorsamj/aixunlianpingtai/compare/9443aa89cabc4c205d748760a98544ac8b095621...95c45c9a417d39c72605ddf69ccb1554bdfc6ed9) 显示最新 HEAD 比历史证据基线多 1 个提交，标题 `fix(training): close the five CI regressions and unify mother-model ownership`。共列出 19 个变更文件，涉及训练基座、母模型资产、训练任务、训练创建 Vue、测试和文档。原报告中 T08、首次训练专项、CI 失败状态应以本节覆盖；不能把旧截图当作新提交实测。

| 项目 | 最新实际证据 | 审计结论 |
|---|---|---|
| 新畅联零历史版本 | TrainingCreate.vue 154–161：已移除 external+无版本切 scoped 分支，正常进入 mother；training_create_service.py 75–100 已改成统一公共母模型准入 | 源码已改变，之前阻断不能继续报为当前未改；真实提交链路仍需 CI/实测 |
| 对应测试 | native-training.spec.ts 685 起改成 `external algorithm without versions uses the same public mother selector`；使用 route.fulfill 模拟接口 | 测试合同已调整，不等同正式后端完整训练成功 |
| 专属 PT | TrainingCreate.vue 114 仍过滤 `source !== 'algorithm_upload'`；本次删除原 scoped 上传、校验区域 | 最新 Vue 选择器仅公共母模型。此前用户已允许当前算法合格专属 PT 作为可选能力；需核对该能力是否在其他正式入口保留及是否存在需求回归，不能擅自恢复专属 PT 强制流程 |
| 正常提示 | TrainingCreate.vue 模板仍有统一 `base-hint`：说明公共资格及新畅联 PT 等不会出现在这里；无可用模型另有警告 | 未发现针对零历史版本外部算法的专属提示分支；统一提示是否有必要仍按旧版真实基准与用户“正常状态不提示”核对 |
| 母模型摘要 | TrainingCreate.vue 110–113、391：非继承模式返回 draft.config.model 原值，摘要直接渲染 baseSummaryLabel | 可直接定位的显示逻辑风险；当 value 是 asset:pt_* 时仍可能显示内部 ID。旧截图有此现象，新 HEAD 未重截图验证 |
| Vue 主视觉 | App.vue、app/style.css、Algorithms.vue、TrainingTasks.vue、TrainingMaterials.vue 未列入此次提交变更 | 这些历史源码差异仍适用；无需重报为新修复 |
| CI | 最新 push 29 个 workflow run：27 success、2 in_progress；PR 22 个：20 success、2 in_progress（查询时点） | 仅 workflow run 汇总，不等于 job 数，状态会变化；不得宣布全部绿色 |

最新关键 Run：
- [External Algorithm Platform PR 47792939192](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47792939192)：success；此前来源筛选失败是旧 SHA 历史记录。
- [Frontend Runtime Stabilization push 47792927253](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47792927253)：in_progress。
- [Remote Training Runtime push 47792927674](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47792927674)、[PR 47792939016](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47792939016)：in_progress。
- [Node Agent Executor PR 47792938894](https://github.com/jorsamj/aixunlianpingtai/actions/runs/47792938894)：in_progress。

即便这些 CI 随后全部成功，也不能推翻已证实的 UI/UX 差异。此前三次真实训练创建 409 的共同原因是 `TRAINING_MOTHER_MODEL_NOT_REGISTERED`；第三次弹窗没有关闭不是独立弹窗故障的充分证据。旧版本来就有原生 confirm，不允许一概改成自定义弹窗。登录页仍共享旧实现，不应误报丢失。CSS 声明数不等于实际生效数。

### 0.2 证据与限制

前三轮已读取 103 个 Vue 组件（55 app、30 components、18 views）的结构、主要旧模块、样式及真实 CI 证据。第四轮进一步读取当前 SHA 路由、应用外壳、训练选材、训练创建、节点、转换、迁移等具体代码。没有取得同条件双端完整运行环境：此前 GitHub clone DNS 失败，本地浏览器策略阻断，未绕过。未完成所有动态状态、computed style、逐像素及逐帧比较，不能给出虚假的覆盖率或通过率。

## 1. 第四轮新增审计：训练选材工作台逐控件差异

旧版证据：[training-material-picker-runtime.js 1098–1116](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/static/modules/training-material-picker-runtime.js#L1098)、[1391 起](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/static/modules/training-material-picker-runtime.js#L1391)。Vue 证据：[TrainingMaterials.vue 413–439](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/app/TrainingMaterials.vue#L413)、[390 起确认逻辑](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/app/TrainingMaterials.vue#L390)、[TrainingCreate.vue 406](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/app/TrainingCreate.vue#L406)。

| ID | 旧版具体控件/操作 | 当前 Vue 对应 | 证据判断及必验项 |
|---|---|---|---|
| R4-P01 | 左侧筛选栏、右侧结果区、窄屏展开筛选与标签 | 顶部横向表单+表格 | D 布局变化；逐视口核对筛选区域 |
| R4-P02 | 清空筛选按钮 | 清除选择是不同语义；未见同等清空筛选入口 | D 不能以清除选择代替 |
| R4-P03 | 输入图片名实时调用搜索 | 表单提交搜索 | D 操作形式变化；速度与实际匹配待测 |
| R4-P04 | 排序方式：最新/最早加入优先 | 最近/最早加入下拉 | D 文案/位置不同，排序结果待测 |
| R4-P05 | 按训练目标筛选：含目标、确认不含、候选背景、标注需核验（条件展示） | 表格正式角色字段；未见同等目标筛选器 | D 缺同等筛选入口 |
| R4-P06 | 检索标签名称或编码、标签 chips、全部标签 | 标签编码逗号分隔输入框 | D 交互替换；不能要求用户记编码 |
| R4-P07 | 包含任意标签 / 同时包含全部标签 | 未见同等组合选择 | D 缺显式入口；服务端逻辑是否支持待查 |
| R4-P08 | 已激活筛选 chips、单项移除 | 未见同等已激活 chips | D 控件缺口 |
| R4-P09 | 普通素材/项目公共负样本池/当前算法负样本池 | 条件来源下拉 | S 已承接入口，条件与结果待实测 |
| R4-P10 | 负样本分类多选，按需读取 | 单值 poolCategory 下拉 | D 多选能力与呈现不同；实际过滤结果待测 |
| R4-P11 | 更多筛选折叠面板 | 未见同等区域 | D 结构缺口 |
| R4-P12 | 存储来源多选 | 未见同等筛选 | D 入口缺口 |
| R4-P13 | 加入时间从/至 | 未见同等日期筛选 | D 入口缺口 |
| R4-P14 | 正式标注状态 | 标注状态下拉 | S 已有，文案、默认值、请求及结果待测 |
| R4-P15 | 真实训练历史（已使用/可能使用/仅选入/仅评测/Test保留/有据未使用等） | 训练历史表格列、当前策略说明 | D 展示不等同可筛选 |
| R4-P16 | 算法训练范围（当前/其他） | 未见同等筛选 | D 不可用当前算法历史列冒充 |
| R4-P17 | 网格与紧凑列表切换 | 仅 el-table，缩略图80×60 contain | D 缺图库与切换操作 |
| R4-P18 | 本次已选可展开、搜索已选名称/ID | 已选素材680px级弹窗，仅显示当前可取得行；提示跨页未逐张展示 | D 交互与查看范围差异，不能用此推断实际选择数据丢失 |
| R4-P19 | 移除指定已选素材 | 已选弹窗移除；reference 状态禁用 | S 入口存在，冻结态权限与旧版对照 |
| R4-P20 | 冻结当前筛选 | 冻结全部筛选结果/正式负样本 | S 保留服务端冻结、父引用、排除及子引用机制 |
| R4-P21 | 清空排除、改用已确认范围 | 条件按钮已存在 | S 不得回归过期及恢复合同 |
| R4-P22 | 全选当前筛选 | 只有冻结当前范围等，不见同名独立操作 | D 不可将冻结操作自动视为语义等价 |
| R4-P23 | 更多→反选当前筛选、全选全部可用素材、反选全部 | 未见同等按钮 | D 缺批量入口；必须按正式选择引用语义承接 |
| R4-P24 | 全部不选、全选本页 | 清除选择、选择本页 | S 已有近似入口，冻结/跨页语义待测 |
| R4-P25 | 训练素材使用策略下拉 | 当前历史策略说明、外部训练配置 | D 选择器内不能直接进行同等策略调整；父页面能力不等于原操作路径 |
| R4-P26 | 原图库卡片，选中/禁用/不可选原因/预览/去标注（审核态） | 表格 checkbox、预览列、角色及资格列 | D 结构变化；原图与去标注条件入口需追踪 |
| R4-P27 | 原分页工具 | 上一页、下一页、当前页 | D 原跳页/每页数量等是否适用按实际旧版有效实现核对 |
| R4-P28 | 固定底部取消、确认选择 | footer 取消/confirm，依赖选择条件 | S 取消、焦点、滚动与确认回执仍需实测 |
| R4-P29 | 原工作台作为完整业务入口 | fullWorkbench 跳回旧版 | D 残余跨应用入口，不能计入原生完成率 |
| R4-P30 | 负样本 Train-only 与独立 Test 隔离 | 新版明确提示、冻结及服务端核验 | S 保留最新用户业务安全要求，不能为像素一致放开 Test |

这些是当前模板与旧版源码可定位的差异，不等同于所有旧控件在所有权限和模式下必然可见；需按 Train/Test、普通/负样本、显式/冻结、过期、选择中、无数据等状态验证实际可达性。禁止用普通表格简化旧版图库；禁止删除最新多来源冻结、去重、跨页排除、终身训练/Test 隔离。

## 2. 第四轮新增审计：边缘流程与交互风险

| ID | 证据 | 判断 | 还需验证 |
|---|---|---|---|
| R4-E01 | [MigrationCenter.vue 17、23–26、32](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/app/MigrationCenter.vue#L17)：start 设置 busy=true 后 await pollTask，停止按钮要求 !busy，cancelTask 也在 busy 时 return | D/U 源码控制流显示正常新建迁移持续轮询期间停止按钮可能不可用；恢复路径的 loadScan 还可能异步改变 busy | 测试 QUEUED/RUNNING 持续、点击停止、实际取消请求、终态、刷新；未运行复现，不宣称后端取消失效 |
| R4-E02 | 同文件 pollTask 使用最多300次、2秒等待；未见卸载取消逻辑 | S/U 页面离开后轮询生命周期风险 | 导航/切项目/退出后确认无旧页面请求污染；区分页面轮询与后台迁移持续执行 |
| R4-E03 | [ServiceNodes.vue 8–21](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/app/ServiceNodes.vue#L8) 注释声称只读、不开放连接测试等；实际提供 post/delete/patch；[ServiceNodesOverview.vue 195–204](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/views/ServiceNodesOverview.vue#L195) 具备连接、轮换、新增、编辑、删除等按钮 | D 文案及注释与实际写操作不一致；不能根据过时注释判定节点写能力缺失 | 核对每个操作资格、旧版节点卡片与入口、单次令牌保护及回执；不要重做 Agent 安全机制 |
| R4-E04 | [ConversionHistory.vue 11–38](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/app/ConversionHistory.vue#L11) 原生路由 wrapper 复用 pilot；openLegacy 调 location.assign；创建/详情为 router.push | D 独立路由真实存在，但依赖兼容入口；旧版同层工作台体验未证明等价 | 版本→记录→详情→返回时筛选/分页/选中/滚动保持；不把 wrapper 计作新增独立页面功能 |
| R4-E05 | [AlgorithmNegativePool.vue 40–76](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/app/AlgorithmNegativePool.vue#L40) 原生宿主复用 NegativePool standalone、分类 owner、项目/actor 核验及 legacyPool | S/D 已有真实写 API 与分类状态，兼容入口仍存在 | 按旧版负样本操作、筛选、分页、选择与刷新核对；不能因兼容入口声称所有功能只读 |
| R4-E06 | [TrainingCreate.vue 406](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/app/TrainingCreate.vue#L406) 最终确认对话框内有核验证据 details/JSON，提交后链接查看任务；整体仍为纵向表单 | D 旧版三阶段工作台与提交反馈未恢复；内部 JSON 是否默认折叠不代表主路径等价 | 正常成功、409、网络丢回执、返回修改、诊断嵌套、提交动效逐项对照 |
| R4-E07 | [App.vue 69–100](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/app/App.vue#L69)、[main.ts 35–83](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/app/main.ts#L35) 当前默认 SPA 根路由进入算法库；保留 generic legacy route；项目切换、immersive、RouterView key 有独立规则 | D 三种宿主仍并存；不能根据 Vue 文件数断言全部业务已承接 | 入口、浏览器前进后退、书签、项目身份、弹窗关闭、草稿持久化，均需双端实测 |

## 3. 第四轮新增：正式 SPA 路由清单（源码清点，不是运行验收）

[main.ts 37–74](https://github.com/jorsamj/aixunlianpingtai/blob/95c45c9a417d39c72605ddf69ccb1554bdfc6ed9/frontend/src/app/main.ts#L37) 定义 36 条命名业务路由（37–72），其中训练报告两条路由共用组件；另外有根入口、generic legacy 和 not-found。以下路径省略共同前缀 `/app/#/projects/:projectId`。所有行均为源码已定位，运行验收 U。共享组件、嵌入组件、条件子弹窗不能按文件数替代业务功能覆盖统计。

| 路径 | 组件 | 逐页重点 |
|---|---|---|
| `/algorithms` | `Algorithms.vue` | 算法卡片、筛选、展开、编辑、版本、报告、交付 |
| `/materials/negative-pool` | `PublicNegativePool.vue` | 分类、来源、筛选、图库、分页、详情 |
| `/materials/algorithm-negative-pool` | `AlgorithmNegativePool.vue` | 算法池、分类、批量转入与移除 |
| `/materials` | `Materials.vue` | 数据集、素材、标签、图库、预览、批量治理 |
| `/video-tasks` | `VideoTasks.vue` | 创建、详情、进度、切帧结果、入库 |
| `/overview` | `Overview.vue` | 三个Tab、KPI、渐变、统计及算力 |
| `/quality` | `QualityCentre.vue` | 质量检测、评测入口、统计及状态 |
| `/scenario-validation` | `ScenarioValidation.vue` | 三栏、样本、单双模型对比、详情 |
| `/conversion-environment` | `ConversionEnvironment.vue` | 转换资源、芯片厂商、字典 |
| `/ai-configuration` | `AiConfiguration.vue` | 模型配置、诊断、Prompt |
| `/storage` | `StorageManagement.vue` | 存储、缓存、导入、归档、旧迁移 |
| `/changlian-data` | `ChangLianData.vue` | 外部产品、版本、权重、下载、详情 |
| `/materials/annotate` | `FormalAnnotations.vue` | 沉浸式标注、键鼠、草稿、回执 |
| `/labels` | `Labels.vue` | 标签新增编辑、统一、审计、引用 |
| `/materials/upload` | `MaterialUpload.vue` | 旧上传弹窗、后台继续及后处理 |
| `/materials/zip` | `ZipImport.vue` | 上传、确认、标签映射、正负样本 |
| `/materials/tasks` | `UploadTasks.vue` | 任务中心与全局浮窗关系 |
| `/training/tasks` | `TrainingTasks.vue` | 状态Tab、批量操作、进度、恢复 |
| `/training/reports/:jobId` | `NativeTrainingReport.vue` | 训练报告、图表、溯源 |
| `/algorithms/:algorithmId/versions/:versionId/report` | `NativeTrainingReport.vue` | 版本报告、指标、错误样本 |
| `/training/create` | `TrainingCreate.vue` | 原三阶段弹窗、选材、提交 |
| `/ai/tasks` | `AiTasks.vue` | 任务表格、详情、审核、继续 |
| `/ai/create` | `AiCreate.vue` | 创建、素材、模型、试跑 |
| `/ai/cleaning` | `NativeCleaning.vue` | 创建、扫描、复核、清理 |
| `/ai/tasks/:taskId/review` | `AiReview.vue` | 沉浸审核、候选框、消歧、转池 |
| `/algorithms/:algorithmId/versions/:versionId/conversions` | `ConversionHistory.vue` | 同层历史与详情、筛选恢复 |
| `/algorithms/:algorithmId/versions/:versionId/delivery` | `ModelDeliveryNative.vue` | 交付映射、模型及记录 |
| `/conversions/new` | `ConversionCreate.vue` | 目标、参数、专用提交栏 |
| `/conversions/:jobId` | `ConversionDetail.vue` | 验证、停止、日志、下载 |
| `/nodes` | `ServiceNodes.vue` | 节点卡片、操作、资源、令牌 |
| `/nodes/environments` | `TrainingEnvironments.vue` | 训练环境、母模型、安全校验 |
| `/training-presets` | `TrainingPresets.vue` | 训练默认参数及恢复 |
| `/external-publish` | `ExternalPublish.vue` | 新畅联发布、预检、回执 |
| `/platform-integration` | `PlatformIntegration.vue` | 平台同步、映射、诊断 |
| `/platform-integration/migration` | `ExternalMigration.vue` | 外部迁移、预检、继续 |
| `/migration-center` | `MigrationCenter.vue` | 迁移任务、扫描、取消、验收报告 |

## 4. 后续审计闭环标准（不是已完成结果）

每个控件应有稳定 ID、旧入口/owner/有效 CSS、Vue 入口/owner、显示条件/权限、事件、默认值、API、取消/回执、截图与状态覆盖、差异级别、是否授权变更。必须记录隐藏入口、条件弹窗、所有菜单项、嵌套层级及加载/空/异常/禁用/待核验/并发状态。源码扫描只作为发现候选，不可标运行通过。

| 验收维度 | 必须记录 |
|---|---|
| 结构与布局 | DOM 语义、元素位置/宽高、内外边距、网格、对齐、滚动归属、固定区、断点 |
| 视觉 | 生效颜色与色调、字体、图标资源、边框圆角、渐变、阴影、透明度、backdrop-filter、层级、背景纹理 |
| 控件 | 默认、Hover、Focus、Active、Disabled、Loading、选中、长文字、搜索、键盘、无结果 |
| 弹层 | 原生确认/定制弹窗/抽屉/Popover/行内/独立页、打开关闭、遮罩、焦点、ESC、嵌套、回执 |
| 动效 | keyframes、transition-property、duration、delay、easing、transform、opacity、逐阶段画面及 reduced-motion |
| UX | 路径、点击次数、操作顺序、返回、刷新、浏览器前后退、筛选/分页/选中/滚动/草稿恢复 |
| 功能 | 正式 API、参数、权限、服务端结果、请求身份、并发、防重复、失败恢复及状态真实性 |
| 性能 | 同条件加载、切换、滚动、轮询、请求次数；不可用隐藏控件或取消功能换取性能 |

同条件对照使用冻结的真实旧版（排除 vue_* 嵌入和 handoff 混淆）、统一隔离后端种子、账号权限、字体/浏览器/DPR/缩放/时间、1280×720/1440×900/1920×1080 及真实旧版响应式断点。每场景保存 legacy/vue/diff、关键元素 computed style 和边界、操作与请求结果；静态确定区域目标零差异，不自动接受非零阈值。动态效果另验，不用禁用动画的静态图证明动效。必要动态区域最小化遮罩并记录原因；不得自行更新基准、放宽容差、掩盖差异或用不同数据制造相似。采用原有正式测试资产并保持最新安全合同，CI 通过只是独立条件。

外部技术依据（仅用于验证方法，不作为私有项目事实依据）：
- Playwright 官方 [Visual comparisons](https://playwright.dev/docs/test-snapshots)：同环境截图、差异图与像素阈值。
- Playwright 官方 [PageAssertions](https://playwright.dev/docs/api/class-pageassertions)：截图断言及动画选项。
- Playwright 官方 [Trace viewer](https://playwright.dev/docs/trace-viewer)：动作、DOM 快照、网络与时间线。

## 5. 历史审计完整记录（R1/R2，固定 9443aa89）

下文保存历史审计内容；其中“当前 SHA”“当前 Vue”等指当时基线。关于最新首次训练、CI 状态及弹窗失败的归因，以第0节更新为准。

### 畅联云算法训练平台 — Vue UI/UX 独立审计底稿

- 固定源码基线：`9443aa89cabc4c205d748760a98544ac8b095621`，PR #18 Open Draft。
- 审计目标：旧版真实运行产品为唯一 UI/UX 基准；除明确授权的新业务及安全变更外，保持像素及操作等价。不是重新设计产品。
- 审计结论：不予最终验收。**全量运行期像素及操作验收尚未完成**。
- 本文为审计发现及证据索引，不是开发指令，不是代码修改报告。

#### 一、证据范围与分级

已取得完整 Git 文件树（2600 文件）；上一轮扫描 55 个 app、30 个 components、18 个 views Vue 组件的模板、弹层及操作入口。本轮继续读取旧版业务模块、CSS、路由与测试源码，获取 47 张 Vue 相关截图、6 张嵌入式工作台截图及 6 组浏览器轨迹，逐组浏览截图汇总及抽取的代表性轨迹帧。源码中存在历史实现及覆盖规则，不能把声明次数视为最终有效效果次数。没有完整可执行仓库副本、统一数据种子及双端运行期可控环境，因此不能将源码结构扫描、不同夹具的截图或历史轨迹当成全量逐按钮操作实测。

- D：源码中有明确的新旧结构、交互或样式差异。
- R：实际 CI 图像或轨迹支持相关发现（不等于同条件像素验收）。
- S：确认旧版资产、新版结构或测试合同存在；对应行为仍需双端实测。
- U：证据不足，不能通过验收。
- F：固定 SHA 的 CI 实际失败；根因及生产影响需独立核对。

固定源码链接前缀：`https://github.com/jorsamj/aixunlianpingtai/blob/9443aa89cabc4c205d748760a98544ac8b095621/`

#### 二、应用入口及视觉体系

| ID | 审计对象 | 现有证据、差异与未完成核验 | 级别 |
|---|---|---|---|
| A01 | 旧版独立入口 | app.py 3327 读取 static/index.html；不应误用 Vue 嵌入页面作为旧版基准 | D |
| A02 | 独立 Vue SPA | app.py 341 挂载 /app；frontend/src/app/main.ts 创建 hash router，独立 App.vue | D |
| A03 | 嵌入式 Vue | frontend/src/main.ts 提供 mount*；static/main.mjs 以 vue_* 查询参数启用，旧版外壳不证明内部为原生 JS | D/R |
| A04 | 跨应用返回 | vue-app-handoff.js 处理 spa_handoff、项目/算法/版本/任务身份、return_to、return_query，清理 URL 并注入返回链接 | D |
| A05 | 品牌 | 旧版渐变 Logo 与 Vue 深色 brand-mark 不同；Vue 多一行畅联云 | D/R |
| A06 | 侧栏 | App.vue 和 app/style.css 独立实现；默认 200 CSS px，窄屏另有 176px；不能用截图缩放后的宽度作 CSS 精确值 | D/R |
| A07 | 菜单文字与图标 | 数据集→素材库、Element Plus 图标替换原图标、原 nav-arrow 未同结构保留 | D/R |
| A08 | 菜单折叠 | Vue advanced/collapsed 初始为 false，本组件未见持久化；旧版实际刷新/折叠行为需复核 | S |
| A09 | 高级导航 | 旧版 advanced-navigation.js 提供四组业务 Tab 与 localStorage 记忆；Vue 分散为独立页面、局部入口 | D |
| A10 | 面包屑与标题 | 旧版 index.html 有 crumb/title/pageDesc，Vue App.vue 主要为 h1 | D/R |
| A11 | 版本号、刷新 | 旧版顶栏 versionBadge、refreshBtn，Vue 顶栏未呈现对应控件 | D/R |
| A12 | 用户状态 | 旧版头像、登录状态及有效期；Vue session-user 图标+名称；保留认证及 keepalive 不代表 UI 等价 | D |
| A13 | 退出与登录 | Vue http.ts 跳同一 /login?next=...；登录仍由旧 login.html/js/auth.css 承载，不应声称登录视觉已丢失 | S |
| A14 | 全局加载 | 旧版实际轨迹出现启动步骤、百分比、骨架；Vue 路由和工作区初始化需独立对照 | R/U |
| A15 | 顶栏毛玻璃 | 旧 .top 多代 blur(12/14/18px) 声明，Vue .app-header 实色背景；最终值按真实 CSS cascade | D |
| A16 | 主题 | 旧 styles.css 430KB 多代样式；Vue workspace-tokens.css/controls.css/app/style.css 新体系 | D |
| A17 | CSS Token | Vue 主色 #2563eb、控制/面板圆角8px、弹窗16px、控件34px、blur4px；旧版不同业务密度不能统一覆盖 | D |
| A18 | 全局上传浮窗 | static/main.mjs 安装 UploadTaskCenter；Vue App.vue 没有同等可见挂载；UploadTasks 独立页不是等价替代 | D/R |
| A19 | 上传浮窗尺寸 | right20/bottom18、宽 min(430px,100vw-28px)、圆角16、blur16、阴影0 18px 50px rgba(15,23,42,.14) | S |
| A20 | 上传浮窗交互 | 清空失效/已完成、展开收起、重新打开 ZIP、任务层级随 modal 切换、跨页恢复、项目隔离、220ms 进度动画 | S |
| A21 | 小屏导航 | 旧轨迹可见顶部汉堡、侧栏抽出及移动版卡片，Vue 响应式实现需实际对照 | R/U |
| A22 | 独立演示系统 | AI算法底座属于明确隔离入口；不要将其与训练业务的 legacy 跳转一概而论 | S |

#### 三、公共组件与状态级审计

| ID | 审计对象 | 已找到的原有合同或明确差异 | 级别 |
|---|---|---|---|
| C01 | 三点菜单 | row-action-menu.js 使用 top-layer popover、边界检测、图标、键盘定位、退出立即解除点击阻挡 | D/R |
| C02 | 菜单刷新 | row-action-menu 测试保护轮询后保持菜单、操作资格变化关闭、翻页关闭 | S/R |
| C03 | Tooltip | modal.js 管理 hover/focus、定位、滚动/ESC/resize 隐藏及 aria-describedby 恢复 | S |
| C04 | 弹窗栈 | modal-scroll-stability 测试保护顶层 ESC、嵌套原草稿、焦点恢复、重复打开100轮、晚到回执不误关新弹窗 | S |
| C05 | 通用分页 | pagination.js 包含上一页、下一页、页码窗口、每页数量、页码跳转、键盘输入；Vue 部分采用 cursor 上下页 | D/S |
| C06 | 弹窗宽高 | 每个业务弹窗有自己的布局，不允许统一替换为 drawer 或统一尺寸 | D |
| C07 | 动效 | static/styles.css 含25处 keyframes（声明数），93处 transition；app/style.css 本身仅1处 transition，但 Vue 公共和组件局部还有动效 | S |
| C08 | 渐变 | styles.css 中67处渐变声明；另有 auth、overview、service-nodes、upload center 等独立样式 | S |
| C09 | 毛玻璃 | styles.css 中19处 backdrop-filter 声明，含 none；Vue 公共 overlay/footer 使用 blur Token，不能据此推断完全没有毛玻璃 | D/S/R |
| C10 | 登录效果 | auth.css 有28处渐变、3处毛玻璃、5个命名关键帧；仍共享登录页，需保持而非重做 | S |
| C11 | 原生选择器 | 原有 select、定制分类浮层、Uppy、标注画布均有独立交互，不能一律改为 Element Plus 默认控件 | D |
| C12 | 加载、空、失败 | 对每个控件比较原有 loading、skeleton、错误与重试、无权限、禁用、待核验；仅截图首页不能验收 | U |
| C13 | 真实状态 | TaskRuntime、PollRegistry、PageRequestScope 等既有后台状态、轮询、请求取消、过期回执守卫必须保留 | S |
| C14 | 动画实测 | CI ux-sample-evidence.ts 禁用动画截静态图；过渡起止、easing、持续时间及 prefers-reduced-motion 尚未逐条对照 | U |

#### 四、按业务页面与具体操作审计矩阵

| ID | 功能/控件 | 旧版合同与 Vue 现状/待核查项 | 级别 |
|---|---|---|---|
| G01 | 算法库标题 | algorithm-list-runtime.js 429–452 英文 eyebrow、标题、描述；Algorithms.vue 389 起另建工具栏 | D |
| G02 | 同步 | 旧版同步畅联云按钮，Vue 主工具栏仅完整算法管理、新增本地算法 | D |
| G03 | 搜索筛选 | 旧版实时 change 筛选，Vue form submit；app-shell.spec.ts 50 明确测试填搜索后点击查询 | D |
| G04 | 筛选排列 | 来源、行业、类型、训练状态、重置；Vue 顺序、位置不同 | D |
| G05 | 仅看可训练 | 原独立计数开关；Vue 普通按钮 | D |
| G06 | 品目 | 旧版专用多列浮层、最近选择、搜索路径、草稿、应用；Vue el-cascader | D |
| G07 | 排序 | 旧版综合/最近/训练次数/mAP50 横向条；Vue 下拉 | D |
| G08 | 算法头像 | 旧首字44×44、12px圆角、浅蓝渐变；Vue 类型图标 | D/R |
| G09 | 卡片 | 旧版15px圆角、#dfe6ef、阴影、hover 上移1px、160ms；Vue 独立结构 | D |
| G10 | 卡片展开 | 旧版 699 行点击任何非控件子区域；Vue @click.self 仅直接目标触发，标题另有按钮 | D |
| G11 | 卡片信息 | 旧版当前版本、mAP50、训练次数及右侧最近更新；Vue 指标、标签、最新创建等另一布局 | D/R |
| G12 | 详情与报告 | 旧详情、报告、训练、三点；Vue 详情与版本、算法报告、更多等 | D/R |
| G13 | 算法编辑 | Vue 560px drawer，旧版正式打开形式需以有效 owner 核验 | S |
| G14 | 版本详情 | Vue 720px drawer；旧版版本详情、报告、展开、备注、转换及交付的层级需逐项验证 | S |
| G15 | 版本操作 | Vue 仍有旧版训练溯源、提交交付、外部联调，退役诊断等新业务需最小增量保留 | D |
| G16 | 分页 | 旧版带页码与数量；Vue 需保留服务器有界查询并复现显示与可用操作 | S |
| T01 | 训练创建入口 | static/app.js 5168–5190 明确 modal；Vue TrainingCreate 独立路由，真实轨迹/截图证实 | D/R |
| T02 | 训练步骤 | 旧 1 数据与模型、2 训练方案、3 确认创建；Vue 纵向表单 | D/R |
| T03 | 弹窗尺寸 | 旧 max1280、94dvh、标题60px、圆角14、内容横向24px、控件40px | D |
| T04 | 摘要 | 旧右侧280px、sticky；Vue 220–290px另定 | D |
| T05 | 底部 | 旧取消、上一步、下一步、开始训练；Vue 核验并创建训练 | D/R |
| T06 | 草稿 | 旧训练配置→诊断→原图标注→关闭→回到原配置真实轨迹可见，Vue 完整同路径未证实 | R/U |
| T07 | 母模型显示 | 原截图 Vue 显示哈希；CI 截图存在内部长字段及专属 PT 说明 | R |
| T08 | 首次训练 | 当前 TrainingCreate 168 仍将 external+无版本归 scoped；native-training 685–713 明确断言只允许专属 PT；不符合最新用户要求 | D |
| T09 | 迭代训练 | 最新有效版本继承、无效 PT 阻断、冻结及复核必须保留；不能回退为公共母模型 | S |
| T10 | 训练方案 | 四模式、设备、资源策略、默认值、参数展开、输入顺序需对照；现有业务默认不因像素复刻回退 | S/U |
| T11 | 提交动画 | 旧真实提交期间白色模糊层、三阶段校验、进度环、提示；Vue 完整动态还原未证实 | R/U |
| T12 | 提交异常 | 旧独立训练暂不可开始弹窗、返回配置、问题诊断；Vue 行内告警/确认需对照 | D/R |
| T13 | 训练素材选择 | 旧专用 picker；Vue TrainingMaterials 仍有完整旧版入口 | D |
| T14 | 选材方式 | 旧网格/紧凑列表、更多筛选、全选本页/筛选/全部、反选、全部不选、冻结、清空排除 | S |
| T15 | 选材预览 | 原图、发现目标去标注、失败重试、已选移除；Vue 完整行为待证 | S/U |
| T16 | 样本确认 | 旧 training-material-summary-runtime 包含部分覆盖预览、逐页负样本、返回调整、确认创建 | S |
| T17 | 冲突治理 | 旧重复GT对比、分批补审、暂停、全选、排除本次、删除安全预览；必须逐按钮验证 | S/R |
| T18 | 任务列表 | 旧训练状态横向 Tab、查询、重置、批量操作、列表进度条、日志、更多；Vue TrainingTasks 采用类型/状态下拉及另一列顺序 | D/R |
| T19 | 任务列表行操作 | 旧详情、日志、插队、暂停、继续、停止、报告、删除；Vue 多项放进任务详情抽屉 | D |
| T20 | 任务详情 | 旧 TrainingRecoveryRuntime 专用 overlay；Vue 680px drawer | D |
| T21 | 任务恢复 | 临时空间、Checkpoint、冲突诊断、去补审、核验状态、复制ID、日志等旧版能力需完整承接 | S |
| T22 | 任务筛选与进度 | 旧任务状态计数、运行时长、剩余时间、进度动画、滚动定位及选择稳定性必须复核 | S |
| R01 | 算法报告 | 旧算法综合训练报告专用 modal CSS；Vue AlgorithmReport 1050px dialog，兼容历史入口 | D/S |
| R02 | 训练报告 | 旧报告 modal；Vue NativeTrainingReport 路由，仍有完整报告/溯源入口 | D |
| R03 | 独立评测 | Vue 820px workspace drawer、960px报告drawer、680px任务drawer、90%选择弹窗，旧版 modal/高级工作台需逐个核验 | D/R |
| R04 | 评测指标 | ECharts/指标卡/图例/阈值/曲线/混淆矩阵/FP/FN/图像比例，必须用同数据实测 | U |
| R05 | 报告滚动 | 旧 report scope、首屏、modal scroll 测试已存在，不可只比较最终数值 | S |
| R06 | 补充训练 | 旧 advanced-evaluation 的困难样本、候选确认、人工审核、反馈历史及后续训练；Vue TrainingIteration 需逐项核对 | S |
| M01 | 素材库 | Materials.vue 保留旧版素材治理跳转；旧版 material-workspace.css 专用图库 | D |
| M02 | 图库 | 旧 4:3 thumbnail，失败图片隐藏旧框，网格/紧凑列表及图片状态；Vue 多种素材宿主 | S |
| M03 | 素材详情 | 旧 material-presentation.js 图片详情 modal、图片与280px信息栏、上下张与适应；Vue MaterialLibrary 960px drawer | D |
| M04 | 图片更多操作 | 原 material-float-menu 固定定位及退役；新版位置、层级、菜单项目逐项核查 | S |
| M05 | 素材分页与选择 | 当前页/全筛选/反选、选中集、跨页排除、删除后恢复，需同一服务端状态验证 | S/U |
| M06 | 批量治理 | Vue 560px弹窗、数据集目录680px、改名480px；对照旧版归属及用途流程 | S |
| M07 | 公共负样本 | 旧专用网格与筛选、4:3预览、渐变摘要、分类/来源/审核；Vue PublicNegativePool 另建布局 | S |
| M08 | 算法负样本 | AlgorithmNegativePool 有旧版跳转，NegativePool 兼容完整审核分类入口 | D |
| M09 | 负样本分类 | Vue 820px分类弹窗；旧分类创建、改名、启停、批量添加移除、筛选及预览需对照 | S |
| M10 | 图片上传 | 原 Uppy Dashboard 390px 高度、模态宿主、关闭生命周期、失败重选；Vue MaterialUpload 独立页 | D |
| M11 | 上传确认 | 正/负样本、清洗/无需清洗、稍后处理、分类刷新、新建、恢复回执、入库；旧 upload-confirmation.js 已实现 | S |
| M12 | ZIP上传 | 旧 Uppy ZIP modal、独立文件暂停恢复及后台导入，Vue ZipImport 独立页及兼容入口 | D |
| M13 | ZIP标签确认 | 旧 zip-review-presentation.css 左右比例1.55:1、sticky footer、5列指标、断点、样例网格 | S |
| M14 | ZIP复杂操作 | 一键使用原标签、创建标签、映射、批量正负样本、无标注、文件夹归集、稍后处理、取消/重试 | S |
| M15 | 全局上传中心 | 与 A18–A20 共用，不得用独立上传页替代 | D |
| N01 | 人工标注宿主 | 旧图片标注工作台 modal；Vue FormalAnnotations 独立 immersive 路由及完整标注台入口 | D/R |
| N02 | 三栏 | 旧148px / 自适应 /292px，窄屏132px / 自适应 /272px，42px队列缩略图 | S |
| N03 | 画布 | 旧6px遮罩模糊、18px点阵背景、画布 world 禁止非必要动画；不能统一成普通背景 | S/R |
| N04 | 标注按钮 | 原选框、缩放、平移、撤销重做、适应、删除、标签修改、上一下一、保存、快捷键；需全状态核对 | S |
| N05 | GT安全 | 标签颜色、自然像素、错误图片不显示过期框、Ctrl+S、保存恢复；原测试已有保护 | S |
| N06 | 标签管理 | Vue Labels 520px新增/删除 dialog；标签目录、统一、审计、引用数、颜色、快捷键、引用保护需对照 | S/R |
| N07 | 标签修复 | LabelAudit 650px确认及920px样例弹窗；完整性审计、候选修复、任务取消、历史分页、样例查看 | S |
| I01 | AI创建 | 旧 ai-create 工作台及专用加载；Vue AiCreate 路由，仍保留旧版入口 | D |
| I02 | 参考图与试跑 | 旧原图/临时人工基准/AI结果/叠加比对、编辑框、复制GT、无目标确认；Vue 1120px试跑dialog 需逐操作验证 | S |
| I03 | AI任务 | 旧原任务行详情/审核/继续、轮询 patch；Vue AiTasks 820px dialog，嵌入 AiAnnotationTasks 920px drawer，两套需区别 | D |
| I04 | AI审核 | 原三栏、沉浸式、固定操作栏、8px遮罩；Vue AiReview 仍有完整审核入口 | D/R |
| I05 | 审核选中 | 网格/列表、跨页、可转池、待消歧、全筛选、取消选择、冻结、入库及待核验 | S |
| I06 | 候选编辑 | 原 ai-candidate-editor-layer blur8、候选编辑/原图/GT身份、保存恢复；新版完整对照未证实 | S |
| I07 | IoU消歧 | Vue 680px dialog，原手工/自动模式、IoU、置信度、保留标签、后台任务、人工确认及草稿 | S |
| I08 | 转池 | Vue720px dialog；原转池预检、跨页排除、部分完成、原请求核验、撤销和历史 | S |
| I09 | 自动清洗 | Vue850px创建、560px删除；原范围选择、质量扫描、去重、结果复核、删除预检、正式入库 | S |
| V01 | 视频切帧 | Vue620px创建、620/1000px详情；原视频、切帧方式、预估、任务、暂存帧及入库需对照 | S |
| V02 | 暂存帧 | 原全选本页/全部、取消选择、预览、下载、确认入库、原任务恢复 | S |
| O01 | 总览 | 旧 overview-tabs 专用3个Tab、渐变 KPI、青蓝/绿色渐变进度、GPU卡片；Vue Overview 有原总览入口 | D/S |
| O02 | 质量中心 | QualityCentre 有完整评测工作台入口；质量数据范围和状态不能回归 | D |
| O03 | 场景实测 | 原三栏184/自适应/260px、窄屏150/自适应/230px、4:3缩略图、单双对比、6列指标 | S |
| O04 | 场景详情 | Vue640px drawer，创建760px、A/B1100px dialog；原检测详情 modal、图像查看/停止/反馈需对照 | D/S |
| O05 | 智能素材分析 | 原智能素材质量分析 modal、三栏比例1:2.7:1.2、局部工具栏特定规则关闭毛玻璃；Vue SmartAudit 独立实现 | S |
| P01 | 模型转换 | 旧版本转换 modal、同层记录/详情、返回、必要参数直接可见；Vue ConversionHistory/Detail 路由及兼容入口 | D/S |
| P02 | 创建转换 | 旧专用提交栏 blur8、浅色渐变侧区；Vue ConversionCreate 独立或嵌入模式 | D/S |
| P03 | 转换详情 | 旧停止、日志、数值验证、板端验收、下载；Vue 520px停止/数值验证弹窗、560px板端确认 | S |
| P04 | 转换环境 | 原转换资源/厂商与芯片字典 Tab，新增编辑620px弹窗、检测、字典编辑/引用/停用删除；Vue 多个旧入口 | D/S |
| P05 | 交付 | 原新畅联模型交付弹窗、厂商对应表、历史转换成果、技术回执、发布核验；Vue 独立页面及旧跳转 | D |
| P06 | 平台对接 | 旧专用保存栏blur8、诊断、同步、外部清理、厂商对应表；Vue 编辑映射560px、JSON/选择器等需核查 | D/S |
| P07 | 畅联云数据 | 原产品/版本/权重、详情、复制、原始数据、下载；Vue840px权重dialog，保留原数据查看 | D/S |
| P08 | 历史迁移 | ExternalMigration/MigrationCenter 扫描、预检、确认、继续、取消、下载验收，旧实际操作与外部身份需对照 | S |
| S01 | 节点管理 | 旧卡片、资源网格、青蓝渐变资源条、Worker/GPU/板端；Vue ServiceNodesOverview 有完整管理入口 | D/S |
| S02 | 节点操作 | 新增编辑、连接测试、启停、轮换Token、删除、复制和保存Token；Vue 对应弹窗及安全反馈需对照 | S |
| S03 | 训练环境 | 原高级 Tab 的环境、母模型、诊断；Vue TrainingEnvironments 仍有原节点配置 | D |
| S04 | 母模型管理 | 原上传、登记、扫描授权目录、全机深度、检测指定目录、安全校验、安装至节点、取消；Vue 部分入口和独立页面 | S |
| S05 | 训练策略 | 默认值、参数、保存、恢复平台默认；Vue 独立菜单/表单，旧入口与样式需核查 | S |
| S06 | AI配置 | 原AI模型/提示词模板 Tab；Vue AiConfiguration 仍有原模型配置，800px编辑、760px诊断、700px模板 | D/S |
| S07 | 存储管理 | 原存储资源/空间缓存/旧素材兼容迁移 Tab；Vue StorageManagement 多处旧入口 | D |
| S08 | 存储操作 | 源新增/编辑680px、导入760px、重扫760px、缓存占用、引用保护、归档、扫描上传、复制诊断 | S |
| S09 | 旧素材迁移 | legacy-material-compatibility.js 有全面检查、暂停、继续、分页、修复预览、迁移当前页元数据，需明确 Vue 对应入口 | S/U |
| S10 | 字典/配置工作台 | CatalogPreview/CatalogEditor/ConfigurationCenter/ProductWorkbench 等需区分嵌入宿主与独立 SPA，不能重复统计迁移覆盖 | D/S |

上述矩阵中的 S/U 不代表该功能缺失，也不代表验收通过；需要在同一环境、同一权限及同一数据下核验。

#### 五、当前 SHA 的 CI 阻断（独立于视觉）

| Run | Job | 实际结果 |
|---|---|---|
| 47786840998 Frontend Runtime Stabilization | browser-navigation (3) 146520018455 | 137 passed、3 failed。两个 training-duplicate-conflicts 场景被 TRAINING_MOTHER_MODEL_NOT_REGISTERED 拒绝；training-on-demand-admission 预期任务提交后创建弹窗消失，实际仍存在 |
| 47786853400 External Algorithm Platform PR | real-chrome 146519078090 | 8 passed、1 failed。来源筛选 internal 后，外部算法“待同步抽烟检测”仍可见 |
| 47786853229 Remote Training Runtime PR | preparation-contract 146519078522 Ubuntu、146519078239 Windows | 两个 OS 均失败。已检查 Ubuntu 日志：test_training_prepare_then_handler_runs_and_commits_verified_result[False/True] 失败，frozen mother model file is not readable，2 failed、42 passed。Windows 具体错误未逐条核对 |

上述失败不能在没有进一步证据时归因于 Vue 迁移或实际生产故障；尤其不能为了修复测试而放宽 PT 安全校验。新畅联无历史版本仍被 Vue 的 scoped 分支和现有测试固化，是独立的用户需求不符，不能将其算作像素复刻的基准。

#### 六、图像与轨迹证据索引

- CI Run： https://github.com/jorsamj/aixunlianpingtai/actions/runs/47786840998
- Artifact 16045034288：47张 Vue/嵌入/评测等场景 PNG，包含独立 SPA 与试用入口；相关截图汇总 `audit-contact-16045034288-1.png` 至 `-6.png`。
- Artifact 16046625469：6 张工作台 PNG；汇总 `audit-contact-16046625469-1.png`。这是旧外壳中的 Vue 试用工作台，不是独立 SPA 全站证明。
- Artifact 16046516355：6 组 Playwright trace.zip；抽取代表性帧汇总 `legacy-trace-audit-1.png` 至 `-6.png`。分别覆盖算法菜单边界、训练列表菜单、算法菜单键盘、训练诊断、重复GT核验及标注、训练提交。不是完整视频逐帧验收。
- 用户原始两张截图：创建训练任务 Vue、旧算法库。不同页面，不计算像素差异。

#### 七、验收未闭合部分与结论

1. 缺乏完整可执行仓库及同一隔离后端的双端浏览器执行环境。已取得 Vue 编译产物，但不足以启动完整旧版及后端。
2. 103 个 Vue 组件的结构扫描不等于每一条业务逻辑审阅；旧 app.js 包含多代同名函数、覆盖及历史分支，需要运行时 Owner/实际入口索引。
3. 缺少统一种子、同一视口/DPR/字体/浏览器的旧版与 Vue 配对图；无法给出真实逐像素差异值。
4. 缺少每个可达状态的 computed style、hover/focus/disabled/loading、浮层层级、键盘操作、动效时间轴及请求/回执对照。
5. CI 当前存在真实失败，不可宣称功能全绿。
6. 未改代码、未改版本、未启动生产任务、未操作 A800、生产数据库、真实新畅联或正式 OSS/NAS。

审计结论：已经有充分证据否决当前 Vue 的像素级 UI/UX 验收。源码与已取得的运行证据形成了审计底稿，但尚不能宣布用户要求的“每个页面、每个弹窗、每个按钮、每条逻辑实际逐一验证”全部完成。只有补齐上述缺失证据才允许签署最终审计。


## 6. 历史第三轮补充审计完整记录（R3，固定 9443aa89）

以下为历史审计原记录，最新状态及修正以第0节为准。

### Vue UI/UX 第三轮独立补充审计（证据约束版）

固定基线：`9443aa89cabc4c205d748760a98544ac8b095621`，PR #18 Open Draft。
本轮为只读审计，不修改仓库、不部署、不制作开发提示词。

#### 1. 验收口径与真实边界

旧版真实产品是 UI/UX 唯一基准；布局、控件、入口、色彩、色调、渐变、边框、毛玻璃、阴影、动画、弹层形态、操作路径全部纳入逐项验收。安全及已获授权的新业务变化保留。不得为了追求截图一致而恢复已经确认的业务错误。没有真实证据不得标为通过。

本轮重新读取 55 个独立 app、30 个共享 components、18 个嵌入式 views 的 Vue 组件源码，重点做确认调用及兼容入口扫描；扫描不能证明每个动态按钮实际出现或所有操作已测试。完整文件树与远端 SHA 已核验；前一轮审计报告仍作为基础，本文件记录新增、补充与纠正。源码链接统一前缀：https://github.com/jorsamj/aixunlianpingtai/blob/9443aa89cabc4c205d748760a98544ac8b095621/

证据分级：D=可直接定位的源码差异；R=CI真实记录支持；U=尚无同条件双端实测；F=实际失败；S=已经确认存在的资产或规则。D/R/F不代表完整运行验收通过。

#### 2. 训练任务列表新增确定差异（D）

旧版 `static/modules/training-task-visibility-runtime.js` 165–211、280–310、341–365、414–447；Vue `frontend/src/app/TrainingTasks.vue` 40、109–117、154–193、558–561及详情操作区。

| ID | 项目 | 旧版源码 | Vue源码 | 结论 |
|---|---|---|---|---|
| R3-T01 | 页头 | 算法生产 / 训练任务、标题、说明、＋新建训练任务 | 任务列表、完整训练任务工作台、新建训练 | 结构不同 |
| R3-T02 | 状态Tab | 全部、进行中、排队中、已完成、失败、已停止及数量 | 状态下拉，未见该组Tab | 独立Vue缺同等入口 |
| R3-T03 | 搜索 | 任务名称 / 训练任务 | 任务ID或阶段 | 搜索入口文字和字段语义不同；后端匹配范围待实测 |
| R3-T04 | 所属算法筛选 | 独立下拉 | 列表筛选仅状态和类型 | 独立Vue缺同等筛选 |
| R3-T05 | 优先级筛选 | 独立下拉 | 同上 | 独立Vue缺同等筛选 |
| R3-T06 | 查询及重置 | 查询、重置 | 查询、刷新 | 控件和行为不等价，刷新不能直接当重置 |
| R3-T07 | 批量模式 | 批量操作/退出批量，按模式显示选择框 | 列表常驻复选框，selectable=deletableRow | 交互结构不同 |
| R3-T08 | 批量选择 | 全选当前页、仅选可删除、清空选择 | 表格选择及清空选择 | 需恢复明确业务入口 |
| R3-T09 | 批量暂停 | batchAction('pause',ids) | 批量区只开放删除 | 独立Vue未承接同等批量操作 |
| R3-T10 | 批量继续 | batchAction('resume',ids) | 同上 | 同上 |
| R3-T11 | 批量停止 | batchAction('stop',ids) | 同上 | 同上 |
| R3-T12 | 批量删除 | 批量操作栏 | 删除已结束训练记录及待核验保护 | 不得丢弃新版待核验安全机制 |
| R3-T13 | 临时空间 | 历史临时空间只读检查按钮 | 未见同等列表入口 | 单独核查承接 |
| R3-T14 | 列表列序 | 所属算法、训练任务、状态、优先级、进度、总历时、剩余时间、当前阶段、首次训练开始、操作 | 选择框、任务ID、类型、状态、进度/阶段、算法/版本、运行设备、耗时、预计剩余、创建时间、操作 | 已确认信息架构改变 |
| R3-T15 | 行操作 | 详情、日志、按资格插队/停止/暂停/继续/报告/删除及更多菜单 | 列表直接详情和训练报告，其他动作主要进入详情抽屉 | 操作层级改变，不等于全系统功能彻底缺失 |
| R3-T16 | 详情 | 专用训练详情弹层及恢复工作台 | 680px级抽屉 | 需同条件实测还原 |
| R3-T17 | 分页 | 默认pageSize=10；旧版分页工具 | cursor上一页/下一页 | 旧版分页体验需复核，不能以数据能翻页为通过 |
| R3-T18 | 进度 | 专用进度条、Epoch/Batch、阶段、节点、ETA状态 | 列表百分比/阶段文字及抽屉详细进度 | 视觉密度、字段、状态表达不同 |

不能简单删除新版的任务待核验、防重复、服务端终态及权限约束。业务能力还在旧版并不等于独立Vue已经承接。

#### 3. 算法库筛选的确定交互差异（D）

旧版 `static/modules/algorithm-list-runtime.js` 651–680：resetFilters重置查询/品目/来源/状态/行业/类型、返回第一页；input立即setFilters；change立即setFilters；品目搜索、草稿选择单独处理。Vue `frontend/src/app/Algorithms.vue` 198附近的load/filterQuery/applyFilters/search/paginate/toggleTrainable及389–415模板：表单提交查询，filters与appliedFilters分离；排序为下拉；路由参数记录筛选。`frontend/tests/app-shell.spec.ts` 50 明确填搜索后点击查询。

需恢复原搜索、筛选、排序、品目浮层、清空及操作路径；Vue路由记忆可保留为底层实现。不可因旧版来源筛选当前CI失败而复制错误的筛选结果。旧版自动应用与新版显式查询的交互差异已确定；每个筛选的响应速度、同条件成员结果仍未逐一实测。

#### 4. 小窗口导航与全局外壳（D/S）

`static/index.html` 29–36具有sideBackdrop、sidebar、折叠按钮；`static/styles.css` 93、106、117、120：侧栏与主内容有220ms过渡声明，900px及以下使用侧栏移出屏幕、mobile-open、遮罩及汉堡入口。`frontend/src/app/style.css` 94–95、112–124、126–152：900px以下缩窄侧栏，600px以下应用外壳变为块布局，导航横向滚动，折叠按钮隐藏；桌面折叠58px；侧栏按钮颜色过渡。原声明可能被后续CSS覆盖，精确生效值需实测，不能把截图尺寸当CSS px。`App.vue` 69–100：无旧版等价汉堡遮罩DOM、无旧版顶栏版本号/刷新/面包屑结构，保留项目切换；advanced/collapsed初始化false，本组件没有对应持久化读写。移动端差异不是主观判断，结构及断点机制不同。

独立演示系统 `AI算法底座` 保留边界；旧登录页仍共享，不要求无意义重建。高级Tab原有记忆机制、顶部栏及上传浮窗的毛玻璃/阴影/动画以旧版真实生效值为准。

#### 5. 确认框类型：反向核验及纠偏（D/S）

旧版自身存在浏览器原生确认框，不能将所有 `window.confirm` 认定为Vue退化。`tests/browser/row-action-menu.spec.mjs` 167–168明确等待浏览器dialog并检查停止训练提示。旧 `static/app.js` 790、1756、1776、2159对应删除存储源/模型配置/Prompt/转换资源原生确认；`static/modules/external-algorithm-publish.js` 538发布确认；`static/modules/smart-material-audit.js` 161只读分析确认。

| Vue定位 | 操作 | 证据分类 |
|---|---|---|
| app/TrainingTasks.vue 160,239,289,352,541 | 批量删除、结束核验、停止、恢复、删除 | 原生确认；停止旧版也有原生确认；其他逐项对照 |
| app/TrainingIteration.vue 52 | 迭代确认 | 原生确认候选，旧形态待核对 |
| app/NativeAiCandidateEditor.vue 193 | 重新载入草稿 | 原生确认，待核对 |
| app/FormalAnnotationEditor.vue 80 | 未保存离开 | 原生确认，待核对 |
| app/SmartAudit.vue 99,150,171,181 | 创建/复核/取消/重试 | 原生确认，旧创建也存在原生确认 |
| app/NativeCleaning.vue 309,310,387 | 保留全部/停止/结果核对 | 原生确认，待核对 |
| app/ScenarioValidation.vue 90 | 清理损坏待核记录 | 原生确认，保留安全语义 |
| app/ConversionDetail.vue 141 | 重试验证 | 原生确认，待核对 |
| app/ConversionEnvironment.vue 109 | 删除资源 | 旧版亦有原生确认 |
| app/TrainingEnvironments.vue 163 | 母模型安全校验 | 原生确认，待核对 |
| app/ExternalPublish.vue 97 | 发布版本 | 旧版亦有原生确认 |
| app/PlatformIntegration.vue 108 | 同步主数据 | 原生确认，旧形态待核对 |
| app/AiConfiguration.vue 234 | 删除模型 | 旧版亦有原生确认 |
| app/AiPromptSettings.vue 72 | 删除模板 | 旧版亦有原生确认 |
| app/StorageManagement.vue 178,200 | 连接测试及删除确认 | 178为confirm；200实际是ElMessageBox.prompt，不能误报为原生prompt |
| components/AlgorithmCatalogOperations.vue 41 | 重试产物清理 | 原生确认，待核对 |
| components/MaterialBatchGovernance.vue 104 | 清除待核验记录 | 原生确认，保留防重复合同 |
| components/ModelVersionDetails.vue 54–55 | 权重下载/批量后台下载 | 原生确认，待核对 |
| views/ServiceNodesOverview.vue 36,109,142 | 节点相关确认 | ElMessageBox.confirm，不是浏览器原生confirm |

以上是源码调用点，不代表所有情况实际触发；不得一律改自定义弹窗或一律用原生confirm。旧版确认形式、内容、顺序、取消后的状态必须逐操作核对。

#### 6. 上传、素材及跨应用入口（D/S）

- `static/modules/uppy-image-view.js` 12、18、71：原Uppy中文Dashboard高390px，旧版图片上传由专用modal承载，含关闭·后台继续。Vue `app/MaterialUpload.vue` 9、190–206、467–479仍复用mountImageUppyView，不能错误声称Uppy丢失；但改成独立上传页面，包含独立进度、确认区及旧工作台链接。需要核对关闭后传输、全局浮窗、返回筛选及重复提交保护。
- `static/modules/uppy-zip-view.js` 7：旧版专用上传ZIP弹窗与关闭·后台继续；Vue `app/ZipImport.vue` 8、189–198、214–249复用adapter，页面内导入任务及上传状态。保留底层实现不等于操作形式相同。
- `app/Materials.vue` 62–65、90–92存在legacyMaterials跳转，`views/MaterialLibrary.vue` 109、117存在仅在非standalone时的200张限制。不得将嵌入式预览限制错误报告为独立Vue全量选择限制。
- `views/MaterialLibrary.vue` 144在非standalone时为只读浏览、旧工作台入口，独立app通过standalone复用；同一组件在两种宿主行为不同。
- 其余确认的直接旧版链接见上一轮矩阵；本轮复核 `Algorithms.vue` 389、462、493、498；`TrainingTasks.vue` 558、625–626；`NativeTrainingReport.vue` 189、289；`Materials.vue` 217；`MaterialUpload.vue` 468、477；`ZipImport.vue` 218；`AiTasks.vue` 208、252；`AiReview.vue` 226；`NativeCleaning.vue` 405、500；`Overview.vue` 103；`QualityCentre.vue` 87；`ConversionCreate.vue` 282、288；`ConversionDetail.vue` 350；`ConversionEnvironment.vue` 153；`TrainingEnvironments.vue` 220；`ExternalPublish.vue` 217、218、284；`PlatformIntegration.vue` 401；`ChangLianData.vue` 126；`AiConfiguration.vue` 262；`StorageManagement.vue` 268、312、319、353；`StorageRescan.vue` 237；`components/AlgorithmReport.vue` 118；`components/LabelAudit.vue` 205、257。此列表是核实的直接链接，不声称穷尽所有动态回调及跨应用入口。

#### 7. CI轨迹实证与失败归因（R/F）

原始证据：CI Run 47786840998，artifact 16046516355，包含6组Playwright ZIP轨迹。逐条解析 `*-trace.trace` 及 `*-trace.network`，共 676 条DOM快照记录、583 条录像帧记录、95 条所选交互方法调用（其中 41 次click调用）。生成以下机器可读附件：
- TRACE_ACTIONS：选择了点击、键盘、确认、视口调整、导航等方法的原始调用记录；方法调用次数不是独立按钮数量，也不是测试通过数。
- TRACE_NETWORK：三次真实train/start请求的HTTP状态、业务码、响应消息及原始SHA1。
- TRACE_SUMMARY：逐轨迹DOM快照与录像帧记录、动作数；快照数不代表页面数。

三个训练失败轨迹的实际POST `/api/v12/projects/<fixture-project>/train/start` 均返回409 `TRAINING_MOTHER_MODEL_NOT_REGISTERED`。之前第三例只看到弹窗未关闭，现在已查证创建本身被拒绝，不能据此认定弹窗关闭逻辑有独立缺陷。需再区分测试夹具登记不符合最新规则与正式准入缺陷，禁止绕过安全校验。原CI失败归属不变。

本次仍未取得同一真实后端、同一账号、同一数据、同一视口的新旧双端逐按钮证据。尝试直接拉取仓库失败（Could not resolve host: github.com）；本地Playwright Trace Viewer服务可启动，但Chromium访问本地地址返回ERR_BLOCKED_BY_ADMINISTRATOR，未继续绕过。下载的编译产物及原始轨迹仍可离线解析，不等于完整运行期环境。未进行任何生产操作。

#### 8. 验收结论

独立Vue仍不满足用户明确的UI/UX像素级等价要求；源代码中已经有多项确定的结构、流程及入口差异。旧版资产中包括毛玻璃、渐变、阴影、颜色、动画、图库、专用弹层、状态记忆，不能被统一Token或默认控件随意覆盖。保留最新业务和安全合同。本轮不是完整最终验收：全量运行期逐页面、逐弹窗、逐按钮、逐状态对照，实际生效computed style、像素差异、动态效果以及功能数据验证仍未完成。不得把任何未完成项标为通过。

技术参考（不用于替代本仓库证据）：Playwright https://playwright.dev/docs/trace-viewer 、https://playwright.dev/docs/test-snapshots 、https://playwright.dev/docs/api/class-pageassertions 。静态截图比对需要一致环境；默认截图动画禁用及颜色阈值不能自动证明零差异，动画另验。


## 7. 原始 CI 轨迹数据整合（历史证据，9443aa89）

以下表格直接从先前生成的 CSV 读取并转换，不是重新执行测试。原归档编号 16046516355，CI Run 47786840998。

### 7.1 逐轨迹统计

原 CSV SHA256：`2f51f561be2ec267d6cf4f6b676aad0b7511475e02b6898b4267b04b875b1587`。

| 轨迹编号 | 原始归档条目 | DOM快照记录数 | 录像帧记录数 | 所选交互方法调用数 | click调用数 | keyboardPress调用数 | selectOption调用数 | check调用数 | 视口调整数 | 训练提交结果 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 196 | 145 | 28 | 8 | 10 | 0 | 0 | 4 |  |
| 2 | row-action-menu-training-p-4cc51-nd-pagination-invalidate-it/trace.zip | 168 | 153 | 22 | 10 | 4 | 0 | 0 | 6 |  |
| 3 | row-action-menu-row-menu-m-de310-t-keyboard-and-single-owner/trace.zip | 101 | 128 | 15 | 3 | 6 | 0 | 0 | 4 |  |
| 4 | training-duplicate-conflic-15d4c-iled-history-stays-distinct/trace.zip | 39 | 33 | 8 | 5 | 0 | 0 | 0 | 1 | 409 TRAINING_MOTHER_MODEL_NOT_REGISTERED |
| 5 | training-duplicate-conflic-fa170-d-rechecks-before-admission/trace.zip | 109 | 61 | 17 | 12 | 0 | 1 | 0 | 3 | 409 TRAINING_MOTHER_MODEL_NOT_REGISTERED |
| 6 | training-on-demand-admissi-bc441-ask-controlled-timing-only-/trace.zip | 63 | 63 | 5 | 3 | 0 | 0 | 1 | 0 | 409 TRAINING_MOTHER_MODEL_NOT_REGISTERED |

### 7.2 训练请求失败网络证据

原 CSV SHA256：`3b67ad65d53f7b27d29680a81405b6b8a3601bd99fcf946eb1dd0b071651d10f`。

| 轨迹编号 | 原始归档条目 | network文件 | 方法 | API路径(项目ID已替换) | HTTP状态 | 错误码 | 错误消息 | 原始响应资源SHA1 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | training-duplicate-conflic-15d4c-iled-history-stays-distinct/trace.zip | 0-trace.network | POST | /api/v12/projects/<fixture-project>/train/start | 409 | TRAINING_MOTHER_MODEL_NOT_REGISTERED | 该文件尚未登记为母模型资产；请先在母模型管理登记并完成安全校验与来源核对 | 2d53ed9ae23ee85ba7e235e60ed97460381e94ae.json |
| 5 | training-duplicate-conflic-fa170-d-rechecks-before-admission/trace.zip | 1-trace.network | POST | /api/v12/projects/<fixture-project>/train/start | 409 | TRAINING_MOTHER_MODEL_NOT_REGISTERED | 该文件尚未登记为母模型资产；请先在母模型管理登记并完成安全校验与来源核对 | 2d53ed9ae23ee85ba7e235e60ed97460381e94ae.json |
| 6 | training-on-demand-admissi-bc441-ask-controlled-timing-only-/trace.zip | 1-trace.network | POST | /api/v12/projects/<fixture-project>/train/start | 409 | TRAINING_MOTHER_MODEL_NOT_REGISTERED | 该文件尚未登记为母模型资产；请先在母模型管理登记并完成安全校验与来源核对 | 2d53ed9ae23ee85ba7e235e60ed97460381e94ae.json |

### 7.3 全部已提取的95条交互调用

原 CSV SHA256：`4fb53754c0dbc4ef07a720fabd7fcc2ebff87a93a6fc74bd256200120730370b`。

| 轨迹编号 | 原始归档条目 | trace文件 | callId | 方法 | 定位或参数 | 键位 | 动作结束记录 | 解释限制 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@401 | goto | / |  | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@425 | setViewportSize | {"width": 1920, "height": 1080} |  | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@433 | click | .entity-more summary >> nth=-1 |  | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@459 | keyboardPress | Escape | Escape | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@461 | setViewportSize | {"width": 1440, "height": 900} |  | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@469 | click | .entity-more summary >> nth=-1 |  | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@495 | keyboardPress | Escape | Escape | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@497 | setViewportSize | {"width": 1366, "height": 768} |  | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@505 | click | .entity-more summary >> nth=-1 |  | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@531 | keyboardPress | Escape | Escape | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@533 | setViewportSize | {"width": 375, "height": 812} |  | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@541 | click | .entity-more summary >> nth=-1 |  | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@567 | keyboardPress | Escape | Escape | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@575 | focus | .entity-more summary >> nth=0 |  | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@577 | keyboardPress | Space | Space | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@585 | keyboardPress | ArrowDown | ArrowDown | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@589 | keyboardPress | Escape | Escape | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@591 | focus | .entity-more summary >> nth=0 |  | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@593 | keyboardPress | Space | Space | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@595 | keyboardPress | Tab | Tab | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@602 | click | .entity-more summary >> nth=0 |  | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@604 | click | internal:role=menuitem[name="删除"s] |  | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@607 | dismiss |  |  | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@612 | click | .entity-more summary >> nth=0 |  | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@618 | accept |  |  | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@635 | click | .entity-more summary >> nth=0 |  | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@641 | keyboardPress | Escape | Escape | RECORDED_END | 动作结束不等于业务成功 |
| 1 | row-action-menu-bottom-scr-c2409-confirmation-and-project-UI/trace.zip | 0-trace.trace | call@643 | reload |  |  | RECORDED_END | 动作结束不等于业务成功 |
| 2 | row-action-menu-training-p-4cc51-nd-pagination-invalidate-it/trace.zip | 0-trace.trace | call@162 | goto | / |  | RECORDED_END | 动作结束不等于业务成功 |
| 2 | row-action-menu-training-p-4cc51-nd-pagination-invalidate-it/trace.zip | 0-trace.trace | call@192 | click | .entity-more summary >> nth=0 |  | RECORDED_END | 动作结束不等于业务成功 |
| 2 | row-action-menu-training-p-4cc51-nd-pagination-invalidate-it/trace.zip | 0-trace.trace | call@212 | keyboardPress | Escape | Escape | RECORDED_END | 动作结束不等于业务成功 |
| 2 | row-action-menu-training-p-4cc51-nd-pagination-invalidate-it/trace.zip | 0-trace.trace | call@214 | setViewportSize | {"width": 1920, "height": 1080} |  | RECORDED_END | 动作结束不等于业务成功 |
| 2 | row-action-menu-training-p-4cc51-nd-pagination-invalidate-it/trace.zip | 0-trace.trace | call@226 | click | .entity-more summary >> nth=0 |  | RECORDED_END | 动作结束不等于业务成功 |
| 2 | row-action-menu-training-p-4cc51-nd-pagination-invalidate-it/trace.zip | 0-trace.trace | call@242 | keyboardPress | Escape | Escape | RECORDED_END | 动作结束不等于业务成功 |
| 2 | row-action-menu-training-p-4cc51-nd-pagination-invalidate-it/trace.zip | 0-trace.trace | call@244 | setViewportSize | {"width": 1440, "height": 900} |  | RECORDED_END | 动作结束不等于业务成功 |
| 2 | row-action-menu-training-p-4cc51-nd-pagination-invalidate-it/trace.zip | 0-trace.trace | call@256 | click | .entity-more summary >> nth=0 |  | RECORDED_END | 动作结束不等于业务成功 |
| 2 | row-action-menu-training-p-4cc51-nd-pagination-invalidate-it/trace.zip | 0-trace.trace | call@272 | keyboardPress | Escape | Escape | RECORDED_END | 动作结束不等于业务成功 |
| 2 | row-action-menu-training-p-4cc51-nd-pagination-invalidate-it/trace.zip | 0-trace.trace | call@274 | setViewportSize | {"width": 1366, "height": 768} |  | RECORDED_END | 动作结束不等于业务成功 |
| 2 | row-action-menu-training-p-4cc51-nd-pagination-invalidate-it/trace.zip | 0-trace.trace | call@286 | click | .entity-more summary >> nth=0 |  | RECORDED_END | 动作结束不等于业务成功 |
| 2 | row-action-menu-training-p-4cc51-nd-pagination-invalidate-it/trace.zip | 0-trace.trace | call@302 | keyboardPress | Escape | Escape | RECORDED_END | 动作结束不等于业务成功 |
| 2 | row-action-menu-training-p-4cc51-nd-pagination-invalidate-it/trace.zip | 0-trace.trace | call@304 | setViewportSize | {"width": 375, "height": 812} |  | RECORDED_END | 动作结束不等于业务成功 |
| 2 | row-action-menu-training-p-4cc51-nd-pagination-invalidate-it/trace.zip | 0-trace.trace | call@320 | click | .entity-more summary >> nth=0 |  | RECORDED_END | 动作结束不等于业务成功 |
| 2 | row-action-menu-training-p-4cc51-nd-pagination-invalidate-it/trace.zip | 0-trace.trace | call@336 | setViewportSize | {"width": 375, "height": 300} |  | RECORDED_END | 动作结束不等于业务成功 |
| 2 | row-action-menu-training-p-4cc51-nd-pagination-invalidate-it/trace.zip | 0-trace.trace | call@348 | setViewportSize | {"width": 375, "height": 812} |  | RECORDED_END | 动作结束不等于业务成功 |
| 2 | row-action-menu-training-p-4cc51-nd-pagination-invalidate-it/trace.zip | 0-trace.trace | call@354 | click | .entity-more summary >> nth=0 |  | RECORDED_END | 动作结束不等于业务成功 |
| 2 | row-action-menu-training-p-4cc51-nd-pagination-invalidate-it/trace.zip | 0-trace.trace | call@358 | click | internal:role=menuitem[name="停止"s] |  | RECORDED_END | 动作结束不等于业务成功 |
| 2 | row-action-menu-training-p-4cc51-nd-pagination-invalidate-it/trace.zip | 0-trace.trace | call@365 | dismiss |  |  | RECORDED_END | 动作结束不等于业务成功 |
| 2 | row-action-menu-training-p-4cc51-nd-pagination-invalidate-it/trace.zip | 0-trace.trace | call@367 | click | .entity-more summary >> nth=0 |  | RECORDED_END | 动作结束不等于业务成功 |
| 2 | row-action-menu-training-p-4cc51-nd-pagination-invalidate-it/trace.zip | 0-trace.trace | call@377 | click | .entity-more summary >> nth=0 |  | RECORDED_END | 动作结束不等于业务成功 |
| 2 | row-action-menu-training-p-4cc51-nd-pagination-invalidate-it/trace.zip | 0-trace.trace | call@379 | click | internal:role=button[name="下一页"s] |  | RECORDED_END | 动作结束不等于业务成功 |
| 3 | row-action-menu-row-menu-m-de310-t-keyboard-and-single-owner/trace.zip | 0-trace.trace | call@13 | goto | / |  | RECORDED_END | 动作结束不等于业务成功 |
| 3 | row-action-menu-row-menu-m-de310-t-keyboard-and-single-owner/trace.zip | 0-trace.trace | call@44 | setViewportSize | {"width": 1920, "height": 1080} |  | RECORDED_END | 动作结束不等于业务成功 |
| 3 | row-action-menu-row-menu-m-de310-t-keyboard-and-single-owner/trace.zip | 0-trace.trace | call@60 | keyboardPress | Escape | Escape | RECORDED_END | 动作结束不等于业务成功 |
| 3 | row-action-menu-row-menu-m-de310-t-keyboard-and-single-owner/trace.zip | 0-trace.trace | call@62 | setViewportSize | {"width": 1440, "height": 900} |  | RECORDED_END | 动作结束不等于业务成功 |
| 3 | row-action-menu-row-menu-m-de310-t-keyboard-and-single-owner/trace.zip | 0-trace.trace | call@78 | keyboardPress | Escape | Escape | RECORDED_END | 动作结束不等于业务成功 |
| 3 | row-action-menu-row-menu-m-de310-t-keyboard-and-single-owner/trace.zip | 0-trace.trace | call@80 | setViewportSize | {"width": 1366, "height": 768} |  | RECORDED_END | 动作结束不等于业务成功 |
| 3 | row-action-menu-row-menu-m-de310-t-keyboard-and-single-owner/trace.zip | 0-trace.trace | call@96 | keyboardPress | Escape | Escape | RECORDED_END | 动作结束不等于业务成功 |
| 3 | row-action-menu-row-menu-m-de310-t-keyboard-and-single-owner/trace.zip | 0-trace.trace | call@98 | setViewportSize | {"width": 375, "height": 812} |  | RECORDED_END | 动作结束不等于业务成功 |
| 3 | row-action-menu-row-menu-m-de310-t-keyboard-and-single-owner/trace.zip | 0-trace.trace | call@114 | keyboardPress | Escape | Escape | RECORDED_END | 动作结束不等于业务成功 |
| 3 | row-action-menu-row-menu-m-de310-t-keyboard-and-single-owner/trace.zip | 0-trace.trace | call@120 | focus | .entity-more summary >> nth=0 |  | RECORDED_END | 动作结束不等于业务成功 |
| 3 | row-action-menu-row-menu-m-de310-t-keyboard-and-single-owner/trace.zip | 0-trace.trace | call@122 | keyboardPress | Enter | Enter | RECORDED_END | 动作结束不等于业务成功 |
| 3 | row-action-menu-row-menu-m-de310-t-keyboard-and-single-owner/trace.zip | 0-trace.trace | call@128 | keyboardPress | Escape | Escape | RECORDED_END | 动作结束不等于业务成功 |
| 3 | row-action-menu-row-menu-m-de310-t-keyboard-and-single-owner/trace.zip | 0-trace.trace | call@134 | click | .entity-more summary >> nth=0 |  | RECORDED_END | 动作结束不等于业务成功 |
| 3 | row-action-menu-row-menu-m-de310-t-keyboard-and-single-owner/trace.zip | 0-trace.trace | call@136 | click | .entity-more summary >> nth=1 |  | RECORDED_END | 动作结束不等于业务成功 |
| 3 | row-action-menu-row-menu-m-de310-t-keyboard-and-single-owner/trace.zip | 0-trace.trace | call@142 | click | #title |  | RECORDED_END | 动作结束不等于业务成功 |
| 4 | training-duplicate-conflic-15d4c-iled-history-stays-distinct/trace.zip | 1-trace.trace | call@52 | setViewportSize | {"width": 1366, "height": 768} |  | RECORDED_END | 动作结束不等于业务成功 |
| 4 | training-duplicate-conflic-15d4c-iled-history-stays-distinct/trace.zip | 1-trace.trace | call@54 | goto | / |  | RECORDED_END | 动作结束不等于业务成功 |
| 4 | training-duplicate-conflic-15d4c-iled-history-stays-distinct/trace.zip | 1-trace.trace | call@68 | click | [data-algorithm-card] >> internal:has-text="真实冲突回归"i >> internal:role=button[name="训练"s] |  | RECORDED_END | 动作结束不等于业务成功 |
| 4 | training-duplicate-conflic-15d4c-iled-history-stays-distinct/trace.zip | 1-trace.trace | call@76 | click | internal:role=dialog[name="创建训练任务"s] >> button[data-training-step="3"] |  | RECORDED_END | 动作结束不等于业务成功 |
| 4 | training-duplicate-conflic-15d4c-iled-history-stays-distinct/trace.zip | 1-trace.trace | call@78 | click | internal:role=button[name="开始训练"s] |  | RECORDED_END | 动作结束不等于业务成功 |
| 4 | training-duplicate-conflic-15d4c-iled-history-stays-distinct/trace.zip | 1-trace.trace | call@84 | click | internal:role=dialog[name="训练暂不可开始"s] >> internal:role=button[name="返回训练配置"s] |  | RECORDED_END | 动作结束不等于业务成功 |
| 4 | training-duplicate-conflic-15d4c-iled-history-stays-distinct/trace.zip | 1-trace.trace | call@92 | click | [data-conflict-exclude="duplicate-copy"] |  | RECORDED_END | 动作结束不等于业务成功 |
| 4 | training-duplicate-conflic-15d4c-iled-history-stays-distinct/trace.zip | 1-trace.trace | call@97 | accept |  |  | RECORDED_END | 动作结束不等于业务成功 |
| 5 | training-duplicate-conflic-fa170-d-rechecks-before-admission/trace.zip | 1-trace.trace | call@5514 | setViewportSize | {"width": 1366, "height": 768} |  | RECORDED_END | 动作结束不等于业务成功 |
| 5 | training-duplicate-conflic-fa170-d-rechecks-before-admission/trace.zip | 1-trace.trace | call@5516 | goto | / |  | RECORDED_END | 动作结束不等于业务成功 |
| 5 | training-duplicate-conflic-fa170-d-rechecks-before-admission/trace.zip | 1-trace.trace | call@5530 | click | [data-algorithm-card] >> internal:has-text="真实冲突回归"i >> internal:role=button[name="训练"s] |  | RECORDED_END | 动作结束不等于业务成功 |
| 5 | training-duplicate-conflic-fa170-d-rechecks-before-admission/trace.zip | 1-trace.trace | call@5538 | click | internal:role=dialog[name="创建训练任务"s] >> button[data-training-step="3"] |  | RECORDED_END | 动作结束不等于业务成功 |
| 5 | training-duplicate-conflic-fa170-d-rechecks-before-admission/trace.zip | 1-trace.trace | call@5540 | click | internal:role=button[name="开始训练"s] |  | RECORDED_END | 动作结束不等于业务成功 |
| 5 | training-duplicate-conflic-fa170-d-rechecks-before-admission/trace.zip | 1-trace.trace | call@5546 | click | internal:role=dialog[name="训练暂不可开始"s] >> internal:role=button[name="返回训练配置"s] |  | RECORDED_END | 动作结束不等于业务成功 |
| 5 | training-duplicate-conflic-fa170-d-rechecks-before-admission/trace.zip | 1-trace.trace | call@5553 | click | [data-duplicate-compare] >> nth=0 |  | RECORDED_END | 动作结束不等于业务成功 |
| 5 | training-duplicate-conflic-fa170-d-rechecks-before-admission/trace.zip | 1-trace.trace | call@5579 | setViewportSize | {"width": 375, "height": 812} |  | RECORDED_END | 动作结束不等于业务成功 |
| 5 | training-duplicate-conflic-fa170-d-rechecks-before-admission/trace.zip | 1-trace.trace | call@5583 | setViewportSize | {"width": 1366, "height": 768} |  | RECORDED_END | 动作结束不等于业务成功 |
| 5 | training-duplicate-conflic-fa170-d-rechecks-before-admission/trace.zip | 1-trace.trace | call@5585 | click | .training-duplicate-comparison >> [data-conflict-review="duplicate-copy"] |  | RECORDED_END | 动作结束不等于业务成功 |
| 5 | training-duplicate-conflic-fa170-d-rechecks-before-admission/trace.zip | 1-trace.trace | call@5593 | selectOption | internal:role=dialog[name="图片标注工作台"s] >> #annBoxes select |  | RECORDED_END | 动作结束不等于业务成功 |
| 5 | training-duplicate-conflic-fa170-d-rechecks-before-admission/trace.zip | 1-trace.trace | call@5595 | click | internal:role=dialog[name="图片标注工作台"s] >> internal:role=button[name="保存并继续"s] |  | RECORDED_END | 动作结束不等于业务成功 |
| 5 | training-duplicate-conflic-fa170-d-rechecks-before-admission/trace.zip | 1-trace.trace | call@5604 | click | internal:role=dialog[name="图片标注工作台"s] >> internal:role=button[name="关闭"s] |  | RECORDED_END | 动作结束不等于业务成功 |
| 5 | training-duplicate-conflic-fa170-d-rechecks-before-admission/trace.zip | 1-trace.trace | call@5612 | click | internal:role=button[name="返回训练配置 · 保留草稿"s] |  | RECORDED_END | 动作结束不等于业务成功 |
| 5 | training-duplicate-conflic-fa170-d-rechecks-before-admission/trace.zip | 1-trace.trace | call@5617 | click | internal:role=dialog[name="创建训练任务"s] >> button[data-training-step="3"] |  | RECORDED_END | 动作结束不等于业务成功 |
| 5 | training-duplicate-conflic-fa170-d-rechecks-before-admission/trace.zip | 1-trace.trace | call@5619 | click | internal:role=button[name="开始训练"s] |  | RECORDED_END | 动作结束不等于业务成功 |
| 5 | training-duplicate-conflic-fa170-d-rechecks-before-admission/trace.zip | 1-trace.trace | call@5623 | click | internal:role=dialog[name="确认本次训练样本"s] >> internal:role=button[name="确认并创建"s] |  | RECORDED_END | 动作结束不等于业务成功 |
| 6 | training-on-demand-admissi-bc441-ask-controlled-timing-only-/trace.zip | 1-trace.trace | call@2592 | goto | / |  | RECORDED_END | 动作结束不等于业务成功 |
| 6 | training-on-demand-admissi-bc441-ask-controlled-timing-only-/trace.zip | 1-trace.trace | call@2608 | click | [data-algorithm-card] >> internal:has-text="按需准入隔离算法"i >> internal:role=button[name="训练"s] |  | RECORDED_END | 动作结束不等于业务成功 |
| 6 | training-on-demand-admissi-bc441-ask-controlled-timing-only-/trace.zip | 1-trace.trace | call@2622 | check | internal:role=dialog[name=/创建训练任务/] >> [data-training-label-code="smoke"] |  | RECORDED_END | 动作结束不等于业务成功 |
| 6 | training-on-demand-admissi-bc441-ask-controlled-timing-only-/trace.zip | 1-trace.trace | call@2632 | click | internal:role=dialog[name=/创建训练任务/] >> button[data-training-step="3"] |  | RECORDED_END | 动作结束不等于业务成功 |
| 6 | training-on-demand-admissi-bc441-ask-controlled-timing-only-/trace.zip | 1-trace.trace | call@2634 | click | internal:role=dialog[name=/创建训练任务/] >> .train428-footer .btn.primary |  | RECORDED_END | 动作结束不等于业务成功 |

## 8. 最终审计状态

当前不予 UI/UX 验收，且全量审计尚未闭合。已证实的问题可以用于整改准备，但不能将所有 S/U 项直接定性为缺失。未执行同环境的完整双端运行、未获取全量有效 CSS、全控件逐状态、像素差异及动效时间轴；不声称 100% 完成，也不给出无分母完成率。仅在相应证据逐项可复核后才能关闭审计。

---

# R9 — 剩余业务模块、公共控件与最新业务合同补充审计（2026-12-08）

## 1. 基线与证据边界

PR #18 Open Draft；本轮读取的 SHA 为 `6ddd06d98b159d42819d59663ff7761da0bc332d`。从 R8 `4549390680c77116ae0575517da7574b8902c601` 到本轮共5次提交：1b4bb035（Sophon SDK 环境隔离）、47801867（创建回执恢复）、a711e6bd（TrainReq 类别映射）、90ad86f7（未创建身份正式退役）、6ddd06d9（旧版恢复 UI 接入正式 release）。compare 的文件列表无 frontend/src 修改。历史 R1-R8 记录作为原始证据保留，不自动宣称全部在新 SHA 重新实测。当前代码链接统一使用固定 SHA：https://github.com/jorsamj/aixunlianpingtai/blob/6ddd06d98b159d42819d59663ff7761da0bc332d/ 。以下表中路径、行号均相对于此固定提交。

证据等级：D=直接源码差异；P=已见承接，不代表运行验收；R=源码风险，尚未运行复现；U=缺少足够证据；C=真实 CI 日志。不是全部 D 都是应恢复的旧行为：最新安全合同优先。禁止把浏览器测试通过解释成像素一致，禁止把旧历史实现当正式有效入口。此次未执行双端运行，没有修改仓库、生产配置或部署。

## 2. 视频切帧及暂存帧（V01–V12）

| ID | 对象 | Legacy 证据 | Vue 证据 | 判定及验收 |
|---|---|---|---|---|
| V01 | 任务列表 | static/app.js:3007 八列 task424-table | frontend/src/app/VideoTasks.vue:352-361 八列表格 | P/D 列语义大体承接；对照列宽、行高、状态标签、进度、时间、操作顺序及真实渲染 |
| V02 | 新建弹窗 | app.js:3008 modal | VideoTasks.vue:371-390 620px dialog | D 两者都是弹窗，不应误报成页面；旧版实际宽高、遮罩、布局、焦点、按钮逐状态比较 |
| V03 | 切帧方式 | app.js:3008-3009 interval/fixed/fps | VideoTasks.vue:377-381 | P 三模式、各参数和最大数量均有；对照默认值、步长、单位、联动及边界 |
| V04 | 估算 | app.js:3010 metadata + estimate424 | VideoTasks.vue:375,387 | P/D 均有估算；新版提示文字、异常格式读取及重选文件需对照 |
| V05 | 入库方式及归属 | app.js:3008 同一个双列表单 | VideoTasks.vue:383-385 分组 fieldset | D 表单顺序与容器变化；保留最新归属安全规则 |
| V06 | 详情 | app.js:3016 专用 detail422-grid | VideoTasks.vue:392-404 facts + 620/1000px dialog | D 展示结构不同，保留真实输出目录、状态、进度、预计帧数 |
| V07 | 暂存帧选择 | static/modules/video-tasks.js:108-117 本页/全部/排除/取消/翻页 | VideoStage.vue:135-152 | P 操作存在，核对跨页、刷新、冻结后不可改、数量及卡片状态 |
| V08 | 图片详情 | video-tasks.js:108-122 原帧工作台 | VideoStage.vue:147,164 详情、下载 | P/U 核对实际预览、关闭后焦点、图片加载异常；不将新增下载判缺陷 |
| V09 | 入库用途 | video-tasks.js:118-121 正负、标签、分类、核对 | VideoStage.vue:155-161 | P Test 不提供负样本；训练负样本语义不得退化 |
| V10 | 入库重试 | video-tasks.js:122 | VideoStage.vue:127-133 | P 已有原回执及未完成重试；不能重复入库 |
| V11 | 列表轮询 | app.js:3007 PollRegistry；tests/browser/video-task-performance.spec.mjs:156,217 保护节点稳定和近期快照 | VideoTasks.vue:130,165 定时器及卸载处理 | R 需要运行验证行节点、焦点、进度条、短时返回请求数；不能仅因不同轮询而认定失败 |
| V12 | 创建异常恢复 | 原任务创建与停止 app.js:3011-3012 | VideoTasks.vue:342-348,390；frontend/tests/native-video-tasks.spec.ts:7 | P 已有接受/未登记恢复测试；保留文件指纹、原身份、不能盲重发 |

## 3. 标签目录、统一、完整性治理（L01–L14）

| ID | 对象 | Legacy 证据 | Vue 证据 | 判定及验收 |
|---|---|---|---|---|
| L01 | 页面布局 | static/app.js:6371 同页列表和完整性区域 | frontend/src/app/Labels.vue:54-62 三个 Tab | D 原页面信息架构改变 |
| L02 | 表格列 | app.js:6387 英文、中文、颜色、快捷键、正样本图片、负样本范围、框数 | Labels.vue:58 标签合并、类别ID、别名、引用素材/框 | D 原 usage_images、scope_images 未分别展示，不可用 affected_images 代替 |
| L03 | 单行统一 | app.js:6387 openLabelUnify414(classId)，有引用才可用 | Labels.vue:58 仅编辑删除 | D 缺单行预选入口；新 Tab 统一仍存在 |
| L04 | 批量统一 | app.js:6371,6440 弹窗 | Labels.vue:54,61；LabelUnify.vue:102-105 页内 | D 恢复原触发及承载、左右栏、中间箭头、确认与返回 |
| L05 | 新增快捷键 | app.js:6473 新增编辑均有快捷键 | LabelEditor.vue:44 v-if=label | D 新建不能直接设置快捷键，需核对服务端新建合同是否支持 |
| L06 | 快捷键长度 | app.js:6473 maxlength=1 | LabelEditor.vue:44 el-input 未见 maxlength | D/R 控件约束不同，后端是否拒绝多字符另验 |
| L07 | 别名拆分 | app.js:6476 split(/[、,，;；\n]+/) | LabelEditor.vue:24 split(/\n/) | D 提交拆分语义改变；测试顿号、逗号、分号、换行混输、去重及原回执 |
| L08 | 颜色 | app.js:6473 type=color，默认色声明 #ef4444 | LabelEditor.vue:44 el-color-picker，新增提示自动配色 | D/R 原样式与默认策略需查正式要求，不能盲恢复固定色 |
| L09 | 标签预览 | app.js:6473 label414-preview 色块+编码+名称 | LabelEditor.vue:42-46 无同等预览 | D 恢复原结构，核对预览是否实时更新，不能假定旧版实时 |
| L10 | 来源标签搜索 | app.js:6440 按编码及名称即时搜索 | LabelUnify.vue:18,102 computed | P 已承接；选择保持及行内计数样式待比 |
| L11 | 影响范围统计 | app.js:6440 四指标 | LabelUnify.vue:49-53,104 四指标由服务端验证 | P 必须保留新精确影响统计，不能用旧简单累加替代 |
| L12 | 合并状态 | app.js:6440,7514 部分失败不退役、Full Audit复核 | LabelUnify.vue:106 后台状态；LabelAudit.vue:203-256 | P/U 核对任务完成、失败、重新审计入口及来源标签退役证据 |
| L13 | 智能质量复核 | app.js:6371 openSmartMaterialAudit | LabelAudit.vue:205 legacyLabels | D 原生链路未闭合；不代表后端无能力 |
| L14 | 异常素材治理 | app.js:6371 完整性区域 | LabelAudit.vue:257 legacyIntegrity；260,269 修复及样例弹窗 | D/P 旧版依赖仍存在，保留正式 GT、历史类别ID、删除及并发保护 |

## 4. AI 模型配置和 Prompt（A01–A10）

| ID | 对象 | Legacy | Vue | 判定及验收 |
|---|---|---|---|---|
| A01 | 模型表格 | static/app.js:3346-3356 专用名称、默认蓝色标签、类型、验证状态、地址、操作 | AiConfiguration.vue:281-315 | P/D 核对颜色、字重、徽标、间距、列宽和按钮状态 |
| A02 | 坐标验证状态 | app.js:3351 区分已确认、待人工确认、未核验 | AiConfiguration.vue:294-297 已确认/未确认两种文案 | D 三态展示被合并；后端事实不应混淆 |
| A03 | 测试按钮 | app.js:3356 停用时 disabled，直接测试 | AiConfiguration.vue:308 打开测试与诊断，内层 AiModelDiagnostics.vue:109 禁用停用模型测试 | D 额外操作与禁用层级不同，诊断能力保留 |
| A04 | 配置、启停、删除 | app.js:3356-3363 | AiConfiguration.vue:309-311 | P 验证原行状态、确认、请求待核验，不能为视觉放宽权限 |
| A05 | 模型新增编辑 | app.js:1154 专用 modal | AiConfiguration.vue:320-373 800px dialog | D/P 配置名、提供商、地址、凭据、默认标注、查询描述均存在，逐项核对字段排列及显隐 |
| A06 | 模型诊断 | app.js:1189-1201,1757 测试弹窗 | AiModelDiagnostics.vue:109-168 连接解析、容量、真实样本、脱敏响应、人工确认 | P 保留新证据；实际测试须隔离，禁止对真实供应商发请求 |
| A07 | Prompt 模板表格 | app.js:3343 名称、框架、标签、保存格式、操作 | AiPromptSettings.vue:106-115 增加关联模型显示 | D/P 布局对照，新增正确信息不能擅删 |
| A08 | Prompt 表单 | app.js:1763-1766 双列，textarea rows=9 | AiPromptSettings.vue:119-156 700px dialog，rows=7 | D 字段基本承接；文本区域尺寸、排序、按钮、弹窗关闭需复刻 |
| A09 | 默认模板 | app.js:1765 fire,0.5,internal 与默认 JSON | AiPromptSettings.vue:18-22 同等默认内容 | P 保留实际默认值，不因审计杜撰不同；预览按钮为现有新增能力 |
| A10 | 兼容入口 | 原模型配置为完整正式页面 | AiConfiguration.vue:262 legacy | D 需追查剩余正式业务是否必须跳回旧版，不能仅凭链接存在断言所有能力缺失 |

## 5. 转换环境、厂商及芯片字典（E01–E10）

| ID | 对象 | Legacy | Vue | 判定及验收 |
|---|---|---|---|---|
| E01 | 部署资源入口 | static/app.js:2145-2149 顶部厂商字典、检测工具、新增 | ConversionEnvironment.vue:150-153，内部 Tab | D 页面导航和按钮位置不同，核对点击次数及返回 |
| E02 | 资源卡片 | app.js:2147 deploy-resource-grid | ConversionEnvironment.vue:176-205 environment-grid | P/D 仍采用卡片，不是普通表格；对照各状态布局及阴影 |
| E03 | 工具检测 | app.js:2150-2151 | ConversionEnvironment.vue:151,203-204 | P 已承接本机、单资源、读取结果；保留新增证据分层 |
| E04 | 新增编辑 | app.js:2155-2158 modal | ConversionResourceEditor.vue:27-60 dialog | P/D 位置类型、工具目录、解释器、Paddle/ATC/CANN等条件字段，实际逐类核对 |
| E05 | 资源过滤 | app.js:2147 资源卡片 | ConversionEnvironment.vue:167-174 工具链、状态筛选 | P 新增筛选非缺陷，保持最新证据 |
| E06 | 远程说明 | app.js:2147 details | ConversionEnvironment.vue:208-210 details | P Agent 与中央执行边界保持 |
| E07 | 字典检索 | static/modules/conversion-catalog-runtime.js:163 搜索、SDK、启停、排序 | frontend/src/views/CatalogPreview.vue:40-46 | P 条件覆盖及页码交互待验证 |
| E08 | 字典详情 | conversion-catalog-runtime.js:81 show modal | CatalogPreview.vue:61-70 540px drawer | D 弹窗变抽屉 |
| E09 | 字典编辑 | conversion-catalog-runtime.js:86-87 modal | frontend/src/components/CatalogEditor.vue:14-35 520px drawer | D 弹窗变抽屉；身份字段、启停、引用保护不能变 |
| E10 | 删除改停用及能力详情 | conversion-catalog-runtime.js:84,142 | CatalogEditor.vue:31-35；CatalogPreview.vue:56-70 | U 需检查不可删除时改停用及探测结果返回；未确认整个流程缺失 |

## 6. 训练策略（T01–T05）

本轮树检索发现 TrainingPresets.vue、training_preset_config.py 等，但未找到同名旧版独立训练策略页面；static/app.js:3747 是任务内训练设置扩展，不足以作为独立策略页的同等基准。因此不要求把新功能错误退回旧版单任务配置。

| ID | 对象 | 源码证据 | 状态/验收 |
|---|---|---|---|
| T01 | 快速/完整/复杂 | TrainingPresets.vue:78-95 | P 三种策略及首次/迭代分区，核对任务创建实际采用同 revision |
| T02 | 参数控件 | 同文件:87-103 | P Epoch、imgsz、workers、精度、AMP、早停、time、optimizer、lr、增强；0小时无限制保留 |
| T03 | 默认恢复 | 同文件:118-122 | P 本地恢复待保存生效；不能直接写生产配置 |
| T04 | 保存权限/并发 | 同文件:107-135；frontend/tests/training-presets-config.spec.ts:24,62,79 | P 管理员、只读、并发 revision 冲突有测试；不表示视觉验收 |
| T05 | 新功能视觉规范 | 无独立旧页面基准证据 | U 用旧版实际公共控件风格及用户确认设计；不能发明不存在的旧截图 |

## 7. 公共控件与新增合同（G01–G08）

| ID | 对象 | 证据 | 状态及验收 |
|---|---|---|---|
| G01 | 全局控件主题 | frontend/src/styles/workspace-tokens.css:15-17,34-36,64,90-91 | D 统一8px控件/面板、16px弹窗；按旧真实页面生效值恢复，不统一套用 |
| G02 | 键盘焦点 | workspace-controls.css:4-19 | P 已有 focus-visible/输入 focus shadow；保持可访问性并核对旧视觉 |
| G03 | 下拉及浮层 | workspace-controls.css:30-40,63-64 | D/P 通用圆角、阴影、hover 存在；旧版专用下拉、层级、边界及焦点逐一验收 |
| G04 | 控件图库 | ControlGallery.vue:15-22 | U 示例仅本地状态，不能作为真实业务截图或旧版基准 |
| G05 | 共享标题及状态 | PageHeader.vue:5；TaskStatusTag.vue:19 | D/R 标题含“返回完整管理”；状态未知时回落原始状态值，需核对用户可读文案和实际来源 |
| G06 | 母模型显式类别映射 | R8 已查旧版 static/app.js:5398-5436；本轮 a711e6bd 接入正式 TrainReq；TrainingCreate.vue 和 training-api.ts 无 base_label_mapping 同等字段 | D/R 不能仅复刻页面；必须验证 class_id 顺序、唯一映射、检测头保留、正式 TrainReq 到 Worker，默认首次正常不提示 |
| G07 | 训练创建身份退役 | static/modules/training-submit.js:868-885,918-935 正式 POST /api/v62/projects/{pid}/training-create-recovery/{taskId}/release；Vue training-api.ts:356-364 只读取 task reader，TrainingCreate.vue:334,404 unknown 只提供 recover | D/R 若任务正式未创建，Vue 已检查入口未提供 release 对等路径；可能持续未知态，需复现确认；绝不直接清 localStorage 解锁或重复创建 |
| G08 | 操作回执 | PendingOperation.vue:5 等 | P/U 已有通用待核验控件；对照所有页面失败、断网、重复点击和返回焦点；不删除新安全治理 |

本轮编号共59条（12+14+10+10+5+8），含承接项、确认差异及待验证，不是59个缺陷。

## 8. 最新 CI 独立阻断（真实日志）

查询结果 push 20 workflows：16 success、3 failure、1 skipped；PR 22：21 success、1 failure。不是全绿。远程训练 Runtime 成功（push 47962218814 / PR 47962227100）。

| Run | 失败 Job | 实际日志 | 判定 |
|---|---|---|---|
| 47962218834 Frontend Runtime Stabilization | 147127369371 browser-navigation (3) | 17 failed / 123 passed；training-on-demand-admission 2项；training-submit-lifecycle 15项 | C 创建回执恢复、异常渲染、HTTP响应中断、刷新恢复等；不能归因全站 Vue 外观 |
| 47962218987 Algorithm SQL Store | 147127218467 real-chrome-lineage | test_core_productization_views.py::test_task_query_registered_http_contract，1 failed / 66 passed | C HTTP 注册合同断言不一致；是否测试白名单过时需对照新路由，不能直接改断言绕过 |
| 47962219268 Remote Conversion Runtime push | 147127220491 control-plane | 20 failed / 505 passed；Sophon多项 SDK 依赖预检 ModuleNotFoundError: tqdm；dynamic_conversion_catalog probe 失败 | C 测试环境或夹具/实现边界需调查，不能删除真实 SDK 预检 |
| 47962226764 Remote Conversion Runtime PR | 147127243249 control-plane | 同类 20 failed / 505 passed | C push/PR 重复，不合计40个不同缺陷 |

真实日志中浏览器失败17项：training-on-demand-admission.spec.mjs:217,270；training-submit-lifecycle.spec.mjs:80 recover/pending-recover；129 initial-render/finally-render；165 unknown manual query；175 malformed response；182 timeout；270 FAILED/BLOCKED_BY_ENVIRONMENT/SUCCEEDED persisted task；280 reopened draft；292 refresh；304 HTTP 500 body interruption/409 body interruption/409 malformed JSON。没有逐条网络轨迹实测，不能推断所有场景的唯一根因。

CI 链接：https://github.com/jorsamj/aixunlianpingtai/actions/runs/47962218834 、https://github.com/jorsamj/aixunlianpingtai/actions/runs/47962218987 、https://github.com/jorsamj/aixunlianpingtai/actions/runs/47962219268 、https://github.com/jorsamj/aixunlianpingtai/actions/runs/47962226764 。

## 9. 全量审计收口条件与缺口（验收要求，未实际执行）

本轮补齐 R8 明确列出的六组剩余业务模块的定向源码审计，但不是每个正式入口及条件分支都已逐操作核验。R1-R9 旧证据不能自动映射为最新运行验收。尚需单独核对 AI 创建/清洗、智能素材分析、ZIP 全流程、算法生命周期及回退、项目/权限/登录、错误路由、低权限及隐藏高级入口、全量公共事件归属；已做结构检查不等于事件级闭合。不能给无分母完成率。

执行基准：同一固定 SHA 中正式 Legacy 入口与独立 Vue SPA、相同数据快照和角色、同浏览器及字体环境、相同 viewport/deviceScaleFactor/主题/滚动/hover；新业务功能以最新正确合同和用户确认的旧版视觉资产作为基准。隔离存储、数据库、外部接口和 Worker；不得真实发布、连接正式 OSS、新畅联或执行长 GPU 训练。场景目录需覆盖空/加载/正常/失败/未知/禁用/权限/恢复/并发；每个按钮独立定位器、事件 owner、请求与回执、弹窗深度、焦点及状态恢复。新旧原图、差异图、实际 computed styles、边界矩形、动画关键帧、视频/trace 分别留证。像素验收建议默认阈值0、差异像素0，同环境下逐项分析，不允许未经授权的大范围 mask 或 update-snapshots。动画单独在开启状态检查时长、延迟、缓动和起止，静态截图不能证明动效。参考 https://playwright.dev/docs/test-snapshots 、https://playwright.dev/docs/api/class-pageassertions 、https://playwright.dev/docs/aria-snapshots 。

后续统一台账字段：唯一 ID；业务模块/入口；旧版正式 owner、行号、定位器；Vue owner、行号、定位器；前置数据及权限；原控件外观/布局/层级/状态；触发方式；预期请求及业务语义；返回、刷新及关闭；新旧截图及差异；动画证据；安全例外；结论（D/P/R/U/C）及是否真正通过；整改提交 SHA；真实 CI run。严禁未记录的状态默认通过。

本轮所有结论均来自上述源码/真实 CI 或明确标记为待验；未新增同环境双端运行。R9 最终判断：Vue UI/UX 不予验收；当前提交另有 CI 阻断，未完成全量逐控件、CSS computed value、静态像素和动态对照。不修改仓库，不部署，不生成开发提示词。

# R17 — 三类前端功能同权、视觉统一及测试证据专项（2026-12-10）

## R17.0 基线、需求与证据口径

- 用户新增明确要求：每个前端都能用、都好看。沿用旧版成熟业务布局及毛玻璃要求，允许有理由的局部美化，不允许删减功能或用旧版跳转冒充 Vue 原生完成。此次仅审计和设计，未编辑远端代码、未部署。
- GitHub PR #18，Open Draft，精确 HEAD `beb727f4a404fcd44978af5b064f89c2e83f9fdc`，与 R16 一致。本轮重新查询 PR；CI 23 SUCCESS 是 R16 同 SHA 的已核验证据，本轮未重新完整查询全部运行。前文 R16 的有效缺陷和四项延期能力继续生效；不要把旧缺陷重复计数。
- GitHub 递归树未截断。此次重新读取三类入口、公共样式、16份关键浏览器测试、16个重点 Vue 组件的控件/局部样式摘要，以及母模型评测、训练环境、迁移计划、负样本相关代码。以下使用 C（源码可确认）、R（有依据的待复现风险）、V（视觉设计建议）、T（验收缺口）区分；不宣称全站浏览器实测。
- R16 累计文件原文保留；R17 结论优先于历史结论。链接基准 `https://github.com/jorsamj/aixunlianpingtai/blob/beb727f4a404fcd44978af5b064f89c2e83f9fdc/`。报告中的源码行号均针对该 SHA。

## R17.1 三类入口的功能边界与统一设计

| ID | 源码证据 | 结论 | 类别及优先级 | 验收要求 |
|---|---|---|---|---|
| F01 | `frontend/src/app/main.ts:35–75` | 39条静态路由声明（含根、legacy、not-found）；无母模型评测独立路由 | C/P1 | 从独立 Vue 母模型管理可直接进入正式评测工作台；不能仅从旧版进入 |
| F02 | `frontend/src/main.ts:41–71` | 18个嵌入挂载入口；与 SPA 的全量 Element Plus 注册方式不同 | C/T | 每个宿主实际装载、卸载、组件可见性、组件解析及样式核对；不得默认所有 SPA 组件可直接搬入宿主 |
| F03 | `frontend/src/app/navigation.ts:6–12`、`App.vue:34–49,72–80` | 16个正式菜单项均有目标分派；AI算法底座另走旧版独立演示 | C | 不把演示系统当作正式产品完成；菜单逐项验证点击、刷新、返回、当前项高亮 |
| F04 | `App.vue:99–100` | legacy route 为说明/跳转页，而非原生业务实现 | C | 合法兼容入口可保留，但原生完成台账应独立记录 LEGACY_BRIDGE；不视为原生通过 |
| F05 | `App.vue:26–31,100` | 切项目时路由重新构造；训练创建按 fullPath 重挂载 | C/R | 确认旧草稿未意外遗失、待核验操作不跨项目；人工标注/审核未保存时显式处理 |
| F06 | `app/main.ts:24–33,77–82` | 会话和项目列表复用 ready Promise，初始路由检查存在 | C/R | 项目权限撤销、会话过期、新账号登录与旧本地草稿隔离；不把初次加载通过当动态授权验收 |
| F07 | `static/modules/vue-app-handoff.js:78–125,138–171` | 已存在项目/任务/算法身份检查和回到新版链接 | C | 保留已验证的 handoff 合同；双端互跳不能丢素材/版本/任务身份或执行另一对象操作 |
| F08 | `MotherModelScan.vue:29–39,119–123,153–155` | 扫描/登记任务编号以固定 sessionStorage 键恢复 | R/P1 | 核验账号切换与全局资产权限。全局母模型操作不应强制绑定无关项目，但必须绑定实际授权主体；不凭固定键认定已越权 |
| F09 | `App.vue:66` | 沉浸页登出已有自定义阻止事件 | C | 项目切换、返回、浏览器刷新也按实际编辑 Owner 验证，不能仅验收登出 |
| F10 | `frontend/src/main.ts:3–22,67–70` | 嵌入入口局部注册组件；SPA 全量注册 | C/T | 新共用组件的依赖和样式在两个构建产物都验证，特别是 dialog、input-number、form、tabs 等；未逐一追踪局部 import，不宣称组件一定缺失 |

### 入口清册（本轮直接复核）

SPA 正式业务路由：algorithms、public-negative-pool、algorithm-negative-pool、materials、video-tasks、overview、quality-centre、scenario-validation、conversion-environment、ai-configuration、storage-management、changlian-data、formal-annotation、labels、material-upload、material-zip-import、upload-tasks、training-tasks、training-report、version-report、training-create、ai-tasks、ai-create、native-cleaning、ai-review-native、version-conversions、version-delivery-native、conversion-create-native、conversion-detail-native、service-nodes-native、training-environments-native、training-presets、external-publish-native、platform-integration、external-migration、migration-center。另有 root、legacy、not-found。

嵌入挂载：CatalogPreview、ServiceNodes、ModelAssets、ConversionHistory、TrainingTasks、TrainingReport、MaterialLibrary、NegativePool、TrainingMaterialPicker、AiAnnotationTasks、AiReviewWorkbench、TrainingCreate、ConversionCreate、ModelDelivery、MaterialImportGovernance、AiAnnotationCreate、ConfigurationCenter、ProductWorkbench。上述名称为 mount 函数业务名，不是独立路由数量。

## R17.2 视觉与交互专项 — 实际源码声明，不是屏幕测量

| ID | 证据 | 发现 | 分类 | 建议 |
|---|---|---|---|---|
| V01 | `static/styles.css:106` / `app/style.css:42–50,140` | 旧顶栏声明72px、94%白、12px blur；SPA 顶栏声明纯 surface、min-height64px | C/V | 顶栏恢复有层次的浅色毛玻璃；高度按旧版稳定布局适度优化，实际生效值需浏览器确认 |
| V02 | `static/styles.css:117,120` / `app/style.css:142–152` | 旧侧栏折叠76px声明，SPA 58px；旧900px下滑出侧栏，SPA 600px下横向导航 | C/V | 优先1280/1440/1920桌面，折叠图标点击区保持，窄窗口不丢入口；不是强行把所有尺寸改相同 |
| V03 | `workspace-tokens.css:2–42` | 已有颜色/圆角/字体/动效 Token | C | 复用而不是新增第三套全局 Token；专业工作台允许专用变量 |
| V04 | `workspace-controls.css:77–139` | 已有 overlay 4px blur、footer frost、dialog/drawer 样式 | C | 不重复声明毛玻璃完全不存在；补齐顶栏、筛选栏、专用弹层的一致性 |
| V05 | `mother-model-evaluation.css:1–3` | 评测弹层单独使用10px blur、18px圆角、z-index1300 | C/V | 接入弹层层级 Owner，保留专用大工作台，不统一成普通小弹窗 |
| V06 | 同 CSS :8–13,30,46 | 浅灰 #94a3b8、#8290a4 与11–13px字号 | C/P1 | 浅底文字对比度修正；暗色图像区保留适合深背景的颜色 |
| V07 | `ModelTransferPlan.vue:210–293` | 3处原生 select、1处搜索 input、11种六位 hex 局部颜色 | C/V | 统一可搜索选择器、来源详情和映射状态；避免80类长列表 |
| V08 | `TrainingEnvironments.vue:163` | 安全校验用 window.confirm | C/P1 | 改为统一业务确认弹窗；保留安全校验解释和一次提交保护，不改变校验资格 |
| V09 | 同 :194–204,258–273 | 上传为原生文件 input；成功提示未完整区分公共资格 | C/P1 | 文件选择、已选文件、摘要、进度、重复复用、公共资格分区；底层仍可使用原生 file input |
| V10 | `TrainingCreate.vue:428,469–471,483` | 已有 sticky 摘要及8px blur底栏，窄屏变单列 | C | 保留正确能力；核对底栏不遮挡最后输入、错误提示和焦点 |
| V11 | `TrainingMaterials.vue:414–459` | 表格缩略图80×60；已选弹窗仅明确当前页详情 | C/V | 继续支持精确跨页引用；提供图库/大图查看及分页已选清单，不用本页数组代替全部范围 |
| V12 | `Algorithms.vue:517,536` | 新建/编辑560px抽屉、版本详情720px抽屉 | C/V | 根据旧版任务决定弹窗/抽屉类型，优先使版本操作完整可见；不要统一替换所有专业窗口 |
| V13 | `TrainingTasks.vue:561` | 任务详情680px抽屉 | C/V | 进度、日志、阶段、错误、真实任务回执同屏；禁止操作被滚动遮蔽 |
| V14 | `AiReview.vue:318,375` 与其 scoped CSS | 正式GT确认、审核入库两个弹窗及窄屏固定 inspector | C/R | 真实运行测试审核框、缩略图、侧栏、提交状态、焦点与层级；不能通过简化工作台来消除溢出 |
| V15 | `ConversionDetail.vue:379,391,450,457` | 数值验证有4处原生 input 声明（其中包含文件输入），停止/数值验证弹窗 | C/V | 统一文件反馈与正式验证回执，保持精度、颜色、硬件验证等证据可展开 |
| V16 | `VideoTasks.vue:345,371,392` | 文件 input、创建620px、详情按入库模式620或1000px | C | 保留按业务复杂度不同尺寸；切帧图库应使用同一图片预览规范 |
| V17 | `TrainingPresets.vue:39–43,95–98` | time step=0.5 precision=0；weight_decay step=.0005 precision=3，R11已记录且仍在 | C/P1 | 小数精度按字段设置，测试键入、步进、保存与重载，不能仅格式化显示 |
| V18 | `mother-model-evaluation.css:37–49,58` | 画布和图片独立受 max-width/max-height 约束；窄屏切为一列 | R/P1 | 实际图像显示矩形、canvas CSS 尺寸、原始像素及边框坐标逐一核验，含全屏与旋转图片；不凭 CSS 断言偏框已发生 |
| V19 | `mother-model-evaluation.css:25–26` / JS:147–152 | 选择器样式只匹配无 type 的 input，新增 number input 不匹配该规则 | C/V | 核查通用 CSS 最终覆盖；number 控件明确统一样式、单位、范围及输入错误 |
| V20 | `workspace-tokens.css:94–96` / `workspace-controls.css:146–151` | 已支持 reduced-motion token 和部分组件 | C/T | 真实运行时动画、滚动、hover、下拉、弹窗及 skeleton 分别验证；不要抹去有意义的进度反馈 |

### 颜色计算（本轮本地执行 sRGB 相对亮度公式）

| 前景 | 背景 | 对比度 | 结论（声明色、普通文本4.5:1参考） |
|---|---|---:|---|
| #94a3b8 | #ffffff | 2.564 | 不满足 |
| #94a3b8 | #fbfcfe | 2.498 | 不满足 |
| #8290a4 | #f8fafc | 3.100 | 不满足 |
| #64748b | #f8fafc | 4.548 | 满足 |
| #596579 | #ffffff | 5.895 | 满足 |
| #94a3b8 | #0f172a | 6.963 | 满足，说明不能全局机械替换 |

以上只是声明色对比度，不是浏览器实际 computed style；半透明、渐变、遮罩、父元素 opacity 均须另验。建议普通业务文字14px、密集列表12–13px、辅助说明12px、特殊标识可11px但仍需可读。顶栏、弹层、底部工具条可用浅色毛玻璃，主要表格、GT画布、输入区域使用实色高对比度表面。禁止到处模糊、到处大阴影、到处卡片化。

## R17.3 母模型评测自建弹层 — 新增前端生命周期核验

| ID | 源码位置 | 发现 | 结论 |
|---|---|---|---|
| M01 | `static/modules/mother-model-evaluation.js:823–846` | 独立 appendChild(body)；注册 click/change/pointer 事件，无模块内 keydown/focus 管理 | C；Escape/焦点实际行为待测试 P1 |
| M02 | `static/app.js:1983–1990,2810–2811` | 旧版已有正式 ModalContentRuntime activeLayer、Escape 和焦点恢复 | C；母模型 overlay 不应绕开同一层级 Owner，需核对外部接线，不能断言全局一定无处理 |
| M03 | `mother-model-evaluation.js:848–857` | close 清除 root、timer、requestId，未见本模块恢复原触发控件焦点 | C/R P1 |
| M04 | `mother-model-evaluation.js:258–270,988` | GT保存禁用、绘制与确认无目标仍可操作 | C；R16 已记录，保持未修复 |
| M05 | `mother-model-evaluation.js:92–122` | 历史状态未翻译 cancelling/partial_success；历史列表未分页 | C；R16 已记录 |
| M06 | `mother-model-evaluation.js:173–214,325–341` | 有查看阈值逻辑；显示零框与真实无预测应区分 | C/R；保留 R16 缺陷，不将低于阈值等同无目标 |
| M07 | `mother-model-evaluation.js:663,690,904` | 历史报告按钮存在于后续 report 区块；初始入口是否可达需验证 | R/P1；不得以字符串存在证明可操作 |
| M08 | `mother-model-evaluation.js:945–966` | 跨模型切换尝试保留当前图片身份，未匹配时提示 | C；继续验证页2/3、缺失结果、连续切换；已存在保护不可删除 |
| M09 | `mother-model-evaluation.js:993–994` 与 CSS :58 | 自建全屏 class 切换 | C/R；核对全屏退出、焦点、ESC、滚动与画布尺寸 |
| M10 | `mother-model-evaluation.js:726–802,848–895` | 创建操作仅模块内缓存，关闭/跨项目/刷新异常恢复仍有边界 | R；延续R16，不重复计数 |

## R17.4 双端测试证据反查

GitHub 树发现 `frontend/tests/` 下50个 .spec.ts、`tests/browser/` 下114个 .spec.mjs。数量不是覆盖率；测试文件存在也不证明其全部在每次 workflow 中运行。以下16份本轮实际抽查，计数是源码正则声明/调用数量，非用例执行数。`route.fulfill` 表示存在模拟或文件路由，不能据此认定所有请求皆模拟。

| 文件 | .route 声明 | .fulfill 声明 | .screenshot 调用 | toHaveScreenshot | 核验意见 |
|---|---:|---:|---:|---:|---|
| frontend/tests/app-shell.spec.ts | 10 | 43 | 1 | 0 | shell/API夹具 |
| frontend/tests/native-training.spec.ts | 14 | 133 | 9 | 0 | 训练配置/选择夹具 |
| frontend/tests/native-training-environments.spec.ts | 2 | 10 | 1 | 0 | 母模型资产/节点安装夹具 |
| frontend/tests/public-negative-pool.spec.ts | 8 | 30 | 0 | 0 | 负样本分页/请求竞态夹具 |
| frontend/tests/native-material-selection.spec.ts | 2 | 14 | 0 | 0 | 素材选择夹具 |
| frontend/tests/model-evaluation-real-backend.spec.ts | 0 | 0 | 4 | 0 | 浏览器驱动真实后端冻结/Worker/报告场景，非母模型独立评测；具体推理夹具不等同生产GPU |
| frontend/tests/model-evaluation-workspace.spec.ts | 2 | 24 | 2 | 0 | 算法评测工作台模拟 |
| frontend/tests/native-ai-create.spec.ts | 2 | 14 | 0 | 0 | AI选择/冻结模拟 |
| frontend/tests/native-conversion-history.spec.ts | 9 | 51 | 2 | 0 | 转换身份及恢复模拟 |
| frontend/tests/training-presets-config.spec.ts | 4 | 15 | 1 | 0 | 配置、权限模拟，1440截图 |
| tests/browser/mother-model-evaluation.spec.mjs | 2 | 12 | 0 | 0 | 独立母模型评测接口被拦截模拟，包括已关闭接口分支 |
| tests/browser/vue-transfer-plan.spec.mjs | 3 | 3 | 0 | 0 | Vue 迁移计划端点模拟 |
| tests/browser/training-transfer-plan.spec.mjs | 6 | 5 | 0 | 0 | 旧版迁移计划端点模拟 |
| tests/browser/training-advanced-labels.spec.mjs | 1 | 1 | 1 | 0 | 高级标签、顺序及草稿；部分模拟 |
| tests/browser/modal-scroll-stability.spec.mjs | 0 | 0 | 0 | 0 | 旧版100次弹窗循环、Escape、嵌套滚动等 |
| tests/browser/enterprise-list-navigation-focused.spec.mjs | 5 | 5 | 4 | 0 | 企业列表、导航、截图；部分模拟 |

16份抽查均未出现 `toMatchAriaSnapshot` 或 `toHaveScreenshot` 调用，不能外推到全部164份。项目已经有截图资产、失败轨迹、功能断言及真实性较强的隔离浏览器测试。`.github/workflows/frontend-runtime-stabilization.yml:481–510,638–654,732–746` 有构建、字体、分片与截图/trace上传；这些不是旧/新双端基准像素比较。`frontend/playwright.config.ts:2–4` 默认静态 HTTP server 与 Chrome，仅失败截图；单独的真实后端测试仍应保留。

外部参考（非项目证据）：Playwright visual comparisons https://playwright.dev/docs/next/test-snapshots 与 LocatorAssertions https://playwright.dev/docs/api/class-locatorassertions 。同一浏览器/系统/字体下基准比较；独立 hover/open/disabled/error/expanded 截图，不能为了通过而遮盖业务内容或盲目更新基准。

## R17.5 24域双端功能验收矩阵（计划与现状分离）

列中“待验”意为没有本轮完整真实运行证据，不代表功能不存在。原生与嵌入组件不是互相替代的通过证据。每条写入最终以正式 Owner 状态/回执为证据，双端测试隔离数据或使用配对夹具，不能在同一破坏性对象上重复写入。

| 域 | 旧版及嵌入须验证 | SPA 须验证 | 视觉验收 |
|---|---|---|---|
| 1 登录/项目 | 登录、失效、退出、授权切换 | 同账号/项目身份，返回恢复 | 顶栏、项目下拉、错误、焦点 |
| 2 总览 | 指标与趋势及入口 | 同统计口径、异常/未知 | 业务分区、图例及密度 |
| 3 算法库 | 增删改、版本展开、回退 | 同业务动作、历史映射 | 紧凑列表/卡片按原布局、行操作 |
| 4 母模型管理 | 上传、安全、公共资格、安装、登记 | R13–R16差异继续整改 | 资产表、详情抽屉、毛玻璃确认、清晰状态 |
| 5 母模型评测 | 真实推理、跨页、导出；四项写入关闭 | 缺完整原生入口；同后端恢复后双端接线 | 专业对比工作台、原图和框对齐 |
| 6 素材库 | 标签筛选、图片、批量选中和删除 | 精确成员、冻结引用、跨页 | 图库、原图预览、批量栏 |
| 7 负样本池 | 分类、GT预检、确认、恢复 | R14–R16回执状态待补齐 | 分类树、图片、选中和确认 |
| 8 图片/ZIP导入 | 正负用途、目录、标签映射、稍后处理 | 同语义和可恢复批次 | 上传进度、失败文件、映射窗口 |
| 9 视频切帧 | 三种模式、暂存帧、入库用途 | 同业务行为 | 参数布局、图库、预览 |
| 10 人工标注 | 画框、缩放、快捷键、GT保存 | 同精度、退出/刷新草稿 | 沉浸式布局、工具条、框/标签颜色 |
| 11 AI预标注 | 模型、提示词、选材、提交 | 同正式冻结与恢复 | 筛选和创建表单、进度 |
| 12 AI审核 | 候选、拒绝/通过、正式入库 | 同审核状态机、跨页 | 缩略图队列、检查器、操作快捷键 |
| 13 AI配置/Prompt | 凭据、测试、诊断、模板 | 保密、重核、保存和错误 | 表单、敏感字段、诊断层级 |
| 14 标签治理 | 别名、统计、统一、审计、保护 | R11差异复核 | 可读统计、影响范围、逐行操作 |
| 15 训练创建 | 三步、资源、参数、映射、素材冻结 | 单一母模型入口及完整合同 | 大工作台、sticky摘要/底栏、下拉 |
| 16 迭代训练 | 正式版本、历史素材、继承标签 | 历史选择器及身份证据 | 只读基座与新标签清晰区分 |
| 17 训练任务 | 进度、暂停/取消、失败、恢复 | 真实状态、未知回执 | 阶段、剩余时间、日志详情 |
| 18 训练报告 | 图表、评测、初始化及失败证据 | 同正式报告 | 图表可读、筛选、滚动、导出 |
| 19 独立算法评测 | 正式Test隔离、FP/FN、指标、复核 | 同样本身份和完整结果浏览 | 同图对比、阈值、诊断 |
| 20 在线反馈/挖掘 | 证据、人工确认、GT保护 | 对应入口及恢复待验 | 来源与结果区分、冲突提示 |
| 21 转换/模型交付 | PT、ONNX、BM1688等、验证、产物登记 | 同身份和交付门禁 | 任务阶段、数值/实机验证分离 |
| 22 新畅联 | 同步、绑定、发布、回退、迁移 | 同正式远端回执 | 数据对照、冲突诊断、进度 |
| 23 存储管理 | 授权源、扫描、引用保护、删除 | 同正式资源操作 | 容量、连接、风险提示 |
| 24 节点/环境 | 节点在线、Agent、安装、资源调度 | 同实际资格、状态及重核 | 在线/未知/不可用原因、任务列表 |

## R17.6 视觉规范与运行验收门（用户允许局部优化后的建议）

- 不是全站改成同一个模板。总览可使用少量信息卡；算法/任务/资产列表保持密度；素材使用网格与列表；训练/标注/审核/评测使用专业工作台。保持旧版任务结构、交互路径、图表和细节，不盲目将弹窗改抽屉或反向替换。
- 共用 Token：主色可沿用 #2563eb；正文 #172033、辅助 #596579、边线 #dee4ed、背景 #f6f7fa；颜色为建议兼容当前 Token。普通控件32–36px、行内28–32px，关键输入14px，紧凑列表12–13px。圆角控件8、普通面板8–12、弹层16；不要把这些值强制覆盖历史专用工作台。
- 毛玻璃：顶栏/遮罩/浮动工具条使用有层次的浅色半透明，建议 blur 8–12px 顶栏、4–8px常规遮罩、专用弹层按实际图像布局设计。正文、输入、图片与检测框使用稳定实色背景或清晰画布，不因毛玻璃而模糊业务数据。无 backdrop-filter 时必须有可读降级。
- 下拉：可搜索、清除、长名称、省略+tooltip、选中/禁用原因、Tab/Enter/Escape、键盘导航、滚动、打开方向、浮层不遮底栏。母模型类数/来源/资格必须真实，选择器不能有两套互相覆盖的 state。
- 弹层：同一顶层生命周期 Owner；关闭最上层而非底层；取消/关闭与中止后台任务区分；未保存草稿提示；返回焦点；加载、空、失败、提交中、待核验、部分成功均可达。不能通过 force click 绕过遮罩，也不能因视觉测试隐藏业务错误。
- 视觉对比以真实旧版有效页面为基准，用户同意的优化做单独 approved-delta；在相同 fixture、浏览器/系统/字体、DPR、视口、数据及状态下分别截图，并比较正常/hover/selected/focus/disabled/open/loading/empty/error/partial 状态。建议首批 1920×1080、1440×900、1280×720，另测窄窗口/125%缩放；这是推荐验收方案，未在本轮运行。
- 所有写动作必须有独立服务端回执与页面读回核验。旧版与 SPA 与嵌入场景使用配对数据；已有安全保护、Train-only 和终身Test排除不可放宽。视觉快照不能代替真实后端验证；模拟截图只证明该 fixture 下的外观。

### R17.7 具体运行验收清单（全部为新增执行要求，尚未执行）

1. 旧版/SPA 16个主菜单及各自子路径，逐个真实入口进入并刷新；嵌入18个挂载分别验证实际宿主、卸载、重复进入。
2. 双端母模型上传：官方、第三方、同摘要、同名不同摘要、校验失败、公共资格待核验、补齐历史摘要；确认弹窗视觉与真实回执。
3. 母模型节点安装：无在线、在线未安装、安装中、失败、取消中、已完成、未知回执刷新恢复，检查 disabled 原因及行操作。
4. 首次无版本与已有正式版本，公共/专属/继承权重，切本机/集群，非法候选不出现；快速切换母模型，核对最终提交的计划摘要与显示一致。
5. 母模型评测：125、500张，多个运行组合，零框、部分失败、全部失败、切同图、跨页、关闭后打开、项目切换、历史31批；四项延期功能在恢复前只读且没有可误触写操作。
6. 图片预览：原图正方形/横图/竖图/EXIF方向、放大/缩小/全屏、框坐标对应真实冻结摘要；预览路径内容改变必须显式拒绝或提供冻结原图。
7. 正负样本跨页选择/排除/恢复、2万及3万冻结、正式GT确认、同操作ID重放、未知回执，精确核对 Train/Test 成员和版本；历史Train不可进入同算法Test，负样本只用于Train。
8. 上传与ZIP导入：失败重试、部分完成、无标注独立评测ZIP、正负混合、稍后处理，重载后仍见准确状态。
9. 标签：类ID顺序、大小写、中文名称、统一来源/目标、统计、审计自动刷新、引用保护；验证保存及重载。
10. 人工/AI标注审核：框编辑、滚动、缩放、快捷键、嵌套弹层、正式GT保存、拒绝、跨页批量、关闭中切换项目。
11. 训练参数：0/0.5/1小时、0.0005、负值、边界、禁用原因；实际请求与重载值一致；训练任务进度/失败/取消/日志/恢复。
12. 转换、发布、反馈、存储等高风险写入：双端各自业务场景真实验收，明确区分数值校验、实机、正式登记与远端发布；不在生产或真实新畅联中测试。
13. 所有弹窗：键盘打开、焦点进入、Tab/Shift+Tab、Escape（按业务规则）、关闭恢复焦点、滚动、叠层和遮罩；连续开关100次的重要工作台复用已有测试方法。
14. 所有下拉、按钮、表格、分页和状态：可见、可达、可点击、合理禁用、键盘可用、真实反馈；截图基准与批准的优化差异分开记录。
15. 每个页面保存页面级截图、关键控件截图、实际computed style、网络请求及正式回执证据；无运行证据的项目维持未验收。

## R17.8 当前有效整改队列（历史归并，不重复计为新缺陷）

P0候选：母模型冻结图片预览与结果身份、跨项目/账号旧状态、训练预览与正式合同、负样本正式GT恢复、历史快照及反馈/转换身份边界。P1：母模型公共资格入口、原生评测入口与四项延期能力（需按正式安全合同恢复）、模型候选单一 Owner、历史Train选择、GT与评测只读控件一致、CSV零框缺列、历史批次分页、原始文件名、弹层生命周期、参数精度、跨端功能同权。P1/P2：统一 Token、顶栏毛玻璃、专业工作台细节、控件与状态可读性、视觉基准/真实浏览器验收。

本轮没有执行新的浏览器截图或用户真实服务器测试，没有修改代码；未逐个触发全部控件，未穷举164份测试及全部有效 CSS，不能认定全量验收通过。R16 已确认的后端修复与全绿 CI 不撤销，也不能替代新增功能和视觉验收。所有建议样式属于允许局部优化后的设计决策，非当前真实截图。停止条件：三类实际入口均具备各自正式业务验收回执、完整控件/状态清册、批准的视觉基准及可重复的浏览器证据；在此之前不宣告完成。

---

# R18 双端全量评测续审：全部浏览器测试静态清册与实际 CI 截图复核

审计基线：`beb727f4a404fcd44978af5b064f89c2e83f9fdc`；仓库 `jorsamj/aixunlianpingtai`；分支 `feature/external-algorithm-publishing`；PR #18 Open Draft。R18 通过 GitHub 连接读取实际源码、CI、产物目录并下载实际 CI 产物。R17 原文保持不变；本章的证据状态优先于此前关于“尚未取得截图”的描述。未修改仓库、未部署、未执行生产数据操作、未自行重新运行整套浏览器或 GPU 测试。

## R18.1 最新仓库与证据分层

- HEAD 与 R17 相同；Push 1 SUCCESS、PR 22 SUCCESS；合计23次查询返回的 workflow run 成功，非23个功能用例。Frontend Runtime Stabilization run 48513415002 SUCCESS。
- 该 run 有7个未过期 artifact：16388252308 Vue Catalog Preview (9,687,918 bytes)，16388141045 Vue App Performance (417 bytes)，16387918315 AI Annotation UI shard2 (1,707 bytes)，16387504507 shard1 (2,772,224 bytes)，16387384535 shard3 (10,295,410 bytes)，16387074676 P1Z Workbench (960,879 bytes)，16386732287 Browser Fonts (75,382,007 bytes)。仅对第一个 artifact 下载、解包和查看实际图片；其余六份只核验元数据，不能算视觉审阅完成。
- 下载归档 `R18-vue-catalog-preview.zip`，共198个 ZIP 条目、47个 PNG。四张接触表覆盖全部47个 PNG，另对继承训练、母模型环境、素材选择的原尺寸/裁剪图进行了详细阅读。该组图片源于当前 SHA 的 CI，不等于生产实景；其中含 mock fixture、嵌入预览和真实后端测试图片，不能混算为全站原生 SPA 页面。图片名及原始尺寸附于 R18.5。
- 证据级别：E1源码/静态扫描；E2既有CI运行结果；E3实际CI产物图像；E4已独立重放真实业务（本轮未取得）；E5生产/设备验收（本轮禁止）。视觉可见问题与数据/接口问题分别判定，不用 mock 图推断生产故障。

## R18.2 全部164份浏览器测试文件静态扫描

检索完整 Git tree（未截断），读取 `frontend/tests/*.spec.ts` 50份与 `tests/browser/*.spec.mjs` 114份。统计以 fetch_file 返回文本 split('\n') 行数及直接调用正则计数，未执行测试。文件名去重校验通过。该清册不包含其他目录的单元、API、集成测试、共享辅助函数或动态调用；目录名不等于具体前端形态，`tests/browser` 中也有 Vue 测试。

|指标|frontend/tests|tests/browser|合计|
|---|---:|---:|---:|
|文件数|50|114|164|
|文本行数（含尾空行等）|6319|28294|34613|
|含直接 `.route()` 的文件|47|95|142|
|直接 `.route()` 文本匹配次数|174|756|930|
|含直接 `.fulfill()` 的文件|47|89|136|
|直接 `.fulfill()` 文本匹配次数|853|702|1555|
|含直接 `.screenshot()` 的文件|23|45|68|
|直接 `.screenshot()` 文本匹配次数|42|123|165|
|直接 `.toHaveScreenshot()`|0|0|0|
|直接 `.toMatchAriaSnapshot()`|0|0|0|
|含 `.keyboard.press()` 的文件|9|17|26|
|`.keyboard.press()` 文本匹配次数|14|74|88|
|`force:true` 正则命中|2|13|15|
|直接 `.skip()` 正则命中|0|0|0|

重要解释：route() 可用于服务静态资源、拦截、观测或模拟；fulfill() 同样可提供静态资源。不能用计数推导 mock 比例或真实后端覆盖率。screenshot() 数量不是图片总数，也不是视觉通过数；循环、参数化、共享 helper 可改变运行数量。未检出直接快照断言不排除其他自定义比较或辅助函数。skip() 未命中不等于不存在 CI 层、参数化或后端跳过（R16 已确认17处后端延期装饰器）。

### R18.2.1 force:true 全量反查（纠正误计）

15处文本匹配全部查验上下文：Vue两处是 Playwright `.click({force:true})`，旧/跨端13处不是浏览器强制点击：12处业务运行时 refresh 等参数，1处 `fs.rm(...force:true)`。不能误报15处绕过可操作性。

- `frontend/tests/native-scenario-version-race.spec.ts:22–26`：combobox 使用强制点击；版本竞态测试本身有价值，但不能由此证明下拉框可正常点击、无浮层遮挡。补正常点击/键盘、可见/可用、浮层归属及焦点检查。
- `frontend/tests/training-tasks-native.spec.ts:228–234`：断言“停止待核验”已禁用后强制点击，验证没有增加停止请求。此处属于负向保护测试，不是缺陷；保留并补正常操作及用户可理解的禁用原因。
- 旧/跨端命中路径：navigation-stability(1), quality-detection-workbench(1, fs.rm), row-action-menu(1), startup-report-presentation(1), training-duplicate-conflicts(2), training-page-material-summary(3), training-quality-reports(1), training-task-performance(3)。

### R18.2.2 测试证据有效性及当前缺口

|编号|证据/问题|判断|验收要求|
|---|---|---|---|
|T01|50/50 Vue与114/114 browser静态扫描|已完成目录级静态盘点|保留每文件清册；不能等同运行全测|
|T02|136个文件出现 fulfill|存在广泛模拟/资源供应|逐个关键写操作另有真实 Owner 与读回证据|
|T03|68个文件直接保存截图|已有视觉材料|截图审批及自动对照，避免错误 fixture 成为基准|
|T04|164份未检出直接像素断言|直接断言缺口|统一环境的 Playwright screenshot baseline；批准优化差异独立登记|
|T05|164份未检出直接 ARIA snapshot|直接断言缺口|导航、弹窗、菜单、长列表、表单补可访问结构对照|
|T06|键盘匹配集中于26个文件|统计而非覆盖率|复杂选择器/各级弹层/标注快捷键需逐状态实测|
|T07|场景版本竞态 forced click|实际测试可操作性缺口|正常入口重复执行，不能 force 掩盖实际交互|
|T08|停止待核验 forced click|合理负向测试|保留拒绝/不重发断言|
|T09|母模型评测 UI fixture POST 可返回成功|测试夹具存在历史能力|409功能关闭时的界面只读与真实服务端路径单列|
|T10|训练迁移两个入口均模拟 transfer-plan|无法证明正式预览=提交|真实同一 PT/类别/配置的计划、提交、Worker 初始化回执|
|T11|母模型管理模拟 API|无法证明实际 PT 上传及资格恢复|真实隔离资产/摘要/资格/安装链路|
|T12|独立算法评测真实后端用例及4张图|积极证据，非母模型评测|保留，不混同两种独立评测|
|T13|旧版弹窗100次开关等|积极证据|将同类门槛扩展至新增母模型弹层和 Vue |
|T14|CI artifact 7份存在|产物元数据已核验|本轮1份已实际下载，其余待读|
|T15|真实后端、浏览器模拟、截图比较是不同门槛|验收规则|逐场景标注 E1/E2/E3/E4/E5|

外部参考（仅用于验收方法，不替代仓库事实）：Playwright 官方 https://playwright.dev/docs/test-snapshots 、https://playwright.dev/docs/api/class-pageassertions 、https://playwright.dev/docs/next/aria-snapshots 。视觉基准应使用同一浏览器/字体/DPR/数据/视口；禁止无审核自动覆盖全部快照；ARIA 快照与功能断言并行，不替代真实操作及人工审美核对。

## R18.3 实际截图视觉复核（新增证据）

### R18-V01 母模型管理：截图确认视觉及功能信息层次问题

证据 `training-environment-probe-1440x900.png`，原始1440×1342，全页；详细查看前1000px。当前页顶栏“训练环境与母模型”与正文标题重复；环境信息密集小卡片，上下并列母模型资产、扫描、节点发现，操作被拉成长页。资产表实际列为母模型、格式/大小、来源、校验状态、本机使用、SHA256、操作；该图缺少公共资格、原始类别、节点副本覆盖度。单行仅显示“安全校验”操作；原生英文 Choose File / No file chosen 直接暴露在中文产品中。截图 fixture `yolo11n-verified.pt` 显示校验通过、本机使用状态未核验，不能推导真实文件或生产资格。积极：资产 ID、验证状态、本机状态已有分离显示，表格对齐清楚。

整改建议：保留训练环境真实证据，母模型资产提供独立明确入口；环境探测、资产、扫描、节点安装/任务使用清晰分区或业务 Tab；常用中文上传按钮/文件选择反馈、按摘要去重、行内操作及详情抽屉；公共资格、安全校验、文件/节点可用分别显示，不能用一个绿色状态概括；原始类别和 SHA256 提供复制/展开，公共资格失败显示正式恢复入口。当前图证明布局及列缺口，不证明安装实际故障。目标：两端在同一 fixture 上可用同一套业务操作，旧版入口保留，嵌入工作台不被破坏。

### R18-V02 继承训练详情造成三栏高度失衡（实际截图）

证据 `training-base-inherited-1440x900.png`，1440×900。图处于表单滚动/技术详情展开状态，继承基座卡片在中列拉长至约650px，左右表单列大片空白；右侧摘要又重复呈现版本、资源及标签，下一块 Train/Val/Test 被推到底部，固定创建栏挡住部分底部可视区域（是否可通过滚动到达仍需交互验证）。技术详情展示版本 ID、业务版本号、权重 ID、完整摘要及链接。积极：正式继承身份和原始标签可见，不应删掉这些事实。

优化：继承基座以跨列概要展示版本、权重文件、标签、验证状态，技术详情在折叠区/详情抽屉内展示完整证据，默认只读基座；主表单不要让单个网格子项撑满整行；右摘要仅显示决定性信息，初始化计划与主配置联动。保持正式版本继承不可任意切换权重。验证展开、收起、滚动到最后一项、底栏不遮控件、键盘焦点；不得因美观删去身份字段。

### R18-V03 素材库：截图基准本身含异常 fixture，不能验收图片质量

证据 `native-materials-selected.png`，1280×720。图中明确显示“标注状态统计读取失败 · unexpected route”，两张图片均显示“缩略图未提供”，状态/尺寸未提供。此为 CI fixture 截图；不能说生产缩略图损坏，也不能把该图标成素材图库完整正常态的基准。顶部操作分成两行，包含上传、标注、ZIP、AI预标注、目录、公共池、算法池、素材清洗、标签、删除和批量等；筛选后又有独立标注状态 chips 和高阴影批量工具栏。积极：已选2张、跨页冻结操作、删除数量、网格/列表及标注框控制可辨识。建议清理正常态 fixture、另存失败态/缺图态；把同类次级业务入口按原有操作习惯分组，降低多行工具栏压力；保留全选筛选结果、排除、反选等已实现的关键动作。

### R18-V04～V15 其余截图组的逐组观察及改进

以下是四张接触表上的全图观察；没有逐张放大像素检验。细小文字、真实遮挡、交互状态均不得据缩略图判定。

|编号|截图组（见清单）|观察|建议与证据边界|
|---|---|---|---|
|V04|catalog / catalog-management，1366与768|列表/筛选结构在窄视口由并排转纵向；桌面部分空白|保留目录/算法分类关系，优化窄屏筛选布局，检查列表操作不被挤掉；这些图是嵌入/预览，不算独立SPA算法库全验收|
|V05|conversion-history 1366/768|筛选与记录表可见，窄屏内容纵向排列|核对正式产物、转换状态、验证和诊断分区，长摘要/名称 tooltip、横向滚动；只证明该 fixture 外观|
|V06|evaluation-report、evaluation-workspace、real-backend-*|已有毛玻璃遮罩和长报告工作区、结果及选材弹窗；图中存在模拟图形或隔离测试素材|正式算法评测不是母模型独立评测；保留已实现工作台，强化折叠摘要、长报告导航、同图坐标一致与视口适配|
|V07|labels 1366/1920/2560、label-unify|同一标签目录跨三档宽度可见；少量记录导致大面积空白，统一标签页独立|紧凑业务表格、可搜索映射、影响范围及逐行操作；宽屏不要无意义放大，真实长标签/统计/别名需另测|
|V08|material-library 1366/768|全页图片高度4308/6196，图库密度和滚动路径需核验|测试首屏、sticky工具栏、分页/虚拟化/选中及图像状态；全页长图不等于实际卡顿|
|V09|model-assets 1366/768、native-algorithm-library|资产预览和原生算法库是不同入口；原生列表卡片行可见|不要用嵌入模型资产截图替代母模型管理；保留版本展开和紧凑行操作，对长名称与多版本另外验证|
|V10|native-formal-annotation、review-bulk-confirm、review-workspace三档|标注/AI审核画布、队列、检查器已有布局；批量确认有模态层|保留成熟沉浸式工作台，核对宽屏布局利用、缩放和框编辑、键盘、正式保存；样例图片非真实现场|
|V11|negative-pool 1366/768|当前两图主要是空状态，不能证明有图、跨页、冲突和确认恢复|保留空态，再添加正常图库、过滤、长分类、选中、GT冲突、待恢复状态的可复现图/真实回执|
|V12|platform-integration-zones、storage-import、storage-management|平台对接全页4103px，存储管理1635px；分区与弹窗存在|采用业务分区、状态导航和局部折叠，不把所有技术字段一次铺开；保留连接、同步、引用、删除及回执|
|V13|service-node-agent-url、service-nodes 1366/768|节点编辑弹窗和不同宽度节点卡片；窄视口全页较长|节点在线/资源/Agent/安装分层，长地址复制，验证表单错误、加载、禁用和真实节点身份|
|V14|native-training-form、training-base-external-first、training-base-blocked、training-create-base-resources、training-picker-selected-review、training-presets|已有训练表单、阻断提示、选材确认、参数编辑和摘要；多场景图不是一次完整训练回执|统一母模型候选、训练迁移计划、冻结成员、数值精度；保留可见阻断，分步与专业工作台避免过长表单，资源切换需真实核验|
|V15|training-report 1366/768、training-tasks 1366/768|报告/任务预览可见，窄屏纵向，样例字段较少|真实进度、日志、状态与报告证据，补复杂成功/失败/取消/初始化/长曲线视图；嵌入预览不代表SPA任务全部操作|

## R18.4 双端统一视觉验收与交付门槛（继承 R17）

R18不宣称全站已运行通过。按照旧版 `/`、独立 `/app/`、18个实际嵌入挂载分别记录；R17的39条路由声明、16个主菜单、24类业务域、全部历史静态控件清册继续有效。新增验收证据表要求每条记录具备“入口路径/项目及账号/fixture/服务端前置资格/控件名称/操作顺序/网络请求/正式回执/刷新读回/正常截图/异常截图/键盘与焦点/生效 CSS/批准的视觉差异/CI SHA”。不要求不存在的业务强行复制到嵌入入口，明确适用范围，不以跨端跳转代替原生完整能力。

|组|真实操作门槛|视觉门槛|
|---|---|---|
|A 公共入口|项目切换、深链接、刷新、退出、错误路由、嵌入卸载|顶栏与侧栏、下拉、长名称、毛玻璃、焦点、导航高亮|
|B 母模型|上传/扫描/验证/资格/历史摘要/安装/取消/类别、首次/继承/专属、资源变化|中文文件控件、资产列表与行操作、资格阻断、详情折叠、下拉长列表|
|C 母模型评测|同图跨页125/500张、多运行、零框/部分失败、重试、GT及复核、冻结报告；四项关闭功能必须明确延期或安全恢复|图像与检测框、同步缩放、全屏、只读状态、模型切换、批次历史、弹窗焦点|
|D 素材及负样本|正式GT预检、精确选中冻结、跨页、历史排除、Train-only、回执重放|正常/空/错误/部分完成图库、分类树、批量栏、确认、原图|
|E 导入/视频/标签|ZIP无标注评测、正负用途、目录、切帧、暂存入库、类别映射/统一、审计|上传进度、失败明细、筛选、缩略图、统计、统一弹窗|
|F 人工及AI审核|画框、快捷键、保存、批量复核、候选与正式GT隔离、断网恢复|沉浸工作台、队列、画布、检查器、原图坐标、嵌套弹层|
|G 训练|正式基座/版本、迁移计划、历史Train、独立Test、参数0/0.5/0.0005、创建回执及调度|三步专业表单、固定底栏、折叠证据、实时摘要、错误与禁用原因|
|H 任务及评测报告|真实训练阶段、取消/恢复/失败、评测成员、正式指标和结果身份|图表、日志、长报告、同图、FP/FN、阈值与证据|
|I 转换及发布|PT/ONNX/BM1688等、数值/设备验证、产物登记、远端回执与回退|来源卡、阶段、诊断、上传和发布确认、未知状态|
|J 节点/存储/配置|节点Agent/资源/扫描、连接、权限、引用保护、Prompt、凭据及诊断|在线/不可用原因、卡片和表格层次、长字段、中文确认、统一控件|

建议首批真实验收使用稳定的1920×1080、1440×900、1280×720及125%缩放，窄屏另设目标；同一数据和字体、浏览器、DPR。颜色和毛玻璃沿用R17规范；不要机械统一所有工作台为一种卡片布局。每个真实交互采用正常点击、键盘、可见/可用断言；若专门测试禁用保护可保留强制点击负向用例。截图正常态必须无意外错误和非预期缺图；故障态另外固定。像素对比不是盲目追求跨框架0差异，旧版真实布局为基准，用户允许的小范围优化作为批准差异；同时核对视觉层级、排版、滚动、对比度和操作效率。上述为整改/验收设计决策，未改代码。

## R18.5 实际 CI PNG 证据清册（共47张）

|序号|原始文件名|实际宽×高|
|---:|---|---|
|1|`test-results/vue-catalog/catalog-1366.png`|1366×1444|
|2|`test-results/vue-catalog/catalog-768.png`|768×1822|
|3|`test-results/vue-catalog/catalog-management-1366.png`|1366×1540|
|4|`test-results/vue-catalog/catalog-management-768.png`|768×1958|
|5|`test-results/vue-catalog/conversion-history-1366.png`|1366×1151|
|6|`test-results/vue-catalog/conversion-history-768.png`|768×1327|
|7|`test-results/vue-catalog/evaluation-report.png`|1280×720|
|8|`test-results/vue-catalog/evaluation-workspace.png`|1280×720|
|9|`test-results/vue-catalog/label-management-label-cat-60b34-med-writes-at-desktop-sizes/labels-1366.png`|1366×768|
|10|`test-results/vue-catalog/label-management-label-cat-60b34-med-writes-at-desktop-sizes/labels-1920.png`|1920×1080|
|11|`test-results/vue-catalog/label-management-label-cat-60b34-med-writes-at-desktop-sizes/labels-2560.png`|2560×1440|
|12|`test-results/vue-catalog/label-management-label-uni-bc7db-k-recovery-and-cancel-truth/label-unify-1366.png`|1366×768|
|13|`test-results/vue-catalog/material-library-1366.png`|1366×4308|
|14|`test-results/vue-catalog/material-library-768.png`|768×6196|
|15|`test-results/vue-catalog/model-assets-1366.png`|1366×1047|
|16|`test-results/vue-catalog/native-algorithm-library.png`|1280×720|
|17|`test-results/vue-catalog/model-assets-768.png`|768×1831|
|18|`test-results/vue-catalog/native-formal-annotation.png`|1920×1080|
|19|`test-results/vue-catalog/native-materials-selected.png`|1280×720|
|20|`test-results/vue-catalog/native-training-form.png`|1440×900|
|21|`test-results/vue-catalog/negative-pool-1366.png`|1366×1000|
|22|`test-results/vue-catalog/negative-pool-768.png`|768×1000|
|23|`test-results/vue-catalog/platform-integration-zones-1440x900.png`|1440×4103|
|24|`test-results/vue-catalog/real-backend-history.png`|1280×720|
|25|`test-results/vue-catalog/real-backend-picker.png`|1280×720|
|26|`test-results/vue-catalog/real-backend-preview.png`|1280×720|
|27|`test-results/vue-catalog/real-backend-report.png`|1280×720|
|28|`test-results/vue-catalog/review-bulk-confirm.png`|1280×720|
|29|`test-results/vue-catalog/review-workspace-1366.png`|1366×768|
|30|`test-results/vue-catalog/review-workspace-1920.png`|1920×1080|
|31|`test-results/vue-catalog/review-workspace-2560.png`|2560×1440|
|32|`test-results/vue-catalog/service-node-agent-url-1440x900.png`|1440×900|
|33|`test-results/vue-catalog/service-nodes-1366.png`|1366×1595|
|34|`test-results/vue-catalog/service-nodes-768.png`|768×2634|
|35|`test-results/vue-catalog/storage-import-1440x900.png`|1440×1635|
|36|`test-results/vue-catalog/storage-management-1440x900.png`|1440×1635|
|37|`test-results/vue-catalog/training-base-external-first-1440x900.png`|1440×900|
|38|`test-results/vue-catalog/training-base-blocked-1440x900.png`|1440×900|
|39|`test-results/vue-catalog/training-base-inherited-1440x900.png`|1440×900|
|40|`test-results/vue-catalog/training-create-base-resources-1440x900.png`|1440×1555|
|41|`test-results/vue-catalog/training-environment-probe-1440x900.png`|1440×1342|
|42|`test-results/vue-catalog/training-picker-selected-review-1440x900.png`|1440×1587|
|43|`test-results/vue-catalog/training-presets-1440x900.png`|1440×1250|
|44|`test-results/vue-catalog/training-report-1366.png`|1366×1462|
|45|`test-results/vue-catalog/training-report-768.png`|768×1665|
|46|`test-results/vue-catalog/training-tasks-1366.png`|1366×1000|
|47|`test-results/vue-catalog/training-tasks-768.png`|768×1000|

原始 ZIP SHA256：`44a8c08fecac434945a14916c0ce1c6cc4088b528726c3f88bd3880f2660ea78`。

## R18.6 全部164份测试静态明细

列：文件名（按目录补 `.spec.ts` / `.spec.mjs`）｜文本行数｜route｜fulfill｜screenshot｜toHaveScreenshot｜toMatchAriaSnapshot｜force:true｜keyboard.press｜skip。所有数值均为文本匹配，不是实际调用、测试或通过数量。

### frontend/tests

|文件|行数|route|fulfill|截图|像素断言|ARIA断言|force|键盘|skip|
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|ai-tasks|32|2|11|0|0|0|0|0|0|
|ai-editor|37|3|4|0|0|0|0|0|0|
|catalog-preview|157|3|7|2|0|0|0|1|0|
|app-shell|246|10|43|1|0|0|0|0|0|
|catalog-management|84|2|11|1|0|0|0|0|0|
|core-productization|41|2|12|2|0|0|0|0|0|
|label-management|113|4|25|2|0|0|0|0|0|
|material-library|13|2|6|1|0|0|0|0|0|
|model-browse|65|2|8|2|0|0|0|0|0|
|lazy-pages|25|2|1|0|0|0|0|0|0|
|model-evaluation-real-backend|193|0|0|4|0|0|0|1|0|
|model-evaluation-workspace|394|2|24|2|0|0|0|3|0|
|native-ai-create|94|2|14|0|0|0|0|1|0|
|native-ai-task-actions|134|4|23|0|0|0|0|0|0|
|native-changlian-details|107|2|5|0|0|0|0|0|0|
|native-external-migration|71|2|10|0|0|0|0|0|0|
|native-material-datasets|83|2|10|1|0|0|0|0|0|
|native-material-delete-storage|34|2|7|0|0|0|0|0|0|
|native-ai-tasks|113|4|19|0|0|0|0|0|0|
|native-conversion-history|496|9|51|2|0|0|0|0|0|
|native-material-selection|111|2|14|0|0|0|0|1|0|
|native-model-delivery|80|8|21|1|0|0|0|0|0|
|native-materials|268|4|22|1|0|0|0|0|0|
|native-node-rotation-corrupt|27|2|5|0|0|0|0|0|0|
|native-platform-integration|153|4|24|1|0|0|0|0|0|
|native-scenario-compare-page|26|2|7|0|0|0|0|0|0|
|native-scenario-contract|140|6|28|0|0|0|0|0|0|
|native-retirement-diagnostics|92|2|8|0|0|0|0|0|0|
|native-scenario-detail|29|2|6|0|0|0|0|0|0|
|native-scenario-version-race|39|2|9|0|0|0|1|0|0|
|native-training-actions|167|2|15|2|0|0|0|1|0|
|native-service-nodes|90|3|11|1|0|0|0|1|0|
|native-scenario-recovery|37|2|10|0|0|0|0|0|0|
|native-training-environments|81|2|10|1|0|0|0|0|0|
|native-training-report|142|2|12|1|0|0|0|0|0|
|native-training|719|14|133|9|0|0|0|4|0|
|native-video-tasks|109|2|9|0|0|0|0|0|0|
|native-scenario-compare|50|2|13|0|0|0|0|1|0|
|negative-pool|26|2|9|1|0|0|0|0|0|
|public-negative-pool|199|8|30|0|0|0|0|0|0|
|native-zip-import-ownership|97|4|15|0|0|0|0|0|0|
|report-detail|72|2|11|0|0|0|0|0|0|
|native-vue-performance|70|2|7|0|0|0|0|0|0|
|service-nodes|41|7|11|1|0|0|0|0|0|
|storage-import|70|2|9|2|0|0|0|0|0|
|training-defaults|152|0|0|0|0|0|0|0|0|
|training-picker|237|8|41|0|0|0|0|0|0|
|training-report-credibility|37|0|0|0|0|0|0|0|0|
|training-presets-config|103|4|15|1|0|0|0|0|0|
|training-tasks-native|323|11|57|0|0|0|1|0|0|

### tests/browser

|文件|行数|route|fulfill|截图|像素断言|ARIA断言|force|键盘|skip|
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|ai-create-experience|522|26|27|11|0|0|0|0|0|
|ai-review-api-roundtrip|83|0|0|1|0|0|0|0|0|
|ai-review-workbench|348|9|20|1|0|0|0|2|0|
|advanced-menu-integration|398|9|7|9|0|0|0|2|0|
|algorithm-report-scope|44|1|1|0|0|0|0|0|0|
|algorithm-list-performance|675|11|12|0|0|0|0|0|0|
|annotation-diagnostics|54|2|4|2|0|0|0|0|0|
|algorithm-report-scroll-performance|100|3|2|0|0|0|0|0|0|
|annotation-trial-geometry|31|0|0|0|0|0|0|0|0|
|annotation-ui-governance|49|3|2|1|0|0|0|1|0|
|annotorious-poc|149|1|1|0|0|0|0|0|0|
|annotorious-lifecycle|179|9|8|0|0|0|0|2|0|
|annotorious-workbench|421|6|3|2|0|0|0|28|0|
|auto-label-polling|357|7|7|0|0|0|0|0|0|
|changlian-data-browser|150|5|6|2|0|0|0|0|0|
|component-scan-performance|144|5|5|0|0|0|0|0|0|
|changlian-login-auth|110|0|0|0|0|0|0|0|0|
|conversion-delivery-chain|113|0|0|0|0|0|0|0|0|
|conversion-source-facts|31|3|3|1|0|0|0|0|0|
|conversion-workbench-presentation|127|0|0|0|0|0|0|0|0|
|core-actions|28|0|0|0|0|0|0|1|0|
|deployment-artifact-visibility|104|3|2|0|0|0|0|0|0|
|deployment-progress-performance|199|3|3|0|0|0|0|0|0|
|enterprise-list-navigation-focused|204|5|5|4|0|0|0|0|0|
|external-algorithm-platform|631|21|11|0|0|0|0|0|0|
|external-algorithm-publish|359|4|8|1|0|0|0|0|0|
|external-training-observer|41|0|0|0|0|0|0|0|0|
|frontend-lifecycle-races|168|7|4|0|0|0|0|0|0|
|inference-capacity-config|32|1|0|0|0|0|0|0|0|
|legacy-material-compatibility|167|4|7|1|0|0|0|0|0|
|frontend-startup-profile|253|0|0|0|0|0|0|0|0|
|loading-recovery-supplement|93|6|6|0|0|0|0|0|0|
|material-delete-pagination|137|1|1|0|0|0|0|0|0|
|material-delete-result-evidence|234|4|4|0|0|0|0|0|0|
|material-delete-scale|176|4|4|0|0|0|0|0|0|
|material-integrity-governance|639|27|20|12|0|0|0|0|0|
|material-library-flow|8|2|2|3|0|0|0|4|0|
|material-pagination-performance|498|11|14|1|0|0|0|0|0|
|material-presentation-poc|21|0|0|0|0|0|0|5|0|
|material-thumbnail|55|0|0|1|0|0|0|0|0|
|material-summary-nonblocking|70|2|2|0|0|0|0|0|0|
|material-upload-chunking|115|1|0|0|0|0|0|0|0|
|material-workspace-ui|40|5|6|3|0|0|0|1|0|
|material-workflows|782|5|2|1|0|0|0|0|0|
|model-and-conversion|1078|47|47|11|0|0|0|1|0|
|modal-scroll-stability|234|0|0|0|0|0|0|3|0|
|model-api-protocol|39|2|0|0|0|0|0|0|0|
|model-coordinate-isolated|24|1|1|1|0|0|0|0|0|
|model-coordinate-real-ui|22|3|2|2|0|0|0|0|0|
|native-ai-review-decision|417|7|9|0|0|0|0|0|0|
|mother-model-evaluation|295|2|12|0|0|0|0|0|0|
|native-ai-review-draft|197|2|2|0|0|0|0|0|0|
|native-host-lifecycle|55|0|0|0|0|0|0|0|0|
|native-upload-task-center-load|93|2|2|0|0|0|0|0|0|
|native-upload-task-center|114|0|0|0|0|0|0|0|0|
|native-image-upload|480|4|0|0|0|0|0|0|0|
|native-upload-confirmation|368|4|3|0|0|0|0|0|0|
|native-zip-import|138|0|0|0|0|0|0|0|0|
|native-zip-advanced|405|5|2|0|0|0|0|0|0|
|navigation-action-fencing-r2|178|5|5|0|0|0|0|0|0|
|navigation-action-fencing|80|1|1|0|0|0|0|0|0|
|navigation-readiness|222|5|5|0|0|0|0|0|0|
|navigation-stability|1377|34|33|0|0|0|1|0|0|
|negative-pool-members|75|7|2|2|0|0|0|1|0|
|online-feedback|533|28|27|0|0|0|0|0|0|
|overview-tabs|141|6|6|0|0|0|0|0|0|
|prison-night-isolation|76|0|0|0|0|0|0|0|0|
|quality-detection-lazy-load|54|2|0|0|0|0|0|0|0|
|page-loading-performance|301|5|5|0|0|0|0|0|0|
|quality-detection-workbench|360|18|18|2|0|0|1|0|0|
|real-bulk-formal|228|0|0|0|0|0|0|0|0|
|real-material-delete|443|6|5|0|0|0|0|0|0|
|remote-cleaning|568|12|11|2|0|0|0|0|0|
|service-node-management|183|2|3|0|0|0|0|0|0|
|report-first-paint-performance|135|4|2|0|0|0|0|0|0|
|scenario-evaluation-analysis|90|6|3|3|0|0|0|0|0|
|row-action-menu|262|3|2|3|0|0|1|11|0|
|scenario-evaluation-workspace|206|34|4|7|0|0|0|0|0|
|source-import-completion-scope|147|3|4|0|0|0|0|0|0|
|smart-material-audit|114|6|13|3|0|0|0|4|0|
|storage-source|599|23|23|0|0|0|0|0|0|
|storage-lifecycle-summary|67|1|2|1|0|0|0|0|0|
|startup-report-presentation|91|3|3|0|0|0|1|4|0|
|target-negative-workflow|88|5|4|1|0|0|0|0|0|
|training-advanced-labels|136|1|1|1|0|0|0|0|0|
|training-admission-governance|212|4|2|0|0|0|0|0|0|
|training-base-mapping|402|8|5|0|0|0|0|0|0|
|training-create-first-open|876|49|49|0|0|0|0|0|0|
|training-checkpoint-resume|185|1|1|0|0|0|0|0|0|
|training-analysis-material|86|4|3|2|0|0|0|0|0|
|training-create-scroll|126|6|5|1|0|0|0|0|0|
|training-duplicate-conflicts|472|9|7|1|0|0|2|0|0|
|training-label-selector|386|7|5|3|0|0|0|0|0|
|training-evaluation-diagnostics|446|10|12|6|0|0|0|0|0|
|training-on-demand-admission|292|9|19|3|0|0|0|0|0|
|training-material-picker-performance|655|34|32|1|0|0|0|0|0|
|training-recovery|454|14|15|3|0|0|0|2|0|
|training-page-material-summary|274|9|9|0|0|0|3|0|0|
|training-report-request-lifecycle|101|7|5|0|0|0|0|0|0|
|training-quality-reports|572|13|12|1|0|0|1|0|0|
|training-resource-cards-extraction|37|0|0|0|0|0|0|0|0|
|training-submit-lifecycle|365|5|12|1|0|0|0|0|0|
|training-task-performance|356|13|13|0|0|0|3|0|0|
|training-transfer-plan|241|6|5|0|0|0|0|0|0|
|training-workspace|78|3|4|2|0|0|0|0|0|
|video-task-performance|257|4|2|1|0|0|0|0|0|
|vue-transfer-plan|84|3|3|0|0|0|0|0|0|
|wevisone-native-query-isolated|49|1|1|0|0|0|0|0|0|
|upload-task-center-performance|288|0|0|0|0|0|0|2|0|
|uppy-zip-poc|133|9|0|1|0|0|0|0|0|
|zip-import-material-flow|51|0|0|1|0|0|0|0|0|
|zip-label-presentation|163|5|4|0|0|0|0|0|0|
|zip-record-missing|82|2|5|0|0|0|0|0|0|
|zip-import-refresh-recovery|719|6|1|0|0|0|0|0|0|

## R18.7 当前裁决与未完成边界

R17遗留问题仍有效，尤其母模型独立评测无完整Vue入口、四项写入/重试延期、公共资格恢复、统一母模型候选、迁移计划与正式合同、负样本GT事务恢复以及历史Train/评测身份等。R18新增的是全部164份测试文件静态证据、7份CI产物元数据、1份下载产物与47张截图的接触表检查、3张详细视觉阅读及统一验收门；不是164次实际测试或47个页面通过。尚未审阅另外6份产物内容、未对47张图全部逐像素原尺寸核验、无新旧端同一fixture的完整视觉对照、未在本轮实际触发全部控件。不能宣布全量运行评测完成，不建议仅凭CI全绿通过整体验收。若后续整改，先保障安全及正式业务合同、再完成各端可用性、最后统一美化与视觉基准；禁止通过删除功能、放松安全、扩大跳过或仅修改测试预期达成绿灯。

---

# R19 — 实际 CI 运行证据、双端接线、母模型确认及全站执行验收专项

## R19.0 审计范围与证据纪律

- 基线：`beb727f4a404fcd44978af5b064f89c2e83f9fdc`，PR #18 Open Draft；本轮重新查询 GitHub，HEAD 未变，push 1 SUCCESS、PR 22 SUCCESS。不能把历史 SHA 的问题重复计作新缺陷。
- 目标：旧版 `/`、独立 Vue `/app/`、旧版内嵌 Vue 按实际可到达入口分别验收；以旧版成熟交互为基准，允许适度视觉优化，保留毛玻璃。功能、证据、数据、视觉分别设门，不能以其中一门代替另一门。
- 本轮新增：读取 5 个实际 CI Job 日志，下载 5 个业务归档、检查 25 张 PNG 接触表、读取 3 份 Trace 的 test/browser 事件及 6 份 JSON（5 份性能/覆盖率、1 份工作台回执），读取 14 份独立真实入口验收脚本和相关配置、辅助函数；重新定位母模型扫描、安装、训练策略、初始化预览等实际代码；执行 5 项独立表达式反例。此前 R18 已检查第 6 个业务归档中的 47 张 PNG。字体归档不重复下载，不计为业务产物。
- 证据分级：`L` 实际 CI 日志；`A` 归档实际内容；`S` 固定 SHA 源码；`X` 隔离表达式反例；`R` 尚待实际运行复现的风险；`P` 建议/待执行验收。`X` 不是 Vue 浏览器、真实 HTTP、数据库或 GPU 的复现。`A` 可使用 mock 数据，不能自动认定真实服务端成功。
- 本轮尝试将 CI 编译好的 SPA 放到临时本地静态服务并通过 Chromium 打开，浏览器返回 `ERR_BLOCKED_BY_ADMINISTRATOR`，6 个场景均未有效执行，随后的 locator 超时不属于产品缺陷。不绕过环境策略。旧端真实同数据对照、浏览器逐控件操作、完整 GPU/Agent/SDK/生产验证仍未完成。没有修改仓库、运行生产写操作或部署。
- R1–R18 原文全量保留；本轮是追加证据与当前收口要求，历史已修复问题不得因旧报告文本而重新打开。此前 R17/R18 提供的设计示意均为建议而非真实截图。

## R19.1 实际 CI 执行回执（L）

固定 Run [48513415002](https://github.com/jorsamj/aixunlianpingtai/actions/runs/48513415002)。六个 Job 均 SUCCESS：

|Job|ID|真实日志中的通过次数|意义及限制|
|---|---|---:|---|
|prepare-browser-environment|149037201380|—|浏览器环境准备，不计测试|
|frontend|149037409028|147|Vue preview/native spec，含模拟 HTTP 及局部真实后端|
|browser-navigation (1)|149037409193|146+1|通用浏览器第1分片；另有1次 Vue 性能测试|
|browser-navigation (2)|149037409220|148|通用浏览器第2分片|
|browser-navigation (3)|149037409238|139|通用浏览器第3分片|
|P1Z isolated real-entry acceptance|149043959475|2|另执行独立 real-product-workbench 脚本，附加两个 Playwright 测试|

总计 583 次 Playwright 通过（147+146+148+139+1+2）；通用三分片 433 次。这里是执行计数，不是 583 项不同产品能力，不包含脚本自身 steps 当成用例数。既有 CI 应保留。三个分片诊断手工标注失败的 step 为 skipped，是条件性失败诊断而非已证实跳过产品验收。三个行菜单 trace 仍被归档；读取其中 `0-trace.trace` 未发现 `error` 字段的事件，`test.trace` 有中间轮询断言不满足，后续运行完成；结合 Job 139 passed，不得将轮询错误或 Trace 存在认定为失败用例。

## R19.2 业务 CI 产物全目录核对与实际读取（A）

|artifact id|文件|实际内容|检查方式|
|---|---|---|---|
|16388252308|R18-vue-catalog-preview.zip|47 PNG、103 JS、43 CSS、4 JSON、1 HTML|R18 接触表；R19 确认构建产物可提取；未运行浏览器成功|
|16387504507|R19-shard1.zip|19 PNG + 2 JSON|逐张接触表、尺寸读取、性能 JSON|
|16387918315|R19-shard2.zip|2 JSON|实际数值与口径|
|16387384535|R19-shard3.zip|3 个 trace.zip|读取两类 trace 事件、最后操作及错误字段；不是完整录像回放|
|16387074676|R19-workbench.zip|6 PNG + 1 JSON + 1 server.log|接触表、布局及业务回执；server.log 未逐行穷举|
|16388141045|R19-perf.zip|1 JSON|实际值与 scope|
|16386732287|browser-fonts|字体归档|只核对元数据，不属于业务截图/结果，不下载|

新读 25 张 PNG，累计 72 张（按归档文件数，不保证不同页面或不同像素）。R19 新截图完整清册见本文附录 A。以下证据均是同一提交 CI 隔离环境生成，不能将模拟图片/任务状态当生产现场。设计建议不要求放大所有字体/组件、不要求所有页面做成卡片。截图基准应明确 `sha/front/route/scenario/viewport/dpr/font/fixture/mode`。

### R19.2.1 性能与覆盖率，不允许伪造生产结论

|记录|原始数值|审计判断|
|---|---|---|
|native-vue-performance.json|1280×720；first_card_ms=713；expand_ms=481；DOM cards=10；API=5；资源=18|scope 明确 MOCK_BROWSER。不是实际生产 110 算法/1100 版本压测，也不是旧版相同条件对照|
|frontend-startup-profile.json|3 次冷启动 500.2/406.2/394.2ms；2 次保留缓存 156.8/123.8ms；混合中位数 394.2ms|冷/热必须分别报告；五个样本不构成生产 P95。旧版冷启动 fixture 尚能较快加载，不以 JS 体积直接判定用户体验差|
|frontend-script-coverage.json|旧版 app.js 1,353,642 UTF-16 字符，启动使用 86,438 字符，约 6.4%；main.mjs 63.6%|覆盖率是精确 JS 函数区间字符覆盖，不是实际传输字节或运行时长。说明有按需拆分空间，不授权删除未覆盖代码|
|frontend-startup-profile 首个冷启动|117 script resources；传输 3,611,891 bytes；app.js 传输 1,458,251 bytes|与 Vue 的 18 resources 不同场景、不同统计对象，不能直接比较快慢；按相同素材/算法/后端/网络测定|
|report-first-paint-fixture-measurements.json|500 epoch，20 次；DOM P50 6.0ms/P95 7.5ms；paint P50 49.5ms/P95 63.7ms|已延迟图表/技术详情的 fixture 首屏证据，不是完整训练报告完成时间|
|algorithm-report-paint-fixture-measurements.json|40 个版本，20 次；DOM P50 4.7/P95 6.3ms；paint P50 48.8/P95 73.1ms|版本行延迟呈现的 fixture；应另验点击后真实图表和数据是否完整|

性能保留门：先呈现业务可用首屏，列表不得等待全项目昂贵统计；轮询不得导致重绘选择丢失；大数据通过正式分页/冻结/引用。实测矩阵至少包括 217,130 素材、110 算法、1100 版本、1000 历史任务目标规模，20k/30k 冻结选择；基于受控临时环境，不直接使用生产做破坏性压测。不可将上述 fixture 数值作为生产 SLA，或用首屏 skeleton 冒充数据可操作。

### R19.2.2 真实工作台回执的范围

`receipt.json` 精确 SHA 匹配；`scope` 为真实临时 index/auth/navigation/GET task/report API，使用合成保存记录，不执行训练、推理、GT/config 写或生产。`writes=[]`、`errors=[]`。两轮五个视图切换分别仅有一个挂载 app；1920/1600/1440/1366/1024/768 六宽度 `document` 均等于窗口宽度、`viewClient==viewScroll`，每个 `apps=1`；这证明在该试点工作台场景中没有外层横向溢出/重复 Vue 挂载，不能扩展至所有弹窗。7 个 steps 证明真实登录、两个限制 limit=5 的任务 GET、报告身份/回退、原导航、Annotorious 入口、切换销毁、退出试点。`vue_workbench=1` 是旧版宿主的 opt-in 工作台，不是独立 SPA 已全面通过。工作台请求写入数为零是此验收的设计，不是业务写能力证据。

## R19.3 14 个额外真实入口脚本、辅助层及 CI 接线（S/L）

R18 的 164 个 `.spec` 清册不包含这些 `.acceptance.mjs`；本轮补齐。下表的“证明范围”指源码设计的验收目标，除 P1Z 实际同 SHA 脚本回执外，不宣称本次所有脚本已执行。

|脚本（frontend/tests/）|真实或模拟边界|不能据此认定|
|---|---|---|
|real-entry.acceptance.mjs|真实登录/厂商芯片 CRUD、丢回执恢复、节点只读入口|所有母模型可装、实际 SDK 执行|
|real-training-create.acceptance.mjs:12–15,36–42|真实选材/冻结/正式 GT/草稿/标签；train/start 中止，资源及回执合成|实际创建训练、真实 PREPARE/Worker/权重迁移|
|real-resource-configuration.acceptance.mjs|真实临时登录、节点心跳、配置导航；无配置写、探测|各配置保存/凭据/真实探测完成|
|real-ai-workflow.acceptance.mjs:21–37|真实 SQLite/GT/本地 JPEG，批量入库/丢回执恢复/歧义处理；无模型执行|真实 AI 推理与多端全链路|
|real-product-workbench.acceptance.mjs:9–35|本轮有实际 receipt；旧宿主试点、GET、挂载/尺寸/返回|独立 Vue 所有页面和写入|
|real-ai-create.acceptance.mjs:12–13,27|真实选材引用/摘要，模型与回执合成、create 中止、inference0/GT0|真实 AI 创建任务及推理|
|real-ai-review.acceptance.mjs|真实 index/auth/API/离线标注插件，合成 CandidateStore 与 JPEG，无执行器|真实预测来源和模型执行|
|real-conversion-create.acceptance.mjs:17–27,43|真实历史和源版本；SDK/resolve/lookup 合成，创建中止、执行零|真实转换/PT→BM1688/RKNN/OM/TensorRT|
|real-core-productization.acceptance.mjs|真实算法 CRUD/任务游标/报告，隔离 SQLite/ArtifactStore，合成终态记录|GPU 训练和转换执行|
|real-material-import.acceptance.mjs:9–10,28|真实 Uppy 图片上传1次；ZIP 仅 UI，未上传/解析/标注|ZIP 全业务完成|
|real-material-productization.acceptance.mjs|真实素材125/GT/冻结选材、截取原提交，合成夹具，无执行器|实际训练及真实大规模选材性能|
|real-model-browse.acceptance.mjs|真实 SQL/模型版本22、历史25、返回页保持、脱敏、读为主|模型真实下载/安装/发布|
|real-model-delivery.acceptance.mjs:15–31|模拟外部平台/OSS配置与状态，发布中止、禁止其他写|真实新畅联通知、上传、正式发布|
|real-report-detail.acceptance.mjs:21|真实 v44/SQLite/ArtifactStore，合成训练历史；该夹具没有正式独立评测冻结样本|真实 PR/混淆矩阵/FPFN 及多模型同源比较|

CI `.github/workflows/frontend-runtime-stabilization.yml:493–501,552–580,638–654` 明确执行 `npm run test:browser`、`real-product-workbench.acceptance.mjs`、专项审核 spec 与 3 个通用分片。未在此 workflow 找到其余 13 份脚本的直接调用；不宣称其它 workflow 或历史执行未调用。`frontend/playwright.config.ts:2–4` 使用临时静态 HTTP server；`playwright.config.mjs:5–22` 用临时测试后端；独立 auth config 特定登录测试。`frontend/tests/fixture.ts:2–5` 明确 HTTP 数据是 synthetic、无 FastAPI/SDK/业务数据库；`ux-sample-evidence.ts:4–12` 仅按 1280×720、1440×900、1920×1080 捕获，不作比较，且依赖环境变量。根与 frontend 两个 package.json 未声明专门 axe 检测依赖；不能据此否定其他自定义可访问性检查。R18 未见164份 spec 直接 `toHaveScreenshot`/`toMatchAriaSnapshot` 的结论经这两个辅助层反查仍成立（不声称全仓所有辅助工具均无等价比较）。

## R19.4 当前业务缺陷深入复核（新增或证据增强）

下列代码链接统一固定 SHA：`https://github.com/jorsamj/aixunlianpingtai/blob/beb727f4a404fcd44978af5b064f89c2e83f9fdc/` + 路径 + `#L行号`。X 反例见 `r19-isolated-repros.json`。等级为建议，涉及并发/权限的仍需正式环境证明。

|ID|等级与证据|定位与现象|必须整改/验收|
|---|---|---|---|
|R19-M01|P1，S+X，新证据|MotherModelScan.vue:77–106,125,256–258：勾选A后确认，追加B，confirmed不复位。隔离执行 selected=[a,b]、confirmed=true|确认绑定冻结候选身份及查询条件；任何追加、排除恢复、跨页全选都使原确认失效，重新展示精确数量及类型。测试 A→确认→B→登记不得用旧确认。|
|R19-M02|P1，S，新证据|同组件:96–100 selectPage 同样不使归属确认失效；旧版 resource-discovery.js:693–705 批量选择会清确认，但:684–690 单行修改不清|两端使用同一确认语义；旧版也不豁免。后端继续对文件、公共资格和归属复核。|
|R19-M03|P1，S，新证据|MotherModelScan.vue:50–51,131–149 登记幂等键与请求指纹仅内存保留，只有已收到 task_id 才写 sessionStorage|若正式受理成功后丢响应并刷新，恢复操作身份而非生成新 key；同 key 不同 payload 后端 409 保持。|
|R19-M04|P1/R，S，新证据|MotherModelScan.vue:29–46,146,178 全局固定 sessionStorage key；不是按账号或操作权限命名|全局系统资产允许跨项目管理，不应误称跨项目越权；测试同 Tab 切账号/退出重登/权限变化后不会显示不属于当前授权的任务或操作回执；服务端权限仍是权威。|
|R19-M05|P1/R，S，增强 R13|MotherModelScan.vue:60–74,247–258；runtime_catalog_service.py:445–469,512–518：过滤全选由提交时服务端重新组装，限制 1–64；当前页面只显示排除数，未精确确认选择数及实际提交集合|64/65/筛选变化/候选已登记/并发确认；服务端冻结实际成员后展示明细，超限在 UI 提前分批但不可绕开正式准入。|
|R19-M06|P1，S+X，新证据|TrainingEnvironments.vue:69–81 安装成功提示未检查 result.ok/task_id/status；HTTP2xx `{ok:false}` 隔离表达式生成 `安装任务已提交：undefined（undefined）`|统一安装受理回执 validator；缺字段、ok=false、错资产/错节点、超时均不显示提交成功，回查正式任务。|
|R19-M07|P1，S，新证据|TrainingEnvironments.vue:84–95 取消响应不检查 `ok/task_id/status` 就称已请求取消；后端 service:595–605 已终态时返回真实终态|区分已终态/已受理取消/取消中/结果未知；必须展示任务同身份实际状态，不重复取消。|
|R19-M08|P1，S+X，新证据|TrainingEnvironments.vue:139–158 下一页先修改 cursor 栈，成功才修正；失败后再点，cursor2 重复；隔离复现 `['','cursor2','cursor2']`|请求游标与已提交页游标分离；只在成功更新页栈，失败保留原列表、原游标、重试目标；测试 next/prev/刷新/重复点击。|
|R19-M09|P1/R，S，新证据|同组件:60–76,297–299 安装选中 asset/node 仅检查非空，候选刷新后未在 handler 核对所选仍在最新集合|若资产失效、节点离线而还有其他可用候选，清除失效值并显示原因；后端仍阻止不合规目标，不能宣称绕过。|
|R19-M10|P1，S，复核旧风险|TrainingEnvironments.vue:22–25,185–203,266–273；服务端 runtime_catalog_service.py:327,355,634–705 已有公共资格，上传前端未消费 pending_public/public_mother_detail；页面也无重核入口|独立展示安全、公共资格、用途、本地与节点、来源、类ID。先核资格再核训练用途；不能以文件名或单一 trainable 字段覆盖全部状态。|
|R19-M11|P1，S，增强 R13|TrainingEnvironments.vue:35–36,304–309 后端返回 progress/finished_at/verified_sha256，前端有回执短摘要但未呈现 progress/结束时间|0%、35%、100% 但未核验、成功同代核验、取消和失败；进度不能代替结果回执。|
|R19-M12|P0候选，S/R，延续 R13 E06|runtime_catalog_service.py:552–570 活动安装任务去重扫描最多100条；该函数未见围绕查重和创建的同身份原子锁|隔离真实 repository 同 asset+node 两并发、活动任务超过100/历史任务占首100；无重复任务或有明确同身份幂等协议；不能把风险称成已发生重复。|
|R19-M13|P1/R，S，新证据|MotherModelScan.vue:114–118 读取到 result 即清 registrationRequest，未校验是否终态；失败/部分成功需正式回执与可重试项|保留原操作 key 至正式终态，失败重试不得重新扫全量或登记已完成项；模拟部分成功和未知结果。|
|R19-T01|P0候选，S+X，增强 R11|TrainingPresets.vue:41,79 初始 draft={modes:{}}，模板直接访问 draft.modes[row.key][stage.key][field.key]；独立表达式 TypeError|loading/empty/error guard 或完整初始化，慢请求/404/坏 schema 下浏览器无 pageerror，禁止空模板写入。现有 CI 通过，不代表本轮已复现浏览器崩溃。|
|R19-T02|P1，S+X，增强 R11|TrainingPresets.vue:43,95,98 精度0配0.5、精度3配0.0005；JS toFixed 反例为1与0.001|实际 Element Plus 版本输入、步进、blur、保存PUT、刷新、训练创建冻结、0不限全部等值验证。toFixed 算术不是组件实际运行结果。|
|R19-T03|P1/R，S，延续 TP07|TrainingPresets.vue:22–26,107–121 刷新无丢弃确认覆盖 draft，恢复默认无 saving 限制|编辑→刷新/切页/恢复默认，提供保留/放弃；保存中禁用可能破坏草稿的操作。|
|R19-T04|P1/R，S，新证据|TrainingPresets.vue:107–138 读写无请求代次/取消，保存同时刷新可出现旧读取覆盖新保存或局部草稿变化被覆盖|两个请求乱序测试；读保存 revision 绑定，关闭页面不写陈旧结果；回执必须含合法完整 config。|
|R19-T05|P1，S，重确认 R15/R16|ModelTransferPlan.vue:98–149，watch 先清 preview，load 比较依赖 preview；280ms 防抖前不递增 requestId|以来源 key 和请求代次独立存储，切换瞬间使请求失效，清映射与计划一致；A慢→B快/清空/B换回A测试。|
|R19-T06|P1，S，重确认 R15/R16|training_transfer_api.py:34–90,121–140 未完整接收/透传 advanced_label_config、pretrained，客户端 ModelTransferPlan.vue:113 会发送|真实服务端预览与正式创建使用同一规范化合同；不以 mocked transfer-plan 成功代替实测。|
|R19-N01|P0候选，S，重确认 R16|PublicNegativePool.vue:98–139 在 accept 身份通过后直接 journal(null)，未检查 gt_conversion_status；HTTP400/409等直接清 journal|先确认完成/待继续/未知；pending 不清回执，提供继续/查询；确认 GT revision 与请求包一致，防重放清新GT。|
|R19-E01|P0候选，S，重确认 R16|mother_model_evaluation_api.py:309–316 预览 FileResponse 当前路径|正式推理图片与浏览器原图必须同摘要/尺寸；替换后提示失效而不是在错图绘旧框。|
|R19-E02|P1，S，重确认 R16|mother_model_evaluation_api.py:619,719,895,1129 四接口延期；static/modules/mother-model-evaluation.js:265,988 仍能触发确认无目标|恢复前整组写入只读，恢复后完整GT/复核/指标/重试事务验收；不得把 409 关闭算功能完成。|
|R19-E03|P1，S，重确认 R16|static/modules/mother-model-evaluation.js:453–455 limit30 固定历史|全量分页/搜索，31/100批次回归；新增/刷新保留当前批次和模型。|

R19-M01 至 M13 有新增证据或对旧问题的进一步限定，不等于全部是此前不存在的缺陷。其余跨表状态统一参照 R16–R18，避免同一根因复制出多个开发任务。

## R19.5 实际截图视觉评审：AI 创建、审核及试点统一工作台（A）

证据来源为 artifact 16387504507（19张）与16387074676（6张）。所有新增截图已按尺寸及接触表观察，非全部像素级原尺寸审查。以下记录是观察/建议，不把模拟数据的语义异常当产品误报。

|编号|截图与实际观察|优化要求、验收方式|
|---|---|---|
|V01|`ai-review-1366x768-scrolled.png`：底部批量工具及右检查器可见，最后一列与检查器相邻|保留底部正式操作可达；在满页、检查器开合、窄宽下不得遮住最后列，实际点击每项并核回执|
|V02|`ai-inline-review-1920x1080/1440x900/1366x768.png`：大画布、左队列、右检查器结构成熟|保留沉浸式工作台，画布按可视区域 fit/contain，标注框坐标不得漂移；工具条不要重新拆成多个弹窗|
|V03|上述内联编辑不同尺寸中右检查器较宽，单框时空间空白|检查器可折叠及适应业务密度；保证 20 个框/长类别及滚动可见，不能因空白而删除功能|
|V04|`ai-review-1366x768/1440x900/1920x1080.png` 仅两张候选，页面其余空白|此为空少量 fixture，不认定布局在满页也浪费；需正常 24/48 张和 0 张分别验收，保证缩略图密度、页脚操作不遮挡|
|V05|AI 审核选择/预测框有明确色标|保留预测与正式GT不同视觉语义；误报/漏报/待审核/已入库用文字+颜色，而非仅色差|
|V06|`ai-create-1366x768.png` 实际1280×720|修正 test:103 命名，截图前设置并断言 viewport，附 PNG 元数据|
|V07|`ai-create-prompt-1366x768.png` 实际1280×720|同 test:116；不使用该证据冒称1366宽度已验收|
|V08|AI 创建初始窗口为大尺寸居中弹窗、背景有清晰毛玻璃|保留原弹层形式；Vue原生页面可采用同一流程和业务分组，不能把用户强制赶到旧端才能创建|
|V09|AI创建过滤及Prompt场景底部出现空浅红横条（接触表可见）|检查未渲染正文的错误容器与占位；无错误则隐藏，真错误显示原因/重试及关联字段，实际样式需浏览器确认|
|V10|`ai-create-filtered-1366/1440/1920` 选材卡片使用空白缩略图（fixture），已选摘要在右侧|正常素材必须具备真实缩略图及坏图占位；长文件名悬浮，冻结与排除在页脚显示全局精确数|
|V11|`ai-create-before-confirmation-1366x768.png`：滚动后 Prompt、单图试标注、选材交叠于窗口底部附近|固定提交条要给滚动内容预留 bottom padding，最后一行能滚出且接收点击；不要只以 footer 可见证明全部内容可达|
|V12|`ai-create-confirmation-*`：提交前预览卡显示模型/类别/范围/置信度|保留结构及业务证据，减少过大留白，确保摘要来自同一冻结请求；提交失败回到原选择而非清空|
|V13|`ai-create-mobile-390x844.png`：单列模型与标签，底部操作可见|390 仅此一场景；不推导全移动端支持。至少验证横屏、键盘弹出、底部安全区、可关闭、无不可滚区域|
|V14|旧版 AI 创建主按钮蓝紫，与独立 Vue `#2563eb` 不完全相同|统一主色 token/焦点/选中/禁用；基于旧版真实产品视觉确认最终色值，非机械替换整站颜色|
|V15|统一工作台 1920/1600 采用多列开始工作卡片，近期任务显示在下方|作为工作台入口适量卡片合理；不要将算法资产列表、任务列表也改为卡片；任务状态与真实后端对应|
|V16|统一工作台 1366/1440 三列，最后一张独占行，近期任务需要滚动|考虑将7个入口按业务组、固定紧凑网格、保留清楚任务区；不得以全屏截图裁剪误称任务不可访问|
|V17|统一工作台 1024 两列，旧宿主侧栏仍占244px；768 已隐藏侧栏为折叠菜单|旧版/新版在窄窗口使用一致、可预测的导航，避免新版横向条与旧版侧滑完全不同；保留宽度行为验证|
|V18|统一工作台各宽度都显示裸项目 ID（合成数据）|主区展示项目名称，ID 放技术详情/复制；不删除正式 ID。真实长名称与特殊字符验收|
|V19|试点侧栏保留“Vue…（试点）”及“返回完整管理”|这是试点形态，不是生产导航设计。正式双端交付应去掉临时试点措辞，但不能提前移除有效旧版入口|
|V20|统一工作台回执六宽度 document无横溢出|认可此处验收，补表格内部滚动、焦点被遮挡、200%浏览器缩放、长文案；不能凭外层宽度认定所有控件正常|

设计约束：毛玻璃主要用于顶栏、弹窗遮罩、悬浮工具条及必要浮层，不是所有背景。浅色文字按实际背景校验普通文本4.5:1；画布暗背景允许独立色系。优先统一设计 Token、基础 button/input/select/overlay/table，再按业务专用样式覆盖。不要为追求像素一致而保留旧版明显错误，也不要用“更现代”替代功能需求。旧端、独立 SPA 和内嵌端分别保留正确交互，统一视觉语言而非强制所有页面同尺寸。

## R19.6 可执行全站逐域验收门（P，未执行，非通过率）

下面是固定编号的执行清单，每一格为一个验收场景组，不是新增缺陷。每组必须在适用的旧 `/`、独立 `/app/`、嵌入入口分别留证据；不存在/不适用必须写原因及 Owner，而不是默认通过。证据至少：实际可到达 URL/按钮、操作前状态、HTTP方法及业务身份（脱敏）、操作后正式读回、截图/录像或 Trace、失败/恢复及 console。真实后台写路径须使用隔离数据；生产只读，不做真实发布、删除、训练或凭据测试。不要通过删除按钮、强制点击、mock 掩盖后端拒绝、改测试预期、扩大 skip 来达到通过。

|域ID/模块|01 正常业务链路|02 控件与视觉|03 边界/异常|04 正式身份与恢复|
|---|---|---|---|---|
|G01 登录/项目|登录、登出、无项目、新旧入口互通、刷新|项目下拉长名、折叠菜单、顶栏毛玻璃、权限文字|401 JSON/HTML/空体、403、会话过期、项目被移除|A→B项目、账号更换、返回路由，旧草稿不能污染新身份|
|G02 总览|项目统计、任务列表、图表钻取、导航|KPI层级、图表图例、日期筛选、加载 skeleton|零/缺失/异常统计、慢接口、分页|同项目口径、真实状态、切项目/取消旧读|
|G03 算法库|新增/编辑、标签、版本展开/报告/下载/回退|紧凑行、固定动作、长版本名、菜单、确认抽屉|删除有引用、无正式版、失效PT、重复版本|正式版本 ID、回退/发布联动、退役权限、未知回执|
|G04 母模型资产|上传/重复内容/扫描/登记/校验/资格重核/算法归属|资产列表+详情、中文上传、安全/公共资格分离、类ID|不可信PT、同名不同摘要、历史摘要缺失、未联网|文件摘要、算法作用域、授权确认、操作编号及恢复|
|G05 母模型评测|独立上传、多个模型/尺寸、完整浏览、导出、GT、复核、报告/重试|同图同步、置信度/NMS、缩放、工作台全屏、只读状态|125/500图、无框、全失败/部分、30+批、取消、丢响应|冻结图片/权重/GT/结果摘要、跨项目防污染、可比较指标|
|G06 素材库|图片/文件夹/搜索/归集、选中、删除/恢复|真实图库、列表/网格、长名、图片坏图、批量条|空/慢/错误/20001选择、翻页乱序|正式成员、素材摘要、删除回执与引用保护|
|G07 负样本|项目公共池、分类、加入移出、批量|分类多选、跨页排除/恢复、GT冲突确认|正式GT存在/变化、部分完成、64或大批量边界|GT历史、冻结确认、pending/completed、同ID重放、Train-only|
|G08 图片/ZIP|普通图片、正负ZIP、独立评测用途、文件夹、稍后处理|上传进度、文件清单、分组、取消/详情|无标注ZIP、同名、损坏、部分失败、刷新|正式用途/版本、合法正负分配、幂等回执、无默认GT造假|
|G09 视频切帧|三种切帧模式、任务、暂存帧、归集|视频原图、时间参数、缩略图/详情|视频异常、0帧、取消、重复归集|真实帧时间与任务 ID、入库回执及恢复|
|G10 人工标注|队列、画框、标签、移动/删除/保存|大画布、缩放旋转、快捷键、边界、右检查器|零框确认、长类名、坏图、离开未保存、并发|正式 GT revision、同图同摘要、旧提交未知后读回|
|G11 AI预标注|选模型/Prompt/类别/素材、试标注、正式任务|旧版毛玻璃大窗/原生工作台统一、选材精确数|模型停用、20k冻结、部分失败、断网|正式任务身份、冻结引用、推理前不写GT、回执重放|
|G12 AI审核|多类、批量入库、歧义、转移、编辑|图库+检查器+工作台、页脚、框色、键盘|拒绝旧候选、GT变更、跳页、坏图、双窗口|候选证据、GT revision、冻结批量、同请求恢复|
|G13 AI模型/Prompt|创建、测试、停用、凭据、模板CRUD|编辑内联诊断、长Prompt、搜索下拉、敏感字段遮罩|权限/无凭据/失败、超时、未保存|凭据不泄露，测试绑定正式配置，保存回执读回|
|G14 标签|新增、别名、统一、审计/修复|统计维度、逐行入口、对比预览、选择框|中英文/大小写、分隔符、重复、引用中禁删|稳定 class_id、正式GT/版本引用、统一后回执|
|G15 首次训练|无版本公共及算法专属准入、模式、参数、选材、创建|单一基座选择、初始化计划、高级标签、摘要|0时长、0.5h、0.0005、80→2类、同数量不同语义|PT/类别/plan/冻结引用与正式任务一致、恢复未知提交|
|G16 迭代训练|正式有效版本继承、历史Train、增类、参数|只读基座卡、技术详情折叠、历史素材工作台|无有效版本、下载失败、历史文件变更、版本回退|继承版本/权重ID、历史成员身份、旧Train终身排除Test|
|G17 训练任务|创建后状态/日志/暂停/停止/删除、报告|进度、剩余时间、部分成功、取消中|0%、恢复、错误、超时、任务重入|正式任务代次、初始化执行回执、有效PT、取消及失败原因|
|G18 训练报告|历史图表、Val/Test、分类指标、模型产物|图表/图例/Tooltip、错误样本、长报告滚动|无指标、缺数据、部分评测、0样本|报告绑定任务/版本/样本身份，冻结评测证据真实|
|G19 独立算法评测|冻结Test、创建、浏览FPFN、复核、报告比较|同图原图+GT/预测、筛选、跨页、指标说明|旧Train、负样本、无GT、缺类、130张跨页|终身排除、Test不可用于训练/GT反馈、正式结果证据|
|G20 在线反馈|确认误报/漏报、难样本、合法入库|图片/模型/来源、复核与确认、批量反馈|并发、陈旧GT、无证据、冻结Test反馈|任务证据/GT原始revision、部分完成恢复、保护评测样本|
|G21 模型转换|选择正式PT/芯片/精度/输入、任务、数值/实机验证、下载|模型源卡、状态层级、日志、验证回执|SDK不存在、源PT失效、FP16/INT8、错误色序、部分成功|源摘要、产物摘要、CSC执行证据、正式登记、实机状态不造假|
|G22 新畅联/交付|同步、映射、登记、PT下载、转换记录、发布/回退/迁移|产品/版本/权重/转换分层、操作确认、对账表|凭据/网络失败、重复请求、未核验、远端不一致|产品/版本/权重ID和本地来源、回执读回、禁止无产物发布|
|G23 存储|存储源、扫描、导入、引用、连接、删除|分区列表、配置编辑、引用详情、敏感字段|离线/权限/路径失效、引用中、部分失败|对象身份、摘要、删除保护、未知回执与真实对账|
|G24 服务节点|在线/离线/探测、能力、任务调度、母模型安装|资源卡+表、节点搜索、进度、禁用原因|节点离线/无能力/重复安装、超100任务/中断|节点ID、lease/代次、安装同代回执、母模型作用域|

每域 4 个场景组，合计 96 组执行要求，不是96个已执行用例。组内可以拆为多个独立真实测试，至少覆盖正常/空/加载/失败、部分成功、并发/取消、刷新及网络结果未知。具体控件不适用则写明。每组的证据等级必须独立标识：mock UI、真实临时后端、真实 Worker/硬件、生产只读，不能跨级冒充。

### R19.6.1 统一视觉/交互验收基准

- 宽度：主工作台 1366×768、1440×900、1920×1080，1024/768 验证窄窗口、长文案及必要横向滚动；390 仅针对支持的入口，不要求所有专业工作台手机端同完整桌面密度。浏览器缩放100%/125%/200%及中文字体固定，记录实际 viewport 与 PNG 尺寸。不得用 1280 图冒充 1366 图。
- 正常、加载、空、错误、禁用、部分成功、长文本/满页/跨页、开启详情和二级弹窗均有实际截图与交互证据。视觉基准从旧端成熟状态及批准优化设计建立；禁止盲目生成/覆盖基准。截图保存与截图断言不同。
- 使用 Playwright 的 `toHaveScreenshot` 或等价受控像素对照；固定可变数据并允许必要区域 mask，但不能 mask 整个业务操作区。ARIA 快照/axe 可辅助，不能代替实际键盘与功能检查。官方参考：[Playwright visual comparisons](https://playwright.dev/docs/test-snapshots)、[accessibility testing](https://playwright.dev/docs/accessibility-testing)、[ARIA modal dialog](https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/)。
- 每类弹窗：Tab/Shift+Tab 焦点限制、ESC只关闭最上层、关闭恢复触发焦点、背景不可误点、滚动独立、提交中保护、动态浮层层级、贴边长内容、关闭后旧响应不得污染新弹窗。普通确认可用 420–560px 建议值，专业工作台尺寸按内容，不强制统一。背景毛玻璃保留并考虑不支持时可读的实色降级。
- 每个控件实际验证 default/hover/focus/active/disabled/loading/error 适用态。下拉必须真实点击和键盘；正常路径禁止 force 绕过遮挡。负向测试强制点击 disabled 证明不发请求可保留（明确标注）。按钮和状态不能只靠颜色。图像坐标真实原图、缩放、裁剪、EXIF、显示与模型同样本。
- 性能：正常工作台进入后尽快可操作，禁止无限轮询、重复请求、整表重绘丢选择。区分冷/热、HTTP/DOM/paint/真实可操作时间，数据到达后不能永远占位。真实规模用正式分页/freeze；避免为了美化重写所有状态 Owner。

## R19.7 当前优先整改与终审判断

1. 先收敛 P0 候选：母模型预览图片/结果证据、GT/负样本恢复、历史 Train 身份、母模型候选与初始化合同、安装去重并发、训练策略加载保护（复现后定级）。不放宽安全或测试隔离红线。
2. 恢复/接通被延期的母模型四项功能，或由用户明确决定是否延期；任何关闭功能不能计作完成。旧版、独立 Vue 和嵌入组件统一正式后端合同、回执恢复及权限语义。
3. 母模型资产、扫描、资格、节点分发、评测和训练创建优先完成所有合法场景；用户此前明确无正式版的新畅联算法允许公共母模型、也需保留合法专属 PT 登记/选择；已有正式版本必须继承。当前代码合同冲突需统一，不能由开发自行删除专属权重能力。
4. 对24域按96场景组建实际执行回执；视觉整改采取局部合理优化，保留旧版成熟布局、控件、弹层、毛玻璃和操作路径；不要先全局换皮。全量UI验收必须能追溯到实际控件，而不是继续单纯增加文字。
5. 最终 Release gate：精确 SHA 的 CI无红，未授权延期=0，P0=0，关键P1=0（其余用户明确豁免），真实业务回执无未知未解释，双端所有适用场景有独立证据，视觉基准获认可，真实运行与生产安全部署另行确认。当前不满足，不建议宣布完整验收。

本轮实际完成的是归档、源码、执行日志和隔离表达式评测。没有取得新本地浏览器成功运行；没有完成双端同数据逐控件实测、生产、GPU、实机转换/发布及真实数据库故障注入。不以 96 场景组、583 通过次数或 72 张截图冒充整站完成率。

## 附录 A — 本轮 25 张 CI PNG 实际尺寸清册

|归档|文件|实际像素|文件名尺寸匹配|
|---|---|---|---|
|R19-shard1.zip|ai-review-1366x768-scrolled.png|1366×768|是|
|R19-shard1.zip|ai-inline-review-1920x1080.png|1920×1080|是|
|R19-shard1.zip|ai-inline-review-1440x900.png|1440×900|是|
|R19-shard1.zip|ai-inline-review-1366x768.png|1366×768|是|
|R19-shard1.zip|ai-review-1366x768.png|1366×768|是|
|R19-shard1.zip|ai-review-1440x900.png|1440×900|是|
|R19-shard1.zip|ai-review-1920x1080.png|1920×1080|是|
|R19-shard1.zip|ai-create-1366x768.png|1280×720|否，证据命名错误|
|R19-shard1.zip|ai-create-prompt-1366x768.png|1280×720|否，证据命名错误|
|R19-shard1.zip|ai-create-filtered-1366x768.png|1366×768|是|
|R19-shard1.zip|ai-create-filtered-1440x900.png|1440×900|是|
|R19-shard1.zip|ai-create-filtered-1920x1080.png|1920×1080|是|
|R19-shard1.zip|ai-create-before-confirmation-1366x768.png|1366×768|是|
|R19-shard1.zip|ai-create-before-confirmation-1440x900.png|1440×900|是|
|R19-shard1.zip|ai-create-before-confirmation-1920x1080.png|1920×1080|是|
|R19-shard1.zip|ai-create-confirmation-1366x768.png|1366×768|是|
|R19-shard1.zip|ai-create-confirmation-1440x900.png|1440×900|是|
|R19-shard1.zip|ai-create-confirmation-1920x1080.png|1920×1080|是|
|R19-shard1.zip|ai-create-mobile-390x844.png|390×844|是|
|R19-workbench.zip|workbench-1024.png|1024×900|无完整尺寸命名|
|R19-workbench.zip|workbench-1366.png|1366×768|无完整尺寸命名|
|R19-workbench.zip|workbench-1440.png|1440×900|无完整尺寸命名|
|R19-workbench.zip|workbench-1600.png|1600×1000|无完整尺寸命名|
|R19-workbench.zip|workbench-1920.png|1920×1080|无完整尺寸命名|
|R19-workbench.zip|workbench-768.png|768×1024|无完整尺寸命名|

## 附录 B — 隔离反例原始回执及本地浏览器尝试

```json
[
  {
    "case": "SCAN_CONFIRM_EXPANDS",
    "selected": [
      "a",
      "b"
    ],
    "confirmed": true,
    "expected": "confirmation reset for changed member set"
  },
  {
    "case": "INSTALL_MALFORMED_RECEIPT",
    "result": {
      "ok": false
    },
    "notice": "安装任务已提交：undefined（undefined）",
    "expected": "unknown/rejected, no success notice"
  },
  {
    "case": "INSTALL_CURSOR_FAIL_RETRY",
    "cursors": [
      "",
      "cursor2",
      "cursor2"
    ],
    "expected": "unchanged committed cursor until successful read"
  },
  {
    "case": "PRESET_INITIAL_EXPR",
    "error": "TypeError: Cannot read properties of undefined (reading 'first')",
    "expected": "loading guard or fully initialized modes"
  },
  {
    "case": "PRESET_DECLARED_PRECISION",
    "time": {
      "value": 0.5,
      "precision": 0,
      "display": "1"
    },
    "weight_decay": {
      "value": 0.0005,
      "precision": 3,
      "display": "0.001"
    },
    "expected": "preserve actual precision; real input/PUT not tested"
  }
]

```

本地浏览器尝试（精确 CI bundle，mock HTTP，环境策略阻断；非产品失败）:

```json
[
  {
    "test": "preset_initial_mount",
    "error": "Page.goto: net::ERR_BLOCKED_BY_ADMINISTRATOR at http://127.0.0.1:33515/app/#/projects/p/training-presets\nCall log:\n  - navigating to \"http://127.0.0.1:33515/app/#/projects/p/training-presets\", waiting until \"load\"\n"
  },
  {
    "test": "preset_precision",
    "error": "Locator.wait_for: Timeout 4500ms exceeded.\nCall log:\n  - waiting for locator(\"[aria-label=\\\"完整训练 · 首次训练\\\"]\") to be visible\n"
  },
  {
    "test": "preset_refresh_discards",
    "error": "Locator.fill: Timeout 4500ms exceeded.\nCall log:\n  - waiting for locator(\"[aria-label=\\\"完整训练 · 首次训练\\\"]\").locator(\".preset-field\").filter(has_text=\"Epochs\").locator(\"input\")\n"
  },
  {
    "test": "env_qualification",
    "error": "Page.goto: net::ERR_BLOCKED_BY_ADMINISTRATOR at http://127.0.0.1:33515/app/#/projects/p/nodes/environments\nCall log:\n  - navigating to \"http://127.0.0.1:33515/app/#/projects/p/nodes/environments\", waiting until \"load\"\n"
  },
  {
    "test": "scan_confirmation_scope",
    "error": "Locator.click: Timeout 4500ms exceeded.\nCall log:\n  - waiting for get_by_role(\"button\", name=\"扫描授权目录\", exact=True)\n"
  },
  {
    "test": "install_malformed_receipt",
    "error": "Locator.click: Timeout 4500ms exceeded.\nCall log:\n  - waiting for locator(\".install-controls .el-select\").first\n"
  }
]
```

## 附录 C — 证据文件

- R19-perf.zip：417 bytes；SHA256 `452b4535bc317f0daae33feb042487cf276adf304b24a3de28583d1d41f77c73`。
- R19-shard1.zip：2,772,224 bytes；SHA256 `c2248e372a8c6e24608cae25a4a0fdad2e042741356e5790d528e33cd4a03415`。
- R19-shard2.zip：1,707 bytes；SHA256 `9f0d9d770fef604f602bb65619558d89170d0b020da3438e7ce319ca3352e4be`。
- R19-shard3.zip：10,295,410 bytes；SHA256 `71e5e234f8c83968b58a8e4be612d09dbea5f543a9cae0353bab2c38029e5e24`。
- R19-workbench.zip：960,879 bytes；SHA256 `61e5b0e1184db12f961a73f280f64cd9096b5938e7eaf2ce0c8916599cba24f4`。

来源：固定 GitHub SHA/Run 与本轮实际下载文件。R19 联系表（contact sheets）仅为 CI 图片缩放拼接，不是新执行截图。

---

# R20 — 跨模块业务链路、账号隔离、正式回执与交互一致性

审计日期：2026-12-10。远端 PR #18 Open Draft，HEAD `beb727f4a404fcd44978af5b064f89c2e83f9fdc`（本轮重新读取 PR，较 R19 无变化）。R19 的 23 SUCCESS、583 次 Playwright 通过属于该精确 SHA 的既有 CI 证据，本轮未重新运行全部 CI。R19 原文全部保留；本节新增的是当前证据及整改验收门，历史条目不能累加为未修复缺陷数量。

## 1. 证据分级

- S：固定 SHA 源码明确存在的行为或缺口；不代表生产事故。
- E：使用等价源码表达式、合成输入执行的隔离反例；不代表 Vue 浏览器运行或真实后端攻击复现。
- R：条件性风险，需真实临时后端、故障注入或浏览器验证。
- D：设计建议，非功能缺陷。
- P0候选：可能影响写入身份、任务重复、业务真实性或跨主体隔离；须结合实际服务合同验证严重度。P1：功能、恢复或主要交互；P2：视觉及辅助操作。不得因 P0 候选而绕过正式 Owner 或删除安全校验。

## 2. 新增有效缺陷与审计发现（23 项）

所有代码位置均指向上述固定 SHA，仓库根目录 `https://github.com/jorsamj/aixunlianpingtai/blob/beb727f4a404fcd44978af5b064f89c2e83f9fdc/`。不同代码层面的记录有因果关系，不应按独立缺陷简单相加。新增 7 个隔离反例的执行脚本及 JSON 一并交付。

| ID | 级别/证据 | 源码与当前行为 | 验收要求 |
|---|---|---|---|
| R20-H01 | P1/S+E | `frontend/src/app/http.ts:10–18` 先 response.json()，再检查 response.ok 和 401；HTML 401 会提前抛出 SyntaxError，httpStatus 丢失，当前封装不调用 login。会话 keepalive 另有保护，但不能代替本次请求语义。 | JSON/HTML/空 401 都保持状态和正确登录导航；仅本次请求内验证，不把 keepalive 的后续跳转算成修复。 |
| R20-H02 | P1/S+E | 同文件 15 行，对空 204 直接解析 JSON。是否有合法 204 业务端点未核实；对要求 JSON 的端点应返回明确的合同错误。 | 204、空 200、HTML 502、错误格式 JSON、网关文本、超时均有可识别语义；不得伪造成功数据。 |
| R20-H03 | P1/S | `http.ts:3–8` 仅提取顶层 code/error.code，对 detail 对象中的 code/message 没有完整适配；`training-api.ts:333–346` 单独处理 detail.code/message，证明两套错误解析不统一。 | 统一解析正式错误结构及 HTTP 状态；保留受理结果未知与确定拒绝的区别；敏感原始响应不得直接展示。 |
| R20-S01 | P0候选/S+E | `main.ts:18–20` 账号身份为 provider+username；`TrainingCreate.vue:17–25` 的训练草稿/union 仅以 username 为账号标识。不同 provider 同名账号生成相同键；实际双认证账号重名及后端权限约束尚待验证。 | 同浏览器先后登录同名不同 provider，训练草稿、Train/Test 引用、待确认回执不串用；后端仍严格执行权限。 |
| R20-S02 | P1/S+E | `TrainingCreate.vue:18–26` 来源草稿 scope 包含 actionId、candidateSetId，但不包含 versionId、evaluationId；当其他字段相同时两个不同来源版本/评测的存储键相同。 | 来源版本、评测、补充集、动作身份均纳入明确作用域；必要的兼容迁移需证明来源一致，不静默复用。 |
| R20-S03 | P0候选/S | `ConversionCreate.vue:23–42` 待核验转换只按 projectId 存储，无 actor；恢复可读取另一登录主体遗留的请求。并未证明可绕过服务端权限。 | 按 provider/主体、项目、业务类型隔离；先验证现会话，再允许核对或同 ID 重试；旧记录迁移需提示。 |
| R20-S04 | P1/S | `MotherModelScan.vue:29–46` 扫描、登记任务号使用全局 sessionStorage 键；业务资源本身为系统级，不能直接称跨项目越权，但新登录账号可能继续看到原任务状态。 | 根据系统资源权限及操作人定义恢复范围；换账号时不自动续接不属于自己的操作；管理员历史通过明确入口读取。 |
| R20-S05 | P1/R | `main.ts:21–33,77–83` 项目列表和 actor 初始化缓存，`static/auth-session.js:60–85` 更新独立的全局 session，已检查实现未看到同步刷新 Pinia actor/project list 的接线。 | 多标签页换账号、权限撤销、项目列表变化后，禁止继续发出旧上下文的写入；会话切换与路由数据必须重置。正式服务端必须继续强制权限。 |
| R20-C01 | P0候选/S+E | `ConversionCreate.vue:41,201–209` sessionStorage 写入失败被捕获并忽略，仍允许 POST；刷新后原请求号可能丢失。与 `training-api.ts:315–318` 和 `VideoTasks.vue:196` 先持久化再提交的策略不同。 | quota/private mode/存储拒绝时不发起未持久化 POST，或使用已证明可靠的等价恢复机制；恢复原请求并核验真实任务成员。 |
| R20-C02 | P0候选/S+E | `ConversionCreate.vue:213–227` 仅识别 CONVERSION_CREATE_IN_PROGRESS，其他任意 4xx 清除 pending，408/429 也会清除；不能由 HTTP 状态独自证明网关/中间层返回时服务端未提交。 | 对明确业务拒绝和结果未知做正式错误码合同；模拟 POST 已落库而网关丢失响应/408/429，保持原 ID；不要盲目重试新 ID。 |
| R20-C03 | P1/S | `ConversionCreate.vue:34–42` 读取损坏或不可读日志直接返回 null，与训练回执不可读时 fail-closed 不一致。 | 损坏日志禁止静默开启新转换；展示原请求待核验，提供服务端查询/人工处理入口；不得要求用户随意清空浏览器存储。 |
| R20-C04 | P1/R | `ConversionCreate.vue:229–265` 核验及重试路径只分别检查 verifying/retrying，组件未统一核验互斥；实际按钮禁用及事件时序仍须验证。 | 同时核验、重试、离开、切换版本；最多一条写入链路，旧结果不能清掉另一请求日志。 |
| R20-C05 | P1/S/R | `ConversionCreate.vue:143–184,278–283` 已有 signature、ticket、abort 保护，优于模型迁移预览；但 requiredReady 失效时 scheduleResolve 不立即 abort/invalidate 原 ticket，catch 只查 ticket 不查 signature，旧失败可能污染新表单。 | A请求延迟失败，用户清空/变更必填项；不得出现 A 的错误信息；下一次有效请求正常解析。 |
| R20-P01 | P0候选/S+E | `ExternalPublish.vue:71–87,95–126` 本地 pending 仅凭 attempts 增加、publication_key 匹配及终态解除；如果提交明确拒绝且 attempts 不增加，条件恒不满足。是否存在真实端点拒绝场景需 API 故障注入。 | 明确未受理、正在受理、已受理终态、未知分别处理；提供原请求查询或已证明安全的重试，不能只凭当前版本某次发布认定本次成功，也不能永久锁定。 |
| R20-P02 | P1/R | `ExternalPublish.vue:82–86` attempts 是版本级计数，不是客户端操作唯一 ID；其他浏览器操作同一版本可能满足解除条件。 | A提交未知，B更新同版本；以正式操作标识或明确同一幂等业务合同核对，不把 B 的新记录冒充 A 的回执。 |
| R20-P03 | P1/S | `ExternalPublish.vue:124–125` 损坏日志设 attempts=MAX_SAFE_INTEGER，页面只提供核对当前版本状态；在已检查逻辑内没有可靠解除入口。 | 无法恢复原日志时采用服务器权威操作记录或管理员受控核验，明确可否解锁；保留不确定状态。 |
| R20-P04 | P1/S | `ExternalPublish.vue:97` 与 `ConversionDetail.vue:141` 使用原生 window.confirm，无法呈现统一毛玻璃、完整源身份、影响范围及操作确认。 | 改成统一业务弹窗，保留原有确认、真实身份核验、按钮状态和幂等机制；Escape/焦点/嵌套弹窗通过。 |
| R20-F01 | P1/S | `TrainingPresets.vue:23–26,107–141` 刷新直接覆盖 draft，没有 dirty 确认；恢复默认按钮在 saving 时未明确禁用；已有 dirty 仅用于显示提示。 | 未保存修改后刷新、切项目、返回、退出均有保存/放弃/取消语义；保存中冻结读写，失败保留草稿。 |
| R20-F02 | P1/S | `TrainingPresets.vue` 未发现 route leave/beforeunload；`App.vue:66` 仅 immersive 时发送退出前事件，普通编辑页面没有同等出口保护。 | 通用编辑状态守卫覆盖普通和沉浸式页面；避免影响只读浏览与已持久化后台任务。 |
| R20-F03 | P1/S | `AiPromptSettings.vue:43–79` 保存只验证返回 id，未知响应后 run finally 解除 busy，无原请求确认入口；POST 与 PUT 不区分恢复合同。 | 新建、编辑、删除分别核对回执；响应丢失后只读回查，必要时保持原操作身份，避免重复新增。 |
| R20-F04 | P1/S | `LabelEditor.vue:8–35` unknown/pending 仅在内存，`Labels.vue:18,48–50` 有阻止离开，但用户刷新、强制退出后不证明原请求状态；未保存普通表单未纳入 blocked。 | 继续保留已存在回执保护；补足刷新后恢复、未保存内容提醒及正式操作身份；不能用字段相等冒充未知操作的严格身份。 |
| R20-F05 | P1/R | `StorageManagement.vue:150–174` 保存失败后仍 clearCredentials，需区分明确失败和未知受理；不应持久化明文凭据。 | 安全保留非敏感草稿；未知状态核对掩码和正式记录；重新输入敏感字段，不回显/缓存密钥。 |
| R20-F06 | P1/R | `AiConfiguration.vue:192–231` 保存未知有 modelWriteUnconfirmed 保护，但启停失败只提示刷新，未共享同等待核验锁；应区别幂等目标状态与未知操作。 | 启用/停用请求响应丢失后，核对该配置的目标状态和身份；禁止误将未知视为未生效。 |

## 3. 正向证据（保留，避免重复整改）

1. `App.vue:100` 通过 route.path / training-create fullPath 作为 RouterView key；已有页面重建边界，不能将所有跨项目读取都判为无隔离。
2. `main.ts:77–83` 拒绝当前缓存项目清单外的路由；不是服务端权限替代品。
3. `useReadScope.ts:6–14` 按 key abort、检查 alive 及 signal，并避免旧请求清除新 busy 状态；继续复用。
4. `Materials.vue:17–35` 使用 actorKey + projectId，恢复筛选范围时比对当前条件；可作为统一浏览器日志命名空间的参考。
5. `ConversionCreate.vue:158–184` 使用 signature、ticket、AbortController 校验预览成功响应；保留且补齐过期错误分支。
6. `api/conversion-jobs.ts:58–70` 已验证创建响应项目、source_id、request_id；不要删掉这一层。
7. `ConversionDetail.vue:153–222` 已按 actor/project/job 保存数值验证日志，包含同文件摘要、阈值、原请求恢复；应继续保留，补充真实故障注入。
8. `ExternalMigration.vue:90–125` 已核对会话、项目、预检对象，并在 start 前持久化任务身份。
9. `VideoTasks.vue:185–276` 已有视频指纹、持久化请求身份、服务端 recovery 枚举及同 ID 重试，属于良好恢复模型。
10. `Labels.vue:48–50` 已保护待核验写操作离开；`LabelEditor.vue:14–35` 已进行正式目录回查；应扩充而不是重写成无保护的普通表单。
11. `ExternalPublish.vue:75–81,100–111` 已验证项目/算法/版本以及会话、正式响应身份；待核验恢复缺陷不等于当前全无安全机制。

## 4. 跨模块统一状态模型及 UI/UX 设计验收

不改变旧版正常业务路径、不移除 Vue 原生入口、不将所有工作台强行做成同一种卡片。使用统一状态语义，具体后端错误码由相应正式 Owner 确认。

| 状态 | 文案 | 用户操作 | 禁止事项 |
|---|---|---|---|
| 初始读取 | 正在读取… | 取消/退出只读请求 | 把空数据伪装为真实空集 |
| 可操作 | 已核验，允许操作 | 业务主按钮 | 只凭文件存在判断安全资格 |
| 草稿已修改 | 有未保存修改 | 保存、放弃、取消导航 | 静默覆盖 |
| 提交中 | 正在提交原请求 | 禁止重复提交 | 发出不同请求 ID |
| 已受理 | 已受理，任务号… | 查看任务/回执 | 冒充执行完成 |
| 结果未知 | 原操作结果待核验 | 核对原请求/受控重试 | 直接宣称失败或成功 |
| 确定拒绝 | 未受理：具体原因 | 修正后重新提交 | 盲目清理未证明的 pending |
| 部分完成 | 已完成 X 项/待恢复 Y 项 | 查看影响范围、恢复剩余 | 展示整批成功 |
| 完成 | 已核验正式结果 | 查看、导出 | 忽略摘要、成员及归属 |
| 已关闭 | 当前版本暂未开放 | 只读说明 | 允许画框后无法保存等假交互 |

设计规则：普通列表保持紧凑，统一主次按钮、选中态、加载/禁用态；技术详情默认折叠但可复制；顶栏、浮层、弹窗、悬浮工具栏保留毛玻璃；标注、评测深色画布保证检测框对比度，不对画布强制模糊。中文按钮；错误信息有可执行恢复动作；不得把安全、身份、版本、SHA256 等信息仅因美观删掉。

## 5. 执行型验收台账（30组，非已通过测试）

每组适用于实际存在的旧版 / 独立 Vue / 嵌入式工作台入口，记录入口及实际请求证据，禁止将不可用入口标为 PASS；API-only 能力标注不适用 UI 原因。优先复用已有 CI，真实 GPU/Agent/远端发布及故障注入在受控环境实施，不直接操作生产。

| 编号 | 场景 | PASS 条件 |
|---|---|---|
| A01 | 同名本地与新畅联账号 | 训练草稿、选材、创建回执不串用；正式 API 权限正确 |
| A02 | 同一算法不同来源版本/评测 | 草稿和冻结引用不静默继承错误来源 |
| A03 | 项目切换、浏览器前进后退 | URL、数据、活动菜单、操作目标一致 |
| A04 | 多标签页会话替换或撤权 | 旧上下文不发起有效越权写入；界面及时更新 |
| A05 | 全局母模型扫描换账号 | 仅有权限且身份正确的恢复入口 |
| A06 | 401 JSON、HTML、空响应 | 统一处理，状态码保留，登录跳转可验证 |
| A07 | 空204/HTML502/错误JSON | 正确状态分类，无伪成功，无裸 SyntaxError |
| A08 | error/detail 多层错误码 | 精确识别 IN_PROGRESS、UNKNOWN、REJECTED |
| A09 | 请求 A 延迟，切换 B | 旧成功/失败不污染 B，loading 正确 |
| A10 | 浏览器存储写入拒绝 | 不发生无法恢复的新任务写入 |
| A11 | 浏览器存储损坏 | fail-closed，受控核对旧操作 |
| A12 | 转换 POST 成功后响应断开 | 按同一 request_id 复查，无重复转换 |
| A13 | 转换 408/429/代理重写响应 | 不盲目清除 pending；以正式合同确认结果 |
| A14 | 转换预览过程中清空必填项 | 旧预览错误不显示为当前配置错误 |
| A15 | 转换核验与重试双击 | 原请求身份稳定，单一有效写入 |
| A16 | 新畅联 POST 在落库前拒绝 | 明确拒绝可受控恢复，不永久锁定 |
| A17 | 新畅联 POST 后断网 | 原发布记录可核验，不新增重复交付 |
| A18 | 两浏览器同版本发布 | 以权威幂等身份判定，不误认其他操作 |
| A19 | 发布日志损坏 | 安全人工核对，不以删除本地日志作为常规恢复 |
| A20 | 母模型/转换/发布确认弹窗 | 同一视觉语言，主次按钮、影响范围、Escape、焦点恢复 |
| A21 | 训练策略 dirty 后刷新/切项目 | 保存/放弃/取消，草稿保持 |
| A22 | 训练策略保存过程中刷新/恢复默认 | 不覆盖待提交数据；回执与实际冻结值一致 |
| A23 | 训练策略慢请求/读失败/数值精度 | 页面稳定，0/0.5/0.0005 全链路准确 |
| A24 | Prompt 新建成功但响应丢失 | 核对原记录，不重复新建 |
| A25 | Prompt 编辑/删除失败 | 原值或正式回执可核验，错误有恢复动作 |
| A26 | 标签保存未知后刷新/退出 | 可恢复，类别 ID/引用保护仍成立 |
| A27 | 存储源配置失败及未知 | 非敏感草稿保留，凭据不泄露，正式状态明确 |
| A28 | 模型启停响应丢失 | 目标状态与模型 ID 匹配，不能误导用户 |
| A29 | 1366/1440/1920/窄窗口对照 | 同一数据、明确正常/异常/加载/选中截图；像素与功能分别验收 |
| A30 | 全链路回归 | Train-only、同算法历史Train终身禁止Test、正式GT、基座身份、转换/发布证据均不放宽 |

## 6. 隔离反例执行证据

执行 Node v22.16.0，未发网络请求、未加载 Vue、未运行 FastAPI。7 个反例仅为合成 Response 或源码表达式等价实现；结果不可扩大为真实生产越权/重复提交/浏览器故障。附件 `R20_isolated_repro.mjs` 与 `R20_isolated_repro.json`。

[
  {
    "id": "R20-H01",
    "scenario": "HTML 401",
    "actual": {
      "error": "SyntaxError",
      "httpStatus": null,
      "loginCalled": false
    },
    "expected": "retain HTTP 401 and invoke auth navigation"
  },
  {
    "id": "R20-H02",
    "scenario": "empty 204",
    "actual": {
      "error": "SyntaxError",
      "httpStatus": null,
      "loginCalled": false
    },
    "expected": "explicitly handle empty response or report typed contract error"
  },
  {
    "id": "R20-S01",
    "scenario": "same name different providers",
    "actual": {
      "collision": true,
      "canonicalActorsDifferent": true
    },
    "expected": "different browser journal namespaces"
  },
  {
    "id": "R20-S02",
    "scenario": "different source versions/evaluations with same action/candidate values",
    "actual": {
      "collision": true
    },
    "expected": "different source scope or explicit proof-compatible migration"
  },
  {
    "id": "R20-P01",
    "scenario": "POST rejected before persistent attempt increment",
    "actual": {
      "settles": false
    },
    "expected": "explicit definitive-rejection or safe recovery contract; never blindly unlock"
  },
  {
    "id": "R20-C01",
    "scenario": "storage failure then refresh",
    "actual": {
      "sendAllowed": true,
      "recoverable": false
    },
    "expected": "fail closed before POST or use durable equivalent"
  },
  {
    "id": "R20-C02",
    "scenario": "gateway timeout HTTP 408 / rate limit 429",
    "actual": [
      {
        "status": 408,
        "state": "clear pending"
      },
      {
        "status": 429,
        "state": "clear pending"
      }
    ],
    "expected": "only clear on documented definitive rejection; transport/proxy ambiguity retains original identity"
  }
]

## 7. 外部规范参考（独立于仓库证据）

- MDN Response.json：https://developer.mozilla.org/en-US/docs/Web/API/Response/json — 非合法 JSON 解析可能抛 SyntaxError；HTTP 状态及响应格式应单独处理。
- Vue Router 导航守卫：https://router.vuejs.org/zh/guide/advanced/navigation-guards — 通过离开/更新守卫处理未保存修改及路由参数变化。
- W3C WAI-ARIA APG Dialog Modal：https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/ — 模态对话框焦点、键盘和关闭后焦点恢复。

## 8. 当前验收结论与剩余范围

本轮是跨模块源码与隔离表达式审计，不是全站新运行验收。未修改仓库、CI 工作流、生产环境、真实模型或新畅联。此前 R19 本地浏览器遇到环境策略拦截，本轮没有取得新的完整浏览器操作运行证据，也未重新运行全部 CI。未完成真实同数据双端逐控件验收、全部动效、实际生效 CSS、真实 GPU/Agent/数据库故障注入、全部外部发布链路。未全面验证外部发布后端所有拒绝路径及不同身份同名账户的实际授权设置；对应结论标为条件性风险。未在本轮重新取得 CI 状态，不把历史 CI 时间快照冒充新查询。产品规则仍以用户确认的来源及训练/测试隔离红线为准。

新增记录23项、正向证据11项、待执行场景30组、隔离反例7个。以上不是新增23个独立 P0，也不是30组已通过。下一阶段重点是将 R1–R20 的有效条目去重映射到当前业务操作清册，明确每个入口所需截图与 API 回执，再执行受控浏览器验收。CI 全绿不等于产品最终通过，暂不予最终验收。

---

# R21 — 全平台 UI/UX 设计实施规范、未审计区域兜底及强制验收标准

**适用项目：畅联云算法训练平台｜基于 R20 累计底稿｜2026-12-10（UTC+8）**

**定位：本章不是新一轮已复现缺陷清单，而是产品设计、实施、全面补审与验收合同。** R1–R20 原始证据完整保留。已有明确缺陷按对应编号修复，历史问题按实际提交复核；本章所列的未审计项、设计值和测试场景均为待执行要求，不作为生产故障或完成率。R20 最近记录的 SHA 为 `beb727f4a404fcd44978af5b064f89c2e83f9fdc`，本章没有重新查询远端或执行 CI，不能将该历史基线宣称为新查询的最新 HEAD。

## R21.0 产品总要求（开发及验收必须执行）

1. **好看、好用、流畅同等重要。** 不要做成通用后台模板；保留旧版成熟业务布局、视觉语言、毛玻璃、细节和操作效率。允许改善拥挤、难看、重复、低对比度、无意义留白等真实问题；不为追求形式上的像素一致而复制已发现的缺陷。
2. **三类入口均完整可用。** 旧版 `/`、独立 Vue `/app/`、旧版嵌入式 Vue 工作台分别验收，独立 SPA 不得只靠跳回旧版补齐功能；旧版不得因重构被降级。实际共用服务、契约、样式 Token 或组件可以复用，不必重复维护同一业务逻辑。
3. **报告没提到的页面和控件不是豁免项。** 所有实际可达业务、动态渲染区域、权限限定入口、快捷键、二级菜单、右键、批量操作、异常弹层、空状态、历史路径以及后续新增功能必须主动补查；不存在的能力不虚构。没有审计证据就标待查，不得标 PASS。
4. **可用性优先于装饰。** 不删正式证据、不隐去重要状态、不弱化输入校验；复杂信息可以默认折叠，必须可发现、可读取、可复制。安全校验通过与公共资格取得、受理与完成、编译与实机验证、上传与正式发布均不得混淆。
5. **合理留白、禁止非预期溢出。** 不是把所有空间填满，也不是全站增加卡片、圆角和大标题。普通页面不得出现横向页面滚动；宽表、画布、代码等确需二维滚动的区域允许受控的局部滚动，关键操作不得被裁切。禁止通过全局 `overflow:hidden` 把丢失内容伪装为无溢出。
6. **体验不能以牺牲真实业务为代价。** 不扩大训练/评测红线，不删除正式 Owner，不临时模拟成功，不将禁用按钮强行打开；不能为绿 CI 删除原测试、扩大跳过范围或把整个操作区域 mask 掉。
7. **逐批整改，逐批提交证据。** 先安全、身份及数据合同，再原生功能承接，再专业布局及视觉，最后综合验收。充分复用现有 GitHub CI 和测试夹具；不重跑无关大规模测试来刷数量，不擅自修改生产环境、部署、发布、真实外部系统或版本号。若仅剩 CI，准确记录待验证状态。

### R21.0.1 本章分类及优先级

| 标记 | 意义 |
|---|---|
| MUST | 用户要求或为保障产品正确性设立的必验规则；不符合须整改或提交明确例外审批 |
| SHOULD | 推荐视觉和交互设计值，可因原页面成熟布局、实际内容或无障碍要求调整，需说明差异 |
| DISCOVER | 尚未完整审计的范围，必须发现、登记、实际验证，不推定故障 |
| EVIDENCE | 历史报告已取得的证据，必须保留其 SHA、入口和证据等级 |

优先级：P0 为确认的数据/权限/正式业务安全阻断；P0候选为待真实验证的严重风险；P1 为核心操作无法完成、关键功能缺失、内容裁切或恢复缺失；P2 为非阻断但明显的视觉、密度和易用性问题。不能将审美偏好包装为 P0，也不能以 P2 为理由忽略严重可用性问题。

## R21.1 未审计区域的闭环补查机制（DISCOVER → DESIGN → VERIFY）

### 1.1 范围基线与增量清册

已有 R12 的 RT01–RT39 路由清册、103 个 Vue 组件的历史清册及 948 处按钮、65 处弹窗/抽屉声明，R17 的入口矩阵、R18 的164份浏览器测试清册、R19 的96组业务验收计划，R20 的30组异常恢复专项。它们是发现入口的基线，不是当前实际运行控件数量。新提交增加或删除的组件、菜单、事件和 API 需重新比对并更新。不可仅按源码文件名或组件数量认定全覆盖。

| 补查层级 | 如何发现 | 必须产出 |
|---|---|---|
| 路由及页面 | 路由表、菜单、直接 URL、详情页、重定向、无项目、无权限、404、历史跳转、旧宿主实际最终注册函数 | 页面ID、真实入口、组件/宿主、项目及权限、可达状态 |
| 页面结构 | 页面头、筛选、工具栏、侧栏、列表、图库、详情、底栏、图表、内部滚动区域 | 各区域边界、布局模式、窄屏折叠方式 |
| 控件 | 模板、动态 HTML、render、slots、组件库、DOM、键盘及上下文菜单 | 控件ID、显示/禁用条件、事件绑定、真实动作 |
| 业务操作 | API调用、共享运行时、服务端路由、正式 Owner、Task 与业务回执 | 业务输入、权限、冻结范围、写入/读回、未知态恢复 |
| 动态浮层 | hover、长按、快捷键、表格行菜单、二级确认、日期、搜索结果、Tooltip、通知、进度 | 浮层ID、触发、层级、位置、键盘、关闭及恢复 |
| 条件状态 | 不同角色、资源、任务阶段、模型类型、项目数据、错误码、历史版本 | 触发条件、可见/可用性、具体原因、预期反馈 |
| 视觉与响应式 | 真实 viewport、实际 computed style、截图、边界矩形、滚动容器、焦点 | 正常、长内容、加载、失败、缩放、溢出证据 |
| 性能与生命周期 | 网络请求、浏览器 Trace、重复挂载、监听器、定时器、资源释放 | 可操作时间、请求/渲染次数、稳定性、退出后无污染 |

### 1.2 所有未审计页面的处理顺序（不是直接重写）

- Step 1：先打开旧版真实入口，使用同一业务身份和同等 fixture，记录正常、失败、空、编辑、详情和嵌套弹层；如果旧版仅有 API，没有实际 UI，明确记录，不编造基准截图。
- Step 2：进入独立 Vue 对应入口及嵌入式入口；使用不同隔离对象执行破坏性操作，保持可比数据，不能在同一真实对象上重复删除或发布。
- Step 3：列出每个实际可达操作；同时检查前端事件与服务端正式合同，确认不是空按钮、死链、未接线回调、仅 mock 成功、静默跳旧版或功能延期。
- Step 4：使用本章的布局、控件、异常、响应式和视觉规则，先判断现有设计是否合格。合格则保留，不因没有在历史报告出现就重写；不合格则记问题、原因及最小整改方案。
- Step 5：按该业务域的专用设计要求实现，重复部分抽取到现有公共组件/样式/状态机制；不另建第二套 API 或业务 Owner。特殊工作台允许专用布局，避免泛化为通用卡片。
- Step 6：真实测试每个实际控件及必要的状态组合。保存截图、点击/键盘路径、实际请求与正式读回、视觉差异及性能；标记失败、延期、阻断、待硬件、待审批，不得自动 PASS。
- Step 7：回查原需求及旧端成熟功能，新增操作映射和路由差异；新旧端各自通过才可关闭对应问题。

### 1.3 控件唯一台账格式（开发需在独立工作清册维护；本章为模板）

| 字段 | 要求 |
|---|---|
| 唯一 ID | `域.页面.区域.动作.入口`，例如 `G04.assets.row.install.SPA`；同一动作多行循环不重复虚增，但覆盖不同记录状态 |
| 入口及证据 | Legacy / SPA / Embedded，路由、宿主、源码路径/行号、SHA |
| 业务作用 | 读/写/导航/本地编辑，关联正式 API、Owner、业务对象及权限 |
| 触发方式 | 按钮、行菜单、快捷键、点击图片、双击、右键、程序触发；键盘等价路径 |
| 可用条件 | 可见/隐藏/禁用、理由、业务状态、资源、权限；不是一律显示或一律隐藏 |
| 状态集合 | 默认、hover、focus、pressed、selected、disabled、loading、empty、error、unknown、partial、success（按适用项） |
| 页面/弹层 | 布局类型、主次操作、滚动所有权、最小/最大尺寸、关闭后焦点、未保存保护 |
| 操作结果 | 请求身份、回执、正式读回、错误、取消、未知恢复、幂等/权限验证 |
| 证据链接 | 测试文件、运行ID、截图/Trace、真实 viewport、数据规模、是否 mock、实际结果 |
| 状态 | DISCOVER / READY / PASS / FAIL / BLOCKED / APPROVED-DEFERRED / N/A；N/A须说明，不计PASS |

举例（不是已通过证据）：母模型安装行按钮在在线/离线/未校验/已安装/正在安装等状态各有明确行为；同一行在旧版和 SPA 有独立台账，嵌入入口若不适用则说明。正常点击、键盘、网络丢回执和刷新后恢复都验证；同一截图不替代另一个入口。

### 1.4 防止遗漏的自动与人工结合策略

1. 静态清册统计 Vue/JS/HTML 的交互标签、role、事件、v-if/v-show、动态组件、模板字符串、CSS 浮层、路由、请求调用和读写状态。正则仅是候选发现，需处理别名、覆盖函数、循环、Portal/Teleport 及动态注册。
2. 运行清册对实际渲染的 `button`、链接、input、select、textarea、checkbox、menuitem、dialog、tab、combobox、可交互画布等取稳定语义及区域归属。DOM 当前可见不代表所有状态已覆盖；隐藏分支通过安全 fixture 触发后再登记。
3. 静态与运行清册做双向差分：源码存在但未运行可达的，追踪是否权限限定、条件隐藏、不可达死代码；运行有而静态漏掉的，追踪组件内部或动态构造。不得机械执行任意按钮，写操作必须在授权的隔离场景运行。
4. 业务能力做双向差分：旧版有/SPA无、SPA有/旧版无、两端实现但合同不同、嵌入宿主依赖不一致、双方都关闭或无功能。对每个差异定义补齐方式和测试，不自动选择任一端覆盖另一端。
5. 以新增/变化的入口为 CI 增量门，涉及公共样式、路由、身份、弹窗、选材、正式回执的改动触发受影响的跨域回归。全量清册未完成不宣称全量通过。

## R21.2 全站视觉语言与设计系统（建议初始值，不是现有实测）

以历史旧版有效视觉为基准，先提取真实 Token、组件层级、专用工作台例外，合并现有 `workspace-tokens.css`、`workspace-controls.css` 及旧版样式中兼容的公共语义。选择一个主色体系，避免同一流程同时出现无意义的蓝、蓝紫、亮绿主按钮。以下建议与 R17–R20 一致；颜色如与用户认可的旧端基准冲突，以统一设计复核后定稿，不能无依据整体换色。

| 设计维度 | SHOULD 设计基准 | MUST 验收 |
|---|---|---|
| 页面底色 | #F6F7FA / #F7F8FA | 与正文面板、浮层有明确层级，不使用满屏艳色 |
| 主体面板 | #FFFFFF，轻边线 #DEE4ED | 列表清晰，专业画布采用独立深色区域 |
| 主色 | #2563EB（兼容现 Vue Token） | hover、active、focus 同色系，整套双端一致 |
| 正文/次级 | #172033 / #596579 | 在实际合成背景下普通文本对比度至少4.5:1，不能仅看声明色 |
| 成功/告警/危险 | #166534 / #92400E / #B91C1C | 有文字或图标，不单靠颜色；大面积警示避免过度使用 |
| 信息文字 | 主正文14px；密集表格12–13px；辅助12–13px；行高1.45–1.6 | 关键业务字段不使用极浅11px；放大时可阅读、无截字 |
| 标题 | 页18–22px；区16–18px；卡片/组14–16px | 页面标题通常仅一处，避免顶栏和正文重复大标题 |
| 数值 | 等宽数字用于进度/数量/时间；重要指标可20–28px | 0、未知、无数据明确区分；单位一致，数值不溢出 |
| 控件 | 高32–36px；密集行内28–32px；触屏适当增大 | 目标尺寸及间距满足无障碍要求，聚焦可见，不遮挡 |
| 圆角 | 控件6–8px；面板8–12px；普通弹层12–16px | 不把表格每一行卡片化，不统一强制超大圆角 |
| 边框/阴影 | 细边线；浮层轻阴影；深度随层级增加 | 常规卡片不过度投影，浮层边界清楚 |
| 图标 | 统一线性图标，16/18/20px，主图标与文案对齐 | 同动作同语义；仅图标按钮有名称和提示；不混用表情做正式状态 |
| 动效 | 120–160ms微交互；160–220ms进入/退出；必要时更长 | 不阻止操作，避免整页抖动，支持减少动态效果设置 |

### 2.1 毛玻璃的使用范围

- 顶栏、浮动操作条、部分下拉浮层、弹窗背景及专用悬浮工具条保留玻璃感。建议浅色白底透明度约0.88–0.96，blur 8–12px；普通遮罩可从4–8px试调；最终由真实背景对比度、性能和截图决定。
- 顶层弹窗表单内容、正文列表和原图检测画布应保持清晰。不得在视频、素材原图、检测框和训练图表上整体模糊；不要在每个滚动行或嵌套容器反复叠加滤镜造成重绘压力。
- 不支持 backdrop-filter、启用减少透明/动效偏好、性能受限设备或对比度不足时，提供稳定实色降级，功能保持一致。遮罩使用透明背景与局部 blur，不对整个应用根节点套永久 transform/filter 导致定位层级异常。
- 所有浮层设置明确层级 Owner，不能通过无止境增大 z-index 解决冲突；下拉、Tooltip、二级确认只相对所属顶层弹窗显示；嵌套弹层关闭后下层状态不丢失。

### 2.2 留白规则：分组而不是堆空白

推荐 4px 基础间距，实际使用 4/8/12/16/20/24/32px 语义尺度。普通页外边距桌面16–24px，大屏可24–32px；窄屏12–16px；工具栏内间距8–12px；组内字段间距12–16px；业务组之间16–24px。专业画布间距可更紧凑。不要对所有组件强行套同一 margin。

| 留白位置 | 合理做法 | 不合格表现 |
|---|---|---|
| 页面标题与工具栏 | 标题、说明及核心按钮就近排列，通常8–16px | 标题独占一大块；重复标题；主操作需滚屏才见 |
| 搜索及筛选 | 常用筛选一行，扩展筛选折叠，标签和清除可见 | 因宽度不足硬挤成截断；展开后挡住结果区 |
| 表格/图库 | 业务信息紧凑、边线克制、空状态适量空间 | 每行都变大卡片；少量数据强行撑成整屏 |
| 多列表单 | 列宽由内容决定，字段对齐，不强制每列等高 | 技术详情展开把另外两列拉成大片无意义空白 |
| 摘要 | 默认精简，核心结论及阻断原因先显示，详情折叠 | 重复主表单全部字段；长期占一列而内容很少 |
| 工作台 | 画布为主要空间，侧栏可收起或调宽，工具条靠近操作 | 画布被宽侧栏、空面板挤压；多重嵌套边框 |
| 空状态 | 简洁说明为何为空、可执行入口；不虚构数值 | 整页空白或超大插画；重复多个空状态 |
| 弹窗 | 宽高随内容和业务类型，不给普通确认框设大固定高度 | 简单确认窗空白大、复杂表单按钮不可见 |

验收时以人工视觉复核和实际边界数据结合：普通页面如首屏主内容已经可用，却有连续约200px以上无用途空白、主操作离相关内容过远，记为布局复核候选而不是自动故障；画布留白、空状态、末页剩余空间、用户主动收起区域等合理例外须说明。不要设强制“页面填满率”，更不能往空白处添加无关 KPI。

## R21.3 响应式及防溢出专项（硬验收门）

### 3.1 支持的视口与缩放

| 场景 | 建议窗口（CSS viewport，不是截图文件名） | 预期布局 |
|---|---|---|
| 最常用桌面 | 1440×900、1920×1080 | 完整业务信息、列表/工作台、主按钮；内容与侧栏均衡 |
| 紧凑桌面 | 1366×768、1280×720 | 顶栏/侧栏不抢占内容；弹窗主体可滚；页脚固定；摘要折叠或换列 |
| 大屏 | 2560×1440 | 适当增加画布/图库列数和图表宽度；阅读型表单适当限宽，不把单字段拉满整屏 |
| 窄窗口 | 1024×768、768×1024 | 侧栏折叠或侧滑，工具条换行，表单改单列，检查器抽屉化 |
| 窄屏/移动 | 390×844、320 CSS px 重排 | 普通列表/导航/表单按可用宽度重排；专业二维工作台允许受控区域滚动或明确推荐桌面，不能整体内容消失 |
| 缩放 | 100%、125%、150%、200%；WCAG重排场景按等效320 CSS px检查 | 确认真实 viewport，字号变大仍可操作，浮层不被切，不能禁用浏览器缩放 |

WCAG 2.2 重排允许本质依赖二维布局的内容（如数据表和图像工作台）存在受控例外；例外不扩展到整个页面、表单、菜单或确认按钮。项目并不要求所有复杂桌面工作台在手机上保留完全相同的三列形态；应提供可理解的降级或明确适用限制，而不是横向截断。若业务原有移动能力必须保留。外部标准与项目建议值分开记录。

### 3.2 防溢出详细规范

| ID | 对象 | 实施规则 | PASS 条件 |
|---|---|---|---|
| OF01 | 页面根节点 | 合理 box-sizing；主区域和子 flex/grid item 允许缩小；侧栏自适应 | 普通路由 document.scrollWidth 不大于 clientWidth（容许1px舍入差）；不靠裁切隐藏 |
| OF02 | 多列网格 | `minmax(0,1fr)` 等可缩小轨道；依据容器宽度重排而非固定三列 | 长名称、图表、错误提示不撑破父容器 |
| OF03 | Flex 行 | `min-inline-size:0`；常用工具组 wrap；核心按钮保留可读尺寸 | 缩窄时工具栏换行或移入有明确入口的更多菜单，无重叠 |
| OF04 | 固定头/底栏 | 明确唯一滚动主体；sticky 给出实际滚动容器；正文留出底栏高度 | 最后一项及键盘焦点可完整滚到可见处，按钮不盖住文字 |
| OF05 | 表格 | 关键列固定；宽列合理 min/max；局部 x-scroll；数据列内可换行/省略 | 列头和内容对齐，操作可达，不能因长字段丢列 |
| OF06 | 文字 | 中文自然换行；长英文/ID/URL/SHA 使用专用 wrap 策略；列表允许省略但完整值可查看/复制 | 不出现乱码、截断半个字符、溢出弹窗或覆盖相邻按钮 |
| OF07 | 表单 | label、input、单位、说明、错误文本按可用宽度排列，错误占正常布局空间 | 2位/5位数、负数、中文长错、200%缩放均不截断 |
| OF08 | 按钮组 | 主操作不压扁，不使用极小字体；次要操作可折叠 | 文字完整、可点，禁止因折叠丢弃操作 |
| OF09 | 下拉浮层 | 采用当前组件库受支持的定位；视口碰撞 flip/shift；最大高度+内部滚动；长选项换行或完整提示 | 页面边缘、嵌套弹层、缩放、滚动中选项可见且可选 |
| OF10 | Dialog | 宽高受视口限制，header/footer固定、body滚动；复杂工作台大尺寸/全屏可切 | 不超视口、不双重滚动、不遮住关闭或确认，键盘可达 |
| OF11 | Drawer | 窄屏可近全宽；详情独立滚动；最小安全宽度 | 完整字段、复制、表单按钮、关闭均可达 |
| OF12 | Tooltip/Popover | 边缘自动换方向；长文本最大宽度与换行；重要信息不只靠悬浮 | 鼠标、键盘、触屏可获得重要信息，无越界 |
| OF13 | 图片/视频 | contain 或明确 crop 用途；保持比例；对象边界和检测框使用同一转换 | 横图/竖图/小图/超大图/EXIF/坏图不撑破网格，框与图一致 |
| OF14 | 图表 | 容器 resize 后重算；图例滚动/折行；轴标签合理旋转或缩写 | 窄屏不截轴、不遮主曲线，Tooltip 不阻碍选择 |
| OF15 | 日志/JSON | 专用 `pre` / 等宽区域，支持局部滚动或折行、复制、展开 | 超长堆栈、路径、摘要不破坏页面，不能强制全页横向滚 |
| OF16 | 批量操作栏 | 固定时计算安全间距；按钮组换行或更多菜单 | 最后一行素材、选中计数、排除按钮不被挡 |
| OF17 | 导航 | 折叠宽度适配；长菜单名提示；窄屏抽屉/侧滑 | 页面头和项目选择可达；切页后不会残留遮罩 |
| OF18 | 嵌入工作台 | 根据宿主容器实际宽度布局，不硬用整个窗口宽度；统一滚动层级 | 旧端嵌入时无多一层侧栏/顶栏，无重复页脚或溢出 |
| OF19 | 全屏/画布 | `min-height:0` 等释放布局约束；工具条可折叠；安全退出 | 全屏退出恢复滚动、焦点、原图缩放和草稿；无背景卡死 |
| OF20 | 错误/加载/空 | 保留稳定占位但不固定超大高度；文本可读、重新操作入口 | 失败重试不挤出页面、加载完成不显著跳动、空态非假成功 |

### 3.3 参考 CSS 实现（示例，合入前按现有 Owner 调整，禁止无差别全局覆盖）

```css
/* 示例命名空间。保留旧端专用样式及现有 Token，按实际容器接入。 */
.product-workspace { box-sizing: border-box; min-inline-size: 0; }
.product-workspace *, .product-workspace *::before,
.product-workspace *::after { box-sizing: inherit; }
.workspace-main, .workspace-section, .workspace-grid > * { min-inline-size: 0; }
.workspace-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(240px, 320px);
  align-items: start;
  gap: 20px;
}
.workspace-toolbar { display: flex; align-items: center; gap: 8px 12px; flex-wrap: wrap; }
.toolbar-primary { flex: 0 0 auto; }
.workspace-table-scroll { max-inline-size: 100%; overflow-x: auto; }
.workspace-copyable { overflow-wrap: anywhere; }
.workspace-ellipsis { min-inline-size: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
/* workspace-ellipsis 只用于提供可访问的完整值/复制入口的短摘要。 */
.workspace-asset-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 180px), 1fr)); gap: 12px; }
.workspace-asset-preview { aspect-ratio: 4 / 3; min-inline-size: 0; }
.workspace-asset-preview img { inline-size: 100%; block-size: 100%; object-fit: contain; }
.workspace-modal { display: flex; flex-direction: column; max-inline-size: calc(100vw - 32px); max-block-size: calc(100dvh - 32px); }
.workspace-modal__head, .workspace-modal__foot { flex: 0 0 auto; }
.workspace-modal__body { flex: 1 1 auto; min-block-size: 0; overflow-y: auto; overscroll-behavior: contain; }
.workspace-glass { background: #fff; }
@supports (backdrop-filter: blur(8px)) {
  .workspace-glass { background: rgb(255 255 255 / 94%); backdrop-filter: blur(10px); }
}
.workspace-action:focus-visible { outline: 2px solid #2563eb; outline-offset: 2px; }
@media (max-width: 1024px) { .workspace-grid { grid-template-columns: minmax(0,1fr); gap: 16px; } }
@media (prefers-reduced-motion: reduce) { .workspace-motion { animation: none; transition: none; } }
```

实际使用 Element Plus 的弹窗和下拉应采用其公开配置和项目现有封装，注意 Teleport 到 body 后作用域样式、容器裁剪与层级；不要为了套示例 CSS 破坏框架焦点管理。动态视口单位需按目标浏览器兼容性提供 fallback。上例没有运行或合入项目，不能视为整改完成。

### 3.4 四种核心页面布局规范

| 形态 | 应用 | 建议结构 |
|---|---|---|
| 资产/任务列表 | 算法库、母模型、转换、训练任务、节点、存储 | 紧凑页头+核心工具条+可选筛选+单一主表格+页脚分页；记录详情抽屉或展开区，保留原专用业务入口 |
| 素材图库 | 素材库、负样本、暂存帧、选择器 | 可折叠分类/目录栏约200–240px，主图库自适应，检查器按需打开；固定选中条，清楚区分全局选中与当前页 |
| 分步配置 | 训练、AI创建、转换、导入/迁移 | 保留旧成熟步骤与原有功能；主表单可读，桌面摘要约260–320px，窄屏变折叠区域；技术字段默认收起；底部主按钮始终可达 |
| 专业画布 | 人工标注、AI审核、算法及母模型评测 | 左队列约180–260px，中间 `minmax(0,1fr)`，右检查器约240–320px；两侧可收缩/关闭；主操作和快捷键就近；同图比较可平铺或切换，不牺牲图片可读性 |

这些数值是布局初始建议，不是硬编码到每个窗口。使用容器宽度决定重排，窄屏或缩放时先收起辅助区域，再将配置变单列；不得压缩主画布至不可操作。大屏允许更多素材列和图表，但不把整个页面强行拉满或把常规表单限制成一条细长中柱。

## R21.4 所有公共控件和隐藏交互的设计合同

以下 36 类为控件设计与检查分类，不是发现36项故障。适用于现有及未来新增控件，必须逐一匹配实际业务状态；不存在的控件标 N/A 并说明。能复用现有 Element Plus、旧端成熟组件或共享逻辑的优先复用，避免第三套手写组件。

| ID / 控件 | 正常设计与操作 | 边界及异常验收 |
|---|---|---|
| C01 主按钮 | 同一区域一个主要下一步；明确动作宾语；常规高32–36px | hover、active、focus、loading、disabled；提交锁，受理不冒充完成 |
| C02 次按钮/文字按钮 | 返回、刷新、取消等视觉降级；行操作小而可读 | 不与危险按钮相似；长文案及换行；取消不误删、不误停后台任务 |
| C03 图标按钮 | 统一图标尺寸、热区、可访问名称；Tooltip帮助识别 | 键盘/触屏可用，焦点环不裁切，禁止无说明的神秘图标 |
| C04 危险操作 | 删除/停用/停止/清理分清语义；影响范围确认；高风险可要求输入名称 | 正式引用保护、未知回执、重复点击和权限；安全默认焦点，不能误按Enter执行删除 |
| C05 单行输入 | 标签、单位、placeholder、实际值分离；清除入口可发现 | 长中英文、空值、非法、输入法组合、粘贴、自动填充、错误焦点 |
| C06 数字及步进 | 单位、范围、默认值、精度、合法0、步长和提示一致 | 0/0.5/0.0005、负值、指数/非法、边界、blur、步进、保存和读回；不可静默舍入 |
| C07 文本域/Prompt | 合理高度，长文可滚或扩展；保留换行、复制、预览 | 超长内容不撑页；未保存提醒；敏感文本不写日志；模板变量错误可定位 |
| C08 搜索 | Enter/清除/防抖；结果与筛选条件对应；保留当前页或按合同回第一页 | 连续输入及清除，旧响应失效；输入时不无故失焦；零结果不同于读取失败 |
| C09 单选下拉 | 明确当前值、来源、搜索、清除、禁用原因；长名称可完整看 | 开关方向、键盘、滚动、无结果、加载、已失效旧选项；不要自动改成别的模型 |
| C10 多选下拉 | 已选项与数量明确；折叠标签但可查看完整集合 | 长标签、很多选项、全选/清除、过滤后保留项；弹层宽高不超视口 |
| C11 级联/树选择 | 层级清楚、搜索路径可见、子项按需加载 | 父子全选、半选、禁用、跨层级、空树、加载失败及已删节点 |
| C12 单选组 | 互斥业务选择用同一组；名称和含义不只颜色 | Tab/方向键、长标签换行；默认值来自真实合同；切换保护不兼容草稿 |
| C13 复选/半选 | 当前页全选、筛选结果全选、全项目选择语义不同 | 排除/恢复/跨页/刷新，精确数量，不将部分选中展示为全选 |
| C14 Switch | 适合可逆且立即生效的布尔状态；高风险动作需确认 | 失败回退显示真实状态，加载防重复；不能把待核验错误当作原状态 |
| C15 日期时间 | 明确时区、起止含义、范围边界，输入和日历一致 | 起大于止、跨月、清除、非法、键盘、浮层、刷新及筛选恢复 |
| C16 标签/状态标记 | 短状态文字和适度色彩，补充原因可读 | 0、未知、取消中、部分完成、待核验等不混淆，颜色对比合格 |
| C17 标签页/分段控件 | 同一对象的相关分区，当前状态明确；核心入口不藏起来 | 长标签可局部滚；切换保留合法状态；dirty/后台操作处理；焦点可见 |
| C18 折叠/详情 | 技术字段默认收起，业务必读摘要常显；展开就近 | 不触发整页跳转，不改变无关列高；展开状态合理记忆；可复制全部证据 |
| C19 行操作/更多菜单 | 常用查看/编辑可直达，低频动作放更多，危险操作分隔 | 点击目标不误触行导航；页面底部向上打开；Escape、外点关闭、重定位 |
| C20 分页/游标 | 当前页、总量（真实可得才显示）、每页及上一下一清晰 | 0、1、末页、删除最后一条、失败后游标不变、快速翻页不乱序 |
| C21 表格 | 列语义稳定、数值右对齐、操作列可达，支持必要固定列 | 超长数据、窄屏局部滚、排序筛选、空/错/加载，虚拟化不丢选中 |
| C22 图库卡片 | 缩略图比例统一、文件名、标签、选中边框及独立操作热区 | 图片缺失、混合比例、长名、跨页选择；不能用裁剪后的缩略图冒充完整检测原图 |
| C23 上传/拖拽 | 中文选择文件、拖拽等价路径、类型/上限、文件清单、进度 | 重名、超限、断网、部分失败、取消、重试、刷新；正式用途和回执可核对 |
| C24 进度条/步骤 | 分阶段展示、真实百分比及任务状态；未知进度不造数字 | 0%仍可排队；停止中/失败/部分成功/恢复；完成时间真实 |
| C25 普通弹窗 | 标题、正文、主次动作；宽高随内容；独立滚动 | 关闭、Escape、Tab循环、焦点恢复、遮罩、长错误文本、二级弹层 |
| C26 抽屉 | 详情、轻编辑、诊断适合抽屉；原列表上下文保留 | 保存、未保存关闭、窄屏、长列表、复制、滚动和背景点击控制 |
| C27 专业大弹窗 | 训练/AI创建/选材等成熟业务布局保留，表头/底栏固定 | 小窗口不切底栏；多步返回、草稿、后台任务及二级确认不互相关闭 |
| C28 确认/输入确认 | 明确对象、范围、影响、可逆性、确认语义 | 禁用状态解释，范围变更重确认，正确焦点，不能沿用旧确认清理新GT |
| C29 Toast/通知 | 短暂轻反馈，重要错误和待核验同时有持久区域 | 不堆满屏、不挡主按钮；多任务可区分；用户有恢复路径 |
| C30 行内错误/帮助 | 与出错字段就近，给原因和解决动作；不是只改红色边框 | 多错误摘要定位首个错误；无技术栈直接暴露；正式错误码可复制 |
| C31 骨架/空/错误 | 三态不同：读中、成功空集、读取失败 | 慢请求不显示假空，刷新保留上下文，失败不隐藏正常旧数据（标明陈旧） |
| C32 图表/图例 | 指标名称、单位、口径、样本覆盖，清楚配色与对比 | 无数据/单点/极值/长类名/resize/tooltip；零不是缺失；图例可键盘操作 |
| C33 原图/标注画布 | 原图比例、缩放、平移、适配、撤销、标签及框证据 | EXIF、比例、坐标、全屏、滚动、快捷键输入焦点、坏图与摘要变化 |
| C34 日志/复制/下载 | 可复制完整ID、摘要和技术详情；文件下载有身份和进度 | 超长路径、流式日志、暂停自动滚动、无权限、失败、下载正式产物而非过期链接 |
| C35 拖拽/排序 | 有明确把手、占位、目标范围及键盘替代（上下移动等） | 取消/非法放置、继承类别ID保护、保存前确认、跨列表权限 |
| C36 导航/面包屑/返回 | 侧栏、上游入口、详情、返回路径一致；项目和对象身份常显 | 直接URL、历史返回、刷新、权限变化、关闭后恢复筛选/页码/滚动 |

### 4.1 弹窗、浮层与滚动所有权统一

- 建议普通确认宽420–560px、普通编辑640–800px、大型配置900–1200px；按内容和 viewport 使用 max-size 约束，专业画布允许全屏。弹窗没有足够内容时不强行固定高度；窄屏主体可滚、主按钮始终可达。
- 所有弹层遵循同一语义：触发 → 打开 → 焦点进入 → 读取或编辑 → 确认/取消 → 关闭 → 恢复焦点；提交中与未知结果是业务状态，不是简单关闭即可抹除。Escape 只处理最上层；确认范围变化须失效；背景不能误点。
- 消息确认禁止以浏览器原生 window.confirm 作为产品常规视觉方案；迁移现有原生确认时保留原先真实确认和正式准入。只有浏览器 beforeunload 等浏览器自身限制、紧急降级可保留系统确认，必须说明。
- 下拉菜单、时间选择、Tooltip、预览等局部浮层使用当前组件库的稳定定位能力；不得靠固定 top/left、超大 z-index 和全局裁剪修复。打开后滚动窗口、调整浏览器、嵌套弹窗及 Teleport 场景均检查。
- 正式无障碍参考采用 WAI-ARIA APG Modal Dialog 与 Combobox，Tab/Shift+Tab、Escape、Enter、方向键按控件语义实现；输入法组合时不得误触快捷键；关闭后焦点回触发元素或明确的后继逻辑位置。

### 4.2 UX 流程：减少重复操作和不必要点击

同一业务对象只保留一个权威选择入口（例如母模型），摘要只读，不重复让用户选同一权重。常用动作就近、危险动作明确；批量操作在选中时显示且不压迫未选状态。返回详情前列表保持合法筛选、页码、选中及滚动位置；切换项目、算法、资源或用户时，不错误延续旧上下文。每个核心任务对比旧端典型点击数和操作路径：目标是不增加无必要步骤；新增安全预检、正式确认或用户要求的业务能力允许增加步骤，但必须明确理由，不用无意义的二次弹窗。

## R21.5 全部业务域的专用产品设计要求（包括未充分审计模块）

以下与历史 G01–G24 交叉对应。每一域包含正常设计、关键操作路径、布局边界、需补查的特殊状态及业务红线。均为设计和待验收要求，不表示所述所有功能当前已经实现。原产品确实不存在且没有需求的功能不强制虚构；若实际发现额外入口，按 R21.1 登记并用本章规则补足。新增正式能力涉及产品规则冲突时，必须核对用户最新授权，不由开发自行猜测。

### G01 登录、会话、项目与应用框架

- 登录使用简洁表单与清楚的本地/新畅联认证身份；错误就近，不暴露凭据；长项目名称可读。返回入口应保持用户之前的合法目标，不将无权限对象默认映射为其他项目。
- 顶栏主标题、项目切换、用户名、退出和已有关键会话信息合理排列；桌面侧栏保留旧成熟分组和折叠状态，窄屏改为侧滑；不要在每页重复一套大标题及返回按钮。
- 切项目后刷新正式数据、取消陈旧请求、清理或隔离草稿；编辑中先确认；账号作用域统一采用完整认证身份。当前项目列表缓存不是服务端授权。
- 补查无项目、无权限、401/403、网络断开、错误跳转、浏览器前进后退、同名不同认证账号、多窗口会话变化。应用空壳、404、登录失效页同样必须好看、有退出或恢复入口。

### G02 总览和质量中心（含数据/图表钻取）

- 顶部只保留真正关键的项目指标及时间范围，不堆十几个相似 KPI；下方按任务状态、算法质量、数据质量、异常诊断分区。质量中心的诊断及场景入口不应被总览卡片替代。
- 数字、趋势、图例和单位一致；点击统计项应进入对应过滤后的真实列表或说明无法钻取；无权限/未计算/读取失败不能显示0。点击图表、tooltip、日期、刷新、筛选均列入控件清册。
- 1440桌面建议两列图表，大屏按内容扩展，小屏单列；图表 resize 后重算。避免空图表长期占整屏，避免两列强制等高造成大片空白。
- 补查指标口径、同一项目及时间范围、异常值、空数据、不同尺寸、图表交互、跳转返回；不得从 mock 图表推断生产指标。

### G03 算法库、目录、版本和生命周期

- 保留成熟算法行/列表、分类、搜索与版本展开方式；主行显示名称、用途/类别、来源、版本状态和常用操作；技术ID放可复制详情。新增算法为主要操作，不让每行出现一排同色主按钮。
- 版本展开紧贴所属算法且保持滚动；历史版本、当前正式版本、来源模型、回退、转换、下载、报告、外部映射按真实能力呈现；行菜单在列表底部仍能展开，长名称不挤压操作区。
- 算法编辑、分类管理、退役、删除及回退的确认明确影响范围、依赖和正式回执；已存在引用保护不能被改成直接删除。回退需关联对接一致性，不显示虚假成功。
- 补查无版本、单版本、110算法/1100版本、分页、长字段、历史来源、导入模型、退役及引用锁、权限限制；查看返回原算法展开与筛选上下文。

### G04 母模型资产管理（重点，四个独立业务区）

1. 资产：建议「母模型资产 / 本机扫描 / 节点模型 / 安装任务」清晰分区，保留训练环境的独立能力及入口。资产表列优先：名称、架构/任务、类别数量、大小、来源/作用域、安全校验、公共资格、可用节点及操作。摘要过长放详情，提供完整复制。不要把权重、正式算法版本和公共母模型混为一类。
2. 上传/登记：统一中文文件选择、拖拽、上传队列、文件大小和失败明细；同名不同摘要、重复内容、用户声明归属、安全隔离及登记资格分别处理。公共资格待核验展示具体错误、涉及历史版本、补齐摘要并重核入口（按正式 API）。不得为了上传方便关闭安全检验。
3. 扫描：授权目录、任务状态、筛选、候选结果、已登记/未登记、跨页选择、选中数量及归属确认；选择或筛选范围变化须使旧确认失效，正式请求绑定明确候选集合。超过接口限制提前提示，不静默截断。登记及校验的原操作身份、失败明细、刷新后恢复必须可用。
4. 节点及安装：行内「安装至节点」就近发起，弹窗显示权重、摘要、候选节点、在线/兼容/已有副本/阻断原因。无在线节点应显示解释和可执行诊断路径；不能只灰掉。安装任务列阶段、进度、节点、时间、真实失败、取消中及回执。自动刷新不丢分页与筛选；成功必须校验正式任务 ID，不展示 undefined。
5. 类别详情：完整原始 class_id/name、模型架构、文件摘要、真实安全及公共资格证据、作用域和安装节点，技术信息可展开和复制。显示 Smoke/Fire 原始顺序，不用项目标签覆盖权重身份。
6. 首次训练的算法专属PT和公共母模型资格必须以正式用户需求及统一准入为准，历史冲突（R13/R14）显式处理；已有版本的继承不允许任意换公共模型。不同节点/本机/集群用同一个算法级规则，资源可用性独立判断。

视觉：桌面紧凑表格和详情抽屉；不使用页面底部再次选择同一资产的重复操作；独立扫描/安装的加载、空、失败、部分、未知回执均有专用布局。补查官方/第三方/同名/同摘要、历史摘要不全、校验失败、离线、安装取消、64+候选、100+安装任务、刷新、切账号及并发安装。历史报告中确认的差异须逐项验证，不能以新列表美观替代。

### G05 母模型独立评测（重点，真正的比较工作台）

- 在旧版和独立 SPA 均提供正式入口，关联母模型详情，也能从评测历史进入；不可仅跳旧端冒充新端原生。用户流程：建立独立评测集 → 上传/核验图片 → 选择模型和各自输入尺寸/推理协议 → 冻结并提交 → 查看任务 → 同图比较 → 独立GT/复核 → 正式报告/导出（按安全开放状态）。
- 模型组合清楚区分模型摘要、架构、类别、输入尺寸、推理置信度、NMS IoU、显示阈值；改变显示阈值只过滤可见框，改变实际推理协议应重新运行。相同图片和相同协议方能直接比较；不同模型类别范围及成功样本覆盖必须清晰标明。
- 桌面双图/多图与单图切换均可；同一 sample_id 同步翻页、缩放、平移，模型结果各自图层和颜色，不显示未核验的图片或框。顶部样本位置为整批全局计数；有预测但低于查看阈值提示隐藏框数量，不冒充无目标。
- 历史列表分页、搜索、状态及结果可追溯；导出保留原始文件名、样本ID、权重摘要、成功/失败、零框等，CSV列一致。批次/运行状态区分待运行、部分成功、取消中及失败。
- R16记录的人工复核、独立GT写入、正式报告创建、失败重试四个接口关闭状态，必须先按当前提交复核；若仍关闭，完整需求未满足。临时只读时整个相关编辑区不可制造假操作，恢复需要成员/摘要/权限/版本/事务及回执安全，不可只移除拒绝条件。
- 补查125/500图跨页、30+历史批次、8运行组合上限（按当前后端核实）、不同尺寸、零框、全失败、部分失败、冻结原图置换、并发、丢响应、切项目、关闭重开、独立GT标注状态。保持独立母模型评测素材与正式训练/算法Test用途隔离，不偷用历史GT作评测真值。

### G06 素材库、文件夹/批次、选择及素材治理

- 采用分类/文件夹、搜索筛选、图库/列表、详情组合；主图片区占主要空间。选中与 hover 边框清楚但不遮图，文件名/标签/来源适量展示，原图预览及下载入口可用。
- 跨页选择需同时显示当前页数量、全部选中数和排除数；用户明确选择「当前页」或「全部筛选结果」，禁止含混。切筛选时明确保留/清除何种选择，冻结后基于正式引用，不枚举几万ID到 DOM。
- 批量重命名、归集、删除、标签/状态、素材批次治理、数据集关系等实际存在操作全部纳入清册；删除前明确引用及不可用原因，部分成功列出未完成项。原图与缩略图分开，不拉伸、不展示假的替代图。
- 图库列数随容器变化，卡片比例稳定，懒加载避免布局跳动；底部批量栏不挡最后一行。详情抽屉关闭后回到原图和滚动位置。
- 补查真实缩略图、坏图、无标注、正式/候选GT、长文件名、21万余素材、20k/30k冻结、跨页选择及排除恢复、删除失败、旧响应、并发、素材摘要变更。正式计数与页面选中值一致。

### G07 公共负样本池

- 按正式项目公共池规则组织，不让多个历史入口生成不同的归属合同。分类树/多分类/未分类、日期和搜索可用；图库主区保持与素材库统一，负样本标识易识别。原算法视图如存在，按实际合同提供明确范围说明。
- 转入、转出、分类、批量操作、原图及来源都可追溯；已有正式GT时先预检并展示影响范围、GT版本及素材；确认清理与保留历史标注分开说明；确认过期必须重新预检，不得清理新标注。
- pending/completed/部分完成分别展示，恢复同一操作而非重复清理；清理后以正式GT及池成员状态核对。负样本只能参与Train，不可进入正式 Test/测验；训练选材中要显示独立数量和用途。
- 补查批量和单张、跨页、排除/恢复、分类更改、正式GT冲突、并发、断网、同操作编号重放、任务部分成功。没有正式确认的清理操作不可执行。

### G08 图片上传、ZIP导入、文件夹归集和上传任务

- 使用清楚的文件选择、队列、进度及用途分区：普通正样本、负样本、独立评测素材等实际合法用途明确。ZIP内目录、标签映射、正负混合、文件夹归集、稍后处理等原业务不可因简化UI丢失。
- 批量上传优先展示总体进度和失败数，详细失败文件按需展开，支持按正式合同恢复。ZIP预览中标签映射表、类别顺序、未标注数量、无标签及归类冲突可读；无标注独立评测ZIP仍能查看，不能凭空创建GT。
- 大文件及长文件名局部滚动/省略+完整查看；底栏取消/开始/确认可达。关闭弹窗与取消上传分开；页面刷新恢复任务身份和已确认范围，不自动重新上传全部。
- 补查同名、坏ZIP、路径/权限、大小限制、重复、部分失败、上传后丢响应、稍后处理重试、任务列表回查及完成数量；保留正式数据用途、引用和防泄漏红线。

### G09 视频切帧、暂存帧、入库

- 保留原切帧模式及参数，不强行全部展示；根据模式显示有效参数和单位，视频信息与时间范围清楚。任务进度、取消中、失败及0帧真实显示。
- 暂存帧以图库展示，支持原图查看、来源时间戳、选中、批量归集和用途确认；与普通素材选材体验一致。切换任务不要残留旧帧或错误选择。
- 补查短视频/长视频、异常编码、参数边界、切帧失败、重复归集、取消、刷新、原文件指纹和正式回执；视频上传恢复沿用已有安全机制，不降低文件身份校验。

### G10 人工标注（专业画布）

- 左侧素材队列，中间原图大画布，右侧标签/框检查器，顶部工具、底部保存与上一下一。画布为核心，不套普通小弹窗；侧栏可折叠，缩放、平移、适配、撤销、删除、快捷键和全屏保持成熟路径。
- 标签名称、class_id、颜色、正式GT与当前草稿明确；可选择、移动、缩放、调整框；画布坐标按真实原图变换，不随 CSS 裁剪错位。按输入框焦点抑制全局快捷键。
- 有未保存修改离开需提示；保存与继续切图等待正式回执；冲突时展示GT版本变化，不覆盖他人标注。零框的正式确认与没有标注明确区分。
- 补查超大/小图、横竖图、EXIF、全屏、100/200%缩放、重叠框、边界框、长标签、多窗口、保存丢回执、刷新草稿；正式GT版本及样本摘要可核对。

### G11 AI预标注创建

- 保留旧端专业创建布局：模型及状态、任务/类别、Prompt、阈值及参数、正式选材、摘要、确认。常用参数先显示，高级参数折叠；Prompt可编辑预览，真实模型及适用范围就近显示。
- 素材选择使用统一选材工作台、冻结和跨页排除；提交摘要显示正式对象和范围，不为减少步骤删除预检。创建受理后查看任务状态，不提前写正式GT，不把试标注当任务成功。
- 补查模型停用、无模型、凭据失败、特殊模型参数、长Prompt、20k选材、重复提交、结果未知、批量部分失败，及真实回执恢复。旧版原有的试标注和诊断功能按实际入口保留。

### G12 AI审核、自动清洗与候选治理

- 保留左侧队列、主画布、右侧检查器；图库批量选择和单图精细审核都能操作。预测、人工修改、正式GT使用不同颜色及文字语义，不把候选框显示为已入库。
- 审核通过、拒绝、歧义、转移及批量入库按现有正式状态机，记录范围和进度；底栏主按钮可见，不覆盖素材最后一行。审核后的下一张规则明确，失败保留原上下文。
- 自动清洗/质量检测按其独立用途展示操作和结果，不能用AI审核列表替代所有清洗业务。补查筛选、跨页、重复选中、旧GT冲突、多窗口、失败、部分成功、撤销与确认；批量选择与实际正式成员一致。

### G13 AI模型配置、凭据、诊断及Prompt

- 模型配置按提供方、模型名、服务地址、坐标合同、启用及默认状态分组；敏感输入遮罩，保留/更新凭据语义清楚，不将明文写浏览器存储、日志、截图或报错。测试模型和坐标诊断使用正式配置身份。
- 诊断在编辑上下文就近展示，长报告折叠，失败给具体处理路径；不以模型连通冒充坐标正确。Prompt独立列表、搜索、编辑、预览、复制、删除和真实回执。
- 补查停用模型、无凭据、坐标未确认、协议差异、长名称/查询描述、未知保存、删除/启停失败、刷新；只有正式读回证明才显示保存成功。

### G14 标签目录、统一及完整性审计

- 保留编码、显示名称、颜色、快捷键、别名及引用统计的清楚表格；原有正/负样本等统计维度按正式口径展示；长别名摘要可展开完整查看。
- 标签统一支持原有逐行入口及来源预选，明确目标类别、影响范围、冲突和历史ID；批量操作有预览和确认。别名分隔符、大小写及中文映射保持历史业务兼容，不能静默合并类别ID。
- 审计任务自动刷新按正式状态，失败和修复回执可查；删除严格保留引用保护。补查空标签、重复编码、长中文、大小写、快捷键冲突、审计/修复、未知回执及并发，原始GT和版本引用不能破坏。

### G15 首次训练、训练参数与策略（重点）

- 沿用成熟的分步配置路径：算法/资源及训练基座 → 训练/验证/测试素材及类别 → 参数、兼容性诊断、正式摘要与创建；不机械改成通用超长页面。摘要随实际配置更新，不重复输入，技术详情默认折叠。
- 无正式版本时选择合法母模型；公共与算法专属候选按用户已确认合同及正式后端准入统一；切本机/集群时统一算法资格，单一模型选择器显示架构、类别、来源、资格、节点状态和阻断理由。不因默认文件名匹配而错误选择第三方同名资产。
- 原始类别ID、项目标签、模型输出名称、智能迁移/初始化策略分别显示；高级标签可折叠，但类别映射、ID顺序、大小写、中文映射、继承保护必须可操作。迁移预览与正式提交合同完全一致，执行成功以后展示真实初始化回执，不把计划当结果。
- 训练素材仅从用户正式选中集和负样本池取得。负样本独立计数，仅Train；同算法历史Train终身排除Test。选材工作台有全局计数、冻结身份、排除/恢复及跨页；禁止因界面简化取消精确成员校验。
- 参数分基础、资源、增强、高级等现有业务组；默认值、范围、单位、步长精度明确。最长训练时长0代表不限制（按现有产品合同），0.5小时及0.0005权重衰减不被静默舍入。训练策略独立编辑支持未保存保护、恢复默认确认及正式 revision。
- 底栏「核验/下一步/创建训练」始终可达，错误定位到具体区块；禁止重复提交、草稿变化导致确认失效、未知回执恢复。补查无版本、有版本、80→2类、同类不同语义、非法候选、资源切换、负样本、固定Test、长列表、慢请求、保存/重载、参数边界、账号变化和原请求恢复。

### G16 迭代训练、版本继承及历史Train

- 有正式有效版本时使用只读继承基座卡，版本名、权重、继承类别、来源及实际就绪状态清楚；不要出现公共母模型可任意替换的假选择器。PT未就绪给正式获取、诊断或核验入口，不绕过准入。
- 历史Train选择用专门工作台，展示历史版本、快照、当前合法/失效素材、过滤原因、来源策略、分页及冻结引用。历史成员不是当前所有素材的简单列表；变更策略须明确确认。
- 继承技术详情不应撑开主表单产生巨大空白；完整ID/SHA可展开/复制；新标签与继承标签清楚区分。补查历史文件删除/变更、进入负样本池、固定Test、版本回退、下载失败、非法来源、快照与Task身份、同来源草稿恢复。

### G17 训练任务、日志、资源及结果恢复

- 列表紧凑显示算法、任务号、模式、资源、阶段、实际进度、已用/预计时间、状态和常用操作；日志、资源指标、失败原因、版本产物在详情按阶段展开。
- 正式状态机映射完整：排队、资源等待、准备、运行、恢复、取消中、部分成功、失败、完成。剩余时间不能以0或虚假估计冒充；日志支持复制、搜索、自动滚动开关，切换任务不串日志。
- 停止/取消/恢复等实际存在操作以正式状态和权限为准，禁用有原因；确认后显示请求受理与后续结果。补查0%长等待、失败、停止中、Worker/Agent断开、初始化回执、有效PT、刷新、重复操作、资源变化和历史1000任务分页。

### G18 训练报告、模型版本报告及可信指标

- 概览使用少量关键指标、训练配置与数据规模；曲线、分类指标、评测、错误样本、正式产物及技术证据分区导航。图表尺寸随容器变化，图例可读；报告长内容不靠整页堆成几十个同类小卡片。
- 明确 Val/Test、样本覆盖、类别范围、模型版本及协议；缺失指标显示未计算/不可用，不造0值。初始化计划与实际迁移证据分开；报告下载及版本产物的SHA和正式身份可查。
- 补查单轮/500轮、无曲线、部分评测、长类名、极值、失败任务、历史报告、截图与实际数据；错误样本入口与正式评测结果一致，不从冻结Test直接写回训练。

### G19 正式独立算法评测、场景实测与样本复核

- 区别于母模型评测，正式算法评测绑定算法/版本、独立Test、正式评测协议和结果；筛选、跨页、同图比较、FP/FN诊断、GT/预测图层、报告和导出专业呈现。
- 样本计数为全量位置，原图、GT、结果摘要和检测框严格对应；显示阈值与实际推理协议不同。报告指标可解释且可比较，缺类/失败/无GT/覆盖不足必须明确。
- 场景验证与报告/版本比较入口按实际业务分层，不将模拟场景结果冒充正式评测。任何复核或反馈均不得绕过冻结Test隔离。同算法历史Train终身禁止进入该算法Test，负样本不作为Test；补查130张跨页、无目标、无标注、多个版本、过期证据和真实正式回执。

### G20 在线反馈、难样本挖掘及正式采纳

- 展示来源场景、素材、对应模型版本、预测证据、人工确认、当前GT与历史GT；待确认/已采纳/拒绝/冲突/部分完成分清。难样本推荐不是自动正式训练数据。
- 用户核验后明确本次用途及影响范围；GT写入、素材采纳和反馈状态必须有正式回执或可恢复中间状态。冻结评测素材与历史证据不足的样本不得绕过保护。
- 补查误报/漏报、同图多反馈、并发、GT变化、已采纳、正式评测来源、响应丢失及重放；UI可展开实际证据，不能用单个「完成」状态遮蔽部分写入。

### G21 模型转换、数值验证、实机验证及模型交付

- 流程：正式源PT/ONNX及版本 → 目标类型/芯片/资源 → 输入尺寸/精度/CSC及高级参数 → 服务端解析与确认 → 创建任务 → 阶段日志/产物 → 数值验证 → 设备验证 → 正式登记及交付。不同实际支持的目标格式适用字段按正式能力显示，不出现无效选项。
- 转换配置摘要清楚呈现用户请求与后端实际生效参数；技术详情折叠。BM1688等芯片的精度、输入、颜色空间及实际执行位置分别展示；编译成功不能冒充实机通过，验证未执行就显示待验证。
- 数值验证展示真实样本及阈值、输出对照、误差与结果证据；失败后按同一原文件摘要重试；产物下载和登记核验源/目标SHA。创建/核验/重试互斥，账号和项目作用域独立，异常回执不能直接清除。
- 补查 SDK缺失、源权重不就绪、不同目标/精度、错误参数、CSC、空检测、数值通过但实机未验证、失败与部分结果、停止、重复请求、408/429、刷新恢复。不得降低已有模型来源/正式登记保护。

### G22 新畅联平台对接、数据同步、迁移、发布及回退

- 业务分区：连接/配置、算法和版本同步、映射、权重下载与登记、转换记录、发布及对账、历史迁移。避免4100px级的所有功能纵向堆积；顶部子导航可定位，重要状态真实显示。
- 本地与远端产品/版本/权重ID分别呈现，用户可复制完整值；正式来源及发布时间、同步状态、冲突和待核对清楚。映射不凭同名推断身份。
- 发布前显示正式版本及产物范围、验证状态和影响；等待受理和最终远端回执分别呈现，失败后核对原操作身份。回退联动按正式合同，迁移预检、任务、取消/重试及结果独立，避免重复创建。
- 补查未登记、下载失败、远端不一致、无有效PT、重复发布、权限/凭据、网络失败、部分完成、对账、回退、历史迁移，真实新畅联和OSS仅授权环境执行，CI 使用隔离服务/测试证据且注明。

### G23 存储管理、导入、扫描及引用治理

- 存储源列表清楚名称、类型、连接状态、是否默认、使用及引用；配置编辑和连接测试为独立动作。真实写读删除测试需确认；凭据安全遮罩、不存明文；技术路径完整可复制。
- 存储扫描/导入按任务及批次展示，路径授权、重复文件、失败与恢复可见。删除前必须核对真实引用及影响；不把连接失败当作资源不存在，也不为美观删除引用明细。
- 补查存储离线、目录无权限、对象缺失、引用、启停、默认源、长路径、删除冲突、未知回执及批量部分完成；不要用清空本地状态解决正式存储问题。

### G24 服务节点、算力、训练/转换环境及调度

- 节点状态在线/离线/未知/未上报分清；展示资源真实能力、设备、队列、Agent心跳和诊断。资源利用率未知不填0；复杂环境详情按需展开；页面保留刷新和任务定位。
- 训练环境、转换环境、SDK/工具链、节点管理和母模型安装各有明确用途。节点安装/轮换/探测的权限、确认、失败恢复及操作回执保留；禁用原因必须可见。不得因 UI 调整将所有环境故障归因于用户配置。
- 补查无节点、无GPU、资源不兼容、离线、心跳变化、重复安装、任务代次、Agent故障、取消、资源调度与跨端候选规则一致；只读真实生产检查须单独授权，不在本规范中执行。

### R21.5.1 横切及容易遗漏的额外入口（DISCOVER）

除上述24域，必须单独发现以下实际存在的入口：错误/403/404/无项目页、全局通知/任务浮层、所有详情及技术证据展开、所有空状态和部分失败面板、浏览器返回与外链跳转、权限/管理员配置、首次引导、下载/导出进度、批量操作记录、数据迁移历史、独立演示系统的链接边界、旧版嵌入容器的 mount/unmount、第三方组件生成的二级弹层及快捷键帮助。若某类入口当前没有，记录 N/A 和原因；不得凭此清单虚构已存在或强制新增无需求模块。独立业务演示系统不是训练平台功能已原生完成的证据，也不擅自改其业务内容。

## R21.6 流畅度、性能、状态与异常恢复（所有入口适用）

### 6.1 交互响应和动效

| ID | 目标 | 实施及测量方式 |
|---|---|---|
| UX01 | 按钮、选择、菜单立即有反馈 | 本地可见反馈建议100ms内；业务网络耗时独立展示，不等待接口结束才显示按下/加载状态 |
| UX02 | 页面切换顺畅 | 复用导航框架、按需加载业务模块；已取得合法数据保持稳定，加载占位与目标布局相似；不闪白、不整页重绘 |
| UX03 | 弹窗开关自然 | 轻量 opacity/transform 动效，建议160–220ms；关闭不等待长动画才恢复焦点；复杂画布不做大面积模糊动画 |
| UX04 | 展开/折叠稳定 | 只更新对应区域；避免因右侧技术详情展开把全页拉高；关闭后恢复合法滚动和选择 |
| UX05 | 搜索/筛选稳定 | 可按业务使用200–350ms防抖、Enter立即查；先失效旧请求再发新请求；保留输入焦点，不重复请求同一条件 |
| UX06 | 分页及虚拟化 | 正式服务端分页，游标在成功后提交，虚拟行稳定key；加载不清除合法选中，滚动不无限重复加载 |
| UX07 | 图片及时呈现 | 真实缩略图、懒加载、可见区优先、并发上限；原图按需读取；图像容器预留比例，避免CLS |
| UX08 | 图表/画布连续 | resize节流、复用图层、只更新必要部分；操作保持帧间一致，缩放/平移不触发重复远端读取 |
| UX09 | 状态更新不抢操作 | 轮询只更新任务相关状态，保留当前页、当前样本、滚动、选中、输入及焦点；页面隐藏/退出后停止不必要轮询 |
| UX10 | 后台任务真实 | 长操作可离开并通过任务中心回查；关闭弹层不等于取消任务；取消必须真实回执 |
| UX11 | 失败可恢复 | 重试保留原输入和合法冻结范围；明确拒绝与未知受理不同；同一操作ID安全重放，不静默新建 |
| UX12 | 连续操作不泄漏 | 重复开关工作台、前进后退、切项目、关闭弹层；检查监听器、定时器、请求、图表及画布资源释放 |

禁止为了速度先将状态写成成功再异步核对；乐观更新仅适用于可安全回滚的本地/低风险操作，且真实错误必须恢复。不得对正式GT、模型登记、训练、转换、远端发布和负样本确认使用无证据乐观成功。不要用 setTimeout 假进度、动画强制延迟请求或无限 loading。

### 6.2 性能预算（建议初始产品目标，非现有性能实测）

- Web Vitals 参考目标：LCP ≤2.5s、INP ≤200ms、CLS ≤0.1，按官方口径在真实用户体验数据第75百分位评估；实验室 Trace、单次合成测试不能冒充现场分位数。
- 项目级隔离 CI 初始目标：固定数据、浏览器、硬件与网络条件下，轻量本地选择/菜单/输入响应 P95 ≤100ms，普通路由数据就绪后到主操作可用 P95 ≤500ms；大图、图表、模型计算、网络、后端执行单独测量，不承诺所有真实任务在该时间内完成。
- 已有性能回归阈值优先保留。新增视觉若使稳定基线可操作时间 P95 明显回退（建议初始复核阈值 >10% 且 >50ms），必须分析并记录，不能以 CI 噪声或任意数值直接判定故障；同环境至少多次采样并保留原始指标，明确冷启动/热启动、fixture、网络条件。
- 21万余素材、110算法、1100版本、1000历史任务以及20k/30k冻结场景按历史项目目标保留。大列表正式分页、受控懒加载及稳定选择；不得一次渲染全量图片、将整个数据集放前端或为美化弱化精确成员合同。
- 大毛玻璃区域、叠层动画、超大图片、全页重绘、未释放 canvas/图表及重复事件监听重点使用 Trace 复核。用户请求快速响应不代表忽略安全校验或砍掉必要字段。

### 6.3 全平台统一异常状态及操作反馈

继承 R20 的 HTTP、账号作用域和正式回执规范。新增/未审计模块必须套用相应语义，而不是自行发明不一致的异常行为。每个可写入口必须具备：正式操作对象、权限、确认范围、提交前身份、等待/受理/执行/终态、明确拒绝、未知结果、部分成功及恢复。

| 状态/情况 | 视觉与交互 | 必须保护 |
|---|---|---|
| 初始/慢加载 | 真实骨架、明确正在读取；页面仍可安全返回 | 不显示假零值、假空列表 |
| 刷新/后台轮询 | 轻量指示，不清空合法数据，必要时标注上次更新 | 当前页、输入、选中和焦点不丢 |
| 空结果 | 说明无数据或无匹配；提供创建/清除筛选/返回 | 不把错误、权限不足、未加载伪装为空 |
| 禁用/未开放 | 文案或附近提示原因及解决入口，不能只灰掉 | 关闭的GT/报告等不能保留假编辑入口；禁用原因可键盘读取 |
| 草稿变更 | 适用页面显示未保存提示，保存/放弃/继续编辑 | 敏感凭据不持久化；切换账号/项目/算法身份隔离 |
| 提交进行中 | 按钮加载、避免双击，保留原操作ID；可查看进度 | 不能以新操作覆盖原请求 |
| 正式受理 | 显示任务号/操作号、进入任务详情 | 不提前标记完成 |
| 确定拒绝 | 具体错误及可执行纠正方法 | 只有正式合同确认拒绝才解除原请求锁 |
| 结果待核验 | 持久提醒，核对原请求和受控重试 | 刷新、离开、断网后仍可恢复，避免换ID重复写入 |
| 部分完成 | 成功/失败/待恢复数量、逐项原因及原回执 | 不展示整批成功；不重复已完成部分 |
| 正式完成 | 以权威身份读回确认，提供结果及后续入口 | 不混淆GT清理、安装、数值、实机、发布不同完成层级 |
| 会话/权限变化 | 清楚说明并引导重新认证/切项目 | 陈旧请求失效；服务端权限必须重新核验；无跨账号草稿/操作串用 |
| 网络异常/HTTP异常 | 保留真实状态码和安全脱敏错误；HTML/空体也正确分类 | 不将所有4xx视为未受理；不把SyntaxError作为用户提示 |

## R21.7 全站运行测试及视觉验收方案（必须形成可追溯证据）

### 7.1 统一 fixture 和场景矩阵

针对 R21.1 清册中的每个页面、弹窗及适用控件建立如下测试轴。采用覆盖式组合而非不必要的全笛卡尔积：所有核心业务至少覆盖正常、关键异常、权限、范围变化及一个小窗口；高风险写入及专业工作台增加完整边界和并发。必须记录不适用原因，不得省略未覆盖项。

| 轴 | 具体值/场景 |
|---|---|
| 入口 | Legacy、SPA、Embedded（实际适用） |
| 视口 | R21.3 桌面、紧凑、大屏、窄窗、支持的移动及缩放；CI PNG 核对真实像素尺寸和DPR |
| 数据 | 0/1/满页/跨页/长中英文名称/80类/多状态/异常值/真实图片/坏图/规模夹具 |
| 控件 | default、hover、focus、pressed、selected、disabled、loading、open、error、partial、unknown |
| 网络 | 正常、慢响应、乱序、断网、代理非JSON、401、403、409、408、429、明确拒绝、响应丢失 |
| 生命周期 | 直接进入、上游进入、刷新、前进后退、切项目/算法/账号、关闭重开、重复挂载、未保存修改 |
| 权限/资源 | 有权限、无权限、只读、停用、在线/离线/未知、正式产物存在/缺失 |
| 正式业务 | 单项、批量、冻结引用、预检范围变化、幂等重放、并发、恢复、回执与读回 |
| 键盘/无障碍 | Tab/Shift+Tab、Enter、Escape、方向键、焦点恢复、文本缩放、减少动效、触控等适用路径 |

### 7.2 防溢出自动检查参考（Playwright 示例；需接入实际路由和测试夹具）

下列示例不是已经执行通过的测试。它用于发现页面根横向溢出以及关键按钮是否在视口内；必须配合实际可操作性、裁切父元素、滚动、键盘和截图检查。允许宽表/画布在自己的容器内局部滚动，不为消除报警将整个页面 overflow hidden。

```ts
// 示例：每个实际普通路由在等待真实就绪后调用，专业画布例外按单独清册验收。
async function assertNoRootOverflow(page) {
  const m = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    document: document.documentElement.scrollWidth,
    body: document.body.scrollWidth,
  }));
  expect(m.document, JSON.stringify(m)).toBeLessThanOrEqual(m.viewport + 1);
}
async function assertReachable(page, locator) {
  await expect(locator).toBeVisible();
  await locator.scrollIntoViewIfNeeded();
  await expect(locator).toBeInViewport();
  const b = await locator.boundingBox();
  const v = page.viewportSize();
  if (!b || !v) throw new Error('missing geometry');
  expect(b.x).toBeGreaterThanOrEqual(-1);
  expect(b.y).toBeGreaterThanOrEqual(-1);
  expect(b.x + b.width).toBeLessThanOrEqual(v.width + 1);
  expect(b.y + b.height).toBeLessThanOrEqual(v.height + 1);
  // 只针对应当可操作的按钮。实际 click 应在隔离业务数据上执行，核对正式回执。
  await locator.click({ trial: true });
}
```

补查方法：对已标记的关键布局容器读取 client/scroll 尺寸、computed overflow、bounding rect 及祖先裁切边界，明确是否是允许的局部滚动/省略。不要对所有元素无差别断言 rect 在视口内（页外正常滚动、隐藏、Portal、动画、虚拟化会产生误报）。正常文字不得因固定高度被截；可省略内容必须有完整查看方式；重要按钮在滚入可见后应完整可达。检查 fixed/sticky 元素遮挡时，使用真实点击和键盘焦点移动验证，而不只看矩形。

验收需覆盖：80–150字符英文文件名、长中文、64位摘要、超长URL及错误栈；满页数据、50+标签、200+选项；关闭/展开所有侧栏；弹窗嵌套下拉/日期/Tooltip；底部最后一行；缩放和不同字体。自动发现异常后保留定位、截图、容器和尺寸，人工判断真实缺陷或合理例外。用户所说的「不要溢出」是禁止非预期越界、遮挡、裁切、页面横滚，不是禁止数据表和原图的必要局部滚动。

### 7.3 视觉基准的建立与比较

1. 先冻结合格旧版同数据截图；旧版确有缺陷则明确记录，不把有异常提示、无真实缩略图或故意失败状态的截图当正常基准。新功能无旧版等价页面时依据本章专用规范建立人工审核基准。
2. 使用统一浏览器版本、OS、中文字体、DPR、CSS viewport、缩放、fixture、数据状态、主题及时间；固定动态时间或真实可变区域，截图前等待字体/图片及布局稳定。
3. 为每个实际页面保存首屏、必要的全页/区域、主要弹窗、下拉、工具条、操作中、空态、错误态、选中、长内容及窄窗口截图。截图文件名包含入口、页面ID、状态、viewport、DPR和SHA，校验PNG真实尺寸而不是文件名。
4. 使用 Playwright `toHaveScreenshot` 或等价像素比较，先人工批准基准，再使用合理的局部容差；不能覆盖失败基准来使CI通过。允许因明确的改善留白、布局、视觉层级产生批准差异，记录原图/新图/差分、理由、涉及业务及审批。像素阈值用于同基准重复运行，不强制两种不同但认可的布局像素完全相同。
5. 截图动态区域 mask 仅限不影响判断的时间戳等；禁止 mask 业务错误、表格、按钮、真实图片和整个主工作区。可用性验证须实际点击及读回正式业务数据，截图通过不代替功能。
6. 对每个关键页面检查视觉评分维度：层级、对齐、密度、留白、色彩、文字、控件状态、画布比例、滚动、动效；不通过必须有具体原因和修复前后证据，不靠笼统的「好看」评价。

### 7.4 人工视觉评审卡（每个页面/工作台一张）

| 评审项 | 通过标准（建议要求全部适用项通过） |
|---|---|
| V01 一眼可懂 | 当前页面、业务对象、核心动作清楚，不需猜测下一步 |
| V02 主次层级 | 主操作突出，次操作与危险操作区分；不重复标题/选择器 |
| V03 对齐与间距 | 表头、字段、按钮、图标沿合理网格对齐，无随机间距 |
| V04 留白 | 无功能性空白、大片重复卡片或强制等高；保留必要呼吸感 |
| V05 色彩 | 主色一致、状态文字可识别、实际背景对比合格 |
| V06 字体 | 主要文字可读，辅助不极小或过浅；数值单位明确 |
| V07 图像/图表 | 原图清晰、比例正确、图表图例及曲线可读，预测框证据准确 |
| V08 无溢出 | 主要内容、关键按钮、浮层不越界或裁切，局部滚动合理 |
| V09 交互连贯 | 搜索、翻页、展开、返回、关闭、切项目符合操作预期 |
| V10 异常体验 | 加载、空、失败、未知、部分完成有真实原因与恢复入口 |
| V11 毛玻璃与动效 | 浮层层级明确、动画克制，不影响清晰度、速度或操作 |
| V12 双端一致 | 同业务语义、核心路径、公共控件视觉语言一致；合理优化有记录 |

禁止计算平均分掩盖严重问题。任一关键功能、操作可达性、数据安全、真实身份、关键文字被裁切或严重遮挡失败时，该页不通过；视觉偏好分歧单独记需审批优化，不混淆为功能故障。

### 7.5 可访问性与操作完整性

- 以 WCAG 2.2 AA 相关要求为基础：普通文本对比度至少4.5:1（合格大文本可3:1），必要非文本控件及状态边界按3:1要求核对；目标尺寸最小24×24 CSS px或适用间距/标准例外；可见焦点不得被作者创建内容完全遮蔽。项目建议主按钮及常用热区更大。
- 重要信息不得仅依赖颜色、hover或动画；输入字段具有名称与错误关联；提示状态适当使用 live region；图标按钮有 accessible name；键盘流程可用，专业画布按实际功能提供等价操作路径及说明。
- 使用 ARIA 快照及 axe 等自动检查作为辅助，结合人工键盘、实际焦点及业务运行。自动无障碍检查通过不等于WCAG认证；没有执行真实测试不得声称合规。

## R21.8 实施顺序、整改批次与终审退出条件

### 8.1 建议执行批次（按当前真实 SHA 复核，避免重复修已修项）

| 批次 | 范围 | 必须交付的结果 |
|---|---|---|
| R21-A | 全局安全、HTTP、账号隔离、正式回执 | R20 等有效P0/P1合同与反例修复、隔离故障测试、保留原有保护 |
| R21-B | 母模型资产、公共资格、扫描、安装、训练基座及迁移 | 单一准入与选择器、两端入口、确认范围、正式状态、完整类别及节点证据 |
| R21-C | 母模型评测、算法评测、负样本、历史Train、在线反馈 | 正式冻结及GT/数据保护；未开放功能安全恢复或用户批准延期；真实双端工作台 |
| R21-D | 训练创建/策略/任务/报告、模型转换/交付/新畅联 | 正式合同、精度、原请求恢复、数值与实机证据、独立发布状态 |
| R21-E | 素材、导入、视频、人工标注、AI审核及配置、标签、存储、节点 | 原有业务逐一承接并优化专业布局；覆盖未审计功能 |
| R21-F | 公共设计系统、应用框架、控件及所有弹层 | 统一毛玻璃、Token、间距、中文控件、键盘和滚动所有权；防溢出专项 |
| R21-G | 全站 DISCOVER 清册收口、视觉基准及规模性能 | 三端所有实际入口与控件；截图及差分；视口/长内容/异常/权限；真实回执证据 |

A–G 是建议依赖顺序，不要求开发机械等待一批完成才做任何可独立任务。可一次完成多个相关专项，但每批有明确提交、测试和回执，禁止无关重构。设计与业务 Owner 相互依赖时先冻结合同；公共样式可与模块整改同步，但最终须跨端复验。未授权修改版本、合并PR、打Tag、部署、触及生产、远端新畅联和OSS均不在本设计规范范围内。

### 8.2 每批交付模板（必须可供独立审计）

```text
基线 SHA / 最终 SHA / 远端一致性 / PR 状态
本批对应历史有效问题 ID + R21 规范 ID
实际改动文件、真实 Owner、行为变化及未改变的业务红线
实际适用入口：旧版、SPA、嵌入；各自功能结果和N/A理由
未审计发现新增入口及控件ID、已检查状态、剩余阻断
整改前/后截图：相同fixture、viewport、DPR、状态；批准的视觉差异
实际请求/正式回执/读回及异常恢复；明确测试层级、数据是否模拟
防溢出检查结果、局部滚动例外、留白与文字对比复核
测试命令、CI run/job、精确SHA、成功/失败/跳过、失败根因
性能证据、原始指标和对比环境（适用时）
未完成事项、需产品确认的合同、硬件/环境阻断及后续验收步骤
```

### 8.3 最终验收门（全部通过方可宣告完整）

| 门槛 | 通过条件 | 不允许替代 |
|---|---|---|
| E1 业务完整 | 全部实际旧版/SPA/嵌入入口和操作能力与已确认需求一致；原有功能无回退，未知入口清册闭合 | 跳旧版、隐藏按钮、删除原测试、无理由N/A |
| E2 正式身份及安全 | 所有写入、冻结、GT、模型、任务、评测、转换、发布以正式 Owner 和权限回执核对 | 仅HTTP200、模拟成功、字段同名、客户端假状态 |
| E3 可操作性 | 正常、边界、禁用、加载、错误、未知、部分完成、恢复、键盘、页面切换均有实际运行证据 | 静态标签数量、force click 正常路径、只截图不操作 |
| E4 视觉和留白 | 各页、弹窗及关键控件同数据截图；毛玻璃、层级、密度、留白、颜色、字体、动效符合批准设计 | 模板化美化、只改CSS颜色、全站统一超大卡片 |
| E5 防溢出 | 目标桌面/窄窗/缩放与长内容矩阵通过，关键控件完整可达，局部滚动例外明确 | 全局hidden、缩小文字、删列/按钮、假截图尺寸 |
| E6 性能 | 规模、可操作时间、交互、重绘、请求、资源释放及既有回归门通过或明确批准例外 | 不同环境直接比较、只用空数据、模拟速度冒充生产 |
| E7 测试可信 | 精确SHA上真实CI、必要的隔离后端/Worker证据、截图/Trace、回执；区分层级 | Workflow绿色冒充功能全部覆盖、扩大skip、无证据通过 |
| E8 可追溯交付 | 未审计范围已补齐、历史有效缺陷有状态与证据、明确所有延期和真实阻断 | 仅报告篇幅、静态百分比、开发自称完成 |

安全或用户明确需求未通过时不得发布为完整版本。明确关闭的功能如需延期，必须由用户正式确认，且前端不提供误导性假交互；没有用户批准的延期不计通过。外部硬件和生产验收若因环境无法执行，标 BLOCKED 并说明；不能把缺证据改成 PASS。

## R21.9 参考规范与证据来源

### 项目来源

- R20 原文件及其内嵌的 R12 路由/组件清册、R16 母模型评测关闭状态、R17 双端矩阵、R18–R19 实际 CI 截图与浏览器测试证据、R20 HTTP/作用域/恢复反例。本章是基于这些记录编写的后续产品及验收规则，不是重新运行全部代码所得。历史状态仍需对当前实际 SHA 复核。

### 外部官方参考（本次网页核对，2026-12-10）

1. W3C WCAG 2.2：https://www.w3.org/TR/WCAG22/ — 文本对比度、非文本对比度、焦点遮挡、目标尺寸及重排相关要求。
2. W3C Understanding Reflow：https://www.w3.org/WAI/WCAG22/Understanding/reflow — 320 CSS px 等效宽度下重排、必要二维布局例外；不要求破坏专业数据表/画布本身。
3. WAI-ARIA APG Modal Dialog：https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/ — 模态语义、焦点、键盘与关闭生命周期。
4. WAI-ARIA APG Combobox：https://www.w3.org/WAI/ARIA/apg/patterns/combobox/ — 可搜索/选择控件的键盘和焦点语义。
5. MDN CSS Grid wrapper：https://developer.mozilla.org/en-US/docs/Web/CSS/How_to/Layout_cookbook/Grid_wrapper — Grid轨道及minmax布局方法。
6. MDN Flex wrapping：https://developer.mozilla.org/en-US/docs/Web/CSS/Guides/Flexible_box_layout/Wrapping_items — Flex换行及自适应布局。
7. Playwright Visual comparisons：https://playwright.dev/docs/test-snapshots — 受控环境下的视觉基准及截图比较。
8. Playwright ARIA snapshots：https://playwright.dev/docs/aria-snapshots — 可访问性树快照作为结构回归辅助。
9. web.dev Web Vitals：https://web.dev/articles/vitals — LCP/INP/CLS及现场分位数参考目标。
10. web.dev Optimize INP：https://web.dev/articles/optimize-inp — 交互响应、测量与优化。

这些外部规范支持防溢出、无障碍、交互和测试方法。页面间距、色彩、弹窗尺寸、动效时长、模块布局、项目性能预算及批次顺序是针对本项目提出的设计决策，而不是上述标准强制要求，也不是用户已批准每个像素值的最终视觉稿。

## R21.10 本章交付及限制

本章新增 24 个业务域专用设计要求、36 类控件设计分类、20 项防溢出专项、12 项交互流畅度要求、12 项人工视觉评审规则、7 批实施建议和8个最终验收门，以及未审计区域的发现/补查/验收机制、响应式矩阵、CSS与Playwright参考。它们是规划与验收标准，不是已经发现同等数量缺陷或已完成测试。R20 原文件包括多个历史标题，按原始字节保留；文件名及本追加 R21 章节为本次版本识别依据，不改写历史记录。

本次未重新执行 GitHub 审计、浏览器、GPU、Agent、数据库、真实发布或CI，也未改动仓库。未取得新运行证据的区域全部纳入 DISCOVER 待查范围，不把计划/示例认作已整改。原始 R20 的历史缺陷、代码位置和验收证据全部保留；待开发时逐一按当前 SHA 去重、复验及关闭。最终目标：旧版、Vue和嵌入工作台均完整可用，界面好看，留白适当，控件清晰，交互顺畅，无非预期溢出，真实业务安全完整。没有实际双端和逐控件验收证据之前，仍不予最终验收。
