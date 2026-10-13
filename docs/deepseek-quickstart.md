# DeepSeek 使用说明

## 使用入口

1. 启动 `main.py`，进入 **管理员控制台 → DeepSeek 设置**。
2. 填入自己的 API Key，选择或输入模型名称，应用配置。
3. 可点击连接测试；测试会向 DeepSeek 发送一个小请求并消耗少量额度。
4. 进入 **决策者仪表盘 → DeepSeek 养护分析 → 生成 AI 分析**。
5. 查看分析结果，可读取最近一次分析并导出 TXT。原有批准、下发和检测流程照常使用。

API Key 只在本次程序会话中使用，不写入数据库。重启后需重新输入，或在启动前设置环境变量：

```powershell
$env:DEEPSEEK_API_KEY = '<在本机填写你的密钥>'
$env:DEEPSEEK_MODEL = 'deepseek-flash'
& 'C:\Users\nemo\anaconda3\envs\CivilEngSystem\python.exe' main.py
```

模型名称可编辑，以自己账户当前可用的模型为准。显式设置的 `DEEPSEEK_MODEL` 优先于本地保存的模型选项。

## 数据与结果

- 仅在点击分析时发送最近 30 天待处理记录的业务摘要、预算、阈值及原有候选方案。
- 不发送原图、视频、本地文件名或文件路径。
- 最多提供风险排序前 100 条记录的明细，总量和省略数量会显示在报告中。
- 原始置信度、实验规则评分、规则估算成本分别保留自己的含义，既有计算逻辑未修改。
- 分析单独保存在 SQLite 的 `ai_analyses` 表中，不自动批准方案或修改检测状态。
- 记录或预算变化后，旧报告会标注为历史快照，重新生成才能反映最新数据。

## 运行与打包

调用使用 Python 标准库 HTTPS，无需额外安装 AI SDK。现有 `CivilEngSystem.spec` 的入口依赖会自动包含新增模块；重新打包后才会出现在 EXE 中。

```powershell
& 'C:\Users\nemo\anaconda3\envs\CivilEngSystem\python.exe' -m PyInstaller --noconfirm --clean CivilEngSystem.spec
```

代码完成不代表现有 `dist` 中的 EXE 已更新。Key 不应写入源代码、打包脚本或示例数据库。

## 常见提示

| 提示 | 处理 |
|---|---|
| 未配置密钥 / 密钥无效 | 在设置窗口填写有效 API Key |
| 余额不足 | 检查 DeepSeek API 账户余额 |
| 请求频繁 / 服务暂不可用 | 稍后手动重试 |
| 网络或超时 | 检查网络和代理设置后重试 |
| 当前没有待处理记录 | 先通过检测人员工作台检测并保存记录 |
| 输出不完整 / 引用不存在的记录 | 重新生成；失败内容不会作为有效分析保存 |

官方文档：https://api-docs.deepseek.com/api/create-chat-completion/ 。
