# Sophon BM1688 产物保留与恢复分支决策（2026-12-24，42.24.614）

> 状态：源码审计与隔离验证已完成；R2/R3 正式执行入口、依赖清单扩展、任务安全核心/公共 API 变更均未启用，等待独立审查。无真实 SDK、转换或硬件验证。

## 1. 源码审计结论

审计对象仅为隔离副本 `artifacts/test-runs/20261224-v4-sophon-retention/upstream-v1.30.2/` 中提供的 TPU-MLIR v1.30.2 三个文件；它们不证明现场加载的 SDK 版本或来源。

- `model_deploy.py` 主入口在正常退出时仅在非 debug 模式调用 `tool.cleanup()`；`cleanup()` 进入 `auto_remove.file_clean()`。
- `file_clean()` 遍历注册的 `file_mark`；对 `.mlir` 还会用 `MlirParser.module_weight_file` 删除该引用权重。`lowering()` 在 lowering 后 `file_mark(self.tpu_mlir)`；验证输入/TPU/BMODEL NPZ 在 `_prepare_input_npz` 中注册清理。
- `_prepare_input_npz` 定义 `keep_test_artifacts = bool(gen_test_input)`：有显式 `--test_input` 时 `_maybe_gen_test_input()` 直接忽略生成并返回，只保留原确定性输入/参考输出相关产物。因此当前方案没有调用 `gen_test_input` 生成输入，也没有替换 `--test_input`/`--test_reference`。只有版本、CLI 能力及三份源码 SHA256 全部通过现有源证明时，平台才追加 `--gen_test_input`。
- `--skip_validation` 只跳过 `validate_model`，不跳过 lowering 中 `validate_tpu_mlir` 的 TPU 校验；但后续平台独立 BMODEL 模拟及数值/输出证据仍必须完整，不能把编译成功或退出码当通过。
- `--debug` 设置 `embed_debug_info`，并在未指定 `lg_debugger` 时强制 `lg_debugger=1`，还会跳过 cleanup。它改变编译产物元数据/层组执行构造及保留文件集合，体积、内存、性能影响需要真实 A/B 测量；当前不用于正式编译，也不能假定与默认编译等价。
- `--skip_validation --debug` 会保留文件并跳过 BMODEL 验证，但不是最小影响方案，且会引入调试编译语义；不启用。
- `auto_remove` 只读取单个 `module_weight_file`，不能证明 MLIR 全部必要依赖或嵌套引用完整。现有 `mlir_records` 的严格单引用源身份检查保持 fail-closed，不扩大为猜测。

## 2. 已生效的授权范围内保护

- R1（既有合法 BMODEL 范围）：保留 `BMODEL_RESUMABLE = {SIMULATION_TIMEOUT, PASSED_SYNTHETIC_SOURCE_COMPARISON, AWAITING_REAL_IMAGE_VALIDATION}`；`TPU_REFERENCE_MISSING`/`UNKNOWN` 不入白名单。`resume_sophon_bmodel` 仍校验 checkpoint 摘要、原任务/尝试/转换身份、ONNX、精度、TPU/TOP 参考和独立数值对照。
- R2（只缺 TPU 输出）：当前不自动恢复。该分支至少要求本次任务 TPU MLIR 与其全部实际引用权重完整、同源、同 attempt/输入/参数/工具证明；当前 `mlir_records` 不能证明多依赖，因此保持阻断。
- R3（TPU MLIR 权重缺失、TOP 完整）：当前不自动恢复。需经新恢复入口从 TOP 重新产生并绑定同一次 BMODEL、TPU 输出与验证证据，禁止混用旧参考；入口属于需单独审查的恢复执行链。
- R4（TOP/TPU 依赖无法完整证明）：只允许既有合法 ONNX 检查点或明确阻断。`TPU_REFERENCE_MISSING` 可保留合法 BMODEL 产物与候选证据，但不得发布、晋升或冒充验证通过。
- `SOPHON_RETENTION_1302`/`sophon_artifact_retention_verified` 保留版本与三份源码摘要证明；缺失或不匹配时 `build_sophon` 不追加保留参数，随后缺 TPU 输出 fail-closed；`--debug`、`cache_skip`、替换输入均未启用。

## 3. 待独立审查的最小兼容设计

### 3.1 依赖清单核验（R2/R3 前置，当前未实现）

1. 新增只读核验函数，不修改 `mlir_records` 既有单引用合同；输入仅限任务工作目录中的 `.mlir` 文本。
2. 解析所有声明的本地权重/外部依赖引用，拒绝绝对路径、路径越界、符号链接、重复/歧义引用；对每个引用计算名称、字节数、SHA256，并拒绝缺项或非有限/空文件证据。
3. 依赖清单、MLIR、源 ONNX、原始确定性输入、工具/版本、参数及来源任务身份在同一 attempt 冻结；R2 还要求 TPU 输出是唯一缺失阶段产物，R3 要求 TOP 及依赖完整且不携带旧参考。
4. 恢复只能在新的隔离工作目录生成新证据；R3 必须重跑完整 TOP/TPU/BMODEL 及数值门槛，不把新 TPU 参考与旧 BMODEL 混用。任何缺证都回到 R4。
5. 若需新增公共任务恢复入口或改变任务状态/尝试合同，先提交独立审查；不在本文件授权直接接通生产执行链。

### 3.2 资源治理设计（当前未实施自动清理）

- 编译前只读预算任务工作目录与可写磁盘可用空间，预留正式 BMODEL、验证证据、日志及恢复所需检查点空间；超过阈值在写入前阻断并记录失败证据，不自动删除正式成果。
- 临时/调试中间文件带本 attempt 归属与引用清单；仅允许清理本 attempt 已确认无活动引用的中间文件，绝不清理原 ONNX/输入、BMODEL、有效 `sophon_validation.json`、比较报告、候选证据或其它任务路径。
- `--debug` 保留模式若将来获批，必须单独预算/配额、统计文件数/体积并验证进程中断与超时清理；当前不启用。任何清理不得改变数值阈值、精度隔离、发布门槛或硬件待验状态。

## 4. 验证边界与下一步

- 已完成的合成 service 夹具覆盖：合法证明才出现 `--gen_test_input`、显式原输入/参考、无 `--debug`；未证明源码/版本或自动清理模式下 `SOPHON_TPU_REFERENCE_MISSING` 候选不产生通过 validation；空 TPU、旧任务 NPZ、模拟超时、参数字段被改均保持 fail-closed；本次增加 `TPU_REFERENCE_MISSING`/`UNKNOWN` 非可恢复的合同断言。
- 未完成/待授权：R2/R3 正式恢复入口、完整多依赖解析、资源预算与清理治理实现及其定向测试（单权重缺失、多依赖缺一、错误阶段权重、同名不同摘要、旧任务产物、路径越界、符号链接、正常退出自动清理、编译完成未验证、磁盘不足、中断、清理不误删正式成果）。
- 必须保持 `SDK_REAL_NOT_VERIFIED` 与 `HARDWARE_PENDING`；未下载 SDK、未执行真实转换或硬件操作。后续若在独立授权环境验证，按 handoff 中只读版本/源码摘要和白名单小合成对照步骤进行，记录真实输出、耗时、RSS、磁盘峰值及设备证据。
