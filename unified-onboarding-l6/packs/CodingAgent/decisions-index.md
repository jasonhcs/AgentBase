# CodingAgent · 关键架构决策与演进索引（ADR 浓缩）

> `last_verified_commit`: `d79cbda3463a8ce45f1b6abf9ec5444c51e2e782`
> 当前装配核查 · 常量路由注册尚待解析 `servers/forge-agent/api/webv2_wire.go:51-71`。历史动机仍须另查规范与变更记录。
> 每条格式：**结论 | 原因 | 禁重踩 / 回撤教训 | 生效范围**

| ID | 结论 | 原因 | 禁重踩 / 历史教训 | 生效范围 |
|---|---|---|---|---|
| **ADR-01** | 纯 V3 无状态云沙箱（6+2 单向 DAG + AGS 容器 + COS V2 CAS） | 彻底淘汰 CFS 共享盘与本地 `agent-cli` 子进程，支持水平扩缩 | 严禁复活 `packages/agent-cli`、`agent-core`、`cliruntime`、`agentstate` 或 CFS 挂载 | `servers/forge-agent` |
| **ADR-02** | 仅维护 `js`/`js3d`（含 `mobile/*`）上下文；`ue`/`godot`/`packages/ue-tools` 停维 | 聚焦核心产品引擎，压降提示词与工具链维护成本 | 勿扩旧引擎或依赖 `master` 已断链的 `ue-tools` 文档 | 全仓 / 子模块 |
| **ADR-03** | 沙箱访问平台走 `servers/forge-agent/orchestration/webv2/platform_proxy.go` 白名单；积分/审核/灵感走 `:8083` 原生 tRPC | 隔离沙箱凭据，复用 Web 主仓统一账户与审核能力 | 禁从沙箱直连内网 DB/COS 写凭证；禁把密钥透传进沙箱 | `orchestration/webv2`、`platform/` |
| **ADR-04** | 跨仓 N / N-1 两段式兼容；`internal/*pb` 仅从 `LightGameAI` 同步 | 独立发布存在双版本共存窗口 | 禁一步删改路由/字段/错误码 | `api/`、`internal/` |
| **ADR-05** | `servers/forge-agent/embed_static.go` 默认不编译（`-tags embedstatic` 才打包 ~32MB static） | 加速日常构建与减小镜像/二进制体积 | 线上按子模块挂载或显式 tag | `servers/forge-agent` |
| **ADR-06** | MCP 安全审核演进至 **`agent-project-review-v4`** 独立一次性 AGS 沙箱（`d02804e7c`） | 解决旧分片审不全跨文件攻击链与 prompt injection 误报 | v4 拒绝 `prompt_injection_attempt`，仅报 `high`/`critical`，全链路 fail-closed；保留 v2 兼容 N-1 | `servers/forge-agent/orchestration/webv2/project_review.go` |
| **ADR-07** | AGS 复用遇数据面超时/不可用自动淘汰冷启动重建（`171c42767`） | 避免向已死沙箱反复调 `StopDevPreview` 卡死 | 不再调用故障机清理，直接删本地 + Lua CAS 删 Redis + 删远端 | `servers/forge-agent/sandbox/cloudsandbox/ags_executor.go` |
| **ADR-08** | CI 剧本外迁至独立仓 `coding-agent-ci`；蓝盾发布切至 `.ci/templates/bcs.yaml` V11 | 解耦多服务发布编排 | `.ci/deploy.yaml` 已停用，勿再基于它改发布逻辑 | `.ci/`、`.orange-ci.yml` |

## 近 1,000 次提交的 3 次真实 Revert（`generated/services-ci-inventory.json`）`[Script]`

| Commit | 摘要 |
|---|---|
| `ae1622220` | Revert `"fix(webv2): [M3-12] 接入按需业务源码指纹门控、visualqa 采集快通道与同沙箱快照原子切换 --bug=167984046"` |
| `56f7ce9e5` | `revert(webv2)`: 回退 M1-16 重新生成跨仓单步回滚与水位计数以对齐 release 行为 `--bug=167574966` |
| `0f5e72956` | Revert `"fix: 隔离聊天下载网络并接入宿主受控下载 --story=140511926"` |
