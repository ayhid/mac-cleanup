"""Command line: env, config, scan, show, apply, report, quarantine."""

import argparse
import json
import sys

from . import apply as apply_mod
from . import config as config_mod
from . import env as env_mod
from . import plan as plan_mod
from . import quarantine, scanners, sizes
from .scanners import health


def _parser():
    parser = argparse.ArgumentParser(prog="mac-cleanup")
    sub = parser.add_subparsers(dest="cmd", required=True)

    def add(name, **kwargs):
        child = sub.add_parser(name, **kwargs)
        child.add_argument("--json", action="store_true", help="machine-readable output")
        return child

    add("env")
    add("config")
    scan = add("scan", help="write a plan; changes nothing else")
    scan.add_argument("category", nargs="?", choices=plan_mod.CATEGORIES + ("all",))
    scan.add_argument("--scanner", choices=scanners.NAMES)
    scan.add_argument("--dry-run", action="store_true", help="write no plan and no config")
    show = add("show")
    show.add_argument("plan_id")
    show.add_argument("--category", choices=plan_mod.CATEGORIES)
    show.add_argument("--tier", choices=plan_mod.TIERS)
    show.add_argument("--summary", action="store_true", help="group instead of listing")
    show.add_argument("--limit", type=int, default=0, help="largest N entries")
    run = add("apply", help="act on approved entries of a plan")
    run.add_argument("plan_id")
    run.add_argument("--entry", action="append", default=[], help="entry id, repeatable")
    run.add_argument("--group", action="append", default=[], help="category:safe or category:review")
    run.add_argument("--confirm-irreversible", action="store_true")
    run.add_argument("--dry-run", action="store_true")
    report = add("report")
    report.add_argument("--dry-run", action="store_true", help="do not record this run")
    q = add("quarantine")
    q.add_argument("operation", choices=("list", "restore", "purge"), nargs="?", default="list")
    q.add_argument("batch_id", nargs="?")
    q.add_argument("--entry", action="append", default=[])
    q.add_argument("--dry-run", action="store_true")
    return parser


def _emit(data):
    json.dump(data, sys.stdout, indent=2)
    sys.stdout.write("\n")


def header(ctx):
    return "arch %s | macOS %s | Homebrew %s" % (ctx.arch, ctx.macos, ctx.brew_prefix or "none")


def summary_table(plan):
    lines = ["%-10s %-9s %6s %12s" % ("category", "tier", "items", "size")]
    for row in plan["totals"]:
        lines.append("%-10s %-9s %6d %12s" % (
            row["category"], row["tier"], row["count"], sizes.human(row["sizeBytes"])))
    freeable = sum(r["sizeBytes"] for r in plan["totals"] if r["tier"] != "report")
    lines.append("Reclaimable if all approved: %s (report-only rows excluded)" % sizes.human(freeable))
    for status in plan["scanners"]:
        if status["status"] != "ok" or status["reason"]:
            lines.append("  %s %s: %s" % (status["name"], status["status"], status["reason"]))
    return "\n".join(lines)


def _scan(ctx, args):
    cfg = config_mod.load(ctx, create=not args.dry_run)
    category = None if args.category == "all" else args.category
    entries, statuses = scanners.run(
        ctx, cfg, category=category, only=args.scanner,
        progress=lambda line: print(line, file=sys.stderr, flush=True))
    plan = plan_mod.build(ctx, entries, statuses)
    path = None if args.dry_run else plan_mod.save(ctx, plan)
    if args.json and args.dry_run:
        _emit(plan)
    elif args.json:
        # The full plan is on disk; keep stdout small enough to read.
        _emit({"planId": plan["planId"], "planPath": path, "env": plan["env"],
               "totals": plan["totals"], "scanners": plan["scanners"]})
    else:
        print(header(ctx))
        print(summary_table(plan))
        print("Plan: %s" % (path or "not written (dry run)"))


def _show(ctx, args):
    plan = plan_mod.load(ctx, args.plan_id)
    entries = [e for e in plan["entries"]
               if (not args.category or e["category"] == args.category)
               and (not args.tier or e["tier"] == args.tier)]
    if args.summary:
        groups = plan_mod.summarize(entries)
        if args.json:
            _emit({"planId": plan["planId"], "env": plan["env"], "totals": plan["totals"],
                   "scanners": plan["scanners"], "groups": groups})
        else:
            for g in groups:
                print("%-8s %-8s %-26s %5d %10s %s" % (
                    g["category"], g["tier"], g["kind"], g["count"],
                    sizes.human(g["sizeBytes"]), g["section"] or ""))
        return
    if args.limit:
        entries = sorted(entries, key=lambda e: -e["sizeBytes"])[:args.limit]
    if args.json:
        _emit({"planId": plan["planId"], "env": plan["env"], "totals": plan["totals"],
               "scanners": plan["scanners"], "entries": entries})
        return
    print(summary_table(plan))
    for e in entries:
        what = e["path"] or e["command"]["name"] if (e["path"] or e["command"]) else e["kind"]
        print("%s %-9s %10s  %s  (%s)" % (
            e["id"], e["tier"], sizes.human(e["sizeBytes"]), what, e["reason"]))


def _apply(ctx, args):
    cfg = config_mod.load(ctx)
    plan = plan_mod.load(ctx, args.plan_id)
    result = apply_mod.apply(ctx, cfg, plan, args.entry, args.group,
                             args.confirm_irreversible, args.dry_run)
    if args.json:
        _emit(result)
        return
    for r in result["results"]:
        print("%s %-18s %s %s" % (r["id"], r["status"], r["path"] or r["kind"], r.get("reason", "")))
    if result["batchId"]:
        days = cfg["thresholds"]["quarantineRetentionDays"]
        print("Quarantine batch %s. Space is freed when you purge it, after %d days."
              % (result["batchId"], days))


def _report(ctx, args):
    cfg = config_mod.load(ctx, create=not args.dry_run)
    data = health.report(ctx, cfg, record=not args.dry_run)
    if args.json:
        _emit(data)
        return
    print(header(ctx))
    disk = data["disk"]
    if disk:
        print("Disk: %s used of %s, %s free, %s purgeable" % tuple(
            sizes.human(disk[k]) if k in disk else "unknown"
            for k in ("usedBytes", "containerBytes", "freeBytes", "purgeableBytes")))
    if data["trend"]:
        print("Growth since %s: %+.1f GB" % (data["trend"]["since"],
                                             data["trend"]["growthBytes"] / 1e9))
    snaps = data["snapshots"]
    print("Local snapshots: %s" % ("unknown" if snaps is None else len(snaps)))
    logins = data["loginItems"]
    print("Login items: %s" % ("not readable" if logins is None else ", ".join(logins) or "none"))
    print("Background items outside Apple's (review only):")
    for item in data["launchItems"]:
        print("  %s%s" % (item["label"], "  [program missing]" if item["programMissing"] else ""))


def _quarantine(ctx, args):
    cfg = config_mod.load(ctx)
    days = cfg["thresholds"]["quarantineRetentionDays"]
    if args.operation == "list":
        data = quarantine.listing(ctx, days)
    elif args.operation == "restore":
        if not args.batch_id:
            raise quarantine.QuarantineError("restore needs a batch id")
        data = quarantine.restore(ctx, args.batch_id, args.entry, cfg["extraDenylist"],
                                  args.dry_run)
    else:
        data = quarantine.purge(ctx, days, args.batch_id, args.dry_run)
    if args.json:
        _emit(data)
        return
    if not data:
        print("Nothing to %s." % args.operation)
    for row in data:
        if args.operation == "list" and "error" not in row:
            print("%s  %s  %d items  purgeable on %s" % (
                row["batchId"], sizes.human(row["sizeBytes"]), len(row["items"]),
                row["purgeableOn"]))
        else:
            print("  ".join("%s=%s" % pair for pair in row.items()))


def main(argv):
    args = _parser().parse_args(argv)
    try:
        ctx = env_mod.detect()
        if args.cmd == "env":
            _emit(ctx.describe()) if args.json else print(header(ctx))
        elif args.cmd == "config":
            cfg = config_mod.load(ctx)
            _emit(cfg) if args.json else print(config_mod.config_path(ctx))
        else:
            {"scan": _scan, "show": _show, "apply": _apply, "report": _report,
             "quarantine": _quarantine}[args.cmd](ctx, args)
    except (config_mod.ConfigError, plan_mod.PlanError, apply_mod.ApplyError,
            quarantine.QuarantineError) as err:
        print("mac-cleanup: %s" % err, file=sys.stderr)
        return 1
    return 0
