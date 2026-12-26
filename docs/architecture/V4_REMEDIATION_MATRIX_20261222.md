# V4 正式整改活跃清单与证据索引（2026-12-22）

- **42.24.615 三组连续路径补验**。B1 真实隔离服务的正式写入和两项勾选及原位恢复通过。B2 Chrome 用接口夹具验证混合列表、三步回退、一次提交、同任务报告和返回。B3 Chrome 用接口夹具验证总览入口、筛选、素材下钻和返回原范围与滚动。三组样例已目视，仍保留整站与真实现场验收边界。证据见 `artifacts/test-runs/codex-offline-layout/`。

- **2026-12-26 补验收四项 · 42.24.615**：转换环境 #34 的缺 SDK 版本反例、训练墙 125%/150% 的分页与详情操作、同项目原任务删除回执、嵌套抽屉动效与滚动恢复已定向 LOCALLY_VERIFIED。全局视觉和规模用例保留原未闭状态。证据见 `artifacts/test-runs/codex-f0cec1f0-followup/`。

- 分支：`feature/external-algorithm-publishing`；开工 HEAD `0c484f26018bee21e73653710b7ca5986e06c2f4`；当前有效版本 `42.24.614`（保持本轮返修不重复升版）。
- 状态说明：`IMPLEMENTED` 仅代码落地；`LOCALLY_VERIFIED` 仅当前隔离定向用例；`VISUAL_NOT_VERIFIED` 尚无独立目视签审；`CI_PENDING/CI_PASS` 必须绑定最终完整 SHA；生产、现场、真实硬件均不作为本轮验证。
- **2026-12-26 42.24.615 A–G联合返修（`d1e376668`,`2be32edcf`,`6e1e143ac`,`0d9b407b0`,`d7e627aa3`,`fb1bbfec0`）— LOCAL定向 LOCALLY_VERIFIED / CI_PENDING**：A training detail FocusTrap paused残留经隔离真实Chrome125/150%三对照证实，detailInstance key在empty→non-empty task重建，3对照修后3 passed15.6s、训练任务native全24 passed1.0m；B/C observation完整失效+检测替换不继承、未来年龄拒绝、naive本地/UTC归一，52条转换定向 passed、unit6 passed、全四文件159 passed另1本地spawn harness环境限制；D ConversionEnvironment按服务端逐芯片证据区分工具检测与可确认组合、首屏压缩（1440按钮910→671/1280按钮991→688无横溢），旧static同源资格门，检测UI5 passed、相关8 passed、node:test4 passed；E deleteTask以发起时project/task/detailEpoch/detailInstance/token控制迟到成功/失败/UNKNOWN/close/notice/busy/列表，late deletion4 passed、训练任务native全24 passed；F 复核弹窗Esc/右上角关闭前复用dirty确认，取消保留/确认仅关复核层/POST0，报告UI9 passed27.3s；G 报告概况去同义重复、失败安全摘要+下一步、缺失指标紧凑(0保持0)，9 passed27.3s。独立目视工具超时，D/G **VISUAL_NOT_VERIFIED**，1500+规模与真实SDK/硬件/PG/Picker/生产未验，待新SHA CI一次查询。
- **2026-12-24 #20 AI审核候选互斥（`dce55def4`）— SQLite定向LOCALLY_VERIFIED**：正/负/unannotated/annotated/partial过滤均排除review flags，needs_review优先独立；四类对象API对账3 passed3.42s。Postgres filter源码同步但未实时DB验；默认入口与全站目视/完整分页未验，#20仍PARTIAL不整项关闭。
- **2026-12-24 #31 服务节点卡片键盘选择首片（`cc12ef2df`,`7baec99f9`）— Chrome定向LOCALLY_VERIFIED**：卡片可focus，Enter/Space/空白点击仅选择既有操作节点并aria-current；内部summary Enter/点击仍展开详情且不误选；独立操作按钮仍需自身激活。native-service-nodes定向1 passed6.7s。完整Tab顺序/真实节点/独立视觉未验，#31仍PARTIAL不整项关闭。
- **2026-12-24 第128轮后独立增量（`7b17329ee`,`685a0e545`,`81f2010b7`,`41274611b`,`e40fd27bc`,`a4ce2904e`,`345574f72`,`89ff8ea3e`,`ee74269f5`,`a7e2c730e`）— 本地定向LOCALLY_VERIFIED**：认证校验422脱敏、失败保存前无旧secret迁移、逐chip精度矩阵贯穿Agent/detect/resolve/Vue、Ascend显式精度交集、来源重试按失败对象归并、observation-bound不透明candidate_id、旧static逐项重试/恢复区及归并后索引修复、写锁前观测变异反例、真实RKNN探针带采集时间防止心跳刷新陈旧证据分别独立提交；P0/P1功能链结果见handoff顶部。最终组合：backend error_contract+discovery+portable+deploy_secrets+dynamic **107 passed**；Chrome create evidence+environment detection+discovery **5 passed**；旧static函数VM **4 passed**、真实Chrome DOM片段 **1 passed**（截图artifacts，旧完整菜单未跑）。以上局部验证不代表当前HEAD全量套件；V4 #20–21及其余队列仍未整体关闭；强制持久化目标/精度绑定未审批，真实SDK/硬件/生产/CI未验。
- **2026-12-24 第148轮后独立验收（`ed3ae4dd5`,`7f9a9daa8`,`76621405a`,`d736d93`,`d0a46464b`）— LOCAL定向/LOCALLY_VERIFIED，P0-3 NOT_VERIFIED待审批**：POST Agent候选environment_id与锁内全节点重核（撤授权/离线/过期/移除/201尾页）、部分坏chip矩阵不拖垮健康节点、ONNX runtime时效独立于RKNN探针、整来源不可读重试保留可见失败与范围双端修复；内置RKNN探针无逐芯片精度可信来源→v66 not_checked/正式detect missing，仅合同测试，扩Agent上报/周期重探需审批。组合 backend **131 passed**、Chrome **11 passed**、legacyVM **6 passed**；真SDK/硬件/生产/CI未验。
- **V4 #31 服务节点切节点旧回执/鼠标选择（`f85932be2`，Chrome定向LOCALLY_VERIFIED）**：修pointer closest把article自身tabindex当interactive导致普通文本点击不选中；忙碌时由chooseActionNode阻止卡片切换（对齐select disabled）；A回执成功后切B清旧actionResult、删除成功仍保留。Chrome新场景含held在途+切换+B操作 **3 passed8.0s**；在途旋转/删除响应、真实节点/视觉仍未全验，#31不整项关闭。
- **2026-12-24 第148轮后独立验收续修（`0ac8b3d65`,`7a7adcadf`,`9f595ac15`,`c4ba08b5e`,`5b31a6f45`）— LOCAL定向**：重试后scope按来源组同步、host/configured Python/remote live失败正确标记unavailable、ONNX环境身份补测、无关无ID失败不覆盖原失败、真正空结果成功无候选分别提交。Round163组合backend **133 passed**、Chrome **12 passed**、旧VM **6 passed**；P0-3真实精度仍待审批，未完整关闭全部队列。
- **2026-12-25 第168轮后独立验收增量（`3fb1d3b9e`,`219ef444e`,`7fec971fd`,`3b4effead`）— LOCAL定向**：Agent真实connection_mode/实际解释器环境身份/心跳身份分离；RKNN显式矩阵存在性与规范化键冲突统一；连续重试去重/source alias invalid_snapshot/真实旧版菜单可见验证；V4#31刷新移除与403旧选择清理/延迟回执保护。P0-3只提交最小技术方案待审批，未改Agent核心/真实SDK；未关闭长期全部队列。
- **2026-12-25 发布候选42.24.615 四项返修（`475625dcf`,`10213dd46`,`33248851f`;版本`49505084b`）— LOCAL定向**：supported_chips统一归一化+坏上报按节点/工具链隔离（健康RKNN ready/坏节点ONNX保留）；双端同源两错组重试2→2→2→1→0、主列已有候选不算恢复、旧scope/notice可见；V4#31打开编辑在403/目标移除后PATCH0并明确失效原因、500保留合法编辑恰1。相关后端114、Vue/旧static及真实菜单、节点8+5 passed。发布/真实硬件/SDK/CI未验；长期V4未销账。
- **2026-12-25 42.24.615 CI返修（`9582b54fa`,`3c7bf9e67`）— LOCAL定向**：旧版app/styles缓存键改单调未使用42.25.639（版本仍42.24.615）；legacy RKNN UI两例补formal catalog implemented/per-chip facts及资源逐chip矩阵，缺证据int8禁用、合法rk3568 int8校准POST保留；rockchip auto-convert歧义夹具补逐chip fp16，新缺矩阵零候选负例。Node16/Chrome2/training3通过；等待新SHA推送及一次CI结果。
- **2026-12-25 42.24.615 CI返修第二轮（`98cdab4e6`,`4c7ede895`,`e7e2a16ac`）— LOCAL定向+CI待验**：main.mjs入口key统一42.25.639，七Node42通过；存储四步重扫测试改owning-region新增/刷新存储源，真实Chrome1通过；training-wall trace证据定位后台页rAF导致scrollIntoView卡住，补bringToFront未改超时/规模断言（本机不跑规模）。待新SHA推送+同SHA CI。
- **2026-12-25 42.24.615 CI返修第五轮（`7a2442038`,`332b9dd2a`,`2f6064534`,`4af866ec9`）— LOCAL定向+CI_PENDING**：app-shell reduced-motion 不再依赖 0.01ms `animationstart`，以新 MutationObserver 断言本次实际弹窗三层的 computed `1e-05s` 且保留正常动画/顶层 Escape/焦点/body 解锁；ScenarioValidation 抽屉滚动锁残留经锁定 EP `useLockscreen` 快速重开状态与现有 App `releaseStaleModalLock` 未覆盖确认，新增共享 `modal-lock.ts` 空闲检查、抽屉最终 `@closed` 延迟 240ms（晚于 EP 200ms cleanup 且 detailId guard）清锁；保留快速重开/其它可见弹窗/焦点/滚动，algorithm 嵌套锁/宽度回归通过；训练墙 Escape 前 poll 进入动画结束+焦点在当前 dialog，并断言 hash URL 清 task 保留 cursor。Chrome 单 worker：app-shell 9.4s、抽屉 8.1s（禁用 App end 事件时修前 failed/修后 8.0s）、嵌套 6.9s、单行小夹具 4.5s；vue-tsc、两套 build通过。1500+ 规模本机未跑，待新 SHA CI；长期V4不销账。
- **2026-12-25 42.24.615 CI返修第四轮（`e10d0e74d`,`a14887ef8`,`8bcc0ca15`）— 测试LOCALLY_VERIFIED / 训练墙CI_PENDING**：任务A权限只把状态/进度断言限定到 CANCEL_REQUESTED+100% 的同一行（实际为「已请求取消」「100% · 正在停止」）；任务B 390×844 用现有 checkbox 锁行点详情，不恢复隐藏任务ID列；任务C CI trace证明换样后新弹窗 busy 期间 Escape 被 Element Plus 正常屏蔽，等新实例复核回执就绪（表单可编辑+焦点在弹窗内）再发原 Escape，400ms诊断延迟可重现并验证；任务D trace/DOM证明 125% 下旧流程报告行仍在、ID列正常隐藏，改按「更多任务操作：legacy-only-scale」可访问身份唯一锁行+可见名断言、同按钮滚动并打开对应旧任务详情。产品源码/VERSION/缓存键/Workflow 未改；Chrome A+B 2 passed 8.1s、C 1 passed 18.2s；规模用例本机未跑，待新SHA GitHub-hosted CI；长期V4不销账。
- **2026-12-25 42.24.615 CI返修第三轮（`c29ce07e8`,`6c4f503e0`）— LOCAL定向+CI待验**：AI任务测试按AI标注任务区限定新建任务link可见+toHaveCSS，Chrome1通过；新trace否定后台rAF假设，最后卡在zoom125截图后的scrollIntoViewIfNeeded；保留原浏览器证据并把等待改可观测原生DOM scroll+计数/耗时日志，未放宽规模/分页/历史断言。待新SHA CI。
- **V4 #20–21前端请求补证（`cf2473aad`，Chrome定向）**：素材库Chrome用例补正/负tab `sample_kind`请求与清除annotation_state覆盖，1 passed5.9s；结合已有SQLite四类互斥API的3 passed，仍缺实际PG/Picker全链与独立目视/产品默认入口确认。
- **V4 #31 Tab顺序补证（`aea8f5005`，Chrome定向）**：选中节点卡后Tab→内部原生summary获得焦点并展开，Shift+Tab→卡片焦点/aria-current保持；native-service-nodes **2 passed6.9s**。仍缺完整全页Tab/真实节点/独立视觉，不整项关闭。

## 2026-12-24 增量《转换环境全端能力发现与跨页面UIUX整改》批次1

- **A/隐藏字段与认证绑定（`f39175d25`）— LOCALLY_VERIFIED**：Vue `ConversionResourceEditor` 按位置/工具链白名单构造payload并监听mode/kind/base_url清除旧key；旧 `static/app.js` toggle/save同样清key且只发当前位置/当前厂商字段；后端 `DeployResourceReq`+service create/update独立校验，非法组合422且无文件/secret写入；update同remote身份(kind+base_url)不换位置留空沿用旧secret_ref，URL/kind/mode改且无新key时摘除活资源引用、不删除旧secret字节，提供新key才重新绑定。真实Chrome新2 passed10.6s，后端3 passed0.54s，旧版两函数VM门控2 passed，build/syntax通过；未完成A剩余候选/检测失效迟到响应、旧版整页Chrome、B/C/三位置能力与寒武纪。证据 `next127-resource-editor-whitelist3`。
- **B/检测loading、统计、筛选冲突（`11494c7e4`）— LOCALLY_VERIFIED**：起步loading与读回loading按资源+操作分开（startingId/readingId/localChecking各自aria-busy/error），检测受理显示“检测中”、检测按钮禁用而读回可用且不复发启动；统一detectionCategory后，仅 status=ready且detection=available 算通过，冲突/缺字段/未知→待核验，unavailable/failed分别归工具不可用/请求失败且“未通过”总组合并；summary、明细、全部筛选共用同源分类，筛选保留匹配/总数。真实Chrome新增2 passed（连同A资源白名单 **4 passed14.0s**），证据 `next127-conversion-env-detection`。未补ConversionCreate按新证据禁用/清选、旧版检测UI/筛选、芯片/目标声明匹配。
- **B/创建选项证据门控（`939d738e6`）— LOCALLY_VERIFIED**：`ConversionCreate.resourceBlockReason` 对显式detection按expired/checking/not_checked/unavailable/failed/未知禁用并显示原因；status ready与available冲突或字段缺失→待核验；要求已声明当前target、chip(id/sdk_code/code)与precision，不匹配禁用/说明；旧无detection envelope保持status兼容，服务端resolve/提交权威仍保留；watch在target/chip/precision/resources变化时撤销已选失效资源。真实Chrome新1 passed7.8s（`next127-conversion-create-evidence2`）+既有转换选择器回归1 passed（`next127-conversion-create-evidence`）；未改旧版创建选择/整条三位置发现。
- **C/七处业务按钮归属（`b09fd1112`）— LOCALLY_VERIFIED / VISUAL_NOT_VERIFIED**：移除七页对全局#workspace-page-actions的Teleport挂载，原事件/权限/禁用保持；新增部署资源→转换资源工具栏；刷新存储源(明确名)/新增存储源→素材存储header；新增视觉模型→视觉模型panel；新建任务(router-link)→AI任务列表工具栏；创建自动清洗任务→清洗header邻刷新；新建评测→评测历史mbar仅非batch；上传.pt母模型→母模型资产tab header。App共享宿主保留未改，未全局隐藏。真实Chrome七页8定向用例通过（AI任务首轮新断言link误当button失败修正后复测1 passed4.6s），证据`next127-workspace-actions-placement`/`next127-ai-tasks-action-placement`；未完整套件/独立视觉/真实缩放。
- **A残余/本机SDK路径指纹（`df280c484`）— LOCALLY_VERIFIED**：先失败反例（旧fingerprint漏ultralytics_python等），现8个本机配置路径全纳入environment_fingerprint与resource_configuration_key；任一SDK入口/目录文件变化→旧观测expired/local_environment_changed，防止创建页继续见available；只改name/remark不重置既有config_revision/观测的既有测试仍过。unit6 passed0.18s（新增8路径多实例），API回归2 passed0.19s。未覆盖镜像/代理身份/旧版页面/迟到响应，不报整项完成。
- **旧版转换资源卡/检测反馈（`f88deab63`）— 旧版真实函数VM隔离LOCALLY_VERIFIED**：旧卡只看status ready、toast只看status且检测无busy。现deployResourceState/Pill与Vue同口径：仅ready+available绿/is-ready/可用，冲突未知→待核验，expired/checking/failed/unavailable明确标签并保留detection.error，旧无detection兼容；卡片data-resource-id/data-deploy-detect，检测按钮aria-busy+spinner+disabled，finally恢复，toast canonical。Node VM真实函数2 passed（9类卡、held检测、expired响应），计算逻辑总4 passed；未跑旧版完整浏览器/筛选/三位置能力。
- **远程转换health能力/版本对齐（`e971b5d22`,`90bfe9e17`）— LOCALLY_VERIFIED**：TDD红在remote health无rknn supported_chips/precisions，平台只取top→ready+空chips、server version冒充SDK版本、旧缺字段仍ready。现remote detect_tools/health透传候选芯片与已验证fp16/int8，平台兼容top/tools/rknn_probe/rknn多形状、SDK version仅tools.rknn_version/versions.rknn_toolkit2；缺target/chip/precision→missing清空能力数组并说明远程可达但未上报。API2+health1+secrets3合计5 passed0.58s。未调用真实远程、未开远程执行/新读取协议，不把health可达当远程寒武纪可用。
- **Agent节点级能力展示/选芯片门控（`3065085f1`）— LOCALLY_VERIFIED**：后端已有每node supported_chips/precisions，环境卡之前只join名字、创建选项只信union。现环境卡按node逐行展示岗位能力与平台调度不锁单机；ConversionCreate按当前chip过滤节点级证据，候选池只列匹配节点，汇总与node冲突/缺节点证据→禁用待核验。Chrome新增Agent池与创建候选断言连同既有用例4 passed12.6s（`next127-agent-validation`）；未真实Agent/硬件或改变调度。
- **远程失败清旧能力（`c85cb4f78`）— LOCALLY_VERIFIED**：先TDD红（supported_precisions/version残留），现缺地址与请求异常清空targets/chips/precisions/version并missing，保留服务错误，不给旧能力继续展示/选用；API3 passed0.25s。未真实远程/执行。
- **远程缺SDK版本不冒用服务版本（`c606943b1`）— LOCALLY_VERIFIED**：红测为chips/precisions在但tools.rknn_version缺，旧if跳过覆盖留server版本。现rockchip总从tools.rknn_version/versions.rknn_toolkit2给SDK version，缺失为空；回归4 passed0.41s。未真实远程/执行。
- **旧版无detection状态兼容（`823c30d40`）— 旧版函数VM隔离**：红测旧missing/unavailable被新canonical当待核验。现无detection记录依旧status语义：ready绿可用、missing/unavailable不可用、failed失败、unchecked未检测且pill保旧label；有detection仍canonical。node tests 4 passed含旧payload whitelist；未完整旧版浏览器。
- **Agent节点chip×precision交集（`5c602a538`）— LOCALLY_VERIFIED**：上一轮chip按node但precision只union，池甲乙可拼成不存在组合。现matchingAgentNodes同时按node.chips+precisions筛选当前选择；chip选rk3588仅列甲(fp16)，切int8无匹配→option禁用说明同时支持芯片与精度且解除选择。真实Chrome1 passed7.2s（`next127-agent-precision-combo2`），vue-tsc shadow修正后build通过；未真实节点/调度。
- **等价远程URL身份（`c3d18a4c3`）— LOCALLY_VERIFIED**：TDD红为尾斜杠/首尾空格等价地址被当新地址摘key清ready。现create/update规范化base_url，SDK比较与secret复用都以规范化URL判断；等价地址保留secret/config_revision/detection，真变地址/切Agent仍detach且旧密钥字节不删。API4 passed0.45s+display/probe回归2 passed0.37s；未真实远程。
- **三位置统一发现新契约 — APPROVED，首片IMPLEMENTED/LOCALLY_VERIFIED，总项未完成**：用户正式批准范围见审批件（已更新APPROVED），不含远程/Agent寒武纪执行、真实SDK/硬件。`d37251824`落地独立v66只读查询后端/spawn schema适配：raw JSON不迁移旧Key、local/remote已有观测+Agent实时注册逐节点矩阵、稳定candidate id/原因/证据时效/局部failures、同源双向过滤；API2 passed0.35s验证legacy inline secret零写/无泄漏、chip×precision查询一致、离线与过期。尚未接Vue/旧版UI、未实现未登记多环境真实探测、远程授权只读协议与寒武纪候选合同完整补全、真实环境验证。
- **统一发现Vue首版（`3951901bb`）— LOCALLY_VERIFIED / 总项未完成**：API封装严格响应校验+资源页只读发现面板按mode/chip/precision查询，独立loading/error、匹配/总数、三来源候选矩阵/证据时长/原因、局部failure保留成功；明确只读不作保存/检测。Chrome1 passed4.9s（`next127-conversion-discovery-ui3`），无save/detect/convert请求。未旧版UI/多环境真实发现/保存前重核/寒武纪候选。
- **发现查询旧响应隔离（`cf311e129`）— LOCALLY_VERIFIED**：mode/chip/precision变化watch取消在途discovery并清旧候选；Chrome扩展改chip后旧3候选/统计消失仍0写请求，1 passed4.7s（`next127-conversion-discovery-stale`）。未慢在途竞态专项/旧版。
- **旧版static发现首版（`61cafea16`）— 真实函数VM隔离**：旧资源页仅增只读“读取环境信息”入口/结果区；v66 POST、自有busy/aria-busy、匹配/总数候选证据/部分failure、错误说明，未调用save/detect且不写state；VM真实函数新增1例总5 passed；未完整旧版浏览器。
- **当前宿主未登记候选（`0eee27cd3`）— LOCALLY_VERIFIED**：API以纯宿主/包元数据输出未登记Python当前环境候选，state not_checked/selectable false/targets&chips空/SDK版本空，不import SDK/不子进程/不扫目录；API2 passed0.45s。仍仅当前宿主，多环境/容器未覆盖。
- **发现损坏快照部分失败（`9540a24a6`）— LOCALLY_VERIFIED**：JSON损坏/读取异常记resource_snapshot_unreadable failure，保留宿主等其它源、不覆盖文件；API3 passed0.54s。未UI/旧版专项。
- **发现响应计数完整性（`d1a0ee836`）— LOCALLY_VERIFIED**：客户端严验total/matched安全整数、matched=items.length、counts符合items，畸形响应alert拒绝不显示；Chrome1 passed4.5s（`next127-conversion-discovery-integrity`）。
- **Agent既有ONNX候选（`3c249405a`）— LOCALLY_VERIFIED**：按节点capability分别声明RKNN/ONNX候选不同ID，ONNX只targets onnx、空chip矩阵不造假；在线授权conversion才available。API3 passed0.40s。未寒武纪/真实节点。
- **发现文本旧密钥脱敏（`4cefd17f8`）— LOCALLY_VERIFIED**：旧inline api_key若在历史message中也会被原因字段泄漏；现最终整包递归redacted，raw不迁移不写回。API3 passed0.45s。未全站日志审计。
- **脱敏保结构字段（`ebcff5a56`）— LOCALLY_VERIFIED**：literal key=available不再破坏state/mode/counts等枚举/身份，仅文本脱敏；API4 passed0.45s。
- **宿主元数据失败隔离（`323e94af8`）— LOCALLY_VERIFIED**：host_runtime_unreadable failure，保留其它成功候选与文件未写；API5 passed0.48s。
- **远程轻量发现协议首片（`ce584abc8`）— LOCALLY_VERIFIED**：remote server新增GET /api/deploy/discovery仅运行进程元数据/包版本，无SDK import/subprocess/detect_tools/写，空能力待检测、不泄密钥；unit2 passed0.16s。**平台v66尚未live读取此端点/前端未接**。
- **v66 live远程元数据（`9d34e6de0`）— 后端LOCALLY_VERIFIED**：live_remote显式开启、仅secret_ref已登记远程服务端读、timeout/禁重定向/64K限制/身份校验，追加not_checked不可选元数据候选，失败保留缓存候选；8 passed0.87s。未前端开关/真实远程。
- **Vue live远程显式开关（`1ff87ab40`）— LOCALLY_VERIFIED**：默认关闭不发远程live；勾选才query live_remote true，变更清旧结果/取消；Chrome1 passed4.4s（`next127-conversion-discovery-live2`）。未旧版live/真实远程。
- **旧版live远程显式开关（`fc29c7f95`）— 旧版函数VM隔离**：checkbox默认关；勾选body={live_remote:true}，否则{}；无保存/检测写；VM5 passed总。未完整浏览器。
- **旧版live切换旧响应隔离（`f650fa231`）— VM隔离**：read token随toggle递增、旧结果/迟到响应丢弃、busy恢复；VM5 passed总。
- **旧版发现筛选控件（`37f25a1dd`）— VM隔离**：position/chip/precision非空进同源query、变更清旧结果token，live显式；VM5 passed总。
- **live远程只认HTTP200（`2e48cbf2c`）— LOCALLY_VERIFIED**：拒绝3xx body冒充元数据，显式allow_redirects false/timeout/secret header测试；9 passed0.75s。未真实远程安全审计。
- **live远程路由端到端测试（`76f3807d8`）— LOCALLY_VERIFIED**：FastAPI client验证默认不触网、显式live仅1次只读GET、store Key只在header、响应无secret，追加metadata候选；10 passed0.72s。未真实远程。
- **候选进入编辑首片（`d15ba6b89`）— LOCALLY_VERIFIED**：selectable+resource_id候选可打开既有编辑dialog，缺失快照明确不保存；Agent/不可选/未登记无入口。Chrome1 passed4.6s（`next127-conversion-discovery-select`）。未保存前重核。
- **旧版候选编辑入口（`e49e796b8`）— VM隔离**：selectable+安全resource_id候选显示并调用既有editDeployResource，无Agent/未登记入口；VM5 passed总。未完整旧版浏览器。
- **Agent候选无编辑入口（`120075e9b`）— LOCALLY_VERIFIED**：Chrome3候选仅1个选用编辑按钮，selectable Agent无resource_id不暴露；1 passed5.2s。未生产改动。
- **旧版候选ID白名单（`39719b85a`）— VM隔离**：非法ID不再清洗后误编辑其他资源，严格白名单才渲染入口；VM5 passed总。
- **live远程响应边界验证（`16ef58fe6`）— LOCALLY_VERIFIED**：超64K与错误server身份均拒绝；11 passed0.82s。未生产改动/真实远程。
- **live远程元数据完整性（`50cf3897e`）— LOCALLY_VERIFIED**：environment缺executable/version/machine拒绝为空身份候选并局部failure；11 passed0.66s。
- **live远端包元数据白名单（`1bd424819`）— LOCALLY_VERIFIED**：packages只取4已知包非空字符串截80，未知键/嵌套丢弃；11 passed0.85s。
- **环境引用脱路径（`516761eaf`）— LOCALLY_VERIFIED**：environment_id改稳定不可逆hash前缀，仍可筛选但响应不含interpreter/root路径；11 passed0.80s。未真实权限。
- **远程发现HTTP路由鉴权（`0ee590186`）— LOCALLY_VERIFIED**：TestClient缺header401/正确key200、空能力待检测、不触detect_tools、无secret；3 passed0.27s。未生产改动。

## 2026-12-24 接续批次（基于 127ce6369，42.24.614）

- **P0 Sophon 数值真实性 — LOCALLY_VERIFIED / SDK_REAL_NOT_VERIFIED**：提交 `3e39bb3b3`。根因 split mode 只比较 BMODEL↔TPU 且 TOP 参考未核源输出合同，空交集/只有中间张量仍可写 `passed_synthetic_reference`。`sophon_numeric.compare_sophon_outputs` 逐阶段按源 ONNX 合同校验完整最终输出、唯一绑定/shape/dtype/有限性/实际共同张量覆盖及官方完整报告，TOP↔TPU 与 BMODEL↔TPU 均重跑并绑定同 attempt/输入/ONNX/摘要；恢复也重放 TOP↔TPU并保留 FP16/FP32 隔离。新增/更新定向：numeric integrity+artifact retention **44 passed**、conversion具名19 passed、supplemental具名30 passed；无真实SDK。
- **P0 Sophon SDK 比较能力 — LOCALLY_VERIFIED / SDK_REAL_NOT_VERIFIED**：提交 `d204b14bd`。探针只以同名/同形/有限值明确相等和明显不等样本验证，正向 rc0+完整全通过 CSV，负向需非零 rc+完整失败 CSV；崩溃/空报告/缺行/rc矛盾/常成功均拒绝；空交集、缺失输出、重复、非法shape/dtype/非有限由平台前置合同拒绝，不再要求官方交集比较器拒绝坏输入。numeric 31 passed（含新增4行为）；真实SDK未验证。
- **P0 Sophon S6 续跑 — LOCALLY_VERIFIED**：提交 `3394c07f9`。根因所有400/409/413/422被当未受理；新结构化分类保留 `CONVERSION_CREATE_IN_PROGRESS` 与未知原 request_id；通用409 Conflict只读原任务，pending/身份冲突保留，仅权威 found=false,pending=false才回到检查点；回执核完整参数/task/源/资源时序。真实 Chrome `native-sophon-recovery.spec.ts` **11 passed21.8s**；截图/失败trace在 `next127-s6-green`、`next127-s6-evidence`、`next127-s6-red`。
- **P1-10 训练背景确认 — LOCALLY_VERIFIED（主要可达路径）/ VISUAL_NOT_VERIFIED**：提交 `576a12780`。先纠正旧 `4bf57fc33` 断言位于 derived 内又要求 frozen 的不可达证据，移除并把正/负例移到可达 mixed/frozen/fixed-zip/advanced；`TrainingCreate.vue`显式稳定业务范围身份同步失效背景确认/旧预览/诊断/排除/回执/finalConfirm，普通priority不清、固定ZIP预览不被确认布尔清除，提交前及stillCurrent重核。真实Chrome **25 passed**两批，证据 `next127-train-red`（负向）与 `next127-train-evidence`（mixed/frozen cleared/reconfirmed截图）。仍缺逐类范围变化专门用例及独立视觉。
- **P1-13 存储导入范围/计数 — LOCALLY_VERIFIED（隔离Chrome及真实隔离HTTP）**：提交 `264eabf56`。`dataset_yaml`进入持久化扫描范围/任务解析路径核验；a→b失效，缺失/null不猜；恢复原请求/解析证据，无证据只读重查且AWAITING停止自动轮询；质量/类别映射变更重置复核；imported仅安全整数非负，缺失/null/空白/布尔/负/小数/非有限拒绝伪造0并覆盖SUCCEEDED/PARTIAL_SUCCESS。Chrome **14 passed57.4s**，真实隔离服务 **1 passed13.0s**；证据 `next127-storage-yaml-green`、`next127-storage-green2`、`next127-storage-http-green`；原“11 passed”记录保留为历史。真实服务新增dataset_yaml拒绝路径未单独注入。
- **P1-14 提示词未知回执 — IMPLEMENTED+LOCALLY_VERIFIED（仅客户端防重）/ 服务端幂等 NOT_VERIFIED**：提交 `01de3f93f`。新增/编辑/删除明确4xx与网络/5xx/缺ID/错ID区分，未知时草稿与 actor/project sessionStorage pending保留，刷新恢复并禁写，不自动重放；列表读取只呈现人工核验差异不判定成功；人工结束待核验后才允许新的主动保存。Chrome `ai-prompt-library.spec.ts` **4 passed15.0s**。服务端仍以随机uuid创建、无request_id幂等；已提出需授权的 request_id/持久回执最小兼容设计，未改公共API/Schema，不能宣称服务端幂等。
- **Sophon BM1688 保留专项 — 源码审计/隔离合同已验证；R2/R3 待独立审查**：决策/依赖核验/资源治理方案见 `docs/architecture/SOPHON_BM1688_RECOVERY_DECISION_20261224.md`。保留R1白名单不含TPU_REFERENCE_MISSING；不启用debug/cache_skip/替换输入；R2/R3新执行入口、多依赖解析、资源预算治理未实现未授权。`SDK_REAL_NOT_VERIFIED`、`HARDWARE_PENDING`。
- **V4 #27 视频切帧 — LOCALLY_VERIFIED / VISUAL_NOT_VERIFIED**：提交 `9048e9d73`。严格区分真实0与未知帧数（列表/摘要/详情不再把缺失/null归一0）；跨页上一帧/下一帧、125%缩放、原页保留、关闭恢复opener焦点与滚动；Esc只关放大层；A→B→A迟到详情回包由detailEpoch丢弃；缩略图原身份404→重试成功。真实Chrome `native-video-tasks.spec.ts` **5 passed16.0s**；证据 `next127-video-green`、`next127-video-full`，负向trace `next127-video-red`。未独立目视/真实缩放。
- **V4 #29 自动清洗执行回执 — LOCALLY_VERIFIED（隔离Chrome）/ 真实worker本项未重跑**：提交 `007695603`。根因把后端 `ok:false` 的部分成功（processed_ids非空+failed_items）误判回执无效并落入未知；有效success/partial/failed统一严格分类，成功保留防重pending、部分成功warning、失败error且未处理素材不冒充processed，有效结果清除链接确认pending；畸形/未知仍保留待核对且零自动重放。真实Chrome `native-cleaning.spec.mjs` **8 passed17.3s**（新增四态断言+原范围/剔除计划/结果身份回归），证据 `next127-cleaning-green`/`next127-cleaning-outcomes`，改前失败trace `next127-cleaning-red`。未重跑真实worker套件或独立目视。
- **V4 #28 AI 创建切步与待核验 — LOCALLY_VERIFIED / VISUAL_NOT_VERIFIED**：提交 `fce54d387`。根因 `previousStep`未取消在途 summary校验，返回步骤后迟到冻结回执仍自动step3；现先`reads.cancel('summary')`丢弃旧异步、保留待核验journal与选择/配置/预览，返回后通过“核对原冻结”显式恢复再创建。真实Chrome `native-ai-create.spec.ts` **1 passed7.2s**（held `/annotation-selections` edited回执→上一步→释放仍待核验/confirm0→核对→创建1次），相邻 `native-ai-frozen-recovery.spec.ts` **3 passed10.4s**；证据 `next127-aicreate-green4`/`next127-aicreate-frozen2`，改前失败trace `next127-aicreate-red2`。未独立目视/窄屏。
- **V4 #30 标签管理错误/回执反馈 — 子项LOCALLY_VERIFIED / VISUAL_NOT_VERIFIED**：提交 `a0b6ada71`。根因保存前预置unknown、正常慢写隐藏保存按钮并显示“保存结果待核对”，写后读回失败还会误按明确4xx清unknown。现明确writeLabel 4xx才复位并字段错误；网络/5xx/写后回读失败保留unknown与“核对保存结果”，正常等待只显示真实loading，读回确认后恢复。Chrome `label-management.spec.ts`具名原目录CRUD/长名称/引用拒绝+新慢写/失联核对 **2 passed11.2s**，证据 `next127-label-green3`、`next127-label-regression`，改前失败trace `next127-label-red`。既有长名称/引用/停用/统一审计证据保留，未全量重跑/独立目视。
- **V4 #31 服务节点 — 既有本地证据复核（无代码改动）/ 未完整验收**：重跑 `native-service-nodes.spec.ts`+`service-nodes.spec.ts` **6 passed12.1s**（`next127-nodes-evidence`）；覆盖心跳在线/离线/从未心跳、任务与Worker分离、三类能力分组、显式“未提供独立调度准入证据”、GPU上报/占用、删除取消零写入并焦点恢复、失败保留stale、无离线CSS不挂载Vue。尚缺键盘Enter/Space与行内独立操作专项、真实节点/硬件未验，不报整项关闭。
- **V4 #32～#35 母模型/环境/目录 — 既有本地证据复核（无代码改动）/ 未完整验收**：重跑 `native-training-environments.spec.ts`+`catalog-preview.spec.ts` **14 passed40.1s**（`next127-environment-catalog-evidence`）；覆盖不确定安装跨刷新阻塞不重POST、取消原安装身份、真实探测目录/无能力原因、母模型详情权重/公共资格分离、SHA完整可读单行确认、安全校验确认四要素及取消/Esc零verify回焦、读快照失败stale恢复、厂商整行键盘切芯片而行内按钮独立、失败重试/导航abort、后端标签不冒充SDK就绪、teleported控件主题/焦点/Esc。尚缺真实硬件和部分行内键盘/独立视觉，不报整项关闭。
- **其余V4体验/全站验收 — NOT_VERIFIED/部分旧记录仍开**：#20-21全链、#31-35剩余、U1-U7未覆盖、B/C/D/E与41独立签审未在本批次全部完成；#27/#28/#29/#30仅本地定向/未独立视觉、#29真实worker未重跑、#30全标签套件未重跑，#31-35本轮仅重跑既有回归，不继承旧局部亮点为全站通过。

## P1-13（部分）：存储导入确认绑定权威扫描范围（2026-12-24，42.24.614）

- **LOCALLY_VERIFIED（部分）**：`StorageImport.vue`确认要求任务权威mode/execution/source/prefix/recursive/format完整且与当前表单一致并同步范围，缺字段fail closed；source/prefix/recursive/format变化隐藏确认并提示、恢复才可用。未知确认POST后warning+隐藏按钮，只本人原task GET读回；RUNNING仍禁确认、AWAITING才恢复、明确409可纠正重试；RUNNING按stage显示扫描中/建立索引中；SUCCEEDED/PARTIAL_SUCCESS无imported不伪造0。生产提交`787b56778`,`d00a4c12e`,`6e0eca30a`,`a4562e75b`；完整真实Chrome `storage-import.spec.ts`最后 **11 passed39.7s**（提交至`59bce9154`）。仍待：关闭重开/切项目/查询失败/迟到确认响应专项、真实服务端4xx合同集成；P1-13未整项关闭。

## P1-14（部分）：提示词预览失效（2026-12-24，42.24.614）

- **LOCALLY_VERIFIED子项**：`AiPromptSettings.vue`渲染预览绑定previewEpoch+prompt/labels签名；编辑prompt/labels立即清预览，旧响应仅签名/epoch当前才应用，预览进行中原busy输入disabled保持。真实Chrome `ai-prompt-library.spec.ts` **2 passed4.6s**（含原版本/删除回归）；build通过；提交`a6591884a`。**未完成**：模板新增响应丢失幂等创建/待核验、编辑删除未知回执、API/后端幂等身份均待；不把本子项当整项完成。

## P1-10（部分）：显式成功mutator失效背景确认（2026-12-24，42.24.614）

- **LOCALLY_VERIFIED（部分）**：全局响应式canonical身份/watch/generation及标签group/checkbox事件试接均误伤合法frozen提交，已全部撤回未提交。生产窄修复`5ff1ebd5d`,`804918834`,`6d59d94e0`：成功setTrain/Train-正负选择、独立Test、排除应用、applied输出标签真实变化、显式splitMode change清背景确认与旧负向/诊断/排除/finalConfirm；普通参数不触发。真实Chrome公共池加负样本2→3旧背景确认自动unchecked并须再确认（`4bf57fc33`，frozen1 passed5.7s），完整native-training此前25 passed1.3m；新label/split行为仅frozen正向通过，无专门负向。仍缺直接标签稳定信号、算法/base/ZIP/历史来源等入口、逐类旧残留与submit复核；P1-10未整体完成。

## P1-12：训练策略保存/刷新竞争与403/409/未知结果（2026-12-24，42.24.614）

- **LOCALLY_VERIFIED**：`TrainingPresets.vue`操作epoch+保存token；PUT暂扣锁按钮/输入；成功回执递增revision并显示绑定版本提示；旧GET较旧revision忽略且恢复权限/提示元数据；dirty普通刷新confirm，取消保草稿，接受重读；加载失败撤旧写权限；403撤canEdit、409 conflict禁旧expected_revision重存并待重读new revision；503/network未知冻结写、不自动重试、确认重读后按新revision保存。未改后端/API。新`training-presets-races.spec.ts` **7 passed9.4s**；原config+precision **6 passed12.4s**；build通过；提交`9b8a4251e`。未真实训练；408/429/400/422未逐项Chrome；P1-10/13/14仍待。

## P1-11：训练策略字段级数值精度（2026-12-24，42.24.614）

- **LOCALLY_VERIFIED**：`TrainingPresets.vue`将统一float3/time0替换字段显式precision：weight_decay4(.0005步长)、time1(.5步长)、lr0 3(.001)、mosaic/fliplr/hsv_s 2(.05)、degrees0(1)；数值范围/默认/null/0合同不变。真实Chrome新2例 **2 passed9.1s**：六模式×阶段初始显示，weight0.0005→.001、time1.5→2.0→回退；六组保存payload精确、恢复默认保存、刷新回读；time null为空/0为0.0/0.5保存。原config Spec **4 passed6.3s**；build通过；提交`e642e21a1`。未真实训练；P1-12同Owner竞争待做。

## Sophon第二次增补：P0-S1~S3 / P1-S4~S5（2026-12-24，42.24.614）

- **LOCALLY_VERIFIED / SDK_REAL_NOT_VERIFIED**：S1严格源→实际输出一一绑定、空/重复/歧义/多对一/额外拒绝、NPZ重复成员拒绝；S2从冻结ONNX读name/shape/dtype，TPU与BMODEL独立验证且映射一致后才比较，两方同错shape/NaN/空/dtype/extra均在npz_tool前阻断，动态维度无证据fail closed；S3能力预检正/负小NPZ+完整CSV，拒零比较/永远成功/无效报告，原报告全集覆盖与阈值保留；S4恢复候选精度与请求必须一致且仅FP16可走supplemental，FP32普通R1保留；S5诊断图原文件sha+预处理tensor_sha双层唯一，重复像素/元数据/记录阻断，覆盖/阈值原样。
- 新numeric integrity测试+S5负向，六Sophon套件 **167 passed4 skipped55.75s**；提交`a6c761888`；示例fake改为实际比较/写CSV，无降低业务断言。**P1-S6已实施/真实Chrome定向**：明确409/422未受理才释放当前作用域旧intent回检查点再选合法ONNX；未知/刷新/pending/found=false/身份冲突保留同一request_id核验直至匹配受理；弹窗明示来源/芯片/精度/当前/下一阶段。原Spec+3新S6 **6 passed13.1s**，新S6 **3 passed8.3s**，build通过，提交`19425deea`。S2动态输出运行时证据未补，S3真实生产SDK报告格式/空交集待真实验收，产品/GT/硬件边界未改。

## Sophon P0：官方v1.30.2清理生命周期与任务级TPU输出保留（2026-12-24，42.24.614）

- **LOCALLY_VERIFIED（仅合成service夹具）/ SDK_REAL_NOT_VERIFIED / HARDWARE_PENDING**：定位model_deploy默认cleanup自动删TPU NPZ导致平台file_record缺参考。方案A：实测三官方v1.30.2源文件SHA256证明后，仅兼容env、split BM1688追加`--gen_test_input`（显式原test_input/reference时官方忽略输入生成但跳过NPZ清理登记）；保留skip_validation/原阈值，无debug/cache_skip/全局改。未证明SDK不启用；缺/空/符号链接TPU输出记TPU_REFERENCE_MISSING候选证据并抛SOPHON_TPU_REFERENCE_MISSING，不产生通过validation。原R1 BMODEL续验/ONNX续转未改；新增R2 TPU MLIR推理恢复、R3 TOP MLIR恢复编译、隔离复制中介/完整MLIR依赖解析未实现，历史失败需原完整检查点方可按既有入口恢复；不追认旧产物。
- 新cleanup-aware小夹具 **6 passed0.84s**；原Sophon四套件 **134 passed4 skipped35.94s**；提交`7e76c00d3`。官方三文件SHA256见handoff，原始下载仅ignored artifacts不入git。未真实SDK/转换/硬件；后续授权环境按handoff最小验收步骤只读版本/源hash及白名单小合成对照，debug仅候选未启用。未新增磁盘预检/R2-R3等仍在未完成清单。

## P0-02：转负样本池预检/确认/提交同身份（2026-12-24，42.24.614）

- **LOCALLY_VERIFIED**：`NativeReviewTransfer.vue`预览存完整packet+捕获target/category labels+identity；输入/算法/confirm_absent变化、A-B-A、返回/关闭重开使旧preview/consent/absent无效；epoch/key/open guard旧响应丢弃；提交锁内再核同一preview与当前identity、confirmed eligible，再persist/submit；request_id/revision/逐图回执/撤销/GT证据未改。
- 真实Chrome新例 **1 passed8.0s**：held A预览，切B与回A均confirm_absent false，释放A无预览/0写；503重试；在途分类变更丢弃；最终A两分类 snapshot显示；关闭重开/返回修改清资格；最终重验双击确认只1 POST且body===finalPreview；旧丢失响应只读核验/回执撤销回归 **1 passed5.6s**；build通过；改后1440×900图在`artifacts/test-runs/20261224-v4-p0-02-review-transfer/new4/...`；提交`ec18151da`。单图↔批量切换未独立测、独立目视/缩放未验。

## P0-01：AI模型/提示词满容拒绝不丢历史（2026-12-24，42.24.614）

- **LOCALLY_VERIFIED（memory service）**：lock内先读集合、len>=100模型/len>=200模板HTTP409明确拒新增，在secret/default/publish/persist副作用前；移除items切片，更新既有不拦、历史>cap不截断、停用/引用不自动清。新增`tests/unit/test_ai_configuration_capacity.py` **9 passed0.31s**覆盖99/100/101、199/200/201、失败记录/默认/secret/publish零变化、update成功、两delete保护仍拦截、模型/模板8线程同锁各恰好5 accepted无丢记录；提交`afcb9bb1c`。真实配置/凭据/HTTP层/独立目视未验。

## P1-09：AI配置主页面优先级与说明移位（2026-12-24，42.24.614）

- **LOCALLY_VERIFIED**：移除主页面reference-note；凭据托管/冻结任务/删除引用说明进编辑dialog凭据字段旁；参考素材保存/推理单图说明进通用提示词字段旁；配置能力/脱敏/状态不变。真实Chrome新2例 **2 passed4.9s**：configured主页面有模型/坐标确认/操作无旧note无假secret；dialog说明存在；permission403/read503/abort三failure均无模型行/无verified/summary0→configured恢复→empty安全。原retainedmodels刷新失败用例 **1 passed5.3s**；build通过；改后两张1440×900图在`artifacts/test-runs/20261224-v4-p1-09-ai-config-priorities/run3/`；提交`cf9493894`。独立目视/缩放/真实权限未验。

## P1-08：AI诊断旧sample/receipt身份失效（2026-12-24，42.24.614）

- **LOCALLY_VERIFIED**：`AiModelDiagnostics.vue`输入身份（fileToken/normalized labels/operation/model revision+fields）变化或本地校验失败先清旧sample/verification/confirm；epoch+key防旧verify迟到；确认资格绑定当前有效receipt/revision/sha/boxes；确认一次尝试后禁用直到重验，不自动重试；后端未改。
- 真实Chrome新2例 **2 passed7.6s**：A成功→B/改标签/清空验证失败/segment/matting切换均旧preview+confirm消失、confirmPosts0；B重新验证dblclick确认仅1 POST且body=新receipt/B sha；rev2后旧rev1verify迟到丢弃；unknown确认abort只1 POST且按钮disabled待重验，重验后确认成功。改后3张1440×900图在`artifacts/test-runs/20261224-v4-p1-08-diagnostics-identity/run4/`；build通过；提交`37af3f9f3`。未独立目视/缩放/真实模型后端。

## P1-07：质量覆盖图片计数与零样本默认结论保护（2026-12-24，42.24.614）

- **LOCALLY_VERIFIED**：`QualityCentre.vue`删除label_counts回退；只使用label_images覆盖图数/率，允许跨标签超图片总数；每计数非负整数且≤images，异常响应报错保留旧结果；缺失图计数未提供不截断100；zeroSample images=0不发有效评分图/综合分，明示无素材且默认分非结论，raw折叠保留30等默认值，不改算法。
- 改isolated真实形状zero fixture；quality suite **4 passed9.9s**覆盖单图三人框label_images1 vs label_counts3、单图多标签(各1合计2>1)、缺label_images、零覆盖、过计数/负计数异常保旧恢复、zero images0/overall30/部分100不画有效图；原overview/quality **4 passed12.6s**；build通过；4张1440×900改后图在`artifacts/test-runs/20261224-v4-p1-07-quality-counts/final2/`；提交`ce95724b0`。未独立目视/缩放/真实服务零样本。

## 清洗失败反馈可发现性（2026-12-24，42.24.614）

- **LOCALLY_VERIFIED**：`NativeCleaning.vue`仅新增既有`.cleaning-result-error`的sticky样式（避让App header），复用同一resultError/resultHasData/retryResult无重复状态/按钮。长列表第2页失败保留旧页+禁用依赖操作原逻辑不变；错误/重试在原分页viewport可见（bbox/toBeInViewport/scrollY>200）。
- 真实Chrome目标用例 **1 passed4.0s**；native-cleaning全套 **4 passed11.5s**；build通过。连续1440×900图 before/stale/recovered在`artifacts/test-runs/20261224-v4-cleaning-sticky-failure/run1/...`；提交`6c274d926`。独立目视/缩放/审计tab其他error未新增。

## P2-01：标签统一错误/在途状态区分（2026-12-24，42.24.614）

- **LOCALLY_VERIFIED**：`LabelUnify.vue` split creating/recovering/cancelling；persistent unify_pending仍先写再POST；creating仅主按钮loading/提交中反馈、隐藏恢复warning/读取；503或abort等未知才显示待核；recovering时info状态+输入disabled+仅读取按钮loading、主不loading；409清pending/可重试；cancel单独cancelling。原start/identity/preview/actor/回执合同不改。
- 真实Chrome用例1慢提交真实dblclick→POST1/在途无待核/503后待核/读原任务仅读按钮loading/posts1 **1 passed4.3s**；二/三为409键盘Enter重试（POST总2/受理1）与abort断网→reload仍待核POST1→读original恢复 **2 passed5.2s**；label-management **9 passed16.7s**；native-cleaning stale页去force后 **1 passed3.6s**；build通过。改后1440×900图5张+两JSON在`artifacts/test-runs/20261224-v4-p2-01-label-unify-state/`；提交`c3e4d2245`。未独立目视/缩放；本批disabled改写已清除。

## P1-05：算法编辑弹窗焦点穿透（2026-12-24，42.24.614）

- **LOCALLY_VERIFIED**：真实探针定位Element Plus dropdown focus release抢回Dialog trap焦点。`Algorithms.vue`仅新增编辑dialog的`@open`一次性timer+`@opened`兜底+saving时复用settle；只校正到可见顶层editor内enabled控件或容器，已有enabled内部焦点不动，timer卸载清；无全局keydown/轮询，不改Dropdown/滚动锁/Esc/原layerFocus。
- 真实Chrome新具名例 **1 passed10.5s**（trace）44快照/155focus事件：新/卡片/详情编辑focus inside后续Tab+ShiftTab循环全inside；详情编辑overlays2且Esc只关顶层回详情触发器；503/只读/保存中保护，保存中active不落body；PUT在途Esc不可关，成功回执1。7张1440×900图、timeline57,583B、trace6,374,110B在`artifacts/test-runs/20261224-v4-p1-05-algorithm-focus/final-trace/...`。原单层/CRUD与U3回归通过（U3 8.9s；reduced wait300不改原duration断言）。build通过；提交`88d5118e6`。未独立目视/缩放/全站其他弹窗。

## P1-06/B3/41.6：质量中心真实检查合同与图形化（2026-12-23，42.24.614）

- **IMPLEMENTED + LOCALLY_VERIFIED（独立视觉/缩放待）**：`QualityCentre.vue`归一化真实`images/overall_score/weights/radar/suggestions/label_images`并兼容旧count/score/warnings；显示请求N/实际返回M、综合/100、服务端权重、radar原解释/建议、标签覆盖/率（实际返回分母、缺失/0不造假）；比值/类型/0–100非法响应失败。`QualityCheckChart.vue`离线ECharts固定0–100、长/缺失标签可读、series真实值+aria/data-chart-values。检查失败保留同范围旧值并旁标陈旧，重检在途旧值标非本次；错误按刷新/检查分离重试；scope变化清结果取消在途；同步busy.check防重+checkEpoch防A→B→A旧响应覆盖。API/评分算法/导航未改。
- **定向证据**：真实隔离后端四上传素材真Chrome **1 passed7.5s**：真实POST image_ids4/max_samples4/1次；服务端overall85、六维75/100/100/100/100/0、labels person2/vehicle2/smoke0、suggestions2；图表canvas1126×220、UI均与响应一致（`artifacts/test-runs/20261223-v4-p1-06-quality-chart/real-service/...`）。前端真实Chrome新3例 **3 passed9.4s**：dblclick仅1 POST→首检/503保留旧+陈旧→重试在途/恢复；legacy/无标签/无有效评分/空结果/101异常→恢复；A暂扣切B后释放A隔离+A-B-A代际隔离；4请求/每次4 IDs。原overview/quality **4 passed14.0s**；build通过；提交`b52d89096`。改前reviewer `review-c90dd1c40-quality-result.png`/`-failed.png` 1440×900；改后图见上述目录+`frontend-full/...`。`DSH-V4.md`缺失，41.6无法逐字对照；独立视觉/真实125/150未验。

## B2/B3 真实体验 #4/#5：训练创建三步往返与总览质量返回（2026-12-23，42.24.614）

- **B2 LOCALLY_VERIFIED（复用）**：真实Chrome `native-training` overlay/mixed **2 passed（10.0s）**。overlay真点击三步下一步/上一步/再下一步、摘要2张/优先级37、核验前0POST→确认后1POST、详情保真、任务列表/reload无重放；mixed混合正负摘要3张/组2张并单次受理。截图 `artifacts/test-runs/20261223-v4-b2-training-create/regression/.../vue-creation-*-1440x900.png` 等。真实后端创建/所有错误定位/独立视觉仍待。
- **B3 PARTIAL**：`app-shell` overview+quality **4 passed（12.3s）**：总览覆盖率75.0/失败链接→质量中心同75 progressbar、范围/批次/滚动返回、503恢复、新P1-04身份；重复点“查看待处理”只1 GET，切质量问题后A迟到响应不覆盖、切B只B列表。缺口：未实际驱动`QualityCheckChart` ECharts/标签列表（检查本页素材），41.6图形化未推进，未独立目视；下一步从该图与roadmap41.6做专用真实数据夹具。

## B1 真实体验 #3：素材库选择→正式标注→返回原位（2026-12-23，42.24.614）

- 复用隔离真实后端 `material-workflows --grep desktop Vue opens...` **1 passed（7.3s）**：3卡过滤→选2→批量底栏焦点Enter→精确2项队列→正式编辑原GT框/版本→第二张无旧框→第一张恢复→reload队列保留→返回素材库2选/outside不选/scroll96恢复/GT版本2与框不变/GT写0；证据 `artifacts/test-runs/20261223-v4-b1-material-annotation/regression/` 的 `r23-annotation-return-evidence.json` 与6张截图。P1-03同链路连续键盘/类别切换/保存/删除保存通过（11.2s）。现代画布几何仅截图，独立目视/缩放/数值面积仍待；#4/#5未完成。本轮无新增代码，仅验证汇总。

## U2 真实体验 #2：标签统一主按钮禁用原因/慢提交/未知回执（2026-12-23，42.24.614）

- `LabelUnify.vue`增startBlockReason/title/role=status，canStart由原因空决定；显示提交/预览/待核/进行中/缺来源/目标/预览等禁用原因。慢提交loading/disabled且函数入口canStart同步守卫仍单POST；503保pending/原source/target只能读原任务，409清pending可手动重试。既有原POST身份/恢复/CAS/取消合同未改。
- 真实Chrome：新增“slow submit/unknown receipt” **1 passed（4.1s）**：2次点击尝试(1原生+1解除disabled强制)→POST1，503强点→POST仍1，读original后active待结束且POST1；观测JSON `slowSubmitClickAttempts:2,createPosts:1` 与2张1440×900改后图在 `artifacts/test-runs/20261223-v4-u2-primary-label-unify/slow2/...`。新增409重试 **1 passed（3.7s）**：总POST2/拒绝1/受理1、pending清/重试使能/task merge-1及事后disabled原因。整套 `label-management.spec.ts` **8 passed（15.3s）**；构建通过；提交 `39e377e21`。未独立目视/缩放/真实后端验收其他主按钮。

## U3/U5：正式场景检测详情抽屉体验（2026-12-22 返工后的真实体验 #1，42.24.614）

- `ScenarioValidation.vue`详情open捕获真实opener；close在nextTick仍关闭时归还焦点，支持退场中Enter反向重开；慢读role=status+skeleton，失败alert+重试按钮，重调原detailId不覆盖opener；epoch/身份/明细/结果图保留。App全局兜底未改。
- 真实Chrome新用例 **1 passed（7.9s）**：held详情GET慢读/焦点在overlay/body锁/滚轮不改scroll→放行内容；3轮开关+焦点还原；leave-active期间反向重开并300ms后仍开；2次503保持alert+重试，第三次成功；正常事件含transform0.2/0.14s+overlay background-color与cancel，reduced computed0s。JSON20,462B、trace8,080,381B、3张1440×900图和raw json在 `artifacts/test-runs/20261223-v4-u3-scenario-detail-drawer/final2/native-scenario-detail-sce-58db7-ocus-scroll-lock-and-motion/`；全套2 passed（8.1s）；构建通过；提交`f80ed5138`。未独立目视/缩放/全站其他抽屉。

## P1-04 续：质量中心return_scroll身份绑定（2026-12-23，42.24.614）

- `QualityCentre.vue` pendingScroll改{key,tag,top}，key=`[projectId,tab,filter,cursor]`，scope watcher清旧identity；成功后nextTick与rAF前各核验当前return key/issues key/data key才恢复；同身份失败可重试恢复，filter/cursor/project变化旧420失效。原normal back/filter/cursor与canonicalization保留。
- 真实Chrome新具名例 **1 passed（5.4s）/final rerun5.5s**：pending503=0→同身份retry=420；失败后切all=0且无return_scroll；processed page2 503→回到首批=0且无cursor/return_scroll；p失败后切q=0。JSON观测 `pendingFailureScroll:0,sameIdentityRetryScroll:420,filterInvalidatedScroll:0,cursorInvalidatedScroll:0,projectInvalidatedScroll:0`；全套quality centre **3 passed（11.2s）**；构建通过。五张改后1280×720截图+JSON在 `artifacts/test-runs/20261223-v4-p1-04-return-scroll-identity/final/`；提交 `7148ec2a2`。reviewer未附改前图，独立目视/缩放待。

## P1-03 续：正式标注原图失败恢复/组件错误分离（2026-12-23，42.24.614）

- `AnnotationEditor.vue`独立imageError；原图onerror只走原reload所有者通道，不再显示/可触会清错的组件重试；mount init异常仍mountError并可重试组件。invalidate/context切换重置两错，mount imageError guard。保留Formal load/epoch/草稿/CAS/GT/未知回执。
- 真实Chrome+隔离真实后端 `material-workflows --grep "guards input shortcuts"` **1 passed（11.2s）**：连续两次图片404→错误+重新载入保持、重试组件0、旧框/对象0、无新增GT写入、contentRequests 1→2；解除后第三次请求成功naturalWidth100/画框enabled/shapes0，切回第一张原框恢复。共享AI候选 `ai-editor.spec.ts` **1 passed（3.5s）**；构建通过；改前 `artifacts/test-runs/review-5987879-annotation.png`，改后3张1440×900在 `artifacts/test-runs/20261223-v4-p1-03-annotation-image-recovery/real-final/.../`；提交`6a51c6409`。组件init抛错路径仅代码保留未独立动态夹具；独立目视/缩放待。

## P1-01 续：算法新增/卡片编辑单层，详情编辑双层（2026-12-23，42.24.614）

- `Algorithms.vue`增`editingFromDetail`：edit()显式fromDetail来源；top新增/卡片基本编辑false，仅详情内菜单true；详情dialog只在`activeLayer==='algorithm'`或editor且fromDetail时显示，杜绝无对象“未命名算法”详情。保存/焦点/Esc/版本/删除不变。App全局240ms清锁复核：仍只在无可见el-overlay时清理；U3加250/300ms等待和注入width321px holder探针，确认嵌套关闭不误清锁/width，最后全关清。
- 真实Chrome：新create/card/detail三层来源用例 **1 passed（6.3s）**，U3原回退中断/嵌套 **1 passed（8.6s）**，原canonical CRUD **1 passed（11.2s）**；构建通过。改前图 `artifacts/test-runs/review-5987879-add.png`；改后3张1440×900图在 `artifacts/test-runs/20261223-v4-p1-01-algorithm-dialog-layer/new/`；提交 `826a3a176`。独立目视/缩放/其他自绘遮罩仍待。

## P1-02 续：清洗复核请求身份/失败页保护/精确重试（2026-12-23，42.24.614）

- `NativeCleaning.vue`拆开最后成功data与最近request四元身份，首次503独立error+相同page1重试；page2/筛选失败保留旧页但显示上次成功页/本次失败页，重试传实际失败page/review/issue。resultCurrent要求请求/数据/当前视图一致且无loading/error；保留确认、预检删除提交、勾选handler同步拒绝过期结果（保留原disabled）。linkedDelete/已登记计划/未知回执/确认其余通道未动。
- 真实Chrome新增两具名例：首次503→retry page1→页1选1→page2 503旧页保护/强制解除按钮disabled仍0dialog0mutate→retry page2 success **1 passed（4.0s）**；延迟旧筛选响应晚到不覆盖新筛选，旧任务晚到503不污染新任务 **1 passed（4.5s）**。整套 `native-cleaning.spec.mjs` **4 passed（11.8s）**；构建通过；改前图 `artifacts/test-runs/review-5987879-cleaning-first-fail.png`/`...stale.png`/`...page-fail.png`，改后图 `artifacts/test-runs/20261223-v4-p1-02-result-identity/final/` 三张1440×900；提交 `fe94774fd`。独立目视/缩放/真实后端仍待。

## U2 续：存储管理刷新按钮真实loading与宽度稳定（2026-12-23，42.24.614）

- 同批补证：`label-management.spec.ts`新增已完成审计任务/问题报告/samples GET暂扣夹具，验证点击“查看样例”时audit-panel aria-busy在samplePending期间true、放行false、dialog可见、samples读取1次；定向 **1 passed（3.8s）**，整套 **6 passed（15.1s）**；仅测试提交 `3ef73a51c`，产品绑定归`e611a4334`；证据 `artifacts/test-runs/20261223-v4-u2-label-audit-sample-aria-busy/`。上轮samplePending仅推导边界已补；仍无实机AT朗读/视觉。
- 同批后续：`AiTasks.vue`根region绑定`:aria-busy="reads.busy.tasks"`；真实Chrome暂扣list GET在途region true、放行恢复enabled后false，原详情手动loading/自动轮询隔离仍过；定向 **1 passed（3.8s）**，整套 `native-ai-tasks.spec.ts` **4 passed（10.1s）**；证据 `artifacts/test-runs/20261223-v4-u2-ai-tasks-aria-busy/`；提交 `f53cdfd8e`。详情/动作区域与其它AT/视觉未验。
- 同批后续：`TrainingTasks.vue`训练日志region绑定`:aria-busy="reads.busy.log"`；真实Chrome暂扣日志GET期间region true、放行恢复enabled后false，原旧日志/503/重试新日志仍过；定向 **1 passed（5.2s）**，整套 `native-training-actions.spec.ts` **6 passed（11.8s）**；证据 `artifacts/test-runs/20261223-v4-u2-training-log-aria-busy/`；提交 `3e6eb3bc5`。训练详情其它区域、全站其余loading/AT/视觉未验。
- 同批后续：`ServiceNodesOverview.vue`根region绑定`:aria-busy="busy||!!actionBusy||nodeSaving"`；真实Chrome 800ms refresh在途时region aria-busy true、完成enabled后false，原筛选/取消/陈旧流程仍过；定向 **1 passed（5.0s）**；证据 `artifacts/test-runs/20261223-v4-u2-service-nodes-aria-busy/`；提交 `ab477ceec`。actionBusy/nodeSaving只由绑定推导未逐动作量测，其它区域/AT/视觉未验。
- 同批后续：`StorageManagement.vue`根section绑定`:aria-busy="loading||busy||artifactsLoading||usageLoading"`；真实Chrome在source-refresh与archive-config-held期间分别assert根region true、成功放行false，原503陈旧/恢复/归档读取宽度断言仍过；定向 **1 passed（4.6s）**；证据 `artifacts/test-runs/20261223-v4-u2-storage-aria-busy/`；提交 `bc9bce76f`。usage/write合并且未逐一动态量测，其它区域/AT/视觉未验。
- 同批后续：`LabelAudit.vue`审计面板根section绑定`:aria-busy="busy||samplePending"`；真实Chrome在manual-history GET暂扣期间断言region aria-busy true，成功恢复后false，原next/latest/任务刷新等仍过；定向 **1 passed（4.5s）**，整套 `label-management.spec.ts` **5 passed（14.6s）**；证据 `artifacts/test-runs/20261223-v4-u2-label-audit-aria-busy/`；提交 `e611a4334`。样例pending只由绑定推导未动态量测，其它区域/AT/视觉未验。
- 同批后续：`AiConfiguration.vue`视觉模型面板根section绑定`:aria-busy="loadingModels"`；真实Chrome暂扣models GET时assert true，成功放行且刷新按钮退出loading/enabled后assert false；定向 **1 passed（6.1s）**；证据 `artifacts/test-runs/20261223-v4-u2-ai-model-aria-busy/final/`；提交 `7d2f3db62`。其它loading区域aria-busy与AT实机/视觉未验。
- 同批后续：`AiPromptSettings.vue`面板根section绑定`:aria-busy="loading"`；真实Chrome在提示词暂扣重试GET时断言aria-busy true、成功换新且error/stale清除后false（按钮仅成功后消失）；定向 **1 passed（6.3s）**；证据 `artifacts/test-runs/20261223-v4-u2-ai-prompt-aria-busy/final/`；提交 `8c28b684c`。其它loading区域aria-busy与实机AT朗读/视觉未验。
- 同批后续：AI提示词加载失败重试原无loading；首次仅绑loading被实测发现`reloadPrompts`开始即清error→错误区/按钮卸载。改为旧错误保留至成功响应，重试按钮补共享Refresh图标与`:loading="loading"`；真实Chrome暂扣重试GET验证is-loading/disabled、加载前/中宽度差≤1px、放行后新模板替换/error+stale清零/按钮消失、读取3次；定向 **1 passed（5.9s）**；证据 `artifacts/test-runs/20261223-v4-u2-ai-prompt-retry-loading/final2/`；提交 `abf127b7f`。提示词保存/删除/预览与全站按钮/视觉未验。
- 同批后续：`LabelAudit.vue`“更早记录/返回最新”补`manualHistoryNavigation`按方向loading、`navigateHistory`委托run并finally复位、共享Refresh图标，页头刷新guard兼容导航flag；真实Chrome先展开折叠记录面板并设next_cursor，暂扣next与latest历史GET分别验证is-loading/disabled/加载前中宽度差≤1px/放行恢复与回最新后按钮消失、历史读取4次；定向 **1 passed（4.3s）**，整套 `label-management.spec.ts` **5 passed（14.8s）**；证据 `artifacts/test-runs/20261223-v4-u2-label-audit-history-nav-loading/final3/`、`.../full/`；提交 `46e7a961e`。样例/折叠/审计写/视觉未验。
- 同批后续：`StorageManagement.vue`“刷新归档配置”原无图标/loading/单飞；新增`artifactsLoading` guard+finally复位，补共享Refresh图标/`:loading`。真实Chrome先点“产物归档”节，再暂扣`/api/v64/model-artifacts/config` GET验证is-loading/disabled、加载前/中宽度差≤1px、放行恢复enabled且读取2次；定向 **1 passed（5.3s）**；证据 `artifacts/test-runs/20261223-v4-u2-storage-artifact-refresh-loading/final2/`；提交 `4b5368c2a`。归档写/校验、其他section按钮与视觉未穷举。
- 同批后续：`ServiceNodesOverview.vue`“刷新节点”原先忙时换文字“读取中…”无图标/is-loading；改为固定文本+共享Refresh图标+`:loading="busy"`。真实Chrome利用800ms延迟验证is-loading/disabled、加载前/中宽度差≤1px、完成后清除并enabled，原筛选/取消/陈旧恢复流程仍过；定向 **1 passed（5.7s）**，整套 `service-nodes.spec.ts` **4 passed（7.6s）**；证据 `artifacts/test-runs/20261223-v4-u2-service-nodes-refresh-loading/`；提交 `cffeb7451`。节点写操作/轮换/测试按钮与真实硬件/视觉未验。
- 同批后续：`ExternalPublish.vue`独立页“刷新”原无图标/loading/防重入，一次刷新聚合算法/版本/发布状态；补共享Refresh图标、`refreshingAll`和聚合watcher（键名是`publication`，首次误用status已被实测发现并修正），按钮loading。真实Chrome暂扣publication GET验证is-loading/disabled、宽度差≤1px、放行恢复enabled且状态读取增加；定向 **1 passed（3.8s）**，整套 `native-external-publish.spec.ts` **2 passed（5.9s）**；证据 `artifacts/test-runs/20261223-v4-u2-external-publish-refresh-loading/final2/`、`.../full/`；提交 `2484db4cc`。仅手动refreshAll已量测，嵌入dialog/其他单个读操作/视觉未穷举。
- 同批补证：`native-ai-tasks.spec.ts`将详情响应转RUNNING，暂扣2秒后的自动轮询详情GET（detailBusy在途），断言“刷新进度”按钮无is-loading且enabled，放行后detail读取4次；定向 **1 passed（7.7s）**，整套 **4 passed（9.8s）**；仅测试提交 `926145668`，产品标志归`d261a53f9`；证据 `artifacts/test-runs/20261223-v4-u2-ai-detail-poll-scope/`。上轮“静默轮询未动态实测”边界已补上；全站/视觉仍未验。
- 同批后续：`LabelAudit.vue`任务行“刷新状态”新增仅手动`manualTaskRefreshing`/`refreshTaskState`（delegate既有readTask/run，finally复位）并补共享Refresh图标/loading；真实Chrome审计夹具新增RUNNING任务并暂扣`/material-batches/audit-task` GET，验证is-loading/disabled、加载前/中宽度差≤1px、恢复enabled/状态保持、详情读取1次；定向 **1 passed（3.9s）**，整套 `label-management.spec.ts` **5 passed（12.5s）**；证据 `artifacts/test-runs/20261223-v4-u2-label-audit-task-loading/`；提交 `c4ae5a5a1`。样例/更早/下一页与审计写按钮/视觉未穷举。
- 同批后续：`LabelAudit.vue`“刷新任务记录”原仅共享busy禁用；新增`manualHistoryRefreshing`/refreshHistory（仍走run/readHistory）并补共享Refresh图标/loading，避免把审计运行/修复误示为刷新加载。真实Chrome新增审计tab夹具暂扣material-batches GET，验证is-loading/disabled、加载前/中宽度差≤1px、放行恢复enabled且读2次；定向 **1 passed（3.9s）**，整套 `label-management.spec.ts` **5 passed（14.0s）**；证据 `artifacts/test-runs/20261223-v4-u2-label-audit-refresh-loading/`；提交 `c778a9abd`。同组件“刷新状态”、样例/下一页及审计写操作按钮未穷举。
- 同批后续：`AiTasks.vue` 详情“刷新进度”原无loading；新增仅手动`manualDetailRefreshing`/refreshDetail包装（自动轮询共用detailBusy不能直接绑），补共享Refresh图标/loading/防重入。真实Chrome新增AWAITING_CONFIRMATION详情暂扣GET，验证is-loading/disabled、加载前/中宽度差≤1px、放行恢复enabled、详情名保持、读取2次；定向 **1 passed（4.2s）**，整套 `native-ai-tasks.spec.ts` **4 passed（6.4s）**；证据 `artifacts/test-runs/20261223-v4-u2-ai-task-detail-refresh-loading/`；提交 `d261a53f9`。未动态实测静默轮询不触发该标志，其他按钮/视觉未验。
- 同批后续：`TrainingMaterialPicker.vue` 刷新补共享Refresh图标并按`s.loading`显示loading，explicit disabled仅留bulk/confirm；真实Chrome暂扣training-materials GET验证is-loading/disabled、加载前/中宽度差≤1px、放行恢复enabled且原Draft/引用/轮询/失败/legacy全链保持；定向 **1 passed（7.6s）**，整套 `training-picker.spec.ts` **4 passed（8.1s）**；证据 `artifacts/test-runs/20261223-v4-u2-training-picker-refresh-loading/`；提交 `2f4467669`。批量/确认态的刷新按钮仅disabled未视为loading；全站其它按钮/视觉未验。
- 同批后续：`LabelUnify.vue` 标签统一任务“刷新状态”原busy不覆盖readTask且2秒静默轮询不宜共用；新增仅手动`refreshing`，补共享Refresh图标与`:loading=refreshing`，`manualRefresh`防重入且finally清。真实Chrome暂扣merge-1任务GET验证is-loading/disabled、加载前/中宽度差≤1px、放行显示CANCELLED“已取消”、恢复enabled且原创建/取消/日志/恢复校验保持；定向 **1 passed（7.7s）**，整套 `label-management.spec.ts` **4 passed（16.7s）**；证据 `artifacts/test-runs/20261223-v4-u2-label-unify-refresh-loading/final2/`、`.../full/`；提交 `7ebeff5b5`。标签完整性审计/历史修复与全站其余按钮未穷举。
- 同批后续：`TrainingTasks.vue` 训练详情“刷新日志”补共享Refresh图标与`:loading="reads.busy.log"`；真实Chrome暂扣日志GET验证is-loading/disabled、加载前/中宽度差≤1px、放行恢复enabled且旧日志/503错误/重试清错换新仍过；定向 **1 passed（4.4s）**，整套 `native-training-actions.spec.ts` **6 passed（10.3s）**；证据 `artifacts/test-runs/20261223-v4-u2-training-log-refresh-loading/`；提交 `0eb7fbd59`。详情刷新详情/自动轮询/全站其他按钮未穷举。
- 同批后续：`ConversionHistory.vue` 刷新补共享Refresh图标与`:loading="reads.busy.history"`；真实Chrome暂扣v42 deployments GET验证is-loading/disabled、加载前/中宽度差≤1px、放行恢复enabled且105条首屏/分页/详情/证据流程保持；定向 **1 passed（6.2s）**，整套 `model-browse.spec.ts` **2 passed（7.5s）**；证据 `artifacts/test-runs/20261223-v4-u2-conversion-history-refresh-loading/`；提交 `e8428427b`。未单独量测external-imports/weights小重试按钮或视觉。
- 同批补证：`model-browse.spec.ts`新增暂扣版本列表GET，验证“刷新版本”按钮is-loading/disabled、加载前/中宽度差≤1px、释放后enabled且两个当前版本仍显示；定向 **1 passed（7.9s）**，整套 **2 passed（7.8s）**；仅测试提交 `0aa7a130e`，产品代码归 `c51a0dd24`；证据 `artifacts/test-runs/20261223-v4-u2-model-versions-refresh-loading/`。上一轮“版本按钮未单独延迟量测”的边界已补上；仍无全站/视觉签收。
- 同批后续：`ModelAssets.vue` 刷新算法/刷新版本补Refresh图标及各自`:loading`（版本保留无选择disabled守卫）；真实Chrome暂扣项目q算法GET+403验证is-loading/disabled、加载前/中宽度差≤1px、原403错误、解除后重刷恢复；定向1 passed（4.1s），整套 `model-browse.spec.ts` **2 passed（7.3s）**；证据 `artifacts/test-runs/20261223-v4-u2-model-assets-refresh-loading/`；提交 `c51a0dd24`。仅算法按钮延迟量测；版本按钮未单独延迟/视觉验证。
- 同批后续：`AiTasks.vue` “刷新任务列表”补共享Refresh图标和`:loading="reads.busy.tasks"`；真实Chrome暂扣v60 tasks GET验证is-loading/disabled、加载前/中宽度差≤1px、放行恢复enabled且空列表保持；定向1 passed（3.7s），整套 `native-ai-tasks.spec.ts` **3 passed（5.6s）**；证据 `artifacts/test-runs/20261223-v4-u2-ai-tasks-refresh-loading/`；提交 `9ad1a50a6`。详情“刷新进度”与全站其余disabled-only按钮未穷举。
- 同批后续：`TrainingTasks.vue` 刷新任务图标按钮补`:loading="reads.busy.tasks"`，真实Chrome暂扣tasks GET验证is-loading/disabled、宽度差≤1px、释放后enabled并在503错误/重试恢复全流程通过（`training-tasks-native.spec.ts --grep "training list distinguishes initial loading"` **1 passed（3.9s）**）；证据 `artifacts/test-runs/20261223-v4-u2-training-refresh-loading/final/`；提交 `592512789`。仅量测列表busy，未重跑该文件全部用例/视觉。
- 同批后续（2026-12-23）：`CatalogPreview.vue` 的厂商/芯片“刷新”按钮由disabled-only补共享Refresh图标和`:loading`；真实Chrome延迟只读刷新验证is-loading/disabled、加载前/中宽度差≤1px、恢复enabled且当前厂商保持，`catalog-preview.spec.ts --grep vendor catalog row click` **1 passed（6.3s）**，整套 **5 passed（20.8s）**；证据 `artifacts/test-runs/20261223-v4-u2-catalog-refresh-loading/`；提交 `c623d79c0`。厂商区已单独量测，芯片区共用模板未单独延迟量测；全站其余按钮/视觉仍未穷举。
- `StorageManagement.vue` 刷新按钮已有Refresh图标，但此前只有disabled无`:loading`；改为`:icon=Refresh :loading=loading :disabled=busy`。暂扣`/api/v61/storage-sources` GET时按钮is-loading+disabled、加载前/中boundingBox宽度差≤1px；放行后恢复enabled，读取共4次。扩展D38用例 **1 passed（3.7s）**；`npm run build --prefix frontend`通过；证据 `artifacts/test-runs/20261223-v4-u2-storage-refresh-loading/final/`；提交 `92068ab8c`。与U2 AI配置刷新loading证据合并，但全站其他disabled-only按钮/视觉仍未穷举。

## P1-01 质量中心筛选、分页、返回与竞态（2026-12-23，当前版本 42.24.614）

- **结果**：`LOCALLY_VERIFIED`，独立视觉 `VISUAL_NOT_VERIFIED`，CI_NOT_VERIFIED。提交 `fc8b065ac3fd9a55d36d451112a2c13b474c0243`。
- **改前**：`QualityCentre.vue` 的 filter/cursor 仅在本地 ref；URL 只写 `tab=issues`，刷新/返回恢复成默认质量问题；旧筛选请求结果/失败后旧行仍显示，切页签与显式 load 可能重叠，下钻 back 不带筛选/游标/scroll。
- **根因与改动**：路由 query 是唯一权威：`quality_status`（issue/pending_decision/processed/all；all 映射为不传 API 参数）、`cursor`、`tab`、`return_scroll`。`el-tabs`/`el-select` 改为受控路由值，watch(tab, key) 触发单一 load；invalid/legacy 深链归一；成功快照按 `projectId|filter|cursor` key 限定，失败无同 key 旧数据时不显示旧表，同 key 刷新失败明确显示上次成功读取；refresh 忙时单飞；drilldown 链接 back 携当前 filter+cursor，普通点击捕获滚动并由返回页恢复；非副作用页签切换保留筛选。未改 API、筛选语义、权限、分页大小或主治理入口结构。
- **验证**：真实 Chrome + 隔离真实后端 `overview-tabs --grep "real overview retains..."` **1 passed（14.3s）**（质量问题/待处理 URL+真实请求、reload、待处理素材详情→Esc→App返回、正式标注返回、治理/高级/场景入口）；真实 Chrome + page.route `app-shell` 三具名 **3 passed（10.0s）**（legacy/非法值、失败点击重试与原身份重试、全部切页签+reload、已处理下一批 cursor/reload/回首批、链接 back+return_scroll 恢复、双击只1次 fetch、迟到响应/项目B隔离、原 overview+quality 回归）。`npm run build --prefix frontend`通过。证据 `artifacts/test-runs/20261223-v4-p1-quality-state/results-final/` 与 `.../real-final/`。
- **缺口**：本模型无图片输入能力，未做独立目视；改前失败截图被后续重跑覆盖，当前无同场景改前图；真实125%/150%缩放未验；推送到真实远端与准确 SHA CI 仍受认证边界阻断（PUSH_BLOCKED_AUTH / CI_NOT_VERIFIED）。

## P1-02 训练任务字段保留、操作列与真实缩放遮挡（2026-12-23）

- **状态**：`LOCALLY_VERIFIED` / `VISUAL_NOT_VERIFIED` / **默认字段方案待用户决策** / `CI_NOT_VERIFIED`。修复提交 `9b7ad60d5`、`6764fb9a8`。
- **实际复现/根因**：125%/150%真实Chrome缩放（DPR1.25/1.5；CSS1024×576/853×480；侧栏展开）下，窄屏操作列92px不足，详情+更多按钮77.4px溢出68px内宽并失去右侧留白；矮视口sticky footer（150% top427.33）覆盖首行操作按钮中心，命中测试落到分页按钮；150%固定操作列覆盖“耗时”部分内容。1440×900 100%无横滚，四列隐藏但详情可读全部字段。
- **最小修复**：narrow操作列92→104；sticky footer限定min-height621px，矮视口static在表格下方；≤900px新增列密档（算法/状态/进度108/90/126；1101–1500仍按原列宽/隐藏策略，原118/90/140为窄档），使耗时cell完整落在操作列左侧，标题给完整时长+口径；不改默认列可见性/隐藏阈值、API、权限、状态/时间语义或详情字段。**提交给用户的方案A（推荐）**：仅1101–1500将`运行设备·优先级`放“算法/任务”第二行，保留原隐藏列，1440仍0横滚，超长可省略/详情可读；**B**恢复全部列只靠横滚（1440失去0横滚）；**C**可保存列设置（成本较大不建议）。等待明确批准后才改默认字段策略。
- **验证**：真实Chrome 4 passed（16.4s）：1440/125%/150% 表头不换行；125% table755/764、150% table589/740，横滚后body/header同步（8.8/150.67）；125/150耗时cell右缘758.4/732均在固定操作列左缘901.6/733.33左侧；两操作按钮在组80px内完整且更多按钮中心命中，footer static位于表格下方（125 top599.13>587.13；150 top527.83>515.83）；125/150详情+技术诊断可读优先级/Worker/资源/类型/创建时间/日志。`npm run build --prefix frontend`通过。证据 `artifacts/test-runs/20261223-v4-p1-02-training-fields/final-v4/`。
- **剩余**：默认字段显示（P1-02/原13）待用户选择A/B/C；真实硬件/生产未验证；独立视觉待验；认证边界未变，未推送/CI。

## P1-03 算法库“仅看可训练”视觉关闭态与筛选可靠性（2026-12-23）

- **状态**：`LOCALLY_VERIFIED` / `VISUAL_NOT_VERIFIED` / `CI_NOT_VERIFIED`；提交 `288a8777d`。默认算法库卡片定位、原 toggle 状态来源和 API 不变。
- **改前/根因**：关闭态仍显示灰色 Check（opacity .42），容易被读成已选中；原具名测试只覆盖部分组合与选中态。现关闭态为空心圆环、白底细边（保留固定图标槽与116px宽），悬停/按下/焦点/拖出取消/开启/复位均与共享按钮体系一致；无新增状态。
- **验证**：真实Chrome `app-shell --grep "algorithm trainable toggle"` **3 passed（9.9s）**：关闭/悬停/按下/focus-visible/开启/清空；未提交搜索/行业/来源保留；服务器 total 17/13、页1→页2→toggle回到首批→页2→浏览器返回、空结果、503保留上次成功列表、重试恢复、旧 trainable 迟到响应不覆盖后发的 all 结果与URL。`npm run build --prefix frontend`通过；证据 `artifacts/test-runs/20261223-v4-p1-03-trainable/final3/`。
- **缺口**：独立目视/改前同图未得（VISUAL_NOT_VERIFIED）；真实125/150 zoom 未单独扩测；toggle 无禁用/加载业务态，未虚构；未推送/CI未验。

## P1-04 标签引用状态完整性、页头归属与管理体验（2026-12-23）

- **状态**：`LOCALLY_VERIFIED` / `VISUAL_NOT_VERIFIED` / `CI_NOT_VERIFIED`；提交 `6bc84f1fd`。未改标签 API/权限/类别ID/服务端删除与改码引用保护。
- **改前/根因**：原 `usageState` 只要 affected_images/usage_boxes 两项都缺失就标“未提供”，其余按 `||0` 判断：affected_images=0 而 usage_boxes 缺失会被误报“未使用”；没有呈现统计读取失败；页头新增动作仍挂全局 WorkspacePageActions、刷新无图标。服务端 v54 schema 实际给 active items 四项：usage_images/usage_boxes 正式框、scope_images 范围引用（含 confirmed_empty 范围，也可含 annotated scope；不单称负样本）、affected_images union 总数；历史 disabled governance 不带统计。
- **实际修复**：任意明确正数→使用中；四项合法非负且全0→未使用；其余缺失/无效→引用数据不完整（禁用推断未使用）；unread/失败独立；usageError时顶部alert说明、概览读取失败、列显示—，重试恢复。四项拆分 title 与计数标题可查完整值；本地h1标签管理+新增标签移动归本页（App仅该路由隐藏重复h1）、刷新按钮加图标/title/loading、编辑删除留8px间距；原有颜色/编码/ID/别名/快捷键/历史停用计数/统一历史标签/审计/引用保护不变。
- **验证**：真实Chrome `label-management.spec.ts` **4 passed（11.8s）**：新增引用证据矩阵（全缺失、两项缺失、三项零一项缺失、完整零、仅范围2/0、明确正数、部分正向、503失败+重试、历史停用不渲染而保留计数）并回归目录/字段/409/引用拒绝/删除/视口/长名/统一历史标签；隔离真实后端 `label-catalog-receipt.spec.mjs` **1 passed（11.1s）** 保留类别ID、拒绝、改名、未知删除核验与governance历史；`npm run build --prefix frontend`通过。证据 `artifacts/test-runs/20261223-v4-p1-04-labels/final-full/`、`.../real/`。
- **剩余**：独立目视、真实125/150缩放、生产现场未验；未改后端 scope_ref 是否区分 confirmed_empty 的既有聚合口径（前端不把 scope_images 单称负样本）；未推送/CI未验。

## P1-05 素材卡悬停/选中/多选/清空布局稳定（2026-12-23）

- **状态**：`LOCALLY_VERIFIED` / `VISUAL_NOT_VERIFIED` / `CI_NOT_VERIFIED`；提交 `75dc87025`、`e508535d2`。
- **改前真实复现**：1440×900 隔离12卡夹具选中目标后卡高228.48→240.47，状态行+12，文件名盒宽204.39→101.89，操作组位置/宽度改变；同排未选邻卡被拉高11.98，下一行整体下移，多选跨行继续位移。根因：桌面隐藏态 absolute、selected 切 static 造成文档流切换，操作组实高36超出原head24。
- **最小修复**：head固定/最小32；操作组所有状态保持同一absolute overlay模式（selected不再static），`--workspace-action-height:32px` 使图标热区32；仅当操作可见时给文件名盒内104px右padding实现受控省略，完整名称仍在title/文本，盒宽不变；无hover模式仍in-flow可达且head32。默认卡高228.48→236.48(+8)，全状态不再变动；不缩字号、不改图片/标注/选择/分页逻辑。
- **验证**：真实Chrome新用例 **1 passed（17.5s）**：默认/悬停/移出/焦点/选中/多选/取消一张/清空/无hover选择清除，所有卡、图、文件名、状态行、动作、check、邻卡与grid尺寸最大差 **0px**，根/容器无横溢出；截图7张与state/touch JSON在 `artifacts/test-runs/20261223-v4-p1-05-material-card/final-verified/`。关联回归真实Chrome：`final material library...` **1 passed（22.3s）**、R2 material formal **1 passed（14.6s）**、native selection invert **1 passed（9.6s）**、real-material-delete三场景 **3 passed（49.1s）**；`npm run build --prefix frontend`通过。
- **缺口**：无修前同场景截图（仅存probe几何JSON）；无独立目视；未另测真实125/150 zoom或真实触屏；未推送/CI未验。

## B1 正式人工标注输入快捷键/类别/失败隔离补证（2026-12-23，仅测试）

- **状态**：`LOCALLY_VERIFIED` / `VISUAL_NOT_VERIFIED` / `CI_NOT_VERIFIED`；提交 `a183779c2`，未改业务代码。
- **验证**：真实Chrome+隔离真实后端 **1 passed（13.5s）**；输入框聚焦 Backspace/Delete 仅编辑搜索文本，不删已选框/1秒内0POST；切换到vehicle后自动保存 POST 中 vehicle.class_id=1且DOM/服务端2框；离输入用键盘 Delete 只删选中框；下一张原图404时旧形状/对象清零、错误提示可见；恢复重新载入后空画布不串上一张，返回上一张恢复person单框。截图 `artifacts/test-runs/20261223-v4-b1-formal-annotation/final/`。既有自动保存/冲突/未知回执/返回原队列证据仍有效，不重跑；B1整组仍未独立目视签收。

## U3/U5 弹窗层切换、Esc只关顶层、焦点与滚动锁恢复（2026-12-23）

- **状态**：`LOCALLY_VERIFIED` / `VISUAL_NOT_VERIFIED` / `CI_NOT_VERIFIED`；提交 `0492b064b`、`dbf986476`。
- **根因/修复**：算法详情原先把编辑器当exclusive层导致先关门再重开；菜单popper暂停过详情 focus trap，重开后paused残留，Esc失效。现在详情在editor打开期间保持可见（真实上层z-index），焦点返回目标改成实际“更多操作”触发按钮；App在动画结束后240ms仅当没有任何可见`.el-overlay`时清除遗留的 body 滚动锁 class/width，解决关闭过程中重开引发的lockscreen cleanup丢所有者。未改API/权限/数据。
- **真实Chrome验证**：新用例 **1 passed（10.1s）**：进入中Esc/3轮开关/退场中Enter重开/详情+editor两层、Esc只关editor、焦点回详情触发按钮、再Esc回标题、锁释放；reduced-motion进入时长1e-05s同样关闭解锁。事件JSON记录0.2s in/0.14s out各7次；截图/事件在 `artifacts/test-runs/20261223-v4-u3-dialog-layer/final7/`。关联 algorithm cards/canonical CRUD/unknown writes **3 passed（18.0s）**；构建通过。独立视觉、全站各页面穷举与真实硬件未验。

## A 阶段逐项回执

| 编号 | 范围 | 状态与证据 |
|---|---|---|
| 10 | 转换源模型读取 | **已落地/本地定向通过/视觉待验**。修前：源模型 GET 403/超时后 `useReadScope` 错误与“当前项目没有可转换源模型”空态并存，原身份无法重试。`ConversionCreate.vue` 现在分开加载、超时、失败、成功无产物、指定版本无产物/资格不符，并只重试 sources；同项目/版本身份保留，旧请求仍由 `useReadScope` 取消。证据：`frontend/tests/native-conversion-history.spec.ts` 的 `conversion selectors preserve source identity…` 1 passed、`source model read separates timeout…` 1 passed（真实 Chrome 静态 Vue、隔离 HTTP）。提交 `3b6401a37`。剩余：独立目视及最终 SHA CI。 |
| 21 | 负样本无数据 | **已有修复复核通过，无新代码**。当前素材“负样本”页签 = `sample_kind=negative`，后端只取正式 `confirmed_empty`，不把未标注/零框草稿/AI 候选当负样本；公共池来源区分 `project/algorithm`，仍只允许正式确认负样本被冻结。证据：`tests/api/test_material_sample_kind_filters.py` 2 passed；`tests/api/test_negative_pool_source_contract.py` 10 passed；真实 Chrome `experience-r2-material.spec.mjs` 的负样本页签（1 个已知正式负样本）1 passed；真实隔离公共池 48 张分页 `negative-pool-members.spec.mjs --grep 'public pool desktop gallery pages 48'` 1 passed。未改默认分类/入口；独立目视待验。 |
| 22 | 正式人工标注自动保存 | **已落地/本地定向通过/视觉待验**。旧版 900ms `markDirty→saveAnn(true)` 与切图前保存作为依据；Vue 现在停止编辑约 900ms 后自动走原正式 `writeFormalAnnotation`，草稿仍只是本地安全副本；显式审核/空框确认未被自动化，已知删除最后一框按旧合同回到 `unannotated`；切图/离开守卫等待在途保存；回执未知仍用 `pending+verify` 原版本读取，不自动重发。证据：`tests/browser/material-workflows.spec.mjs` 的真实服务“Vue formal annotation saves across the real queue page boundary…”1 passed（刷新、切图、409 保留编辑）、新增“Vue formal annotation autosaves a last-box deletion as unannotated…”1 passed（7.8s）；`frontend/tests/native-materials.spec.ts` 2 passed（已知/未知回执与草稿，真实 Chrome 隔离 HTTP）。提交 `8c39e638d`。剩余：独立目视、全量 CI。 |
| 27 | 帧的缩略图与放大 | **已落地/本地定向通过/视觉待验**。修前：完成任务的详情只给素材库链接，auto 入库/历史结果不展示帧；预览详情放大没有前后帧。新增只读 `VideoFrameGallery.vue` 从原任务 `result.materials` 分页展示历史帧，复用 `MaterialPreview`、复用真实素材 content/thumbnail URL；缺帧/清单数不一致有事实提示；`VideoStage.vue` 放大可跨页前后帧并保留返回页。证据：`frontend/tests/native-video-tasks.spec.ts` 新增 1 passed（30 帧/3 页、首末帧、缺一帧、404 占位与重试、放大前后、切任务归零，真实 Chrome 隔离 HTTP）；真实帧回归 `video-task-performance.spec.mjs` 1 passed（24.5s，隔离 uvicorn+真实 Worker+真实帧）。提交 `7e1e15f75`。剩余：独立目视（历史帧网格密度/弹窗信息层级）与最终 CI。 |
| 36 | 训练策略权限 | **已落地最小 UI 状态修正/本地定向通过/视觉待验**。核旧：全局策略只读由服务端 `can_edit` + `MC_TRAINING_PRESET_ADMINS` allowlist 决定，未登录 401、非管理员写 403，普通账号可看；个人训练参数仍走创建训练页，无需扩大全局权限。`TrainingPresets.vue` 初载不再误显示“无权限只读”，新增“正在核验配置权限/配置权限待核验/管理员可维护/普通只读可看全局策略且个人参数在创建任务配置”；刷新失败禁用写按钮、403 收回编辑态。证据：`frontend/tests/training-presets-config.spec.ts` 4 passed（14.9s，含管理员、只读、加载中与读取失败）；`tests/api/test_training_presets_api.py` 4 passed。提交 `fa8c64ad6`。未改 allowlist、API 或写权限。 |
| 39 | 导入任务是否能用 | **连续隔离证据通过/本地定向/视觉待验**。复用 42.24.593 的原任务恢复和标签映射修复；本轮新增真实 Chrome + 隔离 uvicorn + 真实 SQLite Task/Material/Annotation 仓储 + 真实 storage import Worker 的连续用例：扫描→刷新→原 task GET 恢复→映射 flame→fire→确认→Worker→SUCCEEDED→素材回读。`StorageImport.vue` 新增按真实 `storage_source_id` 进入素材库的链接，无后端/API/索引合同改变。证据：`tests/browser/storage-import-continuous.spec.mjs` 1 passed（21.2s）；既有 `frontend/tests/storage-import.spec.ts` 6 passed（40.3s，含原恢复/映射/丢响应/身份隔离）。后者为隔离 HTTP 路由夹具，前者为本地真实服务/Worker。提交 `4b4dcf04e`。剩余：独立目视、现场真实 OSS/NAS、最终 CI。 |

## 其余编号（B–E 待进入）

| 编号 | 范围 | 当前状态 |
|---|---|---|
| 1 | 总览 | **已落地/本地定向/视觉待验**：真实 Chrome `overview-tabs` 用例 10.5s：素材 2/已标注 1/框 1/标注率 50.0%；刷新失败保留已成功指标与 alert，并新增 role=status 明示这是上次成功读取、当前刷新失败；恢复后更新为 3 张/33.3% 且陈旧提示消失，可沿入口到算法库。改后截图/输出在 `artifacts/test-runs/20261222-v4-b3-stale-overview/`。 |
| 2 | 质量概览 | **本地定向通过/视觉待验（P1-01 状态修复）**：真实隔离后端用例（14.3s）与隔离路由用例（3 passed/10.0s）覆盖：覆盖分母 3/1、当前项目素材 identity、质量问题/待处理筛选在 URL+请求+刷新一致、失败不显示旧范围、原身份重试、详情/正式标注返回、分页游标恢复。根因/改动/证据见本文件顶部 P1-01；提交 `fc8b065ac`。独立目视仍待验。 |
| 3 | 全站按钮 | **部分整改/本地定向通过/视觉待验**：42.24.604 公共 `.el-button` 加140ms色变/80ms filter、普通active亮度97%+inset、主按钮轻阴影+hover深蓝阴影、次按钮白底细边/hover淡蓝/active深一档；dialog/drawer使用 `--ui-motion-enter`/ `--ui-motion-fast`，reduced-motion按钮0ms。真实 Chrome 同用例验证算法库筛选toggle selected主色+白字+Check、次按钮 hover/active computed color、按下拖离不新增请求、reduced-motion duration0s；1 passed（6.2s），截图 `artifacts/test-runs/20261223-v4-ux-buttons/`。本轮U2补证：AI配置“刷新视觉模型”由disabled-only改真实loading+前置Refresh图标，延迟请求在途显示is-loading/disabled、加载前后宽度差≤1px、释放恢复enabled，扩展AI配置全链用例1 passed（5.3s）；证据 `artifacts/test-runs/20261223-v4-u2-ai-refresh-loading/final3/`，提交 `1c201ffd8`。全站其余按钮/loading/disabled/成功失败/focus与视觉未全量验。 |
| 4 | 质量中心四入口 | **入口保留/映射本地通过；四业务入口同级结构待用户决策（未完成）**：历史表明四业务入口为质量概览/算法场景实测/高级评测/母模型评测；当前主 tab 仍为质量概览/素材与标注/训练与评测/智能审计，其余在右上链接。42.24.601 恢复高级评测旧Owner并经映射验证，但产品结构未因此宣称完成。2026-12-23 handoff 已给出重组方案：推荐“主级四业务入口+次级治理工作台”，保留所有现有深链与Owner，需用户确认页面职责/入口位置后才实施；不自行移动。旧→新映射与回退见本文件；旧高级评测与原业务流程本地分别通过。 |
| 5 | 算法头像 | **已落地/本地定向通过/视觉待验**：`Algorithms.vue` 头像对空白中文/英文/数字/长中文按去空白首字符显示，并对 null/非字符串安全回退“算”，修复缺名渲染异常。真实 Chrome 隔离 HTTP 新用例 1 passed（4.2s），6 张卡“安/Y/1/超/算/算”无 pageerror；现有 `experience-r2-algorithm.spec.mjs` 版本列表/持久转换/共享同步回归 1 passed（8.7s）；未改卡片动作/版本口径。证据 `artifacts/test-runs/20261222-v4-c5-algo-initial/`、`artifacts/test-runs/20261223-v4-c6-algorithm-library/`。 |
| 6 | 算法库页头 | **部分落地/本地定向通过/视觉待验**：42.24.606 算法库标题+同步/新增归本地 header，移除该页 WorkspacePageActions 全局 Teleport；App 对该路由隐藏重复 h1，保留全局项目/账号/面包屑。真实 Chrome 1440×900：`algorithm cards keep...`（含标题/动作边界/唯一标题/全局槽空断言）1 passed（4.5s），C8筛选/动效回归 `algorithm trainable toggle...` 1 passed（6.3s），截图 `artifacts/test-runs/20261223-v4-c6-library-header/`；跨页同模板对齐、缩放/窄屏/禁用/loading视觉仍待。 |
| 7 | 默认空间 | **部分实现/本地定向通过/视觉待验**：`App.vue`单有效项目（loaded、非checking、非invalidated、无访问失败、服务端仅1项且与路由一致）显示带FolderOpened/role=status/title的静态项目身份，替代冗余选择器；多项目/加载中/失败保留原选择器与错误语义。真实 Chrome：单项目+筛选按压回归1 passed（6.4s），storage-import单项目1 passed（14.0s），双项目切换中止1 passed（4.6s）；证据 `artifacts/test-runs/20261223-v4-c7-single-project/` 等。未单独截图加载/失败/无权限，独立视觉待验。 |
| 8 | 算法筛选 | **本地定向通过/视觉待验（P1-03补关闭态与分页/失败/迟到响应）**：原 `toggleTrainable` 保留未提交搜索/行业/来源仅切换 training_state 的基础上，关闭态由灰勾改为中性空心圆环，开启仍蓝底白字 Check、宽不变；真实Chrome `app-shell --grep "algorithm trainable toggle"` 3 passed（9.9s）覆盖悬停/按下/拖出/焦点/复位、不提交草稿、服务端total17/13分页与返回、空结果、503旧成功列表保留、重试、旧trainable迟到响应不覆盖all。`npm run build --prefix frontend`通过；证据 `artifacts/test-runs/20261223-v4-p1-03-trainable/final3/`；提交 `288a8777d`。独立目视/125–150缩放未验。 |
| 9 | 算法信息弹窗 | **部分修复/本地定向通过/视觉待验**：42.24.607 `Algorithms.vue` 对话框标题缺名回退“未命名算法”，首屏业务概览改显示 WorkspaceStatus 中文业务状态+当前版本/模型版本数/框架；原始 ID/更新时间/外部标识移入默认收起的“技术信息” details。真实 Chrome `app-shell` monogram用例 1 passed（5.8s）：业务状态“尚未训练”、当前版本缺失、raw m0 收起隐藏→展开可见→收起隐藏、Esc关闭焦点回项目卡、缺名打开“未命名算法”对话框；未改接口/版本/卡片业务。 |
| 11 | 弹窗与侧栏 | **U3/U5本地定向补强/视觉待验**：算法详情双层editor、Esc只关上层、进入中反向关闭、3轮开关、退场中重开、焦点回真实菜单触发器、滚动锁释放与reduced-motion进入时长均有真实Chrome新用例 **1 passed（10.1s）**；截图/事件 `artifacts/test-runs/20261223-v4-u3-dialog-layer/final7/`，提交 `0492b064b`、`dbf986476`；关联3条算法回归 passed（18.0s）。只覆盖实际 el-dialog 层与公共锁清理，不等于所有抽屉/页面穷举或独立目视。 |
| 12.1–12.4 | 创建训练 | **既有实现复核通过/本地定向/视觉待验**：当前 `TrainingCreate.vue` 已为原入口居中三步（数据与模型→训练方案→确认创建），未改代码。真实 Chrome 隔离 HTTP：`native-training.spec.ts --grep "native training: overlay"` 1 passed（8.9s）覆盖 1→2→1→3 往返保留优先级 37 与 2 张素材、第 3 步摘要显示、闭合确认后仅 1 次 POST、查看原任务并刷新回原任务；`native training: ordinary` 1 passed（6.9s）覆盖普通入口提交与不写旧版入口。截图/输出在 `artifacts/test-runs/20261222-v4-b2-wizard/`。独立目视仍待验。 |
| 13 | 训练任务行高 | **已落地/本地定向通过/视觉待验；P1-02补真实缩放与操作遮挡修复**：长 `row.error` 单行摘要及完整原文/下一步保留；`frontend/tests/training-tasks-native.spec.ts` 新用例（4.5s行高差≤2）。P1-02真实Chrome 4 passed（16.4s）修复窄操作列按钮溢出、矮视口sticky footer覆盖首行操作列、150%耗时被固定操作列覆盖；1440/125/150表头不换行、固定列/横滚/组内按钮命中与详情字段均有断言。默认四列隐藏方案仍待用户批准A/B/C（见P1-02段）；提交 `9b7ad60d5`、`6764fb9a8`；证据 `artifacts/test-runs/20261223-v4-p1-02-training-fields/final-v4/`。未留改前同场景截图/独立视觉待验。 |
| 14 | 任务详情中文 | **已落地/本地定向通过/CI返修验证/视觉待验**：详情失败首屏复用已知模式中文摘要与安全下一步；既有恢复诊断优先，未知给“训练执行异常”兜底，完整原错只在技术诊断展开可见。`native-training-actions.spec.ts` 全套 6 passed（11.4s）；CI 失败旧断言已由 `6e99a4f46` 改为首屏中文+下一步、不泄露 raw，并验证展开「技术诊断」可见 raw 且保留恢复重验证合同；42.24.600 增量把 `final validation failed` 明确识别为“最终模型验证失败”，两项真实 Chrome 用例 2 passed（6.0s）；`39e633a52` 精确断言技术诊断收起/展开/再收起时 raw 的隐藏→可见→隐藏，并保留恢复资格/单次 POST 断言，目标用例 1 passed（5.2s）。截图在 `artifacts/test-runs/20261222-v4-b2-detail/`。 |
| 15 | 报告切回重载 | **已落地/本地定向通过/视觉待验**：`NativeTrainingReport.vue` 首次进入后保留 NativeEvaluation，按 pane 保留/恢复滚动，身份变化重置；连续 3 次评测↔概况无新增评测 GET、DOM 保留、置信度筛选及滚动一致；现有完整报告用例 1 passed（18.2s）。见 `artifacts/test-runs/20261222-v4-b2-report-cache/`。 |
| 16 | 报告过长 | **本地连续交互证据已补强/视觉待验**：`NativeTrainingReport.vue` 首屏先给核心指标与结论，`样本诊断`“查看 FP 误检样本”沿同一报告身份进入 FP 列表；`native-training-report.spec.ts` 新断言点击 FP 列表首个“复核样本”打开独立 Test 复核对话框、`.evaluation-review-preview img` 真实可见且样本名非空、Esc 关闭焦点返回原复核按钮；后续同用例覆盖框级诊断/下一张ArrowRight/回原报告/训练概况。真实 Chrome 1 passed（17.3s），`artifacts/test-runs/20261223-v4-b2-report-continuous/`；未改产品代码/版本；独立目视待验。 |
| 17 | 报告内容 | **既有实现复核通过/本地定向/视觉待验**：`NativeTrainingReport.vue`/`NativeEvaluation.vue` 已区分最佳与最终、Val 与独立 Test、指标缺失与真实零证据，报告来源/绑定与冻结评测只读；未改代码。真实 Chrome 隔离 HTTP 全套 `native-training-report.spec.ts` 2 passed（20.7s）：任务来源/历史分页/冻结评测，以及隔离成功报告 fixture 的 best、last、独立 Test 证据。输出在 `artifacts/test-runs/20261222-v4-b2-report-full/`；独立目视仍待验。 |
| 18 | 素材卡对齐 | **本地定向通过/视觉待验（P1-05状态几何修复）**：`vue-material-filter-visual` 既有12卡/图片比例/等宽等高/无溢出 **1 passed（22.3s）**（本轮修改后）；新增状态几何 **1 passed（17.5s）** 证明默认→悬停/焦点→选中→多选→取消一张→清空以及无hover选择前后卡片/图片/文件名/状态行/动作/邻卡/容器尺寸最大差0px；默认卡高由228.48调为236.48稳定、未改比例/映射。修前选中+12px/邻卡被拉高等probe JSON与修后截图在 `artifacts/test-runs/20261223-v4-p1-05-material-card/`；提交 `75dc87025`、`e508535d2`。 |
| 19 | 选中底栏 | **B1 已复核/本地定向通过/视觉待验；P1-05补状态几何**：`vue-material-filter-visual` 22.3s通过底栏出现/清除、末卡避让；新增状态几何 17.5s断言底栏出现/清除时卡几何与grid/scroll不变；`native-material-selection.spec.ts --grep "material selection supports invert page"` **1 passed（9.6s）**，`material-workflows`既有选中标注队列证据；完整跨页/筛选全选未在本用例中冒充通过。 |
| 20 | 正负样本 | **PARTIAL / 本地定向**：`dce55def4` 修复AI review候选与正式正/负/unannotated/annotated/partial分组重叠，SQLite API 3 passed3.42s；Postgres同步未真验。默认主要浏览维度仍PENDING待产品确认，未独立目视/完整分页排除验收。 |
| 23 | 人工标注工作区 | **B1本地定向补证/视觉待验**：新增真实Chrome 1 passed（13.5s）：输入框聚焦快捷键不删框、切换车辆类别class_id正确、键盘离输入可删所选框、下一张图404不串旧框并恢复重载。证据 `artifacts/test-runs/20261223-v4-b1-formal-annotation/final/`；提交 `a183779c2`。既有自动保存/冲突/返回队列证据复用；仍非整组目视签收。 |
| 24 | 悬停卡片动作 | **本地定向通过/视觉待验（P1-05改同模式overlay与受控省略）**：默认/悬停/键盘焦点/选中/无hover动作均可达；P1-05把原 selected static 切流改为全状态同一absolute overlay，head32+图标32高使动作落在状态行上方2px，文件名仅在动作可见时内padding104受控省略且outer rect不变、完整名保留title/文本。真实Chrome 新几何用例 **1 passed（17.5s）** 七状态与邻卡/容器delta0（含无hover）；原compact workflow **1 passed（22.3s）**、R2 material **1 passed（14.6s）**、real-material-delete三场景 **3 passed（49.1s）**；7张状态截图+geometry JSON `artifacts/test-runs/20261223-v4-p1-05-material-card/final-verified/`；提交 `75dc87025`、`e508535d2`。独立目视/125–150zoom未验。 |
| 25 | 按钮全跑顶栏 | **部分落地/本地定向/视觉与全站待验**：42.24.605–614 四样板页将主操作归本地 h1/工具栏（算法库同步+新增、训练任务新建+批量、素材库上传+更多、视频切帧创建），移出全局Teleport，App四路由不再重复h1；P0-01恢复唯一h1并分离candidate/current/before选择器。真实Chrome四页分别通过，vue-shell candidate三视口26.5s、algorithm visual18.8s、真实125/150 zoom14.5s；证据见handoff。其他仍用全局页动作槽的页面/全站视觉未验。 |
| 26 | 刷新按钮 | **部分实现/本地定向/视觉与全站待验**：总览5区同范围忙时单飞与质量中心 issues 同范围 refresh 单飞已有定向断言；质量中心失败时保留同范围旧成功数据并标记陈旧、其他筛选失败不显示旧列表、原身份重试通过（P1-01 3 passed/10.0s）。其余页局部刷新、图标/可访问名称/失败恢复统一与视觉未全量验，保持未闭合。 |
| 28 | AI 创建 | **D28本地定向通过/视觉待验（范围限模型radiogroup键盘）**：模型卡片补roving tabindex（仅选中可见模型/过滤无选中时首项为0）与Arrow Left/Up/Right/Down循环选择并同步焦点；选择调用既有chooseModel，aria-checked/click/API不变。真实Chrome扩展 `native-ai-create` 全链路用例 **1 passed（7.1s）**（方向键往返+筛选fallback+冻结/试跑/确认/恢复）；构建通过；证据 `artifacts/test-runs/20261223-v4-d28-ai-create-keyboard/final2/`；提交 `6ed206d2f`。其他AI创建交互/审核/真实模型/独立视觉未验，整项不关闭。 |
| 29 | 自动清洗 | **原Owner/本地定向通过；精修未完成**：跨页全选/排除、剔除先登记原删除计划等合同保持；删除回执中文映射全状态+未知安全回退；复核范围切换失败不冒充新筛选（陈旧提示+禁结果动作+按当前范围重试）；标注质量审计首次失败retry清错、翻页失败标旧页并按实际请求页重试。真实Chrome `native-cleaning` 整套 **2 passed（10.8s）**（筛选/审计双503恢复、六态回执、删除确认）与真实worker删除 **1 passed（18.9s）**；证据 `artifacts/test-runs/20261223-v4-d29-cleaning-audit-stale/`、`...-cleaning-result-stale/`、`...-cleaning-statuses/`、`...-cleaning-receipt-status/`；提交 `1f2ddf363`、`854f88482`、`0f3447cfb`、`9765978fe`。仅扫描/长清单视觉、独立壳体仍待，D29不关闭。 |
| 30 | 标签管理 | **本轮P1-04本地定向通过/视觉待验**：使用状态改按完整业务证据：任意明确正数=使用中，四项均合法且全0=未使用，部分缺失/无效=引用数据不完整；未读取与统计503失败独立（失败隐藏旧计数、alert说明、重试恢复）；标题展示四项拆分与不按0。页头新增标签归本地、刷新加Refresh图标/title/loading、编辑删除间距与危险区分；保留颜色/名称/编码/类别ID/别名/快捷键/历史停用计数/统一历史标签/审计/原回执和删除保护。真实Chrome label-management全4条 **4 passed（11.8s）**（含新增证据矩阵与503重试），隔离真实后端 label-catalog-receipt **1 passed（11.1s）**；`npm run build --prefix frontend`通过；证据 `artifacts/test-runs/20261223-v4-p1-04-labels/final-full/`、`.../real/`；提交 `6bc84f1fd`。独立目视、真实125/150缩放待验。 |
| 31 | 算力与节点 | **D31本地定向通过/视觉待验（范围限只读总览刷新）**：`ServiceNodesOverview.vue` 在已有成功节点快照后刷新失败时保留旧数据，但新增 role=status 陈旧提示（上次成功时间+本次刷新失败+可能非最新）；重试200后旧节点/提示清除。真实Chrome `service-nodes.spec.ts --grep "node overview"` **3 passed（6.4s）**，含原服务器事实/过滤/返回取消/首读403-503-空回归与新陈旧用例；`npm run build --prefix frontend`通过；证据 `artifacts/test-runs/20261223-v4-d31-node-stale/`；提交 `2813c6481`。节点操作/轮换安装/真实硬件/独立视觉未在本轮完成，D31整项不关闭。 |
| 32 | 母模型安全二次弹窗 | **本地定向通过/视觉与关闭路径待验**：`TrainingEnvironments.vue`安全校验二次确认改为结构化VNode，交代模型/来源/动作/风险并明确“开始安全校验/取消”；真实Chrome新增用例1 passed（5.6s），取消0 POST/按钮恢复、确认verify POST恰1且只显示受理或回执，原7用例回归7 passed（17.9s）；未声称独立UI验收或硬件。 |
| 33 | 节点和安装 | **D33本地定向通过/视觉待验（训练环境探测+母模型资产+节点清单+安装任务4类读取均已补陈旧提示）**：失败保留旧数据时显示各自的role=status陈旧快照（上次成功时间+本次失败+可能不是最新），恢复200清除；所有写/安装/取消/上传/校验/只读显示合同不变。真实Chrome 单独新用例 **1 passed（10.7s）**（资产/清单/安装任务三面503→200），训练环境探测扩展 **1 passed（7.3s）**；整套 `native-training-environments.spec.ts` **9 passed（36.1s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-d33-training-lists-stale/`；提交 `908b5c900`、`1c86f4b0f`。独立视觉/真实节点/GPU硬件未验，整项不关闭。 |
| 34 | 转换资源和厂商字典 | **D34本地定向通过/视觉待验（范围限转换资源刷新）**：旧资源保留时新增role=status陈旧快照提示（上次成功时间+本次刷新失败+资源状态可能不是最新）；失败时现有动作仍禁用，200恢复后换新资源并解禁header新增。真实Chrome app-shell新用例 **1 passed（6.3s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-d34-conversion-env-stale/final2/`；提交 `25f3a7407`。检测/删除/保存、厂商/芯片字典、真实工具链/硬件与独立视觉未验，整项不关闭。 |
| 35 | 整行切厂商 | **D35本地定向通过/视觉待验**：`CatalogPreview.vue`厂商行可按整行非动作单元格切换当前厂商并重载对应芯片，但button/link/menu仍保持自身动作且不误切；原name按钮保留键盘路径；厂商行cursor:pointer。真实Chrome `catalog-preview.spec.ts --grep "vendor catalog row click"` **1 passed（4.8s）**，整套 **5 passed（20.9s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-d35-vendor-row/`；提交 `4dfca87ff`。正式管理写/检测、真实硬件、独立视觉未验，整项不关闭。 |
| 37 | AI 辅助配置 | **D37本地定向通过/视觉待验**：模型列表/提示词列表失败保留旧值有role=status陈旧提示并恢复清除；容量证据检查发起前清瞬态旧结果，503后回落模型当前容量事实并显示错误，重试成功清错换新。真实Chrome `app-shell.spec.ts --grep "AI configuration marks retained visual model rows stale"` **1 passed（4.9s）**（含模型+提示词陈旧+容量诊断三态）；构建通过；证据 `artifacts/test-runs/20261223-v4-d37-capacity-stale/final/`、`...-ai-config-stale/`、`...-prompt-stale/`；提交 `e31f76b7b`、`a5f9458c3`、`a95952ef0`。其余D37链路/独立视觉/缩放未验，整项不关闭。 |
| 38 | 存储管理 | **D38本地定向通过/视觉待验（范围限来源列表刷新）**：读取失败从共享操作错误分离到 readError，成功重读清旧读错并更新成功时间；旧sources保留时新增role=status陈旧提示。真实Chrome `app-shell` 新用例 **1 passed（4.3s）** + `storage-import` rescan回归 **1 passed（4.5s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-d38-storage-stale/`；提交 `1b712d69d`。其他存储分区/真实导入重扫/视觉未验，整项不关闭。 |
| 40 | 平台对接 | **D40本地定向通过/视觉待验（平台config/交付映射/发布对账/交互日志汇总+明细/PT权重/同步历史陈旧提示已补，后两者新增显式只读刷新）**：失败保留旧数据时显示role=status陈旧快照（上次成功时间+本次失败+可能不是最新），恢复200清除；原写/映射/同步/脱敏/不自动下载上传/轮询合同不变。真实Chrome首条分组用例扩展 **1 passed（7.3s）**，整套 `native-platform-integration.spec.ts` **3 passed（11.2s）**；构建通过；证据 `artifacts/test-runs/20261223-v4-d40-platform-history-stale/`；提交 `75b20c764`、`21b9031fb`、`8e67351d5`、`23e256e3f`、`4b147efde`。真实外部平台/独立视觉/缩放与共享组合其他消费者连测未验，整项不宣称独立验收。 |
| 41.1 | 精致、好用 | **PARTIAL / LOCALLY_VERIFIED / VISUAL_NOT_VERIFIED**：局部改进证据有 P1-04 标签引用真实性/页头，P1-05 选中/悬停/多选/清空0px几何变化，D28 模型radiogroup键盘，D29/D37/D38/D40陈旧/失败恢复。未做全站逐页独立好用验收；非PASS。 |
| 41.2 | 按钮体系 | **PARTIAL / LOCALLY_VERIFIED / VISUAL_NOT_VERIFIED**：U2早期真实Chrome已验主/次/软/ghost按钮色阶、active/focus-visible、reduced-motion toggle0s；本轮 D28 模型radio方向键/roving tab、P1-04特殊图标/刷新按钮、D33/34/37/38/40错误恢复按钮通过。全站各按钮loading/disabled/图标组合未独立逐页签收。 |
| 41.3 | 留白 | **PARTIAL / LOCALLY_VERIFIED / VISUAL_NOT_VERIFIED**：P1-05默认卡高由228.48调为236.48以稳定动作命中区且全状态不变（历史密度266.984→原240.484→236.48），P1-04收敛标签页头，P1-02/33真实窄屏/缩放检查无新增大面积空白；无全站留白审计/独立目视。 |
| 41.4 | 文本换行 | **PARTIAL / LOCALLY_VERIFIED / VISUAL_NOT_VERIFIED**：P1-02 1440/真实125%/150%表头无换行、耗时完整title；P1-04长标签/编码/409以及P1-05长文件名受控省略+完整title；本轮新增AI配置390px根无横溢且刷新/诊断可见（1 passed/5.0s，证据 `artifacts/test-runs/20261223-v4-e41-ai-config-narrow/`，提交 `0ee5da8c4`）。全站长文本未穷举。 |
| 41.5 | 布局 | **PARTIAL / LOCALLY_VERIFIED / VISUAL_NOT_VERIFIED**：P1-02真实125/150缩放列密档/固定操作列/底栏不遮；P1-05七状态卡片/邻卡/grid0px；本轮AI配置390×844无横溢且关键操作可见；U3真实弹层双层；D29/D31/D33/D34/D37/D38/D40各局部布局状态通过。无全站逐路由独立布局验收。 |
| 41.6 | 图形化 | **NOT_VERIFIED / PARTIAL_DISJOINT_EVIDENCE**：本轮未新增针对性图形化验收；分散证据仅见P1-03“仅看可训练”关闭环/蓝底Check状态、P1-04 Refresh图标与醒目告警、P1-05动作露出不改变图像/标注映射、D35整行可点击指针。未独立逐图验收或图表可读性签收。 |
| 41.7 | 弹窗 | **PARTIAL / LOCALLY_VERIFIED / VISUAL_NOT_VERIFIED**：U3/U5新真实Chrome用例（10.1s；首个收口联接提交 `0492b064b`/`dbf986476`）覆盖进入中Esc、3轮开关、退场中重开、真实双层editor、Esc仅关顶层、焦点回真实触发按钮、再次Esc回标题、`el-popup-parent--hidden`释放、reduced-motion入口时长1e-05s；原button/U2首样板与D37容量诊断通过。未对全站抽屉/嵌套/安全确认逐页签收。 |

## 三组 B 样板占位

| 样板 | 用户任务与首个检查点 | 状态 |
|---|---|---|
| B1 素材库与正式标注 | 有数据时识别并选中素材→正式保存→回原对象；必须验证 M0–M5 与视觉但不以几何代替目视 | **PARTIAL / LOCALLY_VERIFIED / VISUAL_NOT_VERIFIED**：素材卡默认/悬停/键盘焦点/触屏可达（4ee052b94）；真实 Chrome 选中队列→正式标注→返回（7.9s）、负样本页签/公共池（1.3m/17.7s）、自动保存/冲突/最后框（真实服务 14.3s/7.8s）已通过；真实删除三场景修复后通过。尚无三组样板统一连续路径签收与独立目视。 |
| B2 混合训练任务与三步创建 | 混合状态首屏找失败→三步可回退→最终只提交一次→返回原任务 | **PARTIAL / LOCALLY_VERIFIED / VISUAL_NOT_VERIFIED**：第12.1–12.4 既有三步向导真实 Chrome 通过（overlay 8.9s/ordinary 6.9s）；第13行长摘要、第14详情中文化、第15评测页签缓存已落地并定向通过；第17报告内容全套2 passed；第16连续路径仅部分验证。未完成整组统一签收。 |
| B3 总览与质量中心 | 总览找待处理项→沿同一范围进质量概览与真实样本→切回恢复位置 | **PARTIAL / LOCALLY_VERIFIED / VISUAL_NOT_VERIFIED**：真实总览刷新失败保留旧指标并明示陈旧（1 passed 10.5s）、质量概览覆盖率33%与3/1分母/素材与训练下钻、智能审计入口（1 passed 20.3s）、算法库跳转已有证据；尚无同一业务身份下“筛选→切回原位置”的完整连续路径与独立目视。 |

## 证据保存约定

### 补充：B3 标注/用途中文与无失败区中性态（42.24.608）

- 质量中心列表：标注状态和用途不再裸露英文/空白，真实缺失为“未提供”，真实 Chrome 13.8s（`artifacts/test-runs/20261223-v4-b3-states-overview/`）；仅证明已标注、未标注及 split 缺失行，未知状态枚举截图仍待。
- 总览失败区：无失败行时移除 danger 类、改为中性紧凑空态；有失败行仍用 danger。核心/次要指标层次与成功/运行/异常混合数据、跨项目迟到响应仍需继续验证。

### 补充：B3 总览六指标主次（42.24.609）

- 标注率/已标注/素材为主组（主蓝顶边、浅蓝底、28px数值），标注框/算法总数/数据集为次组（中性、20px）；数值/口径不变。真实 Chrome `overview-tabs` 扩展断言1 passed（13.2s），截图在 `artifacts/test-runs/20261223-v4-b3-overview-hierarchy/`。成功/运行/异常混合数据与跨项目迟到响应仍待。

### 补充：B1 第18项素材卡密度（42.24.610）

- `MaterialLibrary.vue`卡名可见且动作与其同排，状态/框数单独紧凑尾行，去除动作空占整行；桌面默认动作仍 hover/focus/selected/touch 显露，宽度占位保留不跳动。真实 Chrome：`vue-material-filter-visual`1 passed（22.9s，同夹具12卡等高/等宽/无溢出+touch）、`experience-r2-material`1 passed（14.9s）、真实删除未知回执1 passed（16.3s）；改前/改后标准侧栏1440×900首卡宽222.391相同、高266.984→240.484（-26.5px）。证据 `artifacts/test-runs/20261223-v4-b1-density/`；缩略图占比/125%缩放/全部删除场景/独立视觉仍待。

### 补充：U4/C25 训练任务页头本地归属（42.24.611）

- `TrainingTasks.vue` 标题/新建训练/批量操作归本地 header，移除该页全局 Teleport；列表筛选、已选批量栏和详情动作仍在各自区域；`App.vue` 保留下方页面唯一标题。真实 Chrome `training-tasks-native` 任务停止用例1 passed（4.7s），标题唯一/动作位于header/全局动作槽空/原停止确认与CANCEL_REQUESTED语义保持；截图 `artifacts/test-runs/20261223-v4-u4-training-heading/`。素材库/视频页仍待U4推广与视觉。

### 补充：U4/C25 素材库页头与分段控件（42.24.612）

- 素材库 standalone 本地 h2+说明+上传/更多操作同 header，全局 App h1/Teleport 不在该页重复；网格/列表、大图/标准/紧凑为统一分段控件，选中白底细蓝边+轻阴影、hover淡蓝、ARIA保持。真实 Chrome `vue-material-filter-visual`1 passed（22.8s），`experience-r2-material`1 passed（14.9s），`experience-r2-algorithm`9.3s passed；截图 `artifacts/test-runs/20261223-v4-u4-materials-heading/`。视频切帧页头、局部刷新统一与独立视觉待。

### 补充：U4/C25 视频切帧页头本地归属（42.24.613）

- `VideoTasks.vue` 本地h2+说明+创建切帧主按钮（原disabled/openCreate），刷新/查看素材库留次级工具栏；App仅该路由隐藏重复h1。真实Chrome两恢复分支2 passed（8.1s）验证标题唯一/按钮在本地header/全局动作槽空/原回执恢复链路；截图 `artifacts/test-runs/20261223-v4-u4-video-heading/`。四页头动作归属样板（算法/训练/素材/视频）已本地实现并分别验证；独立视觉、缩放与局部刷新统一仍待。

### 补充：U4/C26 总览同范围刷新单飞（42.24.614）

- `Overview.vue` 五个区域load在busy时直接return，消除挂起期间再取消并重发；原区块独立与迟到隔离不变。真实Chrome `app-shell`总览质量用例扩展：1个snapshot初始+同任务两次click仅新增1个请求、disabled等待、释放后enabled及覆盖率75%后续通过，1 passed（4.5s），证据 `artifacts/test-runs/20261223-v4-u4-refresh-dedupe/`。其他页刷新统一/视觉/缩放仍待。

### 补充：U5-03 同一FP队列连续验证（不升版）

- 同报告同FP过滤下：打开frame.png expanded复核→“下一张”到frame-b.png仍expanded→Esc焦点回对应i2触发按钮；filter/URL/rollback scroll保持，确认真实next与返回上下文，而非跨范围拼接。真实Chrome1 passed（18.7s），证据 `artifacts/test-runs/20261223-v4-u5-report-fp-chain/`。

- 测试运行证据仅置 `test-results/`、`artifacts/test-runs/` 等忽略目录；不提交截图、日志或临时数据库。
- 最终 CI 状态必须在推送后用最终 HEAD 的准确 SHA 单次查询；本条不预写 `CI_PASS`。
- 自查看图/测量均为功能与几何证据，独立目视仍为 `VISUAL_NOT_VERIFIED`。

## B3 第4项：旧质量中心 → Vue/保留入口映射（2026-12-22，42.24.601）

| 旧入口/能力 | 旧 Owner | 当前目标与进入方式 | 本地证据 |
|---|---|---|---|
| 质量概览 | `qualityTabs411()` overview + v53/v61 有界摘要 | Vue `quality-centre`，`/projects/:id/quality` 默认页签 | 真实隔离 Chrome：覆盖率、3/1 分母、素材/训练下钻及重试已通过 |
| 场景算法实测 | 旧 `QualityDetectionWorkbenchRuntime`（detect） | Vue `scenario-validation`，质量中心头部“场景实测任务” | 真实隔离 Chrome（13.4s）：到达 `scenario-validation` 且“新建场景检测”可见，浏览器返回到原质量中心 |
| 高级评测 | 旧 `AdvancedEvaluationRuntime`（advanced） | 仍由旧 Owner 负责；Vue 质量中心“高级评测”经 `spa_handoff=1&quality_tab=advanced` 进入旧“模型深度评测”，有“返回质量中心” | 真实隔离 Chrome（11.6s）+ Node 32 passed；未重跑旧高级评测全部业务操作 |
| 母模型评测 | 旧 `MotherModelEvaluationRuntime.open()` | Vue `MotherModelEvaluation`，`/quality/mother-model-evaluations`，质量中心头部“母模型评测” | 真实隔离 Chrome（13.4s）：到达“评测历史”，浏览器返回原质量中心 |
| 标签审计 | 旧标签治理入口 | Vue `labels`，头部“标签审计” | 真实隔离 Chrome（11.9s）：到达“标签管理”区域并返回原质量中心；未重走完整标签写入操作 |
| 清洗治理 | 旧治理入口 | Vue `native-cleaning`，头部“清洗与治理” | 真实隔离 Chrome（11.9s）：到达“素材清洗任务”区域并返回原质量中心；未重走完整清洗写入操作 |
| 智能审计 | Smart Audit | `QualityCentre.vue` “智能审计”页签 | 真实 Chrome 既有用例 1 passed（20.3s），无写入且状态保持 |
