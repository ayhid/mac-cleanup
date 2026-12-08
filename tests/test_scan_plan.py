import json
import os
import time
import unittest
import zipfile

from helpers import FixtureCase
from validate_json import validate_file_object

from maccleanup import names, plan, scanners
from maccleanup.scanners import docker, homebrew, mole


class IntelScanTest(FixtureCase):
    def scan(self, only):
        entries, statuses = scanners.run(self.ctx, self.cfg, only=only)
        self.assertNotEqual(statuses[0]["status"], "error", statuses[0]["reason"])
        return entries, statuses[0]

    def project(self, name, age_days, pushed=True):
        repo = self.repo("projects/" + name, pushed)
        module = self.make("projects/%s/node_modules/dep/index.js" % name)
        return repo, module

    def later(self, days):
        return time.time() + days * 86400

    def test_stale_node_modules(self):
        self.project("old", 90)
        entries, _ = scanners.run(self.ctx, self.cfg, only="projects", now=self.later(90))
        self.assertEqual([e["kind"] for e in entries], ["node_modules"])
        self.assertEqual(entries[0]["tier"], "review")
        self.assertEqual(entries[0]["meta"]["project"], "old")
        self.assertIsNotNone(entries[0]["meta"]["lastCommit"])

    def test_fresh_project_is_left_alone(self):
        self.project("fresh", 0)
        self.assertEqual(self.scan("projects")[0], [])

    def test_unpushed_project_is_report_only(self):
        self.project("wip", 90, pushed=False)
        entries, _ = scanners.run(self.ctx, self.cfg, only="projects", now=self.later(90))
        self.assertEqual((entries[0]["action"], entries[0]["tier"]), ("report", "report"))
        self.assertIn("unpushed", entries[0]["reason"])

    def test_package_caches(self):
        self.make("Library/Caches/Yarn/v6/pkg.tgz")
        self.make(".npm/_cacache/index")
        entries, _ = self.scan("package_caches")
        self.assertEqual(sorted(e["kind"] for e in entries), ["npm-cache", "yarn-cache"])
        self.assertTrue(all(e["tier"] == "safe" for e in entries))

    def test_usr_local_leftovers_are_report_only(self):
        self.make(os.path.join(self.tmp, "usr/local/oldtool/bin/x"))
        os.symlink("/nowhere", os.path.join(self.tmp, "usr/local/bin/dead"))
        entries, _ = self.scan("arch_extras")
        self.assertEqual({e["kind"] for e in entries},
                         {"usr-local-broken-link", "usr-local-folder"})
        self.assertEqual({e["action"] for e in entries}, {"report"})

    def test_missing_tools_are_skipped(self):
        for name in ("docker", "mole", "homebrew", "xcode"):
            entries, status = self.scan(name)
            self.assertEqual((entries, status["status"]), ([], "skipped"), name)

    def test_downloads(self):
        self.make("Downloads/Tool.dmg", age_days=40)
        self.make("Downloads/new.dmg")
        self.make("Downloads/report.pdf", age_days=200)
        os.makedirs(os.path.join(self.tmp, "Applications", "Zed.app"))
        with zipfile.ZipFile(self.path("Downloads", "zed.zip"), "w") as archive:
            archive.writestr("Zed.app/Contents/Info.plist", "x")
        entries, _ = self.scan("downloads")
        found = {os.path.basename(e["path"]): e["tier"] for e in entries}
        self.assertEqual(found, {"Tool.dmg": "review", "zed.zip": "review",
                                 "report.pdf": "personal"})

    def test_disc_images_and_mixed_zips_are_personal(self):
        self.make("Downloads/film.iso", age_days=40)
        self.make("Downloads/vault.dmg", b"encrcdsa" + b"x" * 100, age_days=40)
        os.makedirs(os.path.join(self.tmp, "Applications", "Zed.app"))
        with zipfile.ZipFile(self.path("Downloads", "mine.zip"), "w") as archive:
            archive.writestr("Zed.app/Contents/Info.plist", "x")
            archive.writestr("my-notes.txt", "x")
        self.age(self.path("Downloads", "mine.zip"), 200)
        entries, _ = self.scan("downloads")
        self.assertEqual({e["tier"] for e in entries}, {"personal"})
        self.assertEqual(len(entries), 3)

    def test_ide_history_cache_is_personal(self):
        self.make("Library/Caches/JetBrains/Idea/LocalHistory/x", os.urandom(11_000_000))
        entries, _ = self.scan("system_caches")
        self.assertEqual(entries[0]["tier"], "personal")

    def test_duplicates_keep_the_copy_outside_downloads(self):
        blob = os.urandom(1_200_000)
        self.make("Downloads/film.bin", blob)
        keeper = self.make("Movies/film.bin", blob)
        self.make("Movies/other.bin", os.urandom(1_200_000))
        entries, _ = self.scan("duplicates")
        self.assertEqual([e["path"] for e in entries], [self.path("Downloads", "film.bin")])
        self.assertEqual(entries[0]["meta"]["keeper"], keeper)

    def test_media_needs_a_nas(self):
        self.make("Downloads/One Piece/One Piece Tome 3.cbz")
        entries, status = self.scan("media")
        self.assertEqual(entries[0]["action"], "report")
        self.assertIn("no NAS", status["reason"])
        self.assertEqual(entries[0]["meta"]["target"], "mangas/one-piece/one-piece-t003.cbz")


    def test_pdf_is_media_only_in_a_manga_or_book_folder(self):
        self.make("Downloads/Reference/Manga/18.pdf")
        self.make("Downloads/invoice.pdf")
        entries, _ = self.scan("media")
        self.assertEqual([e["kind"] for e in entries], ["media-mangas"])

    def test_large_files_come_from_spotlight(self):
        self.cfg["thresholds"]["largeFileMB"] = 1
        big = self.make("Downloads/disc.rar", os.urandom(1_200_000))
        hidden = self.make(".cache/blob", os.urandom(1_200_000))
        self.runner.on("mdutil", out="Indexing enabled.")
        self.runner.on("mdfind", out="%s\0%s\0" % (big, hidden))
        entries, status = self.scan("large_files")
        self.assertEqual([e["path"] for e in entries], [big])
        self.assertIsNone(status["reason"])

    def test_large_files_walk_without_spotlight(self):
        self.cfg["thresholds"]["largeFileMB"] = 1
        big = self.make("stuff/disc.rar", os.urandom(1_200_000))
        entries, status = self.scan("large_files")
        self.assertEqual([e["path"] for e in entries], [big])
        self.assertIn("walked", status["reason"])

    def test_app_leftovers(self):
        import plistlib
        self.make(os.path.join(self.tmp, "Applications/Kept.app/Contents/Info.plist"),
                  plistlib.dumps({"CFBundleIdentifier": "com.vendor.kept"}))
        for name in ("com.vendor.helper", "org.gone.app", "com.turborepo.turborepo",
                     "org.cups.PrintingPrefs", "com.agent.daemon"):
            self.make("Library/Preferences/%s.plist" % name, age_days=90)
        self.make("Library/LaunchAgents/com.agent.daemon.plist",
                  plistlib.dumps({"Label": "com.agent.daemon"}))
        entries, _ = self.scan("app_leftovers")
        self.assertEqual([e["meta"]["bundleId"] for e in entries], ["org.gone.app"])

    def test_summary_groups_entries(self):
        self.make("Library/Caches/Yarn/pkg")
        self.make(".npm/_cacache/index")
        entries, statuses = scanners.run(self.ctx, self.cfg, only="package_caches")
        groups = plan.summarize(plan.build(self.ctx, entries, statuses)["entries"])
        self.assertEqual(sum(g["count"] for g in groups), 2)


class AppleSiliconScanTest(FixtureCase):
    arch = "arm64"

    def test_rosetta_and_old_intel_homebrew(self):
        self.make(os.path.join(self.tmp, "var/db/oah/cache.aot"))
        self.make(os.path.join(self.tmp, "usr/local/Cellar/wget/1/bin/wget"))
        entries, _ = scanners.run(self.ctx, self.cfg, only="arch_extras")
        self.assertEqual({e["kind"] for e in entries}, {"rosetta-cache", "intel-homebrew"})
        self.assertEqual({e["action"] for e in entries}, {"report"})

    def test_brew_uses_the_detected_prefix(self):
        old = os.path.join(self.brew, "Cellar", "node", "20.0.0")
        self.runner.on("brew", "--cache", out=self.path("Library", "Caches", "Homebrew"))
        self.runner.on("brew", "cleanup", "-n",
                       out="Would remove: %s (2,000 files, 60.5MB)\n" % old)
        self.make("Library/Caches/Homebrew/downloads/a.tar.gz")
        entries, _ = scanners.run(self.ctx, self.cfg, only="homebrew")
        by_kind = {e["kind"]: e for e in entries}
        self.assertEqual(by_kind["brew-old-versions"]["meta"]["paths"], [old])
        self.assertEqual(by_kind["brew-old-versions"]["sizeBytes"], 60_500_000)
        self.assertFalse(by_kind["brew-old-versions"]["reversible"])
        self.assertTrue(by_kind["brew-cache"]["reversible"])


class ParserTest(FixtureCase):
    def test_docker(self):
        data = {
            "Images": [{"Repository": "<none>", "Containers": "0", "UniqueSize": "100MB"}],
            "Containers": [{"ID": "abc123", "State": "exited", "Size": "1kB", "Names": "web"},
                           {"ID": "def456", "State": "running", "Size": "1kB"}],
            "Volumes": [{"Name": "pgdata", "Links": "0", "Size": "2GB"},
                        {"Name": "used", "Links": "1", "Size": "2GB"}],
            "BuildCache": [{"Size": "500MB", "InUse": "false"}],
        }
        self.runner.on("docker", "system", "df", out=json.dumps(data))
        self.make(docker.RAW)
        entries, _ = scanners.run(self.ctx, self.cfg, only="docker")
        tiers = {e["kind"]: e["tier"] for e in entries}
        self.assertEqual(tiers, {
            "docker-dangling-images": "review", "docker-stopped-container": "review",
            "docker-unused-volume": "personal", "docker-build-cache": "review",
            "docker-disk-image": "report"})

    def test_mole_preview(self):
        text = ("# Mole Cleanup Preview\n\n=== Browsers ===\n/Users/a/Library/Caches/x  # 1.5MB\n"
                "/Users/a/Library/Logs/y z  # 12KB, 4 items\n/Users/a/q  # size unknown\n")
        self.assertEqual(mole.parse_preview(text), [
            ("Browsers", "/Users/a/Library/Caches/x", 1_500_000, 1),
            ("Browsers", "/Users/a/Library/Logs/y z", 12_000, 4),
            ("Browsers", "/Users/a/q", 0, 1)])

    def test_mole_is_used_when_installed_and_replaces_cache_scan(self):
        cache = self.make("Library/Caches/com.example.thing/blob")
        logs = self.make("Documents/never.log")
        listing = self.path(".config", "mole", "clean-list.txt")
        lines = "=== Apps ===\n%s  # 8KB\n%s  # 8KB\n" % (os.path.dirname(cache), logs)
        self.runner.tools.add("mo")

        def run(argv, timeout=120, cwd=None, real=self.runner.run):
            if argv[0] == "mo":
                self.assertEqual(argv, ["mo", "clean", "--dry-run"])
                self.make(listing, lines.encode())
                return 0, "", ""
            return real(argv, timeout, cwd)

        self.runner.run = run
        entries, statuses = scanners.run(self.ctx, self.cfg, category="system")
        by_name = {s["name"]: s for s in statuses}
        self.assertEqual(by_name["system_caches"]["status"], "skipped")
        self.assertEqual([e["path"] for e in entries if e["kind"] == "mole"],
                         [os.path.dirname(cache)])

    def test_brew_parser(self):
        out = "Would remove: /p/a (3 files, 2KB)\nWould remove: /p/b (1.5GB)\n==> noise\n"
        self.assertEqual(homebrew.parse_dry_run(out), [("/p/a", 2000), ("/p/b", 1_500_000_000)])

    def test_names(self):
        self.assertEqual(names.media_filename("Les Misérables (VF).EPUB", "ebooks"),
                         "les-miserables-vf.epub")
        self.assertEqual(names.media_filename("Berserk Vol. 12.cbz", "mangas"), "berserk-t012.cbz")
        self.assertEqual(names.media_filename("My Part_v2.STL", "3d"), "my-part-v2.stl")


class PlanTest(FixtureCase):
    def test_overlaps_are_counted_once_and_keeper_is_reserved(self):
        outer = plan.entry("dev", "a", "safe", 10, "r", path="/x/cache")
        inner = plan.entry("system", "b", "safe", 5, "r", path="/x/Cache/sub")
        dup = plan.entry("personal", "duplicate", "personal", 5, "r", path="/x/two",
                         meta={"keeper": "/x/one"})
        large = plan.entry("personal", "large-file", "personal", 5, "r", path="/x/one")
        self.assertEqual(plan.dedupe([outer, inner, dup, large]), [outer, dup])

    def test_saved_plan_matches_schema(self):
        self.make("Library/Caches/Yarn/pkg")
        entries, statuses = scanners.run(self.ctx, self.cfg, only="package_caches")
        built = plan.build(self.ctx, entries, statuses)
        plan.save(self.ctx, built)
        loaded = plan.load(self.ctx, "latest")
        self.assertEqual(loaded["entries"][0]["id"], "e-0001")
        self.assertEqual(loaded["env"]["arch"], "x86_64")
        validate_file_object(loaded, "plan.schema.json")

    def test_plan_id_cannot_escape(self):
        with self.assertRaises(plan.PlanError):
            plan.load(self.ctx, "../../etc/passwd")


if __name__ == "__main__":
    unittest.main()
