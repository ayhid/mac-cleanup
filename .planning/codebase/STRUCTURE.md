---
last_mapped_commit: 682bb2a1c778b9f48dc0635f6d7a8aa476ddbda7
last_mapped_at: 2026-12-08
---
# Codebase Structure

**Analysis Date:** 2026-12-08

## Directory Layout

```
mac-cleanup/
├── .claude-plugin/          # Claude Code plugin + marketplace manifests
├── .github/
│   ├── release/             # semantic-release config, npm stub, yarn lockfile, set_version.py
│   └── workflows/           # ci.yml (Intel + Apple Silicon macOS runners)
├── agents/                  # Claude subagent definitions (mac-analyzer.md)
├── hooks/                   # Claude Code hook scripts + hooks.json
├── schemas/                 # JSON schemas: config, plan, plugin, marketplace
├── scripts/                 # Launcher and Python package (stdlib only)
│   └── maccleanup/          # Core package
│       └── scanners/        # One module per scanner
├── skills/                  # Claude Code skills (SKILL.md per skill)
│   ├── clean/
│   ├── mac-cleanup-knowledge/
│   │   └── references/      # Apple Silicon, Intel, uninstalled-apps notes
│   ├── quarantine/
│   ├── report/
│   └── scan/
├── tests/                   # unittest suite + JSON validator
├── CHANGELOG.md
├── LICENSE
├── README.md
└── .gitignore
```

Note: 68 files are tracked in git. `.planning/codebase/` is the output location for these documents and is not part of the source tree.

## Directory Purposes

**`scripts/`:**
- Purpose: Everything that executes at runtime.
- Contains: `mac-cleanup` (Bash launcher), `main.py` (Python shim), and the `maccleanup` package.
- Key files: `scripts/mac-cleanup`, `scripts/main.py`

**`scripts/maccleanup/`:**
- Purpose: Domain logic, organized by responsibility.
- Contains: `cli.py` (entry), `env.py`, `config.py`, `plan.py`, `apply.py`, `quarantine.py`, `denylist.py`, `commands.py`, `offload.py`, `actionlog.py`, `sizes.py`, `names.py`
- Key files: `cli.py` (dispatch), `apply.py` (execution), `denylist.py` (safety), `plan.py` (plan model)

**`scripts/maccleanup/scanners/`:**
- Purpose: Analysis modules, one per concern.
- Contains: `__init__.py` (registry `SCANNERS`, `run`), `common.py` (`Scan`, `Skip`, `children`, `holds_state`), and 14 scanner modules.
- Key files: `scanners/__init__.py`, `scanners/common.py`

**`hooks/`:**
- Purpose: Claude Code runtime guards and logging.
- Contains: `guard.py` (UserPromptSubmit and PreToolUse), `log_action.py` (PostToolUse), `hooks.json`.

**`skills/`:**
- Purpose: User-facing workflows (slash commands and knowledge).
- Contains: one directory per skill with a `SKILL.md`. `mac-cleanup-knowledge/references/` holds reference notes.

**`agents/`:**
- Purpose: Read-only analyst subagent.
- Contains: `mac-analyzer.md`.

**`schemas/`:**
- Purpose: Contracts for JSON artifacts, validated in CI.
- Contains: `config.schema.json`, `plan.schema.json`, `plugin.schema.json`, `marketplace.schema.json`.

**`tests/`:**
- Purpose: Unit, hostile-input, hook, and release tests.
- Contains: `helpers.py` (fake context and runner), `test_*.py`, `validate_json.py`.

**`.github/release/`:**
- Purpose: Automated versioning and release. Includes a Node-based semantic-release setup with a `npm-stub`.

## Key File Locations

**Entry Points:**
- `scripts/mac-cleanup`: Bash launcher used by all skills and the agent.
- `scripts/main.py`: Python entry that calls `maccleanup.cli.main`.
- `hooks/guard.py`: Claude Code guard entry.
- `hooks/log_action.py`: Claude Code action-log entry.

**Configuration:**
- `.claude-plugin/plugin.json`: Plugin metadata, version `0.1.0`.
- `.claude-plugin/marketplace.json`: Marketplace listing.
- `hooks/hooks.json`: Hook wiring.
- `schemas/config.schema.json`: User config shape. Runtime config is at `~/.mac-cleanup/config.json`, outside the repo.
- `.github/release/release.config.cjs`: Release configuration.
- `.gitignore`: Ignores `__pycache__/`, `.env`, `*.log`, `node_modules/`, `/tmp/`.

**Core Logic:**
- `scripts/maccleanup/cli.py`: Subcommand dispatch.
- `scripts/maccleanup/apply.py`: Apply engine.
- `scripts/maccleanup/plan.py`: Plan build, save, load.
- `scripts/maccleanup/quarantine.py`: Reversible deletion, restore, purge.
- `scripts/maccleanup/denylist.py`: Safety rules and git guard.
- `scripts/maccleanup/commands.py`: Allow-listed external commands.
- `scripts/maccleanup/offload.py`: NAS offload.
- `scripts/maccleanup/scanners/*.py`: Analysis.

**Testing:**
- `tests/test_scan_plan.py`: Scan and plan behaviour.
- `tests/test_apply_quarantine.py`: Apply and quarantine behaviour.
- `tests/test_env_denylist.py`: Environment detection and denylist rules.
- `tests/test_hostile_input.py`: Adversarial inputs.
- `tests/test_hooks.py`: Hook guard behaviour.
- `tests/test_release.py`: Release tooling.
- `tests/validate_json.py`: Schema checks (run in CI).
- `tests/helpers.py`: Shared fixtures.

## Naming Conventions

**Files:**
- Python modules: `snake_case.py`, named by domain noun or verb (`apply.py`, `quarantine.py`, `app_leftovers.py`).
- Scanner modules: named after the scanner registry key, so `("docker", ...)` maps to `scanners/docker.py`. Keep these in sync.
- Tests: `test_<area>.py` under `tests/`.
- Skills: `skills/<name>/SKILL.md`, lowercase, hyphenated directory names.
- Reference notes: lowercase, hyphenated (`apple-silicon.md`).

**Directories:**
- Lowercase, single word or hyphenated (`mac-cleanup-knowledge`), except the Python package, which uses `maccleanup` with no hyphen so that it is importable.

**Identifiers:**
- Plan entries: `e-NNNN` (`scripts/maccleanup/plan.py:build`).
- Plan ids: `YYYYMMDD-HHMMSS[-n]`.
- Quarantine batches use the same timestamp format.

## Where to Add New Code

**New scanner:**
1. Create `scripts/maccleanup/scanners/<name>.py` with `def scan(shared)` returning entries built with `shared.add(...)` or `plan.entry(...)`. Raise `Skip` when a tool or path is absent.
2. Register it in the `SCANNERS` tuple in `scripts/maccleanup/scanners/__init__.py` with the correct category (`dev`, `system`, `personal`, or `health`).
3. Add a test in `tests/test_scan_plan.py` and, if it touches paths, a case in `tests/test_hostile_input.py`.
4. Document the safety tier rationale in `skills/mac-cleanup-knowledge/SKILL.md` or the references.

**New external command for cleanup:**
- Add the argv builder to `COMMANDS` in `scripts/maccleanup/commands.py`, with input validation regexes. Add a test to `tests/test_apply_quarantine.py`.

**New safety rule:**
- Add it to `scripts/maccleanup/denylist.py` (home-relative lists or absolute lists). Add a test to `tests/test_env_denylist.py`.

**New CLI subcommand:**
- Add the parser in `_parser()` and a `_name(ctx, args)` handler in `scripts/maccleanup/cli.py`, then register it in the dispatch dict in `main`.

**New skill:**
- Create `skills/<name>/SKILL.md` with frontmatter (`name`, `description`, optional `argument-hint`, `disable-model-invocation`). Invoke the script only through `"${CLAUDE_PLUGIN_ROOT}/scripts/mac-cleanup"`.

**New hook:**
- Add the script under `hooks/` and wire it in `hooks/hooks.json`. Run it with `/usr/bin/python3 -I -B`. Add a test to `tests/test_hooks.py`.

**Utilities:**
- Shared path and size helpers: `scripts/maccleanup/sizes.py`. Naming helpers: `scripts/maccleanup/names.py`. Scanner helpers: `scripts/maccleanup/scanners/common.py`.

## Special Directories

**`~/.mac-cleanup/` (runtime, outside the repo):**
- Purpose: Config, plans (`plans/`), quarantine batches (`quarantine/`), and action log (`log.jsonl`).
- Generated: Yes, at runtime.
- Committed: No.

**`.planning/codebase/`:**
- Purpose: Codebase mapping documents for GSD workflows.
- Generated: Yes.
- Committed: Per project policy.

**`scripts/maccleanup/__pycache__/` and other `__pycache__/`:**
- Purpose: Python bytecode. The launcher uses `-B` to avoid writing it.
- Generated: Yes, if Python writes it from tests.
- Committed: No (ignored by `.gitignore`).

**`.github/release/node_modules/` and `.yarn/`:**
- Purpose: Release tool dependencies.
- Generated: Yes.
- Committed: No (ignored by `.gitignore`).

---

*Structure analysis: 2026-12-08*
