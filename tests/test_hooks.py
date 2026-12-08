"""Run the real hook scripts the way Claude Code does: JSON on stdin."""

import json
import os
import subprocess
import sys
import unittest

from helpers import ROOT, FixtureCase

GUARD = os.path.join(ROOT, "hooks", "guard.py")
LOGGER = os.path.join(ROOT, "hooks", "log_action.py")
LAUNCHER = os.path.join(ROOT, "scripts", "mac-cleanup")


class HookCase(FixtureCase):
    def run_hook(self, script, payload):
        child = dict(os.environ, HOME=self.home)
        proc = subprocess.run(
            [sys.executable, "-I", "-B", script], input=json.dumps(payload).encode(),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=child, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.decode()

    def verdict(self, command=None, tool="Bash", session="s1", **extra):
        tool_input = extra.pop("tool_input", {"command": command})
        payload = dict({"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": self.home,
                        "session_id": session, "tool_input": tool_input}, **extra)
        output = self.run_hook(GUARD, payload)
        if not output:
            return None
        return json.loads(output)["hookSpecificOutput"]["permissionDecision"]

    def read_file(self, path, **extra):
        return self.verdict(tool="Read", tool_input={"file_path": path}, **extra)

    def start_cleanup(self, session="s1"):
        self.run_hook(GUARD, {"hook_event_name": "UserPromptSubmit", "session_id": session,
                              "prompt": "/mac-cleanup:clean latest"})


def run(args):
    return '"%s" %s' % (LAUNCHER, args)


class GuardTest(HookCase):
    def test_only_the_plugin_script_runs(self):
        self.start_cleanup()
        for command in (
            "rm -rf ~/Library/Caches/Yarn", "ls", "cat notes", "gtime rm x", "env -S 'rm x'",
            run("show latest; rm x"), run("show latest && rm x"), run("show latest\nrm x"),
            run("show latest | sh"), run("show latest > ~/.zshrc"), run("show $(rm x)"),
            run('show "$(rm x)"'), run("show `rm x`"), run("show =(rm x)"),
            run("show *(e:'rm x':)"), run("show ${X:-y}"), "PATH=/tmp " + run("show latest"),
            "bash " + run("show latest"), "/tmp/mac-cleanup show latest",
            "scripts/mac-cleanup show latest",
        ):
            self.assertEqual(self.verdict(command), "deny", command)

    def test_a_link_to_the_script_is_not_the_script(self):
        self.start_cleanup()
        os.symlink(LAUNCHER, self.path("mac-cleanup"))
        self.assertEqual(self.verdict('"%s" show latest' % self.path("mac-cleanup")), "deny")

    def test_reading_commands_pass(self):
        self.start_cleanup()
        for args in ("env --json", "scan dev --json", "show latest --category dev --limit 5",
                     "report --json", "quarantine list 2>&1", "quarantine",
                     "apply latest --group dev:safe --dry-run", "quarantine purge --dry-run"):
            self.assertIsNone(self.verdict(run(args)), args)

    def test_changes_need_the_user(self):
        for args in ("apply latest --group dev:safe", "apply latest --entry=--dry-run",
                     "quarantine purge", "quarantine --json restore x", "quarantine restore x --dry-run",
                     "something-new"):
            self.assertEqual(self.verdict(run(args)), "ask", args)

    def test_monitor_is_a_shell_too(self):
        self.start_cleanup()
        self.assertEqual(self.verdict("tail -f log", tool="Monitor"), "deny")

    def test_normal_sessions_are_untouched(self):
        self.start_cleanup("other")
        self.assertIsNone(self.verdict("rm -rf build"))

    def test_calling_the_script_starts_a_cleanup_session(self):
        self.assertIsNone(self.verdict(run("show latest --json")))
        self.assertEqual(self.verdict("ls"), "deny")

    def test_guard_always_survives_a_broken_config(self):
        self.make(".mac-cleanup/config.json", b'{"guard": "always"')
        self.assertEqual(self.verdict("ls"), "deny")

    def test_broken_config_alone_does_not_lock_every_session(self):
        self.make(".mac-cleanup/config.json", b"{oops")
        self.assertIsNone(self.verdict("ls"))

    def test_writes(self):
        self.start_cleanup()

        def write(path, **extra):
            return self.verdict(tool="Write", tool_input={"file_path": path}, **extra)

        self.assertEqual(write(self.path(".mac-cleanup", "plans", "x.json")), "deny")
        self.assertEqual(write(self.path("Documents", "a")), "deny")
        self.assertEqual(write(self.path(".mac-cleanup", "config.json")), "ask")
        self.assertEqual(write(self.path(".zshrc")), "ask")
        self.assertEqual(write(os.path.join(ROOT, "hooks", "guard.py")), "ask")

    def test_secrets_cannot_be_read_or_searched(self):
        self.start_cleanup()
        self.make(".ssh/id_ed25519")
        self.make("code/a.txt")
        os.makedirs(self.path("Documents"))
        os.symlink(self.path(".ssh", "id_ed25519"), self.path("innocent.txt"))
        os.symlink(self.path(".ssh", "id_ed25519"), self.path("Documents", "key"))
        for path in ("~/.ssh/config", self.path("innocent.txt"), self.path("Documents", "key")):
            self.assertEqual(self.read_file(path), "deny", path)
        for tool_input in ({"pattern": "KEY"}, {"pattern": "KEY", "path": self.home},
                           {"pattern": "KEY", "path": "/"}):
            self.assertEqual(self.verdict(tool="Grep", tool_input=tool_input), "deny")
        support = self.path("Library", "Application Support")
        os.makedirs(os.path.join(support, "1Password"))
        self.assertEqual(self.verdict(tool="Grep", tool_input={"path": support}), "deny")
        self.assertIsNone(self.verdict(tool="Grep", tool_input={"path": self.path("code")}))
        self.assertIsNone(self.read_file(self.path("code", "a.txt")))

    def test_analyzer_is_read_only(self):
        kind = {"agent_type": "mac-cleanup:mac-analyzer"}
        self.assertIsNone(self.verdict(run("show latest --json"), **kind))
        self.assertIsNone(self.verdict(run("quarantine list 2>&1"), **kind))
        for command in (run("apply latest --group dev:safe"), run("quarantine purge"), "du -sh ~"):
            self.assertEqual(self.verdict(command, **kind), "deny", command)


class LogHookTest(HookCase):
    def log_lines(self):
        path = self.path(".mac-cleanup", "log.jsonl")
        if not os.path.exists(path):
            return []
        with open(path) as handle:
            return [json.loads(line) for line in handle]

    def post(self, command):
        self.run_hook(LOGGER, {"hook_event_name": "PostToolUse", "tool_name": "Bash",
                               "session_id": "s1", "cwd": self.home,
                               "tool_input": {"command": command}})

    def test_only_changing_calls_are_logged(self):
        self.post('"%s" show latest' % LAUNCHER)
        self.post('"%s" apply 20260101-000000 --entry e-0001 --dry-run' % LAUNCHER)
        self.assertEqual(self.log_lines(), [])
        self.post('"%s" apply 20260101-000000 --entry e-0001' % LAUNCHER)
        self.assertEqual(self.log_lines()[0]["planId"], "20260101-000000")


if __name__ == "__main__":
    unittest.main()
