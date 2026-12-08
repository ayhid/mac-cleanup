"""Data left by apps that are gone, matched on bundle id. Also lists unused apps."""

import calendar
import os
import plistlib
import re
import time

from .. import plan, sizes
from . import health
from .common import DAY, Skip, children

APP_DIRS = ("/Applications", "/System/Applications")
# folder under ~/Library -> (tier, name suffix to strip)
LOCATIONS = (
    ("Application Support", "personal", ""),
    ("Containers", "personal", ""),
    ("Preferences", "review", ".plist"),
    ("Saved Application State", "review", ".savedState"),
)
_BUNDLE_ID = re.compile(r"^[A-Za-z][A-Za-z0-9-]*(\.[A-Za-z0-9_-]+){2,}$")


# Bundle-style names written by libraries, command-line tools or macOS itself.
NOT_APPS = ("com.apple.", "group.com.apple.", "org.cups.", "com.firebase.", "com.google.firebase",
            "com.breakpad.", "com.crashlytics", "io.sentry", "com.oracle.java", "com.turborepo.")


def _apps_in(folder, depth=2):
    for item in children(folder):
        if item.name.endswith(".app"):
            yield item.path
        elif depth > 1 and item.is_dir():
            yield from _apps_in(item.path, depth - 1)


def installed_apps(shared):
    ctx = shared.ctx
    paths = set()
    for folder in [ctx.sys_path(d) for d in APP_DIRS] + [ctx.path("Applications")]:
        paths.update(_apps_in(folder))
    # Spotlight also knows apps kept outside the usual folders.
    code, out, _ = ctx.runner.run(
        ["mdfind", "kMDItemContentType == 'com.apple.application-bundle'"], timeout=60)
    if code == 0:
        paths.update(p for p in out.splitlines() if p.endswith(".app"))
    return sorted(paths)


def _bundle_ids(apps):
    """Ids of every app and of the helpers and extensions nested inside it."""
    ids = set()
    for app in apps:
        contents = os.path.join(app, "Contents")
        plists = [os.path.join(contents, "Info.plist")]
        for sub in ("PlugIns", "XPCServices", "Library/LoginItems", "Helpers"):
            for item in children(os.path.join(contents, sub)):
                plists.append(os.path.join(item.path, "Contents", "Info.plist"))
        for path in plists:
            try:
                with open(path, "rb") as handle:
                    value = plistlib.load(handle).get("CFBundleIdentifier")
            except Exception:  # malformed plists raise many exception types
                continue
            if value:
                ids.add(str(value).lower())
    return ids


def is_installed(candidate, ids):
    """Conservative: any app from the same vendor prefix keeps the data."""
    candidate = candidate.lower()
    if candidate.startswith("group."):
        candidate = candidate[len("group."):]
    vendor = ".".join(candidate.split(".")[:2])
    return any(i == candidate or i.startswith(vendor + ".") for i in ids)


def _unused_apps(shared, apps, found):
    ctx = shared.ctx
    mine = (ctx.sys_path("/Applications"), ctx.path("Applications"))
    cutoff = shared.now - shared.days("unusedAppDays") * DAY
    for app in apps:
        if not app.startswith(tuple(m + os.sep for m in mine)):
            continue
        code, out, _ = ctx.runner.run(
            ["mdls", "-raw", "-name", "kMDItemLastUsedDate", app], timeout=15)
        try:
            used = calendar.timegm(time.strptime(out.strip()[:19], "%Y-%m-%d %H:%M:%S"))
        except ValueError:
            continue
        if code == 0 and used < cutoff:
            found.append(plan.entry(
                "system", "unused-app", "report", sizes.tree_stats(app)[0],
                "Not opened for %d days" % shared.age_days(used), path=app))


def scan(shared):
    apps = installed_apps(shared)
    ids = _bundle_ids(apps)
    background = {str(i["label"]).lower() for i in health.launch_items(shared.ctx)}
    if not ids:
        raise Skip("could not list installed apps, so nothing can be called a leftover")
    found = []
    for folder, tier, suffix in LOCATIONS:
        for item in children(shared.ctx.path("Library", folder)):
            name = item.name
            if suffix:
                if not name.endswith(suffix):
                    continue
                name = name[:-len(suffix)]
            if (not _BUNDLE_ID.match(name) or name.lower().startswith(NOT_APPS)
                    or is_installed(name, ids | background) or shared.deny.check(item.path)):
                continue
            size, newest, _ = sizes.tree_stats(item.path)
            if shared.now - newest < shared.days("staleDays") * DAY:
                continue
            shared.add(found, "system", "app-leftover", tier, item.path,
                       "No installed app has bundle id %s" % name, size=size,
                       min_size=10**6 if tier == "personal" else 1, meta={"bundleId": name})
    _unused_apps(shared, apps, found)
    return found
