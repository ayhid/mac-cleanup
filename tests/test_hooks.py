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
            [sys.executable, "-E", "-B", script], input=json.dumps(payload).encode(),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=child, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.decode()

    def denied(self, command=None, tool="Bash", session="s1", **extra):
        tool_input = extra.pop("tool_input", {"command": command})
        payload = dict({"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": self.home,
                        "session_id": session, "tool_input": tool_input}, **extra)
        output = self.run_hook(GUARD, payload)
        if not output:
            return None
        decision = json.loads(output)["hookSpecificOutput"]
        self.assertEqual(decision["permissionDecision"], "deny")
        return decision["permissionDecisionReason"]

    def start_cleanup(self, session="s1"):
        self.run_hook(GUARD, {"hook_event_name": "UserPromptSubmit", "session_id": session,
                              "prompt": "/mac-cleanup:clean latest"})


class GuardTest(HookCase):
    def test_forbidden_rm_is_blocked_in_a_cleanup_session(self):
        self.start_cleanup()
        self.assertIn("rm", self.denied("rm -rf ~/Library/Caches/Yarn"))

    def test_normal_sessions_are_untouched(self):
        self.start_cleanup("other")
        self.assertIsNone(self.denied("rm -rf build"))

    def test_calling_the_script_also_starts_a_cleanup_session(self):
        self.assertIsNone(self.denied('"%s" show latest --json' % LAUNCHER))
        self.assertIsNotNone(self.denied("rm file"))

    def test_guard_always(self):
        self.make(".mac-cleanup/config.json", b'{"guard": "always"}')
        self.assertIsNotNone(self.denied("rm file"))

    def test_destructive_variants(self):
        self.start_cleanup()
        for command in (
            "rm file", "/bin/rm -f x", "\\rm x", "sudo ls", "cd /tmp && rm -r x",
            "ls | xargs rm", "env A=1 rm x", "bash -c 'rm -rf x'", "echo $(rm x)",
            "find . -name '*.log' -delete", "find . -exec rm {} \\;",
            "docker system prune -a", "docker system prune -af", "docker volume rm db",
            "brew cleanup", "mo clean", "git clean -fdx", "echo ok\nrm x",
            "python3 -c 'import shutil; shutil.rmtree(\"x\")'",
            '"%s" scan --dry-run && rm x' % LAUNCHER,
        ):
            self.assertIsNotNone(self.denied(command), command)

    def test_harmless_commands_pass(self):
        self.start_cleanup()
        for command in (
            "ls -la", "echo 'rm is blocked'", "grep -r sudo .", "brew cleanup -n",
            "mo clean --dry-run", "docker system df -v", "cat ~/Documents/notes.txt",
            '"%s" apply 20260101-000000 --entry e-0001' % LAUNCHER,
        ):
            self.assertIsNone(self.denied(command), command)

    def test_denylist_paths(self):
        self.start_cleanup()
        for command in ("cat ~/.ssh/id_ed25519", "mv ~/Documents/a /tmp/", "echo x > ~/Desktop/f",
                        "cp x $HOME/Pictures/", "ls ~/Library/Keychains"):
            self.assertIn("denylist", self.denied(command) or "", command)

    def test_bare_names_cd_and_xargs(self):
        self.start_cleanup()
        for command in ("mv Documents Trashcan", "cd ~/Desktop && mv notes gone",
                        "ls | xargs -I {} rm {}", "ls | xargs -n 1 rm"):
            self.assertIsNotNone(self.denied(command), command)

    def test_secrets_cannot_be_read_after_cd(self):
        self.start_cleanup()
        self.make(".ssh/id_ed25519")
        os.symlink(self.path(".ssh"), self.path("keys"))
        for command in ("cd ~/.ssh && cat id_ed25519", "cd .ssh; cat id_ed25519",
                        "pushd keys && head id_ed25519"):
            self.assertIsNotNone(self.denied(command), command)
        self.assertIsNotNone(self.denied("cat id_ed25519", cwd=self.path(".ssh")))

    def test_wrapper_options_do_not_hide_the_program(self):
        self.start_cleanup()
        for command in ("caffeinate -s rm file", "nice -n 5 rm file", "env -u HOME rm file",
                        "env -S 'rm file'", "xargs -s rm file", "timeout -k 5 10 rm file",
                        "time -p rm file"):
            self.assertIsNotNone(self.denied(command), command)
        for command in ("xargs -n 1 echo", "caffeinate -s make", "nice -n 5 ls"):
            self.assertIsNone(self.denied(command), command)

    def test_unlisted_wrapper_forms_fail_closed(self):
        self.start_cleanup()
        self.make(".ssh/id_ed25519")
        for command in ("env --unset HOME rm file", "env -iS 'rm file'",
                        "env --split-string='rm file'", "xargs --max-args 1 rm",
                        "env -C ~/.ssh cat id_ed25519", "env --chdir=.ssh cat id_ed25519",
                        "cd ~/.ss? && cat id_ed25519", "cd $SECRET && cat id_ed25519",
                        "cd - && cat id_ed25519", "nice env -u X sudo ls"):
            self.assertIsNotNone(self.denied(command), command)
        for command in ("cd $HOME/projects && ls", "env FOO=1 make test",
                        "if grep -q rm notes; then echo found; fi", "time ls -la"):
            self.assertIsNone(self.denied(command), command)

    def test_cd_behind_builtins_and_glued_options(self):
        self.start_cleanup()
        self.make(".ssh/id_ed25519")
        os.symlink(self.path(".ssh"), self.path("keys"))
        for command in ("command cd keys && cat id_ed25519", "builtin cd keys; cat id_ed25519",
                        "env -Srm file", "env -iC~/.ssh cat id_ed25519",
                        "grep -f~/.ssh/id_ed25519 notes", "tool --key=keys/../.ssh/id_ed25519"):
            self.assertIsNotNone(self.denied(command), command)

    def test_glued_paths_decoy_cd_and_short_env_options(self):
        self.start_cleanup()
        self.make(".ssh/id_ed25519")
        os.symlink(self.path(".ssh"), self.path("keys"))
        os.makedirs(self.path("Desktop"))
        for command in ("grep -fkeys/id_ed25519 notes", "grep -f.ssh/id_ed25519 notes",
                        "cd ~/Desktop && nice echo cd /tmp && mv notes gone",
                        "env --split=rm file", "env --ch=.ssh cat id_ed25519",
                        "genv rm file", "genv -Srm file", "gnice rm file"):
            self.assertIsNotNone(self.denied(command), command)
        for command in ("ls -la", "grep -rn TODO src", "command cd /tmp && ls"):
            self.assertIsNone(self.denied(command), command)

    def test_file_tools(self):
        self.start_cleanup()
        self.assertIsNotNone(self.denied(tool="Read", tool_input={"file_path": "~/.ssh/config"}))
        plan_file = self.path(".mac-cleanup", "plans", "x.json")
        self.assertIsNotNone(self.denied(tool="Write", tool_input={"file_path": plan_file}))
        cfg = self.path(".mac-cleanup", "config.json")
        self.assertIsNone(self.denied(tool="Edit", tool_input={"file_path": cfg}))

    def test_symlink_to_secrets_cannot_be_read(self):
        self.start_cleanup()
        self.make(".ssh/id_ed25519")
        os.symlink(self.path(".ssh", "id_ed25519"), self.path("innocent.txt"))
        self.assertIsNotNone(
            self.denied(tool="Read", tool_input={"file_path": self.path("innocent.txt")}))

    def test_link_in_a_protected_folder_cannot_reach_secrets(self):
        self.start_cleanup()
        self.make(".ssh/id_ed25519")
        os.makedirs(self.path("Documents"))
        os.symlink(self.path(".ssh", "id_ed25519"), self.path("Documents", "key"))
        self.assertIsNotNone(
            self.denied(tool="Read", tool_input={"file_path": self.path("Documents", "key")}))

    def test_analyzer_is_read_only(self):
        kind = {"agent_type": "mac-cleanup:mac-analyzer"}
        self.assertIsNone(self.denied('"%s" show latest --json' % LAUNCHER, **kind))
        self.assertIsNone(self.denied('"%s" quarantine list 2>&1' % LAUNCHER, **kind))
        for command in ('"%s" apply latest --group dev:safe' % LAUNCHER,
                        '"%s" quarantine purge' % LAUNCHER, "ls", "du -sh ~"):
            self.assertIsNotNone(self.denied(command, **kind), command)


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
