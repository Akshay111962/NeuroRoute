"""Serve the standalone synthetic NeuroRoute demonstration."""

import argparse

import uvicorn
from neuroroute.hackathon.server import PORT, create_demo_server, create_http_app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transport", choices=("stdio", "streamable-http"), default="stdio")
    parser.add_argument("--host", default="127.0.0.1", help="HTTP bind address")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument(
        "--allow-host",
        action="append",
        default=[],
        metavar="HOSTNAME",
        help="Exact hostname allowed by the HTTP transport. Repeat for each non-loopback hostname.",
    )
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be from 1 through 65535")
    if args.transport == "stdio":
        create_demo_server().run(transport="stdio")
        return

    try:
        app = create_http_app(
            bind_host=args.host,
            port=args.port,
            allowed_hostnames=tuple(args.allow_host),
        )
    except ValueError as exc:
        parser.error(str(exc))
    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        access_log=False,
        proxy_headers=False,
        log_level="error",
    )


if __name__ == "__main__":
    main()
