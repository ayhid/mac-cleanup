"""Identical files: group by size, then by the first 64 KB, then by full hash."""

import os

from .. import plan, sizes
from .common import Skip, walk_files

HEAD = 64 * 1024


def _regroup(paths, key):
    groups = {}
    for path in paths:
        try:
            groups.setdefault(key(path), []).append(path)
        except OSError:
            continue
    return [(k, g) for k, g in groups.items() if len(g) > 1]


def choose_keeper(shared, paths, stats):
    """Prefer a copy outside Downloads, then the oldest, then the shortest path."""
    downloads = shared.ctx.path("Downloads") + os.sep
    return min(paths, key=lambda p: (p.startswith(downloads), stats[p].st_mtime, len(p), p))


def scan(shared):
    roots = shared.personal_roots()
    if not roots:
        raise Skip("no personalRoots folder exists")
    minimum = shared.days("duplicateMinMB") * 10**6
    stats = {}
    for path, st in walk_files(shared, roots, skip_dirs=("node_modules",)):
        if st.st_size >= minimum and not shared.deny.check(path):
            stats[path] = st
    found = []
    for _, same_size in _regroup(stats, lambda p: stats[p].st_size):
        for _, same_head in _regroup(same_size, lambda p: sizes.sha256(p, HEAD)):
            for digest, group in _regroup(same_head, sizes.sha256):
                keeper = choose_keeper(shared, group, stats)
                for path in sorted(group):
                    if path == keeper or shared.git.enclosing_repo(path):
                        continue
                    found.append(plan.entry(
                        "personal", "duplicate", "personal", stats[path].st_blocks * 512,
                        "Same content as %s" % keeper, path=path,
                        meta={"keeper": keeper, "sha256": digest}))
    return found
