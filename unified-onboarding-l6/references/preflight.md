# P0 工具预检与复算

本阶段只检查工具与静态材料。旧工程是公开回归样本，不能作为未见任务证据。历史回执不替代当前执行。以下命令在套件根目录执行，`WEB`、`CA`、`COCKPIT` 分别指向隔离的指定提交副本，生成物写入专用目录。先独立封存无题卷。随后完整组按[四栏协议](wave2-four-column-protocol.md)从零编目，不得将存量知识包或本页分发给受测者。

## 机器清单

`generated/*.json` 是不超过 40 KiB 的导航摘要。`index.json` 目标不超过 24 KiB，完整倒排表在 `postings/manifest.json`，包括低频符号。`inventory/manifest.json` 包含提交、配置、类型计数和分片摘要。每个 `*.jsonl.gz` 保存带内容身份的记录。`id` 是按类型名与完整 JSON 值计算的 SHA-256，保留重复出现的记录。完整性核查由导航指针的摘要、提交、分片 SHA-256、数量、逐行身份共同约束。外部需另锁提交、快照树和配置，不可信输入不能自签。

```bash
python3 scripts/extract_v4.py "$SRC" "$PACK" --write-digest-md
python3 scripts/extract_v4.py "$SRC" "$PACK" --index-only
python3 scripts/verify_pack_v4.py "$PACK" "$SRC" --strict-v4 --check-single-read-index --check-doc-consistency
python3 scripts/verify_pack_v4.py "$PACK" "$SRC" --strict-v4 --require-resolved
python3 scripts/resolve_context.py --repo "$CA" --pack packs/CodingAgent --query "Wrap WithCause ErrResourceNotFound"
python3 scripts/resolve_context.py --repo "$WEB" --pack packs/Web --query "ActiveRunReaper StreamStore run:active"
python3 scripts/resolve_context.py --repo "$WEB" --pack packs/Web --query FinalizeRun
python3 scripts/verify_cross_repo_v4.py --web "$WEB" --ca "$CA" --strict-v4
```

对 Web 和 CodingAgent 抽取与校验需加 `--manifest references/workspace-craft.yaml --label Web` 或 `--label CodingAgent`。跨仓工具仅适配这对仓库。其他目标须记录不适用依据，适用但缺适配器按未跑处理。跨仓静态检查不等同部署兼容实测。

`--strict-v4` 查文档和分片完整性，允许准确记录缺口的包通过格式检查。`--require-resolved` 额外阻断未解析候选，适用于抽取与校验。Web、CodingAgent 预期因此退出 1。没有未解析时报 `STATIC_ONLY`，不代表业务分母完整。动态 Django 注册可以额外传 `--runtime-routes FILE` 比对独立运行方导出的非空 `{commit_sha,routes:[{path,handler}]}`。路径和限定处理器按多重集合比较，差异在 `missing_routes`、`extra_routes`。即使集合一致，动态未解析项仍需独立证据。此处没有启动运行服务。

示例按身份读取清单，类型名可从摘要的 `ledger.counts` 枚举。

```bash
PYTHONPATH=scripts python3 -c 'from pack_ledger import read_ledger; import json; from pathlib import Path; g=Path("packs/Web/generated"); d=json.loads((g/"surface-denominator.json").read_text()); rows=read_ledger(g,"inventory",d["commit_sha"],d["ledger"],select={"test_links"}); print([x for x in rows["test_links"] if x["symbol"]=="FinalizeRun"])'
```

- Go 只将同包、基础类型和参数/结果签名相符的配对列入基础匹配。其余同名方法仅列 `go_interface_candidates`。常量或动态注册在 `go_unresolved` 披露。表驱动注册、RPC 与后台全量入口、`go/types` 精确判定留在 P1，完成前不得主张 Go 覆盖。
- Python 以 AST 记录导入、注册、嵌套 include、权限、模型、写调用、配置、信号、插件、任务、入队及外部调用候选。别名、命名空间冲突、继承和运行时副作用仍须回源。未执行被分析模块。TS/JS 仅提供静态线索，语义图、增量函数体指纹、跨仓适配与跨工具注入留待后续。
- 检索按限定名、精确名、词边界、子串优先。`stage2_live_source_hops` 给出完整定义与直接调用候选。`unresolved_anchors`、`ambiguous_symbols` 和候选显示上限必须检查。`test_links` 是同包调用名或 Python 导入调用候选，`assertion_lines` 指向该用例内断言。必须人工读条件、断言、实际分支和未覆盖缺口，不能由调用命中推导测试有效。
- 历史热点、原生测试计数和原有运行报告沿用原归档。新静态抽取使用不含凭据、二进制媒体及未展开子模块的独立源码副本。文件统计仅描述该输入，不能与历次不同过滤配置直接相减。文档提交头表示源码路径与锚点复核版本，不担保历史产品意图、实跑状态或行号之外的所有断言。

## 复核入口

```bash
python3 -m pytest -q -p no:cacheprovider tests/test_records.py tests/test_surface.py tests/test_p0_receipts.py
python3 scripts/verify_pack_v4.py packs/Web "$WEB" --strict-v4 --check-single-read-index --check-doc-consistency --manifest references/workspace-craft.yaml --label Web
python3 scripts/verify_pack_v4.py packs/CodingAgent "$CA" --strict-v4 --check-single-read-index --check-doc-consistency --manifest references/workspace-craft.yaml --label CodingAgent
python3 scripts/verify_pack_v4.py packs/cockpit "$COCKPIT" --strict-v4 --check-single-read-index --check-doc-consistency
```

[静态回执](../receipts/p0-static.json)保存按文件计算的文档与源码锚点摘要。完整副本复核方式见 `tests/test_p0_receipts.py`。旧实验只有[汇总](../receipts/p0-history.json)，原始逐轮评分未提供。工具负控与改码证据分开。

## 并行验证引擎的预定交接接口

以下为协调者提供的预定接口，待集成提交后以 `--help` 和实际调用复核。此阶段不会执行以下命令。预测、改前 A、首稿后 B、目标测试和保管记录各自独立。公开记录校验的摘要与引擎 manifest 的文件摘要须分别核对。分母和保管记录只由独立评审侧提供。

```bash
python3 scripts/l6_verify_engine.py verify-understanding --repo "$SRC" --spec "$SPEC" \
  --denominator "$DENOM" --denominator-sha256 "$DENOM_PIN" --commit "$FULL_SHA" --json-out "$NEW_UNDERSTANDING"
python3 scripts/l6_verify_engine.py verify-patch --repo "$SRC" --prediction-manifest "$P/manifest.json" \
  --track-a-dir "$A" --track-b-dir "$B" --target-dir "$TARGET" --first-draft "$FIRST" \
  --custody "$LEDGER" --custody-sha256 "$PIN" --patch "$DIFF" --commit "$FULL_SHA" --json-out "$NEW_PATCH"
```

生产文件覆盖目录通过 `--candidate-overlay-dir` 与 `--patch` 二选一。按需传入已冻结的 `--manifest` 和 `--label`。禁止共享依赖直连和合并测试目录。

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
