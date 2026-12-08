"""Downloads by type and age; installers are flagged."""

import os
import zipfile

from .. import sizes
from .common import Skip, children

TYPES = {
    "installer": (".dmg", ".pkg", ".iso", ".xip"),
    "archive": (".zip", ".tar", ".gz", ".tgz", ".7z", ".rar", ".xz"),
    "video": (".mp4", ".mkv", ".mov", ".avi", ".webm"),
    "audio": (".mp3", ".wav", ".flac", ".m4a"),
    "image": (".jpg", ".jpeg", ".png", ".gif", ".heic", ".webp", ".svg"),
    "document": (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".csv", ".txt", ".md"),
}
# Handled by the media offload scanner.
MEDIA = (".epub", ".mobi", ".azw3", ".cbz", ".cbr", ".cb7", ".stl", ".3mf", ".gcode", ".step", ".stp")


def file_type(name):
    ext = os.path.splitext(name)[1].lower()
    return next((kind for kind, exts in TYPES.items() if ext in exts), "other")


def may_be_personal(path):
    """A disc image of someone's own data: any .iso, or an encrypted .dmg."""
    if path.lower().endswith(".iso"):
        return True
    try:
        if path.lower().endswith(".dmg") and not sizes.is_dataless(os.lstat(path)):
            with open(path, "rb") as handle:
                return handle.read(8) == b"encrcdsa"
    except OSError:
        return True
    return False


def zipped_installed_app(shared, path):
    """Name of the installed app a zip contains, or None."""
    try:
        if sizes.is_dataless(os.lstat(path)):
            return None
        with zipfile.ZipFile(path) as archive:
            names = {n.split("/", 1)[0] for n in archive.namelist()} - {"__MACOSX"}
        if len(names) != 1:  # anything beside the app may be the user's own
            return None
    except (OSError, zipfile.BadZipFile):
        return None
    for name in sorted(names):
        for folder in (shared.ctx.sys_path("/Applications"), shared.ctx.path("Applications")):
            if name.endswith(".app") and os.path.isdir(os.path.join(folder, name)):
                return name
    return None


def scan(shared):
    root = shared.ctx.path("Downloads")
    if not os.path.isdir(root):
        raise Skip("no Downloads folder")
    found = []
    for item in children(root):
        if item.name.startswith(".") or item.name.lower().endswith(MEDIA):
            continue
        size, newest, _ = sizes.tree_stats(item.path)
        age = shared.age_days(newest)
        kind = "folder" if item.is_dir() else file_type(item.name)
        meta = {"type": kind, "ageDays": age}
        app = zipped_installed_app(shared, item.path) if item.name.lower().endswith(".zip") else None
        if app:
            meta["installedApp"] = app
            reason, entry_kind = "Zip of %s, which is installed" % app, "installer"
        elif kind == "installer" and age >= shared.days("installerAgeDays"):
            reason, entry_kind = "Installer, %d days old" % age, "installer"
        elif age >= shared.days("downloadsAgeDays"):
            reason, entry_kind = "%s, %d days old" % (kind, age), "old-download"
        else:
            continue
        if shared.git.check(item.path):
            continue
        installer = entry_kind == "installer" and not may_be_personal(item.path)
        tier = "review" if installer else "personal"
        shared.add(found, "personal", entry_kind, tier, item.path, reason, size=size, meta=meta)
    return found
