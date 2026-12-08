"""Architecture-specific leftovers. Everything here is report only."""

import os

from .. import plan, sizes
from .common import children

# Folders Homebrew or macOS itself creates under /usr/local.
STANDARD = {
    "bin", "sbin", "etc", "include", "lib", "libexec", "opt", "share", "var",
    "cellar", "caskroom", "frameworks", "homebrew", "man",
}


def _report(found, kind, path, reason, size=0):
    found.append(plan.entry("system", kind, "report", size, reason, path=path))


def usr_local_leftovers(shared, found):
    """Broken links and unexpected folders. Nothing here is ever auto-cleaned."""
    local = shared.ctx.sys_path("/usr/local")
    for folder in ("bin", "sbin"):
        try:
            names = sorted(os.listdir(os.path.join(local, folder)))
        except OSError:
            continue
        for name in names:
            path = os.path.join(local, folder, name)
            if os.path.islink(path) and not os.path.exists(path):
                _report(found, "usr-local-broken-link", path,
                        "Link to a missing target: %s" % os.readlink(path))
    for item in children(local):
        if item.is_dir() and item.name.lower() not in STANDARD:
            _report(found, "usr-local-folder", item.path,
                    "Not a standard Homebrew folder; check which tool made it",
                    sizes.tree_stats(item.path)[0])


def scan(shared):
    ctx, found = shared.ctx, []
    if ctx.arch == "x86_64":
        usr_local_leftovers(shared, found)
    elif ctx.arch == "arm64":
        rosetta = ctx.sys_path("/var/db/oah")
        if os.path.isdir(rosetta):
            _report(found, "rosetta-cache", rosetta,
                    "Rosetta translation cache, managed and protected by macOS",
                    sizes.tree_stats(rosetta)[0])
        cellar = ctx.sys_path("/usr/local/Cellar")
        if os.path.isdir(cellar) and ctx.brew_prefix != "/usr/local":
            _report(found, "intel-homebrew", cellar,
                    "Intel Homebrew install, probably from before a migration",
                    sizes.tree_stats(cellar)[0])
    return found
