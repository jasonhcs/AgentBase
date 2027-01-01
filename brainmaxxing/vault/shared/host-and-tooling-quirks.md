# Host Environment & Tooling Quirks

## Linux Host Disk, Swap & Docker
- Host has **0B Swap**; `/` (root) and `/data` are separate physical disks.
- `/tmp` is bind-mounted to `/data/tmp` (via `systemctl mask tmp.mount` + `/etc/fstab`); never symlink `/tmp` (breaks POSIX, `systemd-tmpfiles`, `bwrap`, and Docker). `TMPDIR=/data/tmp` and `GOCACHE=/data/cache/go-build` are configured in `/etc/profile.d/custom-tmp.sh`.
- Never leave large temporary verification directories in `/root` or `/var/tmp` (use `$TMPDIR` and clean up via `trap`; `/usr/local/sbin/disk-auto-cleanup.py` runs daily at 04:00 with a 72h TTL).
- Docker cleanup must be conservative: never bulk-remove running containers; preserve `/data/project/ai-dev-platform/.local`.

## Noodle CLI & Scheduler Gotchas
- `.git/info/exclude` must list `.worktrees`, `.noodle`, `.agents` **without trailing slashes** — Noodle runs `git check-ignore .worktrees` before creating worktrees, and a trailing slash causes a false negative that makes Noodle dirty `.gitignore` and block `worktree merge`.
- Noodle `[skills].paths` **does not follow symlinked subdirectories**; list the physical source directory (e.g. `/data/project/jsonhcs/AgentBase/pstack/skills`) directly.
- Avoid 90s idle-spin during `supervised` / `pending-review`: `backlog-sync` must pause/return empty while review is pending.
- Noodle Web hardcodes `127.0.0.1` and checks `localhost` WebSocket Origin; LAN access requires an Nginx reverse proxy forwarding `Upgrade` and rewriting `Origin`.

## Agent & Subagent Quirks
- Antigravity read-only subagents running ~100 sequential steps / >220k tokens hit `404 Requested entity was not found` (upstream cache expiry). Split large audits into lightweight orthogonal parallel subagents (<50 steps each).
- When asked about "CLI version" or updates, distinguish host/IDE CLIs (`agy`, `codex`, SSH hub server) from business CLIs (`agent-cli` / `@tencent/lightgame-cli`).
- Changing subagent model in the Antigravity UI mid-turn takes effect on the next user message, not mid-turn.
