# 交给本地 Codex 的启动指令

请在当前仓库继续开发 Personal Agent Runner。先完整阅读 AGENTS.md、README.md、docs/REQUIREMENTS.md 和 docs/ACCEPTANCE.md，再检查源码与现有测试。以已有 v0.1 为基线，不要无理由推倒重写。

目标：实现云端 AgentScope 2.x Runtime + DeepSeek 模型 + FastAPI + React + Go Runner，跑通网页下载 Runner、自动注册发现设备、通过自然语言选择设备、真实多轮工具调用、结果回传和断开连接的完整流程。

先复现基线，再接入 AgentScope 和 DeepSeek，然后完成 Runner WebSocket 改造及网页交互。优先测试当前本机平台。用真实工具调用而不是关键词分类来验证 Agent；保留最小连接认证、本地可见操作授权和断开机制。Runner 默认在 `~/.seven` 中执行 Agent 编写的脚本，完全访问模式由用户在本机选择确认方式。遵守仓库 AGENTS.md 的边界。

按阶段实际修改代码、运行测试、修复问题。不要只输出方案。遇到缺少 DeepSeek API Key 时继续完成测试替身和可验证部分，记录真实模型测试未运行。最终更新 README 并生成 IMPLEMENTATION_REPORT.md，说明完成情况、证据、启动方式和遗留问题。
