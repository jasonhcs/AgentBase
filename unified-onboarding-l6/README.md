# Unified Onboarding & L6 Verification Suite（`v4.0-unified`）

**执行顺序以[修订方案](business-understanding-optimization.md)和[四栏协议](references/wave2-four-column-protocol.md)为准。** 先封无题独立答卷，完整组随后从零分片编目、后置补漏。禁止预发固定目录、评审分母和历史回执。分片、记录与检索命令见[工具预检说明](references/preflight.md)。以下为工程工具说明，未取得试跑授权。

本目录将三套独立演进的工程能力整合为**单一可执行、可跨仓复用的陌生/存量工程深度理解与高质量改码验证系统**：

1. **冷启动隔离与防毒丸快照层**（承接 [phase-1/README.md](../docs/project-onboarding/phase-1/README.md)）
   - 原子防覆盖（fail-closed no-clobber）创建隔离快照；
   - 自动硬排除敏感凭据（`.env*`、`*.pem`、`*.key`）、海量临时运行产物（如 `Web/.dev-tmp`）、停维子模块及过期架构毒丸文档（如根目录历史 `agent-core` 文档），阻断软链接目录逃逸。
2. **编译器级多语言抽取 + 四栏防漂移知识包 + 两段式回源层**（升级自 `repo-onboarding-v3`）
   - 使用 Go 原生编译器标准库 `go/ast`（[scripts/go_ast_semantic.go](scripts/go_ast_semantic.go)）、Python `ast` 及 TS/JS 依赖图与 Tarjan 强连通分量（SCC）环检测（[scripts/extract_v4.py](scripts/extract_v4.py)），生成静态候选分片账本 `generated/inventory/manifest.json` 及导航摘要；
   - 保留 700:1–1600:1 五级容量硬预算、`generated/index.json` 单读倒排索引、`findings.json` 自失效源码指纹与 `--prev-snapshot` 防丢检查，新增 RSI v4.2 四类高频幻觉静态拦截（[scripts/verify_pack_v4.py](scripts/verify_pack_v4.py)）；
   - 通过两段式上下文路由器（[scripts/resolve_context.py](scripts/resolve_context.py)）将“按需查完整索引”与“锚点 `path:line` 自动 1 跳源码展开 + AST 定义”结合，消除纯闭卷摘要引发的一跳辅助函数误判。
3. **无答案理解自验证 + L6 双轨双版本改码回放层**（升级自 [L6 调研记录](../docs/agent-project-understanding-l6/README.md)）
   - **理解自验证（`verify-understanding`）**：无需人工预写标准答案，每条核心业务规则通过**「未修改原仓必绿（证真，防幻觉）+ 源码锚点单点变异必红（证深，防空壳断言）」**双重执行核验；
   - **改码双版回放（`verify-patch`）**：在 `$TMPDIR` 两个全新隔离副本（`parent` vs `candidate`）上仅接受生产变更，同步回放目标修复（`F -> P`）、**Track A 改前实现无关盲契约 + Track B 改后补丁感知差异测试**（`P -> P`）及架构与跨仓 `N / N-1` 向后兼容门禁（[scripts/verify_cross_repo_v4.py](scripts/verify_cross_repo_v4.py)）。

---

## 目录结构

```text
unified-onboarding-l6/
├── README.md                          # 本架构与操作手册
├── SKILL.md                           # 标准 Agent 技能定义（可直接挂载使用）
├── references/
│   ├── wave2-four-column-protocol.md  # 四栏深度调研、六项防幻觉精校与两段式回源规范
│   └── workspace-craft.yaml           # 存量双仓（Web + CodingAgent）隔离与跨仓契约配置
├── scripts/
│   ├── snapshot_quarantine.py         # 第 1 棒：只读防覆盖隔离快照与密钥/毒丸屏蔽器
│   ├── go_ast_semantic.go             # 第 2 棒：Go 编译器级 AST 语义/接口实现/错误重映射分析器
│   ├── extract_v4.py                  # 第 2 棒：多语言表面分母、依赖图与倒排索引抽取器
│   ├── verify_pack_v4.py              # 第 2 棒：V4 容量、锚点、AST 实参与四类防幻觉静态门禁
│   ├── resolve_context.py             # 第 2→3 棒：知识包路由 + 1 跳真实源码与 AST 展开器
│   ├── verify_cross_repo_v4.py        # 第 2/3 棒：跨仓 6 平面对账与 N / N-1 破坏性变更拦截器
│   ├── l6_verify_engine.py            # 第 3 棒：原仓绿/变异红自验证 + 双版本隔离补丁回放引擎
│   └── run_live_verification.py       # 工具自检入口，不作 Agent 实证
├── packs/
│   ├── CodingAgent/                   # 固定至归档提交 并增补表面分母的 CodingAgent V4 知识包
│   ├── Web/                           # 固定至归档提交 并增补表面分母的 Craft Web V4 知识包
│   ├── cockpit/                       # 全新陌生第 3 工程（TypeScript 全栈）零先验冷启动 V4 知识包
│   └── cross-repo-contracts.md        # Web ↔ CodingAgent 跨仓耦合契约账本
├── tests/
│   └── test_unified_suite.py          # 核心组件自动化单测套件（pytest）
└── receipts/
    ├── verification-report.md         # 本次端到端真实工程实测完整报告
    └── summary.json                   # 全量实测退出码、耗时、裁决矩阵与源仓零污染指纹
```

---

## 快速上手

### 1. 对全新陌生工程执行冷启动深度理解与自验证

```bash
# Step 1: 导出零密钥、防覆盖隔离快照
python3 scripts/snapshot_quarantine.py --repo /path/to/new_repo --dest /tmp/new_repo_snap

# Step 2: 抽取表面分母、模块依赖环（Tarjan SCC）、测试映射与显性真值摘要
python3 scripts/extract_v4.py /tmp/new_repo_snap ./packs/new_repo --write-digest-md

# Step 3: 按 references/wave2-four-column-protocol.md 补充四栏核心文档后重建索引并过严苛门禁
python3 scripts/extract_v4.py /tmp/new_repo_snap ./packs/new_repo --index-only
python3 scripts/verify_pack_v4.py ./packs/new_repo /tmp/new_repo_snap --check-single-read-index --check-doc-consistency --strict-v4

```

### 2. 对存量或已接入工程回源和验收

```bash
python3 scripts/resolve_context.py --repo "$CA" --pack packs/CodingAgent --query "Wrap WithCause ErrResourceNotFound"
python3 scripts/verify_cross_repo_v4.py --web "$WEB" --ca "$CA" --strict-v4
```

[预检与引擎接口](references/preflight.md)列明分母、预测、首稿、独立双轨及保管记录的交接状态。正式运行须另获授权。禁止共享依赖或合并测试目录。

### 3. 运行单测与复现实测报告

```bash
python3 -m pytest -q -p no:cacheprovider tests/
```

历史工具运行记录（不可作当前通过证明）见 [receipts/verification-report.md](receipts/verification-report.md) 与 [receipts/summary.json](receipts/summary.json)。
