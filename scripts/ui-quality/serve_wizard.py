"""Render the production wizard in a read-only, synthetic loopback fixture."""

import secrets
import sys
from pathlib import Path
from typing import cast
from unittest.mock import patch

from web_setup import SetupHandler, SetupServer, _authorized, render_html


class ReadOnlySetupHandler(SetupHandler):
    def _get(self) -> None:
        if self.path != "/":
            self.send_error(404)
            return
        # Like production POST, require the scoped token, host, origin and fetch-site checks.
        if not _authorized(self):
            self._deny()
            return
        self.page_nonce = secrets.token_urlsafe(24)
        body = render_html(cast(SetupServer, self.server).setup_token, self.page_nonce, self.request_locale).encode()
        self._respond(200, "text/html; charset=utf-8", body)

    def do_POST(self) -> None:
        self.send_error(405)


def main() -> None:
    # The caller runs this process from a fresh workspace temporary directory.
    # A presence-only synthetic resume lets the UI advance without a POST.
    Path("sanitized_resume.md").write_text("Synthetic audit fixture\n", encoding="utf-8")
    with SetupServer(("127.0.0.1", 0)) as server, patch("web_setup._read_saved_profile", return_value={}):
        server.RequestHandlerClass = ReadOnlySetupHandler
        # Only the parent reads this private pipe. The token is never part of a URL.
        sys.stdout.write(f"{server.server_port} {server.setup_token}\n")
        sys.stdout.flush()
        server.serve_forever()


if __name__ == "__main__":
    main()
