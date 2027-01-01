# Brainmaxxing 本地安装与恢复指南（Codex / Antigravity / Cursor / Orca）

本目录（`AgentBase/brainmaxxing/`）是跨会话持久化记忆系统与知识库的**唯一真源**。
所有业务项目（`/data/project/Web`、`/data/project/CodingAgent` 及它们的 Orca / Codex / Noodle worktrees）均**不在业务仓库内保存任何记忆文件**，全部外置到 `vault/` 中统一由 `AgentBase` 做 Git 版本管理。

## 目录结构

- `hooks/`：`resolve-brain-dir.sh`（基于 `git-common-dir` 自动识别主仓及所有 Orca/Codex/Noodle worktree）、`inject-brain.sh`（Codex `SessionStart` 注入）、`auto-index-brain.sh`（并发安全自动重建 `index.md`）。
- `rules/`：全局与 Cursor 规则模板。
- `skills/`：`brain`、`brain-reflect`（避免与 `pstack/skills/reflect` 重名）、`meditate`、`ruminate`。
- `vault/`：Obsidian 知识库根目录（`shared/` + `projects/Web/` + `projects/CodingAgent/`）。

## 安装 / 恢复步骤

```bash
BM_DIR="/data/project/jsonhcs/AgentBase/brainmaxxing"
chmod +x "$BM_DIR"/hooks/*.sh "$BM_DIR"/skills/meditate/scripts/*.sh "$BM_DIR"/skills/ruminate/scripts/*.py

# 1. 软链技能到共享中心及 Codex / Antigravity / Cursor（不写入 Claude）
mkdir -p "$HOME/.agents/skills" "$HOME/.codex/skills" "$HOME/.gemini/config/skills" "$HOME/.cursor/skills"
for skill_dir in "$BM_DIR"/skills/*; do
  name="$(basename "$skill_dir")"
  ln -sfn "$skill_dir" "$HOME/.agents/skills/$name"
  ln -sfn "$HOME/.agents/skills/$name" "$HOME/.codex/skills/$name"
  ln -sfn "$HOME/.agents/skills/$name" "$HOME/.gemini/config/skills/$name"
  ln -sfn "$HOME/.agents/skills/$name" "$HOME/.cursor/skills/$name"
done

# 2. 软链全局规则（Antigravity + Codex + Cursor）
mkdir -p "$HOME/.gemini/config/rules" "$HOME/.cursor/rules"
ln -sfn "$BM_DIR/rules/brainmaxxing.md" "$HOME/.gemini/config/rules/brainmaxxing.md"
ln -sfn "$BM_DIR/rules/brainmaxxing.md" "$HOME/.codex/AGENTS.md"
ln -sfn "$BM_DIR/rules/brainmaxxing.md" "$HOME/.cursor/rules/brainmaxxing.md"

# 3. 业务仓库接入 Cursor 本地规则（写入 .git/info/exclude，保持业务仓 git status 干净）
ln -sfn "$BM_DIR/rules/cursor-web.mdc" /data/project/Web/.cursor/rules/brainmaxxing.mdc
ln -sfn "$BM_DIR/rules/cursor-codingagent.mdc" /data/project/CodingAgent/.cursor/rules/brainmaxxing.mdc
grep -qxF '.cursor/rules/brainmaxxing.mdc' /data/project/Web/.git/info/exclude || echo '.cursor/rules/brainmaxxing.mdc' >> /data/project/Web/.git/info/exclude
grep -qxF '.cursor/rules/brainmaxxing.mdc' /data/project/CodingAgent/.git/info/exclude || echo '.cursor/rules/brainmaxxing.mdc' >> /data/project/CodingAgent/.git/info/exclude
```

4. **Codex Hooks**：在 `~/.codex/hooks.json` 的 `SessionStart` 中追加 `inject-brain.sh`，在 `PostToolUse` 中追加 `auto-index-brain.sh`（保留已有 Orca hooks）。
5. **Noodle**：在 `/data/project/Web/.noodle.toml` 和 `/data/project/CodingAgent/.noodle.toml` 的 `[skills].paths` 中加入 `"/data/project/jsonhcs/AgentBase/brainmaxxing/skills"`。
