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
3. **独立分母下的理解核验 + L6 双轨双版本改码回放层**（升级自 [L6 调研记录](../docs/agent-project-understanding-l6/README.md)）
   - **理解核验（`verify-understanding`）** 使用外部封存分母逐条查缺失、冲突与版本。核验四栏预测后，要求指定测试原版通过、单点变异因预登记断言失败。未决或缺证不能报告完成。
   - **改码回放（`verify-patch`）** 依次封存独立目标、改前预测与 A、首稿、独立 B 和终稿。两稿均与父版配对执行，分别核对目标失败归因和两轨确认保持项。测试与生产变更分交。仅独立核实的 SPEC_CONFIRMED 可自动保持。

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
    ├── p0-static.json                 # 静态锚点、分片与路由身份复算
    ├── p0-unresolved.json             # 按调用点记录的未解析归属
    ├── verification-report.md         # 历史实测归档
    └── summary.json                   # 历史工具结果，不能作为当前放行依据
```

---

## 快速上手

### 1. 对全新陌生工程执行冷启动深度理解与自验证

```bash
# Step 1: 导出零密钥、防覆盖隔离快照
python3 scripts/snapshot_quarantine.py --blind-eval --repo "$SRC" --commit "$FULL_SHA" --dest "$SNAP"

# Step 2: 抽取表面分母、模块依赖环（Tarjan SCC）、测试映射与显性真值摘要
python3 scripts/extract_v4.py "$SNAP" "$PACK" --write-digest-md

# Step 3: 按 references/wave2-four-column-protocol.md 补充四栏核心文档后重建索引并过严苛门禁
python3 scripts/extract_v4.py "$SNAP" "$PACK" --index-only
python3 scripts/verify_pack_v4.py "$PACK" "$SNAP" --check-single-read-index --check-doc-consistency --strict-v4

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
