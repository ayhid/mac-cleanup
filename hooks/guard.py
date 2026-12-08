"""PreToolUse guard (and UserPromptSubmit session marker).

A guardrail against mistakes, not a sandbox: text matching cannot catch every
way a program can delete a file.
"""

import json
import os
import re
import shlex
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from maccleanup import config, denylist, env  # noqa: E402

LAUNCHER = os.path.join(ROOT, "scripts", "mac-cleanup")
SESSION_TTL = 12 * 3600
ANALYZER_SUBCOMMANDS = ("env", "scan", "show", "report", "quarantine")

DELETERS = ("rm", "unlink", "shred", "srm", "trash")
# Programs that run another program named somewhere in their arguments.
WRAPPERS = ("env", "command", "builtin", "nohup", "time", "nice", "exec", "xargs", "arch",
            "caffeinate", "timeout", "stdbuf",
            "genv", "gnice", "gnohup", "gtimeout", "gxargs", "gstdbuf")  # GNU names from Homebrew
KEYWORDS = ("then", "do", "else", "elif", "if", "while", "until", "!", "{")
SHELLS = ("sh", "bash", "zsh", "fish", "dash")
MUTATORS = DELETERS + ("mv", "cp", "ln", "chmod", "chown", "chflags", "truncate", "tee", "dd",
                       "rsync", "mkdir", "touch", "rmdir", "install", "ditto", "zip", "tar")
_OPERATORS = set(";&|()<>")
_SCRIPT_DELETE = re.compile(r"rmtree|os\.remove|unlink|rmSync|rmdirSync|\.delete\(")
_FALLBACK = re.compile(r"(^|[\s;&|(`/])(sudo|rm|unlink|shred)(\s|$)|-delete\b")
_SUBSTITUTION = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")


def context():
    # No detection here: the hook runs on every tool call and must stay fast.
    return env.Context(os.path.expanduser("~"), None, None, None, env.Runner())


def marker(ctx, session_id):
    safe = re.sub(r"[^A-Za-z0-9_-]", "", session_id or "")
    return os.path.join(ctx.state_dir, "sessions", safe) if safe else None


def mark(ctx, session_id):
    path = marker(ctx, session_id)
    if path:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with open(path, "w"):
            pass


def is_marked(ctx, session_id):
    path = marker(ctx, session_id)
    try:
        return bool(path) and time.time() - os.path.getmtime(path) < SESSION_TTL
    except OSError:
        return False


def launcher_args(command, cwd):
    """Arguments if the command is exactly one launcher call, else None."""
    text = re.sub(r"\s+2>(&1|/dev/null)\s*$", "", command.strip())
    if re.search(r"[;&|<>`\n]|\$\(", text):
        return None
    try:
        tokens = shlex.split(text)
    except ValueError:
        return None
    if tokens and os.path.basename(tokens[0]) == "bash":
        tokens = tokens[1:]
    if not tokens or os.path.realpath(os.path.join(cwd, tokens[0])) != LAUNCHER:
        return None
    return tokens[1:]


def analyzer_allows(args):
    if args is None or not args or args[0] not in ANALYZER_SUBCOMMANDS:
        return False
    if args[0] == "quarantine":
        return all(a in ("list", "--json") for a in args[1:])
    return True


def segments(command):
    """Split a shell line into (words, redirect_targets) per simple command."""
    lexer = shlex.shlex(command.replace("\\\n", " ").replace("\n", " ; "),
                        posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    words, targets, redirect = [], [], False
    for token in lexer:
        if token and set(token) <= _OPERATORS:
            if ">" in token:
                redirect = True
                continue
            if "<" in token:
                continue
            if words or targets:
                yield words, targets
            words, targets, redirect = [], [], False
        elif redirect:
            targets.append(token)
            redirect = False
        else:
            words.append(token)
    if words or targets:
        yield words, targets


def candidates(words):
    """Return (wrapped, rest, commands): every command a segment might run.

    Behind a wrapper, any later word may be the program. Knowing each wrapper's
    options is not needed that way, and mistakes err towards blocking.
    """
    index = 0
    while index < len(words) and (words[index] in KEYWORDS
                                  or re.match(r"^[A-Za-z_]\w*=", words[index])):
        index += 1
    rest = words[index:]
    if not rest:
        return False, rest, []
    if os.path.basename(rest[0]) not in WRAPPERS:
        return False, rest, [(os.path.basename(rest[0]), rest[1:])]
    commands = [(os.path.basename(word), rest[i + 1:])
                for i, word in enumerate(rest) if i and not word.startswith("-")]
    return True, rest, commands


def _destructive(name, args):
    flags = [a for a in args if a.startswith("-")]
    plain = [a for a in args if not a.startswith("-")]
    dry = "-n" in flags or "--dry-run" in flags
    if name == "sudo":
        return "sudo"
    if name in DELETERS:
        return name
    if name == "find":
        if "-delete" in args:
            return "find -delete"
        for position, arg in enumerate(args[:-1]):
            if arg in ("-exec", "-execdir", "-ok") and os.path.basename(args[position + 1]) in DELETERS:
                return "find -exec " + args[position + 1]
    if name in ("docker", "podman"):
        if "prune" in plain:
            return "docker prune"
        if plain[:1] in (["rm"], ["rmi"]) or plain[1:2] == ["rm"]:
            return "docker remove"
    if name == "brew" and plain[:1] in (["cleanup"], ["autoremove"]) and not dry:
        return "brew " + plain[0]
    if name == "mo" and plain[:1] and plain[0] in ("clean", "purge", "uninstall", "installer") and not dry:
        return "mo " + plain[0]
    if name == "xcrun" and "simctl" in plain and ("delete" in plain or "erase" in plain):
        return "simctl delete"
    if name == "git" and "clean" in plain and not dry:
        return "git clean"
    if name.startswith(("python", "node", "perl", "ruby")) and any(f in ("-c", "-e") for f in flags):
        if any(_SCRIPT_DELETE.search(a) for a in args):
            return "inline script that deletes files"
    return None


def _resolve(token, cwd, home, bare=False):
    token = re.sub(r"^\$\{?HOME\}?", "~", token)
    if token == "~" or token.startswith("~/"):
        return os.path.normpath(home + token[1:])
    if token.startswith("-") or not (bare or token.startswith((".", "/")) or "/" in token):
        return None
    return os.path.normpath(os.path.join(cwd, token))


def inspect(command, cwd, deny, home, depth=0):
    """Return why the command is blocked, or None."""
    if depth > 4:
        return "command nests too deeply to check"
    for inner in _SUBSTITUTION.finditer(command):
        reason = inspect(inner.group(1) or inner.group(2) or "", cwd, deny, home, depth + 1)
        if reason:
            return reason
    try:
        parts = list(segments(command))
    except ValueError:
        return "unparseable command that may delete files" if _FALLBACK.search(command) else None
    for words, targets in parts:
        wrapped, rest, commands = candidates(words)
        # Any command run among secrets can read them by bare name.
        if rest and deny.touches(cwd) == "secret":
            return "the working directory %s is on the denylist" % cwd
        # Long option names may be shortened (--split, --ch).
        # env can hide a command line or a directory inside an option (-S, -C), in
        # too many spellings to parse. Refuse them rather than guess.
        if wrapped and any(os.path.basename(w) in ("env", "genv") for w in rest) and any(
                re.match(r"^(--[sc]|-[A-Za-z0-9]*[SC])", w) for w in rest):
            return "env -S and env -C are not allowed in a cleanup session"
        for name, args in commands:
            if name in SHELLS or name == "eval":
                script = " ".join(args) if name == "eval" else next(
                    (args[i + 1] for i, a in enumerate(args[:-1]) if re.match(r"^-[a-z]*c$", a)), "")
                reason = inspect(script, cwd, deny, home, depth + 1)
                if reason:
                    return reason
            reason = _destructive(name, args)
            if reason:
                return "%s is only allowed through the plugin's apply script" % reason
        mutates = any(name in MUTATORS or (name == "sed" and any(a.startswith("-i") for a in args))
                      for name, args in commands)
        arguments = list(rest[1:])
        for word in rest[1:]:  # a path glued to an option, as in -fkeys/id
            if word.startswith("-"):
                # Where the option ends is unknown, so try every possible tail.
                arguments += [word[i:] for i in range(2, len(word))]
        for token in arguments + targets:
            # For a command that changes files, every plain word may name one.
            path = _resolve(token, cwd, home, bare=mutates or wrapped or token in targets)
            if not path:
                continue
            kind = deny.touches(path)
            if kind == "secret" or (kind == "protected" and (mutates or token in targets)):
                return "%s is on the denylist" % path
        # Bare names such as `mv a b` inside a protected working directory.
        if mutates and deny.touches(cwd) and any(not a.startswith("-") for a in arguments):
            return "the working directory %s is on the denylist" % cwd
        # Follow cd, also behind `command` or `builtin`, for the segments after it.
        # Only a real cd counts: in `nice echo cd /tmp` the words are just text.
        words_left = list(rest)
        while words_left and words_left[0] in ("command", "builtin"):
            words_left = words_left[1:]
            while words_left and words_left[0].startswith("-"):
                words_left = words_left[1:]
        if words_left and words_left[0] in ("cd", "pushd"):
            args = words_left[1:]
            target = re.sub(r"^\$\{?HOME\}?", "~", args[-1] if args else "~")
            if re.search(r"[*?\[\]{}$`]|^~[^/]|^-$", target):
                return "cannot tell where `cd %s` goes" % target
            cwd = _resolve(target, cwd, home, bare=True) or cwd
            if deny.touches(cwd) == "secret":
                return "%s is on the denylist" % cwd
    return None


def decide(payload, ctx):
    """Return a deny reason, or None to leave the normal permission flow alone."""
    tool = payload.get("tool_name")
    data = payload.get("tool_input") or {}
    session = payload.get("session_id")
    cwd = payload.get("cwd") or ctx.home
    analyzer = str(payload.get("agent_type") or "").endswith("mac-analyzer")
    command = data.get("command") or ""
    args = launcher_args(command, cwd) if tool == "Bash" else None
    if tool == "Bash" and (args is not None or LAUNCHER in command):
        mark(ctx, session)

    try:
        cfg = config.load(ctx, create=False)
    except config.ConfigError:
        cfg = dict(config.DEFAULTS, guard="always")
    if not (analyzer or cfg.get("guard") == "always" or is_marked(ctx, session)):
        return None
    deny = denylist.Denylist(ctx, cfg.get("extraDenylist") or [])

    if tool == "Bash":
        if analyzer:
            if analyzer_allows(args):
                return None
            return "mac-analyzer may only run the read-only subcommands of %s" % LAUNCHER
        if args is not None:
            return None
        return inspect(command, cwd, deny, ctx.home)

    path = data.get("file_path") or data.get("notebook_path") or data.get("path")
    if not path:
        return None
    path = os.path.normpath(os.path.join(cwd, os.path.expanduser(path)))
    kind = deny.touches(path)  # follows symlinks
    if kind == "secret":
        return "%s holds credentials; it is on the denylist" % path
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        if path == config.config_path(ctx):
            return None
        if kind:
            return "%s is on the denylist" % path
    return None


def main():
    payload = json.load(sys.stdin)
    ctx = context()
    if payload.get("hook_event_name") == "UserPromptSubmit":
        if str(payload.get("prompt", "")).lstrip().startswith("/mac-cleanup:"):
            mark(ctx, payload.get("session_id"))
        return 0
    try:
        reason = decide(payload, ctx)
    except Exception as err:  # fail closed only for commands that look destructive
        command = (payload.get("tool_input") or {}).get("command") or ""
        if _FALLBACK.search(command):
            sys.stderr.write("mac-cleanup guard failed (%s); blocking.\n" % err)
            return 2
        return 0
    if reason:
        json.dump({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": "mac-cleanup guard: " + reason}}, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
