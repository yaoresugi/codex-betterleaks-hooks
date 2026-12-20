import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4
import unittest
from unittest.mock import patch

import guard
import setup_hooks

PROMPT = {"hook_event_name": "UserPromptSubmit", "prompt": "通常文"}
BINARY = Path(sys.executable)


def scan(event):
    return guard.inspect_event(json.dumps(event).encode(), BINARY)


class GuardTests(unittest.TestCase):
    def test_allow_and_process_boundary(self):
        with patch("guard.subprocess.run") as run:
            run.return_value.returncode = 0
            self.assertIsNone(scan(PROMPT))
            args, opts = run.call_args
            self.assertEqual(args[0], [str(BINARY), "stdin", "--redact", "--exit-code=10",
                                       "--no-allow-signatures", "--validate=false", "--analyze=false"])
            self.assertEqual(opts["input"], "通常文".encode())
            self.assertFalse(opts["shell"])
            self.assertLessEqual(set(opts["env"]), {"SystemRoot"})
            self.assertEqual(opts["stdout"], subprocess.DEVNULL)
            self.assertEqual(opts["stderr"], subprocess.DEVNULL)

    def test_decisions(self):
        with patch("guard.subprocess.run") as run:
            for code in (10, 1, 2, 127, -9):
                with self.subTest(code=code):
                    run.return_value.returncode = code
                    self.assertEqual(scan(PROMPT), guard.DETECTED if code == 10 else guard.FAILED)

    def test_tool_response(self):
        with patch("guard.subprocess.run") as run:
            run.return_value.returncode = 10
            for data in ("line1\nline2", {"output": "line1\nline2"},
                         [{"content": [{"text": "line1\nline2"}]}]):
                event = {"hook_event_name": "PostToolUse", "tool_response": data,
                         "tool_input": {"command": "ignored command"}}
                self.assertEqual(scan(event), guard.DETECTED)
                content = run.call_args.kwargs["input"]
                self.assertIn(b"line1\nline2", content)
                self.assertNotIn(b"ignored command", content)

    def test_failed_process(self):
        for err in (FileNotFoundError(), PermissionError(), subprocess.TimeoutExpired("cmd", 5)):
            with patch("guard.subprocess.run", side_effect=err):
                self.assertEqual(scan(PROMPT), guard.FAILED)

    def test_reject_bad_input_before_scan(self):
        with patch("guard.subprocess.run") as run:
            for raw in (b"{}", b"{bad", b"\xff", b"x" * (guard.LIMIT + 1)):
                self.assertEqual(guard.inspect_event(raw, BINARY), guard.FAILED)
            for event in (dict(PROMPT, prompt=0), dict(PROMPT, prompt="a\0b"),
                          {"hook_event_name": "PostToolUse", "tool_response": None}):
                self.assertEqual(scan(event), guard.FAILED)
            self.assertEqual(guard.inspect_event(json.dumps(PROMPT).encode(), "relative"), guard.FAILED)
            run.assert_not_called()

    def test_actual_hook_error_contains_no_input(self):
        raw = json.dumps(dict(PROMPT, prompt="SECRET_SENTINEL")).encode()
        missing = Path.cwd() / uuid4().hex / "missing"
        cmd = [sys.executable, "-I", str(Path(guard.__file__)), str(missing)]
        result = subprocess.run(cmd, input=raw, capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout), {"decision": "block", "reason": guard.FAILED})
        self.assertEqual(result.stderr, b"")

    def test_config_and_no_overwrite(self):
        settings = setup_hooks.config(BINARY)
        hooks = settings["hooks"]
        self.assertEqual(set(hooks), {"UserPromptSubmit", "PostToolUse"})
        self.assertEqual(hooks["PostToolUse"][0]["matcher"], "^Bash$")
        for groups in hooks.values():
            handler = groups[0]["hooks"][0]
            self.assertGreater(handler["timeout"], 5)
            self.assertFalse(handler.get("async", False))
            self.assertIn("guard.py", handler["command"])
        tmp = Path.cwd() / (".test-" + uuid4().hex)
        tmp.mkdir()
        self.addCleanup(tmp.rmdir)
        file = setup_hooks.install(tmp, settings)
        self.addCleanup(file.parent.rmdir)
        self.addCleanup(file.unlink)
        with self.assertRaises(FileExistsError):
            setup_hooks.install(tmp, {})
        self.assertEqual(json.loads(file.read_text()), settings)

    def test_setup_rejects_scanner_that_always_passes(self):
        with patch("setup_hooks.inspect_event", return_value=None):
            with self.assertRaises(ValueError):
                setup_hooks.smoke_test(BINARY)

    @unittest.skipUnless(os.name == "nt", "Windows PowerShell only")
    def test_powershell_runs_generated_hook_with_spaces(self):
        # Windows normalizes the extra component before launching Python.
        python = BINARY.parent / "path with spaces" / ".." / BINARY.name
        with tempfile.TemporaryDirectory(prefix="hook test ") as tmp:
            probe = Path(tmp) / "guard.py"
            probe.write_text("import json, sys\nprint(json.dumps(sys.argv))\n", encoding="utf-8")
            scanner = Path(tmp) / "scanner's $file.exe"
            with patch("setup_hooks.sys.executable", str(python)), \
                    patch("setup_hooks.__file__", str(probe)):
                hooks = setup_hooks.config(scanner)["hooks"]
            command = hooks["UserPromptSubmit"][0]["hooks"][0]["command"]
            shell = shutil.which("pwsh.exe") or "powershell.exe"
            result = subprocess.run([shell, "-NoProfile", "-Command", command],
                                    capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [str(probe.resolve()), str(scanner)])

    def test_install_rejects_redirected_config_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp).resolve()
            other = project / "other"
            other.mkdir()
            link = project / ".codex"
            if os.name == "nt":
                subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(other)],
                               check=True, capture_output=True)
            else:
                link.symlink_to(other, target_is_directory=True)
            with self.assertRaises(ValueError):
                setup_hooks.install(project, {})
            self.assertFalse((other / "hooks.json").exists())

    def test_install_rejects_codex_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            home = project / ".codex"
            with patch.dict(os.environ, CODEX_HOME=str(home)):
                with self.assertRaises(ValueError):
                    setup_hooks.install(project, {})
            self.assertFalse(home.exists())


if __name__ == "__main__":
    unittest.main()
