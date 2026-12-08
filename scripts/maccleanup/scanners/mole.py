"""Use Mole's dry run as a source when `mo` is installed.

Only `mo clean --dry-run` is ever run. Approved paths go through our own
quarantine, so they stay reversible, unlike running `mo clean`.
"""

import os
import re
import time

from .. import plan, sizes
from .common import Skip, holds_state, parse_size

_ITEM = re.compile(r"^(/.*?)  # (size unknown|[\d.]+\s*[KMGT]?i?B)(?:, (\d+) items)?$")
_SAFE_ROOT = "Library/Caches"


def parse_preview(text):
    """Return (section, path, size, count) tuples from clean-list.txt."""
    section, items, damaged = "Uncategorized", [], set()
    for line in text.split("\n"):
        if line.startswith("=== ") and line.endswith(" ==="):
            section = line[4:-4]
            continue
        match = _ITEM.match(line.rstrip())
        if match:
            items.append((section, match.group(1), parse_size(match.group(2)),
                          int(match.group(3) or 1)))
        elif line.strip() and not line.startswith("#"):
            # A file name containing a newline can forge entries; trust none here.
            damaged.add(section)
    return [item for item in items if item[0] not in damaged]


def scan(shared):
    ctx = shared.ctx
    if shared.cfg["mole"] in ("off", False):
        raise Skip("Mole is turned off in the config")
    if not ctx.runner.which("mo"):
        raise Skip("Mole (mo) is not installed")
    started = time.time()
    code, _, err = ctx.runner.run(["mo", "clean", "--dry-run"], timeout=900)
    listing = ctx.path(".config", "mole", "clean-list.txt")
    # A leftover list from an older run must not be mistaken for this one.
    if code != 0 or not os.path.isfile(listing) or os.path.getmtime(listing) < started - 2:
        raise Skip("Mole dry run gave no fresh list (exit %s) %s" % (code, err.strip()[:160]))
    with open(listing, encoding="utf-8", errors="replace") as handle:
        items = parse_preview(handle.read())
    shared.mole_used = True
    found = []
    for section, path, listed, count in items:
        if not os.path.lexists(path) or os.path.islink(path) or shared.deny.check(path):
            continue
        size = sizes.tree_stats(path)[0] or listed
        meta = {"source": "mole", "section": section}
        mine = path.startswith(ctx.home + os.sep)
        if count > 1 or not mine:
            why = ("Mole groups %d items on this line" % count if count > 1
                   else "Outside your home folder; needs admin rights")
            found.append(plan.entry("system", "mole", "report", size,
                                    why + "; use `mo clean` yourself", path=path, meta=meta))
            continue
        blocked = shared.git.check(path, deep=False)
        if blocked:
            found.append(plan.entry("system", "mole", "report", size, "Protected: " + blocked,
                                    path=path, meta=meta))
            continue
        tier = "safe" if path.startswith(ctx.path(_SAFE_ROOT) + os.sep) else "review"
        if holds_state(path):
            tier = "personal"
        found.append(plan.entry("system", "mole", tier, size, "Mole: " + section,
                                path=path, meta=meta))
    return found
