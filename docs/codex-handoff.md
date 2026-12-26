> **2026-11-04｜素材审计默认保留与重复扫描（定向修复，增量待办）**：用户明确决定同 SHA 不同正式 GT 默认由系统确定性保留一份，无需逐组人工选择；原冻结预览+确认、人工覆盖、保留 GT 的证据和不删除原始字节不变。新增 `AUTO_DETERMINISTIC_CONFLICT`、自动保留组数及 UI 提示；0 条实际删除的失败/取消任务不会误使前端审计过期。Node 定向 36/36、JS/Python 语法通过，Python API/Worker CI 与生产未验。**成功删除后仍需重新扫描全项目、20 万张逐图解码的问题尚未修复**；差量修订证据和安全增量投影作为 P0 独立推进。详见 `docs/MATERIAL_INTEGRITY_AUTO_KEEPER_AND_INCREMENTAL_AUDIT_2026_11_04.md`。不部署、不碰生产数据。

> **2026-11-04｜训练基础模型可见性修复待交接**：旧算法已有有效 `best.pt` 时，下拉在异步资源刷新中遭旧草稿模型赋值导致无选中项；已经在原前端 Owner 内合并唯一渲染入口，新增 Chrome 用例会验证重新加载后继承选项仍可见、不可选、`selectedIndex=0`。Node 定向与 JS 语法通过，Chrome/精确 GitHub CI、生产验证尚待执行，不更改后端/正式模型。对应需求/进度/UAT 见 `docs/REQUIREMENTS_ZIP_RAW_PT_MOTHER_MODEL_2026_11_03.md` 等。

> **最新接续 42.24.487（2026-11-02）**：从远端486 `feb5f825`、精确CI **38/38 success**接续，开发全筛选/跨页/逐张统一人工补审冻结清单；服务端逐图GT版本与来源核验、20张/批持久进度、可恢复/分页结果，保留原草稿并复检。新SHA CI待验、生产未部署。

> **2026-11-02 / 42.24.486 人工缺失 scope 本页批量补审第一段（本地已验，新 SHA CI 待验）**：克隆 `feature/external-algorithm-publishing` 时远端/本地 HEAD 均为 485 `fda473dd88e6b8fc02747ed0dd49cb4ebdc32e65`、VERSION485、干净；通过 GitHub API 准确查询 485 Actions **23/23 success**（PR20/Push3，AI Annotation Recovery 两类均成功）。486 不新建标注编辑器/GT仓储/任务中心：在原 Picker API 增 `review-scopes` 单批1–50人工补审，服务端依原 `training_material_role` 逐图比较正式 GT 实际缺失范围与声明，仅允许合法 `partial_review_scope`、来源/修订/版本未漂移；原可信 actor + `_review_training_negative` + `save_annotation` 写入已有正式 GT 的精确 scope 和审核证据，原框保留。Summary 兼容性问题页的明确本页勾选→本人确认→部分结果/错误明细→刷新预检和原草稿保持已接线，新的跨页/全量选择暂拒绝，不能宣称完成用户的全部/批量/逐张完整目标。受影响 Python Picker 36/36、正式 GT 集成5/5、完整 Node1466/1466；新 Chrome 用例在原 Picker CI 显式清单内且已被本地 Playwright 收集，浏览器二进制下载损坏故未实际运行。生产 21,163 图、30秒 Stalled、GPU 资源仍未验证；不部署/改生产数据/merge/tag/release/force push。准确 486 SHA CI 需推送后核实。

> **2026-11-01 / 42.24.484 严格历史 GT 补审任务创建冻结（准确 CI 待验）**：483 `c269d8d820de95b70f24f2ae5da978511d09bff6` 的 Actions47/47、Node1465/1465、Chrome317/317、Picker Backend95/95/Perf9/9/Chrome7/7 已精确验。484 继续原分支，无他人提交；首次允许仅显式 opt-in `per_image_required` 的 v60 创建请求携带稳定 request_id 与匹配的素材/GT 修订号，在原 Worker-safe 任务准备完成后由服务端从真实 GT 逐图计算缺失 scope，冻结每图期望修订和素材哈希；不信客户端直接提交的逐图范围，不允许覆盖既有 GT 或缩减 preview。严格候选 GET 展示本页冻结 scope，人工决议和 Worker commit 均拒超界/漂移；旧普通 AI 标注与原 request_id 回执一致。新增原 Python 文件的回归且本地 Python/Node 及准确 SHA CI 需逐项报告；不把隔离规模测试冒充生产性能。**未建立用户可用的 21k 跨页任务创建/审核 UI、人工操作人时间审计、恢复/回训练草稿**。未部署或修改正式环境；唯一专项性能台账484节。**ISOLATED TEST — NOT PRODUCTION VERIFIED**。

## 2026-11-01｜42.24.483 历史 GT 批量补审：逐图审核范围第一层持久契约（新 SHA CI 待验）

准确接续 482 `bf1b37cc3bfb7858c69d11c24d079f886c310d04` / 37/37 Actions、Node1465、Chrome317、Picker后端95/性能9/Chrome7，原开发分支与远端一致，工作区干净。483 在 `platform_core/annotation_candidates.py` 同一候选 Indexed SQLite 中持久逐图可选 `review_scope`，在 `app.py::_decide_annotation_candidates` 核对本任务有效 canonical 标签、禁止严格逐图策略隐式操作未审核页面并保护旧回执哈希；在唯一 `annotation_task_service.py::commit_candidate_decisions` 用明确逐图范围决定 formal `annotation_scope`、overwrite 与候选框 GT 准入，记录每图来源审计。保留素材 SHA、GT 版本 CAS、200 张分批、旧任务兼容和正式 Train/Val/Test 真值。先 RED 7，再新增越界候选框 RED1；相关 Python **116/116** 通过，含 **21,163 虚构 ID** 持久存储和首50/末13分页，不包含推理/生产图片/GPU/WAN。新 483 准确 SHA CI 待验。**未完成**：新严格任务创建（需冻结 request 与同请求幂等）、跨页审核队列、UI 逐图明确人工事件/操作者/时间、部分提交与返回原训练草稿；不要借用旧全任务“全部接受”来认证异质 GT，AI 空结果不能代替人工检查。生产 30s Stalled 与 21k 真实情况均未取证。**ISOLATED TEST — NOT PRODUCTION VERIFIED**，无部署/正式数据操作/merge/tag/release/force push。唯一台账 483 节。

## 2026-11-01｜42.24.482 新 Chrome 用例断言精确匹配 DOM（新 SHA CI 待验）

已核 481 准确 GitHub Picker [run 41299523203](https://github.com/jorsamj/aixunlianpingtai/actions/runs/41299523203)：real Chrome **1 failed, 6 passed**，唯一 fail 原文 `Expected substring "has-fire"`、实际卡片 `fire.jpg … 缺失：smoke`，说明后端按缺失类已过滤正确而浏览器用例索取不存在的 ID 文本。Picker Python **95/95**、隔离性能 **9/9** 通过；本批仅修正错误测试期待，仍以新 SHA 完整 Actions 为验收。

接续唯一原分支 481 `dfe8abfaef18d3314aea6a5eb0d13c36753a4313`；该 SHA 已触发 GitHub Actions，482 开始时未完成，不能声称全绿。481 原 `training-page-material-summary.spec.mjs` 把测试数据 image_id 当成诊断卡正文，实际 UI 只展示 filename 和缺失审核类别；482 在原显式 Chrome 测试文件改断言为用户看得见的合成 `fire.jpg`/`smoke.jpg`，并在模拟交互前等待 Bootstrap project 与网络 Owner 就绪。版本与资源查询字符串一并增为 482，不删场景、不降低 GT 资格或训练准入，正式代码仅静态版本标记。隔离 Python 42/42 + 56/56、Node 1465/1465 是 481 代码本地结果，新 482 SHA CI 和 Chrome 必须独立验。下一阶段先逐图 scope/持久审查证据，再接历史批量补审任务；生产 21k/30s Stalled 未证实。**ISOLATED TEST — NOT PRODUCTION VERIFIED**，不部署/改生产数据/merge/tag/release/force push。台账 482 节。

## 2026-11-01｜42.24.481 21,163 历史 GT 补审前置：按逐图缺失标签筛选（新 SHA CI 待验）

起点仅 `feature/external-algorithm-publishing` 480 `429d3dd553761403f3008258f8fec30aff541b19`、版本480、本地干净且远端未变；其准确 CI 26/26 success、Node1464/1464、Chrome317/317、Picker Backend92/92、Picker Perf9/9、Chrome6/6。服务端 `training_compatibility.py::training_compatibility_issue_matches` 纯读单一谓词按**每张图实际缺失的标准 label code**筛选，原 `compatibility_page`、修订绑定 `RESOLVE_SELECTION`、`training_material_picker_api.py` POST、`material_batches.py` 删前计划和 `training-material-summary-runtime.js` 弹窗均沿用；防止按 `smoke` 选中只缺 `fire` 的图片。UI 改条件后不继承旧跨页勾选；旧 API 无字段时行为不变；`all_issues` 明确不受筛选限制。新增真实 ASGI、Python 21,163 虚构问题、Node 与既有 Chrome CI 文件回归，准确 481 CI 待独立验收。**本版不创建 AI 任务或写正式 GT**：原 v60 AI 任务逐任务统一 labels_text/review_scope 和界面全部接受不能证明每张图审核过每种缺失类；接下来先做持久逐图缺失 scope/人员核对证据和分页局部提交，继而返回原训练草稿并重验。真实 21k、真实浏览器 30s Stalled/网络瓶颈仍未验证；**ISOLATED TEST — NOT PRODUCTION VERIFIED**，不部署、不接触生产 GT/Task/Worker/GPU/OSS/DB、不 merge/tag/release/强推。台账 481 节。

## 2026-11-01｜42.24.480 AI 补审历史正样本 scope-only 提交修复（新 SHA CI 待验）

唯一原分支起点 `1e4350550348a02621482f2b2bca9a55e4a134fb` / 479；已核 479 39/39 Actions、Node 1464/1464、Chrome 317/317，不可借给新 SHA。审计 21,163 张批量补审链发现 `platform_core/annotation_task_service.py` 对有历史正样本框、人工接受空 AI 候选、新增目标审核范围、保留旧框的 `overwrite=false` 场景未写正式 GT，任务却记已处理。原单元回归 RED，原 Owner 最小补写显式新审核范围；不根据 AI 空结果自动补 `annotation_scope`。隔离 unit/API/perf 合并 53/53，Node1464/1464，含临时正式 GT/版本/原框和 21,163 虚构素材分批及末页。下一批优先实现**缺失标签筛选→服务器冻结跨页选择→持久补审队列→逐图人工确认→回原训练草稿并重验**；v60 任务统一 `labels_text`/全任务 `review_scope` 不足以在不同图片缺失类别不同时自动推断逐图审核，禁止批量接受空结果。新 SHA CI 待独立核，真实生产 21k 数据状态与 30s Stalled 未验。不部署生产、不改正式 GT/Task/Worker/OSS/GPU/DB，不 merge/tag/release/force push。详见性能台账 480 节.

## 2026-11-01｜42.24.479 训练创建重复兼容性检查 P0 接续（新 SHA CI 待验）

起始 HEAD `964d5d06b98bc70ec6ae3af3e5bb787a67884c82`、VERSION 478，唯一原开发分支，本地与远端只读核对一致且工作区干净。原提交前检查首次有 `partial_review_scope` 时即使负样本预览没有生成凭证也重复强制 POST `/training-materials/compatibility`；新增原 Node 两测试 RED（60/61、19/20），只在已有 `training-submit` 和 `training-material-summary` Owner 传递明确 `{accepted,receiptIssued}`，新凭证/原 GT/正式创建准入不变。定向 GREEN 61/61、20/20；真实 Chrome 回归加在已显式执行的 `training-submit-lifecycle.spec.mjs`。新增 CI、全量结果和准确推送 SHA 另核，不凭旧绿色宣称验收。下一步优先大规模 GT 持久批量补审流程与真实 HAR/30s Stalled 取证，不能重复建设已有审核/请求/缓存架构。不操作正式素材、GT、Task、Worker、GPU、OSS/生产服务，不合并 main/tag/release/强推。唯一详细台账见 `docs/performance/2026-10-29-p0-followup.md` 479 节。

## 2026-11-01｜42.24.476 Picker 分类诊断覆盖最小修正（新SHA CI待核）

475 GitHub 精确 `06e6e0f1d26d466d522ab7b00b8fd0ac3e2f8407` Picker workflow `41267704715` 的真实日志显示性能阶段 `1 failed, 8 passed`，失败为 `test_negative_pool_categories_first_open_scale` 的空池HTTP200响应缺 `X-Request-ID`，不是数据库超时。根因已追溯 `platform_core/performance_diagnostics.py::_ENDPOINTS` 白名单漏了分类接口；476只增加该 GET 的精确正则并在原诊断测试中验证不会扩展至其它负样本接口。保留原规模取证测试对 Server-Timing/X-Request-ID 的强断言。475其它CI彼时未全部完成，476准确全量CI/规模数字仍待新SHA；**ISOLATED TEST — NOT PRODUCTION VERIFIED**。无生产访问/部署/正式素材或训练任务操作。

## 2026-11-01｜42.24.475 负样本分类打开时并发读取规模取证（新SHA CI待核）

准确474 `34a4c8ad4178b628fe14564316fc2f2b1a8eaf71`、VERSION474、22/22 GitHub Actions success、Node1461/Chrome316、Picker后端87/性能8/Chrome6。474新增192px合成图片真实Chrome首屏15图解码双RAF约228.3ms，20温复开P50 138.35ms/P95 153.4ms，长任务0、复开图片请求0，纯隔离非生产。475代码审计确认训练选择器每次打开并行取 `/negative-pool/categories`，原 `NegativePool.categories` SQL 子查询统计分类活跃成员；本次仅在原性能测试中新增空池、1k、10k合成关联的真实ASGI/临时SQLite 21次顺序读，并记录Server-Timing/P50/P95/字节和各缓存口径。完整新SHA CI/性能数值尚待验证，不重复生命周期、MutationObserver、角色默认defer修复。缩略图未命中用StorageManager.materialize可能补写缺失hash/size的代码风险需先隔离复现，不得直接改生产元数据。**ISOLATED TEST — NOT PRODUCTION VERIFIED**。无正式GT/Task/Worker/GPU/OSS/DB/生产部署、main merge/tag/release/force push。用户若提供脱敏HAR或预发布环境，优先对30s Stalled做端到端分段。

## 2026-10-31｜42.24.474 Picker 图片解码、首屏绘制与 LongTask 补测（新 SHA CI 待核）

473 `29855f5439be45f9ff9e6aff9c3455e2fb7e3641` 已精确验收 22/22 Actions、Node1461/1461、Chrome316/316、Picker 后端87/性能8/Chrome5；真实 ASGI 兼容性 HTTP200 路由首调用19.257ms、20温 P50 4.398ms/P95 4.699ms，非生产。474 只扩充原 Picker Chrome 测试场景和已触发的 Picker 工作流：从以往 1×1 图片仅计首屏15个请求，新增 60 张卡/确定性192×192 BMP、首次+20温复开、15图 decode 后双RAF、PerformanceObserver LongTask、匿名 JSON 7天 artifact；不以模拟浏览器长任务冒充真实生产网络、磁盘、GPU或 SLO，亦不改业务Owner。新 SHA 的实际 Chrome 数字和全部 CI 必须核对；生产 HAR 和真实缩略图/历史规模数据仍待用户提供隔离环境或脱敏材料。**ISOLATED TEST — NOT PRODUCTION VERIFIED**。无部署、正式 GT/Task/Worker/DB/OSS/模型变更，不 merge main/tag/release/force push。

## 2026-10-31｜42.24.473 训练预检成功路径补测（新 SHA CI 待核）

当前远端 472 `094b9888214a35e538780d9fb9c0ed012ee63345`、VERSION 472、23/23 Actions success、Node 1461/1461、Chrome 316/316；本地工作区起始干净。只读审计确认创建弹窗默认不启动兼容性全量预检，点击提交会强制重新校验；负样本预览/确认属显式准入动作，选材摘要按签名和取消代次保护；选择器默认 `defer_role_counts:true`，缓存页以 revision 验证。这不等于生产浏览器长任务/网络耗时已经测量。473 仅增强原隔离 ASGI 性能测试，覆盖真正成功的 compatibility POST、首次/20 温缓存、预检投影 hit/miss 与 Server-Timing，未修改业务 Owner。新提交必须核新 SHA Actions/原 Picker contracts 日志和匿名 JSON，数值现在待测；本机仅 Python py_compile 通过（无 FastAPI/pytest）。**ISOLATED TEST — NOT PRODUCTION VERIFIED**。禁生产部署、正式任务/GT/OSS/Worker/GPU/DB 修改、main merge、tag/release、force push；真实 HAR/Performance 需用户提供隔离环境或脱敏材料。

## 2026-11-01｜42.24.472 历史投影目录枚举微优化（准确 SHA CI 待核）

471 `5e415a5eaf7740c393e9b3b100e12ef2706a8a7b` 已核 22/22 Actions success、Node 1461/1461、Chrome 316/316；原 P0 性能测试新增临时真实项目完整快照缺失、4 并发历史文件检查均在 CI 真执行。10k 文件原锁序列化的 4 并发批中位 502.676ms。本批在同一 HistoryProjection Owner 仅改目录扫描到 os.scandir 与 os.stat，保持完整文件签名、外部状态失效、load Path、复制隔离与 read lock。临时 10k JSON 单线程交替 A/B，各 20 温样本 P50 162.702→64.766ms、P95 184.978→76.146ms，仅是该段微基准，不代表完整路由或生产。已有历史增删改与复制单测保留，新增非 job/空目录检测单测；无新的缓存/Task Owner/GT/Worker/DB schema/OSS/GPU/生产写入。准确 472 SHA 与完整 CI 待核，ISOLATED TEST — NOT PRODUCTION VERIFIED。不部署、不 merge main/tag/release、不得 force push。详见 `docs/performance/2026-10-29-p0-followup.md`。

## 2026-11-01｜42.24.471 Bootstrap 原路由快照缺失与历史锁竞争测量（新 SHA CI 待核）

前序 470 精确 `47de319e766630e2ede576396f13f7d798ed893a`、22/22 GitHub Actions success；Node 1461/1461、Chrome 316/316。470 的真实缓存 Bootstrap 220/1000 虚构历史首次 73.884/369.402ms、20 温 P50 17.064/57.126ms、P95 17.341/62.624ms，API 始终最多 50 条，非生产。471 仅在 `tests/performance/test_platform_hot_paths.py` 增加无快照真实项目/素材/注释仓储与任务历史的原路由首次构建+20 温缓存成功路径；已有 1000/10000 历史文件投影再加 4 同时调用×5 轮的锁竞争测量。空正式 GT 仓储不写入假 GT；无生产网络/Worker/任务/GPU/OSS/SQLite schema 操作。精准新 SHA、全部 CI 与分布数值尚未核验，**ISOLATED TEST — NOT PRODUCTION VERIFIED**。不合并 main/tag/release/force push；后续真实 HAR/Browser 长任务和冷 OS I/O 仍开放。详见原 P0 性能台账。

## 2026-11-01｜42.24.470 469 CI 新增测试断言修正（新 SHA 待验）

469 精确 `247527a79b35294d3d43abf9a1a3b76c1cdba818` 的 Picker contracts 失败（1 failed、6 passed），Chrome Picker 成功；新 Bootstrap 测试误断言应返回全部历史任务，实际上已有接口仅展示 50 条，仍会读全部历史。470 只修测试断言，保留新增大历史规模测量，不改 API。469 文件投影在 1000／10000 个虚构 job.json 上 20 温样本中位 17.894／188.759ms、最近秩 P95 19.198／243.762ms；这是 Github runner 的隔离文件微基准，非完整 Bootstrap、生产或真实文件磁盘基线。470 全 CI 与路由测量仍待准确 SHA 验证。无生产访问、业务写入、GT/Worker/OSS/schema 修改，不 merge main、tag/release 或 force push。详见 `docs/performance/2026-10-29-p0-followup.md`。

## 2026-11-01｜42.24.469 P0 Bootstrap 历史投影规模证据补齐（准确 CI 待验）

- 从 468 `bc47c3442775cc7a9c4d66df69e722b0ee406418` 接续，该 SHA 已核 **22/22 Actions success**、Frontend Node 1461/1461、Chrome 316/316。远端开发分支／VERSION 468 一致，本地工作区起始干净。
- 只读核查：`_v53_snapshot_with_live_jobs` 的 Bootstrap 缓存命中仍聚合训练历史，`_training_history_context` 每页 100 条扫描历史 Task，`TrainingHistoryProjection.read` 温缓存仍逐个目录 `stat` 原 job.json；尚无生产 HAR，不得声称其为生产主因。
- 本次仅在原 `tests/performance/test_platform_hot_paths.py` 补 220/1000 合成任务真实缓存 Bootstrap ASGI 路由的首调用+20 温请求，另测 1000/10000 个虚构历史 JSON 文件投影扫描，沿用原 Picker 工作流显式执行/匿名 JSON 产物。准确新 SHA 和实测结果必须待 CI 后补录；这不是进程冷启动，不包含真实网络、生产并发、服务端锁等待分离或浏览器长任务。
- 无生产写入／部署／GT／训练任务／Worker／OSS／模型／SQLite schema 改动；不 merge main、release、tag、force push。**ISOLATED TEST — NOT PRODUCTION VERIFIED**。详情见 `docs/performance/2026-10-29-p0-followup.md`。

## 2026-11-01｜42.24.468 性能入口取证补盲（待精确 SHA CI）

- 467 当前远端 HEAD `41f99eb99ac8a9be10a6b32e8931ae0e7da17232`、VERSION 467，准确 CI 22/22 success；隔离角色索引冷建 30.247ms 属真实计时，但前端默认打开的 `defer_role_counts:true` 走页内角色计算，不可归为默认弹窗卡顿根因。已核 Bootstrap 热快照仍读取历史任务投影；467 的 220 任务隔离 `/jobs` 冷 59.25ms、温 21ms 左右，不是 Bootstrap 或生产实测。
- 468 仅扩展现有 `test_platform_hot_paths.py` 与显式 Picker CI，补 `default-deferred`／`role-filtered` 的角色缓存清空、首次/20温样本及成功的 `negative-preview`；复用既有 1000/10000 张 role-index 微基准，保留完整现有压力用例。正式 API/GT/Task/Worker/缓存策略、生产环境不动。待准确新 SHA CI 日志和 7 天 JSON artifact 复核后继续决定是否改业务代码。真实 HAR、P50/P95、Browser Performance 和生产授权均未取得；ISOLATED TEST — NOT PRODUCTION VERIFIED。

## 2026-10-31｜42.24.467 训练素材隔离性能指标采样

- 466 `bacb072a65778bc5e9ab9e3c77042535aad7b7f9` GitHub 本 SHA 实际 21/21 Actions success、Frontend Node 1461/1461、Chrome 110+101+105=316/316；第 1 分片日志 `[74/110]` 明确执行 `external-training-observer.spec.mjs`。
- 467 在既有 `test_platform_hot_paths.py` 1000 行临时素材库里为 role-page/page/revision/selection-summary/status-counts 收集首次调用和 20 个温缓存 in-process ASGI 分位数、Server-Timing、响应字节；Training Material Picker 工作流独立打印并保存 7 天匿名化 JSON artifact。无生产 API、真实账户或数据写入，性能数值不得称作生产 P50/P95。
- 新 SHA 完整 CI、临时 CI artifact/指标待核；下一阶段仍需在授权真实服务端获得 HAR/Server-Timing/请求总耗时的冷/热分组。继续禁止生产部署、GT/Task/Worker/SQLite/OSS 写入与主干合并。

## 2026-10-31｜42.24.466 Chrome 显式清单补测

- 465 准确 SHA `0781b81472d36013ac06535f0453d98206de43e5` GitHub Actions 40/40 success、Frontend Node 1461/1461、Chrome 原清单 315/315；但新 `external-training-observer.spec.mjs` 因显式文件白名单而未执行。本轮将它添加到 `frontend-runtime-stabilization.yml`，不再将 465 的 Chrome 结果误报为该新增场景已验收。
- 466 仅增加这条 Chrome 回归至现有三分片清单和版本/台账，等待新 SHA 316 场景及全部 CI；业务代码、诊断默认关闭、生产数据、训练 POST/GT 不变。

## 2026-10-31｜42.24.465 训练弹窗 DOM 反馈循环／性能诊断盲区

- 464 精确远端 `8df6ba1eeea17f598789a08b770c82391d3a132d` 经 GitHub Actions 37/37 success、Frontend Node 1460/1460、Chrome 315/315 通过；这是 464 历史验收，不代表 465。
- 465 修正外部算法训练弹窗的 `MutationObserver` 自触发 warning 重复插入，阻塞时保持单一警告，转可训练或转本地算法时清理旧节点；新增 Node 原函数连续重入、Chrome 原 DOM 监听回归。
- 在现有 opt-in `MC_PERFORMANCE_DIAGNOSTICS` 内增加训练素材 selection-summary/revision/compatibility/negative-preview 与素材 status-counts 端点和固定名 `@stage` 计时；无生产采样、无正式数据/提交接口调整。Python/Chrome 需准确新 SHA GitHub CI 验收，生产 HAR、P50/P95 尚缺。
- 变更详见性能专项台账。下一步核对远端 HEAD，提交开发分支，等待完整 CI；不部署生产、不合并主干、不 tag/release、不写 GT/任务/模型/SQLite/OSS。

## 2026-10-31｜42.24.464 追修 463 Chrome 千标签面板 DOM 重建

- 463 远端 `0a4e13bfe0ed31a6ac9812ce9abbc18b1818de14` 的 Frontend Runtime Stabilization Chrome (2) 100/101 绿、1 红，原 1000 标签压力场景检查第十次勾选后的 DOM 引用，另两分片绿。463 不能被标为 CI 全绿。
- 根因：训练标签勾选会令完整训练角色摘要签名改变并启动 POST 查询；可提交摘要 `summaryReadyFor` 暂时无效，旧标签 Owner 将已显示复选框整体改为“读取中”。
- 464：在原 TrainingMaterialSummaryRuntime 保留 project + material IDs 精确作用域下的**最近一次服务器确认的正式正样本标签**供当前标签面板跨草稿刷新使用，失效时清理；完整准入 `summaryReadyFor` 及训练角色重算不变。标签 Owner 使用该独立已确认来源，用户点击焦点 DOM 不丢失。静态缓存/build markers 及断言同步；新增原函数延迟读回归；全前端本地 **1460/1460**。待 464 GitHub CI/Chrome 按新 SHA 全验收；生产性能、身份变更与真实任务不在本轮验收范围。未部署生产。

## 2026-10-31｜42.24.463 PageRequestScope 响应体、质量中心旧错误覆盖与 462 CI 红灯

以准确远端 `7d705ed68b7a8114258046b64321f8d1d66b4816`／462 起步；完整 Actions 40/41 成功，前端 1445/1447 的两个失败来自场景与普通模型目录旧结果提交合同。本轮在现有 Owner 内修复：普通页面 API GET/HEAD 从请求头延伸到 JSON/Text 最终结算；质量中心旧刷新不得在页面/标签/项目变化后回写 DOM 或缓存；独立模型目录以最新请求身份正确保存且阻止同目录 ABA 覆盖；页面 extras 局部失败不打成功 TTL；素材状态统计被 revision 淘汰的旧 Promise 不回写。所有 POST、调用方信号、bootstrap、正式 GT/Task/Worker 保持原有合同。新增动态 Node 与原 Chrome 回归，锁定依赖下本地完整前端 **1459/1459**；Chrome 本地缺 Python `fastapi/uvicorn` 和浏览器，准确 463 SHA 全部 CI 与生产 P50/P95 待核。唯一详述在 `performance/2026-10-29-p0-followup.md`；未部署、不 merge main/tag/release/force push。

## 2026-10-31｜42.24.462 Legacy extras412 同项目 ABA 旧结果/Toast 保护

在 461 `59553469491d09aada6a47afd02c875fc51cf633` 基础上，原 `extras412` 旧异步结果仅以项目 ID 防串扰，尚未防页面 A→B→A。此批在原 Owner 内捕获项目、页面及 PageRequestScope 导航代次，只有归属仍有效时允许 state 提交和错误 Toast。保持原 API/正式业务任务及页面加载时机，附真实函数隔离执行与两条 Node 回归。461/462 的 Chrome 与完整 CI 必须各按准确 SHA 核对，真实 HAR/P95、跨身份与 GPU 资源推荐仍未验收。详见原性能台账。

## 2026-10-31｜42.24.461 页面取消安全结算与高频 ABA 回归

460 `e032445d0332f15cbb8fa1026968c98a93dde5e4` 在准确 GitHub SHA 上完成 37/37 Actions success。461 进一步 RED 复现页面 GET 的底层 transport 忽略 abort 导致永久 pending，GREEN 对已归属页面请求使用 abort retirement Promise 竞速，finally 不遗留 listener，旧结果不污染再入页面。保留调用方 Request 自有 signal、post 持久任务、bootstrap 不受页面导航影响。隔离 10 次 A↔B 0 旧请求遗留，新增 Node 3 条＋Chrome 1 条。必须查询 461 自身 CI，不允许借用 460 全绿。生产 HAR/Server-Timing/P95、真实厂商 SDK 及任务不确定状态的现场验收仍未完成。权威进度见 `docs/performance/2026-10-29-p0-followup.md`。

## 2026-10-31｜42.24.460 Request signal 所有权边界补齐

以唯一开发分支 459 `8f9a5f3cc614924a2e4433b969600651682e1394` 为基线。`PageRequestScope` 的普通 GET/HEAD 仍随页面导航取消，但 `Request` 对象内嵌 AbortSignal 的调用方不再被无条件替换为页面控制器；`init.signal` 既有排除规则不变。新增两个 Node 回归用例，更改原模块 import 和主入口 cache bust，VERSION 随实际提交升级为 460。静态语法检查已完成；460 准确 Node/Chrome CI、A→B→A 真实浏览器压力及生产 HAR/P50/P95 须单独核实。正式 GT、模型、训练、转换、OSS、生产数据库未操作。

## 2026-10-31｜42.24.459 资源缓存版本合同修复（准确 CI 待核）

从 458 `7831405198eb136366304ee78433b70020026e3a` 接续：全部 37 条 CI 为 36 绿、1 红；红色 Frontend Runtime Stabilization 的真实 Chrome 3/3 分片已绿，Node 1438/1440，唯二红项皆为 version-marker-owner 的旧 `422614`/`422620` 静态缓存标记。459 同步到主入口实际 `422615`/`422621`，不删除测试、不修改运行时。准确新 CI 及真实生产性能仍需验收，见 `docs/performance/2026-10-29-p0-followup.md`。

## 2026-10-31｜42.24.458 全站请求生命周期 CI 红灯修复（准确新 CI 待核）

基线：457 `70abc3078872cfd5524a09b75a306f1a2d819290`。CI 38 工作流 37 绿、1 红；红色 Frontend Runtime Stabilization 的前端单测 1435/1439（4 项旧源码合同未同步），Chrome 第三分片训练素材选择器批量操作初始加载态按钮未禁用（94/95 通过）。本轮修正源码合同以验证新 Owner/修订机制；训练素材选择器使用 `syncPickerActions` 按页面读/批量选/审核繁忙态统一锁定按钮，确认选择禁止在初始加载中提交；严格保留原 Chrome 验收。定向脚本检查通过，准确新 HEAD 的 Actions 仍需回查。详见 `docs/performance/2026-10-29-p0-followup.md`。禁止合并 main／发布 release／擅自部署生产。

## 2026-10-31｜42.24.457 全站请求生命周期专项 P1（开发分支提交，准确 CI 待核）

接续 42.24.456，唯一开发分支 `feature/external-algorithm-publishing`。算法列表 GET 采用页面独占可取消/共享消费者继续的策略；素材分页按过滤/项目/页号取消过期页，状态统计 3s 缓存+修订失效，保留服务器分页、页面缓存和跨页选择。修复 456 前端 CI 静态字符串守卫的 `source: 'background-data'` 格式；456 运行结果为 21 工作流 20 成功、1 失败，Chrome 3/3 分片成功，前端 Job 在 Node 阶段前因源码格式匹配失败。新增算法异步回归、素材语义合同断言。未做生产部署与真实 HAR/P95，禁止将单元/隔离测试等同全部验收。详情见 `docs/performance/2026-10-29-p0-followup.md`。

## 2026-10-29｜P0 ChangLian token 单飞（42.24.410，LOCAL GREEN / CI PENDING）

基线 `1d027803`；v63 原路由保留服务实例但逐请求新客户端每次签名/取 Token。仅正式保存配置使用服务级进程内 SHA256 凭证指纹/过期失效 Token，8 并发签名+Token 由 8+8 降为 1+1；草稿测试隔离、401 不重发写请求、登出/保存失效、HTTP Session 不共享。Python 137/137、Node 1396/1396 通过；真实生产耗时和新 SHA CI 待查，绝不借旧 CI 放行。`LIKE` 4 万行合成对照未稳定获益，未改动。工作继续追踪 [专项](performance/2026-10-29-p0-followup.md)，不生产部署/数据操作、不合并 main/tag/release/force push。

## 2026-10-22｜场景评估、素材与标注UI（代码及隔离CI已验收）

唯一需求/进度/问题/截图：[本轮专项](SCENARIO_MODEL_EVALUATION_UI_GOVERNANCE_2026_10_22.md)。P0分别提交1f606d30/13c70368/b8d04f04；正式训练资格贯穿原Worker/Agent、双模式内联框证据、素材同Owner网格/列表、标注唯一审核/正式色/居中已实现。P1复用原ECharts与严格同基准比较；VERSION42.24.377，最终代码42bf33b2实际23/23 Actions、60/60 Checks、Chrome239/239；本地Node1297/Python213通过，广泛352曾339通过13失败后逐项fresh通过，未宣称重跑全绿。本次文档/旧fixture补提自身完整SHA须再核CI，最终回执与限制见唯一专项。未生产部署/数据/权重写入/GPU；从唯一专项接续，禁止重复建Owner，生产真实精度与许可仍需独立核验。

## 2026-10-22｜训练创建按需准入与Loading（代码及隔离CI已验收）

唯一专项：[生命周期治理第十一节](TRAINING_MATERIAL_LIFECYCLE_GOVERNANCE_2026_10_21.md)。打开/编辑保持安静，仅“开始训练”触发原完整准入与创建；有效阻塞才显示原因，草稿/项目/Modal过期及网络错误隔离。旧自动弹窗/自动正式复检触发被本轮用户要求覆盖，后端与删除GT合同保留。VERSION42.24.376，Node1239通过/Python126通过2环境skip，本地Chrome59独立场景分批通过；实现c0163347287beeca1e3e52fa0e42c71c423527bc实际41/41 Actions、114/114 Checks通过，CI Chrome207/207及first-open15/15；本次文档HEAD自身仍须独立CI。禁止改Uppy/UploadTaskCenter实现，未生产部署/写入/GPU。接续从原submit/summary及新增on-demand Chrome开始，完整RED/问题/限制见唯一专项。

## 2026-10-22｜原 UploadTaskCenter 稳定性修复（代码及隔离CI已验收）

唯一专项：[Uppy专项6A](UPPY_ZIP_ADAPTER_POC_2026_10_22.md)。按钮按action原位保留、进度合帧/500ms保存、关键状态即时保存、稳定rekey/order、原ZIP进度来源与图片详情均在原Owner修复。真实RED及追加审查问题已记录；VERSION42.24.375，Node1239/Python49/Chrome38及收尾定向8通过；18dae908ee841e9b874d27a38a0a8a0f946f2c00实际22/22 Actions、59/59 Checks通过，CI Chrome191/30；首守卫失败及修正已留痕，本次文档HEAD仍须独立核验。无新任务中心、上传控制器或数据库，未操作生产，其他工作区不动。接续先看6A，勿将旧Uppy验收冒充本轮。

## 2026-10-10｜四模式训练创建 CI 修复（42.24.345，待全量复验）

- 实际核对基线 `2e01bde1ee362060c23a82be1fad2c5e44341bf3` / `42.24.344` 的 6 个失败 Workflow、对应失败 Job 的原始日志；Remote Material Import 两次触发为同一缓存键测试根因。
- Training Create First Open：训练弹窗 Browser 测试使用已删除的全局高级展开按钮和旧弹窗标题；改为现有“创建训练任务”及数据划分原生 disclosure，训练素材/固定 Benchmark/标签规则仍继续检查。
- Frontend Runtime Stabilization：对应旧标题、旧高级配置与创建提交文案、TrainingDraft 写入顺序的断言漂移，已按可见真 UI 更新；导航与标签的真实操作仍须 Chrome 复验。
- Training Task Visibility / Algorithm SQL Store：同一 `four modes freeze only training semantics` 前端测试揭露生产链缺陷：`trainingDraftToRequest` 通过 `createTrainingDraft` 把历史 `gpuPolicy:auto` 覆盖掉 builder 的 `exclusive`；现在四模式规范化统一强制独占。保留中央 TaskScheduler、GPU Reservation 和 Worker 运行前真实资源决议。
- Remote Material Import 两次：原测试把 `app.js?v=42.25.333` 当成永远不变的字面缓存版本；现在验证版本不回退到旧修复点，同时入口缓存版本实际升级至 `42.25.345`。
- 自定义模式取消“兼容自动隔离”选项；普通模式不显示 Batch/Workers 专业设置；标签搜索、勾选、正式 GT、首次母模型、续训有效版本继承、60/20/20 比例以及单一 TrainingSubmit Owner 均保留。
- 本次只修改对应最小生产文件、前端测试、Browser 测试和现有文档，不另建 Owner、不删减安全测试；最新精确 HEAD 的全量 Linux/Windows/Chrome CI 仍待核验，真实 NVIDIA 同卡阻塞/双卡并发、OSS、Agent、10k/20k 素材 UAT 仍需现场执行。**不合并 main、tag、release、部署生产。**

## 2026-10-10｜训练创建弹窗四模式简化与标签保留（PENDING CI/UAT）

已在唯一训练草稿/提交 Owner 上接入快速、完整（默认）、复杂、自定义四模式，非自定义资源由目标 Worker 入场前决议，自定义为手动硬约束。创建页只保留算法身份、任务优先级、首次母模型选择、训练素材/划分、四模式、**末尾完整的 canonical 训练标签选择和搜索**；取消重复名称/ID/Batch 展示并提高字号。既有标签继承、显式新增、benchmark、精确素材和测试集隔离保持不变。设计及待验收清单：[TRAINING_CREATE_FOUR_MODES_UI_2026_10_10.md](TRAINING_CREATE_FOUR_MODES_UI_2026_10_10.md)。静态 JS/V8 定向校验已完成；GitHub Actions 当前 HEAD 与真实 Chrome UAT 尚未完成。不得 merge main/tag/release/deploy。

## 2026-10-10｜训练默认性能/独占优化（代码已提交，验收待定）

正式首训默认 150 Epoch、继承有效上一版本默认 80 Epoch；Auto + Performance；单物理 GPU 独占；小训练集 Batch 限幅以保留每轮多次更新，canonical 资源解析器按 RAM/CPU 限制 Workers；早停显式可选、默认关闭。旧任务和显式参数不迁移、不改写。详见 [本轮专项修复记录](TRAINING_PERFORMANCE_EXCLUSIVE_2026_10_10.md)。**GitHub Actions 精确 HEAD / 真机 GPU UAT 尚未完成，严禁提前宣称全绿或生产完成。** 不合并 main / tag / release / 部署。

## 2026-10-09 当前接手入口：Issue #21 生产 UAT 七项修复验收

- 主事实/逐项表：`docs/UAT_2026_10_09_IMPORT_FIX_PROGRESS.md`，GitHub Issue #21。只在 `feature/external-algorithm-publishing` 开发，生产、main、tag、release 不动。
- 已补强原 `tools/audit_v19_partial_import.py` 为只读源文件 SHA256 / 大小 / Material-Annotation 版本摘要 / 框数 / 来源 / 报告数量差异审计，配套 `tests/unit/test_audit_v19_partial_import.py` 与既有 ZIP workflow 的显式 pytest 覆盖；不新建数据 Owner。
- P0：现场 3042 张失败素材尚未备份、运行审计或修复；禁止重新导入、删除、直接训练。该脚本仅用于一致快照，不提供修复权限。P1/P2：上传暂停/续传/取消、双弹窗仍待真实浏览器及大文件现场回归。
- 交接时 `0cf23360` 为 55/55 checks queued；以后只采信最终真实 HEAD 的 terminal CI。生产部署版本尚未用主机 SSH 确认。

## 2026-10-09 Gate S15：AUDIT-167/177 最小安全隔离与标签反馈引用（42.24.335）

- 前置精准 HEAD `ee2b0e5fb5bb6cc347ef21dd8831697abc960a71` / `42.24.334`：已实时确认 **22/22 Actions、57/57 check-runs 全部 completed-success**；这是真实 GitHub CI VERIFIED，不代表 OSS/GPU/Agent UAT。
- AUDIT-167：现代 algorithm-version INT8 转换仍从实时 Material.split 选择校准图、未读取版本冻结 Snapshot。为避免误校准，v39 正式 version-source INT8 在资源/校准/任务创建之前明确 409；FP16、ONNX 不受阻，非版本历史校准语义不宣称已完成 lineage 修复。恢复 INT8 前必须统一 Snapshot role 及本地/Agent calibration contract。
- AUDIT-177：复用 OnlineFeedbackRepository 的 SQLite status 索引 + 受控 JSON 查询，检查 pending_review、correct 预测冻结标签引用；Label 直接改 code/display、软删除、Durable REMAP 来源退役使用现有 label_governance_fence 后 fail-closed 409，普通无关标签更改不受此标签引用阻断。正常/外部反馈 correct stage 在同一 label fence 下确认当前标签解析后再创建，消除 stage 与 label retirement 交错；confirmed/dismissed 释放阻断。无新标签或反馈 owner。
- 新增 API/unit 守卫，包括 INT8 409、FP16 不误挡、待审核标签删除/重命名/退役保护、无关标签与审核终态放行、stage 已退役标签拒绝。不删除或 skip 原测试。
- **本批在精准新 HEAD 全部 CI 完成前仅为 CODE IMPLEMENTED / CI PENDING；真实 OSS/GPU/RKNN/新畅联/标签反馈并发 UAT PENDING。** 不 merge main、不 tag/release、不部署生产。更新 HEAD 必须先安全确认远端 ref。

## 2026-10-09 Gate S14 CI：External Algorithm Publish 精简依赖补齐（42.24.334）

- Gate S14 初次准确 HEAD `09c85e0fd6f1f883d23ef1dc829bfac24cf6265d` 已执行 External Algorithm Publish Push：Backend unit 为 169 passed / 2 failed，失败的两个均为新加的 TRAINING/MODEL_CONVERSION OSS 变更栅栏测试，在执行测试时 import `platform_core.task_runtime` 发现工作流精简环境没有安装 `psutil`（ModuleNotFoundError），并非生产配置栅栏断言失败。
- 只在既有 `.github/workflows/external-algorithm-publish.yml` 的专注 Python 安装步骤补上项目实际运行时已有依赖 `psutil`；测试不删除、不 skip、不放宽，生产逻辑保持 Gate S14 原样。后续以本补丁精确 HEAD 上该 workflow 及全部其他 GitHub Actions terminal 结果为准。
- 真实 OSS、双 Worker/GPU/ModelArtifact/Feedback 端到端现场证据仍是 `PENDING UAT`，不得据此部署 main 或生产。

## 2026-10-09 最小安全上线 Gate S14：AUDIT-169/176 活动存储依赖与人工反馈版本引用（42.24.333）

- 基线 HEAD `e4c00175ef5b096d9af090e6f528331aa293d380`、`VERSION.txt=42.24.332`；23/23 Actions completed-success。此前 AUDIT-171/172 已收口，本批不重复。
- **AUDIT-169（最小隔离）**：现有 ModelArtifactService 的 `save_artifact_oss_config` 和 `save_config` 复用唯一 StorageSource lifecycle fence（对应共享 storage_sources.sqlite3）；任何 QUEUED/RUNNING/CANCEL_REQUESTED TRAINING 或 MODEL_CONVERSION 存在时，Endpoint/Bucket/public_base_url/root_prefix、凭据或存储绑定的破坏性修改返回 `MODEL_ARTIFACT_STORAGE_ACTIVE_TASK`（409）。不创建第二个 StorageSource owner、不将明文 secret 冻结到任务载荷；无变更/无凭据重传保持可保存，任务终态后恢复可配置。该防护处理专用 OSS 配置路径；Legacy daemon 转换、运行中源直接 PUT PATCH/Agent 任务未来全部代际治理另做独立验收，不能宣称完整长期 generation pin 已完成。
- **AUDIT-176**：OnlineFeedbackRepository 新增现有 SQLite 上索引 (algorithm_id,version_id,status) 的 `pending_version_reference`（有界 1 条）；`_algorithm_version_active_references` 将已 stage 的 pending_review 纳入版本删除/rollback dependency_check。正常 Online Feedback 创建与 external-intake 完成 stage 前，复用现有 model_delivery_version_fence 重新验证版本/模型证据，从而和版本 delete/rollback 序列化；已 dismiss/confirmed 不再 pin。版本引用 source 仍由算法版本唯一 owner，Online Feedback 不复制模型/标签业务真相。
- 回归：tests/api/test_online_feedback.py 增加 pending feedback 删除 409 → dismiss → 非当前版本可删除；tests/unit/test_model_artifacts.py 覆盖 TRAINING/MODEL_CONVERSION 活跃时 Bucket/Endpoint/root/credential/public URL 修改 409、原凭据保留、legacy binding 不可旁路、同值保存与终态放行。
- 不涉及 main、tag/release、生产部署；已有受限 external ChangLian 删除/回退仍保持 409。该批 CI 未重新执行时状态为 **CODE IMPLEMENTED / CI PENDING / NOT DEPLOYABLE**。Linux 多进程/真实 OSS、GPU、模型归档与外部接口 UAT 仍 OPEN。

## 2026-10-08 Gate S13：父子半提交恢复测试走正式 admission（42.24.332）

- `42.24.331` Remote Training Runtime API job 的 46 项测试结果：44 passed / 2 failed；原有正式训练创建回归已通过，唯二失败是新增故障恢复测试。日志证明后端 409 `训练任务 ID 已绑定其他请求`，原因是故障注入首次直接调用内部 `_enqueue_explicit_training`，绕开了 v12 的 `validate_train_request(payload)` 标准化，随后 HTTP 重放经过标准化而 request_identity 发生变化。
- 仅调整两条故障注入测试的首次请求为同一正式 `v12_start_train` 入口；失败点仍注入 TaskRepository create（child failure、parent INSERT 后模拟 crash），回放仍通过真实 HTTP API；身份冲突 409 的安全合同保持原样，绝不修改 `request_identity` 比较或放开幂等拒绝。
- 未变更任何生产代码，保留所有测试。此前 42.24.331 全部 workflow/check-runs 的结论只能按真实最新状态核验；本次新 HEAD CI 未完成前 **NOT DEPLOYABLE**。不 merge main/tag/release、不部署生产。

## 2026-10-08 Gate S13 CI 定点修正（42.24.331）

- `42.24.330` remote HEAD `b8563def252da7030f7f878b770b9ae06430fa09` 已触发真实 CI；当时已读取完成失败 job logs，禁止当作绿灯。
- Remote Training Runtime API：5 failed / 41 passed，根因本批新增的 job metadata 初始化 helper 重建 `TrainReq` 后又调用 `_explicit_training_split()`，导致独立试验集的已确认 `experiment_percent=None` 恢复成模型默认值并抛 400。修正为仅使用最初准入时写入同一 task payload 的冻结 `requested_split`，不进行第二次数据切分推导。新增并发/child 异常/父 INSERT crash 三个 API fixture 显式传 `experiment_percent=None`，与正式独立试验集请求一致。
- External Algorithm Platform unit：140 passed / 1 failed，旧 source guard 只从 `def _enqueue_explicit_training(...)` 截取源码，遗漏重构后位于入口前的唯一准备子任务 helper。更新守卫从 `_ensure_training_prepare_child` 开始，继续核查 `TaskKind.TRAINING_PREPARE`、唯一 external truth owner，并新增跨进程锁和 wrapped entrypoint 守卫；不删除原断言。
- Material Annotation Atomicity API：44 passed / 1 failed，旧测试错误要求选中**已停用**存储源仍 HTTP 200 + failed_count=1。正式上传早期 storage source generation guard 返回 409 / UPLOAD_STORAGE_SOURCE_UNAVAILABLE 属于必要 fail-closed。测试改为强制 409、明确错误码、Material index 不增；不放开 disabled provider。
- 只修真实日志中已确定的 3 根因；不变更其他训练、安全 owner。当前修正 commit 的精确 HEAD Actions/check-runs 与真实断电/多进程/OSS UAT 仍必须核验，**NOT DEPLOYABLE**。

## 2026-10-08 最小安全上线 Gate S13：AUDIT-171/172 训练创建请求身份与父子恢复（42.24.330）

- 起点：`3c319ccd1cac36908f9372f2bd73cc9f18439ddf` / 42.24.329；该 HEAD 24/24 workflows、65/65 check-runs completed-success，但真实 GPU/OSS/新畅联 UAT 尚未完成。
- AUDIT-171：原实现先查询已有 task_id，再进入版本 fence，最后以相同 task_id 的正式路径 `atomic_write_json(payload.json)` 后 INSERT；并发 loser 可能覆盖已成功创建任务的不可变 payload。现在唯一训练创建入口先验证 task_id 格式，使用 DATA_DIR/task_runtime/training_create_locks 下 task-id 级跨进程 FileLock 序列化整个 admission、TaskRepository INSERT、正式 payload 与 prepare-child 创建；锁等待超时明确 409。同一 ID 相同内容重放返回原任务，不同内容拒绝，均不再覆写 payload。没有新增 Task Owner/Material Owner。
- AUDIT-172：父 TRAINING durable row 成功而 TRAINING_PREPARE child 失败、或进程在父 INSERT 后崩溃时，同 ID 重试原先立刻返回 202、永远无法修复。现在仅在父仍 unclaimable `training.input.ready` 且状态 QUEUED（preparing）或精确匹配 `TRAINING_PREP_TASK_CREATE_FAILED` 的 BLOCKED_BY_ENVIRONMENT 时，校验冻结 child ID/project/kind/payload，一次性补建缺失 child；BLOCKED 父只在明确 create failure 时走既有 TaskRepository.retry。已进入其他业务终态的父/child 均不被通用恢复路径重启。job.json 先于可被 Worker 领取的 child 创建且只在缺失时初始化，重放不可覆写 worker 已写进度。
- 追加 tests/api/test_training_request.py 回归：同 task_id 并发不同入参保证 winner payload/job/priority 不被覆盖、正常相同入参幂等；child INSERT 注入异常后的 parent 同 ID 恢复；父 INSERT 后模拟硬进程中断并恢复缺失 job+child。复用既有 Remote Training Runtime 的 API test job，不减现有 CI/测试。
- 本批不变更版本退役、OSS、UI 分页及生产部署；真实多 Web Worker/SQLite fsync crash、GPU/OSS E2E 仍需现场 UAT。精准 HEAD 的全部 Actions/check-runs 未核验完成前为 **CODE IMPLEMENTED / CI PENDING / NOT DEPLOYABLE**。不 merge main、不 tag/release、不部署。

## 2026-10-08 最小安全上线 Gate S12：最终 CI 双根因定点修复（42.24.329）

- 复核基线 `eacb18382e4430fc6a03542c8585d127ec4ea6a0` (`42.24.328`) 的 39 个 Actions：35 success、4 failure；不存在 queued/in_progress。失败日志原因为两类，非四类独立业务问题。
- 失败一：Remote Cleaning Runtime Push/PR 的 Windows/Ubuntu frontend contract，和 Frontend Runtime Stabilization frontend（859 tests: 858 passed, 1 failed），均在 `tests/frontend/clean-task-view.test.mjs` 第 289 行仍强制检查 `app.js?v=42.25.315`，而当前正式入口已升级至 `42.25.328`。本次将断言改为真实语义版本不早于修复缓存版本 42.25.315，并继续强制检查 main.mjs/cleaning.js 的独立缓存键，避免随发布版本升级而重复出现误报。
- 失败二：Training Create First Open 的 Real Chrome（12 tests: 11 passed, 1 failed）。`tests/browser/training-quality-reports.spec.mjs` 用已安全禁用的 `POST /api/v12/.../versions` 手工归属任意本地 .pt 文件来伪造训练成功版本，因此真实后端返回 409。生产端这条限制是正确的，禁止恢复旁路。本次浏览器测试先额外断言此写接口仍 409，再通过 Playwright 项目隔离的 `GET /api/v12/.../algorithms` 只读响应置入一条成功、artifact_verified=true 的版本 fixture，继续使用正式训练弹窗及原始随机切分/当前模型锁定断言。没有修改生产安全限制、训练 Ground Truth 或认证控制。
- 仅修改 2 个测试文件、版本文件和既有 handoff 文档；不放宽/跳过/删除任何测试；CI 未完成前保留 NOT DEPLOYABLE。仍需隔离环境 UAT 验证 OSS/并发恢复、清洗确认、训练冻结、发布和登录链路。
- **状态：源码已定点修复待 CI 验收。** 不合并 main、不 tag、不 release、不部署。

## 2026-10-08 最小安全上线 Gate S11：浏览器旧请求晚响应不得释放新收据（42.24.328）

- 上一安全修复 `ab76fc47` 已提交 `42.24.327`；同 HEAD 47 个 Actions queued，CI/UAT 未完成。
- 在服务端 SHA256 mismatch 409 自动释放旧 pending ID 后，若用户很快选择相同文件元信息启动新批次，旧 Fetch/XHR 的晚到成功或冲突回调可能按 signature 清除新请求 ID。当前 finish helper 只按 signature 删除，不验证 request ID。
- 最小补丁：复用现有 `finishPlainUpload411`，sessionStorage 清理要求 signature 和 id 双重匹配；无新 Owner。前端回归覆盖旧响应晚于新 ID 创建时不清除新的 ID，已有 XHR/Fetch/刷新重试合同仍保留。同步正式 app.js 缓存标识及 `VERSION.txt`。
- **状态：CODE IMPLEMENTED / LATEST CI+UAT PENDING；并非 CLOSED / READY FOR PRODUCTION。** 不合并、不 tag、不部署。

## 2026-10-08 最小安全上线 Gate S10：普通上传请求内容 SHA256 身份校验（42.24.327）

- 起点远端 HEAD `503d09fd30e69f8d94eabb53ec49a14e543672cf`，版本 `42.24.326`；精确查询 21 个 Actions 和 55 个 check-runs 全部 queued，不能认定上一版验收通过。历史 `301c55d` 的 API 2 项错误已修但仍待新 HEAD 真实执行。
- 新确认 AUDIT-133 残余数据正确性风险：浏览器使用 File 的 name/size/type/lastModified 重用待确认 request ID；服务端 receipt manifest 仅比较 name/size/content_type。相同元信息但真实像素字节不同的新文件可能拿到旧请求 SUCCEEDED/replayed 的上传结果。
- 最小修复直接沿用现有 UploadBatchStore 和普通 `/api/projects/{project_id}/images`：显式 upload_request_id 的请求在服务端以不超过 1 MiB 的 chunk 对每个原始文件计算 SHA256，流指针复位后走原始 Material/Annotation 入库；持久 manifest 携带 server-computed sha256，重试同 ID 内容不一致即 409 `UPLOAD_REQUEST_MANIFEST_MISMATCH`，不得返回旧 uploaded 数组或擅自覆盖 receipt。未携带 request ID 的兼容入口行为保持原状。
- `_normalize_upload_request_manifest` 允许读历史无 SHA receipt，但新 SHA manifest 无法与无 SHA 的旧 receipt 误匹配；非法 digest fail-closed。前端 Fetch 和两条 XHR 只在服务端确认上述冲突时释放 sessionStorage 里的待确认 ID，其余网络/409/500 均继续保留，避免误重传。未新增 Upload Owner、表、数据 Truth、第二套轮询。
- 回归增加同名/同长度/同 MIME 不同字节 409、原字节同 ID 成功 replay、收据未被污染、持久 manifest SHA 校验和前端冲突清理守卫。现有 Remote Material Import API/contract 前端工作流已包含这些文件；没有删减 CI 断言。
- **状态：CODE IMPLEMENTED；精确 HEAD CI、真实 OSS/多进程/浏览器 UAT 仍 PENDING，AUDIT-133/134 不得标记 CLOSED，不允许部署。** 长期分支限定，不 merge main，不 tag/release。

## 2026-10-08 最小安全上线 Gate S9：CI 队列实证及上传错误合同修复（42.24.326）

- 复查 42.24.325 HEAD 56d352737adb05bee5b9a74bf166626691f8defa：GitHub 可见 workflow runs 第一页均 queued；这不能证明平台 Actions 不可用或代码通过。向后复核 42.24.323 HEAD 301c55d07b120073c7e830e055ff15aaa2668380，20 项中 19 completed-success、Remote Material Import completed-failure；实读 run 37779534379 / API job 113318835414。
- 确切失败：Remote Material Import API job 执行 39 tests：37 passed、2 failed。失败是 tests/api/test_upload_request_recovery.py::test_prepared_but_uncommitted_crash_never_reports_success 和 ::test_annotation_commit_error_does_not_delete_committed_material_bytes；实际 409 返回的 detail 是字符串，测试却按 detail.code 对象读取。根因 app.py 全局 HTTPException handler 会序列化 dict detail 且使用泛化 HTTP_* 错误码。此时未发现 Material/Annotation 真相判断失败的日志证据。
- 本批对新增上传冲突（UPLOAD_REQUEST_RECOVERY_UNCONFIRMED、UPLOAD_STORAGE_SOURCE_UNAVAILABLE、UPLOAD_STORAGE_SOURCE_CHANGED、UPLOAD_REQUEST_IN_PROGRESS、UPLOAD_REQUEST_FAILED）统一使用已有 PlatformError 标准响应，其 code/message/detail/solution 均为顶层字符串字段；已有 receipt FAIL 状态存档继续保留，不新增第二套 error handler。API tests 按平台实际规范断言顶层 code，包括跨 Storage Source 生命周期用例。未删除或削弱断言。
- 排队治理：.github/workflows/remote-material-import.yml 引入 workflow-level concurrency，group=material-import-${{ github.event_name }}-${{ github.ref }}，cancel-in-progress=true；同事件同分支后续推送只保留最新安全回归。**不会省略矩阵、API、Chrome 或 frontend 测试**。此设置仅影响新配置触发的新运行，不保证已经进入旧组的历史 queued 自动取消；GitHub 当前未提供本连接的任意 run cancel/dispatch 工具，本批未宣称已清理全仓的排队任务。
- GitHub 官方状态 Oct 8 显示 Actions Operational，Oct 7 的事故标记 resolved；不能在没有 account billing/concurrency/queue 数据的情况下断言是账户额度问题。连续的提交会触发多个工作流，已停止普通分页/技术债与额外重构。
- 正式生产修复版本：VERSION.txt 42.24.326。最新 HEAD 及全部 CI/check-runs/UAT 均需精确复核；完整绿灯、隔离环境真实上传/清洗/登录/版本链验收之前 **NOT CLOSED / NOT DEPLOYABLE**。不 merge main、不 tag、不 release、不部署。

## 2026-10-08 最小安全上线 Gate S8：AUDIT-133 正式浏览器上传补上 idempotency receipt（42.24.325）

- 在 Gate S6/S7 静态生产链复核中发现上线阻断：static/app.js 所有 POST /api/projects/{project_id}/images 调用原本都未提交 upload_request_id，包含正式可达 window.doUploadImages426 最终映射的 doUploadImagesStorage61 XHR 路径，以及遗留但仍可调用的图片 Fetch / XHR 路径。之前 42.24.323 的 receipt/claim/崩溃恢复功能仅对显式提供 upload_request_id 的客户端生效，因此不能认定前端普通上传已受保护。
- 修复：static/app.js 用共享 preparePlainUpload411 / finishPlainUpload411 生成随机 128-bit、服务器允许长度内的 plain-... 请求 ID。仅对普通 /api/projects/{project_id}/images 的 POST FormData 生效；已有 Fetch api helper 限定精确路径进行接入，正式 Storage61 XHR 与 legacy XHR 单独显式接入。未更改 ZIP、训练、算法、远程素材导入或 Material owner。
- 同一批素材在当前浏览器会话内根据 project/dataset/source 和每个 File 的 name/size/type/lastModified 形成重试标识；sessionStorage 最多保存 8 个待确认条目。网络错误与 HTTP 未确认状态保留 ID；仅 HTTP 2xx 完成后清除。刷新同一标签页后选择相同文件重试继续使用原 ID；服务端完整收据与 SQLite 正式真相仍是唯一持久 Owner。前端只保存请求身份和文件元信息，不保存上传文件数据。
- 限制：对无法确认的 HTTP 409/FAILED 不自动更换请求 ID 重传，避免未知部分入库造成重复写入；需要用户核实原批次。文件元信息不是内容加密摘要，若不同文件元信息完全一致且复用未决请求，后端 manifest 仍不能防止等长度不同字节的误重放，正式上线前应把此残余风险纳入真实复核；本批不引入整文件浏览器哈希扫描或第二个上传 owner。
- 新增 tests/frontend/plain-upload-request-id.test.mjs 进行请求 ID 重试/页面重载/源、项目、文件身份隔离及 Fetch/XHR 接入守卫。Remote Material Import workflow 接入 node --check、node --test。static/index.html 将正式 app.js 缓存参数更新至 42.25.325，确保浏览器获取新代码。
- 版本 VERSION.txt=42.24.325；仅长期开发分支。不 merge main、不 tag/release、不部署。最新精确 HEAD CI 与真实浏览器 OSS 上传、服务端崩溃恢复和多 Worker UAT 未完成。**AUDIT-133 / AUDIT-134 仍为 CODE IMPLEMENTED, CI/UAT PENDING，不可标记 CLOSED。**
- 上线门槛：完整 CI 终态（含 Remote Material Import API/前端/Chrome、Auth、在线反馈、清洗、Training），隔离环境执行图片上传→强杀 Worker→同 ID 恢复、上传时切换/删除/AB A 存储源、真实对象保留/回滚、账号 logout/续期，全部通过后才允许部署。

## 2026-10-08 最小安全上线 Gate S7 追加复核：存储源 A→B→A 配置回改防护（42.24.324）

- 复核旧 HEAD 21a2a020f75bc24024bacaaf9bc684e274a181ec 的 GitHub Actions：首 20 个工作流 queued，Remote Material Import 的 API / Chrome / Windows / Ubuntu 四 Job 同样 queued，无可读失败日志；不能判定 AUDIT-133/134 通过。
- 发现审计遗漏：之前 upload final admission 的 source created_at/type/config/secret_ref/enabled 比较，只能拒绝最终配置不同或同 ID 重建。原存储源在一次上传中被 PATCH A→B→A，结束时配置完全相同，会绕过该快照对比。
- 修复仍复用唯一 StorageSourceRepository：既有 storage_sources.sqlite3 添加 runtime_revision INTEGER NOT NULL DEFAULT 1，原库在 constructor 的 BEGIN IMMEDIATE 中原位迁移；只在 config/secret_ref/enabled 发生改变时由原 SQL UPDATE 原子递增，创建新源从 1 开始。不另建表或 Owner。StorageSource dataclass 在尾部增加兼容默认字段，不在公共 API 暴露修订号。
- 原 _storage_source_runtime_generation 同时比对该持久修订号，源配置 A→B→A 也能 fail-closed；仅修改显示名称、健康状态不递增，不误伤展示类操作。修订号复核发生在既有 source lifecycle fence 内，网络上传仍不持有全局锁。
- 回归：新增 source repository 旧 SQLite 无数据丢失迁移与单调修订号验证；upload API 新增 A→B→A 并发用例；原 source_repository 伪 DB 初始化测试适配迁移 PRAGMA 返回结果，保留 WAL 与初始化并发检查。现有 Remote Material Import API CI 已纳入这组单元测试。
- 最终 CI：必须读取精确新 HEAD 的 Remote Material Import API（含五个既有上传源测试和新增 A→B→A）、其他 Actions 全部终态，进行 Windows/Linux 及 OSS 真机 UAT。**代码已提交，但未经运行验收；AUDIT-133/134 仍不可 CLOSED 或部署。**

## 2026-10-08 最小安全上线 Gate S7：AUDIT-134 普通上传与存储源生命周期并发（42.24.324）

- 基线：长期分支 42.24.323 / HEAD 301c55d07b120073c7e830e055ff15aaa2668380；上一批 20 个可见 Actions 为 queued，没有把 AUDIT-133 提前 CLOSED。
- 确认问题：普通 POST /api/projects/{project_id}/images 在外部对象上传与 Material/Annotation 入库之间未复核 Storage Source 代际；v61 DELETE 存储源缺少既有 _storage_source_fence 与活动 durable task guard。异步文件 I/O 中间源被重配/删除，会造成不正确索引，且旧 _v50 cleanup 从新 Provider 删除临时对象。
- 修复：仍使用已有 storage_source_lifecycle_fence。普通上传仅在开始时读取源身份，不持全局锁跨 await/网络 I/O；最终 _v50_end_image_batch(save=True) 前对 source created_at/type/config/secret_ref/enabled 进行锁内复核，核验 + Material/Annotation commit 在同一短临界区，源已变则 HTTP 409、撤销未入库素材。删除入口在同一 fence 下复核活跃任务与正式素材引用后退役；创建、切换默认存储源入口也使用同一 fence，保护同 ID 重建、密钥引用以及删除与默认值切换的竞态。
- 资源清理：_v50_end_image_batch 原先清空 ContextVar 后回滚，从最新 Source 配置重新实例化 Provider；修改为显式复用当前批次已缓存 StorageManager，防止配置 A→B 时去 B 删除本应从 A 清理的临时对象。仍保持 Material/Annotation 双库非原子异常的保留源文件安全逻辑。
- ABA：同 ID 同配置源删除再创建，若只核对 type/config/secret_ref/enabled 可能误认原代际；已加入 source.created_at，保留源仅改显示名称不影响代际。
- 回归：tests/api/test_upload_storage_source_lifecycle.py 五条，包括换存储目录、删除、同 ID 重建、名称修改不误阻断、活跃任务禁止删除。Remote Material Import API workflow 已引入这些测试与 py_compile。
- 回溯修正上一批 AUDIT-133：新增跨进程 FileLock 首次创建时，如果 upload_batches 目录尚不存在，锁文件获取会在收据创建前失败；UploadBatchStore 构造时先 mkdir(parents=True,exist_ok=True)，并新增新项目首传锁与收据落盘测试。与本 Gate 一同验证，不单独扩大版本升级。
- 范围：仅普通图片上传、源配置生命周期与现有批次回滚；未新增 owner、表、Poller、Router，未改变外部算法发布链。OSS 真机、跨 Worker 并发、权限轮换 UAT 与精确 HEAD 全部 CI 均待验收；**CODE IMPLEMENTED / NOT CLOSED**。不 merge main、不 tag/release、不部署生产。

## 2026-10-08 最小安全上线 Gate S6：AUDIT-133 普通图片上传收据崩溃恢复（42.24.323）

- 问题：原始普通图片上传将 request receipt 写为 PROCESSING 后，在实际 Material/Annotation 批量提交完成之前无法持久识别本次写入 image_id；崩溃后同一 upload_request_id 只能 409，无法判断已提交或未提交。UploadBatchStore 原先也只使用进程内 RLock，跨 Web Worker 重复请求不受保护。
- 最小改造：仍使用既有 UploadBatchStore。receipt JSON 变更为在 Material 写入前准备 upload_prepared_image_ids 与失败明细（仅文件身份，非第二份素材真相）；同一 request_id 在整个 async 端点内持有非阻塞获取的跨进程 FileLock，请求占用冲突返回 409，且收据读写也有独立跨进程文件锁。
- 崩溃恢复：跨进程 request claim 成功后，对 PROCESSING 的 prepared IDs 必须在 MaterialRepository 中全量存在、source/dataset 与原请求一致且 AnnotationRepository 全部有 version>=1 的持久化 unannotated truth（拒绝 legacy 缺失行返回的 version=0 占位），才恢复 SUCCEEDED 并 replay 正式索引；未准备、索引缺失、部分提交、GT 缺失等状态 fail-closed 为 FAILED/409，不会复制已有素材或假报成功。提交边界之后的异常不得抢先把 PROCESSING 记为 FAILED。
- 同批修复：批量提交时 Material 已持久化而 Annotation 写入失败，原 _v50_end_image_batch 的 except 可能反向删除源文件并留下悬空 Material。现在先重查 MaterialRepository 的真实已提交 ID；若有已提交记录或索引不可读取，保留全部源文件供一致性修复，不执行破坏性回滚。
- 大批量保护：正式 Material、Annotation 恢复核对及 replay 索引查询按每批 500 IDs，避免 SQLite 查询变量上限和 AnnotationRepository.get_many(>500) 合同错误。
- 测试：新 tests/api/test_upload_request_recovery.py 覆盖“Material 完成但 receipt 写入失败”“准备完成但 Material 未提交”“Material 存在而 Annotation 缺失”“同请求异步双持锁”“Annotation 写入异常时不得删除已提交的源文件”五个场景；现有 tests/unit/test_upload_batches.py 与 ContextVar 测试并入 Remote Material Import API job。跨进程锁必须进一步进行真实多进程和 OSS UAT。
- 前置版本 42.24.322 在 GitHub 连接可见的首 20 个 Actions success；另有在线反馈 CI fixture 独立修复提交 b623f2066f2eb644424969a0a84e30314a81add1。Gate S6 实现+测试已提交长期分支，但最终准确 HEAD 的 CI 尚待完成，不能标记 CLOSED 或允许部署。
- 下一批：AUDIT-134 Storage Source generation / 上传时配置并发；本批没有修改 Storage Source 正式 Owner，也不更改 main。

## 2026-10-08 最小安全上线 Gate S5：AUDIT-175 外部版本删除/回退入口隔离（42.24.322）

- 当前新畅联外部 source_type=EXTERNAL/provider_type=CHANG_LIAN 的版本删除/回退，是远端先删除、然后本地 SQL CAS 的非原子序列；失败后 auto-publish 可能重新发布远端版本。补偿与 tombstone 尚未真实验收，采用最小安全上线隔离：两个 v12 版本退役入口在触发外部 I/O 之前以 HTTP 409 拒绝；本地算法版本 delete/rollback 保持原合同。
- 不修改 canonical AlgorithmSqlStore、ExternalAlgorithmPublishService、模型正式发布或 Durable Training，不引入第二版版本 owner。后续仅在完成持久 tombstone/远端失败后 reconcile、同版本并发竞态/OSS/外部联调验收后恢复开放该入口。
- 新增外部拒绝与本地允许的回归，并检查两个可达 API 均接入 guard。最新精确 HEAD 的 CI/E2E 尚需核验，不部署生产。

## 2026-10-08 最小安全上线 Gate S4：AUDIT-138/139 旧版本归属 fail-closed（42.24.321）

- 完整的 Durable Training finalizer 已有 attach_version_if_current（冻结 base + task idempotency），保持不动。
- 旧手工 POST /api/v12/projects/{project_id}/algorithms/{algorithm_id}/versions 曾在无可信 training/artifact 验证链时强行写 training_status=SUCCEEDED/artifact_verified=True；最小上线暂时在后端返回 409，避免通过旧入口伪造可自动发布版本。既有 _v42 legacy iteration 使用此入口也暂时被隔离。
- 旧 _v48_archive_training_version 仍可达，改用原 AlgorithmSqlStore 原子 attach_version_if_current，expected_current_version_id 来自 job 冻结 baseVersionId；并发首训/续训冲突保持 fail-closed，复制的临时候选版本目录在 CAS 冲突或重复幂等归档时删除；task_id 幂等沿用现有 SQL Owner，不新增版本 owner。
- 本批不打开手工版本归属，也不宣称 AUDIT-141/142 全场景已经完成；外部版本删除/回退 175 仍需独立验收和必要隔离。测试含真实 409 与源级确保 CAS，不替代数据库并发 E2E。
- 仅提交长期开发分支，精确 HEAD CI 和真实训练/外部发布 UAT 待核验，不部署。

## 2026-10-08 最小安全上线 Gate S3：AUDIT-181 服务端退出撤销（42.24.320）

- SignedSessionManager 保持唯一认证 owner，新增本机 DATA_DIR/auth 内 SQLite revocation index（session identity digest + hard expiry），验证签名和时效后查询撤销状态；未存任何 Cookie、密码、第三方 accessToken。DB 丢失时 read-only 检查 fail closed，不能凭空恢复已撤销会话。
- 新 token 增加 session-family sid，滚动 renew 继承相同 sid；旧无 sid token 以原始签名 username+created_at 作为兼容 family，防止旧 cookie 轮换后退出无法撤销前一代。logout POST 请求携带的有效 token 在服务端持久撤销，再删除浏览器 Cookie；撤销 I/O 失败返回 503、不报告退出成功。
- 回归覆盖原 Cookie/续期 Cookie、跨进程共享实例、旧 cookie 兼容、新登录独立、数据库缺失 fail closed。没有改变 Agent 机器 Bearer 流程。其他安全网关、用户现场 UAT 未验收。
- 版本 42.24.320；精确 HEAD CI 待核验；不 merge main/tag/release/生产部署。

## 2026-10-08 最小安全上线 Gate S2：AUDIT-086 清洗确认失败项不写成功（42.24.319）

- v47_confirm_clean 继续使用既有 _v47_validate_clean_confirmation 冻结结果 guard 和旧批量删除入口；删除失败条目会留在 MaterialRepository。旧实现把所有仍存在的选中素材（包括刚删除失败的坏图）写成 processed/cleaned。本批只对明确 delete_ids 做排除，避免把删除失败误标成处理成功；未要求删除的其余素材仍按原合同确认。
- 增加 mixed success/failure 与全失败路径回归，验证失败图片不会进入 patch_many、成功删除不会重生，其他图仍可正常确认；confirmation artifact 仍记录真实 delete_failures/processed_ids，不新增第二个 Cleaning Owner。
- 仍需后续修复普通上传 receipt 恢复 / 存储源版本，以及完整清洗 DELETE/确认的 E2E。精确 HEAD CI 和现场 UAT 未验收。

## 2026-10-08 最小安全上线 Gate S1：AUDIT-132 异步图片批次隔离（42.24.318）

- 决策：暂停普通分页/纯技术债；只处理真实数据完整性、安全、算法版本与可达生产链。生产部署继续禁止。
- app.py 原 threading.local 批次上下文在 FastAPI async upload_images 的 await file.seek 之间会被同一事件循环的其他请求覆盖。改用 ContextVar，每个异步任务独立保存既有批次字段和缓存；begin/active/end 三处统一读取与清除同一请求上下文。没有新增 Material/Annotation/Upload Owner、后台任务或存储表。
- 新增同一项目两个 coroutine 交错及跨项目交错测试；批次 identity、空批次提交和结束后的上下文清除均有覆盖。此批仅解决 AUDIT-132；AUDIT-133 receipt crash recovery、AUDIT-134 storage source revision、AUDIT-086 清洗确认失败写入、算法版本与服务端 logout 仍属于后续安全 Gate。
- 精确 HEAD CI 与并发文件上传/OSS 现场验收待确认，不能提前宣布所有上传风险 CLOSED。

## 2026-10-08 清洗 Audit 页码越界用例修正（42.24.317）

- `42.24.315` 的 Remote Cleaning Ubuntu Python focused 测试：146 passed、1 failed。唯一失败为新测试把 123 条记录在默认 page_size=20 下的 page=4 错误认定为越界；其实际上是合法页。精确改为 `page=4,page_size=50`（真实只有 3 页），保留非法页必须报错的原断言。
- 无生产代码变更；仍以新精确 HEAD CI 终态为最终证据。

## 2026-10-08 清洗分页 CI 精确断言修复（42.24.316）

- `42.24.315` 的 Frontend Runtime frontend job 发现两条纯测试维护缺口：新增 regexp 错将 `\\.` 写成 `\\\\.`，以及旧 `app.js?v=42.25.310` cache guard 未跟随已发布的 `42.25.315` 入口。
- 两条断言均保留并精确对齐正式前端语义；未删除、放宽其他守卫，未更改生产业务逻辑。上一 HEAD Actions 仍在运行中，不能宣称全绿。

## 2026-10-08 清洗标注质量 Audit 真实随机分页（42.24.315）

- 精确前置 HEAD `328d385e3aa307f5281941087aa435e97591eda7` 已核验：22/22 Actions 和 59/59 check-runs completed-success；VERSION 为 `42.24.314`。
- 原 `annotation_audit_results` SQLite Artifact 与 `flagged,image_id` 索引不变。`read_annotation_audit` 直接按索引 COUNT + `ORDER BY image_id LIMIT/OFFSET` 查询任意页，返回 total/page/page_size/total_pages；legacy cursor 语义不变。越界、非法组合明确拒绝，按任务结果读取时才附带当前素材 URL。
- 清洗详情标注质量复核移除手写 load-more，复用 `PlatformCore.pagination.mountPagination`（10/20/50/100、数字页、指定跳页、Loading/Error）；旧结果首屏保留有界首屏 20 条显示。请求 epoch + 任务/项目/弹窗身份判断防止晚响应污染新页。
- 不改图片质量分页、人工确认与删除范围，不新增 GT/Task/Material Owner 或 Poller；清洗 Audit 原始冻结摘要维持权威。旧 cursor 消费者不受影响。
- 新增 123 条 flagged + 1 条 unflagged 的后端分支测试（含第 3 页与旧 cursor）及前端来源守卫。具体测试结果以新 HEAD Actions 为准；生产 UAT 仍为 `PENDING USER UAT`。

# Codex / 人工接管交接记录

## 2026-10-08 清洗分页第二条 Real Chrome 旧断言修复（42.24.314）

- `42.24.313` Remote Cleaning Runtime 在新分页 UI 的问题类型筛选后，结果计数由旧版 `显示 32 / 32` 正确变更为 `显示 1–32 / 32`；原测试 `remote-cleaning.spec.mjs:416` 未同步。仅调整精确期望文案，仍对 32 条和全部 65 条进行验证。
- 不修改用户业务代码，不删除或降低清洗、标注、浏览器测试合同。精确 HEAD CI 仍需终态确认，用户现场验收为 PENDING USER UAT。


## 2026-10-08 ZIP/清洗分页相关 CI 守卫修正（42.24.313）

- 上一版 42.24.312 `Label Normalization Contract` 的实际标签治理用例通过，但源码 guard 仍要求旧 ZIP 静态资源版本 `422543`。同步为唯一正式入口 `422612`；不删除或放宽任何标签准入条件。
- Remote Cleaning Real Chrome 的旧断言要求 `显示 1 / 1`，清洗图片质量分页统一组件改为精确显示范围 `显示 1–1 / 1`；仅更新期望文案，没有修改清洗业务逻辑。
- 这两项为准确 CI 合同迁移，正式功能结果仍需精确 HEAD CI 全部结束，并由用户部署后 UAT。


## 2026-10-08 ZIP 标签映射审核统一数字分页（42.24.312）

- ZIP durable final owner `static/modules/zip-import-runtime.js` 现复用唯一 `PlatformCore.pagination.mountPagination`：支持数字页码、上一页、下一页、输入指定页码跳转、总数/页数与 10/20/50/100 每页数量。
- 保留 `labelMappingReviewPage`、`setLabelMappingReviewPage` 作为既有映射审核视图的唯一状态；分页仅影响现有 external_classes 的展示，不重新抓取完整 ZIP、不给标签自动匹配，不新增 owner 或 poller。
- 搜索自动回到第一页，用户映射、勾选状态跨页和 pageSize 切换仍由原 review state 持久保存；最终确认必须每个外部标签都显式映射。
- 轻量前端针对性断言与 250 类跨页/改变 pageSize 回归已添加，静态入口和 ZIP workflow guard 同步缓存版本；精确 HEAD CI 和现场 UAT 尚需核验。


## 2026-10-08 清洗分页 Chrome 真实回归合同同步（42.24.311）

- 上一提交的 `Remote Cleaning Runtime / real-chrome` 在图片质量分页被有意从 60 张“加载更多”改为默认每页 50 张后，旧 Playwright 用例仍检查旧 60 张/加载更多。产品数据和其他清洗进度测试没有失败证据。
- 现将同一真实 Chrome 用例改成覆盖默认 50 张、真实第 2 页 15 张、数字页码、上一页、输入指定页码跳转，以及切换质量筛选后显示准确数量。原先的清洗任务进度/确认、标注质量和人工确认保护断言保留。
- 不恢复旧“加载更多”、不删除测试或绕过安全合同；精确 HEAD CI 仍待确认。用户现场 UAT 未执行。


## 2026-10-08 全平台统一分页：清洗图片质量复核结果（42.24.310）

- 延续 `42.24.309` 长期分支 CI 完成后的代码，清洗任务详情中 `cleanImageReviewItems429` 的“加载更多 60 张”改为唯一 `PlatformCore.pagination.mountPagination`。列表来自当前已读取的任务结果 `reviewItems`，是冻结的任务 Artifact 视图，不再次加载全部素材或新增 Owner。
- 统一提供上一页/下一页、数字页码、输入页码跳转、总页数/总条数、10/20/50/100 条每页；质量筛选/问题类型变化回第 1 页；`v427CleanConfirm` 审核勾选 Set 不因翻页丢失。初始化弹窗后显式渲染页码挂载点；删除旧的图片质量“加载更多”视图路径。
- 标注质量 Full Audit 仍使用服务端 `next_cursor` 结果流，尚未补随机页能力，不把其错误地宣布为完成；下一批需单独核实持久化 Artifact 的页码能力。图片质量任务结果已由清洗结果接口返回整份 reviewItems，因此在这一个既有冻结集合上允许有界 view slice。
- 已同步源代码静态断言与 app.js 缓存版本；本条写入时精确 HEAD CI 尚待验收；GPU/OSS/真实业务场景为 `PENDING USER UAT`。


## 2026-10-08 训练恢复 CI Guard 过期精确版本对齐（42.24.309）

- `42.24.307` 的 recovery-contracts 前端测试 47/47 passed，workflow 的旧 source grep 仍断言 `training-recovery-runtime.js?v=422597`；当前主模块实际为 `v=422603`。
- 仅将该精确缓存版本 guard 同步到真实入口，未删除安全断言或修改恢复逻辑。42.24.308 AUDIT-182/183 产品提交保持不变。
- 本次精确 SHA CI 尚需终态核验，现场仍 `PENDING USER UAT`。


## 2026-10-08 AUDIT-182/183 跨页素材批量范围（42.24.308）

- `openBatch414(mode, ids=null)` 的无显式选择入口不再假定 `state.images` 是全部待清洗素材；改走既有 `MaterialBatchRuntime62` 的 `FILTERED` 冻结选择，Server estimate 显示真实数量。未处理页加入 `annotated=false` 筛选，阻止已标注素材被误纳入原始未处理操作。
- “清洗已选 / 已选无需清洗”不再与当前页/最近上传的 bounded 图片池重新交叉过滤；直接以跨页 `state.data412Selected` 交给 canonical `SELECTED`，由服务端检验数量和身份。
- “批量标注”保存完整跨页队列；当前页不可见的 image ID 单图进入时借助既有正式 Annotation GET 取得 Material 信息；有限的 100 条只读视图元数据缓存不保存 Ground Truth，正式审核和 CAS 均未绕过。
- 只增加针对性源码/前端测试，保留原有组件、Owner 和用户需要的显式审核。CI 尚需按精确 HEAD 核对；生产部署和大型数据视觉验收为 `PENDING USER UAT`。


## 2026-10-08 AUDIT-185 训练批量操作跨页选择与部分成功对账（42.24.307）

- TrainingTaskRuntime.batchAction 返回逐条 `succeeded_ids/failed_ids/skipped_ids`；暂停/继续/停止根据成功 HTTP 返回记录 ID，删除只根据 v48 `deleted_ids` 解除选择，不根据成功计数猜测。
- TrainingTaskVisibilityRuntime 保留跨页选择 Set，翻页不再按当前页面修剪 ID；部分成功只移除已证明成功 ID，失败/跳过项继续选中，全成功才退出批量模式；无第二任务/批量 Owner。
- 回归覆盖 A 成功 / B 失败 / C 跳过的选择结果及分页边界；同步 ESM cache key 与原有 workflow guard，无旧 Runtime 复活。
- 本条写入时 CI 尚待在精确提交 SHA 上验收；生产/真实浏览器环境为 `PENDING USER UAT`。


## 2026-10-08 统一分页第二阶段 CI guard 定向修正

- VERSION：`42.24.306`；`42.24.305` 的 Training Task Visibility workflow 中 `visibility-contracts` 已完成的前端单元测试为 103/103 passed，但源码 guard 仍核验已退役的 `training-task-visibility-runtime.js?v=422578`。实际唯一入口在 `static/main.mjs` 已提升为 `v=422605`。
- 仅把该 guard 与实际主入口同步；不改训练 Owner、页面功能、事件订阅、批量操作逻辑或测试约束。其余 `42.24.305` CI 结果仍按精确 SHA 单独记录，不提前宣称全绿。
- 本修正提交后的精确 HEAD CI 结果仍需核查；GPU/OSS/RKNN 与生产页面为 `PENDING USER UAT`。


## 2026-10-08 统一分页第二阶段 A 批（当前最新）

- VERSION：`42.24.305`；本批接入数据集素材/筛选、训练任务/历史任务、AI 候选审核三个高频 final owner。提交、推送与精确 HEAD CI 在本节写入时仍为 PENDING。
- 数据集 API 新增服务端 `page/page_size`，与 count/rows 同一 SQLite 只读事务、稳定 `created_at,id` 排序；旧 `cursor/limit` 响应字段保持不变。服务端拒绝页码小于 1 和每页数量超出 1–1000。
- 训练任务不新增第二份列表 truth，只把现有 `TrainingTaskRuntime` durable queue snapshot 的 view pagination 交给共享组件。AI 审核直接把目标页换算为 CandidateStore 数字 offset，保留关闭弹窗、切页及晚响应 sequence fence。
- 本地定向结果：前端合同 `44 passed`；Material API 正常/典型错误 `1 passed`；数据集浏览器直接第 50 页 `1 passed`；AI 审核浏览器主流程 `1 passed`。共享分页增高后暴露 AI grid implicit row 被压缩，已以 `grid-auto-rows:max-content` 修复并由同一浏览器用例验证。
- 清洗结果、导入明细、模型/转换及第三阶段入口仍按 inventory 后续独立提交；真实部署视觉、大数据和生产环境为 `PENDING USER UAT`。

## 2026-10-08 分页第一阶段 CI 合同同步（当前最新）

- VERSION：`42.24.304`。`42.24.303` 精确 HEAD 的产品相关测试已运行，但 Frontend Runtime 与两个 Windows contract 暴露两条过期的精确 cache-key 断言：`main.mjs?v=42.25.294` 与 picker `v=422548`。
- 当前只把断言推进到本批实际 cache-busted owner：`main.mjs?v=42.25.303`、picker `v=422603`。没有恢复旧静态资源、删除测试或放宽 owner/safety 断言。
- 修复后本地 focused frontend 仍需通过并推送；精确 `42.24.304` HEAD CI 仍为 PENDING。

## 2026-10-08 统一分页第一阶段与训练兼容性投影（当前最新）

- VERSION：`42.24.303`；长期分支：`feature/external-algorithm-publishing`。本节记录本地实现候选，提交、推送和精确 HEAD CI 仍为 PENDING。
- 根因：Compatibility POST 每次翻页都会重新走 selection → label contract → Material/Annotation 批量读取 → 全量 issues 构建；前端又对每页强制请求。现在只有页面读取使用 revision-complete 的有界只读投影，key 包含完整 selection/algorithm、Material/Annotation revision、label schema 与 dataset metadata digest；正式受理、Prepare 和 AUDIT-148 Snapshot 继续走 uncached canonical evaluator。
- `MaterialRepository.list_page` 与训练 picker 的 GT filter 新增真实 `page/page_size` 随机页能力，稳定排序仍为 `created_at,id`，count + rows 在同一 SQLite read transaction；既有 cursor/limit consumer 保持兼容，浏览器不遍历前置页、不水合全量素材。
- 唯一共享 UI 为 `static/modules/pagination.js`：上一页/下一页、数字页码/省略、输入与 Enter 跳转、真实总数/总页数、loading 防连点、失败提示、可选 page size、键盘 focus/ARIA、窄屏换行。组件不持有业务数据、不访问 API、不新增 Page Manager。
- 已接入训练素材选择、训练创建兼容性问题、训练任务详情持久化 input issues；筛选变更回第一页，请求取消/sequence fence 保留。
- 本地：相关 Python `125 passed`；共享分页/训练前端 `39 passed`；Real Chrome picker 随机跳到第 100 页 `1 passed`；1k/10k/20k lightweight scale `3 passed`，每个规模两页只调用一次 evaluator 且响应只含 50 条；Python/JavaScript 语法与 diff check 通过。
- 其余真实结果集分页仍按 `docs/PAGINATION_INVENTORY_V42_24_303.md` 分第二、第三阶段迁移；图片逐张工作台、轮播、实时日志等明确不是结果集分页。
- 生产数据、真实长时并发变更与部署视觉为 `PENDING USER UAT`。

## 2026-10-08 AUDIT-178 Storage Source 活动任务生命周期（当前最新）

- VERSION：`42.24.302`；长期分支：`feature/external-algorithm-publishing`；本节写入时本地实现与 focused tests 完成，提交/推送与精确 HEAD CI 仍为 PENDING。
- Storage Source destructive PATCH 与最终任务 publish/retry 共用 StorageSourceRepository 邻接的短 FileLock；锁不保存业务状态。活动依赖继续由 TaskRepository 状态、已有 payload/input-freeze/selection 与 MaterialRepository 派生，不新增 Dependency Manager、表或 Runtime。
- disable、config、credential replace/empty/clear 在 Import/Rescan、CLEAN/AI MaterialBatch、AI Annotation、input-pending TRAINING/PREPARE、RKNN calibration 仍可能读取源字节时返回 409；name-only 允许。终态和已仅剩证据确认的非 Import review stage 释放，lease recovery/排队/取消中仍保护。
- Import/Rescan 和 RKNN 外部 staging 在锁外，最终 publish 在锁内重验 runtime generation；任务活动后 destructive PATCH 被阻止，因此同一任务不会因 lazy provider 初始化混用配置 A/B。
- credential replace 使用新 versioned Secret ref 后切 SQLite 指针；SQLite 失败只删除未发布 Secret，旧 ref 不受影响。旧 Secret 清理失败会回滚完整 Source generation；task artifact 不含 credential。
- 本地 focused：Storage Source lifecycle/API `11 passed`；conversion、remote prepare、MaterialBatch router 关联回归合计 `23 passed`。最终提交前仍会运行第一批活动素材依赖回归、语法/import 与 diff check。
- AUDIT-152 H1→H2 清洗证据回归随相关套件通过。现有 1k/10k/20k selected-annotation batching 合同通过，20k synthetic 约 `0.16s` 且严格 `<=500`/批、无逐图 Annotation get。只读审计同时确认 compatibility endpoint 的每次翻页当前仍重新执行全选区 compatibility evaluation；这是既有性能问题、未改变正确性，按指令独立排入后续批次，本批不引入第二缓存 Owner。
- `42.24.301` 精确 HEAD：45/46 workflows success；唯一 failure 是 workflow 仍 grep 已被 AUDIT-149 安全 fence 替代的旧 `return repository.upsert_many(records)` 字面量，测试本体 41 passed。本批把 guard 更新为检查 lifecycle fence + bounded `persisted_materials = repository.upsert_many(records)`，没有放宽产品断言。
- 真实 OSS、生产 Keyring、Agent/RKNN、GPU 与长时间 mixed-source 任务为 `PENDING USER UAT`。
- 设计/计划：`docs/superpowers/specs/2026-10-08-storage-source-task-lifecycle-design.md`、`docs/superpowers/plans/2026-10-08-storage-source-task-lifecycle.md`。

## 2026-10-08 AUDIT-084 / AUDIT-168 活动任务素材依赖（当前最新）

- VERSION：`42.24.301`；提交/远端 HEAD：`6109bd0b0633514b4bcea6cb5b9c895509a39c6e`。精确 HEAD 为 45/46 workflows success；唯一 failure 是过期 source grep，job 内 41 项 pytest 全部通过，已在 `42.24.302` 对齐当前更强 lifecycle guard。
- 删除发布、训练最终受理、Agent RKNN INT8 转换最终受理现在共用既有 project-scoped Material/Annotation lifecycle fence。先落库的活动任务或删除任务获胜，另一方以 409 fail closed；没有新增 Dependency Manager、Task Owner、Repository 或状态表。
- MaterialBatch 删除 owner 从现有 TaskRepository + ArtifactStore 派生活动输入引用：TRAINING 读取 request/input-freeze image IDs；MODEL_CONVERSION 读取 portable calibration 的 image/object identity。终态、排队取消和正常完成通过 TaskStatus 自动释放，不写易泄漏的独立 pin。
- `DELETE_SOURCE` 在不可逆 provider delete 前重验活动引用并写入 Material 内部短 claim；远端/本地存储 I/O 在 fence 和数据库事务外。删除返回后不再插入取消点，立即完成 AnnotationRepository + MaterialRepository 正式删除。响应丢失/Worker 异常时保留 claim、tombstone 和 delete-attempt evidence，原任务 retry 可确认对象缺失并完成索引删除。
- RKNN snapshot/stat/staging 保持在锁外；任务最终创建前重新核验 calibration 的 `image_id / storage_source_id / object_key / size_bytes / sha256`、来源可用性和删除 claim，禁止自动换校准图。
- 本地直接回归：活动依赖确定性单测 `4 passed`；conversion portable contract + 新依赖测试 `16 passed`；Material delete/lifecycle、training ground truth/input freeze/request `71 passed`；取消落在 provider delete 后与 provider 响应丢失 retry 两条交错均通过。Python 语法/import、diff check 会在提交前再次执行。
- 真实 OSS、Agent 排队、RKNN 板卡、GPU 训练与生产 Worker 崩溃恢复为 `PENDING USER UAT`。这些环境未现场验证，不得把本批写成生产完全 CLOSED。
- 设计/计划：`docs/superpowers/specs/2026-10-08-active-material-task-dependencies-design.md`、`docs/superpowers/plans/2026-10-08-active-material-task-dependencies.md`。
- 下一独立批次：AUDIT-178 Storage Source 破坏性 PATCH 生命周期；不得与本提交混合。

## 2026-10-08 R0 Material / Annotation 并发生命周期与单调投影（当前最新）

- VERSION：`42.24.300`；长期分支：`feature/external-algorithm-publishing`。
- 新增 project-scoped、跨进程、线程内可重入的短生命周期 FileLock。它只做协调，不保存业务状态，不是第二 Repository/Runtime。
- AnnotationRepository 正式 annotated/confirmed_empty 写在该边界内核验 Material 存在、无 dataset delete claim、来源可用、冻结 content SHA 一致、Annotation expected_version 和 active label，然后提交 GT 与派生投影。
- Dataset DELETE 只在 claim+backup 与 Material/GT finalize 的短阶段拿同一 fence；文件 staging 在 fence/DB transaction 外。Storage Rescan 的 H1→H2 Material commit 同样受 fence 保护。
- AI Candidate 的 `source_content_sha256` 进入最终正式批量写，而不是只在批量预检阶段比较。人工普通保存和补审都要求页面读取的 `expected_version + source_content_sha256`。
- MaterialRepository 新增唯一 `patch_annotation_projections`：持久化 `annotation_version`，新版本更新、旧版本 no-op、同版本同 digest 幂等、同版本异 digest 整批 fail closed；payload、label/scope 索引同事务更新。历史 index worker 和 label remap 已迁移。
- 本地最终相关回归已通过：核心 lifecycle/projection、AnnotationRepository、AI commit、Rescan、Dataset delete/recovery、训练请求与 Material API 211 项；批量/索引契约 6 项；前端工作台契约 10 项；Real Chrome 主要标注/筛选路径 8 项；Python 语法与 diff check 通过。最终提交/推送及精确 HEAD Actions/check-runs 仍以后续记录为准。
- `42.24.297` 精确 HEAD CI 的 Label Normalization Contract 暴露 deferred structured import 将显式空标注误降级为 `unannotated`；`42.24.298` 恢复 AnnotationRepository 的 canonical 默认（最终空标注为 `confirmed_empty`，普通上传仍显式传 `unannotated`）。
- `42.24.298` 精确 HEAD CI 的 Material Annotation Atomicity 仍锁定旧的“Material 尚不存在时先写正式 GT / 每图一次 upsert”顺序。`42.24.299` 将合同对齐为 Material 身份批量提交后再执行一次 bounded `upsert_many`，每张图仍只产生一个 v1 正式 Annotation；47 项完整 atomicity workflow 合同本地通过。
- `42.24.299` 同 workflow 的第二个 job 仍监控已退役的通用 `MaterialRepository.patch` 并断言 100 次逐图 upsert；`42.24.300` 改为监控唯一 version-monotonic projection owner，断言一次 100-row Annotation batch + 一次 Material projection batch。该 job 原样 45 项本地通过。
- 设计与计划：`docs/superpowers/specs/2026-10-08-material-annotation-lifecycle-design.md`、`docs/superpowers/plans/2026-10-08-material-annotation-lifecycle.md`。

## 2026-10-08 AUDIT-099 / AUDIT-098 commit fence（当前最新）

- VERSION：`42.24.296`；长期分支：`feature/external-algorithm-publishing`。
- AUDIT-099：Storage Rescan 的每条正式 Annotation 写入携带预检时读取的 `expected_version`。AnnotationRepository 在同一个 `BEGIN IMMEDIATE` 中执行整批 CAS；冲突整批回滚并返回“重新 Rescan”错误，不更新 Material projection。
- AUDIT-098：MaterialBatch AI 的 success/empty/failed CandidateStore append 均带 execution commit guard；BatchSelection transition 支持同样的提交前 guard。cancel、lease loss 或 generation replacement 是控制流，不能落成 failed candidate 或推进旧 selection。
- 未新增 Annotation/Candidate/Task Owner；候选持久化后的避免重复计费恢复语义保留。
- 本地：核心 commit/rescan/MaterialBatch API `25 passed`；关联 annotation/material `52 passed`；durable remap/cleaning `32 passed`；语法与 diff 检查通过。两条既有 Windows remote ZIP review 用例因 staging 临时父目录创建失败而未进入本批代码，需以 Linux CI 为准。
- `42.24.295` 标签范围批次已确认 31/31 workflows、86/86 checks 全部 completed-success。`42.24.296` 仍需推送并读取精确 HEAD 的终态。

## 2026-10-08 训练标签审核范围适配闭环（当前最新）

### 当前实现候选

- 长期分支：`feature/external-algorithm-publishing`
- VERSION：`42.24.295`
- 设计提交：`2944c7fe`
- 生产实现提交：`27f74080`。其 CI 暴露的是旧测试/守卫契约漂移；`42.24.295` 已定向同步路由注入、显式空样本补审、兼容性预检 fixture 与 recovery cache key，最终 CI 仍以新 HEAD 为准。

### 已实现合同

1. AnnotationRepository 仍是唯一 Ground Truth Owner；普通保存把既有 `annotation_scope` 原样带入正式 CAS 写入，不再自动扩为全部 active labels。
2. “保存并确认审核”默认不勾选任何待审核类别，仅把用户显式勾选且仍 active 的具体标签加入 scope；禁止提交 `*`。框与 scope 在同一个 AnnotationRepository `upsert(expected_version=...)` 中保存。
3. 补审提交携带打开工作台时的 Material content SHA。后端在写入前检查内容代际、删除/来源状态和标签治理状态；写入后再次核对 Material，竞态变化时保持/恢复复核标记并 fail closed。
4. Picker compatibility、训练提交 admission、TRAINING_PREPARE 与 `project_training_rows` 共用 `training_material_scope_issue`。最终 Snapshot 的 AUDIT-148 scope gate 原样保留，不能被预检结果绕过。
5. 问题素材显示已审核/本次要求/缺失标签，支持搜索、类型筛选、游标分页、打开真实标注工作台以及仅从当前草稿排除。Prepare 阶段发现漂移会把全部问题分页持久化到当前训练任务 ArtifactStore，现有 TrainingRecoveryRuntime 读取展示，不新增 Poller 或任务 Owner。
6. 旧无 scope 数据只对 annotated 正样本从真实框标签恢复最小可证明范围；旧 confirmed_empty 不推断全标签。已被旧 UI 扩为全 active 的历史范围无法可靠判别，本批明确不批量回写。

### 本地验证与边界

- CI 契约修正回归：Python 路由挂载 `4 passed`；前端 owner/提交合同 `18 passed`；相关 Real Chrome 首轮 `23 passed / 2 failed`，两处测试问题修正后失败项复跑 `2 passed`。生产侧 Snapshot、提交 admission 与 Prepare fail-closed 均未放宽。

- 直接相关 Python 回归：143 passed。
- 标签治理/显式合并回归：18 passed。
- 直接相关前端/缓存链回归：76 passed；修改涉及的 Python/JavaScript 基础语法检查通过。
- 未进行大规模压测、真实 GPU、OSS、畅联生产接口、Rockchip 实板或全平台浏览器 E2E；这符合本批简化测试指令，但这些环境不得标记为 VERIFIED。
- 下一优先级在本 HEAD 全部 CI completed-success 后回到 AUDIT-099、AUDIT-098。

## 2026-10-05 会话迁移 / 文档权威关系 / 下一轮启动点（当前最新）

### 0. 本节写入前真实基线

本节写入前重新读取远端，不沿用旧会话 SHA：

- 分支：`feature/external-algorithm-publishing`
- HEAD：`18eeb5a59d7319841d5f0a992abf1b7eccd75f0a`
- 提交：`docs: hand off delivery reconciliation closure`
- VERSION：`42.24.108`
- GitHub Actions：**21 / 21 workflow runs completed success**
- failure / queued / in_progress：**0 / 0 / 0**

本次只整理交接与长期合同文档，不修改生产 runtime。正式版本按规则最小 patch +1 到 `42.24.109`。本次文档提交产生的新 HEAD 必须由下一会话重新读取 Actions，不能把上面的 21 / 21 自动外推到新 HEAD。

### 1. 文档权威顺序已经重新整理

下一会话按以下顺序读取：

1. GitHub 真实远端 HEAD / `VERSION.txt` / 最近 commits / Actions / completed failure logs；
2. 本文件最顶部最新章节；
3. `docs/PROJECT_HANDOFF_CURRENT.md` 顶部 2026-10-05 最新覆盖；
4. 发布 / 回退 / GC 任务再读 `docs/EXTERNAL_ALGORITHM_PUBLISH_PHASE2.md`；
5. 可直接复制的接手指令：`docs/CODEX_TAKEOVER_PROMPT_2026-10-05_DELIVERY_CLOSURE.md`。

旧文档和旧章节只作为历史证据。特别是任何仍写 `VERSION=42.24.0`、把 RK3578 当当前产品正向能力、或把 external reconciliation / staging GC 当尚未实现的旧段落，都已经被 2026-10-05 最新章节 supersede。

### 2. 当前项目背景与已关闭主链

本项目是畅联云算法训练平台，长期分支为 `feature/external-algorithm-publishing`。当前主链已经形成：

Training Picker
→ AnnotationRepository Ground Truth
→ Training Label Contract
→ task-local Training Projection
→ Source GT identity freeze
→ Dataset Snapshot / Dataset Revision v2
→ Split / Input Freeze
→ canonical Resource Planner
→ Trainer
→ verified ModelArtifact
→ 新畅联 Version / Weight
→ conversion Weight
→ RKNN board validation
→ reconciliation / rollback / exact-ref GC。

本轮从 `42.24.76` 开始重点深审的发布 / 回退 / GC / external reconciliation 链，截至 `42.24.107` 已完成主要收口，`42.24.108` 已写入正式交接。不要重新设计这些已经 CLOSED 的 owner。

### 3. 当前长期产品合同

- AnnotationRepository 继续是唯一 Annotation Ground Truth owner。
- ModelArtifact 继续是唯一 canonical 模型产物 owner。
- external publication 继续使用唯一 publication / auto-publish owner。
- Remote execution staging GC 继续使用唯一 `RemoteExecutionStagingLifecycle`，复用 storage Worker heartbeat。
- version rollback/delete 继续复用 `version_operations` cleanup journal。
- RKNN 板端验证只提升同一 canonical artifact，不建立 verified 第二身份。
- 当前产品 Rockchip 转换目标只有 **RK3568 / RK3576**。
- **RK3578 必须保持产品合同负向 fail-closed**；RK3588 当前也不开放。
- external Version / Weight 恢复、漂移 reconciliation、远端删除恢复、歧义 UNKNOWN 已收口。
- version retirement 与训练 / conversion / deployment / board / ModelArtifact / publish 新引用创建之间已有同一 delivery fence，禁止绕开。

### 4. 下一轮真正的 OPEN，不再是开放式重构

下一会话不要继续“为了再保险”扩大 external / GC 架构。只有出现真实证据才重新进入已关闭主链。

优先顺序：

1. 重新读取新 HEAD 的 Actions；任何 completed failure 先读真实 job log。
2. 若用户提出新的产品需求，先找到最终 runtime / canonical owner，再做最小改动。
3. 若要做生产验收，重点是**真实环境证据**而不是继续加模拟 owner：
   - Linux / NVIDIA 真实训练与推理；
   - 正式 OSS PUT / STAT / Range GET / DELETE；
   - 新畅联生产 Version / Weight create / recover / edit / delete / drift reconciliation；
   - RK3568 / RK3576 实板 RKNNLite 验证。
4. 若发现真实 orphan / publication drift / rollback inconsistency，必须先证明 exact identity / reference truth，再扩展现有 owner；禁止新建第二套 GC / publication / ModelArtifact owner。
5. 性能继续按 1k / 10k / 20k 约束：禁止 N+1 OSS/head、无界远端 reconciliation、全量 JSON hydration、O(N²) Python 状态。

### 5. 继续执行的硬约束

- 不 merge main；
- 不 tag；
- 不 release；
- 不 force push；
- 不删除测试；
- 不放宽测试；
- queued / in_progress 绝不能当 success；
- 每个正式提交 `VERSION.txt` 最小 patch +1；
- 不写死 Windows 路径；
- 前后端合同保持一致；
- 先确认 canonical owner，再修改；
- zero-reference 后才删除旧 owner；
- 不新增第二 Annotation GT / TrainingTaskRuntime / Scheduler / planner / GPU reservation / CandidateStore / ZIP / ModelArtifact / publication / conversion artifact identity / staging GC owner。


## 2026-10-05 发布 / 回退 / GC / 新畅联对账主链最终交接（当前最新）

### 0. 当前真实绿基线

本节写入前已重新读取远端真实状态，不沿用旧会话 SHA：

- 分支：`feature/external-algorithm-publishing`
- HEAD：`056f78dbe31598b22f78b45a297a72ab182c58ca`
- 提交：`test: align conversion version reference fixture`
- VERSION：`42.24.107`
- 当前 HEAD GitHub Actions：**22 / 22 workflow runs completed success**
- 当前 HEAD check-runs：**59 / 59 completed success**
- failure / queued / in_progress：**0 / 0 / 0**

本节提交只用于交接收口，正式版本最小 patch +1 到：

`42.24.108`

不修改 Annotation Ground Truth、Training Picker、Dataset Revision、训练运行、conversion runtime、ModelArtifact、external publication 或 GC 生产逻辑。

> 注意：本轮会话最初从 `42.24.76` 接手，但远端期间被其他会话持续推进到 `42.24.107`。后续会话必须重新读取远端，不得再把 `a9eb278... / 42.24.76`、`257558bc... / 42.24.78`、`1e222241... / 42.24.99` 等历史 cutoff 当成当前基线。

### 1. 本轮原目标已经基本完成，不要重新扩张

本轮最初要求继续深审：

`conversion artifact identity`
→ `RKNN board validation`
→ `external weight reconciliation`
→ `external version delete / rollback`
→ `local version rollback`
→ `artifact GC / orphan cleanup`

截至 `42.24.107`，这条主链已经按单一 owner / fail-closed / exact identity 原则完成主要收口。

除非出现**新的真实 CI 红灯、现场复现、远端接口返回或数据不一致证据**，下一会话不要继续为了“再保险”扩张这条链，也不要新增第二套 artifact / publication / GC owner。

### 2. CLOSED：version rollback / delivery artifact 清理与失败续清理

`42.24.76` 已实现 version-level delivery purge：

- 只针对 `project_id + algorithm_id + version_id`；
- immutable model object 删除成功后才删除 canonical ModelArtifact row；
- 失败时 `ALGORITHM_VERSION_ARTIFACT_PURGE_FAILED` fail-closed；
- external publication/version-owned mapping/legacy state 只清目标 version。

`42.24.77` 补齐 interrupted purge 恢复能力：

- 继续复用既有 `version_operations` 作为唯一 cleanup journal；
- 被删版本 metadata 已消失后，仍可从 bounded cleanup snapshot 幂等续清理；
- cleanup_completed 再次重试直接返回 already-completed；
- **不会重复调用新畅联 Version 删除，也不会重建被删 version metadata。**

不要新建第二套 rollback cleanup queue / GC journal。

### 3. CLOSED：RKNN validation 只提升同一 canonical artifact

`42.24.78` 已关闭“板端验证产生第二 artifact identity”的风险：

- RKNN 板端验证后只刷新同一 ModelArtifact 的 metadata；
- artifact identity 继续绑定 `version + target + chip + sha256`；
- 已上传 object_key / artifact_id 不变；
- validation truth 可从 `converted_unverified` 提升到 `hardware_verified`；
- 板端成功后只重新唤醒既有 external publication owner 做幂等 reconciliation。

禁止创建“verified RKNN 第二 ModelArtifact”。

### 4. CLOSED：Rockchip 产品 capability truth

`42.24.79 ~ 42.24.83` 完成 conversion UI/runtime/capability 合同整理；随后正式纠正产品支持集合。

当前产品 canonical Rockchip target：

- `RK3568`
- `RK3576`

`RK3578` 不是当前 RKNN-Toolkit2 产品 target_platform，必须保持负向 fail-closed；`RK3588` 虽存在官方能力，但当前产品合同仍不开放。

转换 UI：

- 继续使用原 conversion owner；
- chip 使用 capability-driven SELECT；
- 不恢复裸文本输入；
- 创建任务后原位刷新 conversion history；
- 不允许重复叠加第二个“版本转换”弹窗。

旧 handoff 中曾把 RK3578 作为正向能力的章节是历史记录，均已被后续 `42.24.81+` supersede。

### 5. CLOSED：Remote execution staging GC 唯一 owner

`42.24.86+` 已把 staging lifecycle 收到唯一 owner：

`RemoteExecutionStagingLifecycle`
（兼容旧 `RemoteMaterialStagingLifecycle` durable journal/state）

运行 owner：

- storage Worker；
- 复用既有 Worker heartbeat；
- 不新增独立 timer / thread / scheduler。

覆盖的 task-owned staging 包括：

- MATERIAL_IMPORT；
- MODEL_CONVERSION；
- TRAINING result ZIP；
- MATERIAL_BATCH / cleaning review；
- RKNN board task-owned model/input（后续专门收紧）。

删除合同：

- 只接受 exact `remote-execution/{project_id}/{task_id}/...`；
- 必须有 `storage_source_id + object_key + size + SHA256`；
- 删除前重新 stat 校验；
- 禁止 `list_objects`；
- 禁止 prefix delete；
- provider/identity 不确定时保持 PENDING/CONFLICT，后续 heartbeat 重试。

明确**不属于普通 staging GC**：

- canonical ModelArtifact immutable object；
- remote-training shared bundle；
- formal material object；
- external Weight/publication mapping；
- 仍作为 durable evidence 的 RKNN board output。

不要建立第二套 staging GC owner。

### 6. CLOSED：conversion local orphan / retry race

`42.24.98 ~ 42.24.99` 补齐 control-plane 本地 conversion orphan：

- remote output 下载到 `deploy/jobs/<task>/artifacts` 后、finalization 前失败，可精确撤销本次新文件；
- 进程崩溃由 storage Worker 同一 lifecycle 兜底；
- exact local path + size/SHA256 + durable generation evidence；
- job 已 done/blocked_by_hardware 或 canonical ModelArtifact 已接管时保持 PROTECTED；
- retry generation 开始后旧 terminal snapshot 不得继续删新 generation 正在使用的文件；
- GC 与 commit 复用 conversion commit fence 和 model delivery version fence。

禁止另起 local conversion janitor。

### 7. CLOSED：remote training generation-scoped orphan

`42.24.96 ~ 42.24.97` 已收口 remote training provisional delivery orphan：

- unattached remote-training final model delivery 进入同一 lifecycle；
- attachment/reference truth 使用 deterministic version identity；
- 保护必须匹配 exact version_id，不允许“同 task_id 任意 generation”误保护；
- generation-2 成功后，generation-1 失败 provisional delivery 到期可精确清理；
- 真正 attach 的 canonical version/model 保持 PROTECTED。

remote-training shared dataset bundle 仍不是 task-owned staging，禁止按 task GC。

### 8. CLOSED：RKNN board validation 与 version retirement

`42.24.100 ~ 42.24.101` 已完成板端引用和 durable evidence：

- active RKNN board DEPLOYMENT_TEST 会通过 `source_conversion_job_id → conversion source_trace` 回溯 version；
- QUEUED/RUNNING/CANCEL_REQUESTED 时 version rollback/delete 必须 fail-closed；
- 成功验收把 `hardware_verification.result_output_storage` 持久化为 exact object identity；
- board output 在 version 存活期间属于 durable hardware evidence，不由普通 staging GC 删除；
- version 正式 retirement 时由既有 version cleanup owner 精确删除；
- 删除前再次 stat size/SHA256；
- 失败继续走既有 version operation retry journal；
- 删除对象后保留 job/manifest 验收审计 metadata，并标记 evidence unavailable/deleted。

### 9. CLOSED：External Version / Weight 恢复、漂移和歧义

`42.24.102`：

- 恢复远端已有 Weight 后，不再因为拿到 weightId 就直接 SYNCED；
- 统一通过既有 edit owner 补齐 canonical `computePlatformId / chipCode / fileName / filePath`；
- 远端已有 Weight 时不重复 create。

`42.24.103`：

- 复用唯一 auto-publish worker 做低频远端漂移对账；
- 正常检查窗口约 6h；
- 失败约 15min 后重试；
- 单轮最多检查 20 个 Version；
- 同 productId Version list 复用缓存；
- Weight 列表按 Version 一次读取，避免逐 Weight N+1；
- 网络失败只记 remote_check_error，不误判删除。

发现远端 Weight 被删：

- provider mapping 退回 PENDING；
- 原 publish owner 只恢复缺失 Weight；
- 不重复创建 Version。

发现整个远端 Version 被删：

- 清理 stale provider IDs；
- 再由原 publish owner 恢复/创建 Version + Weight。

`42.24.104`：

- 如果远端同一 canonical Weight identity 出现多个候选，publication + mapping 进入 UNKNOWN；
- auto-publish blocked；
- 不 edit 任意候选；
- 不 create 第三个 Weight；
- 必须人工消歧后才能继续。

这条链已经完成本轮收口。不要再新增“第二 reconciliation worker”。

### 10. CLOSED：version retirement 与“新引用创建” TOCTOU

`42.24.105` 已补齐 retirement preflight 之后新任务才创建的竞态：

统一复用既有：

`model_delivery_version_fence`

覆盖：

- 训练创建；
- conversion 创建；
- 普通 deployment test；
- RKNN board validation；
- version rollback/delete；
- ModelArtifact upload/retry；
- external publish。

拿锁后必须重新读取 version truth：

- version 已退役 → `ALGORITHM_VERSION_REFERENCE_RETIRED`；
- 迭代训练 current_version 已变化 → `ALGORITHM_VERSION_REFERENCE_STALE`。

由此形成双向 fence：

- task/reference 先创建 → retirement 后续会看到 active reference 并拒绝；
- retirement 先完成 → task/reference 创建会发现 version 不存在并拒绝。

`42.24.106 ~ 42.24.107` 只是在 CI 中修复旧测试夹具，使其先创建真实 canonical version；生产 fence 不放宽。

### 11. 现阶段权威结论

截至 `42.24.107`：

- external Version / Weight create / recover / edit / delete / drift reconciliation：已收口；
- version rollback + local cleanup + retry journal：已收口；
- canonical ModelArtifact identity / validation promotion：已收口；
- remote execution staging exact-ref GC：已收口；
- conversion local orphan GC：已收口；
- remote training generation orphan：已收口；
- RKNN board input/model staging 与 output durable evidence retirement：已收口；
- create-reference vs version-retire TOCTOU：已收口。

因此下一会话**不要继续把“external Weight reconciliation / artifact GC/reference truth”当成开放式重构任务**。

只有出现以下证据之一，才重新进入该链：

1. 当前 HEAD 的真实 workflow/check failure；
2. 现场可复现数据不一致；
3. 新畅联真实接口返回与现有合同不一致；
4. storage object / ModelArtifact / publication mapping 有可证明 orphan；
5. version retirement 被真实 active task/reference 绕过；
6. 性能数据证明现有 bounded reconciliation/GC 不够。

### 12. 仍需长期保持的严格规则

继续遵守：

- 不 merge main；
- 不 tag；
- 不 release；
- 不 force push；
- 不删除测试；
- 不放宽测试；
- queued / in_progress 绝不算 success；
- 一个 workflow success 绝不能说全部可部署；
- 每个正式提交 VERSION 最小 patch +1；
- 不写死 Windows 路径；
- 先找到真实 runtime / canonical owner，再修改；
- zero-reference 后才删旧 owner；
- 不新增第二 Annotation GT owner；
- 不新增第二 TrainingTaskRuntime / Scheduler / resource planner / GPU reservation owner；
- 不新增第二 CandidateStore / ZIP owner；
- 不新增第二 ModelArtifact / publication / conversion artifact identity / staging GC owner。

性能继续按 1k / 10k / 20k 思考，禁止 N+1 OSS/head、无界远端 reconciliation、全量 JSON hydration、O(N²) 状态。

### 13. 下一会话启动顺序

下一会话第一步仍必须重新读取：

1. `origin/feature/external-algorithm-publishing` 当前 HEAD；
2. `VERSION.txt`；
3. 最近至少 20 commits；
4. 当前 HEAD 所有 GitHub Actions / check-runs；
5. 所有 completed failure 的真实 job log；
6. 本文档最顶部最新章节；
7. 与本次新任务相关的真实生产 owner / test / workflow。

如果开始时远端仍然是：

- HEAD `056f78dbe31598b22f78b45a297a72ab182c58ca`
- VERSION `42.24.107`
- 22 / 22 workflows success
- 59 / 59 check-runs success

则可把它作为当前生产代码绿基线。

但本交接文档提交后预计 HEAD/VERSION 会最小递增到新的 docs-only cutoff；新会话必须以**实际远端**为准。

### 14. 下一步建议，不再主动扩张已 CLOSED 链

如果没有新的现场问题：

- 先做一次**部署前最终状态核验**，确认最新 HEAD 的全部触发 workflow 终态；
- 再根据用户接下来实际提出的功能/现场问题进入对应模块；
- 若只是“检查技术债”，只做有证据、影响正确性/性能/可维护性的定点清理，不做大爆炸重构；
- 不要因为历史 handoff 里仍存在 RK3578、旧 staging GC、旧 remote Weight 等描述就回退已被 supersede 的合同。

---


## 2026-10-05 Conversion portable CI fixture / version truth 对齐（最新）

- 上游提交：`9d37a36cf745339dfc933506d25bcac49a404b9e` / VERSION `42.24.106`。
- `Remote Conversion Runtime` 的 9 个失败共享同一旧测试 helper：`_patch_creation` mock 了 `version::algorithm-a::version-1` source lineage，却没有提供对应算法/version canonical truth。
- 本提交只在该 focused conversion fixture 中补齐 `algorithm-a / version-1`，继续让生产 version reference fence 严格校验；不把不存在的版本重新视为合法，不放宽转换参数/资源/portable transport 测试。
- 生产代码不变，正式版本：`42.24.107`。


## 2026-10-05 Version reference fence CI fixture 对齐（最新）

- 上游提交：`6bcf917546a9535adc07e6d82a81c1f9ee88504b` / VERSION `42.24.105`。
- `42.24.105` 首轮 CI 的 `tests/api/test_deployment_test_runtime.py::test_detection_batch_metadata_history_and_review_are_durable` 暴露旧测试夹具：它提交 `model_source=algorithm_version` 和 `algo-feedback / ver-feedback`，但算法数据库里从未建立该正式版本。
- 新的 version reference fence 正确以 `ALGORITHM_VERSION_REFERENCE_RETIRED` 拒绝不存在的正式版本；不能为了旧夹具放宽生产合同。
- 本提交把该集成测试改为先建立真实 `algo-feedback / ver-feedback` 算法版本，再继续验证 detection batch metadata、history 和 feedback evidence 链；生产代码不变。
- 正式版本：`42.24.106`。


## 2026-10-05 Version retirement / 新引用创建竞态收口（最新）

- 上游绿基线：`a2fff0998c2fe56ce3431ec7d8408a78010235ea` / VERSION `42.24.104`，20 / 20 workflow runs、59 / 59 check-runs completed success。
- 本提交正式版本：`42.24.105`。
- 最后一轮 retirement reference truth 审计发现：版本删除/回退、ModelArtifact 上传/重试和 external publish 已共享 `model_delivery_version_fence`，但“新建活动版本引用”的任务入口此前没有加入同一 fence。理论竞态为：retirement preflight 通过后，训练/转换/部署测试才落入新任务；随后远端 Version 与本地版本元数据已经删除，cleanup 晚检虽然会保留文件，却无法撤销前两步。
- 当前不新增第二锁/第二 owner。训练创建、模型转换创建、普通 deployment test、RKNN 板端验证统一复用既有 `model_delivery_version_fence`；拿锁后重新读取算法/version truth，版本已退役则 `ALGORITHM_VERSION_REFERENCE_RETIRED` fail-closed。
- 迭代训练额外要求拿锁后的 `current_version_id` 仍等于创建页最初读取的版本；若期间当前版本发生变化则 `ALGORITHM_VERSION_REFERENCE_STALE`，要求刷新后重新确认。
- durable 任务引用一旦创建，retirement 随后拿锁时会由既有 `_algorithm_version_active_references` 看见并拒绝删除；若 retirement 先拿锁并完成，任务创建拿锁后会因版本不存在而拒绝。由此关闭 create-vs-retire TOCTOU 窗口。
- 不修改 Annotation GT、Training Picker、Dataset Revision、Scheduler、TaskRepository、ModelArtifact identity、external publication owner 或 staging GC owner。


## 2026-10-05 External Weight 歧义 fail-closed 最终收口（最新）

- 上游绿基线：`0e0296e05ee3f12fd9dabe45ca21a6ff9df06b66` / VERSION `42.24.103`，23 / 23 workflows completed success。
- 本提交正式版本：`42.24.104`。
- `42.24.103` 已增加 6h/15min、单轮 20 Version 的 bounded 远端 Version/Weight 漂移对账，并在权威缺失时把 provider mapping 退回 PENDING，由原 publish owner 自愈。
- 本提交只补 fail-closed 尾边界：如果旧 `weightId` 已不在远端 Version 下，但同一 canonical `fileName + computePlatformId + chipCode + filePath` 出现多个候选，artifact mapping 与 version publication 同时进入 `UNKNOWN`。
- auto-publish 对 `blocked=True` 不再调用 publish；不会 edit 任意候选，也不会 create 第三个 Weight。后续自动周期继续保持跳过，必须先人工消歧远端 Weight。
- 新增回归构造两个完全相同身份的远端 Weight，验证 Version publication=UNKNOWN、mapping=UNKNOWN、Weight create/edit 计数均不增加。
- 至此 external Version/Weight create/recover/edit/delete、远端漂移、rollback fence、ModelArtifact/staging/orphan GC 主链已完成本轮收口。后续除非出现真实 CI/现场 bug，不再继续扩张该链路。

## 2026-10-05 External Version / Weight 远端漂移低频对账收口（最新）

- 上游绿基线：`5970bddeff5c2751edba536729fdbf76b3309862` / VERSION `42.24.102`，23 / 23 workflows、59 / 59 check-runs completed success。
- 本提交正式版本：`42.24.103`。
- 审计确认：既有 auto-publish worker 每 30 秒做一次本地恢复扫描，但 `publication_requires_sync()` 只看本地 publication / ModelArtifact truth；如果用户在新畅联人工删除已发布 Weight 或整个 Version，本地仍为 `PUBLISHED + SYNCED` 时不会自动感知。
- 本提交不新增线程、不新增 publication owner，也不把远端查询塞进每 30 秒的普通状态判断。继续复用唯一 auto-publish worker，并增加 publication 级远端检查审计：`remote_checked_at / remote_check_error`。
- 成功发布即记录最新远端确认时间；正常远端漂移检查每 6 小时一次，检查失败 15 分钟后再试；每个 30 秒 worker 周期最多检查 20 个 Version，避免大量历史版本形成远端 N+1 洪峰。
- 同一轮内按 productId 缓存 Version 列表；每个待检查 Version 只调用一次官方 `listByVersion` 读取全部 Weight。不会逐 Weight 调接口。
- 对账函数只降级本地 provider mapping，不直接创建/编辑远端实体：Weight ID 缺失、Weight 字段漂移、Version ID 缺失/变更时退回 `PENDING`；真正的 Version/Weight recover/edit/create 继续唯一由现有 `publish → _ensure_external_version / _sync_weight` owner 负责。
- Version 仍存在但 Weight 被删除：只重建缺失 Weight，不重复创建 Version。整个 Version 被删除：清空 stale Version/Weight provider IDs，再由原 publish owner重新恢复或创建 Version + Weight。
- 远端列表查询失败只记录 `remote_check_error` 并 fail-closed，不改 `SYNCED` mapping；不会把网络故障误判为远端删除。
- 新增回归覆盖 Weight-only 删除、Version+Weight 删除、6h 成功窗口 / 15min 失败重试窗口，以及发布后短期不重复远端检查。
- 下一轮建议只做 version retirement reference truth 最后复核与文档收口；不要重做 remote staging/conversion orphan/RKNN board GC 或 Annotation/Training 已 CLOSED 工作。

## 2026-10-05 External Weight 恢复 / durable filePath 对账收口（最新）

- 上游绿基线：`5acd3355edbb0501a6440db6e653387aa692216f` / VERSION `42.24.101`，46 / 46 workflows completed success。
- 本提交正式版本：`42.24.102`。
- 审计发现：当本地尚无 `external_weight_id`、但新畅联已经存在同一 Version 下的 Weight 时，旧逻辑在 `_recover_weight()` 返回 `weightId` 后直接把 provider mapping 标成 `SYNCED`。如果远端历史 Weight 的 `filePath` 为空，本地会错误显示发布完成，但远端没有 durable 下载地址。
- 当前所有通过 `listByVersion` 恢复得到的 `weightId` 都统一走 `_bind_recovered_weight → _edit_existing_weight`：先绑定原 `weightId` 并置 `PENDING`，再复用既有 `weight_edit + timeout 后反查确认` owner，写齐 canonical `computePlatformId / chipCode / fileName / filePath` 后才允许 `SYNCED`。
- 覆盖三条恢复路径：创建前反查已有 Weight、`create_weight` 异常后反查、创建成功但响应漏 `weightId` 后反查。只有新增接口明确返回 `weightId` 的正常成功路径可直接完成映射。
- 恢复旧 Weight 不调用 `weight_create`，不会为了补齐 `filePath` 创建重复 Weight；edit 结果未知且无法由远端合同反查确认时继续 `UNKNOWN + fail-closed`。
- 新增回归：远端已有 original Weight 且 `filePath=""` 时，发布必须复用原 `weightId`、执行一次 edit、补齐长期 URL，Version/Weight create 次数均保持 0。
- 下一轮继续审 external Weight 删除/缺失后的恢复边界，以及 version retirement reference truth；不要重做已 CLOSED 的 remote staging / conversion orphan / RKNN board evidence GC。

## 2026-10-05 RKNN 板端验收引用 / 版本退役闭环（最新）

- 上游绿基线：`1c32c9ed43237ce221a5bbbba8926072ddf8b24c` / VERSION `42.24.100`，46 / 46 workflows completed success。
- `42.24.100` 已补齐 active RKNN board validation 的版本引用：DEPLOYMENT_TEST 会通过 `source_conversion_job_id → conversion job source_trace` 回溯算法版本；板端任务仍为 QUEUED/RUNNING/CANCEL_REQUESTED 时，version rollback/delete 必须 fail-closed，不能先删 conversion artifact。
- 本提交正式版本：`42.24.101`。
- RKNN 板端验证成功时，`hardware_verification.result_output_storage` 现在持久化 exact `storage_source_id + object_key + size_bytes + sha256`。artifact identity 不变，不新增第二 ModelArtifact / publication owner。
- `rknn-board-output` 继续不属于普通 staging GC：算法版本仍存在时它保留为硬件验收 durable evidence；只有该 source version 被正式 rollback/delete 后，现有 `_cleanup_algorithm_version_artifacts` owner 才退休该 exact object。
- 版本退役只接受 `remote-execution/{project}/{board_task}/rknn-board-output/generation-{n}/...`，删除前重新 stat 校验 size/SHA256；禁止 prefix/list delete。对象变化、存储不可达、identity 不一致时 cleanup_failed，并由既有 version operation retry journal 重试。
- 兼容历史 pre-42.24.101 验收记录：若 `result_output_storage` 尚未持久化 size/SHA256，只允许从同一 task + execution_generation 的 `remote-results/{generation}/upload.json` 恢复 exact evidence；无法恢复则 fail-closed。
- 远端对象退休后仍保留 job.json / manifest.json 的 hardware verification 审计元数据，并标记 `available=false / deleted_with_version_at`；不会删除 conversion job 审计记录。
- 下一轮继续从 external Weight reconciliation / version retirement reference truth 尾部审计，不重做 Annotation GT、Training Picker、Dataset Revision 或已经关闭的 remote staging/conversion orphan GC。



## 2026-10-05 Conversion local GC retry/fence race 收口（最新）

- 上游绿基线：`6f4bf44fdbf3b164cf9b859bdc6d039d518e916c` / VERSION `42.24.98`，29 / 29 workflows completed success。
- 本提交正式版本：`42.24.99`。
- `42.24.98` 已补齐 remote conversion 本地 orphan 的即时回滚与 terminal GC；本提交只关闭同一 durable task retry 与后台 GC 的竞态。
- TaskRepository retry 会把同一个 task_id 从 terminal 重新置为 QUEUED，并在下一次 claim 时增加 attempt。因此 storage Worker maintenance 可能持有旧 FAILED page snapshot，而新 generation 已开始运行。
- local conversion cleanup 现在删除前实时重读 TaskRepository：新 generation 为 QUEUED/RUNNING/CANCEL_REQUESTED/AWAITING_CONFIRMATION 时保持 PENDING；新的成功交付终态保持 PROTECTED；只有仍是 FAILED/CANCELLED/BLOCKED_BY_ENVIRONMENT 才继续 orphan 判定。
- 本地文件检查/删除复用 `.remote-conversion-commit.lock`，与 `_commit_conversion_result()` 同一 file-commit fence；canonical ModelArtifact 查询与 unlink 再进入现有 `model_delivery_version_fence`，防止 GC 与 delivery owner 并发接管同一版本资产。
- 两个 fence 都使用非阻塞 GC 语义；锁忙或任何引用真相无法确认时只记 PENDING，后续 heartbeat 重试，不阻塞 Worker scheduler，也不猜测删除。
- 新增回归：旧 FAILED snapshot + 同 task_id generation-2 RUNNING 时，本地 artifact 必须保留且 cleanup ledger 为 PENDING。

## 2026-10-05 Remote conversion local orphan / retry recovery（最新）

- 上游绿基线：`7745c041c59d70182030017d0407a5d792d9bb77` / VERSION `42.24.97`，23 / 23 workflows completed success。
- 本提交正式版本：`42.24.98`。
- remote object-storage conversion output 已由唯一 `RemoteExecutionStagingLifecycle` exact-ref GC 管理；本提交补齐 control-plane 下载到 `projects/<project>/deploy/jobs/<task>/artifacts` 后、job finalization 前中断留下的本地 orphan。
- 正常 Python 异常路径：仅当本次 invocation 新建了 local conversion artifact 且 `job.json` 尚未原子提交时，立即撤销本次新文件并恢复/移除本次 manifest，避免后续 execution generation 被 stale local SHA 冲突阻断。
- 进程崩溃兜底：继续复用 storage Worker heartbeat 的同一 staging lifecycle / 同一 ledger；只对 FAILED / CANCELLED / BLOCKED_BY_ENVIRONMENT 的 MODEL_CONVERSION 构造 exact local staging evidence。
- 删除条件必须同时满足：路径位于当前 task 的 `deploy/jobs/<task>/artifacts`、size/SHA256 匹配 durable generation upload evidence、job 不在成功交付态、且不存在 conversion_job provenance 或 exact `version + target + chip + sha256` canonical ModelArtifact。
- 若 job 已 `done/blocked_by_hardware` 或 canonical ModelArtifact 已接管，本地文件保持 `PROTECTED`；remote task-owned staging object 仍可独立回收。
- 不删除 job.json / 日志，不新增第二 GC owner，不触碰 immutable ModelArtifact storage object、external Weight 或 publication mapping。

## 2026-10-05 Remote training generation-scoped orphan GC（最新）

- 上游绿基线：`c4ea470fd7f51ebf7030a4acf0cbc90a76d48309` / VERSION `42.24.96`，23 / 23 workflows completed success。
- 本提交正式版本：`42.24.97`。
- `42.24.96` 已把 unattached remote-training final model delivery 纳入唯一 `RemoteExecutionStagingLifecycle`；本提交只修正 retry generation 的引用判定，不新增 GC owner。
- 已确认 `training-models.json` 的 version_id 在进入清理前必须通过 deterministic identity：`hash(task_id, execution_generation, snapshot_id)`。
- 旧保护逻辑同时接受“任意 algorithm version 的 task_id 与 durable task_id 相同”，会导致 generation-1 失败产物在 generation-2 成功 attach 后被错误标记为 `PROTECTED`，形成永久 orphan。
- 当前保护 truth 收紧为 exact `version_id`。同 task 的后续 generation 不再保护旧 generation；真正已 attach 的同一 deterministic version 仍保持 `PROTECTED`。
- 新增回归覆盖：generation-1 provisional delivery + generation-2 同 task_id attached version，retention 到期后 generation-1 的 remote object、本地主模型和 canonical provisional ModelArtifact 都必须被精确清理。

## 2026-10-05 Conversion frontend Windows source-boundary guard（最新）

- 上游：`e36ab3ede5f670677690a35a08196ecf34b57f2d` / VERSION `42.24.90`。
- 本提交正式版本：`42.24.91`。
- `42.24.90` 新纳入 Remote Conversion Runtime 的既有 frontend contract 在 Windows checkout 暴露 CRLF 敏感边界：测试用硬编码 LF 序列定位 `openNewConvertCore416` owner 结束位置。
- 生产 conversion UI/runtime 未失败；Python conversion runtime 101 tests 已通过。
- 本提交只把源码切片 end marker 改为稳定 owner token `window.installUsability417?.();`，保留原全部能力/单 owner/UI 断言，不删除、不放宽测试。

## 2026-10-05 Conversion record / ModelArtifact 删除边界收口（最新）

- 上游绿基线：`5f6d482735e2a36de8490b54a3cca81ab8204578` / VERSION `42.24.89`，22 / 22 workflows completed success。
- 本提交正式版本：`42.24.90`。
- 已产生成果的 conversion job 属于算法版本交付审计，不允许通过 `DELETE /api/v39/.../deploy/jobs/{job_id}` 单独裸删；版本成果退役继续唯一由 algorithm version rollback/delete owner 处理。
- failed / stopped / cancelled / blocked_by_environment 等无交付终态只有在没有 canonical ModelArtifact reference 时才允许删除。
- ModelArtifact 增加 `project_id + conversion_job_id` 索引化 provenance 查询，并以 `version + target + chip + sha256` canonical identity 兼容历史 provenance 丢失。
- 修复 ModelArtifact upsert：空 `conversion_job_id` 不再抹掉已有非空 provenance。
- 前端版本转换记录只对无交付失败终态显示“删除”，done / blocked_by_hardware 不再展示假删除操作。
- 不调用 ChangLian `weight_remove`，不新增单 artifact retirement owner；外部 Weight、immutable object、publication mapping 继续由版本级正式 owner 管理。

## 2026-10-05 RKNN 板端 staging GC scope fence（最新）

- 上游：`d37fed8904a588ebbaec63bbca88132f2f708603` / VERSION `42.24.88`。
- 本提交正式版本：`42.24.89`。
- `DEPLOYMENT_TEST` staging GC 明确只接受 `runtime_format=rknn` 且带 `board.conversion_job_id` 的板端验证合同。
- 普通远程 deployment test 的 model 可能是 canonical ModelArtifact object key，不属于 task-owned prefix；本提交保持其在该 GC owner 之外，避免 canonical 引用触发 fail-closed 并阻塞整页 GC sweep。
- RKNN board 仍只清 task-owned model/input；result output 继续保留为 `hardware_verification.result_output_storage` durable truth。

## 2026-10-05 RKNN 板端验证 staging GC 精确收口（最新）

- 上游绿基线：`8c06517df7ed3d7e2c31684f5a4e24d73cbc5009` / VERSION `42.24.87`。
- 本提交正式版本：`42.24.88`。
- 继续复用唯一 `RemoteExecutionStagingLifecycle` 与 storage Worker heartbeat，不新增第二 GC owner。
- `DEPLOYMENT_TEST` 现在只回收 task-owned `rknn-board-model` 与 `rknn-board-input` 临时对象；两者都有 exact object key + size + SHA256，并且板端验证成功后 canonical RKNN 仍由原 conversion artifact owner 持有。
- `rknn-board-output` 明确继续排除 GC：其 exact ref 被持久化到 `hardware_verification.result_output_storage`，仍属于验收报告 durable truth；在建立本地/canonical copy 之前不能删除。
- terminal 任务仍遵循既有 retention；删除前继续 stat 校验 size/SHA256，禁止 prefix delete / list delete。

## 2026-10-05 Remote execution staging GC / material ledger compatibility 修正（最新）

- 上游提交：a2019fae0a66bff3fcd354c40576c9a6c2be72ae / VERSION 42.24.86
- 42.24.86 首轮 CI 的 Remote Material Import contract 暴露一个兼容性回归：MATERIAL_IMPORT 已有 cleanup ledger 的 output role 从 review 被泛化成 confirmed-result。
- 本提交 VERSION：42.24.87。
- 修复原则：不改测试、不改删除范围；MATERIAL_IMPORT 继续保留历史 role=review，MODEL_CONVERSION / TRAINING / MATERIAL_BATCH 使用 confirmed-result。
- 其余 42.24.86 exact-ref GC、单一 storage Worker heartbeat owner、禁止 prefix delete、DEPLOYMENT_TEST fail-closed 范围全部保持不变。

## 2026-10-05 Remote execution staging GC / external reconciliation 收口（最新）

本节基线：

- 上游绿基线：cbc0f37448f305bd76bb79699a920a1404467909
- 基线 VERSION：42.24.85
- 基线 workflows：22 / 22 completed success
- 本提交正式版本：42.24.86

本轮继续沿发布 / 回退 / GC 主线，不修改 Annotation Ground Truth、Training Picker、Dataset Revision、Scheduler、ModelArtifact 或 external publication owner。

external Version / Weight reconciliation 已复核：Version/Weight 创建前先远端恢复；create/edit timeout 后再次反查；无法唯一确认则 UNKNOWN + fail-closed，不盲目 duplicate create。rollback/delete 使用官方 version_remove，不能确认远端已删时阻断本地删除。

staging GC 继续复用唯一 storage Worker heartbeat owner。同一 lifecycle、同一 reporter、同一 durable ledger/state path 现在覆盖 MATERIAL_IMPORT、MODEL_CONVERSION、TRAINING result ZIP、MATERIAL_BATCH/CLEAN result review。

只删除 exact remote-execution/{project_id}/{task_id}/... 引用，且必须具备 storage_source_id + object_key + size + SHA256；删除前再次 stat 校验。禁止 list_objects / prefix delete。

明确不删除 canonical ModelArtifact / training model object、remote-training shared bundle、formal material object、DEPLOYMENT_TEST output。DEPLOYMENT_TEST 仍可能持有 durable result reference，在证明本地/canonical copy owner 前保持 fail-closed。

成功重试时 cleanup ledger 会同时纳入较早失败 generation 的 durable upload refs，避免只清最终 generation。commit handler 只记录 ledger，不立即删除；storage Worker 仅在 AWAITING_CONFIRMATION / terminal 后执行真正删除。


## 2026-10-04 RKNN capability guard / remote transport 合同补齐（最新）

本节基线：

- 上游 HEAD：`069cee4fef28a9d2422a3f8530c57bc20b21d091`
- 上游 VERSION：`42.24.82`
- 本提交正式版本：`42.24.83`

`42.24.81` 已把产品 RKNN target_platform 纠正为 `RK3568 / RK3576`，但 remote transport 的错误文案、portable conversion 单测以及 `Remote Conversion Runtime` workflow source guard 仍残留旧的 RK3578 合同。

本提交只补齐同一 capability truth：

- `SUPPORTED_ROCKCHIP_CHIPS` 继续是唯一产品转换允许集合；
- remote conversion / board validation 错误消息只声明 RK3568 / RK3576；
- RK3578 与 RK3588 都作为产品合同负向样例 fail-closed；
- workflow 不再要求 UI / worker / browser tests 出现 RK3578，并明确防止 RK3578 / RK3588 被重新暴露成产品转换选项。

不修改 conversion UI owner、durable progress owner、ModelArtifact owner 或 external publication owner。


## 2026-10-04 RKNN 板端验收文案合同同步（最新）

本节基线：

- 上游：`c9e6d4046ab8b991e51f167790635900e46c7223`
- 上游 VERSION：`42.24.81`
- 本提交正式版本：`42.24.82`

`42.24.80` 的 Remote RKNN Board Runtime Protocol 最后一条 real-chrome 红灯不是板端逻辑失败，而是浏览器测试仍断言旧文案“RKNN 已转换，尚未完成瑞芯微实机 Runtime 验证”。

当前产品 UI 已明确改为：

- `转换完成 · 待板端验证`
- `RKNN 文件已生成；完成匹配芯片的 RKNNLite 实机推理后才升级为硬件已验证。`

本提交只同步浏览器验收合同，不回退新的 conversion record 信息层级，不放宽板端验证按钮、preflight、真实 task 进度和最终 hardware_verified 验收。


## 2026-10-04 RKNN 官方型号合同纠正 / Conversion capability truth（最新）

本节正式版本：

`42.24.81`

本节只纠正 `42.24.79 ~ 42.24.80` 中 RKNN 型号能力判断；这两版已经完成的“单一版本转换弹窗、型号下拉、durable progress 原位刷新、转换记录 UI、conversion state bridge”继续保留。

### 1. 纠正：RK3578 不是 RKNN-Toolkit2 官方 target_platform

重新核对 Rockchip 官方 RKNN-Toolkit2 支持平台和官方示例后确认：

- RK3566 / RK3568：支持；
- RK3576：支持；
- RK3588：官方支持，但当前产品合同仍不开放；
- `RK3578`：不是官方 RKNN-Toolkit2 target_platform。

因此此前把 RK3578 加入 Toolkit probe、Agent conversion、board runtime 和前端 canonical set 的改动从本节开始全部 supersede。

当前产品 canonical Rockchip 转换目标：

`RK3568 / RK3576`

### 2. capability truth 继续由真实资源探测驱动

版本转换弹窗仍然使用 SELECT，不恢复手工输入。

本地 RKNN 资源检测不再因为 `from rknn.api import RKNN` 成功就硬编码宣称支持一大串芯片，而是直接复用：

`platform_core.rknn_runtime.probe_rknn_toolkit()`

只有真实通过 `RKNN.config(target_platform=...)` 的当前产品目标才进入 `supported_chips`，前端下拉继续只显示该资源真实上报并且属于产品允许集合的型号。

### 3. fail-closed / regression

本提交同步收紧：

- `platform_core.conversion.SUPPORTED_ROCKCHIP_CHIPS`；
- portable Agent conversion；
- RKNN Toolkit capability probe；
- RKNNLite board SoC identity；
- 自动转换提示与 API fallback；
- external publish UI 文案；
- version conversion UI 支持顺序。

新增负向回归：`rk3578` 作为 Rockchip target 必须被 canonical validation / Agent conversion 拒绝；frontend source guard 禁止再次把 RK3578 放回型号下拉。

旧 handoff 中关于 RK3578 的章节保留作为历史审计记录，但从本节开始均视为已被 supersede。

## 2026-10-04 Conversion CI regression 收口（最新）

本节基线：

- 上游提交：`4ff884fd8fb1ff063f9cb2d092f46ac4dbe882c6`
- 上游 VERSION：`42.24.79`
- 本提交正式版本：`42.24.80`

`42.24.79` 首轮 CI 暴露两个与 conversion 变更直接相关的确定性回归：

1. 重写版本转换记录 renderer 时误覆盖了既有 `rememberVersionConversion428` 与 `window.versionConversionJob428` 状态桥接函数，导致 `openVersionConvert428()` 在真实浏览器中捕获 ReferenceError 后只显示 toast，无法打开“版本转换”弹窗。
2. 两条 frontend source guard 仍固化旧的 RK3568/RK3576 双芯片文案，以及错误地把“仅当原 history dialog 不存在时 fallback 打开版本转换弹窗”也视为重复弹窗。

本提交只恢复既有 conversion 状态桥接 owner，并把测试合同更新为当前真实语义：

- canonical Rockchip 集合：`RK3568 / RK3578 / RK3576`；
- 创建转换成功后优先原地刷新已有 history dialog；
- 只有 history root 不存在时允许 fallback modal；
- 不新增第二 conversion owner。

另一个 `material-workflows` 浏览器失败与本轮 conversion 路径无直接代码交集，已单独重跑失败 job 以区分偶发时序与真实回归；不通过放宽/删除测试处理。


## 2026-10-04 Conversion UX / RKNN capability truth 收口（最新）

本节基线：

- 上游绿基线：`257558bcf596f2474ff597230f94566d197d9dd0`
- 基线 VERSION：`42.24.78`
- 基线 workflows：29 / 29 completed success
- 本提交正式版本：`42.24.79`

上游 `42.24.78` 已确认 RKNN 板端验证只提升同一 canonical ModelArtifact metadata，并重新请求既有 external publication owner；本轮不建立第二 artifact identity。

本轮不修改 Annotation Ground Truth、Training Picker、Dataset Revision、Scheduler 或 ModelArtifact owner。

### 1. 转换型号不再要求用户手工猜写

版本转换继续由既有 `openVersionConvert428 → openNewConvert428 → submitConvert428` owner 负责，没有新增第二套 conversion UI/runtime。

Rockchip / Ascend / Sophon 的芯片字段改为选择式。Rockchip 型号只来自当前已检测转换资源的 `supported_chips`；资源没有上报能力时 fail-closed，不允许用户输入裸数字绕过能力检测。

当前 Rockchip canonical 支持顺序统一为：

`RK3568 / RK3578 / RK3576`

并同步到 core conversion validation、Agent conversion runtime、RKNN-Toolkit2 probe、board runtime detection 和前端校验。

### 2. 创建转换后不再重复弹第二个“版本转换”窗口

此前提交成功后会关闭创建弹窗，再重新调用 `modal('版本转换', ...)`，在已有版本转换弹窗上重复创建一层。

现在创建任务成功后：

创建弹窗关闭
→ 刷新原有版本转换弹窗 body
→ 继续由既有 PollRegistry owner 轮询

只有调用链不存在原 history dialog 时才 fallback 打开版本转换窗口。

### 3. 转换记录继续只读 durable conversion truth

后端 `_overlay_durable_deploy_job()` 已把 canonical `MODEL_CONVERSION` 的 `progress_percent / phase / WAITING_RESOURCE / worker / queue` truth 投影到部署 job。

前端不新增进度推算器，只展示该 canonical progress，并增加明确百分比、当前阶段、资源、精度、芯片和产物层级。

`BLOCKED_BY_HARDWARE` 的 RKNN 现在也能从版本转换记录直接进入板端验证，不会因为 durable status 投影而错误隐藏验证入口。

### 4. 回归边界

新增/加强回归覆盖：

- RK3578 Toolkit capability probe；
- RK3578 Agent conversion；
- RK3578 board identity detection；
- Rockchip 型号必须为 SELECT 且来自 resource capabilities；
- 转换提交后只保留一个版本转换 dialog；
- 任务创建后 37% canonical progress / stage 可立即显示；
- conversion source guard 防止恢复手工型号输入和重复 modal。

下一轮继续沿 external Weight reconciliation → artifact GC/reference truth 深审。



## 2026-10-03 Dataset Revision v2 / Source GT 身份 / 发布链复核（最新）

本节生产代码 cutoff：

`9c70c4939f3bd72596cc50139a43deb96f37fd80`

正式版本：

`42.24.74`

该 cutoff 已确认 GitHub Actions **23 / 23 workflow runs 全部 completed success**，failure / queued / in_progress 均为 0。

本交接提交本身只更新 `docs/codex-handoff.md` 并把正式版本最小 patch 递增到 `42.24.75`；不修改训练、调度、标注、发布、转换或存储生产逻辑。

### 1. CLOSED：Dataset Revision identity 纳入 Source Annotation identity

审计发现旧 `dataset_revision_schema_version = 1` 的 canonical identity 已包含：

- material content SHA256；
- training projection annotation_hash；
- annotation_scope；
- training_projection_digest；
- external annotation provenance；

但遗漏了已经在 Snapshot / input freeze 中持久化的：

`source_annotation_hash`

这会导致一种审计歧义：

Source Ground Truth 已变化，但本次训练 projection 恰好保持相同，则 Dataset Revision v1 可能保持不变。

`42.24.74` 已升级为：

`dataset_revision_schema_version = 2`

v2 canonical fields 显式加入：

`source_annotation_hash`

因此新的 Dataset Revision 同时绑定：

Source GT identity
→ Training Projection identity
→ material bytes
→ label schema
→ external annotation provenance

### 2. CLOSED：历史 Dataset Revision v1 保持兼容

没有直接修改 v1 identity 规则。

当前行为：

- 已存在且声明/推断为 v1 的 Dataset Revision：继续按 v1 字段重算和验证；
- 新 Snapshot：使用 v2；
- 没有 dataset_revision_id 的 legacy snapshot：确定性补齐当前 revision；
- `dataset_revision_document()` 按 snapshot 自己的 revision schema 生成文档；
- 历史 v1 不会因为升级到 v2 被误判 tampered。

新增回归明确验证：

- 只修改 `source_annotation_hash`、保持 `annotation_hash` 和 `training_projection_digest` 不变时，v2 Dataset Revision 必须变化；
- 历史 v1 revision ID 仍能通过 `ensure_dataset_revision()` 和 revision document 校验。

### 3. 训练结果 provenance 复核通过

训练完成链当前继续成立：

`snapshot_id`
→ `dataset_revision_id`
→ portable dataset manifest
→ verified model artifact
→ `model_sha256 + size_bytes + verified=True`
→ training lineage / evaluation truth
→ algorithm version

完成阶段会再次校验 portable bundle 的：

- snapshot_id；
- dataset_revision_id；

并阻止已有 task version 绑定到不同 snapshot / dataset revision。

因此最终算法版本不是只保存模型文件路径，而保留 Dataset Revision 与模型内容 SHA256 的可追溯关系。

### 4. 新畅联发布 / 转换 / OSS 复核结论

本轮继续审计以下链路：

训练成功原始模型
→ immutable artifact object key
→ OSS / configured model storage upload
→ size / SHA256 校验
→ stable public_url
→ URL Range GET probe
→ 创建/恢复新畅联 Version
→ 创建/同步 original Weight
→ ONNX / RKNN 转换权重追加到同一 Version

当前没有发现新的 P0/P1 owner 或准确性缺口。

已确认：

1. 原始模型必须先上传并得到可访问长期 URL，才创建远端 Version；
2. Version + original Weight 完成后才标 PUBLISHED；
3. 转换产物只追加 Weight，不重复创建 Version；
4. public_url 来自 StorageSource 的长期 public_base_url + immutable object_key，不使用临时 signed URL；
5. URL probe 使用 GET + Range，接受 200 / 206；
6. artifact object key 包含 project / algorithm / version / target / chip / SHA256，禁止内容不一致的同名覆盖；
7. original 通用模型允许空 chipCode，Rockchip/RKNN 继续要求真实 chipCode；
8. `blocked_by_hardware / converted_unverified` RKNN 当前合同是“转换产物已生成、板端验证状态另行保留”，仓库有显式回归允许其归档/追加 Weight；本轮不改变该既有合同。

### 5. 当前完整绿基线

生产代码：

- HEAD：`9c70c4939f3bd72596cc50139a43deb96f37fd80`
- VERSION：`42.24.74`
- workflows：23 / 23 success
- failure / queued / in_progress：0

上一轮 Training Picker GT 收口继续保持：

- list label filter → AnnotationRepository GT；
- filtered IDs → AnnotationRepository GT；
- bulk label selection → AnnotationRepository GT；
- test eligibility → annotated / confirmed_empty formal GT；
- MaterialRepository 不重新成为 Ground Truth owner。

### 6. 下一轮建议继续审计

从当前绿基线继续时，不重做已 CLOSED 项。

建议继续沿：

`conversion artifact identity`
→ `board validation result`
→ `external weight reconciliation`
→ `rollback/delete external version`
→ `local version rollback`
→ `artifact GC / orphan cleanup`

重点检查：

- RKNN 板端验证后是否只提升既有 artifact/weight 状态，不生成第二 artifact identity；
- 远端删除/回退是否与本地算法版本、训练成果、转换成果一致；
- GC 是否不会删除仍被算法版本 / publication / conversion 引用的不可变产物；
- 所有失败恢复继续 fail-closed / idempotent；
- 每个正式提交继续从远端真实 VERSION 最小 patch +1。


## 2026-10-03 Training Material Picker / Annotation GT 筛选最终收口（最新）

本节生产代码 cutoff：

`dcf63cf2e56f49834bc08b5377d5bc5b6826b9f5`

正式版本：

`42.24.72`

该 cutoff 已确认 GitHub Actions **22 / 22 workflow runs 全部 completed success**，对应 **57 / 57 check-runs success**，failure / queued / in_progress 均为 0。

本交接提交本身只更新 `docs/codex-handoff.md` 并把正式版本最小 patch 递增到 `42.24.73`；不修改训练、标注、导入、调度、发布或转换生产逻辑。

### 1. CLOSED：Training Picker summary / test bulk-selection 已改读 AnnotationRepository

`42.24.69` 已关闭上一节尚未完成的 Picker 辅助统计 owner：

- `selection-summary` 的 eligible / pending / box / label counts 直接来自 `AnnotationRepository.training_ground_truth_summary()`；
- test role 的 bulk-selection 不再使用 MaterialRepository 的 `annotated` 投影判断 Ground Truth；
- full-pool totals 同时按 Material revision + Annotation revision 缓存；
- Annotation summary 使用 normalized `annotation_label_references`，不逐图 hydration boxes JSON；
- 大选择集合用 SQLite TEMP table，保持 10k / 20k / 50k 线性级处理边界；
- permanent guard 明确禁止恢复 `m.annotated <> 0` 或 `filters["annotated"] = True` 作为训练 GT。

### 2. CLOSED：Picker 标签筛选也已切到正式 Annotation GT

`42.24.71 ~ 42.24.72` 继续关闭了此前仍残留的最后一个 Picker 真相缺口：

- 卡片列表 `GET /training-materials` 带 label filter 时，不再读取 MaterialRepository 的 `material_labels` 作为标签真相；
- `GET /training-materials/ids` 带 label filter 时，同样改读正式 Annotation GT；
- `POST /training-materials/bulk-selection` 的 filtered label selection 同样改读正式 Annotation GT；
- test role 无 label filter 时，继续使用正式 annotated / confirmed_empty GT eligibility；
- MaterialRepository 仍只负责素材 identity / processing status / query / cursor paging，不成为 Annotation Ground Truth owner。

当前 GT-aware Picker 查询采用：

`materials.sqlite3`
→ SQLite `ATTACH annotations.sqlite3`
→ indexed `annotation_label_references`
→ 同一 read transaction 内计算 total + cursor page

因此没有新增：

- Python 全量逐图 JSON 扫描；
- N+1 AnnotationRepository.get()；
- 第二套 picker paging owner；
- 第二套 Annotation GT owner。

### 3. CLOSED：陈旧 Material annotation projection 不再影响训练素材筛选

回归测试已显式构造“Material projection 与正式 AnnotationRepository 真相相反”的场景：

- Material 仍显示 `smoke`，但 Annotation GT 已变成 unannotated：Picker 必须排除；
- Material 未显示 `smoke`，但 Annotation GT 已正式 annotated smoke：Picker 必须纳入。

当前以下三个入口全部按正式 GT 得到一致集合：

1. paged material cards；
2. filtered IDs；
3. bulk selection。

`42.24.71` 的 backend contracts、frontend contracts 与 Real Chrome 均已验证生产逻辑通过；该 HEAD 唯一失败是初版 source guard 误把卡片返回字段 `"labels": labels` 当成 Material label filter。 `42.24.72` 已把 guard 收窄到实际 filtering owner，最终 22 / 22 workflows 全绿。

### 4. 当前训练准确性主链继续保持成立

本轮没有改动训练资源 T0/T1/T2、Scheduler、Trainer 或 split owner。

当前继续成立：

- AnnotationRepository 是唯一 Ground Truth owner；
- training material picker / selection summary / label filters 使用正式 GT；
- 训练创建后仍会再次按 image_id 回读 AnnotationRepository；
- Source GT 与 Training Projection 继续分离；
- `source_annotation_hash` 继续进入 input freeze；
- new-label train-positive reserve 继续在 split 阶段保护新增标签正样本；
- grouped / duplicate component 不拆分；
- 20k split 使用 bitset + predecessor arrays，不恢复 O(N²) tuple 状态；
- Trainer 不重新规划 Batch / Workers / Cache / Precision。

### 5. 本轮完整版本推进

- `42.24.52`：durable ZIP bounded annotation scope；
- `42.24.53`：unscoped structured negative fail-safe；
- `42.24.54`：durable import / label governance fence；
- `42.24.55 ~ 42.24.56`：rollback regression contract 修正；
- `42.24.57`：canonical label governance truth；
- `42.24.58`：formal annotation writes / delete restore governance fence；
- `42.24.59 ~ 42.24.62`：legacy metadata / confirmed-empty / cleaning fixture 合同对齐；
- `42.24.63`：storage import GT commit governance fence；
- `42.24.64`：online feedback 正式 GT 原子提升；
- `42.24.65`：AI annotation active-label truth；
- `42.24.66`：标签治理 usage / preview 改读 AnnotationRepository；
- `42.24.67`：whole-label unify selection freeze 改读 AnnotationRepository；
- `42.24.68`：上一轮交接 / source guard；
- `42.24.69`：Training Picker summary / test bulk 改读正式 GT；
- `42.24.70`：GT summary SQLite snapshot 稳定化；
- `42.24.71`：Picker label filters 改读 Annotation GT；
- `42.24.72`：Picker GT source guard 精确化，全量 CI 绿；
- `42.24.73`：本交接文档提交。

### 6. 后续继续审计方向

当前没有已知需要立即修复的 Picker Ground Truth P0/P1 缺口。

下一轮如继续主流程审计，建议按真实调用链继续检查：

`dataset snapshot / input freeze`
→ `Trainer result`
→ `新畅联 publish`
→ `ONNX / RKNN conversion`
→ `OSS archive / public_url`

重点仍保持：

- 前后端合同一致；
- 不新增第二 owner；
- 不把 Material projection 反升格为 GT；
- 1k / 10k / 20k 性能不退化；
- queued / in_progress 永远不当 success；
- 每个正式提交继续从远端真实 VERSION 最小 patch +1。


## 2026-10-03 Annotation GT 治理 / 标签统一候选冻结收口（最新）

本节生产代码 cutoff：

`b6375376854cb66aae6339f4b42057443198ff4b`

正式版本：

`42.24.67`

该 cutoff 已确认 GitHub Actions **28 / 28 workflow runs 全部 completed success**，对应 **74 / 74 check-runs success**，failure / queued / in_progress 均为 0。

本交接提交本身只增加永久 source guard、更新交接文档并把正式版本最小 patch 递增到 `42.24.68`；不重新设计训练、标注、导入或标签治理架构。

### 1. CLOSED：durable ZIP / structured import annotation_scope 真相

`42.24.52 ~ 42.24.53` 已关闭本地 durable ZIP 主链的 scope 缺口：

- YOLO / COCO / VOC 正式入库时，`annotation_scope` 只来自用户已经确认的 `label_mapping` target；
- 有框图片与 `confirmed_empty` 使用相同 bounded imported scope；
- 普通图片 ZIP 没有 sidecar 时保持 `unannotated`，不能伪造 `confirmed_empty`；
- 空 YOLO txt / VOC XML / COCO annotations 若没有任何已确认 platform schema，不得自动扩大成项目全部 active labels；
- active v19 importer 不再在缺少确认 mapping 时隐式 `ensure_label()` / 自动创建 `object`；
- 若结构化文件实际存在正标注却没有确认 scope，则 fail-closed。

### 2. CLOSED：label governance TOCTOU 与 GT 写入 fence

`42.24.54 ~ 42.24.65` 已把标签状态变化与正式 GT 写入纳入同一治理边界：

- 项目级 `label_governance_fence` 为跨进程 FileLock，并支持同一执行上下文可重入；
- 标签新增、改编码、软删除、别名记忆、标签统一退役共享同一 governance fence；
- AnnotationRepository 的正式 upsert / batch upsert / remap / dataset-delete restore 在写 GT 前重新校验当前 active canonical label；
- `active=false` 与 `status != active` 使用统一 active-label 语义；
- dataset-delete 尚未完成时的 annotation backup 继续计入标签引用真相，不能趁 live row 暂时删除时错误退役标签；
- storage import 在最终 GT commit 前重新验证 frozen mapping target；
- online feedback 将素材创建 + 正式 GT 提升做成可回滚事务；
- AI annotation label catalog 已统一复用 canonical active-label helper。

AnnotationRepository 仍是唯一 Ground Truth owner；这些 fence 没有引入第二个 annotation owner、第二个 label owner 或第二套 remap runtime。

### 3. CLOSED：标签管理 UI / API 引用统计改为 AnnotationRepository 真相

`42.24.66` 已关闭“后台按 GT 拒绝、页面却按 Material projection 显示 0 引用”的前后端不一致：

- `GET /api/v54/projects/{project_id}/label-schema` 的 usage / box / scope / affected 统计直接来自 `AnnotationRepository.label_reference_usage()`；
- `POST .../labels/unify/preview` 直接来自 `AnnotationRepository.label_reference_preview()`；
- 不再用 MaterialRepository 的 `material_labels / material_annotation_scopes` 作为标签治理引用真相；
- 聚合是 SQLite 索引级一次查询，不做逐图 JSON hydration。

### 4. CLOSED：whole-label unify 候选冻结改为 AnnotationRepository live reference snapshot

`42.24.67` 已关闭此前“Material projection 陈旧导致统一任务漏选正式 GT”的问题。

当前 whole-label unify 创建链：

`v54 source/target active 校验`
→ `label_governance_fence`
→ `AnnotationRepository.live_reference_snapshot(source_labels)`
→ 冻结 `annotation_revision + image_ids`
→ 释放 governance fence
→ 分批验证 Material identity
→ 写入现有 `BatchSelection`
→ durable `REMAP_ANNOTATION_LABELS`

当前 selection audit 明确保存：

- `reference_owner = annotation_repository`
- `annotation_revision`
- `source_labels`
- `target_label`

如果正式 GT 引用存在但对应 Material row 已丢失，创建任务直接以 `MATERIAL_REMAP_ORPHAN_ANNOTATION` fail-closed，要求先做标签完整性审计，不能静默漏掉该 GT。

并发情况下，freeze 后若又新增旧来源标签 GT，最终 retirement gate 仍会再次检查 AnnotationRepository 与 Material projection 都清零，因此不会错误 retire source label。

### 5. 当前已审计确认仍成立的训练准确性合同

训练主链继续保持上一节的 CLOSED 合同：

- training label contract 的 selected material label truth 直接读取 AnnotationRepository；
- 训练素材 hydration 会按 image_id 分批回读 AnnotationRepository，把 `annotation_state / annotation_scope / annotation_hash / boxes` 覆盖到 task-local row；
- Source GT 与 Training Projection 分离；
- `source_annotation_hash` 继续进入 input freeze；
- split 仍按正式 `annotated / confirmed_empty` 语义判断 Ground Truth；
- 新增标签 train-positive reserve 与 20k split 近线性内存实现没有被本轮改动回退；
- Trainer / Scheduler / resource planner 的 T0/T1/T2 owner 没有变化。

### 6. 当前仍需继续审计：Training Material Picker 的辅助统计 owner

这里**尚未标记 CLOSED，也不要草率改成 Python 全量扫描**。

已确认：

- picker 当前页卡片会批量读取 AnnotationRepository，所以单张卡片上的 `annotation_state / boxes / training_state` 是正式 GT；
- 但 `selection-summary`、`bulk-selection(role=test)`、部分标签筛选总数仍依赖 MaterialRepository 的 `annotated / material_labels` 投影；
- 最终训练创建链会再次回读 AnnotationRepository，因此目前更偏向“选择器统计/体验可能与最终真相短暂不一致”，而不是最终训练 GT 被污染；
- 这一块涉及 cursor / total / 10k~20k 性能与 workflow permanent guards，不能用逐页 Python 扫描或逐图 `get()` 修补。

下一会话继续时，优先设计 SQLite 索引级 GT summary / filter 合同，再决定是否把 picker 的 summary / test bulk-selection 切到 AnnotationRepository；必须保持 server paging、50k selection 上限和无 N+1。

### 7. 本轮版本推进

- `42.24.52`：durable import bounded annotation scope
- `42.24.53`：unscoped structured negative fail-safe
- `42.24.54`：durable import / label governance fence
- `42.24.55 ~ 42.24.56`：rollback regression contract 修正
- `42.24.57`：canonical label governance truth
- `42.24.58`：formal annotation writes + delete restore governance fence
- `42.24.59 ~ 42.24.62`：旧测试 / cleaning / confirmed-empty fixtures 对齐新 GT 合同
- `42.24.63`：storage import GT commit governance fence
- `42.24.64`：online feedback 正式 GT 原子提升
- `42.24.65`：AI annotation active-label truth
- `42.24.66`：v54 标签治理统计 / preview 改读 AnnotationRepository
- `42.24.67`：whole-label unify selection freeze 改读 AnnotationRepository
- `42.24.68`：本交接 / permanent source guard

后续每个正式提交继续从远端真实 `VERSION.txt` 最小 patch +1；不要重新固定版本，也不要把 UI build metadata 当正式平台版本。



## 2026-09-30 标注 Ground Truth / 训练投影 / Split 准确性收口（最新）

本节生产代码 cutoff：

`86e629f0293cee2a42f56d9978158880d79e653a`

该 cutoff 正式版本为 `42.24.50`。当前 HEAD 对应 GitHub Actions 已确认 **25 / 25 runs 全部 completed success**，failure / queued / in_progress 均为 0。

本交接文档提交本身不改生产逻辑，只更新文档与正式版本；`VERSION.txt` 按用户要求继续以最小 patch 递增到 `42.24.51`。

### 1. 不再重做：训练资源 T0 / T1 / T2 与训练前端 owner 已 CLOSED

上一节已经收口并保持成立：

- TRAINING / TRAINING_PREPARE / Scheduler / canonical resource planner owner 唯一；
- Remote 与 Local AUTO 都在 concrete GPU assignment 后冻结真实 resolved contract；
- Trainer 不再二次规划 Batch / Workers / Cache / Precision；
- live `runtime_resources` 已通过 fenced heartbeat 回到控制端；
- 前端训练任务页、HTTP refresh、polling、recovery、创建弹窗均已有 canonical owner；
- 多代历史 training renderer / refresh / log / classic form helper 已物理退役。

本轮 `42.24.39 ~ 42.24.50` 的新增工作不是重新设计上述链路，而是继续收口 **Annotation Ground Truth、训练投影和 split 准确性**。

### 2. CLOSED：AI 人工审核现在保存明确 annotation_scope

AI Candidate -> 人工审核 -> Commit 到正式 AnnotationRepository 时，正式 scope 不再靠“当前项目全部标签”隐式推断。

当前合同：

- review scope 优先来自 task request，缺失时读取 candidate manifest 的 labels；
- scope 会先经过本次 label mapping 映射到当前 canonical active label；
- mapping 后目标已失效则 fail-closed；
- 正式写入时持久化 `annotation_scope`；
- 非 overwrite 时：保留旧 GT scope，并与本次 review scope 做并集；
- overwrite 时：只替换**本次 review scope 内**的历史框，不得误删其他类别；
- 即使本次 AI 结果为空，只要用户确认了该 scope，也必须持久化“该 scope 已审核为空”的正式真相；
- overwrite 把某个 review scope 的旧框删空时，也必须实际写回 AnnotationRepository，不能因为最终没有 incoming box 就漏掉删除。

因此现在“AI 没检测到 fire”只代表已审核的 fire scope 为负，不再错误扩展成“所有平台标签都为负”。

### 3. CLOSED：结构化导入只对用户确认映射过的标签负责

YOLO / COCO / VOC 等结构化导入完成标签映射后：

- `annotation_scope` = 用户明确确认的 platform target labels；
- 不再把“项目当前所有 active labels”写成该导入图片的审核范围；
- 正样本与 `confirmed_empty` 都保存相同的 bounded imported scope；
- mapping target 在 commit 时若已不是 active label，任务 fail-closed；
- 结构化标注若没有任何已确认 platform scope，不允许伪造正式 annotated / confirmed_empty 真相。

例如项目有 `smoke / fire / helmet`，某次数据集只映射了 `smoke / fire`，则导入负样本 scope 只能是 `[smoke, fire]`，不能把 `helmet` 自动当成负样本。

### 4. CLOSED：人工标注显式冻结人工审核范围

手工标注保存已把 `annotation_scope` 作为 AnnotationRepository 正式字段传入：

- 正常有框保存：scope 与当前人工审核标签集合一致；
- “确认无目标”：同样保存明确 scope；
- API reload / Material projection 与正式 AnnotationRepository 保持一致。

这避免后续训练、清洗、统一标签时把“框为空”误读成“对任意未来标签都确认无目标”。

### 5. CLOSED：Source GT 与 Training Projection 已彻底分离

训练允许“图片继续参与，但某些标签本次训练不让模型知晓”。因此 task-local training projection 可能把 source GT 中被排除标签的框隐藏，甚至把本次训练视角投影成 synthetic negative。

现在正式区分：

- `annotation_state / boxes / annotation_hash`：当前训练投影视角；
- `source_annotation_state`：投影前真实 GT 状态；
- `source_annotation_hash`：投影前真实 AnnotationRepository identity；
- `source_labels`：投影前真实标签集合；
- `training_projection_policy / training_projection_digest`：本次训练投影证据。

关键规则：

- 第一次 projection 先冻结 source identity；
- 对已经投影过的 task-local row 再次 projection，不得把 synthetic negative 反过来当成 source GT；
- input freeze 必须继续携带 `source_annotation_hash`；
- online feedback / supplement provenance 校验优先比对 source annotation identity，而不是误拿训练投影 hash；
- training projection 永远不得反写 Material / AnnotationRepository Ground Truth。

因此“本次训练不选择 person”只影响本次训练输入，不会把素材库真实 person 标注删除或改成负样本。

### 6. CLOSED：本次新增训练标签必须在 train split 中有正样本

标签合同现在显式记录：

`requested_new_label_codes`

语义：

- 首次训练时，用户本次选中的标签都属于 new labels；
- 迭代训练时，只有本次相对 inherited schema 新增的标签属于 new labels；
- inherited-only label 不强制每次都必须有 train positive，但会保留质量 warning。

最初已增加 fail-closed gate：若 new label 最终只落在 validation/test，没有 train positive，则训练拒绝启动。

当前 HEAD 又进一步优化为**在 split 生成阶段主动保护 new-label positive component**：

- 在候选训练池中先为每个 required new label 找到正样本 component；
- 这些 component 被保留在 train，不参加 validation/test 抽取；
- 多标签同一 component 时优先用能覆盖更多尚未满足标签的 component；
- 仍然遵守 group / duplicate component 不可拆分约束，避免数据泄漏；
- 若 new label 的正样本根本不存在，或只存在于独立 test set，则明确 fail-closed；
- split manifest 记录 `required_train_labels` 与 `reserved_train_component_count`，便于审计。

结果：不会再出现“用户刚新增 smoke 标签，但唯一 smoke 正样本随机被划到 validation/test，导致模型训练阶段完全看不到 smoke”的情况。

### 7. CLOSED：20k 规模随机 split 内存已收口

旧 grouped split 为每个 reachable total 保存完整 selected-index tuple。大量 singleton component 时会形成接近二次增长的 Python tuple 状态，在 1 万～2 万素材规模下会放大训练前内存与延迟。

当前实现改为：

- Python integer bitset 保存 reachable totals；
- predecessor arrays 保存首次到达路径；
- 最终只对选中的 total 回溯 component；
- 仍保持 exact grouped subset semantics、目标比例选择规则和不可拆分 component 约束。

因此 split 计算的 Python-side 状态已改为受控的近线性内存，不再为每个 reachable total 复制整条索引 tuple。

### 8. CLOSED：清洗标注审计统一使用 canonical active-label 语义

`annotation_quality` 不再自己维护“disabled/inactive”简化判断，而是复用 canonical `active_label_options`。

现在以下标签都会被视为非 active：

- `merged`；
- `deleted`；
- `active=false` 的兼容历史数据；
- 其他 canonical helper 判定为非 active 的状态。

这与标签治理、训练 preflight、统一标签语义保持一致，避免清洗审计把已合并/删除标签继续当成有效类别。

### 9. 版本推进记录

本轮从上一生产 cutoff 后连续推进：

- `42.24.39`：AI review annotation scope；
- `42.24.40`：structured import annotation scope；
- `42.24.41`：manual annotation review scope；
- `42.24.42`：20k training split memory；
- `42.24.43`：source GT / training projection truth 分离；
- `42.24.44`：input freeze 携带 source annotation identity；
- `42.24.45`：new label train-positive gate；
- `42.24.46`：重复 training projection 保持 source GT；
- `42.24.47`：AI overwrite 按 review scope 替换；
- `42.24.48`：cleaning audit active-label truth；
- `42.24.49`：AI overwrite 删除到空也正式持久化；
- `42.24.50`：split 主动保留 new-label train positives；
- 本交接提交：`42.24.51`。

不要恢复任何“版本固定不动”的旧测试合同。

### 10. 当前 CI 真实边界

生产代码 cutoff：

`86e629f0293cee2a42f56d9978158880d79e653a`

当前该 HEAD 共触发 25 个 workflow runs，全部 completed success：

- Frontend Runtime Stabilization；
- Training Input Integrity（push + PR）；
- Training Create First Open；
- Remote Training Runtime（push + PR）；
- Node Agent Executor；
- Task Runtime Truth；
- GPU Runtime Truth；
- Label Normalization Contract（push + PR）；
- AI Annotation Recovery；
- Remote Material Import；
- Remote Cleaning Runtime；
- Remote Conversion Runtime；
- Remote RKNN Board Runtime Protocol；
- Central Node Assignment；
- Resource Discovery SQLite Stability；
- Online Feedback Runtime；
- Storage Cache Governance；
- External Algorithm Publish（push + PR）；
- External Algorithm Platform；
- ChangLian Login Auth；
- Portable Deployment；
- Video Frame Recovery。

当前 failure / queued / in_progress 均为 0。

### 11. 下一会话从这里继续

新会话第一步必须重新读取：

1. `origin/feature/external-algorithm-publishing` 当前真实 HEAD；
2. `VERSION.txt`；
3. 最近至少 20 commits；
4. 当前 HEAD GitHub Actions / check-runs；
5. 所有 completed failure 的真实 job log；
6. `docs/codex-handoff.md` 最顶部本节；
7. 本轮涉及的 AnnotationRepository / annotation_scope / training projection / split 代码与测试。

不要重新做已 CLOSED 的 T0 / T1 / T2。

后续优先继续检查主流程正确性与性能：

- 批量素材导入 -> 正式 annotation_scope 是否始终准确；
- 人工标注 / AI 标注 / AI 审核是否始终只写 AnnotationRepository 正式 GT；
- 标签统一 / merged label / cleaning audit 是否和 active-label canonical helper 一致；
- 训练 label contract -> projection -> split -> input freeze -> snapshot 是否前后一致；
- 首次训练与迭代训练的新标签正样本、继承标签、负样本语义是否正确；
- 1k / 10k / 20k 数据规模下 split、annotation read、freeze 的内存与延迟；
- 新畅联发布链、转换结果追加权重、OSS 归档继续保持既有 owner。

约束继续保持：

- 不 merge main；
- 不 tag；
- 不 release；
- 不 force push；
- 不新增第二套 planner / scheduler / TaskRepository / PollRegistry / TrainingTaskRuntime / Annotation Ground Truth owner；
- 不删除或放宽测试；
- queued / in_progress 不得写成 success；
- 每个正式提交继续最小 patch 递增版本号。



## 2026-09-30 训练资源真相 / Local AUTO / 前端 Owner / 版本治理最终收口（最新）

本节生产代码 cutoff：

`f9ed2e0857ab52938ba057e1a185d96a4fb30edd`

该 cutoff 的正式版本为 `42.24.37`，GitHub Actions 已确认 **21 / 21 workflows 全部 success**，failure / queued / in_progress 均为 0。

本交接文档提交后，`VERSION.txt` 继续按用户要求以最小 patch 递增到 `42.24.38`。后续每个正式提交继续递增 patch；不要再恢复“VERSION.txt 永远固定 42.24.0”的旧约束。

### 1. T0 CLOSED：训练资源只有一个 planner，Trainer 不得二次规划

正式 owner：

- TRAINING parent：用户可见训练生命周期真相；
- TRAINING_PREPARE：输入 / 标签 / snapshot / resource admission；
- Scheduler：节点 / GPU assignment；
- canonical planner：`platform_core.training_metrics.resolve_resources`；
- remote Agent：在真实节点 / 真实 GPU assignment 后调用同一个 canonical planner；
- local TrainingHandler：仅在需要 deferred AUTO 时，于 concrete assignment + reservation 后调用同一个 canonical planner；
- `train_worker.py`：只消费 frozen resolved contract，禁止再次决定 Batch / Workers / Cache / Precision。

远程链：

`Scheduler assignment -> Agent 真实 GPU identity -> canonical resolve_resources -> resolved-resources.json -> fenced heartbeat 投影控制端 -> Trainer spawn`

本地 AUTO 链：

`TRAINING_PREPARE resource admission -> Scheduler concrete GPU assignment/reservation -> TrainingHandler assignment fence -> canonical resolve_resources -> fenced resolved-resources.json -> Trainer spawn`

MANUAL 始终是硬约束；AUTO 请求值只是 preference，可安全向下决议。训练启动后不存在隐藏 OOM Batch retry / 第二 planner / Trainer runtime auto-replan。

### 2. T1 CLOSED：运行中实际 Runtime 资源实时回到控制端

Agent 在 Trainer 已启动并得到真实 runtime resource 后，通过现有 fenced execution heartbeat 投影：

- Batch；
- Workers；
- Cache；
- Precision；
- Device；
- node_id；
- execution_generation。

控制端要求 runtime truth 与 frozen resolved contract 完全一致；不一致返回 `REMOTE_RUNTIME_RESOURCES_MISMATCH`，不得静默继续。

控制端持久化：

- `resolved-resources.json`；
- `runtime-resources.json`。

训练详情 API 以 task-owned artifact 覆盖陈旧 worker snapshot；前端明确区分：

`requested_resources -> resolved_resources -> runtime_resources`

AUTO 允许 requested Batch 128 -> resolved Batch 32 -> runtime Batch 32；绝不能出现 resolved 32、Trainer 私自变成 16。

### 3. T2 CLOSED：Local AUTO 已改为具体 GPU assignment 后单次 freeze

旧债“本地 AUTO 在 scheduler 选定具体 GPU 前按保守 GPU 规划”已经关闭。

当前行为：

- Local TRAINING_PREPARE 对 scheduler-owned AUTO 不再提前生成最终 `resolved-resources.json`；
- prepare 只冻结 admission 证据与候选 GPU 范围；
- TrainingHandler 拿到具体 assignment 后，先验证：
  - assignment task / worker / lease；
  - GPU reservation task / lease；
  - assigned GPU UUID；
  - 当前真实 CUDA device UUID；
- 验证通过后才调用同一个 `training_metrics.resolve_resources`；
- resolved artifact 通过 fenced artifact store 发布，stale execution 不能覆盖新 generation；
- Scheduler 在 handler 执行期间有独立 lease-renewal heartbeat；GPU reservation 由 task heartbeat trigger 同步续期，因此 resolver 较慢时不会因为默认 lease 到期丢 reservation；
- GPU AUTO assignment 已按 idle / low-pressure / capacity 选择，不再简单被最小显存 GPU 永久限制吞吐。

这项优化没有新增第二 planner、第二 GPU reservation owner 或 Trainer runtime replan。

### 4. T2 CLOSED：训练前端只剩 canonical owner

当前唯一训练页面与运行时 owner：

- 页面导航：`main.mjs NavigationStability`；
- 页面 renderer：`TrainingTaskVisibilityRuntime.render()`；
- HTTP refresh / task mutation：`TrainingTaskRuntime`；
- polling / elapsed clock：`PollRegistry`；
- 训练详情 / 日志 / recovery：`TrainingRecoveryRuntime`；
- 创建弹窗：`openTrainingCreateCanonical429 -> openTrainingCreateDialog429 -> TrainingDraftRuntime`。

已物理退役并加 source guard 的历史实现包括：

- v423 / v424 / v425 多代 training task-list renderer；
- 旧 training create modal / submit alias；
- 多代 training log modal；
- `renderTrainingCompatibility`；
- `trainJobRowsHtml / updateTrainingJobTable / refreshJobsOnly`；
- PollRegistry 对 `refreshJobsOnly` 的 fallback；
- 早期 `stopJob / deleteJob / showLog / pollActiveLog`；
- `fillTrainLegacy / applyAlgLegacy / showLogLegacy`；
- 最后的 `curTarget / fillTrain / applyAlg` 经典训练表单 helper。

现行训练算法选择直接写入 `TrainingDraftRuntime.update({algorithmId})`，不再依赖旧 `#alg / #model / #epochs / #paddle_eval` DOM。

### 5. 前端首屏旧导航 repaint 已关闭

历史 `navs` 假导航库存已经没有消费者，但曾在启动时：

- 追加“检测台”；
- 追加“视频切帧”；
- 通过 `setTimeout(...renderNav(), 0)` 强制再绘制一次导航。

这套状态与 0ms repaint 已物理删除。最终菜单仍由 canonical navigation owner 渲染。

Real Chrome 回归已验证删除后首开、导航、训练任务页等行为正常。

### 6. 版本治理已可持续

当前规则：

- `VERSION.txt / backend APP_VERSION` = 正式平台版本；
- `static/main.mjs::UI_BUILD_VERSION = 42.25.0-dev` = UI build metadata，不是正式版本；
- cache-bust query 也不是正式版本号；
- workflow / 测试不再写死 `VERSION.txt == 42.24.0`；
- `platform_core.build_identity` 校验正式版本必须为三段 `MAJOR.MINOR.PATCH`，并禁止退回旧 floor；
- 顶部 version badge 与 sidebar footer 从 backend bootstrap `platform_version` 获取，不再静态写死。

本轮正式版本已经从 `42.24.0` 连续推进到 `42.24.37`；本交接提交继续到 `42.24.38`。

### 7. 当前 CI 真实边界

生产代码 cutoff `f9ed2e0857ab52938ba057e1a185d96a4fb30edd`：

- workflows：21；
- success：21；
- failure：0；
- queued：0；
- in_progress：0。

重点已确认 success：

- Frontend Runtime Stabilization：
  - Frontend unit tests success；
  - Real Chrome runtime regressions success；
- Remote Training Runtime success；
- Node Agent Executor success；
- Task Runtime Truth success；
- GPU Runtime Truth success；
- Central Node Assignment success；
- Training Input Integrity success；
- Label Normalization Contract success；
- Remote Conversion Runtime success；
- External Algorithm Publish success；
- External Algorithm Platform success；
- Remote Material Import success。

前几轮红灯均已定位为过期测试合同，而不是生产回归；最终 cutoff 已重新跑到全绿。

### 8. 仍需注意的边界

训练主链 T0 / T1 / T2 当前没有已知 correctness blocker。

仍然存在的工程现实：

- `static/app.js` 历史体积仍大，其他非训练页面还有 legacy helper；不要为了“清文件”做大规模重写；
- 继续遵守 owner-by-owner、先证明 zero-reference 再删除的方式；
- 不要重新引入第二 PollRegistry、第二 TrainingTaskRuntime、第二 planner、第二 scheduler 或第二 task owner；
- 不要把 UI build version 当正式版本；
- queued / in_progress 永远不能写成 success。

### 9. 后续优先级

1. 不再重做 T0 / T1 / T2；
2. 后续训练问题优先查 canonical task truth、assignment/reservation fence、TrainingTaskRuntime / PollRegistry；
3. 继续主流程质量时，优先训练准确性、素材导入、清洗、标注、AI 审核、新畅联发布链；
4. 老前端技术债只按真实调用链小步清理，不做大爆炸式重构；
5. 不 merge main、不 tag、不 release、不 force push。


## 2026-09-29 Platform Browser Runtime Contract（最新）

- 平台核心浏览器流程同时支持 HTTP 与 HTTPS；核心业务不得以 secure context 为前提，HTTPS-only API 只能作为显式 capability-detected 增强能力；
- 唯一浏览器能力与客户端随机 ID owner 为 `static/browser-runtime.js` / `window.BrowserCapabilityRuntime`，提供 `capabilities()`、`has()`、`browserRandomHex()`、`createClientId()`；随机优先级固定为 `crypto.randomUUID -> crypto.getRandomValues -> timestamp + monotonic counter + 多段 random fallback`；
- 训练 task ID、手工标注框 ID、素材上传 durable request seed 与 UploadTaskCenter 本地 task ID 均复用该 owner；训练 ID 继续严格遵守 `^train_[0-9a-f]{16,32}$`，服务端 canonical generator/validator 不放宽；
- 静态审计共发现 6 个 secure-context-sensitive 直接使用点：4 个 `randomUUID`（训练、素材上传、两个标注定义）与 2 个 `navigator.clipboard`。4 个随机 ID 调用已收口；2 个剪贴板调用明确降级为手工复制，不影响核心流程；`getRandomValues` 继续作为 HTTP 主 fallback；
- `serviceWorker / getUserMedia / geolocation / Notification / showOpenFilePicker / showDirectoryPicker / SharedArrayBuffer` 在生产前端没有核心业务调用；runtime 只报告能力，不启用第二套业务流程；
- 浏览器到平台的登录、训练、标注、上传、任务轮询与 SSE 继续使用同源相对 URL；训练 SSE 为 `/api/v64/.../training-events`，不写死 `http/https/ws/wss`；
- mixed-content 收口：label-review 样例与普通远端素材 content 不再把浏览器直连/307 到 Provider 预签名地址；浏览器只访问同源 content route，由现有 StorageManager 在后端读取/缓存远端 HTTP、OSS 或其他 Provider；
- Cookie 合同保持：直连 HTTP `Secure=false`，直连 HTTPS `Secure=true`，反代 `X-Forwarded-Proto=https` 时 `Secure=true`；没有为了 HTTP 支持而降低 HTTPS Cookie 安全位；登录与 session redirect 不重写协议，HTTP/HTTPS 切换使用当前 origin；
- 永久合同：`tests/frontend/browser-runtime-compatibility.test.mjs`、`tests/unit/test_http_https_browser_contract.py`，并更新直接相关 training/material/annotation/cache guards 与 material content API tests；
- `VERSION.txt` 仍为 `42.24.0`，未修改。


## 2026-09-29 训练 Task ID canonical contract（最新）

- 根因：普通训练弹窗在 `crypto.randomUUID()` 不可用时仅执行一次 `Math.random().toString(16)`，生成的 suffix 可能不足 16 位；服务端却严格要求 `train_[0-9a-f]{16,32}`，同时服务端无请求 ID 时又生成裸 12 位 hex，形成前后端合同不一致；
- 当前唯一语义：所有训练 Task ID 均为 `train_` 前缀加 16～32 位 lowercase hex；后端继续 fail-closed，不放宽正则；
- 浏览器 canonical helper 优先 `crypto.randomUUID()`，其次 `crypto.getRandomValues()`，两者均不可用时拼接三个独立 32-bit `Math.random` 片段，最终统一生成 24 位 hex suffix，并用同一个 validator 自检；普通训练弹窗不再直接生成 ID；
- 服务端自动生成统一为 `train_` 加 24 位 UUID hex，不再产生裸 12 位 task ID；
- iteration action 原有固定幂等 ID 保持不变，但提交 owner 会用同一 validator 在 POST 前校验；历史 ID 不合法时明确提示“历史迭代任务 ID 格式异常”，不会向后端发送请求；
- 永久前端合同覆盖 randomUUID、getRandomValues、最终 fallback，以及 iteration 非法 ID 的无网络 fail-closed；服务端合同覆盖自动生成 ID 的 canonical 格式。


## 2026-09-29 标签完整性 Full Audit / 批量 Repair（最新）

本轮没有重做训练标签架构，也没有新增 TaskKind、Scheduler、Ground Truth 或轮询 owner。新增能力落在现有标签管理与 durable material-batch runtime：

- 本次生产 `9 张 / 0 框 / INCOMPLETE_MERGE` 的代码级根因已经关闭：`_active_project_labels()` 曾采用“仅排除 disabled/inactive”的错误判断，把 `merged` 也放入 current active 集合；历史 `confirmed_empty + scope_json=[]` 因而通过 empty-scope fallback 动态重新得到 merged labels。现在统一复用 canonical active helper，只有 `status == active` 且兼容字段 `active != false` 的标签能进入 fallback；merged/inactive/deleted/orphan 均不会被重新制造；
- Full Audit 对历史空 persisted scope 读取同一个 AnnotationRepository effective fallback；含真实 persisted merged scope 的记录仍会报告并可修复，但只由 fallback 生成的假 `INCOMPLETE_MERGE` 会直接消失；7-source fixture 覆盖 merged chain、一次 durable repair、修复后连续两次 Full Audit 为零；
- label-integrity repair admission 的 `active repair check -> current GT reread/freeze -> artifact prepare -> TaskRepository.create` 现在全部位于同一个项目级 FileLock critical section，关闭 check/create 竞争窗口；普通 MaterialBatch 不受该 gate 影响；
- worker 仍保留 digest CAS：digest 改变且任何本 task source 仍存在时继续 `ANNOTATION_CHANGED_DURING_REMAP`；如果重新只读当前 GT 后所有 task source 已不存在，则不写 Annotation、不覆盖当前 GT，记为 `noop_resolved` 并合并计入 `already_resolved`；
- UI 对 `ORPHAN_LABEL` 继续要求查看样例并手工选择；对已有治理链的 `INCOMPLETE_MERGE` 明确说明目标来自历史合并关系，不再提示用户重新猜语义。

- Full Audit operation：`AUDIT_LABEL_INTEGRITY`，继续使用 `TaskKind.MATERIAL_BATCH / MaterialBatchHandler / TaskRepository / ArtifactStore / Scheduler`；
- Full Audit 是项目级审计，创建与运行都不生成 `selection.sqlite3`，也不伪造 `FILTERED=全部素材`；
- 真相读取顺序固定为：`AnnotationRepository -> current label governance -> MaterialRepository projection`；
- `AnnotationRepository` schema v2 增加 owner 内部派生引用索引 `annotation_label_references`，索引 boxes 与所有 annotation state 的 `annotation_scope`，并由 SQLite triggers 覆盖 upsert/remap/delete/restore；Full Audit 会显式 reconcile SQLite + legacy `annotations/*.json`；
- `MaterialRepository` schema v4 将 annotated scope 也纳入 projection index，但它只用于对账和普通 unify selection，不充当 Annotation truth；
- 审计快照：task artifact `label-integrity.sqlite3`，包含 `audit_metadata / audit_summary / annotation_references / issues / issue_groups`，保存 annotation revision/fingerprint、material revision、governance fingerprint、affected IDs、box/scope counts 与 class-id distributions；
- 快照只用于 UI 与 repair candidate 范围，不是 repair authoritative truth；
- 标签完整性 UI 允许一次配置多组 `source -> active target`，只提交已配置项，并统一创建一个 `REMAP_ANNOTATION_LABELS` durable task；不会为每个 source 创建并发任务；
- 创建 Repair 时，服务端按 audit candidate IDs 重新读取当前 AnnotationRepository；按 `image_id` 聚合该图仍相关的全部 mappings，同一 image 只写一条 selection，并保存 `source_digest/expected_digest/mappings/target_canonical_identities/result_digest/planned_at/audit_task_id`；
- worker 对每个 image 一次应用全部 bbox/scope mappings、一次 CAS、一次 AnnotationRepository write；多个 source 指向同一 target 时 scope 由 owner 归一去重，随后同步 MaterialRepository projection；
- audit 后已经人工处理的记录计入 `already_resolved`，不会进入 selection，也不会被覆盖；
- target 必须在 repair 创建时仍为 active；worker 再次校验每个 target identity 与 annotation digest，变化即 fail-closed；
- 项目级 label-integrity repair gate 只阻止同项目第二个 active repair，不阻塞其他 MaterialBatch；外部人工并发仍以 `ANNOTATION_CHANGED_DURING_REMAP` 失败关闭；
- 普通 whole-label unify 自动退役 source 前，必须同时满足 AnnotationRepository boxes/scopes=0 与 MaterialRepository labels/scopes=0；任意一侧残留都阻止 `status=merged`；
- 标签管理页原位增加“标签完整性”，不新增一级菜单；Full Audit 和 repair 都复用既有 PollRegistry/material-batch task truth；训练创建弹窗没有增加 audit/repair UI；
- Full Audit 负责发现异常，样例预览辅助人工判断语义，系统永远不自动猜 ORPHAN_LABEL target；样例候选来自 audit artifact 的 affected image IDs，但展示时只读当前 AnnotationRepository，并只叠加 source label 的历史 bbox，图片继续复用现有素材缩略图/content owner；
- `INCOMPLETE_MERGE` 在 issues API 中由服务端沿历史 `merged_into` chain 解析到最终 active target，UI 可见并默认预填最终 target 与历史链；`ORPHAN_LABEL` 始终保持未选择，必须人工结合样例判断；
- 训练 fail-closed 提示会引导用户前往“标签管理 → 标签完整性”。

生产历史异常的安全处理顺序：

1. 在“标签管理 → 标签完整性”运行 Full Audit；
2. 一次性配置所有要处理的 source：ORPHAN_LABEL 由用户人工决定 target，INCOMPLETE_MERGE 默认使用历史 `merged_into` chain 的最终 active target；未配置项可留到下一轮；
3. 点击“统一创建后台修复”，服务端重新读取当前 GT，并报告 `candidate_images / still_requires_repair / already_resolved / mapping_count`；
4. 服务端按 image_id 聚合 mappings，一个 durable task 对每张图只做一次 expected-digest CAS/write，再同步 projection；
5. 完成后 UI 明确要求重新运行 Full Audit；旧 audit 视为过期，直到 Annotation truth、governance 与 material projection 对账清零。

`VERSION.txt` 未修改。未 merge main、未 tag、未 release、未 force push。


## 2026-09-29 训练标签创建交接补充（当前状态）

详细交接已刷新：

`docs/CODEX_HANDOFF_2026-09-29_TRAINING_CREATE_LABELS.md`

本轮已按用户最终要求收口：

- 正式标签统一后，新训练任务真正使用 canonical target，不让 merged source 重新进入 effective training schema；
- 训练创建弹窗不再承担素材标签历史审计；
- 首次训练不显示“上一版本继承”；
- 迭代训练保留“上一版本继承”，数据来自服务端 canonical preview；
- inherited labels 改为横向 pill/chip + flex-wrap，高级、紧凑、对称；
- “本次素材标签”保留但默认不自动选择；
- Training Material Picker 已收敛成单一 project-owned owner；
- 标签统一/新训练 session 会失效旧 selected-material summary，避免同一批素材继续显示统一前旧标签。

当前远端 HEAD 在本文补充提交前已推进到：
`b46fa8fd5557cef2cef81e38b2074940cb08277b`
（`docs: refresh training label handoff state`）

`VERSION.txt = 42.24.0`，未修改。

CI 边界：
- Label Normalization Contract：当前相关 HEAD 已有 completed / success；
- Training Input Integrity：当前相关 HEAD 已有 completed / success；
- Frontend Runtime Stabilization：交接时仍有最新 run 在执行；
- Training Create First Open：新会话必须重新读取最新 Ubuntu / Windows / Real Chrome 终态；
- queued / in_progress 不得写成 success。

新会话不要重新设计标签体系，也不要恢复 merge history audit 到训练弹窗；第一步先重读真实 HEAD / checks / failure logs。



## 2026-09-29 训练创建标签语义 / 弹窗简化与继承标签横排（最新）

详细交接见：

`docs/CODEX_HANDOFF_2026-09-29_TRAINING_CREATE_LABELS.md`

本节功能代码 cutoff：

`dccff9f72ccef03b5937cad7dd29dfe94de60b0b`

随后仅有测试 build/cache guard 对齐：

- `9918f15ff5088ce1652d1bc30b6adccea42f7d62`
- `ec4fca762f805442bcf55515292a730c37c79dd6`

`VERSION.txt = 42.24.0`，未修改。

### 用户最终产品要求

1. 正式标签统一后，新训练任务真正使用的 schema 只能是统一后的 canonical target；已 merged 的历史 source 不得重新进入模型训练。
2. 创建训练任务弹窗不承担素材标签历史审计；不展示 merge chain / merged_into / source history / dropped history。
3. 首次训练无上一版本，不显示继承区。
4. 迭代训练保留“上一版本继承”，由服务端返回 canonical inherited labels，自动继承、不可取消。
5. “上一版本继承”改为横向 pill/chip + flex-wrap，不再纵向堆叠；UI 紧凑、对称、有层次。
6. “本次素材标签”继续保留，但默认不选，由用户明确决定是否新增类别。
7. 前端只展示服务端真相，不再实现第二套历史 merge resolver。

### 当前实现真相

后端 `platform_core/training_label_tasks.py` 是训练标签最终 owner：

- previous verified version frozen `label_schema` 作为继承输入；
- current label governance 对历史 merged label 做 `source -> target` canonical 投影；
- 多 source 合一 target 时去重；
- inactive/missing 且无明确 merge target 时 fail-closed；
- effective schema = canonical inherited + 用户显式选择且由真实 selected training GT 证明的新标签；
- training class_id 重新连续为 `0..N-1`；
- canonical_project_class_id 独立保留；
- schema 变化时仅上一版本权重初始化，不 strict resume optimizer；
- 历史算法版本 schema 不修改。

因此：**正式“标签统一”成功、source 已退休为 merged 后，新训练任务实际训练 schema 只使用统一后的 canonical target。**

前端 `static/modules/training-labels.js` 当前：

- 不再拥有 `resolveInheritedGovernance / merged_into / mergedInherited / droppedInherited / governanceBlockedInherited / inherited_from_codes` 等历史审计；
- inherited preview 只调用服务端：
  `/api/v62/projects/{project_id}/training-labels/inherited`
- 迭代训练显示“上一版本继承”；
- inherited labels 为横向 `.training-label-base-list` flex-wrap pills；
- 本次素材标签默认不选；
- 已被继承的标签不会重复要求用户选择。

### 之前“统一后弹窗仍出现旧标签”的处理

排查不是只修一个 UI cache：

1. Training Material Picker 已收敛成单一 project-owned route：
   `0ae6b8def40884e5ec00e81b125034bd7fa3a808`
2. selected-material summary 的前端 cache 有 explicit invalidate；
3. 新训练 session 与标签 mutation/unify 完成后都会失效旧 summary；
4. Real Chrome 已有：
   `same selected materials reload canonical labels after a completed label unification`
5. 最终训练 schema 仍由 server-authoritative label contract 冻结，不信任浏览器 preview。

### 当前 UI 关键提交

- `de61947f...` — server owns training label inheritance
- `d55dac1c...` — simplify training label creation UI
- `d2eab79b...` — lock simple training label creation
- `34c2a3d1...` — align simplified label UI
- `b9ee4f60...` — expose canonical inherited labels
- `aff49e44...` — polish inherited training labels
- `dccff9f7...` — lock compact inherited training labels

### 当前 CI 边界

在 `dccff9f...` 上：

- Training Material Picker contracts：completed success；
- Training Create First Open Windows contract：completed success；
- Training Create Real Chrome / Ubuntu 当时仍未全部终态；
- Frontend Runtime Stabilization 的两个 failure 已确认只是 stale build/cache guard：
  - `main.mjs 42.25.252 -> 42.25.253`
  - `training-draft-runtime-422517 -> 422518`
- 已分别由 `9918f15f...`、`ec4fca76...` 精确对齐；没有删除/放宽测试。

文档提交会继续推进 HEAD。新会话开始时必须重新读取远端 HEAD / checks；queued/in_progress 不得当 success。



## 2026-09-28 最终主流程发布链跨阶段验收 CLOSED（最新）

- 本节代码 cutoff：`115b506f42bd730ff8694b64e6cbca3d72ae0416`（`test: stitch training and RKNN publish chain`）。
- `VERSION.txt = 42.24.0`，未修改。
- 本轮没有新增 Training / ModelArtifact / ExternalPublish / Conversion owner；只补跨阶段永久合同与 CI guard。
- 没有 merge main、tag、release、force push，没有删除/放宽已有测试。

### 1. 最终主流程代码 / CI 结论

当前主流程：

`素材 -> 清洗 -> 标签治理 -> 标注 -> 训练 -> 算法版本 -> 算法产物归档 -> 新畅联算法版本 + 原始权重 -> RKNN 转换 -> 转换权重追加`

在代码与自动化层已经 **CLOSED**。

此前各段已分别完成：
- 普通图片 1k / 10k / 20k 上传：durable chunk idempotency + ambiguous-response recovery；
- ZIP 10k genuine acceptance + 20k bounded contract；
- 导入 → AnnotationRepository Ground Truth；
- confirmed_empty / 人工标注；
- AI Candidate Review / durable Commit；
- 清洗 / 标签统一 / merged label iteration；
- Training Input Integrity / Training Handler / remote training；
- ModelArtifact 独立算法产物存储；
- External Algorithm Publish；
- Remote Conversion / RKNN board protocol。

### 2. 本轮补的最后一个跨阶段接缝

此前每个阶段已有大量单独合同，但缺少一个永久测试把“训练发布请求”和“转换晚到追加权重”通过**同一个 External Publish owner**串在一起。

新增：

`test_publish_owner_stitches_training_request_and_late_rknn_weight`

它真实复用当前代码 owner，验证：

1. 外部算法版本已具备成功训练模型；
2. `request_external_auto_publish_if_enabled(...)` 写下训练完成 publish request；
3. 现有 auto-publish owner 扫描该版本；
4. 原始模型先进入 canonical ModelArtifact storage；
5. 创建且只创建 1 个新畅联 algorithm version；
6. 创建原始 `best.pt` weight；
7. 后续 RK3568 转换产物到达；
8. `request_external_auto_publish_for_conversion_if_enabled(...)` 再次唤醒同一个 owner；
9. 再次自动发布时**不重复创建 algorithm version**；
10. 只追加第二个 RKNN weight；
11. 新 weight 的 `chipCode = RK3568`；
12. 原始 weight 与 RKNN weight 均绑定同一个远端 `algoVersionId`；
13. 完成后 `publication_requires_sync(...) = false`。

Training Handler 是否发出 publish request、Conversion finalize 是否发出 conversion publish request，仍分别由原有 integration / unit tests 锁定；本轮没有复制它们的实现。

### 3. 原始模型与转换模型发布语义再次确认

当前正式语义：

- 训练成功并成功 attach 本地算法版本后，才允许请求自动发布；
- 新畅联算法版本创建前，原始模型必须先满足 ModelArtifact 长期存储 / public URL 可交付；
- OSS / ModelArtifact 上传失败必须发生在远端 algorithm version 创建之前，避免“远端空版本”；
- 转换仍在运行时，不阻塞训练版本和原始权重先发布；
- RKNN 转换晚到后，通过同一 publication owner 对已发布版本追加 weight；
- `blocked_by_hardware` 但已真实产出 RKNN 文件的转换成果仍可以作为转换 weight 追加，硬件板端验证状态不抹掉已完成转换产物；
- `blocked_by_environment` 且没有成功转换产物时不会触发转换发布；
- RKNN 当前支持芯片身份保持 `RK3568 / RK3578 / RK3576`，未加入 RK3588；
- 多个具体 Rockchip 芯片的 artifact identity 包含 chip_code，同 SHA 也不会错误合并成一个芯片产物；
- 重复 publish / timeout recovery 均不得重复创建远端版本或权重。

### 4. 当前 cutoff 的真实 CI

对 `115b506f42bd730ff8694b64e6cbca3d72ae0416`：

- External Algorithm Publish push `36420891449`：success
  - backend contract：success，日志 `151 passed in 8.78s`
  - Real Chrome：success
- External Algorithm Publish PR `36420898112`：success
- Remote Training Runtime `36420897835`：success
  - API success
  - Ubuntu preparation success
  - Windows preparation success
  - Ultralytics loader contract success
- Remote Conversion Runtime `36420897768`：success
  - Ubuntu agent contract success
  - Windows agent contract success
  - control-plane success
  - Real Chrome success
- Remote RKNN Board Runtime Protocol `36420897750`：success
  - API / Ubuntu / Windows / Real Chrome 全 success
- Training Input Integrity `36420897845`：success
  - Ubuntu / Windows JPEG-cache integrity 均 success

因此，与最终发布链直接相关的当前 HEAD permanent gates 均为 completed / success。

### 5. 验收边界：不要把 CI 模拟客户端写成真实现场已联通

本节 CLOSED 指的是：
- 代码 owner；
- 持久化合同；
- 幂等 / fail-closed；
- 跨阶段 integration contract；
- Linux / Windows / Real Chrome 自动化。

它**不等于生产现场真实 OSS / 新畅联公网环境已经再次实网验收**。

真实现场仍依赖：
- 算法产物 OSS Endpoint / Bucket / AK/SK 权限；
- 长期 public URL 可访问；
- 新畅联登录 / token / OpenAPI 可访问；
- computePlatformId 与当前主数据一致；
- 生产 GPU / RKNN 转换节点在线。

如果现场 OSS 仍是 AccessDenied，代码会按当前合同 fail-closed，不会创建远端空版本；需要先修现场权限后再做真实发布 smoke test。

### 6. 当前主流程状态

截至本节 cutoff，既定 P0 主流程的**代码与永久自动化验收已经全部收口**。

后续不应再重构这些 CLOSED owner。接下来只做：
1. 部署最新已验收 HEAD；
2. 在生产配置真实算法产物 OSS；
3. 用一个可训练的新畅联视觉算法做一次真实 smoke：
   `训练成功 -> OSS 原始模型 -> 新畅联版本/原始权重 -> RK3568/RK3578 转换 -> 转换权重追加`；
4. 核对新畅联只读数据页能看到同一 version 下的原始 + 转换 weights；
5. 若现场失败，只按真实日志修环境或最小接缝，不重新设计主流程。



## 2026-09-28 主流程 P0：AI Candidate Review / Commit + 清洗 / 标签治理交叉验收 CLOSED（最新）

- 本节代码 cutoff：`5ee96747ee30cb165e2ec874b706bbac4f4b2e9c`（`ci: gate AI review to formal GT`）。
- `VERSION.txt = 42.24.0`，未修改。
- 没有新增第二套 AI Candidate、Annotation、Cleaning、Label Governance owner。

### 1. AI Candidate Review / Commit：CLOSED

正式语义仍是：
`AI 推理 -> CandidateStore -> AWAITING_CONFIRMATION -> 用户接受/拒绝/编辑 -> review_queued -> Worker Commit -> AnnotationRepository`

关键不变量：
- AI generation 只写 CandidateStore，不直接写 Ground Truth；
- provider 返回晚于 cancel / lease fence 时不得提交 candidate；
- 用户提交 decisions 后正式 annotation 仍保持不变，先进入 durable commit queue；
- 只有 Worker commit confirmed review 后才写正式 AnnotationRepository；
- 正式 AI 框带 `source=ai_candidate_confirmed` + `source_task_id`；
- candidate label 在 commit 前按当前 active canonical catalog 重新验证，失效标签 fail-closed；
- formal GT 与 candidate commit journal 分离，但 formal batch 成功后 journal 必须 catch-up，避免“GT 已写但任务被误标取消”；
- replay 通过 commit journal 幂等，不重复叠加 AI 框。

本轮补强：
- AI 图片解析原本已有 1k / 10k / 20k，`MaterialRepository.get_many <= 500`；
- review commit 的正式 GT + journal I/O 现扩到 1k / 10k / 20k，仍固定 `<= 200` / batch，并验证 replay 不重复写；
- `test_persistent_ai_annotation_e2e.py` 已正式纳入现有 `AI Annotation Recovery` API job，不再是“仓库里有测试但 CI 不执行”。

当前真实 CI：
- AI Annotation Recovery push `36419268460`：success
  - annotation-api-contract：success，`25 passed`（包含 persistent AI E2E）
  - recovery Ubuntu：success，`33 passed`
  - recovery Windows：success
- Frontend Runtime Stabilization `36419268463`：frontend success；browser-navigation success。
- browser-navigation 真实执行 `tests/browser/auto-label-polling.spec.mjs`；上一同生产代码 run 日志为 `76 passed`，当前 HEAD 也再次 success。

Real Chrome AI review 已锁定：
- 候选分页（54 条、24/page）；
- 映射搜索 / 平台标签映射；
- 显式新建 canonical label；
- 跨页编辑保持；
- 快速翻页旧响应不能覆盖新页；
- 框编辑；
- 全部接受；
- decisions payload `commit=true`；
- edited candidate boxes / labels 真正进入提交 payload。

因此：**AI Candidate Review / Commit = CLOSED。**

### 2. 清洗 / 标签统一交叉验收：CLOSED

清洗：
- CLEAN / MARK_CLEAN_SKIPPED 显式 selection 永久支持到 20,000 张；
- selection 独立落 `selection.sqlite3`，不把 20k ID 挤进普通显式 500-ID owner；
- cleaning scope 以正式 `annotation_state` 为真相，不以 box_count/annotated 派生字段猜；
- annotated / unannotated / confirmed_empty 可明确区分；
- 普通图片上传入口只允许把未标注素材送入图片质量清洗；带正式标注素材不会被上传清洗误处理；
- 远程清洗要求 portable storage + agent.remote，不能因没有合适远端节点静默 fallback 到本机；
- node busy / active durable task / queue truth 来自统一 TaskRepository；
- 单图分析 timeout 只失败该图，批次继续；
- CLEAN interrupted/running 行支持 durable retry / preemption recovery。

标签统一：
- `REMAP_ANNOTATION_LABELS` 是 durable MaterialBatch operation；
- worker 才修改正式 AnnotationRepository，创建任务时不直接改 GT；
- target label 在 worker 执行时重新确认 active；
- material 被删除、人工标注并发改变时 fail-closed，不覆盖新人工真相；
- GT 已提交但 selection 状态更新中断时可幂等恢复；
- confirmed_empty 的 annotation_scope 同步 remap；
- 多 source → target 是一个 durable task，全部成功后 source 才退休为 merged；
- 下一训练版本通过当前 label governance 折叠历史 merged labels，不复活旧标签。

当前 HEAD 真实门禁：
- Remote Cleaning Runtime `36419273140`
  - Ubuntu success
  - Windows success
  - API success
  - Real Chrome success
- Label Normalization Contract `36419273179`：success
- Training Input Integrity `36419273203`
  - JPEG/cache integrity Ubuntu success
  - JPEG/cache integrity Windows success

因此：**清洗 / 标签统一 / 训练输入交叉语义 = CLOSED。**

### 3. 下一步只剩最终主流程发布链验收

继续审计：
`素材 -> 清洗 -> 标签治理 -> 标注 -> 训练 -> 算法版本 -> OSS -> 新畅联 -> RKNN -> 转换权重追加`

原则：
- 优先复用当前 permanent workflows / API contracts / Real Chrome；
- 没有缺口就不再造重复 owner / 重复 E2E；
- 若缺的是跨阶段衔接，只补最小 integration contract；
- 所有结论以当前远端 HEAD + completed checks 为准。



## 2026-09-28 主流程 P0：批量图片上传 / ZIP 10k+20k / 导入 GT / 人工标注验收（最新）

- 本节代码验收 cutoff：`cdf10aa16fdf50991ee6fa76948704264ed50fbd`（`test: confirm ZIP labels in 10k acceptance`）。
- `VERSION.txt = 42.24.0`，未修改。
- 没有 merge main、tag、release、force push；没有删除/放宽测试；没有新建第二套 Upload / ZIP / Annotation owner。
- 后续接手必须重新读取远端 HEAD / checks，本节 cutoff 只是本轮验收基线。

### 1. 普通图片批量上传 1k / 10k / 20k：CLOSED

本轮补齐两个此前未真正闭环的边界：

1. **ambiguous chunk response 的安全恢复 / 幂等**
   - 仍复用现有 `UploadBatchStore`，没有新增第二套 session DB。
   - 每个浏览器 chunk 带稳定 `upload_request_id`。
   - 服务端先写 `PROCESSING` durable receipt，完成后原位转 `SUCCEEDED`；失败为 `FAILED`。
   - 相同 request ID + 相同 manifest：直接 replay 原 material IDs / failed truth。
   - 相同 request ID + 不同文件/目标：409 fail-closed。
   - 浏览器网络结果不明确时先查现有 `/api/v55/.../upload-batches/{id}`：
     - SUCCEEDED：恢复已提交结果；
     - PROCESSING：继续等待服务器真相；
     - 404：才用同一个 request ID 重发；
     - 不再盲目自动重传造成重复入库。

2. **20k 浏览器状态有界**
   - 分片仍保持 `64 files / 128 MiB`、严格顺序提交。
   - 1k / 10k / 20k 永久合同已加入；20k 为 313 个 chunk，单 chunk 最大 64。
   - 上传聚合状态只保留后续清洗决策需要的轻量 material 字段，不再把完整 server material 对象留在浏览器热状态。
   - DOM 批量预览仍按 96 条分页。

关键提交：
- `09362cb582d45d84fc41d219882b62722b609fdd` — backend upload request idempotency
- `b63af8d07808b8e1f972aa2599384d61e9ca33fa` — browser ambiguous recovery + 20k compact state
- `0432938ebda066e9bf669f89039de15290076c8e` — permanent upload gates on long-lived branch
- `2342a1b98dc7c659b7ff675918341fe31fe24c30` — Real Chrome test selects isolated project through bootstrap truth
- `745e965c34a6a84cc3a48b85404e53721ddde6d0` — canonical CLEAN recovery + current AnnotationRepository race owner

最终 CI：
- Material Upload Chunking：frontend Ubuntu / Windows、api-idempotency、real-chrome-upload 全 success。
- Material Upload Cleaning Performance：durable-api-flow、Ubuntu hot-path、Windows hot-path 全 success。
- durable-api-flow 日志：`38 passed`。
- 两个历史 400 根因已修：V47 clean compatibility 现在和 MaterialBatch 共用 `clean_options` canonicalization；真正改变 canonical option 仍 409 fail-closed。
- annotation-index 并发回归已从旧 `images.json/read_annotation` owner 迁到当前 `MaterialRepository + AnnotationRepository.get_many` owner。

### 2. ZIP 10k / 20k：CLOSED

当前正式链并非旧文档中的“不可续传大请求”，而是：

`8 MiB multipart parts -> concurrency=4 -> retries=2 -> fingerprint resume -> server merge -> verify/scan -> label confirmation -> background import`

永久 lower-cost gate：
- ZIP Import Durable Runtime 在当前长期分支 Ubuntu / Windows / backend-persistence / Real Chrome refresh 全 success。
- 新增 **20,000 图片 ZIP 扫描有界合同**：
  - `image_count = 20000`
  - 创建预览固定最多 500；
  - list 预览固定最多 300；
  - detail 可请求有界 preview；
  - 20k candidate manifest 外置；
  - hot `job.json < 64 KiB`，不内嵌 20k images。

genuine 10k 一次性完整验收：
- Workflow：`ZIP Processing 10k Acceptance`
- 最终 run：`36418333044`
- job：`genuine-10k-processing` = success
- 完整主链实际执行：
  1. 真实 multipart 创建；
  2. 首个分片落盘后用同 fingerprint 再次 create，确认恢复到同 `upload_id`；
  3. 全部分片提交；
  4. `/complete` 后台 server merge + verify + scan；
  5. YOLO 外部标签明确要求人工确认；
  6. acceptance 显式提交 `0 -> object`，没有自动映射；
  7. background import 完成；
  8. Material / Annotation / 文件 / manifest 全量核对。

实测关键值：
- `acceptance_passed = true`
- `multipart_resume_verified = true`
- `image_count = 10000`
- `report_imported_images = 10000`
- `material_total = 10000`
- `annotation_total = 10000`
- `annotation_boxes = 10000`
- `terminal_status = done`
- `terminal_progress = 100`
- `server_processing_seconds = 48.6`
- `images_per_second ~= 205.73`
- `rss_peak_mb ~= 196.44`
- `rss_growth_peak_mb ~= 79.31`
- `sqlite_lock_busy_incidents = 0`
- `poll_p95_ms ~= 4.18`
- `job_json_bytes = 2201`

前两次 genuine acceptance 红灯均为**旧验收脚本与当前产品合同脱节**，不是通过放宽生产规则解决：
- 第一次：统一畅联登录后旧脚本未启用现有 test-only auth harness，401；
- 第二次：当前标签治理禁止自动映射，旧脚本未提交外部 class 0 → canonical `object`，409；
- 最终脚本改为遵守当前认证测试契约和显式标签映射后，完整 10k 主链 success。

### 3. 导入 → Ground Truth：代码 / 自动化闭环

当前唯一正式标注真相继续是 `AnnotationRepository`：
- YOLO / COCO / VOC 导入经过用户确认的 label mapping 后，正式 annotation 批量写 `AnnotationRepository.upsert_many()`；
- material annotation summary 只是 projection；
- 正样本写 canonical label code + canonical project class_id；
- 空 sidecar / 明确负样本写 `confirmed_empty`；
- 没有有效正式标注的图片保持 `unannotated`，不会伪造 GT；
- 导入不会自动创建/选择标签。

`Remote Material Import` 在对应代码 cutoff 上：
- Ubuntu success
- Windows success
- API success（日志 `20 passed`）
- Real Chrome success

永久集成测试明确锁定：
- YOLO positive → annotated boxes；
- YOLO empty txt → confirmed_empty；
- 手工映射 external class → canonical platform label；
- COCO / VOC 同样写 AnnotationRepository，并保留 source provenance。

因此：**导入 → Ground Truth = CLOSED（自动化 / 代码层）**。

### 4. confirmed_empty / 人工标注：已有完整永久闭环，无需重复开发

现有 `tests/browser/material-workflows.spec.mjs` 已真实 Chrome 覆盖：
- 单图框绘制 / 移动 / resize / zoom / 删除 / 撤销；
- 保存后 API 回读；
- reload 后 thumbnail/source truth；
- dirty 关闭前保存，保存完成才关闭；
- 批量连续标注两张，逐张点击“确认无目标”；
- 两张 API 均回读 `annotation_state = confirmed_empty`；
- 上一张 / 下一张自动保存；
- late response 不得覆盖当前新图片；
- 1366×768 核心按钮可见；
- 20 次 open/close 稳定性。

后端同时有：
- `confirmed_empty` durable API contract；
- expected_version 并发冲突保护；
- AI provenance + manual edit 生成 mixed origin；
- 单图 GET/save 禁止扫描全量素材库。

该浏览器套件由 `Frontend Runtime Stabilization / browser-navigation` 永久执行，因此本轮不新增重复 owner/test。

### 5. 下一步 P0

继续按主流程顺序：
1. AI Candidate Review / Commit 全链审计与真实浏览器确认；
2. 清洗 / 标签统一最终交叉验收（避免和本轮 upload clean recovery 冲突）；
3. 最终 E2E：素材 → 清洗 → 标签治理 → 标注 → 训练 → 算法版本 → OSS → 新畅联 → RKNN → 转换权重追加。



## 2026-09-28 标签统一 → 迭代训练不复活旧标签：CI / Real Chrome 验收 CLOSED（最新）

- 本节验收代码 cutoff：`5b575dab8f8ea1177860031ea8dd4ee29e89a885`（`test: align training label browser build guard`）。
- `VERSION.txt = 42.24.0`，未修改。
- 该 cutoff 重新读取远端真实分支、最近提交、生产代码、测试与 workflow 后确认：本轮“标签统一成功后，下一算法版本仍复活历史旧标签”已经 **CLOSED**。
- 本节文档提交会产生新的 HEAD 与新一轮 CI；后续接手仍必须重新读取远端 HEAD / VERSION / checks，不能把本节 cutoff 当作未来最新 HEAD。
- 本轮没有 merge main、tag、release、force push，没有删除/放宽测试，没有修改历史算法版本 schema，也没有新增第二套 Training Label / Label Governance owner。

### 1. 真实根因与最终语义

历史算法版本 `previous_version.label_schema` 继续保持不可变；创建新的迭代训练任务时，后端唯一 Training Label Contract owner 会把历史 schema 投影到**当前 canonical label governance**：

- `active`：正常继承；
- `merged`：沿 `merged_into` 链解析到当前 active target，支持 merge chain；
- 多个历史标签合并到同一 target：去重，只保留一个 target class；
- `inactive` 且没有 `merged_into`：fail-closed，不猜；
- governance 中 missing：fail-closed，不猜；
- 合并/去重后训练 `class_id` 强制重新连续为 `0..N-1`。

后端当前明确返回并冻结：
- `inherited_label_codes`
- `retained_inherited_label_codes`
- `merged_inherited_label_codes`
- `dropped_inherited_label_codes`
- `effective_label_codes`
- `effective_label_schema`

只要 schema 因 merge 发生变化：
- `base_training_mode = previous_weights_init`
- `strict_resume = false`
- `optimizer_state_resumed = false`

即：继续使用上一成功版本权重初始化，但绝不 strict resume optimizer。

### 2. 前后端一致：浏览器只预览，服务器仍是唯一真相

当前前端：
- `state.labels` 继续只保存 active 标签，merged 老标签不会再次变成可选标签；
- `state.labelGovernance414` 保存完整 active / inactive / merged / `merged_into`；
- 训练弹窗标题为“上一版本继承（按当前标签治理）”；
- merge 会显示“历史版本保持不变；本次训练按已确认统一关系折叠：source → target”；
- inactive / missing 且无明确 merge target 会显示阻断提示，最终仍由服务器拒绝；
- 前端不拥有第二套训练 schema 规则。

当前静态资源真实 cache key：
- `app.js?v=42.25.263`
- `main.mjs?v=42.25.250`
- `training-labels.js?v=422566`
- `TrainingLabelRuntime.build = module-422566`

这些只是 cache-bust/build key，正式 `VERSION.txt` 仍是 `42.24.0`。

### 3. Ground Truth / governance / 历史版本集成验收

`tests/api/test_durable_label_remap.py::test_multi_source_label_unify_is_one_durable_task_and_retires_sources` 已锁定完整链路：

`fire + smoke -> person`
→ 正式 Annotation boxes / confirmed-empty scope 均改为 `person`
→ `fire.status = merged, merged_into = person`
→ `smoke.status = merged, merged_into = person`
→ active labels 只剩 `person`
→ 下一次 training label contract 从历史 `fire/smoke/person` 投影后只剩 `person`
→ 历史 V1 `label_schema` 保持原值不变。

单元测试同时锁定：
- merged 历史标签折叠到 canonical target；
- class_id 重新连续；
- previous weights init；
- strict resume = false；
- inactive without `merged_into` 必须拒绝。

### 4. Real Chrome 验收

`tests/browser/training-create-first-open.spec.mjs` 已包含真实用例：

`merged historical labels do not reappear in the next training dialog`

它真实打开训练弹窗并验证：
- 只显示 canonical `smoke`；
- 显示 `legacy_smoke → smoke`；
- 不再显示“继承 · 旧烟雾”；
- 类别数为 `1 类`。

最近一次该 workflow 实际触发在：
- SHA：`59fcab1a1dfd09ff280d46373fa38f05bde56a56`
- Run：`Training Create First Open #36408999348`
- `real-chrome`：completed / success
- 浏览器日志：`11 passed (27.5s)`
- Ubuntu contract：success
- Windows contract：success

随后 cutoff `5b575dab...` **只修改** `tests/browser/training-label-selector.spec.mjs` 的 build guard：
`module-422513 -> module-422566`，未修改生产标签继承逻辑或上述 Training Create spec，因此该 workflow 的 paths 没有再次触发。

### 5. 当前 cutoff 的 GitHub Actions 真相

对 `5b575dab8f8ea1177860031ea8dd4ee29e89a885` 重新读取 check-runs / workflow runs：

- Training Input Integrity：completed / success
- Label Normalization Contract：completed / success
- Frontend Runtime Stabilization：completed / success
  - frontend：success
  - browser-navigation：success
- Node Agent Executor：completed / success
  - Ubuntu contract：success
  - Windows contract：success
  - API：success

当前 HEAD **没有 completed failure**。

另外有 Remote Material Import / Portable Deployment / Remote Conversion Runtime 的 run 被 cancelled；不是本轮标签继承 failure，也没有据此宣布这些现场链路 VERIFIED。

### 6. 已复核历史红灯真实日志，不靠 workflow 名称猜

本轮最后两个相关红灯均已读取真实 job log：

1. `Frontend Runtime Stabilization / browser-navigation`（旧 SHA `59fcab1...`）：
   - Expected：`module-422513`
   - Received：`module-422566`
   - 属于测试 guard 落后于真实 build；
   - cutoff `5b575dab...` 精确对齐 guard 后，最新 Frontend Runtime 已 success；
   - 没有删除或放宽测试。

2. `Label Normalization Contract / contract`（旧 SHA `67ce9ec...`）：
   - 真实异常：`KeyError: 'platform_core/training_label_tasks.py'`
   - 原因是 required 已加入该文件，但 workflow 的 `bodies` 映射漏接；
   - `a566770d...` 补齐 source guard body 后，后续同 workflow 连续 success。

此前担心的 Node Agent Windows cancellation 时序旧红灯，在当前 cutoff 上已经真实重新通过，不需要为了历史 run 改 Node Agent。

### 7. 本问题最终验收结论

以下全部满足：
1. 标签统一后 source 为 merged 且有明确 `merged_into`；
2. Ground Truth 已统一到 target；
3. 历史算法版本 schema 不改；
4. 新版本 effective schema 不复活 merged 老标签；
5. 多历史标签合一 target 时只保留一个 class；
6. training class_id 连续 `0..N-1`；
7. 使用上一版本权重初始化；
8. 不 strict resume optimizer；
9. inactive / missing 无 merge target 时 fail-closed；
10. 前端训练弹窗与后端 contract 同一治理语义；
11. Real Chrome 已验证 merged 老标签不再以继承标签出现；
12. 当前最新代码 cutoff 相关 checks 无 failure。

因此：**标签统一 → 下一版本训练不复活旧标签 = CLOSED。**

### 8. 下一步

回到既定主流程 P0，不重构已 CLOSED 模块，按顺序继续：
1. 批量图片上传 1k / 10k / 20k：partial failure / resume / progress / UI truth / 内存与 IO 边界；
2. ZIP 10k / 20k：multipart / server merge / selected-tree / annotation parse / durable import；
3. 导入 → Ground Truth；
4. confirmed_empty / 人工标注；
5. AI Candidate Review / Commit；
6. 清洗 / 标签统一；
7. 最终 E2E：素材 → 清洗 → 标签治理 → 标注 → 训练 → 算法版本 → OSS → 新畅联 → RKNN → 转换权重追加。


## 2026-09-28 训练主链 / RK3578 / 新畅联发布唤醒收口，代码 cutoff 63/63 全绿（最新）

- 本节已验证代码 cutoff：`fcc8a3a75d9f6c94555de120ae08dc190849ee5c`（`fix: keep training core publish wake lightweight`）。
- `VERSION.txt = 42.24.0`，未修改。
- 该代码 cutoff 的 GitHub check 真相：**63 total / 63 success / 0 failure / 0 queued / 0 in_progress**。
- 本节文档提交会产生新的 HEAD 与新一轮 CI；后续接手仍必须重新读取远端真实 HEAD / VERSION / checks，不能把本节 cutoff 当作未来最新 HEAD。
- 本轮没有 merge main、tag、release、force push，没有删除/放宽测试，也没有新增第二套 Training / External Publish / Conversion owner。

### 1. CLOSED：训练创建与冻结主链审计未发现新的架构断层

本轮重新核对当前真正生效的 Durable Training 主链，继续保持：
- v12 Durable Training creation 为正式入口，Paddle 在 durable dataset/runtime 未完整前继续 fail-closed；
- external algorithm 训练资格仍以 authoritative detail 为准，只有 `status == 1 && analysisType == 1` 可训练；
- submit-time 冻结 effective split / Ground Truth / Snapshot / Dataset Revision / label contract / base checkpoint；
- Local / Remote 都使用 `resolve_frozen_training_base()` 与相同 frozen label schema；
- 迭代版本通过 `attach_version_if_current()` stale-base CAS，避免两个任务同时从同一旧版本分叉并静默覆盖；
- 新任务默认 `redact_excluded_objects_v2_preserve_selected`，历史 `redact_excluded_objects_v1` 继续支持 replay；
- `confirmed_empty` 仍是正式负样本；清洗完成不能自动等价为负样本；partial negative scope 不能被 YOLO 空 label 静默扩大为全部负类。

### 2. CLOSED：RK3578 从发布层贯通到 Durable/Agent 转换与实板验证合同

本轮发现并修复了多个原先各自写死 RK3568/RK3576 的断层。当前 canonical 产品芯片集合收口到：

`platform_core/conversion.py::SUPPORTED_ROCKCHIP_CHIPS = {"rk3568", "rk3578", "rk3576"}`

语义：
- 当前优先：RK3568、RK3578；
- RK3576 保持兼容，后续继续使用；
- **不新增 RK3588 产品支持**；相关单测 / workflow 继续把 RK3588 作为拒绝边界。

已对齐：
- external publish `chipCode` 规范化；
- Agent portable RKNN 参数校验；
- Agent 节点 capability / supported_chips 筛选；
- 自动转换目标选择；
- `deployment_worker.py`；
- RKNN board preflight；
- board evidence commit；
- fallback/local RKNN 目标下拉；
- Real Chrome / API / unit / workflow 永久 guards。

关键提交：
- `4b0499f33b67c2c733182fee18c87b5a2909f4c8` — `fix: normalize RK3578 external publish identity`
- `38288cb1798fabc1c84cdf6d5bb19b4f80a1c661` — `fix: carry RK3578 through remote RKNN contracts`
- `d5cbfab3afa1f67b20694d28eb9de0a834685f59` — `fix: unify RK3578 conversion product contract`

### 3. CLOSED：Durable Local / Remote Training 成功后立即唤醒现有新畅联 publisher

外部发布本身没有断链：`external_algorithm_publish` 的唯一 background owner 会定期恢复扫描所有：
- external / ChangLian algorithm；
- successful training status；
- `artifact_verified == true`；

并执行模型资产上传与发布同步。

真实缺口是：Durable Local / Remote Training 在算法版本 CAS commit 成功后没有立即 wake publisher，只能等待恢复扫描间隔。

现在：
- Local `TrainingHandler._finalize_completed_job()` 在版本 attach / idempotent recovery 成功后调用现有 `request_external_auto_publish_if_enabled()`；
- Remote `RemoteExecutionTransportService._commit_training_result()` 在新版本 attach 成功后、以及同 task/version 幂等恢复时调用同一 helper；
- helper 仍只负责 marker + wake，不拥有第二套发布实现；
- helper 失败返回 false，不把已经成功的训练错误降级为失败；30 秒恢复扫描仍是 durable fallback；
- Remote 已上传的 verified model artifacts 与 Local 后续 model artifact scanner 继续由既有 ModelArtifact owner 管理。

关键提交：
- `04da021ce82d5f257750b8f624e0dba0eec087d7` — `fix: wake external publisher after durable training commit`

### 4. CLOSED：训练核心不再被 external publish 重依赖污染

上述即时 wake 初版把 `external_publish_request` 顶层 import 进 `training_tasks.py`，导致 training core 的轻量 JPEG/cache workflow 间接加载 `model_artifacts -> pydantic`，Ubuntu/Windows 均真实失败。

没有通过给轻量 workflow 额外安装 pydantic 来掩盖依赖污染。

当前修复：
- `training_tasks.py` 顶层保持轻量；
- 新增内部 lazy delegate `_request_external_publish_after_training()`；
- 只有训练正式完成、算法版本已提交之后才加载 external publish helper；
- 本地 recovery integration test 仍能 monkeypatch wrapper 验证调用次数 / algorithm_id / version_id；
- Ubuntu + Windows `jpeg-cache-integrity` 均重新 completed success。

关键提交：
- `fcc8a3a75d9f6c94555de120ae08dc190849ee5c` — `fix: keep training core publish wake lightweight`

### 5. 当前验证边界与下一步

代码 cutoff `fcc8a3a7`：**63/63 checks success**，包括本轮真实暴露过的：
- RK3578 control-plane / conversion contracts；
- remote training contracts；
- Ubuntu / Windows JPEG-cache integrity；
- Real Chrome；
- API / unit / recovery / transport contracts。

仍未宣称真实环境 VERIFIED：
- Linux/NVIDIA GPU 真实训练；
- 正式 OSS；
- 新畅联生产接口真实版本/权重创建；
- RK3568/RK3578 实板转换与推理。

下一步按既定主流程继续，不重构已 CLOSED 模块：
1. 批量图片上传 1k/10k/20k 与 partial failure / resume / UI truth；
2. ZIP 10k/20k 与服务端 progress / selected-tree / annotation parse；
3. confirmed_empty / 人工标注；
4. AI Candidate Review / Commit；
5. 数据清洗与标签统一；
6. 真实 OSS / 新畅联 / Linux GPU / RKNN 实板现场验收。

原则继续是：**查真实 bug -> 修最小根因 -> 前端/后端/Worker/Durable truth 一致 -> 永久测试。**


## 2026-09-28 标签保存 page-scoped 主流程收口 / Browser 红灯关闭 / 代码 cutoff 59/59 全绿（最新）

- 本节已验证代码 cutoff：`5954a7919608930aff5472206d492a277fa9cd54`（`test: lock nonblocking scoped refresh contracts`）。
- `VERSION.txt = 42.24.0`，未修改。
- 该代码 cutoff 的 GitHub check 真相：**59 total / 59 success / 0 failure / 0 queued / 0 in_progress**。
- `Frontend Runtime Stabilization / frontend`：completed success。
- `Frontend Runtime Stabilization / browser-navigation`：completed success。
- 本节之后的文档提交会产生新的 HEAD 和新一轮 CI；因此接手时仍必须重新读取远端真实 HEAD / VERSION / checks，不能把本节 cutoff 当成未来最新 HEAD。
- 本轮没有 merge main、tag、release、force push，没有删除/放宽测试，也没有恢复 retired owner。

### 1. CLOSED：标签管理编辑保存后 Modal 不关闭

真实根因不是 5 秒 timeout 太短，而是 `window.saveLabel414` 在标签 PUT/POST 已成功后，仍同步：

`await refreshLabels414(true) -> closeModal()`

其中 `/api/v54/projects/{project_id}/label-schema` 是标签使用统计/管理页派生 truth；它慢时会把已经成功的保存操作和 Modal 关闭一起拖住。

当前正确语义已收口为：

`mutation API success -> authoritative label items -> patch label truth -> close modal -> page-local render -> background usage refresh`

具体：
- PUT 原本已返回 canonical `items`；POST 标签创建现在也统一返回 canonical `items`。
- `applyLabelMutation414(result, classId)` 只用服务端返回的 canonical label items 更新 `state.labels`，并在 usage 已加载时按 class_id patch 对应 identity 字段。
- 只有服务端 mutation 成功且返回可用 authoritative target 时才关闭 Modal。
- API 400/409/500 或 mutation truth 不完整时，Modal 保持打开并显示真实错误。
- `refreshLabels414(true)` 改为 Modal 关闭后的后台 usage refresh；它失败只提示“标签已保存，但使用统计刷新失败”，不会把成功保存伪装成失败。
- create/edit 仍然 page-scoped，**没有重新加载完整 material pool**。

永久 Browser 合同已经加强：测试会主动卡住 `/api/v54/.../label-schema` usage refresh；编辑保存仍必须先关闭 Modal、更新标签行，然后测试才释放 usage 请求。因此不是加 timeout 或放宽测试。

关键提交：
- `f73b0aaaea580afeda257930529699d1104d5311` — `fix: make label save truth page-scoped`
- `5954a7919608930aff5472206d492a277fa9cd54` — `test: lock nonblocking scoped refresh contracts`

### 2. CLOSED：Source Import terminal scoped refresh 串行阻塞

同一轮 Browser 还暴露出 source-import terminal completion 偶发拿不到 paged Material refresh。

真实代码原来串行：

`await refreshLabels414(false) -> await reloadMaterialPage61()`

标签 schema 请求慢/失败会延迟甚至阻断当前数据集的 paged material refresh。

现在 terminal owner `window.refreshSourceImportTasksV36` 保持唯一 PollRegistry 生命周期，并只启动两个局部 refresh：
- `refreshLabels414(false)`
- 当前仍在“数据集”页面时的 `reloadMaterialPage61()`

两者通过 `Promise.allSettled` 并发、互不阻塞；仍禁止 broad `loadRelated()` / full project reload。

永久 source contract 明确锁定：
- PollRegistry owner 不变；
- 只刷新 labels + current paged materials；
- 两个 scoped refresh 不允许重新串行 await；
- 不恢复完整项目/完整素材池刷新。

### 3. CLOSED：标签统一跨 UI scope bridge 与旧 source guard

并发到达的 `b9522d961ee0dbde2d832aac51a8f0aac94cbb32` 已将标签统一进度所需的 canonical helper 显式桥接到 `window`：
- `window.armImportRemap414`
- `window.importRemapProgress414`
- `window.renderLabelRemapBanner414`
- `window.drawLabel414`

本轮没有回退该修复。旧 frontend source guard 已升级为锁定新的唯一公开 bridge，而不是要求旧 lexical 直调。因此 Candidate/Annotation/ZIP/Training owner 均未新增第二套。

### 4. 当前真正生效的 owner / truth

- 标签管理浏览器 owner：`renderLabelManagement414` + `window.saveLabel414`。
- 标签 mutation 后的 identity truth：POST/PUT 返回的 canonical `items`。
- 标签 usage/statistics：`/api/v54/projects/{project_id}/label-schema`，属于保存后的派生 refresh，不再控制保存成功与否。
- Source Import terminal lifecycle：`window.refreshSourceImportTasksV36` + PollRegistry key `source-import-v36`。
- 当前 Material 列表：v61 paged material owner；终态只 refresh 当前页域。
- 历史标签统一：Durable Material Batch `REMAP_ANNOTATION_LABELS` owner，跨页面恢复继续读取 durable task truth。

### 5. CI / 验证边界

代码 cutoff `5954a7919608930aff5472206d492a277fa9cd54`：
- **59/59 checks success**；
- Frontend unit 全通过；
- Real Chrome `browser-navigation` 全通过；
- Label Normalization backend/frontend/source guards 全通过；
- 没有 queued / in_progress / completed failure。

这证明 GitHub Actions 所覆盖的代码、API、frontend contracts、Real Chrome regression 已通过。

仍未宣称真实环境 VERIFIED：
- Linux/NVIDIA GPU 真实训练；
- 正式 OSS；
- 新畅联生产接口；
- Rockchip RK3568/RK3578 实板转换/推理。

没有现场证据时继续标记 OPEN。

### 6. 下一步

当前 Browser blocker 已关闭。接下来按既定 P0 顺序继续**主流程准确性审计，不重构已 CLOSED 模块**：

1. 训练创建唯一 Durable owner；
2. submit-time Ground Truth / Snapshot / label contract / base checkpoint freeze；
3. `redact_excluded_objects_v2_preserve_selected` 默认与 v1 legacy replay；
4. 迭代算法上一成功版本标签继承 + 用户显式选择新标签；
5. Local / Remote frozen truth 一致；
6. training success/failure durable truth；
7. 训练成功后的新畅联版本/原始权重发布，以及转换后追加权重；
8. 再审批量上传、ZIP 1k/10k/20k、confirmed_empty、人工标注、AI Review、清洗、标签统一、转换发布。

原则仍是：**查真实 bug -> 修最小根因 -> 前后端/Worker/Durable truth 一致 -> 永久测试。**



## 2026-09-28 当前真实接管点：AI 标注闭环 / 训练标签投影 / CI 仅剩 1 个 Browser 红灯（最高优先级）

- 本节代码状态 cutoff：`ce383fcc1af6ee5420860a42e65181a594545c5e`。
- `VERSION.txt = 42.24.0`，未修改。
- 该代码 cutoff 的 GitHub check 真相：**58 total / 57 success / 1 failure / 0 queued / 0 in_progress**。
- 唯一失败 check：`Frontend Runtime Stabilization / browser-navigation`，job `108840375284`。
- 本节文档提交会把分支 HEAD 再向前推进；新会话第一步仍必须重新读取远端真实 HEAD / VERSION / 最近 commits / 当前 Actions，不能把上述 cutoff 当成最新 HEAD。
- 继续遵守：不 merge main、不 tag、不 release、不 force push、不删除或放宽测试、不恢复退役 owner、不写死 Windows 路径。

### 1. 已完成：新畅联同步与 ZIP 导入性能 / 进度单一真相源

从 `13b4180c` 到 `e9bc23f6` 已完成：

- 新畅联 Manual / Auto sync 收口到单一 operation truth。
- 外部分析方式列表支持 `analysis_list_all()` 一次读取 summary index，能证明 product ownership 时消除 product→analyses N+1；不能证明时回退原有 per-product list。
- **训练资格真相仍以每个 analysis 的 detail/getInfo 为准**，即 `status == 1 && analysisType == 1`；listAll 只做索引优化，不能覆盖 authoritative detail。
- ZIP 选择性导入不再“先全量 extract 再复制 selected tree”，只写用户选择的 image member，同时保留 annotation/config member，减少一次完整磁盘写放大。
- ZIP merge/verify/scan/extract/annotation/db-commit 的展示进度收口为服务端 `zip_display_progress`；真实 bytes / entries / counters / ETA 从服务端发布。
- 浏览器侧旧固定百分比估算器已退役为历史兼容，当前 job 优先读取服务端 canonical projection。
- VERIFY 与 SCAN 已拆开，避免“验证/扫描”阶段进度含义混在一起。

关键提交：
- `13b4180c` — unify external sync operation truth
- `a13af3b8` — remove external analysis summary N+1
- `2724e0f6` — eliminate duplicate ZIP selected-tree copy
- `161f6104` — server-owned ZIP phase progress
- `a20a28b5` — retire browser ZIP progress estimators
- `e9bc23f6` — separate ZIP verify and scan progress truth

### 2. 已完成：AI 标注 canonical owner、模型配置冻结与显式标签选择

当前 AI 标注正式流程仍是：

`AI inference -> CandidateStore -> AWAITING_CONFIRMATION -> 人工审核/编辑/接受/拒绝 -> Commit -> AnnotationRepository Ground Truth`

本轮进一步收口：

- v60 创建任务与 Material Batch 共用 worker-safe `platform_core.annotation_runtime` owner。
- 模型配置在 submit-time 冻结：`model_config_id / model_name / provider / config revision / secret_ref` 等任务输入持久化；**secret value 不进入 request.json**，Worker 执行时才按 secret reference 解析。
- 普通用户只从“模型配置”选择正式视觉模型；不再暴露临时 endpoint/provider 执行入口。
- AI 标签必须由用户**显式填写/选择当前有效 canonical label code**；中文名、alias、历史 alias、参考图片都不能自动替用户决定标签。
- 参考图片只作为视觉 example，不能读取其 bbox 后自动扩张本次 labels。
- AI Review commit 关闭 cancellation gap：正式 Ground Truth 写入后，commit journal catch-up 不再被刚到达的 cancel 截断，避免“GT 已写但 journal 未记”的半提交。
- AI Review 正式写入携带 `expected_version`，通过 AnnotationRepository CAS 防止审核提交覆盖并发人工标注修改。
- CandidateStore / formal AnnotationRepository 继续是两个明确 durable owner，不新增第二套 Ground Truth 存储。

关键提交：
- `8f521207` — freeze canonical AI annotation model configuration
- `5893e697` — require explicit AI annotation labels
- `07db5297` — lock AI review and explicit training labels
- `3de7e799` — close AI review commit cancellation gap
- `4a340260` — fence AI review against concurrent annotation edits
- `ce383fcc` — align AI recovery guard with journal catch-up

### 3. 已完成：训练“未选标签对象”投影升级为 v2，避免误伤已选目标

此前训练允许同一张图片继续参与，但本次未选择的 label 不进入本次算法类别。为避免未选对象仍作为正样本泄漏，训练 bundle 会对 excluded object 做像素 redaction。

本轮发现一个准确性边界：若“未选标签的大框”覆盖“已选标签的小框”，v1 直接涂抹大框会把已选目标像素也抹掉，但 YOLO positive label 仍保留，形成“有标签、没目标像素”的矛盾训练真相。

当前已升级：

- canonical policy：`redact_excluded_objects_v2_preserve_selected`。
- 先 redaction 未选对象，再从原图恢复所有 selected positive rectangle 的像素。
- 因此未选择的标签不会被本次训练知晓，同时尽量不破坏已选择类别的正样本视觉证据。
- 历史 `redact_excluded_objects_v1` 仍可 replay，不能破坏旧 frozen task。
- projection digest / manifest / source guard 已同步锁定 v2 与 legacy v1 compatibility。

关键提交：
- `e41ce7bf` — preserve selected targets during label redaction
- `90960c85` — lock redaction v2 and legacy replay

### 4. 前一批 CI 红灯已大幅清空

在 `161f6104` 后处理过的真实问题/合同包括：

- 旧 training stop path 的 retired queue lock / training runtime 合同。
- External Algorithm SQL unchanged sync 不应因 sync metadata 改变而 bump master-data revision。
- Training bundle cache publication 必须保持“算法版本 attach 完成后再 publish verified”语义。
- ZIP progress/source guards、external publish/platform guards、remote training guards 等历史 source literal 已与 canonical owner 对齐。
- 这些工作已经反映在当前 cutoff：**57/58 checks success**，不再是上一轮的 13 个 completed failures。

不要重新修已经消失的旧红灯；新会话必须以当前 live check-runs 为准。

### 5. 当前唯一 OPEN：标签管理“编辑标签”保存后 Modal 未关闭

真实失败日志：

- Workflow/job：`Frontend Runtime Stabilization / browser-navigation`，job `108840375284`。
- Playwright：**76 tests -> 75 passed / 1 failed**。
- 失败 case：
  `tests/browser/material-workflows.spec.mjs:518`
  `label management create and edit stay page-scoped without loading the full material pool`
- 失败断言位置约 line 577：
  点击“编辑标签 -> 保存”后，`getByRole('dialog', { name: '编辑标签' })` 在 5 秒内仍 visible。
- 该 case 的目的还包括：标签管理 create/edit 必须 page-scoped，不能为了保存标签重新加载 full material pool。

下一会话处理原则：

1. **先 focused reproduce / 读真实 network + browser state**，确认保存 API 是否成功、是否 4xx/409、是否成功但 UI 没 close、是否 authoritative refresh 卡住。
2. 不要先把 timeout 从 5s 调大。
3. 不要为了关 modal 恢复 full material mode / 全量素材 refresh。
4. 保存成功后应关闭 modal，并只 patch/refresh 标签管理所需的小范围 truth。
5. 保存失败必须留在 modal 并显示真实 error，不能“假关闭”。
6. 修完后先跑该 focused browser case，再跑 `browser-navigation`，最后重新看当前 HEAD 的全部 check-runs。

### 6. 下一会话优先级

P0-1：关闭上面的唯一 browser 红灯，保证标签管理 page-scoped create/edit 主流程稳定。

P0-2：重新确认最新 HEAD 所有 completed checks；只有当前 HEAD 全部 success 才能写“CI 全绿”。

P0-3：做一轮主流程回归审计，重点不是重构，而是防止近期 AI/标签投影改动破坏：
- 批量上传 / ZIP 导入；
- 无目标/confirmed_empty；
- 手工标注；
- AI Candidate review + commit；
- 数据清洗；
- 训练创建、输入冻结、迭代标签继承、显式标签选择；
- External ChangLian 同步/发布。

P1：在 CI 稳定后再做真实环境验收：Linux/NVIDIA GPU、真实 OSS、新畅联生产接口、Rockchip 转换/实板。没有现场证据不得写成 VERIFIED。

### 7. 不得破坏的长期产品合同

- `VERSION.txt` 必须保持 `42.24.0`。
- 训练创建唯一 Durable owner；Local/Remote 必须使用 frozen Ground Truth/Snapshot/base checkpoint/label contract。
- 用户决定标签；导入和 AI 都不得自动映射/自动替用户选 canonical label。
- `confirmed_empty` 是正式负样本。
- AI 不能直接写正式标注；必须 Candidate -> 人工确认 -> Commit。
- AnnotationRepository / CandidateStore / ZIP / TrainingSubmit / PollRegistry 不新增第二 owner。
- 新畅联训练资格必须实时 authoritative detail 验证。
- 外部删除 -> 本地同步删除（包括训练成果），不得仅显示“已下架”。
- 前端 progress 不自造假百分比；优先服务端 durable truth。
- queued / in_progress 不算 success；历史 HEAD 的绿灯不能替代当前 HEAD。


## 2026-09-28 训练 Progress 单一真相源 / Bootstrap Algorithm Revision 收口（最新）

- 本节开发起点真实 HEAD：`4dbf804e7bd27d8c9086dc130e781ea0ed3b18fe`。
- 本节写文档前真实代码 HEAD：`c2cdb926f6d9e298d03cfef78626100da507f5b5`。
- `VERSION.txt = 42.24.0`，未修改。
- 最新 HEAD 共有 **114 个 check，114 个全部 queued，0 completed**。因此当前只能确认代码/合同已提交，**绝不能写成 CI 已通过**。
- 本轮未 merge main、未 tag、未 release、未 force push，也没有删除或放宽训练准确性/标签/快照/泄漏测试。

### 1. P0：训练 Progress 已从多套真相收口为一个服务端展示投影

当前根因已经重新从真实代码确认：

- Worker `train_worker.py` 持有真实 epoch / batch / elapsed / ETA / throughput；
- Durable Task 持有 QUEUED / WAITING_RESOURCE / TRAINING / EVALUATING / FINALIZING / terminal 生命周期；
- 旧 HTTP `enrich_job_runtime()` 每次 GET 又扫 log、`_infer_epoch_from_log()`、重新计算 percent / elapsed / ETA；
- SSE 原来只发 Durable Task；
- Browser stream 原来又从 `current_item` 字符串解析 epoch/batch；
- HTTP refresh 会整批覆盖 SSE state。

这会导致同一训练同时被多套 owner 计算，出现百分比、耗时和 ETA 来回跳。

当前新增 canonical：

`training_display_progress`

字段包括：

- `revision`
- `updated_at`
- `status`
- `phase`
- `phase_progress`
- `overall_progress`
- `current_epoch / total_epochs`
- `current_batch / total_batches`
- `elapsed_seconds / eta_seconds`
- `throughput`
- `message`
- `telemetry_source`

所有权规则：

- Worker telemetry 只负责真实训练 epoch/batch/timing/throughput；
- Durable Task 只负责 lifecycle/status/phase/resource；
- 服务端只在 `platform_core/training_job_projection.py` 合并一次；
- HTTP 与 SSE 均发布同一 projection；
- live Durable job 禁止再走 log inference；
- `_infer_epoch_from_log()` 仅保留 historical pre-Durable compatibility/recovery；
- 训练 epoch 已完成但 Durable 尚在 evaluation/finalization 时，100% 保留给 terminal success；
- 不再让浏览器通过 `current_item` 猜 epoch/batch。

另外修了一个自查出的边界：

Durable heartbeat 可能比最新 worker `job.json` 落后一个心跳窗口，所以 HTTP 在 lifecycle overlay 之前会冻结 `worker_progress_truth`，展示投影明确从冻结的 Worker telemetry 读取训练数据，防止旧 heartbeat 覆盖刚写入的 batch 进度。

提交：

- `28410c1d` — canonical training display projection；
- `7ec5b3cb` — lifecycle overlay 前冻结 Worker telemetry；
- `9473b2de` — 对齐永久测试/source guard。

永久合同：

- HTTP refresh 用 display revision 拒绝覆盖更晚的 SSE；
- SSE 也拒绝旧 revision；
- `trainingProgressView()` 优先读取 canonical display；
- live Durable branch 中 source guard 禁止 `_job_log_text()` / `_infer_epoch_from_log()`；
- browser stream source guard 禁止重新出现 `applyProgressCounters` 字符串解析。

### 2. 已读取 completed failure 的真实日志，并修复失效 fixture/guard

上一批 completed failure 不是统一一种原因，已经逐个读真实 job log：

1. `Remote Training Runtime`
   - `tests/api/test_training_request.py` 使用 `hashlib` 但测试文件漏 import；
   - 修复测试 import，不改生产合同。

2. `External Algorithm Platform`
   - 旧 source guard 仍要求 compatibility `/api/projects/.../train/start` 自己再做一套 external refresh / local gate；
   - 当前正确架构是 compatibility URL 只委托 canonical v12 Durable owner；
   - 测试已改为：compatibility route 必须只 delegate，不能重新拥有第二套 gate；v12 + canonical enqueue 继续强制实时 external truth gate。

3. Browser `training-label-selector`
   - 旧 fixture 仍假设首次训练新标签默认勾选；
   - 当前产品合同是：首次训练/new labels 默认全部不选，用户必须显式勾选；
   - 测试改为显式勾 fire，smoke 保持未选；重新打开未形成真实版本的首训弹窗仍默认不选。

4. Browser `material-workflows`
   - 旧断言仍锁 `openBatch414`；
   - 当前 canonical upload runtime 使用 `openRecentUploadBatch414("ready")`，只作用于本次上传素材；
   - 测试已绑定 canonical owner，不回退旧全局批量入口。

这些修改不是为了放宽测试，而是把已经过时、要求多 owner / 自动选标签 / 旧入口的 fixture 改成当前产品合同。

### 3. P0：Bootstrap stale algorithm cache 已改为 SQL revision 驱动

现场问题：

新畅联同步已经把算法写入 `AlgorithmSqlStore`，当前算法 API 能看到；
但 F5 后 `/api/v53/bootstrap/snapshot` 仍返回进程启动时的旧 `algorithms`；
随后 AlgorithmListRuntime 再请求 v12 算法 API，新算法才“过一会又出现”。

真实根因：

`_v53_snapshot_with_live_jobs()` 以前只 overlay `jobs`，没有 overlay `algorithms`。

当前修复：

- `AlgorithmSqlStore` schema 升到 **v4**（这不是产品 VERSION）；
- 增加持久 `algorithm_revision`；
- 每一个成功的真实算法图写事务只 bump 一次：
  - create / patch / delete algorithm；
  - attach / patch / rollback / delete version；
  - version operation；
  - external sync；
  - full replace；
- external sync 如果全部 unchanged，不 bump revision；
- `platform_core.algorithms.algorithm_store_revision()` 成为统一 revision reader；
- Bootstrap snapshot 保存 `algorithm_revision`；
- snapshot 请求时：
  - cached revision == SQL revision → 继续走缓存；
  - revision 不一致 → **只 reload algorithms overlay**；
  - 不重跑材料、标注、模型配置、完整 bootstrap；
- 并发读写使用前后 revision probe；若连续写导致无法取得稳定窗口，不会把潜在旧 rows 标成最新 revision；
- 全局 bootstrap cache 只允许发布与当前 SQL revision 一致、且不倒退的 algorithm overlay。

提交：

- `d5f69ac9` — SQL revision + Bootstrap algorithm overlay + 同步按钮 selector；
- `c2cdb926` — 并发写期间禁止错误发布 falsely-fresh revision。

永久测试已覆盖：

- read-only 查询不 bump revision；
- create / patch / attach version revision 单调递增；
- external unchanged sync 不 bump；
- ready Bootstrap 缓存旧算法后，新建算法，下一次 snapshot 立即出现；
- Bootstrap algorithm invalidation 不允许通过重新调用完整 `_v53_build_snapshot()` 解决。

### 4. 算法列表“同步畅联云”按钮 selector 明确 bug 已修

AlgorithmListRuntime 实际按钮：

`data-algorithm-sync`

旧 `syncNow()` 却找：

`data-external-list-sync`

所以请求可能发出，但算法列表按钮不会 disabled / 变成“正在同步…”。

现在 `external-algorithm-platform.js` 已统一绑定：

`[data-algorithm-sync]`

并增加 frontend source contract，禁止旧 selector 重新出现。

### 5. 当前 CI 真相

文档写入前 HEAD：`c2cdb926f6d9e298d03cfef78626100da507f5b5`。

GitHub 当前对该 HEAD 返回：

- check total：114；
- queued：114；
- in_progress：0；
- completed：0；
- success：0；
- failure：0。

这表示 **runner backlog / 排队**，不是 success。

后续 Agent 必须继续：

- 一旦出现 completed failure，读取该 run 的真实 job log；
- 不能根据历史 failure 继续猜；
- 不能为了绿灯删除/放宽测试。

### 6. 下一步继续顺序

当前继续优先级：

1. **新畅联 Sync Operation 单一 owner**
   - Manual / Auto 共用 operation；
   - operation_id / trigger_source / started_at / phase / processed/total / errors / result；
   - 用户重复点同步应打开/读取当前 operation，不创建第二个；
   - 开始减少 product → analyses → detail 的 N+1 外部请求。

2. **ZIP Import 真实 phase/counter/ETA + 性能**
   - UPLOAD / MERGE / VERIFY / EXTRACT / SCAN / ANNOTATION_PARSE / DB_COMMIT；
   - bounded parallel readers + single batched DB writer；
   - 排查重复完整 I/O。

3. **AI 标注 canonical owner**
   - 普通用户统一从模型配置选择；
   - task submit 冻结 model_config_id / model_name / provider / config revision；
   - 退役旧 renderer。

本轮原则仍然是：

**唯一 owner → 持久 revision → fail-closed → 删除旧推断/旧 selector → 永久测试。**

## 2026-09-28 训练基础权重冻结 / 本地远程版本原子提交闭环（最新）

- 本节写入前真实代码 HEAD：`a384675928d9874d4c92c7abb18332eea022ec32`。
- `VERSION.txt = 42.24.0`，未修改。
- 当前最近 100 个分支 GitHub Actions 仍全部为 **queued**；该 HEAD 的 `Remote Training Runtime`、`Training Input Integrity` 等尚无 completed 结果，因此**不能宣称当前 HEAD 全绿**。
- 本轮继续遵守：不 merge main、不 tag、不 release、不 force push、不删除测试、不为 CI 放宽训练准确性/数据血缘规则。

### 1. 训练基础模型现在和标签/Snapshot 一样在 submit-time 冻结

此前标签合同已经 server-authoritative 冻结，但 local worker / Remote Prepare 在真正执行时仍会重新读取算法当前版本，再选择“当时最新”的基础权重。

这会产生严重错位：

- 任务创建时继承 v3 的 label schema；
- 排队期间算法产生 v4；
- worker 启动时却重新选 v4 权重；
- 最终可能出现 v3 schema + v4 checkpoint 的类别错位。

当前已统一冻结完整 base model contract：

- `base_model_contract_schema_version = 1`
- `framework`
- `base_training_mode`
- `base_version_id / base_version_name`
- `base_model_kind`
- `base_model_reference`
- `base_model_sha256`
- `base_model_size_bytes`
- `base_selection_reason`

规则：

- 迭代训练：submit-time 冻结当前 verified version 的确切 checkpoint path/SHA256/size；
- 首训：冻结 `mother_model_init` 和精确 mother-model reference；
- 排队后新增版本不能改变本任务 base；
- checkpoint 文件丢失、size/SHA 改变、framework/suffix 不匹配均 fail-closed；
- 历史 pre-contract task 才保留兼容重选逻辑。

Local 与 Remote Prepare 均调用同一 `resolve_frozen_training_base(payload)`。

相关提交：

- `575e3cbb`：submit-time 冻结 base identity；
- `19dcab3a`：local worker 使用 frozen base；
- `38c487ff`：queued payload/job 持久化 base identity；
- `befbe198`：Remote Prepare 使用 frozen base；
- `7e3a2fd2`：versioned base contract；
- `c8a23009` / `1b73cc79`：永久测试及真实 continue-training fixture。

`input_freeze_id` 包含完整 label contract，因此不同 base SHA 的任务即使 dataset `snapshot_id` 相同，`input_freeze_id` 也不同；永久测试：`test_input_freeze_identity_changes_when_frozen_base_model_changes`。

### 2. Durable Paddle 假能力已 fail-closed

审计确认：

- 生产 `TrainingHandler.run()` 只真正支持 Ultralytics；
- 当前 Durable bundle 是 YOLO data.yaml；
- 历史 `paddle_worker.py` 需要独立 COCO dataset/train-json/val-json/PaddleDetection config；
- 但 production worker 曾广播 `training.paddle`，会造成“创建成功、执行阶段才失败”的假能力。

当前：

- v12 Durable Training 在算法/素材 IO 之前拒绝 `framework != ultralytics`，直接 409；
- production worker capability 仅广播 `training.ultralytics`；
- `paddle_worker.py` 保留，不删除，但在真正建立同一套 Durable COCO Snapshot / completion contract 前，不允许主流程宣称 Paddle 可训练。

提交：`82b5105d`、`06e714d9`、`4d11c59f`、`5921f8be`、`3830f86b`。

### 3. 成功算法版本从诞生时就带完整 frozen label lineage

此前 local `base.TrainingHandler` 先 `attach_version()`，随后 LabelContract handler 再二次 patch label schema，存在“版本已成功落库、标签合同尚未补齐”的 crash window。

当前 local finalization 在第一次正式创建版本时就原子携带：

- `label_schema`
- `label_codes`
- 完整 `label_contract`

来源严格为：

- `snapshot.json.label_schema`
- `input-freeze.json.label_contract`

不重新读当前项目 catalog，不信任前端请求重算。

`_persist_version_contract()` 只作为恢复/兼容 backfill，并且：

- 保留完整 frozen base reference/SHA/size 等 lineage；
- 改为 `update_algorithm_version(algorithm_id, version_id, patch)` 的目标版本事务 patch；
- 禁止再用 `save_algorithms(path, algorithms)` 全量替换算法图，避免并发 attach 被旧 graph 覆盖。

提交：

- `d9bc1432`：版本初次 attach 即写 frozen label contract；
- `27a851dd`：原子 lineage 回归；
- `ab00308a` / `04b9c030`：backfill 保留完整 frozen lineage；
- `4e6a10a8` / `8d433c14`：backfill 只 patch 目标版本，CI 禁止全图覆盖。

### 4. Remote Agent 成功版本现在与本机保存同一份标签血缘

此前 Remote Prepare 虽然复用 frozen Snapshot，但 `remote_execution.training` 没有携带 label lineage；远程结果 commit 创建算法版本时也没有 `label_schema / label_contract`。

当前：

1. Remote Prepare 把控制端 frozen `label_schema / label_codes / label_contract` 放入 execution contract；
2. Agent 不拥有/修改标签决策；
3. Remote commit 再次校验：
   - execution label schema vs control-plane snapshot；
   - label_contract.effective_label_codes vs frozen schema；
4. 任一不一致直接 409；
5. 远程成功版本与本机一样原子保存完整 frozen label lineage。

提交：

- `01f97771`：remote execution contract 携带 frozen lineage；
- `3396af69`：remote version commit 持久化 frozen lineage；
- `d0934f47` / `b67c5549`：Prepare/Result 永久测试；
- `14336166`：Remote Training CI guard。

### 5. 本机/远程迭代版本提交现在有 stale-base fence

已先补应用层规则：

- 同 task_id 已有版本 → crash recovery 幂等复用，不重复 attach；
- 当前版本已从 frozen base v1 变成 v2 → 基于 v1 的旧任务结果不能晋升为新的 current version；
- 首训任务创建后若算法已经产生第一个版本 → 旧首训不能覆盖它。

提交：

- `4c18a2a3`：local stale-base / same-task recovery fence；
- `acd1aae2`：stale、首训竞争、同 task 恢复测试；
- `5f522076`：CI 永久 guard。

随后继续发现 check-then-attach 仍有 TOCTOU：

两个任务都基于 v1，同时进入 finalization 时可能都在 v1 尚未变化前通过应用层检查。

当前已把真正权威 fence 下沉到 `AlgorithmSqlStore`：

`attach_version_if_current(..., expected_current_version_id=...)`

在同一个 SQLite `BEGIN IMMEDIATE` 事务内：

1. 先按 `training_job_id` 查同 task 幂等版本；
2. 再比较 frozen base/current；
3. 首训要求无 current 且版本表为空；
4. legacy pointer 为空时，迭代只允许 frozen base 仍实际存在；
5. 插入版本；
6. 更新 `current_version_id`；
7. commit。

因此两个同时基于 v1 的训练，只能有一个成功晋升；后一个在事务内看到 current 已变化并报 `ALGORITHM_VERSION_CONFLICT`。

Local / Remote 均使用该 CAS owner；Remote 转成 `REMOTE_TRAINING_BASE_VERSION_STALE`，Local 显式转成 `TRAINING_BASE_VERSION_STALE`。

相关提交：

- `2f622f46`：AlgorithmSqlStore 原子 compare-and-attach；
- `5f546e2c`：公开训练版本 CAS wrapper；
- `5c900854`：local finalization 使用 CAS；
- `45ef07de`：remote commit 使用 CAS；
- `d5c71c52`：真实双线程并发 CAS、同 task 幂等、legacy 首训冲突测试；
- `e8a2a506`：现有 Remote Training Runtime 触发/compile/pytest 覆盖 SQL CAS owner；
- `2880bcc9` / `26bc55a6`：Local race 错误语义与格式收尾；
- `a3846759`：Remote commit 测试重新绑定真实 CAS owner，避免 monkeypatch 旧 owner 形成假保护。

### 6. 当前下一步

1. 每次继续前重新读取远端 HEAD；
2. 当前 Actions 仍是 runner backlog，必须等 completed 后读取真实结果；
3. 任何 completed failure 先读 job log，再修真实错误，禁止放宽 production contract；
4. 当前训练 P0 静态审计已重点收口：
   - 单 Durable creation owner；
   - frozen Ground Truth / Snapshot；
   - explicit new-label selection；
   - excluded-object redaction；
   - canonical/training class namespace；
   - frozen base checkpoint；
   - local/remote label lineage；
   - unsupported Paddle fail-fast；
   - local/remote stale-base CAS；
5. 下一步继续审训练主链剩余高风险：任务创建幂等键、成功/失败状态真相、资源 AUTO 决策与实际 runtime 一致性、训练完成后的外部发布链；随后再转批量素材导入/空素材。



## 2026-09-28 训练创建单 Owner / 标签选择前后端一致性补充（最新）

- 本节写入前真实代码 HEAD：`254fbb2f0964f52e0f4b5dfaca75a72a229cd0f3`。
- `VERSION.txt = 42.24.0`，未修改。
- 当前 GitHub Actions runner 仍处于明显 backlog：最近 100 个分支 run 全部为 `queued`；该 HEAD 的 `Training Input Integrity`、`Remote Training Runtime`、`Frontend Runtime Stabilization` 均尚未得到 completed 结果。**queued / in_progress 不算通过，因此本轮 P0 仍不得宣称全绿。**
- 本轮继续遵守：不 merge main、不 tag、不 release、不 force push、不删除测试、不为测试放宽生产准确性规则。

### 1. 训练创建现在只有一个 Durable owner

审计发现同一产品曾同时保留：

- `/api/v12/projects/{project_id}/train/start`
- `/api/projects/{project_id}/train/start`
- v12 内部还残留一段不带 `split_mode` 即进入旧 `build_yolo_dataset_v44()` 的同步创建分支。

这会允许 direct POST 绕过 submit-time label freeze / Snapshot / Ground Truth 合同，属于真实 P0。

当前已收口：

- v12 不带 `split_mode` 直接 409，明确要求 Durable Training；
- 现代前端 `training-submit.js` 本来就提交 `split_mode`，主 UI 不受影响；
- 旧无版本 URL 现在只是兼容别名：`return v12_start_train(project_id, payload)`；
- 已物理删除约 29KB 重复旧训练创建实现和 v12 不可达旧同步分支，不保留第二套 owner；
- v42 历史自动迭代写入口已经由现有 `_legacy_iteration_write_disabled()` 禁用，不作为当前生产写入口。

关键提交：

- `39dbcbcf`：v12 旧无 split 路径 fail-closed；
- `de824ef3`：永久 API 测试锁定 legacy bypass 必须失败；
- `58655aed`：CI guard 锁定 Durable-only v12；
- `4d9d3142`：退役重复 legacy training creation owner；
- `ecbf2e1e`：旧 URL 必须委托 Durable owner；
- `9db4aca8`：CI guard 强制单 Durable owner。

### 2. 真实 YOLO E2E 已迁到生产 Durable handler

旧 `tests/e2e/test_real_yolo_training.py` 仍使用无 `split_mode` 的旧同步 job 语义。

当前已改为：

1. v12 提交 `train_labels + split_mode + train_image_ids + test_image_ids`；
2. 返回 202 Durable Task；
3. 测试通过 `resolve_worker_registration(DATA_DIR, {"training"})` 获取实际生产 training handler；
4. Scheduler 执行真实 CPU 训练；
5. 最后同时核对模型产物与 `input-freeze.json` 中冻结的 label schema。

提交：`3914f0c7 test: move real yolo e2e onto durable training owner`。

### 3. 三层 class_id 身份现在真正分离

发现 P0：新增 label 进入 task schema 时曾丢掉 project canonical class identity，只留下连续 training class_id。

当前规则：

`source_class_id != canonical_project_class_id != training class_id`

例如项目：

- fire canonical = 1
- smoke canonical = 7

本轮 YOLO：

- fire training = 0，canonical_project_class_id = 1
- smoke training = 1，canonical_project_class_id = 7

修复 / 测试：

- `176a9f52 fix: preserve canonical class identity in task schema`
- `4962de4a test: lock canonical and training class namespaces`

以后禁止直接把 canonical 1/7 当 YOLO class id，也禁止训练压号时丢失 canonical 溯源。

### 4. 新增类别必须存在正式正样本，负样本 scope 不能制造新类

进一步发现：`confirmed_empty.annotation_scope` 之前也会进入“可新增标签”证据，导致只有某类别负样本、没有任何正 bbox 时，用户仍可能把该类别加入 schema。

当前已调整：

- 新类别必须至少由已选 **effective training pool** 中一个正式 positive bbox 证明；
- `confirmed_empty.annotation_scope` 仍可用于已有/inherited 类别的负样本语义和 dangling-label preflight；
- 但它不能把一个全新类别加入本轮算法。

修复 / 测试：

- `6f91bc19 fix: require positive evidence for newly added labels`
- `ba204cf2 test: block negative-only evidence from adding classes`

### 5. 前端不再替用户自动选择新增标签

前端审计发现三个与服务器新合同不一致的点：

1. 首次训练会默认把全部可选标签自动勾上；
2. 本地 fallback 会把 `annotation_scope` 也展示为“本次素材可新增标签”；
3. 当前项目 catalog 若停用上一版本 inherited label，前端会把它从继承预览删除，而服务器正确语义是继续保留 previous verified schema。

当前统一为：

- 首次训练：新增标签默认 **一个都不自动选择**；
- 迭代训练：previous-version inherited labels 自动保留且不可取消；
- 新增标签永远由用户显式勾选；
- 可新增标签只来自正式 positive bbox，不来自 `confirmed_empty` scope；
- 当前 catalog 只决定“新标签是否可选”，不能静默删除 inherited output identity；
- 前端 active-label admission 与后端一致：`active !== false && status == active`。

提交：

- `6d643531 fix: align client label choices with frozen server schema`
- `d1441323 test: require explicit client-side new-label choice`
- `8f486303 fix: mirror server active-label admission in client`
- `21216f1e test: reject inactive labels in client additions`

大批量路径也已核对：`training_material_picker_api.py::_selection_summary` 的 `label_codes` 来自 `material_labels`（正式 bbox 标签）；负样本 scope 单独存在 `material_annotation_scopes`，因此 10k/20k 服务端摘要不会把负样本 scope 混成新增类别。

### 6. Projection / bundle cache 身份补强

新增永久测试证明：同一源图、同一 label schema，只要 `training_projection_digest` 不同，`snapshot_id` 和 `dataset_revision_id` 必须不同，避免不同 excluded-object redaction 投影命中同一个 bundle cache。

提交：`a7145989 test: bind projection digest to training cache identity`。

### 7. CI guard 已跟随 canonical owner，不保留死代码凑 grep

退役旧训练 owner 后，旧 workflow source guard 中两项会必然假红：

- `runtime_stop_policy="target_only"` 原来查 `app.py`，真实 Durable owner 在 `platform_core/training_tasks.py`；
- external master-data preflight 的精确出现次数从旧重复 owner 的 3 次变成真实单 owner 下 2 次。

当前已正确把 guard 指向生产 owner，没有为了 grep 重新塞死代码：

- `254fbb2f ci: point training guards at canonical durable owner`

同时已静态自检 `Training Input Integrity` 的 16 条固定 source guard：当前 HEAD **16/16 命中**。

### 8. 当前状态 / 下一步

已知旧红灯的 completed-success 证据仍有效：

- `Training Input Integrity` push `36367518722`：SUCCESS；
- `Training Input Integrity` PR `36367522023`：SUCCESS；
- `Remote Training Runtime` PR `36367522000`：SUCCESS。

但这些是本轮 P0 后续代码之前的结果，**不能替代最新 HEAD 验证**。

接手顺序：

1. 每次继续前重新读取远端 HEAD；
2. 优先等 / 读取当前 HEAD 最新 `Training Input Integrity`、`Remote Training Runtime`、`Frontend Runtime Stabilization`；
3. 任何 completed failure 必须先读取真实 job log，再修；
4. 只有当前代码头相关 workflow completed success，才能将本轮迭代标签 P0 标 CLOSED；
5. 之后再按主流程优先级继续：训练整体一致性 → 批量导入/空素材 → 手工标注 → 数据清洗 → 新畅联。



## 2026-09-28 迭代标签 Server-Authoritative 闭环 / 未选目标防错误负监督（最新）

- 本节写入前真实代码 HEAD：`d1807fd4284181b38d8d47df2b67859c4a0b84f8`。
- `VERSION.txt = 42.24.0`，未修改。
- 本轮未 merge main、未 tag、未 release、未 force push；没有新增第二套 Training / Snapshot / Annotation / Picker owner。
- 当前 GitHub Actions runner 存在明显 backlog：本节写入时该 HEAD 的 `Training Input Integrity` push/PR 与 `Remote Training Runtime` PR 仍为 **queued**，因此**当前不能声称全绿**。

### 1. 上一轮两个真实 CI 红灯已经按正确方式 CLOSED

最初交接里的两个 completed failure 都只通过修正旧 fixture/测试合同收口，没有放宽生产规则：

- `Training Input Integrity`
  - 旧 split / snapshot fixture 补齐正式 Ground Truth 与 processed truth；
  - Snapshot 不重复拥有 processing admission，`processing_status` 准入仍归 `build_split_manifest()/resolve_training_selection()`。
- `Remote Training Runtime`
  - 旧 API fixture 不再提交不存在的假素材 ID；
  - continue/supplement 等 fixture 按当前真实 material truth / leakage guard 建数据。

已确认的 completed-success 证据：

- `Training Input Integrity` push run `36367518722`：SUCCESS；
- `Training Input Integrity` PR run `36367522023`：SUCCESS；
- `Remote Training Runtime` PR run `36367522000`：SUCCESS，四个 job 全部 success。

相关 fixture 提交：

- `09be82b1`：split fixture 对齐正式 annotation truth；
- `be3c0db8`：durable training API fixture 使用真实 material truth；
- `f0cf9146`：snapshot fixture 对齐正式 training truth；
- `27fd522d`：processing admission 保持由 split boundary 单一 owner 负责。

### 2. 迭代标签合同现在由服务器在 submit-time 冻结

此前前端已有：

- `inheritedLabelCodes`
- `newLabelCodes`
- `effectiveLabelCodes`
- `train_labels`

但 Durable Training 的 `freeze_training_inputs()` 仍取项目全部 active labels，前后端不一致。

当前已改为：

1. `/api/v12/projects/{project_id}/train/start` 在任务入队前由服务器读取真实算法/版本、真实已选训练素材标注与用户提交的 `train_labels`；
2. 上一 verified/current version 的 frozen `label_schema` 作为 inherited schema；
3. 用户显式选择且确实存在于**服务器最终 effective training pool** 的新标签才允许追加；
4. 固定评测保留图 / `test_image_ids` 中单独出现的标签不能借原始请求绕过，不能扩充训练 schema；
5. 最终 schema 重新压成连续 training class_id `0..N-1`，canonical identity 继续保留；
6. `label_contract`、投影后的正式 GT、最终 schema 一起进入 `input-freeze.json`，并参与 freeze digest；
7. Worker 新任务优先读取 frozen `label_contract`，排队后项目标签/标注变化不能重算本任务 schema；
8. pre-freeze 历史任务才走兼容重算路径。

关键提交：

- `dd753397`：保留迭代 schema 与 excluded-label truth；
- `48054e44`：freeze label projection，并在训练副本物化阶段处理 excluded object；
- `ff53a2f4`：projection evidence 绑定 Snapshot / Dataset Revision identity；
- `2f6a80d0`：submit-time 冻结 server-authoritative label contract；
- `d8c75968` / `fe1a6e3e`：新标签只从真实 training candidates / server-resolved effective split 取证；
- `a37d8a81` / `d1807fd4`：上一 verified schema 的 inherited label 即使后来被项目 catalog 停用，也不会静默删类/重排；只有 inherited code 可作为稳定历史身份继续使用，其他 dangling/停用/未映射 label 仍 fail-closed。

### 3. 未选择的新标签：禁止“删 box + 原图继续训练”的错误负监督

旧 `training_label_tasks.py` 已存在 task projection owner，但旧实现会：

- 删除未选类别 bbox；
- 如果图片只剩未选类别，则直接投影成 `confirmed_empty`；
- 原图目标仍可见，YOLO empty target 会把它当背景监督风险。

当前已收口为现有 owner 内的 `redact_excluded_objects_v1`，没有新建第二套训练 runtime：

- 源 AnnotationRepository 永远不改；
- task projection 冻结 `training_excluded_boxes`；
- 同时冻结 `training_projection_policy` 和 deterministic `training_projection_digest`；
- train / validation 的**任务本地副本**在源 SHA256 校验完成后，把 excluded bbox 对应像素区域做确定性遮除；
- 遮除完成后重新计算 training content SHA256；
- 只有 excluded object 已从 train/validation pixels 移除后，该 task-local image 才允许成为本轮 schema 的空 target；
- independent test/evaluation 图不做像素遮除，只按 frozen effective schema 评分；
- Snapshot / Dataset Revision / bundle manifest 都记录 projection evidence，避免不同标签投影错误命中同一 bundle cache。

这是一种针对标准 Ultralytics YOLO TXT 数据合同的保守兼容方案：当前普通 YOLO detection dataset 没有可直接表达“这个 bbox 区域完全忽略 loss”的标准 TXT ignore-region 合同，所以**不能把可见但未标注的新类别目标留在训练图里**。task-local redaction 不修改源图，不等价宣称为原生 ignore loss。

永久规则已写入：

- `docs/superpowers/specs/2026-09-11-negative-sample-contract.md`
- `.github/workflows/training-input-integrity.yml`

CI source guard 现在明确：

- 必须存在 `redact_excluded_objects_v1`；
- 必须存在 projection digest / materializer redaction；
- 禁止重新出现 `negative_origin="filtered_by_training_labels"` 的旧“可见目标 + empty label”语义。

### 4. 当前永久测试覆盖

已补 / 调整：

- direct POST 不带首训显式标签 → 409；
- direct POST 选择不在已选训练素材中的标签 → 409；
- 有效显式标签 → `input-freeze.json` 只冻结对应 schema；
- test/evaluation-only label 不能成为新训练 label；
- inherited schema + 显式新增 label 连续重编号；
- schema change 保持 `strict_resume=false`、`optimizer_state_resumed=false`，只用上一版本权重初始化；
- 上一版本 inherited label 在项目 catalog 后续停用后仍保持 class identity；
- 混合 selected/unselected bbox 会保留 excluded-box projection evidence；
- 只有 unselected bbox 的图片必须在任务副本中真实遮除对应像素，测试直接读取物化后的 JPEG 像素证明目标区域被移除；
- Snapshot 持久化 redaction origin / policy / digest / excluded count；
- bundle manifest 记录 redaction policy、digest、redacted object count 和变化后的 training content hash。

### 5. 当前真实 CI 状态与下一步

本节写入时最新代码 HEAD `d1807fd4` 的相关新一轮 Actions **仍 queued**，queued / in_progress 不能算 success。

下一接手动作固定：

1. 重新读取远端 HEAD，不能假定仍是 `d1807fd4`；
2. 读取该 HEAD 最新 `Training Input Integrity` 与 `Remote Training Runtime`；
3. 任何 completed failure 必须先读真实 job log，再修真实问题；
4. 两个 workflow completed success 后，才能把本轮标签 P0 标 CLOSED；
5. 然后再继续系统审计：训练 → 批量导入/空素材 → 手工标注 → 清洗 → 新畅联，重点查假成功、状态漂移、N+1/全量扫描、错误负样本、schema 漂移、网络超时重复写、删除不同步和前后端事实不一致。



## 2026-09-28 主流程交接 / CI 红灯与迭代标签合同审计（最新）

- 本节写入前真实分支 HEAD：`c74a747cb4704f5d6e3b7498ac065cb3a5671267`。
- `VERSION.txt = 42.24.0`，未修改。
- 本轮未 merge main、未 tag、未 release、未 force push；未新增第二套 AnnotationRepository / Training runtime / Picker / Label owner。
- 当前主流程优先级仍是：**训练准确性与稳定性 > 批量素材导入 / 空素材 > 手工标注 > 数据清洗 > 新畅联对接**。

### 1. 当前已收口的主流程事实

当前长期分支已经具备：

- 已清洗但未标注素材可作为“训练候选”被用户选择，但不会伪装成 Ground Truth；
- 正式监督训练只接受 `annotated` / `confirmed_empty`；
- `confirmed_empty` 是明确负样本，普通 `unannotated` 绝不能静默导出为空 YOLO 标签；
- `include_empty` 历史兼容参数不能重新绕过 Ground Truth 合同；
- 训练候选、有效监督素材、待标注素材通过 `TrainingSelectionResolution` 分层保存；
- `input-freeze.json` 在任务提交时冻结本轮正式训练真相，排队期间标注/标签变化不能静默篡改已经创建的任务；
- 本机 / 远程训练都复用同一冻结真相，素材真正物化时再次核对 SHA256；
- training class_id 与平台 canonical class_id 分离，训练导出连续 `0..N-1`，并保留 `canonical_project_class_id` 做溯源；
- 手工标注保存通过 AnnotationRepository 现有 `version` 做 optimistic concurrency，stale writer 返回 409，不能静默覆盖别人最新标注；
- 大批量训练素材读取保持 500/批；已清洗待标注素材不会被制造成负样本。

### 2. 当前 CI 真实状态：18 success / 2 completed failure

当前 HEAD 的 20 个主要 GitHub Actions workflow：

- **success = 18**
- **failure = 2**
- queued / in_progress = 0

两个 completed failure 已读取真实 job log，不能把当前 HEAD 宣称为全绿。

#### 2.1 Training Input Integrity — FAILED

Workflow run：`36363187396`

失败 job：

- Ubuntu：`108744311440`
- Windows：`108744311683`

两边是同一类失败：旧 `tests/unit/test_training_splits.py` fixture 仍在制造缺少当前正式 `annotation_state / processing truth` 的旧样本；新的 `build_split_manifest()` 会 fail-closed：

`ValueError: train 集包含未处理素材 ...`

当前失败覆盖包括 split mode、group leakage、confirmed_empty compatibility 等 6 个旧测试。

**接手要求：优先更新测试 fixture / 合同，使其构造真实的正式 GT / 已处理素材；不得为了让旧测试通过而重新放宽生产 Ground Truth 规则。**

#### 2.2 Remote Training Runtime — FAILED

Workflow run：`36363187284`

其中：

- `ultralytics-loader-contract`：SUCCESS
- Ubuntu `preparation-contract`：SUCCESS
- Windows `preparation-contract`：SUCCESS
- `api`：FAILURE（job `108744311377`）

真实日志显示 8 个旧 API 用例与当前提交时训练输入校验不一致，典型包括：

- 直接提交不存在的假素材 ID：`train-a / train-b / test-a`、`one / two / three`，现在正确返回 409 “所选素材不存在”；
- continue-training fixture 中素材没有满足“已清洗候选 / 正式 GT”新合同，正确 fail-closed；
- supplement candidate set 仅两张素材却要求安全拆分 train / validation / test，当前因不可拆分组件数量不足正确 409。

**接手要求同样是修测试数据和期望，不允许通过删除 submit-time preflight、放宽 leakage guard、允许不存在素材等方式追求 CI 绿灯。**

### 3. 用户刚确认的“迭代训练 + 标签选择”产品语义

用户要求后续重点核对并最终实现：

1. 算法已有版本时，新训练属于迭代训练，必须从该算法**当前/上一有效版本**权重继续，而不是重新从母模型开始；
2. 上一版本已有标签/schema 需要继承；
3. 本轮选择训练图片后，图片里出现的“新增标签”由用户显式决定是否加入本轮算法；
4. 用户没有选择某个图片携带的新标签时，**图片本身仍可参与训练**；
5. 但该未选择标签不应成为本轮算法的新增类别，本轮算法不能因为素材里出现它就自动扩充 schema；
6. 系统禁止替用户自动选择、同义词推荐或隐式映射标签。

本轮只做了代码审计，**没有改这部分生产实现**。

### 4. 迭代权重 / 标签继承：当前做到什么程度

#### 已有 / 基本正确

后端基础模型选择：

- `platform_core/algorithms.py::choose_algorithm_iteration_base()`
- `app.py::_v54_iteration_base(..., strict_latest=True)`

当前行为是：算法已有可训练版本后，迭代训练使用 current / verified version；如果该版本不可用，会 fail-closed，**不会静默回退母模型**。

前端训练草稿：

- `static/modules/training-draft.js::trainingInheritanceFromAlgorithm()`
- `static/modules/training-labels.js::resolveClientTrainingLabels()`

当前已经区分：

- `inheritedLabelCodes`：上一版本 schema，前端显示为“继承”，不可作为本轮新增标签取消；
- `newLabelCodes`：本轮已选素材带出的新增标签，用户可勾选 / 不勾选；
- `effectiveLabelCodes = inherited + new selected`；
- schema 变化时前端语义已经是“上一版本权重初始化”，而不是严格 optimizer resume。

`trainingDraftToRequest()` 会把用户本轮新增标签选择提交为：

`train_labels: normalized.newLabelCodes`

#### 仍未闭环 — P0

**Durable Training 后端目前没有真正使用 `payload.train_labels` 来裁剪本轮冻结的 label schema。**

当前：

- `platform_core/training_tasks.py::freeze_training_inputs()`
- 仍直接调用 `_label_schema(project)`
- `_label_schema(project)` 会取项目全部 active labels

因此现在存在前后端不一致：

- 前端让用户选择“本轮新增标签”；
- 请求也提交了 `train_labels`；
- 但后端冻结 Snapshot 时仍可能把项目全部 active labels 放进本轮 `label_schema`。

此外旧 `app.py::build_yolo_dataset_v44()` 的 `train_labels` 主要是**筛选图片**，不是“从参与图片中剔除未选标签的训练框”。

所以用户刚描述的：

> 图片可以继续参与训练，但没有选中的新增标签，本轮算法不应自动知晓 / 扩充为类别

**目前还没有 server-authoritative 闭环。**

### 5. 下一会话实现迭代标签前必须特别注意的技术语义

不要简单地“把未选标签的框从 YOLO txt 删除”就宣布完成。

原因：标准目标检测训练里，如果图片上真实存在某目标，但把它的 box 删除，模型可能把该区域当背景，从而受到负向监督。这与“本轮算法不知道该标签”并不完全等价。

因此下一会话应先基于现有产品语义设计一个**不会污染旧类准确率**的 server-authoritative 合同，再实现。至少要确认：

- inherited schema 必须来自当前 verified version 的 frozen `label_schema`，不能只相信前端；
- 本轮新增 schema 只能来自用户显式提交的 `train_labels`，并验证它确实来自已选素材/current active canonical labels；
- 未选择的新标签不能进入 `data.yaml names` / 本轮 training class IDs；
- 同一图片若含未选择类别，如何处理该目标区域必须有明确训练语义，不能把“忽略类别”误做成“明确背景”；
- schema 变化继续保持 `strict_resume=false`、optimizer state 不续接，只用上一版本权重初始化；
- 后端必须有永久测试，证明绕过前端直接 POST 也不能偷偷扩大 label schema。

### 6. 新会话执行顺序

1. **重新读取远端真实 HEAD、VERSION、最近 commits 和当前 CI；不要直接把本节 SHA 当作最新。**
2. 第一优先级：修复上述两个 workflow 的旧 fixture / 测试合同，保持生产 Ground Truth / submit freeze / leakage guard 不放宽；跑到 completed success 后再继续。
3. 第二优先级：完成“上一版本标签继承 + 本轮显式新增标签”的后端权威合同，并解决“参与图片里未选类别”的 YOLO 监督语义。
4. 然后继续主流程审计：
   - 批量素材导入 / 空标注语义；
   - 手工标注；
   - 数据清洗确认与删除保护；
   - 新畅联训练成功 → original 权重 → conversion 权重追加 → 删除/同步闭环。
5. 最后做真实生产验证：
   - NVIDIA Linux；
   - 20k / 50k 图片；
   - OSS/S3 RTT；
   - SQLite WAL 峰值；
   - 内存 / 磁盘 IOPS；
   - 长浏览器会话。
6. queued / in_progress 永远不能算 success；任何 completed failure 必须先读真实 job log再处理。



## 2026-09-28 主流程准确性 / 已清洗未标注训练候选语义收口（最新）

- 本节写入前真实代码 HEAD：`f7d6ce10bd575f2eaa7fde51fdc775077b6b47f2`。
- `VERSION.txt = 42.24.0`，未修改；未 merge main、未 tag、未 release、未 force push。
- 用户最终确认的产品语义：
  - **已清洗但未标注的素材，训练任务创建时必须允许选择**；
  - **可选择 != 已成为 Ground Truth**；
  - 未标注素材不能被静默写成空 YOLO 标签，否则会把未知目标误训练成负样本，直接伤准确率；
  - 独立试验集仍必须具备正式 Ground Truth。
- 本轮没有新增第二套 AnnotationRepository / Training runtime / Picker owner；全部沿用现有正式 owner。

### 1. 训练选择与 Ground Truth 分层 — CLOSED

当前链路已经拆成三层真相：

1. **训练候选池**：`processing_status=processed` 的已清洗/已处理素材可进入 Picker；
2. **本轮有效监督训练集**：只有正式 `annotated` / `confirmed_empty` Ground Truth；
3. **待标注候选**：已清洗但 `unannotated` 的素材会保留在任务选择意图中，但不会进入本轮 Snapshot。

训练提交新增 `TrainingSelectionResolution`：

- `selected_train_image_ids`：用户实际选择的已清洗训练候选；
- `effective_train_image_ids`：本轮真正进入监督训练的正式 GT；
- `pending_annotation_image_ids`：已清洗待标注候选；
- `input-freeze.json` 只冻结 effective Ground Truth；
- pending IDs 同时写入任务 payload / job truth，不能丢失；
- 若全部选择均未标注，则在 Web 提交阶段明确 409，不能制造一个必然失败的训练队列任务；
- 独立试验素材含未标注时直接 fail-closed。

示例：

- 用户选择 10,000 张已清洗素材；
- 其中 2,000 张已有正式 GT；
- 当前训练 Snapshot = 2,000 张；
- pending annotation = 8,000 张；
- 8,000 张仍保留在该任务选择记录内，但**不生成空标签，不参与本轮监督训练**。

### 2. Picker / 前端 / API 语义统一 — CLOSED

`platform_core/training_material_picker_api.py`：

- 列表与普通批量选择从 `annotated=true` 改为 `processing_status=processed`；
- 独立试验集 bulk selection 继续要求 `annotated=true`；
- selection summary 新增：
  - `selectable_count / selectable_total`
  - `eligible_count / eligible_total`
  - `pending_annotation_count / pending_annotation_total`
- `eligible` 仍表示可直接监督训练的正式 GT，不偷换语义。

前端：

- 已清洗未标注卡片显示“已清洗 · 待标注”；
- 训练候选可勾选；
- 独立试验集同一素材禁用并显示“试验集必须已标注”；
- 创建页显示“可直接训练 X / 待标注 Y”；
- 成功创建任务后提示“本轮有效 X 张 · 待标注 Y 张已保留”。

### 3. 训练准确性相关同时收口

本轮及紧邻提交已确认：

- 清洗完成不再自动等同 `confirmed_empty`；
- legacy `include_empty` 不能把 `unannotated` 重新绕回空标签训练；
- active project class_id 与 training class_id 已隔离，训练导出重新压成连续 `0..N-1`，并保留 `canonical_project_class_id` 溯源；
- 训练输入已经在**提交时**冻结 `input-freeze.json`，排队期间标注/标签变化不会篡改已经创建的任务；
- 手工标注保存已经使用 AnnotationRepository 现有 `version` 做 optimistic concurrency， stale writer 返回 409，不能静默覆盖；
- 训练所选素材读取已经 500/批；固定 Benchmark reservation 读取也改为 500/批，避免大批量 SQLite IN 变量上限风险。

### 4. 永久测试

新增/更新覆盖：

- 已清洗未标注训练素材可出现在 Picker；
- train role 可选、test role 禁用；
- 选择 7 张（6 正式 GT + 1 待标注）：
  - selected=7
  - effective=6
  - pending=1
  - pending 不进入 `input-freeze.images`
  - pending 不进入本轮 `train_image_ids`
- 全 pending 在入队前 fail-closed；
- 独立 test pending fail-closed；
- 1001 张 training MaterialRepository 读取保持 500/500/1；
- 手工标注 stale-write 409；
- training class_id 连续化。

### 5. CI 当前真实状态

本节写入前，多次关键代码 SHA 的 20 个主 workflows 均仍处于 GitHub runner `queued`，尚未得到 completed 结果。

因此当前只能写：

- **代码已提交；**
- **CI 待验证；**
- **queued != success；**
- 当前没有 completed failure 可读取日志；
- 后续若出现 completed failure，必须先读真实 job log，再修，不允许为了 CI 放宽生产 Ground Truth / Snapshot / concurrency 合同。

### 6. 下一步主流程优先级

1. 等待 / 重新读取最新 HEAD 的 CI；先处理任何 completed failure。
2. 在真实 NVIDIA Linux 节点验证：
   - GPU assignment / reservation；
   - auto batch + CUDA OOM 降档；
   - 训练 Snapshot 与实际 dataset manifest 一致；
   - 训练完成模型、外部发布、转换追加权重闭环。
3. 用真实 20k / 50k 素材做大批量验证：
   - Picker 首开 / 批量选择；
   - SQLite WAL 峰值；
   - OSS/S3 RTT；
   - 训练准备时内存、磁盘 IOPS。
4. pending annotation 素材如要真正进入下一轮监督训练，继续走现有：
   - 手工标注；或
   - AI Candidate -> 人工审核 -> Commit Ground Truth；
   - 不新增“AI 自动直接入库”捷径。


## 2026-09-27 AI 大批审核 / Recovery 与训练大文件 I/O 收口（最新）

- 写入前真实代码 HEAD：`7a04c91df48a09453146f086feb0ff6dde807033`。
- `VERSION.txt = 42.24.0`，未修改；未 merge main、未 tag、未 release、未 force push。
- `7a04c91d...` 自身 **20 个主要 GitHub Actions workflows 全部 completed success (20/20)**：
  - success = 20
  - failure = 0
  - queued = 0
  - in_progress = 0
- 本轮没有新增 CandidateStore / AnnotationRepository / Training runtime / PollRegistry / modal owner；只在现有正式 owner 内收掉连接、全表读取和大文件重复 I/O。

### 1. AI 生成 CandidateStore 每图重复 SQLite connect — CLOSED

提交：

`469fdcec201edbf62934e1dc0c46f3855e90c6c9` — `perf: reuse AI candidate writer connection`

旧正式 `run_ai_annotation()` 每生成一张图就：

`store.append_items([item])`

而一次 append 内部会先 `_ready()` 打开 SQLite，再重新 `_connect()` 做正式写入；10k AI 候选会产生大量重复 connect / PRAGMA / schema 检查。

现在：

- `CandidateStore.write_session()` 在一次 AI generation loop 内复用一条 writer connection；
- **仍然每张图独立**：
  - `BEGIN IMMEDIATE`
  - generation fencing guard
  - `COMMIT`
- checkpoint 仍在 candidate commit 后写入；
- 没有为了性能改成“200 张一起 commit”，因此已付费 provider 调用在崩溃后仍可逐图恢复，不能因批量事务回滚而重复调用 AI；
- 1001 张永久合同要求：
  - connection = 2（一次 ready + 一条长生命周期 writer）
  - commit = 1001
  - fencing guard = 1001。

### 2. AI generation recovery 全表 fetchall — CLOSED

提交：

- `1e7e3b2e062deb495bf12dd7574b92987535bccd` — `perf: page AI recovery prefix reads`
- `dba0e8dd6f1d32115ca2c612f66e951b2a2145d9` — `test: keep AI recovery paging exact`

旧 `generation_prefix()`：

`SELECT image_id,status FROM candidates ORDER BY ordinal`
→ `fetchall()`

20k/100k recovery 会一次把完整候选 projection 搬进 Python。

现在：

- 先 `COUNT(*)` 获取 durable stored_total；
- 若 `stored_total > immutable task input`，立即 fail-closed；
- 再按 ordinal **500/批** keyset 读取；
- 20,000 candidate 固定：
  - 1 次 COUNT truth
  - 40 个真实数据页
- 原顺序、status 合法性、candidate 数量上限均保持 fail-closed。

#### 真实 CI 红灯记录

`1e7e3b2e...` 的 AI Annotation Recovery 在 Ubuntu / Windows 都出现真实 completed failure。

已读取真实 job log，失败均为新 20k 结构合同：

- expected page reads = 40
- actual page reads = 41

原因不是 candidate truth 错误，而是 20,000 恰好被 500 整除时，旧分页循环还做第 41 次空页 SELECT。

没有为了 40 次断言直接“最后一页强行 break”，因为那会丢失“store 比 immutable input 多行”的 overrun 检查。

`dba0e8dd...` 改为先 COUNT 真相，再只读取 stored_total 对应的真实数据页，并补：

`test_generation_prefix_rejects_more_rows_than_immutable_input`

保证性能合同与 fail-closed recovery 同时成立。

### 3. AI review / Commit iterator 每页重复 SQLite connection — CLOSED

提交：

`8240eafb905f8f184b2a42718656fabbb9aeb722` — `perf: reuse AI candidate read connections`

旧：

- `iter_items()`
- `iter_accepted_items()`

每 200 candidate page 都重新打开一次 SQLite connection。

这会影响：

- review 首屏所需 `label_summary()` 全候选统计；
- accepted candidate durable Commit 流。

现在：

- keyset page 仍保持 200；
- 同一次 iterator 只复用一条 read connection；
- 10,001 rows 固定 51 个 bounded page query；
- 每个 iterator connection = 2（一次 ready + 一条长生命周期 read）；
- candidate 内容、decision、accepted truth 均未缓存或改变。

`8240eafb...` 的 AI Annotation Recovery 已 completed success；最新 `7a04c91d...` 上 AI Annotation Recovery 同样 completed success，Ubuntu/Windows recovery fencing contracts 均 success。

### 4. 远程 Agent 训练失败日志整文件 read_text — CLOSED

提交：

`75b5d36ea2cc3cb54e29d64f18147a432e99df26` — `perf: bound remote training failure logs`

旧失败 fallback：

`runtime_log.read_text(...)[-6000:]`

即使最终只展示 6000 字符，也会先把整个长期训练日志读进内存。

现在：

- `_tail_log_text()` 只 seek/read 文件尾部有界字节；
- 错误优先级保持：
  `job.error → job.message → bounded runtime log tail`；
- 不改变训练成功/失败判定。

`75b5d36e...` 自身 **20/20 workflows 全绿**，其中 Remote Training Runtime success。

### 5. 本地训练模型官方 outputs：copy 后再次 full hash — CLOSED

提交：

`90ad87c597ecf8cbbe8a5a483e0a550fb3dba9cb` — `perf: hash training models during archive copy`

旧 finalization：

`shutil.copy2(source, destination)`
→ `_sha256(destination)`

对几十/几百 MiB `.pt` 产生额外完整磁盘读取。

现在：

- `_copy2_with_sha256()` 在 source→official task output 的 copy pass 同步计算：
  - exact written SHA256
  - exact written size
- `copystat()` 保留原 `copy2` 文件元数据语义；
- result `verified_models[]` 绑定实际写入 destination 的证据；
- finalization winner、恢复覆盖 outputs、算法版本归档语义不变。

`90ad87c5...` 自身 **20/20 workflows 全绿**，Training Input Integrity 与 Remote Training Runtime 均 success。

### 6. Remote Training result ZIP：解压后再次 full hash embedded model — CLOSED

提交：

`cfec5f362a18038800c8ae69c2102a894fb2fa29` — `perf: hash remote training models during extract`

旧 verifier：

- ZIP 解压 `models/*.pt` 写盘；
- 再 `_sha256(path)` 整文件读取；
- 与 manifest expected SHA 比对。

现在：

- 每个 ZIP member 在**解压写盘同一 pass**同步记录 `(written_size, sha256)`；
- embedded model 按这份 extraction evidence 与 manifest expected size/SHA fail-closed；
- outer result ZIP 的 expected SHA/size 校验继续保留；
- tampered model / undeclared member / generation identity 合同均未放宽；
- separate-object-v1 行为不变。

Remote Training Runtime 的 Ubuntu/Windows
`Remote training publication and model asset contracts`
均真实运行 `tests/unit/test_remote_training_results.py` 并 success。

### 7. Primary model lineage / evaluation 又一次 full hash — CLOSED

提交：

`7a04c91df48a09453146f086feb0ff6dde807033` — `perf: reuse archived training model evidence`

旧：

官方 outputs 已经有 `verified_models[].sha256 / size_bytes` 后，
创建 training lineage / evaluation 前又：

`model_sha256 = _sha256(primary)`

现在：

- primary ref 从 `best_model_ref / last_model_ref / verified_models[0]` 确定；
- SHA/size 直接复用**刚完成官方 outputs 归档时绑定的 verified evidence**；
- lineage、evaluation、算法版本共用同一份 artifact truth；
- 不再把主模型整文件再读一次。

最新 `7a04c91d...`：

- AI Annotation Recovery success；
- Training Input Integrity success；
- Remote Training Runtime success；
- Windows/Ubuntu Remote Training publication/model contracts success；
- Windows/Ubuntu durable preparation/integration success；
- **全部 20 个主要 workflows completed success**。

### 本轮明确保留、不盲目优化的边界

1. `CandidateStore.label_summary()` 仍需要遍历候选 JSON 才能得到真实 per-label box/image 统计。当前已经是 bounded pages + 单 read connection；在没有 profiling 证明它仍是主瓶颈前，不新增第二套 label-stat owner。
2. ModelArtifact `discover_version_artifacts()` 会重新 hash 当前本地模型/转换产物。这承担“训练结束后文件是否被替换”的当前内容身份校验，并用于 content-addressed artifact_id/Object Key，不能直接用历史 SHA 绕过。
3. `ensure_uploaded()` 不会再次 hash 本地模型；它使用 discovery SHA，并通过 provider stat / server-visible SHA/size 校验上传对象。
4. StorageProvider 的 per-object `exists()+stat()`、COCO 多 JSON decoded documents 内存项继续按上一节 handoff 约束：没有真实 OSS/S3 RTT / 峰值内存 profiling 前，不扩展新 bulk protocol 或流式 JSON parser。
5. 自动化结构合同与 CI 不替代真实 20k/50k 图片、NVIDIA Linux、OSS RTT、SQLite WAL contention、峰值 RSS、真实大模型文件 I/O profiling。



## 2026-09-27 23:xx Annotation source identity 批量化与 SHA fencing 收口（最新）

- 写入前真实远端 HEAD：`df5f00351576233c27e18ddead5c0b18adc35384`。
- `VERSION.txt = 42.24.0`，未修改；未 merge main、未 tag、未 release、未 force push。
- 当前 HEAD 自身 **20 个主要 GitHub Actions workflows 全部 completed success (20/20)**。
- Remote Material Import 子项全部 success：
  - Ubuntu contract；
  - Windows contract；
  - API；
  - Real Chrome。

### 1. COCO / VOC annotation source identity 逐文件 SQLite 往返 — CLOSED

提交：

- `0286415213d107a240556f6862e7929e23a6cb68` — `perf: batch detection source identity`
- `6d52f51259b99b829263a15af5ebcb9cf5ff87b5` — `test: align detection source batch mock`

旧 `DetectionDatasetScanner._read_annotation_source()` 每个 COCO JSON / VOC XML 都执行：

`inventory_for_keys([key])`
→ 读取并 hash 文件
→ `inventory_many([single])`

VOC 允许最多 250,000 个 XML，因此即使内容读取本身必须逐文件，SQLite 仍会形成明显 N+1。

现在：

- expected dataset_objects identity 按 **500 key/批** 读取；
- 每个文件仍逐文件读取、逐文件计算真实 SHA；
- 每个文件仍逐项校验：
  - object 是否存在于冻结 inventory；
  - listed size 与实际 size；
  - listed SHA（若存在）与实际 SHA；
- verified identity 只缓存轻量 dict，按 **500/批** 写回原 ImportCandidateStore；
- 不缓存 500 份大 JSON/XML 字节，不把 DB N+1 换成大内存；
- 1001 个 source 的结构合同固定：
  - read：`500 / 500 / 1`
  - write：`500 / 500 / 1`

#### 真实 CI 红灯记录

`028641...` 的 Remote Material Import / Ubuntu contract 曾 completed failure。

已读取真实 job log：

- 126 tests passed；
- 1 test failed；
- 失败来自上一批结构测试自己的 monkeypatch：
  `read_voc(key, maximum)`
  没有接受新生产调用传入的
  `expected_inventory=` / `identity_sink=` kwargs；
- 不是生产 source identity 逻辑失败。

`6d52f512...` 只修：

- 测试 mock 接受 `**kwargs`；
- 恢复 size mismatch 的原错误文案 `annotation source size changed while being read`。

没有为了 CI 降低生产校验。

### 2. YOLO label TXT source identity N+1 + 同尺寸换内容漏洞 — CLOSED

提交：

`df5f00351576233c27e18ddead5c0b18adc35384` — `perf: batch YOLO label source identity`

旧 `YoloImportScanner._record_text_identity()`：

- 每个 label TXT：
  - `inventory_for_keys([label])`
  - 读完 TXT 计算 SHA
  - `inventory_many([single])`
- 同时只校验 listed size；
- 若已有可信 SHA，但文件被替换成“同尺寸不同内容”，旧实现会用新 SHA 覆盖旧 evidence，而不是 fail-closed。

现在：

- `scan_annotations()` 原本就一次读取最多 100 张 image 的 label-option inventory；
- 该查询现在同时带回 `size_bytes / etag / sha256`；
- label TXT 直接复用这个 page-scoped expected inventory，不再 scalar `inventory_for_keys([label])`；
- verified label identities 在当前 100-image page 末尾一次 `inventory_many()`；
- 201 个 label TXT 的永久合同固定为：
  `100 / 100 / 1` 三次 identity write；
- YAML / dataset-list TXT 保留原兼容 scalar owner，不重写 prepare 架构。

同时新增更严格 source fencing：

- 若 dataset_objects 已有 SHA；
- 实际 TXT 与 listed size 相同但 SHA 不同；
- 必须抛 `YOLO_SOURCE_CHANGED`；
- 禁止静默覆盖旧 source evidence。

因此本项不仅收掉 SQLite N+1，还补齐了 YOLO annotation source identity 的 same-size content-change 防篡改真相。

### 当前导入链路性能状态

已确认 CLOSED：

- Remote review 250k 行不再保留 candidates/staged 双大列表；
- Remote staging 流式 executemany + late-invalid rollback；
- Remote YOLO/COCO/VOC manifest 500/批；
- 本地 COCO/VOC manifest + annotation state 500/批；
- COCO/VOC source identity expected/readback 500/批；
- YOLO label TXT identity 复用 100-image page；
- confirmed label mapping 仍全部由用户人工决定；
- Candidate/Annotation/Import owner 没有新增第二套。

### 暂不修改的已审计项

`platform_core/storage/import_tasks.py` 的 Agent publication / storage_scan source verification 仍可能对每个对象执行 `exists() + stat()`。

但当前 `StorageProvider` 正式协议只有 scalar：

- `exists(object_key)`
- `stat(object_key)`
- `list_objects(...)`

S3/OSS/Remote provider 没有通用 batch-stat 接口。为了消灭表面 N+1 而新增第二套 storage batch protocol，会扩大协议面并影响多 provider 行为；当前先不改。后续只有在真实 OSS/S3 RTT profiling 证明这是主要瓶颈时，再设计统一、可测试的 provider bulk metadata contract。

同样，COCO 多 JSON 会保留 decoded `documents[]`，属于潜在峰值内存项；目前单 JSON 有 64MiB 上限，尚无真实 profiling 证明需要引入流式 JSON parser，因此不在本轮盲目重构。



## 2026-09-27 22:xx 导入大批量内存与 Annotation SQLite 事务收口（最新）

- 写入前真实远端 HEAD：`19e986e6a8409523782cd0450ccba47452e8dbba`。
- `VERSION.txt = 42.24.0`，未修改；未 merge main、未 tag、未 release、未 force push。
- 当前 HEAD 自身 **20 个主要 GitHub Actions workflows 全部 completed success (20/20)**。
- 其中 Remote Material Import：
  - API success；
  - Real Chrome success；
  - Windows contract success；
  - Ubuntu contract success。
- 本节只记录本轮真实完成内容；结构测试仍不能替代真实 20k/50k、OSS/S3 RTT、峰值内存和 NVIDIA Linux profiling。

### 1. Remote Material review 250k 行 Python 大列表 — CLOSED

并发提交：

`0241d70458ec63ed80ebb2a83c05711dc5b43a2d` — `perf: stream remote material review truth`

旧控制面：

- `_read_review_rows()` 同时保留完整 `candidates[]`；
- 另保留完整 `staged[]`；
- 另有 `seen set`；
- YOLO/COCO/VOC 调用方再构造完整 `candidate_keys set`；
- `RemoteMaterialStagingStore.replace_many()` 又先构造 `values[]`。

最大 review 合同允许 `_MAX_REVIEW_ROWS = 250_000`，因此 20k~250k 导入会被多份 Python dict/list 放大峰值内存。

现在：

- 已验证 candidate truth 写入临时 `verified-review.jsonl`；
- `ImportCandidateStore.upsert_many()` 直接流式消费 generator；
- `RemoteMaterialStagingStore.replace_many()` 改为流式 `executemany`；
- staging 后段坏 row 时整 transaction rollback，旧 staging truth 保留；
- 只保留 annotation coverage 所需的 candidate key set，不再同时保留两份大 dict list；
- archive/payload SHA、尺寸、图片合法性、target prefix、storage identity、annotation coverage 均保持 fail-closed；
- 没有新增第二套 ImportCandidateStore / staging owner / import runtime。

新增 **10,001 行**结构合同，明确 candidate/staging 输入必须是 generator，不得退回 list/tuple。

### 2. Remote YOLO / COCO / VOC annotation manifest 每图事务 — CLOSED

提交：

`a76566b6eddb29ae8b4cf2652386c255854f99c4` — `perf: batch remote annotation manifests`

旧：

- boxes/issues/state 已经有 bounded flush；
- 但每张图仍 `store.manifest_many([single])`；
- 20k annotation image 就产生约 20k 个 dataset_manifest SQLite transaction。

现在：

- manifest row 并入已有 annotation flush；
- 顺序保持 **manifest first → annotation update**；
- YOLO 与 COCO/VOC 共用同样批量边界；
- 1001 张永久合同固定为 `500 / 500 / 1` 三次 manifest transaction；
- box/issue 内存仍有 5000 条上限，不把“N+1 修复”换成“大内存 batch”。

Remote Material Import 在该方向后续 HEAD 上已全绿。

### 3. 本地 COCO / Pascal VOC scanner 每图 manifest + annotation transaction — CLOSED

提交：

`19e986e6a8409523782cd0450ccba47452e8dbba` — `perf: batch COCO VOC annotation writes`

旧 `DetectionDatasetScanner`：

每张 COCO/VOC image 都执行：

`manifest_many([row])`
+
`annotation_batch([state], boxes, issues)`

即大数据集仍是 O(N) SQLite transaction。

现在复用原 `ImportCandidateStore`，增加私有 bounded flush：

- manifest rows：最多 500 image/批；
- annotation states：最多 500 image/批；
- box + issue：达到 5000 即提前 flush；
- manifest 仍先于 annotation batch 持久化；
- candidate、split、external class、confirmed_empty、source provenance、label mapping 规则均未改变；
- 没有新增 scanner owner/store/runtime。

1001 张 COCO 与 VOC 结构合同均验证：

`500 / 500 / 1`

Windows + Ubuntu 的 `Agent material and transport contracts` 都 completed success，当前 HEAD 总体 20/20 success。

### 当前下一项 P1：annotation source identity 逐文件 SQLite 往返

源码已确认但尚未修改：

1. `DetectionDatasetScanner._read_annotation_source()`
   - 每个 COCO JSON / VOC XML：
     - `inventory_for_keys([key])`
     - 读字节并计算 SHA
     - `inventory_many([single])`
   - VOC 最多允许 250,000 XML，因此会形成明显逐文件 DB 往返。

2. `YoloImportScanner._record_text_identity()`
   - 每个 dataset TXT / label TXT 同样做单 key inventory read + 单 row identity write。

下一步只能在保持以下真相的前提下批量化：

- 读取前/读取后 size/hash/source identity fencing；
- 文本对象变化必须 fail-closed；
- 已验证 SHA 必须进入现有 `dataset_objects` owner；
- 不因为性能去掉 annotation source evidence；
- 不新增第二套 source-identity store。

建议做法是复用 scanner 当前已有的 100/500 key page：批读 expected inventory、读取后把 verified identity 放入 bounded sink，再通过现有 `inventory_many()` 批量写回。



## 2026-09-26 21:xx AI 审核拒绝路径重复全扫收口（最新）

- 写入前真实远端 HEAD：`64015907bb115479b9297cdc1171a4fa54a1cdcd`。
- `VERSION.txt = 42.24.0`，未修改；未 merge main、未 tag、未 release、未 force push。
- `64015907...` 自身 20 个主要 GitHub Actions workflows 已全部 **completed success (20/20)**。

### 本次关闭

提交：`64015907bb115479b9297cdc1171a4fa54a1cdcd` — `perf: skip rejected AI label scans`

正式 `_decide_annotation_candidates()` 之前即使没有任何 `label_mapping`，也会先调用一次 `CandidateStore.label_summary()` 全扫候选；随后 `remap_labels()` 又扫描全部 success/empty candidate。纯“拒绝全部”最终不会有任何 Candidate 进入正式 Ground Truth，但仍承担两次不必要的大候选扫描。

现在：

- `label_mapping={}` 时不再为了“验证不存在的 mapping source”预先调用 `label_summary()`；
- 纯 `reject_unmentioned=true`、无 mapping、显式 decisions 也全部为 reject 时，不再调用 `remap_labels()`；
- 1001 个候选的 reject-all 永久合同会把 `label_summary/remap_labels` 设为 forbidden，确保不会退回全扫；
- accept / partial accept / 有 mapping 的路径继续保留 current active canonical label 的 fail-closed 重校验；
- accept + 无 mapping 仍只在最终响应需要 `label_summary` 时读取一次，不再多一次 preflight 全扫；
- Candidate→人工审核→durable Commit、fencing、正式 AnnotationRepository owner 均未改变。

因此本项只移除“不可能进入 Ground Truth”的拒绝路径冗余读取，没有放宽标签真实性校验。

### 当前下一项 P1

Remote Material review 仍允许最多 `250,000` 行，当前 `_read_review_rows()` 同时保留 `candidates[] + staged[] + seen set`，YOLO/COCO/VOC 调用方还再构造完整 `candidate_keys set`。下一步只在现有 `ImportCandidateStore + RemoteMaterialStagingStore` owner 内把已验证 review truth 改为临时 JSONL + 流式 SQLite 消费；不新增 import runtime / scheduler / store owner，并保留 payload/hash/annotation coverage 的 fail-closed 验证。



## 2026-09-26 21:xx AI 人工审核大批量决策性能收口（最新）

- 写入前真实远端 HEAD：`e09e68d1bce4de9f3e115f7794e56b6ab404d5a2`。
- `VERSION.txt = 42.24.0`，未修改；未 merge main、未 tag、未 release、未 force push。
- `e09e68d...` 自身 20 个主要 GitHub Actions workflows 已全部 **completed success (20/20)**，没有 queued / in_progress / failure。
- 本轮开始时真实远端为 `f669fcc7103d635f257d0003756aa2590f54f7c4`；从交接参考 `f714e66e...` 到该 HEAD 仅继续了 Remote Cleaning projection guard 与文档封口，没有并发代码覆盖上一轮 Annotation / Training / Import 性能收口。

### 本次新关闭：AI 审核 decisions N+1

正式 `/api/v60/projects/{project_id}/annotation-tasks/{task_id}/decisions` 之前存在两层逐图读取：

1. API 为每个 decision 调 `CandidateStore.get(image_id)` 校验 status；
2. `CandidateStore.apply_decisions()` 再为每个 decision 执行一次 `SELECT ... WHERE image_id=?`。

大批审核跨多页累计 decisions 时会形成 N 次/两层 SQLite 读取。

提交：

- `4bf3d64d411c33ca42b3dc8f19b24900a8410397` — `perf: batch AI review candidate decisions`
- `e09e68d1bce4de9f3e115f7794e56b6ab404d5a2` — `test: tighten AI review batch contracts`

现状：

- decisions 按 **200/批** 一次 `IN (...)` 读取；
- status 必须仍为 `success/empty` 的 fail-closed 校验进入同一个 `BEGIN IMMEDIATE` transaction；
- 任意后续 batch 含 missing/failed candidate 时整批 rollback，不会部分应用；
- 1001 条结构合同要求 **200/200/200/200/200/1 = 6 次** candidate read，永久禁止退回 scalar `SELECT ... image_id=?`；
- 不改变 Candidate→人工审核→durable Commit 架构，不新增 CandidateStore / runtime / polling owner。

### 标签重校验内存边界同步收口

`CandidateStore.remap_labels()` 仍必须在正式 Ground Truth commit 前对 current active canonical label fail-closed 重校验，这个产品/数据真相不能删除。

旧实现一次 `fetchall()` 全部 success/empty candidate；现在改为：

- `ordinal > ? ORDER BY ordinal LIMIT 200` keyset pagination；
- 1001 条为 6 个真实数据页；
- 最后一页不足 200 时直接结束，不再额外做空页 SELECT；
- 单 transaction 语义保持不变。

### 真实 CI 红灯与修复记录

`4bf3d64d...` 的 AI Annotation Recovery 曾出现真实 completed failure，已读取 Ubuntu/Windows job log，失败来自新加结构测试本身，而非生产语义回归：

1. “禁止 scalar get”探针安装后，测试末尾自己又调用 `store.get()` 验证 rollback，被自己的 guard 拦截；
2. keyset 1001/200 的循环原先还会做第 7 次空页探测，而测试要求严格 6 次。

`e09e68d...` 修复为：

- rollback 断言使用 `get_many([id])`，测试自身也遵守批读合同；
- 最后一页 `len(rows) < 200` 直接 break。

最终 `e09e68d...` 的 AI Annotation Recovery 及全部 20 个主要 workflows 均 completed success。

### 本轮继续审出的剩余 P1（证据已确认，尚未修改）

1. **AI 审核 reject/partial 的重复全候选扫描**
   - `_decide_annotation_candidates()` 当前即使 `label_mapping={}` 也会先 `store.label_summary()` 全扫候选；
   - 随后 `remap_labels()` 再扫 success/empty；
   - 纯“拒绝全部”不会写任何 Ground Truth，却仍执行标签重校验全扫。
   - 后续应只在确有 mapping 时读取 source label facts，并只对最终可能进入正式标注的候选做 canonical label revalidation；不能削弱 accept/commit 的 fail-closed 标签真相。

2. **Remote Material review 250k 行峰值内存**
   - `_MAX_REVIEW_ROWS = 250_000`；
   - `_read_review_rows()` 当前同时持有 `candidates[]`、`staged[]`、`seen set`，调用方还构造完整 `candidate_keys set`；
   - ImportCandidateStore 自身已经是 SQLite durable truth，当前整批 Python dict/list 会放大 20k~250k review 的峰值内存。
   - 后续应复用现有 ImportCandidateStore / RemoteMaterialStagingStore 做流式/批量落库，不得新建第二套 import owner；同时保留完整 archive/payload/hash/annotation coverage fail-closed 验证。

3. **训练 dataset materialization 本轮复核**
   - 新文件复制已经通过 `_HashingReader` 在 copy pass 同步计算 source SHA256；
   - 未发现“复制后再完整读取原图 hash 一遍”的退化；
   - 只有截断 JPEG 被实际修复后才计算修复后的 training hash，属于必要训练输入真相，不应删除。

### 验收边界仍保持诚实

结构测试与 20/20 CI 只能证明 owner / transaction / 批量复杂度 / fail-closed 合同，没有替代：

- 真实 20k / 50k 图片内容；
- 真实 OSS/S3 RTT；
- NVIDIA Linux；
- SQLite WAL contention；
- 峰值内存与真实磁盘 IOPS；
- 慢网络浏览器与长时间恢复。


## 2026-09-26 20:xx 本轮最终状态封口（最新）

- 写入前真实远端 HEAD：`c04c8961af8cc3810a20f1ea6399e6d1a296c390`。
- `VERSION.txt = 42.24.0`，未修改；未 merge main、未 tag、未 release、未 force push。
- 当前 HEAD 的 **20 个主要 GitHub Actions workflows 已全部 completed success**：
  - success = 20
  - failure = 0
  - queued = 0
  - in_progress = 0
- 因此本轮可以把当前 HEAD 记为 **CI 真绿**；后续若远端继续有并发提交，下一会话仍必须重新读真实 HEAD 和 checks，不能沿用本段 SHA 假设未来状态。

### Remote Cleaning Runtime 红灯已闭环

上一轮 `f714e66e...` 唯一 completed failure 的真实 job log：

`test_filtered_clean_confirmation_stays_inside_frozen_selection_and_exposes_provenance`

失败原因为：

`ValueError: material fields are not mutable: clean_task_id`

根因是正式 cleaning projection 已开始写 durable provenance，但 MaterialRepository 的 batch patch mutable-field guard 尚未允许这些正式字段。后续提交：

- `83d660e073f98f00ae79606391c6e97b7e96d1ad` — allow durable cleaning projection fields；
- `c04c8961af8cc3810a20f1ea6399e6d1a296c390` — record cleaning batch guard closure。

只允许正式 cleaning projection 字段，未知字段仍 fail-closed，没有为了 CI 放宽为任意字段可写。当前 HEAD 的 Remote Cleaning Runtime 已 completed success。

### 手工标注最终 owner 再确认

最终 canonical `saveAnnotationCore420` 当前保存后：

- 只更新当前 formal annotation / 当前 `state.images` 项；
- 只 patch 当前素材卡片；
- 如果从图片预览进入，只 patch 下层 preview overlay；
- 不调用 `loadAll()`；
- 不调用 `loadCore412()`；
- 不调用 `reloadMaterialPage61()`；
- 不重建整个数据集 gallery。

因此“画框 → 保存 → 继续下一张”当前没有已确认的全页刷新性能债。后续不要重复重写这个 owner。

### 本轮最终完成范围

最初三个重点性能债均已 CLOSED：

1. AI `load_task_images()`：全库扫描 → MaterialRepository indexed batch lookup，<=500/批。
2. AI `commit_candidate_decisions()`：逐图 Candidate/Annotation DB I/O → 200/批 formal GT + commit journal，保留 fencing/cancel/idempotency/crash recovery。
3. Training `_selected_project_images()`：逐图 AnnotationRepository.get → <=500/批 get_many，并有 1k/10k/20k 结构合同。

后续同一轮还完成并验证：

- AI canonical label 只能由用户明确选择 current code；display name / alias / 历史 alias 不自动映射。
- AI task create 素材与 reference annotation 均批量 indexed lookup。
- AI 详情 PollRegistry 单 owner，关闭 modal 会清理 polling；与列表 poll 不并行。
- 标签统一 / AI / 自动清洗高频进度统一 transform 更新，避免高频 width/layout。
- 标签统一完成后只刷新 label + 当前 material page + import review，不 broad bootstrap。
- 手工标注 GET/SAVE 单图 Material indexed lookup。
- 历史 Annotation 摘要迁移 500/批读写。
- Training scoped label projection 复用 frozen truth，不二次 Annotation N+1。
- Benchmark reuse / supplement Candidate Set Material+Annotation 批读。
- selected batch split 只 patch 选中 ID，不 full-table mutate。
- TrainingSubmitRuntime 显示真实创建阶段，并已推进模块 cache-bust key。
- 并发提交继续补齐：大上传后续 UI 限量、大清洗 selection durable 冻结、bulk ready 走 Material Batch、post-import review 批读、训练报告复用 frozen label counts、单素材编辑 indexed、训练质量读取 bounded、clean confirmation scoped writes。

### 现在剩余的不是代码结构债，而是环境验收

仍需在生产/预生产环境做：

- 真实 20k / 50k 图片内容；
- 真实 OSS / S3 RTT；
- NVIDIA Linux 节点；
- SQLite WAL contention；
- 峰值内存；
- 慢网络浏览器；
- 长时间任务恢复 / 浏览器刷新 / 断网恢复。

这些不能由结构合同冒充真机结果。

## 2026-09-26 20:xx 清洗合同红灯修复与最终 owner 审计（最新）

- 写入前真实远端 HEAD：`83d660e073f98f00ae79606391c6e97b7e96d1ad`。
- `VERSION.txt = 42.24.0`，未修改；未 merge main、未 tag、未 release、未 force push。
- 上一 HEAD `f714e66e...` 的 20 个主要 workflows 中，已返回 **15 success / 4 pending / 1 completed failure**。
- 唯一 completed failure 为 **Remote Cleaning Runtime / api**；同一 workflow 的 Real Chrome、Windows contract、Ubuntu contract 均 success。
- 真实失败日志：
  `test_filtered_clean_confirmation_stays_inside_frozen_selection_and_exposes_provenance`
  因 `MaterialRepository.patch_many()` 拒绝 `clean_task_id`，错误：
  `ValueError: material fields are not mutable: clean_task_id`。
- 根因不是 cleaning durable task / frozen selection / provenance 逻辑错误，而是 batch guard 的可写字段白名单没有跟上正式 cleaning projection 已使用的字段。

### 本次修复

提交：`83d660e073f98f00ae79606391c6e97b7e96d1ad`

只补齐正式 cleaning projection 已存在的 4 个字段：

- `clean_skipped`
- `clean_decision`
- `clean_decision_at`
- `clean_task_id`

继续保留 batch patch 的 fail-closed 边界：未知字段仍然必须抛出 `material fields are not mutable`，没有放宽为任意 Material payload 可写。

新增永久单测验证：

- 上述 cleaning projection 字段可以通过 `patch_many()` 持久化；
- `clean_task_id` 与 skip/decision provenance 可读回；
- 任意未知 projection field 仍被拒绝。

新 HEAD 的 20 个 workflows 在写入时刚重新触发，Remote Cleaning Runtime 为 queued；**不能把 `83d660e...` 写成全绿，必须等待 terminal。**

### 手工标注最终保存 hot path 再确认

最终 canonical owner `saveAnnotationCore420` 已再次核对：

- 保存 formal annotation 后只更新当前 `state.images` 单项；
- 只 patch 当前 Material card；
- 若从图片预览进入，仅 patch 下层 preview overlay；
- 不调用 `loadAll()`；
- 不调用 `loadCore412()`；
- 不调用 `reloadMaterialPage61()`；
- 不重建整页 dataset gallery。

因此“画框 → 保存”当前没有已确认的全页刷新性能债，不要再重复重写标注保存 owner。

### 并发会话最近继续补齐的同方向收口

本轮继续工作期间远端新增并已核对的提交：

- `805c6219...` — bound large upload follow-up UI。
- `6bc168b2...` — freeze large clean selections durably。
- `fdd49b00...` — route bulk ready through material batches。
- `e4d9a3d9...` — batch post-import review reads。
- `f671489e...` — use frozen training label counts in reports。
- `5e37969a...` — index single material edits。
- `1e52430e...` — keep import review batch-scoped。
- `dc97d56e...` — batch dataset and upload review reads。
- `1eaa0afb...` — bound selected training quality reads。
- `684c7653...` — scope cleaning confirmation writes。
- `704a8cc2...` / `f714e66e...` — documentation sync。

这些均沿用既有 Annotation / Material Batch / Cleaning / Training owner，没有发现新建第二套 runtime 的冲突。

### 当前剩余

1. 等待 `83d660e...` 自身 20 个主要 workflows terminal；任何 completed failure 继续先读真实 job log。
2. 真实 20k/50k 图片、OSS/S3 RTT、NVIDIA Linux、SQLite WAL contention、峰值内存和慢网络浏览器 profiling 仍属于生产/预生产验收。
3. 不再对“仅存在但无正式调用证据”的 legacy compatibility 函数做泛化清理。

## 2026-09-26 晚间最终性能审计进度（最新，覆盖下方同日旧状态）

- 本节写入前真实远端 HEAD：`704a8cc25c280a3480b146d65b8aef367de08fa0`（docs-only）。
- 最新产品代码基线：`684c7653f00cb5781015c26bf288dcb4df030e85`（`perf: scope cleaning confirmation writes`）。
- `704a8cc2...` 的父提交 `684c7653...` 已将清洗确认阶段改为冻结 selection 的 indexed get_many + patch_many；当前 handoff 不应再把该项列为待优化。
- `VERSION.txt = 42.24.0`，仍未修改。
- 未 merge main、未 tag、未 release、未 force push。
- 写入前 HEAD `704a8cc2...` 的 20 个主要 Actions 当前仍全部 queued，**不能把最新增量写成全绿**。
- 已完整 terminal 的强基线：
  - `0a2ff10ab45ea0f011ed4f8090a042b610410755`：20/20 主要 workflows completed success。
  - `07fef8c2c9f6d8a99e9c4632730e618bdc4947f7`：20/20 主要 workflows completed success。
- 因此本轮 Annotation / AI Annotation / Training Input / Node Agent / Label Normalization / Remote Runtime 等关键改造均已有完整绿基线，但最新增量仍必须等待其自身 terminal checks。

### 本轮最初三项性能债：全部 CLOSED

1. AI `load_task_images()` 不再 `load_images(project_id)` 全库扫；500/批 MaterialRepository indexed lookup。
2. AI `commit_candidate_decisions()` 不再逐图 Candidate/Annotation SQLite I/O；200/批 formal GT + commit journal，保留 fencing/cancel/idempotency/crash recovery。
3. `training_tasks._selected_project_images()` 不再逐图 AnnotationRepository.get；500/批 get_many，并有 1k/10k/20k 结构合同。

### 后续额外关闭的正式热路径

- 手工标注 GET / SAVE：单图 Material indexed lookup；前端保存后只 patch 当前素材卡与下层预览，不 loadAll、不全页重绘。
- AI 创建标签：只接受用户明确输入的 current canonical code；中文名 / alias / 历史 alias 不再自动转换。
- AI task create：选中素材存在性 + reference annotations 均 <=500/批，不再全库扫描。
- AI 详情 polling：PollRegistry 单 owner；modal close 清理；打开详情时暂停列表 poll，关闭/终态恢复。
- 标签统一 UI：字段级 patch + transform 进度，不再 850ms 整块替换 modal。
- 自动清洗详情进度：transform-only。
- 历史 Annotation 摘要迁移：500/批 Annotation read + 500/批 Material projection patch。
- Training scoped label projection：直接复用已冻结 selected rows，不再第二轮 Annotation N+1；有 20k 合同。
- Benchmark reuse / supplement Candidate Set：Material + Annotation 都批量读取。
- selected batch split：只 patch 选中 ID，不再 full-table mutate；filtered marked/unmarked Annotation 500/批。
- 标签统一完成后 refresh：只刷新 labels + 当前 material page + import review，不再 broad bootstrap/loadAll。
- TrainingSubmitRuntime：创建期间显示真实阶段；不伪造 durable task 创建后的 snapshot/Ground Truth 阶段。
- training-submit.js cache key 已推进，避免浏览器命中旧模块。
- 普通上传 / ZIP / Material Batch / PollRegistry 正式 owner 继续保持唯一。

### 并发会话已补齐且本轮已核对的性能收口

远端在本轮工作期间继续前进，已确认这些提交方向与当前架构一致，没有覆盖冲突：

- `805c6219...` — bound large upload follow-up UI。
- `6bc168b2...` — freeze large clean selections durably。
- `fdd49b00...` — route bulk ready through material batches。
- `e4d9a3d9...` — batch post-import review reads。
- `f671489e...` — use frozen training label counts in reports。
- `5e37969a...` — index single material edits。
- `1e52430e...` — keep import review batch-scoped。

这些均属于“复用正式 owner、去全扫/N+1/大 DOM”的同一收口方向，不要重新造第二套 runtime。

### 本轮最后新增的性能收口

1. **Dataset listing**
   - 旧：每个 dataset 都重新过滤全素材 + 每图 read_annotation，复杂度接近 dataset_count × image_count。
   - 新：一次遍历素材，Annotation <=500/批，单次聚合各 dataset images/annotated/boxes。
   - 提交：`dc97d56e5fd897e86146e3ce73926487573abfe0`。

2. **v55 upload batch enrichment**
   - 旧：为一个 upload batch 调 `load_images(project_id)` 全库。
   - 新：只按 batch items 的 image_id，<=500/批 MaterialRepository.get_many。
   - 1201 条结构测试验证 500/500/201。
   - 提交：`dc97d56e...`。

3. **训练素材数据质量**
   - 正式 UI `trainQuality429` 会传明确 image_ids。
   - 旧：即使只选 100 张，也先 load_images(project_id) 全库；Annotation 逐图；每个 box 的 normalize 还会重复 get_project。
   - 新：明确 image_ids / snapshot 时只 indexed 读取指定素材；Annotation <=500/批；质量检查复用已加载 project_state，不再每框重复 get_project。
   - 1201 张结构测试验证 Material 500/500/201、Annotation 500/500/201、project truth 只读一次。
   - 提交：`1eaa0afbf16a972c8106b0f57f787eadd58e7d37`。


4. **清洗确认阶段**
   - 正式清洗 owner 已是 MATERIAL_BATCH durable task，selection 在创建时冻结。
   - 旧确认路径仍用 MaterialRepository.mutate() 全表扫描，只为更新冻结 selection 的 processed/cleaned_at/clean_task_id。
   - 新：冻结 ID 500/批 indexed get_many，确认仍存在后使用 patch_many(batch_size=500)；被删除/已不存在素材不进入 processed_ids。
   - 1201 条合同验证 500/500/201，并永久禁止 full-table mutate。
   - 提交：`684c7653f00cb5781015c26bf288dcb4df030e85`。

### 并发会话晚间新增收口（已核对）

- `dc97d56e...`：dataset listing 与 upload review 改为批量 Annotation/Material 读取。
- `1eaa0afb...`：训练素材质量读取限制在明确 selection/snapshot，Material/Annotation <=500/批，并复用 project truth。
- `684c7653...`：清洗确认不再 full-table mutate；冻结 ID 500/批 get_many 后 500/批 patch_many。
- 手工标注最终保存 owner 已再次核对：保存后只 patch 当前 material card 与下层 preview overlay，不调用 loadAll / loadCore / reloadMaterialPage，不存在已确认的保存后全页刷新债。
- 这些新增改动与本轮既有 owner/runtime 一致，没有新建第二套 Annotation / Cleaning / Training / Import owner。

### 手工标注最终 hot-path 结论

- pointermove 只改当前 active box DOM + requestAnimationFrame 合帧。
- pointerup 才写 dirty/history/sidebar。
- saveAnnotationCore420 保存后：
  - 只更新 formal AnnotationRepository；
  - 更新当前 state.images 单项；
  - patch 当前 material card；
  - 如从预览进入，只 patch 下层预览 overlay；
  - 不 loadAll / 不 reloadMaterialPage / 不重建整个 gallery。
- 因此“画框拖动 + 保存”当前不再存在已确认的全页高频刷新债。

### 仍未完成的只有两类

1. **最新 HEAD 自身 CI terminal**
   - `1eaa0afb...` 当前 20 个 workflows 仍 queued。
   - 任何 completed failure 必须先读真实 job log，不能用旧绿基线替代最新结果。

2. **真实环境 profiling**
   - 真实 20k/50k 图片内容；
   - 真实 OSS/S3 RTT；
   - NVIDIA Linux 节点；
   - SQLite WAL contention / 峰值内存 / 解码吞吐；
   - 浏览器实际大批选择与慢网络。
   - 当前自动化证明的是复杂度/owner/contract，不冒充真实硬件吞吐验收。

## 2026-09-26 标注 / AI / 训练 / 素材性能二次收口（最新）

- 本节产品代码基线 HEAD：`8443bd384cc9ee9fd6c92e8b36f78fe6aefefbbf`。
- `VERSION.txt` 仍为 `42.24.0`；未 merge main、未 tag、未 release、未 force push。
- 当前 HEAD 的 Actions 仍大量 queued，**不能写成全绿**。
- 可确认的历史全绿基线：`0a2ff10ab45ea0f011ed4f8090a042b610410755` 的 20 个主要 workflows 全部 completed success，包括 Windows Node Agent Executor。
- `07fef8c2...` 已确认 Label Normalization、AI Annotation Recovery、Node Agent Executor、Training Input Integrity 等关键合同 completed success；仍有部分远程 workflows 排队。

### 本段新增关闭项

1. **AI 创建标签决策回退 — CLOSED**
   - 正式 `submitAiLabel429()` 曾把中文显示名和 alias 自动换成 canonical code，违反“用户明确决定 canonical label”的产品合同。
   - 现前端仅接受当前有效 `label.code`；中文名、别名、历史 alias 不再转换。
   - 后端 `_v47_parse_label_text(..., catalog)` 继续 fail-closed，只接受 current canonical code。
   - AI 创建任务的素材存在性检查改为 MaterialRepository `get_many <= 500`；参考标注也改为 AnnotationRepository `get_many <= 500`，不再全库扫描 / 逐图读取。
   - 提交：`cd4937c85fa9351167da592105a83536b884119e`。

2. **Windows Agent fencing 测试竞态 — CLOSED**
   - completed failure 真实日志显示 Ubuntu 同合同通过、Windows 仅“运行中 fencing”测试 marker 未出现。
   - 根因是测试按第 6 次 heartbeat fencing，Windows Python 子进程可能尚未写 `started.marker`。
   - 测试改为 worker 已证明启动后再模拟 generation lost；保留 kill / no stale finish / no publish 全部断言。
   - `0a2ff10a...` 后 Node Agent Windows/Ubuntu 均成功。
   - 提交：`0a2ff10ab45ea0f011ed4f8090a042b610410755`。

3. **AI 详情重复轮询 + modal 泄漏 — CLOSED**
   - AI 任务列表继续由 AutoLabelPollRuntime + PollRegistry 管理。
   - AI 详情不再拥有独立 `createTaskPoller(setTimeout)`；统一改为 `waitForTaskTerminal + PollRegistry`。
   - 打开详情暂停列表 poll；关弹窗/终态清理详情 poll 并恢复列表 poll。
   - 永久 source guard 已改为要求新 owner，禁止恢复旧 `createTaskPoller`。
   - 提交：`9fa3ea5b...`，合同修正：`07fef8c2...`。

4. **高频进度 DOM / layout 写放大 — CLOSED**
   - AI 详情、AI 列表 fallback、标签统一、自动清洗详情均改为 `transform: scaleX()`。
   - 标签统一 850ms poll 不再整块 `ModalContentRuntime.replace()`，只 patch stage/pct/current_item/succeeded/failed KPI。
   - 上传正式 runtime 之前已经是 rAF + transform。
   - 提交：`9fa3ea5b...`、`07fef8c2...`、`37110f071ea33f77df1411722cd7f675d173da20`。

5. **手工标注单图 GET / SAVE 全库扫描 — CLOSED**
   - `GET /annotations/{image_id}` 和保存标注不再 `load_images(project_id)` 扫全素材库。
   - 改为单 ID indexed `MaterialRepository.get_many()`；保存后 fresh material projection 也按 ID 读取。
   - 正式 AnnotationRepository 写入 owner 不变。
   - 提交：`f2946ad2c997b61d65e5f3f9ed439d5eb1608afb`。

6. **训练标签 scoped projection 二次 N+1 — CLOSED**
   - `_selected_project_images()` 已冻结正式 annotation truth 后，`_scoped_selected_project_images()` 不再重新逐图构造 AnnotationRepository 查询。
   - 直接复用 frozen row 的 annotation_state / annotation_scope / boxes。
   - 新增 20,000 行合同，若再次构造第二 AnnotationRepository 会直接失败。
   - 提交：`f2946ad2...`。

7. **训练 Benchmark / Candidate Set Material N+1 — CLOSED**
   - `_training_reusable_benchmark()` 与 `_training_supplement_candidate_set()` 的 Material truth 由逐 ID `.get()` 改为 `get_many()` + by-id map。
   - Annotation 继续批量读取。
   - 提交：`c82af336b9089615da0126b60e2739ba78bce80e`。

8. **批量移动 selected 素材全表 mutate — CLOSED**
   - `/api/v20/.../images/batch_split` 的 `scope=selected` 不再调用兼容型 `MaterialRepository.mutate()` 全表读取。
   - 改为只对明确选中 ID 做 indexed `patch()`。
   - `filtered + marked/unmarked` 仍需扫匹配范围，但 Annotation facts 改为 500/批 `get_many()`，不再逐图开连接。
   - 提交：`1cd5acfa74119f34cd978dd5d8a03b60024ca0cc`。

9. **训练创建“按钮无反应”体验 — CLOSED**
   - 继续复用唯一 `TrainingSubmitRuntime`，不新增 modal/runtime。
   - “开始训练”提交期间显示真实创建阶段：
     `读取训练配置 → 核验算法版本/主数据 → 核验训练资源/引擎/设备 → 整理训练素材与参数 → 服务端核验并创建持久任务`。
   - 不提前伪造“冻结 Ground Truth / 生成 Snapshot”进度；这些在 durable training task 创建后仍由后端真实 `phase/current_item` 展示。
   - 创建成功后现有 TrainingTaskRuntime 继续展示 `校验训练素材 / 准备训练数据 / 等待训练资源 / 验证训练设备 / 启动训练进程 / 训练中` 等 server truth。
   - 提交：`8443bd384cc9ee9fd6c92e8b36f78fe6aefefbbf`。

### owner / compatibility 审计结论

- 手工标注 pointer runtime 是最终 interaction owner；旧 mouse layer 有永久 owner guards，当前不是第二公开 owner。
- ZIP 正式浏览器 owner 为 ZipImportRuntime。legacy v19 polling 由 bootstrap claim/sentinel 接管，当前没有与正式 runtime 并行轮询。
- `pollAnnotationIndex412()` 目前仅有定义、无正式调用，不能因函数存在就当成当前高频性能债。
- v12 auto_split / dataset build 当前正式前端没有调用证据，暂不对兼容导出路径做无依据重构。
- 正式“编辑数据”当前只走 v47 名称编辑；旧 v12 dataset-id mutation 分支没有当前 UI owner 证据。

### 仍未完成 / 不得误报

- 最新 `8443bd38...` Actions 尚未 terminal，不能称当前 HEAD CI 全绿。
- 真实 20k 图片内容、真实 OSS/S3 RTT、真实 NVIDIA Linux 节点的吞吐、峰值内存、SQLite WAL contention 仍需要生产/预生产环境验收。
- 浏览器尚未发送到服务端的本地 File 字节，页面关闭后无法继续上传；不要为此制造假后台。
- 后续只继续处理**有正式调用证据**的 P1/P2；不要为了清理“旧函数名字”破坏 compatibility facade。

### 本段提交序列

`cd4937c8` → `0a2ff10a` → `9fa3ea5b` → `f2946ad2` → `c82af336` → `07fef8c2` → `37110f07` → `1cd5acfa` → `8443bd38`

## 2026-09-26 标注 / AI 审核 / 训练读取性能收口（最新，覆盖下方同日旧状态）

- 本轮重新审计时真实远端 HEAD 为 `3b3b20dd4caee5b9c10eff68d8fb4da7d45e3385`，不是交接提示中的旧 SHA；正式 `VERSION.txt` 再次确认仍为 `42.24.0`。
- 本节产品代码基线 HEAD：`1b11d808cd0bfa0d3d1c02fa809ea0371e4c9b04`。未 merge `main`、未 tag、未 release、未 force push。
- 最新 HEAD Actions 在文档写入时仍有 queued/in_progress；**不得把未结束 checks 写成 PASS**。

### 本轮真实故障与处理

1. **Label Normalization Contract 真实红灯已处理**
   - 起始 HEAD 的 completed failure 真实日志显示：标签管理后台任务状态读取失败时，错误 banner 的“重试”按钮直接调用 `renderLabelManagement414({force:true})`，触发唯一 page owner 永久 guard。
   - 已改为 `retryLabelManagement414()`，只刷新标签数据、重画当前视图并恢复 durable unify task，不重新取得页面 render ownership。
   - 后续该合同在 `4619b387...` 对应 run 中已 completed success。

2. **AI Annotation Recovery 的 completed failure 已按真实日志处理**
   - `4619b387...` 的 Ubuntu/Windows recovery-contract 都失败在新增性能测试，不是生产 Candidate/Commit API：focused worker 单测故意不安装 FastAPI，而测试用 `monkeypatch.setattr("app...")` 意外导入完整 `app.py`，报 `ModuleNotFoundError: fastapi`。
   - `89e4262936a9f9c6689bc5a83e877bb52d8a9590` 改为向 `sys.modules` 注入轻量 fake `app` Module，只提供运行时 late-bound 的 `material_store/storage_manager`；没有为了 CI 给 focused worker job 增加 Web 依赖，也没有降低测试标准。
   - 最新 AI Annotation Recovery 仍需等新 HEAD terminal 结果后才能宣称 GREEN。

### 已关闭的真实性能债

1. **AI 标注任务取图全库扫描 — CLOSED**
   - 旧：`load_task_images()` 为选中的少量 image_id 调 `load_images(project_id)`，项目 100k 素材时仍可能全库扫描。
   - 新：复用正式 `MaterialRepository` owner，按最多 500 ID 调 `get_many()`，只 materialize 本任务冻结选择，保持输入顺序并 fail-closed 检查缺失素材。
   - 提交：`8b1e5e081c24ccb80ac507886cc0588e3796a3fd`。

2. **训练创建逐图读取 AnnotationRepository — CLOSED**
   - 旧：`training_tasks._selected_project_images()` 对每张素材单独 `annotations.get()`。
   - 新：最多 500 ID/批 `AnnotationRepository.get_many()`，仍严格保持训练选择原始顺序和正式 Ground Truth。
   - 永久测试显式禁止回退到 per-image `.get()`。
   - 提交：`8b1e5e081c24ccb80ac507886cc0588e3796a3fd`。

3. **AI 人工审核 Commit 的逐图 DB I/O — CLOSED**
   - `commit_candidate_decisions()` 现在以 200 张为有界批次：
     - Candidate commit journal 批量读；
     - 正式 AnnotationRepository 批量读；
     - 正式 Ground Truth 批量写；
     - Candidate commit journal 单批事务写。
   - CandidateStore 与 AnnotationRepository 仍是两个独立 durable owner；没有伪造跨 SQLite 原子事务。
   - cancellation/fencing/idempotent replay/crash recovery 保留。若进程在 formal GT durable 后、journal durable 前退出，replay 通过 `source_task_id + candidate_id` 识别已落地任务框，幂等修复 projection 后再写 journal。
   - 1001 张合同覆盖 200/200/200/200/200/1 批次以及 replay 不重复 formal write。
   - 提交：`4619b3878f050c4dc62513e801872aac4c584f1a`。

4. **历史 Annotation 摘要迁移 N 次连接 + 巨型 patch — CLOSED**
   - 旧 `_v52_annotation_index_worker()` 对每张旧素材调用一次 `read_annotation()`，最后把全部 Material projection patch 一次性堆在内存。
   - 新：500 张/批 `AnnotationRepository.get_many()` + 500 张/批 `MaterialRepository.patch()`，仍由原后台 migration owner 负责。
   - 1201 张永久合同验证 500/500/201，且显式禁止 per-image `read_annotation()`。
   - 提交：`17d48f066fa3802ca32700e2560f2fb5265379d2`。

### 1k / 10k / 20k 结构性能合同

`1b11d808cd0bfa0d3d1c02fa809ea0371e4c9b04` 把本轮两个关键 batch lookup 固定为 1,000 / 10,000 / 20,000 三档：

- AI task image lookup：单批最多 500，总调用数必须为 `ceil(N/500)`，不能调用全库 `load_images()`。
- Training selected annotation lookup：单批最多 500，总调用数必须为 `ceil(N/500)`，不能调用 per-image `AnnotationRepository.get()`。
- 这是结构/复杂度合同，不用共享 CI runner 的偶然秒数做脆弱阈值。
- 现有仓库另已有：
  - 10k ZIP 实际 synthetic archive scan + bounded hot job state；
  - 10k Training Material Picker Real Chrome/server pagination 合同；
  - 可选 `RUN_MATERIAL_SCALE=1` 的 100k / 500k / 1M MaterialRepository scale acceptance。

**边界声明**：这些自动化不能替代真实 20k 图片内容、真实 OSS/S3 RTT、真实 NVIDIA 生产节点的吞吐/内存/WAL contention 验收。

### 手工标注 owner / UI hot path 审计

本轮没有重写标注工作台，因为正式实现已经满足目标：

- canonical interaction owner 是 `Pointer based annotation editing is the canonical interaction owner.` 对应 pointer runtime。
- `pointermove` 只修改当前 active box 的 DOM 样式，并用 `requestAnimationFrame` 合帧；不 `drawBoxes()`、不 `markDirty()`、不刷新 inspector。
- `pointerup` 才一次性提交 dirty/history/box diff/sidebar。
- final `drawBoxes()` 是增量 DOM patch，不是删除后全量重建。
- `AnnotationWorkbench` 已有 stale-request token、cache、inflight dedupe、prefetch、dirty save。
- 旧 mouse 实现仍存在于历史 classic layer，但 final public owner/source guards 已证明它不是第二个公开 owner；**不得因为“旧函数还在文件里”就未经 owner 证明直接删除 compatibility layer**。

现有永久保护包括：
`annotation-action-owner-retirement.test.mjs`、`annotation-runtime-source.test.mjs`、`dataset-annotation-public-owner.test.mjs`、`annotation-workbench.test.mjs`。

### 普通上传 / ZIP owner 审计

- 普通图片正式前端：64 文件 / chunk、单 chunk <=128MiB、严格顺序提交、XHR transfer progress、服务器确认计数、Task Center；高频进度使用 rAF + `transform: scaleX()`。
- 普通图片后端：一个 HTTP chunk 内复用 StorageManager，UploadFile stream 直接送最终存储，不先复制临时文件再二次拷贝；`_v50_begin_image_batch -> _v50_end_image_batch` 保持一次 batch repository truth，不回退到每图 SQLite transaction；SHA 在存储 copy 时计算，不做落盘后二次全文件 rehash。
- ZIP 正式浏览器 owner：multipart session、默认 8MiB part、最大并发 4、retry=2、内容采样 fingerprint、resume、server merge/validate、durable job、PollRegistry 单 owner。
- legacy direct v19 helper 仍为 compatibility surface；正式浏览器入口由 `ZipImportRuntime` 永久 guard 约束，不应另造第二套 runtime。
- storage import `INDEX_BATCH_SIZE=50` 当前是正式持久合同且每批已经使用 repository batch API。本轮没有在缺少 profiler 证据时武断改成 500，避免无依据扩大 crash/rollback 粒度。

### 本轮提交

- `8b1e5e08` — batch AI task image lookup + training annotation lookup；修 label-management retry owner。
- `4619b387` — batch AI review commit persistence。
- `17d48f06` — batch historical annotation-summary migration。
- `89e42629` — keep focused AI recovery performance test independent from FastAPI/web app imports。
- `1b11d808` — 1k / 10k / 20k annotation batch-boundary contracts。

### 仍需继续

- 等最新 HEAD 所有 required Actions terminal；任何 completed failure 先读真实 job log再处理。
- 真实 20k 图片、真实 OSS/S3、NVIDIA Linux 生产节点做吞吐/内存/WAL/RTT profiling；自动化结构合同不能冒充真机验收。
- 继续审计 AI/label-remap/training 的用户可见 stage/count/success/failed，禁止只有转圈或高频全页 refresh。
- 不新增第二套 Annotation/Candidate/Upload/ZIP/Training/Poll owner。

## 2026-09-26 最新标签治理收口状态（本节覆盖下方同日旧记录）

- 当前远端 HEAD：`6d2b8916edaaac35d1f47093d26792032cc7fc7c`；正式 `VERSION.txt` 仍为 `42.24.0`。
- 未 merge `main`、未 tag、未 release、未 force push。
- 当前 Actions 仍主要处于 queued；queued/in_progress 不算 PASS。上一轮真实 completed failure 是旧测试继续 import 已退休的 `suggest_label_code`，已由 `19621913...` 按新规则修复；`6d2b8916...` 另补齐多标签 merge 所需 `FileLock` import。

### 已完成且不得重复造第二套 runtime

1. **外部标签永远由用户决定**
   - ZIP、服务器导入、对象存储导入、storage rescan 默认全部未选择。
   - exact name / 中文名 / alias / 历史映射 / AI 语义均不得自动选择 canonical 标签。
   - AI annotation 的任务标签输入和模型 candidate 返回都只接受明确 canonical code；alias 仅用于搜索、历史来源和审计。

2. **大规模 external-label 审核 UI 已完成**
   - 共享 `label-mapping-review` owner；10k external classes 采用 50 条分页，不一次渲染 10k DOM。
   - 支持外部标签搜索、canonical 标签搜索、跨页保留人工映射、勾选多个 external labels 后批量映射到一个 canonical。
   - 提交前保留 mapped / unmapped / 图片数 / 框数 / target 汇总；任一外部标签未人工映射都不能正式提交。

3. **真实样例证据查看器已完成**
   - 每个 external class 默认 8、最多 12 个真实样例，显示真实 bbox overlay。
   - 对象存储优先 5 分钟短期 preview URL，失败时走同源且 class-fenced 的 content route。
   - 样例只提供证据，不做推荐。

4. **历史素材标签支持多来源一次统一**
   - 正式 owner 仍是 `MATERIAL_BATCH / REMAP_ANNOTATION_LABELS`，没有第二套 scheduler。
   - `POST /api/v54/projects/{project_id}/labels/unify/preview` 通过 SQLite 标签索引计算去重影响范围。
   - `POST /api/v54/projects/{project_id}/labels/unify` 一次最多 50 个来源标签统一到一个 canonical target；例如 `smoke + smoking + 吸烟 -> 抽烟`。
   - 前端提供来源多选、搜索、真实影响 loading、人工目标选择；任务创建后窗口可关闭，后台继续。
   - 全任务成功后来源标签才标记 `merged`，记录 `merged_into / merged_at` 并退出 active label；PARTIAL_SUCCESS / FAILED 不退役来源标签。

5. **Ground Truth / provenance 一致性**
   - confirmed_empty scope-only remap 已能真实落库，并有 `material_annotation_scopes` 索引。
   - remap 使用批量 `get_many` + digest fencing，不覆盖并发人工标注。
   - imported box 保留不可变的 `source_class_id / source_label_name / import_batch_id / source_format`。
   - 历史 merge 后会更新当前 `canonical_label_id / canonical_project_class_id`，来源 provenance 不改。

6. **训练前 canonical schema 防线已完成**
   - 未映射、deleted/inactive、`class_x / unknown / temp_*` 等标签直接阻断训练。
   - 训练导出只按最终 canonical schema 重新生成连续 `0..N-1`，source_class_id 永不作为 training class_id。
   - schema 结构变化记录 `label_schema_changed`；当前架构使用上一版本权重初始化，`strict_resume=false`、`optimizer_state_resumed=false`。

7. **已关闭的性能/技术债**
   - 已使用标签改编码不再同步 O(N) 扫全库，统一必须走 durable batch。
   - 未使用 canonical 标签删除改为 soft-disable，保留原 project class_id；不会重排其他标签。
   - 多标签 merge 的项目元数据写入使用文件锁 + 原子写，避免 worker 与前端元数据写入互相踩坏文件。
   - 普通上传维持分块 + 批量 repository commit；ZIP / server / object-storage 处理维持后台 durable pipeline。

### 仍未宣称完成的只有真实环境验收

- 当前 HEAD 的完整 CI 仍需等 completed 结果；出现红灯必须先读真实 job log。
- 10k 有自动化合同，但**真实 20k 素材、真实 OSS/S3 网络、NVIDIA 生产节点**的吞吐、峰值内存、WAL contention、对象存储 RTT 尚需部署环境验收。
- 浏览器尚未上传到服务器的本地文件字节，在页面关闭后无法继续传输；这是浏览器安全边界，不得为此另造假后台。

### 本轮新增关键提交

- `530f0d64` — align remote/v19 label audit contracts
- `fb48bb65` — strip stale label target hints
- `a8b2b910` → `954493b9` → `4e64400a` — scalable shared label review + state preservation
- `608b3991` → `c6d534db` — bounded real sample evidence + UI
- `3334385c` → `429e6dcd` — durable multi-source historical label merge + review UI
- `19621913` — exact canonical AI candidate truth + canonical provenance update
- `6d2b8916` — import project metadata FileLock required by merge finalization


## 2026-09-26 当前接管状态（以下内容覆盖后续历史状态段）

- 当前工作分支：`feature/external-algorithm-publishing`
- 本轮文档基线 HEAD：`60e31539454300f466b90924f4c15a7a3d3bd218`
- 正式版本：`VERSION.txt = 42.24.0`，本轮未修改版本、未 merge `main`、未 tag、未 release、未 force push。
- 当前主题：**大批量素材导入、外部标签人工映射、历史标签统一、Annotation Ground Truth、训练标签 preflight 与相关性能/技术债收口。**
- 重要产品规则：系统只提供外部标签事实和操作工具，**不自动推荐、不自动预选、不根据同名/中文名/alias/历史映射替用户决定 canonical 标签**。
- 当前 CI 状态（文档写入时）：最新 HEAD checks 仍在排队；较早 `27a4806e...` 已有部分 checks success，但不能代表当前 HEAD 全绿。只有 completed failure 出现后才根据真实 job log 修复。

### 本轮已实现

1. **导入标签映射改为人工决定**
   - ZIP、服务器素材导入、存储源重扫均默认“未选择”。
   - 后端确认不再用 exact name / alias / `target_label_code` 兜底。
   - 文件标签合法也不会隐式创建平台标签；新 canonical 标签必须由用户显式创建后再映射。
   - 已退休 `mapping_suggestions` / `suggest_label_code` 自动决策路径；外部类别只通过 `external_label_facts` 暴露事实。
   - AI 自动标注标签输入也只接受当前标签库里的明确 canonical 英文编码，不根据中文名、别名或历史映射自动解析。

2. **历史标签统一改为 durable 后台任务**
   - 正式 owner 仍是既有 `MATERIAL_BATCH / REMAP_ANNOTATION_LABELS`，没有新建第二套 scheduler/runtime。
   - 新接口：`POST /api/v54/projects/{project_id}/labels/{class_id}/unify`。
   - 后端按索引直接冻结“所有引用该标签的素材”，浏览器不再提交几万条 image_id。
   - 标签管理页增加“统一标签”，目标标签默认空白，由用户选择。
   - UI 展示正样本图片、confirmed_empty 负样本范围、标注框、受影响素材；任务有真实进度，窗口可关闭，后台继续执行。
   - 与导入后标签统一复用同一个 `annotation-label-remap` polling owner，避免第二套轮询技术债。

3. **confirmed_empty / Ground Truth 边界修复**
   - 修复旧 durable remap 只在 changed_boxes > 0 时写 AnnotationRepository，导致 confirmed_empty scope-only 变化不落库的问题。
   - MaterialRepository schema 升至 2，增加 `material_annotation_scopes` 索引；只索引 `confirmed_empty` 负样本 scope，不与正样本重复计数。
   - scope migration 和后续写入均保持索引一致。
   - 并发人工标注变化继续由 digest fencing 阻断，后台统一不会覆盖更新后的人工 Ground Truth。

4. **标签编辑 O(N) 同步扫描技术债关闭**
   - 已使用 canonical 标签不再允许在 HTTP 请求里同步遍历全部素材/标注改编码。
   - 使用中的标签如需合并/统一，必须走 durable “统一标签”后台任务。
   - `AnnotationRepository.remap_labels_if_digests` 预加载改成批量 `get_many`，减少重复 SQLite 连接。

5. **导入来源溯源补齐**
   - 正式导入框保留：`import_batch_id`、`source_format`、`source_class_id`、`source_label_name`、`canonical_label_id`、`canonical_project_class_id`、`mapping_method=manual`、`confirmed_at`。
   - `source_class_id` 只表示外部数据集来源类别，绝不当训练 class_id。
   - 训练导出仍根据本次有效 canonical schema 重新生成连续 `0..N-1`。

6. **Training Label Schema Preflight**
   - 所选正式素材存在未映射、已删除、已停用标签时直接拒绝训练。
   - `class_0 / cls0 / unknown / unmapped / temp_*` 等临时/未知标签即使误入标签库也禁止正式训练。
   - 训练前标签读取按 500 条批量读取 AnnotationRepository，不再逐图片开 SQLite 连接。
   - 上一版本中已删除/停用标签会从本次 schema 剔除并重新连续编号。
   - 合同明确记录 `label_schema_changed`、原因、retained/dropped inherited labels、`base_training_mode`。
   - 当前训练架构是“上一版本权重初始化”，不是 optimizer/trainer state strict resume；合同固定 `strict_resume=false`、`optimizer_state_resumed=false`。

### 本轮关键提交

- `7c356f2dab057eec432e130c3dbeae1039915de1` — require manual import label mapping
- `1aa2f995a068fbc918ceb2f61faf64008d2bf810` — durable whole-label unification
- `fbca33498a1eba1064dcbec6f0fa8f4eaf2ad587` — label-unification progress UI
- `68dd831969f32612b265d679dc22905d38dc89f4` — import label provenance
- `27a4806ed49caeb23fa389c93b69bbdf4e80311b` — canonical training label preflight
- `029d15fe69e8d594b8598b642a75dcfa0c2e50d1` — retire automatic label suggestion paths
- `60e31539454300f466b90924f4c15a7a3d3bd218` — confirmed-empty scope index correctness

### 大批量性能现状

- 浏览器普通多图上传：已有分块上传与批量 repository commit；不做每图片 DB commit / 上传后再次 SHA256。
- ZIP：已有 multipart + durable background job + 10k contract，关闭页面后**已上传到服务器的数据**继续处理；浏览器尚未上传完的本地文件字节无法在页面关闭后继续，这是浏览器安全模型边界。
- 服务器/对象存储导入：扫描、解析、确认后 indexing 均为 durable Worker 后台任务，HTTP 确认不承担万级正式写入。
- 标签统一：按 SQLite 标签索引冻结范围，Worker 分批修改；页面显示真实 loading/progress，可后台运行。
- 训练标签 preflight：AnnotationRepository 每批最多 500 条读取，避免 N 次连接。
- 不得把“代码支持 10k”写成“真实 20k/生产环境已验收”；真实 20k、OSS/S3、NVIDIA/A800 仍需实机验收。

### 仍需继续收口（不要重复造 runtime）

- 导入确认页的**外部标签审查 UI**仍需进一步规模化：标签搜索、分页/虚拟列表、批量将多个外部标签映射到一个 canonical、提交前映射汇总。
- 代表样本查看器仍缺：每个外部标签建议只加载 6–12 个真实 bbox crop / 原图，lazy-load；它是证据查看器，不是推荐器。
- Canonical 标签“删除”仍是结构性高风险操作，旧删除路径还会检查/重排 class_id；后续应单独做 soft-disable 或 durable schema mutation，不能和普通 label edit 混在一个同步 HTTP 路径里。
- CI 最新 HEAD 尚未跑完。任何 completed failure 必须看真实 log 后再修；queued/in_progress 不算通过。

## 历史状态（以下为早期记录，仅保留审计，不代表当前分支）


- 工作分支：`feat/windows-p0`
- 稳定主分支：`main`
- Codex WIP 接管起点：`f42313f`
- 当前版本：`42.24.0`
- 当前阶段：**功能代码与发布元数据已收口；本轮仅做 Windows 工作树差异核对，等待真实环境验收**
- 合并要求：在 Windows 前端、后端回归、Playwright、真实对象存储验证完成前，不合并 `main`。

## 不得回退的产品约束

1. 训练素材是一个统一素材池，不恢复“训练数据集分组”作为训练合同。
2. 训练任务按精确素材 ID 工作，保留 `train_image_ids` / `test_image_ids` 合同。
3. 标签是业务筛选维度；Local/OSS/S3/Remote 只是物理存储位置。
4. 外部试验/评测素材推理时，Ground Truth 只能隐藏用于评分，不能喂给模型。
5. Windows 开发与 NVIDIA Linux 生产都必须支持，禁止写死 Windows 路径或 Windows-only 命令。
6. 已有素材、标注、算法版本不能因升级被清空、移动或重新编号。

## v42.22.x 已完成主体

- Local / 阿里云 OSS / S3-MinIO / Remote Material Server 存储 Provider。
- `StorageManager` 统一解析本地和远程素材。
- Secret 与普通配置分离；前端编辑存储源留空密钥不会清掉原密钥。
- OSS 配置 Prefix 后的分页 marker 已修复。
- 外部已有素材扫描只建索引，不把整个源复制到本地。
- `MaterialRepository` 使用 SQLite + WAL，支持来源、状态、标签 OR、游标分页。
- 老 `images.json` 可迁移，素材 ID 保持不变。
- 外部历史素材即使 `stored_name=""`，读取时也生成稳定 `<image_id>.<ext>` 工作文件名；`object_key` 不变。
- SHA256 内容缓存与 Training Worker 的远程素材 materialize 已接入。
- 外部素材默认删除索引，不默认删源文件；批量删除源文件要求 `delete_source=true` + `confirmation=DELETE_SOURCE`。

## v42.22.3：主素材页性能收口

新增：
- `static/material-pagination-bootstrap.js`
- `static/modules/material-pagination-runtime.js`
- `tests/frontend/material-pagination-runtime.test.mjs`

实现：
- 普通页面/素材页面不再刷新即把全部素材塞进浏览器。
- 数据集页默认 48 张一页，使用 `/api/v61/projects/{id}/materials` cursor pagination。
- 搜索、来源、处理状态、标签 OR、已标注/未标注改为服务端筛选。
- “清洗当前素材 / 当前素材无需清洗”通过 `/materials/ids` 分页只读取 ID。
- 分页模式的摘要用服务端 total；总标注框没有 aggregate API 时明确显示“当前页标注框”。
- 为保证正确性，训练、自动标注/清洗、质量中心、测试发布、部署测试、自动迭代暂时仍进入 full material mode，避免这些旧流程只看到第一页。

## v42.22.3：`mutate()` 写放大止血

`MaterialRepository.mutate()` 已从：

- 读取全表
- DELETE 全表
- 全量重写

改成：

- callback 仍读取全表以兼容旧调用；
- 只写真正变化/新增的 rows；
- 只删除真正删除的 IDs；
- 无变化不 bump revision。

这显著降低 WAL 写放大，但 legacy callback 仍可能全表读取，不能宣称所有百万行热路径已经完成 set-based 改造。

## v42.22.4：超大 ID 与扫描进度收口

新增：
- `platform_core/material_repository_batch.py`
- `tests/unit/test_material_repository_batch.py`
- `static/modules/storage-import-progress.js`
- `tests/frontend/storage-import-progress.test.mjs`

### 大 ID 防护

`MaterialRepository` 的大批量 ID 操作安装 500 ID/批保护：

- `get_many()`：分块 SELECT；
- `remove()`：单事务、分块 SELECT/DELETE；
- legacy `mutate()`：大量删除时分块 DELETE。

目的：避免 1 万 / 10 万 ID 选择时生成超大 `IN (?, ?, ...)` 并撞 SQLite variable limit。

新增测试覆盖：
- 2200 ID `get_many`；
- 1800 ID `remove`；
- 1300 条 legacy mutate 删除。

### 对象存储扫描进度

扫描对象总数未知时，不再显示不可证明的 0% / 37% 等百分比。

运行中展示 Worker 真实返回内容，例如：

`SCANNING · 已扫描 12531 / 可导入 9824 / 重复 2694 / 失败 13 / camera.jpg`

- QUEUED：显示“已进入扫描队列”；
- FINALIZING：显示“正在整理扫描结果”；
- 关闭弹窗只停止浏览器轮询，不停止 durable worker task；
- 成功后同时展示 scanned/importable/duplicates/failed。

## v42.23.0：持久素材导入与本机资源发现

### Durable server-local import

- 每个 `MATERIAL_IMPORT` 任务使用独立 SQLite candidate manifest，扫描结果 JSON 只保留汇总和 manifest 引用；兼容读取旧版小型 candidates JSON。
- `TaskRepository.resume_after_confirmation()` 原子执行 `AWAITING_CONFIRMATION → QUEUED`，清理旧 lease/worker 信息并以 `indexing_queued` 重新交给 Worker；重复确认保持幂等。
- Local 目录使用流式扫描，不再为每页重复 `list(rglob()) + sorted()`；候选依靠 UNIQUE/INSERT OR IGNORE 支持 Worker 恢复与安全重跑。
- 重复判断同时覆盖 `storage_source_id + object_key` 与 `content_sha256`，批量查询已有哈希，避免逐对象 N+1。
- indexing 由 Worker 分批读取 manifest、分批写 `MaterialRepository`、保存候选状态；HTTP 确认请求不再同步写入大批量素材。
- 服务器 ZIP 使用允许导入根目录内的相对路径，先校验 member、数量、单文件/总大小、压缩比、路径逃逸、符号链接和磁盘空间，再解压到 `.import-staging/<task_id>`；默认不覆盖非空目标目录。
- 前端提供存储浏览、Local 目录和服务器 ZIP 三种导入入口，显示真实计数和当前对象；关闭弹窗只终止浏览器轮询，不取消后台任务。

### NVIDIA launcher 保护

- Linux 启动策略在现有 `torch.cuda.is_available() == True` 时复用当前 CUDA PyTorch，不进入 Windows CPU Torch bootstrap。
- 此结论有策略/回归代码证据，但本轮没有连接 Linux/NVIDIA 主机，因此不能记为真机通过。

### Ultralytics 环境发现与全机模型扫描

- 环境探测只验证候选 Python 中的 Python/Ultralytics/Torch/TorchVision/CUDA/GPU，不依赖任何具体 `.pt` 文件。
- 快速候选覆盖当前解释器、PATH、Conda、venv/.venv、AppData、Program Files、已保存环境；每个候选均通过子进程真实 import 探测，多环境完整返回并优先推荐可用 CUDA 环境。
- 全机发现使用 durable `RESOURCE_DISCOVERY` task，Windows 动态枚举本地磁盘，Linux 枚举合理本地挂载点；跳过虚拟/网络文件系统并记录权限失败和真实扫描计数。
- 环境与模型结果使用持久发现缓存；GET 只读取缓存，不会因刷新页面重新触发全机扫描。模型扫描支持指定目录与全机后台模式、稳定分页和显式重新检测。
- `ModelResolver` 按环境目录、Ultralytics `weights_dir`、扫描缓存、项目模型目录、平台缓存、当前目录解析；官方 YOLO 名称找不到时返回 missing/downloadable，不把环境标为 failed。
- 前端已接入一键检测、深度检测、全机模型扫描、真实进度和显式环境选择；未自动选择第一条环境。

## v42.24.0：标注导入、持久批处理与 GPU 资源合同

- YOLO 导入支持 `import_format=yolo`、相对 `dataset_yaml`、`names` 类别解析和确认阶段 `label_mapping/create_labels/accept_quality_report`；正式标注写入 `annotated`，合法空标签写入 `confirmed_empty`，确认时冻结选择并在索引阶段复核内容哈希。
- `/api/v62/projects/{project_id}/material-batches` 提供估算、创建、状态、取消、失败重试、日志和清洗结果分页。删除索引、删除源文件、无需清洗、`CLEAN` 与 `AI_ANNOTATE` 共用不可变 SQLite 选择 manifest；`CLEAN` 只扫描并待复核，AI Worker 持久化候选后进入现有审核接口。
- 存储源重扫描接口为 `/api/v61/projects/{project_id}/storage-sources/{source_id}/rescans` 与对应 status/confirm/cancel；先持久化 `NEW/MISSING/CHANGED/UNCHANGED` 清单，再按确认策略更新索引，仍不全量复制外部素材。
- 训练工作包只含独立复制文件并拒绝链接/reparse point。任务、分配记录、Worker argv、job/result 贯穿 `requested_device / assigned_device / actual_device`；GPU Resource Manager 负责可见设备校验、显存 reservation、admission 和租约 fencing，自动策略记录最终 batch/workers/cache、原因、GPU/CPU/IO 样本、epoch 时长与吞吐。
- 默认 Worker 对同一数据目录、主机、角色和 slot 实施单实例保护；有意并行必须显式命名 `--worker-slot`/`--training-slot`。启动 bootstrap 改为计数和当前页的有界读取，不再在刷新时加载完整素材池或阻塞等待资源全盘扫描。
- 兼容边界：既有 v61 素材/存储导入 API、精确图片 ID 训练合同和旧任务读取保持不变；本轮没有改写历史 API 版本号，也不把 Paddle 或远程训练描述为已纳入本机 Ultralytics Worker。

## 当前未验证 / 不得误报完成

v42.24.0 本轮未执行实际启动、浏览器 E2E 或自动化测试，只做 Windows 工作树发布差异核对。以下均为 **NOT VERIFIED**：真实 20k 数据集重跑、真实付费 AI、真实 OSS/S3/Remote 标注导入、A800 多 GPU 调度/共享/资源参数/吞吐。不得宣称百万规模端到端已验证；历史 Windows 测试证据也不能替代这些真实环境验收。

### 1. v42.23.0 最终回归与最新 UI 浏览器 E2E

用户明确要求本轮代码完成后不再运行测试、直接提交，因此没有执行 v42.23.0 最终全量 pytest、前端 Node 或 Playwright 回归。以下流程仍需最小人工验收：
- 素材页刷新不再全量加载；
- 未处理/已处理、搜索、标签 OR、来源、标注状态筛选；
- 上一页/下一页；
- 当前筛选批量清洗/无需清洗；
- 上传和标注保存后的当前页刷新；
- 从数据页进入训练后完整素材池恢复；
- 训练全选/反选和 exact image ID 不受分页影响；
- 自动标注、质量、测试发布、部署测试不只看到第一页；
- 对象存储扫描期间不再出现假百分比。
- 一键检测不因缺少 `yolo11n.pt` 失败；多环境展示、显式选择和缓存刷新行为正确。
- 全机资源扫描任务关闭弹窗后仍继续，返回后可恢复进度与分页结果。

### 2. 高频 legacy `mutate()` 仍有全表读取

目前已经消除“全表重写”和“大 ID SQL 参数”风险，但 `app.py` 中部分旧 callback 仍会读取全表，例如 split、自动划分、清洗确认、AI/导入决策、训练补充素材。

这些应在真实回归稳定后逐个改成 set-based `patch / remove / upsert`。不要在无法完整回归时对巨大 `app.py` 做整文件盲改。

### 3. 专用工作流仍有 full material mode

训练/自动标注/质量/测试发布/部署测试/自动迭代目前优先保证正确性，仍会加载完整素材池。

后续如确实需要百万规模，应把这些选择器继续改成服务端分页 + `/materials/ids`，而不是牺牲 exact image ID 正确性。

### 4. 真实 MinIO / OSS 未验证

仓库有真实 MinIO 验收代码，但环境变量未配置时会 SKIP。测试存在不等于真实验证通过。

必须实测上传、预览、cache miss/hit、混合训练、索引删除、显式源删除。

### 5. NVIDIA Linux 尚未验收

- Headless Linux Keyring/SecretStore 需要实测保存、重启、读取和脱敏。
- 启动器策略测试证明 Linux 分支不会调用 `_run_install`，也不会访问 CPU PyTorch index；这只是 mock/subprocess-policy 证据，不是 NVIDIA 机器启动验收。
- 真实 NVIDIA CUDA 启动：未验证

### 6. 全机深度扫描未实跑

- Windows 多磁盘和 Linux 多挂载点的代码路径已经实现，但本轮未在真实全机范围执行。
- 权限拒绝、长时间扫描、取消/恢复、超大模型结果分页仍需真实机器操作确认。
- 最新资源发现 UI 没有执行浏览器 E2E，不能记录为已通过。

## NVIDIA Launcher Safety Plan：本轮回归证据

- `python -m py_compile launcher.py`：通过。
- `python -m pytest tests/unit/test_launcher_torch_policy.py tests/unit/test_launcher_workers.py -q --basetemp .pytest-task3-targeted-basetemp -p no:cacheprovider`：`29 passed, 5 warnings in 0.22s`。其中 Linux policy tests 覆盖所有 Linux 路径：`_run_install` 调用数为零，且从不使用 CPU index；该结论仅限策略测试。
- 同一组测试还覆盖 Windows pinned CPU bootstrap 及安装后 probe；均通过。此轮未以脚本入口执行 `launcher.py`，没有调用 pip，也没有改变本机 Torch。
- 第一次以正常 Windows 权限运行 `python -m pytest -q`：`1 failed, 354 passed, 4 skipped, 20 warnings in 179.82s`。唯一失败是 `tests/api/test_storage_upload.py::test_upload_to_selected_storage_source_enters_unified_pool`：清洗任务在 10 秒阈值后仍为 `running`。可复跑诊断命令为 `python -m pytest tests/api/test_storage_upload.py::test_upload_to_selected_storage_source_enters_unified_pool -q`；连续单独执行 3 次均通过，耗时分别为 `0.62s`、`0.56s`、`0.55s`。未复现确定性前序依赖或根因，也没有因此改代码。
- 第二次相同正常 Windows 权限 `python -m pytest -q`：`355 passed, 4 skipped, 20 warnings in 69.09s`（exit 0）。第一次的暂态超时仍是回归观察项，不能表述为“已修复”。
- 受限会话使用默认 Windows Temp 时，pytest 枚举 `%LOCALAPPDATA%\\Temp\\pytest-of-<user>` 报 `PermissionError [WinError 5]`。强制工作树 D: `--basetemp` 后，既有 `test_legacy_dataset_delete_refuses_remote_materials` 以 `Path.replace()` 在 C:/D: 跨卷报 `WinError 17`。两者均为测试环境诊断，不计为产品失败。
- 本轮未连接 Ubuntu 或 A800/NVIDIA 主机；不能把上述单测或 Windows 回归当成真实 Linux/CUDA 启动验证。真实 NVIDIA CUDA 启动：未验证

## 测试状态

Codex 额度耗尽前报告过：`318 passed, 4 skipped`，但那是人工接管前的版本，不能覆盖 42.22.1~42.23.0。

历史 v42.23.0 证据与 v42.24.0 本轮验证范围必须分开：

- v42.24.0：仅发布差异核对；未运行实际启动、自动化测试或浏览器 E2E
- 代码提交到 `feat/windows-p0`：是
- 静态审查：已做
- NVIDIA Launcher 定向测试：`29 passed`（策略测试；非真机 CUDA）
- v42.23.0 最终后端回归：按用户要求未运行
- v42.23.0 前端 Node 回归：按用户要求未运行
- v42.23.0 Playwright / 最新资源发现 UI E2E：按用户要求未运行
- 全量后端回归：第二轮 `355 passed, 4 skipped, 20 warnings`；第一次曾出现一次未复现的清洗任务 10 秒超时，仍待后续观察
- 真实 MinIO：待执行
- 真实 OSS：待执行
- NVIDIA Linux / CUDA 启动：未验证

GitHub 当前没有 CI status，不能把“测试代码已写”表述成“已经通过”。

## 后续最小验收顺序

1. `git checkout feat/windows-p0`
2. `git pull --ff-only origin feat/windows-p0`
3. 确认 `VERSION.txt = 42.24.0`
4. 先跑定向测试：
   - `tests/unit/test_material_repository.py`
   - `tests/unit/test_material_repository_batch.py`
   - `tests/api/test_material_storage_deletion.py`
   - `tests/unit/storage/test_optional_providers.py`
   - `tests/integration/test_storage_import_worker.py`
   - frontend storage/pagination/progress tests
5. 再跑 Playwright 素材库、存储源、训练选择主流程。
6. 通过后再跑全量后端回归。
7. 只修真实失败，不重新设计已稳定模块。
8. 真实 MinIO/OSS环境没有配置时必须报告 `SKIPPED / NOT VERIFIED`。
9. 全部完成后才讨论合并 `main`。


## 2026-09-26 — 批量导入与标签治理闭环（当前分支）

当前基线：`feature/external-algorithm-publishing`。本节只记录已经落到生产代码/永久测试的合同；GitHub Actions 的 queued/in_progress 不记为通过。正式版本仍保持 `VERSION.txt = 42.24.0`，未 merge main、未 tag、未 release。

### 已完成

- **导入标签完全由用户决定**：ZIP、存储源导入/重扫、Remote Agent review 均只返回外部 `class_id/name/image_count/box_count` 等事实；不再用 exact code、中文名、alias、历史映射或 `target_label_code` 自动预选。新建平台标签也必须由用户显式创建，创建后仍需手工选择并确认映射。
- **统一的手工 mapping review**：外部标签按唯一类别展示，支持平台标签搜索、分页/过滤、批量将多个外部标签映射到一个 canonical label、真实样例证据查看；样例只帮助判断，不给推荐结论。
- **已有历史素材可多标签统一**：标签管理支持一次选择多个来源标签（例如 `smoke/smoking/吸烟`）统一到用户手工选择的目标 canonical label；先用索引计算真实去重影响范围，再创建一个 durable `MATERIAL_BATCH / REMAP_ANNOTATION_LABELS`，不在 HTTP 请求内同步遍历几万张素材。
- **Ground Truth 边界完整**：remap 同时处理 bbox label 和 `confirmed_empty.annotation_scope`；并发人工修改使用 digest fencing，失败关闭而不是覆盖新标注。完整成功后来源 canonical label 标记为 `merged`，部分失败时不退役来源标签。
- **标签索引/性能**：`material_labels` 与 `material_annotation_scopes` 支持正样本和负样本范围的 indexed selection/usage；已使用标签改编码/停用不再 `load_images()` 全库扫描。Annotation remap 批处理改为批量读取，避免每图重复开连接。
- **来源审计保留**：正式导入框保留 `import_batch_id/source_task_id/source_format/source_class_id/source_label_name/canonical_label_id/canonical_project_class_id/mapping_method=manual/confirmed_at`。来源 class ID 与 canonical/project/training class ID 明确分离。
- **训练标签 preflight**：训练只接受当前有效 canonical label；dangling/deleted/inactive/unmapped/`class_x`/`unknown`/`temp_*` 会阻断创建。所选 AnnotationRepository 以 500 条批读，避免大选择逐图连接。
- **Schema change 真相**：canonical add/remove/merge 会记录 `label_schema_changed` 和原因；上一版本存在时使用 previous weights init，`strict_resume=false`、`optimizer_state_resumed=false`。仅外部名字手工归一到既有 canonical label 不属于 schema 变化。
- **大 ZIP 正式 UI 链路后台化**：multipart 分片完成后，`/import/uploads/{upload_id}/complete` 立即以 202 返回 durable `merging/validating` 状态；服务器后台继续合并 ZIP、扫描图片/标注/外部类别。刷新/重新进入时 GET/list 会恢复中断的 finalize；前端复用原有 `merging/validating` loading/progress，不新增 UI owner。
- **标签统一刷新恢复**：Material Batch 增加项目级只读 active list（底层复用 `TaskRepository.list` 索引）。标签管理刷新后只恢复 `retire_sources_on_success=true` 的历史 schema-unify 任务，显示轻量进度 banner，并继续复用唯一 `annotation-label-remap` PollRegistry owner；不会把导入审核 remap 串到标签管理。
- **兼容/owner guard**：没有创建第二套 remap scheduler、AnnotationRepository 或 polling runtime；既有 durable Material Batch、TaskRepository、PollRegistry 仍是唯一正式 owner。

### 本轮关闭的性能技术债

1. 已使用标签改编码时同步全库遍历 annotations：**CLOSED**，改为索引判断并要求走 durable 统一。
2. 标签停用/删除检查同步全库扫描：**CLOSED**，改为 normalized label/scope index。
3. confirmed_empty 只有 scope 时历史 remap 不落 Ground Truth：**CLOSED**。
4. annotation remap 每图单独 `get()`：**CLOSED**，改为 bounded `get_many()`。
5. 正式 multipart ZIP 上传完成后 HTTP 同步 merge+scan：**CLOSED**，改为 restart-recoverable background finalize。
6. 标签统一关闭窗口后虽后台继续、刷新却看不到进度：**CLOSED**，改为 durable task discovery + 同一 poll owner 恢复。

### 已知兼容边界 / 仍需验证

- 老的 direct `POST /api/v19/.../import/jobs`（非 multipart）仍是兼容入口：它在上传字节接收完成后同步扫描 ZIP。正式浏览器 runtime 已使用 multipart durable 链，不走该路径；如未来外部 API 客户端也要承载 20k+，应单独迁移/退役此兼容入口，不能再复制一套 worker。
- 当前正式 multipart 后台化新增永久 API 测试，但本节写入时最新 HEAD 的 GitHub Actions 仍有 queued/in_progress；不得写成“全量 CI 已通过”。
- 本轮没有真实跑 20,000 张生产数据、真实 OSS/S3 带标注 20k 导入，也没有 NVIDIA/A800 真机验收。已有 10k acceptance/合同测试不能替代这些真实环境验收。
- 继续只修 completed failure 的真实 job log；queued/in_progress 不视为失败也不视为通过。

## 2026-09-29 — 训练快速受理、后台 Prepare、素材完整性与资源合同收口

当前基线分支仍为 `feature/external-algorithm-publishing`，`VERSION.txt = 42.24.0` 未修改。本节记录本轮代码与 targeted tests 的真实状态；GitHub Actions 在提交后仍须以最新 HEAD 的 terminal check 为准。

### 训练正式生命周期

- `POST /train/start` 只做轻量结构校验、算法身份冻结和 durable admission，返回一个正式 `TRAINING` parent；selection、标签合同、snapshot、bundle、duplicate gate 与资源决议不再阻塞创建请求。
- 本地与远程训练统一由现有 Task runtime 中的 `TRAINING_PREPARE` / `TrainingPrepareHandler` 后台准备。Parent 在 prepare 成功前保持不可领取；成功后由 `TaskRepository.activate_prepared_training()` 原子切换到正式训练 capability。
- 一个 submit 只创建一个可见 `TRAINING` parent。`TRAINING_PREPARE` 是内部 child，不进入训练任务主列表；前端 optimistic row 只临时补显示，刷新后由 durable parent 接管。
- Parent 冻结 `asset_algorithm_id / asset_algorithm_name / source version`。历史算法已删除时显示“已删除算法”，不回退为未命名，也不由前端猜字段。
- `train_worker.py` 不再二次执行资源规划，只消费 prepare 阶段已经写入的 `resolved-resources.json`。因此 MANUAL 非法资源在 Trainer process 启动前失败；AUTO 可按后端预算安全下调并把 requested/resolved/runtime 三层事实分别持久化。

### 素材完整性与删除安全

- 没有新增 repository 或 task runtime。项目级素材完整性复用唯一 `TaskKind.MATERIAL_BATCH`、`MaterialBatchHandler`、`TaskRepository`、artifact store 与 polling owner，操作名为 `AUDIT_MATERIAL_INTEGRITY`；它有专用 project-audit prepare 分支，不伪造普通素材 selection。
- `material-integrity.sqlite3` 是诊断快照，不是第二业务真相。表为 `audit_metadata`、`issue_groups`、`issue_items`，保存 revisions、问题组、受影响 image IDs 与诊断详情；详情 API 展示时重新从现有 `AnnotationRepository` / 素材读取 owner 获取当前框与图片。
- 当前问题类型：`DUPLICATE_IDENTICAL`、`DUPLICATE_ANNOTATION_CONFLICT`、`MATERIAL_OBJECT_MISSING`、`CONTENT_HASH_MISMATCH`、`INVALID_IMAGE`。重复候选使用现有 content hash 索引，Ground Truth 差异由 `AnnotationRepository` digest 判断；不在页面打开时重新全库 SHA256。
- 删除继续走现有 durable `DELETE_INDEX / DELETE_SOURCE`。删除前在 HTTP admission 与 Worker 真正执行前都复核 active TRAINING 的 selection/input freeze；命中时 fail-closed。`DELETE_INDEX` 同步移除 Annotation/Material 索引但不误删共享物理对象；`DELETE_SOURCE` 遇到共享 object key 会拒绝。
- UI 只落在“数据集/素材管理”的“重复与异常素材”，展示真实图片、bbox、标签、文件名和来源，并提供进入标注、单删、批量删、保留一条删除其他。系统不自动判断哪份 Ground Truth 正确。

### 资源与失败展示合同

- AUTO UI 只显示 Batch/Workers/Precision 自动与 GPU 自动调度；MANUAL 提供 recommendation、可证实的安全范围、`使用推荐值` 和即时超预算提示。提示不替代后台 authoritative validation。
- 后端 `training_recovery_truth` 输出唯一 `primary_error_code / primary_stage / primary_message`，并把原始错误、process return code、completion handshake、checkpoint/recovery 作为 `secondary_diagnostics`/技术证据。
- 失败详情默认只显示一个用户可理解的主因；二级诊断折叠在“查看技术详情”，工程日志继续单独折叠。前端不再根据一串原始异常自行决定最终主因。

### Owner 自查

- Training submit：仍为 `TrainingSubmitRuntime`。
- Training durable state：仍为 `TaskRepository` + 正式 `TRAINING` parent。
- Training prepare：唯一实现为 `TrainingPrepareHandler`；旧 `RemoteTrainingPrepareHandler` 仅保留 import alias，不是第二实现。
- Training execution：仍沿用既有 `TrainingHandler` 继承链。
- Material/Annotation：仍为现有 `MaterialRepository` / `AnnotationRepository`。
- Material audit/delete：仍为 `MaterialBatchHandler`。
- Polling：仍为 `PollRegistryRuntime`，未新增 `setInterval` 或第二 poll registry。
- Resource planning：仍为现有 training metrics/resource resolver；Trainer 只消费 frozen resolution。

### Targeted verification

- Frontend runtime：最终直接相关组合 `100 passed`（Draft、资源 UI、失败详情、提交幂等、任务 runtime/可见性与 cache-owner guard）；素材完整性最小合同另有 `2 passed`。
- Backend/API/unit：`68 passed`（训练受理、任务可见性、素材完整性、资源与 recovery contract）。
- Training Prepare integration：`3 passed`。
- `node --check` 已覆盖本轮修改的 `static/app.js` 与相关 training modules；`git diff --check` 通过。
- 尚未执行生产大数据 smoke、真实 GPU 资源压测或全站 browser E2E；这些不能由 targeted contract tests 替代。

## 2026-09-29 — Durable Training CI 合同收口

本节只记录 `5b84ab2267c29e5a075168d60ea46ca7729cddc2` 后 15 个 completed failure 的定向收口。`VERSION.txt` 继续保持 `42.24.0`；未扩展业务功能，未恢复旧 OOM retry，也未放宽 `TRAINING_PREPARE_REQUIRED`。

### Stale tests / guards

- cache guard 对齐既有生产引用，不再次 bump：`styles.css?v=42.24.45`、`material-upload-bootstrap.mjs?v=422533`、`material-upload-runtime.js?v=422543`。
- 旧“同卡 OOM 后降低 Batch 重试”文案合同已由正式 AUTO/MANUAL 合同替代：AUTO 的最终资源以后端 prepare 解析为准；MANUAL 展示推荐值与安全范围，超预算在 Trainer 启动前失败。
- browser fixture 中的 `Batch=2` 来自 fixture 明确给出的 CPU recommendation/default；旧用例误改已退役的高级配置 Batch/Workers 控件。用例现改为操作唯一正式 MANUAL owner，并验证用户输入 `16/4` 进入 Draft；生产 recommendation 逻辑未修改。
- Remote Training integration 不再直接运行 `TrainingHandler`：先创建 `TRAINING` parent 与 `TRAINING_PREPARE` child，确认 input state 为 `READY` 且 input-freeze、snapshot、resolved-resources artifacts 存在后，才允许 Trainer 执行。
- Remote Training、Training Input Integrity、Training Recovery 与 External Algorithm workflow 的永久 guard 已从旧函数名/旧位置更新为当前正式 owner/行为合同。

### Production regressions fixed

- 历史训练任务名称投影按 `asset_algorithm_name` → legacy `algorithm_name` → repository lookup 的顺序解析。只有兼容历史 ID 时才查 repository；项目/算法已删除的 404 降级为“已删除算法”，不再破坏整个任务列表；没有任何算法身份时才显示“未命名算法”。其他 HTTP 异常仍然抛出。
- `/train/start` 不再同步访问畅联远端接口。外部算法 realtime preflight、当前主数据校验与 analysis eligibility 由唯一 `TrainingPrepareHandler` 在后台、Worker 启动前执行；canonical `PlatformError` 会保留 error code/message 并使 parent 在 `training_input_preparation_failed` 阶段失败。

### Targeted verification

- External Algorithm Platform + Algorithm SQL Store：`100 passed`。
- Training job visibility：`11 passed`。
- Durable prepare / training worker integration：`7 passed`。
- Training request API：`36 passed`。
- Training recovery detail/API：`10 passed`（另 `7 deselected`）。
- Frontend cache + submit contracts：`22 passed`；recovery/task detail：`43 passed`。
- 单个 training dialog Real Chrome 合同：`1 passed`。
- 最新 HEAD 的 GitHub Actions 必须全部 terminal 且 failure/queued/in_progress/cancelled 均为 0 后，才能标记可部署。

## 2026-10-08 — 训练标签审核范围优先修复交接（42.24.293 设计）

- 当前修复目标优先于 AUDIT-099/098：补齐训练 Picker/提交/Prepare/任务详情与人工补审的闭环，同时保留 AUDIT-148 Snapshot fail-closed。
- 已确认标签 REMAP 只迁移真实 boxes/scope，问题主要来自历史 partial scope 与迭代训练 `effective_label_codes` 扩大；Full Audit 没有任务标签合同，因此不会报告该类适配问题。
- 用户确认人工工作台双保存语义：普通保存不扩大 scope；明确补审仅合并用户选中的缺失标签，并与 boxes 在 AnnotationRepository 同一 CAS 写入。
- 设计文件：`docs/superpowers/specs/2026-10-08-training-label-scope-compatibility-design.md`。实现须复用现有 Runtime、Durable Task ArtifactStore 与训练标签合同，不新增第二 Owner。
- 本节仅记录设计，代码、定向测试、推送及 CI 尚待后续提交完成。
## 2026-10-13｜VNext 模型质量工作台（LOCAL VERIFIED / PRODUCTION UAT OPEN）

- 基线 `30f83c48`，唯一 owner 不变：`training_evaluation.py` 负责评测事实，`TrainingRecoveryRuntime` 负责训练详情，`trainingReportCore425` 负责训练报告；没有新增评测引擎、训练状态 owner、轮询器、素材库或标注流程。
- P0 冻结图片读取按 Evaluation → Snapshot Test ID → SHA256 → 已验证 Bundle/Storage 实际字节闭环；拒绝同名替代、Snapshot 漂移、哈希变化与悬空检测框，安全错误码区分恢复/重试。隔离环境已验证，生产历史对象与真实 OSS 尚未验证。
- 评测工作台包含总览、类别/真实混淆、Top200 错误图片、真实 Confidence 采样、严格同基准版本对比；同图并排还要求相同 Image ID 与实际字节哈希。训练详情沿用原 runtime 四 Tab，训练报告区分执行、停止、独立评测和业务验收。
- 本地证据：Python 208 passed / 1 Linux-only skipped；Node 24 frontend 947/947；Real Chrome 51/51；1920×1080、1440×900、1366×768、375×812 的评测、图片、训练详情和报告均截图核验。正式 `VERSION.txt=42.24.355` 未改；未 push、未部署、未执行 GPU 训练。
- P2 明确保留：全量错误索引、完整场景切片、全量尺寸统计、PDF 导出需要新增可靠证据或迁移；旧记录缺证据时只提示重新评测，不回算或虚构。
- 本轮交付止于本地提交；GitHub CI、生产历史数据与 GPU 训练仍为 `NOT VERIFIED`。

## 2026-10-13 VNext 独立审查修复交接

- P0：历史错误样本只按显式冻结 Image ID 或唯一冻结 `stored_name` 取图；stem 冲突对抗样本返回正确 stored-name 字节，同名/不完整/漂移安全拒绝，失败图片不显示框。
- P1：训练报告与独立评测均进入 `质量中心 → detect`；训练详情完整历史一次按需加载，后续 summary 增量合并；比较按 class_id，重复旧标签不可严格比较。
- P2/UI：20k Snapshot 有界索引、键盘页签、A/B 双侧操作、缺失 delta、核心指标层级和移动端提示已完成。性能按首分钟同为 40 次请求计算：旧 `40×全量=11.3042 MiB`，新 `1×全量+39×精简=0.2985 MiB`，已计首次历史加载；SQLite SELECT 4 → 1/轮询。
- 最终差异审计：Python focused 60 passed / 1 skipped；Node 24.19 952/952；Chrome focused 7/7。Windows full pytest 2325 passed / 12 skipped / 62 failed，干净 `30f83c48` 对照 62/62 同根因。基线 Full Chrome 142/148、6 fail；最终 VNext Node 24 Full Chrome 143/149、6 fail，六项同名同断点。首轮额外标签管理失败已按真实缓存提交时点修复测试夹具（repeat 5/5、相关素材集合 22/22）；旧基线同样可复现的服务节点启动竞态只修测试前置状态（repeat 3/3）。无生产代码改动或业务断言放宽。详细清单与 Trace 位于 `docs/VNEXT_FINAL_DIFFERENTIAL_AUDIT_2026_10_13.md`。生产历史素材、OSS、GPU、Linux CI 未验证。VERSION 42.24.355 不改，未 push/merge/deploy。

## 2026-10-13 多文件上传队列修复交接

- 选择 ZIP 后先为每个文件创建可见任务，再计算指纹/创建服务器会话；跨批次共享现有两槽 limiter，严格 FIFO。分片传完立即释放槽位，后续合并、扫描、标签确认和正式导入继续由既有 Durable/FIFO Owner 负责。
- 右下角任务中心展示全部活动项、大小、排队序号、真实进度、错误及暂停/继续/取消/重选/查看动作；活动项不被终态历史上限截断。排队取消和项目切换均按文件、项目隔离；刷新后没有服务器会话的浏览器 File 明确要求重选，不虚构恢复。
- 单项格式、空文件、重复内容、哈希、会话或传输失败不会吞错或阻断其他文件；同名不同内容仍允许。普通素材原分块 Owner 经 130 文件 Node 与 65 文件 Chrome 回归确认完整受理。
- `VERSION.txt=42.24.356`；静态缓存与版本健康合同同步。Node 24 frontend 962/962、Python 35/35、Chrome 16/16（含传输中与排队取消）。仅本地提交，CI/生产未验证，未 push/merge/deploy。


## 2026-10-14｜训练失败智能诊断（REMOTE PUSHED / LOCAL CI FIX READY）

- 事实源保持唯一：现有 Worker 在训练进程异常退出时只执行一次有界 Kernel journal 读取，并仅保存与 PID、进程创建时间及任务时间窗匹配的结构化 OOM 摘要；详情 API 不扫描系统日志，也未新增轮询器、诊断 Owner 或自动重试。
- `training_recovery_truth` 输出后端判定的 `diagnosis`（code/certainty/title/summary/evidence/possible_causes/suggestions/checkpoint_message）。`HOST_MEMORY_OOM` 需要任务关联 Kernel 证据；cgroup 还要求同生命周期 `oom_kill_delta>0` 和 scope identity；纯 `SIGKILL/-9` 固定为 `SIGKILL_CAUSE_UNKNOWN`，CUDA OOM、租约丢失、取消、SQLite lock 等保持独立。
- 对外诊断与折叠技术详情会脱敏路径、Bearer、token/password/secret/API key。旧任务只按已有证据投影，不回写状态或原始 artifact。没有可信恢复合同固定显示“当前没有可恢复的训练断点，需要重新创建训练任务。”，不出现恢复按钮。
- 训练详情沿用现有四 Tab 和 `TrainingRecoveryRuntime`；桌面将依据/可能原因/建议紧凑分栏，窄屏回到单列。缓存标识和 Training Recovery Guard 同步，正式 `VERSION.txt=42.24.356` 不变。
- 远端 HEAD `ab470e8c` 的 44 个实际 Actions 已终态：42 success、2 failure、0 running；Training Recovery Guard 与其余训练关键工作流通过。两项失败分别为 Frontend Runtime 守卫仍硬编码旧 `upload-task-center-3`，以及 ZIP Chrome 测试在标签确认模态框拥有交互焦点时点击其后方任务中心。最小测试/工作流修复已在本地完成并复验 Node 964/964、ZIP Chrome 14/14、诊断 Python 33/33，尚未获准再次 push。真实 Linux journal 权限、生产历史任务和 GPU 训练仍为 NOT VERIFIED。

## 2026-10-14｜训练任务创建反馈交接

- `TrainingSubmitRuntime` 唯一 Owner 保持不变，真实阶段合并为三步可读状态；慢请求展示同层反馈，快请求仅按钮 Loading。
- 成功只认正式 Task ID 与队列状态；网络未知会先回查同一 Task ID，查不清则提示核对并禁止盲重试。失败保留全部训练草稿。
- Node 968/968、Python 69/69、Real Chrome 1/1；1920/1440/1366/375 与 reduced-motion 通过。VERSION 42.24.356，未 push/merge/deploy。

## 2026-10-15｜重复与异常素材治理交接

- Full Audit 后可按全项目、所选组或单组人工 keeper 生成服务端冻结计划；浏览器不再负责推导或提交实际删除 ID。计划冻结 revision、SHA256、正式标注摘要及每组 KEEP/DELETE 决策，并要求一次性确认凭证。
- 同图同标注才可自动建议；同图不同标注必须人工选择，异常、未核验和多重历史引用均 fail closed。训练/转换历史、活动任务、Snapshot、算法/模型/评测记录受保护，读不到历史时阻止计划。
- 执行沿用 `DELETE_INDEX`、现有 selection/Worker/重试/取消/进度；入队与逐项删除均重验身份和引用。只删索引及对应正式标注，不删共享物理对象。治理终态会失效相关分页、训练、标签与质量缓存。
- 本地通过：Python 11/11 + 19/19、Node 970/970、Real Chrome 1/1；包含 501 删除、120 组分页、幂等、错误凭证、引用保护和 keeper 漂移。VERSION 42.24.356；CI、生产 OSS/历史数据为 NOT VERIFIED，未 push/merge/deploy。

## 2026-10-15｜训练创建反馈 CI 修复交接

- 首轮远端 Chrome 的配置错误场景证明 `training-submit-failed` 遮罩会阻断后续编辑。修复后普通失败为内联非阻断反馈；提交中、成功以及未知 POST 的安全合同未放宽。
- 同一失败用例 RED 后通过，完整 Chrome 12/12、Node 970/970。仅 styles 缓存标识升至 42.25.379，正式 VERSION 保持 42.24.356；新 CI 待验证。
- `3718807f` 的 36 个运行中 35 个成功。Frontend 唯一失败的两个真实原因（长表单失败提示越出视口、守卫仍锁定 MaterialBatch 旧 build `422403`）均已最小修复；两个启动测试仅增加权威就绪等待，styles 缓存键为 `42.25.380`。新鲜本地证据：Frontend Chrome 84/84、Training Create Chrome 12/12、Node 970/970；正式 VERSION 仍为 42.24.356，待修复提交远端复验。

## 2026-10-15｜自动资源决议与训练详情弹窗交接

- Auto 在执行 Worker 内按 host/cgroup v2、Batch、Workers、Prefetch、imgsz、有效精度、Cache 与并发联合决议；Manual 不安全即失败。启动 Trainer 前只读复核冻结 host/GPU 预算，不做隐式降档。
- 指标按任务/节点记录 host/cgroup 和进程树当前/峰值，USS/PSS 去重；无法取得时仅根 RSS。其他 PID 的 OOM 不归因当前任务。
- `TrainingRecoveryRuntime` 仍是唯一详情 Owner；居中弹窗、内部滚动、原位刷新、四 Tab、Esc/焦点/快速重开/reduced-motion 已由四档 Chrome 验证，并呈现 requested/resolved/runtime 与资源证据。
- 本地证据：Node 971/971、Python 99 passed / 1 Linux-only skipped、Chrome 4/4。VERSION 42.24.356 未改；A800/GPU、Linux journal 权限、生产与 CI 为 NOT VERIFIED，未 push/merge/deploy。

## 2026-10-15｜资源与训练详情 CI 修复交接

- 首轮远端失败仅定位到旧 `replaceChildren` 静态守卫与 Ubuntu Chrome 68px 标签宽度；现要求原位 patch、禁止旧整树替换，并显式设置 80px 标签最小宽度。
- Remote Training Runtime 原工作流新增 Ubuntu 具名 cgroup v2 与 `/proc/self/fd` 证据步骤。Windows 本地 Python 99 passed / 2 Linux-only skipped、Node 971/971、Chrome 5/5。
- 样式缓存键 42.25.382，VERSION 42.24.356 不变；最终远端 CI 和真实 A800/GPU 仍待核验。
- `39157527` Ubuntu 首跑确认旧 Linux workers=12 精确断言已失效：31 GiB 下联合 Batch/Prefetch 预算会安全收敛到 8。测试现验证 GPU 数量无关、并发预约减配与预算不超限，不固定新数值；真实 cgroup `/proc` 验证仍读取 Runner 文件。

## 2026-10-16｜独立评测图片预览专项（LOCAL VERIFIED / PRODUCTION OPEN）

- 历史无 Image ID 的规范化 Bundle 名通过 Snapshot、manifest Image ID、源 SHA256 和评测字节 SHA256 闭环恢复；同名冲突、归一化证据丢失和内容变化继续拒绝。
- JPEG/PNG/WebP/BMP 按真实格式返回 MIME；EXIF 仅产生保留原哈希的内存展示派生，保持冻结像素坐标。StorageManager.read_only 禁止预览补写正式素材元数据。
- 列表与详情统一错误码、单图重试和失败隐藏框；仅错误样本 Tab 当前页最多 24 张。Snapshot、Bundle 和历史素材名称投影复用原上限 8 的元数据缓存，文件身份/素材 Revision 变化时失效，响应逐次校验实际字节。
- Chrome 覆盖四视口、24/20k 按页请求、跨版本迟到结果、错误原因与重试。生产历史对象、OSS/A800 仍为 NOT VERIFIED；现场只读命令：`python -m scripts.diagnose_evaluation_previews --project-id ID --algorithm-id ID --version-id ID`。
- VERSION=42.24.356，静态入口缓存=42.25.384；保留先前本地 1de328cc，不推送、不部署、不改历史评测或 Snapshot。详细证据见 docs/EVALUATION_DIAGNOSTICS_P0_2026_10_12.md。
> **2026-10-31 / 42.24.451（本地完成、提交/CI 待核）**：GitHub 开发分支基线 `ce6eb5d5`。候选图/框/失败、采用/拒绝/待审、GT 历史提交记录由现有统计投影显示；短屏 CSS 收紧头部，原 Chrome 用例加 1366×768 下 24 张候选图滚动、按钮、编辑、退出。正常子进程权限 Node 1427/1427；浏览器/后端环境本地缺失，未验 Chrome 或生产。`VERSION.txt=42.24.451`，资源缓存键同步。后续逐项核最终 SHA Actions、生产 GT 当前态/OSS/大库 P95、SQLite 迁移备份回滚。完整细节见 [AI 专项](superpowers/plans/2026-10-16-ai-annotation-cleaning-scope.md)，禁止主分支合并或生产操作。
> **2026-10-31 / 42.24.452（推送/CI 待核）**：从精确 `18bebfd3` / 451（43/43 GitHub Actions success）接续，在原 CandidateStore commits journal 新增索引游标分页读、原 API 显式 `/annotation-tasks/{task_id}/gt-audit` 每页限 100 的只读当前 GT 对账、原任务详情 50/页人工核验按钮。Worker 正式写入后把已返回的版本和 digest 记录到同一 journal，旧历史和空框负样本无可信快照时明确不可证明，不再误把历史 `gt_committed` 当有效 GT。新增 unit/API/Node 回归和 452 版本缓存。尚未部署或改动生产 GT/OSS/DB；真实生产 P95、迁移/回滚和外部同步仍为 P0。完整记录见 [AI 专项](superpowers/plans/2026-10-16-ai-annotation-cleaning-scope.md)。
## 2026-11-01｜42.24.477 P0 首屏性能只读审计与缩略图 GET 元数据副作用（准确 CI 待核）

基线 `33b41bced172ad7a644e000b9ca931020a989491` / 42.24.476，实际远端 22/22 Actions success。原 Bootstrap 缓存命中仍读 HistoryProjection/TaskRepository，再共用 history_context 统计成功次数和 live jobs；训练任务页独立 `/jobs`、训练创建先渲染后异步资源与 Benchmark、Picker 默认分页加分类 GET。现有历史扫描和生命周期修复不重复。分类 SQL 计划命中已有 `ix_negative_pool_category`，50k 纯内存合成关联温 P50 41.285ms，不代表真实网络/磁盘。新真实合成历史缺 SHA 图片的缩略图 GET RED 连续两次生出两份缓存，原因是 `StorageManager.materialize` 默认补写 Material；原 Picker 缩略图 GET 仅传 `read_only=True`，在原 API 文件补回归。本地 Picker 后端 89/89、隔离性能 9/9、Picker Node 5/5 通过，推送 SHA/准确 Actions 尚待完成。完整 A-F 与边界见 `docs/performance/2026-10-29-p0-followup.md`；**ISOLATED TEST — NOT PRODUCTION VERIFIED**。禁止生产部署/GT/DB/Worker/GPU/OSS 写入、合并 main/tag/release/force push。
## 2026-11-01｜42.24.478 P0 缩略图诊断取证（CI 待验）

唯一分支从已核 477 `16a1f07a507b9fa91f87df97667e3abc0ee7fb05` / 23/23 Actions 接续，审计 Bootstrap 历史/Task 分页仍为每次真实读取，不重复历史优化。发现实际 v62 训练素材缩略图 GET 无诊断头（临时 PNG HTTP200 RED），和 476 负样本分类问题路径不同。原性能诊断仅增加精确 GET、默认关闭、1/32 抽样；原 Picker 缩略图记录锁等待/素材物化/图片处理与缓存计数，所有阶段仅匿名标量。四并发合成 GET + 人工 250ms 物化延迟只生成一次，证实锁串行可测，但不证明生产 30s Stalled。原诊断测试补真实冷/温及并行回归。完整 CI/Chrome、新 SHA 待核，不部署生产/改正式素材/GT/Worker/OSS/DB，不合并 main/tag/release/force push。**ISOLATED TEST — NOT PRODUCTION VERIFIED**。
> **2026-11-02 / 42.24.485 CI 红灯单测隔离纠正**：上一 484 精确 `d4bb6012...` Actions 45/47 通过；两个 AI Annotation Recovery（push+PR）的 Ubuntu/Windows 共同失败，是新单测 `monkeypatch.setattr("app.material_store")` 在不安装 FastAPI 的精简 CI 触发整个 app 导入。复用原单测 `ModuleType("app")` 的局部注入后，以独立 Python 3.12 安装原 CI 依赖完整运行同一三文件命令 **105/105 pass**，未放松旧断言，未更改运行时代码或正式 GT。用户确认人工补审要同时支持**全部、勾选批量、单张**；既有按最多 50 张审核写 GT 的 `review-negative`、任务级 `confirm-negatives`、筛选选择状态可复用，但缺完整人工批量确认 UI 和可恢复的安全范围，不得将 485 误报为该功能已完成。新 SHA CI/Chrome 待核，不部署/改生产数据。详见 `docs/performance/2026-10-29-p0-followup.md`。
> **2026-11-02 / 42.24.487 跨页与可恢复人工补审（新 SHA CI 待验）**：唯一分支原 HEAD 486 `feb5f8254aadeed485251b02475a7f491e5eaa74`，完整 Actions **38/38 success**。487 在原训练兼容性 UI 先服务端冻结明确勾选/全筛选/全问题范围，再显示总数、可补审、其他阻塞和人工责任确认；后续最多20张/前端批、API上限50，可暂停、同浏览器刷新恢复，失败/阻塞分页查询，最终原训练草稿保留并强制重新预检。新增 `platform_core/training_scope_review_plans.py` 的小型持久计划（非新 Worker、非新 GT owner）及 `/review-scope-plans` 创建/详情/结果/执行路由；来源与 GT 逐图CAS、服务端真实缺失 code、账号身份、原 `save_annotation` 证据、崩溃后审计对账，只有 `partial_review_scope` 能改变正式 GT；AI 无结果绝不能当负样本，其他冲突不能一次确认。Python46/46、完整Node1467/1467；新增真实 Chrome 暂停恢复/跨页用例已纳 CI，运行结果待准确新 SHA。真实生产21k/网络排队与GPU、OSS和三视口视觉仍未验证。无生产/数据操作，不合并main、tag、release、强推。
> **2026-11-02｜42.24.488 转换治理接续（开发中）**：先核开发分支远端 487 `377e95b3319eca0f350f8d014843a084f98f1a00`，其准确 39/39 GitHub Actions success，生产已知 485 未改。488 已定点修改指定版本的 SQL 定向解析、动态字典/具体资源的芯片状态真实证据、SDK 检测过期 UI/合同、多 Web 检测锁/CAS、原子保存与精确 opt-in Server-Timing；合同/SDK/原 Worker/GT/OSS/发布语义不变。最终测试/CI/远端 SHA 以实际回执为准。唯一详细专项在 `docs/MODEL_VERSION_CONVERSION_GOVERNANCE_2026_10_28.md` 顶部。生产 HAR 30s Initial connection、真实 SDK/设备和 P95 均未验。禁生产操作、merge main、force push、tag/release。
> **2026-11-02｜42.24.489 过期转换资源的可恢复性**：488 `eb84b27fd2dc550821800f066219bcd7947b2804` 真实 Remote Conversion Runtime CI 4/4 jobs success；488 资源下拉只列 ready 导致已有过期/待检资源无法原弹窗重检。489 仅在原生转换 UI 把同目标全部已配置资源设为可选检测对象，但仍只让有效 ready+后端合同允许创建；保留选择/芯片，显式检测后刷新。Node 过期恢复与离线门禁30/30，完整 Node/489 CI 待准确新 SHA 验收；生产 485 未部署，SDK/板端/生产 P95 未验，详见唯一专项顶部。
> **2026-11-02｜42.24.490 SDK 探测网络异常可恢复**：准确开发分支 489 `516ff3955c075dcbfa682542e78754dcf122df89`，488 49/49 GitHub Actions success。490 对原 `refreshVersionConversionResources428(true)` 主动 SDK 检测 POST 增原有30秒 Abort/取消，避免 TCP/TLS/网关挂起让弹窗无尽 Loading；检测执行仍由服务端，结果待确认可刷新或手动重试，SDK/芯片状态不因网络错误虚构为不兼容。专项 Node31/31；完整新 SHA CI 待验，生产485未部署，真实SDK/板端/P95未验。
## 2026-11-04｜ZIP 原图与母模型专项接续（进行中）

> **2026-11-04 最新状态**：最后代码提交 `f1f7e75f4158a7b92d806aa2b489e387b4272486` 的 **20/20 GitHub Actions 全绿**，包含新增安装 Runner 双平台、真实路由挂载合同和远程训练 Windows 缓存回退。原图 ZIP、指定 Agent 母模型安装与 SHA 任务回执、远程首训优先复用已安装副本已写入长期分支；正式 PT 校验、GPU 首个 Epoch、4070 网络/磁盘和 Chrome/P95 现场验收仍需完成，生产不动。具体需求/进度/UAT 唯一台账见相邻专题文档。

> 2026-11-04 最新：上一稳定远端 `4de9090` 的 Actions 已核对 20/20 success；当前增量新增真正的 `MODEL_INSTALL` Agent 任务路径、管理端单层安装/取消、哈希流传输/本地原子落盘/回执挡板。103 项定点 Node 测试与 Python 语法通过；新 Python API/节点测试与 CI 尚待运行；不得误报已在 A800/4070 成功安装或首训。详见完整专项进度文档。

上一批增量已推送远端 `653a33cd`；新一批代码增加 Agent 授权目录的非阻塞/有界 `.pt` 发现、管理端原有扫描缓存模型的显式登记、节点清单单层 UI 与独立 5 项扫描测试。严禁将 Agent 心跳的 `DISCOVERED_UNVERIFIED` 解释成训练可用性；跨节点安装、Worker 首训、全量 CI/浏览器和真实性能未完成。详见 `PROGRESS_ZIP_RAW_PT_MOTHER_MODEL_2026_11_03.md`。

唯一分支 `feature/external-algorithm-publishing`，起点 `5e708bc4`。本轮实现内容、缺口、回归命令见 `docs/PROGRESS_ZIP_RAW_PT_MOTHER_MODEL_2026_11_03.md`，需求和 UAT 见相邻文件。禁止误称已完成跨节点安装或 GPU 首训：本轮新增了控制端资产登记/可选 bubblewrap 校验和首次训练安全挡板，Agent `model-upload` 实际执行器仍缺；当前验证容器 `bwrap` 无 namespace 权限，Python API 依赖不齐，完整 Node 受 `@uppy/core` 缺失影响。先恢复环境依赖执行现有与新增测试，再补 Agent 受控模型发现/安装、持久任务恢复、真实 Ultralytics 8.4.127 兼容实测、浏览器/性能；仅长期分支提交，不部署生产。

## 2026-12-01 P0-A 新畅联历史权重下载与资产闭环（当前最新接续点）

- 分支 `feature/external-algorithm-publishing`，VERSION `42.24.592` 未改。
- 本轮授权范围仅 P0-A；P0-B（外部 PT 训练基座）、P0-C（外部转换产物进转换历史）、
  P0-D（外部版本退役 Saga）**未启动**；新畅联外部版本删除/回退 HTTP 409 保护保持不变。
- 代码与设计/需求/验收记录见 [P0-A 专项](EXTERNAL_ALGORITHM_P0A_WEIGHT_ASSET_20261201.md)；
  接续入口见 [AI_DEVELOPMENT_HANDOFF](architecture/AI_DEVELOPMENT_HANDOFF.md) 顶部条目。
- 关键改动文件：`platform_core/external_algorithm_platform.py`（计划/分类/入队/补偿/内容身份）、
  `platform_core/external_weight_download.py`（内容寻址缓存）、
  `platform_core/external_weight_tasks.py`（Scheduler 契约与 recover）、
  `platform_core/external_algorithm_auto_sync.py` + `task_worker.py`（心跳补偿注入）。
- 尚未验证：真实新畅联同步/下载、真实 OSS 上传与删除、Linux PT 沙箱、生产与真实 GPU。
- 下一步（需新授权）：P0-B 先解决训练归档 CAS 把 `base_version_id` 当作 `current_version_id`
  期望值的问题，再改前端默认基座与排序；P0-D 需要先落持久化删除意图。

### 2026-12-01 P0-A 验收整改（R01–R07）

- 代码 SHA `1d1b6ed30f15536367b739b01d89cb59f3a4dd5e`，分支未变，VERSION 未改。
- 整改内容见 [P0-A 专项 §7](EXTERNAL_ALGORITHM_P0A_WEIGHT_ASSET_20261201.md)：
  PT 安全优先闸门（不再普通加载未验证 PT）+ 训练/转换准入要求 `pretrained_ready`、
  批次推进与失败额度分离、Artifact 全身份与文件指纹、缺登记补登记与 OSS 成功收敛、
  已发布本地模型零下载复用、demand revision 与回执补建、`recover()` 拒绝伪造结果、
  下载期间远端身份 CAS。
- 尚未核验：该 SHA 的 GitHub Actions；真实新畅联/OSS/GPU/生产未触碰。

### 2026-12-01 G0/G1/G2 收口

- G0 `13685aaf`：解除三份受保护文档的错误跟踪并加 `.gitignore` 精确规则；`746253a4`
  历史保留（未重写），本地哈希未变。新增纪律：只暂存精确路径并核对
  `git diff --cached --name-status`，同时核对哈希与跟踪状态。
- G1 `7abf0eea`：CI 失败根因为测试注入过时（`AnnotationRepository` →
  `open_annotation_repository`），仅改测试。
- G2 `bf2a141f`：G2-1 同步证据保留与内容变化失效；G2-2 PT 准入绑定 SHA/size；
  G2-4 复用/补登记/重试统一远端身份 CAS。**G2-3、G2-5 未完成**。

### 2026-12-01 第六轮收口

- 修复 Remote Conversion Runtime `imported-pt-onnx`：fixture 补真实 `pretrained_sha256`/
  `pretrained_size_bytes`，未跳过真实 ONNX 转换与资产登记断言。
- `pt_model_inspection.verify_checkpoint_bytes()` 成为训练与转换共用的字节安全合同。
- 归档 lane 失败排序 + `lane_turn` 交替，budget=1 时下载与归档都能推进。
- 恢复证据：新格式必须严格绑定 request 摘要与 demand revision。
- 专项文档第五轮自相矛盾已纠正；定向 213 passed；CI 与真实环境未验证。

### 2026-12-02 P0-B/P0-C 验收补缺

- CAS：`algorithm_sql_store` / `algorithm_postgres_store` 只比较 `expected != persisted_current`；
  `training_tasks.finalization_cas_state()` 三态，缺失字段 fail-closed。
- 前端：`native-training.spec.ts` 补 `base-resolution` 夹具（NO_HISTORY）+ 消费断言；
  `TrainingCreate.vue` 恢复草稿后重新断言权威基座。
- 转换历史：`ModelArtifactRepository.list_external_imports()` SQL 分页 + COUNT；前端四态（失败/被状态筛选/
  空/有数据 + has_more）。
- 文档：专项文档顶部加权威状态摘要；versionNo 合同核实与 D0 并发设计已记录。
- 未完成：CI 按准确 SHA 核验；P0-D D1–D12 未启动；409 保持。

### 2026-12-02 第三轮精确整改

- CAS：`persisted_current_version_id()` 成为唯一 CAS 身份来源（创建、归档前检查、旧版归档）。
- 夹具：`test_scenario_model_eligibility` 补 `reference_version_id`，`TRAINING_CAS_EVIDENCE_MISSING` 保留。
- B3：`baseMode` 三态重置草稿基座 + NO_HISTORY Playwright 用例。
- C4：`import_page/import_page_size` 独立分页、`imported` 选项、520 条真实 SQLite 验证。
- 文档：`versionNo=string`；D0 `revision()` = Store 级，需先设计算法级 fence。

### 2026-12-02 第四轮最小补缺

- 旧版归档入口 CAS fail-closed（缺失/非法/空串三态，建目录前判断，幂等保留）：`tests/api/test_legacy_archive_cas.py`。
- publish 工作流补 `pyyaml`；三个新测试加入 path 触发与 pytest 清单。
- C4：`search()` 重置 `importPage`；520 条记录全页遍历断言。
- 文档：权威摘要与历史快照边界、versionNo=string（格式/唯一性仍 NOT_CONFIRMED）。
