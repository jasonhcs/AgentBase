---
name: unified-onboarding-l6
description: >-
  对任意陌生全新工程或中大型存量多仓体系（10万–百万行级）执行可验证深度理解与 L6 级高质量改码验证。
  融合编译器级 AST/LSP 精确语义抽取、V3/V4 四栏高压缩防漂移知识包（700:1–1600:1 + 1跳回源）、
  「指定测试父版通过 + 变异命中登记断言」独立分母下的理解核验，以及「改前盲契约 Track A + 改后补丁感知 Track B」双版本隔离回放。
---

# Unified Onboarding & L6 Verification Suite（`v4.0-unified`）

**执行顺序以[修订方案](business-understanding-optimization.md)和[四栏协议](references/wave2-four-column-protocol.md)为准。** 先封无题独立答卷，完整组随后从零分片编目、后置补漏。禁止预发固定目录、评审分母和历史回执。分片、记录与检索命令见[工具预检说明](references/preflight.md)。以下为工程工具说明，未取得试跑授权。

本套件将三套核心能力收敛为单一可执行流水线：
1. **第 1 棒 · 隔离快照与噪音/毒丸屏蔽**（[scripts/snapshot_quarantine.py](./scripts/snapshot_quarantine.py)）：只读物化锁定提交快照，原子防覆盖（fail-closed no-clobber），硬排除密钥（`.env*`/`*.pem`/`*.key`）、运行时噪音（`.dev-tmp`/`bin`）、停维子目录与过期架构毒丸文档，拒绝越界软链。
2. **第 2 棒 · 编译器级语义抽取、四栏知识包与两段式回源**（[scripts/go_ast_semantic.go](./scripts/go_ast_semantic.go)、[scripts/extract_v4.py](./scripts/extract_v4.py)、[scripts/verify_pack_v4.py](./scripts/verify_pack_v4.py)、[scripts/resolve_context.py](./scripts/resolve_context.py)）：
   - 用 Go 原生 `go/ast` + Python `ast` + TS/JS 依赖/路由/环检测（Tarjan SCC）替代手写脆弱函数正则，自动生成**静态候选分片账本（`inventory/manifest.json`）**与多语言 `dep-graph.json`；
   - 保留 V3 四栏调研协议（正常主链 / 特例绕过与 Fail-Open·Fail-Closed / 切斯特顿栅栏 Design Why / 变更联动与最小命令）、五层容量硬预算、`findings.json` 自失效指纹与 `--prev-snapshot` 防丢检查，并加入 RSI v4.2 四类高频幻觉静态门禁；
   - 通过 `resolve_context.py` 执行**「知识包 `index.json` 按需定位+ 锚点 `path:line` 自动 1 跳源码展开 + AST 符号补齐」**，复核一跳辅助函数的重映射。
3. **第 3 棒 · 独立分母下的理解核验与 L6 改码双轨双版回放**（[scripts/l6_verify_engine.py](./scripts/l6_verify_engine.py)、[scripts/verify_cross_repo_v4.py](./scripts/verify_cross_repo_v4.py)）：
   - **理解核验（`verify-understanding`）** 使用外部封存分母逐条查缺失、冲突与版本。核验四栏预测后，要求指定测试原版通过、单点变异因预登记断言失败。未决或缺证不能报告完成。
   - **改码回放（`verify-patch`）** 依次封存独立目标、改前预测与 A、首稿、独立 B 和终稿。两稿均与父版配对执行，分别核对目标失败归因和两轨确认保持项。测试与生产变更分交。仅独立核实的 SPEC_CONFIRMED 可自动保持。

## 标准执行命令

```bash
# 1. 在独立目录导出指定版本，保留快照与隔离审计
python3 scripts/snapshot_quarantine.py --blind-eval --repo "$SRC" --commit "$FULL_SHA" --dest "$SNAP"

# 2. Wave 1 编译器级多语言抽取（生成 repo-map / surface-denominator / dep-graph / test-map / explicit-truths / index）
python3 scripts/extract_v4.py "$SNAP" "$PACK" --write-digest-md

# 3. Wave 2 按 references/wave2-four-column-protocol.md 汇编四栏文档后，重建索引并跑 V4 静态防漂移门禁
python3 scripts/extract_v4.py "$SNAP" "$PACK" --index-only
python3 scripts/verify_pack_v4.py "$PACK" "$SNAP" --check-single-read-index --check-doc-consistency --strict-v4

# 4. 按已登记符号回源
python3 scripts/resolve_context.py --repo "$SRC" --pack "$PACK" --query "$SYMBOL"
```

预测冻结、分离双轨的命令及实跑状态见[预检与引擎接口](references/preflight.md)。必须独立封存业务分母，禁用合并测试目录。

## 红线纪律
- **源仓零污染**：所有快照、变异自验证与双版回放必须在 `$TMPDIR` 独立一次性副本中执行，严禁修改源仓工作树或读取/导出 `.env*`、`*.pem`、`*.key` 等敏感凭据。
- **核验边界** 未确认的行为仅作观察，已知缺陷可作纠正目标。运行失败、空跑、错误原因及测试未执行均不能证明变异命中。
- **关键回归一票否决**：目标修复在父版未复现失败（非 `F -> P`）、保持项由绿转红、误吞下游无关异常或破坏跨仓 `N-1` 契约，一律判 `VETO` 阻断交付。
