---
last_mapped_commit: 682bb2a1c778b9f48dc0635f6d7a8aa476ddbda7
last_mapped_at: 2026-12-08
---
# Codebase Concerns

**Analysis Date:** 2026-12-08

Method: read-only review of the tracked source. No script, launcher, or cleanup command was executed. Line numbers refer to the files as they are in the working tree. Items marked **(unverified)** are inferences from code that I did not confirm by running it or by checking the external tool or product behavior.

Scope note: this is a tool that moves and permanently deletes files. Safety findings are ranked above performance and code-quality findings.

## Safety and Data-Loss Risks

**Guard fails open on malformed hook input:**
- Issue: The PreToolUse guard parses stdin outside the `try` block, and on an exception it only blocks when the session is marked or the caller is the analyzer. With `guard: "always"` and no session marker, an exception lets the tool call through.
- Files: `hooks/guard.py` (line 150 `payload = json.load(sys.stdin)` runs before the `try` at line 157; lines 159-163 return 0 when not marked)
- Impact: A malformed payload, or an error in `context()`, `load_config()` or `Denylist()`, allows a `rm`-class command or a write to a protected path. The `always` setting is not honored on failure.
- Fix approach: Wrap the whole `main()` body. On any exception when `load_config` says `guard == "always"` or the session is marked, return exit 2 with a message. Add a test in `tests/test_hooks.py` that feeds invalid JSON with `guard: "always"`.

**Guard only applies inside a marked session:**
- Issue: Outside a session, the guard returns `None` and no Bash, Write or Edit restriction applies. A session is marked only when a launcher call appears or a prompt starts with `/mac-cleanup:`.
- Files: `hooks/guard.py` (lines 108-114, 43-53, 64-72)
- Impact: By design, but a session that does not start through the plugin's own command has no protection. Destructive commands go through the normal permission flow.
- Fix approach: Document this limit in the README. Consider `guard: "always"` as the default for the analyzer-driven flow.

**Credential file suffixes are too narrow:**
- Issue: Credential files are refused by suffix only for `.pem`, `.p12` and `.pfx`. `.key`, `.jks`, `.keystore`, `.env` and `id_rsa*` are not refused unless they sit under a secret folder such as `~/.ssh`.
- Files: `scripts/maccleanup/denylist.py` (line 49 `CREDENTIAL_SUFFIXES`; line 145-146 applies it to paths; line 163 applies the credentials flag to directory contents only)
- Impact: A `.env` or `id_rsa` file in `~/Downloads` or another personal root is eligible for quarantine, and `quarantine purge` deletes it permanently after retention. The forbidden-files policy in this repo's own agent rules names these patterns, so the tool's policy is weaker than its own documentation.
- Fix approach: Add `.key`, `.jks`, `.keystore`, `.truststore`, `.env`, `.env.*` and `id_rsa*`, `id_ed25519*`, `id_dsa*` to the refused set in `denylist.py`, and add cases to `tests/test_apply_quarantine.py` (around line 203, `test_key_file_inside_a_personal_folder`).

**Home-level git repository is never treated as a guard:**
- Issue: `enclosing_repo` stops walking when it reaches home, so a `.git` at `$HOME` (a dotfiles repo) is never checked.
- Files: `scripts/maccleanup/denylist.py` (lines 265-273; loop condition at line 269 excludes home before the `.git` check)
- Impact: Files under `$HOME` whose nearest repo is the home repo are moved without the unpushed-commit or uncommitted-change check. `scanners/duplicates.py` (line 42) and `scanners/projects.py` (line 25) also rely on this function.
- Fix approach: Check home for `.git` as well, and add a test with a home-level repo that has uncommitted changes.

**TOCTOU between the safety check and the move:**
- Issue: `refusal()` resolves the parent directory with `realpath` (line 77) and judges that location. `path_entry()` then moves `entry["path"]`, the unresolved path.
- Files: `scripts/maccleanup/apply.py` (lines 77-78 for the check, line 155 `self.batch.move(entry["id"], entry["path"], ...)`); `scripts/maccleanup/quarantine.py` (line 70 `os.lstat(path)`, line 79 `os.rename(path, ...)`)
- Impact: If a parent component is replaced with a symlink after the check, the rename acts on a different location. This needs a concurrent local process or user action. **(unverified)** that the window is practically exploitable.
- Fix approach: Move the resolved path, or open the parent with `O_NOFOLLOW` and use `*at` calls.

**Offload source can change after verification:**
- Issue: `copy_verified` checks size and mtime after the copy (offload.py lines 109-111). The caller then quarantines the original with no further check (apply.py lines 153-155).
- Files: `scripts/maccleanup/offload.py` (lines 109-111); `scripts/maccleanup/apply.py` (lines 153-155)
- Impact: A file modified between line 110 and the move leaves a NAS copy that does not match the quarantined original. Purge then removes the only original.
- Fix approach: Re-hash the source after the move and compare it with the NAS copy, or move from the copy's hash-checked file descriptor.

**Final rename in offload can overwrite:**
- Issue: `_free_name` checks for an existing name, then `os.rename(part, target)` runs without `O_EXCL` semantics.
- Files: `scripts/maccleanup/offload.py` (lines 86 and 100)
- Impact: A file that appears on the NAS between the check and the rename is overwritten. Low likelihood.
- Fix approach: Use `os.link(part, target)` and then unlink `part`, which fails if the target exists.

**Restore can overwrite a file that appears after the check:**
- Issue: `restore` checks `os.path.lexists(original)` (line 153) and then calls `os.rename` (line 160). On POSIX, `rename` replaces an existing file. The function also creates parent directories (line 159) before the rename, and leaves them behind if it fails.
- Files: `scripts/maccleanup/quarantine.py` (lines 153-161)
- Impact: The docstring and test name `test_restore_never_overwrites` describe a guarantee that is check-then-act only. Low likelihood.
- Fix approach: Use `os.link` plus unlink, or a `renamex_np` with `RENAME_EXCL` through `ctypes`.

**Purge is not resilient to partial failure:**
- Issue: `purge` calls `_delete` (line 205) with no exception handling. Action-log entries are written only after the whole tree is deleted (lines 206-208). `cli.py` catches only four exception types, so an `OSError` produces a traceback.
- Files: `scripts/maccleanup/quarantine.py` (lines 199-209); `scripts/maccleanup/cli.py` (lines 201-204)
- Impact: A failure midway leaves a partly deleted batch, a manifest that may be gone, and no purge record for the items already removed.
- Fix approach: Log each item before deletion, catch `OSError` per batch, and keep the manifest until deletion succeeds.

**Mole dry run is trusted to be a dry run:**
- Issue: The `mole` scanner runs `mo clean --dry-run` and reads `~/.config/mole/clean-list.txt`. The scanner is described as read-only, but it executes an external tool that writes that file.
- Files: `scripts/maccleanup/scanners/mole.py` (line 42 runs the command; the listing path is at lines 43-44)
- Impact: **(unverified)** that Mole honors `--dry-run` in every version. If it does not, a scan performs deletions. The scanner also writes the listing file, which contradicts the "scan changes nothing" help text in `cli.py` (line 26).
- Fix approach: Pin a tested Mole version, or check its help output before running. Correct the help text.

**Mole tier is decided on an unnormalized path:**
- Issue: `mine` (line 56) and the `safe` tier (line 68) use `startswith` on the raw path from Mole's output, with no normalization.
- Files: `scripts/maccleanup/scanners/mole.py` (lines 56 and 68)
- Impact: A path such as `/Users/x/Library/Caches/../../Documents/y` is labeled `safe` in the plan. `apply.refusal()` rejects it (`apply.py` line 71), so there is no deletion, but the plan shows the wrong tier and the user may approve it as safe.
- Fix approach: Normalize the path before any tier decision.

**Denylist is case-sensitive on the `_within` helper in one place:**
- Issue: Two helpers named `_within` behave differently. `apply.py` (lines 13-15) casefolds and resolves. `denylist.py` (lines 72-73) does neither.
- Files: `scripts/maccleanup/apply.py` (lines 13-15); `scripts/maccleanup/denylist.py` (lines 72-73)
- Impact: Duplicate logic can drift. Callers in `denylist.py` pass already-folded values, so no current bug is confirmed.
- Fix approach: Use one helper in one module.

## Known Bugs and Behavioral Gaps

**Guard classifies some mutating subcommands as read-only:**
- Issue: `READ_ONLY` includes `report` and `config`. `report` appends to `health.jsonl` (`scanners/health.py` line 133), and `config` creates `config.json` on first run (`config.py` line 56-66).
- Files: `hooks/guard.py` (line 30); `scripts/maccleanup/scanners/health.py` (lines 131-134); `scripts/maccleanup/config.py` (lines 63-67)
- Impact: The writes are small and internal, not user files. The classification is inaccurate and could mislead future changes to the guard.
- Fix approach: Document these writes, or remove `report` from `READ_ONLY` if the guard is meant to be strict.

**Scan-time fingerprint is skipped for safe-tier directories:**
- Issue: `plan.entry` computes the content fingerprint (`newest`, `files`) only when `tier != "safe"` (line 43). `apply.refusal` checks content only when the fingerprint has those fields (`apply.py` lines 99-102).
- Files: `scripts/maccleanup/plan.py` (lines 43-45); `scripts/maccleanup/apply.py` (lines 99-102)
- Impact: Safe-tier directories can change between scan and apply without a refusal. This is intentional for caches, but the code does not say so in one place.
- Fix approach: Note the design choice in `apply.py` next to `_VOLATILE_TIERS`.

**Stale mtime can mark active projects as old:**
- Issue: `projects.py` decides whether a project is stale from the newest file mtime and the last commit. Copies, archive extraction, and some sync tools can reset or preserve mtimes.
- Files: `scripts/maccleanup/scanners/projects.py` (lines 31-42, 81-84)
- Impact: **(unverified)** that this causes wrong staleness in practice. A recently used project could be offered for `node_modules` removal. Artifacts are only `review` tier, and apply still requires approval.
- Fix approach: Also consider the newest `.git` index or lock timestamp, and show the decision basis in the entry reason.

**Path validation for Mole entries relies on `apply` alone:**
- Issue: See the Mole tier item above. Correctness relies on `apply.refusal` rejecting non-normalized paths.
- Files: `scripts/maccleanup/apply.py` (line 71)
- Impact: The protection is in one place only.

## Performance Bottlenecks

**Repeated tree walks per entry:**
- Problem: Each Downloads item is walked by `tree_stats` (line 65 of `downloads.py`) and then again by `GitGuard.check`, which calls `os.walk` over the whole tree (`denylist.py` lines 302-313). `apply.refusal` repeats both (`apply.py` lines 96-102 and line 103).
- Files: `scripts/maccleanup/scanners/downloads.py` (lines 65, 79); `scripts/maccleanup/denylist.py` (lines 293-313); `scripts/maccleanup/apply.py` (lines 96-103)
- Cause: No shared cache of tree walks. `sizes._LAST` (`sizes.py` lines 18-23) is a module-level dict that is never cleared and holds one entry per path.
- Improvement path: Compute stats and repo state in one walk. Bound or clear `_LAST`.

**Quadratic manifest writes during a batch:**
- Problem: Each move rewrites the entire manifest JSON and calls `fsync`, twice per item (`quarantine.py` lines 66-91, `_write_manifest` at lines 23-29). The action log also calls `fsync` per record (`actionlog.py` line 24).
- Files: `scripts/maccleanup/quarantine.py` (lines 23-29, 76-77, 86); `scripts/maccleanup/actionlog.py` (lines 21-26)
- Cause: Durability is per item, and the manifest grows with the batch, so total work is O(n²) in batch size.
- Improvement path: Write a journal line per item, and rewrite the manifest only at the end of the batch.

**Holds-last-copy check is O(n·m):**
- Problem: `_holds_last_copy` scans all plan entries for each path (`apply.py` lines 107-113).
- Files: `scripts/maccleanup/apply.py` (lines 107-113)
- Improvement path: Precompute the set of kept copies once in `_Applier.__init__`.

**Scanner thread pool shares unsynchronized caches:**
- Problem: One `GitGuard` instance, with `_cache` and `_overrides` dicts, is shared by up to six scanner threads (`scanners/__init__.py` line 66 creates the pool; `denylist.py` lines 187-190 define the caches).
- Files: `scripts/maccleanup/scanners/__init__.py` (lines 37-39, 66); `scripts/maccleanup/denylist.py` (lines 187-190, 217-230)
- Impact: Duplicate `git` calls under concurrency. No incorrect result is confirmed, because the dict operations are individually atomic in CPython. **(unverified)** on other interpreters.

**Health history grows without limit:**
- Problem: Every `report` appends one line to `health.jsonl`, and the trend function reads the entire file on each call.
- Files: `scripts/maccleanup/scanners/health.py` (lines 103-119 read; lines 131-134 append)
- Improvement path: Keep the last N records, or read backwards from the end of the file.

**Action log and plans are never pruned:**
- Problem: `log.jsonl` grows on every action (`actionlog.py` line 21), and each scan writes a full plan with absolute paths and environment data (`plan.py` lines 135-156). Nothing removes old plans.
- Files: `scripts/maccleanup/actionlog.py`; `scripts/maccleanup/plan.py` (lines 135-156)
- Impact: Disk use in `~/.mac-cleanup` grows steadily. Plans contain every file path that was scanned, which is private data kept without a retention rule. Plans are written with mode 0600 (`plan.py` line 146), which limits exposure.

## Security Considerations

**Hook exit codes:**
- Risk: A non-2 exit from a hook is treated by Claude Code as a non-blocking error **(unverified for this repo's Claude Code version)**. The guard's blocking path depends on exiting with 2 (`guard.py` line 162).
- Files: `hooks/guard.py` (lines 149-172)
- Current mitigation: Exit 2 on guard failure when marked. See the fail-open item above.

**External tool execution from the scanner phase:**
- Risk: Scans run `brew`, `docker`, `npm`, `yarn`, `pnpm`, `cargo`, `mo`, `xcrun`, `mdfind`, `mdls`, `tmutil` and `osascript` (`scanners/*.py`, call sites listed in the grep of `runner.run`). Package managers read their own config files (for example `~/.npmrc`) and run with the home directory as the working directory (`scanners/package_caches.py` line 20).
- Current mitigation: `env.py` restricts PATH to absolute entries (lines 16-19), disables git transports (line 38), and sets `HOMEBREW_NO_AUTO_UPDATE` (line 9). Apply uses only a fixed argv list in `commands.py` (lines 9-17, 30-41).
- Recommendations: Add a note to `README.md` that scans execute these tools.

**Launcher trust:**
- Risk: The launcher and the guard accept exactly one path (`hooks/guard.py` lines 23-25). This is a sound design.
- Current mitigation: Exact string matching (`guard.py` line 70).

**Plan file is re-validated at apply time:**
- Risk: A plan file can be edited by anyone with user access. Apply treats it as untrusted, and rechecks path form, denylist, fingerprint, git state and open files (`apply.py` lines 67-126). `tests/test_apply_quarantine.py` has a test named `test_tampered_plan_cannot_reach_the_denylist` (line 102).
- Current mitigation: This is a strength. The remaining gaps are the TOCTOU items above.

## Fragile Areas

**Denylist and guard must agree:**
- Files: `scripts/maccleanup/denylist.py`; `hooks/guard.py` (lines 126-146)
- Why fragile: The guard builds its own `Denylist` from `cfg["extraDenylist"]`, and the applier builds another from the same config. Changes to one protected list must be reflected in both paths.
- Safe modification: Change the lists in `denylist.py` only, and extend `tests/test_hooks.py` and `tests/test_env_denylist.py` for each change.
- Test coverage: Both suites exist. Coverage of the credential suffix list is a gap (see above).

**Mole output parsing:**
- Files: `scripts/maccleanup/scanners/mole.py` (lines 26-40 `parse_preview`, `_ITEM` regex at line 29)
- Why fragile: The line format is parsed with a regex. A path containing the separator `  # ` is ambiguous. The code voids a whole section when a line does not match (lines 37-40), which is conservative.
- Safe modification: Keep the damaged-section rule. Add a test for paths with `  # ` in them.
- Test coverage: `tests/test_hostile_input.py` (line 88, `test_forged_mole_line_voids_its_section`) covers the forged-line case.

**Shared mutable module state in sizes:**
- Files: `scripts/maccleanup/sizes.py` (lines 18-23, 63)
- Why fragile: `last_stats` returns a cached result keyed by path, so the answer depends on which function ran last. `plan.entry` relies on this cache to match what `apply` computes (`plan.py` lines 43-45).
- Safe modification: Pass the stats explicitly instead of through the cache.

**Bash 3.2 launcher:**
- Files: `scripts/mac-cleanup` (line 2 comment)
- Why fragile: CI only checks the syntax with `/bin/bash -n` (`.github/workflows/ci.yml` line 25). Runtime behavior is covered by the smoke test only.
- Safe modification: Keep the launcher to a single `exec` line.

## Scaling Limits

**Large trees:**
- Current capacity: Not measured. **(unverified)** No benchmark or size limit exists in the repo.
- Limit: Each scanner walks its roots fully. `duplicates.py` (line 33) hashes every file at or above `duplicateMinMB` under `personalRoots`, which defaults to `~/Downloads` and `~/Movies` (`config.py` line 20).
- Scaling path: Cache hashes by `(dev, inode, mtime, size)` between runs.

**Batch size:**
- Current capacity: Not measured.
- Limit: The quadratic manifest write (see Performance above).

## Dependencies at Risk

**Mole (`mo`):**
- Risk: The scanner depends on Mole's dry-run output format and on its `--dry-run` behavior. Neither is pinned.
- Impact: A Mole change can silently produce an empty list (the scanner then skips, `mole.py` lines 38-46) or, in the worst case, a non-dry run.
- Migration plan: Pin the version range in `README.md`, and check the help output before the first call.

**Claude Code plugin schema:**
- Risk: `hooks/hooks.json` depends on the current hook schema. Its `args` (exec form) is documented at https://code.claude.com/docs/en/hooks (checked 2026-12-08). CI pins `@anthropic-ai/claude-code@2.1.337` (`.github/workflows/ci.yml` line 36) and runs `claude plugin validate .`, which may catch schema drift.

## Missing Critical Features

**No undo for purge:**
- Problem: `quarantine purge` is permanent. Retention is 7 days by default (`config.py` line 16) and the skill asks for confirmation (`skills/quarantine/SKILL.md` line 11). The code has no confirmation of its own.
- Blocks: Recovery of any file after retention.

**No per-item purge record before deletion:**
- Problem: See the purge item above.
- Blocks: Reliable audit of what was deleted if a purge fails midway.

## Test Coverage Gaps

**Purge failure paths:**
- What's not tested: Partial failure of `_delete`, and an `OSError` from `purge` reaching `cli.py`.
- Files: `scripts/maccleanup/quarantine.py` (lines 185-213); `tests/test_apply_quarantine.py` (`test_purge_respects_retention` at line 76 and `test_purge_does_not_follow_symlinks` at line 87)
- Risk: Partial deletion goes unnoticed.
- Priority: High

**Restore and offload races:**
- What's not tested: Concurrent creation of the original path during restore, and a file modified between the offload checksum and the move.
- Files: `scripts/maccleanup/quarantine.py` (lines 153-161); `scripts/maccleanup/offload.py` (lines 109-111)
- Risk: Overwrite or a NAS copy that does not match the original.
- Priority: Medium

**Home-level git repository:**
- What's not tested: A `.git` directory at `$HOME` with uncommitted work.
- Files: `scripts/maccleanup/denylist.py` (lines 265-273)
- Risk: Unguarded move of files under home.
- Priority: High

**Credential suffixes beyond `.pem .p12 .pfx`:**
- What's not tested: `.env`, `.key`, `id_rsa*` in personal roots.
- Files: `scripts/maccleanup/denylist.py` (line 49)
- Risk: Credential files quarantined and purged.
- Priority: High

**Guard exception paths:**
- What's not tested: Invalid JSON on stdin, or an exception in `decide` with `guard: "always"`.
- Files: `hooks/guard.py` (lines 149-172); `tests/test_hooks.py`
- Risk: Fail-open guard.
- Priority: High

**Scanner integration on a real disk layout:**
- What's not tested: Scanners run against fixtures (`tests/helpers.py`), not a real home directory layout with cloud placeholders, APFS case folding and real Mole output.
- Files: `tests/helpers.py`; `tests/test_scan_plan.py`
- Risk: **(unverified)** how well fixtures match real macOS behavior.
- Priority: Medium

---

*Concerns audit: 2026-12-08*
