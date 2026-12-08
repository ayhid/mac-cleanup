---
last_mapped_commit: 682bb2a1c778b9f48dc0635f6d7a8aa476ddbda7
last_mapped_at: 2026-12-08
---
# External Integrations

**Analysis Date:** 2026-12-08

## APIs & External Services

**Claude Code (host platform):**
- Plugin host. The plugin is loaded by Claude Code via `.claude-plugin/plugin.json` and `hooks/hooks.json`.
- Hook invocation contract: JSON on stdin, run as `/usr/bin/python3 -I -B ${CLAUDE_PLUGIN_ROOT}/hooks/guard.py` and `.../log_action.py`.
- Subagent: `agents/mac-analyzer.md` (tools: Bash, Read, Glob, Grep).
- Used in CI: `@anthropic-ai/claude-code@2.1.337` for `claude plugin validate .` (`.github/workflows/ci.yml`).
- Auth: managed by Claude Code; no credentials in this repo.

**GitHub (distribution and release):**
- Plugin installed from GitHub: `/plugin marketplace add ayhid/mac-cleanup` (see `README.md`).
- Release automation: semantic-release pushes tags, commits, the changelog, and GitHub releases (`.github/release/release.config.cjs`, plugin `@semantic-release/github`).
- Auth: `secrets.GITHUB_TOKEN` in `.github/workflows/ci.yml` (job permission `contents: write`).
- Actions used: `actions/checkout` and `actions/setup-node`, pinned by SHA.

**Mole (optional third-party cleanup tool):**
- Source: https://github.com/tw93/Mole, invoked as the local binary `mo`.
- Only `mo clean --dry-run` is executed (`scripts/maccleanup/scanners/mole.py`, timeout 900 s). Its output is parsed; approved paths are removed through the plugin's own quarantine flow.
- Controlled by config key `mole`: `auto` or `off`.

**Docker (optional, local daemon):**
- CLI: `docker info`, `docker image prune`, `docker builder prune`, `docker container rm`, `docker volume rm`, `docker system df`-style listing (`scripts/maccleanup/commands.py`, `scripts/maccleanup/scanners/docker.py`).
- Daemon identity is recorded at scan time and rechecked before apply (`commands.docker_daemon`, `apply.py`).
- Docker Desktop disk image `~/Library/Containers/com.docker.docker/Data/vms/0/data/Docker.raw` is report-only; the code only suggests a reclaim command.
- Irreversible: container, volume, and image removal require a second confirmation.

**Apple developer tools (local, optional):**
- `xcrun simctl` for iOS simulator listing, `simctl delete unavailable`, and `simctl runtime delete` (`scripts/maccleanup/scanners/xcode.py`, `commands.py`).
- `brew` / Homebrew: `brew --prefix` for detection (`env.py`), `brew cleanup` (`commands.py`). Homebrew analytics and auto-update disabled for child processes.

**macOS system services (local):**
- `diskutil info -plist /` - disk health (`scanners/health.py`).
- `tmutil listlocalsnapshots /` - Time Machine local snapshots (`scanners/health.py`).
- `osascript` - JXA for disk capacity, and System Events for login items (`scanners/health.py`). This triggers a macOS Automation permission prompt when first used.
- `lsof` - open-file check before moving files (`scripts/maccleanup/apply.py`, `env.py`).

## Data Storage

**Databases:**
- Not applicable. No database client or server is used.

**File Storage:**
- Local filesystem only, under the user's home directory:
  - `~/.mac-cleanup/config.json` - user configuration (`scripts/maccleanup/config.py`)
  - `~/.mac-cleanup/plans/<id>.json` - scan plans
  - `~/.mac-cleanup/quarantine/<batch>/` - moved files awaiting purge
  - `~/.mac-cleanup/log.jsonl` - action log (`scripts/maccleanup/actionlog.py`)
  - `healthLogPath` (config, optional) - health log location
- Optional NAS offload (`scripts/maccleanup/offload.py`):
  - Target is a mounted volume at `nas.mountPath` (config). The code checks the mount exists and free space (`shutil.disk_usage`, 100 MB reserve).
  - Copy is verified by hash. When `nas.ssh.host` and `nas.ssh.remotePath` are set, the remote hash is checked with `ssh -o BatchMode=yes -o ConnectTimeout=10 -- <host>`. Both must be set or both empty.
  - The original file is quarantined only after verification succeeds.

**Caching:**
- None. No cache service. Package caches (npm, Yarn, pnpm, bun, pip, Cargo, Homebrew, Xcode DerivedData, Rosetta cache) are scanned as cleanup targets, not used by the tool.

## Authentication & Identity

**Auth Provider:**
- Not applicable. The tool has no user accounts or login.
- Local SSH access to the NAS (optional) relies on the user's existing SSH keys and agent with `BatchMode=yes` (no interactive prompts). Keys are never read by this code; `~/.ssh` is on the denylist (`scripts/maccleanup/denylist.py`).

## Monitoring & Observability

**Error Tracking:**
- None.

**Logs:**
- Local JSON Lines action log at `~/.mac-cleanup/log.jsonl`, written by `scripts/maccleanup/actionlog.py` (file mode `0600`).
- PostToolUse hook `hooks/log_action.py` appends Bash invocations of the plugin's apply calls to the same log.
- Test-only: fake runner in `scripts/maccleanup/env.py` (`Runner`) is replaced in tests.

## CI/CD & Deployment

**Hosting:**
- GitHub repository `ayhid/mac-cleanup`. Distributed as a Claude Code plugin/marketplace; no deployment target.

**CI Pipeline:**
- GitHub Actions, `.github/workflows/ci.yml`:
  - `test` job, matrix `macos-15-intel` and `macos-latest`: Bash syntax check, unit and hook tests, JSON schema checks, launcher smoke test (`scripts/mac-cleanup env`, and `scan dev --dry-run` with a temp `HOME`), `claude plugin validate .`.
  - `release` job (Ubuntu, push to `main` or `alpha` only, needs `test`): requires a `v*` tag, installs Yarn deps, runs semantic-release. Concurrency group `release`.
- Triggers: `push` and `pull_request`. Workflow permissions: `contents: read` by default; `contents: write` on the release job.

## Environment Configuration

**Required env vars:**
- None for the application.
- Optional process env influences: `PATH` (absolute entries only are used), `HOME` (used for the state directory, overridable in tests), `PYTHON*` variables are ignored because of `-I`.
- CI: `GITHUB_TOKEN`, `GITHUB_REF_NAME` (read by `release.config.cjs`).

**Secrets location:**
- No application secrets. Release job uses the built-in `secrets.GITHUB_TOKEN`.
- No `.env` or credential files are present in the repository. Not detected.

## Webhooks & Callbacks

**Incoming:**
- None. No HTTP server or endpoints.

**Outgoing:**
- None. No HTTP requests are made by the code. Network access is limited to what the external tools do themselves (e.g. `brew`, `docker`, `ssh` to the configured NAS host, and the semantic-release job talking to GitHub in CI).

---

*Integration audit: 2026-12-08*
