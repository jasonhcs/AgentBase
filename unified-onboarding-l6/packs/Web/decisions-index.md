# Craft Web · 关键架构决策与演进索引（ADR 浓缩）

> `last_verified_commit`: `7abe640f4d9bddef81de1808ae5869f8c291b869`
> 当前装配核查 · 会话入口 SubmitTurn `backend/app/chathost/internal/bff/chat_service.go:216`。历史动机仍须另查规范与变更记录。
> 每条格式：**结论 | 原因 | 禁止重踩的废案 / 回撤教训 | 生效范围**

| ID | 结论 | 原因 | 禁重踩 / 历史教训 | 生效范围 |
|---|---|---|---|---|
| **ADR-01** | `chathost` 为纯 Go 无状态 BFF，执行内核下沉至 CodingAgent `forge-agent` + AGS 容器沙箱 + COS V2 CAS | 去 CFS 依赖、解耦模型循环与 Web 发布节奏、支持多副本水平扩缩 | 严禁重新引入 CFS 挂载、本地 `agent-cli` 子进程或进程态会话粘滞 | `backend/app/chathost`、`version_service` |
| **ADR-02** | 仅维护 `js2d` 与 `js3d`（含 JS 联机 DS `js-ds-shell`），UE / Godot 废弃停维 | 收敛引擎维护面与工具链成本 | 严禁给 UE / Godot 扩展新功能（仅保留历史只读兼容） | 全仓 |
| **ADR-03** | 跨仓接口/字段/错误码变更强制 N / N-1 两段式兼容 | CodingAgent 与 Web 独立部署发布，存在双版本并存窗口 | 禁止一步式删字段/改路由/改错误码语义 | `chathost` / `proto/{points,moderation,inspiration}` / `/internal/forge-toolbox/*` |
| **ADR-04** | Web 聊天协议走纯 JSON HTTP/SSE，不走 proto | 前端直连与流式续传友好，避免严格 protobuf 解码丢扩展字段 | 严禁在 `DisallowUnknownFields` 路径直接解 protobuf `Attachment`（Check 2 强制） | `chathost`、`frontend/src/api/stream.ts` |
| **ADR-05** | `app/aigc` 与 `app/gamestate` 保持单副本部署 | AIGC 并发槽/模型池为进程内锁；gamestate 为纯内存 64 分片时长段 | 未将状态外置 Redis/DB 前，严禁水平扩容副本数 | 部署 / `.ci/` / K8s |
| **ADR-06** | 预览隔离采用 Gateway `previewproxy` 4h 票据 + 不透明 `CSP: sandbox` + 删 Cookie | 隔离玩家/AI 生成代码与主站登录态，防 XSS 窃取凭证 | 静态 COS 与动态沙箱分离；曾于 `fd0cc1c06` 回撤“迁移共享 AGS 预览并隔离聊天程序网络” | `gateway/internal/previewproxy`、`chathost` |
| **ADR-07** | `ops` 与主站同工程但隔离 `ops/api`（禁引主站 `stores/`/`composables/`），RTX 控件用 Vue 2.7.16 别名隔离 | 复用登录与纯展示组件（`Model3DViewer`/`AnnouncementDialog`）同时隔离权限边界与老控件依赖 | 严禁 `ops/api` 直引主站 Store；严禁让 `vue2` 别名波及主工程 | `frontend/src/ops/`、`frontend/rtxSelectAliases.ts` |
| **ADR-08** | `xlsx`（dev/build）与 `three`（prod）外置自有 CDN；工具页跨源桥接严验 origin + source + epoch | 规避 `xlsx` CVE-2023-30533、控制包体积、防跨源工具 iframe 伪造填入 | 旧主站包资源接口已退化 410 纯文本；禁止从主站执行上传包脚本 | `frontend/vite.config.ts`、`frontend/src/utils/craftHostBridge.ts` |
| **ADR-09** | 防沉迷 G/M 引入 `user_session` 用户级合并策略（`legacy` 默认，配置热更切换） | 解决多标签页重复 `judgeLogin`/`11` 上报与时长双算问题 | `410dab617` 持续加固锁 token/重试/宵禁（但 M 侧等锁与 `11` 失败重试仍有残留缺口，见 `hotspots-and-risks.md`） | `biz/service/{play,minor}_user_session.go` |
| **ADR-10** | 在 `master` 最近 1,000 次提交内发生 **7 次显式 Revert**，涉多人匹配/资源派生/混合上传/直链贴图/AGS 预览 | 反映跨端耦合与验收口径敏感区，合入前应走特征测试与 `script/verify-parity-contracts.mjs` | 详见下表，重开相关需求前必复核原验收问题 | 相关域开发 |

## 近 1,000 次提交的 7 次 Revert 记录（来自 `generated/hotspots.json`）

| Commit | 摘要 |
|---|---|
| `a34a4e193` | 回撤 Phase 1 多人匹配扩展合入（MR !2275）并记录验收问题 `--story=141339774` |
| `db2740990` | `revert(remix,chathost)`: 回退 M4-16 资源库派生与 M1-16 重新生成回滚以对齐 release 行为 `--bug=167574966` |
| `4680208a0` | 回退混合上传与序列帧自动识别，移至独立分支测试 `--story=141114712` |
| `5ffc6f1bb` | 同上（`--story=141114712`） |
| `164c7337e` | 回退游戏配置直链贴图兼容展示逻辑 |
| `b7a951964` | Revert story `1070197940140693303` (MR !1673) |
| `fd0cc1c06` | Revert `"feat: 迁移共享 AGS 预览并隔离聊天程序网络"` |
