# P0-D 算法版本回退与跨平台资产退役｜专项设计 v2（2026-12-02）

> 基线：`a3a5125c2fcfdf0d189ac0a1f0183ff668ef38e7`｜分支：`feature/external-algorithm-publishing`｜VERSION：`42.24.592`
> 状态：**D1 只读预检已实现**；D2–D12 未实施；HTTP 409 保持；真实新畅联/OSS/GPU/生产 = NOT_VERIFIED。

## 0. 产品规则（2026-12-02 用户硬性追加，优先于早期示例）

- **只允许逐级回退**：目标必须是「权威版本排序中的上一相邻存续版本」。V5→V4 允许；V5→V3/V2/V1 一律禁止。
- 需要更早版本时必须**逐次**执行：先完成 V5→V4 的完整跨系统退役并确认完成，再单独发起 V4→V3。
- 上一版本存在但不可用（模型不可用/安全资格不足/权重未就绪/身份无法证明）→ **阻止**，不得跳过它找更早版本。
- 没有上一版本 → 禁止回退。排序歧义或完整性无法证明 → fail-closed。
- 不得用版本号减一、字典序、列表展示顺序或推断 current 作为权威依据。
- 标准示例（V1–V5，current=V5）：退役 V5、删新畅联 V5 及权重、清理 V5 专属 OSS、current 切 V4、V1–V4 与共享资产保留、审计保留。
- 已退役版本的名称/编号/身份**不复用**（设计建议，待用户最终确认）。
- 区分三个身份：`current_version_id`（持久化指针）、`latest_version_id`（最新创建）、`effective_training_base_version_id`（训练继承基座）。回退后是否默认继承 V4、可选 V3 的规则**待用户确认**，D1 不改变训练继承代码。

## 1. 调用链（真实代码，`a3a5125c`）

### 1.1 回退
```
POST /api/v12/projects/{p}/algorithms/{a}/versions/{v}/rollback
 → AlgorithmCatalogService.v12_rollback_version                  L864 校验/409
 → algorithms.rollback_algorithm_version                        L386
    ├ CAS：expected_current != current → 409
    ├ choose_iteration_base(strict_latest) + dependency_check
    ├ remote_delete(...)                                        **L438（早于持久化）**
    ├ operation 构造                                             L440
    ├ store.rollback_version(...)                               L455（指针+版本行+operations 同事务）
    └ purge_version(OSS 对象→行) → 发布记录 → 版本目录 → 转换产物退役
```
### 1.2 直接删除版本
```
DELETE /api/v12/projects/{p}/algorithms/{a}/versions/{v}
 → v12_delete_version                                          L816 校验/409
 → algorithms.delete_algorithm_version                         L462
    ├ CAS 同上（`if persisted_current and persisted_current != expected`）
    ├ remote_delete(...)                                        **L530（早于持久化）**
    ├ operation 构造                                             L532
    ├ store.delete_version(...)                                 L547
    └ cleanup（同上）
```
### 1.3 远端调用者清单（不得绕过）
`delete_version_for_rollback()` 仅被上述两个入口调用；`external_algorithm_publish` 的其他远端方法（list/get/publish）不删除。**新增任何远端删除必须走退役 Saga**。

## 2. 既有能力与复用

| 能力 | 位置 | 复用结论 |
|---|---|---|
| 外部退役 409 保护 | `algorithm_catalog_service` L795/816/864 | 保持，D12 才讨论解除 |
| CAS 回退/删除 + 引用检查 | `algorithms.rollback_algorithm_version` / `delete_algorithm_version` | D4 复用并改指针来源 |
| 操作审计数组 | `algorithm_sql_store` L1094 `version_operations` | D2 复用；长期 Owner 见 §9.4 |
| OSS 清理 | `ModelArtifactService.purge_version` L2542、`retry` L2698 | D5 复用，不新建 |
| 清理重试 | `retry_algorithm_version_cleanup` | D9 复用 |
| 发布映射 | `ExternalPublicationRepository` | D3/D8 复用 |
| 原子指针 CAS | `attach_version_if_current`（两库） | D4 复用 |

**实施前必解缺陷**：①L438/L530 远端先删；②无算法级 revision/gate；③缓存无引用回收；④无 tombstone；⑤回退/删除仍用 `resolve_current_version_id` 推断（§6）。

## 3. 新畅联接口合同（来源：仓库内 Apifox 汇总文档，非原始条目的逐字段复核）

| # | 项目 | 结论 | 依据 |
|---|---|---|---|
| 1 | 删除版本接口 | **CONFIRMED** | `GET /internal/algorithm/algorithm-version/remove/{algoVersionIds}`（L112/L138） |
| 2 | 删除 Weight 接口 | **CONFIRMED** | `GET /internal/algorithm/algorithm-weight/remove/{weightIds}`（L105/L169） |
| 3 | 删版本级联删权重 | **CONFIRMED**（文档明示） | L160、L326 |
| 4 | 必须先删权重再删版本 | **NOT_DOCUMENTED** | 级联已覆盖，无需前置 |
| 5 | 稳定 ID | **CONFIRMED**：`algoVersionId` / `weightId` | 同上；平台已持久化 `external_algo_version_id` |
| 6 | 重复删除行为 | **NOT_CONFIRMED / NOT_DOCUMENTED** | 不得假设幂等 |
| 7 | 对象不存在语义 | **NOT_CONFIRMED / NOT_DOCUMENTED** | 不得以 200 判定成功 |
| 8 | 删除后可查询 | **CONFIRMED 可查询**（`listByProduct`/`listByAnalysis`/`listAll`，L141-143） | 需平台保证分页完整性；`listByProduct` 与分页 `list` 不可混同 |
| 9 | 幂等键/条件删除/并发保护 | **NOT_DOCUMENTED**（不据此断言服务器不支持） | 文档未见相关字段 |
| 10 | 权限/状态/引用限制 | **NOT_CONFIRMED** | 异常一律 fail-closed |
| 11 | 删除接口方法 | **CONFIRMED：GET 且有副作用** | 仅后端受控调用，禁止浏览器直连与自动重试 |

**未证实**：删版本是否物理删除 OSS 对象（`filePath` 指向的字节）。对外必须区分「记录删除」与「物理删除」。

## 4. revision 与 mutation gate 分离（D0-R2）

| 机制 | 职责 | 生命周期 |
|---|---|---|
| 算法级 `algorithm_revision` | **检测**冲突（CAS 比较基准） | 每次聚合写入 +1，持久 |
| 持久化 mutation gate（`gate` 记录：`operation_id/token/reason/created_at`） | **阻止**冲突写入与新引用准入 | PREPARED 创建，COMPLETED/人工关闭时释放 |
| Worker lease + `fence_token` | 单写者所有权、接管 | 每次推进续租，过期可接管 |
| Tombstone（§7） | 防重建 | PREPARED 建立，永久保留 |

**revision 本身不能阻止写入**：必须先取 gate，再以 revision CAS 提交；只有 revision 没有 gate 等于"事后发现冲突"。

### 4.1 必须参与 gate 的写入入口（真实清单，非七个代表函数）
1. 训练创建 / 输入冻结（`training_create_service`、`TRAINING_PREPARE` 子任务写入）。
2. Durable 训练归档（`training_tasks._finalize_completed_job`）。
3. Legacy 训练归档（`app.py::_v48_archive_training_version_locked`）。
4. 模型导入（`model_artifacts.upload/ensure_uploaded`，写 Artifact 行）。
5. 手动外发发布（`external_algorithm_publish.publish`）。
6. 自动外发发布（`request_external_auto_publish_*` 触发的后台任务）。
7. 版本回退（`rollback_algorithm_version`）。
8. 版本删除（`delete_algorithm_version`）。
9. 外部同步（`external_algorithm_platform.sync_external_history`）。
10. 转换创建（`conversion_management_service` 创建 job/写转换产物）。
11. 转换产物归档/上传（Artifact 写入、`external_conversion_imports` 来源标记）。
12. 上传重试与恢复 Worker（`ModelArtifactService.retry`、cleanup outbox、`retry_algorithm_version_cleanup`）。

### 4.2 跨存储准入协议
`TaskStore`、`ArtifactStore`、`PublicationStore` 各自是独立 Owner，算法 revision **不能**自动覆盖它们：
- 写入前：读 gate（只读、无锁）→ 有 gate 且不属于本操作 → `RETIREMENT_IN_PROGRESS`，拒绝。
- 本操作：取 lease → 写入各 Store（各 Store 自己的幂等/CAS 不变）→ 写算法聚合（revision CAS）→ 成功或回滚。
- 恢复：以 `operation_id + stage` 重放；各 Store 写操作必须幂等或以 `artifact_id`/`publication_key` 为自然键。
- 无法证明幂等的 Store 写入：只允许在 `PREPARED` 之前完成，或记录 `pending_steps` 由恢复 Worker 逐个确认。

## 5. 远端不可撤销请求（D0-R3）

```
PREFLIGHTED
→ PREPARED：持久化 {operation_id, fence_token, algorithm_revision, expected ids,
   remote_target {version_id, weight_ids}, send_authorization {issued_at, nonce}, stage}
→ SEND_AUTHORIZED：写"发送授权"并提交（此后崩溃也证明"可能已发出"）
→ 发送远端删除（单次；HTTP 客户端与代理禁止自动重试）
→ REMOTE_RETIRE_UNKNOWN：只读回验证（全量分页、按稳定 ID、连接身份匹配）
→ 证明已删 → REMOTE_RETIRED；证明仍在 → 允许受控重试（仅当原请求不可能仍在执行）
→ 无法判定 → 人工处理（不自动重发）
```
- **发送前崩溃**：未写 `SEND_AUTHORIZED` → 可安全重来。
- **发送中/响应丢失**：`SEND_AUTHORIZED` 已持久化 → 视为"可能已发出"，只查询。
- **租约过期/接管**：新 owner 先用旧 token 的 `SEND_AUTHORIZED` 做只读验证；**不得**重发。
- **旧 Worker 仍可能发送**：新 owner 在 gate 内写入自己的 token 后，旧 Worker 的持久化写入被 token 拒绝；但**已发出的远端请求无法撤回**，只能靠查询收敛。
- **远端查询不完整**（分页截断/连接失败）：不得判定"仍存在"，只能 `UNKNOWN`。
- **迟到响应**：只追加到不可变审计证据（`remote_receipts[]`），不得改变权威状态。
- 明确：本地 fencing **不能**约束新畅联服务器已收到的请求。

## 6. 严格持久化指针（D0-R6）

- `algorithms.rollback_algorithm_version` 仍用 `resolve_current_version_id()` 推断当前版本；SQLite/PG `rollback_version` 仍为 `if persisted_current and persisted_current != expected`（空指针时放行）。
- **D2/D4 必须统一**为：`expected != persisted_current` 且 `expected` 只能来自持久化指针；推断值仅用于展示。
- D1 已输出 `persisted_current_version_id` 与 `inferred_current_version_id`，并标注后者**不是 CAS 证据**；推断值不参与授权。

## 7. Tombstone（D0-R4）

| 状态 | 何时建立 | 行为 |
|---|---|---|
| `RETIRING` | `PREPARED` | 阻断该版本参与训练基座选择、发布、转换来源；同步不得重建为有效版本 |
| `REMOTE_RETIRED` | 远端删除已证明 | 对外版本列表标记退役；仍阻断重建 |
| `RETIRED` | 本地完成 | 长期保留；名称/编号/身份不再分配 |

- UNKNOWN、部分失败、人工处理期间：**不得**自动撤销 tombstone。
- 取消：仅在 `PREPARED` 之前允许（无副作用）；之后只能收敛或人工。
- 永久证据：`operation_id / token / revision / 远端回执 / 删除对象清单 / 操作者 / 时间` 不可变保留。

## 8. OSS 对象身份与共享安全（D0-R5）

对象身份 = `storage_source_id + bucket + object_key + (object_version_id 若可用) + artifact_id`。
- **SHA256 相同不能证明是同一物理对象**（不同 bucket/来源可同内容）。
- 删除对象前需同时证明：①该对象的所有 Artifact 引用只剩本次退役版本；②无活动/冻结任务引用；③无「删除预约」冲突。
- 并发三角风险（检查无引用 → 新引用建立 → 删除）：必须用**对象级引用准入**：新引用在建立前读退役 gate/tombstone 并登记 `object_reference_intent`；退役对同一 `(storage, bucket, object_key)` 持 `object_retire_lock`，两者互斥。
- 任何一项无法证明 → **保留对象**，只解引用，并记录 `unproven_objects[]`。
- 下载缓存 `external_weight_downloads/<scope>/<weight_id>/<content_key>/` 同样按引用计数回收，规则同上。

## 9. 持久化退役状态机（D0-4 更新为逐级回退）

```
REQUESTED → PREFLIGHTED → PREPARED(gate+tombstone RETIRING) → REMOTE_SEND_AUTHORIZED
 → REMOTE_RETIRE_UNKNOWN → REMOTE_RETIRED
 → LOCAL_SWITCH_PENDING → LOCAL_SWITCHED(算法 revision CAS，current=Vprev)
 → ASSET_CLEANUP_PENDING → CLEANED → COMPLETED
异常：FAILED_RETRYABLE / BLOCKED(引用·共享·人工) / REMOTE_RETIRED_LOCAL_CONFLICT
```
| 场景 | 处理 |
|---|---|
| 远端已删、本地 CAS 失败 | `REMOTE_RETIRED_LOCAL_CONFLICT`；禁止重删；人工确认后推进或补偿 |
| 远端超时但已删 | 查询证明后视为已删 |
| 版本删、部分权重存在 | `weight_residue[]`，按 id 补偿（先证归属） |
| OSS 部分失败 | 保留 Artifact 行 + `cleanup_pending`，可重试 |
| Worker 任意阶段崩溃 | 按 stage 恢复；`PREPARED` 前无副作用可重来 |
| 重复提交 | `operation_id` 幂等键 + `(algorithm, retired_version)` 唯一 |
| 并发训练归档/发布/转换 | gate 拒绝或 revision CAS 冲突 → `FENCED` |
| 共享文件 | 只解引用 |
| 迟到上传/归档 | tombstone + revision 拒绝 |
| 连续回退（V5→V4→V3） | 前一次 `COMPLETED` 前禁止下一次（§0） |

### 9.4 `version_operations` 是否长期 Owner（方案比较）
| 维度 | 算法聚合 JSON（现状） | 独立审计表（候选） |
|---|---|---|
| 事务一致性 | 与指针同事务 ✅ | 需跨表事务/两阶段 ❌ |
| 恢复扫描 | 需读全算法聚合 ❌ | 索引扫描 ✅ |
| 规模 | 随操作增长拉大算法读取 ❌ | 可控 ✅ |
| 迁移成本 | 0 | 需迁移 + 双写窗口 ❌ |
**结论**：D2–D9 用聚合 JSON + 索引字段；当单算法 operation 数 > 200 或聚合读取 p95 退化时，D11 评估独立表。本轮不新增表。

## 10. 前端（后续阶段）

当前版本仅提供「回退至上一版本」；确认框展示当前版本与**唯一**目标、将退役版本、外部 Weight 数、OSS 产物数、活动任务、共享引用、风险；不提供任意历史版本下拉。上一版本不可用 → 显示具体阻断原因并禁用；前一次退役未完成 → 禁用下一次回退。执行异步（`operation_id` 轮询持久化阶段），不做长阻塞请求。D1 不新增前端入口。

## 11. D1–D12 阶段与依赖（D0-R9）

```
D1 只读预检 → D2 持久化意图(gate+tombstone) → D4 并发控制/指针 CAS ⇄ D8 退役闸门
 → D3 远端 Mock 执行 + D9 故障恢复 → D5 资产清理 → D6 缓存回收 → D7 转换历史退役
 → D10 前端 → D11 API/权限 → D12 解除 409（单独授权）
```
| 阶段 | 目标 | 主要文件 | 前置 | 测试 | 闸门 |
|---|---|---|---|---|---|
| D1 ✅ | 只读预检 + 逐级回退判定 | `version_retirement_preflight.py` | — | 22 条单测 | 无副作用 |
| D2 | 意图持久化：gate/tombstone/`SEND_AUTHORIZED` | 两库 + `algorithms` | D1 | 崩溃点注入（未发远端） | 双库一致 |
| D4 | 指针 CAS 统一（去掉推断） | 两库 + `algorithm_repository` | D2 | 空指针/冲突矩阵 | 双库 |
| D8 | tombstone 防重建（同步/发布/训练基座） | 外部同步、发布、基座解析 | D2 | 重建拒绝矩阵 | 全链路 |
| D3 | 远端删除 + 读回（Mock） | `external_algorithm_publish` | D2/D8 | 超时/已删/仍在/不完整 | 无真实调用 |
| D9 | 故障恢复 12 场景 + 接管 | `algorithms`、cleanup | D2–D8 | 故障注入 | 双库 |
| D5 | OSS/Artifact 清理 + 共享保护 | `model_artifacts` | D1/D4 | 共享/独占/失败重试 | 资产 |
| D6 | 下载缓存引用回收 | 下载服务 | D5 | 共享保留/独占回收 | 资产 |
| D7 | 转换历史退役标记 | `conversion_management_service` | D5 | 历史保留/产物不可用 | 转换 |
| D10 | 前端「回退至上一版本」 | 算法库版本页 | D9 | Playwright | 前端 |
| D11 | API/权限/幂等 | `algorithm_catalog_api` | D9 | 隔离/重复提交 | API |
| D12 | 解除 409（灰度） | L795 改 Saga + feature gate | D1–D11 | 全链路 Mock | 全部 |

## 12. D1 实现（本轮）

`platform_core/version_retirement_preflight.py::retirement_preflight()`：纯只读，返回
`persisted_current_version_id / inferred_current_version_id（非 CAS 证据）/ authoritative_previous_version_id /
requested_target_version_id / rollback_target_is_previous / retirement_version_id / retirement_external_version_id /
external_weight_ids / artifact_ids / object_keys / shared_object_evidence / active_references /
evidence_complete / blockers / warnings / preflight_passed / execution_enabled=false / http_409_protection=true`。

阻断码：`ALGORITHM_NOT_FOUND`、`PERSISTED_CURRENT_MISSING|INVALID`、`EXPECTED_CURRENT_MISMATCH`、
`VERSION_ORDER_UNKNOWN`、`NO_PREVIOUS_VERSION`、`CROSS_VERSION_ROLLBACK_FORBIDDEN`、
`PREVIOUS_VERSION_UNAVAILABLE`、`CURRENT_VERSION_DELETE_FORBIDDEN`、`RETIREMENT_VERSION_REQUIRED|NOT_FOUND`、
`VERSION_IN_USE`、`ARTIFACT_OWNERSHIP_UNPROVEN`、`REMOTE_IDENTITY_MISSING`、
`ASSET_EVIDENCE_UNAVAILABLE`、`REFERENCE_EVIDENCE_UNAVAILABLE`、`PUBLICATION_EVIDENCE_UNAVAILABLE`。
**不写库、不建 gate/tombstone/lease、不改指针、不建删文件、不调用远端/OSS。**

## 13. 验收矩阵（含逐级回退）

| # | 场景 | 预期 |
|---|---|---|
| 1 | V5→V4 | 预检通过（execution_enabled=false） |
| 2 | V5→V3 / V2 / V1 | `CROSS_VERSION_ROLLBACK_FORBIDDEN` |
| 3 | 仅 V1 | `NO_PREVIOUS_VERSION` |
| 4 | 上一版本不可用 | `PREVIOUS_VERSION_UNAVAILABLE`（不跳过） |
| 5 | 版本号不连续 | 按权威排序判定上一版本 |
| 6 | 排序歧义 | `VERSION_ORDER_UNKNOWN` |
| 7 | expected 过期 | `EXPECTED_CURRENT_MISMATCH` |
| 8 | 持久化 current=NULL | `PERSISTED_CURRENT_MISSING`，推断值不授权 |
| 9 | 直接删除当前版本 | `CURRENT_VERSION_DELETE_FORBIDDEN` |
| 10 | 活动训练/转换引用 | `VERSION_IN_USE` |
| 11 | 共享 OSS 对象 | 记录证据，不清算对象 |
| 12 | 归属不明资产 | `ARTIFACT_OWNERSHIP_UNPROVEN` |
| 13 | 证据查询失败 | 对应 `*_UNAVAILABLE`，不当作无引用 |
| 14 | 项目隔离 | `ALGORITHM_NOT_FOUND` |
| 15 | 远端映射缺失 | `REMOTE_IDENTITY_MISSING` |
| 16 | 无写入 | 业务数据与文件字节不变 |
| 17 | 409 保持 | `http_409_protection=true` |
| 18 | 任何预检 | `execution_enabled=false`，无操作 ID |

## 14. 风险与未确认

1. 删除接口 GET+副作用、无幂等键、无条件删除（NOT_DOCUMENTED）。
2. OSS 物理删除语义未证实。
3. 回退默认基座规则（继承 V4 还是可选 V3）待用户确认。
4. `version_operations` 规模与读取成本（§9.4）。
5. 跨 Store 准入需各 Store 提供幂等键；缺幂等的写入只能前置到 PREPARED 之前。
6. 真实环境、硬件、生产部署引用核验：NOT_VERIFIED。

---

## 15. 第二轮审计修正（2026-12-02，以下条目覆盖上文对应段落）

### 15.1 跨 Store mutation admission（覆盖 §4.2）

**问题**：§4.2 的"只读 gate + 事后 revision CAS"仍有 TOCTOU——写入方读到无 gate 后、落库前，退役方进入 PREPARED。

**修正：预约（reservation）与 gate 在同一持久化 Owner 上原子互斥**
1. 普通写入：先在算法聚合事务内插入 `mutation_reservation{reservation_id, writer, kind, steps[], expires_at}`，
   同事务做 revision CAS；发现 `RETIRING` gate 或退役操作 → `RETIREMENT_IN_PROGRESS`。
2. 退役 PREPARED：**同一事务**内写 gate + tombstone，并校验不存在未过期预约；存在则 BLOCKED 或等待其完成/过期。
3. 双方都在同一算法行上做条件写入（SQLite `BEGIN IMMEDIATE`，PostgreSQL `SELECT ... FOR UPDATE`），
   因此不存在"先读后写"窗口；revision CAS 只是第二道检测闸，不是互斥手段。
4. 预约必须声明目标 Store 与自然键（`artifact_id`/`publication_key`/`job_id`）；跨 Store 失败按 `steps[]` 幂等重放，
   全部 done 才释放；无法证明幂等的写入必须前置到 PREPARED 之前。
5. 已存在未过期预约 → `MUTATION_RESERVATION_ACTIVE` 阻止进入 PREPARED。

### 15.2 对象身份（覆盖 §8 首段）

**物理对象身份** = `storage_source_id + bucket + object_key + (object_version_id 若可用)`；
**引用身份** = `artifact_id`（不进入物理身份）；`sha256` 是内容属性，**不是**对象身份。
未来对象级准入以物理身份为键，可跨算法、跨项目识别共享；artifact 仅是引用之一。

### 15.3 操作持久化 Owner（覆盖 §9.4）

**修正错误前提**：同一 SQLite/PostgreSQL 数据库中的操作表与算法表**可以同事务提交**，不存在必然的两阶段提交。

| 维度 | 算法聚合 JSON（现状） | 同库独立操作表（候选） |
|---|---|---|
| 事务原子性 | 同事务 ✅ | 同库同事务 ✅ |
| 唯一约束 | JSON 内自校验 ⚠️ | `UNIQUE(algorithm_id, retired_version_id)` ✅ |
| 恢复扫描 | 读全聚合 ⚠️ | `WHERE stage IN (...)` 索引 ✅ |
| lease CAS | 读改写整个 JSON ⚠️ | `WHERE lease_token=? AND lease_expires_at<?` ✅ |
| tombstone 长期保留 | 与算法同生命周期 ⚠️ | 独立保留/可归档 ✅ |
| 聚合读取性能 | 随操作增长 ⚠️ | 不影响 ✅ |
| SQLite/PG 对等 | 同一 JSON 语义 ✅ | 同构 DDL + 合同测试 ⚠️ |
| 迁移兼容性 | 无需迁移 ✅ | 一次性新增表 + 回填（非破坏性）⚠️ |

**结论**：D2 引入同库 `version_operations` 表并与算法表同事务；JSON 数组保留为只读历史。
判据不是"200 条"，而是恢复扫描、lease CAS 与唯一约束是否需要索引支持。本轮不实施迁移。

### 15.4 D1 实现与第二轮整改对应

- 权威排序：仅用声明的业务版本号（`version_no`/`external_version_no`），严格数值点分格式；
  尾零归一（`4.0 == 4.0.0`）；缺失、不可解析、重复 → `VERSION_NUMBER_INVALID|DUPLICATE`；
  **不使用**名称、展示顺序、创建/完成时间消除歧义。
- 请求身份：`mode=confirmed` 必须提供 `expected_current_version_id` 与 `target_version_id`（回退）或
  `retirement_version_id`（删除）；缺失/空白 → `REQUEST_IDENTITY_INCOMPLETE`；算法身份不符 →
  `ALGORITHM_ID_MISMATCH`；版本记录缺 ID 或 ID 重复 → `VERSION_RECORD_INVALID|DUPLICATE`。
- 模型可用性：本地目标必须真实存在、可训练、后缀为 `.pt/.pth`、大小 > 0；外部 PT 必须
  `pretrained_ready` + 64 位 SHA256 + 大小 > 0，若本地有文件则校验大小与摘要（≤64MB 才计算摘要）。
- 共享对象：注入 `list_object_references`，按**物理身份**（storage+bucket+key）比对，
  区分 `EXCLUSIVE/SHARED/UNKNOWN`；未提供适配器或查询失败 → `UNKNOWN` + `OBJECT_REFERENCE_UNKNOWN` 阻断。
- 外部身份：版本 `external_version_id` 与 publication `external_algo_version_id` 必须一致，product 一致性、
  Weight 所属版本一致性均校验；缺失/冲突阻断，不算入可清理对象。
- 证据适配器：`list_frozen_task_references`、`list_incomplete_retirements`、`list_cache_references`、
  `list_deployment_references` 缺失即阻断（`*_UNAVAILABLE`），空列表才表示"已检查且无引用"。

---

## 16. 预约过期与恢复合同（D0 最后一项修正，覆盖 §15.1 的过期处理）

**核心事实：预约过期 ≠ 写入者停止 ≠ 副作用停止。** 因此 PREPARED 不得仅凭 TTL 释放闸门。

预约状态：

| 状态 | 含义 | 对 PREPARED 的影响 |
|---|---|---|
| `ACTIVE` | 写入者持有且未过期 | **阻断**（等待完成或超时） |
| `EXPIRED_UNRESOLVED` | TTL 已过但未证明该写入者的所有副作用已收敛 | **阻断**（不得当作已释放） |
| `RECONCILING` | 有 Worker 正在按 `steps[]` 核验/补偿 | **阻断** |
| `RELEASED` | 所有 step 已确认 `done` 或明确 `not_applied`，且算法 revision 与预期一致 | 允许进入 PREPARED |

规则：
1. TTL 到期只把预约标记为 `EXPIRED_UNRESOLVED`，不删除、不释放。
2. 收敛必须由 `RECONCILING` 的 Worker 对每个 step 做**主动核验**（Artifact/Publication/Task 按自然键查询），
   得出 `done` 或 `not_applied`；无法判定 → 保持 `EXPIRED_UNRESOLVED` 并转人工。
3. 旧 Worker 在 `EXPIRED_UNRESOLVED`/`RECONCILING` 后仍不得获得新写入授权：写入前必须持 `ACTIVE` 且 token 匹配。
4. 已发出的远端请求：本地 token **无法**撤销，只能读回验证；预约/租约都不作为"远端已停止"的证据。
5. 跨 Store 部分写入：按 step 恢复或核验，未完成前不进入 `RELEASED`。
6. 禁止仅凭 TTL 删除预约并放开退役闸门；`RELEASED` 必须有操作者/Worker 与证据记录。

## 17. D2 实施合同（准备，不含生产代码）

### 17.1 持久化 Owner

| 概念 | Owner | 位置 |
|---|---|---|
| Retirement Operation | 新表 `algorithm_version_retirements` | 同库（SQLite `algorithm_migration` 管理的库 / PostgreSQL `w5_algorithm`） |
| Mutation Reservation | 同表（`reservation_json`）或独立 `algorithm_mutation_reservations` | 同库 |
| Gate / Tombstone | 同表字段（`gate_state`, `retiring_since`, `retired_external_version_id`） | 同库 |
| Remote Receipt | `remote_receipts_json`（只追加，不可变） | 同库 |
| 历史 `version_operations` JSON | 保留只读 | 算法聚合（不迁移、不改写） |

**SQLite DDL（提议）**
```sql
CREATE TABLE algorithm_version_retirements(
  operation_id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  algorithm_id TEXT NOT NULL,
  action TEXT NOT NULL,                 -- rollback | delete_version
  retirement_version_id TEXT NOT NULL,
  external_version_id TEXT NOT NULL DEFAULT '',
  expected_current_version_id TEXT NOT NULL DEFAULT '',
  expected_algorithm_revision INTEGER NOT NULL DEFAULT 0,
  stage TEXT NOT NULL,
  fence_token TEXT NOT NULL,
  lease_owner TEXT NOT NULL DEFAULT '',
  lease_expires_at TEXT NOT NULL DEFAULT '',
  reservation_json TEXT NOT NULL DEFAULT '{}',   -- {state, writer, steps[], expires_at}
  plan_json TEXT NOT NULL DEFAULT '{}',          -- 不可变计划
  remote_receipts_json TEXT NOT NULL DEFAULT '[]',
  last_error TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  UNIQUE(algorithm_id, retirement_version_id, operation_id)
);
CREATE INDEX ix_ret_stage ON algorithm_version_retirements(stage);
CREATE INDEX ix_ret_lease ON algorithm_version_retirements(lease_expires_at);
```
**PostgreSQL 对等**：同表同列（`TEXT→text`，`INTEGER→integer`），`UNIQUE(algorithm_id, retirement_version_id, operation_id)`，
额外 `CHECK (stage IN (...))`；主键 `operation_id`。项目隔离通过 `project_id` 前导条件 + 现有 admission 校验。

幂等身份：`operation_id`（客户端幂等键）+ 唯一约束 `(algorithm_id, retirement_version_id)` 用于"同一版本只能有一个活跃退役"。

### 17.2 必须在同一事务内完成的动作
1. 申请操作（插入 operation，stage=REQUESTED）。
2. 重复提交判定（同 `operation_id` 直接返回；同 `(algorithm, retirement_version)` 已有活跃操作 → 409）。
3. 预约准入（插入/更新 reservation，校验 gate）。
4. PREPARED 准入（gate 校验 + reservation 校验 `ACTIVE/RELEASED` 语义 + 算法 revision 比较）。
5. gate 建立 + `RETIRING` tombstone 建立 + stage=PREPARED。
6. 状态迁移（stage 更新必须与 lease token 条件更新在同一事务）。
**D2 不发出任何远端删除请求**，不写 Artifact、不写 Publication。

### 17.3 迁移设计（只设计）
- Schema 版本：沿用 `algorithm_postgres_schema` 的 `version` 机制递增一版；SQLite 使用现有迁移入口。
- 向后兼容：新表为纯增量，不改算法表结构（revision 列仍由 D4 引入）；旧 `version_operations` JSON 不迁移、只读。
- 旧数据：无回填（历史退役从未发生）；仅当存在 `version_operations.completed` 时生成只读 tombstone 视图，不写回。
- 升级/回滚边界：升级幂等；回滚只允许在无活跃退役操作时执行（检测 `stage != COMPLETED` → 拒绝回滚）。
- 新旧进程混用：旧进程不写新表但可能写算法聚合；D2 的 gate 校验在**新**写入路径生效，旧进程写入靠 D4 的 revision 列检测。
- cutover admission：复用现有 `admit_cutover`，新表随同一迁移创建；PG 写入仍要求 admission。

### 17.4 D2 验收矩阵
| # | 场景 | 预期 |
|---|---|---|
| 1 | 重复申请（同 operation_id） | 返回同一操作，不新增行 |
| 2 | 并发申请（同算法同版本） | 唯一约束冲突 → 409，仅一条活跃 |
| 3 | 申请后 current 变化 | PREPARED 拒绝 `ALGORITHM_VERSION_CONFLICT` |
| 4 | 跨版本回退 | 预检拒绝；D2 不创建操作 |
| 5 | 同算法互斥 | 第二个申请阻断 |
| 6 | 不同算法 | 互不影响 |
| 7 | 不同项目 | 隔离，互不可见 |
| 8 | 未完成操作存在 | 阻断新申请 |
| 9 | 有效预约 | 阻断 PREPARED |
| 10 | 过期未收敛预约 | 阻断 PREPARED（§16） |
| 11 | 原子事务故障（提交前崩溃） | 无残留 gate，可安全重来 |
| 12 | 重启恢复 | 按 stage 恢复，不重复不可逆步骤 |
| 13 | SQLite / PostgreSQL | 同合同同结果 |
| 14 | 远端调用次数 | 0 |
| 15 | HTTP 409 | 保持 |

## 18. Codex 接续验证（2026-12-02）

起始提交为 `07187ea5e75d2b75f6489b63fccb9ac0fe98f568`。本阶段仍需完成 R1–R6 的安全验收，才能进入 D3/D9 的隔离执行和恢复测试。SQLite 定向测试覆盖了已落地变更。真实隔离 PostgreSQL 通过了 7 项定向用例，并单独验证了发布登记、预约释放及发布和资产拒绝路径。GitHub CI 仍待推送后按准确 SHA 核验。

| 工作包 | 状态 | 已落地和剩余验收 |
|---|---|---|
| R1 | PARTIAL | `e0461a91`、`48202a1a`。SQLite 退役连接和准备事务持有切换锁，发布登记及资产查询走算法 Provider，PG 查询和预约使用 Admission 写事务。已存在的 SQLite 项目无法读取权威状态时拒绝写入。未初始化且无项目元数据或目录源的旧独立调用仍沿用兼容路径。完整发布和资产 Service 的副作用覆盖待完成。 |
| R2 | PARTIAL | `ExternalPublicationRepository.ensure_publication` 仍只保护登记步骤。`ExternalAlgorithmPublishService._publish_under_version_fence` 后续上传、Weight、远端调用及回写仍需绑定完整生命周期和恢复证据。资产写入目前有准入检查，仍需建立涵盖存储副作用的预约。 |
| R3 | PARTIAL | `002641b5`、`1d29aea3`、`e4649f36`。通用迁移不能建立初始 PREPARED，双库准备事务要求预检捕获的 revision 和有效期，历史删除只验证历史目标和当前指针。旧 Store.prepare 及预检证据来源的唯一可信签发仍待收口，尤其是外部发布、资产和引用变化。 |
| R4 | PARTIAL | `7c8dcda9`、`e71dab21`。合法聚合重建保留 revision，批量写入拒绝活动 Gate 和墓碑身份，版本写入拒绝重绑已退役外部 ID。外部主数据同步、恢复入口和发布权威身份写入墓碑的覆盖仍需验证。 |
| R5 | PARTIAL | `002641b5`、`a83e3230`、`8a1f5efc`。发送授权后保留 UNKNOWN 路径，Gate 由阶段派生，过期预约不可正常完成，接管要求新 token，`not_applied` 不能证明退役阶段成功。仍需逐阶段绑定真实记录、严格验证预约证据及迟到回执。 |
| R6 | PARTIAL | 已追踪下列入口。任务受理、恢复和独立业务副作用仍需纵向验证。 |
| D3 / D9 | NOT_STARTED | R1–R6 安全门槛未达到。后续范围为隔离 Fake 执行、UNKNOWN 查询收敛、Worker 接管及权威本地切换，止于资产待清理。 |

### 18.1 真实入口覆盖

| 业务 | 实际调用 | 当前准入及证据 | 验证 / 剩余事项 |
|---|---|---|---|
| 手动、自动及重试发布 | `ExternalAlgorithmPublishService.publish → _publish_under_version_fence → ensure_publication` | Provider Gate / Tombstone，登记预约。现有发布状态和 Weight 记录尚未绑定完整预约。 | SQLite 发布所测路径通过。PG 发布登记和预约已做本地冒烟，完整发布及并发待验。 |
| Weight 确认、重绑 | `ExternalPublicationRepository._refuse_retired_publication_key` 通过发布键取得项目、算法、版本 | Provider Gate / Tombstone。后续副作用仍需预约和回执归属。 | SQLite 拒绝用例通过，PG 服务待验。 |
| 资产登记及上传 | `ModelArtifactService.register_version_metadata / ensure_uploaded → ModelArtifactRepository.upsert / patch` | Provider Gate / Tombstone。存储写入与登记回执的统一预约待补。 | SQLite 墓碑和权威库故障拒绝通过，PG 资产登记拦截已做本地冒烟，完整上传待验。 |
| 训练创建、继承与冻结 | `app._enqueue_explicit_training_locked → prepare_training_create_admission` | 退役预约与 Task 受理的原子衔接尚未核实。 | SQLite / PG 纵向待验，含恢复。 |
| 训练归档 | `TrainingHandler._finalize_completed_job → attach_version_if_current`、`app._v48_archive_training_version_locked` | 已有双库提交 Gate / Tombstone 检查。 | SQLite 目录归档已验，Durable 和 Legacy 全流程预约与证据待验。 |
| 外部同步及 PT | `external_algorithm_platform.py` 的 `sync_external_algorithms`、版本 `attach_version / patch_version`、PT 下载后的 `patch_version` | 版本写入在权威 Provider 内校验。同步及下载阶段的副作用证据尚未闭合。 | SQLite 版本重绑拦截和 PG 目录层定向通过，服务纵向待验。 |
| 转换、数值及板端验证受理 | `conversion_management_service.py` 的 `_v39_create_deploy_job_under_version_fence`、`_create_rknn_hardware_test`、`v39_create_numeric_validation` | 现有入口直接调用 `shared_task_repository().create(TaskRecord.new(...))`。需要在准备写入前取得权威预约，并以既有 Task 记录及请求身份收敛，单次 Gate 读取无法覆盖这段竞态。 | 业务层适配待实现。若最终必须更改 Task 安全核心，则需要专项授权。 |
| 算法维护及快照 | `AlgorithmSqlStore / PostgresAlgorithmRepository` 的 `replace_all / patch_algorithm / delete_algorithm`，退役 Service 和 `prepare_retirement / _prepare_locked` | Gate 和版本墓碑在目录写事务中校验。历史版本删除和回退目标校验已收敛，恢复及历史快照的纵向覆盖待验。 | SQLite 与真实隔离 PG 的选定用例通过。 |

### 18.2 阶段与保护

| 阶段 | 状态 |
|---|---|
| D0 设计、D1 只读预检 | PASS（既有设计与只读合同） |
| D2 持久化准入、D4 版本 CAS、D8 多入口防复活 | PARTIAL |
| D3、D9 | NOT_STARTED |
| D5、D6、D7、D10、D11 | NOT_STARTED（本轮范围外） |
| D12 | DISABLED |

新畅联接口语义以第 3 节文档边界为准。真实删除顺序的适用条件、重复请求幂等性、缺失响应和可据以证明已删除的查询结果仍需正式联调确认。保持 HTTP 409 和 `RETIREMENT_STATE_PRESENT`。UAT-01～08 与 EXT-01 另行实施。

## 19. 独立审计整改接续（2026-12-02）

- G0 已修复。转换引用测试通过正式 Provider 建立算法和版本，保留 409、引用错误码和目录保留断言。修复 SHA `d9d5078f370e06c3f92941c1eb662e47df6d3158` 的两个 Control Plane Job 各 505 项通过。
- R1 / R2 已收紧。版本资产和发布登记缺少权威目录即拒绝。手动和自动发布经 `publish → _publish_under_version_fence → _publish_reserved`，一次预约覆盖登记、上传、外部版本、Weight 和本地确认。独立资产写入及上传也使用权威预约。UNKNOWN 或无持久确认的结果保留预约。独立 Weight 审查、远端主动核对和既有未收敛发布的恢复释放仍需接续。
- R3 / R5 已收紧。双库旧项目准备入口拒绝无签发预检，签发的进程内证据绑定不可变快照。在当前项目建立保护须使用现有 revision、有效期和邻接事务。版本预约完成还验证预约 ID、token、项目、算法和版本。业务方从已持久的发布或资产记录签发证明。跨存储引用变化与预检的最后一次校验、危险阶段证据、过期/接管及结果未知的完整恢复仍未闭合。
- R4 / R6 已收紧。主数据同步跳过活动 Gate，历史同步遇到已退役版本会继续导入存续版本。SQLite 纵向测试验证持久 V5 墓碑、相邻切换至 V4、输入仍列出 V5 时仅同步 V1–V4，以及基于 V4 的后续归档 CAS。训练创建/冻结、下载归档、转换受理和恢复的完整纵向链仍待实现。
- SQLite 与 API 定向通过。真实隔离 PostgreSQL 通过 4 项定向测试，并验证发布登记、资产登记和更新的证据实际落库。正式 PostgreSQL Cutover 阻断保持。D3/D9 仍为 NOT_STARTED，D12 为 DISABLED。

### 19.1 剩余工程边界

转换普通请求在 `_v39_create_deploy_job_under_version_fence` 受理前可以发生可移植物化，旧远程分支还启动独立线程。板端路径 `_create_rknn_hardware_test` 存在 `publish=False` 后单独入队，数值验证另有 `v39_create_numeric_validation`。这些入口需要覆盖准备写入、可选存储物化和真实 Task 记录之间的预约与核对，不能仅在任务入队前读一次 Gate。本轮保持既有 Task 安全核心。独立 Weight 审查与远端主动核对需要同等生命周期保护，且不能把正在核对的旧请求合并成新的发送许可。

## 20. G0-R2 与 R-FINAL 接续（2026-12-02）

- 起点 `37ce745d`，代码候选 `34a868b2`。原 9 个回归为权威夹具缺失。修复同时保留本地资产 PENDING、共享对象、路径/链接、删除失败重试及芯片映射审查断言。中间 SHA `c7e613a5` 的两个 Contract Job 暴露共享夹具重复建算法，已在 `c8ba6632` 修正。定向本地 10 通过、1 个已有 Windows 符号链接权限跳过。
- 发布、资产登记和上传在副作用前持久化预约授权，并核验 owner、token、版本和有效期。迟到版本回执无法回写权威版本，过期 Worker 无法发起 Weight。未核验授权阻止重复发送和释放。重新接管核对租约会轮换 token。逐步骤日志继续使用已有 evidence 字段。
- PREPARED 在权威事务比对预约水位。测试证明已完成的资产与数值验证任务会使旧预检失效，即使算法 revision 未变。数值验证受理绑定输入冻结、持久 Task 和 request 回执，未改 Task 安全核心。跨 Store 未受预约保护的变化仍待接入。
- 剩余门槛为独立 Weight/远端主动核验和旧 UNKNOWN 的实际读回释放、危险阶段的可信证据，以及训练冻结、普通/旧远程转换、板端和下载归档等受理链。D3/D9 为 NOT_STARTED，D12 为 DISABLED。

## 21. RET-01～RET-04 实现合同（2026-12-05，起点 `2d7a62c4`）

- **证据声明化（RET-01）**：`version_retirement_asset_evidence` 定义 `ReferenceIndexEvidence(rows, complete, scope, reason, require_generation, diagnostics)` 与 `ProductionBlockedReference`。`EXCLUSIVE` 只在索引 `complete=True`（且要求世代时 `sha256+size` 齐备）时成立；部分枚举一律 `UNKNOWN`。对象身份仍为 `storage_source_id + bucket + object_key`，另记录 `generation`。
- **部署引用**：`version_retirement_deployment_evidence.internal_deployment_references` 完整枚举平台 `deploy/jobs/*/job.json`（超过上限报 incomplete，不当作无引用）；板端/客户侧部署无可靠清单，统一 `EDGE_BOARD_DEPLOYMENTS` = `PRODUCTION_BLOCKED`，预检保持阻断并输出 `production_blocked_references`。
- **远端适配（RET-02）**：`external_retirement_adapter.ChangLianRetirementAdapter` 冻结连接指纹/产品/分析/版本/Weight；读回先用 `listByProduct`+`listByAnalysis`+分页走查（声明总量不一致即 UNKNOWN），再核对 Weight 残留；`send` 只对冻结 ID 发一次请求，不假设级联（`weight_removal_contract_verified` 默认 False）。真实新畅联仍 NOT_VERIFIED。
- **恢复语义（RET-03）**：派发证据写入 `remote_receipts`（`send_state=FAILED|UNPROVEN`）；读回证明仍存在 → `MANUAL_INTERVENTION_REQUIRED/REMOTE_RETIRE_NOT_EFFECTED`；Weight 残留 → `REMOTE_WEIGHT_RESIDUE`；`REMOTE_SEND_AUTHORIZED` 的恢复入口**只读不重发**。
- **正式受理（RET-04）**：`version_retirement_admission.RetirementAdmissionService` 由服务端重新签发 Confirmed 预检并比对 `algorithm_revision + preflight_digest`，UUID4 作为幂等键，PREPARED 与 Task 半提交由 `recover_pending_admissions` 收敛。生产 `app.py` 工厂返回 `None`，路由一律 409 `EXTERNAL_VERSION_RETIREMENT_DISABLED`；**D12 未解除**。
- 仍未闭合：真实远端删除/Weight 级联联调、真实 OSS/NAS 对象证据、板端部署清单、PostgreSQL 侧受理链。对应状态 `PRODUCTION_BLOCKED` / `NOT_VERIFIED`。


