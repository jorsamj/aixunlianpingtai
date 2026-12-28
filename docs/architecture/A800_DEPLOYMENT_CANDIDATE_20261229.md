# A800 部署候选与交接准备（2026-12-29）

> 状态：`CI_PENDING` · `A800_PREFLIGHT_REQUIRED` · `PRODUCTION_NOT_VERIFIED` · `HARDWARE_PENDING`
>
> 本文只做本地/CI 证据整理、候选卡和现场操作准备。**没有**连接 A800、执行现场预检、上传制品、部署、升级、重启、备份或回滚；这些操作均需另行取得用户明确授权。

## 1. 候选卡（区分三个身份）

| 身份 | 值 / 状态 |
|---|---|
| 唯一开发分支 | `feature/external-algorithm-publishing` |
| VERSION.txt | `42.24.615`（未改） |
| **当前代码候选 SHA（40 位）** | `87b2e8fe1eb927d0d23ef2000c86102230f7c217` |
| 当前候选包含 | `e39e0345e`（ZIP 单会话复用 + 上传/按钮矩阵回归）、`459ed3384`（图片上传回归断言）、`87b2e8fe1`（素材缓存回显/滚动/选中恢复 + 回归） |
| **经过 CI 验证的基线 SHA** | `ae12c2b348a045af6ebe4b60b9ad8be2935f5bf2`（仅 Remote Conversion / Portable Deployment 通过；Frontend/P1Z 当时未完成） |
| **发布候选 SHA** | **暂未冻结**。`87b2e8fe1` 的 CI/同 SHA 制品尚未齐备，不能用 `ae12` 的成功替代；文档提交单独于代码候选记录 |
| 本地隔离验证 | `LOCALLY_VERIFIED`：定向 ZIP/图片上传、素材缓存返回、真实隔离后端切页、A800 替换工具只读检查；详见第 6 节 |
| 现场与硬件 | `NOT_VERIFIED` / `HARDWARE_PENDING`；Sophon、寒武纪 SDK、板端和真实 A800 GPU 均未运行 |

### 1.1 CI 与制品（单次准确 SHA 查询）

- **`87b2e8fe1`**（查询一次，`GET /actions/runs?head_sha=87b2e8fe1...&per_page=100`）：命中 26 条 workflow runs，`conclusion=null`，无通过结论。
  - push 4 条：Frontend Runtime Stabilization `52348765753`（queued，https://github.com/jorsamj/aixunlianpingtai/actions/runs/52348765753 ）；Label Normalization Contract `52348765874`（in_progress）；ZIP Import Durable Runtime `52348766267`（in_progress，https://github.com/jorsamj/aixunlianpingtai/actions/runs/52348766267 ）；Local and ChangLian Login Auth `52348766071`（in_progress）。
  - PR #18 22 条均 queued/in_progress（含 Remote Conversion Runtime `52348778615`、Portable Deployment `52348778706`；未完成前不能按 push 通过计）。
  - **P1Z 结果：尚缺**（Frontend 任务仍在 queued，互赖的 `P1Z isolated real-entry acceptance` 尚未完成）。**制品：尚缺**；没有 `vue-catalog-preview-<sha>`、`p1z-workbench-<sha>` 或可绑定到 `87b2e8fe1` 的前端离线回执/制品身份。
- **`ae12c2b34`**（基线验收查询）：
  - Remote Conversion Runtime push `52333533738`：completed **success**，5 个 job 均 success（含 `Portable creation and result commit contracts`），无 artifact。
  - Portable Deployment push `52333533998`：completed **success**，3 个 job 均 success，无 artifact。
  - Frontend Runtime Stabilization push `52333533778`：当时 `in_progress`；失败风险步骤为 `Focused Vue preview Chrome interactions`（步骤 26）；P1Z job 尚未创建。已取得 5 个 artifact（均不是离线预览制品，且不能当作 `87b2` 制品）：`ai-annotation-ui-ae12...-shard-1/2/3`、`browser-fonts-ae12...`、`vue-app-perf-ae12...`；缺少 `vue-catalog-preview-ae12...`、`p1z-workbench-ae12...`。
  - 该 SHA 只可作为历史已观察证据，不能宣布 P1Z 通过或作为当前最终发布候选；旧失败 Run 链接保留在 `AI_DEVELOPMENT_HANDOFF.md`。
- **结论**：当前没有同时满足“准确 SHA CI 通过 + P1Z 通过 + 同 SHA 制品/离线回执匹配”的候选；暂不能提交「候选已准备好，可申请 A800 放行」。

### 1.2 前端离线回执与制品身份要求

- 部署前必须核对 `static/vue-catalog/offline-assets.json` 和 `static/vue-app/offline-assets.json` 的 `sha` 等于冻结候选 SHA、逐资源 sha256/bytes 校验通过，并与 CI artifact receipt 一致。
- 当前 `web` 构建目录为 gitignored 输出，`production_upgrade.py` 文档明确 Git 无法恢复它们；历史备份工具只绑定/校验身份，不会重建或恢复前端构建目录。须在现场选择：使用通过 CI 验证的同 SHA 离线制品，或按批准流程重建并重新记录回执身份；不得用无 SHA 身份的回执上线。
- 当前 `87b2e8fe1` 尚未取得上述同 SHA 制品/回执，列为阻断项。

## 2. A800 现场只读预检表

历史路径仅作参考：仓库 `/data/platform/aixunlianpingtai`、数据 `/data/platform-data`、Web `http://127.0.0.1:8010/api/health`（以现场为准）。以下每项均由获授权运维在现场只读核对；旧记录中没有的现场值一律标 **待确认**，不得推测或修改现场来“凑通过”。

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

- **当前结论：尚未满足申请 A800 放行条件。**
- 已具备：代码候选 SHA、本地隔离功能/视觉/切页证据、工具只读准备与预检表。
- 尚缺 / 阻断：`87b2e8fe1` 同 SHA 的 GitHub Actions 完成结果（尤其 Frontend/P1Z、Remote Conversion、Portable Deployment 等必须 Flow）、同 SHA 前端离线制品回执与制品身份匹配、P1Z 结果；以及全部现场只读预检值、任务空闲证明、独立备份/回退负责人和明确部署授权。
- 取得上述证据后，交付回执应写为「候选已准备好，可申请 A800 放行」；在此之前只能作为候选准备材料，不能作为部署授权或生产验收。
