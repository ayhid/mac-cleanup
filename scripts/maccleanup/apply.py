"""Run approved plan entries, rechecking every safety rule at the time of use."""

import os
import stat

from . import actionlog, commands, offload, quarantine, sizes
from . import denylist as denylist_mod

# Caches change constantly; for them only identity (not mtime) must match.
_VOLATILE_TIERS = ("safe",)


def _within(path, parent):
    path, parent = (os.path.realpath(p).casefold() for p in (path, parent))
    return path == parent or path.startswith(parent + os.sep)


class ApplyError(Exception):
    pass


def select(plan, entry_ids=(), groups=()):
    """Resolve approvals. Personal entries can only be approved one by one."""
    by_id = {e["id"]: e for e in plan["entries"]}
    unknown = [i for i in entry_ids if i not in by_id]
    if unknown:
        raise ApplyError("unknown entry ids: %s" % ", ".join(unknown))
    chosen = set(entry_ids)
    for group in groups:
        category, _, tier = group.partition(":")
        if tier not in ("safe", "review"):
            raise ApplyError("group approval is only for category:safe or category:review, "
                             "got %r; approve personal entries with --entry" % group)
        chosen.update(e["id"] for e in plan["entries"]
                      if e["category"] == category and e["tier"] == tier)
    if not chosen:
        raise ApplyError("nothing approved; use --entry or --group")
    return [by_id[i] for i in sorted(chosen)]


def open_paths(ctx):
    """Files currently open by this user's processes."""
    code, out, _ = ctx.runner.run(["lsof", "-w", "-Fn", "-u", str(os.getuid())], timeout=120)
    if code not in (0, 1):
        return None
    return [line[1:] for line in out.splitlines() if line.startswith("n/")]


class _Applier:
    def __init__(self, ctx, cfg, plan, mounted):
        self.ctx, self.cfg, self.plan, self.mounted = ctx, cfg, plan, mounted
        self.deny = denylist_mod.Denylist(ctx, cfg["extraDenylist"])
        self.git = denylist_mod.GitGuard(ctx)
        self.batch = quarantine.Batch(ctx, plan["planId"])
        self._open = False

    def in_use(self, path):
        if self._open is False:
            self._open = open_paths(self.ctx)
        if self._open is None:
            return "cannot tell whether it is open (lsof failed)"
        prefix = path + os.sep
        if any(p == path or p.startswith(prefix) for p in self._open):
            return "is open in a running program; quit it and rescan"
        return None

    def refusal(self, entry, approved_paths):
        """Why this path entry must not be acted on now, or None."""
        path = entry.get("path")
        # "link/../x" reads as one place and opens another.
        if not path or not os.path.isabs(path) or path != os.path.normpath(path):
            return "path is not in plain form"
        reason = self.deny.check(path)
        if reason:
            return reason
        # From here on, judge where the file really is.
        path = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
        reason = self.deny.check(path)
        if reason:
            return reason
        try:
            st = os.lstat(path)
        except OSError:
            return "no longer exists"
        if stat.S_ISLNK(st.st_mode):
            return "is a symlink"
        expected = entry.get("fingerprint")
        if not expected:
            return "has no fingerprint in the plan"
        if (st.st_dev, st.st_ino) != (expected["dev"], expected["inode"]):
            return "was replaced since the scan"
        if entry["tier"] not in _VOLATILE_TIERS and st.st_mtime != expected["mtime"]:
            return "changed since the scan"
        if stat.S_ISDIR(st.st_mode):
            personal = entry["category"] == "personal" or entry["kind"] == "app-leftover"
            reason = self.deny.check_contents(path, credentials=personal)
            if reason:
                return reason
            if "files" in expected:
                _, newest, count = sizes.tree_stats(path)
                if (newest, count) != (expected["newest"], expected["files"]):
                    return "changed since the scan"
        return (self.git.check(path, strict=entry["tier"] != "safe") or self.in_use(path)
                or self._keeper_problem(entry, approved_paths)
                or self._holds_last_copy(path))

    def _holds_last_copy(self, path):
        """Refuse a folder holding the kept copy of a duplicate already removed."""
        for other in self.plan["entries"]:
            keeper = other["meta"].get("keeper")
            if keeper and _within(keeper, path) and not os.path.lexists(other["path"]):
                return "holds the only remaining copy of %s" % other["path"]
        return None

    def _keeper_problem(self, entry, approved_paths):
        keeper = entry["meta"].get("keeper")
        if not keeper:
            return None
        if any(_within(keeper, approved) for approved in approved_paths):
            return "the copy to keep is also approved for removal"
        try:
            same = os.path.isfile(keeper) and not os.path.samefile(keeper, entry["path"]) \
                and sizes.sha256(keeper) == sizes.sha256(entry["path"])
        except OSError:
            same = False
        return None if same else "the copy to keep is gone or no longer identical"

    def command(self, entry, dry_run):
        argv = commands.argv_for(entry["command"])
        if argv[0] == "docker":
            # The context or DOCKER_HOST may have changed to another daemon.
            scanned = entry["meta"].get("daemonId")
            if not scanned or commands.docker_daemon(self.ctx) != scanned:
                return {"status": "skipped",
                        "reason": "Docker now points at a different daemon; rescan"}
        if dry_run:
            return {"status": "would-run", "command": argv}
        code, out, err = self.ctx.runner.run(argv, timeout=1800)
        actionlog.append(self.ctx, "command", None, entry["sizeBytes"], self.plan["planId"],
                         command=argv, exitCode=code)
        if code != 0:
            return {"status": "failed", "reason": err.strip()[:300], "command": argv}
        return {"status": "done", "command": argv, "output": out.strip()[-500:]}

    def path_entry(self, entry, approved_paths, dry_run):
        reason = self.refusal(entry, approved_paths)
        if reason:
            return {"status": "skipped", "reason": reason}
        if dry_run:
            return {"status": "would-" + entry["action"]}
        extra = {}
        if entry["action"] == "offload":
            extra["target"] = offload.copy_verified(
                self.ctx, self.cfg, entry, self.plan["planId"], mounted=self.mounted)
        warning = self.batch.move(entry["id"], entry["path"], entry["sizeBytes"])
        if warning:
            extra["warning"] = warning
        return dict(status="quarantined", batch=self.batch.id, **extra)


def apply(ctx, cfg, plan, entry_ids=(), groups=(), confirm_irreversible=False, dry_run=False,
          mounted=offload.is_mounted):
    chosen = select(plan, entry_ids, groups)
    applier = _Applier(ctx, cfg, plan, mounted)
    approved_paths = {e["path"] for e in chosen if e.get("path")}
    results = []
    for entry in chosen:
        base = {"id": entry["id"], "kind": entry["kind"], "path": entry.get("path"),
                "sizeBytes": entry["sizeBytes"]}
        try:
            if entry["action"] == "report":
                outcome = {"status": "skipped", "reason": "report only; never applied"}
            elif (entry["action"] == "command" and entry["id"] not in entry_ids
                  and (entry.get("command") or {}).get("name") in commands.ONE_BY_ONE):
                outcome = {"status": "skipped", "reason": "approve this one with --entry"}
            elif ((entry["action"] == "command" or not entry["reversible"])
                  and not confirm_irreversible):
                outcome = {"status": "needs-confirmation",
                           "reason": "cannot be undone; pass --confirm-irreversible"}
            elif entry["action"] == "command":
                outcome = applier.command(entry, dry_run)
            elif entry["action"] in ("quarantine", "offload"):
                outcome = applier.path_entry(entry, approved_paths, dry_run)
            else:
                outcome = {"status": "skipped", "reason": "unknown action"}
        except (OSError, ValueError, quarantine.QuarantineError, offload.OffloadError) as err:
            outcome = {"status": "skipped", "reason": str(err)}
        if outcome["status"] in ("skipped", "failed") and not dry_run:
            try:
                actionlog.append(ctx, outcome["status"], entry.get("path"), entry["sizeBytes"],
                                 plan["planId"], reason=outcome.get("reason"))
            except OSError as err:  # a full disk must not abort the remaining results
                outcome["warning"] = "not logged: %s" % err
        results.append(dict(base, **outcome))
    return {"planId": plan["planId"], "batchId": applier.batch.id, "dryRun": dry_run,
            "results": results}
