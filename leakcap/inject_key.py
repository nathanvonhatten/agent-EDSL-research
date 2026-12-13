"""mitmproxy add-on: replace the placeholder API key on requests to api.anthropic.com.

The key is read from a file only this user can read. It is never logged, and leakcap never records auth headers.
"""
from __future__ import annotations

from pathlib import Path

from mitmproxy import ctx, http


class InjectKey:
    def load(self, loader) -> None:
        loader.add_option("inject_key_file", str, "", "File holding the Anthropic API key")

    def request(self, flow: http.HTTPFlow) -> None:
        path = ctx.options.inject_key_file
        # HTTPS to the exact host only: the key must never go anywhere else.
        if path and flow.request.scheme == "https" and flow.request.host == "api.anthropic.com" and flow.request.port == 443:
            flow.request.headers.pop("authorization", None)
            flow.request.headers["x-api-key"] = Path(path).read_text().strip()


addons = [InjectKey()]
