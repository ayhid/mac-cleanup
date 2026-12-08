"""Append-only JSONL action log, flushed to disk before returning."""

import json
import os
import time


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def log_path(ctx):
    return os.path.join(ctx.state_dir, "log.jsonl")


def append(ctx, action, path=None, size=None, plan_id=None, **extra):
    os.makedirs(ctx.state_dir, mode=0o700, exist_ok=True)
    record = {"ts": now_iso(), "action": action, "path": path, "sizeBytes": size, "planId": plan_id}
    record.update(extra)
    line = (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8", "surrogateescape")
    fd = os.open(log_path(ctx), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, line)
        os.fsync(fd)
    finally:
        os.close(fd)
