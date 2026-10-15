# InfraPilot v0.2

Qt/QML 界面接入阶段的精简源码备份，来自固定完整提交 `c72e7589d7127026f1a4185d73f048904ed356ea`。
独立 `v0.2` 分支保留当前实现；`v0.1` 与 `main` 不变。

## 本阶段范围与边界

已接入原有业务页面、AI 设置与报告、数据导入与可信人工确认、会话恢复、规范检索、图表、离线地图、资产与构件历史。地图默认无在线底图；仅展示输入中真实存在且支持的坐标，缺失或未知坐标不会被编造。
本阶段完成源码级界面接入。Qt 安装包、干净 Windows 环境、真实 YOLO/媒体、真实付费 API 与在线底图服务的验收仍属于后续 v0.3，不因本分支发布而视作通过。既有未接入功能仍保持其提示，不宣称所有业务均已支持。

## 安装与入口

在独立 Python 环境中安装原有依赖和 Qt 依赖。`requirements-qt.txt` 固定 `PySide6==6.8.3`，开发验证使用 Python 3.12；这不是干净安装验收保证。

```sh
python -m pip install -r requirements.txt
python -m pip install -r requirements-qt.txt
python main.py
python workspace.py
python main_qt.py
python main_qt.py --roles
```

- `main.py` 保留原 Tk 兼容入口。
- `workspace.py` 与 `main_qt.py` 打开 Qt 工作区。
- `main_qt.py --roles` 打开 Qt 原角色业务页面。
- 新 Qt 入口默认使用关闭后清理的独立空预览库，不打开正式业务库。

需要明确标记的模拟数据与可重开会话时，首次使用一个不存在的新目录：

```sh
python workspace.py --demo --preview-dir .runtime/v02-preview
python main_qt.py --roles --demo --preview-dir .runtime/v02-roles-preview
```

后续可用同一路径重开本程序创建且标记完整的预览目录。已有普通目录、正式业务库、符号链接或不兼容库会被拒绝；不要把生产数据库复制进去。`--demo` 表示合成数据，不能作为真实工程结果。

规范检索的固定模型准备见 `docs/mas/knowledge.md` 和 `requirements-mas.txt`；使用已有本地模型时显式传入 `--knowledge-model-root /path/to/mas-models`，运行时不会自动下载。原 `best.pt`、`best2.pt` 检测器权重保留，新 embedding/reranker 权重未随 Git 分发。

当前 `CivilEngSystem.spec` 仍是旧 Tk 打包入口，并非 Qt 安装包配置。Qt 的索力视频子进程在冻结打包模式尚未完成接入，不要据此生成或宣称可分发的 Qt Windows 安装版。

## 备份内容

包含运行代码、Qt QML、依赖配置、使用说明、测试代码与必要输入；不包含过程日志、审查报告、验收输出、证据图片、运行数据库、凭据、虚拟环境或历史运行工件。
`docs/infra/evidence/ltpp-sdr40-az1024/` 的 31 个文件是公共来源数据、测试输入、提取脚本和来源说明；`docs/mas/evidence/` 仅保留两份 JTG 来源语料。它们虽位于 evidence 路径，却不是本轮测试结果。JTG 语料仅为人工核实的节选，不是完整标准或专业认证。源 manifest 保留输入哈希，排除生成解析报告及旧验收结论块。

发布文件树与完整本地提交不同；除本 README 与精简来源 manifest 外，保留文件使用来源提交的原始字节。完整历史和当次运行材料另存备份。

## 测试限制

```sh
python -m unittest discover -s tests -v
python tools/evaluate_mas.py --mode mock
```

完整来源版本的测试结果不等于这个精简分支在任意环境已全部验收。GUI 测试需要图形显示和相应依赖；真实付费 API 留待用户另行测试。
部分迁移/兼容回归直接读取原 Git 历史对象，包括 `test_decision_execution.py`、`test_infra_assessment.py`、`test_decision_ui_compatibility.py` 和 `test_mas_core.py`。要完整复跑这些历史测试，请使用已交付 Git bundle 恢复完整历史；本精简发布不包含全部原提交，不删测试、不弱化断言。
`tools/evaluate_mas.py` 也需要有效 Git HEAD；应从克隆目录运行，纯源码 ZIP 不含 `.git`。Mock 模式不调用付费远程模型，缺少真实本地检索模型会如实报告阻塞。
