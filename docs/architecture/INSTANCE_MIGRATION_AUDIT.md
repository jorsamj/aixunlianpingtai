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
  --data-dir <隔离数据根> --output <独立输出目录> --mapping mapping.json

python tools/instance_migration_audit.py compare \
  --source <源清单目录> --target <目标清单目录> --output <独立对账目录>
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

`manifest.json` 仅在全部必要流完成并计算自身摘要后最后发布；中断/异常写出 `completed=false`/`INCOMPLETE` 或无可识别完整清单。`compare` 不信任自报的 `completed=true`：重新校验格式、固定文件名/路径、记录数、字节、SHA、JSONL 行、重复稳定键、截断与范围；任何不一致均禁止完整通过。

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

测试覆盖 MIG-T01～MIG-T64 对应隔离场景，包括错误/损坏/不支持 schema/WAL、路径越界/映射冲突、候选草稿/回执、清单截断/篡改/重复、内容预算、输出保护、只读前后不变、无网络/调度和受控中断。
