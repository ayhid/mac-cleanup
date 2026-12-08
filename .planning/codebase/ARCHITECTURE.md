---
last_mapped_commit: 682bb2a1c778b9f48dc0635f6d7a8aa476ddbda7
last_mapped_at: 2026-12-08
---
<!-- refreshed: 2026-12-08 -->
# Architecture

**Analysis Date:** 2026-12-08

## System Overview

```text
┌──────────────────────────────────────────────────────────────────────┐
│  Claude Code plugin layer (prompts, hooks, agent)                     │
│  `skills/*/SKILL.md`  `agents/mac-analyzer.md`  `hooks/hooks.json`    │
├──────────────────────────────┬───────────────────────────────────────┤
│  Guard hooks                  │  Shell launcher (only allowed command) │
│  `hooks/guard.py`             │  `scripts/mac-cleanup` → `main.py`     │
│  `hooks/log_action.py`        │                                        │
└──────────────────────────────┴───────────────┬───────────────────────┘
                                                ▼
┌──────────────────────────────────────────────────────────────────────┐
│  CLI dispatch: `scripts/maccleanup/cli.py` (argparse subcommands)     │
│  env · config · scan · show · apply · report · quarantine             │
└──────┬─────────────────┬──────────────────┬──────────────────┬───────┘
       ▼                 ▼                  ▼                  ▼
┌────────────┐   ┌────────────────┐  ┌──────────────┐  ┌────────────────┐
│ Scanners   │   │ Plan store     │  │ Apply engine │  │ Quarantine     │
│ `scanners/`│──▶│ `plan.py`      │─▶│ `apply.py`   │─▶│ `quarantine.py`│
│ (14 plugins│   │ JSON plan file │  │ rechecks     │  │ batches, undo  │
│  in pool)  │   │ `~/.mac-cleanup│  │ denylist and │  │ retention purge│
└─────┬──────┘   │  /plans/`      │  │ identity     │  └────────────────┘
      │          └────────────────┘  └──────┬───────┘
      ▼                                      ▼
┌──────────────────────────────────────────────────────────────────────┐
│  Cross-cutting: `denylist.py` (safety), `env.py` (host + runner),     │
│  `config.py` (~/.mac-cleanup/config.json), `actionlog.py` (JSONL),    │
│  `sizes.py`, `commands.py` (allow-listed external commands),          │
│  `offload.py` (NAS copy + verify), `names.py`                         │
└──────────────────────────────────────────────────────────────────────┘
```

## Pattern Overview

**Overall:** Plan-then-confirm pipeline. A deterministic Python core produces a
reviewable JSON plan; an LLM-driven Claude Code layer presents it and asks for
approval; only approved entries are applied, and every destructive step is
routed through quarantine (reversible) unless it is an explicitly irreversible
command.

**Key Characteristics:**
- Two-phase design: `scan` writes a plan and changes nothing else; `apply` acts only on named entry ids or groups from that plan.
- Zero third-party Python dependencies. Runs under the system `/usr/bin/python3` with `-I -B`, and the launcher is Bash 3.2 compatible (`scripts/mac-cleanup`).
- Safety is enforced in code at use time, not only at plan time: `apply.py` re-runs denylist and identity checks before every move (see `_Applier` in `scripts/maccleanup/apply.py`).
- Scanners are independent functions registered in a tuple; failures are isolated per scanner and recorded as `ok`/`skipped`/`error` status in the plan.
- Claude Code integration is declarative: prompts live in skills, behaviour constraints live in hooks, and the analyst subagent is read-only.
- Persistent state lives under `~/.mac-cleanup/` (`env.state_dir`), not in the repository.

## Layers

**Entry / Launcher:**
- Purpose: Single allowed executable for the plugin and its skills.
- Location: `scripts/mac-cleanup` (bash), `scripts/main.py` (Python shim that puts `scripts/` on `sys.path`).
- Contains: Interpreter selection (`/usr/bin/python3` preferred), `-I -B` flags.
- Depends on: `maccleanup.cli`.
- Used by: All skills (`skills/*/SKILL.md`), `agents/mac-analyzer.md`, CI smoke test (`.github/workflows/ci.yml`).

**CLI / Orchestration:**
- Purpose: Parse subcommands, build the run context, dispatch, and map domain exceptions to exit code 1.
- Location: `scripts/maccleanup/cli.py` (`main`, `_scan`, `_show`, `_apply`, `_report`, `_quarantine`), `scripts/maccleanup/commands.py`.
- Contains: argparse tree, output formatting (`summary_table`, `_emit` JSON).
- Depends on: every domain module below.
- Used by: `scripts/main.py` only.

**Environment Context:**
- Purpose: Describe the host (arch, macOS version, Homebrew prefix, home) and provide an injectable command runner for testability.
- Location: `scripts/maccleanup/env.py`.
- Contains: `Context` (`path`, `sys_path`, `state_dir`, `describe`), `detect()`, `detect_arch()`, a `runner` object with `which` and `run` (120 s default timeout, sanitized child env `_CHILD_ENV`).
- Depends on: nothing internal.
- Used by: nearly all modules receive `ctx` as their first argument.

**Configuration:**
- Purpose: User settings with defaults and merge.
- Location: `scripts/maccleanup/config.py` (`DEFAULTS`, `load`, `project_roots`, `personal_roots`, `config_path`).
- Contains: thresholds (`staleDays` 60, `largeFileMB` 500, `unusedAppDays` 180, `quarantineRetentionDays` 7, etc.), `projectRoots` (empty means auto-detect), `personalRoots` (`~/Downloads`, `~/Movies`), `nas` block, `mole` mode, `guard` mode.
- Depends on: `env.Context`.
- Used by: scanners, apply, quarantine, offload.

**Scanners (analysis):**
- Purpose: Find candidate paths and commands, each tagged with category, kind, tier, size, and reason.
- Location: `scripts/maccleanup/scanners/` (registry in `scanners/__init__.py`), shared helpers in `scanners/common.py` (`Scan` class, `Skip` exception, `children`, `holds_state`).
- Contains: 14 scanners registered in `SCANNERS` as `(name, category, fn)`:
  - dev: `projects`, `package_caches`, `xcode`, `homebrew`, `docker`
  - system: `mole`, `system_caches`, `app_leftovers`, `arch_extras`
  - personal: `media`, `downloads`, `duplicates`, `large_files`
  - health: `health`
- Depends on: `common.Scan` (which wraps `denylist.Denylist`, `denylist.GitGuard`, `config`, `sizes`, `plan.entry`).
- Used by: `scanners.run`, which executes them in a `ThreadPoolExecutor(max_workers=6)`. `system_caches` waits on `mole` so it only runs when Mole did not.

**Plan model and store:**
- Purpose: Canonical, schema-versioned record of everything a scan found.
- Location: `scripts/maccleanup/plan.py`, schema at `schemas/plan.schema.json`.
- Contains: `SCHEMA_VERSION = 1`, `CATEGORIES = (dev, system, personal, health)`, `TIERS = (safe, review, personal, report)`, `entry()` constructor, `dedupe()` (ancestor-aware), `totals()`, `build()` (assigns ids `e-0001…`), `save()`/`load()` under `~/.mac-cleanup/plans/`.
- Depends on: `actionlog.now_iso`, `env`.
- Used by: `cli.py`, `apply.py`, `report`.

**Safety (denylist and git guard):**
- Purpose: Decide whether a path may ever be touched.
- Location: `scripts/maccleanup/denylist.py`.
- Contains: `SECRET_HOME`, `PROTECTED_HOME`, `SECRET_ABSOLUTE`, `PROTECTED_ABSOLUTE` (`/System`), `NEVER_WHOLE_HOME`, `SECRET_PATTERNS`, `PROTECTED_SUFFIXES`, `CREDENTIAL_SUFFIXES`, `REGENERABLE`; `Denylist.check` / `check_contents` / `holds_secret`; `GitGuard` inspects enclosing repositories for uncommitted or moving state (`repo_state`, `enclosing_repo`).
- Depends on: `env.Context`.
- Used by: scanners (through `Scan.add`) and `apply.py` and `quarantine.py` (at use time).

**Apply engine:**
- Purpose: Execute approved entries with rechecks.
- Location: `scripts/maccleanup/apply.py` (`select`, `apply`, `_Applier`, `ApplyError`).
- Contains: group selection (`category:safe`, `category:review`); identity checks where safe-tier entries compare file identity rather than mtime (`_VOLATILE_TIERS = ("safe",)`); irreversible commands gated by `--confirm-irreversible`.
- Depends on: `actionlog`, `commands`, `offload`, `quarantine`, `denylist`, `sizes`.
- Used by: `cli._apply`.

**External command allow-list:**
- Purpose: Map plan entries of `command` kind to fixed argv vectors (no shell).
- Location: `scripts/maccleanup/commands.py` (`COMMANDS`, `ONE_BY_ONE`, `argv_for`, `docker_daemon`); validates Docker ids and UUIDs with regexes.
- Used by: `apply.py`, scanners that report command-based cleanups (`docker`, `homebrew`, `xcode`).

**Quarantine:**
- Purpose: Reversible deletion. Items move into dated batches under `~/.mac-cleanup/quarantine/<YYYYMMDD-HHMMSS>[-n]/` with a manifest.
- Location: `scripts/maccleanup/quarantine.py` (`Batch`, `listing`, `restore`, `purge`, `_delete`).
- Depends on: `denylist` (restore re-checks paths), `actionlog`.
- Used by: `apply.py` (moves in), `cli._quarantine` (list, restore, purge).

**Offload (media to NAS):**
- Purpose: Copy a media file to the configured NAS (mount path or SSH), verify it, then quarantine the original.
- Location: `scripts/maccleanup/offload.py`, with naming helpers in `scripts/maccleanup/names.py`.
- Depends on: `config` (`nas` block), `actionlog`, `sizes`.

**Audit log:**
- Purpose: Append-only JSONL record of every action with fsync.
- Location: `scripts/maccleanup/actionlog.py` writes `~/.mac-cleanup/log.jsonl` (mode 0600).
- Used by: `apply`, `quarantine`, `offload`, `hooks/log_action.py` (Claude Code side).

**Claude Code integration layer:**
- Purpose: Conversational workflow, constraints on shell use, and an analyst subagent.
- Location:
  - Skills: `skills/scan/SKILL.md`, `skills/clean/SKILL.md`, `skills/quarantine/SKILL.md`, `skills/report/SKILL.md`, `skills/mac-cleanup-knowledge/` (with `references/apple-silicon.md`, `references/intel.md`, `references/uninstalled-apps.md`)
  - Agent: `agents/mac-analyzer.md` (read-only; tools Bash, Read, Glob, Grep)
  - Hooks: `hooks/hooks.json` wires `hooks/guard.py` (UserPromptSubmit and PreToolUse) and `hooks/log_action.py` (PostToolUse on Bash).
  - Manifest: `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`
- Depends on: `scripts/mac-cleanup` and the knowledge references.

**Release tooling:**
- Location: `.github/release/` (`release.config.cjs`, `set_version.py`, `package.json`, `yarn.lock`), `.github/workflows/ci.yml`. Not part of the runtime path.

## Data Flow

### Primary Request Path: scan

1. User or skill invokes `"${CLAUDE_PLUGIN_ROOT}/scripts/mac-cleanup" scan [category]` (`scripts/mac-cleanup`).
2. `scripts/main.py` inserts `scripts/` into `sys.path` and calls `maccleanup.cli.main` (`scripts/maccleanup/cli.py:189`).
3. `env.detect()` builds the Context; `config.load(ctx, create=...)` reads or creates `~/.mac-cleanup/config.json`.
4. `scanners.run(ctx, cfg, category, only, progress)` (`scripts/maccleanup/scanners/__init__.py:35`) builds a shared `Scan` with `Denylist` and `GitGuard`, then runs selected scanners in parallel.
5. Each scanner returns entries via `Scan.add`, which calls `Denylist.check` before appending (`scripts/maccleanup/scanners/common.py`).
6. `plan.build` dedupes, sorts by category, tier, kind, size, and assigns ids (`scripts/maccleanup/plan.py:118`).
7. `plan.save` writes JSON to `~/.mac-cleanup/plans/<planId>.json` (skipped with `--dry-run`), and the CLI prints a summary table.

### Secondary Flow: apply

1. Skill `clean` shows the plan (`show --summary`) and the user approves specific ids or groups.
2. `cli._apply` loads the plan (`plan.load`), then calls `apply.apply(ctx, cfg, plan, entry_ids, groups, confirm_irreversible, dry_run)`.
3. `apply.select` resolves ids and groups; `_Applier` rechecks each entry: denylist, realpath containment (`_within`), identity or mtime per tier, then either:
   - moves the path into a new `quarantine.Batch` (`scripts/maccleanup/quarantine.py`), or
   - runs an allow-listed command via `commands.argv_for` (irreversible commands require `--confirm-irreversible`), or
   - offloads media via `offload.py` and then quarantines the original.
4. Each step writes an action record through `actionlog.append`.
5. A `Hook` (`hooks/log_action.py`) records the Bash invocation on the Claude side.

### Undo Flow: quarantine

1. `quarantine list` reads manifests (`quarantine.listing`) and computes held and expired items against `quarantineRetentionDays`.
2. `quarantine restore <batch> [--entry]` checks the original location against the denylist (`_restore_problem`) and moves items back.
3. `quarantine purge` deletes expired batches (`quarantine.purge`), with `--dry-run` support.

### Guard Flow: Claude Code session

1. `hooks/guard.py` on UserPromptSubmit writes a session marker, then on PreToolUse constrains tools in cleanup sessions (`guard` config, default `cleanup-sessions`): shell commands must be the plugin script, and anything that moves or deletes requires confirmation. It reuses `maccleanup.config`, `denylist`, and `env`.

**State Management:**
- Authoritative state is the plan file plus the quarantine manifests and `log.jsonl`, all under `~/.mac-cleanup/`. There is no in-memory state between CLI invocations.
- Within one scan, `Scan.notes` and `Scan.mole_used` are shared mutable state between scanners.

## Key Abstractions

**Scanner tuple:**
- Purpose: Uniform unit of analysis.
- Examples: `scripts/maccleanup/scanners/docker.py`, `scripts/maccleanup/scanners/downloads.py`
- Pattern: `scan(shared: Scan) -> list[entry]`; raise `Skip` for missing tools, or let other exceptions become `error` status.

**Plan entry:**
- Purpose: One actionable finding.
- Examples: `scripts/maccleanup/plan.py:27` (`entry(category, kind, tier, size, reason, path=None, action=None, command=None, ...)`)
- Pattern: Dict with `id`, `category`, `kind`, `tier`, `sizeBytes`, `reason`, `path` or `command`. Text is sanitized by `clean_text` (limit 800 chars).

**Context (`ctx`):**
- Purpose: Dependency injection of host, paths, and runner.
- Examples: `scripts/maccleanup/env.py:63`
- Pattern: Passed as the first argument to every function. Tests construct fake contexts with `tests/helpers.py`.

**Denylist:**
- Purpose: Central veto over any path.
- Examples: `scripts/maccleanup/denylist.py:77`
- Pattern: `Denylist(ctx, extra).check(path)` returns a reason or `None`; `GitGuard(ctx).check(path)` adds repository-state checks.

**Batch (quarantine):**
- Purpose: One reversible apply run.
- Examples: `scripts/maccleanup/quarantine.py:43`
- Pattern: Folder created on first move, manifest written incrementally.

## Entry Points

**CLI launcher:**
- Location: `scripts/mac-cleanup`, delegating to `scripts/main.py`
- Triggers: Skills, subagent, CI smoke test, and users directly.
- Responsibilities: All scan, show, apply, report, quarantine, env, and config commands.

**Python entry:**
- Location: `scripts/maccleanup/cli.py:main`
- Triggers: `scripts/main.py`, and `tests/*.py` (via `unittest discover -s tests`).

**Claude hook entries:**
- Location: `hooks/guard.py` (UserPromptSubmit, PreToolUse), `hooks/log_action.py` (PostToolUse on Bash)
- Triggers: Claude Code tool events, using `/usr/bin/python3 -I -B` and `${CLAUDE_PLUGIN_ROOT}`.

**Skill entries:**
- Location: `skills/scan/SKILL.md`, `skills/clean/SKILL.md`, `skills/quarantine/SKILL.md`, `skills/report/SKILL.md`
- Triggers: Slash commands in Claude Code. `clean` has `disable-model-invocation: true`.

## Architectural Constraints

- **Threading:** Scanners run concurrently in a `ThreadPoolExecutor` with 6 workers (`scanners/__init__.py`). Apply and quarantine are sequential. The only ordering dependency is `system_caches` waiting on `mole`.
- **Global state:** `scripts/maccleanup/denylist.py` module-level constants (`SECRET_HOME`, `PROTECTED_HOME`, `REGENERABLE`, etc.) are read-only. `scripts/maccleanup/env.py` `_CHILD_ENV` is a module-level sanitized environment. No mutable module singletons were found beyond these.
- **Circular imports:** None observed. Dependency direction is `cli → apply/quarantine/scanners → plan/denylist/commands/offload → env/config/actionlog/sizes`. `scanners/common.py` imports `config`, `plan`, and `sizes`.
- **Interpreter isolation:** Every Python invocation uses `-I -B`, so user site-packages and `PYTHON*` variables are ignored. Keep the codebase stdlib-only.
- **Bash compatibility:** `scripts/mac-cleanup` must stay Bash 3.2 compatible. CI checks this with `/bin/bash -n`.
- **Hook portability:** Hooks are also invoked with `/usr/bin/python3`, so they must not import outside `scripts/maccleanup`.

## Anti-Patterns

### Shell-based cleanup outside the plugin script

**What happens:** A skill or the agent runs `rm`, `find -delete`, or a `docker` command directly.
**Why it's wrong:** It bypasses the denylist, quarantine, and action log. `hooks/guard.py` blocks some of this in cleanup sessions, but its own docstring states that text-based judgement of arbitrary commands is not reliable.
**Do this instead:** Add a scanner that emits a plan entry (`scripts/maccleanup/scanners/`), and a `commands.COMMANDS` entry if an external tool must run (`scripts/maccleanup/commands.py`).

### Scanner-level safety only

**What happens:** A scanner calls `denylist.check` when it builds the plan, but nothing else.
**Why it's wrong:** Plans are saved to disk and may be applied later, after the filesystem has changed.
**Do this instead:** Keep the recheck in `_Applier` (`scripts/maccleanup/apply.py`). Any new destructive path must pass through `Batch` in `scripts/maccleanup/quarantine.py`, not a raw `os.remove`.

### Raising from scanners for expected absence

**What happens:** A scanner that depends on a missing tool raises a generic exception.
**Why it's wrong:** It is reported as `error` in the plan and makes the summary look broken.
**Do this instead:** Raise `scanners.common.Skip("reason")`, which is recorded as `skipped`.

## Error Handling

**Strategy:** Typed domain exceptions converted to a single user-facing error line and exit code 1 at the CLI boundary.

**Patterns:**
- `config.ConfigError`, `plan.PlanError`, `apply.ApplyError`, `quarantine.QuarantineError` are caught together in `cli.main` (`scripts/maccleanup/cli.py:189`).
- Scanner exceptions are isolated per scanner in `scanners.run` (`status: error`), so one failure does not hide others.
- Action-level failures are logged and the apply run continues with other entries.

## Cross-Cutting Concerns

**Logging:** `actionlog.append` writes JSONL with fsync to `~/.mac-cleanup/log.jsonl`. Scanner progress goes to stderr through the `progress` callback. JSON output is used with `--json`.

**Validation:** Plan and config are validated against `schemas/plan.schema.json` and `schemas/config.schema.json`, checked in CI by `tests/validate_json.py`. Plan ids must match `^\d{8}-\d{6}(-\d+)?$` (`plan.py`). Docker ids and UUIDs are regex-checked in `commands.py`.

**Authentication:** Not applicable. The tool runs as the local user. Secret locations are excluded through the denylist (`SECRET_HOME`, `SECRET_ABSOLUTE`, `CREDENTIAL_SUFFIXES`).

---

*Architecture analysis: 2026-12-08*
