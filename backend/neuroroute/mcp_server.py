"""STDIO only. No application server or execution services are created here."""

import argparse
import logging
import sys

from neuroroute.mcp.access import Config
from neuroroute.mcp.server import create_server


def main():
    parser = argparse.ArgumentParser(description="NeuroRoute local STDIO MCP server")
    parser.add_argument("--analytics", action="store_true", help="Expose read-only aggregate analytics tool")
    args = parser.parse_args()
    logging.basicConfig(level=logging.ERROR, stream=sys.stderr)
    try:
        config = Config(analytics_enabled=True) if args.analytics else Config()
        create_server(config).run(transport="stdio")
    except Exception:
        raise SystemExit("NeuroRoute MCP startup or transport failed. Check local settings.") from None


if __name__ == "__main__":
    main()
