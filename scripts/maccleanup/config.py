"""User configuration at ~/.mac-cleanup/config.json."""

import copy
import json
import os

DEFAULTS = {
    "version": 1,
    "thresholds": {
        "staleDays": 60,
        "largeFileMB": 500,
        "duplicateMinMB": 1,
        "installerAgeDays": 14,
        "downloadsAgeDays": 90,
        "unusedAppDays": 180,
        "quarantineRetentionDays": 7,
    },
    # Empty means: auto-detect common code folders directly under home.
    "projectRoots": [],
    "personalRoots": ["~/Downloads", "~/Movies"],
    "extraDenylist": [],
    "nas": {
        "mountPath": None,
        "targets": {"ebooks": "ebooks", "mangas": "mangas", "3d": "3d"},
        "ssh": {"host": None, "remotePath": None},
    },
    "healthLogPath": None,
    "mole": "auto",
    "guard": "cleanup-sessions",
}

_COMMON_PROJECT_DIRS = (
    "projects", "Projects", "code", "Code", "dev", "Developer",
    "src", "repos", "workspace", "Sites", "git",
)


class ConfigError(Exception):
    pass


def config_path(ctx):
    return os.path.join(ctx.state_dir, "config.json")


def _merge(base, override):
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load(ctx, create=True):
    """Return the merged config, writing the defaults on first run if allowed."""
    path = config_path(ctx)
    try:
        with open(path, encoding="utf-8") as handle:
            user = json.load(handle)
    except FileNotFoundError:
        if create:
            os.makedirs(ctx.state_dir, mode=0o700, exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(DEFAULTS, handle, indent=2)
                handle.write("\n")
        return copy.deepcopy(DEFAULTS)
    except (OSError, ValueError) as err:
        # Never fall back to defaults: that would drop the user's extra denylist.
        raise ConfigError("cannot read %s: %s" % (path, err))
    if not isinstance(user, dict):
        raise ConfigError("%s must contain a JSON object" % path)
    merged = _merge(DEFAULTS, user)
    for value in merged["extraDenylist"]:
        # A relative entry would silently protect nothing.
        if not isinstance(value, str) or not (value == "~" or value.startswith(("~/", "/"))):
            raise ConfigError("extraDenylist entries must start with / or ~/, got %r" % value)
    return merged


def expand(ctx, value):
    if value == "~" or value.startswith("~/"):
        return os.path.normpath(ctx.home + value[1:])
    return os.path.normpath(value)


def project_roots(ctx, cfg):
    configured = [expand(ctx, p) for p in cfg["projectRoots"]]
    candidates = configured or [ctx.path(name) for name in _COMMON_PROJECT_DIRS]
    seen, roots = set(), []
    for path in candidates:
        if not os.path.isdir(path):
            continue
        stat = os.stat(path)
        # "projects" and "Projects" are one folder on a case-insensitive volume.
        if (stat.st_dev, stat.st_ino) not in seen:
            seen.add((stat.st_dev, stat.st_ino))
            roots.append(path)
    return roots


def personal_roots(ctx, cfg):
    return [p for p in (expand(ctx, r) for r in cfg["personalRoots"]) if os.path.isdir(p)]
