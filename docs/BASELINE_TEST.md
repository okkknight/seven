# 基线复验

2026-12-10：在 Linux amd64 容器中执行 `python tests/smoke.py`，使用已有 Go Runner 构建产物，退出码 0。

```text
PASS: download, one-time enrollment, Linux Go runner, WebSocket device update, task delivery, local approval, command result, local denial, unsupported request, disconnect.
```

此测试仅验证现有四种诊断操作的基础链路；不表示浏览器实机交互、DeepSeek、AgentScope、Runner WebSocket、通用 Shell 或 macOS/Windows 实机测试已通过。

## 2026-12-11 Mac 一键回归

本机为 Apple Silicon（arm64），macOS 26.7.3，使用 Go 1.26.3、Python 3.12.13 和 uv 0.11.6。在项目目录执行：

```bash
uv run python tests/smoke.py
```

命令退出码为 0，输出 6 组 `PASS`。

| 检查 | 实测结果 |
| --- | --- |
| 下载与注册 | 下载接口返回 arm64 Runner ZIP。解包启动后自动注册，WebSocket 显示在线。 |
| 凭证过期 | 从下载包取出新凭证，测试将应用时钟推进 601 秒。注册返回 HTTP 401，设备列表仍为空。 |
| 重复注册 | 真实 Runner 首次注册成功后，再提交同一凭证返回 HTTP 401，设备列表没有新增记录。 |
| 错误身份 | 错误网页口令、注册凭证和设备会话凭证均返回 HTTP 401。另一台已注册设备提交该 Runner 的任务结果返回 HTTP 404，任务仍等待本地确认。 |
| 下发与批准 | 任务进入等待确认，测试向实际 Runner 的标准输入写入 `y`。WebSocket 收到 `ok` 和 `Darwin 25.6.0 arm64`，输出与本机 `uname -srm` 一致。 |
| 拒绝与退出 | 输入 `n` 后 WebSocket 收到 `denied`，不支持的请求返回 HTTP 400。发送 SIGINT 后 Runner 正常退出，WebSocket 显示离线。 |

本次自动测试直接连接网页使用的 HTTP 和 WebSocket 接口。浏览器点击验收见 [Mac 实测报告](../IMPLEMENTATION_REPORT.md)。这次运行的平台为 macOS arm64，Linux 记录来自前次复验。
