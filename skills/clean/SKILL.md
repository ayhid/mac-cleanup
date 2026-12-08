---
description: Walk through a cleanup plan, ask for approval, then apply only what was approved.
argument-hint: "<plan-id|latest>"
disable-model-invocation: true
---

Plan: `$ARGUMENTS` (use `latest` if empty). The script is `"${CLAUDE_PLUGIN_ROOT}/scripts/mac-cleanup"`. Run it alone, without pipes or redirects.

1. Start with `show <plan> --json --summary`. Then take one category and tier at a time, in this order: dev, system, personal; safe, then review, then personal. A group can hold hundreds of cache files: present it by kind and section with the largest examples, and use `show <plan> --json --category <c> --tier <t> --limit 40` for detail.
2. For each group, show what is in it with sizes and entry ids, then ask the user for approval. Wait for the answer. Silence or an unclear reply is not approval.
   - **safe** and **review**: the user may approve the whole group (`--group dev:safe`) or single entries (`--entry e-0001`). Show the list before asking about a review group.
   - **personal**: approve entry by entry only, with `--entry`. Show each path. For duplicates, show which copy is kept.
   - **report** entries are never applied; mention the useful ones and how the user can act on them.
3. Entries with `reversible: false` (Docker, Homebrew cleanup, simulators) need a second, explicit question saying they cannot be undone. Add `--confirm-irreversible` only for those the user confirmed, in a separate `apply` call.
4. First run `apply <plan> ... --dry-run --json` and show anything that would be skipped. Then run the same call without `--dry-run`.
5. Report what was quarantined, skipped (with the reason) and run. Give the batch id, say that space is freed only after purging, and mention `/mac-cleanup:quarantine`.

Never delete anything yourself, never edit plan files, and never work around a skipped entry.
