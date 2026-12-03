# NR-006 · Explicit provider execution

The earlier StructuredProvider protocol exposed invoice generation only. ExecutionService now implements that protocol by translating the existing prompts into normalized requests. Both HTTP inference and invoice extraction share the same registry, capability checks and execution slots. Financial validation remains independent. No automatic retries, fallback, routing or LiteLLM gateway are needed for two explicit adapters.

## SDK and capability decisions

- [Ollama Python](https://github.com/ollama/ollama-python) 0.6.4 uses [async chat](https://docs.ollama.com/api/chat) with format and a loopback-only model preflight. Schema support is provisional for local tags. A model may reject the request.
- [Groq Python](https://github.com/groq/groq-python) 1.7.0 uses [async completions](https://console.groq.com/docs/text-chat) with max_retries=0. The [strict structured output list](https://console.groq.com/docs/structured-outputs) includes openai/gpt-oss-20b, openai/gpt-oss-120b and qwen/qwen3.8-27b. Other models can request text. Strict object schemas must require every property and disable additional properties. Provider schema subsets and model availability can change.
- Pydantic 2.13.4 parses JSON. jsonschema 4.26.0 checks caller-defined Draft 2020-12 schemas without downloading references. Invoice proposals still undergo typed validation and source checks. Schema validity does not establish financial correctness. Use trusted schemas only. Complex patterns and recursion can be expensive.

## Configuration and lifecycle

[Setup and example](../../README.md#choose-a-provider). GROQ_API_KEY enables cloud inference. GROQ_MODEL and NEUROROUTE_OLLAMA_MODEL set invoice defaults. INVOICE_EXTRACTION_PROVIDER defaults to ollama. INVOICE_EXTRACTION_MODEL overrides the selected default. Cloud selection sends selected page text externally. Discovery reports configuration and default-model capabilities without probing providers.

NEUROROUTE_PROVIDER_CONCURRENCY defaults to 2 shared slots per process. NEUROROUTE_PROVIDER_CONNECT_SECONDS defaults to 5. NEUROROUTE_GROQ_TIMEOUT_SECONDS and NEUROROUTE_OLLAMA_TIMEOUT_SECONDS default to 90, including queue wait. Clients initialize lazily and close at shutdown. Local schema work runs in worker threads.

Requests accept system and user messages, optional UUID, temperature, max_tokens, response_schema and metadata. Caller metadata is neither forwarded nor echoed. Latency covers the adapter call including local preflight, excluding queue time and validation. Unreported usage stays null. Total tokens can be summed from two reported counts. Groq request IDs and Ollama server duration are retained when available.

## Errors and verification

Unknown provider returns 404. Invalid models, unsupported capabilities, bad schemas and rejected requests return 422. [Rate limits](https://console.groq.com/docs/rate-limits) return 429 with a valid Retry-After when supplied. Upstream authentication or invalid output returns 502. Missing credentials or unavailable services return 503. Timeout returns 504. Responses omit backend exceptions and credentials.

Python 3.13.5, FastAPI 0.139.0 and pytest 9.1.0. Baseline 145 passed. After correcting async parsing of Groq raw responses, 10 focused tests passed in 4.01 s and 155 backend tests passed in 15.79 s. Dependency checks passed. Mocked concurrent calls reused one client and peaked at two active calls. No live inference or latency benchmark was possible. Ollama had no configured model or responding local endpoint. Groq had no configured key.
