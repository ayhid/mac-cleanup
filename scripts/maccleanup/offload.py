"""Copy a media file to the NAS and verify it. The caller quarantines the original."""

import os
import shlex
import shutil

from . import actionlog, sizes
from . import config as config_mod


class OffloadError(Exception):
    pass


def is_mounted(ctx, path):
    """True only for a folder on a different volume than home.

    An unmounted share can leave an ordinary empty folder behind in /Volumes;
    copying there would "offload" onto the same disk.
    """
    try:
        return os.path.isdir(path) and os.stat(path).st_dev != os.stat(ctx.home).st_dev
    except OSError:
        return False


def _target(mount, relative):
    target = os.path.normpath(os.path.join(mount, relative))
    if not target.startswith(mount.rstrip("/") + "/"):
        raise OffloadError("target escapes the NAS folder")
    return target


def _free_name(target, digest):
    """Return (path, already_copied), never overwriting different content."""
    stem, ext = os.path.splitext(target)
    candidate, number = target, 1
    while os.path.lexists(candidate):
        # A link is never "already copied": it may point back at the original.
        if (os.path.isfile(candidate) and not os.path.islink(candidate)
                and sizes.sha256(candidate) == digest):
            return candidate, True
        number += 1
        candidate = "%s-%d%s" % (stem, number, ext)
    return candidate, False


def _verify_over_ssh(ctx, ssh, relative, digest):
    remote = ssh["remotePath"].rstrip("/") + "/" + relative
    for tool in ("sha256sum", "shasum -a 256"):
        code, out, err = ctx.runner.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "--", ssh["host"],
             "%s -- %s" % (tool, shlex.quote(remote))], timeout=3600)
        if code == 0 and out.split():
            if out.split()[0] != digest:
                raise OffloadError("hash on the NAS does not match")
            return
        if code != 127:
            break
    raise OffloadError("server-side check failed: %s" % err.strip()[:160])


def copy_verified(ctx, cfg, entry, plan_id, mounted=is_mounted):
    """Return the NAS path of a copy that is proven identical to the source."""
    nas = cfg["nas"]
    if not nas.get("mountPath"):
        raise OffloadError("no NAS configured")
    mount = config_mod.expand(ctx, nas["mountPath"])
    if not mounted(ctx, mount):
        raise OffloadError("NAS is not mounted at %s" % mount)
    ssh = nas.get("ssh") or {}
    if bool(ssh.get("host")) != bool(ssh.get("remotePath")):
        raise OffloadError("nas.ssh needs both host and remotePath, or neither")
    source = entry["path"]
    before = os.lstat(source)
    if sizes.is_dataless(before):
        raise OffloadError("file is only in the cloud; not downloaded")
    if shutil.disk_usage(mount).free < before.st_size + 10**8:
        raise OffloadError("not enough free space on the NAS")
    digest = sizes.sha256(source)
    target = _target(mount, entry["meta"]["target"])
    # Folders on a share can be links that lead back onto this Mac.
    if not os.path.realpath(os.path.dirname(target)).startswith(
            os.path.realpath(mount).rstrip("/") + "/"):
        raise OffloadError("target folder leads outside the NAS")
    target, copied = _free_name(target, digest)
    if not copied:
        part = target + ".part"
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            if os.path.lexists(part):
                os.unlink(part)  # removes a planted link itself, not what it points to
            fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
            with open(source, "rb") as src, os.fdopen(fd, "wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
                dst.flush()
                os.fsync(dst.fileno())
            if sizes.sha256(part) != digest:
                raise OffloadError("copy does not match the original")
            os.rename(part, target)
        except OSError as err:
            raise OffloadError("copy failed: %s" % err.strerror)
        finally:
            if os.path.lexists(part):
                os.unlink(part)
    checked = bool(ssh.get("host"))
    if checked:
        _verify_over_ssh(ctx, ssh, os.path.relpath(target, mount), digest)
    after = os.lstat(source)
    if (after.st_size, after.st_mtime) != (before.st_size, before.st_mtime):
        raise OffloadError("file changed while it was being copied")
    actionlog.append(ctx, "offload-verified", source, before.st_size, plan_id,
                     target=target, sha256=digest, serverChecked=checked)
    return target
