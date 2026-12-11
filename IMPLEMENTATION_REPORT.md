# v0.1 Mac 实机验证

2026-12-11 在 Apple Silicon（arm64）、macOS 26.7.3 上验证。使用 Go 1.26.3、Python 3.12.13、uv 0.11.6 和有界面的 Chromium。服务仅监听 `127.0.0.1:8000`，使用关键词识别任务。本次未修改业务代码。uv 生成了 `uv.lock`，编译生成了 `dist/runner-darwin-arm64`。

## 结果

| 环节 | 实际观察 |
| --- | --- |
| 网页下载 | 点击下载后，浏览器保存了 `runner-darwin-arm64.zip`。解压后的程序是 arm64 Mach-O。 |
| 自动注册 | 直接启动解压的 Runner。网页显示设备在线，无需输入服务地址或配对码。 |
| 网页下发 | 发送「查看系统版本」，网页显示 `awaiting_local_confirmation`，终端提示是否执行 `uname -srm`。 |
| 本地确认和回传 | 输入 `y` 后终端显示 `Finished: ok`，网页显示 `system · ok` 和 `Darwin 25.6.0 arm64`。 |
| 本地拒绝 | 发送磁盘查询，在终端输入 `n`，Runner 返回 `denied`，网页没有显示磁盘数据。 |
| 主动退出 | 按 Ctrl+C 后 Runner 正常退出，网页将设备标为离线。 |

Apple Silicon 上页面默认选择 `amd64`，这次手动切换到 `arm64`。浏览器另有一条 `/favicon.ico` 的 404，实测流程正常。此次未验证注册凭证过期、异常断线、跨设备连接、其他平台、真实模型或 Runner WebSocket。

## 启动步骤

```bash
./build-runners.sh darwin/arm64
env -u AGENT_API_KEY AGENT_WEB_TOKEN=local-dev-only AGENT_PUBLIC_URL=http://127.0.0.1:8000 uv run uvicorn server.app:app --host 127.0.0.1 --port 8000
```

打开本地网页，填入开发口令 `local-dev-only`，选择 `darwin / arm64` 并下载。解压后在终端执行 `chmod +x runner && ./runner`。每次重新注册需下载新包。

## 阶段 A 一键回归

在同一台 Apple Silicon Mac 上执行 `uv run python tests/smoke.py`，退出码为 0，输出 6 组 `PASS`。测试自动编译本机 Runner，启动临时 FastAPI 服务，使用网页同一套 HTTP 接口和 WebSocket 检查任务状态与结果。另验证了过期凭证、凭证复用、错误凭证，以及另一台已注册设备上报不属于它的任务结果。详细结果见 [基线验收报告](docs/BASELINE_TEST.md)。浏览器实际点击仍以本报告前面的实测记录为准。

## 阶段 B 网页文字对话

2026-12-11 在同一台 Apple Silicon Mac 和 Chromium 实测。锁定 AgentScope 2.0.13，使用其原生 DeepSeekChatModel、Agent.reply 和 AgentState。调用 `https://api.deepseek.com` 的 `deepseek-flash`，采用非流式文字回复并关闭 thinking。密钥通过无回显终端输入进入服务进程环境。

| 方式 | 实测结果 |
| --- | --- |
| 真实模型，网页首轮 | 发送「我给我的台灯起名叫琥珀 7391。请用一句话确认你收到了。」网页回复「收到，你的台灯叫琥珀 7391。」 |
| 真实模型，网页追问 | 同一会话发送「它叫什么名字？只回答名字。」网页回复「琥珀 7391。」 |
| 真实模型，新会话 | 点击「新会话」后再次询问名字并要求缺少上下文时回答不知道，网页回复「不知道。」 |
| 模型替身 | `uv run --locked python -m unittest discover -s tests -p chat.py` 通过 2 项测试，覆盖缺少配置、网页鉴权、上下文延续、新会话隔离及模拟上游失败后的追问。 |
| Mac Runner 回归 | `uv run --locked python tests/smoke.py` 退出码 0，6 组检查通过。 |

网页刷新开始新会话，服务重启清空内存会话。设备工具调用、工具错误和取消留在阶段 B 后续验收。启动步骤见 [README](README.md#网页对话)，验收范围见 [验收清单](docs/ACCEPTANCE.md)。

## 阶段 B 设备工具实测

2026-12-11 使用 AgentScope 2.0.13 和真实 DeepSeek `deepseek-flash`。在 Mac 上用 Chromium 发送一条消息，要求先找在线 Mac，再依次查询系统和磁盘。服务端日志确认工具顺序为 `list_devices` → `run_diagnostic(system)` → `run_diagnostic(disk)`。

| 步骤 | 实际证据 |
| --- | --- |
| 找设备 | `list_devices` 返回一台在线的 Apple Silicon Mac。 |
| 查系统 | Runner 提示 `uname -srm`，终端输入第一个 `y` 后返回 `Darwin 25.6.0 arm64`。 |
| 查磁盘 | 系统任务返回后，Runner 提示 `df -h`，输入第二个 `y` 后返回磁盘表。根卷和数据卷均显示可用 `261Gi`，数据卷已用 `179Gi`，使用率 `41%`。 |
| 对话总结 | 两张任务卡均显示 `ok`。首轮总结末段误把 `Gi` 写成 `GB`。加入原单位要求后完整复测，最终总结保留 `261Gi`，也说明共享空间不能相加。 |

Mac Runner 基线仍为 6 组通过。工具取消、多设备选择和 Runner WebSocket 另行验收。

## 腾讯云 HTTPS 路径验收

2026-12-11 部署到 `tencent-vps`（Ubuntu Linux x86_64）。`personalagent.service` 以独立系统用户运行，代码在 `/opt/personalagent`，监听 `127.0.0.1:18780`。服务端密钥和 Web token 在仅 root 可读的 `/etc/personalagent/service.env`。Caddy 通过 `/etc/caddy/personalagent.caddy` 将 `https://boringmax.com/personalagent/` 转发给服务，原域名无需增加 DNS 记录。

| 验收项 | 实测结果 |
| --- | --- |
| 路由 | 路径末尾缺少斜线时返回 HTTP 308；网页和静态资源通过 HTTPS 加载；未认证的设备列表请求返回 401。原站和 Git 首页复查通过。 |
| 云端下载、本地注册 | Chromium 从新路径下载 Apple Silicon Runner。下载包内的服务地址带 `/personalagent`。Mac 终端启动后，云端网页通过 WebSocket 显示在线。 |
| 云端 Agent、本地执行 | 云端 DeepSeek 先查询在线设备，再依次请求系统和磁盘。Mac 终端对两项分别输入 `y`，两张任务卡均显示 `ok`。 |
| 回传与总结 | 网页总结与 Mac 返回值吻合。系统为 `Darwin 25.6.0 arm64`，根卷和数据卷各显示 `261Gi` 可用，数据卷已用 `179Gi`、使用率 `41%`，共享空间不相加。 |
| 退出 | Mac Runner 按 Ctrl+C 退出，网页显示离线。云端服务保持运行，并设置开机启动。 |

最终 HTTPS 验收走现有域名直连。浏览器到云端走 WebSocket，Runner 到云端走 HTTPS 长轮询。

## 阶段 C 腾讯云 WebSocket 验收

2026-12-11 部署至现有 `https://boringmax.com/personalagent/`。继续使用现有 Caddy 路由和 `personalagent.service`。新版 Runner 经 HTTPS 消耗一次性注册凭证，再用设备会话凭证打开 `/personalagent/runner/ws`。任务、心跳、取消和结果通过该 WebSocket 传输。旧 Runner 的长轮询接口继续工作。Mac 实测版本为 macOS 26.7.3、Apple Silicon arm64，Runner 使用 Go 1.26.3 和 coder/websocket 1.8.16。

| 环节 | 公网实测证据 |
| --- | --- |
| 注册和上线 | 走公网下载接口获取 arm64 ZIP，确认包内地址带 `/personalagent`。终端显示 WebSocket 已连接，网页显示在线，云端记录注册成功。 |
| 确认与回传 | 从网页提交系统查询。终端提示 `uname -srm`，输入 `y` 后网页显示 `system · ok` 和 `Darwin 25.6.0 arm64`。 |
| 网页取消 | 磁盘查询等待本地确认时点击「取消任务」。终端显示 `Task stopped: cancelled`，网页显示 `cancelled`，未返回磁盘输出。 |
| 超时 | 通过 HTTPS API 为时间查询设置 10 秒期限，终端不输入确认。云端和网页显示 `timed_out`，Runner 收到超时停止消息。默认期限为 90 秒。 |
| 断线与重连 | 在磁盘查询等待确认时，用 SIGSTOP 暂停本机 Runner 进程以中断心跳。任务变为 `disconnected`，离线时尝试下发返回 HTTP 409。SIGCONT 后终端显示 `Reconnected`，云端记录同一个设备 ID 重连，无需重注册，旧任务仍为 `disconnected`。 |
| 重连后真实模型回归 | 网页请求真实 DeepSeek 列出设备并查询 Mac 系统信息。终端再次确认后，网页给出 `Darwin 25.6.0 arm64`，与任务卡一致。 |
| 主动退出 | 按 Ctrl+C 后云端记录设备 WebSocket 断开。 |

本机 `uv run --locked python tests/smoke.py` 覆盖新版 Runner、凭证、任务结果、取消、超时和后续重新确认，并检查无效设备凭证和重复 WebSocket 连接。另用部署前下载的 Mac Runner 二进制执行长轮询回归，注册、任务确认、结果回传、本地拒绝和退出通过。对话模型替身测试、Go 编译和 `go vet` 通过。

断线测试验证的是客户端心跳中断和恢复。取消及超时在终端等待确认时实测。此次未实测已启动命令的中途取消、服务重启后的恢复、其他系统或多个真实设备并发。部署重启期间公网短暂返回 502，服务启动后恢复。

## 阶段 D Mac 与腾讯云 Linux 双设备验收

2026-12-11 部署至 `https://boringmax.com/personalagent/`。Mac arm64 Runner 在本机终端运行，Linux amd64 Runner 在腾讯云 Ubuntu 的独立终端运行。两台均从同一 HTTPS 下载接口获取对应构建，并通过 WebSocket 同时在线。Chromium 网页使用真实 DeepSeek `deepseek-flash` 和 AgentScope 2.0.13。服务端在每轮诊断实际入队前核对设备目标，拒绝含糊或选错设备的工具调用。

| 用例 | 对话、终端及云端观察 |
| --- | --- |
| 目标含糊 | 发送「帮我查一下设备的系统信息」。DeepSeek 列出两台候选并问要查哪台。两边终端均无确认提示，云端只有设备列表调用，没有诊断入队。 |
| 追问选择 Mac | 同一会话回复「查 Mac 那台」。只有 Mac 终端提示 `uname -srm`。输入 `y` 后显示成功，网页任务卡和对话均来自 Mac 的 `Darwin 25.6.0 arm64`。 |
| 切换到 Linux | 同一会话明确指定腾讯云的 `VM-0-9-ubuntu`。只有 Linux 终端提示 `uname -srm`。输入 `y` 后显示成功，网页收到 `Linux 6.8.0-124-generic x86_64`。 |
| 拒绝 | 指定 Linux 查系统时间，只在 Linux 终端出现 `date -u` 确认。输入 `n` 后 Runner 返回 `denied`，网页显示「已在设备端拒绝」。DeepSeek 说明没有取得时间，云端没有重试或改派。 |
| 任务进度 | 网页在批准前显示「等待目标设备确认」及名称、平台和架构，完成后分别显示成功或拒绝。两项系统查询都在云端日志留下匹配任务 ID 的 `started`，拒绝任务没有该事件。实机命令在同一秒内完成，浏览器实测快照未捕获短暂的「执行中」。 |

本机对话替身测试 3 项通过，覆盖模型给出错误设备 ID 或目标含糊时不会入队。Runner 冒烟测试 9 组通过，使用可控的协议替身单独验证网页 WebSocket 收到 `running` 后再收到最终状态。实测结束后两台 Runner 均退出，云端设备列表确认两台均离线。macOS 和 Linux 为本次实际执行的平台。Windows 和隔离执行器能力另行验收。

## 网页免手填 Token

2026-12-11 部署至 `https://boringmax.com/personalagent/`。删除网页的 Web Token 输入框和手动连接步骤。公网使用现有 Gitea 账号登录，校验签名身份和所有者账号 ID，登录后浏览器用会话 Cookie 访问 API 和 WebSocket。云端移除了旧的网页 Bearer 凭证。Runner 继续使用下载包内的一次性注册凭证自动注册，每次诊断仍需本地确认。

在 Chromium 实测 Git 登录、应用授权、自动连接、下载 arm64 Runner、Mac 自动上线、本地批准系统查询、网页显示 `Darwin 25.6.0 arm64`，以及退出后返回登录页。登录流程首轮因提供方拒绝读取用户资料返回 502，改为验证提供方签发的身份令牌后全流程通过。原有 Runner 冒烟测试通过，登录自动测试覆盖所有者限制、登录状态校验、跨站请求拒绝、退出及本地免手填。

公网复查中，未登录的设备列表和下载请求均返回 HTTP 401，旧 Web Token 也返回 HTTP 401。

## Runner 下载一次与重复启动

2026-12-11 部署至 `https://boringmax.com/personalagent/`。新版 Runner 首次启动用 ZIP 自带的一次性凭证注册，随后原子更新同目录 `runner.json`，移除一次性凭证并保存设备 ID 和私有凭证。再次启动直接连回原来的设备。退出仍会显示离线，后续任务仍要求终端逐次确认。云端设备登记文件保存设备信息和凭证哈希。

| 实机 | 首次启动、退出和再次启动 | 第二次上线后的回传 |
| --- | --- | --- |
| 本地 Mac arm64 | 同一个解压目录启动两次。退出后离线，再启动复用原设备 ID，没有再次下载或注册。 | 输入 `y` 后返回 `Darwin 25.6.0 arm64`。 |
| 腾讯云 Linux amd64 | 同一个解压目录启动两次。退出后离线，再启动复用原设备 ID，没有再次下载或注册。 | 输入 `y` 后返回 `Linux 6.8.0-124-generic x86_64`。 |

两端的设备配置权限均为 0600。第二次同时上线时网页 API 仍只有最初两条设备记录，第二次退出后二者均离线。服务保持运行。自动测试验证云端从登记文件恢复后可识别原设备，并用真实 Mac Runner 验证反复启动和再次确认。Windows 未实测。

## Intel Mac 下载包补齐

2026-12-11，腾讯云下载目录原先只部署了 macOS arm64 和 Linux amd64。2017 款 Intel Mac 选择 `darwin / amd64` 时返回 404。已编译并补齐 `runner-darwin-amd64`，Go 1.26.3、GOAMD64=v1，Mach-O 最低系统版本为 macOS 12.0。上传只替换下载目录中的对应文件，服务保持运行。

用公网网页登录并下载 `runner-darwin-amd64.zip`，确认响应成功、ZIP 完整、其中二进制的 SHA-256 与已部署构建一致，配置指向现有 `/personalagent` HTTPS 地址。2017 款 Mac 的运行和注册等待该设备验证。

## Runner 下载版本推荐

2026-12-11 已部署到 `https://boringmax.com/personalagent/`。下载区读取服务端可用构建清单，使用浏览器提供的系统类型、CPU 架构和系统版本推荐并预选匹配包。浏览器不提供芯片类型时保留手动选择，macOS 低于已发布安装包要求时显示提示。旧版浏览器标识中的 Intel 和 macOS 10.15 不作为现代 Mac 的芯片或版本依据。

真实 Apple Silicon Mac 的 Chromium 页面识别到 macOS 26.7.3，并预选 Apple 芯片。模拟 Intel macOS 13.7.8 的浏览器信息时自动选择 Intel 芯片，点击后 HTTP 下载成功，内容与云端 amd64 构建一致。模拟 Safari 隐藏芯片时，页面没有默认选择，显示在「关于本机」查芯片的提示。只列出当前服务端的三个可下载构建。Node 检测测试和 Mac Runner 冒烟测试通过。2017 款 MacBook 的网页识别和运行仍待该设备实测。

## 取消 Git 联合登录

2026-12-11 部署至 `https://boringmax.com/personalagent/`。Personal Agent 在本站校验用户名和加盐密码哈希，用户名与密码按用户要求设置为当前 Git 登录信息。浏览器仍使用会话 Cookie。服务端运行配置已移除 OAuth 设置，旧回调返回 HTTP 404。两边的密码变更独立。

公网浏览器用同一组账号信息登录，地址始终在 `boringmax.com/personalagent/`，设备状态自动连接，并通过下载按钮获取 Apple 芯片 Runner 包。未登录设备接口返回 HTTP 401。自动测试覆盖错误账号或密码、跨站登录与操作、尝试次数限制、授权 WebSocket、退出和本地免手填。

## Mac DMG 与长期注册凭证

2026-12-11 在现有腾讯云路径上线。macOS 下载默认返回 Apple 芯片或 Intel 芯片的 DMG，内含 Runner App 和「应用程序」快捷方式。App 在前台显示连接状态与每次请求，需按「允许一次」或「拒绝」。关闭窗口后设备离线。Mac 终端 ZIP 仍可通过 `?format=zip` 下载，Linux 和 Windows 采用 ZIP。

新签发的注册凭证无时限，也不消耗单次使用次数。服务端签名密钥从持久配置读取，正常服务重启继续验证同一包。Runner 首次注册后仍保存单独的设备身份，再启动时复用。变更前已失效的旧包需用新包替换。

两种架构的 DMG 均通过校验、挂载和应用签名验证。Chromium 使用的公网接口返回两份 DMG，下载内容与本机构建 SHA-256 一致。在本机 Apple 芯片 Mac 上用隔离服务实测了原生窗口连接、点击允许后回传、点击拒绝后得到拒绝状态，以及关闭后离线。模拟超过一天后同一注册凭证再次注册通过，云端也验证同一 DMG 凭证可连续通过校验。Intel 真机启动未实测。

本机没有可用的 Developer ID Application 身份。两个安装包是开发验证版，使用临时签名，未做 Apple 公证。

## Runner 工作区与完全访问模式

2026-12-11 已部署至 `https://boringmax.com/personalagent/`。使用 AgentScope 2.0.13、DeepSeek `deepseek-flash` 和 Go 1.26.3。Agent 按当前任务生成脚本，服务端检查唯一目标和设备当前的执行模式。两种模式均以 `~/.seven` 为工作目录，不使用 Docker。

| 验收 | 实测结果 |
| --- | --- |
| Mac arm64 当前工作区，真实 DeepSeek | Agent 在 `~/.seven` 创建测试文件、执行 `cat` 并把结果回传到网页 WebSocket。同一对话随后用新任务读取该文件，证明文件跨任务保留。 |
| 腾讯云 Linux amd64 当前工作区，真实 DeepSeek | Agent 在 `/home/ubuntu/.seven` 创建并验证文件。SSH 读取宿主机文件得到相同内容。 |
| 目标选择 | Mac 与 Linux 同时在线时，不指定设备的任务先返回目标确认提示，没有自动选第一台。明确指定设备名后只向目标设备投递。 |
| 完全访问：拒绝 | Mac Runner 展示完整脚本及本次随机确认码；输入拒绝后任务状态为 `denied`，工作区外的目标文件没有创建。 |
| 完全访问：批准 | 另一任务再次展示完整脚本；批准后整段脚本以当前 Mac 用户权限运行，工作区外文件写入成功并通过网页 API 回传。 |
| 完全访问：自动批准 | Runner 本机新增自动批准开关。腾讯云公网入口实测：真实 DeepSeek 生成脚本，Mac Runner 不等待确认直接执行并在工作区外写文件，网页收到结果。开关状态保存在本机并由 Runner 连接时上报，网页只能显示状态，不能修改。 |
| 工作区行为 | macOS Go 测试验证文件在下一任务可读，工作区内可运行已安装的 Node。脚本被取消或超时后会终止整个子进程组。 |
| 自动诊断 | Mac 返回 `Darwin 25.6.0 arm64`，Linux 返回 `Linux 6.8.0-124-generic x86_64`，均无需终端输入。 |
| 自动测试 | 9 项 Python 测试、Go 测试与 vet、Swift 类型检查、网页 Runner 推荐测试和完整 Mac 冒烟均通过。冒烟中的真实 DeepSeek 多次生成脚本；拒绝路径没有写文件，手动批准和自动批准路径均成功执行。单设备时模型传错设备 ID 的路由也由测试覆盖。 |
| 发布物 | 公网两份 Mac DMG 与 Linux ZIP 中的二进制 SHA-256 均与本机构建一致；两个 DMG 通过 `hdiutil verify` 和构建时签名校验。服务保持 `active`。 |

Mac 应用包含模式下拉框和「自动批准完全访问任务」复选框，两个选择都保存在本机并在切换时重启子 Runner。应用进程和原生 DMG 启动已验证；验收时本机处于锁屏状态，因此没有完成控件的视觉点击检查。终端版的同一模式、手动批准、拒绝和自动批准流程已真实测试。Intel Mac、Windows 和 Windows 完全访问模式尚未实机验证。DMG 仍是临时签名、未公证的开发构建。

后续修正：移除了自行加入的 Seatbelt、Landlock 和 Seccomp 限制。当前工作区现在只表示脚本默认在 `~/.seven` 启动，并使用当前用户已有的系统权限。完全访问模式的手动确认和本机自动批准保持不变。移除后重新验证了 Mac、Linux、手动批准和自动批准流程。
