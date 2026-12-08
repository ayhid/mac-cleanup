"""Files over the size threshold anywhere in home, outside Library."""

import os

from .. import plan, sizes
from .common import walk_files

SKIP = ("Library", "node_modules", "Applications")


def spotlight(shared, minimum):
    """(path, stat) pairs from the Spotlight index, or None if it cannot be used."""
    ctx = shared.ctx
    code, out, _ = ctx.runner.run(["mdutil", "-s", "/System/Volumes/Data"], timeout=30)
    if code != 0 or "Indexing enabled" not in out:
        return None
    code, out, _ = ctx.runner.run(
        ["mdfind", "-0", "-onlyin", ctx.home, "kMDItemFSSize > %d" % minimum], timeout=120)
    if code != 0:
        return None
    found = []
    for path in sorted(out.split("\0")):
        if not path.startswith(ctx.home + os.sep):
            continue
        folders = path[len(ctx.home) + 1:].split(os.sep)[:-1]
        if any(f.startswith(".") or f in SKIP or f.endswith(".app") for f in folders):
            continue
        try:
            st = os.lstat(path)
        except OSError:
            continue
        if os.path.isfile(path) and not os.path.islink(path) and not sizes.is_dataless(st):
            found.append((path, st))
    return found


def scan(shared):
    minimum = shared.days("largeFileMB") * 10**6
    files = spotlight(shared, minimum)
    if files is None:
        shared.notes["large_files"] = "Spotlight unavailable; walked the home folder (slow)"
        files = walk_files(shared, [shared.ctx.home], skip_dirs=SKIP)
    found = []
    for path, st in files:
        size = sizes.allocated(st)
        if size < minimum or shared.deny.check(path) or shared.git.enclosing_repo(path):
            continue
        age = shared.age_days(st.st_mtime)
        found.append(plan.entry("personal", "large-file", "personal", size,
                                "Large file, unchanged for %d days" % age,
                                path=path, meta={"ageDays": age}))
    return found
