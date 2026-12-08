"""PostToolUse: record each call that changed something through the plugin.

apply.py writes one line per file; this adds which tool call asked for it.
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

from guard import context, launcher_args  # noqa: E402
from maccleanup import actionlog  # noqa: E402


def main():
    payload = json.load(sys.stdin)
    command = (payload.get("tool_input") or {}).get("command") or ""
    args = launcher_args(command)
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
