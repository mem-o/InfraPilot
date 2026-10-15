# T4：有时间约束的 IRI 预测与说明性评估

## 范围与接口

首版仅适用于 road 资产的 pavement 构件、实测 `iri`、单位 m/km，以及
12 个日历月预测。桥梁、隧道及其他构件返回 `not_applicable`；其他指标和
预测窗口明确拒绝。没有对应规范或验证时不扩充桥隧预测，不把美国 IRI
当成已满足中国/JTG 道路条件的测量。

- `build_samples(repo, *, metric, horizon_months=12) -> list[dict]`
- `sample_report(...) -> dict`：另列已知处治窗口、没有真实目标、拒绝观测和不适用构件。
- `fit_model(train_rows, *, kind) -> dict`：persistence、past_trend、ridge。
- `predict_condition(repo, component_id, *, origin_time, horizon_months, model) -> ForecastResult`
- `split_samples(...)` 与 `evaluate_samples(...)` 固定前向时间/整资产分组留出。
- `evaluate_model(model, rows)` 返回 MAE、RMSE、成功/失败样本及历史覆盖分组。

这些计算不迁移数据库，不写正式评定、预测或养护表。仓库
`prediction_inputs(metric=..., component_id=None, as_of=None)` 在一个只读事务
中完整读取相关资产、构件、检测、观测、来源与已发生事件，没有预览行数截断。
预测读同时对观测时间与已发生事件日期施加起报截止；所有 SQL 参数化。
来源导入追踪的全导出 records/history_records 不作为预测时输入携带。

## 真实目标与起报可见性

先将同一构件、来源、调查批次、方向/车道、UTC 日内的有效 repeat runs
求均值，再形成纵向序列。日内不同时刻的重复 run 仍是一场调查；聚合时间
使用该组最晚可见 run 时间。预测时仓库先排除起报之后的 run，因此尚未发生
的日内 run 不进入特征。同日不同调查若数值、来源或范围冲突则明确拒绝；
不按未来误差挑调查，不把重复 run 当不同纵向样本。缺批次 ID 时以检测 ID
区分调查，避免凭空认定重复调查。

真实标签为起报后 9～15 日历月内、同来源类别的有效观测。加月采用日历月末
截断，如 2020-05-31 加 9 月为 2021-02-28。选离起报加 12 月最近的测量，
等距选较早测量；没有真实目标就不造标签。样本保存 `origin_time`、
`target_observed_at`、`actual_horizon_days` 及双方原观测 ID。实际标签间隔
仅用于标签/评估记录，绝不作为起报时未知的特征。

固定特征为：

1. latest_iri：起报时最近有效调查均值
2. past_slope_per_year：仅用过去、且最近已知处治之后调查的中心化线性趋势
3. observation_age_days：起报相对最近观测的年龄
4. past_maintenance_count：起报前已知已发生事件数

趋势至少需要两个独立调查日；近期已知处治之后没有观测时，预测返回
`insufficient_data`。过去趋势从最近观测外推到真正预测日，包含观测年龄，
不只加起报后的 12 月长度。预测序列按最新观测来源类别隔离；模拟过去值不
进入真实来源轨迹。跨真实/模拟 origin-target 不产生样本；混合来源类别的
训练或评估 cohort 拒绝，模型与评估来源类别不一致也拒绝；推理返回
`insufficient_data` 并注明 `source_kind_mismatch`。

## 处治与未知历史

无处治劣化模型排除 `(origin_time, target_observed_at]` 内有已知 performed
事件的窗口；`sample_report.intervened` 保留目标及事件 ID 供审计。未确认
的未来计划不是已发生事件。模拟处治与真实测量严格隔离；无 source_id 的
正式 performed 记录明确标为 unattributed_formal，仍作为真实已发生证据。
来源没有明确完整覆盖声明时为 `unknown`，
发现若干事件不能推出其他年份未养护。MAE/RMSE 将 unknown 与
known_complete 分开；当前真实材料全部是 unknown，没有 verified-untreated
效果证明。事件日期精度沿用 T2 来源限制，同日事件与观测的先后仍依源日期约定。

## 冻结切分、训练与选择

默认 CLI 在任何拟合或模型选择之前固定：

- 训练截止：2000-01-01T00:00:00+00:00
- 验证截止：2014-06-30T00:00:00+00:00
- 测试截止：2022-01-01T00:00:00+00:00
- seed：20261014；过程确定性，不使用随机逐行切分

训练要求 origin 和真实 target 日期都不晚于训练截止。验证要求 origin
在训练截止之后、真实 target 不晚于验证截止；测试 origin 在验证截止之后，
真实 target 不晚于测试截止。跨界窗口清除，分区保存样本 ID。原始实测历史
在每个 origin 重新施加截止，不读取未来天气、交通或维修后测量作特征。
拟合带显式截止的未清除样本会拒绝；推理及独立 evaluate_model 也拒绝模型
训练截止晚于 origin 的输入。

整资产留出使用明确 holdout_assets；未指定且至少两资产时固定字典序最后
资产。该资产不进入训练、验证或已知路段前向评价，测试只评其测试时期的
真实窗口。一资产时单独返回 `insufficient_data`，不借用 repeat runs 或随机行
伪造新路段泛化。每种评价均要求非空训练、验证、测试分区。

Persistence 保留最近值。过去趋势不拟合跨未来或处治的轨迹。候选为固定
alpha=1 的小型 ridge，至少需要 3 个真实训练标签；插补均值、均值/标准差
全部只在训练分区拟合。没有在验证或测试拟合预处理，没有长期训练或安装依赖。
有限但数值不可用的训练矩阵返回 `insufficient_data`。预测值下限为 0 m/km。

只按完整同一验证 cohort 的 MAE、再 RMSE 选择；严格优于当前基线才提升，
平局保留 persistence。测试只在选择后计算，绝不为测试分数重新选择模型。
没有校准流程，不显示 95% 可信区间。`complete` 仅表示该评价执行完整。

## 已提交真实 SDR40 小样本结果

命令：

    PYTHONDONTWRITEBYTECODE=1 python tools/evaluate_prediction.py --manifest docs/infra/source-manifest.json --output docs/infra/evidence/t4-real-evaluation.json

工具先验证 manifest 的全部 32 个 committed_evidence 文件字节数和 SHA-256，
再调用 T2 显式映射导入一个临时数据库，评价后检查业务状态哈希未变化。
没有业务库路径参数，没有外传数据。导入时间以 manifest 检索日作确定性
复现锚点，绝不冒充历史入库时间。可覆盖 cutoffs；文案和指标使用实际分区计数。

- 1 个真实路段 AZ 4/1024；120 次 repeat runs；24 个纵向调查日
- 480 个原始测量/空值；390 个项目 QC 有效值；90 个缺值
- 9 个实际 9～15 月配对，与独立参考逐项对照
- 3 个已知处治窗口剔除；1999-04-01 mill/overlay 窗口包含其中
- 剩余 6 个窗口全部 unknown 养护覆盖；固定 3 训练 / 2 验证 / 1 测试
- 训练 origins：1995-05-04、1996-05-01、1998-04-14
- 验证 origins：2011-12-04、2012-12-06；测试 origin：2014-11-05
- 新路段留出：`insufficient_data`

验证 MAE/RMSE（m/km）：persistence 0.0070999920 / 0.0071175755；
past_trend 0.0179284046 / 0.0179680144；ridge 0.3139518485 / 0.3139523569。
验证选 persistence。

测试 MAE/RMSE（仅 1 窗口，m/km）：persistence 0.0501999855 / 0.0501999855；
past_trend 0.0274428554 / 0.0274428554；ridge 0.2699399046 / 0.2699399046。
尽管 past_trend 测试误差较低，仍保留验证选出的 persistence。
完整预测明细、actual_horizon_days、失败范围、来源、切分与模型见 JSON 证据。

这些是极小样本的说明性误差，不是预测有效性或泛化验证。当前 SDR40 数据的
观测日期与 LOAD_DATE、当前发布版本不能证明历史时点已获得相同资料。
SDR 门户 September2026 与引用文本 August2026 的原差异完整保留。

## T5 持久化交接

ForecastResult 新字段均默认，保留原构造兼容：asset_id、input_ids、
model_metadata、input_snapshot。全部可通过 canonical_json 完整 round-trip。
model_metadata 包含训练截止、最大 origin/label 日期、固定特征、训练数据哈希、
模型哈希/版本、split_id、split_definition、训练样本/资产 ID、真实 source_counts、
训练内 transform/系数。来自评价的 selected_model 另含验证选择依据、验证分数
和全部分区样本 ID。input_snapshot 含起报特征、来源/输入 ID、过去事件及未知历史。

T5 必须持久化整个序列化结果及这些证据，不得只保存数值数组而丢失 metadata。
当前 T4 没有 schema 改动，也没有正式保存动作；不要把计算快照误称业务落库。

## 验证与尚未验证

预测测试 35/35、全部 infra 测试 163/163。严格 RED→GREEN 的初始、边界及
五项审查复现日志在 evidence/t4-*。最终 aligned 全量回归 228 条：216 通过、旧环境 11 个
no-DISPLAY 错误、1 个原始跳过，exit 1，不能称全套 green。GUI、Windows 打包、实际
模型 API 和新资产真实泛化不在这次完成范围；未新增测试跳过。
