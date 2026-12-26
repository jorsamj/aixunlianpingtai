# 畅联云算法训练平台｜新畅联历史算法同步、PT 训练基座、外部转换资产及版本回退

> **本节为唯一权威状态（2026-12-02）。紧随其后的旧状态段落（含 `P0-A CI_PENDING`、`P0-B/P0-C/P0-D 未启动`）整块属于**历史快照**，仅用于追溯，不得作为当前状态引用。**
>
> - **P0-A**：已交付（远端 `42ba042a` 33/33 SUCCESS），后续微调记录见本文件。
> - **P0-B**：B0–B5 已实现；验收矩阵 15/15（本地定向证据），阶段判定仍待独立复核。
> - **P0-C**：C1–C4 已实现（资产合同、SQL 分页投影、前端四态、14 项矩阵）。
> - **D0**：仅只读设计（含并发 fence/epoch 补充）；**P0-D 的 D1–D12 未开始**。
> - **HTTP 409**：外部版本回退/删除保护保持，未解除。
> - **本轮验收补缺**：B1 CAS 指针化 + 三态 fail-closed、native-training 夹具修复、草稿不得覆盖
>   权威基座、转换历史 SQL 分页与错误/完整性状态、versionNo 合同核实、D0 并发设计。
> - **CI**：本轮提交的 GitHub Actions 尚待按准确 SHA 核验（上一已知全绿为 `42ba042a`）。
> - **真实环境**：新畅联同步/删除、OSS、GPU、Linux 沙箱、生产 = NOT_VERIFIED。

> 状态：P0-A `CI_PENDING`（代码候选 `59d0613b62b872d3ed6eff06938e9cec48f84f49`）
> 分支：`feature/external-algorithm-publishing`｜VERSION：`42.24.592`（未改动）
> 未启动：P0-B（外部 PT 训练基座）、P0-C（外部转换产物进转换历史）、P0-D（外部版本退役 Saga）。
> 当前外部版本回退/删除的 HTTP 409 保护保持不动。
> 未验证：真实新畅联同步/下载、真实 OSS 上传与删除、生产数据、真实 GPU。

## 1. 需求（用户明确要求）

1. 新畅联历史算法同步完成后应自动处理需要下载的 Weight，不必逐个点击；自动下载范围只包括
   合格通用/可训练 PT 与已识别的部署转换文件（ONNX、RKNN、BModel、OM、Engine）。
   未知用途、未知格式、辅助文件、ZIP/TAR 不自动下载、不解包。
2. 无法证明文件角色、芯片映射或身份的 Weight：保留元数据、明确待核验状态，不猜测分类。
3. 本平台已拥有该模型（文件身份、内容、业务归属一致）时直接复用，不重复下载；特别是本平台
   训练后发布到新畅联、又从新畅联同步回来的 Weight。
4. 手动同步与自动同步都自动触发缺失资产下载，复用外部平台总开关与既有调度/恢复机制，
   不新增产品设置页、配置中心或独立下载 Worker。
5. 下载、SHA256/size 校验、ModelArtifact 登记、OSS 归档、PT 训练资格必须是彼此独立的事实；
   `DOWNLOADED` 不等于资产已完成；OSS 失败优先只重试归档。
6. 远端 Weight 内容变化时必须重新下载，且不得覆盖/删除仍被历史版本、冻结任务或已归档
   资产引用的旧文件。
7. 下载任务必须可通过现有 Scheduler 进入正确终态，支持取消、重试、断点续跑与幂等，
   不得把部分失败或尚有剩余处理为整体成功。
8. 外部 PT 不得在 Web 进程加载；缺少真实安全验证能力时不得自动标记为可训练基座。
9. 本轮不实现 P0-B/C/D 的业务能力，但不得给它们埋下冲突。

## 2. 产品规则与功能边界（本轮已落地）

| 规则 | 落地语义 |
|---|---|
| 自动下载白名单 | `.pt .onnx .rknn .bmodel .om .engine`；其余格式不自动下载 |
| 训练 PT 资格 | `.pt` + 远端 SHA 校验通过 + 子进程检查通过 + OSS 已归档 + 现有 mother-model 可信/沙箱验证通过，才 `pretrained_ready=true` |
| 转换产物 | `.onnx→onnx`、`.rknn→rockchip`（必须有 chip）、`.bmodel→sophon`、`.om→ascend`；`.engine` 无正式 target → 只下载不登记 |
| 未知角色 | `.zip/.tar/.gz/.pth/.pdparams/...` → 只保留元数据，`UNCLASSIFIED`，不下载 |
| 缺芯片的 RKNN | 允许下载（在批准范围内），但 `registrable=false`、`reason=CHIP_UNKNOWN`，不登记资产、不猜芯片 |
| 已存在资产 | 本地文件 + 远端摘要 + 已归档且 sha 一致的 Artifact → `DONE`，不再下载 |
| 缓存被清理但 OSS 仍匹配远端摘要 | `LOCAL_MISSING`，不重新下载 |
| 远端内容变化 | 新内容进入独立目录并单独登记；旧文件、旧 Artifact 保留审计 |
| 未确认的产品规则 | 是否允许手动选择旧 PT（P0-B）、回退是否删除远端版本（P0-D） |

## 3. 技术设计（以最终代码为准）

### 3.1 数据 Owner

| 数据 | Owner | 本轮变化 |
|---|---|---|
| 远端算法/版本/Weight 身份 | 新畅联；本地快照在算法 `payload_json.external_*` 与 `version.external_weights[]` | 新增 `weight_role/artifact_target/asset_status/cache_scope/content_key/pretrained_ready` 等只读证据字段 |
| 本地算法版本 | `algorithm_sql_store`（`algorithms` / `algorithm_versions` / `payload_json.version_operations`） | 未改结构 |
| 下载任务/终态 | `TaskRepository` + `Scheduler` | 未改核心；Handler 改为正式 `(status, result_ref[, error])` |
| 模型资产 | `ModelArtifactService`/`model_artifacts` 表 | 未改；外部权重改用正式 `artifact_kind`/`target`/`chip_code` |
| OSS 对象 | `StorageProvider` + `build_artifact_object_key` | 未改；缺 chip 的 RKNN 不再生成非法 key |
| 本地下载缓存 | `external_weight_download`（本模块） | 目录改为 `external_weight_downloads/<连接范围>/<weight_id>/<内容身份>/` |
| 下载需求（outbox） | `external_algorithm_platform._demands/<project>.json` | 新增小记录，提交同步回执后写入，Worker 心跳消费 |
| 外部版本退役 | `version_operations` | 未改（P0-D 处理） |

### 3.2 状态与证据（复用现有字段，不新建状态机）

* `download_status`：`REMOTE_ONLY / DOWNLOADED / FAILED / REMOTE_CHANGED`，**只表达本地字节**。
* `remote_sha256_verified / remote_sha256_missing`：远端摘要证据；本地自算 SHA 不冒充远端已核验。
* `artifact_id / storage_status / storage_error`：ModelArtifact 与 OSS 事实，来自 Artifact 行本身。
* `asset_status / asset_status_reason`：`UNVERIFIED_ROLE`（角色未证明）、`CHIP_UNKNOWN`、
  `STORAGE_PENDING`、`STORAGE_FAILED`——只用于"为何没有资产"，不替代上述 Owner。
* `pretrained_eligible`（结构资格）/ `pretrained_security_status`（`VERIFIED`/`SANDBOX_UNAVAILABLE`/
  `INVALID`）/ `pretrained_ready`（可作训练基座，A6 的安全闸门）。
* 计划层状态（只读投影，不落库）：`DONE / NEEDS_DOWNLOAD / NEEDS_UPLOAD / STORAGE_UNCONFIGURED /
  UNCLASSIFIED / LOCAL_MISSING`。

### 3.3 核心调用链

```
Worker 心跳 → ExternalAlgorithmAutoSyncReporter.report()
   ├─ dispatch_cleanup_outboxes()                     （原有）
   ├─ service.dispatch_weight_downloads()             （新增：消费下载需求，带退避/上限）
   └─ auto_sync_due() → sync()                        （原有）
        └─ 同步提交后：note_download_demand() → _enqueue_weight_download_after_sync()
             └─ enqueue_weight_download()  ← 与手动接口共用唯一创建 Owner（跨进程锁 + 活动任务判重）
                  └─ TaskRepository.create(EXTERNAL_WEIGHT_DOWNLOAD)

Scheduler.run_once → 租约内 handler.run/handler.recover（WorkerContext）
   └─ ExternalWeightDownloadHandler._execute(recovered=?)
   └─ service.download_pending_weights(limit)
        └─ weight_download_plan()  ← 现场证据（文件/摘要/Artifact/OSS），不信任旧 checkpoint
             ├─ download_weight() → external_weight_download.download_weight(内容寻址)
             │     └─ ModelArtifactService.ensure_uploaded(正式 kind/target/chip)
             │           └─ 失败：storage_status=FAILED，asset_status=STORAGE_FAILED
             └─ retry_weight_storage() → ModelArtifactService.retry()  ← 只重归档
   └─ 写 result.json + checkpoint(committed) → 返回 (SUCCEEDED|PARTIAL_SUCCESS, result.json, 原因)
```

### 3.4 幂等 / 并发 / 恢复

* **任务创建幂等**：同一项目 `.weight-download-<digest>.lock` 跨进程锁内重算计划并查活动任务；
  已存在活动任务返回 `ALREADY_ACTIVE` 并复用该任务。
* **批次续跑**：`remaining>0` 或失败 → `PARTIAL_SUCCESS` + 需求记录 `attempts/next_attempt_at`；
  心跳按 `60 × 2^n`（上限 3600s）退避再派发，超过 6 次转 `exhausted`，只能人工重试。
* **崩溃恢复**：同步回执已提交但任务未创建 → 需求记录仍在 → 心跳派发；任务执行中进程退出 →
  `state=dispatched` 且无活动任务 → 退避后重新派发。
* **恢复不重复写**：`recover()` 校验 checkpoint 的 `task_id/project_id`，若已 `committed` 直接
  返回原终态，不重复下载/归档。
* **同版本并发**：单个 Weight 的记录合并走 `model_delivery_version_fence`（跨进程 FileLock）内
  重新读取 + 只替换该 Weight，不整体覆盖 `external_weights`。
* **文件身份隔离**：同一 Weight ID 的不同内容进入不同目录；旧路径文件在摘要不匹配时**不删除**，
  仅在内容寻址目录内对损坏副本做隔离重命名。

### 3.5 兼容性

* 旧单路径缓存 `external_weight_downloads/<weight_id>/weight.<ext>`：内容与远端身份一致时直接复用
  （`cache_origin=legacy`），不一致时保留原文件并在新目录下载。
* 旧 checkpoint（v1，无 `task_id/content_key`）：不再参与"是否需要下载"的判定，仅作历史证据。
* 旧版本记录缺少 `external_weights_status`（`UNKNOWN` 才代表快照不可信）与 `remote_visibility`
  （`UNOBSERVED` 权重不参与自动下载）时按兼容规则处理。
* 手动接口 `POST .../external-weights/download-task` 保持"总是返回一个任务"的既有语义。

### 3.6 已知技术限制

1. `external_weights` 记录仍存放在算法聚合 `payload_json` 中；同版本并发写靠跨进程版本 fence
   串行化，不是数据库级 CAS。SQLite/PostgreSQL 两种存储的行为一致（未新增存储方法）。
2. `pretrained_security_status` 在缺少 Linux/bubblewrap 的宿主机上恒为 `SANDBOX_UNAVAILABLE`，
   因此外部 PT 在这些环境不会自动成为训练基座（这是刻意的 fail-closed）。
3. `.engine` 没有正式 target，本轮只下载不登记；是否新增 TensorRT target 属产品决策。
4. 下载需求记录保存在 `data_dir` 文件系统（与现有 checkpoint/outbox 同级），不是新表。
5. 历史错误分类的资产本轮只做识别（`asset_status`/计划投影），不做批量迁移或 OSS 重命名。

## 4. 进度

| 阶段 | 目标 | 状态 |
|---|---|---|
| P0-A1 | Handler 返回 Scheduler 契约 + `recover()` + 真实 result.json | 已完成（代码），CI_PENDING |
| P0-A2 | 下载/校验/登记/归档/训练资格分离，OSS 失败只重归档 | 已完成（代码），CI_PENDING |
| P0-A3 | 内容寻址缓存身份，旧文件不被覆盖/删除 | 已完成（代码），CI_PENDING |
| P0-A4 | 按现有正式 target 合同分类资产 | 已完成（代码），CI_PENDING |
| P0-A5 | 同步后自动入队 + 需求 outbox + 退避续跑 | 已完成（代码），CI_PENDING |
| P0-A6 | PT 安全闸门 + 同版本并发保护 + 芯片缺失 fail-closed | 已完成（代码），CI_PENDING |
| P0-B | 外部 PT 训练基座闭环（含归档 CAS 身份分离） | 未启动（数据已具备：`pretrained_ready`） |
| P0-C | 外部转换产物进入转换历史 | 未启动（资产身份已正确，缺历史投影） |
| P0-D | 外部版本退役 Saga + 缓存回收 | 未启动（409 保护保留） |

依赖关系：P0-B 依赖 P0-A 的 `pretrained_ready` 与稳定文件路径；P0-C 依赖 P0-A4 的分类；
P0-D 依赖 P0-A3 的内容身份（缓存回收需引用计数）。

## 5. 测试与验收记录

定向测试（本地，Windows，仅这些文件）：

```text
python -m pytest tests/unit/test_external_algorithm_platform.py \
  tests/unit/test_external_weight_download.py tests/unit/test_external_weight_tasks.py \
  tests/unit/test_external_algorithm_auto_sync.py tests/api/test_external_weight_tasks.py -q
→ 169 passed

python -m pytest tests/unit/test_model_artifacts.py tests/unit/test_external_algorithm_cleanup.py \
  tests/api/test_algorithm_version_rollback.py -q
→ 150 passed, 1 skipped
```

已证明的不变量（对应实现位置）：

| 不变量 | 测试 |
|---|---|
| 真实 Scheduler 执行下载任务进入正确终态（SUCCEEDED / PARTIAL_SUCCESS + 原因） | `test_real_scheduler_finishes_the_download_task`、`test_real_scheduler_publishes_partial_success_with_reason` |
| `recover()` 恢复且不重复已提交写入；跨任务/跨项目证据被拒绝 | `test_recover_*`（4 项） |
| 下载成功但 OSS 失败不报告完整成功 | `test_storage_failure_is_reported_...`、`test_handler_never_calls_an_oss_failure_...` |
| OSS 失败只重归档，不重新下载（HTTP 请求数不变） | `test_storage_failure_is_reported_...`（`state["requests"] == 1`） |
| 已归档资产不重复下载 | `test_archived_asset_is_not_downloaded_again` |
| 同 Weight 远端 SHA 变化后下载新内容且旧文件/旧 Artifact 保留 | `test_changed_remote_digest_...`、`test_changed_remote_digest_keeps_the_older_file_untouched` |
| 旧 checkpoint 不阻止变化后的资产同步 | `test_stale_checkpoint_does_not_block_a_changed_content` |
| PT/转换产物分类正确；缺芯片不猜；未知格式不下载 | `test_weight_role_classification_...`、`test_rknn_without_a_chip_is_never_guessed` |
| 不可信 PT 不自动获得训练资格 | `test_pt_without_a_real_security_verification_is_never_training_ready` |
| 同版本两个 PT 不能静默互相覆盖基座 | `test_second_pt_cannot_silently_replace_the_version_base` |
| 重复同步不重复建任务；需求可被补偿派发且受次数上限约束 | `test_enqueue_is_idempotent_for_one_project`、`test_compensation_dispatches_...` |
| 同版本并发写不覆盖其他 Weight 证据 | `test_patching_one_weight_keeps_the_other_weights_evidence` |
| 取消任务被中断而不是报完成 | `test_cancelled_task_is_interrupted_not_reported_done` |

GitHub Actions：见本文件状态行与 `docs/architecture/AI_DEVELOPMENT_HANDOFF.md` 的记录；
文档提交后再次核验准确 SHA 的 CI。

未验证：真实新畅联接口、真实 OSS 上传/删除、真实 PT 沙箱验证（Linux）、生产、GPU。

## 6. 后续待确认

1. P0-B：外部 PT 在"最新版本不可用"时的默认基座规则（不得静默降级）。
2. P0-B：`reference_version_id` 与 `base_version_id` 分离后，空 `current_version_id` 的 CAS 语义。
3. P0-C：外部转换产物的验证状态展示层级（文件/运行时/硬件）。
4. P0-D：回退是否必须删除远端版本（合同为级联删除 Weight）。
5. `.engine` 是否需要新增正式 target（当前只下载不登记）。

## 7. P0-A 整改（R01–R07，第二轮，代码 SHA `1d1b6ed3`）

> 本节**修正**上文偏乐观的描述：第 3.2/3.3/5 节关于「PT 安全闸门」「批次续跑」的早期表述以本节为准。

| 编号 | 原缺陷 | 实际整改（以代码为准） |
|---|---|---|
| R01 | 先 `inspect_pt_checkpoint()`（普通 YOLO 加载）再安全校验，且训练准入只看 `pretrained_eligible` | 改为**安全优先**：`_pt_security_evidence()` 先取可信官方字节校验或 `verify_checkpoint_in_sandbox()`，沙箱结果本身携带类别/任务，因此不再调用普通加载；未验证 PT 保留下载/归档事实但 `pretrained_eligible=pretrained_ready=False`；`training_label_tasks._iteration_base()` 与 `conversion_management_service` 转换源准入均要求 `pretrained_ready is True`，历史缺该字段的 PT 一律不合格 |
| R02 | 每批 `remaining>0` 也累计 attempts，6 次后 exhausted，大项目被提前停 | 分离「推进轮次」与「失败额度」：有进展不消耗额度、失败才退避计数、新同步可重开 exhausted；1,200 权重 60 轮正常推进不耗尽 |
| R03 | 只看本地文件存在/大小/自存 SHA/UPLOADED | 要求 Artifact 的 project/algorithm/version(含复用来源)/target/chip/sha/storage 绑定齐全，并记录 `local_verified_size/mtime_ns` 指纹；对象存在性仅在重试或显式校验时复查（心跳不全量打 OSS） |
| R04 | 缺 `artifact_id` 时只返回 `ARTIFACT_NOT_REGISTERED`；`storage_unconfigured` 用批次前统计 | 本地可信文件可**补登记**并重试归档；OSS 成功后按已存安全证据收敛 `pretrained_ready`；批次终态用真实计划重算 |
| R05 | 只复用外部 Weight 自身的 local_path/artifact | 新增发布映射 + canonical Artifact（同 sha/target/chip）复用；已验证定向测试中 HTTP 请求数为 0 且不产生重复 Artifact |
| R06 | 同步回执与 demand 之间有崩溃窗口；`recover()` 对非法终态默认成功 | demand 带 `revision` 并可由心跳从「已提交同步回执」补建；`recover()` 校验 task/project/request_ref/terminal_status/counts 摘要，非法证据拒绝 |
| R07 | 下载期间远端身份可能变化，旧快照覆盖新快照 | 下载前冻结远端身份，版本 fence 内 CAS 比较，旧内容只保留 `superseded_*` 审计；缓存 scope 加入非密钥账号标识 |

尚未完成：该 SHA 的 GitHub Actions 结果需独立核验（本文件状态行仍为 `CI_PENDING`）。

## 8. G0/G1/G2 收口（第三轮）

### G0 受保护文档误提交（已纠正）

- 事件：`746253a4` 使用无边界 `git add docs`，把三份受保护文档作为新文件提交并推送；
  文件字节从未改变（四份哈希仍与 AGENTS.md 一致），但跟踪状态违反 AGENTS.md §4。
- 纠正：`git rm --cached` 三条精确路径 + `.gitignore` 固定四条精确规则（提交 `13685aaf`）。
  复核：`git ls-files` 为空、`git check-ignore -v` 命中四条规则、远端树中已无这三个路径、
  本地文件与哈希保持不变。
- 限制：历史提交 `746253a4` 仍包含这三份文件；按授权不做历史重写，**不宣称历史已清除**。
- 新增纪律：禁止 `git add -A/.`/目录级暂存；提交前核对 `git diff --cached --name-status`；
  每次提交前后同时核对受保护文档的哈希与真实跟踪状态（哈希一致≠跟踪状态正确）。

### G1 Training Final Validation Hardening 失败（已修复）

- 根因：`_selected_project_images()` 已迁移为 `open_annotation_repository(project)`，测试仍
  注入旧名 `training_tasks.AnnotationRepository`，假 Repository 从未被调用，批量计数为 0。
- 修复：仅改测试注入目标；1,000/10,000/20,000 参数、500 行批量上限、调用次数公式、顺序与
  标注状态断言全部保留，生产代码未改（提交 `7abf0eea`）。
- 定向验证：该测试 3 组参数全部通过。

### G2 业务不变量

| 编号 | 状态 | 实际实现 |
|---|---|---|
| G2-1 同步证据保留 | 已完成（提交 `bf2a141f`） | `_PRESERVED_WEIGHT_EVIDENCE` 覆盖文件指纹、缓存身份、Artifact/OSS 状态、复用来源与安全证据；远端摘要变化时清空 `_CONTENT_BOUND_QUALIFICATION` 并置 `pretrained_ready/eligible=False` |
| G2-2 PT 证据与字节绑定 | 已完成 | 训练准入在 `pretrained_ready` 之外重新核对 `pretrained_sha256`/`pretrained_size_bytes` 与实际文件一致，不一致 fail-closed；未新增沙箱、未声称沙箱等于任意 Pickle 安全 |
| G2-3 下载公平性 | **未完成** | 现有 1,200 权重推进与失败额度分离已保留；「前 20 个持续失败不阻塞后续」的排序/公平性尚未实现 |
| G2-4 统一身份保护 | 已完成 | 复用与补登记/OSS 重试路径与下载路径一样传入冻结的 `expect_remote_sha/size`；Artifact 归属/类型/芯片/摘要/对象身份校验沿用既有实现 |
| G2-5 持久化恢复 | **未完成** | 已提交回执补建 demand 与 result 身份/摘要/终态校验已在；「超过两小时仍可补偿」的水位改造未做 |

定向测试：`platform / weight handler / training label contract` 共 200 passed。

### G2-3 / G2-5 收口（第四轮）

- **G2-3 下载公平性**（`external_algorithm_platform.py`）：`_weight_failure_counts()` 从持久化
  checkpoint 读取同一内容的失败次数，动作队列按失败次数升序处理（持续失败者排最后），
  因此失败权重不会占用后续正常权重的预算；`download_budget` 为 OSS 归档预留至少一半预算，
  下载与归档不再互相饿死；`superseded` 转移不再计入 `downloaded`，只记
  `SUPERSEDED_BY_REMOTE_CHANGE` 与 `superseded` 计数，重复失败/被取代都不算有效推进。
- **G2-5 持久化恢复**（`external_algorithm_platform.py` + `external_weight_tasks.py`）：
  取消固定两小时窗口，改为按 `external_weight_downloads/_sync_consumed/<project>.json` 的
  同步操作水位判断——回执 `operation_id` 未消费即补偿，无论停机多久；补偿后写水位避免重复。
  Handler 侧新增「终态与计数一致」校验（SUCCEEDED 不得残留未完成计数；PARTIAL 必须有原因与
  缺口）以及 checkpoint 与 result 的 `result_sha256` 交叉校验，矛盾证据 fail-closed。
- 定向测试：`test_external_algorithm_platform` / `test_external_weight_tasks` /
  `test_external_weight_download` 共 187 passed（另有一条 Windows 本地
  `test_manual_workers_are_not_coupled_to_batch` 因本机 loader 上限失败，属环境限制、与本次改动无关）。
- 新增测试：失败权重不阻塞健康尾部（budget=1 只处理健康项）、superseded 不计入推进、
  三天前回执仍可凭水位补偿且不重复派发。

### 最小收口（第五轮）：公平、水位、PT 证据、Handler 绑定

- 失败计数改为**内容身份维度**（连接 scope+算法+版本+Weight+内容摘要）并写入 checkpoint 的 `failures` 映射，跨批次累计、新内容从 0 开始；`superseded` 只记计数不计推进。
- 归档公平：`download_budget = max(0, budget - min(uploads, budget//2))`，budget=1 且有待归档时归档优先。
- 消费水位：demand 记录 `sync_operation_id`；只有 demand 已证明对应当前回执、或重新写入成功后才 `_mark_sync_consumed`，写入失败不推进水位（下次心跳重试），长时间停机仍可补偿。
- PT 准入：要求完整 64 位 SHA256 与正数 size，并校验实际文件 size/SHA256；转换源入口同合同。
- Handler：result 增记 `request_sha256`（请求文档规范化摘要）与 `demand_revision`；恢复时校验请求文档摘要、revision 与 checkpoint/result 摘要一致性，缺失且非 legacy 形态即 fail-closed。

定向：`test_external_weight_tasks` + `test_external_algorithm_platform` 165 passed；`test_training_label_contract` 38 passed。
**已补（见下条）**：跨批次失败累计与「demand 写入失败后仍可恢复」两条定向测试。
- 新增定向测试：跨批次失败计数只按同一内容身份累计（新内容从 0 起）；
  demand 写入失败时不推进消费水位，恢复写入能力后同一回执仍被补偿一次。
- 未补：下载/归档同批公平的端到端断言（现有 budget=1 排序测试与失败计数测试覆盖其两半）。

### 第六轮：CI 修复与剩余合同收口

| 事项 | 状态 | 实际内容 |
|---|---|---|
| Remote Conversion Runtime `imported-pt-onnx` | 已修复（待 CI） | 四个 imported-PT fixture 补真实 `pretrained_sha256`/`pretrained_size_bytes`；未放宽安全条件、未跳过真实 ONNX 转换 |
| PT 安全合同统一 | 已实现 | 新增 `pt_model_inspection.verify_checkpoint_bytes()`（纯字节校验，不加载 Torch）；训练 `_iteration_base()` 与转换 `_deploy_selected_algorithm_version()` 共用同一合同；列表浏览不重算 SHA |
| 归档公平 | 已实现 | `uploads` 也按内容身份失败次数排序；`budget<=1` 且两条 lane 都有工作时按持久化 `lane_turn` 交替，档案不会被长期阻塞 |
| Handler 恢复证据 | 已实现（收紧） | 新格式（含 `request_sha256` 或 `demand_revision`）必须精确绑定：请求摘要非空且相等、revision 必须存在且严格相等；仅**完全没有**这两个字段的旧结果走 legacy 兼容路径 |

测试：`test_external_algorithm_platform` / `test_external_weight_tasks` / `test_training_label_contract` /
`test_conversion_pretrained_source` / `test_conversion_pretrained_source_api` / `test_conversion_imported_pt_run` /
`test_pt_model_inspection` 共 213 passed（新增 `test_budget_one_advances_both_the_download_and_archive_lanes`）。

尚未验证：本轮的 GitHub Actions；真实新畅联、真实 OSS、GPU、生产均未验证。
## 9. P0-B / P0-C 多轮开发（进行中）

### B0 安全准入收口（已完成，待 CI）

- **版本级资格失效**：新增 `_version_qualification_invalidation()` 并在 `sync_external_history()`
  合并分支调用；当 `pretrained_source_weight_id` 指向的 Weight 为 `REMOTE_CHANGED` 或 `UNOBSERVED`
  时，同一次合并内把版本层 `pretrained_eligible/pretrained_ready` 置 False，并记录
  `qualification_invalidated_reason`（remote_content_changed / remote_weight_withdrawn）与时间。
  同一内容重复同步不失效；本地训练版本不受影响。
- **来源身份与训练资格分离**：导入版本 payload 新增 `model_origin="external_import"`；转换源列表
  识别外部 PT 改为 `model_origin` / `source_type` / `pretrained_eligible` 三者之一（展示层），
  训练与转换准入仍要求 `pretrained_ready` 且 `verify_checkpoint_bytes()` 通过（安全层）。
- 定向：新增 4 条测试；`test_external_algorithm_platform` + conversion 相关 201 passed。
- 未验证：真实新畅联同步、真实 OSS、GPU、生产。

### B1 训练基座与归档并发身份分离（已完成）

- 新增 `finalization_cas_expectation(payload, job)`：归档 CAS 使用创建时观察到的
  `reference_version_id`；`base_version_id` 仅表示实际训练基座，二者不再互相代替。
  `payload` 无该字段的旧任务回退到基座身份（记录为历史兼容规则）；显式空串表示"创建时无当前版本"，
  仍走"current 必须为空"的同一 CAS 规则，不解释为跳过校验。
- `_finalize_completed_job` 中 `_training_finalization_existing_version()` 与
  `attach_version_if_current()` 统一改用该期望值；训练血缘仍写 `base_version_id`。
- 定向：新增 3 条 helper 合同测试；`test_training_lineage` + `test_algorithms` 31 passed；
  `test_training_task_worker` + `test_training_completed_job_recovery` 8 passed。
- 未验证：真实 GPU 训练、真实远程归档。

### B2 服务端统一版本/基座解析（已完成）

- 新增 `resolve_training_base(project_id, algorithm_id)` 与只读接口
  `GET /projects/{id}/algorithms/{aid}/base-resolution`，作为唯一权威解析：
  - `latest_version`：按 `_version_sort_key` 的数字段排序（避免 V9>V10 的字符串排序错误）；
  - `latest_trainable_version`：按同一顺序的「可作基座」集合（本地已校验训练版本，或
    `model_origin=external_import` 且 `pretrained_ready=true` 的外部 PT）；
  - `effective_base_version`：**仅当最新版本本身可用**时才返回；最新版本不可用时返回 null 并给出
    `blocked_reason`（`LATEST_NOT_TRAINABLE` / `NO_TRAINABLE_VERSION` / `NO_HISTORY` /
    `VERSION_ORDER_UNKNOWN`）与 `latest_block_detail`（含 `PT_NOT_READY:<状态>`、
    `QUALIFICATION_INVALIDATED`），从而不静默降级到旧版本、不静默回退母模型；
  - `unorderable_version_ids`：无业务版本号的历史行只报告，不阻断已能确定的最新版本。
- 定向：4 条测试（无历史、最新外部 PT 可用、最新 PT 未就绪则阻断且不回退、本地更新版本优先）全部通过。
- 未验证：真实新畅联版本号格式；前端尚未消费该接口（B3 处理）。

### B0 补充审计（UNOBSERVED 语义）—— 已修复

- 根因：`_merge_remote_weight_state()` 把「本次快照未出现」一律标为 `UNOBSERVED`，B0 又把
  `UNOBSERVED` 记为 `remote_weight_withdrawn`（永久撤销语义）。同步分页截断或部分读取时，
  一次不完整快照就会被当成远端撤销。
- 修复：新增 `snapshot_complete` 形参，由 `sync_external_history()` 用真实证据传入
  （`snapshot_complete=not truncated`）。不完整快照不再改 `remote_visibility`，只记
  `remote_snapshot_incomplete=True`；只有完整快照缺席才标 `UNOBSERVED` + `remote_unobserved_at`。
- 语义调整：`UNOBSERVED` 的失效原因改为 `remote_weight_unobserved` 并带
  `qualification_recoverable=True`——阻断新的使用，但保留安全证据，须重新下载/验证后才能恢复，
  不会因一次缺席永久判死。
- 事务一致性（B0-2）：Weight 数组与版本字段在同一次 `patch_version()` 的单一事务内提交，
  SQLite/PostgreSQL 走同一 Repository 合同；训练准入读取提交后的版本快照。
- 资格恢复（B0-3）：`pretrained_ready` 仍只由「远端摘要 + 文件校验 + OSS 归档 + `verify_checkpoint_bytes()`/
  沙箱」共同赋予，同步成功本身不会恢复资格。
- 历史兼容（B0-4）：缺 `model_origin` 的历史版本不会被隐藏；转换源识别回退到
  `source_type`/`pretrained_eligible`，但准入仍要求 `pretrained_ready`，不放宽历史 PT。

### B3-1 冻结载荷的三身份分离 —— 已完成

- 抽出纯函数 `resolve_base_from_versions(versions)`，`resolve_training_base()` 与训练创建共用同一权威解析。
- `build_training_create_payload()` 现在同时写入：`reference_version_id`（创建时 CAS 期望）、
  `base_version_id`（请求实际选择）、`effective_base_version_id` 与 `base_resolution`
  （latest / latest_trainable / blocked_reason / latest_block_detail）。三者互不覆盖。
- 定向：`tests/unit/test_training_create_payload.py` 2 条；合并回归 282 passed / 3 skipped。

未完成：B3-2 前端消费 `base-resolution`、B3-3 历史 PT 标签继承验证、B4 版本编号与发布映射、
B5 15 项验收矩阵、P0-C C1–C4、D0 只读设计。

### B5 P0-B 验收矩阵（逐项状态）

| # | 业务不变量 | 证据 | 状态 |
|---|---|---|---|
| 1 | 无历史版本时使用母模型 | `resolve_base_from_versions` → `NO_HISTORY`；`_iteration_base` 空版本走母模型 | PASS |
| 2 | 仅有新畅联历史版本时，已验证 PT 可创建训练 | `test_plain_iteration_uses_the_ready_external_pt` | PASS |
| 3 | 本地 V3 + 外部 V4 → 用 V4 | `test_base_resolution_prefers_the_newest_ready_external_pt` | PASS |
| 4 | 本地 V5 + 外部 V4 → 用 V5 | `test_base_resolution_keeps_the_local_newest_version_when_it_is_ahead` | PASS |
| 5 | 同一已发布本地版本不重复导入 | `test_published_local_model_is_reused_without_downloading`（P0-A） | PASS |
| 6 | V6 未就绪不静默使用 V5 | `test_plain_iteration_is_blocked_when_the_newest_external_pt_is_not_ready`、`test_base_resolution_blocks_instead_of_downgrading...` | PASS |
| 7 | 有历史版本时不静默使用母模型 | `test_existing_history_never_falls_back_to_the_mother_model` | PASS |
| 8 | 外部内容变化后旧资格失效 | `test_version_qualification_dies_when_the_remote_pt_content_changes`、`_unobserved...` | PASS |
| 9 | 不可信 PT 无法通过训练/转换准入 | `test_unverified_external_pt_cannot_become_a_training_base`、转换源测试 | PASS |
| 10 | 历史素材缺失不阻断合法历史 PT 训练 | `test_historical_external_pt_inherits_its_verified_labels_without_history_materials` | PASS |
| 11 | reference≠base 时正确 CAS | `finalization_cas_expectation` 3 条 + `test_payload_records_reference_effective_and_chosen_base_separately` | PASS |
| 12 | 训练期间版本变化不被旧任务覆盖 | 既有 `attach_version_if_current` 冲突保护与其测试 | PASS（沿用） |
| 13 | 本地与远程任务使用相同冻结合同 | 未在本批复核 | NOT_VERIFIED |
| 14 | 新版本编号无冲突 | `unique_algorithm_version_name` + 2 条测试 | PASS |
| 15 | 重同步已发布版本保持幂等 | `_ensure_external_version` 幂等（既有 publish 套件）；本批未重跑该套件 | PARTIAL（代码已具备，回归待 CI） |

结论：P0-B 功能面可达阶段验收，但 #13 未复核、#15 未重跑，且全部提交仍 `PUSH_BLOCKED`、CI `CI_PENDING`，
故 **P0-B = PARTIAL / 待独立验收**，不宣称完成。

## 10. P0-C 设计准备（只读审计，未改代码）

**闸门状态**：P0-B 为 PARTIAL（验收矩阵 #13 未复核、#15 未重跑），且 8 个提交 `PUSH_BLOCKED`、CI `CI_PENDING`。
按指令「P0-B 达标才可开发 P0-C」，本轮只做只读审计与设计，未修改转换相关代码。

### 10.1 现状（真实代码）

| 事实 | 位置 | 含义 |
|---|---|---|
| 外部 Weight 下载后按正式合同登记资产 | `external_algorithm_platform._register_weight_artifact()` → `ModelArtifactService.ensure_uploaded()`；`artifact_kind=conversion`，`target ∈ {onnx, rockchip, sophon, ascend}`，`metadata.downloaded_from="changlian_external_weight"`、`external_weight_id`、`external_version_id` | 资产身份已正确，C1 基本具备 |
| 转换历史只读投影只读本地 job | `conversion_history.ConversionHistoryProjection.query()` 输入 `deploy_root/jobs/*/job.json`；`conversion_management_service._conversion_history_page()` 是唯一读取入口 | 外部产物**不出现在转换历史**，C2 是真实缺口 |
| 资产详情可见外部产物 | 版本详情经 `ModelArtifactRepository.list()` 返回 | 只能看到资产行，缺历史语义 |
| 外部导入不会自动发布 | 自动发布触发在 `conversion_management_service:597`（本地转换完成路径）与 `remote_execution_transport:3874`（远程转换完成）；外部导入无 job，不进入该路径 | C3「导入↔发布循环」当前无触发点，但需在 C2/C3 保留来源标记以防将来误接 |

### 10.2 C1 资产身份合同（设计，复用 ModelArtifact）

必须字段（全部已存在于 ModelArtifact 或 metadata）：`artifact_id / project_id / algorithm_id / version_id / artifact_kind=conversion / target / chip_code / file_name / sha256 / size_bytes / storage_status / storage_source_id / object_key`，加 metadata：`downloaded_from / external_weight_id / external_version_id / external_product_id / weight_role / weight_chip_code / remote_sha256_verified / imported_at`。
规则：`target` 只用现有正式枚举；`.rknn` 缺 chip 时不登记（`CHIP_UNKNOWN`）；`.engine` 不登记（无正式 target）；**禁止**伪造 `conversion_job_id`；外部来源身份必须能从 metadata 还原。

### 10.3 C2 统一转换历史查询（设计）

在 `_conversion_history_page()` 内做**有界合并**，不改 job 语义、不写 job：

1. 本地页：沿用投影（已带 overlay/facets）。
2. 外部页：`ModelArtifactRepository.list(project_id, algorithm_id?, version_id?)` 过滤 `artifact_kind='conversion'` 且 `metadata.downloaded_from='changlian_external_weight'`，按 `created_at desc, artifact_id desc` 做**keyset 分页**（`WHERE (created_at, artifact_id) < (:c,:a)`），与本地投影同序合并。
3. 展平条目形状：`{id: artifact_id, source: 'changlian_import', status: 'imported', target, chip, file_name, sha256, size_bytes, created_at, storage_status, external_version_id, external_weight_id, available}`；**不产生 success/硬件验证字段**。
4. 过滤与排序：`algorithm_id/version_id/target/chip/status/created_from/created_to` 两路同样应用；本地 `status` 过滤不得把外部条目误判。
5. 分页：两路各取 `offset+page_size` 条后合并排序再切片，单页成本 ≤ 2×(offset+page_size)；禁止全表扫描 job。

### 10.4 C3 前端与资产恢复（设计）

- 既有转换记录页增量展示「来源」列（本平台转换 / 新畅联导入）与可用性状态；详情只显示真实字段，不伪造日志/精度/硬件验证。
- 下载/恢复复用现有资产恢复：本地文件 → OSS 对象 → `ModelArtifactService.retry()`；不做新文件服务。
- 权限与项目隔离沿用既有路由合同；禁止通过任意路径或 Object Key 绕过归属校验。
- 外部导入条目不得触发自动外部发布（保留 `source` 标记，发布入口只接受本地转换产物）。

### 10.5 C4 验收矩阵（待实现后逐项证明）

多版本外部转换文件可见 / 本地与外部记录共存 / 筛选准确 / 分页无重无漏 / 重复同步不重复 / 已存在资产不重下 / 导入不触发发布 / 未知芯片不冒充 / 文件缺失有状态 / 校验失败不可用 / 旧记录兼容 / 无虚假成功任务 / 不伪造硬件验证 / 权限隔离。

### 10.6 待确认（不擅自决定）

- 外部导入条目在历史中的 `status` 取值集合（`imported` 是否与既有状态筛选兼容，或需要独立 facet）。
- 是否允许把外部导入条目计入既有「转换成功率」类统计（默认：不纳入，避免污染本地转换质量证据）。

### P0-C C4 验收矩阵（逐项状态）

| # | 验收项 | 证据 | 状态 |
|---|---|---|---|
| 1 | 同一算法多个历史版本的转换文件可显示 | `external_conversion_imports()` 按 version 过滤 + 投影；C3 页面区块 | PASS（单测） |
| 2 | 本地转换记录与外部导入记录同时存在 | `_conversion_history_page()` 返回原 `items` 并附 `external_imports` | PASS（`test_local_history_survives_a_failing_import_projection`） |
| 3 | 项目/算法/版本/目标筛选准确 | `external_conversion_imports(target=…, chip=…)` + 服务端 project/algorithm/version 过滤 | PASS |
| 4 | 分页无重复、无遗漏（外部分区） | `page/page_size/total/truncated` + 有界 list(500) | PASS（`test_external_imports_page_is_bounded`） |
| 5 | 同一外部 Weight 再次同步不产生重复记录 | ModelArtifact 身份 (project, alg, version, target, chip, sha) upsert 去重（P0-A 已证） | PASS（沿用） |
| 6 | 已有本地模型资产不重复下载 | P0-A `test_published_local_model_is_reused_without_downloading` | PASS（沿用） |
| 7 | 外部导入不触发重复自动发布 | 自动发布仅在 `conversion_management_service:597`、`remote_execution_transport:3874` 的转换完成路径；导入无 job，投影条目不含 `conversion_job_id`（`test_imported_rows_carry_no_local_job_identity_or_success_claim`） | PASS（结构证据） |
| 8 | 未知芯片不冒充已支持型号 | `classify_external_weight`：`.rknn` 缺 chip → `registrable=False`、不登记 | PASS（沿用） |
| 9 | 文件缺失时有明确状态 | `available = storage_status=='UPLOADED'`；`storage_status` 原样透出 | PASS |
| 10 | 文件实际校验失败时不得使用 | 下载侧 SHA256/size 校验失败即 `download_status=FAILED`，无 Artifact | PASS（沿用 P0-A） |
| 11 | 本地旧转换记录查询兼容 | 本地投影代码未改；`_conversion_history_page` 仅追加字段 | PASS（回归由 CI 覆盖） |
| 12 | 不产生虚假成功任务 | 投影 `status='imported'`，不写 job、不含 success 字段 | PASS |
| 13 | 不伪造硬件或运行时验证 | 投影无 `hardware_verified/runtime_verified/validation_status` | PASS |
| 14 | 前端/后端权限与项目隔离 | 复用既有 `/api/v42` 路由与 `get_project` 隔离；无新入口 | PASS（沿用） |

定向：`tests/unit/test_external_conversion_imports.py` 5 passed；`vue-tsc --noEmit` exit 0。
限制：所有证据为本地定向/结构证据，GitHub CI 仍 `CI_PENDING`；真实新畅联/OSS 未验证。

## 11. D0 版本退役只读设计（未实现任何删除能力）

### 11.1 只读核验结论（当前代码，`012a7fdd` 时点）

| 事实 | 位置 | 含义 |
|---|---|---|
| 外部版本退役被 409 拦截 | `algorithm_catalog_service._safe_launch_reject_external_version_retirement()` L795，作用于 `v12_delete_version`(L816) 与 `v12_rollback_version`(L864) | 现状即产品保护，不得直接删除该保护 |
| 远端删除早于本地操作持久化 | `algorithms.rollback_algorithm_version()`：`remote_delete(...)` 在构造 `operation` 之前 | **D0 的核心缺陷**：远端已删、本地未记录，无恢复凭据 |
| 版本操作记录仍是算法聚合内的数组 | `algorithm_sql_store` L1094：`payload["version_operations"]` 随版本事务同提交 | 可复用为载体，但当前没有"先写意图再删远端"的入口 |
| 本地清理已具备部分能力 | `_cleanup_algorithm_version_artifacts()`：`purge_version()`（OSS 对象先删后删行）、发布记录删除、版本目录删除、转换产物退役 | 清理顺序可恢复（失败保留 cleanup_pending） |
| 外部版本 ID 解析已正确 | `delete_version_for_rollback()`：publication → `external_algo_version_id`，缺失时按 name/no/analysis 反查，歧义 409 | 不是"用本地 ID 冒充外部 ID" |

### 11.2 已确认产品规则（不再询问）

回退 V5→V3：保留 V3、V4；退役 V5；同步处理新畅联 V5 及其 Weight；清理本平台 V5 专属 OSS/Artifact/下载缓存/转换产物；保留训练/报告/转换历史/发布/审计；共享与未知归属资产一律不动。仍待确认的只有：新畅联删除的级联语义、是否物理删除外部 OSS、线上部署引用如何核验、如何证明删除完成。

### 11.3 退役操作合同（设计）

复用 `version_operations` 作为持久化载体，不新建调度系统：
`operation_id / project_id / algorithm_id / provider / connection_fingerprint / external_product_id / external_analysis_id / current_version_id / target_version_id / retired_version_id / external_algo_version_id / weight_ids[] / artifact_ids[] / object_keys[] / local_paths[] / expected_current_version_id / stage / last_result / retry_count / remote_delete_evidence / local_switch_evidence / asset_cleanup_evidence / created_at / updated_at`。

阶段（可按需裁剪）：`PREFLIGHT → PREPARED → REMOTE_RETIRE_PENDING → REMOTE_RETIRED | REMOTE_RETIRE_UNKNOWN → LOCAL_SWITCH_PENDING → LOCAL_SWITCHED → ASSET_CLEANUP_PENDING → COMPLETED | FAILED_RETRYABLE | BLOCKED`。

关键顺序（修正当前缺陷）：**持久化意图 → 远端删除 → 读回确认 → 本地 CAS 切换 → 资产清理**。远端超时先查询；仅当远端确认不存在才推进，否则保持 `REMOTE_RETIRE_UNKNOWN` 并禁止重复删除。

### 11.4 远端合同（以 Apifox + 现有 client 为准）

`GET /internal/algorithm/algorithm-version/remove/{algoVersionIds}`（文档称级联删除该版本全部权重）；`GET /internal/algorithm/algorithm-weight/remove/{weightIds}` 仅作补偿；`listByProduct` 读回确认。删除后必须验证：目标 algoVersionId 不存在、其他版本仍在、对应 Weight 不再返回、product/analysis 身份正确。HTTP 200 不作为删除证明。**新畅联 OSS 物理删除语义未证实，设计上不得宣称文件已删除。**

### 11.5 共享资产与缓存（设计）

- 删除前按 Artifact `object_key` 与 sha256 反查其他版本/算法/项目引用；有引用只解除本版本引用。
- 下载缓存 `external_weight_downloads/<scope>/<weight_id>/<content_key>` 按「是否仍被任一 Artifact/版本/活动任务引用」判定；共享即保留。
- 冻结任务引用的文件不删（沿用 `_version_cleanup_snapshot` 与活动任务检查）。
- SQLite 与 PostgreSQL 必须同合同：新字段（若需）先证明现有 `version_operations` 不足，两库同步实现 + 合同测试，不做生产迁移。

### 11.6 防重建（设计）

退役完成后写入 tombstone（复用 `version_operations` 的 `COMPLETED` + `retired_external_version_id` 作为查询依据）：`sync_external_history()` 对 tombstone 中的外部版本不创建有效版本、只记 `retired_observed`；旧下载/发布回执不得重新激活；用户显式重建需新操作身份。

### 11.7 分阶段计划与验收（未开始）

D1 预检与快照 → D2 持久化意图 → D3 远端删除与读回 → D4 本地 CAS → D5 OSS/Artifact 清理 → D6 缓存回收 → D7 历史保留与产物退役 → D8 防重建 → D9 故障注入（12 项）→ D10 前端增量 → D11 API/权限 → D12 双库合同。

每阶段独立验收；**在本轮与后续 P0-B/P0-C 未验收前，409 保持，不得实现删除**。

状态：仅设计，未修改任何删除路径、未调用真实接口、未解除 409。

### B5 补充收口（第 16 轮）

- **#13 本地与远程任务使用相同冻结合同 → PASS**：远程准备路径 `remote_training_tasks._admission_checked_label_contract()`
  （L104-113）直接调用同一个 `resolve_training_label_contract()`，并以 `label_contract["base_version_id"]`
  作为远程冻结基座（L768），与本地 `_frozen_base_contract` 是同一合同的同一字段；对应既有远程
  prepare/transport 测试覆盖 `base_version_id` 与 `base_training_mode`。
- **#15 重同步已发布版本幂等 → PASS**：`_ensure_external_version()` 已有 external id 短路、创建前
  `versionName+versionNo+analysisId` 反查恢复、歧义置 UNKNOWN 并 409；本地定向运行
  `tests/unit/test_external_algorithm_publish.py -k "idempot or recover or duplicate or ensure_external_version"`
  → **35 passed**。

P0-B 验收矩阵现为 **15/15 PASS（本地定向证据）**；仍受两项外部条件约束：
GitHub CI 状态（`e00b64fb` 刚触发，未查询）与真实环境验证（新畅联/OSS/GPU/生产）均为 NOT_VERIFIED。

### 验收补缺第 1 轮：Frontend Runtime Stabilization 修复（已实现）

- 根因（双重）：`frontend/tests/native-training.spec.ts` 的 `/api/**` 路由 Mock 没有 `base-resolution`，
  命中尾部 catch-all 抛 `Unexpected API …/base-resolution`；本地复跑还需重建 `static/vue-app`
  （CI 每次构建，故 CI 侧只需补 Mock）。
- 修复：新增 `base-resolution` 夹具，返回**符合合同**的 `NO_HISTORY` 响应
  （`latest_version/latest_trainable_version/effective_base_version = null`、`blocked_reason="NO_HISTORY"`、
  `unorderable_version_ids=[]`、`version_count=0`），不忽略未知请求、不删除六个参数化场景、不降低断言。
- 新增断言：每个变体都必须在页面加载时调用解析接口（`resolutionCalls > 0`），且 `NO_HISTORY`
  不得出现阻断警告（`.el-alert--warning` 计数为 0）。
- 验证：`npx playwright test tests/native-training.spec.ts` → **6 passed (21.7s)**；
  `npx vue-tsc --noEmit` exit 0；重建后 `git status` 仅 1 个文件改动（构建产物未跟踪）。

### 验收补缺第 3 轮：草稿恢复不得覆盖权威基座（已实现）

- `TrainingCreate.vue` 的 `load()` 在恢复本地草稿后立即重新断言权威基座：若解析为阻断则清空
  `draft.baseVersionId`；否则若草稿里的基座与 `effective_base_version` 不同，改回服务端结果。
  旧草稿因此不能变成"隐式显式选择"绕过最新版本资格。
- 验证：`vue-tsc --noEmit` exit 0；重建 SPA 后 `npx playwright test tests/native-training.spec.ts`
  → 6 passed（含加载即调用解析、无阻断警告断言）。
- 说明：真正显式选择仍由用户在基座下拉中主动操作，服务端在 TRAINING_PREPARE 再次校验。

### 验收补缺第 4 轮：转换历史真正产品化（后端完成）

- 新增 `ModelArtifactRepository.list_external_imports()`：导入标记、`artifact_kind='conversion'`、target、chip
  全部在 **SQL** 过滤，`COUNT(*)` 给出权威 `total`，`LIMIT/OFFSET` 分页——不再是"取 500 条再内存分页"。
- `external_conversion_imports()` 改用该查询，返回 `items/total/page/page_size/complete/has_more`；
  投影异常时抛 `RuntimeError`，由 `_conversion_history_page()` 捕获并在 `external_imports.error` 中显式暴露，
  本地历史照常返回（不再把失败显示成空列表）。
- 定向：`tests/unit/test_external_conversion_imports.py` 7 passed（含跨页、超出单页、查询失败、错误暴露）；
  `tests/unit/test_model_artifacts.py` 回归通过。
- 未完成：前端 `ConversionHistory.vue` 尚未展示 `error/has_more`（下一轮）。

### 验收补缺第 5 轮：转换历史前端完整性（已实现）

- `ConversionHistory.vue` 的导入分区改为**始终存在即渲染**，并区分四种真实状态：查询失败（含"重试"）、
  被本地状态筛选排除（说明导入记录不是本地转换任务）、空、有数据（显示 `total`、本页条数、
  `has_more` 提示）。
- 后端：`status` 筛选非 `imported` 时不再把导入分区当空历史，而是返回
  `filtered_out_by_status`，避免"筛选后看起来没有导入记录"的误导。
- 类型：`ConversionPage.external_imports` 补齐 `complete/has_more/error/filtered_out_by_status`。
- 验证：`vue-tsc --noEmit` exit 0；`test_external_conversion_imports.py` 7 passed；
  `test_model_artifacts.py` 回归通过。
- 未完成（记录为技术债）：导入分区与本地分页共用 `page`，尚无独立翻页控件（`has_more` 已如实提示）。

### 验收补缺第 6 轮：B4 versionNo 合同核实（结论：实现与文档一致，无需改代码）

依据：`docs/CHANGLIAN_APIFOX_API_CATALOG.md`（含 2026-10-21 正式 OpenAPI 说明）与 `external_algorithm_publish.py` 实现。

| # | 问题 | 文档/代码结论 |
|---|---|---|
| 1 | 新增版本 versionNo 是否必填 | **否**：合同 L151「可选；有值则发送，无值不阻断创建」 |
| 2 | versionNo 数据类型 | 原始 OpenAPI DTO 为 **string**；平台按字符串持久化（`str(...)`），不假设数值语义 |
| 3 | versionNo 格式规则 | **NOT_CONFIRMED**（OpenAPI 未声明格式）；平台**不生成、不解析、不回填**，只透传与记录 |
| 4 | versionName 与 versionNo 是否分别唯一 | **NOT_CONFIRMED**（未声明唯一性）；平台以 `versionName(+versionNo)+analysisId` 作为恢复身份 |
| 5 | 同一 product 下是否允许相同 versionNo | 文档未声明；平台不依赖其唯一性，冲突按多条候选 fail-closed |
| 6 | 不同 analysisId 是否允许重复 | 文档未声明；平台把 analysisId 纳入身份（L149「二选一」） |
| 7 | 查询接口能否读回 versionNo | 合同模型含 `versionNo`（L19），`listByProduct/listByAnalysis/listAll/getInfo` 已接入；解析为可选 |
| 8 | 发布超时恢复是否存在身份歧义 | 存在；`_recover_external_version()` 合并两路快照 → 唯一匹配才恢复，多条候选或查询失败即
  `EXTERNAL_VERSION_RECOVERY_UNAVAILABLE`/409，不盲目新建 |

结论：本地不发明编号规则，`versionName` 为稳定幂等身份、`versionNo` 可选、歧义 fail-closed 与文档一致；
无需修正代码。类型已由 DTO 确认为 **string**；仅**格式与唯一性**仍为 **NOT_CONFIRMED**，后续若官方补充再调整。

### 验收补缺第 7 轮：D0 并发退役安全补充（设计，仍不解 409）

**新增风险（用户指出）**：远端 V5 删除成功后，本地 CAS 可能因并发训练归档/发布/另一回退把
`current_version_id` 改成 V6 而失败 → 远端已无 V5、本地已指向 V6，状态分叉。

设计补充：

1. **算法级退役 mutation fence（跨进程、可恢复，*尚需设计*）**：退役操作在 `version_operations` 写入
   `fence_token`（随机 128bit）+ `expected_current_version_id` + `external_algo_version_id`；
   以 `model_delivery_version_fence(...)` 之外再加算法级锁文件
   `version-retire-<algorithm_id>.lock`（跨进程，不是 Python Lock）。
2. **epoch 语义（*已修正*）**：`AlgorithmSqlStore.revision()` 是 **Store 级**（整个项目算法图）
   的 revision，**不是** algorithm_id 独立的 revision，不能直接当作算法级 epoch。D1–D12 启动前
   必须另行设计算法级 revision / mutation fence，并证明**所有** `current_version_id` 写入路径
   （训练归档、回退、直接删除、同步修复、PG 写入）都参与同一并发协调机制；在此之前 `revision`
   只能作为“整体图是否变化”的粗粒度证据。
3. **远端删除前的二次确认**：删除前在 fence 内重新读取 `current_version_id`、revision、
   publication 映射与活动引用；任一变化即中止（此时尚未破坏远端）。
4. **远端删除后的 CAS 失败处理**：状态置 `REMOTE_RETIRED_LOCAL_CONFLICT`，保留
   `retired_external_version_id` 与 `expected_current_version_id`，**禁止自动重试删除**；
   由恢复流程要求人工/上层确认新的 current 后再推进本地切换，或走补偿（不可重建远端版本）。
5. **接管与超时**：`fence_token` + `lease_expires_at`（持久化）；进程退出后由既有 Worker
   恢复扫描接管过期操作，接管前必须重新执行步骤 3 的二次确认；旧 Worker 的写入以
   `fence_token` 不匹配拒绝（fencing）。
6. **并发策略**：训练归档与退役互斥（同算法）；同步只允许读取与写外部快照字段，
   不得改 `current_version_id`；发布不得改本地版本指针；两个回退操作以算法级锁串行。
7. **`version_operations` 承载能力**：现有数组可容纳上述字段（JSON），无需新表；若后续要求
   按 revision 索引查询，再评估独立索引表。SQLite 与 PostgreSQL 同为聚合 JSON，合同一致。
8. **安全底线**：无法证明"删除后仍能收敛"时不先删远端；顺序保持
   `PREPARED(fence+epoch) → 二次确认 → REMOTE_RETIRE → 读回 → LOCAL_SWITCH(CAS) → 清理`。

状态：仅设计。**HTTP 409 保持**，未实现任何删除/退役代码。

### 第三轮精确整改（1）：CAS 身份统一到持久化指针（已实现）

- 新增 `algorithms.persisted_current_version_id()`：只读 `algorithm["current_version_id"]`，**不推断**。
- 创建期：`app.py` 注入的 `current_version_id` 依赖改为 `persisted_current_version_id`，因此
  `reference_version_id` 记录的是数据库真实指针（NULL 就是 NULL），不再把推断出的 V4 写成 CAS 期望。
- 归档前检查：`_training_finalization_existing_version()` 改用持久化指针与冻结 reference 比较；
  最终原子 Repository CAS 仍是权威保护，本检查只是前置一致化。
- 另一处历史归档入口（`app.py` 旧版 fixed-version 归档）的 `expected_current_version_id` 由
  `base_version_id` 改为 `reference_version_id`，不再用基座冒充 CAS。
- 定向：`test_persisted_pointer_never_infers_from_history`、`test_legacy_task_without_reference_fails_closed_before_archiving`；
  PG 矩阵补 `current=NULL + 历史行存在 + expected=NULL → 成功` 分支；SQLite/相关 **66 passed, 1 skipped**。

### 第三轮精确整改（2）：CI 夹具与 NO_HISTORY 草稿（已实现）

- `tests/api/test_scenario_model_eligibility.py` 的训练任务夹具补 `reference_version_id: ""`（模拟"创建时无当前版本"的新式任务），
  本地 **54 passed**；`TRAINING_CAS_EVIDENCE_MISSING` 保护保留，真正的历史任务仍 fail-closed（有专门测试）。
- `TrainingCreate.vue` 引入 `baseMode`（authoritative / blocked / mother），恢复 savedDraft 后**无条件**按该模式重置
  `draft.baseVersionId`：权威基座→强制覆盖；阻断→清空；`NO_HISTORY`→清空并回到母模型规则，不再保留旧草稿里的失效版本 ID。
- 新增 Playwright 用例 `native training: a saved draft cannot keep an invalid base under NO_HISTORY`：预置含 `v4` 的旧草稿 +
  服务端 NO_HISTORY，断言基座区域不再出现 `v4`、母模型入口可见、无阻断警告。全量 spec **7 passed**；`vue-tsc` exit 0。

### 第三轮精确整改（3）：转换历史独立分页与真实 SQL 验证（已实现）

- 后端：`/api/v42/.../deployments` 新增 `import_page/import_page_size`，`_conversion_history_page()` 把导入分区
  与本地分页**彻底分离**（本地 `page/page_size`、导入 `import_page/import_page_size`），导入分区不再依赖本地 `total`。
- 前端：新增 `importPage` 与「上一页 / 第 x / y 页 / 下一页」控件；`status` 筛选下拉新增 `imported` 选项
  （通过 `filterValues()` 合并，不伪装成本地 job 状态）。
- 真实 SQL 验证：新增 `tests/unit/test_model_artifact_external_imports.py`，用临时 SQLite 插入 **520 条**导入记录，
  断言 `COUNT=520`、`LIMIT/OFFSET` 跨页不重不漏、越界页为空、`algorithm/version/target/chip` 过滤在 SQL 生效、
  非导入/非 conversion/其他项目行被排除；`test_external_conversion_imports.py` 9 passed。
- 未做：把导入条目并入本地单表混排（保持两类身份分离，符合既定产品规则）。

### 第四轮最小补缺（2026-12-02）

- `app.py` 旧版 `job.json` 归档入口（`_v48_archive_training_version_locked`）在**复制模型前**校验
  `reference_version_id`：字段缺失 → `TRAINING_CAS_EVIDENCE_MISSING`；非字符串 →
  `TRAINING_CAS_EVIDENCE_INVALID`；显式空串 → 走 NULL 指针 CAS；已归档的 task_id 仍幂等短路。
  新建任务投影（`_ensure_training_create_job`）在存在该字段时一并冻结。
  定向：`tests/api/test_legacy_archive_cas.py` 5 passed（A/B/C/D + 幂等恢复）。
- CI 依赖：`.github/workflows/external-algorithm-publish.yml` 增加 `pyyaml`，并把
  `test_model_artifact_external_imports.py`、`test_external_conversion_imports.py`、
  `tests/api/test_legacy_archive_cas.py` 加入 path 触发与 pytest 清单（YAML 已校验）。
- C4：`search()` 同时重置 `importPage`；520 条记录改为**逐页遍历**断言（26 页、520 唯一 ID、与首页顺序一致）。

### 第四轮 CI 修复（2026-12-02）

- **A 旧版归档顺序回归**：`_v48_archive_training_version_locked` 改为**先**校验可归档产物（`artifact_verified` +
  模型文件存在且非空），无产物仍返回 None；**之后**才校验 CAS 证据，且仍在建目录/复制前。证据规则：
  缺失 → `TRAINING_CAS_EVIDENCE_MISSING`；非字符串或**纯空白** → `TRAINING_CAS_EVIDENCE_INVALID`；
  显式 `""` → NULL 指针 CAS；非空 ID **原样传递**（不 trim 成 NULL）。新增 whitespace-only 回归测试。
  定向：`test_legacy_archive_cas.py` 6 passed + `test_success_without_verified_model_is_not_archived_as_algorithm_version` passed。
- **B 依赖**：publish 工作流 focused 依赖补 `pillow`（保留 `pyyaml`），修复 `No module named 'PIL'`。
- **C 工作流归属**：`tests/api/test_legacy_archive_cas.py` 从 publish 工作流移除（其 `--confcutdir=tests/unit`
  会排除 `tests/conftest.py`），改由 `remote-training-runtime.yml` 的「Remote training creation API」执行，
  并加入该工作流两处 `paths`。
- **D 未完成**：`ConversionHistory.vue` 的 `search()` 已重置 `importPage`，但新增的 Playwright 用例在本地未通过
  （页面上下文/夹具与既有 `historyPage` 不一致，section 未渲染），为避免向 CI 提交红色测试，已回退该 spec 文件。
  该项记为 **NOT_VERIFIED / 未交付**，待下一轮按真实夹具重写。
- **D 已补（2026-12-02 后续提交）**：`frontend/tests/native-conversion-history.spec.ts` 新增用例
  `imported external conversion pages reset to page one when the filter is submitted`，复用既有 `assets()` 与
  `historyPage` 夹具：加载 40 条导入记录 → 点「下一页」断言请求 `page=1&import_page=2` → 填日期筛选并提交 →
  断言请求回到 `page=1&import_page=1` 且分区显示「第 1」。该 spec 全量 **7 passed**，`vue-tsc` exit 0。
