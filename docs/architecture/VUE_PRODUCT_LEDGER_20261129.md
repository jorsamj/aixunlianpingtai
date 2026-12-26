# Vue 产品功能保留台账（2026-11-29）

> 2026-11-29 源码快照。后续 Vue 专项进度集中维护在 [Vue 全量迁移主文档](VUE_FULL_MIGRATION_MASTER.md)。

状态只使用：原生 / 部分 / legacy / 未核实。台账不是验收结论。

| 功能 | 正式 Vue 入口 | Owner / API | 状态 | 备注 |
|---|---|---|---|---|
| 算法库 | `/algorithms` | Algorithm catalog / v12 | 原生 | 全宽横向卡片，卡片内展开版本；保留报告、下载、转换、交付及训练任务入口 |
| 工作台导航 | 应用页头与主导航 | Vue Router / 现有 Handoff | 原生 | 侧栏、项目切换和来源返回；保留历史数据迁移中心及 AI 算法底座 |
| 素材库操作入口 | `/materials` | MaterialLibrary / Materials | 原生 | 标注台、图片上传和 ZIP 导入各有正式入口，保留相应完整工作台 |
| ZIP 导入与标签统一 | `/materials/zip` | Uppy / ZipImportRuntime / v19 | 原生 | 单一任务表；标签统一、正负样本、无标注分组及文件夹沿用共享 Runtime |
| 算法跨工作台操作 | 版本详情与更多操作 | 原转换、交付、报告和同步 Owner | 部分 | 未证明写入和诊断能力全等价的完整入口继续可达 |
| 训练创建 | `/training/create` | TrainReq / v12 | 原生 | 正负引用、继承、固定 Test、补数、诊断、恢复 |
| 训练任务 | `/training/tasks` | task runtime / v62 | 原生 | 状态、进度、ETA、日志、暂停/恢复/停止、删除 |
| 训练报告 | `/training/reports/:jobId` | report / v44 | 原生 | 概况、历史、独立评测、样本、溯源、重读、滚动复位 |
| 质量中心 | `/quality` | quality / v62 | 原生 | 趋势、问题素材、训练、标签审计、清洗 |
| 场景实测 | `/scenario-validation` | deployment tests / v61 | 原生 | 单图/批量/A-B、环境、详情、结果图、重试/取消/反馈 |
| 模型转换环境 | `/conversion-environment` | conversion / v39 | 原生 | 资源创建/编辑/检测/删除 |
| 平台对接 | `/platform-integration` | external publish / v64 | 原生 | 配置、测试、同步、映射启停/目标/芯片绑定 |
| AI 辅助配置 | `/ai-configuration` | ai config / v35 | 原生 | 模型增删改停、诊断、模板增删改 |
| 存储管理 | `/storage` | storage sources / v61 | 原生 | 来源增改、测试、rescan、引用、默认保护、删除 |
| 算力与节点 | `/nodes` | service nodes / v63 | 原生 | 列表、创建、编辑、删除、连接测试、令牌轮换 |
| 畅联云数据 | `/changlian-data` | external data | 原生 | 产品/版本/权重读取、详情、远链 |
| 高级场景评测旧配置 | 质量中心 legacy | legacy workbench | legacy | 未用空白壳替代 |
| 平台映射 vendor/chip 字典选择器 | 平台对接 JSON 高级编辑 | external publish | 部分 | JSON 可编辑；完整选择器未迁移 |
| 其他低频历史诊断 | legacy | 原服务 | legacy | P2，按产品要求暂留 |

## 明确未完成

- 场景实测：部分 legacy 高级配置、完整结果对比视图。
- 平台映射：厂商/芯片字典选择器，当前为 JSON 高级编辑。
- 训练报告：最终 epoch 指标快照未由后端提供时，不推断。
- U3：恢复素材正式资格、手工排除的代表性三方证据尚未补。
