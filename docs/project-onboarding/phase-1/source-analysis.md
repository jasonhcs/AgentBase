# 三个工程接入工具的源码复核

[返回第一阶段方案](README.md) · 2026-12-26 · 下列链接锁定审阅版本。仅分析首次接入、构建、启动、可用性和复跑，不用研究论文分数推算实际成功率。

## 复用决策

三者的 Python 包均声明 Python ≥ 3.12。建议 AgentBase 核心只接收自己的运行计划和证据格式。下表中的“直接”指调用原函数或消费其数据，无须同时部署原项目的 Agent、Docker 控制器和模型服务。实际实现若拆取源码，保留上游声明、修改记录及适用许可文件。此次没有把上游代码引入 AgentBase。

| 上游固定版本与许可 | 直接用作辅助能力 | 需要适配的能力 | 不交给上游的职责 |
|---|---|---|---|
| [RepoLaunch 1.4.3](https://github.com/microsoft/RepoLaunch/blob/ef14e91dc7b0a14a2df9e46b417e68624efd8ee4/pyproject.toml#L1-L35) · [MIT](https://github.com/microsoft/RepoLaunch/blob/ef14e91dc7b0a14a2df9e46b417e68624efd8ee4/LICENSE) | `view_repo_structure` 展示已过滤目录树，导入已有 `result.json` 作为线索 | 语言工具链提示、准备与验证分离、重建计划提取 | 工作区生命周期、日志代码执行、构建成功判定 |
| [RunAnyThing 0.1.0](https://github.com/gemelom/RunAnyThing/blob/747adef0fd22525bffb27f94b4dbd6a7464c4bf3/pyproject.toml#L1-L25) · 包元数据声明 Apache-2.0 | `LanguageDetector.detect_language` 对已分区且有明确清单的单模块提供提示，语言配置生成探索提示草稿 | 扩展到多入口、镜像排序、错误反馈及无测试探测 | 默认语言兜底、宿主清理、真实运行证明 |
| [Keystone 1.0.2](https://github.com/imbue-ai/keystone/blob/dde94cecae6ea9047bdc46f2104be48ea91f36b2/keystone/pyproject.toml#L1-L31) · [MIT](https://github.com/imbue-ai/keystone/blob/dde94cecae6ea9047bdc46f2104be48ea91f36b2/LICENSE) | `run_process` 采集有界短命令的输出，`VerificationResult` 和 JUnit 提供兼容视图 | 保留配置包、独立验证、缓存事件与验证分离 | 源码快照、并发命名、报告真实性及最终判定 |

RunAnyThing 根目录未见独立 LICENSE，但包元数据有明确声明。上次仅依据根目录的判断不完整。若分发摘取的实现，应核对实际文件与 [Apache-2.0 原文](https://www.apache.org/licenses/LICENSE-2.0)，特别是第三方内容和 NOTICE。版本以固定提交的包元数据为准，不代表发布包与源码逐字一致。

**接入方式建议**　首个版本只引入有实测价值的小模块，其他仓库作为对照实现。上游模块可放在独立 Python 环境，经 JSON 文件或标准输入输出交互。避免把 RepoLaunch 的 LangChain/LangGraph 固定依赖、RAT 的模型与数据工具、Keystone 的 Modal 和数据库依赖绑成同一个运行时。轻量函数通过了下方试验，尚未测试三个完整发行包一起安装。

## 1. RepoLaunch 的强项是把探索结果整理成可再执行的步骤

| 阶段 | 实际控制流 | 对 AgentBase 的影响 |
|---|---|---|
| 输入 | [prepare_repo 和 prepare_workspace](https://github.com/microsoft/RepoLaunch/blob/ef14e91dc7b0a14a2df9e46b417e68624efd8ee4/launch/utilities/workspace.py#L60-L197) 按 repo、base_commit、instance_id 准备 GitHub 项目。已有目录可短路，缺少语言时回到 Python | 已有路径并不能证明内容一致。按快照创目录，语言来源改为模块证据 |
| 定位与镜像 | [locate_related_file](https://github.com/microsoft/RepoLaunch/blob/ef14e91dc7b0a14a2df9e46b417e68624efd8ee4/launch/agent/locate.py#L47-L121) 先列候选文件再筛选内容。[基础镜像选择](https://github.com/microsoft/RepoLaunch/blob/ef14e91dc7b0a14a2df9e46b417e68624efd8ee4/launch/agent/setup/base_image.py#L10-L47) 结合语言、平台、文档及提示。[LanguageHandler](https://github.com/microsoft/RepoLaunch/blob/ef14e91dc7b0a14a2df9e46b417e68624efd8ee4/launch/utilities/language_handlers.py#L8-L52) 把镜像与建议按语言分开 | 直接用目录展示函数前先排除敏感文件、外链和大型生成目录。保留两步选文件，额外扫描环境变量、入口与依赖调用 |
| 搭建 | [setup 图](https://github.com/microsoft/RepoLaunch/blob/ef14e91dc7b0a14a2df9e46b417e68624efd8ee4/launch/core/workflow.py#L29-L53) 把 setup、verify 做成有限循环。[LinuxRuntime](https://github.com/microsoft/RepoLaunch/blob/ef14e91dc7b0a14a2df9e46b417e68624efd8ee4/launch/core/platforms/linux.py#L224-L278) 启动有资源限制的交互 Bash，包含宿主临时目录读写挂载 | 可以借鉴循环，不能把已进入 Shell 当成应用启动。每次重建独立资源，不共享宿主临时目录 |
| 成功信号 | [验证提示](https://github.com/microsoft/RepoLaunch/blob/ef14e91dc7b0a14a2df9e46b417e68624efd8ee4/launch/agent/setup/verify.py#L15-L54) 允许少量测试失败，85% 是示例。[issue 动作](https://github.com/microsoft/RepoLaunch/blob/ef14e91dc7b0a14a2df9e46b417e68624efd8ee4/launch/agent/setup/verify.py#L112-L119) 返回 none 可设置成功 | 模型只能提出“现在可尝试验证”，外部探测器负责判定 |
| 保存 | [save_setup_result](https://github.com/microsoft/RepoLaunch/blob/ef14e91dc7b0a14a2df9e46b417e68624efd8ee4/launch/agent/setup/save.py#L51-L109) 可提交镜像，删除工作副本，合并准备、安装、测试命令到 setup_layer 并保存结果 | 禁止把原仓库作为 repo_root 传入。历史命令含试错和测试，不能直接固化为构建步骤 |
| 整理 | [organize 图](https://github.com/microsoft/RepoLaunch/blob/ef14e91dc7b0a14a2df9e46b417e68624efd8ee4/launch/core/workflow.py#L65-L96) 提取重建、全量测试、解析器和可选单测命令。[rebuild](https://github.com/microsoft/RepoLaunch/blob/ef14e91dc7b0a14a2df9e46b417e68624efd8ee4/launch/agent/organize/rebuild.py#L307-L321) 依据模型响应是否包含 SUCCESS 决定接受 | 将提取结果变成有顺序、工作目录和退出状态的步骤。用全新环境复验，禁止通过文本包含关系放行 |

**为什么不直接调用通用 API？** [LaunchedInstance](https://github.com/microsoft/RepoLaunch/blob/ef14e91dc7b0a14a2df9e46b417e68624efd8ee4/launch/api.py#L8-L55) 构造时要求已有镜像、重建、测试、打印命令和解析器。它服务于已经整理好的实例，零用例接入时这些输入还不存在。其构建路径拼接多条命令，构建失败后组合接口仍可尝试测试。[日志解析器](https://github.com/microsoft/RepoLaunch/blob/ef14e91dc7b0a14a2df9e46b417e68624efd8ee4/launch/scripts/parser.py#L27-L51) 在当前 Python 进程中执行传入的脚本文本。AgentBase 只在控制端消费固定格式的数据，不在控制端执行仓库或模型生成的 Python。

**复用接口**　已经存在的 result.json 仅提取 base_image、docs、setup_commands、rebuild_cmds 作为候选线索。只读解析，去掉密钥和不可重放项，按阶段归一化。无论 completed 取值如何，都重新构建、启动、探测。首版不依赖这些文件存在。

## 2. RunAnyThing 的强项是配置不足时寻找可执行入口

1. [CLI](https://github.com/gemelom/RunAnyThing/blob/747adef0fd22525bffb27f94b4dbd6a7464c4bf3/rat/cli.py#L178-L248) 接受 GitHub 名称或 ZIP。先准备输入目录，然后通过 [setup_environment_config](https://github.com/gemelom/RunAnyThing/blob/747adef0fd22525bffb27f94b4dbd6a7464c4bf3/rat/command.py#L125-L204) 选环境，再把仓库挂载到 /repo。可用快照生成 ZIP 作为离线输入，但仅用 ZIP 不能保证工具的其他网络行为被禁用。
2. [LanguageDetector](https://github.com/gemelom/RunAnyThing/blob/747adef0fd22525bffb27f94b4dbd6a7464c4bf3/rat/utils/language_detector.py#L32-L77) 可选择只走本地，按[当前目录的标志文件](https://github.com/gemelom/RunAnyThing/blob/747adef0fd22525bffb27f94b4dbd6a7464c4bf3/rat/utils/language_detector.py#L113-L148) 返回单种语言，未识别时返回 Python。另一路 [ImageRetriever](https://github.com/gemelom/RunAnyThing/blob/747adef0fd22525bffb27f94b4dbd6a7464c4bf3/rat/tools/retrieve_image.py#L271-L305) 优先根目录，少于三个候选才递归，最多 15 份、每份 5,000 字符。不能把前一个函数的局限推广为整个系统完全不递归。
3. [SetupAgent.run](https://github.com/gemelom/RunAnyThing/blob/747adef0fd22525bffb27f94b4dbd6a7464c4bf3/rat/setupagent.py#L90-L205) 交叉比较语言来源并生成模板，构建失败可回落到默认镜像。[模板构建](https://github.com/gemelom/RunAnyThing/blob/747adef0fd22525bffb27f94b4dbd6a7464c4bf3/rat/setupagent.py#L353-L395) 在临时目录执行，成功后还会尝试删除试构建的镜像。这里的 build_successful 不能证明目标服务已构建或启动。
4. [Python 配置](https://github.com/gemelom/RunAnyThing/blob/747adef0fd22525bffb27f94b4dbd6a7464c4bf3/rat/language_configs/python_config.py#L49-L84) 提示模型找入口并创建可用测试。[CodeAgent](https://github.com/gemelom/RunAnyThing/blob/747adef0fd22525bffb27f94b4dbd6a7464c4bf3/rat/codeagent.py#L272-L279) 的 finish 记录摘要并结束交互，无法替代实际回执。[DockerExecutor](https://github.com/gemelom/RunAnyThing/blob/747adef0fd22525bffb27f94b4dbd6a7464c4bf3/rat/docker_executor.py#L86-L128) 默认运行保活命令，挂载没有只读标记。容器处于 running 只能证明保活进程还在。
5. [切换镜像](https://github.com/gemelom/RunAnyThing/blob/747adef0fd22525bffb27f94b4dbd6a7464c4bf3/rat/codeagent.py#L342-L358) 会更新 Agent 自己的容器 ID，而 [CLI 收尾](https://github.com/gemelom/RunAnyThing/blob/747adef0fd22525bffb27f94b4dbd6a7464c4bf3/rat/cli.py#L272-L282) 仍向 [stop_container](https://github.com/gemelom/RunAnyThing/blob/747adef0fd22525bffb27f94b4dbd6a7464c4bf3/rat/docker_executor.py#L130-L142) 传入原 ID。该路径有遗漏新容器的风险，此处是静态分析，未实跑切换。另一个原因是 [模块入口](https://github.com/gemelom/RunAnyThing/blob/747adef0fd22525bffb27f94b4dbd6a7464c4bf3/rat/cli.py#L314-L324) 会尝试清理当前 Docker 守护进程的悬空镜像。避免在共享 Docker 主机直接启动这条入口。

**复用接口**　已确认模块目录之后以 `prefer_github_api=False` 调用本地识别。对返回值要求有对应清单或代码证据。没有依据时返回 unknown。镜像选择保留多候选和淘汰原因。语言提示只提供给探索阶段，替换固定镜像源、联网工具和以测试套件为中心的结束条件。[论文 S3](https://arxiv.org/html/2604.23190v3) 的无测试组以可执行入口或冒烟用例评分，不代表全栈可用。

## 3. Keystone 的强项是把探索和独立验证分开

- [CLI 输入](https://github.com/imbue-ai/keystone/blob/dde94cecae6ea9047bdc46f2104be48ea91f36b2/keystone/src/keystone/keystone_cli.py#L192-L211) 检查 Git 并提示未提交修改。[归档函数](https://github.com/imbue-ai/keystone/blob/dde94cecae6ea9047bdc46f2104be48ea91f36b2/keystone/src/keystone/git_utils.py#L32-L76) 对普通仓库打包 HEAD，包含子模块时有不同的干净工作树限制。它无法直接作为本地候选的快照器。
- [AgentRunner 接口](https://github.com/imbue-ai/keystone/blob/dde94cecae6ea9047bdc46f2104be48ea91f36b2/keystone/src/keystone/agent_runner.py#L32-L97) 把生成配置、提取配置包、验证与回收拆开。[Provider 注册表](https://github.com/imbue-ai/keystone/blob/dde94cecae6ea9047bdc46f2104be48ea91f36b2/keystone/src/keystone/llm_provider/registry.py#L1-L31) 包括 Claude、Codex、OpenCode。生成的 [Dev Container 和脚本约定](https://github.com/imbue-ai/keystone/blob/dde94cecae6ea9047bdc46f2104be48ea91f36b2/keystone/src/keystone/prompts.py#L69-L144) 适合导出给人复查，主流程内部需要描述多服务依赖。
- [CLI 缓存键和归档](https://github.com/imbue-ai/keystone/blob/dde94cecae6ea9047bdc46f2104be48ea91f36b2/keystone/src/keystone/keystone_cli.py#L401-L438) 涵盖提示、工程树与配置。[缓存包装器](https://github.com/imbue-ai/keystone/blob/dde94cecae6ea9047bdc46f2104be48ea91f36b2/keystone/src/keystone/cached_runner.py#L92-L176) 会将生成物提取到指定工程目录，缓存命中也会写入。[verify](https://github.com/imbue-ai/keystone/blob/dde94cecae6ea9047bdc46f2104be48ea91f36b2/keystone/src/keystone/cached_runner.py#L205-L220) 仍委托实际执行器验证。这是很好的缓存边界，但必须把工作路径换成一次性目录。
- [LocalAgentRunner](https://github.com/imbue-ai/keystone/blob/dde94cecae6ea9047bdc46f2104be48ea91f36b2/keystone/src/keystone/agent_runner.py#L126-L135) 已标记弃用。[本地验证](https://github.com/imbue-ai/keystone/blob/dde94cecae6ea9047bdc46f2104be48ea91f36b2/keystone/src/keystone/agent_runner.py#L281-L363) 在新目录叠加源码与配置包并重新构建，使用固定镜像和容器名，还会删除同名容器。不能直接并行接入共享环境。默认托管方案涉及源码外发，AgentBase 首版不自动启用。
- [本地结果生成](https://github.com/imbue-ai/keystone/blob/dde94cecae6ea9047bdc46f2104be48ea91f36b2/keystone/src/keystone/agent_runner.py#L640-L677) 先按脚本退出码设置 success。[JUnit 汇总](https://github.com/imbue-ai/keystone/blob/dde94cecae6ea9047bdc46f2104be48ea91f36b2/keystone/src/keystone/junit_report_parser.py#L20-L94) 保持该标志，忽略解析异常，同一 XML 内的同名测试优先保留成功。[CLI](https://github.com/imbue-ai/keystone/blob/dde94cecae6ea9047bdc46f2104be48ea91f36b2/keystone/src/keystone/keystone_cli.py#L610-L639) 再使用验证结果。可复用为兼容展示，不能承担零用例验收。

**复用接口**　用 AgentBase 自己的执行器实现类似 run、collect、verify、cleanup 的接口。可向外导出 devcontainer.json 和重跑脚本。已有 JUnit 可额外解析，原始每次尝试和首错独立保存。直接使用 [run_process](https://github.com/imbue-ai/keystone/blob/dde94cecae6ea9047bdc46f2104be48ea91f36b2/keystone/src/keystone/process_runner.py#L30-L120) 时只用于受控短命令，它会在内存里收集日志，超时终止直接子进程，长驻服务应由沙箱管理。

## 4. 实际调用了哪些源码

在临时目录按上述固定提交读取模块文件，使用隔离的 CPython 3.14.0 虚拟环境。依赖为 junitparser 5.0.3、pydantic 2.14.4、requests 2.34.2、Rich 15.0.0。最小环境中调用下列原函数，没有启动三个项目的 CLI、模型、Modal 或 Docker。结果仅覆盖所列函数。自建数据和测试目录未写入 AgentBase。

| 调用方式与输入 | 实际结果 | 设计约束 |
|---|---|---|
| 仓库只有 apps/web/package.json、apps/service/go.mod。分别对根、web、service 调用 RAT 本地探测 | python、node、go | 先找模块，不能接受无依据的 Python |
| RAT PythonConfig.get_docker_exec_prompt，临时镜像和容器名 | 成功生成含入口探索指令的提示 | 可提取提示结构，未验证模型行为 |
| RepoLaunch view_repo_structure，深度 3 | 可见上述两个子工程清单 | 可以复用为目录摘要 |
| [gen_linux_dockerfile](https://github.com/microsoft/RepoLaunch/blob/ef14e91dc7b0a14a2df9e46b417e68624efd8ee4/launch/scripts/gen_dockerfile.py#L55-L93) 输入 false 和 echo ready，检查生成片段后使用 Keystone run_process 执行该段 Bash | 第一命令失败，最后输出 ready，整体退出码 0 | 每条必要命令单独执行和判定。此处没有执行镜像构建 |
| Keystone create_git_archive_bytes，先提交 app.py 再修改并新增 new.txt | 归档只含原始 app.py | 候选快照需覆盖工作树 |
| Keystone enrich_verification_with_junit，初始 success=true，分别给空目录、损坏 XML、单条失败、同一 XML 同名先败后过 | 四次 success 都为 true，统计通过/失败依次为 0/0、0/0、0/1、1/0 | 独立探测和首次失败记录不能交给这个兼容层 |

上述调用验证了函数行为。容器切换后是否残留、远端运行器行为、完整安装兼容性、陌生工程接入率和耗时均未实测。
