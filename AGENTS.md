# Codex 开发约定

本仓库是一个云端个人 Agent 与本地设备执行器的实验工程。先阅读 `README.md`、`docs/REQUIREMENTS.md`、`docs/ACCEPTANCE.md`，再检查真实源码。现有 v0.1 是可运行的设备接入基线，而非完整 Agent。

## 目标技术栈
- Python + uv + FastAPI；AgentScope 2.x 作为实际 Agent Runtime；DeepSeek API 作为模型服务。
- React 前端，Go 原生 Runner；优先 macOS，兼顾 Windows 和 Linux。
- Runner 最终使用 WebSocket；现有 HTTP 长轮询保留到新链路验证通过。
- 单进程、单用户；先内存状态；不引入不必要的基础设施。

## 工作方法
- 按阶段推进：复现基线 → 接入真实 AgentScope/DeepSeek → 设备连接改造 → 交互完善 → 端到端测试。
- AgentScope 2.x 与旧版 API 不同，先检查实际安装版本、官方文档及对应源码，使用其真实工具调用与会话机制，不自行仿造 Agent Loop。
- 模型 ID 和 API 地址可配置；密钥只能从服务端环境变量读取。没有密钥时用测试替身，不能宣称真实模型测试通过。
- 设备上的操作必须由用户知情授权；保留现有注册凭证、可见 Runner、断开机制。只在自己有权限的测试机器或隔离环境验证。默认在持久目录 ~/.seven 中自动执行。完全访问模式由用户在 Runner 本机选择，可手动逐次确认，也可由用户在本机开启自动批准后连续执行。云端不能切换模式或开启自动批准。不实现自动提权、隐蔽驻留、无提示安装或绕过系统授权。
- 保持代码简单；优先复用已有模块，不为未来需求预建复杂平台。每阶段更新 README、测试及变更记录。
- 不提交密钥、个人文件或生成的凭证。真实测试须标注平台、版本、结果与未验证事项。

## 完成标准
按 `docs/ACCEPTANCE.md` 执行；输出 `IMPLEMENTATION_REPORT.md`，写清实际实现、测试证据、未完成项及启动步骤。
