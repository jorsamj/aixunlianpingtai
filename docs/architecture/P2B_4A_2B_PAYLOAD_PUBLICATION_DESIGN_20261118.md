# P2B-4A-2B 前置设计：Payload 版本发布与 Claim 一致性

日期：2026-11-18。状态：**设计待独立审计，未实施**。

第二次设计修订：按独立审计意见补充第13–23节。第2–5节源码台账/时序、第7–8节A/B比较及第11节回归设计全部保留；新增协议对第6节早期草案作细化，发生冲突时以第13–23节为准。2026-11-18重新fetch唯一开发分支，HEAD、origin与FETCH_HEAD均为a3afdc0a18661e0b77a33555f846f231e58180c8。本次仅修订本文件，不修改生产业务、测试、CI或VERSION，不执行测试、不提交、不推送。

用户已选择“先设计”，不批准直接引入跨模块文件锁；Local Claim Candidate Pipeline 实际重构暂停。本文件只覆盖Payload发布/引用/Claim准备窗口，不重审全仓Scheduler/Allocator，不修改业务代码、测试、CI、Schema或VERSION，不提交、不推送。

基线为a3afdc0a18661e0b77a33555f846f231e58180c8；工作区已有2A与2B设计文档保留。下列行号绑定该SHA。结论来自源码阅读，没有新并发实验或生产复现；时序是由现有读写原语构成的可达交错，不能描述成已发现现场数据损坏。

## 1. 结论与最小决策

**推荐A：一次写入的Payload版本文件＋TaskRepository内引用CAS。当前没有必须使用B的证据，不建议先加跨进程文件锁。**

A的完整性不只靠文件名带hash，而是同时满足：

1. 新版本文件写完并关闭后才允许数据库引用它；已发布路径绝不覆盖或复用。
2. 所有已知会修改父任务Payload的生产写入口，都改为“写新版本→带发布者执行权和父引用条件的数据库发布”。FencedArtifactStore不能绕过该协议。
3. 文件发布前后不持有Task SQLite writer做JSON、fsync、网络或模型准备；短事务只复核身份/状态/引用并CAS。
4. Claim固定读取候选引用版本，最终核验同一个ref及参与Admission的Task字段。成功Claim后不能再为RUNNING/CANCEL_REQUESTED父任务换版本。
5. 旧可变路径、旧进程与硬编码读者必须有明确切换门槛；不能一边保留原路径覆盖，一边宣称已完成不可变合同。

不新增Payload数据库、版本服务或任务真相。Task表当前payload_ref继续是**唯一当前版本指针**；目录中未引用文件不是已发布Task状态。

## 2. 已核实的底层写入合同

| 实际入口 | 现行顺序 | 已有保护 | 缺口 |
|---|---|---|---|
| task_runtime/artifacts.py:54–70 `ArtifactStore.atomic_write_json` | temp→JSON→flush/fsync→os.replace目标→删除temp | 文件级原子替换、安全相对路径 | 同一路径可重复覆盖，无版本/引用CAS |
| task_runtime/worker.py:71–93 `FencedArtifactStore.atomic_write_json` | 执行权读取校验→temp序列化/fsync→再次读取校验→os.replace | 当前context的token/attempt/TTL检查 | 独立实现，不调用底层atomic_write；最后校验与replace非同一原子提交，父Payload不等于当前child执行身份 |
| annotations.py:15起 `atomic_write_json(Path,...)` | 私有temp→JSON→replace，可重试Windows占用 | 防共享临时文件竞争 | 通用可变JSON原语，不能用于覆盖未来不可变Payload区；本轮没有把所有业务JSON误判成Task Payload |
| 普通 `Path.write_*` / ArtifactStore.artifact_path | 可直接获得路径 | 路径逃逸检查 | 不能靠只封一个atomic_write函数防止所有内部调用者绕过；需要限定发布入口与静态调用点检查 |

`atomic_write_json`的“原子”保证读者不会看到半个替换文件，不保证同一ref永远是同一内容。Fenced的“最后一次assert”缩小窗口，但并不使SQLite所有权读取与OS replace成为一笔事务。

## 3. 实际Payload生产/修改入口台账

分类：C=首次创建前写文件，O=已存在Task原路径覆盖，V=写新路径后DB切换。C不自动等于全局不可变：仍需看重复调用、确定性ID冲突和通用写接口。

| 域/实际入口（基线源码） | 文件与Task发布顺序 | 分类与判断 |
|---|---|---|
| 本地/远程TRAINING首次创建，app.py:9040–9073 | payload.json→create TRAINING；pending能力training.input.ready，另建Prepare child | C；能力门禁降低准备/执行相撞，不是文件不可变 |
| Prepare child，training_prepare_child.py:9–27 | 先核已有Task/孤立payload是否相同；必要时写payload.json→create child | C；重复身份和内容冲突检查，不覆盖已有child |
| 训练Prepare冻结合同，remote_training_tasks.py:1726–1731 | child Fenced writer覆盖父target.payload_ref→job投影；不改父payload_ref | O，父仍QUEUED |
| legacy输入freeze，remote_training_tasks.py:1069–1073 | 覆盖training_task.payload_ref，补input_freeze/snapshot等字段 | O，非新版本发布 |
| 本地READY发布，remote_training_tasks.py:1775–1781 | 覆盖父同ref→_activate_target→activate_prepared_training改resource/caps/stage | O；文件与父数据库激活分离 |
| 远程READY发布，remote_training_tasks.py:1890–1895 | 同ref覆盖含remote_execution→激活父Task | O，同样缺父Payload版本CAS |
| 训练已READY恢复，remote_training_tasks.py:1584起 | 核验既有证据，必要时_activate_target | 本路径主要是恢复激活，不把每次恢复都说成文件重写 |
| 部署创建，deployment/scenario_preparation.py:24–65 | scenario/request.json和child request.json先写→create_deployment_pair同事务插父/子 | C；creation_lock/digest隔离创建身份，已有Task返回，不是一般Payload锁 |
| 部署准备，scenario_preparation.py:ScenarioPreparationHandler.run | 写scenario/prepared-{child.attempt}.json→settle_deployment_preparation | V；当前最接近A的实现 |
| 部署DB切换，repository.py:369–395 | writer内校验child token/attempt/TTL、父QUEUED→同时改payload_ref和caps | 已有按代路径和原子激活，但同attempt路径仍可被普通写原语覆盖；无不可变文件强制，无expected旧ref CAS |
| 直接检测/RKNN，app.py:21576–21584、27350–27356 | request.json或scenario/request.json→create DEPLOYMENT_TEST | C；需保留模型/请求身份语义及scenario路径保护 |
| AI标注，app.py:_persist_annotation_task_create:25557–25569 | request.json→create AI_ANNOTATION | C；request_id分支:25585–25599已有Task直接返回，孤立request拒绝覆盖，带创建FileLock |
| 困难样本挖掘，app.py:25473–25503 | 确定性ID查重后写request.json→create AI_ANNOTATION | C；get后create本身不等于并发覆盖排除证明，未运行新竞争测试 |
| 存储rescan/import scan，app.py:2628–2636、2806–2819 | request.json→create MATERIAL_IMPORT | C；运行中scan/confirmation/结果文件不是原Payload |
| 素材批处理/清洗，material_batches.py:prepare_batch:438–494、publish_prepared_batch:510–525 | 检查已有request内容，freeze选择→request→TaskRecord→后续create | C，已有不同内容拒绝；选择清单冻结另有原Owner |
| 素材完整性审计，material_batches.py:587–597 | request.json→TaskRecord→create | C |
| 素材完整性计划执行，material_batches.py:1719、1914–1923 | 已有Task返回；写request→发布Task | C |
| 标签变换/remap，material_batches.py:2354–2364、2463–2473 | request.json→create MATERIAL_BATCH | C；正式GT提交不是Payload发布，禁止混改 |
| 标签完整性/修复，label_integrity.py:377–387、570–580、765–774 | request.json→create对应Task | C |
| 智能素材审计，smart_material_audit/service.py:96–135 | 已有Task返回；checkpoint/request→create | C；checkpoint可变，不应一起冻结 |
| 转换，app.py:21233–21242 | Task request.json→create MODEL_CONVERSION | C；业务转换目录request/receipt与Task Payload不能混为第二权威 |
| 转换数值验证，app.py:21810–21819 | 先业务验证目录request，再Task request.json→create | C，两个不同用途文件须保留兼容 |
| 视频抽帧，app.py:18200–18236 | 视频输入→payload.json→create VIDEO_FRAMES | C，输入视频依赖不因JSON版本化自动不可变 |
| 资源发现，app.py:7075–7086 | request.json→create RESOURCE_DISCOVERY | C；tasks.py的PROGRESS_REF/RESULT_REF是输出 |
| 模型安装，app.py:7301–7319 | 活跃既有Task返回；新ID写request→create MODEL_INSTALL | C |
| 外部算法清理，external_algorithm_cleanup.py:172–202 | 已有Task校验payload相同，可retry；不存在才write request→create | C；重试不应重写请求身份 |

检索覆盖app.py与platform_core内TaskRecord.new、payload_ref SQL/赋值、atomic_write_json及相关动态ref调用，未把tests/docs当生产入口。已确认显式更新tasks.payload_ref的现有核心命令是部署settle；训练activate只改resource/caps/stage，不改ref。本台账不是对外部脚本任意文件写入的安全证明，也不声称所有名称含request.json的文件都是Task Payload。ZIP界面任务与统一MATERIAL_IMPORT/存储任务不能仅凭名称视为同一种持久化Task。

## 4. 现有发布先后与不可变程度

| 现行模式 | 崩溃/并发窗口 | 现有语义结论 |
|---|---|---|
| 文件→create Task | 文件成功、INSERT失败可留孤立文件；确定性ID若未串行化可能先写后冲突 | 大部分C入口是“业务上一次写”，不是底层禁止覆盖 |
| 覆盖原文件→父激活 | Task旧ref读到新内容；旧Prepare迟到可覆盖已激活内容 | 不能建立ref=内容的对应关系 |
| 写prepared-attempt新路径→切ref/caps | 崩溃留下未引用版本，不公开父执行能力；DB提交后引用新路径 | 部分版本化语义，可复用；仍需禁止该路径后续覆盖、核验expected旧ref |
| retry同Task | 当前ref不改、attempt留待下次claim增加 | 重试不是重新定义请求，不能默认重新生成Payload |

## 5. stale Payload 的实际并发窗口

普通窗口：Scanner读Task快照R→锁外GPU prepare解析R指向P1→发布者同路径替换P2（Task行可完全不变）→Claim锁内重查仍是R→旧P1用于GPU/资源Admission→Runner随后读到P2。只加priority/rank/updated_at比较无助于识别没有DB字段变化的replace。

需要诚实限定：当前正常训练主路径会先保持training.input.ready不可领取，再写READY并激活，故“正常第一次准备必然与GPU Claim相撞”不成立。存在底层可变文件缺口，不等于每次训练都会触发。

更具体的可达生产原语交错（静态构造，未声称已现场复现）：

1. Prepare child代数g1已经序列化父Payload P1，FencedArtifactStore最后assert_current_execution成功；线程在replace前暂停。
2. child租约随后到期且无独立绑定进程证据，恢复允许新的child代数g2；g1后续DB写会被fence，但它已通过的文件替换操作还未执行。
3. g2恢复/完成准备，将READY内容P2写入父原路径并激活父任务；父保持QUEUED、已可领取。
4. Claim读取P2并准备Admission。
5. g1恢复调度，执行已通过assert之后的os.replace，把同一路径变回P1；该操作不改变父payload_ref/priority/caps。
6. Claim原有最终重查无法识别这次内容变更，或先Claim后Runner读取到旧内容。g1接下来的lease校验失败不能撤回已经覆盖的文件。

这是“DB所有权检查”和“OS替换”之间的TOCTOU；重新读一次hash之后仍可能出现同类交错。A下g1只能产生自己的未引用新版本，最终DB发布CAS因child失权失败，不能覆盖g2已发布文件。

## 6. A：不可变版本＋引用CAS（推荐）

### 6.1 文件完成不等于Task发布

建议在现有ArtifactStore中增加专用Payload版本写入接口（名称为设计草案，不是已实现API），与可变checkpoint/result写入区分。返回task_id/ref/sha256/size的内部描述符；不提供修改Task状态的能力。

- 序列化、hash、目录创建、文件写入、flush/fsync、读回/JSON核验全部在Task writer事务外。
- 以唯一版本路径写入；使用O_CREAT|O_EXCL或mkstemp得到独占新文件，不能对已发布路径调用os.replace。文件写完关闭并验证后才能交给DB发布。文件名唯一，hash用于完整性；不能把hash命名本身当作防覆盖机制。
- 独占创建仅适用于私有暂存文件，不能将未写完的最终路径当作可复用版本。本次修订选用同文件系统的完整暂存文件→无覆盖硬链接发布，并在第21节限定Windows/Linux支持边界；不依赖跨进程文件锁，不允许普通os.replace覆盖版本。
- 未写完或进程崩溃的版本未被DB引用，不是可领取版本。初版不自动清理孤立版本，避免误删正在发布/旧执行引用；保留磁盘成本并另审GC。
- 普通ArtifactStore/FencedArtifactStore写接口明确禁止覆盖或删除保留的Payload版本命名空间；不得把这条限制扩展到全部JSON产物。
- 路径保留域前缀：部署使用scenario下的版本空间，不能因迁到通用根目录使scenario_models.py:224的startswith('scenario/')保护失效。具体目录名须在实现时固定并检查所有消费方。

### 6.2 TaskRepository短事务是发布线性化点

计划的publish/activate命令应接收已完成的版本描述符与expected旧Task快照，事务中**不打开Payload文件、不解析JSON、不fsync**：

```text
锁外：写完独占新版本V2，取得ref2/digest；原ref1内容不动
BEGIN IMMEDIATE
  校验Task身份/project/kind/status=QUEUED
  校验payload_ref=expected_ref1及相关阶段/资源/能力/attempt
  对Prepare发布校验child关联、token、attempt、有效TTL
  CAS UPDATE Task SET payload_ref=ref2,
      [最终READY发布时同步更新resource/caps/stage]
      WHERE task_id=? AND status=QUEUED AND payload_ref=expected_ref1 ...
  rowcount=1，否则回滚
COMMIT
```

不能只用updated_at作版本token（时钟/精度/其他更新用途不同）。引用必须单调换到从未发布过的新路径，不能R1→R2→R1形成ABA；失败重试可识别“当前ref已经等于同次操作的ref2”，在身份/内容证据相同情况下幂等返回，不能再次生成另一Task或强制覆盖。

初次Task创建同样先完成版本文件，再在原create事务中INSERT引用；文件完成后DB失败只留孤立文件。Prepare中间结果若确实必须持久恢复，发布新中间版本并保持父pending能力；最终READY版本与激活同事务。Handler必须接收发布返回的新Task/ref，不能继续拿旧target.payload_ref读取，以免版本化后读回旧内容。

部署保留原child代数校验，补expected旧ref/阶段CAS；版本名不能只用attempt，因为同代recover/重复调用可能重写。训练activate需合并“新ref＋resource/caps/READY门禁”更新，而非先改文件后独立激活。两者都不增加或复用assignment.generation，不改变Task attempt递增点。

### 6.3 Claim如何排除stale

```text
只读Scanner取Task快照(ref1和调度字段)
锁外从ref1读取并核对hash，Admission准备得到P1
BEGIN IMMEDIATE
  原Recovery与最终资源检查
  重读Task状态、ref1、kind、resource、capabilities、priority、rank等
  ref变化或其他关键快照变化：不Claim该候选
  原Admission/GPU reservation＋Task CAS/attempt+1
COMMIT
```

若发布者先切到ref2，Claim拒绝旧ref1；若Claim先成功，发布者因父已RUNNING不能切ref。P1文件不再被覆盖，因此不需要writer内再读/再hash Payload。仍必须保留真实Task/资源/Assignment复核；内容版本不能替代fencing。

A只保证本次Payload JSON内容与引用对应，不自动冻结其引用的图片、模型、selection.sqlite3、snapshot.json或远程对象。Admission依赖的外部事实须继续由原Owner的revision/SHA/有效期检查负责；本轮不重做GT或素材冻结体系。

### 6.4 Legacy与切换门槛

不能在新Claim里对可变legacy文件简单“读一下→复制成版本→按旧ref CAS”：复制期间旧写者仍可覆盖同一路径，CAS也识别不了；这只是把stale内容固化。

推荐实施顺序：先把已确认O入口改为版本发布并禁止回写旧路径；再处理V入口和硬编码读者；最后启用依赖不可变保证的Claim。旧Worker/Prepare仍可执行原覆盖逻辑时，不得宣称新合同成立。

历史只写一次的C入口可兼容读取，但其“不会再覆盖”的前提必须逐类建立；不能以此自动给所有legacy ref豁免。对于已QUEUED的可变训练任务，先在原pending门禁下由当前合法Prepare完成版本化并激活；对于已可执行的legacy任务，只能在确认全部对应旧发布者退出、数据无人修改的授权切换阶段转换，或暂时保留旧Claim路径/阻止新Pipeline接管这些任务。不能静默丢任务或自动覆盖历史请求。

部署发布涉及Task payload_ref内部字段变化；部分API/工具可能暴露或记录该字段，实施前要核对序列化/下载/恢复调用点，不能先断言完全无可观察影响。保留任务ID、请求幂等身份和业务数据，迁移不等于重新创建Task。

不建议滚动混跑“旧同路径写者”和“新不可变读者”并宣称一致性；切换需单独授权的排空/版本门禁，当前不执行部署、停机或生产数据迁移。

## 7. B：文件级栅栏方案（备选，不批准实施）

只有确有外部兼容约束无法改为版本引用时再评估B；本次未发现必须选B的理由。

| 项目 | 必须满足的设计条件 |
|---|---|
| 跨平台实现 | 经验证的filelock.FileLock：Windows OS文件锁、Linux flock类锁；不使用仅靠锁文件存在的SoftFileLock。必须证明实际后端和文件系统支持 |
| 锁身份 | 规范化Task目录、真实路径、大小写/分隔符规则；普通/Fenced/直接写者同一路径必须得到同一锁键 |
| 覆盖范围 | ArtifactStore、FencedArtifactStore、所有父Payload覆盖入口和版本/取消/重试发布入口；只给Claim加锁无效 |
| 锁顺序 | 文件锁在SQLite writer之前取得；禁止持writer再等待该锁；多个文件锁固定排序并有硬上限；所有隐藏调用必须审计 |
| 锁内准备 | Claim可在文件锁内读Payload，但仍在SQLite writer外；最终CAS期间保留稳定性；不允许长JSON/网络/模型I/O占writer |
| 发布者fencing | 取得文件锁后重查父状态和child执行权；不仅锁文件，还要阻止已失权child覆盖父Payload |
| 超时 | 受现有执行权/取消预算约束，超时明确返回可重试/阻断，不本地延长租约，不catch-all吞异常 |
| 崩溃 | OS释放锁不等于文件/DB一致；不能以遗留.lock文件存在认定活Owner或直接删除锁以抢占 |
| NAS/跨主机 | 未验证的共享文件系统锁语义不得宣称支持；Agent本地锁不能保护中央文件，中央不让Agent直连SQLite |

B还有实质难点：可变文件replace与Task DB更新不是一个原子提交。若先replace再DB所有权CAS，失败/崩溃后内容可能已被改坏；若为最后一刻执行权证明把replace放入writer，又引入文件系统I/O与故障窗口。文件锁不能防止不拿同一锁的child代数恢复/租约变化。要完整解决，往往仍需新版本暂存/发布日志或更多跨模块协调，复杂度高于A。

因此不建议为了保留同路径覆盖而搭建全局锁注册中心/文件事务系统。原创建幂等锁可保留，它们和新增全局Payload锁是不同事情。

## 8. A/B比较

| 维度 | A 不可变版本＋引用CAS | B 文件锁＋可变文件 |
|---|---|---|
| writer内文件I/O | 不需要 | 难完全消除发布最后一步与DB的协调窗口 |
| 丢失Publisher租约 | 写出未引用版本；DB CAS拒绝 | 只检查一次再replace仍可过期；须更广协调 |
| Worker读稳定性 | 固定ref指向固定字节 | 依赖所有读写者一直遵守锁协议 |
| 崩溃后 | 当前DB ref不变/新ref已发布两种，孤立文件可保留 | 还需判断文件替换与DB状态哪个完成 |
| 跨平台 | 独占创建新文件＋SQLite原子事务 | OS锁/文件系统/路径键/超时/混合部署都需验证 |
| 旧代码兼容 | 需切换写入口和硬编码读者；不能混跑旧覆盖者 | 同样必须全覆盖旧写者；遗漏即失效 |
| 新复杂度 | 小型Artifact版本写入和Repository发布命令 | 跨模块锁顺序和发布恢复协议，甚至仍需版本文件 |
| 结论 | 推荐 | 未证明必要，不实施 |

## 9. 对既有业务影响与明确不变项

| 域 | 必须评估的适配 | 必须保留 |
|---|---|---|
| 训练 | 原父Payload覆盖改版本发布；activate原子切ref/能力；中间freeze与READY恢复传递最新ref；training_material_usage.py:578硬编码payload.json需统一解析当前/执行固定ref | 原GT/输入freeze/资源参数/Prepare child执行权、训练状态不重定义 |
| 部署准备 | prepared-attempt改真正不可覆盖版本，保留scenario前缀；settle补旧ref CAS | 原模型/图片SHA、创建锁/请求摘要、父子发布事务 |
| 标注 | 创建幂等判断改读Task.payload_ref；generation.json/result/candidates继续原可变/业务协议 | request_id、Provider与审核/GT Owner、正式标注语义 |
| 转换/验证 | 区分业务目录request与Task Payload；执行/幂等/历史查询不回落到错误旧别名 | 原转换任务/厂商/远端协议，不重新转换或发布 |
| 素材导入/清洗/批处理 | request读者、冻结清单引用与prepared batch清理允许项适配 | 原选择冻结、进度、审核确认与素材Owner；不是重做ZIP/导入系统 |
| 取消 | QUEUED取消与Payload发布竞争以DB CAS裁决；取消先赢则新文件仅为孤立版本 | 不因版本文件存在复活已取消Task |
| retry/recovery | 默认复用当前固定版本，不生成新业务任务；新Prepare版本须重新取得发布权 | task_id、attempt原增量点、checkpoint/回执、remote hold |
| FencedArtifactStore | 新版本字节产生可以不授予发布权；DB发布仍核child token/attempt/TTL和父关联；结果/日志写接口保持原语义 | 不把Payload新协议扩为全部Artifact不可变；旧代数不得发布新当前ref |
| 清理/历史 | material_batches.py:975/1007等允许路径集合、delete_task与旧版本引用保留需检查 | 不自动GC旧版本、不误删活执行/恢复证据 |

关键硬编码读者示例（实施时逐条确认用途）：app.py:24059、25591；material_batches.py:438、1830；smart_material_audit/service.py:108–111；training_prepare_child.py:19；training_material_usage.py:578。部分是Task创建前staging恢复，必须保留其用途，不能机械全部替换成查DB；执行读者应使用lease.task.payload_ref，监控/重试查询可从当前Task解析，不创建第二缓存或双写别名。

## 10. 建议修改文件与实现边界（均未修改）

**必须先审查的核心文件**：

- task_runtime/artifacts.py：专用一次写入版本接口、保留区不可覆盖约束、版本内容校验；保留原可变Artifact API。
- task_runtime/worker.py：Fenced版本写入/发布调用合同，避免当前独立replace绕过；不削弱execution fencing。
- task_runtime/repository.py：训练/部署Payload引用CAS发布命令，合并READY激活、父子身份/执行权复核；不做文件读取。
- remote_training_tasks.py：原覆盖入口全部改为持有最新ref的版本发布；legacy freeze及READY恢复适配。
- deployment/scenario_preparation.py：写真正新版本并传expected旧ref；保留原创建恢复证据。
- gpu_resources.py及后续Local Claim实现：从固定候选版本做准备，最终重查ref；保留prepare扩展协议。

**按迁移批次明确列入的调用者**：app.py的训练/标注/转换/导入/安装等Task生产点和硬编码读者；training_prepare_child.py、training_material_usage.py、material_batches.py、label_integrity.py、smart_material_audit/service.py、external_algorithm_cleanup.py、storage/import_tasks.py、scenario_models.py。不是要求一次修改全部模块：只写一次的入口可逐类保留兼容，但不能将它们未经核查算作新协议已覆盖。业务参数/GT/Agent/Scheduler策略不在本设计实施范围。

不改Schema；使用包含永久摘要的新ref作不可变版本token，数据库CAS附带现有身份/状态/代数字段。operation_id通过第14节的确定性公式及不可变文件收据持久绑定，不增加数据库字段，不以进程内描述符或时间戳充当版本真相。

## 11. 必要并发回归设计（本轮不执行）

1. 新版本独占创建、重复文件名拒绝覆盖、普通/Fenced写接口不能写入保留区；写坏/缺失/摘要不符不能进入DB发布。
2. 文件写完前/写完后DB提交前/DB提交后三个崩溃点；只有已提交ref可被候选读取，不扫描孤立文件“恢复成任务”。
3. Claim读V1、Publisher提交V2、Claim最终CAS：拒绝旧准备结果；反序Claim先赢则Publisher不得换RUNNING的ref。
4. 两个Publisher持同一expected_ref竞争，仅一个成功；同次发布重试幂等，不允许ABA回指旧版本。
5. g1最后assert后暂停、g2恢复并发布/激活、g1继续：g1仅留孤立版本，不能改g2已发布字节或DB指针。
6. 准备Payload读/写/fsync的测试替身用另一个连接BEGIN IMMEDIATE，证明其在Task writer外；最终发布命令禁止调用read_json/open/hash/模型/网络。
7. queued取消、retry、child lease失效/attempt变化、父资源/能力/priority/rank变化：均不能错误发布或Claim。
8. 部署同attempt重复recover不会覆盖已发布版本；scenario路径保护继续生效。
9. 各域请求幂等、Task API/下载/恢复、硬编码读者逐类定向验证，不跑全仓/真实训练。
10. Legacy转换及混合旧Publisher检测：未满足切换门槛不得启用新Claim保证；无伪装“自动hash迁移”。
11. 原资源hold、GPU预约原子性、Assignment generation与Task attempt分离仍复用原测试；A不改变它们的权威。

若最终决定B，还需Windows/Linux独立多进程锁、路径别名、锁超时、崩溃释放、所有写入口锁顺序及租约变化测试；本设计不授权实施这些锁。

## 12. 建议实施顺序和当前状态

先由ChatGPT独立复核A的命名空间、引用CAS字段、训练READY合并发布及旧进程切换合同。确认后先实施“训练/部署可变发布入口→不可变版本＋CAS”小专项，按域适配读者并验证；待该合同成立，再恢复Local Claim Candidate Pipeline的预算/游标/聚合事务实施。不要把Payload发布协议和整个调度重构一次混提。

本轮没有代码实验、没有新临时脚本、没有测试执行；只新增本设计并更新2B状态指针，已有2A审计/2B基线正确内容保留。未修改业务代码、未提交、未Push、未操作生产。

辅助模型gpt-6.1-sol只读盘点非训练/部署任务生产者；主模型独立核查关键覆盖、DB切换和硬编码读者，负责推荐A及事务/并发判断。没有把静态交错当作已复现故障，没有扩展到全仓调度或生产调查。

## 13. 永久摘要绑定：ref即完整性承诺

以下均为待批准接口，不是现有实现。保留原JSON业务结构，不套一层导致全部Handler失效的通用envelope。

- 普通任务：`payload-versions/v1/<operation_id>/sha256-<64位小写十六进制>.json`。
- 部署任务：`scenario/payload-versions/v1/<operation_id>/sha256-<digest>.json`，保留scenario域保护。
- operation_id同样限定64位小写hex。禁止`..`、绝对路径、大小写别名和重解析点/符号链接穿越。task_id仍由ArtifactStore校验。两种版本根和对应收据根均为保留区。
- digest是**实际落盘JSON字节**的SHA256，而不是解析后对象的hash。写入采用固定UTF-8、无BOM、排序键、固定separators、禁止NaN；既有字段和值不改。读取必须先核字节摘要再解析，不能重序列化后核验。摘要不放进被计算的JSON中，避免自指。
- `ArtifactStore.read_payload_version(task_id, payload_ref)`仅从ref解出expected digest，安全打开、读取有大小上限的字节并hash、解析；核验不需要收据或此前进程的descriptor。返回内部VerifiedPayload（含ref/digest/bytes或解析结果），不能把调用者自报digest当证明。
- 缺失、畸形ref、摘要不符、非普通文件分别报`PAYLOAD_VERSION_MISSING/INVALID_REF/INTEGRITY_ERROR/UNSAFE_PATH`，候选不领取，不回退payload.json，也不自动把孤立文件变成当前Task。保留错误用于后续恢复诊断。

数据库payload_ref永久携带承诺；复制/重启/远程执行若携带该ref，均能独立核验。原始SHA只证明内容未偏离数据库承诺，不证明内容作者合法；作者由第15节fencing决定。完整性hash也不是防止同权限恶意程序修改SQLite的安全边界。

## 14. operation_id、不可变收据与幂等恢复

### 14.1 稳定发布意图

定义版本化canonical编码`C()`，使用明确字段名、UTF-8固定编码及长度无歧义的JSON，不拼接不受控字符串：

```text
operation_id = SHA256(C({protocol: "task-payload-publication-v1",
  task_id, project_id, parent_kind, phase,
  expected_payload_ref, expected_parent_attempt, intent}))
```

phase限定为`create`、`training.freeze`、`training.ready`、`deployment.ready`；intent是该阶段的固定输入契约，至少包含创建request身份/输入版本、目标模式和已冻结的输入身份（适用时input_freeze_id/snapshot_id/dataset_revision_id）。不得包含worker_id、lease_token、child attempt、随机数或当前时间。child执行代数属于**本次执行授权**，不是业务发布意图。父attempt是重试执行边界，应进入意图，防止把不同父重试混成一次发布。

expected_ref和intent必须来自该次已接受输入，不能在DB Busy或CAS冲突后拿“当前Task”重新生成一个operation_id冒充重试。首次create的expected_ref为空，其稳定task_id/请求幂等身份和原始请求digest进入intent；相同任务身份的不同请求拒绝。训练freeze阶段尚无freeze_id时，用固定来源版本和阶段参数作intent，不能用尚未产出的freeze_id反推operation_id。阶段产出的动态时间、资源探测结果不参与op身份，但会被固定版本/收据绑定。

恢复定位不依赖进程内缓存：若DB已切换，先从当前ref解出op并读取其确定性收据，核验phase/输入绑定，识别该阶段已应用；若DB未切换，仍用原expected_ref和固定输入重新算出同一op。读取同一收据即可找回原expected_ref和提案，不需要枚举版本目录。阶段已完成后进入下一阶段是新的显式操作，不把前一阶段的重试重新解释为下一阶段。

### 14.2 一次意图只绑定一个提案

仅hash文件名不能阻止同一op生成多个不同hash。因此增加**不可变文件收据**，不是数据库表：`payload-publications/v1/<operation_id>.json`；部署置于`scenario/payload-publications/v1/`。收据包含协议、task/project/kind/phase、expected_ref/父attempt、intent、operation_id、new_ref/digest/size及本次提议的父字段更新集。收据不包含“已提交”可变标志、lease token或当前任务状态。

计划接口`prepare_payload_publication(task_identity, phase, expected_snapshot, intent, payload, activation)`：

1. 锁外计算op、写完整版本文件并验证；版本文件无覆盖发布。
2. 锁外将完整收据以同样的无覆盖原语发布到确定性op路径。先版本、后收据；不能收据引用半成品。
3. 收据已存在：验证收据公式、身份、输入及其版本摘要。相同意图和提案返回同一版本；不同内容/激活参数报`PUBLICATION_OPERATION_CONFLICT`，绝不覆盖。两个不同字节提案竞争时，以首个完整收据为固定提案，另一个成为孤立文件。
4. 新代Worker发现既有收据时走显式`resume_payload_publication`，验证固定提案和业务证据后复用；不得简单重新序列化带新timestamp的数据再把冲突当作成功。提案的资源准入已失效时阻断发布，不能修改收据。重新规划必须成为有明确新输入意图的操作，不能自动换随机op规避冲突。

收据仅说明“这个操作曾准备了什么”；**只有Task表payload_ref说明当前采用了什么**。收据不能授权领取、恢复任务、更新lease或推断CAS已成功，不扫描收据目录来重建Task。全局不回退旧版本；新逻辑操作的op路径不同，即使JSON内容一样也不能复用旧ref形成ABA。

### 14.3 崩溃、重复及提交结果未知

| 断点/结果 | 重试或恢复行为 |
|---|---|
| 私有temp未写完 | 不可见为最终版本；不引用，不自动GC |
| 版本完整但收据未发布 | 相同op可重新准备；同digest版本验证后复用；未被收据选中的版本保留为孤立文件 |
| 收据完整、DB未提交 | 当前合法child按收据恢复；仍必须重新执行事务内关联/执行权/expected快照校验 |
| DB Busy/回滚 | 不推进Task/ref；原op重试，不生成新op |
| DB提交成功但回执丢失 | 当前ref等于收据new_ref时，合法执行者经授权核验可返回ALREADY_APPLIED，不重复激活、不增加attempt |
| 当前ref已是其他后继版本 | 返回SUPERSEDED或CAS_CONFLICT；不得恢复旧ref。收据存在不证明它曾被提交 |
| child lease失效或代数变化 | 旧执行者一律FENCED；新执行者取得执行权后方可恢复相同op |
| 当前ref文件丢失/损坏 | fail closed，不自动切回旧文件；由已有恢复流程和明确授权修复，不能静默重写当前版本 |

`inspect_payload_publication(task_id, operation_id)`是独立只读接口：返回当前指针是否等于提案、收据是否存在；不给写权限。过期Worker不能借“幂等返回”绕过fencing。Task已被其他流程推进后，仅查询可确认目前引用；不在无持久DB操作日志的前提下宣称证明了全部历史提交轨迹。

## 15. 父子关系与Repository发布事务

源码补证：repository.py:1090–1130的`_assert_preparation_execution_owner`在三项参数全未提供时直接return，且其SQL只读取child，没有强制parent关联；不能照搬为新接口。training_prepare_child.py:9–27已固定`trainprep_{task_id}`并检查child payload中的training_task_id/project_id。部署repository.py:369–395已强制`parent_id + '-prepare'`、child种类/执行权、同project及父种类；这些保护保留并增强。

计划入口分别为`publish_training_payload(parent_id, *, child_task_id, child_lease_token, child_execution_generation, expected_parent, verified_publication)`和`publish_deployment_payload(...)`，所有执行权参数无默认值，None/空token/非法generation立即拒绝。无通用“省略owner即可更新已存在父任务”的公开接口。初次create只允许INSERT不存在Task，不能通过upsert变成更新绕过口；旧activate/settle及retry/repair旁路也必须禁止直接写新ref或绕过READY发布。

**事务外**：核验版本/收据、读取并核验child的固定输入版本，确认其父ID/project；得到内部验证对象。该对象由受控Store构造，不接收外部API直接提交的任意dict证明。**事务内**：

```text
BEGIN IMMEDIATE
  now := 一次固定当前时间
  SELECT child与parent当前行
  强制 child.task_id == trainprep_{parent_id} 或 {parent_id}-prepare
  强制 child.kind == TRAINING_PREPARE 或 DEPLOYMENT_PREPARE
  强制 parent.kind == TRAINING 或 DEPLOYMENT_TEST，parent/child/请求project相同
  强制 child RUNNING、token相等、attempt等于传入generation、lease_expires_at > now
  强制 child.payload_ref与锁外验证的child输入快照相同
  核验op/收据绑定的task、project、phase、expected_parent及允许的字段更新集
  若当前ref == new_ref：核验授权和绑定后只返回ALREADY_APPLIED，不执行UPDATE
  否则强制parent QUEUED、完整expected快照相符、目标阶段转换合法
  UPDATE父payload_ref及同次READY的resource/caps/stage，条件CAS，rowcount必须1
COMMIT
```

父子ID必须由Repository从parent_id推导比较，不接受调用者“asserted_parent”布尔证明。不符合关系报`PUBLICATION_PARENT_MISMATCH`；执行权错误FENCED；父不再QUEUED报`PARENT_NOT_QUEUED`；快照冲突CAS_CONFLICT。任何失败回滚，已写文件保留，不修改任务状态、资源、assignment或attempt。事务内不做文件读取/hash、网络、JSON解析或fsync；只有预验证对象的字段比较和SQL。child输入若仍是legacy可变文件，不能凭ref相同认可其内容不可变，必须先完成第6.4节切换门槛。

训练的freeze阶段更新版本但保持pending能力；READY阶段把最终版本与门禁/资源更新合为一个事务。部署替换现行固定`prepared-{attempt}.json`约束为受控scenario版本ref，保留原中央分配和执行lease边界。FencedArtifactStore只能准备文件，不能自行决定父Task发布成功。

## 16. Claim完整快照与最终CAS

候选Scanner仍可只选小型调度投影；进入Payload准备前，另读完整候选行形成**PreparationSnapshot**。该只读操作与文件I/O都不持writer。不能把Scanner的少量列冒充完整快照。

最低必须比较：`task_id, project_id, kind, status, payload_ref, resource_key, required_capabilities, priority, queue_rank, attempt, stage, created_at, retry_of`。为覆盖现有TaskRecord回调可见的全部信息，初版保守比较tasks整行：还包括`result_ref, log_ref, progress, current_item, error, accepted, process_pid, process_create_time, process_command_hash, worker_id, lease_token, lease_expires_at, updated_at, finished_at, resource_wait_reason`及实际表中的annotation搜索元数据。字段以repository.py建表为准，未知新增列不能静默忽略；不以updated_at单独代替其他比较。

数据库raw required_capabilities JSON也保存原值比较；解析后的能力集合用于能力判断，不能因重新排序掩盖数据库变化。nullable字段使用明确的NULL等价比较，不把NULL当空串。Snapshot必须来自单次完整行读取，不能多次get拼出从未真实存在的状态。

最终短writer内保留Recovery一次，之后重读候选并逐字段比较；任何差异丢弃该候选的旧准备，不在writer内重新读Payload。随后用当前数据库事实重新做资源、Assignment、GPU Reservation及fencing判断；Assignment/Reservation不属于Task快照，必须在其原权威表和原事务中检查，不能把旧准备结果当准入许可。TaskRecord以外的admission_preparer依赖须声明并由最终admission再验证，不凭“整行一样”假定外部事实不变。

在同一BEGIN IMMEDIATE内完成比较与原CAS UPDATE（至少task_id/status/ref/attempt条件）以及attempt+1；SQLite writer排他保证两者之间不能插入其他writer，不能比较后先commit再领取。租约时间使用保守固定事务时间和现有hold规则，不因时间流逝把物理进程视为停止。文件摘要在锁外验证一次；已认可的不可变发布合同保证最终CAS之间字节不变。若保留区可被非协议写者修改，这个前提不成立，必须阻止切换，不能用writer内hash掩盖。

## 17. 删除与第一阶段保留策略

源码补证：artifacts.py:85起delete_task直接rmtree，既不查Task也不识别版本；app.py:12845起`_purge_terminal_training_job_record`先调用Repository.delete_terminal，再delete_task。现有先删行后删文件不能自动成为版本GC协议。

计划第一阶段：

1. 版本根及发布收据根为永久保留区；`delete_task`遇到这些目录必须在任何unlink/rmtree前整体拒绝，报`ARTIFACT_RETENTION_REQUIRED`。即使Task行已删除也保留，不做“只留当前版本”的GC，不删除孤立/历史版本，不修改收据。
2. 未来调用层将“Task记录已删、产物因版本策略保留”明确反馈为`artifacts_retained`；不能声称磁盘已释放。原删除API响应兼容处理需独立审计，不能吞异常造成DB已删而调用端误以为可重试重建同一task_id。
3. 对非版本legacy目录也不能提供随意删除仍被Task引用文件的入口：现有调用者只在Repository成功确认并删除terminal行后请求清理；普通ArtifactStore缺少DB视图，独立调用其旧delete_task不构成安全授权。设计中的受控cleanup协调入口负责调用顺序；有Task行或删除失败一律不清理。
4. 单次“查无引用→rmtree”存在TOCTOU，不作为并发证明。第一阶段清理同一task_id必须与既有创建身份隔离合同兼容；**如果无法证明没有并发重建，则保守保留整个目录，不物理删除**。不新增删除锁或Schema来补洞。版本化任务永远命中第1条，不需要锁内长时间rmtree。
5. GC今后须同时考虑Task当前ref、历史执行审计锚点和发布中间态；本轮只保留，明确承担磁盘增长成本。不通过改写当前ref、删除历史证据或孤立目录扫描来释放空间。

## 18. 禁止写旁路的覆盖与真实边界

保留区检查覆盖`ArtifactStore.atomic_write_json/append_log/artifact_path/delete_task`及Fenced对应方法。Fenced.atomic_write_json目前独立实现replace，必须在自身也拒绝保留区；不能仅修改底层Store。普通`artifact_path`不得向通用调用者返回保留区路径，包括通过`..`、绝对路径、符号链接/Windows junction别名到达保留区；即使Path是拿来读也改用专门read接口。内部版本路径解析器不对业务Handler公开。

`Path.write_text/write_bytes/open('w'/'a'/'x')`、shutil/os.replace/unlink/rmtree及取`artifacts.root / task_id`的调用点，按第3节已核查入口和读者实施静态检查/定向回归；涉及保留区的一律转专用发布/读取接口。`O_EXCL`只能保证创建时无同名，不能阻止之后再次open('w')。只读文件属性/chmod可作误写提示，不能当同权限进程隔离或不可变的证明。

**明确支持边界**：A是同一受控应用内的协作协议。Python私有方法、保留路径检查、静态检查无法阻止同OS账号的任意代码自行拼绝对路径写磁盘；同权限旧Worker、外部维护程序和人工覆盖都不在可证明保护内。必须覆盖现有内部写入口、排空旧发布者、限制非协议维护；检测到异常仅能fail closed。若验收要求抵御同权限任意写者或“hash后被外部替换”的攻击窗口，需要额外OS权限隔离/只读执行账户等独立方案，当前不承诺、不扩大实施。不给Claim加文件锁冒充对所有写者的约束。

## 19. 读者分类及正式Test晚期校验

| 读取类别/源码 | 应采用的引用 | 不允许的替换 |
|---|---|---|
| Worker实际执行、GPU admission准备、remote_training_tasks目标输入 | 此次候选/TaskLease携带并已核验的ref；Handler使用发布返回的新Task | 不在执行中随时get“最新ref”，不回退payload.json |
| 创建暂存：training_prepare_child.py:19 orphan、app.py标注幂等、material_batches.prepare_batch、smart audit创建检查 | Task尚不存在时保留明确的legacy暂存请求语义；Task存在后用其当前ref核验原请求身份 | 不把未发布暂存文件当Task当前数据；不把业务请求幂等改成字节随意相等 |
| 历史审计、模型/评分追溯 | 原执行绑定的ref、attempt、snapshot_id，而非未来重试的当前ref | 不机械替换所有payload.json为repository.get(task_id).payload_ref |
| 场景下载/模型保护、结果清理 | 保留scenario前缀与实际被引用路径；保留版本目录按第17节不清理 | 不因域路径改变绕开scenario_models保护或按旧清单删版本 |

`training_material_usage.py:569–598::assert_frozen_formal_test(project_dir, task_id, snapshot_id)`是checkpoint/scoring晚期门禁：它校验原snapshot_id、原Payload绑定、algorithm身份、history_admission、freeze中的snapshot/history一致性，然后查训练素材历史。当前函数硬编码读snapshot.json与payload.json；**既不是创建暂存读，也不是任意最新任务查询**。本次不得简单替换一行路径。

计划增加可信执行来源参数/对象，包含`task_id, execution_attempt, execution_payload_ref, snapshot_id`；来源是Worker开始执行时的TaskLease及随检查点持久化的只追加执行证据，而非外部请求任意提供的ref。历史读取入口核验该锚点、版本hash和原snapshot/history关系。执行证据是历史来源说明，不能用于改Task状态、Claim或指定Task当前ref，因此不新增Task Truth。写入证据不持Task writer，证据未完整绑定时不得认证正式Test。

现有项目没有已核实的通用“每attempt持久Payload引用锚点”可直接复用；不能宣称现有job.json已经提供该保证。实施前须把checkpoint/scoring真实调用者和最小锚点落点列入同一小专项审查（仓库静态搜索仅找到本函数定义，不能据此断言不存在外部调用者）。对于缺少锚点的旧历史记录，维持原有legacy证据门禁，无法证明对应版本时返回TRAINING_TEST_HISTORY_UNKNOWN，禁止猜测目录中哪个版本属于当次执行。不能依赖Task已删除后还可查询到当前ref。

## 20. 非Payload证据：既有保护与不可偷换的保证

| 文件/入口（基线） | 已有完整性/恢复事实 | 本设计处理及失败语义 |
|---|---|---|
| input-freeze.json；remote_training_tasks.py:700/1068；remote_training_inputs.py:20–37 | 远程输入读取会比较input_freeze_id并重算_training_input_freeze_digest；绑定输入/快照/历史契约；文件本身仍由可变atomic_write写入 | 保留重算与来源关系检查；Payload hash只保护ref/id字段。缺失/不一致不得READY恢复或执行，不重建为当前GT |
| snapshot.json；remote_training_tasks.py:1079及1182；snapshots.py:574–585 | snapshot_content_matches_identity可按canonical内容重算snapshot_id（排除snapshot_id/created_at）；persist_snapshot使用内容ID路径并比较已有内容，任务目录副本不因此自动不可变 | 不把“函数存在”说成所有读者都已调用。正式Test当前只比较snapshot_id，未在该函数重算内容；这个缺口保留为明确风险/实施门槛 |
| dataset-revision.json；remote_training_tasks.py:1084/1188；snapshots.py:174–231 | ensure_dataset_revision从records/schema/provenance按版本重算revision并拒绝冲突；READY恢复会交叉比较prepared/snapshot/revision身份 | 现有身份交叉比较不等于对每个文件原始字节SHA校验；继续按原canonical协议验证，不擅改ID算法 |
| prepared-input.json、input-plan/manifest.json、resource-admission.json/resolved-resources.json | _validate_ready_publication:1414起检查owner、冻结ID链、deferred计划或实体bundle；本地资源证据要求存在 | READY标记不是独立真相；继续完整恢复验证，不能因Payload有hash就跳过 |
| remote-training/training-bundle.zip与模型/远程对象 | READY恢复:1558/1574附近核本地size/SHA，远程provider.stat size/SHA及source身份 | 继续原恢复合同；远程未知/损坏阻断，不释放资源保护或替换为未核验对象 |

这些文件仍可能存在“旧代最后一次校验后replace”的一般窗口。A只消除Payload文件窗口，不能证明这些可变证据同时被冻结。第一阶段不得宣传跨文件原子快照；若Claim/执行依赖其中内容，原Owner的内容重算/来源匹配仍必须在正确使用点成立。即使新Payload增加证据digest，也只能检测变更，不能凭空保证旧证据在任意后续时刻可用。

本轮不批准把所有证据文件一起版本化；若实施验证表明证据跨代覆盖导致现有恢复校验可被绕过，必须另列最小修复设计，暂停受影响路径迁移。正式Test历史锚点需同时保证对应snapshot/freeze证据可恢复，否则第19节的Payload锚点仍不足以认证评分。已有stage/资源门禁和失败状态继续由原Owner处理，不在设计中引入第二套恢复状态机。

## 21. Windows/Linux发布与持久化支持边界

统一计划原语`publish_complete_file_no_replace`：在同文件系统私有暂存区mkstemp（O_EXCL）→完整写入→flush→fsync→关闭→读回验证→`os.link(temp, final)`无覆盖建立最终名→持久化目录（适用平台）→清理temp名字。**不得在最终名上O_EXCL后边写边暴露**；不得以exists再replace作为无覆盖原子发布。版本和收据均用此原语，收据只在版本完成后发布。临时名字没有业务意义，也不能交给Claim。

| 平台 | 目标保证 | 不支持/失败处理 |
|---|---|---|
| Linux本地支持硬链接及目录fsync的文件系统 | 完整inode先同步，再link；同步最终目录以及新建路径涉及的父目录；收据也同步后才允许DB引用。进程崩溃不会暴露半个最终文件；目录fsync补足仅fsync文件不保证目录项持久的问题 | EXDEV/EOPNOTSUPP/ENOSPC/EIO/目录fsync失败均停止发布；不降级成覆盖rename或copy到最终名 |
| Windows本地NTFS、同卷且支持os.link | 私有文件完整写入/flush/fsync后关闭，再硬链接发布；目标存在只验证复用，绝不覆盖；共享占用/杀毒软件引起失败清晰报错，可对同op作有界重试 | Python普通目录fsync不能照搬Linux协议；不宣称任意掉电时目录项持久。第一阶段仅承诺已验证平台上的进程崩溃恢复/检测，不宣称跨SQLite与NTFS的断电原子提交 |
| 网络共享、FAT/exFAT、未知ReFS配置、跨卷或不可靠目录同步后端 | 不属于首版已支持的不可变发布后端 | 启用前能力验证；不支持时PAYLOAD_PUBLICATION_BACKEND_UNSUPPORTED，保留原路径或阻止迁移，不能默默弱化 |

文件fsync、link、目录fsync都在BEGIN IMMEDIATE之外。DB提交失败留下完整孤立文件；进程崩溃后通过收据与Task当前ref恢复，不依赖临时内存。硬链接temp别名在发布后不再写入；关闭所有写句柄，清除私有别名仅影响临时目录，不改变版本。文件内容相同的复用也要核验最终对象，不信任存在性。

Linux即使完成目录同步，整个系统耐久性仍取决于文件系统/硬件及现有SQLite synchronous配置；本轮不改SQLite持久化参数，不保证两个独立持久化域共同掉电原子性。Windows掉电后若Task引用缺失文件，必须fail closed并保留证据，不写回任意旧版本。若产品要求Windows严格掉电持久发布，需要另行验证Win32元数据持久化方案；本设计不以管理员卷flush或未经验证API作默认方案。

平台依据（文档核对，不是本机实验）：[Python os.fsync](https://docs.python.org/3/library/os.html#os.fsync)说明Python缓冲flush与文件同步的关系；[Linux fsync手册](https://man7.org/linux/man-pages/man2/fsync.2.html)明确文件同步不替代目录同步；[Microsoft FlushFileBuffers](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-flushfilebuffers)描述句柄刷新及系统限制。以上不构成本项目Windows/Linux实测通过声明。

## 22. 增量实施文件与必要回归设计（仅设计）

在第10–11节基础上增加，不授权现在修改：

| 拟修改文件 | 具体职责/边界 |
|---|---|
| task_runtime/artifacts.py | ref解析/hash验证、完整文件无覆盖发布、确定性收据、保留区与删除保护；不决定Task状态 |
| task_runtime/worker.py | Fenced写接口禁止保留区旁路、执行者显式提交发布；保留执行代数保护 |
| task_runtime/repository.py | 两个强制owner的发布入口、父子关联、完整快照CAS/幂等结果；原激活旁路收敛；不新增Schema |
| remote_training_tasks.py、deployment/scenario_preparation.py、training_prepare_child.py | 稳定意图、分阶段版本发布和跨代恢复；不改变Task/Assignment状态体系 |
| training_material_usage.py及实际checkpoint/scoring证据调用者 | 执行/历史锚点与正式Test门禁，具体调用者待窄范围确认，禁止机械改路径 |
| 第3节创建者/第19节读者，特别app.py删除协调处 | 分批接入创建/暂存/执行/保留语义；不是授权全文件重构 |

追加的定向回归设计：

1. 新进程仅凭DB ref验证摘要；重启后丢弃全部descriptor仍能验证；同名文件篡改、路径别名、缺失版本均拒绝。
2. 同op同内容、同op不同内容、跨child代数恢复、DB ack丢失、已被后继版本取代；失效token即使ALREADY_APPLIED也不能走写入口。验证只读inspect无副作用。
3. 无关合法child、跨project、错误kind、缺失owner任一字段、伪造父ID均拒绝；训练/部署正确身份分别成功。
4. 参数化改变第16节每一个快照字段，原准备不能Claim；原Task attempt、lease、GPU与Assignment合同继续保留。
5. generic/Fenced artifact_path/atomic_write/append/delete以及直接Path写入静态调用点覆盖；在保留区存在时delete_task不先删部分目录，Task仍引用时不删文件，物理保留结果明确。
6. 历史Task已重试或删除后，正式Test仍用可信执行锚点；无锚点/错snapshot/history/freeze拒绝；创建暂存幂等仍用原请求合同。
7. 逐个修改非Payload证据内容、ID、bundle size/SHA和remote metadata，原恢复门禁不能被Payload版本化绕过。区分“会检测并阻断”和“能自动修复”，不把两者混为一谈。
8. Windows/Linux独立多进程no-replace竞争，进程终止于每个文件/收据/DB阶段、写入/fsync/link故障注入；硬链接不支持时明确拒绝。掉电耐久性另设平台专项，普通单元测试不冒充掉电实验。
9. 文件/hash/fsync延迟期间另一连接可取得writer，发布事务禁止文件I/O；保留前版所有Claim/Recovery回归设计。

本次没有执行上述测试，也没有编译、性能实验或CI运行；不得据此宣称实现已验证。

## 23. 独立审计结论与尚未解决项

本次只完善方案A的接口和失败语义，不引入B，不重写原源码台账/交错/A-B比较/回归方案。未新增Schema或当前Task真相；Task.payload_ref仍是唯一当前版本引用。

**可以确定的设计选择**：hash永久编码进ref；固定意图op＋不可变收据绑定单一提案；发布执行权不可省略；父子ID/project/kind事务内强校验；Claim完整快照重查；保留版本不GC；文件I/O在writer外。

**实施前仍需独立审计/验证，不能标成已解决或已通过**：

- 正式Test/checkpoint实际调用者与最小持久执行锚点落点，以及snapshot/freeze历史证据的可恢复性；没有这些不能安全替换历史payload.json读取。
- 非Payload证据仍是各Owner的既有合同；尚未证明跨代覆盖风险被全路径完整性校验覆盖。本设计不自动解决其文件并发问题。
- Windows严格掉电持久性不在首版承诺；NTFS/Linux硬链接及目录同步支持均未实际验证。若验收要求严格掉电保证，Windows不得按本草案直接宣称支持。
- 同权限任意写者无法靠Python API阻止；必须确认内部调用点覆盖和旧进程切换门槛。需要强对抗边界时另审OS隔离，不偷偷扩大到文件锁。
- `artifacts_retained`与原删除API响应的兼容、同task_id重建限制需在实施前确定；无法证明安全时保留目录，绝不自动GC。
- op冲突后的资源重新规划不能无条件自动继续；固定提案失效须阻断并以明确新意图另行发布，不能借新随机ID冲淡幂等性。

本轮无子Agent新委派，主模型负责九项协议补全与源码复核，避免重复盘点全仓；前版实际委派记录按第12节保留。仅提交本修订设计供ChatGPT独立审计；没有实现验收、Git提交、推送或CI通过结论。P2B-4A-2B实际重构继续暂停。
