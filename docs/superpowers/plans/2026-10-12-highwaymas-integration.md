# 桥路慧检自主实施计划（v2）

> **For agentic workers:** REQUIRED SUB-SKILL: 使用 superpowers:subagent-driven-development；普通小改动可由主执行者完成，模块级审查必须独立。无子代理能力时可用 executing-plans 推进实现，但独立审查保持待完成。按任务勾选，不逐阶段等待用户批准。

**Goal:** 在 dot 的现有可运行项目中完成通用基础设施数据/工具、DeepSeek 多智能体和保持旧功能布局的 PySide6＋QML 迁移。

**Architecture:** 先完善 SQLite 通用资产关系与确定性领域工具，再搭三角色协作、人工确认以及六角色扩展。旧业务计算保持兼容，新 Qt 前端通过轻量 QObject controller 复用服务；地图与助手使用独立工作区。

**Tech Stack:** Python、SQLite、PySide6/Qt Quick/QML、现有 YOLO/OpenCV/NumPy/SciPy/Matplotlib、DeepSeek Chat Completions、本地中文混合检索、unittest、现有 PyInstaller。

**Spec:** [完整设计](../specs/2026-10-12-highwaymas-integration-design.md)。
**Review:** [严格审查与恢复规程](2026-10-12-highwaymas-review-protocol.md)。
**Start:** [给 dot 的启动指令](2026-10-12-highwaymas-dot-start.md)。

## Global Constraints

- 执行根目录由 dot 当前项目确定；代码已能运行、有独立本地 Git、无 GitHub；不重克隆、不 git init、不建 worktree、不依赖远端。
- 用户已授权本计划内自主修改、安装必要依赖、运行测试、修复和本地提交；无需每步批准。原布局、功能和计算行为冻结，新能力另开工作区。
- 保留 dot 机器上的用户改动；旧表/ID/历史记录兼容。新数据库结构先备份、在副本验证、再做版本化增量迁移。
- DeepSeek 是模型提供商；旧单次分析继续可用。常规测试 mock；已配置 Key 可执行累计最多 40 次 HTTP 请求的首批真实联调，每次 max_tokens≤2048，重试≤2且计数，不按会话重置。
- 原置信度/风险分不转名为规范指标。LTPP、模拟、检测车、旧系统来源分离；禁止未来数据泄漏、虚构标准、伪造 API/GUI/打包通过。
- 业务人工确认是产品功能，开发自主权不替代正式数据更新/下发确认。临时数据库里的测试确认可以自动完成。
- 依赖和模型按任务需要准备，不启动时暗中下载；小型公开数据和本地检索模型可在计划范围自行取得，记录版本和哈希。
- 所有适用验收状态有证据且独立审查 P0/P1/P2 清零才完成；外部阻塞项保持未通过并继续独立工作。
- 不重训 YOLO、不开展长期大规模训练、不建三维孪生或新常驻服务、不创建 GitHub 仓库、不 push/发布。

## Review Focus

1. 旧页面全流程一致，包括后台写库差异、缩放、拖放、视频点选、AI 历史和打包启动；T0/T7/T8/T9/T18 验证。
2. 规范输入不齐、单位不同或旧置信度伪装成物理量时，应拒绝无依据结果；T2/T3/T5 验证。
3. 同一路段跨年、养护前后及训练集外样本，预测只使用起报时可得数据；T4 验证。
4. 批准后崩溃、文件失败、双击和快照变化，业务不能重复下发或部分假成功；T5/T12 验证。
5. 工具结果截断、语义模型缺失、Qt 窗口关闭、API 失败及无底图场景，输出如实降级且可恢复；T6/T10/T11/T13/T15/T17 验证。

## 执行方式与任务依赖

顺序主线：T0 → T1 → T2 → T3 → T4 → T5 → T10 → T11 → T12 → T13 → T14。
Qt 支线：T0 → T6 → T7/T8 → T9。T7 的决策业务等待 T5。
集成：T9＋T14 → T15；T1/T2/T3/T15 → T16；全部实现 → T17 → T18。

默认主执行者＋最多 2 个并行子代理（总计 3 个活跃），复杂独立审查临时可用第 4 个。只有无共享文件且依赖已满足的工作并行；例如领域数据工作与 Qt 适配可并行。接口/依赖/数据库迁移由主执行者合并，不能两个代理同时改。

每个实现任务遵循同一短周期：先写能暴露需求的失败测试 → 运行确认失败原因正确 → 最小实现 → 运行本任务及受影响回归 → 独立模块审查 → 修复和复查 → 显式选择文件本地提交 → 更新进度并继续。T0 的文档/基线工作不用为写文档造单测。不要删除断言或提高容差来“修绿”。

每次审查提供设计要求、基准提交、结束提交/未提交 diff、文件清单、测试和截图/数据证据，不要求审查者相信实现者自述。

## 项目命令和工件约定

在项目根目录执行；dot 选择已经能正常启动本项目的解释器：

~~~powershell
$dotPython = (Get-Command python).Source
& $dotPython -c "import sys; print(sys.executable)"
git rev-parse --show-toplevel
git status --short
git diff --stat
git diff --cached --stat
~~~

如果上述 python 不是已验证环境，改为 dot 本机真实解释器路径并记录；不能复制其他电脑的 conda 路径。所有后续命令中的 $dotPython 均使用这个值。

新增源码目录：
- services/infra/：contracts、schema、repository、imports、standards、assessment、prediction、maintenance、vehicle。
- services/mas/：contracts、model_client、session_store、tool_registry、business_tools、approval、prompts、orchestrator、knowledge、artifacts。
- ui_qt/：app、controllers、models、workers、image_provider、qml/。
- tools/：数据准备、模型准备、评估、Qt 基线采集工具；无需创建通用 CLI 框架。

进度记录 docs/superpowers/plans/2026-10-12-highwaymas-progress.md。
规范与数据映射 docs/infra/data-dictionary.md、docs/infra/source-manifest.json、docs/infra/standard-rules.md。
基线和审查证据放 artifacts/verification/，大媒体/业务库/API 秘密不得进 Git。
阶段通过用 baseline_commit/head_commit 定位，不依赖 origin/main；无远端正常提交即可。

## T0 建立 dot 本地基线与执行记录

**Files:** 新建进度文档、docs/qt-parity.md、docs/infra/source-manifest.json、docs/implementation-baseline.md；必要时为产物更新 .gitignore。

**Interfaces:** qt-parity.md 每行包含 case_id、原窗口/入口、前置数据、动作、期望输出/副作用、截图、Qt 对应入口、结果、审查人。

- [ ] 检查本机 Git 分支/历史/已有修改、可用解释器、依赖、权重和原始数据。已有可运行事实作为起点，不重装整套环境。
- [ ] 完整阅读设计、原代码、论文第 5～7 节及现有测试；检查论文 MD 和图片是否随计划包转移。
- [ ] 用临时数据库或数据库副本运行原单测与一次真实 GUI 基线；记录失败/跳过，不偷偷当成新问题，也不照抄历史“62个测试”。
- [ ] 冻结主界面、管理员、检测、工程师、决策、道路、桥梁、索力、AI 设置/报告窗口，以及未接入隧道提示。拍摄默认/最小尺寸、125%/150% DPI（条件允许）、缩放/拖放/空数据/错误/忙碌状态。
- [ ] 在同一机器和固定数据上记录数值输出、数据库副作用、窗口复用/返回行为。保存无需秘密的可重复样例和操作脚本。
- [ ] 新建进度表与 Git 基线，记录真实工作量区间、外部材料缺口、各任务依赖；继续 T1/T6。

## T1 通用数据契约、仓库与可恢复迁移

**Files:** 创建 services/infra/__init__.py、contracts.py、schema.py、repository.py；修改 services/storage.py、app_config.py；测试 tests/test_infra_schema.py。

**Interfaces:** InfraRepository(db_path: Path)；migrate() -> MigrationReceipt；query(spec: QuerySpec) -> DatasetSnapshot；apply_import(batch: ImportBatch, *, operation_id: str, expected_hash: str) -> ImportReceipt。
类型放 contracts.py，全部 JSON 可序列化：
- QuerySpec：entity、filters、group_by、aggregates、order_by、limit。
- DatasetSnapshot：id、rows、total_count、returned_count、filters、source_counts、as_of、content_hash。
- ImportReceipt：source_id、inserted、updated、skipped、rejected、errors、operation_id。
- AssessmentResult：id、status、metrics、missing_inputs、standard_id、clauses、input_ids、input_hash。
- ForecastResult：id、status、metric、origin_time、horizon_months、values、model_version、input_hash、limitations。
- MaintenanceCandidate：id、asset_id、component_id、assessment_ids、forecast_ids、input_hash、cost_catalog_version、actions、cost、currency、cost_basis、effect_basis、assumptions；每个action含quantity、quantity_unit、unit_price。
- MigrationReceipt：from_version、to_version、backup_path、changed；ImportBatch：source（来源元数据）、entities（实体名到记录列表）、errors（原始行号与原因）。

- [ ] 写 test_upgrade_preserves_legacy：已有四张旧表、记录 ID、设置和单次 AI 历史不变；test_migration_is_idempotent：执行两次新表计数不变。
- [ ] 写失败迁移回滚、恢复备份、外键错误、null/0 分离、来源唯一键、资产/构件跨类型与旧记录待关联测试；跨资产构件组合拒绝，多个评定与预测依据可完整反查。
- [ ] 按设计建 infra_ 新表，补充 infra_forecasts 保存 ForecastResult，关联维护记录的评定/预测输入；常用关系字段建必要索引。
- [ ] SQLite 在线备份采用连接 backup，不在 WAL 活跃时只拷贝主文件。副本通过后才对本地工作库增量迁移；所有写操作有事务边界。
- [ ] Run：& $dotPython -m unittest discover -s tests -p 'test_infra_schema.py' -v。再跑受影响 test_services.py。审查迁移和数据字典。

## T2 真实 LTPP 子集、历史桥接与模拟数据

**Files:** 创建 services/infra/imports.py、tools/prepare_infra_data.py、tests/test_infra_imports.py、tests/fixtures/infra/；更新 data-dictionary.md、source-manifest.json。

**Interfaces:** prepare_ltpp(path: Path, mapping: dict) -> ImportBatch；
prepare_legacy(storage: LocalStorage) -> ImportBatch；
generate_demo(seed: int, assets: int) -> ImportBatch。
CLI：tools/prepare_infra_data.py --source ltpp --input <path> --mapping <json>；--source demo --seed 20261012。
两个prepare及默认CLI只生成预览批次，不写业务库；ImportBatch增加id、content_hash、target_snapshot_hash。CLI显式--apply才调用T1 apply_import；开发样例入临时库可自主执行，应用正式导入统一走T12确认。

- [ ] 先核实 InfoPave 真实可下载格式和数据字典，选有纵向 IRI、路段标识、日期和养护事件的最小子集。记录版本/许可/哈希/筛选/缺失；需要账户时列缺口，不虚构下载。
- [ ] 写单位显式转换、重复导入 inserted=0、源主键冲突、无日期拒绝、null 保留、观测日期与导入日期不同、原始病害细类保留测试；prepare前后业务库不变。
- [ ] 实现映射表的 direct/converted/missing/incompatible 状态；每个 converted 项记录换算式和来源。旧记录保留原 ID 与来源，未关联资产留待关联。
- [ ] 模拟生成器固定 seed，至少含道路/桥梁/隧道、重复记录、缺测、异常单位；生成结果来源必须 simulated。
- [ ] Run：& $dotPython -m unittest discover -s tests -p 'test_infra_imports.py' -v。实际导入一个真实子集，独立抽查原文件到落库数值；真实与模拟证据分列。

## T3 国内规范登记与确定性评定

**Files:** 创建 services/infra/standards.py、assessment.py、tests/test_infra_assessment.py、tests/fixtures/infra/standard_cases.json；编写 docs/infra/standard-rules.md。

**Interfaces:** assess_condition(repo: InfraRepository, component_id: str, *, as_of: str, standard_id: str, metrics: list[str]) -> AssessmentResult。
status 统一为 complete/partial/insufficient_data/not_applicable，不能以空结果冒充 complete。

- [ ] 取得并核对正式 JTG 5210 文本、版本和适用性；逐条记录 RQI、PCI、所需分项/权重、单位、上下限、取整顺序及章节。公开全文无法核实则该规则阻塞，不凭网页摘要写公式。
- [ ] 先由独立审查者按原文建立手算样例与边界预期，再写 test_rqi_reference_cases、test_pci_reference_cases、test_missing_area_not_zero、test_wrong_unit_rejected、test_legacy_confidence_not_measurement。
- [ ] 先实现 IRI → RQI，再在病害细类、物理数量和调查面积完整时实现 PCI。缺项只给可算分项；PQI/MQI 不全时不输出完整综合分。
- [ ] 输入选择限定同批次/方向/车道/桩号范围与有效质量；写不同车道、面积、日期批次和不合格记录不混算的测试，禁止按每个指标各取最新值拼出完整评定。
- [ ] 返回包含条文、输入关联、hash 和算法版本的评定快照；计算本身不写正式业务表，T5/T12确认后保存，同输入/版本可重现，旧规范结果不被新版覆盖。
- [ ] Run：& $dotPython -m unittest discover -s tests -p 'test_infra_assessment.py' -v。领域审查逐项比较公式与手算，不能只测试值在 0～100。

## T4 有时间约束的预测基线与评估

**Files:** 创建 services/infra/prediction.py、tools/evaluate_prediction.py、tests/test_infra_prediction.py、docs/infra/prediction-evaluation.md。

**Interfaces:** build_samples(repo, *, metric: str, horizon_months: int=12) -> list[dict]；
fit_model(train_rows: list[dict], *, kind: str) -> dict；
predict_condition(repo, component_id: str, *, origin_time: str, horizon_months: int, model: dict) -> ForecastResult。
工具及模型元数据必须保存训练截止日期、特征、数据哈希与切分 ID。

- [ ] 写 test_future_observation_excluded、test_future_maintenance_excluded、test_target_after_training_cutoff_excluded、test_transform_fit_train_only、test_group_holdout_no_overlap、test_insufficient_history；固定样例断言预测时点之后的记录不进入特征，起报在训练期但标签测量晚于训练截止的样本必须排除。
- [ ] 仅使用实际 9～15 月后 IRI 作为 12 月窗口目标；多目标选距12个月最近者，等距取较早日期，记录origin_time/target_observed_at/actual_horizon；先 persistence、过去线性趋势，再简单正则化回归。不要给缺失未来值造标签。
- [ ] 对已知路段做前向时间切分，对新路段做独立分组留出；训练标签 target_observed_at≤训练截止，跨界预测窗口清除。验证/测试固定后再拟合预处理和调参，测试集不参与选模型。样本不足分别输出不足，不改成随机逐行切分。
- [ ] 无处治劣化模型排除起报至目标间存在已知处治的样本，未知养护历史保留标记并分开报告；加入 test_intervened_horizon_excluded。目标真实间隔仅用于标签/评估元数据，不作为预测时未知的特征。
- [ ] Run：& $dotPython -m unittest discover -s tests -p 'test_infra_prediction.py' -v；运行 tools/evaluate_prediction.py --manifest docs/infra/source-manifest.json。
- [ ] 输出真实数据 MAE/RMSE 和基线、样本/资产数及失败范围。候选不优于基线则保留基线，不修改测试集追分。独立审查切分和特征生成。

## T5 养护建议与共用事务服务

**Files:** 创建 services/infra/maintenance.py、services/decision_execution.py、tests/test_infra_maintenance.py、tests/test_decision_execution.py；最小修改 services/storage.py、ui/decision_ui.py。

**Interfaces:** propose_maintenance(assessments: list[AssessmentResult], *, forecasts: list[ForecastResult], budget: float, cost_catalog: dict) -> list[MaintenanceCandidate]；纯计算，不写正式表。
issue_plan(storage: LocalStorage, plan: dict, inspections: list[dict], output_dir: Path, *, operation_id: str, expected_hash: str) -> dict。
InfraRepository.save_analysis(assessments, forecasts, *, operation_id, expected_hash) -> dict；approve_maintenance(candidate, assessments, forecasts, *, operation_id, expected_hash) -> dict。
services/decision_execution.py 提供 execute_confirmed(command: str, payload: dict, *, operation_id: str, expected_hash: str, repo: InfraRepository, storage: LocalStorage, output_dir: Path) -> dict，用四分支明确分派，不建通用命令框架：

| command | payload与执行器 |
| --- | --- |
| dispatch_legacy_plan | 已解析plan/inspection快照 → issue_plan |
| save_analysis | 已解析assessment/forecast快照 → repo.save_analysis |
| approve_maintenance | candidate＋所引用评定/预测＋成本版本 → repo.approve_maintenance |
| import_batch | 预览ImportBatch＋内容hash → repo.apply_import |

各执行器在写事务内重读目标状态核对expected_hash，业务变更及infra_operations回执同事务提交；不同payload重复使用operation_id拒绝。维护批准同时保存尚未入库的分析依据与各处治动作/关联，不能丢失多个输入。旧GUI和助手共用issue_plan，保持原方案字段和导出。

- [ ] 先写旧 GUI 特征回归：方案数值、最近30天待处理范围、TXT/CSV 字段与关联状态；不改变 decision_support.py 原公式。
- [ ] 写费用=工程量×明确单价、缺单价标模拟/待报价、预算不足不减风险、无依据不声称实证收益。
- [ ] 写 test_duplicate_operation_one_decision、test_export_failure_no_approval、test_restart_recovers_receipt；分别注入文件生成前/后、事务前/后故障。对其余三命令同样测试重复ID、不同payload拒绝、过期快照拒绝和事务回滚。
- [ ] 最小抽取下发业务：唯一 operation_id、业务库内事务、临时文件落盘和可查询回执。不要假定文件系统与两个 SQLite 库共享事务。
- [ ] Run：& $dotPython -m unittest discover -s tests -p 'test_infra_maintenance.py' -v；再运行 test_decision_execution.py、test_dispatch_order.py 和决策相关回归。
- [ ] G1 审查：数据/规范/预测/建议分别有真实或阻塞状态；不因模拟链跑通标全部通过。

## T6 Qt 基础、任务生命周期与图像桥

**Files:** 创建 ui_qt/__init__.py、app.py、workers.py、image_provider.py、models.py、qml/Main.qml、qml/components/；创建 main_qt.py；测试 tests/test_qt_runtime.py。新增 requirements-qt.txt。

**Interfaces:** run_qt(context: AppContext) -> int；
TaskRunner.start(task_id: str, fn: Callable, payload: dict) -> None；cancel(task_id: str) -> None；
信号 succeeded(task_id, result)、failed(task_id, message)、progress(task_id, value)。
FigureImageProvider.publish(figure) -> str 返回 QML image URL，替换图片时递增版本防缓存旧图。

- [ ] 先锁定兼容 PySide6 版本，创建最小 QML 窗口；QGuiApplication＋QQmlApplicationEngine 加 QObject controller，禁止仅套 QWidget 或嵌入 Tk 冒充 QML。
- [ ] 写后台任务成功/失败、UI 输入快照、关闭后晚到结果忽略、取消后不启动后续、重开窗口不串结果测试。
- [ ] 移除 Qt 入口对 main.py 顶层 TkAgg 和 Tk UI 的依赖；从原 app_context 注入业务服务，不创建第二套服务事实来源。
- [ ] Matplotlib 用 Figure/Agg 向 QML 传图，保留交互需求列表；不要用静态图替代原本支持的操作。
- [ ] Run：& $dotPython -m unittest discover -s tests -p 'test_qt_runtime.py' -v；& $dotPython main_qt.py。无桌面环境仅能算逻辑验证。

## T7 迁移主页、管理员、检测员和决策页

**Files:** 创建 ui_qt/controllers/main.py、admin.py、inspector.py、decision.py；qml/MainWindow.qml、AdminWindow.qml、InspectorWindow.qml、DecisionWindow.qml；测试 tests/test_qt_workflows.py。

**Interfaces:** controller 持有同一 AppContext，通过 Property/Signal 暴露视图状态；输入在 UI 线程捕获，业务操作调用已有服务和 T5 issue_plan。

- [ ] 按 qt-parity.md 保留主2×2入口、管理员参数区/状态表、检测预览/日志、决策告警/方案/趋势/操作布局。
- [ ] 迁移 Ctrl+滚轮、Ctrl+/−/0、字体/间距缩放、拖放首个合法文件、中文空格路径、错误提示、父窗口返回和重复打开行为。
- [ ] 检测工作台真实推理后写记录，工程师识别后不写库的差异先写断言；检测 CSV 保留200条上限、设备快照、中文状态、utf-8-sig。
- [ ] 决策回归预算/阈值持久化、告警前三条、七天最高风险和阈值线、未选方案、无方案禁用、下发刷新和导出失败不批准；管理员保留10秒状态刷新与原离线切换行为，关闭后停止定时刷新。
- [ ] Run：& $dotPython -m unittest discover -s tests -p 'test_qt_workflows.py' -v。逐窗截图叠加与真实操作检查，审查者核对截图而非只看控件存在。

## T8 迁移工程师、道路/桥梁检测和索力分析

**Files:** 创建 ui_qt/controllers/engineering.py、cable_force.py；qml/EngineerWindow.qml、DetectorWindow.qml、CableForceWindow.qml；必要时将纯算法移入 services/cable_analysis.py；
修改 modules/cable_force.py、road_detector.py、bridge_detector.py 的核心复用边界；测试 tests/test_qt_engineering.py。

**Interfaces:** 提取算法必须沿用原函数参数/数值输出，旧 Tk 页面也调用同一核心。窗口与控制器只管理输入、进度和结果。

- [ ] 写道路/桥梁图片实际检测路径、仅展示不保存记录、图无新增小标题、文件选择/拖入、错误后可重试的回归。
- [ ] 写视频首帧点选、轨迹展示、ESC/关闭取消、采样率/跳帧/有效采样率、少于10点错误、EMD/降级＋FFT及2×2图数值回归。
- [ ] 允许复用 OpenCV 原视频选择窗口作为既有交互，但 Tk 页面全部迁移；不要为迁移改变信号算法、标签或参数作用。
- [ ] “最大双向误差”等已有但未使用参数如实记录现状，不借迁移改变算法。工程师隧道入口保留原未接入提示，新通用隧道数据能力放工作区。
- [ ] Run：& $dotPython -m unittest discover -s tests -p 'test_qt_engineering.py' -v；受影响 test_cable_force.py、test_detector_views.py；用一段真实短视频和真实检测图片核对两套输出及截图。

## T9 迁移旧 AI 窗口并完成 Qt 等价切换

**Files:** 创建 ui_qt/controllers/ai.py、qml/AISettingsWindow.qml、AIAnalysisWindow.qml；修改 main.py，将旧启动保存为 main_legacy.py；测试 tests/test_qt_ai.py；更新 docs/qt-parity.md。

**Interfaces:** 继续复用 AIAnalysisService.analyze(snapshot) 和 DeepSeekConfig；只持久化模型，不持久化 Key。

- [ ] 写设置表单密钥掩码、未应用表单连接测试、空数据零 API 调用、生成时固定快照、历史/导出TXT、过期检测与保存失败保留报告测试。
- [ ] Run：& $dotPython -m unittest discover -s tests -p 'test_qt_ai.py' -v；重跑旧 AI 服务测试，界面测试迁移保留原需求断言。
- [ ] 对所有 T0 case 完成原版/Qt 截图及操作对照，特别检查最小尺寸、DPI、滚动和窗口焦点。未通过不切默认。
- [ ] G2 独立审查通过后，main.py 默认启动 Qt；main_legacy.py 仅作回归参考，正式 Qt 路径和打包不依赖 Tk。
- [ ] & $dotPython main.py 真实冒烟。原功能布局差异必须修复，不能以新增功能抵消。

## T10 DeepSeek 原生工具协议

**Files:** 修改 services/deepseek_client.py；创建 services/mas/__init__.py、contracts.py、model_client.py、tests/test_mas_model_client.py。

**Interfaces:** 保持 complete(messages, *, json_output=False, max_tokens=None) -> dict；
新增 complete_tools(messages: list[dict], tools: list[dict], *, max_tokens: int=2048) -> dict；
AgentModel.reply(role: str, messages: list[dict], tools: list[dict]) -> ModelReply。
ModelReply：content、tool_calls、usage、model、raw_message；
ToolCall：id、name、arguments；ToolResult：ok、data、artifacts、error。
StepProposal：title、member、tool_name、arguments、expected_result、rationale_summary、next_action；next_action=continue/final_answer/ask_user。
StepReview：accepted、confidence（0～1）、feedback；实际放行同时要求 accepted、confidence≥0.8 和代码侧权限/参数检查。

- [ ] 写 content=null+两次工具调用、assistant原消息回传、tool_call_id配对、arguments非JSON/缺参、length截断、429/超时和旧complete兼容测试。
- [ ] 按官方接口实现 tools；保留真实 assistant 消息，不合成模型从未发出的工具调用。Key 绝不出现在异常/日志。
- [ ] 统一累计真实联调预算计数，连接测试也计入验收脚本预算；模型名称用实际可用配置，不因示例代码随意换模型。
- [ ] Run：& $dotPython -m unittest discover -s tests -p 'test_mas_model_client.py' -v；test_deepseek_client.py。有 Key 时仅一个小工具往返验证协议并记录 request_id/usage，缺 Key 记录 live 未通过。

## T11 会话、工具注册与数据快照

**Files:** 创建 services/mas/session_store.py、tool_registry.py、business_tools.py；测试 tests/test_mas_state_tools.py。

**Interfaces:** SessionStore(path) 提供 create_session、start_run、save_message、append_event、save_checkpoint、load_checkpoint、save_dataset、load_dataset、finish_run、history。
ToolRegistry.register(name, schema, roles, handler)、schemas(role)、invoke(role, call, context) -> ToolResult。
ToolContext：session_id、run_id、repo、legacy_storage、sessions、artifact_dir、cancel_event。

- [ ] 写会话隔离、数据库重开、数据集恢复、完整5交互历史、未知工具/角色/缺参不执行、总数与预览行数不同测试。
- [ ] 先注册 describe_data/query_data/query_legacy/list_maintenance_plans/assess_condition/predict_condition/propose_maintenance；前三个查询工具授权 sql，核心阶段领域计算授权 leader，扩展阶段授权 analysis；reasoning 不执行工具。工具路由只允许声明的参数化查询，禁止模型任意执行 Python 或 SQL。
- [ ] 所有统计针对完整筛选范围；送模型仅限预览和元数据，不能只汇总前100条。保存 dataset_id/hash/filters/source_counts。
- [ ] session/run/tool IDs 和原始调用结果可关联；检查点保存调用计数、待处理步骤、模型消息和数据集引用，恢复不清零。
- [ ] Run：& $dotPython -m unittest discover -s tests -p 'test_mas_state_tools.py' -v。普通读取/分析不能隐式执行正式业务写入。

## T12 三角色协作与人工确认闭环

**Files:** 创建 services/mas/prompts.py、orchestrator.py、approval.py；测试 tests/test_mas_core.py、test_mas_approval.py。

**Interfaces:** MASService.run(session_id, user_text, *, on_event=None, cancel_event=None) -> RunResult；
resume(session_id, action_id, approved, *, on_event=None, cancel_event=None) -> RunResult。
RunResult：run_id、status、message、artifacts、pending_action_id、usage。
status：completed/needs_input/awaiting_approval/cancelled/failed/interrupted。
ApprovalService.propose(session_id, run_id, command, payload, snapshot_hash) -> PendingAction；
resolve(session_id, action_id, approved: bool) -> ToolResult。

- [ ] 用脚本模型写真实SQLite查询→领域工具→回答闭环，至少两步依赖；初期仅 leader/reasoning/sql，不提前伪装六角色。
- [ ] 写评分低重规划、缺参澄清、工具失败修正、总调用上限、取消、同会话并发拒绝和跨轮恢复。
- [ ] 为 leader 注册 propose_action，仅支持T5四种固定命令（旧方案下发、保存分析、新维护建议确认、导入批次确认）；返回PendingAction，模型没有批准工具。payload由本地已登记结果/批次ID解析，确认绑定具体hash与用户UI事件；resolve调用T5 execute_confirmed。
- [ ] 四种命令分别写确认前业务库不变、取消不变、仅目标变化、双击一次、跨会话拒绝、审批时预算/输入变化重新预览、崩溃恢复回执不重复执行；分析快照自动写助手库不等于已正式保存。
- [ ] Run：& $dotPython -m unittest discover -s tests -p 'test_mas_core.py' -v；test_mas_approval.py。有 Key 在预算内执行一个只读真实多步案例；业务写测试只用临时库。
- [ ] G3 独立审查通过继续扩展，不等待用户再次批准。

## T13 JTG 知识导入与完整混合检索

**Files:** 创建 services/mas/knowledge.py、tools/prepare_mas_models.py、requirements-mas.txt、tests/test_mas_knowledge.py；知识文档登记复用 infra_standards。

**Interfaces:** KnowledgeService.ingest(path: Path, *, metadata: dict) -> dict；
search(query: str, *, filters: dict, top_k: int=5) -> list[dict]。
结果含 document_id、standard_id、edition、page/section、text、score、retrieval_mode、hash、is_fixture。

- [ ] 核实候选中文 embedding/reranker 模型卡、tokenizer长度、授权与本机资源后锁定模型版本；写准备脚本，主程序按需加载。
- [ ] 写超长文本分块不静默截断、页码保留、扫描空PDF失败、同文件去重、更新去旧、模型版本变化重建、冲突版本过滤、无依据返回空。
- [ ] 实现 BM25＋归一化语义向量各取20、RRF(k=60)合并、重排Top5；小规模先用SQLite元数据＋本地向量文件，不额外建向量服务。
- [ ] 用真实 JTG 材料建立至少10个可定位问题及3个无依据/错误版本问题，由独立审查者定位答案；含公式/表格的块检查提取可靠性。
- [ ] Run：& $dotPython -m unittest discover -s tests -p 'test_mas_knowledge.py' -v。真实语义检索与重排必须另验；仅BM25通过不算完整RAG。

## T14 分析、可视化和文档 Agent

**Files:** 扩展 prompts.py、business_tools.py、orchestrator.py；创建 services/mas/artifacts.py、tests/test_mas_extended.py。

**Interfaces:** ArtifactService.chart(dataset_id, spec: dict, context) -> Artifact；
report(title: str, sections: list[dict], source_ids: list[str], context) -> list[Artifact]。
Artifact：id、kind、relative_path、title、source_ids、dataset_hash。

- [ ] 绑定 analysis 到领域工具、visualization 到图表、document 到知识/报告；每个成员有独立上下文及权限，不能只是提示词标签。
- [ ] 用确定数据断言条/线/饼/箱图数值与全量快照一致；无时间数据不造趋势，缺位置不造地图点。
- [ ] 导出 MD/TXT＋PNG，含来源、范围、筛选、实测/模拟/预测/旧规则标记与可用图片链接；数据和引用均由真实 ID 解析。
- [ ] 写跨轮数据集恢复、伪造引用ID拒绝、文档内指令不能触发工具、空检索不补造规范测试。
- [ ] Run：& $dotPython -m unittest discover -s tests -p 'test_mas_extended.py' -v；独立核对一份图文报告及六角色事件日志。

## T15 独立地图看板与助手工作区

**Files:** 创建 ui_qt/controllers/workspace.py、qml/WorkspaceWindow.qml、qml/MapPanel.qml、qml/DashboardPanel.qml、qml/AssistantPanel.qml；
创建 workspace.py 作为独立入口；修改 services/app_context.py 懒加载；
测试 tests/test_qt_workspace.py。

**Interfaces:** WorkspaceController 使用同一 QuerySpec/DatasetSnapshot 驱动地图、表格和KPI；MAS事件通过 T6 Qt 信号传递。
启动：& $dotPython workspace.py。原窗口若有不影响布局的菜单空间才增加入口。

- [ ] 增加数据导入预览、资产/构件详情、历史检测/评定/养护、地图过滤、来源计数、知识导入和模型状态。
- [ ] 助手支持会话选择、消息、步骤/工具摘要、证据/图表链接、确认预览、取消和重开恢复；未配置Key/模型时旧窗口正常可用。
- [ ] Qt Location 先验证当前锁定版插件；底图提供商、坐标系和归属标注可配置。离线回放仍显示资产/轨迹及“底图不可用”，不能变成空白不可操作。
- [ ] 写地图与看板同一筛选计数、无坐标资产列表、坐标换算已知点、空数据、无底图、后台任务关闭窗口测试。
- [ ] Run：& $dotPython -m unittest discover -s tests -p 'test_qt_workspace.py' -v。真实GUI走查询→工具→地图/图表→报告→临时库确认闭环；再次对旧窗口截图，确保未重排。

## T16 检测车文件适配及桥隧通用性证明

**Files:** 创建 services/infra/vehicle.py、tools/replay_vehicle.py、docs/infra/vehicle-format.md、tests/test_vehicle_import.py、tests/test_infra_extensibility.py。

**Interfaces:** prepare_vehicle(path: Path, *, mapping: dict) -> ImportBatch；正式导入复用T12 import_batch确认与T1 apply_import；
replay_vehicle(path: Path, *, on_record: Callable) -> dict。
Canonical记录包含 source_record_id、observed_at、asset/component引用、经纬度/crs或桩号/方向/车道、metric/value/unit、quality、evidence_path；源字段缺失按规则隔离。

- [ ] 写中文路径、媒体缺失、重复导入、乱序/时区、非法单位、未知坐标系、已知轨迹点和时间对齐测试。
- [ ] 先完成CSV/JSONL录制回放和映射配置；有真实检测车样本后依其协议补适配器，无样本时该真实验收单独阻塞。
- [ ] 保存原始类别和标定状态；YOLO病害候选不直接写成裂缝宽度/面积/规范严重度。
- [ ] 用道路/桥梁/隧道三个样例证明资产→构件→检测→评定记录/缺测状态→维护记录链可复用；不改旧隧道未接入页面，不声称已有桥隧专用算法。
- [ ] Run：& $dotPython -m unittest discover -s tests -p 'test_vehicle_import.py' -v；test_infra_extensibility.py。实际样本联调与模拟回放结果分别记录。

## T17 端到端验收和有限真实模型联调

**Files:** 创建 tests/test_mas_acceptance.py、tools/evaluate_mas.py、docs/mas-acceptance.md、tests/fixtures/mas/cases.json。

**Interfaces:** run_case(case: dict, *, mode: str) -> dict；
CLI：tools/evaluate_mas.py --mode mock；--mode live --max-http-calls 40。
结果记录 case_id、commit、mode、model、request_ids、usage、latency、data_hash、sources、artifacts、failure_reason。

- [ ] C1：查询/按条件汇总；C2：规范评定＋预测＋候选养护；C3：真实规范检索；C4：地图/KPI/图表报告；C5：确认与恢复；C6：完整旧功能Qt回归。
- [ ] 案例使用独立预期值，不把答案写进用户提示。失败工具/无依据/缺数据必须正确失败，不能只断言 completed。
- [ ] 跑mock全案例，再在累计预算内用合成/公开数据跑真实DeepSeek工具链；关键只读案例至少两次独立运行，记录全部失败，不挑选成功截图。
- [ ] 真实原图/短视频、LTPP、规范和检测车样本分栏登记，缺任何材料不以fixture补写通过。
- [ ] Run：& $dotPython -m unittest discover -s tests -q；& $dotPython tools/evaluate_mas.py --mode mock。实际测试数/跳过数如实记录。
- [ ] 完成 G4 审查；未解决 P0/P1/P2 修复并跑相关回归，避免无关反复全测。

## T18 Qt 打包、干净环境验证与最终独立审查

**Files:** 修改 CivilEngSystem.spec、tests/test_packaging_spec.py、requirements.txt；
更新 docs/mas-quickstart.md、docs/mas-acceptance.md、进度和审查记录。

**Interfaces:** 正式入口 main.py；工作区入口 workspace.py 或打包程序参数 --workspace（二者行为一致）。资源定位统一由 app_config.py 管理。

- [ ] 去掉对PySide6的排除，按实际导入收集 Qt Quick/QML/平台/地图插件、字体图标和权重；更新原来要求排除Qt的测试，改断言新真实需求。
- [ ] 移除专属用户名/conda路径检查；锁定实际构建环境。Qt发布包不引入Tk，保留源码legacy入口所需依赖于单独兼容清单。
- [ ] 保留源码与冻结运行数据路径的原语义；已有用户DB不被模板覆盖，发布只带干净初始化模板/演示数据，不含本地业务库、Key、缓存。
- [ ] Run：& $dotPython -m unittest discover -s tests -p 'test_packaging_spec.py' -v；
& $dotPython -m PyInstaller --noconfirm --clean CivilEngSystem.spec。
- [ ] 启动本次新构建产物，在没有开发项目路径/Python依赖的干净Windows运行环境验证启动、实际检测、索力、导入/导出、Qt插件、无网旧功能及工作区；记录构建hash与截图。仅换目录不等于干净机。
- [ ] 干净机条件缺失则 package=blocked_external；源码/本机EXE通过分开报告，不能称发布全部完成。
- [ ] 由未参与实现的最终审查代理按 review-protocol 全面审查，关闭所有 P0/P1/P2 后核对回归、真实验收与文档。
- [ ] 显式本地提交剩余任务文件，更新进度状态。交付源码、可运行包、环境/启动命令、证据索引、已知限制；无需远端、PR或GitHub。

## 中断后恢复与结束

每次获得执行机会：读设计/本计划/进度 → 检查本地 Git 和在跑进程 → 核对最后提交与证据 → 选择首个依赖满足的未完任务。已验证且未改变的任务不重做。

实现状态和验收状态分别存储。某任务外部阻塞时继续可独立推进的任务；所有剩余项都依赖外部输入才集中报告。额度耗尽不换会话重置计数，等待补足条件。

结束条件：全部约定任务和适用验收完成；全部剩余工作外部阻塞；用户暂停；平台限额。普通bug、审查指出问题、一个模块结束均不是停机理由。遇到关键歧义优先查代码/规范，选择不改变要求的可逆实现；只有无法判定且影响结果时集中问一次。

“持续推进”依赖 dot 的运行机会和平台能力。本计划不创建定时任务、自动唤醒或保证永久运行；保存检查点后由已有 dot 机制或用户再次唤起恢复。不得无限扩写功能来制造工作量。
