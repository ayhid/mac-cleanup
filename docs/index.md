# mac-cleanup

mac-cleanup is a free, MIT-licensed plugin that frees disk space on a developer's Mac, Intel or Apple Silicon. It runs in Claude Code, Anthropic's coding tool, which is priced separately. It finds what is taking space, explains it, and moves only what you approve into a quarantine you can restore from.

- Website: https://ayhid.github.io/mac-cleanup/
- Source: https://github.com/ayhid/mac-cleanup

## Install

mac-cleanup runs inside [Claude Code](https://code.claude.com/docs/en/overview), Anthropic's coding tool. Install Claude Code first. These commands are for Claude Code in a terminal: start it with `claude`, then enter them one at a time. The VS Code panel and the desktop app install plugins through their own screens: follow Anthropic's steps for [VS Code](https://code.claude.com/docs/en/vs-code#manage-plugins) or [the desktop app](https://code.claude.com/docs/en/desktop#install-plugins), using the marketplace `ayhid/mac-cleanup`.

1. `/plugin marketplace add ayhid/mac-cleanup`: tells Claude Code where the plugin lives.
2. `/plugin install mac-cleanup@mac-cleanup`: opens the plugin's details. Choose there who it is installed for (the "scope") to install it.
3. `/reload-plugins`: loads it into this session, if Claude Code has not already.
4. `/mac-cleanup:scan dev`: writes a plan for developer files and shows a summary. Moves nothing.
5. `/mac-cleanup:clean latest`: walks through that plan and asks what to approve. Claude Code asks you to confirm before anything moves.

Approved files wait in quarantine, still on your disk. `/mac-cleanup:quarantine restore` puts them back. `/mac-cleanup:quarantine purge` frees the space, by default 7 days or more after the move.

Use a new Claude Code session. Until 12 hours after your last mac-cleanup command, Claude's only terminal command there is the plugin's script. Do other work in another session, or put `!` before your own command.

Claude reads the scan results: your file paths and names are sent to Anthropic or your model provider.

It needs `/usr/bin/python3` from the Xcode Command Line Tools (`xcode-select --install` installs them). Docker, Xcode, Homebrew and [Mole](https://github.com/tw93/Mole), a separate Mac cleaner, are optional. A full scan can take more than 10 minutes on a large disk.

## What stops it deleting unseen

Rules written in the plugin's code, with tests you can read.

- **Claude's terminal is limited.** After a mac-cleanup command, the only terminal command Claude can run in that session is the plugin's own script, one call at a time: no `rm`, no pipes, no chaining. This lasts until 12 hours after the last mac-cleanup command. [Guard code](https://github.com/ayhid/mac-cleanup/blob/main/hooks/guard.py), [guard tests](https://github.com/ayhid/mac-cleanup/blob/main/tests/test_hooks.py)
- **You confirm each change.** When Claude goes to apply a plan, restore or purge, Claude Code asks you to confirm first. [Hook setup](https://github.com/ayhid/mac-cleanup/blob/main/hooks/hooks.json), [confirmation tests](https://github.com/ayhid/mac-cleanup/blob/main/tests/test_hooks.py)
- **Each item is checked again.** Before a move, the script rechecks protected paths, links, git state and files open in a program, and that the item has not been replaced since the scan. Outside the safe caches, which change all the time, it also checks that nothing has changed. [Apply code](https://github.com/ayhid/mac-cleanup/blob/main/scripts/maccleanup/apply.py), [apply tests](https://github.com/ayhid/mac-cleanup/blob/main/tests/test_apply_quarantine.py)
- **Actions are logged.** Moves, restores and purges are added to `~/.mac-cleanup/log.jsonl` on your Mac. [Log code](https://github.com/ayhid/mac-cleanup/blob/main/scripts/maccleanup/actionlog.py)

The guard limits terminal commands, not everything Claude can do. See Limits below.

## How a cleanup works

1. **Scan** writes a plan and changes nothing else.
2. **Approve.** Caches and build folders are approved by group, personal files one at a time.
3. **Quarantine.** Each item is checked again, then moved to `~/.mac-cleanup/quarantine`. It can be restored until it is purged.
4. **Purge** is a separate command that keeps anything moved less than 7 days ago by default. Disk space is freed only at this step, because the quarantine is on the same disk.

## Video

[Watch it run in Claude Code](https://ayhid.github.io/mac-cleanup/video/highlight.mp4) (33 seconds, no sound). A scan lists what it found and leaves a repo with unpushed commits alone. After a yes, the plugin asks again, moves three caches to quarantine, then restores them. It comes from a real session on sample files; the terminal text is redrawn and trimmed, and some prompts, including the one before the restore, are left out. The repo in the video had unpushed commits before the scan, so it is only reported; commits made after a scan get the item refused at the move. The scan summary's 1020 MB and the 1.07 GB after the move are the same three caches: the first counts 1,024 bytes to a KB, the second 1,000. The video ends on the first two of the five install steps.

What the video shows:

1. **See everything before anything is deleted.** `/mac-cleanup:scan dev` finds 3 safe items (1020 MB), 2 to review (650 MB) and 1 report only (130 MB, not reclaimable), about 1.6 GB reclaimable.
2. **Unsaved work is left alone.** `code/side-project/node_modules`: "Keep: the repo has unpushed commits".
3. **Nothing moves until you say yes.** Xcode DerivedData (650 MB), the npm cache (325 MB) and the pip cache (94 MB) are listed with their paths, then "Do you approve this group?"
4. **Then the plugin asks again.** "mac-cleanup guard: this moves, restores or deletes files".
5. **Moved to quarantine, not deleted.** "Quarantined all 3 safe entries (1.07 GB)". The space isn't freed until you purge.
6. **Changed your mind? Restore it.** `/mac-cleanup:quarantine restore` puts all 3 items back.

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

`Docker.raw`, Docker's disk image, is only reported. To shrink it, remove unused Docker data, then restart Docker Desktop. Lowering its disk limit instead erases all images, containers and volumes.

## What it refuses to touch

- `Documents`, `Desktop`, `Pictures`, `Music`, photo and music libraries
- iCloud Drive and other cloud folders, Mail, Messages
- `~/.ssh`, `~/.gnupg`, `~/.aws`, `~/.kube`, keychains, password manager data
- `.pem`, `.p12` and `.pfx` files in your own folders
- Git repos with uncommitted, stashed or unpushed work
- `/System`

## Limits

- Docker removals, `brew cleanup` and simulator deletion cannot be undone. The plugin tells Claude to ask you a second time for them, and the script refuses them without a separate flag.
- A git repo at the home folder itself, such as a dotfiles repo, is not checked.
- Other secret files, such as `.env`, are not recognised by name. Read personal entries before approving them.
- Claude reads the scan results, including file paths and names. Like anything Claude reads, they are sent to Anthropic, or to the model provider you have set up ([how Claude Code handles data](https://code.claude.com/docs/en/data-usage)).
- The command guard limits terminal commands. It does not cover MCP servers or other plugins' tools.
- The guard and its confirm prompts are a Claude Code hook. If the hook cannot run, for example with hooks turned off, without `/usr/bin/python3` or after a timeout, they do not apply.
- The confirm prompts are not tested with Claude Code's permission prompts turned off (bypass permissions mode).

## Uninstall

Restore or purge anything in quarantine first. Then, in Claude Code in a terminal:

1. `/plugin uninstall mac-cleanup@mac-cleanup`
2. `/plugin marketplace remove mac-cleanup`
3. Delete `~/.mac-cleanup` yourself.
