---
name: mac-cleanup-knowledge
description: Reference for what is safe or unsafe to remove on a developer Mac - caches, build artifacts, Docker, Xcode, app leftovers, risk tiers, Intel vs Apple Silicon paths. Use when judging whether a macOS path can be removed or explaining a mac-cleanup plan.
---

# Mac cleanup reference

Architecture details: [Intel](references/intel.md), [Apple Silicon](references/apple-silicon.md). Deciding whether an app is gone: [uninstalled apps](references/uninstalled-apps.md).

## Risk tiers

| Tier | Meaning | Approval |
|---|---|---|
| safe | Regenerates by itself | Per group |
| review | Rebuildable with effort, or needs a look | Per group, after seeing the list |
| personal | The user's own data | Entry by entry |
| report | Never applied | None |

## What regenerates

| Item | Regenerates? | Cost of removing it |
|---|---|---|
| npm, Yarn, pnpm, bun, pip, Cargo download caches | Yes | Slower next install; needs network |
| Homebrew cache | Yes | Re-download |
| Xcode DerivedData, simulator caches | Yes | One full rebuild |
| `node_modules`, `target/`, `.next/`, `.turbo/` | From the lockfile or source | Reinstall or rebuild |
| `.venv` | Only if dependencies are written down | Check for a lockfile or requirements file |
| `dist/` | Usually | Offered only when git ignores it |
| Xcode Archives | **No** | Loses debug symbols for shipped builds |
| Docker build cache, dangling images | Yes | Slower next build |
| Docker volumes | **No** | May be a database |
| iOS DeviceSupport | Yes | Re-copied from the device |
| App caches in `~/Library/Caches` | Usually | Some apps keep downloads there |

## Never touched

`~/Documents`, `~/Desktop`, `~/Pictures`, `~/Music`, photo and music libraries, iCloud Drive and other cloud folders, Mail and Messages, `~/.ssh`, `~/.gnupg`, `~/.aws`, `~/.kube`, keychains, password manager data, `/System`, and any git repo with uncommitted, stashed or unpushed work.

## Things that mislead

- `Docker.raw` is a sparse file: its listed size is the limit, not what it occupies.
- Hardlinked pnpm store files free nothing while a project still links to them.
- APFS clones share blocks, so deleting one copy may free less than its size.
- "Purgeable" space and local snapshots are reclaimed by macOS on demand.
- Quarantine is on the same volume: space returns only after a purge.
