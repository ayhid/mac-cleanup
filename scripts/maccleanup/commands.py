"""Irreversible commands a plan may name. Argument vectors are built only here."""

import re

_DOCKER_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,254}$")
_UUID = re.compile(r"^[0-9A-Fa-f]{8}(-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}$")

# name -> (fixed argv, pattern for the single extra argument or None)
COMMANDS = {
    "brew-cleanup": (["brew", "cleanup"], None),
    "docker-prune-images": (["docker", "image", "prune", "-f"], None),
    "docker-prune-builder": (["docker", "builder", "prune", "-f"], None),
    "docker-rm-container": (["docker", "container", "rm"], _DOCKER_ID),
    "docker-rm-volume": (["docker", "volume", "rm"], _DOCKER_ID),
    "simctl-delete-unavailable": (["xcrun", "simctl", "delete", "unavailable"], None),
    "simctl-runtime-delete": (["xcrun", "simctl", "runtime", "delete"], _UUID),
}


# These can hold data, so a group approval is never enough, whatever the plan says.
ONE_BY_ONE = ("docker-rm-volume",)


def docker_daemon(ctx):
    """Identifier of the daemon docker talks to right now, or None."""
    code, out, _ = ctx.runner.run(["docker", "info", "--format", "{{.ID}}"], timeout=60)
    return out.strip() or None if code == 0 else None


def argv_for(command):
    """Return the argv for a plan command, or raise ValueError."""
    name = (command or {}).get("name")
    args = (command or {}).get("args") or []
    if name not in COMMANDS:
        raise ValueError("unknown command: %r" % name)
    base, pattern = COMMANDS[name]
    if len(args) != (1 if pattern else 0):
        raise ValueError("wrong number of arguments for %s" % name)
    if pattern and not (isinstance(args[0], str) and pattern.match(args[0])):
        raise ValueError("invalid argument for %s: %r" % (name, args[0]))
    return base + list(args)
