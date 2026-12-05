"""Authorize one exact MCP operation from a separate human-operated terminal."""

import argparse
import json
import sys
from datetime import datetime, timezone
from typing import get_args
from uuid import UUID

from neuroroute.invoices.schemas import HeaderField
from neuroroute.mcp import authorization as grants
from neuroroute.mcp.access import AdapterError, Config


def parser():
    root = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = root.add_subparsers(required=True)
    auth = commands.add_parser("authorize", allow_abbrev=False)
    auth.add_argument("--seconds", type=int, default=grants.DEFAULT_TTL)
    actions = auth.add_subparsers(dest="action", required=True)
    pdf = actions.add_parser("parse", allow_abbrev=False)
    pdf.add_argument("--file", required=True)
    start = actions.add_parser("start", allow_abbrev=False)
    start.add_argument("--document-id", type=UUID, required=True)
    status = actions.add_parser("status", allow_abbrev=False)
    status.add_argument("--workflow-id", type=UUID, required=True)
    status.add_argument("--field", choices=get_args(HeaderField), required=True)
    return root


def main():
    args = parser().parse_args()
    if not all(stream and stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr)):
        raise SystemExit("An interactive terminal is required.")
    if not 1 <= args.seconds <= grants.MAX_TTL:
        raise SystemExit(f"Use an expiration of 1 to {grants.MAX_TTL} seconds.")
    try:
        config = Config()
        if args.action == "parse":
            operation = grants.parse(config, args.file)
            consequence = "Upload this PDF once to the local API for parsing and temporary caching."
        elif args.action == "start":
            operation = grants.start(config, args.document_id)
            consequence = "Run one local-only invoice workflow under the default routing policy."
        else:
            operation = grants.status(config, args.workflow_id, args.field)
            consequence = "Disclose this field and evidence to the connected assistant, possibly remotely."
        details, _ = grants.inspect(config, operation)
        print(consequence)
        print(json.dumps(details, indent=2, ensure_ascii=True))
        if "sha256" in details:
            print(f"File digest prefix {details['sha256'][:16]}")
        print(f"Valid for {args.seconds} seconds. This does not approve any financial result.")
        phrase = "AUTHORIZE " + grants.fingerprint(details)[:12]
        if input(f"Type {phrase} to grant one use > ") != phrase:
            raise SystemExit("No grant issued.")
        expires = grants.issue(operation, details, args.seconds)
        print("One grant expires at", datetime.fromtimestamp(expires / grants.SECOND, timezone.utc).isoformat())
    except AdapterError as exc:
        raise SystemExit(str(exc)) from None
    except (EOFError, KeyboardInterrupt, ValueError, OSError):
        raise SystemExit("Authorization interrupted or settings invalid.") from None


if __name__ == "__main__":
    main()
