# 旧问题清单第一批 · 上传期间训练页面读取基线（2026-12-19）

**基线 SHA**：`5c286585ba0f4125dc5112d15b3949f41ebc4dcd`（D 提交；VERSION `42.24.592`）
**边界**：`LOCALLY_VERIFIED / STRUCTURAL_ONLY`；生产/真实并发 SLO 与浏览器目视均 `NOT_VERIFIED`。

本轮只交付可重复的诊断与小型隔离基线，不修改缓存、超时、调度、线程池、训练/导入业务或生产配置。

## 1. 实际调用路径与触发时机

| Vue 入口（实际请求点） | API | Owner/读取内容 | 触发 |
|---|---|---|---|
| `frontend/src/api/model-browse.ts` `modelBrowseApi.algorithms`，算法库加载 | `GET /api/v12/projects/{p}/algorithms?summary_only=true&asset_view=true&library_view=true&page_size=20&page=1` | 算法目录公开摘要投影（`algorithm_catalog_service` / `algorithm_repository` / SQLite） | 算法库列表加载、查询、刷新、翻页、返回算法库 |
| `frontend/src/app/TrainingCreate.vue` `load()` | `GET /api/v12/projects/{p}/algorithms/{a}` | 单个算法训练资产详情（算法目录/Task version 引用） | 打开训练创建且已选算法 |
| 同上 `load()` | `GET /api/v63/external-algorithm-platform/projects/{p}/algorithms/{a}/pretrained-bases` | 外部算法平台基座/母模型候选（`external_algorithm_platform.py`，复用算法目录与资产登记） | 打开训练创建（与详情同一 load） |
| 同上 `load()` | `GET /api/v63/external-algorithm-platform/projects/{p}/algorithms/{a}/base-resolution` | 训练基座版本解析（外部平台/算法版本、PT/基座继承解析） | 打开训练创建（与详情同一 load） |
| `frontend/src/app/training-api.ts` `loadTrainingBenchmark`，`TrainingCreate.vue` `load()` | `GET /api/v12/projects/{p}/algorithms/{a}/benchmark-reuse` | 固定 Test 基准复用资格（算法版本/报告 Owner） | 打开训练创建；失败按可用性降级 |
| 同上 `loadTrainingOptions` | `GET /api/training_options?project_id={p}&algorithm_id={a}` | 训练配置/目标/预设，`app.training_options` 及 training create 依赖 | 打开训练创建，选项刷新 |
| 同上 `loadTrainingDevices` | `GET /api/v62/training-devices` | `runtime_catalog_api.py` 运行时目录/设备资源探测 | 打开训练创建；不是算法版本列表的逐行请求 |
| `loadTrainingRecommendation` | `GET /api/system/recommendation` | 运行时推荐策略（worker/节点证据） | 训练创建读取推荐（非逐行） |
| `frontend/src/api/training-reader.ts` `trainingReaderApi.tasks`，`TrainingTasks.vue` | `GET /api/v62/projects/{p}/tasks?reader_view=true&limit=20&wall_view=true` | `task_runtime/query_api.py` → `TaskRepository` 任务分页/计数 | 打开训练任务、筛选、刷新、翻页 |
| `TrainingReader.listTrainingJobs` 旧兼容读 | `GET /api/projects/{p}/jobs?summary_only=true` | 旧 Jobs 摘要投影/训练历史索引 | 旧 Vue/兼容列表仍可用，非当前训练任务主列表 |
| Overview/旧 `bootstrap/snapshot` 已知路径（非当前两个训练页主请求） | `GET /api/v53/bootstrap/snapshot?preferred_project_id={p}` | `app.v53_bootstrap_snapshot` / Snapshot 域缓存 | 首屏/旧入口；作为旧路径参照采样 |

前端两个页面是独立入口：`TrainingTasks.vue` 不请求训练创建设备/选项；`TrainingCreate.vue` 只在选择算法后读取详情、基座、选项、设备和基准。D 不增加列表逐行请求，也不把旧 Snapshot 偷换成当前训练页主路径。

## 2. 诊断覆盖与复现

`platform_core/performance_diagnostics.py` 现有 opt-in ASGI 中间件保留 `total_ms`、`headers_ms`、SQL 累计、阶段、`response_bytes`；本轮只增加实际训练读取路由的固定低基数标签、`upload.zip`/`upload.images`，并在 server trace 增加无内容的 `request_bytes` 计数。没有新增诊断系统、探针或日志中的输入/SQL。

复现（每次新进程、全新系统临时数据目录；不接触生产目录）：

```powershell
python tools/benchmark_training_upload_reads.py --scenario idle --output test-results/performance/d-first-batch-idle.json
python tools/benchmark_training_upload_reads.py --scenario image-upload --output test-results/performance/d-first-batch-image-upload.json
python tools/benchmark_training_upload_reads.py --scenario zip-import --output test-results/performance/d-first-batch-zip-import.json
```

环境：Windows 11 `10.0.26300` AMD64，16 逻辑 CPU，Python 3.12.7；FastAPI `TestClient` 同进程 ASGI。每个场景独立 fixture：1 项目、1 算法、0 版本、1 条 terminal 训练任务、1 张真实 128×128 JPEG 种子素材。每个场景 11 个 GET ×（1 冷 + 3 暖）=44 个实测请求；三个场景共 132 个 GET。每个接口样本仅 4 个，**不下 P95/P99 或 SLO 结论**。

- 普通图片上传中：独立线程发真实 multipart `POST /api/projects/{p}/images`（128×128 JPEG）；在请求体到达路由之后、真实 ingestion owner 执行之前用测试专用 gate 停住，期间读同一组 GET。gate 等待是合成的（最终 run 9325.139 ms），不可当上传业务耗时；释放后真实 owner 154.31 ms（单样本）。
- 后台 ZIP 导入中：通过真实 `TaskRepository.create` + `claim_next` 持久化一个 `MATERIAL_IMPORT` RUNNING/leased 任务；**没有启动真实 ZIP 解压/入库执行器**，因此 CPU/磁盘/队列竞争不是真实复现。
- 旧 Snapshot 路径冷样本返回的是真实 `503 BOOTSTRAP_PENDING`，后 3 次为 200；保留原状态，不把冷样本算成功。

## 3. 实测（服务端完整 trace `total_ms`，毫秒）

表项为：`冷 / 暖最小–暖最大`；每格三暖样本。请求表为 GET，响应字节为实测 `response_bytes`。

| 接口（response bytes） | 无上传 | 普通图片上传中 | 后台 ZIP 导入中 |
|---|---:|---:|---:|
| algorithms (788) | 22.61 / 17.42–32.73 | 23.12 / 13.98–36.17 | 24.25 / 14.00–41.65 |
| algorithm_detail (393) | 12.09 / 5.29–14.94 | 12.46 / 6.36–19.54 | 11.75 / 6.54–22.13 |
| pretrained_bases (22) | 178.02 / 5.19–15.07 | 176.53 / 5.62–17.12 | 160.45 / 5.89–15.95 |
| base_resolution (358) | 14.90 / 6.29–12.46 | 13.62 / 5.37–13.90 | 12.99 / 6.79–17.60 |
| benchmark_reuse (88) | 27.90 / 5.75–19.41 | 15.66 / 4.73–14.72 | 19.12 / 5.38–15.57 |
| training_options (1745) | 79.91 / 33.24–75.27 | 41.34 / 33.13–85.29 | 41.16 / 31.50–74.61 |
| recommendation (373) | 11.10 / 10.22–15.39 | 11.28 / 8.78–11.35 | 11.06 / 11.09–17.04 |
| training_devices (1203) | 2168.57 / 2045.57–2118.99 | 2024.56 / 2077.96–2119.42 | 2089.18 / 2005.35–2073.98 |
| tasks (1103) | 31.45 / 11.95–18.64 | 21.27 / 11.70–13.95 | 25.74 / 11.22–19.11 |
| legacy_jobs_summary (569) | 15.04 / 12.23–18.04 | 17.13 / 11.04–15.44 | 12.82 / 10.59–16.05 |
| legacy_snapshot (474) | 2.80* / 16.47–20.10 | 2.58* / 15.16–26.30 | 2.77* / 16.37–21.45 |

`*`：冷样本为 `503 BOOTSTRAP_PENDING`，其余 3 次暖样本 200；该行不计为冷读取成功。

**结果边界**：每个场景的 10 个当前训练页/兼容读取接口 40/40 为 200，旧 Snapshot 3/4 为 200（1 次真实 pending 503）；132 个实测 GET 中 129 次 200、3 次 503，观察到 0 次客户端超时/abort。响应字节固定如上；GET `request_bytes=0`。最慢的稳定接口为 `training_devices`，三个场景暖样本约 2.005–2.119 s，且此接口只有总耗时，SQL/阶段未测（`sql_cumulative_ms=null`）；其余暖样本最大值约 85 ms。`pretrained_bases` 冷读约 160–178 ms、暖读约 5–17 ms，缓存命中机制未单独确认。训练选项 SQL 累计冷读约 15–53 ms。样本不足以声称差异显著或 p95/SLO。

上传场景的服务端 trace：`request_bytes=1166`、`response_bytes=1153`、`sql_cumulative_ms=27.5946`；总 trace 9480.719 ms **包含 gate 的 9325.139 ms 合成等待**，释放后 owner 154.31 ms。上传 POST 真实返回 200，`uploaded_image_ids` 1 条。真实浏览器瀑布、取消/超时、上传传输分段、队列等待、event-loop lag、CPU/RSS、真实后台 ZIP 执行、数据库锁等待均 `UNKNOWN`/`NOT_VERIFIED`（没有填 0）。

## 4. 观察 → 最慢证据 → 仍未知 → 下一次最小测试

1. **观察**：小型隔离场景里，除 `training_devices` 外训练页 GET 均为低百毫秒内；`training_devices` 连续三次场景都约 2.1 s。
2. **最慢证据**：该接口的 `server_total_ms` 约 2.0–2.17 s，`sql_cumulative_ms=null`，只有 total/headers；它是外部进程探测路径的可疑面，不是已证明根因，更不是上传导致超时的证据。
3. **仍未知**：上传 gate 不执行真实 ingestion，ZIP 只有 RUNNING/lease 行，无真实执行器；不能用本地小样本解释生产上传期间超时。需要真实浏览器和真正并发执行证据。
4. **下一次最小测试**：用现有 GitHub-hosted acceptance 的隔离环境，跑一次真实浏览器 waterfall（同请求组、状态码、取消/超时、请求响应字节、实际上传与后台 ZIP 执行），保留原始冷/暖样本并让执行过程自然并发；不重跑本机重型作业。

## 5. 现有 CI 边界（本批未触发、未本地替代）

| 现有入口 | 既有 Job | 本批状态/缺失 |
|---|---|---|
| `.github/workflows/zip-processing-10k-acceptance.yml` / `tools/accept_zip_processing_10k.py` | `genuine-10k-processing`（30min）、`representative-server-zip`（45min） | 本批 D 改动不匹配其 push path；未手动 dispatch、未本地运行。缺真实 10k/多成员并发训练页读取对照、浏览器瀑布与取消字段；`NOT_VERIFIED`。 |
| `.github/workflows/zip-import-durable-runtime.yml` | `contract`（Ubuntu+Windows）、`backend-persistence`、`real-chrome-refresh` | 本批 D 改动不匹配其 push path；未 dispatch。缺真实上传/ZIP 执行并发期间的浏览器刷新与读请求样本；`NOT_VERIFIED`。 |
| 生产/SLO | 无授权生产入口 | 未执行；`FIELD_ACCEPTANCE=BLOCKED / 独立授权`，`NOT_VERIFIED`。 |

旧 run 的 ZIP 吞吐和上一 SHA CI 均不能替代本基线的三个场景，本报告不以它们声明结果。

## 6. 第二阶段：真实入库/ZIP Worker 并发与旧版菜单 CI 诊断（2026-12-19）

> **补验更正（同日晚，§7）**：本节（schema v2）的 21 个读取与“HTTP handler/Worker 进程整体窗口”的交集只是**粗窗口**：`upload_http_window` 按浏览器响应减去 Server-Timing≈HTTP 处理区间，`zip_worker_lifetime` 含启动/claim 等；它们**不能**证明与真正的 Material/Annotation 写入或 ZIP `import_write` 相交。正式业务阶段、身份绑定和对齐后的重叠证据以 §7（schema v3）为准；§6 的本地数值保留为初次小样本历史记录，不作并发写入结论。

- **开工基线**：`7bff2aae1b804c8c6fa415c3d5e78dd21eeb427a`；E 诊断 commit `47dc42115ffd1d3d150d99fe25372157a4193c7b`；D 诊断/基线 commit `ec3f852e3d7c218d2935844f0a63e8a925a9ad47`；VERSION `42.24.592`。本章数据来自已提交 D 源码 SHA 的隔离本地小样本（Windows `win32/x64`、16 逻辑 CPU、Node `24.22.3`、Chrome `159.0.8154.108`、隔离 Uvicorn 单进程、`MC_PERFORMANCE_DIAGNOSTICS=1`），**`LOCALLY_VERIFIED_SMALL / HOSTED_PENDING`，不是 GitHub-hosted CI 结果、生产或 SLO**。没有修改缓存、超时、设备探测行为、SQLite Owner、后台调度、页面加载顺序、SLO 门槛或生产数据。

### 6.1 E · 旧版行尾菜单红灯：原失败证据与诊断复验

- 复核 run `50478769309`（`Frontend Runtime Stabilization`，`run_attempt=1`）、job `155756129337`（`browser-navigation (3)`，`run_attempt=1`，`conclusion=failure`）、head/base SHA `7bff2aae1b804c8c6fa415c3d5e78dd21eeb427a`；147/148 通过，仅 `tests/browser/row-action-menu.spec.mjs:61` 断言 `<100 ms` 收到 `117.79999999998836 ms`。原 job log 与 shard-3 artifact（artifact id `17306578051`）已读取。
- **失败位置定位**：失败 trace 只有首轮 `Set viewport size`、`Evaluate locator('.entity-more summary')`、菜单挂载/截图调用及一次失败断言；`after-1920.png` 与首轮顺序证明失败视口是 **1920×1080**。该次测量前已有 `Tracing.start`，但原用例只在循环成功结束后才 `Tracing.end` + attach，失败时 `menu-performance`/Chrome trace 均未留档。因此原失败样本里：click 返回/挂载、两次 rAF、布局、字体阻塞、>50 ms 长任务分段均 **UNKNOWN**（不填 0）。原 trace 的 screenshot 步骤（在 117.8 ms 测量之后）日志显示字体等待约 **0.897 ms**（`waiting for fonts to load…`→`fonts loaded`），不纳入断言计时，不能当作本次慢因。
- **代码对照**：`git diff 7f571144..7bff2aae -- static/modules/row-action-menu.js static/modules/algorithm-list-runtime.js tests/browser/row-action-menu.spec.mjs` 为空；`installRowActionMenu()` 有 `win.RowActionMenuRuntime` 早返回且只在 `static/main.mjs:75` 调用一次；click 由安装时唯一的文档捕获监听委托到 `open()`。没有稳定复现或 trace 证明重复绑定/不必要布局的代码证据；未做产品菜单改动，**E 记为偶发/待定位证据，不判定 runner 抖动或产品回归已定论**。未触发同 SHA 的 GitHub 单 job 重跑。
- **新增诊断留存（不改断言）**：E commit 在 `row-action-menu.spec.mjs` 的原首开测量内记录每视口 `clickReturnMs`、`MutationObserver` 观察到菜单挂载、两次 rAF 时间戳/间隔、`PerformanceObserver` 长任务（含 supported 标记，缺失为 null/UNKNOWN）、字体前后状态与 CDP `TaskDuration/ScriptDuration/LayoutDuration/RecalcStyleDuration/LayoutCount/RecalcStyleCount` 增量；在原断言前 `console.log` 并 `info.attach` 当前视口原始样本，在 `finally` 结束并 attach Chrome trace（成功才 attach 的旧缺口补齐）。**未增加热身、未改 100 ms 门槛、四视口、字体/尺寸、键盘焦点、请求次数断言、未改菜单运行时代码**。
- **本地最小定向复验**：`npx playwright test tests/browser/row-action-menu.spec.mjs --grep "row menu: measured response, viewport, keyboard and single owner"` → **1 passed**，1 worker，8.5 s；此前 Codex 同用例四档 23.2/25.9/25.8/25.7 ms 仍为独立先前证据。本次新增诊断后的四档首开总时长（1920/1440/1366/375）：**19.8 / 24.5 / 25.8 / 20.9 ms**；click 返回到第二次 rAF 的四档：click 同步返回 3.4 / 1.4 / 1.5 / 2.0 ms（返回时菜单已挂载，含 `open()` 首次创建/append/popover/position；更细 DOM 插入边界不可单列 UNKNOWN，MutationObserver 回调 3.6 / 1.5 / 1.6 / 2.1 ms 只是上界），第一次 rAF 在 3.8 / 7.3 / 8.2 / 2.9 ms，第二次 rAF 完成即总时长；第一到第二 rAF 间隔 16.0 / 17.2 / 17.5 / 17.9 ms。四档 layout duration 0.545 / 0.234 / 0.230 / 0.254 ms、style recalc 1.278 / 0.624 / 0.634 / 1.143 ms、TaskDuration 9.779 / 6.758 / 7.527 / 10.598 ms；长任务支持且 **0 条 ≥50 ms**；字体测量前/后均 `loaded`（本地没有字体等待）。此数值只证明本地此次复跑分段，不反推原 CI 117.8 ms 的分段。

### 6.2 D · 固定低基数设备探测分段与三场景浏览器原始证据

- **诊断代码**：`runtime_catalog_service.py::training_devices` 在既有 `performance_diagnostics.measure` 下分开记录 `training.devices.environment_locate` 与 `training.devices.probe_total`；`training_devices.py::probe_training_devices` 记录真实 `subprocess.run` 的 `training.devices.probe.subprocess`、stdout/JSON 解析的 `training.devices.probe.parse`，`discover_training_devices` 的结果变换记录 `training.devices.result_transform`。采集开关关闭时 `measure` 原样 no-op；名称固定低基数，不写命令行、路径、输入/秘密、请求体或模型信息；API 路径/返回 JSON/HTTP 状态未改。定向测试 `python -m pytest -q tests/api/test_platform_performance_diagnostics.py tests/unit/test_training_resource_contract.py` 包含新增 test 的固定阶段/不泄露路径断言：新增后两文件通过（44 passed,1 skipped）；另三文件合跑有一个与本改动无关的 Windows 主机参数失败 `manual_workers_are_not_coupled_to_batch`（Windows 最多 4 loader workers），不作为本批证据。
- **新增 hosted 入口（仅接入既有 workflow）**：扩展既有 `.github/workflows/zip-import-durable-runtime.yml` 的 `real-chrome-refresh` job（没有新 workflow、没有手动 dispatch、没有本地压测）：追加 `tests/browser/training-ingestion-read-baseline.spec.mjs` 单测并上传其 `training-ingestion-baseline.json` 原始 artifact。新增 `tools/seed_server_zip_baseline_fixture.py` 只复用现有 `TaskRepository / ArtifactStore / StorageSourceRepository / ImportCandidateStore`，**不是第二套业务 Owner**。代码里的 ZIP Worker 入口是既有 `task_worker.py --roles storage --once` 独立子进程（先扫描/确认、第二个进程真实执行并写终态），不使用 v19 浏览器线程 Worker 冒充独立进程；上传场景才走真实 Uppy 与 `POST /api/projects/{p}/images`。
- **摆放与单项规模**：每个场景一个全新隔离项目（同构：1 算法、0 初始素材、0 初始训练任务、相同版本/配置）；每场景固定页面动作：打开 Vue 算法库、训练任务、直接 `TrainingCreate` 路由（`?algorithm=`），使用同一 Chrome/Node 与 Uvicorn 单进程；关闭诊断开关的普通行为由既有测试保证。D 基线原始 JSON 大小 53,804 bytes，位于本地忽略的 `test-results/training-ingestion-read-ba-7e906-d-real-ZIP-Worker-execution/training-ingestion-baseline.json`；CI 将上传为 `training-ingestion-read-baseline-<SHA>` artifact，不提交生成物。**仅 1 轮/场景，不下 P95/P99/SLO，不外推生产上传事故**。

| 场景 | 实测 fixture / 真实工作 | 浏览器可操作时间 / API 成功·失败·未完成 | 设备探测服务端分段（ms，三同构场景） | 并发重叠 |
|---|---|---|---|---|
| 空闲对照 | 1 项目、1 算法、0 初始素材/任务 | algorithms 1128 / tasks 287 / create 2561 ms；21/21 GET 200，0 requestfailed，0 测量末 pending；响应字节 783/453，create 各端点见原始 JSON | total 1963.355；env_locate 0.442；probe.subprocess **1960.642**；parse 0.030；transform 0.020；probe_total 1960.725 | 无上传/Worker，设计对照 |
| 普通图片真实入库（Uppy Chrome + 原 HTTP Owner） | 80 张 128×96 JPEG；Uppy 两个真实 multipart POST（64+16），均 200；回执两批 SUCCEEDED、manifest/prepared 64+16、failed 0、material_total 80；素材库读回 total 80；server total 1295.302 + 385.367 ms、SQL execute 230.079 + 68.653 ms、响应字节 63,676 + 16,060；浏览器请求端到端约 1306/393 ms | algorithms 464 / tasks 307 / create 2564 ms；读取 API 21/21 200，另有 2 上传 POST 200；0 requestfailed/未完成；响应字节 783/453 等如上 | total 1914.775；env_locate 0.703；probe.subprocess **1912.487**；parse 0.032；transform 0.021；probe_total 1912.575 | 浏览器读取与服务器处理窗口（total=headers time；两次）重叠 **21 个 GET（algorithms 5、tasks 5、create 11）**；witness/窗口在原始 JSON `overlapWithOwnerHandler` |
| ZIP Worker 真实执行（持久 TaskRepository + 独立 `task_worker` 进程） | 300 张实际 32×24 JPEG ZIP；首 Worker exit0（scan 25,811 ms）→确认 selected_count 300→第二独立 Worker exit0（真实导入窗口 2,526 ms）；scan candidates/importable/selected 300、duplicates 0、imported/indexed 300、failed 0；终态 SUCCEEDED/attempt 2/progress 100；素材 total 300。原 `import-timings`：extract_duration 13,994.08、publish_duration 16.15、scan_duration 10,451.2、resolve_duration 17.61、phase_total 24,479.04 ms（扫描阶段；第二 Worker 的真实索引入库耗时以进程窗口 2,526 ms 和终态读回为证，未将其混入扫描阶段） | algorithms 437 / tasks 279 / create 2588 ms；读取 API 21/21 200、0 requestfailed、0 测量末 pending；响应字节同组 | total 1953.182；env_locate 0.366；probe.subprocess **1951.372**；parse 0.030；transform 0.018；probe_total 1951.455 | 与第二 Worker 进程真实起止窗口重叠 **21 个 GET（algorithms 5、tasks 5、create 11）**；不是仅 RUNNING 行/等待：Worker exit0、独立执行、终态 SUCCEEDED 且 300 条读回；窗口和逐请求 witness 在原始 JSON `overlapWithWorkerProcess` |

- **同组读取原始值（不取 P95）**：可操作时间 `[algorithms] 1128/464/437 ms`（idle/upload/zip，同序；首个空闲场景是最先打开的首次浏览器运行，存在客户端冷启动影响）、`[tasks] 287/307/279`、`[create] 2561/2564/2588`。server total 同组代表端点：algorithms 62.263/29.191/24.964，tasks 16.456/12.593/10.981，training_options 47.301/48.775/47.333，training_devices 1963.355/1914.775/1953.182 ms；pretrained_bases 15.509/17.922/13.402，base_resolution 14.242/20.475/14.259，benchmark_reuse 18.519/27.711/22.521。逐条 63 个读取 API 样本均 200；`requestfailed=0`、`still_pending_at_measurement_end=0`、无取消/超时。**80/80 上传成功成员、0 失败；ZIP 300/300 入库成员、0 失败。** 原始逐请求时间/status/bytes/Server-Timing、回执、Worker 时间都在上述 JSON。

### 6.3 三个问题与下一步

1. **设备读取慢在哪段**：三次隔离读中 `/api/v62/training-devices` 的 server total 为 1963.355 / 1914.775 / 1953.182 ms；其中 `training.devices.probe.subprocess` 为 **1960.642 / 1912.487 / 1951.372 ms，占 99.86% / 99.88% / 99.91%**；环境定位 0.442/0.703/0.366 ms，解析 0.030/0.032/0.030 ms，结果变换 0.020/0.021/0.018 ms，probe_total 1960.725/1912.575/1951.455 ms。稳定大头是**真实训练 Python 子进程执行/等待**，不是环境文件定位、stdout 解析或结果变换；子进程内部 torch/ultralytics import 与 CUDA 探测各自耗时尚未细分，**UNKNOWN**。没有证据把上传或 ZIP CPU/IO 归因为设备探测慢。
2. **训练创建首屏是否在等它**：是。`TrainingCreate.vue::load()` 在 `ready=true` 前 `await Promise.all([loadTrainingOptions, loadTrainingDevices, loadTrainingBenchmark])`，设备返回才渲染可操作表单；三场景 create 可操作时间 2561/2564/2588 ms，其中设备探测服务端 total 1963/1915/1953 ms（约 **76.6% / 74.6% / 75.4%** 的观测 wall；只作描述，不把其它 Promise/渲染归给设备）。下一步应实测子进程内 torch/ultralytics 阶段与缓存/去阻塞可行性；本轮**不改**探测实现、缓存或加载顺序。
3. **真实入库/ZIP Worker 是否使同组读请求变慢**：本次每个场景仅 1 轮、每类 21 个读取 API 与真实 Owner/Worker 窗口重叠（各 5/5/11），无失败/超时；`tasks` 287→307→279 ms、`create` 2561→2564→2588 ms，上传/ZIP 活跃时未见一致变慢；`algorithms` 空闲 1128 ms 反而最高，且它是同浏览器第一个场景，不能归因为空闲更好或活跃导致改善。**小样本观察不足以证明差异/稳定性或 SLO**；真实上传传输/服务器 ACK 的独立阶段拆分、队列/等待与 SQLite 锁等待/阻塞时间、Linux GitHub runner 样本、极端生产素材/并发仍 **UNKNOWN/NOT_VERIFIED**。本批只实现可托管复现，真实生产性能仍 `NOT_VERIFIED`，`FIELD_ACCEPTANCE=BLOCKED / 独立授权`，`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`。

## 7. 托管补验：SPA启动、真实阶段窗口与训练创建时点（2026-12-19）

> **实际 hosted 复核（§8）**：`21fb8894` 的 `ZIP Import Durable Runtime` 最终 **failure**；`real-chrome-refresh` 的 SPA/依赖/服务预检和三场景采集都有真实数据，但 ZIP `import_write` 业务重叠为 **0**，被判 `INVALID_OVERLAP`。本节是本地预提交记录，不以本地正样本替代 hosted 结果；当时门槛未过，训练弹窗产品修改未实施。**后续 `929a0068a` 的同 job 实际 success，门槛通过后才实施训练弹窗解耦，见§9。**

**基线 / 提交**：开工 `a928ec01ee2ee8019464f37544020c0ae935b174`；主修复 `a43fcc3a8df6f71ddb881009a87b09a9bdb2f201`；上传递阶段信号的修正 `9f834da6d5913b5a146e943f6c6339c8e5eb4783`（已提交源码 SHA；本地 v3 原始 JSON `baselineSha=9f834da6...`）。VERSION `42.24.592` 未改；E 的 `tests/browser/row-action-menu.spec.mjs` 和 100 ms 门槛未动；生产/真实训练/硬件/外部服务未触。

### 7.1 D1 · 已证实的 hosted 阻断与修复

- **原失败（a928）**：`ZIP Import Durable Runtime` run `50488150934` / job `155784666952` 的旧真实 Chrome 步骤 **46 passed**；新增 `training-ingestion-read-baseline.spec.mjs` 失败。实际日志：空闲三页 `requests=0`，algorithms/tasks 各 30000 ms、create 45000 ms timeout；随后 `上传素材` click 15000 ms timeout，artifact upload 报 `No files were found ... training-ingestion-baseline.json`。根因：该 job 只 `npm ci` 根目录，从未 `npm ci --prefix frontend` / 构建；FastAPI 的 `/app` 挂载只读 `static/vue-app/`，此目录在 `.gitignore` 下，干净 runner 没有它；本机旧目录不能代表 runner。不是产品 API/训练显隐回归，不改 SPA 业务或旧页面。
- **只改既有 job**：`real-chrome-refresh`（Node24 保持）在旧 46 项之后顺序增加：`npm ci --prefix frontend` → `npm run build --prefix frontend`（套件既有 vue-tsc/Vite 与两个离线 verify 均执行，不跳过）→ bash 断言 `static/vue-app/index.html` 非空、从 actual index 提取 `/app/assets/*.js` 入口并断言对应本地文件存在。另按 `frontend-runtime-stabilization.yml` 的既有固定版本安装 `torch==2.5.0+cpu` / `torchvision==0.20.0+cpu` / `ultralytics==8.4.127`，用隔离 `YOLO_CONFIG_DIR` + `OMP_NUM_THREADS=2`/`MKL_NUM_THREADS=2` 验证真实 `import torch; import torchvision; import ultralytics`；不下载权重、不改系统配置。其余既有步骤和频道不变，未建新 workflow。
- **入口预检**：基线 spec 在独立 Uvicorn 健康后、三场景前先按原测试身份（隔离测试会话默认账号）做 `/app/` 的 HTTP 与真实浏览器预检：`/api/health`、`/app/` 状态/Content-Type/大小/app mount、HTML 模块入口及该本地 JS 的状态/字节/JS Content-Type、浏览器导航状态、`.application-shell` 挂载、真实 `/api/auth/session`+`/api/projects` 请求、pageerror/console error/requestfailed 摘要。入口/JS 缺失或未挂载/无 API/页面错立即以 `SPA_PREFLIGHT_FAILED: <entry/JS/browser reason>` 抛出，不再等三页面各自 timeout；控制台错误与预检状态都写入报告。
- **本地运行**：当前构建 `/app/` 200/`text/html; charset=utf-8`/440 B/含 `#app`；模块 `/app/assets/index-BvRtvOdt.js` 200/`text/javascript`/1,131,557 B；浏览器 200、`.application-shell` mounted、真实 session/projects 请求出现、0 pageerror/console error/requestfailed。**缺 SPA 模拟**：临时移走本地被忽略的 `static/vue-app/`（finally 恢复，未删除/提交）：`/app/` 500、text/plain 21 B、appMount=false、moduleScripts=0；预检立即失败，报告含 HTTP/预检/控制台摘要，**0 个采样动作**，未落三页超时；保留 3041 B 失败 JSON、`test-failed-preflight.png`、自动 `test-failed-1.png`、`trace.zip`。真实浏览器错误以原异常继续抛出，不被 finally 吞掉。
- **失败落盘与窄 artifact**：spec 的外层 `catch` 记录原 failure，`finally` 必写并 attach `training-ingestion-baseline.json`（包含已采样动作/请求状态/preflight/failure），最后再抛出原异常。现有 `upload-artifact@v4` 的 path 缩窄为 `test-results/training-ingestion-read-*/training-ingestion-baseline.json`、`.../test-failed-*.png`、`.../trace.zip`（if-no-files-found 不再掩盖设计性缺失；失败 JSON 一定可查）。不含 dist、未把 mock/旧页面冒充 SPA。

### 7.2 D2 · 真实阶段窗口（schema v3，同 runner epoch wall 可对齐）

- **opt-in 扩展**：`performance_diagnostics.py` 增加 `window(name, identity)` / `mark(name, identity)`，只在既有 `MC_PERFORMANCE_DIAGNOSTICS=1` 激活；`window` 记录 `wall_start_ms/wall_end_ms`（`time.time_ns()/1e6`, epoch 毫秒）、`monotonic_start_ns/monotonic_end_ns`（`perf_counter_ns`, 进程内）、`duration_ms`、`completed`、只含固定身份的 `identity`。关闭时 no-op/`window` 返回 None，不改变接口/响应/既有 stages；只写固定阶段名与不透明 task/attempt/request 标识，不写原始图片、文件路径、命令行、账户、凭据、完整请求体。`MC_PERFORMANCE_WINDOW_START_SIGNAL=1` 时在进入窗口时输出无内容 `window_start` 信号，用于按真实工作开始安排读取。SQLite 锁等待/排队等没有直接探针的值保持 `null/UNKNOWN`，不填 0。
- **普通图片实际入库**：`app.py::_plain_upload_commit_sync` 在既有 `_storage_source_fence` 内、紧包围真实 `_v50_end_image_batch(save=True)`（Material upsert + Annotation/deferred unannotated 提交）增加 `upload.owner.write`；这是真实 Material/Annotation Owner 提交窗口（196.218 / 94.170 ms，两个 HTTP batch），不包含前端上传传输、图片解码/storage staging、结果读回。`upload_http_window` 则是另列的真实浏览器 `POST /api/projects/{p}/images` 两批（1327/464 ms end-to-end；Server-Timing headers 1314.653/456.935、SQL execute 233.104/102.185、响应字节 63,676/16,060、HTTP 200）。两者通过 `x-request-id`/`upload_request_id` 与同 `project_id` 绑定；不把 HTTP 处理区间当实际写入。`upload_owner_write_window` 与读请求交集 **1 个唯一 GET**（`create` 的 `GET /api/v62/training-devices`），HTTP 窗口交集 21 个 GET；“coarse HTTP handler estimate”另列 `notBusinessEvidence=true`，不用于接受。
- **ZIP 真实阶段**：`platform_core/storage/import_tasks.py` 用同一 opt-in window 在现有实际调用点包住 `zip.resolve`、`extract_server_zip`（`zip.extract`）、`finalize_server_zip_publication`（`zip.publish`）、`self._scan`（`zip.scan`），并在 `_index_confirmed` 的既有 `label_governance_fence` 内真实 `materials.upsert_many` + `annotations.upsert_many` 每批包住 `zip.import_write`（300 条 / 50 条批 → 6 个成功窗口，39.508/35.592/39.552/41.020/41.589/49.411 ms）。扫描阶段窗口 18.108/13,199.573/3.709/9,275.882 ms；这仍是原严重慢的 extract+scan，不在它们发生时充数（当时没有读采样，重叠计数 0）。窗口 `identity` 带 `task_id/attempt`；带 windows 的 artifact 写 `schema_version=3`，默认/关闭诊断时保持原 schema；真实终态 `SUCCEEDED`/attempt 2，candidates/importable/selected/imported/indexed 均 300、duplicate/failed 0，素材读回 300。
- **进程生命周期与等待（不是从整体窗口推算）**：既有 `task_worker.py` 入口 opt-in `worker.process_entered`，`Scheduler.run_once` 在 `claim_next` 前后 opt-in `worker.claim_begin`/`worker.task_claimed`（有 task_id/attempt/kind，不改 claim 安全行为）。三个 Worker 进程阶段分别展示：scan 进程 spawn→entry **762.623 ms**、entry→claim_begin 473.703 ms、claim **52.837 ms**，lifetime 23,976 ms；work 进程 spawn→entry **729.302 ms**、entry→claim_begin 555.488 ms、claim **53.034 ms**，lifetime 2,817 ms；两轮之间的等待确认（`max(zip.scan端, scan进程退出)`→`confirmation.confirmed_at`）**605 ms**。`zip_worker_lifetime` 与 `zip_import_phase_windows` 分开保存；前一整体窗口交集 10 只是粗计数，`notBusinessEvidence`；只有 `zip.import_write` 的阶段交集 **3 个唯一 GET** 用于判定（`algorithms` 的 `auth/session`、`tasks` 的 `auth/session` 与 `tasks` endpoint；时间各自与真实 import_write 窗口相交）。ZIP 在 `work.processEntered` 后的首个真实 `zip.import_write` `window_start` 后开始采样（用了真实阶段信号，非人工 sleep/gate）；upload 保持上传请求一启动即采样（若等首次 owner window_start，页面启动时延会使真实写入交集变 0；本地那次标为 `INVALID_OVERLAP`，修正后恢复有效，未以无效样本作结论）。
- **训练创建真实时点**：用页面内仅采样的短周期 DOM 状态探针 + response 事件，不假设加载中/失败已就绪。三场景（idle/upload/zip）相对本次页面打开：壳 `.native-training-create` 可见 **252/250/227 ms**；非提交配置可操作 **2390/2464/2399 ms**；设备读取响应完成 **2391/2464/2400 ms**；`核验并创建训练` 可见且未 disabled（提交可核验）**2390/2464/2399 ms**。本地三场景 `deviceRuntime.ok=true,cpuAvailable=true,torch=2.12.1+cpu,ultralytics=8.4.127`；真实现状是当前表单只有 `ready` 后才整体渲染，故配置/提交时点与设备完成同一渲染 tick（仅 1 ms 采样差），**没有证据可把设备加载中/失败假定为已就绪**；如 hosted 缺固定依赖应标 `DEVICE_RUNTIME_UNAVAILABLE`，不能把失败探测当成功。本机 torch 版本与 hosted 固定安装不同，hosted 待验。

### 7.3 D3 · 本机补验与未测边界

- **定向命令/结果**：`python -m pytest -q tests/api/test_platform_performance_diagnostics.py tests/unit/test_training_resource_contract.py tests/integration/test_server_zip_import_worker.py` → **53 passed, 1 skipped**（新增 `window/mark` wall+monotonic/identity、关 trace 独立 worker 日志、ZIP 两阶段 identity/持久窗口断言；旧合同通过）。`node --check` / `py_compile` 静态检查通过；新基线 Playwright 在已提交 source SHA 上 **1 passed，48.7 s**（每组1轮）。`git diff --check` 通过。
- **原始证据**：`test-results/training-ingestion-read-ba-7e906-d-real-ZIP-Worker-execution/training-ingestion-baseline.json`（本地忽略，112,632 B，schema v3，baselineSha 9f834da6）；含 preflight、三次动作 63 个 200 的读取 samples（0 requestfailed/0 pending/0 取消超时）、每窗口/重叠 witness、原始 receipts 与窗口原始字段只含安全标识。hosted artifact 命名为 `training-ingestion-read-baseline-<finalSHA>`，预期路径 JSON + `test-failed-*.png` + `trace.zip`；CI 是否产出仍 `HOSTED_PENDING`，不能用上一 SHA 的失败/通过替代。
- **限制/未验证**：本轮未完成 hosted 实际成功运行（源提交后才推送单查）；固定 CPU deps 的 Linux 实测、hosted `/app/` 预检与真实三场景窗口仍待最终 SHA CI；未测试生产/真实训练或硬件；未改缓存/加载顺序/设备探测合同/超时/SLO。粗窗口与阶段窗口的计数不可相加；单轮 1 个 upload owner 交集和 ZIP 3 个 GET 交集只证明本次隔离样本有效重叠，不能证明生产并发 SLO；SQLite 锁等待、排队、上传传输/ACK 分段的独立数值仍 UNKNOWN。`SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / CI_PENDING`，`D=LOCALLY_VERIFIED_SMALL / HOSTED_PENDING`，`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`，`FIELD_ACCEPTANCE=BLOCKED / 独立授权`。

## 8. 21fb 实际 hosted 复核：证据链失败与修正（2026-12-19）

### 8.1 实际 Job/Artifact 与门槛判定

- 实际读取 `ZIP Import Durable Runtime` run `50495159298`：**completed / failure**（不是查询时尚在运行时的快照）。`real-chrome-refresh` job `155806207292`：旧真实 Chrome 46 项成功；安装 frontend/SPA build 成功；CPU 依赖安装与 `import torch; import torchvision; import ultralytics` 成功（`2.5.0+cpu 8.4.127`）；新基线步骤失败；artifact 上传成功。`Frontend Runtime Stabilization` run `50495159458` 为 completed/success。
- 下载该 Job 原始 artifact `17312349867`（最终 zip 5,237,585 B）：`training-ingestion-baseline.json` 101,862 B、schema v3、baselineSha `21fb8894...`、失败截图与 trace。JSON 本身含完整三场景样本，`preflight.ok=true`：`/app/` 200/440 B、真实模块 `/app/assets/index-BLfsv2L_.js` 200/1,131,557 B/text-javascript，真实浏览器 mounted、session/projects API 真实存在；三场景 63/63 读取为 200，CPU runtime `ok=true,cpuAvailable=true`（`2.5.0+cpu`、ultralytics8.4.127）。
- **失败点**：`overlap.zip_import_write = 0`，本地/Job 日志明确 `INVALID_OVERLAP: zip.import_write`。上传的 `upload_owner_write_window` 交集 3 个唯一 GET（有效），因此**只有 ZIP 业务阶段重叠不成立**；不能用粗 `zip_worker_lifetime` 的 4 个 GET 或 HTTP 粗窗口替代。**本阶段门槛未通过，按条件指令未修改训练弹窗/训练表单任何产品代码。**

### 8.2 原始时间轴定位（为何为 0）

- hosted ZIP 300 张（仍为原 300）scan worker spawn→exit 5,455 ms，work worker spawn→exit 1,173 ms；两 worker entry 307/284 ms、claim 3.919/4.019 ms、waiting confirmation 219 ms。真实 `zip.scan`/extract/publish 等发生在扫描进程，第二 Worker 6 个真正写入窗口：17.948、45.477、37.883、41.829、32.635、27.108 ms，wall 约 `...54425.54–...54876.48`。
- 触发方式错误：spec 等 work worker 发出首个 `zip.import_write` 的 `window_start` 后才开始“新 context→新 page→打开 Vue 路由”；hosted 首次 read action 到 `...54555` 才开始，首次 API 请求 `...54896`，此时最后一个 write 已在 `...54876` 结束。所有 6 个写窗都没被读请求覆盖；这是采集调度过晚（冷启动成本），不是 Worker 没执行、不是产品回归，也不是因为等待不够长。**没有用人工 sleep/gate 制造重叠；等待的是真实事件但错误地把它当成了足够提前的采样起点。**

### 8.3 修正（04fcac7a3，仅证据链）

- 移除 `waitForLiveWindowStart`/`window_start` 子开关与不用的 probe；`upload` 仍在上传请求开始即采样。ZIP 与 upload 一样：**启动 work Worker 的同时立即打开同一组三页读取**（`measureScenario` 与 `workWorker.promise` 并发，不再等首个写窗后冷启动 context/page），使同一批真实 GET 自然覆盖 Worker 的 extraction/scan 后 actual import_write 窗口。仍然只有相同的 300 张、同一真实 ZIP 原解压/解析/正式入库 Owner、真实独立 `task_worker --roles storage --once`，没有新入口、放宽门槛、额外人工等待或改探测/缓存/超时/调度。仍只以 `zip.import_write` 的 identity-matched交集判有效，不把粗窗口或用例通过当写入相交。
- **修正后本地一次验证（source SHA `04fcac7a32ebc15c9131c8785e017eac1914878f`）**：`tests/browser/training-ingestion-read-baseline.spec.mjs` **1 passed 48.5 s**；63/63 API 200。三场景 actionable algorithms/tasks/create：idle 420/290/2441、upload 430/303/2448、zip 428/287/2396 ms；设备 total 1993.656/2003.732/1980.702 ms、subprocess1990.716/2001.555/1978.835 ms（99.8%以上）——均为本地小样本且 host torch2.12.1+cpu。上传实际 owner 写窗口200.770/73.651ms，HTTP窗口1328/431ms；HTTP交集21，owner实际交集1（training-devices）；ZIP 写窗口39.093/38.746/39.819/37.947/42.070/41.734ms，**与真实 `zip.import_write` 交集1个唯一GET**（create/training-devices），粗 worker lifetime21不用；`zip.scan/extract/publish/等待/claim`交集0。`overlapValidity={image:true,zip:true}`、`spaPreflight=true`、`acceptance.deviceRuntimeOk=true`。`pytest` 相关三文件 **53 passed,1 skipped**。注意：这是本地复跑，不是新 hosted 结果；最终需最终 SHA 的 hosted 回执。
- **当前状态/边界**：之前 `21fb` 托管门槛未通过，`HOSTED_PENDING` 继续适用于修正 commit的 hosted；没有以本地通过声称 hosted 通过，也没有开始任何训练弹窗解耦实现。生产、真实硬件、真实训练、SLO 仍不在本阶段授权；须等下一条严格门槛确认。

### 8.4 4cf810b 的 CI 触发缺口与实际修复（30070f0）

- 修正提交 `04fcac7a3` 与证据 `4cf810b94` 推送后，按最终 SHA `4cf810b94521e2da01e516e8edc7e653ca0b61a2` 单次查询返回 100 条中 24 条匹配：23 completed/success、1 `Frontend Runtime Stabilization` in_progress，**没有 `ZIP Import Durable Runtime` run**。原因不是 job 通过，而是既有 workflow `push.paths` 未包含新增基线 spec 或 opt-in 采集文件；仅改文档/该 spec/performance_diagnostics 不触发该 workflow。不能把缺失 run 当作通过，也未再次查询旧 SHA。
- 仅扩既有 `.github/workflows/zip-import-durable-runtime.yml` 的 `push.paths`：加入 `tests/browser/training-ingestion-read-baseline.spec.mjs`、`tools/seed_server_zip_baseline_fixture.py`、`platform_core/performance_diagnostics.py`、`platform_core/training_devices.py`、`platform_core/runtime_catalog_service.py`、`platform_core/task_runtime/scheduler.py`、`task_worker.py`（`platform_core/storage/import_tasks.py` 原已在列表）。提交 `30070f02bd44e67c524f0302dceed9ff2fb2beb9`，无新增 workflow/job、无失败门槛更改。该提交将触发既有 ZIP 工作流（旧46项+新基线）和前端检查；新 hosted 结果及 artifact 待最终 SHA 单次查询，门槛仍未通过前不进入训练弹窗修改。

## 9. 资格门槛通过（929a）与训练弹窗设备/配置解耦（2026-12-19）

### 9.1 实际 hosted 门槛结果

- **最终触发提交 `929a0068a0f02788eec810d385773c3c5bbc9844`**：单次最终 SHA 查询后实际查看 `ZIP Import Durable Runtime` run **`50501060021`**，`real-chrome-refresh` job **`155824295784`** 为 **completed / success**（旧真实 Chrome 46项通过；SPA build、固定CPU依赖与 import 检查、新基线步骤、artifact上传均成功）；前端相关检查此前 `21fb` run `50495159458` 为 completed/success，本次 `929a` 查询中 `Frontend Runtime Stabilization` run `50501059966` 仍为 in_progress，不以其替代 ZIP 门槛，也不在旧SHA上重复轮询。artifacts API 找到并下载 **`17315455565`**：`training-ingestion-baseline.json` **102,139 B**、schema v3、baselineSha `929a0068...`。
- **实际 artifact**：SPA预检 `ok=true`，/app/ 200/440B，模块 `/app/assets/index-BLfsv2L_.js` 200/1,131,557B；三场景 63/63 读取API 200、0 requestfailed。真实 CPU运行时 `ok=true,cpuAvailable=true,cudaAvailable=false,deviceCount=0,torch=2.5.0+cpu,ultralytics=8.4.127`（`DEVICE_RUNTIME_UNAVAILABLE`未发生）。upload owner写入窗口167.900/56.312ms，与读取的actual owner write交集 **3个唯一GET**：`GET /api/auth/session`（2次，会话认证）与 `GET /api/projects`（1次，项目列表业务读取）；HTTP窗口503/199ms交集4（仅粗口径）。上传回执两批各SUCCEEDED、manifest/prepared 64+16、failed0、material_total80、素材读回80。ZIP实际窗口 resolve2.782/extract2226.917/publish0.552/scan1265.704ms；6个真实`zip.import_write` 19.841/20.575/14.688/14.501/18.887/25.421ms；**actual import_write交集1个唯一GET：`GET /api/v12/projects/{p}/algorithms`（业务算法列表，不是会话请求）**；粗 worker lifetime 5不用，其他phase为0。scan/work lifetime3998/1077ms，spawn→entry 239.843/340.082ms，claim 3.429/6.059ms，等待确认176ms；candidates/importable/selected/imported/indexed均 **300**、duplicate/failed0、终态 SUCCEEDED/attempt2、素材读回300。**不使用、也不接受无依据的“392/300”数字。**
- **门槛判定：通过**（真实 hosted `real-chrome-refresh` success + artifact 的 SPA/CPU/upload与ZIP真实写入重叠均有效）。正式产品修改只进入下一节；之前失败的21fb仍保留为历史证据链，不再作为当前结果。

### 9.2 产品修改（只在 TrainingCreate 弹窗；source `54c151a63f7aa8581db1305f25bc242e05b8e4bf`）

- **必需初始化不缩水**：`TrainingCreate.vue::load()` 只从决定 `ready` 的 `Promise.all` 移除 `loadTrainingDevices`；算法详情、PT/pretrained-bases/base-resolution、必需 training_options、固定Test基准读取、草稿恢复与 loadSource 仍按原顺序和 epoch 完成才渲染表单。设备 GET 从 load 开始即与这些读取并行启动，不再决定 `ready`/`busy`。
- **独立设备状态**：新增 `deviceState='idle|loading|ready|failed|unavailable'`、`deviceError` 与 `deviceRequestEpoch`。`refreshTrainingDevices(epoch)` 仅将当次真实响应合入 `devices` 与状态：`ok:false` → unavailable 并保留原错误文案；HTTP/网络错误 → failed；`ok:false` 不当作成功 options。成功才使用原响应 `options/available`，**不重调 load、不重放默认值、不改 draft/priority/materialIds/selectionRef/Test 或已有显式 device**。
- **设备区域**：设备控制只在 `ready` 且非 busy 可选；loading 显示 `role=status` 的等待文案；failed/unavailable 只在资源区域显示具体失败和 `重试读取` 按钮。重试只发一次相同 GET 并递增设备请求纪元，不重载基座/选项/素材、不重复提交；旧已取消/迟到响应按 `controller.signal.aborted + requestEpoch + deviceRequestEpoch` 丢弃。关闭/换算法/换项目沿用既有 unmount abort/组件重载，关闭不写草稿；成功时清理由设备等待阻断产生的旧提示，不清用户编辑。
- **统一最终守卫**：新增 `finalActionBlocker()` / `assertFinalActionReady()`：`ready=false` 或（非 scheduler_owned目标）设备不是成功时阻断；状态正常时调用既有 `validateTrainingDevice(draft, devices, target)`（没有更改其合同）；对 `target.scheduler_owned===true` 仍按原早期返回语义允许，不额外强绑本地 CPU/GPU。`inspect()` 开头调用同一守卫（表单提交/Enter都走它），`submit()` 入口和 `await verifySession()` 后再次调用同一守卫后才可能发 POST；阻止时清除旧 finalConfirm，原正式准入、request_id/未知写回执/隔离验证未改。训练选项/基座/独立Test/冻结草稿/任务回执逻辑未改。

### 9.3 窄回归与前后对照

- **构建**：`npm run build --prefix frontend` 通过（最终源码前后均执行，`Verified independent SPA: 132 local resources; local-check`）。
- **新增/扩展 `frontend/tests/native-training.spec.ts` 7条 `device-*` 回归全部通过（21.4s）**：
  - `device-gated`：设备 GET 未完成时真实表单已可编辑（改`队列优先级` 50→37），设备选择禁用/loading显示；点击核验与输入框 Enter 都不打开最终确认、`posts=0`；释放响应后真实 options（隔离CPU）可选、37保留、设备只读1次；最终核验→确认→POST一次，payload `queue_priority:37, device:'cpu'`。这是“配置先于慢设备可操作，设备回执不清配置，提交仍原准入”的直接证据（非人工延迟）。
  - `device-retry`：设备首次503 → 资源区 failed 文案+重试；全局error alert为0；priority改43保留；点同操作重试后 device GET=2、training_options/base-resolution读取次数不变、POST0；恢复后最终原流程提交一次且payload priority43。`device-unavailable`：`ok:false,error:'TORCH_RUNTIME_UNAVAILABLE'` 原样显示 unavailable+重试、priority44保留；重试只再GET一次，随后提交priority44。两者共同证明失败/不可用不清草稿，重试不重载初始化/不重复提交。
  - `device-draft`：预设真实sessionStorage草稿 priority41/resource.device='cpu'，设备加载中/迟到成功响应后仍41并显示原CPU选项、基座/选项未重启（trainingOptionsReads1）。`device-stale-algorithm`/`device-stale-project`：挂起旧设备的 response 后切换算法/项目，新scope先显示新设备options，释放旧响应后仍只有新option（旧option0）且state/ POST不变。`device-scheduler`：原 `scheduler_owned:true` 目标在本地设备仍pending时按原准入完成核验/提交POST1，payload target remote/device auto，释放迟到设备响应后priority55仍保留。
  - **原回归**：`native training: ordinary` 与 `native training: sel01b`（含独立 Test 选择/冻结摘要/任务回执）2 passed（18.3s）；未改这些既有断言。
- **前后四时点（原始值，均为本地隔离Windows/Chrome；不是生产承诺）**：
  - Before（source `04fcac7` 本地；旧耦合实现）：idle/upload/zip 的 config可操作约 `2441/2448/2396 ms`；device读取完成约 `2440/2448/2396 ms`；submit可核验同值，说明表单必须等设备。更早 hosted `929a` 实际成功基线（Before，torch2.5.0+cpu Linux）：壳 `341/324/377`、config `2131/2053/2116`、device读取完成 `2130/2054/2117`、submit `2131/2054/2117` ms。
  - After（source `54c151a63` 本地同款基线，`tests/browser/training-ingestion-read-baseline.spec.mjs`，**1 passed 49.1s**）：壳 `255/251/242`；素材/参数可操作 **`494/536/494`**；设备真实读取完成 **`2933/2851/2801`**；提交可核验 **`494/536/494`** ms。新验收断言 `decoupledConfigBeforeDeviceRead=true` 对三场景均成立（config严格早于device完成）；设备仍真实 `ok=true,cpuAvailable`，63/63 GET200。上传真实owner写交集2、ZIP `import_write`交集2，粗worker lifetime21不用；`overlapValidity={image:true,zip:true}`；所有设备回执后已填priority等原始数值保留（由device-*测试确认）。
  - **e33a99c CI 首个失败 run 与测试适配（2026-12-20）**：最终准确 SHA `e33a99c` 单次查询返回25个匹配run，23 success、2 failure：`ZIP Import Durable Runtime` run `50507366600`（`real-chrome-refresh` job `155843807202`）与 `Frontend Runtime Stabilization` run `50507366596`（`browser-navigation (2)` job `155843916722`）。读取实际失败日志/artifact：前者新验收 `decoupledConfigBeforeDeviceRead=true`、设备真实成功、ZIP `import_write`交集1仍有效，但 `upload_owner_write_window=0`——原测量在点击真实上传且等待 `uploadHttp[0]` 后才启动读页面，旧耦合慢设备GET曾顺带制造重叠；产品解耦后页面~0.5s可用，读页面错过已结束的真实owner写窗口，因此是**测量启动时序假设**。后者是既有真实母模型链在本地设备仍loading时点击核验，新的统一守卫按契约拦住（确认button迟到），不是产品回归。修复只在测试（source `561ce525ee4499c7fd7f1b741eeda99f8aa7df82`）：上传点击同刻并行启动独立读测量（不延迟任何请求、不改工作负载/真实窗口/门槛）；真实母模型链在两次原核验点击前等待真实 `[data-device-state="ready"]`。本地基线重跑 **1 passed 49.1s**：After（source 54c产品+该测试调度）壳235/234/245、config506/538/487、device2912/2818/2772、submit同config ms；`upload_owner_write_window=5`、ZIP `import_write=2`、`overlapValidity={image:true,zip:true}`、所有acceptance true。修复提交后仍需新准确SHA单次CI确认；e33a不能写成CI_PASS。
  - **hosted After 实际通过（source 5214f539，run `50511474182` success，artifact `17319655882`，JSON 103,198 B）**：同一 GitHub-hosted Linux/Chrome 同款脚本，`failure=null`，全acceptance true（含`decoupledConfigBeforeDeviceRead=true`、`deviceRuntimeOk=true`）、63/63 API 200。三场景原始四时点（相对打开ms）：idle 壳`280`/配置`532`/设备读取完成`1489`/提交可核验`532`；upload 壳`298`/配置`542`/设备`1456`/提交`542`；zip 壳`299`/配置`544`/设备`1470`/提交`544`（create可操作ms数组`532/542/544`）。对比 Before 929a 的 config/submit `2131/2054/2116`、device `2130/2054/2117`、壳`341/324/377`：配置与提交可核验在设备完成前约1s出现，真实设备仍随后成功返回（torch2.5.0+cpu、ultralytics8.4.127、cudaAvailable=false/deviceCount=0/cpuAvailable=true）；设备 server total仍`1215.257/1162.380/1174.189`ms、subprocess `1211.628/1159.824/1171.920`ms（未优化探测）。upload owner真实窗口`151.152/22.522`ms，交集`5`（`GET /api/auth/session`×2会话；业务`GET /api/projects`、`GET /api/system/version`、`GET /api/v12/projects/{p}/algorithms`），HTTP窗口交集5；ZIP六个真实`zip.import_write`窗口`14.696/14.867/11.698/10.316/10.239/10.227`ms，交集`1`个唯一业务GET `/api/v12/projects/{p}/algorithms`（非会话），resolve/extract/publish/scan/startup/claim/awaiting_confirmation业务重叠均0，粗worker lifetime5不用；scan/work worker lifetime `2907/896`ms，真实阶段 resolve1.914/extract1529.178/publish0.43/scan939.698ms；candidates/importable/selected/imported/indexed始终`300`、duplicates/failed0、终态SUCCEEDED、素材读回300。**After hosted四时点/真实重叠/300成员已实际观测。**
  - **894464d 的 ZIP 相位边界抖动与 create-first 稳健调度（仅测试）**：最终准确SHA `894464d` 单次查询24个匹配run =22 success、1 failure（ZIP run50515384567 real-chrome-refresh job155868584575）、1 in_progress（Frontend）。失败日志/artifact17320977069：所有新验收 true、upload owner真实重叠1，但 ZIP `import_write=0`（真实写窗仍存在且最终300）；原因是 ZIP 的三动作顺序把较短的算法读取放在最前，其最后一个GET结束比首个写窗早43ms，功能变快后仅靠偶然相位对齐（5214通过、894错过）。修正仍只在既有baseline测试内：ZIP场景三动作改为先执行真实 `create` 读取（页面自身约1.2–1.5s的真实设备GET，正好自然覆盖Worker写窗），随后仍执行算法/任务读取；不延迟/篡改GET、不改真实窗口/门槛/三动作/三场景/300。本地**1 passed 50.6s**：ZIP动作顺序`create/algorithms/tasks`，动作时延`607/424/320`ms；`upload_owner_write_window=11`、ZIP `import_write=1`、`overlapValidity={image:true,zip:true}`、所有acceptance true。新提交后以最终准确SHA单次CI确认；894不可写成CI_PASS。
  - **收尾与限制**：`5214f539` 的CI曾只余 Frontend真实母模型链等待写法；日志表明`data-device-state=ready`已在DOM但step3 `v-show`隐藏，改为等待属性后提交`1740f616`（只测试）。894再次验证了该等待修正在真实链上的进展（最终前端结果以新SHA查询为准），并暴露ZIP测量相位边界需上述稳健调度。perf数字仍是单轮隔离样本，无重复样本/P95/生产SLO；hosted Windows/Linux差；未改设备探测命令或子进程优化；`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`，`FIELD_ACCEPTANCE=BLOCKED / 独立授权`；生产/A800/双4070/真实清理/训练/板卡仍未执行且需独立授权。
