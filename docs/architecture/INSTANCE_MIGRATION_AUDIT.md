# 完整实例只读迁移安全审计（instance_migration_audit）

> 适用范围：离线只读资产盘点、迁移预检、关系追溯、路径映射预览和迁移前后清单对账。
> 本工具不执行迁移、备份、恢复、清理、同步、发布、训练、转换，也不连接外部网络。
> “当前检查通过”不等于“生产服务器可以直接迁移上线”。

## 1. 能力与边界

- 单一能力 Owner：`platform_core/instance_migration_audit/`；单一 CLI：`tools/instance_migration_audit.py`。
- 只读适配层位于 `io.py`：显式数据根、路径越界/符号链接检查、SQLite `mode=ro` + `query_only=ON`、WAL/journal 预检、脱敏、内容检查预算。
- 不实例化会建表/建目录的业务 Repository；不 import `app.py`；不启动 Scheduler/Worker；不发送 HTTP/SDK 请求。
- 不修改正式 SQLite/JSON/素材/模型/转换产物；不写入现有迁移中心页面或公开 HTTP API。
- 新增工具输出文件只写入显式指定的独立 `--output` 目录，拒绝覆盖已有非空目录，不提供 `--force`。

## 2. 已核实的 Owner / Schema 范围

| 资产域 | 正式 Owner / 文件 | 本工具读取的关键身份 |
|---|---|---|
| 项目 | `DATA_DIR/projects.json`（条目字段 `id`）、`projects/<id>/meta.json` | 项目 `id`、项目目录、标签数量/元数据摘要 |
| 素材 | `MaterialRepository`（`materials.sqlite3`） | `id`、`storage_source_id`、`object_key`、`content_sha256`、`size_bytes`、`payload_json`、`material_retirements` |
| 正式 GT | `AnnotationRepository`（`annotations.sqlite3`） | `image_id`、`annotation_state`、`version`、`content_digest`、`annotation_candidate_commits` |
| AI 候选/草稿/回执 | `CandidateStore`（`task_runtime/artifacts/<task_id>/candidates/items.sqlite3` + `manifest.json`） | `candidates`（`status`、`accepted`、`review_state`、`draft_revision`、`draft_json`、`item_json`）、`review_transfer_receipts`、`commits`、`review_events`、`metadata.review_revision`；兼容旧 page/manifest 布局提示 |
| 算法/模型版本 | `AlgorithmSqlStore`（`algorithms.sqlite3`）、旧 `algorithms.json` | `algorithms.*`、`algorithm_versions.*`、`payload_json` 中血缘/权重/产物路径；不把 JSON 当权威 |
| 快照/修订 | `projects/<id>/snapshots/`、`dataset_revisions/` | `snapshot_id`、`dataset_revision_id`、`label_schema`、`images[].role/annotation_hash`；校验 snapshot 内容身份 |
| 任务与执行证据 | `TaskRepository`（`DATA_DIR/task_runtime/tasks.sqlite3`） | `tasks`、`task_tombstones`、`worker_instances`、`execution_resource_holds`、`training_material_usage`/`training_usage_tokens`/`training_usage_coverage`/`training_usage_meta`、`service_nodes`、`formal_bulk_execution` |
| 任务工件 | `ArtifactStore`（`task_runtime/artifacts/<task_id>/`） | payload/result/log、`snapshot.json`、`input-freeze.json`、`checkpoints/worker.json`、`selection.sqlite3`、`work/bundle`、`workspace-lifecycle.json` |
| 转换/模型产物 | `projects/<id>/deployment|deploy/jobs/<job_id>/`、`model_artifacts/artifacts.sqlite3` | `job.json`、`artifacts/manifest.json`、`model_artifacts`（artifact_id、conversion_job_id、sha256、source_path、storage_source_id/object_key） |
| 新畅联/权重/发布 | `external_algorithm_platform/config.json`、`external_weight_downloads/`、`external_algorithm_publish/publications.sqlite3` | 外部 `weight_id`/`cache_scope`/`content_key`/`local_sha256`、`external_version_publications`、`external_artifact_publications`、旧 `external_model_artifacts` |
| 存储/环境/节点 | `storage/storage_sources.sqlite3`、`deploy_resources.json`、`train_servers.json`、`ultralytics_env.json` 等 | 存储源配置（脱敏后）、路径分类、资源/节点身份；`token_hash`/密钥不输出 |
| 缓存/工作区 | `cache/training-bundles/<project>/<snapshot>`、`cache/materials`、任务 `work/bundle` | 仅分类观察；不调用 `maintain`/`cleanup`，默认保留未知归属 |

## 3. CLI 用法

所有扫描命令必须显式传 `--data-dir`，绝不自动读取环境变量/机器现有业务目录。

```text
python tools/instance_migration_audit.py --help

python tools/instance_migration_audit.py inventory \
  --data-dir <隔离数据根> --output <独立输出目录> \
  [--project ID] [--algorithm ID] [--version ID] [--task ID] [--material ID] \
  [--page-size 500] [--max-items N] [--deep-check] [--content-check \
   --content-max-files N --content-max-bytes N] [--frozen-copy]

python tools/instance_migration_audit.py preflight \
  --data-dir <隔离数据根> --output <独立输出目录> [--mapping mapping.json]

python tools/instance_migration_audit.py trace \
  --data-dir <隔离数据根> --output <独立输出目录> \
  (--model-version project:algorithm:version | --material project:image_id | --task task_id)

python tools/instance_migration_audit.py path-check \
  --data-dir <隔离数据根> --output <独立输出目录> --mapping mapping.json \
  [--max-items N]

python tools/instance_migration_audit.py compare \
  --source <源清单目录> --target <目标清单目录> --output <独立对账目录> \
  [--mapping mapping.json]
```

注意：
- `--content-check` 默认关闭；必须同时提供正整数 `--content-max-files` 和 `--content-max-bytes`，超出预算停止并标记 `NOT_VERIFIED/INCOMPLETE`。
- `--deep-check` 默认关闭；仅执行显式 SQLite `quick_check` 并标明证据边界。
- `--frozen-copy` 只是“隔离静止副本”来源声明，不是独立一致性证明；WAL/活动附属文件仍按安全前置规则拒绝。
- 不存在 `apply/delete/sync/restore/migrate` 子命令。

## 4. 输出格式

每次命令写出：
- `manifest.json`：`format_version`、`tool_version`、`manifest_id`、`completed`、`status`、`scope`、`coverage`、`consistency`、`started_at`/`finished_at`、`files`（固定相对文件名、记录数、字节数、SHA256、完成标记）、`counts`、`findings_summary`、`runtime_restore_verified=NOT_VERIFIED`、`hardware_verification=HARDWARE_PENDING`。
- `assets.jsonl`、`relationships.jsonl`、`findings.jsonl`（按稳定键排序；截断/重复/未覆盖均保留在清单与问题中）。
- `summary.md`：中文摘要报告（检查范围/证据等级、项目概况、正式资产、外部依赖、GT、训练历史、外部权重、转换产物、活动任务、缓存、风险、对账、未验证边界）。
- `compare` 额外输出 `diff.jsonl`。

`manifest.json` 仅在全部必要流完成并计算自身摘要后最后发布；`manifest_id` 必须为 64 位小写 SHA256 并匹配最终脱敏正文，空值/缺失/格式错误/不一致一律拒绝。中断/异常写出 `completed=false`/`INCOMPLETE` 或无可识别完整清单。`compare` 不信任自报的 `completed=true`：重新校验格式、固定文件名/路径、记录数、字节、SHA、JSONL 行、重复稳定键、截断与范围；任何不一致均禁止完整通过。

`compare` 独立流式核验源/目标实际 `findings.jsonl`、自报 `findings_summary`/`audit_result`、`coverage`、输入审计健康以及活动/发布风险；输出独立 `diff_count`/`difference_count`、`source_audit`/`target_audit`、`migration_assessment`、`audit_result` 和 `content_comparison`。差异数量为 0 不代表迁移验收通过；输入存在 BLOCKER/ERROR/FAIL 或活动执行风险为 `BLOCKED`，关键 UNKNOWN/覆盖不完整/截断/证据维度变化为 `INCOMPLETE`。未经可靠映射证明且与目标路径一致的变化保持 `PATH_CHANGE_UNVERIFIED`，不会输出 `LEGAL_PATH_CHANGE`。

实际内容证据与历史记录摘要严格分离：资产 `state.recorded_sha256` 保留数据库/历史清单摘要（原 `identity` 字段不被覆盖），`state.observed_sha256` 与 `state.observed_size_bytes` 保留本次单次有界读取的稳定实际摘要/大小，`state.content_check_executed`、`state.content_check_status`、`state.observed_digest_matches_recorded`、`state.historical_identity_status`（`MATCHED`/`CONFLICT`/`NOT_PROVEN`/`NOT_CHECKED`）与 `state.physical_bytes_status` 分别表达本次执行结果、历史身份与物理字节验证状态；同一规范化字段也镜像到支持实际内容检查的资产顶层。文件读取前后核对身份/大小/mtime，预算耗尽、读取失败、路径安全拒绝或读取期间变化均产生 finding 并使结果 `INCOMPLETE`，不形成可信通过证据。对账规则：两端均有可信实际摘要时直接比较，摘要不同输出 `CONTENT_DIGEST_CONFLICT` 阻断；仅单侧有实际摘要输出 `CONTENT_EVIDENCE_INCOMPLETE`；旧清单缺少实际摘要字段输出 `CONTENT_EVIDENCE_LEGACY_UNVERIFIED`，不得冒充已做实际内容校验；双方均未开启内容检查时仅报告声明范围内元数据对账（`content_comparison.status=NOT_EXECUTED_METADATA_ONLY`），不宣称字节已验证。历史摘要为空但两端实际摘要相同仅证明本次两端实际字节一致，历史身份仍保持 `NOT_PROVEN`。模型文件、外部权重、转换产物与模型产物记录采用同一合同。

目录枚举统一使用 `list_dir_bounded`（`os.scandir` + `limit+1` 有界选择）：准确区分 N-1/N/N+1，截断/目录不可读/链接被拒绝均进入 findings 与 coverage，不通过静默提高上限掩盖。SQLite 大表使用键集分页/点查，收集器不保留随素材/任务/候选/路径总数无限增长的完整缓存；`manifest` 重复键检测使用外部分块排序或排序邻接检测，保持有界内存。

`trace` 对不存在的模型/素材/任务/项目/算法返回阻断；模型追溯限定目标版本、祖先血缘版本和关联任务并区分直接/继承；素材与任务追溯只返回真实关联任务/算法/模型，并报告冻结快照缺失、血缘环/断链/跨项目、GT 历史差异和退休引用等证据边界。

ZIP 导入审计只读取 `import_uploads/*/upload.json` 与 `import_jobs`（含 `.history`，跳过 `.diagnostics` 内容）元数据，不读取分片内容、不改变 ZIP 业务生命周期；孤立 uploading/paused 会话、损坏/不可解析元数据、身份/项目冲突、缺失会话、取消中意图均产生 finding，正常 completed 历史不误报。

训练使用关联对 `training_material_usage` 的每条作用域内记录按项目隔离核实 `project_id`/`algorithm_id`/`task_id`/`snapshot_id`/`image_id`/`role`/`annotation_hash`：任务须存在或为合法 tombstone，任务载荷、`input_freeze_ref` 冻结文档与 usage 的快照身份不得冲突，模型版本声明的快照身份不得与 usage 冲突；快照文件须存在且通过内容身份校验，冻结快照中的素材、角色与历史标注摘要须匹配 usage，素材须存在于当前项目的正式素材或 `material_retirements` 合法退休历史；当前标注合法变化不判为历史损坏，退休素材保留到 `retired_material` 的可追溯关系。缺失快照/素材、身份冲突与跨项目归属错误阻断（BLOCKED），无法核实的历史证据缺口为 UNKNOWN/INCOMPLETE；preflight 与模型/素材/任务 trace 复用同一校验合同。

训练使用记录反向核验：当作用域内 `(project_id, algorithm_id)` 具有完整覆盖声明（`training_usage_coverage.complete=1`）且任务具备可信冻结证据（任务载荷快照身份、`input_freeze_ref` 冻结文档与内容身份通过 `snapshot_content_matches_identity` 的快照一致）时，从正式 `TRAINING` 任务按 `record_selected_in` 合同逐一核对 `train`/`validation`/`test` 成员的项目、算法、任务、快照、素材与角色；整任务零行、部分缺行、缺角色、等量错行均输出 `TRAINING_USAGE_EXPECTED_ROW_MISSING` 阻断（exit=1），携带项目/算法/任务/快照/缺失数量/角色统计/有界样例与来源，不生成虚假 usage 或关系，其他任务同名素材不能抵消缺口。旧版无覆盖保证、缺失可靠冻结证据（`TRAINING_USAGE_EXPECTED_ROW_UNVERIFIABLE` UNKNOWN）、任务尚未到达 usage 写入阶段（QUEUED/写入前失败）、合法 tombstone 与无冻结声明旧任务按真实 Owner 区分合法不适用或 UNKNOWN/INCOMPLETE（exit=3）；快照身份冲突与载荷/冻结快照冲突沿用已有阻断。模型/任务/素材 trace 复用同一合同与冻结成员发现：素材/任务 trace 不再因 usage 行缺失而误报 `TRACE_NO_USAGE_HISTORY`，素材 trace 在受限任务扫描预算内从冻结证据发现关联任务/算法（`TRACE_MATERIAL_EVIDENCE_UNVERIFIABLE`、`TRACE_MATERIAL_EVIDENCE_SCAN_INCOMPLETE`），模型 trace 在有界缓存与预算内补充冻结成员（`TRACE_MODEL_FROZEN_SCAN_INCOMPLETE`），任务扫描预算耗尽输出 `TRAINING_USAGE_EXPECTED_SCAN_LIMIT`，均保持 INCOMPLETE 且不无界读取快照。`compare` 继续独立校验并传递输入 `findings.jsonl`/`audit_result` 健康：两个相同缺行清单允许 `diff_count=0`，但 `migration_assessment=BLOCKED`；健康对健康在声明范围通过。

训练使用记录表/覆盖声明 Schema 兼容：审计包内统一通过只读元数据能力判断区分 `TABLE_MISSING`、`TABLE_UNREADABLE`、`TABLE_PRESENT_SCHEMA_UNSUPPORTED`、`TABLE_PRESENT_SCHEMA_SUPPORTED`，并在执行任何 SQL 前核对该消费者实际需要的列（完整投影列含 `project_id`/`algorithm_id`/`task_id`/`snapshot_id`/`image_id`/`role`/`tokens_json`/`annotation_hash`/`evidence`/`generation`；trace 最小查询按实际所用列单独判断；覆盖声明需 `project_id`/`algorithm_id`/`complete`）。完整覆盖且存在可信冻结训练历史但 `training_material_usage` 整表缺失时输出 `TRAINING_USAGE_TABLE_MISSING`（ERROR，exit=1），标记 `unsupported_sections` 含 `training_usage`；存在训练历史但覆盖声明缺失/不兼容或无法可靠确认时保持 `TRAINING_USAGE_TABLE_MISSING` UNKNOWN 或 `TRAINING_USAGE_COVERAGE_MISSING`/`TRAINING_USAGE_COVERAGE_SCHEMA_UNSUPPORTED`/`TRAINING_USAGE_COVERAGE_UNREADABLE`（UNKNOWN，exit=3），不推断完整也不认定确定丢失；无适用训练历史、未到 usage 写入阶段、合法 tombstone 与无冻结声明旧版按兼容结果处理不误阻断。表存在但必要列缺失时输出 `TRAINING_USAGE_SCHEMA_UNSUPPORTED`（ERROR，含 `missing_columns` 与脱敏列样例）或 trace 的 `TRACE_USAGE_SCHEMA_UNSUPPORTED`（UNKNOWN），禁止继续执行缺失列 SQL、不产生裸 `OperationalError`/`TOOL_ERROR`，其他资产继续只读采集，仍输出完整 `findings.jsonl`/`summary.md`/`manifest.json`，`coverage.complete=false`、`unsupported_sections` 与 `audit_result` 一致，不自动建表/补列/恢复投影，不修改源数据库与 sidecar。缺表时任务/模型/素材 trace 复用同一结构事实（项目适用范围）阻断且不输出 `TRACE_NO_USAGE_HISTORY`；相同缺表清单 `compare` 允许 `diff_count=0` 但 `migration_assessment=BLOCKED`。

`path-check` 按实际来源扫描结果生成 `source_reports`、findings、coverage 与退出码；存储/模型/算法 DB 损坏、WAL/附属文件、schema 不支持、配置或行损坏、来源截断都不会被映射配置正确或空路径掩盖。

证据按独立维度记录，不使用“高等级覆盖低等级”：
`record_exists`、`reference_resolved`、`metadata_consistent`、`recorded_digest_consistent`、`bytes_verified`、`historical_evidence_complete`、`business_relation_consistent`、`runtime_restore_verified`。每个维度为 `PASS/FAIL/UNKNOWN/NOT_VERIFIED/NOT_APPLICABLE`；本轮真实恢复永远不输出 PASS。

## 5. 退出码

| 退出码 | 状态 | 含义 |
|---|---|---|
| 0 | PASS | 当前声明范围完成且无阻断/必要未知项（不等于生产可上线） |
| 1 | BLOCKED | 存在明确一致性错误、缺失、冲突、活动执行或外部副作用未知 |
| 2 | TOOL_ERROR | 参数/输入/输出路径错误或工具执行失败 |
| 3 | INCOMPLETE | 检查截断、权限/读取失败、格式不兼容、范围不同、预算不足或受控中断 |

## 6. 大型实例与只读性

- 资产/关系使用键集分页和外部排序（仅写入输出目录 `.work-*`），JSONL 流式写出，不一次性加载全部资产/关系；`page_size` 仅控制批次，不改变范围。
- 默认不重算素材/模型 SHA；显式 `--content-check` 受文件数与累计字节预算约束。
- SQLite 打开前拒绝符号链接/重解析点、越界路径、WAL/SHM/journal 附属文件与不可靠 WAL 状态；禁止自动创建/升级/修复/checkpoint/改 journal_mode。
- 检查前后核对数据库文件 stat/sidecar 与方案声明，输出 `SOURCE_CHANGED_DURING_READ`/`WAL_OR_SIDECAR_UNVERIFIED` 等风险。

## 7. 已知边界

- 本工具不执行真实服务器迁移、真实数据库备份/恢复、硬件验证、真实训练/转换/发布、生产数据扫描或正式缓存清理。
- 不执行 PostgreSQL 切换；不改变现有 SQLite 正式 Owner 和 Task 安全核心。
- 测试仅使用小型隔离 fixture；未验证真实大目录性能/现场 NAS/OSS/新畅联/真实旧版本数据。
- 真实迁移仍需独立授权、停机一致性窗口、备份/恢复演练、业务对账及目标环境验证。

## 8. 定向测试

```text
python -m pytest -q \
  tests/unit/test_instance_migration_audit_io.py \
  tests/unit/test_instance_migration_audit_inventory.py \
  tests/unit/test_instance_migration_audit_compare.py \
  tests/unit/test_instance_migration_audit_cli.py
```

测试覆盖 MIG-T01～MIG-T64 对应既有隔离场景、上一阶段 MIG-T65～MIG-T92 对应补充反例、P0-05/P0-06 的 MIG-T93～MIG-T110（实际摘要为空/同大小不同内容/相同历史实际冲突/单侧实际摘要/双方未执行/预算与读取失败/模型文件/外部权重与转换产物与模型产物/旧清单兼容 T93～T101；usage 缺失快照/缺失素材/任务冻结冲突/合法退休素材/快照身份不匹配/当前标注变化/完整链路/跨项目同名素材/preflight 与三类 trace 一致 T102～T110），P0-07 反向核验的 MIG-T111～MIG-T118（完整覆盖唯一 usage 消失与三 trace 一致阻断 T111；跨页多成员少一条及 validation/test 角色 T112；等量错行/角色/项目/任务错配不抵消 T113；`evidence=0` 预留、无关未使用素材、合法退休、当前标注变化 T114；覆盖不完整/缺失可靠冻结证据 UNKNOWN 及写入前失败/墓碑/未开始任务合法不适用 T115；compare 相同缺行零差异仍阻断/健康对缺行阻断/健康对健康通过 T116；`page_size=1` 一致及受限扫描 INCOMPLETE T117；CLI 机器码/中文报告/摘要/退出码一致、无虚假关系、源文件与 sidecar 不变 T118），以及本轮表结构边界补丁的 MIG-T119～MIG-T125：完整覆盖与可信训练历史下 `training_material_usage` 整表缺失时 inventory/preflight 阻断 T119；缺表时模型/任务/素材 trace 显式阻断且不宣称无使用历史 T120；两份相同缺表清单 compare 零差异仍 BLOCKED T121；表缺少 `role`/`task_id` 等必要列时输出结构化 `TRAINING_USAGE_SCHEMA_UNSUPPORTED`、无 OperationalError/TOOL_ERROR 且报告完整 T122；`training_usage_coverage` 缺表或缺列时保持 INCOMPLETE、不推断完整也不误报确定丢失 T123；合法旧版无训练历史与未到写入阶段任务不误阻断 T124；健康实例、整行丢失、部分成员丢失、完整报告与源文件/sidecar 零写入回归 T125。本轮定向专项回归 inventory+compare+cli **83 passed**（其中 MIG-T119～MIG-T125 **9 passed**），并在隔离 fixture 用 `tools/instance_migration_audit.py` 实测：缺表 preflight/inventory/模型/任务/素材 trace 均 exit=1 BLOCKED `TRAINING_USAGE_TABLE_MISSING`（报告文件齐全、`coverage.complete=false`、`unsupported_sections=['training_usage']`），相同缺表 compare exit=1 diff=0 BLOCKED；缺 `role`/`task_id` 各入口 exit=1 BLOCKED `TRAINING_USAGE_SCHEMA_UNSUPPORTED` 无裸异常；coverage 缺表 inventory/task trace exit=3 INCOMPLETE `TRAINING_USAGE_COVERAGE_MISSING`。未重跑未受影响的前端/浏览器/全仓/io 专项（未改 `io.py`），未执行真实迁移/生产/硬件验证。真实迁移/生产/硬件仍为 `NOT_VERIFIED` / `HARDWARE_PENDING`。
