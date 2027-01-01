# pstack model configuration. One line per role. Delete a line to fall back to the skill default.
# `inherit-parent` or `auto` as a value: the role runs on the parent chat model (omit the subagent `model` and spawn a general-purpose subagent). Alias entries in a panel list still count toward its fan-out.
# For `<model> <effort>`, pass both as `model` and `reasoning_effort` to Codex spawn_agent with `fork_turns="none"`.
# defaults: 3
# budget: large (xhigh)
feature, refactoring: gpt-6.3-astra xhigh
bug-fix: gpt-6.3-astra xhigh
perf-issue: gpt-6.3-astra xhigh
hillclimb: gpt-6.3-astra xhigh
judgment and prose: gpt-6.3-astra xhigh
arena runners: gpt-6.3-astra high, gpt-6.2-astra high
arena cross-judge pool: inherit-parent, inherit-parent
swarm workers: gpt-6.2-sol high
interrogate reviewers: gpt-6.3-astra high, gpt-6.2-astra high
