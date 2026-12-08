"""Build artifacts in projects nobody has touched for a while."""

import os
import time

from .. import plan, sizes
from .common import DAY, Skip, children

MAX_DEPTH = 5
# artifact folder -> a sibling file that proves what it is (None: checked below)
ARTIFACTS = {
    "node_modules": "package.json", "target": "Cargo.toml", ".next": "package.json",
    "dist": "package.json", ".turbo": None, ".venv": None, "venv": None,
}
MARKERS = ("package.json", "Cargo.toml", "pyproject.toml", "requirements.txt", "setup.py")


def _is_artifact(scan, project, name):
    path = os.path.join(project, name)
    if name in (".venv", "venv"):
        return os.path.isfile(os.path.join(path, "pyvenv.cfg"))
    marker = ARTIFACTS[name]
    if marker and not os.path.isfile(os.path.join(project, marker)):
        return False
    if name == "dist" and scan.git.enclosing_repo(project):
        # A dist/ that git does not ignore may be hand-written or committed.
        return scan.git.run(project, "check-ignore", "-q", "dist")[0] == 0
    return True


def _newest_source(path):
    newest = 0
    for current, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if d not in ARTIFACTS and d != ".git"]
        for name in files:
            if name == ".DS_Store":
                continue
            try:
                newest = max(newest, os.lstat(os.path.join(current, name)).st_mtime)
            except OSError:
                pass
    return newest


def _last_commit(scan, project):
    if not scan.git.enclosing_repo(project):
        return 0
    code, out, _ = scan.git.run(project, "log", "-1", "--format=%ct")
    return int(out.strip()) if code == 0 and out.strip().isdigit() else 0


def find_projects(scan, root):
    stack = [(root, 0)]
    while stack:
        current, depth = stack.pop()
        entries = children(current)
        names = {e.name for e in entries}
        if names.intersection(MARKERS):
            yield current
        if depth >= MAX_DEPTH:
            continue
        for item in entries:
            if (item.is_dir() and item.name not in ARTIFACTS and not item.name.startswith(".")
                    and not scan.deny.is_secret(item.path)):
                stack.append((item.path, depth + 1))


def scan(shared):
    roots = shared.project_roots()
    if not roots:
        raise Skip("no project folders found; set projectRoots in the config")
    found = []
    for root in roots:
        for project in sorted(find_projects(shared, root)):
            artifacts = [n for n in ARTIFACTS
                         if os.path.isdir(os.path.join(project, n))
                         and not os.path.islink(os.path.join(project, n))
                         and _is_artifact(shared, project, n)]
            if not artifacts:
                continue
            commit = _last_commit(shared, project)
            touched = max(_newest_source(project), commit)
            if shared.now - touched < shared.days("staleDays") * DAY:
                continue
            for name in artifacts:
                _add(shared, found, project, name, touched, commit)
    return found


def _add(shared, found, project, name, touched, commit):
    path = os.path.join(project, name)
    if shared.deny.check(path):
        return
    size = sizes.tree_stats(path)[0]
    if not size:
        return
    meta = {
        "project": os.path.basename(project),
        "projectPath": project,
        "lastCommit": time.strftime("%Y-%m-%d", time.localtime(commit)) if commit else None,
    }
    blocked = shared.git.check(path, deep=False)
    kind = name.lstrip(".")
    if blocked:
        found.append(plan.entry("dev", kind, "report", size, "Protected: " + blocked,
                                path=path, meta=meta))
    else:
        reason = "Project unchanged for %d days" % shared.age_days(touched)
        found.append(plan.entry("dev", kind, "review", size, reason, path=path, meta=meta))
