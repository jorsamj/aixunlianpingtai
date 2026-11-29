# U3 规模验收运行手册（2026-11-29）

本手册只整理现有入口，不触发 20 万级专项，不切换正式 PostgreSQL，不操作生产数据。

## 1. 前置边界

- 只在 GitHub-hosted CI 或隔离测试目录执行规模测试。
- 20k/30k 素材选择、冻结、准备验证不得在本地生成万级数据。
- 不启用正式 Picker PostgreSQL 读取 Owner。
- 不修改 VERSION、受保护文档、生产配置或真实节点。

## 2. 现有入口

| 目标 | 入口 |
|---|---|
| P4 SQLite/PG 业务读、READY、写入成本 | `tests/performance/test_u3_p4_scale.py` |
| 20k/30k HTTP 冻结 + 真实 Worker 引用 guard | `tests/api/test_training_request.py::test_frozen_20000_http_parent_reaches_real_prepare_worker_reference_guard` |
| 正式 API/SQLite/PG 选择差分 | `tests/integration/test_u3_picker_business_postgres.py` |
| 小型 start → prepare → input_freeze | `tests/api/test_training_request.py::test_frozen_selection_start_reaches_real_prepare_freeze` |
| 增量同步与 READY | `tests/integration/test_u3_incremental_sync_postgres.py` |

## 3. P4 运行参数

```text
RUN_U3_P4_SCALE=1
P4_PROFILE=1                 # 可选；开启 SQL/GT/READY 分段
SCALE_MATERIALS=300          # 本地只允许小规模
SCALE_GT=100
P4_SAMPLES=2
P4_SYNC_LIMIT=200
P4_SYNC_BATCHES=20
P4_RESULTS_PATH=p4-results.json
```

本地命令（仅小规模）：

```powershell
$env:RUN_U3_P4_SCALE='1'
$env:P4_PROFILE='1'
$env:SCALE_MATERIALS='300'
$env:SCALE_GT='100'
python -m pytest -q -p no:cacheprovider tests/performance/test_u3_p4_scale.py -x
```

CI 规模运行由现有 GitHub-hosted Job 执行，不在本机重复。

## 4. 必须核对

- 正式 API、SQLite Provider、PG Provider 的 ID 集合、数量、摘要一致。
- 正样本、confirmed_negative、pending_review、Test 保留、退役、历史、目标算法池、手工排除。
- Train/Val/Test 完整分区；Test 与请求 Test 一致。
- exact 与 deferred 均记录；不得用 deferred 冒充 exact。
- 深分页、候选游标、READY 对账、原子发布、失败关闭。
- 20k/30k：真实 `train/start`、持久 payload、TRAINING_PREPARE、`input_freeze`。
- 性能：同环境、同负载、同夹具；记录 SQL 次数、连接次数、单次 p50/p95、真实集合与摘要。

## 5. 结果判定

- 集合/摘要/角色/Test/退役/历史任一不一致：失败关闭，不进入部署准备。
- 只完成引用 guard、未完成 `input_freeze`：不得称为规模验收通过。
- 本地小规模结果不能外推到 20 万。
- CI 未完成：只报告 `CI_PENDING`，不报告通过。

## 6. 后续一次性验收建议

1. 先跑 20k/30k GitHub CI 全链。
2. 再跑 P4 规模场景，固定样本数与负载。
3. 最后跑增量同步/READY 对账。
4. 汇总集合、摘要、性能、失败关闭证据。
5. 通过后才进入部署准备和双 4070 环境验收；真实硬件仍保持 `HARDWARE_PENDING`，直到独立板端证据。
