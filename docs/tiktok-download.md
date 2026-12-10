# TikTok 下载双保险扩展

在 `production` 分支维护，兼容上游 `ParseHub 2.4.9`（`Parse_Hub_Bot v2.2.9`）。针对 TikTok 部分视频页面缺少 `bitrateInfo`、以及 `v16-webapp-prime*.tiktok.com` 强制校验会话 Cookie（`tt_chain_token`）导致下载返回 `HTTP 403` 的问题，提供实例级兜底而不修改第三方库安装目录。

## 行为

1. **`PlayAddrStruct` 地址兜底与多镜像回退**
   * 当上游 `video["bitrateInfo"]` / `video["bit_rate"]` 为空时，补充读取 `video["PlayAddrStruct"]`（以及 `playAddr` / `downloadAddr`）。
   * 按优先级排序去重：将免 Cookie 的 `www.tiktok.com/aweme/...` 放在主链接 `VideoRef.url`，其余 `v16-webapp-prime` / `v19-webapp-prime` 等镜像写入 `VideoRef.backup_urls`，供 `parsehub` 内置分段下载回退机制按序尝试。
   * 当 `bitrateInfo` 存在时，保留上游选出的最高画质码率，仅把同码率的其余镜像链接补充进 `backup_urls`，不降画质。
2. **透传服务端会话下载 Cookie**
   * `SessionTikTokWebCrawler` 在抓网页时仅记录服务端通过 `Set-Cookie` 下发的新鲜会话 Cookie（如 `tt_chain_token`、`ttwid`、`msToken`），若未收到新值则仅回退配置中的 `tt_chain_token`。
   * **不外传账号登录态 Cookie**（如 `sessionid`、`sid_tt`、`uid_tt`），且 `_cookie_header` 不出现在对象 `repr` 与常规日志中。
   * `SessionTikTokVideoParseResult._do_download` 在保留 `Referer` 与 `User-Agent` 的基础上附带该 `Cookie` 请求头，保证回退到 `v16-webapp-prime*.tiktok.com` 时同样可正常下载。
3. **图文帖子不变**
   * `/photo/` 与 `imagePost` 维持上游 `ImageParseResult` 行为不变。

## 接入与回退

* 实现独立放在 `extensions/tiktok_download.py`，并在 `services/parser.py` 创建 `ParseHub()` 后调用 `enable_tiktok_download_resilience(self.parser)`，仅替换当前实例的 `TikTokParser`，不修改全局注册表。
* 同步上游后运行 `pytest test/test_tiktok_download.py test/test_parser_retry.py test/test_instagram_cookie.py`（全部离线 Mock，不访问外网）。
* 如果上游 `parsehub` 后续原生补齐 `PlayAddrStruct` 兜底与下载会话 Cookie 透传，移除 `services/parser.py` 中的启用调用、删除 `extensions/tiktok_download.py` 与 `test/test_tiktok_download.py`（并同步清理 `test/test_parser_retry.py` 对应 stub）即可无缝回退。
