"""Run the production wizard GET handler against loopback-only synthetic data."""

import sys
from pathlib import Path
from unittest.mock import patch

from web_setup import SetupHandler, SetupServer


class ReadOnlySetupHandler(SetupHandler):
    def do_POST(self) -> None:
        self.send_error(405)


def main() -> None:
    # The caller runs this process from a fresh workspace temporary directory.
    # A presence-only synthetic resume lets the UI advance without a POST.
    Path("sanitized_resume.md").write_text("Synthetic audit fixture\n", encoding="utf-8")
    with SetupServer(("127.0.0.1", 0)) as server, patch("web_setup._read_saved_profile", return_value={}):
        server.RequestHandlerClass = ReadOnlySetupHandler
        # Private pipe, consumed by the parent. Never forward the bootstrap link to stdout.
        sys.stdout.write(f"{server.server_port} {server.setup_token}\n")
        sys.stdout.flush()
        server.serve_forever()


if __name__ == "__main__":
    main()
