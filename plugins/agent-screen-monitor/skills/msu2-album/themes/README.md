# MSU2_MINI 内置主题

两套可直接写入 MSU2_MINI 离线相册的成品主题：竖置 80×160，36 帧 × 100 ms = 3.6 秒循环，
方向 `portrait-cw`。每个主题目录里是完整的离线相册包（`manifest.json` + `album.rgb565`）
和一段 80×160 的 `preview.gif`。目录清单见 `index.json`。

| id | 名称 | 预览 | 画面 |
|---|---|---|---|
| `caishen` | 财神 · 招财进宝 | `caishen/preview.gif` | 红金财神捧金元宝：睁眼微笑 → 眨眼 → 单眼 wink 并微微举起元宝 → 眨眼 → 微笑。 |
| `newyear-2027` | 2027 新年 · 红灯笼接力 | `newyear-2027/preview.gif` | 红灯笼在牛、兔、马、羊四位 AGI4US 吉祥物之间接力；灯光化作 2026 并翻牌成 2027；夜空烟花盛放后金色溶解回牛。 |

## 使用

```text
python ../themes.py list
python ../themes.py verify all
python ../themes.py install caishen --write --port COM4
```

`install` 把主题的 `manifest.json` 交给上传队列（`upload_jobs.py submit`），随后用
`upload_jobs.py status <job-id>` 查询结果；写入会替换整段离线相册（Flash 页 0..3599，
921600 字节），需要用户确认后再加 `--write`。上传队列不可用时加 `--direct` 走
`album.py flash`。

## 新增主题

把 `album.py prepare` 生成的离线包（`manifest.json`、`album.rgb565`，可带 `preview.gif`）
放进 `themes/<id>/`，并在 `index.json` 的 `themes` 数组登记 `id`、`name`、`summary`、
`manifest`、`preview`、`sha256` 等字段，然后运行 `python ../themes.py verify all` 校验。
