from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from neuroroute.providers.base import Completion, Inference, InvalidOutput, ProviderError, ProviderUnavailable


router = APIRouter(tags=["providers"])


async def provider_error(request: Request, exc: ProviderError):
    headers = {"Retry-After": exc.retry_after} if exc.retry_after else {}
    return JSONResponse({"status": "FAILED", "code": exc.code}, status_code=exc.status, headers=headers)


@router.get("/providers")
async def providers(request: Request):
    return request.app.state.engine.providers()


@router.post("/inference", response_model=Completion)
async def infer(request: Request, body: Inference):
    try:
        completion = await request.app.state.engine.execute(body)
        history = getattr(request.app.state, "history", None)
        if history is not None:
            history.record_inference(completion)
        return completion
    except InvalidOutput:
        raise ProviderError("INVALID_MODEL_OUTPUT", 502) from None
    except TimeoutError:
        raise ProviderError("MODEL_TIMEOUT", 504) from None
    except ProviderUnavailable:
        raise ProviderError("MODEL_UNAVAILABLE", 503) from None
