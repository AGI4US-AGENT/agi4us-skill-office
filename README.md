# AGI4US Skill Office

AGI4US 的 Codex 插件与技能集合。结构对齐 `AGI4US/openai-plugins`：
插件放在 `plugins/<name>/`，每个插件有 `.codex-plugin/plugin.json` 清单，
技能放在插件内的 `skills/<skill-name>/SKILL.md`，统一由
`.agents/plugins/marketplace.json` 注册。

- 仓库：`https://gitea.type-typical.com:3433/AGI4US/agi4us-skill-office`
- 默认分支：`main`
- 本地工作副本：`/workspace/projects/agi4us-skill-office`

## 目录结构

```
.
├── .agents/plugins/marketplace.json          # 市场清单，新增插件必须在这里登记
├── plugins/
│   ├── camoufox-cli/
│   │   ├── .codex-plugin/plugin.json         # 插件清单（name/version/skills 路径）
│   │   └── skills/
│   │       └── camoufox-cli/
│   │           ├── SKILL.md                  # 技能说明（YAML frontmatter）
│   │           ├── agents/openai.yaml        # 展示名与一句话简介
│   │           └── scripts/                  # 可执行脚本，随技能一起分发
│   ├── made68-status-light/                  # 键盘 RGB 状态灯（.codex-plugin + hooks + scripts）
│   ├── agent-screen-monitor/                 # MSU2_MINI 小屏仪表盘（.codex-plugin + skills/msu2-album）
│   └── agi4us-dev/                           # AGI4US-DEV：Gitea MCP（.mcp.json + OAuth 2.1 + PKCE 浏览器授权）
├── LICENSE
└── README.md
```

## 当前收录

| 插件 | 技能 | 用途 | 关键依赖 |
|---|---|---|---|
| `camoufox-cli` | `camoufox-cli` | 用 Camoufox（Firefox 反检测内核）驱动 playwright-cli，抓强反爬站点 | `camoufox` 0.5.9、`@playwright/cli@0.1.22`（锁版本）、`maxminddb` + geoip mmdb |
| `made68-status-light` | —（hooks + 监视器） | 把 MADE68 PRO 键盘 RGB 灯变成 agent 任务状态灯（Windows / Linux） | `hidapi`（Windows 自动 pip 安装；Linux 用 `python3-hid`） |
| `agent-screen-monitor` | `msu2-album` | 把任务状态、审批提醒和用量显示到 MSU2_MINI 160×80 USB 小屏，并支持离线相册编排（Windows / Linux）；技能内置「财神」「2027 新年」两套可直接安装的竖版主题 | `pyserial`、`Pillow`（Windows 自动 pip 安装；Linux 用 `python3-serial`、`python3-pil`） |
| `agi4us-dev` | `agi4us-dev` | `AGI4US-DEV`：通过 OAuth 2.1 + PKCE 浏览器授权使用 Gitea MCP，操作仓库、文件、Issue、PR、Release、Actions 与组织资源 | Gitea 公开 OAuth 客户端 `gitea-mcp-remote`；自建部署见 `AGI4US/gitea-mcp-oauth` |

### agent-screen-monitor 内置主题

`plugins/agent-screen-monitor/skills/msu2-album/themes/` 带两套完整的离线相册包（80×160 竖置，
36 帧 × 100 ms = 3.6 秒循环，`portrait-cw`），技能说明要求代理在用户询问主题或想换屏幕图案时
默认列出并提示可以安装：

| id | 名称 | 预览 |
|---|---|---|
| `caishen` | 财神 · 招财进宝 | `themes/caishen/preview.gif` |
| `newyear-2027` | 2027 新年 · 红灯笼接力 | `themes/newyear-2027/preview.gif` |

```bash
python plugins/agent-screen-monitor/skills/msu2-album/themes.py list
python plugins/agent-screen-monitor/skills/msu2-album/themes.py install newyear-2027 --write --port COM4
```

写入会替换整段离线相册（Flash 页 0..3599），具体校验、下载队列与恢复说明见
`skills/msu2-album/SKILL.md` 与 `themes/README.md`。

### camoufox-cli 自带脚本

| 脚本 | 作用 |
|---|---|
| `scripts/cfox` | 主入口：`up / down / status` + 透传 playwright-cli 命令 + ref 别名重写 |
| `scripts/cfox_serve.py` | 调 `camoufox.server.launch_server()`，打印 ws 地址 |
| `scripts/cfox_refs.py` | aria 快照 → ref 别名表，失效时按 role+name 语义重定位 |
| `scripts/xhs/xhs_login.py` | 小红书扫码登录，成功后有 `storage_state` 落盘 |
| `scripts/xhs/xhs_use.sh` | 生成 `load_state.js` → up → goto → 注入 Cookie → reload → 回读登录判定 |
| `scripts/xhs/make_load_state.py` | `storage_state` → `load_state.js` 的转换器 |
| `scripts/xhs/xhs_open.py` | 独立进程打开页面并注入登录态（不走 cfox） |
| `scripts/xhs/xhs_state_from_profile.py` | 从 Firefox profile 的 `cookies.sqlite` 还原登录态 |
| `scripts/xhs/xhs_qr.py` | 把 `qr_live.txt` 里的二维码渲染成可扫码 PNG |

> 仓库**不含**任何真实 Cookie、`storage_state` 或 `load_state.js`。登录态一律本地生成，
> `.gitignore` 已排除 `storage_state*.json`。

### 设备插件（Linux 首次配置）

`made68-status-light` 和 `agent-screen-monitor` 同时支持 Windows 与 Linux（x86/x86_64）。
Linux 上装完插件后各运行一次安装脚本（安装依赖并写入 udev 规则），然后重新插拔设备：

```bash
sudo plugins/made68-status-light/scripts/setup_linux.sh
sudo plugins/agent-screen-monitor/scripts/setup_linux.sh
```

Windows 上继续使用插件内原有的 `.cmd` / `.bat` 脚本。

## 安装

**方式一：装插件**（推荐，能用上 marketplace 元数据）

```bash
git clone https://gitea.type-typical.com:3433/AGI4US/agi4us-skill-office.git
cp -r agi4us-skill-office/plugins/camoufox-cli ~/.codex/plugins/
cp -r agi4us-skill-office/plugins/agi4us-dev ~/.codex/plugins/
```

`agi4us-dev`（显示名与 MCP 服务器名 `AGI4US-DEV`）自带 `.mcp.json` 与 OAuth 配置，
安装后在 `/mcps` 选中 `AGI4US-DEV` 按 `i` 打开授权链接，在 Gitea 授权页勾选
只读 / 读写范围并完成授权即可。

**方式二：只装技能**

```bash
cp -r agi4us-skill-office/plugins/camoufox-cli/skills/camoufox-cli ~/.codex/skills/
chmod +x ~/.codex/skills/camoufox-cli/scripts/cfox
ln -sf ~/.codex/skills/camoufox-cli/scripts/cfox ~/.local/bin/cfox
```

技能自带脚本，运行时用 `CFOX_ROOT` 指向你的项目根（含 `node_modules/` 与 `.venv/`）。
各环境变量的默认值见技能内的「安装」一节。

## 新增一个技能

```bash
NEW=my-skill
mkdir -p plugins/$NEW/.codex-plugin plugins/$NEW/skills/$NEW/agents
$EDITOR plugins/$NEW/.codex-plugin/plugin.json     # name/version/description/skills
$EDITOR plugins/$NEW/skills/$NEW/SKILL.md          # frontmatter: name + description
$EDITOR plugins/$NEW/skills/$NEW/agents/openai.yaml
```

然后把它登记进 `.agents/plugins/marketplace.json` 的 `plugins` 数组：

```json
{
  "name": "my-skill",
  "source": { "source": "local", "path": "./plugins/my-skill" },
  "policy": { "installation": "AVAILABLE", "authentication": "ON_INSTALL" },
  "category": "Developer Tools"
}
```

一个插件可以带多个技能（`skills/` 下多个目录），共享同一份 `plugin.json` 与版本号；
技能之间没有耦合时，更推荐一个插件一个技能，方便独立升级。

## 脱敏规则（重要）

本仓库是公开仓库，提交前逐项检查：

| 禁止 | 替代写法 |
|---|---|
| 内部绝对路径（工作区、缓存、venv） | `$SKILL_DIR`、`$CFOX_ROOT` 这类变量 + 默认值说明 |
| 真实 Cookie 值、令牌、`storage_state`、`load_state.js` | 方法、流程、生成脚本可以进仓库；凭据由使用者本地生成，落进 `.gitignore` |
| 内网域名、端口、主机名 | `example.com` 或省略 |
| 真实业务数据、用户数据、病历、日志 | 构造的最小示例 |
| 未验证的性能数字（如某个缓存目录 700 MB） | 量级描述，或注明测量条件 |

原则：**公开的是可复用的方法与代码，不是某台机器的现场。**

## 版本与提交

- `plugin.json` 的 `version` 按 semver 走：用法不兼容升 MAJOR，新增能力升 MINOR，文档修正升 PATCH。
- 任何影响已发布插件的改动（代码修复、行为调整、清单变更）都必须同步升级该插件的 `version`，并与改动一起提交；不允许只改代码不升版号。
- 插件版本号需在所有清单位置保持同步：
  - `plugins/<name>/.codex-plugin/plugin.json`
  - `plugins/<name>/.claude-plugin/plugin.json`
  - `plugins/<name>/.claude-plugin/marketplace.json`
  - `plugins/<name>/.grok-plugin/marketplace.json`
  - `.agents/plugins/marketplace.json` 中该插件的条目
- 关键依赖版本锁必须写进 `SKILL.md`，并说明为什么锁（例：Playwright 协议 minor 不匹配会 428）。
- commit message 带范围：`skill(camoufox-cli): 修正 ref 别名重定位的 fallback`。
- 新增插件时同时更新 README 的「当前收录」表。

## 许可

本仓库代码与文档以 MIT 发布，见 `LICENSE`。第三方依赖各自遵循其许可证：
Camoufox 为 MPL-2.0，Playwright 为 Apache-2.0。
