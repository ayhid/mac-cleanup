"""Scanner registry. Each scanner only reads; it returns plan entries."""

import time
from concurrent.futures import ThreadPoolExecutor

from .. import denylist as denylist_mod
from .common import Scan, Skip
from . import (
    app_leftovers, arch_extras, docker, downloads, duplicates, health, homebrew,
    large_files, media, mole, package_caches, projects, system_caches, xcode,
)

# Order matters for de-duplication: the most specific scanners come first.
SCANNERS = (
    ("projects", "dev", projects.scan),
    ("package_caches", "dev", package_caches.scan),
    ("xcode", "dev", xcode.scan),
    ("homebrew", "dev", homebrew.scan),
    ("docker", "dev", docker.scan),
    ("mole", "system", mole.scan),
    ("system_caches", "system", system_caches.scan),
    ("app_leftovers", "system", app_leftovers.scan),
    # Media first, so a book or manga is offered for offload, not just as an old download.
    ("media", "personal", media.scan),
    ("downloads", "personal", downloads.scan),
    ("duplicates", "personal", duplicates.scan),
    ("large_files", "personal", large_files.scan),
    ("arch_extras", "system", arch_extras.scan),
    ("health", "health", health.scan),
)

NAMES = tuple(name for name, _, _ in SCANNERS)


def run(ctx, cfg, category=None, only=None, now=None, progress=None):
    """Run the selected scanners. Return (entries, statuses)."""
    shared = Scan(
        ctx, cfg, denylist_mod.Denylist(ctx, cfg["extraDenylist"]),
        denylist_mod.GitGuard(ctx), now or time.time(),
    )
    selected = [(name, scanner) for name, cat, scanner in SCANNERS
                if (not category or cat == category) and (not only or name == only)]
    futures = {}

    def one(name, scanner):
        # system_caches only needs to run when Mole did not, so it waits for Mole.
        if name == "system_caches" and "mole" in futures:
            futures["mole"].result()
        started = time.time()
        try:
            found = scanner(shared)
            status = {"name": name, "status": "ok", "reason": shared.notes.get(name)}
        except Skip as skip:
            found = []
            status = {"name": name, "status": "skipped", "reason": str(skip)}
        except Exception as err:  # one broken scanner must not hide the others
            found = []
            status = {"name": name, "status": "error",
                      "reason": "%s: %s" % (type(err).__name__, err)}
        status["seconds"] = round(time.time() - started, 1)
        if progress:
            progress("%s %s in %ss" % (name, status["status"], status["seconds"]))
        return found, status

    # Most time is spent waiting on the disk and on other tools, so run them together.
    with ThreadPoolExecutor(max_workers=6) as pool:
        for name, scanner in selected:
            futures[name] = pool.submit(one, name, scanner)
        # Collected in registry order, so de-duplication stays deterministic.
        results = [futures[name].result() for name, _ in selected]
    entries = [item for found, _ in results for item in found]
    return entries, [status for _, status in results]
