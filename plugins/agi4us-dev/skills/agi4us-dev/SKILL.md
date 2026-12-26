---
name: agi4us-dev
description: 使用 AGI4US-DEV（Gitea MCP）操作 Gitea 仓库、文件、Issue、Pull Request、Release、Actions、Package、通知与组织/团队。适用于查询或修改 Gitea 上的项目与协作数据，以及通过 OAuth 2.1 + PKCE 浏览器流程完成授权。
license: MIT
metadata:
  version: 1.0.1
  visibility: public
  surface: [codex]
---

# AGI4US-DEV（Gitea MCP）

插件（标识 `agi4us-dev`）内置名为 `AGI4US-DEV` 的 MCP 服务器与 OAuth 2.1 + PKCE
公开客户端，安装后即可在 agi4us / Grok Build / Claude Code / Codex 中使用 Gitea
的仓库与协作能力。

| 项目 | 值 |
| --- | --- |
| MCP 服务器名 | `AGI4US-DEV` |
| MCP 端点 | `https://dev.agi4us.com:3433/mcp` |
| 授权服务器 | `https://dev.agi4us.com:3433` |
| 公开客户端 | `client_id = d0daec44-235e-4380-84e3-2fd5697f11a1`（public，无 secret） |
| PKCE | `S256` |
| 默认回调 | `http://127.0.0.1:6274/callback`（本机回环，自动完成） |
| 公网回调页 | `https://dev.agi4us.com:3433/oauth/mcp/callback`（备选，手动复制） |
| 元数据 | `https://dev.agi4us.com:3433/.well-known/gitea-mcp-oauth.json` |
| 自建方案 | `https://dev.agi4us.com:3433/AGI4US/gitea-mcp-oauth` |

## 首次授权

Gitea 不支持动态客户端注册（DCR），必须使用上面已登记的 `client_id`；
`.mcp.json` 已经写好授权参数，直接触发授权即可。

1. 在 agi4us TUI 打开 `/mcps`，选中 `AGI4US-DEV`，按 `i`。
2. 打开界面给出的授权链接（SSH 远程会话也能在任意浏览器打开）。
3. 登录 Gitea，在授权页按类别勾选本次需要的只读 / 读写权限，点击授权。
4. Gitea 重定向到本机回调地址 `http://127.0.0.1:6274/callback`：
   - TUI 与浏览器在同一台电脑时，TUI 本地回调监听直接接收授权码并自动完成，无需复制粘贴。
   - SSH 远程会话可用 `ssh -L 6274:127.0.0.1:6274 <服务器>` 转发端口后再授权；也可把地址栏里的完整回调 URL 复制回 TUI 提交。
5. TUI 完成换取 token 与持久化：token 保存在 `~/.agi4us/mcp_credentials.json`
   （权限 600），并带刷新 token。

补充：

- 已经授权时按 `i` 可能先尝试刷新 token；清空本机 token 后需要重启 TUI 才会重新走浏览器授权。
- 其他客户端若不识别 `.mcp.json` 的 `oauth` 块，可把服务器名 `AGI4US-DEV`、`client_id`、
  `redirect_uri` 与 `scopes` 写进客户端自己的 MCP/OAuth 配置，字段含义见本插件 `README.md`。
- 不要将 token、回调页里的 code 或本机凭据文件内容写入仓库、Issue 或聊天。

## 授权范围

`read:*` 只读，`write:*` 同时包含对应读能力。勾选 `write:*` 会自动勾选同类别
`read:*`；取消 `read:*` 会同时取消同类别 `write:*`。

| 类别 | 只读 | 读写 | 覆盖内容 |
| --- | --- | --- | --- |
| repository | `read:repository` | `write:repository` | 仓库、分支、标签、提交、文件、分支保护 |
| issue | `read:issue` | `write:issue` | Issue、评论、标签分配、依赖、附件 |
| user | `read:user` | `write:user` | 当前用户与用户信息 |
| organization | `read:organization` | `write:organization` | 组织、成员、团队 |
| notification | `read:notification` | `write:notification` | 通知列表与已读 |
| package | `read:package` | `write:package` | 包仓库列表与版本 |
| misc | `read:misc` | `write:misc` | 其他附属能力（项目、时间追踪等） |

只申请需要的范围；缺少写权限时写工具会返回 403，需要重新授权并勾选对应 `write:*`。

## 常用工具

大多数工具以 `method` 参数选择具体操作；先用工具返回的 input schema 确认字段。

| 场景 | 工具示例 |
| --- | --- |
| 列出组织仓库 | `repo_read(method="list_org_repos", org="AGI4US")` |
| 查看仓库信息 | `repo_read(method="get", owner="AGI4US", repo="agi4us-skill-office")` |
| 读文件 / 列目录 / 看树 | `get_file_contents`, `get_dir_contents`, `get_repository_tree` |
| 创建或修改文件 | `create_or_update_file`（`owner` / `repo` / `path` / `branch_name` / `message` / `content` 或 `edits`），删除用 `delete_file` |
| Issue | `list_issues`, `search_issues`, `issue_read(method="get", ...)`, `issue_write(method="create", ...)` |
| Pull Request | `list_pull_requests`, `pull_request_read`, `pull_request_write`, `pull_request_review_write` |
| 标签 / 里程碑 / 项目 | `label_read/write`, `milestone_read/write`, `project_read/write` |
| Release / Wiki | `release_read/write`, `wiki_read/write` |
| Actions | `actions_config_read/write`, `actions_run_read/write` |
| 包 / 通知 | `package_read/write`, `notification_read/write` |
| 组织与用户 | `get_me`, `get_user_orgs`, `create_organization`, `search_org_teams`, `search_users`, `search_repos` |
| 时间追踪 / 版本 | `timetracking_read/write`, `get_gitea_mcp_server_version` |

仓库、分支、提交、标签也各有 `*_read` / `*_write`（如 `branch_read(method=...)`、
`commit_read`、`commit_write`、`tag_read`、`tag_write`）。

## 排错

- **401 / 未授权**：token 缺失、过期或已撤销。到 `/mcps` 选中 `AGI4US-DEV` 按 `i` 重新授权；
  如刚删除本机 token，先退出并重启 TUI。
- **403 / 权限不足**：当前 token 的 scope 不含所需 `read:*` 或 `write:*`，重新授权并勾选对应范围。
- **本机已有 TOML 配置**：`~/.agi4us/config.toml` 中 `[mcp_servers.AGI4US-DEV]` 的优先级高于插件
  `.mcp.json`；改配置后需要新会话或重启 TUI。
- **自建 Gitea**：参照 `AGI4US/gitea-mcp-oauth` 部署授权页模板、回调页与元数据，登记回环回调地址，再把
  `.mcp.json` 里的 URL、`client_id`、回调地址改成自己的实例。
