"""Disk overview, snapshots, background items and growth. Report only."""

import json
import os
import plistlib

from .. import actionlog, plan
from .. import config as config_mod
from .common import children

_CAPACITY_JXA = (
    "ObjC.import('Foundation');"
    "var u=$.NSURL.fileURLWithPath('/');"
    "function g(k){var r=Ref();u.getResourceValueForKeyError(r,k,null);return ObjC.unwrap(r[0]);}"
    "JSON.stringify({free:g($.NSURLVolumeAvailableCapacityKey),"
    "important:g($.NSURLVolumeAvailableCapacityForImportantUsageKey)})"
)


def disk(ctx):
    info = {}
    code, out, _ = ctx.runner.run(["diskutil", "info", "-plist", "/"], timeout=30)
    if code == 0:
        try:
            data = plistlib.loads(out.encode("utf-8"))
        except Exception:
            data = {}
        total = data.get("APFSContainerSize") or data.get("TotalSize")
        free = data.get("APFSContainerFree", data.get("FreeSpace"))
        if total and free is not None:
            info.update(containerBytes=total, freeBytes=free, usedBytes=total - free)
    code, out, _ = ctx.runner.run(["osascript", "-l", "JavaScript", "-e", _CAPACITY_JXA], timeout=30)
    if code == 0:
        try:
            values = json.loads(out)
            info["purgeableBytes"] = max(0, int(values["important"]) - int(values["free"]))
        except (ValueError, KeyError, TypeError):
            pass
    return info


def snapshots(ctx):
    code, out, _ = ctx.runner.run(["tmutil", "listlocalsnapshots", "/"], timeout=30)
    if code != 0:
        return None
    return [line.strip() for line in out.splitlines() if line.startswith("com.")]


def launch_items(ctx):
    items = []
    folders = (ctx.path("Library", "LaunchAgents"), ctx.sys_path("/Library/LaunchAgents"),
               ctx.sys_path("/Library/LaunchDaemons"))
    for folder in folders:
        for item in children(folder):
            if not item.name.endswith(".plist") or item.name.startswith("com.apple."):
                continue
            label, program = item.name[:-6], None
            try:
                with open(item.path, "rb") as handle:
                    data = plistlib.load(handle)
                label = data.get("Label", label)
                program = data.get("Program") or (data.get("ProgramArguments") or [None])[0]
            except Exception:
                pass
            # A plist can hold any type here, and any text.
            label = plan.clean_text(label, 200)
            program = program if isinstance(program, str) else None
            missing = bool(program) and os.path.isabs(program) and not os.path.exists(program)
            items.append({"label": label, "plist": item.path, "program": program,
                          "programMissing": missing})
    return items


def login_items(ctx):
    code, out, _ = ctx.runner.run(
        ["osascript", "-e", 'tell application "System Events" to get the name of every login item'],
        timeout=30)
    if code != 0:
        return None
    return [name.strip() for name in out.strip().split(",") if name.strip()]


def _used_bytes(record):
    """Accept our own records and the disk.used_gb shape used by health loggers."""
    disk_info = record.get("disk") or {}
    if "usedBytes" in disk_info:
        return disk_info["usedBytes"]
    if "used_gb" in disk_info:
        # df-based loggers report GiB under this name.
        if "size_gb" in disk_info and "free_gb" in disk_info:
            return int((disk_info["size_gb"] - disk_info["free_gb"]) * 2**30)
        return int(disk_info["used_gb"] * 2**30)
    return None


def history_path(ctx, cfg):
    configured = cfg.get("healthLogPath")
    if configured:
        return config_mod.expand(ctx, configured), False
    return os.path.join(ctx.state_dir, "health.jsonl"), True


def trend(path, current):
    """Growth in used bytes since the last record in the log."""
    last = None
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    record = json.loads(line)
                    if _used_bytes(record) is not None:
                        last = record
                except (ValueError, AttributeError, TypeError):
                    continue
    except OSError:
        return None
    if last is None or current is None:
        return None
    return {"since": last.get("ts"), "growthBytes": current - _used_bytes(last)}


def report(ctx, cfg, record=True):
    """Full health report. Appends to our own history only, never to a user's log."""
    info = disk(ctx)
    path, ours = history_path(ctx, cfg)
    data = {
        "ts": actionlog.now_iso(), "env": ctx.describe(), "disk": info,
        "snapshots": snapshots(ctx), "launchItems": launch_items(ctx),
        "loginItems": login_items(ctx), "trend": trend(path, info.get("usedBytes")),
    }
    if record and ours and info:
        os.makedirs(ctx.state_dir, mode=0o700, exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({"ts": data["ts"], "disk": info}) + "\n")
    return data


def scan(shared):
    ctx, found = shared.ctx, []
    local = snapshots(ctx) or []
    if local:
        found.append(plan.entry("health", "local-snapshots", "report", 0,
                                "%d local Time Machine snapshots; macOS thins them itself"
                                % len(local), meta={"snapshots": local}))
    for item in launch_items(ctx):
        note = "its program is missing" if item["programMissing"] else "review if still wanted"
        found.append(plan.entry("health", "launch-item", "report", 0,
                                "Background item %s: %s" % (item["label"], note),
                                path=item["plist"], meta=item))
    return found
