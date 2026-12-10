"""CLI wrapper for NR-027 Auth0 OIDC discovery and interactive PKCE verification.

Never echoes raw tokens, client secrets, or PII.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import secrets
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

import httpx

from neuroroute.core.config import Settings, trusted_origin
from neuroroute.security.auth0 import (
    build_authorize_url,
    fetch_auth0_discovery,
    pkce_challenge,
    verify_access_token_compatibility,
)


def _capture_loopback_code(port: int, expected_state: str, timeout: int = 180) -> tuple[str, str | None]:
    captured: dict[str, str | None] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parts = urlsplit(self.path)
            if parts.path != "/callback":
                self.send_response(404)
                self.end_headers()
                return
            params = parse_qs(parts.query)
            state = (params.get("state") or [""])[0]
            if state != expected_state:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"State mismatch.")
                return
            if "error" in params:
                captured["error"] = (params.get("error") or ["oauth_error"])[0]
            else:
                captured["code"] = (params.get("code") or [""])[0]
                captured["iss"] = (params.get("iss") or [None])[0]
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"NeuroRoute Auth0 PKCE capture complete. You may close this window.")

        def log_message(self, format, *args):
            return

    server = HTTPServer(("127.0.0.1", port), Handler)
    server.timeout = timeout
    try:
        while not captured:
            server.handle_request()
    finally:
        server.server_close()

    if "error" in captured:
        raise RuntimeError(f"OAuth authorization failed: {captured['error']}")
    code = captured.get("code")
    if not code:
        raise RuntimeError("No authorization code received")
    return code, captured.get("iss")


async def _run_discover(args) -> None:
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=10) as client:
        summary = await fetch_auth0_discovery(args.issuer_url, client=client)
    print(json.dumps(summary, indent=2))


async def _run_verify_pkce(args) -> None:
    resource_host = trusted_origin(args.resource_uri)
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=10) as client:
        discovery = await fetch_auth0_discovery(args.issuer_url, client=client)
        settings = Settings(
            _env_file=None,
            auth_mode="remote",
            auth_issuer_url=discovery["issuer"],
            auth_jwks_url=discovery["jwks_uri"],
            auth_audience=args.portal_audience,
            auth_allowed_client_ids=(args.client_id,),
            remote_mcp_enabled=True,
            remote_mcp_resource_uri=args.resource_uri,
            remote_mcp_allowed_hosts=(resource_host,),
        )
        verifier = secrets.token_urlsafe(64)
        state = secrets.token_urlsafe(24)
        redirect_uri = f"http://127.0.0.1:{args.callback_port}/callback"
        url = build_authorize_url(
            discovery["authorization_endpoint"],
            client_id=args.client_id,
            redirect_uri=redirect_uri,
            resource_uri=args.resource_uri,
            state=state,
            code_challenge=pkce_challenge(verifier),
            offline_access=args.offline_access,
        )
        print("Open this URL in your browser to authorize:\n" + url, file=sys.stderr)
        code, callback_iss = await asyncio.to_thread(
            _capture_loopback_code, args.callback_port, state
        )

        token_payload: dict[str, str] = {
            "grant_type": "authorization_code",
            "client_id": args.client_id,
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": redirect_uri,
            "resource": args.resource_uri,
        }
        if args.with_client_secret:
            secret = getpass.getpass("Auth0 Client Secret (masked): ")
            if not secret:
                raise RuntimeError("Client secret prompt returned empty input")
            token_payload["client_secret"] = secret

        token_resp = await client.post(discovery["token_endpoint"], data=token_payload)
        if token_resp.status_code != 200:
            err_body = token_resp.json() if token_resp.headers.get("content-type", "").startswith("application/json") else {}
            raise RuntimeError(
                f"Auth0 token endpoint HTTP {token_resp.status_code}: "
                f"{err_body.get('error', 'unknown_error')} - {err_body.get('error_description', 'no details')}"
            )
        body = token_resp.json()
        access_token = body["access_token"]
        report = await verify_access_token_compatibility(
            settings,
            access_token,
            client=client,
            refresh_token_present=bool(body.get("refresh_token")),
            callback_iss=callback_iss,
        )
        report["discovery"] = discovery
    print(json.dumps(report, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="NR-027 Auth0 discovery and RFC 9068 verifier")
    sub = parser.add_subparsers(dest="command", required=True)

    disc = sub.add_parser("discover", help="Inspect Auth0 OIDC discovery and JWKS")
    disc.add_argument("--issuer-url", required=True)

    pkce = sub.add_parser("verify-pkce", help="Interactive Auth0 Auth Code + PKCE verification")
    pkce.add_argument("--issuer-url", required=True)
    pkce.add_argument("--client-id", required=True)
    pkce.add_argument("--resource-uri", required=True)
    pkce.add_argument("--portal-audience", required=True)
    pkce.add_argument("--callback-port", type=int, default=8765)
    pkce.add_argument("--offline-access", action="store_true")
    pkce.add_argument("--with-client-secret", action="store_true")

    args = parser.parse_args()
    if args.command == "discover":
        asyncio.run(_run_discover(args))
    elif args.command == "verify-pkce":
        asyncio.run(_run_verify_pkce(args))


if __name__ == "__main__":
    main()
