# made68-status-light — Agent 任务状态键盘灯

把 MelGeek MADE68 PRO 磁轴键盘的 RGB 灯光变成 Grok Build (agi4us) / Claude Code /
Codex CLI 的任务状态灯。不用回头盯屏幕,瞟一眼键盘就知道:agent 正在跑、
在等你确认、一轮刚完成,还是已经全部空闲。颜色、灯效、点亮区域全部可配置,
hook 可以直接下发状态并附带自定义颜色和区域。

配套项目:`agent-screen-monitor`——同样的状态检测,推到 160×80 USB 小屏上;
两个设备可共存,共用一套判定逻辑(姊妹仓库,上传后在这里互链)。

## 使用场景

- **多工具并行开发**:agi4us、Claude Code、Codex 同时开着,谁在跑、谁在等你
  一眼可见,不用逐个切换窗口。
- **长任务挂机**:让 agent 跑构建/测试/批量重构时去干别的,青色呼吸说明还在
  跑;变黄说明在等你确认;变绿说明一轮完成了。
- **专注时不被打断**:全键盘只在你需要介入时才变黄闪烁,其余时间保持安静。
- **低调模式**:只点两侧板 26 个灯(Zone: `sides`),状态灯存在但不抢眼。
- **下班即还原**:三个工具都关掉后,键盘 2-3 秒内自动回到 Hive 里保存的
  自己的灯效,不留任何痕迹。

## 状态灯效(默认配置)

| 状态 | 什么时候出现 | 灯效 |
|---|---|---|
| running | 任一工具正在推理或执行工具 | 青色呼吸 `#00d8ff`(2.4s 周期) |
| waiting | 有工具在等你确认(权限弹窗、计划审批) | 黄色闪烁 `#ffb300`(1Hz) |
| done | 一轮刚结束(running/waiting → idle) | 绿色闪烁 10 秒,然后回落 idle 转常亮 `#00ff5a` |
| idle | 会话还开着但都没在跑 | 绿色常亮 `#00ff5a` |
| error | 出错(仅 hook 下发) | 红色闪烁 `#ff2222` |
| offline | 三个工具都没有活跃会话 | **交还用户配色**:停止发包,键盘 2-3s 回到 Hive 保存的灯效 |

多工具同时活跃时取优先级最高的:**waiting > running > idle > offline**;
hook 下发的状态优先于一切,`--ttl` 过期后自动回落到检测到的状态。

### 审批状态由 hook 直接下发

权限弹窗出现时,会话日志是**静默**的 —— 从日志反推分不清"等你按回车"和
"命令正在跑",所以 waiting 不能靠猜。插件的 `hooks/hooks.json` 注册了:

| 事件 | 动作 |
|---|---|
| `PermissionRequest` | 写入 `~/.made68-status-light/pending.json`,立即转黄 |
| `Notification`(工具审批) | 同上;agi4us 没有 `PermissionRequest` 事件,工具审批只落在 notification 桶。auto / bypassPermissions 模式下这类通知是噪音,一律忽略 |
| `Notification`(提问 / elicitation) | 同上,且任何模式都点亮:提问弹窗不会被自动回答 |
| 计划审批 | agi4us 不发 hook 事件;watcher 读 `plan_mode.json` 的 `awaiting_plan_approval` 置 waiting,键盘同样闪黄 |
| `PreToolUse` / `PostToolUse` / `UserPromptSubmit` / `Stop` / `SessionEnd` | 清除该会话的条目 |

hook 命令统一写成 `python "${CLAUDE_PLUGIN_ROOT}/hooks/state_hook.py" set|clear`,
SessionStart 写成 `python "${CLAUDE_PLUGIN_ROOT}/scripts/launch.py"`:Claude Code
在 Windows 上用 Git Bash 执行 hook,直接调 `.cmd` 会报
`bash: line 1: .cmd: command not found`;python 形式在 cmd.exe / PowerShell /
Git Bash 下都能解析。

条目按 `session_id` 分开记录:两个会话同时等审批都算数,一个会话清除不会
误清另一个;每条自带 600s 过期,host 被杀也最多黄 10 分钟。
`pending.json` 同时写一份到 `~/.agent-screen-monitor/`,让键盘和小屏同步。

## 工作原理

键盘通过一个 raw HID 接口(usage_page `0xFF60` / usage `0x61`)接收 65 字节报文:
帧入口 3 包 + 每包 17 灯的 RGB 数据,带 CRC16-CCITT-FALSE 校验,共 285 个灯位:

```
 0 ─────────────── 254 │ 255-258 │ 259-271 │ 272-284
        键位区          │  前缘    │ 左侧板  │ 右侧板
```

帧是**暂态**的:停止发送约 2-3 秒后,键盘固件自动回到 Hive 里保存的灯效。
所以:

- 监视器以 5Hz 持续刷新保持状态色(每帧约 1.3KB,带宽可忽略);
- 想交还用户配色(如 offline 状态),停止发包即可,固件自己恢复;
- 工具退出/监视器崩溃/拔插 USB,键盘都会自动还原,无残留、无需恢复步骤。

数据来源全部只读(不改动 agent 的任何文件):agi4us 读
`~/.agi4us/active_sessions.json`、`logs/unified.jsonl`、
`sessions/<cwd>/<sid>/updates.jsonl`、`plan_mode.json`;Claude 读
`~/.claude/projects/*/*.jsonl`;Codex 读 `$CODEX_HOME/sessions/**/rollout-*.jsonl`。

## 环境要求

- Windows 10/11 或 Linux（x86/x86_64；Windows 提供 32/64 位 Python 均可），
  MelGeek MADE68 PRO / PRO+ / V2 系列磁轴键盘(协议相同,V2 见下方"致谢";
  其他型号只要暴露 `0xFF60/0x61` raw HID 接口即可尝试)
- Python 3.10+ 在 PATH 上;`hidapi` 缺失时插件启动脚本会自动 `pip install`
- **Linux 额外一步**:运行 `sudo ./scripts/setup_linux.sh` 安装 `python3-hid`
  并写入 udev 规则(`0416:0110`,授予当前登录用户 hidraw 访问权)。不装的话
  键盘节点只有 root 可写,监视器会一直报 `not found`/`Permission denied`
- Hive 驱动开着完全没问题:HID 接口共享打开,实测与 Hive 七个常驻服务并行零冲突

### 跨平台实现

同一份 Python 代码在 Windows 和 Linux 上运行,没有平台专用二进制:

| 能力 | Windows | Linux |
|---|---|---|
| 发现宿主进程 | Win32 `Toolhelp32Snapshot` + `QueryFullProcessImageName` | `/proc/<pid>/stat`、`exe`、`cmdline` |
| 脱离宿主常驻 | WMI `Win32_Process.Create`(跳出 Job Object) | `setsid`(`start_new_session`) |
| 键盘通道 | hidapi(`hid.dll`) | hidapi(hidraw) + udev 权限 |
| 单实例锁 | `msvcrt.locking` | `fcntl.flock` |
| hook 命令 | `python … \|\| python3 …`,cmd/Git Bash 通用 | 同左,`sh` 下自动落到 `python3` |

Linux 桌面用户还可以用 `systemd --user` 或桌面自启动运行 `scripts/run_light.sh`。

## 安装

先把本仓库推到 GitHub(或任意 git 托管),下面用 `<REPO>` 代表仓库地址。
安装后由各工具的 SessionStart hook 自动拉起监视器:**启动 agent 即亮灯**。

**Grok Build (agi4us)**:

```powershell
agi4us plugin marketplace add <REPO>
agi4us plugin install made68-status-light --trust
agi4us plugin enable made68-status-light
```

> agi4us 0.1.17 实测会加载插件的 `hooks/hooks.json`(`--debug` 日志里
> `loaded hooks hook_count=2`、`num_success=2`)。若你的 agi4us 版本不触发
> SessionStart 插件 hook,再在 `~/.agi4us/config.toml` 末尾加一段 user 层
> 兜底(路径指向插件安装副本,在 `~/.agi4us/installed-plugins/` 下找形如
> `c--users-…-made68-status-light-<hash>` 的目录):
>
> ```toml
> [[hooks.SessionStart.hooks]]
> type = "command"
> command = 'C:\Users\<你>\.agi4us\installed-plugins\<安装副本目录>\scripts\launch_light.cmd'
> timeout = 10
> ```
>
> Linux 上装完插件先跑一次 `sudo <安装副本目录>/scripts/setup_linux.sh`,兜底
> 命令写成:
>
> ```toml
> [[hooks.SessionStart]]
> hooks = [
>   { type = "command", command = 'python3 ~/.agi4us/installed-plugins/<安装副本目录>/scripts/launch.py', timeout = 10 },
> ]
> ```
>
> 插件 hook 与兜底共存幂等(单实例锁防重)。

**Claude Code**:

```powershell
claude plugin marketplace add <REPO>
claude plugin install made68-status-light@made68-light
```

**Codex**:

```powershell
codex plugin marketplace add <REPO>
codex plugin add made68-status-light@made68-light
```

> codex 的 `plugin add` 必须带 `@<marketplace>` 限定符。

卸载:`agi4us plugin uninstall made68-status-light --confirm`(claude/codex 同理)。
插件更新:agi4us 的本地安装是实拷贝,`agi4us plugin update` 只打印
"local symlink, already live" 并不会刷新,要 `plugin uninstall` +
`plugin install <目录> --trust` 重装;claude 直接读源文件夹(下次会话启动或
`/reload-plugins` 生效);codex 重跑 `codex plugin add made68-status-light@made68-light`
刷新缓存副本。改了 Python 代码或配置后,重启监视器(结束 pythonw 进程或重开会话)生效。

**手动安装(不用插件)**:克隆仓库后直接跑。Windows 双击 `scripts\run_light.cmd`
静默常驻;Linux 先执行一次 `sudo ./scripts/setup_linux.sh`,再用
`./scripts/run_light.sh` 前台运行(或 `nohup`/systemd 常驻):

```powershell
git clone <REPO>
cd made68-status-light
python main.py            # Windows
```

```sh
git clone <REPO>
cd made68-status-light
sudo ./scripts/setup_linux.sh
./scripts/run_light.sh    # Linux
```

## 使用说明

### 常用命令

Linux 上把下面的 `python` 换成 `python3`,或者用 `./scripts/run_light.sh`。

```powershell
python main.py                     # 常驻监视(单实例;设备不在线每 0.5-1s 重试扫描)
python main.py --test              # 依次演示各状态灯效,然后自动还原
python main.py --preview waiting   # 预览单个状态 5 秒
python main.py --once              # 渲染一帧后退出
python main.py --clear-state       # 清除 hook 下发的覆盖状态
python test_made68.py              # 协议层单元测试(48 项断言)
python test_watchers.py            # 状态检测单元测试(35 项断言)
python test_lifecycle.py           # 宿主生命周期/进程身份测试
python test_hooks.py               # hook 状态写入测试
```

### 配置参考

配置文件 `~/.made68-status-light/config.json`,首次运行自动从
`default_config.json` 生成:

```json
{
  "refresh_hz": 5.0,
  "poll_secs": 2.0,
  "brightness": 1.0,
  "zone": "all",
  "base_color": "#000000",
  "states": {
    "running": { "color": "#00d8ff", "effect": "breath" },
    "waiting": { "color": "#ffb300", "effect": "blink" },
    "done":    { "color": "#00ff5a", "effect": "blink", "ttl": 10 },
    "idle":    { "color": "#00ff5a", "effect": "static" },
    "error":   { "color": "#ff2222", "effect": "blink" },
    "offline": { "color": null }
  },
  "tools": { "AGI4US": true, "CLAUDE": true, "CODEX": true },
  "override_ttl": 60
}
```

| 键 | 说明 |
|---|---|
| `zone` | 点亮区域:预设 `all`(全键盘 285 灯)/ `keys`(键位区 0-254)/ `sides`(两侧板 259-284)/ `front`(前缘 255-258)/ `left` / `right`,或自定义区间如 `"259-271,272-284"` |
| `base_color` | 区域之外的底色(黑色=其余全灭) |
| `brightness` | 全局亮度系数 0.0-1.0 |
| `refresh_hz` | 刷新率;2-3 秒不发包键盘即回退,别低于 0.5 |
| `poll_secs` | 会话日志轮询间隔 |
| `states.<name>.color` | 十六进制 `#rrggbb`;**`null` 表示交还用户配色**(该状态停止发包,键盘回到 Hive 灯效) |
| `states.<name>.effect` | `static` / `breath` / `blink` |
| `states.<name>.zone` | 按状态覆盖区域(如 waiting 只闪侧板) |
| `states.<name>.ttl` | 过渡时长秒数(done 用) |
| `tools` | 按工具开关,如只想看 Claude:`{"CLAUDE": true, "AGI4US": false, "CODEX": false}` |
| `override_ttl` | hook 下发状态的默认保持时长(可被 `--ttl` 覆盖) |

### hook 下发状态(带自定义颜色和区域)

监视器运行时,hook / 命令行可以不经轮询直接切换状态,2 秒内生效:

```powershell
python main.py --set-state waiting --color ff8800 --zone sides --ttl 60
python main.py --set-state error --ttl 30
python main.py --clear-state
```

- `--color`:`#rrggbb` / `rrggbb` / `R,G,B`,不传则用配置里该状态的颜色
- `--zone`:预设名或区间,不传则用配置里该状态的区域
- `--ttl`:保持秒数,过期自动回落;不传用 `override_ttl`(60 秒)

挂到 Claude Code 的事件上,例如"需要确认时闪橙 60 秒"(`~/.claude/settings.json`):

```json
{
  "hooks": {
    "Notification": [
      { "hooks": [ { "type": "command",
                     "command": "python C:\\path\\to\\made68-status-light\\main.py --set-state waiting --ttl 60" } ] }
    ]
  }
}
```

agi4us / codex 的 hook 配置同理,把命令换成各自 config 里的对应事件即可。

## 常见问题

**键盘不亮 / 颜色一直是橙色?**
先看日志 `~/.made68-status-light/light.log`:有 `monitor start` 说明进程活着;
有 `push failed` 说明写 HID 失败。再确认设备在:
`python -c "from made68hid import find_raw_path; print(find_raw_path())"` 应打印
路径(键盘 raw HID 接口 `0xFF60/0x61` 不存在时抛异常)。设备刚拔插过的话等
1-2 秒,监视器每 0.5-1s 自动重试扫描。

**为什么键盘会自己变回橙色?**
原始帧是暂态的,固件在无帧 2-3 秒后自动回到 Hive 保存的灯效。这是特性:
offline 状态就是靠它交还你的配色;监视器退出/崩溃同样自动还原。

**Hive 驱动同时开着会冲突吗?**
不会。HID 接口支持共享打开,实测与 Hive 七个常驻服务并行、连续数万次写入
零失败。监视器以 5Hz 刷新,能压住 Hive 的重绘。

**为什么脱离启动,而不是 hook 直接拉起?**
hook 进程是宿主的子进程:Windows 上它在 Job Object 里,宿主退出时整棵进程树
被一起杀掉;Linux 上终端会话结束时子进程也会收到 SIGHUP。Windows 用 WMI
`Win32_Process.Create`、Linux 用 `setsid`,把监视器生在宿主的进程组之外变成
常驻守护:一个工具的会话结束它也活着,继续照看另外两个。之后每次启动 hook
再触发,单实例锁让重复启动变成一次空操作。

**Linux 报 `Permission denied` / 找不到键盘?**
先确认 `ls -l /dev/hidraw*` 的属主;执行过 `scripts/setup_linux.sh` 后需要
重新插拔键盘(或重新登录),udev 的 `uaccess` 才会给当前会话授权。也可以用
`python3 -c "import hid; [print(d) for d in hid.enumerate()]"` 查看接口是否
带 `usage_page=0xFF60, usage=0x61`。

**/hooks 里看不到这个 hook?**
agi4us 在会话启动时加载一次配置,中途装的插件/加的 hook 要重启会话才显示。
配置文件本身可以先验证:`~/.agi4us/config.toml` 里应有
`[[hooks.SessionStart.hooks]]` 段。0.1.17 还有个已知缺口:插件清单里声明的
hook 不会在会话启动时装配,需按上文加 user 层兜底。

**hook 下发的状态不生效?**
确认监视器在跑(它消费 `~/.made68-status-light/override.json`,监视器没跑
时文件会等到下次启动才消费)。确认状态名在配置的 `states` 里(或用 `done`)。
`--ttl` 过期后自动回落属正常行为。

**想只亮侧板 / 特定区域?**
配置里把 `zone` 改成 `sides`(或任意预设/区间),或临时用
`--set-state <name> --zone sides`。`base_color` 控制区域之外的底色。

**灯太亮 / 太暗?**
调 `brightness`(0.0-1.0),或把各状态的颜色整体调暗(如 `#007a8c`)。

**不用 MelGeek 键盘能用吗?**
协议依赖 `0xFF60/0x61` raw HID 接口和 285 灯位帧格式,目前验证过 MADE68 PRO+
(VID 0416/PID 0110)与 MADE68 V2(社区项目同款协议)。其他键盘需要先确认
接口与帧格式,欢迎按"协议附录"自行适配。

**多个监视器/多次启动会打架吗?**
单实例锁(`~/.made68-status-light/monitor.lock` + pid 存活检查)保证只有一个;
重复启动的实例直接退出。残留的死锁文件会被自动清理。

**改了配置不生效?**
配置在监视器启动时加载一次。改完结束 pythonw 进程(或重开会话)重启监视器;
或用 `--set-state` 临时验证颜色效果。

## 诊断

- 日志:`~/.made68-status-light/light.log`(512KB 窗口自动清理)——启动、
  状态切换、推送失败、override 下发都在这里
- 单实例锁:`~/.made68-status-light/monitor.lock`
- hook 覆盖状态:`~/.made68-status-light/override.json`(监视器消费后过期自删)
- 键盘灯效异常:拔插 USB 即恢复 Hive 配置;Hive 里重新应用灯效亦可

## 项目结构

```
made68-status-light/
├── main.py               # 监视循环、配置、CLI(--set-state/--test/--preview/--once)
├── made68hid.py          # raw HID 协议层:发现/报文/区域/灯效/自动重连
├── watchers/             # 状态检测(与 agent-screen-monitor 同源)
│   ├── base.py           #   AgentState 模型、增量 Tail、pid 存活
│   ├── grokbuild.py      #   agi4us:active_sessions/unified.jsonl/updates/plan_mode
│   ├── claudecode.py     #   Claude:projects/*.jsonl
│   └── codex.py          #   Codex:sessions/**/rollout-*.jsonl
├── default_config.json   # 首次运行的配置模板
├── hooks/hooks.json      # SessionStart/审批 hook(插件声明)
├── lifecycle.py          # 平台进程后端(Windows Win32 / Linux /proc)、单实例锁
├── scripts/
│   ├── launch.py         # hook 入口,平台无关;WMI(Windows)/ setsid(Linux)脱离拉起
│   ├── launch_light.cmd  # Windows cmd 入口,保留给 config.toml 兜底
│   ├── launch_light.sh   # Linux 入口
│   ├── run_light.cmd     # Windows:自动装 hidapi、pythonw 静默启动
│   ├── run_light.sh      # Linux:前台运行
│   └── setup_linux.sh    # Linux 依赖 + hidraw udev 规则(需 sudo)
├── test_made68.py        # 协议层单元测试
├── test_watchers.py      # 状态检测单元测试
└── test_lifecycle.py     # 宿主生命周期/进程身份测试
```

## 协议附录(供适配其他设备)

```
接口:raw HID,usage_page=0xFF60,usage=0x61(MADE68 PRO+ 在 MI_01)
报文:65 字节
  [0]     = 0x00          report id
  [1]     = 0x07|0x0F     prefix(0x07=帧开启,0x0F=控制)
  [2]     = command       0x86=帧数据,0x85/0x83=帧入口
  [3]     = len           payload 长度(≤56)
  [7:9]   = CRC16         CRC16-CCITT-FALSE(payload),little-endian
  [9:9+n] = payload
帧入口(3 包):
  (0x07, 0x86, 00 00 00 00 00 00)
  (0x0F, 0x85, 01)
  (0x0F, 0x83, 07)
帧数据(每包 17 灯,285 灯共 17 包):
  payload = start_hi, chunk_len, 0x00, start_lo, start_hi, RGB×17
特性:帧为暂态,固件在无帧约 2-3 秒后回退到存储灯效;
     连续刷新时数据包可单独重发(入口包无需逐帧重发)。
```

## 致谢与许可

- 灯光协议由社区项目
  [Bobboom0921/MelGeek-Reactive-RGB](https://github.com/Bobboom0921/MelGeek-Reactive-RGB)(GPLv3)
  逆向并在 MADE68 PRO+ 上实测验证;本仓库的协议实现基于该行为独立编写。
- 状态检测 watchers 与插件架构来自姊妹项目
  `agent-screen-monitor`(MSU2_MINI USB 小屏版,仓库见文首互链)。
- 许可自选(MIT / Apache-2.0 均可);若引用上面 GPLv3 项目的代码,请保持
  GPL 兼容许可。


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


A normal typed user follow-up now resolves/supersedes earlier async questions in
the same session, as well as the structured question reply path. App context
snapshots are excluded. This prevents an answered question from being replayed
as a permanent waiting state after restart.
