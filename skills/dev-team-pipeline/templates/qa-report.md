# 独立 QA 验证报告（QA Report）

> 本报告落盘于交付树之外的共享 `<artifact_dir>/qa-report.md`；交付树全程严格只读。

- **VERDICT**: `PASS | FAIL`
- **failure_kind**: `none | impl_bug | plan_gap | env_blocker`
- **升级建议**: `NONE | SUGGEST_ESCALATE`
- **验证轮次**: `Round <1|2|3> / 3`（初验 1 轮 + 最多回派修订 2 次；Round 3 仍不通过立即熔断）
- **浏览器 E2E 状态**: `VERIFIED | UI_E2E_NOT_VERIFIED (<具体原因；仅当全部 AC-* 已有其他充分实跑验证时才允许伴随 PASS>)`
- **核对定稿锁**: `spec.md (<sha256_or_commit>)` / `design.md (<sha256_or_commit>)` / `confirm_ref (<ref>)`
- **基线豁免（`waiver_ref`）**: `NONE | <waiver_ref>（仅限未改基线已复现确认且经群主裁决的既有外部/上游阻塞，严禁覆盖本需求任何 AC-*）`
- **交付分支 / Worktree**: `<delivery_branch>` / `<worktree_path>`
- **候选快照模式与标识**: `committed (<base_commit>..<candidate_commit>)` 或 `uncommitted (<manifest_digest>)`
- **实跑位置（外置隔离副本）**: `<isolated_copy_path（须位于交付树之外且在共享 <artifact_dir> 之外）>`
- **写入型测试外部资源隔离确认**: `CONFIRMED (<隔离/一次性资源说明>) | NOT_APPLICABLE | UNCONFIRMED_STOPPED (<受影响用例及是否覆盖关键 AC>)`

---

## 1. 交付树零漂移与隔离副本同版核对证明（`PASS` 必填硬门禁）

> 验证开始前与结束后，必须同时核对：① **交付树**零漂移；② **外置隔离副本**内的候选源码、配置与测试输入与 04 交付快照完全同版一致（独立构建/测试缓存产物除外），防止漏拷贝未提交/未跟踪文件或构建静默改写受验源码。

```text
# [验证前] 交付树与隔离副本快照核对
$ git status --short  # 交付树
<原始输出：committed 模式须为空；uncommitted 模式须与 04 交付清单逐项一致>
<交付树校验：HEAD=<candidate_commit> 或 manifest_digest=<digest_before>>
<隔离副本校验（位置=<isolated_copy_path>）：受验源码/配置/测试输入与 04 快照同版核对结果=MATCH>

# [验证后] 交付树与隔离副本快照复核（须与验证前及 04 快照一致，零漂移）
$ git status --short  # 交付树
<原始输出>
<交付树校验：HEAD=<candidate_commit> 或 manifest_digest=<digest_after>>
<隔离副本校验（排除独立构建/测试缓存产物）：受验源码/配置/测试输入未遭构建改写=MATCH>
```

## 2. 门禁 A：Spec 验收标准与前后端契约合规矩阵

### 2.1 逐条 AC 核对

> 若某条关键 AC（尤其是界面交互 AC）唯一能证明它的验证无法运行，该项禁止标 `PASS`，整份报告必须判 `FAIL (env_blocker)`。

| AC 编号 | Spec 摘要 | 实现位置（`path:line`） | 实际验证方式 | 结论 |
| --- | --- | --- | --- | --- |
| `AC-1` | `<验收点摘要>` | `<file:line>` | `<单测/接口/界面实测>` | `PASS \| FAIL \| BLOCKED_ENV` |
| `AC-2` | `<验收点摘要>` | `<file:line>` | `<边界实测>` | `PASS \| FAIL \| BLOCKED_ENV` |

### 2.2 前后端接口契约、回归保护与变更范围核对

- **契约一致性**：`<逐项核对 CONTRACT-* 路径/字段/空值/错误码在前后端实现是否完全一致，附 path:line>`
- **回归清单保护（`REG-*`）**：`<确认所有 REG-* 条目未被删减且均有验证覆盖>`
- **变更范围核查（对照 `design.md` Delta）**：
  - 已提交模式运行 `git diff --stat <base_commit>..<candidate_commit>` 并粘贴摘要；
  - 未提交模式核对 04 交付的完整文件清单（暂存/未暂存/新增/删除）及摘要，确认无越界或漂移。

## 3. 门禁 B：双端实跑命令与原始证据（在同快照隔离副本执行）

> 严禁填写“已通过”替代原始输出；未运行项必须标 `NOT_RUN` 或 `UI_E2E_NOT_VERIFIED`。若某基线既有检查按群主 `waiver_ref` 标为 `NOT_APPLICABLE` 或已知外部阻塞，须注明 `waiver_ref`、确认对应文件未改动且不覆盖本需求任何 `AC-*`，严禁擅自修改或跳过存量测试。

| 校验项 | 实跑目录 | 执行命令 | 退出码 | 状态 | 关键原始输出摘要 |
| --- | --- | --- | --- | --- | --- |
| 后端测试 | `<run_dir>` | `<实跑命令>` | `<0 \| non-zero>` | `PASS \| FAIL \| NOT_RUN \| NOT_APPLICABLE (waiver_ref)` | `<粘贴关键原行>` |
| 后端静态检查 | `<run_dir>` | `<实跑命令>` | `<0 \| non-zero>` | `PASS \| FAIL \| NOT_RUN \| NOT_APPLICABLE (waiver_ref)` | `<粘贴关键原行>` |
| 前端类型检查 | `<run_dir>` | `<实跑命令>` | `<0 \| non-zero>` | `PASS \| FAIL \| NOT_RUN \| NOT_APPLICABLE (waiver_ref)` | `<粘贴关键原行>` |
| 前端构建 | `<run_dir>` | `<实跑命令>` | `<0 \| non-zero>` | `PASS \| FAIL \| NOT_RUN \| NOT_APPLICABLE (waiver_ref)` | `<粘贴关键原行>` |
| 浏览器 E2E | `<run_dir>` | `<实跑命令或 N/A>` | `<0 \| N/A>` | `PASS \| FAIL \| UI_E2E_NOT_VERIFIED \| NOT_APPLICABLE (waiver_ref)` | `<原始结果或缺失原因>` |

## 4. 边界与异常破坏实测记录

> 至少覆盖 1–2 个非 happy path 场景（空值/非法输入/并发幂等/存量回归路径）。

| 场景编号 | 破坏性测试设计 | 实跑位置与命令 | 期望行为 | 实测原始结果 | 结论 |
| --- | --- | --- | --- | --- | --- |
| `EDGE-1` | `<场景描述>` | `<run_dir + 命令>` | `<契约期望>` | `<原始响应/退出码>` | `PASS \| FAIL` |
| `EDGE-2` | `<场景描述>` | `<run_dir + 命令>` | `<契约期望>` | `<原始响应/退出码>` | `PASS \| FAIL` |

## 5. Findings 缺陷台账（复验闭环跟踪）

> `PASS` 时所有历史条目须为 `CLOSED`（或写明“无缺陷”）；`FAIL` 时每条缺陷须含唯一 `finding_id`、`failure_kind`、复现命令与原始日志片段。

| finding_id | status | failure_kind | 严重度 | 证据位置（`path:line` / 条款） | 现象与复现命令 / 原始日志片段 |
| --- | --- | --- | --- | --- | --- |
| `QA-001` | `OPEN \| CLOSED` | `impl_bug \| plan_gap \| env_blocker` | `P0 \| P1` | `<file:line>` | `<可复现命令 + 关键报错原行；复验关闭时附复测通过证据>` |
