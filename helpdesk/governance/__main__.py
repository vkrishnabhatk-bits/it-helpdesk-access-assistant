from __future__ import annotations

from urllib.parse import urlparse

from helpdesk import config
from helpdesk.governance.server import serve


def main() -> None:
    parsed = urlparse(config.GOVERNANCE_A2A_URL)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 8103
    serve(host=host, port=port)


if __name__ == "__main__":
    main()
