"""Homebrew cache and old versions, as reported by `brew cleanup -n`."""

import os
import re

from .. import plan
from .common import Skip, parse_size

_LINE = re.compile(r"^Would remove(?: \([^)]*\))?: (.+?)(?: \((?:[\d,]+ files, )?([\d.]+\s*[KMGT]?B)\))?$")


def parse_dry_run(output):
    items = []
    for line in output.splitlines():
        match = _LINE.match(line.strip())
        if match:
            items.append((match.group(1), parse_size(match.group(2))))
    return items


def scan(shared):
    ctx = shared.ctx
    if not ctx.runner.which("brew"):
        raise Skip("Homebrew is not installed")
    found = []
    code, cache, _ = ctx.runner.run(["brew", "--cache"])
    cache = cache.strip() if code == 0 else ""
    code, out, err = ctx.runner.run(["brew", "cleanup", "-n"], timeout=300)
    if code != 0:
        raise Skip("brew cleanup -n failed: %s" % err.strip()[:200])
    # Cache files are covered by the cache entry below; only list the rest here.
    old = [(p, s) for p, s in parse_dry_run(out) if not (cache and p.startswith(cache + os.sep))]
    if old:
        found.append(plan.entry(
            "dev", "brew-old-versions", "safe", sum(s for _, s in old),
            "Old versions and stale links that `brew cleanup` would remove",
            command={"name": "brew-cleanup", "args": []},
            meta={"paths": [p for p, _ in old][:200]}))
    if cache and os.path.isdir(cache):
        shared.add(found, "dev", "brew-cache", "safe", cache, "Downloaded bottles and casks")
    return found
