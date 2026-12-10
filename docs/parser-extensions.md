# Production 解析扩展维护说明

自定义功能在 `production` 维护，`main` 用于追踪上游。当前先保持以下策略，边使用边观察，
不增加新的解析后端、代理或跨机器人调用。

| 平台 | 当前策略 | 实现与详细说明 |
| --- | --- | --- |
| Instagram | 配置了 Cookie 时优先使用；未配置时保持匿名流程 | `extensions/instagram_cookie.py`；[详细说明](instagram-cookie.md) |
| TikTok | 补齐 `PlayAddrStruct` 兜底与多镜像回退，并透传服务端会话下载 Cookie（如 `tt_chain_token`） | `extensions/tiktok_download.py`；[详细说明](tiktok-download.md) |
| YouTube | 保持上游现有实现与配置，本轮没有修改 | 无额外扩展 |

## 接入点与更新检查

两个扩展在 `services/parser.py` 创建 `ParseHub()` 后启用；扩展不修改 ParseHub 安装目录、全局解析器注册表或 Cookie 文件；依赖版本随上游同步升级。

同步上游后：

1. 确认 `services/parser.py` 中的两个实例扩展启用调用仍保留。
2. 在项目依赖环境中运行 `python -m pytest`；测试使用虚构 Cookie 和模拟响应，不访问平台。
3. 重点检查首个 Instagram 请求携带 Cookie、TikTok 无 `bitrateInfo` 时的 `PlayAddrStruct` 回退与会话下载 Cookie 透传。
4. 如果上游已修复相同问题，评估移除对应扩展，避免长期叠加重复逻辑。

## 观察口径

- 请求统计的成功表示机器人完成该次处理，包含缓存命中，不等同于实时解析成功率。
- 可用 `/jxjx <链接>` 绕过缓存做少量人工测试；不建议对失败链接连续高频重发。
- 当前 INFO 日志可核对请求、最终失败和 Bot 外层重试；TikTok 双路径失败包含 `web` / `app` 各自原因。
  这些日志仍不能用于精确统计所有内部 HTTP 请求，包括短链重定向。
- 分别观察成功率、完整交付耗时及错误类别；不要仅凭 HTTP 200 或一次成功判断 Cookie 永久有效。

## 上游同步记录

- 2026-12-10：`main` 快进至 Bot `v2.2.9`（`ac0a1d0`），合入 `production`；锁定的 ParseHub 升级为 `2.4.9`（含 Bilibili CDN 兼容、知乎独立回答、小红书/RedNote 路径修复与 Instagram 分享短链修复）。
  同日新增 `extensions/tiktok_download.py`，解决部分 TikTok 视频无 `bitrateInfo` 时落入 `v16-webapp-prime` 缺少会话 Cookie 返回 `HTTP 403` 的问题，并退役过时的 `docs/tiktok-web.md`。
- 2026-11-28：`main` 快进至 Bot `47e3568`，合入 `production`；升级 `kurigram` 至 `2.2.28`、`parsehub` 至 `2.4.4`。
- 2026-11-19：`main` 快进至 Bot `464597a`，合入 `production`；升级 `kurigram` 至 `2.2.27`、`parsehub` 至 `2.4.3`，随上游移除 `Watchdog` 并保留本地 `setup_loop_exception_handler`（迁移测试至 `test/test_loop_exception.py`）。
- 2026-10-11：`main` 快进至 Bot `df4e840`，合入 `production`；锁定的 ParseHub 升级为 `2.3.3`。
  保留 Cookie 文件来源、Instagram/TikTok 扩展、独立统计、会话恢复及品牌文案。
  仅完成代码合并，不部署、不推送；冲突及上线注意事项见 [同步记录](upstream-sync-2026-10-11.md)。
- 2026-10-11：本地 TikTok 扩展补充 `/t/` 短链，视频网页与 App 各一次请求，
  保留双路径错误并在 HTTP 429 时停止；Bot 外层最多一次代理、一次直连。
  仅部署本次两个运行文件，不更新上游版本、其他平台或 Cookie 配置。
- 2026-09-19：同步 Bot `v2.1.16`，锁定的 ParseHub 从 `2.2.3` 更新到 `2.2.4`。
  本次平台代码更新为小红书短链与网页请求补充 `Accept` 请求头；Instagram、TikTok、YouTube
  的上游解析代码未变，两个本地扩展保持原样。其余变化为上游锁文件中的依赖版本更新。
