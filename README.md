# mac-cleanup

A Claude Code plugin that cleans up a developer's Mac without surprises. Scripts do the scanning, sizing, moving and deleting and print JSON. Claude reads it, explains it and recommends. Nothing moves until you approve it, and what moves goes to a quarantine you can restore from.

## Supported Macs

Intel (`x86_64`) and Apple Silicon (`arm64`). The architecture, macOS version and Homebrew prefix are detected at run time. It needs `/usr/bin/python3` (installed with the Xcode Command Line Tools) and nothing else. Docker, Xcode, Homebrew and Mole are optional: a missing tool is reported and skipped.

## Install

```
/plugin marketplace add ayhid/mac-cleanup
/plugin install mac-cleanup@mac-cleanup
```

## Commands

| Command | What it does |
|---|---|
| `/mac-cleanup:scan [dev\|system\|personal\|health]` | Writes a plan and shows a summary. Changes nothing else. |
| `/mac-cleanup:clean <plan-id\|latest>` | Walks through the plan, asks for approval, applies approved entries. |
| `/mac-cleanup:report` | Disk usage, purgeable space, snapshots, growth, login and background items. |
| `/mac-cleanup:quarantine [list\|restore\|purge]` | Manages quarantined files. |

A full scan reads many files and can take several minutes, mostly in Mole and in large project folders. The same script works from a terminal: `scripts/mac-cleanup --help`. Every scan accepts `--json`, `--dry-run` (write no plan) and `--scanner <name>`.

## What it looks at

- **Dev:** `node_modules`, `target/`, `.venv`, `.next/`, `dist/`, `.turbo/` in stale projects; npm, Yarn, pnpm, bun, pip and Cargo caches; `brew cleanup -n`; Docker leftovers and `Docker.raw`; Xcode DerivedData, Archives, simulators and runtimes.
- **System:** caches and logs, data left by uninstalled apps, apps you have not opened for months.
- **Personal:** Downloads, large files, duplicates, ebooks, manga and 3D print files.
- **Health:** snapshots and background items.
- **By architecture:** on Intel, broken links and unknown folders in `/usr/local`; on Apple Silicon, the Rosetta cache and an old Intel Homebrew.

If [Mole](https://github.com/tw93/Mole) is installed, only `mo clean --dry-run` is run. Its findings replace the built-in cache scan and go through the same quarantine, so they stay reversible. Mole lines that stand for several items, or are outside your home folder, are listed but not applied.

## Safety model

1. **Scan** writes `~/.mac-cleanup/plans/<id>.json` and does nothing else.
2. **Review** by tier:

   | Tier | Examples | Approval |
   |---|---|---|
   | safe | package caches, DerivedData | per group |
   | review | stale build artifacts, logs, installers | per group |
   | personal | Downloads, duplicates, Docker volumes | entry by entry |
   | report | `Docker.raw`, `/usr/local`, LaunchAgents | never applied |

3. **Apply** rechecks each entry (denylist, symlink, git state, changed since the scan, open in a program), then moves it to `~/.mac-cleanup/quarantine/<batch>/`.
4. **Purge** is a separate command and keeps anything younger than the retention period (7 days). **Space is only freed at this step**, because the quarantine is on the same disk.
5. Every action is appended to `~/.mac-cleanup/log.jsonl`.

**Cannot be undone:** Docker removals, `brew cleanup` and simulator deletion. They need a second confirmation.

**Never touched:** `~/Documents`, `~/Desktop`, `~/Pictures`, `~/Music`, photo and music libraries, iCloud Drive and other cloud folders, Mail, Messages, `~/.ssh`, `~/.gnupg`, `~/.aws`, `~/.kube`, keychains, password manager data, `.pem`/`.p12`/`.pfx` files in your own folders, `/System`, and any git repo with uncommitted, stashed or unpushed work. A folder is also refused if moving it would take a bare repository, a repo with linked worktrees, or git-ignored files that are not build output.

### The command guard

In a session where you have run a mac-cleanup command, and always for the `mac-analyzer` agent, a hook restricts what Claude can do:

- The shell (`Bash` and `Monitor`) runs **only the plugin's script**, one call at a time. No pipes, chaining or other programs.
- Applying a plan, restoring and purging **always ask you to confirm**.
- Writing a file asks you first. Denylisted paths cannot be written, and credential folders cannot be read or searched.

To run something else, type it yourself with a leading `!`, or start a new session. The restriction lasts 12 hours after the last mac-cleanup command. Other sessions are not affected unless you set `"guard": "always"`, which restricts every session this way.

The guard does not cover MCP servers or other plugins' tools.

## Configuration

`~/.mac-cleanup/config.json` is created on first run.

| Key | Default | Meaning |
|---|---|---|
| `thresholds.staleDays` | 60 | Project or leftover unchanged this long |
| `thresholds.largeFileMB` | 500 | Large file limit |
| `thresholds.duplicateMinMB` | 1 | Smallest file compared for duplicates |
| `thresholds.installerAgeDays` | 14 | Age before an installer is offered |
| `thresholds.downloadsAgeDays` | 90 | Age before another download is offered |
| `thresholds.unusedAppDays` | 180 | Age before an app is listed as unused |
| `thresholds.quarantineRetentionDays` | 7 | Minimum time in quarantine |
| `projectRoots` | `[]` | Code folders; empty means auto-detect under home |
| `personalRoots` | `["~/Downloads","~/Movies"]` | Where duplicates and media are searched |
| `extraDenylist` | `[]` | More paths never to touch (start with `/` or `~/`) |
| `nas.mountPath` | `null` | Mounted share, for example `/Volumes/media` |
| `nas.targets` | `ebooks`, `mangas`, `3d` | Folder per media kind |
| `nas.ssh.host`, `nas.ssh.remotePath` | `null` | Server-side hash check (key authentication) |
| `healthLogPath` | `null` | Read-only JSONL log for the growth trend (`ts`, `disk.used_gb` or `disk.usedBytes`) |
| `mole` | `"auto"` | `"off"` ignores Mole |
| `guard` | `"cleanup-sessions"` | `"always"` restricts the shell in every session |

macOS may ask for permission to read other apps' data or to list login items. Declining only skips those checks.

## Releases

[semantic-release](https://github.com/semantic-release/semantic-release) publishes from GitHub Actions after the tests pass on both architectures. It sets `version` in `plugin.json`, tags `vX.Y.Z` and creates the GitHub release.

| Branch | Publishes | Install |
|---|---|---|
| `main` | stable releases, listed in `CHANGELOG.md` | `/plugin marketplace add ayhid/mac-cleanup` |
| `alpha` | prereleases such as `0.2.0-alpha.1` | `/plugin marketplace add ayhid/mac-cleanup#alpha` |

Both channels use the same marketplace name, so remove one before adding the other.

The commit message decides the version: `fix:` is a patch, `feat:` a minor, and a `BREAKING CHANGE:` footer a major (which takes `0.x` to `1.0.0`). Other types, such as `docs:` or `ci:`, release nothing.

Work on `alpha`, then merge it into `main` with a merge commit, not a squash, so the commits and tags stay in the history. After a stable release, merge `main` back into `alpha`.

## Uninstall

```
/plugin uninstall mac-cleanup@mac-cleanup
/plugin marketplace remove mac-cleanup
```

Restore or purge anything in quarantine first, then delete `~/.mac-cleanup` yourself.

## Contributing

Issues and pull requests are welcome. Run `python3 -B -m unittest discover -s tests` and `python3 -B tests/validate_json.py`. Tests use temporary fixture trees and never touch your files. A new scanner only reads, returns entries, and handles a missing tool by raising `Skip`. A new irreversible command goes in `commands.py` with a fixed argument vector.

## License

MIT, copyright Ayoub Hidri.
