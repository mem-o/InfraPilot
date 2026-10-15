# InfraRepository API（T1–T5）

## 生命周期与范围

`InfraRepository(db_path: Path)` 仅保留路径，不开库、不建表、不迁移。
显式 `migrate() -> MigrationReceipt` 委托 `schema.migrate`；业务库升级、备份与
恢复行为见 schema。没有迁移的库不能查询或导入。仓库不导入 GUI、检测器或模型。

`query` 与 `snapshot_hash` 使用只读连接和显式读事务；不会创建不存在的数据库。
`apply_import` 使用 `BEGIN IMMEDIATE`，来源、实体和操作回执必须在同一事务提交。
异常退出会回滚并关闭连接。应用正式导入仍须走经用户确认的 `import_batch` 命令；
此底层 API 不代表 Agent 获得正式写库权限。

## 白名单查询

`query(spec: QuerySpec | dict) -> DatasetSnapshot`。dict 只接受 QuerySpec 的六个字段：
`entity`、`filters`、`group_by`、`aggregates`、`order_by`、`limit`。
`entity` 必须为 schema.TABLES 中的逻辑实体名或受限别名 `maintenance_history`，
不接受任意表名或 SQL。该别名只返回有 source_id 且 status=performed 的历史事件。
字段来自该受信任实体的数据库列白名单；过滤值只通过 SQL 参数绑定。

- `filters={"asset_type":"road"}` 等价于 `eq`。多个字段和多个操作条件使用 AND。
- 操作：`eq`、`ne`、`lt`、`lte`、`gt`、`gte`、`in`、`is_null`。
  `in` 要求列表，最多 10000 个有限 JSON 标量；空列表无匹配。
  `eq: null` / `ne: null` 等价于 IS NULL / IS NOT NULL。
  `is_null` 只接受布尔值。`in` 中的 null 沿用 SQLite IN 的 NULL 语义；
  查询缺测应使用 `is_null: true`。时间列的标量比较和 in 值同样要求含时区，并归一化为 UTC 后绑定。
  不支持嵌套对象、表达式或任意 SQL 运算符。
- `group_by` 是列名列表。`aggregates` 格式为
  `{"n":{"function":"count","field":"*"},"mean":{"function":"avg","field":"value"}}`。
  支持 count/sum/avg/min/max；只有 count 接受 `*`。
  sum/avg 只接受声明为 REAL/INTEGER 的列，防止字符串被 SQLite 静默转成 0。
  min/max 沿用 SQLite 的数值/文本排序语义；未声明类型的 raw_value 不允许 sum/avg。
  alias 必须为 ASCII 标识符且不能与实体列名冲突。
- `order_by=["metric_code","-value"]` 表示升序/降序；聚合后只能排序分组列或 alias。
  未显式排序默认主键升序，分组默认分组键升序；自定义排序追加主键/分组键打破平局。
- `limit` 为 0～10000 的整数，不接受 bool、负数、小数、offset 或其他未知参数。

快照 `rows` 仅是预览；`returned_count=len(rows)`。
`total_count` 始终为完整筛选的原始实体记录数，分组后仍不是组数。
聚合在完整筛选数据上计算；空集 count 返回 0，其余聚合依 SQLite 返回 null。
数值 null 不会补成 0；数据库 `*_json` 列在 rows 中保留为 JSON 文本。
所有契约可用 `.to_dict()` 后交给 JSON 序列化。

`content_hash` 是完整匹配实体行、实体名、过滤、分组、聚合定义和来源计数的
SHA-256，不含 limit、order_by、预览行顺序、id 或 as_of。
因此调整预览长度/排序不会改变 hash，隐藏记录变化会改变 hash。
快照 id 是独立随机标识，as_of 为 UTC ISO 时间。

### 来源计数

`source_counts` 基于完整筛选，分组和 limit 均不截断来源统计，每个匹配行计一次：

- assets / inspections / evidence：自身 source_id → sources.kind
- observations：inspection.source_id → sources.kind
- components：所属资产的来源；这是构件登记来源，不是检测输入来源
- assessment_inputs / forecast_inputs：真实 observation → inspection → sources.kind
- sources：自身 kind；legacy_links：明确标记 legacy
- maintenance / maintenance_history：自身 source_id → sources.kind；正式记录无来源时为 unattributed
- assessments / forecasts 及维护关联、standards / operations：unattributed

分析或养护的输入可能来自多源，不能用资产登记来源冒充分析输入来源。
分析行及养护关联行仍返回 unattributed；T5 新增 forecast_inputs 的逐观测来源计数，
完整结果 JSON 另外保留输入来源统计。不把资产登记来源冒充模拟分析的真实输入。
该计数仅是数据来源，不表示验证集资格或国内规范适用性。

## 目标状态哈希

`snapshot_hash() -> str` 在一致读事务中计算整个 infra 业务状态。
包括 sources、assets、components、evidence、inspections、observations、standards、
assessments、assessment_inputs、forecasts、forecast_inputs、maintenance、maintenance_assessments、
maintenance_forecasts、legacy_links，以及当前存在的 settings、旧 inspections、
旧 decisions、旧 ai_analyses 四张兼容业务表。各表按规范 JSON 内容排序后哈希。

不含 infra_operations、schema_migrations、SQLite内部表或结构元数据；
重复导入仅新增回执时业务状态 hash 不变。
旧记录/预算设置变化亦使确认过期。DatasetSnapshot.content_hash 是筛选数据的 hash，
不能代替此目标状态 hash；ImportBatch.content_hash 则是预览批次 payload 的 hash。

## 原子导入

`apply_import(batch: ImportBatch, *, operation_id: str, expected_hash: str, confirmation_hash: str | None = None) -> ImportReceipt`。
调用前取得目标 `snapshot_hash()`；准备批次不写库，确认时传入该值。
仓库首先冻结一份 JSON payload，校验非空 batch.content_hash 与 computed_hash 一致。
若 batch.target_snapshot_hash 非空，必须等于 expected_hash。
批次有任何 errors 即整批拒绝，不忽略坏行后返回成功。

写事务内先查 operation_id：

1. 已提交且 command=import_batch、payload_hash 相同：直接返回原回执，不重复写入；
   可携原来的 expected_hash 重试/重开恢复。
2. 同 ID 不同命令或 payload，或回执状态未提交：拒绝。
3. 新操作：取得写锁后重新计算目标 snapshot_hash；不匹配即过期拒绝。

payload_hash 绑定 source、entities、errors；批次 id/content_hash/target_snapshot_hash
是预览元数据，不参与 payload_hash。已成功操作的幂等判断优先于状态过期检查。
T5 的 `execute_confirmed` 另传绑定完整已解析预览和 expected_hash 的
confirmation_hash；此时操作 hash 同时绑定实际内容 hash 和确认 hash，不能用同一
确认标记替换不同批次内容。省略该可选参数保持 T1/T2 原调用及既有回执兼容。

仅允许导入 assets、components、evidence、inspections、observations、legacy_links、
maintenance_history。历史事件使用专用别名，不能使用普通 maintenance 导入。
source 由 batch.source 单独写入；禁止把 sources 混进 entities。
standards、assessments、forecasts、maintenance 及各正式分析关联均不开放导入，
不能借批量导入冒充已验证规范或绕过保存分析/批准养护。

- source.id 与合法 kind 必需：ltpp/simulated/vehicle/legacy/manual。
  来源首次缺 imported_at 时自动填 UTC；已有来源仅比较此次提供的 metadata，
  不同值拒绝，未提供的旧 metadata 不覆盖，自动生成时间也不会重生成。
- assets/inspections/evidence 的 source_id 可省略，由 batch.source.id 补齐；
  显式不同 source_id 拒绝。观测必须属于同来源的检测；关联 evidence 也必须同源。
  同一资产可由不同来源进行检测，资产登记来源不强制等于检测来源。
- 所有实体/来源未知字段拒绝；SQL NULL/0 分开保存。
  TEXT、INTEGER、REAL 校验类型，数值必须有限；JSON 列规范化编码。
  已提供的 imported_at/observed_at/recorded_at/capture_time 必须是含时区 ISO datetime，
  保存为 UTC isoformat；不同偏移量的等价时刻一致，查询比较/排序按真实时间。
  原始时间表示由原来源文件/evidence 追溯，旧兼容表的时间不改写；
  必需字段缺失、唯一键、外键、跨资产组合与其他 schema 约束均整批拒绝。
  inspected_at 不存在，observed_at 是真实观测时间，recorded_at 是记录时间；
  不把自动 imported_at 伪装成观测时间。
- assets/components 内部父子引用按依赖排序；循环拒绝，不自动创建缺失父实体。
- 相同主键、完整规范化内容相同的已有实体计 skipped；同主键不同内容拒绝，
  来源内检测唯一键冲突拒绝。第一阶段没有自动覆盖，updated=0。
- legacy_links 的 entity_type 使用 inspection/assessment/maintenance 单数；
  entity_id 可空以保留待关联历史记录，不凭图片伪造资产。
- maintenance_history 必须有来源主键、performed 状态和含时区实际日期；
  candidate_id 必须为 historical:<source_id>:<source_record_id>。拒绝 legacy 来源、
  计划/估价/成本目录/proposal_json 字段，以及有费用却没有明确币种的记录。未知费用保留 null，
  不产生正式批准或评定/预测关系。原正式维护行在 v2 迁移后保留空来源及所有原值。
- 成功回执 inserted/skipped 只计实体行，不计 source；updated/rejected=0、errors=[]。
  source 与每个实体及回执同时提交；连回执写入失败也会回滚全部业务行。

无效参数、准备错误、payload/目标 hash 不符、来源/记录内容冲突、过期状态：ValueError。
数据库唯一键/外键/归属与非空等约束失败：sqlite3.IntegrityError。
两类失败均不保留来源、业务实体或操作回执。查询未迁移库/新版本库拒绝；
不存在路径的只读访问依 SQLite 抛出打开错误。

## 验证

仅使用临时数据库；未修改真实业务库。

```sh
python -m unittest discover -s tests -p test_infra_repository.py -v
python -m unittest discover -s tests -p test_infra_schema.py -v
python -m unittest discover -s tests -q
```

## Additional reviewed query guarantees

Query inputs are detached from caller-owned mutable containers before SQL and
snapshot metadata are built. Aggregate aliases are checked case-insensitively
against table fields and each other, matching SQLite row lookup semantics.
Non-finite aggregate results are rejected explicitly; overflow is never returned
as a successful Infinity, null or zero result.

## T3 consistent assessment reads

`assessment_inputs(component_id, *, as_of)` returns the owned component/asset,
all candidate inspections and observations at or before the normalized measurement
time, their sources and observation evidence in one read-only transaction. It
requires explicit schema v3 migration, does not use the query preview limit, and
does not save an assessment. Time/source metadata is retained for provenance;
measurement-time cutoff is not proof of historical publication availability.
See `standard-rules.md` for whole-survey selection and the pure assessment API.

## T4 consistent prediction reads

`prediction_inputs(*, metric, component_id=None, as_of=None)` returns full owned
components/assets, inspections, observations matching the parameterized metric,
performed maintenance and source/evidence metadata in one read-only transaction.
The optional UTC cutoff applies to both measured and performed dates. No preview
truncation, migration or business writes occur. Eligibility, same-day repeat-run
aggregation, cohort/source isolation and calendar target selection are handled by
`prediction.py`; see `prediction-evaluation.md`. Historical ingestion/release dates
remain provenance and are not relabeled as historical real-time availability.

## T5 explicit confirmed analysis and maintenance writes

`save_analysis(assessments, forecasts, *, operation_id, expected_hash) -> dict`
accepts complete typed contracts or their exact JSON objects. At least one result
is required; duplicate IDs, partial/forged snapshots and unknown contract fields
are rejected. Under `BEGIN IMMEDIATE`, it checks the whole-business target hash,
recomputes assessments from current physical inputs and forecasts from current
inputs plus the resolved model snapshot, then compares complete results before
writing. It stores the standard registry metadata, full result JSON and every
observation association atomically with the receipt. Existing saved rows and
association sets must match exactly. An insufficient-data result can be saved as
such; persistence is not evidence of a valid score or effective forecast.

`approve_maintenance(candidate, assessments, forecasts, *, operation_id,
expected_hash) -> dict` additionally requires the exact complete basis ID sets,
matching asset/component ownership and a candidate reproducible from those bases,
its catalog and explicit budget. Unknown costs and insufficient budget reject.
It saves any new bases and every action with all assessment/forecast links in the
same transaction. Approval does not mark work performed or create measured benefit.
The same candidate cannot be approved twice under different operation IDs.

These methods bind complete payloads and expected_hash to the operation ID. An
identical committed retry returns its original receipt before checking current
state; a different payload/command conflicts. Any validation or transaction failure
rolls back domain writes and the receipt together.

`services.decision_execution.execute_confirmed` has only four explicit commands:
dispatch_legacy_plan, save_analysis, approve_maintenance and import_batch. It is a
trusted application service, not an Agent-callable tool or a confirmation authority.
T12 must resolve locally registered owner/session-checked snapshots and receive a
real confirmation event before calling it. Database and storage paths must match;
unknown commands or payload keys are rejected. For dispatch export/recovery and
the minimal Tk integration, see `maintenance-execution.md`.
