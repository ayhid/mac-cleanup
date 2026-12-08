"""Xcode build data, archives, simulators and runtimes."""

import json
import os

from .. import plan
from .common import Skip, children


def _simctl_json(shared, args):
    code, out, _ = shared.ctx.runner.run(["xcrun", "simctl"] + args, timeout=120)
    if code != 0:
        return None
    try:
        return json.loads(out)
    except ValueError:
        return None


def _folders(shared, found):
    developer = shared.ctx.path("Library", "Developer")
    xcode = os.path.join(developer, "Xcode")
    for item in children(os.path.join(xcode, "DerivedData")):
        shared.add(found, "dev", "derived-data", "safe", item.path, "Rebuilt by Xcode")
    for item in children(os.path.join(developer, "CoreSimulator", "Caches")):
        shared.add(found, "dev", "simulator-cache", "safe", item.path, "Simulator cache")
    for item in children(os.path.join(xcode, "Archives")):
        shared.add(found, "dev", "xcode-archive", "personal", item.path,
                   "Archived builds and debug symbols; cannot be rebuilt identically")
    for item in children(os.path.join(xcode, "iOS DeviceSupport")):
        shared.add(found, "dev", "device-support", "review", item.path,
                   "Re-downloaded when that device is connected again")


def _simulators(shared, found):
    devices = _simctl_json(shared, ["list", "devices", "--json"])
    if devices is None:
        return False
    unavailable = [d for group in devices.get("devices", {}).values() for d in group
                   if not d.get("isAvailable", True)]
    if unavailable:
        found.append(plan.entry(
            "dev", "unavailable-simulators", "review",
            sum(d.get("dataPathSize", 0) for d in unavailable),
            "%d simulators whose runtime is gone" % len(unavailable),
            command={"name": "simctl-delete-unavailable", "args": []}))
    runtimes = _simctl_json(shared, ["runtime", "list", "-j"]) or {}
    newest = {}
    for info in runtimes.values():
        platform = info.get("platformIdentifier")
        newest[platform] = max(newest.get(platform, ()), _version(info))
    for identifier, info in sorted(runtimes.items()):
        if not info.get("deletable") or _version(info) >= newest[info.get("platformIdentifier")]:
            continue
        found.append(plan.entry(
            "dev", "simulator-runtime", "review", info.get("sizeBytes", 0),
            "Runtime %s is not the newest for its platform" % info.get("version", "?"),
            command={"name": "simctl-runtime-delete", "args": [identifier]},
            meta={"architectures": info.get("supportedArchitectures"),
                  "lastUsed": info.get("lastUsedAt"), "hostArch": shared.ctx.arch}))
    return True


def _version(info):
    return tuple(int(p) for p in str(info.get("version", "0")).split(".") if p.isdigit())


def scan(shared):
    found = []
    _folders(shared, found)
    if not _simulators(shared, found):
        if not found:
            raise Skip("Xcode and its simulators are not available")
        shared.notes["xcode"] = "simctl not available; folders only"
    return found
