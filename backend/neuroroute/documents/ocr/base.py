from typing import Any, Protocol

from pydantic import Field

from neuroroute.core.contracts import Contract
from neuroroute.documents.schemas import OcrStatus, TextBlock


class OcrUnavailable(Exception):
    """The local inference stack or trained model files could not be loaded."""


class OcrLimit(Exception):
    """A configured rendering or output limit was reached."""


class OcrEngine(Protocol):
    engine: str
    model: str

    def recognize(self, image: Any) -> list[TextBlock]:
        """Recognize one BGR page raster, using pixel coordinates from its top left."""
        ...


class PageRecognition(Contract):
    page_number: int
    status: OcrStatus
    blocks: list[TextBlock] = Field(default_factory=list)
    engine: str | None = None
    model: str | None = None
    image_size: tuple[int, int] | None = None
    elapsed_ms: int | None = None
