---
last_mapped_commit: 682bb2a1c778b9f48dc0635f6d7a8aa476ddbda7
last_mapped_at: 2026-12-08
---
# Coding Conventions

**Analysis Date:** 2026-12-08

## Naming Patterns

**Files:**
- Python modules use lowercase snake_case: `scripts/maccleanup/actionlog.py`, `scripts/maccleanup/denylist.py`, `scripts/maccleanup/scanners/app_leftovers.py`
- Scanners are one module per category under `scripts/maccleanup/scanners/` (e.g. `docker.py`, `homebrew.py`, `xcode.py`), registered through `scripts/maccleanup/scanners/__init__.py`
- Tests are `tests/test_<area>.py` (e.g. `tests/test_scan_plan.py`, `tests/test_hostile_input.py`); shared fixtures live in `tests/helpers.py`
- Hook entry points are `hooks/guard.py` and `hooks/log_action.py`
- Documentation and schema files are UPPERCASE for docs (`README.md`, `CHANGELOG.md`) and lowercase kebab/dot for schemas (`schemas/plan.schema.json`)

**Functions:**
- snake_case, verbs for actions: `scan`, `build`, `save`, `apply`, `argv_for`, `docker_daemon`, `walk_files`, `holds_state`
- Single leading underscore for module-private helpers: `_device` in `scripts/maccleanup/scanners/common.py`, `_within`, `_report`
- Public scanner entry points are named `scan` in each scanner module (14 definitions across `scripts/maccleanup/scanners/`)

**Variables:**
- snake_case locals; short names are common for small scopes (`e`, `st`, `cfg`, `ctx`, `fd`)
- Module-level constants are UPPER_SNAKE_CASE: `DAY`, `STATEFUL_CACHES` in `scripts/maccleanup/scanners/common.py`, `COMMANDS` and `ONE_BY_ONE` in `scripts/maccleanup/commands.py`, `DEFAULTS` in `scripts/maccleanup/config.py`
- Compiled regexes are module constants with UPPER_SNAKE names: `_DOCKER_ID`, `_UUID` in `scripts/maccleanup/commands.py`, `_TOME` in `scripts/maccleanup/names.py`

**Types / Classes:**
- PascalCase classes. Exceptions end in `Error`: `PlanError` (`scripts/maccleanup/plan.py`), `ApplyError` (`scripts/maccleanup/apply.py`), `QuarantineError` (`scripts/maccleanup/quarantine.py`), `OffloadError` (`scripts/maccleanup/offload.py`)
- Scanner-internal control-flow exception: `Skip` in `scripts/maccleanup/scanners/common.py`
- Test classes end in `Test` or `Case`: `IntelScanTest`, `GuardTest` (base classes `FixtureCase`, `ApplyCase`, `HookCase`)

**JSON keys:**
- Plan and log records use camelCase keys: `planId`, `sizeBytes`, `batchId`, `lastCommit`, `keeper` (see `scripts/maccleanup/actionlog.py`, `scripts/maccleanup/plan.py`, tests in `tests/test_scan_plan.py`)
- Entry kinds and command names use kebab-case strings: `node_modules` kind, `npm-cache`, `yarn-cache`, `usr-local-broken-link`, `docker-rm-volume`, `simctl-runtime-delete` (`scripts/maccleanup/commands.py`)

## Code Style

**Formatting:**
- No formatter config is committed (no `.prettierrc`, `pyproject.toml`, `setup.cfg`, or `.editorconfig`). Follow the existing style.
- Python line length is roughly 100 columns (lines in `tests/test_scan_plan.py` and `scripts/maccleanup/scanners/common.py` stay near that limit).
- Double quotes for strings are the norm in Python source; single quotes appear only inside shell-like literals or byte patterns.
- Use `%`-formatting for messages: `"unknown command: %r" % name` (`scripts/maccleanup/commands.py`), `"%s %-9s %10s  %s  (%s)"` in `scripts/maccleanup/cli.py`. f-strings are not used in the sampled modules.
- Bash launcher `scripts/mac-cleanup` must stay Bash 3.2 compatible (CI runs `/bin/bash -n scripts/mac-cleanup`). Header comment states this; use `set -eu` and `$(...)` only.

**Linting:**
- No linter configured in the repo. Quality is enforced by unit tests and CI syntax checks (`.github/workflows/ci.yml`).
- Suppress a single line with an inline comment: `from .. import ...  # noqa: E402` after `sys.path.insert` (see `tests/helpers.py`, `hooks/guard.py`).

## Import Organization

**Order (observed in `scripts/maccleanup/scanners/common.py`, `hooks/guard.py`, `tests/test_scan_plan.py`):**
1. Standard library (`import json`, `import os`, `import re`, `import sys`)
2. Blank line, then the project's own package imports (`from .. import config as config_mod`, `from maccleanup import ...`)
3. Test files import helpers from the sibling module: `from helpers import FixtureCase`

**Path setup:**
- Scripts and hooks put `scripts/` on `sys.path` manually before importing the package:
  ```python
  ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
  sys.path.insert(0, os.path.join(ROOT, "scripts"))
  from maccleanup import config, denylist, env  # noqa: E402
  ```
  Used in `hooks/guard.py` and `tests/helpers.py`. Copy this exact pattern in any new hook or top-level script.

**Relative vs absolute:**
- Inside the `maccleanup` package, relative imports are used (`from .. import plan, sizes` in `scanners/common.py`; `from . import ...` within `scripts/maccleanup/`).
- Aliasing is used when names collide: `from .. import config as config_mod`.

**Path Aliases:** Not applicable (Python package, no alias config).

## Error Handling

**Patterns:**
- Domain errors are custom exception classes with a message built with `%`; callers catch the domain error and convert it to a status dict. Example in `scripts/maccleanup/quarantine.py`:
  ```python
  except (OSError, ValueError) as err:
      raise QuarantineError("cannot read batch %s: %s" % (batch_id, err))
  ```
- Validation failures raise `ValueError` at the boundary, then get re-wrapped: `scripts/maccleanup/commands.py` (`argv_for`) raises `ValueError` for unknown or malformed command arguments.
- Filesystem access is wrapped in `try/except OSError` and degrades quietly; use `continue` or return an empty value rather than aborting. Examples: `children()` in `scripts/maccleanup/scanners/common.py` returns `[]` on `OSError`; `walk_files` skips unreadable entries with `continue`.
- Per-item failures must not stop a batch. `scripts/maccleanup/apply.py` records each failure as `{"status": "skipped", "reason": str(err)}` and continues; a comment there notes that a full disk must not abort the remaining results.
- Missing optional tools are signalled by raising `Skip` (from `scripts/maccleanup/scanners/common.py`) and reported as `status: "skipped"` in `scripts/maccleanup/scanners/__init__.py`.
- Process exit: the CLI returns integer codes from `main` (`return 1` in `scripts/maccleanup/cli.py`).
- Subprocess calls go through the `env.Runner` abstraction (`scripts/maccleanup/env.py`) which returns `(code, stdout, stderr)` tuples rather than raising. Check the returned code.

**Safety rules to preserve:**
- Destructive commands are never built from free text. Only `scripts/maccleanup/commands.py` builds argv for irreversible actions, from a fixed whitelist (`COMMANDS`) with regex-validated arguments.
- Denylist checks come before any add: `Scan.add` in `scripts/maccleanup/scanners/common.py` returns early when `self.deny.check(path)` is true.

## Logging

**Framework:** None. Standard `print` with explicit streams.

**Patterns:**
- CLI output to stdout with `print(...)`; progress lines go to stderr: `print(line, file=sys.stderr, flush=True)` in `scripts/maccleanup/cli.py`.
- Audit trail is not `logging`: append-only JSONL written by `scripts/maccleanup/actionlog.py` (`append(ctx, action, path=..., size=..., plan_id=...)`). It opens with `O_APPEND`, mode `0o600`, and calls `os.fsync` before returning. Any new state-changing action must call `actionlog.append`.
- Timestamps are UTC ISO-8601 with `Z` suffix via `actionlog.now_iso()`.

## Comments

**When to Comment:**
- Explain why, especially around security or platform quirks. Examples: `# Only these exact strings. A symlink to the launcher elsewhere would run whatever main.py lies next to the link.` (`hooks/guard.py`); `# -I ignores PYTHON* variables and user packages, -B writes no bytecode.` (`scripts/mac-cleanup`); `# These can hold data, so a group approval is never enough` (`scripts/maccleanup/commands.py`).
- Regression notes in tests name the bug they guard against: `# Each name once slipped past the -c override and ran during git status.` (`tests/test_hostile_input.py`).
- Section comments precede constant tables (`# name -> (fixed argv, pattern for the single extra argument or None)`).

**Docstrings:**
- Module docstrings are one line or a short paragraph describing purpose: `"""Irreversible commands a plan may name. Argument vectors are built only here."""`, `"""Append-only JSONL action log, flushed to disk before returning."""`. Every module under `scripts/maccleanup/` starts with one.
- Function docstrings are short imperative one-liners: `"""Return the argv for a plan command, or raise ValueError."""`, `"""Append a path entry unless it is denylisted or empty."""`, `"""Sorted direct children, ignoring symlinks and unreadable folders."""`.
- No JSDoc/TSDoc; not applicable.

## Function Design

**Size:** Scanner functions are small and single-purpose. `Scan.add` in `scripts/maccleanup/scanners/common.py` is the shared helper; scanners call it rather than appending to lists directly.

**Parameters:**
- Context objects are passed explicitly, never imported as globals: `ctx` (environment, runner, home), `cfg` (configuration dict), `deny` (denylist), `now` (timestamp for tests). See `Scan.__init__` and `scanners.run(ctx, cfg, only=..., now=...)`.
- Keyword arguments carry optional metadata: `add(found, category, kind, tier, path, reason, size=None, min_size=1, **kwargs)`.
- Time is injected as a parameter (`now=`) so age-based logic is testable without sleeping.

**Return Values:**
- Scanners return a list of plan entries built with `plan.entry(...)`. Pipeline functions return dicts with camelCase keys (e.g. `{"batchId": ..., "error": ...}`).
- Tuples for multi-value results: `entries, statuses = scanners.run(...)`.

## Module Design

**Exports:**
- Modules expose functions and classes directly; no `__all__` declarations were seen.
- Entry points: `scripts/main.py` (`main()`), `scripts/maccleanup/cli.py`, hooks run as scripts with `if __name__ == "__main__":` style.

**Barrel Files:**
- `scripts/maccleanup/scanners/__init__.py` acts as the registry: it imports scanner modules and dispatches via `run(ctx, cfg, only=...)`. Add new scanners there.
- `scripts/maccleanup/__init__.py` exists but the package is imported by submodule name (`from maccleanup import plan`).

## Data and Schema Conventions

- Plans, configs, manifests and plugin metadata are validated against JSON Schemas in `schemas/` (`plan.schema.json`, `config.schema.json`, `plugin.schema.json`, `marketplace.schema.json`). Keep the schema in sync when a field changes.
- `plan` objects carry a version field; loaders reject unknown versions (`raise PlanError("unsupported plan version")` in `scripts/maccleanup/plan.py`).
- User config lives at `~/.mac-cleanup/config.json`; defaults are in `scripts/maccleanup/config.py` (`DEFAULTS`) and deep-copied before use (`copy.deepcopy(config.DEFAULTS)`).

## Commit and Release Conventions

- Conventional Commits drive versioning via semantic-release (`.github/release/release.config.cjs`). Use `feat:`, `fix:`, `ci:`, `chore:` prefixes (see recent history: `fix: close security holes found in audit`, `ci: add semantic-release with an alpha prerelease channel`).
- Changelog top-of-file title must match the `changelogTitle` string in `.github/release/release.config.cjs` exactly.

## Shell Conventions (launcher and skills)

- `scripts/mac-cleanup` is the only shell script. It must remain Bash 3.2 compatible.
- Launch Python with `/usr/bin/python3 -I -B` so user environment variables and user site-packages do not affect behavior. Follow this in any new hook or command entry in `hooks/hooks.json`.

---

*Convention analysis: 2026-12-08*
