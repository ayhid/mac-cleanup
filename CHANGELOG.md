# Changelog

Releases follow [Semantic Versioning](https://semver.org/) and are generated from [Conventional Commits](https://www.conventionalcommits.org/).

## 0.1.0

- Plan-then-confirm cleanup with risk tiers, quarantine, restore and retention-bound purge.
- Scanners for project artifacts, package caches, Xcode, Homebrew, Docker, app leftovers, Downloads, duplicates, large files, media offload, architecture leftovers and health.
- Mole's dry run used as a source when `mo` is installed.
- `mac-analyzer` agent and knowledge skill.
- Command guard: in a cleanup session the shell only runs the plugin's script, and moving or deleting asks for confirmation.
- Intel and Apple Silicon support.
