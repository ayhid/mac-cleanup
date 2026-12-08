"""Quarantine batches: move in, list, restore, and purge after the retention period."""

import json
import os
import re
import shutil
import stat
import time

from . import actionlog, denylist, sizes

_BATCH_ID = re.compile(r"^\d{8}-\d{6}(-\d+)?$")


class QuarantineError(Exception):
    pass


def root(ctx):
    return os.path.join(ctx.state_dir, "quarantine")


def _write_manifest(batch_dir, manifest):
    temp = os.path.join(batch_dir, "manifest.json.tmp")
    with open(temp, "w", encoding="utf-8", errors="surrogateescape") as handle:
        json.dump(manifest, handle, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, os.path.join(batch_dir, "manifest.json"))


def _read_manifest(ctx, batch_id):
    if not _BATCH_ID.match(batch_id):
        raise QuarantineError("invalid batch id: %s" % batch_id)
    path = os.path.join(root(ctx), batch_id, "manifest.json")
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as handle:
            return json.load(handle)
    except (OSError, ValueError) as err:
        raise QuarantineError("cannot read batch %s: %s" % (batch_id, err))


class Batch:
    """One apply run. The folder is created on the first move."""

    def __init__(self, ctx, plan_id):
        self.ctx, self.plan_id = ctx, plan_id
        self.id = self.dir = None
        self.manifest = None

    def _open(self):
        os.makedirs(root(self.ctx), mode=0o700, exist_ok=True)
        base = time.strftime("%Y%m%d-%H%M%S")
        number = 1
        while True:
            self.id = base if number == 1 else "%s-%d" % (base, number)
            self.dir = os.path.join(root(self.ctx), self.id)
            try:
                os.mkdir(self.dir, 0o700)
                break
            except FileExistsError:
                number += 1
        self.manifest = {"batchId": self.id, "planId": self.plan_id,
                         "createdAt": time.time(), "items": []}

    def move(self, entry_id, path, size):
        """Rename into the batch; return a warning or None. Recorded before and after."""
        if self.manifest is None:
            self._open()
        if os.lstat(path).st_dev != os.stat(self.dir).st_dev:
            raise QuarantineError("is on another volume; it cannot be moved without copying")
        slot = os.path.join(self.dir, "%04d" % (len(self.manifest["items"]) + 1))
        os.mkdir(slot, 0o700)
        item = {"entryId": entry_id, "original": path, "sizeBytes": size, "state": "pending",
                "stored": os.path.join(slot, os.path.basename(path))}
        self.manifest["items"].append(item)
        _write_manifest(self.dir, self.manifest)
        try:
            os.rename(path, item["stored"])
        except OSError as err:
            item["state"] = "failed"
            _write_manifest(self.dir, self.manifest)
            raise QuarantineError("could not be moved: %s" % err.strerror)
        item["state"] = "quarantined"
        try:
            _write_manifest(self.dir, self.manifest)
            actionlog.append(self.ctx, "quarantine", path, size, self.plan_id, batchId=self.id)
        except OSError as err:
            # The file has moved. Restore still finds it through the pending entry.
            return "moved, but the record could not be written: %s" % err
        return None


def _held(item):
    # A crash between rename and manifest update leaves "pending" with the file stored.
    return item["state"] in ("quarantined", "pending") and os.path.lexists(item["stored"])


def listing(ctx, retention_days, now=None):
    now = now or time.time()
    try:
        names = sorted(n for n in os.listdir(root(ctx)) if _BATCH_ID.match(n))
    except FileNotFoundError:
        return []
    batches = []
    for name in names:
        try:
            manifest = _read_manifest(ctx, name)
        except QuarantineError as err:
            batches.append({"batchId": name, "error": str(err)})
            continue
        held = [i for i in manifest["items"] if _held(i)]
        if not held:
            continue
        purge_at = manifest["createdAt"] + retention_days * 86400
        batches.append({
            "batchId": name, "planId": manifest["planId"],
            "ageDays": int((now - manifest["createdAt"]) // 86400),
            "purgeable": now >= purge_at,
            "purgeableOn": time.strftime("%Y-%m-%d", time.localtime(purge_at)),
            "sizeBytes": sum(i["sizeBytes"] for i in held),
            "items": [{"entryId": i["entryId"], "path": i["original"],
                       "sizeBytes": i["sizeBytes"]} for i in held],
        })
    return batches


def _restore_problem(deny, batch_dir, item):
    """A manifest is only a file: check both ends before moving anything."""
    stored, original = item["stored"], item["original"]
    inside = os.path.realpath(batch_dir) + os.sep
    if not os.path.realpath(os.path.dirname(stored)).startswith(inside):
        return "stored copy is outside the quarantine batch"
    if not os.path.isabs(original) or original != os.path.normpath(original):
        return "original path is not in plain form"
    parent = os.path.realpath(os.path.dirname(original))
    return deny.check(original) or deny.check(os.path.join(parent, os.path.basename(original)))


def restore(ctx, batch_id, entry_ids=None, extra_denylist=(), dry_run=False):
    manifest = _read_manifest(ctx, batch_id)
    batch_dir = os.path.join(root(ctx), batch_id)
    deny = denylist.Denylist(ctx, extra_denylist)
    results = []
    for item in manifest["items"]:
        if not _held(item) or (entry_ids and item["entryId"] not in entry_ids):
            continue
        original = item["original"]
        result = {"entryId": item["entryId"], "path": original}
        problem = _restore_problem(deny, batch_dir, item)
        if problem:
            result.update(status="skipped", reason=problem)
        elif os.path.lexists(original):
            result.update(status="skipped", reason="something now exists at the original path")
        elif dry_run:
            result["status"] = "would-restore"
        else:
            try:
                os.makedirs(os.path.dirname(original), exist_ok=True)
                os.rename(item["stored"], original)
                item["state"] = "restored"
                _write_manifest(batch_dir, manifest)
                actionlog.append(ctx, "restore", original, item["sizeBytes"], manifest["planId"],
                                 batchId=batch_id)
                result["status"] = "restored"
            except OSError as err:
                result.update(status="failed", reason=err.strerror)
        results.append(result)
    return results


def _delete(path):
    """Delete a tree without following symlinks, including read-only folders."""
    def retry(function, target, _):
        parent = os.path.dirname(target)
        os.chmod(parent, os.stat(parent).st_mode | stat.S_IWUSR)
        function(target)

    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path, onerror=retry)
    else:
        os.unlink(path)


def purge(ctx, retention_days, batch_id=None, dry_run=False, now=None):
    """Permanently delete batches older than the retention period."""
    results = []
    for batch in listing(ctx, retention_days, now):
        if batch_id and batch["batchId"] != batch_id:
            continue
        result = {"batchId": batch["batchId"], "sizeBytes": batch.get("sizeBytes", 0)}
        if "error" in batch:
            result.update(status="skipped", reason=batch["error"])
        elif not batch["purgeable"]:
            result.update(status="kept", reason="retention runs until %s" % batch["purgeableOn"])
        elif dry_run:
            result["status"] = "would-purge"
        else:
            batch_dir = os.path.join(root(ctx), batch["batchId"])
            if os.path.realpath(batch_dir) != batch_dir:
                result.update(status="skipped", reason="batch folder is a symlink")
            else:
                # Measured again: this is the space that really comes back.
                result["sizeBytes"] = sizes.tree_stats(batch_dir)[0]
                _delete(batch_dir)
                for item in batch["items"]:
                    actionlog.append(ctx, "purge", item["path"], item["sizeBytes"],
                                     batch["planId"], batchId=batch["batchId"])
                result["status"] = "purged"
        results.append(result)
    if batch_id and not results:
        raise QuarantineError("no such batch: %s" % batch_id)
    return results
