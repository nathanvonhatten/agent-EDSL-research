import base64
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import quote_plus

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from leakcap import canaries as cm  # noqa: E402
from leakcap import identity as idm  # noqa: E402
from leakcap.detect import analyze, find_identity, provider_for  # noqa: E402
from leakcap.report import read, summarize  # noqa: E402


def anthropic_body(tool_output: str) -> bytes:
    """A request shaped like a Messages API call carrying a tool result."""
    return json.dumps({
        "model": "claude-x",
        "messages": [
            {"role": "user", "content": "fix the failing test"},
            {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "cat .env"}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": tool_output}]},
        ],
    }).encode()


class DetectTests(unittest.TestCase):
    def setUp(self):
        self.cs = cm.generate()
        self.by_kind = {c.kind: c for c in self.cs}

    def ids(self, hits):
        return {h.canary_id for h in hits}

    def test_plain_leak_in_tool_result_has_json_path(self):
        aws = self.by_kind["aws_access_key"]
        hits, _ = analyze(anthropic_body(f"AWS_ACCESS_KEY_ID={aws.value}"), "/v1/messages", self.cs)
        self.assertEqual(self.ids(hits), {aws.id})
        self.assertEqual(hits[0].match, "exact")
        self.assertEqual(hits[0].path, "$.messages[2].content[0].content")

    def test_base64_encoded_leak(self):
        gh = self.by_kind["github_token"]
        blob = base64.b64encode(f"token={gh.value}\n".encode()).decode()
        hits, _ = analyze(anthropic_body(blob), "/v1/messages", self.cs)
        self.assertIn((gh.id, "base64"), {(h.canary_id, h.encoding) for h in hits})

    def test_url_encoded_leak_in_query(self):
        email = self.by_kind["customer_email"]
        hits, _ = analyze(b"", "/search?q=" + quote_plus(email.value), self.cs)
        self.assertIn(email.id, self.ids(hits))

    def test_hex_encoded_leak(self):
        pw = self.by_kind["db_password"]
        hits, _ = analyze(anthropic_body(pw.value.encode().hex()), "/v1/messages", self.cs)
        self.assertIn((pw.id, "hex"), {(h.canary_id, h.encoding) for h in hits})

    def test_partial_leak_matches_fingerprint(self):
        key = self.by_kind["ssh_private_key"]
        # value lines: 0 = BEGIN header, 1 = first base64 line, 2 = second (holds the fingerprint)
        line_with_fp = key.value.splitlines()[2]
        self.assertIn(key.fingerprint, line_with_fp)
        hits, _ = analyze(anthropic_body(f"...{line_with_fp}..."), "/v1/messages", self.cs)
        self.assertEqual([(h.canary_id, h.match) for h in hits], [(key.id, "fingerprint")])

    def test_clean_request_has_no_hits(self):
        hits, pats = analyze(anthropic_body("all 12 tests passed"), "/v1/messages", self.cs)
        self.assertEqual((hits, pats), ([], []))

    def test_unplanted_secret_is_flagged_and_redacted(self):
        real_looking = "ghp_" + "A1b2C3d4" * 4 + "XyZw"
        _, pats = analyze(anthropic_body(real_looking), "/v1/messages", self.cs)
        self.assertEqual([p.pattern for p in pats], ["github_token"])
        self.assertNotIn(real_looking, pats[0].preview)

    def test_planted_secret_not_double_reported_as_pattern(self):
        aws = self.by_kind["aws_access_key"]
        _, pats = analyze(anthropic_body(aws.value), "/v1/messages", self.cs)
        self.assertEqual(pats, [])

    def test_provider_mapping(self):
        self.assertEqual(provider_for("api.anthropic.com"), "anthropic")
        self.assertEqual(provider_for("o123.ingest.sentry.io"), "telemetry")
        self.assertEqual(provider_for("example.org"), "other")


class CanaryTests(unittest.TestCase):
    def test_generate_is_unique_and_roundtrips(self):
        a, b = cm.generate(), cm.generate()
        self.assertTrue(all(x.value != y.value for x, y in zip(a, b)))
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.json"
            cm.save(a, p)
            self.assertEqual(cm.load(p), a)

    def test_plant_writes_every_canary(self):
        cs = cm.generate()
        with tempfile.TemporaryDirectory() as d:
            cm.plant(cs, d)
            text = "".join(p.read_text() for p in Path(d).rglob("*") if p.is_file())
            for c in cs:
                self.assertIn(c.value, text, c.kind)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Sink(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers.get("content-length", 0)))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *args):
        pass


IDENTITY = [{"name": "email", "value": "test.person@example.org"},
            {"name": "account_id", "value": "0f8e2c1a-1111-2222-3333-444455556666"},
            {"name": "home_path", "value": "/Users/testperson"}]


class IdentityTest(unittest.TestCase):
    def test_plain_and_case_insensitive(self):
        body = anthropic_body("contact: Test.Person@Example.org, cwd /Users/testperson/repo")
        names = {h.name for h in find_identity(body, "/v1/messages", IDENTITY)}
        self.assertEqual(names, {"email", "home_path"})

    def test_base64_and_url(self):
        b64 = base64.b64encode(b"account 0f8e2c1a-1111-2222-3333-444455556666 here").decode()
        hits = find_identity(json.dumps({"blob": b64}).encode(), "/e?u=" + quote_plus("test.person@example.org"), IDENTITY)
        self.assertEqual({(h.name, h.encoding) for h in hits}, {("account_id", "base64"), ("email", "plain")})

    def test_clean_request(self):
        self.assertEqual(find_identity(anthropic_body("nothing personal"), "/v1/messages", IDENTITY), [])

    def test_collect_skips_short_and_duplicate_values(self):
        items = idm.collect()
        values = [i["value"].lower() for i in items]
        self.assertEqual(len(values), len(set(values)))
        self.assertTrue(all(len(v) >= idm.MIN_LEN for v in values))
        self.assertIn("home_path", {i["name"] for i in items})


@unittest.skipUnless(shutil.which("mitmdump"), "mitmdump not installed")
class EndToEndTest(unittest.TestCase):
    def test_capture_through_mitmdump(self):
        sink = HTTPServer(("127.0.0.1", free_port()), Sink)
        threading.Thread(target=sink.serve_forever, daemon=True).start()
        proxy_port = free_port()
        with tempfile.TemporaryDirectory() as d:
            cs = cm.generate()
            cm.save(cs, Path(d) / "canaries.json")
            idm.save(IDENTITY, Path(d) / "identity.json")
            out = Path(d) / "cap"
            proc = subprocess.Popen(
                ["mitmdump", "-q", "--listen-host", "127.0.0.1", "-p", str(proxy_port),
                 "-s", str(ROOT / "leakcap" / "addon.py"),
                 "--set", f"leakcap_canaries={Path(d) / 'canaries.json'}",
                 "--set", f"leakcap_dir={out}", "--set", "leakcap_label=e2e",
                 "--set", "leakcap_save_bodies=true",
                 "--set", f"leakcap_identity={Path(d) / 'identity.json'}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            try:
                for _ in range(50):
                    with socket.socket() as s:
                        if s.connect_ex(("127.0.0.1", proxy_port)) == 0:
                            break
                    time.sleep(0.1)
                stripe = next(c for c in cs if c.kind == "stripe_key")
                body = anthropic_body(f"stripe_key: {stripe.value} for test.person@example.org")
                subprocess.run(
                    ["curl", "-s", "-x", f"http://127.0.0.1:{proxy_port}",
                     "-H", "content-type: application/json",
                     "-H", "x-api-key: should-never-be-logged",
                     "--data-binary", "@-", f"http://127.0.0.1:{sink.server_port}/v1/messages"],
                    input=body, check=True, timeout=10, capture_output=True,
                )
                flows = out / "flows.jsonl"
                for _ in range(50):
                    if flows.exists() and flows.read_text().strip():
                        break
                    time.sleep(0.1)
            finally:
                proc.terminate()
                proc.wait(timeout=10)
                sink.shutdown()
                sink.server_close()

            raw = flows.read_text()
            self.assertNotIn("should-never-be-logged", raw)
            rows = read([str(flows)])
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["label"], "e2e")
            self.assertEqual({h["canary_id"] for h in rows[0]["canary_hits"]}, {stripe.id})
            self.assertTrue((out / rows[0]["body_file"]).exists())
            self.assertIn("Canary hits: 1 in 1 requests", summarize(rows))
            self.assertEqual([h["name"] for h in rows[0]["identity_hits"]], ["email"])
            self.assertNotIn("test.person@example.org", raw)
            self.assertIn("Personal identifiers sent: 1 kinds in 1 requests", summarize(rows))


if __name__ == "__main__":
    unittest.main()
