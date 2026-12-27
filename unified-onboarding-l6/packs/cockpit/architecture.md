# Cockpit · 四栏架构总览（零先验冷启动生成）

> `last_verified_commit`: `3eb88c8321969dae9bf30213801b8a3080f6995b`

## 1. 真实装配入口与分层（栏 1）
- 服务端总路由装配位于 `server/src/routes/index.ts:41` 的 `registerRoutes`，挂载 `/api/health` 及 12 组子路由（pipeline、chat、gitCommit、settings、workspaces、admin、diagnosis、git、eval、batch、triage、import）。
- 工作区相对路径映射由 `server/src/lib/workspacePath.ts:3` 的 `workspaceRelFor` 决定：`bug` 类型落 `docs/bug/<task>`，其余落 `spec/<task>`。

## 2. 特例边界与切斯特顿栅栏（栏 2 & 栏 3）
- **收口幂等门禁（Why）**：`server/src/lib/workspaceSeal.ts:74` 在 `snapshot?.overall === "done"` 时强制返回 `eligible: false`，即使 `实现记录.md` 与 `qa报告.md`（`PASS`）齐全也拒绝重复收口，防止覆盖已完成流水线终态。
- **双通道独立预算熔断（Why）**：`server/src/services/tokenBudget.ts:57` 按 `s.input >= perRunInputLimit || s.output >= perRunOutputLimit` 独立判超限（即便总 `usedPct < 100`），而 `warned` 仅在 `usedPct >= warnAtPct && usedPct < 100`（`server/src/services/tokenBudget.ts:49`）触发一次，避免跃迁至 100% 时重复发 warn 与 error。
- **单飞人工闸门防覆盖（Why）**：`server/src/services/pendingGate.ts:19` 对同一 `runId` 重复调用 `wait(runId)` 时同步抛错拒绝，防止新 Promise 悬空旧等待协程。

## 3. 最小验证命令（栏 4）
- 服务端单测：`cd server && npx vitest run`（配置见 `server/vitest.config.ts:1`）。
