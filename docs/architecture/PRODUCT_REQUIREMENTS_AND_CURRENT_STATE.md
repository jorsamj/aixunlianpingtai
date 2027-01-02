# 畅联云算法训练平台：产品需求、正式 Owner 与当前状态

> 权威范围：本文件是**完整产品需求与当前状态总览**的正式入口；具体历史专项证据仍以对应专项文档为准。
> 当前代码基线：`089fbdabdbe2a8f448305d78f55ee8241fab090d`；分支 `feature/external-algorithm-publishing`；PR #18 Open Draft；VERSION `42.24.592`。
> 状态口径：代码实现、定向测试、GitHub CI、生产/硬件验收分开记录，不互相替代。最新 CI 为 `CI_PENDING`，不表示通过。

## 1. 系统定位与业务场景

平台面向视觉检测算法的生产流程：项目与算法管理、素材导入/清洗、人工正式 GT、AI 预标注与审核、标签治理、母模型管理、训练创建与调度、训练恢复、独立评测、算法版本、模型转换、部署验证及新畅联发布。

当前以 Windows 本机 CPU 开发闭环和 GitHub-hosted CI 为主；NVIDIA/Atlas/RKNN/Sophon 等能力只有在对应 SDK、Runtime 与真实硬件验证后才可标记通过。真实 A800、生产数据库、新畅联、OSS/NAS 未在本轮操作。

## 2. 正式架构与 Owner

| 领域 | 正式 Owner | 主要入口 |
|---|---|---|
| Web/API | FastAPI 模块化单体 | `app.py`、`platform_core/*_api.py` |
| 任务状态/调度 | TaskRepository、Scheduler、Worker、Agent | `platform_core/task_runtime/`、`platform_core/scheduler*`、`platform_core/node_agent*` |
| 训练创建 | 训练创建服务 + 正式任务受理 | `platform_core/training_create_api.py`、`training_create_service.py`、`app.py::_enqueue_explicit_training*` |
| 训练标签合同 | `training_label_tasks.resolve_training_label_contract()` | `platform_core/training_label_tasks.py` |
| 训练输入冻结/数据集 | `training_tasks.freeze_training_inputs()`、`materialize_portable_dataset()` | `platform_core/training_tasks.py` |
| 训练执行/恢复 | 训练 Worker、PREPARE、checkpoint resume | `platform_core/remote_training_tasks.py`、`training_checkpoint_resume_tasks.py` |
| 素材/GT/审核 | MaterialRepository、AnnotationRepository、CandidateStore | `platform_core/material_batches.py`、`annotation_repository.py`、`annotation_governance_service.py` |
| AI 标注 | AI Annotation Service/Worker | `platform_core/ai_annotation_service.py` |
| 母模型 | `mother_model_assets`、ModelArtifactRepository | `platform_core/mother_model_assets.py`、`platform_core/model_artifacts.py` |
| 算法/版本 | AlgorithmRepository；SQLite 权威、PostgreSQL 读取投影 | `platform_core/algorithm_repository.py`、`algorithm_sql_store.py`、`algorithm_postgres_store.py` |
| 评测 | ModelEvaluationService/Tasks | `platform_core/model_evaluation*.py`、`evaluation_analysis.py` |
| 转换 | ConversionManagementService、deployment_worker、Sophon runtime | `platform_core/conversion*.py`、`deployment_worker.py`、`sophon_runtime.py` |
| 发布/新畅联 | ExternalAlgorithmPlatform / 发布 Owner | `platform_core/external_algorithm_platform.py`、`platform_core/external_algorithm_publish.py` |
| Legacy UI | `static/app.js` + `static/modules/*` | 当前训练、标注、素材主入口 |
| Vue 试点 | 受控入口，不是默认正式入口 | `static/vue-app/`、`static/vue-catalog/` |

## 3. 完整产品模块

| ID | 模块 | 业务目标与核心规则 | 当前状态 |
|---|---|---|---|
| PR-01 | 项目及算法管理 | 项目隔离；算法卡片；算法名称保持“算法库”；版本/权重/评测身份可追溯 | IMPLEMENTED / CI_PENDING |
| PR-02 | 素材库及导入 | 单张/批量/ZIP/服务器/对象存储导入；扫描只建索引；删除有引用保护；total 以服务端为准 | VERIFIED（隔离）/生产待验 |
| PR-03 | 公共负样本池 | 仅 Train 使用；资格由服务端判定；不得进入 Val/Test；算法级归属 | VERIFIED（隔离） |
| PR-04 | 人工标注及正式 GT | 正式 GT 仅由 AnnotationRepository/正式提交写入；草稿、AI 候选不自动成为 GT；CAS/版本/审核回执 | VERIFIED（隔离） |
| PR-05 | AI 预标注及审核 | Worker 执行；候选独立持久化；人工接受/拒绝/修改；全拒绝任务可正常结束 | VERIFIED（隔离） |
| PR-06 | 标签管理及治理 | 项目 canonical code/display_name；合并/停用/别名治理；历史版本不可变 | VERIFIED（隔离） |
| PR-07 | 母模型管理及公共资格 | SHA/大小/原始 names；公共资格独立校验；无版本算法可自由选择；已有版本严格继承自身当前有效版本 | VERIFIED（隔离）/A800 待验 |
| PR-08 | 新畅联算法/版本/权重/转换同步 | 外部平台身份、版本、权重、转换记录；幂等与发布证据 | IMPLEMENTED / 生产待验 |
| PR-09 | 全新训练与版本继承 | 首次训练用母模型；已有版本强制继承当前有效 PT；不能回退母模型 | VERIFIED（隔离） |
| PR-10 | 训练素材选择/排除/恢复/冻结 | 只选正式处理且已标注素材；SEL 冻结选择；Test 独立；历史使用排除 | VERIFIED（隔离） |
| PR-11 | 训练标签及高级配置 | 项目标签身份/GT 不变；本次模型 class_id/order/output_name 可配置；默认折叠、可选；兼容性检查 | IMPLEMENTED / LOCALLY_VERIFIED / CI_PENDING |
| PR-12 | 训练创建、状态恢复及异常 | 幂等 task_id；后台 PREPARE；created ≠ training success；GET/release 统一恢复 Owner；tombstone | VERIFIED（隔离）/生产性能待验 |
| PR-13 | 资源、GPU、Scheduler/Worker/Agent | 单卡单任务隔离；lease/fencing；资源 admission；本地/远程节点 | VERIFIED（隔离）/真实 GPU 待验 |
| PR-14 | 训练过程/暂停/取消/重试/断点 | 服务端权威状态；可信停止证明；checkpoint resume 类别顺序校验 | VERIFIED（隔离） |
| PR-15 | 独立评测/试验集/Test/历史排除 | 冻结 Test；Val/Test 分离；历史训练素材终身不得进入同算法 Test；按 model class_id 映射 GT | VERIFIED（隔离）/生产待验 |
| PR-16 | 算法版本及回退 | 版本绑定 PT/Snapshot/标签/评测；回退使用正式版本合同，不重写历史 | VERIFIED（隔离） |
| PR-17 | 模型转换及 SDK 环境 | L0–L5 证据；SDK Python/PATH/二级子进程；tqdm/numpy/NPZ 预检；数值 fail-closed | IMPLEMENTED / CI_PENDING / BM1688 待验 |
| PR-18 | 模型产物/标签文件/元数据 | canonical code 与 output_name 分离；PT names/转换标签用 output_name；GT 用 canonical code | IMPLEMENTED / LOCALLY_VERIFIED |
| PR-19 | 新畅联发布及 OSS 一致性 | 发布 Owner、幂等、确认、对象一致性；不静默覆盖 | IMPLEMENTED / 生产待验 |
| PR-20 | 本地及远程执行节点 | 同一任务协议；相对路径；Agent 安装/租约/取消；远程结果回传 | VERIFIED（隔离）/真实节点待验 |
| PR-21 | 权限、项目隔离、安全治理 | 登录/项目授权；跨项目/跨算法不泄露；release 正式写权限 | VERIFIED（隔离） |
| PR-22 | Legacy/Vue 前端状态 | Legacy 是当前正式主入口；Vue 为受控试点；不双 Owner | IMPLEMENTED / 部分页面待验 |
| PR-23 | 配置、部署、运维 | 环境变量、数据目录、CI、生产部署清单；不记录生产凭据 | IMPLEMENTED / 生产未部署 |

### 3.1 模块异常处理、验收标准与限制

| ID | 异常处理 | 验收标准 | 已知限制 |
|---|---|---|---|
| PR-01 | 项目不存在/无权限 404/401；算法重名/删除有引用保护 | 项目隔离、算法卡片、版本身份可追溯 | 真实组织权限未启用多角色 |
| PR-02 | 导入失败保留任务/错误；ZIP Slip/Bomb/空间检查；删除引用保护 | 索引/缩略图/总数一致；失败不伪造空态 | 真实 OSS/NAS 生产网络未验 |
| PR-03 | 非 Train 角色拒绝；资格未知 fail-closed | 池成员只进 Train，不进 Val/Test | 真实大规模池未压测 |
| PR-04 | CAS/版本冲突 409；AI/草稿不能写正式 GT | GT 可由正式提交追溯；历史不变 | 未做真实生产 GT 迁移 |
| PR-05 | 模型/网络失败记录；全拒绝任务可结束 | 候选与正式 GT 分离；审核回执可追溯 | 真实外部视觉模型未验 |
| PR-06 | 合并循环/停用无目标拒绝；历史版本不变 | canonical code/display_name/治理可追溯 | 复杂历史治理需现场核对 |
| PR-07 | SHA/大小/names 不符阻断；公共资格未证 pending | 原始 PT/母模型资格可验证 | 真实 A800/第三方权重未验 |
| PR-08 | 外部平台失败/冲突幂等；不覆盖本地 | 版本/权重/转换记录可追溯 | 真实新畅联未操作 |
| PR-09 | 已有版本不能回退母模型；无有效 PT 拒绝 | 首训/迭代继承身份正确 | A800 真实训练待验 |
| PR-10 | 未处理/无 GT/历史暴露拒绝；冻结失败回滚 | 选中集合=冻结集合；Test 独立 | 20k 真实生产未验 |
| PR-11 | 结构/顺序/名称冲突 409/422；继承/母模型锁定 | 默认不改变普通训练；显式配置全链路冻结 | A800 高级配置训练待验 |
| PR-12 | 响应丢失/超时/删除/并发走恢复 Owner；未知保持保护 | 无重复任务/无永久 pending/旧 ID 不复用 | 生产创建耗时待测 |
| PR-13 | 资源不足等待/拒绝；lease 过期不执行 | 单卡单任务、资源归属可追溯 | 真实 GPU/多节点待验 |
| PR-14 | 取消/恢复校验 lease/fencing；迟到结果拒绝 | 无双跑、无假成功 | 真实故障注入待验 |
| PR-15 | 历史暴露/无 GT/基准冲突拒绝；类别身份冲突拒绝 | Val/Test 分离、class_id→GT 映射正确 | 真实评测/生产 Test 待验 |
| PR-16 | 版本不存在/权重失效拒绝；不重写历史 | 版本绑定 PT/Snapshot/标签 | 真实回退演练待验 |
| PR-17 | SDK 缺失/依赖/NPZ 预检失败 fail-closed | 三态明确、无静默降级 | BM1688 真实转换/板端待验 |
| PR-18 | 元数据冲突拒绝；canonical/output 分离 | PT names/转换标签/GT 语义一致 | 真实转换/发布待验 |
| PR-19 | 发布冲突/OSS 不一致拒绝；不静默覆盖 | 版本/标签/对象一致 | 真实新畅联/OSS 未操作 |
| PR-20 | 节点离线/租约失败/结果迟到拒绝 | 本地远程同协议、结果可追溯 | 真实节点待验 |
| PR-21 | 未登录 401、跨项目/算法 404、release 无写权限 401 | 项目隔离和写权限 | 多角色 RBAC 未实现 |
| PR-22 | Vue 失败回退 Legacy；不双 Owner | Legacy 主入口、Vue 受控试点 | 部分 Vue 页面未等价验收 |
| PR-23 | 配置缺失/部署失败阻断；不记录凭据 | 环境/部署可复现 | 生产未部署 |

## 4. 高级标签配置正式合同

### 4.1 用户可见行为

- 训练配置“训练标签”下方提供“高级标签配置”，默认折叠。
- 表格字段：类别 ID、原始编码、原始显示名称、模型输出名称、母模型原始类别、兼容性状态、排序。
- 支持 class ID 选择、拖拽、上下移动、全部小写/大写/首字母大写、恢复默认。
- “跟随母模型”仅在存在完整已验证映射时可用；“跟随上一版本”仅在读取到上一版本正式标签合同时可用。
- 未启用/未修改时不提交 `advanced_label_config`，普通训练行为不变。
- 用户修改后写入 TrainingDraftRuntime 和 sessionStorage（project+algorithm+model 作用域）；刷新/步骤切换恢复同一草稿的显式配置；新算法/新模型/新标签集合不静默复用。
- 恢复默认会清除显式配置并回到正式默认合同，不强制启用不兼容配置。

### 4.2 不可变身份

- 项目标签 canonical code、display_name、正式 GT 不可由训练任务修改。
- 模型输出名称只属于本次模型/版本合同。
- 类别 ID/顺序只属于本次训练模型；同一数组是唯一顺序状态，必须连续唯一 `0..N-1`。
- 原始 PT、母模型 SHA、正式 GT、项目标签身份不可变。

### 4.3 兼容性规则

- 全新训练：在训练器支持范围内可调整 class ID/顺序/输出名称。
- 官方/第三方母模型同类别检测头继承：默认跟随母模型原始 class_id 顺序；仅调整输出名称；未验证的权重重排拒绝。
- 母模型类别数量不同（正式 `different_class_count` 重建合同）：允许新类别自由排序。
- 已有算法版本：继承类别 ID/语义顺序锁定；允许输出名称调整和按正式追加合同新增类别。
- 结构校验：class_id 严格整数（拒绝 bool/float/字符串小数）、非负、连续唯一；输出名称非空、无控制字符、大小写不敏感唯一。
- 创建前：TrainReq 结构 gate + 上下文预检；母模型不兼容重排返回 409；PREPARE 使用同一正式合同 Owner。

### 4.4 数据链路

```text
训练配置
  -> TrainReq（base_label_mapping / advanced_label_config）
  -> request_identity / admission_request
  -> TRAINING_PREPARE
  -> resolve_training_label_contract()
  -> frozen label schema（code + class_id + output_name）
  -> Dataset Snapshot
  -> dataset YAML names（output_name） / YOLO labels（class_id）
  -> local/remote training
  -> algorithm version label_schema/label_codes
  -> evaluation（class_id -> canonical GT code）
  -> conversion source manifest（output names + canonical schema）
  -> label files / 新畅联发布映射
```

不可变：原始 PT、项目 canonical code、正式 GT、历史版本。
可变（任务局部）：本次模型 class_id、顺序、output_name。

## 4A. 模型版本来源、发布关系与安全资格

五个事实必须分开记录：

1. 算法来源（项目算法是本地创建还是外部关联）。
2. 模型版本实际生产来源：`local_training`、`external_import`、`unknown`。
3. 新畅联发布映射及外部版本/权重关系。
4. PT 安全与使用资格（VERIFIED/eligible/ready）。
5. 文件内容完整性、存储状态与当前是否可用。

正式 Owner：`platform_core/model_provenance.py`。`local_training` 需要正式训练任务成功、Snapshot/训练血缘或已验证的本地训练归档证据；文件名、本地路径、SHA 相似、已发布到新畅联、`pretrained_eligible` 单项都不能证明本地生产来源。物理执行节点是本地 Worker 还是远程 Agent 不改变生产来源。

外部历史同步只能更新外部版本 ID、版本号映射、远端权重和同步状态；已证明的本地 `model_origin`、训练状态、血缘、Snapshot、标签合同及产物验证记录不得被覆盖。同步还通过正式 publication mapping 先解析本地版本，避免重复 attach/patch 覆盖。

本地资产复用必须验证正式 publication mapping + ModelArtifact SHA/target/chip，并校验源文件存在及大小；文件复用、安全资格、外部发布状态不得互相代替。真正外部 PT 仍走完整 `external_pretrained_qualification()`，不得借本地复用绕过 VERIFIED/ready/来源绑定。

转换、退役预检、母模型资格、训练基座、标签继承和新畅联展示统一调用该 Owner，不各自用字段组合猜来源。

### 历史来源审计与恢复

- `GET /api/v63/projects/{project_id}/algorithms/{algorithm_id}/model-origin-audit?limit=50&cursor=`：只读、分页审计。
- `POST .../model-origin-audit/repair`：正式写权限；仅对“成功训练任务 + Snapshot/血缘 + 项目/算法一致”的唯一证据版本写 `model_origin=local_training`；记录 JSONL 审计，重复执行幂等。
- 分类：`already_local`、`repairable`、`external`、`insufficient`、`conflict`。
- 生产执行顺序：先 dry-run 保存审计结果，再由授权人员分批 repair；不直接 SQL 改库，不重传/重发布/删除 OSS。

## 5. 训练创建与恢复

- 创建 POST 正式受理后先持久化 TRAINING 任务，再创建 TRAINING_PREPARE 子任务；创建成功不代表训练成功。
- task_id 幂等；已创建任务可重放；重复请求不得生成第二个任务。
- `GET /api/v62/projects/{project_id}/training-create-recovery/{task_id}` 与 `POST .../release` 共用统一恢复 Owner。
- 状态：`created`、`deleted`、`not_created`、`in_progress`、`unknown`。
- `not_created` 必须先在创建锁内退役旧身份，写 tombstone marker（project/algorithm/task/request_identity/reason），前端才生成新 ID。
- 已删除任务保留 tombstone；旧 ID 永不复用；延迟 POST 返回 409。
- 活跃 PREPARE、未释放 training_admission、锁占用、payload 算法无法核对时保持保护。
- 跨项目/跨算法 GET/release 404；release 使用正式登录/项目授权。
- 前端待确认回执按 project+algorithm 作用域；POST/响应正文有界中止；刷新/重开可查询；列表刷新失败不降级创建成功。
- 生产创建耗时仍待 A800 分段测量；15 秒浏览器断言不是性能优化证据。

## 6. Sophon 转换与日志

- `sophon_subprocess_env()`：SDK Python bin 置 PATH 首、清理继承 PYTHONHOME/PYTHONPATH、支持 env_script/LD_LIBRARY_PATH；transform/deploy/model_tool 同一环境。
- 预检：tqdm/numpy、PATH python、真实最小 NPZ compare；不以 `--help` 代替。
- 三态：`UNSUPPORTED`、`SUPPORTED_PROBE_FAILED`、`VERIFIED`。
- SDK 声明支持数值对照但预检失败：`build_sophon` 抛 `SOPHON_NUMERIC_PROBE_FAILED`，不跳过数值门槛、不发布 BMODEL。
- 保留完整原始日志；用户摘要清洗 ANSI/退格/进度条，优先真实 Traceback；失败阶段/命令/退出码可见。
- BM1688 真实 SDK、NPZ、BMODEL、板端推理：`HARDWARE_PENDING`。

## 7. 业务红线

| 红线 | 目的/范围 | 实现入口 | 测试 |
|---|---|---|---|
| 训练/测试素材只能来自正式选中集/允许负样本 | 防止污染训练与评测 | `training_splits`、`material_batches` | 训练请求/负样本测试 |
| 公共负样本池 Train-only | 防止 Val/Test 泄漏 | `negative_pool_api`、training contract | 负样本合同测试 |
| 同算法历史训练素材不得进入正式 Test | 保证独立评测 | usage index / evaluation qualification | evaluation/usage 测试 |
| 正式 GT/项目标签身份不可变 | 训练只做任务投影 | AnnotationRepository、training_label_tasks | GT/标签合同测试 |
| 高级配置只改模型类别合同 | 防止改坏项目身份 | `advanced_label_config`/frozen schema | 高级标签测试 |
| 母模型/版本权重身份可验证 | 防止错权重/错顺序 | mother_model_assets、ModelArtifactRepository | 母模型/版本测试 |
| 禁止静默检测头重排 | 防止类别语义错位 | `_apply_advanced_label_config`、create gate | 80→3/同类别测试 |
| SEL 冻结/不可变引用 | 防止素材选择漂移 | selection reference/freeze | 选择冻结测试 |
| 任务幂等/并发/权限/资源隔离 | 防止双任务/越权 | TaskRepository、FileLock、admission | recovery/route 测试 |
| 新畅联/版本/OSS 一致性 | 防止发布错版本 | external publish owner | 发布合同测试（隔离） |
| 数值验证不得静默降级 | 防止未验证 BMODEL | sophon_runtime/deployment_worker | Sophon 测试 |
| SQLite 权威、PostgreSQL 投影 | 防止双写 | algorithm repository/store | SQL store 测试 |
| 外部同步不得篡改已确认本地生产来源 | 防止来源污染影响转换/继承/发布 | `model_provenance`、external sync | sync 1 + external 170 |
| 模型来源/发布关系/安全资格/文件可用性分离 | 防止复用或发布状态冒充安全资格 | `model_provenance`、conversion | provenance/conversion 45 |

## 8. 当前状态（截至 2026-12-08）

- 代码 HEAD：`f2d6bc17da2dc97711cc70df543f2df8393bbd99`，已推送远端。
- 代码提交链：`04bc5694`（高级标签身份/继承/母模型合同）、`97befd27`（高级标签 UI 收口）。
- CI：`92162f8a` 已触发但未完成；当前 `CI_PENDING`。
- 前序 `bae8f813` CI：50 SUCCESS / 1 FAILURE / 1 SKIPPED；唯一失败为 `training-draft-direct-write.test.mjs` 静态相邻字段断言，已由 `97befd27` 修复。独立评测 NameError 已由 `fa77325d` 修复；`test_evaluation_selection_bridge.py` 54 passed，真实评测浏览器 1 passed，新畅联 stale 用例 3 次重复 passed。
- 生产：未部署。A800、BM1688、真实新畅联、OSS/NAS、生产数据库未操作。
- 代码/测试/生产状态必须分列；本文件不把隔离测试当生产验收。

## 9. 验收矩阵（摘要）

| 需求 | 代码 | 定向测试 | CI | 生产 |
|---|---|---|---|---|
| 高级标签配置（class_id/顺序/output_name） | IMPLEMENTED | 13 后端 + 5 metadata + 4 browser + 93 frontend | CI_PENDING | PRODUCTION_PENDING |
| 母模型映射/80→3 | IMPLEMENTED | HTTP→PREPARE 3 passed | CI_PENDING | A800_PENDING |
| 已有版本 output_name 继承 | IMPLEMENTED | version HTTP/PREPARE + preview tests | CI_PENDING | A800_PENDING |
| 训练创建恢复 | IMPLEMENTED | 8 HTTP security tests | CI_PENDING | A800_PENDING |
| Sophon 数值 fail-closed | IMPLEMENTED | 63 passed, 2 skipped | CI_PENDING | BM1688_PENDING |
| 转换/评测标签身份 | IMPLEMENTED | metadata/manifest/evaluation unit | CI_PENDING | 转换/发布待验 |

完整历史验收矩阵见 `FINAL_PRODUCT_ACCEPTANCE_MATRIX.md`。

## 10. 生产部署/现场验收清单

部署前：

1. 确认 CI 对准确 SHA 通过；不把旧 SHA 绿灯外推。
2. 备份生产数据库/配置；只读核对，不执行迁移。
3. 检查 Worker/Agent/GPU/Scheduler 健康、磁盘、SDK 路径。
4. 确认新畅联/OSS 凭据只来自环境，不写入文档/仓库。

部署后（需单独授权）：

1. 真实烟火母模型迁移训练；核对 PT names/class_id/SHA。
2. 高级标签配置训练与续训；核对 YAML names、YOLO class_id、评测映射、版本/转换标签。
3. 已删除训练任务恢复：GET/release 真实状态、tombstone、PREPARE/admission。
4. 创建任务持续转圈/耗时：A800 分段测量，不以浏览器等待时间代替。
5. BM1688：真实 tqdm/numpy/npz_tool、数值比较、BMODEL、板端推理。
6. 新畅联发布：标签映射、OSS 对象、版本一致性。
7. Worker/Agent/GPU 资源与取消/恢复。

## 11. 下一步

1. 等待 `97befd27` CI；仅失败项按真实 Job 修复。
2. A800 现场验证高级标签配置、恢复、母模型迁移和创建性能。
3. BM1688 真实转换/数值/板端验证。
4. 新畅联/OSS 发布验收。
5. 不重新开发已验收专项；新会话先读本文件、handoff、验收矩阵，再按需读专项。


### 模型来源补充验收（2026-12-08）

- `tests/unit/test_model_provenance.py`：来源证据、审计/修复幂等、污染来源下本地转换源可用。
- `tests/unit/test_model_provenance_sync.py`：本地正式来源经新畅联历史同步及重复同步仍为 local_training。
- `tests/unit/test_external_algorithm_platform.py`：170 passed（含本地发布资产复用）。
- `tests/api/test_conversion_portable_contract.py` + `test_conversion_pretrained_source_api.py`：45 passed（含来源/资格/阻断）。
- `npx vue-tsc --noEmit`：通过。
- 生产 dry-run/repair、真实新畅联、A800、BM1688 未执行。


### 模型来源证据补修（2026-12-08）

- 正式训练版本提交写入 `model_origin=local_training` 及 `model_origin_evidence`（项目、算法、任务、Snapshot、产物 SHA/大小、血缘存在性）；本地 Worker 与远程 Agent 共用。
- 可信本地来源必须有正式任务/Snapshot/产物证据；裸 `model_origin`、非空 Snapshot 或任意 lineage 不再单独授权。
- 历史审计修复要求成功 TRAINING 任务、非空算法归属、版本/任务/Snapshot/血缘候选证据；锁内复核并用 CAS 期望来源写入；JSONL 含操作人、证据摘要及 pending/repaired/failed。
- 重复同步的 ID duplicated patch 也经过本地来源保护和 delivery fence。
- 本地复用校验实际 SHA256（同大小不同内容拒绝），不授予外部 PT 资格。
- 发布状态读取 ExternalPublicationRepository（PUBLISHED/发布中/部分/失败/待核验），不再按 `external_version_id` 推断。
- Legacy 新建转换弹窗显示来源/发布/完整性/资格，并阻断被正式目录标记不可转换的源；芯片显示真实名称，后端 ID 不变。


### 审计归档身份补修（2026-12-08）

- 正式训练归档在版本 attach 后把 `version_id` 与 `model_origin_evidence` 写回 `result.json`。
- 审计 `_task_evidence()` 核对成功任务 result 的 `version_id`、Snapshot、归档 artifact SHA/大小；若当前文件存在，再核对实际大小与流式 SHA。result/归档证据缺失或与版本不一致不得修复；同一任务绑定多个版本按冲突处理。
- 修复写入完整 `model_origin_evidence`，CAS 期望 origin/snapshot/training task 字段；修复后转换与来源 Owner 可直接消费。
- 文件丢失保留来源身份，文件使用资格单独阻断；未知/冲突来源不走本地转换资格。


### 转换本地摘要及真实审计补修（2026-12-08）

- 本地转换源消耗正式归档 SHA/大小（`model_origin_evidence`、`model_sha256`/size、`verified_models`）；解析和冻结均校验实际文件大小/流式 SHA，同大小换内容拒绝。
- 显式 local_training 但缺归档身份的版本 fail-closed；无新来源字段的历史本地行保留历史路径但不标记已验证。
- 发布状态先查 `ExternalPublicationRepository`，即便尚无 `external_version_id`，也能显示发布中/失败/已发布；外部导入无本平台记录显示未发布。
- 旧版历史无 `model_origin_evidence` 时，审计只在 task/job、Snapshot、lineage、归档 SHA/大小全部一致时恢复；修复写完整来源证据。
- CAS 只使用版本实际持久化字段（`job_id` 或 `training_job_id`），已用真实 SQLite Repository 验证；新增真实 HTTP/Repository 审计修复后转换目录消费测试。


### 来源证据与版本内部一致性（2026-12-08 最终补修）

- `has_local_training_evidence()` 现在核对 evidence.task_id、version.task_id/job_id、evidence.snapshot_id、version.snapshot_id、evidence.artifact_sha256 与 version.model_sha256、evidence.artifact_size_bytes 与 version.model_size_bytes/size_bytes。
- 仅 source 字符串/格式正确但内嵌身份与版本不一致时不认定可信本地来源。
- 最终代码 SHA `f2d6bc17`；组合回归仍未完成，见验收矩阵 PROV-08。


### 正式业务组合回归（2026-12-08，`190ae408`）

- **单一正式组合测试**：`tests/api/test_formal_business_combined_regression.py::test_formal_combined_business_regression`。同一 Project/算法/版本：正式训练任务与结果（只模拟 GPU 计算）→ `TrainingHandler.recover()` 正式归档 → 算法 Repository 版本提交（`model_origin_evidence`）→ 正式 ModelArtifact 归档 → 模拟新畅联发布（仅模拟外部 HTTP）→ 正式 Publication Repository → 两次正式历史同步 → 本地来源与高级标签合同保持 → 正式转换 HTTP 创建 → 冻结转换源 SHA/大小等于所选原始训练归档产物（且不等于 last.pt 摘要）。
- **原始产物身份**：`ConversionManagementService._local_archive_identity()` 通过 `model_provenance.selected_source_path()` / `archive_row_for_source()` 按实际选中的原始产物（stored_path→best_path→last_path）绑定 SHA/大小；`verified_models` 中 best/last 摘要不同也不再取首行；证据摘要与所选产物不一致返回 `MODEL_SOURCE_EVIDENCE_CONFLICT`。
- **历史一致性**：无任何归档摘要的历史本地行在来源目录与正式创建使用同一判断（不再出现目录可转换、创建时与空字符串比较失败）；显式 `local_training` 但缺归档身份仍 fail-closed。
- **历史修复**：审计历史分支取所选产物摘要；任务键覆盖 `training_job_id/task_id/job_id`；修复在投递锁内复核同一任务的唯一版本归属与证据未变化；证据缺失/冲突/变化一律不写入；重复修复幂等。
- **标签合同**：转换 `label_binding` 以 canonical `label_schema[].code` 对 canonical code、以 model output name 对 `label_codes` 校验，已验高级标签合同不再被误判 conflict。
- **发布状态**：Publication Repository 读取成功但无记录时，真正外部导入显示“外部导入”，本平台训练显示“未发布”，读取失败才“状态待核验”；发布中/部分/失败/已发布判断不变。
- **负向证据**：同大小换内容拒绝、外部 PT 未取得安全资格阻断、未知来源不能伪装可信本地来源、任务/版本不匹配不修复、同任务多版本不误修、锁内证据变化不写入、重复修复幂等、跨项目/跨算法隔离。SQLite 使用真实 Repository；PostgreSQL 走现有正式集成测试路径（GitHub-hosted CI）。
- **验证边界**：以上为 `LOCALLY_VERIFIED`；`190ae408` 为 `CI_PENDING`。真实 A800、BM1688、真实新畅联/OSS、生产历史来源修复均未执行（`UAT_NOT_VERIFIED` / `PRODUCTION_PENDING`）。


### 历史兼容边界定向核查（2026-12-08，`8f9ccab5`）

- **真正旧版本历史修复**：`test_historical_origin_repair_uses_the_real_archived_artifact` 现按旧系统真实形态模拟：版本无 `model_origin_evidence`，`result.json` 无 `model_origin_evidence` 与本次新增 `version_id`，保留正式训练结果、`verified_models`、`best_model_ref`/`last_model_ref`、Snapshot、`training_lineage` 与 canonical ModelArtifact 行；并把版本自身归档行顺序反转，证明修复不依赖版本自身声明。
- **身份来源**：审计/修复 `_formal_result_artifact()` 从正式训练结果的归档行（结合 `best_model_ref`/`last_model_ref` 与所选路径）确定目标版本与所选原始产物 SHA/大小，再与版本自身记录交叉核对；版本摘要与正式结果冲突、正式结果无归档行、无法对应所选产物分别判为 `conflict`/`insufficient`/`conflict`，一律不写入。修复后仍核对实际文件大小与流式 SHA。
- **未知来源兼容资格**：仅“有文件、无来源、无归档证据”的版本不再进入兼容转换分支；`has_formal_archive_binding()` 要求任务、Snapshot、血缘、`artifact_verified` 与所选归档行同时成立。目录与正式创建统一返回 `MODEL_SOURCE_EVIDENCE_MISSING`（文件本身有问题时仍先返回原文件错误码）；仍具备正式归档绑定的合法历史本地版本保留兼容转换能力，且不会被标记为已验证来源；外部 PT 安全资格路径不变。
- **验证**：新 CI step 23 passed（组合模块 13、审计 HTTP、来源 API、旧外部 PT 单测）；provenance/退役单测 70 passed；external platform 170；external publish 211；portable contract 36；rollback 13；conversion API 组 57。`8f9ccab5` 为 `CI_PENDING`；生产历史修复、A800、真实新畅联/OSS 未执行。


### 来源资格与文件摘要完整性分离（2026-12-08，`089fbdab`）

- **问题**：`_resolve_version_source()` 仅在缺少 `expected_sha`/`expected_size` 时才进入历史资格判断，因此“未知来源但自带正确 SHA/大小”的版本可能跳过 `_legacy_local_qualification()` 而取得本地转换资格。
- **修复**：新增 `_conversion_source_qualified()` = `has_local_training_evidence()`（版本自身绑定正式归档证据）或 `has_formal_archive_binding()`（任务、Snapshot、血缘、`artifact_verified`、所选归档行）。来源资格与文件摘要完整性成为两个独立判断：摘要正确但来源未证明 → `MODEL_SOURCE_UNPROVEN`，目录/预检与正式创建同一判断；文件自身问题（缺失、空、目录、后缀）仍先返回原错误码。
- **边界保持**：真正外部 PT 仍只走 `external_pretrained_qualification`；具备正式归档绑定的合法历史本地版本保留兼容转换且不会成为已验证来源。
- **测试**：新增真实 HTTP 负向用例——未知来源、文件 SHA/大小完全正确、无可信训练归档证据 → 目录 blocked `MODEL_SOURCE_UNPROVEN`、正式创建 409 且不产生转换 job；单测覆盖同一规则与“补齐归档绑定后可用”。原同大小换内容拒绝用例补上版本任务/Snapshot 证据，发布状态用例的本地版本补上真实归档绑定。
- **验证**：新 CI step 24 passed（连续两次）；conversion/provenance 单测 147；external platform 170；external publish 211；portable/rollback/idempotency 55；dynamic catalog 35（本机 spawn 专测除外，由 Linux CI 覆盖）；组合回归与合法历史兼容用例仍通过。`089fbdab` 为 `CI_PENDING`；生产、A800、真实新畅联/OSS 未执行。
