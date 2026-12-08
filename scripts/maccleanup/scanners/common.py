"""State shared by scanners during one run."""

import os
import re

from .. import config as config_mod
from .. import plan, sizes

DAY = 86400
_UNITS = {"b": 1, "k": 10**3, "kb": 10**3, "mb": 10**6, "gb": 10**9, "tb": 10**12,
          "kib": 2**10, "mib": 2**20, "gib": 2**30}


# Caches that also keep things which cannot be rebuilt (IDE local history).
STATEFUL_CACHES = ("library/caches/jetbrains", "library/caches/google/androidstudio")


def holds_state(path):
    lowered = path.lower() + "/"
    return any("/%s" % name in lowered for name in STATEFUL_CACHES) or lowered.endswith(
        "/library/caches/google/")


class Skip(Exception):
    """A scanner cannot run here (missing tool, nothing configured)."""


class Scan:
    def __init__(self, ctx, cfg, deny, git, now):
        self.ctx, self.cfg, self.deny, self.git, self.now = ctx, cfg, deny, git, now
        self.notes = {}
        self.mole_used = False

    def days(self, key):
        return self.cfg["thresholds"][key]

    def age_days(self, mtime):
        return int((self.now - mtime) // DAY)

    def project_roots(self):
        return config_mod.project_roots(self.ctx, self.cfg)

    def personal_roots(self):
        return config_mod.personal_roots(self.ctx, self.cfg)

    def add(self, found, category, kind, tier, path, reason, size=None, min_size=1, **kwargs):
        """Append a path entry unless it is denylisted or empty."""
        if self.deny.check(path):
            return
        if size is None:
            size = sizes.tree_stats(path)[0]
        if size < min_size:
            return
        found.append(plan.entry(category, kind, tier, size, reason, path=path, **kwargs))


def children(path):
    """Sorted direct children, ignoring symlinks and unreadable folders."""
    try:
        with os.scandir(path) as entries:
            return sorted((e for e in entries if not e.is_symlink()), key=lambda e: e.name)
    except OSError:
        return []


def _device(path):
    try:
        return os.lstat(path).st_dev
    except OSError:
        return None


def walk_files(scan, roots, skip_dirs=()):
    """Yield (path, stat) for regular files under roots, without protected trees."""
    seen = set()
    for root in roots:
        device = os.stat(root).st_dev
        for current, dirs, files in os.walk(root):
            dirs[:] = sorted(
                d for d in dirs
                if not d.startswith(".") and d not in skip_dirs
                and not d.endswith(".app") and not scan.deny.check(os.path.join(current, d))
                and _device(os.path.join(current, d)) == device
            )
            for name in sorted(files):
                path = os.path.join(current, name)
                try:
                    st = os.lstat(path)
                except OSError:
                    continue
                if not os.path.isfile(path) or os.path.islink(path):
                    continue
                if (st.st_dev, st.st_ino) in seen or sizes.is_dataless(st):
                    continue
                seen.add((st.st_dev, st.st_ino))
                yield path, st


def parse_size(text):
    """Parse '1.2GB (30%)' style sizes printed by docker and brew."""
    match = re.match(r"\s*([\d.]+)\s*([A-Za-z]*)", text or "")
    if not match:
        return 0
    try:
        return int(float(match.group(1)) * _UNITS.get(match.group(2).lower() or "b", 1))
    except ValueError:
        return 0
