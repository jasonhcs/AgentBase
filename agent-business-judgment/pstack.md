# pstack 取舍｜按问题借用方法

[返回方向决策页](README.md)　现有开发流水线负责交付。以下触发条件是本地建议，借鉴上游方法不等于安装或运行插件。

**已核实的来源。** 前期只读查阅了维护方的 [pstack 固定快照](https://github.com/cursor/plugins/tree/21a2ea88a5d73022a8f8079f6a710399e343113b/pstack)和 [0.15.51 清单](https://github.com/cursor/plugins/blob/21a2ea88a5d73022a8f8079f6a710399e343113b/pstack/plugin.json)。下表链接指向同一提交。尚未验证插件在当前环境的运行效果。

| 什么时候需要 | 借鉴哪项实践 | 在原流程中怎样取用 |
|---|---|---|
| 换一个入口、状态或时点，初步改法可能得到不同结果 | [blast-radius](https://github.com/cursor/plugins/blob/21a2ea88a5d73022a8f8079f6a710399e343113b/pstack/skills/blast-radius/SKILL.md#L31-L46) | **首步只建议借用这一项的思路。** 02 先找一条能推翻关键前提的事实，必要时修正原有验收或回归项 |
| 两个入口都可能负责同一规则，存在重复判断风险 | [architect](https://github.com/cursor/plugins/blob/21a2ea88a5d73022a8f8079f6a710399e343113b/pstack/skills/architect/SKILL.md#L7-L11) | 备选。若现有职责归属仍说不清，02 再比较两种可行位置，03 沿用原有评审 |
| 测试通过但用户结果仍可能错误，或等价重构会破坏测试 | [principle-test-behavior-not-implementation](https://github.com/cursor/plugins/blob/21a2ea88a5d73022a8f8079f6a710399e343113b/pstack/skills/principle-test-behavior-not-implementation/SKILL.md#L9-L16) | 备选。04 和 05 分别关注外部行为能否被验证。工程已有合适断言时沿用即可 |
| 同一关键用户结果在多次交付中都无法观察，已有原生检查也无法补足 | [create-verification-skill](https://github.com/cursor/plugins/blob/21a2ea88a5d73022a8f8079f6a710399e343113b/pstack/skills/create-verification-skill/SKILL.md#L23-L40) | 暂缓。涉及生成项目文件和运行应用，需要另行评估和授权 |

每个触发条件只说明何时值得考虑。当前只讨论[一次提问](next-steps.md)，其余条目均未排期。[三项问题备忘](decision-checks.md)可按需查阅。

## 明确暂缓的范围

不接入[整套开发编排](https://github.com/cursor/plugins/blob/21a2ea88a5d73022a8f8079f6a710399e343113b/pstack/skills/poteto-mode/playbooks/feature.md#L12-L18)、[并行评议](https://github.com/cursor/plugins/blob/21a2ea88a5d73022a8f8079f6a710399e343113b/pstack/skills/interrogate/SKILL.md#L15-L31)或[常驻模型配置](https://github.com/cursor/plugins/blob/21a2ea88a5d73022a8f8079f6a710399e343113b/pstack/skills/setup-pstack/SKILL.md#L7-L14)。不自动修改项目、创建提交或发起 PR。避免叠加另一套派发、评审和授权机制。

**待验证**　一次提问是否能提前发现关键遗漏。即使观察到收益，也不能据此认定整个插件有效。
