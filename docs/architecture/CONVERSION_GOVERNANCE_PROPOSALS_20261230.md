# 转换治理专项｜第一批实施与后续待审定方案（2026-12-30）

> 状态：任务 A（Sophon 输出映射与错误归类）已实施并完成本地定向验证；任务 B（寒武纪容器受控执行）已按后续登记/执行/清理/权限与双授权链路合同部分落地（见 AI_DEVELOPMENT_HANDOFF），但真实镜像/SDK/Linux 权限与板端未验；任务 C 的质量候选登记与单权重外发仍需批准，**未实施**。不改变 TaskRepository/Scheduler/Node Agent/Supervisor 安全核心、数据库 Schema、部署空闲门禁、VERSION 或受保护文档。
>
> 2026-12-30 补：算能人工续转已改为绑定 `content_identity`（NPZ 张量键/Shape/dtype/实际字节，MLIR/报告精确内容）并按真实内容匹配；旧仅忽略归档字节的匹配已被取代。服务端列表行与 Vue/Legacy 行操作栏只把服务端明确 `available` 的确认入口接到既有详情确认流程；A3/A4 仍按下列待批准最小差异处理，未改变正式准入/API/状态机。
>
> 2026-12-31 补：首次确认前已强制原失败必要证据存在/可读/内容复核通过，列表与详情仅做零解压 metadata/stat 提示；已受理决策在证据离线时仍可按项目/决策/请求身份只读回查既有任务，未知 creating 不重提写操作。A3 候选合法登记与 A4 单权重风险外发仍未批准、未实施。

## 2026-12-30 待批准实施项（算能候选登记与单权重外发）

- **A3 合法候选登记最小差异**：当前 `SOPHON_QUALITY_EXCEPTION_CANDIDATE` 走 job `failed`，`ModelArtifactService` 仅把 `SUCCESSFUL_CONVERSION_STATUSES` 的 job 输出纳入登记，`refresh_conversion_artifact_registration` 不为失败任务登记。批准后拟新增独立 job/投影状态 `quality_candidate`（不得加入 `SUCCESSFUL_CONVERSION_STATUSES`），由 Worker 校验候选 BModel 实际字节/来源/芯片/输出合同/部署结构并复制到既有 `artifacts/` 与 manifest，`conversion_tasks` 通过既有 `ModelArtifactService/ModelArtifactRepository` 以 `candidate_only=true`、`formal_activation_eligible=false` 登记；需要同步转换历史状态筛选、资产列表/下载、交付质量投影、版本退休引用及外发发现（候选不得自动发布/正式启用）。不改数据库 Schema；回退时停止新登记并保留既有候选行审计，不自动删除文件或历史。
- **A4 单权重风险发送最小差异**：现有 `external_algorithm_publish` 以整版本/发布计划为单位，尚无单产物确认发送 API。批准后拟新增动作 `external_publish_single_weight` 的不可变确认记录与显式 API/权限：绑定 project/version/artifact_id/sha256/chip/target mapping/request_id，复用现有 publisher 幂等、未知回执按原 ID 读回，不改变数值/正式启用/硬件状态；损坏、身份冲突、缺可靠输出合同/芯片映射一律拒绝。失败/回滚边界：远端写前 intent 落盘，UNKNOWN 只读回查不自动重发，回滚只停新入口/保留历史记录，不删除远端权重或本地证据；涉及正式外发准入/权限/API，等待指挥官批准后实施并用隔离端点验收。

## A. 任务 A：Sophon 输出映射与错误归类（已实施）

### A.1 现场错误定位与边界

- 现场错误：`算能 TPU IR 阶段最终输出数值证据未通过：BMODEL 最终输出缺失、歧义或别名冲突：output0`。
- 按调用链定位：
  1. `build_sophon()` 先执行 `model_transform`，随后用 `validate_final_output_archive(reference_output, source_contract, allow_additional=True)` 校验 TOP 参考输出；该阶段通过后才会进入 `model_deploy`。
  2. `model_deploy` 成功退出后执行 `inspect_sophon_model`（BMODEL 结构/芯片检查）；随后 split 模式校验 `tpu_output` 并调用 `compare_sophon_outputs(onnx, tpu_output, reference_output, ...)`，失败才抛出 `SOPHON_TPU_IR_NUMERIC_FAILED`。
  3. 生产错误代码与文案位于该 TPU IR 阶段，因此从代码路径可确认不是 TOP 参考校验阶段，也不是后续 `model_runner` 的 BMODEL 模拟输出阶段；问题落在 `name_<chip>_<precision>_tpu_outputs.npz` 的最终输出归属/键名映射（或左右映射不一致）。
- 未能确认：现场 TPU NPZ 实际键、ONNX 输出清单、Shape/dtype、编译器映射、BMODEL inspect 回执与文件身份。没有现场材料时不重跑真实转换、不伪造 output0 特例，根因（缺失 / 多别名竞争 / 映射不一致）记为 `未核实`。
- 可确认的产物状态：该阶段已生成 BMODEL 且完成 `model_tool --info` 结构检查，但 `build_sophon()` 在 TPU 输出失败时不会写出 `sophon_candidate.json`，不会登记可续验 BMODEL；`sophon_onnx_checkpoint.json` 在 PT→ONNX 后按 attempt 冻结，若正式失败回执包含匹配的 ONNX 检查点可优先发起 ONNX 续转复验，残留 BMODEL/输出归档无正式回执不得直接续验。

### A.2 统一映射契约（`platform_core/deployment/sophon_numeric.py`）

- 核心入口：`resolve_final_output_mapping()`（`bind_final_outputs()` 复用其输出）；`validate_final_output_archive()` 先读取 NPZ 成员头元数据再严格绑定；`compare_sophon_outputs()` 两侧分别校验并要求实际映射一致。
- 解析优先级：
  1. **可信编译器映射**（`schema=sophon-output-mapping-v1`、非空 `source`、逐输出 `physical_id`/`final`/`representations`）：只在显式提供且成员/角色/Shape/dtype 与归档一致时采用；必须显式声明量化/反量化/最终表示，保留到映射证据及候选/验证回执；同一 `physical_id` 复用给两个不同输出、同一成员复用、最终成员缺失或与精确名称冲突均拒绝。
  2. **精确名称**：无编译器映射时优先绑定源 ONNX 原名；其他未绑定别名仍作为额外输出，需要 `allow_additional` 显式允许。
  3. **唯一 SDK 别名**：无精确名且 `name/_f32/_Concat/_Concat_f32` 唯一命中时绑定并记录 `selection=sdk_alias`。
  4. **单输出独立确认**：仅当合同为单输出、调用方确认结构/布局/类型/语义独立确认、且多个候选中恰好一个满足源合同 Shape+dtype 时唯一绑定，其余候选记录为 `rejected_candidates`（量化/反量化证据保留）；多个候选同形同 dtype 仍拒绝，绝不以数组相等或同 Shape 去重。
  5. 多输出强制一对一映射；拒绝缺失、竞争匹配、别名跨输出冲突、一张量复用为两个不同输出、未授权额外成员。
- 结构化异常与分类：
  - `FinalOutputBindingError`（输出归属失败）
  - `FinalOutputStructureError`（归档缺失/空/损坏/重复成员/Shape/dtype/非有限/结构不符）
  - `NumericEvidenceError`（比较报告缺失/不完整/身份变化/证据不一致）
  - `NumericToleranceError`（完成绑定与官方比较后数值超差）
- 错误归类（`deployment_worker.py:sophon_numeric_failure`，保持旧数值错误码仅用于已比较后的数值超差）：
  - `SOPHON_OUTPUT_BINDING_FAILED`：输出归属失败，消息含阶段、期望名、实际候选名及 Shape/dtype、歧义原因、候选文件状态；`solution` 提示正式 ONNX 检查点续转复验及残留 BMODEL 不得直接续验。
  - `SOPHON_OUTPUT_STRUCTURE_FAILED`：结构校验失败，含期望/实际 Shape、dtype、是否非空/全有限与成员状态。
  - `SOPHON_NUMERIC_EVIDENCE_FAILED`：报告缺失/不完整/命令失败无证据/身份变化。
  - `SOPHON_TRANSFORM_NUMERIC_FAILED` / `SOPHON_TPU_IR_NUMERIC_FAILED` / `SOPHON_BMODEL_NUMERIC_FAILED`：绑定与报告完整、已完成官方比较后的数值超差（保留未通过输出名与容差）。
  - TOP 参考、TPU IR、BModel 模拟、续验均使用同一分类器；`split_simulation` 与 `sophon_candidate.json` 新增 `output_mappings` 证据（顶层参考/TPU/比较/BMODE 模拟），缺失时自动省略空项。
- 关键代码位置：
  - `platform_core/deployment/sophon_numeric.py`：异常类、`_archive_metadata`、`_normalize_compiler_mapping`、`resolve_final_output_mapping`、`bind_final_outputs`、`validate_final_output_archive`、`compare_sophon_outputs`
  - `deployment_worker.py`：`sophon_numeric_failure`、`compare_sophon_simulation`、`resume_sophon_bmodel`、`build_sophon`
  - 未改 `sophon_checkpoint.py` 的身份/freeze/restore 合同，复用既有正式回执与检查点校验。

### A.3 验证与边界

- 新增 `tests/unit/test_sophon_output_mapping.py`：精确名、独立别名、同张量多名缺映射拒绝、可信编译器映射去重并保留量化/反量化证据、单输出独立确认、真正缺失（期望名/候选/Shape）、多输出合法/歧义/物理输出复用/别名碰撞、绑定后数值超差与报告证据缺失/结构失败分类、worker 错误消息/阶段/Shape/复验提示、BMODEL 检查点身份冲突。
- 更新既有回归的错误码断言以匹配新分类（输出归属/结构/证据/数值分离）；保留全部数值容差、官方报告完整性、输入/ONNX/检查点身份与 FP16/FP32 隔离断言。
- 定向结果：`tests/unit/test_sophon_output_mapping.py` + `test_sophon_numeric_integrity.py` + `test_sophon_artifact_retention.py` + `test_sophon_numeric_low_probability.py` + `test_sophon_supplemental.py` + `test_sophon_conversion.py` + `test_conversion_tasks.py`：**228 passed, 2 skipped**（Windows 本地隔离夹具；无真实 SDK/板端/现场材料，`HARDWARE_PENDING`/现场根因未核实）。

## B. 任务 B：寒武纪 MagicMind 固定镜像受控执行（待审定，未实施）

### B.1 现有调用链与缺口（只读）

- 现有 `platform_core/cambricon_runtime.py` 仅通过 `MC_MAGICMIND_PYTHON` 的绝对解释器路径执行：
  - `probe_toolchain()` → `sdk_command(python, "probe")` → 子进程 `_sdk_main()` 读取 `magicmind` 1.14.2、`profile=magicmind-mlu370-s4-fp16-v1`、指纹（含 version/profile/hostname/解释器与 SDK 文件 stat）。
  - `probe_local_resource()` 通过既有 `conversion_resource_probes.py` 写入资源 `cambricon_probe/status/targets/supported_chips/supported_precisions/chip_capabilities/version`。
  - `verify_probe()` 在 `preflight_vendor_tool()` 中校验保存证据并实时复核 `live.fingerprint == saved.fingerprint`。
  - `compile_model()` 使用 `prepare_compiler_input()` 做 ONNX BASIC CPU 等价验证，再进程调用 `build` 与 `inspect`，要求两者回执 fingerprint 与检测一致及产物 SHA 不变。
  - `conversion_environment_discovery.py::_configured_container_candidates()` 已支持 `MC_CONVERSION_CONTAINER_MANIFEST` 轻量静态清单（id/name/image/python_version），但只读静态、`selectable=false`，不调用 Docker/不执行 SDK。
- 现场报告（用户给定，未连接现场核验）：MagicMind 1.14.2 位于固定镜像内，平台账户无法访问独立 daemon；现有 native_python 路径依赖的宿主解释器/目录环境不满足该现场。需要保留 native_python 路径并新增受控容器执行身份。

### B.2 建议的最小执行边界（需批准后实施）

1. **管理员配置（不在 Web/API 暴露宿主路径或密钥）**
   - 保留 `MC_MAGICMIND_PYTHON` 原生路径行为不变。
   - 新增独立管理员配置（固定绝对 JSON，权限仅管理员/服务账户可读）`MC_MAGICMIND_CONTAINER_PROFILE`，字段至少：
     - `schema: magicmind-container-profile-v1`
     - `id`（稳定 profile id）
     - `image` 与 `image_digest`（必须 `sha256:` 不可变摘要；禁止仅 tag）
     - `container_python` 绝对路径与期望 `python_version`
     - `sdk_version: "1.14.2"`、`board: "mlu370-s4"`、`arch: "mtp_372"`、`precision: "fp16"`
     - `runner_socket`（或管理员指定受控 runner 客户端/端点）
     - 明确资源上限与超时（CPU/内存/PID/磁盘/默认超时上限）
     - 如现场确需设备访问，单独声明最小设备映射/权限；默认无 `--privileged`、无宿主 Docker Socket、无任意挂载、无网络。
   - 与 `MC_CONVERSION_CONTAINER_MANIFEST` 的现有静态发现兼容：若同时配置，静态清单仍只读展示，只有本 profile 能驱动寒武纪检测/执行；两者冲突失败关闭（不静默选择）。
2. **受控 Runner（独立最小权限服务）**
   - 管理员部署独立 systemd 服务/最小权限进程，唯一持有受控执行所需能力；平台 Web/Worker 账户只通过受限 Unix socket/固定客户端调用，不加入 docker 组、不获得 sudo、不暴露 Docker Socket。
   - Runner 仅接受固定动作 `probe | build | inspect` 与白名单 args（模型/输出相对路径、job/task/attempt/request_id、profile id），拒绝任意 shell/镜像/挂载/端口/环境变量。
   - 每次调用由 runner 使用固定镜像摘要构造容器：非 root 用户、`--cap-drop=ALL`、`no-new-privileges`、只读根/必要 tmpfs、无宿主 socket/无平台密钥/无任意挂载；仅挂载/复制本次 task/attempt 的固定工作目录（解析后位于配置根，拒绝符号链接/路径穿越），输入只读、输出专用子目录；`probe` 在无工作目录挂载下运行固定 SDK 探针；超时/取消按本次调用身份销毁容器并返回明确状态。
   - 可审计事件：时间、请求 ID、动作、profile id、镜像摘要、task/job/attempt、输入/输出摘要、退出码/超时/取消、资源峰值；不记录凭据、宿主路径或镜像私密内容。输出回执 `__MC_MAGICMIND__=` 由固定脚本校验。
3. **统一运行身份**
   - `execution_identity_digest` = 规范化哈希（image_digest + container_python/version + MagicMind 1.14.2 + SDK 包/工具证据 + board/arch/profile + runner 协议版本 + 允许的设备策略）。
   - 检测、编译、反序列化（inspect）回执携带同一 identity；`probe_toolchain/verify_probe/compile_model` 任一步骤要求保存的 probe identity 与 live 一致，否则证据失效并拒绝编译；已有 native_python 路径保持原指纹语义。
   - 资源检测/转换资源展示只返回 profile id/digest 的受控摘要与 SDK/芯片证据，不向无权限 API 暴露宿主目录或镜像私有信息。
4. **回滚与兼容**
   - 启用容器 profile 前保留原 `MC_MAGICMIND_PYTHON` 配置可立即回退；回退后旧 probe 证据因 identity 变化视为待重检，不自动当作有效。
   - 失败关闭：runner 不可用/socket 权限/镜像 digest 不符/超时/取消/任何 identity 变化都不创建转换产物，不将离线编译成功称为板端通过。
   - 不安装/升级 Docker、不拉取或删除约 14GB 镜像、不修改生产权限/服务/部署；真实镜像、MLU370-S4、MagicMind 1.14.2 实机仍 `HARDWARE_PENDING`。隔离测试只能证明平台合同。

### B.3 待批准决定

- 是否批准上述新增管理员 profile、独立受控 runner 服务/协议、资源字段和失败关闭边界；
- 现场设备访问是否必需（若必需请由管理员给出固定设备映射，不采用 privileged/宿主 socket）；
- 是否接受“仅 `probe/build/inspect` 固定动作 + 单类 YOLO11s 640 FP16 首版合同”，多类/输入尺寸/精度扩展另案。

## C. 任务 C：质量异常用户决策规则（最小状态与数据合同，待审定，未实施）

### C.1 现状审计（只读）

- `platform_core/model_artifacts.py::delivery_artifact_quality_preflight()` 当前是二分结果：`formal_activation_eligible` 仅在身份/字节/清单/数值证据/runtime 全通过时 true，否则 `UNVERIFIED_ATTACHMENT`；`attachment_delivery_allowed` 仍允许合法附件归档下载；`hardware_acceptance` 独立保持 `NOT_VERIFIED`/`VERIFIED`。
- `platform_core/deployment/numeric_consistency.py::assert_delivery_quality_eligibility()` 严格校验数值证据；`conversion_management_service.py` 对转换详情/版本交付只做只读投影。
- 外部发布由 `external_algorithm_publish.py` + `external_publish_request.py`（配置 `mode=external` 的自动发布请求）拥有；权重发布有持久幂等/读回确认/未知恢复；当前没有“仅质量对照失败时人工确认继续编译/继续风险外发”的统一策略状态机。
- `deployment/conversion_tasks.py` 用既有 `TaskStatus`（含 `AWAITING_CONFIRMATION`、`BLOCKED_BY_ENVIRONMENT`、`BLOCKED_BY_HARDWARE`、`FAILED`、`CANCELLED`）与 TaskRuntime `lease/fencing/attempt`；Worker 结束时释放 lease/资源持锁；`tools/production_upgrade.py::require_idle_tasks` 将非终态任务和未释放 `execution_resource_holds`/活跃 Agent 作为升级/回滚空闲阻断，`AWAITING_CONFIRMATION` 当前不是 terminal。修改该门禁/状态机/表结构需单独确认。
- 真正的失败类别目前主要靠 `ConversionError.code/message/solution` 字符串与 job 状态，尚无统一的质量异常决策合同。

### C.2 最小数据合同（建议新增可追加 JSON，不改 DB Schema）

```text
quality_exception_record (immutable, content-addressed)
  schema: "conversion-quality-exception-v1"
  project_id, algorithm_id, version_id, conversion_job_id, task_id, attempt
  stage, product/artifact_id, target, chip, precision
  category: "output_binding" | "output_structure" | "numeric_evidence" |
            "numeric_tolerance" | "sdk_precondition" | "identity_conflict" |
            "artifact_integrity" | "hardware_or_semantic_unconfirmed"
  original_error_code, original_message, evidence_ref, evidence_digest
  preserved_failure: true
  policy: "MANUAL_CONFIRM" | "RECORD_ANOMALY_CONTINUE" | "STRICT_VERIFY"
  allowed_actions: ["continue_compile","archive_download","external_publish"]
  created_at, actor
```

- 原失败记录永不被确认覆盖；确认记录单独追加：
```text
quality_decision_record (content-addressed + idempotency key)
  decision_id = sha256(project, algorithm, version, job, attempt, exception_digest, action, policy, actor?)
  scope: exact action ("continue_compile" | "external_publish_single_weight")
  checkpoint_ref + checkpoint_digest + identity (仅 continue_compile/resume)
  confirmation_by/at/reason + risk_acknowledgement_digest
  external binding (仅 external_publish): artifact_id, file_path?（内部）, file_sha256,
    size_bytes, target_chip, target_mapping, project_id, algorithm_id, version_id
  request_id, status: ACCEPTED|REUSED|UNKNOWN_PENDING, readback_ref
```

### C.3 策略语义

- 公共框架统一枚举，默认 `MANUAL_CONFIRM`：
  - `STRICT_VERIFY`：任何质量对照失败即失败，不允许覆盖；仍需保留结构化 failure record。
  - `MANUAL_CONFIRM`（默认）：仅 `numeric_tolerance`（“质量对照失败”）且已有真实记录异常、产物/证据可读、无身份/结构/缺失/芯片冲突时，允许用户对指定动作显式确认；其他类别直接 fail-closed。确认不放宽校验，不把失败改写为通过。
  - `RECORD_ANOMALY_CONTINUE`：仅对预声明可接受的质量对照失败类别，任务记录异常后继续后续阶段；仍保留原失败与异常标记，不自动获得正式启用、硬件通过或外发许可。
- 按动作分离：
  - `continue_compile`：仅在 SDK 前置条件满足、正式检查点身份可靠且类别仅为允许的质量对照失败时可用；`MANUAL_CONFIRM` 需用户确认，`STRICT_VERIFY` 禁止；`RECORD_ANOMALY_CONTINUE` 可继续但持续标记异常。
  - `archive_download`：合法已生成产物按现有实际资格归档下载（存在、摘要/身份无冲突）；不要求风险外发确认，不属于正式交付准入。
  - `external_publish`：永远需要独立的单权重风险确认（即使策略为 RECORD_ANOMALY_CONTINUE 也不自动发送；禁止批量/自动发送）；确认必须绑定项目/版本/目标芯片/artifact_id/实际文件 SHA256/目标映射；文件缺失/损坏、身份冲突、芯片不匹配、必要部署输出缺失或语义无法独立确认时直接拒绝；保留幂等 request_id 与未知回执按原请求只读回查，不自动重发。

### C.4 暂停/恢复/重启与安全边界合同（待确认实施）

- **暂停释放**：进入等待用户决定时，Worker 必须在确认结果落盘后结束当前执行租约并释放计算/GPU/执行资源 hold（不保持占位 Worker）；任务进入明确的等待状态，不占用部署空闲门禁之外的执行资源。是否允许 `WAITING_DECISION`/`AWAITING_CONFIRMATION` 作为升级门禁可接受状态、以及门禁字段变更方式 **需单独确认**；在批准前不修改 `require_idle_tasks`、TaskRepository 状态机、DB Schema 或 `execution_resource_holds` 语义，仅记录合同。
- **有效检查点恢复**：只能从正式回执绑定且 identity/源/参数/SDK/摘要匹配的检查点恢复；残留文件、缺少正式回执、身份/摘要不符、文件被篡改或跨项目/版本/芯片一律拒绝；“继续编译”创建新任务/新 attempt 时携带冻结检查点引用与异常记录，不复活原失败 attempt；原任务保留失败终态。
- **重启后的等待恢复**：等待决定记录持久化（可追加 JSON 或既有任务结果引用，不先改表）；Worker/服务重启后只按原 decision_id/request_id 幂等读取等待状态，不自动确认、不自动重发写操作；重复确认返回同一结果/同一任务回执；取消等待按既有取消语义落终态并释放资源。
- **幂等与审计**：确认、继续编译、外发都要求稳定 request_id/decision_key；重复提交同 key 返回原回执；响应丢失只按原身份只读查询；所有确认记录包含操作者/时间/范围/原失败证据摘要与风险声明，不可变并随任务历史保留。
- **审批边界**：以下实施前需单独明确确认，不在本提案中改动：
  1. Task 安全核心（TaskRepository/Scheduler/Node Agent/Supervisor/Worker lease/fencing/attempt/状态机）修改；
  2. 任何数据库 Schema/迁移；
  3. 部署空闲门禁（`tools/production_upgrade.py`、`task_store_readiness` 等）对等待状态/持锁的语义；
  4. 对外发布/正式启用准入、权限与自动发送开关；
  5. 真实硬件/板端、真实转换或生产数据操作。

### C.5 首批可实施范围建议（批准后）

- 先落地纯函数合同与只读投影（不改 Task 核心/DB/门禁）：枚举与记录 schema、质量异常分类、动作资格矩阵、外部发布单权重确认的幂等 key 和绑定校验；用隔离夹具覆盖默认 MANUAL_CONFIRM、三策略、暂停资源释放合同（由既有 Worker 测试夹具验证 lease 释放点）、有效/无效检查点、重复确认/未知回执回查、缺失/损坏/芯片不匹配/语义未确认禁止外发。任何 Task/DB/门禁接线需在上述单独确认后进行。
