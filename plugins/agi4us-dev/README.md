# AGI4US-DEV — Gitea MCP（OAuth 2.1 + PKCE 浏览器授权）

把 Gitea MCP 以 MCP 插件形式接入 agent：插件标识为 `agi4us-dev`，内置
`.mcp.json` 以服务器名 `AGI4US-DEV` 连接 `https://dev.agi4us.com:3433/mcp`，
使用已登记的公开 OAuth 客户端完成浏览器授权。SSH 远程 TUI 场景不需要本机浏览器
或 loopback 回调：授权链接可在任意浏览器打开，完成后复制回调地址粘贴回客户端即可。

## 插件内容

| 文件 | 作用 |
|---|---|
| `.mcp.json` | `AGI4US-DEV` HTTP MCP 服务器、公开 `client_id`、回调地址与 14 个细粒度 scope |
| `skills/agi4us-dev/SKILL.md` | 技能说明：授权流程、scope 含义、常用工具与排错 |
| `.codex-plugin/plugin.json` | Codex 插件清单（`skills` 与 `mcpServers` 指向插件内文件） |
| `.claude-plugin/plugin.json` | Claude Code 插件清单 |
| `.claude-plugin/marketplace.json` | 从插件目录直接安装的 marketplace 索引 |
| `.grok-plugin/marketplace.json` | Grok Build / agi4us 插件索引 |

## 安装

插件标识按插件规范为小写 `agi4us-dev`，展示名与 MCP 服务器名为 `AGI4US-DEV`。
在 agi4us / Grok Build 中（`agi4us-skill-office` 市场已添加时可直接安装）：

```bash
agi4us plugin marketplace add https://dev.agi4us.com:3433/AGI4US/agi4us-skill-office.git
agi4us plugin marketplace update agi4us-skill-office
agi4us plugin install agi4us-dev --trust
```

其他客户端沿用仓库的安装方式，把 `plugins/agi4us-dev` 复制到对应插件目录：

```bash
cp -r agi4us-skill-office/plugins/agi4us-dev ~/.codex/plugins/
```

安装后 `/mcps` 中会出现 `AGI4US-DEV`；本机已有 `[mcp_servers.AGI4US-DEV]` TOML
配置时仍以 TOML 为准。

## 授权流程

1. 在 agi4us TUI 打开 `/mcps`，选中 `AGI4US-DEV`，按 `i` 生成授权链接。
2. 在任意浏览器打开链接，登录 Gitea。
3. 在授权页按类别勾选本次需要的只读 / 读写权限（默认全选），点击授权。
4. 回调页显示 `code` 与 `state`，复制完整回调地址，粘贴回 TUI 提交。
5. token 保存在本机 `~/.agi4us/mcp_credentials.json`（权限 600），并带刷新 token。

回调页是静态页面，只显示当前浏览器里的授权码，不向第三方服务器转发；授权码
一次性、短时有效，并绑定 TUI 持有的 PKCE `code_verifier`。粘贴完成后可关闭标签页。

## 授权参数

`.mcp.json` 等价于以下 TOML 配置：

```toml
[mcp_servers.AGI4US-DEV]
url = "https://dev.agi4us.com:3433/mcp"
enabled = true

[mcp_servers.AGI4US-DEV.oauth]
client_id = "d0daec44-235e-4380-84e3-2fd5697f11a1"
redirect_uri = "https://dev.agi4us.com:3433/oauth/mcp/callback"
scopes = [
  "read:repository", "write:repository",
  "read:issue", "write:issue",
  "read:user", "write:user",
  "read:organization", "write:organization",
  "read:notification", "write:notification",
  "read:package", "write:package",
  "read:misc", "write:misc",
]
```

- 授权服务器：`https://dev.agi4us.com:3433`
- 机器可读元数据：`https://dev.agi4us.com:3433/.well-known/gitea-mcp-oauth.json`
- 回调页：`https://dev.agi4us.com:3433/oauth/mcp/callback`
- 客户端为 public client，无 `client_secret`；Gitea 不支持动态客户端注册，
  因此 `client_id` 必须随配置下发。
- 浏览器客户端也可使用 `.mcp.json` 中兼容的 `callback_url` 字段；具体字段名以
  客户端支持为准。

## 权限范围

| 类别 | 只读 | 读写 |
|---|---|---|
| repository | `read:repository` | `write:repository` |
| issue | `read:issue` | `write:issue` |
| user | `read:user` | `write:user` |
| organization | `read:organization` | `write:organization` |
| notification | `read:notification` | `write:notification` |
| package | `read:package` | `write:package` |
| misc | `read:misc` | `write:misc` |

客户端申请全部 14 个细粒度 scope 后，授权页才能逐项勾选；`write:*` 自动包含
同类别 `read:*`。Gitea 按提交的 scope 子集签发 token。

## 能力范围

MCP 端共 48 个工具，覆盖仓库、分支、标签、提交、文件、Issue、Pull Request 与
review、标签、里程碑、项目、Release、Wiki、Actions、Package、通知、组织与团队、
用户、搜索和时间追踪。常用调用与排错见 `skills/agi4us-dev/SKILL.md`。

## 自建 Gitea

自建实例需要部署同一套 OAuth 方案：创建 public OAuth2 应用（PKCE，无 secret），
安装授权范围选择模板 `templates/user/auth/grant.tmpl`，提供与 Gitea 同源的
静态回调页，并暴露 `/.well-known/oauth-protected-resource/mcp` 与
`/.well-known/gitea-mcp-oauth.json`。模板、回调页与元数据示例见
[`AGI4US/gitea-mcp-oauth`](https://dev.agi4us.com:3433/AGI4US/gitea-mcp-oauth)；
把本插件 `.mcp.json` 中的地址、`client_id` 与回调地址替换为自己的值即可。

## 脱敏

仓库不含任何 access token、refresh token、Cookie 或客户端密钥；`client_id`
是公开客户端标识，可以随客户端配置公开。
