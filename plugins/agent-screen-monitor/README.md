# agent-screen-monitor — Agent 任务状态小屏监视器

把一块 160×80 可编程 USB 小屏（MSU2_MINI）变成 Grok Build (agi4us) / Claude Code /
Codex CLI 的任务状态与用量仪表盘。全屏干别的事时，瞟一眼小屏就知道：当前哪个
agent 在跑、正在执行什么、是否在等你确认、这个会话烧了多少 token、订阅用了多少。

## 屏幕布局

三个 agent 不会同时占用屏幕，画面整个让给当前最重要的那个（等待确认 > 运行中 > 空闲）：

```
● AGI4US            运行中      ← 绿点闪烁=运行中；黄点=等你确认
run_terminal…                   ← 正在执行的工具 / 推理阶段 / 等:<工具名>
会话 68.37M · 514轮             ← 当前会话累计 token（输入+输出）与轮次
余¥53 ▓▓▓░░░ 54%        21:33  ← 订阅剩余额度进度条 + 时钟
```

- 第三排统计**当前正在运行的会话**：累计输入+输出 token 与轮次，新开对话自动
  清零重计；还没有会话数据时回退显示「今日」合计
- 底栏订阅用量来自服务端接口（60 秒轮询）：额度账号显示 `余¥X` + 剩余进度条
  + 百分比（颜色随剩余量变化：绿 >50%、黄 20–50%、红 ≤20%）；unlimited
  账号无额度概念，显示 `¥已用  累计token`（token 按 k/M/G/T 千进位）
- 焦点是 Codex 时，底栏改显 Codex 自己 OpenAI 账号的订阅限频余量：
  `GPT` + 进度条 + 百分比（数据来自本地 rollout 的 `rate_limits`，取最长的
  限频窗口；未读到数据时回退服务端额度）；其余 agent 聚焦时照常显示服务端额度
- 全部 agent 离线时变成时钟屏保：大号时间 + 今日总量 + 订阅剩余进度条
- 单实例锁：多工具共存一块屏；串口断连自动重连；长时间空闲自动保活，
  屏幕不会掉回出厂动画

### 审批面板（整屏变黄）

权限弹窗一出现，屏幕整块切成**黄底**，不再是一个小黑点：

```
审批                      Bash   ← 大号「审批」+ 被拦下的工具名
──────────────────────────────
等待你的确认
──────────────────────────────
余¥53 ▓▓░░░ 54%          21:33
```

这个状态不能靠日志反推：弹窗等待期间会话日志**一行都不写**，从日志看和
"命令正在执行"完全一样（这也正是之前等审批时显示「空闲/运行中」的原因）。
所以改由 hook 上报 —— `hooks/hooks.json`：

| 事件 | 动作 |
|---|---|
| `PermissionRequest` | 写入 `~/.agent-screen-monitor/pending.json`，1 秒内转黄 |
| `Notification`（`permission_prompt`） | 同上；agi4us 没有 `PermissionRequest` 事件，工具审批只落在 notification 桶。auto / bypassPermissions 模式下这类通知是噪音（每次工具调用都发、随后立刻自动放行），一律忽略 |
| `Notification`（`question` / elicitation） | 同上，且**任何模式**都点亮：提问弹窗不会被自动回答，`bypassPermissions` 也要黄 |
| 计划审批 | agi4us 走客户端 ext method，**不发 hook 事件**；由 `main.py` 读 `~/.agi4us/sessions/*/*/plan_mode.json` 的 `awaiting_plan_approval` 兜底，显示「审批 / 计划」 |
| `PreToolUse` / `PostToolUse` / `UserPromptSubmit` / `Stop` / `SessionEnd` | 清除该会话条目 |

hook 命令统一写成 `python "${CLAUDE_PLUGIN_ROOT}/hooks/state_hook.py" set|clear`，
SessionStart 写成 `python "${CLAUDE_PLUGIN_ROOT}/scripts/launch.py"`：Claude Code
在 Windows 上用 Git Bash 执行 hook，直接调 `.cmd` 会报
`bash: line 1: .cmd: command not found`；python 形式在 cmd.exe / PowerShell /
Git Bash 下都能解析。

条目按 `session_id` 记录，同时写一份到 `~/.made68-status-light/`，键盘与小屏
永远同步；每条 600s 自动过期，host 被杀也最多黄 10 分钟。

命令行也能手动验证（不接设备时配 `--preview` 看）：

```
python main.py --set-state waiting --detail Bash --ttl 30
python main.py --clear-state
```

## 数据来源（全部只读，不改动 agent 的任何文件）

| Agent | 来源 |
|---|---|
| Grok Build (agi4us) | `~/.agi4us/active_sessions.json`、`logs/unified.jsonl`（阶段+token）、`sessions/<cwd>/<sid>/updates.jsonl`（工具）、`plan_mode.json`（计划审批）；订阅用量：服务端 `/api/v1/credits/me`（凭据读本机 `~/.agi4us/auth.json`，源码不含服务器地址） |
| Claude Code | `~/.claude/projects/*/*.jsonl`（tool_use/tool_result/usage）；审批状态走 `PermissionRequest` hook |
| Codex CLI | `$CODEX_HOME/sessions/**/rollout-*.jsonl`（token_count、rate_limits、命令执行事件）；审批状态走 `PermissionRequest` hook（新版 rollout 不再写审批事件） |

用量游标（每个文件读到哪、会话累计、每日合计）持久化在
`~/.agent-screen-monitor/usage_state.json`，监视器重启不会重复计数。

## 环境要求

- Windows 10/11 或 Linux（x86/x86_64；小屏免驱，插 USB 即用），MSU2_MINI 160×80
  可编程 USB 小屏
- Python 3.10+ 在 PATH 上；`pyserial`、`Pillow` 缺失时插件启动脚本会自动 `pip install`
- **Linux 额外一步**：运行 `sudo ./scripts/setup_linux.sh` 安装 `python3-pil`、
  `python3-serial` 并写入 udev 规则（`1a86:fe0c`）。否则普通用户打不开
  `/dev/ttyACM0`，日志会显示 `Permission denied`
- Linux 需要中文字体：脚本会自动找 Noto CJK / 文泉驿，找不到时用
  `MSU2_FONT=/path/to/font.ttc` 指定；缺失时汉字会显示成方块

### 跨平台实现

同一份 Python 代码在 Windows 和 Linux 上运行，没有平台专用二进制：

| 能力 | Windows | Linux |
|---|---|---|
| 发现宿主进程 | Win32 `Toolhelp32Snapshot` + `QueryFullProcessImageName` | `/proc/<pid>/stat`、`exe`、`cmdline` |
| 脱离宿主常驻 | WMI `Win32_Process.Create`（跳出 Job Object） | `setsid`（`start_new_session`） |
| 小屏通道 | USB CDC 串口 `COMx` | `/dev/ttyACM0` |
| 单实例锁 | `msvcrt.locking` | `fcntl.flock` |
| 登录自启动 | Startup 目录 VBS | XDG autostart `.desktop` |
| 字体 | 微软雅黑 | Noto Sans CJK / 文泉驿 / fontconfig 查询 |
| hook 命令 | `python … \|\| python3 …`，cmd/Git Bash 通用 | 同左，`sh` 下自动落到 `python3` |

## 安装（按你使用的 agent 选一种）

先把本仓库推到 GitHub（或任意 git 托管），下面用
`<REPO>` 代表仓库地址，如 `https://github.com/<你的用户名>/agent-screen-monitor.git`。
安装后由各工具的 SessionStart hook 自动拉起监视器：启动 agent 即亮屏。

**Grok Build (agi4us)**：

```powershell
agi4us plugin marketplace add <REPO>
agi4us plugin install agent-screen-monitor --trust
agi4us plugin enable agent-screen-monitor
```

> agi4us 0.1.17 实测会加载插件的 `hooks/hooks.json`（`--debug` 日志里
> `loaded hooks hook_count=2`、`num_success=2`）。若你的 agi4us 版本不触发
> SessionStart 插件 hook，再在 `~/.agi4us/config.toml` 末尾加一段 user 层
> 兜底（路径指向插件安装副本，装完可在 `~/.agi4us/installed-plugins/` 下找到
> 形如 `c--users-…-agent-screen-monitor-<hash>` 的目录）：
>
> ```toml
> [[hooks.SessionStart]]
> hooks = [
>   { type = "command", command = 'C:\Users\<你>\.agi4us\installed-plugins\<安装副本目录>\scripts\launch_monitor.cmd', timeout = 10 },
> ]
> ```
>
> Linux 上先跑一次 `sudo <安装副本目录>/scripts/setup_linux.sh`，兜底命令写成
> `python3 ~/.agi4us/installed-plugins/<安装副本目录>/scripts/launch.py`。
>
> 插件 hook 与兜底共存幂等（单实例锁防重）。

**Claude Code**：

```powershell
claude plugin marketplace add <REPO>
claude plugin install agent-screen-monitor@agent-screen
```

**Codex**：

```powershell
codex plugin marketplace add <REPO>
codex plugin add agent-screen-monitor
```

卸载：`agi4us plugin uninstall agent-screen-monitor --confirm`（claude/codex 同理）。
更新插件后，在宿主下一次触发 SessionStart 时自动接管旧监视器，无需手动结束监视器进程。

## 手动运行（开发/调试）

Linux 上把 `python` 换成 `python3`，或用 `./scripts/run_monitor.sh`。

```powershell
git clone <REPO>
cd agent-screen-monitor

python main.py                    # 常驻监视（自动扫描串口，断连每 5s 重试）
python main.py --preview          # 无设备：tkinter 4 倍放大预览窗口
python main.py --once             # 推一帧到屏幕后退出
python main.py --selftest         # 屏幕绘图自检（色条/渐变/汉字）
python main.py --port COM4        # 指定串口（Linux：/dev/ttyACM0）
python main.py --install-startup  # 登录自启动（Windows VBS / Linux XDG）
start_monitor.bat                 # Windows：无窗口静默常驻（pythonw）
./scripts/run_monitor.sh          # Linux：前台运行
python test_watchers.py           # 单元测试（fixture 驱动，61 项断言）
```

- 单实例锁：`~/.agent-screen-monitor/monitor.lock`，重复启动自动退出
- 诊断日志：`~/.agent-screen-monitor/monitor.log`（串口收发/推送流量，
  512KB 窗口自动清理；连不上时先看这里）

## 已知注意事项

- 任何其他占用该 USB 串口的程序都会让监视器连不上（日志显示
  PermissionError），关掉占用者即可。Linux 上先用 `ls -l /dev/ttyACM0`
  确认当前用户有读写权限；`sudo ./scripts/setup_linux.sh` 后重新插拔设备。
- 用**本地路径**添加 marketplace 且路径含中文/空格时，agi4us 可能把路径写坏
  （ANSI 码页问题）；用 git URL 添加可彻底避开。
- Codex watcher 在没有 Codex 会话数据时显示 offline，跑过一次 Codex CLI
  即自动出现。


### Hook state reliability

Permission state updates use a per-directory OS file lock around the entire
read/modify/write and unique temporary files for atomic replacement. The monitor
only reads pending state. Both plugins may be installed together; upgrade both
and start a new host session once; the launcher replaces a verified older monitor.

Pending requests are scoped by session, turn and tool-call id, with an exact
(tool name, input) fingerprint fallback when PermissionRequest omits the id.
PreToolUse/PostToolUse clear only a matching request. If the host supplies no
usable identity, tool events conservatively leave the prompt pending until
Interrupt, Stop, SessionEnd, UserPromptSubmit or TTL expiry. Hosts that send two
identical requests without ids cannot distinguish those requests reliably.
Interrupt and SessionEnd handlers have a three-second timeout.

Failures return exit code 1 (not the policy-blocking code 2), write to stderr
and `hook_errors.log` in the monitor state directories. Detached startup and
pip errors go to `launch.log`; monitor stdout/stderr go to `monitor_process.log`.
A spawned PID is not a hardware readiness check; use `monitor.log` for device
connection/push errors. No hook approval decisions are returned.

After updating installed hook definitions, review and trust them again using
Codex's hook settings or CLI `/hooks`; restart the session to load new events.
Run `python test_hooks.py` for isolated regression tests without hardware.


### Codex permission and input prompts without hook events

The read-only Codex watcher also tracks explicit `request_permissions`,
`request_user_input`, `request_user_input_async` and `ask_user_question` rollout
calls. Code-mode `tools.request_permissions(...)` and synchronous input calls
are recognized after quoted strings and comments are removed. This supplements
PermissionRequest hooks for desktop permission dialogs that do not emit them.

A synchronous request clears on its matching call output. Async questions remain
waiting after the accepted result and across turn completion, until matching
question replies arrive (all question indexes), cancellation, or 30-minute
expiry. Other tools and sessions do not clear requests; waiting sessions take
priority over newer running sessions. Waiting state is saved with the tail
checkpoint so monitor restarts preserve outstanding async questions.

This is a compatibility fallback for observed rollout formats, not a stable
Codex event API. It cannot detect arbitrary prose questions or all third-party
MCP elicitation dialogs; code-mode async questions are not inferred. The next host SessionStart replaces older managed monitor code automatically. Test with `python test_interactions.py`.


### Follow the hooked host lifetime (Windows)

SessionStart registers the actual Codex, Claude Code, or Grok/agi4us process,
including PID, executable and process creation time. A chat/session ending does
not unregister the application. The monitor checks those identities every second
and exits after the last registered host process closes (subject to the current
USB operation/poll finishing). Multiple host processes share one monitor per
hardware device, protected by an OS file lock for the monitor's entire lifetime.

Codex desktop is preferred over its shared CLI daemon when there is a unique
matching desktop root. CLI-only hosts follow the outermost matching ancestor.
PID reuse is rejected. Unknown ancestry is diagnosed in launch.log rather than
silently creating a permanent background process. If several detached desktop
roots cannot be disambiguated, the matching ancestor is retained.

On the next SessionStart, the launcher compares a hash of installed monitor code.
It replaces an older instance only after verifying its Python executable, exact
main.py path and process creation time. It never stops unrelated Python apps.
This also migrates an old always-running instance on the next host startup.
Normal hook-launched instances no longer need the manual restart helper.

Explicit manual main.py/preview runs remain manual. Startup/shutdown errors are
logged; unreadable owner records are retried rather than treated as proof that a
host exited. `python test_lifecycle.py` tests multi-host ownership, PID reuse,
verified upgrades, host discovery and actual child-process termination.


### Two functions: native offline album and online status

The `msu2-album` plugin skill designs artwork for the actual 160x80 RGB565 screen.
`album.py prepare` crops/pads source images, produces a 36-frame offline bundle
(A0..A35), contact sheet and integrity manifest. The device plays those frames at
100 ms/frame (3.6-second loop). A single source image fills every frame; fewer
than 36 sources are held in contiguous groups. The `photo` profile instead writes
the vendor's separate single-photo page.

```
python album.py prepare artwork.png --output album-bundle --profile offline
python album.py plan album-bundle/manifest.json
python album.py flash album-bundle/manifest.json --port COM4 --write
```

Offline animation occupies pages 0..3599 (921600 bytes); the single photo occupies
3926..4025 (25600 bytes). The tool does not write fonts, clock background or other
partitions. `flash` replaces the selected existing pictures, without backing them
up. It requires the explicit `--write` option and verifies four bytes per page by
default. `--verify full` performs full byte readback and can be slow. The writer
requests serial release through a process-bound maintenance lease, waits for the
monitor acknowledgement, then resumes the monitor after releasing the lease.
The screen is reserved for programming during this operation, so live status
cannot simultaneously own the serial link.

Online status remains the normal hook-controlled behavior, including full-screen
yellow approval/input prompts. With hosts closed and serial released, the device
can play its native stored animation independently. No host slideshow is needed.

Intermittent loss of drawing replies is logged with the actual RX bytes. Firmware
hello-only replies indicate loss of the host drawing session, not proof of a
software-requested album switch. Subscription requests now run in a background
thread; failed serial links close immediately before reconnecting; reconnecting
can pair without waiting for another hello; the monitor repaints fully at least
every ten seconds. These target demonstrated stalls and recovery delays; a long
hardware soak is still needed to establish that spontaneous resets are gone.

Protocol sources: the locally supplied MSU2 development guide, sections 4/5/Flash,
and the vendor V1.6 demo's Write_Flash_Page_fast, Erase_Flash_page,
Read_Flash_byte and device-1 state machine (offline at page 0; photo at 3926).
Tests emulate serial and Flash; no test erases or programs the physical device.


#### Uploaded photos, GIFs and portrait animation

`prepare` accepts photos, GIF/APNG/animated WebP, or a naturally sorted directory
of PNG/JPEG/BMP/WebP frames. Animated inputs preserve relative frame durations
while resampling the full clip to the firmware's fixed 36x100ms loop. A photo
profile accepts one static image; use offline for a repeating photo or animation.

```
python album.py prepare input.gif --output portrait-bundle --orientation portrait-cw
python album.py prepare frames-folder --output sequence-bundle
python album.py flash portrait-bundle/manifest.json --port COM4 --write
```

`portrait-cw` means the physical screen is turned clockwise: artwork is 80x160,
then encoded counterclockwise into the 160x80 framebuffer. `portrait-ccw` is the
opposite. `preview.gif`, `preview-XX.png` and the contact sheet stay upright;
`AX.png` and RGB565 represent the actual device storage. Manifests record both
physical and visible dimensions. Desktop sandbox COM access may require running
the same uploader locally; an access denial is not a successful upload.


#### Automatic upload through the host hook

Use the native upload queue instead of opening COM from the sandboxed agent shell:

```
python upload_jobs.py submit bundle/manifest.json --port COM4 --write
python upload_jobs.py status <returned-job-id>
```

A normal PreToolUse/PostToolUse hook dispatches a detached host-context worker.
It validates the fixed request schema and exact manifest/payload hashes, claims
one pending job, obtains the existing monitor's serial-release acknowledgement,
programs the album and performs readback, then restores monitoring by releasing
the maintenance lease. No user-run batch file or monitor restart is required for
this path when the maintenance-capable monitor is already running.

Jobs and progress live under ~/.agent-screen-monitor/uploads. Inspect success,
error and the per-job log; queued/running is not success. Only album programming
is supported; requests cannot carry shell commands or other executable actions.
Expired/changed requests are rejected. Interrupted/failed writes never retry an
erase automatically. The direct flash command remains available for diagnostics.


A normal typed user follow-up now resolves/supersedes earlier async questions in
the same session, as well as the structured question reply path. App context
snapshots are excluded. This prevents an answered question from being replayed
as a permanent waiting state after restart.
