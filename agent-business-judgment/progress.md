# 前期证据｜只供查阅

**2026-12-29**　已把[决策页](README.md)、[融合方案](next-steps.md)和[起步建议](task.md)对齐。此次工作限于整理文档与核对已有资料。方向待定，尚未授权试用，未委托独立审核。

下列 P01–P09 对应前期 T01–T09。P01–P05 保留环境与公开样例的历史记录，P06 说明现有流程，P07–P09 是已知答案的复盘。前期的工程选择和环境准备不构成当前起步要求。

## P01　前期公开样例

选择开源文档管理系统 [Paperless-ngx v3.6.3](https://github.com/paperless-ngx/paperless-ngx/releases/tag/v3.6.3)，核对提交 `53e5bf00b0c128b4b97abf112851c0448d22293c`。当时仅使用维护方公开材料。版本归属、回收站、批量操作和权限都有能从用户动作追到数据状态的原生路径，适合检验 Agent 能否找到表面需求之外的约束。

该版本仅用于前期环境检查。公开源码可能已进入模型训练，不能承诺模型从未见过。

## P02　选一条流程

用户把一份带两个历史版本的文档移入回收站，再恢复原文档。核对回收站列表中可见的对象、允许恢复的对象和恢复后的版本归属。[版本说明](https://github.com/paperless-ngx/paperless-ngx/blob/53e5bf00b0c128b4b97abf112851c0448d22293c/docs/usage.md#L99-L105)与[回收站说明](https://github.com/paperless-ngx/paperless-ngx/blob/53e5bf00b0c128b4b97abf112851c0448d22293c/docs/usage.md#L946-L953)给出用户侧约定。

## P03　锁定一个原生用例

[原生测试](https://github.com/paperless-ngx/paperless-ngx/blob/53e5bf00b0c128b4b97abf112851c0448d22293c/src/documents/tests/test_api_trash.py#L242-L282)使用 Django 测试客户端。删除后回收站中有三条数据，但列表只展示根文档。单独恢复一个版本应返回 400，恢复根文档应返回 200，随后没有已删条目，两个历史版本仍属于根文档。

该检查能区分“接口成功”和“数据关系正确”。它没有直接验证浏览器交互、真实文件内容、并发或所有权限组合。这条公开示例只用于环境检查，不计入方法效果。

## P04　核对隔离条件

上游[测试说明](https://github.com/paperless-ngx/paperless-ngx/blob/53e5bf00b0c128b4b97abf112851c0448d22293c/docs/development.md#L146-L153)提示会读取本地配置。[测试设置](https://github.com/paperless-ngx/paperless-ngx/blob/53e5bf00b0c128b4b97abf112851c0448d22293c/pyproject.toml#L294-L343)会启用并发、覆盖率和报告输出。[临时目录夹具](https://github.com/paperless-ngx/paperless-ngx/blob/53e5bf00b0c128b4b97abf112851c0448d22293c/src/paperless_testing/dirs.py#L126-L150)使用单独的媒体和数据目录。

空环境实测两次。使用非特权 UID 65534、零有效能力、独立的网络和临时文件系统。两次临时工作目录均为空、可写且互不可见。没有挂载用户主目录、原始工程、Docker 套接字或宿主应用配置。初检误把 IPv6 回环地址也判为外连，复查确认仅有本地回环地址，IPv4 和 IPv6 的外部路由查询都返回网络不可达。此处没有运行目标代码。

## P05　区分上游记录与本地实测

[上游 Python 3.12 作业](https://github.com/paperless-ngx/paperless-ngx/actions/runs/50877717032/job/157041323514)在相同提交的测试步骤报告成功。[工作流](https://github.com/paperless-ngx/paperless-ngx/blob/53e5bf00b0c128b4b97abf112851c0448d22293c/.github/workflows/ci-backend.yml#L118-L153)使用锁定依赖，整套作业另有配套容器。作业总结果无法证明上述单个用例在本地执行，也不能替代该用例的逐条结果。

固定发布包已按文件重算 Git 根树，结果与维护方提交的 `4945b2dda322fdd2a8f53760d515b0c702919cbd` 一致。锁文件 SHA-256 为 `2f50233ef5b72959862d43a9127c81ed4470955b50a1f6b23498c7fcc1895675`。

前期独立环境的系统 Python 3.11.6 没有 pytest、Django 或 pytest-django。使用 uv 0.9.11 按锁文件离线预查，`uv sync --offline --dry-run --no-dev --group testing --frozen` 预计要下载并安装 225 个包。未安装依赖，没有收集或执行目标用例。原生命令按 `STATIC_ONLY` 记录，当前空环境无法直接运行。

**环境记录。** 一次通过全局 Python 3.12 快捷入口查询版本和安装位置时，实际入口指向本次范围外的保留目录。使用了其中的解释器，未加载目标项目代码，查询禁用字节码写入。随后排除该入口与共享缓存，仅用独立系统解释器和临时目录。

## P06　核对已有工作流

本地 [dev-team-pipeline](../skills/dev-team-pipeline/SKILL.md) 在 AgentBase 提交 `1539b881dff02b68f5d55d4fdbba0638df019f6f` 中对应 Git 树 `837b99d5ad291bf1f01bc7967e9fa63dffae77e1`。核对了 Skill 说明、五份角色规范与四份模板。已有澄清、规则归属、回归、独立验证和返修上限。原有四份模板为 [context](../skills/dev-team-pipeline/templates/context.md)、[spec](../skills/dev-team-pipeline/templates/spec.md)、[design](../skills/dev-team-pipeline/templates/design.md) 和 [qa-report](../skills/dev-team-pipeline/templates/qa-report.md)。本次未改变该目录，也未执行五角色流程。

## P07　核对历史需求和版本

[用户报告 #15068](https://github.com/paperless-ngx/paperless-ngx/issues/15068)记载修改文档后的页数搜索结果与列表不一致。维护方[合入 #15071](https://github.com/paperless-ngx/paperless-ngx/pull/15071)，确认修复提交 `9a5b227b6a080f14e816463099e160ba6d853f16` 的唯一父提交为 `ccff528f42351bfa6f897b55066cfbafe8a7fa01`。这是历史复盘，已知修复内容。

## P08　找出能区分改法的条件

只新增一个页数与原件不同的版本。若只修返回字段，按新版页数搜索仍会漏掉该文档。若只修索引，匹配正确后仍可能返回旧页数。这两项是根据旧版两处代码作出的推断，未运行两种局部改法。

## P09　核对测试覆盖

已读修复版的[相邻两个用例](https://github.com/paperless-ngx/paperless-ngx/blob/9a5b227b6a080f14e816463099e160ba6d853f16/src/documents/tests/test_api_search.py#L2274-L2298)。其中一项按普通文档页数检索，另一项按新版页数检索并核对根标识与页数。后者没有直接断言搜旧页数时应排除该文档。未据此推断整个工程缺少该测试。

### 历史示例　列表显示一页，搜索却找不到

以下用历史材料说明四份工件如何承接判断。这是纸面示例，没有生成正式工件，也没有运行用例。

**只改一个条件。** 两份文档的原件都是两页。甲多了一个一页的新版，乙没有新版。搜索应当依据当前版本决定是否命中，同时返回原文档身份和对应页数。只修显示或只修搜索，各自都能通过一部分检查。

| 工件中的位置 | 本例可以直接写入的内容 |
|---|---|
| `context.md` 的入口与依据 | 原版[建索引](https://github.com/paperless-ngx/paperless-ngx/blob/ccff528f42351bfa6f897b55066cfbafe8a7fa01/src/documents/search/_backend.py#L669-L670)取原件页数。[返回字段](https://github.com/paperless-ngx/paperless-ngx/blob/ccff528f42351bfa6f897b55066cfbafe8a7fa01/src/documents/serialisers.py#L1034-L1045)依赖版本预取，但[搜索结果加载](https://github.com/paperless-ngx/paperless-ngx/blob/ccff528f42351bfa6f897b55066cfbafe8a7fa01/src/documents/serialisers.py#L1282-L1297)没有预取版本 |
| `spec.md` 的 AC-1 | 在仅有甲、乙的隔离数据下，搜索一页只返回甲，文档标识为甲的根标识，页数为一 |
| `spec.md` 的 AC-2 | 搜索两页只返回乙。甲不能继续按旧页数命中 |
| `design.md` 的归属和 REG-1 | 搜索匹配与结果展示都应遵循同一版本规则。无新版的乙仍按原件页数参与搜索 |
| `qa-report.md` 的证据 | 分别看命中集合、根标识和返回页数。另记是否实际做过编辑、建索引及搜索的完整用户流程 |

**可核实的范围。** [维护方修复](https://github.com/paperless-ngx/paperless-ngx/commit/9a5b227b6a080f14e816463099e160ba6d853f16)同时改了索引和结果加载。[新增原生回归](https://github.com/paperless-ngx/paperless-ngx/blob/9a5b227b6a080f14e816463099e160ba6d853f16/src/documents/tests/test_api_search.py#L2291-L2298)直接构造版本后索引，核对一页查询返回的根标识和页数。[相邻用例](https://github.com/paperless-ngx/paperless-ngx/blob/9a5b227b6a080f14e816463099e160ba6d853f16/src/documents/tests/test_api_search.py#L2274-L2289)另查普通文档。上表的两文档联合场景和旧页数反查是建议补验的条件，尚无本地执行结果。

**当前边界**　这些材料只说明可考虑的方向。尚无方法增益或独立 QA 结论，未启动正式流水线。
