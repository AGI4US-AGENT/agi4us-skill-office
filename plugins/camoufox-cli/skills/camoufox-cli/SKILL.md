---
name: camoufox-cli
description: >
  用 Camoufox（Firefox 反检测内核）驱动 playwright-cli 的浏览器自动化。
  适用于强反爬站点抓取、需要 Firefox 指纹与 geoip/humanize 的场景；
  命令语法与 playwright-cli 完全一致。
license: MIT
metadata:
  version: 0.1.0
  visibility: public
  surface: [codex]
---

# Camoufox × playwright-cli

Camoufox 的 CLI 只负责版本管理与启动 server，**没有** `goto` / `click` / `snapshot`。
本 skill 用 `camoufox.server.launch_server()` 暴露一个 Playwright websocket，
再用 `playwright-cli attach` 接上去，补齐交互层。

## 选型速查

| 场景 | 用什么 |
|---|---|
| 探索页面、让模型决定点哪里 | `cfox`（本 skill） |
| 批量抓取、固定流程、要并发 | 纯 Python `camoufox` API |
| 装 / 换 / 查内核版本 | `camoufox fetch` / `set` / `version` |
| 跑 `npx playwright test` | 不要用本链路（它需要 Chromium） |

一句话：**临时用 cfox，量产用 Python，装内核用 camoufox。**

## 安装

```bash
SKILL_DIR=~/.codex/skills/camoufox-cli      # 改成你的实际安装位置
chmod +x "$SKILL_DIR/scripts/cfox"
ln -sf "$SKILL_DIR/scripts/cfox" ~/.local/bin/cfox
```

运行时需要的环境变量（都有默认值，按你的项目布局覆盖即可）：

| 变量 | 默认 | 说明 |
|---|---|---|
| `CFOX_ROOT` | `$PWD` | 项目根，脚本据此找 `node_modules/.bin/playwright-cli` 与 `.venv/bin/python` |
| `CFOX_STATE` | `$CFOX_ROOT/.cfox` | websocket 地址、pid、ref 别名表的存放目录 |
| `CFOX_PYTHON` | `$CFOX_ROOT/.venv/bin/python` | 装了 `camoufox` 的 Python |
| `CFOX_PLAYWRIGHT_BIN` | `$CFOX_ROOT/node_modules/.bin/playwright-cli` | 锁定版本的那个 CLI |
| `CFOX_HOME` | root 下为 `/root`，否则 `$HOME` | 传给 Firefox 的 `HOME`，必须属于当前用户 |
| `XHS_STATE_DIR` | `$CFOX_ROOT/.cfox` | 登录态、二维码、日志的存放目录（不随仓库分发） |

## 用法

```bash
cfox up
cfox goto https://www.example.com
cfox snapshot                      # 得到 ref（形如 f2e22）
cfox fill f2e22 "query"
cfox press Enter
cfox eval "document.title"
cfox screenshot --filename=./shot.png
cfox status | down
```

除 `up / down / status` 外，其余参数原样透传给 playwright-cli。

## ref 别名层（语义重定位）

`cfox snapshot` 会把 aria 树解析成别名表，存到 `$CFOX_STATE/refs.json`：

```
e13  ->  {role: link, name: "Learn more", nth: 0}
```

- 写 `@e13` 或 `@f3e12` 都可以，cfox 会映射到当前 ref
- ref 失效（`Ref eN not found`）时，自动用
  `internal:role=<role>[name="<name>"i]` + `>> nth=N` 重新定位并重试一次
- 查看别名表：`python scripts/cfox_refs.py show $CFOX_STATE/refs.json`

限制：别名表对应**最近一次 snapshot**。跨页导航后表还是旧的，
语义重定位可能命中新页面里同 role+name 的元素 —— 导航后请重新 `snapshot`。

## 架构

```
cfox (bash)
  ├─ .venv/bin/python scripts/cfox_serve.py
  │     = camoufox.server.launch_server(headless, geoip, humanize, os=['windows'])
  │     -> 打印 ws://[::1]:PORT/<token>
  └─ node_modules/.bin/playwright-cli attach --endpoint <ws>
        -> 后续所有命令走这个 daemon
```

## 版本锁（关键）

Camoufox 0.5.9 的 Playwright server 协议是 **v1.64**，客户端必须同 minor，
否则 attach 报 `428 Precondition Required` 与 `Playwright version mismatch`。

- 已锁：`@playwright/cli@0.1.22`（依赖 playwright 1.64.0-alpha）
- 不要随手 `npm i @playwright/cli`，0.1.23+ 是 1.65/1.66，必挂
- 升级前先看 `camoufox version` 里 Playwright 那一行

## 环境要求

- `HOME` 必须可写**且属于当前用户**。Firefox 会直接拒绝启动，报
  `Firefox is unable to launch if the $HOME folder isn't owned by the current user`。
  以 root 运行时脚本自动用 `HOME=/root`；容器里 `/workspace` 属于普通用户时，
  别把 `HOME` 指到那里。
- `maxminddb` 与一套 geoip mmdb（`geoip=True` 每次启动都要读）
- 锁定的 `@playwright/cli`（见上）
- 不需要 Chromium，不需要 Xvfb

`PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1` 已写进脚本，防止 daemon 顺手下载内核。

## 已知现象

| 现象 | 说明 |
|---|---|
| `playwright-cli list` 显示 `browser-type: chrome` | 客户端对远端 server 的猜测，不准，实际是 Firefox |
| 首屏慢 5–6 秒 | `geoip=True` 每次启动要读约 100 MB 的 mmdb |
| `LeakWarning: Canvas and WebGL readback return random data` | 故意开着的指纹噪声，正常 |
| 界面语言跟随出口 IP | geoip 生效的自洽表现，不是 bug |
| `open` 报 `Chromium distribution chrome is not found` | 本链路不用 `open`，用 `cfox` 走 server |
| 每次运行重建约 20 KB 的 daemon 元数据 | 正常，不是浏览器本体 |

## 故障排查

```bash
cfox down                  # 停 server + 关浏览器
cfox up                    # 重新拉起
cat $CFOX_STATE/server.log # 看启动失败原因
cfox list                  # 确认 session 状态
```

## 带登录态的会话（小红书已验证）

扫码登录用独立的 `scripts/xhs/xhs_login.py`（自带浏览器，不占 cfox），成功后落盘
`storage_state`。复用登录态时**不要**用 `cfox state-load`，它和
`new_context(storage_state=…)` 都会踩 camoufox 的
`bypassServiceWorker` schema 错，统一改成 cookie 注入：

```bash
export CFOX_ROOT=$PWD
export XHS_STATE_DIR=$PWD/.cfox
scripts/xhs/xhs_use.sh                    # 生成 load_state.js → up → goto → run-code → reload → 回读
scripts/cfox run-code --filename=$XHS_STATE_DIR/load_state.js   # 或手工只注入
```

`load_state.js` **不在仓库里**，由 `scripts/xhs/make_load_state.py` 从
`xhs_state.json` 现场生成 —— 仓库只放生成器，不放任何真实 Cookie。

独立进程路径（不开 cfox）：`python scripts/xhs/xhs_open.py <url> --shot out.png`

判定登录成功的**唯一可靠信号**是侧边栏出现
`a[href*="/user/profile/"]`（页面自身 `/api/sns/web/v2/user/me` 返回 200
同义）。以下三个都是伪信号：

| 伪信号 | 真相 |
|---|---|
| 出现 `web_session` cookie | 游客也会下发 `0300…` 的 web_session |
| `/user/selfinfo` 返回 200 | 该接口对游客/手工 fetch 恒 500（缺 x-s 签名） |
| `window.__INITIAL_STATE__.user.loggedIn` | 当前版本该对象为空，永远 falsy |

二维码画在 canvas 上，`canvas_noise` 会把图毁成竖条纹，登录时
`xhs_login.py` 已用 `canvas_noise=False, i_know_what_im_doing=True`；
二维码过期时 `touch $XHS_STATE_DIR/refresh.flag` 触发刷新并重新发图。

兜底：登录器没来得及落盘就从 Firefox 临时 profile 的 `cookies.sqlite`
还原（该构建 cookie 明文存储）：

```bash
python scripts/xhs/xhs_state_from_profile.py <profile>/cookies.sqlite $XHS_STATE_DIR/xhs_state.json
```

二维码转成可扫码的大图：`python scripts/xhs/xhs_qr.py $XHS_STATE_DIR/qr_live.txt ./qr_out`

## 需要真实 canvas 像素时

Camoufox 默认给 canvas 读回加噪声。遇到依赖 canvas 实际像素的页面
（图表导出、canvas 渲染的二维码等）时，用独立启动方式关掉噪声：

```bash
CFOX_PLAIN_CANVAS=1 python scripts/cfox_serve.py
```

该开关对应 `canvas_noise=False, i_know_what_im_doing=True`，属于显式放弃
部分指纹保护，只在必要页面使用。
