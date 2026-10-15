# InfraPilot v0.1

当前后端升级的精简源码备份。来源提交：`ecb04c10066f5c0dc1f5cb337577cee78a63eaf3`。

## 包含与排除

保留运行代码、依赖配置、使用说明、测试代码与必要样例，以及原桥梁检测模型 `best.pt` 和道路检测模型 `best2.pt`。
LTPP 公共源数据子集与 JTG 5210-2018 规范节选是导入/预测测试、检索所需输入，因此保留原路径及来源信息；文件位于 `docs/*/evidence/` 不代表它们是运行日志。JTG 语料是 22 条人工核实节选，不是完整标准或专业认证。

不含测试日志、审查报告、模型验收输出、证据图片、历史运行工件、数据库、凭据、虚拟环境和新增 embedding/reranker 权重。源数据 manifest 中移除了已排除的解析验证报告条目及旧验收结论块，保留其余来源与输入哈希。
本分支是精简文件快照；文件树和提交号与完整本地历史不同。完整历史及当次过程材料已另存完整备份。

## 当前范围

已实现数据与迁移、规范评定、预测与养护、智能体协议和会话恢复、可信人工确认、本地检索、图表报告、录制检测车文件导入等后端接口。
原 Tk 界面仍是入口；新后端功能尚未全部接入界面。v0.2 计划接入新功能界面；v0.3 计划真实模型、真实检测车数据与干净安装环境验收。这些后续阶段未在 v0.1 中完成。
真实 DeepSeek 调用、真实检测车适配和干净 Windows 安装尚未验收。不要将合成样例计算结果当作工程准确率证明，也不要对真实业务库试跑迁移。

## 使用入口

在独立环境中安装 `requirements.txt`；MAS 检索依赖与固定模型准备见 `requirements-mas.txt` 和 `docs/mas/knowledge.md`。旧应用需要图形显示、OpenCV 等运行依赖。模型运行时不会自动下载；不要提交 API 密钥或运行数据库。

```sh
python main.py
python -m unittest discover -s tests -v
python tools/evaluate_mas.py --mode mock
python tools/replay_vehicle.py tests/fixtures/vehicle/simulated-recording.jsonl --mapping tests/fixtures/vehicle/mapping.json
```

`tools/evaluate_mas.py` 需要带有有效 HEAD 的 Git checkout；请使用克隆目录，纯源码 ZIP 不含 `.git`。

`--mode mock` 不调用付费远程模型；缺本地检索模型会如实报告外部阻塞。检测车样例为合成录制输入。

## 测试与历史依赖

源码与测试保持来源版本，未通过删测试或改断言适配快照。四个回归测试直接读取旧 Git 提交：
- `tests/test_decision_execution.py`：原 v3 迁移生产代码
- `tests/test_infra_assessment.py`：原 v2 迁移生产代码
- `tests/test_decision_ui_compatibility.py`：原决策界面代码
- `tests/test_mas_core.py`：原会话存储代码

要完整复跑这四项，请使用已交付 Git bundle 恢复完整历史后运行；仅下载或克隆本精简分支不会得到所需原提交。此备份发布不代表完整项目、全部平台或全套测试验收通过。
