"""Start both MCP servers, each in its own process: python -m helpdesk.mcp_servers

Stop them with Ctrl+C.
"""

import subprocess
import sys

from helpdesk import config

SERVERS = {"ticketing": config.TICKETING_MCP_URL, "identity": config.IDENTITY_MCP_URL}


def main() -> None:
    processes = [subprocess.Popen([sys.executable, "-m", f"helpdesk.mcp_servers.{name}"]) for name in SERVERS]
    for name, url in SERVERS.items():
        print(f"{name} MCP server: {url}")
    try:
        for process in processes:
            process.wait()
    except KeyboardInterrupt:
        pass
    finally:
        for process in processes:
            process.terminate()


if __name__ == "__main__":
    main()
