# FINAL-PRODUCT 验收矩阵（20 项现场需求 × 实际证据）

> 分支 `feature/external-algorithm-publishing`，PR #18（Open Draft），VERSION `42.24.592`。
> 本表只记录真实实现、真实定向测试与真实 CI 状态；未取得现场/UAT 证据的一律标注 `UAT_NOT_VERIFIED`。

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
| 4 | 首次训练用母模型、迭代继承上一有效版本 | `resolve_base_admission`（FP-02a） | `test_training_base_admission.py` 6/6、UAT 母模型用例 | 软件完成 |
| 5 | 外部算法只能用对应最新有效 PT | 同上（外部分支仅 `effective_base_version`） | 同上 + `test_external_algorithm_platform.py` 既有用例 | 软件完成；外部平台真实同步 `UAT_NOT_VERIFIED` |
| 6 | 新畅联 PT 作为正式算法版本及训练基座 | `build_training_create_payload`（effective base + `admitted_external_base`）、继承标签展示（FP-02b） | `native-training.spec.ts`、`test_training_base_admission.py` | 软件完成 |
| 7 | PT 已下载但沙箱无法执行（PT_NOT_READY / SANDBOX_UNAVAILABLE） | `mother_model_assets` 校验状态、训练环境页状态/原因/重新校验、创建页不可用 PT 提示（FP-02c-2） | `native-training-environments.spec.ts` 3/3、`test_mother_model_preinstall.py` | 软件完成；真实沙箱环境 `UAT_NOT_VERIFIED` |
| 8 | 不相关训练页面出现上传待确认按钮 | 未在 Vue 训练页复现到该按钮；未做无证据修改 | 无可复现证据 | **尚未核实**（需现场截图/路径） |
| 9 | 训练环境安装目录为空 | `training_devices._PROBE`（版本、weights/datasets/runs、work、conda、probed_at）+ 环境页展示（FP-03e） | `test_training_resource_contract.py` 37 passed、`native-training-environments.spec.ts` | 软件完成 |
| 10 | 负样本分类及归属展示不合理 | 公共池分类侧边栏 + 统一管理弹窗（FP-04d）、算法归属标签（FP-04c） | `public-negative-pool.spec.ts` 4/4、`negative-pool.spec.ts` | 软件完成 |
| 11 | 负样本池仅参与训练、独立入口、历史筛选 | 后端 Train-only + Test/评测拒绝（`e2bcbdf8` 前移至评测队列）、独立入口；历史筛选沿用草稿级 `history_policy` | `test_training_splits.py`、`public-negative-pool`/训练用例 | 部分完成（池内独立历史筛选尚未做） |
| 12 | 从正式已验证 PT 继承训练标签 | 后端 `resolve_training_label_contract` 既有；前端继承标签/顺序/冲突展示（FP-02b） | `native-training.spec.ts`、`test_training_label_contract.py` | 软件完成 |
| 13 | 性能优先在领取/启动前分配；手动不得叠加自动档 | 既有 `training_metrics.plan_host_training_resources` + 客户端档位归一；固定测试 | `test_local_auto_resource_admission.py` 19 passed、`training-defaults.spec.ts` 3/3 | 软件完成；真实多 GPU 调度 `UAT_NOT_VERIFIED` |
| 14 | 继承上一模型可验证精度与参数 | 后端契约既有；前端参数来源（预设/继承/用户/Worker/未取得） | `native-training.spec.ts` | 软件完成（权重 dtype 仍显示“未取得”） |
| 15 | 快速/完整/复杂平台预设 | 服务端 `training_presets.py` + `/api/training_options` + 客户端消费（FP-05） | `test_training_presets.py` 2/2、UAT 真实 API 用例、`training-defaults.spec.ts` | 软件完成 |
| 16 | 多训练服务器、多 OSS/NAS 协同 | 既有 Scheduler/Worker/Agent/存储 Provider；本轮未改 | 既有 CI 工作流 | 未验证（需真实多节点/存储）`UAT_NOT_VERIFIED` |
| 17 | 平台对接页面杂乱需精简 | 尚未实施（FP-07） | — | 未开始 |
| 18 | 新增服务节点后无法连接 | 节点 `agent_url` 新增/编辑/展示 + 基于真实 `node_agent.py` 参数的注册指引（FP-03a/b） | `native-service-nodes.spec.ts`、`service-nodes.spec.ts` | 软件完成；真实节点接入 `UAT_NOT_VERIFIED` |
| 19 | 约 1GB/1 万张 ZIP 导入超两小时 | 阶段耗时写入 `import-timings.json`（FP-06a）；优化待真实耗时定位 | `test_server_zip_import_worker.py` 6/6 | 部分完成（诊断已具备，性能目标 `UAT_NOT_VERIFIED`） |
| 20 | 1 万张第 16 轮 mAP50 99.6% 可信度 | 报告“指标可信度提示”（真实样本数/独立 Test/重复调整/核对清单）+ 既有 Val/最佳/独立 Test 分栏 | `training-report-credibility.spec.ts`、`native-training-report.spec.ts` | 软件完成；现场训练产物缺失，根因 `UAT_NOT_VERIFIED` |

## CI 记录（按准确 SHA）

- `402f7217`：`Remote Training Runtime`、`Training Input Integrity`、`External Algorithm Platform` = **success**。
- `1de14df4`、`4ac23c19`、`1f18d7a7`、`d5032eb7`、`647a5952`：`Frontend Runtime Stabilization` **failure**，唯一根因是评测选材仍走池来源；已在 `e2bcbdf8` 修复（本地真实链路通过）。
- `83fe8583`：`Frontend Runtime Stabilization` = **success**（2026-12-06T09:49Z 完成）——这是评测选材修复后的首个通过 SHA，证明 FP-01b/FP-01b-FIX 的 Test/评测无池入口契约在 CI 上成立。
- `d984b89b`（FP-06a）与 `0d56527d`（FP-05）：frontend run 排队/被新推送取代，尚无结论，记为 **CI_PENDING**；不以 queued/in-progress 冒充通过。

## 结论

- 软件已完成：1、2、3、4、5、6、7、9、10、12、13、14、15、18、20（20 的现场根因仍待真实产物）。
- 部分完成：11（池内独立历史筛选）、19（性能优化）、17（平台对接精简）。
- 未核实：8（无可复现证据）、16（需真实多节点/存储）。
- 所有真实硬件、生产存储、外部平台写入、真实 1GB/10k 性能与真实 PT 推理均保持 `UAT_NOT_VERIFIED`。
