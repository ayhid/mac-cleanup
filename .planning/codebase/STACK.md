---
last_mapped_commit: 682bb2a1c778b9f48dc0635f6d7a8aa476ddbda7
last_mapped_at: 2026-12-08
---
# Technology Stack

**Analysis Date:** 2026-12-08

## Languages

**Primary:**
- Python 3 (standard library only) - all runtime logic in `scripts/main.py` and `scripts/maccleanup/` (CLI, planning, apply, quarantine, scanners), hooks in `hooks/guard.py` and `hooks/log_action.py`, and tests in `tests/`.

**Secondary:**
- Bash - launcher `scripts/mac-cleanup` (must stay Bash 3.2 compatible; CI checks with `/bin/bash -n`).
- Markdown with YAML frontmatter - Claude Code plugin skills in `skills/*/SKILL.md` and agent `agents/mac-analyzer.md`.
- JSON - plugin/marketplace manifests in `.claude-plugin/`, hook config in `hooks/hooks.json`, JSON Schemas in `schemas/`.
- JavaScript (CommonJS) - semantic-release config only, `.github/release/release.config.cjs`.

## Runtime

**Environment:**
- macOS only (Intel `x86_64` and Apple Silicon `arm64`). Architecture and macOS version are detected at run time (`scripts/maccleanup/env.py`).
- Python interpreter: `/usr/bin/python3` (shipped with Xcode Command Line Tools). The launcher falls back to `python3` on PATH only if `/usr/bin/python3` is not executable.
- Python is always invoked with `-I -B` (isolated mode, no bytecode writes), e.g. in `scripts/mac-cleanup` and `hooks/hooks.json`.
- Node.js 24 is used only in CI for the release job (`.github/workflows/ci.yml`). No `.nvmrc` or `.tool-versions` in the repo.

**Package Manager:**
- No application package manager. No `package.json`, `requirements.txt`, or `pyproject.toml` at the root.
- Release tooling: Yarn 4.12.0 (corepack) in `.github/release/`, with `.github/release/yarn.lock` present (lockfile present; installed with `yarn install --immutable`).
- Lockfile for the application: Not applicable (no runtime dependencies).

## Frameworks

**Core:**
- Claude Code plugin system - the repo is a plugin (`.claude-plugin/plugin.json`) and a single-plugin marketplace (`.claude-plugin/marketplace.json`). Provides slash commands via `skills/`, a subagent in `agents/`, and lifecycle hooks in `hooks/hooks.json`.
- Hand-written CLI in `scripts/maccleanup/cli.py` with `argparse`, dispatched from `scripts/main.py`.

**Testing:**
- `unittest` (standard library) - run via `python3 -B -m unittest discover -s tests -v`. Test modules: `tests/test_*.py`, shared helpers in `tests/helpers.py`.
- Schema validation: custom minimal JSON Schema subset checker in `tests/validate_json.py` (no jsonschema dependency).

**Build/Dev:**
- No build step. The plugin is executed directly from source.
- semantic-release 25.0.9 with plugins `@semantic-release/commit-analyzer` 13.0.1, `release-notes-generator` 14.1.1, `changelog` 7.0.0, `exec` 7.1.0, `git` 11.0.1, `github` 12.0.11 (`.github/release/package.json`, config `.github/release/release.config.cjs`). Branches: `main` (stable) and `alpha` (prerelease).
- `@anthropic-ai/claude-code` 2.1.337 installed globally in CI to run `claude plugin validate .`.

## Key Dependencies

**Critical (Python standard library modules used):**
- `subprocess`, `shutil` (`scripts/maccleanup/env.py`) - the only way external tools are run. All calls go through the `Runner` class, which sets a restricted PATH (absolute entries only) and `GIT_ALLOW_PROTOCOL=none`.
- `plistlib` - parses macOS plist output (e.g. `diskutil info -plist`).
- `zipfile`, `hashlib`, `concurrent.futures`, `tempfile`, `plistlib`, `unicodedata`, `fnmatch`, `shlex`, `json`, `argparse` - used across scanners and planning.

**External command-line tools (optional, detected at run time; a missing tool is reported and skipped):**
- `brew` - Homebrew prefix detection (`env.py`) and `brew cleanup` (`scripts/maccleanup/commands.py`).
- `docker` - image/builder/container/volume pruning and `docker info` (`commands.py`, `scanners/docker.py`).
- `xcrun simctl` - simulator listing and deletion (`scanners/xcode.py`, `commands.py`).
- `mo` (Mole, https://github.com/tw93/Mole) - only `mo clean --dry-run` is run (`scanners/mole.py`).
- `git` - repo safety checks (`scripts/maccleanup/denylist.py`).
- `lsof` - open-file checks (`env.py` sets `LC_ALL=en_US.UTF-8` for it).
- macOS system tools: `diskutil`, `tmutil`, `osascript` (JXA and System Events for login items) - `scanners/health.py`.
- `ssh` - optional read-only hash verification of media offloaded to a NAS (`scripts/maccleanup/offload.py`), run with `BatchMode=yes`.

**Infrastructure:**
- GitHub Actions - CI and release (`.github/workflows/ci.yml`). Actions are pinned by commit SHA (`actions/checkout`, `actions/setup-node`).

## Configuration

**Environment:**
- No environment variables are required by the application. Child processes receive `HOMEBREW_NO_AUTO_UPDATE=1`, `HOMEBREW_NO_ANALYTICS=1`, `GIT_OPTIONAL_LOCKS=0`, `GIT_NO_LAZY_FETCH=1` (`scripts/maccleanup/env.py`).
- `.gitignore` lists `.env`, but no `.env` file is used by the code. Not detected in the repository.
- CI release job reads `GITHUB_TOKEN` from `secrets.GITHUB_TOKEN`.

**Runtime state and user config:**
- User config: `~/.mac-cleanup/config.json` (path built in `scripts/maccleanup/config.py`), validated against `schemas/config.schema.json`. Keys include `thresholds`, `projectRoots`, `personalRoots`, `extraDenylist`, `nas`, `healthLogPath`, `mole` (`auto|off`), `guard` (`cleanup-sessions|always`).
- Plans: `~/.mac-cleanup/plans/<id>.json` (schema `schemas/plan.schema.json`).
- Quarantine: `~/.mac-cleanup/quarantine/<batch>/`.
- Action log: `~/.mac-cleanup/log.jsonl`, opened with mode `0600` (`scripts/maccleanup/actionlog.py`).

**Build:**
- `.claude-plugin/plugin.json` - plugin manifest; `version` is rewritten at release by `.github/release/set_version.py`.
- `.claude-plugin/marketplace.json` - marketplace entry (`source: "./"`).
- `hooks/hooks.json` - hook wiring for `UserPromptSubmit`, `PreToolUse` (matcher `Bash|Monitor|Read|Write|Edit|MultiEdit|NotebookEdit|Glob|Grep`), `PostToolUse` (matcher `Bash`).
- `.github/release/release.config.cjs` - semantic-release configuration.

## Platform Requirements

**Development:**
- macOS with Xcode Command Line Tools (for `/usr/bin/python3`).
- Bash 3.2 compatible shell for `scripts/mac-cleanup`.
- Optional: Docker, Xcode, Homebrew, Mole.
- Tests run with the system Python: `/usr/bin/python3 -B -m unittest discover -s tests -v`.

**Production:**
- Distributed as a Claude Code plugin installed from GitHub (`ayhid/mac-cleanup`). No server or hosting target.
- Runs locally on the user's Mac, invoked through Claude Code slash commands (`/mac-cleanup:scan`, `:clean`, `:report`, `:quarantine`) or directly via `scripts/mac-cleanup`.

---

*Stack analysis: 2026-12-08*
