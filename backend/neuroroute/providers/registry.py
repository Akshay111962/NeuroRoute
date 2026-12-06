import json
from time import perf_counter_ns

import anyio
from jsonschema import Draft202012Validator, SchemaError
from pydantic import JsonValue, TypeAdapter
from referencing import Registry
from referencing.exceptions import Unresolvable

from neuroroute.providers.base import (
    Completion, Inference, InvalidOutput, ProviderAdapter, ProviderError, ProviderUnavailable, StructuredReply,
)
from neuroroute.providers.schemas import ProviderUsageMetadata


JSON = TypeAdapter(JsonValue)


def validator_for(schema):
    if len(json.dumps(schema)) > 32000:
        raise ProviderError("INVALID_SCHEMA")
    try:
        Draft202012Validator.check_schema(schema)
    except (SchemaError, RecursionError):
        raise ProviderError("INVALID_SCHEMA") from None
    # An empty registry never fetches external references.
    return Draft202012Validator(schema, registry=Registry())


def validate_content(validator, content):
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise InvalidOutput()

    if len(content) > 128000:
        raise InvalidOutput()
    data = JSON.validate_json(content)
    json.dumps(data, allow_nan=False)
    json.loads(content, object_pairs_hook=unique)
    try:
        if not validator.is_valid(data):
            raise InvalidOutput()
    except (Unresolvable, RecursionError):
        raise ProviderError("INVALID_SCHEMA") from None


class ExecutionService:
    def __init__(self, settings, adapters: dict[str, ProviderAdapter]):
        self.adapters = adapters
        self.slots = anyio.CapacityLimiter(settings.provider_concurrency)
        self.invoice_provider = settings.invoice_provider
        self.invoice_model = settings.invoice_model

    def resolve(self, name):
        if name not in self.adapters:
            raise ProviderError("UNKNOWN_PROVIDER", 404)
        return self.adapters[name]

    def providers(self):
        return [
            dict(provider_id=name, enabled=a.enabled, availability="unchecked" if a.enabled else "disabled",
                 default_model=a.model or None, text_generation=True, token_usage=True,
                 structured_output=a.supports_schema(a.model) if a.model else None)
            for name, a in self.adapters.items()
        ]

    async def close(self):
        for adapter in self.adapters.values():
            await adapter.close()

    async def execute(self, request: Inference, *, observe=None, before_call=None) -> Completion:
        adapter = self.resolve(request.provider_id)
        schema = request.response_schema
        if schema is not None and not adapter.supports_schema(request.model_id):
            raise ProviderError("UNSUPPORTED_CAPABILITY")
        try:
            with anyio.fail_after(adapter.timeout):
                async with self.slots:
                    if schema is not None:
                        validator = await anyio.to_thread.run_sync(validator_for, schema)
                    if before_call:
                        before_call()
                    start = perf_counter_ns()
                    reply = await adapter.execute(request)
                    reply.latency_ms = (perf_counter_ns() - start) // 1_000_000
                    if observe:
                        observe(reply)
                    if not reply.content.strip():
                        raise InvalidOutput()
                    if schema is not None:
                        if reply.finish_reason == "length":
                            raise InvalidOutput()
                        await anyio.to_thread.run_sync(validate_content, validator, reply.content)
                    if reply.total_tokens is None and reply.input_tokens is not None and reply.output_tokens is not None:
                        reply.total_tokens = reply.input_tokens + reply.output_tokens
                    return reply
        except (ValueError, KeyError, AttributeError, IndexError, TypeError):
            raise InvalidOutput() from None

    async def generate(self, instructions: str, data: str, schema: dict) -> StructuredReply:
        model = self.invoice_model or self.resolve(self.invoice_provider).model
        if not model:
            raise ProviderUnavailable()
        try:
            request = Inference(
                provider_id=self.invoice_provider, model_id=model, response_schema=schema,
                messages=[{"role": "system", "content": instructions}, {"role": "user", "content": data}],
            )
        except ValueError:
            raise ProviderError("INVALID_MODEL") from None
        reply = await self.execute(request)
        return StructuredReply(reply.content, ProviderUsageMetadata(
            provider=reply.provider_id, model=reply.model_id, input_tokens=reply.input_tokens,
            output_tokens=reply.output_tokens, model_time_ms=reply.metadata.get("model_time_ms"),
        ))
