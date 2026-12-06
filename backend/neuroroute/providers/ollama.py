from neuroroute.providers.base import Completion, Inference, ProviderError
import httpx
from ollama import AsyncClient, ResponseError

from neuroroute.core.config import Settings
from neuroroute.providers.base import InvalidOutput, ProviderUnavailable



async def strip_credentials(request: httpx.Request) -> None:
    # The SDK may add OLLAMA_API_KEY from the environment, even for loopback.
    request.headers.pop("authorization", None)


async def check_local_model(response: httpx.Response) -> None:
    if response.request.url.path != "/api/show" or not response.is_success:
        return
    await response.aread()
    info = response.json()
    # Check before the SDK discards extra fields and before any document is sent.
    if not isinstance(info, dict) or info.get("remote_host") or info.get("remote_model"):
        raise ProviderUnavailable()
    if not info.get("model_info"):
        raise ProviderUnavailable()


class LocalOllama:
    evaluation_seed = None
    def __init__(self, settings: Settings):
        self.model = (settings.ollama_model or "").strip()
        self.host = f"http://127.0.0.1:{settings.ollama_port}"
        self.timeout = settings.ollama_timeout_seconds

        self.connect = settings.provider_connect_seconds
        self.client = None
        self.enabled = True

    def supports_schema(self, model):
        return bool(model) and not model.lower().endswith((":cloud", "-cloud"))

    async def close(self):
        if self.client:
            await self.client.close()
            self.client = None

    async def execute(self, request: Inference) -> Completion:
        if not self.supports_schema(request.model_id):
            raise ProviderUnavailable()
        try:
            if self.client is None:
                self.client = AsyncClient(
                    host=self.host, trust_env=False, follow_redirects=False,
                    timeout=httpx.Timeout(self.timeout, connect=self.connect),
                    event_hooks={"request": [strip_credentials], "response": [check_local_model]},
                )
            await self.client.show(request.model_id)
            response = await self.client.chat(
                model=request.model_id, messages=[m.model_dump() for m in request.messages],
                format=request.response_schema, stream=False,
                options={"temperature": request.temperature, "num_ctx": 16384, "num_predict": request.max_tokens,
                         **({"seed": self.evaluation_seed} if self.evaluation_seed is not None else {})},
                **({"think": False, "keep_alive":"2m"} if self.evaluation_seed is not None else {}),
            )
            if not response.done or response.done_reason not in (None, "stop", "length"):
                raise InvalidOutput()
            duration = response.total_duration
            return Completion(
                request_id=request.request_id, provider_id="ollama", model_id=response.model or request.model_id,
                content=response.message.content, finish_reason=response.done_reason,
                input_tokens=response.prompt_eval_count, output_tokens=response.eval_count,
                structured_output_used=request.response_schema is not None,
                metadata={"durations_ns":dict(total=response.total_duration, load=response.load_duration,
                            prompt=response.prompt_eval_duration, generation=response.eval_duration),
                          **{key: ns // 1_000_000 if ns is not None else None for key, ns in (
                    ("model_time_ms", duration), ("load_ms", response.load_duration),
                    ("decode_ms", response.eval_duration), ("prefill_ms", response.prompt_eval_duration),
                )}},
            )
        except httpx.TimeoutException:
            raise TimeoutError() from None
        except (httpx.HTTPError, ConnectionError):
            raise ProviderUnavailable() from None
        except ResponseError as exc:
            if exc.status_code in (408, 504):
                raise TimeoutError() from None
            if exc.status_code == 404:
                raise ProviderError("INVALID_MODEL") from None
            if exc.status_code in (400, 422):
                raise InvalidOutput() from None
            raise ProviderUnavailable() from None
