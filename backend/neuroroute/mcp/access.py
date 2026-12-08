import os
import re
import stat
from contextlib import ExitStack
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class AdapterError(Exception):
    """Only constant public error codes belong here."""


class Config(BaseSettings):
    # Host settings never confer authorization.
    model_config = SettingsConfigDict(env_prefix="NEUROROUTE_MCP_", hide_input_in_errors=True)
    api_url: str = "http://127.0.0.1:8000"
    allowed_dirs: str = ""
    request_timeout_seconds: float = Field(180, gt=0, le=600)
    pdf_max_bytes: int = Field(10485760, ge=1, le=52428800, validation_alias="NEUROROUTE_PDF_MAX_BYTES")
    analytics_enabled: bool = False

    @field_validator("api_url")
    @classmethod
    def loopback(cls, value):
        match = re.fullmatch(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})/?", value)
        if not match or int(match[1]) > 65535:
            raise ValueError("Use numeric loopback and a valid port")
        return value.rstrip("/")


def local(path):
    if not path.is_absolute() or ".." in path.parts or str(path).startswith(("\\\\", "//")):
        raise AdapterError("PDF_PATH_DENIED")
    if os.name == "nt":
        import win32file

        if win32file.GetDriveType(path.anchor) != 3:
            raise AdapterError("PDF_PATH_DENIED")
        for part in path.parts[1:]:
            reserved = (
                os.path.isreserved(part) if hasattr(os.path, "isreserved") else Path(part).is_reserved()
            )
            if ":" in part or part.endswith((" ", ".")) or reserved:
                raise AdapterError("PDF_PATH_DENIED")


def open_local(path, stack):
    if os.name == "nt":
        import msvcrt

        import win32file

        stream = stack.enter_context(path.open("rb"))
        final = win32file.GetFinalPathNameByHandle(msvcrt.get_osfhandle(stream.fileno()), 0)
        if Path(final.removeprefix("\\\\?\\")) != path:
            raise AdapterError("PDF_PATH_DENIED")
        return stream
    flags = os.O_RDONLY | os.O_NOFOLLOW
    folder = os.open(path.anchor, flags | os.O_DIRECTORY)
    stack.callback(os.close, folder)
    for part in path.parts[1:-1]:
        folder = os.open(part, flags | os.O_DIRECTORY, dir_fd=folder)
        stack.callback(os.close, folder)
    fd = os.open(path.name, flags | os.O_NONBLOCK, dir_fd=folder)
    return stack.enter_context(os.fdopen(fd, "rb"))


def identity(info):
    return dict(device=info.st_dev, inode=info.st_ino, size=info.st_size,
                mtime_ns=info.st_mtime_ns, ctime_ns=info.st_ctime_ns)


def read_pdf(config, file_path, *, check_identity=None):
    roots = [Path(s) for s in config.allowed_dirs.split(os.pathsep) if s.strip()]
    if not roots:
        raise AdapterError("PDF_ALLOWLIST_REQUIRED")
    path = Path(file_path)
    local(path)
    if path.suffix.lower() != ".pdf":
        raise AdapterError("PDF_REQUIRED")
    # Reject outside paths before inspecting filesystem metadata.
    root = next((r for r in roots if r.is_absolute() and r.parent != r and r in path.parents), None)
    if root is None:
        raise AdapterError("PDF_PATH_DENIED")
    for component in [*reversed(path.parents), path]:
        info = component.lstat()
        if (
            stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise AdapterError("PDF_PATH_DENIED")
    resolved = path.resolve(strict=True)
    if resolved != path or not resolved.is_relative_to(root.resolve(strict=True)):
        raise AdapterError("PDF_PATH_DENIED")
    if not stat.S_ISREG(info.st_mode):
        raise AdapterError("PDF_REQUIRED")
    with ExitStack() as stack:
        stream = open_local(resolved, stack)
        current = os.fstat(stream.fileno())
        if not os.path.samestat(info, current) or current.st_nlink != 1 or not stat.S_ISREG(current.st_mode):
            raise AdapterError("PDF_PATH_DENIED")
        if not 0 < current.st_size <= config.pdf_max_bytes:
            raise AdapterError("PDF_SIZE_LIMIT")
        if check_identity is not None and not check_identity(identity(current)):
            raise AdapterError("GRANT_MISMATCH")
        data = stream.read(config.pdf_max_bytes + 1)
        after = os.fstat(stream.fileno())
        if len(data) != current.st_size or identity(after) != identity(current) or after.st_nlink != 1:
            raise AdapterError("PDF_CHANGED")
        return data, identity(current)
