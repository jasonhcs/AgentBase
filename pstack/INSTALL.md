# pstack 本地安装与恢复指南（面向 Agent 自动执行）

> **用法**：换新服务器并 clone `AgentBase` 后，直接把本文件交给任意 Coding Agent（Antigravity / Codex / Cursor / Claude Code / DeepSeek），发送：
> `请按照本仓库 pstack/INSTALL.md 的步骤，在本机完成 pstack 技能与模型配置的软链安装并验证。`

## 目录说明

本目录（`pstack/`）包含已定制的完整 pstack 套件（作为唯一真源，通过软链供本机所有 Agent 与 Noodle 共享）：

- `pstack/skills/`：全部 60 个 pstack 技能（含定制版 `poteto-mode`：每次代码改动提交前强制执行 `blast-radius` 影响面实证核查）。
- `pstack/agents/`：`poteto-agent.md`、`comment-sicko.md` 子代理定义。
- `pstack/pstack-models.md`：各角色模型与推理预算默认配置。

> **重要**：所有 60 个技能必须保持在同一 `pstack/skills/` 目录下，不要单独拆出 `poteto-mode`，因为 `poteto-mode/SKILL.md` 通过相对路径 `../<name>/SKILL.md` 引用同级技能。

---

## 安装步骤（由 Agent 按序执行）

### 1. 确定 `PSTACK_DIR` 绝对路径

将 `PSTACK_DIR` 设为本文件所在目录的绝对路径（例如 `/data/project/jsonhcs/AgentBase/pstack`）。

### 2. 软链到共享技能中心 `$HOME/.agents/`

将 `pstack/skills/*` 逐个软链到 `$HOME/.agents/skills/`（**不要覆盖** `$HOME/.agents/skills/` 中已有的非 pstack 技能，如 `orchestration`），并将 `pstack-models.md` 软链到 `$HOME/.agents/pstack-models.md`：

```bash
PSTACK_DIR="$(cd "$(dirname "<path-to-this-INSTALL.md>")" && pwd)"

mkdir -p "$HOME/.agents/skills"
for skill_dir in "$PSTACK_DIR"/skills/*; do
  name="$(basename "$skill_dir")"
  ln -sfn "$skill_dir" "$HOME/.agents/skills/$name"
done

ln -sfn "$PSTACK_DIR/pstack-models.md" "$HOME/.agents/pstack-models.md"
```

### 3. 软链到本机各 Agent IDE / CLI 目录

根据本机已安装的 Agent 环境，将 `$HOME/.agents/skills/<name>` 软链到对应目录（不存在的目录按需创建）：

- **Codex**：`$HOME/.codex/skills/`
- **Cursor**：`$HOME/.cursor/skills/` 及 `$HOME/.cursor/agents/`
- **Claude Code**：`$HOME/.claude/skills/` 及 `$HOME/.claude/agents/`
- **Antigravity**：`$HOME/.gemini/config/skills/`
- **DeepSeek (DSH)**：`$HOME/.dsh/skills/`

```bash
for target in \
  "$HOME/.codex/skills" \
  "$HOME/.cursor/skills" \
  "$HOME/.claude/skills" \
  "$HOME/.gemini/config/skills" \
  "$HOME/.dsh/skills"; do
  mkdir -p "$target"
  for skill_dir in "$PSTACK_DIR"/skills/*; do
    name="$(basename "$skill_dir")"
    ln -sfn "$HOME/.agents/skills/$name" "$target/$name"
  done
done

mkdir -p "$HOME/.claude/agents" "$HOME/.cursor/agents"
for agent_file in "$PSTACK_DIR"/agents/*.md; do
  name="$(basename "$agent_file")"
  ln -sfn "$agent_file" "$HOME/.claude/agents/$name"
  ln -sfn "$agent_file" "$HOME/.cursor/agents/$name"
done
```

### 4. 接入 Noodle 工程（如本机使用 Noodle）

> **注意**：Noodle 扫描技能目录时不跟随子目录软链，因此 `.noodle.toml` 必须直接填入真实的 `pstack/skills` 绝对路径（而不是仅靠 `$HOME/.agents/skills` 里的软链）。

在每个接入 Noodle 的项目根目录 `.noodle.toml` 中，将 `[skills].paths` 配置为：

```toml
[skills]
paths = [".agents/skills", "/root/.agents/skills", "<PSTACK_DIR>/skills"]
# 例如：paths = [".agents/skills", "/root/.agents/skills", "/data/project/jsonhcs/AgentBase/pstack/skills"]
```

### 5. 模型配置适配（可选）

如果新服务器的可用模型档位与当前 `pstack-models.md` 不同，在对应 Agent 中运行 `/setup-pstack` 重新生成模型映射（Cursor / Claude Code 可在各自端内单独跑一次生成 `.mdc` / `rules/pstack-models.md`）。

---

## 安装验收检查（必跑）

执行以下命令确认软链与相对路径均正常：

```bash
# 1. 确认 poteto-mode 真实路径指向 AgentBase/pstack/skills/poteto-mode
readlink -f "$HOME/.agents/skills/poteto-mode"

# 2. 确认相对路径 ../blast-radius/SKILL.md 可正常解析
test -f "$(readlink -f "$HOME/.agents/skills/poteto-mode")/../blast-radius/SKILL.md" && echo "OK: relative skills path valid"

# 3. 确认模型配置软链有效
readlink -f "$HOME/.agents/pstack-models.md"

# 4. 如本机装有 noodle，确认能识别到全部 pstack 技能
command -v noodle >/dev/null && noodle skills list --project-dir <你的项目路径> | grep -E "poteto-mode|blast-radius|how"
```
