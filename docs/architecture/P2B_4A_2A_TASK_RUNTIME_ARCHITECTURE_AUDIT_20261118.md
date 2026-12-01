# P2B-4A-2A Task Runtime 调度架构边界审计

日期：2026-11-18。性质：源码审计、建模与后续设计，非实施验收。

## 0. 基线、范围和证据等级

- 本地HEAD和fetch远端均为 `a3afdc0a18661e0b77a33555f846f231e58180c8`，分支 `feature/external-algorithm-publishing`；VERSION `42.24.592`。起点工作区干净。
- 核心证据：`task_worker.py`；`platform_core/task_runtime/{repository,fenced_repository,scheduler,worker,worker_instances,public,query_api,process_control,sqlite_busy}.py`；`task_node_assignments.py`、`agent_execution.py`、`node_agent_executor_loop.py`、`node_agent_executor_runtime.py`、`node_agent_training_runtime.py`、`gpu_resources.py`、`worker_supervisor.py`；训练/素材任务生产者和OS Supervisor入口按相关调用追踪。
- 本文行号绑定上述SHA。事实与目标设计分开；下文SQL为现有语句的等义摘录，不是新SQL实施。没有读生产数据库，没有运行新测试、压测或临时代码实验；已有测试只阅读覆盖，不冒充本轮执行结果。未实测的锁时长/执行计划/SQL总数不编造。
- 只新增本审计文档；代码修改NO、提交NO、Push NO、生产操作NO。未改其他工作树、测试、CI、Schema、VERSION；无临时诊断文件需要清理。

## 1. 当前真实架构

```mermaid
flowchart TD
  API[API / 业务任务生产者] --> TR[TaskRepository / tasks.sqlite3]
  API --> AS[ArtifactStore / 冻结payload与产物]
  WS[worker_supervisor / roles=all分离进程] --> TW[task_worker.py]
  TW --> WI[WorkerInstanceService / 实例租约]
  TW --> LS[每个Worker的Scheduler]
  LS --> F[AssignmentAware + FencedTaskRepository]
  F --> TR
  LS --> GPU[NodeScopedGPUResourceManager]
  GPU --> TR
  LS --> WC[WorkerContext / 执行租约]
  WC --> H[各TaskHandler]
  H --> P[本地Runner / 绑定进程]
  WC --> TR
  LS --> RP[进程reaper + Fenced恢复]
  RP --> TR
  API --> AL[CentralTaskAllocator]
  AL --> AT[task_node_assignments / 同一SQLite]
  AL -.抢占和恢复直接写Task.-> TR
  AG[NodeAgentExecutorLoop / HTTP控制面] --> AE[AgentExecutionService]
  AE --> AL
  AE --> AT
  AE --> TR
  AE --> F
  AG --> RR[Remote Runner / 本地进程证据]
  RR --> OS[可选受保护OS Supervisor边界]
```

**系统不是一条“Claim→Assignment→Agent→Worker→Supervisor”的统一串行链。** 本地执行不经过Assignment；远程执行先预留Assignment，再独立申请Execution Lease。roles=all的Worker Supervisor位于Scheduler进程外层；远程受保护OS Supervisor是特定显式路径，不能把所有Runner都描述成已经统一交由它启动。节点配置要求保护时，直接Popen路径被gate拒绝（node_agent_training_runtime.py:1510起）。

OS Supervisor还需区分协议与实际执行后端：os_supervisor_service.py:80起dispatch会核peer UID和协议；health中的通用launch/stop/central_recovery_allowed仍为false，CPU pilot能力取决于已配置backend，不能把存在类或协议等同已完成全平台受保护进程迁移。os_supervisor_cpu_systemd.py的launch/inspect/request_stop等按unit/invocation核对，不能降级为裸PID kill。

当前是单一任务存储、多入口调度/生命周期实现。多个本地Scheduler共享数据库；远程Agent轮询可触发中央自动分配。没有看到第二份独立Task数据库/队列真相，但“只有一个Scheduler类拥有全部调度决策/状态写入”不符合现状。目标的“唯一调度权威”应解释为唯一可复用的策略/命令合同，而不是把多Worker强行改成单进程或建立新中心服务。

## 2. 创建到完成与异常调用链

### 2.1 创建与本地执行

业务API/原生产者（例如material_batches.py:2358、annotation_task_service.py、训练Prepare链）构造TaskRecord、冻结payload → 原ArtifactStore → TaskRepository.create(:311)。create先准备任务日志/AI检索元数据，再在BEGIN IMMEDIATE中INSERT Task；不是先公开Task再补必需日志。QUEUED由SQLite持久化，未发现数据库通知驱动的统一唤醒总线。

task_worker.py:113创建AssignmentAwareFencedTaskRepository、ArtifactStore，注册真实Handler/能力；WorkerInstanceService.acquire(:150)领取实例身份租约；task_worker.py:210构造Scheduler。roles=all(:88起)通过run_isolated_all_roles拆为training/background子进程，非增加第二套执行内核。

Scheduler.serve_forever(:356) → run_once(:250) → _reap_before_claim(:109) → GPU.refresh → repository.claim_next → WorkerContext → 租约续期线程 → handler.run/recover → assert_current_execution → finish。空闲以原poll_seconds=.25等待；Busy原退避和confirmed deadline保持，不在本轮改变。Handler仍同步占用这个Scheduler工作循环，实例/任务续期与维护用已有线程。

attempt>1或有checkpoint时走handler.recover，而不是让recovery凭空发布成功。finish可以是终态或AWAITING_CONFIRMATION，不能把所有Handler结果都概括为成功。retry保留task_id、清旧执行身份，attempt不归零，下次claim才递增（repository.py:1650）。

### 2.2 远程执行

Node心跳node_agent.py→node_agent_runtime.collect/build/send→service_nodes持久化能力/资源证据；AgentExecutorLoop.run_once(:205) HTTP claim_assignment → AgentExecutionService.claim_assignment(:625) → allocator.claim_for_node。仅配置opt-in自动分配且在线Agent有能力时，空claim触发assign_next(agent_only=True)，再claim。

Assignment CLAIMED仍不让Task运行。Agent本地校验runner可执行→client.start_execution→AgentExecutionService.start_execution(:701)：锁外读payload/预检身份与准备远程payload，锁内校验Assignment token/TTL、节点token/在线/能力、Task QUEUED；同事务Task CAS→RUNNING、attempt+1、产生独立Execution token，消费Assignment→RELEASED。RemoteExecutionLease.from_start_response读取execution.generation，而非assignment.generation（node_agent_executor_runtime.py:约90起）。

Runner执行原训练/转换等协议，HTTP heartbeat/日志/结果回执→AgentExecutionService._owned_execution(:1000)校验节点与Fenced.assert_execution→Fenced heartbeat/finish。Agent自身不连接共享Task SQLite；其workdir/进程证据是恢复凭据，不是第二Task Truth。远程模型/输入/产物经原传输Owner，不能把它们混入Scheduler事务。

### 2.3 异常矩阵

| 事件 | 原路径与结果 | 不可简化的边界 |
|---|---|---|
| QUEUED/待审核取消 | request_cancel(:1226)在writer中直转CANCELLED | 原审阅/GT语义不重写 |
| 正在运行取消 | RUNNING→CANCEL_REQUESTED；Scheduler/Runner确认停止后finish | finalizing_commit拒绝取消；不能收到请求就清资源 |
| Handler失败/环境或硬件阻断 | Scheduler._finish_error_or_cancel先核执行权和进程清理，再finish对应状态 | 清理未知时保留执行资源 |
| 短Busy/长Busy | sqlite_busy/WorkerContext按已确认租约预算重试；不能确认续期时fence并停绑定进程 | 不把暂时SQLite不可用直接当业务FAILED |
| 本地租约到期且精确进程活着/无法检查 | Fenced恢复stage hold，GPU独占延长 | 必须PID/create_time/hash，不凭PID或TTL回收 |
| 本地精确进程消失/身份不匹配 | RUNNING→QUEUED，CANCEL_REQUESTED→CANCELLED；旧token失效 | PID复用不是终止新PID的许可 |
| Agent失联/执行lease到期 | recovery_blocked_remote_agent_unverified，保留GPU/资源 | 中央不能用TTL证明远端已停止 |
| Assignment claim TTL到期、尚未执行 | claim_for_node将CLAIMED回ASSIGNED并换token再claim | 不是Task重试，也不增加attempt |
| Agent启动恢复 | node_agent_training_runtime._recover_persisted_processes(:272)与workdir证据检查；不确定则撤销ready/阻断 | 不能清掉唯一活进程证据后接受新任务 |
| 被抢占任务恢复 | _resume_ready_preemptions_in(:485)在前抢占任务终态后重排已取消victim | 这是Task生命周期写入，非单纯Assignment查询 |

## 3. Scheduler 职责矩阵

| 职责 | 当前Owner/委托 | 判断 | 目标Owner |
|---|---|---|---|
| 唤醒/轮询/退避 | serve_forever、原stop Event | 合理；非数据库通知 | Scheduler loop |
| 候选查询/水合 | TaskRepository.claim_next | Scheduler仅调用；SQL不在Scheduler | CandidateQuery（Repository内部） |
| Admission | GPU manager prepare/admit、Fenced/Assignment admission包装 | 组合合理，政策和最终裁决需分开 | Admission.prepare + transaction decision |
| Claim | Repository/Fenced/Assignment链 | 唯一持久化裁决合理，边界过大 | ClaimPipeline调用Repository原子命令 |
| Recovery | _reap_before_claim+claim内恢复+Handler.recover | 编排和状态裁决混在不同层 | RecoveryCoordinator编排/Repository提交 |
| Assignment | 不由本地Scheduler执行；CentralTaskAllocator | 不能误报已在Scheduler收口 | 同Task Runtime政策下的AssignmentAllocator |
| Worker创建 | task_worker/worker_supervisor；Scheduler建WorkerContext和续期线程 | Scheduler不是Worker进程工厂 | 启动组合层/ExecutionRunner |
| Heartbeat/Finish | Scheduler续期/收尾，WorkerContext和Fenced实际写 | 过多执行细节使Scheduler难独立演进 | ExecutionRunner/LeaseGuard |
| Process管理 | Scheduler清理编排，WorkerContext/ProcessController执行 | 身份保护合理；收尾职责偏重 | ExecutionRunner/ProcessGuard |
| 资源管理 | Scheduler触发refresh/assignment；GPU owner决策 | 不应将硬件策略扩入loop | 原GPU/Node资源Owner |
| 数据库访问 | 经Repository，Scheduler未直接写SQL | 保留 | Repository facade |
| 业务状态转换/结果解释 | run/recover、异常分类、三元outcome、取消/训练收尾 | 并非纯调度循环，建议拆执行编排 | TaskHandler业务决策+Lifecycle命令 |

结论：Scheduler有执行运行时过重的问题，但没有凭此把整个Repository/Allocator实现复制进Scheduler。应抽内部执行Runner而非再写一套调度服务。14个方法的数量不是问题证据，混合的租约线程/进程停止/业务收尾才是。

## 4. Repository 职责矩阵

AST静态盘点：TaskRepository直接定义41个方法，Fenced子类14个，AssignmentAware再覆盖claim。TaskRepository继承InferenceResourceMethods，不能把41理解为全部职责总数。除Task写权威外还直接涵盖AI检索统计/backfill、workspace/material source guard和部署成对任务事务。

| 域 | 当前主要函数 | 目标边界 |
|---|---|---|
| canonical持久化 | create/get/_connect、Task字段/原子状态写 | 必须保持一个Repository facade、同库同事务Owner |
| Query | list(:584)、queued_candidates(:567)、resource_queue_position(s) | TaskQuery内部模块；读投影不是新任务库 |
| Claim | claim_next(:799)及admission回调 | Claim命令/候选查询拆内部职责，外部签名兼容 |
| Lifecycle | heartbeat/bind/finish、request_cancel、retry、review/resume/finalization | Lifecycle内部事务方法，不让各Service自行拼SQL |
| Recovery | release_expired、_release_expired_in、stranded preparation等 | Recovery准备与事务提交分开，保持单写Owner |
| Worker Runtime | worker_instances由服务用Repository._connect访问 | 独立身份/心跳服务，共享存储边界要显式 |
| Resource | GPU schema/触发器、InferenceResourceMethods | 原资源Owner通过同事务接口，不建立新预约真相 |
| Assignment | 主要在CentralTaskAllocator，不是Repository内部 | Assignment记录Owner可独立；Task状态写必须经同事务命令 |
| 业务投影/检索补偿 | annotation stats/backfill、deployment pair、workspace guard | 逐域内部拆分，不能把领域细节继续塞进通用Task类 |

**Repository已过胖，必须内部模块化，但不能先按文件数拆开事务。** 目标是唯一连接/事务单元和命令权威，不是“只能一个Python类里出现SQL”。当前Allocator/AgentExecution直接使用私有_connect并写tasks，已超出清晰Repository API边界，应收口为可组合原子命令，而非另建Task表。

## 5. Claim Call Graph（含18项问题答复）

```text
Scheduler.run_once
  _reap_before_claim -> Fenced.reap_expired_processes（查询后关闭连接，再OS terminate）
  GPUResourceManager.refresh（硬件采样在writer外）
  AssignmentAware.claim_next -> assignment_guard.prepare透传
    Fenced.claim_next
      _inspect_expired_processes（关闭读连接后OS inspect，完整键ContextVar）
      TaskRepository.claim_next
        非空kinds检查；空则return
        C1: BEGIN IMMEDIATE
            _release_expired_in
            SELECT candidate.* ... fetchall()  [无LIMIT，无keyset]
            COMMIT / close
        for candidate:
            Python capability过滤
            prepare(candidate)                [writer外，真实GPU payload路径]
            Cn: BEGIN IMMEDIATE
                新now；_release_expired_in
                SELECT当前QUEUED及kind/payload_ref/resource_key/capabilities复核
                resource active/remote hold检查
                fenced_admission -> assignment_guard -> GPU admit
                拒绝: 条件UPDATE stage/resource_wait_reason -> COMMIT
                接受: UPDATE tasks WHERE task_id AND status=QUEUED
                      status=RUNNING、lease_token、attempt+1
                      SELECT结果 -> COMMIT
                并发变化/资源忙: ROLLBACK
      finally reset _PROCESS_OBSERVATIONS
```

| 问题 | 基线结论 |
|---|---|
| 候选位置/全量/LIMIT/keyset | repository.py:821–840，在初始writer内SELECT candidate.*、fetchall；无LIMIT、无OFFSET、无keyset |
| 排序 | priority ASC、queue_rank DESC、created_at ASC、task_id ASC；资源位置不是Worker下一领取顺序 |
| 能力过滤/水合 | 全量SQLite Row先取出；required_capabilities逐条json.loads在writer外；并非所有候选都先构造TaskRecord，仅成功claim结果_from_row |
| Payload | prepare在:848、writer外；GPU prepare_admission读取payload，准备结果传入最终admit |
| Admission/资源检查 | 最终admit在writer内，GPU表/预约、Assignment/hold检查也在锁内；GPU硬件probe在refresh的writer外 |
| fallback I/O | GPUResourceManager.admit(:484)在未收到prepared标记的其他调用路径仍有artifacts.read_json回退；生产Scheduler已透传prepare，不能误报当前主路径每次都锁内读payload |
| SQL/连接数量 | 无重试、k个进入第二阶段候选：基类1+k个连接及BEGIN；Fenced另加1个观察连接；Scheduler reaper再加1。capability不匹配不新增writer，首次成功后停止 |
| 一次claim SQL总数 | 分支相关，不能给固定数字；Fenced无过期行/无候选、非空kinds：观察1 SELECT，初始事务BEGIN+过期SELECT+GPU DELETE+候选SELECT+COMMIT，合计6条、2连接（不含PRAGMA）。每进入第二阶段增加BEGIN/恢复查询与DELETE/状态与资源读取/admission SQL/提交或回滚；hold和过期行另增UPDATE |
| N+1/线性事务 | 是候选相关事务/查询放大；k越大，最多1+k次writer，且每次再做全局过期恢复；不等同每行必有1事务，也不等同已证实生产延迟 |
| CAS与重查 | :857重查QUEUED和不可变字段；:898 UPDATE WHERE task_id/status=QUEUED且rowcount=1；writer串行使并发Worker不能都成功领取同一行 |
| lease/fencing | 新执行原子换token、attempt+1；已有活跃资源/remote hold/admission重新核验；还未有新execution lease的QUEUED候选不是用旧lease_token作CAS。后续更新由token+attempt+TTL fencing |
| 优先级并发变化 | 重查未对比priority/queue_rank/created_at；候选间顺序是初始读取顺序，payload期间promote可能影响下一轮而非当次完整重排序。不能承诺线性化的全局最优领取 |
| 多Worker/多Scheduler | 持久领取依赖同SQLite writer+状态CAS，保护单任务不重复claim；不保证多个调度者的吞吐、公平性和硬件快照绝对实时。跨节点由Assignment/Execution CAS补充，不以单Scheduler对象数量证明安全 |

原claim索引(status,priority,created_at,task_id)缺queue_rank和kind，不能完全覆盖实际排序/筛选；resource索引(resource_key,status,lease_expires_at)。本轮未执行EXPLAIN，不把“索引列不完全匹配”写成已测的全表扫描或具体排序耗时。

## 6. Recovery Call Graph与重复性

```text
Scheduler._reap_before_claim
  -> reap_expired_processes [所有生产非空Handler路径保留]
  -> release_expired       [仅空Handler/未声明claim内恢复的旧Repository]
AssignmentAware.claim_next -> Fenced.claim_next
  -> _inspect_expired_processes (writer外)
  -> TaskRepository.claim_next
      -> 初始txn._release_expired_in
      -> 每个候选payload后txn._release_expired_in
显式维护/API -> release_expired -> 观察 -> txn恢复
Scheduler获得attempt>1/checkpoint -> Handler.recover (业务恢复，不是lease恢复)
Agent claim_for_node -> Assignment claim TTL重置 -> _resume_ready_preemptions_in
manual assign_next/preempt_for -> _resume_ready_preemptions_in/抢占状态写
Agent启动 -> _recover_persisted_processes/本地workdir检查
Worker实例续期失败/停止 -> fence当前context + terminate_bound_process
Task准备补偿 -> settle_stranded_training_preparations / review、resume等特定命令
```

P2B-4A-1A已删除正常路径Scheduler外层重复release；本轮不能把旧链条继续当现行缺陷。候选循环中的重复_release_expired_in仍存在且可能增加写竞争，但它也负责捕捉payload期间新到期的任务：**属于重复工作与必要安全复核重叠，不能直接删。** reaper是终止进程，observe是观察终止后的状态，writer复核是身份键匹配；三者不等价。

Fenced._release_expired_in(:339)会全量读当时过期的RUNNING/CANCEL_REQUESTED。观察key包含task_id、attempt、token、expiry、PID/create_time/hash；错配unknown，不在writer里探进程。alive/unknown/remote Agent延长GPU独占预约；只有已知gone才清执行身份重排/取消。持锁期间hold UPDATE与GPU清理仍随过期行数增长。不能把取消请求、业务checkpoint恢复、Assignment TTL、远程stop proof统一成一个“TTL到期就QUEUED”的函数。

建议的最终Recovery Owner是Task Runtime内部RecoveryCoordinator：收集时间点/身份证据、规划恢复类别，Repository同事务执行条件命令；ProcessController只负责OS事实，Allocator只提交抢占/Assignment意图。保留独立最终重查，不用跨周期旧观察缓存冒充事实。初始与候选后复核是否可局部化须另专项证明，不包含在2B首批。

## 7. Assignment与Execution Lease分离

| 身份 | 真正含义与Owner | 证据 |
|---|---|---|
| assignment.generation | 某task的分配历史版本，MAX+1；重分配递增 | task_node_assignments.py:1162 |
| assignment lease_token/TTL | Agent暂占ASSIGNED→CLAIMED预留的权限；未开始Task执行 | claim_for_node:1225、CAS:1287 |
| tasks.attempt | Task每次成功开始执行的代数；本地claim和远程start各自原子+1 | repository:898、agent_execution:918 |
| execution lease_token/TTL | 当前执行写权限；续期/finish必须核验 | Fenced.assert_execution/heartbeat/finish |
| worker_id | 执行身份，本地Worker id或agent:node_id；不是Assignment generation | AgentExecutionService._owned_execution:1000 |
| process identity | PID/create_time/hash，对本机进程绑定/停止负责，不替代token | WorkerContext.bind/terminate、ProcessController |
| fencing | task+token+attempt+有效TTL、Node/Assignment身份与事务CAS共同约束 | 本地Fenced/AgentExecution |

已检查的远程start返回execution.generation=int(task.attempt)，assignment.generation独立返回；RemoteExecutionLease只从execution字段构造generation。没有发现这些路径把assignment.generation赋给tasks.attempt。该结论限定审计路径，不是对任意历史制品的全量证明。Fenced的generation参数有兼容optional形式，生产WorkerContext始终传execution_generation；旧测试/普通TaskRepository兼容入口不能代表生产同等强fencing。

## 8. CentralTaskAllocator边界与候选扫描台账

**它不是第二份Task Truth，但已经承担第二处候选选择/节点Admission政策和部分生命周期写入。** assign_next本身只INSERT Assignment；preempt_for(:674/783)将RUNNING改CANCEL_REQUESTED；_resume_ready_preemptions_in(:485/519)将已取消victim重排QUEUED。另有AgentExecutionService.start_execution直接写Task CAS。应明确收口政策与状态命令，不能仅改名“Allocator”就认为边界正确。

| 查询 | WHERE / 排序 | LIMIT / Cursor | 索引/水合/锁 |
|---|---|---|---|
| 本地claim候选 | QUEUED、kind、NOT EXISTS资源活跃；priority/rank/time/id | 无LIMIT、无cursor | idx_task_claim不含rank；writer内Row全量fetchall |
| 普通任务list | project/kind/status可选；created_at/id DESC | 1–100、limit+1、二字段keyset | 原project索引；只读、仅可见页TaskRecord；不能拿此cursor用于调度 |
| queued_candidates证据 | 全局QUEUED；priority/rank/time/id | 无LIMIT | 只读全量TaskRecord；跨资源exact证明需要完整性，不能直接截断 |
| WAITING_RESOURCE | 不是TaskStatus；QUEUED且stage=resource_waiting | 仍参加claim扫描 | 资源等待也可重复admit/条件更新，未有独立等待队列 |
| WAITING_NODE | 不是TaskStatus枚举；等待节点表现为QUEUED/Assignment/等待原因 | 不存在统一独立WAITING_NODE任务表 | 不凭UI文字虚构状态机 |
| Agent自动候选 | QUEUED六类kind、无active Assignment、区分legacy | 每SQL LIMIT64、完整四字段keyset、eligible每组最多8 | writer外读Rows→TaskRecord→payload/合同/affinity预检 |
| 自动候选总预算 | 非legacy while持续翻页；legacy training:auto一poll一页并轮转 | **每页有界，非legacy单poll总量无硬上界** | SQL分页不是总成本上界；不得把当前称为完整bounded pipeline |
| manual assign_next | 全局QUEUED、无active Assignment，同调度排序 | 无LIMIT/keyset | 最终writer内fetchall和逐Task/Node循环 |
| Agent节点候选 | enabled、connection_mode、heartbeat、能力交集 | 无固定node LIMIT | service_nodes表读、Python JSON/评分；每节点active计数产生候选×节点查询 |
| claim_for_node | 当前node ASSIGNED + Task QUEUED，同调度排序 | LIMIT1；空poll LIMIT1 hint | 锁外hint；非空writer内TTL恢复/再查/CAS |
| lease/process recovery | active且expiry<=now；updated_at/task_id排序 | 无LIMIT/keyset | 完整恢复集合，受安全合同约束，不直接截断 |
| preemption recovery | WAITING_CANCEL JOIN incoming/victim | 无LIMIT | writer内全量遍历，Task生命周期写入口 |

Assignment表主键为(task_id,generation)，另有idx_task_node_assignment_active部分唯一索引，限制每task最多一个ASSIGNED/CLAIMED。节点索引为(node_id,state,assigned_at,task_id)，preemption索引为(state,incoming_task_id,victim_task_id)；它们不是GPU UUID唯一索引。分配在writer中计算MAX generation+1并INSERT，claim为generation/state CAS，远程start再以token/generation/node/state CAS消费；不能以“先查不存在”替代这些数据库约束。

Agent preflight已有能力/严格node affinity过滤，并在最终BEGIN IMMEDIATE里逐ID重查QUEUED与无active assignment、当前节点能力/在线、容量和资源，不能把preflight当授权。每组≤8 ID减少最终Task集合，但_task_node_capability、remote_contract、connection_mode、requested_node/device会重新调用Artifact读取，仍存在writer内文件I/O（task_node_assignments.py:1067–1120）。非Agent人工分配还可writer内全量Task×Node工作。

GPU预留：_assigned_gpu_ids(:422)包括活跃Assignment和agent节点上已RUNNING/CANCEL_REQUESTED对应的历史分配，防止简单丢失“Assignment消费后仍运行”的占用。它收集的是cuda设备ID，_selected_gpu(:573)按ID排除，uuid只入快照。**未实现这里的UUID级去重证明。** node_agent_training_runtime.py:1002起会对已分配/解析UUID不一致报GPU_IDENTITY_MISMATCH，但不能把执行前校验当作分配阶段UUID唯一约束。索引重排、重复UUID报告以及同节点Local Worker+Agent的资源域重叠需专项验证；本轮不因静态疑点宣称已发生GPU重复分配，也不默默改资源策略。

## 9. SQLite Transaction Map（红色为锁内成本风险）

连接isolation_level=None；无显式BEGIN的单条UPDATE是autocommit事务，不能统称为“没有事务”。_connect的PRAGMA/Busy策略及GPU触发器为既有合同。

| 路径 | BEGIN/SELECT/写入/结束 | 锁内与锁外 |
|---|---|---|
| create(:311) | BEGIN IMMEDIATE→INSERT tasks→COMMIT | 日志/AI payload检索准备在锁外 |
| claim初段(:819) | BEGIN IMMEDIATE→恢复→SELECT全候选→COMMIT | 🔴 writer内全量fetchall；候选Python能力与prepare在之后锁外 |
| claim逐候选(:850) | BEGIN IMMEDIATE→恢复→重读QUEUED/资源/fence/admission→UPDATE CAS attempt/token→SELECT→COMMIT；冲突ROLLBACK | 必需最终裁决；🔴每候选全局恢复和资源循环；生产GPU prepare已锁外 |
| release_expired | writer外观察→BEGIN IMMEDIATE→SELECT过期行→hold/恢复UPDATE→DELETE非hold过期GPU→COMMIT | OS inspect/terminate在锁外；🔴锁内过期集合可增长 |
| Fenced heartbeat/bind | 单UPDATE CAS(有效lease/token/optional generation)→另连接get | 不做OS probe；Trigger随lease刷新GPU预约 |
| Fenced finish | 单UPDATE CAS状态/结果/清lease→另连接get | gpu_task_release触发器随同事务释放不再归属/终态的预约；不直接以远程TTL释放 |
| cancel(:1226) | BEGIN IMMEDIATE→SELECT status/stage→UPDATE CANCELLED或CANCEL_REQUESTED→COMMIT；finalization拒绝 | 不在此直接杀进程，不消除remote hold |
| retry(:1650) | 单UPDATE WHERE terminal→QUEUED/清执行字段→get | attempt不重置；是CAS型生命周期命令 |
| assignment final(:1012) | BEGIN IMMEDIATE→idle/node/Task/active Assignment复核→评分→MAX generation+1→INSERT→SELECT→COMMIT | 🔴manual全候选/节点循环、payload多次读取；自动≤8候选仍锁内读payload |
| assignment claim(:1264) | 锁外hint→BEGIN IMMEDIATE→preemption恢复→CLAIMED过期重置→JOIN Task LIMIT1→UPDATE generation/state CAS→SELECT→COMMIT | 只分配租约；无Task attempt增量 |
| remote start(:822) | 锁外payload/auth预检与凭据准备→BEGIN IMMEDIATE→重查Assignment/Node/Task→Task CAS + Assignment CAS→COMMIT | 无远程Node HTTP放入此txn的证据；任务与Assignment消费保持原子 |
| preempt_for(:674) | BEGIN IMMEDIATE→候选/归属→Task取消CAS+preemption/Assignment更新→COMMIT | 🔴writer内业务筛选与payload相关辅助函数；不能只当Assignment写入 |
| GPU refresh(:369) | 锁外驱动/子进程采样→BEGIN IMMEDIATE保存资源快照→COMMIT | probe已移出writer，不重复优化 |
| GPU admit(:479) | 在claim事务内读快照/预约、计算候选→INSERT reservation | 必须保持与Task claim原子；🔴候选遍历/JSON策略计算；未prepare路径有文件回退 |
| Worker实例acquire(:150) | BEGIN IMMEDIATE→查身份→DELETE旧/INSERT upsert→COMMIT | 🔴writer内_pid_is_definitely_dead是OS存活检查，属于启动路径成本，非调度热循环；不要与精确Task进程身份混为一谈 |
| Worker实例renew/release(:284/300) | BEGIN IMMEDIATE→token/有效TTL条件UPDATE或token条件DELETE→COMMIT；renew失权ROLLBACK | renew hooks在确认续期并结束事务后运行；不是autocommit单语句路径 |

GPU表触发器gpu_task_heartbeat/gpu_task_release在gpu_resources.py:76/82定义，恢复hold另显式延长预约；拆文件若忘记触发器/原事务顺序，会破坏资源释放合同。未发现当前主claim路径锁内Node HTTP/模型权重加载/真实GPU probe；不能由此概括Allocator路径也无磁盘I/O。

## 10. 性能与架构问题分级

### P0：没有已确认需要立即处置的P0

未证实并发双领取、代数混用、活进程TTL释放或生产数据损坏。此结论不是生产验收，也不是不存在任何潜在安全问题的保证。GPU UUID/资源域疑点需专门证据，不能因其危险性就无复现上升为已发生P0。

### P1：必须修改的结构性问题

1. **本地claim无界writer候选读取＋按可尝试候选线性事务/全局恢复。** 队列增长会扩大writer占用与内存；生产实际P95尚未测，结构性放大已由源码确认。
2. **Allocator最终事务锁内payload读取与manual全量扫描。** preflight存在并未消除此问题；需锁外准备不可变候选和最终事务校验，不能仅把最终复核移走。
3. **生命周期写入口分散。** Repository/Fenced、Allocator抢占恢复、AgentExecution远程start各实现状态命令；同库不等于单一语义Owner。必须收口原子命令，保留Task+Assignment同事务，不能复制状态机。
4. **候选有界合同不完整。** local/manual无分页，Agent常规pass只有每页限制，缺单poll明确预算与公平性约定。

### P1风险待核查（不与确认缺陷混写）

中央GPU按设备ID而非UUID排除；同节点多执行入口资源域、遥测重编号/重复UUID需要定向证据。若确认同物理GPU可被两个入口独占分配，应升级为独立安全修复，不掺进Candidate Pipeline性能提交。

### P2：建议修改

- Repository内部职责拆分；Scheduler租约线程/进程收尾移入可测试ExecutionRunner，但不换运行框架。
- Worker runtime查询的素材缓存、全局queue evidence全TaskRecord构造、心跳前后多个ownership/get连接：有成本，但不能为少SQL删除fence；另专项按真实Trace评估。
- 统一Recovery编排、只读证据有效时刻和有限恢复批次设计；先证明不会改变活进程/Agent安全及恢复顺序。
- 统一可选调度成本观测：候选页/拒绝类别/prepare时间/持锁时间/Busy/轮转位置。复用现有performance_diagnostics/sqlite_busy日志，不建监控平台。
- 排序索引缺queue_rank，必须真实EXPLAIN与有界样本后评估；不在本轮增索引/迁库。

### 暂不修改 / 不应该动

单Task canonical truth、WAL、原状态/attempt/token、完整进程身份、远程stop proof hold、原GPU准入策略/触发器、payload后状态资源重查、250ms默认轮询与Busy预算、原Handler/GT/产物Owner、Agent API鉴权及Supervisor保护均保留。公开队列exact证据不能以LIMIT任意截断。P2B-3A/3B及4A-1A正确成果不能重做。

## 11. 目标架构与迁移约束

```mermaid
flowchart TD
  API[原API / Task生产者 / Agent API] --> RT[Task Runtime应用命令边界]
  S[Scheduler loop 多Worker实例] --> CP[ClaimPipeline]
  CP --> CQ[CandidateQuery 有界读]
  CP --> PRE[Admission.prepare 锁外]
  CP --> CM[Repository原子Claim命令]
  RC[RecoveryCoordinator / OS证据] --> CM
  RT --> LC[Repository Lifecycle命令]
  RT --> AL[AssignmentAllocator 锁外预选]
  AL --> AC[Repository同事务Assignment/RemoteStart命令]
  CM --> DB[唯一TaskRepository事务边界 / 原SQLite]
  LC --> DB
  AC --> DB
  CM --> ER[ExecutionRunner / WorkerContext / LeaseGuard]
  ER --> H[原Handler / ProcessGuard]
  AL --> AG[原NodeAgent / RemoteRunner / 可选Supervisor]
```

这是同一个Modular Monolith内部边界，不是新服务/第二队列。TaskRepository保留外部facade和唯一事务资源；内部可按query、claim、lifecycle、recovery拆代码，但不建空Service/Manager转发层，不让每个模块独立提交同一业务事务。Allocator只输出节点/资源预留意图；抢占/重排作为Runtime Lifecycle命令，远程start调用同事务Task CAS+Assignment consume命令。ExecutionRunner负责执行编排，不自行选择下一Task或决定Task持久真相。

“Scheduler唯一调度权威”应以一套SchedulingPolicy/Claim合同覆盖本地和Agent触发的命令，保留多Worker和Agent pull的现有部署。不能为达成图形对称而强制所有远程执行经过本地Scheduler对象，否则会改变控制面与离线部署。

## 12. P2B-4A-2B：具体实施建议与审批点

**先改本地Claim Candidate Pipeline，不同时重写Allocator、Recovery和Scheduler Runner。** 推荐拆成两个可独立验证/回退的小步：

1. **2B首批：Repository内部候选分页与Claim协议。** 提取明确候选Row投影，按原四字段排序，page建议64（沿用当前Agent已有尺度，不当作已实测最优值）；使用完整keyset方向 `priority>p OR priority=p AND queue_rank<r OR ...created_at>t OR ...task_id>id`，不OFFSET。保持原claim_next入口，生产继承链/admission.prepare、初始恢复和payload后二次恢复全部保留；初始事务最多取一页，缩短writer内fetchall。每页准备仍在writer外，最终状态/资源/CAS/attempt/token判决仍在原writer。先交付“每次SQL/水合有界”，明确不冒充“单poll已总成本有界”。索引先Trace/EXPLAIN，不顺带Schema变更。
2. **单poll硬预算与公平性先由用户确认后实施。** 无限翻页仍不满足最终目标；直接LIMIT64然后每次从头读会永久饿死后续可运行任务。建议下一独立小提交引入显式页/候选预算与跨周期continuation协议，明确新高优先级插队、拒绝候选回访、取消/提权时cursor失效、末页wrap等规则；预算值须按隔离样本决定，不凭空承诺。完整实时全局优先最优、任意payload可运行性、严格固定扫描上限三者不能无条件同时保证，必须选择并审批允许的延迟/公平性合同。未经确认不静默改变poll结果或建第二持久队列。
3. 再阶段才评估只读CandidateQuery完全离开writer：恢复命令与查询时刻关系要有证明，不以搬代码取消初始/二次复核。Allocator锁内payload与生命周期收口分别列后续专项；不与首批性能改造混提。

2B首批验收应聚焦：原排序（含相同created_at、rank、跨项目）；第一页全不适配但后页可执行；并发两个Worker同Task唯一claim；payload期间取消/字段变化/资源被占；Assignment guard拒绝；旧attempt/token拒写；无候选/空handlers恢复；进程alive/unknown/远程Agent hold；连接/SQL/峰值候选量及真实writer耗时随队列规模变化。优先复用现有Fencing/Busy/GPU payload锁外用例，仅补分页/公平性和并发缺口；不做全仓压力或真实训练。

可阅读的既有证据入口：test_sqlite_busy_recovery.py:113（OS观察不持writer）、:241（GPU payload准备不持writer）；test_fencing.py:66/106/164/197/346（活进程、GPU、PID复用、代数、Agent hold）；test_task_node_assignments.py:1227/1374/1398/1449/1712/1816/1900/1953（预检/分配竞争/claim/node/容量）；test_agent_execution.py:221/702（并发Agent poll、最终token重查）。test_repository.py:241为顺序优先级/FIFO，不冒充多Worker并发claim测试；应在2B确认覆盖后只补实际缺口。本轮未运行它们。

## 13. 独立复核与交付状态

主模型逐段复核了claim、Fenced观察/恢复、Assignment最终writer、Agent start/finish及GPU选择/UUID字段。两个gpt-6.1-sol子Agent只读汇总Repository SQL/测试位置和Assignment字段调用点；架构分级与目标设计由主模型判断。没有将辅助结论直接当性能实测。

仅本Markdown新增；没有测试、临时实验脚本、业务或CI修改；不提交、不Push、不操作A800/4070，不自动进入2B。本文给出明确重构必要性，同时保留必须由用户确认的调度公平性决策。


## 2B接续：实施前Payload合同核查

2B用户已给出有界扫描、优先窗口+轮转和聚合事务方向。核查发现同路径Payload发布缺少不可变/协调合同，不能凭payload_ref不变使用旧准备结果；发布栅栏范围待确认。详见[P2B-4A-2B当前设计与基线](P2B_4A_2B_LOCAL_CLAIM_PIPELINE_20261118.md)。此为接续记录，未实施、未提交/推送，不覆盖上文2A审计事实。
