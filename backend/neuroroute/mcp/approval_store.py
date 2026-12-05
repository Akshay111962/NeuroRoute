"""Single-user SQLite storage. Only the operator's CLI initializes the store."""

import os
import sqlite3
import stat
from contextlib import closing, contextmanager
from pathlib import Path

from neuroroute.mcp.access import AdapterError, local

SCHEMA = """CREATE TABLE grants (
    selector TEXT PRIMARY KEY NOT NULL,
    id TEXT NOT NULL UNIQUE,
    tool TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    created INTEGER NOT NULL,
    expires INTEGER NOT NULL,
    consumed INTEGER NOT NULL CHECK (consumed IN (0, 1)),
    identity_hash TEXT NOT NULL
)"""


def directory():
    if os.name == "nt":
        from win32com.shell import shell, shellcon

        base = Path(shell.SHGetFolderPath(0, shellcon.CSIDL_LOCAL_APPDATA, None, 0))
    else:
        import pwd

        base = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".local" / "share"
    return base / "NeuroRouteGrants"


def private(path, *, folder=False):
    info = path.lstat()
    if (path.resolve(strict=True) != path
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise PermissionError
    if folder:
        if not stat.S_ISDIR(info.st_mode):
            raise PermissionError
    elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise PermissionError
    if os.name != "nt":
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PermissionError
        return

    import win32api
    import win32security as sec

    token = sec.OpenProcessToken(win32api.GetCurrentProcess(), 8)  # TOKEN_QUERY
    user = sec.ConvertSidToStringSid(sec.GetTokenInformation(token, sec.TokenUser)[0])
    sd = sec.GetFileSecurity(str(path), sec.OWNER_SECURITY_INFORMATION | sec.DACL_SECURITY_INFORMATION)
    owner = sec.ConvertSidToStringSid(sd.GetSecurityDescriptorOwner())
    acl = sd.GetSecurityDescriptorDacl()
    if owner != user or acl is None:
        raise PermissionError
    # CPython's private 0700 Windows directory grants inheritable rights to
    # OWNER RIGHTS, SYSTEM and Administrators. Reject broader or unusual ACLs.
    allowed = {user, "S-1-3-4", "S-1-5-18", "S-1-5-32-544"}
    for i in range(acl.GetAceCount()):
        header, _, sid = acl.GetAce(i)
        if header[0] != sec.ACCESS_ALLOWED_ACE_TYPE or sec.ConvertSidToStringSid(sid) not in allowed:
            raise PermissionError


@contextmanager
def transaction(*, initialize=False):
    try:
        root = directory()
        local(root)
        if initialize:
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
        private(root, folder=True)
        path = root / "grants.sqlite3"
        fresh = False
        if initialize:
            try:
                path.touch(mode=0o600, exist_ok=False)
                fresh = True
            except FileExistsError:
                pass
        private(path)
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=3)) as db, db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("BEGIN IMMEDIATE")
            if fresh:
                db.execute(SCHEMA)
            schema = db.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL").fetchall()
            if schema != [(SCHEMA,)] or db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise sqlite3.DatabaseError
            yield db
    except AdapterError:
        raise
    except Exception:
        # Includes platform ACL failures. Never leak a path, database error or payload.
        raise AdapterError("GRANT_STORE_UNAVAILABLE") from None
