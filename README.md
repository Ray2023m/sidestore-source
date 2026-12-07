# My Personal IPA Source

一个使用 GitHub Actions 自动更新的个人 AltSource。目标客户端：AltStore / SideStore，以及支持 AltSource 的 LiveContainer 工作流。

## 设计原则

- **只保存上游直链**：`apps.json` 中的 `downloadURL` 指向 GitHub Release asset 或你配置的第三方 HTTPS 地址。
- **不托管 IPA 文件**：同步时会临时下载 IPA，读取 `Info.plist`，随后删除临时文件；不会把 IPA 提交到仓库或上传到 GitHub Release。
- **可审计**：配置在 `config/apps.json`，生成结果在仓库根目录 `apps.json`。
- **自动化**：每天 UTC 02:17 检查一次，也可以在 Actions 页面手动运行。

> 注意：上游直链的可用性、访问限制和下载速度由上游服务决定。若上游删除 Release、改动 URL、设置登录限制或防盗链，客户端可能无法下载。

## 1. 仓库设置

仓库已配置为 Public。请在 GitHub 仓库 Settings → Actions → General → Workflow permissions 中允许 Actions 写入仓库内容（Read and write permissions）。

软件源地址：
`https://raw.githubusercontent.com/Ray2023m/sidestore-source/main/apps.json`

## 2. 配置 GitHub Release 自动同步

已预置示例：`jxxghp/MoviePilot-App`，文件名规则只选择 iOS unsigned IPA，避免误选 Android APK 或 HarmonyOS HAP。

```json
{
  "enabled": true,
  "source": "github_release",
  "name": "应用显示名称",
  "developerName": "开发者",
  "repo": "owner/repository",
  "asset_patterns": [".*\\.ipa$"],
  "exclude_patterns": ["(?i).*debug.*\\.ipa$"],
  "iconURL": "https://example.com/icon.png",
  "localizedDescription": "应用简介"
}
```

- `repo` 是 GitHub 仓库的 `owner/repository`。
- 默认只考虑 `.ipa` 结尾的 Release 附件。
- `asset_patterns` / `exclude_patterns` 使用 Python 正则表达式，按附件文件名匹配。
- 多个 IPA 命中时，当前版本选择文件体积最大的匹配项；建议通过规则精确选中正确变体。
- 脚本读取 GitHub 最新正式 Release（`/releases/latest`），不读取预发布版本或草稿。

## 3. 配置第三方 IPA 直链

```json
{
  "enabled": true,
  "source": "direct_url",
  "name": "应用显示名称",
  "developerName": "开发者",
  "downloadURL": "https://downloads.example.com/app.ipa",
  "version": "1.2.3",
  "buildVersion": "123",
  "date": "2026-12-01T10:00:00Z",
  "iconURL": "https://example.com/icon.png",
  "localizedDescription": "应用简介"
}
```

- `downloadURL` 必须是可直接下载 IPA 的 HTTPS 地址，不能是网页介绍页、网盘分享页或需要交互登录的链接。
- `version`、`buildVersion`、`date` 可由你维护；不填写 version/buildVersion 时会尝试从 IPA 元数据读取。
- 直链条目每次运行都会检查并临时下载该 IPA，以提取元数据；建议只填写稳定、可直接访问的链接。

## 4. 运行和获取源地址

GitHub → Actions → **Update IPA source** → Run workflow。

成功后，将以下 URL 添加到 AltStore / SideStore 的 Sources：

```text
https://raw.githubusercontent.com/Ray2023m/sidestore-source/main/apps.json
```

LiveContainer 是否能直接导入该源，取决于你使用的版本和其导入入口；若客户端接受 AltSource URL，同样使用上述地址。

## 5. 更新频率与手动维护

- 默认每天 UTC 02:17 运行。
- 也支持 Actions 手动触发。
- 修改 `config/apps.json` 会触发一次更新。
- 若某个应用失败，工作流会失败并显示对应日志，避免把不完整结果当作成功更新。
- `apps.json` 只包含每个应用当前配置的最新版本。历史版本管理暂未启用。

## 6. 安全与合规

- 仅添加你有权下载、使用和分发链接的 IPA。公开链接不代表你拥有再分发授权。
- 不要把私密下载令牌、Cookie 或长期有效的签名 URL 写入公开仓库。
- GitHub Actions 日志会显示应用名称和错误信息；不要把敏感 URL 放进配置。
- 上游链接可能失效；本项目不会自动镜像或备份 IPA。
- 本项目读取 IPA 的 `Payload/*.app/Info.plist`。加密、损坏或结构特殊的 IPA 可能无法解析。
