---
name: unified-onboarding-l6
description: >-
  对任意陌生全新工程或中大型存量多仓体系（10万–百万行级）执行可验证深度理解与 L6 级高质量改码验证。
  融合编译器级 AST/LSP 精确语义抽取、V3/V4 四栏高压缩防漂移知识包（700:1–1600:1 + 1跳回源）、
  「原仓必绿 + 锚点变异必红」无答案理解自验证，以及「改前盲契约 Track A + 改后补丁感知 Track B」双版本隔离回放。
---

# Unified Onboarding & L6 Verification Suite（`v4.0-unified`）

本套件将三套核心能力收敛为单一可执行流水线：
1. **第 1 棒 · 隔离快照与噪音/毒丸屏蔽**（[scripts/snapshot_quarantine.py](./scripts/snapshot_quarantine.py)）：只读物化锁定提交快照，原子防覆盖（fail-closed no-clobber），硬排除密钥（`.env*`/`*.pem`/`*.key`）、运行时噪音（`.dev-tmp`/`bin`）、停维子目录与过期架构毒丸文档，拒绝越界软链。
2. **第 2 棒 · 编译器级语义抽取、四栏知识包与两段式回源**（[scripts/go_ast_semantic.go](./scripts/go_ast_semantic.go)、[scripts/extract_v4.py](./scripts/extract_v4.py)、[scripts/verify_pack_v4.py](./scripts/verify_pack_v4.py)、[scripts/resolve_context.py](./scripts/resolve_context.py)）：
   - 用 Go 原生 `go/ast` + Python `ast` + TS/JS 依赖/路由/环检测（Tarjan SCC）替代手写脆弱函数正则，自动生成**可审计业务表面分母表（`surface-denominator.json`）**与多语言 `dep-graph.json`；
   - 保留 V3 四栏调研协议（正常主链 / 特例绕过与 Fail-Open·Fail-Closed / 切斯特顿栅栏 Design Why / 变更联动与最小命令）、五层容量硬预算、`findings.json` 自失效指纹与 `--prev-snapshot` 防丢检查，并加入 RSI v4.2 四类高频幻觉静态门禁；
   - 通过 `resolve_context.py` 执行**「知识包 `index.json` 极速命中（≤4 读）+ 锚点 `path:line` 自动 1 跳源码展开 + `gopls`/AST 符号补齐」**，根治纯闭卷压缩导致的一跳辅助函数重映射失真。
3. **第 3 棒 · 无答案理解自验证与 L6 改码双轨双版回放**（[scripts/l6_verify_engine.py](./scripts/l6_verify_engine.py)、[scripts/verify_cross_repo_v4.py](./scripts/verify_cross_repo_v4.py)）：
   - **理解自验证（`verify-understanding`）**：不依赖人工标准答案，每条核心业务规则必须交出特征测试并通过**「未修改原仓必绿（证真）+ 源码锚点单点变异必红（证深，拦截空壳断言）」**双重机器核验；
   - **改码双版回放（`verify-patch`）**：在 `$TMPDIR` 两个全新隔离副本（`parent` vs `candidate`）上同步运行同一套测试——目标修复须满足旧败新过（`F -> P`），**Track A（改前实现无关盲契约：子类/接口委托、下游同型无关错误不误吞、并发屏障同步）+ Track B（改后补丁感知差异测试）+ 跨仓 `N / N-1` 兼容门禁**须在两版同时全绿（`P -> P`）。

## 标准执行命令

```bash
# 1. 创建只读防污染隔离快照（可选 --commit <sha>）
python3 scripts/snapshot_quarantine.py --repo <source_repo> --dest <tmp_snapshot_dir> [--manifest references/workspace-craft.yaml]

# 2. Wave 1 编译器级多语言抽取（生成 repo-map / surface-denominator / dep-graph / test-map / explicit-truths / index）
python3 scripts/extract_v4.py <repo_or_snapshot> <pack_dir> --write-digest-md

# 3. Wave 2 按 references/wave2-four-column-protocol.md 汇编四栏文档后，重建索引并跑 V4 静态防漂移门禁
python3 scripts/extract_v4.py <repo_or_snapshot> <pack_dir> --index-only
python3 scripts/verify_pack_v4.py <pack_dir> <repo_or_snapshot> --check-single-read-index --check-doc-consistency --strict-v4

# 4. 无答案业务理解自验证（原仓必绿 + 锚点变异必红）
python3 scripts/l6_verify_engine.py verify-understanding --repo <repo_or_snapshot> --spec <understanding_spec.json> --json-out <receipt.json>

# 5. 改码前两段式上下文精准提取（知识包导航 + 锚点 1 跳回源 + AST/gopls 符号实现与调用点）
python3 scripts/resolve_context.py --repo <repo_or_snapshot> --pack <pack_dir> --query "<symbol_or_route_or_topic>"

# 6. L6 双轨双版本隔离改码验收（含跨仓 N/N-1 门禁）
python3 scripts/l6_verify_engine.py verify-patch \
  --repo <repo_or_snapshot> \
  --patch <candidate_prod.diff> \
  --test-overlay-dir <track_a_and_b_tests_dir> \
  --target-cmd "<fail_to_pass_cmd>" \
  --contract-cmd "<pass_to_pass_cmd>" \
  --gate-cmd "<arch_and_cross_repo_n_minus_1_cmd>" \
  --prod-only-patch \
  --json-out <patch_receipt.json>
```

## 红线纪律
- **源仓零污染**：所有快照、变异自验证与双版回放必须在 `$TMPDIR` 独立一次性副本中执行，严禁修改源仓工作树或读取/导出 `.env*`、`*.pem`、`*.key` 等敏感凭据。
- **未验证不入主库**：未能同时通过“原仓绿 + 锚点变异红”的行为声明一律降级标注 `UNVERIFIED`，不得作为自动改码保持契约的唯一依据。
- **关键回归一票否决**：目标修复在父版未复现失败（非 `F -> P`）、保持项由绿转红、误吞下游无关异常或破坏跨仓 `N-1` 契约，一律判 `VETO` 阻断交付。
