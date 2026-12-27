# cockpit · V4 可验证工程知识包导航

> `last_verified_commit`: `3eb88c8321969dae9bf30213801b8a3080f6995b` · 检索协议：先读本页 → `generated/index.json` → 1–2 份目标文档 → **必经 `resolve_context.py` 或 `read_file` 1 跳回源核实锚点代码**。
> **防外推红线**：文档未明文写出内部条件或返回语义处，严禁凭函数名或 `Test*` 名称反推，须回源或标注 `UNVERIFIED`。

## 自动盘点分母基线
- 洁净文件数：`316` ｜ Go 路由：`0` ｜ TS/JS 路由：`55` ｜ Python 路由：`0`
- Go 接口实现配对：`0` ｜ 1 跳错误重映射：`0` ｜ 数据表/键：`12` / `14`

## 核心入口索引
- 显性规则、接口接缝与错误重映射：[details/auto-explicit-truths.md](details/auto-explicit-truths.md)
- 业务表面分母账本：`generated/surface-denominator.json`
- 模块依赖与环检测图：`generated/dep-graph.json`
- 最小测试命令映射：`generated/test-map.json`
