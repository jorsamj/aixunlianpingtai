# FINAL-PRODUCT 验收矩阵（20 项现场需求 × 实际证据）

> 分支 `feature/external-algorithm-publishing`，PR #18（Open Draft），VERSION `42.24.592`。
> 本表只记录真实实现、真实定向测试与真实 CI 状态；未取得现场/UAT 证据的一律标注 `UAT_NOT_VERIFIED`。

## 2026-12-08 · LAST-CONDITION-FIX（当前权威增量）

> 完整需求、Owner 和模块状态见 `PRODUCT_REQUIREMENTS_AND_CURRENT_STATE.md`；本节只记录本轮增量。

- **代码 SHA**：`089fbdabdbe2a8f448305d78f55ee8241fab090d`；VERSION `42.24.592` 不变。
- **来源资格与摘要完整性独立**：`_conversion_source_qualified()` 要求正式归档证据或可证明的历史归档绑定；自带正确 SHA/大小但无归档证据的未知来源版本统一 `MODEL_SOURCE_UNPROVEN`，目录与正式创建同判；文件自身错误码、外部 PT 安全资格、合法历史兼容路径均保持。
- **CI**：`089fbdab` 为 `CI_PENDING`。

| 需求ID | 功能 | 实现状态 | 正式Owner | 测试证据 | CI状态 | 生产状态 | 剩余问题 |
|---|---|---|---|---|---|---|---|
| PROV-17 | 摘要正确但来源未证明不得取得转换资格 | IMPLEMENTED | `model_provenance`、`conversion_management_service` | 真实 HTTP 负向 1 + 单测 1 + 组合回归 | CI_PENDING | A800 待验 | 真实历史行 |

## 2026-12-08 · PROVENANCE-LAST-CHECK（上一批次）

> 完整需求、Owner 和模块状态见 `PRODUCT_REQUIREMENTS_AND_CURRENT_STATE.md`；本节只记录本轮增量。

- **代码 SHA**：`8f9ccab5e77aedcc2a40cf4d619d9a181efa6af2`；VERSION `42.24.592` 不变。
- **真正旧版本历史修复**：版本与 `result.json` 均无 `model_origin_evidence`、结果无 `version_id`，仅保留正式训练结果/`verified_models`/`best_model_ref`/`last_model_ref`/Snapshot/`training_lineage`/ModelArtifact；修复身份取自正式训练结果归档行并与版本自身摘要交叉核对；证据缺失、冲突或无法对应所选产物不修复。
- **未知来源兼容资格**：仅有文件路径的版本不再进入兼容转换分支；目录与正式创建统一 `MODEL_SOURCE_EVIDENCE_MISSING`；仍具正式归档绑定的历史本地版本保留兼容转换且不成为已验证来源；外部 PT 安全资格不变。
- **CI**：`8f9ccab5` 为 `CI_PENDING`。

| 需求ID | 功能 | 实现状态 | 正式Owner | 测试证据 | CI状态 | 生产状态 | 剩余问题 |
|---|---|---|---|---|---|---|---|
| PROV-15 | 真正旧版本历史修复（无迁移字段） | IMPLEMENTED | `model_provenance_audit.py`、v63 audit/repair | 历史修复 HTTP 1 + 拒绝 2 + 单测 3 | CI_PENDING | 生产未执行 | 先 dry-run |
| PROV-16 | 未知来源兼容资格（目录/创建一致） | IMPLEMENTED | `model_provenance.has_formal_archive_binding`、`conversion_management_service` | 合法历史 1 + 仅文件拒绝 1 + 单测 1 | CI_PENDING | A800 待验 | 真实历史行 |

## 2026-12-08 · 正式组合回归与剩余边界收口（上一批次）

> 完整需求、Owner 和模块状态见 `PRODUCT_REQUIREMENTS_AND_CURRENT_STATE.md`；本节只记录本轮增量。

- **代码 SHA**：`190ae4081471cc10fd09ca7184399a2191700adc`；VERSION `42.24.592` 不变；PR #18 仍 Open Draft；未合并、未建 Tag、未部署。
- **单一正式组合回归**：`tests/api/test_formal_business_combined_regression.py::test_formal_combined_business_regression`。同一 Project/算法/版本由正式训练归档 Owner（`TrainingHandler.recover()`，只模拟 GPU 计算）产生，随后依次经过正式 ModelArtifact 归档、正式发布 Owner（仅模拟新畅联 HTTP）与正式 Publication Repository、两次正式新畅联历史同步、正式转换 HTTP 创建，并核对冻结转换源 SHA/大小等于所选原始训练归档产物。
- **本轮真实缺陷修复**：`_local_archive_identity` 按实际选中的原始产物（best/last 摘要不同）绑定身份并报告冲突；来源目录与正式创建对无摘要历史行使用同一判断；本地来源证据必须证明版本自身的任务/Snapshot 身份；审计历史摘要取所选产物、任务键覆盖 `task_id`，并在投递锁内复核同一任务唯一版本归属；转换 label_binding 区分 canonical code 与 model output name，不再把已验高级标签合同降级为 conflict；发布状态在“存储可读但无记录”时区分外部导入与未发布。
- **负向证据**：同大小不同内容本地 PT 拒绝、真正外部 PT 未取得安全资格仍阻断、未知来源不能伪装可信本地来源、任务/版本不匹配不修复、同一任务两个版本不误修、锁内证据变化不写入、重复修复幂等、跨项目/跨算法隔离。SQLite 使用真实 Repository；PostgreSQL 由现有 `test_algorithm_shadow_postgres` 等正式集成路径在 GitHub-hosted CI 执行，未在本机搭建数据库。
- **CI**：`190ae408` 为 `CI_PENDING`。新测试已接入既有 `algorithm-sql-store.yml`（不新增 Workflow）。
- **未验证**：真实 A800、BM1688、真实新畅联/OSS、生产历史来源修复与生产数据；全部保持 `PRODUCTION_PENDING` / `UAT_NOT_VERIFIED`。

### 本轮验收增量

| 需求ID | 功能 | 实现状态 | 正式Owner | 测试证据 | CI状态 | 生产状态 | 剩余问题 |
|---|---|---|---|---|---|---|---|
| PROV-08 | 单条完整训练归档→发布→同步→转换组合回归 | IMPLEMENTED | `TrainingHandler`、`ExternalAlgorithmPublishService`、`sync_external_history`、`ConversionManagementService` | 组合回归 1（同一真实版本） | CI_PENDING | PRODUCTION_PENDING | A800/真实新畅联现场 |
| PROV-11 | 选中原始产物摘要绑定（best/last 不同） | IMPLEMENTED | `model_provenance.select_archive_path`、`conversion_management_service` | 组合回归 + 历史修复 + 同大小拒绝 | CI_PENDING | A800 待验 | 真实多产物归档 |
| PROV-12 | 历史来源证据修复复用真实归档 | IMPLEMENTED | `model_provenance_audit.py`、v63 audit/repair | 历史修复 HTTP 1（真实归档版本） | CI_PENDING | 生产未执行 | 生产先 dry-run |
| PROV-13 | 高级标签合同在转换冻结中保持 | IMPLEMENTED | `conversion_management_service.py` | 组合回归 label_binding verified | CI_PENDING | A800 待验 | 真实转换产物 |
| PROV-14 | 发布状态无记录时的外部导入/未发布判定 | IMPLEMENTED | `conversion_management_service._publication_facts` | source API 1 + 组合回归 | CI_PENDING | 真实新畅联待验 | 生产只读核对 |

## 2026-12-08 · P0-A-ADVANCED-FIX 状态（历史批次）

> 完整需求、Owner 和模块状态见 `PRODUCT_REQUIREMENTS_AND_CURRENT_STATE.md`；本节只记录本轮增量。

- **代码 HEAD**：`fa77325d3e8b0502448ff01a233f3d63fc76af3c`；远端同名；工作区干净。
- **VERSION / PR**：`42.24.592`；PR #18 Open Draft；未合并、未部署。
- **CI**：`fa77325d` 为 `CI_PENDING`；前序 `bae8f813` 为 50 SUCCESS / 1 FAILURE / 1 SKIPPED，唯一失败已由 `97befd27` 修复；评测 NameError 由 `fa77325d` 修复。不得把旧 SHA 结果外推到新 SHA。
- **高级标签配置**：代码 IMPLEMENTED；定向证据 13 后端合同、3 HTTP→PREPARE、5 metadata/eval/conversion、4 Legacy browser、93 frontend；CI_PENDING；生产 A800_PENDING。
- **canonical code / output_name**：项目 GT/评测语义用 canonical code；PT names/转换标签用 output_name；评测按 model class_id 映射回 canonical GT；转换 source manifest 两者分开。
- **继承与母模型**：上一版本 output_name 默认继承；继承 class_id/语义顺序锁定；官方 80→3 `different_class_count` 允许三类自由排序；同类别检测头未验证重排仍拒绝。
- **未验证**：真实 A800 高级配置训练/续训、BM1688 真实转换/数值/板端、真实新畅联/OSS 发布、生产创建性能。

### 本轮验收增量

| 需求ID | 功能 | 实现状态 | 正式Owner | 测试证据 | CI状态 | 生产状态 | 剩余问题 |
|---|---|---|---|---|---|---|---|
| ADV-01 | 高级标签表格/排序/大小写/恢复默认 | IMPLEMENTED | `static/app.js`、`training-draft.js` | 4 Legacy browser + 93 frontend | CI_PENDING | PRODUCTION_PENDING | A800 UI 验收 |
| ADV-02 | class_id/顺序/output_name 正式合同 | IMPLEMENTED | `training_label_tasks.py`、`training_tasks.py` | 13 后端合同 + 3 HTTP→PREPARE | CI_PENDING | A800_PENDING | 真实训练产物 |
| ADV-03 | 项目 canonical code 与模型 output_name 分离 | IMPLEMENTED | `model_metadata.py`、`model_evaluation_service.py`、`conversion.py` | 5 metadata/eval/manifest | CI_PENDING | 转换/发布待验 | 真实转换/新畅联 |
| ADV-04 | 上一版本继承与 output_name 继承 | IMPLEMENTED | `training_label_tasks.py`、inherited preview | HTTP/PREPARE + unit | CI_PENDING | A800_PENDING | 完整版本链现场 |
| ADV-05 | 官方 80→3 自由排序 / 同类别锁定 | IMPLEMENTED | `training_label_tasks.py`、`app.py` | HTTP→PREPARE 1 + unit | CI_PENDING | A800_PENDING | 真实母模型 |
| ADV-06 | 默认不自动提交高级配置 | IMPLEMENTED | `static/app.js`、`training-draft.js` | browser + draft request test | CI_PENDING | PRODUCTION_PENDING | 普通训练回归 CI |
| EVAL-01 | 独立评测 canonical/output 身份 | IMPLEMENTED | `model_evaluation_service.py`、`model_metadata.py` | `test_evaluation_selection_bridge.py` 54 + real browser 1 | CI_PENDING | PRODUCTION_PENDING | A800 真实评测 |
| EXT-01 | 新畅联 stale 算法阻止训练 | IMPLEMENTED | `AlgorithmListRuntime`、external platform owner | stale browser repeat 3 | CI_PENDING | 真实新畅联待验 | 真实主数据 |
| PROV-01 | 本地训练来源经同步保护 | IMPLEMENTED | `model_provenance.py`、external sync | sync unit 1 | CI_PENDING | 真实新畅联待验 | 生产历史 dry-run |
| PROV-02 | 历史来源审计/修复 | IMPLEMENTED | `model_provenance_audit.py`、v63 API | provenance 3 | CI_PENDING | 生产未执行 | 先 dry-run |
| PROV-03 | 转换来源/资格分离 | IMPLEMENTED | `conversion_management_service.py` | conversion 45 | CI_PENDING | A800 待验 | 真实转换 |
| PROV-04 | 本地资产复用安全 | IMPLEMENTED | external platform reuse | external 170（含同大小换内容拒绝） | CI_PENDING | 真实新畅联待验 | 真实外部 PT |
| PROV-05 | 正式归档写入本地来源 | IMPLEMENTED | `training_tasks.py` | archive/provenance tests | CI_PENDING | A800 待验 | 真实训练归档 |
| PROV-06 | Legacy 转换来源/芯片事实 | IMPLEMENTED | `static/app.js`、conversion catalog | Legacy browser 1 + vue-tsc | CI_PENDING | PRODUCTION_PENDING | 真实 Legacy 页面 |
| PROV-07 | 归档 result 版本/产物绑定 | IMPLEMENTED | `training_tasks.py`、`model_provenance_audit.py` | audit 4 + archive evidence | CI_PENDING | A800 待验 | 真实训练归档 |
| PROV-08 | 无单条完整发布→同步→转换组合回归 | IMPLEMENTED（`190ae408` 补齐） | sync/conversion suites | sync 1 + conversion 45 + audit HTTP 1 + 组合回归 1 | CI_PENDING | PRODUCTION_PENDING | A800/真实新畅联现场 |
| PROV-09 | 本地转换归档摘要/发布状态 | IMPLEMENTED | `conversion_management_service.py` | conversion/source 13 + 36 | CI_PENDING | A800 待验 | 真实转换 |
| PROV-10 | 真实 SQLite CAS/审计 HTTP | IMPLEMENTED | `model_provenance_audit.py`、v63 API | real audit HTTP 1 + SQLite CAS 1 | CI_PENDING | 生产 dry-run | 生产不执行 |


## 最新候选状态（2026-12-07 · FINAL-HANDOVER）

> 本节是当前权威状态。下方 CLOSE / RC 等批次记录保留为历史事实；其中的 `NOT_EXECUTED`、`CI_PENDING`、`BLOCKED` 只代表当时状态，已被本节取代的会逐条注明。

- **分支 / PR**：`feature/external-algorithm-publishing`，PR #18 Open Draft（未合并、未创建 Release/Tag、未部署）。
- **起始精确 SHA**：`5055de1d04fb675ac3c0bb05708248e69c90065e`，Tree `e9ac67bc3d712de6271f7c903314eafcb6dc001a`，VERSION.txt `42.24.592`。
- **该 SHA 完整 CI**：80 项检查 / 78 SUCCESS / 2 SKIPPED（未显式触发的 `u3-scale-postgres`）/ 0 FAILURE / 0 IN_PROGRESS / 0 QUEUED；独立评测 contracts 通过。
- **ZIP 两项正式规模验收**（Run `47735471759`，SHA `5055de1d`，两项均 SUCCESS，同一 workflow 的两个独立 job）：
  - `genuine-10k-processing`（Job `146354376205`，Artifact `16023359159`）：HTTP 上传通道；ZIP 9,250,176 B（8.822 MiB）；10000 图 / 10000 素材 / 10000 标注 / 10000 框；服务端 41.85 s；238.854 图/秒；峰值 RSS 243.305 MB；进度查询 P95 4.787 ms；SQLite 锁冲突 0；Multipart 断点恢复通过；最终进度 100%；无缺失、无跳过、无无效框。**这是小字节量 HTTP 口径，不是 1GB 性能。**
  - `representative-server-zip`（Job `146354376428`，Artifact `16024295051`）：1,301,564,259 B（1241.27 MiB，相对 1024 MiB +21.22%）；10000 图，实际 512×384、JPEG q85；10000 素材 / 10000 标注；生成 82.82 s；导入 189.33 s；52.82 图/秒；解压 104.76 s；发布 0.09 s；扫描 71.46 s；终态 `SUCCEEDED`；Runner Linux / Python 3.12.16 / 4 核。
  - 两种口径不可互相替代，也不得外推真实生产网络、A800、OSS/NAS 性能。
- **本轮收口范围**（仅质量收口；无业务功能、无架构、无 Scheduler/TaskRepository/Supervisor/Node Agent 安全核心改动）：
  - RSS 单位修正：Linux `ru_maxrss` 为 KiB（÷1024 一次），macOS 为 bytes（÷1024 两次）；口径明确为“当前 Python 进程生命周期峰值 RSS”，不是 Runner 合计、也不是子进程合计。
  - 代表性 harness 失败日志有界化：只输出任务状态、错误码/摘要、阶段、已处理/总成员与字节、当前文件、检查点大小与最多 5 条样例；完整证据写入独立 artifact（`zip-representative-10k-evidence.json`），不再灌入日志/模型上下文。
  - 批量检查点安全恢复：新增“已有持久化记录 + 未持久化但已写入文件”的混合恢复定向用例；其余崩溃窗口、SHA/CRC 不符、发布前后恢复、取消与租约失效不发布沿用既有用例。
  - 正确性证据加强：新增有界校验（正式成员身份、内容 SHA、正式标签、框数量与坐标、错误类别映射）；整集用聚合查询，抽样 12 个成员逐项比对生成字节。
- **VERSION / 保护文档**：VERSION.txt `42.24.592` 不变；四份受保护未跟踪文档 SHA256 全部匹配且仍未跟踪。
- **候选最终 SHA**：本轮收口提交推送后以远端分支 HEAD 为准（`git rev-parse HEAD`）；本记录不预填尚未产生的提交号。

### 三种验收结论（不得混写）

1. **软件已实现且有隔离/CI 证据**：需求 1、2、3、4、5（软件侧）、6（软件侧）、7（软件诊断与安全准入）、9、10、11、12、13（合同与自动档位）、14、15、17、18（软件侧）、19（代表性规模）、20（可信度机制）。证据入口见逐项矩阵与 CI 记录。
2. **软件已实现、真实现场尚未验证（`UAT_NOT_VERIFIED` / `HARDWARE_PENDING`）**：外部平台真实同步与 PT 基座（5/6）、PT 沙箱真实执行（7）、真实 GPU/多节点/多存储协同（13/16）、新增服务节点现场接入（18）、真实浏览器 1GB/10k 上传与生产存储性能（19）、真实训练产物与 mAP 可信度（20）、真实推理/转换/板端验收。
3. **尚未完成或尚未核实**：第 8 项上传待确认按钮（无可复现证据）、Legacy 低频边缘操作与旧对话框逐项等价、真实模型推理/转换/板端判定、A800 部署（未获授权）。CI 绿色不自动等于第 2 类通过，产品行为也不以 CI 代替。

## 状态口径

- **软件完成**：代码已落地 + 本地定向测试通过（`LOCALLY_VERIFIED`），CI 结果单列。
- **部分完成**：主链路可用，仍有明确缺口（缺口逐项写明）。
- **未开始 / 待核实**：没有代码变更或没有可复现证据，不写成通过。

## 逐项矩阵

| # | 现场需求 | 实现入口 | 定向证据 | 状态 |
|---|---|---|---|---|
| 1 | 训练可选择负样本 | `training_material_picker_api`（负样本入口）、`training_create_service.resolve_training_split`、`training_splits` Train-only | `native-training.spec.ts`、`test_training_splits.py`、`test_training_request.py::test_pool_negatives_materialize_as_train_only_backgrounds` | 软件完成 |
| 2 | 负样本选材 UI/UX | `TrainingMaterials.vue`（独立入口、公共/算法池切换、仅 Train 提示、服务端 total、已选数） | `native-training.spec.ts`（union-retry）、`model-evaluation-workspace.spec.ts` | 软件完成 |
| 3 | 素材库/负样本切页显示不全、刷新频繁 | `PublicNegativePool.vue`（服务端分页、最新意向胜出、失败不伪造空态）、`NegativePool.vue`（服务端 page）、`MaterialLibrary.vue`（越界页钳制） | `public-negative-pool.spec.ts` 4/4、`negative-pool.spec.ts`、`native-materials.spec.ts` | 软件完成 |
| 4 | 首次训练用母模型、迭代继承上一有效版本 | `resolve_base_admission`（FP-02a） | `test_training_base_admission.py` 6/6、`test_training_request.py::test_a_historical_base_version_is_refused_at_creation`（HTTP 409/202，FP-02d）、UAT 母模型用例 | 软件完成 |
| 5 | 外部算法只能用对应最新有效 PT | 同上（外部分支仅 `effective_base_version`） | 同上 + `test_external_algorithm_platform.py` 既有用例 | 软件完成；外部平台真实同步 `UAT_NOT_VERIFIED` |
| 6 | 新畅联 PT 作为正式算法版本及训练基座 | `build_training_create_payload`（effective base + `admitted_external_base`）、继承标签展示（FP-02b） | `native-training.spec.ts`、`test_training_base_admission.py` | 软件完成 |
| 7 | PT 已下载但沙箱无法执行（PT_NOT_READY / SANDBOX_UNAVAILABLE） | `mother_model_assets` 校验状态、训练环境页状态/原因/重新校验、创建页不可用 PT 提示（FP-02c-2，`24c5b2f9`） | `native-training-environments.spec.ts` 3/3、`test_mother_model_preinstall.py` | 软件完成；真实沙箱环境 `UAT_NOT_VERIFIED` |
| 8 | 不相关训练页面出现上传待确认按钮 | 定向核查 `static/modules/upload-confirmation.js`：容器只由上传页创建，`renderIfActive` 仅在数据集页渲染；Vue 训练页无该容器或全局挂载 | 源码路径核查（无法复现） | **尚未核实**（需现场路由/截图与 SHA、视口） |
| 9 | 训练环境安装目录为空 | `training_devices._PROBE`（版本、weights/datasets/runs、work、conda、probed_at）+ 环境页展示（FP-03e） | `test_training_resource_contract.py` 37 passed、`native-training-environments.spec.ts` | 软件完成 |
| 10 | 负样本分类及归属展示不合理 | 公共池分类侧边栏 + 统一管理弹窗（FP-04d）、算法归属标签（FP-04c） | `public-negative-pool.spec.ts` 4/4、`negative-pool.spec.ts` | 软件完成 |
| 11 | 负样本池仅参与训练、独立入口、历史筛选 | 后端 Train-only + Test/评测拒绝（`e2bcbdf8`）、独立入口；历史策略为草稿级唯一来源并在选材器（含池模式）明示（FP-04f） | `test_training_splits.py`、`native-training.spec.ts`、`public-negative-pool` 用例 | 软件完成（策略按设计为草稿级） |
| 12 | 从正式已验证 PT 继承训练标签 | 后端 `resolve_training_label_contract` 既有；前端继承标签/顺序/冲突展示（FP-02b） | `native-training.spec.ts`、`test_training_label_contract.py` | 软件完成 |
| 13 | 性能优先在领取/启动前分配；手动不得叠加自动档 | 既有 `training_metrics.plan_host_training_resources` + 客户端档位归一；固定测试 | `test_local_auto_resource_admission.py` 19 passed、`training-defaults.spec.ts` 3/3 | 软件完成；真实多 GPU 调度 `UAT_NOT_VERIFIED` |
| 14 | 继承上一模型可验证精度与参数 | 后端契约既有；前端参数来源（预设/继承/用户/Worker/未取得） | `native-training.spec.ts` | 软件完成（权重 dtype 仍显示“未取得”） |
| 15 | 快速/完整/复杂平台预设 | 正式配置 Owner + 管理员读写接口 + Vue 训练策略页 + 创建消费/冻结（CLOSE-03） | `test_training_preset_config.py` 20、`test_training_presets_api.py` 4、browser 3、defaults 5 | 软件完成（管理员可配置）；`5055de1d` 完整 CI 已覆盖（CI_PASS，见“最新候选状态”） |
| 16 | 多训练服务器、多 OSS/NAS 协同 | 既有 Scheduler/Worker/Agent/存储 Provider；本轮未改 | `test_gpu_node_scoped_reservations.py`、`test_central_scheduler_api.py`、`test_storage_sources.py`、`test_service_node_api.py`（24 passed） | 软件契约有定向覆盖；真实多节点/存储 `UAT_NOT_VERIFIED` |
| 17 | 平台对接页面杂乱需精简 | 四业务区（对接概览与连接 / 同步设置 / 发布配置 / 高级诊断）、同步历史、交互日志、发布对账（FP-07a～e）；自动同步/发布开关按规范保留 Legacy | `native-platform-integration.spec.ts`（四区顺序、日志不泄露请求体、对账总数） | 软件完成（开关迁移待授权；Legacy 等价性 `尚未核实`） |
| 18 | 新增服务节点后无法连接 | 节点 `agent_url` 新增/编辑/展示 + 基于真实 `node_agent.py` 参数的注册指引（FP-03a/b） | `native-service-nodes.spec.ts`、`service-nodes.spec.ts` | 软件完成；真实节点接入 `UAT_NOT_VERIFIED` |
| 19 | 约 1GB/1 万张 ZIP 导入超两小时 | 阶段耗时 `import-timings.json`（FP-06a）；解压/扫描心跳改走 `WorkerContext` + 批量检查点（`88858645`）；代表性 harness 跨分辨率/质量校准（`5055de1d`） | **代表性规模 CI_PASS**：Run `47735471759` 两 job（HTTP 10k 41.85 s / 1.21 GiB server-ZIP 189.33 s，见“最新候选状态”）；`test_server_zip_import_worker.py` 6/6 | 软件完成 + 代表性规模 CI 验收通过；**真实浏览器 1GB 上传、生产网络/OSS/NAS 与 A800 性能 `UAT_NOT_VERIFIED`** |
| 20 | 1 万张第 16 轮 mAP50 99.6% 可信度 | 报告“指标可信度提示”（真实样本数/独立 Test/重复调整/核对清单）+ 既有 Val/最佳/独立 Test 分栏 | `training-report-credibility.spec.ts`、`native-training-report.spec.ts` | 软件完成；现场训练产物缺失，根因 `UAT_NOT_VERIFIED` |

## CI 记录（按准确 SHA）

- `402f7217`：`Remote Training Runtime`、`Training Input Integrity`、`External Algorithm Platform` = **success**。
- `1de14df4`、`4ac23c19`、`1f18d7a7`、`d5032eb7`、`647a5952`：`Frontend Runtime Stabilization` **failure**，唯一根因是评测选材仍走池来源；已在 `e2bcbdf8` 修复。
- `83fe8583`：`Frontend Runtime Stabilization` = **success**（09:49Z）——评测修复后的首个通过 SHA，证明 FP-01b 的 Test/评测无池入口契约在 CI 成立。
- `d984b89b`（FP-06a）、`0d56527d`（FP-05）、`c9b0f0b1`（FP-04f）：`Frontend Runtime Stabilization` = **success**（09:59Z / 10:13Z / 10:20Z）。服务端预设、ZIP 阶段耗时、选材历史策略同属已验证批次。
- `0e402495`（FP-07a 平台对接四区）：run `47636190132` = **success**（10:55Z，6/6 job 通过，含 `P1Z isolated real-entry acceptance`、`browser-navigation ×3`、`frontend`）。
- `0a2e5a3c`（FP-07b 诊断区迁移）与 `43536f8d`（FP-07c 同步历史）：frontend = **success**（10:58Z）。
- 视觉证据第 4 张：`service-node-agent-url-1440x900.png`（新增节点弹窗的 Agent 地址与提示，本地目视核验）。
- `0a2e5a3c`～`fbba84be`（FP-07b～f、FP-02d/e、FP-04g、FP-06b、文档）：中间 SHA 多次被后续提交取代或在并发组排队，按纪律不写成 CI_PASS；其代码被后续 head 累积包含。`fbba84be` 的 frontend run 已 **success**（11:52Z 完成）。
- `b3044be9`（head 代码，含阶段耗时/代表 harness/截图用例/文案）：`ZIP Import Durable Runtime` = **success**（13:42Z，覆盖耗时 schema 2 与导入链路）、`Training Input Integrity` = **success**（13:41Z）。
- `b3044be9` 的 `Frontend Runtime Stabilization` run `47656295241` 自 13:40Z 持续 **queued**（分片未分配），记 `CI_PENDING`；`b20b237f`（按钮文案）与 `a8d4bbcc`（测试截图）仅本地验证，不外推为 CI_PASS。
- `89ae3a05` 的 `Frontend Runtime Stabilization` run `47654110683` = **success**（13:41Z 完成）——该 SHA 已包含 CLOSE-01～05 全部代码、`9f8a5450` 修复与存储导入迁移，因此前端 CLOSE 代码取得精确 SHA 的 **CI_PASS**。
- `91e3d9e3`（存储导入迁移，早于修复）：frontend = **failure**，job 日志显示 `tests 1855 / pass 1854 / fail 1`，唯一失败仍是 `training-submit.test.mjs:1187` 的 `performance` vs `stability`，与修复无关的新问题为零。
- `9f8a5450` 的 run `47653988763` 在 13:40Z 转回 queued，已被 `89ae3a05` 的成功覆盖；不再单独等待。
- `b20b237f`（旧版链接文案）、`a79080f9`（阶段耗时 + 代表性 harness）、`a8d4bbcc`（截图用例）、`c2bfe94e`/`b3044be9`/`e08a7c29`（文档）尚未有 frontend 结论，记 **CI_PENDING**；其中文案与截图属低风险、耗时为本地集成测试覆盖。
- `89ae3a05` 及之后（外部交付口径、验证记录、阶段耗时、截图、兼容链接）：frontend run 排队/未完成，记 **CI_PENDING**；不写成通过。
- `9a58dfb0` 起（CLOSE-01～04）：新批次已推送，CI run 尚未完成，记 **CI_PENDING**。
- `External Algorithm Platform` 工作流在 `c9b0f0b1` 失败（legacy `tests/browser/external-algorithm-platform.spec.mjs` 的 source 过滤断言）。该 legacy 用例在 `da319e44`、`d1b2c199` 等**本轮之前**的 SHA 上同样失败过，而 `402f7217` 通过；本地重跑该 spec **6 passed**。判定为**既有的偶发失败**，不是本批代码回归；未在无稳定复现前改动用例。

## UAT 采集清单（现场授权后才能关闭）

| 需求 | 最小证据 | 当前状态 |
|---|---|---|
| 5/6 外部平台真实同步与 PT 基座 | 一次真实同步的 operation_id、同步回执、目标版本 PT 的 sha256 与 `pretrained_security_status=VERIFIED`、以其为基座的训练任务 payload | `UAT_NOT_VERIFIED` |
| 7 PT 沙箱执行 | 目标环境 `bwrap` 可用性输出、真实 PT 校验回执（成功或 `SANDBOX_UNAVAILABLE` 原文） | `UAT_NOT_VERIFIED` |
| 16 多节点 / 多 OSS/NAS / Agent / 母模型分发 | 两节点心跳与有效能力、两个存储 Provider 健康状态、跨节点任务领取与缓存命中、任务结束后的资源释放；Agent 实际安装/认证/心跳/资源上报；母模型在目标节点分发与校验回执 | `UAT_NOT_VERIFIED` |
| 19 1GB/10k ZIP（真实浏览器口径） | 代表性规模已由 Run `47735471759` 的 `representative-server-zip` 取证；仍缺**真实浏览器上传**同一约 1GB 归档的端到端证据（真实网络、生产 OSS/NAS、A800 环境） | 代表性 CI 已通过（见“最新候选状态”）；真实浏览器/生产存储 `UAT_NOT_VERIFIED` |
| 20 mAP 99.6% | 该次训练的任务 ID、冻结 input-freeze（成员/SHA/来源组）、results.csv、Val 上限设置、继承模型 ancestry、独立 Test 报告 | `UAT_NOT_VERIFIED`（产物未提供） |
| 8 上传待确认按钮 | 出现该按钮的页面路由与截图（含 SHA/视口/数据环境） | **尚未核实** |
| 18 节点接入 | 真实节点 `agent_url` 配置、连接测试输出（网络/心跳/认证分项）与首次心跳时间 | `UAT_NOT_VERIFIED` |
| 7/13 真实训练 | 正式继承训练任务 ID、基座 PT sha256 与身份、GPU 实际领取/预留/释放记录、epoch/耗时与报告 | `UAT_NOT_VERIFIED` / `HARDWARE_PENDING` |
| 真实生产存储 | 真实 OSS/S3/NAS 的上传、扫描、导入、删除保护与物理回收（不在生产验证删除） | `UAT_NOT_VERIFIED` |
| 真实推理/转换/板端 | 真实 PT 推理、ONNX/RKNN/BModel 转换数值与检测一致性、板端运行证据 | `HARDWARE_PENDING` / `NOT_VERIFIED` |
| 低频 Legacy 等价 | 算法库旧版低频边缘操作、旧交付对话框与 Vue 的逐项业务/视觉等价 | **尚未核实** |

## 本地最终验证（HEAD `397ed6c4`）

- 后端训练/负样本/资源/环境批次：`test_training_splits`、`test_training_create_payload`、`test_training_base_admission`、`test_training_presets`、`test_local_auto_resource_admission`、`test_training_resource_contract`、`test_negative_pool_source_contract`、`test_w10_negative_closed_loop` = **132 passed, 1 skipped**。
- 后端集成批次：`test_remote_training_prepare_task`、`test_server_zip_import_worker`、`test_uat_local_mother_model` = **38 passed**。
- 前端：`npx vue-tsc --noEmit` 通过、`npm run build:app` 通过；12 个受影响浏览器 spec 合并运行 **34 passed**（`native-training`、`native-platform-integration`、`native-service-nodes`、`native-training-environments`、`public-negative-pool`、`negative-pool`、`training-defaults`、`native-training-report`、`training-report-credibility`、`native-materials`、`material-library`、`model-evaluation-workspace`）。
- `model-evaluation-real-backend.spec.ts`：单独运行 **9.5s 通过**（真实隔离后端全链路）；在 13 个 spec 合并的负载下曾失败一次，属负载敏感，不作为代码回归结论。该 spec 在 `83fe8583` 的完整 CI 浏览器套件中已通过。
- 共享模块兼容性（legacy）：`training-create-first-open`、`training-submit-lifecycle`、`training-workspace` 三个 legacy 浏览器 spec 共 **47 passed**，说明 `training-draft.js`/`training-submit.js` 的新增导出未破坏旧训练页。
- 追加受影响面：`native-external-migration`、`native-training-actions`、`native-material-selection`、`core-productization`、`native-changlian-details` 共 **11 passed**；`test_model_configs.py`（含 `/api/training_options` 契约）**27 passed**。
- Legacy 业务面复核：`material-library-flow`、`external-training-observer` 共 **5 passed**（素材库与外部训练观察入口在旧壳仍可用）。
- 视觉证据：浏览器 spec 固定输出 1440×900 全页截图到 `test-results/vue-catalog/`，随 frontend workflow artifact 上传：`platform-integration-zones-1440x900.png`、`training-environment-probe-1440x900.png`、`training-picker-selected-review-1440x900.png`、`service-node-agent-url-1440x900.png`、`training-presets-1440x900.png`、`storage-import-1440x900.png`、`storage-management-1440x900.png`、`training-create-base-resources-1440x900.png`；平台对接、训练策略、存储导入与训练创建截图已在本地目视核验。

## 红线复核（本轮实跑）

- VERSION.txt = `42.24.592`（未变）；四份受保护未跟踪文档 SHA256 全部匹配（`DSH_C2B_HANDOFF_20261121.md`、`P2B_4A_2A_…`、`P2B_4A_2B_LOCAL_CLAIM…`、`P2B_4A_2B_PAYLOAD…`）。
- 独立评测准入仍关闭：`test_evaluation_selection_bridge` 2 passed、`test_retirement_evaluation_api` 3 passed（409 `MODEL_EVALUATION_ADMISSION_DISABLED` 语义未变）。
- 未触碰 D12、SQLite 正式 Owner、生产存储/外部写接口与真实硬件。

## FINAL-CLOSE 批次（2026-12-06 第二段）

**合并本地验证（HEAD `89ae3a05` 前后）**：后端 9 组套件 **169 passed**（池准入/合并/评测桥/拆分/载荷/基座/策略 Owner/策略 API/扫描完整性）；前端 node 单测 **66 pass / 0 fail**；浏览器 6 组 **25 passed**（训练选材、平台对接、训练策略页、训练默认、存储导入、评测工作台）；`vue-tsc` clean、SPA 构建成功。

| 批次 | 实际交付 | 验证 | 状态 |
|---|---|---|---|
| CLOSE-01 负样本 Test/评测准入 | any-scope 池身份（成员+内容别名）、Test/评测列表 SQL 排除、role-page/freeze/union/显式校验拒绝、创建拆分拒绝 Val/Test 与非法 Train 来源、评测冻结参考再校验 | picker+split 92、pool/union/payload 62、evaluation bridge 54、training request 4、前端 4 | 软件完成；head CI_PENDING |
| CLOSE-02 基座一致性 | 外部算法仅 latest effective PT（指针不一致 409 `TRAINING_EXTERNAL_BASE_STALE`）、本地 blocked latest/无合法基座 409 `TRAINING_BASE_NOT_READY`、回退指针仍权威；返回身份=fence 校验身份 | 基座/载荷 31、训练请求 29（1 项已知负载敏感用例单独通过） | 软件完成；head CI_PENDING |
| CLOSE-03 可配置训练策略 | 正式配置 Owner（JSON+revision+CAS+校验）、GET/PUT `/api/training-presets`（管理员 allowlist、401/403/409/422）、创建页消费模板并冻结 `training_preset_revision`、自动档位支持 balanced/stability、新 Vue 管理页（高级功能→训练策略） | owner 20、API 4、browser 3+5+10、`vue-tsc`/构建通过 | 软件完成；head CI_PENDING |
| CLOSE-04 ZIP 性能与完整性 | 扫描以实际读取字节为准（`SHA256_MISMATCH`/大小不一致拒绝、逐块取消）；阶段耗时新增真实 `*_duration_ms` 与 `phase_total_ms`（历史累计键保留），并提供可执行的 `tests/performance/test_zip_import_representative.py`（`RUN_ZIP_IMPORT_SCALE=1` 显式运行、默认跳过） | 新增 7 项扫描完整性用例；代表性 harness 小规模实跑通过（3 张 1280×720、阶段耗时与入库数断言）；ZIP/存储导入回归 18 passed | 软件完成（含 harness）；代表性 1GB/10k **NOT_EXECUTED**：需 CI/授权环境按文档命令执行 |
| CLOSE-05 平台自动化与存储入口 | 自动同步/自动发布开关（标签、当前生效、保存后回读、失败回滚）、保存载荷由开关决定；存储源/密钥入口改为 Vue 存储管理路由；其余 Legacy 业务（算法/转换/交付/回滚等）本轮未逐项迁移 | 浏览器新增开关用例 1 项（含失败回滚与 Vue 存储链接），平台对接 2/2 | 部分完成：开关与存储入口软件完成；其余菜单未逐项核验 |
| CLOSE-06 第8项与视觉/矩阵 | 定向核查 `upload-confirmation.js` 及其容器与渲染门：仅在数据集页挂载并 `renderIfActive`，Vue 训练页无容器、无全局挂载 | 源码路径核查；仍无法复现 | **尚未核实**（需现场路由与截图）；新增训练策略页 1440×900 截图 |

## Legacy 剩余业务清单（CLOSE-05 未完成部分，均已核实到具体入口）

| 业务 | Vue 现状 | 仍依赖 Legacy 的入口 | 迁移所需最小工作 |
|---|---|---|---|
| 完整训练溯源（版本血缘深链） | **已原生**：报告「溯源」面板展示父版本/基础版本 ID、`training_lineage` 字段、父版本/基础版本报告链接；旧链接仅为兼容 | `NativeTrainingReport.vue` →「原训练溯源」（兼容入口） | 无待迁移项；本轮已把台账从“未迁移”更正为“保持一致” |
| 完整 ZIP 工作台（映射复核/追加/取消） | **已原生入口**：`ZipImport.vue` 挂载既有 ZIP 工作台 runtime（映射确认/复核/恢复同一实现），旧页面仅兼容 | `ZipImport.vue` →「完整 ZIP 工作台」（兼容入口） | 无待迁移项；同一 runtime，不是第二套实现 |
| 从存储导入素材 | **已迁移**：`StorageImport.vue` 使用既有 `/api/v61/.../storage-imports/scan|{task}|confirm` 合同完成扫描→轮询→类别映射→质量确认→入库，旧入口保留为兼容链接 | `storage-import.spec.ts` 1 passed、1440×900 截图 | 软件完成；真实存储扫描 `UAT_NOT_VERIFIED` |
| 完整新畅联交付工作台（发布规则/交付状态全量） | **Vue 已覆盖正式流程**：算法/版本选择、交付状态（身份/传输就绪）、产物质量与硬件事实、发布与失败重试、待核验恢复；旧版 `external-algorithm-publish.js` 交付对话框提供同一发布/刷新/权重清单能力，并支持挂载 Vue presenter | `ExternalPublish.vue`、`external-algorithm-publish.js` | 未发现已核实的缺失能力；旧对话框为兼容入口，差异 **尚未核实**，不写成已等价 |
| 算法库旧版完整管理（回滚/归档/异常治理全量） | 算法库/版本/转换/回滚主路径已原生 | `ExternalPublish.vue`、`ConversionDetail.vue` 的旧版链接 | 逐项核对旧版差异，仅迁移确有缺口的能力 |

以上五项不能用同一结论概括：训练溯源与完整 ZIP 工作台为**已原生入口、共用同一 runtime**（旧链接仅为兼容）；存储导入为**已迁移**（旧入口为兼容链接）；新畅联交付工作台的 Vue 正式流程已覆盖、与旧对话框的逐项差异**尚未核实**；算法库旧版低频边缘操作**尚未核实**。均不写成“已等价”。第 8 项与真实 1GB/10k 浏览器负载仍见 UAT 清单。

## FINAL-CLOSE-RC 批次（2026-12-06 第三段）

| 批次 | 实际内容 | 验证 | 状态 |
|---|---|---|---|
| RC-01A 正式 GT vs 池用途 | `_gt_material_filter_page` 新增显式 `exclude_pool_identities`，仅 Test/评测用途传 True；PostgreSQL `picker_page`/`role_page` 同步同一谓词，`require_ground_truth` 不再隐含池排除 | PG parity 1/1、PG picker+pool+union 75 passed、evaluation bridge+picker 114 passed | 软件完成；RC-01 SHA CI 待核验 |
| RC-01B 固定 Test 基准 | 失败是夹具缺少可排序版本身份（`VERSION_ORDER_UNKNOWN`），准入规则未放宽；夹具补 `version_no` | benchmark 3 变体 + 相关 13 passed | 软件完成 |
| RC-01C SEL Test 冻结 | Test union 带池成员按新合同 422；同时用内部冻结写入旧式引用，创建仍 400 `TRAINING_NEGATIVE_POOL_EVAL_CONFLICT` | SEL02b 1 passed | 软件完成 |
| RC-01D 母模型模板合同 | 断言改为“原默认值保持 + 新增字段合法 + 真实 revision + 资源档位”，不删除母模型安全/HTTP 受理断言 | mother-model UAT 1 passed | 软件完成 |
| RC-02 训练模板/基座 | 定向复核持久化、权限、Revision、首次/迭代、创建消费、自动档位、参数来源与基座身份；未发现新缺口 | preset owner/API/base/split 42 passed；浏览器 defaults 5、presets 3 | 软件完成（无新代码） |
| RC-03 代表性 ZIP | harness 就绪；本环境无 CI 触发通道 | 未执行 | **历史 BLOCKED**（当时无 workflow-dispatch 工具、禁止空提交/打 Tag）。**已被 `5055de1d` 的 Run `47735471759` 取代**：两项正式规模 job 均 SUCCESS，见“最新候选状态”。 |
| RC-04 Vue 等价性 | 操作级核验：回退、删除+清理重试、退役诊断、训练暂停/恢复/取消、AI 取消、清洗、存储导入、平台开关均已原生 | 源码入口核对（见保留台账） | 未发现真实缺口；低频边缘操作 `尚未核实` |
| RC-05 视觉 | 复用 8 张 1440×900 截图；未新增（无新页面/无新布局风险） | 现有浏览器用例 | 第 8 项仍 `尚未核实` |

## 候选交接（2026-12-07）

- **候选 SHA**：起始 `5055de1d04fb675ac3c0bb05708248e69c90065e`；本轮收口提交推送后的远端 HEAD 为最终候选（见分支 `git rev-parse HEAD`，不预填未产生的 SHA）。
- **VERSION / PR**：`42.24.592`，PR #18 Open Draft；未合并、未建 Release/Tag、未部署。
- **CI**：起始 SHA 的完整 CI 为 80 项 / 78 SUCCESS / 2 SKIPPED / 0 FAILURE；本轮推送后以准确 SHA 的 CI 为准，未完成时记 `CI_PENDING`。
- **ZIP 结果**：HTTP 10k（Job `146354376205`，Artifact `16023359159`）与代表性 server-ZIP（Job `146354376428`，Artifact `16024295051`）见“最新候选状态”；两者口径不可互换。
- **视觉证据索引**：`test-results/vue-catalog/` 随 frontend workflow artifact 上传的 8 张 1440×900 截图（平台对接四区、训练环境探测、选材已选复核、服务节点 Agent 地址、训练策略、存储导入、存储管理、训练创建基座与资源）。本轮无 UI 变更，未新增截图。
- **配置与迁移注意事项**：本轮无数据库 Schema、API、任务状态机、调度/租约、存储或产品布局变更；无需迁移、无需新环境变量。ZIP 心跳走 `WorkerContext`（租约随心跳续期）与批量检查点（每 200 成员或 5 秒，最后一个成员强制持久化）已在 `88858645` 生效，恢复语义为“最多重解压最后一个批次”，对外合同不变。
- **未验证事项**：真实 A800/4070/GPU 训练、PT 安全沙箱真实执行、新畅联真实同步与历史转换、Agent 现场接入、母模型节点分发、多 OSS/NAS、真实浏览器 1GB/10k、生产存储性能、真实推理/转换/板端、第 8 项复现场景、第 20 项 99.6% 产物、低频 Legacy 等价。

## 2026-12-07 FP-BASE-UI-FIX（训练基座与母模型来源）

- **训练基座合同**：`base-resolution` 新增 `creation_base`（由 `resolve_base_admission` 以空 `base_version_id` 计算）；前端只读该结论。有版本时训练创建页为只读继承卡，不再提供历史 PT/母模型/算法文件下拉；本地与新畅联无版本时提供同一公共母模型选择器；已有版本时永不显示母模型/历史 PT；读取失败/最新版未就绪/版本顺序未知均阻断并给出恢复入口。草稿中旧 `base_version_id` 在加载时被权威值覆盖或清空。
- **服务端一致性**：`resolve_base_admission` 无版本时允许首次训练（本地与新畅联都使用合格公共母模型），指定不存在版本仍 409；已有版本但最新不可用仍 409；母模型冻结校验公共资格及专属 PT 所属作用域，裸路径/未登记/非公共资产拒绝。
- **母模型来源隔离**：公共资格按官方固定 SHA、来源、同 SHA 的新畅联 PT / 训练产物 / 其他算法专属 PT 核对；上传与扫描登记拒绝冲突身份并清理本次写入；正式校验后写入 `public_mother_eligible`，旧资产可通过重新校验对账。`training_options` 只返回合格公共母模型；专属 PT 只属于其项目+算法。
- **验证边界**：`test_training_base_admission`（含 read API 与回退 current）、`test_mother_model_preinstall`（同 SHA 外部 PT 拒绝、专属上传/作用域/公共母模型要求/已有版本拒绝）、`test_mother_model_registry_isolated`、`test_uat_local_mother_model` 本地通过；`native-training.spec.ts` 通过（external 三版本只读卡、读取失败阻断、无版本外部算法使用公共母模型选择器），并输出 1440×900 证据 `training-base-inherited-1440x900.png` / `training-base-blocked-1440x900.png` / `training-base-external-first-1440x900.png`；`vue-tsc` 通过。真实 A800 UI/UAT 仍 `UAT_NOT_VERIFIED`。


## 2026-12-07 FP-BASE-UI-FIX-RC（真实 CI 回归与来源资格）

- **CI 回归共同根因**：测试夹具改为正式登记公共母模型后，创建入口进入原有本机 Torch 探针；GitHub Runner 无该环境导致 40 项 API 及 PostgreSQL 用例返回 `TRAINING_LOCAL_RUNTIME_UNAVAILABLE`。仅在不执行 YOLO 的隔离 HTTP 套件内 mock 探针；真实环境 UAT 仍真实核验，生产准入保持不变。
- **来源资格失效**：外部业务 PT 写入时由正式同步 Owner 撤销同 SHA 旧公共资格；创建/冻结/PREPARE 消费持久资格，普通 GET 不扫描全部历史 PT。官方固定 SHA 按内容身份始终公共，冲突资产不能通过重传、改名或直接请求恢复。
- **核对正确性**：项目根不存在与不可读区分；读取异常 fail-closed；训练产物优先使用持久化 SHA，缺失且无摘要时按可能大小阻断；保留有界上限。
- **专属 PT**：同 project+algorithm 同 SHA 幂等；跨算法/公共↔专属转换拒绝；线程+FileLock 保证并发归属原子性；失败只清理本次文件。
- **消费合同**：`training_options` 对已有版本或读取失败的指定算法不再返回母模型；TRAINING_PREPARE 复核资产登记、VERIFIED/trainable 与公共/算法作用域；Legacy 仍走同一公共合格列表。
- **验证**：`test_training_request.py` 85 passed / 5 skipped；`test_mother_model_preinstall.py` 28 passed；base admission、母模型 registry、UAT 母模型、model configs、前端静态与 `vue-tsc` 通过。真实 A800 现场 `UAT_NOT_VERIFIED`。

## 2026-12-07 P0 转换源解析与创建失败恢复

- **源合同统一**：空路径、目录、符号链接、缺失/空文件、不支持格式、未下载/未安全校验的外部 PT、身份/SHA 变化均被同一解析器阻断；列表、预检、正式创建、模型导出共用。外部 PT 使用权威 `pretrained_model_path`/`pretrained_ready`/`pretrained_security_status`/SHA/大小，列表 stat、预检与创建校验 SHA。
- **创建恢复**：复制在受理预约与 job 回执之前完成；复制失败清理本次准备目录并返回 409 `MODEL_COPY_FAILED`，原请求可重试。孤儿准备目录在无 job/任务证据且仅有活动受理预约时以 `not_applied` 证据释放并重建；有真实任务证据仍拒绝静默重建。
- **UI**：转换源列表显示真实文件大小及阻断原因/操作入口；算法版本详情新增“创建转换”入口（有效存储模型或外部权重）。
- **定向验证**：转换套件 65 passed；`vue-tsc`、转换前端静态测试通过。真实 A800/生产 `UAT_NOT_VERIFIED`。

## 2026-12-07 FP-BASE-UI-FIX-RC2

- **五个真实 CI 失败**：Worker 两个参数化用例补齐正式母模型资产（文件/大小/SHA/VERIFIED/公共资格，payload 绝对路径），保留真实 TRAINING_PREPARE/Handler 合同；Legacy 三个真实浏览器夹具改为登记 `asset:pt_...` 后再训练，三项本地通过。
- **统一登记 Owner**：扫描与上传共用 SHA 身份锁和原子归属；专属 PT 不能被扫描登记为公共，公共/专属不可互转，同 SHA 并发只有一个归属，幂等扫描保留 origin，失败只清理本次未发布文件。本地首次训练明确拒绝 scoped 资产。
- **撤销闭环**：外部同步在提交业务 PT 前撤销旧公共资格；失效标记持久化并受同一身份锁保护；撤销失败返回 409，不静默放行。创建、选项、PREPARE 检查标记，重新校验不能恢复并发撤销资格。官方固定 SHA 显式豁免并有一致测试/文档。
- **首次训练合同**：本地与新畅联无版本算法使用同一公共母模型选择器；有版本只继承正式有效版本；读取失败/最新 PT 不可用不降级；Vue/Legacy 一致，无专属 PT 强制面板。
- **验证**：Worker 4；preinstall 35；base admission+Worker 14；external platform 170；三个浏览器用例 2+1；`vue-tsc`/前端静态通过。真实 A800/生产 `UAT_NOT_VERIFIED`。

## 2026-12-07 CONVERSION-P0-RC

- **同 request_id 锁内补偿**：失败清理/孤儿恢复与创建共用同一 FileLock；A 失败补偿期间 B 不能进入，迟到清理不会删除 B 的目录。确定性顺序用例覆盖 A 失败、B 重试成功且 job/任务/回执/源文件完整。
- **所有源类型持久效果保护**：先核对 `job.json` 与 durable task，再读取预约；预约身份来自持久化 steps，不依据新请求。已授权/已观察的存储、传输效果不得改写为 `not_applied`。project_model 有任务无 job.json 时不清理。
- **外部 PT 安全资格**：转换与退役预检共用 `external_pretrained_qualification`；安全状态缺失、未 VERIFIED、未 eligible、来源冲突、文件/大小/SHA 不符均阻断；列表/预检/创建一致；合法 PT 转换保留。
- **验证**：转换/预检 129 passed；portable contract 36 passed。真实 A800/生产 `UAT_NOT_VERIFIED`。

## 2026-12-07 公共母模型历史摘要与资格恢复 P0

- **证据范围**：公共资格核对使用外部 PT/Weight SHA、original ModelArtifact、真实 stored 文件大小/SHA、训练状态和正式版本绑定；不再因单条历史版本缺摘要或 size_mb 为 0 阻断无关上传。
- **待核验资产**：`PUBLIC_ELIGIBILITY_UNPROVEN` 时保存 pending 资产并记录涉及算法/版本/模型；训练选项、创建、PREPARE 均拒绝；已知业务 PT/训练产物/专属冲突仍拒绝。
- **补齐/恢复**：`backfill_version_artifact_digest` 从 original ModelArtifact 或真实文件幂等补齐；逐资产 `public-eligibility` 重核接口与 UI 按钮恢复资格，不批量 public true。
- **UI**：显示错误码、算法/版本/权重名与修复按钮；pending 上传提示不可训练。
- **验证**：母模型/注册/UAT 73 passed；母模型 42 passed；前端静态 24 passed。真实 A800/生产 `UAT_NOT_VERIFIED`。

## 2026-12-07 P0-BASE-MAPPING + 来源资格补充

- **Legacy 正式基座**：打开训练读取 `base-resolution`；有版本只读展示真实版本/文件/大小/来源/安全状态，禁止切换公共母模型；无版本显示公共母模型选择器；未就绪/读取失败阻断，不误判首次训练。
- **缓存身份**：Legacy `training_options` hydration 按 project+algorithm 请求、合并和缓存，切换算法不复用他算法模型。
- **历史证据**：外部权重逐条按可信 SHA/本地已核验精确大小判断；单个未知权重不会被其他权重掩盖；persisted/ModelArtifact 不同也不跳过同版本未知权重。失败/取消任务必须有产物回执才 pending。
- **摘要补齐**：本地仅 official stored_path（算法/任务归属）或 original ModelArtifact；外部仅绑定具体 weight_id 的 pretrained 文件，补 pretrained 与该权重 local_sha256/大小；不猜 best/last/继承基座；不覆盖可信摘要；版本锁 + 再读一致性。
- **重新核验**：传递 algorithm_scope，在同一 SHA 身份锁内重读资产、重算资格、检查撤销标记；专属/冲突/撤销资产不能变公共。
- **正式基座**：`creation_base` 绑定实际 version_id 的文件/大小/来源/安全状态；Legacy 优先正式字段；迟到响应按项目/算法/页面代次拒绝；hydration 按 project+algorithm 缓存。
- **验证**：母模型/注册/UAT/base 102；母模型 70；hydration 16；Legacy 静态 5；母模型前端 8；Legacy 真实浏览器 2；类别映射 9；真实 2 类 checkpoint head 1；受影响训练/Prepare 24。真实 A800/生产 `UAT_NOT_VERIFIED`。

## 结论

- **已有实现 + 隔离/CI 证据**：1、2、3、4、5（软件）、6（软件）、7（软件诊断）、9、10、11、12、13（合同）、14、15、17、18（软件）、19（代表性规模）、20（可信度机制）。CI 绿色仅代表对应自动化范围，不等于现场验收。
- **已有实现、现场未验证**：5/6 真实同步与 PT 基座、7 真实 PT 沙箱、13 真实 GPU、16 多节点/多存储、18 真实节点接入、19 真实浏览器与生产存储、20 真实训练产物，均为 `UAT_NOT_VERIFIED` / `HARDWARE_PENDING`。
- **尚未完成 / 尚未核实**：第 8 项（无可复现证据）、Legacy 低频边缘操作与旧交付对话框逐项等价、真实推理/转换/板端验收；A800 部署未获授权，不在本轮范围。

## 2026-12-08 算能 TPU-MLIR 子进程环境与日志

- **环境**：统一 `sophon_subprocess_env()`，SDK Python bin 置 PATH 首位，清理继承 Python-home，支持 env_script/lib 路径；transform/deploy/model_tool 与内部 `#!/usr/bin/env python3` 共用；不修改主进程环境。
- **预检**：tqdm/numpy、PATH python、最小 NPZ 实际 compare；npz_tool `--help` 不再作为门槛；缺依赖给出具体解释器/模块。
- **日志**：完整原始日志保留；前端清洗 ANSI/退格/进度，优先 Traceback/ModuleNotFoundError，显示阶段/退出码，并提供复制完整日志。
- **验证**：算能 env/日志定向 114 passed、2 skipped（POSIX-only）；真实 BM1688 SDK/编译未执行，`UAT_NOT_VERIFIED`。

## 2026-12-08 训练创建状态机与异常恢复

- **正式恢复接口**：`/api/v62/projects/{project_id}/training-create-recovery/{task_id}` 核对 task、tombstone、TRAINING_PREPARE、training_admission 和算法归属；created/deleted/not_created/in_progress/unknown，不以普通 404 直接放行。
- **前端**：回执按 project+algorithm 作用域；POST/正文读取超时自动核验；已删除清回执并生成新 ID，未创建可重提；PREPARE 活跃/受理未释放保持锁定；创建后列表刷新失败不降级。
- **验证**：真实 HTTP+Repository 恢复 4 passed；前端 submit 68；lifecycle 35；on-demand 17 passed；未操作 A800，`UAT_NOT_VERIFIED`。
