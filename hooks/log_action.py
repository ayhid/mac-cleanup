"""PostToolUse: record each call that changed something through the plugin.

apply.py writes one line per file; this adds which tool call asked for it.
"""

import json
import sys

from guard import context, launcher_args
from maccleanup import actionlog


def main():
    payload = json.load(sys.stdin)
    command = (payload.get("tool_input") or {}).get("command") or ""
    args = launcher_args(command, payload.get("cwd") or ".")
    if not args or "--dry-run" in args:
        return 0
    changed = args[0] == "apply" or (
        args[0] == "quarantine" and any(a in ("restore", "purge") for a in args))
    if changed:
        plan_id = args[1] if args[0] == "apply" and len(args) > 1 else None
        actionlog.append(context(), "tool-call", None, None, plan_id, args=args,
                         sessionId=payload.get("session_id"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
