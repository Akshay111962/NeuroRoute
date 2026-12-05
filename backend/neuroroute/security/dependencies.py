from fastapi import Depends, Request, Response
from fastapi.responses import JSONResponse

from neuroroute.security.policy import AccessDenied, InvalidToken, KeysUnavailable, SecurityPrincipal


async def security_error(request: Request, exc: Exception) -> JSONResponse:
    headers = {"Cache-Control": "no-store"}
    if isinstance(exc, KeysUnavailable):
        code, detail = 503, "Authentication unavailable"
    elif isinstance(exc, AccessDenied):
        code, detail = 403, "Forbidden"
    else:
        code, detail = 401, "Unauthorized"
        headers["WWW-Authenticate"] = "Bearer"
    return JSONResponse({"detail": detail}, status_code=code, headers=headers)


async def get_current_principal(request: Request, response: Response) -> SecurityPrincipal:
    values = request.headers.getlist("authorization")
    if len(values) != 1:
        raise InvalidToken
    scheme, _, token = values[0].partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise InvalidToken
    response.headers["Cache-Control"] = "no-store"
    return await request.app.state.verifier.verify(token)


def require_scopes(*scopes: str):
    async def authorize(
        request: Request, principal: SecurityPrincipal = Depends(get_current_principal)
    ) -> SecurityPrincipal:
        return request.app.state.verifier.policy.require(principal, *scopes)

    return authorize
