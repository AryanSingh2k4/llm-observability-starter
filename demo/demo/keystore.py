"""Persistent single-user storage. Only the assistant mounts both volumes."""
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException

ROOT = Path(os.getenv("RELAY_STORAGE", str(Path.home() / ".relay")))
lock = Lock()


def write_private(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(data)
        temp.flush()
        os.fsync(temp.fileno())
    try:
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def stored_key(value=None, *, slot="openai"):
    """Read by default. An explicit empty string removes the saved credential."""
    if slot not in {"openai", "github", "github-client"}:
        raise ValueError("Unknown credential")
    record = ROOT / "data" / slot
    master = ROOT / "private" / "master"
    with lock:
        try:
            if value == "":
                record.unlink(missing_ok=True)
                return ""
            if value is None and not record.exists():
                return ""
            if value and not master.exists():
                write_private(master, Fernet.generate_key())
            cipher = Fernet(master.read_bytes())
            if value:
                write_private(record, cipher.encrypt(value.encode()))
            return cipher.decrypt(record.read_bytes()).decode()
        except (OSError, InvalidToken, ValueError):
            raise HTTPException(503, "Local key storage unavailable. Check the Relay volumes.") from None
