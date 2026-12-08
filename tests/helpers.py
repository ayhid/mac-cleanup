"""Temporary fixture Macs. Only git runs for real; every other tool is faked."""

import copy
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from maccleanup import config, env  # noqa: E402

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull
os.environ["GIT_CONFIG_NOSYSTEM"] = "1"

LAYOUTS = {"x86_64": "usr/local", "arm64": "opt/homebrew"}


class FakeRunner(env.Runner):
    def __init__(self):
        self.tools = {"git"}
        self.responses = {}  # argv prefix tuple -> (code, stdout, stderr)
        self.calls = []

    def which(self, name):
        return "/fake/" + name if name in self.tools else None

    def on(self, *argv, out="", code=0, err=""):
        self.tools.add(argv[0])
        self.responses[argv] = (code, out, err)

    def run(self, argv, timeout=120, cwd=None):
        self.calls.append(list(argv))
        if argv[0] == "git":
            return super().run(argv, timeout, cwd)
        for length in range(len(argv), 0, -1):
            if tuple(argv[:length]) in self.responses:
                return self.responses[tuple(argv[:length])]
        return 127, "", "not found"


class FixtureCase(unittest.TestCase):
    arch = "x86_64"

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="mc-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "Users", "dev")
        os.makedirs(self.home)
        self.runner = FakeRunner()
        self.brew = os.path.join(self.tmp, LAYOUTS[self.arch])
        os.makedirs(os.path.join(self.brew, "bin"))
        self.ctx = env.Context(self.home, self.arch, "14.0", self.brew, self.runner, root=self.tmp)
        self.cfg = copy.deepcopy(config.DEFAULTS)

    def path(self, *parts):
        return os.path.join(self.home, *parts)

    def make(self, relative, content=b"x" * 8192, age_days=0):
        path = relative if os.path.isabs(relative) else self.path(relative)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(content)
        if age_days:
            self.age(path, age_days)
        return path

    def age(self, path, days):
        stamp = time.time() - days * 86400
        os.utime(path, (stamp, stamp), follow_symlinks=False)

    def git(self, repo, *args):
        base = ["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                "-c", "commit.gpgsign=false"]
        # Not env.Runner: fixtures need to push, which the tool itself never does.
        done = subprocess.run(base + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode()

    def repo(self, relative, pushed=True):
        """A repo with one commit, optionally pushed to a local remote."""
        repo = self.path(relative)
        self.make(os.path.join(repo, "package.json"), b"{}")
        self.make(os.path.join(repo, ".gitignore"), b"node_modules/\ndist/\n")
        self.git(repo, "init", "-q", "-b", "main")
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-q", "-m", "init")
        if pushed:
            remote = os.path.join(self.tmp, "remotes", relative.replace("/", "-"))
            os.makedirs(remote)
            self.git(remote, "init", "-q", "--bare")
            self.git(repo, "remote", "add", "origin", remote)
            self.git(repo, "push", "-q", "origin", "main")
        return repo
