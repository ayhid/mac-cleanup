import json
import os
import time
import unittest

from helpers import FixtureCase

from maccleanup import actionlog, apply, commands, plan, quarantine, sizes


class ApplyCase(FixtureCase):
    def setUp(self):
        super().setUp()
        self.runner.on("lsof", out="")

    def build(self, *entries):
        built = plan.build(self.ctx, list(entries), [])
        plan.save(self.ctx, built)
        return built

    def cache(self, name="Yarn", tier="safe"):
        self.make("Library/Caches/%s/blob" % name)
        return plan.entry("dev", "cache", tier, 8192, "r", path=self.path("Library", "Caches", name))

    def run_apply(self, built, **kwargs):
        kwargs.setdefault("entry_ids", [e["id"] for e in built["entries"]])
        return apply.apply(self.ctx, self.cfg, built, **kwargs)

    def statuses(self, result):
        return [r["status"] for r in result["results"]]

    def log(self):
        with open(actionlog.log_path(self.ctx), encoding="utf-8") as handle:
            return [json.loads(line) for line in handle]


class QuarantineTest(ApplyCase):
    def test_apply_moves_logs_restores(self):
        built = self.build(self.cache())
        original = built["entries"][0]["path"]
        result = self.run_apply(built)
        self.assertEqual(self.statuses(result), ["quarantined"])
        self.assertFalse(os.path.exists(original))
        record = self.log()[-1]
        self.assertEqual((record["action"], record["path"], record["planId"], record["sizeBytes"]),
                         ("quarantine", original, built["planId"], 8192))
        quarantine.restore(self.ctx, result["batchId"])
        self.assertTrue(os.path.isfile(os.path.join(original, "blob")))

    def test_dry_run_changes_nothing(self):
        built = self.build(self.cache())
        result = self.run_apply(built, dry_run=True)
        self.assertEqual(self.statuses(result), ["would-quarantine"])
        self.assertTrue(os.path.exists(built["entries"][0]["path"]))
        self.assertIsNone(result["batchId"])

    def test_only_approved_entries_move(self):
        built = self.build(self.cache("a"), self.cache("b"))
        self.run_apply(built, entry_ids=["e-0001"])
        self.assertEqual(sorted(os.listdir(self.path("Library", "Caches"))), ["b"])

    def test_restore_dry_run_moves_nothing(self):
        built = self.build(self.cache())
        result = self.run_apply(built)
        outcome = quarantine.restore(self.ctx, result["batchId"], dry_run=True)
        self.assertEqual(outcome[0]["status"], "would-restore")
        self.assertFalse(os.path.exists(built["entries"][0]["path"]))

    def test_restore_never_overwrites(self):
        built = self.build(self.cache())
        result = self.run_apply(built)
        self.make("Library/Caches/Yarn/new")
        outcome = quarantine.restore(self.ctx, result["batchId"])
        self.assertEqual(outcome[0]["status"], "skipped")

    def test_purge_respects_retention(self):
        result = self.run_apply(self.build(self.cache()))
        kept = quarantine.purge(self.ctx, 7)
        self.assertEqual(kept[0]["status"], "kept")
        later = time.time() + 8 * 86400
        self.assertEqual(quarantine.purge(self.ctx, 7, dry_run=True, now=later)[0]["status"],
                         "would-purge")
        self.assertEqual(quarantine.purge(self.ctx, 7, now=later)[0]["status"], "purged")
        self.assertFalse(os.path.exists(os.path.join(quarantine.root(self.ctx), result["batchId"])))
        self.assertEqual(self.log()[-1]["action"], "purge")

    def test_purge_does_not_follow_symlinks(self):
        precious = self.make("Documents/precious")
        entry = self.cache()
        os.symlink(self.path("Documents"), os.path.join(entry["path"], "link"))
        self.run_apply(self.build(entry))
        quarantine.purge(self.ctx, 0, now=time.time() + 1)
        self.assertTrue(os.path.isfile(precious))


class RefusalTest(ApplyCase):
    def assertSkipped(self, built, fragment, **kwargs):
        result = self.run_apply(built, **kwargs)
        self.assertEqual(self.statuses(result)[0], "skipped", result)
        self.assertIn(fragment, result["results"][0]["reason"])

    def test_tampered_plan_cannot_reach_the_denylist(self):
        self.make("Documents/thesis.txt")
        built = self.build(self.cache())
        built["entries"][0]["path"] = self.path("Documents")
        self.assertSkipped(built, "protected")
        self.assertTrue(os.path.exists(self.path("Documents", "thesis.txt")))

    def test_dirty_repo_at_apply_time(self):
        repo = self.repo("projects/app")
        self.make("projects/app/node_modules/a.js")
        built = self.build(plan.entry("dev", "node_modules", "review", 1, "r",
                                      path=os.path.join(repo, "node_modules")))
        self.make("projects/app/edit.js")
        self.assertSkipped(built, "uncommitted")

    def test_changed_since_scan(self):
        built = self.build(self.cache(tier="review"))
        self.age(built["entries"][0]["path"], 3)
        self.assertSkipped(built, "changed")

    def test_open_file(self):
        built = self.build(self.cache())
        self.runner.on("lsof", out="p1\nn%s/blob\n" % built["entries"][0]["path"])
        self.assertSkipped(built, "open")

    def test_lsof_failure_fails_closed(self):
        built = self.build(self.cache())
        self.runner.on("lsof", code=124)
        self.assertSkipped(built, "cannot tell")

    def test_personal_cannot_be_group_approved(self):
        built = self.build(self.cache(tier="personal"))
        with self.assertRaises(apply.ApplyError):
            apply.select(built, groups=["dev:personal"])
        with self.assertRaises(apply.ApplyError):
            apply.select(built)

    def test_irreversible_needs_confirmation(self):
        built = self.build(plan.entry("dev", "v", "personal", 1, "r", meta={"daemonId": "d1"},
                                      command={"name": "docker-rm-volume", "args": ["pg"]}))
        self.runner.on("docker", "info", out="d1\n")
        self.assertEqual(self.statuses(self.run_apply(built)), ["needs-confirmation"])
        self.runner.on("docker", "volume", "rm", out="pg")
        self.assertEqual(self.statuses(self.run_apply(built, confirm_irreversible=True)), ["done"])
        self.assertIn(["docker", "volume", "rm", "pg"], self.runner.calls)

    def test_plan_cannot_inject_commands(self):
        for command in ({"name": "rm", "args": ["-rf", "/"]},
                        {"name": "docker-rm-volume", "args": ["--force"]},
                        {"name": "brew-cleanup", "args": ["x"]},
                        {"name": "docker-rm-volume", "args": ["a; rm -rf /"]}):
            with self.assertRaises(ValueError):
                commands.argv_for(command)

    def test_duplicate_requires_the_keeper(self):
        blob = b"same" * 5000
        keeper = self.make("Movies/a.bin", blob)
        copy = self.make("Downloads/a.bin", blob)
        built = self.build(plan.entry("personal", "duplicate", "personal", 1, "r", path=copy,
                                      meta={"keeper": keeper, "sha256": sizes.sha256(copy)}))
        self.make("Movies/a.bin", b"different")
        self.assertSkipped(built, "keep")


class LastCopyTest(ApplyCase):
    def setUp(self):
        super().setUp()
        blob = b"same" * 5000
        self.keeper = self.make("Downloads/old/report.bin", blob)
        self.copy = self.make("Downloads/report-copy.bin", blob)
        self.duplicate = plan.entry("personal", "duplicate", "personal", 1, "r", path=self.copy,
                                    meta={"keeper": self.keeper})
        self.folder = plan.entry("personal", "old-download", "personal", 2, "r",
                                 path=self.path("Downloads", "old"))
        self.built = plan.build(self.ctx, [], [])
        for number, item in enumerate((self.duplicate, self.folder), 1):
            item["id"] = "e-%04d" % number
        self.built.update(planId="20260101-000000", entries=[self.duplicate, self.folder])

    def test_duplicate_and_keepers_folder_together(self):
        self.run_apply(self.built)
        self.assertTrue(os.path.exists(self.copy), "one copy must stay in place")

    def test_keepers_folder_in_a_later_run(self):
        self.run_apply(self.built, entry_ids=["e-0001"])
        result = self.run_apply(self.built, entry_ids=["e-0002"])
        self.assertIn("only remaining copy", result["results"][0]["reason"])

    def test_plan_never_offers_both(self):
        self.assertEqual(plan.dedupe([self.folder, self.duplicate]), [self.folder])


class DeepChangeTest(ApplyCase):
    def test_edit_further_down_is_noticed(self):
        self.make("Downloads/stuff/a/b/notes.txt", age_days=100)
        built = self.build(plan.entry("personal", "old-download", "personal", 1, "r",
                                      path=self.path("Downloads", "stuff")))
        self.make("Downloads/stuff/a/b/new.txt")
        result = self.run_apply(built)
        self.assertEqual(result["results"][0]["reason"], "changed since the scan")

    def test_key_file_inside_a_personal_folder(self):
        self.make("Downloads/keys/server.pem")
        built = self.build(plan.entry("personal", "old-download", "personal", 1, "r",
                                      path=self.path("Downloads", "keys")))
        self.assertIn("server.pem", self.run_apply(built)["results"][0]["reason"])

    def test_unwritable_log_does_not_hide_a_move(self):
        built = self.build(self.cache())
        os.makedirs(actionlog.log_path(self.ctx))  # appending to a folder fails
        result = self.run_apply(built)
        self.assertEqual(result["results"][0]["status"], "quarantined")
        self.assertIn("could not be written", result["results"][0]["warning"])


class OffloadTest(ApplyCase):
    def setUp(self):
        super().setUp()
        self.mount = os.path.join(self.tmp, "Volumes", "media")
        os.makedirs(self.mount)
        self.cfg["nas"]["mountPath"] = self.mount
        self.source = self.make("Downloads/My Book.epub", b"book" * 1000)
        self.built = self.build(plan.entry(
            "personal", "media-ebooks", "personal", 4000, "r", path=self.source,
            action="offload", meta={"target": "ebooks/unsorted/my-book.epub"}))
        self.target = os.path.join(self.mount, "ebooks/unsorted/my-book.epub")

    def offload(self, mounted=True):
        return self.run_apply(self.built, mounted=lambda ctx, path: mounted)

    def test_copy_verify_then_quarantine(self):
        self.assertEqual(self.statuses(self.offload()), ["quarantined"])
        self.assertFalse(os.path.exists(self.source))
        self.assertEqual(sizes.sha256(self.target), sizes.sha256(
            quarantine.listing(self.ctx, 7)[0] and self.stored()))

    def stored(self):
        batch = quarantine.listing(self.ctx, 7)[0]["batchId"]
        return os.path.join(quarantine.root(self.ctx), batch, "0001", "My Book.epub")

    def test_not_mounted_keeps_the_file(self):
        result = self.offload(mounted=False)
        self.assertEqual(self.statuses(result), ["skipped"])
        self.assertTrue(os.path.exists(self.source))
        self.assertFalse(os.path.exists(self.target))

    def test_a_plain_folder_on_the_same_disk_is_not_a_mount(self):
        result = self.run_apply(self.built)
        self.assertIn("not mounted", result["results"][0]["reason"])

    def test_server_hash_mismatch_keeps_the_file(self):
        self.cfg["nas"]["ssh"] = {"host": "nas", "remotePath": "/volume/media"}
        self.runner.on("ssh", out="deadbeef  /volume/media/x\n")
        result = self.offload()
        self.assertIn("does not match", result["results"][0]["reason"])
        self.assertTrue(os.path.exists(self.source))

    def test_server_hash_match(self):
        self.cfg["nas"]["ssh"] = {"host": "nas", "remotePath": "/volume/media"}
        self.runner.on("ssh", out="%s  x\n" % sizes.sha256(self.source))
        self.assertEqual(self.statuses(self.offload()), ["quarantined"])

    def test_half_configured_ssh_keeps_the_file(self):
        self.cfg["nas"]["ssh"] = {"host": "nas", "remotePath": None}
        self.assertIn("both", self.offload()["results"][0]["reason"])
        self.assertTrue(os.path.exists(self.source))

    def test_existing_different_file_is_not_overwritten(self):
        self.make(self.target, b"other")
        self.offload()
        with open(self.target, "rb") as handle:
            self.assertEqual(handle.read(), b"other")
        self.assertTrue(os.path.exists(self.target.replace(".epub", "-2.epub")))


if __name__ == "__main__":
    unittest.main()
