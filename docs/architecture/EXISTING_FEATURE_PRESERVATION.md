# 既有功能保护与 Vue 试点边界

## 2026-12-31 · Catalog 懒加载、算能首次受理门禁与寒武纪真实 Linux 交接（`5b34f36` / `3e6c523` / `4a60dab`）

- **保持一致**：算法库卡片、转换记录弹窗/行内详情/独立详情路由与旧深链、行级「确认风险并继续」与普通算能续跑/诊断分离；Vue/Legacy 均使用服务端资格、原因与错误提示；Catalog 与独立 Vue SPA 两套正式入口、离线依赖完整性与异步加载反馈保留；寒武纪原生入口、固定 SDK/芯片/精度、`--pull=never`、UID 白名单/SO_PEERCRED、Worker 执行锚点、当前请求清理、路径隔离、无特权/无平台密钥；未改 VERSION、PR、CI workflow、保护文件或生产配置。
- **发现差异（已修复）**：上一轮新增 `conversion-quality-open.ts` 被 ConversionHistory 与 ConversionDetailPanel 同时静态引用，Rollup 将其并入 ConversionHistory 共享块，Catalog manifest 因而缺少源路径动态入口 `ConversionHistory.vue`；现改用既有 `qualityRequest` prop 与独立详情路由一次性查询标记，恢复源路径动态入口且未弱化离线校验。算能首次确认此前接受 `verified=false` / 缺失证据内容身份，投影仍显示 `available=true`；现首次确认前拒绝缺失/不可读/摘要不符/未验证证据，列表/详情仅用零解压元数据/stat 提示，已有决策离线按身份只读回查且不重复创建；creating 无任务回执只读报未知。真实 Linux 验证发现 Worker 创建任务目录默认 `2755` 导致 runner 无法创建 `.magicmind-runner`；现 Worker 路径预建共享组 `2770` 交接根，runner 校验共享根而不 chown，仅创建每请求 `0770` 目录并规范产物 `0640`，权限不足 executor 前拒绝且无 `0777` 回退；预检要求 `work_root` `2770`。
- **尚未核实/待批准**：真实 Docker daemon/Image ID、真实 MagicMind 1.14.2 镜像/SDK、MLU370-S4 板端仍分别 `NOT_VERIFIED`/`SDK_REAL_NOT_VERIFIED`/`HARDWARE_PENDING`；A3/A4 仍未批准；生产算能真实失败材料仍缺；未操作 A800/生产服务/正式数据。

## 2026-12-30 · 算能内容身份/记录行确认与寒武纪输出权限/双链路预检（`5e723e8` / `2cf1ebb`）

- **保持一致**：菜单名称/分组/顺序、算法库卡片、转换记录行内/独立详情路由、算能普通续跑/诊断与人工确认续转两个独立动作、原失败证据/阈值/指标/终态/检查点身份与正式启用/硬件/外发资格边界；Vue 保留详情内的确认弹窗、风险确认文案、原请求身份回查、取消焦点返回与既有行详情；Legacy 部署转换与版本转换记录行沿用原日志/续跑/停止/下载入口；寒武纪原生 `MC_MAGICMIND_PYTHON`、固定 MagicMind 1.14.2/MLU370-S4/FP16 合同、`--pull=never`、UID 白名单/SO_PEERCRED、Worker 执行锚点、当前请求标签清理与读回、路径隔离、无 privileged/任意挂载/平台密钥；未改 Task 安全核心、数据库 Schema、部署空闲门禁、正式外发准入、VERSION、PR 或 CI workflow。
- **发现差异（已修复）**：上一版 `continuation_matches` 仅忽略生成归档文件字节，仍可能仅凭文件名与少量统计把内容变化误判为同一异常；现改由 NPZ 绑定张量键/Shape/dtype/实际字节与 MLIR/报告精确内容的 `content_identity` 判定，同归档元数据不同内容可继续、同名同指标但内容变化拒绝，原 `failure_digest` 不变。Vue 只读历史行此前只有详情入口没有行内确认动作；现仅在服务端明确 `available && !existing_job_id` 时把「确认风险并继续」接到 Vue/Legacy 行操作栏并交给详情同一个确认流程与请求身份。寒武纪此前 Linux 输出目录在 chown 失败时回退 `0777` 且 Profile/systemd/预检未区分两条授权链路；现删除 `0777` 回退，按显式 UID/GID 映射建立每请求 `0770` 目录、产物 `0640`、权限失败 executor 前拒绝；Profile/systemd/README/只读预检分别核验 `vipuser→runner Socket` 与 `runner→独立 Docker Socket` 的账号、组、权限、unit 与固定镜像身份。
- **尚未核实/待批准**：生产算能真实失败 job ID/attempt/日志仍缺，生产“重复失败”根因未核实；A3 候选合法登记与 A4 单权重风险外发涉及状态机/正式外发准入/API，未改并待批准；真实 Linux 账号/组/目录/Socket/daemon/preflight、真实 MagicMind 1.14.2 镜像与 MLU370-S4 板端保持 `NOT_VERIFIED`/`HARDWARE_PENDING`；未操作 A800/生产服务/正式数据。

## 2026-12-30 · 算能人工确认稳定匹配与寒武纪镜像/端点执行闭环（`48a14d4a6` / `1541ad3cf`）

- **保持一致**：菜单名称/分组/顺序、算法库卡片、转换记录行内/独立详情路由、算能普通续跑与诊断入口、原失败任务/指标/终态/检查点与正式启用/硬件/外发资格边界；Vue 保留当前同弹窗行内详情；寒武纪原生 `MC_MAGICMIND_PYTHON`、固定 MagicMind 1.14.2/MLU370-S4/FP16 合同、既有 UID 白名单/SO_PEERCRED、Worker 执行锚点、路径隔离、无 privileged/任意挂载/平台密钥；未改 Task 安全核心、数据库 Schema、部署空闲门禁、正式外发准入、VERSION、PR 或 CI workflow。
- **发现差异（已修复）**：算能 `continuation_matches` 以完整 `failure_digest`（含重跑生成的 NPZ/MLIR 容器字节）比较，导致同语义重跑也可能失配；现保持原始 `failure_digest` 不变，改用稳定匹配摘要（仅归档文件字节可变，源/阶段/样本/输出/数值细节/SDK/合同/检查点精确），并用 640 异常回归；Vue/Legacy 风险确认一级动作统一为「确认风险并继续」，补 Chrome 证据/取消焦点与无写入断言。寒武纪原把 Image ID 拼成 `repo@ImageID`、依赖默认 Docker/PATH/env、固定 30 秒读超时、未持续读取输出、清理不可核验且输出目录非 root 不可写；现解析同 daemon 本地 Image ID、登记独立 Docker 二进制/Unix Socket、显式 `--pull=never`、持续有界读取/按任务预算等待、取消/超时按请求标签清理并读回确认、输出目录按容器用户准备，交付部署模板/预检/撤销说明。
- **尚未核实/待批准**：生产算能真实失败 job ID/attempt/日志材料缺失，生产“重复失败”具体步骤未核实；A3 候选合法登记与 A4 单权重风险外发涉及状态机/正式外发准入/API，未改并待批准；真实 Linux Unix Socket、真实 MagicMind 1.14.2 镜像与 MLU370-S4 板端仍 `NOT_VERIFIED`/`HARDWARE_PENDING`；未操作 A800/生产服务/正式数据。

## 2026-12-30 · 寒武纪 runner 强制 Worker 锚点（`f44704f94`）

- **保持一致**：菜单/页面/按钮/既有操作入口未改；原生 `MC_MAGICMIND_PYTHON` 路径、算能续转、既有 MagicMind 1.14.2/MLU370-S4/FP16 合同、受控容器固定命令白名单、镜像/SDK 身份、路径限制、外发门禁、项目隔离、Task 安全核心、数据库 Schema、VERSION、部署门禁、PR 与 CI workflow 均保持；probe UID 白名单/可信对端身份与不访问任务目录合同保持。
- **发现差异（已修复）**：`_authorize_task_execution()` 的旧兼容提前返回允许 `job.json` 字段齐全时绕过 Worker 锚点；现删除该分支，build/inspect 始终要求当前任务/项目/attempt 的既有可信 Worker 执行锚点，锚点目录/文件缺失、不可读、身份不一致、旧 attempt、终态或路径不符均在 Docker executor 前拒绝；无 UI/操作链路变化。
- **尚未核实**：真实 Linux Unix Socket 握手（Windows 本地跳过，`NOT_VERIFIED`）、真实 MagicMind SDK/固定镜像 probe/build/inspect、MLU370-S4 板端（`HARDWARE_PENDING`）、runner 生产部署/Socket 权限/管理员 profile；未操作 A800、生产服务或正式数据。

## 2026-12-30 · 寒武纪受控 runner 调用方 UID 与任务执行授权收口（`d14a30beb`）

- **保持一致**：菜单名称/分组/顺序、页面职责、按钮与既有操作入口均未改；原生 `MC_MAGICMIND_PYTHON` 路径、既有 MagicMind 1.14.2/MLU370-S4/FP16 合同、受控容器固定命令白名单、转换任务/API 路径/响应/错误机制、项目隔离、Task 安全核心、数据库 Schema、VERSION、部署门禁与外发准入均保持；probe 继续不读取/挂载任务目录但要求调用方授权。
- **发现差异（已修复）**：原 runner 在 UID 白名单或对端 UID 缺失时可跳过授权，build/inspect 的 `job.json` 可选且 `task_id`/`attempt` 缺失时不拦截；现启动与请求均强制非空 UID 白名单并用 `SO_PEERCRED` 可信对端 UID，build/inspect 必须核对 job 回执及可信 Worker 入口发布的当前 attempt 最小执行证明，所有拒绝均沿用既有 REJECTED 机制且 Docker executor 不调用。无 UI/操作链路变化。（该条所述的完整既有 job 兼容分支已由 `f44704f94` 移除。）
- **尚未核实**：真实 Linux Unix Socket 握手（Windows 本地跳过，保持 `NOT_VERIFIED`）、真实 MagicMind SDK/固定镜像 probe/build/inspect、MLU370-S4 板端（`HARDWARE_PENDING`）、runner 生产部署/Socket 权限/管理员 profile；未操作 A800、生产服务或正式数据。

## 2026-12-30 · 转换治理专项批次 2：算能人工续转与寒武纪 MagicMind 受控容器适配（`bf42111a5`）

- **保持一致**：菜单名称/分组/顺序、算法库卡片与版本行入口、转换记录弹窗行内详情/独立详情路由及旧 `conversion_job`/`conversion_detail_tab` 深链、既有 Sophon 续跑/诊断入口、转换资源页权限/选择/准入与旧前端入口；原 Sophon 数值阈值/输出映射/检查点身份合同、原失败任务与指标、正式启用/硬件验收/外发资格边界；原生 `MC_MAGICMIND_PYTHON` 路径与既有 MagicMind 1.14.2/MLU370-S4/FP16 合同；未改菜单/页面结构、Task 安全核心、数据库 Schema、部署空闲门禁、VERSION 或 CI workflow。
- **发现差异（已修复）**：原算能 TOP 纯坐标/概率容差失败仅返回字符串错误，无法区分纯质量容差与结构/证据/身份/编译错误，也没有有界人工确认后续转；现结构化证据+同证据匹配人工确认续转，仅复用正式 ONNX 检查点，复现同一异常且当前 MLIR/权重/样本/SDK 身份完整才进入 model_deploy，后续独立验证照常阻断，确认仅授权继续编译候选且幂等不重复创建。原寒武纪仅支持宿主 `MC_MAGICMIND_PYTHON`，现场独立 Docker 镜像无法接入；现保留原生路径并新增管理员固定镜像 profile、受控 Unix Socket runner 参考实现与统一运行身份，双前端既有资源卡片区分未登记/入口不可用/版本不匹配/镜像身份变化/离线编译可用/板端待验并显示原始原因与解决动作；未新增页面或重复业务 Owner。
- **尚未核实**：现场算能失败任务真实 ID/attempt/TPU NPZ/ONNX 清单/MLIR/权重/样本输出材料（根因未核实，未重跑真实转换）；真实 MagicMind 1.14.2 SDK、固定镜像 probe/build/inspect、MLU370-S4 板端验收均未取得（`SDK_REAL_NOT_VERIFIED`/`HARDWARE_PENDING`）；独立 runner 的生产部署、Socket 权限与管理员 profile 配置待授权，未操作 A800；旧生产失败任务缺少结构化质量异常证据时保持不可人工确认。

## 2026-12-30 · 转换治理专项批次 1：Sophon 输出映射与错误归类（`d5a0c887a`）

- **保持一致**：现有 Sophon 支持任务类型/单类检测合同、官方 `0.99,0.99`/`0.99,0.90` 容差、最终输出 Shape/dtype/有限性校验、输入/源 ONNX/检查点身份绑定、失败回执与检查点续转（仅正式回执匹配的 ONNX/BModel 检查点）、无真实 SDK/硬件的 `HARDWARE_PENDING` 边界；未改 Task 安全核心、数据库、发布链路、API 路径或 VERSION。
- **发现差异（已修复）**：原 `bind_final_outputs` 在多个 SDK 别名同时出现时只报合并错误，无法区分缺失/竞争/结构问题且无结构化候选/Shape/阶段信息。现统一映射契约支持可信编译器映射（保留量化/反量化证据）、精确名称、唯一 SDK 别名及单输出独立确认；拒绝同 Shape/数组相等去重、缺失、竞争、跨输出复用与未授权额外输出；错误按输出归属/结构/证据/已比较后数值超差分开，并在任务错误/建议中展示阶段、预期名、实际候选名与 Shape、原因、候选文件状态及正式续验提示。`sophon_candidate.json`/验证回执保存输出映射证据；残留 BMODEL 无正式回执不可续验。
- **尚未核实**：现场任务 TPU NPZ 键/ONNX 输出清单/编译器映射/BModel inspect 回执/文件身份及真实生产根因；真实 MagicMind/MLU/Sophon SDK、真实转换、板端/外发与生产环境；任务 B/C 仅方案与状态数据合同待审定，未实施。

## 2026-12-30 · 转换记录弹窗整合与行内详情（`1b9c69daa`）

- **保持一致**：菜单名称/分组/顺序与算法库卡片、版本身份口径；项目隔离、权限、HTTP 接口与错误语义；转换记录筛选/分页/刷新/导入产物条件/外部权重状态；独立 `conversion-detail-native` 路由与外部返回路径；当前版本继承链与整个算法累计训练口径；停止危险确认、UNKNOWN 回执只读回查、下载/外发/交付门禁；算法库版本行「转换」关闭回焦；训练报告打开转换记录；旧 `conversion_job`/`conversion_detail_tab` 深链（含缺省 `conversions` 的 job-only 链接）。
- **发现差异（按批准交互调整）**：原记录弹窗点击详情/任务日志关闭列表并打开第二个大弹窗，且首屏被训练概况/长参数占据、真实 0% 与未提供混用；现记录弹窗内行内展开单一任务详情、首屏任务列表优先、训练概况默认折叠、进度 0%/未提供区分、失败原因/日志/质量/检查点按需、避免「详情」与「查看详情」重复等价操作，列表与展开详情按可见/非终态轮询并在切换/关闭/终态停止、读失败保留快照提示陈旧。
- **尚未核实**：真实隔离 FastAPI+SQLite 浏览器读取路径与生产/现场环境（本轮为正式构建 + Chrome + 模拟 HTTP）；旧 vue-catalog 仅定向 summary/lazy versions 通过，完整旧站回归交 CI；全站视觉/权限矩阵、发布链路改造、现场 404 根因、Sophon 真实 SDK/板端与 A800 仍待证。

## 2026-12-30 · Vue 异步资源加载反馈与前端构建身份

- **发现差异（已修复）**：Algorithms.vue 重点弹窗与动态路由原先只在异步模块加载完成后渲染，JS 资源 404/旧页面加载新构建 chunk 时出现空白或通用浏览器异常，缺少可确认的加载/失败反馈、构建身份判断和用户主动重试/刷新入口。现统一接入 `AsyncView` 边界与 `AsyncLoadFeedback`，加载中/组件加载失败与组件内 API 错误/空数据分离；结合 `vite:preloadError`、异步组件错误、路由错误和 `offline-assets.json` 实际构建身份/资产清单；最多 3 次用户重试，刷新需用户点击，不自动刷新有草稿页面、不自动重放提交。
- **保持一致**：原业务 API 路径/错误语义、组件内部权限与空态/错误展示、算法弹窗层级与焦点、提交幂等/回执、ZIP/素材/训练/转换业务 Owner 未改；未改生产升级脚本、Nginx、缓存或清理策略。**尚未核实**：生产 `Algorithms-rSQXpl3C.js` 现场 index/offline-assets/响应头/nginx 映射与旧页面/新构建归因；发布链路改造方案待确认。

## 2026-12-30 · 版本操作历史弹窗首次 Esc 用例竞态（`ae8bf3ce6`）

- **保持一致**：`AlgorithmCatalogOperations.vue` 未改；加载忙碌期间禁用 Esc/关闭按钮、加载完成后单次 Esc 只关闭子窗并返回父级算法详情与触发焦点、403 拒绝与空历史错误/空态展示均保持。仅修正测试在加载未完成、空态文案已出现时提前发送 Esc 的同步竞态，改用 loading 遮罩消失及关闭控件可见的可观察就绪条件。
- **尚未核实**：CI 失败 trace/日志未认证不可得；本机定向 3 passed 仅证明隔离模拟 HTTP 场景。

## 2026-12-30 · ZIP 关闭上传弹窗保留待传文件与任务回显（`a9f850a9c`）

- **发现差异（已修复）**：`Materials.vue` 上轮关闭清理同时卸载 ZIP 宿主，`ZipImport.vue` 卸载销毁适配器/运行时并清空本地待传 ZIP 队列，选文件后关闭重开变 0 项。现关闭清理仅释放图片初始化宿主，保留 ZIP 原有宿主生命周期；已有 ZIP 任务表镜像与本地待传文件在关闭重开间保留。图片关闭后迟到初始化不回填、活动上传后台继续、读取失败/不可用保存位置显式阻断均保持。
- **保持一致**：素材上传弹窗入口、ZIP 导入任务区、Uppy/ZipImportRuntime Owner、request_id/回执与任务接口未改；未测试正式上传或传输中关闭后的字节续传，真实硬件/生产未验证。

## 2026-12-30 · X02 硬件有效性、上传入口存储来源与 row-action 核对（`66909f69a`、`e70296bdd`）

- **发现差异（已修复）**：制品文件字节已被同大小篡改、当前文件缺失、版本/身份冲突或板端证据不足时，制品行仍可能按登记摘要/陈旧 job.hardware_verified 显示硬件 VERIFIED，转换交付质量汇总也直接读取 job.hardware_verified。现在制品行必须当前文件存在、实际 SHA 匹配、权威 job/manifest 无身份冲突且板端证据绑定当前制品；汇总仅全部已登记产物行 VERIFIED 才显示通过，多产物逐行隔离；历史 job/manifest 板端回执仍保留审计。附件/下载/外发/正式启用/诊断既有准入路径保持。
- **发现差异（已修复）**：ZIP 入口测试夹具缺少 `/api/v61/storage-sources` 合法响应，无法覆盖正式入口挂载；同时关闭无活动上传的上传弹窗后，迟到的存储来源响应可在隐藏宿主挂载 Uppy Dashboard。夹具补齐合法 `default_local` 响应；关闭且无活动上传时卸载宿主，活动上传保留后台继续；不可用/读取失败目标继续显式阻断。用户入口、项目隔离、回执身份/未知结果回查、ZIP 导入任务区、Uppy/上传 Owner 与 Dashboard 挂载断言均保留。
- **尚未核实**：浏览器分片 3 `row-action-menu.spec.mjs:122` CI 176.6 ms 失败 trace 未认证不可得（CI 视口/输入延迟/挂载/帧分段 UNKNOWN）；本机同条件多次运行 20.7–27.8 ms 未复现，未改菜单 Owner/测试/100 ms 门槛/采样语义。真实硬件/生产、完整回归与同 SHA CI 待推送后取证。

## 2026-12-29 · 训练创建选材范围正确性 P0（`becabfbb8`）

- **发现差异并修复**：`TrainingMaterials.vue` 把“已提交筛选”当成“已成功加载筛选”，且 `toggle()`/批量按钮/行勾选在筛选待应用或加载失败时缺少统一操作门禁；旧行仍可被勾选或批量选中。现在区分编辑中筛选、最近成功加载筛选（含实际生效标注状态/历史策略/关键词）与冻结范围；新查询失败保留上次成功行但旧行只读，筛选待应用/加载中/失败时 `toggle()`、批量选择、冻结及旧行事件处理器与按钮同时禁用；此前跨页逐张选择保留，并在旧行不可用时明确显示此前批次/引用/冻结总数/排除数/确认数/跨页数量，要求用户显式勾选确认沿用后才可继续确认。
- **重复冻结与排除保护**：冻结请求身份按 draft/项目/角色/来源/筛选范围持久化；同一来源、同一筛选、同一冻结引用重复冻结或回执重放复用原请求身份并在回执核验一致后保留原 `excluded`、`attempt`、`confirmed` 与引用，不重置已有排除/确认记录；新范围替换旧范围先显示“替换已冻结的选材范围”弹窗列明受影响来源、引用、冻结总数、排除数与已确认数，用户确认后才请求，失败/结果未知保留原范围并按原请求 ID 重试，新回执身份/数量核验成功后才替换。
- **数量与证据**：结果附近新增当前已生效筛选行及数量汇总，区分匹配总数、冻结总数、排除数、最终确认数、多来源去重后数量（大范围/多来源去重仍以服务端 selection-union 为准）；`TrainingCreate.vue` 接收选材结果后明确显示最终确认数量，保留 Train/Val/Test、正式 GT、负样本资格、独立 Test 防泄漏、跨页选择和服务端 `selection-reference`/`selection-derive`/`selection-summary` 合同。后端、API Schema、SQLite/任务/GT/训练安全 Owner 未改。
- **验证**：`frontend/tests/native-training.spec.ts` 全文件 **34 passed**，新增覆盖改筛选未搜索、新查询失败保留旧列表、冻结 4 张排除 1 张后重复冻结仍只确认 3 张、跨页已选保留、`selection-summary` 实收 ID/子冻结引用、创建页最终显示数量及替换失败保留/成功后替换；小规模隔离后端 `tests/api/test_training_material_freeze_replay_scope.py` **1 passed**（4 张冻结→排除 1 张→派生回执 3 张，父/子回执与成员重放一致，改变范围同请求 ID 被拒且父/子成员不变）；`vue-tsc --noEmit` 通过，`npm run build:app` 通过。**尚未核实**：CI 尚未推送查询、现场人工目视、真实现场筛选数据与完整生产验收。

## 需求 12～27 的本轮差异

| 业务范围 | 结论 | 核对记录 |
|---|---|---|
| 导航菜单、标注与审核入口 | 保持一致 | 沿用菜单名、顺序、分组和图标体系。素材与公共池正常导航仍带返回路由和滚动。正式 GT、标注和审核 Owner 沿用现有合同。 |
| 算法卡、版本指标和操作 | 发现差异 | 卡片固定四个指标位置，资格和操作独立，长文本可查看，资格原因换到整行。版本保存、Val、独立 Test 各自整理同值别名，原始或冲突字段可展开，历史及退役诊断仍可打开。 |
| 图片上传、选择和用途确认 | 发现差异 | 单一服务端确认进度、折叠网络细节，完成后展示结果及用途处理。继续使用原上传及回执身份，保留选图、重选、任务中心、查看素材、批次筛选、预标注、普通／负样本、清洗、稍后恢复。 |
| ZIP 导入任务区 | 保持一致 | 只在上方选文件区域解释禁用态，保留任务区文案、顺序、按钮、记录、空态、分页与刷新。现场合法 ZIP 灰按钮仍待复现。 |
| 训练任务、公共控件、侧栏与顶部 | 发现差异 | 正式训练页将查询、重置、刷新成组。已完成进度弱化，服务端缺失状态保留。顶部项目强调、版本和账号次要呈现，所有按钮与原操作保留。 |
| 业务弹窗、深链接与焦点 | 发现差异 | 退役诊断、算法历史、素材确认、模型交付、转换确认、标签、存储、清洗、训练辅助及视频表单居中。继续使用原有层级控制、关闭条件和路由，标注和审核工作区保持独立。 |
| 权限、未知结果与现场使用 | 尚未核实 | API 和既有 Owner 无变更。隔离回执覆盖部分失败和同 request_id 回查，真实生产权限矩阵、ZIP 现场失败与 A800 待单独核实。 |

- **2026-12-29 ZIP 上传真实修复与灰按钮排查（`e39e0345e`、`459ed3384`）**。**发现差异并修复**：新 Vue ZIP 上传对同一文件连续创建两次上传会话，现复用预取 session，保留旧续传/分片/complete/导入确认、request_id、任务与素材 Owner；补齐正式入口/旧深链接、关闭重开、拖拽、移除重选、适配慢初始化/失败恢复等回归。**保持一致**：原入口与按钮职责、Uppy/ZipImportRuntime Owner、API 路径/错误语义未改。**尚未核实**：现场灰按钮触发条件（浏览器/入口/账号/文件/失败步骤）仍待现场取证；现场上传写入未执行。
- **2026-12-29 素材库切页缓存回显/滚动恢复（`87b2e8fe1`）**。**发现差异并修复**：有已选素材时返回素材库不显示缓存页，后台刷新失败时空白，滚动未恢复；现缓存回显不再排除选中状态、缓存首屏按 return_scroll 恢复，同时选择仍须服务端修订核验、失败关闭不伪造选择；公共池入口携带 return_scroll。**保持一致**：素材筛选/分页/正式标注/删除/公共池 Owner 与原操作路径未改。**尚未核实**：现场网络/浏览器矩阵与写入型现场冒烟。
- **2026-12-29 视觉对照与 A800 候选准备**。**保持一致**：菜单名称/分组/顺序/图标体系、算法库卡片定位、训练创建/任务/报告口径、算法详情/历史/退役入口、API/权限/数据库/任务安全核心未改；A800 候选未获放行授权，准备材料见 `A800_DEPLOYMENT_CANDIDATE_20261229.md`。**尚未核实**：`87b2e8fe1` 同 SHA CI/P1Z/制品；现场 A800 预检/任务空闲/备份回退；真实 SDK/板端保持 `HARDWARE_PENDING`。

- **2026-12-29 转换单版本读取真实 SQLite 复核（`1f1dde046`）**。**发现差异并修复**：用真实 SQLite 两算法四版本夹具验证指定版本命中单版本索引、缺失仍 404、其他算法版本不被选中；回退仅在仓库实现缺少 `conversion_source_version` 能力时启用，SQLite 索引未命中不再 `read_one`；禁止项目全量 source/list 扫描。**保持一致**：API、真实缺失 404、项目隔离与远程转换准入未改。**尚未核实**：Windows spawn 夹具交 Linux CI；`ae12c2b34` 推送后 CI 查询快照为 29 条 runs 全部 queued/in_progress，尚无同 SHA 制品或通过结论。

- **2026-12-28 基线 89884943b CI 两处失败修复（`cca0ed49b`、`15f948881`）**。**发现差异并修复**：P1Z 的旧“高级筛选”折叠面板早已由常驻「算法品目」多级选择器替代（原功能是 category_ids 筛选），测试迁移到真实当前入口并保留打开/面板可见/截图/关闭/焦点断言，未延长超时或删除断言；远程转换指定算法直读的首次修复 `15f948881` 增加仅当前选中算法的权威 repository 确认回退，后由 `1f1dde046` 收口为仅仓库缺少 `conversion_source_version` 能力时回退，保留单版本快路径、真实缺失 404 和禁止项目全量扫描边界。**保持一致**：未改产品菜单、API、算法品目选择器交互、项目隔离和远程转换源准入语义。**尚未核实**：`ae12c2b34` CI 查询时为排队/进行中，P1Z 完整回归与同 SHA 制品待完成；真实 SDK/板端；Windows spawn 夹具仍待 hosted Linux CI。

- **2026-12-28 #21 图片上传活动宿主（`c82a91fe7`）**。**发现差异并修复**：图片上传会话处于 `UPLOADING` 时共享模板误用待核验门禁替换 `.uppy-host`，导致 Uppy Dashboard 被销毁、完成后/重开弹窗无上传界面；现由 `uploadBlocked=unresolved&&!uploading` 区分活动传输与真正待核验，中断/未知仍保留原请求核验按钮、Web Locks、会话身份与不重复提交。ZIP 适配器/运行时、旧深链接 `/materials/upload|/zip` 与确认/任务中心路径 **保持一致**，隔离小 ZIP 与小批图片真实入库验证通过。**尚未核实**：ZIP 按钮灰色的现场触发条件、浏览器会话与具体文件类型，及生产部署。
- **2026-12-28 #14 转换历史快照（`e8b8be054`）**。**发现差异并修复**：版本转换记录与整个算法累计训练统计现在复用 `workspace-read-cache` 的 `conversion-history` 有界快照、同请求合并和写后精确失效，热返回先显示已核对结果并后台刷新；算法库/训练任务/素材库既有快照与账号/项目清理 **保持一致**。**尚未核实**：真实隔离后端与现场所有失败/切账号/切项目场景的计时矩阵。
- **2026-12-28 #12/#15/#16/#17/#19 共享视觉与训练任务（`226ae8e57`）**。**发现差异并修复**：共享表格改为轻边线/选中与悬停层次/等宽数字，按钮统一尺寸圆角禁用/焦点，按钮与输入框显式继承既有中英文字体链，训练任务列表强化名称、状态、进度、错误摘要与操作可达性。筛选、批量、分页、任务详情/报告/暂停/恢复/取消、服务端状态口径 **保持一致**；Train/Val/Test 合同未改。**尚未核实**：受影响页面之外的独立视觉目视与生产环境。
- **2026-12-28 #13 算法版本弹窗与焦点（`4340e6e98`）**。**发现差异并修复**：详情弹窗增加算法身份/版本摘要，版本操作历史与外部退役诊断整理身份标题、独立滚动和禁用执行说明；修复嵌套历史弹窗/退役抽屉关闭后焦点不回到原触发按钮的问题（`openCatalogOperations`/`openRetirement` 复用层焦点记忆）。原触发条件、权限、作用域、点击次数、Esc 只关最上层与诊断不可执行 **保持一致**。**尚未核实**：真实外部来源权限、现场 1366×768/1440×900 人工目视。
- **2026-12-28 #18/#20 导航图标与右上角项目强调（`bf74ca746`）**。**发现差异并修复**：统一既有 Element Plus 导航图标容器/尺寸与悬停/选中层次，强调单项目与多项目当前项目；原菜单名称、顺序、分组、路由、折叠名称、键盘导航和版本/账号/刷新/退出/更多兼容入口职责 **保持一致**。**尚未核实**：现场用户若指其他区域、完整窄屏触控与工具提示现场检查。

- **Vue 训练创建与策略**。**保持一致**，原入口、项目和母模型身份、Train/Val/Test、冻结选材、确认和任务回执。**发现差异**，算法和迭代入口使用同一三步弹窗，保留旧地址；策略读写统一采用服务端账号策略。**尚未核实**，完整入口矩阵及真实训练。

- **Vue 正式标注与公共负样本**。**保持一致**，原框编辑、标注版本、正式写入、素材删除及清空项目确认。**发现差异**，公共池已选素材可整批恢复待标注，按已应用筛选可冻结最多 200 张池成员，支持排除已勾选素材并选择移出、恢复待标注或生成正式删除预检。筛选恢复复用正式标注批量纠错，响应丢失后查询原计划下待恢复版本的当前证据。删除继续由素材删除计划和任务回执承载。**尚未核实**，现场数据及完整回归。

- **算法级负样本池**。**保持一致**，成员范围、显式选择和原操作回执。**发现差异**，主筛选自动发起第一页查询，更多筛选确认后才生效，重置立即恢复默认查询。现有接口接收 `target_label` 但没有据此查询成员。**尚未核实**，现场数据及历史目标标签范围的产品语义。

- **转换创建、记录和环境**。**保持一致**，项目授权、源模型复核、精度与数值门禁、已登记资源检测编辑、归档与详情。**发现差异**，指定源直接加载，换源搜索分页，唯一已确认的寒武纪组合自动填入。版本继承链和整个算法的累计训练证据在顶部独立显示，后者单独读取。空历史导入区域隐藏，日期变化即时查询，清空筛选恢复两组默认分页。资源卡前置 SDK 和检测时间。**尚未核实**，现场历史覆盖范围、现场 SDK 及板端。

- **算法库与算力节点**。**保持一致**，卡片式算法库、原节点操作与令牌回执。**发现差异**，品目在筛选按钮下展开多级多选，保留最近使用和确认选择；节点标题右侧提供刷新和新增，卡片明确单选并自动更新，地址及版本进入详情。**尚未核实**，真实节点和全量视觉回归。

- **视频、标注清洗与标签审计**。**保持一致**，原上传、任务身份核验、素材预览、清洗决定与正式审核入口。**发现差异**，视频显示实际上传进度并可取消本地传输，切帧百分比缺失时显示未上报，失败素材支持详情切换，标签审计从服务端任务自动刷新至终态。**尚未核实**，全部任务进度覆盖与生产执行。

- **清洗结果图片入口**。**保持一致**，文件名继续打开绑定内容摘要的原图。**发现差异**，页内预览由独立按钮打开。**尚未核实**，现场数据。

- **转换页回归修正**。**保持一致**，原候选筛选与分页、目标和源模型身份、检测动作与证据门禁。**发现差异**，分页候选显式按有结果条件渲染，读取成功且无项目源时显示空态，资源卡压缩间距以保留首屏检测动作。**尚未核实**，现场 SDK 和板端验证。

- **42.24.615 Vue 转换候选保存**。**保持一致**，保留候选新增、已登记资源编辑、手工编辑和原服务端重核。**发现差异**，窗口打开后候选失效将在发送前拦截，窗内提示重新读取并保留备注。**尚未核实**，现场节点和真实远程环境。

- **42.24.615 旧版转换发现候选有效期**。**保持一致**，保留候选入口、手工新增与编辑、既有保存头和服务端重核。**发现差异**，旧版在打开配置窗和提交两处拦截过期或失效候选，保留在途填写内容。**尚未核实**，现场节点和真实远程环境。

- **42.24.615 Vue 正式标注队列**。**保持一致**，保留原素材入口、显式勾选队列、正式保存、返回筛选、页码和滚动恢复。**发现差异**，单张入口的队列读取沿用素材页的正负样本分类。**尚未核实**，现场数据和完整浏览器矩阵。

- **42.24.615 Vue 素材直达筛选**。**保持一致**，保留原快捷标签、数据集与批次筛选、服务端统计、分页和正式标注返回。**发现差异**，链接携带且未由当前快捷标签表示的标注条件会应用到列表和统计，可通过已应用筛选单独移除。**尚未核实**，现场数据及其他浏览器。

- **42.24.615 Vue 训练算法选择**。**保持一致**，保留无算法时的内嵌选择、已有算法时的切换弹窗、服务端项目分页、回车搜索、当前算法禁选和创建入口。**发现差异**，翻页使用已提交的查询，输入框内的新关键字提交后才作用于第一页。**尚未核实**，完整权限矩阵及全站视觉。

- **42.24.615 Vue 训练创建确认**。**保持一致**，保留三步创建、Train/Val/Test 口径、历史与冻结引用、创建前校验和原任务身份核验。**发现差异**，提交在途保持确认窗，明确拒绝在窗内显示原因，结果待核验关闭确认窗并聚焦原任务核验，只有真实冻结引用可复制。**尚未核实**，真实训练与生产环境。

- **42.24.615 Vue 转换环境只读发现**。**保持一致**，沿用 v66 只读请求、来源限定、分页和 SDK 建议，资源编辑与 Agent 草稿仍走原 v39 保存入口。**发现差异**，完整重新读取会取消旧来源重试，两个独立资源的重试结果可以分别合并。**尚未核实**，真实远程 SDK 与板端。

- **42.24.615 转换资源卡片**。**保持一致**，保留发现、显式检测、只读回执、芯片精度证据、配置编辑和资源删除确认，内置资源仍不可编辑或删除。**发现差异**，窄屏状态概览按可用宽度换列，保持标签可读。**尚未核实**，全站视觉及真实 SDK、板端。

- **42.24.615 转换插件目录与历史状态**。**保持一致**，原插件信息、转换历史、详情、诊断、筛选请求及只读数据来源。**发现差异**，RKNN 与寒武纪插件目录在缺证据时提示待核验，Vue 历史显示板端待验证和具体阶段，旧版增加寒武纪目标与环境不可用筛选。**尚未核实**，真实 SDK、板端与全站视觉。

- **42.24.615 转换详情交互与源模型准入**。**保持一致**，保留原转换结果、质量验证、执行日志、模态入口、原任务链接、归档下载及按项目授权。**发现差异**，详情标签可用方向、Home/End 与 Tab 键操作，待板端验证用等待色，移除重复进度读数。寒武纪不兼容 ONNX 在预览和提交时拒绝。**尚未核实**，真实 SDK、板端及全站无障碍验收。

- **42.24.615 寒武纪 MLU370-S4**。**保持一致**，沿用原转换环境、厂商芯片字典、算法版本转换、任务受理和项目鉴权下载。**发现差异**，两端新增 MagicMind 本机资源与固定编译策略。资源使用运维登记的解释器，产物可在转换记录中归档下载，详情区分离线加载和板端验收。**尚未核实**，真实 MagicMind、目标板、旧版完整业务链及正式外部交付。

- **42.24.615 转换资格与训练确认**。**保持一致**，沿用转换发现、资源检测、读取检测回执、编辑与创建入口，训练保留三步表单、核验确认和单次提交。**发现差异**，冲突的 RKNN 工具与芯片证据不再产生转换资格，资源列表刷新与只读发现的目的更清楚，窄屏创建摘要和按钮区独立。**尚未核实**，全站各页面视觉、真实 SDK、硬件及现场升级。

- **42.24.615 标注队列返回**。**保持一致**，原入口、过滤、选项、正式标注提交和回执保护沿用原合同。**发现差异**，保存使目录修订变动后，原选项需经成员与当前修订重核后恢复。**尚未核实**，现场素材、真实断网安装及完整 UI 验收。

- **42.24.615 四项补修**：**保持一致**，保留查询、过滤、分页、任务详情与历史报告入口、取消删除确认及回执身份保护，保留 SDK 工具状态和独立节点证据。**发现差异**，矮屏分页在视口内，删除菜单先恢复焦点，缺版本的 RKNN 环境没有可执行组合。**尚未核实**，1502 条 GitHub 训练墙、生产与真实 SDK/板端。

## 2026-12-24 增量《转换环境全端能力发现与跨页面UIUX整改》批次1

- **第148轮后独立验收修复（LOCALLY_VERIFIED局部）**：POST Agent候选必须锁内按当前环境/授权/时效/矩阵重算且全量节点非首页限制；部分坏芯片矩阵仅丢弃未知芯片、有证据组合与健康节点保留；ONNX有效期按runtime/heartbeat而非RKNN探针；来源级文件/注册表失败覆盖整个来源，双端保留兄弟失败、可见原因/影响范围/安全重试且不扩请求范围。RKNN内置探针仍无逐芯片精度可信证据→不可选/检测missing保留，未猜；审批方案见handoff。未改调度安全核心、写入协议/持久化绑定/版本/保护文档。
- **第148轮后独立验收续修（LOCALLY_VERIFIED局部）**：整源失败重试按scope来源组回填失败状态（含host/configured Python/remote live），不覆盖其它范围；无关无ID损坏行保留原失败并要求重新读取，只有真正空响应才成功无候选；ONNX环境身份有补测；节点点击选择/忙时拒切/切节点清旧回执修复合规。保留现有操作入口、权限、错误语义和历史数据/green流程；P0-3与真实SDK/硬件/PG/生产/CI仍未验。
- **第168轮后独立验收增量（LOCALLY_VERIFIED局部）**：Agent实际连接模式/解释器/SDK观测身份与原手工/ONNX/历史已检入口保留；RKNN缺矩阵单芯片旧汇总兼容保留，显式空/坏/冲突不再放行；重试按钮/摘要/失败行/scope/恢复列表两端一致，真实旧static/index高级菜单入口保留；节点刷新不清普通网络错误快照、仅权威移除/403清旧选择回执，不静默改选、不删一次性token/UNKNOWN恢复语义。质量中心/训练默认/正负样本默认入口及其他产品决策未动。
- **42.24.615 A–G联合返修（`d1e376668`,`2be32edcf`,`6e1e143ac`,`0d9b407b0`,`d7e627aa3`,`fb1bbfec0`）**：**发现差异并修复**——A 训练详情在报告叠层后同文档 hash 跳页再打开的同一 Esc 被 Element Plus FocusTrap paused 残留阻止；仅在新打开任务时重建 detail 实例，报告叠层/单次 Esc/焦点归还/锁/URL/cursor 原合同保留。B/C 切换运行位置/解释器/工具链等身份变更仍继承旧逐芯片矩阵/版本/发现候选、且未来时间被当0有效；现观察字段完整失效、探测替换不继承、过去/过期/未来/时区/缺字段按既有合同区分，手工配置/密钥引用/纯备注编辑/独立ONNX/健康节点/合法单芯片组合保留。D 工具检测通过被误标“实际可运行”；现分离工具状态与可确认组合、无组合只显示待核验，首屏压缩后检测/读取入口首屏可达，旧 static 同源标记补齐；未改筛选/分页/只读发现/编辑删除/检测加载合同。E 甲的迟到删除回执误关乙/同ID新详情；现按发起 project/task/详情代次/token 归因，迟到仍刷新权威列表、409/503待核原身份且不重发；删除保护/批量待核验/历史只读/算法版本保护保留。F 复核 Esc/右上角关闭未确认未提交输入；现复用既有 dirty discard 确认，取消保留文本焦点锁，确认仅关复核层、POST0，遮罩/忙碌/UNKNOWN/GT/冻结Test 合同保留。G 报告首屏重复“记录为失败 · 失败”且无失败摘要/下一步；现仅去同义、保留异义完成原因和报告存在/训练失败两事实，安全摘要脱敏且无原因如实、下一步复用现有训练过程/训练溯源 tab，缺失指标紧凑、0仍0、原始证据仍可达。**保持一致**——VERSION 42.24.615、菜单/默认入口/路由/API/权限/错误语义、训练安全核心、DB schema、Workflow、Agent上报协议/探测周期未动；未操作生产/真实硬件。**尚未核实**——1500+训练墙规模仅交 CI（本机未跑）、独立目视（`vision_glance` 超时，标记 VISUAL_NOT_VERIFIED）、真实SDK/硬件/PG/Picker/正式部署、新 SHA CI/同SHA制品牌，**CI_PENDING**。
- **发布候选42.24.615四项返修（LOCALLY_VERIFIED局部）**：保留缺矩阵单芯片/显式矩阵合法路径、健康节点/独立ONNX、手工编辑/原检测/P0-3禁猜；双端其它来源和兄弟项/指定范围保持，只有被同次重试覆盖的失败组更新，主已有候选不误入恢复区；节点取消/合法编辑1次/500旧快照/删除成功提示/轮换UNKNOWN保留，只停用失效编辑表单；版本仅升42.24.615与相应缓存键，不改菜单/默认入口/安全核心/SDK/生产。
- **42.24.615 CI返修（LOCALLY_VERIFIED局部）**：旧版app/styles缓存键42.25.639仅续本轮变更资源，VERSION/UI_BUILD_VERSION独立；RKNN UI与auto-convert只改测试夹具为正式逐chip合同，业务证据不放宽，缺证据INT8/缺矩阵多芯片仍禁用/无ready；原INT8校准POST与唯一合法候选一次创建保持。发布/CI以新提交接续回执。
- **42.24.615 CI返修第二轮**：main/app/styles三入口统一缓存key42.25.639；存储测试按既有b09fd页面合同验证素材存储区域自身新增/刷新入口；training-wall仅修正后台标签页前台恢复，1500+规模/跨页/搜索/历史详情与商品界面不变。产品默认入口/安全合同未动。
- **42.24.615 CI返修第五轮（`7a2442038`,`332b9dd2a`,`2f6064534`,`4af866ec9`）**：**发现差异并修复**——场景检测详情抽屉在 Escape 关闭→leave 动画中 Enter 重开→再 Escape 最终关闭后，body `el-popup-parent--hidden` 滚动锁残留（CI trace 证实），重开/旧清理竞态为 Element Plus `useLockscreen` 的延迟状态；现仅在 el-drawer 最终 `@closed` 后、detailId 仍空且没有任何可见 `.el-overlay` 时，经共享 `modal-lock.ts` helper 清锁并清 body width；不停用 lock-scroll、不改库、不让旧关闭清掉重开抽屉或其它仍可见弹窗，原 trigger 焦点、原滚动位置和背景滚动恢复，算法嵌套弹窗的锁/宽度既有回归保持。**保持一致**——app-shell 仅测试同步（普通 0.2s/0.14s animated 断言保留，reduced-motion 改为新观测实际 computed duration 1e-05s），训练墙仅测试同步（保留可访问身份定位 legacy-only-scale、历史标题/提示、1500+、缩放、分页、搜索/报告断言），不改变菜单、默认入口、API、写回执、Train/Val/独立 Test 与安全合同。**尚未核实** 独立目视及新 SHA CI（**CI_PENDING**）。
- **42.24.615 CI返修第四轮（`e10d0e74d`,`a14887ef8`,`8bcc0ca15`；纯测试）**：**保持一致**——训练任务状态/进度仍以服务端权威为准（CANCEL_REQUESTED+100% 显示「已请求取消」「100% · 正在停止」而非成功），窄屏保留「任务 ID」列隐藏与行内详情入口，只改测试用现有选择 checkbox 锁行；报告复核仍按样本身份 key 重建，等新实例回执读取完成（表单可编辑、焦点在弹窗内）再发原 Escape；训练墙仍按 ≤1100px 隐藏任务ID列并保留「旧流程报告」行及行内详情，只把测试定位从隐藏 ID 文本改为现有「更多任务操作：legacy-only-scale」可访问身份并在同一按钮上滚动、打开对应历史任务详情。未改产品源码、菜单、默认入口、权限、写入/回执、Train/Val/独立 Test、规模/缩放/分页/只读与安全合同；**尚未核实**独立目视及新 SHA CI，**CI_PENDING**。
- **42.24.615 CI返修第三轮**：AI任务入口/样式不变，只把测试从已移除的全局区域定位迁回AI标注任务owning region；training-wall真实页面代码未改，仅测试的证据定位/计时和scroll方式调整，保留全部规模、分页、历史详情、缩放及可见性断言。产品默认入口/安全合同未动。
- **第128轮后独立增量（LOCALLY_VERIFIED局部）**：公共请求校验422不再回显input/ctx；v39拒绝编辑不再先迁移旧inline key；Agent/本机/resolve只按同工具链/芯片的逐chip精度矩阵，缺/过期/过期版本不可执行；Ascend detected_soc与显式precision统一；候选ID绑定当前观测，刷新后旧候选409而普通手工编辑保持；来源重试Vue按实际失败对象归并、旧static新增逐项重试/恢复区（仅VM）。原始保存路径/字段名/权限/调度/历史密钥不删等Owner保留；未真实硬件/生产，未将细粒度强制持久化合同扩权。
- **收尾UIUX差异（转换发现/节点，LOCALLY_VERIFIED局部）**：转换资源工具栏删除重复“转换资源”P而保留操作组；候选默认显示中文工具链/证据/本地时间（raw title可查）、失败中文标签/下一步、重复动作title；Vue/旧static SDK版本输入加观察值datalist并在项目切换清空；Vue明确区分筛选无匹配/范围无候选/全失败/当前页空；空态清除筛选重置UI条件不改业务资源。目标范围/模式预筛、来源重试保留其它已成功结果、保存前后端可选候选绑定均在原Owner；旧功能入口、字段路径、错误码和普通手工编辑保留。节点ServiceNodeCard新增键盘/点击选择操作节点、aria-current及focus-visible，summary内部按键/点击保持原生不误选；原连接/删除/轮换仍独立按钮明确触发。未独立视觉/真实缩放或旧static真实Chrome全验，不宣称整站保持通过。
- **发现差异**：新旧资源编辑器把隐藏的远程地址/API Key及非当前厂商本地路径带入保存请求；更新接口跨位置/地址/厂商仍合并旧 secret_ref。现已按运行位置及工具链白名单发字段、切换时清输入key；后端独立拒绝非法组合，只有相同remote身份+留空key才复用secret_ref，否则摘除非活引用且保留历史密钥字节。原保存/检测/历史引用Owner与API字段名/路径/响应结构未改，未删除任何密钥；未证实真实外泄。提交`f39175d25`。
- **发现差异（B）**：检测启动让读回按钮假loading、全局锁而没有各自错误；统计用runnable而筛选用raw state致unavailable/failed总组不一致、checking无选项，status缺失+detection available会被标签写“检测通过”却“当前未证实”。现已拆分启动/读回/批量loading与aria-busy/错误；统一canonical检测分类，冲突/缺字段→待核验不计通过，未通过总组含工具不可用/请求失败两子筛，新增检测中/待检测/过期/待核验筛选且匹配数/总数保留。原资源保存/检测回执/自动检测写入范围与历史保护未改。提交`11494c7e4`，Chrome新增2 passed，未改ConversionCreate选项/旧版逻辑。
- **发现差异（B-创建）**：创建转换资源选项仍只凭status，历史ready+expired/checking/failed可选，芯片/精度/目标声明缺失或冲突未阻挡；切换条件也不撤销失效资源。现显式detection必须available且与ready一致，必须有当前target/chip/precision声明证据，原因直接显示并禁用选项；变化时撤销资源并清resolve/confirmed。旧响应无detection envelope和既有resolve/提交合同保留；未修改后端权限或调度安全。提交`939d738e6`，新Chrome1 passed，旧转换选择器回归1 passed；旧版创建页未改/未跑完整。
- **发现差异（C）**：七页业务操作被共享 WorkspacePageActions Teleport 到全局顶栏，业务按钮与全局栏混放且整页定位测试不能识别。现七处移除该挂载，原按钮/事件/权限/禁用/路由回到各自操作区域（转换资源工具栏、存储源header、视觉模型panel、AI任务form、清洗header、评测历史bar、母模型资产tab header），其余分区不显示对应按钮；App.vue宿主与共享组件本体保留，不改菜单/页面职责/全局操作。提交`b09fd1112`，七页8定向Chrome通过；未做完整七页全量套件/独立视觉/窄屏。
- **发现差异（A路径指纹）**：`environment_fingerprint`原只监视python_path/tool_root/env_script，实际用户配置的ultralytics_python/paddledet_dir/paddle2onnx_path/trtexec_path/atc_path文件变化不影响周六有效快照，旧观测可继续available。现8个本机配置路径均参与文件和configuration key哈希，文件内容/状态变化即使未改资源记录也expired/local_environment_changed；只改显示名/备注仍保留原探测和合格证据、并发探测编辑fence不变。提交`df280c484`。未处理镜像/解释器入口/代理身份，未改远程/Agent能力或旧版渲染。
- **发现差异（旧版卡与检测busy）**：旧static资源卡仅按status标绿/可用，expired/checking/failed、available与unchecked冲突可误导；检测按钮无自身busy、toast仅status。现旧卡canonical状态与Vue同口径，只ready+available绿/可用，冲突→待核验，其他状态/服务错误原因可见；检测按钮aria-busy、disabled、检测中、finally恢复，按canonical结果toast。无detection旧记录保留兼容，原编辑/删除/检测端点/旧模板路径未改。提交`f88deab63`，Node VM真实函数2 passed；未跑旧版完整浏览器/筛选/三位置统一发现。
- **发现差异（远程RKNN能力读取）**：首次隔离核对显示远端detect_tools已有RKNN probe supported_chips，但health未返回、平台只读顶层导致ready空chips；SDK version被server version覆盖；旧响应缺能力仍ready。现health新增顶层芯片/精度，平台兼容既有响应的多种嵌套形状和SDK版本，required能力缺失→missing/清楚未上报，不将其用于转换选择。原health路径/ping/convert/secret未改，未执行真实远程转换。提交`e971b5d22`（测试隔离修正`90bfe9e17`），定向5 passed；未实现新读取协议/远程寒武纪执行。
- **发现差异（Agent节点池展示）**：后端对每个在线已授权节点分别返回自己的RKNN芯片/精度，环境页却只拼节点名；创建页只按汇总芯片放行，可能把甲支持A、乙支持B误解为任一组合且不告知候选节点。现环境卡逐节点展示自己芯片/精度，明确平台调度不锁单机；创建页按所选chip过滤node级证据，列合格候选节点，汇总与节点矛盾/缺node证据→待核验禁用。原调度安全核心、节点授权/心跳过滤和节点池不锁单机合同未改。提交`3065085f1`，Chrome4 passed12.6s；未真实Agent/远程执行。
- **发现差异（远程探测失败残留）**：远程RKNN连接失败或缺地址时异常更新只清chips，仍保留旧supported_precisions/version，易让后续界面看到伪能力；现两类失败清空全部推导能力与SDK版本，保留真实错误和missing，原health请求/secret不进响应不变。提交`c85cb4f78`，API3 passed0.25s。新三位置只读发现API方案只列审批件，未实施、未改旧入口写入或安全核心。
- **发现差异（远程SDK版本缺失）**：health已报chips/precisions但tools缺rknn_version时，旧实现保留顶层server版本作SDK版本。现始终用tools.rknn_version/versions.rknn_toolkit2，缺失为空，不把服务器软件版本当SDK证据；chip/precision仍按原验证结果。提交`c606943b1`，远程回归4 passed0.41s；未真实远程/执行。
- **发现差异（旧无detection记录）**：统一状态转换时遗漏旧记录无detection的status=missing/unavailable，导致被显示待核验而非不可用。现无detection回退旧status语义与旧statusPill标签，不伪造探测证据；有detection仍requires ready+available与冲突待核验。提交`823c30d40`，真实函数VM harness4 passed；未完整旧版浏览器。
- **发现差异（Agent精度组合）**：节点级过滤上一版只看chip，precision仍信resource并集，存在甲芯片A/fp16、乙芯片B/int8被拼成A/int8的误选。现按节点同时验证chip+precision，只有存在同时支持该组合的节点才列该候选；option列匹配节点并显示由平台调度不锁单机，无匹配禁用/清选。提交`5c602a538`，Chrome1 passed7.2s；未真实Agent/硬件或改变调度。
- **新批准范围（统一只读发现）**：用户正式批准新增独立v66只读接口及前后端改造；首片`d37251824`仅后端合同：raw资源直读无迁移/写缓存，local/remote映射已保存观测，Agent逐节点读注册runtime矩阵，同源双向过滤部分failures。旧v39入口/调度核心/DB schema/资源Owner未改；未接新旧页面，未实现远程新读协议执行或寒武纪执行，不把后端首片当UX/实机验收。
- **统一发现Vue首版（`3951901bb`）**：资源页新增独立只读发现区与API校验封装，按位置/芯片/精度过滤、展示三来源/证据/失败而不保存或调用检测，保持原列表/检测/保存入口不变。Chrome1 passed4.9s，未旧版UI/完整场景/真实环境。
- **发现查询变化清旧结果（`cf311e129`）**：mode/chip/precision变化即取消在途只读读取并清旧候选，防止旧结果残留误导选择；不触碰保存/检测状态。Chrome1 passed4.7s，未旧版或慢在途专项。
- **旧版只读发现入口（`61cafea16`）**：旧部署资源页增“读取环境信息”按钮/结果区调用同一v66只读合同，显示三来源候选/证据/局部failure并自有busy恢复；不调用保存/检测、不写资源列表，原检测本机工具/资源编辑/转换流程未改。VM真实函数5 passed，未完整旧版浏览器或双入口UX全流程。
- **当前宿主只读候选（`0eee27cd3`）**：新增当前平台Python未登记候选，仅元数据读、not_checked不可选、不把包元数据当已验证SDK/芯片；不改环境/资源。API2 passed0.45s，未多Python/容器真实发现。
- **发现损坏快照（`9540a24a6`）**：原始资源文件损坏不再让只读发现500丢所有源；返回局部failure、保留宿主候选并保持文件字节/mtime不变。API3 passed0.54s。
- **发现响应计数（`d1a0ee836`）**：客户端拒绝matched与items数量、counts与候选不一致的畸形响应，不再展示误导统计；正常只读显示/清旧结果保持。Chrome1 passed4.5s。
- **Agent ONNX发现候选（`3c249405a`）**：已有conversion授权在线节点现在在v66只读结果中出现ONNX候选，不因无RKNN被整体误标不可用；RKNN和ONNX分候选ID，不合并芯片。API3 passed0.40s。
- **发现文本脱敏（`4cefd17f8`）**：响应中历史消息/候选原因等递归替换旧inline api_key，避免reason透传泄漏；raw文件仍保持不变无迁移。API3 passed0.45s。
- **脱敏不破坏结构（`ebcff5a56`）**：当旧key字面量像available/local时，state/mode/counts/身份等结构字段不再被替换；人类文本仍被[redacted]。API4 passed0.45s。
- **宿主元数据失败（`323e94af8`）**：异常仅记录host_runtime_unreadable，不丢资源/Agent候选或改文件。API5 passed0.48s。
- **远程只读元数据协议（`ce584abc8`）**：remote新增独立/api/deploy/discovery仅元数据、无探测/写、空验证能力；不返回配置密钥。未平台live读取/前端接入，原health/ping/convert未改。unit2 passed0.16s。
- **v66 live远程元数据（`9d34e6de0`）**：live_remote显式选择才由服务端用secret_ref只读，新元数据候选不覆盖缓存健康证据，失败局部化；默认旧读取不变。后端测试8 passed0.87s，前端未开关、未真实远程。
- **Vue live开关（`1ff87ab40`）**：资源页只读发现checkbox默认关，显式勾选才发live_remote；切换清旧结果。Chrome1 passed4.4s，未旧版/真实远程。
- **旧版live开关（`fc29c7f95`）**：static只读发现新增默认关checkbox，仅勾选发live_remote:true；VM5 passed，未完整旧版浏览器。
- **旧版live切换旧响应（`f650fa231`）**：toggle清旧候选并废弃在途read token，迟到响应不覆盖；VM5 passed。
- **旧版发现筛选（`37f25a1dd`）**：mode/chip/precision控件按当前值组v66query，变更清旧结果；VM5 passed，未完整旧版浏览器。
- **live远程HTTP校验（`2e48cbf2c`）**：仅200接收元数据，302无效响应不再冒充成功；不跟重定向，timeout3/8。9 passed0.75s。
- **live远程路由覆盖（`76f3807d8`）**：端到端验证default不访问、显式live一次GET、secret仅header不回显；10 passed0.72s。
- **发现候选选用编辑（`d15ba6b89`）**：selectable已登记候选打开既有资源编辑dialog且取消零写；Agent/不可选/未登记不提供自动保存。Chrome1 passed4.6s。
- **旧版候选编辑（`e49e796b8`）**：static发现结果可选已登记候选提供选用编辑按钮调用既有editDeployResource，不自动保存或登记Agent/未登记宿主。VM5 passed总。
- **Agent无编辑入口（`120075e9b`）**：Chrome断言3候选仅1个已登记可编辑候选按钮，Agent selectable但无resource_id不冒充可登记/可编辑。1 passed5.2s。
- **候选ID白名单（`39719b85a`）**：旧版仅严格合法resource_id渲染编辑入口，不再清洗非法ID后可能误开其他资源；VM5 passed。
- **live响应边界（`16ef58fe6`）**：测试覆盖超64K响应体、错误server身份拒绝，未改生产。11 passed0.82s。
- **live元数据完整性（`50cf3897e`）**：缺运行环境身份不再生成空候选，fail局部保留缓存候选。11 passed0.66s。
- **live远端包白名单（`1bd424819`）**：远端元数据只允许约定包名短字符串，未知键/嵌套不进入reason；11 passed0.85s。
- **环境引用哈希（`516761eaf`）**：environment_id改稳定不可逆引用，不返回绝对解释器/路径；11 passed0.80s，未真实权限审计。
- **远程发现路由鉴权（`0ee590186`）**：TestClient验证缺Key401/正确Key200、只元数据/空能力、不触detect_tools、不泄fixture key；3 passed0.27s。
- **发现差异（等价远程URL）**：同一远程服务的尾斜杠/首尾空格被保存为新身份，留空Key编辑导致密钥引用摘除且ready探测清空。现create/update规范化URL，SDK比较和凭据沿用按规范化身份，同等地址只改格式沿用原secret/config_revision/检测；不同URL/模式仍要求重新绑定，不删除旧密钥。提交`c3d18a4c3`，API4 passed0.45s+既有回归2 passed；未真实远程/凭据。
- **尚未核实**：A剩余“候选/检测证据随地址/环境/SDK/项目变化失效与迟到响应丢弃”、旧版整页Chrome、B检测状态/统计/筛选一致、C七处顶栏按钮区域、三角色统一发现及寒武纪集成/实机；不得据本子项报新增能力完成。

## 2026-12-24 接续批次（基于 127ce6369，保持42.24.614）

- **发现差异**：Sophon TOP 参考未绑定源输出合同且 split 验证只看BMODEL↔TPU；SDK探针把官方交集行为误拒、把崩溃当能力；S6把409创建中当明确拒绝；训练背景确认跨有效业务范围残留；存储导入确认范围缺dataset_yaml且null伪造0；提示词新增/编辑/删除未知回执无客户端防重；训练测试的`derived&&variant==='frozen'`断言不可达。上述已按代码提交`3e39bb3b3`,`d204b14bd`,`3394c07f9`,`576a12780`,`264eabf56`,`01de3f93f`最小整改，具体本地证据和边界见handoff/matrix。
- **发现差异（V4 #27）**：视频任务列表/详情把缺失或null帧数归一为0；放大查看跨页后关闭未恢复原滚动和触发按钮焦点，Esc会直接关闭详情；A→B→A迟到详情回包可能覆盖当前A。现严格未知与真实0分离，放大层保留原页并恢复焦点/滚动、Esc仅关顶层，详情请求以epoch隔离；原正式人工标注/素材/数据合同与视频创建恢复链保持不变。提交`9048e9d73`，真实Chrome5 passed；未独立视觉/真实缩放。
- **发现差异（V4 #29）**：自动清洗把服务端合法部分成功 `ok:false`+已处理ID+失败项误当“回执无效”，按未知阻止或完全丢失结果；失败/部分仍可能沿用成功提示色。现按有效 `processed_ids/failed_items/deleted/deletion_plan_id` 严格区分成功、部分成功与失败：成功计数真实、部分warning/失败error且失败项不标已处理，有效响应清除pending，畸形/网络未知保留核对且不自动重写。剔除计划、确认后其余素材、删除回执与原治理去向未改。提交`007695603`，Chrome8 passed；真实worker本项未重跑、未独立目视。
- **发现差异（V4 #28）**：AI创建第二步进入在途范围核对时，点上一步未取消原校验，迟到回执仍自动跳到核第三步；预览/未知/正式创建边界混淆。现在返回即取消summary并忽略旧响应，保留原素材范围/模型标签/预览及原冻结待核验journal（可核对原冻结或放弃）；原三步、底栏、切步与最终创建唯一回执、三栏审核、候选/GT所有权不变。提交`fce54d387`，Chrome主1+相邻冻结恢复3通过；未独立目视/窄屏。
- **发现差异（V4 #30）**：标签保存请求刚发出就显示“保存结果待核对，请勿重复提交”并隐藏保存按钮，慢正常请求被误表述为未知；写成功后回读4xx又可能误清unknown。现正常慢写只显示真实loading，write明确4xx显示字段/服务错误并可改；网络/5xx/写后回读不符保留未知，点“核对保存结果”读取原标签验证，未自动重放。原编码规则/冲突定位/停用/引用统计/历史ID/长名称/统一审计入口未改。提交`a0b6ada71`，Chrome具名2 passed；未独立目视/真实缩放。
- **保持一致**：菜单名称/分组/顺序、算法库卡片、正式标注/Annotorious/GT/CandidateStore、AI三栏审核、训练三步与Train/Val/Test/冻结引用/历史隔离、任务状态与错误码/API路径/Schema、SQLite唯一写入Owner、Task执行安全核心、模型转换阈值/精度/发布门槛、存储删除/历史保护、版本号`42.24.614`均未改。
- **尚未核实**：V4 #20-21、#31-35、U1-U7未覆盖动作、B/C/D/E与41.1-41.7独立视觉/真实缩放全站签审（#27/#28/#29/#30未独立目视/缩放，#29真实worker本项未重跑，#30全标签套件未重跑）；R2/R3恢复执行入口、多依赖解析、资源预算治理及真实SDK/硬件；提示词服务端幂等协议。提示词当前仅客户端防重并持久待核验，不得报服务端幂等已完成。

## V4 P1-13（部分）：存储导入确认与扫描范围一致（2026-12-24，保持42.24.614）

- **发现差异/修复**：原确认只凭AWAITING状态，表单可改B后仍用旧task确认。现从权威投影同步范围并fail closed；source/prefix/recursive/format变化隐藏确认并提示、恢复才可用；未知确认暂停写、仅原task只读核验并按RUNNING/AWAITING/明确4xx分支；RUNNING按stage区分扫描中/建立索引中；无imported不伪造0。实际Prod提交`787b56778`,`d00a4c12e`,`6e0eca30a`,`a4562e75b`；Chrome完整套件 **11 passed39.7s**至测试`59bce9154`。仍未测关闭重开/切项目/查询失败/迟到确认/真实服务端4xx集成；P1-13部分，未整项关闭。

## V4 P1-14（部分）：提示词预览与输入一致（2026-12-24，保持42.24.614）

- **发现差异/修复**：原提示词渲染preview编辑prompt/labels后仍保留旧结果。现`AiPromptSettings.vue`watch提示词/标签立即清预览，previewEpoch+signature仅允许当前请求响应应用；保留busy preview期间表单disabled及原渲染API。真实Chrome2 passed4.6s（含原读回/删除）；提交`a6591884a`。
- **未完成/边界**：新增模板POST lost-response重试不同ID、edit/delete未知回执待核验及后端幂等合同未实施，`ai-configuration.ts`/服务层未改；P1-14不完整。未独立目视。

## V4 P1-10（部分）：显式成功mutator清背景确认（2026-12-24，保持42.24.614）

- **发现差异/部分修复**：全局身份watch/generation及标签group/checkbox事件试接均误伤合法frozen提交，已撤回。保留窄修复`5ff1ebd5d`,`804918834`,`6d59d94e0`：成功材料选择mutator、applied输出标签变化、显式splitMode change清背景确认及旧负向/诊断/排除/finalConfirm；普通参数不触发。公共池加负样本2→3旧确认先unchecked须再确认已Chrome负向`4bf57fc33`；完整native-training25 passed1.3m；新label/split仅正向回归。仍缺直接标签稳定入口、算法/base/ZIP/历史来源等与最终submit复核；P1-10部分未整体完成。

## V4 P1-12：训练策略保存/刷新竞争（2026-12-24，保持42.24.614）

- **发现差异/修复**：原PUT在途仍可刷新/恢复默认、输入仍可编辑，旧GET可覆盖rev4；dirty刷新无确认；409后旧expected_revision仍可重存，503/断网未知无冻结。现保存epoch/token绑定回执版本，保存中禁用刷新/恢复默认/输入，旧GET旧revision不应用且保留现权限/提示；普通dirty刷新先confirm；403撤可写、409锁至成功重读新版本，503/network未知显示待核验并禁写，确认重读后才按新expected_revision提交，加载失败不保旧可编辑资格。原API/defaults/CAS未改。
- **验证/边界**：真实Chrome新7例 **7 passed9.4s**覆盖暂扣PUT旧GET、dirty取消/接受、403、管理员读失败、409、503及断网；原config+precision **6 passed12.4s**；build通过；提交`9b8a4251e`。未真实训练，408/429/400/422未逐项Chrome；P1-10/13/14等仍待。

## V4 P1-11：训练策略字段级数值精度（2026-12-24，保持42.24.614）

- **发现差异/修复**：原数字输入统一float三位/time整数使weight_decay0.0005被舍入为0.001、步进提交.002，time1.5显示2/步进3。现按字段真实步长显式精度：weight_decay4(.0005)、time1(.5)、lr0 3(.001)、mosaic/fliplr/hsv_s2(.05)、degrees0(1)；原默认策略、范围、null/0语义、后端与字段入口不变，不增数值容差/新API。
- **验证/边界**：真实Chrome新2例 **2 passed9.1s**覆盖快速/完整/复杂×首次/迭代六组合初始、输入/上下键/Tab、保存重读、恢复默认，以及time null为空/0数值0/0.5小时。原配置回归 **4 passed6.3s**，build通过，提交`e642e21a1`。未改真实训练/发布，未独立目视；同Owner P1-12待。

## V4 Sophon第二次增补：数值证据可信性（2026-12-24，保持42.24.614）

- **发现差异/修复**：最终输出原set匹配可多对一/隐藏重复；比较只TPU与BMODEL互证未对源ONNX shape/dtype；npz能力探测只看exit0可能空比较通过；FP32 BMODEL续验带supplemental会进入FP16对照并写FP16 PASSED；诊断图片不同文件SHA但预处理张量相同仍重复计数。现`bind_final_outputs`严格无重复、逐required唯一alias、值域全映射1:1和全actual覆盖；源ONNX合同校验分别应用TPU/BMODEL要求实际别名映射一致，否则比较前ValueError；npz探测正/负样本CSV完整性与区分；resume检候选/请求精度及FP16-only supplemental；diagnostic按tensor_sha去重保留原文件sha/覆盖/阈值。
- **验证/边界**：新增负向回归与既有套件 **167 passed4 skipped55.75s**；提交`a6c761888`。原合法单/多输出、原数值门槛/官方报告全集覆盖/FP16 FP32普通R1保留。未真实SDK/转换/硬件；动态维度只fail closed；**前端S6已补齐**：只有明确未受理400/409/413/422（非UNKNOWN）释放当前作用域旧恢复intent并回检查点，可重新选合法ONNX；网络未知/刷新/pending/一次未登记/身份冲突保留原request_id，不自动换ID或清其他记录；原接受回执路径保持。新S6真实Chrome **3 passed8.3s**，原恢复Spec合计 **6 passed13.1s**，build通过，提交`19425deea`；S4/S6真实SDK与硬件未验；P1-10..14/P2-02..04等仍待。

## V4 Sophon专项：官方清理导致TPU参考丢失的任务级保留（2026-12-24，保持42.24.614）

- **发现差异**：原build_sophon在BMODEL编译/结构检查后直接file_record TPU参考；官方v1.30.2清理会删该NPZ，原mock错误假设保留。现`platform_core/sophon_runtime.py`对已审计三源码hash/版本/flag生成保留证明；`deployment_worker.py`仅证明成立时追加`--gen_test_input`，仍原输入/reference/skip_validation/阈值，未debug。未证明SDK不启用；缺/空TPU输出记CANDIDATE TPU_REFERENCE_MISSING并抛同名ConversionError，保留合法BMODEL/log，不通过validation。R1/ONNX原续验未改；R2/R3/新恢复入口/完整MLIR依赖解析未实现，不追认旧失败产物。
- **验证/边界**：新增cleanup-aware6用例 **6 passed0.84s**；原四Sophon套件 **134 passed4 skipped35.94s**；提交`7e76c00d3`。官方三源hash/取舍与后续授权验收见handoff；未真实SDK/转换/硬件，debug未启用，SDK_REAL_NOT_VERIFIED/HARDWARE_PENDING。未引入第二调度器、未修改生产/凭据/硬件/Task安全核心。

## V4 P0-02：审核转负样本池快照与提交对象一致（2026-12-24，保持42.24.614）

- **发现差异**：A预检在途切B后，响应packet仍A但确认页目标名取当前selectedAlgorithm B，确认后提交A；改算法不清confirm_absent；关闭/返回残留资格。现`NativeReviewTransfer.vue`快照绑定scope/selection/exclusions/revision/categories/algorithm/confirm_absent与request_id，显示target/categories仅来自捕获快照；变更/返回/关闭使preview与confirm资格失效，epoch/key/open拒旧响应，提交锁内复验同一快照与当前identity；算法切换/返回/重开清人工不存在确认；后端冻结/receipt/undo/GT不变。
- **真实Chrome**：新例 **1 passed8.0s** A暂扣切B、B转A不复确认、旧A响应0写；503重试、在途分类变化不继承；关闭重开与返回修改清资格；最终A两分类真双击确认仅1 POST且body与final preview exact；既有丢失响应只读核验/撤销回归 **1 passed5.6s**；build通过；1440×900图在`artifacts/test-runs/20261224-v4-p0-02-review-transfer/new4/`；提交`ec18151da`。未独立单图↔批量切换脚本、独立目视/缩放。

## V4 P0-01：AI模型与提示词容量拒绝/历史保留（2026-12-24，保持42.24.614）

- **发现差异**：`ai_configuration_service.py`新增模型/模板持锁后先写凭据等副作用再items[:100]/[:200]截断，满容丢旧且绕过保护。现同锁内前置len>=上限HTTP409明确拒新增、不创建secret/不改默认/不发布/不写；移除截断；既有更新正常、已超限集合不自动整理、正常删除保护不变。
- **验证**：内存真实service/FileLock小tests **9 passed0.31s**：99/100/101与199/200/201、失败零副作用/默认不变、更新保留、model secret_ref/prompt active reference删除仍拦截；8线程并发各恰好5接受、3拒、保留所有旧且无重复；提交`afcb9bb1c`。真实数据/凭据/HTTP呈现/独立目视未验。

## V4 P1-09：AI配置页面优先级（2026-12-24，保持42.24.614）

- **发现差异**：主页面仍有与首屏主任务无关的reference-note；已知凭据说明应贴近字段。移除主页面details/style；在编辑dialog凭据字段旁显示服务端托管/不回显/原凭据保留已冻结任务/服务端删除引用保护；在通用自动标注提示词字段旁显示参考素材ID仅随任务保存/推理只发单图。保留模型/提示词、脱敏、冻结、删除引用和启停能力。
- **真实Chrome**：新2例 **2 passed4.9s**：configured有模型/坐标确认/测试诊断配置停用删除，无旧note无假secret；dialog说明新增且不泄密；空/403/503/断网五态均不显示模型/verified假状态，恢复/清空正确；原refresh stale回归5.3s通过；2张1440×900在`artifacts/test-runs/20261224-v4-p1-09-ai-config-priorities/run3/`；提交`cf9493894`；独立目视/缩放未验。

## V4 P1-08：AI诊断样本/回执身份（2026-12-24，保持42.24.614）

- **发现差异**：file/labels/operation/model改变未失效旧sample/confirmed，本地校验失败return保留旧回执，verify/confirm不绑epoch/key。现输入identity watcher立即清preview/boxes/confirmed并提示重验；epoch+key拒绝旧异步；验证需当前revision receipt/sha；确认按当前捕获身份，仅一次尝试，未知结果禁用直到重验；不自动重发；不改后端receipt/config/GT权限合同。
- **真实Chrome**：新2例 **2 passed7.6s**，A→B、改标签、清空再验证失败、segment/matting切换全使旧预览/确认消失confirmPosts0；B重验新receipt/B sha真实dblclick只1 POST；rev1迟到响应在rev2刷新后丢弃；confirm网络abort只1次并blocked；重验后确认成功；3张1440×900在`artifacts/test-runs/20261224-v4-p1-08-diagnostics-identity/run4/`；提交`37af3f9f3`；未独立目视/缩放/真实后端。

## V4 P1-07：质量覆盖率真正取图片计数（2026-12-24，保持42.24.614）

- **发现差异**：label_images缺失回退label_counts把框数当覆盖图数；zero images0时服务端默认overall30/部分100会被当有效分数。现只读label_images；异常计数非负整数≤images否则响应错误；允许cross-label合计>images不截断；缺图计数/零分母不冒充，0覆盖保留0.0%；images0明示无素材且默认非质量结论，隐藏有效分/图，折叠原始默认值仅参考。API/算法未改。
- **真实Chrome**：新计数用例+zero真实形状+全suite **4 passed9.9s**；原overview/quality **4 passed12.6s**；change images1 label_images1 vs label_counts3显示1/100；双标签各1不截总；missing不显示计数；异常count2>images1/negative均拒绝保旧后恢复；zero30无图表/有效分、raw30保留；4张1440×900在`artifacts/test-runs/20261224-v4-p1-07-quality-counts/final2/`；提交`ce95724b0`；未独立目视/缩放/真实zero service。

## V4 清洗长列表翻页失败可发现性（2026-12-24，保持42.24.614）

- **发现差异**：清洗复核20行/页长表滚到分页后第2页读取503，原resultError/旧结果提示/retryResult位于表格上方视口外。现仅将同错误块样式设为sticky（top=App header+间距，z-index3、背景/边框/阴影），仍单DOM同状态，旧页结果、选择/暂停动作、identity/retry与零写请求合同不变。
- **真实Chrome**：原具名用例扩展验证scrollY>200时真实点第2页后error panel bbox完全在900px视口内、retry按钮toBeInViewport、第1页旧行保留且操作disabled；同identity重试回到第2页。before/stale/recovered三张1440×900连续截图在`artifacts/test-runs/20261224-v4-cleaning-sticky-failure/run1/...`；1 passed4.0s+整套4 passed11.5s；build通过；提交`6c274d926`。未独立目视/真实125/150；审计tab另错误区域未新增。

## V4 P2-01：标签统一在途/未知/读取原任务状态反馈（2026-12-24，保持42.24.614）

- **发现差异**：单busy让开始统一与读取已有任务同时loading，initial pending导致慢POST时提前显示待核warning。现拆creating/recovering/cancelling，保留unify_pending先持久化与原identity/start恢复/CAS/actor；主按钮仅creating loading，待核区仅pending且非creating；未知503/断网回待核，recovering读原任务只读按钮loading+info+input disabled，409清pending可重试；已受理active/取消cancelling各自反馈。
- **真实Chrome**：正常dblclick慢POST仍POST1（无待核/无读按钮）；503后待核与恢复入口非loading；读original暂扣仅读取按钮loading/主不loading+原因读取中，成功后task待结束状态/posts1。409键盘Enter重试总POST2/受理1；网络abort后reload仍待核且POST1、original读取0→读取恢复。更新5张1440×900改后图/2JSON在`artifacts/test-runs/20261224-v4-p2-01-label-unify-state/`；label-management全9 passed16.7s；native-cleaning去disabled绕过后目标1 passed3.6s；build通过；提交`c3e4d2245`。已移除两文件共5处强制disabled click，保留正常交互/真实disabled/0写入断言；未独立目视/缩放。

## V4 P1-05：算法编辑弹窗内焦点与顶层保护（2026-12-24，保持42.24.614）

- **发现差异**：Element Plus Dropdown关闭时把焦点还给原更多按钮，晚于Dialog trap聚焦顶层editor，导致新/卡片单层或详情叠层中Tab/Shift+Tab进入背景。仅改`Algorithms.vue`编辑dialog生命周期：`@open`一次性0ms settle+`@opened`；当active不在可见editor或落于disabled control（保存中）时聚焦第一个enabled内部控件或dialog容器；inside enabled不抢焦点。watch(saving)复用settle；timer卸载清理；无全局keydown/轮询。原进入来源/保存/加载/只读/Esc/焦点归还/滚动锁合同不变。
- **真实Chrome**：新具名例 **1 passed10.5s**，44快照/155 focus事件证明新、卡片慢读/loaded、503、只读、详情双层和保存中均focus inEditor；14 Tab循环回起点+8 ShiftTab与详情10混合键全inside；详情editor Esc后detail/触发器为真实opener，card编辑Esc后overlays0/卡片更多focused；保存中PUT暂扣Esc不关、active editor内DIV、回执1后关闭。改前GPT `review-c90dd1c40-interactions.json`；改后7张1440×900/timeline/trace6,374,110B在`artifacts/test-runs/20261224-v4-p1-05-algorithm-focus/final-trace/...`；原单层/CRUD/ U3回归（U3 8.9s，reduced wait300后原1e-05s断言通过）；build通过；提交`88d5118e6`。
- **尚未核实**：独立目视与真实125/150；新算法初始焦点是dialog容器而非输入框；全站其他弹出层；加载/503沿用原只读标题，本项不改。

## V4 P1-06/B3/41.6：质量中心真实评分/解读/陈旧与竞态保护（2026-12-23，保持42.24.614）

- **发现差异**：前端旧类型按count/score/warnings读取真实响应images/overall_score/radar/suggestions导致标题丢数、解释/权重/建议缺失；检查与素材错误/重试混淆；旧质检失败未在结果旁标陈旧；检查入口缺busy.check即时guard；同key的A-B-A晚到需代际隔离。现保留原API/QualityAnalysisService/ECharts与质量中心导航，只最小前端适配及展示：标题请求数+实际返回数；综合0–100/服务端权重；六维原radar解释、建议；标签覆盖实际返回分母且0/缺失清晰；无可靠时间不展示；错误分别重试各自对象；旧值陈旧/在途标注；scope变化清除取消；同步防重+checkEpoch。
- **真实Chrome/后端**：真实隔离QualityAnalysisService四素材7.5s（overall85，六维75/100/100/100/100/0，labels2/2/0，suggestions2，4 IDs/max4，canvas1126×220）；新3例9.4s覆盖dblclick一请求、首检/失败保旧/陈旧/在途/重试新值、legacy/无标签/无有效评分/空结果/异常/恢复、A暂扣在切B之后释放隔离及A-B-A旧A1在新A2在途时释放隔离；原overview/quality4例14.0s；build通过；提交`b52d89096`。改前review图1440×900，改后5图与JSON在`artifacts/test-runs/20261223-v4-p1-06-quality-chart/`。`DSH-V4.md`缺失；独立目视/真实125%/150%未核实，41.6仅本地图形化证据。

## V4 B2/B3 真实体验 #4/#5：训练三步创建与质量返回验证边界（2026-12-23，保持42.24.614）

- **B2 保持一致/已本地定向验证**：既有`native-training` overlay真点击选择素材/三类步骤下一步→上一步→下一步→确认创建，摘要与优先级37保真；确认核验前0 POST、确认后1 POST、详情同ID、返回任务列表/reload不重放；mixed混合摘要与组2张通过。**2 passed 10.0s**，无代码改动；真实后端创建/全部错误定位/独立视觉尚未核实。
- **B3 部分验证**：既有overview/quality联动+scope返回通过（**4 passed 12.3s**）：同75 coverage、真实失败链接、过滤器/cursor/reload/返回scroll、双触发去重、A迟到隔离与B切换。缺口如实保留：未点击“检查本页素材”触发真实ECharts `QualityCheckChart`/label_images列表，也未推进41.6图形化或独立视觉；本项不能记完成。

## V4 B1 真实体验 #3：素材到正式标注再返回原位（2026-12-23，保持42.24.614）

- **保持一致/验证复用**：隔离真实后端跑 `desktop Vue opens the exact selected annotation queue and restores selection` **1 passed（7.3s）**：筛选3卡→勾2→底栏“已选2张”→键盘焦点“批量标注”Enter保留scroll96→队列仅这2张按顺序→editor无错位旧框/保留GT版本与形状→下一张无第一张旧框→上一张原URL和原框→reload队列保留→返回素材库2选/outside不选/scroll96/GT原version2/box不变/0GT写；r23 JSON status VERIFIED/gt_write_requests[]。P1-03真实用例连续键盘、类别person→vehicle、画新框保存、删框自动保存、回执/形状反馈通过；共同支持B1高频操作/类别/保存/焦点/原位恢复。证据 `artifacts/test-runs/20261223-v4-b1-material-annotation/regression/`；无新增产品代码。
- **尚未核实**：现代画布空间仅保留1440/1280截图供GPT目视，未计算面积阈值；无独立视觉/真实125/150；B2/B3仍待。

## V4 U2 真实体验 #2：标签统一主按钮禁用原因与单次受理（2026-12-23，保持42.24.614）

- **保持一致/补足**：`LabelUnify.vue`原按钮disabled无理由；新增startBlockReason派生canStart并显示role=status/title：提交/核对中、影响预览中、创建结果待核对、当前统一任务未结束、需读已有任务、缺来源标签、超过50、缺目标、缺预览。提交慢时loading+disabled；pending/active期间控制禁用；不改变创建/恢复/任务身份/CAS/取消合同或Post路径。
- **真实Chrome**：慢POST held，2次点击尝试（真实click+一次解除disabled后click）POST仅1，loading/disabled/原因；503后保unify_pending/sources/target，按钮仍disabled，强行click仍POST1；读original不重放并进入active。409后error/清pending/使能，手动重试总POST2/受理1。新两例4.1s+3.7s，整套label-management **8 passed（15.3s）**；构建通过；改后2张1440×900和observations JSON在`artifacts/test-runs/20261223-v4-u2-primary-label-unify/slow2/...`；提交`39e377e21`。
- **尚未核实**：其它业务主按钮、真实后端、独立目视与真实125/150缩放；本项无改前截图。

## V4 U3/U5：正式场景检测详情抽屉可恢复/焦点/锁/动效（2026-12-23，保持42.24.614）

- **发现差异**：原抽屉慢读只有无标签skeleton，失败alert无重试按钮；关闭仅清detailId，未在退场期提前把焦点还给真实opener，无法键盘反向重开。现open保存event.currentTarget仅用于真实行内详情按钮；retryDetail重调不覆盖opener；close后nextTick仅未重开时focus(opener,preventScroll)；慢读role=status+原skeleton、失败alert+重试按钮，取消/保存/详情数据合同未变。
- **真实Chrome**：1440×900慢读held→status/焦点在overlay/body锁/滚轮scroll不变→内容；三轮开关焦点恢复；leave-active时Enter反向重开、300ms后仍开/锁在；两连503重试仍alert+button，第三请求成功恢复。原正常详情例回归。**7.9s单例+8.1s全spec**；构建通过；trace8,080,381B/JSON20,462B/3张1440×900改后图在`artifacts/test-runs/20261223-v4-u3-scenario-detail-drawer/final2/...`；提交`f80ed5138`。
- **尚未核实**：无改前图；真实125/150缩放；全站其他抽屉/动作；独立目视由GPT。

## V4 P1-04 续：质量中心return_scroll身份绑定（2026-12-23，保持42.24.614）

- **发现差异/原缺陷**：原pendingScroll标量被首次失败保留后，筛选切换的新范围成功会错滚动旧420；已改keyed entry `{key:[projectId,tab,filter,cursor],top}`并在identity变更watch清除。成功消费只在key匹配；nextTick及rAF callback内再校验return key/issues key/data key。原normal return恢复、URL过滤/cursor/钻取back不变。
- **真实Chrome**：1280×720 pending503 retry恢复420；filter切all/cursor切首批/project p→q均0；观测JSON与五张改后图在`artifacts/test-runs/20261223-v4-p1-04-return-scroll-identity/final/`；新例 **5.4s**（final5.5s），quality centre三例 **11.2s**；构建通过；提交`7148ec2a2`。
- **尚未核实**：reviewer未提供改前截图，本轮只有改后图；tab切换独立场景未单独截图（由同一个key+watch处理）；独立目视/真实125/150缩放；无生产/API合同改动。

## V4 P1-03 续：正式标注原图失败恢复分离（2026-12-23，保持42.24.614）

- **发现差异/原缺陷**：`AnnotationEditor.vue`将原图加载404与组件mount失败共用mountError；点“重试组件”清错后因naturalWidth0 silent return，界面仅剩读取中且无重试，原图请求不增。
- **保持一致/修复**：新增imageError，原图失败显示原“原图读取失败，请重新载入。”且仅沿context.actions.reload重载；mountError保留“重试组件”能力；`mount()` receiver imageError guard；invalidate在新context/image/retry/卸载时正确处理两态。FormalAnnotationEditor epoch reload、保存/草稿/CAS/未知回执/AI候选编辑合同不改。
- **真实Chrome（隔离真实后端）**：目标formal annotation用例连续两次404→错误/重新载入按钮/no重试组件/old boxes0/no GT write，请求1→2；解除再重新载入请求3成功image100/画框enabled/0框；切回第一张1旧框恢复；AI候选共享回归通过。**11.2s +3.5s**；构建通过；改前/改后图在handoff路径；提交`6a51c6409`。
- **尚未核实**：组件init异常后“重试组件”成功/连续失败动态夹具；独立视觉/真实125/150；AI候选原图错误场景未新增专项，仅共享回归。

## V4 P1-01 续：算法弹窗进入来源分层与body锁复核（2026-12-23，保持42.24.614）

- **发现差异/原缺陷**：`Algorithms.vue`详情dialog条件含editor态使新增/卡片基本编辑都多开无对象“未命名算法”详情。现`edit(id,fromDetail)`显式记录来源；top新增、卡片更多→基本编辑为单editor层，仅详情→基本编辑保留底详情叠editor。仍沿用原dialog v-model/Esc/焦点/保存链。
- **保持一致**：详情关闭/焦点归还/版本/删除/外部发布/算法保存合同、具体操作入口不变。原U3 interrupted transitions/nested用例通过。
- **App全局清锁复核**：阅读`App.vue`及实际测试：240ms timer到期先看可见`.el-overlay`；detail+editor时Esc仅关editor，等待300ms后body lock仍在，注入的width=321px模拟另一holder原宽也未被清除；最后全关闭才清hidden class/width。未发现可复现误清，未改/扩大该全局兜底。
- **真实Chrome**：新单/双层来源用例 **1 passed（6.3s）**；U3扩展delay/width探针 **1 passed（8.6s）**；canonical CRUD **1 passed（11.2s）**；改前图`artifacts/test-runs/review-5987879-add.png`，改后3张1440×900图在`artifacts/test-runs/20261223-v4-p1-01-algorithm-dialog-layer/new/`；提交`826a3a176`。
- **尚未核实**：独立目视、真实125%/150%、所有非Element Plus遮罩/body原宽；其他U3/U5场景仍待。

## V4 P1-02 续：自动清洗复核结果失败与操作guard（2026-12-23，保持42.24.614）

- **发现差异/原缺陷**：首次result503时错误/重试被隐藏在`detail`条件内；page2失败仍按旧成功`resultPage`判current，旧页action未暂停；retry固定page1。GPT三张1440×900改前截图 `artifacts/test-runs/review-5987879-cleaning-first-fail.png`/`...stale.png`/`...page-fail.png`。
- **保持一致**：拆开`resultData`与`resultRequest`真身份（task/page/review/issue），失败data保留但按实际请求精准retry；首次错误独立可见；旧数据标明上次成功/本次请求页；`resultCurrent`非loading/error且请求=数据=当前selector，一键保留/预检删除/提交删除/行勾选handler同步守卫；原linkedDelete既有计划/回执/未知恢复、确认其余、CAS/actor、真实删除合同未改。
- **真实Chrome**：首503→同身份重试page1；页1选1→page2 503→旧页保护+强制解除disabled点击仍0dialog0mutate→精确page2重试成功；快速filter切换旧success晚到被丢弃；切换任务后旧503不串错误。整套 **4 passed（11.8s）**；改后三张1440×900截图在 `artifacts/test-runs/20261223-v4-p1-02-result-identity/final/`；提交 `fe94774fd`。
- **尚未核实**：独立目视/真实125/150缩放/连续多点/issue_code筛选失败未穷举；沿用既有真实后端删除计划与回执证据，不做生产/硬件验收。

## V4 U2 补证：标签审计样例读取期间aria-busy动态验证（2026-12-23，保持42.24.614）

- 对`e611a4334`的`busy||samplePending`绑定补真实Chrome夹具：已完成审计任务→问题报告→暂扣samples GET；点击查看样例期间面板aria-busy="true"，放行回到"false"，dialog历史样例保持可见，samples读取1次。无产品代码新增。
- 定向 **1 passed（3.8s）**，整套 **6 passed（15.1s）**；证据 `artifacts/test-runs/20261223-v4-u2-label-audit-sample-aria-busy/`；测试提交 `3ef73a51c`。
- **尚未核实**：实机辅助技术朗读、其它区域、独立视觉；未推送。

## V4 U2 续：AI任务列表region aria-busy加载语义（2026-12-23，保持42.24.614）

- `AiTasks.vue`根region绑定`:aria-busy="reads.busy.tasks"`，只反映列表读取，不与详情轮询/手动loading混用；未改v60 reader/cursor/status/身份/详情/动作合同。
- **真实Chrome**：暂扣tasks GET期间按钮is-loading/disabled且region aria-busy="true"，放行恢复enabled后"false"，空列表保持；定向 **1 passed（3.8s）**，整套 **4 passed（10.1s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-u2-ai-tasks-aria-busy/`；提交 `f53cdfd8e`。
- **尚未核实**：详情/动作区域aria-busy、其它区域/实机AT/视觉；未推送。

## V4 U2 续：训练日志region aria-busy加载语义（2026-12-23，保持42.24.614）

- `TrainingTasks.vue`日志section绑定`:aria-busy="reads.busy.log"`，复用真实读取态；未改日志API/旧内容保留/错误重读合同。
- **真实Chrome**：暂扣日志GET期间region aria-busy="true"，成功放行/按钮enabled后"false"，原旧日志/503/重试仍过；定向 **1 passed（5.2s）**，整套 **6 passed（11.8s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-u2-training-log-aria-busy/`；提交 `3e6eb3bc5`。
- **尚未核实**：训练详情其它区域、全站其它loading/实机AT/视觉；未推送。

## V4 U2 续：算力节点总览根region aria-busy加载语义（2026-12-23，保持42.24.614）

- `ServiceNodesOverview.vue`根region绑定`:aria-busy="busy||!!actionBusy||nodeSaving"`，聚合列表读取/节点动作/保存态；未改读/筛选/取消/陈旧/轮换/新增编辑删除合同或布局。
- **真实Chrome**：800ms刷新在途根region aria-busy="true"，完成enabled后"false"，原筛选/取消/陈旧恢复通过；定向 **1 passed（5.0s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-u2-service-nodes-aria-busy/`；提交 `ab477ceec`。
- **尚未核实**：actionBusy/nodeSaving合并仅由绑定推导未逐动作动态量测，其它区域/实机AT/视觉；未推送。

## V4 U2 续：存储管理根区域aria-busy加载语义（2026-12-23，保持42.24.614）

- `StorageManagement.vue`根section绑定`:aria-busy="loading||busy||artifactsLoading||usageLoading"`，聚合原真实态；未改API/写/门控/错误/陈旧/归档行为。
- **真实Chrome**：来源刷新暂扣与归档配置刷新暂扣时根region aria-busy="true"，成功放行后"false"，原503陈旧/恢复与归档宽度断言仍过；定向 **1 passed（4.6s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-u2-storage-aria-busy/`；提交 `bc9bce76f`。
- **尚未核实**：usageLoading/busy写入只由绑定推导未逐一动态量测；其它区域/实机AT/视觉；未推送。

## V4 U2 续：标签审计面板区域aria-busy加载语义（2026-12-23，保持42.24.614）

- `LabelAudit.vue`根section绑定`:aria-busy="busy||samplePending"`，复用原busy与样例读取态；未改busy归属、样例/身份/取消/写/布局。
- **真实Chrome**：暂扣manual-history GET期间region aria-busy="true"，成功恢复/按钮enabled后aria-busy="false"；next/latest/任务刷新等原流程过。定向 **1 passed（4.5s）**，整套 **5 passed（14.6s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-u2-label-audit-aria-busy/`；提交 `e611a4334`。
- **尚未核实**：samplePending的aria busy仅由绑定推导未动态量测；其它区域/实机AT朗读/真实worker视觉；未推送。

## V4 U2 续：AI视觉模型面板aria-busy加载语义（2026-12-23，保持42.24.614）

- `AiConfiguration.vue`视觉模型面板根绑定`:aria-busy="loadingModels"`，沿用真实刷新状态；无新状态/API/保存删除/诊断/提示词改动。
- **真实Chrome**：暂扣models GET期间aria-busy="true"，成功换新且刷新按钮is-loading清除并enabled后aria-busy="false"；定向 **1 passed（6.1s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-u2-ai-model-aria-busy/`；提交 `7d2f3db62`。
- **尚未核实**：其它区域aria-busy、实机辅助技术朗读与独立视觉；未推送。

## V4 U2 续：AI提示词面板aria-busy加载语义（2026-12-23，保持42.24.614）

- `AiPromptSettings.vue`面板根绑定`:aria-busy="loading"`，沿用父层真实读取态，无新状态/API/保存删除预览改动。
- **真实Chrome**：暂扣重试GET期间aria-busy="true"，成功换新并清error/stale后aria-busy="false"且重试按钮仅成功后消失；定向 **1 passed（6.3s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-u2-ai-prompt-aria-busy/`；提交 `8c28b684c`。
- **尚未核实**：其它区域aria-busy、实机辅助技术朗读与独立视觉；未推送。

## V4 U2 续：AI提示词失败上下文保留与重试loading（2026-12-23，保持42.24.614）

- `AiConfiguration.reloadPrompts`原开始即清`promptLoadError`，导致错误区/重试按钮在重试期间卸载；改为保留旧错误直到成功响应才清，失败仍旧错，旧rows/stale提示保留。`AiPromptSettings.vue`重试补共享Refresh图标和父loading，宽度稳定；不改提示词API/保存删除预览或模型读取。
- **真实Chrome**：错误恢复路径暂扣重试GET，验证重试按钮is-loading/disabled、加载前/中宽度差≤1px，放行后新模板替换、error/stale清零、重试按钮仅在成功后消失；定向 **1 passed（5.9s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-u2-ai-prompt-retry-loading/final2/`；提交 `abf127b7f`。
- **尚未核实**：提示词保存/删除/预览、全站其余按钮与独立视觉；未推送。

## V4 U2 续：标签审计历史翻页按方向loading（2026-12-23，保持42.24.614）

- `LabelAudit.vue`“更早记录/返回最新”原直接run/readHistory仅共享busy禁用无独立loading。新增`manualHistoryNavigation`及`navigateHistory(direction)`，防重入/与页头手动刷新互斥，内部复用run/readHistory并在finally复位；补共享Refresh图标与各自方向loading。未改cursor/read API/审计写/取消/重试合同。
- **真实Chrome**：先展开折叠的审计记录面板并设next_cursor，分别暂扣next、latest GET，验证is-loading/disabled、加载前/中宽度差≤1px、放行恢复与回最新按钮消失，历史读取4次；定向 **1 passed（4.3s）**，整套 **5 passed（14.8s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-u2-label-audit-history-nav-loading/final3/`、`.../full/`；提交 `46e7a961e`。
- **尚未核实**：折叠summary、样例/审计写按钮、真实worker与独立视觉；未推送。

## V4 U2 续：存储管理刷新归档配置loading/单飞（2026-12-23，保持42.24.614）

- `StorageManagement.vue` `readArtifactStorage`原无loading/单飞，按钮无图标/loading；新增`artifactsLoading` guard+finally复位，补共享Refresh图标与`:loading`。不改原API/错误/身份/abort，不改存储源/生命周期/导入界面。
- **真实Chrome**：切换到产物归档节后暂扣model-artifacts/config GET，验证is-loading/disabled、加载前/中宽度差≤1px、释放恢复enabled，归档读取2次；定向 **1 passed（5.3s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-u2-storage-artifact-refresh-loading/final2/`；提交 `4b5368c2a`。
- **尚未核实**：归档写/校验、其它section动作与独立视觉；未推送。

## V4 U2 续：节点总览刷新节点统一真实loading（2026-12-23，保持42.24.614）

- `ServiceNodesOverview.vue`“刷新节点”原忙时换字“读取中…”并disabled，无图标/is-loading及宽度变化。改为固定文字+共享Refresh图标+`:loading="busy"`，完成后恢复；未改节点load/本地filter/返回取消/陈旧提示/节点管理写合同。
- **真实Chrome**：800ms延迟刷新期间断言is-loading/disabled、加载前/中宽度差≤1px，完成后清除loading/enabled；定向 **1 passed（5.7s）**，整套 **4 passed（7.6s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-u2-service-nodes-refresh-loading/`；提交 `cffeb7451`。
- **尚未核实**：节点写操作/轮换/测试按钮、真实节点硬件与独立视觉；未推送。

## V4 U2 续：外部发布页刷新聚合并行读取的loading（2026-12-23，保持42.24.614）

- `ExternalPublish.vue`独立页“刷新”原无图标/loading/防重入；补共享Refresh图标、`refreshingAll`手动状态与重入guard，watcher聚合`reads.busy.algorithms||versions||publication`三读取全部清除后复位。先误用busy.status被真实Chrome检查发现，已改为publication。refreshAll触发的三读取、embedded模式及对账/发布写合同未改。
- **真实Chrome**：对账后暂扣publication状态GET，点击刷新按钮验证is-loading/disabled、加载前/中宽度差≤1px、放行恢复enabled且状态读取增加、0发布写；定向 **1 passed（3.8s）**，整套 **2 passed（5.9s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-u2-external-publish-refresh-loading/final2/`、`.../full/`；提交 `2484db4cc`。
- **尚未核实**：嵌入dialog模式、单个读操作触发的loading边界、全站其它按钮与独立视觉；未推送。

## V4 U2 补证：AI任务详情静默轮询不显示手动loading（2026-12-23，保持42.24.614）

- 对`d261a53f9`的`manualDetailRefreshing`隔离追加真实Chrome验证：详情任务转RUNNING后实际等待2秒并暂扣自动轮询GET，在`detailBusy`为真时按钮无is-loading且enabled；放行后detail读取共4次。不动产品代码，原手动loading/宽度/恢复流程仍过。
- 定向 **1 passed（7.7s）**，整套 **4 passed（9.8s）**；证据 `artifacts/test-runs/20261223-v4-u2-ai-detail-poll-scope/`；测试提交 `926145668`。
- **尚未核实**：全站其他按钮/视觉；未推送。

## V4 U2 续：标签审计任务状态仅手动loading（2026-12-23，保持42.24.614）

- `LabelAudit.vue`任务行“刷新状态”原仅共享busy禁用且无loading。新增仅手动`manualTaskRefreshing`与`refreshTaskState`包装，仍委托readTask/run读取当前task_id，防重入/finally复位；按钮补共享Refresh图标/loading，保留disabled busy。未改审计/修复写入、cancel/retry/unknown/身份合同。
- **真实Chrome**：审计夹具注入RUNNING任务，暂扣其material-batches GET，点击刷新状态验证is-loading/disabled、加载前/中宽度差≤1px，放行恢复enabled及任务状态保持；定向 **1 passed（3.9s）**，整套 **5 passed（12.5s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-u2-label-audit-task-loading/`；提交 `c4ae5a5a1`。
- **尚未核实**：样例/更早/下一页、审计/修复/取消/重试按钮、真实worker与独立视觉；未推送。

## V4 U2 续：标签审计刷新任务记录仅手动loading（2026-12-23，保持42.24.614）

- `LabelAudit.vue`“刷新任务记录”原仅共享busy禁用，busy也覆盖审计运行/取消/修复，不能直接冒充刷新加载。新增仅手动置真/防重入的`manualHistoryRefreshing`与`refreshHistory`包装，内部仍走`run(()=>readHistory())`保留原busy/error/emit/guard，finally复位；补共享Refresh图标与`:loading`。未改任何审计/修复写入、记录读取、取消、未知/身份合同。
- **真实Chrome**：新增审计tab夹具暂扣material-batches历史GET，验证按钮is-loading/disabled、加载前/中宽度差≤1px、放行恢复enabled，历史读取2次；定向 **1 passed（3.9s）**，整套 **5 passed（14.0s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-u2-label-audit-refresh-loading/`；提交 `c778a9abd`。
- **尚未核实**：同组件“刷新状态”、样例/下一页、审计/修复写按钮及全站其它按钮/视觉；未推送。

## V4 U2 续：AI任务详情手动刷新进度loading（2026-12-23，保持42.24.614）

- `AiTasks.vue` 详情“刷新进度”原无图标/loading；补共享Refresh图标，并用仅手动置真的`manualDetailRefreshing`+refreshDetail防重入/复位，避免2秒静默轮询共用detailBusy造成按钮闪spinner。未改loadDetail自动poll、错误、动作/列表/路由。
- **真实Chrome**：新增AWAITING_CONFIRMATION详情用例，暂扣详情GET后点击，按钮is-loading/disabled、加载前/中宽度差≤1px、释放恢复enabled与任务名、详情请求2次；定向 **1 passed（4.2s）**，整套 **4 passed（6.4s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-u2-ai-task-detail-refresh-loading/`；提交 `d261a53f9`。
- **尚未核实**：运行中任务2秒静默轮询不触发手动标志的动态验证；全站其他按钮/视觉；未推送。

## V4 U2 续：训练素材选择器刷新按钮按读取态loading（2026-12-23，保持42.24.614）

- `TrainingMaterialPicker.vue` 刷新原仅由合并busy(loading/bulk/confirm)禁用且无loading。补共享Refresh图标，`:loading="s.loading"`只反映读取，`:disabled="s.bulkPending||s.confirmPending"`保留批量/确认防重入，loading自动disable。未改reload、Draft owner、reference、分页、清选/确认合同。
- **真实Chrome**：暂扣`/training-materials` GET验证刷新按钮is-loading/disabled、加载前/中宽度差≤1px、放行恢复enabled且可见行保持、原picker全链继续通过；定向 **1 passed（7.6s）**，整套 **4 passed（8.1s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-u2-training-picker-refresh-loading/`；提交 `2f4467669`。
- **尚未核实**：批量/确认态按钮仍按要求disabled，未当作loading；全站其它按钮/视觉；未推送。

## V4 U2 续：标签统一任务手动刷新状态loading（2026-12-23，保持42.24.614）

- `LabelUnify.vue` “刷新状态”原仅绑定`busy`（创建/恢复使用，不覆盖readTask）且无图标。新增仅手动刷新置真的`refreshing`与`manualRefresh`防重入，按钮补Refresh图标和`:loading=refreshing`；2秒静默读取保持不闪现，原busy、任务身份/源标签/目标/日志/cancel/恢复语义不变。
- **真实Chrome**：暂扣merge-1任务GET，断言is-loading/disabled、加载前/中宽度差≤1px、放行收到CANCELLED显示已取消并恢复enabled；原创建1次/取消1次/日志链接/恢复不重复提交均通过。定向 **1 passed（7.7s）**，整套 **4 passed（16.7s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-u2-label-unify-refresh-loading/final2/`、`.../full/`；提交 `7ebeff5b5`。
- **尚未核实**：完整性审计/历史修复等其它标签按钮、全站其它按钮与独立视觉；未推送。

## V4 U2 续：训练详情刷新日志按钮真实loading（2026-12-23，保持42.24.614）

- `TrainingTasks.vue` 详情日志“刷新日志”原只有加载文字无按钮loading/图标；补共享Refresh图标并绑`:loading="reads.busy.log"`，在途spinner/disabled/宽度稳定，完成后恢复；仍同一`loadLog`调用，旧日志/错误/read-only合同未改。真实Chrome暂扣日志GET验证is-loading/disabled、宽度差≤1px、放行后旧日志保留/503错误/重试清错换新；定向 **1 passed（4.4s）**，整套 **6 passed（10.3s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-u2-training-log-refresh-loading/`；提交 `0eb7fbd59`。
- **尚未核实**：详情刷新详情/自动轮询、全站其他按钮与独立视觉；未推送。

## V4 U2 续：版本转换历史刷新按钮真实loading（2026-12-23，保持42.24.614）

- `ConversionHistory.vue` 刷新原仅disabled无图标loading。补共享Refresh图标并改`:loading="reads.busy.history"`；仍调用同一`load(true)`保持force刷新、旧快照/错误、分页/筛选/权重状态及只读诊断。真实Chrome暂扣v42 deployments GET，验证is-loading/disabled、加载前/中宽度差≤1px、放行恢复enabled且首屏105条/后续分页详情证据仍过；定向 **1 passed（6.2s）**，整套 **2 passed（7.5s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-u2-conversion-history-refresh-loading/`；提交 `e8428427b`。
- **尚未核实**：external-imports/weights小重试、分页并发、全站其他按钮与独立视觉；未推送。

## V4 U2 续：模型资产“刷新版本”延迟加载补证（2026-12-23，保持42.24.614）

- 对`c51a0dd24`已补的版本刷新按钮追加真实Chrome延迟版本列表GET：在成功显示两个当前版本后点击，按钮is-loading并disabled，加载前/中宽度差≤1px；释放后恢复enabled与两行当前版本。只改夹具/测试，无新增产品行为；原详情/证据/转换/交付回归仍通过。定向 **1 passed（7.9s）**，整套 **2 passed（7.8s）**；证据 `artifacts/test-runs/20261223-v4-u2-model-versions-refresh-loading/`；提交 `0aa7a130e`。
- **尚未核实**：全站其它按钮/视觉与生产；未推送。

## V4 U2 续：模型资产刷新算法/版本按钮真实loading（2026-12-23，保持42.24.614）

- `ModelAssets.vue` 两按钮原仅有disabled无图标loading；补共享Refresh图标并分别绑定 `reads.busy.algorithms`/`reads.busy.versions`，版本仍保留`:disabled="!selected"`。在途spinner/disabled/宽度稳定，完成后恢复；未改API/项目隔离/版本懒加载/筛选/详情/转换或交付入口。
- **真实Chrome**：扩展model-browse项目切换/拒绝用例，暂扣项目q算法GET并设403，断言is-loading/disabled、加载前/中宽度差≤1px，解除后保留403错误且解除拒绝重刷恢复新项目算法；定向 **1 passed（4.1s）**，整套 **2 passed（7.3s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-u2-model-assets-refresh-loading/`；提交 `c51a0dd24`。
- **尚未核实**：版本刷新按钮单独延迟量测、其他按钮与独立视觉；未推送。

## V4 U2 续：AI标注任务列表刷新按钮真实loading（2026-12-23，保持42.24.614）

- `AiTasks.vue`列表“刷新任务列表”原仅disabled且无前置图标；补共享Refresh图标并绑定`:loading="reads.busy.tasks"`，在途同槽图标换spinner/disabled/宽度稳定，完成后恢复。未改cursor/status查询、v60 read API、行点击/详情或陈旧/取消语义。
- **真实Chrome**：扩展native-ai-tasks身份拒绝/空列表用例，暂扣下一次list GET并断言is-loading/disabled、宽度差≤1px及释放恢复；定向 **1 passed（3.7s）**，整套 **3 passed（5.6s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-u2-ai-tasks-refresh-loading/`；提交 `9ad1a50a6`。
- **尚未核实**：详情“刷新进度”、自动轮询、全站其他按钮与独立视觉；未推送。

## V4 U2 续：训练任务刷新图标按钮真实loading（2026-12-23，保持42.24.614）

- `TrainingTasks.vue` Refresh图标按钮原无loading/disabled；绑`:loading="reads.busy.tasks"`，列表读取在途同槽图标变spinner并disabled、宽度稳定，完成后恢复。未改refresh调用、筛选/详情读取、取消/错误/陈旧合同。
- **真实Chrome**：扩展initial/empty/failed refresh用例并暂扣下一次tasks GET，断言is-loading/disabled/宽度差≤1px/释放恢复，随后原503旧空列表/重试清错仍过；**1 passed（3.9s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-u2-training-refresh-loading/final/`；提交 `592512789`。
- **尚未核实**：并行详情loading、该spec全部用例、全站其他按钮和独立视觉；未推送。

## V4 U2 续：厂商/芯片字典刷新按钮真实loading与宽度稳定（2026-12-23，保持42.24.614）

- `CatalogPreview.vue` 两个共用模板的刷新按钮原仅disabled且无前置图标；补共享Refresh图标并绑定`:loading="view.busy[entity]"`，loading时同槽图标换spinner且disable/宽度稳定，完成后恢复；芯片区无厂商选择的disabled条件保留。未改catalog API/store/权限/写入/检测。
- **真实Chrome**：扩展catalog vendor用例延迟只读刷新，验证厂商区按钮is-loading/disabled、宽度差≤1px并恢复enabled、当前厂商保持；定向 **1 passed（6.3s）**，整套 **5 passed（20.8s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-u2-catalog-refresh-loading/`；提交 `c623d79c0`。
- **尚未核实**：芯片区每按钮候选loading未单独延迟测量（同构模板/共用busy），全站其他按钮及独立视觉；未推送。

## V4 U2 续：存储管理刷新按钮真实loading与宽度稳定（2026-12-23，保持42.24.614）

- `StorageManagement.vue` 原刷新按钮已有Refresh图标但只绑disabled。现改 `:icon=Refresh :loading=loading :disabled=busy`，在途显示 spinner/is-loading且禁用、宽度稳定，完成后恢复。未改存储来源API/错误/权限/写入。真实Chrome暂扣GET验证宽度差≤1px及状态恢复，D38用例 **1 passed（3.7s）**；证据 `artifacts/test-runs/20261223-v4-u2-storage-refresh-loading/final/`；提交 `92068ab8c`。
- **尚未核实**：全站其他按钮loading组合及独立视觉；未推送。

## V4 U2：AI配置刷新按钮真实loading与宽度稳定（2026-12-23，保持42.24.614）

- 原刷新视觉模型按钮只绑定disabled，加载时无loading反馈。现补共享Refresh前置图标并绑定`:loading`，请求中变为Element Plus loading/disabled且宽度稳定，完成后恢复；未改模型API/列表语义/权限。真实Chrome延迟请求检查宽度差≤1px及状态恢复，并继续原D37全流程；用例 **1 passed（5.3s）**；证据 `artifacts/test-runs/20261223-v4-u2-ai-refresh-loading/final3/`；提交 `1c201ffd8`。
- **尚未核实**：全站所有按钮loading/disabled/focus组合及独立视觉；未推送。

## V4 D37 续：容量证据检查失败清旧成功结果（2026-12-23，保持42.24.614）

- `AiModelDiagnostics.vue` 新容量检查前先清旧瞬态 `capacity`，防止本次失败同时保留上次成功文案。失败只显示专用错误并回落到模型当前保存的 `inference_capacity`；成功清错并显示新policy/evidence。未改接口/容量判定/模型或样本合同。
- **真实Chrome**：D37 AI配置用例追加打开“模型测试与诊断”，operator_attested并发2成功→503错误且旧成功文案消失→重试恢复并清错，共3次容量检查，用例 **1 passed（4.9s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-d37-capacity-stale/final/`；提交 `a95952ef0`。
- **尚未核实**：其他诊断action失败夹具、真实模型/独立视觉；未推送。

## V4 D29 续：清洗标注质量审计失败恢复与翻页陈旧提示（2026-12-23，保持42.24.614）

- 原 `loadAudit` 错误写共享error，重试成功不清除；已有审计翻页失败仍显示旧页无标识，且没有按失败页重试。现独立 `auditError`/`auditRequestedPage`：初始失败显示独立alert和原“读取标注审计”，重试成功清错；翻页失败保留旧页并显示role=status“当前显示上次成功读取的标注质量审计（第N页）；本次读取失败，审计结果可能不是最新”，按失败页精确重试；加载中提示。`selectTask`清审计状态，generation仍防迟到。
- **真实Chrome**：native-cleaning原删除/回执流程追加审计首次503→retry、page2 503→旧页保留+陈旧提示→按page2重试，整套 **2 passed（10.8s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-d29-cleaning-audit-stale/`；提交 `9765978fe`。
- **尚未核实**：审计细节/长清单、独立视觉及真实worker其他状态；未推送。

## V4 D29 续：清洗复核范围切换的旧结果隔离（2026-12-23，保持42.24.614）

- **发现差异**：切换复核范围/问题类型时旧detail不变；新筛选读失败后界面筛选器显示新值但表内仍是上一筛选行，仍可在旧行上勾选/预检删除。现按成功结果的 `[taskId,page,reviewFilter,issueFilter]` 记录身份，加载新范围时明确“以下暂为上次结果”，失败时保留旧行但标为陈旧并提供“重试当前复核范围”；`resultCurrent` 不匹配时禁用保留全部并确认/预检删除/行勾选，成功后恢复。generation仍防迟到；未改筛选API、删除冻结/确认或原图字节合同。
- **真实Chrome**：扩展原删除流程夹具：all→suggested成功→all成功→suggested 503保留旧all行+陈旧提示+checkbox/预检禁用→重试当前范围200恢复suggested行与已选状态、启用动作→原删除/回执/确认继续通过。整套 native-cleaning **2 passed（10.2s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-d29-cleaning-result-stale/`；提交 `0f3447cfb`。
- **尚未核实**：标注质量审计tab、仅扫描/长清单、独立视觉及真实worker其他状态；未推送。

## V4 D29 续：自动清洗删除回执未知状态安全中文化（2026-12-23，保持42.24.614）

- `NativeCleaning.vue` 对回执状态trim/uppercase后映射中文；未知非空值显示“状态待核对”，空值“待核对”；raw status继续在span的title，不丢失诊断。原确认/删除/原图字节/原任务合同不变。
- **真实Chrome**：修改现有native-cleaning夹具回执状态循环，验证QUEUED/RUNNING/PARTIAL_SUCCESS/FAILED/CANCELLED/UNMAPPED_NEW全部localized+raw title；两测试 **2 passed（8.1s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-d29-cleaning-statuses/`；提交 `854f88482`。
- **尚未核实**：仅扫描/长清单/独立视觉、真实worker其他结果；未推送。

## V4 D28：AI 创建模型 radiogroup 键盘行为（2026-12-23，保持42.24.614）

- 原模型卡片只声明radiogroup/radio/aria-checked但全部Tab停靠、无方向键。现selected可见模型roving tabindex0，其余-1；当前选中的被搜索过滤走时首个可见项0；ArrowLeft/Up与Right/Down在enabled按钮间循环，调用既有chooseModel并移焦；click/选择后副作用不变。
- **真实Chrome**：既有native-ai-create全链路用例追加键盘步骤，**1 passed（7.1s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-d28-ai-create-keyboard/final2/`；提交 `6ed206d2f`。
- **尚未核实**：标签多选键盘、AI预览/审核、真实模型调用、独立视觉和缩放；未推送。

## V4 D35：厂商字典整行切换厂商（2026-12-23，保持42.24.614）

- **发现差异**：原厂商表仅名称按钮可切换厂商；点芯片数或状态单元格无响应，不符合整行切厂商。现点击厂商行中非交互单元格调用既有 choose 重载芯片；按钮/链接/菜单仍只执行自己动作（详情打开不切厂商），名称按钮键盘Enter继续可用；厂商行加pointer指针。未改分页/查询/权限/写入/检测协议。
- **真实Chrome**：新行点击/动作隔离用例 **1 passed（4.8s）**，全套 `catalog-preview.spec.ts` **5 passed（20.9s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-d35-vendor-row/`；提交 `4dfca87ff`。
- **尚未核实**：正式管理写/检测、真实硬件、独立视觉和缩放；未推送。

## V4 D40 续：同步历史只读刷新与陈旧快照标识（2026-12-23，保持42.24.614）

- `changlian-sync.ts`成功 `loadHistory` 记录 `historyUpdated`；平台对接页新增“刷新同步历史”只读按钮调用同一loadHistory，并当 `syncHistoryError&&syncHistory.length` 显示role=status“当前显示上次成功读取的同步历史快照（时间）；本次刷新失败，同步历史可能不是最新”。恢复200清错/提示、换新列表。共享状态其他消费者接口只新增property，原操作/轮询/取消/最小化合同不变。
- **真实Chrome**：首条平台分组用例新增历史503→旧sync-1/sync-2保留+陈旧提示→200清除，**1 passed（7.3s）**；整套spec **3 passed（11.2s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-d40-platform-history-stale/`；提交 `4b147efde`。
- **尚未核实**：真实外部平台、其他共享同步消费者连测、独立视觉/缩放；未推送。

## V4 D40 续：PT 下载状态显式刷新与陈旧快照标识（2026-12-23，保持42.24.614）

- 原 PT 下载状态只读分类只有首读，界面无刷新入口。新增“刷新权重状态”按钮调用同一只读接口，仅用户在点击时请求；成功记 `weightUpdated`。503保留旧分类时显示role=status陈旧提示（上次成功时间/本次失败/权重状态可能不是最新），恢复200自动清提示与错误，计数pt-a.pt等仍正确。未改下载/上传/项目隔离，也不触发转移。
- **真实Chrome**：首条平台分组用例新增该按钮失败/恢复，**1 passed（7.2s）**，完整该spec **3 passed（10.2s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-d40-platform-weight-stale/`；提交 `23e256e3f`。
- **尚未核实**：同步历史陈旧状态/刷新入口、真实外部平台/独立视觉；未推送。

## V4 D33 续：母模型资产、节点清单、安装任务陈旧快照标识（2026-12-23，保持42.24.614）

- `TrainingEnvironments.vue` 成功读取后记各自更新时间；失败保留旧数据时role=status提示上次成功时间/本次失败/可能不是最新（资产/节点清单/安装任务三类），200重读后旧提示/错误清除并换最新数据。已连同训练环境探测覆盖该页4类读取；安装uncertain阻断、取消、上传/校验、资格提示等原合同不变。
- **真实Chrome**：新三面失败恢复用例 **1 passed（10.7s）**，整套该spec **9 passed（36.1s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-d33-training-lists-stale/`；提交 `1c86f4b0f`。
- **尚未核实**：真实节点/GPU/安装硬件、独立视觉和缩放；未推送。

## V4 D33：训练环境探测刷新失败陈旧快照标识（2026-12-23，保持42.24.614）

- **发现差异**：训练环境已有探测结果后再次读取失败，旧目录/Python/GPU事实仍展示却只报读取错误，未标明可能过期。现记录 `devicesUpdated`，在 `reads.errors.devices&&devices` 时显示role=status陈旧提示；成功重读清错/更新时间并保留真实探测证据。未改设备探测、安装、取消、上传、校验或权限合同。
- **真实Chrome**：原“training environment shows the real probed directories and timestamp”已扩展503→恢复，**1 passed（7.3s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-d33-training-device-stale/final/`；提交 `908b5c900`。
- **尚未核实**：节点清单/安装任务/资产列表同类陈旧提示；安装/取消/上传/校验全套回归和真实节点/硬件/独立视觉；未推送。

## V4 D34：转换资源刷新失败陈旧快照标识（2026-12-23，保持42.24.614）

- **发现差异**：模型转换环境已有资源快照后刷新失败，旧卡片/概览仍留且操作禁用，但除通用读取错误外未说明快照陈旧。现在成功读取记 `resourcesUpdated` 并在 `reads.errors.resources&&resources.length` 显示role=status陈旧提示；恢复成功后错误、提示消失并更换新资源，header新增/资源动作重新可用。未改转换资源API/Owner、检测或字典。
- **真实Chrome**：新 app-shell 用例 **1 passed（6.3s）** 覆盖成功→503保留旧资源、动作disabled→200新资源/提示清除/动作enabled；构建通过；证据 `artifacts/test-runs/20261223-v4-d34-conversion-env-stale/final2/`；提交 `25f3a7407`。
- **尚未核实**：资源检测/删除/保存写入、厂商/芯片字典、真实转换硬件、独立视觉；未推送。

## V4 D40 续：交互日志汇总/明细陈旧快照标识（2026-12-23，保持42.24.614）

- `PlatformIntegration.vue` 新增独立 `logSummaryUpdated/logsUpdated`。刷新日志双503时旧汇总与旧日志行仍可读但分别显示role=status陈旧提示，恢复200后两条均消失；仅保留上次成功时间与可能非最新说明，原日志状态筛选/刷新按钮/响应体脱敏规则不变。另已补平台配置、交付映射、发布对账同类提示。
- **真实Chrome**：首条分组用例扩展日志失败/恢复 **1 passed（8.5s）**，整套 **3 passed（12.9s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-d40-platform-logs-stale/`；提交 `8e67351d5`。
- **尚未核实**：weightStatus/syncHistory陈旧提示、真实外部平台、独立视觉；未推送。

## V4 D40 续：交付映射/发布对账陈旧快照标识（2026-12-23，保持42.24.614）

- **补充**：`PlatformIntegration.vue` 在交付映射配置失败而仍有旧 `publish` 时显示role=status陈旧提示（本次刷新失败、映射可能不是最新）；发布对账刷新失败保留旧 `publishPending` 时显示对应对账旧快照提示。成功读取更新时间/清错后提示消失。原映射保存/开关/交付及对账只读合同不变。
- **真实Chrome**：首条分组用例新增各503→200周期 **1 passed（9.3s）**、全套 **3 passed（13.5s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-d40-platform-reads-stale/`；提交 `21b9031fb`。
- **尚未核实**：日志汇总/日志列表/权重/同步历史的陈旧提示、真实外部平台/独立视觉；未推送。

## V4 D40：平台对接平台配置刷新失败陈旧快照标识（2026-12-23，保持42.24.614）

- **发现差异**：已有成功平台config后“刷新对接配置”失败，旧配置/凭据事实仍显示，仅有读取错误没有标明快照陈旧。现在 `platformUpdated` 记录成功时间并显示role=status“当前显示上次成功读取的平台对接配置（时间）；本次刷新失败，配置可能不是最新”；恢复200清除。未改接口、平台凭据、同步/发布/日志/诊断/映射Owner。
- **真实Chrome**：在首条平台对接测试加入动态503→恢复200验证，整份 `native-platform-integration.spec.ts` **3 passed（14.5s）**，首条 `platform integration is grouped` **1 passed（10.0s）**；`npm run build --prefix frontend`通过；证据 `artifacts/test-runs/20261223-v4-d40-platform-stale/`；提交 `75b20c764`。
- **尚未核实**：publish/日志/权重/对账的同类陈旧提示、真实新畅联/外部平台、独立视觉与缩放；未推送。

## V4 D37 续：提示词模板列表刷新失败陈旧快照标识（2026-12-23，保持42.24.614）

- **一致/新增**：未改模板API/权限/保存与重试合同。父组件成功读取记 `promptsUpdated` 并传 updated；`AiPromptSettings.vue` 在 `loadError&&prompts.length` 显示 role=status陈旧提示，明示上次成功时间/本次刷新失败/可能不是最新。保存成功触发刷新503后旧模板仍保留、错误和提示可见；点重试成功清错误/提示、新模板行出现。
- **真实Chrome**：扩展D37用例 **1 passed（6.8s）**（视觉模型陈旧+恢复仍通过，新增保存模板→刷新503陈旧→重试恢复）；构建通过；证据 `artifacts/test-runs/20261223-v4-d37-prompt-stale/final3/`；提交 `a5f9458c3`。
- **尚未核实**：独立视觉/缩放、真实配置API/生产；未推送。

## V4 D38：存储来源列表读取错误分离与陈旧快照标识（2026-12-23，保持42.24.614）

- **发现差异**：来源列表读取503写入共享 `error`，后来成功重读也不清除，会一直留旧错误；旧sources保留时又无陈旧提示。现读错误独立为 readError，成功清读错并记成功时间；旧行存在时显示 role=status“当前显示上次成功读取的存储来源快照（时间）；本次刷新失败，列表可能不是最新”；写/测试连接错误仍留原 shared error，不被成功列表刷新清掉。接口/Owner/导入重扫/删除保护不变。
- **真实Chrome**：新用例 **1 passed（4.3s）** 形成成功→503保留旧行+读错/陈旧提示→200换新源并清零旧读错/提示；rescan原策略回归 **1 passed（4.5s）**；`npm run build --prefix frontend`通过；证据 `artifacts/test-runs/20261223-v4-d38-storage-stale/`；提交 `1b712d69d`。
- **尚未核实**：其他存储分区/真实对象存储/导入重扫全量/独立视觉；未推送。

## V4 D37：AI 辅助配置视觉模型列表陈旧快照标识（2026-12-23，保持42.24.614）

- **发现差异**：模型清单已有成功读取后再次刷新失败仍显示旧行却只有通用读取失败提示，未标明快照可能过期。现在保留旧行并新增 role=status“当前显示上次成功读取的视觉模型配置（时间）；本次刷新失败，列表可能不是最新”，恢复后清除。未改模型读写/API/权限/默认或测试行为。
- **真实Chrome**：新用例 **1 passed（5.3s）**（首读模型和模板可见→503旧模型保留且陈旧条出现→200新模型替换、错误和提示消失、3次读取）；`npm run build --prefix frontend`通过；证据 `artifacts/test-runs/20261223-v4-d37-ai-config-stale/final/`；提交 `e31f76b7b`。
- **尚未核实**：提示词列表刷新失败陈旧、其他配置操作、独立视觉与缩放、生产；未推送。

## V4 D31：节点只读总览刷新失败的陈旧快照标识（2026-12-23，保持42.24.614）

- **发现差异**：已有成功节点快照后再次刷新失败，旧节点卡/概览仍显示且只有错误 alert 和旧时间，用户可能误把旧数据当当前。现增加 role=status 新鲜度提示“当前显示上次成功读取的节点快照（时间）；本次刷新失败，节点列表可能不是最新”，重试成功后旧卡/提示/错误清掉。未改接口、数据、Owner、节点操作、筛选、概览口径。
- **真实Chrome**：原3组服务节点总览断言（现在含新用例）**3 passed（6.4s）**；新增先成功→503保留旧节点并标陈旧→200以新快照替换并清除；首读403清空、503、空列表原合约保持；`npm run build --prefix frontend`通过；证据 `artifacts/test-runs/20261223-v4-d31-node-stale/`；提交 `2813c6481`。
- **尚未核实**：独立视觉、真实节点/硬件、所有轮换/安装链路；无生产或凭据操作。

## V4 D29：删除回执已完成状态实测（2026-12-23，保持42.24.614，仅测试）

- 未改产品源码；真实 Chrome+真实隔离 worker 删除场景 1 passed（18.9s）确认回执显示“删除状态 已完成 · 已删除1 · 失败0”，原状态保留在 span title；原有取消删除/原计划核验/原图字节/其余确认合同保持。证据 `artifacts/test-runs/20261223-v4-d29-cleaning-receipt-status/final/`；提交 `1f2ddf363`。其余状态与长清单/独立视觉尚未核实。

## V4 B1：正式人工标注输入快捷键、类别和失败隔离补证（2026-12-23，保持42.24.614，仅测试）

- **保持一致**：未改正式标注、Annotorious、快捷键、类别、自动保存、错误语义。真实Chrome新测试1 passed（13.5s）确认输入框里的 Backspace/Delete 不会误删选中框，输入框外键盘 Delete 才删除；选择车辆后新框保存vehicle/class_id1；图片读取404时旧框/对象清空、提示可见，恢复后空画布，回到前一张仍只含person。证据 `artifacts/test-runs/20261223-v4-b1-formal-annotation/final/`；提交 `a183779c2`。
- **尚未核实**：独立视觉/缩放/硬件；既有保存冲突、未知回执、返回队列只沿用此前证据未重跑。

## V4 U3/U5：算法弹层真实叠放、Esc与焦点/滚动锁（2026-12-23，保持42.24.614）

- **发现差异并修正**：详情dialog在editor打开时先被exclusive关闭，菜单popper曾暂停detail focus trap；editor关闭后详情重开沿用paused导致下一次Esc无效。现 `Algorithms.vue` 在editor打开时保持detail挂载可见（editor z>detail），`edit()`显式记录真正的“更多操作”触发器以便焦点返回。另有退场中重开导致Element Plus滚动锁class残留：`App.vue` 在动画end后240ms仅当无任何可见 `.el-overlay` 时清除 `el-popup-parent--hidden` 与body内联width，不主动关闭任何弹层。
- **真实Chrome**：新用例 **1 passed（10.1s）**（进入中Esc、3轮快速开关、退场中Enter重开、详情+editor两层、Esc只关editor、焦点回详情菜单按钮、再Esc回标题、锁释放、reduced-motion 1e-05s 同样通过）；事件真实0.2s/0.14s各7对；截图+JSON `artifacts/test-runs/20261223-v4-u3-dialog-layer/final7/`；关联算法3条回归 **3 passed（18.0s）**；提交 `0492b064b`、`dbf986476`。
- **尚未核实**：独立视觉；其他页/抽屉连续层未全站穷举；不改API/权限/数据。

## V4 P1-05：素材卡悬停/选中几何稳定与动作受控省略（2026-12-23，保持42.24.614）

- **保持一致**：原素材库接口/总数/分页/筛选/选择集合与底栏动作、正式标注/预览/更多菜单/删除计划与历史保护、图片 contain/标注框映射/统一颜色、卡片列数/宽/密度、完整文件名与颜色/状态/框数均保持；未改触屏真实菜单与未知删除回执。无新API/权限/状态机。
- **发现差异**：桌面`.material-card-actions`默认absolute、selected改static，且实高36>原head24；真实Chrome实测选中卡高+11.98，状态行+12，文件名盒宽-102.5，邻卡同排被拉到同高，下一行与多选跨行位置随上行累移。已让head最小高32、图标热区32、所有hover-capable状态保持同一absolute模式，操作可见时仅给文件名盒内右padding104做受控省略（outer rect稳定、完整title仍可查）；无hover模式保留in-flow可达且选择/清除delta0。默认卡高228.48→236.48(+8)以换取全状态不变。
- **真实Chrome**：新状态几何测试 **1 passed（17.5s）**（默认/悬停/离开/焦点/选中/多选3/取消1/清空/触控选择清除，所有卡/图/名称/状态/动作/邻卡/grid最大差0px），原compact workflow **1 passed（22.3s）**、R2 material **1 passed（14.6s）**、native selection **1 passed（9.6s）**、real-material-delete三场景 **3 passed（49.1s）**；`npm run build --prefix frontend`通过；证据 `artifacts/test-runs/20261223-v4-p1-05-material-card/final-verified/`（7张状态截图+JSON）；提交 `75dc87025`、`e508535d2`。
- **尚未核实**：无修改前同场景截图（仅probe JSON）；未独立目视、未另测真实125%/150%zoom或真实触屏硬件；无生产/远端CI。

## V4 P1-04：标签引用证据、页头归属与刷新/行操作（2026-12-23，保持42.24.614）

- **保持一致**：v12 labels/v54 label-schema、标签写入/改名/删除回执、服务端引用保护、class_id历史身份、统一历史标签后台任务/回执/取消/恢复、标签审计入口、颜色/类别ID/别名/快捷键/编码与名称、历史停用保留计数、App全局项目/账号/导航与返回上下文均保持。未改API、权限、数据库或引用规则。
- **发现差异**：原 usageState 在字段缺失时用0纳入判断，会把部分缺失或仅一项0误报未使用；无独立统计读取失败状态；新增标签用全局动作槽、刷新无图标、编辑删除紧邻。现在四项证据完整且全0才未使用，明确正数即使用中，缺失/无效为引用数据不完整，未读取/失败独立；失败清空可见统计并由alert说明，重试恢复；四项拆分在title。新增标签回到本地h1标签管理页头（App仅该路由隐藏重复h1），刷新带Refresh图标/loading/title，编辑删除形成8px间距与危险色；数据事实/资格/接口没变。
- **真实Chrome**：`label-management.spec.ts` 全部 **4 passed（11.8s）**（原catalog流程+新证据矩阵：全缺失/两项缺失/一项缺失/仅范围引用/全0/部分正向/503失败重试/历史停用）与真实隔离后端 `label-catalog-receipt.spec.mjs` **1 passed（11.1s）**；`npm run build --prefix frontend`通过；证据 `artifacts/test-runs/20261223-v4-p1-04-labels/final-full/` 与 `.../real/`；提交 `6bc84f1fd`。
- **尚未核实**：独立目视、真实125%/150%缩放与生产现场；前端不将 scope_images 单称 confirmed_empty 引用（服务端聚合包含所有 annotation_scope）；历史停用仅保留在governance计数而非目录行。

## V4 P1-03：算法“仅看可训练”关闭态视觉与筛选身份（2026-12-23，保持42.24.614）

- **保持一致**：算法库名称/卡片定位/筛选字段顺序与原入口、未提交搜索/行业/来源草稿、toggle与训练状态下拉共用的 `filters.training_state` 与 `aria-pressed`、原 v12 list 的 query/industry/source/training_state/page 参数、分页总数/返回、清空筛选、服务端资格判定均保持；不改 API/权限/样本资格/第二份状态。
- **发现差异**：关闭态仍以低透明度灰色 Check 表达，用户可能读成已开启；补真实Chrome验收缺口：新增/强化分页、返回、无结果、503旧列表保留、重试与迟到响应不覆写断言。改为关闭时保留同一图标槽但隐藏SVG，显示当前的1.5px实线空心圆环（50%圆角），开启仍主色底白字+Check；中性悬停/按下/拖出取消/键盘focus-visible与主色按下仍共享原规则。
- **真实Chrome**：`app-shell --grep "algorithm trainable toggle"` **3 passed（9.9s）**（见handoff P1-03与矩阵第8项）；`npm run build --prefix frontend`通过；截图含关闭/悬停/按下/焦点/开启，位于 `artifacts/test-runs/20261223-v4-p1-03-trainable/final3/`；提交 `288a8777d`。
- **尚未核实**：本模型无图像输入，未独立目视；改前同图未留；真实125%/150%缩放与触控未单独测；toggle无禁用/加载业务态未虚构。

## V4 P1-02：训练任务操作列、矮视口分页与窄缩放字段可达（2026-12-23，保持42.24.614）

- **保持一致**：原列表列集合/隐藏阈值（<=1500隐藏类型/优先级/运行设备/创建时间，<=1100再隐藏任务ID）、页面导航/批量操作/详情/报告/诊断字段、v62只读任务/详情/监控/日志接口、状态词、自然耗时与ETA口径、操作回调与权限均保持；未缩小全站字号。详情仍展示队列优先级、任务类型、Worker/资源、创建时间和原始长字段，1440/125/150%验证可读。
- **发现差异**：125%/150%真实Chrome（DPR1.25/1.5，CSS1024×576/853×480，侧栏展开）窄操作列92px使按钮组溢出内容盒；min-width800时sticky footer覆盖150%首行操作按钮中心（hit落到翻页）；150%固定操作列截住“耗时”内容。已做最小修复：narrow操作列104px；sticky footer仅min-height621；<=900列密档（算法/状态/进度108/90/126），窄档118/90/140，桌面原列宽不变；耗时tooltip追加完整时长与口径。保留原默认字段策略未擅改。
- **真实Chrome**：`training-tasks-native.spec.ts` 4 passed（16.4s）覆盖1440×900、真实125%（1024×576 CSS、8.8px横滚、0根溢出）、真实150%（853×480 CSS、150.67px横滚、0根溢出），操作按钮组内完整且命中、footer在表下、表头/横滚同步、耗时cell在固定列左、详情诊断读隐藏字段；`npm run build --prefix frontend`通过。证据 `artifacts/test-runs/20261223-v4-p1-02-training-fields/final-v4/`；修复提交 `9b7ad60d5`、`6764fb9a8`。
- **尚未核实**：产品级默认字段方案未获批准（推荐A：1101–1500在算法/任务第二行显示运行设备·优先级；B全列横滚；C列配置，详见handoff P1-02）；独立视觉/真实硬件/生产未验；125/150为真实Chrome设置缩放静态Vue+隔离响应，不是生产现场。

## V4 P1-01：质量中心筛选、分页与返回身份进入 URL（2026-12-23，保持42.24.614）

- **保持一致**：质量中心原“质量概览/素材与标注/训练与评测/智能审计”主 tab 与治理入口、最长30张本页检查、v61 `quality_status`/`limit`/`reader_view`/`cursor` 接口合同、既有素材详情/正式人工标注路由与治理入口、服务端总数/next_cursor/权限、页面状态所有权均保持；未改 API、后端、权限、样本分类或入口结构。
- **发现差异**：原 filter/cursor 仅本地 ref 且 URL 仅写 tab=issues，刷新/返回丢失筛选与分页；新筛选失败后旧列表仍呈现，下钻 back 不带当前筛选/游标/scroll。已改为路由 query 权威（quality_status、cursor、tab、return_scroll），受控 tabs/select、按请求 key 限定成功快照、失败清空跨 key 旧列表、同 key 失败标陈旧、刷新忙时单飞、下钻/返回携筛选/游标且按用户点击时滚动位置恢复，非法/旧深链安全归一。未改变原操作语义与写操作。
- **真实Chrome**：真实隔离后端 `overview-tabs` 1 passed（14.3s）与隔离路由 `app-shell` 3 passed（10.0s）通过（详见 handoff P1-01、矩阵第2/26项；证据目录 `artifacts/test-runs/20261223-v4-p1-quality-state/`）。`npm run build --prefix frontend`通过。
- **尚未核实**：模型无图像输入，独立目视未做；改前同场景截图被后续重跑覆盖，未见；真实125%/150%缩放未验；待用户决定的质量中心四入口结构未改。

## V4 D29 续：原删除回执状态中文化，保留原文（2026-12-23，保持42.24.614）

- **保持一致**：回执身份、已删除/失败数及其未知占位“待核对”、原任务 GET/重试/错误语义不变；只把已知删除任务状态译为中文并把原始值放 title。
- **实际改动**：`NativeCleaning.vue` 的 linkedDelete receipt 行不再裸渲染 `removalReceipt.status`，改为 removalStatusLabel 映射；不识别状态回退原值，空则待核对。
- **验证**：build通过；现有清洗2条范围/确认用例复跑2 passed（7.6s），但本轮未直接驱动删除回执状态行，不可据此声称该映射全状态已验证，需补；不升版未触远端。

## V4 D32 补证：安全确认 Esc关闭仍零写（2026-12-23，保持42.24.614）

- **保持一致**：未改产品代码；继续保留确认前零写、取消/Esc后原资产状态与按钮恢复；仅扩大 `native-training-environments.spec.ts` 对新安全确认的关闭路径断言。
- **真实Chrome**：同一新建用例在取消→0 POST→按钮恢复之后，再打开确认并 `Escape`：弹层隐藏、verify POST仍为0、按钮仍可用；随后重开并点“开始安全校验”，verify POST恰1次并显示真实受理回执。**1 passed（5.8s）**，证据 `artifacts/test-runs/20261223-v4-d32-mother-confirm/`。未升版。
- **尚未核实**：点击X关闭/焦点自动恢复/长名窄屏视觉仍待；独立视觉未验。

## V4 D30 续：标签表单间距紧凑化（2026-12-23，保持42.24.614）

- **保持一致**：表单字段顺序/控件类型/文案/校验/提交/unknown核对/取消路径未变；仅缩小视觉间距。
- **实际整改**：`LabelEditor.vue`表单和fieldset的gap 18→12px，label内gap7→5px，颜色/快捷键两列gap18→12px；不缩小页面基础字体、不改变弹窗宽高策略。
- **真实Chrome**：`label-management` catalog用例 **1 passed（8.7s）**，此前的使用状态、前端非法→合法、服务端409贴编码字段、引用保护、删除、多视口/长名回归通过；`npm run build --prefix frontend`通过。证据 `artifacts/test-runs/20261223-v4-d30-label-compact/`。
- **尚未核实**：改前改后目视/125%/150% zoom/空项目与长错误视觉待；不升版未触远端。

## V4 D30 续：服务端编码冲突错误贴到编码字段（2026-12-23，保持42.24.614）

- **保持一致**：409错误仍取服务端真实 `browseError` 文本；不重试写、不更改 unknown状态/核对路径；重命名该字段后原错误清除，下一次提交仍照常到原 API。
- **实际整改**：`LabelEditor.vue` `codeConflict` 识别服务端返回的“标签编码已存在/重复/占用”并显示在原编码字段下同样的 `role=alert` 区域，字段 `aria-invalid=true`，顶部通用error改为不重复显示；编码输入变更立即清除旧错误并解除 invalid；未匹配的其它错误仍顶部 alert。
- **真实Chrome**：`label-management` catalog用例 **1 passed（9.0s）**：mock POST `conflict`→409 “标签编码已存在，请更换编码”，确认弹窗未误关闭、字段错误与aria-invalid命中；改为合法helmet后错误消失并继续原新增/编辑/引用拒绝/删除/多视口/长名。证据 `artifacts/test-runs/20261223-v4-d30-label-conflict/`，npm build通过。
- **未核实**：其它语言/不同服务端冲突文案的映射范围、125%/150% zoom/独立视觉；不升版未触远端。

## V4 D30 续：标签编辑器编码校验贴字段（2026-12-23，保持42.24.614）

- **保持一致**：合法编码规则/保存请求/成功核对/unknown及取消原路径不变；服务端冲突信息仍由顶部 error alert 呈现。
- **实际整改**：`LabelEditor.vue` 增加 `codeError` 计算属性，编码非空且不合法时在编码字段下用 `role=alert` 给出具体规则；el-input 同步 `aria-invalid=true`、`aria-describedby` 关联帮助和错误，合法后错误消失、aria-invalid=false；保存按钮禁用条件仍 `!valid`，不绕过服务端校验。
- **真实Chrome**：`label-management` catalog用例 **1 passed（8.6s）**，新增“9 无效编码”后 aria-invalid=true、字段错误可见、保存禁用；填合法 helmet 后 aria-invalid=false、字段错误0，并继续原新增/编辑/引用拒绝/删除/多视口/长名。证据 `artifacts/test-runs/20261223-v4-d30-label-field/`；npm build通过。
- **未核实**：服务端重名/冲突回包与字段的定位专证、紧凑间距、125%/150%zoom/独立视觉待；不升版未触远端。

## V4 D30 部分：标签目录明确“使用状态”，不把未读取引用写成未使用（2026-12-23，保持42.24.614）

- **保持一致**：标签编码/名称/颜色/别名/类别ID/快捷键、引用素材与框原始数、手动“读取引用统计”、新增/编辑/删除/引用保护/统一历史标签/审计均未改；不将未读取的引用值当0，不改删除资格服务端判定。
- **实际整改**：`Labels.vue`新增“使用状态”列，状态由现有 `usageReady + affected_images/usage_boxes` 导出：未读取→“引用未读取”（虚线中性），读取后正引用→“使用中”（primary-soft/strong），零引用→“未使用”，缺字段→“未提供”。按名称/编码/颜色/使用状态可直接扫读；原“引用素材/框”列保留。
- **真实Chrome**：`label-management` catalog用例 **1 passed（7.8s）**，新增断言初始人员统一显示“引用未读取”；点击真实读取引用统计后该行→“未使用”、作业人员→“使用中”并保留3/3；随后新增/编辑/引用保护拒绝/删除/多视口/长名等原流程仍通过。证据 `artifacts/test-runs/20261223-v4-d30-label-usage/`，npm build通过。
- **未核实**：使用状态在125%/150%真实zoom与长翻译/窄屏视觉、See conflicts/new form field errors separately still;未升版、未触碰远端。

## V4 D32：母模型安全校验二次确认交代对象/来源/动作/风险（2026-12-23，保持42.24.614）

- **保持一致**：校验 URL、POST body、accepted/asset_id/validation_status校验、未知结果只读核对、原资产资格和原 `triggers verify` 授权不变；不改 API/训练资格结论，不把受理写成通过。
- **实际整改**：`TrainingEnvironments.vue` `verifyAsset` 把二确认由单句改为 `el-message-box` 的 VNode 内容：模型名称、来源、动作（隔离环境内安全校验）、风险（占用资源/受理不等于通过/不自动取得训练资格）；确认按钮名“开始安全校验”，取消“取消”。确认前不发请求，取消/关闭原 none-return 路径保留原资产状态。
- **真实Chrome**：`native-training-environments.spec.ts` 新增用例 **1 passed（5.6s）**：mock父模型资产，点安全校验弹二次确认可见全部四类信息与原按钮；取消后确认层隐藏、verify POST数=0、按钮恢复可用；再次打开点“开始安全校验”后 verify POST恰好1次且出现已受理/回执正文；原文件7个既有用例同构建 **7 passed（17.9s）**。`npm run build --prefix frontend`通过。证据 `artifacts/test-runs/20261223-v4-d32-mother-confirm/`。
- **尚未核实**：关闭X/ESC/Esc与焦点恢复、长模型名/窄屏布局/截图及独立视觉仍待；版本保持42.24.614，未触碰远端。

## V4 U5-02 独立项：质量概览提供当前项目问题/待处理下钻入口（2026-12-23，保持42.24.614）

- **保持一致**：质量概览接口、分母、标注率/进度条口径、既有 tab 与筛选、分页、质量检查、素材详情/正式标注路由均不变；不改页面主 tab 结构或治理入口去向（仍待用户选项决定）。
- **实际整改**：`QualityCentre.vue` 质量概览在覆盖指标后新增同一项目范围的动作：“查看质量问题”（soft）→切到现有“素材与标注”tab、默认质量问题筛选并读取列表；“查看待处理”（secondary）→同 tab 的 pending_decision 筛选。通过原 `filter`、`loadIssues`、路由query，不新增接口/筛选值；两按钮在质量概览读到真实 summary 后才显示。
- **真实Chrome**：扩展隔离后端 `overview-tabs.spec.mjs` 用例 **1 passed（15.7s）**：质量概览 33% 覆盖/3张1已标注后点击“查看质量问题”，tab aria-selected=true，筛选器显示“质量问题”，并可继续选全部核对当前项目3张素材和真实 identity；后续从质量概览点击“查看待处理”同样切换素材与标注tab、筛选项为待处理并保留tab=issues URL，回归 **1 passed（13.6s）**；其它总览/高级入口/治理链接回归通过。证据 `artifacts/test-runs/20261223-v4-u5-quality-drilldown/`；npm build通过。
- **未核实**：待处理筛选结果分母/空结果/失败视觉、loading与独立视觉及主四业务入口重组仍需用户决策/后续验证；不升版、未触碰远端。

## V4 U5-01 收口：四页本地标题期的全局顶栏/间距紧凑化（2026-12-23，保持42.24.614）

- **保持一致**：全局项目/账号/刷新/退出工具、面包屑、四个本地 h1、操作组、页面数据及空白状态逻辑未改；只对已有四页本地标题路由收紧纵向间距。
- **实际整改**：`App.vue`新增 `pageOwnsTitle`复用四路由集合，`.app-header.app-header-page-title` 在桌面从64→40px高（padding-block4px）只保留精简面包屑+全局工具；素材库本地标题后 margin从16→8px，其后的 `.material-tab-row` 取消额外14px上边距（相邻兄弟规则，仅standalone本地标题时生效；嵌入式版不误伤）。
- **真实Chrome几何**：同 fixtures/1440×900/标准密度/侧栏展开，素材首卡top从上一检查点333px→304px（-29px），与本地标题引入前旧基线305px基本持平（-1px）；卡片宽222.390/高228.484不变，12卡几何/触屏/全部流程通过；vue-material-filter-visual **1 passed（25.2s）**，vue-shell-visual candidate **1 passed（11.7s）**。npm build通过。证据 `artifacts/test-runs/20261223-v4-u5-header-space/`、`...-u5-header-shell/`。
- **尚未核实**：当前首次可见图片位置连续记录/真实125%/150% zoom/独立视觉仍未；未升版，未触碰远端。

## V4 U5-01 续：算法版本行动作层级、视频局部刷新控件（2026-12-23，保持42.24.614）

- **保持一致**：版本行详情/训练报告/转换/模型交付/更多版本操作全部原入口、原禁用/权限/路由未改；视频刷新仍走原 pendingRefresh 去重与 readPage，无新请求/状态逻辑。
- **实际整改**：算法详情版本表每行原四个同样浅蓝 soft 改为仅“训练报告”保留 soft 作为主证据入口，`详情/转换/模型交付` 统一为白底细边 secondary；“更多版本操作”继续原菜单。视频切帧工具栏“刷新任务”补 Refresh 图标与 `:loading="loading"`，名称/原 ghost 权重保留，并置于本地页头下方独立工具栏而不是主标题区。
- **真实Chrome**：`experience-r2-algorithm` **1 passed（11.2s）**：新增训练报告 soft、详情/转换/模型交付 secondary 的 class断言，版本列表/转换/同步原流程全部通过；`native-video-tasks recover`两分支 **2 passed（8.3s）**：新增刷新按钮可见且有图标、仍具“刷新任务”可访问名；npm build通过。证据 `artifacts/test-runs/20261223-v4-u5-action-tier/`、`...-u5-video-refresh/`。
- **尚未核实**：版本行视觉密度/125%/150%真实zoom、刷新 loading/失败/恢复的视觉专证、独立视觉待；不升版、未触碰远端。

## V4 U5-01 续：素材选择工具与批量底栏动作层级（2026-12-23，保持42.24.614）

- **保持一致**：所有选择、反选、排除本页、全选筛选结果、清除选择、批量标注/AI预标注/质量检查/更多操作/删除回调和禁用条件不变；分页、已选范围计数、失败/恢复链未改。
- **实际整改**：选择工具中 primary级是“多选/退出多选”切换（pressed时浅蓝底+蓝字+边），高频“选择本页”用 soft、次频“反选本页”用 tertiary、低频“更多选择”用 ghost，不再一排同重。批量底栏保留“批量标注”唯一 primary；AI预标注/质量检查改 secondary；更多操作降 tertiary；删除仍 danger plain；已选数量/清除选择仍 summary。
- **真实Chrome**：`vue-material-filter-visual` **1 passed（23.8s）**，新增class层级断言覆盖选择工具/底栏按钮，仍通过底栏出现/清除、末卡避让、分页能见、12卡几何与触屏；`native-material-selection` 页级反选/排除流程 **1 passed（10.6s）**。npm build通过；截图在 `artifacts/test-runs/20261223-v4-u5-selection-hierarchy/`、`...-selection-hierarchy-flow/`。
- **尚未核实**：多选开关pressed真实颜色、独立视觉、125%/150%真实zoom/底栏跨页更多层级仍待；未升版、未触碰远端。

## V4 U5-01 密度精修：四页标题去重复说明、素材卡名称不再让出隐藏动作宽度（2026-12-23，保持42.24.614）

- **保持一致**：四页操作组/路由/按钮回调、标题语义h1、面包屑与全局上下文未变；素材卡完整文件名/动作/选择/触屏/键盘可达性、批量底栏、删除业务链保留。未改字体尺度或业务数据。
- **实际整改**：删除算法库/训练任务/素材库/视频切帧本地标题下重复标题和已有操作的职责副文案，收窄页头垂直空间。素材库在 hover-capable 环境默认让隐藏 `.material-card-actions` 脱离文档流并定位到卡片标题行右端，使文件名可用整行宽度；hover/focus-within 才显露并覆盖尾端、selected 回到行内、触屏/无hover仍按原文档流显示操作。无高度变化，单行/省略规则保持。
- **真实Chrome**：`vue-material-filter-visual`同夹具 **1 passed（24.8s）**：新增断言每张卡 `.material-card-name` 宽 > 卡宽−24（此前动作仍占横向空间时达不到）；12卡等高/等宽/无溢出、触屏菜单路径仍过。`experience-r2-material` **1 passed（14.8s）**；`real-material-delete --grep "unknown create response"` **1 passed（13.3s）**。npm build通过；证据 `artifacts/test-runs/20261223-v4-u5-density/` 及相邻 density-r2/delete。
- **尚未核实**：改前改后视觉与焦点/selected覆盖位置、125%/150%真实zoom、分页底栏更多选择权重分层仍待；未升版、未触碰远端。

## V4 P1-04 返修：可训练筛选开关与下拉草稿同源（2026-12-23，保持42.24.614）

- **保持一致**：筛选提交/清空/重置/分页/返回、URL filter 真源、服务端资格/总数仍由原 API 判定；不改数据或权限。开关语义仍为互斥切换（当前 drafting training_state 为 trainable 时点击回 all，否则设为 trainable）。
- **发现差异并修正**：`aria-pressed`/Check icon 原据 appliedFilters，而 toggle 依据 filters，导致下拉先选可训练但未提交时开关仍显示关/点击反向。现在按钮显示、装饰图标、切换方向全部同源 `filters.training_state`；提交后 filters/applied/URL/请求仍一起更新。关闭态改用次级按钮白底细边而非普通文字，Check 图标常驻（关闭灰显、开启白显），设最小稳定宽度116px，不因 icon/字重出现跳动。
- **真实 Chrome**：`app-shell.spec.ts` 原筛选用例扩为 **1 passed（8.4s）**：重置后下拉选可训练但未查询→开关 pressed 真；点击→请求 training_state=all 且 pressed 假/标签不含训练状态；已有 applied=trainable 时下拉改训练中未查询→开关 false且 applied标签仍为trainable→点击后请求恢复trainable且行业/来源草稿一直保留；toggle 宽度 selected 与初始一致；清空恢复3张且 pressed false。证据 `artifacts/test-runs/20261223-v4-p1-filter-state/`，npm build通过。
- **尚未核实**：本轮未重跑所有分页/返回/无结果/读取失败组合；视觉待验。此前 C8 首修提交及本返修共用42.24.614，不重复升版。

## V4 P1-03 返修：训练任务表 1440 可读列、阶段中文与紧凑 ETA（2026-12-23，保持42.24.614）

- **保持一致**：任务列表仍使用原 API/对象、状态/进度/耗时口径、分页、详情与恢复/停止/批量/权限合同；原有字段未删，在宽屏继续显示，较窄 width 在单元格 title 或任务详情/技术诊断可查。
- **发现差异并修正**：1440 宽时全部列总宽约1443px，固定操作列覆盖右端 ETA/创建时间；`training-tasks-native`新用例在真实Chrome 1440×900验证：表头只保留 状态/进度阶段/任务ID/耗时/预计剩余/操作，辅助 类型/优先级/运行设备/创建时间 由 compactTable 条件隐藏，总宽适配且 `scrollWidth-clientWidth<=1`，ETA header right≤操作列left。进度阶段改用新 `rowPhase`（不借用详情的全局 recovery），training显示“模型训练”、final_validation显示“最终验证”；ETA cell 精简为“待估算/不适用/约7分”，完整原因和“服务端训练 ETA”仍在 title。≤1100 CSS宽度隐藏任务ID并显示横向滑动提示；1920宽恢复所有字段。
- **验证**：真实Chrome `training-tasks-native.spec.ts --grep "training task table keeps progress"` **1 passed（4.9s）**，混合RUNNING/WAITING_RESOURCE/FAILED/SUCCEEDED四行；1440无水平溢出、进度40%·模型训练且不含`· training`、预计剩余约7分标题完整、1024/853（CSS宽度）出现滑动提示且滚到right后ETA进入视口；1920原字段齐全。原 overview 3视口×4状态用例 **1 passed（9.2s）**；截图为 `training-task-table-compact-1440x900.png`，档案 `artifacts/test-runs/20261223-v4-p1-training-table/`。`npm run build --prefix frontend`通过。
- **尚未核实**：本轮为 CSS viewport 宽度模拟而非真实浏览器zoom；真实125%/150% Chrome缩放及独立视觉仍待，未声称匹配。未触碰远端。

## V4 P1-02 返修：Element Plus 弹层内层动画与 reduced-motion 实际覆盖（2026-12-23，保持42.24.614）

- **保持一致**：不改 dialog/drawer 的遮罩、焦点、关闭回调、路由/草稿保护、业务提交状态；只在既有动画节点上覆盖时长/缓动。
- **发现差异并修正**：上一轮仅覆盖外层 `.dialog-fade-*`，Element Plus 同时对 `.el-overlay-dialog` 子节点使用独立 `dialog-fade-in/out var(--el-transition-duration)`；抽屉自身 `.el-drawer` 也有独立 transition。新增内层/子节点 duration（进入 `--ui-motion-enter`200ms、退出 `--ui-motion-fast`140ms、缓动`--ui-ease`），并将 `.el-overlay-dialog`、`.el-drawer-fade-*`、inner `.el-drawer` 纳入 reduced-motion 0ms/.01ms 覆盖。外层原来的规则保留。
- **真实 Chrome 事件验证**：`app-shell.spec.ts` monogram 用例打开算法详情并订阅 `animationstart` 实际事件：`modal-fade-in` 与外层内 `.el-overlay-dialog` 的 `dialog-fade-in` 均 actual duration `0.2s`；Esc 关闭后 `modal-fade-out` 与 `dialog-fade-out` 均 `0.14s`；事件、目标class、delay 保存为测试附件 `algorithm-dialog-motion-events.json` 于 `artifacts/test-runs/20261223-v4-p1-motion/`。同用例仍通过 Esc/焦点回原卡、动态内容、主按钮状态断言，**1 passed（6.0s）**，npm build通过。
- **尚未核实**：训练创建/任务详情抽屉的实际事件与 fast-reverse三次/滚动锁/录屏/reacted reduced-motion 独立断言仍待；`VISUAL_NOT_VERIFIED`。未尝试远端。

## V4 P1-01 返修：主按钮 active 内影级联优先级（2026-12-23，保持42.24.614）

- **保持一致**：普通/次按钮既有动效、主按钮颜色 token、禁用/loading/reduced-motion 规则与业务点击处理均未改；无位移/尺寸变化。
- **发现差异并修正**：原通用 active 选择器优先级低于后续 primary hover 规则，主按钮按住时仍保留外影。在 `workspace-controls.css` hover 规则之后追加同/更高优先级的 primary active 规则：`box-shadow: inset 0 2px 3px rgb(15 23 42 / 22%)`、`filter:brightness(.97)`，覆盖外影并即时加深。
- **真实 Chrome**：`app-shell.spec.ts` monogram 用例扩展并 **1 passed（7.0s）**：新增算法主按钮 normal rgb(49,91,232)、hover rgb(37,79,210) 且外影0 4px10px、mouse.down rgb(28,64,180)+inset且不含外影+filter .97；拖出区域时不触发点击，松开后回常态且无弹窗，按钮宽高不变；键盘 focus-visible outline solid。截图 selected/hover/mousedown/drag-out/focus 在 `artifacts/test-runs/20261223-v4-p1-primary-active/`。npm build通过。
- **尚未核实**：主按钮 disabled/加载中/失败恢复的专门截图与前次 toggle reduced-motion 之外的 primary reduced 动态检查仍待；`VISUAL_NOT_VERIFIED`。

## V4 P0-01 返修：本地页头恢复唯一 h1 与候选/基线选择器分离（2026-12-23，保持42.24.614）

- **保持一致**：不改页面数据、路由、按钮回调/权限、侧栏/项目/账号/刷新退出等全局能力；旧 legacy 与旧构建仍用其 `.app-header h1` 对照。
- **发现差异并修正**：四页迁移后本地标题为 h2，而 `vue-shell-visual.spec.mjs` 的 `.app-header h1` 不再匹配；同时 `vue-current` 直接复用 candidate 选择器对象会让旧基线被候选改选择器破坏。现在算法/训练/素材/视频本地标题恢复为页面唯一 h1（App 在这些路由不渲染 h1）；候选标题 selector 明确指向 `.algorithm-library-heading h1`，`vue-current` 独立复制且 title 保留 `.app-header h1`，`vue-before` 不动。真实缩放 geometry 的 action box 改测本地 `.algorithm-library-heading .algorithm-toolbar`，不再测量已空的全局槽。
- **验证**：真实 Chrome `vue-shell-visual.spec.mjs`（candidate，三视口/键盘/导航/项目切换）**1 passed（26.5s）**；`vue-algorithm-library-visual.spec.mjs` workflow具名视觉用例 **1 passed（18.8s）**；`experience-r2-real-zoom --grep "R2 algorithm library remains single-column"` 125%/150% **2 passed（14.5s）**。`npm run build --prefix frontend`通过。证据 `artifacts/test-runs/20261223-v4-p0-shell-heading/`、`...-p0-algorithm-visual/`、`...-p0-real-zoom/`。
- **边界**：仅定向验证，未在本地重跑全量 workflow；独立视觉/基线目录完整对照未由本模型确认，视觉仍 `VISUAL_NOT_VERIFIED`。本次是同一交付返修，不重复升版。

## V4 U4/C26：总览局部刷新同范围单飞（2026-12-23，42.24.614）

- **保持一致**：五个区域（概况/近期训练/AI 标注/失败任务/近7天趋势）各自读取仍用原 URL、scope、useReadScope 取消/迟到响应隔离与旧成功内容保留；按钮 loading/disabled、失败恢复与错误语义未改，其他区块与筛选不受影响。
- **发现差异并修正**：原连续调用同一区块 load 会取消旧请求再发出第二份相同请求。`Overview.vue` 的 `loadCore/loadTraining/loadAi/loadFailed/loadTrend` 在对应 `reads.busy[key]` 已为 true 时直接返回，不取消、不重复发。首次加载、失败后重试（busy 已清）、跨区块独立刷新仍正常。
- **真实 Chrome**：`app-shell.spec.ts` 总览质量用例的新断言在同一任务同步触发刷新概况按钮两次、第一次响应被路由挂起：仅增加 **1** 次 snapshot 请求（总数1→2不是3），按钮保持 disabled，释放后恢复 enabled；后续跳质量中心覆盖率75%与错误链接回归过，**1 passed（4.5s）**。`npm run build --prefix frontend`通过；证据 `artifacts/test-runs/20261223-v4-u4-refresh-dedupe/`。
- **尚未核实**：独立视觉和全部列表页刷新按钮的统一复验未做；125%/150%缩放等继续待；`VISUAL_NOT_VERIFIED`，未尝试远端。

## V4 U4/C25：视频切帧页头本地归属（2026-12-23，42.24.613）

- **保持一致**：切帧任务创建、待核验/原请求查询、文件重选、暂停/停止、任务详情、历史帧画廊与“查看素材库”链路均未改；刷新/查看素材库工具仍为独立工具栏。
- **实际整改**：`VideoTasks.vue` 移除 WorkspacePageActions Teleport，新增本地 `.video-tasks-heading`（h2 视频切帧 + 职责说明 + 唯一主按钮“创建切帧任务”原 disabled 状态/回调）；`App.vue` 对 video-tasks 隐藏重复全局 h1，保留应用级项目、账号、面包屑。未把列表刷新或查看素材库混入主标题动作组。
- **真实 Chrome**：`frontend/tests/native-video-tasks.spec.ts --grep "native video tasks recover"`（两分支 accepted/unregistered）**2 passed（8.1s）**：均到达视频切帧、唯一标题、创建按钮位于本地header、全局页动作槽为空；原上传创建/未知回执/刷新恢复/停止确认等业务断言继续通过。截图 `ux-video-local-heading-1440x900.png` 在 `artifacts/test-runs/20261223-v4-u4-video-heading/`。npm build通过。
- **尚未核实**：独立视觉、125%/150%缩放/窄屏和加载/禁用截图；U4 局部刷新统一及弹窗全态仍待。

## V4 U4/C25：素材库本地页头、动作归属与密度分段控件（2026-12-23，42.24.612）

- **保持一致**：素材状态 tabs、上传/更多操作（含全部九项下拉入口）、筛选、布局/密度/显示标注框、卡片选择/批量底栏/分页/删改标注 Owner 均保留；嵌入式 `MaterialLibrary` 的默认顶部动作 fallback 与其它页面调用不变。
- **实际整改**：`MaterialLibrary.vue` standalone 新增本地 `.material-library-heading`（h2 素材库+说明+ `#actions` 插槽本地动作），之前只有 tab row 右侧动作；该插槽保留原上传素材主按钮与更多操作菜单，移除 `Materials.vue` 的 WorkspacePageActions Teleport；`App.vue` 对 materials 隐藏重复 h1，保留全局项目/账号/面包屑。网格/列表、大图/标准/紧凑由各按钮组改为有底框的整体分段控件：neutral 容器2px内距/30px按钮，选中白底细蓝边+轻阴影，hover浅蓝，无布局位移。
- **真实 Chrome**：`vue-material-filter-visual` **1 passed（22.8s）**（1440×900，本地唯一素材库标题、上传/更多在本地 header、全局页动作槽为空、density-controls 背景 #f2f5fa/选中 white、原多密度布局+触屏回归通过）；`experience-r2-material` 更新定位后 **1 passed（14.9s）**；`experience-r2-algorithm` 更新到算法本地 header 后 **1 passed（9.3s）**。截图/输出 `artifacts/test-runs/20261223-v4-u4-materials-heading/` 等。`npm run build --prefix frontend` 通过。
- **尚未核实**：视频切帧页页头归属未改；独立视觉、125%/150%缩放、窄屏/加载/禁用状态待验。未触碰远端。

## V4 U4/C25：训练任务页头本地动作归属（2026-12-23，42.24.611）

- **保持一致**：训练任务的原新建训练/批量操作回调、aria-pressed、管理态/批量忙禁用、所有筛选分页、任务详情/恢复/停止/失败处理、状态分组与权限不变；其他页共用 WorkspacePageActions 保留。
- **实际整改**：`TrainingTasks.vue` 移除该页全局 Teleport，新增本地 `.training-tasks-heading`（h2 训练任务+说明+含主按钮新建训练、次按钮批量操作的 `.task-page-actions`）；`App.vue` 对 training-tasks 路由隐藏重复全局 h1，保留应用上下文/面包屑。训练列表筛选仍独立工具栏；批量已选栏、弹窗底部仍归各自区域。
- **真实 Chrome**：`training-tasks-native.spec.ts` “native training stop...”用例在 1440×900 验证唯一标题、新建训练/批量按钮位于本地header、全局页动作槽为空，随后同用例完整任务停止确认/不误报CANCEL_REQUESTED/重加载仍有状态，**1 passed（4.7s）**，截图 `ux-training-local-heading-1440x900.png` 在 `artifacts/test-runs/20261223-v4-u4-training-heading/`。npm build通过。
- **尚未核实**：独立视觉/125%/150%缩放/窄屏；素材库、视频切帧的 U4 页头归属、局部刷新统一与弹窗全态继续。

## V4 B1 第18项：素材卡有效密度优化（2026-12-23，42.24.610）

- **保持一致**：12 张同夹具卡片同排等宽、全行等高、动作/标注/更多/多选入口、完整文件名 title、键盘/触屏可达、批量底栏与末卡避让、删除/正式标注/Owner 均保留；未改服务端素材/标注字段。
- **实际整改**：`MaterialLibrary.vue` 将动作从 `.material-card-meta` 第二行移到新的 `.material-card-head`，与文件名同排：名称保持可见并弹性截断，动作桌面透明但保留横向占位防悬停跳动；meta 只留紧凑状态+框数。copy padding 降为6/8/7px、gap2，卡片高度减少不再留动作空行。桌面默认仍不显示动作，hover/focus-within/selected/触屏显隐规则保留。
- **真实 Chrome 验证**：同 isolated fixture 的 `vue-material-filter-visual` **1 passed（22.9s）**：12卡等宽/等高/无溢出/无 grid 滚动； touchdown identity/menu/clean close 仍过；`experience-r2-material` hover+keyboard **1 passed（14.9s）**；真实删除 `unknown create response...` **1 passed（16.3s）**。匹配的 1440×900 标准密度侧栏展开、第一张同坐标/同宽：改前高266.984px→改后240.484px（减少26.5px，约10%）；宽均222.391px。几何JSON与截图：`artifacts/test-runs/20261223-v4-b1-density/`（改前同夹具 `artifacts/test-runs/20261222-v4-b1/after-filter-visual/`）。
- **尚未核实**：`VISUAL_NOT_VERIFIED`（改前改后目视）、125/150%缩放和跨浏览器；其他删除/跨页选择场景未全量重跑。无远端操作。

## V4 B3：总览六指标主次层次（2026-12-23，42.24.609）

- **保持一致**：六项指标原数值、口径、来源、刷新/失败保留/恢复逻辑全部未改；只调整呈现顺序/视觉权重，不新增业务指标。
- **发现差异并修正**：六项原为等权网格。现将标注进度三类“标注率/已标注/素材”列为首屏主组：主蓝顶边、浅蓝底、dd 28px；库存辅助“标注框/算法总数/数据集”为次组：中性顶边、dd 20px。DOM 标签顺序同步，指标还是同一 `<dl aria-label="项目生产指标">`。
- **验证**：真实 Chrome 隔离后端 `overview-tabs.spec.mjs` 原用例扩展，labels顺序与核心/次组 class/font-size（28px vs20px）通过，**1 passed（13.2s）**；刷新失败保留/恢复、质量中心链路继续通过；npm build通过。截图在 `artifacts/test-runs/20261223-v4-b3-overview-hierarchy/`（`overview-formal-material-denominator.png`）。
- **尚未核实**：成功/运行/异常任务混合的小型图未补，跨项目迟到响应隔离未在本轮独立验证；独立视觉 `VISUAL_NOT_VERIFIED`。未触碰远端。

## V4 B3：质量业务状态中文化、用途缺失与总览无失败中性态（2026-12-23，42.24.608）

- **保持一致**：质量中心列表真实行长/筛选分页/素材详情/标注入口/质量检查与写入 Owner均不变；总览指标/任务加载、刷新、错误与重试逻辑不变。未改变报告断言或后端字段。
- **发现差异并修正**：质量中心原“标注状态/用途”直接显示英文原值或空白。现标注状态映射 annotated→已标注、unannotated→未标注、confirmed_empty→已确认无目标、partial→范围不完整、needs_review→待审核；未知非空→状态待核验、真实缺失→未提供（title 说明服务端未提供），用途 train/val/test/unassigned→训练/验证/独立测试/未分配，缺失→未提供。总览失败区仅在确有失败行时使用 danger 层，空行显示“当前读取范围内没有待处理失败任务。”紧凑说明且不使用红色标题（原 `has-failures` 条件）。
- **本地验证**：真实 Chrome 隔离后端 `overview-tabs` 用例 **1 passed（13.8s）**：空失败区无 has-failures 类且显示中性空提示；已标注的 overview-1.png 显示“已标注”且 split 真实缺失显示“未提供”；overview-2.png 显示“未标注”；后续筛选/刷新/高级入口回归仍过。`npm run build --prefix frontend` 通过。证据 `artifacts/test-runs/20261223-v4-b3-states-overview/`。
- **尚未核实**：未知非空标注状态、更多用途/删除用途的截图，总览成功/运行/异常混合图与 6 指标核心/次要层次视觉仍待；`VISUAL_NOT_VERIFIED`，未触碰远端。

## V4 C9：算法信息弹窗业务概览/技术字段分层（2026-12-23，42.24.607）

- **保持一致**：算法名称、状态、当前版本、训练/更多操作、版本表与所有既有版本操作、对话框关闭路由/焦点归还都不变；仅调整信息呈现层级。
- **发现差异并修正**：首屏原无独立中文业务状态，raw 算法 ID/更新时间默认展开。现在标题缺名回退“未命名算法”，业务概览显示 `WorkspaceStatus`（中文状态）与类型/当前版本/模型版本数/框架；`details.algorithm-metadata` 改名为“技术信息”且默认收起，原始 ID/更新/外部标识按需展开。真实 Chrome 断言业务状态/当前版本缺失、技术原始ID收起隐藏→展开可见→再收起隐藏、Esc关闭焦点回原算法卡、缺名对象仍能打开“未命名算法”对话框：**1 passed（5.8s）**，证据 `artifacts/test-runs/20261223-v4-c9-algorithm-dialog/`。`npm run build --prefix frontend` 通过。
- **尚未核实**：独立视觉待 GPT/用户；长名称/缺失指标/多对象细节及弹窗动效录屏仍待继续。

## V4 C6/U4：算法库页头动作归属修正（2026-12-23，42.24.606）

- **保持一致**：算法标题文本、算法卡片结构/版本/训练入口、同步与新增回调、禁写待核状态、筛选工具栏及分页 API 全部保留；其他页仍使用 App 共用 `WorkspacePageActions` 插槽，无删减。
- **发现差异并修正**：原算法库“同步畅联云/新增算法”经 Teleport 放在全局 app-title-row，与项目/账号上下文混排，且页面无本地标题。现在 `Algorithms.vue` 本地 `<header class=algorithm-library-heading>` 内提供 h2 标题、简短职责说明及操作组（次级同步 + 主新增），并移除该页的全局 Teleport；`App.vue` 对 algorithms 路由不再渲染重复全局 h1，保留面包屑/项目/账号/刷新/更多/退出等应用上下文。
- **真实 Chrome 验证**：1440×900 新用例段验证页面只有一个“算法库”标题、同步/新增在本地 header 且位于 header 边界、`#workspace-page-actions .el-button` 为0、C8 筛选/按压状态回归仍通过 **1 passed（6.3s）**；`npm run build --prefix frontend` 通过。截图 `ux-algorithm-local-heading-1440x900.png` 在 `artifacts/test-runs/20261223-v4-c6-library-header/`。
- **尚未核实/未完成**：125%/150%缩放、窄屏换行视觉、加载/禁用/失败状态截图与独立目视；`VISUAL_NOT_VERIFIED`。其他页 U4 归属、C9、弹窗继续保持待办。

## V4 C7/U4 公共页头：单合法项目收起冗余选择器（2026-12-23，42.24.605）

- **保持一致**：项目身份、当前路由、`projectChange` 切换、多项目下拉及无权限/未列出路由重定向保持；所有项目请求仍用原 `projectId`，未改 API 或会话 Owner。全局顶栏只保留应用级上下文。
- **发现差异并修正**：`App.vue` 仅当读取完成、非 `checking`、非 `invalidated`、无访问失败且服务端项目列表恰好1个并与当前路由一致时，显示带文件夹图标的静态项目身份（`role=status`、aria-label当前项目、title全名）替代 `<el-select>`；加载中、访问失败、多项目、空/无权限保留原选择器与原错误展示。访问重查失败时不清空原项目名，成功后清除错误并恢复单空间收起；其他全局头部控件不变。
- **本地验证**：真实 Chrome 隔离 HTTP：C8 同一用例验证单项目显示静态身份、无当前项目 combobox，原有筛选/按压/动效断言仍 1 passed（6.4s）；既有 storage-import 隔离用例改读项目身份后 1 passed（14.0s）；既有双项目“切换项目中止旧读取并拒绝未列出项目”1 passed（4.6s）。`npm run build --prefix frontend` 通过。证据 `artifacts/test-runs/20261223-v4-c7-single-project/`、`...-storage/`、`...-multi-project/`。
- **尚未核实**：加载中/重查失败的视觉截图和与无权限的独立连续用例未单独补；`VISUAL_NOT_VERIFIED`。C6 算法页头与 C9 继续。

## V4 U1–U3 公共控件首样板：按钮动效与按压状态（2026-12-23，42.24.604）

- **保持一致**：不改任何业务绑定、提交保护、API/权限/任务 Owner；沿用现有 `--ui-primary*`/`--ui-action-*`/`--ui-motion-*` 语义变量。未大范围替换 Element Plus 控件，未改页面职责或入口。
- **实际整改**：`workspace-controls.css` 给 `.el-button` 加背景/边框/颜色/阴影 140ms + filter 80ms 过渡；普通按钮 active brightness 97% + 轻内影，主按钮默认轻外影/hover柔和阴影；次按钮由灰底改为白底细边、hover 淡蓝、active 深一档。`.dialog-fade-enter/leave` 与 `.el-drawer-fade-enter/leave` 的 duration 使用既有 `--ui-motion-enter`(200ms)/`--ui-motion-fast`(140ms)，不新增位移动画；reduced-motion 下按钮 duration 0ms。与 C8 的仅看可训练主色实底/反白/Check 样板同批。
- **真实 Chrome 验证**：`app-shell.spec.ts` 新用例在同一次 1440×900 运行中验证 toggle selected 主色 #315be8、hover 期间查询次按钮 rgb(237,244,255)、mouse.down 后 active rgb(223,232,248) 且含 inset box-shadow、按下拖离后松开不新增搜索请求、restore；`transition-duration` 含0.14s；prefers-reduced-motion reduce 时 toggle transition-duration=0s；最终 1 passed（6.2s）。截图 selected/hover/mouse-down 位于 `artifacts/test-runs/20261223-v4-ux-buttons/`。
- **尚未核实 / 未完成**：仅公共按钮+算法筛选一组首样板；未验证所有按钮的 loading/disabled/success/failure 截图、真实焦点态和 dialog/drawer 动效录屏，`VISUAL_NOT_VERIFIED`。WorkspacePageActions/算法页头与单空间(U4/C6/C7)、弹窗、全站推广仍待后续；未触碰远端。

## V4 C8 算法筛选：仅看可训练保留未提交输入（2026-12-23，42.24.603）

- **保持一致**：服务端仍按 query/algorithm_type/industry/source_type/training_state/category_ids/sort/page 判定结果与总数；清除、分页、返回、空结果、数组外部分类和 API 语义不变。
- **发现差异并修正**：`Algorithms.vue::toggleTrainable()` 原从 `appliedFilters`（URL 已提交值）展开，直接点“仅看可训练”会丢失尚未提交的搜索/行业/来源草稿。现从当前 `filters` 取全部草稿并只切换 training_state，再按原 `applyFilters` 提交；切换时按当前草稿立即更新，提交后 URL/标签/结果一致。按下样式从弱浅底改为主色底+白字+Check 图标（hover加深，原 aria-pressed 保留）。
- **验证**：真实 Chrome 隔离 HTTP 新用例 1 passed（7.3s）：输入“安全帽”未查询直接切换后请求 query=安全帽、training_state=trainable、结果1、输入保留；重置后选行业消防/来源本平台再切换后两参数保留、标签显示、结果1；清空筛选恢复3张并解除 pressed。`npm run build --prefix frontend` 通过。证据 `artifacts/test-runs/20261223-v4-c7-filter-toggle/`。
- **尚未核实**：`VISUAL_NOT_VERIFIED`（独立目视）；组合同步、清除、分页/返回/空结果完整链及 C6/C7/C9 继续。

## V4 C 第5项：算法头像缺名兜底（2026-12-23，42.24.602）

- **保持一致**：算法卡结构、名称/状态/版本/主要动作、排序筛选、点击打开详情、所有原有操作不变；已有非空名称仍取去空白后的首个可见字符（含 CJK/英文/数字）。
- **发现差异并修正**：`Algorithms.vue` 头像原模板对 `algorithm.name.trim()` 未判类型；后端记录缺名/null 时渲染抛错，非空/空白名称逻辑正常。现在只有字符串才取首个字符，其余使用中性“算”占位。真实 Chrome 隔离 HTTP 六种名称（前导空白中文、YOLO、数字开头、长中文、空白、null）均显示“安/Y/1/超/算/算”，无 pageerror；定向 1 passed（4.2s），构建通过。
- **尚未核实**：独立视觉由 GPT 项目指挥官判读、用户最终认可；未做真实数据/硬件。

## V4 B3 第4项返修：恢复高级评测原入口（2026-12-22，42.24.601）

- **保持一致**：不重建高级评测业务，不改旧 `AdvancedEvaluationRuntime` 的评测读取、复核/迭代写入、冻结 Test、正式 GT 或路由 Owner；其他质量中心 tab、标签审计、清洗治理、母模型评测、场景实测链接未改。
- **发现差异并修正**：V4 #4 要求保留旧 quality411 的“高级评测”入口。`QualityCentre.vue` 头部在旧 schema 被误当第四页签后缺少该入口；源码检索确认原生 Vue 尚无高级评测 Owner。新增“高级评测”链接到原质量的旧页面，经既有 `spa_handoff` 白名单兼容桥携带仅限 `quality_tab=advanced` 的意图；`vue-app-handoff.js` 在受信任项目与“质量中心”页就绪后调用原 `setQualityCenterTab411('advanced')`，并继续由既有返回链接回 Vue 质量中心。未知参数不会打开操作；Owner 缺失时 fail-closed。
- **本地验证**：`tests/frontend/vue-app-handoff.test.mjs` 32 passed（含新成功/缺 Owner 两例）；真实 Chrome `overview-tabs.spec.mjs` 原隔离项目用例扩展 1 passed（11.6s）：点击“高级评测”看到旧“模型深度评测”、返回“质量中心”链接回到原 Vue 页。`npm run build --prefix frontend` 通过。截图 `artifacts/test-runs/20261222-v4-b3-advanced-entry/`。四入口旧→新全量映射与高级评测实际业务操作/返回仍有待继续核实，独立视觉待验。

## V4 新增验证：触屏菜单真实交互与技术诊断显隐（2026-12-22，42.24.600，不升版）

- **保持一致**：未改产品代码/API/权限；沿用既有素材卡无 hover 默认可达、菜单身份和关闭行为，以及训练详情的恢复资格、原始错误证据和单次重验证 POST 合同。
- **触屏补证**：`tests/browser/vue-material-filter-visual.spec.mjs` 在 CDP touch + `hover:none/pointer:none` 下用真实 `Input.dispatchTouchEvent` 触摸当前素材的“更多操作”，确认菜单打开且包含“查看图片”；按钮 aria-label 与卡片当前文件名一致；未打开素材详情、未勾选选择、未出现已选批量栏/删除确认；触摸页标题关闭菜单后按钮仍可操作。真实 Chrome 1 passed（21.9s），提交 `6e6431b49`。
- **技术诊断补证**：`frontend/tests/training-tasks-native.spec.ts` 改为精确检查 `details.detail-config`：收起时原始 `final validation failed` 不可见；点击“技术诊断”展开后精确节点可见；再收起后恢复隐藏；保留中文首屏原因/下一步、恢复资格与单次 POST 断言。真实 Chrome 1 passed（5.2s），提交 `39e633a52`。
- **尚未核实**：视觉由 GPT 项目指挥官独立判读、用户最终认可；本地提交仍因 `PUSH_BLOCKED_AUTH` 未推送，CI_NOT_VERIFIED。

## V4 B2 第14项增量：最终模型验证失败识别（2026-12-22，42.24.600）

- **保持一致**：仍优先使用恢复接口给出的完整 `failureDiagnosis`；不改变任务状态、恢复资格、错误码、原始错误和日志诊断读取。
- **发现差异并修正**：`final validation failed` 原先只落到通用“训练执行异常”兜底。`TrainingTasks.vue` 的 `taskFailureCopy()` 新增明确模式：识别为“最终模型验证失败”，给出查看最终验证日志与诊断、确认后决定恢复或重试的下一步；第13项列表沿用同一摘要。真实 Chrome 隔离 HTTP 两项用例 2 passed（6.0s）；未改后端。
- **尚未核实**：独立目视仍由 GPT 指挥官/用户最终确认。

## V4 CI 返修：素材卡动作可达性与训练失败诊断断言（2026-12-22，42.24.599）

- **保持一致**：保留素材卡默认简洁、悬停显露、键盘焦点/已选态显露、卡片不跳动、完整标注/更多/删除入口，以及原删除计划、未知回执、失败恢复、Task/GT/存储安全合同；训练详情失败首屏中文原因、下一步、未知兜底及技术诊断原始错误完整可见合同不变。
- **发现差异并修正（P0）**：CI Frontend Runtime Stabilization 失败三个 `real-material-delete` 场景，根因是自动化点击前未走真实鼠标悬停，隐藏动作容器 `pointer-events:none` 被 `material-card-meta` 拦截。保留桌面 hover-capable 默认隐藏，但将隐藏规则置于 `@media (hover:hover)`；触屏/无 hover 设备默认可达。测试改为显式 hover（并含焦点保留已显露的合法状态），继续覆盖未知回执、503 恢复与存储失败不重复创建；另补键盘 focus→Enter 显露与 CDP touch/hover:none 断言，未用 force click、跳过或放宽容错。`4ee052b94`。
- **发现差异并修正（P1）**：CI 的 `training-tasks-native.spec.ts:250` 仍要求旧首屏原始 `final validation failed`，与已授权 V4 #14 中文化冲突；确认产品无能力丢失后更新断言：首屏显示“训练执行异常”及下一步、不泄露 raw；切到「日志与诊断」展开「技术诊断」仍见完整 raw，原恢复资格/重验证仅一次 POST 等断言保留。`6e99a4f46`。
- **本地验证边界**：真实 Chrome 隔离 HTTP：`real-material-delete` 三个失败场景均 passed（2 passed 43.6s + 复跑剩余 1 passed 24.0s）；`experience-r2-material` hover+keyboard 1 passed（15.0s）；`vue-material-filter-visual` 包含 CDP 触屏 emulation 1 passed（24.0s）；`training-tasks-native` 目标用例 1 passed（5.3s）。均 `LOCALLY_VERIFIED`，独立目视 `VISUAL_NOT_VERIFIED`；CI 以精确新 SHA 单查为准。

## V4 B3 阶段：失败刷新后的总览指标陈旧标注（2026-12-22，42.24.599）

- **保持一致**：总览指标来源、项目作用域、已成功快照保留和刷新失败恢复、后端接口与权限未改。
- **发现差异并修正**：刷新失败时旧成功指标仍在，但原先只有错误 alert，未明示这些数字是上次结果。`Overview.vue` 在该状态下新增 role=status 提示“以下为最近一次成功读取的指标；当前刷新失败，不代表最新值。”；恢复刷新后提示消失，原指标值继续按服务端更新。真实 Chrome `overview-tabs.spec.mjs` 现有用例补充断言后 1 passed（10.5s），前端构建通过。
- **尚未核实**：独立目视 `VISUAL_NOT_VERIFIED`；B2 第16剩余断言与 C/D/E 等未完成，不宣称全站完成。

## V4 B2 阶段：训练报告评测页签保留（2026-12-22，42.24.598）

- **保持一致**：报告来源/任务/版本身份、训练报告其他页签、NativeEvaluation 原有版本/样本/复核接口、取消与代次防护、Train/Val/独立 Test 与证据口径均未改。
- **发现差异并修正**：V4 第 15 项指出评测页签条件卸载导致切回重载。`NativeTrainingReport.vue` 现在首次进入评测后保留 `NativeEvaluation` 实例，用外层 `v-show` 显隐；切换页签按 pane 保存/恢复外层滚动并保留筛选/样本状态；报告身份（任务、项目、算法、版本）变化时重置缓存且既有 key 重新挂载。真实 Chrome 回归：评测→训练概况→评测连续 3 次后，评测 GET 请求新增为 0、原 DOM 标记仍在、置信度筛选与滚动位置保留；原完整报告用例 1 passed（18.2s）。
- **尚未核实**：`VISUAL_NOT_VERIFIED`；截图/输出在 `artifacts/test-runs/20261222-v4-b2-report-cache/`。B2 第 16–17、B3、C/D/E 待办。

## V4 B2 阶段：任务详情失败原因中文化与下一步（2026-12-22，42.24.597）

- **保持一致**：任务详情原恢复诊断 `failureDiagnosis` 仍优先；完整原始 `task.error`、错误码和恢复服务诊断仍保存在「日志与诊断 → 技术诊断」，状态、恢复资格、操作权限和任务身份合同未改。
- **发现差异并修正**：V4 第 14 项要求首屏解释为何失败并能执行下一步。此前 detail 的失败摘要/建议只在恢复诊断存在时显示，否则首屏直接放完整原始错误。`TrainingTasks.vue` 现将已知错误模式（磁盘空间不足、显存/内存不足、权限、连接、超时、进程异常退出）的摘要与安全下一步共用同一 helper；首屏只显示中文摘要和建议，不展示原始错误；未知原因用真实兜底“训练执行异常”并引导查看日志与诊断；技术诊断展开后仍保留完整原文。新增 `native-training-actions.spec.ts` 用例，完整文件 6 passed（11.4s）；改后 1440×900 截图位于忽略目录 `artifacts/test-runs/20261222-v4-b2-detail/`。
- **尚未核实**：独立目视 `VISUAL_NOT_VERIFIED`；本轮未持改前截图。B2 创建三步、报告等与 B3/C/D/E 继续待办。

## V4 B2 阶段：训练任务行长错误摘要（2026-12-22，42.24.596）

- **保持一致**：未改训练任务读取/筛选/分页、详情 Original task identity、原始错误字段、日志诊断、取消/暂停/恢复/删除合同或后端错误语义；详情仍可见完整 `task.error` 与恢复诊断。
- **发现差异并修正**：V4 第 13 项要求任务列表长错误不撑高普通常驻行。`TrainingTasks.vue` 此前直接在进度列渲染完整 `row.error` 并 `overflow-wrap:anywhere`，长错误会扩展行高。现在列表只显示单行中文摘要（已知磁盘/显存或内存/权限/连接/超时/进程异常归类；未知只显示“执行异常，查看详情核对原文”），`task-error` 单行省略；完整错误、错误码和诊断保持在任务详情。新增 `training-tasks-native.spec.ts` 长错误三态用例；真实 Chrome 隔离 HTTP 下全文件 16 passed（46.6s）。提交 `df0139511`。
- **尚未核实**：没有保留改前截图（先用新增断言得到修前失败，再修复通过），仅有改后 1440×900 截图 `artifacts/test-runs/20261222-v4-b2-row13/`；独立目视 `VISUAL_NOT_VERIFIED`。B2 三步创建、报告等仍待后续，不代表整组视觉签收。

## V4 B1 阶段：素材卡悬停/焦点显露（2026-12-22，42.24.595）

- **保持一致**：保留素材卡原图片、状态、框数、文件名完整值、预览入口、标注/更多操作、列表模式、网格密度、跨页选择、底部批量栏与分页、正式人工标注工作台和返回合同；不改接口、权限、GT 或选择范围真值。
- **发现差异并修正**：V4 第 24 项要求默认只见缩略图、状态、框数，悬停/键盘焦点/选中态才显示文件名、派生动作与选择控件。`MaterialLibrary.vue` 的卡片名和动作区默认 `opacity:0` + 动作区 `pointer-events:none`（保留占位避免邻卡跳动），`:hover/:focus-within/.is-selected` 显露；复选框继续只在多选模式或已选时显示；动作容器不改变尺寸，`prefers-reduced-motion` 下取消过渡。`vue-material-filter-visual` 验证 12 张混排、五列/侧栏/密度/高度差/无溢出及默认隐藏→回到默认的测量；`experience-r2-material` 补了显式鼠标离开默认隐藏、悬停/焦点显露断言；`native-materials` 在点击更多前显式悬停。提交 `c86cfeca6`。
- **尚未核实**：读图工具凭据不可用，参考图与改前/改后截图仅保存、未做本会话视觉判断，独立目视为 `VISUAL_NOT_VERIFIED`；本轮不宣称 B1 完成全 41 项或全站视觉签收，B2/B3、C/D/E 继续待办。截图位于忽略目录 `artifacts/test-runs/20261222-v4-b1/`（`before-r2`/`after-r2`/`after-filter-visual`/`queue-return`）。

## V4 A 阶段：源模型、正式标注、历史帧与权限状态（2026-12-22，42.24.594）

- **保持一致**：未改任何后端 API、数据库、权限声明、Task/Scheduler/Worker 安全核心、GT/草稿/负样本准入合同、训练冻结或模型发布 Owner。转换源模型仍由同一项目/版本源列表、source manifest 与 resolve 资格判定；正式标注继续只由 AnnotationRepository 写入，自动保存复用原草稿、CAS、回执核对和负样本确认语义；视频帧继续由原视频任务结果与 MaterialPreview/Panzoom 承载；全局训练策略仍是管理员 allowlist，普通登录与未登录不能扩大全局写入；存储导入仍走原扫描、确认、Worker、标签映射和素材索引链。
- **发现差异并修正**：A-10 `ConversionCreate.vue` 将源模型读取失败从“无源模型”空态分离，显示读取失败/超时并提供同项目/版本原身份重试，保留已成功读取的源选择；A-22 `FormalAnnotationEditor.vue` 恢复旧版 900ms 停止编辑后自动正式保存（非每帧写入，也不自动确认负样本），`FormalAnnotations.vue` 的切图/返回守卫等待同一次保存或保护提示；A-27 新增只读 `VideoFrameGallery.vue` 展示已完成任务结果中的分页历史帧，显示报告数与可读帧差异、缺图/缺清单事实，复用 `MaterialPreview` 放大并支持前后帧，原 `VideoStage` 详情也补前后帧；A-36 `TrainingPresets.vue` 区分核验中、核验失败与真正只读，失败不误报无权限，仅更新 UI 状态，未开放全局写权限；A-39 `StorageImport.vue` 在成功后提供按真实 `storage_source_id` 进入素材库的回读入口，未新增后端字段或绕过索引链。
- **复核已有修复**：A-21 的素材“负样本”页签由既有 `sample_kind=negative` 正式 GT 筛选承载；既有源合同测试 10 passed，正式 API 正负样本筛选 2 passed，真实 Chrome 的正式负样本页签 1 passed，真实隔离公共负样本池 48 张分页 1 passed，未改变默认分类或入口。
- **验证边界/尚未核实**：本地隔离真 Chrome/真实 SQLite 仓储与 Worker 的定向结果单独登记于 V4 证据矩阵；独立视觉签审为 `VISUAL_NOT_VERIFIED`，最终候选准确 SHA CI 为推送后单次查询，真实硬件/现场/生产均未验证。

## 存储导入刷新找回原任务（2026-12-22，42.24.593）

- **保持一致**：既有 `POST /api/v61/projects/{project_id}/storage-imports/scan`、`GET …/storage-imports/{task_id}`、`POST …/{task_id}/confirm` 合同，原「从存储管理 → 导入任务 → 开始导入」入口、同一个 `StorageImport` 弹窗、扫描配置、类别映射、质量检查和确认请求体、原扫描/进度/终态状态语义均保留；未改后端 API、权限、数据库、Worker 或 Task 状态机。
- **发现差异**：`StorageManagement.vue` 的「导入任务」分区在存在当前真实登录 actor 与项目作用域的最小记录时新增「查看原导入任务」入口和任务身份提示；`StorageImport.vue` 打开同一弹窗后先用既有 GET 核验原任务，待确认时继续走原质量门槛和映射，运行中沿用 GET 进度；GET 失败/身份不匹配/写入失败显示真实未核验/恢复不可用提示并保留原身份与「再次查询原任务」；未终结或待核验时「开始扫描」禁用，终态已核实后原入口可开始独立新导入。恢复记录仅 sessionStorage 内 `{version:1,task_id}`，按 `workspace.actorKey` + `projectId` 分隔。
- **验证边界/尚未核实**：`frontend/tests/storage-import.spec.ts` 4 条存储导入用例（原扫描质量确认、GET 失败后重试/身份不匹配丢弃、关闭/切换项目/账号后旧响应隔离、storage 写失败与扫描响应丢失不猜 ID）本地真 Chrome 隔离夹具通过；业务接口为 `page.route` 隔离响应，不能当作真实存储扫描、现场或后端重启恢复验收。新候选 SHA 的 hosted CI 与制品见发布交接；独立视觉签审仍为 `VISUAL_NOT_VERIFIED`。

## ffcde27d 接续证据与待评审项（2026-12-21）

- **保持一致**：转换记录状态/阶段映射、筛选、详情、更多操作与route；ZIP确认原范围/策略/失联恢复幂等与“确认后才开始”；AI审核丢ACK不提前显示已入库、核验原身份不重复批次；独立Test阅读关闭回原报告且focus保持；SQLite默认数据库与v53权限/恢复/默认入口未变。
- **发现差异并修正**：旧转换150%截图取景偏移→测试改用真实viewport居中整菜单并鼠标点击；ZIP确认只有普通视口图→既有隔离测试补真125/150%；FFC Frontend hosted失败是旧source guard仍查app.py→改查新 owner `RuntimeCatalogService`并保留薄委托断言；AI审核/独立Test只补证据，无产品行为修改。
- **尚未核实**：AI审核测试本地完整通过（新证据段已过，后续worker后ECONNRESET，hosted仅旧ffcde执行）；新SHA hosted结果；全部视觉独立目视；v53 annotation `summary`方案只列待审，未获准实施。

## 后续五批（2026-12-21）

- **保持一致**：转换记录状态/阶段原值筛选、进度0、详情/更多/原入口；存储重扫四步、策略默认、未映射阻断、应用回执；平台映射芯片绑定/高级JSON/校验/expected_revision；母模型安装资格、节点选择、确认与回执；既有有数据业务弹窗的 owner/权限/路由；上传/ZIP 原业务缓存、超时、调度、SQL、Worker、默认值；training_options 的有效 GET、OpenAPI、认证、query 默认与 Python 调用、原页面调用；SQLite 默认权威、U1/U2/U3 Provider 选 PG fail-closed、D2 旧 hosted 证据边界和 `CUTOVER_NOT_READY`。
- **发现差异并修正**：转换记录表直接显示英文 code/阶段；存储重扫 step2 重复主统计；映射主表单显示 revision 技术句；安装确认 SHA256 挤在普通段落；Batch3 仅补 opt-in 分段，无用户体验/缓存/调度改动；Batch4 仅职责归位与显式 wiring，不制造第二 owner/路由。
- **已证实但未修（登记缺陷）**：`_v53_core_revisions` / `_v53_build_core_snapshot` 的 annotation 来源直接构造 SQLite `AnnotationRepository`，绕过 `open_annotation_repository` 的 selected-PG/admission/provider 工厂；algorithm/material 来源已走 provider-aware 路径。因此 selected PG 可用时 v53 compatibility快照可能混读 SQLite标注，不可作为切换结论。按第5批白名单只加 diagnostic tests，不改 owner、权限、恢复钩子、默认入口；`CUTOVER_NOT_READY` 不变。
- **尚未核实**：Batch2部分截图/流程缺口（真实框与队列返回两夹具、拒绝/丢回执、真缩放确认窗、独立Test/Val回至报告、节点危险确认与导入全回执）；真实PG unavailable、真实hosted最终SHA、锁等待/20k以上/重复负载/生产恢复。视觉均未独立目视 `VISUAL_NOT_VERIFIED`。

## 四项 UX 整改 A→D（2026-12-21）

- **保持一致**：素材库状态/筛选/分页/视图/选择与浏览器返回找回、旧质量中心智能分析 tab/back/returnTo/范围交接、原素材完整性治理选择/冻结/保护计数/确认、现有 GT/预测叠加与人工复核语义；存储类型/默认值/凭据/保存接口/在途关闭保护、重扫导入未改；AI 模型/提示词默认值/凭据/诊断/模板正文编辑预览保存、列身份与接口；迁移中心 `/api/v63/migration-center/*` 合同、原确认文案与请求体、正式启动/继续/重试配置确认模式、已有任务读取/取消/下载报告。
- **发现差异并修正**：素材库审计入口与内容不符/智能审计配置挤占首屏/旧版窄窗“待核验”拆字；存储弹窗重开隐藏首字段、失败清凭据、启用与动作区排版；AI 根页被表格 min-content 撑宽；迁移目标状态晚于统计、未配置仍亮开始、UNREADABLE 折行/英文错误/未读取显示0。上述均只改指定页面/局部样式/守卫与定向测试。
- **尚未核实**：新增截图的独立人工视觉签审（`VISUAL_NOT_VERIFIED`）；最终 SHA CI（`CI_PENDING`）；生产、现场和真实硬件。只有隔离浏览器与路由夹具，不代表正式数据库迁移或全站 UI 验收。

## 素材库返修：统一网格操作行与 150% 采图取证（2026-12-20）

- **保持一致**：原素材卡信息、完整业务状态、真实 `box_count` 文案、标注/更多入口、标准/紧凑/大图、侧栏开合、网格/列表、素材详情三 Tab、正文滚动、关闭回焦、危险/确认动作、后端接口/Owner、VERSION 与四份保护文件。
- **发现差异并修正**：上一轮按状态内容决定换行造成同网格不同行卡高差 26px；现改为按卡片宽度的容器查询给同宽卡片统一操作行，保留高度差 ≤1px 和完整文本断言。150% 素材详情裁切经四时点位置、PNG 像素审计与 OCR 证实来自 Playwright 取证时背景已滚动（DOM 弹窗几何与正文滚动正常），仅重置证据背景与直接滚正文，不改产品布局。
- **尚未核实**：新图独立 Codex 目视签审；准确最终 SHA 的 CI；生产、现场与真实硬件。本地自动几何/像素/OCR 与截图不代表独立视觉验收。

## R1–R4 定点返修：训练溯源、素材卡、AI 摘要与真实缩放证据（2026-12-20）

- **保持一致**：菜单、入口、页面职责、训练创建/报告弹窗、Train/Val/Test 与独立 Test、素材三 Tab/侧栏/网格/列表/批量选择/上传、AI 三步/模型标签模板参考图/冻结/追加/排除/原请求核对、权限/项目隔离与既有后端 Owner；后端、API、VERSION `42.24.592`、四份保护文件未改。
- **发现差异并修正**：训练报告顶层版本关系仅在真实有值时出现，复制与报告跳转只对应“记录父/基础版本 ID”，嵌套显示“训练基座版本 ID”并保留原训练溯源证据；报告改为只在报告滚动区滚动，报告长字段截图等待真实 Canvas 绘制。素材卡完整显示状态/框数并本地换行操作组，长名侧栏开合不裁切；素材详情仅在对话框正文滚动，消除侧栏第二滚动者。AI 第三步普通同值只保留一处最终范围并去掉正文重复计数，标签数量只由可展开标题承载；保留排除/追加/原冻结基线、pending 双计数与原核对入口，v61 最终回执计数优先。
- **尚未核实**：新图独立目视（本会话无法读图，待 Codex 复验）；准确最终 SHA 的 CI（push 后单次查询）；生产、现场与真实硬件。上述仅为本地隔离自动化证据，不代表全站或生产验收。

## 收尾轮：C 小样本 / B 恢复 / E 三分支（2026-12-20）

- **保持一致**：旧三场景基线、原 server-ZIP import_write 对照、普通图片 owner 写、正式 FIFO/start（v19 multipart 只迁确认前）、TaskRuntime/Scheduler/U5。E 保留菜单、字段、复制/跳转入口与只读证据；待核验仍分别显示原始范围/计数。
- **发现差异/修正**：C 新增真实浏览器 multipart finalize 阶段窗口与读重叠（阶段/会话请求/粗 Worker 生命周期/确认后 import 分开；本地有真实业务 GET 重叠，无则保留），旧“提交可核验”改名“核验按钮可见且可点击”；B 新增真实 Worker 退出后租约到期同 task attempt2 恢复证据；10k HTTP 脚本补真实 storage Worker 共用隔离根、退出和日志；E 训练溯源有顶层关系无详细 lineage 与两者均无分开提示，不再用一条缺失状态覆盖两种证据。
- **尚未核实**：新 hosted 10k 结果、新最终 SHA 全 CI、D2 两 PG workflow 全 U1/U2/U3 对账、E 125%/150%/侧栏开合的代表截图覆盖和独立目视。不得写成生产 SLO 或视觉通过。

## E：AI确认/训练溯源/素材详情展示精修（2026-12-20，本地验证；新边界态截图未验收）

- **保持一致**：原菜单/权限/入口/AI三步骤/模型标签阈值摘要/底栏唯一最终范围与按钮/试跑模板参考图；训练报告身份与来源、初始化回执、Train/Val/Test分离、后续独立评测/转换/交付/返回；素材左大图三Tab上下张方向键标注删除确认关闭回焦。未改API/字段/数据/门槛。
- **发现差异并修正**：AI创建摘要相同已选/已核对且 confirmationReady且无pending说明时只显示一次，否则维持双计数；ReadOnlyFacts未提供值不显示无效复制按钮；训练溯源无可用父/基线字段时不留空卡，改真实缺失说明；素材来源已知值显示中文/未知原值明示，可信目录名才作数据集名、default仅识别信息，原值技术详情可复制。
- **尚未核实**：本批数字不一致/待核验恢复、无血缘、素材长名称在 1440×900、1280×720真125/150缩放、侧栏开关的独立截图和目视；现有 root Chrome 三规格本地3 passed及build过，不宣称全站统一或现场通过。

## B：v19 multipart 确认前 finalize 执行归属（2026-12-20，本地验证；最终 CI 待查）

- **保持一致**：既有 v19 路由/请求/response、原 upload/job ID、未确认状态、素材签名/标签/冻结、原错误/取消/清理/GT/素材写入、Base Test/任务回执；`TaskRepository/Scheduler/Agent/Supervisor`、正式 `start` Web线程/FIFO、v62 server-ZIP 独立 Worker 对照、普通图片/单请求ZIP/旧无 marker任务均保留。菜单、入口、字段、权限未改。
- **发现差异/迁移**：新受理默认本地浏览器 v19 multipart `complete` 不再起 Web finalizer 线程，而是由原 `TaskRepository.create(pre_admit)` 原子写入 worker-owned 稳定任务（原 `MATERIAL_IMPORT` 类型/capability）→真实 `task_worker --roles storage` 在共享 runtime 完成 MERGE/VERIFY/SCAN→原 v19 selecting；只是确认前阶段迁移，不自动 start/入库、不写GT，Worker未启/job仍merging不走Web回退；重复complete/GET/cancel复用同一任务，旧 marker-less job 不接管。共享runtime替代app重复实现，所有原函数名仍薄委托。
- **验证与未核实**：本地 API回归 6+21+22+10(pass1skip) 与隔离浏览器 material-flow1pass，其余四ZIP specs首轮42pass/3fail(因漏yaml/progress helper已修3条复跑pass)；真实子进程 task task worker_id/PID/attempt 与 fence/cancel/坏ZIP/不写素材GT已证。**未核实**：多文件夹/有效签名/COCO/VOC各自Worker全链、最终hosted CI、1.3GiB/10k/20k/50k与生产SLO；未改生产/DB/新畅联/硬件/真实训练清理发布。

## 训练弹窗设备探测与配置解耦（hosted gate PASSED；2026-12-19，最新）

- **保持一致**：唯一分支/PR #18 Open Draft/VERSION `42.24.592`/四份保护未跟踪文档；A/B/C/E 未触及；训练创建API路径/响应、服务器最终准入、request_id/未知写回执、算法/版本/PT基座/训练选项/草稿恢复/独立Test/冻结策略/任务回执、默认训练参数、原 `validateTrainingDevice` 合同均保留；未改设备探测API/命令/超时/缓存/后台调度/数据安全/界面整体视觉；未创建第二表单/接口/设备缓存。
- **发现差异 / 已补齐（source 54c151a63；LOCALLY_VERIFIED）**：原 `TrainingCreate.load` 的 ready 把 `loadTrainingDevices` 纳入同一 Promise.all，因此设备慢拖住整个表单。现必需算法/PT基座/训练选项/基准/草稿恢复仍 awaited，只把设备调用拆出并行；新增设备独立 loading/ready/failed/unavailable 状态、资源区等待/具体失败/同操作 only GET重试、原响应真实options/available，重试/迟到旧响应按 abort+epoch丢弃，不重放默认值/不清草稿与已选device。统一最终守卫在 inspect、Enter/表单提交、submit入口/verifySession后重检；对 scheduler_owned原合法目标仍不从本地设备取条件，不加绑CPU/GPU。设备pending时配置可编辑，POST0，释放后原编辑保留，随后原流程POST一次。
- **验证**：构建通过；新增 device-gated/retry/unavailable/draft/stale-algorithm/stale-project/scheduler 7 passed，原 ordinary+sel01b(独立Test/任务回执)2 passed；hosted Before 929a gate/artifacts通过，实际owner overlap3唯一GET（2会话auth+1项目列表业务），ZIP实际import_write overlap1唯一GET业务算法列表，ZIP300成员全成功；本地 After四时点 config494/536/494ms 对 device读取完成2933/2851/2801ms，`decoupledConfigBeforeDeviceRead=true`。不使用无依据“392/300”，只300。
- **CI 失败纠偏（仅测试）**：e33a单次真实CI为23 success+2 failure；hosted upload owner overlap0是测试在`uploadHttp[0]`之后才启动读动作、已错过真实owner write，不是写入消失/门槛降低；改为点击上传同刻并行启动独立读测量，本地重跑upload owner overlap5、ZIP import_write2、`overlapValidity`均true。另一失败是既有mother-model真实链点击核验早于设备ready被新守卫正确阻断，测试等真实`data-device-state=ready`后再走原核验（两处）。source `561ce525`；e33a不写pass，最终新SHA hosted/CI待确认。
- **hosted After与收尾**：source `5214f539` 的 ZIP run `50511474182` success，artifact `17319655882`：三场景acceptance全true、63/63 API200、device真实CPU成功；四时点（壳/配置/设备/提交，idle-upload-zip）`280/298/299`、`532/542/544`、`1489/1456/1470`、`532/542/544`ms（Before929a config/submit2131/2054/2116、device2130/2054/2117）；upload真实owner写交集5（2×auth/session + 项目列表/版本/业务算法列表），ZIP import_write交集1=业务算法列表（非会话），六个真实写窗10–15ms级，300候选/导入/索引/素材读回全300、failed0；scan/work lifetime2907/896ms。该SHA仅Frontend真实母模型链等待写法失败，已改属性等待（source `1740f616`，只测试，不改业务断言/产品）；1740查询22 success+Frontend in_progress，刚改文件不在ZIP push paths，故最终验证触发commit后仍需新SHA单次CI。
- **ZIP相位修正（仅测试）**：894单次CI=22 success、1 failure(ZIP run50515384567)、1 in_progress(Frontend)。artifact17320977069确认upload真实owner overlap1、全部设备/四时点验收true，ZIP真实import_write窗存在且300成功，但动作读取与写窗错开43ms。ZIP测量改为先真实create读取（原device GET约1.2–1.5s自然覆盖import_write），再算法/任务；不延迟/伪造请求、不改门槛/三动作/三场景/300。本地1passed50.6s：create/algorithm/tasks时延607/424/320，upload owner overlap11、ZIP import_write1、acceptance全true。最终新SHA CI仍需收口。
- **尚未核实**：未做重复样本/P95/跨机/生产SLO；设备子进程内Torch/Ultralytics/CUDA仍UNKNOWN；视觉未人工验收、现场生产/A800/双4070/真实训练/清理/硬件独立授权。`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`，`HOSTED_GATE=929a_PASSED`，`SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / FINAL_TEST_ONLY_CI_PENDING`，`FIELD_ACCEPTANCE=BLOCKED / 独立授权`。

## 21fb 托管复核失败与证据链修正（门槛未过，未改训练弹窗；2026-12-19，最新）

- **保持一致**：分支/PR Draft/VERSION、四份保护文档、A/B/C、E 菜单诊断；**没有修改** `TrainingCreate.vue`、`training-api.ts`、`native-training.spec.ts` 或任何训练表单/设备接口/加载行为（门槛未过）。stage-only 变更仅修基线 evidence scheduler：不新 API/入口/cache/timeouts/dispatch/探测。
- **实际差异/失败与已补齐（证据链 only；hosted pending）**：上一段所依据的21fb run `50495159298` 实际 completed failure；SPA build/preflight、旧46、CPU runtime 均实际成功，但 ZIP `import_write` overlap=0，因等 window_start 后冷启动三页太久（首个GET晚于最后一个write约20ms）。下载 artifact `17312349867` 核对后，仅移除该等待与无用 start-signal；ZIP与upload一样从请求/worker启动起同行读取，保持300张真实流程。04f本地复跑通过（upload owner overlap1、ZIP import_write overlap1、63/63 200）。**没有产品功能修改，也没有宣称 hosted 通过或放宽重叠门槛**；原21fb只有 upload有效写入 overlap（3个GET）不能补ZIP。
- **尚未核实/下一步**：最终新SHA hosted `ZIP Import Durable Runtime` 的2次验证（旧46项+新基线）实际结果与 artifact；三场景业务写入交集、CPU固定环境/时点；在此之前不得进入训练弹窗解耦。生产/SLO/真实训练/板卡仍 `NOT_VERIFIED/HARDWARE_PENDING`，`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`，`FIELD_ACCEPTANCE=BLOCKED / 独立授权`。
- **触发遗漏/仅修复（30070f02b，仍未做产品）**：`4cf810b94` 的单次最终 SHA CI查询出现24条且23 success/1 Frontend in_progress，但无ZIP Import Durable Runtime run；既有workflow paths未包含新基线/opt-in文件。仅向该既有 workflow 的 push.paths 补列基线spec、seed helper、performance_diagnostics、training_devices、runtime_catalog_service、scheduler、task_worker（import_tasks原有）。`30070f02bd44e67c524f0302dceed9ff2fb2beb9` 使该 workflow 被触发；终结果待单查，产品门槛仍未过。

## 托管并发基线补验（D1 SPA启动 / D2真实阶段窗口；2026-12-19，最新）

- **保持一致**：同分支 `feature/external-algorithm-publishing`、PR #18 Open Draft、VERSION `42.24.592`、四份受保护未跟踪文档哈希；A/B/C 产品功能、E 旧菜单诊断与100 ms门槛未动；未改训练弹窗加载顺序/缓存/超时/设备探测命令/API路径/训练与上传业务 Owner/生产硬件；`MC_PERFORMANCE_DIAGNOSTICS` 关闭时 window/mark no-op、window_start仅额外 opt-in、原 import-timings/schema 关闭诊断保持原形；无新 workflow。
- **D1 · 发现差异/已补齐（IMPLEMENTED + 本地缺SPA复现，HOSTED_PENDING）**：原 hosted `real-chrome-refresh` 只根 npm ci，缺干净 runner的 `/app` 真实构建，导致新基线 0 API 与超时且失败 JSON 不落盘。现只在该 job 加 frontend deps + actual build（既有离线校验保留）+index/本地JS断言，并补既有固定CPU torch/torchvision/ultralytics及隔离import验证；spec 做 `/app/` HTTP/HTML/local JS/真实浏览器 shell+API 预检，缺入口立即明确失败，不吞原异常；finally 必写/attach JSON与失败窄 artifact（JSON/png/trace）。本地正常入口200/mounted+API，临时移走构建复现500/立即失败并留存证据后恢复；未提交 dist、未mock SPA或切旧页面。
- **D2 · 发现差异/已补齐（LOCALLY_VERIFIED_SMALL / HOSTED_PENDING）**：原仅粗 HTTP/Worker窗口，不能证明实际写入阶段相交。现沿用 performance_diagnostics opt-in 新增 wall epoch+monotonic `window/mark`：`upload.owner.write` 包真实 Material+Annotation commit（另有真实 HTTP窗口，两者身份绑定分开计数）；ZIP阶段 `zip.resolve/extract/publish/scan/import_write`、worker entry/claim与确认等待分开展示，opt-in windows写 import-timings schema3，SQLite锁等待/排队/上传传输ACK无证据保持UNKNOWN。本地单轮：upload真实owner写交集1个唯一GET（另HTTP交集21）、ZIP真实import_write交集3个唯一GET（粗worker lifetime10不用）；身份task/attempt/request/project对齐、同runner epoch基准。创建壳可见约227–252ms；配置可操作/设备读取完成/提交可核验约2390–2464ms（当前`ready`前不渲染表单，它们是同一tick，不假设设备loading/failure就绪），device子进程占99.86–99.91%，真实CPU runtime OK仅本地（hosted固定版本耦合待最终SHA）；未以粗窗口/无效样本/单轮小样本宣布生产SLO。
- **尚未核实**：最终SHA hosted实际通过/失败的准确 workflow/run/artifact状态（推送后单次查询）、Linux runner真实 `/app`预检+三场景、固定CPU依赖与设备可用性、极端/重复样本与生产并发/SLO（NOT_VERIFIED）、锁等待/排队/上传传输ACK细分；`SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / CI_PENDING`；`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`；`FIELD_ACCEPTANCE=BLOCKED / 独立授权`；A真实SDK/BM1688 `HARDWARE_PENDING`。

## 旧版行尾菜单 CI 诊断与上传/训练并发第二阶段（E、D；2026-12-19，最新）

- **保持一致**：唯一分支/PR #18 Draft/VERSION `42.24.592`/四份受保护未跟踪文档哈希未改；未改菜单名称/分组/顺序/旧版 `row-action-menu.js`/`algorithm-list-runtime.js` 运行时；未改 API 路径、响应结构/状态/权限、训练创建/任务/报告字段/默认值与 Train/Val/Test，未改缓存、超时、设备探测行为、SQLite Owner、后台调度、Worker/TaskRepository 安全核心、生产或硬件。`MC_PERFORMANCE_DIAGNOSTICS` 关闭时设备计时为 no-op，返回 JSON 与原路径保持；新增 hosted 入口只复用既有读/上传/持久 server-ZIP Worker 与 `task_worker` CLI，不新增业务 Owner/重复 workflow。
- **E · 诊断缺口已补齐（LOCALLY_VERIFIED，本地小样本）**：原 CI 1920×1080 首视口一次 117.8 ms 断言失败，但原成功后才 attach 的写法使失败样本缺挂载/两次 rAF/布局/字体/长任务分段；现仅在原断言前留存每视口原始样本与 finally 附 Chrome trace，仍不热身、不改100ms门槛、四视口、字体/尺寸、键盘焦点、请求次数。原失败 artifact 缺的分段保持 UNKNOWN；无稳定复现或重复绑定/不必要布局证据，**未做旧版菜单产品修复**；本地定向复验四档19.8–25.8ms、layout 0.23–0.55ms、style 0.62–1.28ms、longtask 0，列为偶发/待定位证据，不外推 runner 或产品回归。
- **D · 诊断缺口已补齐（LOCALLY_VERIFIED_SMALL / HOSTED_PENDING）**：`training_devices`/`probe_training_devices` 原只有设备总时长；现固定低基数分段为环境文件定位/subprocess/parse/transform/probe_total，关闭开关原样。仅隔离单轮三场景：`training.devices.probe.subprocess` 占设备 total 99.86–99.91%，是稳定大头；`TrainingCreate.load` 的 ready 确实在等同一 Promise.all 里的设备读取（create可操作时间2561–2588ms，约75–77%在设备 total），子进程内部torch/CUDA仍UNKNOWN；上传/ ZIP 为少量真实素材（80张、300张）和真实 Uppy/HTTP 回执、独立持久 Worker，读请求与各自工作窗口重叠21/21，未见一致变慢证据但仅1轮不能推生产SLO。未调整缓存/加载顺序/设备探测实现。
- **尚未核实**：E 原 CI 单次慢分段与根因（UNKNOWN/待定位）；D GitHub-hosted/Linux runner 完成结果与原始 artifact（本轮最终 push 后单次查询）、上传传输/服务器 ACK 细分/队列锁等待、重复样本/极端生产并发/SLO（NOT_VERIFIED）；`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`；`FIELD_ACCEPTANCE=BLOCKED / 独立授权`；A 真实 SDK/BM1688 `HARDWARE_PENDING`。

## 版本训练副本回执终态返修（C；2026-12-19，最新）

- **保持一致**：唯一分支 `feature/external-algorithm-publishing`、PR #18 Draft、VERSION `42.24.592`、四份受保护未跟踪文档哈希未变；A/B、D 性能基线、API 路径与写授权、版本 guard/锁顺序、回收范围、原资产/模型/报告/训练历史保护及原前端作用域隔离/关闭刷新/单 POST 行为保持一致。未改缓存、超时、设备探测、TaskRepository/Scheduler/Worker 安全核心、生产或数据库 Schema。
- **C1 · 发现差异 / 已补齐（LOCALLY_VERIFIED）**：原 `temporary_logical_bytes == 0` 会把空 `work/bundle`、零字节文件或仍存在的 `work/.bundle-reclaim` 当作终态删除证据。现 Workspace Owner 只用 `_paths + lstat` 给出 `workspace_presence` 的 absent/present/unknown 三态逐路径证据；其他 I/O、重解析点/非目录保持 `UNSAFE_PATH` 与 unknown。版本 GET 仅在唯一版本、task/attempt/snapshot 和 Owner 两路径确认 absent 均成立时公开 `deleted/already_clean`；实际回归从误报 known_result 变为 None，I/O 注入保持 unknown/不可采信。
- **C2 · 发现差异 / 已补齐（LOCALLY_VERIFIED）**：原重复确认会覆盖首次删除 actor/时间/逻辑量；现同身份 terminal 收据逐字节保留，版本 GET 读回首次真实结果；仅仅同身份 pending/retryable 且两路径证明已不存在时在保留原身份/时间下结算；缺 scope、错 task/attempt/snapshot 或矛盾终态的旧收据保留原文件并返回 `CLEANUP_RECEIPT_UNVERIFIED`，不再用当前身份填补或报新成功；真正首次无旧收据且为空才登记当前 already_clean（逻辑0）。旧中断重试/资产保护断言保留，未迁移历史记录。
- **C3 · 发现差异 / 已补齐（LOCALLY_VERIFIED）**：原前端把嵌套 `workspace.status`/POST 响应当可核销终态，可能解除仍待核实的清理意图；现仅在原账号/项目/算法/版本/task/attempt/snapshot 匹配的权威 GET `known_result.status` 为 deleted/already_clean 时核销，嵌套状态或 POST 受理状态不核销，确认按钮继续禁用且只 GET；Chrome 9 条定向（含新增嵌套状态终态/真正终态/单 POST）通过。
- **尚未核实**：仅真实隔离 Owner + 自动化浏览器测试（无独立人工目视、无真实生产清理/硬件），`SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / CI_PENDING`；`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`；`FIELD_ACCEPTANCE=BLOCKED / 独立授权`；A 真实 SDK/BM1688 `HARDWARE_PENDING`；D 真实并发/SLO `NOT_VERIFIED`。

## 第一批独立验收返修 A–C（2026-12-19，最新）

- **保持一致**：唯一分支 `feature/external-algorithm-publishing`、PR #18 Draft、VERSION `42.24.592`；四份受保护未跟踪文档保持原哈希；普通公共池 API 路径/筛选、冻结与 Train-only 口径、旧算法池兼容直链/API/历史草稿/回执、原任务 GET/POST 与版本清理 HTTP 写入口及回收范围、任务/GT/存储/调度 Owner 均未改。D 性能基线只保留，未改缓存、超时或训练设备探测代码。
- **A · 发现差异 / 已补齐（测试夹具；LOCALLY_VERIFIED）**：原芯片能力矩阵用非生产 `1.30.2-fixture` 触发旧宽松正则，严格判断后 BM1684 消失。现将矩阵参数化为合法 `v1.30.2`/`v1.30.2-20260831`，增加实际 version 原值与 `1.30.2-fixture` 拒绝断言，保留 BM1684 仅 FP32/无 FP16、`unproved` 不合格和 all original split/numeric gates。**生产兼容名单/版本写回/Worker 保持一致**；真实 SDK/BM1688 **尚未核实/HARDWARE_PENDING**。
- **B · 发现差异 / 已补齐（LOCALLY_VERIFIED）**：原普通公共池入口读取素材库旧勾选进入 catalog。现普通入口（含 `back`/`returnTo`）直接浏览公共池；只有 `Materials.vue` 显式批量 `material-negative` 在核对 actor/rev/明确选择后写独立、随机 ID、账号+项目作用域的 `pool_transfer` 快照。`PublicNegativePool` 严格拒绝冲突/无匹配/被取代/跨作用域/无效/revision 冲突快照，不降级旧勾选；成功权威读回后清快照+URL 参数并精确移除已处理选择，取消/失败保留原选择，旧 `operation_id` 恢复保留。结论：**发现差异（正常浏览误带入）+ 已补齐**；独立人工目视 **尚未核实**。
- **C · 发现差异 / 已补齐（LOCALLY_VERIFIED）**：原关闭/重开弹窗仅重置内存 `workspaceUncertain`，未知结果重新可提交。现首次 POST 前 localStorage 持久完整 actor/project/algorithm/version/task/attempt/snapshot 意图；关闭/卸载/切版本不删意图，重开/刷新只 GET 原范围；其他账号/项目/版本不读取；GET 身份漂移保持未核销；仅身份匹配权威终态（deleted/already_clean）或确定 4xx 拒绝清意图，未知/GET失败/408/429/5xx 继续待核对与按钮禁用，POST 始终仅一次。服务端只展示已证实唯一版本当前 task/attempt/snapshot 的 receipt（缺证或 bundle 仍在不报终态），并记录权威 already_clean 身份；版本 guard/锁序/范围不变。结论：**发现差异（跨关闭重开丢待核）+ 已补齐**；真实生产/独立目视 **尚未核实**。
- **尚未核实**：本轮仅本地定向与隔离浏览器（自动化 DOM/请求断言，无新截图/人工目视），`SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / CI_PENDING`；`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`；`FIELD_ACCEPTANCE=BLOCKED / 独立授权`。性能专项真实浏览器上传/真实 ZIP Worker 并发与数据库等待仍 `NOT_VERIFIED`，不因本轮标记完成。

## 旧问题清单第一批 A–D（2026-12-19，最新）

- **保持一致**：唯一开发分支 `feature/external-algorithm-publishing`、PR #18 Draft、VERSION `42.24.592`；四份受保护未跟踪文档未改。原算法目录/训练任务/训练创建/旧 Jobs/旧 Snapshot 路径、API 字段、权限与项目隔离保留；旧算法池 API、旧回执和算法来源历史草稿兼容保留，不自动迁移；TaskRepository/Scheduler/Worker/GT Owner、正式素材/模型/版本删除/退役、缓存和超时策略未改。仅新增 C 的版本级 `work/bundle` 释放入口，继续由原 Workspace Owner 与版本 guard 决定。
- **A · 发现差异 / 已补齐（LOCALLY_VERIFIED）**：dated TPU-MLIR 1.30.2 在探测/能力与 Worker 版本门禁两处未接受日期后缀，旧门禁会遗漏 split 能力。`sophon_runtime.py` 的版本判定统一为只接受完整 `v?1.30.2(-YYYYMMDD)?` token，`deployment_worker` 复用；原版本原值、reference/npz/model_runner/skip_validation 门禁与候选不发布保持。结论：**发现差异（日期后缀被拒）+ 已补齐**；真实板端 **尚未核实/HARDWARE_PENDING**。
- **B · 发现差异 / 已补齐（LOCALLY_VERIFIED）**：正常入口仍并列算法负样本池、公共池只有单分类/普通来源、批量入池会带入上一页全集。现在公共池正常入口唯一，项目池复用 `NegativeCategorySelect` 多选并保留显式未分类互斥与已应用/草稿身份；列表/revision/freeze 共用已应用 `negative_category_ids`（与批量分类独立）；素材库批量/单张仅预填原选择，preflight/membership/回执/GT 确认后精确移除，失败保留原选择。旧算法池明确兼容入口/历史来源/旧草稿仍读取。结论：**发现差异（正常入口与多选/预填语义）+ 已补齐**；独立人工目视 **尚未核实**。
- **C · 发现差异 / 已补齐（LOCALLY_VERIFIED）**：版本详情原先没有“清理训练副本”动作，新入口只在 Algorithms 版本详情弹窗操作区。GET 只读预检，按 catalog project/algorithm/version 与原训练任务、snapshot、已验证模型契约核对唯一版本；无绑定/共用/错项目/错版本返回具体阻断且不写。POST 明确确认，沿用真实 actor、项目访问与 Owner 的 cleanup/inspect，版本 ID 仅作严格附加 guard；保留 attempt/snapshot、锁顺序、归档、其他资产保护，逻辑字节不冒充物理释放。未知/超时只 GET 原范围回执、不自动 POST。结论：**发现差异（无版本级安全入口）+ 已补齐**；原任务 GET/POST 合同保持一致；真实生产/独立目视 **尚未核实**。
- **D · 发现差异 / 已补齐（诊断与结构基线；生产结论 NOT_VERIFIED）**：原 opt-in 诊断缺少实际训练页若干路由标签与请求字节计数；已用固定名称补齐并新增隔离基线工具，保留缓存/超时/线程池不变。三场景本地 TestClient（无上传、普通图片上传中、后台 ZIP RUNNING lease 占位）各 44 GET，测到最慢稳定项为 `training_devices` 约 2.1s；上传 gate 与 ZIP 占位不代表真实竞争，未测浏览器瀑布/取消/DB 锁/真实并发，不填写 0 或推断生产根因。结论：**发现差异（诊断标签/请求字节缺口）+ 已补齐**；真实并发与现场 SLO **尚未核实/NOT_VERIFIED**。
- **尚未核实**：本轮只有本地隔离/定向前端、API 与诊断测试，`SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / CI_PENDING`；未独立人工目视（`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`）；真实硬件/生产/现场/训练/发布 `FIELD_ACCEPTANCE=BLOCKED / 独立授权`。最终精确 SHA CI 待推送后单次查询，不引用旧 SHA 结果。

## CL-AI-PRODUCT-EXPERIENCE-R2 v61 冻结验收缺口整改（2026-12-19，最新）

- **保持一致**。菜单名称、分组、顺序、页面职责与既有入口未改；唯一开发分支/PR #18 Draft/VERSION `42.24.592`；四份受保护未跟踪文档未改。原 API 路径、请求/响应结构、HTTP 状态码、权限、项目隔离与旧 v60 `AnnotationSelectionReq` / annotation-selections/summary/membership / 任务创建字段和动态加减/排除语义保留；v61 只收紧授权范围内的最终引用消费与失败关闭。SQLite/任务/GT/训练/删除/存储/发布 Owner 未改。
- **A · 发现差异 / 已补齐（LOCALLY_VERIFIED）**。`app.py` 与 `platform_core/material_catalog_service.py` 的 v61 兼容直调函数默认仍是 FastAPI `Query` 对象，直接在 Python 调用省略来源/标签会报非数组；现已恢复普通 `None` 默认，HTTP 路由器 `Query` 声明未改。`MaterialCatalogService` 列表/IDs/统计兼容调用不改变实际筛选语义；直接委托与显式筛选数组透传新增断言。
- **B · 发现差异 / 已补齐（LOCALLY_VERIFIED）**。v61 严格回执校验误伤可信旧 v60 `selection_ref` 形状，且旧 v60 恢复未分流；现以严格键集合识别 v60 并保持 v61 严格校验。v60 ref + 排除项恢复后走旧 summary/membership 和原任务创建体（旧 ref + 明确排除），绝不送入 v61 edited/final 引用路径；v61 继续严格回执核验/by-request 回读/edited 最终引用。错 actor/项目 history 与不可靠旧形状仍 fail-closed。
- **C · 发现差异 / 已补齐（LOCALLY_VERIFIED）**。三个 AI 冻结调用点遇到响应丢失/超时仅做一次原 ID GET，404 后原 request_id/intent 未持久保存，刷新即失去核验入口；现 filtered（Materials 全选交接 + AI 创建弹窗）与 edited 最终核对在发送前保存项目/账号/原 ID/版本/计数/快照，未知结果只按原 ID GET，404 保留“核对原冻结/放弃原冻结”；保存失败不发写、确定 4xx 释放、过期回执/筛选/项目/编辑代次不覆盖当前选择或推进确认。正常 v61/legacy v60 路径及原 pending task 保护继续保留。
- **D · 发现差异 / 已补齐（LOCALLY_VERIFIED）**。v61 任务原按旧 v60 自由选择继续用 `image_ids` / `excluded_image_ids` 动态加减排除，可能绕过已发布最终 manifest；现严核 project/purpose、owner actor、version/mode/revision/count/摘要并要求 v61 最终引用不得二次加减；filtered 有排除的基线拒绝直接消费，idempotent 重放校验 owner，错 actor by-request 404。旧 v60 引用保持原动态语义，任务 artifact/引用不可变仍保留；拒绝路径不创建任务。
- **尚未核实**。所有本地验证只到隔离夹具/定向测试与截图自动断言，`SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / CI_PENDING`；新增 7 张 1280×720 等待/恢复截图只做真实加载/非空/尺寸/DOM/业务断言，本会话未独立人工目视，`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`；真实生产/现场/硬件/训练 `FIELD_ACCEPTANCE=BLOCKED / 独立授权`。最终精确 SHA 的 GitHub-hosted CI 尚未查询，不引用旧 SHA 结果。

## CL-AI-PRODUCT-EXPERIENCE-R2 v61 正样本跨页冻结与追加取消（2026-12-19，上一轮）

- **保持一致**。唯一 `feature/external-algorithm-publishing`、PR #18 Draft、VERSION `42.24.592`；四份保护文档与既有 Task/GT/训练/删除/存储/发布 Owner 未改。**旧 v60 `AnnotationSelectionReq`、annotation-selections/summary/membership、AI task 原创建请求/响应字段与语义保持不变**，旧引用可继续被 v60/任务读取；未给 v60 增加 `sample_kind`，未改既有训练选择/素材删除/正式人工标注共享规则。授权只扩大 AI 自有 v61 版本化素材冻结入口及前端，不新增 task 安全核心、生产操作或跨项目/账号权限。
- **发现差异（v60 无法表达正样本精确谓词）/ 已补齐**。旧 Vue AI 创建对 `sample_kind=positive`、来源/质量等筛选失败关闭；本轮按书面授权新增 `POST /api/v61/projects/{project_id}/annotation-selections`、`GET .../by-request/{request_id}` 与严格 filtered/edited 合同。`MaterialCatalogService.material_filters_v61` 让素材目录 list/IDs/counts 与冻结复用同一规范谓词（partial_labels 与 legacy ZIP 服务器解析，客户端不能送内部字段）；正样本过滤只含正式 annotated 且 box_count>0，按 cursor 跨页服务端整集合冻结，200000/增量/排除上限与原规则一致，空集/截断/不支持条件显式失败。
- **发现差异（旧冻结一次性范围、无追加编辑）/ 已补齐**。新 `AiAnnotationSelectionReceipt` 区分原 filtered 基线、edited 最终引用与当前选择；前端 `useAiCreateMaterials` 维持基线回执/明确追加/基线排除唯一状态，`setSelected` 往返、`选本页` 与 `取消本页` 一次净变更（不逐行写网络）、翻页/换筛选保留、成员未读完成不反转勾选且过期响应不覆盖；`Materials.vue` 以真实筛选+revision+原排除发起 filtered 并保留失败/未知原选择；AI 创建内“冻结全部筛选结果”再次换条件需确认替换，成功才替换。确认前无净增量复用基线，有增量只发一次 edited；范围/配置变化清确认与在途，重新核对必换新 request/reference；最终 v60 任务只传最终 selection_ref，不重复传已写入的增量。
- **保持一致（幂等/归属/旧引用保护）**。v61 请求以 UUID4 绑定 project、服务端 actor、mode、规范化 filters、expected revision、基线及增量摘要；同请求成功重放返回原 selection_ref，同 ID 改内容/归属/用途 409，GET 只认同 actor/project/v61 类型其他 404；`edited` 只接同 actor 的原始 v61 filtered previous_ref，拒绝 derived/旧 v60 引用，不扫描隐式新成员；revision 变化旧 expected 409并保留用户编辑，显式追加/排除重验真实成员/资格，最终范围不允许空/超限/跨项目。旧来源不可靠/旧形状 history frozen、跨项目或账号切换仍不允许继承。
- **v60 任务消费与历史不可变。** 既有 `create_annotation_task` 验证 v61 引用的 project/actual members/count/sha/revision 后冻结 `image_ids`，并记录原 `selection_ref`/摘要；确认后 revision 变化拒绝新提交回到核对，不能按筛选条件自动重冻。已受理 task、旧基线/edited/filtered 引用后续编辑不改写（API 实测）。旧 v60 自由选择（逐张/本页/已有引用）路径保留。
- **证据与尚未核实**。`npm run build --prefix frontend` 通过；后端 v61+API 合同定向组合 11 passed、前端 mock 3 passed、真实后端 Chrome 相关组合 5 passed（新 v61 两测 2 passed）。新增真实模块截图 10 张，总 233；source commit 见 handoff/manifest。仅隔离夹具 LOCALLY_VERIFIED，CI_PENDING；有真实截图/几何/请求/DOM断言但未独立人工目视，`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`；真实 field/生产/训练/发布/硬件 `FIELD_ACCEPTANCE=BLOCKED / 独立授权`。

## CL-AI-PRODUCT-EXPERIENCE-R2 CI 失败与复核图片收尾（2026-12-19，上一轮）

- **保持一致**。A 仅修正清洗丢 ACK 的测试时序（`NativeCleaning.vue` 未改）；确认/删除/保留接口、原请求身份、删除计划与项目隔离不变。C 仅补测试夹具/证据，既有 `EvaluationSampleReview.vue`/`EvaluationSamplePreview.vue` 未改。B 修复只扩大原点击守卫的 Element 判定，不隐藏 overlay、不改全局 pointer-events、不改其他 Dialog 生命周期、权限或敏感合同；四份保护文档未改。
- **A · 发现差异（证据夹具抢跑）/ 已修正用例**。原两条用例在真实确认服务端回执前就点刷新/读 `/result`，且可能撞上 catch/finally 的 `refreshing` 单飞刷新。修正为 `route.fetch` 后校验真实成功回执并在 `route.abort('failed')` 完成后发出测试可等待信号；先独立读取原 task `done`，再等内部刷新 list/result 及 loading 结束，然后实际点击“刷新任务”等 list 响应；删除/保留确认计数与最终 `done`、素材结果/字节、回执与隔离断言均保留。结论：**夹具抢跑；UI 行为保持一致**。
- **B · 发现差异 / 已补齐（生产缺陷）**。`Algorithms.vue.activateAlgorithm` 的 `HTMLElement` 判定漏掉 SVGElement，使点击卡片“更多操作” SVG 图标绕过 button 排除守卫而 `choose(id)`，重开算法详情遮罩，并造成 `is-closing` 残留/分页点击被拦。诊断发现关闭后 region 隐藏但顶层 `.algorithm-detail-dialog/.el-overlay` 仍 `is-closing`；改为 `instanceof Element` 后不再重开。测试同时在 Footer 关闭/报告 Esc 后等待可见遮罩退场、URL 清 `algorithm`，确认更多菜单不重开旧层，再按可访问名称“第 2 页”点击真实分页。结论：**真实点击守卫缺陷 + 已补齐**，原有嵌套返回/筛选/导航保留。
- **C · 发现差异 / 已补齐（证据可读性）**。原 3 张复核截图的夹具为 1×1 SVG 与 1×1 metadata，虽能证明 img 加载成功但无法证明可读图片/框线。现用统一 640×360 fixture 生成 3 张不同颜色/形状/位置的 SVG 与互异 SHA，同时贯穿预览 URL、样本摘要与持久回执；断言实际 naturalSize、>=240×135 CSS、16:9、在预览区和视口内、GT/预测框像素几何与开关可用。正常尺寸未发生裁切/偏移，保留原预览组件源码。旧 `experience-r2-final-review-initial/next/cross-page-*` 图仅保留为历史/状态与交互证据，不具可读图验收效力。结论：**证据缺口 + 已补齐**。
- **尚未核实**。正样本全量 AI 冻结等待 Owner 独立授权；新 3 张可读图只做自动加载/尺寸/几何/框线断言与文件非空，未独立人工目视，`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`；精确新 SHA 的 CI 待单次查询，故 `SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / CI_PENDING`；`FIELD_ACCEPTANCE=BLOCKED / 独立授权`。

## CL-AI-PRODUCT-EXPERIENCE-R2 最后一轮整改（2026-12-18，最新）

- **保持一致**。唯一开发分支、Draft PR #18、VERSION `42.24.592`、原 API 路径/字段/语义、POST 复核通道、权限/项目隔离、正式 GT/CAS、冻结 Test 集合、训练/补数资格、原请求身份与回执校验、原生任务/转换/发布/存储 Owner 均未改。B 项沿用上一轮失败关闭：正样本全量 AI 冻结仍待独立授权，不新增 v60 字段或公开冻结接口。
- **P1 · 发现差异 / 已补齐（复核弹窗看图）**。`NativeEvaluation.reviewTargetFor` 只接受 `frozenUrl` 验证通过的预览地址并携带原样本框级字段；`EvaluationSampleReview` 复用 `EvaluationSamplePreview` expanded，桌面两列、≤760px 单列，标题/Footer 可见、正文滚动，图片缺失/加载状态与复核表单同区。读取失败保留当前图并显示错误；失败/迟到响应不能覆盖新样本。结论：**发现差异（之前弹窗无图）+ 已补齐**。
- **P1 · 发现差异 / 已补齐（原回执草稿保护）**。`EvaluationSampleReview.read` 不再将自行输入记为 baseline；只有验证通过的服务端反馈才更新 baseline 与读回状态。空回执/失败保留本地观察、说明和 dirty；可编辑持久记录保留未保存输入，confirmed 终态只读展示服务端结论；保存不同结论回填实际持久值。已测取消确认后原样本/原草稿不变，无额外 POST。结论：**发现差异（原空回执会清掉 dirty）+ 已补齐**。
- **P1 · 发现差异 / 已补齐（关闭焦点）**。`NativeEvaluation` 移除 `closeReview` 固定 1000ms 延时，改为 `@close` 记关闭身份、`@closed`（Element Plus afterLeave）后清理 + Vue `nextTick` 回当前样本按钮；跨页按钮不存在回 `[data-review-list]`；避免旧延时抢新弹窗。`TrainingIteration` 的 viewer 旧 1000ms 同步改事件模型+可见状态，保留原验收。结论：**发现差异 / 已补齐**。
- **P2 · 发现差异 / 已补齐（AI 确认页留白）**。`AiCreateDialog`/`AiAnnotationCreate` 解除外层 stretch 与 `max-height:none` 叠加，dialog 按内容贴合（1440 短确认页约 497px 而非 876px），`align-self:center`；长正文/提示词展开时仍由 `.create-scroll` 域内滚动，125%/150% Footer 可见；原有入口、三步动作、在途/待核保护未改。结论：**发现差异 / 已补齐**。
- **尚未核实**。B 精确正样本冻结等待 Owner 独立授权；新增 11 张截图只做非空/尺寸/真实加载/DOM/交互自动证据（复核图与 AI 确认页），无独立人工目视；`SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / CI_PENDING`、`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`、`FIELD_ACCEPTANCE=BLOCKED / 独立授权`。

## CL-AI-PRODUCT-EXPERIENCE-R2 独立验收收尾整改（2026-12-18，最新）

- **保持一致**。菜单名称/分组/顺序、VERSION `42.24.592`、Draft PR #18、分支、原 API 路径/字段集合（A 只改内部适配器委托；B 不改 v60 公开请求字段）、项目隔离、正式 GT/CAS、原冻结引用/显式选择/排除项、提交待核/恢复身份、测试/训练数据隔离、任务/转换/发布/存储 Owner 均未改。新增的只有内部关键字委托、失败关闭提示、滚动/布局约束、既有详情的日志 Tab 入参、以及只读导航状态；不新增第二个图片查看器或第二套数据 Owner。
- **A · v61 兼容保持一致**。`app.py` 列表/IDs 旧位置形参顺序与兼容入口保留，服务委托改为关键字传参，修正 `sample_kind` 后 `source_batch_id` 等错绑；`platform_core/material_catalog_api.py` 的 HTTP 适配器同步显式关键字。`reader_view`、`narrow`、`expected_revision`、`dataset_id`、来源/质量/日期/标签筛选的旧合同测试通过。结论：**保持一致**。
- **B · 发现差异 / 已保护，精确冻结尚未核实**。上一段历史“positive 映射 annotated”的记录已被本收尾整改取代：正样本必须与 v61 谓词一致（正式 annotated 且 `box_count>0`）；由于 v60 公共请求不能再接 `sample_kind` 且无可合法复用的选择引用，`Materials.vue`、`useAiCreateMaterials.ts`、`AiCreate.vue` 现对正样本全选冻结/继承冻结失败关闭并保留原选择，改为逐张/本页显式选择；负样本、旧 `annotated/confirmed_empty/partial/prior_ref` 调用语义未改。历史 annotated 零框仍会经 `annotation_state=annotated` 多选，故**精确正样本冻结结论=尚未核实/未完成**；需 Owner 授权版本化精确谓词或新冻结机制（详见 handoff；最小授权方案已列）。结论：**发现差异（错误已阻断）**，不能写完成。
- **C · 发现差异 / 已补齐**。`AiCreateDialog` 外层限制视口高度并设纵向 flex；`AiAnnotationCreate.dialog-mode` 只让正文 `.create-scroll` 滚动，标题/步骤和 `.create-footer` 固定，原 standalone 路径保持。三步骤在 1440×900 和真实 Chrome 125%/150% 均有可见 Footer、Tab/Shift+Tab 与键盘步进证据；四入口、提交待核/恢复守卫、原焦点返回保留。结论：**保持一致（仅修复溢出）**。
- **D · 发现差异 / 已补齐**。转换记录表行尾新增真实 `OverflowActionMenu`（`查看详情`、`任务日志`）；`ConversionDetail` 仅新增 `conversion_detail_tab=logs` 初始 Tab 入口，日志仍走原 `loadConversionLog`；原“详情”、`新建转换`、记录弹窗恢复和版本来源未改。Esc 只关菜单并继承触发器焦点，不冒泡关闭父弹窗；宽屏与真实 125%/150% 菜单/按钮在视口与表格内，详情→关闭返回记录弹窗已用点击/键盘断言。结论：**发现差异（之前缺失）+ 已补齐**。
- **E · 发现差异 / 已补齐**。独立 Test 样本复核新增上一张/下一张、左右键、跨页同 issue/sort/classId 导航、同一 evaluation_id/内容 SHA 校验与失败保留当前图；未保存草稿取消/确认、提交/待核阻止切换、保存仍走原 review 写通道；关闭焦点回当前样本。困难样本新增 MaterialPreview 连续查看弹窗，两个队列各自按原 cursor/offset 顺序跨页，只切换当前查看项，保留多选、原任务/请求/回执/采纳确认；键盘只在活动 viewer/复核弹窗且非输入控件生效，卸载清理。结论：**发现差异（U12 缺口）+ 已补齐**。
- **尚未核实**。精确正样本冻结依赖新增 Owner 授权，当前仅失败关闭保护；新增 19 张截图只做非空/尺寸/真实加载/DOM/交互自动证据，未独立人工目视，`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`；`SOFTWARE_ACCEPTANCE` 为 A/C/D/E 本地定向通过 + B 部分、最终精确 SHA CI 待查询；`FIELD_ACCEPTANCE=BLOCKED / 独立授权`。

## CL-AI-PRODUCT-EXPERIENCE-R2 补充整改（2026-12-18，最新）

- **保持一致**。菜单名称/分组/顺序、VERSION `42.24.592`、Draft PR #18、原路由名称、旧深链、API 路径/权限/项目隔离及正式 GT/CAS、上传待核验、转换/交付/外部发布、Task 安全核心均未改。旧 `/ai/create` 及 `/training/reports/:id`、旧版本报告 URL 保留为 redirect；旧素材上传/ZIP URL 仍按既有 R2 规则 redirect。
- **发现差异 / 已补齐（AI 创建）**。`AiTasks` 与素材库共用 `AiCreateDialog` 弹窗宿主：任务目录按钮、素材选中/冻结、ZIP 已完成批次及旧 `/ai/create` 四入口均进入同一个 `AiCreateDialog`，标题“创建 AI 自动标注任务”；素材库打开时背景保持素材库，ZIP 打开时保留上传弹窗与原批次，关闭后返回原触发按钮。创建在途/待核验仍按 `AiCreate.hasActiveWork` 阻止关闭。AI 冻结公共请求不新增字段：`sample_kind` 调用前映射已有 `annotation_state`，`AnnotationSelectionReq` 恢复既有字段集合。
- **发现差异 / 已补齐（报告与评测弹窗）**。`TrainingTasks`、`Algorithms`、`QualityCentre` 均用共享 `NativeTrainingReport` 业务弹窗，主标题统一“训练报告与评测”；旧 `training-report` / `version-report` 路由改为列表背景 + report query（原 `tab/view/issue` 映射为 `report_tab/view/issue`，白名单 `back/returnTo`、任务/算法/版本 ID 保留）。质量中心任务报告、FP/FN、困难样本入口在质量中心原地打开并关闭返回原记录；报告内任务/版本/转换/交付/回执切换均绑定宿主事件。初始化回执按钮移入“身份与来源”操作位，不再单独占块。
- **发现差异 / 已补齐（版本列与窄宽）**。算法详情版本表“操作”列右对齐，`.algorithm-version-actions` 右对齐且换行仍靠右；宽屏每行常驻“详情 / 训练报告 / 转换 / 模型交付 / 更多”保留。移除转换记录内重复“创建转换”入口，统一“新建转换”；算法库“来源”筛选在 761–1150px 不再落入 auto 窄列。真实 Chrome 125%/150%（物理 1280×720）验证来源筛选文字可读、版本菜单和转换记录动作不越界、新建转换文字高对比。
- **发现差异 / 已补齐（同类排版）**。存储表格名称/标识/默认层级，容量、状态、操作对齐；状态徽标整体换行，检测时间与凭据状态分行；编辑表单按“连接与类型 / 路径与适用配置 / 访问凭据”分组，错误贴到对应字段。素材详情保留三 Tab 统一事实列，补质量状态/数据集、B/KB/MB 真实可读字节、截断技术 ID/SHA 的复制/全文入口。AI 创建右侧摘要只保留核对事实，标签数量与完整列表分离按需展开；窄宽整组降列且复选框与文案同行。同步弹窗移除重复的最小化按钮与重复阶段文案；Uppy“浏览文件”采用统一按钮样式。
- **尚未核实**。新截图只做到真实加载、非空、DOM 几何和业务断言；无图像输入的模型未做肉眼审美判断，`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`。全量回归/真实同步/训练/转换/发布/硬件仍交精确 SHA 的 GitHub-hosted CI 或独立现场授权。

## CL-AI-PRODUCT-EXPERIENCE-R2（2026-12-18，初轮）

- **发现差异 / 已补齐（共享标题区与按钮）**。新增 `WorkspacePageActions`，通过独立 SPA 页头标题区的 Teleport 操作位承载一级页面主操作：算法库（同步畅联云 / 新增算法）、素材库（上传素材 / 更多操作）、训练任务（新建训练 / 批量操作）、AI 任务（新建任务）、标签管理（新增标签）、AI 辅助配置（新增视觉模型）、存储管理（刷新 / 新增存储源）、部署资源（新增部署资源）、训练环境（上传 .pt 母模型）、视频切帧（创建切帧任务）、自动清洗（创建自动清洗任务）、母模型评测（新建评测）。页头在真实 Chrome 125%/150% 缩放下自动换行，不产生横向溢出（`pc-layout-matrix` 3 项通过）。原页面级操作、已有回退入口和既有菜单分组保留，未新建第二套页面或第二套按钮组件。
- **发现差异 / 已补齐（算法库）**。去掉卡片区域固定最大宽度，横向大卡片仍一行一个并随侧栏/缩放自适应；点击卡片非交互区域直接打开版本详情。每个版本常驻“详情 / 训练报告 / 转换 / 模型交付 / 更多菜单”；转换记录与新建转换收进“转换”业务弹窗，仍在转换记录内右上提供“刷新 / 新建转换”。更多菜单保留训练溯源、独立评测、训练任务、外部发布、困难样本与继续训练、下载、回退/删除/退役相关原能力；模型交付无资格时禁用并说明原因。卡片和版本操作未删 API、权限、生命周期安全或原 Owner。
- **发现差异 / 已补齐（畅联云同步）**。算法库与平台对接共用 `useChanglianSync`（同一 operation 身份、`sessionStorage` 待核验、读取/轮询/历史、手动 POST 前确认）；刷新或切换项目不串账，历史/进行中状态可恢复。已同步算法库入口：运行中旋转图标与“正在同步”真实状态、620px 业务弹窗、真实阶段/已处理数量（不把子阶段冒充全流程百分比）、最小化/关闭不取消同步、右下浮动任务条可重新展开、成功后刷新算法列表但保留筛选/分页。`PlatformIntegration` 原同步区继续使用同一组合状态，不重复发写请求；真实远端同步本轮未执行，隔离 mock 只作界面/状态验收。
- **发现差异 / 已补齐（素材库与标注）**。新增八状态 Tab：全部 / 正样本 / 负样本 / 待标注 / 待审核 / 已标注 / 未检查 / 已处理；正样本=`annotation_state='annotated'`且真实框数>0，负样本仅`annotation_state='confirmed_empty'`，未标注/草稿/AI 候选不计入。`sample_kind` 是 v61 Material Reader 的可选增量筛选参数，SQLite/PostgreSQL read filter 与现有 `MaterialFilters` 共享同一语义；旧请求缺省仍执行原行为。AI 冻结保持既有公共请求结构，调用前将 positive/negative 映射为已有的 `annotation_state`（annotated/confirmed_empty），不新增字段。多标签 Popover 现显式展示已选标签、单项取消、清空、应用/取消并保留重复 `label`；应用 badge 显示中文标签名。全部人工标注入口统一“标注”/“批量标注”（Soft 按钮、统一图标、无下划线），标注仍进入原正式 Annotorious 队列；质量中心问题表中的标注/素材详情也改为共享 Soft/Secondary 按钮（保留原 link 语义）；审核/AI 预标注仍独立。
- **发现差异 / 已补齐（素材详情）**。右侧改为“标注信息 / 素材信息 / 使用记录”三 Tab，标注状态、标签、框数、最近标注、对象列表，素材尺寸宽×高、来源、存储、文件大小、创建/更新时间及按需技术详情；使用记录仍经原接口读取。Footer 保留上一张/当前序号/下一张/原有功能/关闭/标注，关闭位于标注左侧且固定可见；上一张/下一张可跨页，左右方向键仅在顶层素材详情且非输入/未保存/其它弹窗覆盖时生效，迟到详情按原请求身份/取消保护；原 Panzoom、缩放、平移、适应、原图、全屏、框开关、未保存保护保留。
- **发现差异 / 已补齐（AI 创建、连续浏览与报告）**。AI 创建第二步恢复模型选择卡片与标签多选卡片（默认/类型/绑定标签/已选数量/搜索/上限），保留模板联动、提示词渲染、参考图、单图试跑及恢复默认提示词；模板切换清空不匹配的模型绑定，切换模型对旧试跑正确失效。AI 审核移除“页面在弹窗外即全部阻止”和 `.el-dialog` 目标误拦截，保留未保存/输入焦点/嵌套弹窗保护；正式标注页与母模型评测补充同类方向键导航，复用原未保存/资格保护。训练报告初始化回执从 Tab 行移到“训练溯源”的“初始化模型与回执”；困难样本与继续训练改为 XL 业务弹窗，内部仅“挖掘可补充素材 / 任务历史与核验”两 Tab，原任务、候选、补数冻结、继续训练回执与 Test 排除语义未改。
- **发现差异 / 已补齐（存储与旧上传深链）**。存储管理表格改为“存储源名称 / 类型 / 容量 / 状态 / 操作”，容量未提供时显示未提供而不伪造；测试连接/编辑/更多使用统一次级/菜单控件，不显示裸下划线。存储重扫弹窗按四步指示器仅展示当前主要阶段（配置/差异确认/类别映射/应用结果），保留真实阶段进度、差异摘要、默认安全的破坏性策略、外部映射、一次确认与实际回执；仅图片扫描可合法跳过映射解释页。`/materials/upload`、`/materials/zip` 旧 URL 经 redirect 恢复素材库背景 + 统一上传/ZIP 弹窗，路由名保留，`back/returnTo/job/target_storage_source_id` 深链参数保留；关闭弹窗保持原 Uppy/ZIP runtime，离开素材库才销毁。
- **保持一致**。未改任何既有 API 路径/响应/错误码/权限/项目隔离，未改 SQLite 正式 Owner、正式 GT/CAS、上传/待核验/删除冻结计划、训练/转换/交付/外部发布 Owner、Test/退役隔离或任务安全核心；没有新菜单、第二套 Store/上传框架/图片查看器/设计系统。新增 `sample_kind` 仅是可选的只读筛选与 AI 冻结同源语义。
- **尚未核实**。新增 24 张真实构建截图仅完成尺寸/非空/真实加载/DOM/业务状态证据（其中 1 张为真实 Chrome 125% 算法库缩放），本模型无图像输入，`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`；最终 HEAD 的 GitHub-hosted CI 尚未查询；全量 pytest、全量 Playwright、pc-layout 全矩阵、真实同步/训练/转换/发布/硬件现场未在本地突破安全边界执行。

## CL-AI-PRODUCT-DESIGN-SYSTEM-FINAL（2026-12-17，最新）

- **发现差异 / 已补齐（全局设计系统与共享控件）**。唯一正式设计规范与 Token 源为 `docs/architecture/design-system/MASTER.md`、`workspace-tokens.css`、`workspace-controls.css`；普通业务按钮统一按钮/菜单/焦点/Teleport 表面，不出现默认蓝色下划线；全站保留下载/样本等真实内容链接。核对发现 9 个组件仍有旧蓝色品牌回退值，已统一为主色 `#315BE8`、悬停/选中与焦点 Token；控件预览的数据范围多选补可清除，不改变业务数据 Owner。
- **发现差异 / 已补齐（算法库与模型交付）**。算法详情、版本详情、创建转换、转换记录、转换详情、模型交付、训练报告、独立评测、困难样本已从算法库背景以弹窗/嵌套 query 层打开；父层不卸载，关闭后焦点回到原触发控件；列表筛选、深链、刷新保留。模型交付补充当前阶段/阻断项/下一步、合法当前版本的回退入口与远端核对入口，仍只调用既有交付/发布 Owner；不自动发布、不自动修改远端。
- **发现差异 / 已补齐（素材库、素材详情与上传）**。恢复六状态 Tab、服务端多标签筛选、筛选草稿/已应用 chip 分离、来源即时筛选、大图/标准/紧凑密度、隐藏复选框与悬停/多选显示、跨页选择、分页跳页、底部批量栏与分页防遮挡、列表和图片优先详情弹窗。被上一轮重构漏掉的 v61 `annotation-counts` 真实范围统计已以紧凑“标注统计”弹层恢复，失败或缺失不显示 0；未以当前页数量假造。上传继续复用 Uppy/MaterialUpload、原批次/请求身份和待核验保护；紧凑弹窗完成后返回素材库并选中刚上传素材；Embedded 复用同一只读图库、选择与顶部“上传素材/更多操作”规范，写操作回到正式 SPA。
- **发现差异 / 已补齐（AI、训练报告、训练策略）**。AI 任务目录与自动清洗统一 Tab/标题，创建任务进入同一任务流弹窗，详情/审核/清洗/失败导出及真实回执保留，未把三栏审核改成单栏。训练报告按五个 Tab 重组，概况来源切换与核心指标、归档/绑定/版本/困难样本证据折叠保留；归档 best.pt、历史最佳、最终 Epoch、独立 Test 语义分离，归档 Epoch 不借用历史/EarlyStopping，最终 Epoch 不非法回退。训练策略保留首次/迭代、参数分组和默认值/保存/未保存保护。
- **发现差异 / 已补齐（此前两个正常业务缺口）**。存储重扫的非图片格式质量报告、类别映射及正式同步确认已由 Vue `StorageRescan` + `LabelMappingReview` 承接，YOLO/COCO/VOC 的扫描、映射、冲突策略、质量确认由正式表单提交；`旧版存储配置（兼容）`保留为可选显式入口，不再是正常业务的必经路径。外部发布的远端状态核对已在 SPA `ExternalPublish`/`ModelDelivery` 实现；合法回退通过当前版本的交付动作进入既有算法生命周期，仍不自动发布或改远端；旧版外部发布宿主保留为兼容路径。本块**覆盖并纠正**下方 2026-12-16 块中“存储重扫、外部发布仍依赖旧版”的旧记录。
- **保持一致**。SQLite 正式 Owner、FastAPI 路径/参数/响应/错误/权限、项目隔离、正式 GT、CAS、原请求恢复、Test/退役素材隔离、任务安全核心、上传/删除/转换/交付/发布 Owner 与历史证据均未改；未新增第二套业务 Store、选择 Store、上传框架、图片查看器或 Router。上传关闭保护、ZIP、真实任务身份、批量任务状态和刷新行为保留。
- **保留的显式兼容路径（不作为正常业务必经路径）**。训练任务 `legacy_only` 旧摘要的旧版停止/恢复/删除仍可在详情内经显式兼容入口进入旧任务页；存储页保留可选“旧版存储配置（兼容）”；Legacy 顶栏保留系统级旧版兼容入口与旧版外部发布宿主。正常 Vue 页面已提供相应正式流程、入口和状态，不再要求用户回旧版业务才能完成。
- **尚未核实**。64 张新增仓库截图仍待 GPT 真实目视（本模型无图像输入）；新源码/证据提交的 GitHub-hosted CI/Artifact 尚未取得；真实训练、硬件板端、生产 OSS/新畅联、真实 Agent/SDK 及生产部署保持独立授权。未在本地执行全量 pytest/全量 Playwright/重型训推。

## VUE-FINAL-PRODUCT-RECTIFICATION（2026-12-16）

- **发现差异 / 已补齐（素材库产品整改）**。正式 SPA 素材库恢复六个状态 Tab（全部、待标注、待审核、已标注、未检查、已处理）、紧凑筛选（标签支持多选，保留服务端 `label` 多值过滤）、网格与列表、统一上传素材弹窗、素材选择与仅选中后出现的底部批量栏。六个 Tab 复用 v61 Reader 的 `annotation_state` 与 `processing_status` 真实过滤；上传图片复用 MaterialUpload/Uppy，ZIP 复用 ZipImport；卡片详情保留完整信息，普通画廊不显示技术 ID、SHA 或存储路径。清空项目使用正式 Vue 删除预检、项目名称确认和服务端授权。Embedded 素材库复用同一浏览组件，顶部只保留“上传素材”和“更多操作”，写操作引导至正式 SPA，原 Legacy 素材库未删除。未新增后端查询 Owner、选择 Store、上传框架或图片读取 Owner。
- **发现差异 / 已补齐（统一业务返回）**。独立 SPA 标题左侧统一使用 `WorkspaceBackButton`；业务父页面和合法跨宿主来源分开显示，禁止右上角账号区放置全局返回。`TrainingTasks.vue` 的查询更新、素材页与训练报告的合法上下文传播保留 `returnTo`/`back` 等必要字段；进入其他一级菜单结束旧返回链，切换项目不继承原项目冻结引用。统一按钮经 `router.push` 或兼容路径离开时复用既有 `onBeforeRouteLeave`、`onBeforeRouteUpdate`、`beforeunload`、`workspace-before-leave`、`workspace-before-logout` 及编辑器离开保护；未把 `window.history.back()` 作为正式返回 Owner。
- **发现差异 / 已替换（正常业务 Legacy 入口）**。Algorithms、QualityCentre、Materials、MaterialUpload、ZipImport、TrainingTasks、NativeTrainingReport、AiCreate/AiReview、NativeCleaning、ConversionCreate/ConversionDetail、PlatformIntegration、AiConfiguration、ExternalPublish、ChangLianData、TrainingEnvironments、StorageManagement、ServiceNodes/CatalogPreview 等页面移除分散的“完整/原生/原页面工作台”重复按钮；必要兼容入口集中到侧栏底部“旧版兼容入口”，并保留当前项目、页面以及可用算法/版本身份。删除仅针对已由正式 Vue 或共享壳层接管的入口，未修改原服务端权限。
- **仍必须依赖 Legacy 的实际业务（如实登记）**。（1）训练任务 `legacy_only` 旧任务摘要：Vue 已可读取详情、训练报告与恢复资格入口，但其旧版停止、恢复或删除操作仍只能经详情内明确的兼容入口进入旧任务页；正常 Durable Task 不使用该入口。（2）存储重新扫描中非图片格式的标注质量报告、类别映射及同步确认：Vue 已完成扫描、暂停、取消、图片确认与任务状态，仍有该子流程通过“旧版存储配置（兼容）”继续处理。（3）外部发布远端对账/回退：正式 Vue 负责读取状态、预检与发布，远端对账/回退仍保留旧版能力，可通过系统级兼容入口访问。上述三项未被伪造成已迁移，也未从正常 Vue 页面散布。
- **保持一致**。SQLite 正式 Owner、FastAPI 路由与响应、正式 GT/CAS、素材删除冻结计划与引用保护、训练素材永久排除（尤其是 Test）、原请求恢复、训练/转换/交付/发布安全合同、账号与项目隔离均未改；上传保存位置仅扩大正式 Vue 的已有来源选择传递，ZIP 继续使用平台本地存储。
- **尚未核实**。本轮 11 张新截图尚待 GPT 独立目视（本模型无图像输入）；最新精确 SHA 的 GitHub-hosted CI 尚未完成；真实 Chrome 125%/150% 已由现有 `pc-layout-matrix` 用例实际运行通过。正常 Vue 若仍存在 Legacy 依赖，以本轮列明的三项为清单，不声称 31/42 等于全部软件或视觉验收通过。

## VUE-FINAL-PRODUCT-CLOSE（2026-12-16）

- **发现差异 / 已补齐（统一 Vue 入口）**。Legacy 顶栏原先无全局进入正式 SPA 的入口；现新增“正式 Vue 工作区”，按当前项目/页面映射正式工作区并携带安全返回目标，原 Legacy 业务入口、菜单、页面与回退均保留。未删除任何旧功能。
- **发现差异 / 已补齐（跨宿主返回）**。SPA 顶栏在存在合法 `returnTo` 时显示“返回原业务入口”；算法库、母模型评测、AI 创建、标签、人工标注、转换详情、训练报告、素材库、ZIP 导入接入同一 `safeReturnHref` 校验，仍保留原页面操作与返回流程。未改业务 API、权限、数据 Owner、正式 GT、Test/素材永久排除或训练/评测合同。
- **发现差异 / 已补齐（Embedded 与旧评测入口）**。Embedded 素材库新增正式素材库、上传、ZIP 入口并保留原只读选择/详情/回退与原生标注/标签管理；旧独立评测弹窗新增“正式评测工作区”“正式困难样本工作区”入口，携带项目、算法、版本与返回上下文；质量中心训练列表新增“查看恢复资格”链接进入原训练任务详情，恢复资格仍由服务端与既有权限 Owner 判定。三宿主独立重复实现要求按产品裁决登记 `N/A_BY_DESIGN`，业务能力未 N/A；G12.4 采用同一正式 Vue 清洗工作区，真实 Worker/ACK/原回执能力保留。
- **保持一致**。原 SQLite Owner、FastAPI、正式 GT、CAS、原请求恢复、训练/评测/Test 隔离、发布/存储/模型交付 Owner、防止跨项目/跨账号/迟到响应污染的身份校验均未改变；所有既有 Legacy/Embedded 兼容回退保留。
- **尚未核实**。本轮新增 6 张入口/返回截图待 GPT 独立目视；最终精确 SHA 的 CI（含 Node Agent Executor 历史 Windows 失败）未等待；真实 BM1688/Agent/GPU/生产 OSS/新畅联仍为现场授权；R21 全量视觉与 G05.2 延期保持未完成口径。

## VUE-FINAL-ACCEPTANCE-CLOSE（2026-12-16）

- **发现差异 / 已补齐（训练报告摘要语义）**。上一轮摘要的 `bestEpoch` 在归档指标来源下可能借用历史 `result.best_epoch`，把未知归档轮次错误展示为已知；最终轮次也不应在前端额外回退 `completed_epochs/current_epoch`。现归档指标只使用真实 `best_checkpoint_epoch` 并显示“归档 Epoch 未提供”，历史最佳指标按正式读取投影 `best_checkpoint_epoch ?? best_epoch`，最终 Epoch 只使用 `result.final_epoch`；**保持后端指标计算、读取 API、训练执行、报告字段、Val/Test、best/final 与缺失语义不变**。仅修正展示语义和对应标题区分。
- **保持一致 / 合法 150% 场景**。新增浏览器场景复用真实已标注/就绪素材、合法母模型/资源夹具，真实 Chrome 150% 选择资源、母模型、素材和 GT 标签并到达确认页；未更改训练创建参数、准入、预算或提交链路，未提交训练/启动 Worker。现有 17 路由矩阵及其已通过页面不再重跑或重做视觉。
- **保持一致 / 兼容入口**。未删除任何 Legacy/Embedded 入口或回退路径；未调整产品菜单、三宿主原验收口径或权限 Owner；本轮将 G11.1 软件合同与参考图实际模型消费分开记录，将 G17.2 按独立 Vue 训练读取投影关闭；G03.1/G20.1 因原宿主条件未被产品批准而不计入正式关闭。
- **尚未核实**。17 张仓库截图中本轮新增/更新部分待 GPT 独立目视；最终提交的 FRS 与 Artifact 待收；原三宿主/Embedded 挂载范围、参考图实际模型消费、生产/现场硬件及真实 Agent/GPU/OSS 发布按主台账产品裁决表与现场边界保留，不因本次软件修复关闭。

## VUE-FINAL-GPT-REVIEW-REMEDIATION（2026-12-16）

- **保持一致 / 视觉整改**。困难样本与下一轮训练保留原挖掘、任务历史、核验、已审核候选读取、采纳/冻结与继续训练操作，仅增加现有 `MaterialPreview` 预览、信息分组、数量状态、分页合并和截断可复制摘要；素材内容/缩略图继续使用既有素材读取 Owner，未新增后端业务或永久排除规则。转换详情、训练报告/溯源仅调整事实层级、折叠和展示；训练策略仅固定局部控制网格并保留原始 ISO 更新时间；模型交付仅补充预检/未发布区分与角色中文化；Embedded AI 任务仅调整失败标签状态色。原按钮、Legacy 回退入口、路由、参数默认值、API 路径与业务 Owner 均保留。
- **保持一致 / 真实缩放证据**。`pc-layout-matrix.spec.mjs` 仅等待真实表单加载、检查弹窗内部滚动与三步操作/焦点，并用同一真实 Chrome 125%/150% 机制截图；没有改用 CSS zoom，没有重建路由矩阵或引入第二套视觉系统。测试新增的内部滚动与步骤断言不改变生产 UI 合同。
- **发现差异 / 已补齐（展示层）**。困难样本候选原先仅显示 image_id 文本且操作区纵向堆叠，现显示现有素材 Owner 的预览/文件名/资格/选择；转换详情原先概况字段纵向堆叠、质量准入靠后；训练报告成功态摘要未同时展示最佳/最终/Test 与 best/last 身份；模型交付 `AUTOMATIC_CURRENT` 与预检/发布区分不明确；Embedded 失败标签缺少危险色。上述均为展示层修复，不改变训练/评测/转换/交付/标签正式合同。
- **尚未核实**。14 张仓库截图（其中 13 张本轮新生成/更新）待 GPT 独立目视；本轮新代码/证据提交的 CI 待收；G12.4 独立 Embedded 清洗挂载、G11.1 参考图真实模型消费边界、G05.2 延期属产品/模型决定；G14.1 跨页/Embedded 正式治理及本轮未关闭 C/D/E/F 项不因本次展示与证据工作关闭；现场/硬件/生产项仍为独立授权。

## VUE-FINAL-SOFTWARE-DELIVERY（2026-12-15）

- **发现差异 / 已补齐（身份安全）**。SPA AI 失败全量导出的 full 分页原先由前端覆盖服务端 `ok/project_id/task_id`，导致导出模块可能只校验前端自行写入的身份。现已保留旧 full 合同并拒绝服务端返回的异常 `ok=false`、不一致项目/任务身份；缺失 `review_revision`、非法/跳跃游标、`task_error` 与零失败分别处理；行级身份仍拒绝。Legacy 全量导出入口未改；v60 候选、Task 与 CandidateStore Owner 未改。
- **发现差异 / 已补齐（Embedded AI UX）**。`AiAnnotationTasks.vue` 原先同时展示原生创建/原创建、详情/原生详情/原管理、审核候选/原生审核，操作列拥挤。现正常操作统一为“新建任务 / 任务工作区 / 清洗任务 / 查看详情 / 进入审核”，Legacy 创建、审核、管理收进现有 `OverflowActionMenu`（仍可到达）；原 Legacy 入口未删除。共享 `nativeWorkspaceHref`，新增同源业务路径 `safeReturnHref` 校验；`AiTasks.vue` 与 `MaterialLibrary.vue` 复用共享构建，未新增路由框架或第二套状态机。
- **发现差异 / 已补齐（返回来源）**。`AiReview.vue` 与 `NativeCleaning.vue` 原先没有消费 returnTo，从 Embedded 进入后无法直接返回来源。现两页都只在 `safeReturnHref` 校验通过时显示“返回来源”；AI 任务、审核与清洗继续保持原业务 Owner，未建立第二套路由或状态机。
- **发现差异 / 已补齐（UI 精修）**。`ConversionDetail` 去掉与 Shell 重复的转换任务详情标题，普通业务状态/阶段/时间中文化，转换产物前置，技术 ID/原始状态/Worker/Manifest/日志折叠保留；`TrainingPresets` 仅调整分组层级、双语标签、控件宽度、粘性保存栏与内联保存反馈；`ModelDelivery` 仅将 DRAFT/PENDING/PUBLISHED/PARTIAL/UNKNOWN 等显示中文化并保留长文件名查看。训练参数/默认值/权限/保存合同、转换 Evidence 分层与 API 原值、交付发布准入与 Artifact/Weight 绑定均未改。
- **发现差异 / 名称统一**。SPA AI 任务详情的重试按钮由“继续任务（合法重试）”统一为“重试任务”，受理反馈改为“重试请求已受理，任务状态以服务端为准”；仍只调用原 `/retry`、原状态门控与原回执，未改变重试权限或任务状态机。
- **保持一致**。AI 任务状态机、候选/正式 GT/清洗回执、母模型资格与作用域 Owner、训练/转换/交付 API 路径、HTTP 语义与项目隔离未改；未新增通用 RBAC、第二套前端、第二套主题或第二套业务 Store。
- **尚未核实**。G12.4 Embedded 独立清洗挂载仍待产品裁决（当前 Embedded 清洗入口进入同一正式原生工作区并带项目/返回上下文）；G15.1/G03.1/G18.1 等需最新精确 SHA 的 hosted 证据；新截图需 GPT 人工目视（本模型无图像输入）；剩余 C/D/E/F 项不因本轮 UI 与文档工作关闭。

## VUE-FINAL-NATIVE-TAKEOVER（2026-12-15）

- **发现差异 / 已补齐**。独立 SPA `AiTasks.vue` 原先只能按页读取失败图片，缺少 Legacy 的全量失败导出；现新增原生“导出全部失败记录”CSV/JSON，复用 v60 候选分页，导出全部失败页与历史错误字段，支持进度、取消、项目/任务切换中止、零失败和错误不生成文件。Legacy `exportAllAiFailures60` 原入口未改，继续保留。
- **发现差异 / 已补齐**。Embedded `AiAnnotationTasks.vue` 只读预览原先创建、重试、导出全部跳 Legacy；现新增原生 AI 任务/创建/清洗入口，携带当前项目与返回上下文；`MaterialLibrary` 只读预览新增原生标注入口。原 Legacy 创建、工作台、标注入口全部保留，不把只读预览伪装成完整工作台。
- **保持一致**。AI 候选、正式 GT、清洗回执、任务状态机、素材与标签 Owner 未改；上述入口只复用既有 Vue 业务页面和既有 API。
- **尚未核实**。其他 Embedded 只读页（母模型评测、算法版本详情完整操作、转换详情完整操作、标签治理）是否全部接入原生入口；G12.4/G15.1 原验收范围和剩余 C 类证据仍未关闭。

## VUE-MIGRATION-29-PRODUCT-FINISH（2026-12-15）

- **保持一致**。Embedded 转池仍由原 `openAiTransfer60` / `submitAiTransfer60` / `undoAiTransfer60` 与负样本池 Owner 执行；回执与撤销请求、正式 GT 状态未改。AI 任务终态仍来自 TaskRepository，未改 API 或任务状态机。
- **发现差异**。转池结果回执原先缺少稳定关闭入口，面板覆盖检查器导致“撤销原转池”无法按正常流程点击；现保留回执“撤销本次转出”并补“关闭回执”，关闭后可走检查器撤销。终态任务原先仍把 `APPLYING_REVIEW.current_item` 当“当前处理”显示，现终态优先并显示“最终状态 / 任务已结束 · 失败 N 张”，进度标注为“已处理（含失败） / 总计”。Embedded 结束整批的原生 confirm 改为 Vue 确认弹窗，与 SPA 使用五项统计，默认焦点取消、Tab 约束、Esc 取消并恢复焦点；仍由原 Legacy Owner 执行，Legacy 宿主保留原 confirm。
- **视觉差异**。迁移中心去除与 Shell 重复的 h1，原始验收 JSON 收进折叠诊断，任务状态中文化并使用共享 Token；训练策略去除重复 h1；母模型评测历史增加状态色调与本地化时间；AI 任务错误列加截断提示并复用 Token；素材上传与上传任务中心硬编码颜色改回共享 Token；转换详情只把状态/时间显示改为中文/本地格式，原 API 值不改；SPA 结束整批五项统计单行对齐，审核修订/待落定技术字段折叠；Embedded 审核工作台色值改回共享 Token；素材库、公共/算法负样本池、AI 创建选择卡及训练选材图片卡收紧选中强调（不再整卡淡蓝），素材库批量区收紧、辅助信息降级、首屏图片框放大，选择/跨页/标注/冻结功能不变；训练报告仅压缩指标区间距并区分最佳/最终/缺失面板，指标基准、血缘和缺失语义不变；场景检测表长字段增加截断提示、操作入口分组换行，状态显示改为中文但原始 API 状态判断不变；转换详情将业务概况/质量准入/产物/技术诊断分层，Manifest 与执行证据折叠但日志/参数完整保留；训练策略仅将既有参数按训练基础/训练控制/优化器与学习率/数据增强/资源与调度分组，参数、默认值、权限与并发合同不变；畅联云数据产品/版本/权重 ID 单行省略并保留完整 title，数据与 API 不变；转换历史任务 ID/产物/诊断单行省略并保留完整 title，诊断抽屉与任务操作不变；AI 任务名称/ID 单行省略并保留完整 title，失败证据/文件名提示与任务操作不变；存储管理地址/Bucket 单行省略并保留 title、生命周期表长字段有界提示，存储源与删除/归档合同不变；训练环境 GPU/错误列与母模型结构列增加有界提示，安装受理、资产资格与验证合同不变；服务节点卡节点 ID 单行省略并保留完整 title，节点地址增加 title，心跳/能力/Worker/GPU 证据与调度判断不变；模型交付标题和资产文件名允许长词换行，发布/存储/硬件证据与幂等合同不变；共享 MaterialPreview 仅中性背景/文字/按钮边框迁回 Token，标注框颜色、缩放和图像读取合同不变。功能、请求和 Owner 未改。
- **权限映射**。系统无通用角色表；训练策略/迁移中心使用既有用户名 allowlist，训练策略 GET 的 `can_edit` 驱动前端只读态；素材与 AI 审核对已验证项目用户仍为同等写权。会话 provider 独立、logout 撤销、逐图补审禁用整批均为既有合同，未新增角色。
- **尚未核实**。G12.2 完整角色/跨项目/只读矩阵（当前无通用角色表，只有 allowlist、会话与逐图策略证据）；视觉 B/D 组人工目视；最新 SHA FRS。

## VUE-MIGRATION-28（2026-12-15）

- **保持一致**。AI 结束整批仍只走 `/annotation-tasks/{task}/decisions`、CandidateStore、正式 GT 与 TaskRepository；SPA/Embedded 未复制第二套 Store。Embedded 结束整批复用原 Legacy 审核 Owner，转池撤销复用原 `undoAiTransfer60`；逐图补审仍由服务端策略禁止整批拒绝。训练报告继续读取 v44/v12，Val/Test、best/final、归档绑定与缺失语义未改；训练任务与版本详情未改 API、任务状态或权限。
- **发现差异**。SPA 结束整批补充任务/迭代过期回执保护、跨 Tab 精确删除、损坏记录原值保护、无 Web Locks/安全上下文提前禁用、回执 404 原编号重试；Embedded `AiReviewWorkbench` 原来没有结束整批与直接撤销转池，现已补入口并通过真实隔离测试（per-image 任务按钮禁用）。cleaning 丢失删除确认 ACK 后原先隐藏待核对标记，现始终显示且只在显式刷新确认任务 done 后清除。报告指标改为紧凑三列矩阵并标注口径，截断 SHA 增加复制，指标全缺显示一条说明；训练任务资源/诊断长身份增加截断；版本详情嵌套 `training_lineage` 不再显示 `[object Object]`。
- **尚未核实**。G12.2 三宿主/角色权限完整矩阵；G18.1 全部截图人工目视；R21 真实 Chrome 125%/150% 缩放；最新精确 SHA 的 FRS 结果。视觉结论保持 `VISUAL_NOT_VERIFIED`。

## VUE-MIGRATION-27-R2（2026-12-15）

- **保持一致**。AI 审核“结束整批”复用既有 `/annotation-tasks/{task}/decisions`、CandidateStore、正式 GT Owner 与 TaskRepository 终态，不改变拒绝语义、权限、CAS 或任务终态；训练任务仍复用原暂停/继续/停止/删除/恢复 API 与确认；训练报告仍读取 v44 报告与 v12 版本详情，Val/Test/最佳/最终/归档绑定字段未删；训练创建保留三步、全部字段、默认值、草稿、跨页选择、冻结引用与原请求。
- **发现差异**。独立 Vue 审核页原先缺少任务级“结束整批”，混合任务会停在 `AWAITING_CONFIRMATION`；现已补次操作入口、真实计数确认弹窗和原回执恢复，逐图补审任务按服务端合同禁用整批拒绝，Legacy 同功能保留。报告弹窗内重复标题、事实松散、原始 ISO/英文状态、嵌套血缘显示为 `[object Object]` 已修正。训练详情原两行按钮合并为单一工具栏，删除记录从主操作区移入“更多任务操作”，仍保留确认与原入口。创建第三步从一行素材数改为真实 Train/Val/Test、基座、参数和冻结引用确认。
- **尚未核实**。G12.2 的 Embedded 转池撤销、三宿主同条件与角色权限矩阵；G18.1 的 1280/1920 真实非空报告人工目视与归档 best/Test 权重绑定缺口；真实 Chrome 125%/150% 缩放；G15.1/G03.1 托管真实训练链和当前版本删除/回退原回执的精确 SHA CI。视觉结论保持 `VISUAL_NOT_VERIFIED`。

## VUE-MIGRATION-19

- **保持一致**。母模型扫描、登记与安全校验仍由原任务处理，AI 创建保留原请求待核和正式提交，清洗删除继续使用原索引删除计划及回执，保留原图字节。平台映射保留修订校验和只读对账。
- **发现差异**。母模型扫描结果集中显示数量、状态和容量。独立 Vue 的 AI 最终核对展开为单列，收紧摘要。原创建工作台注明参考图仅作为任务记录。清洗复核动作前置，用户须明确勾选拟删除项，服务端建议只显示在建议列。平台映射表收紧列宽，固定操作列，目标标识保留在完整名称提示中。
- **尚未核实**。三宿主同条件及真实 125%／150% 下的全套动作，高容量母模型候选，以及清洗混合删除失败的浏览器恢复路径。
- **发现差异**。独立 Vue 总览在服务端核心快照准备中进行有限次读取，区分普通读取失败，保留项目身份和最后确认的指标。

## VUE-MIGRATION-12

- **保持一致**。ZIP、母模型安装、标注和公共池继续复用原 API 与正式 Owner。
- **发现差异**。ZIP 解析摘要与映射并列。安装统一发送资产摘要并保留待核记录。公共池可独立读取选中素材的原图与正式标注。
- **尚未核实**。ZIP 单图用途和正式预检、安装原操作查证、完整 Embedded、公共池并发全矩阵。

## VUE-MIGRATION-11

- **保持一致**。ZIP 沿用 Uppy、任务 Runtime、v19 入库和标签 Owner。母模型保留既有资产、资格、扫描和安装 Owner。图库预览、选择、GT 及删除保留现有入口或操作菜单。
- **发现差异**。ZIP 待确认深链进入 Vue 三步确认。母模型详情使用独立状态和页签，上传先核对文件，安装先核对原资产摘要。桌面图库使用三至四列，支持从页外已选项读取正式详情。
- **尚未核实**。ZIP 单图用途和全状态恢复，扫描与安装跨刷新，公共池并发与大型选材，人工标注和 AI 清洗完整隔离验收。

## R19 · 10A 与母模型目录

- **保持一致**。图片回执按原 request_id 查询，删除沿用冻结计划与逐项回执，ZIP 沿用 v19 Runtime。母模型上传、安全校验、资格核对、扫描及安装继续通过原入口。
- **发现差异**。显式素材选材统一存储账号、项目槽位下的 ID 和目录修订，删除结清后重新核对剩余成员。ZIP 详情深链及取消确认改用 Vue 弹窗。母模型目录增加摘要、筛选和窄屏列表，训练创建的母模型问题入口直达资产页签。
- **尚未核实**。20k/30k 精确 SHA CI、跨标签页负样本全链路、ZIP 映射及混合用途原生确认、母模型与训练草稿往返全链路。

## R19 · 窄屏素材图库

- **保持一致**。素材预览、上传、标注、排序分页、选择和删除继续使用当前入口及服务端合同。
- **发现差异**。窄屏的目录、任务及治理入口与批量选择各自可展开，390 像素图库使用双列图片。
- **尚未核实**。公共负样本池的照片优先布局及图库所有视口、权限和历史状态。

## VUE-MIGRATION-09

- **保持一致**。公共成员增删改、标注 CAS、ZIP 轮询与上传及清洗提交继续复用原业务 Owner。
- **发现差异**。公共池及人工标注独立读回后结清；素材选择按修订恢复；ZIP 已受理任务原生展示进度与结果；清洗工作台区分导航与操作。
- **尚未核实**。恢复操作级回执及现场 Worker、ZIP 标签映射及混合用途原生流程、AI 清洗正式结果及回滚、全工作台三端配对。

## VUE-MIGRATION-08

- **保持一致**。训练写入复用 v48，恢复证据复用 v62。公共池沿用成员预检、原 operation ID 与确认；ZIP 保留原 Runtime、Uppy 和完整工作台；人工正式提交仍使用现有 CAS。
- **发现差异**。训练动作回执在当前详情弹窗可见；公共成员选择只在修订匹配时刷新恢复；ZIP 标注历史展示上限；浏览器无法记录待核状态时暂停正式标注提交；Embedded 素材筛选图标缩回正常尺寸。
- **尚未核实**。恢复完成凭证跨 attempt 对账、正式浏览器 GT 写后读回、完整导入和 AI 清洗、其余页面的三端对照。

## 05G 与素材、标注批次

- **保持一致**。恢复仍向原训练任务请求校验。公共池保持同域跨页选择。ZIP 保留 Uppy 和原历史查询。人工标注保留切图、缩放及正式保存入口。
- **发现差异**。训练未知回执持久化，公共池切域重置预检，ZIP 历史可局部分页并重试，人工标注窄屏可折叠队列，AI 审核弹层关闭前暂停全局快捷键。
- **尚未核实**。真实 Worker 和 Checkpoint、冻结集合写后读回、真实导入、正式 GT/CAS 写入及 Legacy/Embedded 全链路对照。

## P0 训练任务 BATCH 05C

- **保持一致**。训练优先级默认 50，草稿及正式提交字段保持一致；隔离后端核对任务、报告、初始化回执身份。
- **发现差异**。确认摘要显示优先级，报告用现有版本和恢复读取 Owner 展示模型产物与 Checkpoint 证据，区分提交和实际执行信息。
- **尚未核实**。现场 Worker 的队列执行顺序、真实 Checkpoint 恢复和各角色权限组合。

## P0 训练任务 BATCH 05B

- **保持一致**。六组状态按 Legacy 分组逻辑，项目摘要而非当前页提供计数和筛选；批量选择可跨页，原正式 Owner 和完整工作台可达。
- **发现差异**。批量生命周期结果逐项记录，未知回执刷新后只查询原任务。
- **尚未核实**。现场训练状态变化、跨设备批次回执和不同角色批量权限组合。

## P0 训练任务 BATCH 05A

- **保持一致**。恢复报告内原项目、原任务的初始化回执链接。隔离 Chrome 验证报告刷新、返回列表、打开同任务数据与配置及成功空态。
- **发现差异**。列表更新状态与成功空态分开呈现，失败保留上次读取。

## P0 训练任务弹层恢复

- **发现差异**。训练任务列表中的新建训练恢复三步弹窗，详情恢复为覆盖式 Dialog，任务报告恢复独立弹窗；原有任务深链仍可访问。
- **保持一致**。隔离 Chrome 定向用例验证跨页素材选择、正式标签选择回执、提交一次、初始化回执身份、任务游标和日志刷新失败后保留已有回执。已对照同视口的 Legacy 与 Vue 列表、创建三步及使用相同 HTTP 替身的详情、日志和报告。
- **尚未核实**。全量旧版筛选和批量动作、长任务的现场活动曲线及真实训练执行。

## VUE-DESIGN-03A 全局导航

- **发现差异**。侧栏降低选中和分区装饰，窄屏使用可折叠菜单，Escape 关闭并回焦。
- **保持一致**。真实隔离浏览器核对了全部 16 个路由目标、项目选择和无权项目处理、深链接选中、账号及原沉浸式入口。
- **尚未核实**。所有角色和高缩放下的完整动作组合。

## VUE-UX-PRODUCT-DESIGN-02 素材筛选

- **发现差异**。已应用的筛选值可单项撤销。键盘撤销后回到搜索框，其他已应用筛选条件保持。
- **保持一致**。真实隔离浏览器验证仍发送同一个 v61 列表请求，按新条件回到第一页。筛选全集及排除项沿既有范围更新规则处理。
- **尚未核实**。全部操作系统浏览器组合及现场规模。

## VUE-UX-ACTION-HIERARCHY-01

- **发现差异**。算法名称进入独立详情。卡片训练保留直达，其余对象动作由原更多菜单承接。完整算法管理和版本深链接继续可达。训练、素材、公共池与 AI 任务的动作按对象和选择上下文重排。
- **保持一致**。既有筛选和 API 路径、版本和报告身份、正式确认、结果未知核验及危险写入授权沿用原流程。
- **尚未核实**。真实无训练资格算法、所有角色与全部迁移模块的现场组合。

## VUE-ASSET-WORKSPACE-01 素材图片预览

- **发现差异**。原生图库可直接从图片打开原详情抽屉。详情新增当前页上一张、下一张与 1:1，继续提供适应、放大和全屏。窄窗保持画布、来源和正式操作可达。
- **保持一致**。详情沿用已校验项目与素材身份的正式读取，不改选择、跨页、正式标注、历史使用、删除或训练资格。隔离浏览器核对相邻详情请求以及返回网格后的选择。
- **尚未核实**。跨页连续预览、全量浏览器和现场权限。相邻浏览目前以当前服务端页为范围。

## P0-VISUAL-POLISH-02 公共控件与算法库

- **发现差异**。算法库仅保留 Shell 页标题，卡片去掉内部竖线，统一按钮强调度和状态样式。母模型资产、评测及任务保留各自业务状态文字。
- **保持一致**。真实隔离浏览器复核算法卡片、训练入口、查询、分页、设置、详情与已有正式管理入口，保留未知和缺失状态。母模型正式资格和任务状态继续使用各自权威字段。
- **尚未核实**。真实失败训练结果、其他页面的全部视觉状态以及现场权限矩阵。

## VUE-DESIGN-04 素材图库与公共池

- **发现差异**。网格文件名智能折行，来源和质量详情可展开。选中后批量栏滚动时仍可达，公共池长分类和数量各自保留有效空间。
- **保持一致**。隔离浏览器验证网格/列表切换、详情返回后选择、人工标注入口、公共池分类筛选和确认。原 API、选择范围以及回执 Owner 保留。
- **尚未核实**。全部大批量、跨页组合及现场账号权限矩阵。

## P0-VUE-VISUAL-REWORK 算法库

- **发现差异**。重排页头、筛选和算法卡片。账号项目偏好、重置、搜索和排序沿用已有筛选入口；外部分类收纳在更多筛选。卡片训练、详情、报告及更多操作区分视觉层级。
- **保持一致**。保留算法库名称、卡片及算法版本正式入口、合约和原待核回执，保留无指标与零值的区别。
- **尚未核实**。全量训练与交付业务操作、用户设置的真实浏览器缩放及所有终端组合。

## VUE-SHELL-VISUAL 公共框架

- **发现差异**。Vue 使用与 Legacy 一致的侧栏、品牌和顶栏尺寸，更新选中、悬停、键盘焦点及独立 AI 算法底座。高级组开关置于分组前，版本和侧栏收起留在固定区。母模型评测增加缩略图、暗色适应画布和全屏。
- **保持一致**。继续使用现有菜单名称、分组、路由、正式项目和账号。真实浏览器核验菜单目标、原生深链、刷新、项目切换及无权项目拒绝。
- **尚未核实**。生产身份切换、任意页面的三端视觉匹配及真实母模型 Worker。

## VUE-MASS-02-CLOSE 训练高级输出及精确历史 Train

- **发现差异**。原生训练配置增加高级输出标签编辑、原始类别和正式计划对照、继承锁定及精确历史 Train 浏览与选择。
- **保持一致**。复用正式 TransferPlan、角色校验和选择冻结。独立 Test、负样本和实际训练初始化回执维持已有 Owner。
- **尚未核实**。携带新增参数的真实 GPU 执行及初始化回执。

## VUE-MASS-02-CLOSE 母模型扫描回执

- **保持一致**。Legacy 与原生扫描页复用正式扫描、登记、安全校验、任务查询，并维持同账号跨两入口及刷新恢复。
- **发现差异**。回执按系统范围和账号保存，同名不同 provider 隔离。旧无归属键原样保留，原生入口显示核对提示。
- **尚未核实**。全站跨标签页、项目撤权和旧回执的服务端归属核对。

## VUE-MASS-02-CLOSE BM1688 原生恢复

- **发现差异**。原生转换任务详情补齐 ONNX 续转、BModel 续验与候选诊断图片入口，支持核对原请求与进入新任务。
- **保持一致**。沿用服务端资格、请求身份、Worker 检查点和交付合同。硬件状态按正式证据呈现。
- **尚未核实**。浏览器联动 SDK 替身、结构化数值与交付回执、真实硬件。

## VUE-MASS-02-CLOSE 母模型评测

- **发现差异**。质量中心的 SPA 母模型评测具备项目和批次深链、搜索选择、多模型参数、冻结图片队列、分页同图切换、CSV 和只读历史指标报告。
- **保持一致**。复用正式评测上传、冻结、创建、取消和结果 Owner。正式 GT 写入、人工复核、生成正式指标报告和重试维持原安全门禁。
- **尚未核实**。真实浏览器联动真实评测 Worker、旧批次完整显示及跨端视觉验收待补。

## VUE-MASS-02 手工标注队列

- 发现差异：素材库的数据集筛选参与人工标注队列与下一张。
- 保持一致：仍使用 Annotorious 和正式标注提交 Owner，定向浏览器替身验证选图、标注视图及现有回执路径。
- 尚未核实：三入口完整视觉及真实后端写入。

## VUE-MASS-02 初始化执行回执

- 发现差异：原生任务详情提供独立模型初始化回执，原生报告增加已绑定训练任务深链。
- 保持一致：沿用正式任务回执与项目作用域，原任务操作以及 Legacy 入口可达，训练准备任务与实际训练分开。
- 尚未核实：真实训练执行、现场 Worker 和三端完整视觉对照。

## VUE-MASS-02 训练环境与母模型资产

- 发现差异：独立 Vue 同路由四个页签，资产原始类别、资格重核和补齐历史摘要在资产详情操作。
- 保持一致：保留原资源配置入口和上传、扫描、登记、校验、节点安装及取消。隔离真实浏览器验证 Legacy 与 SPA 扫描回执衔接。
- 尚未核实：真实节点安装、扫描账号及规模边界，完整三端视觉验收。

## R21 公共负样本池

- 发现差异：已核实的成员操作在后续图库刷新失败时继续显示回执状态，暂缓成员操作直至列表刷新成功。
- 保持一致：浏览器替身验证既有回执身份、项目切换、单次提交和分页真值。
- 发现差异：SPA 转入弹窗展示正式 GT 预检、标注版本及待清理回执。恢复沿用原操作 ID。
- 保持一致：隔离后端验证版本拒绝、历史标注证据和相同操作恢复；保留 Train-only。
- 尚未核实：真实后端串联浏览器转入、完整筛选和三入口对照。

## R21 独立 Vue 训练创建

- 发现差异：首训母模型合并到资源区的可搜索选择框，初始化摘要读取同一选择；继承基座详情改为独立通栏。
- 保持一致：定向浏览器验证既有首训训练请求、正式继承版本只读、技术证据及算法库深链。证据来自隔离替身场景。
- 尚未核实：Legacy/嵌入对照、现场资源与真实训练初始化回执。详见 [Vue 全量迁移主文档](VUE_FULL_MIGRATION_MASTER.md)。

## Sophon 转换续验入口

- 发现差异：Legacy 转换日志提供由正式失败回执确认的 ONNX 续转与 BModel 续验操作，使用原转换创建接口提交新任务。
- 发现差异：有补充候选回执时，Legacy 可提交独立诊断图片。通过全部数值门禁后，新任务走现有 Artifact 登记和自动交付入口，保留原任务的失败事实。
- 保持一致：日志、失败记录及既有交付入口沿用原职责。未完成必要验证的补充路径候选仍不能作为正式产物交付。
- 尚未核实：真实 Legacy 浏览器的续验操作及生产 SDK 现场行为。

## 母模型默认类别对齐

- 发现差异：首次训练选择已验证母模型，类别可一一匹配时，高级标签区默认显示来源顺序和输出名称。恢复默认使用同一规则。
- 保持一致：正式项目标签及 GT 沿用原编码，已有版本继续使用原继承规则，显式高级配置仍可在同一草稿内保存。
- 尚未核实：Legacy 真实浏览器入口从换模型到提交，以及训练报告的实际初始化回执展示。

## 2026-12-08 增量：高级标签配置保留边界

- 高级标签配置默认折叠、可选启用；用户不启用/不修改时，普通训练请求不得携带 `advanced_label_config`，不得改变原有默认训练行为。
- 项目正式标签身份、正式 GT、原始 PT 不可由高级配置修改；只允许本次模型 class_id、顺序和 output_name。
- 上一版本继承类别的 class_id/语义顺序锁定，output_name 默认继承；新增类别按正式追加合同处理。
- 同类别母模型检测头继承不得通过 YAML/names 静默重排；不同类别数的正式重建合同可自由配置新类别顺序。
- 恢复默认清除显式高级配置，不强制启用可能不兼容的配置；刷新只恢复同一 project/algorithm/model 草稿的显式配置。
- 结论：Legacy 训练入口保持一致；Vue 试点不因本功能新增第二套标签 Owner。

## P0 永久产品红线：训练素材与正式测试/评测防泄漏（2026-12-03 用户明确确认）

本节为长期产品合同，适用于 Legacy、Vue、API、Worker/Agent、数据迁移、训练、评测、版本回退及资产退役等所有后续研发；不因 UI 阶段结束、模型版本变化或开发 Agent 切换而失效。本文依据 AGENTS.md §5 的产品合同保护执行。以下要求是验收标准，不是对所有现有入口已通过验收的声明。

### P0-TRAIN-01｜按算法身份永久禁止历史训练素材进入正式测试与独立评测

- **任何素材只要实际参与过某个算法 ID 的训练，就永久不得被该算法任意版本选入 Test、独立评测集或正式 Benchmark。** 正样本和负样本同等适用，不因标签、用途、分类或训练次数变化而豁免。
- 治理主体是项目隔离下的稳定算法身份（`algorithm_asset_id` / 既有权威算法 ID），而非算法名称、单一版本、当前版本指针或最近一次任务。对其他算法依据自身训练历史及已核实模型血缘独立判断，不将不同算法无条件全局封禁，也不得通过继承已暴露权重绕过现有血缘保护。
- 永久性指已发生的训练暴露事实不可因版本回退、删除版本、删除任务、失败/取消、模型与 OSS 产物退役、训练副本清理、素材标签/分类修改、素材重新登记或服务重启而被清除、重置或重新解释为未使用。资产生命周期与训练使用证据生命周期必须独立。
- 已有内容哈希、同内容重新上传、原图/衍生图、不可拆来源组及已核实模型祖先的防泄漏规则继续生效；不得凭更换文件名、素材 ID 或算法版本绕过。
- 区分实际训练暴露、可能暴露、仅选择未执行、活动任务预留及历史未知。不得把未执行草稿一律当作永久训练事实；也不得把失败或取消后已经发生的暴露清除。历史未知及索引异常继续遵守现有权威准入、可信度标记与 fail-closed 合同，不得把未知伪造为已验证独立。
- 保留已有 Val 暴露对独立 Test 的限制、已观察 Test 对 Train/Val 的反向限制、并发角色隔离、冻结基准复用、内容重叠与血缘检查。正式评测与明确标为非独立的调试/历史诊断应区分；后者不得冒充可信独立评测或参与正式独立指标排名。

### P0-TRAIN-02｜训练与 Test 选材能力不可被 UI 简化

- 保留训练选材和独立 Test 各自从普通/已选素材及符合资格的负样本中选择的原有能力，保留公共负样本池、算法负样本池及分类/资格确认的既有合同；具体入口与原产品等价性须实测，不因文档登记而假定已实现。
- 保留跨页选择、筛选、批量选择、冻结引用、大规模选材及训练池正负样本合并；保留随机 Test、独立 Test、固定 ZIP Train/Val/Test、历史固定 Test 基准复用。所有方式必须遵守 P0-TRAIN-01。
- UI 可默认展示合格素材，也可提供不可选原因及历史查询，但不可让禁入素材通过复选框、已选列表、跨页全选、负样本池、导入、筛选冻结或直接 API 绕过。资格、计数及历史事实以服务端权威证据为准。
- 不得为美化界面而合并/删除训练与 Test 的既有选材能力，不得改变正式 GT、素材归属、训练参数默认值、选材/冻结/提交合同或首次训练及版本继承限制。未证明 Vue/Legacy 等价前保留原可用入口。

### 强制验收矩阵

| 验收项 | 必须满足 |
|---|---|
| 同算法 A，素材 X 曾实际训练（分别覆盖正、负样本） | 后续训练按既有资格规则处理；所有版本的正式 Test、独立评测、Benchmark 均拒绝 X |
| 算法 A 当前版本回退、删除历史版本/任务、资产清理、失败/取消后保留已发生暴露 | X 的禁入事实不变；不得删除历史使用证据 |
| X 重新上传、更换 ID、已有同内容/衍生/来源关联 | 按现有身份关联及防泄漏规则拒绝，不因新 ID 获得资格 |
| 独立算法 B 与已核实继承 A 权重的 B | 分别按 B 自身历史和已有血缘保护判断，不能简单全局禁止或放行 |
| 普通素材、负样本池、已选列表、跨页批量、随机 Test、固定 ZIP Test、独立 Test、正式评测导入/API | 所有入口一致执行权威准入；测试不得仅断言 UI 隐藏 |
| 草稿未执行、活动预留、已发生暴露、历史未知/索引异常 | 保留不同证据语义和已有准入策略；提交、冻结、执行、正式结果发布再次验证 |
| 版本质量指标、Val/Test、Benchmark | 不混淆指标来源，不将非独立或未知可信度冒充已验证独立 |

优先复核现有 Owner：`platform_core/training_material_usage.py`、`platform_core/training_material_picker_api.py`、`platform_core/training_history_gate.py`、`platform_core/training_history_projection.py`、训练选材/冻结/评测及退役维护入口；测试参考 `tests/unit/test_training_material_usage.py`、`tests/unit/test_training_material_picker_history_sql.py` 及现有训练、评测浏览器/API 合同。

现状记录：对 UI 开始前 `5d55ce80303f24138c06965723c465458256ffef` 至 `681b5643f85d07d884cff9d2e61810421d815a1a` 的远端 Diff 检查，未发现训练创建、训练选材、训练草稿/提交、历史使用治理及后端 Python 代码修改；上述训练选材核心源码中保留独立 Test 的公共负样本池入口，已有历史暴露及退役清理相关测试。**所有正式评测入口、实际双端选材流程及退役/维护全链路一致性尚未核实**。本节只固化产品要求，不宣称运行验收通过。

后续任何涉及本节的开发须先核对既有合同，必要时执行定向回归，保持全量 CI 按准确 SHA 验证；发现真实缺口时单列 P0 证据及最小整改范围，不擅自扩大当前 UI 专项或重写核心 Owner，不重复造大规模数据专项。未经用户明确授权，不得弱化本节。

## UI-5A 功能与入口等价矩阵（2026-12-05）

基线：Legacy 实际能力 + 本台账 + 当前 Vue 正式入口。状态只使用“已等价 / 合理保留 Legacy / Vue 缺失能力 / 入口或权限错误 / 有入口无闭环 / 未验证”。已有 UI-0～3、UX-G0～G6 成果保留。

| 模块 | 原入口 | 当前入口 | 实际能力与 Owner | 已有测试 | 分类 / 优先级 |
|---|---|---|---|---|---|
| 菜单、路由、深链、项目身份 | Legacy 侧栏 | `App.vue` + `navigation.ts` + Router | 同一业务分组、项目切换、来源返回；未保存守卫沿用 | `app-shell`、`advanced-menu-integration`、`navigation-action-fencing-r2` | 已等价 / P0 |
| 权限与可见性 | Legacy 无独立成员管理页 | 服务端项目隔离 + 登录会话 | 无本地“用户/角色管理”Owner；未新增平行 RBAC | `changlian-login-auth`、项目隔离 API 测试 | 未验证（不适用）/ P1 |
| 素材库列表/详情/新增/编辑/删除/筛选/分页/跨页 | 素材库、原上传 | `/materials`、`/materials/upload`、`/materials/tasks` | `MaterialLibrary` + 原分页/筛选/删除/存储 Owner | `native-materials`、`material-library`、`native-material-selection`、`native-material-delete-storage` | 已等价 / P0 |
| ZIP 导入、文件夹、标签统一、正负样本 | ZIP 工作台 | `/materials/zip` | Uppy + `ZipImportRuntime` 原 Owner；标签统一/文件夹/无标注分组 | `native-zip-import-ownership`、`ui5b 10 passed` | 已等价 / P0 |
| 数据集归属、成员范围 | 数据集目录 | `/materials` 内 `MaterialDatasets` 弹窗 | 原 dataset API，筛选/排除/成员范围 | `native-material-datasets` | 已等价 / P1 |
| 项目公共/算法负样本池、分类治理 | 负样本池 | `/materials/negative-pool`、`/materials/algorithm-negative-pool` | 原池 Owner、分类增改停用、批量转池/确认 | `negative-pool`、`public-negative-pool`、`ui5b 10 passed` | 已等价 / P0 |
| 标签管理及正式引用保护 | 标签管理 | `/labels` | 原标签 API/引用保护，增改停用与冲突提示 | `label-management` | 已等价 / P0 |
| 人工标注台、Annotorious、Panzoom、正式 GT、快捷键、草稿恢复 | 原标注台 | `/materials/annotate` | `FormalAnnotationEditor`：Atorious、快捷键、undo/redo、草稿/待核回执、正式 GT API | `native-materials`（Vue 画框/草稿/回执）、`annotation-ui-governance`、`annotorious-workbench` | 已等价 / P0 |
| 视频切帧 | 视频切帧 | `/video-tasks` | 原视频任务 Owner、抽帧/状态/恢复 | `native-video-tasks` | 已等价 / P1 |
| AI 标注创建、模型资格、冻结素材范围 | AI 创建弹窗 | `/ai/create`、`/ai/tasks` | 原 AI 任务/模型资格/冻结范围/状态/重试 | `native-ai-create`、`native-ai-tasks`、`ui5c 4 passed` | 已等价 / P0 |
| AI 审核工作台、候选/消歧/批量审核/正式入库/转池 | `AiReviewWorkbench` | `/ai/tasks/:taskId/review` | `AiReview` + `NativeReviewTransfer`/`NativeReviewAmbiguity`；原 CAS/正式 GT Owner | `native-ai-review-decision`、`native-ai-review-draft`、`ai-editor` | 已等价 / P0 |
| 已入库素材重复审核边界 | 原审核页 | 同上 | `formalLocked`/正式接收状态阻断；候选与正式 GT 身份分离 | 上述 AI review 测试 | 已等价 / P0 |
| 算法库、版本报告、评测 | 算法库卡片 | `/algorithms`、`/report` | 卡片/版本展开/报告/独立评测只读冻结结果 | `catalog-management`、`native-training-report`、`report-detail` | 已等价 / P0 |
| 训练创建、任务、恢复 | 训练弹窗/任务页 | `/training/create`、`/training/tasks` | 原 TrainReq/task runtime；冻结/预算/暂停恢复/删除 | `native-training`、`training-tasks-native`、`native-training-actions` | 已等价 / P0 |
| 模型转换、历史、详情 | 转换工作台 | `/conversions/*`、`/conversion-environment` | 原转换 Owner、资源/记录/诊断/下载 | `native-conversion-history`、`conversion-workbench-presentation` | 已等价 / P1 |
| 模型发布、外部交付、新畅联同步 | 发布/同步 | `/external-publish`、`/changlian-data`、`/platform-integration` | 原发布/退役/同步 Owner；只读同步详情 | `native-model-delivery`、`native-changlian-details`、`changlian-data-browser` | 已等价 / P1 |
| 节点、存储、迁移 | 高级功能 | `/nodes`、`/storage`、`/migration-center` | 原节点/存储/迁移 Owner；危险操作保留预检 | `native-service-nodes`、`native-material-delete-storage`、`native-external-migration` | 已等价 / P1 |
| 高级场景评测、平台 vendor/chip 字典选择器 | 质量中心 legacy / JSON | Legacy 工作台 / JSON 高级编辑 | 完整旧能力保留；Vue 未迁移完整选择器 | `native-scenario-*`、`advanced-menu-integration` | 合理保留 Legacy / P2 |
| 其余低频历史诊断 | Legacy | Legacy | 未证明等价前不删除 | Legacy 浏览器测试 | 合理保留 Legacy / P2 |

**结论**：P0 业务入口未发现“菜单存在但无真实闭环”。UI-5B/C 已验证素材、ZIP、数据集、负样本池、标签、AI 任务/审核；UI-5D 验证算法/训练/报告；UI-5E 验证转换/发布/畅联；UI-5F 验证节点/存储；UI-5G 验证菜单/路由、标注台深度流程与视频。权限/成员仍无本地独立页，按未验证（不适用）保留平台边界。权限/成员管理在 Legacy 也无独立页面，属产品/平台边界，未新建平行 RBAC。平台映射 vendor/chip 完整选择器与高级场景配置继续保留 Legacy，列入 P2，不在本轮 UI-5B/C 强行重写。


## SEL-03B/C 验收与 SEL-F 收口（2026-12-05）

- **保持一致（补充证据）**。永久训练暴露不因版本退役、任务删除、失败/取消、模型产物退役或素材重新登记而清除；Train/Val 暴露、已观察 Test 反向隔离、活动预留、内容/衍生/组/血缘和草稿区分沿用既有 Owner。正式评测只允许 verified independence 进入严格排名/Benchmark 复用；assumed_unseen 保留明确提示，known_exposed/unavailable 拒绝或降级；绑定缺失不伪造可信结果。独立评测入口只读冻结结果。
- **发现差异（已修复）**。union 响应丢失且来源过期后重放同一 UUID4 会错误 422；Legacy 冻结+另一来源补选时确认绕过多来源 union。现已由不可变请求 manifest 重放与既有 `confirmVue` 合并修复，并新增 Legacy 冻结+补选+丢失+刷新浏览器证据。
- **尚未核实**。本轮新 SHA 的全量 CI；普通素材使用其他算法专属负样本的产品政策；真实硬件与 UI-5 功能等价性。

## SEL-01/02 最终补缺（2026-12-04）

- **保持一致（已修复差异）**。冻结范围与少量手工补选可安全混合：服务端 union 接受有界来源补选并复核池成员/正式负样本/Train 历史/Test GT；Vue 与 Legacy 不再拒绝补选，仍只提交引用与小补选。最终 union 回执按稳定范围持久化，响应丢失/刷新/来源过期时复用原 UUID4 与回执；新编辑不会静默采用旧回执。
- **尚未核实**。Legacy 补选刷新恢复缺独立浏览器用例；其他算法专属负样本作为普通素材使用是否符合产品政策待确认，当前未作为已证实缺口。

## SEL-03A 正式评测入口审计（2026-12-04，只读）

- **保持一致**。Test/固定 ZIP/Benchmark 复用/TRAINING_PREPARE/评测可信度均由既有服务端 Owner 消费冻结证据；未发现独立“评测数据导入”入口，评测样本只读且不能直接加入训练集。
- **尚未核实**。普通素材来源的跨算法负样本政策；Legacy 补选刷新恢复的独立浏览器证据。

## SEL-FIX-01/02/03 补缺（2026-12-04）

- **保持一致（已修复差异）**。PG 池合同的旧夹具补齐真实算法/标签合同，浏览成员与正式冻结成员分开验证；组合负样本必须有标签合同、来源身份与正式资格，`positive_extra` 补齐历史预检；`selection-union` 新增有界多来源引用组合，逐来源校验并真实去重计数，Vue/Legacy 每个来源独立冻结、排除、恢复并一次合并，切换来源不清空已冻结来源。固定 ZIP、正式 GT、永久训练暴露、Train/Test 独立冻结与旧单引用 API 均保留。
- **尚未核实**。生产、真实硬件与全量 CI 以准确 SHA 和独立证据为准。

## SEL-02C 选材来源 UI（2026-12-04）

- **保持一致**。Vue 与 Legacy 训练选材工作台都提供普通素材、项目公共负样本池、当前算法专属负样本池入口；切换来源保留已选范围，冻结范围锁定来源并标注；顶部/计数行显示按来源数量、去重后数量与冻结排除数量，不展示底层引用、UUID 或 Revision。池来源只允许正式已确认负样本，资格不足的行不可选。原有跨页排除、恢复、幂等、刷新与异常处理保留。
- **尚未核实**。三档视口证据仅来自隔离浏览器；生产、真实硬件与全量 CI 待准确 SHA 与独立证据。

## SEL-02B 同角色组合与 Train/Test 隔离（2026-12-04）

- **保持一致**。`selection-union` 支持 Train 与独立 Test 的同角色来源合并：普通素材、项目公共负样本池、当前算法专属负样本池；同身份成员去重，数量以服务端冻结为准。Train 组合校验独立 Test 冻结引用或显式范围不重叠；Test 组合要求 Train 冻结引用或显式范围，并逐成员执行正式 GT、历史暴露、活动预留与未知证据准入，合法 Test 组合不被整体拒绝。派生引用可作为正样本来源，组合引用由原 TRAINING_PREPARE 实际消费；固定 ZIP 引用继续被 `required_scope` 拒绝，响应结构不变。
- **尚未核实**。SEL-02C 界面入口未接入；生产、真实硬件与全量 CI 待准确 SHA 验证。

## SEL-02A 双负样本池来源合同（2026-12-04）

- **发现差异（已修复）**。原 `negative_pool_only` 只有"负样本池"一个概念，且始终按当前算法关联过滤；界面上标为"项目公共负样本池"的 Test 入口实际查的是算法池。负样本池的成员资格、算法关联与正式负样本资格被混为一谈，未标注、待审核或待确认素材可以混入显式负样本与批量选择。
- **保持一致**。新增 `negative_pool_scope=project|algorithm` 显式来源：项目公共池排除其他算法已认领的素材，当前算法池保持原算法关联语义；`negative_pool_only` 保留为算法池兼容入口。冻结、派生、组合与按显式 ID 核验统一要求：素材必须属于声明的池来源，且正式 GT 或本算法上下文的负样本确认记录证明其为已确认负样本；目标存在、未标注、待审核或待确认素材不进入正式负样本。批量选择仍只解析筛选结果，由确认、冻结或组合环节按来源复核。Train 与独立 Test 都可使用两类池来源；固定 ZIP、正式 GT、永久训练暴露、五组 Revision 和原任务安全合同未改。
- **尚未核实**。完整 UI 三来源入口由 SEL-02C 接入；PG 读取投影的排序/计数一致性以 CI 为准，生产与真实硬件未验。

## SEL-01B 冻结选材跨页排除与 Train/Test 独立引用（2026-12-04）

- **发现差异（已修复）**。父引用过期时，旧实现只判断"当前排除列表是否有等待回执的请求"，没有核对已确认回执是否对应当前编辑。已确认 7 张后继续编辑为 6 张、尚未发起新确认时，若原范围随后过期，Vue 与 Legacy 都可能静默复用旧的 7 张回执，丢弃未确认修改。现将复用条件收敛到共享 Owner：只有当前排除列表与回执精确一致才复用；仍有等待回执时用原请求身份重放查询；过期且存在未确认修改时明确阻断，并提供"改用已确认范围"的显式恢复入口。Vue、独立 Vue 选择器和 Legacy 三处一致。
- **保持一致**。Vue 原训练创建与 Legacy 工作台继续共用既有 Draft、选材、冻结、排除、清空排除、跨页会员查询和 UUID4 请求身份；Train 与独立 Test 分别保存引用和数量，独立 Test 不继承 Train 冻结范围；草稿、项目、算法、基础版本、框架、历史策略与角色共同形成会话身份。`selection-summary` 仅接受与 `role=test` 匹配的 `test_selection_ref`，混用双方引用或角色不符一律 422；`selection-reference` 对 Test 冻结要求正式 GT，Train 既有范围不放宽。固定 ZIP、正式 GT、永久训练暴露、活动预留与原任务安全合同未改。
- **尚未核实**。生产环境、真实硬件、完整评测入口矩阵及全量 CI 以准确 SHA 为准；本地仅有隔离 SQLite/浏览器定向证据。

## UI-3E 转换、模型资产与版本交付（2026-12-04）

- **发现差异**。算法版本的创建入口打开保留列表上下文的宽体弹窗。原深链和完整转换工作台可用。同版本关闭重开恢复本次表单。源模型选项显示算法及版本身份，转换资源显示版本和不可用原因。按目标格式显示对应的厂商、芯片与资源；实际参数仍由原合同返回。转换诊断保留可展开的源模型、版本、产物身份及摘要。下载沿用对应项目、算法及版本的授权地址；完整转换与验证入口保留。
- **保持一致**。版本交付确认绑定当前预检快照及项目、算法和版本。确认后仍由原发布接口提交并查询回执，未知结果继续阻止重复提交。SDK、真实发布及板端状态未执行验收。
- 参考 Geist Sticky Modal 的固定操作区与键盘焦点、Linear 的低噪声浮层、Atlassian 的间距尺度、Ant Design Pro 的表单弹窗及 Element Plus 2.14.8 的选项交互。保留专业深链；未采用外部主题、字体或组件库。UI/UX Pro Max 定向检索联动选择、就地校验及确认反馈，沿用现有主题和组件。

## UI-3D 训练报告与独立评测（2026-12-04）

- **发现差异**。绑定版本的训练报告分开展示已保存模型指标、Val、独立 Test 和最佳 Epoch。曲线沿用真实点和空值，复用 ECharts 图例、限定范围的提示及多种线型和标记；保留分页原值表与完整评测入口。参考 MLflow 指标与产物分离及 UI/UX Pro Max 时间序列检索，既有冻结评测与身份校验保持一致。任务报告概况和训练溯源共用已绑定版本的详情。正式独立评测全入口矩阵尚未核实。

## UX-G6 · 全站一致性与关键流程复验

- **发现差异**。AI 标注创建把模型与范围明细放入可展开区域，待核验和正式标注限制保持可见。AI 审核优先呈现中心画布、当前选中数及正式入库，保留筛选、批量消歧与转池操作。独立评测把样本数及保存指标同冻结协议分开，保留原始诊断和完整评测入口。
- **保持一致**。隔离浏览器由 Legacy 上传合成视频，真实 Worker 抽取 5 帧，Vue 排除 1 帧，丢失确认响应后刷新读取原身份，Worker 实际入库 4 张，素材 API 按来源批次核查为 4。训练母模型仍以服务端状态及原因显示资格。双负样本池各用原作用域和回执。
- **尚未核实**。全站视觉目标以产品验收为准。正式评测全入口、冻结后排除、双负样本池合并选材、真实硬件及生产权限仍待独立验收。

## UX-G5 · 总览、场景检测与管理工作台

- **发现差异**。总览优先展示真实失败记录，质量中心按当前项目展示标注覆盖，场景检测保留列表上下文打开配置弹窗。管理页面收紧提示、表格和操作区；Catalog 与 Legacy 高级功能使用现有工作台颜色、边界和焦点样式。
- **保持一致**。定向浏览器验证场景检测单图、批量及 A/B 提交身份、回执核验、节点菜单和资源状态、新畅联分页证据、迁移恢复、Catalog 资源与 Legacy 高级菜单。既有接口、权限、业务 Owner 和正式入口保持。
- **尚未核实**。生产账号权限全矩阵、实际服务节点、存储及外部平台联通状态仍待独立验收。

## UX-G4 · 训练、报告与模型交付

- **发现差异**。训练配置与选材加密首屏排列，失败任务优先展示服务端诊断和建议；原错误保留在技术诊断。训练概况将 Val、独立 Test 与版本保存指标置于主要区域，评测选择器用现有主题。
- **保持一致**。定向浏览器覆盖训练默认参数与冻结范围、长日志失败后保留及恢复、报告按身份读取、评测范围不可比、转换回执和版本交付未知结果。选择冻结、训练历史及评测准入继续由原 Owner 执行。SEL-01/02/03 尚未实施。

## UX-G3 · 视频、AI 与素材治理

- **发现差异**。切帧配置与回执分区，AI 创建保持步骤和摘要，任务详情优先呈现真实状态、结果数量和可用操作。审核保留三栏和候选图像检查。清洗、素材治理和数据集对话框突出范围、预检和结果。
- **保持一致**。定向浏览器验证切帧原请求恢复、AI 冻结范围和重试、候选正式入库和消歧、清洗排除项、删除计划与数据集回执。既有 Runtime、CAS、审核权威通道和任务合同保持。

## UX-G2 · 素材与标注工作台

- **发现差异**。素材库列表收紧缩略图与字段排列，日期筛选使用现有主题控件。双负样本池强调各自的选择范围，移出操作仍需原确认。标签、上传回执、ZIP 和标注队列沿用工作台主题。
- **保持一致**。隔离浏览器验证 48 张素材分两页、跨页选择、标注框、日期控件，以及池归属和回执、标签引用保护、正式标注与 ZIP 唯一 Runtime。图片上传任务保留原进入路径和 Uppy。

## UX-G2 · 登录、导航与版本详情

- **发现差异**。登录保留两种认证方式和可选验证码，将精简后的表单在小桌面首屏完整呈现；项目切换可搜索并保留原路由及项目隔离。
- **保持一致**。算法卡片、版本内联、报告、下载、交付和权重操作沿用现有入口。版本详情按现有证据分组，省略无来源的普通字段，零值、Val、独立 Test 和技术诊断继续可查。

## UX-S 模型转换弹窗有限精修

- **发现差异**。转换环境展开项区分名称和版本或资格原因，长名称支持完整提示。服务端解析通过且没有可摘要参数时，界面仅显示实际通过状态。
- **保持一致**。保留原弹窗、深链、配置校验、诊断、提交及原请求回执核验。未执行真实硬件转换。

## UX-S3 算法库与素材库

- **发现差异**。横向算法卡片按身份、版本与训练、操作分区。当前版本、最新创建及已知训练指标分别显示，版本原位展开和详情保持可达。
- **发现差异**。素材库区分导入与标注、目录与治理、浏览与批量操作。危险操作单独分隔。保留原有入口、服务端分页、跨页选择、筛选范围及删除确认合同。
- **保持一致**。隔离浏览器覆盖算法 CRUD、版本身份、范围筛选、素材正式标注与未知回执。另以不同比例的隔离图片验证多框叠加、跨页选择、列表和筛选展开。

## UX-S2 训练创建

- **发现差异**。保留入口预选的项目、算法和版本来源，将算法搜索及分页并入同一选择区。主配置区与训练摘要并列，低频参数归入高级配置，固定提交区保留原预检和回执链路。
- **保持一致**。隔离浏览器覆盖训练默认参数、普通和冻结选材、公共负样本、合并引用重试、固定 ZIP 划分及无历史时清除失效基座。SEL-01/02/03 维持原待验或待实现状态。

## UX-S1 训练任务详情

- **发现差异**。任务抽屉首屏依服务端状态优先呈现队列等待、训练进度、模型结果、失败原因或停止待核验。执行配置、持久状态和恢复证据仍可展开；保留原任务日志、报告、停止、恢复及完整工作台入口。手工核验停止结果仅查询原任务。
- **保持一致**。隔离浏览器覆盖失败原因首屏、队列、运行、完成、停止与未知回执，并核对任务身份和恢复写入保护。未进行生产训练验证。

- **发现差异**。失败训练的恢复资格在首屏直接可见。证据可用与服务端授权分开陈述，读取失败时提示重新核验，恢复入口继续由既有许可控制。技术诊断保留完整证据，日志区域独立反馈读取失败并保留上次记录。

## UI-3C 训练任务详情（2026-12-04）

- **发现差异**。训练任务筛选补充可访问名称。任务抽屉区分日志加载、空结果、读取失败和保留上次记录；恢复证据可用与服务端许可分别呈现。参考 UI/UX Pro Max 的任务反馈检索和 PatternFly 的表单与状态分组。暂停、恢复、提升优先级及删除沿用原权限与权威接口。

## UI-3B 训练与独立 Test 选材（2026-12-04）

- **发现差异**。Vue 选材保留跨页选择和服务端冻结，增加页范围、历史证据与禁入说明，并保留指定项目、算法的完整选材入口。参考 UI/UX Pro Max 的批量操作检索、PatternFly 表单和 Element Plus 选择器。训练与 Test 角色及现有选材权威合同保持独立。
- **发现差异**。Vue 冻结筛选后禁用逐项勾选；Legacy 旧渲染器改变逐项选择时解除原引用并清空，而 Vue 呈现器同样不支持从冻结集合减去成员。现有 picker API 的 membership 只读，selection-union 仅接受 Train，Vue 普通独立 Test 选材使用显式 ID；当前负样本筛选没有让 Train、Test 各自明确选择公共池与算法池的完整合同。保留完整选材入口。
- **尚未核实**。全部正式评测和负样本池入口一致性仍待验证。最小后续方案是在现有选材 Owner 内按项目、算法、角色、父引用和 Revision 派生新的不可变引用，提交前复核排除项与归属并明确池范围。需要确保 Test 引用在重叠校验及训练准备各环节得到权威校验。P0 合同未改。已有定向覆盖相同/衍生内容、反向 Test 隔离、历史未知及分页过滤。

### SEL-01 / SEL-02 / SEL-03 后续专项最小方案

SEL-01A 已增加现有 picker 的 `selection-derive` POST 入口。提交原始 `parent_ref`、五组 `expected_revisions`、UUID4 `request_id`、`confirm: true` 与完整 `excluded_image_ids`（最多 2,000 项）。恢复某张素材时从排除列表移除其 ID，仍针对原始父引用提交。仅确认时生成一个不可变子引用；原引用、已提交任务及固定 ZIP 划分保持一致。独立 Test 复用正式 GT 和训练历史校验。前端接入、SEL-02、SEL-03 仍待单独实施。

SEL-01A-FIX 将项目草稿配额核对与清单原子发布置于同一跨进程锁内。父引用过期后，仍有效的子引用可以消费，并可凭原 UUID4、归一化排除范围及当前证据重放回执。证据变化或子引用过期会拒绝。SEL-01B 需保存原确认请求与子引用；父引用过期后再次编辑应提示重新选择和冻结，保持原子引用及已提交任务的身份。发布前再次核对 Revision，正式消费仍独立核对最新 Revision。

| 编号 | 实际缺口 | 建议变更与边界 |
|---|---|---|
| SEL-01 冻结后逐项排除 | 后端 SEL-01A 已提供有界派生及同请求回执重放。Legacy 和 Vue 的逐项编辑、跨页与刷新体验尚未接入。 | SEL-01B 待接入原选材 Owner。编辑期间保存有界排除项，确认时应用，刷新后核对原请求与子引用。保留原工作台入口。 |
| SEL-02 Train/Test 分别使用两类负样本池 | _pool_filters 在存在算法 ID 时应用该算法的池谓词。单个 negative_pool_only 选择无法表达每个角色分别选择两个池；selection-union 只接受 Train，重叠检查目前接收显式 Test ID。训练提交已能读取 train_selection_ref 和 test_selection_ref。 | 在原筛选及冻结合同内区分项目公共池、目标算法池和普通素材，以来源权限与资格校验后的同角色引用为组合输入。池及分类必须匹配项目、算法和各自来源，沿用既有负样本确认回执、标签与正式 GT 判定。服务端按素材身份去重并拒绝同角色冲突。Train 与 Test 分别冻结，提交前对两者核对成员、内容和不可拆来源组，继续使用既有 overlap、血缘及准入 Owner。 |
| SEL-03 全入口历史验收 | 已有同内容、衍生素材、反向 Test 隔离和历史未知的定向覆盖，尚未完成所有正式 Test、独立评测和 Benchmark 入口的端到端验证。 | 沿 TrainingMaterialUsage、训练准备及正式评测准入和 Benchmark 快照 Owner 逐路验证。切换版本、修改标签或池归属、重传相同内容、回退和清理任务/模型均不能解除已经发生的同算法训练暴露。验证祖先权重血缘、活动保留、未知/缺失索引及正式 GT。 |

**权威链路与并发。** 选材查询由 training_material_picker_api 负责。清单写入、摘要及作用域由 training_selection_reference 负责。派生继续使用原引用配额、文件锁、原子发布和 UUID4 回执，相同请求与规范化范围返回同一结果，变更范围或 Revision 按现有错误合同拒绝。冻结前后复核素材、标注、训练使用、负样本池及任务负样本确认的 Revision，成员数相同而成员或证据变化也不得复用预检。训练创建服务解析对应角色引用并锁定实际 ID；TRAINING_PREPARE 在现有 validate_payload_references 复核角色上下文、Revision、摘要和冻结成员，再由原准入逻辑对真实输入核验。前端只保留引用、摘要及有界排除，不保存整库或以客户端计数代替成员证据。

**存储边界。** SQLite 继续承担生产权威与不可变清单写入。PostgreSQL 仅在已支持的读取投影或隔离 Provider 下验证项目/角色/池筛选、资格事实、Revision 失配处理与 SQLite 一致；不切换生产读取或写入 Owner，投影滞后不得授予资格或放行权威提交。

现有隔离证据可复用训练选材单测和 PG 对照测试。test_selection_reference_api_matches_sqlite_and_postgres 检查筛选冻结的候选一致性；test_frozen_selection_reference_matches_the_business_set 用预先筛出的集合冻结，未覆盖派生排除接口。两项均见 tests/integration/test_u3_picker_business_postgres.py。

**最小测试矩阵。**

| 验证层 | 必测场景 |
|---|---|
| 派生 API 与清单 | 8 张排除 1 张得到准确 7 张；检查父清单及已提交任务不变。覆盖非成员、全排除、同数量换成员、过期/损坏、越权及错误角色。相同请求并发、重放恢复和变更参数冲突保留原幂等合同。 |
| 选材与准备 | 两个角色各自验证普通素材、公共池、算法池及合法合并，覆盖跨页排除、刷新恢复、池分类跨项目/算法、未确认负样本、正负重叠及新 Revision。验证 TRAINING_PREPARE 消费准确成员，拒绝陈旧引用及 Train/Test 重叠。 |
| 正式准入 | Vue、Legacy、直接 API 的显式、筛选冻结、随机 Test、固定 ZIP Test、历史基准复用、正式独立评测和 Benchmark。覆盖正负训练暴露、同算法跨版本、重传与衍生、继承血缘、删除/回退、并发保留、历史未知及合法对照。隔离验证 SQLite；适用 PostgreSQL 读取及 Provider 合同交既有 CI。 |

## UI-3A 训练创建（2026-12-04）

- **发现差异**。训练创建分别显示最新业务版本、当前使用版本及服务端核准的本次训练基座。资源、参数、选材和提交分区，已受理使用任务语义反馈。训练草稿、参数默认值、版本资格判定、幂等核验和训练提交 API 保持原合同。
- 设计验收参考 PatternFly 表单分组、Element Plus 选择器、UI/UX Pro Max 的键盘焦点和提交反馈检索。母模型选择器在三档视口执行方向键展开与 Esc 关闭，保留项目主题和原有参数交互。

## UI-2D 视频切帧（2026-12-04）

- **发现差异**。Vue 的切帧方式、素材归属、入库方式和用途采用统一选择器；标签、负样本分类可搜索和清空。参照 UI/UX Pro Max 的键盘导航及表单标签规范。原预览入库默认值、Test 禁选负样本、正式入库范围和丢失回执恢复保持一致。

- **发现差异**。Vue 切帧表区分切帧与入库，创建按视频、切帧参数和归属分组。既有三种切帧模式、默认值、自动入库与暂存预览合同保留。
- **发现差异**。预览入库提交前保留同一来源任务、Revision、帧范围及用途。未知结果先查原任务，只能重送原请求。页选、跨页排除、样本用途、失败重试、素材来源链接和 Legacy 切帧工作台保持可用。
- 补充设计审查参考 Carbon 上传控件及 UI/UX Pro Max 的进度与按需加载检索。视频选择、切帧和入库阶段分区，预览沿用既有缩略图与分页。

## UI-2C 与素材、标注收尾（2026-12-03）

- **发现差异**。素材详情在当前原图身份及解码成功后才叠加 GT，尺寸不符时保留图像并显示异常。素材库增加标注状态快捷筛选。正式标注右侧显示可搜索的标签目录、原标签颜色和实际按键。
- **保持一致**。标注恢复按账号、项目、素材、哈希和版本绑定。旧版本或失效标签的草稿不应用，待核回执继续走原正式记录查询。AI 审核保留三栏、原候选编辑、草稿 CAS、审核回执与正式入库保护。
- **发现差异**。AI 先用原服务冻结筛选基础范围，之后把排除项交给原摘要和任务接口。清洗使用原 `selection_spec` 和服务端版本，预检范围不符时停止。两类负样本池仍由各自业务入口管理。
- **发现差异**。确认无需清洗继承素材库筛选及排除项。现有 `MARK_CLEAN_SKIPPED` 预检、冻结集合、Worker 和回执使用同一范围及素材版本。实际隔离测试在 8 张中排除 1 张后，仅 7 张被标记为无需清洗。全排除、旧版本和跨项目读取继续阻断，Legacy 原有入口保留。
- **发现差异**。素材库确认筛选全选时记录现有素材 Revision；筛选数量相同但成员被替换时，AI 预标注、自动清洗及确认无需清洗要求重新全选。逐项选择继续传递明确素材 ID。确认无需清洗的预检、冻结及 Worker 目前走 SQLite 路径，正式 PostgreSQL Owner 的端到端支持尚未核实。

## UI-2A / UI-2B 素材与标注（2026-12-03）

- **发现差异**。素材库按业务分组操作，公开已应用筛选；同一筛选下翻页复用标注统计。详情并列展示正式 GT、标注事实和素材来源，按服务端历史证据区分当前与其他算法。公共池与算法池使用统一缩略图和选中态。
- **保持一致**。跨页逐项选择、筛选范围、排除项和治理预检沿用既有选择合同。AI 预标注和确认无需清洗的筛选排除项继承见 UI-2C 记录。人工标注、完整标注台、上传、ZIP、清洗、分类与安全审核入口继续保留。
- **发现差异**。人工标注队列加入缩略图和真实状态，记录队列筛选与页码。标注台使用现有 Annotorious 与 Panzoom，增加可搜索标签和全屏。浏览器同一标签页内可恢复匹配原图和正式版本的草稿，未知回执只读取原正式记录核验。
- **保持一致**。正式 GT、引用删除保护、训练与 Test 选材、训练历史暴露永久性和评测准入继续由原 Owner 执行。生产、真实执行硬件和全量跨工作台等价 **尚未核实**。

## UI-1C 样板精修（2026-12-03）

- 算法库卡片、版本抽屉与全局侧栏 **发现差异**。保留已有路由、报告、编辑、训练、版本和技术诊断入口，调整展示层级、状态标签与抽屉操作区。
- Vue ZIP 传输、任务及双端标签统一 **发现差异**。上传控制仍由同一 Uppy/Adapter/Runtime 承载，按上传会话区分本地操作和服务端确认。标签映射、负样本分类、未标注目录和确认提交沿用原 Runtime。完整 ZIP 工作台仍保留。
- 正式数据、生产环境与跨工作台完整等价 **尚未核实**。
- 回归收尾 **发现差异**。版本保存指标、Val 和 Test 分组常显，模型资产、新畅联权重和业务操作独立展示。新畅联迁移使用全局单一页头，算力与节点兼容页合并同目标概览入口。ZIP 任务进度读取 Runtime 快照中的服务端百分比。
- 回归收尾 **保持一致**。下载与交付授权、版本身份和训练溯源、迁移预检及原任务恢复、节点概览与工作台落点、ZIP 再查询及卸载清理继续沿用既有合同。

## UI 独立审计收尾（2026-12-03）

- ZIP 上传控制和标签统一 **发现差异**。Vue 直接使用 Uppy 的文件级暂停和续传；共享标签搜索及页码始终可达，Vue 可在提交前登记待创建编码。隔离浏览器已核实直接映射、混合用途、原任务身份复开及实际入库。
- 完整 ZIP 工作台 **保持一致**。Legacy 原上传降级、任务中心及既有入口仍可到达；完整双端功能等价 **尚未核实**。
- Vue 子路由页头、导航图标和项目切换落点 **发现差异**。隔离实机已核对五条子路由的页头和父菜单，Legacy 同项目返回位于正常页头。

## UI/UX 产品化 UI-0、UI-1A、UI-1B（2026-12-03）

| 业务入口或合同 | 结论 | 实际差异和证据 |
|---|---|---|
| 算法库、素材库、标注台、历史数据迁移中心、AI 算法底座 | 发现差异 | 主导航保留既有分组及去向，恢复图标、折叠和模块选中。素材操作条直接展示标注台。 |
| 算法列表、版本身份、分页和服务端筛选 | 发现差异 | 列表改为全宽横向卡片，版本区在所属卡片内展开。当前版本和最新创建版本用隔离数据分别验证。 |
| 算法转换、交付、外部同步、训练溯源和报告 | 尚未核实 | Vue 与 Legacy 的完整业务等价性待逐项核实；保留转换记录、创建转换、交付工作台、提交交付、外部联调、报告和溯源入口。 |
| 业务返回 | 发现差异 | Legacy 业务页头提供来源对应的返回路径；返回算法库恢复同项目筛选和已选算法。Handoff 身份与防重放定向测试通过。 |
| 素材上传与 ZIP 导入 | 发现差异 | 素材库展示单一图片上传、单一 ZIP 导入入口。完整上传入口各自保留在对应工作台内。 |
| ZIP 任务、标签统一和确认 | 发现差异 | 两端共用现有 Runtime、Uppy、服务端任务与用途确认。标签确认保留正负用途、无标注分组、目录和代表图；扫描记录和任务编号可展开。 |
| 全量回归和生产环境 | 尚未核实 | 三档隔离浏览器和定向验证见当前接续记录。 |

## P0-D 外部版本退役预检

- 算法库的卡片、版本列表以及现有本地版本回退和删除 **保持一致**。
- Legacy 和 Vue 的新畅联版本列表 **发现差异**。可打开同一只读退役诊断，查询相邻回退、历史删除、引用阻断及原退役回执。正式删除与回退仍返回 HTTP 409。
- 退役诊断的下载缓存证据 **发现差异**。显示制品、Weight、活动和历史冻结训练、下载锁、有效授权及待核对授权的计数，跨项目记录身份保持隔离。
- 对象引用诊断 **发现差异**。分别展示有历史发布、同址 OSS 制品及同址 OSS 历史发布候选的待退役制品数量，引用结论继续以服务端状态为准。
- 退役回执展示 **发现差异**。再次进入诊断可读取最近操作，刷新按已显示的原操作 ID 查询。隔离清理显示持久化回执数量和当前阻断原因。
- 真实新畅联及线上部署引用的完整性 **尚未核实**。

## EXT-01 新畅联迁移

- Legacy 与 Vue 的平台对接 **发现差异**。新增独立迁移页入口，提供来源、项目、产品范围、只读预检、后台任务与对账报告。
- 已有连接配置、立即同步、自动发布及模型安全资格合同 **保持一致**。
- 新页面通过定向浏览器验证。正式新畅联、生产存储和完整 CI **尚未核实**。

## UAT-06 视频抽帧（2026-12-03）

- 原视频任务页面、上传入口、停止能力、历史 FPS 及自动入库 **保持一致**。
- Legacy 与 Vue 新建表单和详情 **发现差异**。默认预览确认，使用原视频任务的暂存清单，按帧分页、选择和排除。确认后使用正式素材及标注 Owner。可从视频任务打开批次过滤后的素材库。
- 生产环境和完整 CI **尚未核实**。

## UAT-04 ZIP 标签统一（2026-12-02）

- Legacy 与 Vue 的 ZIP 上传、任务、素材库和正式 GT Owner **保持一致**。
- YOLO 与原图 ZIP 的原标签统一弹窗 **发现差异**。同一弹窗设置原始类别及无标注图片分组用途。服务端冻结图片与标注摘要，处理重复内容和已有素材。Test 来源独立保留。
- COCO/VOC 使用现有确认入口 **保持一致**。大规模、完整 CI 及生产数据 **尚未核实**。

## UAT-08 母模型扫描（2026-12-02）

- 训练资源和训练环境入口、已登记母模型资格及远程安装任务 **保持一致**。
- 本机母模型扫描和 Agent 诊断 **发现差异**。中心 Worker 使用配置的导入范围，按任务回执读取分页发现结果。Agent 清单保留离线时最后一次上报，明确区分扫描上限、权限、目录不存在和普通 I/O 错误。
- 生产服务器文件权限和 Agent 部署 **尚未核实**。
- Legacy 与 Vue 待处理模型 **发现差异**。增加跨页选择、按筛选及排除、归属确认和可恢复登记结果。沿用原资产登记和训练安全资格，单独登记保持待校验。
- 批量安全校验、登记并校验和失败重试 **发现差异**。共享原安全校验和摘要核对，操作结果逐项显示。已有上传、单项校验、本机训练解析及远程安装入口 **保持一致**。

## UAT-05 / UAT-07 素材清洗与标注统计（2026-12-02）

- 素材库、人工标注、原清洗入口、任务中心及确认链路 **保持一致**。SQLite/PG 使用已有 Provider 选择，保持项目范围、标注权威来源及清洗冻结。
- Legacy 与 Vue 素材选择和统计反馈 **发现差异**。筛选范围支持数据集、跨页全选、反选及排除。清洗预检绑定 Repository revision。异步标注统计分别显示加载、失败和真实数量，既有素材分页和快速首屏保留。
- Vue 三项定向浏览器用例与 Legacy 前端合同通过隔离验证。Legacy 全链路浏览器及生产环境 **尚未核实**。

## UAT-02 新畅联同步及训练继承（2026-12-02）

- 菜单、算法库卡片、版本转换入口、训练字段默认值、母模型登记及远程安装 Owner **保持一致**。外部同步、下载、资产和归档沿用既有入口。
- 训练基座与转换记录 **发现差异**。Legacy 和 Vue 的既有入口呈现外部版本权重状态、导入来源和分页。默认继承以最新业务版本及可信文件为准，归档仍受当前版本 CAS 保护。旧绝对路径限制在既有管理预置目录，已登记文件继续验证资格及摘要。
- Vue 三项定向页面用例已在隔离浏览器执行。Legacy 全链路浏览器、生产外部平台及真实 GPU **尚未核实**。

## UAT-01 本机节点和母模型（2026-12-02）

- 菜单、路由、Legacy 和 Vue 原入口、已登记资产的安全校验及远程安装任务 Owner **保持一致**。
- 节点心跳、本机模型可用性和远程分发提示 **发现差异**。从未心跳明确显示，已核验的本机模型无需远程分发即可提交本机训练。现有登录权限、项目隔离和训练准备合同继续适用。
- A800 Agent 可达性和生产 Linux 命名空间权限 **尚未核实**。

## 062553d6 CI 收尾（2026-11-26，当前）

- 14 个菜单、分组、顺序、默认入口、路由**保持一致**；本轮只改 CI 配置、U2 集成测试与文档，未改任何业务界面或产品合同。
- 存储源配置**保持一致**：未改 SQLite 业务逻辑、未改 Provider 合同、未启用 PostgreSQL 模式；新增的只是 CI 依赖与真实 PostgreSQL 合同执行。
- 证据口径**发现差异（已修正）**：并发合同改为仓库自身写路径内的"未提交写入"屏障；三个中断用例明确为异常注入而非 SIGKILL 实测；abort 明确不等于 PostgreSQL 回滚，目标侧可能保留未准入数据。
- 视觉、三档桌面渲染、真实规模与生产环境**尚未核实**；本轮无生产操作。

## 141026b1 安全复审整改（2026-11-26，当前）

- 14 个菜单、分组、顺序、默认入口、路由**保持一致**；未改算法卡片、素材标注入口、训练默认值与数据治理合同。
- 存储源配置**发现差异（安全增强）**：切换锁身份统一为 `<storage>/.storage-source-switch.lock`，写者与 admit/finish/abort 共享；切换入口要求空闲 PostgreSQL 连接、单顶层事务、COMMIT 后才发布本地准入；中断按阶段恢复。存储源稳定 ID、默认源原子切换、revision、引用保护、SecretStore 引用与跨域删除阻断**保持一致**；未启用生产 Provider。
- 转换资源引用核验**发现差异**：revision 不可用即视为证据不完整（409），不再以 None==None 证明扫描稳定；引用匹配规则、5000 条上限与删除阻断**保持一致**。
- 准入记录校验**发现差异（已收紧）**：缺失/未知 Provider 不再默认 SQLite，写者拒绝且状态报 INCONSISTENT；合法 SQLite 与合法 PostgreSQL 准入不变。
- 视觉、三档桌面渲染、真实规模与生产环境**尚未核实**；本轮无生产操作。

## 80514712 审计整改（2026-11-26，上一批）

- 14 个菜单、分组、顺序、默认入口、路由**保持一致**；未改算法卡片、素材标注入口、训练默认值及数据治理合同。
- 业务文件按名解析**发现差异（已修复）**：旧数据补查超过 200 行上限时返回 409「索引尚未回填，无法确认唯一性」，不再把不完整证据当作 404；唯一命中语义、索引与有界查询**保持一致**，未恢复全量读取。
- 转换资源引用核验**发现差异**：分页扫描前后核验权威修订号，扫描期间变化返回 409 并在 detail 中给出 Provider 错误码；引用匹配规则、5000 条上限、删除阻断**保持一致**。
- 存储源配置**发现差异（安全增强）**：切换期间所有 SQLite 写者与 PostgreSQL 写者同时被阻断，中断后只允许 `finish`（已发布）或 `abort`（未发布）；存储源稳定 ID、默认源原子切换、revision、引用保护、SecretStore 引用与跨域删除阻断**保持一致**。未启用生产 Provider。
- 训练任务读路由**保持一致**：守卫由"两条路由"更正为三条真实 GET（`tasks`、`tasks/summary`、`tasks/{task_id}`），未删除或改接口。
- ZIP 上传**保持一致**：仅让失败用例的注入 503 绑定到指定文件，产品队列行为未改。
- 视觉、三档桌面渲染、真实规模与生产环境**尚未核实**；本轮无生产操作。

## A/B/C/D 批次：前端安全、U1 兼容、U2 迁移与素材热点（2026-11-26，上一批）

- 14 个菜单名称、分组、顺序、默认入口、路由**保持一致**；未改算法卡片、素材标注入口、训练默认参数与数据治理/安全确认合同。
- 负样本分类管理**发现差异（已修复）**：未知写入后禁止再次提交、待核记录保存真实操作与提交字段、读取/写入错误分列、只有可信回读后才可显式结束待核、`enabled` 回执按显式值判定；v61 分类端点、公共池成员分类与 200 张上限、分类删除保护**保持一致**。
- 训练报告**发现差异（已修复）**：溯源按算法/版本身份隔离，切换即丢旧血缘，迟到响应丢弃；`?tab=trace` 深链自动读取一次；版本路由复用已取回详情；样本诊断的 TP/FP/FN 直达独立评测样本子页（`view=samples&issue=…`）。原五分区、`?tab=`、返回/深链、Test 独立性说明**保持一致**，未重写评测。
- 算法域名读取**发现差异（已修复）**：素材历史签名/训练新鲜度/转换目录引用改由权威 Provider 提供（SQLite 与 PostgreSQL 等价、有界分页、失败 fail-closed）；正式 GT、冻结 Test、tombstone 与引用保护**保持一致**，引用核验失败仍为 409 且不再逃逸为 500。
- 存储源元数据**发现差异**：新增 PostgreSQL Provider/Schema/迁移/对账与 `admit` CLI，`StorageManager` 与配置 API 走 Provider 工厂；SQLite 写者在准入后 fail-closed。存储源稳定 ID、默认源原子切换、revision 语义、引用保护与 SecretStore 引用**保持一致**；跨域删除仍阻断，未新增删除能力。
- 业务文件按名解析**发现差异（已修复）**：由全量素材读取改为有界索引查找（唯一命中语义不变，≥2 仍拒绝）；素材 schema 升 8 仅新增表达式索引，无表/字段/载荷变化。
- 未完成：U3 联合迁移、U5 任务库、训练准备与缓存、转换 L0–L5 与实机、任务执行架构、Smart Audit、VLM 参考图、剩余生命周期能力。
- 视觉、三档桌面渲染、真实规模与生产环境**尚未核实**；本轮无生产环境操作。

## 训练报告工作台与计数口径（2026-11-26，上一批）

- 训练报告**发现差异**：由三区扩为五区，新增样本诊断与训练溯源；原概况/曲线/分页/独立评测与 `?tab=`、返回及深链合同**保持一致**，未重写评测或报告存储，未新增模拟指标。
- 训练溯源**发现差异**：按真实父/基础版本 ID 直达其报告，打开时一次有界读取；未记录血缘显示未记录，不按名称推断。
- 状态计数**发现差异**：训练与准备任务分列，文案说明在册记录、创建时间窗口与已删除不计入；不冒充历史趋势。既有任务 Owner 未改。
- 负样本分类**发现差异（已修复）**：写入排队刷新、核验回执身份与字段、未知保留待核；公共池成员分类与 200 张上限**保持一致**，分类删除仍受保护。
- 未完成：质量中心异常样本联动、Smart Audit、母模型安装/取消/登记、训练批量暂停/恢复/停止、算法卡片最佳评测摘要。
- 视觉、三档桌面渲染与真实规模**尚未核实**；本轮无生产环境操作。

## 训练报告归档绑定与执行尝试展示（2026-12-14，VUE-MIGRATION-26）

- 训练报告**发现差异（已修复）**：正式报告未区分「归档 best.pt 指标」与「训练过程历史最高指标」，归档权重与记录轮次也未绑定。现新增只读「归档模型绑定证据」面板（指标来源、归档身份/阶段/文件/大小、真实保存轮次与阶段、保存 Fitness、最近权重），历史最高指标单独折叠并标注「不等同于归档模型指标」；Val/Test、best/final、0 与缺失、请求/实际参数、曲线分页、样本诊断与独立评测入口**保持一致**，未改报告存储或指标口径。
- 报告记录区新增只读「当前执行尝试」；任务列表、任务详情、暂停/继续/停止/删除及返回路径**保持一致**。
- 通用提示词模板列表新增只读「版本（vN + version_id 摘要）」「最近更新」列，用于版本读回；新增/编辑/删除/预览、字段与原有入口**保持一致**。
- 后端新增 `model_binding` 只读投影与 `training_report.model_archive` 证据，未改写既有 API 路径、HTTP 语义、正式 GT、评测或模型 Owner；归档无法绑定时显示未知，不回退冒充。硬化最终校验在 `strip_optimizer` 后归档的副本显示为“保存后最终校验副本（权重未变）”，保存轮次来自同路径最后一次记录；普通路径仍区分真实保存/final_eval 重写。
- 视觉与真实浏览器截图**尚未核实**（`VISUAL_NOT_VERIFIED`）；无生产环境操作。

## 分类来源、血缘与有界统计（2026-11-26，上一批）

- 负样本分类**发现差异（已修复）**：写后不刷新、管理面板与筛选器各持一份状态；现为父级单一来源并拆分写入/读取状态。分类删除、200 张成员上限、正式 GT 与训练资格**保持一致**；算法级成员分类操作被服务端合同拒绝，成员分类调整仍只在项目公共池。
- 算法血缘**发现差异**：按真实父/基础版本 ID 有界解析名称并新增报告/评测/转换/交付深链；不按名称推断，缺失显示未记录。既有版本、评测、转换、交付 Owner 未改。
- 统计**发现差异**：新增 `tasks/summary` 有界聚合，总览与质量中心展示近 7 天真实状态计数并标注范围；不扫描历史报告或全量任务，未新建统计库。
- 未完成：训练报告新增分区、质量中心异常样本联动、母模型安装/取消/登记、训练批量暂停/恢复/停止、算法卡片最佳评测摘要。
- 视觉、三档桌面渲染与真实规模**尚未核实**；本轮无生产环境操作。

## CI 修复与分类/血缘（2026-11-26，上一批）

- 14 个菜单名称、分组、顺序、默认入口、路由与原系统交接经源码核对**保持一致**。
- StorageRescan **发现差异（已修复）**：模板相邻结构被破坏导致编译失败；已恢复 `v-if`/`v-else-if` 链，返回素材库入口仅在确有归集结果（成功或部分成功且实际应用图片/标注）时显示。原扫描创建、标注确认、执行预检、确认应用、取消与未知处理**保持一致**。
- 批量删除**发现差异**：双向互斥恢复、单任务删除只与覆盖该任务的待核批量冲突、核对绑定操作者/项目/待核身份、结束核验需可信结果与明确确认、清除失败不解除保护；v48 后端合同**保持一致**。
- 负样本池**发现差异**：算法级页新增 v61 分类管理（列表/新增/改名/启停/引用数量），分类筛选复用同一来源；分类删除未暴露，公共池成员分类设置与 200 条限制**保持一致**，正式 GT 与首训纯负样本限制未变。
- 算法血缘**发现差异**：版本详情解析父/基础版本名称并声明证据边界；未记录时不推断。既有评测、报告、转换与交付入口未改。
- 未完成：质量中心/总览补充分析、负样本池级审核写入（无端点）、母模型安装/取消/登记、训练批量暂停/恢复/停止、算法卡片最佳评测投影。
- 视觉、三档桌面渲染与真实规模**尚未核实**；本轮无生产环境操作。
- 审核入库弹窗在已有执行时隐藏再次检查范围，阶段操作**发现差异**。原排除、请求身份、执行去重和 GT 权威按源码核对**保持一致**。当前布局及运行期效果**尚未核实**。

## 回执合同与普通业务原生化（2026-11-26，上一批）

- 14 个菜单名称、分组、顺序、默认入口、路由与原系统交接经源码核对**保持一致**；未改删除引擎、导入引擎、正式 GT 或负样本池权威。
- 批量删除**发现差异**：回执改为严格集合校验（唯一、互斥、并集完整、保留集合归属、数量一致），只读核对逐项校验，待核验记录写前持久化并绑定操作者/项目，支持显式“结束核验”且不宣称全部成功；v48 后端合同（≤200、终态、进程、项目隔离、受保护证据）**保持一致**。
- 训练环境与母模型**发现差异**：按真实字段（`items`、八种校验状态、`accepted/asset_id/validation_status`、`asset_id/sha256/reused/validation_status`、安装 `next_cursor` 与同代回执）整改；不展示物理路径，不自动安装、探测、下载或执行 GPU。
- 负样本池**发现差异**：分类筛选改为按名称选择（复用既有 v61 categories），显示引用数量与停用状态；公共池分类管理与 200 条成员写入限制、正式 GT 与首训纯负样本限制**保持一致**，未开放分类删除。
- 存储扫描**保持一致**并补充返回素材库入口：既有扫描创建、标注确认、执行预检、进度、确认应用与未知处理未改。
- 算法卡片**发现差异**：新增有界 `latest_created_version`（SQLite 与 PostgreSQL 同步），排序口径与版本分页一致；最佳评测投影仍未实施。
- 证据：标签快捷预设原能力不存在（仅颜色鲁棒性与节点预设），未虚构；批量暂停/恢复/停止无批量 API。
- 视觉、三档桌面渲染与真实规模**尚未核实**；本轮无生产环境操作。
- 审核入库弹窗在已有执行时隐藏再次检查范围，阶段操作**发现差异**。原排除、请求身份、执行去重和 GT 权威按源码核对**保持一致**。当前布局及运行期效果**尚未核实**。

## 批量删除安全与训练环境（2026-11-26，上一批）

- 14 个菜单名称、分组、顺序、默认入口、路由与原系统交接经源码核对**保持一致**；节点菜单下新增“训练环境与母模型”入口，未新增或重命名菜单项。
- 训练批量删除**发现差异**：回执按类别呈现并校验集合归属，未知结果保留待核验记录、新增只读核对端点（不删除不重试），批量与单项写操作互斥，选择仅含 `TRAINING` 终态。后端 v48 合同（≤200、终态判断、进程检查、项目隔离、受保护证据）**保持一致**，未重写生命周期。
- 训练环境与母模型**发现差异**：新增原生页面读取既有 `training-devices`、`base-models/assets`、`node-inventory`、`installations` 能力；解释器探测仅显式触发，母模型仅显式上传与安全校验，节点发现权重标注未校验，未新增安装、下载或自动探测。
- 评测：`compare_evaluations` 历史行为与原因码**保持一致**；严格排名新增独立性/协议/类别身份要求仅作用于新投影；单个合格版本明确不构成多版本比较；最新创建排序口径与版本分页一致。
- 节点任务统计**发现差异**：中央持久任务与 Agent 上报任务分别展示，不再合并为执行总数；GPU 使用、中央预留与调度资格保持区分。
- 未完成：标签预设与负样本分类（无 HTTP API）、批量暂停/恢复/停止（无批量 API）、存储扫描导入创建、算法血缘深层只读、总览历史趋势、算法卡片投影。
- 视觉、三档桌面渲染与真实规模**尚未核实**；本轮无生产环境操作。
- 审核入库弹窗在已有执行时隐藏再次检查范围，阶段操作**发现差异**。原排除、请求身份、执行去重和 GT 权威按源码核对**保持一致**。当前布局及运行期效果**尚未核实**。

## 评测语义、工作台与批量原生（2026-11-26，上一批）

- 14 个菜单名称、分组、顺序、默认入口、路由与原系统交接经源码核对**保持一致**；未改导航、Scheduler、Agent、Lease、Assignment 与转换器。
- 版本与评测：`compare_evaluations` 的旧历史比较行为**保持一致**（既有测试通过），严格排名新增的独立性、协议与类别身份要求只作用于新的排名投影；当前版本与最新创建版本**发现差异**地改为两个独立条件，并改由版本分页 Owner 提供有界身份。最佳评测仍只在同基准同协议内分组，不跨基准排名。
- 节点与视频：节点任务统计**发现差异**地按 `task_id` 去重且不推断可调度；视频切帧概览**发现差异**地改为互斥分类（取消请求=正在停止）。`VIDEO_FRAMES` Worker 与调度合同未改。
- AI 创建/清洗：三步表单、冻结选材、试跑、范围预检、后台执行、停止/重试、逐图处理、删除预检与确认、正式 GT 与 MaterialRepository 权威**保持一致**；新增范围/状态概览与返回入口属**发现差异**的展示增量，未自动删除素材或 GT。
- 转换创建/详情：参数、默认值、设备矩阵、合同校验、数值验证、板端验证与交付准入**保持一致**；仅改用工作区令牌并新增证据分层说明，未新增执行、发布或激活操作。
- 训练批量管理：**发现差异**地新增原生批量删除，复用既有 v48 合同（≤200、跳过执行中、保留版本与产物、逐项回执）；未开放整算法删除或未受保护删除。
- 未完成：算法卡片投影、标签快捷预设（后端无对应 API）、节点训练环境/母模型/诊断完整入口、有界历史趋势。
- 视觉、三档桌面渲染与真实规模**尚未核实**；本轮无生产环境操作。
- 审核入库弹窗在已有执行时隐藏再次检查范围，阶段操作**发现差异**。原排除、请求身份、执行去重和 GT 权威按源码核对**保持一致**。当前布局及运行期效果**尚未核实**。

## 算法版本身份与评测可比性（2026-11-26，上一批）

- 算法库卡片、版本面板、算法报告与 v49 报告接口**保持一致**：仍由 `AlgorithmSqlStore`/`TrainingEvaluationService` 提供版本与评测事实，未新增第二套最佳版本统计或评分算法。
- 版本身份语义**发现差异**：此前版本面板把“当前分页第一条”标为最新创建，现改为服务端全算法 `latest_created_version`；当前版本与最新创建为两项独立身份，可同时成立。分页不再影响该身份。
- 算法报告排名语义**发现差异**：移除跨近期版本的单一最高 Test 排名，改为按 `compare_evaluations` 同口径（五项基准摘要 + `bundle_verified` + 历史独立性 + 协议）分组，组内取最高并标注窗口边界与不可比原因计数。未跨基准排名、未以近期冒充全历史、未填 0、未简化 Test 快照身份合同。
- 未实施：算法卡片列表的最新创建/最佳评测有界投影；AiCreate 与 NativeCleaning 的页面级专项优化（既有三步表单、冻结选材、试跑、范围预检、后台执行、停止/重试、逐图处理与确认链路未改）。
- 视觉、三档桌面渲染与真实规模**尚未核实**；本轮无生产环境操作。
- 14 个菜单名称、分组、顺序、默认入口、路由与原系统交接经源码核对**保持一致**；本轮未改导航与业务 Owner。
- 审核入库弹窗在已有执行时隐藏再次检查范围，阶段操作**发现差异**。原排除、请求身份、执行去重和 GT 权威按源码核对**保持一致**。当前布局及运行期效果**尚未核实**。

## 资源与交付页产品化（2026-11-26，上一批）

- 14 个菜单名称、分组、顺序、默认入口、路由与原系统交接经源码核对**保持一致**；本轮未改导航与业务 Owner。
- 算力与节点：节点心跳、能力三分类（允许/上报/有效）、GPU/内存/磁盘与任务占用**保持一致**；新增机群概览与节点卡摘要，并明确在线不等于可调度，属**发现差异**的只读增量。原“当前可调度能力：未提供独立调度准入证据”保留。
- 模型转换环境：资源配置、单项检测、本机批量检测、厂商与芯片字典、原转换环境入口**保持一致**；新增检测汇总、厂商/状态筛选与证据层级说明属**发现差异**的只读增量，未开放资源删除。
- 存储管理：存储源编辑、连接测试、默认源、启停、引用、扫描恢复、归档配置、生命周期采样与素材完整性诊断**保持一致**；新增存储源概览、健康标签与逻辑量/清理任务分组属**发现差异**的展示调整，扫描/归档/删除未默认执行。
- 平台对接：配置读取与保存契约、凭据只读布尔、连接测试、联调诊断、同步与原任务核对、交付映射只读**保持一致**；新增状态条、分组与四态同步标签属**发现差异**的展示调整，未开放远端回退或未受保护写入。
- 畅联云数据：分层读取、分页、int64 字符串身份、权重详情与标签查询**保持一致**；新增当前浏览层级与权重本地筛选属**发现差异**的只读增量，未新增远端请求。
- AI 辅助配置、标签管理、视频切帧、AI 标注任务、AI 审核：原配置表单、标签 CRUD/合并/审计、采样上传与恢复、任务写操作与审核决定链路**保持一致**；新增概览、状态标签与审核状态 `role=status` 定位属**发现差异**的可访问性与展示调整，未改业务状态机。
- 训练任务耗时口径**发现差异**：改为只依据服务端时间与状态，运行中标注为自然经过时间，终态缺结束时间不再推算；`PARTIAL_SUCCESS` 改用警告语义。
- 视觉、三档桌面渲染、键盘焦点、滚动与真实规模**尚未核实**；本轮无生产环境操作。
- 审核入库弹窗在已有执行时隐藏再次检查范围，阶段操作**发现差异**。原排除、请求身份、执行去重和 GT 权威按源码核对**保持一致**。当前布局及运行期效果**尚未核实**。

## 核心链路工作台与 CI 收口（2026-11-26，上一批）

- 14 个菜单名称、分组、顺序、默认入口与原系统交接经源码核对**保持一致**；本轮未改导航与路由合同。
- 素材库动作入口：11 个入口名称、目标与原行为按源码核对**保持一致**，仅按常用/次级重新分组并突出上传；`AI 预标注`、`数据集目录`、`负样本池` 仍为同名按钮。批量治理、数据集归属、正式 GT 与训练资格合同未变。
- 算法库卡片与版本：`当前版本`、版本数量、成功训练次数、可训练状态及回退/删除版本准入**保持一致**；指标标题改为“当前版本 mAP50”并补充口径说明，属**发现差异**的表述澄清，`map50_percent` 仍取当前版本记录值。卡片主操作强调**发现差异**，入口与权限不变。
- 训练任务：任务 ID、状态、进度/阶段、创建时间、详情、训练报告、暂停/继续/插队/停止/删除记录与恢复校验入口**保持一致**；新增算法/版本、运行设备、已运行与失败原因为只读展示，`SUCCEEDED` 文案由“成功”改为“已完成”，属**发现差异**的用词统一。取消请求与实际取消仍分列。
- 总览与质量中心：既有快照、近期任务、本页质量检查、报告入口**保持一致**；总览新增的失败任务面板复用 v62 只读任务查询（`status=FAILED`、limit 5），质量中心新增范围说明，均为**发现差异**的增量展示，不改变检查范围或结论语义。
- 视觉、三档桌面渲染、键盘焦点、滚动与真实规模**尚未核实**；本轮无生产环境操作。
- 审核入库弹窗在已有执行时隐藏再次检查范围，阶段操作**发现差异**。原排除、请求身份、执行去重和 GT 权威按源码核对**保持一致**。当前布局及运行期效果**尚未核实**。

## 公共设计规范及高频工作台（2026-11-26，上一批）

- 14 个菜单名称、分组、顺序、默认入口和原系统交接经源码核对**保持一致**。页头、全局控件和弹窗视觉**发现差异**。
- 素材网格与列表、人工标注直达、算法卡片及版本展开、AI 审核三栏与专业编辑能力**保持一致**。缩略图、选中态、工具栏、卡片信息顺序和弹窗呈现**发现差异**。训练默认参数、Val/Test 意义及回执核验沿原业务合同。
- 基线故障修复覆盖迁移中断、旧记录、备份恢复及未领取板端任务合同。动画、三档桌面真实渲染、焦点、滚动与原图操作效果待 CI 截图及核对，视觉**尚未核实**。

## 批量治理、后台消歧与恢复（2026-11-26，上一批）

- 原 14 个菜单、默认入口、算法卡片、素材库人工标注入口、AI 三栏、标注引擎及训练默认值按源码核对**保持一致**。Vue 正式人工标注已实现，沿用原 Annotorious、Box ID、正式 GT、源 SHA 与版本 CAS。
- 数据集归属及训练用途操作**发现差异**。保留原目标和单归属语义，新增筛选冻结、跨页排除、后台状态、原请求回查与逐项结果。移出数据集仍回到默认归属。原 GT、既有训练输入快照及内容身份按源码核对**保持一致**。
- AI 消歧操作及报告入口**发现差异**。预检与保存由后台执行，样例保留，人工确认后沿 C2-B 处理合格的保存回执。自动消歧仍需人工复核。原 CandidateStore、AnnotationRepository、既有正式入库与撤销合同**保持一致**。
- 算法级及公共负池操作、困难样本分页、畅联云权重详情、板端验证按请求恢复和本机 SDK 检测**发现差异**。原算法、正式 GT、调度、版本、发布、模型和凭据权威按源码核对**保持一致**。新增入口仍待运行期 CI、三档视觉及现场验收。
- 20 万素材浏览、2 万级选区负载、规模消歧、历史报告和旧配置操作的全部等价性、局域网和离线部署、A800/4070 与真实板端**尚未核实**。完整范围及未做事项见 [开发接续入口](AI_DEVELOPMENT_HANDOFF.md) 和 [功能矩阵](VUE_M0_FUNCTION_API_MATRIX_20261118.md)。

## 训练来源、正式入库、交付与关键回执（2026-11-26，上一批）

- 原 14 菜单、算法卡片、素材人工标注入口、AI 审核三栏和五个试用入口经源码核对**保持一致**。训练评测新增困难样本选择、人工采纳与带来源进入训练，业务链接**发现差异**。冻结 Test、历史 GT、既有训练默认和任务权威**保持一致**。
- AI 消歧新增样例预览及原版本正式入库确认，**发现差异**。仅确切的人选策略草稿进入原 C2-B 范围，正式 GT、冻结、回执和取消合同**保持一致**。数据集归属支持有限跨页成员并逐项返回，继续走原 v12 数据集锁。
- 转换详情及平台对接新增板端验证、同期证据、发布确认、连接测试和同步，**发现差异**。沿用原板卡及 ExternalPublication，继续区分数值、硬件与交付。视频/数值验证刷新恢复时通过原摘要约束同请求重试。旧模型配置换密及删除在服务器保护原凭据。
- 前批 Node Agent 双槽通过。AI 正式 GT 回归失败已依据制品定位到并发测试点击，修复待当前准确 SHA 运行。三档桌面真实视觉、20 万素材、2 万选择、离线部署与生产 A800/4070 **尚未核实**。

## 五菜单原生预览及关键写入回执（2026-11-26，上一批）

- 菜单名称、分组、顺序、旧完整入口、算法卡片、素材人工标注入口及 AI 三栏经源码核对**保持一致**。增加五个显式试用入口，业务接线**发现差异**。质量检查只传本页 ID，远端产品按选择展开，配置和诊断分开，进页读取已有缓存，不自动探测、试跑、扫盘或同步。
- 原 v33 支持按创建请求读取，转换数值验证支持刷新恢复，未知结果呈现**发现差异**。视频采样或处置合同及原 Worker、转换验证与硬件/正式交付证据**保持一致**。照片、视频及凭据不写入浏览器待核验记录。
- 算法删除安全拒绝和外部只读规则、版本历史、GT、冻结 Test 以及旧完整流程经源码核对**保持一致**。AI 诊断响应脱敏已知凭据，存储原物理身份管理继续走原 Owner。
- 准确新 SHA 浏览器验证、三档桌面视觉、规模性能、原离线部署及 A800/4070 **尚未核实**。五个预览保持明确的旧操作入口，默认入口或旧前端退役需要后续产品确认。

## 算法删除保护、核心闭环及菜单迁移（2026-11-26，上一批）

- 菜单名称、分组、顺序、算法卡片、素材库直接人工标注及 AI 三栏经源码核对**保持一致**。Vue 总览和视频切帧目的地**发现差异**。视频保留原采样、用途、任务、停止和入库 Owner，结果未知时增加核对列表的提示。
- 旧 API 及 Vue 的整算法删除准入**发现差异**。服务端拒绝无跨域安全证明的删除，未删除任务、版本、产物、素材或正式 GT。版本回退 CAS、原清理操作 ID、授权下载、外部只读限制**保持一致**。
- 算法报告、冻结 Test 复核与转换详情**发现差异**。Vue 区分当前/最新/有 Test 证据的版本，展示单图复核记录及转换执行、数值验证、硬件、交付各自状态。原 Test 冻结、正式 GT、任务及交付安全权威**保持一致**。
- 清洗全选加手工排除**发现差异**。预检、准备及原远程执行共用冻结范围，旧客户端无排除的创建合同**保持一致**。已有人工标注与清洗两项浏览器修正等待新 SHA 运行。
- 默认入口、原 Vue/旧系统交接可用性按源码核对**保持一致**。三档真实渲染、20 万素材、2 万选择、离线部署和 A800/4070 **尚未核实**。默认入口切换和旧模块退役仍需另行确认。

## 数据治理、版本和评测增量（2026-11-26，上一批）

- 算法库卡片、AI 三栏、正式菜单及原人工标注入口经源码核对**保持一致**。模型版本操作入口**发现差异**，回退确认显示原当前版本及目标，原 CAS、引用保护、清理回执和授权下载合同**保持一致**。
- 清洗结果、转池回执与批量消歧**发现差异**。清洗分开读问题结果与标注审计，原完整响应保持兼容。删除确认核对实际冻结成员和 SHA。转池部分结果可结束本地恢复并通过原服务端回执查询，正式 GT 及资格合同**保持一致**。
- 图片上传后原五图选区接入当前操作者作用域，CI 所见丢选问题已修复到代码。待准确 SHA 浏览器复验。参考素材 UI 表达**发现差异**，明确原 Provider 当前不会读取参考图。
- 数据集目录和单张成员、独立 Test 框级诊断、转换源身份与验证历史**发现差异**。保持原数据集锁、测试集冻结身份与转换/硬件/交付判定。20 万级真实素材、2 万级执行、三档视觉、离线安装与生产**尚未核实**。

## AI 审核、清洗与数据治理（2026-11-26）

- 菜单、顺序、算法卡片、素材库人工标注入口和 AI 审核三栏经源码核对**保持一致**。Vue AI 列表和素材库的清洗操作进入独立清洗页，旧清洗任务仍可从对应任务进入，入口目的地**发现差异**。
- 转池**发现差异**。筛选内可转池选区和原 GT 选区按不同用途冻结。可从单张或选区调用服务端预检，显示冲突及审核修订；使用原身份提交并读回持久结果。已入库或已转池的候选不再允许勾选，撤销后按服务端结果刷新候选资格。不同操作者、任务、选择、派生身份和正式 GT Owner **保持一致**。
- IoU 批量草稿和高级试跑**发现差异**。前者使用原几何冲突算法和原草稿版本检查，原直接正式提交的操作继续可达。后者用原 Annotorious 临时基准、预测和对比导出；正式 GT 提交合同**保持一致**。
- 清洗**发现差异**。列表、任务创建、状态、重试、质量查看、逐图处理和保留确认已有原生入口。原剔除必须经 v62 正式预检和 DELETE_INDEX，清洗确认仅传剩余处理范围的排除项。物理文件、引用检查、正式 GT 和任务权威**保持一致**。筛选全选后排除和整批结果传输仍有边界。
- 已选素材用途、免清洗、标签完整性审计及重映射**发现差异**。复用原材料库、标签和 GT Owner。素材数据集成员及分类、算法负池细项、标签预设与 Smart Audit 的正常操作仍使用旧页。三个正式菜单维持 NATIVE_PARTIAL。
- 历史问题实况：AI 创建参考图 ID 与覆盖字段省略已修复到代码，参考图实际推理仍有缺口。转池、开工 CI 失败及清洗回执按 [接续](AI_DEVELOPMENT_HANDOFF.md) 记录。20 万素材、2 万冻结选区现场性能、真实三档布局、离线及生产**尚未核实**。

## 连续标注、翻页与 AI 创建（2026-11-26）

- 人工标注：保存或回执核对后由服务端决定过滤资格，项目或图片变化检查当前编辑会话。已确认的冻结视口对象写入错误已修正。原图 SHA、GT 写入权威及工具链源码核对保持一致。真实浏览器待复验。
- 批删回执结算后允许服务端定位新的有效页，原选择、预检、未确认结果及参考保护语义保持一致。
- AI 创建入口变化：Vue 菜单、素材和 ZIP 批次接入三步原生表单，使用原模型、受控 Prompt、正式标签、冻结引用、排除、试跑及任务回执。高级试跑比对保留旧入口，既有 AI 审核和清洗仍可访问。
- 14 菜单名称与分组、训练算法卡片、候选三栏及默认产品入口保持。20 万真实规模、三档桌面、离线和现场验收仍待证据。

## 正式人工标注增量（2026-11-26）

- 素材库总入口、卡片及详情进入 Vue 正式标注台，原系统标注台依旧有明确回退。源码核对为入口目的地发生变化，菜单及卡片顺序保持。
- 复用原 Annotorious 的工具、键盘、几何和销毁机制。标注范围、Box ID、存储身份、正式 GT CAS 及来源 SHA 由现有权威校验。确认无目标需明确选择已核对的标签。
- 新版实际画框、隐藏框保全、核验结果、切图释放由现有浏览器合同验证。真实渲染和专业操作可用性尚未核实，尤其是多框操作、调整框尺寸、批量素材流程与现场性能。

## 第二阶段检查（2026-11-26）

- 素材卡片人工标注操作位置：**发现差异**。在原详情及全局入口之外增加逐图按钮，仍经原身份验证进入同一标注工作台。
- 素材改名：**发现差异**。新增原生弹窗，沿用 v47 响应和唯一存储 Owner。普通改名成功后局部更新，未收到回执时提示核对，不重发写入。
- 素材删除末页越界：**发现差异**。代码已修复，先判断已确认的删除结果再翻页。删除预检与回执认定语义保持一致，20 万真实素材和 2 万选择规模仍待核验。
- 素材分页重复投影：**发现差异**。代码已消除重复 CPU 工作，响应字段、SQL 快照、缩略图与原图合同保持一致。实际响应耗时与浏览器渲染**尚未核实**。
- 菜单名称、分组、顺序、默认入口与原人工标注、AI 三栏、训练及算法卡片合同：源码核对**保持一致**。

## 2026-11-26 标签原生维护与统一增量

- 菜单名称、分组、顺序及素材库标签按钮位置：**保持一致**（定向源码比较）。“标签管理”转原生目录；新页保留明确的原审计/修复完整入口，没有将旧功能删除或默认拒绝。
- 操作合同：**保持一致**（源码/API 比较）。原编码、名称、颜色、快捷键、别名、引用保护；正式 GT/confirmed_empty 引用拒绝、软删除 class_id 保留；统一来源≤50、目标显式选择、原影响预检、后台任务/取消/状态/日志均由原 Owner 承担。
- 页面/按钮/完整链路真实渲染：**尚未核实**。新增既有 CI 浏览器用例覆盖 CRUD、引用拒绝、精确来源/目标、刷新只读恢复、错误任务拒绝和取消状态；收集1366×768、1920×1080、2560×1440目录及统一面板截图；本机未执行，未取得本轮渲染制品，不能称视觉验收通过。
- 原算法卡片、素材人工标注入口、AI审核三栏、训练默认参数及执行/GT/候选/冻结 Owner：**保持一致**（本轮未修改对应实现）；实际行为及性能沿用既有验收边界，不借本轮重新验收。
- 快速预设、标签完整性审计/投影修复/映射修复仍为 LEGACY_BRIDGE；整个标签菜单为 NATIVE_PARTIAL，未用两个新单元冒充全部完成。

### 产品问题接续清单（不作无证据关闭）

## 2026-12-06 FINAL-PRODUCT FP-01～FP-07 功能保留核对

结论只用“保持一致 / 发现差异 / 尚未核实”，均以本轮实际源码与本机定向浏览器用例为依据；未取得运行证据的项不写成通过。

| 页面/入口 | 本轮实际变更 | 结论 |
|---|---|---|
| 训练创建（模型与训练资源） | 新增继承标签、参数来源、不可用 PT 只读提示、基座阻断时链接到算法库/训练环境/平台对接；现有字段、默认值、Train/Val/Test 口径未改 | **保持一致**（新增信息层） |
| 训练选材（TrainingMaterials） | 新增公共池/算法池切换、仅 Train 提示、服务端 total、已选数量、训练历史策略展示；冻结、排除、恢复、跨页选择、来源合并仍由原 Owner 承担 | **保持一致** |
| 训练报告 | 新增“指标可信度提示”（Val mAP50≥99% 时按真实报告事实提示）；Val / 独立 Test / 最佳 / 最终分栏与缺失状态未改 | **保持一致** |
| 素材库 | 挂载与翻页越界回落最后一页（复用既有 `listAtOrBefore`）；列表、筛选、详情、删除、标注入口未改 | **保持一致** |
| 公共负样本池 | 新增分类侧边栏与统一分类管理弹窗（复用 `NegativePoolCategories`，写安全/回读不变）；原查询、入池、移出、分类维护、回执恢复保留 | **发现差异**：分类维护由内联 `<details>` 改为弹窗，功能等价、入口形态变化 |
| 算法负样本池 | 分页以服务端 page 为准、搜索清空旧结果、错误时禁用翻页、卡片显示算法归属；写操作、回执、恢复未改 | **保持一致** |
| 服务节点与算力 | 新增 Agent 地址字段、注册安装指引；连接测试、令牌轮换、编辑、删除、能力展示保留 | **保持一致** |
| 训练环境与母模型 | 新增母模型安装/取消（复用既有 `/base-models/assets/{id}/install`、`/installations/{id}/cancel`）与真实探测目录；原资产/安装任务只读列表保留 | **发现差异**：原“本页不提供安装/取消”改为提供，能力增强、无删除 |
| 平台对接 | 四区重组（对接概览与连接 / 同步设置 / 发布配置 / 高级诊断）；新增同步历史与交互日志只读面板；连接配置、测试、同步、映射、存储源全部保留；自动同步/发布开关仍走原平台对接入口 | **发现差异**：布局分组变化；**保持一致**：功能与写入口 |
| 训练预设（快速/完整/复杂） | 预设值改为服务端权威（`/api/training_options.training_presets`），旧平台回退本地常量；创建后参数仍冻结 | **保持一致**（值未变，来源改为服务端） |
| Legacy 兼容入口 | 本轮未删除任何 Legacy 菜单、页面或回退路径 | **尚未核实**：Legacy 与 Vue 的逐项业务等价性需在 FP-08 用真实数据核对 |

**未核实/待补**：公共负样本池与普通素材的“统一图库交互”尚未合并为同一组件（行为已对齐、实现仍三处）；平台对接的自动同步/发布开关已迁移到 Vue（见下节），其余 Legacy 业务菜单未逐项核验。

## 2026-12-06 FINAL-CLOSE 补充

| 项目 | 变更 | 结论 |
|---|---|---|
| 训练策略（新页面） | 高级功能新增“训练策略”，编辑快速/完整/复杂模板并保存；既有菜单顺序不变，仅在“模型转换环境”后插入 | **发现差异**：新增正式入口；原有页面未改名、未删除 |
| 训练创建 | 模板参数（epochs/imgsz/workers/精度/AMP/早停/时长/优化器/学习率/增强/资源档位）由服务端模板驱动；自动档位新增均衡/稳定优先 | **发现差异**：预设来源由浏览器常量改为服务端配置；默认值保持不变 |
| 平台对接 | 自动同步/自动发布改为页内开关（当前生效状态、保存后回读、失败回滚）；存储源/密钥入口指向 Vue 存储管理 | **保持一致**：写入口仍是既有配置 API；**发现差异**：开关入口从 Legacy 迁移到 Vue |
| 独立评测工作台 | 文案不再把负样本池作为评测素材；服务端拒绝池冻结 | **发现差异**：按需求收紧准入；正式素材选择不变 |
| 训练选材 | Test 角色不再接受池来源；普通素材选择保留 | **发现差异**：按需求收紧准入 |

**尚未完成**：CLOSE-05 其余 Legacy 业务（算法库/版本管理、模型转换与交付、版本回滚、归档治理等）未逐项迁移或核验；CLOSE-06 第 8 项仍无法复现，需要现场路由与截图。

## 2026-12-06 FINAL-CLOSE-RC 操作级核验

本轮按“操作”而非“页面”核对剩余业务；以下均为源码入口核验，未发现需要新迁移的真实缺口，也未删除任何兼容入口。

| 操作 | Vue 正式入口 | 结论 |
|---|---|---|
| 版本回退 | `algorithm-lifecycle.ts` → `POST …/versions/{id}/rollback`（含期望当前版本） | **保持一致** |
| 删除版本 + 清理重试 | `algorithm-lifecycle.ts` → `delete_version`、`retryVersionCleanup` | **保持一致** |
| 外部资产退役/共享资产保护诊断 | `AlgorithmRetirementDiagnostics.vue`、`version-retirement.ts` | **保持一致**（只读诊断 + 正式入口） |
| 训练暂停/恢复/取消 | `training-actions.ts`（`pause`/`resume`/`cancel`） | **保持一致** |
| AI 任务取消/批量执行取消 | `ai-task-actions.ts`、`ai-review.ts` | **保持一致** |
| 清洗任务/问题/建议 | `cleaning.ts` + `NativeCleaning.vue` | **保持一致** |
| 存储导入 | `StorageImport.vue`（RC 前一轮迁移） | **保持一致**（旧入口保留为兼容链接） |
| 平台自动同步/自动发布 | `PlatformIntegration.vue` 自动化开关 | **保持一致**（旧入口保留为兼容链接） |

**尚未核实**：算法库旧版完整管理的低频边缘操作、外部平台旧对话框与 Vue 的逐项视觉等价；这些未写成“已等价”。第 8 项上传待确认按钮仍待现场路由/截图。

## 2026-12-07 FINAL-HANDOVER 功能保留核对

本轮只修改测试工具与文档（代表性 ZIP harness 的 RSS 口径/有界失败日志/有界正确性校验、ZIP 单元恢复用例、CI artifact 路径、验收矩阵与接续记录），**未修改任何 Vue 页面、菜单、按钮、路由、API 或产品业务字段**。

| 范围 | 结论 | 说明 |
|---|---|---|
| 菜单名称/分组/顺序/页面职责 | **保持一致** | 无前端源码或导航配置修改 |
| 素材库/人工标注/AI 审核/训练/算法卡片入口 | **保持一致** | 无组件、路由或 API 修改 |
| 第 8 项上传待确认按钮 | **尚未核实** | 本轮无复现证据；不因 CI 绿色关闭，仍留现场路由/截图 |
| 五项 Legacy 兼容入口 | **保持一致**（未删除任何入口）；逐项等价性 **尚未核实** | 训练溯源与完整 ZIP 工作台为已原生入口（共用同一 runtime），存储导入已迁移；新畅联交付工作台 Vue 覆盖正式流程、旧对话框差异未核实；算法库旧版低频边缘操作未核实。不以统一结论冒充全菜单等价 |
| 真实浏览器 / 硬件 / 生产 | **尚未核实** | 本轮未做浏览器、A800/4070、生产存储或板端操作 |

## 2026-12-07 PT-SANDBOX-FIX 功能保留核对

本轮只修复 PT 安全校验的统一沙箱 Owner 及其诊断文案：挂载目标兼容、错误细分、轻量状态增加挂载前置检查；不新增/删除页面、菜单、按钮、路由或 API，不改训练/评测/存储业务字段。

| 范围 | 结论 | 说明 |
|---|---|---|
| 母模型管理（资源页）、训练环境页、母模型扫描页 | **保持一致**（入口/操作不变）；**发现差异**：校验状态与失败原因改为中文可操作说明 | 原“安全校验/重新校验”按钮、资产 ID、SHA、安装入口不变；只改展示文案 |
| 新畅联 PT 权重状态（模型版本详情、转换历史） | **保持一致**（字段与入口不变）；**发现差异**：`processing_reason` 的已知错误码翻译为中文，未知码保留次要显示 | 新增 `security_detail` 为附加只读字段，未改既有状态枚举与写合同 |
| 训练创建基座不可用原因 | **发现差异**：由原始状态码改为中文原因（优先使用有界 `security_detail`） | 基座选择、阻断逻辑、HTTP 语义不变 |
| 沙箱安全边界 | **保持一致** | 仍无网络、只读根、非 root、clearenv、只读模型 bind、资源/超时/输出限制；未放宽任何校验 |
| 真实 A800 / 生产 | **尚未核实** | 本轮未操作 A800 或生产环境 |

## 2026-12-07 FP-BASE-UI-FIX 功能保留核对

本轮只调整训练创建页的基座呈现/选择、首次训练母模型候选来源，以及 `base-resolution`/`training_options` 的只读字段与准入；不删除菜单、路由或其他业务入口，不改变训练参数默认值、Train/Val/Test 口径、GT/素材/SEL/Task Owner。

| 范围 | 结论 | 说明 |
|---|---|---|
| 训练创建“训练基座” | **发现差异**：选择下拉改为只读自动继承卡 | 有版本时不再允许选择历史 PT；显示当前正式有效版本、模型文件、PT 状态、框架、继承标签及技术详情 |
| 训练创建“母模型” | **发现差异**：仅列公共使用资格合格的母模型 | 本地与新畅联无版本首次训练都显示同一选择器；新畅联业务 PT、其他算法专属 PT、未登记/来源不明资产不再出现 |
| 新畅联无版本算法 | **保持一致（相对本地首次训练）**：不再单独提供专属 PT 上传面板 | 使用同一公共母模型选择器；专属资产能力保留在所属算法内，不污染公共池 |
| 基座异常 | **发现差异**：阻断并显示中文原因/错误码/恢复入口 | 不再回退通用母模型或旧 PT；算法库/训练环境/平台对接链接保留 |
| 菜单/分组/顺序/其他页面 | **保持一致** | 未改导航与其他业务组件 |
| 真实 A800 UI/UAT | **尚未核实** | 本轮仅本地隔离浏览器验收，未操作生产 |

**2026-12-07 FP-BASE-UI-FIX-RC 补充**：Legacy 训练创建仍使用同一 `/api/training_options`（仅公共合格母模型；已有版本沿用当前 best.pt 并隐藏母模型选择），未新增历史 PT 下拉；Vue 无版本外部算法已移除专属 PT 面板，与本地首次训练显示同一公共母模型选择器。后端来源资格失效、撤销标记、扫描/上传统一归属、核对失败关闭、专属 PT 幂等/并发及 PREPARE 复核属于合同加固；真实 A800 运行期等价仍**尚未核实**。

|历史需求/问题|实际状态|当前证据与后续|
|---|---|---|
|黑白灰体系、桌面信息密度、三档桌面适配|待真实环境验收|本轮复用中性主题与两列业务面板；CI截图待取得，未做本机浏览器验收|
|20万素材浏览/筛选、统计拖慢首屏|待核验|本轮未改素材分页/统计 Owner；标签首屏不读取引用统计；不能据此宣布素材生产性能已解决|
|批量/跨页选择丢失、大批量未进入任务|待核验|保留原选择记忆与冻结机制，20k真实操作不在本轮执行|
|素材删除无效或列表未更新|待核验|现有 useMaterialDelete Owner 保留，未在本轮重新执行删除|
|人工标注入口可发现性、框创建编辑保存、切图/迟到响应、颜色/大图拖动|待核验|现有人工入口和 Annotorious Owner 保留；正式人工 GT 原生工作台仍未完成，不能据候选编辑页宣称完成|
|AI重复选择已入库素材、跨页冻结、IoU及歧义分类|待核验|原 CandidateStore/审核排除和冻结保持，不重写 GT 或重新认定历史问题仍存在|
|AI批量转负样本、当前筛选全通过、后台进度/取消恢复及大工作区|待核验|AiReview 与原批执行/回执已有实现，本轮未改；应依原合同单独取得真实渲染/业务证据|
|训练继承持续读取、报告持续加载/弹窗滚动|待核验|当前训练原生与原报告 Owner 保留，不能以本轮标签 CI 替代验收|
|最长训练时长0、剩余时间、等待资源被误判失败|待核验|不改用户默认或执行/状态投影；先核对对应源码和现有合同再修真实缺陷|
|负样本未进入训练、取消长期无法结束|待核验|已有训练冻结/资源/安全恢复不可重写；本轮无训练执行证据|
|标签目录和统一任务的原生操作缺口|代码已修复|新增本轮两个原生单元，静态通过；CI、视觉/UAT及生产未验；审计/修复未原生化|

重要决策及唯一 Owner、菜单子功能缺口见[功能矩阵](VUE_M0_FUNCTION_API_MATRIX_20261118.md#当前增量标签维护与统一2026-11-26)，最新代码/CI边界见[接续入口](AI_DEVELOPMENT_HANDOFF.md)。本清单延续原产品要求，不把历史问题未经核验标成已解决，也不增加独立测试专项。


## 2026-11-19 M4-B1 项目公共负样本池

成员及分类属于项目。训练选择按当前目标及正式 GT 核验，人工确认继续使用已有的任务范围凭证。旧算法级成员及回执保留，已有历史关联的项目级移出会被拒绝。选材引用由原冻结服务绑定作用域、修订和身份，原训练准入及划分负责执行。

## 2026-11-19 M4-A1 原生素材库

列表、缩略图、素材详情和使用历史来自原 API。人工标注、上传、ZIP 导入、预标注、清洗、负样本池、标签管理、批量治理和删除审核继续使用原工作台。新版选择保留在当前账号及项目的浏览器会话内，批量操作由原工作台确认作用域。

项目级公共负样本池及分类规则已确认。历史算法关联继续保留，训练负样本准入、ZIP 文件夹归集与 Train/Val/Test 业务整改留待后续独立验收。

## 2026-11-19 M3-C 原生训练报告与独立评测

|功能|保留边界|
|---|---|
|报告与轨迹|M3-C 从原任务与正式版本读取。Val/Test、mAP50/mAP50-95、最佳/最终 Epoch、任务完成状态分别展示。历史按原接口分页。摘要使用原不可变 Payload 读取器核验配置。|
|图表与证据|复用 ECharts 离线分发；从已记录曲线、混淆单元和类别指标绘制。冻结样本图片按正式证据 ID 与 SHA256 读取。预览不访问当前素材标注。|
|版本对比|原同基准、同输入绑定、同协议规则继续决策；不可比只展示原因。|
|评测决策与操作|叠加对照、困难样本挖掘、继续训练、反馈补数、回标注等继续经同项目同版本进入原评测 Owner；保留原决策身份、快照与回执。原质量中心与算法聚合报告仍可达。|
|M3-C 审计整改|请求配置、实际执行、未标注来源的历史参数独立展示，保留 0 和缺失语义。旧工作台的返回链接恢复同项目筛选和已核验版本，动作仍只消费一次。Windows 启动使用原始进程句柄获取 OS 记录的创建时间；后续 fencing 校验沿用原逻辑。|

## 2026-11-19 M3-A 冻结整改与 M3-B 训练任务

|保护对象|当前实现与证据|
|---|---|
|冻结请求与业务合同|UUIDv4 的版本位与 variant 位修正。隔离 API 验证重试同引用，Chrome 验证刷新再次读取摘要且提交仅用引用。|
|任务状态与关联|新 Vue 页读取原 v62 Task 状态与进度。取消请求和终态分别显示。正式训练及准备关联须同项目同类型匹配。|
|日志与操作|日志复用原有界 GET。停止和恢复整页交给原确认及执行 Owner，返回保留查询和当前任务。测试验证交接及准入，真实停止或恢复执行未验。|
|执行与迁移边界|任务状态机、租约、Worker、调度和策略由原 Owner 负责。完整报告和评测决策待 M3-C，其他未迁移操作保留旧入口。|

本地定向测试通过，GitHub 验收异步进行。提交链及验证归档见[AI 接续入口](AI_DEVELOPMENT_HANDOFF.md)。


## 2026-11-19 M2收尾与M3-A原生训练创建

A 3e8e2291/d635fd1f先推送；B代码07b98d236f8dc3b45856c945938e72f98d64e8d8。本节为当前，历史M2“训练仍桥接”限于其当时范围；当前任务执行/报告仍桥接。

|对象|结论|依据与边界|
|---|---|---|
|旧资源合同/首次预加载|保持并修正已确认回归|实际版本数字点分/一致性/顺序断言；bootstrap不伪装实时缓存，真实hydration后仍复用；17+15合同与指定Chrome通过|
|训练模式、默认值与原参数|保持一致|旧baseCfg纯工厂提取，严格与旧git返回值比较；原Draft/Submit builder/presets及版本继承不重写；85合同通过|
|前端布局及提交Owner|已批准差异|独立Vue原生表单/选择器/确认；不移旧DOM、不调用旧全局；同一任务只由当前原生页面发原API，旧系统独立入口保留|
|正式GT/正负样本/TrainValTest/重复审计|保持正式Owner和门禁|v62分页、summary、revision、compatibility、proof；人工排除记录original范围/排除项/revs，泄漏不以快捷排除掩盖|
|大范围素材与隔离|保持有界协议|40分页，显式2000及Train reference；22,015引用不展开ID；Test重叠/五修订变化阻断；项目算法草稿隔离|
|未知创建与退出|保持身份回查|先保存原格式回执，正式task_id；丢包/IN_PROGRESS只GET，存储不可用不POST；跨项目不混用|
|执行与数据安全|保持一致|无backend Schema/API默认/Task状态机/Worker/GPU/Agent/Supervisor/Payload冻结修改，无生产/真实GPU训练|
|未迁移入口|明确保留|任务列表执行/报告、有来源评测决策与全局策略管理仍原Owner，不能宣称全训练域原生；真实Worker产物未验|
|本地/CI验收|本地必要项通过、CI_PENDING|新adapter7、API4、原生Chrome1、类型/双构建等；固定基准/增强/负样本多组合未穷举，待CI/GPT独立审计|


## 2026-11-19 M2 算法库功能等价

起点`4c7a6d1f31c275311156fb0ab1a7a5cd9d47d7f8`；只读投影`280ed4cfb21f80e0980c03ace18aa70877a41706`；原生UI/交接`c83c114230873f57ae9d0f9a348ffc17f9cc4307`。本节为当前结论，下方M1缺口是历史状态；详见[当前功能矩阵](VUE_M0_FUNCTION_API_MATRIX_20261118.md#M2-完整功能等价对照2026-11-19)。

|保护对象|结论|依据/边界|
|---|---|---|
|菜单/卡片/业务操作|保持一致；布局差异已授权|算法库仍卡片，展开不重读列表；原四字段创建编辑、详情与版本备注，不改版本号；全部原动作入口保留|
|来源/品目/训练状态/全局排序|保持原语义，查询位置调整|官方分类与原readiness条件、原成功训练历史Owner及Durable状态；SQL全局过滤排序后分页，未把asset status当训练状态、未在当前页假排序|
|当前版本与指标|保持身份，消除“最后创建即当前”的混淆|精确current_version_id；null/无效不转0，真实0保留；25算法测试中较新版本指标不污染当前指标|
|外部主数据/版本退役|保持原限制|外部算法主数据编辑/算法删除禁用；版本删除/回退保留后端既有EXTERNAL+CHANG_LIAN限制，不额外禁其他提供方；交付清理保护保留|
|删除/回退/模型历史|保持原Owner/确认/引用保护|仅扩受控整页分发，原expected_current_version_id和物理清理行为不变；未在生产/临时真实任务上执行退役，分发保护用Node验证|
|训练/评测/转换/交付/同步|入口保持，工作台未原生迁移|正式函数/身份核验；不能把LEGACY_BRIDGE标为工作台原生完成，不自动执行同步或外部写入|
|未知提交结果|保持并扩至版本备注|按项目既有session journal、写前保存、正式GET核验后清除；本标签页恢复，不虚构后端幂等|
|API默认/核心安全/数据|保持一致|library_view与版本PUT asset_view均opt-in；不新增Schema、Repository、统计权威；未改Task/GT/Lease/Payload/Agent/Worker/Supervisor/VERSION或生产|
|验证与验收|本地通过，CI_PENDING|API相关、Node23、受影响Chrome、类型/双构建/语法/diff；无全仓回归，最终准确SHA异步CI，不冒称生产/全面迁移通过|


## 2026-11-18 独立 Vue M0–M1（用户新授权）

对照 e639bb12585a79556b7a5fd703205368720265c3；M0 5aaf2968、M1 4865bea7。全面迁移已批准，本节覆盖旧“只允许试点”的阶段限制，业务和安全合同继续保护。[接续入口](AI_DEVELOPMENT_HANDOFF.md)记录实际SHA/验证/下一步，[功能矩阵](VUE_M0_FUNCTION_API_MATRIX_20261118.md)逐域列功能与验收状态。

|对象|结论|实际变更与证据|
|---|---|---|
|菜单名称/分组/顺序、算法卡片|保持一致（能力入口）|独立App沿正式菜单保留总览/算法生成/数据中心/高级/对接和AI算法底座，默认高级折叠；新增原生算法卡片，未用ModelAssets表格替代|
|布局/视觉/路由|发现差异（本轮批准）|黑白中性Shell、独立/app Hash路由；旧/保持可用，不启vue试点flags；F5/返回/项目切换及离开取消Chrome通过|
|算法基本创建/编辑/详情/版本|保持一致（本批接口与数据Owner）|原v12/AlgorithmSqlStore，原body字段和外部只读、写后GET核验；API/Node合同与原生浏览器通过；真实隔离FastAPI联调创建编辑通过|
|完整算法卡片高级行为|尚未核实（原生等价未完成）|品目、训练状态、综合/训练计数排序、删除/回退等仍原完整页；M1第一批不能标为整个算法库可正式替代|
|训练/转换/交付按钮|保持一致（原流程）|整页旧Owner消费显式项目/算法/版本交接，刷新不重放；原训练表单与返回真实临时联调通过，未提交训练/转换/发布|
|登录/会话/权限|保持一致（原Owner）|同源原认证/API；复用原session续期定时器，新增app返回路径；匿名API401保留，无新登录后端|
|其余业务域/专业插件/执行安全|保持一致（旧实现保留）|未改训练/GT/素材/Agent/Worker/Supervisor/Payload核心，不复制Annotorious/Uppy等内核，其他域未原生迁移|
|离线构建/回退|发现差异（必要扩展）|同工程双构建和同SHA双receipt验证，旧包兼容；旧/及原业务完整保留，CI只加新artifact目录，无新工作流|

本地必要验证已完成；准确最终SHA验收状态 CI_PENDING，不宣称生产或全面迁移通过。原三份未提交设计不覆盖。代码已由主模型复核；低成本Agent只做M0盘点及只读审查，确认的编辑取消问题由主模型修复。完成M0–M1后停止跨领域扩展。

## 2026-11-18 Payload 最终审计整改

对照 `6f9260163442a16d163c316f7b56f793d3fa0604`；详见[本轮根因、定向命令及边界](P2B_4A_2B_FINAL_AUDIT_FIXES_20261118.md)。仅修正旧测试夹具 / 新 Payload 验证式读取和两个任务概览的删除查询异常回退。

| 项目 | 结论 | 证据 |
|---|---|---|
| 菜单 / 页面 / 布局 / 按钮 | 保持一致 | static / Vue / 导航无 Diff，浏览器仅更正新任务证据读取 |
| 训练创建、排除审计、修订拒绝、Test 泄漏和标注 | 保持一致 | 原断言保留，真实 Chrome 指定单项通过；未改冻结 / 执行身份合同 |
| Durable 状态覆盖旧概览索引 | 保持一致 | 原 RUNNING 覆盖 queued 与 progress=37 断言通过；墓碑查询批量、无新增 N+1 / 全历史扫描 |
| 删除身份无法核验时的旧索引回退 | 发现差异（本轮明确授权修正） | 原先可能展示已删任务，现明确 HTTP 503；正常 / 回退列表均批量过滤墓碑；原索引不写入 |
| 训练准备、取消 / 删除保留、只读维护和统计 | 保持一致 | 直接相关 62 项回归通过；不重做 P2A–P4、不改 lease / attempt Owner |
| 生产 / Linux 最终 CI | 尚未核实 | 无 A800 / 4070 / 生产操作；准确新 SHA CI 与本地验证分开报告 |

## 2026-11-18 P2B-4A-2B Payload 连续开发补充

本条补充下方历史台账，范围为用户批准的不可变 Payload 发布、训练 / 部署迁移、执行锚点、有界 Claim、安全删除。对照 `aabffa49479a9b40f3c35d6fcd2414bad09519ea`，不改 VERSION。阶段提交、真实测试 / 性能与未验证范围见 [连续交付记录](P2B_4A_2B_CONTINUOUS_DELIVERY_20261118.md)。原三份未提交设计不覆盖、不混入提交。

| 对象 | 本轮结论 | 源码 / 定向证据 |
|---|---|---|
| 菜单 / 分组 / 页面布局 | 保持一致 | static / Vue / 导航无 Diff；不重新运行无关页面测试 |
| 创建 / 取消 / 恢复 / 查看按钮及前端提交字段 | 保持一致 | 原入口保留，没有新增前端 Owner；训练请求、部署创建恢复 API 回归 |
| 训练 / 部署操作链路 | 发现差异（已授权内部安全协议） | 原 Task / Handler / GT / 模型校验 Owner 不变，Payload 改不可变 ref + 收据 + Repository CAS；训练先 freeze 再 READY，两个实际正式 Test 调用方传锚点 |
| Task kind / status / 优先方向 / queue_rank / 执行代数 | 保持一致 | Repository / Scheduler / Fencing / GPU 与 Assignment 定向测试；有界扫描改为优先窗口 + 轮转，不声称全局严格优先级 |
| Assignment / Execution Lease / 远程资源保护 | 保持一致 | 沿用中央分配和原执行权，远程 Agent 无中央 SQLite 访问；73 项 Assignment 回归，历史晚期门禁复用现有端点和监控循环 |
| 删除后当前列表 / 详情 / 操作 | 保持一致 | 当前 Task 消失，终态 / 活进程保护保留；已有批删及新回归通过 |
| 删除后的物理文件与身份重用 | 发现差异（已授权安全保留） | 新协议和历史证据保留、墓碑防复活 / 重用；附加 audit_retained_ids，不自动 GC。空间释放策略待独立确认 |
| 模型 / 历史报告 / 正式 Test 证据 | 保持一致（原证据含义） | 新执行固定 attempt 锚点，重试 / 删除后不改读当前 Payload；legacy 保留可靠原路径，无法证明历史时仍拒绝 |
| checkpoint / result / log / 普通缓存写入 | 保持一致 | 没有机械版本化所有产物；只限制 Payload / 证据保留命名空间 |
| A800 / 4070 / 掉电 / 真 GPU 与网络分区现场 | 尚未核实 | 没有生产操作；Windows 临时库验证不冒充现场或 Linux CI |

本地定向结果与 CI 分开报告；新 SHA CI 未完成前不标记专项通过，不自动进入下一专项。

长期规则已合入根 AGENTS.md；本文是功能保留台账，不另建规则体系。对照基线 5e9ae265；P2A 3a4d76e、P2B d486d75；本轮修复独立提交。源码和既有合同可证明未改动，不等于现场生产验收。

## 原则与审批

用户未提出的产品行为维持原样；技术治理只改变内部实现。菜单/布局/功能入口/业务流程/默认值/权限/API或执行语义变化必须先提交“当前功能、问题、原因、方案、收益、可能丢失能力、习惯影响、数据/API影响、能否暂缓、优先级”，标记 `AWAITING_USER_APPROVAL`，收到明确确认再实施。已确认且不改变合同的技术缺陷可最小修复。本轮以下恢复行为已获用户明确批准，无其他待实施产品变更建议。

## 入口与功能台账

结论仅使用“保持一致 / 发现差异 / 尚未核实”。证据分别区分菜单、页面、按钮、真实操作；只读打开不代表写入验收。未改动的业务复用原文档和既有 CI，不扩展运行测试。

| 功能 | 原入口 / 页面 Owner | API / Repository 权威 | 本轮改动与授权 | 结论 / 证据 |
|---|---|---|---|---|
| 工作台/导航/登录/项目 | 总览、NavigationStability、原 Session、PageRequestScope/PollRegistry | 原 auth/session、v53；原持久导航 | 已授权取消 P1Z 别名替代；工作台不隐式启用 Vue 业务页，保留原菜单分组顺序，不藏入高级菜单 | 发现差异→局部修复；首批 19 项导航/身份/取消定向 Node 通过，另补独立试点刷新单例（已复现原失败，修复后交 CI）；准确修复 SHA CI 待核 |
| 算法库 | 内部 算法列表；AlgorithmListRuntime | v12 / algorithms.py / AlgorithmSqlStore | 已授权用户可见名称统一算法库；卡片/信息/版本/操作不改，工作台卡片回原入口 | 保持一致（恢复后）；原 card-grid 和创建按钮/事件 Owner 仍在；真实入口 CI 补卡片检查 |
| 素材库 | 数据集；原 renderDatasets424 / MaterialPaginationRuntime | v61 / MaterialRepository / StorageManager | 原分组和完整工作台恢复直达；未改素材列表、批选、上传、ZIP、清洗、负池、训练关联 | 保持一致（恢复后）；原素材卡片/批量操作源码不变；CI 补直接人工标注按钮 |
| 人工标注/正式 GT/标签 | 素材卡片“标注/编辑标注”→openAnnotation；annotation-workbench、annotorious-editor、几何适配 | 原 annotations API / AnnotationRepository；CAS/源 SHA | 仅修原读取合并丢失图片 URL，并核验图片 ID；编辑/保存 Owner 不变；不把 Vue 只读详情当作完整标注台 | 保持一致；原 saveAnn/AnnotationRepository 不变，真实离线 Annotorious 打开在隔离 CI 验证，不写 GT |
| AI 自动标注/审核 | 自动标注及清洗；createAiLabel427/showAiTask60/reviewAiLabel427 | v60 / TaskRepository / CandidateStore / 原正式 GT 提交 | 工作台回原入口；Vue AI 页面需各自开关；Provider/候选/失败/人工审核提交未改 | 保持一致（源码合同）；复用 P1O–R/X 及既有 AI/editor CI；真实推理和生产入库未验 |
| 训练创建/任务/取消恢复 | 算法卡片、训练任务；TrainingDraft/TrainingSubmit/TrainingRecoveryRuntime | 原 train/start、v62 / TaskRepository / Frozen selection | 工作台任务卡片及查看详情交回原 Owner；无训练、调度、取消执行代码修改 | 保持一致（源码合同）；复用原训练 CI，不执行训练 |
| 训练/评测报告 | 原版本报告、任务报告；openVersionReport429/openJobReport429、原 ECharts/Panzoom | v44/原版本 evaluation API；原 finalized/report Owner | 工作台默认走原报告；Vue 报告仅显式开关启用，不替换正式菜单 | 保持一致（源码合同）；既有报告隔离测试和原 P1T 合同；真实质量未验 |
| 模型/版本/资产 | 原算法卡片、版本详情；原版本及 ModelArtifact Owner | v12/v64 / AlgorithmSqlStore、ModelArtifactRepository | Vue ModelAssets 表格只作试点，未改原权重身份、当前/历史版本或转换关联 | 保持一致；版本与资产 Repo 文件不改；完整 Vue 功能等价尚未核实，不准宣称正式替代 |
| 模型转换/硬件准入 | 原版本转换/日志/数值验证；conversion-workbench | 原 v39/v42、conversion_tasks/历史投影 | 无执行/准入改动；本轮不改 P2B 七条 catalog Router/DI 合同 | 保持一致（源码合同）；d486d75 Remote Conversion CI 成功；本轮不跑真实转换/SDK |
| 发布/回传/回退 | 原算法版本交付及发布入口；ExternalAlgorithmPublishRuntime/Service | ExternalPublicationRepository、ModelArtifactRepository、原 UNKNOWN 回执 | 无发布、自动回传开关、追加权重、幂等/失败恢复/回退代码修改 | 保持一致（源码合同）；复用原发布 CI；真实外部/OSS 发布未验 |
| 算力/Worker/Agent/Supervisor | 原服务节点/训练资源/部署资源 | ServiceNodeRepository、GPUResourceManager、Task Runtime/fencing | 原资源入口不映射为 Vue 只读页；执行器/租约/调度文件未改 | 保持一致（源码合同）；现场硬件与安全执行不在本轮验证范围 |
| 模型/Prompt/存储/平台/字典配置 | 原高级功能及系统与对接；AdvancedNavigation、原配置 Owner | v35/v61/v63/v64、SecretStore、原 Repositories | 保留原分组和原配置功能；工作台配置入口到原模型配置；统一 Vue 配置中心独立试点 | 保持一致（源码合同）；不读取生产密钥，不触发连接检测 |
| 质量评测/错误样本/场景实测 | 质量中心及原手工/场景评测入口 | 原 evaluation/quality Owner 与训练/评测快照 | 无页面/业务/图表引擎改动；P2 动态 import 不重写图表 | 保持一致（源码合同）；复用质量中心原 CI；真实评测未执行 |
| 数据/任务历史/冻结与日志 | 原算法/版本/任务/历史页 | 原 Task ArtifactStore、BatchSelection、GT、usage/lineage 等 | 不改历史记录、冻结引用、数据库 Schema 或文件 | 保持一致（源码合同）；保留 P2C 只读设计，不迁移/双写 |

## P1 差异归因与处置

- **发现差异：P1Z** `5e9ae265` product-workbench-runtime 的 aliases/primary 菜单及 main.mjs `vueFeatureEnabled` OR 工作台开关，试点时把原算法卡片、完整素材/训练/AI入口导向功能较窄的 Vue 页面。默认未带开关的旧页仍存在，不能称 P2 删除了这些页面。本轮按明确授权局部取消替代；正式菜单不因任何 Vue 试点被改绑。
- **发现差异：历史 P1** ModelAssets 表格/左右分栏来自 P1E/P1H，MaterialLibrary 为 P1K 只读浏览且标注交回原 Owner；二者没有完整业务等价证据，只能独立显式试点。保留其代码，不重写或冒充全功能迁移。
- **用户确认的名称变更**：基线源码菜单/卡片标题实为“算法列表”；本轮用户明确指定显示为“算法库”，仅改可见名称，内部 ID、卡片信息及事件不变。不把这一授权改名说成对基线文字的逐字恢复。
- **发现差异：历史 P1 刷新**：没有工作台时，单独启用的 Vue 页面不在旧固定恢复白名单，刷新丢失当前页。新增单例确认后，原启动恢复仅额外询问 NavigationStability 已注册 Owner；未启用试点仍不恢复。没有新建恢复注册表或 Owner。
- **发现差异：原标注读取**：在 5e9ae265 基线已存在 `response.image || image` 覆盖已有素材记录的问题。真实 CI 收到 HTTP 200、image/jpeg、8671 字节及正确 JPEG 头，但详情未带 url，覆盖后 annImg.src 变成 undefined，Annotorious 因解码失败无法创建。仅在原 ensureWorkbench.load 合并素材/服务端详情，保留可信 URL，并拒绝不同图片 ID；不改 API、编辑器、GT 保存/CAS/Repository。新增单例先复现缺 URL，修复后验证 URL 保留、服务端字段优先及跨图拒绝；真实离线插件仍由原 CI 验证。首次引入提交受浅历史限制尚未核实，不能归因于 P2。
- **P2A/P2B** 未引入上述菜单/布局差异；18 页动态 import、取消冗余 Memory Router、共享 Chunk、离线闭包校验及 v39 工厂/原 Repo 注入均保留。
- **尚未核实**：所有 Vue 页与旧完整业务页面逐项产品等价、现场硬件、真实发布/训练/GT写入和完整目标机离线部署。本轮不扩大开发来填平这些差距；没有其他已确认缺失的正式 Owner，不以“未发现”冒充全平台逐项现场验收。

## 显式试点与恢复边界

`vue_workbench=1` 只增加“Vue 试点/工作台”，不改原默认页，不将旧菜单藏入高级功能；快捷卡片永远走原算法列表/数据集/训练任务/自动标注及清洗/服务节点/模型配置。上传卡片在原数据集调用原上传 Owner。

其他开关独立：vue_model_assets/vue_algorithm_manage、vue_material_library、vue_training_tasks、vue_training_report、vue_ai_tasks/vue_ai_review/vue_ai_create、vue_training_create/vue_training_picker、vue_conversion_create、vue_model_delivery、vue_material_import/vue_negative_pool、vue_configuration/vue_service_nodes/vue_catalog_preview/vue_catalog_manage。它们只启用既有试点入口/适配，原菜单 Owner 不变；工作台存在时独立试点以不同名称单独列出，避免同名误认为完整替代。

刷新时旧路由仍是旧路由；未单独启用的 Vue 页不能从历史恢复。项目相关上下文只保留安全身份，迟到请求由原 PageRequestScope/context.signal 与 generation/project 校验取消。退出工作台移除工作台开关，回原总览；试点返回原可信入口，不操作旧 DOM 内部状态。

## 本轮验证与回退

- 本地只执行 19 项定向 Node、语法/diff 检查；Vue SFC/构建配置未再变，不重复构建/浏览器/全量测试。
- 复用既有 Frontend Runtime CI 与隔离真实入口 Job：工作台单开关、刷新、原菜单唯一性、原算法卡片、直接素材标注按钮和真实 Annotorious、显式独立 Vue 页往返、退出取消与六视口；保留原零业务写入/项目身份/最多五条/单 Vue App 等断言。测试新预期来自本轮用户明确授权。
- 正式保存链路仅按源码/已有隔离合同核查，不对生产写 GT；准确修复 SHA CI/产物以最终交付回执为准，不借用 d486d75 状态。
- 回退本轮独立修复提交可恢复此前 P1Z 行为，不回滚 P2A/P2B；无 Schema/数据迁移。因会重新引入已确认替代映射，不自动执行回退，也不部署生产。


## 素材覆盖框专项诊断工具核验（2026-11-17）

- 保持一致（源码证据）：原素材页面、卡片/按钮、分页及标注 Owner/API/GT 链路和原 material-workflows 测试均未修改，本轮仅加强隔离诊断工具及既有 CI 制品保留。
- 尚未核实（运行证据边界）：919cd393 的素材分片 130/130 通过且诊断跳过，历史覆盖框回归仍开放，不能据此断言所有开关/分页路径正常。详见保护性审计后续核验记录。


## 素材摘要缺字段覆盖修复（2026-11-17）

- 保持一致：原素材菜单/卡片/标注按钮、Annotorious/GT保存Owner和分页API未改，原人工标注测试文件不变；只修复同项目摘要缺少images时误清空state.images，复用既有sameProject。
- 合同验证：缺字段保留、显式空列表、跨项目清空、初次加载、显式列表更新5项；A/B闸门均有效且通过，B由修复前失败变为通过；原用例1/1，开关/重绘及合成GT前后读取一致。
- 尚未核实：准确新提交CI异步结果、历史CI其他时序表现及现场环境；不据本地通过宣称所有历史问题关闭。两个诊断工具未提交修改保留，不纳入最小业务修复。


## P2B-2 功能保留核验（2026-11-17）

保持一致：菜单、页面布局、按钮、原进入/退出与操作链路源码均未修改，复用 c81460a8 准确36/36 CI及原Owner合同，不重复浏览器。仅 v62 两条GET内部模块归属变更；函数AST与原合同一致，实际Session/项目任务隔离与分页异常定向通过。TaskRepository/ArtifactStore/算法引用唯一Owner保留，取消/提权等写路由未改。尚未核实：新提交CI最终结果、生产/现场离线验收；本次不操作生产。详见上级 P2 技术底座文档 P2B-2 节。


## P2B-3A 功能保留核验（2026-11-18）

保持一致：菜单、页面、按钮和原操作链路未改；仅普通v62列表的Worker/全局队列证据读取改为按页需要执行。仍调用原task_to_public/TaskRepository，TRAINING_PREPARE不被排除，跨项目完整证据和队列精确性定义不变，reader_view/HTTP/权限/分页合同保留。定向12+3项通过；仅本地隔离测试，尚未核实新提交CI最终结果及生产性能，不操作生产。具体证据见P2技术底座P2B-3A节。


## P2B-3B（2026-11-18）

保持一致：菜单、页面、按钮和业务操作链路无改动；仅普通任务列表批量位置读取，原TaskRepository/投影/队列精确性/跨项目全局证据保留。定向54项通过，详情及其他调用方保持scalar；未操作生产。尚未核实：准确新SHA CI最终结果和生产性能。详见[P2B-3B专项](P2B_3B_TASK_READ_PERFORMANCE_20261118.md)。


## P2B-4A-1A（2026-11-18）

保持一致：菜单/页面/按钮/业务入口无改动；仅显式具备claim内恢复能力且Handler非空的Scheduler跳过外层恢复，空Handler与旧Repository保留。reaper、进程身份/Agent/GPU/代数与事务内复核保留；专项67通过，补强测试后Scheduler11通过（不累计）。尚未核实：新SHA最终CI和生产性能。[专项记录](P2B_4A_1A_SCHEDULER_EXPIRY_20261118.md)。


## P2B-4A-1A CI 精准收尾

保持一致：菜单/页面/按钮/正式导入流程及缓存Owner保留；仅隐藏地址读取面板的空任务列表不再触发完成刷新，真实终态和ZIP完成仍保留标签/素材局部刷新。原单次请求与禁止全局刷新断言保持，Node24精准Chrome1/1、Node7/7通过。新SHA CI未完成前不宣布验收；未部署生产。证据见P2B-4A-1A专项CI节。

## P2B-4A-2B-P1 Payload 存储基础能力（2026-11-18）

保持一致：菜单、页面、按钮及操作链路沿用既有入口；本轮不改前端/API/Task创建/训练/部署/Claim。新增不可变Payload与收据存储接口尚未接入正式业务，legacy无保留目录的删除保持原行为。发现差异：显式使用新命名空间的目录会触发删除前保留保护，仅为P1基础合同，业务删除兼容仍待后续设计。尚未核实：新SHA最终CI、生产路径迁移和历史执行锚点；未操作生产。[P1记录](P2B_4A_2B_P1_PAYLOAD_STORAGE_20261118.md)。

## P2B-4A-2B-P2A Repository Payload 发布事务（2026-11-18）

保持一致：菜单、页面、按钮和正式业务操作链路不改；新增训练/部署严格发布API尚未迁移到正式Handler，legacy父ref原激活合同保留。发现差异：已进入不可变ref协议的父任务，旧激活/settlement接口拒绝修改，防止绕过新事务。尚未核实：新SHA最终CI、生产接入及历史锚点/删除空间治理；未部署生产。[P2A记录](P2B_4A_2B_P2A_PAYLOAD_PUBLICATION_20261118.md)。


## M4-C1 ZIP 文件夹确认

素材库既有菜单和 ZIP 交接继续进入原上传、取消、续传、标签映射和后台导入 Owner。新版普通 ZIP 的目录确认改变导入前交互，历史任务和算法级兼容入口保留原操作。目录级归集为来源及管理证据。既有正式外部标签映射、GT、训练默认值与实际划分仍由原 Owner 决定。隔离测试覆盖同名来源、部分导入、归集失败重试、原图和 COCO/YOLO 标注，A800／4070 未验证。


## M4-C2 固定 ZIP 训练划分

独立 Vue 训练新增可选固定模式。原随机模式、独立 Test、Benchmark、正负样本选择与默认训练参数保持原合同。新模式只采纳 C1 来源证据经正式核验的素材。原 GT、Task 执行代数、租约、签名和调度 Owner 继续生效。固定模式仅增加选择、冻结和重放合同。Test 真值保持盲评隔离。现场 GPU 和生产验收另行安排。


## M4-D1-B 原生 AI 审核只读试点

`/app/#/projects/:projectId/ai/tasks/:taskId/review` 通过显式 URL 提供任务、候选、图片及诊断浏览。原「自动标注及清洗」仍映射原系统，旧内嵌 Vue 审核与 Annotorious 编辑仍由原工作台承接。原生试点只发起读取请求；正式 GT、负样本、审核状态和操作回执继续由既有服务端 Owner 管理。


## M4-D1-C 单图候选草稿

新试点只新增单图草稿写入，沿用 v60 CandidateStore CAS 和原操作回执。原菜单、原候选审核路径、标签、GT、负样本池和任务执行合同保留。历史图像显示方向造成浏览器原图尺寸与服务端候选不同的任务可只读核对，试点禁止保存偏移坐标。

## M4-D1-D1B 单图审核决定

原生检查区通过既有 v60 单图决定与回执接口复用 CandidateStore。草稿仍使用独立 CAS 和恢复记录。逐图补审采用须人工勾选冻结类别，拒绝不声明范围。隔离 Chrome 比对未选候选与正式 GT 内容、版本，验证真实请求丢失、修订冲突及完成后读回失败。旧审核入口继续承接跨页冻结、批量决定、消歧、正式入库、转池及撤销。阶段准确 SHA 和 CI 见交付。

## 2026-11-25 P0-01C 定向收口

|保护对象|结论|本轮证据与边界|
|---|---|---|
|菜单/分组、页面布局、按钮|保持一致|无前端源码修改，未浏览器核验；不改变既有产品合同。|
|训练/转换/取消操作链路|保持一致|原 API/Runner/Repository/Coordinator；修复未启动错误结算，不把身份缺失当未启动，保留原业务错误。运行期 CI_PENDING。|
|恢复所有权与资源证据|发现差异|原单槽跨节点/worker 校验不足、Assignment state 缺失可被误认已释放；本轮修复并补同库拒绝后任务及资源不变断言。测试尚待 CI。|
|生产/硬件及实际体验|尚未核实|未访问 A800/4070/生产，未部署、启用双槽或执行真实训练/转换。|

实现 SHA 与验证详情见 [P0-01C 收口](P0_01C_FINAL_TARGETED_CLOSEOUT_20261125.md)。

## 2026-11-25 资源准入与安全 Requeue

|保护对象|结论|证据/边界|
|---|---|---|
|菜单、页面、按钮、布局、交互|保持一致|无前端修改，复用原等待原因展示，未浏览器验证。|
|训练参数、模型、设备与 Owner|保持一致|不新增降参/设备回退；保留 manual 原值、原 AUTO 策略、TaskRuntime attempt 和 job.json 栅栏。|
|启动前资源不足与等待链路|发现差异|由直接 FAILED 修正为持原 lease/未启动证明的中央原子退回；原 Assignment 回执幂等、按节点等待、其他合法节点分配，取消不得复活。运行期 CI_PENDING。|
|已启动错误、未知身份与释放|保持一致|已启动 OOM 仍 FAILED；未知、失效/旧身份或证明不足不得直接 requeue/释放，沿用原 Hold/停止证明。|
|生产与硬件效果|尚未核实|无服务器/数据/真实训练/部署操作，新 SHA CI 与独立审计待完成。|

实现 SHA 与细节见[资源准入专项](RESOURCE_ADMISSION_SAFE_REQUEUE_20261125.md)。

## 2026-11-25 重启恢复与算法目录模块化

|保护对象|结论|本轮证据与边界|
|---|---|---|
|菜单、页面布局、按钮、操作入口|保持一致|无前端修改；原卡片/标注/三栏/导航均沿用，未浏览器验证。|
|算法库与版本业务链|保持一致|14 个原接口在新 Router 原位注册；静态声明/模型/28 个业务辅助体比对一致。版本引用锁、回退 CAS、外部禁令、清理回执及授权下载 Owner 保留。运行期 CI_PENDING。|
|持久资源请求与重启容量|发现差异|原请求未被恢复扫描且可被通用 cleanup 删除；现由原 Coordinator 核验旧回执/合法精确重放，证明成立才清旧 intent/请求，不清新 attempt，未知/冲突保留证据。|
|数据、执行与状态 Owner|保持一致|TaskRuntime/Assignment/attempt/Hold/GT/Artifact/存储/provider 唯一；无新 schema、双写或 app 反向导入，无复制全局缓存/锁。|
|运行期、生产与硬件|尚未核实|本机仅语法/静态/Git 检查；现有 CI 和 GPT 独立审计待完成，无服务器/生产操作。|

实现 A/B SHA、测试和剩余边界见[本轮架构记录](BACKEND_ALGORITHM_CATALOG_MODULARIZATION_20261125.md)。

## 2026-11-25 素材目录迁移与算法守卫

后续素材治理与标签/人工 GT 后端迁移（起点 6111b541，A e3764889，B/最终见交付消息）：

|保护对象|结论|证据与边界|
|---|---|---|
|菜单、页面布局、按钮、人工标注/标签/AI 审核入口|保持一致|前端无修改，URL/Method/默认值及注册顺序静态一致。|
|成员/用途/状态、删除预检及引用恢复|保持一致|8 接口只迁移原编排；数据集锁、MaterialRepository、material_batches/StorageManager 原执行和回执保留。|
|标签 CRUD/合并、人工 GT 操作链路|保持一致|10 接口和关联业务 AST 保持，标签锁、正式 GT CAS/代际/范围、私有审核证据与原持久写入 Owner 保留。|
|运行期、性能与实机|尚未核实|现有 CI 执行原事务/治理/GT 合同及新增 OpenAPI 回归，本机仅静态检查；CI_PENDING 不是验收通过。|

AI 候选/审核/C2-B 原 Owner、分页/跨页选择、负池和历史训练映射保持；未操作生产，详见[本轮边界](BACKEND_ALGORITHM_CATALOG_MODULARIZATION_20261125.md)。

|保护对象|结论|证据与边界|
|---|---|---|
|菜单、布局、按钮、标注/标签入口|保持一致|无前端产品修改；仅修正守卫读取真实后端 Owner。|
|分页、筛选、跨页 ID、统计、授权内容|保持一致|12 个接口静态有序合同和原 13 个业务体保持；原 Repository/revision/StorageManager 锁复用，运行期 CI_PENDING。|
|数据集目录及标签目录|保持一致|创建/编辑原模型、元数据访问器、只读标签/质量投影保留。|
|删除、GT、标签写入/合并、正负池、AI 审核|保持一致|不拆原事务和 Owner；既有专业模块直接跳过。|
|生产与实机体验|尚未核实|无运行期本机测试、服务、浏览器、GPU 或生产操作。|

A 832e168d / B 327023ff，完整范围及尚未迁移单元见[模块化记录](BACKEND_ALGORITHM_CATALOG_MODULARIZATION_20261125.md)。不以本轮材料目录单元代表全部素材域。

## 2026-11-25 AI 审核与训练后端迁移

|保护对象|结论|证据与边界|
|---|---|---|
|菜单、布局、按钮、AI 三栏/标注/训练入口|保持一致|前端无修改；65 个原接口 URL/Method/默认值及顺序静态一致。|
|AI 创建、草稿、冻结、批量审核、转池、C2-B|保持一致|原 CandidateStore、GT 屏障、CAS/review_revision、操作者、request_id/selection_id、回执和取消对账复用，69 个函数 AST 保持。|
|训练管理、报告、评测及联动|保持一致|43 个函数 AST 保持，任务身份、快照、日志上界、历史 opt-in、终态删除和评测来源保留；已迁移创建/报告不重复实现。|
|运行期及实际性能|尚未核实|现有 CI 执行原业务合同和新增有效路由回归，本机仅静态检查；CI_PENDING 不等于验收通过。|

A f68fa366 / B 7044815c；C/最终见所在提交及交付消息。原锁/缓存只经原访问器引用，不复制 Owner；VERSION/AGENTS/保护文档及生产未动。详见[实际边界](BACKEND_ALGORITHM_CATALOG_MODULARIZATION_20261125.md)末节。

## 2026-11-25 转换交付、导入与配置后端迁移

|保护对象|结论|证据与边界|
|---|---|---|
|菜单、布局、按钮及全部产品入口|保持一致|产品前端无修改；143 个原接口的有序签名/默认值/路径保持，仅 Node 源码守卫更新后端 Owner。|
|转换/交付/硬件证据/发布/下载|保持一致|原版本/模型身份、SHA、不可变成果删除保护、授权与发布回执及 hardware gate 保留；无真实执行或验收状态提升。|
|上传/ZIP/扫描/视频/检测审核|保持一致|上传幂等、源身份、冻结、标签拒绝、GT/负池及训练用途隔离、原 Worker/存储锁与回执保持。|
|项目/AI/节点/存储配置与权限|保持一致|原 SecretStore、仓储、Session、缓存和生命周期访问器保持唯一；全局环境选择入口留应用根。|
|运行期与生产/硬件|尚未核实|本机仅必要静态检查；既有 CI 和独立审计待验，无真实服务器/配置/数据/模型操作。|

A 1c5f6de6 / B 4492a17d，C/最终见本节所在提交及交付消息；开发 FUNCTIONAL_COMPLETE / 验收 CI_PENDING。未宣称所有根业务或历史兼容入口已迁完，详见[实际范围](BACKEND_ALGORITHM_CATALOG_MODULARIZATION_20261125.md)。

## 2026-11-26 后端集中收尾与 CI 整改

|保护对象|结论|证据与边界|
|---|---|---|
|菜单、布局、按钮、功能入口|保持一致|产品前端无修改，原 HTTP/operationId/默认值与路由顺序静态保持；兼容拒绝入口未删除或启用。|
|AI/评测/目录原安全合同|保持一致|30 项失败按实际日志修替身、源码位置和关键字委派，原模型快照、1200/20k 有界查询、SHA/GT/尺寸/格式、权限与候选资格断言不弱化。|
|旧检测模型的转换产物可见性|发现差异|旧未定义符号被异常捕获导致漏项，现接回原正式 Artifact Reader；不造空列表，原文件授权、过滤和字段保持。运行期待 CI。|
|推理、数据集、v42、质量/归因/补充、显示名编辑|保持一致|35 接口/49 函数/8 模型静态合同一致，原 GT、模型/任务身份、写锁、文件/仓储及 Worker Owner 保留。|
|认证/Session/生命周期/历史兼容|保持一致|43 根路由逐项分类保留，原 409/410 与前置错误、历史查询/取消、共享状态不变。|
|运行期、生产和实机|尚未核实|本机仅必要静态检查；CI_PENDING 不等于验收，未进行生产、服务、GPU 或真实模型操作。|

A dd8254b8 / B b3b419ee；C/最终见所在提交与交付消息。完整领域清单、43 个根职责及退役条件见[收尾记录](BACKEND_ALGORITHM_CATALOG_MODULARIZATION_20261125.md)。

## 2026-12-01 P0-A 新畅联权重下载与资产闭环

|保护对象|结论|证据与边界|
|---|---|---|
|菜单、页面、布局、按钮、功能入口|保持一致|未修改任何前端文件；新增只读接口 `GET /projects/{id}/external-weights/status`，既有 `download-task` 仍返回 `task`，仅新增 `accepted/reason` 字段。|
|外部权重下载操作链路|发现差异|按产品需求，同步成功后自动创建下载任务；手动入口保留并与自动路径共用同一创建 Owner。|
|转换历史、模型转换、训练、部署|保持一致|未改动其代码/API/页面；外部权重只按正式 `artifact_kind`/`target` 登记资产。|
|外部版本回退与删除|保持一致|`_safe_launch_reject_external_version_retirement` 的 HTTP 409 未解除。|
|运行时、生产、真实硬件|尚未核实|以本地定向测试与 CI 为准；未访问真实新畅联、OSS、GPU 或生产数据。|

## 2026-12-05 P0-D 退役收口与独立模型评测（起点 2d7a62c4）

|保护对象|结论|证据与边界|
|---|---|---|
|菜单、页面、布局|保持一致|未新增顶层菜单、未改名。`AlgorithmRetirementDiagnostics` 仍从算法库原有「退役预检/外部退役诊断」入口打开；独立评测入口挂在既有 `NativeEvaluation.vue` 页签旁。|
|退役诊断交互|发现差异|同一入口内的弹窗升级为 Drawer：目标、资产影响、检查结果、操作状态分区；阻断原因用业务语言并保留错误码；确认按钮按服务端 `execution_enabled` 显式不可用，不提供重发删除。|
|既有训练报告与独立 Test|保持一致|`rounding` 未改动任何既有评测页签/指标读取；新页签旁入口打开独立评测工作台，不替换原报告语义。|
|评测读取 API|保持一致|未修改既有 `/evaluation/*` 路径与响应；新增 `/api/v65/.../model-evaluations` 系列接口。|
|训练与 Test 安全红线|保持一致|独立评测只读模型；历史已暴露素材由服务端 `query_filter(role='test')` 排除；未改 Train/Val/Test 口径、永久防泄漏与假定独立策略。|
|任务与调度 Owner|保持一致|新增 `TaskKind.MODEL_EVALUATION` 及 `model-evaluation` 角色，复用既有 TaskRepository/Scheduler；未新增队列或状态机。|
|退役执行与 D12|保持一致|HTTP 409 保持，生产未注册受理工厂；`RETIREMENT_STATE_PRESENT`、tombstone、gate 未放宽。|
|真实新畅联/OSS/板端/GPU|尚未核实|本阶段未联调、未删除真实资产；独立评测真实精度、远端级联删除与板端部署清单为 NOT_VERIFIED / PRODUCTION_BLOCKED。|












## P0 转换源解析与创建失败恢复（2026-12-07）

- **保持一致**。转换工作台、版本详情“创建转换/转换记录”、深链、资源/参数/诊断/下载入口、原转换 Owner 与回执语义均保留；仅在版本详情按真实模型或外部权重显示“创建转换”。
- **发现差异（已修复）**。旧版源列表把目录/空路径当可用源，转换源大小显示 0 MB，创建 500 后准备目录与受理记录卡死。现统一源文件合同、显示真实大小与阻断原因/操作入口，并支持无真实任务证据的孤儿准备目录安全重建。
- **尚未核实**。真实 A800/生产转换、正式 OSS/新畅联未操作；真实硬件 `UAT_NOT_VERIFIED`。


## 公共母模型历史摘要与资格恢复（2026-12-07）

- **保持一致**。母模型上传、资产列表、安全校验、安装和训练选择入口保留；原文件与校验状态不删除。
- **发现差异（已修复）**。旧版仅依赖版本 stored_path/sha256 与 size_mb，历史摘要缺失会阻断无关自定义模型上传，且只显示项目 ID。现按外部权重、original ModelArtifact、真实文件大小/SHA 核对；pending 资产显示具体算法/版本/权重及“补齐历史摘要并重新核对”入口，未确认前不可训练或安装。
- **尚未核实**。真实 A800/生产未操作，`UAT_NOT_VERIFIED`。


## P0-BASE-MAPPING + 母模型来源资格（2026-12-07）

- **保持一致**。Legacy 训练创建、资源下拉、母模型选择、算法卡片入口保留；Vue 未迁移。
- **发现差异（已修复）**。Legacy 有版本时只显示通用 best.pt 文案且资源缓存只按项目；现读取正式 base-resolution 展示真实版本/文件/大小/来源/安全状态，资源按项目+算法隔离。无版本本地/新畅联均自由选择公共母模型，不显示外部特殊警告。
- **发现差异（已修复）**。历史摘要缺失曾全局阻断；现按外部单权重、original ModelArtifact、真实文件大小/SHA、任务回执核对，pending 资产可保存但训练禁用，逐资产补齐/恢复。
- **尚未核实**。真实 A800/生产未操作，`UAT_NOT_VERIFIED`。

## NPQ 公共负样本池前端收口（2026-12-09）

- **保持一致**。素材库仍为“训练素材 / 负样本池”两个标签；上传、从素材库加入、分类管理仍在原页面原入口；训练创建仍复用原 picker、草稿、Selection Reference 与 Union，不新增页面或二级菜单。
- **发现差异（已修复）**。Legacy 负样本池原先带“目标算法 / 目标范围 / 算法专属池 / 确认无本算法目标”控件，筛选与翻页会整体重建页面，选择分类会强制切换到算法池。现改为项目公共池：移除算法与目标范围控件；分类为多选（任一命中、未分类、搜索、清空）；筛选和翻页只更新图库与分页区域，跨页选择保留并显示不在当前页的数量；训练选材的来源下拉只保留“普通素材 / 公共负样本池”，分类筛选不再改写为算法池。
- **发现差异（兼容保留）**。Vue `NegativePool.vue`（算法页）仍读取 `negative_pool.algorithm_id/qualification`；本轮为接口兼容继续回显请求中的算法身份，但后端不再按算法过滤公共池，Vue 页面迁移到公共池语义属于独立专项。
- **尚未核实**。真实浏览器视觉验收、生产历史数据与现场部署未在本轮执行，仅完成代码、定向单测与静态页面结构核对。

## VUE-MIGRATION-13 · PC 素材工作台

- **保持一致**。素材库、公共池、算法池和既有 Legacy 入口保留。公共池成员变更继续绑定预检、操作 ID、修订与精确读回。训练保留原三步草稿、正式冻结和 Train 资格。AI 转池、视频帧入库和 ZIP 保留原提交通道。
- **发现差异**。公共池移除常驻重复分类栏，项目分类改为弹窗管理，算法池按正式成员关系独立浏览。分类未知写入跨刷新保留，列表读取不结清操作。训练负样本改用图库，公共与算法来源分别恢复原冻结引用。ZIP 将标签和分类的新建移入按需表单。
- **尚未核实**。分类未知结果的服务端回执、ZIP 逐图用途和签名影响预检、匹配数据的整改前后和真浏览器缩放对照仍待完成。
- **发现差异**。紧急补充将 ZIP 映射操作移入同行菜单，样本改为按需打开，批量栏只随选择出现。本页全选独立于跨页保留选择。训练选材底部操作固定，原按钮和原提交合同保持。ZIP 的四组普通 PC 视口和两档真浏览器缩放已有隔离证据，其他工作台仅有定向 PC 证据。

## VUE-MIGRATION-14 · PC 控件与范围确认

- **保持一致**。四种训练任务详情页签、报告及诊断入口保留。训练显式选中、冻结范围、跨页排除、原任务与原位查询继续走已有契约。ZIP 原 Runtime/任务 ID、文件夹归集及确认写入保留。清洗预检和存储导入确认的请求范围与回执字段经定向测试核对。
- **发现差异**。公共池简化目录切换，分类停用新增确认。算法池算法搜索和翻页随浮层打开。训练选材分页移入底栏，来源和冻结明细可按需查看。ZIP 最终确认用表格展示实际映射目标，明确实际导入影响待核验。任务辅助操作集中到更多，母模型与标签减少常驻技术说明。存储导入状态保留原枚举提示，缺计数显示缺值。
- **尚未核实**。逐图用途和签名影响预检仍无正式合同。大规模分类实际 API、全部宿主全状态视觉、安装扫描与训练草稿往返、生产和硬件现场待验。
- **保持一致**。数据集目录保留三种范围、正式预检与原请求回执核对。PC 将范围和操作分行，Chrome 定向核对明确选择、原修订及失联后的逐项结果。

## VUE-MIGRATION-15 · 负样本池分类和上传

- **保持一致**。五个原上传回执成员经候选范围校验后进入指定算法池，保留返回、删除预检和正式读回。负样本分类仍走原池 Owner，停用保留关联。
- **发现差异**。SQLite 原生分类管理发送原操作 ID 和修订，断网后可按同一身份查正式回执。旧写入客户端沿用原 contract，旧本地待核记录保留。PostgreSQL 不开放新增类别回执。
- **发现差异**。原生报告切换任务及旧版入口归入更多，保留初始化回执和独立评测各视图。对接与存储增加 PC 分区，原安全确认、服务端写入合同、令牌保护和旧版入口均保留。转换证据按业务状态与展开的原始身份展示。
- **发现差异**。Vue 现代 ZIP 任务正式确认引用绑定原任务的签名预检，可按图覆盖类别/文件夹用途或排除，预检中的计数来源于正式扫描与索引。旧任务和已存的合法任务根标识保留；新合同触发后禁止退回无签名提交。独立负样本归集回执继续由原 Owner 提供。
- **保持一致**。母模型安装继续由原 Agent 资源任务受理，在线、能力、资产 SHA 和 Agent 终态证据分别校验。新增原操作身份的只读核验，旧客户端继续可用。清洗的单独风险确认与原请求范围保留。
- **发现差异**。视觉模型配置将凭据与参考素材说明折叠，表内保留测试诊断、配置、启停及删除。隔离 Chrome 验证保存和停用，原凭据隐藏及引用保护继续由正式服务端执行。

## VUE-MIGRATION-16 · ZIP 与视频确认

- **发现差异**。ZIP 的已选新标签需单独确认后正式登记。现代分片在原服务端任务持久标记签名要求，旧持久任务和直接兼容接口仍按既有协议。原图由扫描路径、SHA256 和摘要限定。原任务恢复要求同一账号、原尝试清理完成、零写入的服务端证据；保留原确认映射及成员。
- **保持一致**。视频暂存帧的批量选择、负样本确认和原入库任务回执继续由原 Owner 保存。PC 将入库用途与确认移至详情固定底栏，正文仍可滚动到页外帧和详情操作。
- **尚未核实**。所有权限组合、三宿主形式的 ZIP 配对、标签登记部分成功及跨浏览器草稿恢复仍需逐项补验。

## VUE-MIGRATION-17 · 训练任务、报告、ZIP 和视频

- **保持一致**。训练任务继续走 v62 正式项目读层。详情、报告及原操作入口保留。隔离 Chrome 核对当前页选择、分页与历史深链。
- **发现差异**。首训母模型选择器显示新畅联算法自身已通过安全校验的专属 PT，公共模型仍在原入口。切换模型或训练资源后重新核验旧类别映射。扫描至训练的完整浏览器链尚待核实。
- **发现差异**。报告首屏优先分别显示 Val、独立 Test 和版本指标，状态、原时间和训练证据继续保留在概况。
- **发现差异**。ZIP 逐图用途可按需显示当前页缩略图及只看本页已覆盖项。原图和正式签名继续走原任务，入库用途和已覆盖草稿继续绑定扫描身份。
- **保持一致**。视频详情保留抽帧状态、逐帧勾选、详情、下载和原请求回执。缩放时压缩重复摘要，按原用途和选择范围确认。

## VUE-MIGRATION-18 · 恢复代际、AI 与清洗

- **发现差异**。ZIP 原恢复 POST 需要当前待恢复代际，旧无参请求无法重开正式尝试。保留签名影响预检、原账号保护、正式 GT 和已写入的原任务核验链路。
- **保持一致**。AI 创建收到未知回执时维持原任务 ID 和只读核对入口；当前状态以一处待核提示呈现。隔离 Chrome 验证两批冻结、正式模板版本、参考图和队列里唯一任务。
- **保持一致**。清洗列表改用短日期和长任务名单行提示；正式预检、独立删除保护和原清洗确认均保留。隔离 Chrome 实际 Worker 只处理原计划的素材。
- **保持一致**。训练任务紧凑 PC 视口将滚动留在表格。原分页、列顺序、末行详情和当前项目返回上下文均保留，Chrome 真 150% 复验。
- **尚未核实**。母模型合法公共及专属模型选择至 PREPARE 的同浏览器完整证明依赖正式 Linux 沙箱。Windows Chrome 已确认合法生成 PT 在缺沙箱时保持不可训练。

## VUE-MIGRATION-20 · 选材、清洗和 PC 工作台

- **发现差异**。从“从公共池添加负样本”进入时默认公共池，算法池仍可显式切换。已确认草稿保留原来源，原冻结成员、去重、Test 禁池与回执合同保留。真实 Linux PREPARE 见主台账。
- **保持一致**。清洗保留原待确认、预检、删除及回执入口。复核表使用同一素材预览，并在现有素材与清洗来源 SHA 不一致时避免展示替换后的原图。
- **保持一致**。AI 创建、总览、平台映射、存储状态及扫描只调整可见说明和布局，保留原提交、诊断及详情入口。Embedded AI 审核换页回到候选列表顶部，保留跨页选中与原请求核验。

## VUE-MIGRATION-21 · 场景实测

- **保持一致**。页标题由现有应用顶栏呈现，工作区保留返回质量中心、新建场景检测、原请求核验和任务刷新入口。检测提交、推理环境选择、结果与权限继续由原服务处理。
- **保持一致**。未找到报告且没有关联版本时，直接显示服务端结果。报告重读与返回来源仍可用，有记录时继续显示 Val、独立 Test、版本指标及产物证据。

## VUE-MIGRATION-22 · PC 素材操作与标注

- **发现差异**。独立 Vue 素材库在明确选中后直达该批素材的正式标注队列，按既有项目权限逐页读取。正式编辑器、原图身份、GT 保存及 CAS 保持。Chrome 验证返回恢复查询和合法选中。跨页范围、滚动恢复及宿主覆盖见主台账。
- **发现差异**。PC 将目录、ZIP、上传任务及治理等低频动作收入更多菜单，选中后展示标注、AI 标注和清洗。筛选范围的冻结、危险删除确认及原请求核验继续由原 Owner 处理。AI 审核无选择时收起入库、转池及清空动作。

## VUE-MIGRATION-23-CLOSE · 队列身份及 PC 操作

- **发现差异**。素材选择从独立 Vue 直接打开同一账号和项目的标注队列，替换选择后旧队列链接失效。保留正式编辑器、底层路由、筛选全选及批量冻结。筛选全选保持其范围，逐张标注需要明确勾选。
- **保持一致**。AI 审核将旧工作台收入其他入口，保留转池回执、候选选择和正式审核动作。PC 素材保留原标签筛选 API，按标签名称搜索，提交仍使用正式标签编码。

## VUE-MIGRATION-24 · GPT 视觉验收退回后的定点收口

- **发现差异**。素材库去掉重复标题，状态 Tabs 与上传/更多操作合并到同一行；卡片元信息改为紧凑业务行；底部批量栏与分页器合并为 sticky dock，并为最后一行预留空间。文件/细节入口、筛选、保存位置、上传 Uppy、ZIP 导入、正式标注队列、删除与 GT 保护均保持原 Owner。
- **保持一致**。素材详情的原图/标注框预览仍等待真实 decode，技术字段收进折叠区；原图字节不替换、使用记录与历史引用仍保留；图片读取失败仍明确显示，不以占位冒充通过。上传弹窗的“再选一批”仅在存在真实完成批次且无未核验请求时出现，锁与身份保护仍 fail-closed。
- **发现差异**。转换任务详情把结果、质量验证和执行日志分组为三个业务 Tab；源模型身份移到执行日志中的可查证据，质量准入摘要前置但绝不把预检/编译/数值/硬件验证等同为正式通过。既有转换产物、质量、硬件、数值历史、停止与回执仍保留。
- **发现差异**。训练报告默认概况收口为任务状态/实际结果/来源、四项核心指标、来源切换、趋势和精简产物；完整技术证据、指标可信度与全部来源默认折叠。Val、独立 Test、归档 best.pt、最终 Epoch 严格分栏，旧指标不被混合替代；报告 Tabs 固定在滚动区外，避免视口/缩放裁切。
- **发现差异**。模型交付弹窗移除外层重复关闭 Footer 与重复预检段，保留单一“更多交付操作 / 刷新 / 关闭 / 确认同步”业务 Footer；对象身份、当前状态、阻断摘要、产物 Table 与折叠技术证据分层。
- **发现差异**。模型交付“回退本地版本”只回退本平台当前版本指针；原后端合同未开放 CHANG_LIAN 远端版本删除/回退（当前明确停用），本轮未虚构或迁移远端交付版本回退。外部发布记录恢复/核对待核验任务仍沿用原发布请求身份，不等同于版本回退；外部发布仍不自动提交 `/publish`。
- **发现差异**。算法库正常入口打开外部发布改为子业务弹窗，背景算法库与查询参数保留；独立直达 `/external-publish` 继续作为合法入口。外部发布首屏改为本地/远端状态、实际差异和下一步优先，技术字段与原始枚举收进详细证据，保留原 Owner 的幂等发布与只读远端核对。
- **发现差异**。AI 任务目录嵌入页头移除自返按钮与重复“任务目录”标识；两项业务 Tab 统一为共享下划线样式；查询使用次级按钮。SPA AI 任务列表仍按服务端分页/游标读取，失败/未知统计不补零；审核仍从原路由进入。
- **发现差异**。AI 创建改为紧凑三步导航、左侧配置/右侧参考图与试跑预览、底栏上一步/下一步/取消/已选范围；冻结范围、原始选择引用、排除项、幂等请求与活跃工作离开保护均保留。AI 审核改为左侧候选队列、中间大画布与上一张/下一张、右侧检查栏；服务端 24 张分页、批量、CAS、正式 GT、回执、跨项目/迟到保护保留。自动清洗只统一 fieldset/legend/radio/checkbox/按钮/边框/文字，流程不变。
- **发现差异**。存储重扫 SPA 弹窗重组为“扫描配置 / 差异确认 / 类别映射 / 应用结果”四个区域，不新增后端状态机；外部标注删除清空平台标注、覆盖人工修改、质量报告确认默认仍未勾选，未映射类别阻止确认；原预检、确认、取消、轮询、幂等与映射组件 Owner 保留。
- **发现差异**。共享 PageHeader 支持可选返回与可选徽标/eyebrow；ControlGallery 增加完整按钮状态矩阵（含真实键盘焦点、普通 Dropdown 与危险菜单项）；AI 自动清洗/页头不再使用旧亮蓝或默认链接下划线。未创建第二套 Token 或设计系统。
- **尚未核实**。本会话无图像输入能力；真实 Chrome 125%/150% 仅对 ZIP 映射分页器补了证据，其余新增布局按 100% 视口与几何/DOM 断言验证，不能冒充视觉验收。重型真实训练链、1500+ 任务墙、完整 65 张上传成功/失败链与真实外部发布/硬件现场未在本机执行，CI/现场验收保持 `CI_PENDING` / `VISUAL_NOT_VERIFIED` / 独立授权边界。

## VUE-MIGRATION-24-FRS-FREEZE · 实际失败收口与软件冻结准备（2026-12-17）

- **发现差异（已修复）**。素材库嵌入合同改为当前可访问结构（`section[aria-label="素材库浏览"]` 与“素材状态”Tab），不恢复已移除的重复标题；图库、懒加载、正式 GT/详情断言保持。上传项目切换旧断言不再要求显示隐藏的空进度块，改为断言无旧进度/旧确认数/旧上传按钮，并修复非响应式上传状态导致完成批次“再选一批”不可达的问题；完成批次门槛、身份锁与回执保护保持。
- **发现差异（已修复）**。训练任务墙报告独立 Test 指标在 `.report-scroll` 内；按真实滚动验证指标与身份并保留 `toBeInViewport` 和 1500+ 规模。训练任务内训练报告隐藏内部重复“关闭报告”，只保留 Dialog 标准关闭。素材卡片等高、长状态单行截断；素材详情“编辑标注”使用既有 soft Token；转换详情结果与质量验证均显式展示正式交付准入。
- **保持一致**。无新菜单、业务模块、设计系统或接口；Val/独立 Test 分离、上传/确认 Owner、正式 GT、转换源模型/产物/质量/硬件证据与准入合同均未改变；未新增远端交付版本回退。真实训练/转换/发布/硬件现场仍独立授权。

## 素材库正负样本入口与训练选材

- **发现差异**。Vue 素材库增加「正样本」「负样本」一级切换。主动进入正样本使用正式 GT 的 `sample_kind=positive`。负样本的首屏复用项目公共池，另保留全库已确认负样本入口。原素材库目录仍可看全部、待标注和待审核，公共池原地址及单张、批量转入直达链接继续生效。
- **发现差异**。Vue 训练选材按来源保留独立筛选。训练历史由已有服务端查询和冻结逻辑共同生效。筛选修改后需搜索才能冻结，读取失败时无法基于旧显示冻结或勾选。公共池负样本只在 Train 入口出现。
- **保持一致**。正式标注、AI 审核、上传、公共池分类、成员预检与回执、冻结引用的确认及去重仍由原功能处理。待标注、零框正式确认及训练资格继续分别核验。
- **尚未核实**。生产环境的目录内容、训练副本回收状态和全量 CI 待独立核验。

## 训练选材确认与关闭弹窗

- **发现差异**。选材合并期间关闭弹窗会取消本次浏览器请求并释放草稿操作。之后到达的旧结果不能应用到当前选择。合并失败留在原弹窗显示，原请求身份可用于再次确认和回执核对。
- **保持一致**。正负样本、独立 Test、历史 Train 和增强素材继续走原入口。冻结引用格式、样本角色、回执幂等、项目隔离、取消按钮及 Escape 关闭路径沿用既有合同。

- **发现差异**。公共池手选负样本及明确清空的待应用范围，刷新后可从当前账号、项目、算法和已确认负样本范围恢复。已确认范围在合并完成时更新，旧基线的暂存选择不会覆盖新范围。继续确认时复用原范围的请求身份。

- **发现差异**。训练创建的独立 Test 选材在列表中展示 Train 重叠、训练历史限制、历史证据不足和缺正式标注。逐张确认前再次检查与 Train 的成员重叠，合规零框素材继续可选。
- **保持一致**。公共负样本池的 Train-only 合同、模型独立评测入口、历史素材复用策略及服务端创建准入沿用现有流程。

- **发现差异**。训练创建中 Train 与独立 Test 都以引用冻结时，Test 确认会提交两个冻结引用给原组合 Owner 核对完整成员。冲突留在弹窗，原已确认 Test 范围保留。相同范围复用核验回执，只有原引用的历史草稿也可核对。

- **发现差异**。Test 已确认后应用新的 Train 选材时，复核两组的真实成员。显式范围、单侧冻结及双侧冻结均拦截同一素材重叠，保留原草稿。合法调整沿用原 Test 选择与原创建入口。

## 2026-12-30 · Vue 全站 UI/UX 精细化（样式层，实现 `40f14e8f0`）

- **保持一致**。训练选材 `draftFilters/loadedFilters/appliedFilters`、只读旧行、冻结引用、排除、跨页确认、父窗数量与独立 Test 保护未改；仅调整计数行、只读/沿用提示换行与池卡片表面样式。定向用例 3 passed（含冻结 4 排除 1 重复冻结仍为 3）。
- **保持一致**。算法库卡片轨道/指标/操作、训练三步与最终核验、居中业务弹窗、图片上传 Uppy/回执/用途确认、AI 审核与正式标注、标签、任务与报告、转换/训练环境、存储、平台对接、迁移中心业务 Owner 与字段均未改；代码核对无入口删除或权限变化。
- **保持一致**。ZIP 导入任务区（`UploadTasks.vue` 仍共用原 `.task-section`）本轮未修改，满足用户排除要求。
- **发现差异（样式层，已改）**。训练任务六状态入口改等宽分段且进度阶段/百分比/细条分层；训练创建四模式等宽；训练策略阶段与参数网格；素材卡片底部状态允许换行增高；AI 审核范围两列；标注缩放成组与键帽；多页同类只读统计合并为单面板细分隔；平台对接自动开关网格列覆盖已修正；存储长地址允许局部换行。
- **尚未核实**。本轮未采集逐页真实隔离后端 Chrome 前后截图与 DOM 几何，未复测 1366×768/窄屏/长文本/异常态；`MaterialUpload` 现行上传中隐藏 Uppy 状态栏规则未改，需真浏览器上传场景确认。全部页面视觉验收保持 `尚未核实`，构建与定向 Playwright 仅证明静态构建与既有模拟夹具未回归。

### 接续独立复核（审查 SHA `1b402b53c`）

- **保持一致**。正式浏览器选材使用同一冻结引用与请求身份，排除后父窗数量一致，503 旧行只读。训练四模式、任务六状态入口、算法卡、标注与候选审核入口可达。图片进度和原请求回查、ZIP 正式入口的初始化及上传请求通过隔离复测，实际 ZIP 导入任务区源码与共享样式对比无差异。
- **发现差异**。固定 ZIP 切回随机 Test 后 Val 20% → 1%，两代构建均复现。选材子窗沿用上定位。图片传输期间整条 Uppy 状态栏通过 CSS 隐藏，现有浏览器用例也断言这一状态。三项已列入接续整改，证据索引 `artifacts/test-runs/deepseek-ui-night/1b402b53c/index.html`。
- **尚未核实**。真实受信训练资源下的二次确认、有用途来源的固定 ZIP、完整逐页异常/权限矩阵、现场上传问题及实际 A800 部署条件。

## 2026-12-30 · 三项已取证整改（实现 `22c087cc1`）

- **发现差异（已修复）**。固定 ZIP 往返曾使未编辑的 Val 20% 变 1%。现由 `TrainingCreate.vue` 草稿作用域记忆有效显式比例并在切回非固定模式/同作用域重开时恢复；固定 ZIP 仍提交 `validation_percent:null`、`experiment_percent:null`，独立 Test 仍清理 Test 比例与引用保护。提交字段、空值与省略合同未改；共享 `static/modules/training-draft.js` 未改。
- **发现差异（已修复）**。训练选材子窗由 `top="5vh"` 改为 `align-center`，仅限该实例；保留宽度、最大高度、Body 独立滚动、sticky footer、append-to-body、叠层与焦点顺序。选材 Owner、筛选/生效分离、冻结、排除、跨页确认与 4−1→3 保护保持一致。
- **发现差异（已修复）**。图片上传不再隐藏整条 `.uppy-StatusBar`，仅隐藏内部重复进度视觉并保留容器/Dashboard/原操作；服务端确认进度单一主进度，传输详情保留折叠入口；原 request_id、Web Locks、回查/重试、用途确认与回执合同保持一致。Playwright 暂扣响应场景未能断言「正在确认上传结果」文案，标尚未核实；现场灰按钮保持 `FIELD_PENDING`。
- **保持一致**。ZIP 导入下方「导入任务」区块、共享 `.task-section` 与 `static/` 源码未改；正式 GT、AI 审核、任务安全核心、SQLite Owner、API/权限/路由/菜单/VERSION 未改。

## 2026-12-30 · 前端 CI/P0/上传向导收口（实现 `c4e278575`/`9073d6efb`/`efdff290d`/`241583462`）

- **发现差异（已修复）**。5678ecf03 的 CI 三条断言/样式差异：任务进度测试改按实际渲染阶段+百分比+停止语义分别断言；素材卡状态容器允许换行且内部标签保持不换行；总览主指标恢复既有 28px 合同。菜单、页面职责、业务字段未改。
- **发现差异（已修复）**。素材筛选全选删除曾未绑定选择修订；现提交并校验 `repository_revision`，后端拒绝过期范围（`BATCH_SELECTION_STALE`/409），错误在操作区可见、已选 0 张禁用批量操作。保留原公共池修订、清空项目授权、CAS、冻结计划及正式 GT 生命周期。
- **发现差异（已修复）**。训练鲁棒性显式选材曾读取主冻结日志/可能走合并；现 `explicitOnly` 仅核验并提交显式 IDs（含空选择），不读取主冻结范围/不调用 `selection-union`；跨页移除、请求身份清理与最终确认数口径一并收口。正负样本、Train/Val/独立 Test、历史保护、正式 GT/候选回执 Owner 未改。
- **发现差异（已修复）**。上传目标不可用曾回退 `default_local`；现父/子组件明确阻断并保留重新选择，不发送上传请求。任务中心已上传/已入库移除 200/100 截断，有界回执读取支持尾批续查；失败区分明确拒绝/部分完成/未知并保留原 request_id，不自动重传。ZIP 导入下方原「导入任务」区块与 Uppy/确认/任务中心 Owner 保留。
- **发现差异（已修复）**。训练创建比例校验统一阻断步骤/下一步/回车，独立 Test 选择跨模式保留并重验，忙碌禁止关闭；任务耗时保留秒级；分页失败保留上一成功页/当前详情图，目标页失败可重试；视频切帧区分配置目标/最大数量/预览 5000 张上限/服务端有效上限；诊断成功提示改为成功告警。路由、API 路径/字段/权限、业务弹窗居中、算法库卡片定位未改。
- **保持一致**。#12 `positiveOnly` 仅作为默认筛选与零选择确认开关保留，未收窄合法正负混选合同；正式样本角色/资格仍由服务端与既有负样本池/审核回执 Owner 判定。
- **尚未核实**。现场上传灰按钮 `FIELD_PENDING`；真实网络延迟“正在确认上传结果”未单独取证；#19 部分状态未做跨 Owner 完整验收；X01/X02/X11 仅只读审查（`artifacts/test-runs/deepseek-ui-night/241583462/conversion_readonly_audit.md`），未改转换/发布/硬件能力；真实硬件/生产 `HARDWARE_PENDING`/未验证。

## 2026-12-30 · 数值验证引用 / 素材修订 / X01-X02 / X11（`52f9cbf76`、`b810c63c5`、`3fbda1856`、`063982de0`）

- **发现差异（已修复）**。数值验证辅助任务按普通转换合同检查导致合法历史引用阻断整类芯片删除核验；现按 `execution_mode` 与权威父转换记录/不可变请求证据补足归属并关联稳定芯片引用，历史 payload/摘要/任务结果不改，冲突/越界/跨项目 fail-closed 保留诊断。
- **发现差异（已修复）**。素材全选未绑定列表修订；现 `/materials/ids` 携带 `expected_revision`，列表缺修订或响应不一致阻止全选并提示刷新重选，删除预检/确认继续传递原修订、排除集合、冻结计划/凭据；菜单/页面/删除 Owner 未改。
- **发现差异（已修复）**。交付预检未绑定当前 artifact 身份、SHA 冲突仍可附件、旧硬件 metadata 可显示已验证；现预检绑定权威转换记录与 manifest/输出摘要，身份冲突关闭正式启用和附件许可，保留合法原始权重/未验证附件；硬件只显示当前制品可复验证据；模型下载校验上传对象大小/SHA；既有普通下载/打包/外发身份门禁保留。
- **发现差异（已修复）**。算法版本最终 INT8 可绕过显式检查进入 live 校准准备；现最终精度/资源解析后统一 409 阻断，合法非版本路径与显式拒绝保留。
- **保持一致**。未改菜单/页面职责、API 路径/字段/错误语义、SQLite Owner、TaskRepository/Scheduler/Worker 安全核心、删除/改挂/版本退役门禁、VERSION 或受保护文档；P0-03/04/05/统一权限仅待确认方案，未实施；现场灰按钮 `FIELD_PENDING`，真实硬件/生产未验证。
