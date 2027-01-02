# AI 开发接续入口

## 2027-01-03 · CL-R4 第五阶段第六轮 P1Z 三项修复（基线 `4a5edda78`）

- **实现提交**：`9608a1e51`（`MaterialLibrary.vue` 临时缓存回显与操作资格隔离、新增 `native-cache-integrity-clr4.spec.ts` 真实缓存安全反例）、`3b99b9b56`（P1Z 测试合同与 P1Z-03 交互诊断后测试适配、`native-material-experience-clr4.spec.ts` 样本范围补充验证）。仅改上述源码/测试与本轮文档；分支 `feature/external-algorithm-publishing`，`VERSION.txt` 保持 `42.24.615`；未改缓存公共模块、`useReadScope`、`http.ts`、`Materials.vue`、`App.vue`、负样本池、API/DB/Task/GT/训练/存储/转换/CI Workflow/AGENTS 与四份受保护文档。
- **P1Z-01 根因与调整**：正式 standalone 素材库已批准内层使用“全部”而非旧“全部素材”页签；原 P1Z 测试仍按旧文案查找。测试现用 `getByRole('tablist',{name:'素材状态'})` 精确限定，断言六状态顺序 `全部/待标注/待审核/已标注/未检查/已处理`、内层无重复正/负样本页签，保留“已标注”4 张与切回“全部”12 张及后续完整工作流。`native-material-experience` 补充正样本三状态顺序、在正样本范围点击“未检查”再点“全部”仍保留 `sample_kind=positive`，以及“查看全部素材”仍负责清除样本范围。嵌入素材库旧页签用例 `frontend/tests/material-library.spec.ts` 1 passed；产品文案未改回旧值。
- **P1Z-02 运行根因**：`87b2e8fe1` 曾恢复 `MaterialLibrary.vue::load()` 的缓存页面与滚动预显示；`2bedcb19b` 改为统一 `readSnapshot`/`refreshReadSnapshot` 后移除了该预显示。返回素材库时 `restoredExplicit` 存在使 `requiresAuthority=true`，页面先因 `loadedScope` 不匹配被置空，随后 `refreshReadSnapshot` 等待被测试挂起的主列表 GET，因此出现 0 张卡片、URL/筛选保留但无滚动恢复、无“正在更新素材”提示；旧浏览器测试在修改前真实失败为 0 张（Timeout 3000ms）。
- **临时回显实现与边界**：仅在 standalone、`load(clamp=true)` 且 `requiresAuthority`、无更可信页面、`!filteredAll`、`!deletePending`、`!force`、`!verifyDeleteSurvivors`、`!refreshCounts`、无 pending task（`hasPendingReadSnapshotTasks(['materials'], projectId)`）时，用既有 `readCachedSnapshot` 读取同一 `contextKey`（应用筛选含排序 labels + 页码）快照；快照身份/账号/项目/TTL/失效仍由既有 `workspace-read-cache` 管理，未新增缓存或 key、未改 TTL 与写入合同。只设置 `page` 并置局部 `provisionalEcho=true`；不写 `selected`、不提前设置 `loadedContext`/`loadedScope`、不使用缓存 revision 作为核验结果。后台仍走原 `refreshReadSnapshot` + `confirmMaterialSelection` + 403/500 逻辑。
- **回显期操作隔离**：网格与列表复选框、单卡主要操作及更多菜单中的 AI 预标注/质量检查/加入负样本池/改名/删除、详情删除、本页全选/反选/FILTERED 全选、批量操作、导出、清空项目、分页、上传后选择恢复均通过 UI disabled 与业务入口（`choose`、`cardAction`、`detail delete`、`choosePage`、`invertPage`、`excludePageSelected`、`selectFiltered`、`startDelete`、`bulkMore`、`emitBulkAction`、`exportSelection`、`openClearProject`、`confirmClearProject`、`restoreUploadedSelection` 等）双重拦截；只读查看图片/详情、筛选和正常导航保留。`500` 后 `provisionalEcho` 不因 busy=false 自动解除，刷新成功才解除；读取 403 清除页面/选择/滚动与临时状态并恢复禁止回显。滚动恢复使用 token + 当前 `contextKey` 身份校验，一次性消费真实 `restore_scroll`，用户 wheel/touchmove/keydown 或切筛选/分页/卸载均取消，不写死 260px，权威响应不重复跳动。
- **P1Z-03 真实诊断与修复**：1440×900 原 12 张场景本地复现相同 **328px**（`multi card 0 card.top`）。分步 JSON 显示 `selected` 时 `scrollY=0`，仅 `before-hover-card6` 到 `after-hover-card6` 时 `scrollY` 变为 `328`；card 0 视口 top `411.5→83.5`，但 card 5/6 文档 top 始终 `659.984375`；card 6 中心点落在 `sticky` `.material-bottom-dock.docked`（top 778、bottom 888）覆盖区域，滚动后中心命中才回到卡片内；无 `window.scrollTo`/`element.scrollIntoView` 产品调用、无网络请求、无排序变化，仅一条 `scroll-event:328`。复选框 top 667.984–699.984 仍位于操作栏上方。产品布局/卡片 CSS 未改；仅将 P1Z 测试在粘性栏出现后对卡片 6 的 hover 目标改为卡片可见上部（正常 Playwright 指针位置），保留 1px 容差、全部卡片/内部字段/网格/无溢出/页面 scrollX/Y 稳定性、单选/多选/部分取消/清空/touch 与 12 张顺序 ID 断言。修复后各状态 `scrollY=0`、card top 均 `411.5/659.984375` 稳定，multi/partial/cleared 全部通过。粘性栏仍覆盖第二行下半部，卡片中心 hover 或下方操作需滚动露出，本轮未改变该产品布局。
- **缓存安全反例（新增 4 条，真实业务逻辑）**：挂起权威 GET 时显示 12 张缓存且滚动/URL/提示恢复，原显式选择不提前为已选、批量栏不存在、网格/列表勾选与危险操作禁用、清空项目入口无弹窗、卡片更多菜单写入项禁用而查看图片可用、无写请求；放行后 summary 核验原选择并恢复 1 张。临时 500 保留回显但保持锁定，刷新成功后恢复；读取 403 清空。revision 变化不调用 summary 且不恢复；同 revision 成员核验失败（summary count=0）不恢复。接受真实 material-batches 删除任务后返回，在 pending task + 主列表 GET 挂起时无 `material-results`/缓存卡片回显；放行后才由权威响应显示。同时重跑原 403/500/写 403 用例通过（5 passed）。
- **本地验证（LOCALLY_VERIFIED）**：`npm.cmd run build` **退出码 0**（vue-tsc、Vite、离线 Vue 校验、独立 SPA 校验 137 本地资源）；`npx playwright test tests/browser/vue-material-filter-visual.spec.mjs --reporter=line` **4 passed**；`frontend/tests/native-cache-integrity-clr4.spec.ts` 定向 **5 passed**（4 新增 + 原 403/500 用例）；`native-material-experience-clr4.spec.ts` 定向 **1 passed**；`frontend/tests/material-library.spec.ts` **1 passed**。未运行全仓 pytest、完整 Playwright、全量 Node、规模/压测或未受影响的缓存全集。
- **证据（本地 artifacts，未提交）**：`artifacts/test-runs/CL-R4-P5/final-06-p1z02-before-no-cache-echo-1366x768.png`、`final-06-p1z02-real-held-authority-1366x768.png`、`final-06-p1z02-real-verified-selection-1366x768.png`、`final-06-p1z02-{500-provisional-locked,403-cleared,revision-rejected,membership-rejected,pending-no-cache-echo,echo-held-authority,echo-verified-selection}-1366x768.png`、`final-06-p1z03-before-step-diagnostic.json`、`final-06-p1z03-before/after-state-geometry.json`、`final-06-p1z03-before/after-*.png`、`final-06-material-{positive,all,negative}-1440x900.png`、`final-06-p1z-material-grid-1440x900.png`。截图实际 viewport 与文件名一致。
- **CI 与边界**：基线 `4a5edda78` 的 P1Z Run `53312431988` / Job `165113025047` 保持 `CI_FAIL` 记录；本轮推送后按最终准确 SHA 单次查询并如实记录，`gh` 未认证则 `CI_QUERY_BLOCKED`；未以历史 SHA 结果替代。完整回归交 GitHub CI；生产、真实硬件、真实训练/转换/存储继续 `NOT_VERIFIED`/`HARDWARE_PENDING`。

## 2027-01-02 · CL-R4 第五阶段第五轮转换环境发现测试时序收尾（基线 `8266d3201`）

- **实现提交**：`5fa32c3c9`（仅修改 `frontend/tests/native-conversion-discovery.spec.ts`：统一候选完整用例改用可控时钟并显式等待检测/资源状态完成，增加资源证据失效后重新读取恢复、相同资源证据后台刷新及 final-05 截图）。分支 `feature/external-algorithm-publishing`；`VERSION.txt` 保持 `42.24.615`；未改任何 Vue/TypeScript 产品源码、缓存/任务身份/日期布局专项、后端 API/DB/Task/转换核心、CI Workflow、AGENTS、四份受保护文档；`EXISTING_FEATURE_PRESERVATION.md` 因无页面行为变化未改。
- **P5-FINAL-02 根因（已用确定性反例验证）**：完整用例原先只用 `page.clock.setFixedTime(...)`，它冻结 Date 但不控制页面定时器。检测接口在约 300ms 后返回 `detection.state=checking`，页面因此通过 `useVisibleRefresh` 安排 3000ms 后台资源刷新；同一测试的资源列表 GET 固定返回 `detection.state=available`。若后台轮询在检测响应后、分页候选读取后以及最终点击编辑前触发，资源 `checking→available` 使 `resourceSnapshotFingerprints` 中资源指纹发生变化，`resourceStillMatches` 判定原候选证据失效，`discoveryCandidateActive` 为 false，页面显示“关联资源证据已变化，…请重新读取环境信息”，编辑按钮禁用。CI 慢速执行时更容易在翻页返回后触发；本地普通执行通常先完成点击或轮询先发生，因此未直接超时，但安全保护本身是正确的。
- **确定性复现证据**：在原失败用例中临时使用 `page.clock.install` 并在翻页返回第一页后手动 `page.clock.runFor(3000)` 触发一次后台轮询，得到：
  - `P5-RACE-REPRO {"count":100,"disabled":true,"stale":1}`
  - 与 CI 失败状态一致：100 条分页候选保留、出现关联资源证据变化提示、编辑已登记资源按钮为 disabled；未发生任何 PUT/POST/detect 写操作。该确定性反例证明原测试存在时序竞争，而非产品安全保护缺失；临时诊断代码未提交。
- **测试时序修复**：
  - 完整用例改用 `page.clock.install({time:...})` 控制页面定时器；新增资源列表 GET 计数。
  - 点击检测后不再使用 `waitForTimeout(350)`，改为等待真实界面状态 `检测中`；随后显式推进一次 `page.clock.runFor(3000)`，等待资源 GET 计数 +1 且界面进入 `工具检测通过`，确保后续候选读取绑定已稳定的 available 资源指纹。
  - 后续 101 条分页、编辑弹窗、409 修改配置拒绝、合法保存、候选头、禁用后保存拒绝、无副作用等原断言全部保留并通过。
  - 既有后台轮询交叉用例（poll-before-page / page-before-poll）保留原断言并扩展：证据失效后编辑禁用、截图；点击“读取环境信息”重新绑定最新资源证据后 100 条分页保留、警告消失、编辑恢复可用、弹窗可打开并取消，无写操作。
  - 新增“相同资源证据后台刷新”用例：`checking` 资源在分页请求期间经受控后台轮询返回相同内容，分页 1 条/100 条、筛选、编辑资格保留，不误报证据变化，无写操作。
- **本地验证（LOCALLY_VERIFIED）**：`npx playwright test tests/native-conversion-discovery.spec.ts --reporter=line` **8 passed，0 failed**；其中原失败用例 **1 passed**，后台轮询交叉两用例 **2 passed**，相同证据刷新 **1 passed**。仅修改测试文件，按本轮指令未重复执行前端构建；未运行完整 Playwright/全仓 pytest/全量 Node。截图（本地未提交）：`artifacts/test-runs/CL-R4-P5/final-05-resource-evidence-changed-disabled.png`、`final-05-recovered-candidate-editable.png`、`final-05-edit-dialog-open-1440x900.png`。
- **CI 与边界**：基线 `8266d3201` 的 Push Frontend Runtime Stabilization 失败（Run `53303957522`，Job `165075970597`，489 passed / 1 failed，失败步骤 `Focused Vue preview Chrome interactions`）记录为 `CI_FAIL`；最终提交推送后按准确 SHA 单次查询，`gh` 未认证时记录 `CI_QUERY_BLOCKED`。真实硬件/生产保持 `HARDWARE_PENDING`/`NOT_VERIFIED`。

## 2027-01-02 · CL-R4 第五阶段第四轮日期布局与 CI 收尾（基线 `b44690550`）

- **实现提交**：`206d0f67c`（转换记录日期组独占整行、内部 Element Plus 包装层/原生日期输入可收缩、保留原 2px 边界断言并增强真实日期/查询/清空交互回归、final-04 截图）、`42525a6f7`（桌面维持原有 5 个等宽筛选字段列，700px 以下恢复 auto-fit）。分支 `feature/external-algorithm-publishing`；`VERSION.txt` 保持 `42.24.615`；未改缓存专项、任务身份专项、后端 API/DB/Task/转换/存储核心、CI Workflow、AGENTS、四份受保护文档。
- **P5-FINAL-01 根因**：`ConversionHistory.vue` 的 `.history-filter-dates` 原先只 `grid-column: span 2`。在 760×720 下筛选字段 Grid 为 5 列（每列约 120.8px），日期组只分到约 249.6px，每个 `.el-input` 外层仅约 120.8px；而 Element Plus `.el-input__wrapper` 的 `min-width:auto` 不能收缩到原生 `input[type=date]` 的最小内容宽度以下。本地 Windows Chrome 测得 wrapper 固有宽约 133px（超出外层 12.2px，外层 `scrollWidth=133 > clientWidth=121`，结束输入框右边界超出日期组 1.2px，原测试 2px 断言因此恰好通过）；GitHub Linux Chrome 原生日期控件最小内容宽度更大，结束输入框右边界超出日期组 15.203px，触发 CI 第 62 行原有断言失败。**Windows 本地未复现 CI 的 15.203px 数值，但已复现同一内部溢出根因（wrapper/outer scrollWidth 超出与外层 12.2px 溢出），未归咎于偶发环境。**
- **修复前实测（本地 Chrome）**：
  - 1440×900：dialog body 1118px，fields 780px（Grid 约 149.6px×5 有效列），日期组 307.19px，起止外层 149.59px，wrapper 149.59px，input 127.59px，结束输入框右边界 494.19px（组右 505.19px，越界 -11px），wrapper 右边界 = 组右边界（0px）。
  - 760×720：dialog body 710px，fields 636px（Grid 5 列 120.797px），日期组 249.59px（`scrollWidth` 262），起止外层 120.797px，wrapper 133px（`scrollWidth` 133，结束 wrapper 右边界超出日期组 12.2px），input 111px（结束 input 越界 1.2px）；操作按钮组 256px 在下一行，无重叠。
- **修复方式**：`.history-filter-dates` 改为 `grid-column:1 / -1; width:100%; max-width:420px; min-width:0`，独占一整行并获得 420px 的稳定分组宽度；内部 `.el-input` 保持 `flex:1 1 0; min-width:0`，通过局部 `:deep(.el-input__wrapper){min-width:0;max-width:100%}` 与 `:deep(.el-input__inner){width:100%;min-width:0;box-sizing:border-box}` 让包装层与原生日期输入在分组内收缩，不裁切内容、不隐藏日历图标、不修改 Element Plus 全局样式。
- **修复后实测（本地 Chrome）**：
  - 1440×900：fields 780px（5 个筛选字段各约 149.6px，无空列）；日期组 420px（x198→618）；起止外层/wrapper 各 206px（`scrollWidth=206` 无内部溢出），input 各 184px；结束 input 右边界 607px（组内 -11px，原 2px 断言通过），wrapper 右边界 618px = 组右边界；操作按钮组 256px 位于同一行右侧无重叠。
  - 760×720：fields 636px（5 个筛选字段各约 120.8px）；日期组 420px（x62→482）；起止外层/wrapper 各 206px（`scrollWidth=206`），input 各 184px；结束 input 右边界 471px（组内 -11px），wrapper 右边界 482px = 组右边界；操作按钮组位于下一行，无重叠；开始/结束日期纵向位置一致。
- **测试与证据**：`npx playwright test tests/native-conversion-experience-clr4.spec.ts --reporter=line`，原失败用例完整通过 **1 passed**；保留原 2px 越界断言与同排/左序断言未放宽，新增 wrapper/外层 `scrollWidth` containment 断言、真实日期输入/日历指示区点击/查询参数/清空筛选验证，以及多记录、长错误、风险提示、详情、表格无横向溢出断言。`npm.cmd run build` **BUILD_EXIT=0**。新截图（本地未提交）：`artifacts/test-runs/CL-R4-P5/final-04-conversion-multiple-records-1440x900.png`、`artifacts/test-runs/CL-R4-P5/final-04-conversion-dates-760x720.png`。
- **CI 与边界**：基线 `b44690550` 的 Push Frontend Runtime Stabilization 失败（Run `53287790606`，失败 Job `165025198675`，489 passed / 1 failed）已记录为 `CI_FAIL`；本轮提交推送后按最终准确 SHA 单次查询，`gh` 未认证时如实记录 `CI_QUERY_BLOCKED`，不引用旧 SHA 结果。未运行全仓 pytest、完整 Playwright、全量 Node 或未受影响缓存专项（第三轮已独立通过）。真实硬件/生产继续 `HARDWARE_PENDING`/`NOT_VERIFIED`。

## 2027-01-02 · CL-R4 第五阶段第三轮最终缓存时序及任务身份收尾（基线 `478fb32a3`）

- **实现提交**：`2a9b25f2e`（同一任务旧响应时序保护、跨接口任务观察、取消/超时/作用域失配保护、共享 `MATERIAL_IMPORT` 身份校验与定向反例）。分支 `feature/external-algorithm-publishing`；`VERSION.txt` 保持 `42.24.615`；未改后端 API/权限/DB Schema/Task 安全核心/正式 GT/转换核心/ZIP 核心/CI Workflow/AGENTS/四份受保护文档。
- **P5-LAST-01（同一任务迟到响应破坏缓存保护）**：根因是旧实现只隔离账号/项目 `scopeVersion`，同一作用域内同一任务的多个读取/确认请求没有请求发起顺序或写操作边界；旧读取晚于新读取或晚于确认/重试返回时仍会执行 `observeReadSuccess`/`observeMutationSuccess`，导致 SUCCEEDED 后旧 RUNNING 重新 begin pending，或确认 RUNNING 后旧 AWAITING_CONFIRMATION 提前 complete pending；另外 `withRequestDeadline` 超时/取消只拒绝外层 Promise，底层操作继续时旧实现未检查内部 `signal.aborted`，迟到响应仍能写入观察。修复：
  - `http.ts` 为每次 `request` 分配请求起始序号 `observationSequence`；按 `projectId:taskId` 维护同一作用域内任务观察顺序状态，所有 `storage-imports/{id}`、通用 `tasks/{id}`、`tasks` 列表、`material-batches` 详情/列表/by-request、`import/jobs` 列表/详情共享同一任务身份。
  - 读取响应只在 `requestSeq >= mutationBoundarySeq` 且 `requestSeq >= lastReadSeq` 时生效；旧读取被拒绝。成功确认/重试/创建等 mutation 响应分配新的 `mutationBoundarySeq` 并重置读取序号，使此前发起的读取不能覆盖新周期；较旧的 mutation 响应由 `lastMutationRequestSeq` 拒绝。
  - 读取失败（非取消/超时）推进 `lastReadSeq` 作为顺序边界，但不写入任何成功/终止状态；旧读取仍被拒绝，后续更高序号真实终态仍可解除保护。取消、超时、内部 signal 已中止或作用域版本失效的响应不写任务观察状态。
  - 合法新确认或 retry 后仍可重新登记 pending（不设永久终态黑名单）；不同任务 A/B 使用独立 key；同一任务跨接口共用时序，不维护互相冲突的独立状态。
  - 顺序状态仅在当前作用域有效，作用域版本改变即清空；同一作用域内按 LRU 上限 512 个任务键淘汰，避免无限增长。
  - 修复前实测：A `accepted true` → `SUCCEEDED false` → 迟到旧 `RUNNING` 后 pending 变 true；B 确认 `RUNNING true` → 迟到旧 `AWAITING_CONFIRMATION` 后变 false；C 正式 storage-imports `SUCCEEDED false` → 迟到通用 `tasks/T RUNNING` 后变 true；本轮 7 个新增反例先全部失败。修复后 A 迟到 RUNNING 保持 false，B 迟到 AWAITING 保持 true，C 迟到通用 RUNNING 保持 false；D 旧终态不解除 retry 新周期，取消/超时/失败场景与后续真实终态均通过。
- **P5-LAST-02（存储导入 kind 与正式页面不一致）**：新增共享纯函数 `frontend/src/app/task-identity.ts:isMaterialImportTask(value, projectId, expectedTaskId?)`，`StorageImport.vue:validTask` 与 `http.ts` 的 storage-imports scan/confirm/`storage-imports/{id}` 读取统一使用：要求响应为对象、`task_id` 非空字符串、`project_id` 精确匹配当前项目、`kind==='MATERIAL_IMPORT'`，预期任务 ID 存在时还必须匹配；错误/缺失/空/大小写异常 kind 或错误 task/project 均不登记、不解除、不创建无关 pending。未给所有接口强加不存在的字段：generic `tasks` 仍只接受 `MATERIAL_BATCH`/`MATERIAL_IMPORT` 且校验 id/project；import job/material-batch 保持既有合同。补齐 `storage-import.spec.ts` 仅缺 kind 的 fixture。实测错误 kind 不清 pending（修复前 false/错误解除），缺失/空/小写 kind、错误 task_id、错误 project_id、缺少 task_id 均安全拒绝；正确 `MATERIAL_IMPORT` 与身份可解除；错误 kind 的活动响应不再新建 pending；`tasks/U` 的 TRAINING 终态不能解除存储导入 U；confirm 错误 kind 不清原保护。
- **定向验证（LOCALLY_VERIFIED）**：`npm.cmd run build` **BUILD_EXIT=0**（vue-tsc、Vite、Vue 离线校验、独立 SPA 构建与离线校验）；`workspace-read-cache.spec.ts` **17 passed**（新增 LAST-01 A～H 与 LAST-02 A～E 反例全部覆盖）；`native-cache-integrity-clr4.spec.ts` **5 passed**（公共池 r1→r2→返回、revision=4、分类强制刷新、403/500、缓存复用保持）；`storage-import.spec.ts` + `native-zip-import-ownership.spec.ts` **22 passed**。合计本轮本地定向 **44 passed，0 failed，0 skipped**（不含未执行套件）。未新增页面或截图；未重复执行未受影响的节点/质量/转换视觉用例。
- **边界与后续**：真实 storage-import 页面已继续使用 `freshSignal`/abort/validTask 取消与身份保护；共享 HTTP 观察不再依赖页面取消才能避免乱序。若用户离开所有任务观察入口，pending 仍按上一轮策略保守真实 GET 直到观察终态或作用域变化；未新增轮询/第二套任务系统。最终提交推送后按最终准确 SHA 单次查询 CI；`gh` 未认证时如实记录 `CI_QUERY_BLOCKED`。真实硬件/板端 `HARDWARE_PENDING`，真实存储导入/生产/SDK `NOT_VERIFIED`。

## 2027-01-02 · CL-R4 第五阶段第二轮最终定向收尾修复（基线 `70684cbc6`）

- **实现提交**：`171467332`（公共池权威读取回写缓存、强制刷新替换在途请求、revision family 失效、索引身份与 catalog 隔离）、`29e6c5a23`（存储导入读取观察、异步任务真实身份核验与完整生命周期闭环、同账号跨项目 pending 保留、账号/项目作用域版本防护）、`cb534c3fe`（转换记录日期组整体换行、final-02 证据路径隔离）。分支 `feature/external-algorithm-publishing`；`VERSION.txt` 保持 `42.24.615`；未改后端 API/权限/数据库 Schema/Task 安全核心/正式 GT/转换核心/CI Workflow/AGENTS/四份受保护未跟踪文档。
- **对上一轮交接的修正**：上一轮记录“项目/账号切换清空 pending”；本轮按真实生命周期改为 **账号切换清空 pending 与作用域版本，同账号切换项目保留各项目独立任务标记**，避免切回项目后任务仍在运行时被旧缓存误认为已完成；同时所有 HTTP 观察都绑定请求开始时的 scope version，旧账号/旧项目响应不得解除新作用域保护。
- **FINAL-P5-01（公共池权威读取回退旧缓存）**：根因是 `PublicNegativePool.loadRows()` 在 `requiresAuthority` 时直接调用 `read(signal)`，虽然当前页面更新为服务端最新结果，但同一查询身份的旧快照没有更新或失效；重新进入命中旧缓存。修复：`workspace-read-cache` 的 `refreshReadSnapshot` 增加 `force/family/revisionOf` 选项；强制刷新不会加入在途旧 flight，而是中止旧请求并由旧请求的 controller/family epoch 双保险阻止迟到响应写回；普通 `readSnapshot` 与强制刷新共用同一写回路径，成功且无 pending task 时写入最新快照，同一 `public-pool` family 下 revision 字符串不同的其他分页/筛选快照按真实数据变化失效，不做数值大小猜测。`loadRows` 在发请求前冻结 `filterState` 与 `catalogMode`，快照身份包含 `public-pool + applied filter + page + pageSize`；`catalog=true` 选择入池只直接读取 `/materials`，不写入普通公共池快照，不混淆选择态。分类手动刷新也使用 `force:true`。真实浏览器证据：修复前 `native-cache-integrity-clr4.spec.ts` 新反例在返回后显示 `r1.png`（GET 保持 2）失败；修复后首次 `r1.png` rev3，查询返回 `r2.png` rev4（主列表 GET=2），切换正样本后返回仍显示 `r2.png` 且新增主列表 GET=0，缓存页成员操作携带 `expected_revision=4`。另验证 500 保留旧快照、403 清空、catalog 不污染、分页/筛选请求不串用；强制刷新、旧响应延迟、revision family 失效、不同身份隔离及作用域切换见 `workspace-read-cache.spec.ts` 新增反例。
- **FINAL-P5-02（存储导入终态未解除缓存阻断）**：根因是 `http.ts` 的 `observeReadSuccess` 没有识别实际使用的 `GET /api/v61/projects/{projectId}/storage-imports/{taskId}`，scan/confirm 受理登记后终态永远无法解除。修复：补充该路由观察，严格校验 URL project/task、响应 `project_id`、响应 `task_id`、当前 scope version 与真实状态字段；仅在状态归属完成时解除对应 `project:task` token。`QUEUED/RUNNING/CANCEL_REQUESTED` 等仍保护；`SUCCEEDED/PARTIAL_SUCCESS/FAILED/CANCELLED/BLOCKED_BY_ENVIRONMENT/BLOCKED_BY_HARDWARE` 真实终态解除；`AWAITING_CONFIRMATION` 及 ZIP `selecting` 无活跃素材写入，按“可安全结束当前写入保护”处理并保留后续确认入口，避免长期等待阻断整个项目缓存。真实 request 包装测试修复前在 `AWAITING_CONFIRMATION` 仍为 pending 失败；修复后 `pending queued=true`、`pending RUNNING=true`、`pending AWAITING_CONFIRMATION=false`、`pending SUCCEEDED=false`，终态后首次读取走网络、下一次普通读取命中缓存；失败/取消/部分成功/环境阻塞/硬件阻塞均逐项释放，中间列表不会成为完成后的缓存真值。确认后再次进入 RUNNING 会重新登记保护。
- **FINAL-P5-03（异步任务生命周期矩阵与直接缺口）**：已在 `http.ts` 补齐 `material-batches/by-request/{request_id}`、`material-batches` 列表、通用 `tasks` 列表与 `tasks/{id}`（仅 `MATERIAL_BATCH`/`MATERIAL_IMPORT` 且 task_id/project 匹配）、`import/jobs` 列表/详情 project 与 job 身份核验、存储导入读取；`ZipImport.vue` 不再为 `uploading/paused/selecting` 空闲阶段登记永久 pending，`selecting` 会释放已登记保护，导出终态仍按 job id 释放。所有真实受理 API 响应均带可靠 `task_id/id` 与 `project_id`：material-batches 创建/取消/重试、labels/unify、storage-imports scan/confirm、import uploads complete、import jobs start/retry-folder-classification、datasets import jobs 创建；`workspace-read-cache.spec.ts` 使用真实 `request` 包装逐链路验证并被 `getMaterialBatch`/列表/详情/通用任务读取释放。`auto:${pendingSequence}` 仅防御性处理“2xx 但响应缺少任务 ID”的畸形响应，本轮真实业务路径未发现自动标记可达；若出现该畸形响应，保守阻断直到账号作用域重置，不做盲目清理。A/B 并发、重复受理、重复终态、无关任务、错误 task_id、错误 project_id、跨项目同名任务、跨账号迟到响应、无任务 ID 畸形响应均有反例；同账号项目切换保留各自 pending，跨账号切换清空旧 pending 且旧响应版本失配被忽略。**尚未消除的边界**：若任务创建后用户从未打开任何会读取该任务状态的现有页面/列表（也不重新进入 ZIP/任务/批次页面），保护不会凭空解除，后续列表读取会持续真实 GET（不复用旧值）直到观察到终态或账号作用域变化；不新增全局轮询或第二套任务系统。v19 multipart 内部 finalize 任务 ID 为后端哈希且公开响应已剥离，无法由前端 `/tasks/{id}` 映射到 upload job ID；ZIP 任务仍通过 v19 列表/详情与页面运行时同步释放。
- **FINAL-P5-04（转换记录日期排列）**：将开始/结束日期放入同一 `role="group"` 包装 `.history-filter-dates`，作为网格整体跨两列、内部等宽并排；宽度不足时整组换行，不再出现起始日期在上一行末尾、结束日期在下一行最左侧。保留查询/刷新/清空筛选、字段、日期查询语义、详情、路由与安全合同；`native-conversion-experience-clr4.spec.ts` 在 1440×900 与 760×720 断言两日期同一水平线且同组包含，截图写入 `artifacts/test-runs/CL-R4-P5/final-02-conversion-multiple-records-1440x900.png` 与 `final-02-conversion-dates-760x720.png`。
- **本地验证（LOCALLY_VERIFIED）**：`npm.cmd run build` **BUILD_EXIT=0**（vue-tsc、Vite、Vue 离线校验、独立 SPA 构建与离线校验）；最终代码定向 `workspace-read-cache` 10 + `native-cache-integrity` 5 + `native-material-experience` 4 + `native-conversion-experience` 1 = **20 passed**；`public-negative-pool.spec.ts` 全文件 **18 passed**；`storage-import.spec.ts` + `native-zip-import-ownership.spec.ts` = **22 passed**；根目录真实浏览器 `negative-pool-members.spec.mjs -g "real SQLite category catalog"` **1 passed**、`experience-r2-material.spec.mjs -g "R2 material library"` **1 passed**。以上均无失败/跳过（不含未执行的全量套件）。证据：`artifacts/test-runs/CL-R4-P5/final-02-evidence.json`、`final-02-cache-performance.json`（1280×720、受控 300ms 首次延迟：首次正样本内容 1124ms/主列表1/统计1/标签1；首次负样本 84ms/pool1；30秒内正样本返回新增主列表/统计/标签均0、内容163ms；负样本返回新增pool 0、内容150ms）及 `final-02-material-*` 截图。**证据边界**：本轮运行既有素材性能测试时曾刷新旧名 `cache-performance-after.json` 与旧名素材截图，未伪造旧文件；已把这些测试输出改为 `final-02-*` 前缀，后续不再覆盖旧验收名称。修复前失败依据为本轮实际失败输出（公共池返回 r1；存储导入 pending 仍 true）及项目指挥官独立复现，不补造修改前截图。
- **CI 与后续**：最终提交推送后按最终准确 SHA 单次查询；本机 `gh` 未认证时如实记录 `CI_QUERY_BLOCKED`，不得用旧 SHA 结果代替。真实硬件/板端保持 `HARDWARE_PENDING`，真实存储导入/生产/SDK 验证保持 `NOT_VERIFIED`。

## 2027-01-02 · CL-R4 第五阶段独立审查后第一轮定向补齐（基线 `ea90c104f`）

- **对上一段交接的更正（实际实现核实）**：上一段声称已接入的 `requireReadSnapshotRevalidation` 在当时 `frontend/src/app/http.ts` 中只有 import、没有正式业务调用；`labels/datasets/storage-sources` 的失效正则也未实际落地；上一段“修改前/后性能对比”缺少基线浏览器计时，且未实现读取 403 清理和分类手动强制刷新。本段按真实缺陷修正代码与描述，不回溯伪造历史截图。
- **实现提交**：`be8c712e2`（分类强制刷新、403 授权失效清理、任务级缓存保护、目录失效、稳定筛选按钮名）、`021db6b0a`（Worker 真实摘要与节点卡片视觉精简）、`a0ab1a251`（转换弹窗筛选操作组与多记录长文本验证）。分支 `feature/external-algorithm-publishing`；`VERSION.txt` 保持 `42.24.615`；未改后端 API/权限/DB Schema/Task 安全核心/正式 GT/转换核心/CI Workflow/AGENTS/四份受保护文档。
- **P5-FIX-01（分类手动刷新）**：`PublicNegativePool.fetchCategories(signal, force)` 区分初次普通读取（`readSnapshot` 可使用有效快照）与主动刷新/重试/分类终态确认（`refreshReadSnapshot` 强制真实 GET）。`NegativePoolCategories` 的刷新、PATCH 回执确认、revision 冲突刷新、重试和父级 `@refresh` 均走强制读取；PATCH 响应丢失时保留 `pendingWrite` 与待核验操作编号，不因刷新到新状态而清除回执，`新增分类` 继续禁用。公共池显式“查询”按钮与审核状态变更也改为强制读取。真实 Chrome 实测：初次 GET=1；正样本切换返回分类 GET 仍=1（普通浏览缓存）；管理分类点击刷新 GET=2；PATCH 已提交但连接中断后点击刷新 GET=3 且显示“启用”、待核验写入仍保留。原真实 SQLite 测试 `real SQLite category catalog searches 100 and 300 entries and recovers the original category receipt` 本地真实通过 **1 passed**。
- **P5-FIX-02（读取 403 授权失效）**：`useReadScope` 暴露 `errorStatus`；`http.ts` 仅在**读取（GET/HEAD）** 403 后延迟到错误解析/调用链结算后清除受影响项目 `materials/negative-pool` 缓存并终止同组缓存复用，写操作 403 不触发读取失效或登出。`MaterialLibrary` 在素材主列表 403 时清空列表、已加载范围、选择/FILTERED 范围、详情和统计并给出明确提示；公共池 403 时清空行、总数、选择、详情、分类与选择存储，保留待核验操作日志；临时 500 仍按原合同保留旧快照并显示错误。防止在 `response.json()` 前 abort 共享 flight 把真实 403 变成“请求已取消”。本地 Chrome 反例覆盖：500 保留旧卡、403 清空、返回视图必须重新 GET（累计读取 4 次）、权限恢复后刷新显示、单项改名 403 不清空可读列表/不登出。公共池同样覆盖 500/403/恢复。
- **P5-FIX-03（异步任务缓存保护）**：移除按 group Set 的未接入机制，改为 `workspace-read-cache` 的**项目+任务 token**：`beginReadSnapshotTask(groups, projectId, taskId)` 幂等登记、`completeReadSnapshotTask(s)` 仅移除匹配任务，A 完成时 B 仍 pending 则继续禁止缓存复用/写缓存；重复完成、无关任务完成均 no-op；项目/账号切换清空 pending。实际业务接入在统一 `http.ts`：真实受理 `material-batches`（创建/重试/取消等非只读）、`import/uploads/{id}/complete`、`import/jobs/{id}/start`、`import/jobs` 创建、`labels/unify`、`storage-imports` scan/confirm 后按响应 task id 登记；通过既有请求包装观察到 material-batch/import job 终态或取消/失败时仅完成对应任务；`ZipImport.vue` 对 runtime 原生 fetch 任务按 job id 登记/完成。浏览器上传在 `MaterialUpload.vue` 每个 `chunk-committed` 真实入库后立即失效目录缓存；ZIP/import 未观察到终态时保持保守重新验证（不写入缓存、每次真实 GET），不依赖用户停留在任务页，不新增轮询/调度。集成测试 `real material batch acceptance protects cache per task and terminal reads release independently` 使用真实 `submitMaterialAssignment`/`request` 入口与两个并发任务 A/B，验证 A 完成仍跳过缓存、B 完成后下一读网络并缓存、重复/无关完成不清缓存。
- **P5-FIX-04（目录失效）**：`http.ts` 实际覆盖 `labels`、`datasets`、`v* /storage-sources`、`upload-batches`、`import`、`storage-imports` 等变更到材料/负样本池组；全局 storage-sources 不绑定错误项目；不同项目写入不清当前项目缓存。集成测试 `real label, dataset and storage-source mutations invalidate material catalog snapshots only for the current project` 使用真实 `writeLabel`/`request` 入口验证每类变更后下一次目录读取为网络，且其他项目写入不影响当前项目；补充浏览器上传完成失效与公共池分类变更强制刷新测试。
- **P5-FIX-05（公共池缓存选择与修订）**：缓存命中后初始化 `selectionScope`（当前筛选/缓存修订）并保留 `loadedFromCache` 标记；用户可在缓存页面正常勾选并保存当前作用域选择；从缓存页面打开“按筛选移出公共池/恢复/删除”时先强制权威 GET 核对后再进入既有预览；普通成员移出等写操作携带当前 revision，由服务端权威预览/成员接口校验，若 revision 变化服务端 409 拒绝并保留合法选择和真实错误。新增隔离 Chrome 测试覆盖缓存返回无新增 list 请求、勾选、确认移出发送 expected_revision、409 后保留已选。
- **P5-FIX-06（数据集筛选 CI 失败）**：`MaterialLibrary` 筛选按钮保留视觉数量徽标及 `aria-describedby` 辅助描述，同时固定 `aria-label="筛选"`，解决 `筛选 1` 无稳定可访问名称的问题；未删除筛选数量。原用例 `dataset deep links bind restored filtered selections and hand off the complete supported AI range` 本地完整通过 **1 passed**（含深链接、恢复 FILTERED、排除、AI 冻结范围、切换数据集、重置、URL 恢复）。
- **P5-FIX-07（旧 R2 素材库 Chrome 测试）**：更新 `tests/browser/experience-r2-material.spec.mjs` 以新批准流程验证：外层正/负样本入口、正式内层六状态无重复正/负页签、全部素材入口、公共池“全部已确认负样本”普通已确认负样本入口、平铺标签连续多选/应用/移除、详情页签、跨页全选、图片密度与上传弹窗保持完整断言；未删除整条测试或降低覆盖率，旧嵌入素材库测试 `material-library.spec.ts` 保持不变并通过。原用例本地真实 Chrome **1 passed**。
- **P5-FIX-08（Worker 与 Agent 心跳独立展示）**：`ServiceNodeCard` 紧凑卡片新增真实 Worker 摘要：未提供 `workers` 数组显示“未提供 Worker 证据”；明确空数组显示 `Worker 0/0（已上报为空）`；有 Worker 显示 `Worker x/n 在线/部分在线/全部离线`；与心跳状态、GPU、训练资格、母模型准备状态互不推断。原失败用例 `local Worker and mother-model readiness stay independent of Agent heartbeat and distribution` 本地通过 **1 passed**（Agent `NEVER_CONNECTED` 时仍显示 `Worker 1/1`，母模型资产与远程分发合同不变）。
- **P5-FIX-09（视觉补漏）**：节点页移除每张卡片上方独立“选择/当前操作节点”按钮行，卡片点击/Enter/Space 与顶部紧凑选择器均可选择目标；顶部“单节点操作”标签和计数改为辅助技术文本、保留全部选择/连接/轮换/编辑/删除控件；卡片编辑/删除仅 hover/focus-within 或触摸设备显示，溢出菜单仅保留连接测试/轮换令牌，减少重复操作；默认长说明缩短，完整证据仍在详情弹窗。转换记录筛选表单拆为字段网格 + 操作按钮组，清空筛选不再孤立换行；多记录 fixture 覆盖长算法/厂商/错误、等待、运行、成功、失败、风险和数值差异状态，风险与长错误是可点击按钮文本而非仅 title。
- **P5-FIX-10（证据）**：新增 `artifacts/test-runs/CL-R4-P5/cache-performance-after.json`（1280×720，受控 300ms 网络延迟）：首次正样本 main/counts/labels 各 1、内容 1206ms；首次负样本 pool 1、内容 89ms；30 秒内返回正样本新增 main/counts/labels 均 0、累计各 1、内容 172ms；返回负样本新增 pool 0、内容 72ms。最新截图（本地未提交）：`artifacts/test-runs/CL-R4-P5/node-compact-after-1366x768.png`（含 Worker 摘要且无卡片上方选择按钮行）、`conversion-multiple-records-after-1440x900.png`、`material-positive-after-1440x900.png`、`material-all-after-1440x900.png`、`material-negative-after-1440x900.png`、`material-label-multiselect-after-1440x900.png`、`quality-centre-after-1366x768.png`、`conversion-history-dialog-after-1440x900.png`、`conversion-inline-detail-after-1440x900.png`。**修改前基线边界**：上一轮 `ea90c104f` 的部分 after 截图已被本轮新截图覆盖，未单独保留新的修改前截图；修改前失败依据为项目指挥官提供的 CI 日志与本轮修复前本地失败测试输出，不伪造或补造修改前截图。
- **本地验证（LOCALLY_VERIFIED）**：`npm.cmd run build` **BUILD_EXIT=0**；`workspace-read-cache.spec.ts` **6 passed**；`native-material-experience-clr4.spec.ts` **4 passed**；`native-cache-integrity-clr4.spec.ts` **3 passed**；`native-node-experience-clr4.spec.ts` **2 passed**；`native-conversion-experience-clr4.spec.ts` **1 passed**；`native-material-selection.spec.ts -g "dataset deep links"` **1 passed**；`native-service-nodes.spec.ts -g "local Worker and mother-model|authorized node management actions"` **2 passed**；`service-nodes.spec.ts / material-library.spec.ts / public-negative-pool.spec.ts` 定向 **6 passed**；`native-conversion-clr4.spec.ts -g CL-R4-CONV-07` **1 passed**；根目录真实浏览器 `negative-pool-members.spec.mjs -g "real SQLite category catalog"` **1 passed**；`experience-r2-material.spec.mjs -g "R2 material library"` **1 passed**。合计本轮本地定向 28 passed（见最终补充回执；不含未执行的全量套件）。
- **原 CI 失败与后续**：`ea90c104f` Push Frontend Runtime Stabilization 失败 4 条（frontend `dataset deep links`、`local Worker and mother-model`；browser `R2 material library`、`real SQLite category catalog`）均已在本地定向复测通过；最终提交推送后按最终准确 SHA 查询一次 CI（gh 未认证时如实 `CI_QUERY_BLOCKED`，不得以 `ea90c104f` 的 PR 22/22 代替）。真实硬件/生产仍 `HARDWARE_PENDING`/`NOT_VERIFIED`。

## 2027-01-02 · CL-R4 第五阶段 素材、质量、节点与转换体验整理（基线 `6aebaa817`）

- **实现提交**：`2bedcb19b`（素材库范围/状态整理、TTL 内缓存复用与异步任务阻断、标签平铺多选与草稿隔离、局部加载与 showBoxes 浏览状态恢复）、`eab30a3f2`（质量中心操作区域）、`005c40cb9`（紧凑节点卡片、详情弹窗、目标身份绑定与失效保护）、`8c5490488`（转换记录弹窗表格密度与可点击告警/错误查看）。唯一分支 `feature/external-algorithm-publishing`；`VERSION.txt` 保持 `42.24.615`；未改 AGENTS、CI Workflow、数据库 Schema、正式 API、Task 安全核心、GT/候选/训练/转换/发布 Owner、四份受保护未跟踪文档。
- **UI-01/03/04（素材库）**：正式 standalone 素材库内层不再显示“正样本/负样本”分类按钮，按当前 `sample_kind` 只展示合法状态页签（正/已确认负样本仅全部/未检查/已处理；全部素材六状态），页头明确显示当前范围，并提供显眼“查看全部素材”入口清除 `sample_kind`。历史不兼容深链接保留原参数并显示冲突说明，用户可显式“恢复为当前范围全部”或查看全部素材，不静默扩大范围、不改变删除/全选/FILTERED 合同。外层高亮仅在 `sample_kind=positive` 时高亮正样本、在公共池或 `sample_kind=negative` 时高亮负样本。Materials 增加路由 query 外部变化同步。筛选 popover 改为平铺标签多选：连续多选、搜索、高亮、单项取消、清空、回显、失败重试；名称搜索 250ms 即时应用、来源即时应用和标签/批次/质量/日期草稿隔离合同保持不变。`showBoxes` 复用 MaterialMemory/按账号项目 sessionStorage 恢复，未加入业务 API 或 URL 参数。共享 embedded 素材库仍保留旧八页签与 `sample_kind` 能力，`material-library.spec.ts` 未改断言。
- **UI-02（读取缓存）**：`workspace-read-cache.ts` 新增显式 `readSnapshot()`：有效 TTL 快照直接复用，未命中/过期/失效走现有 `refreshReadSnapshot`；新增 `requireReadSnapshotRevalidation` / `completeReadSnapshotRevalidation` 供 `uploads/import/material-batches` 等异步受理后阻断缓存复用，直到 UploadTasks/ZipImport/MaterialBatchGovernance 观察到终态才清理并让下次读取观察完成态。其他模块默认 `refreshReadSnapshot`/`useReadScope` 行为不变；仍保持 48 条容量和 30 秒 TTL。`http.ts` 补齐 `labels`、`datasets`、`v* /storage-sources` 失效匹配。素材/公共池纯浏览命中缓存不发起主列表/统计/标签/来源/数据集/分类重复请求；存在 `restoredExplicit`、FILTERED、公共池已选/转入/删除确认/已存选择、写前核验、手动刷新、写后失效和 pending revalidation 时继续走权威网络路径，缓存不授权写操作。标签/来源/数据集/公共池分类缓存与主列表同组同作用域失效，未跨项目或跨账号混用。
- **UI-05（质量中心）**：五项原有入口名称、顺序、目标、`back` 返回参数和权限全部保留；改为统一 Element Plus 链接按钮视觉层级、图标、高度、间距、focus-visible 和窄屏换行，不加高饱和背景、不删除任何入口。真实 Chrome 验证目标 href、标签审计进入与浏览器返回、1440/1366 无横向溢出。
- **UI-06（算力与节点）**：`ServiceNodeCard` 增加 compact/full 两种展示：默认紧凑卡片显示名称/状态/位置与连接/心跳/GPU 摘要（未上报不显示 0）/CPU 与内存（未上报明确标注）/中央与 Agent 上报任务分别计数/异常存在性；完整能力、资源、GPU 设备、Worker、任务、错误、安装说明在“查看详情”弹窗中经同一 `ServiceNodeCard` 全量展示。卡片操作区含常显“查看详情”、编辑/删除（hover/focus-within 增强，窄屏/触摸可点击）及更多操作（连接测试、轮换令牌、编辑、删除）；保留顶部单节点操作区为紧凑工具条和新增/刷新/全量节点管理入口。删除/编辑/连接测试/轮换令牌在任何 await 前捕获目标节点 ID 与 `selectionEpoch`，确认期间切换至 B、A 被移除、权限/上下文失效、取消或 A→B→A 均使旧确认失效且 DELETE=0；请求前校验目标存在，响应 `node_id` 不一致不认成功；详情基于当前权威 nodes 快照，列表刷新移除详情节点自动关闭，迟到结果不覆盖当前目标。未改任何节点后端、调度、Agent、租约与活动任务保护。
- **UI-07（转换记录）**：仅调整现有弹窗内共享转换历史视图：表格行距与列样式更紧凑，状态列将质量/风险/错误摘要改为可见的按钮式文本并可点击进入既有详情（完整错误不依赖 title 悬停），保留显示“查看”和键盘 focus；原有下载、确认风险、核对发送、质量继续、详情、任务日志与第四阶段耗时/验证/脱敏/硬件状态全部保留。未删除独立详情路由、未强制全部转换任务弹窗化、未改创建成功导航、历史深链接、任务中心与转换合同。
- **UI-08（Legacy/Vue 功能保留）**：受影响页面已对照源码/真实 Chrome：素材库新范围页签为已批准的产品调整，Legacy 六状态与“全部素材”范围仍可达，旧嵌入素材库/旧 `sample_kind=negative`/公共负样本池/算法负样本池入口保留；质量中心、节点、转换记录只做展示层调整，操作目标和数据来源未变。完整逐项结论见 `EXISTING_FEATURE_PRESERVATION.md`；未核实项保留为“尚未核实”，不宣称全站或生产验收。
- **本地验证（LOCALLY_VERIFIED）**：`npm.cmd run build`（vue-tsc、Vite、离线校验、独立 SPA）**BUILD_EXIT=0**；`node --test tests/frontend/material-library-unified.test.mjs` **3 passed**；Playwright 定向：`workspace-read-cache.spec.ts` **4 passed**、`native-material-experience-clr4.spec.ts` **3 passed**、`material-library.spec.ts` **1 passed**、`public-negative-pool.spec.ts` 定向 **3 passed**、`native-materials.spec.ts` 定向 **3 passed**、`native-material-selection.spec.ts` 定向 **3 passed**、`native-node-experience-clr4.spec.ts` **2 passed**、`native-service-nodes.spec.ts` 定向 **4 passed**、`service-nodes.spec.ts` 相关 **1 passed**（其余既有节点测试在合并前定向运行通过，`native-node-rotation-corrupt.spec.ts` **1 passed**）、`native-quality-experience-clr4.spec.ts` **1 passed**、`native-conversion-clr4.spec.ts -g CL-R4-CONV-07` **1 passed**、`native-conversion-history.spec.ts` 定向 **2 passed**。两份旧节点测试仅对已批准的新紧凑卡片/详情按钮行为更新定位断言；`public-negative-pool.spec.ts` 旧内层正样本页签断言替换为正式范围栏与“无重复内层页签”断言，旧测试未被删除。
- **修改前后读取对比（隔离 fixture，30 秒 TTL）**：修改前源码路径每次重挂载均 `refreshReadSnapshot` 主列表、重新 `annotationCounts`、重新标签/来源/数据集目录（正负视图切换后主列表/统计/标签每次 +1）；修改后实测：首次进入正样本主列表 1/统计 1/标签 1；首次进入公共负样本池 pool 1/分类 1；30 秒内返回正样本新增主列表 0/统计 0/标签 0；30 秒内返回公共池主列表 0；手动刷新主列表再 +1；真实改名写入成功后负样本视图 pool 再 +1、正样本主列表再 +1。必须重新核验场景（带选择恢复/FILTERED/写入后/手动刷新/异步任务未终态）继续发真实请求，不能以缓存替代。
- **视觉与交互证据**（本地生成物未提交）：`artifacts/test-runs/CL-R4-P5/material-positive-after-1440x900.png`、`material-all-after-1440x900.png`、`material-negative-after-1440x900.png`、`material-label-multiselect-after-1440x900.png`、`quality-centre-after-1366x768.png`、`node-compact-after-1366x768.png`、`conversion-history-dialog-after-1440x900.png`、`conversion-inline-detail-after-1440x900.png`；另有 `test-results/vue-catalog/` 下旧名称截图与 trace 由 Playwright 生成（不提交）。修改前基线截图未另行生成，修改前状态以基线源码与上述旧测试失败/定位证据记录，不伪造历史截图。
- **AUDIT-01（只读）**：已有 `training_tasks.materialize_portable_dataset` 独立复制训练副本（非硬链接），`training_bundle_cache` 使用项目共享缓存（任务工作副本可写、缓存受独立保护），`node_agent_training_runtime` 回收远端租约目录，`training_workspace_lifecycle` 提供任务终态/租约/活动消费者/归属 marker/模型证据/恢复依赖/安全路径/三态存在性检查，自动维护与版本级“清理训练副本”入口（`training_recovery_api.py` 版本预览/cleanup、`ModelVersionDetails.vue`）均已存在，并保留 `evidence/bundle` 证据归档；原图、正式 GT、模型权重、报告、共享缓存、Checkpoint 与历史无归属数据不在任务回收范围，`physical_space_released` 仅清理后给出。用户出现“未清理”的常见原因是历史任务无 ownership marker、版本/任务绑定歧义或共享、活动任务/租约/恢复依赖、清理中断或权限/状态不满足，而非能力完全缺失；还需现场只读查看 blocker 分布、缓存大小、`.bundle-reclaim` 与远端节点目录，本轮未执行任何真实扫描/回收。
- **AUDIT-02（只读接续项）**：厂商精度仍以既有厂商合同为准（本轮未改 FP32/FP16 或用户精度选择）；转换核心、真实 SDK/板端验证仍 `SDK_REAL_NOT_VERIFIED`/`HARDWARE_PENDING`；正式服务器迁移、历史无归属回执人工处置、训练副本安全清理闭环需独立授权和现场证据；转换完整弹窗化、训练素材副本后续专项不在本轮授权范围。
- **未验证边界**：未执行全量 Playwright、全仓 pytest、全量 Node、真实训练/转换/模型交付/节点操作/生产扫描；新最终 SHA 的 GitHub Actions 待推送后单次查询；真实硬件/生产保持 `HARDWARE_PENDING`/`NOT_VERIFIED`。后续从本段提交与功能台账接续，先按独立 CI 结果处理本轮真实失败，再另行申请生产现场/硬件专项授权。

## 2027-01-02 · CL-R4 第三阶段最终验收前定向修复（基线 `99937ddd6`）

- **实现提交**：`c05278743`（POST 结果未知自动恢复绑定原始 receipt；release 响应丢失后重新核验同样绑定原 receipt）、`334624a18`（母模型训练链三处高级参数直属 summary 定位与嵌套参数来源独立折叠浏览器验证）。唯一分支 `feature/external-algorithm-publishing`；`VERSION.txt` 保持 `42.24.615`；四份保护未跟踪文档哈希匹配；未改 AGENTS、CI Workflow、正式后端/API/DB Schema、Task 安全核心、第一阶段 PT 保护或第二阶段迁移审计。
- **FINAL-01 根因与修复**：旧 `submitNativeTraining` 503/未知异常后调用 `reconcileTrainingCreation(projectId, undefined, receiptScope)`，会重新读取当前待处理回执；若 POST A 在途期间持久化回执已替换为 B，恢复流程会查询 B：B created 会被当作 A 成功并清 B，B deleted/released 会清 B 并显示旧记录已解除。现 `queryTrainingCreationRecovery`/`reconcileTrainingCreation` 支持传入原始 `expectedReceipt`，恢复前先校验原始 projectId/algorithmId/taskId/scope 与当前持久化/内存一致；不一致、为空、损坏或读取失败均直接抛 `receiptMismatch`，不发起恢复 GET、不查询/清理/覆盖 B、不返回 B 任务、不重发 train/start 或 release。原始 A 未变化时仍可正常自动恢复 created/deleted/in_progress/unknown/not_created；GET 在途期间回执变 B 的既有 `receiptCurrent=false` 保护保留。release 响应丢失后的重新 GET 同样改为携带失败时原始 receipt，若期间已替换为 B 则阻断且保留 B。
- **FINAL-02 根因与修复**：`advanced.locator('summary')` 同时匹配外层“高级参数”和嵌套“参数来源（展开查看）”两个 summary，造成 strict mode violation。现三处（第 471/505/748 行附近）统一改为 `details.training-advanced > summary` 按文本唯一定位外层直属 summary，先断言唯一并检查实际 `open` 状态再展开，避免已展开时误关闭；内层 `details.parameter-source-details > summary` 仍可独立展开/收起。未把 `article` 伪装为 row、未恢复旧表格、未使用 `first()/nth(0)` 掩盖、未删除参数来源或放宽业务断言；独立 Test 的 row 定位保持不变。
- **本地验证（LOCALLY_VERIFIED）**：`node --test tests/frontend/training-create-clr4.test.mjs tests/frontend/native-training-create.test.mjs` **34 passed**（其中新增 FINAL-01 A～F 6 个真实 `submitNativeTraining` 反例先红后绿，覆盖 POST 在途替换 B 的 created/deleted/网络异常/原回执清除、A 正常自动恢复、GET 在途变化）；`npm run build` 通过；`frontend/tests/training-create-clr4.spec.ts` **19 passed**（含 release 丢包期间替换 B 的页面保护与 FINAL-02 高级参数外层唯一/内层参数来源独立/输入值刷新恢复）；`mother-model-training-chain.spec.mjs --list` 2 tests 收集成功。Windows 本地受既有 Linux `test.skip` 限制未执行完整 PREPARE 真实母模型链，交 GitHub-hosted CI。
- **未验证边界**：完整 Linux 母模型训练/PREPARE 真实浏览器链、真实训练/转换/发布/Worker、生产数据库/服务、真实 GPU/板端保持 `NOT_VERIFIED`/`HARDWARE_PENDING`；推送后按最终准确 SHA 单次查询 CI，重点 Frontend Runtime Stabilization / Real Chrome runtime regressions 及实际触发的 push Workflow。

## 2027-01-02 · CL-R4 第三阶段定向收尾：回执双存储一致性与母模型浏览器定位（基线 `1cd7326f8`）

- **实现提交**：`64e45716f`（创建回执内存/持久化一致读取与清理、作用域元数据校验、旧响应不清理新回执、成功/拒绝/自动恢复路径保护）、`97e7d58ab`（母模型训练链浏览器用例按普通训练图片卡片语义定位 `train-gate-0.png`，独立 Test 表格定位保持不变；新增轻量 T89 卡片/冻结用例）。唯一分支 `feature/external-algorithm-publishing`；`VERSION.txt` 保持 `42.24.615`；四份保护未跟踪文档哈希匹配；未改 AGENTS、CI Workflow、正式后端 API/DB Schema、Task 安全核心、第一阶段 PT 保护或第二阶段迁移审计。
- **P0-01 根因与修复**：`pendingTrainingCreation` 优先返回 `creationReceipts` 内存缓存，真实 `submitNativeTraining` 同时写内存A与 sessionStorageA 后，若恢复 GET 返回前 sessionStorage 被替换为B而内存仍为A，`receiptMatchesCurrent(A)` 仍为真，`clearTrainingCreation(A)` 删除持久化键导致B丢失。现持久化回执为权威：`readPersistentTrainingCreation` 每次读取并校验 projectId/algorithmId/canonical taskId/scope；内存为空持久化A（刷新）可正常恢复；内存A持久化B时返回B且同步内存，A旧响应 `receiptCurrent=false` 不清理/不切换；内存A持久化为空、持久化损坏、读取失败统一 fail-closed 阻断；`clearTrainingCreation` 清理前再次读取持久化并核对身份，删除后校验键已移除，失败抛错保留原回执；新回执记录 `scope` 元数据并校验，账号/项目/算法/作用域隔离；POST 成功/明确拒绝/503 自动恢复均不再允许旧回执响应清除或覆写新回执；自动恢复 `created` 额外要求 `receiptCurrent`，旧任务不会被当作当前创建成功。
- **P0-02 根因与修复**：CI 失败仅因普通训练素材已由表格改为 `training-material-gallery` 图片卡片，用例仍使用 `getByRole('row')`；API/搜索/可选择素材/卡片渲染正常（轻量夹具 T89 证实目标卡片、复选框、搜索参数与 selection-reference 冻结均可用）。现将 `mother-model-training-chain.spec.mjs` 目标定位改为可见卡片 + `选择 train-gate-0.png` 复选框可访问名称 + 卡片文本断言；独立 Test 的 `getByRole('row')`（第446/719行）因仍使用表格保留未改。未把 article 伪装为 table row，未恢复旧表格，未削弱原冻结/负样本/独立 Test/PREPARE 断言。
- **本地验证（LOCALLY_VERIFIED）**：新增 T81～T88 反例先红后绿；`node --test tests/frontend/training-create-clr4.test.mjs tests/frontend/training-draft.test.mjs tests/frontend/training-submit.test.mjs tests/frontend/native-training-create.test.mjs tests/frontend/training-draft-runtime.test.mjs` **125 passed**（本轮新增 7 个用例覆盖 T81～T88）；`npm run build` 通过；`frontend/tests/training-create-clr4.spec.ts` **17 passed**（含 T89 卡片定位/冻结与 T81/T82/T83 页面旧响应保护）；`mother-model-training-chain.spec.mjs --list` 2 tests 收集成功；Windows 本地受既有 `test.skip(process.platform!=='linux')` 限制未执行完整 Linux PREPARE/真实母模型链，完整链路交 GitHub-hosted CI。
- **未验证边界**：真实训练/转换/发布/Worker、Linux bubblewrap PREPARE 集成链、生产数据库/服务、真实 GPU/板端仍 `NOT_VERIFIED`/`HARDWARE_PENDING`；推送后按最终准确 SHA 单次查询 CI，重点 Frontend Runtime Stabilization，并记录新 SHA 触发的 Training Create First Open。

## 2027-01-01 · CL-R4 第三阶段补充修复（基线 `471ec96c5`，TRAIN-T61～T80）

- **实现提交**：`63d029a66`（继承图像尺寸/方案切换/自定义恢复默认/非法尺寸 fail-closed、Legacy 真实输入回归）、`a1db053a7`（`submitNativeTraining` 503 自动恢复 deleted/released 不进入 created、release 响应丢失统一 reconcile 清理、旧回执/退役 continue-training 身份保护）、`43d54a4a2`（加载期假空态与未确认默认值隐藏、方案默认/生效覆盖显示、最终确认分组与文案清理、素材统计收进范围详情、真实本地测试图片与补充截图）。唯一分支 `feature/external-algorithm-publishing`；`VERSION.txt` 保持 `42.24.615`；四份保护未跟踪文档哈希匹配；未改 AGENTS、CI Workflow、正式后端 API/DB Schema、Task 安全核心、第一阶段外部 PT 身份保护或第二阶段迁移审计模块。
- **P0-01 根因与修复**：`trainingEffectiveImgsz` 与 Legacy `setTrainingModeV3`/Vue `changeMode` 只保护 `user/unknown`，继承 800 被 quick 预设 640 覆盖；Legacy 打开迭代草稿未标记 `inherited`，Vue `initializeFormAfterCore` 也把继承值当 `default`。现合法 `inherited` 与 `user/unknown` 同为受保护来源：方案切换保留合法继承值；无继承未手动时跟随服务端预设；用户主动恢复默认才清除覆盖；Vue 自定义恢复默认直接取当前 preset→合法继承值→引擎默认，不再把旧用户值回灌 `trainingEffectiveImgsz`。Legacy `openTrainingCreateDialog429` 正确写入 `imgszSource`，真实输入框事件仍写 `user`；未修改预设本身。
- **P0-02 根因与修复**：旧 `trainingEffectiveImgsz` 在验证前把 `Number(null/''/0)=0`、负数、小数、NaN、字符串或越界值落到预设/640；Vue `el-input-number` 的 `min=32` 还会在草稿恢复时把旧非法值静默钳制为 32 并触发 `user`。现 `null/undefined/''` 在 `user` 明确提示必填，其余非 32～4096 整数（含 NaN/字符串/负数/小数/越界）统一抛“图像尺寸 imgsz 必须是 32~4096 的整数”，旧草稿 `unknown` 非法值同样阻断；Vue 输入移除自动钳制上下限，仅保留 step=32 与共享函数校验；页面关键参数显示未填写/无效尺寸，确认与 `train/start` POST 均为 0。
- **P0-03 根因与修复**：`recoverNativeTraining` 曾将 `released/deleted` 手工构造为 TRAINING 任务对象，`submitNativeTraining` 503 自动恢复据此 resolve 并进入 created。现兼容 helper 仅在 `state=created` 且通过 project/algorithm/task/kind 身份校验的真实 `task` 时返回任务，其余返回 null；`submitNativeTraining` 异常后统一调用 `reconcileTrainingCreation`，created 返回真实任务；deleted/released 抛出带真实服务端说明与 `recoveredState` 的错误，允许清除时清理回执，Vue 回到 idle 可修改/重新确认并关闭旧确认弹窗；in_progress/unknown/not_created 保留保护。
- **P0-04 根因与修复**：Vue `releaseCreationIdentity` 丢失响应后只调用只读 `queryTrainingCreationRecovery`，虽可能显示已解除但 memory/sessionStorage 回执仍在；`TrainingCreate` 也未校验旧结果是否仍对应当前回执。现统一使用 `reconcileTrainingCreation`（响应丢失后再次 `verifySession` 再核验），恢复结果新增 `receiptCurrent/receiptCleared`：只有在 project/algorithm/task/actor scope 仍匹配且正式允许清除时才删除 sessionStorage 与内存回执，删除后校验 sessionStorage 已移除，失败抛错保持 unknown 不虚假解锁；旧响应/新回执竞争返回 `receiptCurrent=false` 不清理不跳转；`created` 自动恢复走真实任务，`in_progress/unknown/not_created` 保留回执。`continue_training` 固定来源任务 ID 在 POST 前通过正式 recovery GET 核验，`deleted/released` 或已创建/未确认状态拒绝复用。
- **P1 视觉/加载**：初始化未完成时不再提前显示“暂无可用母模型”，关键参数/方案卡/摘要/参数来源显示“待确认/读取中”，未读取算法不展示原始参数；方案卡区分默认与本次生效值（如 `默认 800 · 本次 640（手动）`、`默认 576 · 本次 800（继承）`），自定义文案改“自行调整训练参数”；最终确认按算法与训练基座/素材与划分/训练参数/算力与自动转换分组，删除开发验收语，保留业务核验说明；素材选择器常用统计保留，低频匹配/冻结/排除/最终确认/多来源去重收进“范围详情”并保留真实数据；新增 3 张由既有合法 NASA 测试图派生的本地无敏感小图（h/v/square）与真实卡片/失败缩略图/长文件名/多行/分页预览截图。
- **本地验证（LOCALLY_VERIFIED）**：
  - 先补失败反例：`training-quality-reports.spec.mjs` 继承 800 用例修复前 `Expected 800 Received 640`；新增 T61/T67 单测、T62/T63/T64/T66/T67 浏览器用例、T68/T69/T71/T74/T75 全链路单测先红后绿。
  - `node --test tests/frontend/training-create-clr4.test.mjs tests/frontend/training-draft.test.mjs tests/frontend/training-submit.test.mjs tests/frontend/native-training-create.test.mjs tests/frontend/training-draft-runtime.test.mjs` **118 passed**（本轮新增 6 个 recovery/size 用例）；另 4 文件运行时/选材/摘要 **79 passed**。
  - `npx playwright test tests/browser/training-quality-reports.spec.mjs -g "iteration inherits actual precision|real input 960 to 640"` **2 passed**；`tests/browser/training-create-scroll.spec.mjs` **6 passed**。
  - `npx playwright test tests/training-create-clr4.spec.ts` **15 passed**（含新增 T62/T63/T64/T66/T67/T68/T69/T71/T72/T73/T77/T78/T79，另独立 T66 960→恢复默认→确认→payload 800 全链路用例）；`tests/native-training.spec.ts` 受影响定向 materials/ordinary/mixed/negative-first/frozen/union-retry/creation receipt/rejected **11 passed**。
  - `npm run build`（`vue-tsc --noEmit` + SPA/Catalog 独立构建与离线校验）通过；`node --check static/app.js`、`node --check static/modules/training-submit.js` 通过。
  - 截图（本地未提交）：`artifacts/test-runs/clr4-train/vue-clr4-01-loading-partial.png`、`02-loaded`、`03-public-negative-action-picker`、`04-material-cards-labels`、`05-mode-cards-params`、`05b-key-params`、`06-final-confirmation`、`06b-final-confirmation-compute`、`07-unknown-not-created`、`08-recovered-created`、`09-inherited-material-actions`、`10-custom-manual-960`、`11-reset-default-800`、`12-release-lost-requeried`、`12b-release-lost-recovered-created`、`13-real-material-cards`、`13b-real-material-cards-second-row`、`14-independent-page`；各文件 SHA256 不再重复用于不同状态。
- **TRAIN-T61～T80 映射**：T61→`training-quality-reports.spec.mjs` 继承 800 模式切换用例；T62/T63/T64/T66/T77→`training-create-clr4.spec.ts` T62/T77 与 T63/T64/T66/T77 用例 + JS T61/T63/T64/T65/T66；T65→JS T61 用例 + T05/T08 quick 预设 544 断言；T67→JS T67 + 浏览器 T67（旧草稿 0 与空输入均 0 POST）；T68/T69/T70→JS T68/T69/T70 全链路 submit 503 自动恢复 + 浏览器 T68/T69；T71/T72/T73→JS T71/T72/T73 + 浏览器 T71/T72/T73；T74→JS T74；T75→JS T75；T76→浏览器 T01/T76 加载假空态断言 + `vue-clr4-01`；T78→浏览器 T78（真实本地图片、失败缩略图、长文件名、多选标签、预览、分页、底部确认）；T79→浏览器 modes/T79 分组确认断言 + `06/06b`；T80→CLR4 14、native-training 11、Legacy quality reports 2、scroll 6 联合回归。
- **未验证边界**：真实训练/转换/发布/Worker、生产数据库/服务、真实 GPU/板端仍 `NOT_VERIFIED`/`HARDWARE_PENDING`；真实生产网络耗时/真实大素材库未测；截图与浏览器均为隔离夹具。推送后按最终准确 SHA 单次查 CI，重点 Training Create First Open、Frontend Runtime Stabilization、Training Material Picker、Training Task Visibility、External Algorithm Platform、Training Input Integrity。

## 2027-01-01 · CL-R4 第三阶段 TRAIN-01～06 训练创建加载/素材/方案参数/确认/恢复（基线 `37f8ba941`）

- **实现提交**：`c850b2a8da86e3fb5f51639135170715ecd30d81`（TRAIN-01 分区加载与回执保护、TRAIN-02 素材按钮精简、TRAIN-03 普通训练素材图片卡片与项目标签平铺多选、TRAIN-04 训练方案大卡片/关键参数小卡片与图像尺寸来源元数据、TRAIN-05 最终确认摘要增强与提交保护、TRAIN-06 正式 `training-create-recovery` GET/release 接入与安全恢复；新增 JS/API 定向测试与真实 Chrome 定向 spec）。唯一分支 `feature/external-algorithm-publishing`；`VERSION.txt` 保持 `42.24.615`；四份保护未跟踪文档哈希匹配；未改 AGENTS、CI Workflow、正式数据库 Schema、正式业务 Owner、`TaskRepository`/Scheduler/Worker/Node Agent/Supervisor、后端正式恢复接口、`query_api.py` 或迁移审计模块。
- **TRAIN-01**：`TrainingCreate.vue` 将算法身份/正式基座/训练资源/设备/方案预设/来源/Test 基准拆为独立区域状态与局部错误/重试；不再用 `Promise.all` 等 benchmark/source/device，`load()` 只等待 asset/base/options 后初始化草稿；弹窗结构先展示、关闭初始化弹窗取消请求；回执同步早期判定先于任何网络等待；`finalActionBlocker` 保留基座/资源/设备/来源/素材资格/回执/提交保护；非必需 benchmark 失败不锁死其他操作。Legacy 保留既有入口和训练提交流程。
- **TRAIN-02/03**：按钮视觉短文案改为“选素材 / 沿用上版 / 加公共负样本”，保留完整 `workspace-sr-only` 可访问名称、tooltip、来源说明与全部原入口；素材区紧凑摘要保留真实正样本/负样本/最终确认/合并后数量。普通训练 picker 改为响应式 `MaterialPreview` 图片卡片（缩略图、真实选中、标签/标注/角色/资格/历史状态、卡片点击与复选框无重复切换、预览不误选、键盘可达），`role=test`、`explicitOnly`、公共负样本图库与表格路径保留；上方增加项目真实标签平铺 chips（连续点击、取消、清空、展开/搜索、回显、失败保留、串行排队 `pendingLoad`），原“标签编码”高级筛选保留；不把筛选标签当目标标签/正式 GT，跨页选择/冻结引用/排除/服务端 total/has_next/失败保留合同未改。
- **TRAIN-04**：`static/modules/training-draft.js` 增加前端草稿来源元数据 `imgszSource: default|preset|inherited|user|unknown`（不进正式 API）；`static/modules/training-submit.js` 新增共享 `trainingEffectiveImgsz` 并加 32～4096 整数校验，移除 `selectedSize !== 640` / `rawSize !== 640` 猜测；`TrainingCreate.vue` 与 Legacy `static/app.js` 共用来源判断：未改跟随方案、手动 640/800 保留、恢复默认跟随方案、旧草稿无来源保留可用值标为 `unknown`、合法 0/false/自动值不被 `||` 覆盖；训练方案改为四张大卡片（快速/完整/复杂/自定义），下方关键参数小卡片显示真实生效值/来源，长参数来源列表折叠进高级参数；既有服务器预设优先、自定义只开放原字段、精度/AMP/资源校验保留。
- **TRAIN-05**：复用现有 `TrainingCreationConfirmation.vue`（未新增第二确认组件）；`confirmFacts` 覆盖项目/算法/首次或迭代/基座与来源/模式/资源/设备/策略/优先级/正负样本与待核验与合并数量/标签/划分/历史策略/固定基准/参数/早停/自动转换/冻结引用；确认内容限高滚动；`previewSignature`/草稿 watch/提交前 `finalActionBlocker`、基座身份、会话、范围与后台核验失效保护保持；嵌入弹窗、独立页面与 Legacy 均验证取消 0 POST、修改后重新确认、双击只 1 POST。
- **TRAIN-06**：`training-api.ts` 接入正式 `GET /api/v62/projects/{project_id}/training-create-recovery/{task_id}?algorithm_id=` 与 `/release` POST，校验 project/algorithm/task 身份与 `created|in_progress|unknown|not_created|released|deleted` 状态；仅 `can_clear_pending=true` 且 `created/released/deleted` 才清除对应当前回执（同时核对 taskId+algorithmId，旧异步结果不能清除新回执）；`created` 找回并跳转原任务，`in_progress/unknown` 保留回执并再次核验，`not_created` 明确提示并仅在用户点击“解除未创建记录”后调用 release，`deleted` 保留活动 prepare 保护；release 响应丢失只按原身份重新 GET，不重发 release/train start；结构化错误/身份错配/损坏响应保留回执；旧 hosts/mocks 仅 404/405/网络失败回退只读任务查询；Vue 恢复面板显示真实状态/下一步/进行中 loading，保留查看原任务/关闭等入口。
- **本地验证（LOCALLY_VERIFIED）**：
  - `node --test tests/frontend/training-create-clr4.test.mjs tests/frontend/training-draft.test.mjs tests/frontend/training-submit.test.mjs tests/frontend/native-training-create.test.mjs tests/frontend/training-draft-runtime.test.mjs` **112 passed**（本轮新增 `training-create-clr4.test.mjs` 7 passed）。
  - `node --test tests/frontend/training-create-hydration.test.mjs tests/frontend/training-create-vue-runtime.test.mjs tests/frontend/training-material-picker-runtime.test.mjs tests/frontend/training-material-summary-runtime.test.mjs` **79 passed**。
  - `python -m pytest -q tests/api/test_training_create_recovery.py` **8 passed**。
  - `npm run build`（`vue-tsc --noEmit` + 独立 SPA/Catalog 构建与离线校验）通过；`node --check static/app.js`、`node --check static/modules/training-draft.js`、`node --check static/modules/training-submit.js` 通过。
  - 真实 Chrome（隔离夹具/受控路由，无真实训练）：`frontend/tests/training-create-clr4.spec.ts` **8 passed**；`native-training.spec.ts` 受影响定向用例（linked creation、ordinary、overlay、frozen、mixed、negative-first、union-retry、picker-cancel-race、test-picker-explicit-train、test-picker-frozen-train、creation-receipt-unknown、creation-rejected、全部 device-*、fixed-zip、三个 material tests、split percentages、split validation、picker dialog viewport、robustness manual picker、imported verified PT、incomplete preflight、exact historical Train、external histories、saved draft invalid base、unreadable base）均通过（其中 `imported verified PT`/`incomplete preflight` 初次暴露旧 fixture 未 mock 新 `/labels` 请求，已仅补 fixture 路由未改断言；`training-create-first-open.spec.mjs` 352 在组合复跑出现一次既有异步母模型默认选择时序波动，单独复跑通过）。Legacy `tests/browser/training-create-scroll.spec.mjs` + `training-submit-lifecycle.spec.mjs` **41 passed**；`training-picker.spec.ts` **4 passed**；`model-evaluation-workspace.spec.ts -g "ten-image tick confirmation"` **1 passed**；Legacy `training-create-first-open`/`training-base-mapping`/`navigation-stability` 定向 **14 passed**（初次完整组合）。
  - 截图（本地未提交）：`artifacts/test-runs/clr4-train/vue-clr4-01-loading-partial.png`、`02-loaded`、`03-material-actions`、`04-material-cards-labels`、`05-mode-cards-params`、`05b-key-params`、`06-final-confirmation`、`07-unknown-not-created`、`08-recovered-created`；历史修改前可对照 `artifacts/test-runs/20261223-v4-b2-training-create/regression/native-training-native-training-overlay/vue-creation-{data,plan,confirm}-1440x900.png`（非本轮现场采集）。
- **TRAIN-T01～T60 映射（均有上述本地证据）**：T01-T03/T06/T09/T10→`training-create-clr4.spec.ts` T01/T02/T03/T06/T09/T10 用例 + `closing an initializing dialog`；T04→`native training: device-retry`/`device-unavailable`/`device-gated`；T05/T08→`optional benchmark failure stays local, retries, and keeps user edits`；T07→`native training: device-stale-algorithm` + `training-create-hydration` superseded hydration；T11-T15/T19/T21→`material actions, cards and flat multi-label filtering` + `native training: exact historical Train`（沿用上版可访问名称）+ JS picker tests；T16-T18→`native training materials` 三个浏览器用例 + JS picker cross-page/stale tests；T20→`native-training-create.test.mjs` frozen 22015 + `native training: union-retry`；T22→`split validation...` + JS overlap/mutual exclusion；T23→`split percentages survive fixed ZIP...` + `fixed-zip`；T24→`robustness manual picker stays explicit...`；T25→`native training: frozen`/`union-retry` + JS picker/retired tests；T26-T35→`training-create-clr4.test.mjs` 前两个用例 + `training-create-clr4.spec.ts` modes 用例；T36-T40→`training-create-clr4.test.mjs` 第三个用例 + modes 用例；T41/T42/T44/T45/T46→`training-create-clr4.spec.ts` modes 与 independent 用例；T43→`training-create-first-open.spec.mjs` 既有确认/配置用例 + `training-submit-lifecycle.spec.mjs` 41 passed；T47-T50→`native training: imported verified PT`/`incomplete preflight`/`external histories inherit`/`a saved draft cannot keep`/`an unreadable base` + JS base tests；T51-T57→`training-create-clr4.test.mjs` recovery 3 用例 + `training-create-clr4.spec.ts` 两个 recovery 用例 + `native training: creation-receipt-unknown`；T58-T59→`training-create-clr4.test.mjs` identity/malformed + browser recovery 用例；T60→`training-create-clr4.test.mjs` in-flight new receipt 用例 + browser seeded pending/刷新恢复 + Legacy `training-submit-lifecycle` refresh 用例。
- **未验证边界**：真实训练创建/Worker、真实转换/发布、正式数据库/生产环境、真实 GPU/硬件均未执行，保持 `NOT_VERIFIED` / `HARDWARE_PENDING`；测试结果只证明当前 Windows 隔离夹具与受控浏览器路径。

## 2027-01-01 · CL-R4 第二阶段 P0-07 补充修复：训练使用记录缺表与不兼容 Schema（基线 `07b736573`）

- **实现提交**：`da5f306ea`（`training_material_usage`/`training_usage_coverage` 统一只读 Schema 能力判断、整表缺失按完整覆盖与可信冻结历史分级、缺列结构化 finding 与 SQL 门禁、MIG-T119～T125 定向回归）。唯一分支 `feature/external-algorithm-publishing`；`VERSION` 保持 `42.24.615`；四份保护文档哈希未变；未改正式 `training_material_usage.py` Owner、正式数据库 Schema、TaskRepository/Scheduler/Worker/Node Agent/Supervisor、业务实现、前端、CI Workflow、AGENTS 或公开 API。
- **缺陷 A 根因与修复（整表缺失）**：旧 `_collect_task_database` 仅在 `sqlite_table_exists(db,"training_material_usage")` 为真时调用正向/反向核验，整表缺失时两者同时跳过；`training_usage_coverage.complete=1` 仍被 `_check_lineage_tasks` 视为完整，导致 inventory/preflight/模型 trace PASS、素材/任务 trace 仅 INCOMPLETE、两份缺表清单 compare 不阻断。现 `inventory.py` 新增统一只读能力判断 `training_usage_schema_state`/`training_usage_coverage_schema_state`/`training_usage_has_columns`（`TABLE_MISSING`/`TABLE_UNREADABLE`/`TABLE_PRESENT_SCHEMA_UNSUPPORTED`/`TABLE_PRESENT_SCHEMA_SUPPORTED`），新增 `_verify_training_usage_structure` 与 `_usage_frozen_trust_state`：仅在作用域项目存在到达 usage 写入阶段且带冻结声明的正式训练任务时评估；完整覆盖声明 + 可信冻结快照 + 整表缺失输出 `TRAINING_USAGE_TABLE_MISSING` ERROR（exit=1），标记 `unsupported_sections` 含 `training_usage` 且不生成虚假关系；存在训练历史但覆盖声明缺失/不兼容或冻结证据无法确认输出同代码 UNKNOWN 或 `TRAINING_USAGE_COVERAGE_MISSING`/`TRAINING_USAGE_COVERAGE_SCHEMA_UNSUPPORTED`/`TRAINING_USAGE_COVERAGE_UNREADABLE`（exit=3）；无适用训练历史、未到写入阶段（失败于写入前等）、合法 tombstone、无冻结声明旧版按兼容不误阻断。缺表/不兼容时其他资产继续只读采集，完整输出 `findings.jsonl`/`summary.md`/`manifest.json`，`coverage.complete=false` 与 `audit_result` 一致，不自动建表/补列/恢复/修改源库与 sidecar。缺表时模型/任务/素材 trace 复用项目结构事实均 BLOCKED，不输出 `TRACE_NO_USAGE_HISTORY`，相同缺表清单 compare `diff_count=0` 仍 `migration_assessment=BLOCKED`。
- **缺陷 B 根因与修复（缺列导致 OperationalError）**：旧 `_collect_training_usage` 虽检出缺列但返回后 `_verify_expected_training_usage` 仍被无条件调用，直接查询 `role`/`task_id` 触发裸 `OperationalError`/`TOOL_ERROR` exit=2 且只留 `completed=false` manifest；模型 trace 的 usage 查询也只判断表存在未判断 `task_id`/`image_id` 列。现所有依赖 usage 的消费者在执行 SQL 前统一确认所需列：`_collect_task_database` 仅对完整支持的 Schema 调用正向/反向核验；不兼容表输出结构化 `TRAINING_USAGE_SCHEMA_UNSUPPORTED` ERROR（含 `missing_columns` 与列样例）、`unsupported_sections=['training_usage']`、其他资产继续采集；`_usage_coverage_complete` 先做覆盖 Schema 能力判断；`_verify_expected_training_usage` 顶部门禁；`training_trace.py` 模型 trace 按 `task_id`/`image_id` 最小列判断，素材 trace 输出 `TRACE_USAGE_SCHEMA_UNSUPPORTED`（含缺失列），任务 trace 继续按所需列子集判断，不产生裸异常或 TOOL_ERROR。
- **反例与验证（LOCALLY_VERIFIED）**：先在基线新增 MIG-T119～T125 并运行，修复前实测失败：T119 inventory/preflight 缺表返回 PASS exit=0；T120 模型 trace 缺表返回 PASS exit=0（素材/任务 trace 仅 INCOMPLETE）；T121 缺表 inventory 为 PASS 无法阻断 compare；T122 缺 `role`/`task_id` inventory 均 `TOOL_ERROR exit=2 OperationalError: no such column`（T123 首轮为测试路径过长导致的 fixture 目录问题，缩短路径后作为覆盖 Schema 场景回归）。修复后定向 T111～T125 **18 passed**（T119～T125 共 9 例）；因改动公共任务库采集入口，集中执行 `tests/unit/test_instance_migration_audit_inventory.py tests/unit/test_instance_migration_audit_compare.py tests/unit/test_instance_migration_audit_cli.py` **83 passed**（原 74 + 新增 9）。真实 CLI（`tools/instance_migration_audit.py` 隔离 fixture）：缺表 preflight/inventory/模型/任务/素材 trace 均 exit=1 BLOCKED `TRAINING_USAGE_TABLE_MISSING`，`completed=true`，五文件齐全，`coverage.complete=false`、`unsupported_sections=['training_usage']`，任务/素材 trace 另有 `TRACE_USAGE_COVERAGE_UNKNOWN`；相同缺表 compare exit=1 diff=0 BLOCKED（`COVERAGE_INCOMPLETE`/`SOURCE_AUDIT_BLOCKED`/`TARGET_AUDIT_BLOCKED`）；缺 `role`/`task_id` 各入口 exit=1 BLOCKED `TRAINING_USAGE_SCHEMA_UNSUPPORTED` 无 OperationalError；coverage 缺表 inventory/task trace exit=3 INCOMPLETE `TRAINING_USAGE_COVERAGE_MISSING`；健康/整行丢失/部分成员丢失与源文件 sidecar 零写入在 T125 回归通过。未执行全仓 pytest、Playwright、前端构建、真实迁移/生产/硬件。
- **CI/后续**：推送后按最终准确 SHA 单次查询 Push 与 PR Workflow；`gh` 未认证时使用已有 git 凭据渠道，不输出凭据；如实记录 `CI_PENDING`/查询结果。真实迁移/备份/恢复/清理/生产/硬件保持 `NOT_VERIFIED` / `HARDWARE_PENDING`。

## 2027-01-01 · CL-R4 第二阶段 P0-07 训练使用记录反向核验（基线 `04a2a9163`）

- **实现提交**：`59e4a6a58`（冻结快照到 `training_material_usage` 的反向核验、模型/素材/任务 trace 冻结证据发现与 compare 输入健康传播、MIG-T111～T118 定向回归）。唯一分支 `feature/external-algorithm-publishing`；`VERSION` 保持 `42.24.615`；四份保护文档哈希未变；未改 CI Workflow、正式数据库 Schema、正式业务 Owner、Task 安全核心、前端文件、公开 API、产品菜单或排除文件。
- **P0-07 根因与修复**：旧实现只从现存 `training_material_usage` 行出发做正向校验/追溯，完整覆盖声明下删除唯一 usage 行时 preflight/inventory/模型/任务/素材 trace 均 PASS，任务/素材 trace 还输出 `TRACE_NO_USAGE_HISTORY`，两个相同缺行清单 compare 也误通过；根因是没有从正式 `TRAINING` 任务与可信冻结引用按 `record_selected_in` 合同反推应有成员并逐任务核对。现 `inventory.py` 新增 `_verify_expected_training_usage`/`_verify_expected_training_usage_task` 等：仅对完整覆盖且冻结载荷/冻结文档/快照内容身份一致的任务，按 `train`/`validation`/`test` 逐项核对 project/algorithm/task/snapshot/image/role，整任务零行、部分缺行、缺角色、等量错行输出 `TRAINING_USAGE_EXPECTED_ROW_MISSING`（ERROR/BLOCKED），details 含缺失数量、角色统计、有界素材/角色样例与来源；不生成虚假 usage 或关系，其他任务同名素材不能抵消缺口。旧版无覆盖保证、冻结缺失/不可解析（`TRAINING_USAGE_EXPECTED_ROW_UNVERIFIABLE` UNKNOWN）、任务尚未到达 usage 写入阶段、合法 tombstone 与无冻结声明旧任务按真实 Owner 区分合法不适用与 UNKNOWN/INCOMPLETE；快照身份/载荷与冻结快照冲突沿用已有阻断。`training_trace.py` 新增受限任务扫描与快照 LRU 缓存（`_MATERIAL_EVIDENCE_TASK_SCAN_BUDGET`/`_MODEL_FROZEN_TASK_SCAN_BUDGET`/`_FROZEN_SNAPSHOT_CACHE_LIMIT`），素材/任务/模型 trace 共享冻结证据发现：素材与任务 trace 不再对适用冻结证据误报 `TRACE_NO_USAGE_HISTORY`，素材 trace 预算耗尽输出 `TRACE_MATERIAL_EVIDENCE_SCAN_INCOMPLETE`、无法核实输出 `TRACE_MATERIAL_EVIDENCE_UNVERIFIABLE`，模型 trace 预算耗尽输出 `TRACE_MODEL_FROZEN_SCAN_INCOMPLETE`；`inventory.py` 扫描预算耗尽输出 `TRAINING_USAGE_EXPECTED_SCAN_LIMIT` UNKNOWN。`compare.py` 无需改合同，已通过实际输入 findings/audit_result 健康传递：两个相同缺行清单 `diff_count=0` 但 `migration_assessment=BLOCKED`，健康对健康声明范围 PASS。
- **反例与验证（LOCALLY_VERIFIED）**：先在 `04a2a9163` 隔离 fixture 删除 task-done/img1/train 唯一 usage 行（DELETE 影响 1 行），实测 preflight/inventory/模型 trace/任务 trace exit=0 PASS、素材 trace exit=0 PASS+`TRACE_NO_USAGE_HISTORY`；旧 compare 输入健康取自该 PASS findings/audit_result，相同缺行清单不会触发阻断（与指挥官实测一致）。修复后 `python -m pytest -q tests/unit/test_instance_migration_audit_inventory.py tests/unit/test_instance_migration_audit_compare.py tests/unit/test_instance_migration_audit_cli.py` **74 passed**（其中 MIG-T111～MIG-T118 **9 passed**，T112 参数化 validation/test 两例）；先跑 `-k "T111 or T112"` 收集并 **3 passed**。同一隔离 fixture 真实 CLI（`tools/instance_migration_audit.py`）：缺行 preflight/inventory/模型/任务/素材 trace 均 exit=1 `TRAINING_USAGE_EXPECTED_ROW_MISSING` BLOCKED；相同缺行 compare exit=1 diff=0 BLOCKED（`SOURCE_AUDIT_BLOCKED`/`TARGET_AUDIT_BLOCKED`）；健康对缺行 exit=1 BLOCKED；健康对健康 exit=0 diff=0 PASS_WITHIN_DECLARED_SCOPE；缺行 inventory 输出 `TRAINING_USAGE_EXPECTED_ROW_MISSING`，不输出缺失素材的 `task_uses_material` 关系，隔离输入文件与 sidecar 前后 SHA256 集合一致。未重跑 io 专项（未改 `io.py`），未执行全仓 pytest/Playwright/前端/真实迁移/生产/硬件。
- **CI/后续**：推送后按最终准确 SHA 单次查询 Push 与 PR Workflow，记录 Run ID/状态/失败 Job；`gh` 未认证时如实记录查询 BLOCKED / `CI_PENDING`。真实迁移/备份/恢复/清理/生产/硬件保持 `NOT_VERIFIED` / `HARDWARE_PENDING`。

## 2027-01-01 · CL-R4 第二阶段 P0-05/P0-06 实际摘要与训练关联补漏（基线 `cc2b8cd4b`）

- **实现提交**：`ada763952`（实际文件内容摘要证据保留与跨实例对账、training_material_usage 与任务冻结/快照/素材/标注/退休证据关联校验、真实 fixture 快照与冻结引用）。唯一分支 `feature/external-algorithm-publishing`；`VERSION` 保持 `42.24.615`；四份保护文档哈希未变；未改 CI Workflow、正式业务数据库 Schema、正式业务 Owner、Task 安全核心、前端文件或公开 API。
- **P0-05 根因与修复**：旧实现仅在本次执行 content-check 后把摘要用于即时比对/丢弃，未保存规范化实际摘要；两端历史摘要为空且同大小不同内容时各自 `bytes_verified=PASS`、`compare` 差异 0 误通过；转换为空的记录摘要伪造为本次摘要；读取失败被静默吞掉；conversion artifact 缺历史摘要时未输出资产，model_artifact 未执行内容检查。现 `io.inspect_file_content` 通过单次有界读取保存 `observed_sha256`/`observed_size_bytes`，核对文件身份/大小/mtime 稳定性；`inventory.py` 为素材、模型文件、外部权重、转换产物、模型产物统一保留 `recorded_sha256`/`observed_sha256`/`observed_size_bytes`/`content_check_executed`/`content_check_status`/`observed_digest_matches_recorded`/`historical_identity_status`/`physical_bytes_status`，不覆盖历史 identity；预算耗尽/读取失败/路径安全拒绝/读取中变化产出 finding 并保持 INCOMPLETE；`compare.py` 直接比较两端可信实际摘要，摘要冲突输出 `CONTENT_DIGEST_CONFLICT` 阻断，单侧实际摘要 `CONTENT_EVIDENCE_INCOMPLETE`，旧清单缺实际摘要字段 `CONTENT_EVIDENCE_LEGACY_UNVERIFIED`，双方均未内容检查为 `NOT_EXECUTED_METADATA_ONLY` 元数据对账，输出 `content_comparison` 独立状态。
- **P0-06 根因与修复**：旧实现只用模型版本 payload 显式快照并检查存在性，未核验 `training_material_usage` 自身声明的 snapshot/素材/任务/算法/标注/退休关系；缺失素材仅输出指向幽灵端点的 `task_uses_material` 关系且不产生 finding；preflight 与三类 trace 不复用同一关联合同。现 `_collect_training_usage` 校验每条作用域内 usage 记录：任务存在或合法 tombstone、任务/算法/素材项目归属、任务载荷与 `input_freeze_ref` 冻结文档快照身份、模型版本快照身份、冻结快照存在与内容身份（`snapshot_content_matches_identity`）、冻结快照内素材/角色/历史标注/内容摘要、素材当前记录或合法退休历史；缺失/冲突/跨项目阻断，历史证据不可核实为 UNKNOWN/INCOMPLETE；仅真实端点输出关系（退休素材指向 `retired_material`），preflight/模型/素材/任务 trace 一致。`tests/unit/instance_migration_fixture.py` 用现有 `build_snapshot`/`persist_snapshot`/`persist_dataset_revision` Owner 构造真实 V3 快照与冻结声明，未对测试 ID 开特批。
- **反例与验证（LOCALLY_VERIFIED）**：先在当前 HEAD 新增并确认失败：T93 历史摘要空且同大小不同内容 compare 曾 PASS（0 != 0 失败）；T102 usage 缺快照 preflight 曾 PASS；T103 usage 缺素材 preflight 曾 PASS 且输出幽灵关系。修复后集中执行指定四文件专项回归 **91 passed**（原 72 + 新增 19；覆盖 MIG-T93～MIG-T110、模型产物同根因、旧清单兼容、退休素材、当前标注合法变化、完整链路、跨项目隔离与 preflight/trace 一致性）；未修改前端故未重复执行前端测试（上轮 8 passed 独立验证）；未执行全仓 pytest/Playwright/真实迁移/生产/硬件。
- **CI/后续**：推送后按最终准确 SHA 单次查询 CI；`gh` 未认证时记录查询 BLOCKED / `CI_PENDING`，由项目指挥官独立核实。真实迁移/备份/恢复/清理/生产/硬件保持 `NOT_VERIFIED` / `HARDWARE_PENDING`。

## 2027-01-01 · CL-R4-MIG P0/P1 审计缺陷收口（基线 `fee78e389`）

- **实现提交**：`0a1ac1234`（修复 `tests/frontend/native-training-create.test.mjs` 缺失正式 `/base-resolution` 响应与 `expectedBaseIdentity` fixture，并新增基座读取失败/资格拒绝反例）、`e5aa173d9`（迁移审计 compare/ZIP/path-check/manifest_id/trace/有界目录与缓存修复）。唯一分支 `feature/external-algorithm-publishing`；`VERSION` 保持 `42.24.615`；四份保护文档哈希未变；未改 CI Workflow、正式数据库 Schema、Task 安全核心、产品菜单/API。
- **P0 收口**：compare 现独立流式读取并核验源/目标实际 findings、自报 `findings_summary`/`audit_result`、coverage、独立证据维度、输入审计健康及活动/发布风险；输出独立 `diff_count`/`difference_count`、`source_audit`/`target_audit`、`migration_assessment`/`audit_result`，差异为 0 不等于验收通过；仅 `--mapping` 校验通过且映射结果与目标路径一致才输出 `LEGAL_PATH_CHANGE`，否则保持 `PATH_CHANGE_UNVERIFIED`。`manifest_id` 缺失/空/null/非规范 64 位小写 SHA256/不一致均拒绝。ZIP `upload.json`/`import_jobs`（含 `.history`，跳过 `.diagnostics` 内容）生命周期检查补齐孤立 uploading/paused、损坏、身份/项目冲突、缺失会话、取消中与正常 completed 历史不误报，不读取分片内容。`path-check` 按实际来源生成 `source_reports`/coverage/findings/exit，DB 损坏/WAL/schema/配置或行损坏/截断均不被映射配置掩盖。
- **P1 收口**：trace 不存在模型/素材/任务/项目/算法阻断；模型追溯限定目标版本及祖先血缘/任务并区分直接/继承，检查祖先快照与任务项目范围；素材/任务追溯验证真实关联算法/任务/模型与 coverage；多代血缘、循环、断链、跨项目、GT/快照缺失和退休引用保留 finding/边界。所有目录枚举使用 `list_dir_bounded` 并在截断/不可读/链接拒绝时产出 coverage/findings；移除 `task_rows`/`version_keys`/`version_refs`/`snapshot_ids_by_project`/`material_ids`/`artifact_ids` 等无界缓存，manifest 重复键检测改为外部分块排序或排序邻接检测。
- **验证（LOCALLY_VERIFIED）**：`python -m pytest -q tests/unit/test_instance_migration_audit_io.py tests/unit/test_instance_migration_audit_inventory.py tests/unit/test_instance_migration_audit_compare.py tests/unit/test_instance_migration_audit_cli.py` **72 passed**；`node --test tests/frontend/native-training-create.test.mjs` **8 passed**。真实迁移/备份/恢复/清理/生产/硬件/20万级性能未执行，保持 `NOT_VERIFIED`/`HARDWARE_PENDING`。
- **CI/后续**：集中推送后按最终准确 SHA 单次查询 CI；若 `gh` 未认证则如实记录查询 BLOCKED / `CI_PENDING`，不轮询、不重复触发。

## 2027-01-01 · CL-R4-MIG 完整实例只读迁移审计（基线 `7888b1248`）

- **实现提交**：`0086dbe0a`（只读审计核心、清单/预检/追溯/外部与活动检查/路径/对账/缓存分类/清单自完整性）、`1237c2c0c`（离线单一 CLI 与退出码/预算/受控中断）。唯一分支 `feature/external-algorithm-publishing`；`VERSION.txt` 保持 `42.24.615`；四份保护文档哈希匹配；未修改现有迁移中心页面/HTTP API/Schema/Task 安全核心/前端/CI Workflow。
- **新增能力**：`platform_core/instance_migration_audit/`（`io.py` 安全只读 SQLite/路径/脱敏/内容预算；`contracts.py` 独立证据维度与资产合同；`manifest.py` 流式 JSONL/外部分块排序/逐文件摘要与 `manifest_id`/完整性校验；`inventory.py` 资产清单+SQLite/文件预检+AI 候选/草稿/回执+训练 usage/模型血缘+外部权重/转换/发布+活动/缓存分类；`training_trace.py`/`model_trace.py` 正反向追溯；`path_checks.py`/`path_audit.py` 路径分类与映射预览；`compare.py` 清单完整性与流式冲突对账；`reporting.py`）；单一 CLI `tools/instance_migration_audit.py` 子命令 `inventory`/`preflight`/`trace`/`path-check`/`compare`；使用说明 `docs/architecture/INSTANCE_MIGRATION_AUDIT.md`。
- **关键安全边界**：必须显式 `--data-dir`，输出目录不得与源根重叠且拒绝已有非空目录/覆盖；SQLite 打开前检查路径/链接/WAL-SHM-journal，普通模式拒绝 WAL/附属文件，仅显式 `--frozen-copy` 声明静态隔离副本可 `immutable`；不构造有写入副作用的业务 Repository、不 import `app.py`、不启动任务/网络；`--content-check` 必须给文件/字节预算且超限停止并标 `NOT_VERIFIED/INCOMPLETE`；`--deep-check` 仅显式执行 `PRAGMA quick_check` 并标证据级别；证据维度独立（`runtime_restore_verified` 永远 `NOT_VERIFIED`，硬件 `HARDWARE_PENDING`）；不执行真实迁移/清理/发布。
- **数据覆盖**：项目登记真实字段 `id`/`meta.json`；素材/GT/退休证据；`CandidateStore` 的 `candidates`/`draft_revision`/`review_state`/`commits`/`review_transfer_receipts`/`review_events` 及旧 page/manifest 兼容提示；算法 SQLite（非 JSON 权威）与模型血缘环/缺失/跨项目；快照与历史 GT 摘要差异（区分合法历史差异与缺失冻结证据）；`training_material_usage` 角色/GT/证据/代次与 coverage；外部权重缓存/转换产物/发布 UNKNOWN；活动任务/lease/资源持有/ZIP/转换/发布风险；路径映射与缓存保守分类；清单自校验对账。
- **验证（LOCALLY_VERIFIED）**：`python -m pytest -q tests/unit/test_instance_migration_audit_io.py tests/unit/test_instance_migration_audit_inventory.py tests/unit/test_instance_migration_audit_compare.py tests/unit/test_instance_migration_audit_cli.py` **51 passed**（覆盖 MIG-T01～T64 对应隔离反例/边界，含只读前后不变、预算、清单篡改/截断/重复、候选草稿、外部权重/转换/发布、活动任务、路径冲突、中断清单）；隔离 fixture 实际 CLI `inventory/preflight/trace/compare` 运行通过；未执行全仓 pytest/Playwright/真实训练/真实转换/真实 Worker 子进程/生产或硬件验证。
- **CI/后续**：推送后按新准确 SHA 查询一次；现有 CI Workflow 未专门收录本轮新增测试目录，是否被已有 Workflow 间接执行需按推送后 CI 配置核实，未覆盖时如实标记；正式服务器迁移/备份/恢复/清理/PostgreSQL 切换仍需独立授权。

## 2027-01-01 · CL-R4 最终定向补漏（基线 `9f6eb3eaf`）

- **实现提交**：`154343254`（前端取消中 ZIP 会话只读守卫）、`b5fa1636e`（A4 可信训练基座身份跨读取保留）。唯一分支 `feature/external-algorithm-publishing`；`VERSION.txt` 保持 `42.24.615`；四份保护文档哈希匹配；未改后端任务安全核心、公开 API、数据库、CI Workflow、受保护文件或其他业务领域。
- **P1 取消中 ZIP 重选**：真实复现 `uploadZipMultipartJob` 在 `status=uploading/paused + cancel_requested=true` 时因 `zipSessionReadOnlyJob` 只看状态而继续 `onSession` 并发起 PUT。现将 `job.cancel_requested` 判定提前到 uploading/paused 普通可恢复判断之前；取消中任务只读返回原 `{upload_id, job}`，零 PUT、零 complete、零 onSession/进度/阶段回调、不建立临时上传控制器、不重复取消原任务。`uploadZipMultipartJob`、单文件 `uploadInSlot`、批量 `uploadBatch`、预创建会话与任务中心恢复（`promptResume`/`resumeFromFile`/`resumeTransfer`）均复用 `zipSessionReadOnlyJob`。正常未取消 uploading/paused 仍走原恢复逻辑。未改后端取消流程/任务安全核心。
- **A4 外部 PT 可信身份降级**：核实后端 `/api/v12/.../algorithms/{id}` 与 `/api/v63/.../training-preflight` 当前均读取本地算法镜像，单次静态请求通常同形，但两次独立 GET 可受镜像更新影响且字段缺失并非协议保证；原 `submitNativeTraining` 用预检 `algorithm` 覆盖 `fresh` 会丢弃 `loadTrainingAsset` 已观察到的身份变化。现保留两次读取快照并分别与页面确认的非空摘要/外部权重 ID 比较；预检缺失不再清除资产读取到的明确变化，全量缺失仍不冒充已验证，继续由 `creation_base` 资格、服务端冻结合同与 `TRAINING_PREPARE` 负责。未新增字段/重哈希接口、未放开 `IMPORTED`、未改训练执行安全核心。
- **验证（LOCALLY_VERIFIED）**：
  - `node --test tests/frontend/zip-multipart-upload.test.mjs` **20 passed**（先补反例确认改前失败）与 `node --test tests/frontend/zip-import-durable-runtime.test.mjs` **39 passed**；新增上传函数取消中 uploading/paused、正常未取消恢复，以及单文件/批量控制器只读保护。
  - `npm run build`（`vue-tsc --noEmit` + 独立 SPA/Catalog 构建与离线校验通过）。
  - 真实 Chrome：`native-training.spec.ts -g "incomplete preflight cannot overwrite"` 改前失败（场景 A 未阻断）→ 改后 **1 passed**；`native-training.spec.ts -g "imported verified PT"` **1 passed**；`native-zip-import-ownership.spec.ts -g "reselecting a (delegated|cancelling uploading) ZIP"` **2 passed**（实际命令为同时运行上述 3 条定向浏览器回归，3 passed）。
  - 未重跑 Python ZIP 用例、真实训练/转换、真实 Worker 子进程、生产/硬件；浏览器仅隔离夹具与受控 XHR/路由。
- **CI**：集中推送后按新准确 SHA 单次查询；`gh` 仍未认证则记录查询 BLOCKED / `CI_PENDING`。

## 2027-01-01 · CL-R4 独立审计后 P0/P1 收口（基线 `3921bc4ad`）

- **实现提交**：`997a4558e`（P0 新增 ZIP 测试隔离共享任务库）、`9ab86b985`（P1 ZIP 终态/取消中历史重选与任务读取失败写守卫）、`70b5ea401`（A4 基座身份缺失/权重 ID 变化浏览器回归）。唯一分支 `feature/external-algorithm-publishing`；`VERSION.txt` 保持 `42.24.615`；四份保护文档哈希匹配；未改 Scheduler/TaskRepository/Worker 安全核心、CI Workflow、生产数据或其他会话内容。
- **P0 根因与修复**：`tests/api/test_v19_multipart_controls.py` 新增的 3 个真实 isolated complete 用例在会话级共享 `tasks.sqlite3` 留下 `QUEUED` MATERIAL_IMPORT 任务，后续 `test_v19_multipart_background_finalize.py` 的 `Scheduler.run_once()` 先领取旧任务导致目标任务保持 QUEUED（4 个失败均同一根因：已有队列污染/调度优先旧任务；其它 3 个失败在同一共享库路径被后续验证）。为这 3 个测试增加 `isolated_material_tasks` fixture：临时 `TaskRepository`/`ArtifactStore` + 仅在本测试生命周期内 monkeypatch `app.shared_task_repository/shared_task_artifacts`，不删共享表、不改调度规则/断言/顺序。最小组合从 `1 passed, 1 failed` 变为 **2 passed**；三新用例 + 原后台首例/取消/坏 ZIP 共 **6 passed**。
- **P1 ZIP 终态历史**：`_v19_multipart_job_state` 先区分 `done/failed/cancelled/canceled` 终态（即使保留 `finalize_execution_owner=worker` 也属历史，不再阻止同文件新上传或与活跃新任务组成多候选 409）；非终态 `cancel_requested` 与 merging/validating/selecting/queued/waiting/running 仍只读返回原任务；同文件历史 completed + 当前活跃候选只复用活跃任务。新增 `test_terminal_or_cancelling_history_does_not_block_fresh_upload` 覆盖 merging/validating/selecting/running、取消中、done、failed、cancelled、多候选与正常重新导入。
- **P1 读取失败写守卫**：`_v19_read_multipart_job` 改用 `v19_read_job` 统一语义（缺失 404、损坏/读取异常/ID 不符 503）；PUT 仅在业务 job 可确认且状态 uploading 时写入（缺 job 404、不可确认 503、原分片/元数据不变）；显式续传缺失 job 409、异常读取原错误传播；自动重选遇到同文件候选 job 不可读不静默新建（404 映射 409、503 503）。新增 `test_put_and_reselect_reject_missing_corrupt_or_mismatched_job_without_writing`。
- **A4 身份缺失边界**：前端身份摘要仅接受 64hex 可信 SHA，外部权重 ID 仅在非空时比较；两侧任一缺失/两空不视为已验证一致也不误报权重变化，正式版本/资格仍由 `creation_base` 与服务端冻结/TRAINING_PREPARE 保护；补真实 Chrome 覆盖权重 ID 明确变化阻断、两侧摘要/权重 ID 缺失时正常创建不误拒。
- **B/C 补充只读结论**：B1 数据根/项目分库/任务库/模型产物/发布库/权重本地缓存/存储源/节点配置/绝对路径清单及迁移中心覆盖范围与缺口；B2 训练缓存（`data/cache/training-bundles/<project>/<snapshot>`，成功后 `publish_verified` 复制）、任务工作区（`task_runtime/artifacts/<task>/work/bundle`，Worker 创建/缓存恢复）、临时 `.training-bundle-copy` 清理、`TrainingWorkspaceLifecycle` 自动/手动清理与保护条件、`ModelVersionDetails`/Legacy 清理入口；B3 寒武纪型号身份在目录/Vue 收敛/资源合并/Payload/详情/产物/外发的保留与丢失点；B4 瑞芯微/算能/寒武纪字段级精度参数；B5 Vue 嵌入/独立/Legacy 最终确认调用链与缺口。细节见最终回执；未实施 B 批产品改造。
- **验证（LOCALLY_VERIFIED）**：`python -m pytest -q tests/unit/test_zip_multipart.py tests/api/test_v19_multipart_controls.py` + 原后台首例/取消/坏 ZIP 轻量用例 **28 passed**（另最小组合 2 passed、三新用例+末尾三例 6 passed）；真实 Chrome `native-training.spec.ts -g "imported verified PT"` **1 passed**；未本地跑真实 Worker 子进程用例（交 GitHub CI，`NOT_VERIFIED`）。未修改 Vue 生产代码，无需重新构建；未执行全量 pytest/完整 Playwright/生产/硬件。
- **CI**：本轮集中推送后按新准确 SHA 单次查询一次；`gh` 仍认证不可用则记录 `CI_PENDING / 查询 BLOCKED`，由项目指挥官连接复核。

## 2027-01-01 · CL-R4 第一阶段 A 批修复与 B/C 只读核查（基线 `eb51f3ff4`）

- **实现提交**：`d4463fadf`（U04/U03 共享 ZIP 写入/锁/用途修复，`material_ingestion_service.py`、`zip_multipart.py`、`v19_import_runtime.py`、`zip-import-runtime.js`）、`f718fe587`（U04/U03 真实浏览器回归与只读回执转发）、`bda5687a5`（M03 并发失败收尾）、`cf73f5744`（U05 正式训练基座核对）、`aa99ea897`（M01 转换任务来源路由身份）。唯一分支 `feature/external-algorithm-publishing`；`VERSION.txt` 保持 `42.24.615`，四份受保护未跟踪文档哈希匹配，未改 Task 安全核心、数据库、CI workflow、PR 状态、算能/寒武纪转换核心或转换环境发现模块。
- **A1 U04**：ZIP 创建/续传改为先判定后写入；已委托 Worker/旧 Web 合并/校验/待确认/导入中/终态任务重选只读返回原 `{session, job}`，不刷新 TTL、不改写 job/session、不重派 Worker，不发送 PUT/complete/cancel；显式续传/暂停/分片 PUT 受 `.stop.lock` 与阶段守卫保护（旧 Web 归属保留）；缺失 task 窗口沿既有 `.finalize.lock` + 确定性 task_id 恢复。未新增 `accepting_parts` 持久字段（未解决问题不机械加状态）。
- **A2 U03**：分片仓储锁定 `find_by_identity` / `create_session` / `resume_session`；用途按 job 的 `upload_algorithm_id` / `upload_classification_requested` / `folder_confirmation_requested` 与请求签名比较；显式 ID 仅恢复唯一同用途活跃会话，跨用途/文件不符/过期/孤儿/旧用途不匹配一律 409 且零写入；同用途并发首建在同一 repository 锁内扫描并创建同一会话/job；跨用途独立新建；`sample_classification` 复核为通用分类请求而非直接等同公共负样本池。前端恢复按原 job 用途或 legacy 裸请求重建，不默认 `folder_confirmation`；批量/单文件在绑定上传控制器前识别只读原任务，临时取消不再取消原任务。
- **A3 M03**：`uploadZipMultipartJob` 首个失败统一保存，失败唤醒/清理重试等待并 abort 在途 XHR，`Promise.allSettled` 等全部 worker 收尾后仅抛原始错误；终态后零新增 PUT、零进度回调；旧 control 状态与项目切换隔离保留，正常短暂断网重试与 complete 单次发送不变。
- **A4 U05**：Vue 训练创建在外部预检后重读正式 `base-resolution`；以 `creation_base` 做展示/提交阻断，基座身份仅比较 project/algorithm/version 与非空可信权重 SHA/外部权重 ID；资格撤销按服务端阻断，显示名称变化不误判，版本/权重变化保留草稿与素材；不放开 `IMPORTED`、不改 `successfulVersion`/冻结合同。Legacy 已走 `TrainingDraftRuntime.baseFor` 正式 `creation_base`，未发现相同误判。`creation_base` 无 SHA，磁盘同版本替换仅在既有 `TRAINING_PREPARE` `admitted_external_base` 校验阶段识别（前端不声称验证磁盘文件）。
- **A5 M01**：`ConversionCreate.vue` 首次创建、原请求核验、原 ID 重试统一 `detailLocation(job)`，详情 query 仅取任务 `source_trace` 算法/版本 ID，名称仅在可信目录精确匹配时附带；保留 `back`/`returnTo`；导航前复核账号会话与 abort；不修改 UNKNOWN 回执、原 `request_id` 与重复提交保护。
- **B/C 只读核查**：完成原始 18 项需求（B1 迁移、B2 副本清理、B3 寒武纪多型号、B4 厂商参数精度、B5 640 参数来源、B6 加载/确认/按钮、B7 素材库缓存/标签/选材、B8 转换详情/N01/N02/质量/节点、B9 Legacy/Vue 一致性）与 C1–C3（U01 训练回执、U02 转换回执、M02 历史/损坏回执归属）源码结论，未实施产品改造。关键缺口：Vue `recoverNativeTraining` 仍只查普通任务接口，尚未接入既有 `training-create-recovery` GET/release；转换回执无安全关闭/退役接口；迁移/副本清理/自动清理均无本轮授权变更。
- **验证（LOCALLY_VERIFIED，Windows 隔离）**：`python -m pytest -q tests/unit/test_zip_multipart.py tests/api/test_v19_multipart_controls.py tests/unit/test_training_base_admission.py tests/unit/test_training_create_payload.py` **46 passed**；`node --test tests/frontend/zip-multipart-upload.test.mjs tests/frontend/zip-import-durable-runtime.test.mjs tests/frontend/zip-import-overall-progress.test.mjs` **60 passed**；真实 Chrome 定向 `native-training.spec.ts -g "imported verified PT|creation-receipt-unknown"` **2 passed**、`native-conversion-history.spec.ts -g "retry and verification keep original task|conversion selectors preserve source identity"` **2 passed**、`native-zip-import-ownership.spec.ts -g "reselecting a delegated ZIP|fresh ordinary ZIP selection"` **2 passed**；`npx vue-tsc --noEmit`、`npm run build:app`（137 local resources）通过。截图位于 `artifacts/test-runs/` 与 `test-results/vue-catalog/`，未提交。未执行全量 pytest/完整 Playwright/真实训练/转换/生产/硬件，真实 SDK/硬件/生产保持未验。
- **CI**：集中推送后按最终准确 SHA 单次查询 Push 与 PR Workflow；当前记录 `CI_PENDING`，查询结果以最终回执为准。

## 2027-01-01 · 只读发现展示与候选操作资格分离（基线 `7af73ad27`）

- **实现提交**：`036e6447d`（唯一分支 `feature/external-algorithm-publishing`；`VERSION.txt` 保持 `42.24.615`，四份受保护未跟踪文档、AGENTS、CI workflow、PR 状态、素材回收、Task 安全核心及转换 Worker 修复未改）。
- **补修根因与修复**：同一 `local-rk`、同一 `config_revision` 正常检测由 `checking → available` 时，上一版仍把关联资源全字段指纹变化当作展示失效而清空分页。现将「分页结果能否展示」与「候选能否编辑或保存」分离：分页/重试回执仅按请求项目与查询签名接受展示，不再因资源轮询/证据变化取消或清空列表；候选操作资格单独对照发现读取起点的资源快照指纹校验，关联配置修订、删除或证据变化时仅受影响候选失去编辑/保存资格并显示“请重新读取环境信息”提示，不发出保存请求。切项目、改筛选、翻页、显式检测、保存未知结果等原有失效保护、过期检查、服务端候选身份/版本复核及迟到旧响应丢弃保持。
- **确定性回归（先旧后新）**：将两个分页交错用例的轮询回执改为同一 `local-rk`、同一 `config_revision`、`checking → available`，受控路由 + 测试时钟分别验证轮询先到与分页先到；旧静态构建两种顺序均复现 `100 → 0` 失败，重建后 `npx playwright test tests/native-conversion-discovery.spec.ts` **7 passed**（保留 7 条用例覆盖，验证 `100 → 1 → 100`、页码/计数、受影响候选禁用与提示、关联修订后保存零请求、查询/项目迟到响应丢弃）；`npm run build:app`（137 local resources）、`npx vue-tsc --noEmit`、`git diff --check` 通过。
- **边界与 CI**：完整浏览器回归交 GitHub-hosted CI；推送后按最终准确 SHA 单次查询 Frontend Runtime Stabilization `frontend` Job 与 P1Z，受阻如实记录。

## 2027-01-01 · 模型转换环境后台轮询与只读发现分页竞态修复（基线 `9a4ed3055`）

- **实现提交**：`7ca3389d7`（唯一分支 `feature/external-algorithm-publishing`；`VERSION.txt` 保持 `42.24.615`，四份受保护未跟踪文档、AGENTS、CI workflow、PR 状态、素材回收、Task 安全核心及已通过的转换 Worker 修复未改）。
- **根因与修复**：`frontend/src/app/ConversionEnvironment.vue` 原 `watch(resources)` 对每次 `load()` 新数组引用无条件 `invalidateDiscovery()`，后台轮询回执在分页请求前后到达都会取消读取或清空候选；`ConversionEnvironmentDiscovery.vue` 现接收 `resources` 快照，使用稳定资源指纹仅对当前发现/恢复候选关联资源的配置修订、删除、证据变化失效，普通轮询同数据新数组与无关资源更新不再取消分页或清空列表；分页/重试回执应用前校验请求项目、查询签名与资源基线，迟到旧响应丢弃；保留切项目、改筛选、显式检测、保存未知结果等原有失效保护、候选过期检查与服务端候选身份/版本复核，未新增检测/登记/保存副作用。
- **确定性回归（先旧后新）**：新增 `frontend/tests/native-conversion-discovery.spec.ts` 用例，用受控路由回执与 Playwright 测试时钟安排资源轮询与「上一页」交错，不使用固定睡眠/延长超时。旧静态构建上 `poll-before-page` 与 `page-before-poll` 均复现 `100 → 0` 失败；重建修复构建后 `npx playwright test tests/native-conversion-discovery.spec.ts` **7 passed**（含正常 `100 → 1 → 100`、关联资源修订变化旧候选清空/不可用、查询与项目切换迟到响应丢弃及原副作用断言）；`npm run build:app`（137 local resources）与 `npx vue-tsc --noEmit`、`git diff --check` 通过。
- **边界与 CI**：本机未跑全量浏览器回归；完整浏览器交 GitHub-hosted CI。推送后按最终准确 SHA 单次查询 CI，重点 Frontend Runtime Stabilization `frontend` Job 与 P1Z；查询受阻如实记录，不报通过。

## 2027-01-01 · 共享转换 Worker 非算能标签证据初始化 P0 回归（基线 `658b96819`）

- **实现提交**：`e61ddc4f7`（唯一分支 `feature/external-algorithm-publishing`；`VERSION.txt` 保持 `42.24.615`，四份受保护未跟踪文档、AGENTS、CI workflow 与 PR 状态未改；未改素材回收、Task 安全核心或上一轮算能门禁）。
- **根因与修复**：`deployment_worker.py::main` 的 `direct_onnx_label_evidence` 原只在 `target == 'sophon'` 分支初始化，公共清单构造无条件读取导致寒武纪等非算能转换 `UnboundLocalError`。现进入转换目标分支前初始化 `direct_onnx_label_evidence = None`，算能直接 ONNX 路径继续按真实证据赋值，移除分支内重复初始化。
- **本地验证（LOCALLY_VERIFIED）**：`python -m pytest tests/api/test_cambricon_conversion.py tests/unit/test_sophon_independent_source_continuation.py tests/unit/test_sophon_risk_continuation.py -q` **41 passed**；`python -m pytest tests/integration/test_conversion_delivery_chain.py tests/integration/test_os_supervisor_onnx_cpu_pilot_live.py -q` **5 passed**；`py_compile` 与 `git diff --check` 通过（Windows 隔离环境）。真实 SDK `SDK_REAL_NOT_VERIFIED`、板端 `HARDWARE_PENDING`、真实新畅联发送 `NOT_VERIFIED`；素材回收 `UNKNOWN_INPROCESS_CONSUMER` 另行记录未修改。
- **CI**：推送后按最终准确 SHA 单次查询 Push 和 PR CI，重点 Remote Conversion Runtime 与 Node Agent Executor；查询受阻时如实记录错误。

## 2027-01-01 · 算能独立审查三问题修复（基线 `a0d83f8f3`）

- **实现提交**：`dac1703b7`（唯一分支 `feature/external-algorithm-publishing`；`VERSION.txt` 保持 `42.24.615`，四份受保护未跟踪文档、AGENTS、CI workflow 与 PR 状态未改）。仅处理算能 BM1688 FP16 审查问题，不操作 A800/双 4070/生产环境，未执行真实转换、板端验证或新畅联发送。
- **P0 损坏 TPU NPZ 不可进入风险确认/发送（`dac1703b7`）**：`platform_core/deployment/sophon_numeric.py` 新增完整数组读取校验 `_read_and_validate_member`/`validate_archive_member_integrity`，`validate_final_output_archive` 在竞争别名引发 `competing_sdk_alias_candidates` 前实际读取并校验全部相关候选数组（截断/不可读/空/非有限/结构不符按 `FinalOutputStructureError` 硬阻断），不按形状/数值/后缀/顺序选键、不改原 NPZ/摘要/真实键名。`sophon_risk_continuation._verify_full` 对新确认及未完成确认按原 attempt 归档身份只读补做 TPU 归档完整性核验；已完成确认继续幂等回查，确认阶段不导出/编译/模拟/新建任务。
- **P1 缺少 TPU 参考回执与准入（`dac1703b7`）**：`deployment_worker.build_sophon` 在 `tpu_reference_missing` 时分别记录 `validation_execution.official`（TPU IR 官方对照、BMODEL 对 TPU 参考对照均 `NOT_EXECUTED` 及 `tpu_ir_reference_missing` 原因）、`independent_source_comparison` 实际结果（`PASSED`/`DIFFERENCES_RECORDED` 与证据）、`resource_sdk_probe` 原能力含义与 `top_reference`；顶层 `numeric_compare_verified=False`、`numeric_compare_status="NOT_EXECUTED"`、`compiler_numeric_status="official_comparison_not_executed"`，不把独立对照当作官方对照。Worker 写入真实回执/清单后终态失败，禁止普通成功、`candidate_ready` 下载资格、正式登记、风险确认和外发；`sophon_runtime.sophon_missing_tpu_reference_blocks_delivery` 与 `sophon_candidate`、`model_artifacts`、`app.py`/下载包、`external_publish_request`、`remote_conversion_runtime`、`conversion_tasks` 沿既有入口 fail-closed，并识别旧版 `passed_independent_source_comparison`/候选未完成说明。
- **P2 直接导入 ONNX 标签证据来源（`dac1703b7`）**：`collect_sophon_direct_onnx_label_evidence` 通过后记录来源摘要、冻结标签顺序、label_binding、ONNX metadata names 与 output_contract 核验明细并封存于 `source_manifest.source.onnx_label_evidence`；`source_pt_label_check="not_applicable_direct_onnx"`，`inference_contract.class_mapping_status="verified_direct_onnx_and_version"`，不生成 PT 已验证事实；`conversion_manifest_audit.rebuild_inference_contract` 按证据重建并保留历史 PT 清单/旧摘要读取兼容；缺项/顺序冲突/合同冲突继续 incomplete/拒绝，不按输出 shape 推断类别。
- **本地验证（LOCALLY_VERIFIED）**：`tests/unit/test_sophon_independent_source_continuation.py` 新增头完整但数组截断的双别名 NPZ Worker/旧诊断拒绝确认（无登记/下载/发布零调用）、TPU 缺失独立通过及纯数值差异的 Worker 回执/清单/准入、直接 ONNX 真实证据/缺项/顺序冲突与历史 PT 重建兼容用例。定向合集（新文件 + Sophon 绑定/风险/映射/数值/保留/候选/补充/转换/质量续转、manifest audit/source、conversion tasks、remote transport、deployment visibility）**407 passed, 2 skipped**；复跑关键集 **166 passed**；`py_compile` 与 `git diff --check` 通过（Windows 隔离替身）。真实 TPU-MLIR 1.30.2 SDK `SDK_REAL_NOT_VERIFIED`、真实 BM1688 板端 `HARDWARE_PENDING`、真实新畅联发送 `NOT_VERIFIED`。
- **CI**：推送后按最终准确 SHA 单次查询 Push/PR CI；查询受阻时如实记录错误，不报通过。

## 2027-01-01 · 算能 BM1688 FP16 独立源 ONNX 对照与绑定风险继续贯通（基线 `40cc8991d`）

- **实现提交**：`d621680aa`（唯一开发分支 `feature/external-algorithm-publishing`；`VERSION.txt` 保持 `42.24.615`，四份受保护未跟踪文档、AGENTS、CI workflow 与 PR 状态未改）。仅处理算能 BM1688 FP16，不改寒武纪或其他厂商。
- **独立源对照与 TOP 解耦**：TOP 正常通过时不生成 TOP 失败 supplemental；仅真实存在同一 attempt 的历史 TOP 失败补充证据时才保留并核对。解除独立源 ONNX 对照对 supplemental 的依赖：使用同一 job/attempt 的源 ONNX、冻结确定性输入、BMODEL 与可核验最终输出，输出 `sophon-fp16-source-frozen-input-v1` 证据；不伪造样本或证据。复用 `rgb-gradient` 模拟输出前核对样本、输入、BMODEL、输出身份，不一致禁止复用；仅转换验证阶段可对合法输入重新模拟，风险确认后不重编译/不重跑模拟/不新建任务/不启用远端权重。
- **TPU IR 参考缺失分支**：真正缺失/已清理的 TPU IR NPZ 且 BMODEL/源/输入/产物身份可信时记录 TPU 依赖检查未执行并继续独立 BMODEL 模拟/源 ONNX 最终核验；空文件、损坏 NPZ、符号链接/目录路径、BModel/源/输入身份变化、标签/检测输出合同不明仍阻断。历史 `sophon_top_supplemental.json` 继续按原合同校验。
- **输出比较与直接 ONNX 证据**：`compare_sophon_outputs` 左右分别独立绑定输出后按同一源 ONNX 输出配对，支持两侧最终键名不同，保留原归档记录/摘要/真实键名/映射选择依据，并在规范化临时视图时保留 `compare_all` 中间层成员，不按 `_f32`、顺序、shape 或数值猜键。直接导入 ONNX 不要求 PT 导出回执；复用权威来源/摘要/标签顺序/label_binding/ONNX 元数据 names/output_contract 证据，缺项明确列出并阻断，禁止按 `[1,8,8400]` 推断标签。
- **风险确认链路**：`sophon_risk_continuation._verify_full`/归档允许无 supplemental 的真实独立对照证据（校验冻结输入、协议/样本输入输出绑定、来源与诊断一致），有历史 supplemental 时继续按原合同校验；沿用同 attempt 归档、既有 `ModelArtifactService` 登记、下载与既有新畅联单权重发送门禁。新贯通回归从真实 TOP 通过、无 supplemental、TPU 双别名竞争、实际独立源对照纯数值差异，走到风险确认、同 attempt 归档登记下载及发布替身仅一次指定权重写入；并覆盖错 attempt、缺冻结输入身份、缺协议/缺标签证据、损坏/缺失/篡改身份阻断。
- **本地验证（LOCALLY_VERIFIED）**：`python -m pytest` 定向套件（新 `test_sophon_independent_source_continuation.py` + 既有 Sophon 绑定/风险/映射/数值/保留/候选/补充/转换/质量续转/低概率及 `test_deployment_artifact_visibility.py`）**270 passed, 2 skipped**；`test_remote_conversion_transport.py` + `test_conversion_tasks.py` + `test_sophon_quality_continuation.py` **79 passed**；`py_compile` 与 `git diff --check` 通过（Windows 隔离替身）。`test_sophon_artifact_retention.py` 中原 3 个旧“数值差异应失败”断言已按基线实际 `NUMERIC_DIFFERENCES_RECORDED` 候选语义更新，TPU 缺失/损坏分支断言已按新合同区分。
- **未验/边界**：真实 TPU-MLIR 1.30.2 SDK 编译/独立反序列化保持 `SDK_REAL_NOT_VERIFIED`，真实 BM1688 板端保持 `HARDWARE_PENDING`；未操作 A800、双 4070、生产数据/服务，未真实发送新畅联；真实新畅联单权重外发与现场同 job/attempt 产物仍待独立验证。本轮最终推送 SHA 的 GitHub CI 仅在推送后按准确 SHA 查询一次并如实记录。

## 2026-12-31 · MLU370 新 MagicMind HALF 输入输出合同（基线 `2e3fc6507`）

- **新合同与代码**：`platform_core/cambricon_runtime.py` 将新产物合同切换为 MagicMind 接口 `input_dtypes=HALF`、`output_dtypes=HALF`（优先 `DataType.FLOAT16`，兼容绑定枚举名 `HALF`，通过 `network.get_input(0)/get_output(0).set_data_type` 设置），保留 `force_float16`、`mlu370 -> mtp_372`、640/800、`.magicmind` 命名与源 PT/ONNX FP32 校验；新增 `HALF_INTERFACE_CONTRACT="cambricon-mlu370-half-io-v1"`、`PROFILE="magicmind-mlu370-s4-fp16-half-io-v1"`、`COMPILE_CONTRACT` 并写入 detect contract/params/metadata。反序列化同时校验读写 dtype 并输出 `input_dtypes`/`output_dtypes`/`input_dtype`/`output_dtype`/`interface_contract`；新编译仅接受 HALF/HALF，独立脚本 inspect 仍可读取历史 FP32 模型并按历史合同报告。`cambricon_container`/`cambricon_artifact`/`model_artifact_metadata` 同步：新旧模型按 dtype/合同分离，历史 FP32 元数据/摘要/原件不改且继续通过历史校验，新模型记录真实 HALF dtype；`ConversionCreate.vue` 新合同提示更新为 FP16 输入输出。
- **旧证据失效**：新 `PROFILE`/编译合同使旧资源检测回执失效；解析/创建前返回 `pending_detection` 并提示重新检测（现有资源检测入口），不会用旧 FP32 证据创建新 HALF 任务。旧 S4 profile JSON/固定镜像/已安装 SDK 可沿用，不要求重装或重拉镜像；真实运行身份变化走现有重新检测。
- **部署说明**：A800 升级本 SHA 时需同步发布候选同一 SHA 的 Runner 文件（含 `cambricon_runtime.py`、`cambricon_container.py`、`cambricon_runner.py`、`cambricon_artifact.py`、`cambricon_permissions.py`）及以 `platform_core/cambricon_runtime.py` 为源的独立入口，按既有流程生成预期摘要并运行只读预检；保持独立脚本无相对导入、Runner 授权/ACL、无固定编译超时。未操作 A800。
- **验证与未验**：定向 Python（含 `test_cambricon_sdk_entry.py` 原生/容器独立入口、`test_cambricon_detect_contract.py`、`test_cambricon_artifact_formats.py`、`test_cambricon_mlu370_family.py`、`tests/api/test_cambricon_conversion.py`、`test_cambricon_container.py`、`test_cambricon_permissions.py`、`test_cambricon_register_profile.py`）**183 passed, 2 skipped**；`vue-tsc --noEmit`、`node --check static/app.js`、`npm run build:app` 通过；Vue 创建页真实 Chrome 隔离 **1 passed**。**真实 MagicMind 1.14.2 SDK 编译与反序列化未执行（本机无固定镜像/A800，SDK 替身仅证明传参与检查代码路径），保持 `SDK_REAL_NOT_VERIFIED`；真实 S4/S8/X4/X8 板端推理与验证保持 `HARDWARE_PENDING`，新畅联能否加载本平台新产物仍需现场验收。** 本轮未新增/不改变 `VERSION.txt`、PR #18 Draft、外发规则与旧格式仅下载边界。

## 2026-12-31 · 修复多字典条目下 MLU370 旧 API 芯片解析（基线 `46a43924a`）

- **解析顺序**：`platform_core/deployment/conversion_contract.py::resolve_source_contract` 对未提供 `local_vendor_id`/`local_chip_id`、只经 `chip` 指定目标的寒武纪旧 API 请求，先仅在当前目标厂商的已启用字典条目中，按规范化后的原始 `code`/`sdk_code` 精确匹配（大小写、下划线规范化；同一记录同时命中两个字段仍为一个候选）；精确匹配唯一即采用，无精确匹配才按 MLU370 系列回退并要求唯一。精确多地或多系列候选时返回 `not_convertible`，提示提供明确的 `local_vendor_id` 和 `local_chip_id`，不按字典顺序取第一条、不跨厂商、不把 `mtp_372` 当请求目标芯片。显式字典 ID 请求保持原按 ID 校验；预览与创建共用同一逻辑，成功后仍保存 `chip=mlu370`、`sdk_chip_code=mlu370`、`mlu_arch=mtp_372`。
- **部署说明补正**：上一批 Runner 安装文件清单未新增模块，但文件内容已变化。A800 升级 MLU370 系列支持时，需同步发布候选同一 SHA 的 Runner 文件及以 `platform_core/cambricon_runtime.py` 为源的独立入口，按既有流程生成预期摘要并预检；旧 S4 profile 和固定镜像可沿用，真实运行身份变化时走现有重新检测入口。未操作 A800。
- **验证（LOCALLY_VERIFIED）**：`tests/api/test_cambricon_conversion.py`（含新预览/创建场景）**8 passed**；含 `test_cambricon_mlu370_family.py` 等寒武纪定向合集回归通过；最终 SHA 的 CI 待推送后单次查询。历史任务、资源、profile、产物原始身份与 `VERSION.txt`、PR #18 Draft 未改。

## 2026-12-31 · 寒武纪 MLU370 系列转换入口与芯片归一化（基线 `9445815b9`）

- **单一映射**：`platform_core/cambricon_runtime.py` 新增 `TARGET_CHIP="mlu370"`、`MLU370_CHIP_ALIASES`（`mlu370`/`mlu370-s4`/`mlu370-s8`/`mlu370-x4`/`mlu370-x8`）、`normalize_mlu370_chip`/`require_mlu370_chip`；所有别名归一为平台标准目标编码 `mlu370` 与编译架构 `mtp_372`，未知或其他系列（如 `mlu590`/`mlu270`/`bm1688`）失败关闭。映射保留在独立脚本 `cambricon_runtime.py` 内，不进入容器 `python -I entry.py` 的相对导入链。Runner 安装文件清单未新增模块，但 `cambricon_runtime.py` 等文件内容已变化：A800 升级 MLU370 系列支持时仍需同步发布候选同一 SHA 的 Runner 文件及以 `platform_core/cambricon_runtime.py` 为源的独立入口，按既有流程生成预期摘要并执行预检；旧 S4 profile 与固定镜像可沿用，真实运行身份变化时走现有重新检测入口，未操作 A800。
- **服务端贯通**：`compute_platform_catalog` 默认芯片建议改为单一「MLU370」；`resolve_chip_capability`/`resolve_conversion_contract`/`conversion_contract` 按系列映射接受旧 S4 字典并写入新任务 `chip=mlu370`、`sdk_chip_code=mlu370`、`mlu_arch=mtp_372`、保留 `local_chip_id=s4` 与旧 profile 身份；`has_compatible_evidence` 仅接受已知 MLU370 系列证据并兼容旧 `supported_chips=["mlu370-s4"]` 资源，其他系列或混合系列拒绝；`probe_local_resource` 新检测输出系列级 `mlu370` 与“具体型号板端待验证”；`cambricon_container.validate_profile` 接受历史 `board=mlu370-s4` 及系列别名并保留原 profile board；`detect_contract` 部署目标改为 `board=mlu370` 并登记兼容型号；`cambricon_artifact.verify_magicmind_artifact` 接受系列别名及新旧混合芯片身份，仍拒绝未知/冲突身份。保留 `force_float16`、现有 FP32 输入输出、YOLO11 支持范围、640/800、`mlu370-s4-fp16.magicmind` 文件名、独立 SDK 入口、Runner 授权、无固定编译超时及 `.magicmind` 外发/旧格式仅下载边界。
- **双端入口**：Vue `ConversionCreate.vue` 与 Legacy `static/app.js` 均按系列映射把旧 S4 字典项合并呈现为唯一「MLU370」入口，提交仍使用既有字典 `local_chip_id`（旧环境 `s4`），由后端归一化新任务参数；资源卡片与环境事实保留实际 `supported_chips`（旧 S4 显示真实 S4），`ConversionDetailPanel` 历史 S4 任务显示真实 `MLU370-S4`，新 `mlu370` 任务显示 `MLU370`。
- **验证（LOCALLY_VERIFIED）**：定向 Python `299 passed, 3 skipped`（`test_cambricon_mlu370_family.py`、`test_cambricon_artifact_formats.py`、`test_cambricon_container.py`、`test_cambricon_sdk_entry.py`、`test_cambricon_permissions.py`、`test_cambricon_detect_contract.py`、`test_cambricon_register_profile.py`、`tests/api/test_cambricon_conversion.py`、`tests/api/test_controlled_business_files.py`、`test_conversion_catalog_crud.py`、`test_dynamic_conversion_catalog.py`）；最终收紧证据混合检查后复跑 `test_cambricon_mlu370_family.py + test_cambricon_conversion.py + test_cambricon_sdk_entry.py` **47 passed**；`vue-tsc --noEmit` 通过；`node --check static/app.js` 通过；`npm run build:app` 独立 SPA 离线校验 **137 local resources**；前端 Node 契约/VM 测试通过；真实 Chrome 隔离：Vue `native-conversion-create-resource-evidence.spec.ts` + `native-conversion-resource-editor.spec.ts` **4 passed**，Legacy `tests/browser/cambricon-mlu370-create.spec.mjs` **1 passed**（均用旧 S4 字典/资源看到唯一 MLU370 入口，预览提交 `local_chip_id=s4` 并返回规范 `mlu370`/`mtp_372`）。实际 API preview/create 由 `test_cambricon_conversion.py` 证明新任务保存 `mlu370`；Worker 替身证明 `mlu_arch=mtp_372`；`.magicmind` 产物登记/下载由 artifact 测试证明。
- **未验/边界**：真实 MagicMind 1.14.2 编译/反序列化、S4/S8/X4/X8 各具体型号板端推理、A800/双 4070、生产数据与真实新畅联发送均未执行（`SDK_REAL_NOT_VERIFIED`/`HARDWARE_PENDING`/`NOT_VERIFIED`）；旧 S4 profile 在运行身份未变时无需重装/重拉，若实际镜像/SDK 身份变化仍走既有重新检测；VERSION、PR #18 Draft、权限边界和保护文档未改。

## 2026-12-31 · 修复 MagicMind 独立入口导入失败（基线 `f82b539b8`）

- A800 容器 SDK probe 报 `MAGICMIND_CONTAINER_FAILED`，`python -I` 直接执行入口时顶层相对导入失败。已本地复现。将 `.cambricon_artifact` 导入移至仅平台调用的 `compile_model()`。独立脚本的 `probe/build/inspect` 路径只依赖标准库及 MagicMind SDK，产物仍为 `mlu370-s4-fp16.magicmind`。
- 将已核验候选的 `platform_core/cambricon_runtime.py` 原样用作部署候选入口，并用相同文件计算预期摘要、安装及核对；用户现场应替换临时热修复的独立入口并重做预检和资源检测。现有 Runner 协议、ACL、无固定转换时限和外发门禁保持。
- 定向验证：寒武纪相关既有用例 122 passed、2 skipped；修正新用例对回执规范化后的形状断言后，原生和容器两种模式的独立 `python -I entry.py` 回归均通过（SDK stub，覆盖三种动作）。真实 SDK、A800 和板端尚未验证。最终 SHA 的 CI 在推送后单查。

## 2026-12-31 · 修复 ConversionHistory 懒加载入口构建阻断（基线 `c867a4880`）

- **根因与修复**：`npm run build` 复现 `Page is not dynamically loaded: ConversionHistory.vue`；新增风险 API 使 `views/ConversionHistory.vue` 与动态子块 `ConversionDetailPanel.vue` 共享静态模块 `api/conversion-jobs.ts`，Rollup 将共享代码并入 `_ConversionHistory-*.js`，manifests 不再以源路径登记该动态页（与历史 `5b34f36` 共享 `conversion-quality-open.ts` 同名故障同类）。现将风险确认 API 拆至独立 `api/sophon-risk-continuation.ts` 并移除 `conversion-jobs.ts` 对该模块的反向关联；`src/views/ConversionHistory.vue` 在 Catalog/独立 SPA manifest 中均恢复为 `isDynamicEntry`，详情子块不再静态导入转换记录页。
- **边界**：未放宽 `verify_vue_offline.mjs` 构建断言、未改 CI workflow、未修改 ZIP 业务、未触碰寒武纪 `.magicmind` 外发准入/历史只下载边界；Vue/Legacy 两端风险确认入口与既有操作链路保留。
- **验证（LOCALLY_VERIFIED）**：`npm run build` 双离线构建通过（Catalog **41 local Vue files** 动态页与共享 chunk 校验；独立 SPA **137 local resources** 离线校验）；`node --test` 前端契约 **2 passed**；`node --check static/app.js` 通过；真实 Chrome 隔离复验 Legacy `tests/browser/sophon-risk-continuation.spec.mjs` **1 passed (7.1s)**、Vue `frontend/tests/native-sophon-risk-continuation.spec.ts` **1 passed (6.2s)**。Push Run 52931142335 / Job 163873995774 的 `UNKNOWN_INPROCESS_CONSUMER` 素材回收日志仅记录，本轮未改 `local_material_reclamation.py` 或其 fail-closed 检查；最终 SHA CI 待推送后单次查询。

## 2026-12-31 · 算能风险确认收口与寒武纪 `.magicmind` 兼容

- **实现提交** `494e46563`（算能列表轻量化、只读回查、双端入口与权限失败关闭）、`a2bb827c0`（寒武纪 `.magicmind` 生成/历史兼容/外发准入）；基线 `2bfda482f`，分支 `feature/external-algorithm-publishing`，VERSION `42.24.615` 与四份保护文档未改。
- **算能（LOCALLY_VERIFIED + 真实 Chrome 隔离）**：`_sophon_risk_continuation_projection` 默认轻量结构化投影，列表/普通详情/轮询不读取模型大文件、不计算 SHA256、不探测远端；新增定向 `GET /api/v39/projects/{p}/deploy/jobs/{j}/risk-continuation/preview` 仅在主动打开确认窗时调用既有 `_verify_full`，提交仍服务端强制完整复核；Vue/Legacy 弹窗等待预览完整核验，未通过显示具体原因且禁止提交，取消无写入。自动发送 `sending/unknown` 通过 `reconcile_risk_confirmed_artifact` 只读回查原 `confirmation_id`/`artifact_id`/SHA/原权重身份，成功收敛原回执，未确认保持待核验，发布 Owner 不调用新增/编辑/上传/整版本或启用；列表不逐条查远端，定向「核对发送结果」调用原确认身份入口。远端失败诊断 job 在缺少受控取回能力时轻量/完整投影均给出具体阻断原因，不把远端路径当本机路径、不开放普通诊断下载；本地路径继续。
- **权限缺口（失败关闭）**：现有系统无适用于新畅联外发的角色/权限 Owner，素材治理/普通登录/项目成员不能作为发布权限；新增 `_external_publish_actor` 与 `_authorize_external_publish_actor`，验证项目访问后要求操作者在独立环境白名单 `MC_EXTERNAL_PUBLISH_OPERATORS` 中（默认空；隔离测试 bypass 仅保留既有 server-controlled harness），普通账号实际写入口返回 `EXTERNAL_PUBLISH_OPERATOR_REQUIRED`。未把登录账号升级为可外发。
- **寒武纪（LOCALLY_VERIFIED，真实 SDK/板端未验）**：新增 `platform_core/cambricon_artifact.py` 统一 `MAGICMIND_OUTPUT_NAME=mlu370-s4-fp16.magicmind` 与格式证据合同（转换目标、MLU370-S4、SDK 1.14.2、反序列化 `deserialized=true`、绑定 SHA/大小/`.magicmind` 实际文件名）；`cambricon_runtime.compile_model`、`cambricon_runner` build/inspect 白名单、`cambricon_permissions` 请求清理、`deployment_worker` 归档摘要配对、`deploy_plugins/manager.py`、Vue/Legacy 提示与 `tools/verify_cambricon_linux_handoff.py` 同步新名；本地原生与受控容器两条路径均写 `.magicmind`，Runner 输出/检查输入白名单一致（inspect 仅额外兼容旧精确名 `.mm_model`/`.mm`），旧 Runner/新 Worker 或新 Runner/旧 Worker 因文件名协议拒绝，部署预检 `_RUNNER_MODULE_FILES` 与 README 同步清单加入 `cambricon_artifact.py`。`model_artifacts._DELIVERABLE_SUFFIXES` 仅作为候选后缀集合，发现阶段验证持久证据；历史 `.mm_model`/`.mm` 保持原名、原路径、原字节/SHA/artifact_id/版本关联可下载，缺证/错芯片/跨项目/伪后缀拒绝。发布 Owner 在 `_automatic_delivery_choices`/分类/上传前拒绝 `.mm_model`/`.mm` 与未验证 `.magicmind`，发布替身断言合法 `.magicmind` 只发送指定权重（`MLU370-S4`、原文件名），历史后缀可下载但服务端拒绝外发且无上传/远端写入。正式 `.magicmind` 新畅联合同证据未取得，保留 `CAMBRICON_FORMAL_DELIVERY_UNAVAILABLE`；本轮不真实发送。
- **验证**：`python -m pytest tests/unit/test_sophon_risk_continuation.py tests/api/test_sophon_quality_continuation.py tests/unit/test_sophon_binding_continuation.py -q` 更新后 **21 passed**；`python -m pytest tests/unit/test_cambricon_container.py tests/unit/test_cambricon_permissions.py tests/unit/test_cambricon_detect_contract.py tests/api/test_cambricon_conversion.py tests/unit/test_cambricon_artifact_formats.py tests/api/test_controlled_business_files.py -q` **166 passed, 3 skipped**；`python -m pytest tests/api/test_deployment_artifact_visibility.py tests/unit/test_remote_conversion_transport.py -q` **68 passed**；`python -m pytest tests/unit/test_external_algorithm_publish.py -q` **212 passed**；`npx vue-tsc --noEmit` 通过；`node --check static/app.js` 通过；`node --test tests/frontend/sophon-risk-continuation-contract.test.mjs tests/frontend/conversion-governance-ui-contract.test.mjs` **2 passed**；`npm run build:app` 独立 SPA 离线校验 **137 local resources**；真实 Chrome 隔离用例 Legacy `tests/browser/sophon-risk-continuation.spec.mjs` **1 passed (7.6s)**、Vue `frontend/tests/native-sophon-risk-continuation.spec.ts` **1 passed (7.0s)**（均点到正式转换记录列表行按钮、确认窗取消零写、提交一次、发布替身由后端单测断言一次权重写入）。
- **阻断/未验**：远端失败诊断受控取回能力不在当前仓库/接口，远端接续按记录阻断（`BLOCKED`/未实现，不报远端已实现）；现有外发权限 Owner 缺失已以默认失败关闭白名单固化并记录；新畅联 `.magicmind` 正式合同未核实，真实外发保持 `CAMBRICON_FORMAL_DELIVERY_UNAVAILABLE`/`NOT_VERIFIED`；真实 Linux ACL 脚本、真实寒武纪 SDK/板端、A800/双 4070/生产数据未操作；真实新畅联发送、`SDK_REAL_NOT_VERIFIED`/`HARDWARE_PENDING` 保持未验证。

## 2026-12-31 · 算能诊断产物风险确认继续与寒武纪 v1 ACL 修复

- **实现提交** `90a5da9c5`（寒武纪 v1 枚举 ACL，独立提交）、`ec9a5983f`（算能风险确认/归档/登记/单权重发送后端）、`c53f8e8b4`（Vue/Legacy 行入口与确认弹窗）；分支 `feature/external-algorithm-publishing`，VERSION `42.24.615`、四份受保护未跟踪文档、AGENTS、CI workflow 未改。
- **算能后端（LOCALLY_VERIFIED）**：新增 `platform_core/deployment/sophon_risk_continuation.py`，仅对 `sophon/failed/SOPHON_OUTPUT_BINDING_FAILED` 且当前 durable 任务同项目、`MODEL_CONVERSION`、`FAILED`、`attempt>=1` 的诊断产物做独立资格核验：BM1688/FP16 参数与诊断一致、编译器输出映射 `MISSING`、TPU IR 归属 `UNCONFIRMED`/`competing_sdk_alias_candidates`/未选键、独立源 ONNX 对照已执行且有真实数值差异、FP16 质量告警/落盘告警一致、同一 attempt 的 ONNX 检查点/候选/补充证据/FP16 对照/样本输入输出/BModel/ONNX 身份一致、部署合同与标签顺序与源任务和目标版本一致、源模型摘要仍匹配、目标版本未退役/删除中。确认回执固化 `sophon_risk_confirmation.json`（独立幂等身份、evidence_digest、confirmation_id），复核证据变化返回 `SOPHON_RISK_CONFIRMATION_IDENTITY_CHANGED`；归档只从原 `work/` 文件复制到原 job `artifacts/` 并用既有 manifest/source_manifest 规则封存（不重跑转换/导出/模拟/数值对照，不改原 `job.json` 失败终态/错误/阈值/历史证据）。登记通过新增 `model_artifacts.register_risk_confirmed_conversion_artifact` 显式入口：复用版本交付 fence/reservation/store 与同一 artifact_id/sha 身份，仅登记确认的单个 BModel，元数据保留 `risk_confirmation` 与真实数值未通过状态，返回 `download.url`（既有 business file 路径）并且下载不依赖发送成功。
- **单权重发送（LOCALLY_VERIFIED 隔离替身）**：`ExternalAlgorithmPublishService.send_risk_confirmed_artifact` 仅按本次登记 `artifact_id`/`confirmation_id` 校验产物归属与确认身份，复用既有 artifact publication 幂等、存储上传、映射校验与 ChangLian weight 协议，并在既有 `publication_delivery` 版本预留内执行；不调用 `publish`/整版本创建/自动发布回调/启用接口，不发送 ONNX 或其他精度/芯片/版本；同芯片槽位已有其他权重时拒绝覆盖，未知结果不回滚登记/下载，确认层对 `sent/sending/failed/unknown` 不自动重发，仅对未开始或预检受阻重试。测试 `tests/unit/test_sophon_risk_continuation.py` 覆盖完整确认、拒绝路径、未知结果不重发、service/API 投影与真实 publish owner + Fake ChangLian client 单权重幂等。
- **前端（LOCALLY_VERIFIED 静态/类型检查）**：`frontend/src/views/ConversionHistory.vue` 与 `static/app.js`（`jobRow`、`conversionActions428`）最右操作列按服务端 `sophon_risk_continuation.available` 显示「确认风险并继续」，弹窗展示原始差异/未执行项/未完成验证与确认勾选，提交 `sophon-risk-continuation-v1`/`confirm_and_continue` 并携带 expected_attempt/artifact_sha256，项目切换/迟到响应按身份拒绝，确认后刷新列表并显示阶段状态/下载 BModel；保留既有质量续转按钮、详情、日志、菜单、筛选与深链；`frontend/src/types/*`、`frontend/src/api/conversion-jobs.ts` 增加类型与 API；`tests/frontend/sophon-risk-continuation-contract.test.mjs` 固化双端契约。
- **寒武纪（LOCALLY_VERIFIED 单元；真实 Linux NOT_VERIFIED）**：`90a5da9c5` 已提交 `platform_core/cambricon_permissions.py`、单元测试与 `tools/verify_cambricon_linux_handoff.py`：同一 ACL ledger 给当前任务自己的 `execution-inputs/v1` 授 `r-x`（`bits=5`，`attempt_anchor_dir_list`），祖先/`execution-inputs` 保持最小 `--x`，保留 mask 冲突拒绝、预存 ACL 恢复、失败回滚、旧/新 attempt 保留；`tests/unit/test_cambricon_permissions.py` 13 passed。本机 Windows 无真实 Linux，现场脚本未执行，保持 `NOT_VERIFIED`。
- **验证**：`python -m pytest tests/unit/test_sophon_risk_continuation.py tests/api/test_sophon_quality_continuation.py tests/unit/test_sophon_binding_continuation.py -q` **18 passed**（含风险确认/拒绝/未知不重发/真实单权重发送幂等与既有质量续转/输出归属诊断）；`python -m pytest tests/unit/test_cambricon_permissions.py -q` **13 passed**；`npx vue-tsc --noEmit` 0；`node --check static/app.js` 通过；`node --test tests/frontend/sophon-risk-continuation-contract.test.mjs tests/frontend/conversion-governance-ui-contract.test.mjs` **2 passed**；未执行完整 Playwright/真实 Chrome/真实新畅联/SDK/硬件，未操作 A800/双 4070/生产数据。
- **未验/阻断**：真实新畅联发送、真实算能 SDK/板端、真实寒武纪 Linux ACL 交接分别保持 `NOT_VERIFIED`/`SDK_REAL_NOT_VERIFIED`/`HARDWARE_PENDING`/`NOT_VERIFIED`；本机 `gh` 未认证，推送后按最终准确 SHA 查询一次 CI，当前 `CI_PENDING / 查询 BLOCKED`。

## 2026-12-31 · 9c8671eca CI 失败收口（旧版告警作用域、候选删除断言）

- **实现提交** `1b7448a91`；基线 `9c8671eca2a6785b3dff01ed6cbb33e3c4dd1ecb`；分支 `feature/external-algorithm-publishing`，VERSION `42.24.615` 与四份保护文档未改。
- **Chrome `sophonWarningSummary428 is not defined` 根因/修复**：`sophonWarningSummary428`/`sophonWarningDetails428` 原定义在后续 `428` IIFE 内，但 v39 `jobRow()` 与 `openDeployLog()` 在更早 IIFE 中直接调用，真实 Chrome 执行旧版转换日志/行渲染时抛 ReferenceError。现将两函数移到 `static/app.js` 共享顶层（两个调用方均可词法访问，保持唯一实现），并加前端静态作用域回归断言；真实 Chrome `tests/browser/model-and-conversion.spec.mjs -g "Legacy Sophon log"` **1 passed**。
- **`deletable` 断言与服务端合同**：`v39_delete_deploy_job` 仅拒绝运行中状态、`SUCCESSFUL_CONVERSION_STATUSES` 正式成功状态和 `conversion_job_artifact_references` 命中的正式归档引用；`candidate_ready` 不属于成功集合且候选未登记正式产物，实际允许删除（保留项目隔离与目录删除失败 fail-closed）。前端改为保留原有 guard 表达式并显式追加 `||status==='candidate_ready'`，更新 `conversion-unified-task-truth.test.mjs`，新增 API 回归 `test_candidate_ready_unreferenced_conversion_record_can_be_deleted` 通过。
- **control-plane 第一个失败守卫**：`Permanent Remote Conversion guards` 中 `grep -Fq "deletable=['failed','stopped','cancelled','blocked_by_environment'].includes(status)" static/app.js` 因上一轮把 `candidate_ready` 合入数组而失败；现保留该精确子串并通过。
- **`static/vue-catalog/` 缺失结论**：非独立构建/上传问题。前端单元测试（旧 `deletable` 断言）失败使 `npm run build --prefix frontend` 未执行，随后 `if: always()` 上传步骤因没有构建产物触发 `if-no-files-found: error`，下游 P1Z 下载/`test -s static/vue-catalog/...` 因此缺失；修复单测后本地 `npm run build --prefix frontend` 双离线校验通过并生成 `static/vue-catalog/catalog-preview.js/css` 与 `static/vue-app/index.html`。
- **物理回收 `UNKNOWN_INPROCESS_CONSUMER`**：对照旧 SHA `d9f8f7068`，`platform_core/local_material_reclamation.py`、`tests/unit/test_local_material_reclamation.py` 及相关删除声明测试均无差异；本轮未修改；本地定向 **16 passed, 1 skipped**，保留原 fail-closed 非主线程/进程安全检查，不弱化。
- **验证**：`pytest tests/api/test_deployment_artifact_visibility.py` **9 passed**；`node --test tests/frontend/conversion-unified-task-truth.test.mjs tests/frontend/conversion-governance-ui-contract.test.mjs` **11 passed**；`node --check static/app.js` 通过；真实 Chrome 旧版算能日志用例 **1 passed**；`tests/unit/test_local_material_reclamation.py` **16 passed, 1 skipped**。本轮未重做寒武纪 NaN/Inf 修复，未操作 A800。
- **未验/阻断**：真实 MagicMind SDK/固定镜像/板端维持未验；单权重外发待确认；本机 `gh` 未认证，推送后按新 SHA 单次核对前端主 Job、Remote Conversion、P1Z、Portable 与完整制品，若仍无法认证则如实记录阻断。

## 2026-12-31 · 寒武纪 ONNX 回退条件与对照样本数收口

- **实现提交** `38ab9215c`；分支 `feature/external-algorithm-publishing`，VERSION `42.24.615` 与四份保护文档未改。
- **修复**：`prepare_compiler_input` 先对原始 ONNX 执行 3 个实际采样并检查有限性，原始输出出现 NaN/Inf 时明确阻断且不写入回退编译输入；仅当优化件结构/合同或优化输出异常，且原始 ONNX 结构合同、来源标签绑定与实际采样输出均核验通过时，才回退已核验原始 ONNX；双方输出有限但数值偏差超预算时保留原差异告警与合规回退。
- **报告与展示**：`onnx_equivalence` 报告写入 `sample_count`（实际执行对照样本数）、`planned_sample_count`、`comparisons_executed`、`comparison_status`；优化件结构异常时 `sample_count=0`、`comparison_status=not_executed`，差异记录写入 `comparisons_executed=0`、`comparison_status=not_executed` 与“未执行样本数值对照”说明；Vue/Legacy 差异详情新增「对照样本」显示已执行样本数或未执行。
- **验证**：`tests/unit/test_cambricon_detect_contract.py` 新增/更新四场景（原始输出非有限阻断、仅优化件非有限回退、有限值偏差保留告警回退、优化件结构异常跳过对照）并全部通过；合并定向 `pytest` **137 passed, 2 skipped**；`npm run build` 双离线构建通过；`node --check static/app.js`、前端治理契约 **1 passed**、Chrome `native-sophon-quality-continuation.spec.ts` **4 passed**。
- **未验/待确认**：真实 MagicMind 1.14.2 SDK/固定镜像/板端保持 `SDK_REAL_NOT_VERIFIED`/`HARDWARE_PENDING`；单权重外发继续待确认；未操作 A800。本机 `gh` 未认证，推送后按最终准确 SHA 单次查询 CI/P1Z。

## 2026-12-31 · 算能候选终态与寒武纪 Detect 通用合同/部署预检（三笔提交）

- **实现提交** `63aa43549`（算能候选终态与远程/下载闭环）、`d89dd4b39`（寒武纪 Detect 通用合同与数值告警证据）、`ef0528ef0`（profile 登记工具与预检磁盘空间）；基线 `d9f8f7068`；分支 `feature/external-algorithm-publishing`，VERSION `42.24.615` 与四份受保护文档哈希匹配；未改 Task 安全核心、数据库 Schema、正式外发准入、PR 或 CI workflow。
- **算能候选终态（LOCALLY_VERIFIED）**：新增 `candidate_ready` job 状态并映射既有 `TaskStatus.PARTIAL_SUCCESS`，不加入 `SUCCESSFUL_CONVERSION_STATUSES`、不触发正式产物登记或自动外发；`sophon_candidate.py` 统一候选回执校验、公开投影与候选下载记录；`deployment_worker.py` 将 TOP 通过但 BModel 官方对照纯数值差异汇总为 `sophon_quality_warning`/候选证据后落入 `candidate_ready`，不写成功 manifest/sophon_validation、不写人工确认；远程同步/恢复保留候选终态与证据且重连不重复提交；`app.py::_business_file_records` 仅经候选回执与摘要校验开放既有 artifact 下载，保持项目隔离，`/package` 与 `/deploy/artifacts` 不向候选开放；Vue/Legacy 显示「候选已生成 · 数值对照有差异」，100% 仅表示本次转换执行结束。
- **寒武纪 Detect 合同（LOCALLY_VERIFIED）**：新增 `platform_core/detect_contract.py`，支持 YOLO11 n/s/m/l/x 普通 Detect、单/多类、640/800 静态输入及按真实图保留输入输出名称；拒绝动态轴、未知/歧义布局、错误标签绑定或顺序、未验证 end2end/NMS、INT8、Pose/Segment/Classify/OBB 与未验证 YOLO26；`validate_onnx_profile`/创建前预览与 `compile_model` 共用合同并绑定 `contract_sha256` 到编译/检查/产物证据；`prepare_compiler_input` 对 ONNX BASIC 优化件结构合同失败或前后纯数值差异回退已核验原 ONNX 并记录 `numeric_differences`；`_sdk_main inspect` 返回实际输入输出名称/形状并由 `compile_model` 对照合同校验。
- **寒武纪数值告警与统一展示（LOCALLY_VERIFIED）**：`deployment_worker.py` 将优化前后纯数值差异转为既有 `numeric_quality_warning` 结构化告警并继续编译候选，保留实际测量/参考阈值/差异/未执行检查，不标记数值通过、不人工确认；`conversion_tasks.py`、`conversion_management_service.py`、`model_asset_views.py` 投影 `numeric_quality_warning`；Vue/Legacy 转换记录行与详情统一展示告警。编译/SDK/必需验证失败、产物缺失损坏、芯片或来源身份不符、真实张量缺失、输出合同不明仍硬阻断。寒武纪保持既有正式交付/附件门禁 `CAMBRICON_FORMAL_DELIVERY_UNAVAILABLE`。
- **部署交付与兼容矩阵（LOCALLY_VERIFIED）**：`cambricon_runtime.compatibility_matrix()` 随资源/catalog 投影平台合同、真实 SDK 编译、独立反序列化与板端推理四列，缺真实证据标 `SDK_REAL_NOT_VERIFIED`/`HARDWARE_PENDING`，资源卡展示完整矩阵；新增 `tools/cambricon_register_profile.py` 默认只读计划，仅显式 `--apply` 创建缺失 profile，已存在一致不写入、冲突拒绝覆盖；`tools/cambricon_runner_preflight.py` 增加 work_root 可用空间与 `limits.disk_mb` 对比及 `WORK_ROOT_DISK_INSUFFICIENT`；`deploy/cambricon/README.md` 同步登记、矩阵与预检说明；既有 UID/SO_PEERCRED、两条 Socket 权限链、固定镜像/独立 Docker Socket/`--pull=never`、每请求 `.magicmind-runner` 权限和 `0640` 产物策略保持不变，无 `0777` 回退。
- **单权重手动外发合同缺口（待确认，未实施）**：现有 `ExternalAlgorithmPublishService.publish` 仍为整版本发布，`select_publication_artifact` 以 `EXTERNAL_WEIGHT_AUTOMATIC_SELECTION` 拒绝手工选择 artifact；新增单权重发布需确认最小合同：以 `artifact_id` + 版本/项目身份绑定并校验正式归档摘要/来源、风险确认记录与幂等回执/未知回查、既有权限或新增权限点、正式外发准入范围（仍不得让候选/附件借用正式启用资格）、失败与重试边界；确认前不提供伪装整版本接口。
- **验证**：`python -m pytest` 定向合并最终 **184 passed, 2 skipped**（含算能候选/质量续转、转换任务、下载可见性、寒武纪合同/容器/预检/登记、资源检测与动态目录；`tests/api/test_dynamic_conversion_catalog.py::test_two_web_worker_processes_share_one_durable_sdk_scan` 本机子进程导入环境失败 `No module named 'tests.api'`，未改相关代码，交 CI 复核）；`npm run build` vue-tsc 0 且 Catalog/独立 SPA 双离线校验通过；`node --test tests/frontend/conversion-governance-ui-contract.test.mjs` **1 passed**；`node --check static/app.js` 通过；Chrome `native-sophon-quality-continuation.spec.ts` **4 passed**。
- **未验/阻断**：真实 MagicMind 1.14.2 SDK/固定镜像/Docker daemon、MLU370-S4 板端、生产转换/外发保持 `SDK_REAL_NOT_VERIFIED`/`HARDWARE_PENDING`/`NOT_VERIFIED`；A800/生产服务/正式数据未操作；本机 `gh` 未认证，推送后按最终准确 SHA 单次查询 CI/P1Z 若仍无认证则如实标记阻断。

## 2026-12-31 · 算能纯数值对照差异转质量告警并继续候选（候选终态表达待确认）

- **实现提交** `78e2da0e7`；基线 `48e144490aed73cbc1ad5325c44a760bebb987c6`；分支 `feature/external-algorithm-publishing`；VERSION `42.24.615` 与四份受保护文档未改。未改 Task 安全核心、数据库 Schema、正式启用/外发准入、PR/CI workflow。
- **已落地（LOCALLY_VERIFIED）**：
  - `platform_core/deployment/sophon_numeric.py`：`compare_detector_outputs` 对坐标/低值概率/常规类别概率容差超限不再提前抛错，保留原预算与原始测量值，记录结构化 `differences`（actual/reference_threshold/details）并继续阈值/NMS/其余样本；`checks` 明确 `passed/failed/not_run`，`not_executed` 独立列出。检测语义变化（阈值候选增删、类别变化、NMS 不一致）与非法输入仍按原 `NumericToleranceError`/`ValueError` 阻断。`verify_top_samples` 为差异绑定阶段/样本/输出/输入输出文件身份，并汇总 `comparison_differences`。
  - 新增 `platform_core/deployment/sophon_warning.py`：`sophon-numeric-quality-warning-v1` 结构化告警（`status=failed`、`numeric_verification=failed`、`conversion_continues=true`、`summary=数值对照有差异，转换继续`、官方原始对照状态/容差/失败张量、SDK/attempt/source_identity/checkpoint 摘要绑定、差异列表、未执行检查、样本汇总），列表/详情使用有界公开投影并隐藏宿主路径。
  - `deployment_worker.py`：TOP 官方对照失败经既有 SDK/文件/结构/身份复核后，若仅有纯数值差异则写入 `sophon_top_supplemental.json` 告警并继续 `model_deploy`/检查/独立验证，不进入人工确认、不创建 `quality_exception`/决策记录；候选 `compiler_numeric_status` 记为 `NUMERIC_DIFFERENCES_RECORDED` 而非 PASS，`sophon_candidate.json` 保留 `official_transform_status=FAILED` 与告警。编译/结构/证据/身份/超时错误仍按原合同终止。旧 `quality_continuation` 兼容分支保留且未进入新任务路径。
  - `conversion_tasks.py`、`conversion_management_service.py`、`model_asset_views.py`：告警随失败候选回执/job 记录投影到列表、详情与版本转换历史；反复刷新不创建任务/决策。Vue `ConversionDetailPanel.vue`/`ConversionHistory.vue` 与 Legacy `static/app.js` 共用后端告警：行/主界面显示摘要，展开显示阶段、实际误差、对照参考阈值、检查状态与未执行验证，不新增阈值配置或例行确认弹窗；数值一致性显示未通过（有差异），编译/产物/数值/硬件仍独立展示。
- **待确认的终态冲突（未擅自实施）**：新告警路径完成编译后仍停在既有候选边界 `SOPHON_SUPPLEMENTAL_CANDIDATE`（job `status=failed`），因为 `done` 在 `conversion_tasks.conversion_outcome` 会变为 `blocked_by_hardware`，而 `model_artifacts.SUCCESSFUL_CONVERSION_STATUSES` 包含 `blocked_by_hardware/partial_success`，会触发 `refresh_conversion_artifact_registration` 与 `request_external_auto_publish_for_conversion_if_enabled`；仅删除 `SOPHON_QUALITY_EXCEPTION_CANDIDATE` 或改抛失败无法满足“不因此失败且不进入正式启用/外发”。**最小候选结果表达提案（待用户确认）**：新增明确候选 job 状态（如 `candidate_ready`），在 `conversion_outcome` 映射到既有终态 `TaskStatus.PARTIAL_SUCCESS`，但不加入 `SUCCESSFUL_CONVERSION_STATUSES`、不触发产物登记/自动外发；保持 `sophon_candidate.json`、候选 Owner/资格、`formal_activation_eligible=false`、`hardware_verified=false` 与告警未通过语义不变，并在转换历史展示候选状态。确认前不改状态机/API 终态。
- **验证**：后端定向 `pytest`（sophon 数值低概率/补充/质量续转/转换/输出映射/数值完整性/产物保留/远程持久/API）**238 passed, 2 skipped**；前端 `vue-tsc --noEmit` 0、`npm run build` 双离线构建通过（Catalog 41 文件、SPA 137 资源）、`node --test tests/frontend/conversion-governance-ui-contract.test.mjs` **1 passed**、`node --check static/app.js` 通过、Chrome `native-sophon-quality-continuation.spec.ts` **3 passed**（新增告警展示/无例行确认用例）。真实 MagicMind/Sophon SDK、真实 BMODEL/板端、A800、生产转换与正式外发仍 `NOT_VERIFIED`/`HARDWARE_PENDING`；CI 待推送后按最终 SHA 单次查询。

## 2026-12-31 · Chrome 150% 转换记录行内详情溢出修复

- **实现提交** `1cfc4f3ce`；基线 `ec4b0891485fc238b59f2538ee331a331caf6ff8`；VERSION `42.24.615`、保护文件未变。
- **根因（正式构建 + 真实 Chrome 复现）**：`ec4b08914` 在 150% 真实 Chrome viewport 853.33px 下复现 `inlineGeometry.panel.left=-82`。Element Plus 表格 `.el-scrollbar__wrap` 内容宽 886px/client 755px；点击行内详情前 `rowMore.scrollIntoViewIfNeeded()`/详情按钮将横向 `scrollLeft` 推到约 131px；原行内面板位于 `<el-table>` 展开行内，随表格滚动内容左移到 `dialog.left - 82px`。125% 视口无需该横向滚动因此通过。
- **最小修复**：仅在 `frontend/src/views/ConversionHistory.vue` 移除隐藏 expand 列/`expand-row-keys` 展开行，将 active 行内 `ConversionDetailPanel` 放到同一「转换记录」弹窗内 `<el-table>` 下方同级 `.conversion-inline-wrap`；表格横向滚动仍可独立滚动行首/操作列，面板宽度受同级容器约束不随 `scrollLeft` 位移；保持单弹窗、行内进度/按钮、任务日志入口、Esc/回焦和旧深链。未改测试断言、容差、缩放方式、后端或 CI workflow。
- **验证与证据**：`npx --no-install vue-tsc --noEmit` 通过；`npm run build` 同时通过 Catalog（41 文件）与独立 SPA（137 资源）离线校验；根目录真实 Chrome `experience-r2-real-zoom.spec.mjs --grep "R2 algorithm library remains single-column at real Chrome"` **2 passed**（125%/150%）；`native-conversion-history.spec.ts` 中单弹窗/行内展开/回焦/旧深链/150% 行操作 6 项 **6 passed**。修复后 150% 几何：dialog `0..853.33`、table `49.33..804`（scrollWidth 885/clientWidth 755/scrollLeft 130.67）、panel `49.33..804`、bodyOverflow 0、documentOverflow 0；修复前 panel left `-82`。证据 `artifacts/test-runs/20261231-chrome-zoom-prop/{before-fix-zoom-geometry.json,after-fix-zoom-geometry.json,after-fix-150pct.png}`。完整回归交现有 CI；最终 CI 待推送后按准确 SHA 单次查询。

## 2026-12-31 · Catalog 懒加载、算能首次受理门禁与寒武纪真实 Linux 交接（三项独立提交）

- **实现提交** `5b34f363e5b17b9095ab462b3251b956feec1b20`（Catalog 懒加载）、`3e6c5235fa5d86e00e3aea7c25c3e39450a7f521`（算能受理门禁）、`4a60dabf0113cf6540a2184fcc714d1b78dc113a`（寒武纪 Linux 交接），基线 `ff76ef1c5`；分支 `feature/external-algorithm-publishing`，VERSION `42.24.615` 未改，四份保护文件未变。
- **1. Catalog 懒加载构建（LOCALLY_VERIFIED）**：复现 `npm run build` 报 `Page is not dynamically loaded: ConversionHistory.vue`。证据：Catalog manifest 把 ConversionHistory 输出为 `_ConversionHistory-*.js` 共享块，`src/app/ConversionDetailPanel.vue` 静态导入该块（Rollup 将 `conversion-quality-open.ts` 并入 ConversionHistory 块），导致 `src/views/ConversionHistory.vue` 不作为源路径动态入口出现；独立 SPA 构建此前通过但 Catalog 校验失败。删除共享静态模块，Vue 行内由 `qualityRequest` prop、独立详情路由由一次性 `conversion_quality_open=1` 查询传给既有 `ConversionDetailPanel` 确认流程；未删校验名单、未恢复第二详情大弹窗。`npm run build` 通过 Catalog（41 files）与独立 SPA（137 resources）两套离线校验；Chrome `native-conversion-history.spec.ts` + `native-sophon-quality-continuation.spec.ts` 19 passed，`model-browse.spec.ts` + `lazy-pages.spec.ts` 3 passed；`tests/frontend/vue-offline-chunks.test.mjs` 2 passed；前端契约 1 passed。
- **2. 算能续转首次受理门禁（LOCALLY_VERIFIED）**：首次确认在创建任务前强制检查存储的 `content_identity` 结构与必要证据存在/可读/大小，并完整重算 NPZ/MLIR/报告内容摘要、校验与原记录一致；缺失 NPZ、摘要变化、`verified=false` 均 409 且不写决策/不创建任务。列表/详情只用存储证明+ stat/size 零解压提示（`evidence_metadata_problem`），不逐行加载或哈希大型 NPZ，提交时完整权威复核；Vue/Legacy 继续使用服务端 `available`/reason/error。区分已有决策回查：按项目/决策与请求身份在读取证据前返回既有 created 任务或对账已有 creating 任务回执；creating 且无任务回执时只读返回未知，不重提写操作、不创建第二任务；证据/检查点离线仍可由 by-request 与既有决策查询。回归 `tests/unit/test_sophon_quality_continuation.py` + `tests/api/test_sophon_quality_continuation.py`（与寒武纪合并最终定向 102 passed/2 skipped；算能本项 12 passed）。
- **3. 寒武纪真实 Linux 目录交接（真实 Linux WSL2 隔离环境验证；真实 Docker/MagicMind/板端未验）**：
  - 真实 Linux 探针发现 Worker 默认 umask 创建的任务目录为 `2755`（组 `magicmind-callers` 无写权限），runner（uid/gid 映射）无法创建 `.magicmind-runner`，旧流程失败。修复：`cambricon_runtime.compile_model` 的 Worker 路径在调用 runner 前用 `_prepare_worker_handoff_root` 创建/核验 `work/.magicmind-runner` 为 `2770`（继承共享组，不扩大 worker work 目录）；`cambricon_runner._apply_output_root_policy` 接受并校验 Worker 拥有的共享根（同组 0770/2770）而不 chown，仅将新建的每请求目录设为映射 UID/GID 的 `0770`，产物统一 `0640`；无 `0777` 回退，权限不足在 executor 前以 `MAGICMIND_OUTPUT_PERMISSION_REJECTED` 拒绝。`cambricon_runner_preflight.py` 要求 `work_root` 为 `2770`。
  - 新增 `tools/verify_cambricon_linux_handoff.py` 并在 WSL2 Ubuntu 22.04（Linux 6.18 WSL2、Python 3.10.12）真实执行：Worker uid 2000/gid 2002 创建任务路径（父目录 `2770`/各级 `2755`、交接根 `2770`），runner uid 2001 gid 2002 (+docker 2003) 创建请求目录 `0770`，容器映射 2001:2002（无附加组）写入测试产物（初态 `0644`），runner 校验所有权/SHA 后设为 `0640`，Worker 经既有收件语义读取、校验摘要并接收成品，请求目录移除；缺失交接根权限的对照任务在 executor 调用前 `REJECTED/MAGICMIND_OUTPUT_PERMISSION_REJECTED`，无 executor/无输出/无 world-writable 路径；隔离预检（临时账号/组、临时 systemd unit 模板副本、真实 Unix socket 权限、只读桩 Docker CLI 镜像回显）返回 `ok=true`。临时账号/目录已清理，未安装服务、未启动 Docker/容器、未执行真实 SDK。证据：`artifacts/test-runs/20261231-cambricon-linux-handoff/linux-handoff-report.json`。Windows 单元回归 90 passed/2 skipped（含共享根接受/拒绝与 symlink）；WSL 命令外壳因本地 WSL localhost 警告返回非零但脚本报告 `ok=true`，已核对 JSON。
- **未验/待批准**：真实 Docker daemon/Image ID 解析、真实 MagicMind 1.14.2 镜像/SDK、MLU370-S4 板端仍分别 `NOT_VERIFIED`/`SDK_REAL_NOT_VERIFIED`/`HARDWARE_PENDING`；A3/A4 仍未批准；生产算能真实失败材料仍缺，未操作 A800/生产服务/正式数据。最终 CI 待集中快进推送后按最终 SHA 单次查询。

## 2026-12-30 · 算能内容身份匹配/记录行确认与寒武纪输出权限/双链路预检收口（两项独立提交）

- **实现提交** `5e723e8421ef30bcec91ea8ac7662317b9b7d1f0`（算能）、`2cf1ebb5d7d1e820e0973109a5e0a197ef98f624`（寒武纪）；保留此前 `48a14d4a6`/`1541ad3cf`/`34846c40e` 三笔提交及基线 `ba706bc64`。分支 `feature/external-algorithm-publishing`，VERSION `42.24.615` 未改；四份受保护未跟踪文档哈希匹配。未改 TaskRepository/Scheduler/Node Agent/Supervisor/Worker 安全核心、数据库 Schema、部署空闲门禁、正式外发准入、VERSION、PR、CI workflow 或生产权限。本轮内容匹配取代上一笔仅“忽略生成归档字节”的临时匹配：上一版只忽略生成文件的 hash/size，仍以文件名及少量固定字段判断，存在同名同指标但内容变化被误判为同一异常的风险，现改为真实内容身份。
- **算能（真实内容身份匹配 + 记录行确认入口）**：
  - 保留原始 `failure_digest` 与全部原始证据字段不变；`build_exception(..., evidence_root=...)` 追加 `content_identity`（`sophon-evidence-content-v1`）：对 `original_input/sdk_input/sdk_onnx_reference/top_output/weights/sample_input/sample_output/input/output` 的 NPZ 按排序后的绑定张量键、Shape、dtype 与实际 C-order 字节生成稳定摘要（不依赖 ZIP 时间戳/压缩元数据）；MLIR、报告与其他原始文件沿用精确文件 SHA256/size，无法按 NPZ 解析、文件缺失/符号链接/与原始记录摘要不符时标记 `verified=false` 并要求重新核验。`failure_digest` 仍覆盖完整原始记录；`match_digest` 不再比较生成文件字节，而由 `continuation_matches` 对双方已验证的 `content_identity` 做精确 canonical JSON 比较，任何张量内容、dtype/shape/key、原始文件内容、名或核查状态变化均拒绝；源 ONNX/工具、阶段、样本、输出、指标完整 details（含 0.00381469726562 / 0.00244140625 / 640）、SDK、合同、检查点仍精确绑定，后续独立验证与数值阈值不变。确认构建时重新计算原失败证据内容并与已存 `content_identity` 精确核对，不一致返回 409；旧记录无内容证明时仅在存在生成证据槽位时绑定重算摘要，否则沿用原始精确身份比较。回归覆盖：NPZ 归档时间戳/压缩方式不同但张量相同可继续；同文件名/同错误指标但张量或报告内容变化必须拒绝；篡改 continuation 的原内容身份必须拒绝。
  - 服务端在 `v39_list_deploy_jobs` 与 `v423_version_deployments`（含 Vue asset_view 与旧投影）对算能数值容差失败行明确返回同一 `sophon_quality_continuation` 投影（含 `available`、`decision_id`、`existing_job_id`、原证据/检查点）；仅该失败类别附加，其他行保持原合同。
  - Vue `ConversionHistory.vue` 仅在服务端明确 `available && !existing_job_id` 时在行操作栏显示「确认风险并继续」，通过 `conversion-quality-open` 一次性意图交给 `ConversionDetailPanel.vue` 复用同一确认弹窗、勾选、原请求身份（sessionStorage 同 key）、回查与错误处理；Legacy `static/app.js` 在版本转换记录行与部署转换行接入同一 `openSophonQualityContinuation` 流程。普通算能续跑/诊断（从 ONNX/BModel 续跑）仍为独立动作、不携带 `sophon_quality_confirmation`；弹窗与行入口均保持候选边界，不标正式启用、外发或已验证。A3 候选合法登记与 A4 单权重风险外发仍分别列为待批准，未改代码。
  - 算能验证：`python -m pytest tests/unit/test_sophon_quality_continuation.py tests/api/test_sophon_quality_continuation.py -q` → **8 passed**；Vue 正式构建（Node v22.23.4，checkout `2cf1ebb5d`，138 local resources）通过；`node --test tests/frontend/conversion-governance-ui-contract.test.mjs` **1 passed**；Chrome `native-sophon-quality-continuation.spec.ts` **2 passed**（含行操作栏复用详情流程与普通 ONNX 续跑分离）；Chrome 既有 `native-sophon-recovery.spec.ts` + `native-conversion-history.spec.ts` **28 passed**；`node --check static/app.js` 通过。
- **寒武纪（输出目录权限与两条授权链路）**：
  - 删除 Linux `chmod 0777` 回退。`platform_core/cambricon_runner.py` 按 profile `container_user` 的显式 `runner_uid:caller_gid` 映射建立每次请求独立的 `.magicmind-runner/<request_id>` 目录（拒绝复用已有目录/符号链接），POSIX 下校验 runner 有效 UID 与映射一致（或 root 显式映射），对 `.magicmind-runner` 与请求目录执行 `chown` 到映射 UID/GID + `chmod 0770` 并核验；输出产物执行所有者/组核验并统一 `0640`（组只读，Worker 在共享组内可读/改名收件）；任何 chown/chmod/映射/归属失败均在 Docker executor 前以 `MAGICMIND_OUTPUT_PERMISSION_REJECTED` 拒绝。Windows 隔离路径不再使用 0777。保留 `--pull=never`、当前请求标签清理与读回、UID 白名单/SO_PEERCRED、Worker 执行锚点。
  - `platform_core/cambricon_container.py` Profile 新增必填数值 `runner_socket_gid`、`docker_socket_gid`；要求 `container_user` 为非 root 数值 UID/GID 且 GID 等于 `runner_socket_gid`，`docker_socket_gid` 必须与调用组不同（两条链路分离）。`serve_unix_socket` 将 socket 映射到映射 UID/GID 并核验 `0660`。
  - `deploy/cambricon/magicmind-runner.service` 明确 `User=magicmind-runner`、`Group=magicmind-callers`（profile `runner_socket_gid`/container GID）、`SupplementaryGroups=magicmind-docker`（profile `docker_socket_gid`），`RuntimeDirectoryMode=0750`；`README.md` 写清 `vipuser → runner Socket` 与 `runner → 独立 Docker Socket` 两条链路账号/组/目录权限、固定镜像本地 ID/RepoDigest 校验和安全边界，未把平台账户加入 Docker 组、未开放 Socket 或修改生产权限。
  - `tools/cambricon_runner_preflight.py` 只读预检区分并核验：runner/worker 账号 UID、runner UID 与 container 映射、Worker 只在 `magicmind-callers`、runner 在 `magicmind-docker`、Worker 不得在 `magicmind-docker`、systemd unit 的 User/Group/SupplementaryGroups/RuntimeDirectory/允许 UID、runner socket 父目录/ socket 权限、独立 Docker socket 所有者/组/0660、work_root 共享收件权限、固定镜像通过同一独立 daemon 的只读 `image inspect` 解析；缺失/不匹配返回具体原因（如 `RUNNER_NOT_IN_DOCKER_GROUP`、`WORKER_IN_DOCKER_GROUP_FORBIDDEN`、`DOCKER_SOCKET_GROUP_GID_MISMATCH`、`SYSTEMD_UNIT_NOT_PROVIDED`、`MAGICMIND_IMAGE_IDENTITY_MISMATCH`），不写文件、不启动服务。
  - 寒武纪验证：`python -m pytest tests/unit/test_cambricon_container.py tests/api/test_cambricon_conversion.py -q` → **88 passed, 1 skipped**（Windows 隔离替身；真实 Linux AF_UNIX/SO_PEERCRED 握手仍跳过）；新增输出目录映射失败/executor 前拒绝/产物权限/预检双链路与失败原因用例；`py_compile`、`profile.example.json` 字段审阅通过。Ray/MLU 真实 Linux、MagicMind 1.14.2 镜像、独立反序列化与 MLU370-S4 板端保持 `SDK_REAL_NOT_VERIFIED`/`HARDWARE_PENDING`/`NOT_VERIFIED`；未执行真实 preflight on Linux。
- **未验/待批准**：生产算能真实失败 job ID/attempt/完整日志仍未提供，现场根因仍未核实；A3 候选登记与 A4 单权重风险外发仍未批准未实施；真实 Linux 账号/组/权限/Socket/daemon/preflight 与真实 MagicMind SDK/镜像/板端仍未验证；未操作 A800/生产服务/正式数据。最终 CI 状态待推送后按准确 SHA 单次查询，当前不宣称 CI 通过。

## 2026-12-30 · 算能人工确认闭环补强与寒武纪镜像/端点执行闭环（两项独立提交）

- **实现提交** `48a14d4a616d74370beb02e3caa5798bbef28116`（算能）、`1541ad3cf9e46f62ab73276a63876ea70bb08215`（寒武纪）；基线 `ba706bc6452336e6556761c6ab253949f8aeaefb`；分支 `feature/external-algorithm-publishing`，VERSION `42.24.615` 未改；四份受保护未跟踪文档哈希匹配；未改 TaskRepository/Scheduler/Node Agent/Supervisor/Worker 安全核心、数据库 Schema、部署空闲门禁、正式外发准入、VERSION、PR 或 CI workflow。
- **算能（人工确认与稳定匹配）**：
  - **生产定位边界**：未提供生产失败 job ID、attempt 与完整日志，生产“重复失败”具体落在确认受理/续转匹配/编译哪一步**未核实**，未重跑真实转换。隔离夹具覆盖两条路径：普通续跑无风险确认仍以 `SOPHON_TRANSFORM_NUMERIC_FAILED` 终止；人工确认命中同一异常后进入 `model_deploy`/结构检查并保留 `SOPHON_QUALITY_EXCEPTION_CANDIDATE`，不写验证通过。
  - `platform_core/deployment/sophon_quality.py` 保留不可变 `failure_digest`（继续覆盖完整原始证据）；新增 `match_digest`/`matching_identity` 供 `continuation_matches` 使用：仅排除重跑时生成的 NPZ/MLIR/报告文件容器字节摘要（`identity` 中 `original_input/sdk_input/sdk_onnx_reference/top_output/mlir/weights/report/sample_input/sample_output` 的 sha/size，以及顶层 `input/output` 文件字节），但保留这些文件的名字；源 ONNX 与工具、阶段、样本、输出名、指标、完整 `details`（含 0.00381469726562 / 0.00244140625 / 640 与阈值检查标志）、SDK、合同和检查点身份全部精确匹配，任何改动 fail-closed，不做近似放行。
  - `tests/unit/test_sophon_quality_continuation.py` 增加 640 场景回归：同语义重跑但生成归档字节变化可通过匹配；数值细节、阶段/样本/输出/指标/失败张量、源 ONNX、工具、SDK、合同或检查点变化全部拒绝；原 `failure_digest` 与原始异常不变。
  - Vue `ConversionDetailPanel.vue` 与 Legacy `static/app.js` 的风险确认一级动作统一为「确认风险并继续」，保留服务端 `available` 门槛、原证据/误差/预算/失败原因/检查点展示、原请求回查与取消焦点返回；新增 Chrome 用例 `frontend/tests/native-sophon-quality-continuation.spec.ts`（模拟 HTTP）并留截图。
  - **待批准（未改代码）**：A3 合法候选登记需要新增可区分的 job/候选状态并由既有 `ModelArtifactService`/产物 Owner 登记，同时保持 `formal_activation_eligible=false`、不进入正式启用/外发，影响转换历史/资产目录/交付质量/版本退休引用；A4 单权重风险外发需要新动作/确认记录与 API、权限、幂等/未知读回和 UI，现有正式外发只按整版本发布。两项涉及状态机/正式准入/外发 API 合同，已列最小改动和失败/回退边界，等待确认后再实施。
- **寒武纪（镜像、Docker 端点、编译运行与清理）**：
  - `platform_core/cambricon_container.py`：Profile 新增管理员登记 `docker_binary`/`docker_socket`；`UnixSocketRunnerTransport` 将连接超时与回执等待分离，回执等待绑定请求 `timeout_seconds` + 有界清理宽限，不再被固定 30 秒读超时中断。
  - `platform_core/cambricon_runner.py`：`resolve_image` 在指定 `--host unix://<docker_socket>` 的同一 daemon 读取 `.Id`/`.RepoDigests`/`.RepoTags`；本地完整 Image ID + RepoDigests=[] 直接以 Image ID 运行，RepoDigest 仅在同 daemon 验证并解析到本地 Image ID，Tag 只作 `image inspect` 查找线索，禁止拼接 `repository@ImageID`；所有 run 显式 `--pull=never`，所有 Docker 调用清理继承 `DOCKER_*` 环境。默认执行器持续有界读取 stdout/stderr（1 MiB 上限），取消/超时清理仅检查并删除带当前 `magicmind.request`/`magicmind.profile` 标签的容器，同 daemon inspect 复核；未知/身份不符如实返回 `cleanup` 状态，不以客户端退出冒充已停止。非 root 容器用户输出目录在 root 时 chown，非特权时退化为每请求隔离可写目录。
  - 交付 `deploy/cambricon/profile.example.json`、`magicmind-runner.service`、`README.md`（登记、systemd、只读预检、撤销说明）及 `tools/cambricon_runner_preflight.py`（检查管理员所有权/权限、入口脚本、Docker CLI/Socket、Profile、模块；不写入不启动服务）。未安装、未改 Socket/生产权限、未加 Docker 组。
  - 保留既有 UID 白名单/SO_PEERCRED、Worker 执行锚点、路径隔离、镜像/SDK 身份、无 privileged/任意挂载/平台密钥合同。
- **验证**：算能定向 `pytest tests/unit/test_sophon_quality_continuation.py tests/api/test_sophon_quality_continuation.py` **7 passed**；前端正式构建（Node v22.24.0、checkout `ba706bc64`、137 资源）通过，`conversion-governance-ui-contract.test.mjs` **1 passed**，Chrome `native-sophon-quality-continuation.spec.ts` **1 passed**（截图在 `artifacts/test-runs/20261230-sophon-quality-closure/`）；寒武纪 `pytest tests/unit/test_cambricon_container.py tests/api/test_cambricon_conversion.py` **84 passed, 1 skipped**（Windows 替身），preflight Windows 烟雾通过，`py_compile`/`git diff --check` 通过。未运行全仓 pytest、完整 Playwright 或真实硬件/SDK 测试。
- **未验/待边界**：生产算能失败材料/真实 job ID/attempt 日志缺失，根因未核实；A3/A4 待批准；真实 Linux `AF_UNIX`+`SO_PEERCRED` 握手 Windows 跳过 `NOT_VERIFIED`；真实 MagicMind 1.14.2 固定镜像/现有镜像 probe/离线编译/独立反序列化与 MLU370-S4 板端保持 `SDK_REAL_NOT_VERIFIED`/`HARDWARE_PENDING`；未操作 A800/生产服务/正式数据；未改 VERSION/PR/CI workflow/保护文件。
- **CI/推送**：待文档提交后集中正常快进推送；按最终准确 SHA 单次查询 CI，当前状态 `CI_PENDING`。

## 2026-12-30 · 寒武纪 runner 强制 Worker 锚点收口（最后一处授权）

- **实现提交** `f44704f94bea5fcb0c2ced2696e9717773362329`；基线 `1f2a7a4d713a64d9461cdfecab9b5f720e07b4fe`；唯一分支 `feature/external-algorithm-publishing`，VERSION `42.24.615` 未改；四份受保护未跟踪文档哈希匹配；未改 TaskRepository/Scheduler/Node Agent/Supervisor/Worker 安全核心、数据库 Schema、部署空闲门禁、外发准入、PR 状态或 CI workflow。
- **根因/差异**：`platform_core/cambricon_runner.py::_authorize_task_execution()` 仍保留旧兼容提前返回：当 `job.json` 含 `task_id`/`attempt` 且执行锚点目录不存在时直接返回，允许 build/inspect 在无 Worker 锚点的情况下继续到 Docker executor。
- **修改**：
  - 删除上述兼容例外；build/inspect 始终必须取得当前任务、项目与 attempt 的既有可信 Worker 执行锚点 `task_runtime/artifacts/<task_id>/execution-inputs/v1/attempt-<attempt>.json`。即使 `job.json` 字段齐全，锚点目录/文件缺失、不可读、身份不一致、旧 attempt、任务终态或路径不符均在 Docker executor 前以 `MAGICMIND_TASK_AUTHORIZATION_REJECTED` 拒绝。
  - 保留 `platform_core/deployment/conversion_tasks.py` 现有 `write_magicmind_execution_authorization` 发布路径与 TaskRuntime Worker fencing，不另建授权文件体系，不读平台 DB，不改 Task 安全核心、数据库 Schema 或部署门禁。
  - 保留 probe 的 UID 白名单与可信对端身份核验；probe 仍无需任务锚点且不能访问任务目录；原生 `MC_MAGICMIND_PYTHON`、算能续转、镜像/SDK 身份、路径限制与外发门禁合同保持。
  - `tests/unit/test_cambricon_container.py`：将原“完整 job.json 无锚点目录可执行”用例改为 build/inspect 参数化回归，断言完整 job 字段但锚点目录缺失返回授权拒绝且 Docker executor 未调用；继续覆盖合法当前锚点可执行、旧 attempt 拒绝与 probe 正常。
- **验证**：`python -m pytest -q tests/unit/test_cambricon_container.py` → **72 passed, 1 skipped**（Windows 隔离夹具）；`py_compile` 与 `git diff --check` 通过。跳过项仍为 `test_linux_unix_socket_handshake_authorizes_trusted_peer_uid`（真实 Linux `AF_UNIX` + `SO_PEERCRED` 握手），本机非 Linux，保持 **NOT_VERIFIED**。本次未改锚点发布路径，未重跑 `test_conversion_tasks.py`/`test_conversion_process_fencing.py`；未运行全仓 pytest、完整 Playwright 或重型/硬件测试。
- **未验与边界**：真实 MagicMind 1.14.2 SDK、固定镜像 probe/build/inspect 与 MLU370-S4 板端保持 `SDK_REAL_NOT_VERIFIED` / `HARDWARE_PENDING`；独立 runner 生产部署、Socket 权限、管理员 profile 待授权；未操作 A800、生产数据库/服务、正式素材或模型，未部署/重启服务，未改 VERSION/PR/CI workflow；四份受保护文档哈希保持匹配。
- **CI/推送**：待文档提交后正常快进推送；按最终准确 SHA 单次查询 CI，当前状态 `CI_PENDING`。

## 2026-12-30 · 寒武纪受控 runner 调用方 UID 与任务执行授权收口（转换治理批次 2 补充）

- **实现提交** `d14a30bebd9f8eba06fde90aa5d49e8e56a73dee`；基线 `7b69e324df7c92ab50aeffa390bbf63c72c8800e`；唯一分支 `feature/external-algorithm-publishing`，VERSION `42.24.615` 未改；四份受保护未跟踪文档哈希匹配；未改 TaskRepository/Scheduler/Node Agent/Supervisor/Worker 安全核心、数据库 Schema、部署门禁、外发准入、PR 状态或 CI workflow。
- **根因**：原 `validate_request` 仅在 `allowed_uids` 与 `caller_uid` 同时非空时校验，`serve_unix_socket`/CLI 可默认 `None` 跳过 UID；`_peer_uid` 读取失败转 `None` 后也被跳过；build/inspect 的 `job.json` 可选，且 `task_id`/`attempt` 仅在字段存在时核对，缺失回执、关键字段缺失或旧 attempt 可到达 Docker executor。
- **修复**：
  - `platform_core/cambricon_runner.py`：启动与请求双重强制非空 UID 白名单；CLI 缺失 `--allowed-uid` 或含非法值时向管理员报错并退出；`execute_request`/`validate_request` 使用 `SO_PEERCRED` 读写可信对端 UID，无法读取、格式/范围无效或不在白名单统一 `MAGICMIND_CALLER_REJECTED`，probe/build/inspect 均在 executor 前拒绝；probe 继续不读取/挂载任务目录但要求调用方授权。build/inspect 强制读取当前 `job.json`，核对 project/job/target/task/attempt 与终态；缺失、不可读、字段不足、错项目、错任务、旧 attempt、目录不匹配或锚点无效均在启动容器前拒绝。（该兼容分支已由后续 `f44704f94` 移除：当前 build/inspect 始终必须读取 `task_runtime/artifacts/<task>/execution-inputs/v1/attempt-<attempt>.json`，即使 `job.json` 字段齐全也不能替代 Worker 锚点。）锚点核对 schema/project/job/task/attempt/work_dir/job_dir 与请求及 profile，拒绝符号链接/越界/过期 attempt。保留既有路径越界、符号链接、输入文件、独立输出目录、镜像/SDK 身份、超时取消与制品摘要校验。
  - `platform_core/deployment/conversion_tasks.py`：新增 `write_magicmind_execution_authorization`，由 `run_conversion` 在启动转换 Worker 前通过既有 `ArtifactStore.write_execution_anchor` 发布不可变最小执行证明，绑定当前 TaskRuntime 任务的 project/task/attempt/job 与授权工作目录；为 cambricon 传递真实 `--conversion-attempt`。runner 只读核验，不读取平台 DB，未改 Task 安全核心。
  - `platform_core/cambricon_container.py`：共享执行授权 schema 与任务制品相对目录常量。
  - `tests/unit/test_cambricon_container.py`：白名单缺失/无效、无/坏对端 UID、未授权 UID（probe/build/inspect executor 不调用）、授权 probe、CLI/server 启动拒绝；build/inspect 分别覆盖无任务回执、回执不可读、缺关键字段、错项目、错任务、错误目标、旧 attempt、终态、锚点缺失/不可读/缺字段/错 schema/错身份/目录不匹配、过期 attempt、非法锚点目录及合法流程；使用真实 TaskRuntime `WorkerContext` + `run_conversion` 生成锚点并被 runner 接受；保留镜像身份、路径越界、符号链接、超时取消与制品摘要用例；完整 job 回执缺锚点的兼容用例已收紧为强制拒绝。
- **验证**：定向 `python -m pytest tests/unit/test_cambricon_container.py tests/api/test_cambricon_conversion.py tests/unit/test_conversion_process_fencing.py tests/unit/test_conversion_tasks.py tests/unit/test_sophon_quality_continuation.py tests/unit/test_remote_conversion_transport.py -q` → **140 passed, 1 skipped**（Windows 隔离替身）；`py_compile` 与 `git diff --check` 通过。唯一跳过的是 `test_linux_unix_socket_handshake_authorizes_trusted_peer_uid`（真实 Linux `AF_UNIX` + `SO_PEERCRED` 握手），本机非 Linux，保持 **NOT_VERIFIED**；Windows 替身仅覆盖 `_peer_uid` 格式/缺失/拒绝与白名单授权，不冒充真实 Linux Socket。未运行全仓 pytest、完整 Playwright 或任何重型/硬件测试。
- **未验与边界**：真实 MagicMind 1.14.2 SDK、固定镜像 probe/build/inspect 与 MLU370-S4 板端仍为 `SDK_REAL_NOT_VERIFIED` / `HARDWARE_PENDING`；独立 runner 生产部署、Socket 权限、管理员 profile 待授权；未操作 A800、生产数据库/服务、正式素材或模型，未部署/重启服务，未改数据库 Schema、任务安全核心、VERSION、PR 或 CI workflow；四份受保护文档哈希保持匹配。
- **CI/推送**：待文档提交后正常快进推送；按最终准确 SHA 单次查询 CI，当前状态 `CI_PENDING`。

## 2026-12-30 · 转换治理专项批次 2：算能人工续转与寒武纪 MagicMind 受控容器适配（同一轮交付）

- **实现提交** `bf42111a5960f61f7a2f0ff4870fcd5ed8864781`；父基线 `7612fb91a3e70c6e3f9601d2f96be5016e6cf8a3`；唯一分支 `feature/external-algorithm-publishing`，VERSION `42.24.615` 未改；四份受保护未跟踪文档哈希匹配；未改 TaskRepository/Scheduler/Node Agent/Supervisor、数据库 Schema、部署空闲门禁、外发准入、PR 状态或 CI workflow。
- **算能（有界人工确认续转）**：
  - `platform_core/deployment/sophon_numeric.py` 将 `compare_detector_outputs` 的纯数值容差失败结构化（`stage/sample_id/output_name/metric/details` 含 max_abs_error/budget/input_extent/p99，明确 `thresholds_checked=false/nms_checked=false`），保持原阈值与消息；`verify_top_samples` 绑定样本输入/输出身份。
  - 新增 `platform_core/deployment/sophon_quality.py`：不可变 `sophon-quality-exception-v1` 证据、`failure_digest`、`decision_id = sha256(project, original_job, attempt, failure_digest, checkpoint_sha256, action)`、`sophon-quality-continuation-v1` 风险确认与校验；原失败任务、指标、终态不被改写。
  - `platform_core/conversion_management_service.py`：在现有 `POST /api/v39/projects/{project_id}/deploy/jobs` 请求上增量支持 `sophon_quality_confirmation`（旧请求 identity 兼容）；仅纯数值容差、正式失败终态、同项目/源/资源/参数、正式回执绑定的有效 ONNX 检查点可确认；使用 `quality-continuations/<decision_id>.json` 锁与状态 `creating/created`，复用现有 request_id 创建锁与 by-request 回执查询，处理并发确认、响应丢失、任务已创建但决策回执未落盘、停止后再点击，均只创建一个新任务；原任务与 `quality_continuation` 引用/资格边界保留。`GET deploy job` 增量返回 `sophon_quality_continuation`（可用性/原证据/检查点/既有任务/原因与解决建议），不暴露宿主路径。
  - `deployment_worker.py`/`sophon_quality`：首批仅复用原正式回执绑定 ONNX 检查点，新任务重新执行 `model_transform`；仅当复现完全匹配的同一质量异常且本次 ONNX/MLIR/权重/样本/参考报告/SDK 文件身份完整并与当前尝试匹配时，才记录接受异常并进入 `model_deploy`/inspect 及后续独立校验；TPU IR、BModel 模拟等新异常继续独立阻断；最终以 `SOPHON_QUALITY_EXCEPTION_CANDIDATE` 保留候选与异常，不写通过、不改变正式启用/硬件验收/外发资格。`conversion_tasks.py` 结果回执携带 `quality_exception`/`quality_exception_accepted`。
  - Vue `ConversionDetailPanel.vue`（行内详情与独立详情共用）、`conversion-jobs.ts`、类型与旧前端 `static/app.js` `openDeployLog` 均提供同一后端资格/回执的风险确认弹窗、原证据/阈值未执行说明、风险勾选、幂等回执核对与已创建任务链接；保留既有 Sophon 续跑/诊断入口和深链。
  - **现场证据边界**：生产误差证据（真实任务 ID/attempt、TPU NPZ 键/ONNX 清单/MLIR/权重/样本输出）仍未在仓库/会话中提供，现场根因继续未核实；未重跑真实转换。旧任务若无结构化 `quality_exception` 不开放人工确认，需按原失败证据/回执补齐后处理。
- **寒武纪（MagicMind 受控容器适配）**：
  - 保留 `MC_MAGICMIND_PYTHON` 原生 Python 路径与现有 fixture 行为；新增管理员配置 `MC_MAGICMIND_CONTAINER_PROFILE`（`platform_core/cambricon_container.py`，`magicmind-container-profile-v1`）：固定镜像 `sha256:` 摘要、容器 Python/版本、MagicMind `1.14.2`、MLU370-S4/`mtp_372`/FP16、Unix socket runner、固定入口脚本、工作根、非 root 用户、资源限制、默认无设备/特权策略；原生与容器同时配置明确 fail-closed。
  - 新增 `platform_core/cambricon_runner.py` 受控 Unix Socket runner 参考实现：只接受 `probe/build/inspect` 固定动作；校验调用方 UID（SO_PEERCRED 能力）、profile、项目/任务/attempt、`projects/<project>/deployment/jobs/<job>/work` 授权路径、独立 `.magicmind-runner/<request_id>/` 输出目录、拒绝路径穿越/符号链接/覆盖、拒绝 probe 携带路径；容器命令固定 `--network none`、`--read-only`、`--cap-drop=ALL`、`no-new-privileges`、非 root、CPU/内存/PID/tmpfs 限制、固定镜像摘要核对、输入只读/输出独立挂载、只读固定入口脚本、无 Docker Socket/privileged/平台密钥/任意挂载；支持超时/取消/容器清理与 JSON 审计（不含凭据/宿主敏感路径）。
  - `cambricon_runtime.py`：检测/编译/反序列化统一使用 `execution_identity_digest`（固定镜像摘要+容器 Python 版本+SDK/配置+runner 协议），检测证据与实时身份不一致时拒绝并要求重检；容器产物经 runner 校验 SHA/size/回执后原子落入任务工作目录；原生路径保留原指纹；错误分类/解决动作与资源字段 `cambricon_probe/error_code/solution/execution_identity` 透传；`conversion_resource_detection.py` 将容器 profile 路径纳入环境指纹，`conversion_environment_discovery.py` 透传寒武纪 reason_code/solution。
  - Vue `ConversionEnvironmentResourceCard.vue`/`ConversionResourceEditor.vue` 与旧前端 `static/app.js` 部署资源卡片/表单共用同一检测结果，区分未登记、受控执行入口不可用、配置冲突/无效、版本不匹配、镜像身份变化、运行身份变化、离线编译可用与 `HARDWARE_PENDING` 板端待验，显示原始原因与解决动作；未新增页面或菜单，保留原资源入口/权限/选择/准入。
  - **待授权部署与现场边界**：本轮仅仓库内实现与隔离验证；未操作 A800、未安装/重启服务、未改 Socket/权限/生产环境；真实 MagicMind 1.14.2 SDK/固定镜像 probe/build/inspect 与板端证据均未取得，保持 `SDK_REAL_NOT_VERIFIED` / `HARDWARE_PENDING`。管理员后续需按已评审协议部署独立 runner、配置 profile 并授权 re-probe。
- **验证**：后端定向 **353 passed / 2 skipped**（Sophon 映射/数值/保留/补充/转换/低概率/检查点/人工续转/API 与寒武纪容器/API、转换创建幂等、Sophon remote admission、conversion environment discovery；Windows 隔离夹具）；前端 `node --test tests/frontend/conversion-governance-ui-contract.test.mjs tests/frontend/native-app-entry-contract.test.mjs` 4 passed；`vue-tsc --noEmit` 0；`npm run build:app` 通过（Vue 离线校验 137 资源）；`node --check static/app.js` 通过。证据目录 `artifacts/test-runs/20261230-conversion-governance-batch2/`。
- **CI/推送**：待本提交文档收口后正常快进推送，并按最终准确 SHA 单次查询 CI；不得引用旧 SHA 结果。

## 2026-12-30 · 转换治理专项批次 1：Sophon 输出映射与错误归类（任务 B/C 方案待审定）
- **实现提交** `d5a0c887adb4abb4d12a430fce55597b137f24f8`；父基线 `a9e2875fabf372b439f0f5ab7a3526fd882ef8cf`（转换记录弹窗 `1b9c69daa`/`a9e2875fa` 两笔本地提交保持独立未混入本专项）；唯一分支 `feature/external-algorithm-publishing`，VERSION `42.24.615` 未改；四份受保护未跟踪文档哈希匹配。
- **现场定位与边界**：现场错误 `算能 TPU IR 阶段最终输出数值证据未通过：BMODEL 最终输出缺失、歧义或别名冲突：output0`。按 `build_sophon` 调用链，TOP 参考在 `model_deploy` 前已校验通过，`model_deploy` 退出及 `inspect_sophon_model` 成功后，失败在 TPU 输出归档校验/比较（`SOPHON_TPU_IR_NUMERIC_FAILED`），不是 TOP 参考或后续 BMODEL 模拟输出；BMODEL 已生成且结构检查通过但未生成 `sophon_candidate.json`/不可续验。现场 TPU NPZ 实际键、ONNX 输出清单、Shape/dtype、编译器映射、inspect 回执/文件身份缺失，根因（缺失/多别名竞争/映射不一致）保持**未核实**，未重跑真实转换。
- **实现**：`platform_core/deployment/sophon_numeric.py` 新增结构化异常与统一映射契约 `resolve_final_output_mapping`（`bind_final_outputs` 委托）：优先可信编译器映射（schema/source/physical_id/final/representations 含 quantized/dequantized 证据）；其次精确名称与唯一 SDK 别名；单输出仅在独立结构/布局/类型/语义确认且唯一合同 Shape/dtype 候选时唯一绑定；多输出强制一对一；拒绝缺失、竞争、物理/成员复用、未授权额外输出，不以同 Shape/数组相等去重。`validate_final_output_archive` 读取 NPZ 成员头做结构/Shape/dtype/有限性校验；`compare_sophon_outputs` 区分输出归属/结构/报告证据/已比较后数值超差，并保存 `output_mappings` 证据。`deployment_worker.py` 新增 `sophon_numeric_failure` 分类：`SOPHON_OUTPUT_BINDING_FAILED`、`SOPHON_OUTPUT_STRUCTURE_FAILED`、`SOPHON_NUMERIC_EVIDENCE_FAILED`，旧数值码仅用于完成比较后的数值超差；错误消息含阶段、期望名、实际候选名与 Shape/dtype、原因、候选文件状态及正式 ONNX 检查点续转/残留 BMODEL 不可直接续验提示；TOP/TPU/BMODEL/续验路径统一分类并将映射证据写入 `split_simulation`/候选/验证回执。`sophon_checkpoint.py` 身份与正式回执续验合同未改。
- **验证**：`tests/unit/test_sophon_output_mapping.py`（精确名、独立别名、同物理多别名缺映射拒绝/可信映射去重、单输出独立确认、缺失候选详情、多输出合法/歧义/复用/碰撞、绑定后数值/证据/结构分类、worker 错误详情、BMODEL 检查点身份冲突）与既有 `test_sophon_numeric_integrity.py`、`test_sophon_artifact_retention.py`、`test_sophon_numeric_low_probability.py`、`test_sophon_supplemental.py`、`test_sophon_conversion.py`、`test_conversion_tasks.py` 定向合计 **228 passed, 2 skipped**（Windows 本地隔离夹具）；`py_compile` 通过；无真实 SDK/板端/现场材料，保持 `HARDWARE_PENDING`/根因未核实。
- **任务 B/C 待审定（未实施）**：详见 `docs/architecture/CONVERSION_GOVERNANCE_PROPOSALS_20261230.md`。任务 B 保留 `MC_MAGICMIND_PYTHON` native_python，提出管理员固定镜像摘要/容器 Python/SDK/芯片 profile + 独立最小权限受控 runner（固定 probe/build/inspect、无 Docker Socket/特權/任意挂载/平台密钥、身份绑定与审计、回滚与失败关闭），待指挥官/用户批准；任务 C 提出质量异常三策略（默认人工确认/记录异常继续/严格校验）、不可变异常与决策记录、按动作分离（继续编译/归档下载/单权重风险外发）、暂停释放 Worker/有效检查点恢复/重启等待恢复与幂等的最小状态数据合同，任何 Task 安全核心、数据库迁移或部署空闲门禁修改需单独确认。
- **待办**：本地提交尚未推送（当前网络连接 github.com:443 不稳定/失败），推送后按准确 SHA 单次查询 CI；现场 404 与 Sophon 现场产物仍缺材料。

## 2026-12-30 · 转换记录弹窗整合行内详情与按需读取
- **实现提交** `1b9c69daa9ca1edaa6c0e83278895b99970ed1b4`；基线 `163c7dae7fc2c2d7ce29242ab01429fe34fae33c`；唯一分支 `feature/external-algorithm-publishing`，VERSION `42.24.615` 未改；四份受保护文档哈希匹配且保持未跟踪。
- **范围**：`Algorithms.vue` 不再打开第二个「转换任务详情」大弹窗；`conversion_job`/`conversion_detail_tab` 解析为转换记录弹窗行内展开，缺省 `conversions` 的旧 job-only 深链按任务身份解析版本；不在当前页任务按项目和版本复核后进入链接任务区或明确拒绝。新增 `ConversionDetailPanel.vue` 从 `ConversionDetail.vue` 提取唯一详情状态/操作 Owner，独立 `conversion-detail-native` 路由继续复用；`views/ConversionHistory.vue` 重排首屏（一行算法/版本身份 + 新建转换、训练概况与导入产物折叠、目标/状态/进度/耗时资源列、行内详情、失败原因/日志/结果/按需质量与检查点、真实 0% 与未提供区分、下载证据与无证据不生成链接）；列表按可见非终态任务轮询摘要接口并复用缓存/请求去重，详情仅展开任务轮询，日志按需读取，切换/关闭/终态取消或停止并剔除迟到响应；`app/ConversionHistory.vue` 增加关闭/切 tab 回调；`workspace-store.ts` 抽离 workspace/session/store，旧 vue-catalog 构建不引入应用入口；`ConversionHardwareValidation.vue` 改从该模块导入。
- **验证**：`vue-tsc --noEmit` 0；`npm run build:app` 0（137 resources，构建身份 `1b9c69daa; local-check`，存量 >500kB chunk 警告）；`npm run build` 旧 catalog 构建 0；`native-conversion-history.spec.ts` **16 passed**（原 12 + 新增行内展开/懒日志/失败/下载/焦点/视口、状态轮询/停止/终态停轮询/读失败快照、迟到响应/越页与不匹配深链/job-only 旧深链、训练报告入口/新建转换状态恢复/列表失败重试）；`native-async-load.spec.ts` **8 passed**；`native-conversion-create-resource-evidence.spec.ts` **1 passed**；`model-browse.spec.ts --grep "summary, lazy versions"` **1 passed**；`app-shell.spec.ts --grep ...` **3 passed**；`node --test tests/frontend/vue-offline-chunks.test.mjs` **2 passed**。
- **证据与边界**：`artifacts/test-runs/deepseek-ui-night/1b9c69daa/` 含 8 张 1440×900/1366×768 截图（列表首屏、运行中展开、失败日志、终态结果）、日志与 `frontend_conversion_record_evidence.md`。浏览器证据为正式 Vue 构建 + Chrome + Playwright 模拟 HTTP；未启动新的隔离 FastAPI+SQLite 实例，真实后端 UI 读取路径待证。任务 B/C 只读核对无新现场 HAR/制品/Sophon 产物：163c7dae7 CI 快照仍为 `CI_PENDING`、现场 404 根因未核实、Sophon 保持原失败门禁与 `HARDWARE_PENDING`/未验证；未改发布链路/任务安全核心。CI 待最终文档 SHA 推送后单次查询记录。

## 2026-12-30 · Vue 异步资源加载反馈与前端构建身份
- **实现提交** `110ee41e52f2f0f1967cfef98b3f73090206aecd`；基线 `a1214fae0`；唯一分支 `feature/external-algorithm-publishing`，VERSION `42.24.615` 未改；四份受保护文档哈希未变。
- **范围**：新增 `frontend/src/app/build-identity.ts`（由 Vite 将 checkout SHA/GITHUB_SHA/build_origin 编入入口）、`async-load.ts`（`vite:preloadError`、路由/组件错误、offline-assets 构建身份与缺件判断、全局反馈）、`AsyncView.vue`/`async-view.ts`（可复用异步视图边界：加载中、组件加载失败、最多 3 次用户主动重试、刷新页面、不自动刷新/不自动重放）、`components/AsyncLoadFeedback.vue`；`Algorithms.vue` 的转换记录、新建转换、转换详情、模型交付、外部发布、训练报告及 `main.ts` 全部 32 个动态路由接入；`App.vue` 展示未由局部边界接管的 preload 全局失败。现有业务 API 错误/空数据仍由原组件展示，不混为模块加载失败。
- **验证**：`tests/native-async-load.spec.ts` 覆盖实际 Vite 构建的正常加载/API 错误/空数据、路由懒加载、JS 404、用户重试恢复、3 次上限、旧页面构建身份变化（含两构建 SHA 对比且不宣称服务器升级）、`vite:preloadError` 保留未保存算法编辑草稿且不自动刷新、缺失 JS 真实 404；**8 passed**。相关回归 `native-algorithm-operations`/`native-conversion-history`/`lazy-pages` 合计 **24 passed**；其他 Algorithms 弹窗相关 `native-model-delivery`/`native-external-publish`/`native-training-report`/`native-conversion-create-resource-evidence` 合计 **16 passed**；`tests/frontend/vue-offline-chunks.test.mjs` **2 passed**；`vue-tsc --noEmit` 与 `npm run build` 离线构建通过（CI/本地构建身份分别写入 JS 与 `offline-assets.json`）。真实 FastAPI StaticFiles 对缺失 `/app/assets/*.js` 返回 `404 application/json`，不回退 index。
- **未验证/待确认**：生产 `Algorithms-rSQXpl3C.js` 对应现场 index/offline-assets/异步 JS/响应头/nginx 映射未取得，无法确认缺失文件属于哪个构建或是否旧页面缓存；未操作生产。发布链路防断版方案（停机前同 SHA 离线制品验证、完整制品切换、有限保留上一版不可变哈希资产、失败恢复）仅建议，未改 `tools/production_upgrade.py`/Nginx/缓存/清理，调整前需确认。

## 2026-12-30 · 版本操作历史弹窗首次 Esc 用例竞态
- **修复提交** `ae8bf3ce6d4a2e2c27770fefc8d7912821f6496a`；基线 `bd44de441`；唯一分支 `feature/external-algorithm-publishing`，VERSION `42.24.615` 未改；四份保护文档哈希未变。
- **根因**：`AlgorithmCatalogOperations.vue` 弹窗空表文案在 `busy=true` 加载中即可渲染，而 `:close-on-press-escape="!busy"` 在请求未完成时按既有忙碌保护禁用 Esc。`native-algorithm-operations.spec.ts` 空历史用例仅等待「暂无版本操作记录」就发送 Esc，CI 慢请求时按键落在忙碌态，子窗按设计不关闭；本地临时延迟响应探针确认当时 loading 遮罩存在、焦点在子弹窗内、Esc 后子窗保持可见，响应完成后再单次 Esc 正常关闭且父窗可见、焦点返回触发按钮。
- **修改（仅测试）**：`frontend/tests/native-algorithm-operations.spec.ts` 新增 `expectHistoryReady`，等待 `.el-loading-mask` 消失且 `.el-dialog__headerbtn` 可见（`busy=false`/Esc 可用）后再发送一次 Esc；空历史与 403 场景补充焦点返回触发按钮断言；未改生产组件、忙碌保护、权限/错误展示或版本记录。
- **验证**：`npx --no-install vue-tsc --noEmit` 0；`npm run build:app` 0（存量 chunk 警告）；`npx --no-install playwright test tests/native-algorithm-operations.spec.ts` **3 passed**（记录/空历史/403 与外部退役）。CI 失败 trace/日志未认证不可得，仅用 job 元数据与临时延迟响应观测定位；未外推 CI 通过，最终 SHA CI 状态见后续交付记录。

## 2026-12-30 · ZIP 关闭上传弹窗保留待传文件与任务回显
- **实现提交** `a9f850a9ca151de3fb0278aa951a9e9d02814b2a`；基线 `5883d9f55`；唯一分支 `feature/external-algorithm-publishing`，VERSION `42.24.615` 未改；四份受保护文档哈希未变。
- **根因**：上轮 `e70296bdd` 的 `Materials.vue` 关闭清理同时卸载了图片与 ZIP 宿主；`ZipImport.vue` 卸载会销毁 Uppy ZIP 适配器与 `ZipImportRuntime`，`uppy-zip-adapter.js` 清空本地待传队列，导致选文件后关闭重开丢失待传文件。
- **修复**：`frontend/src/app/Materials.vue` 的 `releaseUploadRuntimeAfterClose()` 仅释放图片上传初始化宿主（`uploadMounted.images=false`），保留 ZIP 宿主原有生命周期与隐藏挂载语义；图片关闭后迟到初始化仍被丢弃，已选 ZIP 本地文件与既有任务镜像保持。
- **验证**：`frontend/tests/native-zip-import-ownership.spec.ts` 新增关闭重开回归，断言待传 `pending-dataset.zip` 关闭前 1 项、重开后仍 1 项、既有 `existing-task.zip` 行仍显示、全程无 API 写请求；`native-material-selection.spec.ts` 原图片关闭迟到挂载/重开与读取失败阻断用例继续通过。定向两 spec **15 passed**；`vue-tsc --noEmit` 0；`npm run build:app` 0（存量 chunk 警告）。证据目录 `artifacts/test-runs/deepseek-ui-night/a9f850a9c/`；未进行真实上传或传输中关闭字节续传，真实硬件/生产 `HARDWARE_PENDING`/未验证。

## 2026-12-30 · X02 硬件有效性、上传入口存储来源与 row-action 核对
- **实现提交** `66909f69a8de18a1aed0478c11fadfcd592088ef`（X02 硬件行/汇总）、`e70296bdddb45b0c37e4918d39f26f4dceeacead`（上传入口夹具与关闭后迟到挂载）；基线 `800713bb3`，唯一分支 `feature/external-algorithm-publishing`，VERSION `42.24.615` 未改；四份受保护文档哈希未变。
- **X02**：`platform_core/model_artifacts.py` 只有当前文件存在、实际字节 SHA 匹配、权威 job/manifest 存在且无身份冲突时才显示 `hardware_acceptance=VERIFIED`；文件缺失、同大小篡改、版本/身份冲突或板端证据不足退为 `NOT_VERIFIED`，历史 job/manifest 板端回执保留审计。`platform_core/conversion_management_service.py` 的转换交付质量汇总改为聚合已登记制品行，仅全部产物行均 VERIFIED 才显示硬件已验收，多产物逐行隔离。定向测试覆盖制品行+汇总的合法/篡改/缺失/恢复/冲突与同任务 RKNN+ONNX：`test_conversion_numeric_consistency.py` + `test_delivery_quality_endpoints.py` + `test_delivery_quality_read_only.py` **60 passed**；model 定向 **6 passed**、external 定向 **3 passed**；原附件/下载/外发/正式启用/诊断准入未改。
- **主 Job 163015697773**：失败根因是 `frontend/tests/native-zip-import-ownership.spec.ts` 夹具未提供现行 `/api/v61/storage-sources` 合法响应，兜底 `items:[]` 触发 `efdff290d` 后的显式保存位置阻断，故 `.uppy-Dashboard` 不挂载；补齐夹具并保留原入口/挂载断言。另修 `Materials.vue`：关闭上传弹窗且无活动上传时卸载上传宿主，避免迟到存储来源读取回填隐藏 Dashboard；活动上传保留后台继续语义。新增读取失败显式阻断、迟到初始化不回填并重新打开可挂载用例。定向 `native-zip-import-ownership.spec.ts` + `native-material-selection.spec.ts` **14 passed**；`vue-tsc --noEmit` 0；`npm run build:app` 0（静态构建 `66909f69a; local-check`，存量 chunk 警告）。
- **浏览器分片 3 row-action-menu:122**：CI Job `163015697948` 失败 `176.6 ms` 的 Playwright artifact/trace 未认证不可下载，CI 视口/分段 UNKNOWN；本机同条件首用例 `--repeat-each=3` **3 passed**（12 样本 20.7–27.6 ms，挂载 1.7–8.4 ms，无长任务，布局 0.27–1.05 ms、样式 1.67–3.39 ms），全文件 **3 passed**（首用例 23.7–27.8 ms）。未复现且不支持菜单 Owner 稳定延迟；根因未确定，未改菜单 Owner/测试/门槛，保留真实 pointerup 与两 rAF 采样语义及定位/键盘/焦点/Esc/单 Owner 断言。详见 `artifacts/test-runs/deepseek-ui-night/e70296bdd/row_action_menu_review.md`。
- **边界**：`LOCALLY_VERIFIED`；证据 `artifacts/test-runs/deepseek-ui-night/e70296bdd/`；未操作生产/A800/板端/真实转换/外发/数据库迁移/删除，真实硬件 `HARDWARE_PENDING`；推送后对最终准确 SHA 单次查询 CI，结果补记 `delivery.md`。

## 2026-12-30 · 数值验证引用、素材全选修订、X01/X02 与 X11 收口
- **实现提交** `52f9cbf76`（数值验证辅助任务历史引用）、`b810c63c5`（素材全选绑定列表修订）、`3fbda1856`（最终精度后 INT8 门禁）、`063982de0`（X01/X02 制品身份/附件/硬件/下载）。基线 `8a3e36d93`；唯一分支 `feature/external-algorithm-publishing`，VERSION `42.24.615` 未改；四份受保护文档哈希未变。
- **P0-02**：`conversion_catalog_references.py` 按 `execution_mode` 识别 `numeric_verification`，由权威项目+`conversion_job_id` 解析 `deployment`/`deploy` 父转换记录，核对项目、算法、版本、芯片及不可变请求证据/路径/摘要，历史子 payload 缺字段时由父记录补足，冲突/越界 fail-closed；不按 `nv_` 名称/终态跳过，不改旧 payload/摘要/结果。`test_conversion_catalog_crud.py` 55 passed。
- **R1 #01**：`materials.ts` 的 `/materials/ids` 传 `expected_revision` 并核对响应修订；`MaterialLibrary.vue` 列表缺修订或修订不一致阻止全选并提示刷新重选，保留页面/筛选/选择/排除核对与迟到防护。正式素材入口浏览器测试覆盖服务端 409、客户端不匹配及刷新后修订 8 重选确认；`native-material-selection.spec.ts` 8 passed，`vue-tsc` 0、`build:app` 0（存量 chunk 警告）。
- **X11**：`conversion_management_service.py` 在资源合同与版本默认精度解析后、校准/任务前按最终 precision 重新阻断算法版本 INT8，保留显式 409 与原合法 Agent/F16 路径；新测试证明省略精度+仅 int8 RKNN 能力不生成校准/任务。`test_conversion_portable_contract.py` 54 passed。
- **X01/X02**：`model_artifacts.py` 从当前 artifact+权威 job/manifest/outputs 构建 `expected_identity` 传入 `assert_delivery_quality_eligibility`；缺失/冲突/跨 A/B 证据/错版本/错 manifest/同大小篡改均关闭正式启用，SHA/身份冲突去除附件许可；合法未验证附件与原始权重保留；硬件仅采信当前制品 SHA/大小/芯片匹配的 job/manifest 可复验证据，忽略陈旧 metadata；`external_algorithm_publish.py` 下载前校验上传对象大小/SHA。普通下载/打包沿用 BusinessFileService 摘要校验，外发沿用 `_assert_upload_source_identity`。定向测试：numeric 53、model 6、external 3、API 5 passed。
- **已有项核对**：Sophon 低概率 `71738104d` 保持只读核对，重跑 72 passed/2 skipped；ZIP v19 `2e886ebf4` 重跑 15 passed，现场灰按钮仍 `FIELD_PENDING`。8a3e36d93 CI 旧快照的 `test_local_material_reclamation` 失败为同进程非主线程 `UNKNOWN_INPROCESS_CONSUMER`，本机定向 16 passed/1 skipped，与本轮改动无关，保留 fail-closed 未改该模块。
- **部署构建只读方案**：`tools/production_upgrade.py:3182` 使用 `subprocess.run(capture_output=True, timeout=1800)` 且位于停服/切换后；假进程探针确认超时丢失已发生 stdout。优先方案为停机前准备并验证同 SHA 离线制品（现有 `package_vue_offline.py`/`resolve_frontend_build_identity`），其次才是流式分阶段有界构建；改变停机/authority/安装/回滚顺序需另行确认，未改部署脚本。详见 `artifacts/test-runs/deepseek-ui-night/063982de0/upgrade_build_review.md`。
- **待独立确认方案（未实施）**：P0-03 寒武纪独立 Docker 受控执行身份、P0-04 字典/资源显式退役、P0-05 验证失败后手动发送/X19、统一最高权限边界，详见同目录 `pending_design_proposals.md`。
- **边界与证据**：未操作生产/A800/板端/真实 SDK/真实转换发布/数据库迁移/删除。`LOCALLY_VERIFIED`；最终推送后按准确 SHA 单次查询 CI，结果记证据目录 `delivery.md`；真实硬件保持 `HARDWARE_PENDING`/未验证。

## 2026-12-30 · 前端 CI/P0/上传训练向导收口与转换只读审查
- **实现提交** `c4e278575`（CI 三条失败）、`9073d6efb`（素材筛选删除修订绑定/显式选材隔离）、`efdff290d`（上传会话范围/来源选择/训练向导校验）、`241583462`（分页失败状态/上传异常分类/视频限额）；分支 `feature/external-algorithm-publishing`，VERSION `42.24.615` 与四份受保护文档哈希未改。批次改动涉及 `overview-tabs`/素材 CI 契约、`platform_core/material_batches.py` 修订过期拒绝、`TrainingMaterials.vue`、`MaterialUpload.vue`、`UploadTasks.vue`、`TrainingCreate.vue`、`TrainingCreateDialog.vue`、`TrainingTasks.vue`、`VideoTasks.vue`、`MaterialLibrary.vue` 及对应定向测试。
- **验证（LOCALLY_VERIFIED，Node v22.23.4）**：`vue-tsc --noEmit` 0；`npm run build:app` 0（仅存量 chunk 警告；构建身份不是最终 SHA 制品）。批次 1：任务进度/总览/素材 CI 定向 7 passed。批次 2：后端删除/鲁棒性 isolation 2、单元 20、API 6 passed；`native-material-selection` 3、`native-training` 定向 8 passed。批次 3：任务中心回执 1、图片上传 3、素材选材 4、训练定向 11、训练任务 3 passed。批次 4：视频切帧 7、训练选材/向导 3、素材选材 6 passed。完整回归交最终 SHA CI。
- **剩余审查项**：07/10/11/13/16/17/18/21/22/25/26 已定向修复；#12 `positiveOnly` 只读核对为默认筛选/零选择确认开关，非正负样本资格 Owner，按既有合法混选合同未收窄；#19 部分状态保留但未做跨 Owner 完整验收；现场上传灰按钮 `FIELD_PENDING`，真实网络延迟确认文案未单独取证。
- **转换只读审查**：X01 `delivery_artifact_quality_preflight` 调用 `assert_delivery_quality_eligibility(directory)` 未传 `expected_identity`，隔离复现中错误 manifest_digest/错误 version/conversion_job 行仍为 `FORMAL_ACTIVATION`；X02 `attachment_delivery_allowed` 不看 `model_sha_matches`，`hardware_verification` 仅取可变 metadata（SHA mismatch 仍附件许可、旧 hardware metadata 可标 VERIFIED），下载/外发另有上传状态/源身份门禁需独立收口；X11 显式 INT8 守卫在最终精度选择前，`algorithm_version` 省略 precision 且 RKNN 能力仅 `int8` 时 contract 解析为 int8 并进入按 live 数据集准备校准的路径。均为只读检查与临时隔离复现，未改转换/发布/Worker/安全核心。X03–X18 待专项，X15/X16/X19 未授权。
- **证据与边界**：`artifacts/test-runs/deepseek-ui-night/241583462/`（`progress.md`、`delivery.md`、`conversion_readonly_audit.md`、`index.html`）。真实硬件/生产/真实转换发布未操作，`HARDWARE_PENDING`/未验证；推送后对最终准确 SHA 单次查询 CI，结果记 `delivery.md`。

## 2026-12-30 · 三项已取证整改（Val 往返 / 选材居中 / 上传单主进度）
- **实现提交** `22c087cc12ec8f17b53c1d16cee48c5d947fad85`（`feature/external-algorithm-publishing`，VERSION `42.24.615` 未改；受保护四文档哈希未变）。改动：`frontend/src/app/TrainingCreate.vue`、`frontend/src/app/MaterialUpload.vue`、`frontend/src/app/upload-modules.d.ts`；定向测试 `frontend/tests/native-training.spec.ts`、`tests/browser/native-image-upload.spec.mjs`。未改 `static/` 源码、后端/API/权限/Store/共享样式/ZIP 导入任务区。
- **02 Val 往返（已修复）**：固定 ZIP 归一化把 `validationPercent` 写 `null`，切回随机 Test 时共享 `numberOr(null,20)` 将 `Number(null)=0` 当有效值，界面夹到 1%。Vue 创建 Owner 现按 `draftScope` 记住并持久化有效显式比例（0<p<100）；固定 ZIP 继续不写比例；切回/重开恢复显式值，缺失或非法才默认 20；独立 Test 继续清 Test 比例。新增用例覆盖默认 20/20、显式 35/15、固定 ZIP 往返、reload 同作用域、独立 Test、确认摘要与隔离捕获 `train/start` 请求 `validation_percent:35, experiment_percent:15`；既有 fixed-zip 空值请求断言通过。
- **03 选材居中（已修复）**：仅「选择训练素材」实例移除 `top="5vh"` 改 `align-center`，沿用既有宽度/最大高度/Body 独立滚动/sticky footer。新增用例在 1366×768 与 1440×900 断言上下留白差 <2px、取消/确认在视口内、无横向溢出、Body 可滚、Esc 后焦点回到触发按钮；选材 4−1→3 与只读/替换失败用例保持通过。
- **13 Uppy 单主进度（已修复）**：移除 `.uppy-StatusBar{display:none}`，仅隐藏 StatusBar 内部重复进度视觉（progress/status），保留容器、actions 与 Dashboard 挂载；服务端确认进度继续唯一主进度，传输详情走原折叠；补充 transfer ratio≥1、upload load/loadend、chunk-committed 进入「正在确认上传结果」且不回退。更新原隐藏整栏断言为保留 StatusBar 容器+隐藏重复子元素；三项图片上传定向与两项 ZIP 保护区定向通过。**边界**：Playwright `route.fetch` 暂扣响应的造场景未触发浏览器 XHR upload 完成事件，测试未单独断言「正在确认上传结果」文案，只断言阶段属于上传中/确认中；该分支由代码路径保证，需真实网络延迟场景复核。现场灰按钮仍 `FIELD_PENDING`。
- **本地验证（LOCALLY_VERIFIED，Node v22.23.4）**：`npx --no-install vue-tsc --noEmit` 0；`npm run build:app` 0（仅存量 chunk >500kB 警告，`Verified independent SPA: 135 local resources`）；`native-training.spec.ts` 9 项定向 passed；`tests/browser/native-image-upload.spec.mjs` 3 项 passed（隔离 FastAPI + SQLite + Chrome）；`tests/browser/native-zip-import.spec.mjs` 2 项 passed。未操作生产、A800、真实硬件；真实硬件/生产仍 `HARDWARE_PENDING`/未验证。
- **证据** `artifacts/test-runs/deepseek-ui-night/22c087cc1/index.html` 与 `progress.md`（含 3 项前后图、9 张新证截图、28 步接续入口）；旧 28 步真实隔离前后图沿用 `../1b402b53c/`。推送后按最终准确 SHA 单次查询 CI，状态记同证据目录交付记录。仍开放：固定 ZIP 正式用途样例、受信资源二次确认、现场上传线索、完整逐页异常/权限矩阵、当前候选 CI 与制品核验。

## 2026-12-30 · 项目指挥官独立验收与接续

- **审查对象** `1b402b53c53f0ddc0313ae8d34393d6eeded3ee4`，实现 `40f14e8f0`。审查时本地和远端同 SHA，PR #18 为 Draft，VERSION `42.24.615`。Node 24.24.0 类型检查和正式 SPA 离线构建通过。真实隔离 FastAPI + SQLite + Chrome 以 `a347a83a8` 原始制品作前图，当前本地构建作后图。两视口与 28 步索引见 `artifacts/test-runs/deepseek-ui-night/1b402b53c/index.html`，详细验证与整改卡见其 `progress.md`。
- **本地定向**：训练模拟接口 7 项及 SQLite 冻结重放 1 项通过。真实浏览器跨页选择、未搜索/503 旧行只读、冻结 10 排除 1 同请求重放、确认后父窗口 9 张均通过。三种划分入口已实测；固定 ZIP 有来源的用途预览仍待验，隔离资源未通过准入，第二次确认仅有模拟接口证据。图片/ZIP 真实隔离回归 4 项、Annotorious 草稿 API 1 项通过。三条隔离切页返回首显中位数 58/184/184 ms，切项目、503 和迟到响应已取证；原上传现场条件仍 `FIELD_PENDING`。
- **第一批待修**：固定 ZIP 切回随机 Test 使未编辑的 Val 20% 变成 1%，前后构建均复现。先核对 `TrainingCreate.vue` 分割切换与 `training-draft.js` 空值口径。选材子窗仍用 `top="5vh"`，按普通弹窗复测居中、内部滚动、Esc 和焦点。图片上传现有 CSS 隐藏整条 Uppy 状态栏，与已确认的逐页指令有差异。按整改卡顺序交既定 DeepSeek 实现会话，原 ZIP 导入任务区继续排除。
- **CI 与候选**：审查 SHA push 2 成功、1 进行中；PR 21 成功、1 进行中。前端 Run `52561955640`、远程训练 PR Run `52561966542` 在快照中为 `CI_PENDING`。基线 `a347a83a8` 原始制品与内部回执已核验，同 SHA 候选的现场条件见 A800 候选记录。当前审查 SHA 的正式离线制品、P1Z 与现场核验继续待证，真实硬件 `HARDWARE_PENDING`。

## 2026-12-30 · Vue 全站 UI/UX 精细化（样式层，逐页截图未完成）
- **实现提交** `40f14e8f0`（`feature/external-algorithm-publishing`，VERSION `42.24.615` 未改；受保护四文档哈希未变）。仅修改 `frontend/src/` 下 19 个正式入口组件；未改菜单、路由、API、字段、权限、Store、请求次数、后端、数据库、CI、锁文件、static 旧页面或 ZIP 导入任务区。
- **实际修改**：训练任务状态入口改六列等宽分段（窄屏 3×2/2×3）与进度行列对齐；训练创建四模式等宽单选、步骤状态语义与摘要右对齐；选材计数/只读旧行/沿用确认/池卡片样式；素材卡片底部状态允许换行增高；AI 审核范围两列；标注编辑器缩放分组、快捷键键帽、画布底色语义化；训练策略阶段双列与参数三列/双列/单列；AiTasks 查询栏；Labels/VideoTasks/ConversionEnvironment/ServiceNodesOverview/TrainingEnvironments/StorageManagement/Overview/QualityCentre/AiConfiguration/PlatformIntegration/MigrationCenter 的同类只读统计合并为单一浅面板细分隔；平台对接自动开关修复为 `minmax(0,1fr) auto` 并补 hover/focus-within；存储长地址允许局部换行。
- **保持不变**：居中业务弹窗、训练三步与最终核验、选材筛选/生效条件分离、冻结引用、排除、跨页确认、算法库卡片定位、图片上传 Uppy/回执/用途确认、人工标注与 AI 审核业务合同、ZIP 导入任务区、菜单/权限/快捷键/路由/API。`MaterialUpload.vue` 现行 `.is-uploading :deep(.uppy-StatusBar){display:none}` 未改动，需下一轮真实上传场景核对是否违反“不隐藏整条状态栏”要求。
- **本地验证（LOCALLY_VERIFIED）**：`npx --no-install vue-tsc --noEmit` 退出码 0；`npm run build:app` 退出码 0（仅存量 chunk >500kB 警告，`Verified independent SPA: 135 local resources`）；`frontend/tests/native-training.spec.ts` 选材两项 + linked creation + ordinary 共 5 passed；`app-shell.spec.ts` 算法三项 4 passed；`native-platform-integration.spec.ts` 两项 2 passed。未执行 P1Z、完整回归、真实隔离后端逐页验证（交 CI/后续）。
- **尚未完成 / 下一项**：逐页真实隔离后端 + Chrome 1440×900/1366×768 的整改前后截图、DOM 几何与窄屏/异常态验收未执行，全部页面视觉标 `尚未核实`；证据入口 `artifacts/test-runs/deepseek-ui-night/a347a83a8/index.html` 与 `progress.md`（本地忽略，无截图）。推送后按准确 SHA 单次查询 CI，最终状态见同证据目录交付记录。真实训练/转换/发布/硬件与生产验证仍独立授权边界，`HARDWARE_PENDING`。

## 2026-12-29 · 训练创建选材范围正确性 P0（Vue）

- **实现提交** `becabfbb891769c26982d5534307f285bf4a62f2`（`feature/external-algorithm-publishing`，VERSION `42.24.615` 未改；受保护四文档哈希未变）。根因与修改：`frontend/src/app/TrainingMaterials.vue` 原先 `filtersPending` 只比较编辑筛选与已提交筛选，`applyFilters()` 在请求成功前就覆盖目标筛选，`load()` 失败后 `listReady=false` 但 `toggle()`/批量按钮/行勾选未统一受保护；旧行仍可能被逐张/批量操作或冻结。现在独立维护 `draftFilters`（编辑中）、`loadedFilters`（最近成功加载）、`appliedFilters`（请求目标）、`listState` 与 `rowsCurrent`；仅在最近成功加载且筛选一致时允许行勾选/批量/冻结/排除，事件处理器和按钮同时 fail-closed。旧行保留只读；此前跨页逐张选择与冻结范围保留，旧行不可用时显示沿用批次/引用/冻结总数/排除数/确认数/跨页数量，并要求显式勾选确认沿用后才可确认。
- **重复冻结/替换**：冻结 request_id 按 draft/项目/角色/来源/筛选范围持久化；同来源同筛选同冻结引用重复冻结或回执重放复用原 request_id，后端回执核验一致后保留 `excluded/attempt/confirmed` 不重置（排除 1 张后重复冻结仍确认 3 张）；新范围替换旧范围显示“替换已冻结的选材范围”弹窗列明原引用/来源/冻结总数/排除数/确认数，失败或未知保留旧范围并按原请求 ID 重试，新回执身份与数量核验成功后才替换。
- **筛选与数量展示**：结果附近显示当前已生效关键词/标注状态/历史策略及数量汇总（匹配总数、冻结总数、排除数、最终确认数、多来源去重后）；`TrainingCreate.vue` 接收结果后明确显示最终确认数量；保留正式 GT、负样本资格、独立 Test 防泄漏、跨页选择、服务端 `selection-reference`/`selection-derive`/`selection-summary` 与大范围冻结引用。后端/API/Schema/Owner 未改。
- **定向验证（LOCALLY_VERIFIED）**：`frontend/tests/native-training.spec.ts` 全文件 **34 passed**（含新增改筛选未搜索、新查询失败保留旧列表、冻结 4 排除 1 重复冻结确认 3、跨页已选保留、selection-summary 收到实际 ID/子引用及创建页最终数量、替换失败保留/成功后替换）；`vue-tsc --noEmit` 通过；`npm run build:app` 通过；小规模隔离后端 `tests/api/test_training_material_freeze_replay_scope.py` **1 passed**（冻结 4 → 排除 1 派生 3、父/子回执与 membership 重放一致、同请求 ID 改变范围被拒且成员不变）。CI 仍需推送后按准确 SHA 查询；未做生产/现场人工验收。

## 2026-12-29 · P0-SOPHON-NUMERIC 低值概率 TOP 验证修复

- **实现提交** `71738104dba9a845b4fd35f8c43ee21fc3e81514`（`feature/external-algorithm-publishing`，VERSION `42.24.615` 未改；仅本专项，未改 SDK/官方容差/训练或其他芯片规则；受保护四文档哈希未变）。生产任务 `511e27eaa3434b21c55d3d75` 的 TOP 官方比较 306 张量中仅 `/model.23/Sigmoid_output_0_Sigmoid` 失败（cosine `0.9994929`、euclidean `0.968199`、SQNR `29.8968`），最终输出 `output0_Concat` 通过；失败根因是 `compare_detector_outputs()` 旧 `NEAR_ZERO = 2**-16`（FP16 最小正规值四分之一）过窄，而生产两侧 Sigmoid/类别概率最大值约 `1.958e-5 / 1.958e-5`，仍处于 FP16 次正规区间（`< 2**-14 = 6.1035e-5`），导致 `verify_top_samples()` 误判 `near_zero=False` 并抛出合并错误“失败张量未被证实为最终输出中的低值类别概率”。两侧 Sigmoid 与最终输出 `final[:,4:]` 的 shape/dtype/逐元素一致及 ONNX Sigmoid 节点拼接身份均已核对。
- **修复/数学边界**：以 IEEE-754 binary16 事实建立显式预算：最小次正规步长 `2**-24`，次正规概率范围两侧 max `< 2**-14`；近零区间最大绝对误差 `<= 4 * 2**-24 = 2**-22`（生产 `1.2713e-7`），平均绝对误差 `<= 2 * 2**-24 = 2**-23`（生产 `1.8688e-9`）；`compare_tensors()` 的 `normalized_mae` 分母 `max(mean(|reference|),1e-6)` 仅保留诊断用途，不再作为近零门限。坐标预算独立、全部置信度阈值候选增加/丢失/类别变化及 NMS 检查保留；近零区间仅当范围+最大/平均误差全部通过后置 `near_zero=True`，未通过时抛准确预算错误，不会切换到更宽松普通预算。`verify_top_samples()` 将失败原因拆分为 Sigmoid 身份、缺失张量、shape、dtype、逐元素内容、低值概率范围六类；`detector_contract()` 唯一绑定 Concat 概率输入到唯一单输出 Sigmoid 节点；`deployment_worker` `ConversionError.detail` 带具体原因。官方 `0.99,0.99`、TOP/TPU IR/独立 BModel 仿真/真实诊断图/发布门禁均未削弱或跳过。
- **本地定向验证（LOCALLY_VERIFIED，SDK_REAL_NOT_VERIFIED / A800_REAL_VALIDATION_PENDING）**：`tests/unit/test_sophon_numeric_low_probability.py` 生产 `[1,8,8400]` 数值特征、范围/预算边界、低→高、高置信漂移、类别变化、候选增失、置信度阈值、NaN/Inf/非法概率、shape/dtype/张量身份、多张量失败、5 组合成样本与真实图片门禁相关回归 **26 passed**；算能六套定向 **210 passed, 4 skipped**（含 `test_sophon_supplemental.py`、`test_sophon_numeric_integrity.py`、`test_sophon_artifact_retention.py`、`test_sophon_conversion.py`、`test_sophon_environment.py`）。未改其他芯片/精度规则；真实 SDK、生产重转及 A800/BModel 现场验收仍需授权后在 A800 正式入口完成。

## 2026-12-29 · ZIP 最终任务终态同步 P0 修复

- **实现提交** `2e886ebf407ddc1f0b530f868a37c9f832a53c7a`（`feature/external-algorithm-publishing`，VERSION `42.24.615` 未改；受保护四文档哈希未变）。根因：v19 多分片 ZIP 的 Worker `MATERIAL_IMPORT` 任务只执行 MERGE/VERIFY/SCAN，在 `AWAITING_CONFIRMATION` 停止；确认后的正式导入/取消由原 v19 job daemon 线程写业务终态，未同步 tasks.sqlite3 行，导致成功 `done` 或取消清理完成后的任务永久停在 `AWAITING_CONFIRMATION` 并触发 `ACTIVE_TASKS_BLOCK_UPGRADE`。
- **实现**：新增 `platform_core/v19_finalize_task_sync.py` 证据校验与同步层；`TaskRepository` 新增精确身份/无租约保护的 `sync_v19_material_import_outcome`、仅失败重试可用的 `rearm_v19_material_import_failed_task`、索引分页 `list_v19_finalize_awaiting_tasks`（schema 保持 8，增量索引 `idx_task_v19_finalize_awaiting(kind,status,updated_at,task_id)` 并在快速 init 检查存在）。确认成功/失败/取消、取消清理重试、隐藏历史、Content handler `running` 不再提前发布 `SUCCEEDED` 均接入；`task_worker.py` 既有 maintenance 每轮有界同步一页；`tools/reconcile_v19_finalize_tasks.py` 提供只读预览、显式 `--apply`、先备份 `tasks.sqlite3`、严格证据重检和审计 JSON。`require_idle_tasks` 未改，真实等待任务仍阻断。
- **本地定向验证（LOCALLY_VERIFIED）**：`36 passed`（v19 多分片背景/控制、新生命周期端到端、新同步单测、分类/报告语义）；`tests/unit/test_repository.py -k "schema or migrate or migration or claim_pipeline or historical"` **25 passed**；`tests/unit/test_production_upgrade.py` **34 passed, 1 skipped**；v19 任务记录/报告/样本相关 **31 passed, 1 skipped**；前端任务中心 Node **22 passed**。真实 Worker serve maintenance 恢复、工具备份预览/应用、genuine waiting/active lease/冲突证据/identity/终态保护均有隔离用例。CI 待推送后按准确 SHA 查询一次；A800/真实硬件和生产部署仍未验证（`A800_REAL_VALIDATION_PENDING`），未操作生产库/服务。
- **部署前对账命令**（仅在获授权且确认服务空闲后执行；先只读）：`python tools/reconcile_v19_finalize_tasks.py --data-dir <DATA_DIR>`；确认 `would_update` 仅含可信成功/取消任务后，由授权人员追加 `--apply --backup-dir <DATA_DIR 外的新目录>`，审计写入备份目录 `reconciliation-audit.json`。

## 需求 12～27 · 实施与验收接续

- 本次接续实现 `440e24186` 扩大正式弹窗居中覆盖。存储重扫在 1440×900 下验证视口居中，标签回执和训练高级标签通过原业务测试。回归提交 `06b2bcc70` 验证真实 ZIP 混选及任务中心三个视口。合法文件 `样本 A.ZIP` 以通用 MIME 发送，只有该文件创建会话，服务端用 `样本_A.ZIP` 记录并进入待确认，空 ZIP 本地失败，文本文件未入队。任务中心实测图片回执、ZIP 后台结果和项目隔离，1440×900、1366×768、1280×720 均无横向页面溢出。新证据同目录的 `continuation-browser.log`、`task-center-viewports.log` 和对应 Playwright 输出。第 25 项的正式 ZIP 导入任务区依然按原实现保留。
- `training-state.log` 三项通过，覆盖完成详情、运行详情 Esc 和焦点归还、SIGKILL 后服务端待核验语义。所有测试均在隔离服务执行。

- 总目标 `IN_PROGRESS`，唯一分支 `feature/external-algorithm-publishing`，VERSION `42.24.615`，使用既有 PR #18。基线 `e94056f194534f74513599741d7644eb0db017df` 仅含原四份文档。主要实现顺序为上传 `1c674694a`、转换权重与公共池导航 `b4dee8f1d`、算法卡／版本指标／退役 `61e80b114`、训练任务和顶部 `777f566ff`、确认与同名回执 `f3b7db3ac`、未训练状态补齐 `64eccb881`。浏览器导航回归 `152360a289191d26425d09d7fcf150fe79588429`。
- 逐项进度见 [路线图](PLATFORM_EVOLUTION_ROADMAP_20261121.md)，控件和视觉例外见 [主设计规范](design-system/MASTER.md)。隔离数据、浏览器对照、坐标、渲染字体、请求和测试日志在 `artifacts/test-runs/requirements-12-27/`，入口 `index.html`。候选 A GitHub 离线制品为当前对照基线，截图中的隔离测试时间与 ID 可随夹具重建变化。仅浏览器页面和真实隔离回执可作为本地证据。
- 18 组截图对照。1366×768 的查询／刷新纵坐标从 177／221 统一为 177／177。退役弹窗在 1440×900 和 1366×768 下横纵居中，Esc 只关最上层并将焦点退回诊断入口。样板实测中文 Microsoft YaHei，关键数字 Segoe UI Semibold。算法名、指标标签、资格提示、账号次级与顶部按钮的实际对比度分别为 16.03、4.76、5.28、4.76、6.35。
- 上传五组 Node 文件共 50 项通过，Chrome 已验证成功、延迟回执期间单进度、部分失败、原请求回查、普通素材提交、清洗、负样本稍后恢复、ZIP 适配器故障与重载、算法卡、Shell 和公共池普通／修饰／中键导航。用户要求 ZIP 导入任务区原样保留，现场灰按钮继续 `FIELD_PENDING`，现场采集入口见 `artifacts/test-runs/upload-zip-regression/coverage.md`。
- 转换外部权重同身份热进入 2→1，独立训练累计统计仍读取新值，page=1 迟到的请求被 page=2 取消。素材五次保留 page=2、滚动 520、筛选、选中 1，临时 503 保留 48 张及错误提示，选中权限未复核时不可继承。五个 GET 各来自注释统计、标签、存储来源、数据集目录及材料页。一次 POST 在读到材料页 revision 后核验选中成员。素材首屏和后台中位数 212／388ms，基线 181／379ms，回显探针的骨架出现 4／5，仍需核对回显时序。转换记录首屏和后台 73／194ms，基线 57／117ms，当前测量只支持请求数下降。
- 候选 A `87b2e8fe1eb927d0d23ef2000c86102230f7c217` 的 CI 成功记录由指挥官提供，本轮从 GitHub 取到原始 ZIP 并核验离线回执与 P1Z，详见 [A800 候选](A800_DEPLOYMENT_CANDIDATE_20261229.md)。启动 Git 远端读取返回 `Recv failure: Connection was reset`，上游跟踪引用仅为本地记录。最终推送与准确 SHA 的 CI 快照以证据目录最终记录为准。候选 B 需要自己对应的 CI 和制品。
- 接续优先级为补齐路线图差异和浏览器验收、上传现场证据、候选 B 准入。A800 和真实硬件保持 `NOT_VERIFIED`／`HARDWARE_PENDING`。
- 正常快进推送 `e384ea735c7d06f263a249a342403a7488bd945f` 成功。该 SHA 一次 CI 查询共 25 条，PR 2 成功、20 未结束，push 3 未结束。前端 push Run 52432030155 暂排队，P1Z 与制品未取得。该快照不可复用于后续提交。
- 后续局部实施为正式业务窗口居中 `78b304123cf0bf4e316fae95d8a7c0cf6727fd82`。涉及历史、算法生命周期、公共池和素材治理、交付、训练确认及转换对话框；现有操作、风险门禁及专业界面保留。构建及定向素材流程与项目清空入口 Chrome 用例通过。素材库单独限定探针的五轮返回有 0 次素材区骨架，首屏／后台中位 239／428ms。全页探针的 4 次加载信号无法归因到素材结果区。
- 版本指标另用真实隔离版本覆盖 0、别名去重、源值冲突、Val 缺失与独立 Test 指标，证据见 `version-metrics-verification.json`。证明当前展示合同，权限、外部网关与最终用户验收仍待各自场景。

## 2026-12-29 · 夜间候选验证、真实切页与 A800 准备

- **分支/版本/候选身份**。唯一分支 `feature/external-algorithm-publishing`，VERSION `42.24.615` 未改；四份保护文档哈希保持 F1B88032… / FD611A41… / 179C2A63… / 67A3DFC5…。本轮新增代码/测试提交：`e39e0345e`、`459ed3384`、`87b2e8fe1`；正常快进推送远端最新代码候选 SHA `87b2e8fe1eb927d0d23ef2000c86102230f7c217`（文档提交随后独立记录）。当前代码候选与历史基线 `ae12c2b34` 区分：`ae12` 仅 Remote Conversion/Portable Deployment 通过，Frontend/P1Z 当时未完成；`87b2` CI 尚在进行中，发布候选暂未冻结。
- **CI 单次查询（87b2）**。按 `87b2e8fe1eb927d0d23ef2000c86102230f7c217` 调用 `GET /actions/runs?head_sha=...&per_page=100` 一次：命中 26 条，`conclusion=null`。push 4 条：Frontend Runtime Stabilization `52348765753`（queued，https://github.com/jorsamj/aixunlianpingtai/actions/runs/52348765753 ）、ZIP Import Durable Runtime `52348766267`（in_progress，https://github.com/jorsamj/aixunlianpingtai/actions/runs/52348766267 ）、Label Normalization Contract `52348765874`（in_progress）、Local and ChangLian Login Auth `52348766071`（in_progress）；PR #18 22 条 queued/in_progress（含 Remote Conversion `52348778615`、Portable Deployment `52348778706`）。无通过结论；P1Z 结果和 `vue-catalog-preview`/`p1z-workbench`/同 SHA 前端离线回执/制品尚缺。
- **ZIP 灰按钮与图片上传**。覆盖场景与观察见 `artifacts/test-runs/upload-zip-regression/coverage.md`、`zip-readiness.json`、`zip-initialization.json`：正式入口与旧深链接、首次打开/关闭重开、选择与拖拽、移除后重选、适配器慢初始化/失败/重载恢复、合法 ZIP 第一条网络请求及分片/complete/导入确认均通过；隔离小 ZIP 成功，仍**未复现**现场灰按钮，现场按报告待补浏览器/入口/账号/文件/失败步骤。发现并修复真实缺陷 `e39e0345e`：原生 Uppy 路径一次上传连续创建两次 upload session，现复用 prefetched session，session POST 为 1 次；Node 单测 15 项通过；`native-zip-import.spec.mjs` 3 通过；`native-zip-advanced.spec.mjs` 暂停/多 ZIP 3 通过。`459ed3384` 强化 `native-image-upload.spec.mjs`（成功→再选一批→成功、独立 request_id、成功/部分失败/丢响应保持 Uppy/确认/任务中心一致）；定向 5 项通过。隔离浏览器无外网。
- **真实隔离后端切页（#14）**。脚本 `artifacts/test-runs/real-switch-perf/fixture_server.py` + `measure.mjs` 使用真实 FastAPI + 隔离 SQLite/Artifact/Task/Material/Algorithm Owner，结果 `artifacts/test-runs/real-switch-perf/measurements.json`（非生产，Windows Chrome 1440×900）。3 条路径各 5 次：算法库→训练任务→算法库：任务首屏/后台中位 50/69ms，算法返回 63/96ms，热返回无骨架帧、保留缓存内容（显示“正在更新”提示）；筛选滚动素材库→公共池→素材库：修复后返回首屏/后台中位 181/379ms，滚动 520、页码 2、筛选与选中 1 项恢复；版本→转换记录→同版本：打开中位 57/117ms，返回同版本 183ms、0 额外业务请求。**修复 `87b2e8fe1`**：素材缓存回显不再排除已有选中状态，并在缓存回显时恢复 `return_scroll`，同时选择仍须服务端修订核验、失败关闭不伪造选择；App/Materials 公共池入口保留 `return_scroll`；新增真实隔离回归 `vue-material-filter-visual.spec.mjs` 1 通过。异常：切项目只显示 B 算法无 A 残留；后台素材刷新 503 时保留 48 张缓存及错误/上次结果提示，选中项因资格核验未通过为 0；迟到 page=1 请求被新 page=2 取消（`ERR_ABORTED`），页面保留 5 条 page=2 记录无旧页覆盖。缓存回显与后台刷新**各触发一次外部权重查询**（冷开 1、热开 2）；训练结果更新后重开转换记录先显示缓存 3 次/30 轮/6 素材，一次 `training-totals` 后台请求后更新为 4 次/40 轮/8 素材（未记录项保持未记录）。
- **视觉六组前后对照**。旧 `vue-visual-polish` 中训练任务 before/after 哈希相同，已改用基线 `89884943b` 与当前 `87b2e8fe1` 真构建 + 同一真实隔离后端/Chrome 重新采集；主视口 1440×900，训练任务/版本详情/外壳补 1366×768。对照页 `artifacts/test-runs/visual-pairs/index.html`，截图 `before/`、`after/`，脚本 `capture.mjs`，`notes.json` 记录 afterCommit。六组：训练任务列表、算法版本详情、版本操作历史/外部退役诊断、素材列表/空态、左侧菜单/右上角项目账号退出、图片上传（选中/传输中/确认）与 ZIP（待传/任务状态）。训练任务轻边线/层次/列可见；版本弹窗与诊断身份层次；素材与空态按钮/字体；左侧图标与右上角项目强调在 1440/1366 无溢出、当前项目/账号/刷新/退出清楚，未再改布局/入口；图片上传传输中对比明确：修复前被“原上传请求尚未核验”替代，修复后 Dashboard 与进度保持到成功确认；ZIP ready/任务状态按钮可用。
- **A800 准备**。候选卡/预检表/部署后冒烟/失败处理见 `docs/architecture/A800_DEPLOYMENT_CANDIDATE_20261229.md`。当前结论 **尚未满足申请 A800 放行**：`87b2e8fe1` CI/同 SHA P1Z/前端离线制品/回执未齐备；现场只读预检、任务空闲、磁盘、任务库/历史库、服务/配置/备份/回退负责人均待授权现场确认。`tools/a800_replacement_check.py` 本地隔离只读结果见 `artifacts/test-runs/a800-candidate/local-isolated-replacement-check.json`：version=42.24.615 匹配，隔离 4 控制库+5 项目库 quick_check ok，writes=false，ready_for_replacement_preflight=true，但 environment_ready=false（Windows 无 NVIDIA/systemd）、production_status=PRODUCTION_NOT_VERIFIED、hardware_status=HARDWARE_PENDING，未配置迁移 DSN 时 history-migration 步骤 not ready；不冒充现场预检。未授权 A800 操作、部署、备份/回滚或上传正式制品；Sophon/寒武纪 SDK/板端保持 HARDWARE_PENDING/未运行。
- **接续**。GitHub 网络恢复时若 `87b2e8fe1` 已有结果，按该 SHA 或后续文档 SHA 只查询一次准确 CI，优先确认 Frontend/P1Z、Remote Conversion、Portable Deployment 与同 SHA 制品身份；齐备后再申请 A800 放行。ZIP 灰按钮继续现场待复现；本地隔离证据、截图和计时只存 `artifacts/`（ignored）。

## 2026-12-29 · 真实 SQLite 夹具复核与回退边界

- **真实 SQLite 小夹具（`1f1dde046`）**。按现有仓库接口 `platform_core.algorithms.save_algorithms(api.algorithms_file('p'), ...)` 落入真实 SQLite 两算法四版本（a1: v1/v2；a2: w1/w2，显式 current_version_id，真实临时 `.pt` 与归档摘要绑定），不再 monkeypatch `read_one` 造假；在夹具建立后 spy `AlgorithmSqlStore.conversion_source_version` 与 `AlgorithmSqlStore.read_one`。验证结果：`v39_resolve_conversion('p', source_id='version::a1::v2')` ready；`_resolve_deploy_source` 命中 `('a1','v2')` 且 `direct_calls==[('a1','v2'),...]`、`read_one_calls==[]`（SQLite 单版本索引实际命中，不读 `read_one`）；`version::a1::missing` 为真实缺失仍 404；`version::a1::w2`（其他算法版本）不被选中并 404；`version::a2::w2` 返回 a2/w2。另以能力缺失 fake repository 验证：仅当 repository 没有 `conversion_source_version` 时才走 `read_one` 选中算法回退；若实现提供 `conversion_source_version` 但返回 `(None,None)`，不得调用 `read_one`，保持真实缺失。因此结论：**SQLite 索引未命中不需要 `read_one` 回退**；回退仅保留给不提供单版本读取能力的仓库实现，且仍限定当前选中算法、禁止全项目 source catalogue/list 算法/model 扫描。
- **定向验证**。`python -m pytest -q tests/api/test_dynamic_conversion_catalog.py::test_version_resolve_reads_only_selected_sql_algorithm_not_project_history tests/api/test_dynamic_conversion_catalog.py::test_selected_version_read_fallback_only_when_repository_lacks_indexed_reader tests/api/test_conversion_pretrained_source_api.py::test_conversion_source_picker_reads_only_selected_or_visible_versions` → **3 passed**；两文件定向 `-k "not two_web_worker_processes_share_one_durable_sdk_scan"` → **51 passed, 1 deselected**。Windows 多进程夹具 `test_two_web_worker_processes_share_one_durable_sdk_scan` 仍单列为既有 `ModuleNotFoundError: No module named 'tests.api'`（Windows spawn），交 Linux GitHub-hosted CI 核验，不计入业务结果。
- **提交、推送与最新 SHA（2026-12-29）**。正常快进 `git push origin feature/external-algorithm-publishing` 已成功，无 force；远端分支更新至 `ae12c2b348a045af6ebe4b60b9ad8be2935f5bf2`（`89884943b` 之后 11 个提交）。推送后按准确 SHA 仅查询一次 GitHub Actions `GET /repos/jorsamj/aixunlianpingtai/actions/runs?head_sha=ae12c2b348a045af6ebe4b60b9ad8be2935f5bf2&per_page=100`：命中 29 条 workflow runs，其中 push 7 条（6 条 `in_progress`、1 条 `queued`），pull_request 22 条全部 `queued`，所有 `conclusion=null`，无 `CI_PASS`/`CI_FAIL` 结论。关键 Run：Frontend Runtime Stabilization push `52333533778`（in_progress，https://github.com/jorsamj/aixunlianpingtai/actions/runs/52333533778 ）；Remote Conversion Runtime push `52333533738`（queued，https://github.com/jorsamj/aixunlianpingtai/actions/runs/52333533738 ）；Portable Deployment push `52333533998`；External Algorithm Publish push `52333533909`；Algorithm SQL Store push `52333534432`；Remote RKNN Board Runtime Protocol push `52333533736`；Local and ChangLian Login Auth push `52333533764`。PR #18 对应 22 条 runs 均 queued。最终代码修复提交仍为 `cca0ed49b`、`15f948881`、`1f1dde046`，文档提交 `ae12c2b34`。当前状态 `CI_PENDING`（已触发未完成，不代表通过）；同 SHA 制品尚未取得，完整回归与 P1Z 待上述 Run 结束。本段若因写回文档再产生新提交，CI 快照仍只绑定 `ae12c2b34`。ZIP 灰按钮继续标现场待复现；视觉/性能本地证据保留，完整回归、P1Z 与同 SHA 制品齐备后再提交部署评估。未部署、未操作生产/真实硬件，未改 VERSION `42.24.615`、受保护四文档或任务安全核心。

## 2026-12-28 · 基线 89884943b CI 两处失败修复

- **基线 CI 失败（准确 SHA `89884943bb6b8d7708bebe0232f8852ec82ba67d`）**。GitHub Actions 查询该 SHA `status=failure` 命中 3 条：Frontend Runtime Stabilization run `52297476063`（push，P1Z job `161750337771`，失败步骤 “Capture matched Legacy and native Vue design evidence”，链接 https://github.com/jorsamj/aixunlianpingtai/actions/runs/52297476063/job/161750337771 ）；Remote Conversion Runtime run `52297475882`（push，control-plane job `161735786953`，失败步骤 “Portable creation and result commit contracts”，链接 https://github.com/jorsamj/aixunlianpingtai/actions/runs/52297475882/job/161735786953 ）及其 PR #18 对应 run `52297487674`（failure）。两条失败均早于本轮六个本地提交，旧状态 `CI_FAIL` 保留，不能改写为通过。
- **P1Z 高级筛选原功能与当前入口**。核实：旧 Vue 折叠“更多筛选”面板只承载外部分类/算法品目筛选（`category_ids`），已在 `7fd10b1dd` 被常驻主查询行的项目级 `AlgorithmCategoryPicker` 替换；当前入口是主查询行中的「算法品目」按钮与 popover 区域「选择算法品目」（多级选择、搜索、最近使用、清空、确认，`applyFilters` 更新 `category_ids`），没有恢复旧折叠触发器和 `#algorithm-advanced-filters`。P1Z 失败原因：`tests/browser/vue-algorithm-library-visual.spec.mjs` 仍定位已移除的 `.algorithm-advanced-trigger` / `#algorithm-advanced-filters`，点击等待直至 60s 超时。修复提交 `cca0ed49b` 仅将交互断言迁移到当前真实入口：仍断言 `算法品目` 按钮点击后 `aria-expanded=true`、`选择算法品目` 区域可见、截图、Esc 关闭后 `aria-expanded=false` 且面板隐藏、焦点回到触发按钮；未延长超时、未删除交互断言。验证：P1Z 三个视觉 spec（`vue-shell-visual`、`vue-algorithm-library-visual`、`vue-material-filter-visual`）共 5 项全部通过（51.7s）；既有 `tests/app-shell.spec.ts` 的 category picker 交互/选择/最近使用用例通过。产品代码与菜单/入口未改，`保持一致`。
- **远程转换指定算法直读 404**。复现：修改前运行 `python -m pytest -q tests/api/test_dynamic_conversion_catalog.py::test_version_resolve_reads_only_selected_sql_algorithm_not_project_history` 失败，`api._resolve_deploy_source('p','version::a1::v2')` 抛出 `HTTPException 404 源模型不存在`。根因：`d09fde935` 将 `ConversionManagementService._deploy_selected_algorithm_version` 改为直接调用 `store.conversion_source_version` 单版本 SQL 快路径，绕过 `store.read_one` 选中算法 seam；隔离测试只通过 monkeypatch `AlgorithmSqlStore.read_one` 提供 a1 数据，SQLite 中没有行，于是直接返回 `(None,None)` 并落到 404。修复提交 `15f948881`：保留单版本索引快路径；当单版本快路径不能证明版本时，仅对当前 `algorithm_id` 通过权威 `store.read_one` 确认版本（该宽回退已于 2026-12-29 `1f1dde046` 收口为仅仓库缺少 `conversion_source_version` 能力时启用，见顶部），不调用 `_deploy_source_models`/全量 `list_algorithms_internal`/`list_models_internal`，真正缺少算法或版本时仍返回 404。验证：上述失败用例与 `tests/api/test_conversion_pretrained_source_api.py::test_conversion_source_picker_reads_only_selected_or_visible_versions` 定向 2 项通过；两文件定向结果 51 passed、1 failed：唯一失败为既有 Windows `multiprocessing spawn` 夹具 `ModuleNotFoundError: No module named 'tests.api'`，此前已记录留 Linux GitHub-hosted CI，非本轮代码失败。真实硬件/SDK 仍未运行，`HARDWARE_PENDING`。
- **提交、推送与最新 SHA**。本轮两个独立根因修复提交：`cca0ed49b`（P1Z 视觉交互入口）、`15f948881056a715c550260e40c0e5ec495d6098`（远程转换选中算法直读）；文档与交接随后独立提交。当时尝试正常快进 `git push origin feature/external-algorithm-publishing` 失败：`Recv failure: Connection was reset`（前次为 `Failed to connect to github.com port 443`），未使用强制推送/改 TLS；该推送失败记录已于 2026-12-29 正常快进推送成功取代，远端现为 `ae12c2b348a045af6ebe4b60b9ad8be2935f5bf2`，新 SHA 的 CI 查询快照见顶部。当前修复为 `LOCALLY_VERIFIED`；`ae12c2b34` CI 查询时为排队/进行中，不能写 `CI_PASS`。
- **接续边界**。ZIP 灰按钮继续标现场待复现（原浏览器、入口、账号、文件条件）；本轮六个本地提交与视觉调整保留现有本地 before/after/性能/字体证据，按影响补验；完整回归、P1Z 与同 SHA 制品齐备后再提交部署评估。未操作生产数据库/服务/正式素材/真实硬件，未改 VERSION `42.24.615`、受保护四文档或任务安全核心。

## 2026-12-28 · 需求 #12–#21 体验修复接续

- **版本与边界**。分支 `feature/external-algorithm-publishing`；本轮开始基线 `89884943bb6b8d7708bebe0232f8852ec82ba67d` 已快进推送至远端（远端此前 `f124b642ec8a66f873eed2e21dc72b84c6a7f695`）。本轮提交：`c82a91fe7`（#21 图片上传活动宿主）、`e8b8be054`（#14 转换历史快照）、`226ae8e57`（#12/#15/#16/#17/#19 共享视觉与训练任务）、`4340e6e98`（#13 算法版本弹窗与焦点）、`bf74ca746`（#18/#20 外壳导航与项目强调）；本段与路线图/保留台账随后单独提交。VERSION 保持 `42.24.615`；未新建分支、未合并 main、未创建 Release/Tag/PR；四份受保护未跟踪文档哈希保持原值（F1B88032…、FD611A41…、179C2A63…、67A3DFC5…）。状态：代码 `LOCALLY_VERIFIED`；本轮新提交推送后按准确 SHA 查询一次 CI，之前未通过的状态保持 `CI_PENDING`；未部署、未操作生产/真实硬件。
- **#21 ZIP 与图片上传**。根因证据：`frontend/src/app/MaterialUpload.vue` 的 `unresolved=isUploadSessionUnresolved(session.value)` 在 `runUpload` 保存 `UPLOADING`+`requestIds` 后立即为真，模板 `v-if="!unresolved"` 移除 `.uppy-host`，`static/modules/uppy-image-view.js` 的 MutationObserver 随后销毁 Uppy Dashboard；上传完成后 `uppyReady=true` 但宿主为空，关闭/重开弹窗也看不到图片上传界面，用户表现为“传不上去”。修复 `c82a91fe7`：新增 `uploadBlocked=unresolved&&!uploading`，活动上传保留宿主与 Dashboard；只有上传结束仍为中断/未知时才显示原核验门禁与「核验原上传请求」，`再选一批` 仍按 `!uploadBlocked` 门控。关键文件 `frontend/src/app/MaterialUpload.vue`、回归断言 `tests/browser/native-image-upload.spec.mjs`。定向验证：`native-image-upload.spec.mjs` 4 个相关用例通过（5 图成功并保留 Dashboard、部分失败、丢响应恢复、未核验阻断）；`native-zip-import.spec.mjs` 1 通过；`native-host-lifecycle.spec.mjs` 深链接与生命周期 1 通过；`native-zip-import-ownership.spec.ts` 4 通过；`node --test` 上传运行时/会话/Uppy view/adapter 40 通过；隔离真实浏览器证据 `artifacts/test-runs/vue-visual-polish/after/upload-evidence.json`（2 张真实图片 POST `/api/projects/<id>/images` 200、request_id `upea419ef245c949c3a1d3fd80a95b2f-0001` 回执 `SUCCEEDED`、items=2、failed=0、materials total 2；小 ZIP 走 uploads/parts 受理与 complete/impact-preview/start，job `b490b6089c0c4ecd` status `done`、imported_images 2、boxes 0、最终 materials total 4）。限制：ZIP「选择后按钮灰色」在当前仓库/隔离浏览器无法复现，ZIP 复用既有 Owner 通过；现场浏览器版本、账号会话、具体文件类型与原始失败阶段仍为 `尚未核实`，后续按路线图 #21 从正式入口补现场网络记录。
- **#14 菜单切换与返回**。实现 `e8b8be054`：`workspace-read-cache.ts` 增加 `conversion-history` 快照组；`views/ConversionHistory.vue` 的历史记录与整个算法累计训练均通过 `useReadScope`/`refreshReadSnapshot` 复用匹配快照、显示上次结果并后台刷新；`app/http.ts` 对 `deploy/jobs`、`deploy/conversions` 与版本转换写操作精确失效该组；未改 KeepAlive、全站预取、超时、账号/项目切换清理和写后实时复核。既有 Algorithms/TrainingTasks/Materials 的 `showCached` 路径保留。验证：`workspace-read-cache.spec.ts` 3 通过（合并/取消、失效/失败保留、算法回显）；`native-vue-performance.spec.ts` 通过（mock 首卡 384ms、展开 363ms、6 次 API）；5 次模拟 API 往返（120ms 后端延迟）记录于 `artifacts/test-runs/vue-visual-polish/after/menu-return-performance.json`：算法热返回首显中位 81ms/后台 216ms，训练任务 106/250ms，筛选素材库 156/303ms（列表 1 个业务 GET、查询与 260px 滚动及 12 张卡片保持），版本转换记录热开 112/252ms、返回版本列表约 461ms 含对话框离场动画（列表未闪空）；循环内无重复同路径业务 GET。限制：仅为 MOCK_BROWSER 固定 120ms 延迟样本，不是生产 SLO；隔离真实后端与同项目失败/切账号/切项目/迟到响应需继续补矩阵证据（代码沿用原 403/取消/代际/失效机制）。
- **#12/#15/#16/#17/#19 共享视觉、训练任务、按钮、配色与字体**。实现 `226ae8e57`：`workspace-tokens.css` 收口 `--ui-border-hairline`、`--ui-table-hover/selected`、禁用按钮与表格边框变量，字重 token `--ui-weight-label:600`/`--ui-weight-heading:700`；`workspace-controls.css` 将表格改为轻边线、浅色表头、`tabular-nums`、选中行背景，按钮统一圆角/小尺寸/禁用/焦点，并将按钮及表单控件字体显式继承 `--ui-font`（修复按钮/输入框实际落到 Arial）；`TrainingTasks.vue` 提升任务名两行可读、进度百分比/阶段与进度条、错误摘要 title 完整原文、耗时/ETA 等宽数字，保留全部原筛选、批量、分页、操作与状态口径。证据：前后截图 `artifacts/test-runs/vue-visual-polish/before|after/`（训练任务 1440×900 正常/悬停焦点/选中/1366×768/空态、转换记录 1440×900/1366×768、算法详情与版本操作历史/退役抽屉 1440×900/1366×768）；字体记录 `after/typography-fonts.json`：原声明 `"Segoe UI", "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", system-ui, sans-serif`；Chrome CDP 实际中文标题/任务名 Microsoft YaHei（粗体）、拉丁与数字 Segoe UI（中文回退 Microsoft YaHei）；调整后 computed：正文 14/400/21、标题 22/700/28.6、表头 12/600、单元格 14/600、数字 13/400 tabular-nums、按钮 14/600、输入 14/400；未新增/替换字体资产。定向验证：`training-tasks-native.spec.ts` 状态总览/列表读写/窄屏/中文错误摘要用例通过；`app-shell` 算法/项目切换/会话复核等 18 项回归通过；未全量跑受影响所有页面视觉。
- **#13 算法版本信息弹窗**。实现 `4340e6e98`：保留 Algorithms 卡片入口和详情/版本列表 Owner；详情弹窗新增算法身份标题区、状态/版本摘要与版本记录头，版本表限制为独立滚动区域；`AlgorithmCatalogOperations.vue` 将裸 `算法名 · ID` 收敛为算法身份卡、只读说明与带最大高度的历史表/删除预检布局，保留原条件、权限、作用域、清理重试与禁用回执；`AlgorithmRetirementDiagnostics.vue` 增加算法名/算法 ID/目标版本身份区与长标识换行，继续只读诊断并禁用 `确认退役`、不提供执行入口。发现并修复真实焦点问题：布尔弹层打开时未 `rememberLayerFocus`，历史弹窗/退役抽屉关闭后焦点不回到原触发按钮；新增 `openCatalogOperations`/`openRetirement` 统一记住触发元素并沿用既有层叠焦点归还。验证：新增 `frontend/tests/native-algorithm-operations.spec.ts` 3 项通过（1366/1440 布局、表格独立滚动、Esc 只关最上层与触发焦点归还；空历史；403 权限拒绝；外部退役诊断禁用确认与焦点归还）；既有 `app-shell.spec.ts` 详情/编辑嵌套 Esc/焦点与 `native-retirement-diagnostics.spec.ts` 真实预检/冲突/缺证用例通过。截图见 before/after `algorithm-detail-*`、`algorithm-version-history-*`、`algorithm-retirement-*`。限制：真实外部来源权限与现场 1366/1440 人工目视仍待核实。
- **#18/#20 左侧菜单图标与右上角信息**。实现 `bf74ca746`：`WorkspaceNavigation.vue` 统一图标容器 28px/图标 16px、选中与悬停边框/背景、品牌标题字重；`style.css` 抬高单项目与多项目当前项目的背景/边框强调，保留版本、账号、刷新、退出和既有「更多」兼容入口位置与职责，不改菜单名称、顺序、分组、路由、折叠名称/键盘导航。证据：`after/shell-single-project-1440x900.png`、`after/shell-collapsed-1440x900.png`、`after/shell-mobile-390x844.png`、`after/shell-mobile-open-390x844.png`；`app-shell` 项目切换、会话失效/撤销项目用例通过；未发现跨页溢出，但完整现场窄屏与用户原意若指其他区域需 `尚未核实` 并确认。
- **CI 与下一步**。推送本轮提交后按准确新 SHA 只查询一次 GitHub Actions（Frontend Runtime Stabilization、P1Z、Portable Deployment 与必要业务 CI；基线 `89884943b` 首次查询见 51 条 push/PR #18 runs 排队/进行中，未通过前不写通过）。下一步优先级：（1）补 #21 现场复现证据与隔离真实后端性能；（2）新 SHA CI/P1Z/同 SHA 制品与 PR #18 head/base 核实；（3）按影响补受影响页面视觉矩阵与独立目视；（4）真实 A800/BM1688/寒武纪、正式部署与生产验收继续独立授权，板端保持 `HARDWARE_PENDING`。


- **前端回归修正**。提交 `d4a1eb47f` 的前端回归发现 Node 直接加载 TypeScript 时的模块扩展名缺失、清洗结果原图链接丢失，以及训练浏览器检查仍定位旧滚动容器。已补齐导入扩展名、恢复带原图摘要的链接并保留独立预览按钮。缩放用例检查新三步弹窗的步骤内容滚动区，保留实际溢出与底部操作可见性的断言。

- **候选推送及公共池恢复**。旧前端 Run `52281976134` 的 Chrome 交互为 367 通过、12 失败。修订 `f124b642e` 已正常快进推送，首次查询时前端 Run `52293201734` 排队，登录 Run `52293202064` 执行中。公共池批次 `642e150b7` 复用 200 张冻结边界及正式标注批量 CAS。后端定向 5 项通过，覆盖三类修订漂移及错账号、错项目、错操作回查。隔离 Chrome 验证丢响应后重载只读查询原计划。

- **整个算法累计训练**。转换记录独立读取算法统计，当前版本继承链维持原口径。成功训练按任务 ID 去重，轮次使用终态实际轮次，有效时长要求尝试计时完整，素材仅统计终态快照中已验证完整的 Train 成员并按素材 ID 去重。缺证据或超出有界读取时显示未记录。隔离 API、Chrome 和离线 SPA 已定向验证。

- **小样本性能证据**。SQLite 隔离项目 6 张素材、每页 3 张、5 次读取。公共池列表 HTTP 中位数 77.23ms，成员与总量 6.23ms，正式标注 4.95ms，训练使用 6.57ms，分类计数 5.86ms。缩略图首读 136.57ms，5 次重读中位数 31.57ms。全站筛选、进度与权限矩阵，现场性能、A800、板端及新 SHA 的完整回归继续待验。

- **Vue 正式版专项接续**。实施提交截至 `927913136`，版本为 `42.24.615`。指定转换源使用项目内索引直读，换源按需搜索和分页；版本发布状态成组读取。转换资源、字典和源选择独立更新。唯一已确认的 MagicMind MLU370-S4 / FP16 组合自动推荐，实际源模型资格仍由服务端复核。负样本池接入既有正式标注和素材删除入口，单图恢复待标注使用正式标注版本，批量移出沿用原回执。训练创建入口共用三步弹窗，旧深链接仍可进入同一表单。列表快照按账号和项目隔离，素材和任务写入仍走原服务端复核。训练策略默认允许已验证会话编辑，可用 `MC_BUSINESS_ADMIN_POLICY=allowlist` 和 `MC_TRAINING_PRESET_ADMINS` 恢复指定账号模式。

- **BM1688 证据与恢复**。现场附件显示 TPU IR 推理与 SDK 内置比较已成功，旧 Worker 追加 `--skip_validation` 后未追加 `--gen_test_input`，SDK 退出后找不到本次参考输出。官方发布脚本确认 Wheel 使用生成的 console script，并改写包内源码。当前 Worker 保持配置解释器路径，在同一环境核验源码安装或 Wheel 的三项摘要；独立模拟缺少保留能力时在编译前拒绝，模拟器接口不具备且可走既有完整 SDK 验证时沿用完整路径。TOP 归档产生后按实际大小再核验空间。原候选缺 TPU IR 参考，无法续验 BMODEL。可走原 ONNX 检查点核验路径，只有任务、尝试、源、参数、SDK 与文件摘要都匹配才跳过重导出。隔离测试覆盖保留、缺失、陈旧输出、空间不足、数值比较和恢复身份。A800 安装文件摘要与现场执行仍为 `NOT_VERIFIED`，板端为 `HARDWARE_PENDING`。

- **Vue 交互补充**。参考图已收到。品目在算法库筛选按钮下展开，支持多级多选、搜索、最近使用、清空和确认。算法负样本池主筛选自动查询，更多筛选继续显式应用。训练任务、自动标注和环境检测按可见性刷新，视频切帧百分比只显示服务端已提供的值。转换记录日期变更即时查询，清空时复位任务和导入分页。`negative_pool_api.py::listing` 的 `target_label` 是兼容字段，平台按训练选材中的正式证据判定目标标签资格。完整回归交 GitHub-hosted CI，准确状态以提交对应的 Workflow 回执为准。

- **公共池批量恢复待标注**。显式选中 1–200 张，通过公共池修订、项目会话、成员身份、正式版本与原图代际预检。服务端保留原正式标注证据后，通过 AnnotationRepository 的一次事务恢复整批。并发修改拒绝覆盖。当前标注版本、素材及成员关系可复核。网络结果未知时按原范围读取当前状态，浏览器保留原确认并且不会自动重提交。筛选范围批量操作继续使用独立的服务端冻结链路设计。

- **公共池按筛选移出**。服务端沿用原列表谓词，绑定已应用筛选、显式排除项、三个 Owner 修订、实际集合摘要、账号和限时确认凭据。每笔最多 200 张，超过上限须缩小范围。冻结计划和执行回执沿用现有成员操作证据；请求丢失后仅查询同一份回执。素材与标注 Owner 和素材删除确认链路保持一致。

- **公共池按筛选删除素材**。由素材删除 Owner 读取公共池冻结范围并生成正式预检，按原路径核对账号、确认凭据、素材和标注版本及历史引用。预检和任务发布前复核公共池修订。命中整个项目时仍需走项目名称确认，原图字节继续保留。

- **A800 候选回归修正**。`597b01641` 的 Portable Deployment 已通过。训练首开、选材、远程训练和前端 CI 的源码断言仍在 `app.py` 查找已搬走的继承标签和基准批量读取逻辑，现改为检查拆分后的入口与职责。母模型浏览器用例等待草稿资源初始化完成后再保存对照状态，原草稿一致性断言保留。部署以修正提交的完整回归和 A800 现场预检为准。

- **A800 预检覆盖现有任务库**。旧检查只枚举数据根目录里的历史任务库。现在同时检查 Worker 使用的 `task_runtime/tasks.sqlite3`。隔离用例证实，旧库健康而当前库损坏时，预检会拒绝放行并报告当前库路径。已接入既有 Portable Deployment，A800 现场运行与正式部署仍待授权和验证。

- **训练配置只读入口拆分**。`training_setup_api.py` 承接复用评测基准、继承标签两个入口和 Benchmark Snapshot 核验。两个入口仅读取指定算法，`app.py` 继续装配现有项目、数据和算法访问。对照拆分前后的 OpenAPI，路径、方法、参数、默认值、响应定义及注册顺序一致。基准复用定向在拆分前复现全项目读取，改为指定算法后通过原 HTTP 与陈旧基准用例。

- **训练报告长用例的前端验收**。`34ea2883` 的 Run `52129971795` 三个导航分片通过，完整 Chrome 交互 363 项通过、1 条报告用例触及 30 秒总时限。追踪显示关闭报告、回到原版本 URL 和显示版本详情三项在超时后约半秒完成。仅该用例的总时限调整为 45 秒，保留原断言。旧制品的 131 项应用资源、37 项目录资源回执绑定 `34ea2883`，待新提交完整回归产出候选制品。

- **小规模训练端到端验收**。纯项目公共池的正式负样本此前通过页面冻结和 HTTP 受理，随后被旧算法归属门禁拒绝。准备 Worker 现复核创建端写入的 Train 专用范围与当前公共池成员身份，无此证据或成员已移除时沿用原拒绝。隔离任务共消费 4 张素材，Train 2 张（含 1 张零框公共负样本）、Val 和独立 Test 各 1 张。通过真实 Prepare、Worker、报告接口和自动回收，Val/Test 各自读出固定测试指标，回收后原图、模型和报告仍可读取。训练进程使用测试替身，未做生产或实机训练验证。现有 Training Material Picker CI 已纳入该用例和拒绝分支。

- **前端 CI 时限**。`1d3ab6b1` 的 Run `52123011674` 三个导航分片通过，前端任务在 20 分钟时限下中止，正式入口验收因此跳过。现有前端任务时限调整为 30 分钟，保留原浏览器用例和验收步骤。待新提交的 GitHub-hosted 完整回归。

- **场景详情抽屉的关闭回归**。前端 CI `52117981317` 等待单一 `transitionend` 超时，失败快照显示抽屉已消失、焦点已回到原详情按钮。Chrome 定向模拟取消 CSS 过渡复现原断言失败。测试现核对同一关闭过渡启动并结束或取消，同时检查抽屉确实隐藏、滚动锁和宽度恢复、焦点归还与滚轮可用。

- **训练空间概览的模型读取上限**。单次项目概览最多读取 128 MiB 模型内容用于证据校验。超出限额的任务保留已观察副本字节并标记待核验，其余任务继续统计。单任务精确预检和回收沿用完整校验。隔离用例覆盖多个模型共享预算、超限后继续处理小模型，以及文件长度变化时拒绝校验。

- **受保护训练副本的空间诊断**。工作区含共享文件时，原回收预检拒绝清理，项目概览曾将同一目录内的普通副本也计为零。概览现保留已观察到的单链接普通文件字节，将其计入受保护空间，共享文件不计入可回收空间。Windows 隔离硬链接用例复现并验证，真实残留目录仍需任务 ID 和路径核对。

- **42.24.615 · 更换 Train 时复核已确认的独立 Test**。训练选材确认在写草稿前对已确认 Test 检查同一素材重叠，两边均冻结时走现有组合接口。冲突留在原弹窗，原 Train 和 Test 选择保留；同范围重试复用请求 ID。Chrome 8 项覆盖逐张与冻结的四种组合及原历史、取消与续选链路；SQLite 核验已确认 Test 引用能拒绝重叠的新 Train，Vue 类型与离线构建通过。

- **42.24.615 · Train 与独立 Test 双冻结核验**。Test 确认使用现有素材组合接口同时提交两个冻结引用；服务端检查完整成员交集，拒绝时保留原已确认选择。排除后可用同一流程完成，重复打开复用同范围回执。旧草稿仅有 Test 引用也可重新核验。Chrome 7 项、SQLite 公共池与负样本来源接口 12 项、Vue 类型及离线构建通过。已纳入既有 Training Material Picker Workflow。

- **42.24.615 · 独立 Test 选材提前拦截**。普通与冻结 Train 的成员重叠，以及服务端返回的明确历史限制、历史未知或未标注状态，在列表逐张选材阶段即禁选和显示原因；确认前复核已暂存的显式成员。冻结范围只通过现有成员接口查询候选 ID，不向浏览器展开完整 Train。Chrome 7 项、真实 SQLite API 定向 4 项、Vue 类型及离线构建通过。

- **42.24.615 · 公共负样本选择恢复**。原负样本窗口在合并成功之前就删除手选暂存，刷新后只能重新勾选。现在按已确认负样本的 ID、冻结引用及数量绑定待合并编辑，恢复新增或清空，避免过时暂存覆盖已确认范围。Chrome 先失败后通过，7 项定向通过，覆盖两次丢失合并回执、刷新后沿用原请求 ID、暂存作用域失效、取消和冻结来源合并。Vue 类型检查和 SPA 离线构建通过。

- **42.24.615 · 训练选材的慢请求与失败反馈**。Chrome 复现关闭选材后旧合并占住草稿、合并失败提示落在弹窗后。现在弹窗关闭会释放操作并取消本地读写请求；合并结果按当前弹窗及训练范围复核后才能写入草稿。合并失败在原弹窗提示，丢失回执的请求 ID 保留。Chrome 定向 11 项通过，Vue 类型和 SPA 离线核验通过。

- **42.24.615 · 训练空间诊断的有界读取**。任务目录的一次限量元数据读取同时汇总产物、工作副本、回收暂存和 Checkpoint 可见量。触及扫描上限时保留已观察字节并标记待核验，跳过完整清理预检。单个任务凭证格式错误只影响该任务。训练恢复与诊断 37 项定向通过，训练恢复既有 Workflow 已纳入诊断回归。

- **共享缓存忙时的空间诊断**。只读预览遇到已有项目缓存锁时立即返回占用提示，同一次请求仍给出任务统计。后台维护继续使用原锁等待时间。诊断和既有缓存保护共 12 项定向回归通过。

- **42.24.615 · 训练副本诊断准确性**。任务副本已不存在时从待回收任务总数中排除。共享缓存预览复用运行任务和资源占用的快照保护。保护证据读取失败时只返回缓存预览错误，任务诊断仍可读；未创建缓存的项目预览保持目录缺失。5 项诊断和 5 项原缓存保护定向通过。正式目录仍需任务 ID 和实际路径核对。

- **训练缓存发布的 Windows 路径预算**。缓存暂存目录曾包含完整快照 ID 加随机串，名称比最终目录长 38 字符，在 Windows 默认测试路径触发 `WinError 206`。发布改用较短的独占临时目录，校验后仍原子发布到原快照地址。默认临时目录下 7 项定向回归通过，覆盖真实发布、恢复、回收预览与任务保护。

- **42.24.615 · 素材库正负样本切换与训练选材**。训练改动 `331875439` 修复普通素材筛选串入公共池，以及浏览候选与冻结的历史策略不一致。素材库在现有路由上增加正、负样本一级切换，负样本内可查看公共池和全库正式确认零框记录。Chrome 定向回归、真实 SQLite 公共池双页与正式正负筛选、Vue 类型检查和 SPA 离线构建通过。隔离 TRAINING_PREPARE 和 YOLO 物化证实公共池负样本仅进入 Train 且标签文件为空。截图见 `artifacts/test-runs/codex-training-pool-final`。

- **训练副本接续核验**。隔离用例覆盖任务工作副本归档回收、失败重试、共享缓存定时清理的显式开关、Agent 已提交输入回收。生产仍需按任务 ID、实际路径和回收回执区分 `work/bundle`、项目共享缓存及节点 `input`。建议先用现有只读预检确认原因。

- **训练历史只读投影拆分**。`training_history_projection.py` 统一读取旧任务摘要与持久任务状态，应用已删除任务过滤，并汇总成功证据。`app.py` 保留调用接缝及与评测共用的创建证据缓存。26 项定向回归通过，覆盖历史读取与缓存、已归档任务、跨项目统计、报告、引导数据和旧训练任务只读行为。

- **42.24.615 · Vue 转换候选提交前复核**。Agent 候选新增和已登记资源编辑在窗口打开后过期时，旧行为会发保存请求并收到 409。Vue 现复用发现面板的候选有效性检查，失效留在编辑窗提示重新读取，备注保留且零保存请求。重读后仍按原候选头和配置版本保存。Chrome 定向 8 项通过，390×844 与 1440×900 两条过期反例复测通过，类型检查与 SPA 离线构建通过。证据见 `artifacts/test-runs/codex-vue-candidate-expiry-viewports`。

- **42.24.615 · 组合回归的后台归档竞态**。开发 Run `52055412149` 的显式转换创建收到 `MODEL_DELIVERY_VERSION_BUSY`。隔离复现确认，训练完成唤醒的自动归档持有同一版本锁时，原 HTTP 入口按合同返回 409。组合测试现在隔离并行自动归档，保留显式归档、发布、同步、转换及原断言。原失败步骤的四份定向用例 24 项通过，生产版本锁和错误语义沿用原实现。

- **42.24.615 · 旧版保存夹具返修**。开发 SHA `642274038` 的前端 CI 两条凭据隔离断言执行前失败，原因是夹具只截取了改为多行的保存函数首行。现在夹具加载完整旧版资源编辑逻辑，保留原断言。相关 Node 合同 17 项通过。`main` 候选 `b08d26c7752eccb0ed1cddcc628e7523fd0ebcf8` 已启动独立 GitHub-hosted Portable Deployment Run `52057902430`，现场放行仍待独立核验。

- **42.24.615 · 旧版转换候选过期拦截**。旧版现在在打开候选配置和提交前复核候选所属项目、读取快照及有效期。填表期间失效会保留表单并提示重新读取，浏览器不发送保存请求。合法候选仍带原候选头，编辑保留 `If-Match`，手工新增沿用原入口。旧版 Chrome 先失败后通过，共 4 项，Node 合同 12 项通过。旧版三项资源缓存键同步到 `42.25.642`，证据见 `artifacts/test-runs/codex-legacy-expiry-verified`。

- **42.24.615 · v66 远程只读发现读取拆分**。`conversion_resource_probes.py` 负责远程发现传输，`app.py` 保留原路由装配、项目授权和现有只读密钥接缝。HTTP 200、禁止跟随重定向、64 KiB 流式上限及释放连接合同沿用。v66 与路由挂载定向 9 项通过，真实远程服务和 TLS 待独立验证。

- **42.24.615 · 素材到正式标注的样本范围**。素材库已传 `sample_kind`，正式标注原先忽略它，导致单张入口的队列扩大。现在队列和回退参数保留样本分类。隔离 FastAPI/SQLite 的正样本保存返回与显式队列各 1 项通过，后者恢复两项选择及 96px 滚动；另有 2 项 Chrome 夹具覆盖跨页、数据集和标注回执。证据见 `artifacts/test-runs/codex-annotation-sample-scope-verified`。

- **42.24.615 · 素材直达链接标注范围**。Vue 原先在初始化时用快捷标签重建筛选，丢失链接中的 `confirmed_empty` 或 `partial`。现在列表与统计保留同一标注、项目及数据集范围，应用其他筛选时仍保留标注条件，可在筛选标签上单独移除。Chrome 先失败后通过，含既有跨页选择及正式标注回执返回共 3 项通过，SQLite 样本分类定向 2 项通过，类型检查和 SPA 离线核验通过。证据见 `artifacts/test-runs/codex-material-deep-link-verified`。

- **42.24.615 · Vue 训练算法选择器**。`TrainingAlgorithmPicker.vue` 管搜索、翻页、只读请求和结果展示，训练创建页继续负责算法切换和训练草稿。Chrome 先复现第 2 页误用输入框里尚未提交的关键字；现在翻页沿用已提交筛选，显式搜索从第一页读取，失败禁用旧结果并允许重新搜索。Vue 类型检查、SPA 离线核验及 Chrome 4 项定向通过。证据见 `artifacts/test-runs/codex-training-picker-verified`，CI 按提交 SHA 核对。

- **42.24.615 · main 发布预检**。候选 `b08d26c7752eccb0ed1cddcc628e7523fd0ebcf8` 的手动前端 Run `52021980029` 通过，包含 frontend、三个浏览器分片和 P1Z。同一 Run 的制品 `17941098359` 已核对 ZIP 哈希、双收据及 131＋37 项资产。隔离布局、空闲门与回滚验证 6 项通过。当前 SHA 的 Portable Deployment 证据与现场运行身份、任务空闲、写入静默、备份恢复、回滚目标和操作授权仍待核实。证据见 `artifacts/test-runs/codex-main-release-preflight/same-sha-ci-artifact.json`。

- **42.24.615 · Vue 训练创建确认窗口拆分**。`TrainingCreationConfirmation.vue` 展示核验证据并提交确认事件，训练创建页保留草稿校验、受理与待核验回执。Chrome 先复现两处失败：明确 422 被弹窗遮住，结果未知时弹窗挡住原任务核验。明确拒绝在确认窗内显示原原因，结果未知关闭确认窗并聚焦原任务核验，仅按原 task ID 查询，成功后清理旧警告。提交在途期间保持窗口，空冻结引用不显示复制。类型检查、SPA 离线核验和 Chrome 8 项定向通过，最后又复核冻结引用与 390×844 拒绝状态两项。证据见 `artifacts/test-runs/codex-training-confirmation` 和 `codex-training-confirmation-final`。

- **42.24.615 · Vue 转换环境只读发现拆分**。`ConversionEnvironmentDiscovery.vue` 持有筛选、分页、候选资格和来源重试。资源页接收编辑意图并保留 v39 资源写入职责。Chrome 复现同条件重读接纳迟到候选、并行重试丢弃第二条结果两处问题。完整重读或快照失效现在取消旧重试，独立资源重试按当前快照合并。同来源同对象共用在途状态。类型检查、SPA 离线核验和 Chrome 定向 16 项通过，其中两条新增回归先失败后通过。旧版已用读取令牌和串行重试保护这两条路径。证据见 `artifacts/test-runs/codex-conversion-discovery-panel`。

- **42.24.615 · 前端转换资源卡片拆分**。Vue 工作区现有 16 个主菜单项都直达各自 Vue 路由，根路径仍服务旧版 `static/index.html`。`ConversionEnvironmentResourceCard.vue` 承接资源卡片、证据展示和操作意图，页面保留请求、写入和状态归属；芯片精度评估按卡片结果计算。390px 下原状态标签实测仅 16.45px，摘要改为按宽度换列。Vue 类型检查、SPA 离线核验及 14 个 Chrome 定向用例通过，覆盖 390×844 摘要、桌面首屏、检测、发现来源重试、编辑及删除确认。证据在 `artifacts/test-runs/codex-conversion-resource-card-final`。全站视觉与旧入口功能等价仍待完整验收，本批仅在长期开发分支交付。

- **42.24.615 · 长期开发分支后台探测拆分**。`ConversionManagementService` 直接持有检测线程和带锁收尾，`app.py` 保留 v39 入口和依赖组装。收尾仍核对 run ID 和配置身份，过期线程读原快照，不迁移密钥、不写回已编辑或删除的资源。79 项定向回归通过，覆盖启动、失败、重复请求、编辑、删除与迟到执行。Windows 双进程夹具在 `spawn` 导入 `tests.api` 时失败，跨 Web 进程单飞由现有 Remote Conversion Runtime CI 复核。本批仅送长期开发分支验证。

- **42.24.615 · 后台探测批次校验**。main 合并提交 fc1caa590 的文件与 c69c2d28a 一致，后者前端及 P1Z 已通过，制品 17924672635 已生成。合并后隔离复现了旧线程延迟启动的问题。资源已改配置或开始新检测时，旧回调曾使用新配置运行并写回可用。现在以原 run_id 和配置身份核对，取得探针锁后再读一次，过期收尾只读原快照并返回。两种反例均验证零探针、资源 bytes/mtime 和密钥库不变，有效新检测仍可执行。相关后端 78 项通过，1 条 Windows 多进程夹具留 CI。正式部署以含本修复的候选及同 SHA 制品、现场预检和用户审批为准。布局性拆分留待部署验收后。

- **42.24.615 · 旧版入口缓存 CI 返修**。00b7067ac 的 Run 51974467753 三个 Chrome 分片通过，前端单测七处失败，原因是 app.js 缓存键为 42.25.641，styles.css 和 main.mjs 仍为 42.25.639。三个入口统一为 42.25.641，产品版本保留 42.24.615。原失败和相关清洗、导入、转换合同共 59 项通过。旧 Run 的 P1Z 和制品收据仍待新 SHA 核对。

- **42.24.615 · 转换插件就绪、历史状态和 U3 迁移预检**。v41 插件读模型迁出 app.py，142 处 FastAPI 绑定一致。RKNN 复用版本与逐芯片精度证据，MagicMind 复用固定策略证据，有缺口时目录保留资源配置计数并提示待核验。Vue 历史显示板端待验证与实际任务阶段，状态筛选保留 API 原值。旧版新增寒武纪目标和环境不可用筛选，用仍待适配的华为通用占位模板验证原字典合同。U3 只读预检拒绝超出工具支持的 PG Schema 版本、迁移校验和不符及缺失负样本池表。后端 114 通过，1 项 Windows 多进程夹具留 CI。旧版 Node 24 通过，Vue Chrome 三个相关场景及旧版真实目录 CRUD 通过，两套前端构建通过。证据在 artifacts/test-runs/codex-conversion-closure。真实 SDK、板端及 PostgreSQL 切换保持待验。

- **42.24.615 · 部署资源读取拆分与旧凭据写入边界**。内置 Ultralytics/Paddle 摘要、已知快照、后台刷新策略和缓存元数据迁入 `platform_core/deployment/resource_listing.py`。142 处 FastAPI 绑定比对一致。v39 资源列表、检测状态和转换预览、v41 插件列表直接读取资源快照，对旧凭据仅返回掩码，显式检测保留带写锁的迁移。隔离 HTTP 证明四种 GET 和预览均不改文件 bytes/mtime、不写 Secret、不请求远程服务，显式 POST 才迁移并使用原凭据发起检测。后端 131 项通过，Windows 多进程夹具交现有 CI，旧版前端 5 项通过。生产、真实 SDK、板端及 PostgreSQL 切换验收仍待独立验证。

- **42.24.615 · 转换合同、详情交互与 U3 预检**。以 `8cd0468e4` 为基线。U3 预检纳入已登记且缺库的项目，项目扫描不完整时阻断回退准备报告。7 项定向验证使用小型 SQLite 和隔离 PG 就绪夹具，未运行真实库迁移。寒武纪 ONNX 预览、提交与 Worker 复用固定图合同，多类别输出、错误任务类型在入队前拒绝，合法单类预览及独立加载夹具保留。源合同解析迁入 `platform_core/deployment/conversion_contract.py`，原 53 个直接路由装饰器、93 处 Router 挂载和性能阶段等价。转换详情标签支持方向键与 Home/End，Tab 可进入面板，板端待验证用等待色，进度只展示一次百分比。转换合同与路由定向 47 通过，ONNX 准入复测 43 通过，训练/素材定向 11 通过，Chrome 3 通过，两套前端构建通过。验收证据在 `artifacts/test-runs/codex-platform-followup`。先以真实 PG 隔离环境验证重复迁移、增量对账与回退门，再单独评估 Picker 切换，SQLite 仍是唯一写入 Owner。真实 MagicMind 和板端验收仍待完成，发布冻结记录见下方。

- **42.24.615 · 寒武纪 MLU370-S4 平台首版**。首版策略为正式算法版本 YOLO11s 单类普通 Detect、640×640、batch 1、FP32 输入输出、FP16 编译，板卡 `mlu370-s4` 与编译架构 `mtp_372` 分开。Linux x86_64 运维可用环境变量 `MC_MAGICMIND_PYTHON` 登记 MagicMind 1.14.2 的绝对解释器路径。应用侧无 SDK 旁路，按原方式在厂商芯片字典登记寒武纪和 MLU370-S4，再新增本机资源并显式检测。探针沿用已拆模块，Web 复用 v39 配置/预览/提交及 v66 发现，进程复用原 `MODEL_CONVERSION`，同主机资源共用串行队列。编译前核验冻结来源与类别、ONNX BASIC 派生和 CPU 输出，产物经另进程独立加载并核对 I/O 与 SHA。项目内归档下载可用，自动外发及正式激活保持关闭。隔离 SDK 夹具只验证平台链路，真实 SDK/板卡、现场资源预算和执行授权仍待独立验收。当前发版冻结 SHA 仍为已通过 CI 的 `18b46d50bad4aff54dad2ecbbf17aa4bb26c8797`。

  - 本地验收证据在 `artifacts/test-runs/codex-mlu370-s4-platform`。最后一轮定向 API/历史 38 通过、1 跳过，旧版 Node 25 通过，Chrome 6 通过。浏览器覆盖 390×844 的资源配置和创建确认到离线产物入口，编译与独立加载使用隔离 SDK 夹具。现有 RKNN、Ascend、Sophon 与受控归档已跑相关回归。现场需要重新验证真实 Linux SDK 编译、独立加载、MLU370-S4 正向推理和模型精度，才能改变交付状态。

- **42.24.615 · 独立发版候选与探针拆分**。发版冻结 `18b46d50bad4aff54dad2ecbbf17aa4bb26c8797`，含两条前端返修和双前端制品身份核验。两条原失败及首屏按钮回归 Chrome 3 通过，完整前端构建成功。该 SHA 触发的 Frontend Runtime Stabilization `51927446208`（含三个浏览器分片和 P1Z）、Local and ChangLian Login Auth `51927446185`、Portable Deployment `51927446125` 全部成功。前端产物 `17905215493` 的 ZIP 哈希、两份收据的来源 SHA、131+37 项资源的路径、大小与哈希已核对，见 `artifacts/test-runs/codex-conversion-probes/release-fix/same-sha-ci-artifact.json`。正式升级按冻结 SHA 与现场审批执行。

- **拆分批次**。远程 `45fb1430b`、Agent `9c6728d39` 和本机 `8c429ee19` 的探针统一放到 `platform_core/conversion_resource_probes.py`，`app.py` 保留原函数注入边界并移除本机 v41 历史重定义。原 app 路由注册和探针分支已比对，保留配置、权限、SDK/心跳时效、单飞和写锁合同。后端 101 个定向用例通过，额外小夹具覆盖全部七条本机分支。拆分独立按新 SHA 送 CI，正式部署仍使用上面的发版冻结 SHA。真实 SDK、硬件与生产待现场核验。

- **42.24.615 · 双前端制品身份预检**。远端发布候选保持 `0a5c915cc1ec2e0a6590bfffd3ba4fccebcbaca5`。本轮准确 SHA 的 28 条 push 运行中，26 条成功，Frontend Runtime Stabilization `51917698762` 与 ZIP Import Durable Runtime `51917699036` 仍运行。Portable Deployment `51917698747` 的 Linux、Windows 与 API 均通过，前端总回归的同 SHA 制品在查询时尚未生成。并行修复本地发布预检误报：分别解析两份收据的 `sha`/`checkout_sha`，冲突报告 invalid，旧收据缺来源报告 unknown；目录构建也由 Git 写出实际 checkout SHA。三个稳定反例先失败，修后身份与隔离回滚 7 通过，前端离线合同 2 通过，目录 CLI 小夹具证明本地绑定、错误 CI SHA 拒绝及正确 CI SHA 接受。此批独立留在本地，等远端候选 CI 和制品结果，未替换候选。发版稳定后，`app.py` 首批迁移转换资源探测职责，保留原 v39/v41 路由、注入接缝、v41 对本机 RKNN 的兼容分派与现有探测单飞/时效合同。

- **42.24.615 · 转换资格、窄屏训练确认与发布预检**。相对 `c936d764c`，`2531fdea2` 让发现、检测、目录、创建预览和提交使用同一份 RKNN 逐芯片证据。工具精度与逐芯片精度求交集，空值和冲突拒绝派生能力，合法的大小写和前后空格归一；Agent 保留独立 ONNX 与健康芯片。转换定向 219 通过，1 条 Windows 本地 spawn 因 `tests.api` 导入失败交现有 CI，自动转换及训练受理定向另 4 通过。**`198984f1c`** 明确资源列表刷新与只读发现，390×844 创建摘要可独立滚动，操作栏固定在摘要下方。**`4bc5a535f`** 修正旧 Run 51912422697 的测试竞态，首个删除确认晚于测试切换 accept 状态；现在分别等到实际确认、取消/接受并等菜单退出和焦点归还，保留一次 Escape、严格写入次数和迟到回执。真实 Chrome 定向 10 通过，旧版合同 4 通过，离线布局和隔离回滚预检 6 通过。截图在 `artifacts/test-runs/codex-conversion-ux/final-chrome/`，旧 CI trace 在 `artifacts/test-runs/ci-51912422697/`。最终发布以本提交 SHA 的现有 CI 与同 SHA 制品为准；现场断网安装、真实 SDK/板端和正式部署待独立验证。发版稳定后，再按既有转换 Service/依赖接口迁移 `app.py` 中的资源检测职责。

- **42.24.615 · 旧版行菜单真实输入采样**。基线 `eeb9b586f` 的 Run 51909172332 分片 3 首轮合成点击测得 145.5ms，Chrome trace 的首个输入标记至 click 分发约 119.6ms，click 处理约 4.9ms。改用真实指针释放的浏览器时间戳计到第二帧，保留事件排队、菜单挂载诊断、100ms 门槛、四档视口和 1200 条 CI 夹具。未改菜单运行时。Node 位置合同 1 项通过，真实 Chrome 24 条隔离夹具 3 项通过，四档首开 26.9/29.9/30.0/26.2ms。CI 原始 trace 和本地日志见 `artifacts/test-runs/codex-eeb9b586-row-menu/`，规模结果待新 SHA 的 GitHub-hosted CI。

- **42.24.615 · 标注返回参数类型补修**。Run 51875231181 在 `App.vue` 的 `annotation_return` 命中 TS2322。只有从有效标注队列返回时才附带该参数，普通返回省略该字段。完整 `npm --prefix frontend run build`（含 `vue-tsc`）通过，37+131 项离线资源核验通过。真实隔离标注保存返回与质量中心下钻返回各 1 项 Chrome 通过，证据见 `artifacts/test-runs/codex-1d23f3b1-build/`。上一 Run 在浏览器用例之前终止，P1Z 和同 SHA 交付制品待新 Run。

- **42.24.615 · 离线交付与 V4 样板补验（基线 `26ed4ee57`）**。离线包将旧版静态、登录、Vue SPA 与目录构建一起放到服务使用的 `app/static`，修正服务工作目录。两个前端收据的文件和哈希须匹配，带 SHA 的收据必须匹配候选。缺运行文件校验失败，构建会拒绝缺入口、缺制品、SHA 不符和损坏资源。离线包 17 项通过，1 项因 Windows 默认 PATH 缺 POSIX sh 跳过，随后用 Git sh 完成语法检查。隔离回滚 1 项通过。轮子夹具与现有解释器验证包目录和 HTTP 路径，真实断网安装、依赖闭包和 systemd 仍未验证。
- **V4 三组连续路径补验**。真实隔离 FastAPI/SQLite 与 Chrome 复现标注写入更新目录修订后返回勾选丢失。返回时仅对同账号同项目的原显式队列重新读取服务端成员和当前修订，核对通过后恢复。真实 POST 1 次，另一条 POST 是只读范围摘要，恢复两张勾选和滚动 96px。另两条 Chrome 用接口夹具验证混合状态任务列表到三步创建、一次提交、打开同任务报告后返回，以及总览到质量中心筛选、素材详情、关闭再返回并恢复滚动和批次。三个样例截图已核对。证据见 `artifacts/test-runs/codex-offline-layout/`。全站 UI、真实训练/转换/硬件、发布 CI 与现场验收保持待验证。

- **42.24.615 算法弹窗滚动锁返修**。基线 `0fde7099a` 的 Run 51864215325 三个浏览器分片通过，含 1502 条训练墙和两档真实缩放。唯一失败是算法库快速重开详情、关闭上层编辑、再关闭详情后仍锁定背景，P1Z 因上游失败跳过。新增弹窗 `closed` 回调，复用应用壳的延迟清理与可见弹层检查。受控去除最终离场动画在原实现复现滚动锁残留，修后验证正常动效、无结束事件、滚轮恢复、底层焦点与场景抽屉，共 4 个 Chrome 定向用例通过。证据见 `artifacts/test-runs/codex-0fde7099-modal-lock/`。同 SHA CI、P1Z 与部署仍需分别核实。

- **42.24.615 · Codex 接手四项返修（基线 `f0cec1f0d`）**：Run 51829124420 的旧失败由具体断言接续。RKNN 目录与创建前合同要求 SDK 版本，Agent 池按有版本的逐节点证据核验芯片精度；发现、Vue、旧版资源卡同步，缺版本拒绝派生组合。工具检测仍可独立通过。后端定向 49 passed、旧版合同 4 passed。训练墙短屏收起筛选区占高，保留正常文档流分页；实际 Chrome 125%/150% 和嵌套报告顺序通过。删除菜单先让焦点回到任务详情，再发起原确认流程；4 条迟到回执通过。场景抽屉测试等待重开动效实际结束，再验证最后一次离场动效、焦点和滚动恢复。Chrome 定向共 14 passed，证据见 `artifacts/test-runs/codex-f0cec1f0-followup/`。本地状态 LOCALLY_VERIFIED，1502 条训练墙、P1Z 和最终同 SHA CI 制品待 GitHub-hosted CI。生产与真实 SDK/板端未操作。

- **42.24.615 A–G联合返修（`d1e376668`,`2be32edcf`,`6e1e143ac`,`0d9b407b0`,`d7e627aa3`,`fb1bbfec0`；docs 提交后最终HEAD以交付回执为准）— 本地定向 LOCALLY_VERIFIED / CI_PENDING**：从 `8ba93b2f5` 接续，与版本 42.24.615、菜单、Workflow、Agent 安全核心、DB schema 不变；本轮未动 Agent 探测周期/协议。**A 一次 Esc 真因**：`TrainingTasks.vue` 详情在报告打开时被 Element Plus FocusTrap 暂停；同文档 hash 跳尾页同时清 task+report，detail 先被移除留下 `focusLayer.paused=true`，重开复用该实例导致 `onKeydown/onFocusIn/useEscapeKeydown` 早退。隔离 persistent Chrome 小夹具（真实125%/150%缩放）三对照 `3 passed15.6s`（直达/正常关闭通过、历史失败，日志 `artifacts/test-runs/20261226-r6-tmp-wall-history-controls.log`），修后 `3 passed15.6s`；`TrainingTasks.vue` 仅在 empty→non-empty task 时递增 `detailInstance` 让新开详情用全新 dialog（报告叠层键不变），正式回归 `training-tasks-native.spec.ts` + 检查焦点/锁/URL；`training-tasks-native` 全文件修后 20→24 passed 1.0m；wall scale 只补焦点/锁断言不本地跑1500+。**B/C**：真实临时 SQLite ServiceNodeRepository+FastAPI TestClient 复现 Agent RKNN matrix→合法 If-Match 切 local 后继承旧逐芯片矩阵、候选头PUT200；根因 update changed 未清 `chip_capabilities` 等旧 observation，检测器/合并回填旧字段；C `_age_seconds/_age/正式检测` max(0)把未来当0且 naive(now_iso 本地)按UTC误判。修复按 `OBSERVATION_FIELDS` 清全量 observation（保留配置/密钥引用/纯备注合法证据、单芯片兼容/健康ONNX），检测前剥旧 observation 且替换而非叠加，旧持久化/迟到探针不重用；统一 UTC(naive按host-local)+拒绝负年龄、无自创宽限。B红例与C固定时钟例转绿；指令52条转换合同 **52 passed**，unit resource detection **6 passed**；全四转换文件 **159 passed + 1 local spawn harness failure**（子进程 `ModuleNotFoundError: tests.api`，单跑亦发生在app代码前，记录为环境边界非产品回归）；覆盖正反、TTL/时区/缺字段/非法/未来/健康兄弟、候选POST/PUT 409零写与合法一次写。**D**：`ConversionEnvironment.vue` 将 `runnable` 仅 detection→改为按服务端 matrix/single-chip/agent 字段的 `capabilityAssessment`（无组合则“工具检测通过，芯片精度待核验”+缺证据原因+下一步），移除旧“实际可运行”；操作/能力前置、详情折入 details，九项统计单行紧凑；修前 1440×900 首卡559–1013/按钮910；修后 1440 首卡463–724/按钮635–671；1280 修前首卡640–1138/按钮991；修后首卡462–785/检测读取652–688，无横溢。原 `review-8ba…layout/resources-*.png` 为前，后 `artifacts/test-runs/20261226-r6-d/{before,after}-{1440x900,1280x720}.png`+measure logs；同源旧 static `deployResourceState/Pill/card/toast` 补 RkNN 资格门。检测UI文件 **5 passed9.7s**，detection+discovery+editor **8 passed24.8s**，旧 static `conversion-card-evidence` node:test **4 passed** + node --check。**E**：`TrainingTasks.vue deleteTask` 以发起时 project/task/detailEpoch/detailInstance/request token 校验迟到回执；迟到成功仍刷新权威列表但只关原 identity 同代详情，晚开同ID不误关；回执仅归 `lifecycleTaskId` 原任务，token 才清 busy；409/503回甲仍按原身份显示不重发。正式 `late deletion` 4条（取消确认0写、切乙保留乙URL/详情/列表、同ID重开、409/503）**4 passed11.5s**；`training-tasks-native` 全 **24 passed1.0m**（日志 `artifacts/test-runs/20261226-r6-e-training-tasks-native-full.log`）。**F**：`EvaluationSampleReview.vue` 接 el-dialog `:before-close=requestClose(done)` 复用 dirty/baseline，仅 dirty 时在真实关闭前 confirm；Esc+右上角取消保同一实例/文本/焦点/锁，确认仅关复核层；保留遮罩不可关/busy/UNKNOWN/不自动保存及路由。`native-training-report.spec.ts` 长旅程加 dirty Esc/header dismiss/accept/reopen空baseline/POST0/Focus 断言，全报告文件 **9 passed27.3s**。**G**：`NativeTrainingReport.vue` 结果行去同义“记录为失败 · 失败”→真实“失败”，异义完成原因仍显示；FAILED overview 增安全失败摘要（`result.error/completion_message` 经既有 `browseError` 去URL/路径/密钥、去同文；无则“未记录失败原因”）及实际下一步按钮（现有 selectPane 训练过程/训练溯源），保留报告已记录与训练失败两事实、原始技术详情可达；缺失指标紧凑、0仍为0。修前概览面板181–439h258、修后181–545h364（新增失败摘要/下一步）；缺失值strong 33→20px；`report-overview-failure-1440x900.png`/long；报告文件覆盖失败有/无原因/异义/成功/部分/无报告/读失败/零/长错误 **9 passed27.3s**。独立 `vision_glance` 两次超时未目视，D/G 截图仍 **VISUAL_NOT_VERIFIED** 交 Codex；真实SDK/硬件/PG/Picker/生产部署未验；1500+训练墙未本机跑待新 SHA CI；本行不含最终 push/CI（见会话回执，不追加追写文档）。
- **42.24.615 CI返修第五轮（`7a2442038`,`332b9dd2a`,`2f6064534`,`4af866ec9`）**：从 `a7ab91b7` 接续，a7ab 的三条目标 Vue 用例已不在 Run 51765099970 失败名单；本轮仅处理其 frontend 两条失败与训练墙新增 Escape 断言，源码范围为 app-shell 测试同步、`ScenarioValidation.vue`/`App.vue` 的既有滚动锁清理、`training-wall-scale.spec.mjs`；产品版本仍 42.24.615，Workflow/VERSION/缓存键/其它历史队列未改。① `app-shell.spec.ts:1128`：Run 51765099970 frontend job 于 1231 行 reduced-motion poll 期望 `1e-05s` 实际收到 **`0.2s`** 超时；trace 显示 `emulateMedia(reduce)` 104844.939、点击 104858.956，104928 快照已无 `dialog-fade-enter-active`（reduced 下 open 瞬时完成），但 105249→110143 的所有 poll 都回读上一轮 normal motion 的 `0.2s`：`.01ms` reduced 动画未保证派发 `animationstart`，`reverse().find` 退回旧事件。`7a2442038` 保留普通 0.2s enter /0.14s leave 断言，reduce 后在打开前用新的 MutationObserver 观测实际 `.algorithm-detail-dialog` 的 overlay/el-overlay-dialog/el-dialog 进入态，断言 `matchMedia(...reduce)` 为 true 且 computed animationDuration 均为 `1e-05s`，不再读 `__v4LayerEvents`；嵌套编辑器/Escape 只关顶层/焦点归还/body 解锁断言保留。Chrome 单 worker定向 **1 passed 9.4s**（`artifacts/test-runs/20261225-r5-appshell-fixed2.log`）。② `native-scenario-detail.spec.ts:35`：Run 51765099970 frontend job 第 122 行 `expect.poll(body.el-popup-parent--hidden).toBe(false)` 5s 超时；trace 显示 Escape(507885)→leave 中 Enter(507923，38ms)→最终 Escape(508295)→drawer 508668 hidden、508678 focused，但 body hidden class 508684→513594 始终 true，最终快照 3 个 overlay 全 `display:none`。锁定版 Element Plus `useLockscreen` 的延迟 cleanup(200ms) 与共享实例状态 `withoutHiddenClass/cleaned` 在快速重开时被记成“不自持 class”，之后 final cleanup 成 no-op；原 App `releaseStaleModalLock` 只在 overlay animation/transitionend 后一次性 240ms 检查，CI 最终关闭没有覆盖到。诊断：临时不注册 App 两个 end-event 监听，本地精确复现同第 122 行失败；`332b9dd2a` 将 App 已有“无可见 overlay 才 remove hidden/width”抽到 `frontend/src/app/modal-lock.ts` helper（App 仍用），`ScenarioValidation.vue` 在 el-drawer **最终 `@closed`**（detailId 空 guard）延迟 240ms（晚于 EP 200ms cleanup，避免抢占后旧 cleanup 反清重开抽屉）调用同一 helper，onBeforeUnmount 清 timer；未关 lock-scroll、未改 node_modules、不改测试手清 class。抽屉用例追加并断言：leave 中重开不等待（reopenDuringLeave 保留）、重开后 body 锁 true、最终 drawer/overlay hidden、body 锁 false/width ''、原 scrollY 恢复、trigger 焦点、本轮 transitionend 事件、解锁后真实滚轮可滚并恢复位置，写 `scenario-drawer-lock-lifecycle.json`。本地 Chrome 单 worker：修后 **1 passed 8.1s**（最终提交构建复跑 **1 passed 8.4s**；`4af866ec9` 让 wheel 按当前最大滚动位选方向并记录 scrollY368→248、原位置 restored）；禁用 App end-event 监听时修前同条件 failed 122 行、修后 **1 passed 8.0s**（证明最终关闭兜底独立生效）；既有 app-shell 算法嵌套弹窗锁/body 宽度回归 **1 passed 6.9s**（既有 L1194–1221 覆盖嵌套保留与最终 width 清理）。③ `tests/browser/training-wall-scale.spec.mjs`: `2f6064534` 仅修 a7ab 新增的 Escape 断言——a7ab Run 51765099970 shard-3 job `160029191135` 在第 173 行 `expect(legacyDialog).toBeHidden()` 失败；trace 证明原目标已修：125% 时 rows=1/details=1、before-scroll 10ms、after-scroll 17ms、heading legacy-only-scale 与历史提示可见，Escape 在 414014.861 时 overlay 仍 `dialog-fade-enter-active dialog-fade-enter-to`（点击只过约52ms），5s 后 dialog 仍 visible 且 URL 仍 task=legacy-only-scale；现按状态 poll overlay 无 `dialog-fade-enter-active` 且 activeElement 位于当前任务详情 dialog 内，再按 Escape，并断言 dialog hidden、hash query 无 task、cursor 仍 `prefix+'.1500'`（保持分页）；不动 1500+ 数据/尺寸/缩放/报告/超时、不加固定 sleep。临时单行 1024px 小夹具（非规模）**1 passed 4.5s**：READY_BEFORE activeElement 是内层 `.el-dialog`、overlay 仍 enter-active；ready 后 class 清与焦点在内；Escape 后 cursor 保留。`vue-tsc --noEmit` exit0；`npm run build` 两套前端成功；本机未跑 1500+ 规模用例，仍待新 SHA GitHub-hosted CI 的 frontend、browser-navigation(3)、P1Z 与同 SHA `vue-catalog-preview-<sha>` 收据。本地构建收据在此轮提交前仍记 a7ab，推送前将按最终提交重建核对；正式部署未执行；长期 V4/P0-3/Agent/SDK/硬件/PG 边界保持、未销账。
- **42.24.615 CI返修第四轮（`e10d0e74d`,`a14887ef8`,`8bcc0ca15`）**：纯测试合同/定位同步，产品业务源码、VERSION 42.24.615、缓存键、Workflow 均未改。①任务A/B `frontend/tests/training-tasks-native.spec.ts`：`TrainingTasks.vue` 的 `rowPhase()`/`phaseLabels` 证实 CANCEL_REQUESTED+进度100 的同任务行实际显示「已请求取消」与「100% · 正在停止」、不是已完成；把状态/进度限定到同一任务行，B 用已有 `checkbox('one')`（可访问名「选择训练任务 one」）锁唯一行后点详情，390×844 不恢复任务 ID 列；保留 limit=20/reader_view=true/query=train/cursor=next/父子任务/原日志/外项目详情拒绝/只读请求、跨页选择/部分成功/全部拒绝/重试成功/UNKNOWN待核验/刷新回执/详情暂停停止禁用/五次写入。Chrome 定向 **2 passed 8.1s**（LOCALLY_VERIFIED）。②任务C `frontend/tests/native-training-report.spec.ts`：CI trace 显示 i2 复核 GET 在 526420.789 已 200、frame-b 断言 526448 通过、526451.859 才按 Escape，随后 toBeHidden 5s 失败；根因是换样按样本身份 key 重建 `EvaluationSampleReview`，新实例 `onMounted` 的 `read()` 置 busy=true 使 Element Plus `:close-on-press-escape="!busy"` 为 false（测试抢跑，非产品缺陷）；临时给 i2 回执读取加 400ms 延迟确定性重现同失败，修为先等新弹窗「复核说明」textbox 可编辑且 activeElement 在 `.evaluation-review-dialog` 内，再发原 Escape；**1 passed 18.2s**（诊断延迟版 21.0s）；原 Escape→隐藏→i2 焦点恢复、FP筛选/URL/报告滚动/任务来源/冻结Test 及同用例内换样、草稿/保存中保护与迟到回执断言全数保留（LOCALLY_VERIFIED）。③任务D `tests/browser/training-wall-scale.spec.mjs`：run 51755885706 shard-3 artifact 17836563079 trace（`artifacts/test-runs/ci-51755885706/trace-wall/`，SnapshotRenderer 还原 `zoom125.html`）确认 125% 时 innerWidth=1024、URL cursor=…1500、本页2条共1502，「旧流程报告」历史行及行内「详情」按钮存在；narrowTable 正常隐藏任务ID列，`legacy-only-scale` 仅存在于「更多任务操作：legacy-only-scale」aria-label/title，原 `hasText` 与 `textContent` 查询为0→`training-wall-scroll-target-missing`，不是数据丢失；现按该稳定可访问身份唯一锁定同一历史行+断言可见名「旧流程报告」，在同一个「详情」按钮上 evaluate `scrollIntoView`，并实际打开详情断言 heading `legacy-only-scale` 与「历史任务来自旧版任务摘要」；保留 1500+真实隔离SQLite/API、每页≤20、分页/前进后退/搜索/真实报告/既有宽度/125%/150%/末页入口断言；**node --check 通过，本机未跑规模用例，CI_PENDING**。本地两套前端 `static/vue-app/offline-assets.json` 记录 checkout_sha=`9102ec9ea4d64019d62a00172fec76f38e1c6025`、提交后 16:31 本地构建（`D:\lab` 本机工作区），本轮定向 Chrome 真实路径为 `playwright.config.ts` 的 `channel:'chrome'`；通过截图与日志存 `artifacts/test-runs/20261225-r4-shadow/`（`ab-screens/`、`c-screens/`、`task-ab.log`、`task-c.log`），CI 失败截图/三份vue trace/训练墙 trace 存 `artifacts/test-runs/ci-51755885706/`；截图已保存、模型无图像输入故未独立目视。待新 SHA 推送后按准确 SHA 查询一次现有 GitHub-hosted CI 的 frontend、browser-navigation(1/2/3)、P1Z；正式部署未执行；P0-3、Agent核心、真实SDK/硬件、PG/Picker 与长期 V4 队列保持原边界不销账。
- **42.24.615 CI返修第三轮（`c29ce07e8`,`6c4f503e0`）**：`native-ai-task-actions.spec.ts`删除旧全局`.app-page-actions`计算，保留tabs下划线/边框断言，新增在`getByRole('region',{name:'AI 标注任务'})`内按link名“新建任务”可见+`toHaveCSS('text-decoration-line','none')`，原v60取消/重试与POST断言保留；Chrome定向 **1 passed6.0s**。新run51746903130 shard3 artifact17834260963（尺寸21292069, sha256 f3eff…）trace：总60s超时；最后成功zoom125 screenshot，首个无after调用`legacyDetail.scrollIntoViewIfNeeded`，start439865.877→After Hooks490014约50.148s；此前Bring to front/DPR/innerWidth/上一页可见均完成，故非后台rAF结论。轨迹内最后tasks200仍返回wall-0000+legacy-only-scale两行，说明业务数据仍在；缺浏览器侧等待原因。最小修复：保留bringToFront，将定位改原生DOM `scrollIntoView`并经页面记录`[training-wall-scope]` before-scroll rows/detail计数与after耗时，保留`toBeInViewport({ratio:1})`/上一页可见/1500+条/分页/搜索/历史详情/缩放断言，不改超时；不本机跑规模用例，交GitHub-hosted CI验证。版本保持42.24.615。
- **42.24.615 CI返修第二轮（`98cdab4e6`,`4c7ede895`,`e7e2a16ac`）**：`static/index.html` main.mjs入口缓存键由42.25.638同步为42.25.639，与app.js/styles.css同键；保留五测试同键/数字格式/顺序及前轮清洗上传断言，Node七文件 **42 passed**。`experience-r2-storage.spec.mjs`73–74按b09fd1112 owning-region合同改查`getByRole('region',{name:'素材存储'})`内“新增存储源/刷新存储源”，不再查已移除全局app-page-actions；整条四步重扫真实隔离Chrome **1 passed7.9s**，安全默认值/提交断言保持。`training-wall-scale.spec.mjs` run51738893123 browser-navigation(3) trace（artifact17830852708, digest sha256:9395dfda…）：总60s超时；最后完成动作view对zoom125 screenshot，最后卡住命令line152 `legacyDetail.scrollIntoViewIfNeeded()`无after；末次网络GET tasks cursor…1500返回200，无新请求/清理步骤；创建`chrome://settings/appearance`新tab后原page后台，其他仓库zoom测试均bringToFront后检查；只加`await page.bringToFront()`于setDefaultZoom/devicePixelRatio后，保留1500+/跨页/搜索/历史详情/超时原断言，按指令规模用例交GitHub-hosted CI，本机不跑。未修改生产业务/版本42.24.615。待新SHA CI。
- **42.24.615 CI返修·缓存键与逐芯片夹具（`9582b54fa`,`3c7bf9e67`）**：CI在bb0ae上五条失败定位：`Remote Cleaning Runtime`两份contract的`clean-task-view.test.mjs`与`Remote Material Import`两份contract的`plain-upload-request-id.test.mjs`均因app.js缓存键从42.25.638回退到42.24.615违反单调断言（重跑两条Node文件 **16 passed**）；`Remote Conversion Runtime`真实Chrome两例的RKNN Agent夹具只有多芯片+全局精度、catalog模板缺implemented/facts；`Remote Training Runtime`rockchip auto-convert歧义夹具只给supported_chips未给逐chip矩阵。`9582b54fa`仅将本轮实际变更的`styles.css`/`app.js`改未使用键`42.25.639`（>42.25.638；VERSION/展示保持42.24.615，main.mjs与UI_BUILD_VERSION不改）。`3c7bf9e67`按正式接口：两例RKNN资源补detection available/时间与`chip_capabilities`（rk3568 fp16/int8、rk3576仅fp16），测试专用catalog补templates implemented:true及匹配资源的`chip_capabilities[chip].resources`可转换facts；resolve mock按matrix逐chip精确precision（无证据int8禁用），保留INT8冻结校准/实际POST断言和两chip可转。训练auto-convert歧义夹具显式给RK3568/RK3576逐chip fp16（supported_chips仍含RK3588但无证据→不列），原零创建/错误列两排除3588保留；新增多芯片无矩阵无ready/零创建负例。定向：Node **16 passed**，Chrome两例 **2 passed11.9s**（`artifacts/test-runs/ci-repair-model-conversion`），training 3 passed0.92s。提交后重新构建两套前端并推新SHA；结果以接续回执。产品版本仍42.24.615，正式部署未执行。
- **发布候选42.24.615 · 四返修（`475625dcf`,`10213dd46`,`33248851f`,`49505084b`,`393abac75`）**：①`475625dcf` 真实SQLite+FastAPI先红21中18败；`_rknn_supported_chips`统一仅str/list、trim lower、去重排序与malformed标志，discovery/app共用；多芯片多精度无矩阵各空格/大小写/逆序/重复/混合无效统一not_checked、反查0、v39 POST409 bytes+mtime不变（secret set/save0）、app missing；坏数字23/字符串/对象/null/坏成员好坏换序→healthy RKNN v66/formal available/ready、坏节点ONNX仍列、v66 failures有node_report_invalid缺口。红转绿：item1 7 passed、item2 14 passed；discovery+portable **114 passed13.60s**。②`10213dd46` Vue/旧static拒绝`local_runtime`两配置错同源重复增长；按重试请求范围整组替换（source-only含全部来源组，指定资源/节点保持窄），semantic去重；恢复候选只看主列表+恢复列表差集不重复报已恢复；旧static同步重建组内行；真实旧页发现subline全局隐藏使scope/notice不可见，新增仅这两个data属性的最小CSS可见规则。Vue edge **3 passed6.8s**，旧实时index3 **3 passed9.9s**，frontend discovery/legacy/edge全 **5 passed16.5s**。③`33248851f` Node编辑弹窗在刷新GET挂起时打开，随后403/仅乙返回，弹窗保留但invalid alert+保存disabled、PATCH0、迟到无回执；入口/响应后按权威列表和当前选择校验，普通500保留可保存，合法编辑PATCH恰1；native-service-nodes **8 passed19.6s**，rotation/service-nodes兼容 **5 passed9.2s**，build。④`49505084b` `VERSION.txt=42.24.615`、`static/index.html` ai-review-immersive.css cache `?v=42.24.615`、a800 EXPECTED_VERSION与单测同步；UI_BUILD_VERSION `42.25.0-dev`保持。`393abac75`仅将本轮确实变更的旧static `app.js`/`styles.css`引用缓存key由42.25.638改为42.24.615；`main.mjs`及UI_BUILD_VERSION不改。a800单测 **12 passed29.65s**。原部署依据为现有Git工作树升级/前端构建工具（`tools/production_upgrade.py`、`a800_replacement_check.py`、vue-catalog/vue-app offline receipts），无上次现场具体参数记录；不执行部署/dry-run/生产。本候选四项已实现本地隔离验证；真实部署/生产/真实SDK/硬件/PG/完整CI未验；未push。
- **第168轮后独立验收增量·Round178最终定向组合**：后端 error_contract+discovery+portable_contract+deploy_secrets+dynamic_catalog+rknn_runtime+material_sample_kind_filters+negative_pool_source_contract **158 passed21.74s**；Vue Chrome native-conversion-discovery/retry-edge/legacy scraped-function/native-service-nodes/service-nodes/native-node-rotation-corrupt/material-library **15 passed32.7s**（`artifacts/test-runs/post168-round178-combined`）；真实旧 static/index 高级功能入口 retry2 **2 passed7.8s**（`post168-round178-legacy-real`）。均为相关分片定向，未跑全仓/完整Chrome/PG；上述P0-3/独立视觉/真实环境仍待。
- **第168轮后接回 V4 #20–21（`4bc8e6209`，SQLite API LOCAL；生产无改动）**：原`dce55def4`/`cf2473aad`保留。新增真实小集合合同：两项目、两个数据集，通过对公上传/真实annotation写入构造正式positive2、default formal negative2+dataset_b formal negative1、AI needs_review、annotated但box_count0草稿、未标注；`sample_kind`+`dataset_id`请求分页/ ids/annotation-counts验证：default positive总2、负总2；切换负→正→负总/成员不串；逐页size1合计IDs==ids集合且跨页total一致；dataset_b仅各自1，不连带default；第二项目只含自身负；AI候选/未标注/无框不入正式正负；`annotation-counts`分类总与成员匹配。新文件用例+原互斥共 **4 passed4.89s**，既有负样本池源合同 **10 passed6.00s**。仅SQLite API定向，真实前端条件切换/默认入口/独立视觉、PG/Picker与完整分页未签收，#20–21仍PARTIAL。
- **第168轮后独立验收增量·P0-1 Agent实际环境身份（`3fb1d3b9e`，LOCALLY_VERIFIED隔离SQLite+FastAPI）**：真实ServiceNodeRepository create/heartbeat/update/list_public注入discovery/management。先红3例：连接模式改local旧RKNN/ONNX候选仍可用并可POST；改`rknn_toolkit2.python_executable`或`runtime.python_executable`身份不变；同内容心跳使ONNX candidate_id变。修复connection_mode非agent跳过（缺失按历史agent兼容）；RKNN环境指纹用rknn.python_executable或旧runtime.python_path，ONNX用runtime.python_executable或旧python_path；实际解释器变化只影响对应工具链，旧头409零写/新头200，响应不含路径；无显式checked_at时心跳只供在线/TTL，候选identity observation时间用显式checked_at（缺则空），同内容心跳candidate_id稳定、旧头仍可保存。定向 **3 passed1.56s**，discovery+portable **85 passed8.10s**。未真Agent/SDK/长TTL。
- **第168轮后独立验收增量·P0-2 RKNN矩阵声明/键统一（`219ef444e`，LOCALLY_VERIFIED）**：先红6例（8参数最终）：显式`chip_capabilities={}`/null/非dict/entry precisions None/规范化冲突被discovery回退全局精度或app不一致；`' RK3568 '`键发现not_checked/app检测ready。新增`_rknn_chip_matrix`：字段存在即声明（None/坏形=空证据不回退）；键strip+lower；规范化同键不同精度冲突→清空该chip；discovery与app共用；缺字段单芯片旧汇总兼容保留。补强`dfd1dddf0`使每参数真实走v66 discover→不可选候选→v39 POST：全部409且deploy文件bytes/mtime不变（零写）。8 passed0.66s；discovery+portable **93 passed7.89s**。其他工具/旧readiness/真实SDK未验。
- **第168轮后独立验收增量·P1-1连续来源重试（`7fec971fd`，Vue/旧static真实Chrome LOCAL）**：先由独立审计复现三红：初始整文件损坏无ID，重试同失败同时命中scoped/sourceWide重复→Vue按钮1→2→3恢复后2；旧static只改replacement[0]导致摘要3仅一行；resource级A重试返回resource_file invalid_snapshot无ID时source不相等→保留旧错误漏真实文件错。现source group把resources/resource_file视为同快照，sourceWide克隆范围，semantic key(source-group,rid,nid,code,message)去重但保留不同错误，旧static重建全部replacement行。新增Vue多场景真实接口隔离 **2 passed**（总4 passed14.1s）；新增真实static/index经高级功能菜单进入模型转换环境的旧版测试，mock discover回放连续失败/空数组恢复及invalid_snapshot双项，**2 passed7.77s**。只读请求计数1初始+3重试=4/4，写0，截图`post168-p1-retry-continuous/vue-empty.png`、`post168-p1-retry-invalid/vue-alias-*.png`、`post168-p1-retry-real-legacy/legacy-empty.png`、`legacy-alias-*.png`。未全站视觉/多worker。
- **第168轮后独立验收增量·P1-2 V4 #31刷新缺失/403旧选择（`3b4effead`，Chrome定向LOCAL）**：先红2例：选甲连接成功刷新只含乙仍选甲/回执/按钮可点；A测试在途刷新丢A仍显示甲。修复load成功按权威items对账→选中ID消失清actionNode/actionResult/一次性token；普通500保留快照与选择，401/403清列表、选择、回执/token；connectivity仅在原node仍被选中且仍在权威列表时写成功/失败回执，旋转请求仍保留rotationPending UNKNOWN但目标失效不写UI回执，删除成功提示保留；verifyRotation也按列表对账。native-service-nodes **5 passed14.3s**（含原3）；rotation-corrupt+service-nodes兼容 **5 passed8.6s**。未真节点写请求/轮换删除执行/视觉。
- **第168轮后独立验收增量·P0-3可信RKNN逐芯片精度最小技术方案（仅方案，NOT_IMPLEMENTED待审批）**：不改变现有Agent核心、不运行真实SDK、不猜精度。v1候选证据仅由新`rknn_toolkit2.precision_probe`可选字段提供：必须绑定实际SDK精确version、实际解释器/环境指纹、明确listed chips（限定现有RK3566/RK3568/RK3576/RK3588/RK3588S）、每chip非空显式precision列表（fp16/int8），来源必须是对应版本SDK能力表/真实隔离构建校验记录的可审核引用（不能从config成功、supported_chips或版本字符串推断）。缺字段/旧上报/未知版本/未知芯片/冲突或格式坏→保持not_checked/precision_not_reported、不可选。`checked_at`使用独立显式探测时间并受现有7天TTL，普通心跳不改探测时间；解释器/环境/SDK版本变→环境指纹/candidate变，旧头409。兼容旧Agent：不迁移、不fallback global精度；升级node_agent+重启产生新证据前保持禁选，手工资源显式矩阵/原正式检测规则随统一helper。资源预算：复用启动时现有受限探针子进程/超时，不随心跳启动进程；v1仅启动一次，周期重探须另批（建议只读单飞、>=6h、每轮最多1子进程、总超时/内存/日志上限、不阻塞心跳，需衡量SDK导入的CPU/GPU/日志副作用）。风险：SDK能力声明与真实可执行可能不同、版本漂移、伪报/污染、探测拖延；缓解为双重版本×环境绑定、allowlist provenance、TTL、失败关闭、不含原始路径，不自动建任务。使用影响：自动Agent RKNN候选在升级前维持不可选；其它手工/ONNX/历史已检不受影响。**可暂缓**：当前fail-closed安全，批准前不作为阻塞其他独立项；审批点含协议字段/SDK版本允许表/真实SDK探针运行时/资源预算/周期策略。

## 2026-12-24 · 增量授权《转换环境全端能力发现与跨页面UIUX整改》批次1（42.24.614）

- **Round163组合回归**：backend error_contract+discovery+portable_contract+deploy_secrets+dynamic_catalog+rknn_runtime **133 passed10.13s**；Chrome legacy retry DOM/material tabs/create evidence/discovery/environment detection/resource editor/service nodes **12 passed35.9s**（`artifacts/test-runs/post148-round163-combined`）；legacy VM **6 passed**+nodecheck。定向隔离非全量CI；P0-3审批、其它V4/真实环境仍未完成。
- **第148轮后接续·真正空重试结果（`5b31a6f45`，Round162）**：上轮settled只看replacement/items，导致原来源失败后合法空响应(failures=[],items=[])也被当“未返回对象”永久保留。现settled包括emptyOutcome；真正空响应移除当前failure并恢复对应scope/提示“来源重试成功，此来源没有可展示候选。”；仅存在无关无ID failure时仍保留原失败。Vue/旧static新增Chrome mock：文件级失败→无关无ID失败(保留原)→下一请求真实空响应(failures/items both empty)→失败列表移除、scope read、主候选/恢复候选保持、notice成功无候选。双端 **2 passed12.2s**（`post148-true-empty-retry2`），build/nodecheck。仅我mock测试顺序曾把旧static断言插太早被修正，产品语义一致；未做真实旧static/index页面。
- **第148轮后接续·无关无ID失败不冒充来源级（`4496691f2`，Round160）**：检查发现来源级归并过宽——同源无ID的`resource_candidate_invalid`（如坏非对象行）被误认为涵盖当前失败。Vue/旧static改sourceWide只限定义整源code；settled=replacement或result.items。若重试响应只有无关无ID行（无同对象/整源failure、无items），保留原失败/scope/旧重试DOM，display `来源重试未返回当前对象结果；原失败保留，请重新读取并核验。`，不误报“成功无候选”，再点击仍携带原resource_id=still-bad。Vue/旧static新增Chrome反例：文件级失败状态→返回resource_candidate_invalid无ID→原文件失败/影响整个来源/scope unavailable/恢复A/主计数保持，新failure文本不显示。调试中发现mock分支曾误直接return plain object未route.fulfill导致挂起，已修mock并用discoverCalls/unrelatedResponses确认响应到达；不是产品缺陷。双端Chrome **2 passed11.8s**（`post148-unrelated-failure-green4`），build/nodecheck。未完整旧static/index E2E。
- **第148轮后接续·远端live失败scope一致（`9f595ac15`，Round158）**：发现provider异常后`live_attempted=True`令scope.live_remote仍read。先红在现有显式live远程测试断言成功read/异常unavailable/不完整unavailable；修复新增live_failed，仅实际调用远程元数据且异常或不完整→scope unavailable，未尝试no_target、未勾选not_requested保持，缓存候选保留。discovery全量 **40 passed2.11s**。UI remote_runtime→live_remote映射已有（上轮）；无新字段。真实远程/TLS未验。
- **第148轮后接续·本地失败scope一致性（`7a7adcadf`，Round157）**：后端discover在`host_runtime_unreadable`/`configured_python_metadata_unreadable`已记failure但scope.local_runtime/configured_python仍read。先红unit：mock host/python raising，要求对应scope unavailable/items0；修复新增host_failed/configured_python_failed仅实际请求且异常时置unavailable，其他源与containers已有语义保持。Vue/旧static retry scope传播从单键扩展为来源键集合：local_runtime同时更新local/configured_python/configured_containers，仍不覆盖非相关源。discovery全量 **40 passed2.10s**，Vue/旧static Chrome **2 passed12.1s**（`post148-scope-local-and-resources`），build/nodecheck。未补本地失败scope的Chrome专项 mock（后端/函数覆盖+既有资源scope Chrome回归）。
- **第148轮后接续·整来源失败后scope同步（`0ac8b3d65`，Chrome双端LOCALLY_VERIFIED）**：P1-5续修：Vue/旧static此前retry只合并failure/recovered而未更新scope，响应resources_snapshot=unavailable后仍显示“资源快照已读取”。现按failure.source映射只回填对应scope（resources/resource_file→resources_snapshot、remote_runtime→live_remote、agent/agent_registry→agent_registry、local_runtime→local_runtime），其它范围保持原状态，不重置主query/计数/恢复。Vue先红（stale已读不变），修后“资源快照读取失败 · Agent注册表已读取 · 当前宿主已读取”可见；旧static新增data-discovery-scope同步重绘并Chrome断言。Vue **1 passed11.2s**（`post148-source-scope-sync2`），旧static真实Chrome DOM **1 passed11.2s**（组合`post148-source-scope-sync`，首次Vue仅在辅助断言的未请求期望写错后纠正；核心失败断言保留并通过），nodecheck/build。
- **Round154组合回归**：在ONNX环境候选补测后复跑discovery+portable_contract **81 passed7.44s**，HEAD893086332干净、VERSION42.24.614。无新增生产代码/新功能；定向非全量，P0-3审批与其余V4队列仍未完成。
- **第148轮后接续·ONNX环境候选补测（`c4ba08b5e`，Round153）**：P0-1环境身份合同已有RKNN例，本轮补同节点effective `conversion+conversion.rknn`、`mode=agent kind=onnx` 候选：环境A→B后旧ONNX候选POST409、原文件bytes不变，新环境候选ID/环境变化后200新增1条kind onnx。直接验证原样加入的ONNX identity/observation environment_id绑定；定向1 passed0.82s，无生产改动。
- **Round151服务节点回归**：`native-service-nodes.spec.ts` **3 passed7.8s**（含点击选中/忙时拒切/切节点清旧回执/Tab），旧VM **6 passed**，后端`test_service_node_api.py`+`test_service_nodes.py` **12 passed1.39s**。无新生产代码；#31仍未完整签审。
- **第148轮后接续·V4 #31鼠标选择与切节点旧回执（`f85932be2`，Chrome LOCALLY_VERIFIED）**：先红（A节点连接测试回执成功后切B）；另发现旧`selectByPointer`的`target.closest('[tabindex]')`包含当前article自身，所有普通子元素点击均return，先前“点击选中”实际未验证到。现仅排除非当前卡片的interactive后代→标题普通点击可选中；ServiceNodesOverview改`chooseActionNode`在actionBusy时拒绝卡片切换（与el-select disabled一致）；watch仅在切到另一非空节点清actionResult，保留删除完成`actionNode=''`时的成功回执。新Chrome用例A连接测试held在途：点B卡不改选中/combobox disabled；释放后A回执可见；点B标题→选中B、A回执消失；B连接测试显示B结果。`native-service-nodes.spec.ts` **3 passed8.0s**（`post148-v4-node-pointer-receipt`），build；上轮Tab选择仍通过。未穷举切节点在途旋转/删除响应时序和真实节点/视觉，#31仍PARTIAL。
- **第148轮后独立验收·Round155组合回归**：backend error_contract+discovery+portable_contract+deploy_secrets+dynamic_catalog+rknn_runtime **131 passed10.28s**；Chrome post148 source-wide retry two-sided + create evidence + discovery + environment detection + resource editor + service nodes + material tabs **11 passed34.9s**（`artifacts/test-runs/post148-round155-combined`）；legacy VM **6 passed**+nodecheck。P0-1/P0-2/P1-4/P1-5已实现并本地定向验证；P0-3仅合同测试+审批方案，仍NOT_VERIFIED。非全量/真实CI/SDK/硬件/生产。
- **第148轮后独立验收·P0-1 POST Agent候选锁内重核（`ed3ae4dd5`，LOCALLY_VERIFIED）**：POST带X候选原在写锁前list节点、discover limit200，environment_id未纳入opaque ID。现环境ID加入RKNN/ONNX候选identity/observation；POST在资源写锁内用`_agent_candidates`一次计算全量节点（不循环分页），核state/selectable/mode/kind/node/当前环境后才允许原loader迁移/secret/store/save。测试环境A→B旧头409零写/新头200；进入锁前撤授权/离线/过期/移除4组均409零写（bytes/mtime/secret set/save计数）；201节点offset200 limit1唯一候选200新增1，过期409；原正向200只保存1次、手工新增/编辑/未登记限制保持。发现全量35 passed1.94s。边界：节点库读取仍串行在文件锁内；跨进程/DB节点在快照后立即变化未实时锁定，未创建执行任务。
- **第148轮后独立验收·P0-2 部分芯片矩阵不拖垮健康节点（`7f9a9daa8`，LOCALLY_VERIFIED）**：先红真FastAPI `/api/v39/deploy/resources/agent-partial/detect`：一个节点`{'rk3568':fp16,'rk3576':{'precisions':None}}`导致200但status=error/state=failed/节点0。现共享`_rknn_precision_values`只接list/tuple/set显式fp16/int8字符串，dict precisions None、null entry、空/错类型安全为空；坏节点保留rk3568有证据组合、未知rk3576丢弃，健康rk3588节点仍ready/available。正例同夹具detect后 status ready/detection available，两节点ID留存，top矩阵仅rk3568/rk3588 fp16；discovery/portable/dynamic **108 passed9.26s**。未真实SDK/未改调度。
- **第148轮后独立验收·P0-3 RKNN探针无逐芯片精度来源（`76621405a`仅合同测试；NOT_VERIFIED待审批）**：真实`probe_rknn_toolkit`子进程仅验证config(target_platform)并返回available/version/checked_at/supported_chips，不提供逐芯片精度。合同测试把原样probe接到node runtime：v66 state not_checked/reason precision_not_reported/selectable false，正式_app检测missing且无节点；仅在测试副本明确补chip_capabilities后available/matrix正确。未用config成功/版本/平台策略猜FP16/INT8，未改Agent上报/周期重探/安全核心。**审批方案**：扩展rknn_runtime probe与node_agent运行时上报可选的逐chip precision证据，须真实SDK对每chip×precision校验或经人工审核的版本/环境/芯片绑定目录，输出可审计evidence_source/checked_at；兼容旧字段（缺则保持禁选），收益是恢复真实内置节点可执行性，风险/成本是Node Agent运行循环/子进程频率/资源预算与真实SDK硬件验证，用户习惯/API仅新增可选证据字段；可暂缓，先用带显式矩阵节点。需单独批准后才能实施；本轮继续其它独立项。
- **第148轮后独立验收·P1-4 ONNX有效期独立（`d736d93`，LOCALLY_VERIFIED）**：先红：同在线授权节点runtime.checked_at=now/heartbeat=now，仅rknn.checked_at旧→v66 ONNX变expired且正式detect仍ready；反向runtime旧/rknn新ONNX仍available。现v66 ONNX仅用runtime.checked_at→heartbeat（不读RKNN checked_at），RKNN保持自己探针时效；app正式detect非RKNN(ONNX等conversion)也按runtime.checked_at→heartbeat检查缺时/过期，不把旧RKNN时间污染ONNX、心跳不续旧runtime。两套测试覆盖RKNN旧/ONNX可、RKNN新/runtime旧ONNX拒、移除RKNN、OTN runtime无时间fallback heartbeat、invalid runtime→time_missing。原ONNX正例夹具补当前heartbeat合法时间(非放宽)。discovery+portable **78 passed7.13s**。未真实Agent/硬件。
- **第148轮后独立验收·P1-5 整个来源不可读的重试可见性（`d0a46464b`，Chrome双端LOCALLY_VERIFIED）**：根因Retry按对象匹配遗漏无resource_id的来源级failure，A恢复+B仍坏后用文件损坏整源失败替换B→Vue误成功/DOM丢B与重试。现Vue/旧static识别同源无ID的`resource_snapshot_unreadable`/`invalid_snapshot`/`agent_registry_unreadable`等为 encompassing；附当前失败对象resource_id用于重复重试保持原请求范围，不扩到全源；替换对象失败/保留兄弟B/其它items/counts，显示中文code/message及“影响范围：整个来源（本来源全部对象）”，不再报成功，重试仍可用。Vue Chrome从A恢复+B仍坏→点B遇整文件不可读→显示原因/范围/1失败/主3计数/恢复A仍在→再次点仍发送resource_id=still-bad，**1 passed11.1s**（`post148-p1-file-source-vue`）；旧static真实Chrome DOM初始A/B→A恢复→B仍坏→整源失败→原因/范围/B行按钮/2主候选/恢复A→再重试仍带原resource_id，原两轮成功/失败回归保持，**1 passed4.1s**（`post148-p1-file-source-legacy`，截图`artifacts/test-runs/post148-p1-file-source-legacy/legacy-retry-1440.png`）；后端source=resources坏JSON与resource_file无效数组两条合同 **2 passed0.49s**（failures无resource_id/node_id、scope unavailable、query保留A、bytes不变）；旧VM4 passed。未真实旧static/index整菜单，未测全部来源级code端到端。
- **第128轮后增量·Round144最终组合回归**：backend error_contract+discovery+portable_contract+deploy_secrets+dynamic_catalog+rknn_runtime **118 passed9.43s**；Chrome discovery/create evidence/env detection/resource editor/service nodes/legacy retry DOM/material tabs **11 passed34.7s**（`artifacts/test-runs/post128-round144-final`）；legacy card/discovery/retry-validation/location VM **6 passed**+nodecheck。HEAD`94dec8decb53477b872307856ff3df600421def1`干净，VERSION42.24.614，四保护文件hash匹配未跟踪。仍是定向隔离非全量/真实CI/SDK/硬件/生产。
- **第128轮后增量·Agent汇总精度标签防误读（`c0c665cd9`，Chrome LOCALLY_VERIFIED）**：环境卡顶部原仍以“工具上报精度”直接显示节点union，虽下方已有逐chip矩阵仍可能误导可组合。现Agent资源该字段标签改“节点汇总精度（不代表逐节点组合）”，非Agent/Remote/Local原标签与数据不变；Chrome断言matrix card含该说明且逐节点芯片/精度/版本保持独立。环境检测套件 **3 passed8.1s**（`post128-agent-summary-label`），build。未改后端union字段/旧版UI。
- **第128轮后增量·Agent逐节点SDK版本显示（`f692a76ea`，Chrome LOCALLY_VERIFIED）**：consumption补齐：ConversionEnvironment Agent节点行现在显示`SDK 版本：node.sdk_version`（缺则未上报），并与该节点芯片/精度矩阵并列；TypeScript DeployResource.agent_nodes类型补可选sdk_version。Chrome fixture节点甲2.3.2/乙2.3.1/矩阵2.3.3分别展示各自值，原单chip/多chip矩阵显示不混合回归。`native-conversion-environment-detection.spec.ts` **3 passed8.1s**（`post128-agent-per-node-version`），build。未改调度、默认选择或旧static节点展示（旧版原本不展示agent_nodes）。
- **第128轮后增量·Agent检测版本聚合不残留（`b4dd28463`，unit/API定向）**：app `_detect_agent_deploy_resource`原ready不更新顶层version、missing不清旧version，导致重检后可能保留旧SDK版本；现只有新鲜授权完整证据节点参与，唯一版本才写顶层，多节点不同版本不挑一个高层冒充，每节点输出sdk_version，无可用节点移除旧version并清空矩阵。测试旧资源v2.3.2→节点v2.3.3得新顶层、混合v2.3.3/v2.3.4顶层无version且每节点可读、节点空时missing/清；相关3用例passed0.12s，py_compile。未真实节点跨版本/调度选节点验证。
- **第128轮后增量·Round139组合回归**：backend error_contract+discovery+portable_contract+deploy_secrets+dynamic_catalog+rknn_runtime **117 passed9.72s**；Chrome conversion discovery/create evidence/env detection/resource editor/service nodes + legacy retry DOM + material library tabs **11 passed37.3s**（`artifacts/test-runs/post128-round139-combined`）；旧static VM **4 passed** + nodecheck。仅定向隔离，不是完整套件/GitHub CI/真实硬件/生产；保护文件/版本/树状态另按最终命令核对。
- **第128轮后增量·Agent RKNN探针自己的时效时间（`a7e2c730e`，unit定向）**：注意真实`probe_rknn_toolkit`原来不返回checked_at，discovery/app detector只能回退持续更新的last_heartbeat_at；心跳会让启动时旧SDK探测被永远视为新鲜。现仅probe结果构造写UTC `checked_at=datetime.now(timezone.utc).isoformat()`（成功/失败早退均带该字段，available=false仍不可用），不改heartbeat/调度/Node安全核心。TDD先红（现有成功探针无checked_at）；修复后rknn probe 4 passed、连同node entrypoint rknn **15 passed0.35s**。原有app/v66显式过期用checked_at反例保持；未真实Agent进程重启后TTL/时钟偏差验证。
- **Agent TTL续期边界复核（Round134，只读确认）**：`node_agent.py`主循环只构造一次`runtime_probe`并在每次heartbeat重发同一对象；未修改安全核心前这是fail-closed：7天后旧SDK能力自动过期但不会因持续心跳续期，直到节点重启/重新取得探针。若需自动周期重探须另评估Node Agent loop与SDK子进程频率/资源预算，不假装已续期。该事实写入handoff，无新生产代码。
- **RKNN探针失败分支时间戳测试补强（`de33dd352`，Round135）**：在导入失败/无可用目标芯片早退的既有断言追加`checked_at`可解析UTC，4 probe tests通过0.09s。V4 #20–21代码复查未发现不需产品决策的新明确缺口；未改默认正负浏览入口、未声称全链关闭。
- **素材正负Tab真实Chrome请求覆盖（`cf2473aad`，Round136）**：现有`material-library.spec.ts`原有画廊/分页/GT详情用例末尾补选正样本→`sample_kind=positive`、负样本→`sample_kind=negative`，断言tab aria-selected且请求不再带annotation_state。实际Chrome（static/vue-catalog fixture）**1 passed5.9s**（`post128-v4-material-positive-negative`）；原48→49分页/懒加载/GT详情继续通过。仅前端请求/选中覆盖，不代表全链后端/PG验收，不改默认入口或整项关闭。
- **V4 #31 卡片Tab顺序/原生summary展开补证（`aea8f5005`，Chrome定向）**：在已通过选中后按Tab，断言焦点确实进入卡片内summary；原生details open=true（summary本身不设aria-expanded，不强行写冗余属性）；Shift+Tab焦点返回已选中卡片且aria-current保持true。首跑错误假设summary有aria-expanded→断言失败；改查真实details.open后整套native-service-nodes **2 passed6.9s**（`post128-v4-nodes-tab-order2`）。#31仍有真实节点/独立视觉等未关闭。
- **旧版重试响应严格校验（`98bc130bb`，VM回归）**：static重试原仅验ok/read_only/project/query/items形状；已补齐五状态counts与items一致、matched/total/page算术、重复candidate_id、候选state/selectable/expires等与主发现同口径。畸形counts反例仅提示“来源重试失败：只读发现响应身份或格式无效”，不新增恢复项、不替换B、不改lastResult、busy恢复；合法重试仍A恢复/B保留。旧VM4 passed、Chrome真实DOM片段1 passed3.7s（`post128-legacy-retry-strict-validation`），nodecheck。未覆盖所有嵌套候选字段与完整旧static/index。
- **第128轮后增量·旧版重试真实Chrome DOM与索引修复（`89ff8ea3e`，Chrome片段LOCALLY_VERIFIED）**：新增`frontend/tests/legacy-conversion-discovery-retry.spec.ts`在真实Chrome 1440×900载入static/app.js发现函数片段与真实DOM，mock只响应v66。初始A broken+B still-bad两次同源失败；点A重试请求仅source=resources/resource_id=broken，返回A恢复2.3.9+B仍坏；断言主候选2/计数2未变、恢复区1可编辑按钮、B仍独立失败、datalist2项、notice成功、仅2次POST只读请求。再点B时先暴露真实DOM缺陷：A移除后B按钮仍index=1而failures变index0→取不到对象；修复归并后对剩余失败行/按钮重编号，二次重试B请求source/resources/resource_id=still-bad、notice仍失败、原B失败原因更新且新重试按钮enabled。Chrome **1 passed3.9s**（首三次失败分别修正夹具click绑定/raw-id不可见/误计恢复区标记，均为测试错误非产品缺陷），成功截图`artifacts/test-runs/post128-legacy-retry-dom4/legacy-retry-1440.png`（61,517B；模型无图像读入能力，未独立目视，仅DOM断言+dump）。旧VM4 passed/nodecheck仍过；旧完整static/index真实菜单E2E仍未跑。
- **第128轮后增量·P1-4写锁前变异补测（`ee74269f5`，测试补强）**：确定性替身在`_DEPLOY_RESOURCES_WRITE_LOCK.__enter__`进入原锁前，改临时资源文件同config_revision仅version2.3.2→2.3.4（外部观察刷新模拟），之后旧candidate_id+原If-Match PUT在锁内重算失配→409“证据已失效或身份不符”；比对进入后字节快照确认请求未写。连同old-version/precision绑定、create/update candidate定向 **5 passed1.06s**。这是单进程确定性入口前变异，不是并发线程/真实多worker竞态压测；无生产代码改动。
- **第128轮后增量·P0认证422回显（`7b17329ee`，LOCALLY_VERIFIED）**：先红：v39 POST/PUT带local+合成api_key、v66 mode=local+source=agent+合成api_key三次422 detail都带敏感input。改公共validation_error_handler仅输出type/loc/msg，丢弃input/ctx/url诊断；状态422/信封/中文message/solution不变，非敏感必填错误loc保留。测试用唯一哨兵断言三次响应+caplog无值，test_error_contract **5 passed0.35s**。未验真实密钥/生产日志，不称泄漏。
- **第128轮后增量·P0拒绝保存先不迁移（`685a0e545`，LOCALLY_VERIFIED）**：先定位v39_update_deploy_resource在头校验前调用会迁移旧内联key的loader。写锁内改先read_json原始快照，资源存在/If-Match/candidate/证据全部通过后才调用原loader迁移。计数替身测试：原始夹具无关remote行有内联key，缺If-Match+候选/陈旧revision/错candidate/缺资源分别409×3+404，file bytes+mtime不变、secret.set=0、save调用0；随后合法remote手工PUT才迁移一次、secret_ref保留、store值正确。targeted1 passed0.54s；晚到写锁期间变化/完整并发未测。
- **第128轮后增量·P0逐芯片精度矩阵（`81f2010b7`，LOCALLY_VERIFIED）**：app Agent detector/`resolve_chip_capability`/`_agent_candidates`/Vue同源保留chip×precision，不再以全局supported_precisions放行交叉组合。app给有效节点/资源/agent_nodes输出`chip_capabilities`矩阵与`checked_at`/版本/精度门控；多芯片+多精度纯工具级不展开，缺精度/缺版本/无有效时间/过期/不匹配不ready或不可选；单芯片明确上报/合法历史读取仍兼容。catalog按选定chip矩阵∩政策，仅无矩阵的单芯片旧汇总兼容。Vue ConversionCreate按节点矩阵过滤、环境显示逐chip精度；旧版readiness未改。新增/扩展定向：后端discovery+portable_contract+dynamic_catalog合计 **95 passed9.34s**；Chrome create evidence **1 passed7.2s**（Agent矩阵RK3588 fp16 enabled→INT8 disabled与现有其它反例），env detection **3 passed8.1s**（逐chip显示不汇总）。未真实SDK/硬件/Sophon R2 R3，未改调度核心。
- **第128轮后增量·P1 Ascend一致性（`41274611b`，LOCALLY_VERIFIED）**：v66对Ascend已会取detected_soc/remote health SoC并按显式精度∩政策，但Vue只看supported_chips所以仅detected_soc被禁用，catalog ascend无条件fp16/fp32。现Vue `resourceTargetChips`按 supported→detected_soc→remote_health.tools.soc_versions→remote soc，并仅对Ascend无显式精度时按Atlas ATC平台政策fp16/fp32；catalog ascend allowed改为显式reported∩{fp16,fp32}（无显式才双精度）。测试：unit Atlas仅top detected_soc双精度可、显式fp16时fp32拒且allowed仅fp16、remote_health与无SoC证据反例；discovery `_from_resource`显式矩阵随tags全部输出；Chrome create证据 **1 passed8.7s**（Vue检测到仅SoC仍可，显式only-FP16在FP32禁用）。首次Chrome抓到Vue禁used detected_soc后二次抓到通用空精度fallback→修复。保留atlas-atc implemented与huawei/cambricon待适配，未跑真实板端/未改调度。
- **第128轮后增量·P1指定失败对象重试（`e40fd27bc`，Vue LOCALLY_VERIFIED；旧static后续`345574f72`补齐）**：根因Vue retry按source替换failure并把recovery展示绑在replacement为空，A恢复+B同源仍失败时A丢失且误报重试失败。现按source+resource_id+node_id真实失败对象归并，A恢复时无论B失败都添加候选/版本建议并提示成功；B独立保留，主items/matched/total/counts/page不被恢复区污染。Chrome mock初始A broken+B still-bad，重试A返回ce_recovered2.3.9+只剩B失败；断言请求{chip,rk3588,source:resources,resource_id:broken}、恢复1、SDK建议2、主列表3/计数不变、B仍失败、A消除，**1 passed10.8s**（`post128-p1-retry-scope`）。旧static同轮初缺重试按钮，后由下条`345574f72`补解并保留仅VM证据边界。
- **第128轮后增量·P1观测身份绑定（`a4ce2904e`，LOCALLY_VERIFIED）**：先红两例同config_revision：仅version2.3.2→2.3.3、仅supported_precisions→fp16，旧候选ID+旧If-Match仍200写备注。现不新增字段/不新增头/不改持久化/不改candidate_id opaque契约，只将既有candidate_id哈希输入扩展为当前观测快照：资源含config_revision/config_key/env_fingerprint/SDK版本/state/reason/targets/逐chip矩阵/observed_at/expires_at；Agent含state/reason/SDK版本/矩阵/report time/targets/authorization。同快照稳定，任一观测变更旧ID失配→锁内409零写；刷新后新候选+原If-Match可保存，普通手工编辑/既有IfMatch/候选验证消费者不变。原create候选夹具初读与service锁内使用不同fake时间戳被新契约正确识别→统一到同一ServiceNodes夹具（未放宽）。discovery全量 **27 passed1.64s**，指定组合 **6 passed1.15s**。兼容边界：仅服务端生成ID绑定本次观测，未持久化目标精度审批，未真正并发等待锁期间变异测试；跨页旧候选需重新读。旧static和Vue仍发送既有candidate header即可。
- **第128轮后增量·最终组合回归（`59a4d3172`时点）**：head `59a4d3172` 工作树干净；backend error_contract+discovery+portable_contract+deploy_secrets+dynamic_catalog **107 passed9.35s**；Chrome create resource evidence+environment detection+discovery **5 passed21.0s**（`artifacts/test-runs/post128-final-targeted`）。VERSION42.24.614、四保护hash匹配未跟踪。该时点未完成旧static来源重试/恢复（后345574f72补）、V4其余队列、真SDK/硬件/生产；不mark complete。
- **第128轮后增量·旧版独立来源重试（`345574f72`，legacy VM LOCALLY_VERIFIED；旧Chrome未跑）**：static失败行新增每项“重试此来源”按钮。`retryConversionDiscoveryFailure(index)`读取`_conversionDiscoveryLastResult`当前failure对象，保留当前filters另带source/resource_id/node_id调用同一v66；核验ok/read_only/project/query echo后按真实对象范围归并：A恢复+B仍坏只移除A失败、保留B、添加`_conversionDiscoveryRecovered`恢复区与编辑/新增按钮及SDK建议；主列表/matched/total/counts/page不变。旧行同对象仍失败改显示、新增显式notice及错误alert、重试/主读取busy禁用恢复、清除/新整读清恢复区。VM断言初始A+B、请求对象、retry恢复1、2.3.9建议、B独立保留，随后模拟retry失败保留原对象且busy false，旧VM4 passed/nodecheck。未真实旧static/index Chrome点击/无DOM节点实测，未真并发迟到；沿用既有opaque observation-bound candidate以确保恢复按钮保存前重核。

- **接续基线**：新授权文件已读，含《寒武纪_MLU370-S4_转换适配审计与架构设计》相关章节及《资源配置与双页面交互补充》全文；接续时 HEAD `89c35cbce324d48bffc2b9e51976ec39a47ae852`，版本不改。审查基线之后的原批次提交保留，不回退。
- **P0-A 隐藏认证/位置工具链字段白名单（`f39175d25`，LOCALLY_VERIFIED）**：根因 Vue `ConversionResourceEditor.submit` 展开完整 reactive form、旧 static `saveDeployResource` 无条件读取所有隐藏 input；切回本机/Agent 仍向 POST/PUT 带 base_url、api_key 与旧厂商 SDK 路径；后端 `DeployResourceReq` 原不拒绝跨位置字段，update 合并旧记录保留 secret_ref。现 Vue 按 mode/kind 组装最小 `ResourceSavePayload`（common+当前位置字段+当前厂商专属字段；Agent 只common；remote清掉本地字段；本地只当前 vendor 字段），Vue监听 mode/kind/base_url 变更清除已输入/缓存的 api_key；旧 static payload同样白名单，URL input `oninput` 触发toggle并清旧key，编辑同一远程服务留空仍可沿用既有密钥。后端新增 `validate_deploy_resource_fields`（contracts + service create/update独立复核），拒绝 local/Agent remote认证、remote本地字段、local其他厂商字段，返回422零资源/密钥副作用；update仅在旧/新mode、kind、base_url完全同且api_key空时复用 secret_ref；切位置/地址/vendor无新key时仅摘除活资源secret_ref，不删除历史secret store条目，重绑新key才写引用。未改公共请求字段名/路径/响应结构，仅收紧非法组合。
- **P0-B 检测 loading/统计/筛选/冲突（`11494c7e4`，LOCALLY_VERIFIED）**：根因单一 `checking=row.id` 同时驱动“检测”和“读取检测结果”loading，启动请求让读回按钮假 loading；`runnable`要求detection available+status ready而summary/filter只看raw detection，导致unavailable/failed合并不一致、checking无筛选项、`available+missing/status`冲突显示“检测通过”却“当前未证实”。现拆分 `startingId/readingId/localChecking`，启动与读回各自 loading/aria-busy/error，刷新/批量检测独立；受理后卡片显示检测中，检测按钮禁用，读回按原资源ID且不回写启动状态；`detectionCategory`统一可用=available且ready，冲突/缺字段/未知状态→待核验，unavailable→工具不可用、failed→检测请求失败；summary与全部筛选使用同一分类（含检测未通过总组+两子类、检测中、待检测、过期、待核验），筛选后保留匹配/总数。真实Chrome `native-conversion-environment-detection.spec.ts` **2 passed**加资源白名单回归 **4 passed14.0s**（`next127-conversion-env-detection`）；未改Vue `ConversionCreate`选择禁用/三位置统一发现/旧版页面。
- **P0-B 创建资源选项证据门控（`939d738e6`，LOCALLY_VERIFIED）**：根因 `ConversionCreate` 选项仅 `status!=='ready'` 禁用，`resourceOptions` 按 target/kind 但历史 ready+detection expired/checking/failed仍可选；选中后芯片/精度变化未撤销。现新增集中 `resourceBlockReason`：显式detection非available（expired/checking/not_checked/unavailable/failed/未知）显示原因并禁用，available+非ready冲突→待核验；有检测证据时必须声明支持当前target、当前chip（接受chip id/sdk_code/code）和当前precision，缺失/不匹配分别禁用并显示原因；旧响应无detection envelope保留原status门控兼容（resolve/提交仍服务端权威）。选择变化watch统一在target/chip/precision/resources变化时撤销已选失效资源并清confirmed/contract。真实Chrome新 `native-conversion-create-resource-evidence.spec.ts` **1 passed7.8s**（8类资源、过期/检测中/失败/无目标/错芯片/缺芯片/精度受限禁用、旧无证据兼容、选择仅FP16后切INT8撤销）；既有 `native-conversion-history`“conversion selectors preserve source identity”同轮 **1 passed**（`next127-conversion-create-evidence`）证明旧无detection fixture/原resolve流程不退化。证据 `next127-conversion-create-evidence2`。尚未改旧版创建选资源逻辑/服务端resolve/完整三位置发现。
- **P0-C 七处业务操作归还所属区域（`b09fd1112`，LOCALLY_VERIFIED）**：根因七页用 `WorkspacePageActions` Teleport 到 `#workspace-page-actions`，整页查按钮误过而全局顶栏承载业务动作。逐一保留原事件/权限/禁用/路由目标并移动到所属：ConversionEnvironment“新增部署资源”在转换资源 `.environment-actions`（字典页隐藏）；StorageManagement“刷新存储源（title明确当前项目存储源列表）+新增存储源”在素材存储header，原导入按钮保留，归档等分区不显示（原泛名刷新改为明确名）；AiConfiguration“新增视觉模型”在视觉模型 `.settings-panel` header与刷新同组不与提示词混放；AiTasks“新建任务”在任务列表工具栏form内（router-link，语义仍link）；NativeCleaning“创建自动清洗任务”在清洗任务header与“刷新任务”相邻；MotherModelEvaluation“新建评测”在评测历史mbar与刷新历史同组，在batch详情不渲染；TrainingEnvironments“上传 .pt 母模型”在母模型资产tab header，训练环境tab不显示。移除七处WorkspacePageActions使用，不删除App.vue宿主、不隐藏/改共享组件、不改业务handler。真实Chrome共7页8个定向用例：ai-configuration-states优先布局1、app-shell存储stale/恢复1、app-shell转换stale/恢复1、native-cleaning跨页创建1、native-ai-tasks列表/新建链接1、native-mother-model-evaluation完整批次1、native-training-environments真实探测1、母模型安全确认1均通过；证据`next127-workspace-actions-placement`（首轮7过，AI任务因新断言把router-link误写button失败后修正并复测通过，`next127-ai-tasks-action-placement`）。未跑完整七页全部套件/独立视觉/窄屏；未改旧版页面。
- **A残余/执行环境路径指纹（`df280c484`，LOCALLY_VERIFIED）**：TDD先加unit覆盖8个本机配置路径，旧实现red在 `ultralytics_python`（fingerprint原仅python_path/tool_root/env_script），意味着替换Ultralytics解释器、Paddle目录/工具、trtexec、atc、env脚本而不改资源记录时周六有效快照仍available。现 `LOCAL_CONFIGURED_PATH_FIELDS`统一用于 `environment_fingerprint` 和 `resource_configuration_key`，任一配置路径stat(size,mtime)变化→observe expired/local_environment_changed，不允许转换创建把旧证据当可用；同时只改名称/备注不重置config_revision或探测的既有API test仍过。新增unit **6 passed0.18s**（8路径逐一mtime改变），既有display_only_resource_edit/probe并发回归 **2 passed0.19s**。未改检测执行/远程服务副本/旧版页面，未声称镜像身份/完整环境指纹完成。
- **旧版转换资源卡片/检测反馈（`f88deab63`，旧版函数隔离LOCALLY_VERIFIED）**：旧static `deployResourceCard`仍用 `r.status==='ready'` 上is-ready与“可用”pill，忽略detection expired/checking/failed，冲突也会绿色可用；`detectDeployResource`按DOM文本找卡、无按钮loading且成功toast只看status。现新增 `deployResourceState/deployResourcePill`：仅status ready+detection available才is-ready/可用，冲突/未知→待核验，expired→检测已过期、checking→检测中、failed→检测请求失败并保留detection.error，unavailable→工具不可用，旧无detection记录保留status兼容；卡片加data-resource-id/data-deploy-detect，点击检测后按钮disabled/aria-busy=true/微小spinner+检测中，完成恢复检测，toast按canonical state非仅status。Node VM harness提取真实函数 **2 passed**（卡9状态包括conflict/legacy；pending检测busy与expired响应保留错误且不报可用），连同旧版payload whitelist harness共 **4 passed**，`node --check static/app.js`通过。未跑完整旧版浏览器套件/筛选/远程/Agent发现，不改旧版转换执行。
- **远程转换能力健康合同（`e971b5d22`，`90bfe9e17`，LOCALLY_VERIFIED）**：TDD红反例：remote_deploy_server `detect_tools`已拿到 rknn_probe.supported_chips但health未透传，平台 `_detect_remote_deploy_resource`对rockchip只取top-level supported_chips导致ready+空chips且把服务软件version冒充SDK version；缺字段旧响应仍ready。现已加强已有health响应为新增顶层 supported_chips/supported_precisions（工具结果含RKNN候选芯片、检测通过才列fp16/int8），平台兼容读取top/tools/rknn_probe/rknn多种形状；RKNN SDK version只取tools.rknn_version/versions.rknn_toolkit2，不取server version；status ready仅在target含rockchip且chips与精度都已上报，缺目标/芯片/精度→status missing、targets/chips/precisions清空、message明确“远程服务可达，但未上报…不能确认可转换”。旧服务HTTP仍成功但缺字段 fail-closed，不将其当可用或用server version补。API测试新增2 passed（合法capabilities+SDK version、旧缺字段not ready），remote health单测1 passed，连同secrets3+回归合计5 passed0.58s。未实际调用真实远程/新协议审批；未改执行转换开通或寒武纪。
- **Agent节点级能力展示/选择（`3065085f1`，LOCALLY_VERIFIED）**：既有backend `_detect_agent_deploy_resource`已给每个eligible node独立supported_chips/supported_precisions及汇总；Vue环境页只join节点名，创建页option只查汇总芯片，无法看出哪个node适用当前chip。现types补node字段；环境卡按每个node显示自身芯片/精度并说明平台调度不锁单机，不把甲乙拼成任意组合；ConversionCreate选chip后以节点级supported_chips（兼容catalog id/sdk_code/code）过滤候选节点，option详情列匹配节点，并在汇总与节点矛盾/节点级缺证据时禁用待核验。真实Chrome `native-conversion-environment-detection.spec.ts`新增Agent独立能力池1例（甲rk3588 fp16/int8、乙rk3576 fp16互不混）、创建证据测试增加enabled候选池仅列甲及冲突池disabled，连同原检测/创建用例 **4 passed12.6s**（`next127-agent-validation`），build通过。未真实Agent/调度锁定；后端节点证据协议未改。
- **远程失败清理旧能力（`c85cb4f78`，LOCALLY_VERIFIED）**：TDD红反例：remote RKNN 上次 ready(chips/precisions/version) 后连接失败，异常只因旧实现清 chips而遗留 supported_precisions=旧值/version=旧SDK；缺地址分支也未清能力。现base缺失及HTTP/连接异常统一清空targets/supported_chips/supported_precisions/version、移除remote_health、status missing并保留真实错误，不再残留假能力给卡片/选择。API3 passed0.25s（含前轮合法/旧缺字段+新失败/缺地址）。未真实远程、未执行转换。
- **远程缺SDK版本不冒用服务版本（`c606943b1`，LOCALLY_VERIFIED）**：新增红测：health上报target/chips/precisions但tools无rknn版本时，旧逻辑条件`if sdk_version`跳过覆盖，留下server-42.24.614冒充SDK版本。现rockchip永远以tools.rknn_version/versions.rknn_toolkit2结果赋version（缺失即空），未上报不补server version。远程回归 **4 passed0.41s**（合法、旧缺字段、失败清旧、缺SDK版本），`py_compile app.py`通过；未真实远程/执行。
- **旧版无detection状态兼容修复（`823c30d40`，旧版真实函数VM隔离）**：新增红测发现上一轮 `deployResourceState` fallback只识别ready/failed/unchecked，使旧无detection且status=missing/unavailable落到“待核验”，违背旧status语义；miss unavailable pill也不正确。现无detection记录依旧保真：ready→available绿/可用，missing/unavailable→unavailable并显示不可用，failed→failed显示失败，unchecked→not_checked显示未检测；pill fallback直接用旧statusPill。真实函数harness2 passed+旧payload whitelist合计4 passed，`node --check static/app.js`通过；未跑完整旧版浏览器。
- **Agent节点芯片×精度真实交集（`5c602a538`，LOCALLY_VERIFIED）**：继续边界：上一轮按chip过滤节点但完成chip选择后precision只查resource汇总，把“甲RK3588/fp16、乙RK3576/int8”误当RK3588/int8候选。现 `matchingAgentNodes` 同时按当前chip与precision过滤每个node.supported_*，汇总union不再成为独立组合；无符合节点时用于option detail/候选列表与禁用原因均到节点交集，选chip/precision变化watch清失效resource。真实Chrome新断言（Agent候选池nodeA rk3588仅fp16/nodeB rk3576仅int8；chip rk3588先列nodeA，切int8后禁用并说明无节点同时支持芯片与精度）**1 passed7.2s**，build通过。证据`next127-agent-precision-combo2`（首次build因局部变量precision遮蔽ref被vue-tsc拒绝，重命名selectedPrecision后再构建成功，无业务行为绕过）。未真实Agent/硬件/调度。
- **等价远程URL的身份规范化（`c3d18a4c3`，LOCALLY_VERIFIED）**：TDD红反例：创建 `http://same-remote.invalid:8030/`含首尾空格，PUT无空格无尾斜杠留空key被当新地址→摘secret并清有效ready证据。现create/update保存前 strip首尾空白并去尾斜杠；update的SDK配置比较与secret复用身份都按规范化URL，等价地址不视为变更，保留旧secret_ref/config_revision/ready检测，显式不同地址仍detach。`tests/api/test_deploy_resource_secrets.py` **4 passed0.45s**（等价地址保留、不同URL/切Agent仍摘旧引用、旧密钥不删、rebind新密钥），既有display-only/并发探测2 passed0.37s，py_compile通过。未真实远程/凭据；未改路径/认证字段。
- **统一只读发现 v66 — 用户正式批准，首片后端合同已实现/未完成总项**：批准书更新为APPROVED。新 `platform_core/conversion_environment_discovery.py` + `_api.py`，`POST /api/v66/projects/{project_id}/conversion-environment/discover`独立只读；直接读原始资源配置JSON（避开会迁移旧Key的_load_saved_deploy_resources），原始inline api_key/secret_ref绝不入响应不写回。本机/远程从保存记录映射已有观测、SDK版本、chip×precision矩阵（sophon按chip_capabilities；其余按显式supported_chips×supported_precisions）；Agent从当前节点注册逐node runtime手持chips/precisions，不union、不调用SDK/远程服务/缓存/资源写函数；离线→unavailable/agent_offline，未授权→not_authorized，无runtime→not_checked/not_reported，支持候选platform调度不锁单机。按mode/resource_id/node_id/environment_id/kind/chip/precision双向同一 `_matches`；返回稳定 `candidate_id`、state/reason/evidence_source/observed_at/expires_at/selectable、total/matched/counts及逐项failures不因一项坏丢其余。`tests/api/test_conversion_environment_discovery.py` **2 passed0.35s**：3来源映射、过滤chip×precision一致、过期/离线、legacy inline key前后文件bytes&mtime完全相同、响应无secret_ref/key。未接入UI、未实现可登记的未保存新环境发现/多Python容器、未实现远程网络只读查询与寒武纪候选适配、未真实SDK/硬件。后续继续合同完善与双前端接入，不把首片当完整验收。
- **统一只读发现 Vue 接入首版（`3951901bb`，LOCALLY_VERIFIED）**：新增 `frontend/src/api/conversion-environment-discovery.ts` 类型+POST封装，校验ok/read_only/project_id/candidate_id唯一/状态/矩阵数组，不解析secret；ConversionEnvironment资源页加入独立“转换环境只读发现”面板：按运行位置/目标芯片/目标精度查询，`reads.run('discovery')`独立loading/error，列出匹配/总数、各候选名称/来源/kind/SDK版本/targets/chip×precision/证据来源时间/reason，局部failures warning但保留成功候选，明确不登记/不触发SDK/不保存密钥。真实Chrome `native-conversion-discovery.spec.ts` **1 passed4.9s**（POST{chip:rk3588}、3来源含离线候选、部分失败提示、无save/detect/convert非GET请求），build通过。尚未做旧版static接入、未登记多环境真实探测、保存前重核、远程授权读、寒武纪候选、真实SDK/硬件。
- **发现查询旧响应隔离（`cf311e129`，LOCALLY_VERIFIED）**：查询位置/芯片/精度任一变化时 `watch` 立即 `reads.cancel('discovery')`、清空旧候选，abort在途旧查询；避免慢旧响应覆盖新条件或让旧候选残留。真实Chrome原只读用例扩展：成功显示3候选后改chip rk3576→候选0且旧matched文案消失，仍无非GET保存/检测请求；**1 passed4.7s**（`next127-conversion-discovery-stale`），build通过。未补慢在途竞争专项/旧版/保存前重核。
- **旧版static接入只读发现首版（`61cafea16`，真实函数VM隔离）**：旧部署资源页新增“读取环境信息”按钮/结果区，POST v66 discover `{}`，按钮自有disabled/aria-busy/“读取中…”与finally恢复、结果区aria-busy；展示匹配/总数、三来源候选、SDK版本、target/芯片×精度、证据来源时间与原因，部分failure warning但保留成功候选，失败错误说明未保存/未触发检测可重试；不调用save/detect/convert，不把发现结果写state或登记资源，原按钮与转换流程保留。VM真实函数测试新增1例（精确v66 URL/POST空查询、部分结果保留、busy恢复）连同旧卡/表单 **5 passed**，`node --check static/app.js`通过。未完整旧版浏览器/筛选/取消交互专项。
- **未登记当前宿主候选（`0eee27cd3`，LOCALLY_VERIFIED）**：API新增当前平台Python环境的未登记候选，仅用sys.executable、platform Python版本/架构、importlib.metadata包版本（rknn-toolkit2/ultralytics/paddlepaddle/tensorrt，不import SDK/无子进程/不扫目录）；state=not_checked、reason=explicit_detection_required、selectable=false、targets/chips空、SDK版本空，包版本仅作为reason元数据，从不冒充已验证工具链/芯片支持。稳定candidate_id以宿主解释器+版本+架构；environment_id为宿主解释器可用于筛选。API测试 **2 passed0.45s**（新增宿主候选状态/不可选/空SDK/空芯片，零写/旧Key无迁移仍过）。仅当前宿主一份，多Python/多容器/同版本不同环境未完成；未接入新前端专属操作/寒武纪候选。
- **损坏资源快照部分失败（`9540a24a6`，LOCALLY_VERIFIED）**：v66 discover原对损坏JSON直接抛出500，导致Agent/宿主候选全丢失且无明确failure。现在文件OSError/JSONInvalid仅记 resource_snapshot_unreadable failure，资源候选空但宿主候选仍返回，文件原bytes/mtime保持不变不尝试修复。API `test_conversion_environment_discovery.py` **3 passed0.54s**（新增损坏JSON部分失败/宿主保留/不覆盖）。未完整旧版/Vue对该failure文案专项。
- **发现响应计数完整性（`d1a0ee836`，LOCALLY_VERIFIED）**：真实测试夹具曾暴露客户端接受matched=2却items3的畸形响应；现discover封装要求total/matched安全非负整数、matched=items.length、candidate_id唯一、counts各状态与实际items相符，否则抛“响应身份或格式无效”且不展示候选/误导统计。Chrome扩展：合法3候选显示后改chip清除旧结果；服务返回matched=2/items3→alert拒绝且0候选，仍无保存/检测请求。**1 passed4.5s**（`next127-conversion-discovery-integrity`），build通过。未慢在途专项/服务端Schema完整枚举。
- **Agent既有ONNX候选表达（`3c249405a`，LOCALLY_VERIFIED）**：v66发现之前对Agent只生成RKNN候选，在线且effective包含conversion的节点会被误标RKNN未授权且漏掉合法ONNX。现按同一节点已有capability分别生成kind/rknn与kind/onnx候选（不同candidate_id），ONNX只声明targets=['onnx']、空chip矩阵/空SDK，不伪造芯片；仅有效授权conversion且在线才available/selectable。API `test_conversion_environment_discovery.py` **3 passed0.40s**（新增节点丙仅conversion→ONNX available、不混芯片；既有三来源/零写/损坏快照回归）。未新增Agent寒武纪或改变调度。
- **发现文本旧凭据脱敏（`4cefd17f8`，LOCALLY_VERIFIED）**：红测把旧inline api_key写入历史message，原候选reason原样透传泄漏。现discover收集原始资源内legacy api_key，对最终整包响应递归字符串替换为`[redacted]`（候选/失败/原始message不论嵌套），仍直接读raw JSON不迁移不写回；候选_id不含可逆secret，响应无secret_ref。API `test_conversion_environment_discovery.py` **3 passed0.45s**（message含密钥→响应无原文且[redacted]在，bytes/mtime不变；原旧Key/零写/部分失败回归）。未验证运行日志/其他非v66接口历史消息，不宣称全站日志脱敏完成。
- **脱敏保护结构枚举（`ebcff5a56`，LOCALLY_VERIFIED）**：边界加固：旧inline api_key字面值若为`available/local`等，无差别递归替换会破坏state/mode/counts导致客户端拒绝。现仅脱敏人类文本/证据字符串，保留ok/project/query/state/mode/kind/source/reason_code/evidence_source/candidate_id/时戳/counts/code等结构字段；测试旧key=`available`、message含凭据时state仍available、mode local、display_name原样、计数1、reason含[redacted]、bytes/mtime不变。API **4 passed0.45s**。未全站日志审计。
- **宿主元数据失败隔离（`323e94af8`，LOCALLY_VERIFIED）**：`_current_host_candidate`若因元数据异常抛错，原discover整包500会丢资源/Agent候选。现独立try/except记 `host_runtime_unreadable` failure，继续返回资源/Agent成功的匹配，不写资源文件。API新增例（monkeypatch宿主候选失败仍保留local/node-a且无宿主候选）**5 passed0.48s**。未前端该failure实测/无其它运行环境。
- **远程轻量只读元数据协议首片（`ce584abc8`，LOCALLY_VERIFIED）**：remote_deploy_server新增独立 `GET /api/deploy/discovery`（仍走X-API-Key），仅读服务进程Python版本/架构/sys.executable/配置python路径及importlib.metadata当前进程已安装包版本；不import SDK、不启子进程、不调用detect_tools、不写配置/缓存/资源；明确scope=server_runtime、targets/chip矩阵空、reason_code=explicit_detection_required，不把包元数据当已验证SDK能力或配置python环境。不返回api_key/secret。unit新增（detect_tools若调用即失败、config含secret但响应JSON无、read_only/scope/empty capabilities）连同原health **2 passed0.16s**。**尚未接入平台v66 live remote读取/前端**，新协议审批覆盖其余仍待实现。
- **v66显式live远程元数据接入（`9d34e6de0`，LOCALLY_VERIFIED后端）**：Req新增 live_remote默认false（不破坏旧缓读取）；true时仅对已保存remote行且有secret_ref的服务端只读GET /api/deploy/discovery，timeout(3,8)、allow_redirects=False、Content-Length>64K拒绝，验证server/read_only身份；返回追加独立 remote_runtime_metadata候选（python版本/架构/包元数据仅reason，not_checked/selectable false/targets&chips空/SDK空），不替代原缓存探测候选；provider异常只记remote_runtime_unreadable failure并保留缓存候选；不把secret_ref/密钥放响应、不写文件。测试 direct provider metadata成功+失败隔离 **6 discovery tests+2 remote health=8 passed0.87s**。**前端/API wrapper尚未发送live_remote，UI未暴露该显式开关；真实远程未调用**。未执行远程寒武纪或SDK。
- **Vue显式live远程开关（`1ff87ab40`，LOCALLY_VERIFIED）**：API query类型补live_remote可选；ConversionEnvironment只读发现区新增默认关闭的“同时读取远程服务元数据（显式只读）”checkbox；仅勾选时POST live_remote:true，未勾选仍只发缓存查询不触远程；switch/watch条件包含该toggle，变更同样取消旧查询清候选。真实Chrome新增：默认未勾选、首查body无live；勾选后清旧候选再查body含live_remote:true；取消后清旧结果恢复默认；仍无save/detect/convert非GET，**1 passed4.4s**（`next127-conversion-discovery-live2`），build通过。未真实远程/旧版live开关/UI说明完整文案。
- **旧版显式live远程开关（`fc29c7f95`，旧版函数VM隔离）**：static部署资源页新增default未勾选 `deployDiscoveryLive` checkbox；readConversionDiscovery按checked组`{}`或`{live_remote:true}`请求同一v66只读入口，不调用save/detect/不写资源；其余候选结果渲染/busy恢复同前。VM真实函数测试扩展default{}与勾选live_remote true两个请求体并检查checkbox存在，旧卡/表单总计 **5 passed**，node --check通过。未完整旧版浏览器/切换自动清旧候选（旧版仍读时替换）。
- **旧版live切换旧响应隔离（`f650fa231`，旧版函数VM隔离）**：checkbox onchange调用clearConversionDiscoveryResult递增read token、清旧结果并恢复读取按钮；在途read捕获token，迟到成功/失败/final均不得覆盖已清结果；新读取新token。VM新增延迟旧响应→toggle clear→release仍只显示“查询条件已变更”无旧候选、busy正确恢复，总 **5 passed**，node --check通过。未完整旧版浏览器。
- **旧版发现筛选控件（`37f25a1dd`，旧版函数VM隔离）**：部署资源页只读发现工具条新增运行位置select/目标芯片input/目标精度select；任一oninput/onchange调用clear清旧结果并递增token，读取时仅发送当前非空mode/chip/precision与勾选live_remote，默认仍{}。trim chip whitespace。VM扩展mode=remote/chip=' rk3588 '/precision=fp16/live=true→body精确`{"mode":"remote","chip":"rk3588","precision":"fp16","live_remote":true}`，默认与迟到旧响应断言仍过，总5 passed，node --check通过。未完整旧版浏览器/全部控件keyboard专项。
- **live远程只认HTTP200（`2e48cbf2c`，LOCALLY_VERIFIED）**：TDD红反例：requests Response.ok对3xx为真，302+合法server JSON曾被当成功元数据。现检查 `status_code==200`，3xx抛HTTP302不生成候选；test同时断言URL、allow_redirects=False、timeout(3,8)、secret header不泄漏。远程发现/health回归 **9 passed0.75s**。未真实远程/TLS证书/代理/DNS绕过验证。
- **live远程路由端到端测试（`76f3807d8`，LOCALLY_VERIFIED）**：补真实FastAPI client POST v66（非仅直接函数provider）：默认不live→requests.get调用0；live_remote=true且登记remote有base_url+secret_ref→恰好1次GET /api/deploy/discovery、allow_redirects false timeout(3,8)、X-API-Key来自store且响应正文无该key/secret_ref；追加remote_runtime_metadata not_checked不可选候选且缓存候选保留。现有fixture曾漏base_url使provider正确报缺址，补全后通过。全部discovery+remote health **10 passed0.72s**。未真实远程网络。
- **候选进入既有编辑流程首片（`d15ba6b89`，LOCALLY_VERIFIED）**：Vue只读发现候选中仅selectable且有resource_id的local/remote显示“选用并核验编辑”，点击按ID匹配当前已登记资源列表后调用既有startEditing(row)；不在快照则明确提示刷新后重新读取、未发起保存；不可选候选/Agent节点（resource_id空）/未登记宿主不显示该入口，Agent说明由平台调度不锁定单机。真实Chrome `native-conversion-discovery.spec.ts`新增：local候选点击→编辑部署资源dialog可见→取消→关闭；全程无save/detect/convert POST；原只读/live toggle/陈旧清除/畸形计数回归通过，**1 passed4.6s**（`next127-conversion-discovery-select`），build通过。未实现保存前重核服务调用/Agent登记/自动写资源。
- **旧版候选进入既有编辑入口（`e49e796b8`，旧版函数VM隔离）**：static发现结果仅对selectable+resource_id的已登记local/remote候选显示“选用并核验编辑”，资源ID白名单字符清洗后调用既有`editDeployResource(id)`；Agent/不可选/未登记宿主不显示入口，不自动登记/保存。VM请求返回资源候选含selectable/id→结果HTML包含按钮且onclick精确`editDeployResource('local-rk')`，无save请求断言/busy/旧响应/token分页原5 passed，node --check通过。未完整旧版浏览器点击真实编辑器/未保存前重核。
- **Agent候选不暴露资源编辑入口（`120075e9b`，Chrome验证补强）**：真实Chrome原发现响应含3候选（selectable local有resource_id、Agent candidate selectable=true但resource_id空、remote不可选），断言整个只读面板“选用并核验编辑”按钮恰为1个，证明Agent节点调度候选与不可选候选不会被误提供编辑/登记动作；点击/取消及live切换/畸形计数回归通过，**1 passed5.2s**（`next127-conversion-discovery-select-count`）。本轮仅补验收断言，无生产行为改动。
- **旧版候选资源ID白名单（`39719b85a`，旧版函数VM隔离）**：发现原只对`resource_id`清洗非法字符后拼onclick，`other.resource`→`otherresource`可能编辑别个资源。现仅ID完全匹配 `^[A-Za-z0-9_-]+$`且selectable才渲染“选用并核验编辑”，非法身份不提供编辑动作（无保存/纠正）。VM fixture增selectable非法ID候选，断言HTML只1个合法editDeployResource('local-rk')，不含other调用；连同旧卡/表单5 passed，node --check通过。未其他入口ID允许字符专项。
- **live远程响应边界验证（`16ef58fe6`，LOCALLY_VERIFIED）**：补provider级测试：HTTP200但content 65537 bytes→ValueError过大；HTTP200合法大小但server不是mc-deploy-server→ValueError身份无效；不产生候选。全部discovery+remote health **11 passed0.82s**。本轮测试补充无生产改动；真实远程/TLS未验。
- **live远程元数据完整性（`50cf3897e`，LOCALLY_VERIFIED）**：TDD红反例：remote metadata ok/read_only/server但environment={}仍生成显示空身份候选。现`_remote_runtime_candidate`要求environment.python_executable/python_version/machine均为非空字符串，缺任一抛“元数据不完整：缺少运行环境身份”，被discover捕获为remote_runtime_unreadable局部failure，不生成live候选，缓存候选保留。discovery+remote health **11 passed0.66s**。未真实远程/TLS。
- **live远端包元数据白名单（`1bd424819`，LOCALLY_VERIFIED）**：live response environment.packages若含任意未知键/对象值会被拼入reason造成不可信内容/泄漏。现仅允许rknn-toolkit2/ultralytics/paddlepaddle/tensorrt且值为非空字符串（截80chars），未知键与非字符串值丢弃；测试恶意unknown key/value/nested对象不出现响应而合法rknn-toolkit2版本仍列，discovery+health **11 passed0.85s**。未真实远程/日志审计。
- **环境引用脱路径（`516761eaf`，LOCALLY_VERIFIED）**：之前本机/远程/Agent候选environment_id直接回显绝对解释器/资源路径，可能给未授权者内部路径。现实体稳定不可逆哈希：resource_env_/agent_env_/local_python_/remote_python_+sha256前16；仍可按environment_id筛同环境，不暴露raw path（display_name/version/machine/package仍展示）。API tests改为先取ref再筛，断言prefix & raw paths不在result；**11 passed0.80s**。candidate_id也hash无raw。未做真实权限/日志审计。
- **远程发现HTTP路由鉴权覆盖（`0ee590186`，LOCALLY_VERIFIED）**：此前仅直接调用readonly_discovery函数，未验证FastAPI注册/X-API-Key。新增TestClient用例：缺header GET /api/deploy/discovery→401；正确X-API-Key→200且ok/read_only/scope server_runtime、空目标/芯片矩阵、explicit_detection_required；detect_tools若调用即fail证明只读不触重探；响应text无fixture-key/api_key。remote health/discovery单元 **3 passed0.27s**。本轮测试补充无生产改动；未真实网络。
- **Round47集中最终定向回归**：后端 discovery+remote health+deploy secrets+resource detection **22 passed1.23s**；真实Chrome conversion create证据门控/discovery/环境检测/Agent能力/资源编辑器 **7 passed22.3s**（证据`next127-round47-final-discovery`）；旧版 card/discovery/表单 VM **5 passed** + node --check。无新生产改动，证明本轮系列改动互相兼容。仍未真实SDK/硬件/完整全站验收，Goal仍active。
- **合并接续指令 P0-1 实际修复（`b5d6d8417`）**：`_may_probe_remote_live`在provider前预筛，仅live_remote且mode空/remote、资源匹配、无node/environment/chip/precision/非python kind才发请求；R1/R2测试mode local/agent=0调用、R1或R2限一、chip反查=0。API节点registry仅mode空/agent且无resource_id才读取；本地读取不实例化节点；registry异常返回agent_registry_unreadable局部failure不丢local/host。Vue local/agent disabled且自动重置live；旧static同守卫且request body强制不带live。后端discovery tests **12 passed0.79s**；Chrome discovery1 passed6.3s（`next127-p01-scope`），旧VM5 passed，build通过。未真实权限中间件/多轮并发；**app远程流式读取未改**。
- **合并指令 P0-2 Agent精度/时效首片（`2cc6b43f1`）**：v66 `_agent_candidates`不再硬编码fp16/int8：按显式chip_capabilities或supported_precisions与平台策略{fp16,int8}交集；缺证据→not_checked/precision_not_reported/selectable false；SDK checked_at/runtime checked_at优先last_heartbeat_at，缺失无效→agent_report_time_missing、>TTL→expired/agent_report_expired；ONNX候选同样时效。app `_detect_agent_deploy_resource` reads explicit supported_precisions if list, only intersects policy; old agents w/o field仍平台策略fallback并标 `precision_source=platform_policy_rknn`, not measured. API `test_conversion_environment_discovery.py` **12 passed0.79s**。未修 `_resource_state` 无效时间/error/RKNN缺芯片版本仍available、未修华为detected_soc_versions、未全笛卡尔积审计、未P0-3前端失败后旧候选。
- **P0-3 首片：Vue旧候选失败后不得进入编辑（`d922dfb2f`）**：发现结果记录请求签名；读取中/错误/查询变化/资源列表变化(保存或检测后load)均取消/禁用候选；`discoveryCandidateActive`要求fresh signature、available、selectable、expires_at未过期，chooseDiscoveredResource与按钮禁用同校验；旧候选保留查看但失败重读时禁用。真实Chrome `native-conversion-discovery.spec.ts`：同条件首读成功→强制503→旧候选仍显示但“选用并核验编辑”disabled→再次成功恢复enabled→打开编辑；原live toggle、畸形计数、取消零写回归保持，**1 passed6.0s**（`next127-p03-stale3`），build通过（首建mode类型窄化修复后通过）。**仅Vue首片**：尚未服务端保存前重核、旧static项目/计数/响应身份校验；普通编辑与已登记资源未统一禁用/备注编辑边界未全验。
- **P0-3 旧版响应完整性（`492d71301`，VM真实函数隔离）**：旧static只验ok/read_only/数组，错项目/计数不符/重复候选仍可选。现验project_id===pid()、total/matched安全整数且matched=items.length<=total<=200、五状态counts与items相符、candidate_id唯一、state enum/arrays/selectable仅available/expires_at可解析；不合法抛“只读发现响应身份或计数无效”替代输出，旧选用按钮消失。现有VM响应补project_id/counts（非放宽）；新增错project、matched1/items2、counts available1/items2都拒绝且无选用按钮，合法2项/3总数/1失败保真，旧卡/表单总 **5 passed**，node --check。未完整旧版浏览器/保存前服务重核。
- **P0-2 资源权威状态口径（`05f28eacd`，LOCALLY_VERIFIED）**：v66 `_resource_state` 只读复制资源检测判定：active checking（config_key+lease+owner alive）→checking；config变更→not_checked；detection_error→failed/detection_failed带原文；env指纹变化/TTL→expired；失效checking→expired interrupted；缺/无效时间→not_checked checked_time_invalid（不再把status ready直接available）。`_from_resource`补齐证据门控：RKNN需版本+芯片+有效精度，Sophon需版本+chip_capabilities，Ascend从detected_soc_versions/remote tools soc_versions 恢复芯片并按平台fp16/fp32；ready但证据缺→not_checked capability_evidence_incomplete。测试新增 invalid-time、detection_error、RKNN缺芯片/缺版本、Ascend只detected_soc_versions仍available矩阵；旧redaction fixture补version；discovery **13 passed0.92s**。未全量覆盖sophon复杂策略/其它kind；发现仍未调用会写缓存observe。
- **P0-1 live远程有界流式读取（`69b8f6328`，LOCALLY_VERIFIED）**：`_read_only_remote_conversion_metadata`改requests.get(stream=True,allow_redirects=False,timeout=(3,8))；仅HTTP200后`iter_content(chunk_size=8192)`逐块累计，>65536立即ValueError过大不读取余体；finally调用close。不访问response.content/.json预读；fake Response content属性访问即AssertionError验证。保留JSON解析/server/read_only/ok/64K/secret-only-header/URL校验。测试更新fake响应为iter_content/close，默认/live/失败均通过，**13 passed0.83s**。未改总时限（仍每阶段3/8）、并发上限、权限中间件；未真实远程。
- **P0-2 app检测层精度证据验证（`e34c01b9e`）**：补实际`_detect_agent_deploy_resource`红口回归：节点runtime明确supported_precisions=['fp16']+rk3588时结果只列fp16、不含int8，agent_nodes同精度且evidence=agent_report。该1 passed0.12s。本轮测试补强无生产改动；非索能资源全局精度笛卡尔积、旧Agent平台策略标签与真实节点校验仍未全完成。
- **P0-2 多芯片防笛卡尔积（`a976206a1`，LOCALLY_VERIFIED）**：`_from_resource`对非Sophon/Ascend资源若多芯片且只给工具级supported_precisions，不再把全部精度复制每芯片；各芯片保留但precision=[]、state=not_checked/capability_evidence_incomplete（tool_level_precision_needs_chip_evidence），不能命中具体精度反查。显式通用chip_capabilities/precision_capabilities逐芯片矩阵时按各自精度与平台策略交集；单芯片保留原工具精度。测试新增双芯片无映射→not_checked空精度、显式rk3588/fp16+rk3576/int8矩阵→available对应精度；discovery **14 passed0.87s**。未覆盖其它kind/平台策略矩阵/前端预期调整。
- **P0-2 ConversionCreate 前端同源门控（`0a7b7bf77`，Chrome LOCALLY_VERIFIED）**：types补chip_capabilities/precision_capabilities；resourceBlockReason消费当前chip的显式矩阵，多芯片且仅全局精度的非Agent资源禁用并示“缺少逐芯片证据”，显式矩阵当前chip精度取该 chip 的值，Agent节点既有交集不变。Chrome resource evidence用例新增多芯片全局资源disabled、显式rk/fp16+other/int8在选rk时enabled，切INT8后仅显式证据资源被禁用原精度；连同原过期/Agent/旧兼容 **1 passed8.2s**（`next127-p02-front-matrix`），build通过。未其它kind全策略/旧版创建precise映射。
- **P0-2 Sophon能力推导对齐（`8df7aa55a`，LOCALLY_VERIFIED）**：v66 `_from_resource`之前仅读`sophon_probe.chip_capabilities`，旧probe只有decl/accepted fields时误空。现复用纯函数`sophon_chip_capabilities(probe)`（resident/remote tools.sophon fallback），显式probe matrix按原权威规则收窄精度；旧式probe `supported_chips/supported_precisions`也能得到bm1688 fp16可用。discovery全量 **14 passed0.90s**。纯函数无探测/缓存写；未真实Sophon SDK、复杂策略全套。
- **P0-2 旧版多芯片精度ready门控（`3d7511bc0`，LOCALLY_VERIFIED有限）**：旧`refreshConvertResource428`仅 status/targets/detection ready，多芯片RKNN只报工具级global precisions仍可保留ready并选精度。现ready只看target==='rockchip'时：单芯片或显式chip_capabilities/precision_capabilities矩阵才可，否则排除ready（仍可显式检测，不允许转换submit）；不误伤单芯片/Sophon。旧版live suite `node --test tests/frontend/rknn-conversion-resource-live.test.mjs` **38 passed**，node --check通过。未补明确断言多芯片ready false专项/其余旧resolver合同/其它kind；本条仅代码静态覆盖，不宣称完整旧版验证。
- **P0-2 旧版合同请求前拦截（`28e98a56e`）**：新增测试发现ready排除仍可通过`refreshConvertContract428`调用resolve并用回执启用submit。现合同请求前检查target=rockchip多芯片且上报了工具级精度、无逐芯片矩阵→retire旧合同flight、清resolved、禁用submit并提示待核验；仅无精度上报资源不放宽。guard限定有supported_precisions才生效，避免破坏无精度旧测试兼容。新VM用例：多芯片global fp16/int8选chip后仍disabled；显式rk3568/fp16+rk3576/int8选rk3568后enabled。旧版live suite **36 passed**（含新例），node --check。未全其它kind/旧显式矩阵精度交叉完整验证。
- **P0-3 候选动作文案准确化（`94ae7226d`，Chrome LOCALLY_VERIFIED）**：合并指令明确禁止把“选用并核验编辑”用于仅打开普通编辑框。Vue与旧static按钮统一改为“编辑已登记资源”，仍调用原startEditing/editDeployResource；无新增权限/无保存写/不冒充保存前重核。后端旧版channels不变的`git grep 选用并核验编辑`清零（docs历史不在此）。Chrome discovery **1 passed6.2s**（`next127-p03-accurate-label`），旧VM card **3 passed**（本子集），build/node --check通过。未实现真正保存前服务端重核。
- **P0-3 保存锁内配置版本前置条件（`3fa6364b3`，LOCALLY_VERIFIED局部）**：既有v39 JSON不含候选/环境绑定，未新增持久化合同。PUT可选`If-Match`头携带config_revision，API传service `expected_revision`；服务在_DEPLOY_RESOURCES_WRITE_LOCK内、密钥/文件写入前比对当前x.config_revision，不匹配HTTP409未写本次修改。Vue DeployResource type/API saveResource带selected.config_revision，无revision旧客户端::不 header保持兼容；普通备注/显示字段更新仅非SDK changed仍可保存。Test真实client：陈旧If-Match→409且原文件bytes不变，当前rem-1→200 name更新且revision保留；旧legacy loader首次GET可能迁移inline key属既有行为。discovery+deploy_secrets **19 passed1.23s**，build通过。**仍未实现真正按候选/环境/目标/精度的服务端保存前重核或原子绑定**；If-Match只防并发配置覆盖，不能证明证据有效。
- **P0-3 Vue响应合同严格校验（`758010117`，Chrome LOCALLY_VERIFIED）**：`conversion-environment-discovery.ts` 新增验observed_at/query回显与请求query规范化字段逐项相等；要求五状态counts键齐全非负整数无未知键且等于items计数；候选全部字符串字段、source/mode/state枚举、selectable布尔且仅available可true、targets字符串数组、chip_capabilities每项chip/evidence_source字符串+precisions字符串数组、observed/expires时间合法且expires>observed；failures字段类型。Chrome模拟缺expired count、重复candidate_id、缺source、query echo不匹配均显示“转换环境发现响应身份或格式无效”且0候选；原合法/畸形matched/间歇503/live mode禁用等共 **1 passed6.4s**（`next127-p03-response-contract`），build通过。未版本分页/候选字段语义全验证、旧版未回显query。
- **P0-3 旧版query回显一致性（`6b4a7fe3a`，VM隔离）**：旧static只验项目/计数/基本候选字段但忽略服务端query回显。现要求r.query对象存在且8个规范化字段（mode默认null等）逐项等于本次请求queryBody；不一致按“身份或计数无效”拒绝且不渲染候选/编辑按钮。VM响应闭包改为按实际options.body动态回显query，原所有模式查询仍有效；新增project/counts等错误样本使用当前mode local/chip rk3588/precision fp16有效query基线，新增wrong echo chip反例拒绝。旧card/discovery/表单 **5 passed**，node --check。未旧版完整真实浏览器/其它深层候选字段。
- **P0-3 旧结果过期标识与上轮warning隔离（`ce6d445af`，Chrome LOCALLY_VERIFIED）**：Vue新增computed discoveryFresh（有result+非busy/error+signature匹配）；旧候选失败/刷新中保留查看但显示“上次成功读取(...)已失效…不可用于编辑或保存”，且旧“有N项读取不完整；其余候选仍可使用”warning仅fresh时显示；恢复成功清除stale并恢复本轮warning。真实Chrome首读部分失败→强制503→错误提示同时无旧其余候选warning、有stale time状态、按钮disabled→重读成功warning回归/无stale/按钮enabled；含原query/计数/慢等 **1 passed8.0s**（`next127-p03-stale-label`），build通过。未首次部分失败warn仅本轮全链路/旧版保留清单标注。
- **P0-3 慢/快发现竞态验证（`c0d955e9d`，Chrome验证）**：实际useReadScope已有cancel旧AbortController且仅 `!signal.aborted` apply/error保护。新增Chrome：查询race延迟500ms→仍读取中改回rk3588取消→发快查成功3候选→等800ms迟到老响应→仍3候选/enable/无invalid错误且query最后rk3588；确认旧慢结果不覆盖新结果。原部分失败/stale/query校验/live/取消零写回归 **1 passed6.7s**（`next127-p03-slow-race2`）。本轮仅测试补强无生产改动；旧static慢快/重开/跨项目未同等验证。
- **P0-3 切项目清旧发现（`dc6bb6121`，Chrome LOCALLY_VERIFIED）**：Vue补watch(props.projectId)→cancel discovery、discovery/signature清空、actionError清空、非保存时关闭editor/selected。真实Chrome在同组件由项目p切q（路由复用时旧3候选）后验证候选0、无旧匹配统计、无编辑按钮；路径handler按实际projectId回显项目/query。同一long用例原慢读/stale/response contract/live/local等 **1 passed8.1s**（`next127-p03-project-switch`），build。未旧static切项目/关闭实际Chrome/新项目资源在途竞态专项。
- **P0-3 检测/删除/保存动作起始即失效（`0b93d3630`，LOCALLY_VERIFIED相关回归）**：新增`invalidateDiscovery()`集中cancel+clear；save成功回执后、removeResource发起前、check(start/read)发起前、detectLocal发起前调用，避免动作await期间旧发现仍可点；watch查询/resources/project沿用helper。Chrome discovery+environment detection **4 passed12.6s**（`next127-p03-action-invalidates`），build。尚未专项Chrome等待慢detect/保存fail rollback显示旧候选的断言；服务端真实能力重核仍未实现。
- **P0-3 慢检测在途即时失效真实Chrome（`306d20b23`）**：旧discovery测试资源行点击“检测”发start（isolated route延迟300ms返回checking）；点击后候选立即0，等350ms检测回执完成仍0（不自动以旧候选恢复）；该次唯一业务写准确记录POST `/api/v39/deploy/resources/local-rk/detect/start`，其余读取或打开/取消编辑零写。包含旧慢/切项目/stale/response contract **1 passed7.6s**（`next127-p03-detect-invalid`）。仅验证立即失效，未验证失败rollback/新发现并读。
- **双端工具链筛选（`d8d935297`，Chrome LOCALLY_VERIFIED）**：Vue discoveryKind ref/select“按工具链发现”（RKNN/Sophon/Ascend/ONNX），入load query、fresh signature、active signature、watch取消清旧；旧static同添deployDiscoveryKind&query.kind。后端既有kind筛选复用。Chrome选择RKNN清旧→读取query `{mode:'local',kind:'rockchip',chip:'rk3588'}`/3候选，随后切项目清空；旧VM新增kind请求体`mode local,kind rockchip,chip rk3588,precision fp16`且响应动态echo；Chrome1 passed8.2s（`next127-discovery-kind`），旧卡片/发现/表单VM3 passed，build/nodecheck。未版本更细筛选/工具链多版本列表、全部kind选项（paddle等未放选择项）。
- **SDK版本筛选与回显（`0869fc5b4`，backend+Vue/legacy VM+Chrome LOCALLY_VERIFIED）**：Req新增sdk_version max80；_matches按candidate.sdk_version不区分大小写精确过滤；Vue API expectedQuery/query echo加sdk_version；Vue discoverySdkVersion输入入query/signatures/watch；旧static input deployDiscoverySdkVersion&sdk trim入query、expected echo加该字段。Chrome输入2.3.2清旧→读取body sdk_version→响应3候选；旧VM新增精确body order mode,kind,sdk_version,chip,precision且动态echo；API agent version2.3.2 all match/9.9.9 zero。backend discovery **16 passed1.04s**，Chrome **1 passed8.7s**（`next127-discovery-sdk-version`），旧VM3 passed，build。未按版本多环境完整清单、分页，真实SDK版本检测无。
- **有界发现分页（`ffae06504`，backend+validators LOCALLY_VERIFIED，Vue翻页仅实现未专项Chrome）**：Req limit默认100范围1..200、offset>=0≤1e6；响应matched保留总匹配、total总候选、items为当前页、page{limit,offset,returned,has_more}、counts按当前页；新增API test agent mode limit1 offset0 first page has_more true、offset3尾页false，matched总4，页面candidate不同；Vue与旧static校验page算术/尾页returned=min(limit,matched-offset)/returned=items length/has_more一致、query echo limit/offset默认；Vue新增discoveryOffset、上一页/下一页按钮、筛选变更重置offset、offset入签名。Chrome既有分页mock返回正常；旧VM3 passed。完整discovery全量在page引入后先前16 passed0.95s、paging test单独1 passed；未真实>200压力/分页Chrome按钮点击/旧版翻页按钮；无截断丢失数据且页外候选需显式翻页。
- **旧版分页按钮（`6c505c525`，legacy VM隔离）**：static window._conversionDiscoveryOffset筛选/clear重置0，read仅offset>0入query.offset（默认limit不显式）；结果页脚“当前页显示n条偏移/每页”+上一页（offset>0）/下一页（has_more）按钮，onclick更新offset后调同一只读read；成功首页/尾页VM构造100条合法同源候选验证按钮文本/offset请求/尾页无下一页，筛选clear重置；旧VM3 passed，node --check。未旧版真实Chrome分页点击/>200压力；Vue翻页按钮仍仅实现未专项Chrome。
- **Vue分页真实Chrome修复（`0b05143f8`）**：红例点下一页未发offset因按钮只改ref未read且fresh签名缺offset，单独watch还会抢取消新请求。现changeDiscoveryPage设置offset→invalidateDiscovery→loadDiscovery；fresh/active签名均包含offset，去除独立watch；页size仍服务端默认100，offset>0入query。Chrome mock按offset100返回尾页1条/首页100条：下一页body offset100、候选1/当前页显示1偏移100、上一页回offset0/候选100；原query/live/slow/stale/切项目全回归 **1 passed8.6s**（`next127-discovery-paging-ui2`），build。未实际>200压力/旧版真实Chrome。
- **受控多解释器静态清单首片（`18eb5458e`，LOCALLY_VERIFIED单测）**：新增`MC_CONVERSION_PYTHON_EXECUTABLES`显式授权清单（os.pathsep分隔，仅绝对存在文件，最多16，去重当前解释器）；不扫描整机、不执行任何解释器/进程、不读SDK。仅静态读取每个venv相邻`pyvenv.cfg` version/version_info，生成各独立 local_python_哈希环境candidate（configured_python_metadata；state not_checked/selectable false/targets空/sdk_version空；display不露路径）；相对/不存在被忽略，异常局部failure。test双环境同版本3.10.12生成2独立candidate/environment_id、状态不可执行、raw路径/文件内容不出现。Vue/旧static kind选项补Python 环境；build/nodecheck。未容器清单、未真实授权解释器运行/版本命令验证、清单缺失范围UI文案/来源预算未完成；环境变量需实际运维配置而非本机扫描。
- **寒武纪未适配目标独立表达（`cf0ba0af5`，backend+Vue/legacy LOCALLY_VERIFIED）**：只读结果新增target_notices由CONVERSION_TEMPLATES中implemented=false派生（当前含寒武纪/华为待适配），每条template_id/name/state=unavailable/reason_code=not_adapted/reason明确未适配、无非执行候选、未真实探测/转换。不创建cambricon候选也不启用；Vue result类型+validator必校验notices结构并在discovery role=note显示“寒武纪（待适配） · 尚未适配转换执行；未进行真实探测或转换”，旧static渲染同提示。Chrome mock notice可见且无cambricon候选动作；原发现全回归1 passed8.8s（`next127-disapproved-notice`），targeted API paging notice无cambricon候选，build/nodecheck。未MagicMind/MLU370-S4真实探测/执行/板端；仅候选/原因边界表达，无可信现场清单来源接入。
- **来源限定只读重试后端（`6f4722af8`，backend LOCALLY_VERIFIED；UI重试按钮未接）**：Req新增source max40；discover仅运行对应source：resources/resource_file映射读取，remote_runtime只live provider（live predicate要求source空或remote_runtime），agent/agent_registry只节点候选，local_runtime只host/configured解释器；保留原查询过滤。测试source=resources live仍provider0且只有注册缓存候选、source=remote_runtime只调用一次provider且只live候选、source=local_runtime不触remote/node。verify echo types/mocks补source，Chrome原全回归1 passed8.9s（`next127-source-echo`），旧VM3，build。**未添加UI每项失败重试/合并**；`source=remote_runtime`若raw坏行仍可能出现resources failure需后续收紧；agent_registry source未独立API节点provider验证。
- **Vue每失败来源重试（`c69af4cf0`，Chrome LOCALLY_VERIFIED）**：discovery失败列表展示中文source/code/message，每项“重试此来源”按钮；retryDiscoveryFailure保留当前过滤条件(func)加failure.source/resource_id/node_id，只调同只读API，独有read key loading/error不遮其他。成功移除该项失败并notice“来源重试成功，请重新读取环境信息刷新候选。”；仍失败替换该项为真实新failure；不直接混改matched/total/counts/page或候选，提示用户显式重读（避免无依据计数）；check identity old object/signature before applying。Chrome mock resource failure重试请求含chip rk3588/source resources/resource_id broken→失败清、notice可见、原3候选不动，随后原失败/慢读/分页等全回归 **1 passed9.2s**（`next127-p01-retry-ui4`），build。未合并新成功候选入视图、无独立重试旧static、source remote_runtime坏行failure范围/agent_registry API重试未专项。
- **Source重试失败来源/节点懒读修正（`0c9fe5b1a`，backend targeted）**：discover循环resource_scope条件化，source=remote_runtime遇raw坏行不再附带resources failure；API needs_nodes按source优先（仅agent/agent_registry才取节点；source=local_runtime/resources不取），registry异常source在agent重试归agent、agent_registry重试归agent_registry，UI精确替换失败。test：remote_runtime坏行→只有live候选无resources failure；API source=local_runtime无需registry返回host；source=resources不触registry；source=agent/agent_registry RaisesRepository→匹配来源unavailable failure。targeted2 passed0.60s。未UI重试agent registry Chrome、未重新全量。
- **读取范围/缺失配置透明化（`56045c8fb`，backend+Vue LOCALLY_VERIFIED）**：响应新增scope{resources_snapshot,agent_registry,local_runtime,configured_python,live_remote}，值read/not_requested/unavailable/not_configured/no_target；discover按source、snapshot读取结果、live_attempted、显式MC_CONVERSION_PYTHON_EXECUTABLES配置如实标记；API按needs_nodes/node_failure覆盖registry状态。Vue validator可选scope只允许5值×5来源，页面显示中文“读取范围：资源快照已读取 · Agent注册表… · 当前宿主… · 授权解释器清单未配置授权清单 · 远程元数据本次未请求”。Chrome mock验证未配置清单不冒充已读/无安装；原discovery全回归 **1 passed9.0s**（`next127-scope-status`），build。旧static无scope文案；backend scope各source状值未逐组合断言。
- **旧版读取范围摘要（`57f481477`，legacy VM隔离）**：static发现结果render新增同一scope五源中文摘要；未配置解释器清单明确“未配置授权清单”，不显示成已读或无环境；target_notices/paging/原有状态共存。VM fixture加scope断言“读取范围：资源快照已读取...授权解释器清单未配置授权清单...远程元数据本次未请求”；旧VM3 passed，node --check。未旧版真实Chrome/pyvenv实际配置时scope read文案未VM覆盖。
- **本地/Agent来源重试不读资源快照（`944bc0f7b`，backend targeted）**：discover仅source空/resources/resource_file/remote_runtime读取资源快照；source local_runtime/agent不再触碰（坏）资源文件，scope.resources_snapshot=not_requested。测试在坏raw '{broken'、source=local_runtime仍能读宿主且无resources failure；原有source范围/坏行测试2 passed0.54s。修正scope将remote_runtime快照读取也计为requested而非误报not_requested。未UI scope状态每组合/旧static重试。
- **保存锁内发现候选重核首片（`6d2e3f28c`，backend LOCALLY_VERIFIED；UI true-save Chrome未专项）**：v39 PUT新增可选头`X-Conversion-Discovery-Candidate`（不落库不改JSON；旧客户端/普通手工编辑不带保持兼容）。service写锁内、任何密钥/文件写前：若携带且SDK配置changed→409旧证据不得沿用；否则用当前saved x行只读重算discover，要求candidate_id匹配、state available、selectable true、resource_id同，否则409未写。Vue保存从发现候选打开编辑器时保留selectedCandidateId并发送header；普通startEditing清空候选ID。Test真实client clean local fixture：错candidate→409文件未变；config变更带旧candidate→409未变；candidate+If-Match仅备注改→200成功。discovery全量19 passed1.17s，build。**仍为可选声明绑定**：不带header旧客户端可走v39原合同，手工修改新配置仍原行为；未持久化绑定/权限/环境具体契约，未来正式强制绑定需审批；无Chrome真实保存header断言。
- **候选绑定保存真实Chrome（`782d5a18f`，测试补强）**：发现候选编辑框填备注并点保存，断言实际PUT header（大小写归一）If-Match=loc-1、X-Conversion-Discovery-Candidate=ce_local_0，body备注变更，保存回执后dialog关闭、资源reload触发旧发现清空。先失败因mock detection响应漏config_revision导致资源快照修订丢失，补mock保留config_revision（真实API契约），非生产放宽。原全Chrome回归含分页/慢读/失败重试等 **1 passed9.1s**（`next127-candidate-save-ui4`）。仅mock后端，不真实生产保存。
- **候选绑定409真实UI恢复（`895fb5dc0`，Chrome验证补强）**：候选中选local-rk后改Python路径→PUT带两绑定头mock返回真实409 detail→editor保持可见且内alert显示“配置变更不能沿用”→取消后候选仍100→再从候选打开仅改备注→PUT headers If-Match/loc及candidate=ce_local_0成功→dialog关闭发现清空。当前只验证mock回执，未真实后端UI联调；普通手工编辑不带candidate头的Chrome反向断言未补（服务client测试已有）。原全发现用例 **1 passed9.9s**（`next127-candidate-save-conflict`）。本轮仅测试补强无生产改动。
- **Agent候选→新增资源草稿首片（`774120950`，Chrome LOCALLY_VERIFIED）**：Vue对selectable且无resource_id的Agent候选提供“基于此候选新增资源”，预填 name=“节点甲 的转换资源”、kind=候选工具链(rockchip/onnx)、mode=agent、remark空，经既有editor POST保存路径（不锁定node_id/不写节点池/不冒充已登记）；selectedCandidateId清空（POST无绑定头）。ResourceEditor title按resource?.id区分新增/编辑，避免有id空草稿误显示编辑。Chrome断言按钮1、dialog标题“新增部署资源”、名称预填、运行位置显示服务节点Agent，取消零写；全discovery **1 passed10.5s**（`next127-agent-candidate-create`），build。仅打开/取消未实际提交POST/保存后行为；local/remote候选仍编辑已登记；未支持从未登记本机Python候选直接创建。
- **Agent草稿真实POST保存Chrome（`277ddf768`，测试补强+夹具）**：在候选保存、重读3候选后打开Agent草稿填备注保存；实际POST body仅`{name:'节点甲 的转换资源',kind:'rockchip',mode:'agent',remark:'Agent候选草稿保存'}`，无node-a/node_id/候选头/If-Match，不冒充节点锁定。mock回执agent-new-1 unchecked/not_checked；dialog关闭、资源reload后发现清空。唯一写列表精确新增POST /api/v39/deploy/resources；原全发现回归 **1 passed11.0s**（`next127-agent-candidate-save`）。仅mock backend未真实保存/未验证POST后新行出现/需再检测UI；不声称新建已可用。
- **旧版Agent候选新增草稿入口（`97f9edb52`，legacy VM）**：static成功结果暂存lastResult，clear置null；每个selectable+available Agent候选显示“基于此候选新增资源”，openDiscoveryAgentResourceDraft(index)校验后调用原openDeployResourceModal(draft)（新增可传draft默认{}）；draft只name/kind/mode=agent/remark空，不含node_id。无效/非Agent候选拒绝toast。VM新增agent响应→button出现且无编辑登记按钮→调用函数捕获draft名称/kind/mode/remark及no node_id；旧VM3 passed，nodecheck。未旧版真实Chrome该按钮/实际POST保存/旧static普通说明当前未显示但行为不锁定。
- **受控容器静态清单首片（`39dba4575`，backend单测+Vue/legacy scope VM/Chrome）**：新增运维显式`MC_CONVERSION_CONTAINER_MANIFEST`绝对JSON文件（≤1MiB、≤32合法条目、field id/name/image/python_version，id去重，重复/非法/非对象忽略）；只静态读，不调用Docker/不启动容器/不运行SDK。每项独立container candidate，mode local、state not_checked、selectable false、targets/chip空、sdk_version空、evidence configured_container_manifest，原因明确轻量静态未确认，display只name/version/环境hash，不输出镜像名/path。读取异常local_runtime局部configured_container_manifest_unreadable，scope configured_containers区分read/not_configured/unavailable/not_requested；Vue/legacy scope显示容器清单，validator必须含该key。test两容器同版本不同镜像→2 independent environment_id/hash，隐藏private image/temp path；Chrome发现原回归 **1 passed10.7s**（`next127-container-scope`），旧VM3，build。**未提供真实容器清单/未Docker调度/未实际容器运行验证；manifest字段为本次最小运维配置合同，若需更丰富来源需评审**。
- **容器环境筛选选项/坏清单scope（`0b0746724`，targeted）**：Vue/legacy的kind下拉新增“容器环境”value=container，仅过滤已配置静态候选，不表示可执行工具链；Python选项同样保留。backend test对坏JSON manifest追加断言：scope.configured_containers=unavailable、configured_container_manifest_unreadable局部failure、无container候选；targeted1 passed0.21s，build/nodecheck。未真实清单筛选Chrome/容器kind后端筛选断言。
- **v66项目授权前置（`69932f11c`，backend targeted）**：E2E middleware已有全局登录守卫；此前v66 only project_id字符串未用现成helper。router factory可选project_authorizer；app注入lambda `_authorize_business_file_project`（延迟解析避免定义顺序）在provider前执行，现有项目命名/列表存在/规范404语义复用。test bad.project路径→404“无权访问”不触资源/节点。未做真实非登录生产session/多用户/外部项目可见性；不新造权限模型。
- **来源重试恢复候选展示（`e629192e2`，Chrome LOCALLY_VERIFIED）**：retry成功且result.items有候选时，Vue新增独立`discoveryRecovered`区（aria=来源重试恢复的候选）显示序号/name/mode/kind/state/SDK/targets/chip精度/时间，非selectable不操作；selectable+resource_id提供编辑按钮调用原choose（fresh main签名仍校验）。仅新增不重复ID，主列表/matched/total/counts/page保持不动；新一次loadDiscovery或invalidate清空恢复区。Notice改“已展示恢复候选；主列表计数保持不变”。Chrome mock resources broken重试返回ce_recovered：主3候选仍3、恢复区1、两个编辑入口分属主列表/恢复区，原失败清/后听说重读/分页/保存等全流程 **1 passed10.5s**（`next127-retry-recovered2`），build。恢复候选未计入主统计/分页，用户仍可显式重读统一；旧static无恢复区。
- **新建Agent候选保存前服务端重核（`843200a0b`，backend22 passed+Vue Chrome）**：POST /api/v39/deploy/resources新增可选X-Conversion-Discovery-Candidate；service在任何密钥/文件写前按payload mode/kind读取当前Agent节点发现（只读，ServiceNodeRepository.list_public），candidate_id须匹配且state available/selectable/mode-kind一致，否则409未写。Vue startNewFromDiscoveryCandidate保留candidate_id，api saveResource既有id才If-Match，但expectedCandidate对POST也发送；手工新增不带保持兼容。Test clean fixture valid/invalid：坏candidate→409文件不变；有效节点candidate→200 new Agent row无node_id，资源数增4；过程中修复上轮授权后测试基座p未授权→全套404的回归：pytest autouse fixture仅隔离项目p授权替身，生产helper不放宽，invalid bad.project仍404。discovery全量 **22 passed1.36s**，build；Chrome Agent草稿真实POST现带x-conversion-discovery-candidate=ce_node且无If-Match，原全流程 **1 passed10.9s**（next127-new-agent-bound-save）。仍可选声明绑定，旧客户端无头兼容；非Agent新建/本地未登记候选不走；未true browser+backend联调生产。
- **Agent重核依赖不可用语义（`40d4ea34e`，backend targeted）**：POST candidate-bound新建中ServiceNodeRepository.list_public抛异常此前未捕获→500。现捕获在写前HTTP409“无法核验Agent节点发现证据，未写入本次修改，请稍后重试。”。测试成功建后monkeypatch RaiseNodes，用相同候选/不同name提交→409 detail正确，file bytes unchanged。targeted1 passed0.75s。未前端Chrome该409展示/重试；普通POST不验证registry不受影响。
- **V4 #31 节点卡片键盘选择首片（`cc12ef2df`，Chrome LOCALLY_VERIFIED）**：原ServiceNodeCard无tabindex/键盘选择，操作Node只能下拉。现卡片可聚焦、点击/Enter/Space只emit select更新既有actionNode（不执行连接/删除/轮换）；aria-current=true仅选中，selected样式focus-visible；独立操作按钮仍需自身聚焦激活。native-service-nodes真实Chrome在聚焦卡片Enter后断言aria-current/操作下拉显示节点/删除按钮enabled、Space亦保持，之后原删除取消零写等整用例 **1 passed6.0s**（`next127-v4-31-node-keyboard`），build。未全keyboard Tab顺序/aria-label按钮语义/独立目视/真实节点；#31不整项关闭。
- **V4 #31 节点卡片内部交互键防冒泡（`7baec99f9`，Chrome LOCALLY_VERIFIED）**：上轮卡片@keydown.prevent捕获内部details>summary事件会阻止原生展开并误选节点；click冒泡也误选。现selectByKeyboard仅event.target===currentTarget才prevent+emit；selectByPointer从summary/button/a/input/select/textarea/label/[role=button]/[tabindex]发起直接return，只空白/文本点击选择；无相关权限/写改。Chrome先聚焦summary按Enter→详情展开persist-task-1且aria-current不在；再卡片focus Enter/Space→aria-current=true、操作下拉选中、删除enabled；原取消零写等用例 **1 passed6.7s**（`next127-v4-31-node-summary-keys3`），build。未完整Tab顺序/独立目视；#31未整项关闭。
- **V4 #20 AI审核候选互斥修复（`dce55def4`，SQLite定向通过/Postgres代码同步）**：原`needs_review`查询用review flags但正/负/unannotated/annotated/partial未排除flags，同对象会同时进待审核与正式分组。现material_repository与Postgres provider的filter均加NOT review_flags（annotation_needs_review/external_annotation_needs_review/needs_review），待审核优先于其它状态；sample_kind positive/negative仍要求正式GT状态+box guard，AI候选不再混入。API test四对象：已标注正、confirmed_empty负、plain unannotated、material_store flag AI candidate；needs_review=[ai]，unannotated=[unannotated]，annotated=[positive]，positive/negative均不含ai。`test_material_sample_kind_filters.py` **3 passed3.42s**。Postgres仅在源码同步未实际PG连接；未核销整#20：默认入口变更仍需产品确认、未见独立目视/全量分页排除回归。
- **旧版Agent草稿POST候选绑定（`95bd9168a`，legacy VM局部）**：static openDiscoveryAgentResourceDraft传item.candidate_id到openDeployResourceModal(draft,candidateId)，全局暂存仅草稿；普通新增默认清空、editDeployResource清空；saveDeployResource仅POST且暂存非空时headers加X-Conversion-Discovery-Candidate，PUT不带；成功后清暂存。VM断言openDiscoveryAgentResourceDraft传ce_agent，旧VM3 passed，nodecheck。**未实际VM/Chrome执行saveDeployResource header/旧版POST409**，无生产真实保存；不冒称已验证旧版完整保存。
- **旧版发现草稿保存header生命周期VM（`19c099a41`，测试补强）**：直接执行static `saveDeployResource`真实函数：candidate暂存ce_agent+id空→POST URL/body仅name kind mode agent remark，headers有X-Conversion-Discovery-Candidate，成功后暂存清空/close/refresh/render；id已有→PUT无candidate头；PUT成功后也清原来候选；模拟API抛409→暂存保留（可重试），refresh/render未额外调用（前两次assert refreshed2）。旧VM4 passed。仍非真实旧Chrome/服务联合，不宣称完整。
- **候选重核与配置版本原子前置（`c30eb7481`，backend targeted）**：带X-Conversion-Discovery-Candidate的PUT若缺If-Match此前仍可仅候选重核保存；现写锁内先拒绝409“候选证据保存必须同时携带资源配置版本…未写入”。Vue发现编辑本就同时发两header（Chrome已断言）；普通无候选头PUT兼容不变。Test在wrong candidate/config changed之后再证valid candidate无If-Match→409且file bytes未变，带If-Match才200。targeted2 passed0.98s。仍未强制所有旧客户端必须绑定；POST无需If-Match（无现有版本），仅按当前Agent发现重核。
- **同候选动态过期重算（`952bd6ba9`，测试补强）**：PUT候选重核成功一次后不修改candidate_id/config_revision/配置，仅把资源last_checked_at改到2000使TTL过期；再次PUT带同有效If-Match+candidate_id标题修改→服务锁内recompute state=expired→409“证据已失效或身份不符”，file bytes未变。证明非仅查ID存在，当前权威事实变化即拒。targeted2 passed0.87s；仅SQLite/文件隔离，未真实时钟等待/外部并发。
- **Vue发现空态/失败态区分（`b5541b733`，Chrome LOCALLY_VERIFIED）**：删除“读取失败、无候选和未匹配分别处理”开发文案。discoveryEmptyText按当前结果区分：matched>0但当前页0→回上一页/重读；total0且有failure→本次读取失败请重试、不自动检测/登记；有筛选且total>0 matched0→筛选无匹配并显示“清除筛选”按钮reset所有过滤/live/offset；total0无failure→当前读取范围未发现候选，未配置≠未安装；其它空态独立。部分失败仍保留成功候选。Chrome mock empty-filter/no-candidates/all-failed三种有效响应验证不同文案、清除筛选后chip清空、全失败failure原因/重试仍正常；原重试恢复/分页/保存绑定/慢读等全流程 **1 passed11.7s**（`next127-discovery-empty-states`），build。旧static未同步空态区分；未真实权限拒绝/超时浏览器实测。
- **旧版发现空态/失败态区分（`d84dd3840`，legacy VM）**：static read按items/matched/total/failures/hasFilters输出同口径中文；筛选无匹配出“清除筛选”按钮resetConversionDiscoveryFilters清空5字段/live/offset后read；total0+failure说明读取失败并保留failure；total0无failure说明范围未发现/未配置≠未安装。首次测试捕获新增hasFilters误引用未定义live→局部ReferenceError，改直接读checkbox后VM4 passed，nodecheck。VM新增筛选无匹配响应显示专属说明与reset onclick、不显示范围未发现；旧save header等回归保持。未真实旧Chrome/清筛选实际点击运行/全失败旧VM。
- **转换资源工具栏重复标题清理（`fc877af2d`，Chrome LOCALLY_VERIFIED）**：合并指令指出现状重复标题；page-toolbar内额外`<p>转换资源</p>`与页面/标签标题重复，删除该P，保留`aria-label=转换资源操作`与全部environment-actions（刷新/检测本机/新增资源），未改任何动作/归属。Chrome断言`.page-toolbar > p`含转换资源计数0；原 discovery完整流程 **1 passed10.6s**（`next127-resource-duplicate-title`），build。未重排长卡片/9统计块/常驻发现区（需按已确认布局，未擅改）；未独立视觉/真实缩放。
- **发现候选中文工具链/证据/本地时间（`125f1fde5`，Chrome LOCALLY_VERIFIED + legacy VM）**：Vue/旧static新增kind中文表（RKNN/Sophon/Ascend/ONNX/TensorRT/Ultralytics/Paddle/Python/容器等）、evidence中文表（本机已登记检测/远程已登记响应/宿主元数据/授权解释器/容器清单/远端只读/Agent上报/SDK检测等）；主文案显示中文，原始kind/evidence/ISO时间保留在title可查；读取时间/失效旧时间显示本地化，缺失显示未记录/不可解析。disabled/unknown fallback“其它工具链/其它证据来源”。Chrome断言主列表与恢复候选均中文+raw title保留；旧VM断言中文与title。全Chrome回归 **1 passed10.2s**（`next127-discovery-cn-labels2`），旧VM4 passed，build/nodecheck。未翻译所有state/reason code、failure.code仍原始；未独立视觉/时区真实用户验证。
- **发现失败项中文标签与下一步（`6cb24e30e`，Chrome LOCALLY_VERIFIED）**：Vue failure显示中文化code（资源快照不可读/格式无效/单条资源配置无效/远端只读失败/Agent注册表不可读/节点上报无效/宿主/授权解释器/容器清单等，未知回退“读取来源未完成”），保留raw code在title和原始代码小字；每项显示下一步（按code给具体排查方向，未知回退查看原始原因后只重试来源）。已有来源中文/原因message/仅重试此来源不变。Chrome针对resource_candidate_invalid断言中文主标签、下一步文案、title raw；全发现流程 **1 passed10.5s**（`next127-discovery-failure-actions`），build。旧static仍仅汇总failure未逐项列表；未浏览器全failure多code/键盘可查title。
- **旧版失败项中文/下一步详情（`baaf4babb`，legacy VM）**：static read汇总下新增逐failure列表：中文source（未知回退未知来源）、中文code主标签（未知回退读取来源未完成）title保留raw code、实际message、按code下一步建议、原始代码小字；原“有N项读取不完整；其余候选保留…”汇总文本保持。VM fixture code改真实resource_candidate_invalid并message隔离损坏行，断言中文/下一步/title。旧VM4 passed，nodecheck。**旧static仍无逐项来源重试**；未真实旧Chrome/键盘title。
- **来源重试枚举校验（`b06ad9f8e`，backend targeted）**：Req.source原任意≤40字符串，未知值被静默当作空结果。现field_validator仅允许空串(全来源)或resources/resource_file/remote_runtime/agent/agent_registry/local_runtime，其余POST→422“不支持的发现来源”，不触provider；旧请求无source保持。test新增422，targeted1 passed0.44s。未改前端类型枚举限制/旧static。
- **前端source联合类型/失败来源校验（`b57f0f46c`，Chrome LOCALLY_VERIFIED）**：conversion-environment-discovery.ts导出conversionDiscoverySources六枚举与ConversionDiscoverySource；query.source/failure.source改联合类型，result.query.source允许''；response failures每项source若有必须属于六枚，未知'not-a-source'→“转换环境发现响应身份或格式无效”且不渲染；TS build通过。Chrome新增坏failure-source反例，全discovery回归 **1 passed10.4s**（`next127-failure-source-enum`）。旧static无source UI、不做校验。
- **新建候选仅限未登记Agent（`569331111`，backend targeted）**：此前POST带X候选只校验available/selectable/mode-kind，恶意请求可用已登记local/remote的selectable候选重复创建资源。现要求新建mode=agent、candidate.resource_id为空、node_id非空，否则409未写；仍不持久化node_id/不锁节点。test刷新隔离local fixture证据→local候选selectable=true，用其ID POST local→409且file unchanged；Agent有效候选创建成功保持；原wrong candidate/registry unavailable反例保持。targeted1 passed0.67s；Vue仅提供Agent草稿无影响；未真实生产/前端显示该409。
- **Round109阶段组合回归**：backend discovery+deploy_secrets+material_sample_kind_filters+remote_health **33 passed4.35s**；Chrome conversion discovery/environment detection/create evidence/service nodes **6 passed21.4s**（`artifacts/test-runs/next127-round109-combined`）；legacy card/discovery/save header/resource location **6 passed** + node --check。Git HEAD 04e613e74，ahead516，VERSION42.24.614，保护四文件hash全部匹配且未跟踪；Goal active roundsStarted109/max128。仅本地隔离，未生产/SDK/硬件/CI。
- **Round125最终组合回归**：backend discovery+deploy_secrets+material_sample_kind_filters+remote_health **34 passed4.08s**；Chrome conversion create evidence/discovery/detection/resource editor/service nodes **7 passed26.1s**（`artifacts/test-runs/next127-round125-final`）；legacy card/discovery/header/location VM **6 passed** + node --check。未发现新回归；仅本地隔离，不构成生产、真实SDK/硬件或CI验收；Goal仍active未complete。
- **P0-1 模式共同前置范围（`e54e176d4`，backend全量）**：发现之前mode=agent仍读资源快照并计算host/configured Python/容器，随后过滤但可能带无关failure；mode=local仍读取Agent节点（API虽有懒读，direct discover也计算）。现mode_allows_resources/local/agents共同参与scope：agent不读资源/本机，local/remote不读节点（API needs_nodes也要求mode允许agent）；source与mode同时匹配才运行。坏资源快照+mode agent→matched0/failures空、scope资源/本机/配置解释器/容器not_requested、agent registry read。所有原source retry/配置清单测试保持；discovery全量 **24 passed1.29s**。未矛盾source/mode返回422专项、真实权限/性能基准无。
- **source/mode矛盾过滤422（`e6caaead5`，backend全量）**：上轮known gap：agent_registry+mode=local静默空。现pydantic model_validator：resources/resource_file允许None/local/remote（remote_runtime只看远程元数据但需snapshot也兼容remote），remote_runtime允许None/remote，agent/agent_registry允许None/agent，local_runtime允许None/local；不兼容→422“发现来源与运行位置筛选不兼容”无读取。test unknown source后追加conflict→422；原fixture resources+mode agent矛盾改compatible remote resources。discovery全量 **24 passed1.23s**；前端UI重试保留原mode/source且框架合法，未Chrome显示422。
- **普通手工编辑保留Chrome（`f1a8eefa2`，测试补强）**：在候选修改配置409并取消、候选保存、Agent草稿POST完成后，从资源列表普通“编辑”入口修改Python路径+备注→PUT无X-Conversion-Discovery-Candidate、仍有If-Match loc-1、body正确保存，dialog关闭。证明候选绑定只约束发现来源编辑不永久锁死普通手工配置路径。mock handler按头区分：有candidate且config changed→409，无头手工新配置→成功。writes精确新增第5笔PUT（含此前detect、失败/成功候选PUT、Agent POST）。全Chrome **1 passed10.9s**（`next127-manual-edit-no-candidate`）。真实生产未验；普通配置保存仍按既有v39 unchecked/reset检测逻辑，新配置不会被旧证据冒充，需再检测。
- **旧版发现编辑绑定头（`b8c160283`，legacy VM）**：static发现“编辑已登记资源”按钮onclick传resource_id与安全化的candidate_id；editDeployResource(id,candidateId='')记录`_deployDiscoveryEdit={candidateId,revision:resource.config_revision}`，普通资源列表编辑不传→null。saveDeployResource PUT发现绑定存在时加X-Conversion-Discovery-Candidate和If-Match(config revision)，POST Agent草稿仍走单独draft头，成功后清暂存；普通PUT无候选/IfMatch保持。VM断言候选按钮调用带ce_1、发现编辑PUT两头存在、成功后edit清空，POST候选/失败保留，旧VM4 passed，nodecheck。未真实旧Chrome/409显示/普通列表编辑实际点击；候选ID在旧HTML安全化后服务端仍须匹配才写。
- **重复动作上下文title（`c116218c1`，Chrome LOCALLY_VERIFIED + VM）**：Vue/旧static为多条同名按钮补title：编辑已登记资源：<候选display_name>；基于<display_name>新增资源（不锁定节点）；重试<中文来源>。不改文本/可访问名、权限或点击行为，避免屏幕阅读器/悬停无法区分对象。Chrome断言主列表与恢复区edit title、Agent新建title；旧VM断言隔离候选title；旧VM4 passed，Chrome全流程 **1 passed10.6s**（`next127-discovery-action-titles`），build/nodecheck。仅title提示，未独立视觉/屏幕阅读器签审。
- **工具链筛选补全（`b31a7e332`，Chrome LOCALLY_VERIFIED）**：Vue/旧static下拉此前缺资源编辑器支持的tensorrt/ultralytics/paddle。现补NVIDIA TensorRT、Ultralytics 导出、PaddleDetection 导出（以及既有RKNN/Sophon/Ascend/ONNX/Python/容器），提交kind对应既有真实值，不改后端。Chrome断言三个option可见再选RKNN；原全发现/保存等回归 **1 passed10.9s**（`next127-discovery-all-toolchains`），build/nodecheck。旧static option仅nodecheck无Chrome/未逐kind结果断言。
- **SDK版本可选项datalist（`31d216c7a`，Chrome LOCALLY_VERIFIED）**：Vue discoveryVersionOptions累积本轮成功items非空sdk_version，项目切换清空；原SDK版本输入加native list=datalist，提示值2.3.2；用户仍可手输/清筛选。Chrome断言datalist option value，原2.3.2输入读取/清旧/查询仍通过；加list后输入ARIA role变combobox，测试随之改combobox（不是放宽）。全发现回归 **1 passed11.2s**（`next127-discovery-version-options2`），build。选项历史仅本次页面内存、不持久化跨刷新；旧static无datalist。
- **旧版SDK版本datalist建议（`ff926d709`，legacy VM）**：static SDK版本input加list=deployDiscoveryVersionOptions及空datalist；每次成功发现把items非空sdk_version去重累积，仅当节点tagName=DATALIST才更新option HTML（避免VM unknown id回退out误写结果）；筛选clear不清空建议，刷新/切换未专项重置。VM断言`_conversionDiscoveryVersions`于首次成功为2.3.2（cross-realm Array.from），旧VM4 passed，nodecheck。未真实旧Chrome/原生datalist交互/清旧建议。
- **Round118阶段组合回归**：backend discovery+deploy_secrets+material_sample_kind_filters+remote_health **34 passed4.39s**；Chrome conversion create evidence/discovery/detection/editor/service nodes **7 passed26.5s**（`artifacts/test-runs/next127-round118-combined`）；legacy card/discovery/header/location **6 passed** + nodecheck。HEAD090524b06 ahead533，VERSION42.24.614，四份保护文件hash匹配未跟踪；Goal active roundsStarted118/max128。无新增生产代码；仅本地隔离，不称整体完成。
- **旧版版本建议跨项目重置（`b435b8bea`，legacy VM）**：`_conversionDiscoveryVersions`显式记录`_conversionDiscoveryVersionsProject=pid()`；发现响应若项目变化先清空再累积items.sdk_version并更新现有DATALIST。VM初始p给2.3.2，切q响应9.9.9后断言建议仅['9.9.9']/project q，原VM4 passed，nodecheck。修复上轮明确未做的旧版切项目残留；仅VM非真实Chrome。
- **PG review flags布尔兼容性（`4bea7d251`，py_compile+SQLite回归）**：上轮#20在Postgres provider加入所有状态的`NOT review_flags`，沿用的`(payload->>'flag')::int`对JSONB布尔true/false会转换失败。现改`LOWER(COALESCE(payload->>'flag','false')) IN ('true','1')`三标志，支持boolean/1/0文本，无异常cast；SQLite branch不变。`py_compile material_postgres_repository.py`，material_sample_kind_filters **3 passed2.93s**。无真实PG连接，因此不宣称PG实跑；只修复明确SQL移植风险。
- **Vue切项目清SDK建议验证（`ff6affa60`）**：既有project watch调用invalidateDiscovery，但此前Chrome只断言候选清空，未断言`discoveryVersionOptions`。新增q页面`#discoveryVersionOptions option` count0，确认p发现2.3.2建议未带到q。原全发现流程 **1 passed10.6s**（`next127-project-version-options`）。测试补强无生产改动；旧版跨项目已VM验证。
- **来源重试恢复版本入建议（`215df7e5b`，Chrome LOCALLY_VERIFIED）**：Vue retry成功后若result.items非空，identity签名校验通过即把非空sdk_version并入discoveryVersionOptions，再展示恢复区；mock恢复ce_recovered设sdk2.3.9→datalist同时有旧2.3.2与恢复2.3.9。正常重读仍clear recovered并在成功结果更新建议；项目切换清历史。全发现回归 **1 passed11.1s**（`next127-recovered-version-suggestion`），build。旧static无恢复候选/来源重试。
- **三位置只读发现审批件（未实施）**：已提交 [CONVERSION_ENVIRONMENT_DISCOVERY_APPROVAL_PROPOSAL_20261224.md](</D:/lab/p2b2-backend/docs/architecture/CONVERSION_ENVIRONMENT_DISCOVERY_APPROVAL_PROPOSAL_20261224.md>)，列明现有auto-detect/detect写副作用、remote/Agent能力及稳定候选矩阵缺口、建议独立只读API兼容方案、权限/无持久化/无远程执行影响和请求决策。**状态待审批，未新增公共API、未改调度核心、未实现寒武纪**；获批前继续既有协议内独立修复。
- **实测**：`tests/api/test_deploy_resource_secrets.py`（新增2例+原remote health/secret 1例）**3 passed0.54s**；Vue真实Chrome新 `native-conversion-resource-editor.spec.ts` **2 passed10.6s**（remote→local/tensorrt只发当前字段无secret；remote→Agent只common；local→remote无本地路径；remote编辑改URL/vendor/mode清key；同URL留空复用；请求记录无虚构密钥值）；旧版真实static两函数在VM DOM门控harness `tests/frontend/conversion-resource-location.test.mjs` **2 passed**（remote→local/Agent、local→remote、remote改URL清key，无隐藏字段）；`node --check static/app.js`、py_compile、frontend build通过。证据 `artifacts/test-runs/next127-resource-editor-whitelist3`。尚未跑完整旧版浏览器页面/真实服务/真实设备；未验证真实凭据，未打印密钥。
- **继续点（未完成）**：统一只读发现API已获批并落首片后端，继续Schema/矩阵完善、本机多环境真实只读发现、远程服务端授权读、Agent多工具链、寒武纪候选表达、Vue/旧版前端“读取环境→选择→保存前重核”及隔离Chrome/旧Key零迁移验收；远程寒武纪执行/Agent寒武纪执行器/真实SDK硬件仍另案禁止。A/C旧缺口与原V4其余按上批状态。详见 [V4_REMEDIATION_MATRIX_20261222.md](</D:/lab/p2b2-backend/docs/architecture/V4_REMEDIATION_MATRIX_20261222.md>)新增顶层与 [EXISTING_FEATURE_PRESERVATION.md](</D:/lab/p2b2-backend/docs/architecture/EXISTING_FEATURE_PRESERVATION.md>)。

## 2026-12-24 · 127ce6369 接续批次：Sophon 数值/探针/S6、训练确认、存储导入、提示词未知回执（42.24.614）

- **基线和边界**：开工 `feature/external-algorithm-publishing` / `127ce6369b99c0e19d833925a5b77f1831e20014` 工作树干净；四份保护文件 SHA256 全匹配且未跟踪；VERSION 未改。仅本地提交，未 push，`PUSH_BLOCKED_AUTH` / `CI_NOT_VERIFIED`；无真实 SDK、转换、硬件或生产操作。
- **Sophon 数值真实性（`3e39bb3b3`）**：根因是 split BM1688 在 `model_deploy --skip_validation` 后只看 BMODEL↔TPU，且 TOP/源 ONNX 参考未绑定源输出合同；`test_result` 只有中间张量/空交集时仍写 `passed_synthetic_reference`。`sophon_numeric.compare_sophon_outputs` 先按 `source_output_contract` 校验左右阶段完整最终输出（允许匹配源合同的额外合法中间张量，拒绝缺失/歧义/重复/额外 BMODEL 输出、shape/dtype/非有限），要求实际共同张量覆盖最终输出，重跑 `npz_tool --forall --save` 并核完整报告/失败集合/文件摘要；`build_sophon` 校验 TOP 参考、输入/ONNX 摘要和 TPU 输出，分别保存 TOP↔TPU 与 BMODEL↔TPU 比较报告及同 attempt/源身份；`resume_sophon_bmodel` 重放 TOP↔TPU 并保持 FP16/FP32 隔离。证据：`tests/unit/test_sophon_numeric_integrity.py` + `test_sophon_artifact_retention.py` 最终 **44 passed**（含新增空交集/缺多输出/真实数值差异/旧报告/输入替换）；`test_sophon_conversion.py` 具名19 passed，`test_sophon_supplemental.py`具名30 passed。原阈值 `0.99,0.90`/`0.99,0.99` 与 FP16 隔离保留。无真实 SDK，`SDK_REAL_NOT_VERIFIED`。
- **Sophon SDK 能力探针（`d204b14bd`）**：根因探针把空交集/缺输出/非有限等输入完整性反例交给官方“仅比较交集”的 npz_tool，既误拒正常官方工具，又把 rc!=0 但无 CSV 的崩溃当成功。现探针只测同名同形有限值的明确相等/明显不等：正向 rc0+完整全通过 CSV，负向必须非零 rc+完整全通过张量集合的失败 CSV；崩溃/无报告/空报告/rc与报告矛盾/常成功均拒绝。空交集、缺失/重复/非法 shape/dtype/nonfinite 仍由平台 `compare_sophon_outputs` 在调用 SDK 前拒绝。真实 Chrome 不适用；`test_sophon_environment.py` 具名2 passed，`test_sophon_numeric_integrity.py` 31 passed（含新增4种探针行为），`test_sophon_supplemental.py` dated probe7 passed。
- **S6 续跑身份（`3394c07f9`）**：根因 `isDefinitiveSophonRefusal` 把全部400/409/413/422（outcome非UNKNOWN）当明确未受理；409 `CONVERSION_CREATE_IN_PROGRESS` 因此清 sessionStorage 原 request_id。现 `classifySophonRefusal` 先看结构化 code/status/outcome：400/413/422为明确拒绝；409 `CONVERSION_CREATE_IN_PROGRESS` 保留原 intent并提示服务端正在创建；409 `CONFLICT`/`HTTP_409`不自动释放，只GET原 `by-request`：pending或身份冲突保留，匹配回执接受，权威 found=false,pending=false 才允许释放；旧无 code 响应保留兼容。接收回执新增完整 `requested_params` 精确匹配、task_id/template 项目源请求资源摘要核对；提交后/核对后的迟到响应须仍属于当前 actor/project/intent。真实 Chrome `native-sophon-recovery.spec.ts` 全套 **11 passed21.8s**，新增含 409创建中保留、结构化冲突pending、权威缺失释放、错误参数/任务身份回执；截图/失败trace在 `artifacts/test-runs/next127-s6-green` 与 `next127-s6-red`/`next127-s6-evidence`；build通过。
- **P1-10 训练背景确认（`576a12780`）**：先纠正旧 `native-training.spec.ts` 死路径：此前 `derived&&variant==='frozen'` 永不可达；已移除并把负向移到可达的 mixed/frozen/fixed-zip/advanced 路径。根因 `TrainingCreate.vue` 仅部分 mutator清 `backgroundConfirmed`，标签/输出绑定等变化继承旧 true。现显式稳定业务范围身份（项目/算法/母模型/base/目标标签/输出绑定/正负与Train/Test成员及引用/摘要/split/ZIP/历史来源/排除/robustness）`flush:'sync'` watcher 失效；提交前后复核确认scope并在 `stillCurrent` 中复核；固定 ZIP 的确认布尔不再混入范围签名/预览清除，`previewFixed`只在请求体临时带当前 flag；普通队列优先级变化不清。旧预览/诊断/排除/回执/finalConfirm同步清；确认负样本回执在 scope 更新后绑定新范围。真实Chrome可达 **25 passed**（8主流程+17相邻分两批），证据截图在 `artifacts/test-runs/next127-train-evidence`（mixed/frozen cleared/reconfirmed），失败反例在 `next127-train-red`。
- **P1-13 存储导入（`264eabf56`）**：根因 `selectedScope/taskScope` 缺 dataset_yaml，YOLO a.yaml→b.yaml仍可确认；`Number(null)==0`伪造已导入0。现持久化原扫描提交 scope（同 actor/project/task 校验），`applyTask`只回填该原扫描或可信任务 `result.dataset_yaml` 解析路径，显式展示任务解析值与原请求值；当前字段与解析值或保存原请求精确匹配才 `canConfirm`，缺失/null绝不猜空值；原任务无路径时保留“再次查询原任务”并可恢复。AWAITING状态停止自动轮询，避免覆盖当前输入/禁用重试。任务 review scope（quality/external_class 名称与计数）变化清质量接受并剪除失效映射；确认响应迟到且当前范围变化不覆盖。`imported`仅接受有限非负安全整数，真实0显示0；缺失/null/空串/空白/布尔/负数/小数/非有限均由两类SUCCEEDED/PARTIAL_CHROME拒绝伪造，提示核对素材列表。真实Chrome `storage-import.spec.ts` **14 passed57.4s**；真实隔离 FastAPI+SQLite+Worker+Chrome `tests/browser/storage-import-continuous.spec.mjs` **1 passed13.0s**（`next127-storage-http-green`）；`next127-storage-yaml-green`专门YOLO/质量映射/full reload/缺失证据截图。
- **P1-14 提示词未知回执（`01de3f93f`，仅客户端防重）**：服务端 v35 prompt模板仍无 request_id/持久幂等回执，文件锁只串行；本轮不改公共API/Schema，不能宣称服务端幂等。`AiPromptSettings.vue`对新增/编辑/删除区分明确4xx拒绝与未知（网络abort、5xx、超时、无效JSON、成功响应缺/错ID）；未知时保留草稿与活动表单，按 actor/project 持久化 pending；刷新后自动恢复草稿并禁写，绝不自动重放。读取最新列表只显示提交前未知新ID/模板存在性等人工核对差异，不自动断言上次成功；必须点“结束待核验”后清 pending，保留草稿允许用户主动重新保存（同内容合法）。成功新增校验新ID不属基线，编辑校验ID一致。真实Chrome `ai-prompt-library.spec.ts` **4 passed15.0s**（含原版本/引用409、预览失效、新增提交已落盘但响应丢失→reload→不重发→显式结束→2次主动创建、缺ID、编辑/删除未知）；失败trace `next127-prompt-red`，通过证据 `next127-prompt-green`。**待独立确认的最小兼容设计**：为 `V35PromptTemplateReq`/模板记录增加非公共破坏的 `request_id` 幂等键与持久回执/原请求查询（或服务端幂等表），创建按请求ID返回同一模板、编辑/删除绑定原版本/意图；影响API请求体/记录需单独授权，当前未改。
- **Sophon BM1688 保留专项（审计/设计）**：新增 [SOPHON_BM1688_RECOVERY_DECISION_20261224.md](</D:/lab/p2b2-backend/docs/architecture/SOPHON_BM1688_RECOVERY_DECISION_20261224.md>)；审计上游三文件确认 cleanup/file_clean 删除 TPU/权重，`--debug`改变编译/保留语义且跳过cleanup不启用，`--skip_validation --debug`不选，`gen_test_input`仅源证明下配合显式test_input保留产物；R1保持、TPU_REFERENCE_MISSING不白名单；R2/R3多依赖解析/新恢复执行入口/资源治理实现均待独立审查，未改API/任务安全核心。新增合同断言保留在 `test_sophon_artifact_retention.py`。`SDK_REAL_NOT_VERIFIED` / `HARDWARE_PENDING`。
- **V4 #27 视频切帧（`9048e9d73`，LOCALLY_VERIFIED；VISUAL_NOT_VERIFIED）**：根因 `normalizeVideoTask`把缺失/null extracted_frames 归一成0，列表/摘要/详情把未知伪报0；另快速详情 A→B→A 只按当前id判回包，旧A迟到可覆盖当前A。现 `extractedFramesKnown` 严格 `typeof number && safe integer >=0`，未知显示“帧数未提供/未提供/部分帧数未提供”，真实0显示0；`openDetail`增加detailEpoch并在关闭时递增。`VideoFrameGallery` `reportedFrames`仅接受真实非负安全整数，新增跨页 keydown Esc关闭最上层、记录并关闭后恢复打开按钮焦点与原滚动容器scrollTop、保留原页；MaterialPreview原失败重试按同imageKey重发并由现有测试点击成功（404→同URL第二次成功，原身份preview按钮恢复）。真实Chrome `native-video-tasks.spec.ts` **5 passed16.0s**（含新版跨页12↔13、缩放125%、返回原页/滚动/焦点、快速切换迟到回包、未知/null/真实0）；证据 `artifacts/test-runs/next127-video-green` 与 `next127-video-full`；失败反例trace在 `next127-video-red`。未独立目视/窄屏/真实125%-150%。
- **V4 #29 自动清洗执行回执（`007695603`，LOCALLY_VERIFIED；真实服务未重跑）**：根因 `NativeCleaning.vue action('keep')/acknowledgeRemaining` 把后端合法的部分成功 `ok:false + processed_ids:非空 + failed_items` 当“清洗确认回执无效”，最终误入未知；正常/部分/失败全部绿色success提示或pending残留。现 `CleaningConfirmation`类型补齐 `deleted/deleted_ids/deleted_images/failed_items`，`readConfirmation`严格验证布尔ok/processed唯一ID/failure对象/计划ID（若期望）与 ok/failed 一致性；success显示真实processed数并保留pending防止重复，partial提示“部分成功…”warning允许用户显式重试，failed提示“清洗确认失败…”error不把失败素材标为已处理；有效非success响应清pending标记与 linkedDelete.confirmationPending，畸形/abort/未知保持未知且不重发。真实Chrome `native-cleaning.spec.mjs` **8 passed17.3s**（新增success/partial/failure/unknown四态+原范围/剔除计划/结果身份回归），证据 `next127-cleaning-green` 与 `next127-cleaning-outcomes`，改前失败trace `next127-cleaning-red`。未跑真实worker浏览器套件/独立目视。
- **V4 #28 AI 创建（`fce54d387`，LOCALLY_VERIFIED；VISUAL_NOT_VERIFIED）**：根因 `AiCreate.vue previousStep` 返回上一步时未取消在途 `reads.busy.summary` 校验；原冻结编辑请求迟到的成功回执仍会 `step=3` 自动跳转/清待核验，覆盖用户刚返回的步骤（首次测试还纠正了“processed同步缓存”预期，真实走 `/annotation-selections` held route）。现 `previousStep` 先 `reads.cancel('summary')` 取消该轮校验并被 `useReadScope` abort丢弃迟到结果；保留待核验 journal/“核对原冻结”和“放弃原冻结”入口，原选择/配置/预览不丢；返回后可显式核对原冻结再进入正式核对态。真实Chrome `native-ai-create.spec.ts` **1 passed7.2s**（新增 held 编辑回执+返回、释放后仍待核验/confirm0、核对后合法进入核对并仅1创建），相邻 `native-ai-frozen-recovery.spec.ts` **3 passed10.4s**；证据 `next127-aicreate-green4`/`next127-aicreate-frozen2`，改前失败trace `next127-aicreate-red2`。未独立目视/窄屏/真实缩放。
- **V4 #30 标签管理（`a0b6ada71`，错误反馈子项 LOCALLY_VERIFIED；VISUAL_NOT_VERIFIED）**：根因 `LabelEditor.save` 在请求发出前就 `setUnknown(true)`，慢保存/正常成功期间隐藏原“保存”按钮并提前显示“保存结果待核对，请勿重复提交”，把等待与未知回执混为一态；且捕获将成功后的验证4xx也当明确拒绝。现仅 writeLabel 明确4xx才复位unknown并报错；网络/5xx、写后回读失败或回执不符才unknown且保留核对入口；正常等待只保留真实save loading，核对成功后读回原标签验证并恢复。真实Chrome `label-management.spec.ts` 具名 **2 passed11.2s**（原目录CRUD/引用拒绝/长标签/多宽度+新慢写无假unknown、失败回执后核对原标签成功）；证据 `next127-label-green3`、`next127-label-regression`，改前trace `next127-label-red`。原长名称/引用证据/停用/审计统一回归为既有本地证据，这次未独立目视/真实缩放，不宣称全视觉完成。
- **V4 #31 节点页现状复核（无生产代码改动）**：本轮只读审阅并重跑既有隔离Chrome `native-service-nodes.spec.ts` + `service-nodes.spec.ts` **6 passed12.1s**（证据 `artifacts/test-runs/next127-nodes-evidence`）：服务端在线/从未心跳、持久任务/Worker独立、允许/上报/有效能力分开、“当前可调度能力未提供独立调度准入证据”、GPU仅展示已上报/占用、删除确认取消零writes并回焦、失败/空响应保留旧事实stale、无离线CSS不挂载Vue。未发现需修改点；未新增键盘Enter/Space/行内独立操作专项，不把此次回归当#31完整验收。
- **V4 #32～#35 母模型/环境/目录既有证据复核（无生产代码改动）**：重跑 `native-training-environments.spec.ts` + `catalog-preview.spec.ts` **14 passed40.1s**（证据 `artifacts/test-runs/next127-environment-catalog-evidence`）：母模型不确定安装跨刷新保持阻塞且不重POST、取消原安装任务显式身份、真实探测目录时间、无安装能力真实原因；详情分离已校验权重与公共资格、SHA单行/可读全值、安装确认原合同；安全校验确认突出模型/来源/动作/风险，取消和Esc零verify并恢复；三组读快照失败保留stale并恢复；目录分页、厂商整行键盘Enter切芯片而行内按钮不误触、失败重试/导航abort、后端状态标签不冒充SDK就绪、teleported控件焦点与Esc还原。未发现需改点；仍缺真实设备/硬件证据、部分行内键盘/独立视觉专项，不报#32～#35整项全通过。
- **仍未完成**：#20-21素材正负对账全链路、#31-35剩余（本轮只重跑既有验收，尚缺部分键盘/行内操作及真实节点硬件专项）、U1-U7未覆盖、B/C/D/E剩余视觉与41独立目视、D28/D29残余；#27未独立目视/窄屏/真实125%-150%；#28未独立目视/窄屏/完整往返专项；#29未重跑真实worker浏览器套件/独立目视；#30仅反馈子项补测、全标签套件/独立目视未重跑；P1-10所有入口完整逐项Chrome/排除失败等未逐条具名；P1-13真实服务4xx合同YAML新路径未专门注入；P1-14服务端幂等未授权；R2/R3执行与资源预算未授权/未实现。接续从这些具体缺口继续，不把局部件完成当整站验收。

## 2026-12-24 · V4 P1-13补充：RUNNING阶段显示与缺失imported不伪造0（42.24.614，部分）

- **缺失imported负向已补（`f5bda4c0a`）**：确认测试参数加`SUCCEEDED_NO_COUNT`，完成响应无result.imported→页面显示“已完成”和“导入任务已结束；服务端未提供导入数量，请从素材列表核对实际结果。”，无“素材索引已建立：0条”、确认按钮hidden、confirms1/scans1/gets0；四态合计4 passed9.9s，完整`storage-import.spec.ts` **11 passed39.7s**（`59bce9154`补PARTIAL_SUCCESS_NO_COUNT：显示部分完成/缺失计数提示、不伪造0条、confirm仍1）。P1-13仍未整体关闭（关闭重开/切项目/查询失败/迟到确认等仍待）。
- `StorageImport.vue`：`statusLabel`对RUNNING按权威task.stage区分：importing→建立索引中；其他（scanning）→扫描中。前端storage-import夹具同步scan RUNNING stage scanning、confirm后RUNNING stage importing，完整套件 **9 passed37.7s**；提交`6e0eca30a`。
- `StorageImport.vue`完成通知：仅result.imported为有限非负数时显示“素材索引已建立：N 条”；缺失/非法时显示任务已结束、服务端未提供导入数量，请从素材列表核对，不再伪造0。build+主流程成功imported=5 Chrome回归1 passed15.2s；**未补缺失/非法imported/ PARTIAL_SUCCESS专门Chrome负向、未重跑完整套件**；提交`a4562e75b`。P1-13仍部分，不报全关闭。

## 2026-12-24 · V4 P1-13：完整storage-import套件9 passed（部分范围闭环收口，42.24.614）

- **完整回归（提交`6356ba468`/生产`d00a4c12e`）**：`frontend/tests/storage-import.spec.ts` 全套 **9 passed37.3s**：原主流程与范围A/area-A→B/area-B→A（source local-1↔local-2、prefix、recursive、format）守卫；恢复标签/同task重试/身份不匹配/actor-project隔离/恢复存储失败/rescan；三态确认恢复 RUNNING/AWAITING/REJECTED。证据`artifacts/test-runs/20261224-v4-p1-13-storage-scope/full-final/`。
- **仍不完整**：scanning/indexing展示区分、无imported不伪造0、关闭重开/切项目/查询失败/晚到确认响应专项未新增；409明确业务拒绝合同仅由隔离fixture验证，未真实服务端集成/真实SDK；未改后端任务Owner/API。P1-13仅范围/确认恢复子项收口，整体不报完整。

## 2026-12-24 · V4 P1-13（部分）：确认响应未知暂停写并只读核验原任务（42.24.614）

- `StorageImport.vue`：仅confirm POST实际已发出且非明确4xx失败时置confirmationUnknown+保留原task_id；隐藏确认按钮、warning提示待核验；只能通过既有GET按原task核验。同task成功读回后清标记：AWAITING可重新确认，RUNNING/completed不可重复；新scan/reset清状态。提交`d00a4c12e`。
- 真实Chrome新负向`storage-import.spec.ts`（提交`11adf6372`）：confirm POST abort但服务端已进入RUNNING，警告/待核验错误可见、确认按钮hidden，确认POST1/scan1/GET0；点核验只GET同task后读回RUNNING，warning清、确认仍hidden，POST/scan不变；**1 passed4.5s**。同代码此前主流程1 passed15.3s。后续`133eeff43`将同负向参数化：RUNNING读回后仍禁止确认；`AWAITING_CONFIRMATION`读回才重新显示确认按钮，且不自动提交（confirms仍1）；两例**2 passed6.3s**。仍缺明确4xx重试、无imported/scanning-indexing等专项；P1-13整体未关闭。

## 2026-12-24 · V4 P1-10（部分）：成功材料选择mutator显式清背景确认（42.24.614；覆盖仍待）

- **本轮解除阻断的窄方案**：不再使用响应式canonical快照/watch/generation。仅在`setTrain`成功（Train/正负冻结或显式选择）、独立Test选择成功、审计排除应用成功后，显式清`backgroundConfirmed`及旧`negativePreview/negativeConfirmed/poolEvidence/negativeReceipt/diagnosis/exclusion/finalConfirm`。普通priority/config/resource不调用这些mutator，不清背景确认。既有合法frozen Chrome流程 **1 passed5.7s**，不再被新guard误拒。提交`5ff1ebd5d`。
- **新增负向证明（提交`4bf57fc33`）**：原frozen流程背景确认checkbox已勾选后，通过现有公共池picker加入第二张公共负样本（picker按钮计数改变）→旧背景确认自动unchecked；不重新确认不提交；再次人工勾选后合法提交通过。frozen **1 passed5.7s**；整套`native-training.spec.ts` **25 passed1.3m**。**后续窄范围入口（`804918834`、`6d59d94e0`）**：applyOutputLabels仅实际配置变化时清旧确认/旧预览/诊断/排除/final；splitMode仅用户`@change`事件调用同一clear，不用watch，不误伤程序规范化；frozen分别1 passed5.3s/5.5s。**仍不完整**：标签checkbox/算法base/固定ZIP来源/历史来源等范围变化未全部接入；上述逐类及applied-label/splitMode负向未有专门Chrome断言；旧negativePreview等清理由同mutator保证但仍需逐类负向；未做最终submit身份二次核验。因此P1-10部分完成，历史阻断记录供审计。

## 2026-12-24 · V4 P1-13（范围确认子项）：存储导入确认绑定权威扫描范围（42.24.614；未知扫描/索引ing仍待）

- **根因/修复**：`StorageImport.vue`原`canConfirm`仅看`AWAITING_CONFIRMATION`，`applyTask`不同步表单；A/area-A扫描task-1后改B/area-B仍可用旧task确认。现从权威任务投影读取`mode/execution_mode/storage_source_id/prefix/recursive/import_format`；applyTask/恢复/轮询更新时回填该范围，selectedScope必须等于taskScope才启用确认；缺任一权威字段fail closed，不再对不完整旧投影保留可确认兼容。范围不一致按钮隐藏+明确提示需恢复范围或重新扫描。未改后端任务Owner或确认API/调度。
- **真实Chrome**：更新既有任务fixtures加入真实权威字段；`storage-import.spec.ts` **6 passed30.9s**（含原主流程、恢复读、标签失败重试、身份不匹配丢弃、actor/project迟到响应、配额恢复、rescan）。主流程新断言A/area-A扫描后改prefix area-B→确认按钮消失/范围变化提示可见/确认POST0→恢复原prefix→确认按钮重新出现。build通过；提交`787b56778`。
- **补测（提交`550a0504f`、`d11c974cb`）**：同一主流程追加真实Chrome断言——扫描A/area-A后关闭递归开关→确认按钮消失/范围提示、恢复递归→确认恢复；素材格式自动识别→仅图片→确认消失，恢复自动识别→确认恢复，期间确认POST0。新增第二本地源local-2：扫描local-1后切源local-2→确认消失/范围提示，切回local-1→确认恢复，confirms仍0。主用例1 passed14.3s（第二源加入后），同一生产代码在更早完整套件6 passed30.9s。**仍未完成/边界**：未做unknown confirm原task只读核验、RUNNING/completed不重复confirm、scanning/indexing区分、无imported不伪造0、关闭重开/切换项目/查询失败/晚到旧响应专项（部分既有恢复回归通过）。P1-13整体未关闭。

## 2026-12-24 · V4 P1-14（部分）：提示词渲染预览随编辑失效（42.24.614；未知创建幂等仍待）

- **已修复子项**：`AiPromptSettings.vue`原`preview`仅在edit()/新预览开始时清空，修改提示词或标签后旧渲染仍显示；在途响应也可能覆盖新输入。现增`previewEpoch`与prompt+labels签名：watch提示词/标签文本即清preview并递增epoch；edit也失效；renderPreview捕获epoch/signature，响应仅仍匹配当前输入才写preview。预览请求期间沿用原busy表单disabled，不允许多写；不清除其他状态、不改API/render后端。
- **真实Chrome（ai-prompt-library.spec.ts）**：**2 passed4.6s**。原模板版本回读/活动引用删除409回归1例；新例preview暂扣时预览按钮/提示词输入disabled且POST1，放行显示原person预览→改prompt/labels为vehicle后预览区域立即消失→再次预览显示FRESH VEHICLE→再改prompt清空→重新预览→改labels再次清空，总POST3且无旧STALE覆盖当前。build通过；提交`a6591884a`。未独立目视。
- **P1-14仍未完成**：新增模板POST响应丢失/Failed to fetch后的防重复创建、原request_id/服务端幂等身份、未知回执待核验、编辑/删除未知回执同类检查未实施；未改`ai-configuration.ts`/`ai_configuration_service.py`。本轮不能报P1-14整项完成。

## 2026-12-24 · V4 P1-10：背景确认身份绑定的原子试接被兼容性阻断（未提交，保持HEAD基线）

- **已定位缺口**：`TrainingCreate.vue`的`backgroundConfirmed`普通ref未绑定训练范围身份，切换正/负样本、冻结引用、标签/ZIP/排除后旧true可能继续传给`training-api.submitNativeTraining`；`negativePreview/negativeConfirmed/poolEvidence/diagnosis/exclusion/finalConfirm`亦有跨范围残留风险。计划是让确认绑定仅含材料/准入身份的canonical key（排除config/priority/resource等普通训练参数）并在最终submit/API复核。
- **试接与具体阻断**：曾加入`trainingAdmissionIdentity()`并绑定双处背景checkbox/最终submit，但真实Chrome `tests/native-training.spec.ts --grep "native training: frozen"`出现**合法已确认冻结范围提交被阻**：界面仍显示“请明确确认冻结训练范围的后台核验”，POST保持0（应1）。即使缩窄身份仅到稳定成员/引用字段并让inspect重新锚定仍未消除，说明变更/确认时序尚需更细审计。按不破坏既有主路径原则，**这两份源文件的所有未提交试接已`git restore`撤回**，重新build；恢复后同一frozen用例 **1 passed5.4s**。本轮没有P1-10代码提交，也不能宣称开始的部分已生效。
- **下一步**：先给现有`native-training.spec.ts:531-533/695-697`冻结成功路径加显式观察（身份值、确认key、何时清空），或把确认引到独立稳定的材料选择version/token由所有选择mutator显式发出，而不是从响应式对象临时序列化；覆盖加公共负样本2→3、排除/标签/算法/fixedZIP实质变化失效，以及优先级/config/resource变化不清；再实施或另案。现HEAD无P1-10 changes。

## 2026-12-24 · V4 P1-12：训练策略保存/刷新竞争与失败分级（42.24.614）

- **根因**：`TrainingPresets.vue`的PUT在途只置`saving`但刷新未禁用、`load`未检查`saving`，恢复默认仅禁busy；输入仅禁`!canEdit||saving`。因此PUT暂扣时可刷新GET旧revision覆盖rev4草稿却保留旧成功提示，也可改草稿/恢复默认。普通刷新直接覆盖dirty草稿无确认。409只按message设conflict仍可继续用旧expected_revision提交；503/断网与403未区分，未知写可盲目重试。`load`开始虽清canEdit但缺请求代际，迟到响应可覆盖新状态。
- **最小修复（仍仅TrainingPresets同一Owner，无新API/后端）**：增`saveUnknown`、`loadEpoch/saveEpoch`；保存期间刷新/保存/恢复默认禁用且handler再guard，输入禁用；save捕获提交时expected_revision/draft副本与response必须递增版本，响应仅当前token应用，成功后config/draft同置rev4，成功提示绑定`版本 4 · ...`。load开始清写权限/权限待核验，代际不符/saving在途忽略响应；成功响应revision不得低于当前config（旧rev3不覆盖rev4），忽略时恢复进入读前的canEdit/permission/notice/conflict/unknown元数据，不误锁。进入load代际失效在途。普通刷新先check dirty并`window.confirm`，取消保留草稿不发GET；接受后重读。403. 清canEdit+permissionKnown显示只读；409任何message设conflict（错误+warning重读），conflict期间禁用save/reset，必须成功重读外部更高revision后才能重新编辑保存；其他显式4xx(400/422)保留草稿允许纠正重存同expected_revision。503/断网/5xx/408/429/无HTTP状态等未知结果设`saveUnknown`，显示“保存结果待核验”+warning+重读按钮，输入/保存/恢复默认冻结、不自动重试；确认与刷新读取；加载失败保持canEdit=false/permissionKnown=false，旧可写资格不能残留，读取成功后才恢复。
- **真实Chrome（1440×900，新`frontend/tests/training-presets-races.spec.ts`）**：**7 passed9.4s**。①PUT暂扣GET/PUT count1，刷新/恢复默认/保存/输入全disabled，release后版本4提示绑定，旧GET rev3迟到被忽略且字段33/rev4/成功提示/权限保持，没有覆盖；②dirty刷新先confirm，dismiss仍字段44、GET count不变，accept GET=2重置初值30/dirty消失；③保存403显示只读、输入/保存/默认禁用、无成功提示、rev3、PUT1；④先前管理员can_edit=true→刷新503→配置权限待核验/旧管理员标签消失/输入与按钮禁用；恢复GET成功后重新可编辑；⑤409 PUT body expected3，warning/error/重读显示，conflict下save/reset disabled，保存草稿仍33；外部管理员revision4/epochs55，确认重读后窗口rev4/55/新写权限，改66保存body expected4→rev5、PUTs2；⑥503与network两例都在服务端已可能提交rev4后丢失响应，UI仍rev3、warning/“保存结果待核验”、输入/保存/默认disable、PUTs1不自动重试，确认重读后rev4/已存33，再改34提交expected4→rev5。原有`training-presets-config`+`training-presets-precision` **6 passed12.4s**，仅把`getByText('版本 N')`收紧为exact header避免新版本化提示重复命中，无断言放宽；build通过；提交`9b8a4251e`。新增evidence在`artifacts/test-runs/20261224-v4-p1-12-preset-race/run4/`；未独立目视/真实训练。
- **边界**：`timeout/无状态未知`与5xx共走unknown逻辑，Chrome测503与network abort，未逐种测408/429；400/422仅代码分支未新测；后端revision CAS与默认策略未改。P1-10/P1-13/P1-14等仍待。

## 2026-12-24 · V4 P1-11：训练策略字段级数值精度与步长（42.24.614）

- **根因**：`TrainingPresets.vue`输入组件按类型统一`field.type==='float'?3:0`，导致`weight_decay`真实步长0.0005被三位小数舍入为0.001，ArrowUp后再误写0.002；`time`类型被`time→0`强制整数，合法1.5显示/变2，ArrowUp成3。数值精度不能只按type判断。
- **修复**：仅改`TrainingPresets.vue`字段元数据与输入绑定：模板`:precision="field.precision ?? 0"`；`weight_decay` precision4/step0.0005、`time` precision1/step0.5、`lr0` precision3/step0.001、`mosaic/fliplr/hsv_s` precision2/step0.05、`degrees` precision0/step1；整数依然0。后端`training_preset_config.py`默认策略/接受范围/null/0语义不改；`time`仍`0表示不限制`，空值仍为未设置(null)，没有增加新字段/API/容差。
- **真实Chrome（1440×900，新`frontend/tests/training-presets-precision.spec.ts`）**：**2 passed9.1s**。用例1遍历快速/完整/复杂×首次/迭代六组合，初始显示weight_decay0.0005、time1.5、lr0 0.010、mosaic1.00、fliplr0.50、hsv_s0.70、degrees0；完整/首次focus后ArrowUp weight0.0005→0.001、ArrowDown回0.0005，time1.5→2.0、ArrowDown回1.5；六组合真实fill/ArrowUp→0.001、time→2.0后按Tab/blur，保存payload expected_revision3且六组精确0.001/2.0；UI版本升4。恢复平台默认后六组显示0.0005/1.5（现有UI在dirty时显示“有未保存修改”而非notice，测试不伪造notice），再保存payload版本5为默认值；刷新重读仍0.0005/1.5。用例2：time=null初始输入为空、time=0初始0.0；首次填0.5保存payload=0.5不改迭代0；清空blur保存为null；显式填0保存数值0；刷新后0显示0.0、与前次null不混。无值竞态/其他未改动。
- **回归/提交**：原`training-presets-config.spec.ts` **4 passed6.3s**（编辑保存、只读、权限读取失败、并发409）；build通过；新2例证图`artifacts/test-runs/20261224-v4-p1-11-preset-precision/...training-presets-precision-1440x900.png`（run6/run8）。提交`e642e21a1`。真实Chrome仅本地隔离fixture，不等于生产训练/CI。P1-12保存刷新竞争仍待。

## 2026-12-24 · V4 Sophon 第二次增补：严格输出合同、非空比较、精度/诊断独立性与恢复拒绝切换（42.24.614，SDK_REAL_NOT_VERIFIED）

- **P0-S1 根因/修复**：`bind_final_outputs`用set(actual)去重并把每个required的alias交集随便pop，required含同essence/别名重合时可多对一。现先验证required/actual非空、均非空字符串、各列表无重复；对每个required枚举actual中匹配的别名必须唯一；绑定后要求值的集合大小==required数量并与actual集合完全相等；缺失/多重别名/交换/额外未授权输出均ValueError；保留合法单输出、多输出及`_f32`,`_Concat`,`_Concat_f32`别名。NPZ用`files=list`不再set掩盖重复成员，zip重复成员真实测试拒绝。`new test_sophon_numeric_integrity.py`覆盖8种非法绑定、合法单/多输出、重复成员NPZ。
- **P0-S2 根因/修复**：原`compare_sophon_simulation`只核对actual.files与TPU同名同形，两者同时错shape也能互证通过。`sophon_numeric.source_output_contract(onnx)`从冻结ONNX graph.output读取唯一非空name、静态shape、dtype；`validate_final_output_archive`严格绑定并要求每源输出实际shape==声明、dtype==声明、非空且全finite。TPU与BMODEL分别校验，实际别名映射必须相同（否则npz compare raw names不一致），然后才调npz_tool；`compare_sophon_simulation`新增必传`onnx`，build与resume两调用均传冻结ONNX。动态维度目前无同输入运行时证据→明确ValueError fail closed，无新布局支持。保留原npz_tool `0.99,0.90`与完整输出报告覆盖。新增负向源[1,5,2]而TPU/BMODEL同[1,1]、dtype fp16、两方NaN、empty dim、extra output、别名冲突，均在调用npz_tool前阻断（calls==[]）。
- **P0-S3 根因/修复**：`_probe_npz_compare`原来仅任意一次exit0即True，零比较/始终成功工具会通过。现用同一官方`compare --tolerance 0.99,0.90 --forall --save`命令跑真实小NPZ：正向相同输出必须exit0且CSV完整解析为0失败；负向明显不同、空交集、缺少输出、nonfinite必须非零退出或有效失败报告识别；无报告、报告无目标、永远成功、依赖ModuleNotFound类明确False；已运行但未给出成功正向且非依赖错误返回None（保留既有availability与numeric_verified分离、SOPHON_NUMERIC_PROBE_FAILED）。`read_official_comparison`仍要求表头精确、目标输出全集覆盖、无重复/无效行；comparison仍拒绝失败集合非空。环境与conversion的旧始终exit0 fake按新合同升级为会真比较/写完整CSV的测试替身，不改业务断言。
- **P1-S4 修复**：`resume_sophon_bmodel`恢复checkpoint后、任何模拟前，从candidate.precision或旧checkpoint_identity.parameters.precision推导精度，必须等于当前params.precision否则SOPHON_BMODEL_CHECKPOINT_REJECTED“精度…不一致”；若candidate带supplemental，仅precision==fp16允许继续FP16源对照，FP32补充晋升直接拒绝（不调用model_runner/npz_tool），无FP32容差新协议；普通FP32无supplemental仍按原R1。普通编译原已仅`params["precision"]=="fp16"`调用verify_sophon_fp16_candidate。新增4组FP16/FP32×supplemental/无×请求交叉，均阻断。恢复入口行动来自服务端`sophon_resume`能力/任务失败/项目/源身份检查；前端不自行提供FP32→FP16或FP32补充令牌，后端拒绝时走S6回退，弹窗明示芯片/精度/阶段。
- **P1-S5 修复**：`verify_candidate_images`仍在循环前验证3–6张原图文件sha不同、原文件身份，但每张预处理npz前计算独立`tensor_sha256`并加集合；若第N张与前面重复立即ValueError指出序号+tensor_sha+更换真实不同内容建议，且不再调用该张simulate/计入覆盖。允许不同图片/标签可像但同张量不重复计数；原检出/未检出/0.25附近覆盖、原ONNX运行参照/误差阈值不改；未引入感知相似度，不把诊断当独立Test/板端。新增`duplicate_pixels`(同RGB像素不同PNG元数据、文件SHA不同、tensor相同)与`duplicate_file_record`(相同sha记录重复)两项负向，同时保留passed/drift/missing_coverage。
- **定向验证/提交**：新增`tests/unit/test_sophon_numeric_integrity.py`（S1/S2/S3/S4）；更新两个旧npz fake为报告式可辨差异工具；`test_sophon_supplemental.py`加S5模式。S1-S5提交`a6c761888`；六套Sophon单元合计 **167 passed,4 skipped55.75s**（含前轮cleanup retention6例）；最新numeric+supplemental中间 **71 passed2 skipped26.12s**。无真实SDK/转换/硬件，无fetch的官方npz源进入生产推断；`SDK_REAL_NOT_VERIFIED`保持。
- **P1-S6 修复（添补提交）**：`conversion-jobs.ts`新增`isDefinitiveSophonRefusal`仅认可HTTP400/409/413/422且outcome非UNKNOWN的明确未受理MutationError；`ConversionDetail.vue confirmSophon`仅在此类错误后`releaseRefusedSophon`：先清除当前actor/project/job的`sessionStorage`旧intent，再清内存intent/receipt/missing，保留错误提示并返回检查点按钮。清storage失败则保留原记录并明确提示，不假装释放。网络abort/timeout/5xx UNKNOWN/一次查询`found=false,pending=false`/pending/身份冲突完全不释放原request_id，继续只读核验；pending与未登记文案明确不确定性；原重试同请求、接受回执identity、`clearAcceptedSophon`没变。弹窗新增来源任务、目标芯片、精度、当前阶段、下一阶段事实，ONNX/BModel/diagnostic各自下一步不向外推。真实Chrome1440×900：409与422各一例BMODEL首次POST明确拒绝→无旧intent/不查询不重放/刷新后仍可点ONNX→确认后dblclick仅1次新POST、request_id与旧不同、params仅`chip/precision/sophon_resume_onnx_from`；另一例断网POST等待待核→刷新→pending→found=false,pending=false→身份冲突→匹配受理，全流程原request_id保留（writes1/reads4），中间均不显示ONNX虚假入口。`native-sophon-recovery.spec.ts`整套含原onnx/bmodel/diagnostic **6 passed13.1s**，新S6 **3 passed8.3s**，前端build通过，提交`19425deea`。
- **未完成/剩余风险**：S2动态输出运行时证据跨方式未实现只fail closed；S3真实安装npz_tool报告版本兼容未验证且若实际工具出现旧零比较缺陷会被能力预检拒绝（可能阻断转换，安全优先）；S4/S6为后端严格门禁+前端按服务端能力及明确拒绝回退，未真实SDK验证。历史未完成P1-10..14/P2-02..04及更早清单仍保留。真实SDK验收额外须查空交集真实返回、最终输出全覆盖、FP16/FP32命令/证据和恢复阶段身份。

## 2026-12-24 · V4 Sophon P0：TPU-MLIR自动清理导致参考输出缺失的任务级保留修复（42.24.614，SDK_REAL_NOT_VERIFIED）

- **根因/实际调用链**：`build_sophon` split BM1688且SDK兼容/有runner+npz时以原 `reference_input`/`reference_output`调用`model_deploy --skip_validation`；v1.30.2官方`lowering()`仍先`validate_tpu_mlir`做官方TPU比较，但`_prepare_input_npz`会`file_mark(tpu_npz/model_npz)`，正常退出`tool.cleanup()`调用`auto_remove.file_clean()`删除。随后平台`inspect_sophon_model`成功后`tpu_identity=file_record(tpu_output)`抛普通FileNotFound；导致BMODEL已生成/结构检查已完成却没有独立BMODEL模拟、`sophon_validation.json`、可恢复candidate。原mock在deploy返回后永不清理TPU输出，遗漏真实生命周期。
- **已审计官方源码**：通过GitHub raw（v1.30.2）取得并本地临时存`artifacts/test-runs/20261224-v4-sophon-retention/upstream-v1.30.2/`（不入库），SHA256：model_deploy.py `E9E617C901814EA4082335E8DEC3962E7741719D526DCF66873CC9185558539E`(43381B)、auto_remove.py `1BE3EA9E45A88BDB5B16B1705AED6036BAC838E89E1D12D6B46FB6BC86481246`(1347B)、mlir_shell.py `8FD2CAC71918CF237E6BAAC530511C47170FC1245C1268B6695AF0C182B9890C`(50424B)。`model_deploy._maybe_gen_test_input`明确当显式`--test_input`时忽略生成；`_prepare_input_npz`又令`keep_test_artifacts=bool(gen_test_input)`并跳过对tpu/model NPZ的`file_mark`；`validate_tpu_mlir`仍在lowering中运行，`--skip_validation`只跳过`validate_model`。这些是官方现有语义，但只对审计的源码/CLI/版本生效。
- **最终选择方案A（不选B/C，不改全局SDK）**：`sophon_runtime.py`新增`SOPHON_RETENTION_1302`与`sophon_retention_proof`/`sophon_artifact_retention_verified`：要求版本`v?1.30.2(-8位日期)?`、`model_deploy --help`声明`--gen_test_input`、separate-simulation证据、实际安装`model_deploy.py`及同源`../utils/auto_remove.py`、`../utils/mlir_shell.py`的SHA256全部匹配，才在probe结果标`artifact_retention.supported=true`并携带哈希证明。`build_sophon`仅当上述证明通过且split_simulation时追加`--gen_test_input`；**仍保留原确定性`--test_input`、原`--test_reference`、原`--skip_validation`、原F16及0.99,0.90等阈值，未追加/改`--debug`、未启用cache_skip、未换gen输入、未改全局脚本**。因此`debug`没有用于本轮正式编译，其额外embed/lg/编译步骤等价性未启用也无需证明为等价；B/C仅保留为未授权环境后续对照候选。
- **缺参考的分类/候选**：在split分支读取前检查`tpu_output`不得为symlink、必须为is_file且size>0，否则先`record_candidate("TPU_REFERENCE_MISSING", artifact, info)`保存合法BMODEL artifact/info和`hardware_verified:false`候选证据（不产生validation通过/可恢复checkpoint，因证据不完整），再抛`SOPHON_TPU_REFERENCE_MISSING`："BMODEL编译及结构检查完成，但本次TPU IR参考输出缺失、为空或已被SDK清理；验证未完成，禁止发布。"；原异常保留为cause，日志记录原因/候选记录失败。未证明SDK不盲目加保留flag（仍走原路径并得到此明确错误）。未改原TOP/BMODEL数值门槛、npz_tool、ONNX独立核验、FP16补充候选/晋升/硬件合同。
- **隔离真实service小夹具（非真实SDK）**：新增`tests/unit/test_sophon_artifact_retention.py`，6个参数化/门控用例 **6 passed0.84s**：①仅完全证明的env才出现`--gen_test_input`，deploy仍显式原input/reference/skip且无debug，fake SDK模拟只有retention模式保留NPZ→独立model_runner→npz_tool→validation `passed_synthetic_reference`/hardware false，无`fixture_gen_in.npz`；②未证明SDK成功退出并按官方清理删除NPZ→`SOPHON_TPU_REFERENCE_MISSING`，BMODEL/log保留，candidate状态CANDIDATE/TPU_REFERENCE_MISSING/hardware false，无validation；③支持但SDK输出为空→同拒绝候选；④本任务新目录预置旧NPZ被构建初始化清除，不从旧NPZ取证；⑤有效TPU输出但模拟超时scope_stopped→`SOPHON_BMODEL_SIMULATION_TIMEOUT`且candidate写SIMULATION_TIMEOUT、合法tpu_reference/artifact摘要、无validation通过；⑥proof版本或任一源码hash/flag被改即false。原有`test_sophon_conversion.py`、`test_sophon_supplemental.py`、`test_sophon_environment.py`、`test_sophon_remote_durable.py`定向整套 **134 passed,4 skipped35.94s**（既有非BM1688/compare_all/原数值失败/FP16合同回归）；提交`7e76c00d3`。
- **恢复能力边界（未宣称全部完成）**：已保持/覆盖现有R1 BMODEL续验入口(原`sophon_candidate.json`+`resume_sophon_bmodel`+独立模拟对照/原门槛，新增超时候选仍可续验)；现有R4 ONNX检查点入口、R5经正式入口重新发起未改。**本轮未实现**新增R2从TPU MLIR重新推理恢复、R3从TOP MLIR恢复编译、按新任务隔离复制+原job/attempt/identity的独立阶段恢复服务/入口与全部MLIR依赖解析扩展；原`sophon_checkpoint`/conversion_tasks/API未改。历史已失败的旧任务原工作目录若缺TPU参考/合适checkpoint不能追认；只有已留完整合法BMODEL/原TPU参考/身份证据的旧候选才可沿用原R1。TPU MLIR依赖权重清理后的R2需后续受控实现，不能假称已支持。本轮未新增磁盘预检/debug资源测量或全阶段错误码（仅新增TPU_REFERENCE_MISSING分类；其他SDK/编译/数值失败保持原分类），未改错误公共API。
- **真实SDK验收边界/后续最小步骤**：无真实TPU-MLIR环境/转换授权，未下载安装SDK/模型、未执行真实转换或硬件 —— **SDK_REAL_NOT_VERIFIED / HARDWARE_PENDING**。后续在独立授权Linux环境只读核对：实际`model_deploy --version`/包构建日期、三源码及工具SHA256与上述证明、CLI help；用小合成模型执行model_transform→白名单试跑的model_deploy（原确定性input/reference、skip_validation与gen_test_input对照），记录before/after TPU NPZ、model/输出、exit/stderr、CPU/墙钟/RSS和任务磁盘峰值；核验官方TPU比较仍执行、独立BMODEL输出与原reference的名称/shape/有限值/npz_tool及0.99,0.90；普通模式与retention模式对照，确认最终BMODEL结构/数值一致。仅作受控候选，debug/等价性/性能/板端均待独立授权验证，禁止据本轮Mock称真实兼容通过。

## 2026-12-24 · V4 P0-02：AI审核转负样本池预检快照与提交身份绑定（42.24.614）

- **GPT复现/根因**：29张候选/negative分类/目标A/confirm_absent true，预检暂扣期间切B；放行A响应，preview.packet是A而确认页目标名取当前selectedAlgorithm B，确认后POST仍A。根因preview仅存result/packet，显示读可变selectedAlgorithm，输入变更不清preview/confirmed，提交只校验当前confirmed/eligible而不复验预检身份。
- **最小修复**：`NativeReviewTransfer.vue` preview改捕获`{result,packet:深拷贝range数组,identity,targetLabel,categoryLabels}`；identity含项目、任务、selection_id、image_ids、excluded_image_ids、review_revision、category_ids、algorithm_id、confirm_absent。确认页只显示preview.targetLabel(算法名+id)与categoryLabels，不再读当前selectedAlgorithm。预检/返回/关闭周期用prepareEpoch；targetIdentity watcher立即清preview/confirmed并使在途旧响应失效；selectionIdentity(不含confirm_absent)变化清confirm_absent；目标算法改B（再回A同样）不继承原不存在确认；关闭无论方向、重开、返回修改均清确认；预检输入在途可修改但response只在不同epoch/key/open时弃，**旧响应不会重填**。确认提交在执行锁内、persist/submit前再次核preview identity=当前target identity、当前preview request_id仍匹配、confirmed&&eligible，否则抛错不写；原request_id、review_revision、逐图回执、失败续批只读核验、撤销/unknown记录/正式负样本证据合同均未改。
- **真实Chrome（1440×900，`native-ai-review-bulk.spec.mjs`新具名用例）**：**1 passed8.0s**。新增fixture含真实选择来源/两负样本分类/两目标算法，可暂扣preview、失败/成功submit、echo提交target回执。走查：批量选择30→扣24→29张批量转池→选困难负样本/目标A/确认目标不存在→暂扣preview，捕获previewRequests[0]={selection_id:冻结selectionId,review_revision1,image_ids:[],excluded_image_ids:['image-24'],category_ids:['difficult'],algorithm_id:'alg-a',confirm_absent:true}；在途切B→confirm_absent自动false，释放A旧响应后无“可转池29”旧preview且transferWrites0；B后再切A仍false（A→B→A不继承）；重新勾选→503预检失败只提示/无preview→在途改分类增加背景负样本→confirm_absent自动false，释放A旧分类响应仍丢弃/0提交；最终A+两分类+confirm_absent true预检成功，页面明示“预检快照：审核修订1 · 目标 目标算法甲（alg-a） · 困难负样本、背景负样本”且不显示乙；勾确认→关闭重开，旧preview/两确认checkbox资格清除；重新验证→勾确认→返回修改，old preview/confirm_absent/transfer consent均清；再次明确确认并预检得到新request_id；页面对象/实际提交对象同一，真实双击“确认转池”仅 **transferWrites1** 且body===finalPreview（alg-a、confirm_absent true、两分类、原selection/revision/exclusion，无B身份）；回执target exact echos匹配后显示转池完成。既有`转池保留冻结排除及原预检身份，丢失响应后只读核验并按原回执撤销`回归 **1 passed5.6s**（abort后无重复写、只读核验原回执、撤销回执/本地记录清除保持）。改后图 `review-transfer-preview-snapshot-1440x900.png`在`artifacts/test-runs/20261224-v4-p0-02-review-transfer/new4/`；build通过；提交`ec18151da`。
- **边界**：本项批量上下文的A→B、A→B→A、分类/确认不存在切换、失败重试、关闭重开、返回修改、旧响应迟到、双击一次和最终body一致已真实测；单图转池↔批量切换未有单独本轮脚本（组件首次打开/关闭周期已统一清状态），确认响应丢失后无重复写沿用既有abort用例；未独立目视/真实125/150；后端GT/冻结/逐图回执/撤销未改。

## 2026-12-24 · V4 P0-01：AI模型/提示词容量达到上限时拒绝新增而非截断历史（42.24.614）

- **GPT独立发现/根因**：`platform_core/ai_configuration_service.py` `v35_save_model_config`锁内先写新secret后`items[:100]`，`v35_save_prompt_template`锁内`items[:200]`；所以100模型/200模板再新增会静默丢尾部旧记录，连有secret_ref的受保护模型历史也绕过删除保护。现有删除保护本身正常（model secret_ref→AI_MODEL_CREDENTIAL_REFERENCES_UNVERIFIED；activity模板引用→AI_PROMPT_TEMPLATE_REFERENCES_ACTIVE）。
- **最小修复**：`v35_save_model_config`在已有FileLock内、创建ID/写secret/变化默认偏好或发布之前先读`_v35_model_items()`，len>=100抛既有HTTP 409，detail明确“模型配置已达上限 100 条；本次未新增，也未修改现有配置或凭据。可编辑现有配置，或停用不再使用的配置后再新增。”；后去掉`items[:100]`写全量。`v35_save_prompt_template`在`_prompt_library_lock`内先读`_v35_prompt_items()`，len>=200抛HTTP409“提示词模板已达上限 200 条；本次未新增，也未修改现有模板。请编辑现有模板或整理历史模板后再新增。”后写全量不切片。未新增错误码/公共API；编辑既有配置/模板(update路径)仍正常；已超限历史集合len>cap新增也拒绝且不截断；不自动删停用/历史或解引用。
- **小内存真实service单元验证**：新增`tests/unit/test_ai_configuration_capacity.py`，仅内存tiny records+真实service方法/真实temp FileLock，不生成真实模型/凭据/大文件。`python -m pytest ... -q` **9 passed0.31s**：模型99→新增成功100、100/101拒绝且记录/default/secret_writes/publish/model_writes全未变；提示词199→成功200、200/201拒绝且prompt_writes/记录未变；100模型时编辑既有model-001仍成功且保留100，带secret_ref的model-000删除仍PlatformError；200模板时更新prompt-001成功，被active task引用的prompt-000删除仍AI_PROMPT_TEMPLATE_REFERENCES_ACTIVE；各8线程同锁并发新增从95模型/195模板出发恰好5个成功达到100/200、3个409拒绝、零旧记录丢失/零重复/secret仅成功时写。提交`afcb9bb1c`（文档含在本条）。
- **边界**：未操作真实配置/凭据/生产；未触发HTTP层展示新409文案（service合同测试）；真实并发线程时间0.31s仅小规模锁定正确性，不等同压力测试；P1后续问题未借机重写配置体系。

## 2026-12-24 · V4 P1-09：AI配置主页面信息优先级与凭据/参考素材说明移位（42.24.614）

- **差异/修改**：`AiConfiguration.vue`主页面删除不相关`.reference-note`“参考素材与凭据说明”details和旧样式；凭据由服务端托管不回显、已冻结任务继续原凭据、删除引用保护由服务端执行移入编辑dialog的API Key字段旁；通用自动标注提示词的“参考素材ID仅随任务保存、推理只发送待标注单图”移入高级字段旁。现有模型/提示词管理、总数/已启用/默认/测试状态摘要、配置/启停/删除/冻结保护/凭据脱敏均不改；原生WeVisOne不接收参考素材的专用说明保留。
- **真实Chrome（1440×900）**：新`ai-configuration-states.spec.ts` **2 passed4.9s**。通用模型fixture含`has_api_key:true`但无密钥值：首屏可见模型名/状态“坐标已人工确认”/测试与诊断、配置、停用、删除操作，`.reference-note`/旧说明0、无假密钥；点配置→dialog“编辑视觉模型配置”出现凭据托管/不回显/冻结保留/删除引用说明，展开高级设置见参考素材说明，仍不含假密钥。五态同fixture：权限403→alert“模型配置读取失败，请重试。”/无模型行/无“坐标已人工确认”/无summary/暂无视觉模型；读503及`route.abort('failed')`同安全；改configured刷新→模型行回来且alert清除；改empty刷新→无行、暂无模型、无summary、无error。既有`AI configuration marks retained visual model rows stale...` **1 passed5.3s**。改后图 `ai-config-main-prioritized-1440x900.png`、`ai-config-field-policy-notes-1440x900.png`在`artifacts/test-runs/20261224-v4-p1-09-ai-config-priorities/run3/`；build通过；提交`cf9493894`。
- **边界**：五种状态只证明模型面板安全区分，未独立目视/真实125/150；权限/失败均为隔离夹具，未用真实权限/生产；提示词空/失败等原能力未扩展。

## 2026-12-24 · V4 P1-08：AI模型诊断旧样本/旧回执身份失效（42.24.614）

- **独立复现根因**：`AiModelDiagnostics.vue`未监听文件/标签/operation/model identity变化；本地校验失败直接return不清旧sample；verify/confirm返回未绑定捕获输入/epoch，旧A receipt可误确认。现新增`fileToken`、规范化标签键、`operation`、模型字段+`coordinate_config_revision||updated_at||config_revision`身份串；`validationIdentity`变化立即清preview/detection boxes/evidence/confirmed/confirmAttempted并提示重新验证；本地输入不合法也先失效旧sample再校验，不发送verify。
- **异步/确认合同**：唯一epoch捕获于verify请求，响应前核epoch+current key；结果必须带当前revision receipt/sample_sha256，否则抛错不应用；过期旧响应（model refresh迟到）丢弃且不回填。`verificationValid`比较当前key、modelId/revision、sample evidence status unverified、receipt/config_revision/sample_sha256及boxes>0；确认按钮v-if该资格，`canConfirm`还要求!confirmed/!confirmAttempted/!busy。确认按捕获的当前receipt/revision/sample_sha256传原positions_confirmed=true；成功后confirmed并emit refresh；任意失败保留`confirmAttempted=true`、按钮禁用文案“确认结果待核对，请重新验证”直到重新验证，run自身不自动重发。后端receipt/GT/权限/模型验证规则未改。
- **真实Chrome**：`frontend/tests/ai-model-diagnostics.spec.ts` **2 passed7.6s**。专用WeVisOne模型fixture、实际文件setInputFiles与标签输入/select。① A person detect验证成功：preview/box/confirm可见；换B→confirm/preview0，notice失效，confirmPosts0。回A验证→改标签vehicle→立即失效0 POST；重新vehicle验证成功→清空标签→真实点验证本地报错且verifyPosts不增、preview/confirm0；重填vehicle验证→切segment→旧预览/confirm消失→segment验证无确认按钮→切matting旧预览消失；最后换B/vehicle/detect重新验证→真实鼠标`dblclick`确认按钮只发 **1次POST**，body精准=最终验证receipt（非旧A）/config_revision rev-1/B原始字节sha256/positions_confirmed true，成功按钮禁用“已确认当前样本”，等待后仍1。② hold第二次verify时父级刷新返回rev-2：先解封父级read触发props变化，再释放旧rev-1 verify响应；preview/confirm仍0、confirmPosts0，旧响应被代际拦下；随后rev2重新验证→confirm网络abort仅1POST并显示待核对按钮disabled（等待300ms仍1、不自动重试）→重新验证得新receipt→确认再1 POST且成功。改后1440×900图 `ai-diagnostics-A-verified-1440x900.png`、`ai-diagnostics-B-confirmed-1440x900.png`、`ai-diagnostics-unknown-confirm-blocked-1440x900.png`在`artifacts/test-runs/20261224-v4-p1-08-diagnostics-identity/run4/`；build通过；提交`37af3f9f3`。
- **边界**：只做隔离前端真实合同；未独立目视/125/150/真实模型服务；原A receipt不再可确认与失效后0 POST已断言；后端未改。

## 2026-12-24 · V4 P1-07：质量中心覆盖图片口径与零样本默认分保护（42.24.614）

- **GPT追加独立发现**：QualityAnalysisService单图三人框返回images1/label_counts.person3/label_images.person1，两字段不同。`QualityCentre.vue`删除label_images缺失时回退label_counts：覆盖数/率只取`label_images`；每标签计数校验非负整数且不得超过实际返回图数，允许同一图片覆盖多个标签（各覆盖数之和可超图片数、未截断）；缺失label_images显示“未提供”；rate仅 returned>0计算，0返回不除；过/负计数抛错保留旧结果陈旧提示并不替换新值。
- **真实零样本特性**：compute_quality([])会返回images0/overall_score30且duplicate_control/resolution_quality=100（默认而非有效质量）。新`zeroSample`分支当服务端images===0：显示“本次没有可评估素材”warning、明确默认结果非质量结论、隐藏`.quality-overall`/`.scores`/`.quality-dimensions`，不复用0值有效图；`<details>`“查看服务端默认计算原值（非质量结论）”保留服务端原始30.0与默认维度100等，明确非结论；不改评分算法。
- **真实Chrome**：更新`quality-analysis-chart.spec.ts`，isolated zero fixture改为实际形状images0/overall30/部分维100/默认解释/suggestions与label_images{person0}。新具名用例及整套 **4 passed9.9s**：单图3框但label_images1→UI只显示person 1/100.0%，不把label_counts3冒充300%；单图多标签person1/vehicle1→两行均100%，合计200%不减到100%；仅label_counts缺label_images→无行“未提供”，不显示person/300%；零覆盖0/0.0%；count2>images1及count-1均报错保旧结果陈旧，恢复后base正常。零样本断言header实际返回0、warning、无有效评分图、raw折叠保留默认30.0与100；后接异常101保旧，重试验证恢复85.2。截图 `quality-zero-sample-warning-1440x900.png`、`quality-zero-sample-raw-details-1440x900.png`（整体详情展开）、`quality-label-single-image-multibox-1440x900.png`、`quality-label-single-image-multilabel-1440x900.png` 在`artifacts/test-runs/20261224-v4-p1-07-quality-counts/final2/`；原overview/quality **4 passed12.6s**；build通过；提交`ce95724b0`（文档含在本条提交）。
- **边界**：零样本响应按GPT真实服务观察值建模，未在本轮另启真实服务零样本；未独立目视/125/150；其他维度统计口径未改。

## 2026-12-24 · V4 清洗失败可发现性：长列表翻页失败时原结果错误块吸顶（42.24.614）

- **复现/问题**：`NativeCleaning.vue`原`.cleaning-result-error`在复核表格上方；20行/页长列表滚到分页点击第2页失败后，错误/重试已留在视口外。用户需要回到上方才能知道失败或重试。现有`resultError`、`resultHasDataForTask`、`resultRequest`、`resultData`、`retryResult`与generation/旧结果暂停合同已由P1-02建立，不改请求逻辑。
- **最小修复**：仅1条scoped样式把既有`.cleaning-result-error`变sticky，`top:calc(var(--ui-shell-header,52px) + var(--ui-space-2,8px))`、z-index3、稳定背景/边框/阴影/内边距，仍在原DOM同一处且复用同一错误、旧结果说明和`retryResult`按钮（无第二状态/重复按钮）。原第2页失败保留第1页旧结果、选择/keep/preflight暂停、0非GET均由原逻辑保持。
- **真实Chrome（1440×900）**：扩展原具名用例`清洗复核结果按实际请求身份重试，旧页失败时暂停依赖结果的操作`，真实20行第一页→选已选照片→预检可用→滚到分页scrollY>200并截“翻页前”→实际点2页503→错误面板bbox在0..900内且`重试读取第 2 页`toBeInViewport、仍scroll>200→旧页选行保留/动作disabled→同identity重试恢复2页截图。连续改后图在`artifacts/test-runs/20261224-v4-cleaning-sticky-failure/run1/native-cleaning-清洗复核结果按实际请求身份重试，旧页失败时暂停依赖结果的操作/`：`after-cleaning-long-list-before-page2-1440x900.png`(68,984B)、`after-cleaning-stale-page2-1440x900.png`(77,741B)、`after-cleaning-page2-recovered-1440x900.png`(68,861B)，均1440×900（另first-fail图同目录）。改前对应旧证据：P1-02/GPT失败截图本轮未附新路径，以原test失败时错误上方/目前新增几何断言作为前后差异。目标用例 **1 passed4.0s**；整套`native-cleaning.spec.mjs` **4 passed11.5s**；`npm run build --prefix frontend`通过；提交`6c274d926`。
- **边界**：长列表第2页失败/恢复的可见性经真实滚动与bbox验证；未独立目视、真实125/150；未改标注质量审计tab其他错误（它自有auditError重试）；未被要求新增同一test的失败trace，仅连续截图/真实滚动。P2-01也移除本文件原先3处disabled绕过点击，目标与整套回归均通过。

## 2026-12-24 · V4 P2-01：标签统一创建中/未知回执/读取原任务状态反馈分离（42.24.614）

- **GPT独立证据/根因**：`artifacts/test-runs/review-c90dd1c40-interactions.json`已确认正常鼠标双击只1 POST、503后刷新无重放；但慢POST期间同时显示“创建结果待核对”警告且主按钮+读取已有任务两处loading。根因`LabelUnify.vue`单一`busy`同时驱动start/recover/cancel且模板`busy`给两按钮loading、`pending&&`永远显警告；`pending`来自route.query又是刷新恢复保护，不能推迟写。
- **最小修复**：拆`creating/recovering/cancelling`独立ref，`busy=computed(or)`保留各同步守卫/互斥与原来源目标预览actor回执；路由仍先写`unify_pending=1`再POST。`startBlockReason`明确提交中“正在提交统一任务，等待服务端回执，请勿重复提交。”/读取原任务“正在读取原任务回执，请稍候。”/取消中“正在请求取消并核对任务状态，请稍候。”。主按钮`:loading=creating`；仅`pending&&!creating`显示恢复区。创建正常在途看不到待核warning或读取按钮；503/断网且不在途才恢复warning+待核入口；`recovering`时warning换info“正在读取原统一任务，等待服务端回执。”，输入disabled，仅读取按钮loading/disabled，主按钮不loading且disabled原因读取中；成功后清pending进处理中/取消按钮loading=cancelling。4xx原清pending/可重试合同未改。
- **真实Chrome证据（1440×900）**：更新`label-management.spec.ts`具名用例。1）正常输入选来源/目标后真实鼠标`dblclick`慢POST→create仍1，随后请求在途query已含unify_pending/sources/target但页面无label-recovery/无读取按钮，主按钮loading+disabled+提交中原因→放行503后主不loading、待核warning/读取按钮(非loading)恢复、主disabled原因待核；读取original暂扣时仅读取按钮loading/disabled、输入disabled、info状态替代warning、主不loading且原因“正在读取原任务回执”，放行任务处理中/pending清/读取按钮隐藏、posts仍1。JSON `label-unify-primary-observations.json`: `slowSubmitInteraction:"real mouse dblclick",createPosts:1,unknownReceiptTask:"original",recoveryClicks:1`。改后图`unify-slow-post-loading-1440x900.png`、`unify-unknown-receipt-1440x900.png`、`unify-recovering-original-1440x900.png` 在`artifacts/test-runs/20261224-v4-p2-01-label-unify-state/slow/label-management-label-uni-b3553-receipt-by-reading-original/`。2）409拒绝后清pending/主按钮enabled，改为真实`primary.focus()`+键盘Enter重试，受理1/POST总2/拒绝1，active待结束原因保持。3）新增断网`route.abort('failed')`：实际POST1失败后主不loading/disabled、error+pending warning+读取按钮非loading；`page.reload()`后仍待核warning/读取按钮不loading/主disabled，**POST仍1、original读取0次**；填original点读取→任务处理中、pending清、posts1。观测JSON `unify-network-receipt-observations.json`；截图`unify-network-failure-pending-1440x900.png`、`unify-pending-after-refresh-1440x900.png`在`artifacts/test-runs/20261224-v4-p2-01-label-unify-state/retry-network/label-management-label-uni-49c95-ecovers-by-reading-original/`（均1440×900）。
- **证据纪律修复**：已全文grep本批 `label-management.spec.ts`两处、`native-cleaning.spec.mjs`三处 `disabled=false;click()` 全部移除，无force click残留于这两文件；改用真实dblclick、键盘Enter、真实disabled断言。清洗旧页失败用例保留keep/preflight/checkbox均disabled与dialogs[]/mutating[]零断言，再跑仍通过，未降低业务合同。
- **验证/边界**：慢/503/恢复 **1 passed4.3s**；409 keyboard retry+断网刷新恢复 **2 passed5.2s**；整套label-management **9 passed16.7s**；native-cleaning目标旧页保护 **1 passed3.6s**；build通过；提交`c3e4d2245`。未独立目视/真实125/150；本项无reviewer截图（只有JSON），改为本轮改后图；不改变后端/actor/回执身份；下一步清洗失败可发现性。

## 2026-12-24 · V4 P1-05：算法编辑弹窗焦点穿透修复（42.24.614）

- **GPT独立证据/真实复现**：`artifacts/test-runs/review-c90dd1c40-interactions.json`卡片基本编辑（单层）open后active为“更多操作：隔离算法”、Tab到“第1页”、Shift+Tab回触发器；详情基本编辑（双层）active为详情“更多操作”、Tab到“技术信息”、Shift+Tab回触发器。本轮探针 `artifacts/test-runs/20261224-v4-p1-05-algorithm-focus/probe*.log` 抓到真实顺序：dropdown于~751ms聚焦菜单项→Dialog popper trap于~764/770ms聚焦顶层`.algorithm-editor`→原dropdown于~770/772ms focus release把焦点还回卡片更多按钮；随后Tab由浏览器从背景按钮移动。根因是Element Plus两层focus-trap收尾竞态，并非Dialog trap缺失。
- **最小修复**：仅`Algorithms.vue`编辑dialog事件。`@open`设一个0ms一次性timer；`@opened`同函数兜底；`watch(saving)`在点击保存控件被disabled导致active掉至body时复用该一次性settle。`focusEditorOnOpened`只找真实可见`.algorithm-editor`：若其中已有enabled（非disabled）active则不动；否则首选内部enabled input/textarea/button（排除header关闭钮），保存中无可用控件才聚焦dialog容器。timer在卸载清；没有document keydown劫持、轮询、无限timers、未改Dropdown/App全局逻辑。Esc顶层关闭/焦点还原继续沿用原`layerFocus`及Element Plus trap。
- **真实Chrome新验收（1440×900，`frontend/tests/algorithm-editor-focus.spec.ts`）**：**1 passed10.5s，trace on**。逐阶段记录44个active/dialog/overlay快照与155条focusin/out：新增算法单层→DIV容器位于editor内/overlays1 →Tab仍inside；卡片编辑慢读取held（标题按原只读保护合同暂为算法基本信息、焦点在内部）→放行后title编辑算法/输入框值正确、active取消钮inside→14次Tab实际序列 `保存并核验→关闭此对话框→算法名称→行业分类→算法类型标识→算法备注→技术详情→取消→保存并核验→…` 回环且每步inEditor true/overlays1，再8次Shift+Tab每步inside；Esc隐藏、overlays0、触发卡片更多按钮focused。503基本读取失败→alert+focus在dialog内overlays1→Esc回真实卡片触发器。只读对象m1→title算法基本信息、输入disabled、focus在关闭钮inside/overlays1→Esc回其更多按钮。详情→基本编辑→focus在顶层编辑器（取消钮）inside、inDetail false、overlays2；混合Tab/Shift+Tab每次仍在顶层；Esc仅关editor、detail仍可见overlays1、focus为detail内“更多操作：隔离算法”，再Esc全关回title。保存中：PUT暂扣、保存/取消disabled、header close隐藏、Escape 250ms后editor仍可见；焦点落回editor内DIV而非body，放行后保存回执1成功编辑器关闭。证据：`artifacts/test-runs/20261224-v4-p1-05-algorithm-focus/final-trace/algorithm-editor-focus-alg-d7fda--errors-readonly-and-saving/algorithm-editor-focus-timeline.json`（57,583B）、`trace.zip`（6,374,110B）、7张1440×900改后图 `after-algorithm-new-focus-...`、`...card-edit-slow-focus...`、`...card-edit-focus-trapped...`、`...basic-503-focus...`、`...readonly-focus...`、`...detail-edit-focus-trapped...`、`...saving-focus...`。改前为GPT interactions JSON；本机改前探针截图在probe目录但不是正式签审。
- **回归**：P1-01 单层/双层用例+原canonical CRUD **2 passed**（与U3同批运行时需分开计；P1-01与CRUD分别通过）；原U3 interrupted transitions/reverse-open/3 cycles/width/body lock **1 passed8.9s**。U3 reduced-motion开始因事件轮询立即读到上一次0.2s旧事件失败，诊断真实新事件已为1e-05s；测试在点击后等待300ms settle，原duration断言不降低，再跑1 passed。`npm run build --prefix frontend`通过；提交`88d5118e6`。
- **边界**：焦点inside验收的是顶层dialog、非背景；新单层初始active为dialog容器而非input，可继续Tab进入具体控件；未独立目视/真实125/150；探针时发现加载/503的只读标题沿用既有`readOnlyAlgorithm`合同（不是本项焦点要求，为兼容原测试未改）；本项未改其他弹窗全站。

## 2026-12-23 · V4 P1-06/B3/41.6：质量中心真实检查合同、图表解读与陈旧/竞态保护（42.24.614）

- **基线/输入证据**：`feature/external-algorithm-publishing`、`c90dd1c40`、VERSION42.24.614；工作树起步clean。直接轮次先`get_goal`：active/revision4/rounds48/80/activation disarmed；用真实`update_goal(action=resume,revision=4)`恢复为**active/armed/revision5**，未重复创建/未complete。全工作区`glob/Get-ChildItem`均未找到`DSH-V4.md`，无法核对其中41.6原文；按用户直接消息与现有roadmap/矩阵实施，并在文档保留该缺失。GPT改前1440×900证据：`artifacts/test-runs/review-c90dd1c40-quality-result.png`、`review-c90dd1c40-quality-failed.png`（本轮不覆写）。
- **定位根因**：`QualityCentre.vue`旧`Quality`类型/读取为count/score/warnings；真实`QualityAnalysisService._v44_dataset_quality`→`compute_quality`返回images/overall_score/weights/radar/suggestions/label_images/split_counts（scores键为中文维度），故标题丢失count成“· 张”、评分解读缺失。检查错误与素材读取错误混在一条alert且两个重试点混显；旧质量仅按range key隐藏，重检失败没有结果旁陈旧提示；`checkVisible`只guard issues busy，未guard check busy；A→B→A同key晚到需代际而非仅key。
- **最小产品修复**（不改API/评分公式/导航）：`QualityCentre.vue`增真实/ Legacy兼容归一化`checkView`（允许缺/0值，非法类型或0–100外分数失败），记录实际`requested`数、服务端`returned`数、overall、weights、radar explanations、suggestions(兼容warnings)、label coverage；标题明确“请求 N 张 · 服务端实际返回 M 张”；展示综合分/100、服务端综合权重、六维0–100说明、原radar分母解释、原suggestions、标签覆盖数/率（分母=实际返回，0张或缺失不编比例，零覆盖显示0.0%）；不展示/编造计算时间。素材读取与检查的错误分开alert，分别只重试各自动作；检查失败保留同范围旧结果并在结果旁+顶部明确陈旧；在途重检标“并非本次结果”；范围/项目变化`loadIssues`清质量+取消检查+`checkEpoch++`；`checkVisible`保留同步`busy.check`guard且捕获epoch，成功仅当前key+epoch应用。`QualityCheckChart.vue`继续用现有离线ECharts/单组件：固定x轴0–100(20刻度)、长标签换行、缺失后缀“（未提供）”、value格式1位、真实series数据规范化与`aria-label`/`data-chart-values`；无有效评分不画假条，父结果明确提示并逐维列“未提供”。
- **真实后端成功证据（隔离,真Chrome）**：新增 `tests/browser/quality-centre-chart.spec.mjs`：四张720×540不同BMP上传到隔离项目，三张正式GT（person/vehicle）共4有效框，真实POST检查实际按钮；**1 passed7.5s**。请求体image_ids对应上传4 ID、max_samples4、请求1次。真实响应：images4, overall_score85, scores75/100/100/100/100/0, label_images person2/vehicle2/smoke0, radar原解释完整（3/4素材、有效框4无效0、0重复、0低分辨率、三类用途覆盖0类）, suggestions2条。UI标题请求4/实际返回4、综合85/100、六维图表canvas可见且实测1126×220、图表分值/标签50%/50%/0%/建议/解释均验证；输出JSON `quality-real-service-observations.json`。改后1440×900图 `quality-real-chart-before-1440x900.png`、`quality-real-chart-success-1440x900.png` 在 `artifacts/test-runs/20261223-v4-p1-06-quality-chart/real-service/quality-centre-chart-quali-243ff-anations-and-label-coverage/`。
- **真实Chrome边界/竞态证据**：新增 `frontend/tests/quality-analysis-chart.spec.ts` 3例整套 **3 passed9.4s**：①真实合同首次检查withheld：真实`dblclick`仍仅1 POST(image_ids四值,max_samples4)，loading/disabled/正在检查；放行显示标题/85.2/权重/radar解释/建议/覆盖率/划线canvas；同范围重检503保留旧85.2并显式陈旧且只有“重试本页检查”无“重试素材读取”；重试暂扣时旧值旁标“正在重新检查…并非本次结果”；放行新91.4/覆盖率/图表值更新、陈旧与alerts全清、总请求3。②初始503无结果→重试Legacy `{count:3,score:72.2,warnings}`显示实际返回3/警告/缺失维度“未提供”不伪造；无标签、无有效评分（不渲染假图、逐项未提供）、空结果（返回0/overall0/零分/分母0不计率）、异常响应101超出刻度→保旧标陈旧→重试真实恢复；共7请求且4 ID/4 samples不变。③项目A检查暂扣→切B并加载B后释放A（handler记录A release时已切B），B不显A值；过Tab勾选B并检查显示66.6；第二轮A检查暂扣(旧A1)→切B→切回A→新A2暂扣→释放旧A1（此时已启动A2）不显旧11.1，释放A2才见99.9及新smoke25%，总共4请求。前两次race失败截图仅开发调试产物不作为通过证据，最终证据在`frontend-full`/`frontend-race6`，1440×900改后图含 `quality-chart-before-1440x900.png`、`quality-chart-success-1440x900.png`、`quality-chart-failure-stale-1440x900.png`、`quality-chart-retry-recovered-1440x900.png`、`quality-check-aba-fresh-result-1440x900.png` 与 `quality-check-observations.json`，位于 `artifacts/test-runs/20261223-v4-p1-06-quality-chart/frontend-full/`。原overview/quality四回归 **4 passed14.0s**，`npm run build --prefix frontend`通过。
- **41.6/边界**：本轮补了真实六维评分图、0–100刻度、长/缺失/零值、原解释/权重/建议/标签覆盖率及陈旧/竞态的本地定向证据，可将41.6从“没有针对性图形化验收”推进到**LOCALLY_VERIFIED / 独立视觉与缩放仍待**；但`DSH-V4.md`41.6原文缺失，不能声称完整满足其所有子项。未独立目视、未真实125%/150%（设置1440×900，且前端fixture用1280默认/1440；仅本轮真实后端截图1440×900）；无push/CI_PASS/真实生产/硬件。下一步按顺序P1-05焦点穿透。

## 2026-12-23 · V4 B2/B3 真实体验 #4/#5 定向复用与未完成图表

- **B2 训练任务→三步创建→往返→单次受理（已复用定向验证，通过）**：真实Chrome参数化 `native-training.spec.ts --grep "native training: (overlay|mixed)$"` **2 passed（10.0s）**（`artifacts/test-runs/20261223-v4-b2-training-create/regression/`）。`overlay`变体实际点击选择素材→勾选smoke→“下一步”到`2 训练方案`、选素材按钮隐藏、优先级默认50改37并Tab仍37→“上一步”恢复已选合并2张→再下一步→下一步到`3 确认创建`，摘要2张+优先级37；核验按钮前`posts=0`后“确认核验并创建”后`posts=1`；查看训练任务详情含同ID/队列优先级37，Esc返回任务列表、reload不再出现创建弹窗（无重放）。`mixed`变体走正/负混合背景选择、合并3张与正样本组2张摘要、smoke勾检、单次受理仍1。产物包含overlay 1440×900四张（creation-data/plan/priority/material-picker）和390×844确认图（`vue-creation-confirm-390x844.png`）在输出目录。**边界**：信息密度/按钮层次仅复用现有断言+screenshot供独立目视；本轮未专测所有字段错误定位或真实后端创建/真实训练；未见新代码缺陷，无产品改动。
- **B3 总览→质量问题→同范围素材→返回（已复用+新P1-04证据，部分通过；图表缺口保留）**：真实Chrome `app-shell.spec.ts --grep "overview and quality|quality centre"` **4 passed（12.3s）**（`artifacts/test-runs/20261223-v4-b3-overview-quality/regression/`）。`overview and quality...`：总览真实覆盖率75.0%与失败任务链接；双触发刷新概况只2 GET无重放；点击质量中心链接到质量中心仍显示真实progressbar素材标注覆盖率aria-valuenow75。`quality centre restores...`：tab/issues精准筛选、待处理503→重试恢复同范围、切全部、tab往返不重读；实际点击素材明细到materials，back携带原tab=issues/filter all/scroll；从back回来scroll恢复；切已处理后不会恢复旧scroll、下一批cursor=processed-2、批量明细back也保cursor/filter、reload/回首批/非法filters规范化等。`bounds...`新例见P1-04：同身份失败重试0→420、筛/页/项目变化0。`coalesces duplicate...`：总览点查看待处理双击只1 material请求；待处理A被暂扣期间切质量问题，放行项目A迟到响应仍只显示a-issue不得显示a-pending；切项目B只显示b-pending，a-pending从不出现。**未完成缺口**：本轮没有点“检查本页素材”驱动真实ECharts `QualityCheckChart` scores/label_images图表与列表联动，也没有完成41.6图形化推进/独立视觉签审；不能把总览/质量中心progressbar与列表回归写成图表已完成。保留下一步：先看`QualityCheckChart.vue`与41.6 roadmap，增加实际“检查本页素材”夹具后验证图表/标签列表联动、异常/空数据与项目隔离，再做GPT独立目视。

## 2026-12-23 · V4 B1 真实体验 #3：素材库→选中→批量底栏→正式标注→原位返回（保持42.24.614）

- **复用证据重跑（无新增产品代码）**：`tests/browser/material-workflows.spec.mjs --grep "desktop Vue opens the exact selected annotation queue"` 在隔离真实后端+真实Chrome、1280×720重跑 **1 passed（7.3s）**（`artifacts/test-runs/20261223-v4-b1-material-annotation/regression/`）。关键实测：过滤pick后3张卡→卡内勾选两张→`.material-bulk-bar`显示“已选2张”→焦点到“批量标注”并保留scrollY96后按Enter→队列按钮恰2个、顺序pick-first/pick-second、pick-outside不在队列→正式编辑区显示第一张与既有1框/标注版本、绝不带旧框到第二张→下一张后第二张无旧形/旧对象→上一张恢复原URL和原框→reload仍保留队列/当前第一张→点“返回素材库”URL回到filtered materials、两个选中checkbox、outside不选、原scrollY96恢复→GT POST数为0、GT版本2及原person框前后相同。`r23-annotation-return-evidence.json`实测`before_annotate_scroll=96,max=117,after_return_scroll=96,scroll_restored=true,scroll_position_status=VERIFIED,gt_write_requests=[]`。同目录截图 `r22-materials-unselected.png`、`r22-materials-selected.png`、`r22-annotation-queue.png`、`material-annotation-formal-gt.png`、`material-annotation-return-selection.png`、`r23-expired-annotation-queue.png`。
- **连续操作/类别/保存/焦点合并证据**：同一真实后端B1用例里连续键盘输入搜索/Home/Delete、类选person→vehicle并画新框保存→形状/对象列由1变2、POST恰1并校验回执；实际选中“第2个框”并Delete删除的是vehicle，最后保存boxes仅person、对象列表回1，person框仍在（更正上轮误写“删person剩vehicle”）；上一张/下一张/前一张切换之间保存反馈与框隔离通过（**1 passed11.2s**，见P1-03条，同一测试）。原`material-workflows`另有legacy标注台画布几何多视口用例，但其为原壳不是此原生B1连续路径，不外推为现代B1已量测。本轮现代画布空间仅有实截图，未新测阈值/无独立目视；此缺口如实保留。
- **边界**：原生B1连续路径的功能/请求/焦点/滚动恢复/旧框隔离/返回证据通过；独立视觉、现代画布面积数值、真实125/150缩放、真实外部数据/生产未验；#4 B2与#5 B3待下轮继续。

## 2026-12-23 · V4 U2 真实体验 #2：标签统一主按钮禁用原因/慢提交防重/失败与未知回执（保持42.24.614）

- **范围/缺口**：`LabelUnify.vue` 的“开始后台统一”已有loading/canStart防重，但按钮禁用时无可读原因；需以真实Vue标签统一页点击验证U2慢提交/失败恢复/未知回执/单次受理。不是新增保险库/API合同。
- **最小修复**：新增`startBlockReason`，按真实优先级输出“正在提交或核对任务，请稍候。”“正在核对影响范围，请稍候。”“创建结果待核对，请先在原任务记录核对任务 ID 后读取。”“当前统一任务尚未结束，请先等待或取消。”“请先读取已有统一任务。”“请至少选择一个来源标签。”“最多选择 50 个来源标签。”“请选择统一目标标签。”“请先核对影响范围。”；`canStart=!startBlockReason`，按钮保留loading/disabled，新title及`<p role=status class=unify-block-reason>`显示。原`start()`仍先检查canStart再写pending URL/调用既有POST，503保留待核、4xx清除，`recover/readTask`原身份/任务/取消合同不变。
- **真实Chrome 主按钮走查**（1440×900，夹具）：`label-management.spec.ts`新增第一例 **1 passed（4.1s）**：初始按钮disabled+“请至少选择…”；选两来源但未目标时disabled+“请选择统一目标标签。”；选目标后enabled/reason消失→暂扣POST，真实点击后loading/disabled+“正在提交或核对任务…”；在真实按钮上移除disabled再真实click触发第二次尝试（共2次点击尝试）但POST仍1；放行503后error/“创建结果待核对”+disabled+待核理由，query保留`unify_pending=1`及sources/target，再次强行点击仍POST1；填`original`点“读取已有任务”，任务显示处理中、query清pending/置unify_task=original、active理由显示且posts仍1（无重放）。观测JSON `label-unify-primary-observations.json`：`slowSubmitClickAttempts:2,createPosts:1,unknownReceiptTask:"original"`；改后`unify-slow-post-loading-1440x900.png`、`unify-unknown-receipt-1440x900.png` 在 `artifacts/test-runs/20261223-v4-u2-primary-label-unify/slow2/label-management-label-uni-b3553-receipt-by-reading-original/`。新增第二例 **1 passed（3.7s）**：409明确拒绝后alert显示“标签映射冲突，请核对”、pending已清、button重新enabled/reason0；手动重试后受理1次、总POST2/拒绝1/受理1，task显示merge-1、pending null、task参数merge-1、active待结束理由。整套 `label-management.spec.ts`新增两例后 **8 passed（15.3s）**；`npm run build --prefix frontend`通过；提交 `39e377e21`。
- **边界**：验证“真实点击”包括一次DOM解除disabled后的强制click尝试，不是仅读禁用属性；覆盖503未知回执读取原任务及409明确拒绝手动重试；未覆盖其他主按钮/真实生产后端/真实125%/150%/独立视觉。本项无改前截图，仅改后图与观测JSON交GPT目视。

## 2026-12-23 · V4 U3/U5：正式场景检测详情抽屉失败恢复/焦点/滚动锁/动效（保持42.24.614）

- **优先级与范围**：四项返工完成后按新优先级进入真实体验 #1。复用`ScenarioValidation.vue`/`native-scenario-detail.spec.ts`的既有真实按钮与详情读取；原抽屉已有读取/正常内容/结果图但慢读只有无标签skeleton、失败只alert无有效重试、关闭不留存实际opener，退场期间焦点不能提前回到触发按钮。
- **最小修复**：`openDetail(row,event?)`只对真实行内“详情”open捕获`event.currentTarget`；`retryDetail()`用当前detailId重调原`openDetail`（不带event，不覆盖opener）；`closeDetail()`清状态后nextTick仅在仍未重开时把焦点还给实际opener；原detailEpoch/身份校验/返回结果不变。模板慢读加`role=status`“正在读取场景检测详情…”+原skeleton；`detailError`态既有alert下加“重试读取详情”按钮并保留loading态；App全局清锁未改。
- **真实Chrome U3/U5走查**（1440×900，输出目录 `artifacts/test-runs/20261223-v4-u3-scenario-detail-drawer/final2/native-scenario-detail-sce-58db7-ocus-scroll-lock-and-motion/`）：新具名用例 **1 passed（7.9s）**。slow held详情GET：drawer可见、role=status读取中、焦点在overlay内、body `el-popup-parent--hidden`、真实mouse wheel 260px后scrollY不变；放行显示权威检测明细1/smoke；Esc退还焦点到真实“详情”按钮、锁清除、背景scroll恢复；连续3次开关均焦点/dispose；退场中（`.el-drawer-fade-leave-active`）按Enter反向重开，300ms后仍可见且锁保持，再Esc正确全清；连续两次503期间alert/按钮保留，第三次重试成功恢复明细/清除alert，请求数按预1+失2+成1精确核对。正常动效事件记录到el-drawer transform 0.2s进入、0.14s离开及overlay background-color，并有transitioncancel（反向重开）；reduced-motion下MutationObserver捕真实enter-active类computed transitionDuration `0s`（animation 1e-05s）。事件/样式JSON `scenario-drawer-motion-events.json`（20,462B）与 `trace.zip`（8,080,381B，`--trace=on`）同目录；三张1440×900截图 `scenario-drawer-slow-read-success-1440x900.png`/`scenario-drawer-read-failure-1440x900.png`/`scenario-drawer-retry-recovered-1440x900.png`。原happy场景详情用例+新U3用例整套 `native-scenario-detail.spec.ts` **2 passed（8.1s）**；`npm run build --prefix frontend`通过；提交 `f80ed5138`。
- **边界**：本项无reviewer改前截图；提供3张改后原图与trace/真实事件给GPT独立目视。未真实125/150缩放；只验证该正式场景详情抽屉，未把U3/U5扩成全站所有抽屉；其他场景动作/生产未验。

## 2026-12-23 · V4 P1-04 续：质量中心return_scroll绑定项目/tab/filter/cursor身份（保持42.24.614）

- **独立复现/根因**：原`pendingScroll`只是setup时读URL的标量，任何issues成功回调都消费；首次pending_decision请求503后pending保留，切筛选到all即使URL删return_scroll且新范围成功，仍用旧420滚动。`QualityCentre.vue`原直接把pending丢给rAF，无身份复核。
- **最小修复**：`returnScrollKey`=`[projectId,tab,filter,cursor]`；`pendingScroll`改`{key,top}`，`watch(returnScrollKey)`在身份变化时清pending（同身份失败重试保留）。`loadIssues`捕获request的scope/return key；成功且pending key匹配时先置null；`stillCurrent()`校验returnScrollKey、issuesKey、issuesData.key，在`nextTick`回调前以及在`requestAnimationFrame`回调内各检查一次才`scrollTo(top,instant)`。原URL canonicalize/saved filter/cursor/drilldown back正常恢复合同不变。
- **真实Chrome新增**：`app-shell.spec.ts`新具名例 **1 passed（5.4s）**（最终截图运行5.5s），1280×720，观测JSON实测：首次pending 503后scroll=0→同身份重试成功scroll=420；再次pending失败后切全部成功scroll=0且URL无return_scroll；processed cursor=processed-2 503后点回到首批成功scroll=0且cursor/return_scroll均移除；p的pending失败后真实hash切project q成功scroll=0。material请求记录确认分别为p pending两次、p all、p processed cursor2→空、q all。原质量中心两回归加本用例 `quality centre` **3 passed（11.2s）**；`npm run build --prefix frontend`通过。改后1280×720截图与观测位于 `artifacts/test-runs/20261223-v4-p1-04-return-scroll-identity/final/app-shell-quality-centre-b-40dfb-oject-tab-filter-and-cursor/quality-scroll-identity-*`（`failed`/`restored`/`filter-invalidated`/`cursor-invalidated`/`project-invalidated`，均1280×720；`quality-scroll-identity-observations.json`同目录）；提交 `7148ec2a2`。GPT本次P1-04只给文字复现未附改前图，故本轮无同对象改前截图，仅保留改后原图/观测，独立目视仍由GPT。
- **边界**：动态验证filter/cursor/project变化；tab切换旧滚动由同一key watch设计覆盖未单独截图；未独立目视/真实125/150缩放；未调权限/接口/生产。四项复现问题至此均已本地修复并验证，接下来进入用户优先级五的真实体验条目。

## 2026-12-23 · V4 P1-03 续：正式标注原图失败恢复与组件错误分离（保持42.24.614）

- **独立复现/根因**：GPT在`artifacts/test-runs/review-5987879-annotation.png`(1440×900)复现原图404后点“重试组件”，错误/按钮消失显示仍在读取，原图请求仍1次。根因`AnnotationEditor.vue`把`@error`写入同一`mountError`，`retry()`执行`invalidate()`清错后`mount()`因`img.naturalWidth===0`直接返回且不恢复错误；原图读取失败与标注组件初始化失败混为一态。
- **最小修复**：新增独立`imageError`，`invalidate()`仅在新context/image变化、重试组件或卸载时清两错；`imageFailed`写`imageError`而`mount()`在imageError时直接退出；`retry()`遇imageError不执行（原图错误只走原`context.actions.reload()`重载所有者通道）；`mount()` catch仍写`mountError`，保留“重试组件”和通用重新载入；模板显示`imageError||mountError||读取中`，按钮按错误类型显示。未改`FormalAnnotationEditor.load`/epoch重载、保存/草稿/CAS/未知回执或AI候选上下文合同。
- **真实Chrome（隔离真实后端）**：`tests/browser/material-workflows.spec.mjs --grep "guards input shortcuts"`改为第二张原图连续两次404：第1次后错误“原图读取失败，请重新载入。”+无重试组件+重新载入可用+旧框/对象0+无新增GT写入+contentRequests=1；点重新载入仍404→错误/重新载入保持、无重试组件/旧框/写入、contentRequests=2；故障解除再点重新载入→contentRequests=3，原图naturalWidth100、画框可用、0旧frame、0新增写入；切回第一张其原框恢复。原有快捷键/标签切换/删除/自动保存回归同用例通过，**1 passed（11.2s）**；共享AnnotationEditor的AI候选回归 `frontend/tests/ai-editor.spec.ts` **1 passed（3.5s）**；`npm run build --prefix frontend`通过。改前图 `artifacts/test-runs/review-5987879-annotation.png`；改后1440×900图 `artifacts/test-runs/20261223-v4-p1-03-annotation-image-recovery/real-final/material-workflows-Vue-for-f381c-recovers-from-image-failure/vue-formal-image-failure-no-stale-box.png`、`vue-formal-image-failure-persistent.png`、`vue-formal-image-failure-recovered.png`（实测均1440×900，字节69969/70068/63739）。提交 `6a51c6409`。
- **边界**：原图连续失败/恢复、旧框隔离、零新增GT写入已验证；组件初始化抛错路径的“重试组件”代码保留但未以独立真实抛错夹具动态量测；未独立目视/真实125/150缩放，未操作生产/硬件。AI候选新上下文行为共享回归通过，其他AI候选错误用例未新增。

## 2026-12-23 · V4 P1-01 续：算法弹窗层级按真实进入来源区分（保持42.24.614）

- **独立复现/根因**：`0492b064b`使详情dialog条件包含`activeLayer==='algorithm-editor'`，而`activeLayer`在`editing`时优先返回editor。Top“新增算法”及卡片“更多→基本编辑”都把editing设真，导致无对象的“未命名算法”详情也被打开，与编辑器形成两层；详情进入编辑才应该保留底详情。GPT改前1440×900图：`artifacts/test-runs/review-5987879-add.png`。
- **最小修复**：`Algorithms.vue`新增`editingFromDetail`，`edit(id='',fromDetail=false)`按调用来源设置；卡片`@edit="edit(algorithm.id)"`/top新增保持false，只有详情内`@edit="edit(selectedAlgorithm.id,true)"`为true。详情dialog `:model-value="activeLayer==='algorithm'||(activeLayer==='algorithm-editor'&&editingFromDetail)"`；不再按`selectedAlgorithm`是否存在来猜（否则已选算法下卡片编辑仍误开详情）。保存/取消/焦点/返回/版本/删除/外部发布未改；编辑器仍用原`v-model=editing`保持原生命周期。
- **真实Chrome新增**：`algorithm create and card edit open one dialog while detail edit keeps its base layer` **1 passed（6.3s）**：1440×900下top新增只1个`新增算法` visible overlay、无`.algorithm-detail-dialog:visible`；取消后卡片更多→基本编辑只1个`编辑算法`、无详情；取消后连接卡片标题→详情内更多→基本编辑则有2层，Esc只关编辑器详情仍可见且body锁保留，再Esc全清且锁清除。改后图：`artifacts/test-runs/20261223-v4-p1-01-algorithm-dialog-layer/new/.../after-algorithm-add-single-dialog-1440x900.png`、`after-algorithm-card-edit-single-dialog-1440x900.png`、`after-algorithm-detail-edit-two-dialogs-1440x900.png`（均1440×900）。回归：原U3 interrupted-transition/nested **1 passed（8.6s）**，原canonical card CRUD **1 passed（11.2s）**；`npm run build --prefix frontend`通过。提交 `826a3a176`。
- **App 240ms 清锁复核**：实际阅读`App.vue releaseStaleModalLock`：animation/transition结束(仅overlay/drawer内部)会重置单个240ms timer；到期先查任何可见`.el-overlay`(display非none、visibility非hidden、client rects>0)，若仍存在直接return；仅在无overlay时才remove隐藏class/width。因此未观察到误清另一仍在显示弹层的锁；本轮未扩大或改App全局DOM兜底。U3暂时性用例追加：反向重开后等250ms仍body-hidden；detail+editor时注入`body.style.width='321px'`模拟另一holder原宽，Esc只关editor后等300ms仍body-hidden且width保持321px，最后全关body-hidden清除且width清空。定向 **1 passed（8.6s）**。
- **边界**：未独立目视/真实125/150缩放；未对所有非Element Plus portal（例如其他自绘遮罩）的body锁做全站验证；U3/U5真实场景抽屉、U2业务主按钮、B1/B2/B3待按新优先级继续，E41整体仍VISUAL_NOT_VERIFIED。

## 2026-12-23 · V4 P1-02 续：自动清洗复核结果请求身份/精确失败页重试（保持42.24.614）

- **独立复现与根因**：原`resultQuery`同时承担“最后成功”和“请求身份”，`resultPage`只在成功时更新；首次503时`detail`为空使错误/重试整块被隐藏；第二页503时`resultCurrent`仍按旧成功页判真，使保留确认、预检删除、行勾选未暂停；重试固定发page1。GPT改前1440×900证据：`artifacts/test-runs/review-5987879-cleaning-first-fail.png`、`review-5987879-cleaning-stale.png`、`review-5987879-cleaning-page-fail.png`。
- **最小修复**：`NativeCleaning.vue`分开`resultData`（最后成功`taskId/page/review/issue`）与`resultRequest`（最近实际请求同四元身份）；`loadResult`用捕获的请求身份请求并在成功时归一并记录data/request，失败保留data但request指向实际失败范围。首次失败在详情外部独立显示error与“重试读取第N页”；旧页/旧筛选失败显示role=status旧数据说明（上次成功页 vs 本次请求页），重试传`resultRequest`三元page/review/issue并带task校验，page2精确重试。`resultCurrent`要求data与当前selector/page一致、request与data一致且非loading/非error；`action('keep')`、`prepareDeletion`、`submitDeletion`及新增`toggleDeletion`均同步守卫`resultCurrent`，disabled仍保留。`selectTask`清data/request并递增generation；既有linkedDelete/原计划回执、`acknowledgeRemaining`、readRemovalReceipt未知恢复通道未改。
- **真实Chrome新增**：`native-cleaning.spec.mjs`新具名第一例 **1 passed（4.0s）**：首次task/page1/review=all 503→独立错误+同身份重试→页1选1张→page2 503→旧页保留并标上次成功1/本次2、旧页actions/checkbox disabled，强制解除disabled触发keep/preflight/checkbox事件仍0 dialog0非GET写入→重试精确page2成功。第二例 **1 passed（4.5s）**：延迟旧`suggested`响应期间快切`failed`并显示新rows→旧响应晚到不覆盖/不出错；task-a旧all请求held后切task-b→释放旧503不污染B状态/error。两例均真实证明失败期间零非GET请求；原删除计划/回执/确认其余/审计例回归。整套 `native-cleaning.spec.mjs` **4 passed（11.8s）**，`npm run build --prefix frontend`通过。改后1440×900截图：`artifacts/test-runs/20261223-v4-p1-02-result-identity/final/native-cleaning-清洗复核结果按实际请求身份重试，旧页失败时暂停依赖结果的操作/after-cleaning-first-fail-1440x900.png`、`after-cleaning-stale-page2-1440x900.png`、`after-cleaning-page2-recovered-1440x900.png`（均实测1440×900字节数分别70840/68769/85473）。提交 `fe94774fd`。
- **边界**：本条未声称独立目视/缩放/真实后端；改前“page-fail”第三张改前图未在本次测试直接对应，只用同对象同视口的first/stale改前后及page2恢复图。CAS/actor/真实worker删除回执沿用既有隔离真实测试证据；其它cleaning筛选issue_code失败/连续多点快速切换未穷举。

## 2026-12-23 · V4 U2 补证：标签审计样例samplePending通过aria-busy暴露（保持42.24.614）

- **补证目标**：上一轮区域aria-busy明确标注`samplePending`只由绑定推导未动态量测；本轮补真实Chrome取证，无新增产品代码（产品绑定见`e611a4334`）。
- **真实Chrome**：`label-management.spec.ts`新增具名用例 **1 passed（3.8s）**：夹具历史返回一条已完成OLD审计任务，issues返回ORPHAN_LABEL组old-label；面板初始aria-busy false，点击“查看样例”打开“历史样例 · old-label”并让samples GET在途，断言面板aria-busy true；放行后回到false、dialog可见、samples读取1次。整套新增后 `label-management.spec.ts` **6 passed（15.1s）**；证据 `artifacts/test-runs/20261223-v4-u2-label-audit-sample-aria-busy/final/`、`.../full/`；仅测试提交 `3ef73a51c`。
- **边界**：只补样例读取期间的区域aria-busy动态验证，仍无实机辅助技术朗读/独立视觉/生产；U2不关闭，未推送/CI未验。

## 2026-12-23 · V4 U2 续：AI任务列表region增加aria-busy（保持42.24.614）

- **真实缺口**：`AiTasks.vue`列表已有刷新按钮spinner与表格v-loading，但根`<section class="ai-tasks" aria-label="AI 标注任务">`无区域级`aria-busy`。
- **最小修复**：根region只绑定`:aria-busy="reads.busy.tasks"`（列表真实读取态），不与详情轮询/手动刷新状态混用；不改v60 reader、cursor/status、身份拒绝、详情或动作合同。
- **真实Chrome**：扩展 `native-ai-tasks.spec.ts --grep "rejects foreign project rows"`：暂扣下一次tasks GET、点击刷新任务列表后按钮is-loading/disabled且“AI 标注任务”region `aria-busy="true"`；放行成功/enabled后region `"false"`，空列表保持；原详情手动loading/自动轮询隔离仍过。定向 **1 passed（3.8s）**，整套 `native-ai-tasks.spec.ts` **4 passed（10.1s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-ai-tasks-aria-busy/final/`、`.../full/`；提交 `f53cdfd8e`。
- **边界**：根region只反映列表busy；详情对话框/动作的状态无单独区域aria-busy验证；其它区域/实机AT朗读/独立视觉未验，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2 续：训练日志region增加aria-busy（保持42.24.614）

- **真实缺口**：`TrainingTasks.vue`训练日志已有刷新按钮spinner/inline“正在加载日志”，但日志`<section aria-label="训练日志">`没有区域级`aria-busy`。
- **最小修复**：日志region绑定`:aria-busy="reads.busy.log"`复用真实读取态；不改日志API、旧内容保留、错误/重读合同或详情其他区域。
- **真实Chrome**：扩展 `native-training-actions.spec.ts --grep "training detail retains previous logs"`：暂扣日志GET在途时日志region `aria-busy="true"`；放行成功、刷新按钮退出loading/enabled后`"false"`，原旧日志/503错误/重试清错换新仍过。定向 **1 passed（5.2s）**，整套 `native-training-actions.spec.ts` **6 passed（11.8s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-training-log-aria-busy/final/`、`.../full/`；提交 `3e6eb3bc5`。
- **边界**：只验证日志读取在途的region aria-busy；训练详情其它区域/状态、全站其它loading区域aria-busy、实机AT朗读/独立视觉未验，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2 续：算力节点总览根region增加aria-busy（保持42.24.614）

- **真实缺口**：`ServiceNodesOverview.vue`已有按钮spinner和节点动作loading，但根`<section class="catalog-preview node-overview">`无`aria-busy`，辅助技术无法获知整个节点总览在刷新或节点写操作中。
- **最小修复**：根本地region绑定`:aria-busy="busy||!!actionBusy||nodeSaving"`，聚合列表读取与节点动作/保存真实态；不改读/筛选/取消/陈旧提示/轮换/新增编辑删除API合同或布局。
- **真实Chrome**：扩展 `service-nodes.spec.ts --grep "displays server facts"`：800ms刷新在途时“服务节点只读总览”region `aria-busy="true"`，完成且刷新按钮退出loading/enabled后`"false"`；原筛选/返回取消/陈旧恢复均过。定向 **1 passed（5.0s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-service-nodes-aria-busy/final/`；提交 `ab477ceec`。
- **边界**：只动态验证手动刷新在途的aria-busy；actionBusy/nodeSaving合并只由绑定推导未逐一动态量测；其它区域aria-busy、实机AT朗读/视觉未验，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2 续：存储管理根区域aria-busy（保持42.24.614）

- **真实缺口**：`StorageManagement.vue`已有按钮/表格loading，但根`<section aria-label="存储管理">`没有区域级`aria-busy`，辅助技术无法感知该页多路角读取或写入在途。
- **最小修复**：根section绑定`:aria-busy="loading||busy||artifactsLoading||usageLoading"`，聚合原真实态；不改存储API/写入/section门控/错误/陈旧/归档操作合同。
- **真实Chrome**：扩展现有D38存储用例：暂扣storage-source GET的“刷新”期间根region `aria-busy="true"`，放行成功/enabled后`"false"`；切到产物归档节、暂扣model-artifacts/config GET的“刷新归档配置”期间也为true，放行恢复后false。原有来源503陈旧/恢复、归档配置读取与宽度断言仍过。定向 **1 passed（4.6s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-storage-aria-busy/final/`；提交 `bc9bce76f`。
- **边界**：只动态验证来源与归档两路hold；usageLoading/busy写入合并只由绑定推导未逐一动态量测；其它loading区域aria-busy、实机AT朗读、独立视觉未验，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2 续：标签审计面板根加载语义aria-busy（保持42.24.614）

- **真实缺口**：`LabelAudit.vue` 已有按钮spinner/`el-skeleton`与真实busy状态，但根`section.audit-panel`没有区域级`aria-busy`，辅助技术只能在具体控件上感知加载。
- **最小修复**：根section绑定`:aria-busy="busy||samplePending"`，复用原真实busy（所有run读取/写操作）与样例读取态；不改busy归属、样例/身份/取消/写合同或layout。
- **真实Chrome**：扩展现有标签审计用例，在暂扣manual-history GET的历史刷新期间断言`标签审计与修复`region `aria-busy="true"`；放行成功、按钮退出loading/enabled后断言`aria-busy="false"`；next/latest历史翻页、任务状态刷新等原流程仍过。定向 **1 passed（4.5s）**，整套 `label-management.spec.ts` **5 passed（14.6s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-label-audit-aria-busy/final/`、`.../full/`；提交 `e611a4334`。
- **边界**：只验证标签审计面板区域aria-busy（在历史刷新在途时）；样例样本Pending的aria busy只由绑定推导未动态量测；其它区域aria-busy、实机AT朗读、真实worker/视觉未验，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2 续：AI视觉模型面板加载暴露aria-busy（保持42.24.614）

- **真实缺口**：AI配置视觉模型面板已有刷新按钮spinner与表格v-loading，但根`<section class="panel settings-panel">`无区域级`aria-busy`，不利于辅助技术获知模型列表刷新在途。
- **最小修复**：根section绑定`:aria-busy="loadingModels"`（同一真实状态）；不改模型列表/刷新API、保存/删除/诊断/提示词行为。
- **真实Chrome**：扩展现有AI配置用例：暂扣models GET期间断言模型面板`aria-busy="true"`；放行成功/刷新按钮退出is-loading并enabled后断言`aria-busy="false"`。提示词/窄屏/容量诊断等原流程仍通过；定向 **1 passed（6.1s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-ai-model-aria-busy/final/`；提交 `7d2f3db62`。
- **边界**：仅AI模型面板的区域加载语义；其它loading区域aria-busy、实机辅助技术朗读、视觉未验，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2 续：AI提示词面板加载暴露aria-busy给辅助技术（保持42.24.614）

- **真实缺口**：上一轮提示词面板重试已有按钮spinner/行内loading，但面板根`<section class="panel ai-prompt">`没有`aria-busy`，屏幕阅读器只有视觉/按钮状态，缺少区域级加载语义。
- **最小修复**：根section绑定`:aria-busy="loading"`（继承父层真实loading，不新增状态或改API/保存/删除/预览/模型行为）。
- **真实Chrome**：扩展同一AI配置提示词失败重试用例：暂扣重试GET期间断言`.ai-prompt` `aria-busy="true"`；放行成功、新模板可见/error+stale清除后断言`aria-busy="false"`，重试按钮仅在成功后消失；定向 **1 passed（6.3s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-ai-prompt-aria-busy/final/`；提交 `8c28b684c`。
- **边界**：只给提示词面板根加载语义；其它loading区域aria-busy、辅助技术实机朗读、独立视觉未验，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2 续：AI提示词加载失败保留上下文，重试按钮真实loading（保持42.24.614）

- **真实缺口与试错**：`AiPromptSettings.vue` 错误旁“重试”无图标/loading。首次只给按钮补loading的真实Chrome测试失败，定位到`AiConfiguration.reloadPrompts`在发请求时就清空`promptLoadError`，导致错误区/重试按钮瞬间卸载，既无可见按钮反馈也过早丢掉失败上下文。
- **最小修复**：`reloadPrompts`改为开始时保留上次`promptLoadError`，只有成功读取新`prompts`后才清错；失败仍设同一错误，旧rows/stale提示保持。于是错误区/重试按钮在重试期间仍挂载：`AiPromptSettings.vue`补共享Refresh图标和`:loading="loading"`。未改提示词API、模型读取、保存/删除/预览合同或模型刷新行为。
- **真实Chrome**：扩展 `app-shell.spec.ts --grep "AI configuration marks retained visual model rows stale"`：提示词刷新失败后旧row/错误/stale可见，解除503后以新`holdPromptRetry`暂扣重试GET；点“重试”后按钮is-loading/disabled、加载前/中宽度差≤1px；放行后新模板替换、error/stale清零且重试按钮仅在成功后消失（读取共3次）。定向 **1 passed（5.9s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-ai-prompt-retry-loading/final2/`；提交 `abf127b7f`。
- **边界**：只验证提示词错误重试/旧上下文清除时点；模型列表保错/刷新loading仍沿前轮；提示词保存/删除/预览、全站剩余按钮/视觉/缩放未穷举，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2 续：标签审计历史“更早记录/返回最新”按方向loading（保持42.24.614）

- **真实缺口**：`LabelAudit.vue`“审计与修复任务记录”折叠面板中的“更早记录/返回最新”原先直接`run(()=>readHistory(...))`，只受共享busy禁用；翻页/回最新读取时没有按钮自身loading，也没有按方向区分，无法直接复用页头手动刷新标志。
- **最小修复**：新增`manualHistoryNavigation`（``/next/latest`）与`navigateHistory(direction)`；入口检查其他手动刷新/导航/busy防重入，内部仍`run(()=>readHistory(direction==='next'?historyNext:'') )`保留原busy/error/emit/取消守卫并在finally复位。两按钮补共享Refresh图标与各自方向loading；页头“刷新任务记录”的guard也把导航状态纳入。原记录cursor/read API/审计修复写合同不变。
- **真实Chrome**：扩展 `label-management.spec.ts --grep "label audit manual history refresh"`：先真实点开折叠summary（按钮原本折叠不可见，已修正测试路径），历史夹具`next_cursor:'older'`。暂扣“更早记录”GET后按钮is-loading/disabled、加载前/中宽度差≤1px，放行恢复到返回最新可用；再暂扣“返回最新”GET后同样is-loading/disabled/宽度差≤1px，放行后该按钮按状态消失（已回最新）、更早记录/页头刷新恢复可用，历史读取共4次。定向 **1 passed（4.3s）**；整套 `label-management.spec.ts` **5 passed（14.8s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-label-audit-history-nav-loading/final3/`、`.../full/`；提交 `46e7a961e`。
- **边界**：只量测审计历史两方向手动翻页；折叠summary本身、样例/审计修复写/取消/重试、真实worker与独立视觉未验，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2 续：存储管理“刷新归档配置”补loading/单飞（保持42.24.614）

- **真实缺口**：`StorageManagement.vue`的 `readArtifactStorage` 无loading/单飞，归档配置区按钮 `@click` 原无图标/loading；在途可重复点击，且无按钮反馈。归档区默认隐藏（需点“产物归档”节），测试首次点击时不可见，已修正为先切换到真实归档节。
- **最小修复**：新增`artifactsLoading` ref；`readArtifactStorage`入口忙时return防重入，终态finally复位（保留错误/身份/abort检查与原API）；按钮补共享Refresh图标、`:loading="artifactsLoading"`。存储源刷新/画面其他section/生命周期/导入API不变。
- **真实Chrome**：扩展 `app-shell.spec.ts --grep "storage management marks retained sources stale"`：在既有来源刷新/503陈旧/恢复后点击“产物归档”节显示归档区，暂扣下一次`/api/v64/model-artifacts/config` GET并刷新：按钮is-loading/disabled、加载前/中宽度差≤1px；放行恢复enabled，归档读取共2次（含首次挂载）。定向 **1 passed（5.3s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-storage-artifact-refresh-loading/final2/`；提交 `4b5368c2a`。
- **边界**：只量测归档配置手动刷新；归档配置保存/删除/校验、`readUsage/readArtifactStorage`失败恢复、其它section按钮与独立视觉未验，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2 续：算力节点总览“刷新节点”改真实spinner/稳定宽度（保持42.24.614）

- **真实缺口**：`ServiceNodesOverview.vue` 的刷新按钮在忙时换文字“读取中…”并disabled，无图标/`is-loading`；且每态文本长度变化会改按钮宽度。虽不是单纯disabled，但非统一真实loading。
- **最小修复**：补共享`Refresh`图标并绑定`:loading="busy"`，按钮文本固定“刷新节点”（loading由Element Plus自动禁用并换spinner，完成后恢复）；不改变`load`、筛选本地逻辑、返回取消、陈旧快照或节点写操作合同。
- **真实Chrome**：扩展 `service-nodes.spec.ts --grep "displays server facts"`：复用夹具的800ms延迟（hold=true）点击刷新，按钮is-loading/disabled、加载前/中boundingBox宽度差≤1px；等待读取完成后is-loading清除且enabled，原筛选/取消aborted/陈旧与恢复用例仍通过。定向 **1 passed（5.7s）**，整套 `service-nodes.spec.ts` **4 passed（7.6s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-service-nodes-refresh-loading/final/`、`.../full/`；提交 `cffeb7451`。
- **边界**：只量测总览手动刷新；节点管理/轮换/连接测试/删除等操作按钮、真实节点硬件与独立视觉未验，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2 续：外部发布页“刷新”补聚合手动loading与防重入（保持42.24.614）

- **真实缺口**：`ExternalPublish.vue` 独立页顶部“刷新”按钮只有`@click=refreshAll`，无图标、loading及disabled；一次会触发算法/版本/发布状态三读取，重复点击没有按钮防重入。第一次绑定试验用了不存在/错误的`reads.busy.status`（实际状态读取键为`publication`），被真实Chrome测试当场发现：算法/版本读完时手动loading提前复位，而发布状态仍被暂扣。
- **最小修复**：补共享Refresh图标与`refreshingAll`手动状态；`refreshAll`在同一次手动刷新未完成时直接return；watcher聚合`reads.busy.algorithms||reads.busy.versions||reads.busy.publication`，仅在都清除后复位，按钮`:loading="refreshingAll"`。原refreshAll触发的三个读取、embedded模式、对账/发布写及所有身份合同未改。
- **真实Chrome**：扩展 `native-external-publish.spec.ts --grep "verifies remote state"`：远端对账通过后暂扣一次`/api/v64/external-publish/projects/p/algorithms/a/versions/v` GET（publication busy），点击页头“刷新”后按钮is-loading/disabled，加载前/中宽度差≤1px；放行恢复enabled，状态读取计数增加；原有零publish写入/远端核对用例通过。定向 **1 passed（3.8s）**，整套该spec **2 passed（5.9s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-external-publish-refresh-loading/final2/`、`.../full/`；提交 `2484db4cc`。
- **边界**：只量测手动refreshAll；嵌入算法库dialog模式、按钮点击期间其他单个读操作、全站剩余disabled-only按钮与独立视觉未验，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2 补证：AI任务详情2秒静默轮询不触发手动loading（保持42.24.614）

- **补证目标**：上轮明确未动态验证的边界：`AiTasks.vue` 用`manualDetailRefreshing`隔离自动轮询与手动刷新，运行中任务每2秒轮询共用`detailBusy`，不应让“刷新进度”按钮显示手动loading。
- **真实Chrome**：扩展 `native-ai-tasks.spec.ts --grep "manual progress refresh"`：初始AWAITING_CONFIRMATION完成手动loading/宽度检查后，将详情响应状态设为RUNNING并再次手动刷新；成功返回后定时器2秒发起自动轮询，夹具`holdNext`再次暂扣该详情GET（第4次detail读取）。在detailBusy/自动轮询在途时断言“刷新进度”按钮 **没有is-loading且enabled**；放行后detail读取完成到4次。定向 **1 passed（7.7s）**，整套 `native-ai-tasks.spec.ts` **4 passed（9.8s）**；无新增产品代码（产品提交`d261a53f9`）。证据 `artifacts/test-runs/20261223-v4-u2-ai-detail-poll-scope/final/`、`.../full/`；仅测试提交 `926145668`。
- **边界**：证明此按钮的自动轮询不闪手动loading；其他详情动作/全站剩余按钮与独立视觉未验，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2 续：标签审计“刷新状态”补仅手动loading（保持42.24.614）

- **真实缺口**：`LabelAudit.vue` 任务行的“刷新状态”原仅绑共享`busy`且无图标loading；busy也覆盖运行审计/修复/取消/重试，不可直接作为此按钮loading。
- **最小修复**：新增`manualTaskRefreshing`与`refreshTaskState`包装，绑定当前task_id调用既有`readTask`/`run`并挡重复手动点击，finally复位；按钮补共享`Refresh`图标与`:loading`，保留`:disabled="busy"`。不改任务身份/审计修复写入/cancel/retry/unknown合同；同页样例/历史下一页按钮未改。
- **真实Chrome**：扩展现有标签审计具名用例，历史夹具注入一条RUNNING完整性审计任务并出现“完整性审计 · 处理中”；`holdTask`暂扣`/api/v62/projects/p/material-batches/audit-task` GET后点击任务行“刷新状态”：按钮is-loading/disabled，加载前/中宽度差≤1px；放行恢复enabled、审计标题/状态保持，任务详情手工读取1次。历史记录刷新检查仍在同用例通过。定向 **1 passed（3.9s）**；整套 `label-management.spec.ts` **5 passed（12.5s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-label-audit-task-loading/final/`、`.../full/`；提交 `c4ae5a5a1`。
- **边界**：只验证RUNNING审计任务的手动状态刷新；样例/更早/下一页、运行/修复/取消/重试写按钮loading与实际审计写入/真实worker/独立视觉未验，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2 续：标签审计“刷新任务记录”补仅手动loading（保持42.24.614）

- **真实缺口**：`LabelAudit.vue` 的“刷新任务记录”只以共享`busy`禁用且无图标loading；`busy`还覆盖运行完整性审计、修复/取消/重试等写操作，直接绑loading会在别的操作时误示为刷新加载。
- **最小修复**：新增`manualHistoryRefreshing`与`refreshHistory`包装，显式点击才置真并挡重入；内部仍`run(()=>readHistory())`复用原busy/error/emit busy/取消守卫，finally复位。按钮补共享`Refresh`图标与`:loading="manualHistoryRefreshing"`，原`:disabled="busy"`保留防重入。未改审计/修复写接口、记录读取、分页/未知/取消或安全合同；其它“刷新状态/刷新…任务”按钮未在本轮改动。
- **真实Chrome**：`label-management.spec.ts`新增具名用例 **1 passed（3.9s）**：真实构建标签审计tab，夹具只读label-schema并`holdNext`暂扣`/api/v62/projects/p/material-batches`装订GET；点击“刷新任务记录”后is-loading/disabled，加载前/中宽度差≤1px；放行恢复enabled，记录请求恰2次。整套新增后 `label-management.spec.ts` **5 passed（14.0s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-label-audit-refresh-loading/final/`、`.../full/`；提交 `c778a9abd`。
- **边界**：只量测标签审计手动刷新任务记录；同组件“刷新状态”、刷新样例/历史下一页、审计运行/取消/重试操作按钮及全站剩余disabled-only/视觉未穷举，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2 续：AI标注任务详情“刷新进度”补仅手动loading（保持42.24.614）

- **真实缺口**：`AiTasks.vue` 详情抽屉“刷新进度”按钮原先仅受actionBusy约束、无前置图标/loading；手动读取详情时按钮无加载态、且可重复点击。共享 `detailBusy`还用于2秒静默轮询，直接绑它会让按钮在自动轮询时持续闪spinner。
- **最小修复**：新增`manualDetailRefreshing` ref和`refreshDetail` wrapper，仅显式点击置真/防重入/在finally复位；按钮补共享`Refresh`图标、`:loading="manualDetailRefreshing"`、`:disabled="!!actionBusy||manualDetailRefreshing"`。`loadDetail`、自动轮询、详情错误、动作busy与列表/审核路由不变。
- **真实Chrome**：`native-ai-tasks.spec.ts`新增具名用例 **1 passed（4.2s）**：任务为不触发静默轮询的AWAITING_CONFIRMATION；点“查看进度”打开抽屉后暂扣下一次详情GET，点击“刷新进度”按钮is-loading/disabled、加载前/中宽度差≤1px；放行恢复enabled/任务名保持，详情读取恰2次。整套新增后 `native-ai-tasks.spec.ts` **4 passed（6.4s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-ai-task-detail-refresh-loading/final/`、`.../full/`；提交 `d261a53f9`。
- **边界**：未用运行中任务实际等2秒验证“轮询不触发manual loading”；从代码仅手动flag推导，不声称已动态实测该边界。其他详情动作、全站剩余按钮与独立视觉未验，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2 续：训练素材选择器“刷新”补按读取态的loading（保持42.24.614）

- **真实缺口**：`TrainingMaterialPicker.vue` 的“刷新”只由 `busy`（=s.loading||s.bulkPending||s.confirmPending）disabled，无前置图标/`:loading`；点刷新重新读取素材时只是变灰。若把loading也绑整个busy，会把批量操作/确认态误显示成刷新加载。
- **最小修复**：补共享 `Refresh` 图标，`:loading="s.loading"` 仅反映素材页读取；`:disabled="s.bulkPending||s.confirmPending"` 保留批量和确认时的防重入；loading自身disable。`a.reload()`、选择/引用/分页/清选/Draft owner未改。
- **真实Chrome**：扩展 `training-picker.spec.ts --grep "Vue picker keeps original Draft owner"`：既有首次选材确认→重开后续页，以新`holdMaterials`在`/training-materials` GET暂扣并点刷新：按钮is-loading/disabled、加载前/中boundingBox宽度差≤1px、可见行保持；放行后恢复enabled并继续原清选/冻结/排他/失败回执/legacy回退全链。定向 **1 passed（7.6s）**；整套 `training-picker.spec.ts` **4 passed（8.1s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-training-picker-refresh-loading/final/`、`.../full/`；提交 `2f4467669`。
- **边界**：只量测正常读取时的刷新按钮；批量/确认态下该按钮仍按显式disabled，不声称有loading；其它picker按钮、全站剩余disabled-only按钮与独立视觉未验，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2 续：标签统一任务“刷新状态”补手动loading反馈（保持42.24.614）

- **真实缺口与试错**：`LabelUnify.vue` 的手动“刷新状态”原先只`disabled="busy"`；`busy`仅由创建/恢复设置，`readTask`未设置它，直接绑busy测试不会出现loading。`readTask`每2秒还会定时静默读取，若统一用busy会让按钮持续闪现/禁用，影响状态核对。
- **最小修复**：新增独立`refreshing` shallowRef，仅显式手动刷新调用`readTask(id,true)`时置真；按钮补共享Refresh图标与`:loading="refreshing"`，`manualRefresh`挡住重复手动点击；完成后finally清relative flag。定时读取仍`readTask(id)`静默，原`busy`用于创建/恢复/取消和`canStart`不改；若手动读在途，readTask原有abort旧controller、任务身份/源标签/目标一致校验、日志/cancel/任务恢复语义保留。
- **真实Chrome**：扩展 `label-management.spec.ts --grep "label unification keeps exact sources"`：刷新前`merge-1`任务在RUNNING并已取消CANCEL_REQUESTED；夹具新`holdTask`暂扣任务GET，点击“刷新状态”后按钮is-loading/disabled、加载前/中boundingBox宽度差≤1px；放行后状态CANCELLED显示“已取消”，恢复enabled；创建仅1次、取消仅1次、源/目标标签、日志链接与恢复不重提未变。定向 **1 passed（7.7s）**（修前绑定busy会失败，确认测到真实缺口）；整套 `label-management.spec.ts` **4 passed（16.7s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-label-unify-refresh-loading/final2/`、`.../full/`；提交 `7ebeff5b5`。
- **边界**：只补标签统一任务的手动刷新状态；标签完整性审计/历史修复等其它按钮、静默轮询的视觉与非手工loading、全站与独立视觉未穷举，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2 续：训练详情“刷新日志”补真实loading与宽度稳定（保持42.24.614）

- **真实缺口**：`TrainingTasks.vue` 训练详情“日志与诊断”内的“刷新日志”按钮无前置图标与`:loading`；日志读取在途虽显示“正在加载日志”文字，但按钮自身仍可重复点击且无按钮级反馈。
- **最小修复**：补共享 `Refresh` 前置图标并绑定 `:loading="reads.busy.log"`；在途同槽图标换spinner、自动disabled、宽度稳定，完成后恢复。仍调用同一`loadLog(task.task_id)`，未改日志读取/旧内容保留/错误/read-only合同；详情`刷新详情`和自动轮询按钮未修改。
- **真实Chrome**：扩展 `native-training-actions.spec.ts --grep "training detail retains previous logs"`：在真实样本日志已显示并设置503前，通过新可选`logHold`暂扣下一次 `/api/projects/p/jobs/t/log` GET；点击刷新日志后按钮is-loading/disabled、加载前/中宽度差≤1px；放行后恢复enabled并保留旧`epoch 1 loss 0.4`、显示503错误，再解除故障重读清错且新epoch100内容通过。定向 **1 passed（4.4s）**，整套 `native-training-actions.spec.ts` **6 passed（10.3s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-training-log-refresh-loading/final/`、`.../full/`；提交 `0eb7fbd59`。
- **边界**：只补训练详情日志刷新按钮；详情“刷新详情”、自动轮询/其他details动作的loading、全站剩余disabled-only按钮与独立视觉未穷举，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2 续：版本转换历史“刷新”补真实loading与宽度稳定（保持42.24.614）

- **真实缺口**：`ConversionHistory.vue` 的“刷新”按钮（调用 `load(true)` 带force刷新）只绑定 `:disabled="reads.busy.history"`，无前置图标/`:loading`；读历史在途只变灰。同行“查询记录”早已loading，刷新入口不一致。
- **最小修复**：补共享 `Refresh` 图标，并将disabled-only改为 `:loading="reads.busy.history"`。Element Plus在途同槽图标换spinner并自动disabled，宽度稳定，完成后恢复；仍调用同一 `load(true)`，保留force=true、history/stale旧快照/错误、分页/筛选/external weights和只读诊断证据合同。
- **真实Chrome**：扩展 `model-browse.spec.ts --grep "summary, lazy versions"`：从模型资产进入转换历史首屏成功（105条）后，以夹具新`holdHistory`暂扣下一次 `/api/v42/.../deployments` GET；点击“刷新”后按钮is-loading/disabled，加载前/中boundingBox宽度差≤1px；放行后恢复enabled且首屏105条保持，接着原第2页/详情/证据/返回恢复链路仍通过。定向 **1 passed（6.2s）**，整套 `model-browse.spec.ts` **2 passed（7.5s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-conversion-history-refresh-loading/final/`、`.../full/`；提交 `e8428427b`。
- **边界**：只量测首屏force刷新在途；external-imports/weights错误重试小按钮、多次分页并发及独立视觉未单独量测，全部版式/其他disabled-only按钮仍待；U2不关闭，未推送/CI未验。

## 2026-12-23 · V4 U2 续：模型资产“刷新版本”延迟加载/宽度稳定补证（保持42.24.614）

- **补证范围**：`c51a0dd24` 已为“刷新版本”按钮补Refresh图标和`:loading="reads.busy.versions"`，上一轮仅算法按钮延迟量测。本轮只扩展测试夹具：`model-browse` setup增加`holdVersions`/`releaseVersions`，在已选择算法00且版本列表首轮成功显示两个“当前版本”后，暂扣下一次版本列表GET（不是详情GET）。
- **真实Chrome**：点击“刷新版本”后按钮 `is-loading`、disabled，加载前/中 boundingBox宽度差≤1px；放行后恢复enabled，版本列表仍显示两个“当前版本”，随后原版本详情/只读证据/转换记录/交付入口全链回归通过。定向 **1 passed（7.9s）**，整套 `model-browse.spec.ts` **2 passed（7.8s）**。无新增产品代码；证据 `artifacts/test-runs/20261223-v4-u2-model-versions-refresh-loading/final/`、`.../full/`；提交 `0aa7a130e`。
- **边界**：现两个模型资产刷新按钮均有真实Chrome延迟状态/宽度证据；仍仅隔离夹具，无全站按钮式覆盖/视觉/生产，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2 续：模型资产“刷新算法/刷新版本”补真实loading（保持42.24.614）

- **真实缺口**：`ModelAssets.vue` 的“刷新算法”“刷新版本”只有disabled条件，无前置图标/`:loading`；读取模型列表或版本列表时按钮只变灰。版本按钮原 `:disabled="!selected||reads.busy.versions"` 将选择校验与busy混在一起。
- **最小修复**：两按钮补共享 `Refresh` 图标，分别绑定 `:loading="reads.busy.algorithms"` 与 `:loading="reads.busy.versions"`；版本按钮保留 `:disabled="!selected"` 作为无选择守卫，busy 禁用交由loading。加载时同槽图标换spinner、disabled、宽度稳定；成功后恢复。未改 model-browse read API、项目隔离、版本懒加载、筛选/选中、详情/转换历史/交付或错误语义。
- **真实Chrome**：扩展 `model-browse.spec.ts --grep "project switch cancels old version detail"`，暂扣项目切换后下一次 `/api/v12/projects/q/algorithms` GET 且同时设403：点击刷新算法后is-loading/disabled，加载前/中boundingBox宽度差≤1px；解除暂扣收到原403错误，随后解除拒绝再刷新恢复“选择算法新项目算法”。定向 **1 passed（4.1s）**；整套 `model-browse.spec.ts` **2 passed（7.3s）**；`npm run build --prefix frontend`通过。证据 `artifacts/test-runs/20261223-v4-u2-model-assets-refresh-loading/final/`、`.../full/`；提交 `c51a0dd24`。
- **边界**：仅算法按钮有延迟加载量测；版本按钮由共用图标/loading绑定与编译、整套回归覆盖但未单独延迟/量测，也未验证每次真实版本加载的视觉；其他disabled-only按钮与独立视觉未穷举；U2不关闭，未推送/CI未验。

## 2026-12-23 · V4 U2 续：AI标注任务列表刷新补真实loading与宽度稳定（保持42.24.614）

- **真实缺口**：`AiTasks.vue` 的“刷新任务列表”只绑定 `:disabled="reads.busy.tasks"`，无前置图标/`:loading`；任务列表在途只变灰，没有按钮级加载反馈。
- **最小修复**：补共享 `Refresh` 前置图标并改 `:loading="reads.busy.tasks"`。加载时spinner替代同槽图标并自动disabled、宽度稳定；完成后恢复。未改cursor/status查询参数、v60 reader API、行点击/详情或useReadScope的陈旧/取消语义；详情里的“刷新进度”按钮未在本轮改动。
- **真实Chrome**：扩展 `native-ai-tasks.spec.ts --grep "rejects foreign project rows"`，在身份拒绝→重试空列表成功后暂扣下一次 `/api/v60/projects/p/annotation-tasks` GET：点击按钮后is-loading且disabled，加载前/中boundingBox宽度差≤1px；释放后恢复enabled、空列表状态保持。定向 **1 passed（3.7s）**，该spec整套 **3 passed（5.6s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-ai-tasks-refresh-loading/final/`、`.../full/`；提交 `9ad1a50a6`。
- **边界**：仅刷新任务列表按钮；详情“刷新进度”、自动轮询/详情按钮loading和其余disabled-only按钮未穷举；独立视觉未验，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2 续：训练任务刷新图标按钮补真实loading（保持42.24.614）

- **真实缺口**：`TrainingTasks.vue` 刷新任务按钮虽已有 `Refresh` 图标，但只有 `@click="refresh"`，未绑定 `:loading` 或禁用；列表读取期间无按钮内加载反馈，还能重复点击发出刷新。其`refresh()`同时调用列表/详情读取。
- **最小修复**：按钮绑定 `:loading="reads.busy.tasks"`；在途时 Element Plus 用spinner替换原Refresh图标并自动disabled，宽度稳定；列表读取完成后恢复可用。未改`refresh()`、筛选/详情请求、useReadScope取消/错误/陈旧read或任务状态合同。
- **真实Chrome**：扩展 `training-tasks-native.spec.ts --grep "training list distinguishes initial loading"`，在初次加载空列表后暂扣下一次tasks GET：点击刷新后is-loading且disabled，加载前/中boundingBox宽度差≤1px；释放后恢复enabled并显示原503错误与上次空列表，随后失败解除再刷新清错。用例 **1 passed（3.9s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-training-refresh-loading/final/`；提交 `592512789`。
- **边界**：仅量测列表读取时的刷新按钮；`loadDetail`并行读取的loading未单独量测，未重跑该文件全部用例；全站其它disabled-only/无loading按钮及视觉仍待，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2 续：厂商/芯片字典“刷新”补真实loading与宽度稳定（保持42.24.614）

- **真实缺口**：`CatalogPreview.vue` 厂商目录/芯片型号区各自的“刷新”按钮（在只读预览和正式管理层共用）仅 `:disabled="busy[...]"` 且无前置图标；刷新在途只是变灰，缺按钮级加载反馈。
- **最小修复**：两个由 `v-for entity` 渲染的按钮统一补共享 `Refresh` 图标和 `:loading="view.busy[entity]"`；仍保留芯片区无当前厂商时的disabled条件。加载时同槽 Refresh→spinner、is-loading+disabled、宽度稳定；完成后恢复并可再次操作。未改catalog store、分页/查询、权限、编辑/检测/删除或写API。
- **真实Chrome**：扩展 `catalog-preview.spec.ts --grep "vendor catalog row click"`：在既有行点击/按钮隔离/键盘选择之后，以夹具的只读延迟模式点击厂商区“刷新”，断言按钮 `is-loading`、disabled、加载前/中 boundingBox宽度差≤1px；请求结束恢复enabled且当前厂商仍为计算厂商02。定向 **1 passed（6.3s）**；整套该spec **5 passed（20.8s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-catalog-refresh-loading/final/`、`.../full/`；提交 `c623d79c0`。
- **边界**：仅验证厂商区刷新按钮；芯片区的同构loading由共用模板/同一busy绑定和编译检查覆盖但未单独延迟量测（全量spec回归含芯片路径）；全站其他disabled-only按钮、真实管理写/检测/视觉仍待，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2 续：存储管理“刷新”补齐真实loading且宽度稳定（保持42.24.614）

- **真实缺口**：`StorageManagement.vue` 刷新按钮已有 `Refresh` 图标，但只绑定 `:disabled="busy||loading"`，没有 `:loading`；列表刷新在途只变灰，不呈现按钮内加载态。与刚修AI模型刷新按钮同类。
- **最小修复**：改 `:icon="Refresh" :loading="loading" :disabled="busy"`（Element Plus loading 自身 disable），loading 时 Refresh 同槽替换为 spinner并呈 `is-loading`；宽度与布局稳定，加载完成后回 enabled。未改存储来源访问/写入/错误/权限契约；仍由 `load()` 单飞防重复。
- **真实Chrome**：扩展D38 suspend fixture，在成功→503旧读错/陈旧→200恢复之后暂扣下一次 `/api/v61/storage-sources` GET：点击刷新后按钮 is-loading、disabled，加载前/中 boundingBox宽度差≤1px；放行后恢复enabled，读取共4次。用例 **1 passed（3.7s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-storage-refresh-loading/final/`；提交 `92068ab8c`。
- **边界**：只补该按钮loading视觉/状态；全站其他disabled-only按钮、错误提示/视觉与独立验收未穷举，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 U2：AI配置“刷新视觉模型”补齐真实loading且加载宽度稳定（保持42.24.614）

- **真实缺口**：`AiConfiguration.vue` 刷新按钮只有 `:disabled="loadingModels"`、没有 `:loading` 和前置图标；在途期间只是禁用灰态，没有加载反馈，且若仅补 `:loading`，既有无图标按钮会因临时出现 spinner 增加宽度。真实Chrome延迟请求复现了 class 只有 `el-button is-disabled workspace-action-ghost`（无is-loading）。
- **最小修复**：给按钮补共享 `Refresh` 图标并改为 `:loading="loadingModels"`，在途时 Element Plus 的 Loading 替换同槽前置图标，按钮同时暴露 `is-loading` 与 disabled，几何宽度不变；完成后回 enabled+Refresh。未改模型列表接口、过滤/能力/权限或写操作。其它按钮加载态不做无证扩张。
- **真实Chrome**：扩展 app-shell AI配置用例，路由暂扣下一次models GET：点击后按钮is-loading+disabled，加载前/中 boundingBox宽度差≤1px；释放后恢复enabled，最终全流程（390窄屏无横溢→模型/提示词陈旧→容量诊断503/恢复→加载宽度） **1 passed（5.3s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-u2-ai-refresh-loading/final3/`；提交 `1c201ffd8`。
- **边界**：只测此具体按钮的loading/disabled/宽度恢复；全站所有按钮各种loading布局与错误消息未独立穷举，U2不关闭；未推送/CI未验。

## 2026-12-23 · V4 E41 独立验收证据索引（保持42.24.614；未签收）

- **本轮新增窄屏实测**：`app-shell.spec.ts` 的AI配置用例在初始模型/提示词加载后将视口设为390×844，断言document根横向溢出≤1px、`刷新视觉模型`与`测试与诊断`均可见，截图 `ai-configuration-390x844.png` 后恢复1440×900继续原陈旧/容量诊断流程；同用例 **1 passed（5.0s）**。证据 `artifacts/test-runs/20261223-v4-e41-ai-config-narrow/final/`；提交 `0ee5da8c4`（仅测试，无产品源码更改）。
- **41.1–41.7逐项回执**（见矩阵对应行）：只有实际覆盖的局部证据，非全站独立验收。41.1/41.2/41.3/41.4/41.5/41.7 均为 `PARTIAL / LOCALLY_VERIFIED / VISUAL_NOT_VERIFIED`；41.6 无本轮针对性验收，保持 `NOT_VERIFIED`。覆盖来源包括 U2 按钮基础态、P1-01..05 状态/几何与真实缩放、U3/U5 弹层层级/焦点/减弱动效、D29/D31/D33/D34/D35/D37/D38/D40 的失败恢复与窄屏/键盘场景。未独立目视、未全站逐页逐控逐像素签收，也没有真实硬件/生产。

## 2026-12-23 · V4 D37 续：容量证据检查失败不再保留上次成功诊断文案（保持42.24.614）

- **真实缺口**：`AiModelDiagnostics.vue` 的容量检查 `capacityTest` 失败时只显示错误，但 `capacity` 仍保留上一次成功返回的“有效并发 2 · 运维证据已核对”；连接测试/样本试跑会先清旧结果，容量检查单独不一致，用户可能把旧成功当本次结果。
- **最小修复**：`capacityTest` 在发起新请求前清空瞬态 `capacity`。失败后界面只显示该次失败错误并回落到当前模型 `inference_capacity` 的实际存量口径（夹具为“有效并发 1 · 容量未知”）；重试成功再以新结果替换并清错。未改API、容量计算、模型保存/配置、样本验证或对话协议。
- **真实Chrome**：扩展AI配置D37测试：打开“模型测试与诊断”，初始存量口径 capacity 1容量未知→容量检查成功得到policy operator_attested并发2、证据来自隔离夹具→下一次503显示“容量证据读取失败，请重试。”且旧“容量证据来自隔离夹具”消失、回落capacity1容量未知→失败解除后重试成功恢复新结果、error清除，capacity-check共3次。该用例 **1 passed（4.9s）**（原模型/提示词陈旧提示恢复流程仍过）；构建通过。证据 `artifacts/test-runs/20261223-v4-d37-capacity-stale/final/`；提交 `a95952ef0`。
- **边界**：只覆盖容量检查action临时结果；连接测试、坐标验证等其它诊断action旧结果未用失败夹具全量验证；真实模型/外部服务/独立视觉未验，未推送/CI未验。

## 2026-12-23 · V4 D29 续：清洗标注质量审计读取失败恢复与翻页陈旧防护（保持42.24.614）

- **真实缺口**：`NativeCleaning.vue.loadAudit` 出错走共享 `reportError` 写 `error`，重试成功从不清理共享错误；已有审计翻到新页若失败仍显示旧页数据却无“上次成功”标识，且没有按原请求页重试的入口。
- **最小修复**：新增独立 `auditError`/`auditRequestedPage`。`loadAudit` 开始时清审计错误并记请求页；失败只写auditError，成功换audit/auditPage并清错。模板新增独立alert、`auditError&&audit` 的role=status“当前显示上次成功读取的标注质量审计（第{{auditPage}}页）；本次读取失败，审计结果可能不是最新。”及“重试读取标注审计”按钮（使用实际失败请求页，而非上一次成功页）；加载中显示“正在读取标注质量审计…”。`selectTask`清审计状态；generation仍防旧响应。未改审计API、审批/删除/结果筛选。
- **真实Chrome**：`native-cleaning.spec.mjs --grep "清洗剔除先登记原删除计划"` **1 passed（8.7s）**：切到标注质量tab时第一次503→独立alert，原“读取标注审计”重试成功显示2已标注/21复核/3警告且alert消失；切第2页再503→旧audit-image仍可见、role=status陈指标识第1页失败、原页保留；失败解除点“重试读取标注审计”→请求精确为page2并成功，陈旧条/alert消失；audit请求队列为 [1,1,2,2]。整套 native-cleaning **2 passed（10.8s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-d29-cleaning-audit-stale/final/`、`.../full/`；提交 `9765978fe`。
- **边界**：审计只对读取失败/翻页/retry做隔离夹具验证；审计质量问题细节/长清单、独立视觉/缩放、真实worker其他状态未验；D29整项不关闭，未推送/CI未验。

## 2026-12-23 · V4 D29 续：清洗复核筛选失败保留旧结果时标记陈旧并暂停动作（保持42.24.614）

- **真实缺陷**：`NativeCleaning.vue` 的 `loadResult` 带 generation/身份防迟到，但切换 `resultFilter`/`issueFilter` 后新请求失败仍留上一筛选的 `detail.result`，筛选器已显示新值，旧行上的勾选/预检删除仍可操作；没有成功请求身份或重试当前范围入口。
- **最小修复**：新增 `resultLoading`、`resultError`、`resultQuery`（成功结果的 `[taskId,page,reviewFilter,issueFilter]` 身份）和 `resultCurrent` computed。`loadResult` 设 loading/清旧错，成功记录身份与 page，失败仅记 resultError（不再与共享 error 混用）。模板在加载新筛选而当前结果身份不符时提示“正在读取当前复核范围，以下暂为上次结果。”；失败时提示“当前显示上次成功读取的清洗复核结果；本次读取失败，结果可能不是最新。”并提供“重试当前复核范围”按钮。加载新范围或失败旧范围时，保留全部并确认/预检删除/行勾选均禁用；成功恢复后启用。`selectTask`清该状态；generation仍拒绝旧迟到响应。
- **真实Chrome**：扩展 `native-cleaning.spec.mjs --grep "清洗剔除先登记原删除计划"` **1 passed（8.1s）**：建议剔除成功后切回全部（失败照片0可见）→切建议剔除人为503，旧全部行仍留但错误陈旧提示出现、复核照片.jpg旧建议行不冒充、预检删除按钮与原行checkbox禁用→失败解除后点“重试当前复核范围”，陈旧提示消失、复核照片.jpg与已选checkbox可见且enabled、预检重新启用→原删除计划/六态回执/确认其余合同仍通过。整套 `native-cleaning.spec.mjs` **2 passed（10.2s）**；`npm run build --prefix frontend`通过。证据 `artifacts/test-runs/20261223-v4-d29-cleaning-result-stale/final2/`、`.../full/`；提交 `0f3447cfb`。
- **边界**：仅核实筛选切换/同范围重试状态和原有删除流程；标注质量审计tab、仅扫描/长清单视觉、真实worker其他状态/硬件未本轮扩验；D29不关闭，未推送/CI未验。

## 2026-12-23 · V4 D29 续：自动清洗删除回执全状态中文化与未知值安全回退（保持42.24.614）

- **补口**：`NativeCleaning.vue` 的 `removalStatusLabel` 原先对未映射状态直接显示原始值。现统一trim/uppercase后映射，未知非空值显示“状态待核对”，空值保留“待核对”；`span :title="removalReceipt.status"`保留服务端原始状态，方便诊断。已映射 QUEUED/RUNNING/SUCCEEDED/COMPLETED/PARTIAL_SUCCESS/FAILED/CANCELLED；不猜未知状态、不改回执数值/删除确认/原计划/原字节保护。
- **真实Chrome**：`native-cleaning.spec.mjs --grep "清洗剔除先登记原删除计划"` **1 passed（6.1s）**增加删除回执状态循环：QUEUED→排队中、RUNNING→执行中、PARTIAL_SUCCESS→部分成功、FAILED→失败、CANCELLED→已取消、未映射UNMAPPED_NEW→状态待核对，同时断言span title保留原raw；原删除预检、确认其余只传排除项等断言仍过。整套 `native-cleaning.spec.mjs` **2 passed（8.1s）**；`npm run build --prefix frontend`通过。证据 `artifacts/test-runs/20261223-v4-d29-cleaning-statuses/final/`、`.../full/`；提交 `854f88482`。
- **边界**：状态文案映射/回退已本地验证，但仅扫描/部分成功/失败/未知实际长清单视觉与独立壳体仍待；真实 worker 的SUCCEEDED场景沿用 `1f2ddf363`证据，不冒充全量；D29整项不关闭，未推送/CI未验。

## 2026-12-23 · V4 D28 AI 创建：模型 radiogroup 补标准方向键/单一Tab停靠（保持42.24.614）

- **真实缺口**：`AiCreate.vue` 模型卡片已有 `role=radiogroup` 与 `role=radio/aria-checked`，但每个模型按钮都是 Tab 停靠且没有方向键处理；键盘用户需逐个 Tab 浏览、方向键不能选择，ARIA单选组键盘合同不完整。
- **最小修复**：`modelKeyboardCurrent` 决定roving tabindex：当前选中模型在可见筛选结果中则仅它 tabindex0，否则筛选结果第一个为0；所有模型按钮其余为-1。每个 enabled radio 绑定 ArrowLeft/Up→前一个enabled radio、ArrowRight/Down→后一个（循环），`moveModelRadio` 调用既有 `chooseModel` 并同步焦点到新radio；click原行为不变。未有配置改动/默认值/API/冻结/创建/回执语义变更。
- **真实Chrome**：扩展 `native-ai-create.spec.ts --grep "AI create freezes a large selection"` **1 passed（7.1s）**：进入模型与配置步骤后，默认视觉模型aria-checked true/tabindex0，备用模型-1；ArrowRight→备用获焦且checked/tabindex0，ArrowDown→回主，ArrowLeft→备用，ArrowUp→主；搜索“备用”隐藏当前模型时备用成为唯一tabindex0，清空搜索后主模型仍checked/tabindex0/备选-1；后续冻结、试跑、标签、next、确认创建及原请求恢复全链路仍过。`npm run build --prefix frontend`通过。证据 `artifacts/test-runs/20261223-v4-d28-ai-create-keyboard/final2/`；提交 `6ed206d2f`。
- **边界**：仅模型单选卡片键盘行为；标签多选、AI预览/审核、真实模型调用、独立视觉/缩放/真实硬件未本轮验收，D28整项不关闭；未推送/CI未验。

## 2026-12-23 · V4 D35 厂商字典：整行切换厂商并保持行内动作独立（保持42.24.614）

- **真实缺口**：`CatalogPreview.vue` 厂商列表原先只有名称按钮可切换当前厂商并加载对应芯片；点击“芯片数/状态”等普通单元格没有反馈，与“整行切厂商”的预期不一致。
- **最小修复**：厂商表加 `@row-click`，仅 `entity==='vendors'` 且事件目标不在 `button/a/input/select/textarea/label/[role=button]/[role=menuitem]/.el-dropdown/.el-popper` 内时调用既有 `view.choose(row.id,row.name)`。名称按钮继续保留并负责键盘可访问；原 `preview-selected` 仍只标当前厂商，另加 `.preview-vendor-row` cursor:pointer。芯片行点击不切厂商；详情/编辑/更多等动作不触发选厂商。未改查询、分页、权限、检测、写入或目录Owner。
- **真实Chrome**：`catalog-preview.spec.ts --grep "vendor catalog row click"` **1 passed（4.8s）**：初始瑞芯微/vendor-0→点计算厂商01行的状态单元格，当前厂商切为01且实际发出 chips vendor_id=vendor-1 请求→点原厂商行的“查看详情”按钮，drawer打开但当前仍为01（按钮不误触整行）→关闭后对计算厂商02名称按钮键盘 Enter 切换，仅新增一次vendor-2 chips请求。完整该spec **5 passed（20.9s）**（原分页/只读/失败重试/导航取消/状态标签/控件宿主回归均过）。`npm run build --prefix frontend`通过。证据 `artifacts/test-runs/20261223-v4-d35-vendor-row/final/`、`.../full/`；提交 `4dfca87ff`。
- **边界**：只验证隔离catalog预览；正式管理写动作/检测、真实转换硬件、独立视觉/缩放未重新验收；D35整项不关闭，未推送/CI未验。

## 2026-12-23 · V4 D40 续：同步历史增加只读刷新与陈旧快照标识（保持42.24.614）

- **补口**：`changlian-sync.ts`共享同步状态新增 `historyUpdated`，成功 `loadHistory` 时记录时间；被平台对接页解构为 `syncHistoryUpdated`。`PlatformIntegration.vue` 的“最近同步历史”新增只读“刷新同步历史”按钮（loading绑定`syncHistoryReading`）调用既有 `readSyncHistory`；`syncHistoryError&&syncHistory.length` 时显示 role=status `.platform-load-stale`：“当前显示上次成功读取的同步历史快照（时间）；本次刷新失败，同步历史可能不是最新。”成功重读清错/更新时间、换新行。共享组合原供其他消费者使用的接口只新增字段，原状态/历史/轮询/取消合同不改。
- **真实Chrome**：扩展平台对接首条：初始sync-1/sync-2/部分成功/部分产品同步失败可见→点击新按钮503旧行仍见+陈旧提示→200恢复清除提示且旧历史仍正确；首条 **1 passed（7.3s）**、整套 `native-platform-integration.spec.ts` **3 passed（11.2s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-d40-platform-history-stale/final/`、`.../full/`；提交 `4b147efde`。
- **边界**：D40列出的平台配置/交付映射/发布对账/日志汇总+明细/PT权重/同步历史目前都有隔离Chrome失败→恢复陈旧证据；仍无真实外部平台、独立视觉、缩放和全站消费者连测；不将整项D40标独立验收，未推送/CI未验。

## 2026-12-23 · V4 D40 续：PT 下载状态增加显式刷新与陈旧快照提示（保持42.24.614）

- **补口**：`PlatformIntegration.vue` 的 PT 权重只读分类此前仅首读，界面没有刷新入口。新增显式“刷新权重状态”按钮（loading 绑定 `reads.busy.weightStatus`）调用既有 `readWeightStatus`；成功记 `weightUpdated` 时间。刷新503保留旧 `weightStatus` 时显示 role=status `.platform-load-stale`：“当前显示上次成功读取的 PT 下载状态（时间）；本次刷新失败，权重状态可能不是最新。”成功重读清错/更新时间并显示新的只读分类；原下载/上传不触发、项目隔离与只读提示不变。
- **真实Chrome**：扩展 `native-platform-integration.spec.ts` 首条：初始待下载1/pt-a.pt→点击新按钮第一次503旧分类仍在+陈旧提示→200恢复清除提示且待下载1/pt-a.pt仍正确。首条 **1 passed（7.2s）**；完整该spec **3 passed（10.2s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-d40-platform-weight-stale/final/`、`.../full/`；提交 `23e256e3f`。
- **边界**：同步历史没有刷新入口/陈旧标识，仍未补；不接真实外部平台/无独立视觉；D40不关闭，未推送/CI未验。

## 2026-12-23 · V4 D33 续：母模型资产/节点清单/安装任务刷新失败也保留陈旧标识（保持42.24.614）

- **补口**：`TrainingEnvironments.vue` 除训练设备探测外，资产/节点清单/安装任务也各自用 `reads.run` 保留旧数据。新增 `assetsUpdated`、`inventoryUpdated`、`installationsUpdated`；`reads.errors.assets&&assets?.items?.length`、`reads.errors.inventory&&inventory.length`、`reads.errors.installations&&installations.length` 分别显示 `.env-stale` role=status（上次成功时间+本次失败+列表可能不是最新）。成功重读清错、更新时间、换新列表；写/安装/取消/权限/校验合同均未改。
- **真实Chrome**：`native-training-environments.spec.ts --grep "training environment marks retained asset, inventory and installation"` **1 passed（10.7s）**：资产tab刷新503→旧“已校验母模型甲”+陈旧提示→200清除；节点tab“刷新节点清单”503→旧“训练节点A”+陈旧提示→200；安装任务“刷新安装任务”503→旧`minstall_1`+陈旧提示→200。整套 `native-training-environments.spec.ts` **9 passed（36.1s）**（含安装uncertain阻断/取消/资产详情/资格待证/长SHA/安全确认与取消）。`npm run build --prefix frontend`通过。证据 `artifacts/test-runs/20261223-v4-d33-training-lists-stale/final/`、`.../full/`；提交 `1c86f4b0f`。
- **边界**：状态提示只覆盖该页4类读取；未做独立视觉/缩放/真实节点安装或GPU硬件验证；D33不宣称独立验收，未推送/CI未验。

## 2026-12-23 · V4 D33 节点与安装：训练环境探测结果失败保留时明示旧快照（保持42.24.614）

- **真实缺口**：`TrainingEnvironments.vue` 的训练环境探测 `reads.run('devices')` 成功渲染后，用户再次点“读取训练环境”若503失败，旧的 Python/目录/CUDA 证据仍保留而 `reads.errors.devices` 只提供错误提示，未明示旧探测结果可能过期。节点清单/安装任务/资产列表的其他读取面尚未补同类提示。
- **最小修复**：新增 `devicesUpdated` 成功探测时间；当 `reads.errors.devices && devices` 时显示 role=status `.env-stale`“当前显示上次成功读取的训练环境探测结果（时间）；本次刷新失败，环境结果可能不是最新”。成功重读由原useReadScope清错/更新时间并刷新探测证据；原环境按钮、节点安装/取消、上传、校验与只读展示合同未改。
- **真实Chrome**：扩展 `native-training-environments.spec.ts --grep "training environment shows the real probed directories"` **1 passed（7.3s）**：真实 mock探测展示目录/版本→503后旧 `/srv/weights`、`8.4.127`仍可见且陈旧role=status出现→200恢复后陈旧提示清零，目录/版本仍可见。`npm run build --prefix frontend`通过。证据 `artifacts/test-runs/20261223-v4-d33-training-device-stale/final/`；提交 `908b5c900`。
- **边界**：只验证训练设备探测读取；节点清单、安装任务、资产列表失败陈旧、安装回执/取消全套回归与真实节点/硬件未本轮重跑；D33整项不关闭，未推送/CI未验。

## 2026-12-23 · V4 D34 模型转换环境：已有转换资源刷新失败时明示旧快照与恢复后操作解禁（保持42.24.614）

- **实际缺口**：`ConversionEnvironment.vue` 的转换资源由 `reads.run('resources', loadConversionResources, ...)` 读取。已有成功资源后点“刷新状态”若503失败，旧卡片/概览/筛选仍可见且资源操作按原逻辑禁用（`locked||reads.errors.resources`），但旧资源没有“上次成功快照”标识，用户可能误以为其检测状态仍最新。
- **最小修复**：新增 `resourcesUpdated` 记录成功读取时间；`reads.errors.resources && resources.length` 时显示 role=status `.environment-stale`：“当前显示上次成功读取的转换资源快照（时间）；本次刷新失败，资源状态可能不是最新。”成功重读后由 `useReadScope` 清错、更新时间、换新资源；原 error alert、筛选、检测/编辑/删除的失败时禁用与恢复后恢复可用保持。未改转换资源 Owner/API、检测写入、厂商字典。
- **真实Chrome**：`app-shell.spec.ts --grep "conversion environment marks retained resources stale"` **1 passed（6.3s）**：首读资源可见、header“新增部署资源”enabled；503后旧资源可见+陈旧role=status+header动作disabled；200恢复后新资源替换、陈旧提示与旧行消失、动作enabled，资源读取共3次。`npm run build --prefix frontend`通过。证据 `artifacts/test-runs/20261223-v4-d34-conversion-env-stale/final2/`；提交 `25f3a7407`。
- **边界**：只跑page.route的隔离Chrome新用例；资源检测/删除/保存、厂商/芯片字典预览、真实转换工具链/硬件和独立视觉未在本轮重跑；D34整项不关闭，未推送/CI未验。

## 2026-12-23 · V4 D40 续：交互日志汇总/明细刷新失败也标识旧快照（保持42.24.614）

- **补口**：`PlatformIntegration.vue` 的日志汇总与日志明细分两个 `reads.run` 读取，刷新503后旧 `interactionSummary` / `interactionLogs` 会保留，但只显示一条错误。新增成功时间 `logSummaryUpdated`/`logsUpdated`，各自在 `reads.errors.logSummary&&interactionSummary`、`reads.errors.logs&&interactionLogs.length` 时显示 role=status `.platform-load-stale`（上次成功时间/本次刷新失败/汇总或日志可能不是最新）；刷新成功后各自清错/更新时间，陈旧条消失。原日志状态筛选、刷新按钮、脱敏显示不变。
- **真实Chrome**：扩展首条平台对接测试：在“同步与日志”成功显示日志后，令 summary+list双503→旧“最近24小时3次/weight_create”仍显示且两独立陈旧提示出现→双200恢复清陈旧条；首条 **1 passed（8.5s）**；完整 `native-platform-integration.spec.ts` **3 passed（12.9s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-d40-platform-logs-stale/final/`、`.../full/`；提交 `8e67351d5`。
- **边界**：仍未补 weightStatus 与 syncHistory 的同类陈旧提示；无真实新畅联/外部平台/独立视觉；D40不关闭，未推送/CI未验。

## 2026-12-23 · V4 D40 续：交付映射与发布对账同样标识旧快照（保持42.24.614）

- **补口**：`PlatformIntegration.vue` 的 `publish` 与 `publishPending` 读取已有成功值后，刷新503仍会保留旧列表/旧映射，错误提示存在但未明示旧快照。新增 `publishUpdated`、`publishPendingUpdated` 成功时间；当 `reads.errors.publish && publish?.config` 时显示 `.platform-load-stale` role=status（交付映射上次成功时间/本次失败/可能不是最新），当 `reads.errors.publishPending && publishPending` 时显示对应发布对账陈旧提示。成功重读由原 `useReadScope` 清错并更新时间，提示消失；未改 mapping 保存/启用/发布/对账写合同。
- **真实Chrome**：扩展 `native-platform-integration.spec.ts` 首条：平台配置失败/恢复后，再让 `/api/v64/external-publish/config` 503→旧映射details仍可见+陈旧提示→200清除；让 `/api/v12/projects/p/publish/pending` 503→旧deliverable.pt仍可见+对账陈旧提示→200清除。首条 **1 passed（9.3s）**；完整 `native-platform-integration.spec.ts` **3 passed（13.5s）**；构建通过。证据 `artifacts/test-runs/20261223-v4-d40-platform-reads-stale/final2/`、`.../full/`；提交 `21b9031fb`。
- **边界**：日志汇总/列表、远程权重状态与同步历史的同类陈旧提示未新增；全部为隔离Chrome夹具，无真实外部平台/独立视觉；D40不关闭，未推送/CI未验。

## 2026-12-23 · V4 D40 平台对接：已有平台配置刷新失败时明示陈旧快照（保持42.24.614）

- **实际缺口**：`PlatformIntegration.vue` 用共享 `reads.run('platform')` 读取平台配置；已有成功 `config` 后，用户点“刷新对接配置”若失败，旧配置、对接状态/凭据事实和旧 `configurationFacts` 仍会显示，错误虽出现但未明确旧配置是上次成功快照。
- **最小修复**：新增 `platformUpdated` 成功读取时间；仅当 `reads.errors.platform && config` 时在顶部显示 role=status `.platform-load-stale`：“当前显示上次成功读取的平台对接配置（时间）；本次刷新失败，配置可能不是最新”。失败时旧内容保留；成功刷新时原 `useReadScope` 在新 run 开始清错、成功后更新时间，陈旧条自动消失。未改平台配置/凭据、发布、日志、同步和历史数据合同。
- **真实Chrome验证**：`native-platform-integration.spec.ts` 扩展首条用例（在该测试末尾通过真实“连接配置→刷新对接配置”）：`PlatformIntegration is grouped...` **1 passed（10.0s）**，503刷新后旧配置文本“新畅联”仍在且陈旧role=status出现；恢复200后陈旧条0且旧配置仍可读。整套 `native-platform-integration.spec.ts` **3 passed（14.5s）**（并覆盖自动同步/发布开关回滚、映射编辑合同）。`npm run build --prefix frontend`通过。证据 `artifacts/test-runs/20261223-v4-d40-platform-stale/final/`、`.../full/`；提交 `75b20c764`。
- **边界**：仅测平台 config 读取；publish映射、日志/权重/对账陈旧状态未补同类提示；隔离 Chrome夹具、无真实外部平台/独立视觉/缩放；D40整项不关闭，未推送/CI未验。

## 2026-12-23 · V4 D37 续：提示词模板刷新失败也标识旧快照并恢复清除（保持42.24.614）

- **补口**：`AiConfiguration.vue` 成功读取提示词模板后记录 `promptsUpdated` 并传给 `AiPromptSettings`；模板组件新增 `updated` prop 与 `loadError && prompts.length` 的 role=status `.prompt-load-stale`：显示“当前显示上次成功读取的提示词模板（时间）；本次刷新失败，列表可能不是最新”。原有 `loadError` alert/重试按钮保留；重试成功清error/陈旧提示并写入新列表。模型列表不变。
- **真实Chrome**：扩展 `app-shell.spec.ts --grep "AI configuration marks retained visual model rows stale"` **1 passed（6.8s）**：原视觉模型 stale/恢复回归继续过；随后点新增模板→填名称→保存；POST成功但随后的模板刷新503，旧模板仍见且role=status陈旧条和读取错误出现；点重试返回含新保存模板列表，新行可见、旧提示/错误灭，prompt GET共3次。构建通过。证据 `artifacts/test-runs/20261223-v4-d37-prompt-stale/final3/`；提交 `a5f9458c3`。
- **边界**：真实Chrome page.route隔离测试，不发真实模型请求、无独立视觉/缩放；D37其余业务暂不扩验，CI未验。

## 2026-12-23 · V4 D38 存储管理：读取失败与写错误分离、旧列表陈旧标识与恢复清除（保持42.24.614）

- **真实缺陷**：`StorageManagement.vue.load()` 刷新失败写共享 `error`，而成功重读不清它，导致一次临时503后列表已成功恢复仍永久显示旧读取错误；同时旧 `sources` 在刷新失败时会保留却没有“上次成功快照”的明确标识。`error` 同时承载 `mutate` 的写操作结果，因此不能简单在load成功时清零。
- **最小修复**：新增独立 `readError`、`sourcesUpdated`；读取失败只写readError，成功则写入真实来源、清readError、记成功时间。模板保留原 `error` 操作错误 alert 作为独立通道（写失败不被列表成功刷新清掉），读取错误独立 alert；当 `readError && sources.length` 显示 role=status `.storage-read-stale`，含上次成功时间、本次刷新失败和可能不是最新。不改接口/权限/删除/导入/存储源配置Owner。
- **真实Chrome**: `app-shell.spec.ts --grep "storage management marks retained sources stale"` **1 passed（4.3s）**：首读成功显示存储源；503后旧行保留且出现 `读取存储来源失败（HTTP 503）` 与陈旧role=status；随后200换新源，旧行、读错和陈旧条全部清零，共3次列表读取。`storage-import.spec.ts --grep "storage rescan separates configuration"` **1 passed（4.5s）** 回归原扫描/风险策略/确认链路；`npm run build --prefix frontend` 通过。证据 `artifacts/test-runs/20261223-v4-d38-storage-stale/final/`、`.../regression/`；提交 `1b712d69d`。
- **边界**：只验证隔离page.route模型列表与既有rescan回归；未改其他存储分区读错、真实导入/重扫/对象存储、独立视觉或缩放；D38整项不关闭。未推送/CI未验。

## 2026-12-23 · V4 D37 AI 辅助配置：模型列表刷新失败的陈旧快照标识（保持42.24.614）

- **实际缺口**：`AiConfiguration.vue` 的视觉模型与提示词已成功加载后再次刷新失败时保留旧值（这是必要的可用性行为），但视觉模型区域仅显示通用“模型配置读取失败，请重试。”，没有明示表格仍是上次成功快照。新增 `modelsUpdated` 与 `modelLoadError&&models.length` 的 role=status `.model-load-stale`，包含上次成功时间、本次刷新失败和列表可能不是最新；初读失败（无旧行）不显示该陈旧说明。仅改展示层，不改变模型写合同/权限/API。
- **真实Chrome验证**：`app-shell.spec.ts --grep "AI configuration marks retained visual model rows stale"` **1 passed（5.3s）**：首读成功模型/模板可见且无陈旧条；刷新503后旧模型仍在并出现 role=status 与两部分说明；恢复200换新快照后旧行、error、陈旧条都清零，模型读取共3次。`npm run build --prefix frontend`通过。证据 `artifacts/test-runs/20261223-v4-d37-ai-config-stale/final/`；提交 `e31f76b7b`。
- **边界**：只实测视觉模型列表；提示词模板自身的刷新失败陈旧状态未单独改/测；其他 AI 配置操作/独立视觉/缩放/D37整项仍未完成。未推送/CI未验。

## 2026-12-23 · V4 D31 算力与节点：刷新失败保留快照的陈旧标识（保持42.24.614）

- **实际缺口**：`ServiceNodesOverview.vue` 首次读取失败会清空节点；但已有成功快照时再次刷新收到503/网络失败，旧节点卡与旧概览仍在页面上，只有一条错误 alert 和旧读取时间，没有明示这些事实是上次成功的陈旧快照。关闭/切走页面读取范围由原 signal abort 保持。
- **最小修复**：`load()` 原有状态保留逻辑不改；在 `error && loaded && nodes.length` 时增加 role=status 的 `node-stale-note`：显示上次成功读取时间、明确“本次刷新失败，节点列表可能不是最新”。刷新成功清 error 时该提示与旧节点一起消失；首次403/503/空结果行为保持。只改模板与提示样式，不改变Owner、请求、筛选、概览数值口径或节点操作。
- **真实Chrome验证**：`frontend/tests/service-nodes.spec.ts --grep "node overview"` **3 passed（6.4s）**：原服务器事实/手动刷新/本地筛选/返回取消回归通过；原403/503/空列表回归通过；新增“先成功→503”仍显示上次节点且陈旧role=status含读取时间/本次失败；随后200新快照替换旧节点、提示和错误消失，共3次真实mock请求。`npm run build --prefix frontend`通过。证据 `artifacts/test-runs/20261223-v4-d31-node-stale/`（.last-run passed）；提交 `2813c6481`。
- **边界**：仅page.route隔离Chrome夹具，无独立视觉（VISUAL_NOT_VERIFIED）；不涉及节点写操作/Agent/真实硬件；D31其余节点/轮换/安装路径未在本轮扩验，不宣称D31整项完成；未推送/CI未验。

## 2026-12-23 · V4 D29 自动清洗：已完成删除回执中文化与原状态保留实测（保持42.24.614，仅测试）

- **补充证据**：真实 Chrome + 隔离真实 FastAPI/SQLite + 真实 worker 的删除场景 `cleaning-real-worker-receipt.spec.mjs --grep "cleaning deletion cancellation and formal receipt"` **1 passed（18.9s）**。核验删除回执后 UI 显示 `删除状态 已完成 · 已删除 1 · 失败 0`，原状态仍存于状态 span title（SUCCEEDED/COMPLETED）；同时保留取消删除→记录原删除计划→确认其余只传排除、原图字节不变、刷新后按原任务核验。未改产品代码。证据 `artifacts/test-runs/20261223-v4-d29-cleaning-receipt-status/final/`；提交 `1f2ddf363`。
- **边界**：只实测真实 SUCCEEDED（或 COMPLETED）入口；QUEUED/RUNNING/PARTIAL_SUCCESS/FAILED/CANCELLED 的 UI 映射仍来自代码/diff，未逐状态截图；未独立目视；D29仍只 PARTIAL。

## 2026-12-23 · V4 B1 正式人工标注：输入快捷键防误删、换类与图片失败隔离（保持42.24.614，仅测试）

- **结果**：未改业务源码；新增真实Chrome+隔离真实后端用例 `material-workflows.spec.mjs --grep "Vue formal annotation guards input shortcuts"` **1 passed（13.5s）**。证明输入框聚焦时 Backspace/Delete 只改“搜索绘制标签”文本（person→perso→erso），已选框保持1、1秒内0次POST；清空搜索后点车辆，所选标签 aria-pressed=true，画新框自动保存 POST 的 boxes 含 person 与 vehicle 且 vehicle.class_id=1，服务端/DOM两框。输入框再次 Delete 不误删。焦点离开输入按键盘 Delete 只删第2框，POST剩下person、DOM1框。通过 route 让下一张原图 content 返回404，切图后旧形状0且对象0、明确显示“原图读取失败，请重新载入。”；解除失败并重新载入，下一张为空画布0形状，返回上一张恢复person框1个（无串图）。
- **证据**：`artifacts/test-runs/20261223-v4-b1-formal-annotation/final/`（换类两框、失败无旧框截图）；提交 `a183779c2`。此前真实 Chrome 自动保存/并发冲突/未知回执/最后框删除/选中队列→正式标注→返回证据仍有效（本轮无生产源码改动，未重跑）。独立视觉、真实125/150缩放、硬件未验。

## 2026-12-23 · V4 U3/U5 弹层：真实层级切换、Esc 顶层与滚动锁恢复（保持42.24.614）

- **真实根因**：①算法详情→更多操作→基本编辑，Active layer 原来把详情当 exclusive dialog 关掉；从下拉打开菜单时 popper 焦点层先暂停了详情 focus trap，编辑器结束重开详情时沿用了 paused 状态，真实 Chrome 中再按 Esc `defaultPrevented=false` 且详情仍可见。②详情在关门动画尚未结束时重新打开（真实 Enter 落在已恢复焦点的标题链接），Element Plus lockscreen 的 cleanup 记 `withoutHiddenClass=false`，最终关闭后 `body.el-popup-parent--hidden` 仍留在5秒以上（可能锁死页面滚动）。
- **最小修复**：`Algorithms.vue` 详情 dialog 的 modelValue 包含 `algorithm-editor`，编辑器成为真实上层、详情保持挂载/可见；关闭编辑器由下层 focus trap resume。`edit()` 将实际“更多操作”触发按钮作为返回目标并传 preferred 给 `rememberLayerFocus`（详情层和卡片层均能取到）。`App.vue` 在 `animationend/transitionend` 后240ms检查，如果 body 仍有旧锁且当前**不存在任何可见 `.el-overlay`**，才移除 `el-popup-parent--hidden` 并清掉内联 width；有真实弹层/正在退场层时不解除。未改API/权限/内容。
- **真实Chrome验证**：`app-shell.spec.ts --grep "algorithm detail dialog survives interrupted transitions"` **1 passed（10.1s）**：刚进入对话框即对 Esc（等待 enter-active+50ms）能关且释放锁；连续3轮开关后焦点回标题；Esc 后在 `.dialog-fade-leave-active` 存在时用标题 Enter 重开成功；More→基本编辑等待250ms后两 overlay 仍可见（editor z-index>detail）、body锁true；Esc只关编辑器、详情可见、overlay1、锁仍true；焦点精确回到详情内“更多操作：隔离算法”按钮；再Esc关详情、标题获焦、overlay0、`el-popup-parent--hidden` false；reduced-motion 下 enter animation 时长 `1e-05s` 且同样关闭/解锁。保存的 `algorithm-dialog-layer-events.json` 记录实际 `modal-fade-in/dialog-fade-in 0.2s`、`*-out 0.14s` 各7次及 reopenDuringLeave=true、focusAfterNestedClose 等。截图与事件在 `artifacts/test-runs/20261223-v4-u3-dialog-layer/final7/`。关联真实Chrome回归：algorithm cards keep... / independent cards canonical CRUD... / unknown algorithm writes... **3 passed（18.0s）**；前端构建通过。提交 `0492b064b`、`dbf986476`。
- **边界**：本轮是实际双层 Dialog 的交互动效/焦点/锁；真实任务详情使用 el-dialog 而非 el-drawer，未把它们混称。未做全站各页面连续弹层穷举/真实硬件/独立视觉；总体 U5、弹窗独立视觉仍 `VISUAL_NOT_VERIFIED`，CI未验/未推送。

## 2026-12-23 · V4 P1-05 素材卡悬停/选中/多选/清空几何稳定（保持42.24.614）

- **真实复现（12张隔离夹具，1440×900真实Chrome）**：修前默认目标卡228.48高→选中240.47（+11.98），状态行下移12、文件名盒宽204.39→101.89（-102.5）、操作组位置偏移6/宽102.5→96.5；同 grid 邻卡 unselected 也由228.48被拉到240.47，下一行整体下移，多选跨行累计下移。根因：`MaterialLibrary.vue` 桌面 `.material-card-actions` 用 absolute 隐藏、`.is-selected` 改回文档流 static，且操作组实高36大于原 `.material-card-head`24。修复前几何 JSON `artifacts/test-runs/20261223-v4-p1-05-material-card/probe/.../material-card-state-geometry.json`。
- **最小修复**：card-head最小高24→32，操作组由布局高度驱动但仍保持同一绝对定位模式（hover/focus/selected/touch全部可达），去掉 selected 的 static 布局切换；桌面 hover/focus-within/selected 在文件名盒内加104px右内边距让文字在动作出现时受控省略（外侧 rect 不变、完整文件名仍在 title/可访问文本），同时把操作图标热区定为32×32并保留文字标注按钮，操作组与状态行留2px间距；无新增元素/状态/字体缩小；默认卡高228.48→236.48(+8)，换取所有状态同高。无hover模式保持动作 in-flow 可见、head固定32、原选择/触屏菜单操作不变。
- **真实Chrome验证**：新增 `vue-material-filter-visual.spec.mjs --grep "material card states keep geometry stable"` **1 passed（17.5s）**：默认→悬停→移出→键盘焦点→选中→多选3张→取消1张→清空→无hover(touch)选择/清除，默认/悬停/焦点/选中/多选/部分/清空之间全部 card/imageWrap/media/image/copy/head/name/statusRow/badge/box/actions/annotate/more/check 与邻卡/grid读取尺寸最大差值 **0 CSS px**；文档/容器无横溢出；悬停时name title完整、padding104、文本盒（right-104）早于actions.left，actions.bottom=756.77<statusRow.top758.77。无hover态 actions static/opacity1/pointer auto，选择与清空 delta0。`npm run build --prefix frontend`通过。证据 `artifacts/test-runs/20261223-v4-p1-05-material-card/final-verified/`（7张默认/悬停/焦点/选中/多选/清空/touch-selected截图 + state/touch geometry JSON）。
- **回归**：真实Chrome `final material library keeps the compact product workflow` **1 passed（22.3s）**（含12卡原宽度/比例/隐藏动作/触屏真实触摸菜单/长名/弹出/清除预检）；`experience-r2-material --grep "R2 material library: formal positive"` **1 passed（14.6s）**；`native-material-selection --grep "material selection supports invert page"` **1 passed（9.6s）**；动作命中相关 `real-material-delete` 三历史场景 **3 passed（49.1s）**（unknown create response / unresolved plan survives 503s / storage failure aborts）。提交 `75dc87025`、`e508535d2`。
- **边界**：模型无图像输入，独立视觉仍 `VISUAL_NOT_VERIFIED`；改前没有同场景截图，只有修前几何 JSON，改后截图见上；本次只在桌面1440×900与无hover模拟，未另做真实125%/150%缩放/真实触屏硬件；未升版、未推送、CI未验（PUSH_BLOCKED_AUTH）。

## 2026-12-23 · V4 P1-04 标签引用证据完整性与标签页头/刷新/行操作（保持42.24.614）

- **真实接口核实**：`GET /api/v54/projects/{p}/label-schema` 的 `AnnotationRepository.label_reference_usage()` 为 active `items` 写入 `usage_images`=有正式框的图片数、`usage_boxes`=正式框总数、`scope_images`=annotation_scope 引用图片数（包含 confirmed_empty 类别范围及 annotated 的显式/默认 scope，不宣称单指负样本）、`affected_images`=两类 union 图片总数；governance 历史停用仅保留原身份/状态，不带这些引用统计；删除/改码资格仍由服务端 `label_reference_preview().affected_images>0` 拦截（P1-04 未改后端）。
- **实际整改**：`Labels.vue` `usageState` 未读取显示引用未读取、统计读取失败显示引用读取失败且清空可见统计、任意明确正数（图片/框/范围/合计）显示使用中、仅四项均为合法非负数值且全零才显示未使用，部分/全部缺失或无效显示引用数据不完整（不推断未使用）；标题说明四项拆分与缺失项不按0。读取引用统计失败时 `usageError` 驱动页头 alert 描述、概览显示读取失败、计数列隐藏为—；重试成功后恢复。新增本地 h1 标签管理+主按钮（App 该路由隐藏重复 h1），刷新标签补 Refresh 图标/title/loading，编辑删除放入清楚间距容器；保留颜色/名称/编码/类别ID/别名/快捷键/历史停用计数/原回执与删除保护。
- **真实Chrome验证**：`frontend/tests/label-management.spec.ts` 全4条 **4 passed（11.8s）**（含新增“label usage evidence is incomplete until all four reference counts are present”）：未读取→503失败状态/隐藏旧计数→重试成功；全缺失/只给零与缺项/部分正式框正数/仅范围引用/完整四项均0/仅部分正向；历史停用仍只作保留计数；原目录新增/编码字段/409/引用拒绝/删除/多视口/长名/统一历史标签/防重复任务回归通过。真实Chrome+隔离真实后端 `tests/browser/label-catalog-receipt.spec.mjs` **1 passed（11.1s）**：原 class_id、引用拒绝、长名编辑、删除未知回执核对、governance 历史保留完整。`npm run build --prefix frontend`通过。证据 `artifacts/test-runs/20261223-v4-p1-04-labels/final-full/`、`.../real/`。提交 `6bc84f1fd`。
- **边界**：模型无图像输入，独立目视 `VISUAL_NOT_VERIFIED`；未做真实125/150%缩放专项；未改服务端scope/引用/删除/权限/API；未升版、未推送/CI未验（PUSH_BLOCKED_AUTH）。

## 2026-12-23 · V4 P1-03 “仅看可训练”关闭态去勾与筛选可靠性（保持42.24.614）

- **实际整改**：`Algorithms.vue` 保留固定图标占位/按钮宽度与同一 `filters.training_state`、`aria-pressed` 真值，关闭时隐藏 Check SVG 并显示 `currentColor` 空心圆环（1.5px实线、50%圆角），开启仍为共享主色底白字+对勾；去掉原关闭态 `opacity:.42` 的灰勾误读。未新增第二份状态、未改 toggle/applyFilters/API/权限或服务端 trainable 资格。
- **真实Chrome验证（3 passed，9.9s）**：`frontend/tests/app-shell.spec.ts --grep "algorithm trainable toggle"`。关闭态 aria-pressed=false、白底 rgb255/细边 rgb220,227,237、svg visibility:hidden、圆环 active、无 loading/disabled；悬停 rgb237,244,255；按下 rgb223,232,248+inset、圆环仍在；移出松开恢复 aria/背景且不新增请求；键盘 focus-visible outline solid；开启蓝 rgb49,91,232 白字、Check可见、伪元素无内容、宽度不变。保留未提交 query/行业/来源草稿；新增具名用例覆盖服务端 total 17→分页7→toggle回首批 trainable total13→下页3→浏览器返回恢复 trainable首批、无结果el-empty、503显示隔离失败并注明保留上次成功列表、重试复原、持有旧 trainable 响应后二次toggle到 all，放行旧响应不覆盖5条all结果/URL。`npm run build --prefix frontend`通过。截图/输出 `artifacts/test-runs/20261223-v4-p1-03-trainable/final3/`；提交 `288a8777d`。
- **边界**：模型无图像输入，独立目视仍 `VISUAL_NOT_VERIFIED`；未留改前同场景截图；toggle 无禁用/加载业务态（正常读公开算法库保持可操作，读中按钮 loading 归查询按钮），未为满足用例虚构禁用态；未升版/未推送/CI 未验，GitHub 认证边界不变。

## 2026-12-23 · V4 P1-02 训练任务列表在 1440、125%、150% 真实缩放下字段与操作可达性（保持42.24.614，字段默认待用户决策）

- **真实复现与根因**：`TrainingTasks.vue` 窄屏操作列仅 92px，`task-row-actions`（详情33.4 + gap8 + 更多36=77.4）在 `.cell` 内宽68px 下溢出容器9.4px，右缘距表格边仅2.4px；`min-width:800px` 就把分页 footer 设为 sticky bottom，导致 150% 真实缩放 CSS 853×480 时 footer top=427.33 覆盖首行“更多任务操作”中心(804.67,436.13)，`elementFromPoint` 命中底部翻页按钮而非行操作；150%固定操作列还盖到“耗时”内容。1440×900 无横滚（table client=scroll=1160），表头不换行；125%真实Chrome（DPR1.25、CSS1024×576，侧栏展开）初测 table client755/scroll784、150%（DPR1.5、CSS853×480）client589/scroll784；125/150%初始隐藏任务ID/类型/优先级/运行设备/创建时间（1440仅隐藏后四列），1440/125/150均可从行“详情”→“日志与诊断→技术诊断”读到 t-running、TRAINING、队列优先级30、Worker GPU节点A、资源训练GPU、创建时间及训练日志。
- **最小整改**：操作列窄屏92→104px（桌面112不变）；分页 footer 仅 `min-width:800px and min-height:621px` 时 sticky，矮视口为 static 跟随表格之下；新增 CSS视口 ≤900px 的列密档，窄屏算法/状态/进度列宽由118/90/140 在 ≤900 收为108/90/126，使“耗时”`.cell`完整位于固定操作列左侧；耗时标题同时包含完整时长和自然经过时间口径，省略时仍可悬停/详情查看全文。未改字段可见性策略、API、权限、状态词、时间/ETA计算、行操作回调、字号或详情字段。
- **真实Chrome验证（4 passed，16.4s）**：`frontend/tests/training-tasks-native.spec.ts --grep "training task table keeps progress|training task actions and data fields stay reachable|training task overview presents authoritative state"`。1440：全部核心列可见、无横滚、无表头换行、详情/诊断字段完整；125%真实Chrome：列密档下 table755/764（横滚9px），`.cell`右缘758.4 < 操作列左901.6，操作组80px内两按钮完整、更多中心命中自身，footer static top599.13 > table bottom587.13，横滚 body/header同步8.8；150%真实Chrome：table589/740（横滚150.67px），`.cell`右缘732 < 操作列左733.33，操作组80px于操作单元内两侧留12px、更多中心命中自身，footer static top527.83 > table bottom515.83，横滚 body/header同步150.67，滚动到末端“耗时/预计剩余”都在固定列左侧且与详情字段一致。`npm run build --prefix frontend`通过。证据 `artifacts/test-runs/20261223-v4-p1-02-training-fields/final-v4/`（真实zoom JSON、初始/横滚/详情截图及 .last-run passed）。
- **待用户产品决策（不擅自改默认字段）**：当前 <=1500 隐藏类型/优先级/运行设备/创建时间，<=1100再做隐藏任务ID；实际使用损失是1440/125/150列表无法跨任务直观看设备/优先级/创建时间/类型，需打开详情逐条核对，150%初始还因固定列无法同屏看ETA（横滚可到）。**推荐A**：仅在1101–1500常用宽度把`运行设备 · 优先级`作为“算法/任务”第二行的次要身份（沿用现有title/详情全文、超长省略，1440仍可保持0横滚，不改隐藏列数、不新增列配置），保留原详情全部字段；代价是首列第二行更易截断/行高信息稍重。**备选B**：恢复全部列并只靠表格横滚（1440也会失去0横滚，扫读代价更大）。**备选C**：可保存的列显示配置（功能更重，不建议本轮）。未获批准前保持现列集合与隐藏阈值；后续只需实现获批方案并更新原“四列隐藏”断言为新的可达性合同。提交 `9b7ad60d5`、`6764fb9a8`。
- **边界**：当前模型无图像输入，未做独立目视（VISUAL_NOT_VERIFIED）；本次为静态Vue+page.route夹具、真实Chrome及真实Chrome设置缩放，非生产/真实任务硬件；未升版、未推送/查CI。GitHub认证仍按PUSH_BLOCKED_AUTH边界。

## 2026-12-23 · V4 P1-01 质量中心筛选/分页/返回状态与竞态收口（保持42.24.614）

- **实际整改**：`QualityCentre.vue` 改由路由查询参数作为当前项目、页签、筛选、分页游标与返回位置的权威来源。`quality_status` 使用 issue/pending_decision/processed/all；列表请求仅对前三者发送同名参数，“全部”不发送；`cursor` 使用服务端真实 next_cursor，旧 `tab=issues` 深链归一为 issue；非法筛选值安全回退 issue 并写回规范 URL。质量概览两个下钻按钮原子地更新 tab+筛选项并清空旧游标，切页签不再额外显式 loadIssues，持续页签/筛选保留同一状态。
- **失败与竞态**：读到新筛选/游标时旧快照依请求 key 立即失效，旧筛选行不再冒充新筛选结果；同 key 刷新保留上次成功读取并明确标注，完成后清除；同范围忙时 refresh 单飞。响应按 projectId+筛选+游标 key 校验，同时沿用 useReadScope 的取消和卸载中止。素材详情/正式标注链接的 `back` 携带当前筛选、游标，普通点击按真实 `window.scrollY` 带 `return_scroll`，返回后恢复滚动；主动改筛选/游标/页签会清除失效 return_scroll。
- **验证**：真实 Chrome + 隔离真实 FastAPI/SQLite 后端的 `tests/browser/overview-tabs.spec.mjs --grep "real overview retains project-scoped GT metrics"` **1 passed（14.3s）**：质量问题/待处理 URL+请求一致、刷新恢复、待处理点素材详情 Esc 关闭后回质量中心、标注台返回、头部治理入口往返。真实 Chrome + page.route 隔离响应的 `frontend/tests/app-shell.spec.ts` 三具名用例 **3 passed（10.0s）**：legacy/非法值归一、失败不显示旧筛选项、原身份重试、全部切页签/刷新、游标下一批/刷新/回到首批、详情返回携带筛选/游标/scroll 与滚动恢复、双击下钻只发1次 fetch、待处理迟到响应/切换项目后不串入。`npm run build --prefix frontend`通过。证据 `artifacts/test-runs/20261223-v4-p1-quality-state/results-final/`、`.../real-final/`（截图、trace、请求记录在测试内断言；`.last-run.json` passed）。
- **未完成/边界**：当前模型不支持图片输入，独立目视仍 **VISUAL_NOT_VERIFIED**；真实125%/150% Chrome缩放未扩大验证；改前首轮失败截图被后续重跑覆盖，当前缺改前同场景截图，失败首错日志保留在本轮记录；原质量四入口结构重组仍待用户决策。提交 `fc8b065ac3fd9a55d36d451112a2c13b474c0243`。未升版、未推送/查CI，GitHub认证与上一批次边界不变。

## 2026-12-23 · V4 D29 自动清洗：删除回执状态中文化（保持42.24.614）

- **实际改动**：`NativeCleaning.vue`新增 `removalStatusLabel` 只读展示 helper/映射（QUEUED/RUNNING/SUCCEEDED/COMPLETED/PARTIAL_SUCCESS/FAILED/CANCELLED→排队中/执行中/已完成/已完成/部分成功/失败/已取消），删除状态 span title保留原始 status；数值/身份/未知处理未改。
- **验证**：`npm run build --prefix frontend`通过；真实Chrome复跑 `native-cleaning.spec.mjs` **2 passed（7.6s）**（跨页排除范围、剔除先登记/其余确认只传排除），证据 `artifacts/test-runs/20261223-v4-d29-cleaning-status/`。此定向未实际命中删除回执状态渲染，需后续补专证；不升版。
- **边界**：仅状态文案中文化，不声称D29精修完成；版本42.24.614，未推送/凭据。

## 2026-12-23 · V4 D29 自动清洗：既有基线复核，精修未完成（保持42.24.614）

- **仅基线**：真实Chrome复跑 `frontend/tests/native-cleaning.spec.mjs` 2条现成用例，**2 passed（7.7s）**：跨页全选手动排除在预检和创建范围一致；剔除先登记原删除计划，其余确认仅传排除项。证据 `artifacts/test-runs/20261223-v4-d29-cleaning-audit/`。本轮无产品改动；矩阵29从PENDING改为“原Owner/基线定向通过，精修未完成”，不把既有测试冒充29整项完成。下一继续范围/回执视觉、其他D/E。

## 2026-12-23 · V4 D32 补证：安全确认 Esc关闭零写（保持42.24.614）

- **仅验证**：`native-training-environments`新增D32用例再补 Escape关闭分支，可见→隐藏、0 verify POST、verify按钮enabled；重开后“开始安全校验”仍恰1 POST与真实回执。真实Chrome **1 passed（5.8s）**，证据 `artifacts/test-runs/20261223-v4-d32-mother-confirm/`；无产品改动、不升版。
- **未核实**：X关闭/焦点恢复/长名窄屏视觉；继续其余独立D/E，不推送/凭据。

## 2026-12-23 · V4 D30 续：标签表单间距紧凑化（保持42.24.614）

- **实际改动**：`LabelEditor.vue`仅CSS间距：form/fieldset 18→12px，label内部7→5px，两列12px；字号/行为不变。
- **验证**：真实Chrome label-management catalog **1 passed（8.7s）**（使用状态/非法编码/409字段冲突/原写入与保护全流程回归）；npm build通过。证据 `artifacts/test-runs/20261223-v4-d30-label-compact/`。
- **边界**：视觉/zoom待；保持42.24.614，不推送/凭据。D30继续视觉等，其余D/E仍开。

## 2026-12-23 · V4 D30 续：服务端标签编码冲突贴字段（保持42.24.614）

- **实际改动**：LabelEditor codeConflict computed识别服务端409错误文本中的标签编码已存在/重复/占用；模板把这种错误显示到编码字段下role=alert，aria-invalid=true，顶部通用error不重复；@input清error以解除冲突态。非识别错误仍顶部alert，不改API/不重试。
- **验证**：真实Chrome label-management catalog **1 passed（9.0s）**：mock POST conflict→409中文，弹窗保留、字段error+aria-invalid；改合法后清错并继续原新增/编辑/引用拒绝/删除/多视口/长名；npm build通过。证据 `artifacts/test-runs/20261223-v4-d30-label-conflict/`。
- **边界**：不同语言/服务端文案、视觉/zoom待；保持42.24.614不推送/凭据。

## 2026-12-23 · V4 D30 续：标签编辑器编码校验贴字段（保持42.24.614）

- **实际改动**：`LabelEditor.vue` codeError+aria-invalid/aria-describedby到帮助/错误，错误 small role=alert贴在编码字段下；原服务端error alert与保存/unknown/核对路径未改，save仍按valid禁用。
- **验证**：真实Chrome label-management catalog **1 passed（8.6s）**，新增无效9开头→aria-invalid=true、字段错误显示、保存disabled；合法helmet→aria-invalid=false、错误0并完成原全流程；npx build通过。证据 `artifacts/test-runs/20261223-v4-d30-label-field/`。
- **未核实**：服务端重名冲突贴字段未做、间距/zoom/视觉待；保持42.24.614不推送/凭据。

## 2026-12-23 · V4 D30 部分：标签目录“使用状态”真值列（保持42.24.614）

- **实际改动**：`Labels.vue`新增 usageState(row) +“使用状态”列，usageReady=false为“引用未读取”，读取后受引用→“使用中”、0→“未使用”、缺引用字段→“未提供”；原引用数/各动作保留。CSS pill中性与primary-soft。
- **验证**：真实Chrome `label-management` catalog用例 **1 passed（7.8s）**，新增未读→读取后 active/idle 与3/3数值断言，并覆盖原新增编辑/引用保护拒绝/删除/5 viewport/长名等；npm build通过。输出 `artifacts/test-runs/20261223-v4-d30-label-usage/`。
- **未完成**：D30 其余冲突提示/紧凑表单/实际缩放视觉待；矩阵30改部分本地不闭项；保持42.24.614，未推送/凭据。继续其他D/E。

## 2026-12-23 · V4 D32：母模型安全校验二次确认结构化（保持42.24.614）

- **实际改动**：`TrainingEnvironments.vue`导入 h，`verifyAsset`的 ElMessageBox.confirm消息改VNode四段：模型/来源/动作/风险，标题“确认母模型安全校验”，confirm文案“开始安全校验”、cancel“取消”；校验请求代码与资格结论未改。
- **验证**：真实Chrome新增 `native-training-environments`用例 **1 passed（5.6s）**：四段文案/按钮；取消后0 verify POST、按钮可再点；确认后正好1次verify并出现真实受理/回执文案。既有7用例同构建 **7 passed（17.9s）**；npm build通过。证据 `artifacts/test-runs/20261223-v4-d32-mother-confirm/`。
- **未核实**：关闭X/Esc/焦点恢复、长名/窄屏/截图/独立视觉；保持42.24.614，未推送/凭据。矩阵32改为部分本地，继续其他D/E。

## 2026-12-23 · V4 U5-02 独立项：质量概览当前项目下钻按钮（保持42.24.614）

- **实际界面改动**：`QualityCentre.vue`质量概览 summary后加 `查看质量问题`(soft)/`查看待处理`(secondary)；新 `reviewQuality(value)`设置现有 filter，切既有“素材与标注”tab并loadIssues，经原路由query与接口；不改主tab或治理入口结构（选项A/B/C仍待用户决定）。
- **验证**：真实隔离后端 Chrome `overview-tabs` 1 passed（15.7s）：点击质量问题按钮 tab aria-selected=true、筛选器显示“质量问题”，继续选全部核对当前项目3张素材和identity，其他总览刷新错误/入口链仍过。证据 `artifacts/test-runs/20261223-v4-u5-quality-drilldown/`；npm build通过。
- **补证（不升版）**：同一真实用例末尾补点击“查看待处理”→素材与标注tab selected、筛选项“待处理”、URL `/quality?tab=issues`仍保留；同目录 **1 passed（13.6s）**。未通过额外接口/筛选值；待处理实际结果数/空态/失败视觉仍未。
- **未完成**：待处理按钮成功路径/空结果/失败视觉与独立视觉；保持42.24.614，不推送/凭据。继续质量结构等待决策与其他独立项。

## 2026-12-23 · V4 U5-02 质量中心四入口结构：待用户确认的重组方案（保持42.24.614，无代码更改）

**已核实差异**：V4#4原目标主层为「质量概览 / 算法场景实测 / 高级评测 / 母模型评测」；当前 `QualityCentre.vue` 主 tab 仍是「质量概览 / 素材与标注 / 训练与评测 / 智能审计」，场景/高级/母模型在右上链接。高级评测依赖旧 Owner 通过兼容桥，另三项各自已有入口。治理入口（标签审计、清洗与治理、智能审计）不能静默删除。

**推荐选项 A（主四入口 + 治理工作台，分级）**：顶部一条主业务导航含四个同级入口；质量概览仍主组件，场景与母模型链接到已有 Vue 页面（带back/上下文），高级评测继续走已恢复旧Owner桥；当前质量概览、素材与标注、训练与评测、智能审计中，将后三者收进质量中心次级“治理工作台”，标签审计/清洗治理作为治理工作台的独立去向，智能审计仍原入口。移除右上与新主入口重复的捷径（母模型/场景/高级），保留现有 `?tab=...` 旧深链并映射到次级工作台；状态由真实route/query决定。影响：只改导航层级、少量route映射/active-state与布局，不改API/Owner/权限/数据范围；能同时满足原四入口与保留现有能力。推荐分两步：先路由级导航与active态→再视觉收敛，每步截图+映射测试。

**较小选项 B**：完全不改主tab，只把右上入口重排为“评测业务”按钮组并强化场景/高级/母模型同级视觉；成本低、不触达页面职责，但无法满足四业务入口为首层的要求，列为过渡不推荐作为最终。

**选项 C**：把旧高级评测全量迁移 Native Vue 后四入口全部内嵌主tab；收益最完整但依赖重写/大范围业务Owner与历史交互，超出当前最小整改且风险高，不推荐本轮。

**待用户决定**：是否批准选项A（推荐）、B或C；确认前不移动现有主tab/入口位置、不重写高级评测，继续其他独立任务。矩阵第4项仍为未完成。

## 2026-12-23 · V4 U5-01 收口：本地标题期顶栏与素材库首屏纵向紧凑（保持42.24.614）

- **实际改动**：`App.vue`新增 pageOwnsTitle四路由computed并用于v-if/header class；`style.css` `.app-header.app-header-page-title{min-height:40px;padding-block:4px}`；`MaterialLibrary.vue` `.material-library-heading` margin16→8，新增 `.material-library-heading + .material-tab-row{margin-block-start:0}`（仅standalone本地标题后）。
- **验证**：真实Chrome同fixture 1440x900/standard/sidebar-open，同几何JSON首卡top333→304（-29px），与引入本地标题前旧基线305持平；宽222.390/h228.484不变；`vue-material-filter-visual`1 passed（25.2s）；`vue-shell-visual`candidate1 passed（11.7s）；npm build通过。证据 `artifacts/test-runs/20261223-v4-u5-header-space/`、`...-u5-header-shell/`。
- **边界**：独立视觉/真实125/150zoom仍待；保持42.24.614，不推送/凭据。下一步U5-02质量结构/D/E。

## 2026-12-23 · V4 U5-01 续：版本行动作层级、视频局部刷新图标（保持42.24.614）

- **实际整改**：`Algorithms.vue`版本表：训练报告保持workspace-action-soft，详情/转换/模型交付改workspace-action-secondary；其他版本操作菜单、回调/禁用未动。`VideoTasks.vue`刷新任务按钮加Refresh图标与`:loading="loading"`，仍ghost与原名，放在page-toolbar。
- **验证**：真实Chrome `experience-r2-algorithm` **1 passed（11.2s）**（新增按钮class层级断言+原转换同步流程）；`native-video-tasks --grep "native video tasks recover"` **2 passed（8.3s）**（新刷新图标断言+原恢复流）；npm build通过。证据 `artifacts/test-runs/20261223-v4-u5-action-tier/`、`...-u5-video-refresh/`。
- **边界**：版本行视觉/真实zoom/刷新loading慢请求截图仍待；保持42.24.614，不推送/凭据。继续U5-02质量结构等。

## 2026-12-23 · V4 U5-01 续：素材选择与批量动作层级（保持42.24.614）

- **已改**：`MaterialLibrary.vue`选择工具按钮补层级类：多选/退出多选 secondary+pressed浅蓝，选择本页soft，反选本页tertiary，更多选择ghost；批量底栏AI预标注/质量检查secondary，更多操作tertiary；批量标注保持唯一primary、删除保持danger plain。未动回调/禁用/范围计数。
- **验证**：真实Chrome `vue-material-filter-visual` **1 passed（23.8s）**新增按钮class断言仍过选择/清除/末卡避让/分页/touch；`native-material-selection --grep invert page` **1 passed（10.6s）**。输出 `artifacts/test-runs/20261223-v4-u5-selection-hierarchy/` 等；npm build通过。
- **未完成**：pressed视觉与缩放/独立目视；版本保持42.24.614不升版，不尝试推送/凭据。继续U5-02质量结构/D/E。

## 2026-12-23 · V4 U5-03 同一 FP 范围放大/下一张/返回/上下文恢复补证（不升版，仅测试）

- **补证**：`native-training-report.spec.ts` 为 FP 范围增加第二个可核验样本 `frame-b.png`（保留原 unsafe.png 的缺预览事实样例）；在同一 FP 队列从首个“复核样本”打开 `frame.png` 的 `.image-frame.expanded`，点击“下一张”验证 identity 切到 `frame-b.png`、放大预览仍展开；Esc 后焦点回对应 i2 行、焦点后 `.evaluation-filters` 仍 FP、URL仍report_tab=evaluation&view=samples&issue=fp、rollback `.report-scroll` 保持624px原位置。后续同用例低置信度队列/画像/下一张/返回原报告仍通过。真实 Chrome **1 passed（18.7s）**，证据 `artifacts/test-runs/20261223-v4-u5-report-fp-chain/`。未改产品代码、版本仍42.24.614。
- **口径**：只补 V4#16/U5-03 缺口，不把同样断言外推到真实服务/独立视觉；下一步继续U5结构与D/E。

## 2026-12-23 · V4 U5-01 首样板：四页副说明精简、素材卡名称占满行宽（保持42.24.614）

- **实际界面改进**：移除 Algorithms/TrainingTasks/MaterialLibrary/VideoTasks 本地 h1 下重复职责说明；`MaterialLibrary.vue`在`@media(hover:hover)`将隐藏的 `.material-card-actions` absolute到head右端（selected回static，touch保持原静态）。文件名单行可用的横向宽度不再为隐藏操作让位，高度/几何不变；原 hover/focus/selected/touch、更多菜单、删除/标注桥全保留。
- **验证**：真实Chrome `vue-material-filter-visual` **1 passed（24.8s）**（新 name.width>card.width-24断言 + 原12卡同排/触屏）；`experience-r2-material` **1 passed（14.8s）**；`real-material-delete unknown-response` **1 passed（13.3s）**；npm build通过。输出 `artifacts/test-runs/20261223-v4-u5-density/`、`...-u5-density-r2/`、`...-u5-density-delete/`。
- **接续**：保持42.24.614不升版。视觉/焦点与selected覆盖/真实zoom、底栏多选层级、U5-02质量结构、D/E仍待；未尝试推送/凭据。

## 2026-12-23 · V4 P1-04 返修：可训练筛选开关显示与草稿同源（保持42.24.614）

- **实际修复**：`Algorithms.vue`的toggle按钮 `aria-pressed`/icon 改取 `filters.training_state`（与toggle函数一致）；关闭态用 `workspace-action-secondary` 白底细边，Check图标常驻、关闭opacity.42、开启白显，最小116px+居中；开启主色实底白字保留。旧 appliedFilters只留给已提交标签/结果。提交/URL/请求仍原applyFilters。
- **验证**：真实Chrome `app-shell.spec.ts --grep "algorithm trainable toggle preserves"` **1 passed（8.4s）**：重置→下拉可训练但未查询→pressed真→点击切all并请求all、pressed假；已应用trainable→下拉改训练中未查询→pressed假而applied标签仍trainable→点击提交trainable并将行业/来源草稿保留；宽度前后一致，清空恢复3张/关态。截图/输出 `artifacts/test-runs/20261223-v4-p1-filter-state/`。
- **未完成**：完整分页/返回/空结果/读取失败与视觉略；与P1-01/02/03同保持42.24.614不升版。本返修结束，接续U5及剩余任务；不尝试推送/凭据。

## 2026-12-23 · V4 P1-03 返修：训练任务表可读列/阶段中文/紧凑ETA（保持42.24.614）

- **实际修复**：`TrainingTasks.vue` 增加 compactTable(media≤1500) 与 narrowTable阈值640→1100；1440隐藏类型/优先级/运行设备/创建时间（宽屏恢复，详情仍全部可查），≤1100还隐藏任务ID并有滑动提示。进度列新增rowPhase，training→模型训练、final_validation→最终验证；ETA单元格用etaCell缩为待估算/不适用/约分钟，完整原因在title。
- **真实Chrome**：新用例 `training-tasks-native.spec.ts --grep "training task table keeps progress"` **1 passed（4.9s）**，混合四状态行；1440表头无溢出(≤1px)、预计剩余右边界在操作列左前、40% · 模型训练、约7分 title全。1024/853 CSS宽度有scroll提示，滚到右ETA可见；1920恢复原全部字段。既有overview三视口4状态回归1 passed（9.2s）；npm build通过。截图/输出 `artifacts/test-runs/20261223-v4-p1-training-table/`。
- **边界**：1024/853为视口模拟不是Chrome真实zoom；125/150%真实zoom与视觉待续，不宣称已验。保持42.24.614不升版；下一步P1-04筛选状态一致性→U5；不尝试推送/凭据。

## 2026-12-23 · V4 P1-02 返修：dialog内层/抽屉动效变量实际接入（保持42.24.614）

- **实际修复**：`workspace-controls.css`在已有外层dialog基础上补 `.dialog-fade-enter/leave-active .el-overlay-dialog` animation-duration/timing、`.el-drawer-fade-enter/leave-active .el-drawer` transition-duration/timing；reduced-motion列表补 `.el-overlay-dialog`、`.el-drawer-fade-*`纳入。使用现有一进200ms/一出140ms token，不改业务与焦点自身逻辑。
- **实测**：真实Chrome `app-shell` monogram用例新增 animationstart 事件采集，验证 modal-fade-in(外)与dialog-fade-in(内)实际200ms；Esc后 modal-fade-out/dialog-fade-out实际140ms；保存附件 `algorithm-dialog-motion-events.json` 到 `artifacts/test-runs/20261223-v4-p1-motion/`，用例 **1 passed（6.0s）**，npm build通过。未以静态截图替代，仍缺 drawer/训练创建实采与快速反向/reduced-motion动作验证。
- **接续**：仅记录已实测范围，保持42.24.614不升版；不尝试推送/凭据。下一项P1-03训练表布局/P1-04筛选一致性/U5继续。

## 2026-12-23 · V4 P1-01 返修：主按钮 active 内影与 hover 级联（保持42.24.614）

- **实际修复**：`frontend/src/styles/workspace-controls.css` 在 primary hover 之后新增同/更高优先级 `:active` 规则，`box-shadow: inset 0 2px 3px rgb(15 23 42 / 22%)`、`filter:brightness(.97)`，覆盖 hover 外影；其余按钮规则不动。
- **验证**：真实Chrome 1440×900，`app-shell.spec.ts` monogram用例扩展 **1 passed（7.0s）**：新增算法主按钮 normal/hover/mousedown/拖出不触发/松开恢复/尺寸稳定/focus-visible全部computed値断言；截图 selected-hover-mousedown-dragout-focus 在 `artifacts/test-runs/20261223-v4-p1-primary-active/`，npm build通过。
- **未完成**：主按钮disabled/loading慢提交/失败恢复与reduced-motion专项尚未单独验证，`VISUAL_NOT_VERIFIED`；先记录P1-01级联已修，继续P1-02/03/04及U5。

## 2026-12-23 · V4 P0-01 返修：四页本地主标题恢复 h1、候选/基线标题选择器分离（保持42.24.614）

- **实际修复**：`Algorithms.vue`/`TrainingTasks.vue`/`MaterialLibrary.vue`/`VideoTasks.vue` 本地标题 h2→h1，相应 scoped CSS `h2`→`h1`；App 仍对四路由隐藏全局 h1，因此每页唯一 h1。`tests/browser/vue-shell-visual.spec.mjs`: vue-candidate.title=`.algorithm-library-heading h1`，新建独立 `vue-current` 对象并以 `.app-header h1` 兼容旧 baseline，vue-before未改；`experience-r2-real-zoom` action box 测量本地 `.algorithm-library-heading .algorithm-toolbar`。
- **验证**：`vue-shell-visual` candidate实测1 passed（26.5s）；workflow中`vue-algorithm-library-visual`1 passed（18.8s）；真实 Chrome 125%/150% `experience-r2-real-zoom` 2 passed（14.5s）；npm build通过。证据目录 `artifacts/test-runs/20261223-v4-p0-shell-heading/`、`...-p0-algorithm-visual/`、`...-p0-real-zoom/`。
- **边界**：仅必要定向；baselineDir旧构建完整视图未本地重跑，交CI/GPT视觉；本轮返修不升版（仍42.24.614），未尝试推送/凭据。接续P1按钮active/主按钮级联→P1弹窗动效→P1训练表布局→P1筛选状态→U5。

## 2026-12-23 · V4 U4/C26 总览同范围刷新单飞（42.24.614，本地）

- **实际修复**：`Overview.vue` 五个 `load*` 在 `reads.busy.*` 为 true 时直接 return，避免重复调用 useReadScope.run 取消旧请求再发第二份同范围请求；原 URL/错误/旧指标保留与区块独立性不动。
- **验证**：真实Chrome `app-shell.spec.ts --grep "overview and quality present"`扩展：同任务DOM按钮连续click两次+首个snapshot被路由挂起→snapshotCalls只从1到2（非3）、按钮disabled→释放恢复enabled→跳质量中心覆盖率75%仍成功，**1 passed（4.5s）**；npm build通过。证据 `artifacts/test-runs/20261223-v4-u4-refresh-dedupe/`。
- **接续**：`VERSION.txt=42.24.614`本地，不尝试推送/凭据。其他页局部刷新统一、独立视觉/缩放、弹窗全态、D/E继续。当前 UX首样板+四页头归属+总览单飞已本地证据。

## 2026-12-23 · V4 B2 第16项报告误检队列→样本复核→返回连续补证（不升版，无产品改动）

- **新证据**：`frontend/tests/native-training-report.spec.ts` 大用例在“样本诊断→查看 FP 误检样本”队列后，进一步点击第一个“复核样本”打开同名对话框，确认 `.evaluation-review-preview img` 真实可见且 sample-head 有真实文件名，Escape 关闭后焦点返回该 FP 列表的复核按钮；之后仍继续返回训练概况/训练过程/评测/样本高级复核及下一张流程。目标真实 Chrome **1 passed（17.3s）**，输出 `artifacts/test-runs/20261223-v4-b2-report-continuous/`。
- **口径**：与同一用例后续的 ArrowRight 下一张、框级诊断开关、Esc 回原样本合并，V4#16“从报告样本结论进真实误检样本→放大预览→下一张→返回原报告上下文”的本地连续交互证据已补强；未改产品/接口/权限，`VERSION.txt` 仍42.24.613。视觉仍待GPT/用户；不尝试推送/CI。

## 2026-12-23 · V4 U4/C25 视频切帧页头本地归属（42.24.613，本地）

- **已改**：`VideoTasks.vue` 去掉 WorkspacePageActions import/Teleport，本地 `.video-tasks-heading`含h2视频切帧+说明+原唯一主按钮“创建切帧任务”（uncertain disabled/ openCreate未改）；page-toolbar刷新/查看素材库仍为次级工具栏。`App.vue` 对 video-tasks hide重复h1，全局上下文保留。
- **验证**：真实Chrome（HTTP test harness）`native-video-tasks.spec.ts --grep "native video tasks recover"` 两分支 **2 passed（8.1s）**：唯一视频切帧标题、按钮在本地header、全局动作槽为0；原未知回执恢复/提交一次/暂停状态断言全过。截图 `artifacts/test-runs/20261223-v4-u4-video-heading/ux-video-local-heading-1440x900.png`；npm build通过。
- **接续**：`VERSION.txt=42.24.613`本地，不尝试推送/凭据。素材/算法/训练/视频四页头动作归属样板已实改并本地验证；余U4局部刷新统一、弹窗/侧栏全态、B2#16、C其余、D/E。视觉待GPT/用户。

## 2026-12-23 · V4 U4/C25 素材库本地页头、动作归属与密度分段控件（42.24.612，本地）

- **已改**：`MaterialLibrary.vue` standalone 本地 header（h2素材库+说明+命名actions slot），原素材动作从 Materials 的 WorkspacePageActions/Teleport 移入；`Materials.vue` 去掉 import/Teleport；`App.vue` materials route 隐藏重复 h1（与 algorithms/training-tasks 同规则）。density-controls/layout-controls 改成整体分段控件（中性底/2px内距/30px按钮/选中白底轻阴影+aria-pressed）。嵌入模式仍走原fallback actions，pagination/bulk/touch/selection untouched。
- **验证**：`vue-material-filter-visual` **1 passed（22.8s）**（新header/slot空/分段computed color/12卡几何+touch）；`experience-r2-material`定位更新后 **1 passed（14.9s）**；`experience-r2-algorithm`定位更新后 **1 passed（9.3s）**（两旧长用例已改读本地header，避免旧 Teleport 断言失效）。npm build通过；证据 `artifacts/test-runs/20261223-v4-u4-materials-heading/`。
- **接续**：`VERSION.txt=42.24.612`本地，不推送/凭据。素材库视觉/缩放/禁用态与视频切帧页头未验；余U4刷新统一/弹窗、B2#16、D/E待办。

## 2026-12-23 · V4 U4/C25 训练任务页头动作本地归属（42.24.611，本地）

- **实际改动**：`TrainingTasks.vue` 移除 WorkspacePageActions、加 `.training-tasks-heading`（h2训练任务+`task-page-actions`: 主新建训练、次批量操作保持原 `aria-pressed`/禁用与原回调），列表筛选、批量栏、详情操作区不改；`App.vue` 隐藏该路由重复全局h1。局部CSS与其他页共享按钮/动效仍有效。
- **验证**：真实Chrome 1440×900 `training-tasks-native.spec.ts --grep "native training stop requires confirmation"` **1 passed（4.7s）**：唯一训练任务标题、新建/批量在本地header、全局 `#workspace-page-actions .el-button` 为0；原任务停止确认、只报CANCEL_REQUESTED、不误报取消等业务断言仍通过。截图 `artifacts/test-runs/20261223-v4-u4-training-heading/`；npm build通过。
- **接续**：`VERSION.txt=42.24.611`本地，不尝试推送/凭据。未验缩放/窄屏/视觉；剩余U4素材/视频页头、局部刷新统一、弹窗/侧栏全态、B2#16、其余C/D/E。

## 2026-12-23 · V4 B1 第18项素材卡密度优化（42.24.610，本地）

- **实际界面改动**：`MaterialLibrary.vue` 素材卡新增 `.material-card-head` 让完整文件名可见（单行省略+title）并与 `material-card-actions` 同排；动作在桌面 hover-capable 默认仅opacity0/pointer-events none但保留横向占位，hover/focus/selected/touch显露不变；`.material-card-meta`只留标注状态+框数，copy padding/gap压缩，去掉隐藏动作独占一行造成的大空白。无数据/请求/权限/选择/Safe边界修改。
- **验证**：`vue-material-filter-visual`（真实Chrome/隔离夹具）**1 passed（22.9s）**，12卡等宽等高/无溢出、触屏真实菜单仍过；`experience-r2-material` hover+keyboard **1 passed（14.9s）**；`real-material-delete --grep "unknown create response"` **1 passed（16.3s）**。同标准侧栏展开/1440x900首卡宽222.391不变，高改前266.984→240.484（-26.5px）；证据 `artifacts/test-runs/20261223-v4-b1-density/`。`npm run build --prefix frontend`通过。
- **接续**：`VERSION.txt=42.24.610`仅本地，未尝试推送/凭据。视觉改前改后待GPT/用户；下一步U4局部刷新/弹窗、B1剩余跨页选择、B2#16连续、其余C/D/E。

## 2026-12-23 · V4 B3 总览六指标主次层次（42.24.609，本地）

- **已改**：`Overview.vue` metrics数组区分level并调整顺序：核心素材标注进度 [标注率,已标注,素材] 用is-primary（主蓝顶边/浅蓝底/28px数值），辅助库存 [标注框,算法总数,数据集] 用is-secondary（中性顶边/20px）；原值/口径/aria label/刷新逻辑未改。
- **验证**：真实 Chrome `overview-tabs.spec.mjs` 原用例新增顺序/class/字号断言 **1 passed（13.2s）**，同用例仍通过刷新失败保留恢复与高级评测链接回归；npm build通过。截图 `artifacts/test-runs/20261223-v4-b3-overview-hierarchy/overview-formal-material-denominator.png`（更正：位于 output子目录），该项仍 `VISUAL_NOT_VERIFIED`。
- **接续**：`VERSION.txt=42.24.609` 本地，不尝试推送/凭据。未验证成功/运行/异常混合数据、跨项目迟到响应；继续 U4局部刷新/弹窗、B1密度、B2#16、D/E。

## 2026-12-23 · V4 B3 状态中文化/用途缺失/总览空失败中性态（42.24.608，本地）

- **实际修复**：`QualityCentre.vue` 标注状态（annotated/unannotated/confirmed_empty/partial/needs_review）和用途（train/val/test/unassigned）中文化；未知非空“状态待核验”、真实缺失“未提供”，title保留服务端缺失说明。`Overview.vue` 失败区 `:class {has-failures:!!failed?.items.length}`，仅确有失败行时标题用danger；空行显示紧凑中性提示 `当前读取范围内没有待处理失败任务。`，不再渲染空表格。
- **验证**：真实 Chrome 隔离后端 `overview-tabs.spec.mjs --grep "real overview retains project-scoped GT metrics"` **1 passed（13.8s）**。真实响应里 split 缺失的已标注行显示“已标注/未提供”，未标注行“未标注”；空失败区无红色类；随后刷新恢复、高级错评测/环境入口/标签清洗链仍通过。`npm run build --prefix frontend`通过；证据 `artifacts/test-runs/20261223-v4-b3-states-overview/`。
- **接续**：`VERSION.txt=42.24.608` 本地，不尝试推送/凭据。剩余：总览六指标核心/次要视觉层次及成功/运行/异常混合图、U4其余刷新/弹窗、B1密度、B2#16及D/E。视觉待 GPT/用户。

## 2026-12-23 · V4 C9 算法信息弹窗首屏业务/技术字段分层（42.24.607，本地）

- **已改**：`Algorithms.vue`算法详情对话框标题缺名回退“未命名算法”；`.algorithm-detail-summary`改为flex包含 `WorkspaceStatus` 中文 `algorithmState` + 类型/当前版本/模型版本数/框架；原`details.algorithm-metadata open`改为默认收起并标“技术信息”，raw ID/更新时间/外部标识仍只在展开可见。未改数据请求/版本操作/关闭/焦点恢复。
- **验证**：`frontend/tests/app-shell.spec.ts` 首个 monogram 用例补断言，真实 Chrome 1440×900 **1 passed（5.8s）**：状态“尚未训练”、当前版本缺失、raw `m0` 收起隐藏/展开可见/再收起隐藏、Esc关闭焦点回原卡、缺名对象标题“未命名算法”。截图 `artifacts/test-runs/20261223-v4-c9-algorithm-dialog/`；`npm run build --prefix frontend`通过。
- **更正 C6 证据**：C6 标题/动作归属断言现归属并实际运行于 monogram 用例（4.5s），截图 `artifacts/test-runs/20261223-v4-c6-library-header/`；C8 筛选/动效另跑 6.3s。之前把两者时间混写的行已更正。
- **接续**：`VERSION.txt=42.24.607` 本地，不尝试推送/凭据。下一步 U4 局部刷新、弹窗与侧栏、C11/20/23/25/26、B1素材密度、B2#16及D/E；视觉待GPT/用户。

## 2026-12-23 · V4 C6/U4 算法库页头动作本地归属（42.24.606，本地）

- **实际修复**：`Algorithms.vue` 移除 WorkspacePageActions/Teleport，新增本地 `<header class=algorithm-library-heading>`（h2算法库+说明+算法 toolbar：次按钮同步畅联云 loading 文本/图标原逻辑、主按钮新增算法 disabled 原约束）；筛选表单保持独立工具栏。`App.vue` 在 algorithms 路由隐藏重复全局 h1，保留面包屑及全局上下文；其他路由不动。新增 `.algorithm-library-heading`/title CSS。
- **验证**：真实 Chrome 1440×900，扩展 `app-shell` C8 用例：唯一 heading、新增/同步在本地 header 内、全局 `#workspace-page-actions .el-button` 为0，C8筛选/状态/动效回归 **1 passed（6.3s）**；npm build通过。截图 `artifacts/test-runs/20261223-v4-c6-library-header/.../ux-algorithm-local-heading-1440x900.png`；视觉待GPT/用户，未声明125/150缩放已验。
- **接续**：`VERSION.txt=42.24.606` 本地；不尝试推送/凭据。下一步 U4 其余页归属/局部刷新弹窗，C9 算法信息弹窗，B1素材密度，B2#16，其余C/D/E。

## 2026-12-23 · V4 C7/U4 单合法项目收起顶栏选择器（42.24.605，本地）

- `App.vue`新增 `singleProject`：仅在 store.checking=false、invalidated=false、accessUnavailable=false、projects.length===1且id===当前路由 projectId时显示 `.project-identity`（FolderOpened + role=status + aria-label当前项目 + title全名）替代选择器；invalidate/失败/多项目保持原选择器。新增 accessUnavailable 状态，刷新访问失败置true、成功清错误并置false；项目请求/切换/权限路由未改。`style.css`补静态身份截断样式。
- 验证：`app-shell` C8用例加入单项目断言 1 passed（6.4s）；`storage-import` 原用例改读 `.project-identity` 1 passed（14.0s）；既有双项目切换中止用例 1 passed（4.6s）；npm build通过。证据 `artifacts/test-runs/20261223-v4-c7-single-project/`、`...-storage/`、`...-multi-project/`。
- **未完成/接续**：加载中/访问失败独立截图、C6页头/C9信息弹窗、UX U4其余刷新/WorkspacePageActions 全量、C其余/D/E；`VERSION.txt=42.24.605` 本地，不尝试推送/CI。视觉待 GPT/用户。

## 2026-12-23 · V4 UX 专项 U1–U3 公共按钮/动效首样板（42.24.604，本地）

- **已改**：`frontend/src/styles/workspace-controls.css` 公共 `.el-button` 过渡(140ms色/阴影,80ms filter)、active亮度97%+inset shadow、主按钮轻外影/hover更柔阴影、次按钮白底细边并加 hover淡蓝/active深一档；`dialog-fade-*`/`el-drawer-fade-*`使用已有 `--ui-motion-enter`(200ms) 与 `--ui-motion-fast`(140ms)，reduced-motion下按钮0ms。未改产品业务/默认/权限。
- **验证**：`app-shell.spec.ts` C8 用例扩充，真实 Chrome 1440×900 验证选中、hover、mouse.down active+inset、拖离松手不触发、reduced-motion 0s；1 passed（6.2s）；新截图 `artifacts/test-runs/20261223-v4-ux-buttons/`：ux-algorithm-trainable-selected / ux-algorithm-secondary-hover / ux-algorithm-secondary-active（1440×900）。
- **接续优先级**：按用户新 U1–U7，继续公共 U4 页头归属/单空间/局部刷新与弹窗、素材库密度、B2#16连续、其余 C/D/E。`VERSION.txt=42.24.604` 本地，不尝试推送/凭据；独立视觉待 GPT/用户。

## 2026-12-23 · V4 C8 算法筛选 toggleTrainable 保留草稿修复（42.24.603，本地）

- **实际修复**：`Algorithms.vue::toggleTrainable` 从 `appliedFilters` 改为基于当前 `filters` 草稿：设置 training_state 后一次 apply，保留尚未提交 query/algorithm_type/industry/source_type/category_ids/sort。按钮增加 Check icon + 主色实底白字 pressed 样式，hover 仍深。
- **验证**：真实 Chrome 隔离 HTTP 新用例 `app-shell.spec.ts --grep "algorithm trainable toggle preserves"` **1 passed（7.3s）**，覆盖输入→切换、重置→行业+来源→切换、清空恢复/pressed false；`npm run build --prefix frontend` 通过。证据 `artifacts/test-runs/20261223-v4-c7-filter-toggle/`。
- **接续（用户新优先级）**：当前 C6/C7/C9 未完成，但用户要求先完成手头任务后立即转公共 UX 专项 U1–U7（按钮层级/状态、动效、WorkspacePageActions归属、刷新、素材库/训练/总览质量样板）。`VERSION.txt=42.24.603` 仅本地，不推送。下一轮从公共 `workspace-tokens.css`/`workspace-controls.css`/`app/style.css`/`App.vue` 进入，不重复升版或重复历史已完成测试。

## 2026-12-23 · V4 C18/C19 既有对齐与选择范围复核（不升版，无代码改动）

- 复核 `vue-material-filter-visual.spec.mjs` 的 `expectMixedCardGrid`：12 张混合素材在多密度/侧栏宽度下同排等宽、全行等高误差≤1px、元素不越界；头像文本隐藏不代表布局位移。该真实 Chrome 文件本轮已通过（touch 增强后 21.9s）；独立视觉仍待 GPT。
- `frontend/tests/native-material-selection.spec.ts --grep "material selection supports invert page"` **1 passed（11.3s）**，补页级反选和排除当前页已选的选中范围证据，输出在 `artifacts/test-runs/20261223-v4-c19-selection/`。未改代码/API，版本仍 42.24.602；完整跨页/筛选全选本轮未新增断言，不把它写作全部关闭。

## 2026-12-23 · V4 C5 算法头像修复后算法库回归（不升版，无代码改动）

- `tests/browser/experience-r2-algorithm.spec.mjs` 真实 Chrome 隔离回归：版本列表、持久转换与共享同步流程 **1 passed（8.7s）**，证据 `artifacts/test-runs/20261223-v4-c6-algorithm-library/`。未改代码/API，版本仍 42.24.602，仅记录头像修复未破坏既有算法库业务流；不尝试推送/CI。
- 接续：继续 C 其余（页头、空间、筛选、信息弹窗、弹窗/侧栏、正负样本、选中底栏、人工标注、按钮层级、刷新习惯）与 D/E；不能用该用例宣称 #6 页头视觉验收通过。

## 2026-12-23 · V4 C 第5项算法头像缺名兜底（42.24.602，本地）

- **代码修复**：`Algorithms.vue` 算法卡头像表达式对 `algorithm.name` 先做 typeof string 判断，非字符串/缺名回退“算”；非空名称沿用去空白后首个可见字符，未改卡片其他信息/动作或版本基准。
- **验证**：真实 Chrome 隔离 HTTP，`frontend/tests/app-shell.spec.ts --grep "algorithm cards keep the first visible initial"` **1 passed（4.2s）**，6 种名称（前导空白中文、YOLO、数字开头、长中文、空串、null）头像分别“安/Y/1/超/算/算”无 pageerror；`npm run build --prefix frontend` 通过；证据 `artifacts/test-runs/20261222-v4-c5-algo-initial/`。
- **版本/后续**：`VERSION.txt=42.24.602` 及 cache marker/a800 期望同步；仅本地，不尝试推送/CI。B3 剩余、三组样板、C 其余与 D/E 继续；视觉由 GPT/用户最终确认。

## 2026-12-22 · V4 B3 第4项标签审计/清洗治理入口实测（42.24.601，不升版）

- `overview-tabs.spec.mjs` 真实隔离项目用例在质量中心继续点击“标签审计”到 Vue `labels`（“标签管理” region）并返回，再点击“清洗与治理”到 Vue `native-cleaning`（“素材清洗任务” region）并返回；真实 Chrome **1 passed（11.9s）**，证据 `artifacts/test-runs/20261222-v4-b3-quality-governance-entry/`。
- 加上前两轮高级评测旧入口、场景实测/母模型评测与智能审计，质量中心入口映射及往返已本地定向验证；**不**声称标签/清洗写入操作全走完或独立视觉签收。未改产品代码，版本仍 42.24.601。下一步可转 B3 剩余视觉/业务链或 C 阶段独立项；不尝试推送/CI。

## 2026-12-22 · V4 B3 第4项高级评测 Owner 业务回归（不升版，无代码改动）

- 已恢复高级评测旧入口后，对保留的旧 Owner 既有业务用例定向复核：`tests/browser/scenario-evaluation-workspace.spec.mjs --grep "P2 review and reviewed-candidate handoff"` **1 passed（7.8s）**，验证冻结 Test 人工复核保存与已审核候选交接到原训练创建不自动执行。证据 `artifacts/test-runs/20261222-v4-b3-advanced-operations/`。
- 未改代码/API/权限，版本仍 42.24.601；现有高级评测完整业务操作由原 Owner 用例覆盖，未重跑整套。标签审计/清洗完整点击链和独立视觉仍待继续；不尝试推送/CI。

## 2026-12-22 · V4 B3 第4项入口映射补证（42.24.601，不升版，仅测试/文档）

- `overview-tabs.spec.mjs` 原真实 Chrome 用例补两段：质量中心“场景实测任务”到 Vue `scenario-validation` 且“新建场景检测”可见并返回；“母模型评测”到 `/quality/mother-model-evaluations` 的“评测历史”并返回。连同高级评测、质量概览与智能审计入口，已在 `V4_REMEDIATION_MATRIX_20261222.md` 建表。真实 Chrome 1 passed（13.4s），截图/输出在 `artifacts/test-runs/20261222-v4-b3-quality-map/`。
- 仅改测试台账，不升版；标签审计/清洗治理完整点击链、高级评测内部真实操作与本轮截图仍属待续。未做任何推送/CI/凭据/网络尝试。
- 最新本地 HEAD 以本轮最终日志为准（测试/文档提交后）；认证恢复前统一正常快进推送。

## 2026-12-22 · V4 B3 第4项返修：高级评测原入口恢复（42.24.601，本地）

- **差异修复**：`QualityCentre.vue` 头部加“高级评测”链接，目标为 `legacyUrl(projectId,'质量中心') + &quality_tab=advanced`；既有 `static/modules/vue-app-handoff.js` 只在合法 handoff、受信任项目与目标页就绪后调用原 `setQualityCenterTab411('advanced')`，缺 Owner fail-closed；原旧页面返回链接回 `/app/#/projects/:id/quality`。不改高级评测自身业务 Owner、API、冻结 Test/GT 权限，不新增入口名/不放宽 handoff 白名单。
- **验证**：`node --test tests/frontend/vue-app-handoff.test.mjs` 32 passed；真实 Chrome `overview-tabs.spec.mjs --grep "real overview retains project-scoped GT metrics"` 1 passed（11.6s）：质量中心点击“高级评测”真实打开旧“模型深度评测”，点“返回质量中心”回原 Vue 页；截图在 `artifacts/test-runs/20261222-v4-b3-advanced-entry/`。
- **接续**：`VERSION.txt=42.24.601` 本地已 bump（未推送）；四入口逐项映射、高级评测内操作/返回、B3 其余、C/D/E 继续；不宣称 #4 已全部关闭。

## 2026-12-22 · V4 B3 第4项源码核查发现入口口径偏差（无代码改动/不升版）

- **发现差异**：旧 `static/app.js::qualityTabs411()` 的四入口是质量概览、场景算法实测、高级评测、母模型评测；Vue `QualityCentre.vue` 当前四页签+头部链接是另一组能力（质量概览、素材与标注、训练与评测、智能审计；标签审计、清洗与治理、母模型评测、场景实测任务），且 `frontend/src` 全量检索无“高级评测”直达入口。此前把它当作第4项通过的口径错误，已在矩阵撤销。
- **当前状态**：不宣称 #4 通过；已有 Chrome 证据仅覆盖当前四个页签，尚需制作旧→实际能力→Vue目标→深链→返回表，处理高级评测入口缺失并确认其余原能力保留。未改产品/路由，未升版，未尝试推送。
- **本地 HEAD 延续**：`17198c160c50f49ef5ff6d577f6d8cbee54b930c`（本轮仅文档）。下一步优先处理高级评测旧入口缺失，再继续 C/D/E；PUSH_BLOCKED_AUTH/CI_NOT_VERIFIED 独立保持。

## 2026-12-22 · V4 B2 第16项报告结论入口与样本复核连续证据（42.24.600，不升版）

- **新增证据 `722a634b1`**：在既有真实 Chrome 报告用例中，从「样本诊断」点击“查看 FP 误检样本”沿同一报告身份进入评测 FP 列表，确认样本类型显示“FP 误检”、复核样本按钮可见、URL 保留报告/视图/issue；返回「训练概况」后继续原报告流程并恢复。目标真实 Chrome 用例 **1 passed（18.7s）**。
- **已有证据衔接**：同一大用例后续覆盖独立 Test 样本复核对话框、框级诊断、下一张/ArrowRight、收起/返回、Esc 关闭后焦点回原样本，原完整文件 `native-training-report.spec.ts` 2 passed（20.7s）；本轮未改产品代码。B2#16 本地定向证据已补，独立视觉仍由 GPT/用户确认。
- **推送独立待办**：本地 HEAD `722a634b15932a404e0813304068147230216354`；认证恢复前不做凭据/推送/网络重试，`PUSH_BLOCKED_AUTH`/`CI_NOT_VERIFIED` 保持。

## 2026-12-22 · V4 新增验证补强（42.24.600，不升版；6e6431b49 / 39e633a52）

- **停止远端尝试**：按用户新指令将推送/CI 独立登记为 `PUSH_BLOCKED_AUTH` 与 `CI_NOT_VERIFIED`；认证恢复前不重试登录/凭据/推送/网络检查，继续本地开发。
- **触屏真实交互**：`6e6431b49` 在 `vue-material-filter-visual.spec.mjs` 用 CDP touch emulation + 真实 `Input.dispatchTouchEvent` 触摸“更多操作”：无 hover 首进即可达，菜单打开含“查看图片”，按钮 aria-label 对应当前素材名，无详情/选择/批量栏副作用；触摸页标题关闭后菜单收起且按钮仍可操作、正常状态恢复。真实 Chrome 1 passed（21.9s）。
- **技术诊断显隐**：`39e633a52` 在 `training-tasks-native.spec.ts` 精确定位 `details.detail-config`：默认收起 raw 不可见；展开后 `final validation failed` 精确节点可见；收起后隐藏；恢复资格与单次 POST 断言均保留。真实 Chrome 1 passed（5.2s）。
- **继续**：下一步 B2 第16项报告→样本连续断言，再 B3 其余与 C/D/E。版本保持 42.24.600；本地 HEAD `39e633a528ae5b3e34a902e7e52698c76cea253a`，相对已确认远端 695c 的本地提交累积待认证恢复后统一快进推送。

## 2026-12-22 · V4 B2 第14项增量：最终模型验证失败识别本地完成（42.24.600，待推送）

- **代码**：`TrainingTasks.vue::taskFailureCopy()` 新增明确模式 `final validation failed|final_validation...` → “最终模型验证失败”与安全下一步；仍让服务端恢复诊断优先，不改状态、恢复资格、错误码或原始证据。真实 Chrome 隔离 HTTP：`training-tasks-native.spec.ts` 原恢复用例+行长错误用例 **2 passed（6.0s）**，前端构建通过。证据 `artifacts/test-runs/20261222-v4-b2-final-validation/`。
- **版本/推送**：`VERSION.txt=42.24.600` 及 cache marker/a800 期望已同步（本地未推送）。GitHub HTTPS 仍连接重置；当前本地领先远端 10 个提交，远端 695c0d4e9，不能声称 CI 或远端完成。`VISUAL_NOT_VERIFIED` 由 GPT 项目指挥官目视承担；C/D/E 仍待办。

## 2026-12-22 · V4 三轮样板矩阵校准（无代码改动/不升版；本地未推送）

- 按真实证据将 `V4_REMEDIATION_MATRIX_20261222.md` 末尾 B1/B2/B3 从 `PENDING` 改为 `PARTIAL / LOCALLY_VERIFIED / VISUAL_NOT_VERIFIED`，分别列明已通过小样本和缺口，不将局部子项通过写作整组样板完成。
- 本地 HEAD 仍 `a00eba803ad4c66fbfb5e73a83f9887fa6d0fe1b`（领先远端 6，含 P0/P1 CI 返修），版本仍 42.24.599；GitHub 推送 HTTPS 连续多轮 `Connection was reset`，本轮未新增成功推送/CI 新证据，未重复触发 Workflow。独立视觉由 GPT 项目指挥官负责、用户最终认可；硬件/现场/生产仍未验证。

## 2026-12-22 · V4 CI 返修（42.24.599，无版本升版；4ee052b94 / 6e99a4f46）

- **CI 证据**：GPT 指挥官独立核验 695c0d4e9 的 Frontend Runtime Stabilization Run 51057652677 为 18/19 Push 成功、1 失败；Job 157658100997 三例 `real-material-delete` 点击更多操作被 `.material-card-meta` 拦截；Job 157658100866 `training-tasks-native` 旧断言要求首屏 raw `final validation failed`。已读取真实 Job 日志。
- **P0 `4ee052b94`**：`MaterialLibrary.vue` 将卡名/动作隐藏规则限定在 `@media (hover:hover)`，触屏/无 hover 默认可达；桌面维持默认隐藏 hover/focus/selected 显露、不跳动。`real-material-delete.spec.mjs` 显式走默认隐藏→悬停显露→点击，并保留焦点保留已显露合法状态；`experience-r2-material` 补 move-out→focus→Enter 键盘断言；`vue-material-filter-visual` 用 touch emulation 验证 hover:none 默认可点。禁 force click/放宽断言/增超时。真实 Chrome 隔离结果：real-material-delete 三场景 2 passed + 复跑 1 passed（24.0s），experience 1 passed（15.0s），vue-material 1 passed（24.0s）。
- **P1 `6e99a4f46`**：确认旧测试与 V4 #14 中文首屏指定交互冲突，更新 `frontend/tests/training-tasks-native.spec.ts`：首屏须有“训练执行异常”与下一步且不含 raw，切日志诊断并展开技术诊断仍见 raw；不删恢复资格/仅原 POST 次等断言。`--grep "native training recovery posts only"` 1 passed（5.3s）。
- **状态/接续**：`VERSION.txt=42.24.599` 未改；两独立提交已本地验证，待集中 push。推送后按最终准确 SHA 单查一次；后续继续 B2#16 连续操作、B3余项及 C/D/E。`VISUAL_NOT_VERIFIED` 由 GPT 项目指挥官独立目视、用户最终认可。

## 2026-12-22 · V4 B3 总览刷新失败陈旧标注（42.24.599）

- **B3 #1 增量**：`Overview.vue` 在 `core&&reads.errors.core` 时显示 role=status 的“以下为最近一次成功读取的指标；当前刷新失败，不代表最新值。”；恢复后消失。未改服务端、指标来源、项目作用域、旧成功快照保留逻辑。
- **验证**：真实 Chrome `overview-tabs.spec.mjs` 首用例 1 passed（10.5s），旧指标保留且带陈旧说明，恢复后 3 张/33.3% 且提示消失；`npm run build --prefix frontend` 通过。证据在 `artifacts/test-runs/20261222-v4-b3-stale-overview/`，`VISUAL_NOT_VERIFIED`。
- **接续**：`VERSION.txt=42.24.599` 同步 cache marker/a800 期望；B2 第16剩余连续断言、B3其余项、C/D/E 待办；准确 SHA CI 按推送后单次查询。

## 2026-12-22 · V4 B3 第 4 项质量中心四入口复核（无代码改动/不升版）

- **复核**：`QualityCentre.vue` 当前已有四页签：质量概览、素材与标注、训练与评测、智能审计。本轮不改代码/API，版本保持 42.24.598。
- **验证**：既有真实 Chrome 总览质量用例（10.4s）覆盖前三入口；本轮单独运行 `experience-r2-material.spec.mjs --grep "material audit entry separates integrity and smart analysis"` **1 passed（20.3s）**，验证智能审计入口、不写入与状态保持。证据在 `artifacts/test-runs/20261222-v4-b3-quality-audit/`。未形成四入口单一连续路径，`VISUAL_NOT_VERIFIED`。
- **接续**：B2 第 16 项剩余连续断言、B3 其余项、C/D/E 仍待；文档提交准确 SHA CI 按推送后单次查询记录。

## 2026-12-22 · V4 B2 第 16 项报告过长复核（无代码改动/不升版）

- **复核**：`NativeTrainingReport.vue` 首屏是核心指标/结论与 tab，独立评测内已有 TP/FP/FN 入口；`openSamples()` 沿用原报告身份跳同报告评测样本。既有 `native-training-report.spec.ts` 2 passed（20.7s）覆盖真实 TP/FP/FN、冻结图片与框级诊断。未改代码，版本仍 42.24.598。
- **缺口**：尚无“结论→误检→放大→下一张→返回”单一路径的完整断言和独立目视；不宣称该设计视觉签收。B3 其余项、C/D/E 仍待办；本次为纯复核文档，准确 SHA CI 按推送后单次查询记录。

## 2026-12-22 · V4 B3 总览与质量概览基线复核（无代码改动/不升版）

- **复核**：现有 `Overview.vue` / `QualityCentre.vue` 已有真实项目作用域指标、刷新失败保留已成功快照和恢复、质量概览标注覆盖率及素材/训练真实下钻；本轮不改代码/API，版本保持 42.24.598。
- **验证**：真实 Chrome 隔离服务 `tests/browser/overview-tabs.spec.mjs --grep "real overview retains project-scoped GT metrics"` **1 passed（10.4s）**：1280×720 下指标素材 2/已标注 1/框 1/标注率 50.0%；刷新失败显示 alert 但旧成功指标仍在，恢复后 3/33.3%；算法库入口、质量覆盖率 33% 与分母 3/1、素材详情真实 identity、失败任务恢复资格链接均可达。证据在 `artifacts/test-runs/20261222-v4-b3-overview-quality/`；`VISUAL_NOT_VERIFIED`（读图工具凭据不可用）。
- **接续**：B3 仍有 3 全站按钮、4 质量中心四入口、18/19 等 C/B 项需继续，B2 #16 与 C/D/E 待办；不把本次基线复核当作整组视觉签收。文档提交推送后的准确 SHA CI 单查见最终回执。

## 2026-12-22 · V4 B2 第 17 项报告内容复核（无代码改动/不升版）

- **复核**：现有 `NativeTrainingReport.vue`/`NativeEvaluation.vue` 已按来源与基准分列 best/last、Val/独立 Test 与缺失证据，不混算指标；本次未改代码/API/口径，`VERSION.txt=42.24.598` 不变。
- **验证**：真实 Chrome 隔离 HTTP 完整 `frontend/tests/native-training-report.spec.ts` **2 passed（20.7s）**：覆盖任务来源、历史分页、冻结评测，以及隔离成功报告 fixture 的 best/last/独立 Test 证据；证据在 `artifacts/test-runs/20261222-v4-b2-report-full/`。`VISUAL_NOT_VERIFIED`；纯核查不升版。
- **接续**：B2 第 16、B3、C/D/E 仍待；准确 SHA CI 以本次文档提交推送后的单次查询为准。

## 2026-12-22 · V4 B2 第 15 项训练报告评测页签缓存（42.24.598）

- **B2 #15**：`NativeTrainingReport.vue` 初次进入评测后保留 `NativeEvaluation`（外层 `v-show`），切换 pane 时按 pane 保存/恢复滚动；`routeKey`（项目/算法/版本/任务）变化清空滚动缓存与已访问状态，原有 key 仍保证重建。原评测接口、状态、权限与报告口径未改。
- **验证**：`native-training-report.spec.ts` 原完整用例增加连续 3 次评测↔概况断言：无新增评测 GET、`.evaluation-overview` DOM 标记保留、低置信度筛选与滚动保留；真实 Chrome 隔离 HTTP `1 passed`（18.2s），`npm run build --prefix frontend` 通过。证据在 `artifacts/test-runs/20261222-v4-b2-report-cache/`；`VISUAL_NOT_VERIFIED`。
- **接续**：`VERSION.txt=42.24.598` 同步 cache marker/a800 期望；准确 SHA CI 单查见最终回执。B2 第 16–17、B3、C/D/E 未完成；不宣称整个目标或全站视觉完成。

## 2026-12-22 · V4 B2 第 12.1–12.4 项创建训练复核（无代码改动/不升版）

- **复核**：当前 `TrainingCreate.vue` 已有原入口的居中三步（数据与模型、训练方案、确认创建）、返回保留输入与摘要；不改页面/API/合同，`VERSION.txt` 保持 42.24.597。
- **真实 Chrome 隔离 HTTP**：`frontend/tests/native-training.spec.ts --grep "native training: overlay"` **1 passed（8.9s）** 覆盖 1→2→1→3 回退保留优先级 37、2 张训练素材摘要、第三次步骤摘要、确认只 POST 1 次并进入原任务详情、刷新后不重现弹窗；`native training: ordinary` **1 passed（6.9s）** 覆盖普通入口。证据在 `artifacts/test-runs/20261222-v4-b2-wizard/`。`VISUAL_NOT_VERIFIED`；该纯核查只记文档证据，不升 patch、不触发开发迭代。
- **接续**：B2 15–17 报告、B3、C/D/E 仍未完成；本轮后续准确 SHA CI 以推送后单次查询为准。

## 2026-12-22 · V4 B2 第 14 项任务详情中文失败原因（42.24.597，承接 42.24.596）

- **B2 #14**：`TrainingTasks.vue` 将 #13 的错误归类 helper 扩展为 `taskFailureCopy()`（中文原因+安全下一步），失败详情首屏优先使用既有恢复诊断 `failureDiagnosis`，否则给中文摘要与建议；未知只显示“训练执行异常”的真实兜底，完整 `task.error`/错误码/恢复诊断仍保存在「日志与诊断 › 技术诊断」，不改恢复资格、任务权限或任务身份合同。未改后端/API。
- **验证**：新增 `frontend/tests/native-training-actions.spec.ts` 用例（首屏 `磁盘空间不足`+建议且不含 ENOSPC，展开技术诊断后能看到原错）；修后 1 passed（4.3s），全文件 6 passed（11.4s），`npm run build --prefix frontend` 通过。改后 1440×900 截图在 `artifacts/test-runs/20261222-v4-b2-detail/`；`VISUAL_NOT_VERIFIED`（读图工具凭据不可用）。
- **接续**：`VERSION.txt=42.24.597` 及 cache 标记/a800 期望值同步；准确 SHA 的 CI 单次查询记到最终回执。B2 的 12.1–12.4 创建训练、15–17 报告、B3、C/D/E 尚未完成；不宣称整组视觉签收或目标完成。

## 2026-12-22 · V4 B2 第 13 项训练任务行高中文摘要（42.24.596，承接 42.24.595）

- **B2 #13**：`TrainingTasks.vue` 的任务列表进度列不再直接显示完整 `row.error`（旧样式允许任意换行并撑高整行）。新增 `taskTableIssue()`：按明确异常模式归类磁盘空间不足/显存或内存不足/权限不足/训练服务连接失败/训练请求超时/训练进程异常退出，未知错误只给“执行异常，查看详情核对原文”；`.task-error` 改为单行省略。原始错误和诊断仍在任务详情；未改后端/读取/任务生命周期合同。
- **验证**：新增 `frontend/tests/training-tasks-native.spec.ts` 长错误三态用例，真实 Chrome 静态构建+隔离 HTTP：先修前断言失败，再修后 1 passed（4.5s），该文件全套 16 passed（46.6s）。改后截图 `artifacts/test-runs/20261222-v4-b2-row13/`，无改前截图；`VISUAL_NOT_VERIFIED`。`npm run build --prefix frontend` 通过；`VERSION.txt=42.24.596`、`static/index.html` cache 标记、`tools/a800_replacement_check.py` EXPECTED_VERSION 已同步。
- **接续**：B2 其余步骤（12.1–12.4 创建训练三步、14 任务详情、报告 15–17）及 B3、C/D/E 待做；B1/B2 均未独立视觉签收，最终准确 SHA CI 按推送后单次查询记录。`PG_CUTOVER=CUTOVER_NOT_READY`。

## 2026-12-22 · V4 B1 素材卡状态与悬停显露（42.24.595，承接 42.24.594）

- **基线/版本**：A 阶段提交链已推送至 `eaa914eec406121ba9c7efa4efda2928c4b47465`（42.24.594），准确 SHA 单次 CI 快照 40 runs（37 queued、3 in_progress、无 failure），记 `CI_PENDING`，不再轮询。B1 增量提交 `c86cfeca6`；`VERSION.txt` 升至 `42.24.595`，同步现有 cache 标记与 a800 检查期望值。四份保护文件哈希未变。
- **B1**：按 V4 第 24 项及既有 P7A/B 工作习惯（素图只先识别，操作靠悬停/焦点显露），`MaterialLibrary.vue` 让卡片名/动作默认 `opacity:0`，动作区关闭 pointer 命中但保留原占位、不重排，`:hover/:focus-within/.is-selected` 显露；`prefers-reduced-motion` 下取消过渡。保留标注、更多、预览、多选、底栏、分页、正式标注 Owner，不改 API/数据。
- **验证**：`npm run build --prefix frontend` 通过；真实 Chrome `experience-r2-material` 1 passed（含离开默认隐藏/悬停显露），`vue-material-filter-visual` 的 `final material library keeps…` 1 passed（12 张混排、五列/侧栏开合/密度、高度差 ≤1、无溢出、默认/显露状态），`native-materials` 2 passed（unknown/acknowledged 写回执），`material-workflows` 选中队列到正式标注再返回 1 passed。截图存未跟踪 `artifacts/test-runs/20261222-v4-b1/{before-r2,after-r2,after-filter-visual,queue-return}`；`R1/R2/R3/P*/参考` 副本也在该证据目录。视觉工具返回 `OLLAMA_LOCAL_KEY is not configured`，未完成目视，保持 `VISUAL_NOT_VERIFIED`。
- **未完成/接续**：独立目视签收、准确 595 SHA 的 CI 单查、B1 其余问题合流与 B2/B3 三大样板、C/D/E 待办；本轮未宣称全 41 项关闭。`PG_CUTOVER=CUTOVER_NOT_READY`，未触碰真实硬件/现场/生产。

## 2026-12-22 · V4 A 阶段：真实状态恢复、正式标注自动保存与历史帧（开工 0c484f260）

- **基线与版本**：分支 `feature/external-algorithm-publishing`，PR #18 Open Draft，开工 HEAD `0c484f26018bee21e73653710b7ca5986e06c2f4`；本迭代 `VERSION.txt=42.24.594`（同步 `static/index.html` 缓存键与 `tools/a800_replacement_check.py` 期望值，版本检查 12 passed）。四份受保护未跟踪文档哈希保持原值。完整清单见 [V4_REMEDIATION_MATRIX_20261222.md](</D:/lab/p2b2-backend/docs/architecture/V4_REMEDIATION_MATRIX_20261222.md>)。
- **A 已落地**：A-10 `3b6401a37`（源模型读取超时/失败不再落成空态，原身份重试，源选择不被旧响应覆盖）；A-22 `8c39e638d`（Vue 正式标注恢复旧版 900ms 自动保存、切图/离开守卫等待保存、冲突与未知回执保留编辑；最后一框删除仍为 `unannotated` 不自动确认负样本）；A-27 `7e1e15f75`（历史结果按 `result.materials` 分页缩略图/缺口事实/复用 MaterialPreview 放大/前后帧，VideoStage 补放大前后）；A-36 `fa8c64ad6`（训练策略加载、失败、管理员、只读态分开，未扩大全局写权限）；A-39 `4b4dcf04e`（完成后按真实 `storage_source_id` 回读素材，新增真实隔离 uvicorn+Worker+SQLite 连续用例）。A-21 为既有修复复核：正负样本筛选与公共负样本池既有证据通过，无新代码。
- **本地验证**：Vue build/type/offline 检查通过；定向真实 Chrome：`native-conversion-history` 新源模型状态 1 passed、源身份/旧响应行测试 1 passed；`native-materials` 2 passed；真实服务 `material-workflows` 正式标注自动保存/跨页/409 1 passed、删除最后一框 1 passed；`native-video-tasks` 新历史帧 1 passed；真实隔离 `video-task-performance` 真实帧 1 passed；`training-presets-config` 4 passed；`storage-import.spec.ts` 6 passed 与新增真实隔离 `storage-import-continuous.spec.mjs` 1 passed；`test_material_sample_kind_filters.py` 2 passed、`test_negative_pool_source_contract.py` 10 passed、`test_training_presets_api.py` 4 passed、`test_a800_replacement_check.py` 12 passed。均为 `LOCALLY_VERIFIED` 小样本/隔离范围，不外推生产或真实硬件。
- **尚未核实/接续**：独立目视 `VISUAL_NOT_VERIFIED`（本轮无图片识别可用，仅客观测量与功能证据）；最终候选 SHA 的 CI 待推送后单次查询；B 三组正式 Vue 样板（B1/B2/B3）与 C/D/E 仍待执行。未改后端 API/数据库/权限/安全核心，未操作真实训练、转换、硬件、生产数据或部署，`PG_CUTOVER=CUTOVER_NOT_READY`。

## 2026-12-22 · 42.24.593 发布候选收口（开工 85a05b848）

- **版本/基线**：唯一分支 `feature/external-algorithm-publishing`，PR #18 Open Draft；`VERSION.txt` 仅本次从 `42.24.592` 升至 `42.24.593`，同步现有 `static/index.html` 缓存键与 `tools/a800_replacement_check.py` 当前版本检查。推送后以本段所在提交的完整 SHA 及单次查询回执为准。
- **K 清阻断**：真 PG storage-import Worker 首错为 recheck 仍走 YOLO 的“同源更新”分支而不是 DUPLICATE；第二次独立复扫改为既有 images 格式，并修正 `ImportCandidateStore.duplicate` 的 SQLite 0/1 口径。人工标注返回的 `return_scroll` 丢失已在 `App.vue::primaryBack()` 最小修复，保留原筛选 query 并回到原滚动位置；原回归现在断言 `scrollY=96`。v42.25 在 3a502df86 的 runtime 合同首错为 `_PinnedMaterialStore.count_filtered` 缺失（3 个 v53 全快照异常恢复测试）；为 fake store 补 `count_filtered` 后原文件 `-k full_snapshot` 6 passed。前批“存储导入 RUNNING 刷新无恢复入口”复核后无既有任务列表/入口或文档承诺；需要新增持久化与恢复入口，保留为待产品决定，不擅自补入口。
- **L/M 验证**：既有 `test_formal_business_combined_regression::test_formal_combined_business_regression` 1 passed；`a800_replacement_check` 12 passed；version marker/AI review 静态元数据 Node tests 16 passed；目标 Chrome 回归通过（F 冻结待核验/恢复、G 真 125%/150%、H 双缺血缘 150%、I 交付 UNKNOWN 刷新、J 迁移部分成功/原任务 retry、K 返回滚动）。现有 CI push 路径增加 `VERSION.txt` 以在只升版提交触发确实需要的 FRS/v42.25/Portable/Storage/Remote Material Import/Login/AI Annotation Recovery。
- **接续**：最终准确 SHA 的 CI（含 Storage Cache Governance 真 PG U3-A 6 条与 storage-import Worker 1 条）和同 SHA Frontend CI 构建制品核验/隔离启动仍待推送后回执；`PG_CUTOVER=CUTOVER_NOT_READY`，不进入生产部署。

## 2026-12-21 · 真 PostgreSQL 普通上传 A/B/C（基线 3d57f83b；CI 待推送后单次核对）

- 开工基线 `3d57f83badca9ed8a02f469ca80b0e113ba27e39`；分支 `feature/external-algorithm-publishing`，PR #18 Open Draft；`VERSION.txt=42.24.592`；四份受保护未跟踪文档哈希原值。A/B/C 独立提交：A `b8051c73dc6919bcc18b53140a225747bfb89fef`、B `a83c4812764bbaeced9fc6667cfb987d7bccb46f`、C `bdc59990dd2cccbe8fbb027cb2a78702b033e27e`，本交接段随后成独立文档提交并作为本轮最终推送 HEAD。
- **A 延迟标注归属**：`app.py::_v50_end_image_batch()` 复用已有 `annotation_repository` 缓存；缓存为空时改走 `open_annotation_repository(project_dir(project_id))`，保持原准入/异常语义。`tests/integration/test_u3_plain_upload_http_postgres.py` 保留原断言，新增 PG 同 ID 持久 `unannotated` 行（version>=1）与 SQLite 同 ID 无持久标注证据。本地受影响 SQLite 三文件 **18 passed**（plain upload/perf truth 6、请求恢复 6、存储源保护 6）。真 PG 原用例仅 hosted 验收。
- **B 完成回执中断恢复**：仅将 `_plain_upload_recover_receipt()` 成功分支 `materials.count()` 改为同实例 `materials.count_filtered()`，保留全项目口径及 claim/manifest/来源/持久标注版本/状态错误语义。新增真 PG HTTP 用例 `test_plain_upload_http_real_postgres_recovers_after_receipt_commit_failure`：首次请求只注入 `UploadBatchStore.complete_upload_request()` 异常，核实 HTTP 500、`PROCESSING`、prepared ID、PG 素材+标注持久真值；同请求恢复返回原 batch/image、`replayed=true`、`SUCCEEDED`、`upload_material_total=1`，再次重放身份/总数不变，窄 spy 证明恢复只调用一次 `count_filtered()`、重放不调用，恢复/重放无素材/标注写入且对象文件字节唯一不变。本地 `tests/api/test_upload_request_recovery.py` **6 passed**；忽略的轻量 SQLite 调用边界检查 PASS（恢复 count_filtered 一次，legacy count 0 次，持久重放 count 0 次）。真 PG 待 hosted。
- **C 失败保护与零值合同**：新增真 PG `test_plain_upload_http_real_postgres_annotation_failure_then_unconfirmed_recovery`，仅目标项目标注提交失败后核实 PG 素材已持久化、annotation 行实际为 0、回执停在 PROCESSING；解除注入同请求恢复返回既有 409 `UPLOAD_REQUEST_RECOVERY_UNCONFIRMED` 且回执 `FAILED`，无重复上传/补造标注，索引/对象字节保留。新增真 PG `test_plain_upload_http_real_postgres_zero_total_receipt_ignores_later_materials`，真实不支持扩展名持久 `upload_material_total=0`、后续成功图使当前总数=1，原零值回执重放仍 `total=0`/原失败明细/空素材 ID 且 `count_filtered()` 0 次；原缺 total 补读断言保留。`storage-cache-governance.yml` 仅将该 JUnit 最低用例数 `1→4`；本地合法收集 4 个具名用例（未执行真 PG）。
- **状态/接续**：本地定向与调用边界 `LOCALLY_VERIFIED`，真 PG A/B/C 为 `CI_PENDING`（以本轮最终准确 SHA 单次查询的 `storage-source-postgres` JUnit 为准，不能用本地收集或旧 SHA 绿灯外推）；`PG_CUTOVER=CUTOVER_NOT_READY`。未改默认 SQLite/正式 Owner、Schema、生产数据/服务、Task 安全核心或部署；`VERSION.txt` 和四份保护文档不变。验证产物仅留在忽略 artifacts，不提交。

## 2026-12-21 · v53 完整快照数据库异常与 revision 边界（基线 364601b0）

- 只改 `app.py` v53 完整快照：新增 `_v53_read_snapshot_or_error`，core=false 冷启动、显式刷新、热缓存/重建及项目计数统一既有数据库读取异常 -> `BOOTSTRAP_DATABASE_UNAVAILABLE`（SQLite busy/locked 保持 `BOOTSTRAP_DATABASE_BUSY`）503、no-store、无 annotation_summary；仅捕获既有数据库读取异常类型。`psycopg.OperationalError/InterfaceError` 仅当驱动已在 `sys.modules` 时识别，不在 app.py 直接 import，修复了 b5eef4 的 Algorithm PostgreSQL Runtime provider-boundary 失败。`_v53_build_snapshot` 在 `summary()` 前后用同一权威 annotation repository 校验 `current_revision()`，变化时抛既有 `BOOTSTRAP_REVISION_CHANGED`，HTTP 回既有可重试 `BOOTSTRAP_PENDING` 503（Retry-After 1），不发布本次快照/不覆盖共享缓存；下一次稳定后返回并缓存新摘要。core=true 后台流程未改，默认 SQLite/Provider/Picker/Schema/生产配置未改。
- 先加 HTTP 回归并在 364601b0 确认3条失败。实现后 `test_v53_annotation_provider_integration.py` **15 passed**；含既有 Provider diagnostic 与 bootstrap lifecycle 三文件 **31 passed**（保留并覆盖既有26项）；四个手写 SQLite 缓存夹具 **4 passed**。另测 SQLite busy/locked 在冷启动、显式刷新保持原错误码。未运行全仓；隔离 PG 仍为真实仓储/admission/env+替换 `_connect`，不是现场真实 PG。
- 状态：`V53_INTEGRATION=LOCALLY_VERIFIED / CI_PENDING`（按新最终 SHA 查询一次 hosted），`PG_CUTOVER=CUTOVER_NOT_READY`；生产 PG/Picker/Schema 与 SUMMARY_PARITY 不外推。详见 D2 §7。

## 2026-12-21 · v53 标注快照缓存校验补修（基线 878a0776）

- 只改 `app.py` v53 缓存校验：核心/完整快照新增内部 `_v53_annotation_revision`；authority 缺失/不符与 revision 缺失/变化均 cache miss。`core=true` 仍只触发既有后台构建并回 `BOOTSTRAP_PENDING` 503；`core=false` 从当前 Provider 重建完整摘要并更新共享缓存。探测/重建的数据库读取仅捕获 OSError、sqlite3 与可选 psycopg 连接类异常，回既有 `BOOTSTRAP_DATABASE_UNAVAILABLE/BUSY` 503 且无旧摘要，恢复后回读当前值。内部 authority/revision 字段仍被公开响应过滤。默认 SQLite、权限、Picker、Schema、启动/恢复流程未改。
- 先写审计回归于 `tests/api/test_v53_annotation_provider_integration.py` 并在 `878a0776` 确认 4 条失败；实现后该文件 **10 passed**，含旧 Provider 与 bootstrap lifecycle 定向三文件 **26 passed**。四个旧手写快照夹具补有效 SQLite authority/revision 标记，定向 **4 passed**；`test_model_configs.py` 单独 **27 passed**。未运行全仓；本地隔离 PG 仍只用 admission/env+替换 `_connect`，不是现场真实 PG。
- 状态：`V53_INTEGRATION=LOCALLY_VERIFIED / CI_PENDING`（按新最终 SHA 查一次 hosted），`PG_CUTOVER=CUTOVER_NOT_READY`，生产 PG/Picker/Schema 暂缓。`SUMMARY_IMPLEMENTATION`/`SUMMARY_PARITY` 不因本批缓存修复外推。详见 D2 §7。

## 2026-12-21 · v53 标注读取接入 Provider（基线 cbf3545a）

- 实现提交 `155e6170d507ae5fe291184abfe97c371fa65fba`。只改 `app.py` 的 v53 读取与缓存：`_v53_core_revisions`、`_v53_build_core_snapshot`、`_v53_build_snapshot(core_only=False)` 统一经 `_v53_annotation_repository→open_annotation_repository(project_dir(project_id))` 读取当前 Provider 的 annotation revision/summary；默认仍 SQLite，缺 DSN/admission/连接失败直接拒绝、不回落旧摘要。
- 核心与完整快照带内部 `_v53_annotation_authority` 仓库类型标记，公开 `v53/bootstrap/snapshot` 响应会过滤该字段：`core=true` fresh 需 revision 与 authority 都匹配（同 revision 但 SQLite→PG 不同则走既有 `BOOTSTRAP_PENDING` 503，不返回旧摘要）；`core=false` 缓存 authority 不符时经 `_v53_build_snapshot` 从当前工厂重建、保留 projects 并更新共享缓存后返回。权限、默认库、Picker、Schema、后台/恢复流程未改。
- 新增 `tests/api/test_v53_annotation_provider_integration.py` 6 条回归（默认 SQLite 一致、隔离选择 PG 仓储的 revision/summary、缺 DSN/连接拒绝、core true/false 同 revision 缓存失效）；更新旧 provider diagnostic 两条旧缺陷断言。定向三文件 **22 passed**，相关四文件 **62 passed**；Python 编译通过，未运行全仓/真实生产 PG。 现有 `.github/workflows/v42.25-release-regression.yml`（原已监听 `app.py` 并运行 bootstrap lifecycle）已显式加入新回归与改写的 diagnostic 文件到触发路径和 `runtime-contracts` 命令，不新增 workflow。
- 状态：`V53_INTEGRATION=LOCALLY_VERIFIED / CI_PENDING`（新最终 SHA hosted 结果待查）；`PG_CUTOVER=CUTOVER_NOT_READY`（未启用正式 PG Picker/写入、未切换）。`SUMMARY_IMPLEMENTATION=IMPLEMENTED`，`SUMMARY_PARITY` 仍需新 SHA 的 U3-B 真实 PG JUnit 独立确认，不由本轮本地隔离测试外推。详见 `docs/architecture/D2_PG_RECONCILIATION_CHECKLIST_20261220.md` §7。

## 2026-12-21 · 接续 ffcde27d：三项证据与 hosted 回读

开工 `ffcde27dbbd1004a93078e68cd81db8db98e14e9`；本段只有测试/证据修改，未改产品、数据库默认或 v53 实现。

- **转换记录真 Chrome 150%**：提交 `20a101183`。改 `frontend/tests/native-conversion-history.spec.ts`，150%真实默认缩放+1280×720物理视口(853×480 CSS,DPR1.5)把首行行尾按钮滚至视口中央，截图默认仅真实viewport；断言 trigger=`(796.67,222.14,36×36)`、下拉 menu=`(748.67,270.67,84×80)`、两个 menuitem 全部在853×480内，document scrollWidth=853；截图后用鼠标点击“查看详情”中心并到达原转换详情路由（带query）。命令 `cd frontend; npx playwright test tests/native-conversion-history.spec.ts --grep 'conversion history row actions stay reachable'` → **1 passed (5.7s)**。新截图/几何：`artifacts/test-runs/20261221-followup-three/conversion-history-150-final/`；旧偏移截图已从上一批 ignored evidence 中移除，不再作为证据。
- **ZIP 确认真缩放**：提交 `2c1485633`。仅扩展既有 `tests/browser/native-zip-advanced.spec.mjs` 的 ZIP pager/staged confirm 隔离用例：在 impact preflight 完成且确认按钮可用、尚未变更分类的时点，以真实 Chrome `settingsPrivate.setDefaultZoom` 依次125%/150%，断言 DPR/innerWidth、确认/返回按钮在视口且无根页横向溢出，拍 `zip-confirm-1280x720-zoom-125.png`/`-150.png` 并写 geometry，然后恢复1继续原失联回执/幂等流程。命令 `npx playwright test tests/browser/native-zip-advanced.spec.mjs --grep 'ZIP label pager, search and staged creation'` → **1 passed (38.8s)**。证据 `artifacts/test-runs/20261221-followup-three/zip-confirm-zoom/`：125 inner1024×576 DPR1.25 confirm `(903.6,515.2,83.6×36)`；150 inner853×480 DPR1.5 confirm `(733.33,419.33,83.33×36)`；documentWidth均=innerWidth。
- **AI 审核回执丢失**：提交 `0fb21a121`。复用既有 `tests/browser/native-ai-review-finish.spec.mjs`，仅加证据：丢ACK后界面“提交结果未确认：请核验原操作”且 `.review-finish-status` 不出现“已正式入库”；点击“核验原操作”后“整批已结束”且 batch POST仍1次。截图 `native-ai-review-finish-ack-lost-1280x720.png`、`native-ai-review-finish-ack-recovered-1280x720.png` 已生成在 `artifacts/test-runs/20261221-followup-three/ai-review-ack-lost-retry/`（新增断言段通过；本地两次复跑在随后独立 `task_worker.py` 后读取任务详情遇 ECONNRESET，测试整体未本地绿；同一 spec 在 ffcde hosted browser-navigation shards 均完成，详见 CI 回读。未把该本地失败当产品失败或通过）。
- **独立 Test 关闭回原报告**：提交 `0fb21a121`。在既有 `frontend/tests/native-training-report.spec.ts` 的独立 Test 样本复核 Escape 关闭后补 `reportDialog` 仍可见断言和截图 `native-report-independent-test-return-1280x720.png`（既有 focus回`data-review-sample=i3`、复核POST0、原困难样本入口仍可见断言全部保留）。命令 `cd frontend; npx playwright test tests/native-training-report.spec.ts --grep 'native report preserves task origin'` → **1 passed (18.2s)**；证据 `artifacts/test-runs/20261221-followup-three/independent-test-report-return-retry/`。
- **ffcde 的 hosted 回读**（2026-12-21 查询快照，不重跑）：28条匹配run中26 success、1 failure、1未完成；详见 `artifacts/test-runs/20261221-followup-three/hosted-ci-ffcde27d.json`。**Frontend Runtime Stabilization** run `50671144717` #6154 completed/**failure**：真实 Chrome browser-navigation 三个 shard 与 prepare 均 success；失败是 `frontend` job `156355896580` 的 `Frontend unit tests`，根因 `tests/frontend/mother-model-preinstall.test.mjs:62` 仍断言 `app.py` 含 `scheduler_models = _prepared_mother_model_rows()`，而该实现已在第4批迁入 `runtime_catalog_service.py`。run artifacts 含 `ai-annotation-ui-…-shard-1/2/3`(id17384617804/17385455491/17385331197)、fonts、perf；因该失败不冒称全绿。**修正提交 `79dcc5ed9`**只改 source guard指向新 owner并补薄委托断言；`node --test tests/frontend/mother-model-preinstall.test.mjs` 8 passed。本地 Node20完整frontend unit另有13项因无法加载TS/环境差异失败（与本次改动无关），未冒充通过。新SHA CI待推送后记录。
- **ZIP Import Durable Runtime** run `50671144720` #1651 completed/**success**；4 jobs 全success：contract ubuntu `156355230643`、contract windows `156355230663`、backend-persistence `156355230451`、real-chrome-refresh `156355230680`。artifact `17384337154` name `training-ingestion-read-baseline-ffcde27dbbd1004a93078e68cd81db8db98e14e9`，27,888 B，digest `sha256:8b994ef5151fabdc6b58b020d8c219e471b1bd8a193afc6ba0b0713f169c4404`。此为新SHA的真hosted证据，但未回填到本地数量或用它替代新SHA待查。
- v53仍按第5批只记录缺陷未改；字段口径/所缺能力/最小合同见 [D2 §7](/D:/lab/p2b2-backend/docs/architecture/D2_PG_RECONCILIATION_CHECKLIST_20261220.md)。

## 2026-12-21 · 后续五批（第 1–5 批，LOCALLY_VERIFIED_SMALL / CI_PENDING）

开工基线 `621572ff1e4280917f8b24308f67f76a7345c145`。本批按授权顺序完成，证据只证明隔离/小型样本，不替代 hosted 最终 SHA CI、生产或硬件。

| 批 | 提交 | 实施与复验边界 |
|---|---|---|
| 1A | `b16f753ef45ca9f293dcf38e7b5d3b04f00c63e9` | `views/ConversionHistory.vue` 执行状态复用 `stateLabel`；阶段只映射已证实 `converting→转换中`、`completed/finished→已完成`、`queued→排队中`、`resource_waiting→等待资源`，未知显示“状态待核验/阶段待核验”并保留原码 title，缺字段“未提供”，0 保留 0%。过滤字段与 HTTP 查询原值、详情/更多未改。`native-conversion-history.spec.ts` 定向3 passed（含1440列表、真Chrome150%行尾菜单）；证据 `batch1c`、`batch1`。 |
| 1B | `ae5b948dbd16653567b822a65f05d2b82a377af8` | `StorageRescan.vue` step===2 主统计四项只显示一次；`NEW/CHANGED/MISSING/ANNOTATION_INVALID` 从重复列表排除，其余仅进入“其他差异”折叠；无其他不渲染。原0/缺值、策略默认、四步、示例/原接口未动。`experience-r2-storage.spec.mjs --grep 'R2 storage management columns'` 1 passed，断言四个主标题与其余折叠计数。 |
| 1C | `b1a1ba853e3add59e6619a2c8f80a1db675fc6f8` | `PlatformIntegration.vue` 主表单移除“保存时携带当前 revision”，以现有业务名称显示编辑目标，映射键/revision进入“技术标识”折叠；高级JSON、芯片绑定与校验保留。`native-platform-integration.spec.ts` 定向3 passed（1440），PUT 捕获 `expected_revision:7`、`expected_catalog_revision:4` 与原映射/绑定。 |
| 1D | `e469764bc75abdfa16cfd3f3025bd60f319ea2f9` | `TrainingEnvironments.vue` 安装确认 SHA256 变为单行可横向滚动全值技术字段（title完整），64位有效才显示复制按钮，“未提供”兜底；剪贴板复制完整值。模型名、节点/资格/确认及原安装请求/回执保留。`native-training-environments.spec.ts` 定向1 passed（1440/390，复制后clipboard=`asset.sha256`，安装回执/body保持）；证据 `batch1`。 |
| 2 | 无产品修改/无空提交 | 仅重跑既有有数据隔离用例并索引：annotation `annotorious-workbench.spec.mjs` 1440真实框工作台1 passed、`material-workflows.spec.mjs` 队列返回/选择恢复1 passed；AI审核 `native-ai-review-partial.spec.mjs` 1 passed；ZIP `native-zip-advanced.spec.mjs --grep 'ZIP label pager'` 1 passed（isolated server+Chrome，多宽确认及125/150映射图）；evaluation `training-evaluation-diagnostics.spec.mjs` 2 passed；外发 `native-external-publish.spec.ts` 2 passed；节点/导入 `native-service-nodes.spec.ts`+`storage-import.spec.ts` 2 passed。证据 `artifacts/test-runs/20261221-five-batches/batch2-evidence/`。**分类与缺口**：行1已实拍真实框与返回队列为两套夹具、未合并成同一张图；行2三栏部分成功已实拍，拒绝/丢回执未本轮复跑；行3确认窗普通多视口已实拍、映射有真125/150，确认窗未另拍真缩放；行4真实GT/FP/FN与困难样本队列有自动化断言，独立Test/Val区分和关回报告未本轮补拍；行5已实拍远端核对/对话框与背景保持；行6节点编辑危险确认及存储导入全回执仅自动化断言，映射实拍来自批1。以上未宣称108挂载点全部实拍。 |
| 3 | `64b596c6c43b198be38c42068e7c911fdbbd3442` | 仅 `MC_PERFORMANCE_DIAGNOSTICS=1` opt-in：`material_ingestion_service.py` 包住真实 start 同步受理 `v19.confirmed.start_accept`；`app.py` 包住确认后 FIFO等待/重检/实际 `_v50_end_image_batch`提交 `v19.confirmed.fifo_wait|fifo_recheck|import_write`，FIFO窗口带 `polls/jobs_enumerated/job_reads/sleeps`。`training-ingestion-read-baseline.spec.mjs` 用现有300图ZIP改为带data.yaml/300 GT框以走真实“一键使用原始标签→正样本fire→确认用途并导入”（实际按钮/原start），读采样只由真实 `ANNOTATION_PARSE`阶段阈值20/55/85%驱动。最终本地已提交代码一次烟测 **1 passed (1.2m)**，`batch3-final` JSON：start受理窗口55.042ms/HTTP trace59.982ms/status200；确认前merge100.316/verify95.534/scan67.653/to_selecting320.535ms；FIFO wait11.06ms(recheck13.023ms, 1 poll/1 enumerated job/1 read)、与业务GET交集3；actual import_write662.903ms，7个GET响应重叠（unique business2：training-devices、algorithms；另有4认证会话单独计）；300图、300 annotated、300框全部提交，failed/skipped0，终态DONE；读动作相对确认 create331ms/algorithms3073ms/tasks3553ms；84次API sample全部2xx/0 failed/0 pending。**限制**：进程内 v19 线程没有独立 Worker 生命周期，未测量SQLite锁等待/队列内部分段；单轮小样本不下P95/SLO；hosted 最终SHA未查。 |
| 4 | `66f02cbded2b8f483378a4177e8ded256db81196` | 唯一 app.py 拆分：只将 GET `/api/training_options` 实现移入 `RuntimeCatalogService.training_options`，显式扩展 `RuntimeCatalogDependencies` 并在既有 `_runtime_catalog_service` wiring 注入；`runtime_catalog_api.py` 新增单一路由工厂并在原注册位置 include；`app.training_options(project_id=None, algorithm_id=None)` 改为薄委托。响应、认证/参数/OpenAPI保留；指定算法分支观测仍2次目录读取。新增 `tests/api/test_runtime_catalog_training_options_ownership.py` 2 passed（唯一有效GET、OpenAPI仅get、委托参数、2 reads）。改前既有分支4 passed；改后现有 contracts 21 passed + `tests/unit/test_training_create_payload.py` 11 passed；`py_compile`通过。 |
| 5 | `57936cdc92b9698f78020017b5e479e15c600ff2` | 只加 `tests/api/test_v53_provider_compatibility_diagnostic.py`（6 tests）和既有 provider 边界测试复跑，无生产/数据库行为修改。四文件合计 **55 passed**。**已证实产品缺陷**：`_v53_core_revisions`/`_v53_build_core_snapshot` 的 algorithm revision通过 algorithms 仓储工厂是 provider-aware（selected PG无DSN会拒）；material通过 `app.material_store→open_material_repository` provider-aware；但 annotation 用 `AnnotationRepository(project_dir(...))` 直接构造 SQLite，绕过 `open_annotation_repository`/admission/provider，selected-PG注入material provider时仍返回SQLite annotation revision/summary（diagnostic tests记录，不改v53）。这只影响v53兼容读快照真值，不改变 authority_cutover/preflight 的准入结论；本轮未修，不得把v53当cutover安全证明。**证据**：selected PG无DSN/admission/unavailable provider对U1/U2/U3真实拒绝且无SQLite回退（本地仅provider boundary与U3 material模拟不可用连接，不宣称真实PG）；D2旧SHA hosted U1/U2/U3仅作历史索引、未重跑；无锁等待重复证据/无新hosted、无20k/30k/200k/生产/恢复演习，**结论保持 CUTOVER_NOT_READY**。 |

- 变更文件：第1批 [ConversionHistory.vue](/D:/lab/p2b2-backend/frontend/src/views/ConversionHistory.vue)、[StorageRescan.vue](/D:/lab/p2b2-backend/frontend/src/app/StorageRescan.vue)、[PlatformIntegration.vue](/D:/lab/p2b2-backend/frontend/src/app/PlatformIntegration.vue)、[TrainingEnvironments.vue](/D:/lab/p2b2-backend/frontend/src/app/TrainingEnvironments.vue)及对应 spec；第3批 [app.py](/D:/lab/p2b2-backend/app.py)、[material_ingestion_service.py](/D:/lab/p2b2-backend/platform_core/material_ingestion_service.py)、baseline spec；第4批 [runtime_catalog_service.py](/D:/lab/p2b2-backend/platform_core/runtime_catalog_service.py)、[runtime_catalog_api.py](/D:/lab/p2b2-backend/platform_core/runtime_catalog_api.py)、[app.py](/D:/lab/p2b2-backend/app.py)、新增 ownership test；第5批新增 v53 diagnostic test。VERSION `42.24.592`、四保护文档未改，未 force/reset/rebase。
- 尚欠：最终准确SHA CI 单查（推送后记录 `CI_PENDING`）；独立目视 `VISUAL_NOT_VERIFIED`；生产/真实PG/硬件/真实训练 `NOT_VERIFIED`；第2批分类中的缺口为「证据还缺」，v53 annotation绕过为「已证实产品缺陷（另单修复）」，真实PG unavailable确认、大负载与正式切换属于「需要独立授权」。

## 2026-12-21 · 四项 UX 整改 A→D（LOCALLY_VERIFIED / CI_PENDING / VISUAL_NOT_VERIFIED）

- 基线 `c87b80f988a67e59ae655adc793e174c41996229`。独立提交：A `12c977b9aa8980f1c7f46ce7d4bb41f9366bb290`（素材审计入口、智能审计证据工作区与旧版待核验呈现）；B `e853c5fcc7b70ffecf8b3be13f9c1e3070387189`（存储源弹窗重开与底栏）；C `2172a2812e2bb316c4b60195a65365cad9f74fd2`（AI 辅助配置横向溢出与高级区）；D `6761bc4fa92ffb7d8c86e4c40c390f4df72cafa8`（迁移中心状态/动作）；现有 FRS 列表补入既有 zoom/storage spec：`e2621838788e37373487577001efabe0d513a48e`。后续文档提交为其后一条。
- **A**：素材库“质量与完整性审计”先开轻量弹窗，两个入口固定说明；“重复与异常素材”用 `legacyUrl(...,'material-integrity')` 进入旧版同项目弹窗，浏览器返回恢复筛选/页码/列表模式/勾选；“智能分析”仍走 `quality-centre?tab=audit` 并保留 back、returnTo、项目身份。取消/Esc/X 回焦“更多操作”；打开/关闭/选择阶段无审计、清理、删除、GT 或其他 POST（返回后原有 `annotation-selections/summary` 选择恢复请求不在入口阶段）。SmartAudit 先显示分析状态→当前范围→预览/创建，模型参数在结果态默认收起，技术字段进技术详情；复用 MaterialPreview 显示 GT/预测框，复核动作在 1440（review top730.5/bottom863.5，在 900 内）及真实 150% 右侧/单列工作区内可达；旧版完整性窄窗口“待核验”局部 `white-space:nowrap`、计划摘要单列，其它治理逻辑不变。证据：`artifacts/test-runs/20261220-ux-followup/A-smart-*`、`A-entry-tenth`、`A-final1`、`A-legacy-preview-second`。
- **B**：存储源弹窗 `@opened`+`nextTick` 只重置当前表单的最近 `.el-dialog__body`；失败路径按点击前阅读位置恢复。125% first 434.4→reopen 0、edit first92.8→reopen0；150% first514→reopen0、edit first172.7→reopen0；失败保存前后 scrollTop 在125%均为92.8、在150%均为172.7，名称/AccessKey/Secret 仍在，原503语义仍显示“保存配置结果未知…”。取消/保存移至共用 footer，启用复选框文案单行。证据：`artifacts/test-runs/20261220-ux-followup/B-storage-zoom-final2`、`final-B`、`B-storage-regression`。
- **C**：实测根因是 `.ai-configuration` 的默认 grid auto 列被表格 min-content（提示词表 1036px+面板36px=1072px）撑宽，进而两个 panel 与根页溢出。修前 html scrollWidth 125%=1322(inner1024, +298)/150%=1320(inner853,+467)，开窗后不变；修为 `minmax(0,1fr)` 单列 + `.ai-prompt min-width:0`，开窗前/后 html=1024/853/1440 不溢出，表格在自己的 tabindex=0 可访问横向 scroller 内滚动（125: 719/882、719/1036；150:553/882、553/1036）。新增模型首屏保留名称/提供商/模型ID/服务地址/Base URL/API Key/状态；默认提示词、变量、提供商低频说明移入既有高级设置；原默认值与提交字段经隔离路由核对一致，模板编辑/预览/保存仍可用。证据：`C-probe*`（修前）、`final-C2` 与 `C-ai-third`/geometry。
- **D**：迁移目标状态移到首屏按钮下、统计卡前；未读/读失败/明确未配置时“检查迁移目标”主操作，开始迁移禁用并同屏显示对应原因（明确未配置为“迁移目标未配置，可先扫描历史数据。”）。`start()`/`resume()` 同用 `config.configured===true` 守卫，禁用时迁移创建 POST=0；已配置仍走原 confirm 与 `{project_ids:[]}` 请求体。UNREADABLE→无法读取、READY→可读取、NO_OWNER→无归属数据、未知原值不换行；无批次结果计数“未读取”、缺值“—”、服务端 0 仍显示0；已识别异常短中文，raw 在行级 details。150% inner853×480、dpr1.5：target top241.7/reason280.4–299.9/cards top326.6，三按钮 top177–213 均在首屏，html scrollWidth853。已有任务报告下载可用，未配置时继续/重试禁用。证据：`final-D`（3 passed）、`test-results/vue-catalog/migration-center-*/migration-center-unconfigured-150pct-geometry.json`。
- 验证：`npm run build --prefix frontend` 通过（最终源码）；A `smart-material-audit` 全套 8 passed(21.9s)、`experience-r2-material` 3 passed(32.1s)、旧版窄窗预览用例1 passed、真缩放A 150%包含于 `A-final1` 3 passed；B 全套3 passed(24.2s)；C 3 passed(22.8s)；D 3 passed(15.7s)。仅受影响定向真 Chrome，未做生产/现场；独立目视为 `VISUAL_NOT_VERIFIED`（本会话没有图像输入）。
- 尚未核实：准确最终 SHA 的 push 后单次 CI（见最终回执）、Codex 独立视觉签审、生产/硬件。VERSION `42.24.592`、四份保护文档、后端/数据库/业务安全 Owner 未改。

## 2026-12-20 · 素材库返修：网格统一操作行与 150% 采图取证（LOCALLY_VERIFIED / CI_PENDING）

- 接续起点 `b1283f9bd5b9690a49c7421f7c5f65f3be1af32f`。提交：`0dfe80139`（素材卡按卡片宽度统一操作行，12 张混合状态/5 列/多行及标准/紧凑、侧栏开合回归）、`ca551d0e0`（仅修 150% 素材详情取证路径，记录四时点位置并重置背景滚动）。
- 网格：去掉按状态文本长度触发的换行；`.material-card` 建立 inline-size container，220px 以下统一把状态与框数排成两行，320px 以下统一把操作组放到状态行下方，同宽卡片始终同一排列。`vue-material-filter-visual.spec.mjs` 原高度差断言保留且未放宽；12 卡标准 1440×900 保持 5 列，各模式高度差 0px，状态/框数无裁切，标注/更多可达。
- 150% 定位：`page-ready` scrollY=0，`card.hover()` 后已自动滚到 155.33px；第一个要求的检查点“打开弹窗”已带该背景滚动，后续切换素材信息/展开技术详情/滚动到复制按钮均保持 155.33px，DOM 标题/底栏稳定在视口内（dialog 38.40–441.59；footer 380.26–440.93），但 150% 下 PNG 相对视口下移（overlay 自 78px 才开始、底部裁切）。真实原因是 Playwright 取证路径在非零背景滚动下的 150% 截图偏移，不是产品布局。仅重置背景到 0 并直接滚动 `.el-dialog__body` 后，四个时点 window/document/visualViewport 均 0，正文 scrollTop 仍 0→243.33→402.67→687.33；新 150% PNG 完整显示“删除该素材／关闭／标注”，已用像素审计与 Windows OCR（zh-Hans-CN）打开核对。
- 本地验证：`npm run build --prefix frontend` 通过；受影响真实 Chrome 用例 `final-grid` 1 passed (20.5s)、`final-material` 2 passed (18.0s)、`final-zoom` 2 passed (10.8s)；`git diff --check`/node syntax 通过。新证据在 `artifacts/test-runs/20261220-material-followup-evidence/`；旧 150% 图仍在旧目录未被覆盖。
- 尚未核实：最终精确 SHA 托管 CI（push 后只查一次）及独立 Codex 目视；后端、数据库、ZIP、10k、R1/R3、训练曲线、VERSION `42.24.592` 与四份保护文件未改。

## 2026-12-20 · R1–R4 定点返修（LOCALLY_VERIFIED / CI_PENDING）

- 基线 `fb9fecb559133eebce10d952a8e198c6a7fd7e9a`。本批实现提交：`599b0d843`（训练报告：来源拆分、报告滚动容器、真实 Canvas 取证）、`6e194438d`（素材卡状态/框数完整与详情单滚动容器）、`67cfaf98f`（AI 第三步同值摘要去重与计数/标签语义）、`1b848e8e6`（真实 Chrome 125%/150% 报告与素材详情测试）、`1fa24e530`（既有 FRS 分片显式加入 R1/R2/R3 根 spec，无新 Job）。
- R1：顶层“记录父版本 ID / 记录基础版本 ID”只在真实值时出现；嵌套“训练基座版本 ID”不再与版本字段混写。不同 fixture 值分别保留，复制值正确，报告跳转只取原顶层 ID；仅顶层、均无分别显示对应缺失语义，不留空卡。
- R2：素材卡状态、框数和操作组本地换行，完整业务文案和“0 框”不裁切，长文件名侧栏开合均保留操作；详情侧栏不再作为第二滚动者，仅对话框正文滚动。
- R3：普通 step3 已核对同值底栏只留“已核对 N 张”，摘要不再重复“已选素材/已核对素材”；step3 标签数量只由可展开“已选标签（N）”承载；v61 最终回执计数优先，旧 frozen.count 标明“原冻结基线数量”，明确追加数量保留。pending/异常保留原计数与核对入口，计数不一致仍拒绝确认。
- R4：报告概况截图先等真实 ECharts canvas 可见且稀疏取样的非透明像素可用于绘制断言。本批未跟踪证据在 `artifacts/test-runs/20261220-r1-r4-ui/`（36 张 PNG、33 个不同画面，含 manifest 与几何 JSON；旧 29 图原样留存）。本会话无图片输入，未独立目视新图，视觉待 Codex 复验。
- 本地验证：`npm run build --prefix frontend` 通过（构建时 HEAD `fb9fecb559...`，工作区含最终前端源码；后续提交只改测试/CI/文档）。根浏览器 4 spec `5 passed (33.0s)`；真实 Chrome `--grep 'R2 (AI create|training report|material detail)'` 6 tests `6 passed (22.2s)`；`git diff --check` 通过。
- 尚未核实：准确最终 SHA 的托管 CI（push 后只查一次，见最终回执）；独立视觉签核、生产/现场/真实硬件。后端 API、Task/GT/发布/存储 Owner、VERSION `42.24.592` 与四份保护文件未改。

## 2026-12-20 · 收尾追加：OS supervisor 测试竞态、D2 对账清单、E 可审PNG

- `tests/unit/test_os_supervisor_phase1.py::test_real_nonroot_socket_and_kernel_peer_credentials` 仅改测试装配：测试线程直接调用真实 `SupervisorService.bind(test_only_unprivileged=True)`，bind成功返回（Unix socket 已 listen/chmod）后用 `threading.Event` 通知主线程；随后同一真实 `service.serve` accept/dispatch/cleanup，仅以实例 no-op 防止二次bind。启动异常原对象保留并输出类型/原因，10s ready超时输出原错误/线程状态/路径存在；无固定sleep、无连接异常吞、无skip/权限放宽/生产Supervisor改动。原health、受保护启动拒绝、错UID拒绝、socket清理断言全留。
- D2 逐用例对账清单见 [D2_PG_RECONCILIATION_CHECKLIST_20261220.md](</D:/lab/p2b2-backend/docs/architecture/D2_PG_RECONCILIATION_CHECKLIST_20261220.md>)：既有真实 PG16 JUnit/Job、双端对账断言、单端合同、跳过规模及不可证场景逐项区分；没有新增大规模/生产切换。
- E 本地当前构建可审PNG在未跟踪 `artifacts/test-runs/20261220-e-ui/`：训练溯源完整/仅顶层关系/均无三张1440×900；AI同值已核对1440×900与pending lost-receipt1280×720；素材长名侧栏开/合与技术详情1440×900；真Chrome125%/150% AI代表组合1280×720。逐图SHA256/入口/视口/状态/构建SHA见同目录 `manifest`。独立目视仍 `VISUAL_NOT_VERIFIED`。

## 2026-12-20 · 收尾轮：C 小样本、B 真退出恢复、10k 脚本预检、E 三分支

- **C 小样本（本地）**：`tests/browser/training-ingestion-read-baseline.spec.mjs` 升 v4，原 idle/普通图片/server-ZIP 保留，新增真实浏览器 multipart ZIP：正常 parts/complete、同一 upload/job/task 身份、真实 storage Worker MERGE/VERIFY/SCAN/timing artifact、原经典工作区 ZIP 弹窗 `serverStatus=selecting`，零自动 start/素材/GT；旧性能栏改名“核验按钮可见且可点击”。本地 4 场景 `1 passed (51s)`，报告记录业务 GET 认证头布尔值、阶段/会话/粗 Worker 生命周期重叠分开；无重叠不伪造。10k 托管双 Job 结果见最终 CI，不以本地小样本当生产 SLO。
- **B 恢复（本地）**：同一 v19 任务，真实 `task_worker.py --roles storage --once` 进程发射 `v19.finalize.merge_begin` 后强退；原分片仍在、result/timings 未发布、Web GET 不回退；租约到期后新 Worker 同一 task/job 以 attempt=2 成功 selecting。只增可选诊断 artifact，不改 TaskRuntime/Scheduler/核心。定向 API/恢复/源码 guard 见本轮验证日志。
- **10k 脚本预检**：`tools/accept_zip_processing_10k.py` 与 uvicorn 共用隔离 `MC_TRAIN_DATA_DIR` 启动真实 `task_worker.py --roles storage`，默认 10000 保持；新增 `--images/--preflight`。本地 20 张 preflight 通过真实 complete→Worker→selecting、artifact 身份一致、Web+Worker 均记录可控收尾退出/日志。脚本在 workflow `push.paths`，提交即触发一组既有 hosted 10k（不手动重派）。
- **D2**：本轮读取既有工作流定义，真实 PostgreSQL Job/JUnit 逐项覆盖与对账证据按最终 CI artifact 收口；不切生产 SQLite/PG Provider/Picker/U5。
- **E**：训练溯源三分支修正：完整 lineage；仅可信顶层父/基版本关系（保留复制/报告跳转，只称“未记录详细训练溯源”）；两者均无（称“未记录版本关系或详细血缘”）。真 Chrome 既有报告规格扩三分支并出三张 1440×900 截图；AI 已验证摘要去重与 pending 双计数断言、真实 Chrome 2 passed。125/150/侧栏组合与视觉独立签审仍按最终证据报告。

## 2026-12-20 · D/E：导入 Provider 准入委托与三处 UI 展示修正（本地验证；最终 CI 待查）

- **A/B 已 CI_PASS**：A `61de03859`；B 最终 `5836eb5a5`（24/24）；B 产品 `cdd4563fa`，仅确认前 v19 multipart finalize 迁入既有 durable Worker，正式 FIFO/start/GT 未迁。
- **D1**：`1e96329b2` 将 `platform_core/storage/import_tasks.py` 的 storage source / material scan / confirmed material+annotation 直接 SQLite构造改走既有 `open_*` 准入，默认 SQLite不变、不切正式 Provider/Picker/U5；`2f28e6251` 仅适配 Remote Material Import 静态 guard；最终 `2f28e6251` 24/24 success。D2 真实隔离 PG 对账/U1-U3完整证据仍未做，`CUTOVER_NOT_READY`。
- **E 最小展示修正（本次）**：AiAnnotationCreate 同值且 `confirmationReady&&!pending` 时创建摘要不再重复“已核对素材”，否则仍分别显示；ReadOnlyFacts 只在真实有值且原 truncate 字段上显示复制；NativeTrainingReport 无 lineage facts 时不留空 trace-card，改为身份区下一条真实缺失说明；MaterialLibrary 来源按已知后端枚举显示中文、未知明确“未识别的来源类型(原值)”，数据集仅有目录可信且不同于ID的name才使用，否则显示识别信息，原始 source_type/dataset ID保留技术详情。未改菜单/权限/入口/字段/门槛/执行语义。
- **本地验证**：`frontend` `npm run build`（vue-tsc+vite两类构建+offline校验）通过；root真实Chrome `experience-r2-ai-create`、`experience-r2-training-report`、`experience-r2-material` 3 passed。**本批新增边界态（数字不一致/待核验、无血缘、长名、多缩放）截图/独立目视仍 VISUAL_NOT_VERIFIED；未做全量视口。**
- **C**：尚未触发任何新 hosted 10k/新增浏览器 multipart finalize 读取重叠；旧基线不能替代。

## 2026-12-20 · B：v19 浏览器 multipart ZIP 确认前 finalize 迁入既有 durable Worker

- **A 收尾/基线**：A 最终准确 SHA `61de0385975b985d3cb59a94dadc2efffb0a7588` 单次查询匹配24条全部 completed/success（Frontend `50518018400`、ZIP Durable `50518018433`）；工作区、远端、PR #18 Open Draft、VERSION `42.24.592` 与四保护哈希均已核对。上一段“pending”是查询前快照。训练弹窗产品源码未在本批修改。
- **实际归属（矩阵详见 [V19_MULTIPART_WORKER_FINALIZE_20261220.md](</D:/lab/p2b2-backend/docs/architecture/V19_MULTIPART_WORKER_FINALIZE_20261220.md>)）**：普通图片对照与单请求ZIP未迁；新受理、默认本地浏览器 v19 multipart `complete` 在原事务 hook 持久 `finalize_execution_owner=worker` + 稳定 `v19-finalize-<sha256(project\\0upload)[:32]>` TaskRecord（原 `TaskKind.MATERIAL_IMPORT`/`storage.import`）→ 独立 Worker 执行 MERGE→VERIFY→SCAN →原 v19 selecting/等待确认，不写正式素材/GT。旧无 marker identity、正式 `start` FIFO、server-ZIP 对照保持原合同；没有新增类型/Owner/队列/schema。
- **代码**：新增 `platform_core/v19_import_runtime.py` 为唯一 v19 状态/扫描/执行体；`app.py` 原35个同名函数全部改显式 project-root scope 的薄委托（不是复制实现）；`v19_complete/cancel/recover/list` 仅作新/旧归属分派；`StorageImportHandler` 的 `v19_multipart_finalize` 分支由真实 Worker 调同一 runtime并通过 `context.assert_current_execution` fence 注入；fence 不被业务失败捕获、不落failed/selecting。`TaskRepository/Scheduler/Agent/Supervisor` 未改。
- **本地真实验证**：`test_v19_multipart_background_finalize.py` **6 passed**（含真实 `task_worker.py --roles storage --once` 子进程 worker_id/PID/attempt=1、complete快202+replay仅1 task、GET只读不回退Web、cancel/坏ZIP/fence/旧恢复）；`test_v19_multipart_controls.py`+`test_zip_processing_p1.py` **21 passed**；`test_v19_import_fifo.py`+`test_v19_import_failure_rollback.py`+`test_v19_job_atomic_persistence.py`+`test_server_zip_import_worker.py` **22 passed**；`test_zip_class_samples_v19.py` **10 passed/1 skipped**。
- **浏览器/缺口**：`zip-import-material-flow.spec.mjs` **1 passed**（隔离 normal HTTP + 真Worker + raw/deflate/annotated YOLO/corrupt/unsupported，最终4动作/GT/原素材）；其余四 ZIP specs 首轮42 passed/3 failed（runtime漏 `yaml` 导入+progress helper旧名，已修并复跑3条通过），需最终完整复跑/CI；多文件夹+有效签名+COCO/VOC 各自“complete→Worker”合体专测未单独执行 `NOT_VERIFIED`，不冒称全部ZIP离Web或生产SLO已解。最终新SHA的 hosted CI 待一次查询。

## 2026-12-19 · 训练弹窗设备探测与配置解耦（hosted gate PASSED；本地/最终 CI pending）

- **门槛实际结果**：实际核对 `ZIP Import Durable Runtime` run `50501060021` / `real-chrome-refresh` job `155824295784`：`completed/success`，旧 Chrome 46项通过；929a 的 artifact `17315455565`（JSON 102,139 B）证实 SPA 预检通过（`/app`200、真实JS 1,131,557B）、CPU `2.5.0+cpu`/ultralytics8.4.127 可用、63/63读200；upload actual owner写交集3个唯一GET（2×`/api/auth/session` + `/api/projects`）、ZIP actual `import_write`交集1个唯一GET（`/api/v12/projects/{p}/algorithms` 业务列表，非会话）；300候选/导入/索引/素材均300，failed/duplicate0，终态SUCCEEDED attempt2。旧21fb失败保留作历史；**不再以失败/粗窗口判门槛**。
- **产品修改只限训练弹窗**：source `54c151a63f7aa8581db1305f25bc242e05b8e4bf`（产品）与 `56984db32821695014e3bfd9c77e4c7808d706c1`（hosted基线新增“config可操作严格早于设备读取完成”验收断言）。`TrainingCreate.vue::load()` 仍 await 算法详情/PT基座/base-resolution/training_options/benchmark/草稿恢复与loadSource，只把设备GET拆出并行；设备有独立 `idle/loading/ready/failed/unavailable` 状态、真实options/available、only GET同址重试、request/epoch+abort迟到保护；失败仅资源区展示，设备等/失败时设备选择禁用，设备响应不清draft/priority/selectionRef/独立Test。统一 `finalActionBlocker/assertFinalActionReady` 在 inspect、submit入口和 verifySession后调用，继续使用原 `validateTrainingDevice`（scheduler_owned目标原语义允许即使设备pending）；提交前不靠禁用按钮。未改API/超时/缓存/探测/调度/训练准入/数据安全。
- **本地验证**：`npm run build --prefix frontend`通过；`native-training.spec.ts` 新 `device-gated/retry/unavailable/draft/stale-algorithm/stale-project/scheduler` **7 passed(21.4s)**；原 `ordinary`+`sel01b`（含独立Test/任务回执）**2 passed(18.3s)**。device-gated中未完成设备时priority50→37可编辑，点击核验/Enter均finalConfirm不出现、POST0；释放原响应后真实CPU option可用、37保留、最终POST1且payload priority37/device cpu；retry/unavailable后续重试只发device GET不重load、保留改的43/44，最终POST1；draft/stale/scheduler亦通过。
- **四时点对照（SUMMARY 54c151a63；本地 Windows Chrome）**：Before（04fcac7 local）idle/upload/zip config≈2441/2448/2396ms，device完成≈2440/2448/2396ms，submit同值；hosted929before壳341/324/377、config2131/2053/2116、device2130/2054/2117、submit2131/2054/2117。After（54c local）壳255/251/242、**配置可操作494/536/494**、**设备真实读取完成2933/2851/2801**、**提交可核验494/536/494**ms；`decoupledConfigBeforeDeviceRead=true`、`deviceRuntimeOk=true`、63/63设备读取等API200。上传真实owner overlap2、ZIP import_write2（粗worker lifetime21不用）。这仅是隔离小样本，不是生产SLO。
- **e33a 最终 CI 两个失败与只改测试的收尾（source `561ce525ee4499c7fd7f1b741eeda99f8aa7df82`）**：e33a单次查询25个匹配run=23 success+2 failure。ZIP run50507366600 real-chrome-refresh失败真实证据：新验收全true、ZIP真实import_write交集1，但upload owner overlap0；根因是基线迟到启动读页面（旧耦合慢设备顺带重叠），不是owner写入/产品丢失；已改为上传点击同刻并行启动独立读测量，无延迟/无放宽/只真实窗口（本地重跑upload owner overlap5、ZIP2、config506/538/487ms<<device2912/2818/2772ms）。Frontend run50507366596的browser-navigation(2)失败是现有mother-model真实链在设备仍loading时点击核验，新守卫按预期阻断；已在该文件两处原核验前等待真实`data-device-state=ready`，不改业务断言。产品实现仍54c151a63，VERSION/保护未动。新增测试修复push后需新SHA单次CI；e33a `CI_FAIL`绝不写CI_PASS。
- **5214 hosted After 实际通过与最后测试收尾**：source `5214f539cd9bb7dd5df65f452e2c2c2a3438a159` 的 `ZIP Import Durable Runtime` run `50511474182` success，artifact `17319655882`（JSON 103,198 B）三场景全acceptance true、63/63API200、device真实CPU成功。**hosted After四时点**（壳 / 配置可操作 / 设备完成 / 提交可核验，idle-upload-zip，ms）：`280/298/299` / `532/542/544` / `1489/1456/1470` / `532/542/544`；Before929a为壳`341/324/377`、config/submit`2131/2054/2116`、device`2130/2054/2117`。upload真实owner窗口151.152/22.522ms、overlap5（2×auth/session + `/api/projects`、`/api/system/version`、业务算法列表）；ZIP六`zip.import_write`窗口14.696/14.867/11.698/10.316/10.239/10.227ms、真实overlap1=业务`GET /api/v12/projects/{p}/algorithms`（非会话）；scan/work lifetime2907/896ms，candidates/importable/selected/imported/indexed和素材回读均300，duplicate/failed0、SUCCEEDED。该SHA仅Frontend真实母模型链失败：日志显示ready元素确实存在但step3 `v-show`隐藏，故改等 `data-device-state`属性（source `1740f61672e2b17d4c79e54093168f5de1d8551c`，只测试）；1740查询23匹配=22 success+Frontend in_progress且因只改未列zip path的测试而不触发ZIP。下一步提交含既有基线文件的验证触发commit，再对最终准确SHA单次查询；不可外推5214或1740结果。
- **894 最终验证与ZIP相位稳健调度（仅测试）**：894单次查询24匹配=22 success、1 failure（ZIP run50515384567 real-chrome-refresh job155868584575）+1 in_progress Frontend。日志/artifact17320977069确认产品验收全true、upload真实owner overlap1，但ZIP `import_write=0`（真实写窗仍存在、300成功）；是解耦后较短的algorithms读刚好在首写窗开始前43ms结束的相位抖动（5214 pass）。ZIP三动作改为**真实create读第一**（其原真实device GET约1.2–1.5s自然覆盖实际import_write）→algorithms→tasks；不延迟/伪造请求、不改窗口/门槛/三动作/三场景/300。本地重跑**1 passed50.6s**：动作`create/algorithms/tasks`时延607/424/320ms，upload owner overlap11、ZIP import_write1、overlapValidity双true、全acceptance true、config/device/提交时点为513/603/607对2932/2997/2758ms。最终新提交push后需新准确SHA单次CI；894不写CI_PASS。
- **状态/接续**：产品实现/窄回归 `LOCALLY_VERIFIED`；929a hosted gate通过；5214 hosted After四时点+真实重叠+300成员已实际观测；最后测试收尾与ZIP时序修正后最终准确SHA仍有新CI/日志验证待完成。PR #18 Open Draft、VERSION `42.24.592`、四份保护文档未改；`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`，`FIELD_ACCEPTANCE=BLOCKED / 独立授权`；生产/A800/双4070/真实清理/真实训练/硬件继续独立授权且本批未执行。

## 2026-12-19 · 21fb hosted 复核失败与证据链修正（门槛未过，未改训练弹窗）

- **实际核对（覆盖上一节的待定状态）**：`ZIP Import Durable Runtime` run `50495159298` 最终 completed **failure**，`real-chrome-refresh` job `155806207292` 在旧 Chrome 46 passed、frontend SPA build/校验、固定 CPU torch+ultralytics import 验证都成功之后，在新基线步骤以 `INVALID_OVERLAP: zip.import_write` 失败。`Frontend Runtime Stabilization` run `50495159458` completed **success**。Codex 的“49 success,3 in progress,0 failed”是未完成时快照，不能替代实际结果。
- **原始失败 artifact**：下载 `17312349867`（子项 JSON 101,862 B，baselineSha21fb）：`preflight.ok=true`（/app/200、440B、真实入口JS `/app/assets/index-BLfsv2L_.js` 200/1,131,557B、browser mounted）；CPU `2.5.0+cpu`/ultralytics8.4.127 实际 ok/cpuAvailable=true；63/63读取200；upload owner write 3个GET有效；**只有 ZIP import_write=0**（粗 lifetime 4不代表写入）。300张、work scan5455/work1173ms；6个真实写窗约`54425.54–54876.48`，但“等 window_start 后再 newContext→newPage→路由”至`...54896`才发出首个 GET，6窗已全过。其余真实阶段/等待未互通；不是产品问题或 Worker 未执行。
- **仅证据链修正 source commit `04fcac7a32ebc15c9131c8785e017eac1914878f`**：删除了失败的 wait/window_start helper与未用子开关，保持 upload 请求开始即读；ZIP 改为启动 work Worker 同时立即打开同一三页（`measureScenario` 与 `workWorker.promise` 并行），不再等首窗后冷启动页面；仍300张、原真实 Worker/解压/入库、原门槛和身份/时序条件。无训练弹窗/接口/超时/缓存/调度/探测产品代码改动，未开始第2–4节产品修改。修后本地 source04f 跑 `training-ingestion-read-baseline.spec.mjs` **1 passed 48.5s**：63/63 API200；upload owner write 200.770/73.651ms、overlap1，ZIP import_write 6窗39.093/38.746/39.819/37.947/42.070/41.734ms、overlap1；粗 lifetime21不用。`pytest`相关3文件53 passed,1 skipped。
- **接续/边界**：[实际 hosted 复核与修正报告](</D:/lab/p2b2-backend/docs/architecture/FIRST_BATCH_UPLOAD_TRAINING_BASELINE_20261219.md>) 第8节。门槛未通过，不能做训练弹窗解耦；须以最终新 SHA hosted 的 `ZIP Import Durable Runtime` 实际成功且 JSON 真实 `zip.import_write` overlap>0 为准。`HOSTED_PENDING`，`SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / CI_PENDING`，`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`，`FIELD_ACCEPTANCE=BLOCKED / 独立授权`；生产/SLO/真实硬件/训练仍不验证。
- **触发遗漏接续（`30070f02b`）**：对 `4cf810b94` 的最终准确 SHA 单次查询（100条中24条匹配：23 success、1 Frontend in_progress）里**没有 ZIP Import Durable Runtime run**，因为既有 push.paths 不包含新基线 spec/opt-in 采集文件；不能把无 run 当通过。已只扩既有 workflow `push.paths` 补入基线 spec、seed helper、performance_diagnostics、training_devices、runtime_catalog_service、scheduler、task_worker（import_tasks 原已在）。提交 `30070f02bd44e67c524f0302dceed9ff2fb2beb9` 将触发旧46+新基线（仍待该最终 SHA 单次查询）。未新增 workflow/job，未改门槛或产品。

## 2026-12-19 · 托管并发基线补验（D1 SPA修复、D2真实阶段窗口；LOCALLY_VERIFIED / HOSTED_PENDING）

- **接续点**：开工 `a928ec01ee2ee8019464f37544020c0ae935b174`；源代码提交 `a43fcc3a8df6f71ddb881009a87b09a9bdb2f201`（D1 入口构建/CDP预检/失败落盘 + D2 对齐窗口/阶段/首屏时点）与 `9f834da6d5913b5a146e943f6c6339c8e5eb4783`（移除上传端 window_start 等待以免页面启动错过真实写窗；ZIP 保留真实 import_write 开始信号）。本段与 [既有功能保留台账](</D:/lab/p2b2-backend/docs/architecture/EXISTING_FEATURE_PRESERVATION.md>) 及 [托管补验报告](</D:/lab/p2b2-backend/docs/architecture/FIRST_BATCH_UPLOAD_TRAINING_BASELINE_20261219.md>) 随最终证据提交；VERSION 42.24.592 未改、四份保护未跟踪哈希原值、E 旧版菜单诊断/100ms 阈值未动、无新 workflow/新业务 Owner。
- **D1 · 已证实的 SPA 构建阻断**：`ZIP Import Durable Runtime` run `50488150934`/job `155784666952` 的旧 Chrome 46 passed 后，新基线三页空白 `requests=0`（30/30/45s timeout）且上传素材 15s timeout、artifact JSON 不存在。根因是 `real-chrome-refresh` 只有根 `npm ci`、无 frontend 依赖/SPA build，而 `/app` 挂载 gitignore 的 `static/vue-app/`。只在既有 job 加 `npm ci --prefix frontend`、`npm run build --prefix frontend`（套件既有离线 verify 保留）与 index/actual local JS 存在断言；同 job 固定安装 `torch==2.5.0+cpu`/`torchvision==0.20.0+cpu`/`ultralytics==8.4.127` 并用隔离 config+OMP/MKL=2验证 import；无权重/系统配置/新 workflow。基线 spec 在独立服务后先做健康+/app/ HTTP/HTML 入口/本地JS/真实浏览器 `.application-shell`+真实 API 预检，入口缺失直接 `SPA_PREFLIGHT_FAILED` 不等三页；外层 catch/finally 必写并 attach JSON（含 preflight/failure/已采样动作）、原异常继续 throw；上传 artifact 缩窄为 `training-ingestion-read-*/training-ingestion-baseline.json`, `test-failed-*.png`, `trace.zip`。本地临时移走本地构建复现 `/app/` HTTP500、立即失败并落3041B JSON+preflight截图+自动截图+trace，finally恢复未提交；正常本地预检 /app/200、JS 200 1,131,557B、mounted+session/projects、无page/console错。
- **D2 · 真阶段窗口**：[performance_diagnostics.py](</D:/lab/p2b2-backend/platform_core/performance_diagnostics.py>) opt-in 新增 `window(name, identity)` / `mark`（epoch wall_ms + process perf_counter_ns + duration_ms + completed + 固定安全 identity；关闭 no-op），可选 `MC_PERFORMANCE_WINDOW_START_SIGNAL=1` 写无内容 window_start。`upload.owner.write` 在 `_storage_source_fence` 内包住真实 `_v50_end_image_batch(save=True)`（Material+Annotation Owner commit，不含传输/解码）；ZIP `_server_zip` 在真实 resolve/extract/publish/scan 调用包 `zip.resolve/extract/publish/scan`，`_index_confirmed` 每批真正 materials+annotations upsert 包 `zip.import_write`；opt-in windows 写 import-timings schema3。`task_worker` 入口 mark，Scheduler claim 前后 opt-in mark（不改 claim 行为）得到 processEntered/claimBegin/claimed；两份独立 worker attempt1/2、task/attempt identity；扫描→确认等待由 scan worker exit→confirmation.confirmed_at 派生；分开保存 upload_http_window、upload_owner_write_window、zip_worker_lifetime、zip_import_phase_windows，旧粗窗口标 notBusinessEvidence 不用于 validity。SQLite lock wait/queue 无证据字段保持 null/UNKNOWN。
- **本地最终 source SHA 9f834da6 单轮（LOCALLY_VERIFIED_SMALL / HOSTED_PENDING，非 CI/生产SLO）**：本地 `pytest` 53 passed,1 skipped；基线 spec 1 passed 48.7s；缺SPA负例1 failed且证据留存。三组全新同构项目、OMP/MKL=2、Chrome/Node；actionable algorithms/tasks/create：idle 412/279/2390、upload 444/284/2464、zip 402/285/2399 ms。device total 1952.264/2016.493/1989.707 ms，probe.subprocess1949.572/2014.229/1987.836占99.862/99.888/99.906%，env_locate0.499/0.361/0.420、parse0.032/0.044/0.030、transform0.019/0.027/0.019、probe_total1949.665/2014.351/1987.920。本地 device ok+cpuAvailable=true (torch2.12.1+cpu/ultralytics8.4.127)；hosted固定2.5.0+cpu未运行。创建壳可见252/250/227ms，非提交配置可操作2390/2464/2399ms，设备读取完成2391/2464/2400ms，提交可核验2390/2464/2399ms；当前实际 UI 在 ready 前无表单，配置/提交≈设备完成同 tick，未假设loading/failure就绪。
- **真实重叠/身份（仅用业务阶段判定）**：上传2个真实 HTTP POST（64+16成员成功80失败0，receipts SUCCEEDED，素材total80）→upload_http_window duration1327/464ms（server total1314.653/456.935、SQL233.104/102.185、response bytes63676/16060、请求ID+upload_request_id+project绑定），`upload_owner_write_window`2个196.218/94.170ms（同两批ID）；HTTP读交集21、actual Owner写交集**1个唯一GET**（create/training-devices）；coarse HTTP handler旧估21仅notBusinessEvidence。ZIP 300张/6批实际Worker：scan/extract/publish/scan窗口18.108/13199.573/3.709/9275.882ms；work spawn→entry729.302、claim53.034、lifetime2817，scan对应762.623/52.837/23976，awaiting_confirmation605ms；`zip.import_write`6个39.508/35.592/39.552/41.020/41.589/49.411ms，读交集**3个唯一GET**（algorithms auth-session, tasks auth-session, tasks endpoint），实按 work真实 import_write window_start后开读；coarse worker lifetime10不用；扫描/等待/启动/claim阶段读交集0。candidate/importable/selected/imported/indexed均300、duplicate/failed0、终态SUCCEEDED attempt2、素材读回300。
- **状态/下一步**：`D1=IMPLEMENTED + locally reproduced missing SPA; D2=LOCALLY_VERIFIED_SMALL`，两者 `HOSTED_PENDING`；最终准确SHA CI单次查询后再据实更新，不能以旧run替代。`SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / CI_PENDING`；`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`；`FIELD_ACCEPTANCE=BLOCKED / 独立授权`；生产性能/SLO `NOT_VERIFIED`；A硬件`HARDWARE_PENDING`。本地无效样本（upload等首次window_start导致owner overlap0）记 INVALID_OVERLAP，已修正为即时采样后有效，不以无效样本作结论；hosted若再缺SPA/device依赖必须保存原失败并标DEVICE_RUNTIME_UNAVAILABLE或入口原因，不作通过。

## 2026-12-19 · 旧版菜单 CI 诊断与上传/训练并发第二阶段（E 诊断、D 本地小样本；CI_PENDING）

- **接续点**：复核基线 `7bff2aae1b804c8c6fa415c3d5e78dd21eeb427a`（PR #18 Open Draft，VERSION `42.24.592`，四份保护未跟踪哈希原值）。E 诊断提交 `47dc42115ffd1d3d150d99fe25372157a4193c7b`（只增加 `tests/browser/row-action-menu.spec.mjs` 的原断言前时序/失败 trace 留存）；D 诊断与 hosted 基线入口提交 `ec3f852e3d7c218d2935844f0a63e8a925a9ad47`。本段与 [既有功能保留台账](</D:/lab/p2b2-backend/docs/architecture/EXISTING_FEATURE_PRESERVATION.md>) 及 [第二阶段性能基线报告](</D:/lab/p2b2-backend/docs/architecture/FIRST_BATCH_UPLOAD_TRAINING_BASELINE_20261219.md>) 随后作为证据提交；未改 VERSION/受保护文档，无新分支/force/reset/rebase/stash/新 workflow。
- **E · 已知红灯的原始证据**：失败 `Frontend Runtime Stabilization` run `50478769309` / job `155756129337` (`browser-navigation (3)`, attempt1, head `7bff2aae`) 仍是 147/148 过、仅 row-action-menu 1920×1080 首个视口测到 `117.79999999998836 ms > 100 ms`。下载并解析原 shard-3 Playwright artifact（artifact id `17306578051`）后，失败视口由首轮 iterator、trace 与 `after-1920.png` 确认；原用例只在成功循环后 attach，故原失败样本的 click→挂载、两次 rAF、布局、字体阻塞、长任务明细均 `UNKNOWN`；screenshot 步骤在测量后等待字体约0.897 ms，不能算入117.8 ms。`7f..7bff` 对旧版 `row-action-menu.js`/`algorithm-list-runtime.js`/原用例无变更；单安装早返回、只有一个 `static/main.mjs` 调用，无重复绑定或不必要布局证据。**不判 runner 抖动或产品回归；未改菜单运行时，待定位/偶发。**
- **E · 补采样边界**：原断言前每视口 console + `menu-performance-<width>` attachment，finally 才停止并附 `chrome-performance`；仍首个实际打开，**不加热身/不改100 ms、四视口、字体/尺寸、焦点、请求断言**。本地同命令单用例 `1 passed`，四档 19.8/24.5/25.8/20.9 ms；click同步返回（含首次 open 创建/append/popover/position）3.4/1.4/1.5/2.0 ms，MutationObserver 上界 3.6/1.5/1.6/2.1 ms，第一 rAF 3.8/7.3/8.2/2.9 ms，第二 rAF 即总时长，间隔16.0/17.2/17.5/17.9 ms；layout 0.545/0.234/0.230/0.254、style1.278/0.624/0.634/1.143、Task9.779/6.758/7.527/10.598 ms；支持 longtask 且0；字体前后 loaded。以上只属本地此次复跑，**没有触发同SHA单job重跑**。
- **D · 固定分段计时**：`runtime_catalog_service.training_devices` 的 measure `training.devices.environment_locate` / `training.devices.probe_total`；`training_devices.probe_training_devices` 的 `training.devices.probe.subprocess`（真实 `subprocess.run`）/`training.devices.probe.parse`；`discover_training_devices` 的 `training.devices.result_transform`。仅在现有 `MC_PERFORMANCE_DIAGNOSTICS=1` 下激活，禁用 no-op，不改 JSON/路径/状态/探测实现，不记录路径/命令行/输入/秘密；新增 API 性能测试通过，包含固定阶段与不泄露 argv/路径断言。测试：`python -m pytest -q tests/api/test_platform_performance_diagnostics.py tests/unit/test_training_resource_contract.py` → **44 passed,1 skipped**（新增后）；一个额外跨文件 Windows 主机既有 4 worker 限制失败与改动无关，不作为证据。
- **D · hosted 入口**：只在既有 `.github/workflows/zip-import-durable-runtime.yml` `real-chrome-refresh` job 追加 `tests/browser/training-ingestion-read-baseline.spec.mjs` 与 `training-ingestion-read-baseline-<SHA>` artifact（没有新 workflow/手动 dispatch）。新增基线 spec 使用真实 Uppy + `POST /api/projects/{p}/images` 的隔离 Uvicorn，及既有 `TaskRepository` + 新 helper `tools/seed_server_zip_baseline_fixture.py` 的 `StorageImportHandler` 真实 server-ZIP fixture、两个独立 `task_worker.py --roles storage --once` 进程；不是第二套任务入口，不用 v19 线程 Worker冒充独立进程，不伪造 RUNNING。源提交 `ec3f852e...` 上的隔离本地实测见下；本地原始 JSON（53,804 bytes，ignored）为 `test-results/training-ingestion-read-ba-7e906-d-real-ZIP-Worker-execution/training-ingestion-baseline.json`。
- **D · 本地单轮原值（`LOCALLY_VERIFIED_SMALL / HOSTED_PENDING`，不是 CI/生产/SLO）**：每个场景全新同构项目（1 算法、0素材、0任务）与 fresh browser context；Chrome159.0.8154.108/Node24.22.3/win32x64/16 CPU。三场景 actionable（algorithms / tasks / create）：idle 1128/287/2561 ms，image-upload 464/307/2564 ms，zip-worker 437/279/2588 ms。读取 API 63/63 为200，0 requestfailed，0 pending/取消/超时。**空闲** training_devices server total1963.355ms：env locate0.442、**subprocess1960.642 (99.86%)**、parse0.030、transform0.020、probe_total1960.725；**上传** total1914.775：0.703/**1912.487 (99.88%)**/0.032/0.021/1912.575；**ZIP** total1953.182：0.366/**1951.372 (99.91%)**/0.030/0.018/1951.455。`TrainingCreate.load` 在 `ready=true` 前 `await Promise.all([...loadTrainingDevices...])`，create可操作时间约75–77%落在设备请求上；子进程内部 torch/ultralytics/CUDA 细节仍 UNKNOWN。
- **D · 真实工作与重叠（非等待伪装）**：上传80张128×96 JPEG经Uppy真实 multipart，两批64+16均200、回执SUCCEEDED、failed=0、material_total=80（素材库total80），server total1295.302+385.367ms，SQL execute230.079+68.653，响应字节63676+16060；读取与server处理窗口重叠**21个GET**(5/5/11)。ZIP 300张32×24真实server-ZIP，首Worker exit0扫描/提取（extract_duration13994.08、publish16.15、scan_duration10451.2、resolve17.61、phase_total24479.04ms）→确认300→第二独立Worker exit0真实导入窗口2526ms、终态SUCCEEDED/attempt2/progress100、scan candidates/importable/selected300、imported/indexed300、failed/duplicates0、素材读回total300；读取与第二Worker进程真实起止窗口重叠**21个GET**(5/5/11)。上传POST传输/服务器ACK内部更细分、队列锁等待、Linux GitHub runner与重复轮次尚UNKNOWN/NOT_VERIFIED。**结论：慢在大头是训练Python真实子进程等待；创建首屏确实等设备；单轮小样本没有一致证据显示真实上传/ZIP令同组读变慢，不能外推生产/SLO。** 不改缓存/超时/设备探测/调度/加载顺序/SLO。
- **状态与下一步**：`E=OBSERVED_SINGLE_FAILURE / NOT_STABLE / NO_MENU_FIX`；`D=LOCALLY_VERIFIED_SMALL / HOSTED_PENDING`；`SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / CI_PENDING`（集中推送后只查最终准确SHA CI 一次）；`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`；`FIELD_ACCEPTANCE=BLOCKED / 独立授权`；生产性能/SLO `NOT_VERIFIED`；A 真实 SDK/BM1688 `HARDWARE_PENDING`。本轮聚焦真实隔离 host 证据；CI结果只来自最终push SHA，不复用旧SHA。

## 2026-12-19 · 版本训练副本回执终态返修（C；LOCALLY_VERIFIED / CI_PENDING）

- **接续点**：复核基线 `7f571144b80696c4f463d7ae203a3ec1661ac3d3`；分支 `feature/external-algorithm-publishing`，PR #18 Open Draft，VERSION `42.24.592`。本批仅有 C 收据终态修复独立源码/测试提交 `14ef6b9705681821642a30e5cb599e4086138eae`，本段与 [既有功能保留台账](</D:/lab/p2b2-backend/docs/architecture/EXISTING_FEATURE_PRESERVATION.md>) 随后作为证据提交；四份受保护未跟踪文档哈希保持原值，无新分支/force/reset/rebase/stash。
- **先 RED 后 GREEN（真实隔离 Owner，不替换目录/数据库/落盘）**：未修基线新增/改写用例 **9 failed**（1 个首次终态被覆盖用例、3 个空 `work/bundle`/零字节文件/`work/.bundle-reclaim` 用例、5 个旧 pending 收据身份被重绑用例）。C1/C2 修复后，`python -m pytest -q tests/unit/test_training_workspace_lifecycle.py` → **57 passed, 1 skipped, 0 failed**（原 Windows/Linux 专属 skip 不变）。**C3** 修改后 `frontend/tests/native-version-workspace-cleanup.spec.ts` → **9 passed**，`npm run build --prefix frontend` 通过。
- **C1 · 存在性三态证据**：`training_workspace_lifecycle.py` 的 `_presence_of` / `_workspace_presence` 仅在既有 `_paths` 下逐路径 `lstat()`：`FileNotFoundError→absent`，其他 `OSError`/非目录/重解析点→`unknown`，明确区分存在与未知；`inspect` 返回 `workspace_presence:{status:absent|present|unknown, paths:{'work/bundle':..., 'work/.bundle-reclaim':...}, blockers:[...]}`，并保留原 `_tree_bytes` 字节统计、锁顺序和数据保护。探测异常/不安全路径保持 `UNSAFE_PATH`、eligibility=false、`workspace_presence.status=unknown`，不能以零字节或默认0推定不存在。**修复前**匹配终态收据在空目录/零字节文件/reclaim 目录仍返回 `known_result=deleted`；**修复后** `known_result=null`，`workspace_presence.status=present`，再次 POST 返回 409 且收据逐字节不变。`training_recovery_api.py::version_workspace_preview` 只在 project/algorithm/unique version/task/attempt/snapshot 匹配且 Owner 两路径均为 `absent` 时公开 `deleted/already_clean`；非终态收据可按身份显示，终态不得由 `workspace.status` 或 HTTP200 代替确证。
- **C2 · 原收据只按原身份结算**：`training_workspace_lifecycle.py` 不再用当前 attempt/snapshot 填补或覆盖旧收据。**修复前**首次真实删除收据（`status=deleted, attempt=1, snapshot_id=A, actor=first-operator, deleted_logical_bytes=203, candidate_logical_bytes=203, finished_at=…`）在第二次同范围 POST 后被改写为 `already_clean/0/actor=second-operator`；**修复后**第二次 POST 响应仍可为兼容的 `workspace.status=already_clean`，但落盘收据原字节不变、版本 GET 仍读回首次 `deleted` 的 actor/时间/逻辑量与候选值。同身份 `pending/retryable` 仅在两路径已确认不存在时转为 `deleted`（保留原 actor/started 与身份，只补终态/逻辑量），缺 scope/错 task/旧 attempt/错 snapshot/非整数候选保留原文件并返回 `CLEANUP_RECEIPT_UNVERIFIED` 409，不报新成功；真正首次无旧收据且两路径不存在的 no-op 才登记当前 `already_clean`（逻辑删除量0），并正常公开权威 GET 终态。旧恢复/中断重试仍按原身份走原锁；不迁移历史记录。探针/I/O 异常用例保持 unknown、不报成功。
- **C3 · 前端只吃权威 GET 终态**：[version-workspace-cleanup-journal.ts](</D:/lab/p2b2-backend/frontend/src/api/version-workspace-cleanup-journal.ts>) 移除通用嵌套 `workspace.status` 作为终态的回退；`ModelVersionDetails.vue` 不再因 POST 响应或 `workspace.status` 核销待核意图，始终继续对同账号/项目/算法/版本/task/attempt/snapshot 的 GET。只有 GET `known_result.status ∈ {deleted, already_clean}` 且身份匹配才清除 journal；嵌套状态终态但无权威收据、GET 失败、身份漂移或未知均保持“待核对”、确认按钮禁用。原有跨关闭/重启/刷新/切版本/其他作用域隔离、单 POST 守卫及确定 4xx 清除行为保留。Chrome 新增「嵌套 `workspace.status=already_clean/deleted` 但 `known_result=null` → 仍待核对 → 同范围权威 known_result → 解除」用例，全程 POST 仅 1 次；原 8 条与新增共 9 passed。
- **边界**：未改 API 路径/写授权、A/B、性能基线、`performance_diagnostics.py`、缓存/超时/设备探测、任务安全核心、生产或 VERSION；未本地全仓/重压/真实清理/生产/硬件。`SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / CI_PENDING`（仅推送后单次精确 SHA 查询）；`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`（本批只有浏览器自动化未独立人工目视）；`FIELD_ACCEPTANCE=BLOCKED / 独立授权`；A 真实 SDK/BM1688 仍 `HARDWARE_PENDING`；D 性能采样缺口仍 `NOT_VERIFIED`。

## 2026-12-19 · 第一批独立验收返修 A–C（LOCALLY_VERIFIED / CI_PENDING）

- **接续点**：分支 `feature/external-algorithm-publishing`；PR #18 Open Draft；VERSION `42.24.592`；复核基线 `961b585758bab67d23515277abea73406c6b7b5b`。本轮独立源码提交：A `0d7e69dc3491945964520165e1526b4c847a65de`（芯片矩阵合法 SDK token 夹具）、B `e9b150627bbc3592fab97b3c81f5e828fc0b672c`（公共池显式转入快照）、C `ffcba8dfa414eef97a319c1006cdcce2b925e7a2`（清理未知回执跨关闭/刷新持久待核）。本段与 [既有功能保留台账](</D:/lab/p2b2-backend/docs/architecture/EXISTING_FEATURE_PRESERVATION.md>) 随后作为证据提交；四份受保护未跟踪文档哈希保持原值，VERSION 未改，无新增分支/force/reset/rebase/stash。前次精确 SHA 34 条 CI 的 2 个失败均来自 Remote Conversion Runtime 的同一 control-plane；本批 A 修复其直接失败的矩阵夹具，最终 CI 仍以本次推送后的精确 SHA 为准。
- **A · 芯片能力矩阵（LOCALLY_VERIFIED；真实 SDK/BM1688 HARDWARE_PENDING）**：先复现 `tests/unit/test_dynamic_conversion_catalog.py::test_probe_keeps_declared_targets_but_not_cartesian_precision` 失败：错误夹具 `1.30.2-fixture` 被严格版本判定拒绝，`bm1684` 从 `supported_chips` 消失。仅将该用例参数化为合法的 `v1.30.2` 与 `v1.30.2-20260831`，保留原工具参数/BM1684 只 FP32、无 FP16、`unproved` 不进入能力矩阵、完整版本原值断言，增加 `assert facts["version"] == sdk_version`；`test_sophon_1302_version_token_compatibility_is_exact` 增加 `1.30.2-fixture` 拒绝参数。**未改生产源码**，`is_sophon_1302_compatible` 的严格正则、真实 SDK 版本记录、原数值门禁/ONNX 检查点/Worker 与断点续转合同保留。定向 `python -m pytest -q tests/unit/test_dynamic_conversion_catalog.py tests/unit/test_sophon_conversion.py tests/unit/test_sophon_supplemental.py` → **156 passed, 2 skipped, 0 failed**（2 skip 为原 `test_sophon_supplemental.py` 的 Linux SDK child scopes / `/proc` 平台专属用例，Windows 本地正常 skip）。
- **B · 公共池正常浏览 vs 素材库显式转入（LOCALLY_VERIFIED）**：修复独立 Chrome 已证实的普通 `/materials/negative-pool`（含 `back`）仍读 `materials.selection` 旧勾选进入 catalog/“素材库已选 2 张”的缺陷。`Materials.vue` 的 `material-negative` 现在核对真实登录 actor、当前明确选择（≤200、无 filteredAll）、目录 revision 并通过既有 summary 核对，随后 `material-selection.ts::startPoolTransfer` 以随机 32hex ID 写入独立的账号/项目键 `materials.selection:...:pool-transfer`；仅以 query `pool_transfer` 导航，保存失败停在素材库并保留选择提示，另一显式转入/素材选择更改替换并失效旧快照（旧 URL 不追加/不重解释成员）。`PublicNegativePool.vue` 无 `material_id`/`pool_transfer`（含普通菜单、深链、`back`/`returnTo`）始终直接浏览公共池，不读素材库勾选；只有匹配当前 actor/project/ID 且 ID 去重、≤200、revision 经服务器核对的快照才预填。两参数同时出现、无匹配/被取代/跨项目/跨账号/身份无效或 revision 冲突均拒绝转入、给原因并保留原选择，不降级到最近勾选；成功权威逐项读回后才精确移除已处理素材选择、清对应快照及 `pool_transfer` URL 参数、保留 `back/returnTo`，失败/取消保留原选择与未知 `operation_id` 合同。定向：`public-negative-pool.spec.ts` 整文件 **14 passed**；`negative-pool.spec.ts`+`training-picker.spec.ts` **5 passed**；最终构建后公共池直接相关 13 项 + 既有算法库 canonical `app-shell.spec.ts` **14 passed**；`npm run build --prefix frontend` 通过。B 仅改 frontend，原公共池 API/旧算法池/冻结 Train-only/GT 合同未改。
- **C · 版本清理未知回执跨关闭/刷新（LOCALLY_VERIFIED）**：新增 [version-workspace-cleanup-journal.ts](</D:/lab/p2b2-backend/frontend/src/api/version-workspace-cleanup-journal.ts>) 以 localStorage 完整作用域（actor/project/algorithm/version + task/attempt/snapshot）保存写意图，参照现有待核验记录模式。`ModelVersionDetails.vue` 在首次 POST 前验证真实 session actor 并保存；保存失败不 POST。关闭、卸载、切版本仅取消视图读，不删意图；重开/刷新/返回同版本读原意图后只 GET 原 URL。GET 项目/算法/版本不符或 pending 中 task/attempt/snapshot 身份漂移时提示“原预检已变化”、按钮禁用且不核销旧记录；其他账号/项目/版本的意图不读取/不泄露。只有同原身份 GET 终态（deleted/already_clean）、成功 POST 的权威终态或确定性 4xx 拒绝可清除；未知/GET失败/408/429/5xx 保持“待核对”、POST 始终仅 1 次。`Algorithms.vue` 仅将既有 `workspace.actorKey` 作为 prop 传入 version detail（避免跨层 store import）。既有 Owner 读回绑定收紧但清理范围/版本 guard/锁顺序未改：`training_workspace_lifecycle.py` 回执写入当前 attempt+snapshot（pending/deleted/权威 already_clean）；`training_recovery_api.py` 仅对已证明唯一版本的当前 task/attempt/snapshot 回执暴露 `known_result`，缺证/错任务/旧 attempt/错 snapshot/终态但 bundle 仍在均保持未知。定向：`frontend/tests/native-version-workspace-cleanup.spec.ts` **8 passed**（正常成功、未知 GET-only、关闭重开/刷新 POST=1、GET 身份漂移、其他作用域隔离、确定性拒绝、存储失败阻断、GET 失败保持待核）；`python -m pytest -q tests/unit/test_training_workspace_lifecycle.py` **47 passed, 1 skipped, 0 failed**（含新增 receipt 绑定/错任务旧 attempt/已清理身份回读）；最终 `npm run build --prefix frontend` 通过。
- **D 与状态边界**：本轮**未改** `platform_core/performance_diagnostics.py`、基线工具、缓存/超时/线程池/训练/调度/数据库 Schema；性能专项继续保留 [上传期间训练读取基线](</D:/lab/p2b2-backend/docs/architecture/FIRST_BATCH_UPLOAD_TRAINING_BASELINE_20261219.md>)，其真实浏览器上传/真实 ZIP Worker 并发、取消与数据库等待仍 **NOT_VERIFIED**。未本地运行全仓 pytest、全量 Playwright、压测、真实 SDK/硬件、真实清理/转换/训练/发布/生产；`SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / CI_PENDING`（推送后对最终精确 SHA 单次查询 CI），`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`（自动化 DOM/请求断言，无独立人工目视），`FIELD_ACCEPTANCE=BLOCKED / 独立授权`；A 真实 SDK/BM1688 `HARDWARE_PENDING`。

## 2026-12-19 · 旧问题清单第一批整改 A–D（LOCALLY_VERIFIED / CI_PENDING）

- **接续点**：分支 `feature/external-algorithm-publishing`；PR #18 Open Draft；VERSION `42.24.592`；开工基线 `88098adc631dc4e330dda06f0ca544d5441eb5cd`。本轮独立源码提交：A `d04a445389f2fd0339eb93fc73bc11138c13e235`（Sophon dated 版本门禁）、B `049d314ab5906ef57731ac9a9155f84e8b68fb6b`（公共负样本池正常入口）、C `3589dad7249e21ddd852791049a1d1265331dc80`（版本级训练副本清理）、D `5c286585ba0f4125dc5112d15b3949f41ebc4dcd`（上传期间读取诊断与基线）。本段、功能保护台账与 [上传期间训练读取基线](</D:/lab/p2b2-backend/docs/architecture/FIRST_BATCH_UPLOAD_TRAINING_BASELINE_20261219.md>) 随后独立证据提交；四份受保护未跟踪文档哈希保持原值，VERSION 未改，未新增分支/force/reset/rebase/stash。
- **A · Sophon 日期后缀（LOCALLY_VERIFIED；真实板端 HARDWARE_PENDING）**：`platform_core/sophon_runtime.py` 仅对已提取的完整版本 token 统一使用 `is_sophon_1302_compatible`（`v?1.30.2` 可带 `-YYYYMMDD`），`sophon_chip_capabilities`、`probe_sophon_toolchain`、`deployment_worker.verify_sophon_top_failure` 与 `build_sophon` 的两个版本门禁全部复用，保留原版本值、能力/参考/数值/split 的前置条件与“候选不发布”。`tests/unit/test_sophon_conversion.py` + `test_sophon_supplemental.py` 增加真实小型 subprocess SDK dated probe、版本接受/拒绝矩阵、每项 split 能力缺失/npz 失败不发布回归；定向 **124 passed, 2 skipped**（原 Linux-only skip）。真实 SDK/BM1688 未执行，`HARDWARE_PENDING`。
- **B · 公共负样本池正常入口（LOCALLY_VERIFIED）**：`PublicNegativePool.vue` 使用已应用/草稿分开的 `categoryIds:string[]` 多选与显式未分类互斥，GET 重复 `category_id`，移除/清空/换条件回 page1、旧响应不覆盖；应用按 ID 去重排序进入现有条件身份。入池页面复用 bulk `{ids,revision}` 或单张 `material_id` 预填，成功按原选择精确移除已处理、失败保留；`TrainingMaterials.vue` 项目池多选同一 `negative_category_ids` 到 list/revision/freeze，`Materials.vue` 与 `MaterialLibrary.vue` 正常入口只留公共池且移除并列算法池入口；旧算法池 API/历史算法草稿/回执恢复兼容保留，未迁移历史来源。定向：`npm run build --prefix frontend` 通过；`public-negative-pool.spec.ts` **7 passed**、`native-training.spec.ts` **18 passed**、`negative-pool.spec.ts`+`training-picker.spec.ts` **5 passed**；真实 SQLite/浏览器 `negative-pool-members.spec.mjs` 分组 **2+1 passed**；API `test_negative_pool_public_contract.py`+`test_selection_union_roles.py` **38 passed**。
- **C · 版本详情的训练副本清理（LOCALLY_VERIFIED）**：仅在同一 v62 `training_recovery_router` 增加 `GET/POST /api/v62/projects/{p}/training-tasks/algorithms/{a}/versions/{v}/workspace[/cleanup]`，原 task GET/POST 未动；真实 actor + 项目访问沿用原口径。GET 从算法目录精确解析版本/正式任务，核验项目/TRAINING 任务/终态、snapshot、已验证模型契约与 `verified_training_version_identity_readonly`，只有该任务是该版本唯一已验证产物才调原 Owner `inspect`；无可证绑定/共用版本/歧义/错版本返回具体 blocker、0 写。POST 仅接受 `confirm=release_training_workspace`、整数 attempt、snapshot_id，并把版本 ID 作为仅收紧的 `expected_version_id` 传入同一个 `TrainingWorkspaceLifecycle.cleanup`；最终仍走原锁顺序与 `verified_training_version_guard`，不改 TaskRepository/Scheduler/Worker/GT，只释放 Owner 安全判定的 `work/bundle`。`ModelVersionDetails.vue` 仅在 `dialogHost` 操作区加“清理训练副本”，按打开才 GET、预检不合格禁用、显式确认且防双击/在途误关，POST 后 GET 读回权威回执；结果未知只核对同版本同项目 GET，用户需手动“核对原范围结果”，不自动 POST。定向：`tests/unit/test_training_workspace_lifecycle.py` **45 passed, 1 skipped**（含新增成功清理+回读、跨版本 shared/imported 阻断、严格预期版本 guard 和并发失败语义）；新 `native-version-workspace-cleanup.spec.ts` **2 passed**（预览/无资格/防双击/回执、超时只 GET）；既有 `app-shell.spec.ts` canonical 算法库/版本详情 **1 passed**；`npm run build --prefix frontend` 通过。
- **D · 上传期间训练读取基线（STRUCTURAL_ONLY / NOT_VERIFIED）**：`platform_core/performance_diagnostics.py` 现有 opt-in 中间件补齐实际 `algorithm.detail`、`algorithm.benchmark_reuse`、`algorithm.pretrained_bases`、`algorithm.base_resolution`、`training.task_list`、`training.devices`、`upload.images`、`upload.zip` 固定低基数标签，并以无内容计数记录 `request_bytes`；不增新诊断系统、缓存、超时或线程池。`tools/benchmark_training_upload_reads.py` 为可复跑隔离工具，在 D 精确 SHA `5c286585...` 上三场景各 44 个 GET（11 接口 × 1 冷 + 3 暖，4 样本/接口，**不声称 p95**）；无上传/普通图片上传中/后台 ZIP 占用（真实 RUNNING lease 行，未启动真实解压执行器）三场景的无上传读取均 200，旧 Snapshot 冷 503 后 3 次 200；全 132 GET 中 129×200、3×503、0 次观察到超时。暖样本中最慢稳定接口为 `training_devices` 约 2.005–2.119 s（SQL/阶段 `null`），其余暖样本最大约 85 ms；上传 trace `request_bytes=1166`、`response_bytes=1153`、`sql_cumulative_ms=27.59`，总 9480.7 ms 中 9325.1 ms 是合成 gate，不可当业务耗时；owner 释放后 154.31 ms 单样本。无真实浏览器瀑布、真实并发 ZIP 执行、网络取消/超时、DB 锁/CPU/RSS 证据，均 `UNKNOWN/NOT_VERIFIED`，不得推断生产根因或 SLO。诊断定向 `tests/api/test_platform_performance_diagnostics.py` + `tests/unit/test_performance_diagnostics_hot_paths.py` **15 passed**。现有 10k acceptance 与 durable runtime workflow 的 push path 未被本批命中，未手动 dispatch/本地运行，待运行项与缺字段见基线报告。
- **验证边界与三维状态**：上述定向命令均基于本轮源码/独立夹具；未本地执行全仓 pytest、全量 Playwright、压测、20k/200k 规模、真实训练/生产/硬件。`SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / CI_PENDING`（推送后只对最终精确 SHA 查询 CI 一次）；`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`（本批无独立人工目视，C/B UI 仅自动化 DOM/请求断言）；`FIELD_ACCEPTANCE=BLOCKED / 独立授权`；A 真实板端 `HARDWARE_PENDING`；D 真实并发/生产 SLO `NOT_VERIFIED`。四份保护文档 SHA256 在本轮收尾已核对与开工一致。

## 2026-12-19 · R2 v61 冻结验收缺口整改（A–D；CI_PENDING）

- **接续点**：分支 `feature/external-algorithm-publishing`；PR #18 Open Draft；VERSION `42.24.592`；起点 `5fdf5a9dc21bb63fd143e0ebee08a92930cdab30`。本轮 A→D 独立源码提交：A `46bf7c6347277d29c5dee6bb98a2e9957263b1c6`、B `1dc662158ee2e085f39c9b337ba8c269b7c081b3`、C `04fa42c8b1bdf7cb574f102aa1222251b0b61d34`、D `d41ea6889b5212abfd24c1e8d5592ed7cd7a936e`；本轮源码 HEAD 为 `d41ea6889b5212abfd24c1e8d5592ed7cd7a936e`。本段、功能保护台账、manifest 与 7 张待核验/恢复截图随后成独立证据提交；四份受保护未跟踪文档哈希保持原值，VERSION 未改，未新增分支/force/reset/rebase/stash，未执行生产、真实训练或发布。
- **A · 素材目录兼容入口（LOCALLY_VERIFIED）**：`app.py` 的 `list_materials_v61` / `list_material_ids_v61` / `material_status_counts_v61` 及 `platform_core/material_catalog_service.py` 同名服务方法的直接调用默认值，从 FastAPI `Query(default=None)` 恢复为普通 `None`；HTTP Router 原 `Query` 声明保留。直接省略来源/标签不再把 Query 对象当数组，显式数组透传仍正确；`tests/api/test_material_reader_views.py` 增加 delegate 与兼容直调断言。
- **B · 可信旧 v60 冻结前端兼容（LOCALLY_VERIFIED）**：`ai-annotation-create.ts` 用严格键集合识别旧 `selection_ref + count + repository_revision` 形状，并收紧 v61 receipt 校验；`AiCreate.vue` 与 `useAiCreateMaterials.ts` 明确分流 v61 / v60。v60 ref + 排除项走原 summary/membership（传 `previous_ref`、`excluded_image_ids`）和原任务体（旧 `selection_ref` + 明确 `excluded_image_ids`），不因字段缺失被新 v61 校验拒绝；v61 仍走严格校验、by-request 回读及 edited 最终引用。跨项目/错账号 history、不可靠旧形状仍 fail-closed；新增 `native-ai-frozen-contract.spec.ts` 2 项真实行为断言。
- **C · 未知冻结结果持久恢复（LOCALLY_VERIFIED）**：新增 `frontend/src/api/ai-selection-journal.ts`，在 filtered（Materials 全选交接、AI 创建弹窗）与 edited 最终核对调用前持久化原 request_id、project/actor、expected revision/count 与选择/配置快照；保存失败不发送请求。确定 4xx 释放原意图；超时/网络丢失/5xx 等未知结果只按原 ID GET，不新建 POST；404/核验失败保留待核对。刷新/卸载后从本地记录恢复快照与“核对原冻结 / 放弃原冻结”入口，核验成功才清除记录并应用一次；旧回执在筛选、项目、账号或编辑代次变化后只该归属原请求、不覆盖新选择。3 项定向浏览器回归覆盖 filtered/edited/Materials 交接，含 GET 404→原 ID 命中、重复 POST=1、edited 旧代次不应用。
- **D · v61 任务消费以已发布最终 manifest 为准（LOCALLY_VERIFIED）**：v61 任务引用新增 `_v61_task_reference` / `_v61_task_receipt_owner`，按任务 purpose、项目、服务端 owner actor、version、request type、mode、repository revision、实际 count 与 `selection_members_sha256` 校验，且拒绝在最终引用上再传 `image_ids` / `excluded_image_ids` 二次加减；filtered 基线带排除项 409，必须先形成 edited 最终引用。旧 v60 选择引用及其动态加减排除语义原样保留；既有 task artifact 记录 selection 身份字段，重放同 request_id 校验 owner 且不经当前 revision 误拒。GET by-request 对错 actor 返回 404，聚焦 API/合同测试证明拒绝时不写任务、原任务引用不可变。
- **定向验证（最终源码）**：`npm run build --prefix frontend` 通过（Node 24、vue-tsc + Vite + offline verifier）；根后端组合 `test_material_response_performance...` + `test_material_reader_views.py` + `test_material_sample_kind_filters.py` + `test_ai_annotation_selection_v61.py` + `test_ai_review_workbench.py::...` **16 passed**；另 focused _annotation_task_runtime/preview/v61_ **18 passed**；Node source contract **5 passed**；前端定向 Chrome `native-ai-create`、`native-material-selection`、`native-ai-frozen-contract`、`native-ai-frozen-recovery` **8 passed**；隔离真实后端 Chromium `ai-positive-selection-v61`、`ai-create-versioned-receipt`、`experience-r2-material`、`experience-r2-ai-create` **5 passed**。未本地执行全仓 pytest、全量 Playwright、20k/200k 压测、真实训练/生产/硬件。
- **证据与三维状态**：新增 7 张 1280×720 恢复证据到 `docs/architecture/ui-evidence/vue-final/v61-{pending,recovered}-*.png`（原 233 张保留，共 240 张），逐张记录于 `manifest.md`；来源为最终 C 提交 `04fa42c8...` 的构建 SPA 与隔离 HTTP 夹具，只核对非空/尺寸/真实加载/DOM/业务断言，本会话未独立人工目视。`SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / CI_PENDING`（待推后对最终精确 SHA 只查询 CI 一次）；`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`；`FIELD_ACCEPTANCE=BLOCKED / 独立授权`。

## 2026-12-19 · R2 v61 正样本跨页冻结、追加与取消（上一轮；CI_PENDING）

- **接续点与授权**：分支 `feature/external-algorithm-publishing`；PR #18 Open Draft；VERSION `42.24.592`；上一轮基线 `f9be971771f999f039400bd4f0a2c54476b19cbb`。本轮按负责人独立书面指令授权新增版本化 v61 AI 素材冻结入口及前端接入：服务端/合同/API 测试提交 `d6cbbd8be75ed1ec39ee55a9f8c26c03bd2df9f7`，前端 v61 类型、状态/Owner 接入、交互与浏览器测试提交 `a7c7d1f1611abc55f48662881618c4a604d0a312`；新增约定 HEAD（源码）为 `a7c7d1f1611abc55f48662881618c4a604d0a312`，本段、10 张 v61 证据图与既有台账随后成独立证据提交。此次授权只覆盖新 v61 正样本 filtered/edited 正常入口；未扩大项目/账号权限、任务安全核心、生产/现场或共享训练/删除/GT 规则，旧 v60 合同及旧来源不可靠引用保护仍保留。
- **API/合同（LOCALLY_VERIFIED）**：`POST /api/v61/projects/{project_id}/annotation-selections` 与 `GET .../by-request/{request_id}` 注册在 `ai_annotation_api.py` 现有 AI 选择 Router 同组；`ai_annotation_contracts.py` 用严格 discriminated union 定义 `filtered`（filters 公开白名单：query/labels/annotation_state/sample_kind/storage_source_id/processing_status/annotated/source_batch_id/quality_status/created_from/created_to/dataset_id）和 `edited`（previous_ref、added、excluded），禁止混传/未知字段/内部 partial_labels 或 source_batch_image_ids。`MaterialCatalogService.material_filters_v61` 成为列表、IDs、annotation-counts 与冻结共用的唯一规范化入口；复用服务器 label catalog partial_labels 和既有 legacy ZIP imported_image_ids 解析，冻结扫描走 `MaterialRepository.iter_filtered_ids` cursor（500/页，200000 上限，禁止截断）。首次冻结做 expected revision 预检、逐页/发布前 `before_publish` 再校验，冲突返回 409 且不发布；空结果/超出/非法排除不发布。`freeze_selection` 的请求收到不可变清单实际成员/摘要；响应包含 request_id、project_id、selection_ref、count、repository_revision、state_counts、sha256、mode、filter、excluded_count/effective_count、version/request_type。`filtered` 的 selection_ref 是完整当前筛选基线（manifest 实际成员全量；明确初始排除以 excluded_count/sha/effective_count 绑定在 request_scope，供基线勾回），`edited` 的 selection_ref 是最终成员引用。
- **edited/幂等/安全（LOCALLY_VERIFIED）**：edited 只接受同一账号、项目且为原始 filtered v61 的 previous_ref（不接受 derived/旧 v60）；actual base 成员/摘要/计数先核验；revision 变化时重扫原规范化筛选用于核验，只确认原基线仍全部有效并保持原集合，绝不把新匹配素材自动纳入；额外 material 按既有 task input admission 校验（同项目存在、排除删除/缺源，不能塞跨项目或已退役）；拒绝 added∩base、excluded⊄base、同时 added/excluded、最终空集；服务端去重并保留上限（added 50000/excluded 10000/总数 200000）；最终 =（基线−排除）∪明确追加。request_scope 绑定 version=1、request_type=`ai_annotation_material_selection_v61`、mode、服务端 actor、原基线 ref/sha/revision、规范化 filters、request identity 与 added/excluded sha；edited derivation 记录 parent ref/sha、revision、增量摘要与计数，不加 `selection_purpose`，因此既有 AI v60 消费端仍可读。UUID4 request_id 成功重放返回同一 selection_ref/回执；同 ID 改 filters/增量/expected revision/actor/归属或用途返回 409；GET 只核对同 actor/project/v61 类型，其余 404。旧 v60 的 `AnnotationSelectionReq`、summary/membership 与既有 `annotation_state` 语义未改；回归证明旧 v60 annotated 超集仍含历史零框，v61 `sample_kind=positive` 精确排除历史零框/confirmed_empty/unannotated/其他项目，并逐项验证 query+labels+annotation_state+sample_kind+source/processing/quality/time/dataset、partial_labels 与 legacy ZIP。
- **v60 任务消费（LOCALLY_VERIFIED）**：现有 POST `/api/v60/projects/{project_id}/annotation-tasks` 仍唯一创建入口；传入 v61 最终引用时，服务端核对该引用 project、实际成员/计数/摘要和 observed repository revision（确认后 revision 变化返回 409 要求回核对，不按筛选条件自动重冻）；带初始 excluded_count 的 filtered 基线必须先生成 edited 最终引用，不能把完整基线误当最终范围。任务 request.json 记录 `selection_ref` 与 `selection_members_sha256` 并冻结 image_ids；同一 request_id 再次提交仍只受理一个任务；后续编辑新引用不改已受理任务/旧引用的成员集合。成功重放、旧引用不可变、失败路径不写任务均由 API 用例验证。
- **前端（LOCALLY_VERIFIED）**：`ai-annotation-create.ts` 增加 filtered/edited 请求与回执类型、UUID4 生成、字段/项目/请求/计数/摘要校验、by-request 读取，同时保留既有 v60 函数供既有合法入口（确认显式选择/非 AI 显式选择）继续使用。`Materials.vue` 的 material-ai 以实际规范化筛选（含正样本等全部公开条件）+ revision + 已取消的明确排除调用 filtered，成功校验 count/revision/excluded/effective 后把完整 v61 回执带进原背景弹窗；失败/未知保留原选择、筛选与返回路径。`useAiCreateMaterials.ts` 以基线回执、明确追加、基线排除三种原子状态为准：同页/翻页/换筛选保留；`load` 等 list+membership 齐备才更新页与当前页成员集，未知成员不反转勾选并防迟到响应；`setSelected` 单张往返；“选本页”“取消本页”一次计算净变化（超限整项拒绝）；只显示当前选择与服务端基线/最终回执分开的状态（已选、已排除、已冻结基线/已冻结）。新增请求代次冻结、当前筛选复核二次确认替换、无净增量复用基线，有增量在进入确认前以 UUID4 只发布一次 edited；只接受与当前项目/账号/基线/请求/代次匹配的回执，任何状态/配置变化立即取消确认与在途读取；网络未知只按原 request_id GET 核对，不自动发起新写。旧形状/不可靠 frozen 或跨项目/无身份历史 state 仍 fail-closed 要求返回素材库重进。
- **定向验证**：`npm run build --prefix frontend`（Node 24，vue-tsc + Vite + offline verifier）通过。`tests/api/test_ai_annotation_selection_v61.py`（含跨页 cursor、filter exactness、增量/恢复/去重/冲突/revision/旧引用/权限、最终 v60 task 消费、扫描中 revision 变化）与 `test_material_sample_kind_filters.py`、`test_material_library_filters_api.py`、`test_ai_review_workbench.py::test_ai_and_cleaning_migration_preserves_effective_http_contracts` 定向组合 **11 passed**。`frontend/tests/native-ai-create.spec.ts` + `native-material-selection.spec.ts` **3 passed**；更新后真实后端 Chrome `experience-r2-material.spec.mjs`、`ai-create-versioned-receipt.spec.mjs`、`experience-r2-ai-create.spec.mjs` + 新 `ai-positive-selection-v61.spec.mjs` **5 passed**（另一轮新 spec 单文件 **2 passed**）。新真实链路 49 张正式带框正样本跨两页（48+1）全选、排除、基线/追加/取消本页、翻页/筛选保留、回填被排除项、改变已核对范围产生不同 request/reference 并再次确认、最终 v60 任务仅一次受理；另有 AI 创建弹窗内 sample_kind=positive 冻结、替换确认取消/接受。未本地执行全仓 pytest/全量 Playwright/20k/200k 规模/真实训练/生产。
- **证据与三维状态**：新增 10 张 1280×720 真实 Chrome 截图（v61 正样本跨页初始冻结/逐张排除与恢复/取消本页/筛选后明确追加/改变前后最终确认摘要/弹窗内正样本冻结），原 223 张保留，共 **233 张**，逐张记录于 `docs/architecture/ui-evidence/vue-final/manifest.md`；截图全部来自隔离真实后端，无假接口。`SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / CI_PENDING`（等最终精确 SHA 的 CI 单次查询）；`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`（有真实截图与 DOM/请求断言，但未独立人工目视验收）；`FIELD_ACCEPTANCE=BLOCKED / 独立授权`。最终 HEAD 推送后只查询 CI 一次，运行中记 CI_PENDING；旧 1×1 复核图与既有等保保护材料仍为历史证据边界，不因本轮改变。

## 2026-12-19 · R2 CI 失败与复核图片收尾（上一轮；CI_PENDING）

- **接续点**：分支 `feature/external-algorithm-publishing`；PR #18 Open Draft；VERSION `42.24.592`；基线 `8bf635e2bd84a57bd907aeb12de8a10fe3503935`。本轮源码/测试提交：A `65a79e4a44435c1e0ba142a491d2bae2efa17788`（清洗 ACK 用例事件顺序，测试专属），B `66c70f8b937d9697edd408510920f8df276629ed`（SVG 图标点击误触发算法详情），C `81bdda03d636e101ece044d269f7e559baa907b4`（640×360 可读复核夹具，测试专属）；本轮最终 HEAD 为 `81bdda03d636e101ece044d269f7e559baa907b4`。本段、保护台账、manifest 及 3 张 `experience-r2-readable-review-*.png` 在其后的证据提交中；四份受保护未跟踪文档哈希保持原值，B 正样本冻结授权边界未改。
- **A · 清洗确认丢 ACK 两条失败（LOCALLY_VERIFIED，夹具抢跑）**：复现/诊断显示本地原测试可偶发通过，而 CI 在 `route.abort` 后立刻点击刷新；此时页面 catch/finally 内部仍可能处于 `refreshing=true`，单飞 `refresh()` 提前返回，并且独立 `/result` 读取早于真实确认落定。只改 [cleaning-real-worker-receipt.spec.mjs](</D:/lab/p2b2-backend/tests/browser/cleaning-real-worker-receipt.spec.mjs>) 两条用例：点击前注册精确 project/task `POST /confirm` 路由、计数并在 `route.fetch()` 后校验真实 `ok`、`deletion_plan_id`/`processed_ids`，`route.abort('failed')` 完成后 resolve 可等待信号（异常 reject 原错误）；信号后先由测试独立 `/result` 确认同一 task `done`，等待页面内部刷新 list/result 响应与该刷新结束，再实际点击“刷新任务”并等待其 list 响应；最终确认删除分支丢失 ACK 的最终确认仅 1 次（既有 `mutations` 序列 `[confirm,batch,confirm]` 保留），保留分支 `confirmPosts=1`（含刷新/原 reload）。页面成功清除待核验、显示真实 done，原素材/字节/删除回执/项目隔离断言保留；`grep 'ACK'` 2 passed。`NativeCleaning.vue` 未改，未发现需在授权范围内改 UI 的真实后端阻断。
- **B · 算法详情旧遮罩拦截分页（LOCALLY_VERIFIED，生产代码缺陷）**：[Algorithms.vue](</D:/lab/p2b2-backend/frontend/src/app/Algorithms.vue#L239>) 的 `activateAlgorithm` 用 `event.target instanceof HTMLElement` 判断点击目标；卡片“更多操作”是图标按钮，真正点击目标为 SVGElement，导致 target 视为 null、按钮排除守卫失效，触发 `choose(id)` 重新写回 `algorithm=<id>` 并重开算法详情。诊断时点：Footer 关闭后 URL 已清理、`.algorithm-detail-dialog` 的 `.el-overlay` 仍是 `is-closing`；点击更多后 URL 重建 `algorithm=...`、详情 `enter` 重现；修复后该点击保持列表路径、遮罩退场且无详情重现。改为 `instanceof Element` 后，测试补等 `.algorithm-detail-dialog` 与其 `.el-overlay` 隐藏（Footer 关闭与报告 Esc 后各一次）、URL 清除 `algorithm`、更多操作不重开旧层，并以 `getByLabel('第 2 页')` 点击实际分页、等 page=2 响应、确认 2 条/总计12/列表路由。`MC_VUE_ALGORITHM_STAGE=candidate` spec 1 passed；`experience-r2-algorithm.spec.mjs` 1 passed；`native-conversion-history.spec.ts --grep "algorithm library keeps conversion creation"` 1 passed。未使用全局 pointer-events/隐藏 overlay/force click。
- **C · 独立 Test 复核可读图片（LOCALLY_VERIFIED，测试与证据）**：[native-training-report.spec.ts](</D:/lab/p2b2-backend/frontend/tests/native-training-report.spec.ts#L11>) 现在用一份 fixture 定义生成 3 张 640×360 SVG、元数据与身份映射：frame.png（蓝底蓝圆角矩形+橙圆）、frame-b.png（暖底绿圆角块+红三角）、frame-c.png（紫底紫菱形+橙圆角块），颜色/形状/位置各异；`createHash('sha256')` 对实际 SVG 字节计算三份不同 SHA（`8d1622…` / `b1812f…` / `913ae4…`），同时写入预览 URL `expected_sha256`、`image_content_sha256`、`input_sha256` 回执及请求断言。`reviewImage()` 断言顶层弹窗 img 实际加载 `naturalWidth×naturalHeight=640×360`、渲染边界至少 240×135 CSS px、纵横比 16:9、位于复核图片区与 1280×720 视口内；断言可见框叠加=2 且其百分比几何与元数据像素 GT/预测框吻合（真实像素坐标落在对应形状上），GT/预测开关可操作并实际切换可见框数；同页下一张、跨页、回退、读取 503 保留当前、图片 503 失败、空/失败/持久回执与 confirmed 终态、取消切换及 `reviewPosts=0` 全保留并再通过。正常尺寸下现有预览容器/`EvaluationSamplePreview` 无需改动（只改测试与证据）。最终 `frontend/tests/native-training-report.spec.ts --grep "native report preserves"` 1 passed；旧 1×1 的 `experience-r2-final-review-*` 截图只作历史/流程与状态证据边界，不用于可读性。
- **定向验证与构建**：B 生产源码改后已 `npm run build --prefix frontend`（Node 24，vue-tsc + vite + offline verifier）通过；A/C 仅测试变更。未本地执行全量 pytest/全量 Playwright/重型回归；既有基线 50/50 CI 不属于本提交。三状态：`SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / CI_PENDING`（A/B/C 本轮有定向证据；正样本全量冻结仍待独立授权，不标记整个 R2 结项）；`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`（已加强可读夹具、加载尺寸/框线几何断言和实图，但本会话无图像输入，未人工目视）；`FIELD_ACCEPTANCE=BLOCKED / 独立授权`。最终精确 HEAD 推送后只查询 CI 一次，运行中记 CI_PENDING。

## 2026-12-18 · R2 最后一轮整改（P1 复核图/草稿 + P2 确认页，最新；CI_PENDING）

- **接续点**：分支 `feature/external-algorithm-publishing`；PR #18 Open Draft；VERSION `42.24.592`；基线 `6053180d8863c5952fd4063865d4a6677d1d967a`。本轮源码提交：P1 `e9120c1544929845760cb595a2372ec40fabcef5`（复核弹窗显示图片、原回执草稿保护、事件驱动焦点），P2 `46042766e1cee10cb6d77330fbb02bd6efc07bd0`（AI 确认页短内容贴合）；仅测试补强提交 `dd4e9188e052e5150685fa3be2e4dd80963ffc89`（GET 失败/持久回执 dirty 覆盖）；本轮最终 HEAD 为 `dd4e9188e052e5150685fa3be2e4dd80963ffc89`。本段、保护台账、manifest 与 11 张 `experience-r2-final-*.png` 在其后的证据提交中；四份受保护未跟踪文档哈希保持原值，B 事项保持上一轮失败关闭与未授权边界。
- **P1 · 独立 Test 复核弹窗显示当前图片（LOCALLY_VERIFIED）**：`NativeEvaluation` 的 `reviewTargetFor` 仅经原 `frozenUrl` 校验（项目/算法/版本/evaluation_id/image_id/内容 SHA）后，把 `previewUrl` 与原 `sample` 框级字段带入 `EvaluationSampleReview`；同页、跨页、返回均用同一 target key 重绑。复核弹窗用原 `EvaluationSamplePreview`（expanded、真实框叠加与框级诊断），桌面两列、`max-width:760px` 上下堆叠，标题/Footer 固定、正文内部滚动；图片请求仍携带已验证的 evaluation/image/SHA 查询。图片加载中显示状态；读取失败（503 样例）保留当前图、当前样本和导航错误，图片失败显示冻结图片缺失状态且表单仍可用；迟到读回由原 token/组件卸载取消。
- **P1 · 草稿与原回执（LOCALLY_VERIFIED）**：`EvaluationSampleReview` 将 baseline 仅来自初始空值或 `verify` 通过的服务端持久回执；空回执、读取失败不再改写 baseline/本地 observation/note 或 dirty。可编辑持久记录回读时保留本地输入，以服务端值作 baseline；confirmed 终态强制展示服务端结论并只读；保存返回不同结论时用实际持久值回填并保留提示。最终 `native-training-report` 场景实际填写“模型错误”+ 说明 → 核对原回执返回空 → ArrowRight 取消确认，仍原样本且草稿完整；接受后可切换；i2 有效回执回读保留本地“模型结果正确”+“保留的未保存输入”；i3 confirmed 隐藏编辑控件并展示服务端说明；`reviewPosts=0`。未改 POST 合同、冻结 Test/GT/训练范围/补数资格或原回执身份校验。
- **P1 · 焦点恢复（LOCALLY_VERIFIED）**：已移除 `closeReview` 的固定 1000ms 延时。复核 `@close` 只登记关闭身份，Element Plus `@closed`（关闭过渡完成）后清理 target 并在 `nextTick` 回原样本触发按钮；按钮不在（跨页）时回 `[data-review-list]` 列表。`TrainingIteration` viewer 的旧 1000ms 延时也改为关闭事件 + `@closed` 同一机制，避免延时抢焦。测试关闭后焦点分别回 `data-review-sample="i3"` 与困难样本当前触发按钮。
- **P2 · AI 确认页减少留白（LOCALLY_VERIFIED）**：`AiCreateDialog` 移除 dialog-mode 的 `max-height:none` 覆盖，外层 `align-self:center` + 视口约束 flex，body/root `flex:0 1 auto;min-height:0`；内容高度决定短弹窗高度，超出时由 inner `.create-scroll` 滚。1440×900 确认页实测 dialog 约 496.7px（之前 876px），footer 底与 dialog 底差 ≤8px 且 <视口；125%/150% 展开提示词后 scrollHeight>clientHeight 且 footer/dialog 在视口内；三步业务与 `Tab / Shift+Tab → Enter` 既有步进断言保持。
- **定向验证（最终源码）**：`npm run build --prefix frontend`（Node 24.22.3，vue-tsc + vite + offline verifier）通过。`frontend/tests/native-training-report.spec.ts tests/native-ai-create.spec.ts` 3 passed；加窄宽上下堆叠断言后 `native-training-report.spec.ts --grep "native report preserves"` 1 passed；再补复核 GET 503、持久回执 dirty 确认断言后同命令 1 passed。根测试 `experience-r2-ai-create.spec.mjs` 1 passed；`experience-r2-real-zoom.spec.mjs --grep "R2 AI create footer"` 2 passed（真实 Chrome 125%/150%）。未本地执行全量 pytest/全量 Playwright/真实同步/训练/转换/发布/硬件；既有基线 50/50 仅属于 `6053180d8`，不作为本轮结果。
- **证据与三维状态**：新增 11 张 `experience-r2-final-*.png`（复核 8、AI 确认页 3），旧 209 张保留，共 220 张；`manifest.md` 末段逐组记录源码 SHA、入口、夹具、视口/真实缩放、状态。`SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / CI_PENDING`（P1/P2 本轮通过；B 精确正样本冻结仍待独立授权，不据本轮标记整个 R2 结项）；`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`（自动化截图/几何/交互证据，未独立人工目视）；`FIELD_ACCEPTANCE=BLOCKED / 独立授权`。最终推送后只对精确 HEAD 查询 CI 一次，运行中记 CI_PENDING。

## 2026-12-18 · R2 独立验收收尾整改（A–E，最新；CI_PENDING）

- **接续点**：分支 `feature/external-algorithm-publishing`；PR #18 Open Draft；VERSION `42.24.592`；基线/上一提交链 `2e76d170d3b7596d98a75d35e0565f40318c5630`。本轮源码提交按问题独立形成：A `80bddf22785eef2e67e342cc8b75373650d1ed42`；B `c0de0ecf377a23aa4435dce1720301fa3828ef47`；C `db8a257e428897f97ae61897d2faa75e78426ad2`；D `e86777f6472be03d86fb17d9f4a00f8cef19e41c`；E `acfd66294478f875c65d00359dd09e170b1fd6ab`；本轮源码 HEAD 为 `acfd66294478f875c65d00359dd09e170b1fd6ab`。本段、保护台账、manifest 与 19 张截图在其后的证据提交中；四份受保护未跟踪文档原样未动。
- **A · v61 兼容委托（LOCALLY_VERIFIED）**：`app.py` 的 `list_materials_v61` / `list_material_ids_v61` 保留旧形参顺序与调用合同，并显式按关键字委托 `MaterialCatalogService`（含新增的 `sample_kind`、`dataset_id`，避免 `source_batch_id` 后所有位置参数错绑）；`platform_core/material_catalog_api.py` 的 list/IDs HTTP 适配器同步全关键字传递原筛选合同。新增 monkeypatch 兼容委托测试核对 `reader_view`、`narrow`、`expected_revision`、`source_batch_id`、`quality_status`、日期、标签、`dataset_id`。`python -m pytest -q tests/api/test_material_reader_views.py` 4 passed；`python -m pytest -q tests/api/test_material_library_filters_api.py tests/api/test_material_sample_kind_filters.py` 4 passed。
- **B · 正负样本 AI 冻结合同（部分实现 / 精确正样本冻结 NOT_VERIFIED）**：正样本浏览仍为正式 `annotated` 且 `box_count>0`；新增历史 annotated 零框夹具证明 v60 `annotation_state='annotated'` 会多选该历史记录。按提示词允许的退路，本轮改为**失败关闭**：`Materials.vue` 的全选正样本 AI 交接在冻结前拒绝，`useAiCreateMaterials` 对正样本禁用/阻止再次冻结（保留当前页/逐张显式选择），`AiCreate` 拒绝继承正样本 `frozen` 引用并提示重新逐张/按页选择；负样本 `confirmed_empty` 与无正负筛选旧映射、显式选择、原冻结引用/排除项行为不改。`tests/api/test_material_sample_kind_filters.py` 新增历史零框夹具与 v60 字段集合断言，2 passed；`tests/api/test_ai_review_workbench.py::test_ai_and_cleaning_migration_preserves_effective_http_contracts` 1 passed；`experience-r2-material.spec.mjs` 1 passed（正样本全选后 AI 预标注被拒、选择保留、未创建 URL）。**未完成**：当前 v60 `AnnotationSelectionReq` 仅 `labels/query/annotation_state/previous_ref/image_ids/excluded_image_ids`，不能新增 `sample_kind`；客户端逐张 ID 不足以替代大集合精确冻结，也不能合法复用训练/评测选择引用。所缺 Owner 能力与最小授权见本段下一项，不能将本项写成“精确冻结完成”。
- **B · 所缺 Owner 能力与最小授权方案**：`material_selection` 的 AI 冻结 Owner 需要一个**服务端可选精确谓词**（建议在带版本的请求/响应里加入 `sample_kind` 或带相同语义的版本化冻结条件，仅新增可选字段、旧缺省行为不变），由同一 Material Repository 谓词计算成员，并在冻结回执绑定 `project_id`、`repository_revision`、筛选条件、`previous_ref`、`excluded_image_ids` 和有序成员证明；摘要、membership 与最终提交都引用该冻结身份。最小授权：若允许改变 v60 公开请求合同，新增该可选字段并补 OpenAPI/旧调用回归；若不授权，需授权独立的新版本冻结端点或 Owner 内部筛选引用机制，不能以 UI 禁用冒充精确冻结。等待授权期间已保留全部选择/请求，不引入不一致引用。
- **C · AI 创建固定 Footer（LOCALLY_VERIFIED）**：`AiCreateDialog` 外层改为视口约束的纵向 flex，标题固定、body `min-height:0/overflow:hidden`；`AiAnnotationCreate.dialog-mode` 使用弹窗分配的高度，只有 `.create-scroll` 纵向滚动，`.create-footer` 承担同一套步骤动作。核心测试在 1440×900 与真实 Chrome 125%/150%（物理 1280×720）逐步覆盖 step1/2/3：1440 到确认页；缩放两档分别测试跑/提示词长正文下 Footer、鼠标及键盘 Tab/Shift+Tab → Enter 步进。`experience-r2-ai-create.spec.mjs` 与 `experience-r2-real-zoom.spec.mjs`（AI 两项）通过；此前在途/待核与退出保护继续复用原 `hasActiveWork()` 守卫，未改提交/恢复身份。
- **D · 转换记录行尾更多操作（LOCALLY_VERIFIED）**：转换记录表增加右对齐“操作”列、行级 `详情` + `OverflowActionMenu`（`查看详情`、`任务日志`），新增 app wrapper 的 `openConversionLog` 通过既有 ConversionDetail 日志 Tab 打开；记录弹窗保留 `新建转换`，动作容器防裁切。`OverflowActionMenu` 捕获 Esc 时仅关菜单并回触发器焦点并不再冒泡关闭父弹窗，详情关闭后记录弹窗状态仍恢复。1440 与真实 Chrome 125%/150% 校验按钮/菜单视口边界、跳到记录行、 Escape 后焦点与详情返回；`experience-r2-algorithm.spec.mjs` 与实缩算法两项通过。`native-conversion-history.spec.ts` 8 passed。
- **E · U12 独立 Test 复核与困难样本浏览（LOCALLY_VERIFIED）**：`EvaluationSampleReview` 新增上一张/下一张与全局左右键（仅在活动复核弹窗、非输入/下拉等编辑控件时消费；首尾禁用、脏草稿取消/确认、busy/unknown 阻止切换）；`NativeEvaluation` 按当前 issue/sort/classId 与同一 evaluation API 跨页导航、核验 evaluation_id 与 frozen row identity，失败保留当前图并给出错误，token 防迟到覆盖，关闭后回当前样本触发按钮，保存仍只走既有 review 通道。`TrainingIteration` 新增 `困难样本图片连续查看`（复用 MaterialPreview）覆盖挖掘可挖掘与已审核已审核队列，各自顺序/游标/offset、上/下一张与方向键、跨页、保留复选框/采纳确认/原请求与回执；Esc/卸载清理监听，仅活动 viewer 内响应。`frontend/tests/native-training-report.spec.ts` 的最终主用例覆盖：评测跨页（含同 `issue/sort/offset=20`）+未保存取消/接受+焦点回到当前样本；困难样本两队列跨页、选择保留与既有采纳。最新 `--grep "native report preserves"` 1 passed；此前四份定向回归 `native-conversion-history/native-ai-create/native-training-report/native-material-selection` 13 passed（其中本文件的最终跨页断言已再跑通过）。
- **定向验证与环境**：Node 24 `npm run build --prefix frontend` 通过（vue-tsc + vite + offline verifier）。根测试最新组合 `experience-r2-ai-create.spec.mjs`、`experience-r2-algorithm.spec.mjs`、`experience-r2-real-zoom.spec.mjs` = 6 passed（含 4 个真实 Chrome 125%/150% 用例）；`experience-r2-material.spec.mjs` 1 passed；上述 pytest 命令通过。未本地执行全量 pytest/全量 Playwright/真实同步、训练、转换、发布或硬件。CI 仅在本证据提交推送后的最终精确 HEAD SHA 查询一次；本段写作时状态 `CI_PENDING`，不得外推上一 SHA。
- **截图与状态**：新增 19 张 `experience-r2-{ai-create-step*,conversion-row-menu*,conversion-record-menu*,e-*}.png` 到 `docs/architecture/ui-evidence/vue-final/`，旧 190 张保留，目录共 209 张；`manifest.md` 末段逐组记录来源 SHA、入口、夹具、视口/真实缩放和业务状态。最终三维状态：`SOFTWARE_ACCEPTANCE=LOCALLY_VERIFIED / CI_PENDING（B 精确正样本冻结 NOT_VERIFIED，其余 A/C/D/E 已完成代码与定向证据）`；`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`（自动化非空/尺寸/加载/DOM/交互证据，未独立人工目视）；`FIELD_ACCEPTANCE=BLOCKED / 独立授权`（真实硬件/生产/同步/训练现场未执行）。B 的精确正样本冻结保持 NOT_VERIFIED，不能把目标标记为全部完成。

## 2026-12-18 · R2 弹窗与排版补充整改（最新，CI_PENDING）

- **接续点**：分支 `feature/external-algorithm-publishing`；PR #18 Open Draft；VERSION `42.24.592`。审计基线 `c613167d79bf418d71ef8de39e6eb193ae02e9d3`；本轮产品源码/测试提交 `0d31451f306ef30747079890fce59782ca86fbc4`；本段、证据 manifest 与 41 张新截图在其后的文档提交中，四份受保护未跟踪文档哈希保持原值。
- **c613 正式 CI 失败已读取并修复**：FRS `frontend` 19 项、`browser-navigation (2)` 2 项、AI Annotation Recovery `annotation-api-contract` 1 项。AI 冻结 `AnnotationSelectionReq` 恢复既有公共字段集合，不再含 `sample_kind`；前端在调用 `annotation-selections` 前把 positive/negative 映射为既有 `annotation_state`（annotated / confirmed_empty）。其余失败是旧入口/标题/裸 link/旧全页步骤的断言，已按批准的业务入口更新，不弱化权限、项目隔离、冻结身份、任务身份、写回执或危险确认断言。
- **入口矩阵（均已实现）**。
  - AI 创建：任务目录“新建任务”、素材库已选/筛选/冻结范围、ZIP 已完成批次“生成 AI 候选”、旧 `/ai/create` 四入口均打开同一 `AiCreateDialog` → `AiCreate`；任务目录使用 AI 任务目录背景，素材库在素材库背景打开，ZIP 保留上传弹窗与批次；旧 `/ai/create` 统一 redirect 到 AI 任务 `create=1`。共享标题“创建 AI 自动标注任务”，步骤受控、独立滚动正文、固定底栏；在途提交/待核验仍不可关闭，关闭回原动作焦点。
  - 训练报告/评测：`TrainingTasks`、`Algorithms`、`QualityCentre` 使用同一 `NativeTrainingReport` 内容/弹窗，主标题“训练报告与评测”；旧 `training-report` redirect 到训练任务背景 + `report`，旧 `version-report` redirect 到算法库背景 + `algorithm/version/report_version`，`tab→report_tab`，`view/issue/back/returnTo` 保留。质量中心报告/FP/FN/困难样本在质量中心原地打开并关闭返回原质量记录；报告内部任务、版本、转换、交付和初始化回执事件已接回相应宿主/原跳转语义。训练溯源将初始化回执放入“身份与来源”操作位。
  - 版本列/窄宽：算法详情版本操作列表头与操作组右对齐、换行靠右，保留五类常驻入口；转换记录顶部“新建转换”与新建入口统一；761–1150px 算法筛选 2 列布局，“来源”不再落入自动窄列。真实 Chrome 125%/150% 验证来源文案可读、来源选择宽度>120px、版本更多菜单/转换记录动作不越界、新建转换文字为白色高对比、无横向溢出。
  - 同类排版：存储表格名称/标识/默认项层级、容量/状态/操作对齐、状态徽标整体显示与检测时间/凭据分行，编辑表单按连接与类型/路径与适用配置/访问凭据分组并将错误贴近字段；素材详情三 Tab 事实列对齐、质量状态/数据集补充、B/KB/MB 真实可读值、长技术值按需省略与复制；AI 创建摘要只留核对需要的事实并把完整已选标签放可展开列表，窄宽整组降列、复选框与文案同行；同步弹窗删除重复的最小化按钮和重复阶段文案；Uppy“浏览文件”统一按钮样式。
- **定向验证（最终代码，未冒称全量）**：`npm run build --prefix frontend` 通过（Node 24，vue-tsc + vite + offline verifier）。`python -m pytest tests/api/test_material_sample_kind_filters.py -q` 1 passed。原 13 项 source contract `node --test` 全部通过（含新共享 AI 弹窗合同）。原 FRS 失败的 65 项前端测试首轮 58 passed / 7 failed；7 项按本批批准入口逐项修正后定向复验全部 passed；另 `model-evaluation-workspace.spec.ts` 4 passed，`model-evaluation-real-backend.spec.ts` 清理后复跑 1 passed（首跑曾遇 409 领取冲突）。本轮新增/修改的 R2 根套件 `experience-r2-{material,algorithm,ai-create,storage,training-report,real-zoom,report-entry}.spec.mjs` 8 passed（其中 125%/150% 各一）；`native-training-report.spec.ts` + `native-external-publish.spec.ts` 4 passed；`pc-layout-matrix.spec.mjs` 3 passed。未本地执行全量 pytest/全量 Playwright/真实 CPU 训练/真实同步转换发布/硬件验证。
- **截图与证据**：`docs/architecture/ui-evidence/vue-final/` 新增 41 张 `experience-r2-supplement-*.png`（旧 149 张原样保留，总计 190 张）；其中包含真实 Chrome 125% 与 150% 的算法库/转换记录、质量中心报告弹窗背景、AI 创建/训练报告弹窗背景、版本操作列横向、困难样本双 Tab（review/partial）、外部发布弹窗/远端核对、存储/素材/训练溯源等。`manifest.md` 新段逐组记录入口、视口/缩放、夹具、源码 SHA `0d31451f...`。截图来自实际构建 SPA；仅核对非空/尺寸/真实加载/DOM 几何和交互断言，本会话无图像输入，`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`。
- **状态**：`SOFTWARE_ACCEPTANCE=IMPLEMENTED / LOCALLY_VERIFIED / CI_PENDING`；`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`；`FIELD_ACCEPTANCE=BLOCKED / 独立授权`。最终 push 后只按本提交链精确 HEAD SHA 查询 CI 一次，不轮询、不重复触发；未通过不得称 CI_PASS。

## 2026-12-18 · CL-AI-PRODUCT-EXPERIENCE-R2（代码/定向验证/证据已落地，CI_PENDING）

- **接续点**：分支 `feature/external-algorithm-publishing`；PR #18 Open Draft；VERSION 未改。起点为 `da7b76139a1d6744221f7e0582764000ec437146`。本轮产品/测试源码提交 `ae075a508e6f4cb6ecf03f2760f63407db5645b9`；本轮仅追加 24 张截图、manifest、测试/权利台账与本段，未再改所截业务源码。
- **补漏提交**：`247e8e7845f100678c86f6a3210e47bc14f7f63b` 把 AI 辅助配置页“新增视觉模型”收回共享标题区操作位；`169c4f52fa01b2916494b2dbd83c431b3e0000ab` 将质量中心问题表中仍为裸 link 的“标注 / 素材详情”替换为共享 Soft / Secondary 按钮（仍为真实 RouterLink，保留原目标与查询）。补充验证全量 `pc-layout-matrix` 三项通过（含真实 Chrome 125%/150% 17 路由矩阵），`model-api-protocol --grep "Vue AI configuration saves"` 1 passed，`overview-tabs --grep "real overview retains"` 1 passed。24 张截图仍来自 `ae075a50...` 的页面源码，AI 配置与质量中心这几处入口不在新增截图中。
- **实际功能**：按 U01–U25 集中落地实际缺口：共享页头 Teleport 操作位与响应式；算法库单列自适应与卡片直达版本、每版本常驻详情/训练报告/转换/模型交付/更多，转换记录内含刷新/新建转换；算法库与平台对接共用同一畅联云同步组合状态、弹窗、真实阶段/进度、最小化浮动条、恢复与成功后刷新；素材库新增真实服务端正/负样本 Tab（`sample_kind` 贯穿 v61 Reader、IDs、统计、SQLite/PostgreSQL 读取；AI 冻结调用前映射既有 `annotation_state`，公共请求不新增字段），保留八状态、多标签选择/单项取消/清空/应用/取消；素材详情三 Tab、跨页/方向键/关闭位置/统一“标注”；AI 创建模型与标签卡片、模板联动、提示词恢复默认、试跑保护；AI 审核在弹窗宿主内方向键不受祖级 Dialog 误拦截；正式标注与母模型评测同类方向键；训练报告初始化回执归入训练溯源、困难样本与继续训练收口 XL 二 Tab 弹窗；存储表格按新表头与对齐、重扫四步单阶段弹窗且危险策略默认 false；旧上传/ZIP 深链恢复素材库背景 + 上传弹窗。旧 API、权限、项目隔离、正式 GT/CAS、上传待核验、删除冻结、训练/转换/发布/存储 Owner 与安全核心未改。
- **定向验证（全部通过）**：`node ... vue-tsc --noEmit && vite build ...`（`npm run build --prefix frontend`，Node 24.22.3）成功；`python -m pytest tests/api/test_material_sample_kind_filters.py -q` 1 passed；`node --test tests/frontend/native-app-entry-contract.test.mjs tests/frontend/native-ai-task-page-contract.test.mjs tests/frontend/native-training-log-owner.test.mjs` 13 passed；新增 `experience-r2-{material,algorithm,ai-create,storage,training-report}.spec.mjs` 在同一个隔离 Chrome/HTTP 夹具进程内 5 passed；`experience-r2-real-zoom.spec.mjs` 1 passed（真实 Chrome `chrome.settingsPrivate.setDefaultZoom(1.25)`、DPR 1.25、物理 1280×720 → CSS 1024×576，断言无横向溢出）；既有定向：`vue-algorithm-receipt` 1 passed、`vue-algorithm-library-visual` 1 passed（真实缩放/小视口宽度断言修正后）、`vue-material-filter-visual` 2 passed、`ai-create-versioned-receipt` 1 passed、`native-host-lifecycle` 1 passed、`native-upload-confirmation --grep "smart audit over 500"` 1 passed、`native-upload-task-center` 1 passed。
- **证据**：`docs/architecture/ui-evidence/vue-final/` 新增 24 张 `experience-r2-*.png`（原 125 张保留，共 149 张）；`manifest.md` 新段逐图记录 `source_commit_sha=ae075a50...`、页面、入口、1440×900/100% 或唯一真实 125% 缩放、业务状态与夹具。截图为实际构建页面，真实加载/非空/DOM 几何与行为断言已通过；本会话无图像输入能力，**只到文件非空/尺寸/采集与交互证据，未做肉眼质量评审**，`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`。
- **状态与未完成**：`SOFTWARE_ACCEPTANCE=IMPLEMENTED / LOCALLY_VERIFIED / CI_PENDING`；`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`；`FIELD_ACCEPTANCE=BLOCKED / 独立授权`。已执行全量 `pc-layout-matrix` 三项并通过；未执行全量 pytest、全量 Playwright、完整 65 张上传链、真实 CPU 训练、真实同步/转换/发布/硬件验证；这些交最终精确 HEAD SHA 的 GitHub-hosted CI、GPT 独立目视或独立现场授权。下一步：推送本提交链后仅查询一次最终 HEAD 的 CI，按真实结果记录；不轮询、不重复触发、不把 CI_PENDING 或 mock 截图写成通过。

## 2026-12-17 · CL-AI-PRODUCT-DESIGN-SYSTEM-FINAL（最新，代码/定测完成，文档证据与 CI 收口）

- **异常恢复后的实际状态**：已核对分支 `feature/external-algorithm-publishing`、VERSION `42.24.592`、无合并/rebase/Git 锁；远端仍为 `1a63b921aba5d12cf6e948c951bedf4aaf0cc184`（历史 FRS `49781025656` FAILURE，不复用）。本地提交链包含 `f3a0c20f89371d3627e9a991a6a78abdc51f4ccf`、`a2b8e5aa9cb73b01361f7732ac3bf14cb7349411`、`0749559337256bbf306e6032eb4967f022e7c00c`、`a717cc0a6eb86b51b0f068306536f5353c6e8234`、`c677064aa4f9815a8e02a8494bc1fd6f397bd584`、`2854bd45664a15299fb7d7d1daf7b053be84068e`、`4446132e7380dbb1aabdadc55ffa6b9a1957e1a2`。四份受保护未跟踪文档哈希保持原值。
- **第一项任务复核结论**：原指令 5.1–5.10 的正式代码范围已实际完成并复核，不是只凭提交存在。设计系统与共享控件（含旧品牌色回退清理）；算法库全套弹窗与焦点返回；素材库六状态/多标签/真实标注统计/密度/选择/详情/紧凑上传/Embedded；AI 目录、创建、审核、清洗与失败导出；训练报告五 Tab 与训练策略；存储重扫非图片质量/映射/同步确认；外部发布远端核对/合法回退均已落地。复核中发现的 `annotation-counts` 缺失、上传完成后的素材选择回传、交付/回退入口和不再有效的旧版本依赖记录均已修正或更新。
- **验证边界**：`npm run build --prefix frontend` 通过；受影响定向前端测试分批通过（包括 app-shell、catalog、label、素材/选择/删除、AI 任务/审核/导出、转换配置历史、训练报告/策略、负样本、服务节点、模型交付、存储导入）；定向浏览器回归（原有失败用例及本轮涉及的算法库视觉/回执、素材视觉/工作流/真实删除、上传确认/图片上传、存储重扫、外部发布、清洗等）在隔离环境通过。新增 `native-external-publish`、`native-model-delivery-rollback` 与算法库转换记录→详情嵌套回归。原 FRS 基线 `49781025656` 的 50 项失败（39 frontend + 11 browser-navigation）对应失败用例均已在本地定向复跑中覆盖并修复；原有通过用例未全部在本地重复执行，50 项整体由最终精确 SHA 的 CI 再验。未本地执行全量 pytest、全量 Playwright、真实 CPU 训练或 20k-30k 压力测试；重型和余量交精确 SHA 的 GitHub-hosted CI。
- **证据**：`docs/architecture/ui-evidence/vue-final/` 新增 64 张真实浏览器截图，旧 34 张保留，共 98 张；`manifest.md` 记录源码/测试提交、视口、缩放、夹具、采集测试和 GitHub Workflow/Artifact 约定。图片均由实际构建的 SPA/Embedded/Legacy 页面在隔离夹具下采集，100% 浏览器缩放；本模型无图像输入，仅核对非空/尺寸/来源/业务状态，视觉保持 `VISUAL_NOT_VERIFIED`。
- **三状态与下一步**：`SOFTWARE_ACCEPTANCE=IMPLEMENTED / LOCALLY_VERIFIED / CI_PENDING`；`PRODUCT_VISUAL_ACCEPTANCE=VISUAL_NOT_VERIFIED`；`FIELD_ACCEPTANCE=BLOCKED / 独立授权`。下一步仅提交本文档/证据、推送当前完整提交链，随后查询一次最终精确 HEAD SHA 的 CI/Artifact 并按真实结果记录；不轮询、不重复触发、不引用旧 SHA 绿灯、不修改 main/发布/部署。CI 或 GPT 目视若发现真实失败，继续按失败 Job 修复；验收通过前不得把整个专项标记为验收完成。

## 2026-12-16 · VUE-FINAL-PRODUCT-RECTIFICATION（最新，定向产品整改）

- 起点远端/本地 HEAD `c4be6d59a12d594155c4214e88a284c8dd6393d0`；本轮主源码与定向测试提交 `43f4e99e296e26768d44341484800813e98b58ca`；后续返回优先级补修提交 `e967c4ce2`，素材标签服务端多选补修提交 `33f623458`。VERSION `42.24.592`，PR #18 Open Draft，分支 `feature/external-algorithm-publishing`；未改 main、未合并、未发布 Tag。
- 已按 GPT 产品定稿落地：素材库六个状态 Tab（复用 v61 `annotation_state`/`processing_status`）、服务端筛选（标签支持多选，重复 `label` 查询参数）与48张分页、紧凑网格/列表、统一上传素材弹窗（保存位置+图片或ZIP）、选择与底部批量栏、详情、正式Vue清空项目预检与删除；Embedded 素材库收口为“上传素材”+“更多操作”，写操作进入正式 SPA。
- 全站统一标题左侧业务返回及跨宿主兼容返回；修复 TrainingTasks 查询更新与素材/报告子页的 `returnTo`/`back` 传播；增加 cancelable `workspace-before-leave` 并复用既有离开保护；清理分散的旧版工作台重复入口，兼容入口集中在侧栏“旧版兼容入口”。未改后端业务 Owner、权限、正式 GT、CAS、原请求恢复或训练执行安全核心。
- 仍依赖 Legacy 的实际业务已如实列在 `EXISTING_FEATURE_PRESERVATION.md` 顶部：`legacy_only` 旧任务停止/恢复/删除及其旧页入口、存储重扫非图片格式的后续处理、外部发布远端对账/回退；其余正常 Vue 业务按本轮代码在正式 SPA 完成。
- 本地验证：`frontend npm run build` 通过；受影响前端合同 27 passed（多标签补修后复跑素材相关 10 passed）；浏览器定向 `vue-material-filter-visual` 2 passed、`native-image-upload` 目标 1 passed、`native-zip-import` 1 passed、`material-workflows` 队列 1 passed、`vue-algorithm-library-visual` 1 passed、`vue-algorithm-receipt` 1 passed、`training-wall-scale` 1 passed、`cleaning-real-worker-receipt` 5 passed、真实 Chrome 125%/150% `pc-layout-matrix` 目标 1 passed。未本地执行全量 pytest/全量 Playwright/真实训练/20k-30k 压测；重型回归交 GitHub-hosted。
- 新证据：`docs/architecture/ui-evidence/vue-final/` 共 34 张（本轮新增 11 张，旧 23 张未改）；manifest 记录源码 SHA、页面、宿主、视口、真实缩放、业务状态与合成夹具。新截图待 GPT 目视；本模型无图像输入。
- 三状态：SOFTWARE_ACCEPTANCE=`IMPLEMENTED / LOCALLY_VERIFIED / CI_PENDING`；PRODUCT_VISUAL_ACCEPTANCE=`VISUAL_NOT_VERIFIED`；FIELD_ACCEPTANCE=`BLOCKED / 独立授权`。最终精确 SHA 的 CI 在最终推送后查询一次并写回执；不以 31/42 宣称完整或冻结。

## Vue 全量迁移

接续本专项时先读 [Vue 全量迁移主文档](VUE_FULL_MIGRATION_MASTER.md)。其中维护实施状态、R21 索引、验收证据和下一批任务。全平台需求继续由 [产品需求与当前状态](PRODUCT_REQUIREMENTS_AND_CURRENT_STATE.md) 管理。

从主台账末节 VUE-MIGRATION-26 接续。沿用原 42 个动作编号。任务执行安全核心仍按长期规则单独授权。

## 2026-12-16 · VUE-FINAL-PRODUCT-CLOSE（最新，统一 Vue 产品架构及合法入口收口）

- 起点 `d54ceb1338255bb42e70bac6f3ec087a02e33ca9`：Push 2/2 SUCCESS、PR 21/22 SUCCESS，FRS `49718028975` SUCCESS；唯一失败为 Node Agent Executor Windows 双槽位集成测试（`tests/integration/test_formal_training_runner_http_e2e.py:409`，started 为空，伴 SQLite busy retries），同一 Node Agent 代码此前已通过；本地仅复验该单用例 **1 passed/7.41s**，未修改执行安全核心、未放宽超时/断言。历史 FAILURE 原样保留。
- 按用户统一 Vue 正式产品架构执行：Legacy 顶栏新增“正式 Vue 工作区”全局入口（按页面映射到 SPA，携带当前项目与 returnTo）；SPA 顶栏新增“返回原业务入口”，各页面接入安全返回；Embedded MaterialLibrary 增加正式素材库/上传/ZIP；旧评测弹窗增加“正式评测工作区/正式困难样本工作区”（带项目、算法、版本、returnTo）；SPA QualityCentre 增加失败任务“查看恢复资格”直达原训练任务详情；各原入口与回退均保留，未改后端业务 Owner/API/数据库/执行核心。
- 本轮源码提交 `87d861c5b132584a2ed2f85722493a6d094b4264`；台账/证据提交 SHA 以最终回执为准。验证：`node --check static/app.js`、`frontend npm run build`、受影响浏览器定向 3 passed、质量中心定向 1 passed、前端受影响定向 16 passed、素材/标签/AI 创建定向 5 passed（追加截图断言后素材/标签复跑 4 passed）。未跑全量 pytest/Playwright/真实训练。
- 清册按新适用范围登记：**31/42 业务软件/宿主合同满足**（原 20 + 本轮统一 Vue 后满足 G02.2、G03.1、G05.1、G06.2、G08.1、G09.1、G10.2、G12.4、G14.1、G19.2、G20.1）；剩余 11 项为 E 现场 7 项（G04.1、G21.1、G21.2、G22.2、G23.1、G24.1、RC.2）、视觉 R21.1/R21.2、最终 CI RC.1、延期 G05.2。G21.1—G24.1 的隔离软件子合同已有实现/测试证据，现场仍独立授权。旧三宿主独立重复实现条款及 G12.4 独立 Embedded 清洗等登记 `N/A_BY_DESIGN`，不是把业务功能标 N/A。
- 截图清单 `docs/architecture/ui-evidence/vue-final/` 共 23 张：本轮新增 6 张（Legacy 顶栏入口、SPA 返回入口、算法库返回来源、Embedded 素材库原生入口、Legacy 评测原生入口、质量中心失败任务恢复入口），未重复上传旧 17 张；manifest 已记录实际源码 SHA、视口、夹具与业务状态。
- 三状态：SOFTWARE_ACCEPTANCE=`IN_PROGRESS/CI_PENDING`（新提交 CI 待回执；31/42 满足，无已知正式 SPA 正常业务受阻）；PRODUCT_VISUAL_ACCEPTANCE=`VISUAL_NOT_VERIFIED/PARTIAL`（新 6 张与 R21 整站待 GPT 目视）；FIELD_ACCEPTANCE=`BLOCKED/独立授权`。当前可进入 `SOFTWARE_FREEZE_CANDIDATE_PENDING_REVIEW` 待审，非正式冻结/42 完成；PR #18 Open Draft，VERSION `42.24.592`。

## 2026-12-16 · VUE-FINAL-ACCEPTANCE-CLOSE（最新，最终定点整改及清册纠偏）

- 起点精确 SHA `4826711a4ecbc8e6f2838dd4de935a44ade7a953` 已由 GPT 核验：Push 1/1、PR 22/22，共 23/23 SUCCESS；FRS `49618509726` 六 Job 全 SUCCESS，browser 465 passed、frontend 193 passed、P1Z SUCCESS；最新 Artifact 已登记在截图 manifest。未等待、未重触发该 SHA。
- 本轮代码/截图提交 `bbdc4ae7ca19f0e5445d8d73a6d54a1b099f7e03`：修复 `NativeTrainingReport.vue` 报告摘要轮次语义（归档缺失不借用历史最佳、历史最佳行按正式读取投影、最终 Epoch 只用 `result.final_epoch`）；新增真实 Chrome 150% 合法训练创建场景（真实已标注/就绪素材、合法母模型与资源、到确认页并校验摘要，不提交/不启动 Worker）；本地 `npm run build`、报告用例 2 passed、150% 场景 1 passed（11.8s）。未重跑 17 路由矩阵、无真实训练。
- 关闭清册纠正为 **20/42（数字保留、组成变更）**：保留 G15.1、G18.1；新增 G17.2（按原合同独立 Vue 训练读取投影关闭，未扩大宿主）与 G11.1（多来源冻结/参考图记录/actor 与既有配置权限；参考图实际模型消费单列产品/模型边界）；撤销 G03.1、G20.1（原三宿主/Embedded 条件未得到产品批准，当前只有独立 Vue 完整操作和兼容入口证据）。剩余 22 项及具体缺项、E类软件/现场拆分、统一 Vue 工作区产品裁决表见主台账新顶层块；G03.1/G20.1 不再计入正式关闭数。
- G21.1/G21.2/G22.2/G23.1/G24.1 的隔离软件子合同已有现有测试/CI 证据，但整体 E 类现场项继续不关闭；G04.1 真实公共 PT 授权、BM1688/BModel、生产 OSS/新畅联、生产存储、真实 Agent/GPU/SDK、RC.2 安全生产均保留独立授权。G05.2 延期。
- 截图 `docs/architecture/ui-evidence/vue-final/` 现 17 张：更新训练报告成功摘要图，新增合法配置 150% 三步/操作区图；manifest 记录源码 SHA、真实缩放和夹具类型。成功报告图仍是隔离合成夹具，非真实训练结果；新增图待 GPT 独立目视。
- 最终台账/证据提交 SHA 与 FRS Run 以最终回执为准（推送后只查询一次，不等待）。当前可进入 `SOFTWARE_FREEZE_CANDIDATE_PENDING_REVIEW` 待审候选，不是正式冻结、不是 42/42；PR #18 保持 Open Draft，VERSION `42.24.592`。若用户不接受主台账产品裁决表中的宿主/消费范围，相关合同保持未关闭。

## 2026-12-16 · VUE-FINAL-GPT-REVIEW-REMEDIATION（最新，收口中）

- 上一精确 SHA `c73fd546e5fc38c3713303cba3b658acb8db8528` 已由 GPT 核验全部 28/28 CI 通过，FRS `49591031145` 六 Job SUCCESS；本轮不等待、不重触发该 SHA、不修改历史 FAILURE 记录。
- 本轮视觉整改代码/截图提交 `8ad8a5e3b304ce996d6bf96e2e061e73af078b83`，测试断言补充提交 `9064483d6...`；最终证据提交 SHA 以最终回执为准，其 FRS 由最终推送触发（不等待）。改动保持现有业务/API/Owner：困难样本候选通过 `MaterialPreview` 读取现有素材 Owner；转换详情与训练报告只调整信息层级与展示；训练策略/模型交付仅局部布局和状态文案；Embedded AI 失败标签使用危险色；PC 缩放测试等待真实表单与 Skeleton 消失。
- 本地轻量验证：`native-training-report.spec.ts` 2 passed；转换/策略/交付/AI 任务目标前端 21 passed；模型交付/AI 任务追加断言 5 passed；真实 Chrome 125/150 创建弹窗测试 1 passed（35.8s）；标签完整性与 durable remap 35 passed；build exit 0。没有全量/重训练/大规模测试。
- 截图仓库目录 `docs/architecture/ui-evidence/vue-final/` 共 14 张，manifest 逐图记录源码 SHA、视口、真实缩放与夹具类型。训练报告成功图明确为隔离合成夹具；PC 创建弹窗为真实 Chrome 125/150，已不是 Skeleton。此前 c73 Artifact 与真实缩放 Artifact `16907565616` 已登记；本轮新 SHA Artifact 以新 Run 为准。
- 清册重算 **20/42**：新增软件关闭 G03.1、G15.1、G18.1、G20.1；剩余 22 项（C=11、D=3、E=7、F=1）。G14.1 夹具修复本地 35 passed 但不在当前 FRS 清单，原跨页/Embedded 范围未全量；G19.2 服务端非法 Test 证据通过但三宿主/UI 配对未齐；G17.2 真实训练 attempt/日志过 c73，但 Legacy/Embedded 实景与偏移未齐。其余 C/D/E/F 原条件保持未关闭。
- 下一步只需：核对最终证据提交的新 FRS/Artifact 并交付 `SOFTWARE_FREEZE_CANDIDATE_PENDING_REVIEW`；由 GPT 目视 14 张仓库截图；产品裁决 G12.4/G11.1/G05.2；现场/硬件/生产/外部交付按独立授权。不要为 CI_PENDING 继续制造无价值修改。

## 2026-12-16 · VUE-FINAL-SOFTWARE-DELIVERY（最新，待最终 CI/收口）

- 接续以主台账顶部 `VUE-FINAL-SOFTWARE-DELIVERY` 块为准；起始基线 `b72bda01d4808429bd4ef2fbf2cf64086dd8dc20`，VERSION `42.24.592`，PR #18 Open Draft。远端提交从 `d42a10107` 至 `506df4a5b`（21 个）；本地另有 G14.1 标签夹具修复 `b90cccf56`（35 passed）待最终证据提交一起推送；最终证据提交 SHA 见本轮最终回执。
- **P0-01**：专属 PT 验证由 Web 进程内 fenced 沙箱探针执行，不创建 RESOURCE_DISCOVERY 任务；用例已改为绑定真实 verify 请求的资产身份并补齐初始化/归档断言。`2b94f0dab` 的 FRS `49558807987` 已触发但未收口；hosted-only 用例必须等最新精确 SHA 的 shard 2 结果，本地按安全边界跳过。
- **G15.1 CI 二阶段**：`2b94f0dab` 的 FRS `49558807987` 完成 FAILURE，仅 shard 2 的该用例失败（157 passed/1 failed）；日志确认 verify 已完成，失败点后移到 `training_options` target 非 ready。根因是隔离 Web 进程未显式选择 `/api/ultralytics_env/select`；已补齐与公共母模型链相同的环境选择，历史 FAILURE 保留，待最新精确 SHA 结果。
- **G15.1 CI 三阶段**：`8b9e158d9` 的 FRS `49564716926` 完成 FAILURE，仅 shard 2 Job `152613887394` 的该用例失败（其余 Job/P1Z 成功）；验证与环境选择已通过，新失败是测试 JSON 在独立 Test 模式下传了 `experiment_percent=20`，被既有服务端合同拒绝（400）。冻结请求模型默认仍为 20.0，夹具现显式提交 `experiment_percent:null`（与正常 UI 一致）并保留 `validation_percent=20`，不放宽服务端规则。
- **G15.1 CI 四阶段**：`fd118e17f` 的 FRS `49570159887` 完成 FAILURE，仅 shard 2 Job `152636116867` 的该用例失败；train/start 已受理，prepare 按既有合同拒绝独立 Test 素材缺少正式 GT（夹具循环对第 5 张 test 图片 `continue` 跳过 GT 写入）。现 5 张图片全部写入 person GT 后 mark-ready，服务端规则未放宽，历史 FAILURE 保留。
- **G18.1 证据**：复用同一 hosted 真实 CPU 训练，train 证据增加独立 Test `model_sha256` 并断言等于归档 best/primary 推理权重 SHA。训练记录器现记录 last.pt 自身 save epoch/phase/fitness/path/stamp（last_checkpoint_history）与 final_eval strip_optimizer 重写证据；`checkpoint_binding(role="last")`、training_tasks 归档和 train_worker 使用独立 last 身份，不借用 best epoch。本地真实 CPU 集成测试文件 10 passed、checkpoint provenance 24 passed、training reader 15 passed；报告 UI 的“归档模型绑定证据”显示 last 身份/保存轮次/阶段/Fitness 与 final_eval 重写说明，native-training-report.spec 1 passed（8.5s）。hosted 链已加入 `archive.last.checkpoint_epoch == latest_epoch` 断言，最新精确 CI 待收口。
- **G15.1/G18.1 CI 五阶段**：`1956b3fbb` FRS `49575747797` 只有 shard 2 Job `152658294418` 失败；真实训练与 last 绑定已完成，失败在测试断言对 `telemetry['latest_epoch']` 这个 epoch 记录 dict 直接 `int()`。已改为取 `latest_epoch['epoch']`，生产代码与断言标准不变，最新提交待精确 CI。
- **G15.1/G18.1 CI 六阶段**：`a9b80c4dd` FRS `49580792567` 仍仅 shard 2 失败（2 failed/156 passed）；公共链已通过 last 绑定断言并渲染报告，失败是报告身份正则同时匹配 best/last 两个正确显示，已改为分别断言 best 身份、last 身份与 last 保存轮次=1；专属链 prepare 诊断脚本已改为 `payload.get('train_selection_ref')`（显式选择无该字段）。未改生产代码，最新提交待精确 CI。
- **G15.1/G18.1 CI 七阶段**：`506df4a5b` FRS `49585708230` 仍仅 shard 2 失败（157 passed/1 failed）；公共链通过，专属链 prepare 已成功，训练 Worker 报 `frozen algorithm-scoped PT is not owned by this algorithm`。根因是执行期用冻结 payload 的 `project_id` 校验 scoped 资产，而该字段不在训练 payload；已改为用 `context.task.project_id` 权威项目校验（保留测试直接调用兼容），未放宽资产归属检查。`test_mother_model_preinstall.py` 整文件 72 passed；新精确 SHA CI 待收口。
- **G19.2/G20.1 复核**：本地既有服务端 Owner 测试 8 passed：正式评测资格排除 historically exposed 素材并区分 assumed_unseen/verified_independent；训练 usage 永久排除内容别名/派生版本/development role/已观测 Test；普通 Test 入口拒绝池成员及内容 SHA 别名。未新增代码，G20.1 难样本部分采纳 UI 与最新精确 CI 仍待收口，不提前关闭。
- **G20.1 部分采纳 UI 证据**：`native-training-report.spec.ts` 覆盖困难样本审核候选部分选择、not-eligible 禁用、确认后仅提交所选候选（adopt 原 payload）、刷新显示原补数回执、禁止重复采纳；本地 1 passed（8.6s），新增 `vue-report-hard-sample-partial-1440x900.png` 截图。服务端永久排除既有测试 8 passed；最新精确 CI 待收口，不提前关闭 G20.1。
- **G19.2 评测预览拒绝补核**：`test_evaluation_selection_bridge.py` 2 passed（祖先训练暴露在预览阶段排除、未知祖先不宣称 verified independence）；`test_hard_sample_mining_api.py` 8 passed（采纳/原任务/重复请求语义）。生产代码未改，G19.2/G20.1 不提前关闭。
- **G14.1 标签完整性夹具修复**：`test_label_integrity.py` + `test_durable_label_remap.py` 现 **35 passed**（修复前 8 failed/27 passed）；用 `_historical_labels` 临时通过真实 guarded owner 写入历史孤儿标签后恢复当前目录，重复 GT 审计测试以 `project_material=False` 写入历史冲突注释。未降低生产标签校验；该文件不在当前 FRS 清单，G14.1 仍不整体关闭。
- **P0-02**：AI 失败全量导出不再由前端伪造 full 响应身份；服务端 `ok=false`/错配 project/task 拒绝，缺失 revision 拒绝，游标精确约束，`task_error` 与零失败区分。本地定向 AI 导出 11 passed，真实隔离 v60 Owner 101 条跨页导出（CSV/JSON 实际下载文件）1 passed，后端脱敏/响应摘要 2 passed、专属 PT 范围拒绝 4 passed；`tests/frontend/native-ai-task-write-owner.test.mjs` 新增用例待 CI Node 24。
- **P0-03**：Embedded AI 只读目录的正常操作已命名为新建任务/任务工作区/清洗任务/查看详情/进入审核，Legacy 入口收进 OverflowActionMenu；共享 `nativeWorkspaceHref`/`safeReturnHref` 同源业务路径校验。Embedded 清洗走同一正式原生工作区与项目/返回上下文，独立 Embedded 挂载仍待产品裁决（不关闭 G12.4）。
- **P0-03 补充（本轮继续）**：`AiReview.vue`、`NativeCleaning.vue` 增加经 `safeReturnHref` 校验的“返回来源”；`native-ai-review.spec.mjs` 增加 returnTo 正反回归，AI 任务/审核定向测试 18 passed。`cleaning-real-worker-receipt.spec.mjs` 的 keep 用例真实从 Embedded AI 任务目录进入同一原生清洗工作区并完成真实 worker/保留回执，本地 1 passed（14.0s）；Embedded 独立清洗挂载仍待产品裁决，不关闭 G12.4 整体。
- **名称统一**：SPA AI 任务重试按钮改为“重试任务”，反馈改为“重试请求已受理，任务状态以服务端为准”；原 `/retry` 合同与权限不变，AI 任务/导出/目录本地定向 15 passed。
- **UI/证据**：ConversionDetail 去重标题/中文状态/折叠技术信息/产物前置；TrainingPresets 分组、双语参数、粘性保存栏；ModelDelivery 状态中文化。本地定向 27 passed，build exit 0。`docs/architecture/ui-evidence/vue-final/` 已归档 **8 张**隔离真实截图与 manifest（首批 5 张生成源码 `2b94f0dab`，训练报告/难样本 3 张对应 `df9c5de09`）；本模型无图像输入，视觉保持 `VISUAL_NOT_VERIFIED` 待 GPT。FRS Artifact glob 已加入 `pc-zoom-*.png`。
- 下一接续：查询最终推送 SHA 的 FRS 六 Job/P1Z、PR 与 Artifact，按真实结果更新清册与三状态；不把旧 SHA 绿灯冒充新 SHA，不空等/轮询；剩余 C/D、G12.4 产品裁决、G05.2 延期与现场授权保持如实状态。

## 2026-12-15 · VUE-FINAL-NATIVE-TAKEOVER（历史，已被上方 SW-DELIVERY 块取代）

- 基线：`5f60296fc1a7a394f5df7625580d73075041e935`，VERSION `42.24.592`，PR #18 Open Draft；GPT 已核验 FRS `49505555060` 六个 Job 全部 SUCCESS（含 P1Z），PR 22/22。旧失败 `2a1f32758` FRS `49494716040`、`5ee9dd082` FRS `49498203845` 保留，不重复开发业务。
- **P0 AI 全量失败导出已落地**：`AiTasks.vue` 失败诊断区新增“导出全部失败记录”下拉（CSV/JSON），使用 `fetchAiTaskFailures(...,{full:true})` 复用同一 v60 候选 Owner；`ai-task-export.ts` 校验每页 project/task/status、总数、review_revision、重复 image_id、条数与递增游标，完整保留 `error_history`、`response_summary`、`allowed_labels` 等历史字段；CSV 处理引号/换行/公式注入，JSON 保留结构；真实进度、取消、关闭详情/切换任务中止旧导出，无失败/分页失败/403 均不生成文件。`native-ai-task-export.spec.ts` 8 passed（含多页 CSV/JSON 内容、历史证据、零失败、分页失败、403、取消、关闭详情、Embedded 入口与清洗入口），原 `native-ai-tasks`/`native-ai-task-actions` 与导出合计 13 passed；前端 build exit 0。
- **P0 Embedded 入口收口（首批）**：`AiAnnotationTasks.vue` 保持只读目录预览不伪装完整台，新增“原生AI任务工作区/原生创建/原生清洗工作区”入口，带当前 project、`returnTo` 与 `spa_handoff` 返回页；Legacy“原创建入口/原工作台”保留。测试实际点击进入 SPA `/app/#/projects/p/ai/tasks?returnTo=...` 与原生清洗 `/ai/cleaning`，项目身份与返回链接已验证。`MaterialLibrary` 只读预览新增“原生标注/进入原生标注”链接，带 project 和返回上下文；原 Legacy 标注入口保留；`material-library.spec.ts` 1 passed。其余 Embedded 只读页（母模型评测、算法版本详情原生入口、标签治理等）仍需逐项核查，不宣称全部收口。
- **P0 Embedded 入口扩展**：`MaterialLibrary` 只读预览新增“原生标签管理”链接；`ConversionHistory` 在无 SPA context 时新增“原生转换任务详情”链接；`ModelAssets` 版本详情新增“进入原生版本详情”链接，携带 algorithm/version 查询与返回上下文；Legacy `mother-model-evaluation.js` 新增“原生母模型评测工作区”链接，带项目与 `质量中心` 返回页。原只读视图、原 Legacy 管理/验证/评测入口全部保留；`material-library.spec.ts` 1 passed、`model-browse.spec.ts` 2 passed、`mother-model-evaluation.spec.mjs` 1 passed。母模型评测原 Legacy 页仍保留，原生入口已验证 href。
- **Embedded AI 审核入口**：`AiAnnotationTasks.vue` 对等待确认任务新增“原生审核/进入原生审核”链接，直达独立 SPA `/ai/tasks/:taskId/review` 并保留 returnTo；原“审核候选”与“原管理”兼容入口保留；AI 导出测试 8 passed。
- **Embedded AI 任务详情入口**：只读目录新增“原生详情/原生任务详情”，直达 `/ai/tasks?task=:taskId`；SPA `AiTasks.vue` 支持任务 query 深链，直接读取原 v60 详情并加载失败分页；`native-ai-task-export.spec.ts` 9 passed。
- **真实 Chrome 缩放回归已补**：`tests/browser/pc-layout-matrix.spec.mjs` 新增独立真实缩放用例，使用 Persistent Chrome + `chrome://settings/appearance` + `chrome.settingsPrivate.setDefaultZoom(1.25/1.5)`，断言 `devicePixelRatio` 和 `innerWidth===1280/zoom`；覆盖原 12 路由 + ZIP、AI任务、正式人工标注、母模型评测、视频切帧，共 17 路由 × 125%/150%，并检查训练创建弹窗及非沉浸路由两侧栏在真实缩放下的边界；本地 **1 passed（41.2s）**，生成 `pc-zoom-*` 与 `pc-create-dialog-1280x720-zoom-*` 截图。`2aceb49b4` 的早期 17 路由版本 FRS 已 SUCCESS；本轮侧栏增强提交待新 CI。R21 仍保留为部分：三宿主、母模型扫描缩放及转换详情/交付等未全量。
- **G15.1 专属 PT 托管验收脚手架**：`mother-model-training-chain.spec.mjs` 增加 hosted-only 用例：用隔离 YOLO11n YAML PT 生成 exclusive.pt，外部算法 scoped upload，验证资产范围/验证状态、training_options、正式首训 admission、PREPARE、真实单轮 CPU 训练、初始化 source_sha256、best/last 模型 SHA 与正式版本归档。本机按安全边界跳过，尚未取得 GitHub-hosted 精确 CI；不把该用例记为通过或关闭 G15.1。
- **e484 CI 真实失败已分析**：FRS `49522109947` 的 browser-navigation 分片全部成功，但 frontend Job 在 `tests/frontend/native-ai-task-page-contract.test.mjs` 失败，原因是新增导出中止逻辑改变了原 `onBeforeUnmount` 精确 source-contract 行。已保留原行不变并追加独立 `onBeforeUnmount` 清理导出 controller；该 source-contract 测试 5 passed，导出浏览器测试 8 passed。`9e05902d0` FRS `49525437564` 同为 FAILURE，未记通过；修复提交另查精确 SHA。
- **VUE-FINAL 精确 CI 里程碑**：`375ee61c2` FRS `49526249846` SUCCESS；`7f8fe1b49` FRS `49527858260` SUCCESS；`a8fa269a9` FRS `49528579129` SUCCESS；`2aceb49b4` FRS `49530229400` SUCCESS；`3e48eca83` FRS `49534136025` SUCCESS（含真实缩放下非沉浸路由侧栏）。`036de77b4`/`810fd9f44` 的 FRS 尚未完成，不记通过。
- **未改变关闭口径**：VUE-30 当前正式关闭仍 16/42；G12.4/G15.1 仍为关闭候选，需正式产品范围裁决/真实专属 PT 证据。全量测试与重型训练留 GitHub-hosted。
- **清册口径修正**：VUE-30 曾登记 A=0，但 VUE-FINAL 实际发现两项功能缺口：AI 全量失败导出缺失、Embedded 只读目录正常业务依赖 Legacy。现前者已在 SPA 原生补齐，后者已新增原生任务/创建/清洗/标注等入口；修复不伪造新的关闭项，42 项关闭数仍按原合同保持 16/42，不能以功能补齐冒充原关闭项。
- **VUE-FINAL 三份独立状态（当前）**：**SOFTWARE_ACCEPTANCE = IN_PROGRESS**（AI 全量失败导出和 Embedded 正常业务入口已补齐并有本地/精确 CI 证据；G15.1 hosted 专属 PT 首训、G12.4 产品范围、剩余 C/D 与最新 CI 未完成）；**PRODUCT_VISUAL_ACCEPTANCE = PARTIAL**（17 路由真实浏览器缩放、侧栏、弹窗和截图已有自动化与本地证据，新版本截图待 GPT 人工目视；R21 仅部分）；**FIELD_ACCEPTANCE = BLOCKED/独立授权**（真实生产、A800/双4070、Agent、SDK、OSS、新畅联、BM1688 均独立授权，不由软件绿灯替代）。未宣称 42/42。

## 2026-12-15 · VUE-MIGRATION-30-SOFTWARE-ACCEPTANCE（进行中）

- 基线：`8f43cdb22`，VERSION `42.24.592`，PR #18 Open Draft；旧 FRS `49375195860` 已由 GPT 独立核验为 FAILURE（157 passed / 1 failed，失败为 Embedded roundtrip 面板遮挡），不等待、不取消、不再记 CI_PENDING。
- **当前门禁基线**：GPT 独立核验 `17b298b71` 的 FRS `49461143326` 六个 Job 全部 SUCCESS（nav1 158 / nav2 156 / nav3 148 = 462/0；Push/PR 合计 37/37）。GPT 已实际查看 Artifact `16842998114`/`16842698514`/`16842748414`：Embedded 确认基础视觉通过、终态通过；SPA 确认结构保留；ZIP 保持；素材库列为下一阶段重点；母模型评测需真实非空/多模型/预测框/多页截图。该基线可作为软件门禁；其后 `b163d9d42`/`6d9dcd4f1`/`5125db3ed`/`a29c37326` 的精确 CI 仍需单独收口。
- **P0 Embedded 转池撤销遮挡**：根因是转池回执面板按产品设计保留并覆盖右侧检查器，原测试直接点击被遮挡的检查器按钮；回执结果阶段缺少稳定关闭入口。已在真实转池结果中保留“撤销本次转出”回执，并补“关闭回执”按钮；测试按正常流程校验回执、显式关闭面板，再点击“撤销原转池”，真实撤销请求成功、负样本成员移除、GT 保持原状态。未删除合法回执、未用 force/z-index/sleep。
- **P0 终态展示**：`annotationTaskView` 对 SUCCEEDED/PARTIAL_SUCCESS/FAILED/CANCELLED/BLOCKED 终态优先使用最终状态，屏蔽残留 `APPLYING_REVIEW` 主提示；任务详情弹窗将“当前处理”改为“最终状态”，终态显示“任务已结束 · 失败 N 张”，并把进度口径改为“已处理（含失败） / 总计”，避免 100% 被误读为成功率。
- **P0 Embedded 确认操作**：Embedded 结束整批不再只靠浏览器原生 confirm；工作台提供 Vue 确认弹窗，与 SPA 统一使用已正式入库/已采用待提交/未决候选/已拒绝/生成失败五项统计（缺失显示未知，不填 0）和“不是仅通过已选”说明；打开时焦点落到取消按钮，Tab 在取消/确认间约束，Esc 取消并返回结束整批按钮；确认后通过原 Legacy Owner 执行，Legacy 宿主仍保留原 confirm。新增真实截图 `embedded-ai-review-finish-workbench-1280x720.png`、`embedded-ai-review-finish-confirm-1280x720.png` 与最终结果截图。
- **P1 视觉批次**：`MigrationCenter` 去除与 Shell 重复的 h1，改用隐藏 JSON 诊断、中文任务状态、设计 Token 和长 ID 安全布局，新增 `migration-center-1280x720.png`；`TrainingPresets` 去除重复 h1，保留只读/并发回执；`MotherModelEvaluation` 历史状态改为带色调状态标识并本地化时间；`AiTasks` 错误/文件列增加截断提示并替换硬编码颜色；`MaterialUpload` 与 `UploadTasks` 硬编码颜色改回共享 Token；`ConversionDetail` 的任务/持久状态和转换时间改为中文标签/本地时间，API 值保持原样；SPA 结束整批五项统计改为单行对齐，审核修订/待落定技术依据进入折叠诊断，不删除安全合同；Embedded AI 审核工作台的局部硬编码色值改回共享 Token，保留其桌面覆盖层布局；`MaterialLibrary` 将批量区改为可折叠紧凑行、取消整卡淡蓝选中填充、收紧辅助信息层级、放大首屏图片框，并增加 1280×720 非空截图；`PublicNegativePool` 与素材库对齐选中态（不再整卡淡蓝）及 3:2 图片框，保留原成员/冻结/恢复合同；`AiCreate` 素材选择卡同样改为边框/轮廓选中态，不再整卡淡蓝，保留原冻结/排除/恢复回归；`NegativePool` 与训练选材 `TrainingMaterials` 的图片选择卡同步取消整卡淡蓝填充，保留原选择/引用/回执合同；`NativeTrainingReport` 压缩 Val/Test/版本保存指标区的间距与内边距，并用左边框和虚线缺失面板区分最佳、最终与整组缺失状态，指标/血缘/缺失合同不变；`ScenarioValidation` 任务表为长任务 ID/模型/批次/结果增加有界截断提示，操作列五类入口改为可换行分组，状态表与 A/B 侧标题改为中文展示（原始 API status 仍用于所有禁用/动作判断），保留全部原操作与接口；`ConversionDetail` 将“业务概况与进度”“质量准入与验证”“转换产物”与“技术诊断”分层，源模型身份保留在主层，Manifest/执行证据折叠、日志和参数明确标注技术诊断；不删除日志与诊断能力；`TrainingPresets` 将同一阶段的参数按训练基础/训练控制/优化器与学习率/数据增强/资源与调度分组，真实参数、默认值、管理员 allowlist、并发冲突与只读态不变；`ChangLianData` 产品/版本/权重 ID 行改为单行省略并保留完整 title，避免长 ID 撑高表格行；`ConversionHistory` 任务 ID、产物清单和诊断行改为单行省略并保留完整 title，长列表不再撑高行；`StorageManagement` 存储源地址/Bucket 行改为单行省略并保留完整 title，生命周期表的项目/逻辑量/采样范围增加有界提示；`TrainingEnvironments` GPU/错误列和母模型结构列增加有界提示，安装/资产/权限合同不变；`ServiceNodeCard` 节点 ID 单行省略并保留完整 title，节点地址增加完整 title，心跳/能力/Worker/GPU 证据展示不变；`ModelDelivery` 交付标题和资产文件名允许任意长词换行，避免长名称挤出交付卡；`AiTasks` 任务名/任务 ID 单行省略并保留完整 title，失败证据/文件名继续有界提示。共享 `MaterialPreview` 的中性画布/失败提示/缩放按钮背景和边框改回共享 Token，统一标注框绿色与白描边保持原样。并新增 `public-pool-*`/`pool-*` 截图收集。对应本地测试 6 passed（migration-center、training-presets ×3、ai-tasks、native-mother-model-evaluation）；上传页面定向 1 passed；上传任务中心 1 passed；转换历史 8 passed；SPA 结束整批 1 passed；Embedded 结束整批 1 passed（18.8s）；负样本池 gallery 1 passed（11.9s）。
- **PC 矩阵**：测试扩展到 12 条主路由 × 4 视口（新增迁移中心、训练策略、存储管理、畅联云数据，均复用已有侧栏几何与滚动重置）；本地真实 Chrome `pc-layout-matrix` 通过（含创建弹窗关闭后的焦点回退断言）。真实 125%/150% Browser Zoom 仍无受支持的隔离控制机制，保持 `NOT_VERIFIED`，未用 CSS zoom/deviceScaleFactor 冒充。
- **CI 里程碑**：`5c9048359` FRS `49443771839` SUCCESS（P0 回执关闭+真实撤销、终态展示、相关单测/浏览器）；`96a479efd` FRS `49449096278` SUCCESS（视觉页批次）；`e4258c5d4` FRS `49449718524` SUCCESS（截图 glob/权限核对）；`5d5727934` FRS `49454532445` SUCCESS（PC 路由与转换详情）；`02f8c11cb` FRS `49456309663` FAILURE，实际失败为 frontend unit 中 3 组 app.js source-contract 断言（期望完整保留 `completeAiReview60=async mode=>` 入口；不是新业务断言失败），现已用独立 `completeAiReview60Confirmed` 包装恢复原签名并保留确认语义，相关 29 tests passed；`02f8` 失败保持 FAILURE，不把它写成通过；`0bb55c55a` FRS `49474171626` SUCCESS（训练报告指标层级压缩批次）；`5fcb3a8ef` FRS `49475974285` SUCCESS；`40d0d3ee4` FRS `49485086352` SUCCESS（模型交付截图批次）；`2a1f32758` FRS `49494716040` FAILURE（nav3 `row-action-menu.spec.mjs:31`），`5ee9dd082` FRS `49498203845` FAILURE（nav2 `quality-detection-workbench.spec.mjs:37`）；两者本地定向复跑分别 3 passed / 1 passed，失败点与本轮 Scenario/Conversion/TrainingPresets 改动无直接关联，但仍保留失败记录，不以本地通过覆盖。其后提交的准确 Run 尚待收口，最新 SHA 不记 `CI_PASS`。
- **VUE-30 清册复核（保守口径）**：保留正式关闭 **G01.1**（provider/撤权/项目 ACL）与 **G12.2**（部分成功/CAS/失败项恢复/Embedded 转池撤销），累计 **16/42**。G01.1 依据：同名不同 provider 会话隔离、logout 跨续租吊销、直接 API 拒绝（auth 28 passed）及跨项目/跨 actor 读写 404（`test_ai_review_workbench.py`），均在 `17b298b71` 37/37 Workflow SUCCESS 范围内；G12.2 依据：17b/6d9 FRS 全绿、SPA/Embedded 结束整批、CAS 409、失败项恢复、真实转池/撤销/原回执、逐图补审限制。**重新打开 G12.4、G15.1 为关闭候选**：G12.4 独立 Vue 真实 Worker/ACK 已通过，独立原生入口为 `/projects/:projectId/ai/cleaning`，但 `catalog-preview-runtime.js` 未挂载清洗页、Embedded 清洗的 `N/A_BY_DESIGN` 仍待产品确认；G15.1 公共 PT 首训与继承链通过，但合法专属 PT 的真实首训/权重授权初始化证据未收齐，仅服务端 72 项资格/范围准入口径不足。G18.1/G03.1/R21 仍需视觉/缩放证据，G05.2 为 F、RC.2 与真实硬件为 E。
- **VUE-30 原四项关闭映射**：
  - **G01.1 — CLOSED**：provider 独立会话、logout/续租吊销、直接 API 拒绝、跨项目/跨 actor 读写 404；auth 28 passed，17b 37/37 Workflow SUCCESS。三宿主共享同源会话/API guard，未发现宿主专属认证差异。
  - **G12.2 — CLOSED**：SPA/Embedded 结束整批、CAS 409、失败项恢复、真实转池/撤销/原回执、逐图补审；17b 六 Job 全绿 + 6d9 FRS SUCCESS。
  - **G12.4 — 关闭候选**：`cleaning-real-worker-receipt.spec.mjs` 的“部分失败保留成功证据并重试”和“确认 ACK 丢失按原回执核对”两项已在独立 Vue 真实 Worker 通过；`/projects/:projectId/ai/cleaning` 为原生独立工作区。但 `catalog-preview-runtime.js` 未挂载 Embedded 清洗页，`N/A_BY_DESIGN` 需产品正式确认；不把独立工作区覆盖当作 Embedded 三宿主通过。
  - **G15.1 — 关闭候选**：公共 PT 首训与继承训练链由 `mother-model-training-chain.spec.mjs` 真实链覆盖，`17b298b71` 六 Job 与 `0bb55c55a` 六 Job 全绿；合法专属 PT 仅由 `tests/api/test_mother_model_preinstall.py` 72 项覆盖资格/范围/训练选项准入，未见合法专属真实权重首训、PREPARE 与初始化回执的同等浏览器链，因此不关闭专属 PT 首训。
- **VUE-30 剩余 26 项保守分类（不改变关闭口径）**：A（功能未实现）0；B（当前已证实且未修复的真实缺陷）0；C（技术/定向证据已具备，仍缺最终跨宿主、权限、复验或精确 SHA 收口）14 项：G02.2、G03.1、G05.1、G06.2、G08.1、G10.2、G11.1、G12.4、G14.1、G15.1、G17.2、G19.2、G20.1、RC.1；D（只需人工视觉或真实缩放验收）4 项：G09.1、G18.1、R21.1、R21.2；E（外部硬件、现场或独立授权阻断）7 项：G04.1、G21.1、G21.2、G22.2、G23.1、G24.1、RC.2；F（明确延期）1 项：G05.2。合计 16 已关闭 + 26 未关闭 = 42。此分类只用于下一步取舍，不把 C/D 写成通过。
- **VUE-30 C 类剩余缺口（按原合同，不机械加测）**：G02.2 质量失败恢复/权限与三宿主组合仍缺；G03.1 独立 Vue 版本备注/回退/引用保护已过，Embedded 算法版本未挂载，三宿主口径待产品确认；G05.1 母模型同图历史/取消/CSV需核三宿主，母模型评测未挂载 Embedded；G06.2 部分删除、冻结计划与正式成员读回仍需 Embedded/组合证据；G08.1 ZIP 同源比较、跨账号未知确认与无 Web Locks 仍需组合证据；G10.2 跨页队列与迟到读取需 Embedded 标注宿主（当前独立原生路线）；G11.1 参考图仅记录，真实模型消费无证据；G12.4 独立 Vue 真实 Worker/ACK 已过，但 Embedded 清洗未挂载，`N/A_BY_DESIGN` 待产品确认；G14.1 标签跨页合并、批量修复原回执仍需证据；G15.1 公共 PT 首训/继承已过，合法专属 PT 真实首训/权重授权初始化未收齐；G17.2 真实日志/attempt 已过，实时偏移与 Legacy/Embedded 实景仍缺；G19.2 取消/原回执已过，非法 Test 拒绝仍未覆盖；G20.1 难样本部分采纳 UI 与冻结/排除证据仍缺；RC.1 最新精确 SHA 的 Push/PR/P1Z/PC 门禁仍待回执。没有以此列表降低原关闭条件。
- **VUE-30 三状态（当前）**：**SOFTWARE_ACCEPTANCE = IN_PROGRESS**（正式关闭 16/42；A=0、B=0、C=14、D=4、E=7、F=1；最新精确 CI 与 C 类证据待收口）；**PRODUCT_VISUAL_ACCEPTANCE = PARTIAL**（GPT 已目视素材库/公共池/母模型第二页等；本轮 ScenarioValidation 状态本地化、ConversionDetail 分层、TrainingPresets 分组待人工目视，R21 真缩放未全量）；**FIELD_ACCEPTANCE = BLOCKED/独立授权**（生产 OSS/新畅联、真实 BM1688、真实 Agent/SDK/GPU 与生产安全核心不得由软件绿灯替代）。
- **VUE-30 软件/现场拆分**：G21.1 软件子合同（转换创建/质量/数值/候选晋升/拒绝）与 G21.2（隔离 Artifact/OSS 夹具/Weight 原回执）、G22.2（权限/芯片字典/映射版本/读回）、G23.1（隔离归档/恢复/活跃引用/ACK）、G24.1（隔离环境目录/芯片字典/安装受理/原回执）可继续软件验收；真实 BM1688 板端、生产 OSS/新畅联、真实外部写入、生产存储、真实 Agent/SDK 硬件仍为 E。G04.1 的真实公共 PT 授权仍为 E，安全扫描/PREPARE 合同已有证据；RC.2 生产安全为 E，软件精确 CI 归 RC.1。上述软件子合同仍保留 C，不把软件证据写成现场通过。
- **VUE-30 真实 Chrome 缩放机制已恢复**：历史 `77148068` 与 `R19-migration19-PC-evidence.zip` 使用 `chromium.launchPersistentContext(...,{channel:'chrome'})` + `chrome://settings/appearance` 的 `chrome.settingsPrivate.setDefaultZoom(1.25/1.5)`，断言 `devicePixelRatio` 与 `innerWidth=1280/zoom`；现有 `native-zip-advanced.spec.mjs`、`training-wall-scale.spec.mjs`、`video-task-performance.spec.mjs` 保留该真实机制，且均在 `0bb55c55a` FRS `49474171626` 六 Job 全绿的受测清单中。不是 CSS zoom/transform/deviceScaleFactor。整站 12 路由全部在 125%/150% 下的矩阵仍未执行；R21 不关闭。
- **VUE-30 待产品裁决清单**：G12.4 Embedded 清洗是否正式标 `N/A_BY_DESIGN`；Embedded 未挂载的正式人工标注、母模型评测、算法版本/转换详情、标签治理等页面是否按“原生独立工作区 + Legacy 回退”验收（当前按原合同不把未挂载当通过）；AI 全部失败记录导出接受 Legacy 兼容还是单独立项；通用只读角色/RBAC 为独立产品需求，本轮不虚构。
- **VUE-30 动作级 Legacy 复核**：独立 SPA `AiTasks.vue` 的创建、详情、审核、失败图片重试为原生；**全部失败记录导出**仍由 Legacy `exportAllAiFailures60` 提供（覆盖全部失败记录、格式与取消），`AiTasks.vue` 无对应导出入口，完整导出子动作标记 `LEGACY_REQUIRED`（仅该子动作，不是整个 AI 任务）。Embedded 宿主的 `AiAnnotationTasks.vue` 是只读目录预览，其创建/重试/完整导出都跳转原工作台；独立 SPA 与 Embedded 必须分开记录，若产品要求 Embedded 正常业务创建/重试，则仍属 `LEGACY_REQUIRED`/待产品挂载决策。其余检查项正常业务走原生或保留 `LEGACY_COMPATIBLE` 回退；“原完整自动标注/原工作台/原交付界面/原任务操作与验证”及未挂载 Embedded 页面不删除、不冒充接管。`AiAnnotationTasks.vue` 不用于判断独立 SPA `AiTasks.vue`。
- **G12.2 权限核对**：系统没有通用角色表；现有能力映射是“已验证会话 + 项目存在 + 操作者 username”。训练策略写入由 `MC_TRAINING_PRESET_ADMINS` 用户名 allowlist 控制，GET 返回 `can_edit`，前端只读账号禁用保存/恢复；`tests/api/test_training_presets_api.py` 证明无权限 PUT 返回 `TRAINING_PRESET_ADMIN_REQUIRED`（4 passed）。迁移中心同样使用显式 operator allowlist；素材/AI 审核对已验证项目用户当前是同等写权（`_material_governance_actor` 既有合同）。会话 provider 独立、logout 撤销、跨 manager 吊销由既有 auth 单测覆盖（28 passed）；逐图补审禁用整批由 `review_scope_policy` 测试覆盖。未新增虚构角色；完整“只读角色/跨项目/撤权”矩阵仍是部分完成。
- 本地验证：`node --test tests/frontend/annotation-task-view.test.mjs` 12 passed；三宿主 roundtrip 4 passed（含 Embedded 回执关闭后撤销）；Embedded 结束整批 1 passed（含真实 workbench/确认/最终截图、终态无“正在统一标签”断言）；SPA 结束整批 1 passed；视觉批次 6 passed；PC 12 路由矩阵通过（含焦点回退）；前端 build exit 0。
- **截图索引（按实际测试输出，最终是否进入 Artifact 以最新成功 FRS 的下载内容为准）**：
  - frontend `vue-catalog-preview-<sha>`：`migration-center-1280x720.png`、`ai-tasks-1280x720.png`、`gallery-1280x720.png`/`gallery-1440x900.png`/`gallery-390x844.png`（含选中态 `gallery-selected-1440x900.png`）、`conversion-detail-1280x720.png`、`training-presets-1440x900.png`、`mother-evaluation-result-*`（新增第二页 `mother-evaluation-result-page2-1440x900.png`）、`platform-*`、`evaluation-workspace.png`/`evaluation-report.png`、`real-backend-picker/preview/history/report.png`、`native-formal-annotation.png`、`scenario-validation-table-1280x720.png`、`model-delivery-1280x720.png`、`storage-management-1440x900.png`/`storage-archive-1440x900.png`/`storage-lifecycle-1440x900.png`/`storage-import-1440x900.png`、`service-node-agent-url-1440x900.png`/`service-nodes-1366.png`/`service-nodes-768.png`、`training-environment-probe-1440x900.png`；
  - browser `ai-annotation-ui-<sha>-shard-*`：`embedded-ai-review-finish-workbench-1280x720.png`、`embedded-ai-review-finish-confirm-1280x720.png`、`embedded-ai-review-finish-1280x720.png`、`embedded-ai-review-finish-per-image-1280x720.png`、`native-ai-review-finish-dialog-1280x720.png`、`native-ai-review-finish-final-1280x720.png`、`pc-create-dialog-*`、`upload-task-center-1280x720.png`、`materials-uploaded-*`、`public-pool-*`（含选中态 `public-pool-selected-1440x900.png`）、`pool-*`、`zip-*`。
  - 以上截图均为隔离真实 UI/真实后端或明确夹具，不把 Legacy 截图冒充 Vue，不把 SPA 内部嵌属性冒充 Embedded；人工目视仍 `VISUAL_NOT_VERIFIED`。
  - **已实际下载核验**：`6d9dcd4f1` 的 frontend Artifact `16844164252` 包含 `migration-center-1280x720.png`、`ai-tasks-1280x720.png`、`conversion-detail-1280x720.png`、`gallery-1280x720/1440x900/390x844.png`、`training-presets-1440x900.png`、`mother-evaluation-result-1366/1440/1920/390.png`、`platform-*.png`；shard-1 `16845247711` 包含四个 `embedded-ai-review-finish-*.png`；shard-3 `16844039861` 包含 `zip-mapping-*` 与 ZIP 映射截图；`a29c37326` shard-2 `16845591290` 包含 `upload-task-center-1280x720.png`；`b84f37bd8` FRS `49469916796` SUCCESS，shard-2 `16848071158` 实际包含 `pc-create-dialog-1280x720.png`/`1366x768`/`1440x900`/`1920x1080`；`87f89075c` FRS `49472037018` SUCCESS，frontend Artifact `16848216789` 实际包含 `mother-evaluation-result-page2-1440x900.png`，shard-2 `16848481651` 实际包含 `public-pool-1440x900.png`、`public-pool-gallery-1280x720/1366x768/1440x900/1920x1080.png`、`public-pool-gallery-collapsed-1440x900.png` 与 `public-pool-stale-reload-1440x900.png`；`0bb55c55a` FRS `49474171626` SUCCESS，shard-2 `16850421623` 实际包含 `training-report-nonempty-1280x720.png`；`5fcb3a8ef` FRS `49475974285` SUCCESS，frontend `16853201058` 实际包含 `scenario-validation-table-1280x720.png`，shard-2 `16853590502` 实际包含 `public-pool-selected-1440x900.png`。`a4bdcd753` 起的 `gallery-selected-1440x900.png` 与未下载的后续截图仍需最终 Artifact 下载核验。
  - **截图元数据口径**：`gallery-*`/`mother-evaluation-result-*`/`public-pool-*` 为独立 SPA，数据为 HTTP 夹具或真实隔离后端（母模型为 25 张/双模型/实际检测框夹具，非模型准确率验收）；`training-report-nonempty-1280x720.png` 为隔离 Linux 真实 CPU 训练链；`embedded-ai-review-finish-*` 为 Embedded 工作台真实 worker 夹具；`pc-create-dialog-*` 为独立 SPA 创建弹窗夹具；`scenario-validation-table-1280x720.png`、`conversion-detail-1280x720.png`、`training-presets-1440x900.png`、`model-delivery-1280x720.png` 为独立 SPA HTTP 夹具。除文件名含 `zoom` 的 ZIP/训练列表/视频截图外均为 100% 视口；真实 Zoom 截图使用 `chrome.settingsPrivate.setDefaultZoom`。构建 SHA 见对应 FRS/Artifact 记录，未下载的后续截图保持待核验。
- 待办：VUE-30 的 C 类证据、G12.4/G15.1 剩余条件、最新精确 CI/Artifact、GPT 人工目视、R21 整站真缩放。

## 2026-12-15 · VUE-MIGRATION-28 独立审计整改（P0 专项）

- 基线：远端 `a7cd63700`，PR #18 Open Draft，VERSION `42.24.592`；四份受保护未跟踪文档 SHA 未变。
- **P0 托管证据已闭环**：`96cdbe76c` 的 FRS `49365209589` **整体 SUCCESS**。nav2 `151923099040` 156 passed（9.4m），日志实际出现 `[35/156] native-ai-review-finish.spec.mjs`；nav1 `151923098880` 158 passed（7.7m），日志实际出现 `[102/158] embedded-ai-review-finish.spec.mjs`；frontend `151923098945` SUCCESS。Artifact `16798940534`（shard-1 3.6MB）实际包含 `embedded-ai-review-finish-1280x720.png`，`16797749422`（shard-2 2.2MB）实际包含 `native-ai-review-finish-dialog-1280x720.png` 与 `native-ai-review-finish-final-1280x720.png`。未新增 Workflow。
- **P0 异步与恢复边界**：结束整批的 submit/verify/apply/reject 现在在每次 await 前捕获任务 `scope`+`generation`；旧任务回执只能清理自身匹配记录，不能更新新任务 task/notice/error/候选列表。轮询已有同一 guard。
- **跨 Tab/损坏记录**：删除恢复记录前在导航锁内比对 digest/request_id；损坏记录记住原始 raw 值，只有仍是同一 raw 时才允许清除，不能删除另一标签页的新合法记录。
- **安全上下文**：`navigator.locks` 或 `crypto.subtle` 不可用时提前禁用并显示原因，不再等用户点击确认才报错。
- **404 合同**：原回执 404 时显示“重试原提交（同编号）”，只重发同一 request_id/body，不创建新编号、不通过删除本地记录绕过未知结果。
- **Embedded**：`AiReviewWorkbench` 增加结束整批（复用原 Legacy 审核 Owner 的 `/decisions` 与 TaskRepository 终态）与直接“撤销原转池”；逐图补审按 items 的 `review_scope_policy` 禁用整批。新增真实隔离测试证明实际落定 `PARTIAL_SUCCESS`、`gt_committed=1`、`failed=1`，并断言同一 Embedded 宿主在 per-image 任务上结束整批按钮 disabled；roundtrip 另证明 Embedded 直接撤销原转池后真实负样本池成员被移除且正式 GT 框保持为空。
- **cleaning ACK 定点**：bfc 失败 trace 证明 POST 实际到达服务端并返回 200，浏览器响应被丢弃；但 UI 因 `task.status==='done'` 隐藏待核对提示，只剩 `Failed to fetch`。修复为待核对标记始终可见，仅在用户显式刷新且权威任务 done 后清除。历史失败 SHA 仍 FAILURE，不改写。
- **报告/PC**：报告指标改为紧凑三列矩阵并注明口径；最佳结果标注非最终/Test；截断 SHA 增加复制按钮。PC 矩阵在每条主路由验证侧栏收起/展开、溢出与主内容边界；创建弹窗增加标题关闭按钮验证。
- **其他页面**：算法版本详情的嵌套 `training_lineage` 不再显示 `[object Object]`，改为真实 base/execution/artifact 字段并截断长身份；训练任务资源与技术诊断中的任务/版本/Worker/资源长身份改用既有截断+复制合同（无 API 变更）。
- 本地验证：build exit 0；`native-ai-review-finish`+decision 2 passed；`embedded-ai-review-finish` passed；`ai-review-api-roundtrip` 4 passed（含 Embedded 直接撤销原转池）；cleaning lost-ACK passed；`native-ai-review` 6 passed（含跨任务迟到回执、同编号 404 重试、无跨标签锁提前禁用）；`native-training-report` passed；`pc-layout-matrix` passed（39.9s）；`model-browse` 2 passed；`training-tasks-native`+`native-training-actions` 20 passed；`model-evaluation-workspace` 4 passed。
- 待办：精确 SHA FRS 必须证明两个新测试实际执行并收集截图 Artifact；G12.2 Embedded 三宿主/角色矩阵、G18.1 人工目视、R21 真实缩放仍未关闭；其余页面仅做了源码核对，未做无价值的批量 CSS 改动。
- **人工验收清单（全部 `VISUAL_NOT_VERIFIED`，当前会话无图像输入）**：
  1. `96cdbe76c` Artifact `16797749422`（shard-2）：`native-ai-review-finish-dialog-1280x720.png` 与 `native-ai-review-finish-final-1280x720.png`，核对结束整批弹窗按钮/计数/取消路径、最终 PARTIAL_SUCCESS 与失败成员保留；
  2. `96cdbe76c` Artifact `16798940534`（shard-1）：`embedded-ai-review-finish-1280x720.png`，核对 Embedded 结束整批入口、无旧页面嵌套、同一业务字段；
  3. 最新成功 FRS 的 Artifact：`embedded-ai-review-finish-per-image-1280x720.png`（逐图补审禁用）、`pc-create-dialog-*` 与报告矩阵/溯源截图；需等该 SHA 的真实 Artifact 后再逐张确认；
  4. 人工在真实 Chrome 以 125%/150% 缩放复核 PC 矩阵、侧栏两态与弹窗滚动；R21 仍不因代码通过而关闭。

## 2026-12-15 · VUE-MIGRATION-27-R2 接续点（血缘根因、结束整批、训练 UI、PC 矩阵）

- 开工：远端 `8d9cef66c`，本地 `bf1a2d903`（handoff，已随本轮推送）；工作区干净；VERSION `42.24.592`；四份受保护未跟踪文档未改。
- 本轮提交：`803266c85`（P0-A 嵌套血缘精确断言 + 初始化回执/计划/409）、`8ea1024ee`（G12.2 独立 Vue 结束整批 + 丢 ACK 恢复）、`bb77ea381`（G18.1 报告紧凑化与嵌套溯源）、`969ff530f`（训练详情单一工具栏）、`9c331fa12`（训练创建第三步真实范围确认）、`b953e96a2`（PC 矩阵 ready 标记、弹窗纵向/底栏、侧栏不跳过）、`eb3c5c410`（接续/保留/动作矩阵文档）、`3d3951a91`（选择条文案与删除菜单断言）、`13e1eef60`（结束整批控件与选择面分离、逐图补审禁用、报告内溢出门禁）、`92bf4a5e3`（损坏恢复记录出口）、`c44dac04c`（质量中心读取失败重试）、`bfc5130e4`（12c 部分 CI 证据）。
- **P0-A 根因**：FRS 失败断言 `lineage.base_version_id` 是测试读错字段；`build_training_lineage()` 真实写 `lineage.base.version_id`，版本行另有顶层 `base_version_id` 投影。本轮未改后端，只改真实链：先打印第二归档诊断，再精确断言嵌套基座、版本行投影、`plan.source.base_version_id/sha256`、初始化回执 `status/source_sha256/plan_digest/task_id`；当前版本 DELETE 断言 409 `ALGORITHM_CURRENT_VERSION_DELETE_FORBIDDEN` 且版本仍可读。单测 13 passed，真实链 `CI_PENDING`。
- **G12.2**：真实隔离后端 + 真实 annotation worker 的 `native-ai-review-finish.spec.mjs` 本地 1 passed：取消确认不发 POST；确认后丢 ACK 只按原请求回执恢复（POST 计数仍为 1）；真实 worker 落定 `PARTIAL_SUCCESS`、`gt_committed=1`、`failed=1`；失败成员保持失败。Embedded 使用独立 `src/views/AiReviewWorkbench.vue`，尚无结束整批/转池撤销；三宿主与角色矩阵仍未关闭。
- **G18.1**：报告内重复标题移除；记录+计时合并紧凑双列；中文状态/时间和 0/缺失语义保留；SHA/ID 省略可完整选择；嵌套血缘按真实 Schema 展示。`native-training-report` 带嵌套血缘夹具 1280×720 通过；`training-tasks-native` + `model-evaluation-workspace` 19 passed。视觉 `VISUAL_NOT_VERIFIED`。
- **训练任务/创建**：详情单一工具栏（报告/刷新/更多 + 暂停/继续/插队/停止），删除记录入菜单且保留确认；结果态事实网格。创建第三步展示真实 Train/Val/Test、基座、参数和素材冻结引用。`training-tasks-native` 15 passed、`native-training` 18 passed。
- **R21**：`pc-layout-matrix` 改为路由 ready 标记，增加创建弹窗纵向边界与底栏可达、桌面侧栏不可跳过；本地 8 路由 × 4 视口 1 passed（25s）。真实 Chrome 125/150% 缩放无受支持机制，保持 `NOT_VERIFIED`。
- **CI**：`12c61e67a` 的 FRS `49348484778` **整体 SUCCESS**（prepare、frontend `151863095592`、nav1 `151863095516`、nav2 `151863095751`、nav3 `151863095529` 全部通过），覆盖 P0-A 嵌套血缘、G12.2 独立 Vue 结束整批、报告/任务/创建精修与 PC 矩阵。`9c331fa12` 的 Remote Training Runtime `49339730268` SUCCESS、FRS shard 2 `151831648753` SUCCESS。可人工目视的证据 Artifact：`vue-catalog-preview-12c…`（16790392168，sha256 `38dbb684…`）、`ai-annotation-ui-12c…-shard-2`（16789612521，`b69b8099…`，真实训练链/截图）、shard-1（16789676550）、shard-3（16790790949）、P1Z（16791551641）。`bfc5130e4` 的 FRS `49352468563` 为 156 passed / 1 failed：仅 `cleaning-real-worker-receipt.spec.mjs:62` 的删除确认丢 ACK 文本未出现；同一测试在 `12c` nav1 与本地隔离复现均通过，改动文件不涉及 cleaning，按 flaky 记录，bfc 保持 `CI_PENDING`。`92bf4a5e3` 的 FRS 仍未收口。
- 下一步：按精确 SHA 查 FRS shard 2 的真实训练链；若失败只看失败 Job/Artifact 的真实字段，不重复改后端。随后补 G12.2 Embedded/三宿主、G18.1 人工看图与 1280/1920 非空报告、R21 缩放能力；更新主台账关闭状态只能在证据齐全后。
- **待人工目视清单（全部 `VISUAL_NOT_VERIFIED`）**：
  1. `12c61e67a` Artifact `16790392168` / `16789612521` 中的报告与训练链截图：1280×720 与目标 1920×1080 非空报告，检查重复标题、双列事实、SHA 省略、中文状态/时间；
  2. 训练任务详情：单一工具栏、结果态事实网格、删除记录在“更多任务操作”内且确认可达（1366×768/1920×1080）；
  3. AI 审核：结束整批确认弹窗的已入库/已采用待提交/未决/已拒绝/失败计数，丢 ACK 后的原操作核验，终态部分成功；
  4. PC 矩阵 `pc-layout-*` 与 `pc-create-dialog-*`：12 路由 × 4 视口、侧栏两态、创建弹窗纵向边界与固定底栏、关闭后焦点回退；
  5. Embedded `AiReviewWorkbench`：当前无结束整批/转池撤销，不得用 SPA 截图代替；
  6. 真实 Chrome 125%/150% 缩放：环境无受支持机制，保持 `NOT_VERIFIED`。

## 2026-12-14 · VUE-MIGRATION-26 接续点（训练真值 + G13.1/G18.1）

- 开工：远端 `df147845`，本地 `e84b7861` 未推送提交已保留；四份受保护未跟踪文档 SHA 未变；VERSION 仍 `42.24.592`。
- 本轮提交顺序：`5569baf0`（P0-A 轮次真值 + P0-B checkpoint 绑定 + P0-C attempt 隔离）、`bfa4f735`（G13.1 fail-closed/坐标）、`13baff68`（G18.1 报告绑定 UI）、`9d216149`（Recorder 包装能力证据）、`64f488f6`（G18.1 真实浏览器报告流程）、`dd7250d5`（新测试纳入既有 Workflow）、`b870d16f`（报告截图纳入 Artifact）、`0edf7b9b`（模板版本读回 UI）、`2aca79e8`（归档读取重试）、`3f24fea4`（当前/历史 attempt 区分）、`73ba09e1`（final_eval 重写绑定 + 真实 CPU 合同）、`377bea0e8`（逐阶段重写绑定用例）、`64de065a2`（提示词库版本读回与拒绝删除 UI 用例）。
- 当前接续点（2026-12-14 晚）：Head `8d9cef66c`，28 个 Workflow 已触发（Release Regression、Final Validation、Remote、FRS 等）；`28b870dec` 的 Release Regression / Final Validation Hardening / shard 1/3 / frontend 均 SUCCESS，仅 FRS shard 2 训练链失败于 `training_lineage.base_version_id` 缺失，已由“准入 job 持久化 base/reference/effective 基座身份 + finalization 回退”双重修复。G15.1 托管链已真实完成首训、继承创建、全新独立 Test、第二训练并生成第二版本；剩余仅第二版本血缘断言、当前版本删除拒绝（服务端 409 已确认）、回退原回执。待 FRS `49313117637` 结果：通过即记录 G15.1 独立 Vue 证据；失败按 trace 修回退/删除。G12.2 独立 Vue 审核页缺“结束整批”入口（部分失败任务停留 AWAITING_CONFIRMATION），属产品级改动，待裁决；G19.2 取消+原回执已通过、非法 Test 拒绝以 API 选择测试为准。
- 历史 CI：最新 Head `213a75b40` 的 **28 个 Workflow 全部 SUCCESS（0 失败）**，含 Release Regression、Remote Training Runtime `49248601711`（真实 CPU）、Training Final Validation Hardening、FRS `49248591492` 六个 Job（真实训练链 + G18.1 报告 UI + G17.2 日志/attempt + G02.1 质量中心）、AI Annotation Recovery、Changlian Auth、Training Input Integrity。此前 `e113c0112` 亦 23/23 全绿。
- G02.1 **关闭（14/42）**：`overview-tabs.spec.mjs` 真实隔离后端 Chrome 验证总览与质量中心同一分母（3 素材/1 已标注 → 33.3%）、质量中心 `aria-valuenow=33`、素材下钻只含本项目真实文件并保留 material identity、跨项目不计入。G17.2 新增真实日志/attempt 证据（`执行尝试=1`、`重试自=未提供`、真实 Ultralytics 日志），三宿主实景仍缺，保持 PARTIAL。
- 中央归档绑定增加远端保护：远端 run dir 不在控制端本地时保留 worker 已记录的 `model_archive`/`best_metrics`，不用未绑定结果覆盖；本地普通/硬化路径仍由 finalization 计算校验。
- **G12.4**：真实 worker 新增部分失败（失败项原因/成功项证据/重试不伪造成功）与保留确认丢 ACK（刷新核对 done、单次 POST）两项，FRS `49254669156` SUCCESS；Embedded 未挂载清洗页，`N/A_BY_DESIGN` 待产品确认。
- **G12.2 独立 Vue 差异（待产品裁决）**：Vue 审核页可显示失败项并单独入库成功候选（`gt_committed=1`），但没有“结束整批”入口，部分失败任务停留 `AWAITING_CONFIRMATION`（`unreviewed=0`、`failed=1`）；Legacy 工作台可结束整批落定 `PARTIAL_SUCCESS`。新增入口属产品级改动，未擅自实施。
- **G12.2（Legacy 工作台，本地通过，待 CI）**：真实隔离后端 + 真实 annotation worker；混合任务显示 `待处理 1 张 / 失败 1` 与失败原因，成功候选单独入库；结束整批后 worker 落定 `PARTIAL_SUCCESS`（`gt_committed=1`、`failed=1`），失败成员不冒充成功。
- **G19.2（部分）**：真实隔离后端 + Chrome 取消 pending 母模型评测批次，UI 二次确认、取消回执 `cancelled:1`、刷新保持服务端原状态且不再提供二次取消；本地 18.4s 通过。非法 Test 拒绝仍未覆盖。
- **G15.1/G03.1（CI 待验）**：真实训练链新增“从第一版本继承创建并执行第二训练”，断言自动继承基座、无母模型、`base_version_id`、PREPARE 继承计划与第二版本 `training_lineage.base_version_id`；随后用算法库回退删除第二版本、恢复第一版本并核验 `rollback_and_delete` 原回执。首轮托管失败暴露继承默认“仅本算法新素材”，已改为通过“上一版本训练素材”复用冻结 Train 4 张。
- **G03.1（CI 待验）**：真实训练链新增版本备注写入/刷新读回与当前版本 DELETE 拒绝断言；回退需第二版本，仍未覆盖。
- **G01.1**：新增同名不同 provider 独立会话单测；撤权后读写 401 已有浏览器证据。
- G18.1 Artifact `16722064564` / `16729989532` 已下载核验：报告/恢复详情截图与五份 verified JSON 均在；`model_archive.best.identity=post_save_rewrite`、epoch=1、SHA/size 一致、`metrics_basis=archived_best_checkpoint_validation`、`metric_source=report`。当前会话模型无图像输入，截图未人工目视，视觉仍 `VISUAL_NOT_VERIFIED`，G18.1 待 GPT/人工看图后关闭。
- 本轮浏览器链捕获并修复三个真实缺陷：采样线程整体覆盖 summary；final_eval 回调未派发；硬化运行在 strip 后终止 worker 导致 worker 归档代码不执行。归档绑定集中于任务 finalization，覆盖普通与硬化两条路径。
- 视觉仍 `VISUAL_NOT_VERIFIED`：本轮未查看新截图，`training-report-nonempty-1280x720.png` 生成后需人工审计。
- 下一批优先级：等 `64f488f6`/`dd7250d5` 的 FRS、Remote Training Runtime、AI Annotation Recovery 结果；据实处理失败；随后按 G17.2、G10.2、G12.2、G12.4、G19.2、G20.1、G02.1、G02.2 顺序补三宿主浏览器矩阵；G04.1 仍待真实预训练夹具授权，G21 FP16 一致性保持 BLOCKED。


## 2026-12-14 · VUE-MIGRATION-24-PRODUCT-CLOSE 接续状态

基线 `725e727c`（其 Run 49128209474 六 Job 全 SUCCESS）。本轮推送：

- `cc96e600` 报告 best/final 分离：`final_epoch`/`final_metrics`/`metric_source`，最佳指标只取**记录的 best_epoch 行**而非最后一行；遥测按最新 `attempt` 隔离（`_latest_attempt_epochs`），重复 epoch 去重保留最后记录；0 值保留、缺失为 None；前端新增「最终 Epoch 记录」与最佳≠最终明示、缺失声明。
- `e426dcc8` 负样本证明前**服务端真实校验冻结 Test**（project/算法/基座/角色/五 revision/成员），并把展开成员写入摘要；`105522c9` 纳入既有训练 CI Job。
- `70811974` 24G：训练摘要以真实母模型名领衔（原始 `asset:` 引用降为独立技术行）、Embedded 步骤标题去重；任务详情把底部技术链接与重复停止入口收进「更多任务操作」，准备子任务 ID 改为数据行。
- `4f7b0f78` 报告「样本诊断」暴露已记录的评测计数（0 保持 0、缺失不虚构），并用正式评分器证明 FP/FN 样本身份（image_id、内容 SHA、GT/预测框、类别、置信度）。
- `10cc7cd5` 台账顶部状态统一 + Legacy 依赖分级表（A/B/C/D，未核实项如实标注）。
- `d3966e5a` **G04.2 关闭**（服务端 scope 证据：72 项 API 测试 + 真实 Linux 沙箱链路）。
- `63cf2b39` **G06.1 服务端合同证据**：120 成员 50/50/20 三次分页 + 跨页排除 8 名 + 精确读回 + revision 失配 409；G06.1 仍因 Embedded 宿主实景缺证保持 PARTIAL。

当前：已关闭 **8/42**（原 6 + G04.1 + G04.2）；剩余 34（G05.2 DEFERRED、RC.2 独立授权）。本地定向验证：`test_training_reader_views` 12、`test_training_evaluation` 40、`test_w10_negative_closed_loop` 27、`test_mother_model_preinstall` 72、登录 auth 26、`npm run build --prefix frontend` 双构建、`training-tasks-native`/`native-training`/`native-training-report` 本地 Chrome 通过。

下一步：等 `63cf2b39` 的前端 CI；随后按 24D/24E 补 Embedded 宿主与项目切换/角色证据；24F 需正式 best.pt 传递（未授权下载/重建，保持待办）；视觉仍 `VISUAL_NOT_VERIFIED`。

### 继续（同日第二轮：24A/24C/24G 追加）

- `d6aea25a` 训练曲线按阶段空态；`e8606386` 显示执行尝试/重试自；`8ebd4566` 遥测不可读时缺失态。
- `c8293090` 真实训练链新增断言：`metric_source∈{report,history}`、`result.final_epoch=1`、`best_metrics`/`final_metrics` 非空、`history_source=telemetry`、`evaluation_summary.status=succeeded&image_count=1`（等 CI 验证）。
- `709a5a19` G07.2 新增「停用分类保留另一合法关联」测试（`test_negative_pool.py` 44 passed）。
- `dd88784a` 修复真实缺陷：`DELETE /api/v35/prompt-templates/{id}` 原先无条件删除；现按活动 AI 任务冻结的 `prompt_template_id` 做有界只读核验，有引用 → 409 `AI_PROMPT_TEMPLATE_REFERENCES_ACTIVE`，超过 500 条活动任务 → 409 `AI_PROMPT_TEMPLATE_REFERENCES_UNVERIFIED`（fail-closed）；`tests/api/test_prompt_templates.py` 2 passed。
- `d03fa34f` 台账记录 G17.2 任务详情证据与真实后端实景缺口。
- CI 事实：`d3966e5a` Run 49134782369 六个 Job 全 SUCCESS（含真实训练链），验证了报告 best/final、评测计数与新 UI；后续提交在队列中。

### 继续（24B/24C 判定）

- G04.2 关闭（服务端 scope 证据 + Linux 沙箱链路）；G06.1/G07.2/G15.1/G17.2/G18.1 均保持 PARTIAL 并写明具体缺口（Embedded 实景、续用版本整链、真实后端 attempt/日志、样本诊断浏览器读回）。

### 继续（同日晚间：宿主证据复核与两项关闭）

- **G06.1 关闭**：核实 `training-picker.spec.ts` 的 `/picker-fixture` 通过 `preview.mountTrainingPicker` 挂载 **catalog（Embedded）构建**并由 Legacy 壳驱动，4 个跨页/联合/丢响应场景即 Legacy+Embedded 证据；独立 Vue 由 `native-training.spec.ts` 覆盖；配合 120 成员跨页冻结/排除测试与 PREPARE 实消费。此前「Embedded 缺证」判断已更正。
- **G07.2 关闭**：并发 revision、停用保留另一分类（新增测试）、跨算法拒绝 + 独立 Vue `public-negative-pool.spec.ts`（服务端真值分页、分类失败不渲染空池、300 分类含停用）+ Legacy/Embedded `negative-pool.spec.ts`（本地 5 passed/14.9s）。
- 累计 **10/42**。报告侧另修两处真实缺陷：终态 `final_epoch` 回退（`5d586643`）、`best_epoch` 从同一遥测补齐（`716847a2`，CI 已证实原为 `missing`）。
- CI 现状：代码侧最后全绿基线仍为 `d3966e5a`；`5d586643` 之后因 Runner 队列积压全部 `CI_PENDING`。下次会话第一步只读查询 `86762842`（或更新 SHA）的 nav2，确认 5 条链级断言。

### 继续（同日晚间第二轮：按既有正式证据集中收口）

本阶段再关闭 4 项，累计 **13/42**：

- **G07.1**：`Training Material Picker` Run 49139247280（`dd88784a`）SUCCESS（含 `test_negative_pool.py`/picker API/冻结选择合同与 20k/30k 专项）+ `44037dae` 链中公共池正式负样本进入 Train。
- **G16.1**：内容/SHA 别名拒绝 Test（`test_negative_pool_source_contract.py`、`test_training_create_payload.py`）、母模型类别顺序经 HTTP+PREPARE 冻结（`model_class_order=["water","fire","smoke"]`）、链上 TransferPlan SHA 与三段精确划分读回。
- **G19.1**：固定 Test `bundle_verified`、真实推理评分（非替身）、Embedded `report-detail.spec.ts` 的 FP/FN 有界分页与冻结预览身份、0 与「未提供」语义、`class_coverage.train_labels_without_test_positive`。
- **G06.1 / G07.2**（前一轮）：见上文。

仍 PARTIAL 的关键项与缺口：G15.1（续用已有版本整链）、G17.2（真实后端 attempt/日志三宿主）、G18.1（报告链级 best/final 断言待 CI）、G20.1（困难样本部分采纳 UI）、G10.2（Embedded 标注宿主为沉浸式独立路由）、G12.2/G12.4（Embedded 部分成功用例）、G02.1/G02.2（质量中心下钻与失败恢复的完整组合）、G03.1（真实后端版本备注/回退）、G05.1（母模型评测三宿主）、G01.1（角色权限矩阵）。

**待产品/GPT 裁决的口径问题（不以假设代替证据）**：`static/modules/catalog-preview-runtime.js` 的 Embedded 挂载清单只包含 workbench/配置中心/AI 任务/负样本池/素材库/训练任务/训练报告/节点/模型资产/转换历史/目录预览 + 若干弹窗（选材、AI 创建、导入治理、模型交付、转换创建、训练创建、AI 审核）。**正式人工标注、母模型评测、转换详情/算法版本、标签治理等页面当前不在 Embedded 挂载清单内**。因此这些编号的「三宿主」是否按「Legacy + 独立 Vue」认定，需要产品明确；本人未擅自降低标准，相应编号保持 PARTIAL。

## 2026-12-13 · VUE-MIGRATION-23-CLOSE-FINAL 接续状态

基线 `aa2d1348`（GPT 独立核验失败分片 2：PREPARE 之后仍是准备前断言）。本轮推送：

- `79b1cfc1` 修正 PREPARE 后父任务断言：按正式 READY 发布合同核验 stage=`queued`、capabilities 等于冻结 `target_required_capabilities`、resource_key 等于 `target_resource_key`、准备门禁已移除、`training.ready` 不可变回执与 activation 一致、`training_input_state=READY`；诊断 JSON 写入 `verified-training-input.json` Artifact。CI 结果：该链已越过 PREPARE 全部门禁，失败点前移到 `JSON.parse`。
- `e84c9e1d` 转换坐标合同：`auto_label.adapt_coordinates` 新增显式 `clip="clip"`（默认仍为 `reject`，AI 候选路径语义不变），检测验证允许合法画布边缘裁剪并报告 `coordinate_clipping`，完全落在 padding、反向、零面积、非有限值、错误 scale/padding 仍拒绝；`numeric_consistency` 输出 `coordinate_clipped` 与 `original_coordinates.clipped`。
- `bd532829` 负样本证据改为服务端消费冻结引用：`negative-preview`/`confirm-negatives` 接受 `train_selection_ref` 并在同一 `selection_context` 围栏内展开，摘要绑定展开成员与引用；前端不再分页物化 2 万级成员，`selectionMemberIds` 已移除。
- `4840a41c` `training_metrics.resolve_resources` 的 `[资源决议]` 诊断改走 stderr，避免污染机器可读 stdout；浏览器链改为读取 stdout 上最后一个 JSON 文档。
- `1c47d683` 正式训练证据改写成真实文件 `verified-training-archive.json`（含 build_sha、报告身份、评测身份）并纳入 shard-2 Artifact；`remote-training-runtime.yml` 增加冻结引用负样本合同的两个定向用例与 `training_material_picker_api.py` 路径触发；`frontend-runtime-stabilization.yml` 归档该证据文件。
- `65b45484` 真实缺陷修复：训练完成后正式盲测若以小于正式下限的推理尺寸记录，报告构建抛 `evaluation predict_imgsz is invalid` 并让整条训练任务 `FAILED`。现将下限收敛为 `training_evaluation.FORMAL_BLIND_EVALUATION_MIN_IMGSZ = 128`，`train_worker.py` 与 `checkpoint_validation_worker.py` 的盲测推理与回执统一提升到该下限（不再让已成功训练因小尺寸评测失败），并新增边界回归。

验证边界：坐标合同与冻结引用消费 `LOCALLY_VERIFIED`（`tests/unit/test_annotation_coordinate_contract.py` 64 项、`tests/unit/test_conversion_numeric_consistency.py` 50 项、`tests/api/test_w10_negative_closed_loop.py` 25 项、`tests/unit/test_training_evaluation.py` 39 项、`frontend/tests/native-training.spec.ts` 18 项、`npm run build --prefix frontend` 双构建）。**23B 正式编排已闭环**：Run 49125802458（SHA `44037dae`）`browser-navigation (2)` SUCCESS，真实 PREPARE → 真实 CPU 训练 → 版本/best-last SHA256/`verified_models` → 正式报告曲线 → 固定 Test（`bundle_verified`）全通过；同 SHA `Training Input Integrity`、`Remote Conversion Runtime`、`Task Runtime Truth`、`frontend`、nav(1)(3)、P1Z 均 SUCCESS。G04.1 已按原标准关闭；G18.1 因样本诊断显式断言缺失保持 PARTIAL。FP16 继续阻断，BM1688 保持 `HARDWARE_PENDING`。

## 2026-12-10 · Sophon BM1688 数值与模拟器

- Legacy 转换日志可为有正式回执的补充候选提交 3 至 6 张独立诊断图。现有数值验证上传入口以 promote_sophon=true 创建同一个 MODEL_CONVERSION Owner 的新任务，重新核验候选、合成输入与真实图片后封存推广证据。原始 TOP 官方失败与 0.99,0.99 保留，硬件状态仍待现场证据。
- 已验证正向链路：真实 Worker 入口、Manifest、正式 Artifact、隔离存储上传及新畅联测试替身读回。生产 SDK、图片覆盖和板端为 FIELD_PENDING。继续沿用相同摘要和同一项目版本，旧任务没有正式候选回执时不可直接晋升。

- 本机 Sophon 的 ONNX 续转沿用转换创建 API。原失败任务需有新版本 Worker 写出的 ONNX 检查点，带新 request_id 和 params.sophon_resume_onnx_from 创建新任务。Worker 复核原 attempt、项目源版本、源摘要、参数、SDK 及检查点文件摘要，并重新执行 ONNX Checker/Runtime 验证。MLIR、BMODEL 续验和候选正式晋升仍未接线。

- TPU-MLIR 1.30.2 的 TOP 补充路径保留官方失败和 0.99,0.99 容差。仅接受完整官方重放确认的唯一最终类别概率失败张量，绑定源 ONNX、TOP MLIR 及权重、输入和 SDK 工具。五组确定性输入通过时仅可编译候选。
- 已确认 SDK 能力时，BM1688 常规输出检查采用 model_deploy 编译及 TPU IR 验证、独立 model_runner、独立 SDK 数值比较。保留厂商该阶段原默认容差。全中间层选项继续走原路径。
- Linux 阶段日志实时追加，阶段超时先确认执行范围退出，再保留候选摘要。补充路径候选始终保留在任务工作目录。独立源 ONNX 对 BMODEL、真实素材、恢复入口及板端仍待验证。未部署。

## 2026-12-10 · 母模型默认对齐阶段收口

- `f8242091307fc85f4172d377fad86542044bfb98` 已推送。定向 Python 61 项、前端摘要 2 项通过。首次母模型默认类别对齐和预览入参已落地。
- 真实 Legacy 创建、类别增减及真实训练仍待验收。完整元数据面板、重核验入口和训练报告界面暂缓。同类别重排继续受正式安全合同约束。

## 2026-12-09 · MM-TRANSFER（母模型智能迁移与继承训练）

**代码**：`8bf40890`（Plan Owner）、`7393bbba`（真实 Tensor 迁移适配器）、`ef112053`（正式训练链路 + 初始化回执）、
`4909e278`（Legacy 计划预览与只读接口）。VERSION `42.24.592`；PR #18 Open Draft；未合并、未建 Tag、未部署。
- `platform_core/training_transfer_plan.py`：纯业务不可变 Plan（来源/目标身份、auto 策略矩阵、精确同名自动匹配、
  人工部分映射、摘要与篡改核验、公开预览），不导入 Torch。Plan 冻结进正式标签合同并随 payload 进入 TRAINING_PREPARE 复核。
- `platform_core/ultralytics_transfer.py`：`DetectionTrainer.get_model` 单一初始化 Owner；按 Detect 结构识别 `cv3`/
  `one2one_cv3` 各尺度末端 Conv2d 分类输出并从通用复制中排除；通用参数同键同形状复制；逐类别行迁移；未映射行保持
  新模型初始化；scratch 不复制任何来源张量；复制后用真实张量比对核验，失败即阻止训练。
- Worker：`--transfer-plan`/`--initialization-receipt`，核验 Plan 摘要与来源 PT SHA，经 `model.train(trainer=...)`
  执行；回执写入任务 Artifact 作用域 `model-initialization.json` 并在 job.json 投影摘要。远程 Agent 从 payload 取出
  同一 Plan 写入本次工作目录并传参（不重算、不替换、不用 Web 绝对路径）。
- 已确认真实结果（yolo11n/CPU）：80→person = mapped_transfer/BIAS_ONLY（分类卷积宽度随 nc 变化，不伪造 FULL_ROW）；
  80→person,fire,smoke = 1 映射 + 2 新初始化；80→fire,smoke = reset_class_outputs；2→2 同名 = full_inherit/FULL_ROW；
  2→2 换序 = mapped_transfer 且行正确换位；真实 1 epoch/2 batch CPU 训练通过，best.pt 重载 nc=2、names=[人员,明火]。
- **未完成（PARTIAL，勿当成已交付）**：表单内人工映射编辑/确认交互、任务详情初始化报告面板、Vue 入口、
  远程 Agent 回执回传的端到端验证、旧版 Agent 兼容拒绝的实际部署验证。
- **FIELD_PENDING**：生产 A800 真实 GPU 迁移与现场训练；未在生产验证。


## 2026-12-09 · TRAIN-CREATE-P0-CLOSE（重量级环境核验移入正式准备 + 指纹分块）

**代码**：`TRAIN-CREATE-RUNTIME-CLOSE` / `SCALE-CLOSE` / `REGRESSION`。VERSION `42.24.592`；PR #18 Open Draft；未合并、未建 Tag、未部署。

**先把上一轮报告的表述纠正**：上一轮写“父 Task 已经在重量计算前落库”并不准确。真实顺序是：

- **Task 落库前的同步工作**（全在 `_enqueue_explicit_training_locked` 内、task 锁内、HTTP 线程上）：算法/版本身份解析、高级标签合同、`resolve_training_split`（Selection 读取 + 负样本成员/资格/内容别名 + 历史排除）、母模型冻结与安全核验、请求身份计算、批量背景确认指纹、正式素材来源准入（`assert_material_input_admission`）、版本退役预留、Selection 提交、Payload 发布，最后才 `TaskRepository.create`。
- **Task 落库后的工作**：Job 投影、`trainprep_*` 子任务创建、版本准入完成、HTTP 202；之后由 TRAINING_PREPARE 在 Worker 侧执行素材/标签合同冻结、母模型资产复核、数据快照、正式训练输入 READY。
- 因此“受理很快”来自**减少落库前的重复计算**，而不是把落库前工作搬到后台；本轮才把**重量级运行环境导入**真正移出落库前路径。

- 重量级运行环境核验整改：新增单一 Owner `platform_core/training_runtime_check.py`（`require_training_interpreter` 轻量身份检查 + `verify_training_runtime` 真实导入 Torch/TorchVision/Ultralytics/YOLO）。`admission_mode=background` 创建只做轻量解释器身份检查；真实导入在 `TrainingPrepareHandler.run()` 内、昂贵输入工作之前执行，失败即 `BLOCKED_BY_ENVIRONMENT` + `TRAINING_LOCAL_RUNTIME_UNAVAILABLE`，父任务保持 `training.input.ready` 不可领取。`admission_mode=synchronous` 保留原有同步即时报错。上一轮新增的解释器身份缓存已**整体删除**（不再用“同一解释器文件”证明依赖树完好）。
- 指纹规模安全：`MaterialRepository.consume_many()` 单连接、400 行有界分块；`training_background_selection_fingerprint` 改为按块增量摘要，避免单条 `IN` 绑定全部 ID 与整批 payload 驻留内存。摘要字节不变。
- 复现工具：`tools/benchmark_training_create.py`（隔离临时目录、真实 POST、真实 Owner，支持 300/20k/30k/200k 库与负样本 SQL before/after 预算基准）。
- **验证（LOCALLY_VERIFIED）**：见本轮报告；真实 Chrome 与既有 CI 分别覆盖前后端合同。
- **未验证**：生产 A800 现场性能 `FIELD_PENDING`；生产回归只看准确 SHA 的 GitHub CI。

## 2026-12-09 · TRAIN-CREATE-P0（训练创建性能与受理体验专项）

**PG 收口（`56886739`）**：上一批为防跨 Provider 误读而整体拒绝 PostgreSQL 项目创建训练，导致
`test_full_input_freeze_12_pg_handler_run` 真实 CI 失败，已删除该整体阻断。创建路径的素材读取统一走
`open_material_repository`（含基准复用与补数据候选集三处），负样本由 `open_negative_pool` 按 Provider 分派；
新增 `PostgresNegativePool.restricted_identity()`（集合化、项目限定、payload 活跃语义）与
`PostgresMaterialRepository.consume_many()`、`PostgresAnnotationRepository.record_digest()`；`scoped_member_ids`
补活跃语义。PostgreSQL 覆盖在既有 Storage Cache Governance 的 PG Job 内新增，本地无 PG 环境不作通过声明。

**代码**：`746237f4`（探测 + 三处实测热点整改）。VERSION `42.24.592`；PR #18 Open Draft；未合并、未建 Tag、未部署、未改 VERSION。
- 探测：沿用既有 `performance_diagnostics`，新增 `training.create.*` 阶段计时（lock_wait/lock_hold 与各准入阶段）及选中素材数量；lock 生命周期未变。
- 实测根因（真实 POST，20k 冻结选择 + 2k 公共池）：整改前 15 分钟未完成；堆栈 + `EXPLAIN QUERY PLAN` 定位 `negative_pool.restricted_identity()` 内容别名 `EXISTS` 对每个候选全表扫描 materials。
- 整改：别名改为一次集合化摘要 + 候选探测（>15000ms 中止 → 75ms）；`scoped_member_ids` 从成员表驱动并在无算法关联行时早退；批量确认指纹改为整批一次素材读取（摘要字节不变，1535ms → 1105ms）；`check_ultralytics_train_runtime` 按解释器身份（路径+大小+mtime）有界复用成功结果、并发合并、失败不缓存。
- 受理耗时（真实 POST，含 TASK/Job/TRAINING_PREPARE 全部落库）：300 张 543ms；20k 3.64–3.77s；30k 4.90–5.21s；首进程首次本机运行时核验 +4.7s（冷缓存 20.3s）仅一次。
- **验证（LOCALLY_VERIFIED）**：`test_training_request` 89 passed / 5 skipped；负样本各套 88 passed（2 例为跨模块顺序依赖的既存失败，已在干净 HEAD worktree 复现）；split/diagnostics/payload 49 passed；真实 Chrome `training-submit-lifecycle.spec.mjs` 35 passed；前端 `training-submit.test.mjs` 68 passed。
- **未验证**：生产 A800 现场性能 `FIELD_PENDING`；生产回归仅交准确 SHA 的 GitHub CI（`CI_PENDING`）；TC-04 结构性受理改造 `NOT_REQUIRED`（现有父任务 `training.input.ready` + `trainprep_*` 已满足目标）。
- **后续**：CI 失败只修本轮真实回归；生产只读诊断命令待 GPT 审核后再定；不重开转换/Manifest、MM-TRANSFER、MM-EVAL。


## 2026-12-09 · CONV-DELIVERY-P0-FINAL 收口

**代码**：`02630437`（修复按持久化阶段续跑、REPAIR_PARTIAL 需可信修复记录、依赖证据改由正式 Owner 读取）、`09c68a59`（Artifact 登记真实状态：registered/no_matching_artifacts/version_missing/version_retired/not_bound/failed，空列表不再算成功）、本批次（交付链路写入 job.json 并进入既有 history 投影、真实 Chrome 交付链路 spec、真实 Worker→Owner→Reader 端到端测试）。VERSION `42.24.592`；PR #18 Open Draft。

- 修复续跑：`repair_conversion_manifest` 由持久化阶段驱动，JOB_UPDATED 后可继续 Artifact 阶段；Artifact 失败保持 JOB_UPDATED 并可通过同一 repair_id 重试；记录绑定 project/algorithm/version/job，跨身份记录拒绝；已完成操作重放不写盘。
- 修复身份：仅当存在匹配的修复记录（同 job、producer bug 码、旧摘要=job 旧指针、新摘要=当前 manifest）且备份中确实含旧摘要时，才允许 `REPAIR_PARTIAL`；否则 `MANIFEST_JOB_MISMATCH` 转人工核验。
- 依赖证据：数值验证回执目录与 Artifact 归档/发布/Weight 绑定改由正式 Owner 读取，读取失败 fail-closed。
- 页面：交付链路写入 job.json，经既有转换历史投影到页面；`digest_mismatch`/登记失败/版本不存在显示为阻断，"未请求自动发布"显示为跳过而非失败，硬件始终显示未验证。

**验证（LOCALLY_VERIFIED）**：`test_conversion_manifest_audit` 27 passed（含 Manifest/job/JOB_UPDATED/ARTIFACT_RECONCILED 中断、同 repair_id 重放、跨任务记录、伪造记录、数值回执、已归档 Artifact）；`test_conversion_tasks` 10 passed；`test_conversion_delivery_chain` 3 passed（真实 deployment_worker + 真实 Artifact Owner + 真实 history 投影）；真实 Chrome `conversion-delivery-chain.spec.mjs` 5 passed。

**未验证**：真实 TPU-MLIR/BM1688 编译与板端 `FIELD_PENDING`；未执行生产历史任务 `repair --apply`。

## 2026-12-09 · NPQ-FINAL-A/B/C 收口

**代码**：`e5e3eedf`（转池版本绑定、pending 回执、全入口合同与浏览器回归）、`ad7ab116`/`a22de14c`（完成回执推进 owner revision、PostgreSQL 锁）、`4c1d4b3c`（PG 合成 annotation revision 触发器）、`1aebbd82`（U3 转池证据快照断言）、`ac476bcb`（PG 移出合同）、`58577d5b`（PG 仅 pending 回执可恢复）、`692ea264`（PG 读取公共池冲突过滤）、`a40ef2b6`（P2 显式算法范围）、`ca908a35`（Union 合同分离普通正样本与池负样本）、`ec7163ba`（BusinessFilter 透传池来源）。VERSION `42.24.592`；PR #18 Open Draft；未合并、未建 Tag、未部署。

- NPQ-FINAL-A：转池必须携带调用方核验过的 `annotation_versions`；缺失或版本已变化返回结构化 409，绝不清除未经确认的新 GT。成员回执先以 `gt_conversion_status=pending` 落盘，清理成功后同一 operation_id 回执更新为 completed 并附带原 version/digest/boxes 证据；SQLite/PostgreSQL 重放只恢复 pending 回执，普通无 GT 回执保持幂等。完成回执同时推进 owner revision，避免 U3 同 revision 内容漂移。`clear_annotations` 进入回执身份且严格布尔；旧算法入口、ZIP 文件夹/负样本入口统一走该合同；`annotation_transfer_evidence` 纳入 annotation 证据结构与 U3 列表。
- NPQ-FINAL-B：ZIP 负样本文件夹重试时按当前版本显式转池并可恢复；公共池默认项目范围，PG 读取补齐 annotated/labels 冲突过滤；训练选材只保留普通素材/公共池两个来源；上传确定后保留确认工作区以便稍后/清洗；困难样本改为分页选材弹窗；修复最新 CI 的五项浏览器失败（Vue 三来源断言、hard-sample 弹窗、上传文案、清洗工作区、公共池弹窗标题）。
- NPQ-FINAL-C：保留并验证历史 Snapshot 可信身份、实际继承版本历史 Train、真实 YOLO 空标签背景导出、普通素材百分比划分、公共负样本 Train-only、内容别名、视频来源、近重复证据、困难样本 GT 比较与误报漏报反馈闭环；未重复开发已存在能力。最终核验补两处 fail-closed（`07ce0644`）：`historical-train` 不再信任缺少 `snapshot_id` 的 Snapshot 工件；训练使用证据读取失败时全部行标记为不可复用并返回 `usage_evidence=unavailable`，不再把“无法读取”当作“无 Test 保护”。
- P2 收口（`66d9fdc4`）：公共池 Union 默认项目范围，m014 这类仅保留历史算法成员的已确认空标注素材属于合法公共负样本；显式 `negative_pool_scope=algorithm` 仍隔离，Train-only、m004/m013 正式资格拒绝与 SQLite/PostgreSQL 等价断言全部保留。

**验证（LOCALLY_VERIFIED）**：`test_selection_union_roles` 25 passed（池负样本与普通 person 正样本分离，任务负回执确认）；`test_training_material_picker_api` 60 passed；公共池/证据合同 9 passed；PG 合成 owner 的本地 U3 导出前后 revisions materials 7→8、annotations 4→5、negative_pool 0→2 且无同 revision digest 漂移；remote training 集成 31 passed；label mapping 65 passed；feedback 28、video 14、split 38、alias/snapshot 23、hard-sample/eval 66、frontend node 60。真实 Chrome：公共池/分类草稿+无算法 ZIP 2、negative-pool-members 4、material-workflows 上传 1、material-workspace 池入口 1、hard-sample 1、native-upload 正/清洗/负 3 passed。

**CI**：`e5e3eedf` 的 Remote Training Runtime、Label Normalization Contract、Frontend Runtime Stabilization 均 SUCCESS；Storage Cache Governance 暴露 U3 同 revision 漂移，已由 `ad7ab116`/`a22de14c`/`4c1d4b3c` 修复。`692ea264` 的 Storage P0/A/B/BC/P1 全绿，P2 由 `ec7163ba` 修复。`53b31b88` 的 Storage Cache Governance 仍为同一 P2 Union 旧断言失败（`d1243d79` 已修正 Reference，Union 断言由 `66d9fdc4` 修正），P3 未单独取得失败证据。当前最终 SHA `07ce0644` 的全部 Workflow 为 queued，**CI_PENDING**，未宣称通过。

**边界**：生产历史上传“1 张待核验”记录仍待现场核验；PostgreSQL 集成只由 CI 运行；Vue 公共池页面未全量迁移；A800/新畅联/BM1688 未操作。

## 2026-12-09 · NPQ 公共负样本合同与精度优化批次

**代码**：NPQ-01 `204149fa`（公共池合同）、NPQ-02 `77705202`（Legacy 公共池与训练选材）、NPQ-03 `178c8544`（普通上传与回执）、NPQ-04 `5e871452`（困难样本诊断）、NPQ-05 `327551f9`（继承版本历史 Train 复用）、NPQ-06 `7eb508ea`（真实 OpenCV 与来源/近重复证据）、NPQ-07 `5dfe68f4`（反馈分页与采纳闭环）、NPQ-09 `b589d5cb`（转池前原正式 GT 证据表，SQLite/PostgreSQL）、NPQ-10 `9ab7f597`（公共池草稿按钮可见性与空算法 ZIP 断言）、NPQ-11 `d1d0fff0`（清洗会话保留确认指针）。VERSION `42.24.592`；PR #18 Open Draft；未合并、未建 Tag、未部署。

- 公共负样本池改为项目级：算法关联不再排除候选或阻断移出；入池统一要求当前无正目标框，已标注素材需显式 `clear_annotations` 确认，确认后写 `confirmed_empty` + 空范围的新 revision，原标注留在追加变更日志；移除会显式清理旧算法附属关系并报告数量。
- Legacy 负样本池移除目标算法/目标范围控件，分类改为可选多选（任一命中、未分类、搜索、清空），筛选/翻页只更新图库与分页并保留跨页选择；训练选材只提供普通素材/公共负样本池，分类不再强制算法池；确认弹窗显示普通素材、公共负样本与待确认数量。
- 普通上传用途弹窗只要求素材用途；无标签普通素材与未分类负样本合法，默认不清洗，提供确定/确定并进入标注/清洗后继续；SUCCEEDED 回执按 manifest 结算，完成会话清理本地指针，PROCESSING/未知仍显示待核验。
- 困难样本使用冻结 version/snapshot 的 class_id→canonical 映射（显式 output_name 交叉核验，缺证据 fail closed），GT 只比较当前模型完整目标范围并持久化比较范围/实际推理参数；手动挖掘改为分页选材（最多 500 张），候选包含未标注与已确认背景。
- 新增继承版本历史 Train 读取：仅从实际 Snapshot 的 Train 成员出发，逐条核验当前内容摘要、正式 GT/目标角色、公共池身份与正式 Test 保护；训练选材弹窗可加入当前选择，正式冻结/Union 仍重新核验。显式选择沿用既有 2000 张上限。
- 评测可信度读取冻结 `video_task_id`、`near_duplicate_group_id`、`derived_from_image_id` 关系；新增真实 OpenCV 测试证明模糊分数、精确/近似重复候选与 OpenCV 缺失时的 fail-closed 行为；视频抽帧来源持久化由既有 video 测试核验。
- 线上反馈列表增加 (created_at,id) 游标与“加载更早反馈”，不取消 1–500 条不可变补样候选集合；AI 审核转池继续阻断正式 GT 混合场景。

**验证（LOCALLY_VERIFIED）**：NPQ 汇总定向 pytest 151 passed（公共池/来源合同/历史 Train/困难样本/反馈/真实 OpenCV/评测可信度）；此前各批另跑 negative pool 41、picker/contract/选材约 70、AI review 71、upload/clean 47、video 7、evaluation 176、frontend node 测试全绿。使用真实 Chrome + 真实隔离后端执行定向浏览器验收（先 `npm run build:app` 生成与 CI 相同的 Vue 包）：`target-negative-workflow` 公共池/分类草稿与无算法 ZIP 2 passed，`negative-pool-members` 4 passed，`native-upload-confirmation` 正样本 intent、清洗、负样本 intent/延迟回执 3 passed。PostgreSQL 集成与全量回归未在本机执行，交由准确 SHA 的 GitHub CI。**CI_PENDING**；生产 A800、真实新畅联、BM1688 未操作。

**接续**：按本轮 push 的准确 SHA 查看 CI；`903916cc` 的真实浏览器 picker 已暴露并修复两处真实回归（草稿按钮被折叠、空算法 ZIP 字段断言），`9ab7f597` 待重跑。失败项只修为真实回归。未完成/边界：Legacy 负样本池与训练 picker 的真实浏览器视觉验收、Vue 公共池页面迁移、生产历史上传回执 1 张记录、真实 A800 清洗与 BM1688 板端、补样候选集合超过 500 条的协议扩展。

## 2026-12-08 · P0-LABEL-MAPPING-UI + 官方母模型免手动映射（当前接续点）

**代码**：上一批次 `dfa324a0`（实时刷新、提示优先级、`base_label_mapping` 浅合并清除），本批次新增提交见下方报告。VERSION `42.24.592`；PR #18 Open Draft；未合并、未建 Tag、未部署。

- 母模型兼容性改为按正式证据自动判定：`verification_method === 'official_release_sha256'` + `validation_status` + `trainable` + `public_mother_eligible`（复用服务端官方权重验证，不新增白名单、不复制 SHA、不按文件名/类别数量推断）。
- 状态：A 未选标签（中性引导）；B 官方 + 类别数量不同（兼容性检查通过、自动适配、无映射表）；C 第三方同数量自动匹配/已确认；D 同数量需人工一一映射（含官方同数量语义不一致的受限提示，不伪造兼容）；E 第三方类别数量不同（支持训练、自动类别适配、无警告）；F 真实冲突给出具体原因（缺失/重复/失效）。
- 映射只在同数量一一映射时存在：标签变化触发自动适配时在同一草稿提交内清除；`trainingDraftToRequest` 只提交完整、唯一且目标都在本次训练标签内的映射，过期映射不再进入正式请求。
- 现有后端 `_resolve_base_model_label_mapping()`（`different_class_count`）与训练 Owner 未改动；官方同数量语义冲突仍要求显式映射，不绕过既有检测头安全合同。

**验证（LOCALLY_VERIFIED）**：真实浏览器 `training-base-mapping.spec.mjs` 5 passed（官方 80 类 1/2/3 类免映射、第三方 2→1/2/3→2 实时切换、中文人工映射、重复拒绝、官方/第三方切换无旧映射、文件名伪装与 80 类第三方不被认官方、官方同数量语义冲突受限）；`training-advanced-labels.spec.mjs` 4 passed；前端单测 132 passed；后端 `test_mother_model_preinstall.py` 72 passed（含官方字段投影与伪装文件名）；`test_training_label_mapping.py` 13 passed；HTTP mapping/class-count 2 passed。真实 CPU Ultralytics 结构训练未执行（本机无官方权重且禁止下载；班级结构适配由 pinned Ultralytics 负责，后端关系合同已有测试）。**CI_PENDING**；生产 A800/新畅联/OSS 未操作。

**接续**：按本批次推送 SHA 的真实 CI 失败项修复；不重开母模型管理、训练架构、高级标签专项。

## 2026-12-08 · LAST-CONDITION-FIX（上一批次）

**代码**：`089fbdabdbe2a8f448305d78f55ee8241fab090d`。VERSION `42.24.592`；PR #18 仍 Open Draft；未合并、未建 Tag、未部署。

- **问题**：`_resolve_version_source()` 只在缺少 `expected_sha`/`expected_size` 时设置历史资格，未知来源但自带正确 SHA/大小的版本可跳过 `_legacy_local_qualification()` 取得本地转换资格。
- **修复**：`_conversion_source_qualified()` 要求 `has_local_training_evidence()`（版本绑定的正式归档证据）或 `has_formal_archive_binding()`（任务、Snapshot、血缘、`artifact_verified`、所选归档行）；来源资格与摘要完整性独立，摘要正确但来源未证明 → `MODEL_SOURCE_UNPROVEN`。目录/预检与正式创建共用同一判断；文件自身错误码不变；外部 PT 安全资格不变；合法历史版本仍可兼容转换且不成为已验证来源。
- **测试**：新增真实 HTTP 负向用例（未知来源 + 正确 SHA/大小 + 无归档证据 → 目录 blocked、创建 409、无 job）；单测覆盖该规则与补齐绑定后的正例；原同大小 SHA 变更用例补版本任务/Snapshot 证据；发布状态用例补真实归档绑定。

**验证（LOCALLY_VERIFIED）**：新 CI step 24 passed（连续两次）；conversion/provenance 单测 147；external platform 170；external publish 211；portable/rollback/idempotency 55；dynamic catalog 35（本机 spawn 专测除外）；组合回归与合法历史兼容仍通过。**CI_PENDING**；生产、A800、真实新畅联/OSS 未执行。

**接续**：只按 `089fbdab` 的真实 CI 失败项修复；CI 通过后再安排 A800 与真实新畅联验收；不重开其他专项。

## 2026-12-08 · PROVENANCE-LAST-CHECK（上一批次）

**代码**：`8f9ccab5e77aedcc2a40cf4d619d9a181efa6af2`。VERSION `42.24.592`；PR #18 仍 Open Draft；未合并、未建 Tag、未部署。

- **真正旧版本历史修复**：组合模块历史用例改为旧系统真实形态——版本无 `model_origin_evidence`，`result.json` 无 `model_origin_evidence` 与 `version_id`，只保留正式训练结果、`verified_models`、`best_model_ref`/`last_model_ref`、Snapshot、`training_lineage` 与 canonical ModelArtifact；版本自身归档行顺序被反转。
- 审计/修复改由 `model_provenance_audit._formal_result_artifact()` 从正式训练结果证明目标版本与所选原始产物身份，再与版本自身摘要交叉核对；证据缺失/冲突/无法对应所选产物不修复；修复后仍核对文件大小与 SHA；重复修复幂等；修复后可正式转换。
- **未知来源兼容资格**：`model_provenance.has_formal_archive_binding()` 要求任务、Snapshot、血缘、`artifact_verified`、所选归档行同时成立；仅有文件路径的版本不再进入兼容转换分支，目录与正式创建统一 `MODEL_SOURCE_EVIDENCE_MISSING`（文件自身错误仍优先返回原错误码）。具备正式归档绑定的合法历史版本保留兼容转换，但不会成为已验证来源；外部 PT 安全资格不变。
- 为此把只用于转换测试的“已训练版本”夹具补上真实归档绑定（rollback、dynamic catalog、旧外部 PT 单测），不改变被测行为。

**验证（LOCALLY_VERIFIED）**：新 CI step 23 passed；provenance/退役单测 70；external platform 170；external publish 211；portable contract 36；rollback 13；conversion API 组 57。**CI_PENDING**。真实 A800/BM1688/新畅联/OSS、生产历史来源修复未执行（`UAT_NOT_VERIFIED` / `PRODUCTION_PENDING`）。

**接续**：只按 `8f9ccab5` 的真实 CI 失败项修复；CI 通过后再安排 A800 现场与真实新畅联验收；不重开组合回归、Legacy UI、评测、高级标签、Sophon、训练创建恢复专项。

## 2026-12-08 · FORMAL-COMBINED-REGRESSION（上一批次）

**代码**：`190ae4081471cc10fd09ca7184399a2191700adc`。VERSION `42.24.592`；PR #18 仍 Open Draft；未合并、未建 Tag、未部署。

- 新增单一正式组合回归 `tests/api/test_formal_business_combined_regression.py::test_formal_combined_business_regression`：同一 Project/算法/版本，正式训练任务与结果（只模拟 GPU 计算）→ `TrainingHandler.recover()` 正式归档 → 算法 Repository 版本提交 → 正式 ModelArtifact 归档 → 模拟新畅联发布（仅模拟外部 HTTP）→ 正式 Publication Repository → 两次正式历史同步 → 本地训练来源与高级标签合同保持 → 正式转换 HTTP 创建 → 冻结转换源 SHA/大小等于所选原始训练归档产物（且不等于 last.pt）。
- `_local_archive_identity()` 改为按实际选中的原始产物（`stored_path`→`best_path`→`last_path`）绑定 SHA/大小，best/last 摘要不同不再取首行；证据与所选产物冲突返回 `MODEL_SOURCE_EVIDENCE_CONFLICT`；无摘要历史行在来源目录与正式创建使用同一判断（不再出现目录可转换、创建时与空字符串比较失败）。
- `has_local_training_evidence()` 要求证据与版本自身的任务/Snapshot 身份一致；审计历史摘要取所选产物，任务键覆盖 `task_id`，修复在投递锁内复核同一任务唯一版本归属与证据未变化，缺失/冲突/变化一律不写入，重复修复幂等。
- 转换 `label_binding` 区分 canonical code 与 model output name，已验高级标签合同不再被误判 conflict。
- 发布状态：Publication Repository 读取成功但无记录时，真正外部导入=“外部导入”，本平台训练=“未发布”，读取失败才“状态待核验”。
- 负向证据：同大小换内容拒绝、外部 PT 未取得安全资格阻断、未知来源不能伪装可信本地来源、任务/版本不匹配不修复、同一任务两个版本不误修、锁内证据变化不写入、重复修复幂等、跨项目/跨算法隔离；SQLite 真实 Repository，PostgreSQL 走现有正式集成路径由 GitHub-hosted CI 执行。
- CI：新测试与 provenance 单测已接入既有 `algorithm-sql-store.yml`（新增路径过滤与两个 step，不新增 Workflow）。

**验证（LOCALLY_VERIFIED）**：新组合模块 10 passed；`test_model_provenance*`/标签 18；既有 audit/source API 7；portable contract 36；conversion API/unit 40；external publish 211。**CI_PENDING**。真实 A800/BM1688/新畅联/OSS、生产历史来源修复均未执行（`UAT_NOT_VERIFIED` / `PRODUCTION_PENDING`）。

**接续**：只按 `190ae408` 的真实 CI 失败项修复；CI 通过后再安排 A800 现场与真实新畅联验收；不重开模型来源专项、不重设计架构、不重复已完成功能。

## 2026-12-08 · P0-MODEL-PROVENANCE（历史批次）

**代码**：`00726551`（来源合同、同步保护、历史审计/恢复、复用安全）、`fea12b1d`（Vue 来源/芯片 UI）、`1e884e0a`（正式归档证据、审计 CAS、复用 SHA、发布状态）、`92162f8a`（Legacy 转换来源事实）、`c98d082f`（归档 result 版本身份、审计产物 SHA/大小、完整来源证据 CAS）、`ec7caeb3`（本地转换归档 SHA/大小、发布状态、历史兼容证据、真实 SQLite CAS/HTTP 审计）。本地 HEAD `ec7caeb3`；已推送远端。

- 新增 `model_provenance.py`：local_training 需正式训练任务 + Snapshot/血缘；external_import 仅在无更强本地证据时成立；pretrained_eligible 不等于来源。
- 新畅联历史同步保留已证明的本地来源、训练状态、Snapshot、标签合同和产物证据；重复同步幂等。publication mapping 先解析本地版本。
- 转换、退役、母模型、训练基座、标签继承、新畅联展示统一使用来源 Owner。
- 新增来源审计/修复 API：GET audit（只读分页）、POST repair（正式权限、证据唯一、JSONL 审计、幂等）。
- 本地资产复用校验发布映射/ModelArtifact/文件存在与大小；不授予外部 PT 安全资格；正式外部 PT 仍完整安全合同。
- 转换 UI 分开展示来源、发布、完整性、资格；芯片显示真实名称而非内部 UUID。

**验证**：provenance 3、sync 1、external platform 170、conversion 45、Legacy conversion browser 1、frontend `vue-tsc` 通过。**CI_PENDING**；未操作 A800/生产库/真实新畅联/OSS。正式训练归档来源写入及同步→转换源组合已覆盖；未在真实 A800/新畅联执行。

## 2026-12-08 · P0-A-ADVANCED-FIX + 文档统一收口

**基线**：`fa77325d3e8b0502448ff01a233f3d63fc76af3c`（VERSION `42.24.592`，PR #18 Open Draft）。工作区干净；远端同名。CI 对 `fa77325d` 为 `CI_PENDING`；前序 `bae8f813` 为 50 SUCCESS / 1 FAILURE / 1 SKIPPED，唯一失败是 `training-draft-direct-write.test.mjs` 的相邻字段静态断言，已在本轮修复。

本轮完成六项高级标签配置补修：

- `69cdb510`：高级标签后端合同、TrainReq/请求身份/admission_request/PREPARE/冻结合同/dataset YAML 接线。
- `bae8f813`：高级标签 Legacy UI、draft/sessionStorage 与浏览器交互。
- `04bc5694`：canonical code 与 output_name 分离；评测 class_id 映射；上一版本 output_name 继承；80→3 母模型自由排序；严格整数 class_id；conversion source manifest 身份。
- `97befd27`：高级配置默认不自动提交；继承标签/跟随上一版本；跟随母模型；本地/继承顺序兼容性状态；真实浏览器覆盖。

**验证边界**：定向测试 93 frontend、13 后端合同、3 HTTP→PREPARE、5 metadata/eval/conversion、8 recovery HTTP、4 Legacy browser、63 Sophon（2 skipped）、6 browser workspace/advanced。独立评测回归修复后 `test_evaluation_selection_bridge.py` 54 passed，真实评测浏览器 1 passed，新畅联 stale 用例重复 3 passed。CI 对 `fa77325d` 为 `CI_PENDING`；A800/BM1688/新畅联/OSS/生产数据库未操作，生产未部署。

**正式文档**：完整需求与当前状态以 `PRODUCT_REQUIREMENTS_AND_CURRENT_STATE.md` 为总入口；本文件只维护接续信息；验收状态以 `FINAL_PRODUCT_ACCEPTANCE_MATRIX.md` 为准。新会话顺序：README → PRODUCT_REQUIREMENTS_AND_CURRENT_STATE → 本文件 → 验收矩阵 → 相关专项。

**接续方式**：Codex 与 DeepSeek 均可承担开发任务，不绑定专项；GPT 负责需求设计、独立源码审计、CI 核验和最终验收。新 Agent 先读上述四份文档，按需求 ID/Owner 定位代码，不重复读取全部历史。只有代码任务完成、必要定向测试通过、代码已提交推送，且仅剩 CI/生产/硬件验证时才停止；不得以文档更新代替开发，也不得把 CI_PENDING 写成通过。

## 2026-12-07 · P0-BASE-MAPPING + 母模型来源资格补充

**基线**：`aba76c280fb4259b5edd3f509705eb667e1c72c1`（VERSION `42.24.592`）。本轮继续修复 Legacy 基座映射、无版本公共母模型选择及历史摘要/来源资格。

- **Legacy 正式基座**：`openTrainingCreateCanonical429` 打开时读取正式 `base-resolution`；`training-draft-runtime.baseFor` 优先使用该结果，版本 ID/继承/阻断与创建一致。有版本时只读显示真实版本号、文件名、大小、来源和安全状态；不能切换公共母模型或其他算法 PT。读取失败/PT 未就绪显示具体原因，不按首次训练处理。
- **资源缓存按项目+算法**：`training-create-hydration` 的请求、生成中的请求和 TTL 缓存键均包含 `algorithm_id`；切换算法不能复用另一个算法的 `base_models`，`hydrateCommon` 使用当前打开/草稿算法。
- **无版本自由选择**：本地与新畅联无版本都使用同一 `training_options` 公共母模型集合；Legacy 不显示外部特殊提示，用户选择只要仍在合法列表就保留。
- **资格证据**：历史版本逐权重、逐产物独立判断。外部权重每条单独核对可信 SHA / 本地已核验精确字节数；任一权重缺证据即 pending，不被其他权重的 SHA 或大小掩盖；版本级 `pretrained_sha256` 不再自动复制到多个权重。persisted/ModelArtifact 不匹配也不会跳过同版本未知权重。真实文件大小不同、original ModelArtifact、失败/取消任务回执均按证据单元处理。
- **摘要补齐**：本地只认 official `stored_path`（且必须位于该算法或该训练任务目录）或 original ModelArtifact；外部只认绑定到具体 `weight_id` 的 `pretrained_model_path`/`local_path`，只补 pretrained 与对应权重 `local_sha256/local_verified_size`，不写本地训练字段。不猜 best/last/继承基座；已有可信摘要不覆盖；稳定文件快照 + 版本锁 + 版本再读一致性检查。
- **状态分离**：上传、安全校验、架构兼容、公共来源、节点可用性仍独立；pending 资产可保存但训练/安装禁用；已有资产通过 `public-eligibility?backfill=` 逐资产恢复，不重复上传、不批量置真。重新核验传递 `algorithm_scope`，在同一 SHA 身份锁内重读资产、重算资格并检查撤销标记，专属/冲突/撤销资产不能恢复公共资格。
- **摘要补齐并发**：`algorithm_sql_store` 与 `algorithm_postgres_store` 的 `patch_version` 支持 `expected` 快照，在 SQLite `BEGIN IMMEDIATE` / PostgreSQL 写事务内比较后再更新；版本在补齐期间变化返回 `ALGORITHM_VERSION_CONFLICT`，旧摘要不能覆盖新版本。补齐仍使用稳定文件快照和版本锁作为第一道防护。

- **FIX-04 正式基座**：`resolve_training_base.creation_base` 精确绑定实际 `version_id` 的文件/大小/来源/安全状态；Legacy 优先使用正式字段并以加载中/失败阻断，迟到响应按项目、算法、页面根节点和请求代次拒绝；hydration 的 prewarm 合并键包含算法，项目级迟到响应不能覆盖算法级结果。

- **生产兼容与缓存收口**：外部权重 `local_path` 统一复用下载 Owner 的 `DATA_DIR` 相对路径规则；身份核验、补齐全使用同一解析。Legacy 公共母模型目录复用增加 TTL；上传、校验、重核/撤销通过 `TrainingCreateHydrationRuntime.invalidateOptions()` 失效，保留已选且仍合格模型。外部权重多可信摘要冲突时 backfill 拒绝，不用单一文件匹配覆盖。

- **生产多原始PT**：公共资格通过 `ModelArtifactRepository.version_artifacts()` 读取版本内全部 original 产物，不再使用 LIMIT 20 的 `version_display()`；best/last 各自核验 SHA 与精确大小，转换产物排除。版本级摘要补齐只绑定 `metadata.version_field=stored_path` 的正式主权重，best/last 并存不再误报读取失败。Legacy 母模型管理在公共资格未通过时不再显示“可直接用于训练”。

- **自定义母模型类别映射**：首次训练读取母模型 `names` 原始类别；同序/仅大小写空白/顺序不同且名称唯一对应时自动一一映射；名称不同时由 `base_label_mapping` 明确确认。训练有效 schema 按母模型原始 `class_id` 顺序重排，避免检测头错位；重复、缺失、歧义、类别数不同及完全语义不同且无确认继续阻断。Legacy 内联展示“原始类别 → 本次标签”并提交冻结合同。

- **算能 TPU-MLIR 子进程环境**：新增 `sophon_subprocess_env()`，统一将配置解释器 bin 置 PATH 首位、清理继承的 PYTHONHOME/PYTHONPATH、支持官方 env_script、补充 SDK lib/LD_LIBRARY_PATH；`probe`/`build_sophon` 的 transform/deploy/model_tool 使用同一 env，不修改主进程环境。预检检查 tqdm/numpy、PATH python 及真实最小 NPZ compare；`--help` 不再作为 npz_tool 门槛。`run_cmd` 保留完整原始日志，失败摘要过滤 ANSI/退格/进度并优先 Traceback/ModuleNotFoundError；Legacy 日志弹窗默认清洗并提供复制完整原始日志。

- **训练创建恢复**：新增 `GET /api/v62/projects/{project_id}/training-create-recovery/{task_id}`，正式核对 task、tombstone、TRAINING_PREPARE 子任务、training_admission 预约及算法归属；区分 created/deleted/not_created/in_progress/unknown。前端回执按 project+algorithm 作用域，POST/响应读取超时自动走恢复接口；删除任务清除待确认并生成新任务 ID，未创建可安全重提，活跃子任务/PREPARE 或无法核对时保持锁定。日志/状态不再无限转圈。

- **CI 收口**：requirements 增加 `tqdm`，Sophon 预检区分工具可发现/编译器可运行/数值对照已验证；SDK 声明支持但 npz 预检失败时 build_sophon fail-closed，不静默跳过数值门槛；task query 路由合同更新 recovery GET/release POST，release 使用正式登录/项目授权；浏览器 recovery 夹具改为正式 GET/release；新增 Fire/Smoke→fire/smoke 的人工映射 HTTP→PREPARE 冻结算例，并投影实际 dataset YAML/YOLO class_id、中文 display_name 与冲突映射拒绝；训练配置新增高级标签配置（class_id、顺序、模型输出名称、大小写/恢复默认、会话持久化），经 TrainReq/请求身份/admission_request/PREPARE/冻结合同/dataset YAML 消费，母模型或上一版本不兼容重排在创建前拒绝。

**验证**：母模型/注册/UAT/base 定向 102 passed；母模型 70 passed；hydration 16 passed；Legacy base mapping 5 passed；母模型前端 8 passed；类别映射 helper/contract 9 passed；真实 DetectionTrainer 初始化/head 1 passed；受影响训练/Prepare 24 passed；算能 env/日志 114 passed、2 skipped（POSIX-only 跳过）；训练创建恢复 HTTP 8 passed；TrainReq 映射字段 1 passed；映射 HTTP→PREPARE 1 passed；高级标签合同 13 passed；metadata/eval/conversion 5 passed；高级标签 HTTP→PREPARE 3 passed；draft/direct 25 passed；高级标签 Legacy browser 4 passed；前端 submit 68 passed；浏览器 lifecycle 35 passed；on-demand 17 passed；Legacy 真实浏览器继承/首次选择 2 passed。真实 A800 未操作，`UAT_NOT_VERIFIED`。

## 2026-12-07 · 公共母模型历史摘要与资格恢复 P0

**基线**：`a72941cb6fa954b878ded23b3a761775b05a641b`（VERSION `42.24.592`）。真实 A800 上传自定义母模型曾被 `PUBLIC_ELIGIBILITY_UNPROVEN` 阻断。

- **身份证据扩展**：eligibility 不再只看 `stored_path`/`sha256`；依次核对外部 `pretrained_sha256`/`external_weights` 摘要、正式版本 `ModelArtifact` 的 original 身份、`stored_path` 实际文件大小与 SHA、训练状态（失败/取消无产物不阻断）、外部无本地权重记录（不再误判为未知本地训练）。真实文件大小不同即可证明不同身份；目录不再作为模型文件。
- **待核验资产**：仅 `PUBLIC_ELIGIBILITY_UNPROVEN` 时可保存为 pending 资产（`public_mother_eligible=false`，记录 `public_unproven_versions`），文件与校验状态保留；训练选项、`_ready`、PREPARE 均拒绝。已知外部/训练产物/专属冲突仍 409。
- **摘要补齐与恢复**：新增 `backfill_version_artifact_digest`，优先使用 original ModelArtifact，其次真实文件，幂等写回 `sha256`/`model_sha256`/`size_bytes`/`size_mb`；新增 `POST /api/v63/base-models/assets/{id}/public-eligibility?backfill=` 逐资产重新核对，只按真实证据恢复，不批量置 true。
- **UI**：母模型管理显示 `blocked_code`、具体算法/版本/模型名及“补齐历史摘要并重新核对”按钮；上传 pending 时明确提示已保存、不可训练及修复入口；公共资格未确认时安装/训练禁用。

**验证**：母模型/注册/UAT 定向 73 passed；母模型单文件 42 passed（真实旧结构、外部无摘要、无产物、失败取消、ModelArtifact、真实文件大小不同、待核验恢复、backfill 幂等、同 SHA 改名）；前端母模型静态 24 passed；`py_compile`/`node --check` 通过。真实 A800 未操作，`UAT_NOT_VERIFIED`。

## 2026-12-07 · CONVERSION-P0-RC（转换源与失败恢复收口）

**基线**：`95c45c9a417d39c72605ddf69ccb1554bdfc6ed9`（VERSION `42.24.592`）。只修转换 P0 的三个已核实缺口。

- **请求锁内补偿**：`v39_create_deploy_job` 的失败清理和孤儿恢复移入同一 `request_id` FileLock；重试必须等待前一次补偿结束，迟到的 `rmtree` 不可能删除 B 已取得所有权的准备目录。新增确定性顺序测试：A 复制失败且清理被阻塞 → B 重试无法进入 → 释放后 A 409、B 成功，B 的 job/任务/回执/源文件完整。
- **全部源类型的持久效果保护**：`_recover_orphan_conversion_admission` 先检查 `job.json` 和 durable task，再按源类型查看预约；只有真实业务效果、任务及受理证据均不存在时才允许 `not_applied` 重建。预约的 algorithm/version 从持久化 `steps_json` 读取，不从新请求内容推断；已授权/已观察的存储、传输等非创建效果一律拒绝恢复。新增 project_model 有任务无 job.json 不清理、以及已授权 `storage_upload` 不被改写为 not_applied 的用例。
- **外部 PT 安全资格**：复用 `version_retirement_preflight.external_pretrained_qualification` 作为正式 Owner；要求 `pretrained_security_status == VERIFIED`、`pretrained_eligible is True`、来源权重一致、ready、SHA/大小/文件一致；预检与创建再校验 SHA。安全状态缺失不再因 `ready=True` 放行，列表/预检/创建同一合同。新增缺失安全状态用例，保留合法外部 PT 转换。

**验证**：转换/预检定向 129 passed；`test_conversion_portable_contract` 36 passed（含锁顺序、project_model 持久任务、授权存储效果）；`test_conversion_pretrained_source_api`/`imported_pt_run`/`unit` 通过。真实 A800/生产未操作，`UAT_NOT_VERIFIED`。

## 2026-12-07 · FP-BASE-UI-FIX-RC2（真实 CI 回归与公共母模型归属）

**基线**：`9443aa89cabc4c205d748760a98544ac8b095621`（在其上继续，不回退到生产旧 SHA）。VERSION `42.24.592`。

- **RC2-01 Worker 夹具**：`test_training_task_worker.py` 新增隔离 `mother.pt`、真实大小/SHA、`initial_asset` 正式登记、`VERIFIED`/`trainable`/公共资格；payload 使用该绝对路径。两个参数化用例分别覆盖本地与新畅联无版本首次训练，真实 TRAINING_PREPARE/Handler、TaskRepository、READY 发布与恢复断言不变。
- **RC2-02 Legacy 浏览器夹具**：`training-duplicate-conflicts` 与 `training-on-demand-admission` 在生成 `yolo11n.pt` 后登记正式公共资产，`training_options` 与直接 POST 使用 `asset:pt_...`；三个失败用例本地通过，未恢复裸 PT 训练，也未 mock 正式 GT/创建/持久化合同。
- **RC2-03 统一归属**：`import_discovered_asset` 改走 `claim_discovered_mother_model_asset`；扫描与上传共用 `mother_model_identity_lock`，在锁内重新核对候选资格。扫描不能把已绑定其他算法的专属 PT 变公共，公共/专属不可互转，同 SHA 并发只有一个归属，幂等扫描追加 origin；失败只删除本次未发布文件。本地首次训练对 `algorithm_scope` 非空资产明确拒绝，不只看公共布尔。
- **RC2-04 撤销闭环**：`invalidate_public_mother_model_identity` 使用同一身份锁和持久失效标记；外部同步在写业务 PT **之前**撤销，撤销失败返回 409 而不是 warning；创建、选项、PREPARE 都检查标记，陈旧公共布尔不能放行；重新校验在身份锁内复核标记，不能恢复并发撤销的资格。官方固定 SHA 在失效标记中显式豁免，文档/测试/实现一致。
- **训练基座纠偏**：本地与新畅联无版本算法都使用同一公共母模型选择器；有版本时只继承正式有效版本；版本读取失败、最新不可用不降级。前端移除外部无版本专属 PT 面板，Legacy 仍走同一 `/api/training_options`。专属资产能力保留但只在所属算法内可用。

**验证**：Worker 集成 4 passed；preinstall/身份归属/撤销定向 35 passed；base admission 与 Worker 14 passed；external platform 170 passed；两个 Legacy 浏览器失败用例 2 passed + on-demand 1 passed；`vue-tsc` 与前端定向静态测试通过。真实 A800/生产未操作，`UAT_NOT_VERIFIED`。

## 2026-12-07 · P0 转换源解析与创建失败恢复

**基线**：`a6fbf1b46518c2eee0db7bec40c01d018afcc567`（不是生产旧 SHA `4e0b5b0e`）。VERSION `42.24.592`。

**根因**：`ConversionManagementService._version_model_path()` 在无有效模型路径时返回 `Path("")`（即当前目录 `.`）；`_deploy_source_models()` 与 `app._resolve_deploy_source()` 只调用 `exists()`，目录因此进入转换源。正式创建随后执行 `shutil.copy2(src, ...)` 抛出 `IsADirectoryError`（HTTP 500）。旧创建顺序先 `_begin_conversion_admission`、建准备目录，再复制模型；复制失败留下无 `job.json` 的目录和活动预约，原请求 ID 被 409 卡死。

**修复**：
- 统一 `_resolve_version_source()` / `_resolve_project_model_source()`：空路径、目录、符号链接、缺失、空文件、不支持后缀、外部 PT 未下载/未 VERIFIED/身份记录缺失、大小变化、SHA256 变化全部返回稳定 `blocked_code`、中文原因与下一步操作；列表、预检、正式创建共用。
- 外部 PT 使用权威 `pretrained_model_path`、`pretrained_ready`、`pretrained_security_status`、`pretrained_sha256`、`pretrained_size_bytes`；预检与创建均校验 SHA256（列表只做 stat，避免每次 GET 哈希全部历史权重）。本地训练版本、项目模型、ONNX/Paddle/算能/瑞芯微转换共用同一解析。
- 创建顺序改为：源解析/复制/SHA 校验 → 其它准备 → 受理预约 → job 回执/排队。复制失败清理本次准备目录并返回 409 `MODEL_COPY_FAILED`；失败不再产生受理预约。
- 重放恢复：准备目录无 `job.json` 且无任务、只有活动 `conversion-admission` 时，以 `not_applied` 证据完成预约并安全重建；有真实 job/任务证据时仍 409，不删证据。
- 源列表返回 `blocked` 数组；转换页显示具体阻断原因/操作入口；算法版本详情新增“创建转换”；源大小按实际文件 stat 计算，不再显示 0 MB。

**验证**：转换定向套件 **65 passed**（含空路径、目录、缺失、未下载 PT、有效外部 PT、SHA 不匹配、复制失败清理、无预约孤儿重建、活动预约 `not_applied` 释放）；`vue-tsc` 通过；前端转换静态测试通过。真实 A800/生产未操作，仍 `UAT_NOT_VERIFIED`。

## 2026-12-07 · FP-BASE-UI-FIX-RC（真实 CI 回归与来源资格收口，当前批次）

**基线**：`d86633a7d44fa2c22da3bff5d260412aebd9404c`（VERSION `42.24.592`，PR #18 Open Draft）。本轮只修上一提交的真实 CI 回归（40 项 API + PostgreSQL + 前端旧断言）及来源资格/幂等缺口。

**RC-01 运行环境共同根因**：测试夹具把预置权重登记为正式公共母模型后，创建入口进入原有 `check_ultralytics_train_runtime()` 分支；GitHub Runner 无本机 Torch 环境，返回 409 `TRAINING_LOCAL_RUNTIME_UNAVAILABLE`。只在 `test_training_request` 这一组不执行 YOLO 的 HTTP/冻结/SEL/PREPARE 用例内 mock 该探针；真实隔离 UAT（`test_uat_local_mother_model`）仍执行真实核验，生产准入未删除或改写。PostgreSQL `test_full_input_freeze_12_pg_handler_run` 同一根因同修。
**RC-02 前端旧断言**：`tests/frontend/mother-model-preinstall.test.mjs` 更新为当前 `upload_preinstalled_base_model(file, project_id=..., algorithm_id=...)`，并新增“必须成对提供项目+算法、已有版本不能专属上传替换继承”的源码合同断言。
**RC-03 来源资格失效**：外部新畅联写入业务 PT `pretrained_sha256` 后，由正式同步 Owner 调用 `invalidate_public_mother_model_identity()` 撤销同 SHA 旧公共资格；创建冻结、TRAINING_PREPARE 与训练选项只消费该持久资格，不在普通 GET 扫描/哈希全部历史 PT。官方固定 SHA 明确始终具有公共身份（按内容身份，不按文件名）；冲突资产重新上传/改名/直接请求均不能恢复公共资格。
**RC-04 核对正确性**：项目根不存在（No such file）视为无项目；项目根读取异常/不可读则来源核对 UNPROVEN 并阻断。训练产物优先使用持久化 `sha256`/`model_sha256`；无持久摘要且文件缺失、按 `size_mb` 可能匹配时 fail-closed；有界上限保持，不靠扩大上限冒充性能。
**RC-05 专属 PT 幂等/原子性**：新增 `mother_model_identity_lock`（线程锁+FileLock）与 `claim_mother_model_asset`：同一 project+algorithm 同 SHA 重复上传幂等返回原资产；其他算法、公共↔专属转换一律 409；失败只清理本次未复用的文件。补同 SHA 并发、同名不同内容不同算法定向用例。
**RC-06 消费合同**：`training_options` 对指定算法已有版本或读取失败时不再返回任何母模型候选；本地与新畅联无版本首次训练都只使用合格公共母模型。TRAINING_PREPARE 在正式 `label_contract` 母模型模式下重新核对冻结路径对应的已登记资产、VERIFIED/trainable、公共资格或所属算法作用域。Legacy 入口仍走同一 `/api/training_options`，已有版本沿用当前 `best.pt` 且隐藏母模型选择。

**本地验证**：`test_training_request.py` **85 passed / 5 skipped**（含改写后的同 ID 并发、子任务创建失败恢复、父任务插入崩溃恢复；不再依赖 class 级 Repository patch）；`test_mother_model_preinstall.py` **28 passed**（新增同 SHA 外部冲突撤回、幂等/并发/同名不同内容、项目根异常、持久摘要/缺失产物、恢复后重校验、prepare 复核）；`test_training_base_admission`、`test_mother_model_registry_isolated`、`test_uat_local_mother_model`、`test_model_configs`、前端静态测试与 `vue-tsc` 通过。真实 A800 现场仍 `UAT_NOT_VERIFIED`。

## 2026-12-07 · FP-BASE-UI-FIX（训练基座自动继承与母模型来源隔离，当前批次）

**基线**：`4e0b5b0ebf85e96f1674d1ed379b4f5cf1e66c86`（VERSION `42.24.592`，PR #18 Open Draft）。本轮只修训练基座产品行为、前后端基座合同及公共母模型/算法专属 PT 来源隔离。

**训练基座**
- `base-resolution` 新增只读 `creation_base`：由 `resolve_base_admission` 以空 `base_version_id` 计算，返回普通迭代实际会冻结的版本或 409 原因。前端不再自行推断基座，权威读、创建准入、草稿恢复使用同一身份。
- 训练创建页删除“训练基座/历史 PT”下拉：有版本时显示只读信息卡（算法、来源、版本、模型文件、PT 状态、框架、继承标签、可展开版本/产品/权重 ID 与 SHA、算法库版本链接）；草稿中的旧版本在加载时被权威基座覆盖，不合法则清空。
- 无正式版本时，本地与新畅联算法显示同一个公共母模型选择器；已有版本时只显示只读继承卡，不提供母模型/历史 PT 选择。基座读取失败、最新版未就绪、版本顺序未知等直接阻断，并保留算法库/训练环境/平台对接恢复入口。
- `resolve_base_admission`：无版本时允许首次训练（本地与新畅联都使用合格公共母模型），请求指定不存在版本仍 409；已有版本但最新不可用仍 409，不降级。
- 母模型冻结 Owner 接收算法：首次训练接受显式 `public_mother_eligible=true` 且 VERIFIED 的公共母模型；算法专属 PT 仅在其所属 project+algorithm 内可选用，本地或其他算法使用仍拒绝；裸路径/未登记文件拒绝。

**公共母模型来源隔离**
- `mother_model_assets` 新增公共资格核对：官方固定 SHA 直接合格；同 SHA 若命中任一项目的新畅联 `pretrained_sha256`、训练版本 `stored_path` 内容或其他算法的专属 PT，则拒绝为公共母模型；来源不是用户上传/本机登记或无法在有限范围内证明时 fail-closed。
- 上传与扫描登记在落库前核对身份，冲突时拒绝并清理本次新写入文件；正式校验成功时重新核对并写入 `public_mother_eligible`/原因，供旧资产通过“重新校验”完成对账。
- `training_options` 只返回合格的公共母模型；本地与新畅联无版本算法返回同一列表，已有版本时不返回母模型候选；专属 PT 不进入公共列表；环境目录扫描不再自动成为母模型候选。
- 新增 `project_id`+`algorithm_id` 的专属 PT 上传（复用现有上传/安全校验/资产 Owner，文件存于 project 算法目录，不进入公共模型目录），专属资产永不进入公共候选。

**验证**：`tests/unit/test_training_base_admission.py`（含 read API 与本地回退 current 一致性）、`tests/api/test_mother_model_preinstall.py`（同 SHA 外部 PT 拒绝、专属上传/作用域/公共母模型要求/已有版本拒绝）、`tests/api/test_mother_model_registry_isolated.py`、`test_uat_local_mother_model.py` 本地通过；浏览器 `native-training.spec.ts` 通过（external 三版本只读卡、基座读取失败阻断、无版本外部算法使用公共母模型选择器，更新旧历史 PT 断言），并输出 1440×900 证据：`training-base-inherited-1440x900.png`、`training-base-blocked-1440x900.png`、`training-base-external-first-1440x900.png`（`test-results/vue-catalog/`，随 frontend artifact 上传）；`vue-tsc` 通过。真实 A800 UI/UAT 仍待现场，不声称已生产验收。

## 2026-12-07 · PT-SANDBOX-FIX（A800 部署兼容性，当前批次）

**基线**：冻结候选 `12a5d663f36bb2e1db3e5ad1f4776fa7ad028f80`（VERSION `42.24.592`，PR #18 Open Draft）。本轮只修 A800 现场确认的 P0：`bwrap: Can't mkdir /workspace: Read-only file system`。

**真实原因**：旧命令固定对 8 个敏感根 `--tmpfs`，但 bwrap 需在只读 `/` 上创建挂载点；`/workspace` 等目录不存在时 `mkdir` 返回 EROFS，整次校验失败。现场 root 预建 `/workspace` 只是绕过。

**修复**（统一 Owner `platform_core/mother_model_assets.py::verify_checkpoint_in_sandbox`，母模型与外部新畅联 PT 共用）：
- 新增 `_sandbox_mount_plan`：确认缺失的敏感根不再生成 `--tmpfs`（`--ro-bind / /` 不会暴露不存在的路径）；存在目录继续空 `tmpfs`；符号链接不跳过并同时屏蔽解析后的真实目标；悬空链接、非目录、不可读状态一律 fail-closed；`/tmp` 为必需项。
- 新增启动前二次检查与签名比对（`PT_SANDBOX_MOUNT_STATE_CHANGED`）；`--unshare-all`、只读根、65534、clearenv、资源/超时/输出限制与解释器原路径语义全部保持。
- 错误分类新增 `PT_SANDBOX_MOUNT_TARGET_UNAVAILABLE/MISSING/UNSAFE`、`PT_SANDBOX_MOUNT_INSPECT_FAILED`、`PT_SANDBOX_MOUNT_FAILED`、`PT_SANDBOX_MOUNT_STATE_CHANGED`、`PT_SANDBOX_PYTHON_NOT_EXECUTABLE`；命名空间、依赖、模型、超时沿用原码。全部环境类错误保持 `SANDBOX_UNAVAILABLE` 且 `trainable=false`。
- `verifier_environment_status` 增加廉价挂载前置检查（不加载 Torch）；`pretrained_bases` 增加有界 `security_detail`；Legacy 资源页、Vue 训练环境/母模型扫描/训练创建基座原因/外部权重状态改为可操作中文映射。部署前置五级说明见 `docs/MOTHER_MODEL_SANDBOX_VERIFIER_P0_2026_11_09.md`。

**验证边界**：`tests/api/test_mother_model_registry_isolated.py` 定向用例（缺失/存在/符号链接/悬空/非目录/不可读/真实错误串/状态变化/外部 PT 共用/恢复后重校验）本地通过；真实 bwrap 用例仅在具备用户命名空间时运行，否则 skip。真实 A800 完整沙箱启动与真实 PT 加载仍 `UAT_NOT_VERIFIED` / `HARDWARE_PENDING`，不得声称现场 PT 已验证。

**2026-12-07 RC 收口（真实 CI 回归）**：`f1965b4c` 的 75 项 CI 有 3 项失败，已修复：符号链接目标判断改用与 `_sandbox_mount_plan(root)` 相同的坐标系并按最终有效挂载集合判断覆盖（模拟根不再被宿主 `/tmp` 误判）；二次检查签名加入 dev/inode、真实目标身份与挂载集合，可发现缺失→存在、目录↔链接、目标变化与挂载集合变化；错误分类改为具体操作优先，带 `operation not permitted` 的挂载失败不再误报命名空间；`native-training.spec.ts` union-retry 断言改为中文原因并保留不可选/不降级/不切母模型约束。真实 bwrap 仍只在本机/CI 能力允许时运行（CI workflow 未安装 bubblewrap，已加 `-rs` 记录跳过原因），A800 现场 UAT 不变。

## 2026-12-07 · FINAL-HANDOVER 候选收口（当前状态）

**分支 / PR / VERSION**：`feature/external-algorithm-publishing`，PR #18 Open Draft，VERSION.txt `42.24.592`；未合并、未建 Release/Tag、未部署，A800 未获授权。

**起始精确 SHA**：`5055de1d04fb675ac3c0bb05708248e69c90065e`（Tree `e9ac67bc3d712de6271f7c903314eafcb6dc001a`，工作区干净）。该 SHA 完整 CI：80 项 / 78 SUCCESS / 2 SKIPPED（未显式触发的 `u3-scale-postgres`）/ 0 FAILURE。本轮在此之上只做质量收口，功能与安全核心未改。

**本轮实际修改（4 项）**
- RSS 单位：`_peak_rss_mb` 拆出纯函数 `_rss_mb`，Linux/POSIX 按 KiB 除 1024 一次、macOS 按 bytes 除两次；报告新增 `peak_rss_scope=process_lifetime_max_rss`，明确不代表 Runner 或子进程合计。新增单位断言（256 MiB 两种平台等价）。
- 失败日志有界化：代表性 harness 失败只输出状态、错误码/消息/摘要、阶段、已处理/总成员与字节、当前文件、检查点字节数、最多 5 条成员样例；完整 `result`+`checkpoint` 写入独立 `*-evidence.json`（CI artifact 一并上传），不再把数万条成员灌入日志。
- 批量检查点恢复：新增 `test_unrecorded_member_from_an_unpersisted_batch_is_reextracted`，覆盖“检查点已保存部分记录 + 已写入但未记录的文件”混合恢复（只信任可校验记录、其余重解压、仍完整发布）。既有崩溃窗口/SHA/CRC/发布前后/取消/租约失效用例未改。
- 正确性证据：代表性 harness 新增有界校验 `_verify_members`——整集聚合（成员数、object_key 口径、内容 SHA 唯一、非 fire 标签 0、fire 且 box_count=1、annotated 数、框总数、错误 label/class/坐标 0）+ 12 个确定性抽样成员逐项比对生成字节 SHA 与 0.4/0.6 框坐标。

**本地定向验证（本轮）**：`tests/performance/test_zip_import_representative.py` = 3 passed / 1 skipped（无 `RUN_ZIP_IMPORT_SCALE` 时只跑单元断言）；`RUN_ZIP_IMPORT_SCALE=1 ZIP_IMPORT_IMAGES=6` 小规模 harness 通过（报告 2.3 KB，校验字段齐全，Windows 下 `peak_rss_mb=null` 属预期）；`tests/unit/storage/test_zip_import.py` = 122 passed / 1 skipped；`tests/integration/test_server_zip_import_worker.py` = 6 passed。本机未生成 10k 图或 1GB ZIP。

**真实规模证据（起始 SHA，Run `47735471759`）**：`genuine-10k-processing`（HTTP 10k，Job `146354376205`，Artifact `16023359159`，41.85 s / 238.854 图秒）与 `representative-server-zip`（Job `146354376428`，Artifact `16024295051`，1241.27 MiB、189.33 s、52.82 图秒、终态 SUCCEEDED）两项 SUCCESS；口径不同，不可混用或外推生产/ A800 / OSS / NAS。

**尚未验证（现场 UAT 清单，详见验收矩阵）**：A800/4070 真实训练与 PT 安全沙箱、新畅联真实同步/历史转换/PT 基座、Agent 现场安装认证心跳、母模型节点分发、多节点与多 OSS/NAS、真实浏览器 1GB/10k 上传、生产存储性能、真实推理/转换/板端、第 8 项上传待确认按钮复现、第 20 项 99.6% mAP 产物、低频 Legacy 等价。均保持 `UAT_NOT_VERIFIED` / `HARDWARE_PENDING`，不写成通过。

**下一步**：仅候选冻结与现场 UAT，不继续扩充开发；若 CI 出现真实回归，只修本轮改动引发的问题。

## 2026-12-06 · FINAL-CLOSE 最终状态（分支 feature/external-algorithm-publishing）

**远端/本地 HEAD**：`8c19bd2b`（工作区干净）。FINAL-CLOSE 提交链：`d76ff349` CLOSE-01 池准入、`7df8d42f` CLOSE-02 基座一致、`9a58dfb0` CLOSE-03 可配置训练策略、`5c093c93` CLOSE-04 扫描完整性、`d33dd8f3` CLOSE-05/06、`91e3d9e3` 存储导入迁移、`9f8a5450` CI 修复、以及 `206c0c97`/`b20b237f`/`a79080f9`/`a8d4bbcc`/`c2bfe94e`/`b3044be9`/`e08a7c29`/`44844670`/`8c19bd2b` 文档与低风险提交。VERSION.txt = `42.24.592`，PR #18 Open Draft，四份保护文档哈希匹配。

**CI_PASS（精确 SHA）**：`89ae3a05` 的 frontend / External Algorithm Platform；`b3044be9` 的 ZIP Import Durable Runtime / Training Input Integrity；`9f8a5450` 的 External Algorithm Platform；`d33dd8f3` 的 ZIP Import Durable Runtime；更早 `83fe8583`、`d984b89b`、`0d56527d`、`c9b0f0b1`、`0a2e5a3c`、`43536f8d`、`0e402495`、`fbba84be`（frontend）与 `402f7217`（三个后端工作流）。
**CI_PENDING**：`b20b237f`、`a8d4bbcc`、`b3044be9`、`e08a7c29`、`8c19bd2b` 的 frontend run 因运行器分片长期排队未执行；不外推为通过。

**边界**：CLOSE-04 代表性 1GB/10k `NOT_EXECUTED`（历史；已被 2026-12-07 的 `5055de1d` 与 Run `47735471759` 取代）；CLOSE-06 第 8 项仍 `尚未核实`（定向源码核查无法复现，需现场路由/截图）；真实外部平台/PT 沙箱/多节点存储/mAP 99.6% 产物 `UAT_NOT_VERIFIED`。CLOSE-05 已核实：训练溯源与 ZIP 工作台已原生，存储导入已迁移，交付对话框共享 Vue presenter，未发现已核实的缺失能力。

## 2026-12-06 · FINAL-PRODUCT FP-01～FP-04 连续批次（分支 feature/external-algorithm-publishing）

**远端 HEAD**：`d33dd8f3`（FINAL-CLOSE 批次：CLOSE-01 池准入 `d76ff349`、CLOSE-02 基座一致 `7df8d42f`、CLOSE-03 可配置训练策略 `9a58dfb0`、CLOSE-04 扫描完整性 `5c093c93`、CLOSE-05/06 平台开关与矩阵 `d33dd8f3`）。此前 `fbba84be` 的 frontend run 已 success。VERSION.txt = `42.24.592`，PR #18 仍为 Open Draft，四份保护文档哈希匹配（本轮重新校验）。

**最新 CI**：`d76ff349`～`d33dd8f3` 的新 run 尚未完成，记 **CI_PENDING**；不把排队写成通过。历史 CI_PASS：`83fe8583`、`d984b89b`、`0d56527d`、`c9b0f0b1`、`0a2e5a3c`、`43536f8d`、`0e402495`、`fbba84be`（frontend）与 `402f7217`（三个后端工作流）。

**FINAL-CLOSE 未完成/边界**：CLOSE-04 代表性 1GB/10k 负载 **NOT_EXECUTED**（历史状态；AGENTS 禁止本机大批量生成，已由 2026-12-07 的 Run `47735471759` 在 GitHub-hosted CI 执行通过）；CLOSE-05 其余 Legacy 业务菜单（算法库/版本、转换交付、回退、归档）未逐项迁移；CLOSE-06 第 8 项仍 **尚未核实**（定向核查后无法复现，需现场路由与截图）。

**已落地（代码 + 本地定向验证）**
- FP-01：Train-only 池成员贯穿固定 ZIP/fallback/内容去重/freeze/PREPARE；负样本资格统一到 `training_label_tasks.confirmed_negative_ids`（正式 GT + 任务级回执）；真实 create→freeze→TRAINING_PREPARE→YOLO 数据集用例证明公共池与算法池负样本只进 Train 且标签为空；选材 UI 支持公共池↔算法池切换、仅 Train 提示，Test/评测不出现池入口（浏览器断言）。
- FP-02：创建期基座准入（新算法仅母模型、本地迭代仅正式当前指针、外部算法仅最新有效 PT，缺失/未就绪 409 不降级）；创建页展示继承标签、映射冲突、平台缺失与参数来源；基座被阻断时链接到算法库/训练环境/平台对接三个真实 Owner。
- FP-03：节点 `agent_url` 新增/编辑/展示；节点页提供基于真实 `node_agent.py` 参数的安装注册指引；训练环境页补齐母模型安装/取消（复用既有 `/base-models/assets/{id}/install`、`/installations/{id}/cancel`）与真实禁用原因；预设/手动资源档位互斥由浏览器用例固定。
- FP-04（部分）：训练选材显示服务端 total 与已选数量；公共池改为服务端分页契约、最新意向胜出、失败不伪造 0/空态并标注过期，且新增分类侧边栏与统一分类管理弹窗；算法池分页以服务端 page 为准并展示算法归属；素材库挂载/翻页越界回落到最后一页。
- FP-01.5（本地 `2efac66e`）：训练报告新增“指标可信度提示”，仅在 Val mAP50≥99% 时按真实报告事实提示小样本、缺少独立 Test、重复内容调整与核对清单，不伪造数据；现场 99.6% 产物缺失，根因仍 `UAT_NOT_VERIFIED`。

**验证边界**：以上均为 `LOCALLY_VERIFIED`（vue-tsc/build + 定向 Playwright 与定向 pytest）；`402f7217` 的 Remote Training Runtime / Training Input Integrity / External Algorithm Platform 三工作流已 `CI_PASS`；其后 SHA 的 Frontend Runtime Stabilization 曾因评测选材仍走池来源失败，已在 `e2bcbdf8` 修复并本地跑通，等待该 SHA 的 CI 结果，不写成已通过。

**未完成**：FP-02c 的逐版本 PT 状态展示与 e2e；FP-04 分类侧边栏已完成，素材库恢复页钳制已完成，剩余已选集清单；FP-05 服务端训练模板已完成（本地待推送）；FP-06 ZIP 分阶段耗时已具备，优化待真实数据；FP-07 Vue 收尾；FP-08 验收矩阵已建立（`docs/architecture/FINAL_PRODUCT_ACCEPTANCE_MATRIX.md`），待最终 CI/浏览器证据补全。真实 A800/远程 GPU/生产 OSS/NAS 与板端仍为 `UAT_NOT_VERIFIED`。

## 2026-12-06 · 独立评测 RC-1～RC-5 安全整改（RC-5 余一项）

**分支/SHA**：`feature/external-algorithm-publishing`；RC 起始 `4b072392`，批次提交
`c2944967`(RC-1) → `7ccac42a`(RC-2) → `3f02b299`(RC-3) → `d25c32d0`(RC-4) →
`9887d5fa`(RC-5 真实链路+请求契约) → `e4755149`(RC-5 三来源 SEL)。正式受理仍 409
`MODEL_EVALUATION_ADMISSION_DISABLED`，VERSION.txt `42.24.592`、AGENTS.md 与四份保护文档未改。

**已实现（代码 + 本地定向测试）**
- RC-1：`_task_authority()` 以 Task 为唯一权威。正式成功需同时满足业务 SUCCEEDED、对应
  MODEL_EVALUATION/同项目/同执行代次、Task 权威 SUCCEEDED、报告身份/摘要/计划/基准校验通过；
  `effective_status` 新增 `UNVERIFIED`，`report_authority` 暴露 state/reasons，历史状态筛选按
  权威有效状态（有界扫描 + `scan_truncated`），比较仅在 `formal_success` 时严格排名。
- RC-2：回执恢复先于版本/资格/冻结读取（模型删除、冻结过期、GT 变化不阻断原回执）；请求身份
  规范化并绑定 `preview_digest`；`bind_batch` 回读胜者；已有 Task 必须由持久 payload 证明
  evaluation/plan/version/algorithm 一致，墓碑任务拒绝复活、只报告 `task_deleted`；补偿删除绑定
  本请求 batch+plan。
- RC-3：血缘解析改 DFS（真实环=当前路径、共享祖先合并、内容证明仅用于直接父级）；祖先必须由
  Task/snapshot Owner 证明（存活或合法墓碑 + snapshot 匹配），拒绝原因逐节点记录；祖先暴露在
  **预检阶段**即排除并计入历史排除；祖先证据写入计划与确认摘要；执行门传入真实父任务 ID；
  `from-scratch（无祖先但证据完整）` 视为已证明而非未知。
- RC-4：`report_content_digest` 升级 `model-evaluation-report-v2`，绑定项目/算法/版本/协议/
  类别覆盖/弱标签/样本与框计数等；原图接口在服务前对有界实际字节做 SHA256 校验，字节变化返回
  `EVALUATION_IMAGE_BYTES_CHANGED`。
- RC-5：真实隔离全链路（真实 SEL→preview_digest→create→claim_next→真实 WorkerContext→
  Handler（确定性预测器+真实 PNG/GT/权重）→Test 暴露→Task 权威成功→报告→严格比较（通过）→
  原 UUID4 回执）；三来源真实 SEL（普通 + 项目公共池 + 算法池）验收；Vue 客户端请求体被真实
  preview/create 端点接受、幂等重放、闸门关闭仍 409。

**本地验证**：`124–126 passed`（桥接 / lineage / 评测单元 / usage / retirement API）；
`app` 导入正常。**未验证**：真实 PT/GPU 推理（全部为确定性预测器，`HARDWARE_PENDING`）。

**RC-5 真实后端浏览器链路（已补，FINAL-2）**：见下一节；原 4 个 `page.route` 模拟 API 场景保持不变，
新场景不再模拟任何关键业务 API。

**CI**：`3f02b299`(RC-3)、`9887d5fa`、`e4755149`、`b1c26a24`(FINAL-1) 的
Training Material Picker 与 Frontend Runtime Stabilization 均 **success**。以准确 SHA 的 CI 为准，
本文件不代替 CI。

## 2026-12-06 · 独立评测 FINAL-1～FINAL-3 验收收口

**FINAL-1（`b1c26a24`，两项 CI success）**
- 祖先证据 fail-closed：缺少 Task 或 snapshot Owner 时血缘节点一律未证明；`app.py` 的
  `task_lookup` 使用传入的祖先算法，要求父 Task 为本项目 TRAINING、其持久 payload 记录同一算法，
  墓碑也必须具备同一 payload 证明；评测集合同时含父子版本时不再误报环（真实环仍由递归路径捕获）。
- 幂等/补偿：回执恢复对已绑定 Task 校验持久 payload 身份；失败补偿只删除本请求自建且无 Task 的
  业务行，相同 UUID4 并发请求已绑定的行/任务不被删除。
- 正式报告：除摘要外新增 Task payload 意图、Task `result_ref` 与已发布产物（存在、digest 一致）；
  缺产物或 result_ref 被清空即 `UNVERIFIED`，不进入严格排名。
- 原图：改为向既有 catalog Owner 传入冻结 `expected_sha256`（Owner 自行校验代际并全程持有
  source byte lease），端点自身有界字节哈希保留为纵深防御。
- 本地：129 backend tests passed。

**FINAL-2（`9a720f80`，CI_PENDING/queued）**
- 新增 `tools/test_model_evaluation_server.py`（仅测试用、仅监听 127.0.0.1、临时目录、退出清理）：
  12 张真实 PNG、正式 GT、项目池/算法池各 1 张 confirmed-empty、已注册算法版本与真实权重字节、
  隔离 SQLite；挂载真实 picker/SEL、ModelEvaluationService、TaskRepository、Handler 与构建后 Vue。
- 新增 `frontend/tests/model-evaluation-real-backend.spec.ts`：真实 UI 选版本→跨三来源勾选
  8+1+1 张→真实 `selection-union` 冻结→资格预检与真实 `preview_digest`→隔离受理→
  `claim_next`+真实 `WorkerContext`/Handler（确定性预测器）→Task 权威成功→真实历史→真实报告
  （TP 7 / FP 3 / FN 1）→真实原图与 GT/预测框。并断言冻结成员恰好为勾选的 10 张（无 spare 混入）。
  截图：`test-results/vue-catalog/real-backend-{picker,preview,history,report}.png`。
- 真实链路暴露并修复 3 个前端缺陷：历史刷新把 DOM event 当 offset（`offset=NaN`→422/请求失败）、
  报告样本只认归一化中心框而后端发布像素角框、已缓存/展开样本不触发 load 导致叠加为空。
- CI：既有 frontend 浏览器 Job 增加 Python 3.12 与隔离后端依赖，同一 Chrome 运行启动真实服务。

**FINAL-3**
- 六层：L1 PASS（本机定向 + CI success）；L2 PASS（4 场景，本机 + CI）；L3 本机 PASS、CI_PENDING；
  L4 PASS（真实 Owner + 确定性预测器）；L5 **NOT_VERIFIED**（仓库无合法小 PT 产物，不下载）；
  L6 **HARDWARE_PENDING**。
- 正式受理仍 409 `MODEL_EVALUATION_ADMISSION_DISABLED`（仅隔离测试服务显式开启）；VERSION
  42.24.592、AGENTS.md 与四份保护文档未改；PR #18 Open Draft。

**CI**：`3f02b299`、`9887d5fa`、`e4755149`、`b1c26a24` 的 picker/frontend 工作流 success；
`9a720f80` 的 Frontend Runtime Stabilization 为 queued。以准确 SHA 为准，本文件不代替 CI。



## 2026-12-06 · 独立评测 R/A1/A2/B1/B2/C 六批交付（D 部分验收）

**分支/SHA**：`feature/external-algorithm-publishing`；本轮起 `20c905e0`，批次提交
`5121efb0`(R1/R2) → `dd73b3d7`(R3) → `5823633d`(A1) → `dbbd91d0`(A2) → `f23e020d`(B1)
→ `7b210d1f`(B2) → `37b74a3f`(C)。正式评测受理仍关闭（HTTP 409
`MODEL_EVALUATION_ADMISSION_DISABLED`），VERSION 不变，四份受保护文档未改动。

**已实现（代码）**
- R：多版本各自真实类别映射（`model_identity`），缺失/不完整冻结身份拒绝
  （`EVALUATION_SELECTION_IDENTITY_INCOMPLETE`）；SEL 桥接测试真正纳入
  `training-material-picker` CI；训练工作台滚轮测试改为可重试手势（不改断言）。
- A1：评测草稿作用域=项目+算法+操作者+用途+模型集合；`evaluationScope.ts` 统一
  生成 Journal key，精确清理；刷新恢复名称/参数/素材/模型；重开选材不再把 union
  引用当普通父引用；多版本负样本资格由服务端按目标模型类别解析
  （`evaluation_scoped_body`），逐张 10 张即真实冻结 10 张。
- A2：`preview_digest`（`confirmation_digest`）绑定成员/内容 SHA/正式 GT/
  模型权重与有序类别身份/历史资格/协议参数/祖先证据；create 强制核验，缺失
  `EVALUATION_PREVIEW_REQUIRED`、变化 `EVALUATION_PREVIEW_STALE`；已受理请求先
  回执重放；前端 UUID4 绑定一次确认意图；预检面板显示真实数量、排除原因与身份。
- B1：报告按 Evaluation ID 读取，含业务概况、真实整体/类别指标（微平均 F1 由真实
  TP/FP/FN 计算）、`NativeReportCharts` 真实阈值采样与混淆矩阵、
  `EvaluationSamplePreview` 原图 + GT/预测框（归一化框转像素角点），有界样本
  截断如实说明；新增按评测身份校验内容 SHA 的原图读取接口。
- B2：历史服务端名称/状态/版本筛选与分页；评测任务通过统一 Task 路由读取真实
  状态/阶段/进度/日志并统一取消（训练 reader_view 对 MODEL_EVALUATION 返回 404，
  旧入口无法定位任务）；比较超过 2 条不再静默替换，严格差异只在服务端
  strict-rank 通过时计算。
- C：`resolve_verified_model_ancestry` 递归祖先（多级/内容同源/循环/未知），
  预检摘要绑定祖先证据；执行前按冻结祖先查询祖先算法暴露；索引健康来自真实查询
  （删除硬编码 healthy）；Test 暴露写入携带执行身份（`usage_owner(context)`）；
  报告绑定 plan/模型/基准/执行代次/Task 权威与内容摘要，恢复时校验，读取暴露
  `report_authority`，比较拒绝非权威成功或摘要不符的记录；双连接证明预约随 Task
  同事务提交/回滚；无 plan 的历史 MODEL_EVALUATION 任务不能执行。

**已本地验证**：`tests/api/test_evaluation_selection_bridge.py` 29 项、
`tests/unit/test_model_evaluation.py` 36 项、`tests/unit/test_model_evaluation_usage.py`、
`tests/unit/test_training_material_usage.py` 25 项、`tests/api/test_retirement_evaluation_api.py`、
`tests/api/test_training_material_picker_api.py`、`tests/unit/test_negative_pool.py`
（合计 141+ 项）、`vue-tsc --noEmit`、`npm run build:app`。

**浏览器验收**：`frontend/tests/model-evaluation-workspace.spec.ts` 针对构建后的真实
Vue 应用，**4 个场景全部通过**（本地连续两次运行均 4/4）：
1. 逐张勾选 10 张 → 服务端一次 union 冻结恰好 10 个成员 → 资格预检显示 9 张可评测并生成
   确认摘要（含真实数字、排除原因、模型身份）；
2. 评测历史名称/状态筛选命中真实服务端参数 → 统一任务面板显示真实状态/阶段/进度/日志 →
   取消走统一接口；报告渲染真实微平均 F1、全部/已保留样本数与截断说明、原图 + GT 实线 /
   预测虚线图例与预测框；
3. 同基准比较的选择显式化：仅 1 条记录时按钮禁用、计数 0/2→1/2，不会与自身比较；
4. 取消唯一目标模型 → 版本集合真实变化 → 冻结评测集与旧确认被丢弃，模型区域出现持久
   「评测模型已变化，请重新选择并确认评测素材。」提示、提交按钮禁用、且没有发出任何 create
   请求。该场景的失效原因由独立 `scopeNotice` 承载（不再复用提交错误，避免被后续
   `preview()`/提交清空）。

选择器交互使用**重试真实手势**（最多 3 次重新打开并点击选项），与训练工作台滚轮测试同一原则：
重试动作、不放宽断言；若选择始终无法落地，最终断言仍会失败。断言（标签数、提示文本、按钮
禁用、`creates` 为空、无 pageerror）均未削弱。截图写入 `test-results/vue-catalog/`（CI
`frontend` Job artifact）。

**CI**：`training-material-picker.yml` 新增「Model evaluation selection bridge」
步骤与永久守卫（禁止 `label_sets[0]`、禁止 `if frozen_identities:`、要求执行身份
owner、禁止硬编码索引健康）；Vue 规格由既有 `frontend` Job 的
`npm run test:browser` 自动执行。真实 CI 结论以准确 SHA 为准，本文件不代替 CI。

**下一步**：A) 为失败的三条浏览器场景建立独立 fixture 后补齐；B) 若要申请正式
受理开放，需用户明确授权，并在隔离配置实跑一次 create→Worker→报告→比较全链路
与真实 PT 权重（当前仅有模拟推理）。未验证 GPU/板端/外部平台能力仍为
`HARDWARE_PENDING`。

## 2026-12-05 · PERF-0～4 证据有效性与热路径审计

**结论**：当前 SHA 未发现已复现的性能缺陷，本轮无业务代码修改。历史 20 万基线只能证明历史 SHA 的隔离环境，不能冒充当前 SHA 或生产。主要发现是**验收覆盖缺口**：全部浏览器性能脚本仍打开 Legacy `/`，没有覆盖正式 Vue `/app/`；SEL 多来源组合没有 20k/30k 实测。

| 场景 | 历史证据（SHA/规模） | 历史指标 | 当前有效性 | 复测入口 |
|---|---|---|---|---|
| 素材首屏/深页 | `66ec7d70`，200k 素材/40k GT | 首屏 P95 11.88ms；深页 P95 45.06ms；固定 6 SQL | 历史隔离，当前 `NOT_VERIFIED` | `training-material-picker.yml` 规模 Job |
| 20k 冻结（含历史） | 同上 | 801.74ms；241 SQL | 历史隔离；SEL 后未复测 | 同上 |
| 20k 冻结（历史排除） | 同上 | 1,443.32ms；281 SQL | 历史隔离；SEL 后未复测 | 同上 |
| 20k 摘要 | 同上 | P95 596.92ms；52 SQL | 历史隔离；SEL 后未复测 | 同上 |
| 选材首页 | 同上 | P95 36.11ms | 历史隔离 | 同上 |
| 20k/30k 多来源 union/补选 | 无 20k 数据；仅 `sel03` 小编排 | 无稳定指标 | `IMPLEMENTED` + 小夹具 | 需新增/触发规模专项 |
| 110 算法/1,100 版本 | 同上 | 摘要 11.26ms；全量 22.34ms；无模型二进制打开 | 当前 task/query 代码有变化，`NOT_VERIFIED` | 既有 CI 性能 Job |
| 1,160 任务 | 同上 | 列表 6.45ms；深页 6.31ms | 同上 | 既有 CI |
| 报告 | 同上 | 4.37ms；固定 SQL | 同上 | 既有 CI |
| 1,000 转换历史 | 同上 | 冷扫 4,673.97ms（I/O）；暖 3.94ms | 同上 | 既有 CI |
| 20k AI 候选 | 同上 | 分页 P95 75.25ms；兼容 `all_items` 7.73MB | 生产消费者使用 `iter_items` | 既有 CI |
| Vue `/app/` 页面 | 无 | 无 | `NOT_VERIFIED` | 需补 Vue 性能冒烟 |

**代码变化**：`material_repository.py`、`training_material_picker_api.py`、`training_selection_reference.py`、`negative_pool.py`、`training_tasks.py`、`material_governance_service.py`、`quality_analysis_service.py`、`task_runtime` 在基线后均有变化，历史数字不能直接沿用。

**定向源码核查未发现新 N+1**：负样本资格按 500 条批读；显式补选上限 2,000 且按批；冻结枚举仍为 5,000/页；AI 服务使用 `iter_items`；读路径不打开模型二进制。`replay_selection_request` 仅在重放时读取最终清单，TTL/大小/成员/摘要校验是完整性要求，不是正常热路径。

**PERF-1 覆盖缺口**：`page-loading-performance`、`algorithm-list-performance`、`material-pagination-performance`、`report-first-paint-performance`、`algorithm-report-scroll-performance`、`training-material-picker-performance`、`training-task-performance` 均 `page.goto('/')`，只覆盖 Legacy；Vue 正确性有 `app-shell`/`lazy-pages`，但没有首屏/交互性能断言。未发现重复请求或轮询泄漏的源码证据，未做最小整改。

**PERF-3 建议**：在现有 GitHub-hosted 规模 Job 上补测当前 SHA 的 20k 普通、项目池、算法池、多来源 union、补选及 TRAINING_PREPARE 分阶段；记录 SQL 次数、成员数、响应字节、RSS、写锁时间和冷/暖态。20k 摘要历史 P95 已接近提议的 500ms 参考，但该目标未经产品签认，不作为硬阈值，也不在本轮改语义。

**PERF-5/6 最小方案**：先只读触发当前 SHA 的 20k/30k/200k 规模 Job 并保存原始 JSON；再补一个 Vue `/app/` 首屏/路由切换的性能冒烟；最后按同口径决定是否需要优化。未触发本轮规模 Job，当前规模结论保持 `NOT_VERIFIED`。

## 2026-12-05 · UI-5G 全功能等价性最终收口

- 菜单/路由：`app-shell` 8 项、`advanced-menu-integration` 10 项通过；保留原分组/顺序、“算法库”名称、素材库标注台入口、项目/算法/版本身份、深链/刷新/返回与未保存保护。
- 标注台：`native-materials` 真实 Vue 流程覆盖查询、打开 `materials/annotate`、Annotorious 画框、类别过滤、草稿刷新恢复、保存响应丢失与“核对保存结果”回执；未替换编辑内核。
- 视频切帧：`native-video-tasks` 2 项通过；现有 Worker 隔离证据保留，未重复真实抽帧。
- 素材删除、AI 正式入库后重复审核、批量范围、ZIP 正负样本/无标注分组分别由 `native-material-delete-storage`、AI review、`native-zip-import-ownership` 既有证据覆盖。
- 矩阵状态已更新：菜单/标注/视频转“已等价”；权限/成员仍“未验证（不适用）”；平台 vendor/chip 选择器与高级场景配置“合理保留 Legacy”。
- 本轮所有批次未发现需要修改的业务代码缺陷；未新建 Owner，未改 SQLite/PG 权威、Scheduler、Worker、Agent、TaskRepository。

**生产 UAT 清单（本轮不连接生产）**：A800 节点 8030 可达/心跳/安装按钮/隔离命名空间；真实新畅联登记后的 PT 唯一性与未登记列表刷新；真实厂商转换与板端；正式 OSS/NAS 发布/清理；权限/账号矩阵；生产迁移 cutover；20k/30k 规模性能另立专项。

**下一阶段性能专项建议**：优先 picker 20k 跨页冻结/合并、素材分页与缩略图、算法列表 110 项、报告长列表滚动、节点轮询；只做只读基线与隔离数据，不混入功能等价整改。

## 2026-12-05 · UI-5F 节点、资源、存储及系统管理验收

- 服务节点页为既有只读总览：节点/Agent 列表、在线/离线、安装能力、资源探测、本地使用状态和安装任务回执均读取服务端；写操作与完整节点管理保留 Legacy 入口，未新建第二套节点 Owner。
- 状态语义区分：在线但未具备安装能力、离线/不可达、探测无 GPU、资源使用未核验、安装回执未核验；前端不放宽服务端资格。
- 存储源、AI 辅助配置、平台对接、迁移中心继续使用原 Owner；项目身份/登录/服务端授权未改，未新增 RBAC。
- A800 历史问题（127.0.0.1:8030 不可达、心跳未建立、安装按钮灰色、Linux 隔离命名空间校验失败）仅做代码/状态语义核查；本轮不连接生产、不改变节点配置，列入 UAT。
- 定向浏览器：`native-service-nodes`、`native-node-rotation-corrupt`、`service-nodes`、`native-material-delete-storage` 共 **7 passed**。未发现高优先级缺陷，无业务代码变更。

## 2026-12-05 · UI-5E 转换、发布及新畅联验收

- 转换环境、厂商/芯片/格式/精度、转换任务、执行节点、历史、失败原因和模型下载入口保留；转换记录与详情继续使用原转换 Owner。
- 模型发布/外部交付/回执、新畅联算法同步、未登记列表、登记、PT 权重与历史转换记录沿用方案 B：只导入通用且符合资格的 PT，历史素材不回灌，已退役版本不被自动同步重新导入。
- 生产反馈点复用既有权威证据：`test_history_sync_imports_versions_and_weights_idempotently`、`test_history_sync_preserves_surviving_versions...`、`test_second_pt_cannot_silently_replace_the_version_base`、`test_published_local_model_is_reused_without_downloading`、`test_external_imports_*`。未发现新的真实缺陷。
- D12 禁用、HTTP 409、外部资产引用/退役保护未改；未访问真实新畅联/OSS/NAS，未执行真实转换、下载或删除。
- 定向验证：前端 `native-conversion-history`、`native-model-delivery`、`native-external-migration`、`native-changlian-details` 共 **14 passed**；后端外部同步/转换导入/权重子集 **55 passed**。
- 上游厂商硬件、板端与真实外部交付能力：`HARDWARE_PENDING`。厂商/芯片完整选择器继续保留 Legacy 合理入口。

## 2026-12-05 · UI-5D 算法库、母模型、训练及报告验收

- 算法库保持“算法库”名称、横向卡片和版本原位展开；版本详情、历史操作、当前/最新/实际继承基座身份、下载/安装/来源/资格原因、母模型管理与安装入口均保留原 Owner。
- 训练创建保持项目/算法/版本预选、最新合格版本继承、参数与默认值、正式 GT/标签/负样本合同、Train/Test 分离、固定 ZIP 与首次纯负样本保护；未重新开发 SEL 能力。
- 最长训练时长 `time=0` 在原合同中被规范为 `None`（不限制），随后才校验 `0.1~720` 小时；本轮核查源码，未改变产品定义。
- “上一版本继承”沿用最新成功版本解析；既有 `test_iteration_base_endpoint_ignores_failed_attempt_and_uses_latest_success` 覆盖失败尝试不夺取继承权。
- 训练任务状态、进度、日志、恢复/取消/删除仍由 task runtime 服务端回执驱动，前端不伪造停止/恢复/成功。
- 报告保持五分区、深链、溯源、Val/独立 Test/最佳 Epoch/版本保存指标区分；独立评测继续只读冻结证据，P0-TRAIN-01/02 与 SEL-03 合同未变。
- 定向浏览器：`catalog-management`、`native-training-report`、`native-training-actions` 共 **9 passed**。未发现需修改的高优先级缺陷。

## 2026-12-05 · UI-5C AI 任务与审核等价核查

- AI 创建、任务详情/状态/操作与审核工作台均使用原 AI task、CandidateStore、批量审核/转池和正式 GT Owner；未新建平行审核状态机或正式入库链路。
- 定向浏览器回归：`native-ai-create`、`native-ai-tasks`、`native-ai-review-decision`、`native-ai-review-draft` 共 **4 passed**。
- 审核页继续以任务身份进入，候选、草稿、回执与正式 GT 分离；已入库/正式锁定状态由原服务端合同阻断重复审核，前端不自行放宽。
- 本轮未发现高优先级功能缺口，UI-5C 无业务代码变更；原 Legacy 审核工作台入口保留。

## 2026-12-05 · UI-5B 素材治理与标注等价核查

- 素材库、上传、ZIP、数据集、项目/算法负样本池、标签管理与标注台入口均存在并继续使用原 Owner；未新建平行上传、数据集、池或 GT 链路。
- 定向浏览器回归：`native-materials`、`native-material-datasets`、`negative-pool`、`label-management`、`native-zip-import-ownership` 共 **10 passed**。
- 标注台 Vue 页面保留 `FormalAnnotationEditor` 的 Annotorious、快捷键、undo/redo、草稿/待核回执与正式 GT API；完整深度交互未在本轮重新实测，原 Legacy 标注工作台保留，不宣称全量等价。
- 本轮未发现需要修改的高优先级功能缺口，因此 UI-5B 无业务代码变更；不删除原入口、不改正式 GT Owner。

## 2026-12-05 · UI-5A 功能与入口等价矩阵

以 Legacy 实际能力、`EXISTING_FEATURE_PRESERVATION.md` 和当前 Vue 路由为基线，增量矩阵已写入台账。结论：

- P0 入口（素材、ZIP、负样本池、标签、标注台、AI 创建/任务/审核、算法、训练、报告/评测、转换、发布、畅联、节点、存储）**未发现“菜单存在但无真实闭环”**；重点动作仍调用原 Owner。
- 素材、标注、AI 范围无高优先级 Vue 缺失；现有 Vue 页面与 Legacy 完整工作台并存，未删除原入口。
- 权限/成员管理在 Legacy 也无独立页面，属平台/账号边界；未新建平行 RBAC。
- 平台 vendor/chip 完整字典选择器、高级场景评测配置继续保留 Legacy，列 P2；不在 UI-5B/C 强行重写。
- 既有 UI-0～3、UX-G0～G6 成果保留；未做全站视觉重做。

## 2026-12-05 · SEL-03B/C 验收与 SEL-F 收口

### SEL-03B 永久训练暴露保护

- 同一算法 Train/Val 实际暴露后，正式 Test 禁止由 `TrainingMaterialUsage` 在执行/评分阶段拒绝（`TRAINING_TEST_HISTORY_EXPOSURE`），不依赖版本、任务或模型产物仍存在。已确认负样本与正样本同权。
- 版本退役只删除 `algorithm_versions` 记录，从不写入 usage authority；任务删除只删除任务行，`training_material_usage`/`training_usage_tokens` 保留。新增用例 `test_deleted_terminal_task_keeps_content_exposure_for_later_test` 证明删除终态任务后，同内容重新登记仍被 Test 排除。
- 既有用例继续覆盖：同内容重命名/重新上传、衍生原图、不可拆来源组、祖先/外部权重血缘、Val 暴露、已观察 Test 反向隔离、活动预留与取消、部分观察、未知/可能/已用区分、其他算法合法复用。
- 草稿仅“已选择未执行”不当作永久事实；失败/取消若已记录首批执行或 Test 观察则保留暴露。
- 固定 ZIP、随机 Test、独立 Test、显式 ID、冻结/派生/组合引用最终都在同一 prepare/评分合同消费。

### SEL-03C 正式评测可信度

- `verified_independent` 才可进入严格独立排名与 Benchmark 复用；`assumed_unseen` 保留为健康索引下的显式未知合同，明确提示，不冒充 verified；`known_exposed`/`unavailable` 拒绝正式 Test 或降级不可信。
- 索引异常（partial schema、查询失败、身份缺失）`fail-closed`；健康但不完整覆盖仍按 `assumed_unseen_v1` 准入并标记 `test_historical_independence_assumed`。
- 严格排名 `evaluation_strict_rank_evidence` 要求 verified independence、benchmark identity、bundle binding 与 protocol；`compare_evaluations` 对 assumed 只作描述性比较，不能生成“同基准严格提升”。
- Benchmark 复用要求 `verified_independent`、当前来源版本、bundle_verified scope 与 snapshot truth 一致；新增 `test_benchmark_reuse_rejects_assumed_unseen_history`。
- 模型/任务/snapshot/GT/标签/protocol 绑定缺失时，`build_evaluation_truth` 与 `analyze_evaluation_trust` 拒绝或降级；不伪造可信结果。
- 新畅联导入 PT 的缺失历史/外部权重血缘沿用 assumed/unknown 合同与 `unknown_parent_version_ids`，不视为 verified。
- 独立评测页面/API 均为只读冻结结果（`training_evaluation_api` GET/report/trust/samples/review），没有“启动新评分”入口；未编造新入口。

### SEL-F 收口

- 发现并修复真实缺陷 1：多来源或旧版 union 已发布后响应丢失、来源引用随后过期，重放同一 UUID4 会在 `read_selection` 处 422。现由 `replay_selection_request` 先读取不可变请求 manifest，校验 context 与稳定 scope 后直接返回原回执；scope 变化仍 422。多来源与旧单引用 union 均覆盖。
- 发现并修复真实缺陷 2：Legacy 在“另一来源已冻结、当前来源手工补选”时，确认按钮因当前 `reference` 为空而直接走显式提交，绕过 union。现只要存在冻结 journal 就交给既有 `confirmVue` 合并。
- 新增 Legacy 独立浏览器用例：冻结普通素材 → 切项目池手工补选 → union 响应丢失 → 刷新 → 再次确认复用同一 UUID4，最终组合引用正确。
- 验证分级：本批功能 `LOCALLY_VERIFIED`；`0b70c1ad` 已有 68 SUCCESS/0 FAILURE、2 IN_PROGRESS（独立核验），本轮新 SHA 待 CI；Windows Contract 精确重跑 `CI_PASS`（c731387c Job 级）；真实硬件 `HARDWARE_PENDING`；生产/全量 UI-5 `NOT_VERIFIED`。
- 未完成：新 SHA CI、普通素材跨算法负样本产品政策、Legacy 其他旧交互的 UI-5 等价性。UI-5 建议：先做入口/能力矩阵与 Vue/Legacy 等价对照，小夹具验证冻结/补选/历史查询/错误恢复，不做全站美化或新 Owner。

## 2026-12-04 · SEL-01/02 最终补缺与 SEL-03A 入口审计

### SEL-01/02 最终补缺

- `selection-union` 的 `source_refs` 现支持每个来源在冻结引用之外附带**有界显式补选**（`image_ids`，合计最多 2,000）。池来源补选必须属于声明项目/算法池并具备正式负样本资格；普通来源补选与显式选择一样走 Train 历史或独立 Test 正式 GT 资格；随后与引用成员合并、去重并返回各来源/请求/去重计数。
- Vue 与 Legacy 在冻结范围存在时不再拒绝少量手工补选。每来源显式选择独立记录，确认时交给现有 union Owner；浏览器只提交引用和小补选，不下载整库 ID。
- 最终 union 回执持久化：响应丢失、刷新或来源引用过期但组合引用仍有效时，按同一稳定范围复用原 UUID4 和回执；用户编辑范围后稳定范围变化，旧回执不会被静默采用。Vue/Legacy 复用同一 sessionStorage journal 机制，没有新增第二套状态 Owner。
- 验证：union/source 28 项、训练请求选择 18 项、Node 63、前端浏览器 13、真实 Chrome picker 8。新增服务器用例覆盖补选去重、池成员、正式负样本、Train 历史、Test GT、来源过期后组合引用可消费；Vue 新增“冻结排除 + 池补选 + 响应丢失 + 刷新 + 同一 UUID4 + 回执复用”。

### SEL-03A 正式评测入口只读审计（P0-TRAIN-01）

以下只读审计基于当前源码，不启动 SEL-03B/C 代码整改。

| 入口 | 实际 Owner | 历史暴露 | 内容/衍生 | 来源组 | 祖先/权重血缘 | 历史未知 | 最终消费/可信度 | 已有测试 | 真实缺口 |
|---|---|---|---|---|---|---|---|---|---|
| Vue 训练创建（训练/独立 Test/固定 ZIP/负样本池） | `TrainingCreate.vue` → `resolve_training_split` → prepare child | 选择时历史筛选 + prepare 复核 | 内容 SHA、标注摘要、重复诊断 | `group_id`/near-duplicate 组 | 版本/任务 lineage，不按素材来源继承权重 | `new_for_algorithm`/Test unknown fail-closed | 冻结 payload → TRAINING_PREPARE → 训练 | native 13、browser 13 | 无 |
| Legacy 训练工作台 | `training-submit.js` + `training-material-picker-runtime.js` → 同一 API | 同左 | 同左 | 同左 | 同左 | 同左 | 同左 | training-picker 3 | 补选/回执恢复已实现，缺独立 Legacy 刷新用例 |
| 显式 Train/Test ID | `training_create_service` | 提交/准备两阶段 | `assert_training_duplicate_safety` | 组件/近重复组 | 版本 lineage | 未知历史拒绝 | 冻结后准备 | `test_training_request.py` | 无 |
| 随机 Test（同一池） | `training_splits.build_split_manifest` | 逐成员 | 组件保留、泄漏断言 | `_component_keys` | 版本 lineage | 未知历史 | 训练内 Test | `test_training_splits.py` | 无 |
| 独立 Test | 选择引用/显式 + `resolve_training_selection` | Test 历史 + 正式 GT | 与 Train 内容冲突检查 | 组件 | 版本 lineage | 未知历史拒绝 | 训练内 Test | `test_training_request.py`、union 21 | 无 |
| 固定 ZIP Test | `read_fixed_zip_references` + `current_source_proof` | 源证明 | ZIP 源摘要/三组引用 | ZIP 组件 | 版本 lineage | 源证据变化拒绝 | 固定三组训练 | `test_remote_training_prepare_task.py` | 无 |
| 历史固定 Test 基准复用 | `remote_training_tasks._resolve_benchmark_reuse` | `historical_independence` 严格核验 | Benchmark scope 摘要 | 冻结 Test 组 | 来源版本 lineage | `assumed_unseen/known_exposed/unavailable` 拒绝 | 训练报告复用基准 | `test_remote_training_prepare_task.py` | 无 |
| 冻结/派生/组合引用 | `training_selection_reference` + `selection-union` | source scope + context | 成员冻结、去重、来源复核 | 多来源 | 版本 lineage | 5 组 Revision | 准备阶段消费 | `test_selection_union_roles.py` | 无 |
| Benchmark 快照 | `build_evaluation_benchmark_scope` | snapshot 冻结 | content/GT/label 摘要 | 冻结 Test | 版本 lineage | scope 缺失即不可信 | 评测可信度 | `test_training_evaluation.py` | 无 |
| 正式评测结果发布/可信度 | `build_evaluation_truth` + `analyze_evaluation_trust` | 不替换历史 GT | 模型/任务/snapshot/protocol 绑定 | 冻结 Test | 版本 lineage | 绑定缺失/未知状态降级 | `trusted` 才参与准确率/对比 | `test_training_evaluation.py`、`test_evaluation_reader_views.py` | 无 |
| 评测数据导入 | 未发现独立入口 | — | — | — | — | — | 评测样本只读，不可直接加入训练集 | `test_evaluation_reader_views.py` | 不编造入口 |
| 直接 API | `training_create_api` + `selection-*` | 同服务端 Owner | 同左 | 同左 | 同左 | 同左 | 同左 | API 28+18 | 无 |

**结论与最小 SEL-03B/C 方案**：

1. **已证实无绕过**：Test/固定 ZIP/Benchmark 复用的最终消费都经过服务端冻结；固定 ZIP 禁止 Benchmark/补数据/删减；Benchmark 复用拒绝历史未知、来源版本变化和前端 Test 清单；评测可信度要求 model/task/snapshot/protocol 与冻结 benchmark scope。
2. **待产品确认（不作为已证实安全缺口）**：普通素材来源是角色中性的；其他算法专属负样本若通过正式 GT/历史检查，可被当作普通 Train/Test 素材使用。负样本池来源合同本身不能被绕过（池成员/正式资格/标签均校验）。若产品要求“任何入口都禁止跨算法使用专属负样本”，需要新增正式政策与 Owner 决策；SEL-03B 最小方案是在普通来源冻结/显式补选处增加跨算法负样本成员拒绝，并保留合法对照；未获授权前不实施。
3. **验证缺口（SEL-03C 可选）**：Legacy 补选/刷新恢复目前只有代码与 Node 覆盖，缺一项独立浏览器用例；不涉及新业务 Owner。

## 2026-12-04 · SEL-FIX-01/02/03 CI 与多来源组合补缺

SEL-FIX-01：修正 `test_u3_picker_business_postgres.py` 的旧夹具。目标算法现在有真实算法资产与标签合同，池浏览成员（目标正样本、未确认负样本）和正式冻结成员（仅已确认负样本）分开断言，其他算法专属负样本与显式组合非法项均被拒绝；SQLite/PostgreSQL 成员一致性保留。隔离 pgserver 下该文件 36/36 通过。

SEL-FIX-02：`selection-union` 含负样本时必须提供训练标签；任何含负样本的引用标记为角色绑定，旧引用成员需重新通过正式负样本复核；`negative_ref` 的项目/算法来源对称绑定（无来源旧引用仅按算法兼容）；`positive_extra_ids` 补齐历史、活动预留与 Revision 预检。新增真实 TRAINING_PREPARE 跨角色 content-hash 重复用例，证明由既有 duplicate-safety Owner 拒绝，而非仅 ID 交集。

SEL-FIX-03：`selection-union` 新增有界 `source_refs`（ordinary/project/algorithm，最多 3 个），逐引用校验来源、角色、项目、算法、标签、Revision 与 required_scope，池引用逐成员复核正式负样本资格，再真实合并去重并返回各来源计数、请求计数与去重计数；旧单引用字段和响应结构保持兼容。Vue 与 Legacy 每个来源使用独立冻结 journal，可分别冻结、排除、恢复并在确认时一次合并，切换来源不清空已冻结来源；浏览器只提交引用和小计数，不下载整库 ID。

验证边界（LOCALLY_VERIFIED）：PG 业务套件 36 项；union/source/negative-review 29 项；训练请求选择子集 14 通过 3 跳过；多来源 TRAINING_PREPARE 精确成员；Node 63 项；前端浏览器 12 项（含 Vue/Legacy 多来源冻结与刷新恢复）；三档视口证据 `D:/lab/sel03-evidence/screenshots`（9 张）。全量 CI、生产与真实硬件待准确 SHA/独立证据。

## 2026-12-04 · SEL-02C 选材来源 UI

本段所在提交在 Vue 与 Legacy 训练选材工作台接入三类来源：普通素材、项目公共负样本池、当前算法专属负样本池。切换来源只改变筛选与分页，不清空已选；冻结范围固定来源身份后禁止静默改源。Vue 顶部汇总按来源显示已选数量、去重后数量与冻结排除数量，冻结范围标注来源；池来源只允许正式已确认负样本，角色列显示资格。Legacy 的素材范围下拉与请求参数同步携带 `negative_pool_scope`，计数行标注当前池来源。界面不展示底层引用、UUID 或 Revision。

验证边界（LOCALLY_VERIFIED）：SPA/Catalog 构建与离线校验通过；`native-training` 8 项与 `training-picker` 2 项浏览器通过，新增来源切换断言与 33 张三档视口证据（`D:/lab/sel02c-evidence/screenshots`，含 Vue 项目池/组合选择与 Legacy 项目池/算法池）；Node 合同 63 项、来源合同 pytest 7 项通过。CI、生产与真实硬件待准确 SHA/独立证据。

## 2026-12-04 · SEL-02B 同角色组合与 Train/Test 隔离

本段所在提交把 `selection-union` 扩展到 Train 与独立 Test：同角色的普通素材与两类负样本池可合并，重复成员按身份去重，返回服务端真实冻结数量。Train 组合校验独立 Test 冻结引用或显式范围不重叠；Test 组合必须提供 Train 冻结引用或显式范围，并逐个成员执行正式 GT、历史暴露、活动预留与未知证据准入，合法 Test 组合不会被整体拒绝。派生引用可作为组合正样本来源，组合引用可被真实 TRAINING_PREPARE 消费；固定 ZIP 引用继续因 `required_scope` 被拒绝，响应保持 `selection_ref` + `count` 原结构。

验证边界（LOCALLY_VERIFIED）：新增 `tests/api/test_selection_union_roles.py` 9 项（同角色去重与真实计数、跨角色显式/冻结冲突、Test 合法组合、缺失 Train 范围、未标注成员、其他算法专属负样本、固定 ZIP 引用、派生引用组合、历史暴露对照）；新增 `tests/api/test_training_request.py::test_sel02b_union_references_reach_real_prepare`，真实 Scheduler + TRAINING_PREPARE 冻结 Train/Test 联合引用并断言精确成员与角色不重叠；picker/source/summary/negative-review/w10 回归 133 项通过；训练请求选择子集 12 通过 3 跳过。浏览器与全量 CI 以准确提交为准；SEL-02C 待实施。

## 2026-12-04 · SEL-02A 双负样本池来源合同

本段所在提交在既有 `training_material_picker_api`、`negative_pool`、`training_selection_reference` Owner 内增加 `negative_pool_scope=project|algorithm`：项目公共池取项目成员但排除其他算法已认领素材，当前算法池沿用原算法关联；`negative_pool_only` 保持算法池兼容语义。冻结、派生、`selection-union` 与显式 ID 核验统一要求：必须属于声明来源，且正式 GT 或本算法上下文的负样本确认记录证明为已确认负样本；目标存在、未标注、待审核、待确认素材不进入正式负样本。冻结池来源强制 `sample_role=confirmed_negative`，派生对父母引用中的成员复核正式负样本资格；批量选择继续只解析筛选结果，由确认/冻结/组合环节按来源复核。Vue 的来源字段随身份传递，Test 公共池入口改为真正的 project 来源。

验证边界（LOCALLY_VERIFIED）：新增 `tests/api/test_negative_pool_source_contract.py` 7 项（项目/算法池合法与非法对照、待审核成员拒绝、外部算法专属负样本拒绝、目标存在成员拒绝、正式确认记录通过、陈旧 Revision、未知标签、Test 冻结/派生）；`tests/api/test_training_material_picker_api.py`、`tests/unit/test_training_material_picker_pool_filters.py`、`tests/unit/test_training_selection_reference.py`、`tests/api/test_training_material_selection_summary_api.py`、`tests/api/test_training_negative_review.py` 共 102 项通过；训练请求 selection/negative 子集 10 通过 3 跳过；SPA 构建与 native-training 8 项、training-picker 1 项浏览器通过。PG 只读投影一致性与全量 CI 以准确提交为准；SEL-02B/C 待实施。

## 2026-12-04 · SEL-01B 冻结选材跨页排除与 Train/Test 独立引用

本段所在提交把 SEL-01A 的 `selection-derive` 接入 Vue 与 Legacy 选材：服务端冻结范围、跨页排除/恢复/清空排除、UUID4 幂等回执、刷新恢复，Train 与独立 Test 分别保存引用和数量。父引用过期时只复用与当前排除列表精确匹配的回执；仍有等待回执时按原请求身份重放；过期且存在未确认修改时明确阻断，不再静默退回旧的较宽回执（Vue、独立 Vue 选择器、Legacy 三处一致，规则收敛在 `static/modules/training-draft.js`）。Legacy 冻结确认也走同一服务端回执复核（读取 revision 与 `selection-summary`），原真实 Chrome 冻结用例补齐对应隔离 mock。`selection-summary` 接受与 `role=test` 匹配的 `test_selection_ref`，混用双向引用或角色不符返回 422；Test 冻结要求正式 GT，Train 既有范围不变。

验证边界（LOCALLY_VERIFIED）：`tests/frontend/training-frozen-edit.test.mjs` 4 项加原 58 项 Node 合同全部通过；`native training: sel01b` 与 `training-picker` 两项隔离浏览器通过；`tests/api/test_training_request.py -k sel01b` 走真实 SQLite TRAINING_PREPARE，Train 8→7、Test 3→2 精确成员；`tests/api/test_training_material_selection_summary_api.py` 与 `tests/unit/test_training_selection_reference.py` 24 项通过；SPA/Catalog 构建及离线校验通过；真实 Chrome 冻结浏览器文件 8 项通过。全量 CI 以准确提交为准，生产与真实硬件待验；SEL-02A/B/C 待实施。

## 2026-12-04 · SEL-01A 冻结范围派生

本段所在提交增加 `selection-derive`。部署与前端接入待后续授权。原父引用加完整排除列表可恢复成员，确认时一次冻结，复用现有 Revision、引用配额和 UUID4 幂等回执。隔离 SQLite 定向覆盖 8→7→8、并发重放、陈旧 Revision、固定 ZIP 和独立 Test 的 GT/历史资格。SEL-01B、SEL-02、SEL-03 待实施。

## 2026-12-04 · UX-G2 至 UX-G6 全局推广

G2 `2b55ebee` / `d8181acb`、G3 `816ac30e`、G4 `f95f74e3`；标题断言回归 `c6947e04` 的 Frontend、三个 Browser Navigation 分片和 P1Z 通过。G5 `65722919` 聚焦总览、质量、场景检测及正式管理页面。G6 见本段所在提交，复验 AI 创建和审核、独立评测、双负样本池、母模型资格、Legacy 菜单键盘与刷新恢复，以及真实隔离视频的 5 抽帧、1 排除、4 入库。

交付证据见 `D:/lab/aixunlian-ux-evidence/global/UX-G2-G6-visual-review.zip` 和同目录覆盖清单。按场景区分模拟 API 与隔离真实后端；CI 看准确提交。设计目标待产品统一核验，生产和硬件待验。SEL-01/02/03 未实施，原完整选材与评测入口保留。

## 2026-12-04 · 五个视觉样板定向精修

公共主题沿用 UX-G0/G1。旧样板 A/B 为 `70a9dd0d`，旧样板 C/D/E 的工作区证据与 `594bfcd4` 的 Diff 一致。UX-S1 `6cfdd48d` 调整任务详情首屏，UX-S2 `1668406f` 整理训练配置与摘要，UX-S3 `9fb36c96` 精修算法卡片和素材批量操作。转换弹窗精修见本次提交。隔离浏览器证据位于 `D:/lab/aixunlian-ux-evidence/UX-S-visual-review.zip`，清单记录各场景的提交和视口。

统一视觉复验待确认。完整 CI 以各准确提交为准，生产与真实硬件待验。SEL-01/02/03 及 UX-G2 至 UX-G6 不在本轮实施范围。

## 2026-12-04 · UI-3D / UI-3E 报告与模型交付

UI-3D 7676fc08 与任务报告指标补缺 1377f52f 已推送。报告概况和训练溯源复用已绑定版本的详情读取，正式独立评测全入口矩阵待验。UI-3E 保留转换参数解析、受控下载和交付回执 Owner，增加交付确认弹窗、选项身份与资格信息。证据目录 D:/lab/aixunlian-ui-3e-evidence/。隔离浏览器使用合成转换和交付响应；真实硬件状态待核验。

## 2026-12-04 · UI-2D 视频切帧

基线 `8c67d64fb47440b8bd6474a11a477b26e05f9e1e`。Vue 切帧沿用 v33 任务、暂存帧和原入库回执。隔离 Chrome 经 Legacy 上传并真实生成 5 帧，Vue 全选后排除 1 帧，丢失响应并刷新后核对原任务，Worker 实际入库 4 帧。三档截图交付目录 `D:/lab/aixunlian-ui-2d-evidence/`。现有上传任务和 Legacy 入口继续保留。

## 2026-12-03 · UI-2C 与素材/标注收尾

基线 `4e6e3f5420a3fd3f125d2614f9548841abc41a48`。原 detached 提交和旧分支提交分别归档于 `refs/archive/ui2c-entry-detached` 和 `refs/archive/ui2c-entry-original-local`，继续使用正式研发分支。AI 素材范围先冻结当前筛选，再用原摘要、创建接口应用排除项。实际素材清洗继承原选择合同并按预检版本提交。确认无需清洗复用现有筛选排除项、预检 Revision、冻结和 Worker 回执。8 张排除 1 张后仅 7 张进入无需清洗状态，旧 Revision 和全排除提交继续阻断。素材预览解码后才显示 GT，正式标注待核请求版本未变化时继续锁定重复保存。AI 审核原正式入库 Owner 不变。三档截图及记录位于 `test-results/ui-audit/ui-2c/`。止于 UI-2C。

## 2026-12-03 · UI-2A / UI-2B 素材与标注

基线 `37ecde991c6d18830b7dab62ffded9f1026a7283`。本地旧候选 `db2ab3cc` 的前端、静态资源和测试与基线一致，远端增加的 P0-TRAIN-01 / 02 正文完整保留。素材库继续以 v61 分页、正式 GT 读取、v62 历史和既有范围治理为准。Vue 标注沿用原画布内核及正式保存接口，同标签页草稿绑定账号、项目、素材、哈希和版本，刷新先核对待定回执。标签和两类负样本池保留原写入与恢复合同。三档隔离截图及清单位于 `test-results/ui-audit/ui-2/`。止于 UI-2B。

## 2026-12-03 · UI-1C 样板精修

基线 6d40663d288b76bdd8b8f6a111778c67112b46e1。在隔离浏览器中延迟暂停请求，复现旧 Uppy 界面先显示恢复操作而任务仍上报上传中的窗口。Vue 上传面板改用同一 Adapter/Core 的逐文件投影，按会话区分暂停待确认和服务端记录待同步。保留 Legacy 完整工作台、恢复原会话和原导入合同。

算法卡片沿用全宽和原位版本展开，新增身份、备注和更新时间层级。编辑抽屉使用统一底栏，版本抽屉区分常用资料和展开诊断。标签统一用不同比例的合成厂区图及其测试标注验证红框位置。三档隔离截图在 test-results/ui-audit/ui-1c/candidate/，候选 SHA、视口和场景见同目录清单。完整回归以准确 SHA 的 GitHub CI 为准。PR #18 保持 Draft，止于 UI-1C。

回归收尾以 `681b5643f85d07d884cff9d2e61810421d815a1a` 的 frontend 作业失败为基线。质量指标分组常显，资产和权重移回业务区，迁移页保留单一标题，节点工作台保留两种独立入口，ZIP 进度复用 Runtime 服务端投影。六个 Vue 测试文件按实际菜单、路由和业务合同验证。第 2 导航分片的图片上传和宿主生命周期用例改用当前入口，保留原入库和清理断言。补采截图和原 42 张分目录归档，最终 SHA 与 CI 见当轮证据。

## 2026-12-03 · UI 审计收尾

基线 `112fd96a51250827a4dfbdf70d69cb3aed49e55e`。修复旧 ZIP 文案断言，运行时保持逐行映射、原标签和正式确认。Vue 上传采用 Uppy 的逐文件控制。ZIP 两端使用同一数字分页，搜索与分页常显，Vue 支持把明确输入的编码加入待创建摘要。隔离浏览器验证映射入库、混合用途、空 TXT、关闭重开与原身份续传。工作台修复五个子路由页头，采用已锁版 Element Plus 图标。Legacy 的完整工作台继续提供旧上传降级和历史任务中心；同项目返回在实际页头验证。

截图包为本地 `test-results/ui-audit/UI-0_UI-1A_UI-1B_audit_evidence_20261203.zip`。后续 CI 按本次推送 SHA 检查 browser-navigation 和 P1Z。保持 PR #18 Draft，止于 UI-1B。

## 2026-12-03 · UI/UX 产品化（UI-0、UI-1A、UI-1B）

| 阶段 | 实际交付 |
|---|---|
| UI-0 | `22ddc036`。专项规范确认原系统蓝 `#2563EB`、全宽横向算法卡片和本轮实施范围。统一语义 Token、Element Plus 映射、兼容变量及常用控件样式落地。 |
| UI-1A | `0860aae6`、`d2546183`。菜单图标、收起展开、所选模块和项目切换。算法卡片内展开版本，高频操作直接展示，低频操作在菜单内。旧业务入口的返回按钮进入页头，同项目的算法和筛选可恢复。 |
| UI-1B | `2fd78445`、`8bdf5064`。素材库合并上传和 ZIP 入口，保留标注台。ZIP 采用紧凑上传区与单一导入任务表，扫描与任务编号按需展开。Vue 和 Legacy 共用标签确认样式及既有 Runtime。 |

起始 SHA `c1537a7abe224b127ddf570aa157f52e2319e3f0`，业务代码 SHA `8bdf5064ef58e23e17d88368dce55819b9f4b190`。分支为 `feature/external-algorithm-publishing`。完整 CI 按本提交链的远端 HEAD 核验。

### 本地验收与接续边界

- 使用真实隔离应用和 Chrome，对照 1280×720、1440×900、1920×1080。证据在本地 `test-results/ui-audit/comparison/baseline/` 和 `test-results/ui-audit/comparison/after/`。包含算法库、卡片展开、创建抽屉、素材库、ZIP 上传和无标注标签确认的前后对照，另有含两个版本的算法卡片、版本详情、带 GT 的标签映射及暂停续传截图。
- 定向验证覆盖 Node 24 的 Vue 类型检查、Vite 构建和离线资源检查；85 项前端测试；33 项 Legacy 浏览器回归（其中五项修正后定向复测）；5 项 Vue ZIP 浏览器场景（含真实入库、原会话恢复、多任务和截图采集）；菜单、项目切换、版本身份和返回筛选的独立实机检查。
- 跨工作台的转换、交付、外部同步、训练溯源和报告仍保留可用兼容入口。完整双端业务等价、生产 UAT 和真实硬件均待核实。专项止于 UI-1B。
- 本轮只使用隔离测试数据。VERSION 为 `42.24.592`，AGENTS.md 和四份保护文件保持原校验结果。

## 2026-12-02 · 剩余产品功能集中研发

起点 `f2caf3e8`。顺序为 G0 → W1 → W2 → W3 → W4 → W5。各包沿正式入口核对 Owner，依次完成服务、Legacy/Vue（适用时）、真实隔离回归、聚焦提交与准确 SHA 核验。可独立推进的工作无需等待 CI。

| 工作包 | 当前状态 | 候选与证据 | 下一步 |
|---|---|---|---|
| G0 当前 CI | CI_PENDING | `96883841`。基线 136 成功、5 失败、2 跳过；定向浏览器 8 通过，SQLite/清洗 API/存储诊断通过 | Linux 生命周期与完整矩阵由对应 SHA 的 CI 确认 |
| W1 UAT-03/08 | LOCALLY_VERIFIED | 有界扫描 `a1b02bfc`，归属确认与批量登记 `8f9ef859`。已登记待校验分页、批量校验、登记并校验、失败重试均通过定向 HTTP/Worker 验证。Legacy 登记及 Vue 校验已通过真实浏览器 | 对应 SHA 的 CI 与生产部署证据待核实。批量一次最多 64 项，超出范围经服务端拒绝 |
| W2 UAT-04 | LOCALLY_VERIFIED | YOLO 和原图 ZIP 使用同一标签统一弹窗。原始标签、分组用途与来源摘要冻结，实际 SQLite 入库、正负混合、重复及已有 GT 验证通过。Legacy 与 Vue 定向浏览器通过 | COCO/VOC 继续使用既有确认入口，对应 SHA 的 CI 与规模回归待核实 |
| W3 UAT-06 | LOCALLY_VERIFIED | 有界暂存 `5530f1f1`。实际 AVI、分页预览和下载、冻结选择与排除、用途确认、部分失败恢复、素材筛选、旧自动入库均完成定向验证。Legacy/Vue 真实浏览器通过 | 对应 SHA 完整 CI 待核实。暂存预览上限 5,000 帧 |
| W4 EXT-01 | LOCALLY_VERIFIED | 本包提交 | 平台对接迁移页、现有同步与 Weight Worker、范围预检、部分完成继续。Fake 新畅联和本地 HTTP 验证复用、变化重验、转换记录和退役保护。正式归档依赖既有存储配置，远端生产联调尚未核实 |
| W5 P0-D | PARTIAL / LOCALLY_VERIFIED | `96fac8de` 及隔离清单加固提交 | SQLite 与隔离 PostgreSQL 完成逐项清理及持久回执。隔离 OSS 清单与目录核对对象位置、大小、摘要和共享判定。只读预检与状态入口、冻结任务引用、CAS 冲突和普通转换半提交恢复已验证。正式 OSS／缓存／线上部署缺完整权威事实，PREPARED 继续阻断。保留 D12 禁用、HTTP 409 和 RETIREMENT_STATE_PRESENT |

`176ad8a1` 的 CI 暴露 Legacy 外部版本行项目 ID 初始化顺序问题，以及 ZIP 用途确认变更后遗留的标签映射断言。修复后通过 4 项定向真浏览器测试和 38 项相关 ZIP 前端测试。

正式预检使用与 PREPARED 一致的 UTC 时钟。隔离相邻回退完成后，实际训练 API 受理并由 TRAINING_PREPARE 冻结存续版本、路径和摘要。未运行 GPU 训练。

下载缓存预检读取制品目录和已登记项目的 Weight 目录，核对同路径引用及已知下载锁。另按目标版本和 Weight 查询持久化的下载授权，分别显示当前有效授权与已经过期或待核对的授权。锁文件与授权均不能单独证明正在写入具体缓存文件。Weight 计数排除待退役版本本身，跨项目仅返回数量。训练任务从不可变 Task 载荷及 TRAINING_PREPARE 冻结文件核对路径、摘要和大小。本项目活动引用全量分页，跨项目与历史引用诊断最多读取最近 50 条训练任务，每条载荷与冻结文件分别限 1 MiB 和 4 MiB。完整冻结引用索引、路径别名及传输目标绑定仍缺证据，缓存状态继续为 UNKNOWN。

重新打开退役诊断时，按项目和算法读取未完成操作或最近一条已保存的终态回执。刷新继续查询当前显示的操作 ID。隔离清理进度按已持久化决定显示已删除、已保留、等待删除读回及待处理数量。

隔离发送适配器在副作用前再次核对操作、阶段和执行租约。已验证 Worker 暂停并被接管时拒绝迟到发送。真实新畅联接收端的租约栅栏能力仍未确认。

已登记对象按存储源和对象键批量核对其他版本的历史发布引用候选。预检还按当前 OSS 端点、桶和有效键识别跨存储源别名，只返回制品与历史发布候选计数。历史配置、对象代际和线上部署仍缺权威证明，正式对象引用保持 UNKNOWN。

Legacy 与 Vue 共用的退役诊断已显示同址 OSS 候选、Weight 和冻结任务引用，以及下载有效授权和待核对授权。诊断继续展示服务端的 UNKNOWN 状态和正式执行禁用提示。

正式预检通过线上反馈仓库的只读查询核对待复核引用，新项目预检无需初始化反馈库。待复核反馈继续阻断对应版本的退役。线上部署仍需要独立权威来源。

隔离资产清理只在同一请求明确未执行时发出条件删除。首次授权落库后再核对身份和独占引用。转换文件变化或新增共享引用时保留资产，隔离任务保留待清理结果和错误码，恢复继续使用原操作。

隔离清理的阻断原因随已栅栏保护的操作回执持久化。状态 API 和 Legacy/Vue 共用诊断只显示代码和说明，继续处理或完成后退出当前阻断展示。

新写入的隔离清理回执保留原请求和资产身份、代际、摘要、大小及读回状态，双库在同一事务内核对回执与清单。既有已记录阶段继续可恢复。清理恢复对历史终态回执重新读回真实状态后才可进入 CLEANED/COMPLETED；阶段标签本身不构成证据，读回未知时保留未收敛并禁止重复删除。

算法库回退唯一目标由服务端投影 rollback_target_version_id（相邻存活版本，缺口合法），Legacy 与 Vue 仅在该行展示回退；服务端仍独立强制相邻规则。

隔离清理终态要求每项资产在决策之后存在真实读回证明（决策自身携带 observation 或后续 VERIFIED 记录），仅有阶段标签会被拒绝；CLEANED 恢复重新读回后才可 COMPLETED，持久阻断不会被旧标签掩盖。待处理模型列表支持兼容分页（旧调用保持原响应，Legacy 以服务端分页读取），视频 API 7 项合同进入独立轻量 CI Job。

发布候选前置（只读核对，不部署）：SQLite Schema 5 与 PG Schema 5；旧库原地升级、结构缺失即失败、更高版本拒绝。快照支持 V1/V2/V3，恢复拒绝复活 Tombstone 与覆盖既有退役历史，恢复后内容摘要一致。权威切换对退役状态保持 RETIREMENT_STATE_PRESENT 阻断，正式 PREPARED 仍需真实 OSS/部署证据（PRODUCTION_BLOCKED）。依赖按 requirements.txt 固定（torch 2.12.1、torchvision 0.27.1、ultralytics 8.4.127），安装脚本已对齐固定版本；离线 wheel 源仍待现场核实（NOT_VERIFIED）。A800/4070 仅做脚本静态核对，无真实板端证据，保持 HARDWARE_PENDING。

上线阻断清单（候选审计用）：真实 OSS 对象、跨存储源共享引用与线上部署引用无权威证据，正式 PREPARED 阻断（PRODUCTION_BLOCKED）；新畅联真实指纹、远端删除幂等与外部接口语义待生产联调（NOT_VERIFIED）；离线 wheel 源未核验（NOT_VERIFIED）；A800/4070 无板端证据（HARDWARE_PENDING）；当前候选 SHA 的 CI 受队列积压影响（CI_PENDING）；D12 保持禁用，HTTP 409 与 RETIREMENT_STATE_PRESENT 不变。

隔离清单在预检、首次远端授权及恢复资产清理时拒绝重复声明的资产身份。相同本地身份不能通过切换缓存或转换分组、填写另一代际取得第二个清理决定。同一已声明 OSS 对象身份的同一代际也不能跨存储源重复处理，不同且可独立寻址的 OSS 代际仍可分别验证。

隔离 Scheduler 可按已签发 PREPARED 的请求指纹登记唯一任务。执行与恢复都核对 Task 租约和退役租约。若 PREPARED 已落库、Task 尚未提交，隔离扫描在首个租约到期后按同一操作、Task ID 和载荷指纹补登，保留已删除 Task 的墓碑。SQLite 与隔离 PostgreSQL 均覆盖补登并执行的路径。退役或清理读回未知时，隔离恢复扫描在原租约到期后重新排队同一任务，再查询原操作回执。原退役扫描跳过已分配到 Task 的操作。隔离 Handler 没有注册到正式 Worker 或 HTTP。

## 2026-12-02 · UAT-02 CI 收口与 UAT-05 / UAT-07

- 基线 `a1131df2`，本轮代码候选 `a0de5986`。五类 CI 回归已定向修复。转换历史服务分别传递本地页和外部页，训练血缘共用无 Web 依赖的 Weight 分类，真实 PostgreSQL Job 补齐现有运行依赖，下载取消以持久 checkpoint 区分进度和完成，Legacy 母模型回归覆盖实际下拉行为。
- UAT-02 保留历史归档。外部 Weight 缺失、内容变化或摘要不足时，版本转换记录显示相应历史或未核验状态。共享资产的 Weight 绑定独立判定。真实新畅联指纹语义继续待生产联调。
- UAT-05/07 使用同一素材筛选合同。标注状态 all 去除该维度限制。旧显式选择和新 selection_spec 兼容校验，冲突、空范围及过期预检阻断，清洗 Worker 消费实际 SQLite/PG Owner 冻结的同一清单。Legacy 和 Vue 保留现有入口，筛选计数异步返回，查询失败与零值有独立显示。
- 本轮验证涵盖实际 HTTP、SQLite 与真实隔离 PostgreSQL、Worker 及三项 Vue 定向浏览器用例。完整 CI 按最终远端 SHA 核验。P0-D 维持 PARTIAL，D3/D9 为 ISOLATED_IMPLEMENTED 并止于 ASSET_CLEANUP_PENDING，正式 PREPARED、HTTP 409、RETIREMENT_STATE_PRESENT 和 D12 禁用保持。UAT-03、04、06、08、EXT-01、D5–D7、D10/D11 保留。

## 2026-12-02 · UAT-01 收尾与 UAT-02

- 基线 `81f1042c`，本轮代码候选 `9aa8e47c`。基线 CI 为 145 项成功、1 项跳过。UAT-01 旧文件名及绝对路径必须走已登记资产的资格校验。历史未登记预置兼容限于平台既有母模型目录。Legacy 和 Vue 训练入口使用本机环境和资产可用性事实。
- UAT-02 沿现有同步、下载需求、外部下载 Task、Worker、ModelArtifact 和 PT 资格链路运转。远端指纹失效或多 PT 无法确定训练角色时暂停版本资格。训练准备分别冻结外部 Weight 身份及摘要、归档 CAS 当前指针。缺失外部训练历史保留为未知，沿用现有 Test 隔离口径。
- 隔离验证包含真实 SQLite、PostgreSQL 回写、回环下载、现有任务与资产归档、520 条分页和实际训练受理及 TRAINING_PREPARE 合同阶段。远端 API 用 Fake，PT 资格使用测试摘要白名单及结构校验。生产新畅联、真实 PT 加载、GPU、A800 Agent 和生产命名空间仍待各自环境验收，完整 CI 按最终远端 SHA 查询。
- P0-D 保持 `PARTIAL`，D3/D9 为 `ISOLATED_IMPLEMENTED` 并止于 `ASSET_CLEANUP_PENDING`。正式 PREPARED 的 OSS 共享对象、冻结、缓存和部署引用证据缺口继续保留。HTTP 409、`RETIREMENT_STATE_PRESENT` 和 D12 禁用保持。UAT-03～08、EXT-01、D5–D7、D10/D11 继续保留。

## 2026-12-02 · P0-D 阶段收口与 UAT-01

- D3/D9 为 `ISOLATED_IMPLEMENTED`。SQLite 和真实隔离 PostgreSQL 已验证至 `ASSET_CLEANUP_PENDING`，正式安全验收仍为 `PARTIAL`。内部执行器未接正式 HTTP 或真实远端。HTTP 409、`RETIREMENT_STATE_PRESENT` 和 D12 禁用保持。
- 正式 PREPARED 仍缺 OSS 共享对象、冻结、下载缓存、线上部署引用的完整证据。资产达到 500 条时暂按证据不完整阻断，留待完整分页或权威精确查询，与 D5–D7 一并收口。
- 待核验发送授权后旧 Worker 暂停和接管的真实远端合同、远端已退役而本地 CAS 冲突的诊断与恢复、无 Task 且预约过期的半提交、正式退役 Worker 调度和恢复扫描，以及真实新畅联删除、级联、幂等与明确未执行语义。D5–D7、D10/D11 和 D12 保留后续。
- UAT-01 代码候选 `9f0b1f29`。已登记母模型的本机使用取决于文件、摘要、安全资格和本机运行时。远程分发仍由现有 `MODEL_INSTALL` 受理。Legacy 和 Vue 使用相同的心跳时间格式及本机资产状态。A800 Agent 启动和 Linux 命名空间权限仍需部署环境证据。

> **2026-12-02 / P0-D 双库与隔离执行**：基线 `d53c5f1c`，代码候选 `596fde48`。四个已知 CI 失败用例、本轮定向 PostgreSQL 合同和多 Weight 恢复通过本地验证。SQLite 和真实隔离 PostgreSQL 经可信 Fake 回执推进至 `ASSET_CLEANUP_PENDING`，通过租约接管、迟到拒绝及本地权威切换验证。正式预检已读取目录、活动 Task、资产、发布、未完成退役、revision 和预约水位。正式对象、冻结引用、缓存和部署证据仍缺完整来源，正式 PREPARED 继续阻断。普通耐久转换支持在有效原租约内恢复已冻结且尚未落 Task 的请求。真实远端未执行语义、其他无 Task 半提交分支和 D5–D7 保持待办。HTTP 409、`RETIREMENT_STATE_PRESENT` 和 D12 禁用保持。

> **2026-12-02 / P0-D 最终安全收口接续**：基线 `6f91b4ae`，代码候选 `4150d9d9`。SQLite 通过版本创建与 Weight 新增/编辑的 Fake 读回、旧预约释放、二次接管和迟到写入拒绝。真实隔离 PostgreSQL 通过恢复租约、证据绑定、释放及迟到归档拒绝的定向验证。训练、普通/旧远程转换、板端和外部 Weight 下载已接入现有预约，新预检在隔离测试中能识别尚未落 Task 的预约和已落 Task 的活动引用。跨 Store 正式预检来源、只能证明未执行的远端语义、无 Task 半提交的收敛及部分归档入口仍待核验。D3/D9 未启用，D12 继续禁用。

> **2026-12-02 / P0-D G0-R2 与 R-FINAL 接续**：基线 `37ce745d`，代码候选 `34a868b2`。原 9 个 CI 失败用例已补权威夹具，另修复中间 SHA 上两个共享夹具重复建目录事实的回归。发布、资产与数值验证新增权威发送授权、回执和接管租约。PREPARED 同事务校验预约水位。待接续独立 Weight/远端 UNKNOWN 恢复、危险阶段证据校验和剩余任务受理；D3/D9 尚未启动。HTTP 409 与正式 Cutover 阻断保持。见 [专项证据](P0D_VERSION_RETIREMENT_DESIGN_20261202.md#20-g0-r2-与-r-final-接续2026-12-02)。

> **2026-12-02 / P0-D 独立审计接续**：基线 `4451da65`。G0 `d9d5078f` 两个 Control Plane Job 各 505 项通过。交付、资产、已签发 PREPARED、证据和历史同步代码基线 `a021c46b`，并有 SQLite、API、真实隔离 PostgreSQL 的定向证据。剩余重点是独立 Weight/主动核对、跨存储引用和危险阶段证据、训练和转换受理。D3/D9 暂未达到启动门槛。详见 [P0-D 独立审计整改](P0D_VERSION_RETIREMENT_DESIGN_20261202.md#19-独立审计整改接续2026-12-02)。

> **2026-12-02 / P0-D Codex 接续**：从 `07187ea5` 增量修复权威 Provider、PREPARED revision 和有效期、目录防复活以及 Gate/Lease。代码验证基线为 `8a1f5efc`，SQLite 和真实隔离 PostgreSQL 已有定向证据。R1–R6 仍待最终验收，D3/D9 继续等安全门槛。下一批优先收拢全程发布/资产预约与可验证证据，再封闭旧 PREPARED 入口。HTTP 409、D12 禁用和 Cutover 阻断保持。入口及缺口见 [P0-D 专项接续](P0D_VERSION_RETIREMENT_DESIGN_20261202.md#18-codex-接续验证2026-12-02)。


> **2026-12-02 / 第四轮最小补缺**：旧版 `job.json` 归档入口补齐 CAS 三态 fail-closed（缺失/非法拒绝、
> 显式空串走 NULL CAS、幂等短路保留，且在建目录/复制前判断）；publish 工作流补 `pyyaml` 并把三个
> 新增测试纳入触发与执行清单；转换历史 `search()` 重置导入分页，520 条 SQL 测试改为全页遍历。
> **P0-D 未启动、HTTP 409 保持**；CI 待按准确 SHA 核验。

> **2026-12-02 / P0-B/P0-C 第三轮精确整改（本批）**：B1 CAS 身份统一到**持久化** `current_version_id`
> （创建 reference 与归档前检查都不再用 `resolve_current_version_id()` 推断；旧版 fixed-version 归档
> 改用 `reference_version_id`）；修复 `test_scenario_model_eligibility` 夹具（补 `reference_version_id`）；
> B3 恢复草稿后按 `authoritative/blocked/mother` 三态**无条件**重置基座，新增 NO_HISTORY Playwright 用例；
> C4 本地与导入**独立分页**（`import_page/import_page_size`）+ `imported` 状态选项 + 520 条真实 SQLite
> SQL 验证；B4 文档 `versionNo=string`；D0 修正 `revision()` 为 Store 级、明确 D1–D12 前需设计算法级
> fence。**P0-D 未启动、HTTP 409 保持**；CI 待按准确 SHA 核验。

> **2026-12-02 / P0-B/P0-C 验收补缺（本批）**：B1 归档 CAS 改为**只比较指针**（三态：有值/空/缺失），
> 缺失 `reference_version_id` 的历史任务 fail-closed（不再用 `base_version_id` 猜测），SQLite 与
> PostgreSQL 同合同；`native-training` Playwright 夹具补 `base-resolution`（NO_HISTORY）并断言页面消费；
> 训练页恢复旧草稿后重新断言权威基座；转换历史外部导入改为 **SQL 分页 + 权威 total + 错误/完整性四态**；
> 核实 versionNo 合同（可选字段，歧义 fail-closed，不发明规则）；D0 补并发 fence/epoch 设计。
> P0-B 矩阵 15/15（本地）、P0-C 14/14；**P0-D 仍未开始，HTTP 409 保持**；CI 待按准确 SHA 核验；
> 真实新畅联/OSS/GPU/生产 NOT_VERIFIED。

> **2026-12-01 / P0-A 第六轮收口**：修复 Remote Conversion Runtime 的 imported-PT fixture（补真实
> SHA/size）；新增 `verify_checkpoint_bytes()` 并让训练与转换共用同一字节安全合同；归档 lane 也按
> 内容身份失败次数排序，budget=1 时按持久化 `lane_turn` 在下载/归档间交替；Handler 恢复证据对
> 新格式要求 request 摘要与 demand revision 严格相等，仅无这两个字段的旧结果走 legacy 兼容。
> 定向 213 passed。CI 待核验；真实环境未验证；P0-B/C/D 未启动。

> **2026-12-01 / G0-G2 收口（本批）**：纠正 `746253a4` 误提交的三份受保护文档（`git rm
> --cached` + `.gitignore` 精确规则，历史保留不重写）；修复 G1 的过时测试注入（
> `open_annotation_repository`）；G2-1 同步保留全部本地资产证据并在内容变化时失效旧资格、
> G2-2 训练准入按 SHA/size 绑定已验证 PT、G2-4 复用/补登记/重试统一远端身份 CAS。
> **未完成**：G2-3 下载公平性排序、G2-5 回执水位恢复。代码 `bf2a141f`。真实新畅联/OSS/GPU/
> 生产未验证，P0-B/C/D 未启动。详见 [专项 §8](EXTERNAL_ALGORITHM_P0A_WEIGHT_ASSET_20261201.md)。

> **2026-12-01 / P0-A 整改 R01–R07（本批，代码 `1d1b6ed3`）**：外部 PT 改为安全优先
> （可信官方字节或 OS 沙箱，沙箱结果直接提供类别，不再普通加载），训练与转换准入要求
> `pretrained_ready`；批次推进与失败重试额度分离（1,200 权重 60 轮不耗尽）；完成判定
> 绑定 Artifact 全身份与文件 mtime/size 指纹；缺登记可补登记且 OSS 成功后收敛
> `pretrained_ready`；新增「已发布本地模型零下载复用」；demand 带 revision 并可从同步回执
> 补建，`recover()` 拒绝伪造/窜改结果；下载期间远端身份变化不再被旧快照覆盖。定向测试
> 173 + 43 passed。文档已按整改修正；真实新畅联/OSS/GPU/生产未验证，P0-B/C/D 未启动。
> 详见 [P0-A 专项 §7](EXTERNAL_ALGORITHM_P0A_WEIGHT_ASSET_20261201.md)。
> **2026-12-01 / P0-A 新畅联权重下载与资产闭环（本批，CI_PENDING）**：修复下载任务
> 永不成功（Handler 返回 dict，Scheduler 解包 `(status, result_ref)`；且无 `recover()`），
> 改为正式元组契约 + 真实 `result.json` + 身份校验恢复；下载/校验/Artifact/OSS/PT 资格
> 五个事实分离，OSS 失败只重试归档（复用 `ModelArtifactService.retry`）；本地缓存改为
> `(连接范围, weight_id, 内容摘要)` 内容寻址，远端 SHA 变化不再覆盖或删除旧文件，旧单路径
> 缓存仅在内容一致时复用；按现有正式 target 分类（pt→original、onnx→onnx、rknn→rockchip
> 且缺芯片不猜、bmodel→sophon、om→ascend，`.engine`/未知角色只留元数据）；同步提交回执后
> 先落下载需求再入队，与手动接口、Worker 心跳补偿共用唯一创建 Owner（跨进程锁 + 活动任务
> 判重 + 退避/6 次上限）；同版本并发写走既有 `model_delivery_version_fence`。外部 PT 仅在
> 远端摘要、子进程检查、OSS 归档、既有 mother-model 可信/沙箱验证全部通过后
> `pretrained_ready=true`。P0-B/C/D 未启动，外部版本回退 409 保留。定向测试 319 passed /
> 1 skipped；真实新畅联、OSS、GPU、生产未验证。详见
> [P0-A 专项](EXTERNAL_ALGORITHM_P0A_WEIGHT_ASSET_20261201.md)。
>
> **2026-11-30 / 最终交付第 1 轮（本批）**：修复最新 9 项 CI 的共同根因：
> RKNN 传输合同（rk3566/rk3568/rk3576/rk3588，rk3588s→rk3588，未知芯片与
> fp32/动态/batch 仍拒绝）、训练默认断言 250/800/12/yolo11n、OSS SDK 依赖与
> 权威 `open_default_storage_source_repository`（外部权重、模型资产、素材批处理、
> 远程生命周期/训练、场景准备、转换任务统一走 Provider 选择）、发布芯片身份
> 规范化（含 RK3578 历史编码、BM1684、RK3588S 不合并）。迁移中心改为运维
> allowlist（`MC_MIGRATION_CENTER_OPERATORS`）、全项目枚举（不再受 500 扫描上限）、
> 失败项目事务回滚、CLI 与 Worker 共享迁移锁。转换创建页先选目标格式（ONNX /
> Paddle / TensorRT 不依赖厂商字典；RKNN/BModel/OM 再选厂商芯片）。升级工具
> 从候选 SHA 的 detached worktree 运行迁移，新增 `--build-frontend` 重建 Vue 并
> 校验离线回执。**未完成**：U3 仍无 PG 写入 Owner / cutover（`u3_shadow` 只有
> 导入对账、Picker 只有只读 Provider、`u3_deployment_preflight` 的
> `read_switch_enabled=False`）；U1/U2 cutover 机制已存在但未接入升级编排。
> 定向验证：transport 63、scheduler 8、external platform 129、publish 208、
> storage 13、model artifacts 98、migration/upgrade 29；前端类型检查与构建通过。
> CI：`916708b8` 已推送待观察。硬件/生产仍未验证。
>
> **2026-11-30 / 接续第 1–3 轮（本批）**：A800 升级流程新增
> `--run-history-migration`：在已验证备份与停服空闲探测之后、ff-only 切换之前
> 调用迁移中心导入 U1/U2/U3，DSN 缺失/非法、导入器不可用或有失败项目即拒绝升级且
> 旧代码继续运行，报告落在备份目录。训练报告新增“训练计时”面板，区分自然经过、
> 有效训练（含完整性）、最近一次执行与计时核验状态，缺证据显示未记录。A800 就绪
> 报告新增有序替换步骤（预检→排空→备份→迁移→切换→回滚）与逐步阻断原因。迁移
> 中心支持从上次检查点继续（只保留已完成项目、失败项重试、成功时清除旧失败），
> 取消或失败后页面提供“继续迁移”。定向验证：升级 54、报告/计时 27、reader-view
> 20、A800 9、迁移 17 项通过；前端类型检查与完整构建通过。CI：`3501ac01` 待观察，
> 之前 SHA 均 queued。硬件 HARDWARE_PENDING。
>
> **2026-11-30 / 第 4–5 轮补充**：新畅联历史游标绑定连接/租户指纹（base_url +
> access_key 的 SHA-256，不存凭据），换租户即从第一个产品重跑；跨租户用例与 129 项
> 外部平台测试通过。链路核验：算法、标注、素材、训练控制、转换任务/数值验证、
> 外部权重、新畅联权重详情、交付质量共 348 项 API 测试通过（2 skip）。确认检测级
> PT/ONNX 对比已在正式产品内（numeric-validations → Worker → 页面），不是仅 CLI。
> 主菜单全部指向原生 Vue 路由，无“原系统”主入口。正式 PG 权威切换、真实 A800
> 升级、芯片实机验证均需用户授权/真实环境，保持 PRODUCTION_NOT_VERIFIED 与
> HARDWARE_PENDING；CI 仍 queued。
>
> **2026-11-30 / 国产芯片、下载、同步、迁移、对接与 PT 收口（本批）**：
> 瑞芯微统一到 `rknn_runtime.py` 的单一平台表（rk3568/rk3576/rk3588，RK3566 与
> RK3588S 为别名），字典能力解析、后端准入、Agent prepare/confirm、板端识别、
> RKNNLite 执行器与发布芯片映射全部改用该表；真实支持仍由节点 RKNN-Toolkit2 的
> `rknn.config(target_platform=...)` 决定。权重下载改为对象身份绑定：持久化
> checkpoint（URL 哈希、ETag、总量）、If-Range、Content-Range 起点/总量校验、
> 200 时从头重下、损坏部分丢弃、单权重互斥锁、原子提交。新畅联历史同步增加按
> provider+project 的持久游标，跨调用续跑且只在整轮完成后清除；单版本权重不拆分。
> 迁移中心增加项目范围校验、并发互斥（MIGRATION_ALREADY_RUNNING）、原子检查点、
> 检查点归属校验，失败项目使任务如实 FAILED。平台对接芯片绑定改为本地芯片→算力
> 环境选择器（JSON 仅作高级诊断）。历史 PT 检查在临时目录 + 净化环境（-E -B）执行。
> 定向验证：rknn/catalog 42、Agent 转换 27、部署/便携合同 47、下载 8、外部平台
> 128、迁移/A800 20、PT 检查 3 项通过；`vue-tsc --noEmit` 与完整前端构建通过。
> 硬件 HARDWARE_PENDING；A800 未部署。
>
> **2026-11-28 / D/E 继续（本批）**：真实 TRAINING_PREPARE 引用夹具通过；新增冻结
> 正样本引用 + ≤2000 补充正样本的服务端 union 能力并在 Vue 合并请求传
> `positive_extra_ids`；训练耗时增加未来开始时间保护。D2 前端来源补数仍未接入，
> E2/F 未完成。
>
> **2026-11-28 / D/E 定向推进（本批）**：复跑 training selection-reference 8 项通过；
> 现有前端 ref/merge/verify 与后端 TRAINING_PREPARE 读取链保留，未发现需改的引用
> 丢失。训练任务耗时增加未来开始时间保护，不显示负数。D2/E2/F1/F2/F3 未完成。
>
> **2026-11-28 / R + 删除恢复收尾（本批）**：1001 张删除用例恢复通过；FILTERED 范围
> 规范化、全活动范围清空授权、完整摘要/数量恢复校验、损坏记录阻断及终态全选清理。
> D1/D2 仅核对现有 selection-reference，E1/E2/F1/F2/F3 未实现。
>
> **2026-11-28 / R 收尾（本批）**：1001 张删除测试改用合法清空项目授权；FILTERED
> 过滤条件按空数组/空值/顺序规范化；任何覆盖全部活动素材的 FILTERED 范围强制清空
> 授权；恢复记录校验 filtered 摘要及正整数；loadSource merge 后补 epoch。D/E/F 未完成。
>
> **2026-11-28 / A2/B2/C2 闭环（本批）**：FILTERED 删除恢复识别 single/selected/
> filtered，校验筛选/排除/数量/摘要并拒绝未授权全项目清空；AI 批量正式入库所有终态
> 立即失效冻结范围；训练创建把 algorithm/benchmark/source/ready 纳入同一 epoch。
> 已用隔离 API 证明 FILTERED 任务实际执行且排除素材保留。D/E/F 未完成。
>
> **2026-11-28 / A/B/C 产品功能包（本批）**：素材库新增服务端 FILTERED 全选删除与
> 手工排除，预检冻结真实 ID 摘要；AI 审核正式入库后冻结选择失效；训练创建增加
> 请求 epoch，旧算法/选项/设备响应不能覆盖新选择。A 定向 API 1 项、素材 Playwright
> 1 项、前端构建通过。大规模 20k 全选删除的实际任务执行、AI 审核深层批量、训练任务
> 详情仍待验证。
>
> **2026-11-28 / 素材库统计收口（本批）**：删除成功后只移除当前可见行，total/has_next
> 保持服务端值并标记“统计待刷新”，不再用跨筛选删除集合伪造总数。既有
> `MaterialBatchGovernance`/`MaterialDatasets` 的 SELECTED/FILTERED 服务端选择未被重写；
> AI 审核、训练创建/任务、M1/M2/M4、完整 L1/L2 仍未完成。
>
> **2026-11-28 / L1 按场景分段 + 素材上下文 + 并发隔离（本批）**：P4_PROFILE 现在
> 按 base_label/combo_source/deep_page/deferred 独立记录 evaluate/history；素材列表
> 绑定查询上下文，筛选/页码变化失效旧页，删除后先移除已确认 ID；BusinessReadProvider
> 对默认 usage 使用请求级实例，同一 Provider 并发不再互相拒绝，Task 固定读事务保留。
> P2 26 项通过；AI 审核、训练创建/任务、M1/M2/M4、L2 未完成。
>
> **2026-11-28 / 产品修复 + L1 分段诊断（本批）**：素材库刷新失败不再清空已有页面，
> 保留上次结果并显示刷新态；训练报告切换任务时重置 history/evaluation/class 偏移；
> Service Nodes 测试等待 fixtureReady；新增 `P4_PROFILE=1` 分段计时，小规模实测
> evaluate 为主要成本、history 占约 20–26%。L 完整 SQL/GT/回执/READY 分段、M 非空角色/
> 三方差分、O AI 审核、P 训练创建/任务仍未完成。
>
> **2026-11-28 / 批次 I–N（本批）**：修复 exact count 外层提前退出；sync runner 绑定真实
> `data_dir/projects/<id>`、批次总上限、共享时间预算、stop event 及项目隔离；Change Log
> 治理补 HWM 缺失/固定读事务/物理库去重；部署预检改为 SQLite `query_only` + PG 只读事务并
> 检查完整 U3/owner 表；Service Nodes Playwright 在 setPage 前等待既有 `fixtureReady`，
> 失败用例定向通过。L 分段性能诊断、M 非空角色/三方差分、O/P 产品功能仍未完成。
>
> **2026-11-28 / 批次 A/B/E/F/H 连续交付（本批）**：转换支持 trusted codes-only
> 类别合同及字符串 class_id 规范化；count-only 在无稳定 created_at 时回退完整计数。
> 新增 `u3_sync_runner.py`（默认 disabled、项目/批次/时间边界、有限重试、永久冲突
> 停止）、`u3_change_log_governance.py`（只读容量清单 + safe_to_delete=false 的 dry-run）
> 及 `u3_deployment_preflight.py`（PG/SQLite/盘容量只读预检，回退准备）。
> C 分段诊断、D 非空角色/正式冻结三方差分、G 额外模块化尚未完成；P4 200k 复测仍
> CI_PENDING。硬件 HARDWARE_PENDING。
>
> **2026-11-28 / 转换最后收口 + P4-B 第二轮（本批）**：转换侧补齐 mapping/schema 摘要
> 真实重算、schema 按 class_id 规范化、验证请求使用 label_binding/output_contract，
> 非 verified 绑定、不可比布局失败关闭。P4-B 基于第二次 200k artifact（exact 约
> 4–6s、deferred 50/99ms、增量 35.24s）：exact 页面填满后改为 count-only 游标续算，
> 跳过仅页面对象需要的 PG GT 水合物化；GT/回执/history/Task/角色与精确总数不变。
> 真实 PG 定向 24 项通过；20 万级集中复测待 CI。硬件 HARDWARE_PENDING。
>
> **2026-11-28 / 转换合同执行链 + P4-B 首批优化（本批）**：A 批次把
> preprocessing_contract/output_contract 接入真实 Worker manifest，verified label_binding
> 校验 class_ids/source SHA/算法/版本，未验证历史 label_codes 在 manifest 边界丢弃，
> 新合同仅在存在时进入验证身份摘要。B 批次基于真实 200k artifact：exact 约 6–7s、
> deferred 约 69/116ms；候选 payload 复用避免 exact 每批重复水合，GT/回执/history/
> Task 判定不变。P2 24 项通过；优化后 200k 复测待 `[p4-scale]` CI。硬件
> HARDWARE_PENDING，未改 U3 同步/性能核心。
>
> **2026-11-28 / 模型转换 Q1–Q3 质量整改（本批）**：Q1 将源模型冻结类别
> `label_binding` 从仅 Sophon 扩展到所有可取得类别信息的转换目标，并冻结
> class_id/order/code/schema/source SHA；manifest 保留 label/preprocessing/output 合同。
> Q2 将 preprocessing_contract/output_contract 纳入转换证据，继续复用 canonical RGB
> LetterBox、compare_tensors、compare_yolo_detections；非 canonical/不支持布局仍不可比。
> Q3 在 `assert_delivery_quality_eligibility` 中新增 label_identity_status 与
> label_contract_required：新转换冻结类别合同时 unknown/mismatch/conflict 一律拒绝
> （`LABEL_IDENTITY_UNVERIFIED`），历史无类别合同保持 unknown、不伪补证。
> 定向测试：conversion matrix 5 passed + numeric consistency 48 passed。硬件仍
> HARDWARE_PENDING；未操作板卡、生产或 U3/P4 代码。VERSION 42.24.592。
>
> **2026-11-28 / U3-P4-A 测量能力（本批）**：新增
> `tests/performance/test_u3_p4_scale.py`，复用既有 200k 确定性夹具并补充负池、确认回执、
> Test 预留、退役证据；对 SQLite/PG BusinessReadProvider、正式 `/page` 基线、cursor、
> exact/deferred、深分页、history/role 及增量/完整导入做同源比较。新增
> `.github/workflows/u3-p4-scale.yml`（仅 workflow_dispatch，默认 200k/40k/15 样本）。
> 本地 1,200/300 小规模烟测通过：9 场景一致、正式基线与 SQLite 一致、增量 reconcile same。
> **200k 真实数据尚未测量**，P4-A 不能宣称验收；P4-B/C 未开始，P5 为 NOT_VERIFIED。
> VERSION 42.24.592。
>
> **2026-11-28 / U3-P3-B3/B4 增量闭环与审计收口（本批）**：
> B3 在 `export_project_snapshot` 同一 SQLite 读事务内加入各流 high-water mark、
> `change_log_present` 与 `baseline_id`；全量导入在同一 PG 事务写入
> `u3_projection_baseline`、游标（HWM）与 READY；无日志老项目以 HWM 0 建立可信基线。
> B2 消费要求 baseline，Owner HWM 与事件读取同事务，日志尾部缺失/游标超前失败关闭；
> 增量、全量导入、发布、重建共享 `u3_import:{project_id}` advisory lock，游标不回退，
> applied 凭据 insert-only。`publish_ready` 在生命周期围栏内重新导出并 reconcile
> 投影/证据/确认回执，同一 PG 事务发布新 READY 身份。B4 提供 `synchronize_project`、
> `rebuild_project`（全量导入 STALE → 增量衔接 → READY）及 `diagnose_project`。
> 审计收口：证据 row_key 复用 P0 真实主键哈希；事件 schema_version 2 增加信封
> `event_digest`（v1 兼容只读）；B2 校验实体/证据身份，拒绝未知事件类型；证据表首次
> 出现补 table_state。真实 PostgreSQL 定向 **12 passed / 0 skipped**；P0 回归
> **40 passed**。未启动 Worker/队列/自动重建/生产读取，VERSION 42.24.592。
>
> **2026-11-28 / U3-P3-B1 事务内变更日志（a8421f41）**：新增 `u3_owner_change_log.py`，
> `materials.sqlite3` 内 `materials`/`negative_pool` 两流、`annotations.sqlite3` 内
> `annotations` 流各自单调 sequence；业务写、完整投影事件、摘要与 sequence 同事务提交，
> 删除/退役/关系移除写 tombstone，旧库幂等补建且不改 P0 证据结构。覆盖 Material
> upsert/patch/批量 transform/删除/退役/存储对账/证据、NegativePool members/category/
> restore、Annotation upsert/确认回执/删除恢复/证据。定向 **5 passed**，历史 schema5
> 兼容 **3 passed**。未改 VERSION、未启 Worker/生产读取。
>
> **2026-11-28 / U3-P3-B2 PostgreSQL 增量消费核心（本批）**：新增
> `u3_incremental_sync.py`，按流有界读取、校验摘要/项目/schema/连续性，在一个 PG 事务内
> 应用业务/关联/证据/确认回执，写 `u3_applied_owner_event` 并推进
> `u3_projection_cursor`；READY 同事务置 STALE；重复消费幂等、摘要冲突/缺口/应用后失败
> 均失败关闭且不改 Owner。真实 PostgreSQL 定向 **5 passed / 0 skipped**。B3 基线衔接/
> READY 发布与 B4 恢复重建仍未实现；未启用生产 Picker 读取，VERSION 保持 42.24.592。
>
> **2026-11-28 / U3-P3-B0 借用原子性（9a9d85a8）**：`TrainingMaterialUsage` 增加 borrow 锁，
> `_borrow_tasks/_release_tasks` 在锁内检查与赋值；PG 上下文仅在成功进入后退出。定向
> **24 passed / 0 skipped**。**P3-B1–B4（Change Log、增量消费、基线衔接、恢复）本轮未实现**，
> 未写任何同步代码；P3-A 设计保持已验收。未改 VERSION、未启 P3-B Worker。

> **2026-11-28 / U3-P2 会话生命周期修补（f792fa75）**：Task 连接借用改为独占 token（重叠会话
> 显式拒绝、正常/异常释放）；PG 快照身份取自 `inner.snapshot`；最终复核在同一新事务内读取
> revision+活跃 Task 摘要；`read_session` 拒绝 `verify_owner=False`。定向 **23 passed / 0 skipped**；
> P3-A 设计已验收不变。未切换生产、未改 VERSION、未启动 P3-B/P4/P5。

> **2026-11-28 / U3-P2 固定读取事务收口（fbf44541）**：`read_session` 在中央 Task 库持有
> 单个只读事务，所有批次复用（`TrainingMaterialUsage` 仅新增借用连接），初始 revision/活跃 Task
> 摘要同事务获取；批次结束关闭事务并用新连接复核当前版本后才发布；snapshot 身份取自会话捕获
> 的 picker 上下文；正式候选流与冻结比较禁止 `verify_owner=False`。定向 **22 passed / 0 skipped**；
> P3-A 设计已验收不变。未切换生产、未改 VERSION、未启动 P3-B/P4/P5。

> **2026-11-28 / U3-P2 第三轮收口（952d559e）**：历史一致性改为 usage revision + 活跃 Task
> 身份摘要（`(task_id,status)` 有界查询），不再用按状态计数、不累积候选事实、不逐素材查 Task；
> `iter_candidates` 消费业务 cursor；浏览模式保留权威回执角色；`verify_owner=False` 仅诊断；
> SQLite 回执同事务结构认证；`compare_candidate_sets` 证明两端共享 owner 版本/usage/Task 证据。
> 定向 **19 passed / 0 skipped**（P2），P1 41 项未改未重跑。P3-A 文档补齐不可变事件与 READY
> 原子发布边界。未切换生产、未改 VERSION、未启动 P3-B/P4/P5。
> 合同见 [P2 业务读取](U3_PICKER_P2_BUSINESS_READ_CONTRACT.md)。

> **2026-11-28 / U3-P2 审计整改（667635b0）**：保留 P2 架构，仅做定向修复：
> ① 显式 `BusinessReadProvider.read_session()` 统一候选流/GT/回执/快照，deferred 提前退出仍执行
> 最终校验；② 新增 Task 状态证据摘要与逐 Task 前后比较，usage revision 不再是唯一依据；
> ③ Task Owner 恢复为中央 `<DATA_DIR>/task_runtime/tasks.sqlite3`，禁止项目级第二任务库；
> ④ 正式选择恢复原历史/Test 排除，浏览模式才展示 used/test_reserved，`include_history` 语义不变；
> ⑤ 移除 partial-scope 无回执升正样本，回执校验外层字段+重算身份+当前 GT/素材，真实回执链路用
> 原 `confirm_task_negatives` 隔离验证；⑥ 移除普通扫描 50k 上限，cursor+exact 显式拒绝，冻结等价
> 对照原 `training_selection_reference` 的 ID/数量/摘要/手工排除。
> 定向：真实 PostgreSQL 16 + SQLite **55 passed / 0 skipped**（P1 41 + P2 14）；CI 三阶段门禁不变。
> 未切换生产、未改 VERSION 42.24.592、未启动 P3-B/P4/P5。
> 合同见 [P2 业务读取](U3_PICKER_P2_BUSINESS_READ_CONTRACT.md)、
> [P3-A 准备](U3_PICKER_P3_INCREMENTAL_SYNC_PREPARATION.md)。

> **2026-11-28 / U3-P2 业务读取合同 + P3-A 前置准备（8650e203）**：新增
> `platform_core/training_material_business_read.py`，在 P1 Read Provider 之上组合 SQLite 权威
> 训练历史（`TrainingMaterialUsage.query_filter`）、样本角色（`training_material_role`）、
> 训练用途（`usage_role`/`eval_only`/`test_reserved`）与任务级确认回执，形成可执行的业务读取
> 合同：候选流有界、最终分页/计数在全部业务条件之后、exact 全流累计不重复 COUNT、
> deferred `total=None`、cursor 绑定查询指纹+P1 快照+usage revision。
> P2-0 收口：`PickerReadSession.candidates` 消费 cursor 并拒绝 page；确认结构版本/认证/表集合
> 与 `annotations_evidence`、`table_state.present`、顶层 revision/generation 交叉核验；
> SQLite 回执 generation/存在/行单事务读取；CI paths 覆盖 Picker/P2 模块。
> 定向：真实 PostgreSQL 16 + SQLite Owner **48 passed / 0 skipped**（P1 41 + P2 7）；
> CI 拆 P0/P1/P2 三个步骤并分别设 JUnit 门槛。未切换生产、未改 VERSION 42.24.592、
> 未新增 Schema V5、未启动 P3-B。
> 合同见 [P2 业务读取合同](U3_PICKER_P2_BUSINESS_READ_CONTRACT.md) 与
> [P3-A 增量同步准备](U3_PICKER_P3_INCREMENTAL_SYNC_PREPARATION.md)。

> **2026-11-28 / U3-P1 收口：项目身份、Owner 等价失败关闭、候选流与会话（1877c768）**：：项目身份、Owner 等价失败关闭、候选流与会话（1877c768）**：
> 只修 P1 合同问题，不重写 Provider、不动 P0/DDL/VERSION。
> ① **项目身份**：`SQLitePickerReadProvider(project_path, project_id=...)` 显式绑定并在所有
> 公开方法核验；`sqlite_owner_revision_source(project_path, project_id)` 绑定项目且返回的
> `OwnerRevisionVector` 携带 `project_id`，Provider 再核对；跨项目一律 `PICKER_PROJECT_MISMATCH`
> （相同 revision / 相同素材 ID 不再可能互相证明）。② **Owner 等价失败关闭**：每个 SQLite DB
> 一个只读事务读取 revision/generation/structure/presence；缺失、负数、布尔、非整数一律
> `PICKER_OWNER_UNVERIFIABLE`；PG 快照缺流/空向量/结构未认证/顶层列与向量不一致一律
> `PICKER_SNAPSHOT_STALE`；确认表从未创建时的 generation=0 兼容仅在“表确实 absent”时应用。
> ③ **候选流**：默认 batch 可用（内部页 ≤120）、不重复 COUNT、支持绑定快照 cursor 续读、
> 拒绝 page 模式；④ **JSONB 生命周期**与 SQLite `json_extract` 的 NULL 语义对齐；
> 日期仅声明 ISO-8601；⑤ **回执公共 DTO**：absent/present_empty/present 三态、`owner_equivalent`、
> 必须显式 `image_ids`；⑥ **read_session**：ONE RR READ ONLY 事务组合 page/count/annotations/
> 池/回执，关闭时 Owner 后置复核。
> 定向：真实 PostgreSQL **39 passed / 0 skipped**；CI 拆 P0（≥50）/P1（≥20）两个步骤分别
> 证明执行；P1 依赖补 `Pillow`/`starlette`/`psutil`。未改 VERSION 42.24.592、未启 P2。
> 合同见 [U3 Picker P1 Read Provider](U3_PICKER_P1_READ_PROVIDER_20261127.md)。

> **2026-11-27 / U3-P1 Picker PostgreSQL 只读读取层（38204b17）**：新增
> `platform_core/training_material_picker_read.py`（Provider 合同 + `SQLitePickerReadProvider`
> 基准 + `PostgresPickerReadProvider` 独立 SQL），`training_material_picker_api.py` 与
> `u3_shadow.py` **零改动**，现有 Picker 路由/前端/训练链路未切换。
> P1 已支持：项目隔离、processed 状态、文件名 ASCII 大小写搜索、存储源、创建时间、标签
> ANY/ALL、正式 GT/确认空、显式 ID、负样本池成员/分类/算法、`(created_at,id)` 稳定排序、
> 页码与 keyset cursor、exact/deferred 计数、有界批量读取、池关系、任务级回执权威性。
> 一致性：页面/COUNT/GT 在同一 `REPEATABLE READ, READ ONLY` 事务；READY 之外还要求 Owner
> revision/generation/structure 与当前 SQLite 一致（只读 meta，不导出数据），否则
> `PICKER_SNAPSHOT_STALE` / `PICKER_OWNER_UNVERIFIABLE`；不支持的条件显式报错，legacy GT
> 内容不可证明时返回 `unproven_legacy_ids`，不伪造 GT。
> 定向用例：真实 PostgreSQL 16 **23 passed / 0 skipped**（P0 57 项未重跑）；CI 的
> `Storage Cache Governance` U3 步骤已纳入该文件，JUnit 门禁改为跨 suite 汇总（<70 视为缺测）。
> 未新增 Schema V5、未改 VERSION 42.24.592、未启用生产读取、未启动 P2。
> 合同见 [U3 Picker P1 Read Provider](U3_PICKER_P1_READ_PROVIDER_20261127.md)。

> **2026-11-27 / U3 P0 负样本池证据版本收口（e0de1c83）**：只修两个问题，不重写 U3、
> 不新增 V5、不改历史 DDL/checksum、VERSION 仍 42.24.592。
> ① `negative_pool_operations` 纳入 materials evidence generation 触发器覆盖：两次合法
> `NegativePool.members()` 回执操作会产生不同回执但结构不变，generation 必须前进，否则会被
> “同结构、同 generation、不同摘要”误判为 `U3_SNAPSHOT_REVISION_DIVERGED`；懒建表在
> `negative_pool._mutate` 同一事务安装触发器，已有库由快速探针“现有证据表是否都已有 insert
> 触发器”强制进入 `_initialize` 补装；`negative_pool_meta.revision` 语义不变。
> ② 导出结束复核补齐 **materials** structure generation（此前只比较 annotations 的版本）。
> 定向用例：真实 PostgreSQL **57 passed / 0 skipped**（schema 17 + material/GT 40），
> 另有 negative_pool/schema5 定向 40、w10 定向 22 passed。P1 Provider 未启动。
> 合同见 [U3 Picker P0 Schema V4](U3_PICKER_P0_SCHEMA_V4_20261127.md)。

> **2026-11-27 / U3 P0 结构生命周期整改（d72153a5）**：只修独立审计发现的“结构变化后旧快照
> 回放”漏洞，不新增 Schema V5、不改历史 DDL/checksum、VERSION 仍 42.24.592。
> Owner 侧新增持久化结构版本（`annotation_meta`/`material_meta` 的 `evidence_structure` +
> `evidence_structure_generation`）：首次观察为基线 0，之后表创建/删除/重建都 +1；
> 触发器安装入口与懒建表同步认证，另提供显式 `reconcile_evidence_structure()`；绕过 Owner 的
> 原始 DDL 未认证时**导出失败关闭**（`U3_OWNER_STRUCTURE_UNVERIFIED`）。
> 快照 `evidence_streams` 增加 `structure_generation`/`structure_certified` 并进入
> `snapshot_id`/`revision_vector`；导入侧结构版本更低拒绝（`U3_SNAPSHOT_STRUCTURE_REGRESSION`），
> 同版本不同表集合或无法证明时拒绝（`U3_SNAPSHOT_STRUCTURE_UNVERIFIED`），之后才比较行
> generation 与摘要。确认投影与证据行同进退（缺表两者都保留，空表清空）。V4 结构核验补上
> `u3_shadow_import` 主键与 CHECK 允许值集合严格相等。
> 定向用例：真实 PostgreSQL **55 passed / 0 skipped**（schema 17 + material/GT 38），
> 另有受影响单元/API 定向 **186 passed**。P1 Provider 未启动；远端未推送（按要求）。
> 合同见 [U3 Picker P0 Schema V4](U3_PICKER_P0_SCHEMA_V4_20261127.md)。

> **2026-11-27 / U3 Picker P0 审计整改（293543be）**：按独立审计只修三项，不新增 Schema V5。
> ① **Owner 侧单调 generation**：`annotations.sqlite3` 新增 `task_negative_confirmation_generation`
> 与 `evidence_generation`，`materials.sqlite3` 新增 `evidence_generation`，由同事务 SQLite
> Trigger 覆盖 INSERT/UPDATE/DELETE，旧库打开时原地补装（不升 user_version）；
> `confirm_task_negatives()` 与导出共用 `material_annotation_lifecycle_fence`（锁序统一为
> 生命周期锁 → SQLite），导出读取并复核 generation。快照 `evidence_streams`（generation +
> 重算摘要 + 表结构）进入 `snapshot_id`/`revision_vector`；低 generation 或同 generation
> 不同摘要一律拒绝，`negative_confirmation_revision` 仍是 COUNT 兼容语义。
> ② **full 导入前置完整性**：普通项目也必须在任何写入前通过 contract/project/lifecycle/
> 必需表/十张证据表/table_state/counts/digests/content_digest/三项 revision/snapshot_id
> 校验，否则 `U3_SNAPSHOT_INCOMPLETE`（pending 保留原错误码）。
> ③ **V4 结构核验补强**：四张 V4 表真实主键、列类型、NOT NULL、status/outcome CHECK、
> 索引所属表与列顺序全部对 catalog 校验，篡改一律 `U3_SCHEMA_STRUCTURE_INVALID`，不自动修复。
> 定向用例：真实 PostgreSQL **50 passed / 0 skipped**（schema 17 + material/GT 33）。
> V1–V3 历史 DDL/checksum、VERSION 42.24.592 未改；P1 Provider 未启动。
> 合同见 [U3 Picker P0 Schema V4](U3_PICKER_P0_SCHEMA_V4_20261127.md)。

## 统一剩余任务台账（架构阶段）

| 状态 | 单元 | 说明 |
|---|---|---|
| 已完成代码 | U2 完整性（SIGKILL/回滚/删除证据） | 真实子进程终止三窗口；反向回滚含切后 create/update/delete；删除需完整跨域证据（收集器仅实现素材侧） |
| 已完成代码 | 素材热点（C） | v12/v20/v44/video 改为 id 快照 + 500 批 GT/素材读取；合成 1201 行 v12 GT 快照 4271ms→15ms |
| 已完成代码 | 转换 BMODEL 门禁（D） | BMODEL 交付要求 ONNX↔BMODEL 数值/检测均 consistent，否则 `BMODEL_EVIDENCE_NOT_ELIGIBLE`；L0–L5 矩阵文档 |
| 已完成代码 | U3 证据/约束/升级修复 | 证据按 (project,store,table) 同步、真实主键身份；池唯一名+双外键；必需字段 fail-closed；v1→v2 校验 |
| 已完成代码 | U3 目标一致性 | read_target_snapshot 显式 REPEATABLE READ/READ ONLY，拒绝调用方事务；并发中途提交不可见（实测） |
| 已完成代码 | U5 readiness 修正 | 用真实 stage（cancelling/recovery_blocked_*）、真实 UTC now、租约三类、SQL 失败 fail-closed |
| 已完成代码 | SmartAudit 写锁 | create/review/cancel/retry 统一在 finally 释放；复核后锁外刷新；新增前端合同测试 |
| 已完成代码 | U3 快照/证据/完整导入 | 生命周期栅栏+修订复核；必需表 fail-closed；10 张历史证据表逐行为证据；full 快照删除；schema v2 校验 |
| 已完成代码 | U5 只读 readiness | 只读诊断权威库/版本/租约/停止未证明/GPU 预留/阻断原因 |
| 未开发 | U3 Picker PG 等价读 | Provider/查询/历史过滤未实现；P0（V4 快照身份、revision 保护、台账、投影、索引）已落地，见 `U3_PICKER_P0_SCHEMA_V4_20261127.md` |
| 未开发 | 模型转换 G1 | 类别身份与 BMODEL 证据绑定仍未实现 |
| 未开发 | Vue 母模型管理 | v63 安装/取消/登记页面未实现 |
| 已完成代码 | U3 影子迁移（核心） | `u3_shadow.py`：materials/GT/负样本池 Schema + 确定性快照 + 单事务幂等导入 + 对账 + CLI；真实 PG 3 项合同 |
| 已完成代码 | U2 身份链 | finish/abort 全身份核验 + 条件化 UPDATE；删除证据绑定 scope/source/config/operation |
| 已完成代码 | 素材缓存 | materialize 冷启动单次哈希；取消/中断不再遗留 .part 临时文件 |
| 已完成代码 | Vue 原生 | 质量中心智能审计面板（真实 v62 接口）；深链带返回路径；`view=iteration`、`?back=` 生效 |
| 未开发 | 转换（本轮） | 仅完成门禁调用者审计，未改代码；类别身份/硬件合同未实现 |
| 未开发 | U5 前置 | 未实施 Provider 可观测/readiness 诊断 |
| 未开发 | U3 ATTACH 替代 | 未实现 Picker 的 PG 等价读合同 |
| 设计完成 | U5 ADR / U3 清单（F/B1） | 十问答案 + Owner 图 + 状态机 + 事务边界 + 迁移/回滚 + 测试矩阵；U3 逐表清单与三个 ATTACH 合同 |
| 未开发 | U3 影子迁移工具（B2/B3） | 仅有清单与设计；未实现导出/导入/对账代码 |
| 未开发 | Vue 业务补齐（E） | 本轮未开工；等待与后端接口能力一起排期 |
| 未开发 | 跨域删除证据来源（A3 剩余） | 产物引用 Owner、NAS/OSS/S3 退役探测未实现，生产删除仍阻断 |
| 安全设计阻塞 | U2 生产切换/回滚演练 | 需授权与隔离真实部署；`STORAGE_SOURCE_PROVIDER` 仍默认 sqlite |
| 已完成代码 | U2 CI 覆盖 | storage 单元 Job 装 psycopg[binary]；新增 `storage-source-postgres` Job（PG16 service，10 项真实 PG 合同，JUnit+无 skip 守卫） |
| 已完成代码 | U2 切换锁统一 | `storage_source_switch_lock_path` 统一 DB/记录/标记三种入参为同一锁；写者、admit、finish、abort 共享 |
| 已完成代码 | U2 顶层事务 | admit 要求 IDLE 连接、单事务内 advisory 锁+generation+import+reconcile+cutover_state；COMMIT 后校验 IDLE 才写准入记录 |
| 已完成代码 | U2 恢复语义 | 提交前失败移除标记；提交后失败保留标记，finish（已发布）/abort（未发布）恢复；损坏/未知状态 fail-closed |
| 已完成代码 | 准入 Provider 严格校验 | 缺失/未知 Provider 视为无效记录：写者拒绝、`cutover_status` 报 INCONSISTENT；合法 sqlite/postgresql 不变 |
| 已完成代码 | U1 revision 证明 | `require_revision_token`：revision 不可用即证据不完整（409），不再以 None==None 证明稳定 |
| 已完成代码 | 素材旧数据补查 | 命中 200 行上限即 `MaterialEvidenceIncomplete`（409），不再当作"不存在" |
| 未完成开发 | U3 素材+GT+负样本池 | 需联合边界设计（batch ATTACH、rescan manifest、picker usage/GT，ATTACH、负样本池同库事务），未开始 |
| 未完成开发 | 训练准备与缓存 | Prepare/Cache 复用依据、取消回收与磁盘占用仍需治理 |
| 未完成开发 | 转换 L0–L5 | 数值/检测/板端合同补齐与算能 BModel 误检根因待现场证据 |
| 未完成开发 | 任务执行架构 | 正式 Runner、进程句柄、恢复与 Legacy 退役条件 |
| 安全设计阻塞 | U5 任务库迁移 | 必须与执行权威、Lease、资源预留、恢复联合设计 |
| 安全设计阻塞 | 存储源回滚（rollback） | 反向切换需目标侧新写后的回滚证据，当前只阻断不自动回滚 |
| 安全设计阻塞 | 存储源跨域删除 | 需素材引用证据与存储退役证明，Provider 已声明能力缺口并对普通配置放行 |
| 安全设计阻塞 | 整算法删除/凭据轮换/发布回退 | 缺原引用与持有者证明，保持原保护 |
| CI 待确认 | 本轮业务提交 | 推送后单次查询 |
| 真实环境待验证 | 20 万素材、2 万批选、NAS/OSS | 需生产级隔离环境，未执行 |
| 真实环境待验证 | BModel/RKNN/昇腾 实机 | 无授权硬件，未执行 |
| 用户授权待确认 | 生产库切换、默认入口切换、supervisor-required | 均未启用 |

## 第十四批：evidence 命名空间校验下沉到导入边界（2026-11-27，本批）

- 起始 `19265f18f50c8c5fa82e763cc058cd36ec40ae3a`。VERSION 42.24.592 未改。
- 原全局检查只在 `pending_clear_eligible()`（pending + full）中执行，普通 full / incremental 仍可写入未知 evidence 命名空间。现提取 `evidence_namespace_error(snapshot)`，在 `import_project_snapshot()` 的 advisory lock 之后、任何 DELETE/INSERT/UPDATE 之前对所有模式与所有项目执行：允许集合严格为 `EVIDENCE_TABLES` 十张表的 `store.evidence.table`；`counts`/`digests` 中任何集合外 `*.evidence.*` 键拒绝；stores 中未知 store 携带 `evidence`（含空字典）拒绝；已知 store 的 evidence 必须是 dict、值必须是 list；非字典 store payload 不被静默跳过。pending 项目抛 `U3_PENDING_IMPORT_INCOMPLETE`，其他项目抛 `U3_EVIDENCE_NAMESPACE_INVALID`；未知 evidence 无法进入 `evidence_row`。十张表的 absent 保留/empty 清空语义不变。
- 新增真实 PostgreSQL 矩阵用例：pending 与非 pending × full 与 incremental，覆盖未知 store 携带证据、未知 store 的 `evidence={}`、非字典 store payload；每次拒绝后 stores/table_state/revisions（及 pending 标记）完全不变；合法快照在两种模式下仍正常导入。
- 验证：`test_u3_schema_upgrade_postgres.py` 10 项 + `test_u3_material_gt_postgres.py` 16 项 = **26 passed**（真实 PostgreSQL，0 skip）。

## 第十三批：全局 evidence 命名空间校验（2026-11-27，本批）

- 起始 `d9c0e5d6d55337c1a965cc69c382a59714305972`。VERSION 42.24.592 未改。
- 原检查只遍历 `EVIDENCE_TABLES` 的 materials/annotations，`other.evidence.unknown_table` 形式或未知 store 携带 evidence 可绕过。现建立允许集合 `store.evidence.table`（10 张历史证据表），对 `counts`/`digests` 中所有含 `.evidence.` 的键做全局比对（任何集合外键即拒绝），并扫描 `stores` 中所有 store 的 `evidence` 子结构（未知 store 或未知 evidence 表拒绝）。十张正常证据表与 absent 保留/empty 清空语义不变。
- 定向用例在同一 pending 场景下再增三种非法快照（未知 store 的 counts 键、未知 store 的 digests 键、未知 store 携带 evidence 数据），均重算 `content_digest` 后仍被 `U3_PENDING_IMPORT_INCOMPLETE` 拒绝，且每次拒绝前后 stores/evidence/table_state/revisions/pending 完全一致；原始完整快照随后正常清除标记。
- 验证：`test_u3_schema_upgrade_postgres.py` 10 项 + `test_u3_material_gt_postgres.py` 15 项 = **25 passed**（真实 PostgreSQL，0 skip）。

## 第十二批：evidence absent 状态严格校验（2026-11-27，本批）

- 起始 `f3e08978119f5ab3a9e9661cc2dc5ef3f1384859`。VERSION 42.24.592 未改。
- `pending_clear_eligible()` 收紧 evidence 合同：`table_state.present` 必须严格为 bool（`None`/`1` 拒绝）；absent 时 `row_count` 必须实际存在、为 int（非 bool）、值为 0；`stores.evidence` 中不得出现该表键（即使值为 `None`），`counts`/`digests` 也不得出现该表键；未知 evidence 表除 `stores.evidence` 外，还覆盖 `counts`/`digests` 中 `*.evidence.*` 的未知键。absent 保留历史、empty 清空的既有语义不变。
- 新增真实 PostgreSQL 用例：10 种非法快照（present=None/int、absent 缺 row_count、row_count=bool/1、evidence 值为 None、counts/digests 残留键、counts/digests 未知 evidence 键）在 pending 项目上全部 `U3_PENDING_IMPORT_INCOMPLETE` 拒绝，且每次拒绝后 `stores`/`table_state`/`revisions`/pending 标记与拒绝前完全一致；随后原始完整快照正常清除标记。
- 验证：`test_u3_schema_upgrade_postgres.py` 10 项 + `test_u3_material_gt_postgres.py` 15 项 = **25 passed**（真实 PostgreSQL，0 skip）。

## 第十一批：证据表逐表校验、revision 完整性与外键有效性（2026-11-27，本批）

- 起始 `5a6a5e5ab02173a93f0ce44d871d58ce708b8a0c`。VERSION 42.24.592 未改。
- P1-1：`pending_clear_eligible()` 原先只遍历快照中已存在的 evidence 项，整张表连同 counts/digests 一起缺失仍可能通过。现在遍历 `EVIDENCE_TABLES` 全部 10 张：每张必须有 `table_state`；present=True 时 evidence 键存在、为 list、counts==长度、digests==重算摘要、`table_state.row_count`==长度；present=False 时 `row_count` 必须为 0，且不得出现伪造的 evidence/counts/digests 键；未知 evidence 表直接拒绝。absent/empty 业务语义未变。
- P1-2：新增真实 pending+evidence 回归（先导入真实 evidence 行→设 pending→删一张表的数据/table_state/counts/digests 并重算 content_digest→full 导入被 `U3_PENDING_IMPORT_INCOMPLETE` 拒绝，前后 stores/table_state/revisions/pending 完全一致；原始完整快照随后成功并清除标记）；另加 pending 下"源表 absent"合法用例：present=False 不阻断，目标历史 evidence 保留、reconcile 报 `retained_target_evidence` 且 same=true。
- P2-1：revision 要求 `materials`/`annotations`/`negative_pool` 三项均存在且为非负整数；新增缺 `negative_pool` 的拒绝用例。
- P2-2：外键校验读取 `pg_constraint.convalidated`，列映射正确但 `NOT VALID` 的外键同样 `U3_SCHEMA_STRUCTURE_INVALID`；新增真实 PostgreSQL 用例。
- 验证：`test_u3_schema_upgrade_postgres.py` 10 项 + `test_u3_material_gt_postgres.py` 14 项 = **24 passed**（真实 PostgreSQL，0 skip）。

## 第十批：pending 前置门槛、来源信任边界与结构补强（2026-11-27，本批）

- 起始 `5d2df928564c8fbca39abc0459eff9f9f586e1dd`。VERSION 42.24.592 未改。
- P1-1：pending 项目的 full 导入此前先删后判，可能留下"标记还在、数据已被部分覆盖"。现在在 advisory lock 之后、任何 DELETE/INSERT/UPDATE 之前检查 `legacy_reference_pending_import`：若存在且 `pending_clear_eligible()` 不成立，抛 `U3_PENDING_IMPORT_INCOMPLETE`，事务内不修改该项目的业务行、`table_state`、revision、evidence（测试用前后 `read_target_snapshot` 全量对比 `stores/table_state/revisions/pending` 证明）。合格快照仍按原 full 语义导入并在同一事务清除标记；incremental 永不清除；非 pending 项目的 full 语义未变。
- P1-2：明确区分"完整性"与"来源真实性"。`pending_clear_eligible()` 现已按数据内容核对 evidence（列表类型、counts、逐表 digest），不再只看键存在。CLI `command_import` 明确记录信任边界：文件按原样读取，import 只能证明结构完整与内容自洽，不能证明来源；该入口是内部受控运维路径，快照应来自 `u3_shadow_cli export`，本构建没有签名/密钥管理，也不宣称密码学保证。
- P2 结构校验：`_assert_target_structure()` 增加 `annotation_label_reference` 主键列顺序必须为 `(project_id,image_id,label_code)`、`project_id` 列存在，以及 `negative_pool_link` 两个外键的**本地列→远端列映射**（member：project_id,material_id→project_id,material_id；category：project_id,category_id→project_id,id）与 `ON DELETE CASCADE`；不匹配即 `U3_SCHEMA_STRUCTURE_INVALID`。新增"缺主键"和"存在外键但列映射错误（NOT VALID 构造）"两种定向用例。
- P2 测试数据：`test_u3_schema_upgrade_postgres.py` 的 `scope_ref=2` 改为业务语义允许的 `1`，全文仅 0/1。
- 验证：`test_u3_schema_upgrade_postgres.py` 9 项 + `test_u3_material_gt_postgres.py` 11 项 = **20 passed**（真实 PostgreSQL，0 skip）。

## 第九批：pending 清除条件、历史错误结构识别与测试真实性（2026-11-27，本批）

- 起始 `468636d8c64cbbcaf81876c5aa5425e1f630a816`。VERSION 42.24.592 未改。
- pending 标记：原实现仅在 `mode="full"` 时无条件清除，手工构造的不完整 Mapping 也能清除。现新增 `pending_clear_eligible()`：要求 contract_version/project_id 匹配、`consistency` 来自生命周期栅栏导出、必需表的 `table_state.present=True`、typed 数据键为列表且 `counts`/`digests` 与内容逐表一致、evidence 计数/摘要存在、`content_digest` 等于按表摘要重算值、revisions 含 materials/annotations；满足才清除，否则记录 `legacy_pending_cleared=0` 与 `legacy_pending_retained=<原因>`。incremental 永不清除；清除与导入同一事务。可信调用链明确为 `export_project_snapshot`（SQLite Owner + 生命周期栅栏 + revision 复核）→ `import_project_snapshot`；自报摘要只证明内容一致，不单独证明来源可信。
- 历史错误结构：`ensure_schema` 现在每次打开都执行 `_assert_target_structure()`（同一事务内），用 `information_schema.columns` 核对 `annotation_label_reference` 七字段、用 `pg_constraint` 核对 `negative_pool_link` 的成员/分类双外键且均 CASCADE；不满足即 `U3_SCHEMA_STRUCTURE_INVALID`，detail 明确要求从权威 SQLite 导出重建 w3_material_gt，不自动修复、不删旧数据、不新增 v4、不改历史 DDL/checksum。
- 测试真实性：legacy JSON 用例改为真实 `AnnotationRepository.rebuild_reference_index()` 生成投影（m1 正式 GT 优先、m2 legacy JSON 有框按 owner 规则得 fire 3/1 与 smoke 1/1、m3 无框不产生行），`scope_ref` 仅 0/1；并断言 pending 时 `reconcile.same=false` 且含 `legacy_reference_pending_import`、不完整 full 快照不清除、真实完整快照清除后 same=true；升级用例构造"已记录 v3 但缺 source_kind"和"缺分类外键"两种历史坏结构，均被 `U3_SCHEMA_STRUCTURE_INVALID` 阻断（detail 含缺失项与重建指令）。
- 验证：`test_u3_schema_upgrade_postgres.py` 8 项 + `test_u3_material_gt_postgres.py` 11 项 = **19 passed**（真实 PostgreSQL，无跳过）。v1/v2/v3 checksum 未变。

## 第八批：v1 升级后 source_kind 合同修复（2026-11-27，本批）

- 起始 `e078b451876c1b01ca1d6d87b02731a0d1ce2dfd`。VERSION 42.24.592 未改。
- 根因：v1→v2 的临时表 `annotation_label_reference_v2` 漏了 `source_kind`，而 `_SCHEMA_V2`、`REQUIRED_COLUMNS`、`import_project_snapshot`、`read_target_snapshot` 都要求该字段；`CREATE TABLE IF NOT EXISTS` 无法修补已存在但缺列的表，于是升级后正式表无法导入/读取（测试只查行数，未走真实读写 SQL）。
- 修复：临时表增加 `source_kind TEXT NOT NULL`，从 `annotation_label_reference_legacy` 原样复制；`source_kind` 不进入主键、不参与冲突去重，仍保留为正式业务字段；多 source_kind 冲突检测与 `U3_UPGRADE_REFERENCE_CONFLICT` 不变。迁移后新增 `information_schema.columns` 实际列校验（缺任一 REQUIRED_COLUMNS 即 `U3_UPGRADE_REFERENCE_SCHEMA_INVALID` 并回滚），不再依赖 DDL 的 IF NOT EXISTS。
- P1 legacy JSON 语义：v1 的 `box_count/scope_ref=0` 与 `COALESCE(annotation_state,'unannotated')` 只能作为过渡默认值，不能声称等于 SQLite 真值。现升级后写入 `store_revision(project_id,'legacy_reference_pending_import')` 标记，`read_target_snapshot` 暴露 `legacy_reference_pending_import`，`reconcile` 将其列为阻断（目标未完成）；只有 authoritative 全量导入（`mode="full"`，来自 SQLite 导出，含 `_reference_rows()` 计算的正式/legacy JSON 投影）才清除标记并返回 `legacy_pending_cleared=1`。未新增第二套 legacy JSON 解析或迁移机制。
- 验证：`test_u3_schema_upgrade_postgres.py` 6 项（真实 v1→v3 后 source_kind 列与值一致、升级后 `read_target_snapshot`/`import_project_snapshot` 走真实业务 SQL、导入前后 box_count/scope_ref/state/source_kind 一致、全量导入清除 pending 标记、重复 ensure_schema 幂等、原有冲突/悬空/双外键/级联/篡改/更高版本保留）；`test_u3_material_gt_postgres.py` 11 项（新增 legacy JSON 投影测试：正式 GT 优先、legacy JSON 有 boxes 计算 3/1、无 boxes 不伪造行；导入后逐字段一致且 reconcile same）。共 **17 passed**（真实 PostgreSQL，无跳过）。v1/v2/v3 checksum 未变。
- 未完成（不在本轮范围）：U3 Picker PostgreSQL 等价读、U5 实际迁移、Vue、模型转换；U5 仍 DESIGN_ONLY / NOT_IMPLEMENTED / NOT_VERIFIED。

## 第七批：v1→v2 数据保真迁移与 stop_proof 可信性（2026-11-27，本批）

- 起始 `933dfe8d34ba691736914bfa9fc050738c784c23`。VERSION 42.24.592 未改。
- P0-1A annotation_label_reference：原 v1→v2 直接 `DROP TABLE ... CASCADE` 后重建，v1 的 (project,image,label,source_kind) 行被整体丢弃。现迁移为：①把 v1 行原样写入 `annotation_label_reference_legacy`（保留 source_kind 与完整主键）；②建立 v2 typed 表；③按 (project,image) 关联正式 `annotation` 取可信 `annotation_state`（无 GT 时用 `unannotated`，为明文历史兼容规则），`box_count/scope_ref` 取 v1 从未持久化的历史默认 0；④同一 (image,label) 在 v1 存了多个 source_kind 时，唯一主键冲突被转换为稳定错误码 `U3_UPGRADE_REFERENCE_CONFLICT` 并整体回滚（不静默去重/丢弃）；⑤迁移后比对 legacy 与 typed 行数，不一致即 `U3_UPGRADE_REFERENCE_LOSS`。
- P0-1B negative_pool_link：原迁移仅 `CREATE TABLE IF NOT EXISTS`，旧表的外键不会被修改。现 v1→v2 建立 `negative_pool_link_v2`（成员 + 分类两组外键，均 ON DELETE CASCADE），复制旧关联，校验通过后替换旧表；存在悬空分类引用时外键冲突转为 `U3_UPGRADE_LINK_ORPHAN` 并回滚，不静默删除关联。v2→v3 保持 v3 唯一索引（`lower(name COLLATE "C")`）并为 v2 直建库补建 legacy 表。
- 版本与 checksum 不变：v1 `20eadb1b13ca742a5f2665975156d46812f27f66509f78dfd5ed3d971604b1ed`（9628234e）、v2 `20f294c74be4a2aeaf4ab8ff6046034a49dcd564bcd6e19b62d6404cde2e6923`（c6a94215）、v3 `f7d563f684b3b3c5b26b2fdb3183c8377f7455db6fe2b0f8145bc48a07344735`（当前 DDL，未因本轮改动而变化，legacy 表仅由迁移创建）。
- P0-2 stop_proof：仓库只有**按任务**的远端 Agent 停止证明（`node_agent_settlement.stop_proof_digests` / `STOP_VERIFIED`），不能证明所有 Worker 服务与节点已排空；`claim_next` 只收 worker_id，未登记 Worker 仍可领取。因此 readiness 不再接受调用者传入的任意字典/字符串（原先 `workers_stopped=true` + 任意文本即可放行）：`stop_proof_status` 只有 `MISSING` / `UNVERIFIED` 两种，分别阻断 `external_worker_stop_proof_required` / `external_worker_stop_proof_unverified`；本轮**没有**可信验证器，所以即使 tasks/租约/GPU/Worker 全空，`ready_for_cutover` 也恒为 false。未来证明合同已写入常量：nodes、worker_services、process_identities、observed_at、expires_at、source、verifier_signature。
- 定向验证：`test_u3_schema_upgrade_postgres.py` 5 项（真实 v1→v3 保真：legacy 保留两种 source_kind、typed 计数为零默认值+GT 状态；v1 冲突/悬空分类分别拒绝并回滚；真实 v2→v3 两组外键、删分类/删素材级联；v1/v2/v3 篡改与更高版本拒绝；重复执行幂等）、`test_u3_material_gt_postgres.py` 10 项、`test_task_store_readiness.py` 12 项 = **27 passed**。未跑全仓 pytest / Playwright。
- 未完成（不在本轮范围）：U3 Picker PostgreSQL 等价读、U5 实际迁移、Vue、模型转换；U5 ADR 仍为 DESIGN_ONLY / NOT_IMPLEMENTED / NOT_VERIFIED，readiness 通过不等于具备真实切换条件。

## 第六批：U5 readiness fail-closed、U3 Schema v3 与证据读取区分（2026-11-27，本批）

- 起始 `cbf0bfb188705dea9375e3a7ef415598ee45718c`（25/25 CI 通过）。VERSION 42.24.592 未改。
- P0-1 readiness fail-closed：删除 `_scalar()`/`_columns()` 把 `sqlite3.Error` 变成 0/空集合的兜底；任何 SQLite 查询或 PRAGMA 异常都向外传播并包装为 `TaskStoreReadinessError`。`tasks`、`worker_instances`、`gpu_reservations` 现在都是**必要表**（分别来自基础任务 Schema 与 `ensure_gpu_runtime_schema`），缺失或关键字段缺失返回结构阻断（`<table>_table_missing` / `<table>_incomplete:...`）并 `ready_for_cutover=false`；未知状态不再可能被报告为可切换。
- Worker 注册合同（只读核实）：`TaskRepository.claim_next(worker_id, ...)` 只接受一个 `worker_id` 字符串，**不要求** `worker_instances` 中存在对应实例；因此"数据库里没有活动实例"不能证明所有 Worker 已停止。readiness 新增 `external_stop_proof` 入参（需 `{workers_stopped: true, evidence: <非空>}`），未提供即阻断 `external_worker_stop_proof_required`，并把切换前置条件明确为"外部服务停止/节点排空证明 + 无活动/未知租约 + 无未证明停止 + 无 GPU 预留"。
- P0-2 Schema v3：`SCHEMA_VERSION=3`。v1/v2 的 DDL 现为**真实历史字面量**并各自保留 checksum：v1 取自 `9628234e`（3326 字符，`20eadb1b13ca…`）、v2 取自 `c6a94215`（4212 字符，`20f294c74be4…`）、v3 为当前含 `lower(name COLLATE "C")` 的唯一索引（4526 字符，`f7d563f684b3…`）。新增显式 v2→v3 迁移（仅重建唯一索引），v1→v3 按 v1→v2→v3 路径执行；每个已执行版本都以**自身** checksum 写入迁移行，历史行按各自版本校验（不再动态用当前 DDL 覆盖）。删除历史迁移行规避校验仍会被缺版本/校验失败拒绝。
- P1-3 证据表读取异常：`_sqlite_columns()` 不再把 `sqlite3.Error` 当作空集合；表不存在仍由空列集合表示（PRAGMA 对缺失表不报错），元数据读取异常则经外层包装为 `U3_OWNER_UNREADABLE` 失败关闭，不会被误判为"表不存在→保留证据"。十张证据表的主键身份、摘要、重放与项目隔离合同未改。
- 定向验证：`tests/integration/test_u3_material_gt_postgres.py` 10 项（含元数据异常 fail-closed）、`tests/integration/test_u3_schema_upgrade_postgres.py` 3 项（真实 v1→v3、真实 v2→v3、篡改 v1/v2/v3 与更高版本拒绝，升级后素材/标签/GT/负样本关联完整、索引为 C collation、ASCII 冲突拒绝而非 ASCII 不折叠）、`tests/unit/test_task_store_readiness.py` 12 项（含 tasks 查询失败、worker/gpu 表缺失与字段缺失、PRAGMA 异常、stop proof 缺失/存在）= **25 passed**。未跑全仓 pytest / Playwright。
- 未完成（不在本轮范围）：U3 Picker PostgreSQL 等价读、模型转换 G1、Vue 母模型管理；真实环境验收均未执行。
- 保护边界：VERSION、AGENTS.md、vendor、四份未跟踪保护文档未改。

## 第五批：第四批交付的五项定向核验与最小修复（2026-11-27，本批）

- 起始 `c6a942159fcb72f828a7385f2c5e0cf448270911`（CI_PASS）。VERSION 42.24.592 未改。本轮先只读核验，再只修真实缺陷。
- 核验 1（NOCASE 等价）：SQLite `name COLLATE NOCASE` 只折叠 ASCII A–Z；PostgreSQL `lower()` 跟随集群 locale，在 UTF-8 集群上会连非 ASCII 一起折叠 → **不与 SQLite 等价**（会拒绝 SQLite 允许的名字）。修复：唯一索引改为 `(project_id, lower(name COLLATE "C"))`（C collation 仅 ASCII 折叠，与集群 locale 无关）。实测：`FIRE`/`fire` 冲突被拒；`Ä`/`ä` 两行都允许；业务名（如「火焰」）不受影响。注意此改动改变 shadow v2 DDL 与 checksum（无任何部署依赖，升级测试动态取 checksum）。
- 核验 2（十张证据表）：原测试只覆盖 4 张。现按真实 DDL 构造并覆盖全部 10 张（material_migrations / material_storage_audit / material_retirements / material_cleanup_deferred / material_assignment_receipts(WITHOUT ROWID) / negative_pool_operations / annotation_delete_backup / annotation_negative_reviews / annotation_candidate_commits / task_negative_confirmations），逐表核对读取、写入、主键身份（同内容不同主键不合并）、部分删除、摘要对账与重放幂等。**源表存在但为空** → 该表目标清空；**源表不存在** → 保留目标历史（`retained_target_evidence` 非阻断，显式保留合同），两种情形分别断言。
- 核验 3（v1 真实性）：发现上一轮的 `_SCHEMA_V1` 是从当前代码派生的（3327 字符，checksum `dbde9fcf…`），并非历史版本。真实 v1 取自首次引入 U3 的提交 `9628234e`（3326 字符，checksum `20eadb1b…`），已以字面量内嵌；升级测试用该真实 v1 建库、升到 v2 并校验篡改/更高版本拒绝。
- 核验 4（活动 Worker 阻断）：活动 Worker 仍可领取 SQLite 任务、续租、写状态与结果；项目没有 OS 级隔离合同可用于切换期间冻结它们。因此 readiness 新增 `active_worker_instances_require_drain` 阻断（活动与过期实例分别报告），切换前置条件明确为"worker 实例全部停止/过期 + 无活动租约 + 无未证明停止"。另外发现 `tests/unit/test_task_store_readiness.py` **未在**任何 workflow 中执行：已加入 `task-runtime-truth.yml` 的 pytest 列表与 paths（`platform_core/task_store_readiness.py`、该测试文件），未新建测试体系。
- 核验 5：本轮只运行修改涉及的定向测试；未跑全仓 pytest / Playwright / 完整构建。
- 验证：U3 真实 PostgreSQL 11 项（主文件 9 + 升级 2）+ U5 单测 8 项 = **19 passed**；两个 workflow YAML 解析通过。
- 未完成（不在本轮范围）：U3 Picker PostgreSQL 等价读、模型转换 G1/BMODEL 证据绑定、Vue 母模型管理。真实环境（20 万素材、2 万批选、缓存磁盘、NAS/OSS/S3、BM 系列/RKNN/昇腾、U2 生产切换演练、U3 真实项目对账）均未验证。
- 保护边界：VERSION、AGENTS.md、vendor、四份未跟踪保护文档未改。

## 第四批：U3 证据/Schema/快照与 U5 readiness 复核整改（2026-11-27，本批）

- 起始 `78379728cd3f8d006d816f9c3fd9aab715aff101`。VERSION 42.24.592 未改；未启用 PostgreSQL 生产 Provider、未迁移真实数据、未连接 4070/A800。提交：`f2c16994`（U3）、`36af96b7`（U5）、本文档。
- 证据导入缺陷（已修）：原逻辑用 `(store, table_name)` 作 keep 键、却拿 `row_key` 与 `k1` 比较，多张证据表连续导入时会把先前表清空。现在每 `(project_id, store, table_name)` 只同步自己的行：源表存在→按行集合删除不在快照中的行并 upsert；源表存在但为空→清空该表；源表不存在→保留目标已有行（显式历史保留合同，不伪装为空）。证据身份改为**真实主键**（无主键表才用整体内容），相同 payload 不同主键仍是两行；两侧证据列表按该身份排序，摘要稳定。
- 池约束（已修）：`negative_pool_category` 增加 `(project_id, lower(name))` 唯一索引（等价 SQLite `COLLATE NOCASE`）；`negative_pool_link` 同时具备成员外键与分类外键且均为 `ON DELETE CASCADE`；实测大小写冲突被拒绝、删分类级联删关联、删素材级联删成员/关联/算法成员。
- Owner 字段合同（已修）：每张必需表声明必需字段（materials.id/storage_source_id/object_key/content_sha256/payload_json、annotations.image_id/annotation_state/version/content_digest/boxes_json、material_labels.material_id/label_code、annotation_label_references 六字段等），缺字段即 `U3_OWNER_INCOMPLETE`；源端 schema 版本按支持范围校验（素材 5–8、GT 3）；必需表为空是合法空数据，结构异常不是。
- v1→v2 升级（已修）：历史迁移行按**其自身版本**的预期 checksum 校验（新增 `schema_checksum_for(version)` 与真实 v1 DDL 常量），不再用 v2 checksum 校验 v1；真实 v1 Schema 可升级到 v2（新表/新字段/唯一索引齐全，旧素材行保留），篡改 checksum 与更高版本均被拒绝。CI U3 步骤现跑两份文件（10 项，守卫 ≥10、0 skip、0 fail）。
- 目标快照一致性（已修）：`read_target_snapshot` 要求空闲连接、显式 `SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY`，多表读取同一快照，并在结果中记录 `snapshot={isolation,read_only,identity}`；调用方已开事务时拒绝（`U3_TARGET_SNAPSHOT_TRANSACTION_BUSY`）。并发实测：读取中途另一连接提交的新 label 不出现在本次快照，下一次读取才可见。
- U5 readiness（已修）：`cancelling_unverified`/`recovery_blocked_*` 实为**stage** 而非 TaskStatus，改查 `status='CANCEL_REQUESTED'`+`stage='cancelling'` 与 `stage LIKE 'recovery_blocked%'`/`process_cleanup_blocked`/`lease_expired_process_alive`；时间默认真实 UTC（可注入）；活动/过期/缺失租约三类分别报告，RUNNING/CANCEL_REQUESTED 无到期时间计为 `unproven_lease_window` 阻断；校验任务库 schema 版本（仅 8）与必需列；SQL 读取失败抛 `TaskStoreReadinessError` 而不是返回 0；过期 worker 实例报告并阻断，活动实例仅报告；不修改任何任务状态。
- 验证：U3 真实 PostgreSQL **10 项**（8 主 + 2 升级）、U5 单测 **7 项**、SmartAudit 合同 **2 项**（上批，保留）；`py_compile`、`git diff --check` 通过。未跑全仓 pytest/Playwright/完整构建。
- 未完成（本轮明确不做）：U3 Picker PG 等价读、模型转换 G1/BMODEL 证据绑定、Vue 母模型管理。真实环境（20 万素材、2 万批选、缓存磁盘、NAS/OSS/S3、BM 系列/RKNN/昇腾、U2 生产切换演练、U3 真实项目对账）均未验证。
- 保护边界：VERSION、AGENTS.md、vendor、四份未跟踪保护文档未改。

## 第三批：SmartAudit 写锁、U3 正确性收口、U5 只读诊断（2026-11-27，本批）

- 起始 `9628234e79f8f06147c8d5dca013e334b9320e1e`。VERSION 42.24.592 未改；未启用 PostgreSQL 生产 Provider、未迁移真实数据、未连接 4070/A800。提交：`f942bf26`（SmartAudit）、`5e2f0198`（U3）、`edc74183`（U5 readiness）、本文档。
- SmartAudit：`writeBusy` 此前在 create/review/cancel/retry 设置后无人释放（异常/未知结果后整页永久 busy），且复核回调在仍持锁时调用 `loadFindings()`，刷新被 `writeBusy` 直接短路丢弃。现统一 `writeOnce()`：设置锁 → `reads.run` → `finally` 清锁；复核刷新改到**成功后且锁已释放**的钩子。create/cancel/retry 的错误经 `reads.errors` 展示，原 `request_id`/`generation`/`review_token` 回执与“未知结果保留原 request_id”不变。新增 `tests/frontend/smart-audit-write-lock.test.mjs`（2 项，源码合同：统一包装 + 锁外刷新）。
- U3 快照一致性（重要修正）：导出改为在 `material_annotation_lifecycle_fence` 内进行，两个 SQLite 库各自单读事务，导出后**重新读取**素材/负池/GT 的 revision 高水位，任一变化即 `U3_SNAPSHOT_SOURCE_CHANGED`；快照显式声明 `consistency=MATERIAL_ANNOTATION_LIFECYCLE_FENCE+REVISION_RECHECK`，不再宣称"两个读事务=全局原子快照"。未加该栅栏的写入者由 revision 复核检测而非静默混入。
- U3 Owner 完整性：必需表按 store 强制（缺失即 `U3_OWNER_INCOMPLETE`），每张表记录 present/schema_version/row_count；`annotation_label_reference` 恢复 `box_count/scope_ref/annotation_state/source_kind` 与 `PRIMARY KEY(image_id,label_code)`；10 张历史证据表（material_migrations、material_storage_audit、material_retirements、material_cleanup_deferred、material_assignment_receipts、negative_pool_operations、annotation_delete_backup、annotation_negative_reviews、annotation_candidate_commits、task_negative_confirmations）以 verbatim 行进入 `evidence_row`（rowid 表按 rowid、WITHOUT ROWID 表按复合主键分页），`table_state` 记录存在性与版本；对账验证必需表与表存在性。
- U3 完整快照导入：`import_project_snapshot(mode="full"|"incremental")`，默认 full 在单事务内先删后写（子表先于父表、仅当前 `project_id`），replay 幂等、失败整体回滚、非法规模式拒绝；标注/标注引用/素材/标签/作用域/负池链接/成员/分类均覆盖删除场景。Shadow schema 升至 v2，校验已应用版本的 checksum、拒绝高于工具的版本、提供显式升级路径。
- U5 只读前置：`platform_core/task_store_readiness.py`（`PRAGMA query_only=ON`）报告权威库、schema user_version、任务/排队数、活动与过期租约、停止未证明（`CANCEL_REQUESTED`/`cancelling_unverified`）、`recovery_blocked`、GPU 预留、worker 实例与明确 blocker 列表；不写、不领、不改租约、不切换 Provider。3 项单测（缺失库、只读不变、未证明停止阻断）。
- 验证：U3 真实 PG **4 项**、U5 单测 **3 项**、前端合同 **2 项**（node --test）、`vue-tsc --noEmit` 0 错误、SmartAudit SFC 编译通过、`py_compile` 与 `git diff --check` 通过。未跑全仓 pytest/Playwright/完整构建/规模测试。
- 未完成（本轮明确）：U3 Picker 的 PostgreSQL 等价读（ATTACH 替代）未实现；模型转换 G1 类别身份与 BMODEL 证据绑定未改代码；Vue 母模型管理（v63 安装/取消/登记）未实现。原因：均需与对应 Owner 合同一并设计，且本轮优先级给了 P0 正确性；不把审计当实现。
- 真实环境待验证：20 万素材、2 万批选、缓存冷热/磁盘回收、NAS/OSS/S3、BM 系列/RKNN/昇腾实机、U2 生产切换与回滚、U3 真实项目数据对账。
- 保护边界：VERSION、AGENTS.md、vendor、四份未跟踪保护文档未改。

## 第二批多工作流：U2 身份链、U3 影子迁移、缓存与 Vue（2026-11-27，本批）

- 起始 `6a3d7463d1946cee7e74ee1b97e5cfdf383ec631`（31/31 CI SUCCESS）。VERSION 42.24.592 未改；未启用 PostgreSQL 生产 Provider、未迁移真实数据、未操作 NAS/OSS/S3、未连接 4070/A800。提交：`68faa189`（U2 身份链）、`2ae5f3ea`（缓存）、`397e1d7d`（Vue），U3 与本文档为后续提交。
- U2 身份链：`finish_cutover` 不再只凭目标摘要恢复——marker 的 scope/operation_id/direction/previous_admission_id/generation、durable 行、准入记录形成可验证链；rollback 恢复必须同时满足"marker 属于该 durable 操作"且"本地记录是该操作的前驱或已发布结果"，否则 `STORAGE_SOURCE_CUTOVER_STATE_UNKNOWN`。所有 durable `UPDATE` 都带 `scope+admission_id+generation+phase` 条件并校验 rowcount；`abort` 按相位判定（已发布 forward 需 rollback；冻结 rollback 需连接恢复 `POSTGRES_ACTIVE`；未发布尝试直接释放 marker）。真实 PG 合同 22 项（新增错误 operation_id / 错误 scope / 错误前驱 / 错误 generation / 方向不符 / 重复 finish、abort / `SQLite→PG→SQLite→PG` 第二轮正向中断恢复）。
- U2 删除证据身份：证据新增 `scope/source_id/config_digest/operation_id`，Provider 逐项比对当前行（含配置摘要），跨 scope/跨源证据一律 `EVIDENCE_STALE`；收集器拒绝空/不可证明的项目集合与不存在的项目目录。产物引用 Owner 与 NAS/OSS/S3 退役探测仍未实现 → 生产删除继续阻断。
- U3（本轮主交付，`platform_core/u3_shadow.py` + `u3_shadow_cli.py`）：PostgreSQL schema `w3_material_gt`（material / material_label / material_annotation_scope / annotation / annotation_label_reference / negative_pool_* / store_revision，负样本成员对 material 为真实 `ON DELETE CASCADE`）；导出在**单个 SQLite 读事务**内按键集分页（复合键，页 ≤500），保留 NULL/''/0/false、JSON 原样、GT version 与 content_digest、素材与负池 revision 高水位；导入在**一个 PostgreSQL 事务**内 upsert（重放不改变任何行），失败整体回滚；对账比较表计数、ID 集合、逐表摘要、revision 高水位，并交叉检查（负池成员必须有素材、算法成员必须在池内；GT 无素材只报告不阻断，符合既有历史状态）。CLI：`status/export/import/report`。真实 PG 合同 3 项：确定性导出、导入+对账+重放、源变更检测、FK 级联、完整性失败整批回滚。**未实现** Picker 的 PG 等价读合同（ATTACH 替代）。
- 素材缓存：`MaterialCache.materialize` 冷启动只做一次内容哈希（原子 rename 后只校验长度），取消/中断（`BaseException`）不再遗留 `.part-*.tmp`；新增 3 项单测。训练准备重复 materialize/Bundle 经审计未发现，`training_workspace_lifecycle` 未改，RKNN 校准快照与 v20 无 dataset 全表写保留（会改变选择/摘要或缺少原子仓库 API）。
- Vue：质量中心新增"智能审计"面板，复用 `platform_core/smart_material_audit` 的真实 v62 接口（status/estimate/create/findings/review/retry，服务端分页 25，`request_id` 持久回执，无伪造进度）；问题行链接人工标注（`?back=`）与素材详情；训练行链接 FP/FN 真实样本子页与困难样本迭代面板；`NativeEvaluation` 支持 `?view=iteration`，`FormalAnnotations` 支持 `?back=`。`vue-tsc --noEmit` 0 错误，四个改动/新增 SFC 全部通过 `@vue/compiler-sfc` 编译；仅导航，不移动样本、不把 Test 样本送入训练。
- 未完成：转换（只完成"门禁唯一执行路径 `model_artifacts.delivery_artifact_quality_preflight` 及其调用者"审计，未改代码；类别顺序 G1 与硬件证据合同仍未实现）；U5 前置（Provider 可观测/readiness 诊断）未实施；U3 ATTACH 替代未实施；母模型管理（E1）未实施；批量暂停/恢复/停止确认**无**服务端批量 API，未做前端假批量。
- 验证：定向 46 项（U2 PG 22 + U2 unit 18 + U3 PG 3 + 缓存 3）；`vue-tsc` 0 错误 + 4 SFC 编译通过；`py_compile`、`git diff --check` 通过。未跑全仓 pytest/Playwright/完整构建/20 万压力测试。
- CI：`storage-cache-governance.yml` 的 PostgreSQL Job 增加 U3 合同步骤（JUnit 守卫 ≥3、0 skip、0 failure），paths 增加 `platform_core/u3_*.py` 与该测试文件。
- 真实环境待验证：20 万素材、2 万批选、缓存冷热与磁盘回收、NAS/OSS/S3、BM 系列/RKNN/昇腾实机、U2 生产切换与回滚演练、U3 真实项目数据对账。

## 多工作流批次：U2 完整性、素材热点、转换门禁、U3/U5 设计（2026-11-26/27，当前）

- 起始 `2bc8a01f40339924830b5563c4c73517abad7008`（该 SHA CI 24/24 SUCCESS）。VERSION 42.24.592 未改；未启用 PostgreSQL Provider、未迁移真实数据、未操作 NAS/OSS/S3、未连接 4070/A800。
- 提交边界：`5bb49655`（A1/A2/A3 合同与 SIGKILL/回滚）、`dada39ac`（A3 删除证据收集器）、`afd4fc8d`（D 门禁 + 矩阵）、`9b0928dc`（F/B1 设计文档）、`bbc6066b`（C 热点），本记录为文档提交。
- U2（A）：
  - A1 真实 SIGKILL：新增 `tests/integration/_storage_source_crash_probe.py`（子进程在三个协议点自终止，POSIX=SIGKILL、Windows=TerminateProcess），父进程用全新连接验证 durable 行、marker、准入记录、两侧写权限、generation 单调与"重新准入不重复导入"。三项测试 `test_sigkill_*`。
  - A2 反向回滚：`rollback_cutover` 冻结 PostgreSQL（advisory 锁 + `FOR UPDATE` + `SWITCHING`），独立只读事务导出当前权威快照，`import_snapshot_sqlite` 单事务 upsert/删除缺失行/原子切换默认源并拒绝"SQLite 行更新"，重新对账后发布 `ROLLBACK_APPLIED`（generation+1）、再写 SQLite 准入、最后删 marker；发布前失败恢复 `POSTGRES_ACTIVE`，发布后失败保留 marker 由 `finish_cutover` 按 durable 相位分派恢复；`abort_cutover` 在 durable 冻结时必须提供连接，否则拒绝。**所有 PostgreSQL 读取都放在各自事务内**，避免后续 `transaction()` 退化为 SAVEPOINT。CI 真实 PG 合同从 10 项增至 **18 项**（Job 守卫要求 ≥18、0 skip、0 failure）。
  - A3 删除证据：Provider 要求"当前 revision + 素材引用 0 + 产物引用 0 + 物理退役 RETIRED proof"；新增 `storage_source_delete_evidence.collect_delete_evidence` 用真实 `MaterialRepository.reference_count` 按有界项目列表统计素材引用。**产物引用与 NAS/OSS/S3 退役探测未实现**，因此生产删除仍阻断；零引用不等于对象已退役。
- C（素材热点）：`material_governance_service` 的 v12 自动划分与 v20 filtered、`quality_analysis_service` 的 v44 补数候选、`video_tasks` 幂等检查改为"id 快照 + 500 条批量 GT/素材读取"，有 dataset 作用域时写走 `mutate_dataset`；无 dataset 的 filtered 路径保留原全表事务（回调必须重算全库），v44 写事务与 Bundle 合同未动。合成 1201 行：v12 GT 快照 4270/4690ms→15/18ms（P50/P95），video 9.7ms→4.5ms；**合成数据不代表生产规模**。新增 `tests/unit/test_material_hot_paths_scale.py`（7 项）与 `docs/performance/MATERIAL_HOT_PATH_REMEDIATION_20261126.md`。
- D（转换）：`assert_delivery_quality_eligibility` 对 BMODEL 交付物（`bmodel_expected` 或 target 为 sophon/bmodel）新增硬门禁：ONNX↔BMODEL 数值与检测必须均 `consistent`，否则 `BMODEL_EVIDENCE_NOT_ELIGIBLE`（此前只看 PT↔ONNX 即放行）。证据文件/指标/产物仍可读，未改比较算法与容差；历史证据不被重写，恢复方式是到有离线 BMODEL 运行器的节点重跑。新增 L0–L5 证据矩阵（`CONVERSION_L0_L5_EVIDENCE_MATRIX_20261126.md`），逐级标注真实 Owner、错误码、证据位置、CI 与 **HARDWARE_PENDING**。
- F/B1（设计）：`U5_TASK_DB_MIGRATION_ADR_20261126.md`（十问、Owner 图、状态机、事务边界、迁移/回滚、测试矩阵）与 `U3_MATERIAL_GT_NEGATIVE_POOL_MIGRATION_INVENTORY_20261126.md`（逐表 Owner/键/revision/事务/索引/删除恢复、三个 ATTACH 的 PG 等价合同、影子迁移设计与未实现清单）。两份均为 `DESIGN_ONLY`，未落地任何表或代码。
- 未开工：B2/B3（U3 影子迁移工具——只有清单与设计，没有导出/导入/对账代码）、E（Vue 业务补齐）。
- 验证（本轮定向）：U2 真实 PG 18 项 + U2 unit 18 项；C 新测试 7 项 + 关联 28/35 项；D 新测试 4 项 + `test_conversion_numeric_consistency`/`test_model_artifacts` 145 项 + 转换 API 62 项 + 真实 PT→ONNX→准入 1 项；`py_compile`、`git diff --check` 通过。未跑全仓 pytest/Playwright/前端构建/20 万压力测试。
- 真实环境待验证：20 万素材与 2 万批选、训练准备冷热缓存、NAS/OSS/S3、BM1684/BM1684X/BM1688、RKNN 板端、昇腾运行期、生产切换与回滚演练。
- 保护边界：VERSION、AGENTS.md、vendor、四份未跟踪保护文档未改；未连接 4070/A800。

## 5074e795 收口：U2 PostgreSQL Job 的 requests 依赖（2026-11-26，当前）

- 起始 `5074e7951c06660880a4871acdd0309ab0db83b1`。两个 Storage Cache Governance 失败（push 45845036597 / PR 45845050654）根因：`ModuleNotFoundError: No module named 'requests'`。
- 调用链：`tests/integration/test_storage_source_postgres.py → platform_core.storage.source_repository → platform_core/storage/__init__.py → platform_core/storage/remote.py → import requests`（OSS/S3 SDK 为惰性导入，故只缺 requests）。
- 修复：仅在 `storage-source-postgres` Job 的 `Install U2 PostgreSQL contract dependencies` 追加 `requests` 并注释依赖链；未改生产代码、未改 SQLite 逻辑、未 mock/skip/删断言、未扩大依赖集合。
- 本地验证：`tests/integration/test_storage_source_postgres.py` + `tests/unit/storage/test_storage_source_provider.py` + `test_source_repository.py` 共 39 项通过（含 10 项真实 PostgreSQL）。
- U2 状态不变：`PROVIDER_SCHEMA_MIGRATION_IMPLEMENTED + CUTOVER_PROTOCOL_IMPLEMENTED / CUTOVER_NOT_READY`；未启用 PostgreSQL 模式、未做真实迁移。

## 062553d6 CI 收尾：Storage Cache Governance 与 U2 真实 PostgreSQL 覆盖（2026-11-26，当前）

- 起始本地及远端 `062553d61381b2aad0ce7a2e62451b0499cee5a0`。VERSION 42.24.592 未改。状态 `CODE_COMPLETE（CI 收尾与证据修正）/ CI_PENDING / U2: PROVIDER_SCHEMA_MIGRATION_IMPLEMENTED + CUTOVER_PROTOCOL_IMPLEMENTED + CUTOVER_NOT_READY`。
- Storage Cache Governance 两个失败（根因与修复）：`tests/unit/storage/test_storage_source_provider.py` 的准入事务用例导入 `psycopg.pq.TransactionStatus`（真实的 idle/INTRANS 枚举），而该 focused Job 未安装驱动。仅在 focused 依赖中追加 `"psycopg[binary]"`，未改生产依赖、未 skip/mock/删断言、SQLite 业务逻辑未动。
- U2 PostgreSQL 集成测试进入 CI：`storage-cache-governance.yml` 新增独立 Job `storage-source-postgres`（`postgres:16` service + healthcheck、最小依赖 pytest/psycopg[binary]/filelock、`MC_TEST_POSTGRES_DSN`、`MC_REQUIRE_POSTGRES=1`、`--confcutdir=tests/integration`、只跑 `tests/integration/test_storage_source_postgres.py`、`--junitxml` 并**拒绝任何 skip/失败、要求至少 10 项**、上传报告）；paths 触发补 `platform_core/storage_source_*.py` 与 `tests/integration/test_storage_source_postgres.py`（push 与 PR 两侧）。
- 并发证据修正：原 `test_admit_waits_for_an_in_flight_writer_and_sees_its_commit` 是测试外部**手动持锁**再等待，且 `owner.create()` 已返回——只证明"持锁等待"，未证明"未提交写入"。现改为 `test_admit_cannot_pass_an_uncommitted_repository_write`：用仓库自身写路径中的时间戳辅助函数作**窄屏障**，让真实 `repository.create` 在**仍持 switch 锁、SQLite 事务尚未 COMMIT** 时暂停；此时启动 `admit_cutover`，断言 0.5s 内未返回；释放后断言写入已提交且准入目标**包含该行**。屏障位于仓库内部，未在测试外部加锁。
- 崩溃恢复表述修正：三个中断用例改为异常注入命名与文档（`test_import_failure_before_commit_rolls_back_and_releases_the_marker`、`test_exception_after_commit_before_record_is_recovered_by_abort`、`test_exception_after_record_is_recovered_by_finish_cutover`），明确指出**不是 SIGKILL 实测**：提交前异常由代码清理移除 marker（真实进程终止则保留 marker，属同一状态的 fail-closed 变体，由 abort 恢复）；提交后/记录前与记录后/marker 前两种窗口下，标记与记录顺序保证真实进程终止留下相同的磁盘状态，恢复分别由 abort 与 finish 完成。`abort_cutover` 文档明确：abort **不是** PostgreSQL 数据回滚，目标侧可能保留未准入的行（无本地准入记录时 Provider 拒绝一切写，后续准入会重新导入并对账）。
- 验证（本轮）：`tests/integration/test_storage_source_postgres.py` 10 项真实 PostgreSQL 通过；`tests/unit/storage/test_storage_source_provider.py` + `test_source_repository.py` 29 项通过；`py_compile` 与 `git diff --check` 通过。未跑全仓 pytest/Playwright/前端构建/20 万素材压力测试。
- 未启用：`STORAGE_SOURCE_PROVIDER` 仍默认 sqlite；未做生产切换/迁移，未操作 NAS/OSS/S3；未启动 U3/U5。U2 = **CUTOVER_NOT_READY**（CI 通过不等于生产就绪）。
- 保护边界：VERSION、AGENTS.md、vendor、四份未跟踪保护文档未改；未连接 4070/A800。

## 141026b1 安全复审整改：切换锁、PG 顶层事务、Provider 与 revision fail-closed（2026-11-26，当前）

- 起始本地及远端 `141026b1ef9f6190d6d51ada9108637c131ac163`（上一轮 51/51 CI SUCCESS）。VERSION 42.24.592 未改。状态 `CODE_COMPLETE（本轮四项）/ CI_PENDING / U2: PROVIDER_SCHEMA_MIGRATION_IMPLEMENTED + CUTOVER_PROTOCOL_IMPLEMENTED + CUTOVER_NOT_READY / PRODUCTION_NOT_VERIFIED`。
- P0-1 切换锁路径不一致（根因与修复）：`storage_source_switch_lock` 原按传入路径的 **parent** 建锁——SQLite 写者传 `storage_sources.sqlite3`（锁在 `storage/`），而 admit/finish/abort 传准入记录（锁在 `storage/storage_source_migration/`），两侧根本不是同一把锁，切换无法等待已通过 authority check 的写者。新增 `storage_source_switch_lock_path()` 作为**唯一**锁身份解析：数据库文件、准入记录、转换标记、锁文件本身都归一到 `<storage>/.storage-source-switch.lock`；写者与 admit/finish/abort 现在共享同一把 FileLock；保留同线程重入、跨进程互斥、lifecycle→switch 顺序，普通 SQLite 业务行为不变。
- P0-2 PostgreSQL 事务边界（根因与修复）：`admit_cutover` 原在 `connection.transaction()` **之前** 调 `_durable_generation()`，该 SELECT 在非 autocommit 连接上开启隐式事务，使随后的 `transaction()` 变成 SAVEPOINT；于是本地准入记录与 marker 删除可能发生在 PostgreSQL 真正 COMMIT 之前。现在：入口 `require_idle_connection`（已开启事务直接 `STORAGE_SOURCE_CUTOVER_TRANSACTION_BUSY`，不接管调用者事务）；`_lock_cutover_scope`（`pg_advisory_xact_lock`）→ `_next_generation`（同一事务内读 durable generation，`max(本地, durable)+1`）→ import → reconcile → cutover_state 全在**一个顶层事务**；事务退出后再次校验 `transaction_status == IDLE` 才原子写准入记录，记录成功后才重写/删除 marker。CLI `_ensure_schema` 以只读 `rollback` 回到 IDLE。失败清理按阶段区分：提交前失败移除标记（SQLite 恢复可写）；提交后失败**保留**标记（两侧阻断，需 finish/abort）。
- P1 准入 Provider 严格校验：`load_storage_source_admission_record` 仅接受 `sqlite`/`postgresql`，缺失或未知即 `STORAGE_SOURCE_ADMISSION_RECORD_INVALID`；`_refuse_stale_sqlite` 不再对未知 Provider 放行；`cutover_status` 捕获该错误并报告 `INCONSISTENT`（`admission_error` 随附）；合法 SQLite 权限模式与合法 PostgreSQL 准入模式不变。
- P1 revision 证明：新增 `require_revision_token`（revision 为 None 即 `ALGORITHM_HISTORY_REVISION_UNAVAILABLE`）；转换目录引用投影改用该严格形式，扫描前后各取一次，变化或不可用均 → 409 `CATALOG_REFERENCE_CHECK_FAILED`；5000 条上限、键集分页与原匹配逻辑不变。
- 验证（本轮新增定向，未跑全仓）：`tests/integration/test_storage_source_postgres.py` **10 项真实 PostgreSQL**——锁身份一致、admit 等待持锁写者且快照包含其提交、admit 返回时 `IDLE`、第二连接在准入记录发布前已读到 `POSTGRES_ACTIVE` durable 行且 marker 仍在、提交前中断无 durable 行、提交后/记录前中断为 SWITCHING 且两侧阻断（finish 拒绝、abort 恢复、Provider 无准入不可写）、记录后/marker 前中断由 finish 恢复、generation 单调；`test_storage_source_provider.py` 16 项（含 BUSY 事务、未知 Provider、INCONSISTENT、锁重入/互斥）；`test_algorithm_provider_boundary.py` 24 项（含 revision 不可用）；路由守卫 13 项；受影响 storage-owner 与素材查找 37 项。`git diff --check` 干净，`py_compile` 通过；本轮无 SFC 变更。
- 未启用：`STORAGE_SOURCE_PROVIDER` 仍默认 sqlite；未做生产切换、未操作 NAS/OSS/S3。U2 仍为 **CUTOVER_NOT_READY**（需真实部署演练与用户授权）。
- 保护边界：VERSION、AGENTS.md、vendor、四份未跟踪保护文档未改；未连接 4070/A800。

## 80514712 审计整改：CI、U2 准入安全、U1 引用一致性与素材证据（2026-11-26，上一批）

- 起始本地及远端 `805147121db7693c1f736d56b80359673c65ac36`（业务 `271d807a`，文档 `80514712`）。VERSION 42.24.592 未改。状态 `CODE_COMPLETE（本轮缺陷）/ CI_PENDING / U2: PROVIDER_SCHEMA_MIGRATION_IMPLEMENTED + CUTOVER_PROTOCOL_IMPLEMENTED / CUTOVER_NOT_READY（未在任何真实部署启用）/ PRODUCTION_NOT_VERIFIED`。
- CI 四项根因与修复：
  1. `algorithm_postgres_store.py` 中 `PostgresAlgorithmRepository.capabilities()` 被重复定义（历史证据方法旁边的第二个定义遮蔽第一个），Ruff F811。删除旧定义、保留含 `CORE_OPERATIONS + _PORTED_PRESENTATION + HISTORY_EVIDENCE_OPERATIONS` 的单一实现；AST 扫描全仓改动类无重复方法。
  2. `algorithm-postgres-runtime.yml` 的 focused 依赖缺少 `psutil`（转换目录引用投影经 `performance_diagnostics` 间接导入）。补依赖，未跳过测试、未 mock。
  3. `tests/api/test_core_productization_views.py` 仍断言路由数为 2；实际为 `tasks`、`tasks/summary`（起始 SHA 即存在）、`tasks/{task_id}` 三条合法 GET。改为按路径+方法精确断言的三条集合，未删除 summary、未改接口。
  4. ZIP 失败用例 `one ZIP session failure stays visible and the next queued file still uploads`：注入的 503 以"第一个 POST"为目标，但双槽 FIFO 会并发创建前两个文件的会话，"第一个请求"不是稳定身份（失败现象正是 503 落到第二个文件：第二个缺失、第三个存在）。本地单用例连续 5 次通过，CI 失败日志同构；改为按 `file_name===filenames[0]` 注入，未加 timeout、未删断言、未跳过。
- U2 准入安全（新增 `storage_source_cutover.py`，扩展 schema v2）：共享切换锁 `storage_source_switch_lock`（**所有** SQLite 写者——含构造时的默认源引导与 `record_health`——在"准入检查→写入"全程持有；与既有 lifecycle fence 固定顺序 lifecycle→switch；跨线程互斥、同线程可重入）；PostgreSQL `_write` 在同一事务内 `FOR UPDATE` 校验 `w4_storage_source.cutover_state`（admission_id/generation/phase），并在写前拒绝转换标记；`admit_cutover` 在锁内重导当前 SQLite（非操作者旧快照，可用 `expected_source_digest` 拒绝源变化）→ 单事务 import+对账+写 durable cutover_state → 原子写准入记录（`os.replace`，含 source/target/content 摘要、`operation_id`、`previous_admission_id`）→ 移除标记；`finish_cutover` 仅在已发布准入时，校验 durable 行、目标摘要、冻结源摘要后释放标记；`abort_cutover` 仅在未发布准入时移除标记（SQLite 恢复可写，PostgreSQL 因缺本地准入记录仍不可写）；`writer_generation` = max(本地记录, durable 行)+1 单调；损坏标记/标记+记录并存一律 fail-closed。CLI 新增 `finish`/`abort`，`admit` 走上述协议，`status` 输出 `STEADY_SQLITE/STEADY_POSTGRES/SWITCHING/INCONSISTENT`。
- U1 引用一致性（`conversion_catalog_references.py`）：每个项目的分页扫描前后各取一次权威 `revision_token`，不一致抛 `ALGORITHM_HISTORY_CHANGED_DURING_SCAN` 并转 409（detail 带 Provider 错误码），绝不再以"扫描了一部分"为无引用；5000 条上限与原有匹配逻辑不变。
- 素材旧数据补查（`material_repository.py`）：legacy 补查命中 200 行上限时抛 `MaterialEvidenceIncomplete`（`MATERIAL_STORED_NAME_EVIDENCE_INCOMPLETE`），业务文件解析映射为 409 而非 404；低于上限的未命中仍是完整证据（空结果）。索引与有界查询不变，未恢复 `read()`，未做启动全表回填。
- 验证（本地定向，未跑全仓）：`test_algorithm_provider_boundary.py` 23 项（含新增 revision 变化）、`test_material_history_index.py`、`test_training_material_usage.py`、`test_conversion_catalog_crud.py`、`test_core_productization_views.py` 13 项、storage provider 14 项、素材查找 10 项、业务文件 27 项、`tests/integration/test_storage_source_postgres.py` **4 项真实 PostgreSQL**（含准入→双写者阻断→崩溃恢复 finish/abort→单调 generation→源变化拒绝→损坏标记）。ZIP 单用例本地 5 次通过。前端无 SFC 变更，故未重跑编译。
- 已知本地环境差异：`tests/unit/test_algorithm_repository_readiness.py::test_barrier_uses_the_same_switch_lock_as_a_custom_admission` 断言"锁文件在释放后仍存在"，本机 filelock 3.29.3 会在释放时删除锁文件（CI 为 4.3.1，该用例在 80514712 的 CI 中未失败）。本轮未修改该用例，行为合同（同一锁身份）未变。
- 未启用：`STORAGE_SOURCE_PROVIDER` 仍默认 sqlite；未在生产切换、未操作 NAS/OSS/S3、未做真实迁移。U2 = **PROVIDER_SCHEMA_MIGRATION_IMPLEMENTED / CUTOVER_PROTOCOL_IMPLEMENTED，CUTOVER_NOT_READY**（仍需真实部署演练与用户授权）。
- 保护边界：VERSION、AGENTS.md、vendor、四份未跟踪保护文档未改；未连接 4070/A800。

## A/B/C/D 批次：前端安全、U1 兼容、U2 迁移与素材热点（2026-11-26，上一批）

- 起始本地及远端 `99f9ba26895bf657e8a5f60a5c35a6afba39e410`。目录 `D:\lab\p2b2-backend`，分支 `feature/external-algorithm-publishing`，VERSION 42.24.592（未改）。状态 `CODE_COMPLETE（A/B/C/D 首批）/ CI_PENDING / VISUAL_PENDING / UAT_PENDING / SCALE_NOT_VERIFIED / HARDWARE_NOT_VERIFIED / PRODUCTION_NOT_VERIFIED`。**本批仅为授权范围内首批，不代表平台完成。**
- A 前端数据安全（`NegativePoolCategories.vue`、`AlgorithmNegativePool.vue`、`NativeTrainingReport.vue`、`NativeEvaluation.vue`）：未知写入的待核记录改为结构化 `{operation,targetId,targetName,submitted,at}`，存在未核记录时拒绝再次提交，读取错误与写入错误分列（父级 `categoryError` 作为 `readError` 传入），只有“写入之后成功完成的一次读取”才启用“已核对分类列表”，`enabled` 回执按显式值（兼容 SQLite 的 1/0）判定而非缺失即启用。报告溯源以 `algorithmId/versionId` 作用域存储、切换即清除、迟到响应按 token+作用域丢弃；版本路由复用已取回的版本详情不重复请求；`?tab=trace` 深链自动触发一次有界读取；样本诊断改为 TP/FP/FN 直达 `?tab=evaluation&view=samples&issue=…`（保留 `back`）。未新增组件/依赖，未改 API。
- B U1 三个旧读取者真正 Provider 化：新增 `platform_core/algorithm_history_evidence.py`（`open_history_repository`、`revision_token`、`iter_history_payloads`），并由 `SqliteAlgorithmStore` 与 `PostgresAlgorithmRepository` 提供等价合同——只读 revision（不初始化目录）、三态存在性探针（`None`=无法证明为空）、按 id 键集分页的 payload（每页 ≤500，总量 ≤5000，超限 `ALGORITHM_HISTORY_EVIDENCE_UNBOUNDED`）。`material_history_index` 的签名改由 Provider 的 `(provider, revision)` 组成；`training_material_usage._empty_project_history` 用 Provider 存在性探针且失败即“不新鲜”；`conversion_catalog_references` 用 Provider 分页读取并把 `AlgorithmRepositoryError` 纳入原 409 `CATALOG_REFERENCE_CHECK_FAILED`（此前 `AlgorithmSqliteAttachRefused` 会逃逸为 500）。`HISTORY_EVIDENCE_OPERATIONS` 已纳入 `_KNOWN_READ_OPERATIONS`、`capabilities()` 与切换准入记录的 capabilities 列表。旧 `require_authoritative_sqlite` 守卫保留。
- C U2 存储源元数据实际迁移：新增 `storage_source_postgres_schema.py`（`w4_storage_source`，v1；`(scope,id)` 主键、名称唯一、`WHERE is_default` 部分唯一索引、revision≥1 约束）、`storage_source_postgres_store.py`（`list/get/default/create/update/set_default/record_health/migration_status` 与 SQLite 同合同；scope 级 advisory 事务锁；`default_local` 幂等引导；`A→B→A` 仍 bump `runtime_revision`，仅改名不 bump；健康消息走 `redact_storage_error`；唯一冲突翻译为 `StorageSourceConflictError`（ValueError 子类，API 维持 409））、`storage_source_migration.py`（确定性导出、幂等导入、逐行更新而非全表写、目标更新代次更新时拒绝回退、对账区分身份差异与健康证据）、`storage_source_migration_cli.py`（status/export/import/report/admit，`admit` 仅在目标完全对账时写准入记录）。`storage/source_repository.py` 新增 Provider 选择、准入记录与 `open_storage_source_repository`；**所有 SQLite 写路径（含构造时的默认源引导）在准入后 fail-closed**，转换标记阻断两侧。`StorageManager` 与 `app.py::storage_source_repository` 已切换到工厂。跨域删除保持阻断（`STORAGE_SOURCE_DELETE_REQUIRES_CROSS_DOMAIN_EVIDENCE`），普通配置读写可用；凭据仍只在 SecretStore。
- D 素材热点首个闭环：`MaterialRepository.find_by_stored_name` + schema 8（新增 `ix_materials_stored_name` 表达式索引，`MATERIAL_READ_SCHEMA_VERSIONS` 增 8，`_REQUIRED_OBJECTS` 纳入该索引）；`app.py::_business_material_by_name` 由“全量 `read()` 后按名过滤”改为有界索引查找（`limit=2`，≥2 仍判定不唯一）。无 `stored_name` 的旧行通过一次有界补查（≤200 行，超出即视为不存在，绝不返回错误行）。本地合成实测：217,000 行时 `read()` 中位 1485.1ms，`find_by_stored_name` 命中 0.9ms／未命中 0.8ms；50,000 行 311.3ms → 2.1ms／0.8ms；查询计划使用 `ix_materials_stored_name`。
- 验证（本地定向，未跑全仓）：`tests/unit/test_algorithm_provider_boundary.py` + `test_material_history_index.py` 24 项；`test_training_material_usage.py` 相关 24 项；`tests/unit/test_conversion_catalog_crud.py` 47 项；`tests/unit/storage/test_source_repository.py`+`test_manager.py` 18 项；`tests/unit/storage/test_storage_source_provider.py` 10 项；`tests/api/test_storage_sources.py`+`test_storage_source_lifecycle.py` 11 项；`tests/integration/test_storage_source_postgres.py` 2 项（**真实 PostgreSQL**，pgserver）；素材仓库/业务文件 45 项；素材 schema 与查找 18 项；治理/交付/NAS 17 项；`vue-tsc --noEmit` 0 错误，四个改动 SFC 均通过 `@vue/compiler-sfc` 模板编译；`git diff --check` 干净。CI 侧新增：`storage-cache-governance.yml` 加 `test_storage_source_provider.py`，`algorithm-sql-store.yml` 的 PG 步骤加 `test_storage_source_postgres.py`（仅新增测试路径，未改触发/并发）。
- 未完成/下一步：U3 联合迁移设计；U5 任务库；训练准备与缓存治理；转换 L0–L5 与实机；任务执行架构；Smart Audit；VLM 参考图；剩余生命周期能力（整算法删除、凭据轮换、发布回退、存储源跨域删除证据）。存储源 Provider 尚未在生产启用（`STORAGE_SOURCE_PROVIDER` 默认 sqlite，未授权切换）。
- 保护边界：VERSION、AGENTS.md、vendor、四份未跟踪保护文档未改；未连接 4070/A800，未改真实数据库，未切换生产 Provider。


## 架构阶段开工：CI 修复与 U1 Provider 边界收口（2026-11-26，当前）

- 起始本地及远端 `bdb705b2ea072a593014d5eb30c4ee86e2417a69`。目录 `D:\lab\p2b2-backend`，分支 `feature/external-algorithm-publishing`，VERSION 42.24.592（未改）。业务候选 `4dafd1f8`、`245be439`，含本记录的最终 HEAD 为其后的文档提交。状态 `CODE_COMPLETE（部分单元）/ CI_PENDING / VISUAL_PENDING / UAT_PENDING / SCALE_NOT_VERIFIED / HARDWARE_NOT_VERIFIED / PRODUCTION_NOT_VERIFIED`。**本阶段仅局部推进，不代表平台开发完成。**
- 开工 CI（`bdb705b2`）：Frontend Runtime Stabilization 失败，`Build opt-in Vue catalog preview` 与三个 `Build standalone Vue app` 同因。根因是 `NegativePoolCategories.vue` 待核验行的 `@click="pendingWrite=''"` 单引号在被脚本化替换时丢失，表达式截断（`Unterminated string constant`），`vue-tsc` 与单文件 SFC 编译检查当时未覆盖该行。已改为具名处理器 `clearPending`，并对其余改动 SFC 全部执行 `@vue/compiler-sfc` 编译检查；本机 `npm run build:app` 复现通过（99 个本地资源校验）。
- U1（算法域）本轮实际收口：审计发现三个读投影仍以 SQL `ATTACH` 直接打开项目 `algorithms.sqlite3`（`material_history_index`、`training_material_usage`、`conversion_catalog_references`），绕过 `open_algorithm_repository` 的 Provider 边界，切换后可能读到过期 SQLite 行。新增 `algorithm_repository.require_authoritative_sqlite()` 与 `AlgorithmSqliteAttachRefused`，复用既有 transition marker、authority barrier 与 admission record 判定，使这些读取在 PostgreSQL 权威下 fail-closed；并以此作为相关项目进入切换的准入前提。回归测试覆盖“无记录 / 已准入 / 已撤销”三种情形，`tests/unit/test_algorithm_provider_boundary.py` 18 项通过。
- 已确认无需重做的能力：`algorithm_cutover` 已含 admission、maintenance freeze/verify/switch/resume、recovery、rollback 评估与 transition/barrier；`algorithm_migration` 已含 v2 快照、内容摘要、自然键、目标侧回执保留与清理行；`open_algorithm_repository` 在 PG 准入下拒绝过期 SQLite 且不回退。本轮未重写这些模块。
- 未开始（本阶段后续单元）：U2 存储源元数据 PostgreSQL Provider/Schema/迁移；U3 素材+正式GT+负样本池联合迁移设计与代码；素材全量读取/写入热点整改；训练准备与缓存治理；转换 L0–L5 合同补齐与算能 BModel 误检根因；任务执行架构与生命周期收口。以上均需独立设计或真实环境，未在本轮冒称完成。
- 验证：受影响 Python 文件 AST 与导入通过；provider 边界专项 18 项通过；三个改动 SFC 编译检查通过；`npm run build:app` 本地通过。未运行全仓 pytest/Playwright，未做 20 万素材压力测试。
- 保护边界：VERSION、AGENTS.md、vendor、四份未跟踪保护文档与用户文件未改；未连接 4070/A800，未切换生产数据库，未改远端。

## 训练报告工作台与状态计数口径（2026-11-26，上一批）

- 起始本地及远端 `bacf4f10e384baee341f33f77436f70670d54e24`。目录 `D:\lab\p2b2-backend`，分支 `feature/external-algorithm-publishing`，VERSION 42.24.592。业务候选 `add2bf9e`、`60f31ea8`，含本记录的最终 HEAD 为其后的文档提交。状态 `CODE_COMPLETE（部分单元）/ CI_PENDING / VISUAL_PENDING / UAT_PENDING / SCALE_NOT_VERIFIED / PRODUCTION_NOT_VERIFIED`。
- 负样本分类：父级共享来源保留；新增写入排队刷新（读取进行中不再丢弃刷新）、创建/编辑核验真实 ID 与请求字段、未知结果保留待核记录并回读不重试、读取失败与上次成功列表分别提示；项目级成员分类仍走公共池 v2 合同，算法级不新增分类关系。
- 训练报告：`NativeTrainingReport` 扩为五个分区——训练概况（原概况内容保留）、训练过程（原曲线/分页）、独立评测（原 NativeEvaluation）、**样本诊断**（已记录失败/警告/质量门禁 + 指向真实 FP/FN 与困难样本入口，明确“无 Test 评测则无 Test 侧证据”、正式 Test 不被困难样本回流）、**训练溯源**（打开时一次有界版本详情读取，父/基础版本按 ID 直达其报告，冻结数据/评测基准/转换/交付深链；未记录时显示未记录，不按名称推断）。Tab 仍走 `?tab=`，返回与深链合同未变。
- 状态计数口径：`tasks/summary` 现分列训练任务与准备任务（`counts`/`total` 与 `prepare_counts`/`prepare_total`），总览与质量中心文案改为“近 7 天训练任务 N 条（另有准备任务 M 条，不计入训练次数）”并说明只统计仍在任务表中、created_at 在窗口内的记录，已删除任务不计入；不冒充历史趋势。
- 未完成：质量中心异常样本联动与检查结果详情、Smart Audit 专项；P2 母模型安装/取消/发现登记、训练批量暂停/恢复/停止、算法卡片可信最佳评测摘要。
- 验证：`vue-tsc --noEmit` 0 错误；`NativeTrainingReport.vue` `@vue/compiler-sfc` 模板编译通过；`tests/api/test_training_job_visibility.py` 12 项通过（含 summary 路由）。未运行全仓 pytest/Playwright，未重复构建。
- 视觉 `VISUAL_PENDING`；四份保护文档、AGENTS.md、VERSION、vendor 与用户文件未改；无生产环境操作。下一轮先按最终 SHA 核对 CI，再做质量中心联动与 P2 批量/安装能力。

## 分类来源、血缘与有界统计（2026-11-26，上一批）

- 起始本地及远端 `7e702bc526d4ba8f126fac71d5d8381e53ac3637`。目录 `D:\lab\p2b2-backend`，分支 `feature/external-algorithm-publishing`，VERSION 42.24.592。业务候选 `4195fe7b`、`4c2c2bf1`、`4270683e`，含本记录的最终 HEAD 为其后的文档提交。状态 `CODE_COMPLETE（部分单元）/ CI_PENDING / VISUAL_PENDING / UAT_PENDING / SCALE_NOT_VERIFIED / PRODUCTION_NOT_VERIFIED`。
- 负样本分类：`NegativePoolCategories` 原来写入时复用 loading 标志，自身 reload 被短路导致不刷新；现拆分为 saving/loading，写成功后实际刷新。分类列表上移到工作台父级（`AlgorithmNegativePool.vue`）单一来源，管理面板与成员筛选共用，改名/启停后筛选器同步；独立 legacy 挂载仍保留有界回退。写入区分明确拒绝（400/404/409/422）与未知：未知时回读分类状态、不自动重试；名称唯一性仍由服务端判定。分类删除保留原引用保护未暴露。
- 成员分类调整证据：`negative_pool.members` 对带 `algorithm_id` 的算法级成员操作显式拒绝 `categories/categories_only`（仅项目级 `negative_pool.members.v2` 允许 action=set + categories_only），因此算法级页不提供该操作；项目公共池 `PublicNegativePool.vue` 已有 `categories/assign` 成员分类设置，200 张上限与正式 GT/训练资格分离合同未变。
- 算法血缘：版本详情按真实 `base_version_id`/`parent_version_id` 在展开时最多两次有界读取解析名称，解析失败保留“未在当前页或未提供”，不按名称推断；详情新增训练报告、独立评测、转换记录、交付记录四个深链，各自沿用原路由与 Owner。
- 有界统计：`TaskRepository.summary()` 对单项目、`created_at` 窗口内的训练/训练准备任务做一次 GROUP BY，经 `GET /api/v62/projects/{p}/tasks/summary?days=1..30` 暴露；总览与质量中心展示近 7 天真实状态计数并标注范围，不扫描历史报告或全量任务。
- 未完成：训练报告深层分析的新增分区（现有概况/训练过程/独立评测/FP-FN 诊断已具备，本轮未扩展）；质量中心异常样本联动与 Smart Audit 仍独立；P2 母模型安装/取消/登记、训练批量暂停/恢复/停止、算法卡片可信最佳评测摘要未实施（仅 batch-delete 有批量端点；最佳评测需同基准同协议+独立性证据的有界方案）。
- 验证：`vue-tsc --noEmit` 0 错误；`Algorithms.vue`、`ModelVersionDetails.vue` `@vue/compiler-sfc` 模板编译通过；`tests/api/test_training_job_visibility.py` 12 项通过（含新路由后 OpenAPI 守卫）。未运行全仓 pytest/Playwright，未重复构建。
- 视觉 `VISUAL_PENDING`；四份保护文档、AGENTS.md、VERSION、vendor 与用户文件未改；无生产环境操作。下一轮先按最终 SHA 核对 CI，再推进训练报告分区、质量中心联动与 P2 批量生命周期。

## CI 精准修复与负样本分类、血缘落地（2026-11-26，上一批）

- 起始本地及远端 `dd9b93dded153a364db1ac58102100842b9b9c33`。目录 `D:\lab\p2b2-backend`，分支 `feature/external-algorithm-publishing`，VERSION 42.24.592。业务候选 `92359c91`、`fae64321`、`0e1f732b`，含本记录的最终 HEAD 为其后的文档提交。状态 `CODE_COMPLETE（部分单元）/ CI_PENDING / VISUAL_PENDING / UAT_PENDING / SCALE_NOT_VERIFIED / PRODUCTION_NOT_VERIFIED`。
- StorageRescan 编译失败根因：上一轮插入的返回素材库链接含字面反引号且插在 `v-if`/`v-else-if` 之间，破坏相邻结构。已恢复原链，链接改为链结束后的独立 `v-if="collected"`，仅在 `SUCCEEDED/PARTIAL_SUCCESS` 且实际应用了图片或标注（`applied`/`annotation_applied` > 0）时显示；失败与取消不再表达为导入成功。用 `@vue/compiler-sfc` 对受影响 SFC 做最小编译检查通过。
- 批量删除收口：恢复双向互斥（批量写前检查单任务生命周期/停止/恢复是否进行中）；单任务删除只与覆盖该任务的待核批量冲突；核对捕获操作者、项目、待核身份，账号或作用域变化后旧响应不写入新作用域；操作者切换清理旧核对结果；结束核验必须有可信逐项结果 + 明确确认 + 持久清除成功，否则保持保护；`writePendingBatch(null)` 失败不再冒充解除。
- 负样本分类：新增 `NegativePoolCategories.vue` 挂载在算法级负样本池页，复用 v61 categories 的 GET/POST/PATCH 完成列表（含引用数量）、新增、改名、启停；分类删除保留原引用保护，未暴露。项目公共池原分类管理与成员分类设置保持，200 条成员写入限制未变。
- 算法血缘：版本详情新增“版本关联与血缘”，父/基础版本名称由已加载的版本页解析（不在当前页时显示原始 ID 或“未在当前页”），显式声明血缘、冻结快照、独立评测、困难样本与转换/交付为独立证据链并指向版本行入口；服务端未记录血缘时显示“未记录”，不按名称推断父子关系。
- 未完成（含证据）：质量中心与总览的补充分析（本轮未实施）；负样本成员分类调整在算法级页仍走公共池入口、审核为只读投影（v61 无池级审核写入端点）；母模型安装/取消/发现登记、训练批量暂停/恢复/停止、算法卡片最佳评测投影仍待专项（仅 batch-delete 存在批量端点）。
- 验证：`vue-tsc --noEmit` 0 错误；三个改动 SFC 的 `@vue/compiler-sfc` 模板编译通过；改动 Python 文件未涉及（本轮无后端改动）。未运行全仓 pytest/Playwright，未重复构建。
- 视觉 `VISUAL_PENDING`；四份保护文档、AGENTS.md、VERSION、vendor 与用户文件未改；无生产环境操作。下一轮先按最终 SHA 核对 CI，再推进质量中心/总览与安装、批量生命周期专项。

## 回执合同整改与普通业务原生化（2026-11-26，上一批）

- 起始本地及远端 `c781334607e6533e05d6d2cc267a7636f3c76e26`。目录 `D:\lab\p2b2-backend`，分支 `feature/external-algorithm-publishing`，VERSION 42.24.592。业务候选 `3bda1731`、`30beb6ca`，含本记录的最终 HEAD 为其后的文档提交。状态 `CODE_COMPLETE（部分单元）/ CI_PENDING / VISUAL_PENDING / UAT_PENDING / SCALE_NOT_VERIFIED / PRODUCTION_NOT_VERIFIED`。
- 批量删除回执：不再过滤非法 ID；四类集合各自唯一、两两互斥、并集等于原提交集合、`audit_retained_ids ⊆ deleted_ids`、数量与明细一致，任一异常进入“结果待核验”。只读核对逐项校验 job_id、状态枚举、唯一性、完整范围与汇总一致，不再凭 `counts.deleted` 解锁。待核记录在提交前写入，写入失败即拒绝提交；记录绑定已确认操作者与项目，异步回执只更新本作用域；核验后可显式“结束本次核验”，保留未确认明细且不宣称全部删除成功，不自动重试。仅 `batch-delete` 的 400/404/422 视为明确未执行；恢复校验等写操作按记录归属互斥，未知批量删除不再永久阻塞整个工作台。
- 训练环境合同：节点清单改读真实 `items`；母模型状态使用真实枚举（UNVERIFIED/CHECKING/VERIFIED/INVALID/INCOMPATIBLE/SANDBOX_UNAVAILABLE/FAILED/INTERRUPTED）；校验按 `accepted/asset_id/validation_status` 验证，未知时读取原资产而不重复提交；上传按 `asset_id/sha256/reused/validation_status` 呈现，官方固定摘要可直接校验通过，其余仍须校验；安装任务接入 `next_cursor` 有界分页并展示同代回执；不展示服务器物理路径。
- 负样本分类：确认 `/api/v61/projects/{p}/negative-pool/categories`（GET/POST/PATCH）与 `/categories/assign` 已存在，算法级负样本池的分类筛选改为按名称选择并显示引用数量与停用状态，不再输入裸 ID。项目公共池原有分类管理保持。未开放分类删除。
- 存储：核对 `StorageRescan` 已覆盖扫描创建（images/YOLO/COCO/VOC 标注确认）、执行资源预检、任务进度、计数、确认应用、取消与未知处理；本轮补充“返回素材库查看归集结果”。未新建导入引擎。
- 算法卡片：SQLite 与 PostgreSQL 的算法库查询新增有界 `latest_created_version`（`created_at DESC, sort_index, id` 与版本分页一致），卡片展示“最新创建版本”，不逐卡读取 v49。
- 证据：标签快捷预设原能力不存在（旧前端仅有颜色鲁棒性与节点预设，后端 `presets` 属 CSC/鲁棒性），未虚构；批量暂停/恢复/停止无批量 API（仅 batch-delete），未用浏览器循环；算法血缘深层只读、总览历史趋势、最佳评测投影仍待后续专项。
- 验证：`vue-tsc --noEmit` 0 错误；改动 Python 文件 AST 通过；定向 pytest 4 项通过（算法库投影 3 项 + 既有版本分页断言）。未运行全仓 pytest/Playwright，未重复构建。
- 视觉 `VISUAL_PENDING`；四份保护文档、AGENTS.md、VERSION、vendor 与用户文件未改；无生产环境操作。下一轮先按最终 SHA 核对 CI，再做血缘深层只读、总览趋势与批量生命周期（需先证明批量服务端合同）。

## 训练批量删除安全收口与训练环境原生化（2026-11-26，上一批）

- 起始本地及远端 `645fdd6725c06420b69b779b7713c0d8d2181801`（业务代码 `1247dd01`）。目录 `D:\lab\p2b2-backend`，分支 `feature/external-algorithm-publishing`，VERSION 42.24.592。本轮业务代码候选见 `c9f9cd73`、`e6a58ef5`、`b5c0d063`，含本记录的最终 HEAD 为其后的文档提交。状态 `CODE_COMPLETE（部分业务单元）/ CI_PENDING / VISUAL_PENDING / UAT_PENDING / SCALE_NOT_VERIFIED / PRODUCTION_NOT_VERIFIED`。
- 开工 CI（`645fdd67`）：GPT 核验 30 成功、0 失败、1 运行中；未重复整改历史已通过项。
- 批量删除：前端按所选集合校验回执（`requested`、`deleted/skipped/missing/failed` 与 id 集合、类别互斥、`audit_retained_ids ⊆ deleted_ids`），按“记录删除 / 按原证据保留 / 跳过执行中 / 未找到 / 失败”分列，不再承诺全部产物保留。提交前写入待核验记录（项目、操作者、任务 ID），4xx 明确拒绝即清除，网络/5xx/未知保留；新增只读 `GET /api/v48/projects/{p}/jobs/deletion-status?job_ids=`（≤200，不删除不重试）用于核对，全部 `deleted` 才确认，其余保留未知并允许人工重试。批量与单项生命周期写操作互斥，选择只含 `TRAINING` 终态记录（准备任务不入批）。浏览器 abort 不代表服务端撤销。
- 评测收尾：`compare_evaluations` 复用共享身份投影且历史独立性规则不变，原因码由断言锁定；严格排名要求 `verified_independent`；单个合格版本显示“唯一合格版本，未进行多版本比较”；v49 最新创建改为与版本分页 Owner 相同的 `created_at DESC, sort_index, id` 口径。
- 节点：中央持久任务与 Agent 上报任务分别计数，不再合并为精确执行总数；GPU 使用、中央预留与调度资格仍分开。
- 训练环境原生化：新增 `TrainingEnvironments.vue`（路由 `/projects/:projectId/nodes/environments`，节点页入口，菜单未改）。训练解释器探测只在点击“读取训练环境”时执行；母模型资产列表含身份/大小/来源/校验状态/SHA256，支持既有安全校验与显式 `.pt` 上传登记；节点已发现权重与安装任务只读展示，均标注“未校验/不代表可训练”。
- 未完成（含证据）：标签快捷预设与负样本分类/审核无对应 HTTP API（`negative_pool.py` 有分类能力但仅 v61 列表/回执端点暴露）；训练批量暂停/恢复/停止无批量服务端 API（仅 `batch-delete`），按纪律未用浏览器逐任务循环；存储扫描导入创建、算法血缘深层只读、总览历史趋势、算法卡片最新/最佳投影未实施。
- 验证：`vue-tsc --noEmit` 0 错误；改动 Python 文件 AST 通过；定向 pytest 6 项通过（批量删除与只读核对、保留证据、严格排名与历史原因码、既有比较）。未运行全仓 pytest/Playwright，未重复构建。
- 视觉 `VISUAL_PENDING`；四份保护文档、AGENTS.md、VERSION、vendor 与用户未跟踪文件未改；无生产环境操作。下一轮先按最终 SHA 核对 CI，再推进存储扫描导入与负样本分类（需先补最小只读/写入端点）及算法卡片投影。

## 评测语义收尾、工作台专业化与批量原生（2026-11-26，上一批）

- 起始本地及远端 `e976a646e5455874d09e4d04036fa05fb96a6c86`（业务代码 `2f8ff419`）。目录 `D:\lab\p2b2-backend`（上一节写作 `D:\p2b2-backend` 系笔误，实际 Git Root、origin 与分支均未变）。分支 `feature/external-algorithm-publishing`，VERSION 42.24.592。本轮业务代码候选见 `0bfa4c5b`、`7eaa841f`、`33c6e91d`、`1247dd01`，含本记录的最终 HEAD 为其后的文档提交。状态 `CODE_COMPLETE / CI_PENDING / VISUAL_PENDING / UAT_PENDING / SCALE_NOT_VERIFIED / PRODUCTION_NOT_VERIFIED`。
- 开工 CI（`e976a646`）：GPT 核验 16 成功、0 失败、9 运行中（Algorithm SQL Store、Online Feedback Runtime push 已成功）。未重复整改历史 Schema 7、AI 单图审核与训练报告问题。
- A 版本身份与可比性：`training_evaluation.evaluation_benchmark_identity` 统一投影五项基准摘要与 `bundle_verified` 输入绑定；`evaluation_strict_rank_evidence` 追加“verified_independent 历史独立性 + 协议 + 类别身份不歧义”才给排名 key，并把协议并入 key；`compare_evaluations` 复用同一身份投影但保留原历史独立性规则（旧比较行为不变）。v49 报告改为调用该共享函数，不再自持一份规则。算法库与算法报告的“当前/最新创建”改为两个独立条件，可同时显示。最新创建版本身份改由版本分页 Owner（SQLite `asset_versions` 与 PostgreSQL Provider）以单行有界查询返回 `latest_created_version`，翻页不再触发完整报告读取。
- B 语义整改：节点任务统计按 `task_id` 去重中央持久任务与 Agent 上报，无身份时分别计数，不推断可调度；视频切帧概览改为互斥业务分类（取消请求计入“正在停止”而非失败/已停止）；标签概览区分未读取与真实 0。
- C 工作台：AI 创建第一步显示实际已选、冻结引用、手动排除与当前页/筛选总数；清洗工作台新增互斥任务概览、状态标签、选中任务待处理数量、返回素材库入口并令牌化面板样式。
- D 转换：创建与详情改用工作区令牌（去除蓝色/石板色与 12px 卡片），详情明确“转换结果 → 结构验证 → 张量与检测框一致性 → 板端验证 → 交付准入”证据分层。
- E 原生补齐：训练任务墙新增基于既有 v48 `/jobs/batch-delete` 的批量删除（≤200 条、服务端跳过执行中、保留算法版本与产物、回执分列删除/跳过/未找到/失败），选择项沿用原资格投影。
- 未完成：算法卡片列表的“最新创建/最佳评测”有界投影（需在 SQLite 与 PostgreSQL 两个 Owner 同步增加相关子查询）；标签快捷预设（后端无该 API，需先产品确认，未新建）；节点训练环境/母模型/诊断的完整原生入口；有界历史趋势。AiCreate/NativeCleaning 未重建任何引擎，参考图多图入模仍属独立专项。
- 验证：`vue-tsc --noEmit` 0 错误；四个改动 Python 文件 AST 通过；定向 pytest 4 项通过（新增严格排名回归、两个既有比较回归、版本分页投影断言）。未运行全仓 pytest/Playwright，未重复构建。
- 视觉 `VISUAL_PENDING`。四份保护文档、AGENTS.md、VERSION、vendor 与用户未跟踪文件未改；无生产环境操作。下一轮先按最终 SHA 核对 CI，再做算法卡片投影与节点环境原生入口。

## 算法版本身份与评测可比性收口（2026-11-26，上一批）

- 起始本地及远端 `38c0ea534c6fc397416cdc7e1b70b0f7e97a6228`（GPT 独立核验 23/23 workflow 成功：PR 22/22、push 1/1，Frontend Runtime Stabilization run 45774436074 全 6 Job 成功，P1Z Job 139757446845 成功）。目录 `D:\lab\p2b2-backend`，分支 `feature/external-algorithm-publishing`，VERSION 42.24.592。本轮业务代码候选见提交 `Algorithms`/`AlgorithmReport`/`training_evaluation_service` 的提交；含本记录的最终 HEAD 为其后的文档提交。状态 `CODE_COMPLETE / CI_PENDING / VISUAL_PENDING / UAT_PENDING / SCALE_NOT_VERIFIED / PRODUCTION_NOT_VERIFIED`。
- 算法报告可比性：`TrainingEvaluationService._v49_evaluation_comparability` 复用 `compare_evaluations` 的严格口径（五项 benchmark_scope 摘要 + `bundle_verified` 绑定 + 历史独立性 + `evaluation_protocol_id`）生成同口径 key，无法证明时返回原因码；v49 轻量报告的 `version_quality` 行新增 `evaluation_id/benchmark_scope_id/evaluation_protocol_id/comparability_key/comparability_reason`，仍是同一 40 版本有界窗口，无新增扫描。
- `AlgorithmReport.vue`：移除跨全部近期版本的单一 `highestTest`，改为按同口径 key 分组、组内取最高并在界面标注“基准 + 协议 + 该口径版本数”；不可比的成功 Test 按原因计数提示；明确窗口“仅最近 N/M 个版本，不是全历史最佳”；版本表新增“可比性”列。不新建最佳版本权威，不跨基准排名，不填 0。
- `Algorithms.vue`：删除“分页第一条即最新创建”的错误标记，改为展开时读取现有 v49 轻量报告的 `latest_created_version`（全算法服务端身份），当前版本与最新创建各自独立、可同时成立；读取失败时只提示不显示标签，不影响版本表。
- 未做：算法卡片列表的“最新创建/最佳评测”投影（需在 `AlgorithmSqlStore`/Postgres 两个 Owner 增加有界相关子查询，属下一轮，避免 N+1 与跨基准排名）；AiCreate/NativeCleaning 的页面级专项优化本轮未实施，既有三步表单、冻结选材、试跑、范围预检、后台执行、停止/重试、逐图处理与确认链路未改。
- 静态检查：`vue-tsc --noEmit` 0 错误；Python AST 通过；新增可比性投影用脚本逐项验证（有效→key、缺协议/缺绑定/历史独立性未验/缺基准证据/评测未成功→对应原因码、key 稳定、协议变化改变 key）。未运行全仓 pytest/Playwright，运行期交给 CI。
- 视觉 `VISUAL_PENDING`（本机无 GitHub 令牌，制品 15096021961、15095377753、15095019996、15096530190、15095119973 未下载）。四份保护文档、AGENTS.md、VERSION、vendor 与用户未跟踪文件未改；无生产环境操作。下一轮先按最终 SHA 核对 CI，再做算法卡片有界投影与 AiCreate/NativeCleaning 工作台优化。

## 资源与交付工作台产品化及审核状态定位（2026-11-26，上一批）

- 起始本地及远端 `8b98878b0c0ca52f6cccb88464656534610708fd`，工作区仅有四份未跟踪保护文档。目录 `D:\lab\p2b2-backend`，分支 `feature/external-algorithm-publishing`，VERSION 42.24.592。代码候选见本记录提交前的 `git rev-parse HEAD`，验收以含本记录的远端最终 HEAD 为准。状态 `CODE_COMPLETE / CI_PENDING / VISUAL_PENDING / UAT_PENDING / SCALE_NOT_VERIFIED / PRODUCTION_NOT_VERIFIED`。
- 开工 CI（`8b98878b`）：Frontend Runtime Stabilization run 45770839855 唯一失败为 P1Z isolated real-entry acceptance Job 139745204550 的 “Native AI single-image review against the real API”，其余 Job（frontend、browser-navigation 1/2/3）成功；Material Annotation Atomicity 在 `d3075b56` 已成功。
- 审核状态定位根因：`tests/browser/native-ai-review-decision.spec.mjs` 用 `inspector.getByRole('heading',{level:4})` 读取审核状态，而上一轮 UI 已把图片名放入 h4、状态移入 `.review-inspector-state`。修复给状态元素加 `role="status" aria-label="审核状态"`（真实业务语义、可访问、稳定），测试改用 `inspector.getByRole('status',{name:'审核状态'})`，并一次性替换该文件全部 6 处状态断言，保留原请求 ID、单图范围、刷新恢复、未知结果、原回执、候选隔离、GT 不提前写入、请求次数与防重复提交断言。未恢复旧标题结构，未改审核状态机。
- 局部问题：`TaskStatusTag` 的 `PARTIAL_SUCCESS` 改为 warning 语义；训练任务耗时改为只依据服务端 `started_at/finished_at/status`：终态有结束时间为“终态 X”，运行中为“自然 X”（标注含等待与暂停、非有效训练时长），排队为“尚未开始”，终态缺结束时间显示“缺少结束时间”而不再用 `Date.now()` 推算；抽屉附口径说明，无新增轮询。算法版本面板新增“最新创建”标签（服务端按创建时间倒序）与“最佳评测版本不在列表内跨基准比较”的说明，未新增后端投影，未跨基准排名。
- 六页产品化：算力与节点新增机群概览（节点/在线/心跳超 5 分钟/已上报 GPU/CUDA 可用/执行中）与节点卡摘要（心跳时长、CUDA、GPU 占用、Worker、执行中），明确“在线与心跳不等于可调度”；模型转换环境新增检测汇总、厂商/检测状态筛选、卡片“环境与工具链/检测证据”分组及“检测通过→转换成功→数值一致→硬件验证→交付资格”证据层级；存储管理新增存储源概览、健康状态标签、逻辑占用/清理任务分组与“逻辑量不等于物理释放”说明；平台对接新增对接状态条、连接配置与业务执行分组、同步结果四态标签与“未知结果先核对原任务”说明，并把 API 路径从标题移入高级说明；畅联云数据新增当前浏览层级与权重本地筛选（仍为 int64 字符串身份、分层读取）；AI 辅助配置新增模型概览与验证状态标签。
- 其余页面：标签管理新增标签概览（有效/历史停用/当前筛选/引用统计）并令牌化样式；视频切帧新增本页任务概览、状态语义标签与“切帧成功≠素材正式入库”说明；AI 标注任务状态改用语义标签；AI 审核三栏压缩左侧筛选宽度、扩大右侧检查区（`clamp(320px,29vw,560px)`），状态改为可视标签样式。
- 未做页面级专项优化：自动标注及清洗（AiCreate/NativeCleaning 仅复核未改）、转换创建/详情、算法报告深层归因。算法卡片“最佳评测版本”仍需一处有界列表投影（按评测基准分组），本轮仅按证据边界如实显示，未虚假排名。
- 静态检查：`vue-tsc --noEmit` 通过（0 错误）；`.vue` 已按 `.gitattributes` 保持 LF；`git diff --check` 通过。本轮未运行全仓 pytest、Playwright 或大型构建，运行期交给 CI；P0 为浏览器用例定位修改，需 CI 的 “Native AI single-image review against the real API” 复核。
- 视觉仍为 `VISUAL_PENDING`（本机无 GitHub 令牌，制品 15094506447、15094935118 未下载）。四份保护文档、AGENTS.md、VERSION、vendor 与用户未跟踪文件未改；无生产环境操作。下一轮先按最终 SHA 核对 CI，再推进自动标注创建/清洗与转换创建详情页。

## 核心生产链路工作台与 CI 精准收口（2026-11-26，上一批）

- 起始本地及远端 `b186bc237bb09e1bb890bd79c5dbc0daf07295a3`，与上一轮核验 HEAD 一致，工作区仅有四份未跟踪保护文档。目录 `D:\lab\p2b2-backend`，分支 `feature/external-algorithm-publishing`，VERSION 42.24.592。本轮代码候选见本记录提交前的 `git rev-parse HEAD`；实际验收以含本记录的远端最终 HEAD 为准，状态 `CODE_COMPLETE / CI_PENDING / VISUAL_PENDING / UAT_PENDING / SCALE_NOT_VERIFIED / PRODUCTION_NOT_VERIFIED`。
- 开工 CI 快照（`b186bc23`）：PR 工作流全部成功，push 两条失败。Material Annotation Atomicity run 45765652516 / Job 139725807382 为 215 通过、1 失败、1 跳过；Frontend Runtime Stabilization run 45765652529 / Job 139725895513 为 84 通过、1 失败。
- Schema 7 根因（本轮定位）：`platform_core/__init__.py` 导入 `material_repository_batch`，其 `_install_repository_initialization_cache` 把 `MaterialRepository.__init__` 换成进程级就绪缓存。测试先在 193 行成功构造同一项目，随后删表再构造时命中 `_MATERIAL_INIT_READY` 快路径，`_initialize` 与注入的 `_SCHEMA` 从未执行，故未抛异常。诊断脚本确认 `cached: True`、`_read_schema_version_fast() is None`、构造不抛错。生产实现无缺陷：缓存按模块注释仅保证进程内首次构造权威，进程重启即重新校验；同文件其它用例已用 `_MATERIAL_INIT_READY.discard(...)` 模拟新进程。修复只在夹具丢弃该路径的缓存并注释原因，保留 DDL 回滚、旧素材与修订号、原图 SHA256、回执补建及再次打开幂等断言。单项 pytest 通过（1 passed）。
- 训练报告旧入口断言（本轮定位）：`23e1797c` 已把第一处 `/继续训练.*LEGACY_BRIDGE/` 换成原生入口，第二处（第 96 行，`back=` 场景）漏改。源码核对：继续训练已由 `TrainingIteration.openTraining` + `readTrainingSource` 校验动作身份、评测身份、模型摘要与固定任务 ID，并带 `algorithm/source_version/evaluation/action/supplement` 进入 `TrainingCreate`，后者再次读取来源并保留固定 Test 基准；原高级评测桥仍携带 `return_to`。用例改为断言原生“困难样本与继续训练”入口存在，并沿用原高级评测桥的 `return_to` 等于来源，保留返回来源、身份不一致与版本对比断言。
- 核心生产链路 UI：全局样式把历史算法库硬编码灰阶（`#ddd/#eee/#333/#777/#888`）与 10px 圆角改为 `--workspace-*` 令牌、8px 圆角及 4/8/12/16 间距。算法库卡片明确“当前版本 mAP50”口径并新增基准不可比提示，卡片主操作改为 `primary`，版本行原流程链接降级为次级样式。素材库把 11 个并列按钮拆为常用动作组与次级链接组，保留全部入口与名称。训练任务新增算法/版本、运行设备、已运行与失败原因，状态改用共享语义标签。总览新增有界“待处理失败任务”（`status=FAILED`、limit 5）并说明不代表全量。质量中心明确本页检查范围与结果张数，训练与评测页签改用共享状态标签。
- 新增公共组件 `frontend/src/components/TaskStatusTag.vue`，统一总览、质量中心与训练任务的状态用词和语义色（仅成功/警告/失败着色），未引入第二套主题或状态机。
- 仅继承公共主题而未做页面级专项优化的菜单：算力与节点、模型转换环境、AI 辅助配置、存储管理、平台对接、畅联云数据、标签管理、视频切帧、自动标注及清洗。本轮未改其业务代码。
- 静态检查：`vue-tsc --noEmit` 仅报本机缺少 `@noble/hashes/sha2.js`（package.json 已声明 2.0.1，属本机依赖缺失，非本轮改动）；`git diff --check` 通过。补齐本机前端依赖后 `npm run build:app` 构建成功（95 个本地资源校验通过），并定向运行受影响的 6 个 Vue 用例（`app-shell`、`training-tasks-native`、`native-materials`、`native-material-datasets`、`native-ai-create`、`native-training-report`）共 16 项全部通过。未运行全仓 pytest 或其他 Playwright 集合。
- 本机无法下载 CI 制品（无 GitHub 令牌），截图未核对，视觉保持 `VISUAL_PENDING`。四份保护文档、AGENTS.md、VERSION、vendor 与用户未跟踪文件均未改动；未进行任何生产环境操作。下一轮先按最终 SHA 单次查询 CI，确认两条失败是否关闭，再继续资源与交付页面（算力与节点、存储、平台对接、转换环境、畅联云数据）的专项优化。

## Schema 7 与审核入库定向收口（2026-11-26，上一批）

- 起始本地及远端 `041f91d714d3eb104fce0e045b22cca177082ee6`。代码候选 `cc59bc0c272cf94fa547dc9349ae3f5e8598e0b0`。工作目录、分支及 VERSION 沿用下节记录。验收以含本记录的远端最终 HEAD 为准。
- 基线最后一次定向快照为 28 成功、1 失败、2 运行，当前仅已确认 Material Annotation Atomicity Job 139722844359 的 Schema 7 补建用例未触发预期异常。夹具显式提交删表，用独立连接校验 DDL 缺失、Schema 7 和快路径拒绝，并在初始化函数实际使用的模块中注入特定错误。覆盖 DDL 回滚、旧素材和修订、原图摘要、回执补建与再次打开。Schema 5 夹具与生产迁移原样保留。
- 入库弹窗用当前标签与数字分别验证 29、1 和其他既有范围。运行和结束后的弹窗只显示适用动作。原排除、请求编号、执行去重与 GT 断言保留。未修改业务执行。
- Python AST、JS 语法、Vue SFC 及 Git 差异检查通过。运行期仍由 CI 验证。继续保留 `CI_PENDING / VISUAL_PENDING`，按最终 SHA 单次查询。

## 全平台视觉收口与基线 CI 修复（2026-11-26，上一批）

- 畅联云使用 FastAPI 模块化单体、SQLite 与独立 Vue 应用。目录 `D:\lab\p2b2-backend`，分支 `feature/external-algorithm-publishing`。起始 `1893e2ee93108d62341be8cbdef4c6b63bc55771`，代码候选 `8ba383fa8691dac3243d830b7dfdaa0531796fe7`。实际验收以含本记录的远端最终 HEAD 为准，状态 `CI_PENDING / VISUAL_PENDING / PRODUCTION_NOT_VERIFIED`。
- 起始 CI 最终 43 成功、7 失败。修复提交 `23e1797c2b2db41918a2f3a9636df3983562efaf`。素材 Schema 5/7 DDL、数据升级及版本号同事务，保留全库旧数据比较、注入中断和备份恢复断言，成功后额外验证新回执表。板端未领取恢复改读真实任务租约到期字段及进程身份。相关 Jobs 139706970567、139706994573、139706995054、139706971949、139706970779。训练创建 Job 139706970987 的测试生存期内预取真实算法目录，评测 Job 139708321093 验证当前入口和原评测身份。该 Job 的数据集选择改由键盘打开原控件，原写入及回执断言保留。
- 共用主题、侧栏和项目页头、Element Plus 控件、表单、表格与弹窗使用 [前端设计规范](../FRONTEND_DESIGN_SYSTEM.md)。AI 审核三栏、素材图库、算法卡片、人工标注、训练表单与报告已做定向视觉调整。入库进度仅以已核验结果显示。图像预览按原比例显示，编辑器、GT、选择冻结和任务权威沿用。
- 本轮视觉优先，业务覆盖维持 [14 菜单矩阵](VUE_M0_FUNCTION_API_MATRIX_20261118.md) 的 2 完整、12 部分。未扩展可选功能。继续暂缓算法/资源生命周期、凭据轮换与撤销、已领取硬件及转换恢复、PostgreSQL、Smart Audit 规模重构、参考图推理及真实部署。
- 本机 Vue 类型、Vue SFC/CSS/JS/TS、Python AST 与 Git 差异检查通过。运行期留给现有 CI。截图采集复用审核、素材、算法、人工标注和训练用例，当前 SHA 尚未人工确认渲染结果。下一轮先核对实际 CI 与三档桌面截图。默认入口、VERSION 42.24.592、AGENTS、四份保护文档及 vendor 已保留。

## 大规模素材治理、后台消歧与原任务回执（2026-11-26，上一批）

- 畅联云算法训练平台采用 FastAPI 模块化单体、SQLite 权威及独立 Vue `/app/`。工作目录 `D:\lab\p2b2-backend`，分支 `feature/external-algorithm-publishing`。起始本地及远端 `c942abc864923504b6083a692b8d5ebfcd2fec77`。代码候选 `75e41e0d3fea764ca16ba55ab370ddf1746dda6c`，含交接记录的最终 HEAD 为其后的文档提交，实际 PR 和 push 工作流以远端最终 HEAD 的一次性快照为准。验收状态 `CI_PENDING / UAT_PENDING / PRODUCTION_NOT_VERIFIED`。
- 基线最终 PR 21 成功 / 1 失败，push 26 成功 / 2 失败。AI Annotation Recovery 的 push run 45755428664、Job 139692828963 为 213 通过 / 1 失败。OpenAPI 守卫补入已有的可选 `confirmed_drafts`、50,000 条上限、项模型及非必填证据，保留原断言，提交 `530e7e1498de62538e47a050683cc8e31a54b5a8`。Frontend Runtime Stabilization 的 push run 45755428783、Job 139694443335 在 Node 合同阶段为 1,838 通过 / 7 失败，测试用 data URI 无法解析新增的训练迭代相对导入。测试装载器改用真实模块及原请求替身，提交 `82858af5920bccfec7928b607a9b47296a15bd28`。
- A `76a348572e09ac94fc5776e18d88b7f8ffb42d72`。数据集保留单归属，移出专用数据集回到默认归属。用途仍为原未分配、训练、验证、评测。两项共用 v62 MaterialBatch、现有数据集锁与 MaterialRepository，支持显式跨页和筛选全选后有界排除。服务端按操作者及请求冻结范围、目标修订及素材证据。每批最多 500 张，素材字段变更与回执同库事务，Worker 续跑从原回执对账。Vue 停用旧逐图 PATCH 和同步用途入口，提供预检、刷新回执、取消、续跑及结果分页，局部刷新当前素材页。已冻结训练快照保持原 Owner。
- B `c6b54871b5688662e2d39c249035660addf5a8c3`，Windows 对照用例补充 `d62780620582a349c3811a4abb000d4f3c6979e9`。v60 单独创建后台预检和草稿保存两项现有 MaterialBatch Worker 任务，使用原审核快照、排除、CandidateStore、草稿 CAS、同操作者和源 SHA。保留旧 IoU/链式冲突/置信策略，并用原 JS 作 CI 对照。浏览器只读汇总、样例和任务身份。人工策略保存后，服务端读取成功回执并复核当前资格，交原 C2-B 预检和正式提交。自动草稿须人工复核。正式人工标注已经在 Vue 由现有 Annotorious 和 GT API 实现，视觉及真实规模仍待验。
- C1 `f2730be96c92c61e6db6765e0f570b3b2b5fda42`。困难样本使用有界素材游标和任务历史，排除冻结 Test ID 及相同 SHA，训练提交检查当前评测及决策，中央准备独立复核补数 Test 范围。C2 `55e6058032262ecd41fff25748d9215994c9ae19`。正式 Vue 素材入口复用算法级负池组件与原 v1 操作回执，公共 v2 支持跨页明确选择。原单操作 200 张上限和服务端训练资格保留。标签预设、重复冲突/Smart Audit 证据复核、深层报告和训练批量管理继续由现有入口承担。
- D2 `4fbb97f7ad94b9319889258f59e62ecedd886f2d`、`75e41e0d3fea764ca16ba55ab370ddf1746dda6c`。RKNN 首次验证绑定原请求、原版本、转换产物/样本 SHA、输入尺寸、精度、芯片和可调度板卡证据。远端文件准备在版本锁外，任务发布前重新进入原版本生命周期锁核对。Vue 刷新精确查询原任务，用户可明确选择原图后重放同一请求。只允许原任务在零领取情况下经版本生命周期锁恢复，通用 v61 retry 拒绝板端 Agent 任务。已领取板端任务和转换终态仍缺经原运行时验证的按 attempt 停止及资源释放重试合同。历史无版本的板端记录可读取原结果，新增身份化验证须有正式转换版本。
- D3 引用准入核对。首训和迭代经 `app.py::_enqueue_explicit_training` 进入 `_algorithm_version_reference_fence`，无版本时提前返回。训练准备/版本发布经 RemoteTrainingPreparer 及 AlgorithmRepository，转换和板端经 ConversionManagementService，外发经 ExternalPublicationRepository，反馈经 OnlineFeedbackRepository，负池经 v61/NegativePool。已有版本锁并未覆盖所有算法级写入和外部未知状态。整算法 DELETE 保持 409，包含空算法。下一步先统一算法级短时准入锁及引用登记，确认与版本锁的顺序后再验证空算法移除。历史算法退役仍待产品批准。
- E1 凭据源码清点。v35 模型配置保存 `secret_ref`，原 SecretStore 持有实际凭据。AnnotationRuntime 准备阶段把引用和 `inference_account_identity` 放入冻结配置，Worker 恢复及重试时按冻结引用解析和比对，缺失或变化拒绝。排队、执行、恢复和可重试历史都属于持有者。远程传输使用原存储凭据引用，独立于 AI 模型凭据。只有不可重试且无需执行的历史记录可进入无引用判定，当前缺统一持有者索引及跨任务发布窗口的删除证明。建议新凭据使用新引用并沿原 SecretStore 持有，旧引用按既定保留和撤销规则治理。保留期限、紧急撤销、原任务停止或恢复及冻结替换须另行确认，现有 v35 拒绝保留。
- E2 `c747450dd221c2084ff744bb705bb95b13dc4c0f`。视频和数值验证使用现有 Web Crypto 或同包离线锁版 SHA‑256 实现，视频按 4 MiB 读取，保留原 request ID 与服务端真实字节核验。无摘要历史请求仍只能查回执。F5 `0ea4e2a4db151296d495017814f404e9ecfb9211` 增加畅联云权重详情、标签分页补读、int64 字符串核对及证据复制。F2 `c5fce17a4b6e374a58e09162ffbeebc847aa29b4` 增加显式本机批量检测。原资源删除未证明活跃转换、历史重试与 SecretStore 引用保护，本轮保留原入口。其他剩余菜单见 [功能矩阵](VUE_M0_FUNCTION_API_MATRIX_20261118.md)。
- 本机只执行 Vue 类型核验、受影响文件语法和 Git 差异检查。未执行应用、浏览器、运行期测试或大型构建。20 万素材、2 万级批选择、真实板端、现场离线、三档视觉及生产尚未验证。VERSION 42.24.592、AGENTS、四份保护文档及 vendor 保留。下一批优先按准确 SHA 的真实失败收口，再接入原 Smart Audit 审核与大库边界、转换终态安全恢复及算法/资源生命周期。

## 训练来源、正式入库、交付与关键回执（2026-11-26，上一批）

- 畅联云算法训练平台，FastAPI 模块化单体、SQLite 权威、独立 Vue `/app/`。唯一目录 `D:\lab\p2b2-backend`，唯一分支 `feature/external-algorithm-publishing`，起始本地及远端 `9989e3ebf07144b5f8f7b3383e60397018c66e90`。代码候选 `1cd6323069a5070efeb85ea91f462fc8346f09d5`，含本记录的最终 HEAD 为其后的交接提交。推送后一次性查询准确 SHA，当前 `CI_PENDING / UAT_PENDING / PRODUCTION_NOT_VERIFIED`。
- A `18bd3113c951552eab1ea9cadcce4404d165efc3`。基线 22 个 PR 已成功，Node Agent Executor 双槽通过。28 个 push 中 27 成功，前端 run 45752895038 的 frontend Job 139686422893 唯一失败，80 通过、1 超时。失败制品 15086782881 确认强制点击已创建并完成 29 张入库，竞争的首个 locator 仍等待消失的按钮。先等实际确认按钮稳定，再对同一按钮触发两次事件，原封存排除、唯一创建、待核验进度、29 张入库与下一笔新身份断言保留。
- B `8bb6e15735725d73f4a172485ff57ee0729099c0`。NativeEvaluation 的困难样本与继续训练接入 v12 分段评测真值、原决策确认、v64 限额非 Test 矿选、v60 任务和人工审核、v12 已审核采纳、v63 补数冻结。发起和重放按原模型、素材摘要及请求核验。正式 GT 与样本角色由原 CandidateStore、AnnotationRepository、OnlineFeedbackRepository 证明。TrainingCreate 子流程在提交前重新读取源动作和当前版本，传入原继续训练动作及固定任务 ID，或显式选中的原候选集；可用的原版本固定 Test 基准保留。原默认设置沿用。历史素材入训仍受原资格与冻结拒绝。困难样本多任务历史、报告深层归因及训练批量管理仍有旧入口。
- C `729ea6910c15b66bf2a7ff4f6f72c11f7f311e70`。IoU 页按原算法有界预览，图框逐页读取，继续以 25 张一批保存候选草稿。人工指定标签并再次确认后，根据相同操作者、草稿修订和素材 SHA 精确冻结：仅已证明保存且合格的草稿交 C2-B 原封存与后台执行。保留实际确认、正式 GT 屏障、已入库排除、进度、取消和恢复。自动策略只保存候选草稿。C 的素材 `286343ce5ccfc4372f997c82e2d14fe75ecab935` 沿用 v12 数据集锁，支持最多 100 个显式跨页成员移入目标或移回默认数据集，首个失败或不确定请求后停发并读取当前素材核验。现有 v62 没有数据集批量操作或该用途的筛选排除合同，大范围需先补原冻结与回执；分类、算法级负池、标签预设及 Smart Audit 仍走原流程。
- D/E `e443d9e3bfa03b989a2fdad036af0b3a10d873bf`。ConversionDetail 接入原 v39 RK3568/RK3576 手动验证，按原板卡调度与 v62 任务投影查看状态，恢复已知任务 ID，按原报告显示板卡、模型、样本摘要与执行代数，并提供原 JSON 下载。归档下载、数值验证、硬件、正式发布独立分层。ConversionManagement 没有冻结的原转换终态重试 API；v61 通用硬件 retry 缺与版本生命周期共用的 fence，原生入口未开启。首次板端 POST 无稳定请求 ID，响应丢失保留待核验。ExternalPublish 接通 v64 用户确认发布及原规则许可的失败重试，查版本持久记录；权重选取继续由后端自动选择。PlatformIntegration 接通 v63 显式连接测试、联调诊断、手动同步与原操作查询。映射写入、实际对账和发布回退仍由原入口。
- E 数值验证在原请求中绑定顺序化样本 SHA256 和阈值，原回执缺失时允许用户在支持 Web Crypto 的浏览器按原图片内容及顺序重试，原 ID 不变，无自动重发。服务端保留原转换冻结与孤立目录保护。视频 `1cd6323069a5070efeb85ea91f462fc8346f09d5` 基于 v33/ArtifactStore/TaskRepository 识别在途、未登记、暂存、已受理、终态和退役；先写原冻结参数后发布文件，重放核对已发布 SHA。浏览器只持久保存参数与摘要，旧无摘要标记、历史无参数孤立文件或无 Web Crypto 时不能验证刷新重选，仍可查原回执或由原 Owner 核查。
- E 凭据 `36c92ae7bbe1624d9c0ec7e8f84fcf26fe679bfa`。原 v35 PUT/DELETE 对既有 secret_ref 保守拒绝原地换密或删凭据，配置可停用，给新任务的新凭据由新配置与原 SecretStore 持有。冻结 Worker 仍比对 inference_account_identity。现有接口没有覆盖排队、恢复及历史重试的可信引用清点，原地换密和清除策略、显式紧急撤销需独立产品与安全决策。整算法仍为 409，无基版本首训在 app.py 的原 `_algorithm_version_reference_fence` 分支未锁住算法级身份，仍缺跨任务、绑定、转换、外部、反馈和负池的共享生命周期。
- [14 菜单矩阵](VUE_M0_FUNCTION_API_MATRIX_20261118.md) 维持 1 完整、13 部分。五个试用入口与原 14 菜单不变。本机仅 Vue 类型、Python AST、JS/TS 用例语法及 Git 差异检查。新 SHA 需要运行期 CI，三档视觉、20 万素材、2 万冻结选择、离线部署和生产硬件均待验。VERSION、AGENTS、四份保护文档和 vendor 未改。下一阶段优先补真正的有界批量治理、标签 Smart Audit、原任务重试的版本保护、外部对账与配置安全引用清点。

## 五菜单原生预览及关键写入回执（2026-11-26，上一批）

- 畅联云算法训练平台使用 FastAPI 模块化单体、既有 SQLite 持久化权威及独立 Vue `/app/`。唯一路径 `D:\lab\p2b2-backend`，分支 `feature/external-algorithm-publishing`。本地与远端起始 `7954e1b3b8f4e381b29b0fa78c141ea42bbcad82`。代码候选 `4b932ccd0913dbf670b9a26f83eb800f55ad4e2a`，最终 HEAD 是代码候选之后的本交接提交。推送后一次性查询含本记录的实际远端 SHA。当前状态 `CI_PENDING / UAT_PENDING / PRODUCTION_NOT_VERIFIED`。
- A `c612fdc2da6fb0b9dde062d1ea543b7d1e8f7d41`。开工准确基线 21/22 PR 成功，push 27 成功、前端运行中。随后基线前端 run 45750211962 的 6 个 Job 全成功，前批 Annotorious 已有框、真实绘制、正式保存及切换和清洗的修复随该回归关闭。其余已知失败为 Node Agent Executor Ubuntu 139675913253，1 失败、1076 通过、5 跳过。实际失败在双槽两份停止证明落库后第三任务未获分配；老诊断引用不存在的字段。修正诊断列，并对测试 GPU 快照可能被真实 Agent 心跳覆盖的窗口做有界重采样，保留实际中央分配、GPU、Hold 和停止证明断言。等待新 SHA 复验。
- B `4684707c0ebacc1669b3dc73bb9dadb401047129`。五个菜单都有实质性原生操作，通过原菜单的明确试用链接进入，原完整入口保留。质量中心使用 v53 摘要、有界 v61 素材列表、v44 显式检查当前批明示 ID、离线 ECharts、v62 训练报告导航。原全局检查涉及全量读取，场景实测和高级评测仍走原流程。模型转换环境读 v39 缓存，以原共享检测读取和显式启动，编辑资源并管理厂商/芯片版本化字典。批量本机检测及资源删除保留原流程。
- B 的 AI 辅助配置经 v35/原 SecretStore 管理模型、新增编辑、启停、默认设置、Prompt CRUD 及预览，原接口主动测试与样本验证保留。已知 API Key 在原诊断输出和失败证据中脱敏。冻结任务仍持有原 secret_ref，跨任务引用保护与清除、删除留原流程或后续安全设计。存储管理保留 v61 配置、真实凭据与扫描 Owner，提供存储源创建、安全编辑、连接试验、项目引用、生命周期与最近审计读取，以及中央/Agent 扫描、终止、结果及纯图片确认。路径身份修改、删除、导入、归档写入及标注扫描确认由旧流程承担。
- B 的畅联云数据沿原 v63 provider 合同，只在用户点读取后取产品、按选中的产品取版本、按版本取权重，详情保留 int64、来源、SHA 和直接下载。同步设置与操作留平台对接原权威，旧 data 页的标签分页兜底、原始对账与复制细项留原流程。五个菜单确有功能缺口，整体开发分类 1 项 `NATIVE_COMPLETE`、13 项 `NATIVE_PARTIAL`，仍存在旧正式入口。见 [14 菜单矩阵](VUE_M0_FUNCTION_API_MATRIX_20261118.md)。
- C 整算法删除继续返回 409。缺口在 app.py 的训练准备发布（`_algorithm_version_reference_fence` 调用约 L7055）与 AlgorithmCatalogService 同名实现中，空基版本不锁定算法，且版本提交、转换、外部发布、反馈、负池属于不同写入权威。恢复空算法删除以前，需将同项目算法的新增引用入口统一纳入共同的跨进程生命周期保护，事务内重新核验所有已登记引用与真实外部权威状态，并保证失败恢复。没有安全证明前保留拒绝。有历史算法的停用、归档或退役操作仍待产品确认。本批沿用原版本操作历史、CAS 与产物清理。D 只补质量中心进入已有报告再返回的路径，困难样本、补数及带来源继续训练留下一阶段。
- E `5fd6bb98e338f16bc2b827283a829d5a7e8277f9`。数值验证按当前操作者、项目与转换任务保存会话级原请求 ID 与可算出的验证 ID，刷新或重开工作台先 GET 原持久任务。受限浏览器由新增 v39 by-request 按原映射核验。图片仅在当前表单内存中，查不到回执仍待核验，刷新不发起 POST。转换恢复、硬件验证、正式交付写入与外部发布回退仍有原入口。
- G `4b932ccd0913dbf670b9a26f83eb800f55ad4e2a`。v33 视频上传新增可选 request_id，服务端用认证提供方/操作者、项目及请求导出稳定任务 ID。输入先暂存，再在原 ArtifactStore 下跨进程锁内发布完整视频及参数到原 TaskRepository；相同请求以实际 SHA、大小和原采样参数确认重放，身份漂移拒绝。Vue 刷新 GET 精确回执，列表缺失不解除锁；已知同样的提交只允许在原视频尚在内存时显式按同一请求重试。旧客户端无 request_id 仍使用原合同，原 VIDEO_FRAMES Worker 保持。历史待核标记若无请求 ID，只能人工核对，无法追溯成精确回执。
- F 本批沿用既有清洗排除、正式 GT、AI 审核和标签审计。下一批重点是冻结困难样本到带来源训练、审核入库和标签 Smart Audit、转换恢复与交付证据，以及五个菜单的旧操作补齐。算法安全退役、默认入口及旧系统退役分别受安全或产品决策约束。
- 本机 Vue 类型、Python AST、TS 用例静态解析及 Git 差异检查通过。新增/扩展第二阶段测试包含上传内容/参数冲突、视频与数值页面刷新只读回执、AI 诊断凭据及畅联云主动读取。未执行本地运行期、浏览器或服务。三档视觉、真实 20 万素材及 2 万选择、离线部署和生产硬件待验。VERSION、AGENTS、四份保护文档和 vendor 均保留。

## 算法删除保护、核心闭环及菜单迁移（2026-11-26，上一批）

- 畅联云算法训练平台采用 FastAPI 模块化单体、现有 SQLite 数据权威及独立 Vue `/app/`。工作目录 `D:\lab\p2b2-backend`，唯一分支 `feature/external-algorithm-publishing`，初始本地与远端 `5aa1c4e624cd8d50e84ff4a5a698e7eb68f7600c`。代码候选 `77035375bac317eadb39d8c18449a471c375ccd0`。含本记录的最终 HEAD 为该候选之后的交接提交，推送后按远端实际 SHA 单独查询。当前记录状态 `CI_PENDING / UAT_PENDING / PRODUCTION_NOT_VERIFIED`。
- A 基线准确 CI 为 22 项 PR 成功，push 5 成功、1 失败。Frontend Runtime Stabilization run 45746361114 / job 139663396266 为 74 通过、2 失败。制品 15084255152 显示正式框 `existing` 已出现在 32×32 图中，实际失败发生于新拖动恰在 Annotorious 快速画框面积阈值。调整真实画框手势并保留原框、尺寸、切图、正式保存断言（`99df0f5b7c612f38853e3605f057b3bacb98f4de`）。清洗改用有名称的范围选择器宿主，原组合框输入被 Element Plus 占位覆盖；附入 F 提交，原范围断言保留。ZIP、启动快照和 Benchmark 既有整改沿用。
- B/C `be306c18e19e14bf8b82639204cc3dc221f6301f`。原 DELETE 与 Vue 预检统一由 AlgorithmCatalogService 判定。对外部主数据保留原只读错误；对本地算法有版本或操作历史时明确拒绝，无明显历史时也拒绝。首训无基版本时原 version fence 空放行，未覆盖算法级任务准备、历史、负池、反馈、转换、发布及线上关系的并发准入。恢复删除须先建立共同生命周期边界并证明引用检查与退役原子一致。版本操作从原 AlgorithmRepository 持久回执读取，按原 operation_id 显式重试清理。算法卡片接入原 v49 轻量报告，区分当前版本、最新创建、近期有证据的最高 Test 版本；深层历史、标签与血缘报告保留旧入口。
- C/D `eb99eb4a0e495bd8825c39e0eae3f98122475d45`。版本新旧字段取自原评测服务，冻结 Test 单图复核沿用原 POST，按同一评测、图像及 SHA 读取 OnlineFeedbackRepository 原持久回执。未知结果不自动重发，正式 GT、Test 和训练数据保持原业务权威。训练任务管理、创建和报告保留已有实现；困难样本挖掘/补数、诊断深链、批量管理和带来源继续训练仍由原流程。
- E `69f10ac3cda6448f1257b166ce7129195e3742b1`。ConversionDetail 接入原 v39 停止及 PT/PTH→ONNX 数值验证，批量文件和阈值走原 API。停止复核原任务状态，数值未知优先读原验证 ID，验证记录、硬件验收与交付资格独立。转换恢复、硬件验证、发布确认/回退及外部同步保留对应原入口。
- A/F `99ba156a959105dd9ee371b571257268542809f0`。NativeCleaning 在按筛选跨页全选后允许有界排除 500 个图像 ID，原 v47 按库修订预检，原 v62 MaterialBatch 真正冻结同一范围。远程资源可用性只计算纳入范围，冻结前拒绝素材代际漂移。初始建议剔除 ID 仍随建议数增长。素材批量分类/目录成员、算法负池、C2-B 消歧后正式入库、标签预设及 Smart Audit 仍走原流程；AI 参考图实际入模继续留待原 Provider 能力。
- G `77035375bac317eadb39d8c18449a471c375ccd0`。视频切帧的三种采样、上传、列表、详情及停止进入 Vue，仍由 v33 和原 VIDEO_FRAMES worker 执行，响应以项目及任务身份核对。原 v33 没有按请求回执，结果未知时保留同操作者标签页标记，先查实际任务。总览接入 v53 核心快照与有界近期训练、标注，历史趋势及资源诊断保留原入口。当前 [14 菜单矩阵](VUE_M0_FUNCTION_API_MATRIX_20261118.md) 为 1 原生完整、8 部分、5 旧交接。
- Python AST、JS/TS 语法、Vue 类型与 Git 差异检查通过。实际运行由准确 SHA 的 PR 和 push 工作流验证。未在本机启动应用或运行浏览器。未验证三档视觉、真实 20 万素材/2 万选择、离线安装或生产硬件。VERSION 42.24.592、AGENTS、四份保护文档及离线 vendor 保持原样。下一步按最终 SHA 核对浏览器制品和失败 Job，再接续困难样本、交付写入、素材/标签剩余操作及 5 个旧菜单。整算法恢复删除、默认入口切换及旧系统退役需各自满足原安全及产品条件。

## 数据治理收口与版本、评测、转换（2026-11-26，上一批）

- 畅联云算法训练平台。FastAPI 模块化单体、既有 SQLite 权威及独立 Vue `/app/`。目录 `D:\lab\p2b2-backend`，唯一分支 `feature/external-algorithm-publishing`。起始本地、远端 `c299d0a056439b9874f51f46f67cffaec5519714`。代码候选 `414d0186cf9ff16b10361869927675f768e83c84`，含文档的最终 HEAD 另核。
- 起始准确 CI 为 22 项 PR 成功、15 项 push 中 14 成功、1 失败。前端 run 45742042032 已复验 ZIP 守卫及启动快照（浏览器分片 3），关闭这两条旧问题。新失败为 139650046750 的 AI 选择框遮挡、Web Locks 选项互斥、Annotorious 辅助图形被误计，以及 139650046973 上传成功后两端选区键不一致。A `0534762eca94b2f83ffd3d5e868823ee613ce49e` 修复选区键和浏览器定位，B 修复互斥。最终候选运行期复验待 CI。
- B/C `b0379740f5c0594621b605fa059e12c53dd1cc13`：AiCreate 明示参考素材只记录，通用与 WeVisOne 当前均没有参考图入模冻结合同。NativeReviewTransfer 读取 v60 同操作者服务端历史、逐项回执，已确认的部分结果可结束本地恢复而保留历史；明确素材或 GT 身份冲突与可重试失败分开。回执文件和 CandidateStore 仍是唯一权威。NativeReviewAmbiguity 预检只保留 ID、草稿版本和素材 SHA，按原冻结顺序逐页重读，最多 100 张框数据在本页、25 张一批用原 CAS 保存，正式入库继续走原屏障。
- 同一 B/C 候选在 NativeCleaning 接通原 SQLite 结果分页、问题筛选和按需标注审计。旧 v47 默认响应保持。首批仅额外读取建议剔除 ID，长度仍随建议数增长。清洗删除登记前及确认其余素材时核对原 DELETE_INDEX 计划、准确成员、清洗结果素材 SHA；呈现登记、已删及失败数，清洗确认不标记排除项。Materials 的数据集目录按现有元数据读取，避免全库统计，单张成员变更走原数据集锁与读取核对。
- D `9211e56ca83d9a9db3522ce933aaa7aa9ebf0b95`：算法卡片/版本列表接通历史版本删除、删除当前版本并回退、未知记录核验、未完成产物清理重试以及授权下载。原版本服务提供引用检查和 `expected_current_version_id`。整算法删除尚缺训练、任务及版本引用保护；训练溯源深层视图及算法级报告仍有旧入口。
- E `41f9230728f1112115ad7d40efe70d54bcb52445`：独立 Test 样本按原评测 ID、图片 ID、SHA 和尺寸读取，复用几何适配只读对比 GT 与预测，缺失历史证据保留提示。F `414d0186cf9ff16b10361869927675f768e83c84`：ConversionDetail 显示冻结源身份和按需读取最近 20 条原数值验证。验证、硬件与交付各呈现原证据，转换任务写操作及发布继续原流程。
- [14 菜单矩阵](VUE_M0_FUNCTION_API_MATRIX_20261118.md) 维持 7 项 NATIVE_PARTIAL、7 项 LEGACY_BRIDGE。下一批先核对准确最终 SHA 的浏览器证据，再在 CLEAN 原 TaskRuntime 设计冻结排除，补素材批量分类/成员、算法级负池、标签预设和 Smart Audit。批量消歧后正式入库需要原 C2-B 人工确认合同；整算法删除先补服务端引用保护。继续训练、困难样本补数、转换恢复和交付写入分阶段接入原 Owner。
- 本机 Python AST、JS/TS 语法、Vue 类型和差异检查通过。增量合同覆盖转池部分回执、清洗删除成员错绑、回退 CAS、冻结评测框和转换历史错绑。最终候选标记 `CI_PENDING / UAT_PENDING / PRODUCTION_NOT_VERIFIED`。无运行期本地执行，真实性能、三档渲染、离线安装、生产及硬件待验。VERSION 42.24.592、AGENTS、保护文档和 vendor 保留；默认入口切换及旧系统退役继续由产品确认。

## AI 审核、清洗及数据治理（2026-11-26）

- 畅联云算法训练平台，FastAPI 模块化单体、既有 SQLite 数据 Owner、独立 Vue 3 应用 `/app/`。工作目录 `D:\lab\p2b2-backend`，唯一分支 `feature/external-algorithm-publishing`。本轮起始本地及远端 `a05c2a905eeccedf66e40016803fb009ad1b801b`，代码候选 `559499596c9b2df481e22cba31299d2e4fb85e7f`。含本记录的最终 HEAD 单独核验。
- 基线开工快照 22 项 PR（18 成功、4 运行）及前端 push 运行中。定向取得前端 run 45738702659 的失败 Job。139638190368 的 ZIP 静态守卫依赖字段旧顺序，已改为核对实际声明。139638190429 的启动用例在缓存交互已就绪时读取尚未完成的后台请求，已等到核心快照性能条目再核对唯一请求，另保留交互耗时。修复 `1baa6d5aed7b25c6e29b4aec4173943dcf8a5ddc`。浏览器分片 1、2 通过，分片 3 待新 SHA 复验。上一轮正式画框及标签统一复验继续以对应 Vue 制品为准。
- `8fce8f623b366d15c8848e104d693407be3bb55e` 接通 AI 创建与单图试跑的参考图 ID、覆盖策略及现有脱敏模型配置。素材库从原选区传入同项目、同操作者的路由状态，URL 仅记录进入方式。跨新旧页回执继续读原请求 GET，未知结果不自动重发；支持 Web Locks 时更新跨标签页记录串行。旧记录没有操作者字段，仍可按原项目及请求恢复。推理适配器仍只把目标图传给模型，多图参考真实推理待单独支持。
- `ff6bf7b72264b71dd513579df4242c32a7e9c8f1` 在原三栏接通 v60 转池预检、执行、有界回执和撤销。绑定 Task、actor、review_revision、选择冻结、手动排除和原 request_id；预检仅新增服务端冲突原因汇总。读证据后可按原请求续批，撤销仍由原负池与正式 GT 校验。支持 Web Locks 的环境保存该作用域最近一笔浏览器记录，其余环境保存至当前标签页会话。IoU 共享原冲突算法，v60 每批最多 25 张保存候选草稿，需逐图审核。原批量消歧后直接正式入库入口仍由旧工作台承担。高级单图对比复用原 Annotorious 试跑、临时人工基准、v60 compare 与 JSON 导出。
- `0fc3600fe3397460d19d4d4fb37afccc9f7879cb` 接通原 v47 清洗范围预检、创建、任务进度、诊断、停止、重试、图像结果审核与标注审计。选中剔除先按 v62 DELETE_INDEX 完成原预检和任务登记，然后 v47 确认只向 `skip_image_ids` 传入原范围。未知创建使用任务列表核查，选中删除按原计划 ID 恢复。CLEAN 采用原规则扫描配置，当前规范筛选请求支持按条件在创建时冻结，未提供筛选全选后的排除引用；旧 v47 图片结果响应仍整批返回，Vue 分页为展示分页。
- `559499596c9b2df481e22cba31299d2e4fb85e7f` 接通素材已选用途调整（v20）与免清洗（v62 MARK_CLEAN_SKIPPED），后者按预检库版本冻结已选或当前支持的筛选范围。LabelAudit 接通原 v54 标签完整性诊断、历史样例、映射及投影修复，并用 v62 读取状态、日志和重试。标签历史快照用于确认影响，实际正式 GT 变更由 AnnotationRepository 与原服务重新核验。
- 三个菜单仍为 `NATIVE_PARTIAL`。下一批优先用最终 SHA 的 PR、push 及 Vue 制品验证新合同。随后补齐筛选后排除、素材分类与数据集成员、算法负池细项、旧 IoU 正式批量操作与标签 Smart Audit 等剩余操作。完整功能和验证依据见 [迁移矩阵](VUE_M0_FUNCTION_API_MATRIX_20261118.md) 与 [功能保留台账](EXISTING_FEATURE_PRESERVATION.md)。
- 本机 Vue 类型、改动 JS 与用例语法、Python AST 及差异空白通过。新增隔离浏览器场景核对转池丢响应、原冻结及撤销，以及清洗删除计划与排除确认。此记录提交时新 SHA 尚待推送后一次性查询，标记 `CI_PENDING / UAT_PENDING / PRODUCTION_NOT_VERIFIED`。真实三档布局、性能、离线安装及生产仍待验。默认入口切换和旧系统退役需产品批准，VERSION 维持 42.24.592。

## 数据治理与 AI 创建接续（2026-11-26）

- 分支 `feature/external-algorithm-publishing`，目录 `D:\lab\p2b2-backend`。起始本地及远端 `b38104f98bf7e4ac78593b9bb68eed97eb901fdd`。首次准确快照 22 项 PR（20 成功、2 运行）、7 项 push（6 成功、前端运行）。随后单次定向取得前端 Job 139631497564 和制品 15079836704。构建及离线校验通过，浏览器 70 通过、2 失败。最终 HEAD 的运行和验收以推送后快照为准。
- 上一批历史 CI 遗留已验证关闭：Training Create First Open（Linux、Windows、真实 Chrome）、Material Annotation Atomicity、ZIP Import Durable Runtime、Remote Conversion Runtime push。Benchmark 的历史触发因果仍无独立证据，当前夹具复验通过。上一节列表保留作历史记录。
- 前端 Chrome 两项修复待复验：标签统一 fixture 点击 Element Plus 隐藏 input 超时，改用可见标签并保留选中/请求/取消断言（`49f5ba238dde8f0cbf9dc9417caededaa85eab35`）。人工标注制品明确报视口 scale 只读，按原 AI 编辑器复制冻结快照（`abecbcec4d91ac30f285e962b89beaa218697fcd`）。
- 人工标注候选 `abecbcec4d91ac30f285e962b89beaa218697fcd`。确认保存或只读核对成功后刷新服务端队列，当前离开筛选时优先定位仍符合条件的后继。越界用原 v61 响应定位有效页。队列减少到零时退出当前图片。项目及图片共同参与离开确认，减少重复返回按钮。素材库批删后的多页缩减复用同一有界读取，删除预检与回执继续由原任务服务负责。正式 GT 服务与 Annotorious vendor、几何适配保持。
- AI 创建候选 `f0bf343adb6a735a16e4a5d534e779833f30dfba`。复用 AiAnnotationCreate 三步布局及新增 Vue 原生控件，正常入口为 AI 任务列表、素材库 AI 预标注、已完成的 ZIP 批次。v35 脱敏模型、模板、正式标签；v61 48 条页；v60 冻结、身份成员、排除、服务端汇总、显式单图试跑、创建和原请求 GET。文件 `frontend/src/app/AiCreate.vue`、`frontend/src/api/ai-annotation-create.ts`、`frontend/src/composables/useAiCreateMaterials.ts`。原 localStorage 项目级回执键跨新旧页面共享，超时或 404 未明状态保持核验，不自动重发创建。同一表单保留普通失败配置，实际成功进入任务列表。原试跑叠加基准编辑/导出保留在旧入口，原生提供候选只读预览。冻结接口仅支持名称、标签及标注状态，额外来源或质量条件保留逐张/本页选择，确保全选范围与原服务端过滤一致。ZIP 模式由原报告认定未标注范围。候选不直接写 GT。
- Vue 类型、合同脚本语法、浏览器用例 TS 语法及 diff 静态验证通过。真实画框和页缩减复用 native-materials 用例。AI 创建用隔离 API 夹具覆盖 20001 张冻结、排除一张后的精确范围、主动试跑及刷新只读核对，GitHub 实际运行待验。三档渲染、离线产物及生产环境按准确 SHA 和现场证据验收。
- AI 审核维持现有三栏、候选草稿及 C2-B。优先下一批：从原 negative-transfer preview/receipt/undo 接通转池及恢复，AI IoU 批量操作、清洗、标签审计修复及素材批量用途仍有明确旧入口。14 菜单分类见现有功能矩阵。默认入口切换和正式退役继续依产品授权。

## 正式人工标注接续（2026-11-26）

- `D:\lab\p2b2-backend`，分支 `feature/external-algorithm-publishing`。起始本地及远端 `981922f81357ea39ca7e53c0ab4b8d4d1b32cabb`。基线独立验收提供 24 项（22 成功、2 失败）；历史 11bec617 为 50 项 42 成功、8 失败，83b489a5 为 30 项 24 成功、6 失败。触发不足的工作流不能仅凭后续 SHA 关闭。
- 正式人工标注候选 `7368dd46afc26de5c4a67fd7a39bfe8615b876c3`。素材库按钮、卡片与详情进原生工作台，原标注台保留明确回退。队列按同项目及继承筛选查询 48 张一页，支持名称/标注状态、逐图与跨页切换、保存并继续；返回保留进入前列表查询。工作台使用原 AnnotationEditor、Annotorious 3.9.5、几何适配和原 payload builder。正式 GT 读写用原 annotations endpoint，保留完整框和元数据。原图增加可选代际绑定，写前 flush、正式版本 CAS、实际审核范围、确认无目标、只读未知回执核验、冲突后需显式重新加载。数据权威是 AnnotationRepository。
- AI 候选候选码 `eafa898c3974888e70eed19cce37eb85dd1e4da8`。候选编辑的几何错误阻止新草稿提交，原持久请求仍可核验。AiReview 三栏、筛选/冻结、C2-B 与正式入库继续使用原 CandidateStore/服务。AI 创建、清洗及其余转池等流程未在本批迁移。标签审计修复及素材批量治理仍有旧交接，数据库和训练迁移本批未推进。
- 静态验证通过：修改 Python AST、JS/TS 语法、Vue 类型和 diff 检查。既有 Vue Chrome 用例改为真实离线 Annotorious 画框，核对原像素、已有隐藏框、保存响应丢失后只读回查、切图及卸载。接口 fixture 与实画行为分开，CI 另走原正式 GT 接口及媒体代际合同。视觉、完整移动/调整尺寸产品链、实机、生产待验。
- 最终含文档 HEAD 以本节所在提交及推送后准确 SHA 快照为准。下一轮先核对下表各 Job 和准确 SHA 前端制品，再处理标签审计及修复、AI 原生创建和审核剩余能力。原在线默认入口及退役决策仍需产品授权。

|未关闭验证项|已知失败 Job|实际根因 / 候选|
|---|---|---|
|Remote Conversion Runtime|139355141231|探测替身缺 force 参数，保留逐资源次数与 SDK 证据|
|Frontend Runtime Stabilization|139355271582|母模型原子替换守卫落在旧 app.py，改查 RuntimeCatalogService、路由委派、SHA 与原子替换|
|ZIP Import Durable Runtime / Material Annotation Atomicity|139350843668 / 139350844545|守卫按旧函数边界读源码，移到实际 worker，保留委派、冻结选择传递及无第二复制入口的断言|
|Training Create First Open|139350843575|未发提交 POST；源码确认延迟算法目录可覆盖一次性版本注入。夹具已对齐启动与刷新版本，历史因果待 Chrome 验证，失败时保留定向诊断、截图及 trace|

四组候选均见 `ef02e2e4cba3982f2b7a9e7338ba63dc1049a21e`。启动前仅有基线/历史结果，新候选未通过运行验收。未触发的相关 workflow 继续列为待验证。

## 第二阶段素材库增量（2026-11-26）

- 工作目录 `D:\lab\p2b2-backend`，唯一分支 `feature/external-algorithm-publishing`。起始本地与远端均为 `83b489a530513932ee3c9a3c3e9633e1d3edeb3f`。开工快照 21 项 PR、8 项 push，合计 18 排队、11 运行、0 完成，前端 push run 45655471943 排队。该快照没有可整改的失败 Job。
- A/C 候选 `68aca9a67663a218d80178e8d7a2f9f8ba25b892`。素材卡片可直接打开指定图片的原人工标注工作台，保留身份验证及返回查询。改名由原 v47 路由和 MaterialGovernanceService 写入，持有匹配素材 ID 的回执后局部更新。名称筛选打开时读取原分页重算集合，未知回执只读核对。修正末页全删后的越界请求。素材库菜单 `NATIVE_PARTIAL`，人工 GT 编辑仍由原工作台负责。
- B 候选 `534b249f241a27f4b40db4524c6ada096b05b732`。原 reader_view 先执行一遍 public_material 再覆盖结果，现只执行 reader 投影，有界页逐行省一次旧投影（标准 48 条满页省 48 次）。删除回执集合匹配从逐项线性查找改为 Set，处理已选 ID 的时间随集合大小线性增长。SQLite 分页仍同一快照计算精确总数、旧 API 数据形态及媒体权限保持。未测大规模真实延迟。
- D 先处理核心前端能力。保留算法 U1 原 Provider、Schema、迁移及隔离验证资产，正式清理和算法库读投影的切换门槛见 [U1 记录](T8_ALGORITHM_DOMAIN_PROVIDER_AND_CUTOVER_20261124.md) 与 [数据 Owner 清单](P2_DATA_OWNERS_AND_POSTGRESQL_PREPARATION_20261117.md)。素材与负池同库，正式 GT、候选、任务、产物、发布和配置仍由各原存储负责；下一数据库单元尚未实施。
- E 复核现有 Frontend Runtime 构建及制品链、verify_vue_app_offline.mjs、package_vue_offline.py 与 production_upgrade.py 的离线收录路径。本批组件随现有 Vite 构建纳入，安装/升级/回退与三档桌面渲染仍待证据。验收需先在独立 4070 环境核对素材、标注、AI 审核、训练资源和恢复、报告评测、转换发布及离线备份/回退，再安排生产验收。
- 本机 Python AST、TS 语法、Vue 类型与 diff 静态检查通过。API 原投影和浏览器改名丢响应的合同由现有 CI 执行，当前代码候选的验收为 `CI_PENDING / UAT_PENDING / PRODUCTION_NOT_VERIFIED`。最终含文档 HEAD 按本提交和远端分支核对，交付后只取一次准确 SHA CI 快照。
- 下一步核实准确 SHA 的失败 Job 和浏览器制品，随后完成正式人工标注的原生编辑、空标注确认和冲突闭环，或标签审计/修复独立单元。默认入口切换及旧前端退役仍为待产品确认项。

项目：畅联云算法训练平台；仓库 `jorsamj/aixunlianpingtai`；唯一分支 `feature/external-algorithm-publishing`。

## 当前接续摘要（2026-11-26，Vue 产品化增量）

- 目录 `D:\lab\p2b2-backend`；分支 `feature/external-algorithm-publishing`；FastAPI 模块化单体、既有 SQLite/Repository、同工程独立 Vue `/app/`；旧 `/` 保留。当前任务为后端准确 CI 收口与 Vue 全面产品化，历史阶段停止条款不限制本次明确授权。
- 起始代码 `11bec61774dd903f01729c82350170eac1512c7b`；CI 修复提交 `89d492f8eada11ff2df3344e5ad1ee63ce5cf1f4`。本批代码候选 `53f413cd7343763aaf0bfeb08a060e6af6417735`；后续三份记录提交只维护文档，含文档最终 HEAD 以本记录所在提交及远端 SHA 为准。整个 Vue 迁移仍 `IN_PROGRESS`，不得据旧结果标作验收通过。
- 基线完整快照含 48 个 PR/push workflow：37 SUCCESS、7 FAILURE、4 IN_PROGRESS。PR 包装器仅返回 22 项，不能代替 push 前端验收。失败来自 Remote Conversion、Training Create First Open、Release Regression、Algorithm SQL Store、Material Annotation Atomicity、ZIP Import（转换在 PR/push 各一条）。准确失败 Job 已读取，修复测试注入/守卫与独立 Job fixture 范围，未放宽生产合同。其余运行中结果本次未持续等待。
- 本批实现 `FUNCTIONAL_COMPLETE`：原生标签目录维护与后台统一标签两个关联单元（既有引用预检/正式 GT/MaterialBatch Owner）；源文件 `frontend/src/app/Labels.vue`、`frontend/src/components/LabelEditor.vue`、`frontend/src/components/LabelUnify.vue`、`frontend/src/api/label-management.ts`。原菜单名/顺序及素材库标签按钮位置保持，自动配色默认保留。原预设、标签审计/修复继续明确跳转旧 Owner，所以整个标签菜单为 `NATIVE_PARTIAL`。
- 静态验证：6 个 A 包修改 Python 文件 AST、两个 Node 守卫语法、Vue `vue-tsc --noEmit`、新增浏览器用例 TS 语法、`git diff --check` 通过。未执行本机测试、应用、浏览器或构建。新增3个 Playwright 合同覆盖目录CRUD/引用拒绝、精确来源/目标/取消/刷新恢复、未知创建及错误任务拒绝；复用现有 Vue CI，不新增 workflow。三档目录与统一面板截图由同 Job 产出，当前尚无本轮渲染证据。验收 `CI_PENDING / UAT_PENDING / PRODUCTION_NOT_VERIFIED`，不是 CI_PASS。
- 工作区保留四份用户未跟踪保护文档，未纳入提交；VERSION42.24.592、AGENTS 不改。无生产、GPU、数据、执行模式或数据库切换操作。
- 当前 CI 记录：上段为真实基线快照；新代码和含文档 HEAD 的准确 PR/push 状态在统一推送后仅取一次，交付消息报告具体最终 SHA，不持续等待。未取得结果前不能写 CI_PASS，当前无新候选运行验收结论。
- 下一阶段可直接执行：按最终 SHA 一次核查实际失败 Job（特别 Frontend Runtime 的类型/双构建/离线/浏览器及截图制品）；通过后取得本轮实际渲染证据，再推进标签审计/修复或完整人工标注/AI创建中的独立单元。前者仍旧 Owner，后者不得把旧 DOM/全局 app.js 借入 `/app/`。完整14菜单及具体未完成动作见[功能矩阵](VUE_M0_FUNCTION_API_MATRIX_20261118.md)，历史产品问题及状态见[保护台账](EXISTING_FEATURE_PRESERVATION.md)。本批不继续后端机械拆分，不重复执行恢复/资源调度/GT 专项。
- 产品确认：本批未改变菜单分组/名称、核心流程或删除能力，无新增待产品经理批准项；后续重大调整仍须明确确认。

以下为历史阶段证据和决策索引，不代表当前候选验收状态。

## 当前阶段与准确提交

D2B2-C2B-F1 已实现专用正式 GT 写入屏障与取消后只读对账。详细实现、隔离验证和自动续批接入条件见 [审核工作台](../AI_REVIEW_WORKBENCH_2026_11_06.md#d2b2-c2b-f1-正式-gt-写入屏障与取消对账)。F1 以 `54e35ddb32346e368125f96a886e125f7015cd92` 为基线，最终提交及 CI 状态见交付记录。


此前 M4-D1-D2A 已实现原生 AI 跨页选择与服务端冻结，功能与 CI 分开验收。M4-D0 的范围及故障恢复见[审核工作台](../AI_REVIEW_WORKBENCH_2026_11_06.md#m4-d0-审核数据恢复与操作范围)。M4-A1 基线 `a8aedf39f455630115511605f74b00dfa3f4fa94` 的 43 项 Actions 已通过。本轮验收以交付消息中准确 SHA 的 Actions 快照为准。

- M2 起点（已核对远端）：`4c7a6d1f31c275311156fb0ab1a7a5cd9d47d7f8`，保留 M1 的数字缓存键修复与未知写入刷新保护。
- M2-A：`280ed4cfb21f80e0980c03ace18aa70877a41706`，原 AlgorithmSqlStore 新增 opt-in 全局算法库只读投影及正式版本备注写入的轻量回执。
- M2-B/C 实现：`c83c114230873f57ae9d0f9a348ffc17f9cc4307`，完整 Vue 列表/版本 UI、备注编辑、受控操作入口及定向回归；最后仅补本入口、矩阵、功能保护与当前 AGENTS 阶段说明。
- M1 原 `65ae81372555786b78284a1bc62608703c1c40d6` 的 GPT 审计结果是50工作流48成功、2失败（Frontend Runtime Stabilization 44344576655、Material Upload Chunking 44344576624），不是验收通过；已在4c7a6d1f修复。该修复 SHA 的最终 CI 本轮未查询，不借旧结果验收新代码。

## 2026-11-21 状态摘要与正式审计文档入口

- 基线：分支 `feature/external-algorithm-publishing`，HEAD 与远端一致，均为 `1fa5119b84e8721e2dc4810903471a2e37b6e862`。该 SHA 的 **48 项 check-suite 已成功**；但这只代表该提交能通过现有 workflow，**不等于每项功能都有对应覆盖，也不等于已验收**。工作区当时不干净（8 个已修改 + 5 个未跟踪）。
- C2-B（冻结选择后的后台分批正式 GT 入库）为**本地未提交候选实现**：唯一执行任务、不可变绑定、执行/查询/取消 API、CPU Handler、100 张续批、取消对账、终态与进度均已写出，但未提交、未 CI、未验收。已确认缺陷/待定项：D1 取消对账 `completed_batches` 多算并漏报最后一批准入批；D2 `unproven` 无有界重试与阻断态；D3 QUEUED 取消语义待定；D4 重复测试函数；D5 final audit 与 publish 锁域/成功语义待确认（事实已确认，风险等级 `TBD`，未定为 P0）；D6 进度含推算值。异常来源与终态可达性仍需定向核验。详见[架构审计](PLATFORM_ARCHITECTURE_AUDIT_20261121.md)第 8 节。
- 20 万素材已有**隔离**证据（200k 元数据分页、稀疏 GT、20k/30k 冻结链路、任务只读批量队列位置），**生产性能与真实图片/GT/OSS 负载全部 `NOT VERIFIED`**。历史报告中部分 `p95_ms` 实为 7 次最大值，引用时须保留该口径。
- 当前无任何阶段为 `ACCEPTED`；Vue 原生化覆盖 8 条具名业务路由（复用 7 个页面组件），其余菜单仍进入原系统。数据库仍为 SQLite，无迁移授权、无迁移动作。
- 正式文档（本轮落库，待独立审阅）：
  [架构与性能深度审计](PLATFORM_ARCHITECTURE_AUDIT_20261121.md)、
  [20 万级素材性能验收规范](../performance/PLATFORM_SCALE_ACCEPTANCE_20261121.md)、
  [架构演进路线与阶段验收](PLATFORM_EVOLUTION_ROADMAP_20261121.md)。
- 下一步：A（C2-B 安全收口）优先，但**不阻塞 B（旧接口只读性能核验）**；C 以 B 的实测证据为前置，D 按各自业务链条件分别验收，E1（AI 批量 GT 的 Vue 入口）依赖 A，E2–E6 与 F 可按独立风险推进。除"正式 GT 写入依赖 A"这一安全前置外，不设统一串联门槛。

## 架构与唯一 Owner

业务目标是素材/GT、算法训练评测、转换交付、外部平台与算力管理。当前 FastAPI 模块化单体 + SQLite，各既有 Repository 拥有领域数据；ArtifactStore保存不可变证据；Scheduler/Worker、中央Assignment、Agent Execution Lease、Supervisor负责执行。新Vue只读写原同源Session/API，不取得执行权。

最终目标为完整独立 Vue 3 / TS / Vite / Router / Pinia / Element Plus，逐步退役旧前端；当前同一frontend工程保留库构建并新增独立 `/app/#/projects/{projectId}/algorithms`，原 `/` 仍可用。新应用不加载app.js、不调用window.setPage、不移入旧DOM表单。其他工作台暂以整页交给唯一原Owner，不能宣称原生迁移完成。

## M2 已完成及接口

- 算法卡片：名称/ID、来源、行业类型、说明、当前版本、版本数、训练状态/可训练性、成功训练次数、当前mAP50、更新时间、外部产品/品目/状态；点击展开/收起不重读列表，选中项不在筛选页时仍保留独立版本详情区。
- 搜索名称/ID；来源、行业、类型、训练状态、仅可训练、多级官方品目叶子选择；组合、标签移除、重置、分页；URL为当前条件，sessionStorage按项目保存重入条件，不跨项目混用。
- 综合/最近更新/训练次数/mAP50全局排序：新 `library_view=true&asset_view=true&summary_only=true` 的v12 GET在SQL过滤排序后LIMIT/OFFSET，新App显式请求10、服务端最大50；HTTP未带page_size仍保留v12原20默认。旧asset_view的status及原默认响应行为不改，新训练语义使用training_state，浏览器不拉全算法或全历史。
- 统计从 `_training_history_context` 一次读取既有历史上下文，`_successful_training_counts`保持成功/证据/去重口径，Durable状态覆盖旧job状态；综合用旧activeJob集合，训练筛选沿原provider集合。它们存在不同的原状态集合，未擅自合并。没有新统计存储/任务权威。
- 当前指标按精确current_version_id关联，不把最新创建版本当当前；保留原指标字段优先序、比例/百分数转换，缺失/布尔/非数值不伪造0，真实0保留。
- 普通详情复用原basic_only，外部主数据只读；补充产品/品目/分析ID、同步时间/摘要等只读字段；写后GET核验、局部更新。
- 历史版本分页、当前指针、训练任务关联、配置/指标/血缘与登记产物详情；版本只可编辑原API允许的remark，版本号不变。PUT新增asset_view=true只返回确认，原默认响应不改，再用身份验证的GET核对；备注返回业务原文，不把脱敏显示值写回。
- 新建/编辑/版本备注共用原按项目sessionStorage待核格式，版本操作增versionId与remark；写前记录，确认拒绝或GET一致才清除。未知结果跨刷新/重入阻止重复写；没有创建回执ID则人工核对ID后GET，不按名字猜测。仅覆盖本标签页会话，不提供跨设备/跨会话后端幂等。
- 原Owner整页动作：训练、算法/版本报告、已有独立评测、溯源、转换、授权下载、交付、算法/版本删除、回退。先GET核验项目/算法/版本，再进入原确认；回退仍由原Owner提交expected_current_version_id并执行引用保护。外部算法删除/主数据编辑禁用；版本退役限制准确保留EXTERNAL + CHANG_LIAN，未扩大到其他提供方。交付待清理状态拦截，下载标记仅代表原stored_path记录，真实文件由下载API核验。
- 外部同步去原“平台对接”页，不自动触发同步。旧页保留“返回新版算法库”，刷新不重放交接动作。旧canonical项目限制不变，不伪造项目切换。

## 必要验证与 CI

本地 Node24.21.0 / Python3.12 / Chrome：

- `python -m pytest tests/api/test_model_asset_views.py -q`：初始5项通过；新增备注用例后仅`-k library`3项通过、3项未选。后续只对补充只读字段/原文备注分别补测受影响项，均通过。覆盖25个算法全局分页/排序、当前与较新版本区分、品目/状态组合、一次历史读取、旧asset响应兼容、真实备注PUT/GET与版本身份不变；不调用全算法hydration。
- `node --test tests/frontend/vue-app-handoff.test.mjs`：23/23，覆盖真实函数分发、项目/版本身份、外部限制、回退目标、清理状态、下载及缺Owner失败。未实际删除训练/模型或调用外部发布。
- `node node_modules/@playwright/test/cli.js test tests/app-shell.spec.ts --grep "independent cards|unknown algorithm writes|library filters"`（frontend目录）：M1 CRUD及未知恢复2项通过；M2单项修正ElementPlus选中标签的定位后通过。最终M2单项5.0秒含启动，含无列表重读、精确参数、备注核验、刷新重置与外部禁用。未全量跑Playwright。
- `node frontend/node_modules/vue-tsc/bin/vue-tsc.js --noEmit -p frontend/tsconfig.json`；`npm run build --prefix frontend`（双构建）及后续受影响SPA构建：通过；旧30、新6资源闭包。原Node缓存键失败用例2/2通过；语法、Python编译与`git diff --check`通过。构建大chunk警告仍存在，不冒称首屏性能验收。
- 新最终SHA只查询一次现有Actions；未完成时CI_PENDING，不新增Workflow/Job、不手动重跑、不持续等待。正式官方制品下载、现场离线安装、生产/GPU及真实删除/回退/外部交付端到端本轮未验。

## 未完成、实际风险与下一步

|项目|影响/优先级|下一步与确认边界|
|---|---|---|
|训练/评测/转换/交付等仍LEGACY_BRIDGE|尚非全平台Vue原生，P1|GPT复核M2后建议M3完整训练创建/标签选材/全参数/准备取消/报告；先按矩阵定位，不重审全仓，不缩减模式或默认值|
|精确历史统计仍有历史规模成本|每请求一次既有历史上下文，不逐卡扫描；SQL卡片/版本输出有界，但全历史聚合不是固定成本，P2|若真实数据证明慢，后续专项设计正式Owner上的增量投影，不能用窗口估计或新计数真相替代|
|旧canonical项目限制|非canonical旧项目交接会明确拒绝，P2|保留原政策，改变项目策略先确认|
|初始共享JS约1.08MB未压缩|首次下载成本，尚无生产P95，P2|后续有实测再按需拆包，不本轮扩大性能架构|
|待核保护只在当前标签页会话内|无ID/记录改变时须人工核对|保持明确提示，不自动重发、不过期解除保护；后端幂等另行批准|

算法库列表/版本页面开发FUNCTIONAL_COMPLETE、验收CI_PENDING；其他业务域NOT_STARTED或原试点覆盖，均不冒称ACCEPTED。原 `/` 可回退，新SPA尚不接管默认入口。保留三份原未提交Payload设计、VERSION42.24.592及所有训练/GT/lease/attempt/fencing/CAS/不可变Payload/执行锚点/删除/发布安全；不操作A800/4070/生产，不强推/合并/Release，不自动开始M3。

实际协作：gpt-6.1-sol有界核对旧动作并实现受控交接、只读复核SQL；gpt-6.2-sol实现指定Vue/API类型文件。主模型决定语义/事务边界，独立审查实际Diff，修正外部限制、当前版本/只读详情/备注原文及待核行为，统一验证、Git和交付。

## 按需必读

- [功能/API迁移矩阵与历史阶段](VUE_M0_FUNCTION_API_MATRIX_20261118.md)
- [功能保留与差异](EXISTING_FEATURE_PRESERVATION.md)
- [整体技术架构/历史实施](../TECH_FOUNDATION_P2_20261117.md)
- [原前端Owner地图](../FRONTEND_OWNER_MAP_V42_25.md)
- [专业组件复用合同](../FRONTEND_THIRD_PARTY_REUSE_POLICY.md)
- [Payload协议与边界](P2B_4A_2B_CONTINUOUS_DELIVERY_20261118.md)

## M2 CI收尾 / M3-A开始（2026-11-19）

起点e51c30c9：GPT核查50工作流48成功2失败。A修复4个资源测试文件的历史缓存硬编码，改为实际index版本的数字格式、三资源一致性与顺序检查（定向17通过）；首次预加载修正bootstrap资源/推荐被误判实时缓存的新鲜度，指定hard refresh浏览器1通过（16.5秒含服务启动），hydration合同15通过。后者缓存复用用例先执行真实prewarm再断言后续零请求，未削弱预加载。无timeout/默认参数变更。A提交后立即开始M3-A，不等CI，未宣称CI成功。三份原设计及VERSION保留。

## M3-A 原生训练创建（2026-11-19 当前）

阶段SHA：A `3e8e229185c0cc802f1216e24aab243074dec14a`（缓存合同/首次预加载）与 `d635fd1f7cdbea3e741b6d7df10dc18bb24d65f2`（严格点分数字断言）均已先推送；然后实施B，代码 `07b98d236f8dc3b45856c945938e72f98d64e8d8`。最后仅更新接续文档/矩阵/保护台账与AGENTS阶段说明，最终HEAD为包含这些文档的提交，完整SHA和一次CI快照见交付消息。A/B的CI尚未本轮终验，不能继承其他SHA成功。

入口 `/app/#/projects/{projectId}/training/create?algorithm={id}`；可从原生算法卡片“训练”或“训练任务”桥接页的原生创建入口进入。不加载app.js/main.mjs、不移入旧表单DOM。新增src/app/TrainingCreate.vue、TrainingMaterials.vue、training-api.ts及类型声明；原views/TrainingCreate.vue和TrainingMaterialPicker.vue保留服务旧试点，不冒称它们已原生化。Task列表/执行/恢复/完整报告仍LEGACY_BRIDGE。

- 普通首次/当前版本迭代创建、分页搜索算法；四种训练模式、母模型、设备/资源/profile、优先级、精度、Epochs/imgsz/Batch/Workers、学习率与优化器、增强/早停/评测等全部原参数、自动转换选项和任务级robustness配置。版本与模型归属由正式API决定，迭代仍锁定当前版本/引擎编辑。
- 将旧baseCfg428原样提取为trainingConfigurationDefaults纯函数，旧表单通过原PlatformCore命名空间调用相同工厂；曾用git旧工厂与新返回对象严格比较，完全相同。复用既有createTrainingDraft、trainingInheritedDefaults、trainingModePreset、buildTrainingStartPayload、trainingDraftToRequest，未创造新训练默认值。缓存仅数字版本42.25.628，VERSION42.24.592不改。
- 素材v62服务端40条分页，图片lazy、标签/标注状态过滤，跨页Set选择，按项目+算法session草稿保存IDs/冻结引用/资源配置。显式选择沿API上限2000，冻结Train走selection-reference，22,015张例中只传引用；请求ID同范围重试保留，成员查询每批≤100；Test与训练范围重叠阻断。
- 选择确认与创建前复核五项revision；只取正式selection-summary正样本标签，未知GT/候选框不变成训练标签。Train/Val/Test原默认随机20/20及独立Test规则保持，切换模式复用canonical归一化；历史复用、可信固定Test基准和输入冻结交给原服务。
- 正式素材诊断、服务端RESOLVE_SELECTION+二次人工确认排除，复用removeResolvedTrainingMaterials保留原Train/Test范围、排除IDs和证据修订，不改素材库/GT；泄漏不以快捷排除掩盖。显式负样本预览/人工proof确认；冻结范围不误用仅支持显式IDs的负样本计划，必须明确同意后台核验；显式范围仍先检查硬GT/重复冲突。
- 正式POST `/api/v12/projects/{p}/train/start`，先生成并保存train_随机身份，最终预览后草稿变化使确认失效；正式准入后再写。回执 `training-create-pending:{p}` 存储失败不POST；明确拒绝清除，IN_PROGRESS/5xx/丢包/非法回执保留，刷新后只GET `/api/v62/projects/{p}/tasks/{t}?reader_view=true` 核验项目/任务/算法身份，不自动重发。后端TaskRepository/Worker/调度/freeze/Payload均未改。
- 成功后保留正式task_id并提供原训练任务入口。算法/项目切换会重建页面及取消读请求，提交回执按原项目保留。

验证命令与结果（本机隔离或HTTP夹具，不是生产训练）：

1. A四个资源合同测试文件：17通过；hydration合同15通过；指定 `tests/browser/training-create-first-open.spec.mjs --grep "hard refresh algorithm list prewarms"` 1通过，提取默认工厂后补测1通过（11.6秒含启动）。没有提高timeout或修改默认参数。
2. `node --test tests/frontend/native-training-create.test.mjs`：7通过，覆盖正式body/身份、刷新未知GET恢复、资源/草稿变化、22,015引用、存储失败、硬GT冲突、权限拒绝/IN_PROGRESS、审计排除及过期证据。
3. 原纯草稿/提交合同85通过；复用的training-material-summary-runtime仅排除/跨页相关5通过。未跑全部Node测试。
4. `python -m pytest tests/api/test_training_material_selection_summary_api.py -q -k "opt_in_selection_validation or summary_only_avoids or accepts_final_training_submit_payload or resolves_current_scope" --disable-warnings`：4通过，10未选；临时FastAPI/SQLite，不是真实GPU任务。
5. 原生Chrome `frontend/tests/native-training.spec.ts`：1通过（4.4秒含启动），跨两页选材、正式标签、完整默认body、最终确认、正式Task回执；断言不加载旧app.js/main.mjs。首次仅因ElementPlus隐藏input定位失败，改点其实际可见label并保留checked断言，未放宽等待。
6. Vue类型、双Vite构建（旧30、新8资源闭包）、JS语法、git diff --check通过。共享大chunk警告仍在，未声称首屏性能专项完成。没有全仓pytest/完整Playwright，也没有真实GPU训练、生产数据、A800或4070操作。

验收边界：普通原生创建/选择/配置/提交开发完成，CI_PENDING。固定基准、负样本和robustness手工子集已接入原合同，但未逐组合进行浏览器端到端穷举；等待CI和GPT复核。已确认评测决策带来源身份的继续训练/反馈补数入口仍在原评测Owner，不能把它们改造成无来源普通创建；全局robustness默认策略编辑仍保留在原完整训练表单，未新建全局配置Owner。本轮未迁移任务列表/执行恢复/完整报告，也未验证真实Worker训练结果。

下一阶段：先按最终SHA处理已知CI失败（若有）；GPT审计通过后M3-B只做训练任务列表、队列/状态/取消/日志与原Task读取合同，不重写执行器。M3-C再处理完整报告和评测决策入口。保留三份原未提交设计、唯一分支、VERSION、全部冻结/GT/lease/attempt/fencing安全，不自动扩展。

实际分工：gpt-6.1-sol做受影响测试、原生UI与素材控件；gpt-6.2-sol做有界API合同定位和适配器；主模型独立检查实际Diff、修正身份/缓存/回执/准入/快照与默认值边界、测试并统一Git。无代理推送/部署。

Task reader_view若因证据缺失/大小限制不能提供算法身份，原生回查保留待核状态，不把普通HTTP成功当作身份确认，也不自动重发；需在原任务工作台核对证据后专项处理。

## M3-A 冻结请求审计修复

基线 37ea27a95bb3319512edb7198824592d0d990ce0。TrainingMaterials 使用 getRandomValues、UUIDv4 版本位及 RFC4122 variant 位，保留同范围失败重试身份。明确清除选择后可开始下一次冻结。隔离 FastAPI 正式冻结与同请求回执复用、selection-summary 验证 1 项通过。Chrome 夹具验证标准 UUID、失败重试、刷新恢复和 22,015 张训练仅提交引用，1 项通过。训练参数、GT、角色隔离及未知任务 GET 合同沿已有实现。CI 异步验收。

## M3-B 原生训练任务

开始基线为 `37ea27a95bb3319512edb7198824592d0d990ce0`。M3-A 冻结整改单独推送 `f71aae79260052fc26cdf399cea49416076934a9`，随后交付 M3-B。最终精确 SHA 和一次 GitHub Actions 快照见交付消息，可用 `git rev-parse HEAD` 核对包含本段的提交。

- `/app/#/projects/{projectId}/training/tasks` 接管新 SPA 的“训练任务”，创建成功可直接打开相应任务。通过 URL 保存搜索、持久状态、类型、当前游标与详情。以 v62 Task reader_view 每页最多 20 条查询，详情不重读列表。TaskRepository 提供有效状态和进度，100% 不推断终态。准备与正式任务通过原有任务身份关联，项目/类型校验在现有只读路由内执行。
- 详情显示阶段、起止时间、资源键、等待原因、Worker、执行记录和失败信息。读取不可变 Payload 由原 SHA256 校验读取器完成，继续执行列表 32 KiB 与详情 512 KiB 上限。训练日志复用原日志 GET，只显示有界文本。准备任务经关联入口进入正式训练日志。列表、详情及日志手动刷新，复用读取取消机制，无额外轮询器。
- 停止与恢复属于 LEGACY_BRIDGE。整页交接核验项目、Task ID、类型及停机准入，再由原 stopTrain428 或 openTrainingRecoveryDetail 执行原确认、恢复门禁和回执。新页不将取消请求当作安全停止。暂停、继续、提权和历史记录管理保留在原完整任务页。报告仍由原工作台承担。
- 局部验证：冻结 API 1 项及 Chrome 1 项，任务读 API/不可变读取 2 项，交接 Node 24 项，原生任务 Chrome 1 项，Vue 类型与双构建、JS/Python 语法与 diff 检查。浏览器业务请求使用隔离夹具，未运行实际停止、恢复或 GPU 训练。
- 下一阶段 M3-C 在独立审计后迁移训练报告、指标与有来源评测决策入口。训练执行、GT、租约、调度、Payload 发布、数据库 Schema 与 VERSION 合同沿原 Owner。三份未提交设计文档继续保留。

- M3-A 的 GitHub Actions 快照为 22 成功、1 失败。前端失败来自三处旧数字缓存断言、Node 用例早于 Vue 依赖安装，以及旧训练弹窗的 1920×1080 滚轮用例。已补齐前三处断言的版本格式及一致性检查并调整原工作流安装顺序，定向 Node 18 项通过，YAML 解析通过。旧弹窗用例本地 1 项通过，CI 复现差异仍待最终 SHA 验证。

模型分工。GPT-6.1 Terra（Low）实现原生任务页初稿。GPT-6.2 Sol 负责 UUID 修复、读取与旧操作身份边界、整合、审查、定向验证及 Git。当前运行环境未提供 GPT-6 Luna。

## M3-C 原生训练报告与独立评测

- 任务列表、任务详情、历史版本及版本详情可打开报告。任务 ID 或算法与版本 ID 保存在正式路由，返回仅接受同项目的训练列表或算法库路由，保留 URL 筛选、版本页及详情身份。报告内容每次从 API 读取。
- v44 `report?reader_view=true` 保持 100 条历史一页，独立显示 Val、Test、最佳和最终 Epoch、实际参数、完成原因及质量告警。配置使用既有 SHA256 核验和 512 KiB 展示边界。无任务绑定的旧版本仅展示已保存的版本证据。现有离线 ECharts 在首次打开有数据的曲线区域时模块化加载，切页和离开时释放图表及观察器。
- v12 分段评测和对比使用原版本身份与可比性规则，类别、样本和对比每页 20 条。样本预览使用同源历史证据端点，同时核验冻结评测 ID、图片 ID 与 SHA256。缺少身份时明确标记记录限制。原工作台仍处理 GT/预测的交互叠加、深度诊断、继续训练、困难样本挖掘和反馈补数。交接在旧页面加载后复核已知评测 ID，原 Owner 继续维护决策、快照和回执。
- Windows Node Agent CI **UNRESOLVED**。运行 `44450248821` 的 Windows Job `135312124779` 日志为 860 passed、1 failed、7 skipped。失败断言只打印 FAILED，没有 `outcome.error` 或进程诊断。本机定向用例通过。该测试直接构造 deployment lease，走下载和校验，不调用 M3-B 改动的 `read_payload_version(max_bytes=…)`。新增原样断言失败时显示错误原因，待同类 Runner 给出证据。
- 本地验证为报告/评测投影与 API（含 Windows 单项）20 项、旧入口和静态合同 Node 28 项、Chrome 2 项，以及 SPA 类型检查、双构建、离线闭包、Python 编译和 Diff 检查。没有提交实际训练、评测或发布任务。CI 异步验收。
- 下一步先独立审计本批导航、冻结证据及旧操作边界，按新 SHA 判断 Windows 回归。如需迁移评测决策写操作，先核对原 decision、benchmark、candidate set 和回执合同。

### M3-C 独立审计整改

- 审计基线 `d822ec1f4e01a90bbbb841f1b24506069a25f1d5`。Windows PR Run `44457940238` 的合同 Job `135337448930` 报 `NoSuchProcess`。本地强制子进程在身份采样前退出，复现于 `launch_process()` 的 `psutil.Process(pid)`。Windows 现由 Popen 持有的原始进程句柄读取内核创建时间，POSIX 和后续 PID、创建时间、命令摘要三项核验沿用原逻辑。
- Frontend Run `44457931106` 的 Job `135337505431` 制品 `14499331406` 显示 POST 和读取均返回目标配置，失败画面仍在等待列表渲染。用例现在等待目标行出现，再清空内存缓存验证原编辑回退。模型配置业务代码保留。
- v44 报告将请求配置、实际执行参数和来源未标注的历史参数分别呈现，缺失显示未提供，0 保留。旧报告和评测工作台返回新版时恢复同项目算法筛选、分页与已核验的版本详情。交接动作仍由原 Owner 一次性消费。现有冻结图片端点的评测 ID、图片 ID、Snapshot 归属及内容摘要校验保留。
- 本轮完成定向本地验证。发布与验收以交付消息中的最终 SHA 和 Actions 快照为准。M3-C 待复审和 CI 验收，不启动 M4。

## M4-A1 原生素材库

- `/app/#/projects/{projectId}/materials` 接入“素材库”菜单，复用 MaterialLibrary、MaterialPreview、v61 分页和原标注详情。列表每页 48 张，使用缩略图和有界框预览，详情按需读取。使用记录沿用 v62 的只读 history 查询。
- URL 保存筛选、页码、布局及详情。浏览器会话按账号和项目保存显式选中的 ID，过滤或翻页保留选择，可逐项移除或清空。实际批量治理在原工作台确认范围。
- 图片上传、ZIP 数据集导入、人工标注、AI 预标注、清洗、负样本池、标签管理、批量治理和删除审核保留 `LEGACY_BRIDGE`。单素材标注进入前核对项目和素材身份。返回新版时恢复浏览 URL 与项目会话选择。
- 后续采用项目公共负样本池及分类，训练使用仍须核验目标标签、正式 GT、处理状态及人工确认凭证。历史算法关联表继续保留。ZIP 文件夹归集、标注映射、Train/Val/Test 的执行核验与训练负样本选材属于后续阶段。
- 本阶段功能为 `FUNCTIONAL_COMPLETE`，现场和生产验收另行核实。停止在 M4-A1，等待 GPT 独立复审。

### M4-A1 独立审计整改

- 基线 `e41db45e` 的 Actions 为 42 项成功、1 项失败。前端 Job 的 5 项失败来自启动快照新增的项目参数及其 `URLSearchParams` 依赖。原启动请求已恢复，服务端继续决定旧页当前项目。Job 在单元测试失败后跳过构建，制品上传随之失败。
- 旧工作台当前项目与请求项目不一致时，素材交接明确拒绝。当前交接只支持服务端已选中的项目。主动打开操作需要原入口就绪，缺失时提示错误并保留新版返回链接。
- 本地验证覆盖三个启动测试文件、素材交接、原生及试点素材浏览与离线构建。最终 CI 状态以交付消息的准确 SHA 为准。

## M4-B1 项目公共负样本池

- 素材库进入项目公共池，支持分页搜索、分类和审核状态筛选、入池、替换分类和移出。成员写入采用 `negative_pool.members.v2`，复用现有事务修订号和回执表，按项目与操作身份查询未知结果。原算法级 v1 及历史关联保留。
- 新训练选材的公共池过滤使用项目成员表和分类。算法仍用于训练标签、版本、历史策略与准入。一批待移出素材如仍有历史算法关联，事务拒绝整批，保留关联和成员。
- 原生训练草稿分别保存正负样本组。显式选择去重后交给原准入。有范围引用时，现有冻结服务校验来源后生成一个 Train 引用。负样本筛选冻结只纳入当前目标下已确认的负样本。原人工确认端点仍核验身份、证据和确认摘要，正式 GT 由原 Owner 维护。
- 独立 Test 可按公共池筛选，仍执行原准入。报告只对可核验且在读取边界内的冻结快照展示正负样本分布。隔离准备夹具验证角色计数、标签文件及原 GT，实际训练和生产待现场确认。
- 本地定向验证覆盖普通池和历史回执、正式确认后的引用重绑、浏览器失联恢复、训练正负样本的两种选择顺序，以及两个 Vue 构建的离线资源。隔离夹具从冻结快照读得 Train 正 1 / 负 1、Val 正 1 / 负 1、Test 正 1 / 负 0，负样本标签文件为空。CI 以本轮交付中的远端 SHA 为准。
- 独立复审先核对真实任务准备证据及兼容边界。M4-C 的 ZIP 划分继续等待独立安排，保持现有 ZIP 上传、确认与导入 Owner。
- 独立审计整改以 `71e9531b229d5bbb70d97b585bdaa9b1c9b3c348` 为基线。冻结合并按账号、项目和算法保存最近一笔 UUIDv4，完整范围及五类修订一致时通过原服务端冻结接口重试。公共池回执按已验证账号和项目恢复，项目切换重新挂载并取消旧读取。旧项目级缓存键因无账号归属不自动恢复。
- 独立审计整改本地通过 2 项 Python 定向用例及 6 项 Chrome 用例，覆盖同范围重试、改范围冲突、过期证据拒绝、账号隔离和项目切换。Vue 类型检查及新旧构建离线闭包通过。新 SHA 的 CI 以交付快照为准。


## M4-C1 ZIP 文件夹归集与标签确认

- 基线 `7f0a01771abd12d2e37919f13efa33481c71d871`。SPA 素材库沿用旧工作台 v19 ZIP 入口。新版普通上传明确启用文件夹确认，未启用的旧客户端、历史任务及旧算法池入口保留原合同。
- `GET /api/v19/projects/{project_id}/import/jobs/{job_id}/folders` 分页返回真实图片目录、用途建议和标注汇总。识别完整中英文目录名。未知、术语需复核及冲突目录等待用户确认。确认同时复用原外部标签映射。外部类别或来源路径有冲突时需修正或拆包。
- 原 job.json 冻结实际 ZIP SHA256、扫描清单摘要、项目、任务、选择范围、文件夹规则和外部映射。正式素材内 `zip_folder_source` 保存完整来源路径、用途、摘要与归集状态。该证据随 MaterialRepository 保留，新版来源用途不写成旧 `split`。成功解析节点直接提交素材 ID 的来源证据，包含 COCO/VOC 未引用原图分支。
- 目标标签只写待标注意图。已入库外部 GT 保留原映射与正式标注权威。负样本直接进入项目公共池，分类和素材归集状态在同一事务提交。失败回执保留待归集范围，可通过原任务重试，或者在素材治理中处理。运行状态异常或归集分类已失效时应先核验任务或修复分类。正式训练、GPU 和生产仍待现场验证。
- M4-C2 需先为 `platform_core/training_splits.py` 的 `SplitRequest` 和 `build_split_manifest()` 设计明确的固定 Val 及跨角色冲突合同，再衔接 `platform_core/remote_training_tasks.py` 的 `_freeze_request_contract()` 与 `platform_core/training_tasks.py` 的 `resolve_training_input_freeze()`。用途意图仅作为来源证据，正式 GT 和隔离准入仍由现有 Owner 校验。
- 定向验证通过 ZIP API 与分类 Python 用例 23 项、ZIP Node 53 项、Chrome ZIP 路径 41 项，以及 Vue 类型、构建和离线资源核验。以交付消息记录最终提交 SHA 与对应 CI。


## M4-C2 按 ZIP 来源固定训练划分

- 基线 `535ec5497245ecea3ad43e05a1b6120c66e40209`。独立 Vue 训练创建页新增 `fixed_zip_train_val_test`，携带显式 Validation 引用和两个空随机比例。旧随机划分与独立 Test 保留默认行为。
- v62 选材接口分页列出具有持久化 C1 素材来源的 ZIP。预览从 MaterialRepository 和 AnnotationRepository 读取真实用途中已入库的成员，排除未指定，显示资格和泄漏问题。三组引用用同一确认 UUID 派生三个稳定身份，复用原选择清单的角色、修订、配额及摘要核验。草稿、冻结请求和待核验创建记录按登录账号、项目及算法隔离。旧浏览器记录因缺少账号归属不自动恢复。
- `/train/start` 校验来源、完整引用与组合限制。原 TrainingPrepare 在队列后复核引用、正式 GT、源内容身份和历史隔离，任一固定成员失效时拒绝整批。固定 Val/Test 使用正式评测 GT；Train 可使用原任务级确认。固定模式拒绝 Benchmark 复用、补数据、样本上限和会增加成员的颜色增强。
- `SplitRequest.validation_image_ids` 和 `build_split_manifest()` 保留三组固定成员，阻断 ID、内容、来源和派生关系的跨组重叠，同角色内容重复也拒绝。冻结可选字段绑定角色、来源清单摘要及原 GT，历史冻结摘要兼容。中央、Node Agent、远程结果和使用索引维护共用固定输入重放合同。
- 实际打包输出 Train/Val/Test 各自图片目录，Test 标签留在独立评测真值目录，未写进训练 YAML。报告核验冻结摘要和快照后显示实际数量及来源规则，超出摘要读取预算时明确显示证据不可用。
- 隔离验证覆盖实际 v19 导入到 v12 任务请求、中央准备、不可变冻结、精确目录、负样本空标签、Test 隔离、使用记录和只读报告。未执行真实 epochs 或 A800/4070 验收。CI 以交付消息所列准确 SHA 为准，后续等待独立复审。
- 本地通过训练核心、引用、报告、历史和准备定向 Python 用例，以及真实 ZIP 创建请求、Node Agent 冻结重放和远程结果验证。前端 41 项 Node、7 项 Chrome、Vue 类型检查和离线构建通过。

## M4-D0 AI 标注与审核安全加固

- 基线 `a4f9b4e40dd4d2522dd0a90f520119c8f21c8edf`，开发状态 `M4-D0_IMPLEMENTED`。本节所在唯一 M4-D0 提交的完整 SHA 与 Actions 快照见交付消息。
- 部分 GT 恢复、逐图补审、负样本转池和撤销复用各自正式 Owner。旧工作台与 Vue 审核投影共用选择 Owner 和服务端资格。正式 GT、训练及任务运行边界见[审核工作台](../AI_REVIEW_WORKBENCH_2026_11_06.md#m4-d0-审核数据恢复与操作范围)。
- 本地验证包括隔离 GT/转池中断、外部 GT 修改、选择排除和跨操作者拒绝；运行与实际改动相关的 Node 校验、Vue 双构建和 Python 编译。相关现有 GitHub Actions 异步验收。未操作生产或启动真实推理。
- 下一步仅复核本次准确 SHA 的 AI Annotation Recovery 与 Frontend Runtime Stabilization，按证据处理相关失败，独立复审完成后再安排 M4-D1。


## M4-D1-B 原生 AI 审核只读试点

基线 `fb9f66ac202876196d1077ff3a870798b69606b1`，该基线 22 项 Actions 成功。D1-B 试点地址为 `/app/#/projects/:projectId/ai/tasks/:taskId/review`。经现有 Session、项目列表和 v60 任务详情核验后，单一 Pinia Store 读取每页 24 张候选。切换范围或离页取消请求；切图同时取消原图详情和诊断读取。原工作台继续承接编辑、采用、拒绝、冻结、消歧、正式入库、转池、撤销和回执恢复。

新页面使用 v61 正式素材读取和既有候选框预览组件。验证使用隔离 Chrome 夹具，覆盖任务身份、20k 总量下的有界分页、图片和诊断按需读取、三个指定视口、原入口回退及读取取消。Vue 类型检查、独立 SPA 构建及离线资源检查见本阶段交付记录。准确提交 SHA 及 Actions 快照见交付消息；独立架构验收后再安排 D1-C。


## M4-D1-C 原生 AI 单图候选草稿

基线 `e0f1761187e6c8c3b4e0bde3259101dae1fbc161`，22 个基线 Actions 成功。审核试点使用相同显式路径。当前单图编辑复用 `AnnotationEditor.vue`、原 Annotorious 3.9.5 内核及正式项目标签。编辑会话记录未确认请求及其原始请求体，按账号、项目、任务、图片隔离。在 v60 草稿 PUT 中原样重放，已有 CandidateStore 完成 CAS、幂等和持久化。确认保存后重读候选及当前分页；版本冲突保留本地编辑，用户确认后采用服务端草稿。

图像取 v61 正式原图，交互与图像共享原图像素坐标。浏览器按 EXIF 显示；历史服务端尺寸与实际显示方向或尺寸不一致时，本页阻止编辑。完整处理该类素材需另行对齐服务端原图坐标合同。独立验收前仍从原入口执行正式采用、GT 入库、批量审核、转池、消歧、撤销及回执流程。准确 SHA 与 Actions 快照见交付消息。D1-D 需独立审计及后续授权。


### M4-D1-C1 草稿恢复收口

基线 `9c0bdd77b091f7e770cf2345eb154063e595c49e` 的 22 项 Actions 均成功。C1 为已有会话恢复记录校验身份、原请求和框数据，兼容同一作用域存储键中原有的未确认记录。原请求未核验时，即使工作副本与服务端一致也触发离开保护。收到成功回执后仅重读服务端，读取失败时保留已确认标记及重读入口。跨作用域取消请求时继续保留未确认身份。无效记录保留，不能进入编辑器或发送请求。

隔离 Chrome 对真实 v60 接口验证响应丢失、原请求重放、确认后重读失败、无本地差异仍提示离开、身份错配记录拒绝、409 保护和正式 GT 保持原样。C1 独立提交；准确 SHA 的 CI 通过前暂停 D1-D1，继续由原工作台提供采用与拒绝。


### M4-D1-D1A 单图审核决定合同

基线 `a7048c781c3b982d687c9b698c4f70d747359bf7` 的 22 项 Actions 均成功。原 v60 decisions 路由新增显式 `single_candidate=true`。调用必须给一张候选、稳定 `request_id` 和权威 `review_revision`，关闭两种未提及处理和正式入库开关，且不提交框或全局映射。旧请求不含该开关时保持原行为和历史回执摘要。

单图资格、标签和逐图范围核对后，在 CandidateStore 同一 SQLite 写事务中完成候选、修订和 `review_events` 持久证据。回执查询按原项目、任务、操作者、请求摘要和单图结果匹配。缺少可信事件时保持 pending，不从后续 accepted 状态推断。拒绝不声明审核范围；逐图补审采用需要显式冻结范围；未人工解歧不得采用。

实际验证比较了未选候选数据库行、正式 GT 内容和版本，并验证回执写入前后的中断、同号重放、修订冲突及旧批量、正式入库和草稿合同。A 阶段准确提交 `d4d0be1086b0f73a74546c46712cbbbde307ad68` 的 Push 26 成功、1 失败，PR 21 成功。两个 AI Annotation Recovery 批次、Material Annotation Atomicity 和 Frontend Runtime Stabilization 均成功。ZIP Import Durable Runtime 的 `real-chrome-refresh` 在 `zip-import-refresh-recovery.spec.mjs:440` 等待第二个 v19 ZIP 队列项失败，原单项在本地复跑通过。A 的改动触及 v60 与 CandidateStore，目前没有因果证据指向 A。按修正放行规则继续 B，保留 GitHub 失败记录。[ZIP 工作流](https://github.com/jorsamj/aixunlianpingtai/actions/runs/44670825120)

### M4-D1-D1B 原生单图采用和拒绝

沿用 `/app/#/projects/:projectId/ai/tasks/:taskId/review`。Pinia 从候选详情保留权威 `review_revision`，操作前复读同一候选以核对显示快照。POST 只包含单图及明确人工选择的冻结补审范围，关闭正式入库和未提及处理开关。按账号、项目、任务、图片隔离单图决定回执。未知结果仅查原请求，404 和 202 继续保留，409 刷新候选后等待用户作下一次决定。已完成回执遇到读回失败时重读详情和当前页统计，保留筛选和检查图。

现有 Frontend Runtime Stabilization 的真实入口 Job 复用该 SHA 已构建的资源运行单图决定与草稿 Chrome 用例。本地验证、准确 SHA 和 CI 快照见阶段交付。跨页冻结、批量决定、批量消歧、正式 GT 入库、转池和撤销继续由原工作台提供，原菜单入口保留。D1-D1B 分页收口基线 `dbfd4b60134f83be3b99bf532d27492cbf0274a2` 的 22 项 Actions 均成功。

### M4-D1-D2A 跨页选择与冻结

原生工作台支持显式跨页选择和 `gt` 服务端筛选快照。显式状态只保存所选 ID；冻结状态只保存数量、资格排除、快照身份和手动排除 ID。每页至多读取 24 张，使用 `selection_member` 显示成员资格。修订不一致、快照过期或找不到时丢弃冻结并要求重新选择；旧工作台需重新选择。已有真实 Chrome Job 验证跨页、空快照、身份隔离和草稿回归。D2B 的正式 GT 提交协议待独立设计。

## 2026-11-21 接续入口（C2-B 与性能阶段）

- 最新已推送 HEAD 见 `git log -1`；本阶段关键提交：`43aaa14e`（封存恢复必须幂等重放证明）、`6134bfb5`（真实批量 GT 回执/坐标/批次证据与 Worker 日志）、`b74766b9`（标签编辑仅刷新标签）。
- 真实浏览器批量证据：`tests/browser/real-bulk-formal.spec.mjs` + `tests/browser/helpers/bulk_review_worker.py`（隔离 uvicorn + 独立测试 Worker 进程，205→201 三批、跨页排除 4 张、第二笔 4 张）。
- 仍未验证：生产 Worker 监督/重启/租约重领、真实 20 万图片与存储 I/O、生产 P95、FTS5 搜索方案。

## 2026-11-21 性能与恢复分类收口（本阶段）

- C2-B 恢复证明：只有 409 摘要冲突进入 `bulkConflict`；503/超时/网络失败进入未知锁定态，保留原 request_id 与 execution_attempted。
- legacy GT：空 `annotations/` 目录不再逐图 `is_file`；隔离 20 万合成、无持久 GT 下 `/projects` 4.65s→1.75s，`/datasets` 6.5s→3.63s，`/images` 仍约 2.15s/106MB。
- 标签：正式标签页 Owner 为 `renderLabelManagement414` / `saveLabel414` / `refreshLabels414`，已具备局部刷新；`b74766b9` 的 `refreshLabelsOnly` 属历史路径，本阶段仅补项目切换与失败保护。
- 未实施：`/images` 有界化、`/datasets` 聚合重构、FTS5、生产 Worker 生命周期验收。

## 2026-11-25 P0-01C 最终定向收口

实现 SHA：`b8c61ec6d0218ee1958aee82ec9aeafec015b9e7`（起点 `8d2c7fe9486f547c6758491e8997f68959aa9707`）。开发 `FUNCTIONAL_COMPLETE` / 验收 `CI_PENDING`；本机只做语法/静态/Git 核验，运行期和生产未验。中央单槽恢复绑定原节点、Assignment、attempt、worker、GPU/CPU、ProcessIdentity；Runner 未启动证明与身份未知分开，未知不得 finish；中央结算使用单一事务快照。测试合同与边界见 [本轮记录](P0_01C_FINAL_TARGETED_CLOSEOUT_20261125.md)。准确最终 SHA 与一次性 CI 快照见交付消息。无已知源码阻断，下一步交 GPT 独立审计；本轮到此停止。

## 2026-11-25 资源准入与安全 Requeue

P0-01C 已结束：用户独立核验基线 aaeebd06c608ab58b2317767dacff2351556606b 的 22 个 PR workflow 全部 SUCCESS。新实现 13a5cecf79d3ca677929e0f77c356cab19c56e0a 补齐资源规划→Agent 未启动证明→中央原子退回→原 Assignment 幂等回执→按节点等待/其他节点选择。保留原 TaskRuntime attempt、Owner、Hold 和 job.json 栅栏，无新 schema。开发 FUNCTIONAL_COMPLETE / 验收 CI_PENDING；本机仅源码/语法/静态/Git 检查通过，运行期/生产未验。准确最终 SHA 和一次性 CI 快照见交付消息。[合同、测试及网络未知边界](RESOURCE_ADMISSION_SAFE_REQUEUE_20261125.md)。完成后停止，交 GPT 独立审计。

## 2026-11-25 资源等待重启恢复与后端模块化

基线 21fb70de23c3be40006cb27579a031ca487abf60 的 22/22 PR workflow SUCCESS 为用户独立核验结论，P0-01C/准入不重做。A：dd8ee530924e79b87ed876d309b4dc0017d650bc，原 Coordinator 消费资源等待持久请求，先查旧 Assignment 回执，明确 404 才按原 lease/attempt 精确重放，未知保留证据；见[资源记录](RESOURCE_ADMISSION_SAFE_REQUEUE_20261125.md)。

B：da45ae7a46458cad0c8ce469f6083ae6c4613c21，算法库目录与版本生命周期 14 个接口和约 900 行业务/辅助逻辑迁到 Router/Contracts/Service，原 Repository/事务/锁/权限/Owner 保持。app.py 29,124→28,264 行，直接 HTTP 330→316+新 Router 14；静态有序合同逐项一致，运行时/OpenAPI 交 CI。新模块不 import app，不复制全局状态；原 bootstrap Owner、必要兼容入口保留。开发 FUNCTIONAL_COMPLETE / 验收 CI_PENDING，准确最终 SHA 和一次性 CI 快照见交付消息。[模块边界、证据、剩余域与依赖](BACKEND_ALGORITHM_CATALOG_MODULARIZATION_20261125.md)。本轮停止，交 GPT 独立审计，不自动扩展下一域。

## 2026-11-25 算法守卫收口与素材目录模块化

后续接续（2026-11-25）：基线已推进至 6111b541d617def129ac8ed51b1841782417ee8f（用户核验 22/22 SUCCESS）。本轮 A e3764889 完成素材成员/用途/状态及旧删除准入 8 接口迁移；B 完成标签 CRUD/引用/重映射/统一和人工标注读取/保存 10 接口及关联业务迁移。原 MaterialRepository、AnnotationRepository、GT write_annotation、数据集锁、标签锁和 material_batches 回执 Owner 保留。app.py 28,001→27,303 行、直接 HTTP 304→286，原序列与模型 AST 保持。相关源码守卫转向真实 Service/Contracts，未弱化断言。开发 FUNCTIONAL_COMPLETE / 验收 CI_PENDING；只做语法/AST/符号/Git 检查，运行期交既有 CI。B/最终实现 SHA 与一次性准确 CI 快照见交付消息及提交记录；详情见[模块化记录](BACKEND_ALGORITHM_CATALOG_MODULARIZATION_20261125.md)末节。下一边界是 AI 创建/清洗/审核的完整候选 CAS、冻结、GT 屏障和 C2-B 回执编排，本轮不拆散迁移；停止等待独立审计。

基线 c183ab3d49b82346ce2866468a92fd1bb4a2b8d3 开工一次查询：22 个 PR workflow，20 SUCCESS/2 FAILURE，无其他失败；资源恢复不重复整改。A：832e168d，两项实际静态守卫跟随算法 Router/Service，保留本地创建无外部授权、LOCAL 来源、原创建调用和标签合同。

B：327023ff399263e93b261c68cf08f5c534622bfc，完成素材浏览、数据集目录管理及只读标签/质量投影单元，12 接口迁到 material_catalog_api/contracts/service，原 MaterialRepository/AnnotationRepository、StorageManager、索引生命周期及数据集元数据访问器保持。删除/引用保护、标签写入/合并、人工 GT、AI 审核和既有 material_batches/Picker/负池留原 Owner，未声称全素材域完成。app.py 28,264→28,001 行；直接 HTTP 316→304+新 Router 12，有序静态合同与 13 个业务体比对一致。开发 FUNCTIONAL_COMPLETE / 验收 CI_PENDING；本机仅语法/定向静态/Git 检查，运行期交现有 CI。准确最终 SHA/一次性 CI 快照见交付消息，详见[模块化记录](BACKEND_ALGORITHM_CATALOG_MODULARIZATION_20261125.md)。本轮停止，交独立审计。

## 2026-11-25 路由合同、AI 审核与训练业务接续

基线 47b7900b4b1dffc9594b14bff9f7e392269d132b，用户核验 22 个 PR workflow 为 21 SUCCESS / 1 FAILURE。A f68fa3669609304cad0b2a48174d372bac814ef7：两处唯一性测试使用 FastAPI iter_route_contexts，有旧版扁平路由回退；唯一注册、真实 endpoint、OpenAPI、请求模型及私有审核字段断言保留。B 7044815c295777ab335da4526c0f16ba271ca423：AI 创建/查询/草稿/冻结/审核/正式入库/转池/C2-B 33 接口及清洗全生命周期 7 接口迁入两个业务模块。C/最终实现 SHA 见本节所在提交及交付消息：训练管理 11 接口、评测/对比/意见/难样本/补充数据冻结/算法报告 14 接口迁入 training_management 与 training_evaluation。

原 CandidateStore、AnnotationRepository、TaskRuntime、Worker、冻结、GT 屏障、幂等及取消对账 Owner 保留；无新任务体系或数据库。app.py 27,303→23,708 行、直接 HTTP 286→221；112 个业务/辅助函数及 19 个模型 AST、接口有序签名与两个同名选择模型绑定保持。旧守卫和故障注入定位至真实 Owner。开发 FUNCTIONAL_COMPLETE / 验收 CI_PENDING；仅语法/符号/AST/装配/Git 检查，运行期和新增 65 接口有效路由合同交既有 CI。前端、VERSION、AGENTS、四份保护文档和生产未动。剩余与验证边界见[模块记录](BACKEND_ALGORITHM_CATALOG_MODULARIZATION_20261125.md)末节。统一推送后一次准确完整 SHA CI 快照，停止等待独立审计。

## 2026-11-25 剩余后端业务集中迁移

起点 4d98b1f7bc7de3f7ed55f2e566017532db78517b；开工准确 SHA 的 22 项 PR CI 快照为 2 SUCCESS / 20 QUEUED，无已完成失败，未据此宣称验收。A 1c5f6de615254137a6326a81c7f37fd02869bb69：转换管理/交付 27 接口、部署验证 7 接口。B 4492a17d2518a5bf0bf66107902093b4fb546332：统一素材/ZIP/上传导入 25、存储扫描/确认 10、视频 4、检测批次 3 接口。C/最终 SHA 见本节所在提交及交付消息：项目 5、存储配置 6、AI 模型/Prompt/旧服务配置 19、运行资源目录与配置 37 接口。

累计迁出 143 个接口、198 个业务/辅助函数和 30 个模型；app.py 23,708→18,503 行，直接 HTTP 221→78。原 URL/Method/operationId 输入、参数/默认值/响应、顺序、鉴权和事务保持。转换器、Worker、TaskRuntime、发布仓储、GT、ZIP 引擎、SecretStore、缓存/锁及 Session 唯一 Owner 继续复用，未新增执行模式。select_ultralytics_env 因原全局环境生命周期写入留在应用根；认证、后台恢复和共享文件/仓储访问器亦保留。迁入母模型沙箱探测的历史未绑定 logger 依赖接到原 logging，未改验证器。

开发 FUNCTIONAL_COMPLETE / 验收 CI_PENDING。本机仅语法/符号/AST/装配/守卫/Git 检查，143 接口有效路由与既有运行期合同全部交现有 CI；保护文档、VERSION、AGENTS、产品前端与生产不变。尚余旧推理/数据集构建导出、v42 编排、bootstrap、认证及生命周期等原根职责；旧 v12_test_models 的历史未定义 artifact 兼容符号仍需定向核验，不掩盖为本轮完成。详见[本批真实范围与边界](BACKEND_ALGORITHM_CATALOG_MODULARIZATION_20261125.md)末节。统一推送后只查一次最终完整 SHA CI，停止交独立审计。

## 2026-11-26 后端集中收尾与已知 CI 整改

起点 92022115750d8354e88a431416abd1c94916f980。用户独立核验：4d98b1f7 为 20 SUCCESS/2 FAILURE，92022115 为 19 SUCCESS/3 FAILURE，22 workflows 均结束。本轮直接读取三个实际失败 Job 139311756414/139311755167/139311754146，没有重查无关绿色 Job。

A dd8254b8ef00c8974a2384cc0146ecabed3f8f3b：30 项失败逐组收口（3 个 AI prepare 替身、1 个旧源码守卫；19 个评测素材 Repo 替身、1 个难样本 GT Repo/版本写入替身、2 个投影 summary 签名；4 个目录关键字委派）。保留全部原断言，生产只修兼容入口/API 的 detect_missing 关键字传递，不改模型准入或转换器。B b3b419ee347f468fd8f91df8ddc2d966039e0377：确认旧 test_models 仍被前端调用，将真实 artifact Reader 从原 Router 提为同模块共享函数，原 Router 与兼容入口共用；消除被旧 try/except 吞掉的未定义符号和产物漏项，原授权/过滤/返回字段与错误处理保持。

C/最终见本节所在提交及交付消息：推理/模型 6、数据集导出 6、活动旧 v42 编排 17、质量分析/辅助归因/补充素材 5、复用素材治理的显示名编辑 1，共迁出 35 接口、49 函数、8 模型。app.py 18,503→17,657 行，直接路由 78→43；累计 330→43（迁出 287），不以此宣称所有辅助函数均已迁出。根 43 路由完整分类及各共享 Owner 见[模块记录](BACKEND_ALGORITHM_CATALOG_MODULARIZATION_20261125.md)末节；认证、Session、文件授权、生命周期、bootstrap 与兼容拒绝不强拆，旧入口未删除或重新启用。

开发 FUNCTIONAL_COMPLETE / 验收 CI_PENDING。本机仅语法、符号、AST/接口/装配/守卫及 Git 检查，未运行 pytest、应用、服务、浏览器或构建；35 接口有效路由与原业务合同交现有 CI。VERSION/AGENTS/四份保护文档、前端和生产未改，无 Vue/正式 PostgreSQL 扩展。统一推送后只取一次完整最终 SHA CI 快照即停止，交 GPT 独立审计。

## 2026-12-01 U3 PostgreSQL 正式 Owner 与 A800 切换编排接续

基线 `c2de63f3`，当前实现 SHA 见本节所在提交与交付消息。VERSION 仍为 `42.24.592`，四份保护文档未动。

**已落地（本地定向验证，未获取新的 CI 通过证据）**
- PG 素材 Owner `material_postgres_repository.py`：修订、读、有界过滤查询、CRUD、标签索引、`patch_annotation_projections`、admission/DSN 门禁；合同测试 `tests/integration/test_u3_material_owner_postgres.py`。
- PG 正式 GT Owner `annotation_postgres_repository.py`：get/get_many、版本 CAS、内容摘要、标签引用、删除、负审核证据、候选提交回执、素材准入（FOR SHARE）、GT→素材投影联动；合同测试 `tests/integration/test_u3_annotation_owner_postgres.py`。
- 工厂 `open_material_repository`、`open_annotation_repository`：默认 SQLite；PG 需 `material_store_admission.json` + DSN 指纹；有准入时拒绝旧 SQLite。
- 迁移中心：续跑绑定目标指纹 + 源修订，并在跳过前用 `target_still_matches()` 重新对账源/目标。
- 切换编排 `authority_cutover.py`：U1/U2/U3 就绪预检（只读）、U3 apply/revoke 与证据、U1/U2 顺序切换、U3 回滚保护（比较 `store_revision` 基线，防止丢弃 PG 新写入）。
- 升级工具 `production_upgrade.py --run-authority-preflight`：迁移后、切码前重算并阻断未就绪切换；A800 预检 `a800_replacement_check.py` 新增 GPU/CUDA/torch/Ultralytics/ONNX/ORT/PG/systemd/node 盘点与 `--require-runtime`。

**验证边界**
- 本地 `pgserver` 隔离实例通过素材与 GT 合同（含准入拒绝、回滚阻断）；迁移 22 项、预检/准入 13 项、升级 22 项、annotation API 34 项通过。
- GitHub CI 仅证明 `c2de63f3` 之前/该 SHA 的既有 Workflow；本轮新 SHA 的 Storage Cache Governance U3-A/U3-B stage 为 `CI_PENDING`，不得写成 `CI_PASS`。

**未完成**
- 负样本、数据集、Picker/训练冻结的正式 PG Owner；Picker API 仍直接构造 `MaterialRepository`。
- U1/U2/U3 联合切换的端到端演练（真实 PG、备份、回滚）只能交真实 A800 前的隔离演练，当前 `NOT_VERIFIED`。
- 新 PG Owner 的 20k/200k 规模专项未执行，旧 SQLite/影子 PG 证据不适用。
- 迁移中心全量扫描与迁移任务的一致性锁未新增专项验证。

**下一步**
1. 在 GitHub-hosted PostgreSQL 上取得本 SHA 的 U3-A/U3-B stage 结果并按真实日志修正。
2. 负样本/数据集 PG Owner 与 Picker 读取接管。
3. 真实 A800 前的隔离演练：迁移→预检→U1/U2/U3 准入→备份→回滚。

## 2026-12-01 数据库业务接管阶段收口（预算 35+30）

基线 `34c7e49e`（用户独立核验 24/24 SUCCESS）；本阶段上限 65 轮，`roundsStarted` 已到 55。VERSION 与四份保护文档未动。

**已推送并本地验证**
- GT/素材同事务：`apply_annotation_projections` 共享 cursor 级实现；GT 写入与素材投影同一事务；准入改为素材行 `FOR UPDATE`，双线程 `expected_version=0` 仅一成功。
- PG 负样本 Owner：类别/成员/算法成员/候选/快照/回滚/回执/查询/上传意图；`open_negative_pool` 工厂接入 app、AI 标注、导入、Picker。
- PG 数据集变更：`mutate_ids`/`mutate_dataset`（行锁、身份校验、标签/范围索引、修订）。
- Picker PG：`/page` 页面引擎（标签/GT、dataset/split/quality/batch、历史排除、keyset 游标）、`/ids`、`/selection-summary`、`/selection-reference` 上下文、`/selection-union` 负样本校验、`/history`、`/bulk-selection`；Picker API 内素材/GT 全部走 Provider 工厂；任务负样本确认与证据代次已 PG 化。
- 切换准入：`business_capability_report` 反射真实 Provider；Picker 未完成时 `--apply` 拒绝；升级流程 `--run-authority-cutover` 先校验业务能力与 Web/Worker 单元环境，再依次 U1/U2、U3，落证据。
- 回滚 fail-closed：无当前修订/无基线拒绝；新 PG 写入阻断回滚。
- 迁移中心：已切 PG 项目不得回灌；扫描区分 NO_OWNER/UNREADABLE 与迁移状态；续跑前源/目标重新对账。

**仍未完成**
- Picker 精确计数/索引路径（`_cached_role_index`）、审核范围计划、ZIP 固定切分仍 SQLite 专用；`picker_authority` 保持 False。
- GitHub CI 对新 stage（U3-B/C）结果仍 `CI_PENDING`（run 46562101039 queued）；20k/200k 规模与联合切换演练未执行。
- A800 真实升级/回滚只能现场验证。

**接续点**
1. 查询 `65135572` 的 Storage Cache Governance 真实结果并修正。
2. 完成其余 Picker SQLite 专用路径后解除能力门禁。
3. 在 CI 执行 20k/200k 规模与联合切换演练；A800 按 `production_upgrade.py --run-authority-preflight/--run-authority-cutover` 流程现场执行。

### 2026-12-01 本阶段最终状态（SHA a1a1d37b）

- 代码/合同：素材/GT/负样本/数据集 PG Owner；Picker 页面、ID、角色、汇总、冻结、成员、选择合并、ZIP 来源的 PG 路径；Picker API 素材/GT 全部经 Provider；任务负样本确认与证据代次。
- 安全边界：GT/素材同事务；素材行 `FOR UPDATE` 并发 CAS；切换预检 + 业务能力门禁 + Web/Worker Provider 校验 + U1/U2→U3 编排 + fail-closed 回滚；迁移中心禁止已切 PG 回灌。
- 本地证据：6 个真实 PG 合同文件 **10 passed**；关键单测/API **86 passed, 1 skipped**；SQLite 回归 **95 passed**。
- GitHub CI：`65135572` 的 Storage Cache Governance 仍 `queued`；本 SHA（a1a1d37b）刚推送，状态 `CI_PENDING`，无通过证据。
- 未完成：审核范围计划/部分审核端点的 PG HTTP 验证；`picker_authority=False`，正式 `--apply` 保持关闭；20k/200k 规模与联合切换演练、A800 现场升级/回滚为 `NOT_VERIFIED` / `HARDWARE_PENDING`。

### 2026-12-01 PG 业务闭环整改（第二轮预算，起点 6c2a8b5e）

已推送：`78839a1c`（训练兼容/负样本/迁移整改）、`7a0bbe7b`（联合切换阶段状态）、`b39e1ae6`（Provider 身份）、`a15c1179`（候选 SHA 执行 cutover）、`c01ef8a4`（训练准备/冻结/标签 Provider）。

- 训练兼容性、训练标签、训练准备/冻结、Picker API 的素材/GT/负样本构造已全部走 Provider 工厂；负样本池成员变更按项目 revision 行串行化；迁移对 corrupt/unknown 权威 fail-closed 且检查 U1/U2；升级联合切换阶段持久化、失败不再仅凭 Git 重启旧服务、Web/Worker 校验同一目标库指纹、cutover 使用候选 worktree 实现、cutover 前补 post-stop 最终备份。
- Picker PG：image_ids 与 usage_image_ids 为独立 AND（空集=无素材），role_page 仅保留 id/role/created_at 并按可见页水合。
- 本地证据：训练请求 API **74 passed/2 skipped**；production upgrade **32 passed/1 skipped**；迁移 27 passed；PG 合同 10 passed（含 HTTP page/ids/labels/summary/freeze/membership）。
- CI：`6c2a8b5e` 的 Storage Cache Governance 已由用户核验通过；本阶段新 SHA 的 CI 未查询（`CI_PENDING`）。
- 未开放：`picker_authority=False`（审核范围计划/ZIP 固定切分尚未 HTTP 级 PG 验证）；20k/30k 与 200k 规模、U1/U2/U3 联合切换演练未执行。

### 2026-12-01 规模合同与 CI 专项（0f3d59cd）

- 新增 `tests/integration/test_u3_scale_postgres.py`：默认跳过，`MC_U3_SCALE_COUNT=20000|200000` 时运行；小前缀经正式 Owner 写入，其余 COPY 播种；测量 picker 首页/深页、20k 精确角色、20k 选择汇总与 RSS，并断言真实总数。
- Storage Cache Governance 新增 `workflow_dispatch` 专用 job `u3-scale-postgres`（20k 与 200k 两次，真实 PG service，40 分钟超时），PR 流程不承担该成本。
- 本地 1,200 行冒烟通过（总数、分页、角色、汇总、指标 JSON）；20k/200k 结果待手动 dispatch CI，状态 `CI_PENDING`。

### 2026-12-01 第二轮收口：Picker HTTP/联合切换/规模合同（ee7d05f7）

- 推送：`e754028e`（联合合同+迁移事务修复）、`2fbbcb16`/`a2b84885`/`e8aee0b3`/`310325e7`/`0d1304f0`/`ee7d05f7`（Picker HTTP 合同：page/ids/role/summary/freeze/membership/ZIP sources+preview+freeze、negative-preview、review-negative、review-scopes、compatibility）。
- 能力标志 `PICKER_PG_CAPABILITIES`：除 compatibility 外均已在本地真实 PG HTTP 合同中验证；compatibility 合同本地通过但标记保持 False，待 CI 验证后开启。
- 本地最终验证：7 个真实 PG 集成文件 **13 passed**；关键单测/API **83 passed, 1 skipped**。
- CI：Storage Cache Governance 的 U3-B/C stage 现含 picker HTTP 与联合切换（下限 10）；规模 job `u3-scale-postgres` 需手动 dispatch；新 SHA 结果 `CI_PENDING`。
- 未开放：`--apply` 仍关闭（compatibility 标志未开 + CI 未验证）；20k/200k 规模与 A800 现场升级/回滚未执行。

### 2026-12-01 第三轮收口：Picker 全端点 HTTP 合同（a252a91e）

- 新增/更新：`review-scope-plans` 创建+执行（PG 正式 GT 补审）、`review-scopes`、`review-negative`、`compatibility` 的 HTTP 合同；`PICKER_PG_CAPABILITIES` 除 `compatibility` 外全部 True（compatibility 本地合同通过，等待 CI 后开启）。
- 本地最终回归：7 个真实 PG 集成文件 **13 passed**；cutover 17、升级 40、迁移 27、训练请求 74/2 等已分别通过。
- CI：`a252a91e` 的 Storage Cache Governance（run 46579491571）仍 queued；20k/200k 规模 job 待手动 dispatch。
- 正式准入：`--apply` 保持关闭（compatibility 标志 + CI 证据未完成），符合“CI_PENDING 时保持门禁关闭”。

### 2026-12-01 真实 CI 失败整改与联合/规模合同（ff7a23cc）

- CI 根因：联合 U3 合同复用 p1 与同容器 P0 shadow 冲突（改为 joint-p1）；Portable Deployment 未装 psycopg（补 psycopg[binary]）。
- P0-B：`authority_cutover_started`、损坏/异目标状态一律不重启旧服务；状态记录目标库指纹；候选 cutover 先过服务身份/业务门禁/预检。
- P0-C：删除 `acknowledge_newer_pg_writes` 绕过；证据先于准入落盘；重复准入拒绝；联合合同覆盖“无新写入可回滚、有新写入拒绝回滚且 PG 权威保持”。
- P0-D：联合合同真实创建算法/存储源，迁移断言 u1_verified/storage_verified，经真实 Owner 完成 U1/U2 准入与 U2 失败不执行 U1。
- P0-E：规模合同覆盖正式标签/GT/切分、exact/deferred 分页、深页、role_page、20k/30k Train/Val/Test 真实冻结与身份回读、200k 指标、最近秩 P95；dispatch 增加 30k。
- 本地：upgrade+cutover 50 passed/1 skipped；joint+picker+negative 5 passed；2k scale smoke（含冻结）通过。CI for ff7a23cc：CI_PENDING。

### 2026-12-01 CI 证据与正式准入开启（b4105b75 之后）

- ff7a23cc 的 Storage Cache Governance（run 46585785293）与 Portable Deployment（run 46585777940）均 **success**：U3-B/C（picker HTTP、compatibility、review/zip、联合切换、2k scale）与升级安全测试通过，两项真实 CI 失败已修复。
- 依据该 CI 证据，`PICKER_PG_CAPABILITIES.compatibility` 置 True，`business_capability_report().ready == True`，正式准入能力开启；实际生产 apply 仍需操作者、预检、备份与现场授权，A800 单独待验收。
- 20k/30k/200k 规模专项仍未 dispatch（本会话无 workflow dispatch 权限）。

### 2026-12-05 P0-D 退役收口与独立模型评测接续（起点 2d7a62c4）

- 基线：`2d7a62c4`（VERSION 42.24.592，四份保护文档哈希一致）。本阶段只新增独立模块，未改 TaskRepository/Scheduler/Node Agent/Supervisor 安全核心。
- RET-01：新增 `version_retirement_asset_evidence`（`ReferenceIndexEvidence`/`ProductionBlockedReference`/世代身份分类）、`version_retirement_deployment_evidence`（平台部署记录完整枚举 + `EDGE_BOARD_DEPLOYMENTS` PRODUCTION_BLOCKED）、`ModelArtifactRepository.retirement_object_reference_rows`；预检输出 `evidence_scope` 与 `production_blocked_references`，不完整索引一律 UNKNOWN。
- RET-02：新增 `external_retirement_adapter`（冻结连接指纹/产品/分析/版本/Weight，完整分页核对，不假设 Weight 级联，单次不重试删除）。仅隔离注入，生产未接线。
- RET-03：`execute_prepared_retirement` 记录派发回执（FAILED/UNPROVEN），仍存在→`MANUAL_INTERVENTION_REQUIRED`/`REMOTE_RETIRE_NOT_EFFECTED`，Weight 残留→`REMOTE_WEIGHT_RESIDUE`；恢复扫描永不重发已授权删除。
- RET-04：新增 `version_retirement_admission` 服务与路由；服务端重新签发预检并比对 digest，生产工厂返回 None → 保持 HTTP 409 / D12 关闭。
- RET-05：`AlgorithmRetirementDiagnostics.vue` 重做为业务语言 Drawer（目标/资产影响/检查结果/操作状态），新增 `api/version-retirement.ts` 与 `useVersionRetirement`；入口未变，执行按钮显式不可用。
- EVAL-01/02：新增 `model_evaluation`（资格/冻结计划/基准身份）、`model_evaluation_store`（仅独立评测记录）、`model_evaluation_service`（批次幂等 + 每版本一个 Task）、`model_evaluation_tasks`（复用 `evaluate_blind_detection`/`build_evaluation_truth`），`TaskKind.MODEL_EVALUATION` 经 `worker_registry` 的 `model-evaluation` 角色注册；不写训练报告/版本/指针。
- EVAL-03：新增 `ModelEvaluationWorkspace.vue` 与 `useModelEvaluationWorkspace`，入口挂在既有 `NativeEvaluation.vue`，未新增顶层菜单。
- 验证：本地 `tests/unit/test_retirement_asset_evidence.py`（22）与 `tests/unit/test_model_evaluation.py`（11）通过；退役相关 172 项与评测相关 51 项通过；`vue-tsc` 干净；前端合同测试 1821 通过（10 项为 Node 20 无法导入 .ts 的环境性失败）。CI：**CI_PENDING**，真实新畅联/OSS/板端部署与 A800 仍 NOT_VERIFIED / PRODUCTION_BLOCKED。


## R23 continue · 接续点（2026-12-13）

- 当前分支 `feature/external-algorithm-publishing`；接续提交 `9d10b2da`（训练确认原生校验阻断修复 + 素材/审核入口对齐）、`69939064`（前端 PC 验收套件对齐真实交互）。VERSION 42.24.592 未变，PR #18 保持 Open Draft。
- 23A 已收敛：基线 7 项失败全部按真实交互裁决；`9d10b2da` 仅剩 nav2 训练链失败，frontend 单元/构建已通过且 Chrome 验收套件的 7 项旧断言在 `69939064` 修正。
- 下一步接续点：核对 `69939064` 精确 SHA 的 Frontend Runtime Stabilization（frontend / nav1 / nav2 / nav3 / P1Z）；若训练链在确认门禁后继续失败，读取该 SHA 的 shard-2 失败用例上下文后再改，不复用旧 SHA 结论。
- 未完成：23B 正式 202/PREPARE/实际 TRAINING/归档/固定 Test；23C 正式版本与 Artifact 绑定、类别合同与坐标还原；23D 各业务域；23E 截图（当前模型无图像输入，需图像能力执行者复核）。
## 2026-12-14 · VUE-MIGRATION-24 当前接续点（精确）

- 远端/本地 HEAD：`d93b2dbea4124863ead8058d29d981192d38d7b3`；工作区干净；VERSION `42.24.592`；四份受保护文档未触碰。
- 已关闭 **13/42**：G04.1、G04.2、G06.1、G07.1、G07.2、G10.1、G12.1、G12.3、G12.5、G16.1、G17.1、G19.1、G22.1；剩余 29（G05.2 DEFERRED、RC.2 独立授权阻断）。
- 最后全绿代码基线：`d3966e5a`（Run 49134782369 六 Job SUCCESS）；`Training Material Picker` 在 `dd88784a`/`709a5a19` SUCCESS。
- **CI 待判定**（Runner 2026-12-13T18:13Z 恢复出队）：
  - Run 49140446405 / SHA `5d586643` 的 `browser-navigation (2)` job `151171176843`：18:13:25 起，18:15:24 进入 152 项执行；该 SHA **缺** `716847a2` 的 best_epoch 遥测补齐，预期仍在 `metric_source` 断言失败。
  - `716847a2`（Run 49140995541）与 `1fd9fd88`（Run 49141872871）含两处修复，其 nav2 才是链级 5 条断言（`metric_source`/`final_epoch`/`final_metrics`/`best_metrics`/`history_source`/`evaluation_summary`）的决定性证据；通过后据实更新 G18.1。
- CI 失败历史：`c8293090` nav2 = `expect(['report','history']).toContain(reportBody.metric_source)`，实测 `"missing"`（151 passed / 1 failed）。
- 本地最近实测：后端合并 245 passed；前端 Chrome 合并 24 passed；`npm run build --prefix frontend` 双构建通过。
- 待产品/GPT 裁决：Embedded 挂载清单不含正式人工标注、母模型评测、转换详情/算法版本、标签治理；这些编号的「三宿主」是否按「Legacy + 独立 Vue」认定需明确，未裁决前保持 PARTIAL。
## 2026-12-14 · 独立审计更正与 best_epoch 定点修复

**CI 事实更正（此前 handoff 的 CI_PENDING 判断错误）**
- 最新交付 SHA `0c549d96`：Push Run `49145788896` **FAILURE**（`browser-navigation (2)` 在 `metric_source` 断言失败，152 项 151 passed / 1 failed）；同 Run 的 prepare/frontend/nav1/nav3/P1Z 全 SUCCESS；PR 22/22 SUCCESS。
- `716847a2`（Run 49140995541）与 `1fd9fd88`（Run 49141872871）实际均已完成且**失败**，失败点同为 `metric_source`。此前记为 CI_PENDING 属于误判，已更正。
- 最近全绿代码基线仍为 `d3966e5a`（Run 49134782369 六 Job SUCCESS）。旧 SHA 全绿不得冒充新 SHA 通过。

**根因（已在本地 Ultralytics 8.4.127 源码复现）**
- `BaseTrainer` 无 `best_epoch`；`self.stopper(epoch + 1, self.fitness)` 把 1-based 值写入 `EarlyStopping.best_epoch`（初值 0），随后才 `on_fit_epoch_end`。
- 旧 `training_metrics.py` 读 `trainer.best_epoch` 永远为空，故遥测 summary 无 `best_epoch` → 报告 `metric_source='missing'`。
- 修复：`_trainer_best_epoch` 读 `trainer.stopper.best_epoch`（>0 才记录），保留显式 0-based 兼容分支；读取层未放宽。

**测试**
- 新增 `tests/unit/test_training_metrics_best_epoch.py` 5 项（真实 EarlyStopping：1-based、后改进、0 未知、val=False 不伪造、attempt 绑定）。
- `test_training_reader_views.py` 新增真实 Recorder → SQLite → 报告端到端用例；两文件合计 21 passed。

**证据先行（P0-C）**
- 链路先写 `verified-training-archive.json` / `verified-model-artifacts.json`（含 `fixture_kind=synthetic_yolo11n_yaml`、`pretrained_fixture=REAL_PRETRAINED_FIXTURE_PENDING`）/ `verified-test-evaluation.json`，再读报告并单独写 `verified-report-reader.json`；报告失败不再吞掉训练证据。
- CI Artifact 路径已加入这三份报告前证据与报告读取文件。

**编号变化**
- 已关闭降为 **12/42**：G04.1 改记 `CONTRACT_PASS / REAL_PRETRAINED_FIXTURE_PENDING`（随机初始化 PT 不能证明官方预训练母模型准入）。
- G18.1 保持 PARTIAL，直到报告链在该 SHA 真实通过。

**下一步（本批 CI 完成后）**
1. 读取本批精确 SHA 的 Push Run：nav2 必须通过 `metric_source` 等 5 条链级断言，并产出 4 份证据文件。
2. 若仍失败，按 `verified-report-reader.json` 的实际字段与失败原因定点修复，不改动已通过环节。
3. 真实预训练 PT 夹具（G04.1）另起一批，固定来源/SHA 后补齐。
4. Embedded 三宿主口径按产品裁决执行，未确认页面保持 PARTIAL 或标 `N/A_BY_DESIGN`。

## 2026-12-17 · GPT 视觉验收退回后的定点收口

- **当前接续点**：分支 `feature/external-algorithm-publishing`；PR #18（Open Draft）；VERSION `42.24.592`。本轮 UI 实现在 `5c28119f8803c391a4d6388f8ebbcc373fe60e8b`，证据/回归测试提交 `4345caa592021305e6c4d026a37abb5fb3fdb8ff`，素材分页遮挡断言提交 `762bf4e4a800837d95eaf98981e08ac3296e7391`。远端尚未包含本轮提交；最终精确 SHA 与 GitHub-hosted CI 状态以推送后查询结果为准，不在此处预写绿灯。
- **已实现**：素材库去重/紧凑单元格/sticky 底部 dock/详情折叠；上传 Uppy 就绪与图片/ZIP Tabs；转换详情三 Tab；训练报告 Tabs/滚动/默认折叠；模型交付唯一 Footer 与“回退本地版本”；算法库外部发布弹窗与直达 URL 状态优先呈现；AI 任务嵌入页头、创建两步侧栏预览、审核三栏队列、自动清洗控件统一；存储重扫四区域与危险默认值；共享控件状态矩阵。
- **语义登记**：本轮没有迁移也不虚构远端交付版本回退。原后端合同对 CHANG_LIAN 远端版本删除/回退当前明确停用（返回拒绝），算法库/模型交付只标本地版本回退；外部发布核对/原记录恢复保留原发布身份语义，不算版本回退。详见 `VUE_FULL_MIGRATION_MASTER.md` 与 `EXISTING_FEATURE_PRESERVATION.md` 本轮追加。
- **本地验证**：`npm run build --prefix frontend` 通过；定向 Chromium 测试（素材/上传/ZIP 真实 Uppy 与分页器、转换详情、模型交付、外部发布、AI 创建/审核/任务、训练报告/策略、存储重扫、共享控件、自动清洗）与 Node 源码合同通过。真实 Chrome 125%/150% ZIP 映射分页器测试实际通过。空仓全量、65 张上传重型用例、真实训练链、1500+ 任务墙、真实外部发布/硬件未在本机重跑，交 GitHub-hosted CI/独立现场。
- **证据**：`docs/architecture/ui-evidence/vue-final/manifest.md` 的 2026-12-17 补充段记录 27 张新图（旧 98 张保留，共 125 张 PNG），逐图写明页面源码提交、宿主/入口、视口/真实缩放、采集测试、夹具与核验点。截图等待真实图片/预览/Uppy 加载条件；本会话无图像输入能力，视觉保持 `VISUAL_NOT_VERIFIED`。
- **未满足/边界**：真实远端交付版本回退在现有后端合同中不支持且已登记；真实训练/转换/发布/硬件现场未执行；真实视觉验收需有图像判断能力者复核；`mother-model-training-chain`、`training-wall-scale`、完整 65 张上传等重型 CI 通过与否仅以最终精确 SHA 的 hosted CI 为准。不修改 VERSION、不合并/关闭 PR、不强推。

## 2026-12-17 · FRS 实际失败收口与软件冻结准备

- **当前接续点**：代码修复提交 `9810ba5173be83e1ec73c5d3c9dbdddf9c3e0d67`；分支 `feature/external-algorithm-publishing`，PR #18 Open Draft，VERSION `42.24.592`。证据主图与台账在同一轮刷新；最终 HEAD 与 hosted CI 以推送后的精确 SHA 为准。
- **实际失败修复**：FRS 的 `frontend` 失败是素材库嵌入合同仍寻找已移除的重复“素材库”标题；现改用当前 `section[aria-label="素材库浏览"]` 与“素材状态”Tab 的可访问合同，保留图库、懒加载、正式 GT 与详情断言。`browser-navigation (3)` 的独立 Test 指标位于报告 `.report-scroll` 下方；测试核实滚动容器、按真实滚动进入视口后继续验证指标与身份，保留 `toBeInViewport` 和 1500+ 规模。`browser-navigation (2)` 实际有 3 个失败：项目切换旧断言要求已接受的隐藏空进度块显示 0/0，上传完成后的“再选一批”因非响应式进行中状态不可达（两处）；现改为断言无旧进度/无旧上传按钮，并把上传状态改为响应式且保留仅已完成批次可开新批的门槛。
- **UI 精修**：素材卡片等高，长状态与框数单行省略不额外换行；素材详情“编辑标注”改用既有 soft Token；训练任务内训练报告隐藏内部重复“关闭报告”，只保留 Dialog 标准关闭入口；转换详情在结果与质量验证均显式展示“正式交付准入”，不以转换完成替代交付准入。
- **验证**：`npm run build --prefix frontend` 通过；定向轻量测试（素材库合同、转换详情交付准入、训练报告单关闭入口、训练任务分层弹窗、素材卡片等高/详情 Token、上传项目切换与完成批次动作）通过；训练墙与真实训练链未在本机重跑，交 hosted CI。
- **证据**：`docs/architecture/ui-evidence/vue-final/manifest.md` 同段刷新 4 张主图（素材库网格、素材详情、训练报告 Tabs、转换详情）；其余 23 张与旧 98 张保持。视觉仍为 `VISUAL_NOT_VERIFIED`，真实硬件/生产验收独立授权。
- **边界**：无新业务模块、菜单或设计系统；原上传身份/确认 Owner、正式 GT、转换证据与远端回退不支持登记均保持。后续仅等待精确 SHA 的 hosted CI，不因剩余轮次制造新优化。

## 2026-12-31 · 寒武纪 MagicMind 权限准备与 Runner 预检收口（任务 A）

- 基线 `78844b7a6`；VERSION 保持 `42.24.615`；未改 TaskRepository/Scheduler/安全核心与执行锚点 Owner。
- 新增 `platform_core/cambricon_permissions.py`：Worker 侧对受控容器 profile 的寒武纪任务准备最小 POSIX ACL（共享祖先仅 `--x` 穿越；job/attempt 专属 `job.json`、锚点、ONNX 只读；`.magicmind-runner` 归属 Worker、组为 `runner_socket_gid`、`2770` 并回读校验）；终态 job/过期 attempt/越界/符号链接/缺失 ACL 工具或文件系统不支持一律 fail-closed，不回退宽权限。清理仅撤销本次 attempt 记录且位宽未被他方扩展的独占条目，并仅清理本任务匹配的请求临时目录。
- `conversion_tasks.py` 在当前 attempt 有效时完成授权后发送 Runner 请求，并在 worker 退出后回收独占授权；`app.py`、`deployment_worker.py`、`conversion_tasks.py` 的 job.json 原子替换统一在临时文件替换前应用同组只读 ACL；终态不重新发放。
- Runner 权限诊断区分路径穿越、job.json、attempt 锚点与 ONNX 不可读（reason code 与既有 HTTP/错误语义不变）。
- 新增 `tools/cambricon_prepare_public_root.py`（只读审计默认，显式 `--apply` 仅给公共根加组穿越 ACL）；预检新增 ACL 工具/文件系统能力、`ReadWritePaths` 覆盖 work_root、安装模块/入口脚本摘要与 `DEPLOYMENT_CANDIDATE_SHA` 绑定；登记工具绑定部署候选 SHA、协议与文件摘要。
- 本地验证：`tests/unit/test_cambricon_permissions.py` 新用例与寒武纪定向套件（container/register/detect/api）**120 passed, 2 skipped**（Windows 环境；ACL 采用内存替身证明决策合同）。真实 Linux UID/GID 权限用例已扩充 `tools/verify_cambricon_linux_handoff.py`，本机 Windows 未执行，标记 `NOT_VERIFIED`；真实 MagicMind 镜像编译保持 `SDK_REAL_NOT_VERIFIED`，MLU370-S4 板端保持 `HARDWARE_PENDING`。生产 unit/profile/UID 证据未取得，现场配置失配只做只读诊断，记为待现场核对。

## 2026-12-31 · 算能 TPU IR 输出归属未确认与独立 BMODEL 检查续行（任务 B）

- `deployment_worker.py` split simulation 路径：先复核源 ONNX、冻结输入、TOP 参考身份，再尝试 TPU IR 输出归属；仅 `competing_sdk_alias_candidates` 且无可用可信编译器映射证据时记录结构化 `tpu_ir_mapping`（UNCONFIRMED，候选名/形状/dtype/读取状态/证据身份/未执行项/无选择），不按形状、类型、数值接近或命名顺序选键；`missing_expected_output`、`unexpected_outputs`、结构/证据/SDK 退出码等仍走原有硬错误。
- 归属未确认时仍执行不依赖 TPU NPZ 的 `model_runner` 独立模拟；依赖 TPU 映射的 `compare_sophon_outputs` 与 `compare_sophon_simulation` 明确记录未执行。满足既有条件（存在 TOP 合成补充证据、FP16）时复用 `verify_sophon_fp16_candidate()` 做独立源 ONNX 对照并记录实际执行；条件不满足时记录 `NOT_VERIFIED_AGAINST_SOURCE_ONNX` 诊断候选并返回原 `SOPHON_OUTPUT_BINDING_FAILED` 语义，不进入 `candidate_ready`、下载或正式登记。
- 准确记录本次实际 `model_deploy` 参数、是否 `--skip_validation/--gen_test_input` 与退出码；`sophon_numeric.py` 新增 `unconfirmed_output_binding`（`sophon-output-binding-status-v1`）。`compiler_mapping` 既有可信映射 schema/消费逻辑未改，已由合同用例证明等值与不等值别名在可信映射下按物理身份消歧。
- 本地验证：`test_sophon_output_mapping.py`、`test_sophon_numeric_integrity.py`、`test_sophon_conversion.py`、`test_sophon_candidate_ready.py`、`test_sophon_binding_continuation.py` 及 supplemental/quality continuation/remote transport/api visibility 合计 **111+ passed**（新增 4 项绑定续行用例含补充路径）；未在真实 BM1688/TPU-MLIR 1.30.2 上执行，真实 SDK 编译、独立反序列化与 BM1688 板端保持 `SDK_REAL_NOT_VERIFIED` / `HARDWARE_PENDING`；现场 job/attempt 与完整产物清单仍缺。既有 `test_sophon_artifact_retention.py` 中 3 个“数值差异应失败”的旧断言在当前基线代码下已返回 `NUMERIC_DIFFERENCES_RECORDED` 候选终态（与本次改动无关，未改其断言）。

## 2026-12-31 · 寒武纪 ACL/临时目录归属、交错 attempt 与 Runner 安装校验补齐（任务 A 续）

- `platform_core/cambricon_permissions.py`：新增 job 级 ACL 归属记录 `work/.magicmind-acl-ledger.json`（Worker 可写 0600），记录每个独占路径的 `base_bits`。清理时若仅本任务创建则删除；若预先存在同组条目则只恢复原 bits（不删除既有 ACL）；他方追加位宽保留。部分授权失败时回滚本次已改的独占路径 ACL 并恢复 ledger，共享祖先最小 `--x` 保留。
- 同一 job 旧 attempt 收尾：`revoke_attempt_access` 发现更新 attempt 锚点存在时，保留 job/work/job.json/共享锚点目录授权供新 attempt 使用，仅撤销旧 attempt 自己的锚点文件；`cleanup_attempt_request_dirs` 只按本 attempt 记录的真实 `mm_<32hex>` 请求 ID 清理请求目录，绝不 glob，校验目录 owner/内容（空或仅模型文件），`unexpected_content/owner_mismatch/symlink` 保留。`ContainerRunnerClient.call(request_log=...)` 在生成请求 ID 后立即记录，`compile_model` 读取结果后即使失败也在 `finally` 写入 attempt 请求记录。
- Runner 同步/校验/回退：`cambricon_runner_preflight.py` 新增 `--print-expected-digest --candidate-root <verified candidate> --entry-script <actual entry>` 由已核验发布候选生成预期文件摘要；预检 `--expected-deployment-sha` 必须同时提供 `--expected-files-digest`，并比对实际安装的 4 个 `cambricon_*.py` 与入口脚本摘要；新增回归「旧 Runner 文件 + 新 SHA 标记必须拒绝」（`INSTALLED_FILES_DIGEST_MISMATCH`）。README 补齐备份原文件/unit/profile/服务状态、同步文件、生成摘要、预检、变更、回退恢复旧文件与原服务状态的命令。
- 本地验证：寒武纪定向套件与新增 ACL/交错/清理/预检回归 **125 passed, 2 skipped**（Windows，ACL 为内存替身；预检旧文件+新标记回归通过）。真实 Linux UID/GID 与 ACL 验证：`tools/verify_cambricon_linux_handoff.py` 已更新（同 job 新旧 attempt 交错、请求身份清理、公共根拒绝、错误组 2770 等），但**本机为 Windows 无法执行；现有 GitHub 工作流未引用该脚本且本轮禁止修改工作流，无法获取真实 Linux 结果，记为 `BLOCKED/NOT_VERIFIED`**；真实 MagicMind/MLU370-S4 仍 `SDK_REAL_NOT_VERIFIED` / `HARDWARE_PENDING`。

## 2026-12-31 · 算能独立源对照数值差异准入回归与 1.30.2 映射证据核对（任务 B 续）

- TPU-MLIR 1.30.2 映射核对：仓库内已核验的 1.30.2 证据（`platform_core/sophon_runtime.py` 的 `SOPHON_RETENTION_1302` 及发布 wheel 源码哈希、`model_deploy` 入口参数）只覆盖产物保留与入口身份，没有按 attempt 产出「源输出 → TPU IR 归档成员」的结构化编译器映射文件、MLIR 返回值到归档键的可核验映射或 BModel 跨阶段输出映射产物；归档键名本身与形状/dtype/数值接近不能证明物理输出身份。因此维持 `tpu_ir_mapping.status=UNCONFIRMED`，`mapping_evidence=no_trusted_compiler_mapping_artifact`，不自行合成映射；既有 `compiler_mapping` schema/消费逻辑保留（可信映射下等值/不等值别名均按物理身份消歧）。
- 准入回归：新增 `test_unconfirmed_mapping_with_independent_source_differences_keeps_candidate_ready_boundary`。归属未确认且满足既有条件执行 `verify_sophon_fp16_candidate()` 并出现结构化数值差异时，走既有 `sophon_quality_warning` 与严格 `sophon_candidate.validate_candidate_record`，得到 `candidate_ready` 数值告警候选（`formal_activation_eligible=False`、`hardware_verified=False`，TPU 依赖检查仍在 `not_executed`/`unfinished_verifications`，`tpu_ir_official_status=NOT_EXECUTED`），不进入正式登记/自动外发。独立源对照抛错/非有限值/身份变化仍以 `SOPHON_FP16_SOURCE_COMPARISON_FAILED` 硬失败且不产生候选；无补充证据或非 FP16 保持 `SOPHON_OUTPUT_BINDING_FAILED`；硬绑定/结构/SDK 退出码错误仍走原错误。
- 验证：`test_sophon_binding_continuation.py`（4 项）、`test_sophon_output_mapping.py`、`test_sophon_candidate_ready.py`、`test_sophon_quality_continuation.py`、`test_sophon_supplemental.py`、`test_sophon_conversion.py`、`test_sophon_numeric_integrity.py` 定向合计 **186 passed, 2 skipped**（Windows 隔离夹具；真实 TPU-MLIR 1.30.2/BM1688 仍 `SDK_REAL_NOT_VERIFIED` / `HARDWARE_PENDING`）。

## 2026-12-31 · 寒武纪同 job ACL 串行化、Runner 预期入口摘要与回退命令收口（任务 A 再续）

- `cambricon_permissions.attempt_access_lock(work_dir)` 复用现有 `filelock`（`thread_local=False`）对每 job 的 `.magicmind-acl.lock` 串行化：`prepare_attempt_access`、`prepare_input_access`、`revoke_attempt_access` 及 `conversion_tasks._release_magicmind_access` 中的撤销+请求目录清理均在同一锁内；新增回归「旧 attempt 检查之后、新 attempt 开始准备、旧 attempt 再撤销」证明新 attempt 准备在旧 attempt 撤销完成前阻塞，最终重新获得完整 ACL 并可正常回收。
- Runner 预期摘要来源修正：`--print-expected-digest` 支持 `--candidate-entry`（经过核验的候选副本入口）或 `--trusted-entry-sha256`（独立可信清单哈希），不再用已安装 `/opt` 入口生成预期值；README 同步从候选目录安装模块、预检工具与入口脚本，安装后由预检比对实际安装文件与入口摘要。修复 `BACKUP_DIR` 为 root 0700 时服务状态备份/回滚读取的 shell 重定向权限问题（`sudo sh -c` 写入、`sudo cat` 读取），并备份/恢复旧入口脚本与原 enabled/active 状态。
- 真实 Linux 验收继续单列：本机 Windows 无法执行；现有 CI 无脚本入口且未获授权修改工作流。README 已提交最小验证方案（GitHub-hosted ubuntu-24.04 单 job：checkout 精确 SHA、安装 acl、`sudo python3 tools/verify_cambricon_linux_handoff.py --provision-test-accounts --with-preflight --report ...`），状态 `BLOCKED/NOT_VERIFIED`。本地寒武纪定向套件 **126 passed, 2 skipped**。

## 2026-12-31 · 算能归属未确认产物禁止 candidate_ready/下载与终态→下载入口回归（任务 B 再续）

- `deployment_worker.py`：当 `tpu_mapping_unconfirmed` 存在时，即使独立 FP16 源 ONNX 对照实际执行并记录数值差异，也只写 `sophon_quality_warning.json` 与不具 `sophon-candidate-result-v1`/`terminal_status` 的诊断 `sophon_candidate.json`（`compiler_numeric_status=DIAGNOSTIC_NUMERIC_DIFFERENCES_UNCONFIRMED`，保留已执行/未执行项和 `tpu_ir_mapping`），随后以 `SOPHON_OUTPUT_BINDING_FAILED` 失败；禁止进入 `candidate_ready`、候选投影或候选下载。项目负责人明确同意扩大候选下载资格前不大开此门。
- 原有纯数值告警候选路径（归属确认/既有补充候选）保持：`NUMERIC_DIFFERENCES_RECORDED` 仍按原 `sophon_candidate.validate_candidate_record` 与下载边界工作（既有 `test_sophon_candidate_ready.py`、`test_deployment_artifact_visibility.py` 回归通过）。
- 新增终态→实际下载入口回归 `test_unconfirmed_tpu_ir_mapping_diagnostic_candidate_is_not_downloadable_from_terminal_job`：failed 终态诊断产物不出现在 `/api/v39/.../deploy/artifacts`，`/artifact` 404、`/package` 400，`_business_file_records` 为空，`public_candidate_projection` 为 None，`candidate_download_records` 拒绝；`conversion_outcome` 为 FAILED。现场真实映射证据仍需用户提供同 job/attempt 脱敏日志、MLIR 返回关系与实际归档键后再决定接入。
- 本地验证：算能+api 定向 **196 passed, 2 skipped**；真实 TPU-MLIR 1.30.2/BM1688 仍 `SDK_REAL_NOT_VERIFIED` / `HARDWARE_PENDING`。

## 2026-12-31 · 算能 BM1688 SOPHON_OUTPUT_BINDING_FAILED 失败诊断收口

- 缺口核实：修复前 `work/sophon_candidate.json` 与 `work/sophon_quality_warning.json` 保存了 TPU IR 别名候选、形状/dtype、未执行项与独立源对照差异，但失败时 `job.json` 只写 error/error_code/solution；`convert.log` 只有“转换失败：<message>”；任务日志端点只读 convert.log/worker.stdout.log；失败任务回执结果只复制固定键；远程 Agent 新同步只复制 7 个字段，导致现有详情/日志/回执/远程入口看不到结构化诊断与未执行报告（已有入口能取得的仅 error 文案、错误码、solution）。
- 最小修复：`deployment_worker.py` 复用失败回执与日志，新增脱敏 `sophon_failure_diagnostic`（schema `sophon-failure-diagnostic-v1`，含 job_id/attempt、实际 SDK version/chip/precision、实际 model_deploy 参数（路径替换为 `<path>`）与退出码、BModel 结构检查状态、`compiler_output_mapping`（缺失明确写 `MISSING`/`no_trusted_compiler_mapping_artifact`）、`tpu_ir_mapping` UNCONFIRMED 候选名/形状/dtype/selection=null、独立源对照 EXECUTED/NOT_EXECUTED/FAILED 与差异标记及证据记录、`not_executed` 列表）；同时追加一行“算能输出归属诊断：<json>”到 `convert.log`，并把既有 `sophon_quality_warning` 通过 evidence 写入失败回执与 job.json。Worker catch 与 `_finalize_conversion_job` 复制该字段；`remote_conversion_runtime` 与旧远程同步路径复制 `sophon_failure_diagnostic`/`sophon_quality_warning`。未改 API 路径、下载入口、候选状态/资格与页面，未改寒武纪。
- 回归：`tests/api/test_deployment_artifact_visibility.py::test_sophon_binding_failure_end_to_end_produces_sanitized_diagnostics_without_download` 从真实 `deployment_worker.main()` 失败入口验证 job.json/convert.log/转换详情/日志端点/失败任务回执均含同一脱敏诊断，且诊断 BMODEL 不出现在 artifacts 列表、file records，artifact 404、package 400；`test_remote_failed_binding_sync_copies_sanitized_failure_diagnostic` 验证远程 Agent 同步；既有纯数值告警候选、下载与边界用例保持通过。定向合计 **133 passed, 2 skipped**（Windows 隔离夹具）。真实 TPU-MLIR 1.30.2/BM1688 仍 `SDK_REAL_NOT_VERIFIED` / `HARDWARE_PENDING`；现场同 job/attempt 日志、MLIR 返回关系与归档键仍待用户提供。

## 2026-12-31 · 算能远程失败诊断入站校验（基线 4e921e354）

- 新增 `platform_core/deployment/sophon_remote_diagnostic.py` 共享入站校验/脱敏：严格要求远端回执 `id/job_id` 等于已确认远端 `rid`；远端回执 `attempt` 与当前本地 attempt（若存在）必须一致，诊断 `job_id/attempt` 必须匹配已核实 attempt；严格白名单校验 `sophon-failure-diagnostic-v1` 字段（sdk 版本/chip/precision、model_deploy 参数与退出码、BModel 结构、`compiler_output_mapping`、`tpu_ir_mapping` UNCONFIRMED 候选形状/dtype、独立源对照状态/证据、`not_executed`），拒绝路径/密钥样式字符串、未知字段、非法类型及旧 attempt；`sophon_quality_warning` 复用既有 `public_warning` 并拒绝路径/敏感值。
- 新旧同步路径复用该函数：`remote_conversion_runtime.synchronize_remote_conversion`（结合 `context.task.attempt`）与 `conversion_management_service._sync_remote_deploy_job`（结合本地 job attempt，并从 `remote_status` 中剔除未校验诊断字段）。校验失败或老版本远端无诊断字段时不写入并清除旧诊断字段；原失败 status/error/error_code/solution 与日志入口保留，失败任务不触发 `/artifacts.zip` 下载。
- 回归：`test_remote_conversion_transport.py` 新增匹配回执及错 job/远端 ID 不符/旧本地 attempt/旧诊断 attempt/未脱敏路径/字段缺失/老版本无诊断字段场景；`test_remote_conversion_optional_config.py` 旧同步路径同样覆盖；确认失败任务不下载产物且 `remote_status` 不夹带未校验诊断。定向 **92 passed**（Windows 隔离夹具）。未改寒武纪、输出匹配策略、候选资格或正式外发；真实 SDK/板端仍 `SDK_REAL_NOT_VERIFIED` / `HARDWARE_PENDING`。

## 2026-12-31 · 算能远端 attempt 权威契约（基线 f1181de42）

- `remote_deploy_server.py`：远端任务 Owner 在创建 Sophon 任务时确定 `conversion_attempt = 1`，将 `attempt` 写入 `job.json`（经 `GET /api/deploy/jobs/{id}` 回执返回），并把同一数值传入 Worker `--conversion-attempt`；非 Sophon 任务不写该字段。
- `sophon_remote_diagnostic.validate_remote_failure_diagnostic`：诊断校验只接受远端回执自带的正整数权威 `attempt`，诊断 `attempt` 必须等于它；本地调度 attempt 参数被忽略（不再参与远端编译 attempt 判定），继续以已确认 `remote_job_id` 绑定 `id/job_id`。旧远端缺少权威 attempt 时拒绝诊断但保留失败状态、错误码与日志。新旧同步路径均不再传本地 attempt 或读取本地 job attempt 做远端判定；本地 `context.assert_current_execution()` fencing 未改。
- 回归：`test_sophon_remote_durable.py` 走实际 `POST /api/deploy/convert` + `GET /api/deploy/jobs/{id}`，验证远端持久化 `attempt=1`、Worker 命令 `--conversion-attempt 1`、GET 回执含权威 attempt，且该回执下诊断 attempt=1 通过、过期 attempt=2 拒绝、无权威 attempt 的旧回执拒绝；`test_remote_conversion_transport.py` 与 `test_remote_conversion_optional_config.py` 覆盖本地 attempt 2 恢复同一远端 attempt 1 接受、过期诊断拒绝、无权威 attempt/无诊断字段旧远端保留失败与日志、未脱敏字段拒绝且不下载产物。定向合计 **89 passed**（另产物边界 **26 passed**）。未改候选资格、下载入口、输出匹配策略、寒武纪或外发。

## 2026-12-31 · 统一取消模型转换执行时限（基线 80f5ddf32）

- 寒武纪：`cambricon_runtime.compile_model` 原生 build/inspect 与容器 build/inspect 不再传执行时限；`cambricon_container` 新协议 `magicmind-runner-v2`，请求省略 `timeout_seconds`，旧 profile 的 `limits.timeout_seconds` 只校验/保留为兼容元数据不再参与任何执行倒计时，Unix Socket 握手后响应等待无总时限（仅连接/发送握手有界），客户端遇旧 v1 Runner 响应返回 `MAGICMIND_RUNNER_UPGRADE_REQUIRED`，新 Runner 兼容读取旧 Worker 请求的 `timeout_seconds` 但忽略其超时语义；`_default_executor` 只响应取消/真实退出/非零退出，取消与容器清理保留；预检新增 `EXPECTED_RUNNER_PROTOCOL=magicmind-runner-v2` 并拒绝 `INSTALLED_RUNNER_PROTOCOL_INCOMPATIBLE`；README/profile 示例更新，生产同步清单为 4 个 `cambricon_*.py`、两个工具、固定入口脚本、SHA 标记与候选摘要。
- 算能/本地：`deployment_worker` 移除 build_sophon 的 `params.timeout`/3600/14400 与所有 `min(timeout, 30/300/1200)`，移除 `inspect_sophon_model`、`verify_sophon_top_failure`、`resume_sophon_bmodel`、`model_transform`/`model_deploy`/`model_runner`/npz/FP16 续验的时限（仅保留 `--help` 能力探测 20s 边界）；`build_rockchip` 移除 `params.timeout or 3600`；`prepare_onnx`/tensorrt/ascend 原本无执行时限；`sophon_process.run_stage` 支持/沿用 `timeout=None`，保留取消、子进程清理、StageTimeout 历史兼容分支。
- 远端/Agent：`remote_conversion_runtime.synchronize_remote_conversion` 删除 `remote_deadline`/`timeout_seconds` 总截止与自动 stop/`REMOTE_CONVERSION_TIMEOUT`，旧任务保存的 `remote_deadline` 不再生效，继续同步原 job；远端部署服务器与旧同步路径、Node Agent 转换执行原本无总执行时限（HTTP/传输/锁/租约/取消清理边界保留）。
- 验证：寒武纪与算能/远端/Node Agent/RKNN 定向套件 **380 passed, 2 skipped**；绑定/候选/可见性补齐另通过（`test_sophon_artifact_retention` 既有 3 个旧断言仍为基线已知差异）。新增回归覆盖原生/容器编译 inspect 无 timeout、旧 Runner v1 升级拒绝、Runner 忽略旧 timeout 并执行超过旧阈值、旧 profile/params timeout=1 失效、RKNN 旧 timeout 失效、算能续验与模拟无 deadline、`remote_deadline` 过期仍继续原 job 不 stop/不重发、取消/真实退出/清理保留。真实 SDK/硬件仍 `SDK_REAL_NOT_VERIFIED` / `HARDWARE_PENDING`。

## 2026-12-31 · 寒武纪容器 probe 有界执行恢复与 v2 协议升级说明（基线 90dce0114）

- 仅恢复 `probe` 的有界执行/响应等待：`cambricon_container.PROBE_TIMEOUT_SECONDS=60` 进入 probe 请求；`UnixSocketRunnerTransport` 仅对 `action=probe` 按 min(请求值,60)+grace 计算响应截止并保留 `MAGICMIND_RUNNER_TIMEOUT`；Runner `validate_request` 仅 probe 取有界预算，`_default_executor` 仅在有 timeout（probe）时按 deadline 终止进程并清理，build/inspect 仍 `timeout=None`、无总执行时限，旧 profile `timeout_seconds` 仍只兼容保留不参与转换。
- 回归：`test_runner_transport_separates_connect_timeout_from_task_budget` 区分 build 无响应截止与 probe 有界截止/超时；`test_runner_ignores_legacy_timeout_accepts_legacy_request_and_executes_past_it` 增加 probe 默认预算不取旧 profile timeout、卡住 probe 进程超时被终止且 `_default_executor` 释放后下一命令成功；`test_cambricon_native_compile_model...`/容器 build/inspect 无 timeout 保持。定向 130 passed, 2 skipped。
- 升级说明已写明：Worker 与 Runner v2 同步后必须重新走现有寒武纪资源检测入口；`RUNNER_PROTOCOL=magicmind-runner-v2` 进入 `execution_identity_digest`，旧检测回执可能报 `MAGICMIND_IDENTITY_CHANGED`，应重新检测而非绕过身份校验。

## 2027-01-02 · CL-R4 第四阶段转换创建安全恢复、配置与展示修复（基线 `ad6995383`）

- **实现提交**：`5592a776e`（转换申请登记/关闭/保守关闭证据与 Cambricon 尺寸继承）、`22d13870f`（Vue 登记→创建→关闭、回执身份保护、参数与阻断来源、多型号/640-800）、`c72bc2521`（username 历史训练回执只读核对/精确清除；同时包含 ConversionDetailPanel 耗时与数值字段展示）、`4a6b6597c`（交付映射真实 local_catalog 厂商/停用芯片/草稿恢复）、`311d28850`（MIG-COMPAT 只读迁移审计覆盖申请登记/关闭证据）。唯一分支 `feature/external-algorithm-publishing`；VERSION 保持 `42.24.615`；未改 AGENTS、CI、正式数据库 Schema、Task 安全核心、删除逻辑或四份受保护文档。
- **U02 身份与关闭**：新增 `POST /api/v39/projects/{p}/deploy/job-requests` 登记、`POST /api/v39/projects/{p}/deploy/jobs/by-request/{request_id}/close` 关闭；actor 来自服务端登录 claims 的 `[provider, username]`（无 provider 回退 `changlian`），拒绝前端传入 actor。登记前检查 job/task/目录/admission/关闭记录，历史无登记证据不得事后认领；任务已存在返回 created 不关闭；关闭仅在无 job/task/准备目录/admission 时原子写 `projects/{p}/deployment/request-closures/{job_id}.json`，不删目录/不调用孤儿恢复；记录写入 `fsync + os.replace`，损坏/并存证据三出口 409；新 Vue 先登记再创建，登记 4xx/5xx/超时均不发送创建 POST。
- **M02**：转换旧项目键无账号只读核对（任务存在且请求身份/结构匹配才可精确清除该旧键，未确认保持阻断）；训练第二代 username JSON 键通过现有 recovery GET 只读核对，仅 created/released/deleted 且服务端 can_clear_pending 时允许用户确认后精确清除，不提供历史键 release/迁移；当前 actorKey 新键不受旧键影响。
- **CONV-03/04/05/06/07**：83 项参数显示 80+展开、>400 字符查看完整脱敏值、展示与复制共用脱敏数据；阻断来源稳定 ID 去重、当前已加载数量与展开、指定阻断版本置顶、分页旧响应保护；PlatformIntegration 从 local_catalog.vendors 生成待配置/停用/历史厂商行，层级过滤平台与芯片，旧绑定/上一版当前映射只生成草稿并显式保存，revision 冲突保留编辑；寒武纪多型号不折叠、真实名称、独立资源、640/800 受控输入与默认继承一致（SDK 真实 800 仍 `SDK_REAL_NOT_VERIFIED`，板端 `HARDWARE_PENDING`）；详情运行中已耗时/创建后等待/“暂无法估算”ETA 与真实数值验证字段。
- **验证（LOCALLY_VERIFIED）**：`python -m pytest -q tests/api/test_conversion_create_idempotency.py tests/api/test_conversion_portable_contract.py`（后续重跑见最终回执）；`tests/api/test_cambricon_conversion.py` 8 passed；`tests/unit/test_instance_migration_audit_conversion_request_evidence.py` 2 passed；相关 Node 既有测试 63 passed；`npm run build` 与 `npm run build:app` 通过；Playwright 定向：native-conversion-create-resource-evidence 1 passed、native-conversion-history 指定 3 passed、native-conversion-clr4 2 passed（含登记失败不创建、正式关闭解锁、参数 83 项/长值脱敏、7 阻断来源第7项定位）。
- **未验证边界**：真实 MagicMind SDK 800 编译、板端推理、真实训练/转换/外部发送、生产迁移与 CI 保持 `SDK_REAL_NOT_VERIFIED`/`HARDWARE_PENDING`/`NOT_VERIFIED`；本轮未新增删除入口/DELETE API 封装；真实 Chrome 截图均为隔离 fixture。

## 2027-01-02 · CL-R4 第四阶段独立审查后定向补充修复（基线 `310c75d09`）

- **实现提交**：`b10398abd`（关闭证据必须配套匹配登记，含重初始化/冲突/损坏测试）、`d211cc04a`（640/800 预览创建继承/手选/固定 ONNX 后端测试）、`a14ce68c8`（CL-R4 尺寸冲突阻断、历史回执只读化、A/B 回执与互斥保护、多型号 Chrome/Node 测试）、`8bca2d63c`（恢复通用 ONNX 启停并仅在恢复草稿时实时校验 revision）、`02e7ea6f1`（训练 username 旧回执定向测试）。VERSION 保持 `42.24.615`；未改 AGENTS、CI、Schema、Task 安全核心与保护文档。
- **FIX-01**：回归根因为新增 `!row.configured` 将通用 ONNX 行（无芯片映射）错误禁用；现仅对未配置的新登记厂商行禁用启停，固定/历史兼容键保留原合同；Chrome 真实后端 `external-algorithm-platform.spec.mjs` 定向通过，并新增映射隔离用例覆盖待配置/停用/层级/草稿/冲突。
- **FIX-02**：旧测试要求 Vue 只暴露单 MLU370 已按批准合同替换为多真实型号行为断言，Legacy 单入口/S4 兼容保持；新增 Chrome 两型号（S4/X4 + X8 无资源）独立资源与创建 `local_chip_id` 一致性验证。
- **FIX-03**：发现前端确认仅依赖 ready 而未核对实际生效尺寸；现严格解析 `input_size/input_height/input_width` 合法一致组合，选择 640/800 与服务端返回冲突时不记录有效 contractSignature、禁用确认与提交；后端统一 resolve/create 默认继承（640/800 继承、其他尺寸不冒充继承），新增固定形状拒绝与 request_identity 变化测试；真实 SDK 800 仍 `SDK_REAL_NOT_VERIFIED`。
- **FIX-04/05**：缺失 phase 旧账号键归一为只读 legacy，业务函数与 UI 均禁止重试/登记/关闭；savePending 写入前拒绝覆盖任一现有/损坏记录；统一 mutation 互斥；clearPending 校验持久化读取/删除/回读，读取损坏或失败不清内存；新增 Chrome 旧键只读与登记/会话/创建/关闭 A→B 替换测试。
- **FIX-06**：by-request/关闭均校验关闭记录与登记项目/请求/job/摘要/actor 一致，并检查冲突 admission；新增记录缺失/损坏/摘要与 actor 不一致/冲突 admission 以及重建 service 后持久化拦截测试。
- **FIX-07**：`test_local_material_reclamation.py` 单独及按 CI 同组 legacy 测试本地均通过（16 passed/1 skipped 与 31 passed/1 skipped），本轮 app.py 仅新增纯函数 actor 解析，无线程/清理逻辑修改；gh 未认证无法读取失败 Job 日志，根因未能远程核实，保持不弱化 `UNKNOWN_INPROCESS_CONSUMER`；记录为疑似既有跨文件测试线程时序问题。
- **FIX-08**：训练 username 旧键 Node 只读恢复合同 + Chrome created/deleted/released/not_created/in_progress/unknown/损坏/核验期间替换/精确清除测试通过；详情 Chrome 覆盖排队/运行/终态/缺失/倒置时间戳/重复数值差异与硬件未验证。
- **本地验证**：后端 25 passed（conversion idempotency 15 + cambricon 10）；Node 28 passed；Playwright 定向 9 + 2 + 3 + 2 通过，`playwright.config.mjs` 映射真实后端用例 1 passed；`npm.cmd run build` 真实 `BUILD_EXIT_CODE=0`。
- **未验证边界**：真实 SDK 800 编译/板端/生产迁移/外部发送仍 `SDK_REAL_NOT_VERIFIED`/`HARDWARE_PENDING`/`NOT_VERIFIED`；CI 查询因 gh 未认证 `BLOCKED`。

## 2027-01-02 · CL-R4 最终三项定向补漏（基线 `3985ea420`）

- **实现提交**：`dbf74846e`（四出口统一关闭证据校验与四出口冲突矩阵/重初始化测试）、`63282a6ff`（clearPending 失败真实处理、证据冲突码不自动解除、重新登记后会话语义核验及 Chrome 反例）。VERSION 保持 `42.24.615`；未改 AGENTS、CI、Schema、Task 安全核心、受保护文档或已完成模块。
- **FINAL-CONV-01**：`_validate_closed_conversion_evidence` 统一校验 job.json/准备目录/Task 并存冲突、登记缺失/损坏、project/request/job/request_identity/actor 一致及冲突 admission；查询、重复关闭、重新登记、重新创建四个出口在判断 `closed=true`/`CONVERSION_REQUEST_CLOSED` 前均走同一校验；测试覆盖登记缺失/损坏/摘要与账号不一致/冲突 admission/Task/准备目录/job+closure/正常对照/重建 service，并断言不改写或删除证据、不创建任务。
- **FINAL-CONV-02**：所有清理出口按 `clearPending` 返回值区分服务端创建/关闭与本地清理结果；创建成功清理失败保留真实任务身份、显示“查看已创建任务”、不导航不重复 POST；关闭成功清理失败提示服务器已解除但本地清理失败，不宣称解锁完成；A/B 替换不删除 B；storage removeItem 抛错/无效、getItem 抛错、JSON 损坏与证据冲突错误码均定向覆盖；证据冲突码不再自动调用关闭接口。
- **FINAL-CONV-03**：重新登记发生网络请求时在返回后重新校验服务端登录会话、当前组件/请求、持久化与内存回执及不可变 payload；账号变化、组件卸载/项目导航、回执替换均不发送创建 POST、不清他人回执；无登记网络请求时不重复读取会话；移除重复 pendingCurrent 判断；正常重新登记创建成功。
- **本地验证**：后端 `test_conversion_create_idempotency.py` 16 passed；`native-conversion-clr4.spec.ts` 12 passed；`native-conversion-create-resource-evidence.spec.ts` 1 passed；`native-conversion-history.spec.ts` 指定 2 passed；`npm.cmd run build` 真实 `BUILD_EXIT_CODE=0`。
- **未验证边界**：真实 SDK/硬件/生产/外部发送保持 `SDK_REAL_NOT_VERIFIED`/`HARDWARE_PENDING`/`NOT_VERIFIED`；新 SHA CI 因 gh 未认证待项目指挥官独立查询。


## 2027-01-02 · CL-R4 第四阶段最终 CI 收尾（基线 `994297ac1`）

- **范围**：项目指挥官已独立确认 FINAL-CONV-01～03 通过，本轮不重复开发转换/训练/审核业务代码；VERSION 保持 `42.24.615`，未改 AGENTS、CI Workflow、Schema、Task 安全核心与四份受保护文档。
- **CI-FINAL-01**：`frontend/tests/native-training.spec.ts` 的 provider-scope 旧断言仍期待旧提示文案；现改为在“历史训练回执核对”区域断言当前损坏/身份不完整旧回执语义，保留不同 provider 账号训练草稿隔离、按钮禁用与训练创建 POST=0，并加强为 sessionStorage 原始值逐字一致、仅存在原历史键、无 recovery/release/pending 请求。
  - 本地 Chrome：`native-training.spec.ts -g "provider-scope"` 1 passed；`training-create-clr4.spec.ts -g "CL-R4-M02"` 2 passed。
- **CI-FINAL-02**：`tests/browser/auto-label-polling.spec.mjs` 失败在 `createReviewProject` 的 `POST /api/projects` socket hang up，尚未进入审核业务；本轮未修改该测试、断言、超时或重试。核查 `playwright.config.mjs` 使用 `workers:1`、单次隔离 `tools/test_server.py`（临时数据目录、`reuseExistingServer:false`、health 等待）；同文件前一用例只拦截页面 `annotation-tasks` 请求，`beforeEach` 仅拦截浏览器 draft，未关闭或重启服务；分支区间 `5592a776e..HEAD` 与 `310c75d09..HEAD` 未修改 `app.py`、项目管理 Router/Service、`tools/test_server.py`、`playwright.config.mjs` 或该浏览器测试；历史 `5d55ce803` 已记录同类连接重置并加入服务生命周期日志。
  - 本地 Chrome：该用例单项 1 passed，整个 `auto-label-polling.spec.mjs` 2 passed；未复现 socket hang up。项目指挥官独立确认最新 GitHub 对应浏览器分片 **167 passed**，该失败用例已实际通过，不再修改 AI 审核业务。
- **产品代码**：该轮仅修改 Playwright 测试断言与 handoff；未改产品 Vue/TS/Python 源码，未重复 `npm run build`。
- **未验证边界**：真实 SDK/硬件/生产/外部发送保持 `NOT_VERIFIED`/`HARDWARE_PENDING`/`SDK_REAL_NOT_VERIFIED`；Material Annotation Atomicity 的 `UNKNOWN_INPROCESS_CONSUMER` 仍为独立未核实事项。

## 2027-01-02 · CL-R4 第四阶段 CI 稳定性与交接文档收尾（基线 `464a21885`）

- **CI-STABLE-01**：`tests/frontend/zip-multipart-upload.test.mjs` 的“transient part interruption still retries once and completes exactly once”曾以 20×6 轮固定 `setImmediate` 等待初始分片发送；实际上传前需完成 File 读取、`crypto.subtle.digest` 指纹和上传会话建立，固定轮次在异步准备未完成时提前退出，导致 `sent.length` 断言偶发为 0。现改为在真实测试 XHR `send` 时发出事件信号，使用带 10 秒失败边界的 Promise 等待初始 2 个分片与重试分片实际进入 `send`；`parallel part failure...` 同样改用确定性发送信号。保留假时钟 `tick(300/600/10000)`、精确发送次数、仅重试一次、complete 仅一次、无额外 PUT、兄弟分片 abort、整体失败终止，以及同文件既有取消只读与并发收尾全部断言。定向 `node --test tests/frontend/zip-multipart-upload.test.mjs` **20 passed**。
- **CI-STABLE-02**：`tests/browser/row-action-menu.spec.mjs` 的 `row menu: measured response, viewport, keyboard and single owner` 失败样本 `ms=113.8`，其中 `inputDelayMs=107.2`、`mountObservedMs=111`、`firstRafAtMs=112`、`secondRafAtMs=113.8`，耗时集中在输入事件到达主线程之前，而非菜单挂载后渲染。单用例本地真实 Chrome 复测通过：1920×1080 `ms=27.1`（输入延迟 3、挂载 5.5、两帧间隔 16.4）、1440×900 `ms=29.5`（1.5/2.6/18.1）、1366×768 `ms=29.7`（2.5/3.9/18.0）、375×812 `ms=28.9`（2.1/3.9/15.7）；各视口 `longTasks=[]`、`sameCard=true`，位置、字体/项高、键盘 Escape/焦点与单一 Owner 断言全部通过。测试已等待 `state.uiReady`、项目、`ZipImportRuntime.reconcile`、页面切换和 `AlgorithmListRuntime.inflight=false`；未发现当前代码可复现缺陷，保留原测试、原 100ms 阈值与所有断言，不制造无依据业务修改；CI 首次输入延迟的根因尚未确认，等待后续正常 CI 再验证。
- **DOC-FINAL-01**：仅恢复 `464a21885` 写入的乱码段落，使用可靠 UTF-8 编辑方式重新写入真实中文内容，并用 UTF-8 回读确认无异常连续问号/替换字符；其他历史记录不变。
- **验证边界**：本轮仅修改 Playwright/Node 测试与交接文档，未改产品业务代码、VERSION、AGENTS、CI Workflow、Schema、Task 安全核心及四份受保护文档；未运行全量 pytest/Node/Playwright 或重型测试；新 SHA CI 待独立查询。
