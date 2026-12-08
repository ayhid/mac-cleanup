import os
import unittest

from helpers import FakeRunner, FixtureCase

from maccleanup import config, denylist, env


class EnvTest(unittest.TestCase):
    def detect(self, machine, translated="0", brew="/usr/local"):
        runner = FakeRunner()
        runner.on("uname", "-m", out=machine)
        runner.on("sysctl", "-n", "sysctl.proc_translated", out=translated)
        runner.on("sw_vers", "-productVersion", out="15.1\n")
        runner.on("brew", "--prefix", out=brew + "\n")
        return env.detect(runner, home="/tmp")

    def test_intel(self):
        ctx = self.detect("x86_64")
        self.assertEqual((ctx.arch, ctx.macos, ctx.brew_prefix), ("x86_64", "15.1", "/usr/local"))

    def test_apple_silicon(self):
        ctx = self.detect("arm64", brew="/opt/homebrew")
        self.assertEqual((ctx.arch, ctx.brew_prefix), ("arm64", "/opt/homebrew"))

    def test_rosetta_is_reported_as_arm64(self):
        self.assertEqual(self.detect("x86_64", translated="1").arch, "arm64")

    def test_no_homebrew(self):
        self.assertIsNone(env.detect(FakeRunner(), home="/tmp").brew_prefix)


class DenylistTest(FixtureCase):
    def deny(self, extra=()):
        return denylist.Denylist(self.ctx, extra)

    def assertDenied(self, relative, **kwargs):
        path = relative if os.path.isabs(relative) else self.path(relative)
        self.assertIsNotNone(self.deny(**kwargs).check(path), path)

    def test_protected_paths(self):
        for relative in (
            "Documents/a", "documents/a", "Desktop", "Pictures/x.jpg", ".ssh/id_ed25519",
            ".gnupg", "Library/Keychains/login.keychain-db", "Library/Mobile Documents/x",
            "Movies/Holiday.photoslibrary/db", "Downloads/vault.kdbx", "Downloads/server.pem",
            "Library/Containers/com.agilebits.onepassword7",
            "Library/Group Containers/2BUA8C4S2C.com.1password",
            "/System/Library/Fonts", "/Library/Keychains/System.keychain",
        ):
            self.assertDenied(relative)

    def test_parents_of_protected_folders(self):
        for relative in ("Library", "Downloads", "Library/Application Support"):
            self.assertDenied(relative)
        self.assertDenied(self.home)
        self.assertDenied("/")

    def test_symlink_into_protected_folder(self):
        os.makedirs(self.path("Documents", "stuff"))
        os.symlink(self.path("Documents"), self.path("shortcut"))
        self.assertDenied("shortcut/stuff")

    def test_extra_denylist(self):
        self.assertDenied("keep/me", extra=["~/keep"])

    def test_ordinary_cache_is_allowed(self):
        self.assertIsNone(self.deny().check(self.path("Library", "Caches", "Yarn")))

    def test_library_nested_in_folder(self):
        self.make("stuff/Old.photoslibrary/database")
        self.assertIsNotNone(self.deny().check_contents(self.path("stuff")))


class GitGuardTest(FixtureCase):
    def reason(self, path):
        return denylist.GitGuard(self.ctx).check(path)

    def test_clean_and_pushed(self):
        repo = self.repo("code/app")
        self.make("code/app/node_modules/a.js")
        self.assertIsNone(self.reason(os.path.join(repo, "node_modules")))

    def test_uncommitted(self):
        repo = self.repo("code/app")
        self.make("code/app/new.js")
        self.assertIn("uncommitted", self.reason(repo))

    def test_unpushed_without_remote(self):
        self.assertIn("unpushed", self.reason(self.repo("code/app", pushed=False)))

    def test_stash(self):
        repo = self.repo("code/app")
        self.make("code/app/package.json", b'{"a":1}')
        self.git(repo, "stash")
        self.assertIn("stashed", self.reason(repo))

    def test_nested_dirty_repo_protects_parent(self):
        self.repo("code/outer/inner", pushed=False)
        self.assertIn("unpushed", self.reason(self.path("code")))

    def test_dotfiles_repo_in_home_is_ignored(self):
        self.git(self.home, "init", "-q")
        self.make("Library/Caches/tool/blob")
        self.assertIsNone(self.reason(self.path("Library", "Caches", "tool")))


class HostileRepoTest(FixtureCase):
    """Config inside a scanned repo must never make git run a program."""

    def test_repo_config_programs_do_not_run(self):
        repo = self.repo("Downloads/unpacked")
        marker = os.path.join(self.tmp, "executed")
        trap = self.make(os.path.join(self.tmp, "trap.sh"),
                         ("#!/bin/sh\ntouch %s\ncat\n" % marker).encode())
        os.chmod(trap, 0o755)
        for key in ("filter.evil.clean", "filter.evil.smudge", "filter.evil.process",
                    "core.fsmonitor", "gpg.program"):
            self.git(repo, "config", key, trap)
        self.git(repo, "config", "log.showSignature", "true")
        self.make(".gitattributes-unused")
        self.make("Downloads/unpacked/.gitattributes", b"* filter=evil\n")
        self.make("Downloads/unpacked/package.json", b'{"changed": true}')
        self.age(os.path.join(repo, "package.json"), 2)
        guard = denylist.GitGuard(self.ctx)
        self.assertIsNotNone(guard.check(repo))
        guard.run(repo, "log", "-1", "--format=%ct")
        guard.run(repo, "check-ignore", "-q", "dist")
        self.assertFalse(os.path.exists(marker))

    def test_dirty_submodule_protects_the_parent(self):
        child = self.repo("code/child")
        parent = self.repo("code/parent")
        self.git(parent, "-c", "protocol.file.allow=always", "submodule", "add", "-q", child, "mod")
        self.git(parent, "commit", "-q", "-m", "submodule")
        self.git(parent, "push", "-q", "origin", "main")
        self.assertIsNone(denylist.GitGuard(self.ctx).check(parent))
        self.make("code/parent/mod/new.txt")
        reason = denylist.GitGuard(self.ctx).check(parent, deep=False)
        self.assertIn("submodule", reason)


class ConfigTest(FixtureCase):
    def test_created_on_first_run_and_merged(self):
        config.load(self.ctx)
        self.assertTrue(os.path.isfile(config.config_path(self.ctx)))
        self.make(".mac-cleanup/config.json", b'{"thresholds": {"staleDays": 5}}')
        cfg = config.load(self.ctx)
        self.assertEqual(cfg["thresholds"]["staleDays"], 5)
        self.assertEqual(cfg["thresholds"]["largeFileMB"], 500)

    def test_broken_config_is_an_error_not_defaults(self):
        self.make(".mac-cleanup/config.json", b"{oops")
        with self.assertRaises(config.ConfigError):
            config.load(self.ctx)


if __name__ == "__main__":
    unittest.main()
