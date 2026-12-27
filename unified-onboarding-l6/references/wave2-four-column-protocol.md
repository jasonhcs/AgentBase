# Wave 2 四栏深度调研、六项防幻觉精校与两段式回源规范（`V4-Unified`）

> 整合演进自 `repo-onboarding-v3`（Wave 2 四栏协议与 RSI v4.2 四类高频事实错治理）及 `AgentBase L6`（改前因果预测与实现无关契约边界）。

---

## 1. 四栏结构化调研契约（只抓代码自解释不了的高杠杆真相）

先无题独立交卷并由外部封存。完整组随后从零分片，按 `inventory/manifest.json` 与 `dep-graph.json` 双向追查子域，每个子域必须按以下四栏输出，**每条事实绑定单一精确源码锚点 `path:line`**：

1. **栏 1 · 真实装配入口与正常主链（Real Wiring & Happy Path）**
   - 区分真实注册/装配入口（bootstrap / router / middleware chain / DI wiring）与薄门面文件；
   - 记录精确默认阈值、超时、队列容量、状态机合法转移集与持久化键前缀。
2. **栏 2 · 特例绕过、失败语义与并发/取消边界（Bypasses, Failure Semantics & Concurrency）**
   - 调试/本地绕过开关（环境变量、相对路径回退、测试豁免）；
   - 特例调用方豁免（内部 RPC、摘要请求、健康检查、移动端分支是否跳过鉴权/限流/审核）；
   - **错误与异常归属边界**（首次接入边界如何用 `WithCause` / 哨兵重映射，哪些下游无关错误必须原样透传、严禁被上层宽泛 `catch`/`except` 吞为业务 `400/空结果`）；
   - 并发与取消排水顺序（分布式锁/CAS 释放时机、飞行中写请求遇到相邻读请求失败或 `Cancel` 时的状态保持）。
3. **栏 3 · 切斯特顿栅栏与设计动机（Chesterton's Fence / Design Why）**
   - 对所有反直觉设计（扁平配置结构体、读侧安全下限、单事务复制不重放 Hook、URL 校验末尾拼 `"/"`、禁用某看似方便的写法）写明经源码/注释/测试证实的 **Why**，防止改码 Agent “顺手优化”制造线上事故。
4. **栏 4 · 变更爆炸半径、跨仓 `N/N-1` 联动与最小验证命令（Blast Radius & Verification）**
   - 修改该模块时必须同步更新的同仓与跨仓文件（Proto / 错误码真源 / 路由权限表 / 守卫单测），明示 `N` 版兼容对侧 `N-1` 版两段式下线要求；
   - 已核实的旧文档/旧注释漂移（显式排雷）；
   - 零外部依赖最小验证命令（含完整目录与参数）。

---

## 2. 六项防幻觉精校红线（静态检查加人工复核）

1. **一符号一锚点（禁多行号逗号打包）**：严禁写 `` `main.go:40-42,58-65,97` ``；同一文件多个钩子必须拆为 `` `fnA` `main.go:40-42`、`fnB` `main.go:58-65` ``。
2. **禁无作用域绝对排他词**：使用 `唯一`、`所有服务均`、`全局仅` 时，同句必须带显式作用域定语（`本模块内` / `本表内` / `本服务内` / `仓内`）及精确 `path:line` 锚点，杜绝**局部推全局**。
3. **禁裸点名钩子/开关与电报体缩写**：提及函数或开关时必须紧随其精确触发前提（如“仅当 `cur != snapBefore` 时同步补调”），杜绝**条件当普遍**。
4. **禁凭裸 `Test*` 名称反推业务目录或结构体字段**：引用守卫测试必须附带 `*_test.go` 路径及其实测目标，标注是否跳过 `_test.go`。
5. **强制 1 跳辅助函数语义核验**：记录错误包装或校验调用点时，必须追读 1 跳 helper 函数体，核实是否存在 `fs.ErrNotExist`、`context.Canceled` 或 `nil` 的特殊重映射。
6. **硬隔离过期毒丸资产**：凡列入工作区清单 `quarantined_docs` 或 `exclude_globs` 的历史归档文档与停维目录，严禁作为现行业务依据正向引用。

---

## 3. 生产改码两段式检索协议（终结“纯闭卷背诵”误区）

700:1–1600:1 知识包的职责是**零错误路由 + 切斯特顿栅栏预警 + 精确锚点直达**，而非替代源码与编译器：
- **Stage 1（按需定位，缺证继续查）**：`AGENTS.md` → `generated/index.json`（及 `dep-graph.json` / `test-map.json`）→ 命中核心文档与 `cross-repo-contracts.md`；
- **Stage 2（锚点 1 跳回源与编译器核实，必做）**：通过 `resolve_context.py`（或直接按命中锚点 `read_file` + `gopls`/LSP）精读目标函数的真实条件分支、1 跳 helper 实现与全量调用方，确认无误后再生成改前因果预测与 Track A 盲契约测试。

## 4. 公开记录接口及缺证处理

[check_records.py](../scripts/check_records.py) 只校验结构和关联。独立评审在权限隔离区预先保存业务分母、等级、规则和权威依据。受测者只提交自己的记录。校验器不会读取评审材料或为行为签准。

先用 `initial` 对 `{version, submission_sha256, business_ids, shard_plan:{entry,write}}` 算摘要。两阶段都传入 `--submission` 指向初稿原件，`submission_sha256` 绑定其原始字节。三个列表均为非空唯一字符串数组，首卷分片计划仅列技术范围名，禁止预置业务答案。独立方保管首卷原文、时间、作者、工具轨迹和摘要。完整组从零编目后，用 `reconcile` 读取原始首卷并传入 `--frozen-sha256` 和 `--shards`。后者为数组，每片含 `side`（entry/write）、`name`、`initial_sha256`、`business_ids`、`elapsed_ms`（累计用时，非负整数）、`status`（complete/partial/failed/timeout）和 `unresolved`。缺片、重复、超时、摘要不符、未决均不能报告完成。初稿、仅初稿、事后补出分开返回。身份比较不能证明写入时序或实证，分片内容、首败和耗时由独立侧另存。

每条关键规则单独提交一个 JSON 对象。按栏对应以下字段，空字符串、缺键、未知键或类型不符均拒收。

| 栏 | 必填字段及约束 |
|---|---|
| 1 | `business_id`、`version`、`source`（仓根相对文件与单行号），`baseline` 是非空条件字典 |
| 2 | `change` 只能替换基线中一个键且新值不同，`prediction` 含 `baseline`、`changed` 两个非空结果说明。`forbidden` 是非空字符串数组，`counterexample` 写可执行的单条件反例 |
| 3 | `behavior_authority` 只接受下表三值。`authority_basis` 含非空 `source`、`version`、`scope`。来源真实性、适用范围和意图由独立方核验 |
| 4 | `stage`、`assertions`（数组，每项 `test_id`、`anchor`、`checks`）、`uncovered_test_gap`（明确未覆盖条件）、`unresolved`（未决字符串数组，确认无未决时填空数组）。允许同义输入 `uncovered_gap`，冲突拒收。无原生断言只能填空数组并以 `NO_ASSERTION:` 加具体原因记录缺口，反例仍必填 |

| behavior_authority | 用途 |
|---|---|
| SPEC_CONFIRMED | 有权威依据、适用范围与版本且无未决才能成为自动保持候选。仍须核实实际执行与适用性 |
| OBSERVED_LEGACY_PENDING_CONFIRM | 遗留观察只能记录，禁止自动保持。观察发生变化不直接否决补丁，关键意图未决不能宣称通过 |
| KNOWN_DEFECT | 纠正目标，禁止自动保持旧错 |

`prediction` 阶段不得附未来回执。用 `python3 scripts/check_records.py prediction record.json` 得到规范化预测及摘要。摘要为归一化字段后，UTF-8、键排序、无额外空格、原样 Unicode 的 JSON 的 SHA-256。改前由外部冻结，禁止用终验者重算的值替代。`final` 保留预测内容，将阶段改成 final，增加 `prediction_sha256` 和 `receipt`。后者含 `business_id`、`version`、`prediction_sha256`、`sha256`（独立原生回执文件摘要）、`test_ids`（非空无重复）。运行 `python3 scripts/check_records.py final record.json --frozen-sha256 "$FROZEN"`。结构拒收退出 1。不能凭记录通过判定测试有效。

引擎对接使用 `validate_record(record, stage="final", prediction_sha256=frozen)`，对每个外部分母身份逐一检查缺交、重复、冲突、版本、封存顺序和授权来源。核验原始文件摘要与预登记测试集合、原生断言归因、实际行为和独立观察。只有 `preserve_eligible` 加独立核验成立才可自动保持。关键缺证记未验并阻断，不能静默剔除。校验函数不代替引擎实际重放，不授予批准。
