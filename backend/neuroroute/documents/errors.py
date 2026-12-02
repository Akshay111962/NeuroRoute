from enum import IntEnum


class ParseIssue(IntEnum):
    """Fixed worker exit codes. The API exposes their names as stable error codes."""

    INVALID_PDF = 10
    ENCRYPTED_PDF = 11
    LIMIT_EXCEEDED = 12
    EMPTY_FILE = 13
    UNSUPPORTED_MEDIA = 14
    INVALID_MULTIPART = 15
    PARSE_TIMEOUT = 16
    UPLOAD_TIMEOUT = 17
    BUSY = 18


class DocumentRejected(Exception):
    def __init__(self, issue: ParseIssue):
        self.issue = issue
        super().__init__(issue.name)
