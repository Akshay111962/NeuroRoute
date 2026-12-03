import asyncio
from uuid import UUID

from neuroroute.documents.schemas import ParsedDocument


class DocumentStore:
    """Recent parse results, owned by the API event loop. Never retains the upload."""

    def __init__(self, ttl_seconds: int, capacity: int = 8):
        self.ttl = ttl_seconds
        self.capacity = capacity
        self.entries: dict[UUID, tuple[ParsedDocument, asyncio.TimerHandle]] = {}

    def remove(self, key: UUID) -> None:
        entry = self.entries.pop(key, None)
        if entry:
            entry[1].cancel()

    def add(self, document: ParsedDocument) -> None:
        if not self.ttl:
            return
        key = document.document_id
        self.remove(key)
        if len(self.entries) >= self.capacity:
            self.remove(next(iter(self.entries)))
        timer = asyncio.get_running_loop().call_later(self.ttl, self.remove, key)
        self.entries[key] = (document, timer)

    def get(self, key: UUID) -> ParsedDocument | None:
        entry = self.entries.get(key)
        if entry and entry[1].when() > asyncio.get_running_loop().time():
            return entry[0]
        self.remove(key)
        return None

    def clear(self) -> None:
        for key in list(self.entries):
            self.remove(key)
