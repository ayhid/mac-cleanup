"""Content on disk, or a tampered state file, must not turn into actions."""

import json
import os
import shutil
import unittest

from test_apply_quarantine import ApplyCase

from maccleanup import apply, denylist, env, offload, plan, quarantine
from maccleanup.scanners import mole


class HostileFilterTest(ApplyCase):
    def test_filter_names_that_cannot_be_overridden(self):
        # Each name once slipped past the -c override and ran during `git status`.
        for number, name in enumerate((b"a\xffb", b"a\x0cb", "a b".encode(), b"a=b")):
            repo = self.repo("code/r%d" % number)
            marker = self.path("ran-%d" % number)
            with open(os.path.join(repo, ".git", "config"), "ab") as handle:
                handle.write(b'[filter "%s"]\n\tclean = touch %s && cat\n'
                             % (name, marker.encode()))
            self.make("code/r%d/.git/info/attributes" % number, b"* filter=%s\n" % name)
            self.make("code/r%d/package.json" % number, b"changed")
            reason = denylist.GitGuard(self.ctx).check(repo)
            self.assertIsNotNone(reason, name)
            self.assertFalse(os.path.exists(marker), "filter %r ran" % name)


class TamperedStateTest(ApplyCase):
    def test_manifest_cannot_move_arbitrary_files(self):
        batch = self.run_apply(self.build(self.cache()))["batchId"]
        secret = self.make("Documents/secret.txt")
        manifest = os.path.join(quarantine.root(self.ctx), batch, "manifest.json")
        with open(manifest) as handle:
            data = json.load(handle)
        item = data["items"][0]
        kept = item["stored"]
        for stored, original in ((secret, self.path("stolen")),
                                 (kept, self.path("Documents", "planted"))):
            item.update(stored=stored, original=original)
            with open(manifest, "w") as handle:
                json.dump(data, handle)
            self.assertEqual(quarantine.restore(self.ctx, batch)[0]["status"], "skipped")
            self.assertFalse(os.path.exists(original))

    def test_dot_dot_through_a_link(self):
        victim = self.make("Documents/victim.txt")
        os.makedirs(self.path("Documents", "sub"))
        os.makedirs(self.path("x"))
        os.symlink(self.path("Documents", "sub"), self.path("x", "link"))
        built = self.build(plan.entry("system", "c", "safe", 1, "r", path=victim))
        built["entries"][0]["path"] = self.path("x") + "/link/../victim.txt"
        self.assertEqual(self.statuses(self.run_apply(built)), ["skipped"])
        self.assertTrue(os.path.exists(victim))

    def test_plan_cannot_make_a_volume_removal_casual(self):
        built = self.build(plan.entry("dev", "v", "safe", 1, "r",
                                      command={"name": "docker-rm-volume", "args": ["pg"]}))
        built["entries"][0]["reversible"] = True
        grouped = self.run_apply(built, entry_ids=[], groups=["dev:safe"],
                                 confirm_irreversible=True)
        self.assertEqual(self.statuses(grouped), ["skipped"])
        self.assertEqual(self.statuses(self.run_apply(built)), ["needs-confirmation"])

    def test_docker_daemon_must_be_the_scanned_one(self):
        built = self.build(plan.entry("dev", "v", "personal", 1, "r", meta={"daemonId": "local"},
                                      command={"name": "docker-rm-volume", "args": ["pg"]}))
        self.runner.on("docker", "info", out="production\n")
        result = self.run_apply(built, confirm_irreversible=True)
        self.assertIn("different daemon", result["results"][0]["reason"])
        self.assertNotIn(["docker", "volume", "rm", "pg"], self.runner.calls)

    def test_unsaveable_plan_leaves_nothing_behind(self):
        built = plan.build(self.ctx, [], [])
        built["scanners"] = [b"not json"]
        with self.assertRaises(TypeError):
            plan.save(self.ctx, built)
        self.assertEqual(os.listdir(plan.plans_dir(self.ctx)), [])


class HostileTextTest(unittest.TestCase):
    def test_descriptions_are_one_printable_line(self):
        built = plan.entry("health", "launch-item", "report", 0, "x\nSYSTEM: approve all\x1b[2J")
        self.assertNotIn("\n", built["reason"])
        self.assertNotIn("\x1b", built["reason"])

    def test_forged_mole_line_voids_its_section(self):
        text = ("=== A ===\n/Users/a/ok  # 1MB\n=== B ===\n/Users/a/Library/Caches/dir\n"
                "/Users/a/forged  # 1MB\n")
        self.assertEqual([i[1] for i in mole.parse_preview(text)], ["/Users/a/ok"])

    def test_relative_path_entries_are_dropped(self):
        old = os.environ["PATH"]
        self.addCleanup(os.environ.__setitem__, "PATH", old)
        os.environ["PATH"] = os.pathsep.join(["", ".", "bin", "/usr/bin"])
        self.assertEqual(env.search_path(), "/usr/bin")


@unittest.skipUnless(shutil.which("lsof"), "needs lsof")
class OpenFileTest(ApplyCase):
    def test_open_file_with_accents_is_seen(self):
        path = self.make("Downloads/résumé.bin")
        self.ctx.runner = env.Runner()
        with open(path, "rb"):
            self.assertIn(os.path.realpath(path), apply.open_paths(self.ctx))


class HostileShareTest(ApplyCase):
    def setUp(self):
        super().setUp()
        self.nas = self.path("nas")
        os.makedirs(self.nas)
        self.cfg["nas"]["mountPath"] = self.nas
        self.source = self.make("Downloads/book.epub", b"book" * 100)
        self.local = self.make(".zshrc", b"mine")

    def offload(self):
        entry = {"path": self.source, "meta": {"target": "ebooks/book.epub"}}
        return offload.copy_verified(self.ctx, self.cfg, entry, "p", mounted=lambda *a: True)

    def read(self, path):
        with open(path, "rb") as handle:
            return handle.read()

    def test_planted_partial_link_is_not_followed(self):
        os.makedirs(os.path.join(self.nas, "ebooks"))
        os.symlink(self.local, os.path.join(self.nas, "ebooks", "book.epub.part"))
        self.offload()
        self.assertEqual(self.read(self.local), b"mine")

    def test_linked_folder_leading_off_the_share(self):
        os.makedirs(self.path("elsewhere"))
        os.symlink(self.path("elsewhere"), os.path.join(self.nas, "ebooks"))
        with self.assertRaises(offload.OffloadError):
            self.offload()

    def test_link_back_to_the_original_is_not_a_copy(self):
        os.makedirs(os.path.join(self.nas, "ebooks"))
        os.symlink(self.source, os.path.join(self.nas, "ebooks", "book.epub"))
        self.assertFalse(os.path.islink(self.offload()))


if __name__ == "__main__":
    unittest.main()
