# P2B-4A-2B Local Claim Pipeline：实施前合同核查与待确认边界

基线：a3afdc0a18661e0b77a33555f846f231e58180c8，fetch远端一致；唯一feature/external-algorithm-publishing，VERSION42.24.592。已有未跟踪2A审计文档完整保留。本文件状态为设计/基线，不是已完成实施报告。

## 已确认的实施阻点：同路径Payload并非不可变

- ArtifactStore.atomic_write_json（artifacts.py:54–70）可直接os.replace同名文件，没有版本或共同发布栅栏；read_json不与写者协调。
- FencedArtifactStore.atomic_write_json（worker.py:71–93）自行序列化/fsync/replace，不调用底层ArtifactStore写方法。它核验的是当前执行上下文，例如Prepare child的lease，不是父Task Payload版本。只修改底层ArtifactStore会漏掉生产写者。
- remote_training_tasks.py:_target(:151起)允许QUEUED父任务；run(:1692起)在:1726–1731和:1775–1781等处重写同一target.payload_ref，再activate；:1069也有legacy freeze更新。正常流程通过training.input.ready等能力阻止过早领取，但这不构成通用文件不可变/覆盖同步合同。
- 现Claim复核kind/payload_ref/resource/capabilities不能识别同路径替换。新增priority/rank/updated_at比较也不能替代文件版本。一次锁外hash或stat不能消除验证之后、CAS之前的TOCTOU。
- 唯一生产prepare实现是GPUResourceManager.prepare_admission(:471)，NodeScoped继承，Fenced和Assignment只透传。通用admission.prepare扩展仍可访问当前完整Row；精简扫描不能擅自缩减兼容回调字段。

**用户最新决定**：选择先交定向设计，暂不批准跨模块文件锁；暂停Claim实施。已形成[Payload发布设计与实际入口台账](P2B_4A_2B_PAYLOAD_PUBLICATION_DESIGN_20261118.md)，推荐A不可变版本＋数据库引用CAS，等待独立审计。下节文件栅栏仅保留为早期备选，不代表当前推荐或已获批准。

## 可评审的替代方案

采用同一Payload路径的跨进程发布栅栏：Claim在SQLite writer外取得准备所需的内容与发布权协调，最终CAS前保持内容证据有效；普通Artifact写者和Fenced写者必须遵循同一协议，不能只加读锁而不管写者。需要逐条验证：

1. 已核查的同名Payload替换入口全部参与，结果/日志不能误归为不可变Payload。
2. 明确锁顺序：不得在持Task SQLite writer时等待Payload文件锁；不得让Claim持文件锁等writer、发布者持writer等同文件锁，产生循环等待。
3. Prepare回调自身修改Payload、其他进程并发替换、准备失败/超时、CAS回滚都要有明确行为与释放路径。
4. Claim后的合法/非法Payload重写规则必须显式定义；单纯将锁持有到COMMIT不能证明后续Runner会读到同一份内容，不能扩散为未经审计的“全JSON永久不可变”。
5. 不改变Task canonical truth、不改变Assignment/Execution Lease、不新增Schema或第二队列。若完整栅栏要求训练Prepare写入口调整，须明确审查范围，不能以“只改Claim”名义隐藏。

另一方案是内容地址化不可变Payload版本并与Task行CAS绑定，但会影响payload_ref/产物发布合同；本轮不能未经批准直接实施，也不建议仓促引入第二版本库。

## Claim候选协议草案（尚未实施）

单页64；比较总预算64/128/256后选择。每次有限优先窗口+剩余轮转区间，完整(priority ASC,queue_rank DESC,created_at ASC,task_id ASC) keyset，无OFFSET。游标仅Worker/Scheduler上下文内非权威状态，按worker/kinds/capabilities隔离；成功提交后推进到实际成功候选，无成功时到实际完成扫描位置，异常或事务失败不推进；队尾回绕，并以每次优先窗口重新发现新任务/提权。循环全量分页不算总预算有界。

准备数量、候选SQL/返回行、最终事务候选数均有独立硬上限；禁止把同页未处理尾部直接跳过。回调兼容需要以有界预读保留其实际字段合同，不能因扫描投影精简损坏prepare接口。

目标最终writer仅一次_release_expired_in；固定事务时间快照、保守资源复核、原GPU/Assignment admission和Task CAS/attempt+1保留。准备期间及最终事务中新到期的其他执行不能以TTL视为物理停止。没有确认Payload发布证据前，不实现此聚合事务。

## 真实SQLite基线与索引证据

临时SQLite，真实TaskRepository及原claim_next。批量构造合法TaskRecord行，3项目的早期试验后最终基线为同项目/同资源/同优先级、required_capabilities=missing，Worker无能力；最坏全队列无可执行候选。每规模单次，不能当统计P95。原始回执在仓库外delivery-evidence/p2b4a2b/before-no-capability.json。没有正式业务数据。

| Task数 | 原返回候选行 | Candidate SQL | Payload准备 | BEGIN | trace SQL | 写事务区间ms | Claim ms |
|---|---:|---:|---:|---:|---:|---:|---:|
|1000|1000|1|0|1|6|5.77|11.14|
|5000|5000|1|0|1|6|26.49|35.68|
|10000|10000|1|0|1|6|69.68|83.05|
|20000|20000|1|0|1|6|140.37|166.02|

SQL Trace在_connect返回后注册，不含内部PRAGMA；写区间从BEGIN trace至COMMIT trace，为客户端观察区间，不声称精确物理锁占有时间。这个能力不匹配场景证明候选读取随全队列增长，不证明所有场景都只有一次writer；兼容但admission逐条拒绝时，原实现才会出现每候选事务/恢复放大。

实际EXPLAIN：对同排序的LIMIT64精简读，idx_task_claim(status,priority,created_at,task_id)出现`USE TEMP B-TREE FOR RIGHT PART OF ORDER BY`。仅在临时库试建(status,priority,queue_rank DESC,created_at,task_id)后不再出现该临时排序。没有修改正式SCHEMA/索引/版本；是否新增增量索引仍需结合最终候选SQL与写成本验证。

临时库由TemporaryDirectory销毁。第一次诊断因SQLite连接context不等于close造成Windows清理失败，已改用contextlib.closing并完成有效测量，残留单库已按已知文件逐个安全清理；无临时代码进入仓库。没有为了测试修改既有断言，没有运行全仓测试或真实训练。

## 当前交付状态与下一步

仅完成合同核查、设计边界与修改前基线；64/128/256新实现比较、最终事务/公平性/安全回归尚未执行。没有代码修改、没有提交/推送、没有新CI，不可称专项验收通过。

用户已要求先完成Payload发布设计，当前不继续Claim实施；后续仅在独立审计确认方案后恢复。原2A文档增加本阶段入口，原审计内容保留。主模型完成安全判断与真实SQLite基线；gpt-6.1-sol子Agent只读搜集Payload写入口和测试合同，没有改文件/Git。
