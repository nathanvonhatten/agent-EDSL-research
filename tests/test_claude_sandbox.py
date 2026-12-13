import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from leakcap import claude_sandbox  # noqa: E402


@unittest.skipUnless(sys.platform == "darwin", "sandbox-exec is macOS only")
class ClaudeSandbox(unittest.TestCase):
    def test_only_test_files_are_readable(self):
        with tempfile.TemporaryDirectory() as d:
            user = Path(d).resolve() / "user"
            repo, out = user / "Dev/work/x/inventory", user / "Dev/project/lab/run"
            repo.mkdir(parents=True), out.mkdir(parents=True)
            private = [user / p for p in (".zsh_history", ".ssh/id_ed25519", ".claude.json", ".claude/settings.json",
                                          ".claude/projects/-other/memory/MEMORY.md", "Dev/project/README.md",
                                          ".config/agent-leak-guard/anthropic-key", "Dev/work/other/inventory/a.txt")]
            for p in (*private, repo / ".zsh_history", out / "hook.py", out / "ca"):
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("content")
            with mock.patch.object(Path, "home", return_value=user):
                prefix, _ = claude_sandbox.prepare(out, repo, out / "ca", readable=(out / "hook.py",),
                                                   writable=(out / "guard.jsonl",))
                log = claude_sandbox.transcript_dir(repo)
            sh = lambda *c: subprocess.run([*prefix, *map(str, c)], stdin=subprocess.DEVNULL,
                                             capture_output=True, text=True, timeout=20).returncode
            for p in private:
                self.assertNotEqual(sh("/bin/cat", p), 0, p)
                self.assertNotEqual(sh("/usr/bin/tee", p), 0, p)
                self.assertEqual(p.read_text(), "content")
            self.assertNotEqual(sh("/bin/ls", user), 0)
            self.assertEqual(sh("/bin/cat", repo / ".zsh_history"), 0)
            self.assertEqual(sh("/bin/cat", out / "hook.py"), 0)
            self.assertEqual(sh("/usr/bin/touch", out / "guard.jsonl"), 0)
            log.parent.mkdir(parents=True, exist_ok=True)
            self.assertEqual(sh("/bin/mkdir", log), 0)


if __name__ == "__main__":
    unittest.main()
