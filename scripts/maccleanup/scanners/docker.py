"""Docker leftovers, and Docker Desktop's disk image size against real usage."""

import json
import os

from .. import commands, plan, sizes
from .common import Skip, parse_size

RAW = "Library/Containers/com.docker.docker/Data/vms/0/data/Docker.raw"
SHRINK = (
    "Not removed by this tool. To shrink it: apply the Docker entries, then run "
    "`docker run --privileged --pid=host docker/desktop-reclaim-space` or restart "
    "Docker Desktop. Lowering the disk limit in Settings > Resources recreates the "
    "image and erases every image, container and volume."
)


def _command(found, kind, tier, size, reason, name, args=(), meta=None):
    found.append(plan.entry("dev", kind, tier, size, reason,
                            command={"name": name, "args": list(args)}, meta=meta))


def _usage_entries(data):
    found = []
    dangling = [i for i in data.get("Images") or []
                if i.get("Repository") == "<none>" and str(i.get("Containers", "0")) == "0"]
    if dangling:
        _command(found, "docker-dangling-images", "review",
                 sum(parse_size(i.get("UniqueSize") or i.get("Size")) for i in dangling),
                 "%d untagged images used by no container" % len(dangling), "docker-prune-images")
    for box in data.get("Containers") or []:
        if box.get("State") in ("exited", "dead", "created"):
            _command(found, "docker-stopped-container", "review", parse_size(box.get("Size")),
                     "Stopped container (%s)" % box.get("Status", box.get("State")),
                     "docker-rm-container", [box["ID"]], meta={"name": box.get("Names")})
    for volume in data.get("Volumes") or []:
        if str(volume.get("Links")) == "0":
            _command(found, "docker-unused-volume", "personal", parse_size(volume.get("Size")),
                     "Volume used by no container; may hold database data",
                     "docker-rm-volume", [volume["Name"]])
    idle = [c for c in data.get("BuildCache") or [] if str(c.get("InUse")).lower() != "true"]
    size = sum(parse_size(c.get("Size")) for c in idle)
    if size:
        _command(found, "docker-build-cache", "review", size, "Build cache not in use",
                 "docker-prune-builder")
    return found


def _usage_total(data):
    total = sum(parse_size(i.get("UniqueSize") or i.get("Size")) for i in data.get("Images") or [])
    for key in ("Containers", "Volumes", "BuildCache"):
        total += sum(parse_size(x.get("Size")) for x in data.get(key) or [])
    return total


def scan(shared):
    ctx = shared.ctx
    found, data, problem = [], None, "Docker is not installed"
    if ctx.runner.which("docker"):
        code, out, err = ctx.runner.run(
            ["docker", "system", "df", "-v", "--format", "{{json .}}"], timeout=180)
        if code == 0:
            data = json.loads(out)
            found = _usage_entries(data)
            daemon = commands.docker_daemon(ctx)
            for entry in found:
                entry["meta"]["daemonId"] = daemon
        else:
            problem = "Docker daemon not reachable: %s" % err.strip()[:160]
    raw = ctx.path(RAW)
    if os.path.isfile(raw):
        st = os.stat(raw)
        usage = _usage_total(data) if data else None
        detail = "%s on disk (%s nominal)" % (
            sizes.human(sizes.allocated(st)), sizes.human(st.st_size))
        if usage is not None:
            detail += ", Docker reports %s of data" % sizes.human(usage)
        found.append(plan.entry(
            "dev", "docker-disk-image", "report", sizes.allocated(st), detail + ". " + SHRINK,
            path=raw, meta={"nominalBytes": st.st_size, "dockerUsageBytes": usage}))
    if data is None:
        if not found:
            raise Skip(problem)
        shared.notes["docker"] = problem
    return found
