# 2026-11-09｜42.24.566 母模型安全校验诊断和中断恢复 P0

## 本轮需求与授权边界

- 现场现象：上传 `.pt` 母模型后提示等待安全校验；手动执行又提示“校验环境不可用”，母模型无法进入首次训练。
- 用户授权修复现有校验链路的问题：Python 路径兼容、轻量环境预检、错误分类、校验中断/重复恢复、执行资源有界。**明确不包含提供正式的独立安全校验环境**。
- 本轮只涉及原 `mother_model_assets`、`/api/v63/base-models/assets` 与 `/verify`、原资源页和针对性测试。保留显式手动校验、原资产 JSON/SHA/训练资格/节点安装、原有 bwrap fail-closed；不新增 API、任务中心、缓存、模型服务或安装脚本，未访问生产数据/4070/A800。

## 证据与最小修复

| 问题 | 原实现证据 | 改动 |
| --- | --- | --- |
| Python 依赖及路径不可用 | 校验默认 `sys.executable`；bwrap 屏蔽 `/data`、`/home` 等路径 | 允许管理员通过 `MC_MOTHER_MODEL_VERIFY_PYTHON` 选择**现有、符合隔离约束**的 Python（默认仍是 Web Python）；同时校验入口与 symlink 目标，不放宽屏蔽目录；保持 `venv/bin/python` 原路径以保留 venv 依赖。**不创建新的环境** |
| 环境能力不明确 | 直接点击验证才见 `SANDBOX_UNAVAILABLE` | 原 GET assets 仅附加廉价 `verification_environment` 配置状态，不加载 torch/扫描 PT；UI 同页告知“配置已发现，实际隔离启动仍需实测” |
| 错误混淆 | 依赖导入/模型失败都可能显示 `PT_MODEL_LOAD_FAILED`；超时误判 sandbox 无法执行 | 隔离 Python 导入阶段区分依赖异常；另分 `PT_VERIFY_TIMEOUT`、`PT_VERIFY_OUTPUT_LIMIT`、`PT_SANDBOX_NOT_EXECUTABLE`、模型内容错误；UI 显示中文原因和原错误码 |
| `CHECKING` 卡住与并发 | `_active` 只在当前 Web 进程，daemon 线程随重启丢失 | 复用原 FileLock，同资产按系统文件锁跨进程单执行；`CHECKING` 超过 180s 且无回执按只读展示为 `INTERRUPTED`，重新点击同一资产走原 SHA 检验和重试，无 GET 写库 |
| 子进程资源缺乏界限 | `subprocess.run(capture_output=True, timeout=35)` 可聚集大量输出 | 单独进程组、Linux 隔离、无网络、只读输入、UID/GID 65534、Python `resource` 的 CPU/虚拟内存限制、60s 总超时、最多 128KiB 输出；超限/超时可靠停止，不直接在 Web 加载 PT |

## 现有环境的运维检查（未执行）

在目标 **Linux** 运维维护窗口、经用户批准后：

1. 检查现有 `bubblewrap` 是否存在，Linux 是否允许所需 namespace，当前 Web Python 是否位于被屏蔽的目录，以及当前隔离可见的 Python 是否已经有与 PT 兼容的 PyTorch、Ultralytics 依赖。
2. 如果服务当前 Python 位于隔离屏蔽目录，可由运维自行选择**已有**可信 Python，通过 `MC_MOTHER_MODEL_VERIFY_PYTHON=/现有可用Python绝对路径` 配置。该路径必须在允许目录内，实际依赖必须在 bwrap 下可用。代码不自动迁移依赖、不安装 Python、不改变系统级环境。
3. 如果没有满足条件的现成工具和运行时，状态继续 `SANDBOX_UNAVAILABLE`，不得绕过隔离，也不能宣称本轮已解决环境缺失。本轮不交付独立环境或安装包；后续若要引入，需要另行授权。
4. 服务升级后先看原母模型管理页轻量状态，再显式点击“安全校验”。用真实可信的 `yolo11n.pt` 检查 `VERIFIED` 与 `names/nc/task=detect`；真实隔离启动、依赖与文件挂载均须现场验证，不能只信“已配置”。

## 必须保持的不变量

- PT 上传后仍 `UNVERIFIED/trainable=false`；结构/隔离/模型校验任何一步失败，都不能转为可训练。
- 只有实际受控 bwrap 隔离子进程成功返回且标签/架构合法时，才能 `VERIFIED`。不提供关闭校验、无沙箱反序列化、放宽标签或假成功选项。
- 已上传资产 SHA、原始 PT、模型标签、训练/GT/Worker 数据均不迁移、不覆盖；重试复用资产 ID，最终训练选择仍会验 SHA。
- GET assets 只提供原登记快照及廉价环境信息，不能触发 Torch import、模型扫描、文件解码或写库；UI 不泄露内部 Python 绝对路径或敏感日志。

## 回归及现场待验

- `tests/api/test_mother_model_registry_isolated.py` 新增现有 Python 配置判定、屏蔽目录、断点状态投影、子进程限输出/超时终止、依赖与 namespace 分类、模拟 `detect` 元数据完整输出。原未验证文件及哈希改动拒绝继续保留。
- `tests/frontend/mother-model-preinstall.test.mjs` 检查同一管理页新增中文环境/错误状态，不创建新弹窗。
- 当前容器不具备 `filelock`/Ultralytics/bwrap，因此只能运行有界命令的模拟安全合同和相关前端/语法检查；**未实际使用不可信 PT，也未运行 4070 的 bwrap 实机测试**。
- 本版 GitHub Actions 结果、目标机隔离工具、现有 Python 依赖、`venv/bin/python` 在 bwrap 内实际导入、并发 Web/掉电/大模型 CPU 真实加载仍待现场验证。不得声称母模型实际可训练或部署已完成。

## 2026-12-07｜PT-SANDBOX-FIX 挂载目标兼容性与诊断细化

### 现场事实与根因

A800（Ubuntu 22.04、Linux 6.2.0-37-generic、Bubblewrap 0.6.1、服务用户 `vipuser`、Python `/opt/changlian-a800-env/mc-platform/bin/python`）的普通用户命名空间与基础 bwrap 隔离均已通过，但完整校验启动失败：

```
bwrap: Can't mkdir /workspace: Read-only file system
```

原因：旧命令先 `--ro-bind / /` 再对固定 8 个敏感根逐个 `--tmpfs`。bwrap 需要在目标路径 `mkdir` 挂载点；当 `/workspace`（或 `/data`、`/mnt`）在宿主不存在时，`mkdir` 落在只读根上，返回 `EROFS`，整个校验中止。现场“root 创建空 `/workspace`”只是环境绕过，不是产品修复。

### 实际修复（统一 Owner：`verify_checkpoint_in_sandbox`）

母模型与外部新畅联 PT 共用该 Owner，修复同时覆盖两条路径：

1. **挂载计划按真实路径状态生成**（`_sandbox_mount_plan`）：
   - 确认不存在（`lstat` 返回 ENOENT）→ 不生成该 `--tmpfs`。`--ro-bind / /` 无法泄露不存在的路径，且不再需要只读根上 `mkdir`。
   - 已存在的目录 → 继续 `--tmpfs` 空挂载，隔离强度不变。
   - 符号链接 → **绝不跳过**：保留链接路径的挂载，并把 `resolve(strict=True)` 的真实目标目录一并屏蔽（已被其它屏蔽根覆盖时除外），避免通过真实路径读取。
   - 悬空链接 → 直接失败 `PT_SANDBOX_MOUNT_TARGET_MISSING`；目标不是目录 → `PT_SANDBOX_MOUNT_TARGET_UNSAFE`。
   - 非目录文件 → `PT_SANDBOX_MOUNT_TARGET_UNSAFE`；`lstat` 权限/IO 异常 → `PT_SANDBOX_MOUNT_INSPECT_FAILED`。都不当作“缺失可跳过”。
   - `/tmp` 是必需项（guest 暂存目录、模型只读 bind 的目的地），缺失/非普通目录 → fail-closed；其余 7 个根允许缺失。
2. **检查与启动一致性**：构造命令前做一次计划，`Popen` 前立即再做一次并比较签名；若路径出现、消失或类型变化，返回 `PT_SANDBOX_MOUNT_STATE_CHANGED` 并拒绝启动。残留竞态仅限“两次 `lstat` 与 `exec` 之间由 root 创建顶层目录”，不以任何方式放宽隔离。
3. **不改变隔离边界**：仍 `--unshare-all`、无网络、`--ro-bind / /`、`--uid/--gid 65534`、`--clearenv`、`-I`、只读模型 bind、CPU/内存/输出/超时限制；不自动以 root 建目录、不把宿主根改可写、不使用特权容器或 Web 进程内反序列化；venv/Conda 的解释器原路径与 `verifier_environment_status` 的“屏蔽目录不可隔离”保护保持不变。

### 错误分类（先具体、后通用）

| 场景 | 状态 | 错误码 |
| --- | --- | --- |
| bwrap 未安装 | `UNAVAILABLE` | `PT_SANDBOX_NOT_CONFIGURED`（原有） |
| Python 路径不存在/不可执行 | `UNAVAILABLE` | `PT_VERIFY_PYTHON_NOT_CONFIGURED`（原有） |
| Python 位于屏蔽目录 | `UNAVAILABLE` | `PT_PYTHON_RUNTIME_NOT_ISOLATABLE`（原有） |
| 用户命名空间/权限不足 | `SANDBOX_UNAVAILABLE` | `PT_SANDBOX_NOT_EXECUTABLE`（原有语义保留） |
| 挂载点无法创建、只读文件系统 | `SANDBOX_UNAVAILABLE` | `PT_SANDBOX_MOUNT_TARGET_UNAVAILABLE`（新增） |
| 挂载目标不存在（如悬空链接） | `SANDBOX_UNAVAILABLE` | `PT_SANDBOX_MOUNT_TARGET_MISSING`（新增） |
| 挂载目标非普通目录 | `SANDBOX_UNAVAILABLE` | `PT_SANDBOX_MOUNT_TARGET_UNSAFE`（新增） |
| 无法确认挂载目标状态 | `SANDBOX_UNAVAILABLE` | `PT_SANDBOX_MOUNT_INSPECT_FAILED`（新增） |
| 其他挂载错误 | `SANDBOX_UNAVAILABLE` | `PT_SANDBOX_MOUNT_FAILED`（新增） |
| 启动期间挂载状态变化 | `SANDBOX_UNAVAILABLE` | `PT_SANDBOX_MOUNT_STATE_CHANGED`（新增） |
| 校验 Python 无法 exec | `SANDBOX_UNAVAILABLE` | `PT_SANDBOX_PYTHON_NOT_EXECUTABLE`（新增） |
| Torch/Ultralytics 缺失 | `SANDBOX_UNAVAILABLE` | `PT_VERIFY_DEPENDENCY_MISSING`（原有） |
| 模型加载失败（无 bwrap 诊断） | `INVALID` | `PT_MODEL_LOAD_FAILED`（原有） |
| 超时 / 输出超限 | `FAILED` | `PT_VERIFY_TIMEOUT` / `PT_VERIFY_OUTPUT_LIMIT`（原有） |

以上除模型/超时外全部 `trainable=false`；环境失败绝不认定为模型文件损坏，也不伪造 `VERIFIED`。母模型页、训练环境页、训练创建基座原因和外部 PT 权重状态均映射为可操作中文，未知码仅在次要位置保留。

### 部署前置条件（五级，逐级确认）

1. `bwrap` 已安装且可执行。
2. 普通服务用户可创建用户命名空间（`unshare`/uid map 不被策略阻断）。
3. 完整挂载方案可运行：`/tmp` 为普通目录；其余 `/root`、`/home`、`/data`、`/workspace`、`/var`、`/mnt`、`/run` 存在则会被空 `tmpfs` 屏蔽，缺失则安全跳过，无需为它们预先建目录。
4. 隔离内 Python 可执行且能加载 PyTorch/Ultralytics（`MC_MOTHER_MODEL_VERIFY_PYTHON` 指向受控 venv/Conda 原路径，不能位于被屏蔽目录）。
5. 用真实 PT 显式执行一次安全校验并取得 `VERIFIED`。

前 4 级成功都不等于第 5 级通过；`verification_environment_status` 仍是轻量配置检查（新增挂载计数），`CONFIGURED` 不代表沙箱已真实运行成功，也不在普通 GET 中加载 Torch。

安全处理：如需固定目录结构，可由 root 预建**空目录**并保持属主/权限最小化；这不是代码要求，也不得通过 `chmod 777 /`、关闭 AppArmor/内核参数、root 运行 bwrap 或把根文件系统改可写来“兼容”。

### 验证边界

- 新增/加强 `tests/api/test_mother_model_registry_isolated.py`：缺失/存在/符号链接/悬空链接/非目录/不可读计划、真实错误串分类、`read-only` 失败不可训练、启动期状态变化、外部 PT 共用同一 Owner、同一资产环境恢复后重新校验。
- 新增真实 bwrap 启动用例（本机/CI 无可用命名空间时 **skip**，不伪造成功），校验非 root、敏感根为空、模型只读 bind 与网络隔离；真实 A800 完整启动及真实 PT 加载仍待现场。

### 2026-12-07 RC 收口（真实 CI 回归修复）

上一提交 `f1965b4c` 的 75 项 CI 中 3 项失败，均在本 RC 修复：

- **RC-01 符号链接目标坐标系**：`_sandbox_mount_plan(root)` 的 `lstat`、`resolve`、覆盖判断现在全部以 `root` 为基准（生产 `/`，测试模拟根），不再用宿主绝对 `_VERIFY_HIDDEN_ROOTS` 判断模拟根内的目标。模拟根测试不再被宿主 `/tmp` 误判。
- **覆盖关系基于最终有效挂载集合**：每个根的目录/符号链接路径与真实目标构成覆盖集合；若别名目标已被其他计划挂载覆盖（被遮蔽的父目录、其他屏蔽根、其他链接的真实目标），不重复挂载该别名，避免覆盖挂载后目标不存在导致启动失败；未覆盖时同时挂载链接路径和真实目标。悬空、非目录、不可读仍 fail-closed。
- **RC-02 二次检查签名**：每个根记录 kind、`st_dev/st_ino/文件类型`，符号链接额外记录真实目标路径及其身份，并记录最终挂载集合。缺失→存在、目录↔链接、链接目标变化、挂载集合变化都会触发 `PT_SANDBOX_MOUNT_STATE_CHANGED` 并拒绝启动。该二次检查缩小但不消除 TOCTOU：顶层敏感路径只能由 root 创建或改链，最终 `exec` 仍是边界。
- **RC-04 错误分类顺序**：改为“具体操作优先”——Python exec → 目录创建/只读文件系统 → bind/tmpfs 挂载（带 `operation not permitted` 的挂载失败不再误报用户命名空间）→ 命名空间/uid map → 通用 bwrap。所有环境失败仍 `SANDBOX_UNAVAILABLE` 且 `trainable=false`。
- **RC-03 前端回归**：`frontend/tests/native-training.spec.ts` 的 union-retry 断言更新为中文原因（“历史 PT 甲（安全校验失败）”“以下新畅联 PT 不能用于训练”），并保留“不可选择基座、不自动降级、不切换母模型、既有 union/retry”约束；实测该 spec 通过。
- **真实 bwrap 证据**：本机为 Windows，无 bwrap；CI 该 job 位于 Ubuntu 24.04，工作流未安装 bubblewrap，也未调整用户命名空间策略，因此真实启动用例只能 skip（已在 workflow 的 pytest 命令加 `-rs` 输出具体跳过原因）。真实 A800/bwrap 0.6.1 仍为现场 UAT，不得以 API 测试绿色声称真实沙箱已启动。
