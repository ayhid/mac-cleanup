# Changelog

This project follows [Semantic Versioning](https://semver.org/). Each release bumps `version` in `.claude-plugin/plugin.json` and is tagged `vX.Y.Z`.

## 0.1.0

- Plan-then-confirm cleanup with risk tiers, quarantine, restore and retention-bound purge.
- Scanners for project artifacts, package caches, Xcode, Homebrew, Docker, app leftovers, Downloads, duplicates, large files, media offload, architecture leftovers and health.
- Mole's dry run used as a source when `mo` is installed.
- `mac-analyzer` agent, knowledge skill and deletion guard hooks.
- Intel and Apple Silicon support.
