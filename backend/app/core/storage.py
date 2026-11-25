"""Private object storage behind a small interface.

Local filesystem implementation for development. Keys are server-generated (UUID-based); client file
names are never used in paths. An S3-compatible backend can implement the same methods.
"""
from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path
from typing import BinaryIO, Protocol

from app.core.config import get_settings


class Storage(Protocol):
    def append_part(self, upload_key: str, offset: int, data: bytes) -> int: ...
    def part_size(self, upload_key: str) -> int: ...
    def finalize(self, upload_key: str, final_key: str) -> str: ...
    def open(self, key: str) -> BinaryIO: ...
    def local_path(self, key: str) -> Path: ...
    def put_bytes(self, key: str, data: bytes) -> None: ...
    def exists(self, key: str) -> bool: ...
    def delete(self, key: str) -> None: ...


class LocalStorage:
    def __init__(self, root: Path):
        self.root = root.resolve()
        (self.root / "incoming").mkdir(parents=True, exist_ok=True)
        (self.root / "objects").mkdir(parents=True, exist_ok=True)

    def _safe(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if self.root not in p.parents:
            raise ValueError("invalid storage key")
        return p

    def _part(self, upload_key: str) -> Path:
        return self._safe(f"incoming/{upload_key}.part")

    def part_size(self, upload_key: str) -> int:
        p = self._part(upload_key)
        return p.stat().st_size if p.exists() else 0

    def append_part(self, upload_key: str, offset: int, data: bytes) -> int:
        """Write a chunk at ``offset``. Offsets must be contiguous; re-sent chunks are idempotent."""
        p = self._part(upload_key)
        size = self.part_size(upload_key)
        if offset > size:
            raise ValueError(f"offset {offset} beyond received bytes {size}")
        with open(p, "r+b" if p.exists() else "wb") as f:
            f.seek(offset)
            f.write(data)
            f.truncate(offset + len(data))
        return offset + len(data)

    def finalize(self, upload_key: str, final_key: str) -> str:
        src = self._part(upload_key)
        dst = self._safe(final_key)
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.replace(src, dst)
        os.chmod(dst, 0o600)
        return sha256_file(dst)

    def open(self, key: str) -> BinaryIO:
        return open(self._safe(key), "rb")

    def local_path(self, key: str) -> Path:
        return self._safe(key)

    def put_bytes(self, key: str, data: bytes) -> None:
        p = self._safe(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def exists(self, key: str) -> bool:
        return self._safe(key).exists()

    def delete(self, key: str) -> None:
        p = self._safe(key)
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():
            p.unlink()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


_storage: LocalStorage | None = None


def get_storage() -> LocalStorage:
    global _storage
    root = get_settings().storage_root
    if _storage is None or _storage.root != root.resolve():
        _storage = LocalStorage(root)
    return _storage
