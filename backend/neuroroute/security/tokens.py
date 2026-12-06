"""RS256 Auth0 access tokens from the RFC 9068 profile only."""

import re

import jwt

from neuroroute.core.config import Settings
from neuroroute.security.jwks import KeyCache, valid_kid
from neuroroute.security.policy import AuthorizationPolicy, InvalidToken, SecurityPrincipal

REQUIRED = ["iss", "aud", "exp", "iat", "sub", "client_id", "scope", "jti"]
SCOPE_TOKEN = r"[\x21\x23-\x5b\x5d-\x7e]+"


class TokenVerifier:
    def __init__(self, settings: Settings, keys: KeyCache):
        self.settings = settings
        self.keys = keys
        self.policy = AuthorizationPolicy(settings)

    async def verify(self, token: str) -> SecurityPrincipal:
        if len(token) > 16384 or not re.fullmatch(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", token):
            raise InvalidToken
        try:
            header = jwt.get_unverified_header(token)
            if (
                header.get("alg") != "RS256"
                or header.get("typ") not in ("at+jwt", "application/at+jwt")
                or not valid_kid(header.get("kid"))
                or header.keys() - {"alg", "kid", "typ"}
            ):
                raise InvalidToken
            key = await self.keys.get(header["kid"])
            cfg = self.settings
            claims = jwt.decode(
                token, key, algorithms=["RS256"], issuer=cfg.auth_issuer_url,
                audience=cfg.auth_audience, leeway=cfg.auth_clock_skew_seconds,
                options={"require": REQUIRED},
            )
            audiences = claims["aud"]
            if isinstance(audiences, str):
                audiences = [audiences]
            allowed = {cfg.auth_audience, cfg.auth_issuer_url.rstrip("/") + "/userinfo"}
            if not set(audiences) <= allowed or len(audiences) != len(set(audiences)):
                raise InvalidToken
            if any(type(claims[k]) is not int for k in ("iat", "exp", "nbf") if k in claims):
                raise InvalidToken
            if claims.get("nbf", claims["iat"]) >= claims["exp"]:
                raise InvalidToken
            sub, client, scope = claims["sub"], claims["client_id"], claims["scope"]
            # Accept only Auth0 provider-qualified user subjects. Agent and
            # service subjects may lack the older @clients suffix.
            if (
                not re.fullmatch(r"[A-Za-z0-9_-]+\|[!-~]+", sub)
                or sub.endswith("@clients") or sub == client
                or claims.get("sub_profile", "user") != "user"
                or any(k in claims for k in ("gty", "act", "cnf"))
                or not isinstance(client, str) or not re.fullmatch(r"[!-~]+", client)
                or not isinstance(claims["jti"], str)
                or not re.fullmatch(r"[!-~]{1,256}", claims["jti"])
                or not re.fullmatch(rf"{SCOPE_TOKEN}(?: {SCOPE_TOKEN})*", scope)
            ):
                raise InvalidToken
        except (jwt.PyJWTError, TypeError, ValueError, OverflowError, RecursionError):
            raise InvalidToken from None
        principal = SecurityPrincipal(
            issuer=claims["iss"], subject=sub, client_id=client, audience=cfg.auth_audience,
            scopes=frozenset(scope.split(" ")), issued_at=claims["iat"], expires_at=claims["exp"],
        )
        return self.policy.require(principal)
