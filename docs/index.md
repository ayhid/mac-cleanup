# mac-cleanup

mac-cleanup is a free, MIT-licensed Claude Code plugin that frees disk space on a developer's Mac, Intel or Apple Silicon. It finds what is taking space, explains it, and moves only what you approve into a quarantine you can restore from.

- Website: https://ayhid.github.io/mac-cleanup/
- Source: https://github.com/ayhid/mac-cleanup

## Install

mac-cleanup runs inside [Claude Code](https://code.claude.com/docs/en/overview), Anthropic's coding tool. Install Claude Code first, then enter these one at a time:

1. `/plugin marketplace add ayhid/mac-cleanup`
2. `/plugin install mac-cleanup@mac-cleanup`
3. `/reload-plugins`
4. `/mac-cleanup:scan dev`

Use a spare Claude Code session: for 12 hours after a mac-cleanup command, Claude's shell there runs only this plugin.

It needs `/usr/bin/python3` from the Xcode Command Line Tools. Docker, Xcode, Homebrew and Mole are optional. A scan can take several minutes.

## How a cleanup works

1. **Scan** writes a plan and changes nothing else.
2. **Approve.** Caches and build folders are approved by group, personal files one at a time.
3. **Quarantine.** Each item is checked again, then moved to `~/.mac-cleanup/quarantine`. It can be restored until it is purged.
4. **Purge** is a separate command that keeps anything moved less than 7 days ago by default. Disk space is freed only at this step, because the quarantine is on the same disk.

## Commands

| Command | What it does |
|---|---|
| `/mac-cleanup:scan [dev\|system\|personal\|health]` | Writes a plan and shows a summary |
| `/mac-cleanup:clean <plan-id\|latest>` | Walks through a plan, asks for approval, applies what you approved |
| `/mac-cleanup:quarantine [list\|restore\|purge]` | Manages what was moved |
| `/mac-cleanup:report` | Disk usage, snapshots, growth, login and background items |

## What it finds

- **Development:** build folders in stale projects (such as `node_modules`, `target`, `.venv`), package manager caches, Homebrew and Docker leftovers, Xcode DerivedData, archives and simulators.
- **System:** caches and logs, data left behind by uninstalled apps, apps not opened for months.
- **Personal:** old downloads, large files, duplicates, ebooks, manga and 3D print files, with optional copy to a NAS.
- **Health:** disk usage and growth, local snapshots, login and background items.

## What it refuses to touch

- `Documents`, `Desktop`, `Pictures`, `Music`, photo and music libraries
- iCloud Drive and other cloud folders, Mail, Messages
- `~/.ssh`, `~/.gnupg`, `~/.aws`, `~/.kube`, keychains, password manager data
- `.pem`, `.p12` and `.pfx` files in your own folders
- Git repos with uncommitted, stashed or unpushed work
- `/System`

## Limits

- Docker removals, `brew cleanup` and simulator deletion cannot be undone. Each needs a second confirmation.
- A git repo at the home folder itself, such as a dotfiles repo, is not checked.
- Other secret files, such as `.env`, are not recognised by name. Read personal entries before approving them.
- Claude reads the scan results, including file paths and names.
- The command guard does not cover MCP servers or other plugins' tools.

## Uninstall

Restore or purge anything in quarantine first. Then:

1. `/plugin uninstall mac-cleanup@mac-cleanup`
2. `/plugin marketplace remove mac-cleanup`
3. Delete `~/.mac-cleanup` yourself.
