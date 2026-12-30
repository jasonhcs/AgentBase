# 陌生工程改码前的业务判断

**2026-12-31 已定型结项（事项 425 / e6349）**

群主决定采用 **日常一句反事实追问 + 现有 [dev-team-pipeline](../skills/dev-team-pipeline/SKILL.md) 原流程**。停止静态提示词盲测，流水线保持不变。

## 两轮只读双盲结果

两轮均使用 `gpt-6.3-astra / ultra`。“新增有效抓错”只计实验组独立发现、对照组漏掉的错误。

### 第一轮 · InvenTree（Python/Django，3 题 6 会话）

120 行完整 Skill 对比一句追问，新增有效抓错 **0/3**。Q1、Q3 双方均通过，Q2 双方都漏掉了文本列中内嵌数值的读写往返问题。

完整 Skill 平均耗时 **+30.59%**（每题多 125 秒），工作日志字节数 **+49.53%**。

### 第二轮 · Actual Budget（TypeScript，方案二首对 2 会话）

对照组用原 `03` 五维单审规范加一句追问，实验组再加两行锁稿前查旧例的提示。双方均独立拦下同一处字段别名失配（`TIE_BOTH_CAUGHT`），新增有效抓错 **0/1**。

实验组壁钟耗时 **+4.31%**，会话上下文轨迹字节数 **+29.65%**。按预先锁定的“首对无独有纠错即停”规则收口，未执行后续对次。

## 日常只问一句

> 只改变一个业务条件，原来的改法还成立吗？谁会看到什么不同的结果，依据在哪里？

在这批题目和强推理配置下，一句追问配合现有角色职责已触及本次改前静态分析的上限。两轮都没看到额外提示带来独有纠错，这一结论不外推到其他模型或任务。

跨层契约与兼容由 `03` 独立评审。减少读写转换中的漏判，靠 `04` 实现与自测、`05` 独立 QA 实跑。比如导出后再导入，断言读回的值和类型符合约定。

## 目录索引

| 要查什么 | 从这里读 |
|---|---|
| 现行用法 | [一句追问](../skills/agent-business-judgment/SKILL.md)与[流水线使用说明](../skills/agent-business-judgment/references/dev-team-pipeline-mount.md) |
| 历史方案与复核 | [最终方案 v2](proposals/final-proposal.md)中的 120 行完整稿与旧挂载方案随提交 `a7227d49` 留档，均不再作为现行默认规范。[首轮评审闭环核对表](proposals/closure-matrix.md)记录当时的修订与纸面走查 |
| [proposals/](proposals/) 第一轮 | [横向对比](proposals/comparison.md)及三席独立原稿 [Opus](proposals/proposal-opus.md)、[Codex](proposals/proposal-codex.md)、[Gemini](proposals/proposal-gemini.md) |
| [proposals/round2/](proposals/round2/) 第二轮 | [Opus](proposals/round2/integrated-opus.md)、[Codex](proposals/round2/integrated-codex.md)、[Gemini](proposals/round2/integrated-gemini.md) 的独立整合稿 |
| 既有方法草稿 | [业务判断备忘](method.md)、[三项问题](decision-checks.md)、[pstack 取舍](pstack.md) |
| 既有起步草稿 | [融合建议](next-steps.md)、[一次提问与 T10–T18](task.md)保留原句方案的背景 |
| 示例与证据 | [报表重试和切换项目](examples.md)为教学推演。[前期记录](progress.md)涵盖环境检查与历史复盘 |

[公开案例](progress.md)和[历史验证方案](proposals/final-proposal.md)仅供追溯。旧文稿中的状态、预算和后续计划均以当时为准，不构成新的执行授权。
