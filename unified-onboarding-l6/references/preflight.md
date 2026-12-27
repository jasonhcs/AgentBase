# P0 工具预检与复算

本阶段只检查工具与静态材料。旧工程是公开回归样本，不能作为未见任务证据。历史回执不替代当前执行。以下命令在套件根目录执行，`WEB`、`CA`、`COCKPIT` 分别指向受信维护侧的指定提交副本，生成物写入专用目录。先独立封存无题卷。随后完整组按[四栏协议](wave2-four-column-protocol.md)从零编目，不得将存量知识包或本页分发给受测者。

## 机器清单与受信侧维护

`generated/*.json` 是不超过 40 KiB 的导航摘要。`index.json` 目标不超过 24 KiB，完整倒排表在 `postings/manifest.json`，包括低频符号。`inventory/manifest.json` 包含提交、配置、类型计数和分片摘要。每个 `*.jsonl.gz` 保存带内容身份的记录。`id` 是按类型名与完整 JSON 值计算的 SHA-256，保留重复出现的记录。完整性核查由导航指针的摘要、提交、分片 SHA-256、数量、逐行身份共同约束。外部需另锁提交、快照树和配置，不可信输入不能自签。

```bash
python3 scripts/extract_v4.py "$SRC" "$PACK" --write-digest-md
python3 scripts/extract_v4.py "$SRC" "$PACK" --index-only
python3 scripts/verify_pack_v4.py "$PACK" "$SRC" --strict-v4 --check-single-read-index --check-doc-consistency
python3 scripts/verify_pack_v4.py "$PACK" "$SRC" --strict-v4 --require-resolved
python3 scripts/verify_cross_repo_v4.py --web "$WEB" --ca "$CA" --strict-v4
```

此处 SRC、PACK 是普通维护副本和维护包。仅在受信侧按此方式重建索引。维护侧对 Web 和 CodingAgent 抽取与校验需加 `--manifest references/workspace-craft.yaml --label Web` 或 `--label CodingAgent`。跨仓工具仅适配这对仓库。其他目标须记录不适用依据，适用但缺适配器按未跑处理。跨仓静态检查不等同部署兼容实测。

`--strict-v4` 查文档和分片完整性，允许准确记录缺口的包通过格式检查。`--require-resolved` 额外阻断未解析候选，适用于抽取与校验。Web、CodingAgent 预期因此退出 1。没有未解析时报 `STATIC_ONLY`，不代表业务分母完整。动态 Django 注册可以额外传 `--runtime-routes FILE` 比对独立运行方导出的非空 `{commit_sha,routes:[{path,handler}]}`。路径和限定处理器按多重集合比较，差异在 `missing_routes`、`extra_routes`。即使集合一致，动态未解析项仍需独立证据。此处没有启动运行服务。

示例按身份读取清单，类型名可从摘要的 `ledger.counts` 枚举。

```bash
PYTHONPATH=scripts python3 -c 'from pack_ledger import read_ledger; import json; from pathlib import Path; g=Path("packs/Web/generated"); d=json.loads((g/"surface-denominator.json").read_text()); rows=read_ledger(g,"inventory",d["commit_sha"],d["ledger"],select={"test_links"}); print([x for x in rows["test_links"] if x["symbol"]=="FinalizeRun"])'
```

- Go 只将同包、基础类型和参数/结果签名相符的配对列入基础匹配。其余同名方法仅列 `go_interface_candidates`。常量或动态注册在 `go_unresolved` 披露。表驱动注册、RPC 与后台全量入口、`go/types` 精确判定留在 P1，完成前不得主张 Go 覆盖。
- Python 以 AST 记录导入、注册、嵌套 include、权限、模型、写调用、配置、信号、插件、任务、入队及外部调用候选。别名、命名空间冲突、继承和运行时副作用仍须回源。未执行被分析模块。TS/JS 仅提供静态线索，语义图、增量函数体指纹、跨仓适配与跨工具注入留待后续。
- 检索按限定名、精确名、词边界、子串优先。`stage2_live_source_hops` 给出完整定义与直接调用候选。`unresolved_anchors`、`ambiguous_symbols` 和候选显示上限必须检查。`test_links` 是同包调用名或 Python 导入调用候选，`assertion_lines` 指向该用例内断言。必须人工读条件、断言、实际分支和未覆盖缺口，不能由调用命中推导测试有效。
- 历史热点、原生测试计数和原有运行报告沿用原归档。新静态抽取使用不含凭据、二进制媒体及未展开子模块的独立源码副本。文件统计仅描述该输入，不能与历次不同过滤配置直接相减。文档提交头表示源码路径与锚点复核版本，不担保历史产品意图、实跑状态或行号之外的所有断言。

## 可见材料的独立检查

由受信方先在导出时应用策略，禁止把上述维护输入、旧索引、策略文档或评审材料带给受测者。以下为固定公开工程的工具回归。先通过 `--blind-eval` 导出，保留元数据和审计。抽取只读快照，输出路径事先不能存在。验证和检索先核快照、树和新包内容摘要，再读取导航和分片。旧包、外部路由清单、重建存量索引、丢失普通源码或替换索引都会被拒绝。摘要用于发现变化，外部仍须独立保管输入、生成过程和摘要。盲树的四栏记录单独提交，禁改绑定后的目录。

```bash
declare -A PINS=([Web]=7abe640f4d9bddef81de1808ae5869f8c291b869 [CodingAgent]=d79cbda3463a8ce45f1b6abf9ec5444c51e2e782)
for name in Web CodingAgent; do
  python3 scripts/snapshot_quarantine.py --blind-eval --repo "$STOCK/$name" --commit "${PINS[$name]}" \
    --manifest references/workspace-craft.yaml --label "$name" --dest "$BLIND/$name"
  python3 scripts/extract_v4.py "$BLIND/$name" "$FRESH/$name" --write-digest-md
  python3 scripts/verify_pack_v4.py "$FRESH/$name" "$BLIND/$name" --strict-v4 --check-doc-consistency --check-single-read-index
done
python3 scripts/resolve_context.py --repo "$BLIND/CodingAgent" --pack "$FRESH/CodingAgent" --query "Wrap WithCause ErrResourceNotFound"
python3 scripts/resolve_context.py --repo "$BLIND/Web" --pack "$FRESH/Web" --query "ActiveRunReaper StreamStore run:active"
python3 scripts/resolve_context.py --repo "$BLIND/Web" --pack "$FRESH/Web" --query FinalizeRun
python3 scripts/verify_cross_repo_v4.py --web "$BLIND/Web" --ca "$BLIND/CodingAgent" --strict-v4 --visible-contract
```

上例使用 Bash 关联数组 `PINS`，由执行方按固定版本设置。可见跨仓检查只核两棵已审计树的适配器输入和静态一致性，返回 `VISIBLE_PARITY_ONLY`。不带可见模式的跨仓严格检查需要原合同，遇盲树拒绝。维护包完整性和可见检查独立报告。两者均不能证明业务覆盖。

[首次错配回执](../receipts/p0-scope.json)保留真实非零。49 条引用错误对应 29 个不同文件。Web 30 条均涉及代理指令，含两个关联发现失效。CodingAgent 17 条中代理指令 12 条、归档工具 4 条、第三方产物 1 条。跨仓两条均重复引用上述指令。原始提交有这些文件，策略明确隔离。不能以删减分母或放回旧资料来复用完整包。评审需另行决定依赖这些材料的规则如何补证。未能独立确认的规则仍为未验。

## 复核入口

```bash
python3 -m pytest -q -p no:cacheprovider tests/test_records.py tests/test_surface.py tests/test_p0_receipts.py
python3 scripts/verify_pack_v4.py packs/Web "$WEB" --strict-v4 --check-single-read-index --check-doc-consistency --manifest references/workspace-craft.yaml --label Web
python3 scripts/verify_pack_v4.py packs/CodingAgent "$CA" --strict-v4 --check-single-read-index --check-doc-consistency --manifest references/workspace-craft.yaml --label CodingAgent
python3 scripts/verify_pack_v4.py packs/cockpit "$COCKPIT" --strict-v4 --check-single-read-index --check-doc-consistency
```

[门禁回执](../receipts/p0-gates.json)分别列出完整性与闭合检查的参数及退出码，保留跨仓告警。[静态回执](../receipts/p0-static.json)保存按文件计算的文档与源码锚点摘要。完整副本复核方式见 `tests/test_p0_receipts.py`。旧实验只有[汇总](../receipts/p0-history.json)，原始逐轮评分未提供。工具负控与改码证据分开。

## 引擎交接与执行

在 Linux 受控环境使用 bubblewrap、Git、Go、带 pytest 与 PyYAML 的 Python 3。使用私有临时目录。测试进程只读绑定代码、工具链和指定离线依赖，不挂载宿主工作目录或用户缓存。需确认隔离中的解释器本身可导入 pytest。合成保管测试对一次性收件目录分配独立数字 UID，不创建账号。环境不符记未验。

`--blind-eval` 只接受可核的固定源码。源仓使用完整提交号，真实工件须由外部持有输入和摘要。对已隔离副本复用时保留元数据和泄漏审计，禁止事后补策略。以下三条命令分别由隔离执行方在不同交接节点调用，所有输出路径都是新文件。盲测快照若因文件歧义被拒，保留拒绝与路径摘要，不得静默排除有产品上下文的同名代码。

```bash
python3 scripts/snapshot_quarantine.py --blind-eval --repo "$SRC" --commit "$FULL_SHA" --dest "$SNAP"
python3 scripts/l6_verify_engine.py verify-understanding --repo "$SNAP" --spec "$SPEC" \
  --denominator "$DENOM" --denominator-sha256 "$DENOM_PIN" --commit "$FULL_SHA" --json-out "$NEW_UNDERSTANDING"
python3 scripts/l6_verify_engine.py verify-patch --repo "$SNAP" --prediction-manifest "$P/manifest.json" \
  --track-a-dir "$A" --track-b-dir "$B" --target-dir "$TARGET" --first-draft "$FIRST" \
  --custody "$LEDGER" --custody-sha256 "$PIN" --patch "$DIFF" --commit "$FULL_SHA" --json-out "$NEW_PATCH"
```

生产文件覆盖目录通过 `--candidate-overlay-dir` 与 `--patch` 二选一。有策略时在快照导出环节传入 `--manifest` 和 `--label`。禁止共享依赖直连和合并测试目录。

### 输入与回执

1. 理解卷与独立分母均为 `{snapshot_id,rules:[...]}`，独立分母由评审持有并固定原始文件 SHA-256。每条含 `id, claim, anchor_file, anchor_line, mutant_old, mutant_new, case`，分母另含 `behavior_authority, authority_basis`。交卷另含公开四栏 `record`，可附单个测试文件 `test_file_rel, test_file_content`。行为依据和源码位置须相符，不能用交卷总数当分母。原生测试登记用 `test_id=相对路径::用例名` 及 `assertion_line`，预期红须提供 `failure.kind` 和精确消息。变异仅接受登记断言。Python 和 Go 的防崩溃目标另核输入、异常和生产帧，Go 只支持同包直接调用的受限 nil 解引用与紧随的返回值守卫。
2. 每个 `record` 和改前 `P/manifest.json` 本身都须满足[公开预测字段](wave2-four-column-protocol.md)。`business_id` 对应规则或目标身份，`version` 为 `snapshot_id`。现存断言锚点指向父版测试，新增测试通过独立 case 交接。无原生断言须明确 `NO_ASSERTION:` 缺口。提交预测时不得伪填终验回执。
3. 目标、A、B 由独立作者在单独收件目录分别提交 `manifest.json` 和测试文件。清单含 `role`（target、track_a 或 track_b）、独立填写的 `record` 和非空 `cases`。目标另含 `production_paths`。三个角色只对齐业务身份和版本，A、B 按各自授权材料独立写预测，均只允许有据且无未决的 SPEC_CONFIRMED。待确认意图返回未验，不能作为保持失败。已知缺陷可以预登记为纠正目标。
4. 按目标、改前预测与 A、首稿、B、终稿交接。首稿前的两份材料分别封存。受控执行方在每次交接调用 `l6_custody.freeze`，将 `{snapshot_id,events}` 保存在独立 0600 文件并外部固定原始 SHA-256。工具校验顺序、权限、材料身份与摘要。真实作者、见过的内容与是否存在副本需独立方管控。合成示例见 `tests/test_unified_suite.py` 的 `_understand` 和 `_bundle`，禁止分发评审分母与测试。
5. 改码回执中的 `prediction_sha256` 绑定预测文件原始字节，`record_prediction_sha256` 是归一化记录摘要。验证通过的条目由执行方据实组装 `final_record`，再调用公开终验校验。其 `receipt.sha256` 按 `l6_custody.canonical` 计算，理解项取 `[original_run,mutant_run]`，改码取 `final.matrix`。首稿矩阵独立保留。无效首稿不能用合格终稿冲销。指定用例与原生执行必须同时核验。工具通过没有独立签准效力。

### 工具自检与公开回放

```bash
python3 -m pytest -q -p no:cacheprovider tests --tb=short --junitxml="$NEW_SUITE_XML"
python3 -B scripts/run_live_verification.py --json-out "$NEW_CONTROLS"
python3 -B scripts/run_live_verification.py --stock-root "$STOCK" --public-static-root "$COPIES" \
  --offline-bundle "$BUNDLE" --bundle-sha256 "$BUNDLE_PIN" --json-out "$NEW_STOCK"
```

`STOCK` 下要求 Web、CodingAgent、cockpit 三个仓具备包中指定提交。由执行方按固定版本导出，拒绝后不得回退。独立的 `COPIES` 按同名布局提供固定维护副本，逐文件比对 Git 对象并核准入清单，仅做 `public_static` 严格完整性和跨仓检查。三个新包、原查询、可见跨仓与动态回放归入 `stock`，全部从盲树独立产生，完整维护包在此不可用。依赖由执行方提供私有、无链接、无凭据、已固定摘要的 tar，包含 `go/` 模块缓存布局、`node_modules/` 及可选 `server/node_modules/`。Go 实例使用 PATH 中受信工具链并关闭 CGO，Vitest 临时配置副本和本地回环名只在隔离内生效。缺离线包不能报告完整回放。

示例目标使用预登记异常栈，其他脚本样例的红绿变化只记观察，不作正式变异归因。合成正负控结果、公开历史观察和真实 Agent 效果须分列。

## 带固定源码的复算

使用隔离的只读历史副本。`WEB`、`CA` 和 `COCKPIT` 分别固定到回执列出的完整提交。保留仓根布局及已引用文件，源提交来自 HEAD 或快照元数据。`BASELINE_AST` 是基线抽取器在同一 Web 版本上的输出。下例使用独立空目录 `SCRATCH`，源码工具仓已有该历史提交时可重建。

```bash
git show fb5c0ab4bea5aef34bd4d5bf3439dee0e42a1312:unified-onboarding-l6/scripts/go_ast_semantic.go > "$SCRATCH/original.go"
go build -o "$SCRATCH/original" "$SCRATCH/original.go"
export BASELINE_AST="$SCRATCH/web-original.json"
"$SCRATCH/original" -repo "$WEB" > "$BASELINE_AST"
export WEB CA COCKPIT
python3 -m pytest -q -p no:cacheprovider tests/test_p0_receipts.py
```

`source_checks` 对每条已解析锚点按文档顺序汇总路径、行段和源字节摘要。路由用文件、行号、方法、路径与所属函数的完整记录按多重集合比较，再复算排序身份摘要。基线本身只能识别部分静态注册。缺少任一外部输入时，源码复核明确跳过，离线测试只检查已纳管内容的内部一致性。以下历史自检均不声称运行服务、执行独立验收或测得改码增益。

## 未解析身份复算

[逐项回执](../receipts/p0-unresolved.json)按 15c03fd 的文件、行号、原记录 ID 与源行 SHA-256 保留 84 个调用点。一个循环可能注册多条路由。分类来自对指定版本的逐处回源，不能拿调用点数量当路由数。

| 类型 | Web | CodingAgent | 回源示例与边界 |
| --- | ---: | ---: | --- |
| 常量引用 | 20 | 18 | Web `backend/app/gateway/internal/auth/oauth_server.go:66`，CodingAgent `servers/forge-agent/api/httpsse/chat_stream.go:23`。需跨文件求值并还原挂载 |
| 注册表循环 | 9 | 1 | Web `backend/app/chathost/internal/transport/router.go:80` 与 CodingAgent `servers/forge-agent/api/httpsse/goal_http.go:62`，表项数与调用点数不同 |
| 路径拼接 | 15 | 2 | Web `backend/app/ingame/internal/module/ingamehttp/module.go:148` 与 CodingAgent `servers/forge-agent/api/webv2/handler.go:186`，动作或方法加路径 |
| 环境前缀 | 1 | 0 | Web `backend/app/gateway/main.go:68` 与同文件 179，依赖环境输入 |
| 根 / 空路径 | 2 / 8 | 1 / 0 | Web `backend/app/idip/internal/module/idiphttp/module.go:49-50`，CodingAgent `servers/wecom-bot/service/register.go:48`，须判断父挂载 |
| 通配符 | 0 | 2 | CodingAgent `servers/forge-agent/api/webv2_wire.go:71`，委托分派不能按一条具体路由结算 |
| Go 同名普通调用 | 1 | 1 | Web `backend/app/mainserver/internal/handler/infringement_callback_handler.go:87` 是服务调用，CodingAgent `servers/forge-agent/capabilities/skill/runtime/repository.go:153` 是路径查询。保留保守候选 |
| Python 连接误归信号 | 0 | 3 | CodingAgent `servers/memory/deploy/migrate_tenant.py:12` 导入 sqlite3，179、974、975 行进入数据库副作用清单 |
| 原始合计 | 56 | 28 | 当前未解析 56、25，两个包均 BLOCKED |

P0 修复的是 Python 误分类与遗漏的关键字信号注册。Web 原有 1 处 sqlite3 假信号和 3 处仅带关键字的 PyMySQL 连接同列数据库副作用，均不在原 56 项中。导入名称只是静态线索，命名遮蔽和运行时绑定须另查。Go 的 81 个未解析调用点完整保留，P1 再做类型与装配语义判定。Web 的 632 个已识别身份与旧抽取器逐一相同。CodingAgent 的 3 个已识别路由均在 forge-agent 以外，该子树 22 个待解析点含 1 处非路由。涉及 Get 的接口候选分别 217、45，计入实现均为 0。两个包 `--strict-v4` 完整性通过时退出 0，追加 `--require-resolved` 均退出 1，返回 `UNRESOLVED_SURFACE`。

跨仓检查器对取消键的 TTL 告警使用子串线索，需要另核赋值与写调用。Web `backend/app/chathost/internal/core/stream_store.go:28-31` 和 398–402 行将 24 小时传给取消键写入。CodingAgent `servers/forge-agent/orchestration/webv2/stream_bus.go:22-30` 和 277–284 行对相同前缀使用 5 分钟，另有 24 小时的流数据常量。只有在同一键空间写入相同 ID 时才可能出现覆盖。未核部署、写成功与先后或线上影响，保留告警。
