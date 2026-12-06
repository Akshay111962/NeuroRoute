"""STDIO only. No application server or execution services are created here."""

import logging
import sys

from neuroroute.mcp.access import Config
from neuroroute.mcp.server import create_server


def main():
    logging.basicConfig(level=logging.ERROR, stream=sys.stderr)
    try:
        create_server(Config()).run(transport="stdio")
    except Exception:
        raise SystemExit("NeuroRoute MCP startup or transport failed. Check local settings.") from None


if __name__ == "__main__":
    main()
