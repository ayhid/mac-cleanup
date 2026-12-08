"""Ebooks, manga and 3D print files to move to a NAS."""

import os

from .. import names, plan
from .common import walk_files

KINDS = {
    "ebooks": (".epub", ".mobi", ".azw3"),
    "mangas": (".cbz", ".cbr", ".cb7"),
    "3d": (".stl", ".3mf", ".gcode", ".step", ".stp"),
}


PDF_FOLDERS = {"mangas": ("manga", "mangas", "comics"), "ebooks": ("ebooks", "books", "livres")}


def kind_of(path, root=""):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        folders = {p.lower() for p in os.path.relpath(path, root or "/").split(os.sep)[:-1]}
        folders.add(os.path.basename(root).lower())
        return next((k for k, n in PDF_FOLDERS.items() if folders.intersection(n)), None)
    return next((kind for kind, exts in KINDS.items() if ext in exts), None)


def scan(shared):
    nas = shared.cfg["nas"]
    configured = bool(nas.get("mountPath"))
    roots = shared.personal_roots()
    found = []
    for path, st in walk_files(shared, roots, skip_dirs=("node_modules",)):
        root = next(r for r in roots if path.startswith(r + os.sep))
        kind = kind_of(path, root)
        if not kind or shared.deny.check(path) or shared.git.enclosing_repo(path):
            continue
        folder = os.path.dirname(path)
        group = "unsorted" if folder in roots else names.slugify(os.path.basename(folder))
        target = os.path.join(nas["targets"][kind], group,
                              names.media_filename(os.path.basename(path), kind))
        meta = {"mediaKind": kind, "group": group, "folder": folder, "target": target}
        found.append(plan.entry(
            "personal", "media-" + kind, "personal", st.st_blocks * 512,
            "Copy to the NAS, verify, then quarantine" if configured
            else "Set nas.mountPath in the config to offload this",
            path=path, action="offload" if configured else "report", meta=meta))
    if not configured:
        shared.notes["media"] = "no NAS configured; media is listed only"
    elif not os.path.isdir(nas["mountPath"]):
        shared.notes["media"] = "NAS not mounted at %s; apply will skip offloads" % nas["mountPath"]
    return found
