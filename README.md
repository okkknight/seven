# Personal Agent Runner — MVP 0.1 / Codex 交接包

**继续开发入口：** `CODEX_PROMPT.md`、`AGENTS.md`、`docs/REQUIREMENTS.md`、`docs/ACCEPTANCE.md`。已接入 AgentScope 2.0.13 + DeepSeek 的网页文字对话。

可见、手动启动的个人设备连接验证版。仅用于自己有权限的测试设备。验证网页下载 → 自动绑定 → 设备上线 → 任务下发 → Runner 执行 → 结果回传的完整闭环。

新版 Runner 自动执行只读设备诊断。Agent 可临时编写脚本，在 Runner 的工作区自动执行。

## 运行

需要 Python 3.11+、uv、Go 1.26+。前端使用 React 16 静态构建，无须 npm。此版本是开发验证版，而非生产部署。

```bash
# 在工程目录，按需编译目标设备
./build-runners.sh linux/amd64 darwin/arm64 darwin/amd64 windows/amd64
# 也支持 linux/arm64、windows/arm64
uv sync
uv run uvicorn server.app:app --host 127.0.0.1 --port 8000
```

本地打开 http://127.0.0.1:8000 后可直接下载。云端打开 https://boringmax.com/personalagent/，在本站输入与 Git 相同的用户名和密码后点「下载 Runner」。下载区会根据浏览器可提供的系统、芯片类型和版本预选合适的 Runner，只列出服务端已发布的包。浏览器未提供 Mac 芯片类型时，可通过苹果菜单的「关于本机」确认 Intel 或 Apple 芯片，再选择安装包。macOS 打开下载的 DMG，把 Personal Agent Runner 拖进「应用程序」，再双击启动。应用窗口展示设备连接和任务状态。当前 DMG 为开发验证版，已做本地签名，尚未经过 Apple 公证。

Linux 解压 ZIP 后执行 `chmod +x runner && ./runner`。Windows 在 PowerShell 执行 `.\runner.exe`。也可以在 Mac 下载地址加 `?format=zip` 获取终端版。新包的注册凭证长期有效，可在不同设备上重复用于初次注册。成功注册后会保存独立设备身份，重启连回原设备。保留私有的 DMG、ZIP 和配置文件。关闭应用或退出 Runner 后，网页显示离线。

构建 macOS DMG 需要 Xcode 工具链。在 Mac 上运行 `./build-runner-dmg.sh arm64 /path/to/runner-bootstrap.json` 或 `./build-runner-dmg.sh amd64 /path/to/runner-bootstrap.json`。配置文件由发布时生成，不提交进仓库。

## 网页对话

把 `.env.example` 复制到本地 `.env`，填入 `DEEPSEEK_API_KEY`。`DEEPSEEK_MODEL` 默认是 `deepseek-flash`，`DEEPSEEK_BASE_URL` 默认是 `https://api.deepseek.com`。

```bash
uv run --locked --env-file .env uvicorn server.app:app --host 127.0.0.1 --port 8000
```

连接网页后，在「对话」输入消息，等回复后可接着追问。「新会话」或刷新页面会开始新的对话。同一会话的上下文保存在服务端内存。在对话中可以请助手查在线设备并执行固定诊断。多台设备在线时，请用设备名或能唯一匹配的平台指定目标。目标含糊时，助手会先询问。任务进度区会显示目标设备及等待确认、执行中、成功或拒绝等状态。也可从「设备诊断」直接提交。新版 Runner 自动处理诊断，旧版仍可能提示确认。诊断与代码执行的结果会发给配置的 DeepSeek 服务，以便生成总结。

对话的自动测试使用本地模型替身，无需 API 密钥。

```bash
uv run --locked python -m unittest discover -s tests -p chat.py
```

## Runner 执行模式

Mac 应用在窗口内选择模式。完全访问模式可勾选「自动批准完全访问任务」；勾选后重启 Runner 子进程，后续脚本直接执行。选择和自动批准状态都保存在本机。终端版默认是当前工作区模式，用 `./runner --full-access` 进入完全访问并逐次确认，或在后面加 `--auto-approve-full` 连续执行。两种模式的起始目录都是 Runner 自动创建的 `~/.seven`。更新安装包后仍用原设备身份连接。

| 模式 | 可以做什么 |
| --- | --- |
| 当前工作区（默认） | Agent 自动执行脚本、写代码和跑测试。默认在 `~/.seven` 中工作，文件跨任务保留。 |
| 完全访问 | 默认展示本次任务的完整脚本，点「允许一次」后执行。用户在本机勾选自动批准后，后续脚本直接执行。两者都以当前用户权限访问项目和其他文件。 |

新版两种模式均无需 Docker，也不调用额外的系统沙盒组件。Runner 在 `~/.seven` 中启动脚本，并使用当前用户已有的系统权限和工具。Windows 目前保留只读诊断。

当前工作区表示脚本的默认工作目录，Runner 不额外限制脚本访问当前用户可访问的其他路径。

Runner 会自动创建 `~/.seven`。完成后关闭 Runner 即可断开。

在 Mac 上复测：

```bash
(cd runner && go test -v ./...)
PERSONALAGENT_TEST_NATIVE_CODE=1 uv run --locked --env-file .env python tests/smoke.py
```

配置 `DEEPSEEK_API_KEY` 时，冒烟测试会实际验证模型生成脚本，以及完全访问模式的拒绝与批准。

## 一键复测 v0.1

在项目目录运行以下命令。Mac 上会自动编译本机 Runner，测试使用临时目录和随机本机端口。

```bash
uv run python tests/smoke.py
```

测试覆盖下载、注册、任务确认和拒绝、结果回传及退出离线。冒烟测试使用显式的旧确认模式验证拒绝、超时和取消。设置 `PERSONALAGENT_TEST_NATIVE_CODE=1` 时会另外验证新版的执行模式。可通过 `SMOKE_RUNNER=/path/to/runner` 指定旧版长轮询二进制复验。验证记录见 [基线验收报告](docs/BASELINE_TEST.md)。

## 云端部署

服务端用单进程运行。固定配置 `AGENT_ENROLLMENT_SECRET`（至少 32 字符）让下载包跨重启保持可注册。设置 `AGENT_DEVICE_STORE` 指向服务用户可写的私有目录中的设备登记文件，可以在服务重启后保留新版 Runner 的设备身份。任务和会话仍存于内存。通过可信 HTTPS 反向代理接入你自己的测试域名，设置 `AGENT_PUBLIC_URL` 为完整 HTTPS 入口。网页登录使用本站配置的 `AGENT_WEB_LOGIN_USER` 和 `AGENT_WEB_PASSWORD_HASH`。密码哈希格式为 `salt_hex:digest_hex`，用 `server.web_auth.password_digest` 和 16 字节随机盐生成。腾讯云站点当前配置与 Git 相同的登录信息，两边的密码变更需分别同步。Runner 拒绝非 loopback 明文 HTTP。反代需支持 WebSocket 以及长轮询。这个仓库没有生产级鉴权、流量控制、审计或多租户保障。

## Runner 断线、超时和取消

新版 Runner 每 5 秒发送心跳。连接中断时，服务将未完成任务标为 `disconnected`。同一 Runner 进程会自动重连。用新版 Runner 退出再启动时，会复用保存的设备身份；云端配置设备登记文件后，服务重启也能识别原设备。旧版 Runner 需下载一次新版。离线前未完成的任务需重新下发。

WebSocket 任务默认 90 秒超时。通过 `POST /api/task` 发起的 WebSocket 任务可用 `timeout_seconds` 设置 5 至 90 秒的期限。点击任务卡上的「取消任务」会中止尚未完成的调用。旧长轮询客户端继续使用原有流程。

当前腾讯云入口为 `https://boringmax.com/personalagent/`。Caddy 去掉 `/personalagent` 前缀后转发给 FastAPI，下载包中的 `AGENT_PUBLIC_URL` 保留该前缀。

## v0.1 设备诊断分类（可选）

不配置时使用确定性关键词分类，中文支持“查看磁盘使用情况”“查看系统版本”“查看系统时间”“查看设备名称”。要使用 OpenAI 兼容的模型服务，设置：

```bash
export AGENT_API_BASE='https://你的模型供应商/v1'
export AGENT_API_KEY='你的模型密钥'
export AGENT_MODEL='模型名称'
```

模型仅负责选择一种固定操作。不会上传本地命令结果给模型，也不支持多步推理。实际模型调用需要自行配置及验证。

## 架构

- `server/app.py`：FastAPI、内存设备注册表、长期注册凭证、任务队列、设备诊断分类。
- `server/chat.py`：AgentScope 对话、DeepSeek 模型和内存会话。
- `server/static/`：React 页面。网页与服务器通过 WebSocket 同步设备及任务状态。
- `runner/main.go`：Go 原生程序，使用下载包里的长期凭证经 HTTPS 注册，随后用 WebSocket 接收任务、取消请求和回传结果。旧 Runner 仍可通过 HTTP 长轮询连接。
- `build-runners.sh`：目标系统交叉编译脚本。
- `tests/smoke.py`：真实 macOS 或 Linux Runner 与 FastAPI 的集成测试。

新版 Runner 使用 `github.com/coder/websocket` v1.8.16。浏览器 WebSocket 仍同步设备和任务状态。第三方许可证见 `THIRD_PARTY_LICENSES.txt`。
