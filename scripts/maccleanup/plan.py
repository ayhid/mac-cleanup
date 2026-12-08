"""Plan entries, de-duplication, storage and summaries."""

import json
import os
import re
import stat
import time

from . import actionlog, sizes

SCHEMA_VERSION = 1
CATEGORIES = ("dev", "system", "personal", "health")
TIERS = ("safe", "review", "personal", "report")
_PLAN_ID = re.compile(r"^\d{8}-\d{6}(-\d+)?$")


class PlanError(Exception):
    pass


def clean_text(value, limit=800):
    """One printable line: descriptions carry names taken from the disk."""
    text = "".join(c if c.isprintable() else " " for c in str(value))
    return text if len(text) <= limit else text[:limit] + "..."


def entry(category, kind, tier, size, reason, path=None, action=None, command=None,
          reversible=None, meta=None):
    reason = clean_text(reason)
    if action is None:
        action = "report" if tier == "report" else ("command" if command else "quarantine")
    if action == "report":
        tier = "report"
    if reversible is None:
        reversible = action in ("quarantine", "offload")
    fingerprint = None
    if path and action in ("quarantine", "offload"):
        try:
            st = os.lstat(path)
            fingerprint = {"dev": st.st_dev, "inode": st.st_ino, "mtime": st.st_mtime,
                           "size": st.st_size}
            # A folder's own mtime misses edits further down.
            if stat.S_ISDIR(st.st_mode) and tier != "safe":
                _, newest, files = sizes.last_stats(path)
                fingerprint.update(newest=newest, files=files)
        except OSError:
            pass
    return {
        "id": None, "category": category, "kind": kind, "tier": tier, "action": action,
        "path": path, "command": command, "sizeBytes": int(size or 0),
        "reversible": reversible, "reason": reason, "meta": meta or {},
        "fingerprint": fingerprint,
    }


def _ancestors(path):
    while True:
        parent = os.path.dirname(path)
        if parent == path:
            return
        yield parent
        path = parent


def dedupe(entries):
    """Drop entries that overlap an earlier one, so nothing is counted twice.

    Order matters: more specific scanners run first. A duplicate's keeper is
    reserved so no other entry can offer to move it.
    """
    claimed, below, kept = set(), set(), []
    for item in entries:
        path = item["path"]
        if path and item["action"] != "report":
            folded = path.casefold()
            kept_copy = (item["meta"].get("keeper") or "").casefold()
            if kept_copy and (kept_copy in claimed or any(a in claimed for a in _ancestors(kept_copy))):
                continue
            if folded in claimed or folded in below or any(a in claimed for a in _ancestors(folded)):
                continue
            reserved = [folded]
            keeper = item["meta"].get("keeper")
            if keeper:
                reserved.append(keeper.casefold())
            for value in reserved:
                claimed.add(value)
                below.update(_ancestors(value))
        kept.append(item)
    return kept


def totals(entries):
    table = {}
    for item in entries:
        key = (item["category"], item["tier"])
        row = table.setdefault(key, {"category": key[0], "tier": key[1], "count": 0, "sizeBytes": 0})
        row["count"] += 1
        row["sizeBytes"] += item["sizeBytes"]
    return [table[k] for k in sorted(table, key=lambda k: (CATEGORIES.index(k[0]), TIERS.index(k[1])))]


def summarize(entries):
    """Group by category, tier, kind and Mole section, with the three largest of each."""
    groups = {}
    for item in sorted(entries, key=lambda e: -e["sizeBytes"]):
        key = (item["category"], item["tier"], item["kind"], item["meta"].get("section") or "")
        group = groups.setdefault(key, {
            "category": key[0], "tier": key[1], "kind": key[2], "section": key[3] or None,
            "count": 0, "sizeBytes": 0, "reversible": item["reversible"], "largest": []})
        group["count"] += 1
        group["sizeBytes"] += item["sizeBytes"]
        if len(group["largest"]) < 3:
            group["largest"].append({"id": item["id"], "sizeBytes": item["sizeBytes"],
                                     "path": item["path"], "reason": item["reason"]})
    return sorted(groups.values(), key=lambda g: -g["sizeBytes"])


def build(ctx, entries, scanners):
    order = {c: i for i, c in enumerate(CATEGORIES)}
    kept = dedupe(entries)
    kept.sort(key=lambda e: (order[e["category"]], TIERS.index(e["tier"]), e["kind"],
                             -e["sizeBytes"], e["path"] or ""))
    for number, item in enumerate(kept, 1):
        item["id"] = "e-%04d" % number
    return {
        "schemaVersion": SCHEMA_VERSION, "planId": None, "createdAt": actionlog.now_iso(),
        "env": ctx.describe(), "scanners": scanners, "entries": kept, "totals": totals(kept),
    }


def plans_dir(ctx):
    return os.path.join(ctx.state_dir, "plans")


def save(ctx, plan):
    os.makedirs(plans_dir(ctx), mode=0o700, exist_ok=True)
    base = time.strftime("%Y%m%d-%H%M%S")
    number = 1
    while True:
        plan_id = base if number == 1 else "%s-%d" % (base, number)
        path = os.path.join(plans_dir(ctx), plan_id + ".json")
        plan["planId"] = plan_id
        # Written aside and linked into place, so a failure leaves no half plan.
        partial = path + ".%d.tmp" % os.getpid()
        try:
            fd = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as handle:
                json.dump(plan, handle, indent=2)
            os.link(partial, path)  # fails if the name is taken
        except FileExistsError:
            number += 1
            continue
        finally:
            if os.path.lexists(partial):
                os.unlink(partial)
        return path


def load(ctx, plan_id):
    if plan_id == "latest":
        try:
            names = [n[:-5] for n in os.listdir(plans_dir(ctx)) if n.endswith(".json")]
        except FileNotFoundError:
            names = []
        names = [n for n in names if _PLAN_ID.match(n)]
        if not names:
            raise PlanError("no plan yet; run a scan first")
        plan_id = max(names, key=lambda n: [int(p) for p in n.split("-")])
    if not _PLAN_ID.match(plan_id):
        raise PlanError("invalid plan id: %s" % plan_id)
    path = os.path.join(plans_dir(ctx), plan_id + ".json")
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as handle:
            plan = json.load(handle)
    except (OSError, ValueError) as err:
        raise PlanError("cannot read plan %s: %s" % (plan_id, err))
    if plan.get("schemaVersion") != SCHEMA_VERSION:
        raise PlanError("unsupported plan version")
    return plan
