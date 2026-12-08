"""Allocated sizes and hashes. Never follows symlinks or reads cloud placeholders."""

import hashlib
import os
import stat as stat_mod

SF_DATALESS = 0x40000000  # macOS flag: file content lives only in the cloud


def is_dataless(st):
    return bool(getattr(st, "st_flags", 0) & SF_DATALESS)


def allocated(st):
    return getattr(st, "st_blocks", 0) * 512


_LAST = {}


def last_stats(path):
    """The result of the latest tree_stats for path, walking only if there is none."""
    return _LAST[path] if path in _LAST else tree_stats(path)


def tree_stats(path):
    """Return (reclaimable_bytes, newest_mtime, file_count) for a file or folder.

    A hardlinked file is counted only if every one of its links is inside the
    tree, because removing some links frees nothing.
    """
    try:
        root = os.lstat(path)
    except OSError:
        return 0, 0, 0
    total, newest, count = 0, root.st_mtime, 0
    links = {}  # (dev, ino) -> [seen, nlink, bytes]
    stack = [(path, root)]
    while stack:
        current, st = stack.pop()
        newest = max(newest, st.st_mtime)
        if stat_mod.S_ISDIR(st.st_mode):
            total += allocated(st)
            try:
                with os.scandir(current) as entries:
                    for entry in entries:
                        try:
                            child = entry.stat(follow_symlinks=False)
                        except OSError:
                            continue
                        if child.st_dev == root.st_dev:
                            stack.append((entry.path, child))
            except OSError:
                continue
        else:
            count += 1
            if st.st_nlink > 1:
                record = links.setdefault((st.st_dev, st.st_ino), [0, st.st_nlink, allocated(st)])
                record[0] += 1
            else:
                total += allocated(st)
    total += sum(size for seen, nlink, size in links.values() if seen >= nlink)
    _LAST[path] = (total, newest, count)
    return _LAST[path]


def sha256(path, limit=None):
    digest = hashlib.sha256()
    remaining = limit
    with open(path, "rb") as handle:
        while remaining is None or remaining > 0:
            chunk = handle.read(1 << 20 if remaining is None else min(1 << 20, remaining))
            if not chunk:
                break
            digest.update(chunk)
            if remaining is not None:
                remaining -= len(chunk)
    return digest.hexdigest()


def human(size):
    value = float(size or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1000 or unit == "TB":
            return ("%d %s" % (value, unit)) if unit == "B" else ("%.1f %s" % (value, unit))
        value /= 1000
