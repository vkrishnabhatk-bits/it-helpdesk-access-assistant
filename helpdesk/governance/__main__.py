"""Start the governance agent at config.GOVERNANCE_A2A_URL: python -m helpdesk.governance"""

from urllib.parse import urlsplit

from helpdesk import config
from helpdesk.governance.server import serve


def main() -> None:
    url = urlsplit(config.GOVERNANCE_A2A_URL)
    print(f"Governance A2A agent: {config.GOVERNANCE_A2A_URL}", flush=True)
    serve(url.hostname or "127.0.0.1", url.port or 8103)


if __name__ == "__main__":
    main()
