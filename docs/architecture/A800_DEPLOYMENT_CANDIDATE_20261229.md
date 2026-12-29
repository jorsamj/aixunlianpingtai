# A800 部署候选与交接准备（2026-12-29）

> 候选 A 已核验 CI、P1Z 及离线制品。现场状态 `A800_PREFLIGHT_REQUIRED` · `PRODUCTION_NOT_VERIFIED` · `HARDWARE_PENDING`。
>
> 本文只做本地/CI 证据整理、候选卡和现场操作准备。**没有**连接 A800、执行现场预检、上传制品、部署、升级、重启、备份或回滚；这些操作均需另行取得用户明确授权。

## 1. 候选卡（区分三个身份）

| 身份 | 值 / 状态 |
|---|---|
| 唯一开发分支 | `feature/external-algorithm-publishing` |
| VERSION.txt | `42.24.615`（未改） |
| **候选 A SHA（40 位）** | `87b2e8fe1eb927d0d23ef2000c86102230f7c217` |
| 当前候选包含 | `e39e0345e`（ZIP 单会话复用 + 上传/按钮矩阵回归）、`459ed3384`（图片上传回归断言）、`87b2e8fe1`（素材缓存回显/滚动/选中恢复 + 回归） |
| **经过 CI 验证的基线 SHA** | `ae12c2b348a045af6ebe4b60b9ad8be2935f5bf2`（仅 Remote Conversion / Portable Deployment 通过；Frontend/P1Z 当时未完成） |
| **候选 B** | 本轮有效快进推送的准确 SHA。须取得独立的 CI、P1Z 与前端制品及内部回执。 |
| 本地隔离验证 | `LOCALLY_VERIFIED`：定向 ZIP/图片上传、素材缓存返回、真实隔离后端切页、A800 替换工具只读检查；详见第 6 节 |
| 现场与硬件 | `NOT_VERIFIED` / `HARDWARE_PENDING`；Sophon、寒武纪 SDK、板端和真实 A800 GPU 均未运行 |

### 1.1 候选 A 的 CI 与原始制品

- 项目指挥官提供同 SHA 共 26 条成功记录，其中 push 4 条，PR #18 事件 22 条。Frontend Runtime Stabilization push [52348765753](https://github.com/jorsamj/aixunlianpingtai/actions/runs/52348765753)，P1Z Job 161923457353，ZIP Import Durable Runtime push [52348766267](https://github.com/jorsamj/aixunlianpingtai/actions/runs/52348766267)，Label Normalization push [52348765874](https://github.com/jorsamj/aixunlianpingtai/actions/runs/52348765874)，登录认证 push [52348766071](https://github.com/jorsamj/aixunlianpingtai/actions/runs/52348766071)，Remote Conversion PR [52348778615](https://github.com/jorsamj/aixunlianpingtai/actions/runs/52348778615)，Portable Deployment PR [52348778706](https://github.com/jorsamj/aixunlianpingtai/actions/runs/52348778706)。PR 的实际 checkout 以各对应 Job 证据为准。
- 本轮从 GitHub 取得 Run 52348765753 的两个未过期原始 ZIP。前端 18075070191 归档 SHA256 为 `e2b4e8b724fc2339c5817f31da5a1b610bff6d2d28cc0c946e231a72b1e5c02e`，P1Z 18072444609 为 `5eab05503c0b27d481bf14c7b5a1384bc70d3ba7cca48a3720e83607308c8508`，均实测匹配 GitHub 声明。
- 前端仅复制回执及其声明资产到隔离目录，`resolve_frontend_build_identity(..., expected_code_sha=...)` 返回 `ok`、`matches_code_sha=true`、`github-actions`，两个回执共核验 173 个文件、7,267,546 字节，身份 `3591c110b74e64b760cc4ae82d9bd9e1ed642a002f80fe5b848a1071fb742b9c`。P1Z 原始 `receipt.json` 的 SHA 相同，证据记录七步、六视口，错误与写操作清单为空。脱敏结果在 `artifacts/test-runs/requirements-12-27/candidate-a/verification.json`。
- 候选 A 可用于申请独立只读现场预检，范围截至候选 A 的准确 SHA。实际放行取决于现场工作树和版本、任务及资源空闲、离线资源、备份及回退条件。候选 B 需独立核验。

### 1.2 前端离线回执与制品身份要求

- 部署前必须核对 `static/vue-catalog/offline-assets.json` 和 `static/vue-app/offline-assets.json` 的 `sha` 等于冻结候选 SHA、逐资源 sha256/bytes 校验通过，并与 CI artifact receipt 一致。
- 当前 `web` 构建目录为 gitignored 输出，`production_upgrade.py` 文档明确 Git 无法恢复它们；历史备份工具只绑定/校验身份，不会重建或恢复前端构建目录。须在现场选择：使用通过 CI 验证的同 SHA 离线制品，或按批准流程重建并重新记录回执身份；不得用无 SHA 身份的回执上线。
- 候选 A 的原始归档与离线回执已经核验。现场安装后的健康接口与实际前端资产须独立复核。

### 1.3 接续基线与当前审查 SHA

- 已补核基线 `a347a83a841b5b1f0c5e49d898a693b30f744707`。GitHub Frontend Run `52507918588` 的前端归档 `18141870053` 与 P1Z 归档 `18141386167` 均匹配 GitHub 声明哈希。两个离线清单检查 173 项、7,283,405 字节，build identity `7d2d8fbb553d86df8a1ac7e492552f0dcc07a82c84a1b8e2361f864367c33d42`。P1Z Job `162461477343` 内部回执同 SHA，七步、六视口，写入与错误记录为空。原始归档核验摘要在 `artifacts/test-runs/deepseek-ui-night/1b402b53c/baseline-verification.json`。
- 包含后续样式实现的审查 SHA `1b402b53c53f0ddc0313ae8d34393d6eeded3ee4`，快照中 Frontend Run `52561955640` 与远程训练 PR Run `52561966542` 进行中，Portable Deployment PR Run `52561966606` 成功。当前审查 SHA 自身的 P1Z 和两套离线回执待核验。A800 现场工作树、服务、任务与资源空闲、数据库、备份及恢复责任人继续待独立现场预检。

## 2. A800 现场只读预检表

历史路径仅作参考：仓库 `/data/platform/aixunlianpingtai`、数据 `/data/platform-data`、Web `http://127.0.0.1:8010/api/health`（以现场为准）。以下每项均由获授权运维在现场只读核对；旧记录中没有的现场值一律标 **待确认**，不得推测或修改现场来“凑通过”。

在单独获批后，先在已确认的应用仓库运行 `git status --short --branch` 和 `git rev-parse HEAD`，核对实际运行的解释器、应用策略及候选身份。读取已确认本机健康地址的 `/api/health`，使用 `systemctl is-active changlian-web.service changlian-worker.service` 核对已确认单元，再执行第 2.1 节只读检查。Python 基础依赖以候选同 SHA 的 `requirements.txt` 为准，使用实际服务解释器执行 `python -m pip check`。磁盘以现场检查及独立备份、升级和回退所需剩余空间裁决，避免用隔离磁盘数据推断现场容量。

| 检查项 | 现场只读检查 | 通过标准 / 记录值 | 当前状态 |
|---|---|---|---|
| 应用基线 | `git -C <repo> rev-parse HEAD`、`branch --show-current`、`status --porcelain`；读取 `VERSION.txt` | HEAD 与授权候选 SHA 精确一致；分支为唯一开发分支；worktree 干净；VERSION `42.24.615` | **待现场确认** |
| 制品身份/前端回执 | 读取 `static/vue-catalog/offline-assets.json`、`static/vue-app/offline-assets.json`；核对 `/api/health` 的 version/build/运行 SHA | 回执 SHA=候选 SHA；资源逐项 hash/size 通过；运行 build identity 与候选一致 | **尚缺候选制品；待现场确认** |
| 任务是否空闲 | 只读 SQLite 查询 `task_runtime/tasks.sqlite3`：非终态任务数、`execution_resource_holds`、`gpu_reservations`、`service_nodes` 心跳；同时查历史 `tasks.sqlite3` | `nonterminal_tasks=0`、无未释放 holds/活动 GPU 预留；任何 QUEUED/RUNNING/CANCEL_REQUESTED/UNKNOWN 均阻断；不得自动清任务或取消任务 | **待现场确认** |
| 磁盘空间 | `df -h /`、`df -h /data/platform-data`、独立备份目录空间 | 满足记录的历史迁移备份量及工具 `required_bytes`；备份目录为空/new 且在数据目录之外 | **待现场确认**（本地隔离只读检查 free_bytes=76,564,635,648，仅本机，不是生产值） |
| 当前任务库 | 只读 `sqlite3` `PRAGMA quick_check` + 关键表/数据版本；读取 `task_runtime/tasks.sqlite3` | `quick_check=ok`、schema 与目标代码兼容；不可写/不可读记 BLOCK | **待现场确认**（本地隔离 4 个控制库 + 5 个项目库检查通过，非生产） |
| 历史库 | 只读检查旧 `tasks.sqlite3`、项目内顶层 `*.sqlite3`、迁移 checkpoint（如存在） | 可读且快照范围明确；历史 checkpoint 无 failed 阻断；范围/含义待现场核实 | **待现场确认** |
| 服务状态 | `systemctl is-active changlian-web.service changlian-worker.service`；`systemctl show` 只读 unit/drop-in/env 摘要 | 服务运行且健康；Web/Worker 使用同一数据目录和目标 build；停止前须确认任务窗口 | **待现场确认** |
| 配置与密钥边界 | 记录 unit/drop-in/env 文件 hash 和键数；核对 `MC_TRAIN_DATA_DIR`、`MC_DATA_DIR`、`MC_BUILD_REVISION` / build identity；如涉及历史迁移则核对 DSN 是否配置 | 不输出密钥/完整环境值；配置与批准基线一致；历史迁移 DSN缺失时不得走 `--run-history-migration` | **待现场确认** |
| 回退材料 | 记录部署前完整 SHA、服务配置备份、独立数据库快照备份目录、旧前端制品/回执、DB schema 兼容评估、回退负责人；备份保留字符串 `backup.json` | 备份已创建并验证可读，旧应用 SHA/配置/制品可恢复，回退命令和负责人明确 | **待现场确认 / 需单独授权备份** |
| 授权边界 | 现场预检、备份、升级、重启、回滚、上传正式制品均单独确认 | 获得明确目标主机、窗口、候选 SHA、影响和回滚授权后才执行 `--apply` | **NOT AUTHORIZED（尚未授权）** |

### 2.1 已核实的工具命令（只用于准备，不执行生产操作）

- 只读替换就绪盘点（现场执行，输出可放临时/受控路径）：
  ```bash
  python tools/a800_replacement_check.py \
    --repo <生产仓库路径> --data-dir <生产数据目录> --require-runtime \
    --output <受控现场证据文件.json>
  ```
  该工具只读检查 VERSION、控制/项目 SQLite、磁盘、迁移 DSN，`--require-runtime` 还检查 GPU/CUDA/torch/Ultralytics/ONNX/ORT/PG/systemd/node；不连接生产业务 API、不停服。
- 升级/备份/回滚都由 `tools/production_upgrade.py` 负责；关键边界（已核对 `--help` 与现有部署文档）：
  - `--backup-dir` 必须为空/new 且位于数据目录之外；`--backup-only` 只生成并验证**控制面 SQLite** 的每库在线快照，不应描述为跨库一致或灾备备份；素材/媒体原文件、模型权重、训练 artifacts/checkpoints 不在快照内，须现场另有独立备份。
  - 数据库备份范围：`task_runtime/tasks.sqlite3`、`storage/storage_sources.sqlite3`、`model_artifacts/artifacts.sqlite3`、`external_algorithm_publish/publications.sqlite3`、`projects/<project_id>/*.sqlite3`（仅顶层文件）。
  - `--apply` 升级前置：正确分支且非 detached、worktree 干净、目标为当前 HEAD 后代且位于远端分支、备份已验证（或显式 `--acknowledge-no-data-backup`，不等于完成备份）、停服前/停服后活动探测通过（或显式 `--force-idle`，不得当作一致性证明）。
  - 历史迁移 `--run-history-migration` 需要有效 `MC_MIGRATION_POSTGRES_DSN`；本仓库规则禁止擅自切换 PostgreSQL 为正式 Owner/读取对象，需单独授权和预检；不配置 DSN 时不要启用该步骤。
  - `--build-frontend` 可用 `npm ci + npm run build` 重建前端，但构建产物是 gitignored，不影响 Git 回退；是否采用需按现场部署约定和独立授权确认。
  - 历史路径/服务名（`changlian-web.service`、`changlian-worker.service`、`/data/platform-data`）须现场核实，不能把历史文档值当作当前现场事实。
- 本地隔离只读工具结果（不是生产预检）：`artifacts/test-runs/a800-candidate/local-isolated-replacement-check.json`。在隔离临时目录上 `version=42.24.615`、`version_matches=true`、控制库/项目库 quick_check 全部 ok、`writes_performed=false`、`ready_for_replacement_preflight=true`；`environment_ready=false`（Windows 无 nvidia-smi/systemd，GPU unavailable），`production_status=PRODUCTION_NOT_VERIFIED`，`hardware_status=HARDWARE_PENDING`；因未配置 `MC_MIGRATION_POSTGRES_DSN`，替换序列中 history-migration/code-switch 步骤保持 not ready。该结果只证明工具解析与隔离数据布局，不代表 A800 现场通过。

## 3. 部署后只读冒烟清单

仅在获得部署授权且目标为批准 SHA 后执行；写操作（上传、训练、转换、发布、删除）默认不属于只读冒烟，需另行授权。

1. **登录与会话**：真实登录页登录/退出；`/api/auth/session` 认证与账号正确；`/api/health` 返回 version=`42.24.615`、build/运行身份与候选一致；无未授权跨项目可见。
2. **算法库与品目**：算法库保持卡片式入口；搜索/来源/训练状态筛选；打开「算法品目」多级选择器、选择/清空/Esc/焦点归还；详情/版本弹窗只读打开，无未授权写操作。
3. **素材库**：列表/筛选/分页/滚动/详情只读；缩略图与原图可用；空态/禁用按钮文案真实；不执行删除、清空项目、上传写入（需另行授权）。
4. **训练任务只读**：任务列表筛选/分页、任务详情、已有报告只读；确认状态口径与 Worker/任务数据库一致；不创建、暂停、恢复、停止或删除真实任务。
5. **转换记录/节点状态**：转换记录筛选/分页、训练累计统计、外部权重只看已有记录；节点/Worker 心跳与 GPU 遥测只读；Sophon、寒武纪 SDK、BM1688/RKNN 板端仅按既有证据报告（当前 `HARDWARE_PENDING` / `NOT_VERIFIED`），不以转换记录或 CI 推断硬件通过。
6. **上传/任务中心/确认**：写入型现场冒烟（图片/ZIP 上传、确认、正式 GT 入库、任务中心）必须另行授权；未授权时只核对既有记录与页面只读状态，不调用上传或确认接口。

## 4. 失败处理与回退边界

- **立即停止放行信号**：
  - 目标 SHA、VERSION、`/api/health` build identity 或前端离线回执任一不一致；CI 存在失败/未完成且未重新取得同 SHA 结果；P1Z 或必需制品缺失。
  - 预检发现任何非终态任务、未释放 execution resource hold、活动 GPU 预留或无法读取的任务库；`quick_check` 失败；停服后活动探测仍为正；schema 与目标代码不兼容/未知。
  - 服务无法启动或重启循环、Web/Worker build mismatch、健康检查失败、systemd 配置在升级前后出现未解释差异、备份 manifest/哈希校验失败、历史迁移失败。
  - 现场出现真实外部 SDK/板端验证要求但无独立证据；不得把 `HARDWARE_PENDING` 当作通过。
- **证据保留**：保留失败的准确 SHA、Run/Job 链接、命令输出、时间、pre/post service 状态、`backup.json`、DB hash/quick_check、停服后活动探测、stderr 与 systemd 配置风险字段；只写受控临时/证据目录，不输出密钥、完整环境变量、真实素材、模型权重或敏感路径；不为重试而清空失败证据或覆盖备份。
- **应用回退与数据恢复分开执行**：
  - 应用回退：`production_upgrade.py --rollback-application-to <previous-40hex>`（协调回退时 `/--rollback --backup-dir <dir> --apply --acknowledge-data-restore`），目标须为备份的 previous_sha 或其后代祖先，非破坏性 detached checkout，不 reset/clean/stash；失败保持服务停止、不自动二次回滚，之后须显式恢复分支。
  - 数据库/数据恢复：`--rollback --backup-dir <dir> --apply --acknowledge-data-restore` 只恢复控制面 SQLite；`application_rollback=not_requested` 不是代码回退；不删除备份后新建数据库；Git 不恢复数据库或 gitignored 前端构建目录。
  - 素材/媒体、模型权重、训练产物、配置、systemd unit/environment 文件须由现场独立备份/恢复方案覆盖；应用回退和数据恢复分别需要单独批准与负责人确认，不在本文授权范围内。
- **现场退出条件**：任一阻断项未关闭时保持 `NO-GO`；只有在 A800 现场预检、任务空闲窗口、备份验证、候选 SHA/CI/同 SHA 制品/离线回执全部满足，并取得明确生产授权后，才可申请执行升级/重启。

## 5. 验收结论

- 候选 A 的代码、CI 和制品证据已齐，可申请独立只读现场预检。本轮新增功能对应候选 B，需核验该 SHA 的 CI、P1Z 和原始制品。
- 首次获批的现场步骤为核对主机、仓库工作树、版本和服务身份，再执行第 2.1 节只读检查。任务或资源非空闲、数据库不可读、资产或服务身份不符时停止。独立备份及回退负责人、维护窗口和部署授权仍待确认。
