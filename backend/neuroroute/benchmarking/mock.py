"""Synthetic adapter. Reads only the same serialized prompt as a live model."""

import json
import re

from neuroroute.providers.base import Completion
from neuroroute.routing.contracts import Catalog, Model


def mock_catalog():
    models = []
    for tier, name in enumerate(("fixture-small", "fixture-large"), 1):
        models.append(
            Model(
                provider_id="groq",
                model_id=name,
                location="cloud",
                tier=tier,
                source="simulation",
                context_window=32768,
                maximum_output_tokens=4096,
                workloads=["invoice"],
                structured=True,
                pricing=dict(
                    source="synthetic units only",
                    version="simulation-v1",
                    currency="USD",
                    effective="2020-01-01",
                    verified="2020-01-01",
                    valid_through="2099-01-01",
                    method="tokens",
                    bounded_tariff=True,
                    input_per_million=tier,
                    output_per_million=tier * 2,
                ),
            )
        )
    return Catalog(models=models)


class Mock:
    enabled = True
    timeout = 15

    def supports_schema(self, model):
        return True

    async def close(self):
        pass

    async def execute(self, request):
        data = request.messages[-1].content
        match = re.search(r"REF-\d{4}-(\d{2})", data)
        n = int(match[1]) if match else 0
        omit = n % 7 == 0 or request.model_id == "fixture-small" and n % 3 == 0
        fields, rows, columns = [], [], []
        names = {
            "Qty": "quantity",
            "Line total": "amount",
            "Description": "description",
            "Unit price": "unit_price",
        }
        for line in json.loads(data):
            raw = line["text"].strip()
            if ":" in raw:
                label, literal = raw.split(":", 1)
                field = label.lower().replace(" ", "_")
                if not (omit and field == "invoice_number"):
                    fields.append(dict(field=field, value=literal.strip(), line_id=line["line_id"]))
            elif "|" in raw:
                cells = [v.strip() for v in raw.split("|")]
                if all(v in names for v in cells):
                    columns = [names[v] for v in cells]
                elif columns and len(cells) == len(columns):
                    rows.append(
                        [dict(field=k, value=v, line_id=line["line_id"]) for k, v in zip(columns, cells)]
                    )
        content = json.dumps(dict(fields=fields, line_items=rows))
        return Completion(
            provider_id="groq",
            model_id=request.model_id,
            request_id=request.request_id,
            content=content,
            structured_output_used=True,
            finish_reason="stop",
            input_tokens=len(data) // 4,
            output_tokens=len(content) // 4,
        )
