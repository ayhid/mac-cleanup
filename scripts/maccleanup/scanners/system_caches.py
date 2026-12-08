"""~/Library/Caches and ~/Library/Logs, when Mole is not covering them."""

from .common import Skip, children, holds_state

# Caches known to be pure download or build caches.
KNOWN_CACHES = (
    "homebrew", "yarn", "pip", "go-build", "ms-playwright", "cocoapods",
    "typescript", "node-gyp", "electron", "org.swift.swiftpm",
)


def scan(shared):
    if shared.mole_used:
        raise Skip("covered by Mole's dry run")
    found = []
    stale = shared.days("staleDays")
    for item in children(shared.ctx.path("Library", "Caches")):
        # Apple's own caches are managed by macOS.
        if item.name.startswith("com.apple.") or item.name == "CloudKit":
            continue
        known = item.name.lower() in KNOWN_CACHES
        tier = "safe" if known else "review"
        reason = "Known regenerable cache" if known else "App cache; the app rebuilds it"
        if holds_state(item.path):
            tier, reason = "personal", "Cache that also holds IDE local history"
        if not shared.git.check(item.path, strict=tier != "safe"):
            shared.add(found, "system", "app-cache", tier, item.path, reason, min_size=10**7)
    for item in children(shared.ctx.path("Library", "Logs")):
        size_floor = 10**7
        shared.add(found, "system", "logs", "review", item.path,
                   "Logs (kept if smaller than 10 MB; stale after %d days)" % stale,
                   min_size=size_floor)
    return found
