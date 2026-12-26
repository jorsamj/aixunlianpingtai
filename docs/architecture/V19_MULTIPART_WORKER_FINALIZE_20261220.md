# v19 浏览器 multipart ZIP 确认前执行归属与 Worker 迁移（2026-12-20）

基线：`61de0385975b985d3cb59a94dadc2efffb0a7588`（A 批最终 SHA，24/24 匹配 CI success；PR #18 Open Draft，VERSION `42.24.592`）。本批不改正式入库、FIFO、旧任务身份、GT 写入、TaskRepository/Scheduler/Agent/Supervisor、生产或 VERSION。

## 1. 七类入口的实际执行归属

| 入口/对照 | HTTP / 持久化 / 身份 | MERGE→VERIFY→SCAN | 等待确认/入库/GT |
|---|---|---|---|
| 正式 Vue 普通图片 | `POST /api/projects/{p}/images`，现有普通上传 Owner/回执；不是 v19 ZIP。`material-upload-chunking.spec.mjs` 相关 3 条通过。 | 不经 v19 finalize，也不是本次候选（NOT_VERIFIED for Worker）。 | 原普通上传与确认/清洗 Owner 未迁、未改。 |
| 浏览器单请求 ZIP | `POST /api/v19/projects/{p}/datasets/default/import/uploads` 传原始字节，`v19_create_import_job` 在 Web 请求内读文件、`v19_scan_zip` 并返回 selecting；没有 Worker 任务。`zip-label-presentation` / `zip-import-refresh-recovery` 的该路径回归通过。 | Web 内原同步扫描，未迁移。 | 后续 `start` 仍按原合同；不是本次候选。 |
| 浏览器 v19 multipart ZIP，新受理、默认本地存储 | `POST /uploads`→PUT parts→`POST /complete` 返回原 v19 202 形状（status=merging）；在 `TaskRepository.create(pre_admit)` 同一事务中写 `finalize_execution_owner=worker`、稳定 `finalize_task_id=v19-finalize-<sha256(project\\0upload)[:32]>`，只有 `MATERIAL_IMPORT` 原类型/`storage.import`能力。重放 complete 复读同一任务；`/complete` 在 `FileLock(.finalize.lock)` 内，且不在读路径抢 Worker 全程锁。 | **独立 Worker** `task_worker.py --roles storage --once` 实际 claim（`worker_id=v19-finalize-subprocess`、PID 不同）；共享 `platform_core/v19_import_runtime.py` 的 MERGE/VERIFY/SCAN 完成，写原 v19 job=selecting，task=awaiting confirmation，`finalize/result.json` 记录原身份/attempt/worker。Web 经 patch `app.v19_scan_zip` 计数为0。 | 仅原 `selecting` 可确认状态；task 不写素材/GT。用户 `start` 仍由原 Web 账号/FIFO/`_v19_import_worker_impl` 承担；失败/取消/坏ZIP（`TaskStatus.FAILED/CANCELLED`）留原错误/清理；fence 丢失抛 `ExecutionFencedError`，不能变 failed/selecting。 |
| 浏览器 YOLO/外部标签/多文件夹/签名 ZIP | multipart 路由相同；finalize 执行体未按格式/浏览器自报分流，扫描使用原 `v19_scan_zip`/`external_label_facts`/`zip_folders`/impact 合同。`zip-import-material-flow` YOLO annotated 浏览器回归通过；`zip-import-refresh-recovery` 标签映射、`zip-label-presentation`、`uppy-zip-poc` 相关回归通过；`test_zip_class_samples_v19` 10 passed/1 skipped。 | 新请求由 Worker 执行；格式分类/冻结仍只读原持久证据。 | 未新增正式 GT/import 绕过；**multipart+多文件夹+有效签名组合的专门真实 Worker 子进程复现仍 NOT_VERIFIED**，仅同执行体的定向格式回归和浏览器回归可证。 |
| COCO / Pascal VOC 有标注 ZIP | 同 multipart 路由；`v19_scan_zip` 原 COCO→VOC→YOLO 优先级保留（`test_zip_class_samples_v19.py` 覆盖两者类/框证据；整体 10 passed/1 skipped）。 | 路由上由共享 Worker 执行；**COCO/VOC 各一条从 complete→Worker→selecting 的独立组合未单独执行，NOT_VERIFIED**。 | 原图片/框/标签验证和正式 GT 写入未改；未把扫描样本当成 GT。 |
| 历史已上传/已确认/部分终止 ZIP 恢复 | 无 `finalize_execution_owner=worker` 的旧身份保持原 Web 恢复。`test_v19_multipart_background_finalize.py::test_job_read_recovers_interrupted_multipart_finalize` 证明重启读取只接原 Web 路径，且 legacy 项目 `tasks` 表不新增/被接管；`test_v19_import_failure_rollback.py` 等原恢复/取消/回滚回归通过。 | 旧 identity 继续原 `_v19_schedule_multipart_finalize` Web 线程；Worker 明确拒绝未绑定任务。 | 不回填、不重写历史 job；已确认/部分正式写入仍只读原证据/清理异常恢复，不自动重放或有副作用重复。 |
| v62 独立 server-ZIP Worker 对照 | 既有 `TaskKind.MATERIAL_IMPORT` `mode=server_zip`，`tests/integration/test_server_zip_import_worker.py` 7 条相关回归通过（含真实安全解压/扫描/awaiting/确认后索引）。 | 原独立 Worker 路径不变；仍用 `StorageImportHandler._server_zip`。 | 该路线只作对照，不用受限 server-ZIP 根替代浏览器 multipart。 |

## 2. 共享执行体与 Worker 适配（只迁确认前阶段）

- `platform_core/v19_import_runtime.py` 是 v19 文件状态/扫描/finalize 的唯一实现。`app.py` 保留兼容函数名，全部是带显式项目根作用域的薄委托；Worker 直接调用同一 runtime，未 `import app`，未复制 199 行 finalize 或 431 行扫描。
- 项目根通过 `ContextVar project_scope(project_dir)`，Worker 每次从 `data_dir/projects/{server-verified project_id}` 设显式 root；不使用客户端路径、不创建第二 TaskRepository/Scheduler/队列。
- Worker lease fence 通过 `worker_finalize_scope(root, context.assert_current_execution)` 注入。merge 的 `cancel_check` 在每块前调用，scan progress/checkpoints 调用 `_v19_check_stop`，fence 异常在所有 broad catch 中原样上抛；旧 runtime 的业务失败/cancel 语义不变。
- `v19_complete_multipart_upload`：新 `uploading` 本地 multipart 走原子入队，已 worker-owned 的 merging/validating 走幂等同任务复读（不等待 Worker 全程锁）；无 marker 的旧 merging/validating 只走原 Web 线程。GET/list/cancel 对 worker-owned 只做原 job 投影或恢复已有 task，绝不悄悄起 Web 线程；Task 未启时原 job 停在 merging，`finalize/result`/Task 错误可在 Worker 可用后真实反映。
- `StorageImportHandler`/`StorageRescanHandler` 的真实 Worker registration 在任何 `server_zip/storage_rescan` 判断前先分派 `mode=v19_multipart_finalize`。只有原 `v19_start_import_job_locked`（正式入库）和 legacy Web finalizer 保留线程；没有修改 TaskRepository/Scheduler/Agent/Supervisor/SQLite schema。

## 3. 本机定向 RED→GREEN 记录

- `tests/api/test_v19_multipart_background_finalize.py`：6 passed。包含 (1) complete 快 202→持久 QUEUED task→Worker selecting、replay 仅 1 行 task、Web scan patch 0 次；(2) 独立 `task_worker.py --roles storage --once` 子进程 PID/WID/attempt=1 执行完成且等待确认活化、无 Web scan、无名义 GT/素材写入；(3) worker-owned cancel 后原 task CANCELLED、原 v19 cancelled/cleanup complete/source.zip 清理、无 Web；(4) 无效 ZIP 在 Worker FAILED 且无正式写入；(5) ExecutionFencedError 上抛仍 merging 非 failed/selecting；(6) 无 marker 旧恢复保持 Web 且不创建 Worker task。
- 2026-12-20 本轮本地实际运行：`tests/api/test_v19_multipart_background_finalize.py` 6 passed；`tests/api/test_v19_multipart_controls.py` + `tests/api/test_zip_processing_p1.py` 21 passed；`tests/api/test_v19_import_fifo.py` + `tests/api/test_v19_import_failure_rollback.py` + `tests/api/test_v19_job_atomic_persistence.py` + `tests/integration/test_server_zip_import_worker.py` 22 passed；`tests/api/test_zip_class_samples_v19.py` 10 passed/1 skipped。
- 浏览器：`zip-import-material-flow.spec.mjs` 1 passed（隔离 normal HTTP、真实 task_worker、YOLO annotated、raw/deflate/corrupt/unsupported、最终原 GT/素材）；`zip-import-refresh-recovery` / `zip-label-presentation` / `uppy-zip-poc` / `material-upload-chunking` 首轮 42 passed + 发现 3 个 runtime YAML导入漏项回归，修共享 runtime 后重跑那 3 条均通过。共享 `tools/test_server.py` 启动了真实 `--roles storage` Worker，隔离 browser flow 自启其自己的 Worker。**未拿旧 hosted 46 项替本批；最终新 SHA hosted CI 仍待一次查询。**

## 4. 限制

- 未迁正式入库/FIFO、批量/旧 ZIP、COCO/VOC 单独的 Worker 组合复现、真实 1.3GiB/10k 规模与生产 SLO；这只是确认前本地 default multipart finalize。
- 未修改生产服务/DB/存储/新畅联/A800/双4070/真实硬件或执行真实训练/清理/发布。视觉仍 `VISUAL_NOT_VERIFIED`，现场仍 `BLOCKED/独立授权`。
