"""Runtime environment: home, architecture, macOS version, Homebrew prefix."""

import os
import shutil
import subprocess

# Variables that keep external tools quiet and read-only.
_CHILD_ENV = {
    "HOMEBREW_NO_AUTO_UPDATE": "1",
    "HOMEBREW_NO_ANALYTICS": "1",
    "GIT_OPTIONAL_LOCKS": "0",
    "GIT_NO_LAZY_FETCH": "1",  # a partial clone must not run its remote helper
}


def search_path():
    """PATH without relative entries, which would run programs from a scanned folder."""
    return os.pathsep.join(p for p in os.environ.get("PATH", os.defpath).split(os.pathsep)
                           if os.path.isabs(p))


class Runner:
    """Runs external commands. Tests replace this with a fake."""

    def which(self, name):
        return shutil.which(name, path=search_path())

    def run(self, argv, timeout=120, cwd=None):
        """Return (returncode, stdout, stderr). Never raises for a missing tool."""
        env = dict(os.environ)
        env.update(_CHILD_ENV)
        env["PATH"] = search_path()
        if argv[0] == "lsof":
            env["LC_ALL"] = "en_US.UTF-8"  # else non-ASCII paths come out escaped
        if argv[0] == "git":
            # Nothing here needs a transport. This overrides any repo config, so a
            # partial clone cannot start its own ssh or helper program to fetch.
            env["GIT_ALLOW_PROTOCOL"] = "none"
        try:
            proc = subprocess.run(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout,
                cwd=cwd,
                env=env,
            )
        except FileNotFoundError:
            return 127, "", "not found: %s" % argv[0]
        except subprocess.TimeoutExpired:
            return 124, "", "timed out after %ss" % timeout
        except OSError as err:
            return 126, "", str(err)
        return (
            proc.returncode,
            proc.stdout.decode("utf-8", "replace"),
            proc.stderr.decode("utf-8", "replace"),
        )


class Context:
    def __init__(self, home, arch, macos, brew_prefix, runner, root="/"):
        self.home = os.path.realpath(home)
        self.arch = arch
        self.macos = macos
        self.brew_prefix = brew_prefix
        self.runner = runner
        self.root = root  # filesystem root, overridden by fixture tests

    def path(self, *parts):
        return os.path.join(self.home, *parts)

    def sys_path(self, absolute):
        return os.path.join(self.root, absolute.lstrip("/"))

    @property
    def state_dir(self):
        return self.path(".mac-cleanup")

    def describe(self):
        return {"arch": self.arch, "macos": self.macos, "brewPrefix": self.brew_prefix}


def _first_line(runner, argv):
    code, out, _ = runner.run(argv, timeout=30)
    if code != 0 or not out.strip():
        return None
    return out.strip().splitlines()[0]


def detect_arch(runner):
    """Hardware architecture. Under Rosetta, uname reports x86_64 on arm64."""
    if _first_line(runner, ["sysctl", "-n", "sysctl.proc_translated"]) == "1":
        return "arm64"
    return _first_line(runner, ["uname", "-m"]) or "unknown"


def detect(runner=None, home=None):
    runner = runner or Runner()
    brew_prefix = None
    if runner.which("brew"):
        brew_prefix = _first_line(runner, ["brew", "--prefix"])
    return Context(
        home=home or os.path.expanduser("~"),
        arch=detect_arch(runner),
        macos=_first_line(runner, ["sw_vers", "-productVersion"]) or "unknown",
        brew_prefix=brew_prefix,
        runner=runner,
    )
