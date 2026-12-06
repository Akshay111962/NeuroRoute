from email.utils import format_datetime, parsedate_to_datetime
from datetime import timezone

import groq
import httpx

from neuroroute.providers.base import Completion, Inference, InvalidOutput, ProviderError, ProviderUnavailable


STRICT_MODELS = {"openai/gpt-oss-20b", "openai/gpt-oss-120b", "qwen/qwen3.8-27b"}


def retry_after(value):
    if value and value.isascii() and value.isdigit() and len(value) <= 10:
        return value
    if value:
        try:
            date = parsedate_to_datetime(value)
            if date.tzinfo:
                return format_datetime(date.astimezone(timezone.utc), usegmt=True)
        except (ValueError, OverflowError):
            pass
    return None


class GroqCloud:
    def __init__(self, settings):
        self.key = settings.groq_api_key
        self.enabled = bool(self.key and self.key.get_secret_value().strip())
        self.model = settings.groq_model or ""
        self.timeout = settings.groq_timeout_seconds
        self.connect = settings.provider_connect_seconds
        self.client = None

    def supports_schema(self, model):
        return model in STRICT_MODELS

    async def close(self):
        if self.client:
            await self.client.close()
            self.client = None

    async def execute(self, request: Inference) -> Completion:
        if not self.enabled:
            raise ProviderError("MISSING_CREDENTIALS", 503)
        if self.client is None:
            self.client = groq.AsyncGroq(
                base_url="https://api.groq.com", api_key=self.key.get_secret_value(), max_retries=0,
                timeout=httpx.Timeout(self.timeout, connect=self.connect),
                http_client=httpx.AsyncClient(trust_env=False, follow_redirects=False),
            )
        options = {}
        if request.response_schema is not None:
            options["response_format"] = {"type": "json_schema", "json_schema": {
                "name": "response", "strict": True, "schema": request.response_schema,
            }}
        try:
            raw = await self.client.chat.completions.with_raw_response.create(
                messages=[m.model_dump() for m in request.messages], model=request.model_id,
                temperature=request.temperature, max_completion_tokens=request.max_tokens, **options,
            )
            reply = await raw.parse()
        except groq.APITimeoutError:
            raise TimeoutError() from None
        except groq.APIStatusError as exc:
            if exc.status_code in (408, 504):
                raise TimeoutError() from None
            if exc.status_code == 429:
                raise ProviderError("RATE_LIMITED", 429, retry_after(exc.response.headers.get("retry-after"))) from None
            if exc.status_code in (401, 403):
                raise ProviderError("PROVIDER_AUTH_FAILED", 502) from None
            if exc.status_code == 404:
                raise ProviderError("INVALID_MODEL") from None
            if exc.status_code in (400, 422):
                raise ProviderError("PROVIDER_REQUEST_REJECTED") from None
            raise ProviderUnavailable() from None
        except groq.APIConnectionError:
            raise ProviderUnavailable() from None
        except groq.APIResponseValidationError:
            raise InvalidOutput() from None
        choice = reply.choices[0]
        if choice.finish_reason not in ("stop", "length"):
            raise InvalidOutput()
        usage = reply.usage
        return Completion(
            request_id=request.request_id, provider_id="groq", model_id=reply.model,
            content=choice.message.content, finish_reason=choice.finish_reason,
            input_tokens=getattr(usage, "prompt_tokens", None),
            output_tokens=getattr(usage, "completion_tokens", None),
            total_tokens=getattr(usage, "total_tokens", None),
            metadata={"cached_tokens": getattr(getattr(usage, "prompt_tokens_details", None), "cached_tokens", None)},
            provider_request_id=raw.headers.get("x-request-id") or getattr(getattr(reply, "x_groq", None), "id", None),
            structured_output_used=bool(options),
        )
