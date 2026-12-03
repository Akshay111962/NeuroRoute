"""Exercise the configured local model on synthetic, already-parsed text."""

import asyncio
from decimal import Decimal
from uuid import uuid4

from neuroroute.core.config import Settings
from neuroroute.documents.schemas import ParsedDocument, ParsedPage
from neuroroute.invoices.service import InvoiceInputError, extract_invoice
from neuroroute.providers.base import InvalidOutput, ProviderUnavailable
from neuroroute.main import create_app


async def main():
    text = "Invoice No: INV-7\nVendor: Example Co\nCurrency: USD\nTotal: 42.50"
    page = ParsedPage(page_number=1, text=text, character_count=len(text),
                      extraction_method="native", status="TEXT_EXTRACTED")
    document = ParsedDocument(document_id=uuid4(), metadata={}, page_count=1, pages=[page],
                              character_count=len(text), status=page.status)
    try:
        app = create_app(Settings(INVOICE_EXTRACTION_PROVIDER="ollama", INVOICE_EXTRACTION_MODEL=""))
        async with app.router.lifespan_context(app):
            result = await extract_invoice(document, app.state.engine)
    except ProviderUnavailable:
        raise SystemExit("Unavailable. Start local Ollama and set NEUROROUTE_OLLAMA_MODEL.") from None
    except (InvalidOutput, InvoiceInputError, TimeoutError) as exc:
        raise SystemExit(f"Extraction failed ({type(exc).__name__}).") from None
    print(result.model_dump_json(indent=2))
    expected = {"invoice_number": "INV-7", "vendor_name": "Example Co",
                "currency": "USD", "total_amount": Decimal("42.50")}
    for name, value in expected.items():
        field = getattr(result.fields, name)
        if field.value != value or not field.evidence:
            raise SystemExit(f"Unexpected result for {name}.")
    if result.fields.tax.status != "NOT_FOUND":
        raise SystemExit("Tax should be missing.")


if __name__ == "__main__":
    asyncio.run(main())
