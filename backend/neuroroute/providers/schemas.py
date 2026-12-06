from neuroroute.core.contracts import Contract, Count, Text
from neuroroute.costs.schemas import CostMeasurement


class ProviderUsageMetadata(Contract):
    """Usage for one provider call. An unavailable measurement stays null."""

    provider: Text
    model: Text
    input_tokens: Count | None = None
    output_tokens: Count | None = None
    model_time_ms: Count | None = None
    cost: CostMeasurement | None = None
