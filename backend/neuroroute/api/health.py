from typing import Literal

from fastapi import APIRouter

from neuroroute.core.contracts import Contract


router = APIRouter()


class HealthResponse(Contract):
    status: Literal["ok"]


@router.get("/health", tags=["health"])
async def health() -> HealthResponse:
    return HealthResponse(status="ok")
