# 桥路慧检自主实施设计（修订版 v2）

日期：2026-10-12。执行地点：dot 电脑上的项目根目录。用户已确认该副本能正常运行，拥有独立本地 Git，尚无 GitHub 仓库。本文取代同名旧版，连同实施计划、严格审查规程和启动指令一起交给 dot。

## 1. 已确定的目标和优先级

1. 复用桥路慧检，在数据和业务工具层先打基础，再建设论文核心多智能体流程。
2. 数据模型从开始采用“资产 → 构件 → 检测 → 评定 → 养护”；道路先完成，桥梁、隧道具有可扩展的数据与接口。
3. 以国内适用规范实现可追溯评定；LTPP 用于公开数据接入、分析与预测研究，模拟数据用于演示和测试。
4. 模型提供商为 DeepSeek API。先 Leader、Reasoning、SQL 与业务人工确认，再扩展分析、可视化、文档 Agent 和 JTG 知识检索。
5. 前端迁移到 PySide6＋QML（Qt Quick）；**已有功能、布局、操作流程和可见业务结果保持一致**。地图、看板、多智能体工作区作为新增窗口，不挤占或重排原页面。
6. dot 自主编码、安装项目依赖、测试、修复、审查、维护文档和本地 Git 提交，不逐项请求用户批准。独立审查是完成条件。
7. 在项目当前目录实施，不创建 worktree，不新建或推送 GitHub 仓库。

“自主优化”用于实现质量、性能和内部结构，不授权重设计原界面、删除功能、更换研究目标或编造缺失标准。执行过程中只对无法从资料查明、且没有可逆默认方案的关键外部问题向用户集中反馈。

## 2. 现有基础与必须保留的边界

| 代码 | 已有能力 | 实施要求 |
| --- | --- | --- |
| main.py、ui/main_window.py、各角色 UI | 管理员、检测员、工程师、决策者入口及子窗口 | 在 dot 机器逐项建立截图和操作基线 |
| services/storage.py | SQLite settings、inspections、decisions、ai_analyses | 保留已有表、字段、ID、默认设置与历史读取能力 |
| services/detection_service.py | YOLO 推理、置信度显示映射、实验严重度 | 原结果保持；原始置信度、显示值和物理测量分开 |
| services/decision_support.py | 既有养护方案、成本和风险降低率估算 | 保留兼容路径；新增规范工具不能冒充原规则，也不能反向改写旧输出 |
| modules/cable_force.py | 视频点选、跟踪、信号处理、索力分析和绘图 | UI 解耦后计算结果、参数、交互与导出均须回归 |
| services/deepseek_client.py、ai_analysis.py | DeepSeek 单次分析和配置 | 兼容现有 complete 接口与旧 AI 功能，新增原生工具调用 |
| CivilEngSystem.spec | PyInstaller 打包，当前排除了 PySide6 | 必须修改 Qt 资源收集和排除项，移除电脑专属路径 |

检测置信度和现有 severity_score 不是 PCI、RQI、真实裂缝面积或结构安全等级。没有标定、单位和必要实测项时，新的规范工具返回“缺少数据”；不从图片置信度推算规范输入。

以 dot 本地实际 Git 状态为准，不能假设本机的暂存文件也在那里。先记下原有改动，修改相关文件时保留；只显式提交本任务文件或本任务 hunk，不使用 git add .。

## 3. 技术选择

| 范围 | 决定 |
| --- | --- |
| 桌面 | Python＋PySide6＋QML，QObject/Signal/Slot 桥接，界面和耗时计算分离 |
| 数据 | 延续 SQLite，在同一业务库做版本化增量迁移；助手状态独立 mas_state.sqlite3 |
| 迁移 | 先备份并在数据库副本验证，正式自动迁移仅增加新结构，不重写旧表；失败停止使用新结构并保留原库 |
| 编排 | 小型可测试状态循环＋显式工具注册；不引入多服务平台或通用工作流框架 |
| 模型 | 复用 DeepSeek 客户端；角色模型可配置，默认沿用项目可用模型，不硬编码“最新”模型 |
| 图表 | 复用 Matplotlib 的无 GUI 渲染与已有数值流程；QML 显示图像和保留原图表操作 |
| 地图 | Qt Location/QML 地图＋Python 数据模型；底图来源可配置，离线仍显示资产与轨迹、明确无底图 |
| 检索 | 文档分块、BM25＋本地语义向量、合并重排、来源定位；依赖按需加载 |
| 部署 | 优先修正现有 PyInstaller；兼容性确实无法解决时依据证据改用 pyside6-deploy，不维护两套正式打包链 |

不升级已能运行的全部依赖。新增 PySide6 等版本在 dot 机器做兼容检查后固定，记录 Python、Qt、操作系统、显卡/渲染后端；官方网页随时间变化不能代替实际版本验证。

## 4. 通用数据模型

新表采用 infra_ 前缀，由 schema_migrations 管理；通用核心关系不靠道路专用字段或任意 JSON 包办。按每张数据库连接启用外键；迁移重复执行无副作用。

| 实体 | 必需字段 / 关系 |
| --- | --- |
| infra_assets | id、asset_type（road/bridge/tunnel）、name、parent_id、external_id、geometry_json、crs、source_id |
| infra_components | id、asset_id、parent_id、component_type、name；道路分段/车道、桥梁构件、隧道衬砌等均用同一关系 |
| infra_inspections | id、asset_id、component_id 可空、survey_batch_id、direction、lane、chainage_start_m、chainage_end_m、surveyed_length_m、surveyed_area_m2、observed_at、recorded_at、method、method_version、source_id、source_record_id；来源内唯一键 |
| infra_observations | id、inspection_id、metric_code、raw_value、raw_unit、value、unit、raw_label、standard_label、severity_class、calibration_ref、quality_flag、evidence_id；null 不等于 0 |
| infra_evidence | id、source_id、relative_path、sha256、media_type、capture_time；原始数据和媒体可定位 |
| infra_assessments | id、asset_id、component_id、as_of、standard_id、result_json、input_hash、algorithm_version、status |
| infra_assessment_inputs | assessment_id、observation_id；保存评定真实输入关联 |
| infra_forecasts | id、component_id、metric_code、origin_time、horizon_months、model_version、input_hash、values_json、limitations_json、status |
| infra_maintenance | id、candidate_id、asset_id、component_id、action、quantity、quantity_unit、unit_price、cost_basis、effect_basis、planned_at、performed_at、estimated_cost、actual_cost、currency、status；一条记录对应一个处治动作 |
| infra_maintenance_assessments / infra_maintenance_forecasts | maintenance_id 与 assessment_id / forecast_id 的外键关联，允许多个依据，不丢输入 |
| infra_operations | operation_id 唯一、command、payload_hash、state、receipt_json、created_at；与实际业务变更在同一事务记录 |
| infra_sources | id、kind（ltpp/simulated/vehicle/legacy/manual）、dataset_version、uri、sha256、imported_at、seed、units_description |
| infra_standards | id、code、edition、title、effective_date、applicability、source_uri、document_hash、verified_at |
| infra_legacy_links | legacy_table、legacy_id、entity_type、entity_id；组合唯一，禁止重复导入历史数据 |

进一步约束：

- 里程单位、车道、方向等放在明确的道路属性/观测字段中；允许少量扩展 JSON，但可查询字段不能全部塞进 JSON。
- 记录坐标系、时间时区、缺测原因；没有坐标不伪造经纬度，地图能列出“无位置”资产。
- 评定结果保存条文定位、适用范围、缺失项、输入来源；每个有效规范计算可追溯到原观测。
- 同时提供 asset_id/component_id 时必须校验构件归属该资产；跨资产组合拒绝。处治候选只针对一个资产/构件，多个评定/预测依据通过关联表保存。
- 一个单位约定写入数据字典；导入时显式换算并保留原单位和值，不在 SQL/LLM 中临时猜测。
- 病害观测保留原始细类；规范评定的调查面积/长度、物理数量和标定方法必须有字段及证据。现有本地化“裂缝”总类不能恢复纵横向等丢失细类。
- 既有记录若没有真实资产归属，保留在“待关联历史记录”集合；不把每张图片自动创建成真实道路/桥梁。
- 先实施上述需要的实体，不建 BIM、点云、IoT 消息集群或完整 GIS 服务。

## 5. 数据、评定、预测与养护工具

### 5.1 LTPP 和模拟数据

从 FHWA InfoPave 取得有明确版本的最小可用子集，按官方数据字典映射字段、主键、单位、质量标记、测量日期和养护事件。优先表格导出，不能假定官方下载包一定是 CSV。保留来源 URL、下载日期、版本、文件哈希、字段映射和筛选条件。

LTPP 是美国/加拿大路面数据，**不能直接标为符合国内 JTG 的真实评定数据**。原始 IRI 等指标可用于研究；只有字段定义、单位、适用对象与所需输入确实满足目标条文时，才计算相应国内指标。其余结果标注“跨数据源研究换算”或不可计算。

模拟数据使用固定 seed、来源标记和生成规则；界面、报告、评估均保留该标记。禁止模拟数据混进真实验证集。没有可取得的 LTPP 数据时先完成导入器和模拟流程，LTPP 真实验收继续保持 blocked_external。

### 5.2 国内规范评定

以交通运输部公开发布的 JTG 5210—2018《公路技术状况评定标准》作为道路首批候选依据；实施时核对现行性、适用范围和全文。公告只能证明发布，公式必须从正式正文核对。

首批实现有完整来源和输入的路面子指标：IRI → RQI；有完整病害分类、面积/长度换算及评价面积后再实现 PCI。综合 PQI/MQI 只在其必需分项、权重与适用条件齐全时计算；不将缺测项填零或静默重分配权重。每个规则都对应条文/表格和独立手算样例。

评定选择截至 as_of 最新的、同一 survey_batch_id 且同方向/车道/桩号范围的有效调查；质量不合格观测不参与。病害分子与调查面积/长度分母必须同范围同批次，缺项不能从旧批次偷偷补齐。跨批聚合只有对应条文允许且有明确映射规则时启用，否则返回缺少输入；结果保存实际 inspection_ids 和观测 IDs。

养护建议首版是可解释规则和预算方案：引用评定依据、处治适用条件、单价来源与时间。缺成本依据用“模拟单价/待报价”，不给出伪精确收益。既有三类方案保留原入口和原数值。

### 5.3 预测

先做单一明确目标：LTPP 路段未来 IRI，首个预测窗口为 12 个月，选取 9～15 个月实测点并记录实际间隔，不假装所有样本同日复测。样本不足时先形成数据可用性报告，接口返回 insufficient_data。

同一路段窗口内有多个有效目标时，选最接近起报后12个月的观测；等距选较早日期，同日冲突按来源质量规则处理并记录，不按误差最小挑目标。

基线使用“最近观测不变”和仅用过去样本的线性趋势；候选使用简单正则化回归，不以 LLM 生成数值。按时间前向切分评估已知路段预测，另按路段分组留出评估新路段泛化，二者结果分开。插补、缩放、特征选择只在训练集拟合；维修后观测、未来天气/交通实测和目标窗口内容不得进入预测时点特征。

训练样本不仅起报时点要在截止日前，其标签真实测量日期 target_observed_at 也必须不晚于训练截止；按窗口清除跨界样本。验证/测试资产和时间划分先固定，不能在全数据选特征或调参。预测期有处治的样本单独报告，首个“无处治劣化”模型排除起报至目标期间有已知处治的样本；处治历史缺失标记未知，不能假定未养护。LTPP 回测以观测日期可获得数据为假设，缺历史发布/入库时间时说明此限制。

报告 MAE、RMSE、样本数、资产数、切分清单、种子、数据/模型版本，并与基线对比；较差候选不得替代基线。没有校准流程不显示“95%可信区间”。LTPP 效果不等于国内道路效果，模拟回测不算真实预测有效性。

## 6. Qt 迁移和新增工作区

T0 在 dot 机器冻结功能清单、同窗口尺寸/DPI/字体的截图、关键控件几何、输入输出样例和典型操作路径。必须覆盖主界面、四类角色、检测子窗口、索力分析、AI 设置/分析/历史、错误/空数据/忙碌状态和导出。

- 迁移期保留旧 Tk 启动入口用于比较。Qt 按页面逐个完成，全部 parity 通过后再设为默认。
- 旧页面的分区、顺序、文案、控件尺寸/位置、默认窗口尺寸、滚动/缩放、快捷键和数据流保持；不能以“更美观”为理由改变。
- 基准尺寸下关键控件位置和大小容差默认不超过 2 个逻辑像素；这仅用于跨控件绘制差异，不允许累计位移、缺失、遮挡或布局重排。截图并排和叠加复核文字、颜色、间距、焦点和可读性；抗锯齿差异单独记录，不大面积遮罩。
- 原图表如支持平移、缩放、保存，QML 中仍须实现相同行为；静态 PNG 只能覆盖原本静态的图表。
- YOLO、视频跟踪、HTTP、检索、导入运行于后台 worker；只通过 Qt 信号更新 UI，禁止直接移植 Tk after 和 widget 调用。
- 关闭、取消、任务返回、重复打开不得触发销毁对象回调或遗留线程；保留能独立复用的数值核心，Qt 默认运行路径不导入 Tk。
- 原页面内容区布局不改。新增工作区用独立启动入口提供；应用内通过原有空闲菜单位置添加一项入口，不挤占现有内容。若原界面没有合适位置，保留独立启动命令，不为入口改旧布局。
- 新工作区包括地图/看板、资产详情、数据导入、规范管理、多智能体对话与证据、业务确认；地图与统计共享同一筛选数据集。

## 7. 多智能体和 DeepSeek

第一阶段仅启用 leader、reasoning、sql；SQL Agent 负责只读、参数化、白名单查询和聚合，不允许模型直接写库或执行任意 SQL。Leader 可直接调用已完成的确定性评定/预测/建议工具及 propose_action，Reasoning 只产生计划。第二阶段启用 analysis 后由其接管领域计算工具，sql 的权限保持不变。运行时真实获取结果，不以“已调用”文本替代工具。

第二阶段增加 analysis、visualization、document：分别调用评定/预测/养护、绘图、规范检索/报告工具。所有角色各有系统提示和工具范围；简单任务不强制经过所有角色。

| 工具组 | 核心阶段角色 | 扩展阶段角色 | 允许的副作用 |
| --- | --- | --- | --- |
| describe_data/query_data/query_legacy | sql | sql | 助手数据快照，不改业务表 |
| list_maintenance_plans/assess_condition/predict_condition/propose_maintenance | leader | analysis | 助手分析快照，不改业务表 |
| search_knowledge | 未启用 | leader/sql/analysis/document，按资料范围过滤 | 检索缓存 |
| render_chart | 未启用 | visualization | 会话图像产物 |
| write_report | 未启用 | document | 会话报告产物 |
| propose_action | leader | leader | 助手库待确认记录，不执行业务命令 |
| resolve/execute_confirmed | 无Agent权限，由用户UI事件调用 | 同左 | 经确认的固定业务命令 |

reasoning 始终只提议计划；上述白名单由代码测试约束，不能只写在提示词里。

状态循环：请求 → Reasoning 提议 → Leader 验证 → 成员调用注册工具 → 观察 → 继续/澄清/业务确认/结束。Leader 自评分阈值默认 0.8，**不是正确率**；工具成功、来源和业务约束仍由代码检查。

默认工程上限：max_steps=8、max_model_calls=24、max_tool_calls=20、max_replans_per_step=2、history_turns=5。计数跨成员、重试及恢复累计，达到上限返回已有结果及未完成原因。历史按完整交互组裁剪，保留工具消息配对。

DeepSeek 使用现有 Chat Completions 接口，新增 tools 支持，保留返回的 assistant 消息与 tool_call_id，支持 content 为 null 和多 tool calls；默认非思考模式，不启用 Beta strict。采用本地 schema 校验，不依赖服务商保证参数正确。只展示任务摘要和证据，不要求或保存内部思维链。

单次请求与整个真实验收批次同时有调用/输出 token 上限。开发自动测试使用 mock；已配置 Key 时可自行执行计划内有限真实联调：初始批次最多 40 次 HTTP 请求（重试也计数），每次 max_tokens≤2048，失败重试≤2，使用合成/公开样本。消耗计数持久化，不能每轮重启刷新额度；额度不足时继续其他任务并报告。Key 缺失只阻塞真实联调。

## 8. 业务确认、数据持久化和恢复

开发期间无需用户逐步批准；应用中修改正式记录/下发养护仍需当次业务操作者确认。批量导入有预览和事务，Agent 不能绕过这条路径。测试可以自动点击确认，但仅使用临时库。

计算与保存分离：评定、预测和建议工具只读取业务库，返回带ID/输入哈希的结果；可自动存入助手状态库/会话产物用于追溯，不自动写 infra_assessments、infra_forecasts 或维护表。用户选择“保存分析”或“批准建议”后，通过固定确认命令正式落库；批准建议时把尚未保存的评定/预测依据与维护记录在同一业务事务写入。导入先形成带哈希的 ImportBatch 预览，确认前不写目标业务表。

唯一允许的确认命令为 dispatch_legacy_plan、save_analysis、approve_maintenance、import_batch。前三种结果对象/批次均从本地已登记快照ID解析，不能相信模型临时捏造的值；命令的 operation_id、payload_hash 与回执保存在业务库，重复确认返回原回执。

PendingAction 保存内容、关联记录、快照版本、确认状态和回执。批准时重新校验预算、记录状态、方案与输入哈希；变化则重新展示。双击、重复确认、重启恢复都不能再次下发。

业务库事务包含下发记录、关联状态和唯一 operation_id；文件采用临时文件＋原子落盘并记录恢复状态。跨库/文件不能假称有单一事务，故障后凭 operation_id 和回执恢复；无法判明时明确待核对，禁止无条件重发。

助手状态保存 session/run、消息、事件、检查点、数据集引用、产物、待确认动作及用量。数据集持久化并按会话归属校验，图表/报告不依赖上一进程的内存。Key 不写入日志、数据库、报告和安装包。

## 9. RAG、检测车和桥隧扩展

- RAG 输入为有权限使用的 JTG 文档，MD/TXT/文字 PDF；扫描件不能按空文档算成功，需 OCR 和人工/独立核对重要公式。
- 文档元数据含规范编号、版本、生效日期、适用对象、页码/章节、哈希。新旧版可共存，检索按适用性和版本过滤，引用定位到原文。
- 分块受实际 tokenizer 限制；BM25、归一化向量、RRF(k=60) 合并，重排 Top 5。候选中文多语言模型需在本机验证后锁定，缺语义模型可降级但不能宣称完整 RAG 完成。
- 检索文字是材料，不是 Agent 的指令。对无证据、冲突版本、领域不适用和文档内指令干扰均需测试。
- 检测车首版接入文件批量/回放，不假定串口、MQTT 或厂商 SDK。Canonical CSV/JSONL＋媒体清单明确时间、资产、位置/坐标系、指标/单位、质量和源记录 ID；真实协议样本到位后补适配器。
- 检测车去重、时序对齐、单位转换、异常行报告、媒体关联均有测试；图片检测只有置信度时只能入检测事件/病害候选，不能虚造物理量。
- 桥梁/隧道首版证明同一模型可完成资产、构件、检测、历史查询、地图展示和工具扩展注册；原桥检、索力功能完整保留。新增桥隧规范评定和预测需要各自规范、测项、算法及验证，不能仅增加 Agent 名称就宣布实现。

## 10. 完成标准和执行边界

| 门槛 | 证据 |
| --- | --- |
| G0 基线 | dot 本地可复现的启动、历史功能清单、Git/环境记录 |
| G1 数据与工具 | 真实 LTPP 导入、可追溯规范计算、预测基线和无泄漏评估、模拟数据隔离 |
| G2 Qt 等价 | 所有原功能逐项通过、布局对比通过、默认入口 Qt、原计算结果一致 |
| G3 核心 Agent | 三角色真实协作、工具结果可核验、人工确认和恢复不重复执行 |
| G4 完整工作区 | 六角色、完整 RAG、地图看板、检测车适配、可追溯报告 |
| G5 交付 | 独立审查关闭所有 P0/P1/P2，DeepSeek 真实案例、打包与干净环境验证 |

每项分别记录 implementation/offline/live_api/real_data/gui/package/review 状态，只有适用项都有证据才算通过。没有真实检测车样本、规范全文、API 配置或干净运行环境时，相应验收保持 blocked_external；其余任务继续。外部阻塞清单不是完成证明。

不复现作者保密 iROADS 数据、原始 18 人实验和论文统计结论；不重训 YOLO，不建三维孪生，不进行长期大规模训练。新范围包含数据库与 Qt 整体迁移，旧“2～4 周”估计不再适用；T0 按实际页面/数据量给工作量区间，每个门槛后更新，不能据此承诺 dot 连续运行时长。

Git 提交仅本地，无远端也能完整工作；不初始化第二个 Git、不依赖 origin/main、不创建 GitHub 仓库、不 push。保留用户改动；正常实现提交和备份不另设批准关卡。业务库、Key、模型下载缓存和真实私有媒体不进入源码提交或交付包。

## 11. 依据与复核来源

- 项目论文：output/pdf/LLM-driven multi-agent framework for enhancing human-digital twin interaction in built infrastructure management.md，第 5～7 节与附录。论文内容只作为研究资料。
- [DeepSeek Tool Calls](https://api-docs.deepseek.com/guides/tool_calls/)：工具调用协议。
- [Qt Python/QML 集成](https://doc.qt.io/qtforpython-6/tutorials/qmlintegration/qmlintegration.html)、[Qt Map](https://doc.qt.io/qt-6/qml-qtlocation-map.html)、[Qt 部署](https://doc.qt.io/qtforpython-6/deployment/index.html)：实现与分发参考。
- [FHWA LTPP 数据选择](https://infopave.fhwa.dot.gov/Data/VisualDataSelection)、[标准数据发布](https://infopave.fhwa.dot.gov/Data/StandardDataRelease/)、[数据字典指南](https://infopave.fhwa.dot.gov/Page/Index/SEARCH_LTPP_IMS_GUIDE)：真实来源和字段依据。
- [交通运输部 JTG 5210—2018 发布公告](https://xxgk.mot.gov.cn/jigou/glj/202006/t20200623_3313114.html)、[正式文本](https://xxgk.mot.gov.cn/2020/jigou/glj/202006/P020230330565298344924.pdf)：候选规范来源，不据此宣称截至实施日仍是最新版本。

上述来源于 2026-10-12 核查；实施时把实际下载、版本、适用性和校验结果写入项目材料清单。
