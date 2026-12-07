# My Personal IPA Source

个人 IPA 软件源，使用 GitHub Actions 自动同步上游 Release。

## 软件源地址

`https://raw.githubusercontent.com/Ray2023m/sidestore-source/main/apps.json`

将以上地址添加到支持 AltSource 的客户端即可。

## 自动更新

- 每天 UTC 02:17 自动检查更新。
- 支持在 GitHub Actions 页面手动运行。
- 修改 `config/apps.json` 后会自动触发更新。
- 自动读取 IPA 元数据并更新 `apps.json`，保留可用的历史版本。

## 添加应用

编辑 `config/apps.json`，按现有条目的格式添加应用信息，包括仓库地址、IPA 文件匹配规则和图标地址。

目前支持 GitHub Release 和第三方 IPA 直链。软件源只保存下载链接和应用信息，不托管 IPA 文件。

## 注意

- 上游 IPA 需要自行签名后安装。
- 下载速度和链接可用性取决于上游服务。
- 请确保添加的应用及下载链接符合相关授权要求。
