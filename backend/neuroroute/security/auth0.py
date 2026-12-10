"""Auth0 OIDC discovery and RFC 9068 compatibility helpers (NR-027)."""

from __future__ import annotations

import base64
import hashlib
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx
import jwt

from neuroroute.core.config import Settings, trusted_origin
from neuroroute.mcp.remote import ACTIVE_REMOTE_SCOPES, create_mcp_verifier
from neuroroute.security.jwks import COOLDOWN, MAX_BYTES, KeyCache, signing_keys
from neuroroute.security.policy import AccessDenied, InvalidToken, KeysUnavailable
from neuroroute.security.tokens import REQUIRED, TokenVerifier

DISCOVERY_PATH = "/.well-known/openid-configuration"


def pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def build_authorize_url(
    authorization_endpoint: str,
    *,
    client_id: str,
    redirect_uri: str,
    resource_uri: str,
    scopes: tuple[str, ...] = ACTIVE_REMOTE_SCOPES,
    state: str,
    code_challenge: str,
    offline_access: bool = False,
) -> str:
    scope_list = ["openid", *scopes]
    if offline_access and "offline_access" not in scope_list:
        scope_list.append("offline_access")
    query = urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": " ".join(scope_list),
            "resource": resource_uri,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
    )
    return f"{authorization_endpoint}?{query}"


async def fetch_auth0_discovery(
    issuer_url: str, *, client: httpx.AsyncClient
) -> dict[str, Any]:
    """Fetch Auth0 OIDC discovery metadata and verify JWKS compatibility."""
    issuer_domain = trusted_origin(issuer_url)
    base = issuer_url.rstrip("/")
    resp = await client.get(base + DISCOVERY_PATH, headers={"Accept": "application/json"})
    resp.raise_for_status()
    doc = resp.json()
    if not isinstance(doc, dict):
        raise ValueError("Invalid OIDC discovery document")

    discovered_issuer = doc.get("issuer")
    jwks_uri = doc.get("jwks_uri")
    auth_ep = doc.get("authorization_endpoint")
    token_ep = doc.get("token_endpoint")
    if discovered_issuer != issuer_url:
        raise ValueError("Discovery issuer does not match configured auth_issuer_url")
    if not isinstance(jwks_uri, str) or trusted_origin(jwks_uri) != issuer_domain:
        raise ValueError("JWKS URI must use the configured HTTPS issuer domain")
    for endpoint in (auth_ep, token_ep):
        if not isinstance(endpoint, str) or urlsplit(endpoint).scheme != "https":
            raise ValueError("Authorization and token endpoints must use HTTPS")

    jwks_resp = await client.get(jwks_uri, headers={"Accept-Encoding": "identity"})
    jwks_resp.raise_for_status()
    if len(jwks_resp.content) > MAX_BYTES:
        raise ValueError("JWKS payload exceeds security size limit")
    keys = signing_keys(bytearray(jwks_resp.content))

    challenge_methods = doc.get("code_challenge_methods_supported") or []
    grant_types = doc.get("grant_types_supported") or []
    return {
        "issuer": discovered_issuer,
        "jwks_uri": jwks_uri,
        "authorization_endpoint": auth_ep,
        "token_endpoint": token_ep,
        "s256_pkce_supported": "S256" in challenge_methods,
        "authorization_code_supported": "authorization_code" in grant_types,
        "refresh_token_supported": "refresh_token" in grant_types,
        "authorization_response_iss_parameter_supported": doc.get(
            "authorization_response_iss_parameter_supported"
        ),
        "rs256_signing_key_count": len(keys),
        "jwks_cache_cooldown_seconds": COOLDOWN,
    }


def sanitize_token_report(
    token: str,
    *,
    expected_issuer: str,
    mcp_resource_uri: str,
    portal_audience: str,
    allowed_client_id: str,
    mcp_passed: bool,
    mcp_error: str | None = None,
    portal_rejected: bool | None = None,
    refresh_token_present: bool = False,
    callback_iss: str | None = None,
) -> dict[str, Any]:
    """Produce a sanitized compatibility summary without echoing any credential or PII."""
    header = jwt.get_unverified_header(token)
    claims = jwt.decode(
        token, options={"verify_signature": False, "verify_exp": False, "verify_aud": False}
    )
    aud = claims.get("aud")
    aud_list = [aud] if isinstance(aud, str) else list(aud or [])
    iat = claims.get("iat")
    exp = claims.get("exp")
    lifetime = exp - iat if isinstance(iat, int) and isinstance(exp, int) else None
    sub = claims.get("sub")
    return {
        "header": {
            "alg": header.get("alg"),
            "typ": header.get("typ"),
            "has_kid": isinstance(header.get("kid"), str) and bool(header.get("kid")),
            "extra_header_keys": sorted(set(header.keys()) - {"alg", "kid", "typ"}),
        },
        "claims": {
            "required_present": {k: (k in claims) for k in REQUIRED},
            "iss_matches": claims.get("iss") == expected_issuer,
            "aud_includes_mcp_resource": mcp_resource_uri in aud_list,
            "aud_includes_portal": portal_audience in aud_list,
            "client_id_matches": claims.get("client_id") == allowed_client_id,
            "azp_present": "azp" in claims,
            "sub_has_provider_prefix": isinstance(sub, str)
            and ("|" in sub)
            and not sub.endswith("@clients"),
            "forbidden_claims_present": [k for k in ("gty", "act", "cnf") if k in claims],
            "permissions_claim_present": "permissions" in claims,
            "scopes": claims.get("scope", "").split(" ")
            if isinstance(claims.get("scope"), str)
            else None,
            "lifetime_seconds": lifetime,
        },
        "oauth_flow": {
            "callback_iss_matches": (callback_iss == expected_issuer)
            if callback_iss is not None
            else None,
            "refresh_token_present": refresh_token_present,
        },
        "neuroroute_verification": {
            "mcp_verifier_passed": mcp_passed,
            "mcp_error": mcp_error,
            "portal_verifier_rejected": portal_rejected,
        },
    }


async def verify_access_token_compatibility(
    settings: Settings,
    token: str,
    *,
    client: httpx.AsyncClient,
    refresh_token_present: bool = False,
    callback_iss: str | None = None,
) -> dict[str, Any]:
    cache = KeyCache(settings, client)
    mcp_verifier = create_mcp_verifier(settings, cache)
    portal_verifier = TokenVerifier(settings, cache)

    mcp_passed = False
    mcp_error: str | None = None
    try:
        await mcp_verifier.verify(token)
        mcp_passed = True
    except InvalidToken:
        mcp_error = "InvalidToken"
    except AccessDenied:
        mcp_error = "AccessDenied"
    except KeysUnavailable:
        mcp_error = "KeysUnavailable"

    portal_rejected = False
    try:
        await portal_verifier.verify(token)
    except (InvalidToken, AccessDenied):
        portal_rejected = True

    return sanitize_token_report(
        token,
        expected_issuer=settings.auth_issuer_url,
        mcp_resource_uri=settings.remote_mcp_resource_uri,
        portal_audience=settings.auth_audience,
        allowed_client_id=settings.auth_allowed_client_ids[0],
        mcp_passed=mcp_passed,
        mcp_error=mcp_error,
        portal_rejected=portal_rejected,
        refresh_token_present=refresh_token_present,
        callback_iss=callback_iss,
    )
