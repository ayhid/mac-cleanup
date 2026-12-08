"""PreToolUse guard (and UserPromptSubmit session marker).

In a cleanup session the shell may only run the plugin's own script, and
anything that moves or deletes needs the user's confirmation. Nothing here
tries to judge whether some other command is harmless: that cannot be done
reliably from its text.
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

# Only these exact strings. A symlink to the launcher elsewhere would run
# whatever main.py lies next to the link.
LAUNCHERS = tuple(
    os.path.join(root, "scripts", "mac-cleanup")
    for root in (ROOT, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
SESSION_TTL = 12 * 3600
SHELL_TOOLS = ("Bash", "Monitor")
WRITE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
# Subcommands that never move, restore or delete anything.
READ_ONLY = ("env", "config", "scan", "show", "report")

# Quoted strings without expansions, or bare words of harmless characters. This
# leaves no way to write a second command, a substitution or a glob qualifier.
_WORD = r"""(?:"[^"$`\\\n]*"|'[^'\n]*'|[A-Za-z0-9_./:,@+-][A-Za-z0-9_./:,=@+-]*)"""
_SIMPLE = re.compile(r"%s(?:[ \t]+%s)*" % (_WORD, _WORD))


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


def launcher_args(command):
    """Arguments if the command is exactly one launcher call, else None."""
    text = re.sub(r"[ \t]+2>(&1|/dev/null)$", "", command.strip())
    if not _SIMPLE.fullmatch(text):
        return None
    tokens = shlex.split(text)
    if not tokens or tokens[0] not in LAUNCHERS:
        return None
    return tokens[1:]


def changes(args):
    """False only if the launcher call certainly moves and deletes nothing."""
    if not args or args[0] in READ_ONLY:
        return False
    if args[0] == "quarantine":
        if "restore" in args:  # asks even with --dry-run
            return True
        if "purge" not in args:
            return False
    return "--dry-run" not in args


def load_config(ctx):
    try:
        return config.load(ctx, create=False)
    except config.ConfigError:
        # A broken file must not switch off a guard the user set to "always".
        try:
            with open(config.config_path(ctx), encoding="utf-8", errors="replace") as handle:
                always = '"always"' in handle.read()
        except OSError:
            always = True
        return dict(config.DEFAULTS, guard="always") if always else dict(config.DEFAULTS)


def decide(payload, ctx):
    """Return ("deny" or "ask", reason), or None for the normal permission flow."""
    tool = payload.get("tool_name")
    data = payload.get("tool_input") or {}
    session = payload.get("session_id")
    cwd = payload.get("cwd") or ctx.home
    analyzer = str(payload.get("agent_type") or "").endswith("mac-analyzer")
    command = data.get("command") or ""
    args = launcher_args(command) if tool in SHELL_TOOLS else None
    if args is not None or any(launcher in command for launcher in LAUNCHERS):
        mark(ctx, session)

    cfg = load_config(ctx)
    if not (analyzer or cfg.get("guard") == "always" or is_marked(ctx, session)):
        return None

    if tool in SHELL_TOOLS:
        if args is None:
            return "deny", ("in a cleanup session the shell only runs %s, alone. Give the "
                            "user any other command to run themselves." % LAUNCHERS[0])
        if not changes(args):
            return None
        if analyzer:
            return "deny", "mac-analyzer is read-only"
        return "ask", "this moves, restores or deletes files"

    deny = denylist.Denylist(ctx, cfg.get("extraDenylist") or [])
    path = data.get("file_path") or data.get("notebook_path") or data.get("path")
    if not path:
        if tool != "Grep":
            return None
        path = cwd
    path = os.path.normpath(os.path.join(cwd, os.path.expanduser(path)))
    kind = deny.touches(path)  # follows symlinks
    if kind == "secret":
        return "deny", "%s holds credentials; it is on the denylist" % path
    if tool == "Grep" and deny.holds_secret(path):
        return "deny", "searching %s would read credentials; pick a narrower folder" % path
    if tool in WRITE_TOOLS:
        if analyzer:
            return "deny", "mac-analyzer is read-only"
        if path == config.config_path(ctx):
            return "ask", "this changes what mac-cleanup protects and where it copies files"
        if kind:
            return "deny", "%s is on the denylist" % path
        return "ask", "a file is being written during a cleanup session"
    return None


def main():
    payload = json.load(sys.stdin)
    ctx = context()
    session = payload.get("session_id")
    if payload.get("hook_event_name") == "UserPromptSubmit":
        if str(payload.get("prompt", "")).lstrip().startswith("/mac-cleanup:"):
            mark(ctx, session)
        return 0
    try:
        verdict = decide(payload, ctx)
    except Exception as err:  # fail closed wherever the guard applies
        if is_marked(ctx, session) or "mac-analyzer" in str(payload.get("agent_type")):
            sys.stderr.write("mac-cleanup guard failed (%s); blocking.\n" % err)
            return 2
        return 0
    if verdict:
        json.dump({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": verdict[0],
            "permissionDecisionReason": "mac-cleanup guard: " + verdict[1]}}, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
