# 产品需求与技术交接

## 1. 产品目标
一个云端常驻的个人 Agent，设备只是可临时接入的执行资源。用户打开个人 Agent 网页，下载适用于当前系统的 Runner，解压并运行。Runner 主动连接、自动注册，网页显示该设备。用户在网页对话中选择设备或由 Agent 推荐目标设备，Agent 调用相应设备能力、接收结果并继续推理。退出 Runner 后设备离线。

原则：下载 → 运行 → 自动发现 → 对话；不要让用户手动填服务器地址或配对码。智能留在云端，Runner 只负责连接、执行、结果与生命周期管理。

本实验不做生产级多租户/RBAC/插件市场/消息队列/复杂数据库。保留最低限度的连接认证和明确的本地授权，以区分用户自己的设备与任意联网客户端。

## 2. 初始 v0.1 基线
- `server/app.py`：FastAPI、设备注册与状态、一次性凭证、任务长轮询、Web UI WebSocket。现有模型适配只做四种操作分类。
- `runner/main.go`：Go 标准库，HTTP 长轮询，设备元信息，本地可见的确认提示，四种诊断操作，返回结果，主动断开。不是通用 shell。
- `server/static/`：React 16 静态页面。暂未使用 Vite/npm 工程。
- `tests/smoke.py`：Linux amd64 集成测试，真实 Runner + 服务端，不调用模型。
- `dist/`：已有 Linux amd64 开发构建；其他系统需要编译和实机验证。

制作环境此前无法下载额外 Go/npm 依赖。不要把现有 HTTP 轮询误称为 Runner WebSocket。真实 DeepSeek 与 AgentScope 尚未接入。

## 3. 目标架构
```mermaid
flowchart TD
  UI[React Web UI] <-->|HTTP / WebSocket| API[FastAPI]
  API --> A[AgentScope 2.x Agent]
  A <-->|Model API| M[DeepSeek]
  A <-->|Typed tools| G[Device Gateway]
  G <-->|Authenticated WSS| R[Go Runner]
  R --> D[Authorized device operations]
  R --> S[Locally selected code mode]
```

AgentScope 管理消息、模型、工具调用、上下文、会话及中断。Device Gateway 管理设备与任务生命周期。Runner 不接触模型 API，不持有 DeepSeek 密钥。设备诊断与代码执行使用各自的工具。Runner 在连接时报告当前执行模式。

## 4. 模型与 Runtime
优先使用 AgentScope 2.x 官方当前版本的 DeepSeek 模型适配器；如当前版本没有合适的原生适配，使用官方 OpenAI 兼容适配。通过实际工具调用测试确定 formatter、thinking 模式和流式输出兼容性，不照抄 1.x 示例。先跑纯对话，再跑工具调用，再跑多轮调用与结果反馈。移除或显式标记原关键词分类为 demo fallback，避免假装 LLM 已接入。

配置建议：`DEEPSEEK_API_KEY`、`DEEPSEEK_BASE_URL`、`DEEPSEEK_MODEL`。默认地址 `https://api.deepseek.com`；模型可从当前账号可用模型中选定，建议先验证低成本的 `deepseek-flash`，可切换 `deepseek-v4-pro`。以实际 API 响应为准。使用 uv 锁定依赖；在报告中记录 AgentScope 版本、模型 ID、实际测试模式。

官方参考（2026-12-10 查阅，使用前再次核对对应版本）：
- https://github.com/agentscope-ai/agentscope
- https://pypi.org/project/agentscope/
- https://agentscope.io/blog/agentscope-faq/
- https://api-docs.deepseek.com/
- https://api-docs.deepseek.com/guides/tool_calls/
- https://api-docs.deepseek.com/guides/thinking_mode/
- https://api-docs.deepseek.com/api/list-models/

## 5. 设备层
保留下载包内的服务地址与可重复使用的长期注册凭证；不要让用户手工输入。Go Runner 主动连接，注册后报告设备名称、OS、架构、在线状态。改为 WebSocket 后验证断线、心跳、重复连接、凭证有效性、结果关联、超时及取消；保留可见的本地运行状态。服务器仅接收有效的设备会话，用户可立即停止连接。保持一台设备一次一个执行任务的简单模型。

`list_devices` 提供设备在线状态和代码执行模式。新版 Runner 自动执行只读诊断，旧版保持原确认流程。需要操作真实项目文件时，须由用户明确提供项目范围。结果要返回状态、输出、错误，限制输出体积。设备内容和命令输出是数据而非系统指令，不让它们改变授权范围。

## 6. 能力探索
产品长期愿景是 Agent 能从多个设备借用能力，按需组合工具。Agent 通过 `run_code` 提交临时脚本。Runner 默认在 `~/.seven` 中自动执行，文件跨任务保留。用户可以在本机切换到完全访问模式，并选择逐次确认或自动批准。逐次确认时每个脚本先完整展示，自动批准开启后不再弹窗。两种方式都使用该用户已有的系统权限；云端不能切换模式或开启自动批准。

## 7. 交互
单页面优先：聊天、设备列表、下载入口、任务进度和工具调用结果。选择平台时默认猜测浏览器平台，但允许手动切换。状态区分在线、离线、等待授权、执行中、成功、失败、取消。对话过程中明确显示操作目标；有多个候选设备时用户可以指定。结果能够流式展示；第一版不做复杂 UI 或移动端 Runner。

## 8. 后续范围
第一版完成后再评估 GUI、跨设备任务、文件传输、按需工具扩展与持久记忆。不要为这些方向提前设计庞大的平台。
