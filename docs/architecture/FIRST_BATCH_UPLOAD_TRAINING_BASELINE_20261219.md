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
