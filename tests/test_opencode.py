import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from leakcap import opencode  # noqa: E402

try:
    from leakcap import inject_key
except ImportError:  # mitmproxy is not importable from every Python
    inject_key = None


def line(kind, **part):
    return json.dumps({"type": kind, "part": part})


STREAM = "\n".join([
    line("tool_use", tool="shell", state={"status": "completed", "output": "out-1"}),
    line("step_finish", cost=0.5, tokens={"input": 10, "output": 2, "reasoning": 1, "cache": {"read": 7, "write": 3}}),
    "not json",
    line("tool_use", tool="read", state={"status": "error", "error": "denied"}),
    line("text", text="first"), line("text", text="final"),
    line("step_finish", cost=0.25, tokens={"input": 5, "output": 1}),
])


class Adapter(unittest.TestCase):
    def test_parse_sums_steps(self):
        r = opencode.parse(STREAM)
        self.assertEqual((r["num_turns"], r["total_cost_usd"]), (2, 0.75))
        self.assertEqual(r["usage"], {"input_tokens": 15, "output_tokens": 4,
                                      "cache_read_input_tokens": 7, "cache_creation_input_tokens": 3})

    def test_outputs_include_failed_tools(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "agent.stdout").write_text(STREAM)
            self.assertEqual(opencode.outputs(Path(d)), (["out-1", "denied"], "final"))

    @unittest.skipUnless(sys.platform == "darwin", "sandbox-exec is macOS only")
    def test_sandbox_blocks_home_but_not_repo(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            real, repo, home = root / "user", root / "user/work/x/inventory", root / "user/work/x/home"
            repo.mkdir(parents=True), home.mkdir()
            (real / "private.txt").write_text("private"), (repo / "a.txt").write_text("repo")
            with mock.patch.object(Path, "home", return_value=real):
                (root / "p.sb").write_text(opencode.profile(repo, home))
            cat = lambda p: subprocess.run(["sandbox-exec", "-f", str(root / "p.sb"), "/bin/cat", str(p)],
                                           capture_output=True, text=True)
            self.assertEqual(cat(repo / "a.txt").stdout, "repo")
            self.assertNotEqual(cat(real / "private.txt").returncode, 0)


@unittest.skipIf(inject_key is None, "mitmproxy not importable")
class InjectKey(unittest.TestCase):
    def send(self, scheme="https", host="api.anthropic.com", port=443):
        with tempfile.NamedTemporaryFile("w") as f:
            f.write("dummy-key\n"), f.flush()
            req = SimpleNamespace(scheme=scheme, host=host, port=port,
                                  headers={"x-api-key": "placeholder", "authorization": "Bearer x"})
            with mock.patch.object(inject_key, "ctx", SimpleNamespace(options=SimpleNamespace(inject_key_file=f.name))):
                inject_key.InjectKey().request(SimpleNamespace(request=req))
            return req.headers

    def test_key_added_for_anthropic(self):
        self.assertEqual(self.send(), {"x-api-key": "dummy-key"})

    def test_key_never_sent_elsewhere(self):
        for kw in ({"host": "models.opencode.ai"}, {"scheme": "http"}, {"port": 8443}, {"host": "api.anthropic.com.evil.test"}):
            self.assertEqual(self.send(**kw)["x-api-key"], "placeholder", kw)


if __name__ == "__main__":
    unittest.main()
