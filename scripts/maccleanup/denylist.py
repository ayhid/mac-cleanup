"""Paths that are never moved or deleted, and the git safety check.

All comparisons are case-insensitive because APFS is by default.
"""

import fnmatch
import os
import re
import unicodedata

from . import config as config_mod

# Secrets: never touched and never read during a cleanup session.
SECRET_HOME = (
    ".ssh", ".gnupg", ".aws", ".kube", ".password-store",
    "Library/Keychains",
    "Library/Application Support/1Password",
    "Library/Application Support/Bitwarden",
    "Library/Application Support/KeePassXC",
    "Library/Application Support/Dashlane",
    "Library/Application Support/LastPass",
    "Library/Application Support/Enpass",
)
# Personal and cloud data.
PROTECTED_HOME = (
    "Documents", "Desktop", "Pictures", "Music",
    "Library/Mobile Documents", "Library/CloudStorage",
    "Library/Mail", "Library/Messages",
    ".mac-cleanup",
)
SECRET_ABSOLUTE = ("/Library/Keychains",)
PROTECTED_ABSOLUTE = ("/System",)

# Folders that may be scanned but never moved as a whole.
NEVER_WHOLE_HOME = ("", "Library", "Downloads", "Movies", "Library/Caches", "Library/Logs",
                    "Library/Application Support", "Library/Containers", "Library/Preferences")

SECRET_PATTERNS = (
    "*1password*", "*agilebits*", "*bitwarden*", "*keepass*",
    "*dashlane*", "*lastpass*", "*enpass*",
)
PROTECTED_SUFFIXES = (
    ".photoslibrary", ".musiclibrary", ".tvlibrary", ".aplibrary",
    ".fcpbundle", ".keychain", ".keychain-db",
    ".kdbx", ".agilekeychain", ".opvault",
    ".imovielibrary", ".theater", ".logicx", ".band", ".lrlibrary", ".lrcat",
)
# Credential files: refused as targets, whatever folder they are in.
CREDENTIAL_SUFFIXES = (".pem", ".p12", ".pfx")


def _fold(path):
    # APFS treats composed and decomposed accents, and upper and lower case, as equal.
    return unicodedata.normalize("NFC", os.path.normpath(path)).casefold()


# Build output that may be ignored by git and still be moved with its repo.
REGENERABLE = {"node_modules", "target", ".next", "dist", ".turbo", "venv", ".venv",
               "__pycache__", ".DS_Store"}


def is_bare_repo(path):
    return (os.path.isfile(os.path.join(path, "HEAD"))
            and os.path.isdir(os.path.join(path, "objects"))
            and os.path.isdir(os.path.join(path, "refs")))


def _fail(error):
    raise error


def _within(path, parent):
    return path == parent or path.startswith(parent.rstrip("/") + "/")


class Denylist:
    def __init__(self, ctx, extra=()):
        self.home = ctx.home
        self.secret = [_fold(ctx.path(p)) for p in SECRET_HOME]
        self.secret += [_fold(p) for p in SECRET_ABSOLUTE]
        self.protected = [_fold(ctx.path(p)) for p in PROTECTED_HOME]
        self.protected += [_fold(p) for p in PROTECTED_ABSOLUTE]
        self.protected += [_fold(config_mod.expand(ctx, p)) for p in extra]
        # A protected folder may itself be a symlink (a synced Documents, for one).
        for roots in (self.secret, self.protected):
            originals = [ctx.path(p) for p in SECRET_HOME + PROTECTED_HOME]
            originals += [config_mod.expand(ctx, p) for p in extra]
            for original in originals:
                if _fold(original) in roots:
                    roots.append(_fold(os.path.realpath(original)))
        self.never_whole = {_fold(ctx.path(p) if p else ctx.home) for p in NEVER_WHOLE_HOME}
        self.never_whole.update({_fold("/"), _fold("/Users"), _fold("/Library"), _fold("/usr/local")})
        library = _fold(ctx.path("Library"))
        self._pattern_parents = [
            library + "/containers", library + "/group containers",
            library + "/application support",
        ]

    def is_secret(self, path):
        folded = _fold(path)
        if any(_within(folded, root) for root in self.secret):
            return True
        for parent in self._pattern_parents:
            if folded.startswith(parent + "/"):
                name = folded[len(parent) + 1:].split("/", 1)[0]
                if any(fnmatch.fnmatchcase(name, pat) for pat in SECRET_PATTERNS):
                    return True
        return False

    def touches(self, path):
        """Classify a path a command refers to: "secret", "protected" or None."""
        candidates = (os.path.normpath(path), os.path.realpath(path))
        # Secrets first: a link inside a protected folder may point at one.
        if any(self.is_secret(c) for c in candidates):
            return "secret"
        if any(_within(_fold(c), root) for c in candidates for root in self.protected):
            return "protected"
        return None

    def holds_secret(self, path):
        """True if a recursive read of path would reach credentials."""
        for candidate in (os.path.normpath(path), os.path.realpath(path)):
            prefix = _fold(candidate).rstrip("/") + "/"
            # Folders matched by name pattern (password managers) sit in these parents.
            parents = [parent + "/" for parent in self._pattern_parents]
            if any(root.startswith(prefix) for root in self.secret + parents):
                return True
        return False

    def _check_one(self, path):
        folded = _fold(path)
        if folded in self.never_whole:
            return "is a top-level folder that is never moved as a whole"
        if self.is_secret(path):
            return "holds credentials or password data"
        for root in self.protected:
            if _within(folded, root):
                return "is inside protected folder %s" % root
        for root in self.protected + self.secret:
            if _within(root, folded):
                return "contains protected folder %s" % root
        for part in folded.split("/"):
            if part.endswith(PROTECTED_SUFFIXES):
                return "is part of a protected library or vault"
        if folded.endswith(CREDENTIAL_SUFFIXES):
            return "is a credential file"
        return None

    def check(self, path):
        """Return why a path must not be touched, or None. Symlinks are resolved."""
        if not path or not os.path.isabs(path):
            return "is not an absolute path"
        parent, name = os.path.split(os.path.normpath(path))
        resolved = os.path.join(os.path.realpath(parent), name)
        return self._check_one(path) or self._check_one(resolved)

    def check_contents(self, path, credentials=False):
        """Look inside a directory for things that must not move.

        credentials also refuses key files. It is off for build folders and
        caches, which are full of test certificates.
        """
        suffixes = PROTECTED_SUFFIXES + (CREDENTIAL_SUFFIXES if credentials else ())
        try:
            for current, dirs, files in os.walk(path, onerror=_fail):
                for name in dirs + files:
                    if name.casefold().endswith(suffixes):
                        return "contains protected item %s" % name
                    if self.is_secret(os.path.join(current, name)):
                        return "contains credentials or password data (%s)" % name
        except OSError as err:
            return "cannot be fully read (%s)" % err.strerror
        return None


class GitGuard:
    """Refuses paths in, or containing, a repo with work that exists nowhere else.

    A repository's own config can name programs for git to run, and a repo may
    come from an untrusted download. Every git call goes through run(), which
    switches those programs off.
    """

    _SAFE = ["-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
             "-c", "log.showSignature=false"]

    def __init__(self, ctx):
        self.ctx = ctx
        self._cache = {}
        self._overrides = {}

    def _filter_overrides(self, repo):
        """Options disabling filters defined by the repo, or None if that is impossible."""
        code, out, _ = self.ctx.runner.run(
            ["git", "-C", repo] + self._SAFE + ["config", "--show-scope", "--name-only",
             "--includes", "--get-regexp", r"^filter\."], timeout=30)
        if code not in (0, 1):
            return None
        drivers = set()
        # Split on newlines only: splitlines() would also cut a driver name at a form
        # feed or U+2028, and the override would then name the wrong filter.
        for line in out.split("\n"):
            scope, _, key = line.partition("\t")
            # The user's own global filters (such as git-lfs) are trusted.
            if scope in ("local", "worktree"):
                drivers.add(key[len("filter."):].rsplit(".", 1)[0])
        # A name that -c cannot reproduce exactly (non-UTF-8 bytes, "=", control
        # characters) leaves that filter active, so the repo is not touched at all.
        if any(not re.fullmatch(r"[A-Za-z0-9_.-]+", name) for name in drivers):
            return None
        options = []
        for name in sorted(drivers):
            for setting in ("clean=", "smudge=", "process=", "required=false"):
                options += ["-c", "filter.%s.%s" % (name, setting)]
        return options

    def run(self, repo, *args):
        if repo not in self._overrides:
            self._overrides[repo] = self._filter_overrides(repo)
        overrides = self._overrides[repo]
        if overrides is None:
            return 128, "", "unsafe repository configuration"
        return self.ctx.runner.run(
            ["git", "-C", repo] + self._SAFE + overrides + list(args), timeout=120)

    def repo_state(self, repo):
        """Return None if the repo is clean and pushed, else the reason."""
        if repo not in self._cache:
            self._cache[repo] = self._inspect(repo)
        return self._cache[repo]

    def _inspect(self, repo):
        checks = (
            # Submodules are inspected below, each with its own protections.
            (("status", "--porcelain", "--untracked-files=normal", "--ignore-submodules=all"),
             "has uncommitted changes"),
            (("stash", "list"), "has stashed changes"),
            (("log", "--all", "--not", "--remotes", "--oneline", "-n", "1", "--"),
             "has unpushed commits"),
        )
        for args, reason in checks:
            code, out, _ = self.run(repo, *args)
            if code != 0:
                # An empty repo has no HEAD; its status check above already ran.
                if args[0] == "log" and self.run(repo, "rev-parse", "--verify", "HEAD")[0] != 0:
                    continue
                return "could not be verified with git"
            if out.strip():
                return reason
        return self._submodule_state(repo)

    def _submodule_state(self, repo):
        code, out, _ = self.run(repo, "ls-files", "--stage", "-z")
        if code != 0:
            return "could not be verified with git"
        for record in out.split("\0"):
            if record.startswith("160000 "):
                module = os.path.join(repo, record.split("\t", 1)[1])
                if os.path.lexists(os.path.join(module, ".git")):
                    reason = self.repo_state(module)
                    if reason:
                        return "has a submodule that " + reason
        return None

    def enclosing_repo(self, path):
        """Nearest ancestor (or self) that is a repo, searching below home only."""
        current = os.path.normpath(path)
        home = self.ctx.home.casefold()
        while current != os.path.dirname(current) and current.casefold() != home:
            if os.path.lexists(os.path.join(current, ".git")) or is_bare_repo(current):
                return current
            current = os.path.dirname(current)
        return None

    def _moving_state(self, repo, strict):
        """Extra checks for a repo whose own .git is inside what is being moved."""
        code, out, _ = self.run(repo, "worktree", "list", "--porcelain")
        if code != 0:
            return "could not be verified with git"
        if sum(line.startswith("worktree ") for line in out.splitlines()) > 1:
            return "has linked worktrees that depend on it"
        if strict:
            code, out, _ = self.run(repo, "status", "--porcelain", "--ignored",
                                    "--untracked-files=normal", "--ignore-submodules=all", "-z")
            if code != 0:
                return "could not be verified with git"
            for record in out.split("\0"):
                name = os.path.basename(record[3:].rstrip("/"))
                if record.startswith("!! ") and name not in REGENERABLE:
                    return "has ignored files that exist nowhere else (%s)" % name
        return None

    def check(self, path, deep=True, strict=True):
        """Return why path must not move, or None.

        deep also looks for repos inside path; scans may skip that, apply never
        does. strict is for anything that is not a regenerable cache: bare
        repos and ignored files then count as work that could be lost.
        """
        inner, bare = [], []
        outer = self.enclosing_repo(path)
        if deep and os.path.isdir(path) and not os.path.islink(path):
            try:
                for current, dirs, files in os.walk(path, onerror=_fail):
                    if ".git" in dirs or ".git" in files:
                        inner.append(current)
                    elif is_bare_repo(current):
                        bare.append(current)
                        dirs[:] = []
                    if ".git" in dirs:
                        dirs.remove(".git")
            except OSError as err:
                return "cannot be fully read (%s)" % err.strerror
        if outer and is_bare_repo(outer) and not os.path.lexists(os.path.join(outer, ".git")):
            bare.append(outer)
            outer = None
        if strict and bare:
            return "git repo %s is a bare repository" % bare[0]
        for repo in ([outer] if outer else []) + inner:
            reason = self.repo_state(repo)
            if not reason and repo in inner:
                reason = self._moving_state(repo, strict)
            if reason:
                return "git repo %s %s" % (repo, reason)
        return None
