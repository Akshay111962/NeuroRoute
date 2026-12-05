from dataclasses import dataclass
from time import time

from neuroroute.core.config import Settings


class InvalidToken(Exception):
    pass


class AccessDenied(Exception):
    pass


class InsufficientScope(AccessDenied):
    pass


class KeysUnavailable(Exception):
    pass


@dataclass(frozen=True, slots=True, repr=False)
class SecurityPrincipal:
    issuer: str
    subject: str
    client_id: str
    audience: str
    scopes: frozenset[str]
    issued_at: int
    expires_at: int


class AuthorizationPolicy:
    """Accept only principals produced by a trusted in-process verifier."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.clients = frozenset(settings.auth_allowed_client_ids)

    def require(self, principal: SecurityPrincipal | None, *scopes: str) -> SecurityPrincipal:
        config = self.settings
        now = time()
        if (
            not isinstance(principal, SecurityPrincipal)
            or not principal.subject
            or principal.issuer != config.auth_issuer_url
            or principal.audience != config.auth_audience
            or principal.issued_at > now + config.auth_clock_skew_seconds
            or principal.expires_at <= now - config.auth_clock_skew_seconds
            or not 0 < principal.expires_at - principal.issued_at <= config.auth_max_token_lifetime_seconds
        ):
            raise InvalidToken
        if principal.client_id not in self.clients:
            raise AccessDenied
        if not principal.scopes.issuperset(scopes):
            raise InsufficientScope
        return principal
