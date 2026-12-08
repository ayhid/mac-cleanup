"""Package manager download caches. All of them are refilled on demand."""

import os

# kind -> (tool command that prints the cache path, known locations under home)
CACHES = (
    ("npm-cache", ["npm", "config", "get", "cache"], (".npm/_cacache",)),
    ("yarn-cache", ["yarn", "cache", "dir"], ("Library/Caches/Yarn", ".yarn/berry/cache")),
    ("pnpm-store", ["pnpm", "store", "path"],
     ("Library/pnpm/store", ".pnpm-store", ".local/share/pnpm/store")),
    ("bun-cache", None, (".bun/install/cache",)),
    ("pip-cache", None, ("Library/Caches/pip",)),
    ("cargo-cache", None, (".cargo/registry/cache",)),
)


def _tool_path(shared, kind, command):
    if not command or not shared.ctx.runner.which(command[0]):
        return None
    code, out, _ = shared.ctx.runner.run(command, timeout=30, cwd=shared.ctx.home)
    if code != 0 or not out.strip():
        return None
    path = out.strip().splitlines()[-1]
    if kind == "npm-cache":
        path = os.path.join(path, "_cacache")
    # Only trust an answer inside home that names a cache or store.
    inside = path.startswith(shared.ctx.home + os.sep)
    lowered = path.lower()
    return path if inside and ("cache" in lowered or "store" in lowered) else None


def scan(shared):
    found = []
    for kind, command, known in CACHES:
        paths = [shared.ctx.path(p) for p in known]
        reported = _tool_path(shared, kind, command)
        if reported:
            paths.insert(0, reported)
        for path in paths:
            if os.path.isdir(path):
                shared.add(found, "dev", kind, "safe", path, "Download cache, refilled on demand")
    return found
