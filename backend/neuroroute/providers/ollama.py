import anyio
import httpx
from ollama import AsyncClient, ResponseError

from neuroroute.core.config import Settings
from neuroroute.providers.base import InvalidOutput, ProviderUnavailable, StructuredReply
from neuroroute.providers.schemas import ProviderUsageMetadata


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
    def __init__(self, settings: Settings):
        self.model = (settings.ollama_model or "").strip()
        self.host = f"http://127.0.0.1:{settings.ollama_port}"
        self.timeout = settings.ollama_timeout_seconds

    async def generate(self, instructions: str, data: str, schema: dict) -> StructuredReply:
        if not self.model or self.model.lower().endswith((":cloud", "-cloud")):
            raise ProviderUnavailable()
        try:
            with anyio.fail_after(self.timeout):
                async with AsyncClient(
                    host=self.host, trust_env=False, follow_redirects=False, timeout=self.timeout,
                    event_hooks={"request": [strip_credentials], "response": [check_local_model]},
                ) as client:
                    await client.show(self.model)
                    response = await client.chat(
                        model=self.model,
                        messages=[{"role": "system", "content": instructions},
                                  {"role": "user", "content": data}],
                        format=schema, stream=False,
                        options={"temperature": 0, "num_ctx": 16384, "num_predict": 4096},
                    )
            if not response.done or response.done_reason not in (None, "stop") or not response.message.content:
                raise InvalidOutput()
            duration = response.total_duration
            usage = ProviderUsageMetadata(
                provider="ollama", model=response.model or self.model,
                input_tokens=response.prompt_eval_count, output_tokens=response.eval_count,
                model_time_ms=duration // 1_000_000 if duration is not None else None,
            )
            return StructuredReply(response.message.content, usage)
        except httpx.TimeoutException:
            raise TimeoutError() from None
        except (httpx.HTTPError, ConnectionError):
            raise ProviderUnavailable() from None
        except ResponseError as exc:
            if exc.status_code in (400, 422):
                raise InvalidOutput() from None
            raise ProviderUnavailable() from None
        except (ValueError, KeyError, TypeError):
            raise InvalidOutput() from None
