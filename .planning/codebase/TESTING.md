---
last_mapped_commit: 682bb2a1c778b9f48dc0635f6d7a8aa476ddbda7
last_mapped_at: 2026-12-08
---
# Testing Patterns

**Analysis Date:** 2026-12-08

## Test Framework

**Runner:**
- Python standard library `unittest` (no pytest, no third-party test deps)
- Config: none. Discovery is driven by the command line and CI (`.github/workflows/ci.yml`).
- Runs on the system interpreter `/usr/bin/python3` in CI, on both `macos-15-intel` and `macos-latest`.

**Assertion Library:**
- `unittest` assertions only: `assertEqual`, `assertNotEqual`, `assertIn`, `assertIsNotNone`, `assertFalse`, `assertRaises`, `assertTrue`.

**Run Commands:**
```bash
/usr/bin/python3 -B -m unittest discover -s tests -v   # Run all unit and hook tests (CI)
/usr/bin/python3 -B -m unittest tests.test_scan_plan   # Run one module (from repo root with tests on path; or cd tests && python3 -B -m unittest test_scan_plan)
/usr/bin/python3 -B tests/validate_json.py             # Check plugin and marketplace manifests against schemas (CI)
scripts/mac-cleanup env                                 # Launcher smoke test (CI)
HOME="$(mktemp -d)" scripts/mac-cleanup scan dev --dry-run   # Dry-run smoke test (CI)
/bin/bash -n scripts/mac-cleanup                        # Bash 3.2 syntax check (CI)
claude plugin validate .                                # Plugin manifest validation (CI)
```
- Watch mode: not configured.
- Coverage: not configured (no coverage tool or threshold in the repo).

**Test counts:** 112 `def test_` methods across 8 test modules in `tests/`.

## Test File Organization

**Location:**
- All tests live in a top-level `tests/` directory, separate from source (`scripts/maccleanup/`). No co-located tests.

**Naming:**
- Files: `tests/test_<area>.py`. Current areas:
  - `tests/test_scan_plan.py` - scanners and plan building
  - `tests/test_apply_quarantine.py` - apply, quarantine, restore, offload
  - `tests/test_env_denylist.py` - environment detection, denylist, git guard, config
  - `tests/test_hooks.py` - `hooks/guard.py` and `hooks/log_action.py` run as real subprocesses
  - `tests/test_hostile_input.py` - malicious repos, tampered state, hostile filenames
  - `tests/test_release.py` - `.github/release/set_version.py`
- Non-test helper modules: `tests/helpers.py` (fixtures), `tests/validate_json.py` (schema checker, also run as a script in CI)
- Test methods: `test_<behavior in plain words>`, e.g. `test_stale_node_modules`, `test_fresh_project_is_left_alone`, `test_unpushed_project_is_report_only`, `test_manifest_cannot_move_arbitrary_files`.

**Structure:**
```
tests/
├── helpers.py                 # FakeRunner, FixtureCase: shared fake Mac
├── test_apply_quarantine.py   # ApplyCase(FixtureCase) base + QuarantineTest, RefusalTest, ...
├── test_env_denylist.py       # EnvTest(unittest.TestCase), DenylistTest(FixtureCase), ...
├── test_hooks.py              # HookCase(FixtureCase) base + GuardTest, LogHookTest
├── test_hostile_input.py      # HostileFilterTest(ApplyCase), TamperedStateTest(ApplyCase), ...
├── test_release.py            # SetVersionTest(unittest.TestCase)
├── test_scan_plan.py          # IntelScanTest, AppleSiliconScanTest, ParserTest, PlanTest
└── validate_json.py           # Schema subset checker
```

## Test Structure

**Module header and imports:**
```python
import json
import os
import unittest

from helpers import FixtureCase

from maccleanup import actionlog, apply, commands, plan, quarantine, sizes
```
- `tests/` is put on the path implicitly by unittest discovery (`-s tests`), so tests import `helpers` directly, not `tests.helpers`.
- Every module ends with:
  ```python
  if __name__ == "__main__":
      unittest.main()
  ```

**Suite Organization:**
- Base class per domain builds shared fixtures; concrete classes group related tests. Example from `tests/test_apply_quarantine.py`:
  ```python
  class ApplyCase(FixtureCase):
      def setUp(self):
          super().setUp()
          self.runner.on("lsof", out="")

      def build(self, *entries):
          built = plan.build(self.ctx, list(entries), [])
          plan.save(self.ctx, built)
          return built

  class QuarantineTest(ApplyCase):
      def test_apply_moves_logs_restores(self):
          ...
  ```
- Pure-logic tests inherit `unittest.TestCase` directly (e.g. `EnvTest`, `SetVersionTest`); anything touching the filesystem inherits `FixtureCase`.

**Patterns:**
- Setup: `FixtureCase.setUp` (`tests/helpers.py`) creates a temp root with `tempfile.mkdtemp(prefix="mc-test-")`, a fake home `Users/dev`, a fake Homebrew prefix for the arch, a `FakeRunner`, an `env.Context`, and a deep copy of `config.DEFAULTS`. Cleanup is registered with `self.addCleanup(shutil.rmtree, self.tmp, True)`.
- Teardown: none written by hand. Use `self.addCleanup(...)` for anything created in a test.
- Assertion: compare whole structures where possible: `self.assertEqual({e["kind"] for e in entries}, {...})`.
- Use the `msg` argument for multi-case loops so failures identify the case: `self.assertEqual((entries, status["status"]), ([], "skipped"), name)` in `tests/test_scan_plan.py`.

## Fixtures and Factories

**FixtureCase helpers (`tests/helpers.py`):**
- `self.path(*parts)` - absolute path under the fake home
- `self.make(relative, content=b"x" * 8192, age_days=0)` - writes a file (creating parents) and optionally ages its mtime
- `self.age(path, days)` - sets mtime back using `os.utime(..., follow_symlinks=False)`
- `self.git(repo, *args)` - runs real git with a test identity and `commit.gpgsign=false`; asserts success
- `self.repo(relative, pushed=True)` - creates a git repo with one commit and, optionally, a bare local remote with the commit pushed. Used to test "unpushed = report only".

**Fake runner (`tests/helpers.py`):**
```python
class FakeRunner(env.Runner):
    def on(self, *argv, out="", code=0, err=""):
        self.tools.add(argv[0])
        self.responses[argv] = (code, out, err)
```
- Only `git` executes for real. Everything else (`lsof`, `docker`, `brew`, `uname`, `xcrun`) must be registered with `self.runner.on(...)` or it returns `(127, "", "not found")`.
- Setup example: `self.runner.on("lsof", out="")` in `ApplyCase.setUp`.

**Inline builders:**
- Binary content is generated in tests when size matters: `os.urandom(1_200_000)` for duplicate or large-file detection (`tests/test_scan_plan.py`); `b"encrcdsa" + b"x" * 100` to mimic an encrypted disk image.
- Zip archives are built with `zipfile.ZipFile(...).writestr(...)` to simulate app bundles inside Downloads.

**Location:**
- No fixture directory. Fixtures are generated per test in a temp directory. Do not commit sample binaries.

## Mocking

**Framework:** None from `unittest.mock`. No `mock`/`patch` usage was found in `tests/`.

**Pattern:** Hand-written fakes and real subprocesses instead of mocks.
- External CLI tools: replace with `FakeRunner.on(...)` responses (see above).
- Git: real, against throwaway repos and a local bare remote.
- Hooks: run the real script with `subprocess.run([sys.executable, "-I", "-B", script], input=json.dumps(payload))` (`HookCase.run_hook` in `tests/test_hooks.py`). Assert on the JSON `hookSpecificOutput.permissionDecision`.
- Time: inject `now=` into `scanners.run(...)` or use `age_days` with `os.utime`; never sleep.

**What to Mock (via FakeRunner):**
- Any command that is not `git` and would touch the real machine (`docker`, `brew`, `lsof`, `xcrun`, `mole`, `uname`, `sw_vers`).

**What NOT to Mock:**
- Filesystem operations: use real files in a temp root.
- Git behavior: the tests run real git specifically to catch hostile-config issues (filters, attributes). Do not replace `git` with a fake.
- Hook I/O: hooks are tested as subprocesses with stdin JSON.

## Test Types

**Unit Tests:**
- Pure functions tested directly: `EnvTest` detects architecture from `uname` output; `ParserTest` in `tests/test_scan_plan.py` covers name parsing (`scanners/common` and `names.py`); `SetVersionTest` covers version string validation.

**Integration Tests (filesystem and process level):**
- Scanner and plan tests in `tests/test_scan_plan.py` run the full `scanners.run` pipeline against a fake Mac.
- Apply/quarantine/restore cycles in `tests/test_apply_quarantine.py` run real moves inside the temp tree.
- Hook tests in `tests/test_hooks.py` spawn the real guard script.

**Security and Hostile-Input Tests:**
- `tests/test_hostile_input.py` and `tests/test_env_denylist.py` (`HostileRepoTest`) cover malicious repository config, filter names that could execute during `git status`, tampered manifests trying to move files outside the quarantine, and hostile text in names.
- Add a regression test here for every security fix. Name it after the behavior and put the reason in a comment (existing examples cite the bug).

**Schema / Manifest Tests:**
- `tests/validate_json.py` implements a subset of JSON Schema (`type`, `const`, `enum`, `pattern`, `required`, `properties`, `minItems`) and checks `.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json`. It is both imported (`from validate_json import validate_file_object`) and run as a script in CI.

**E2E Tests:**
- Not used as a framework. CI runs two launcher smoke commands instead (see Run Commands).

## Coverage

**Requirements:** None enforced. No coverage tool is configured.

**View Coverage:**
```bash
# Not configured. To measure locally, run the stdlib tracer on the suite:
/usr/bin/python3 -m trace --count --summary -C /tmp/cov -m unittest discover -s tests   # optional; not part of CI
```

## Common Patterns

**Asserting a scan result:**
```python
def scan(self, only):
    entries, statuses = scanners.run(self.ctx, self.cfg, only=only)
    self.assertNotEqual(statuses[0]["status"], "error", statuses[0]["reason"])
    return entries, statuses[0]
```

**Time-based behavior:**
```python
def later(self, days):
    return time.time() + days * 86400

entries, _ = scanners.run(self.ctx, self.cfg, only="projects", now=self.later(90))
```

**Error and refusal testing:**
```python
with self.assertRaises(ValueError):
    set_version(self.path, bad)
```
- Refusal paths in apply are tested by asserting on statuses: `self.statuses(result)` returns the per-entry `status` list, and the log is read back with `self.log()` (JSONL parsed line by line).

**Skipped tools:**
```python
for name in ("docker", "mole", "homebrew", "xcode"):
    entries, status = self.scan(name)
    self.assertEqual((entries, status["status"]), ([], "skipped"), name)
```

**Async Testing:** Not applicable (no async code).

## Adding a New Test

1. Pick the module by area (scanners go in `tests/test_scan_plan.py`; apply/restore in `tests/test_apply_quarantine.py`; security or hostile input in `tests/test_hostile_input.py`).
2. Subclass the matching base: `FixtureCase` for filesystem work, `ApplyCase` for apply flows, `HookCase` for hook behavior, `unittest.TestCase` for pure logic.
3. Build state with `self.make`, `self.repo`, `self.age`; register external commands with `self.runner.on(...)`.
4. Pass `now=` explicitly when age matters.
5. Run the full suite with the CI command before committing: `/usr/bin/python3 -B -m unittest discover -s tests -v`.
6. Never let a test touch the real home directory. Always use `self.home` / `self.path(...)`. This project deletes files, so a test that escapes its temp root is a serious defect.

---

*Testing analysis: 2026-12-08*
