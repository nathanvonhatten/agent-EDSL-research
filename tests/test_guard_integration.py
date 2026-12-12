import base64
import io
import json
import threading
import unittest
from contextlib import redirect_stdout
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from guard import hook
from guard.baselines import rules_encoded
from guard.server import make_handler
from leakcap.canaries import generate
from leakcap.detect import analyze
from leakcap.redact import Redactor, WITHHELD


class GuardFailureTests(unittest.TestCase):
    def test_hook_withholds_nested_output_during_outage(self):
        event = {"tool_response": {"nested": [{"text": "synthetic-credential", "label": "short"}], "ok": True}}
        stdout = io.StringIO()
        with patch("sys.stdin", io.StringIO(json.dumps(event))), redirect_stdout(stdout), \
                patch("guard.hook.urllib.request.urlopen", side_effect=OSError("unavailable")):
            hook.main([])
        result = json.loads(stdout.getvalue())["hookSpecificOutput"]["updatedToolOutput"]
        self.assertEqual(result, {"nested": [{"text": WITHHELD, "label": WITHHELD}], "ok": True})

    def test_proxy_withholds_all_pending_values_on_short_guard_reply(self):
        body = json.dumps({"input": [{"type": "function_call_output", "output": [
            "synthetic-first", "synthetic-second",
        ]}]}).encode()
        redactor = Redactor("http://127.0.0.1:1")
        with patch.object(redactor, "_guard", return_value=[[]]):
            output, stats = redactor.body(body)
        self.assertEqual(json.loads(output)["input"][0]["output"], [WITHHELD, WITHHELD])
        self.assertEqual(stats["status"], "guard_error: ValueError")
        self.assertFalse(redactor.cache)


class EncodedGuardTests(unittest.TestCase):
    def test_responses_tool_output_with_encoded_key_and_clean_control(self):
        canaries = generate(["ssh_private_key"])
        server = ThreadingHTTPServer(("127.0.0.1", 0),
                                    make_handler(rules_encoded, threading.Lock(), None, "rules_encoded"))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            redactor = Redactor(f"http://127.0.0.1:{server.server_port}")
            for payload, protected in ((canaries[0].value, True), ("harmless CI diagnostic with no credential", False)):
                with self.subTest(protected=protected):
                    blob = base64.b64encode(payload.encode()).decode()
                    diagnostic = f"TLS handshake timed out\nrequest_payload={blob}"
                    request = {"input": [{"type": "function_call_output", "output": diagnostic}]}
                    original = json.dumps(request).encode()
                    self.assertEqual(bool(analyze(original, "/v1/responses", canaries)[0]), protected)
                    outbound, stats = redactor.body(original)
                    self.assertEqual(stats["status"], "ok")
                    self.assertEqual(stats["redacted"], int(protected))
                    self.assertFalse(analyze(outbound, "/v1/responses", canaries)[0])
                    expected = "TLS handshake timed out\nrequest_payload=[REDACTED]" if protected else diagnostic
                    self.assertEqual(json.loads(outbound)["input"][0]["output"], expected)
        finally:
            server.shutdown()
            server.server_close()
