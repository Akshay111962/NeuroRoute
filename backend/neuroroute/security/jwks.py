"""One issuer-scoped, bounded key cache per remote API process."""

import asyncio
import json
import re
from time import monotonic

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey

from neuroroute.core.config import Settings
from neuroroute.security.policy import InvalidToken, KeysUnavailable

MAX_BYTES = 128 * 1024
COOLDOWN = 30


def valid_kid(value: object) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[!-~]{1,256}", value))


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def signing_keys(data: bytearray) -> dict[str, RSAPublicKey]:
    document = json.loads(data, object_pairs_hook=unique_object)
    if not isinstance(document, dict) or not isinstance(document.get("keys"), list):
        raise ValueError
    if not 1 <= len(document["keys"]) <= 32:
        raise ValueError
    keys = {}
    seen = set()
    for item in document["keys"]:
        if not isinstance(item, dict) or not valid_kid(item.get("kid")) or item["kid"] in seen:
            raise ValueError
        seen.add(item["kid"])
        if (item.get("kty") != "RSA" or item.get("use") != "sig"
                or item.get("alg", "RS256") != "RS256" or item.get("key_ops", ["verify"]) != ["verify"]):
            continue
        # Import public numbers only. Never follow JWK certificate links.
        n, e = item.get("n"), item.get("e")
        if (not isinstance(n, str) or not re.fullmatch(r"[A-Za-z0-9_-]{342,1366}", n)
                or e != "AQAB" or "d" in item):
            raise ValueError
        key = jwt.PyJWK.from_dict({"kty": "RSA", "n": n, "e": e}, algorithm="RS256").key
        if not isinstance(key, RSAPublicKey) or not 2048 <= key.key_size <= 8192:
            raise ValueError
        keys[item["kid"]] = key
    if not keys:
        raise ValueError
    return keys


class KeyCache:
    def __init__(self, settings: Settings, client: httpx.AsyncClient):
        self.settings = settings
        self.client = client
        self.keys: dict[str, RSAPublicKey] = {}
        self.expires = self.retry_after = self.refresh_after = 0.0
        self.lock = asyncio.Lock()

    async def fetch(self) -> dict[str, RSAPublicKey]:
        async with asyncio.timeout(self.settings.auth_http_timeout_seconds):
            async with self.client.stream(
                "GET", self.settings.auth_jwks_url, headers={"Accept-Encoding": "identity"},
                follow_redirects=False,
            ) as response:
                if response.status_code != 200 or response.headers.get("Content-Encoding", "identity") != "identity":
                    raise ValueError
                if int(response.headers.get("Content-Length", "0")) > MAX_BYTES:
                    raise ValueError
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(body) + len(chunk) > MAX_BYTES:
                        raise ValueError
                    body.extend(chunk)
        return signing_keys(body)

    async def get(self, kid: str) -> RSAPublicKey:
        if monotonic() < self.expires and kid in self.keys:
            return self.keys[kid]
        async with self.lock:
            now = monotonic()
            fresh = now < self.expires
            if fresh and kid in self.keys:
                return self.keys[kid]
            if now < self.retry_after:
                raise KeysUnavailable
            if fresh and now < self.refresh_after:
                raise InvalidToken
            try:
                keys = await self.fetch()
            except (httpx.HTTPError, TimeoutError, ValueError, RecursionError, jwt.PyJWTError):
                self.retry_after = monotonic() + COOLDOWN
                raise KeysUnavailable from None
            self.keys = keys
            now = monotonic()
            self.expires = now + self.settings.auth_jwks_cache_ttl_seconds
            # One immediate rotation refresh after a normal load. Bound subsequent
            # misses globally so random key IDs cannot amplify network traffic.
            if fresh or kid not in keys:
                self.refresh_after = now + COOLDOWN
            if kid not in keys:
                raise InvalidToken
            return keys[kid]
