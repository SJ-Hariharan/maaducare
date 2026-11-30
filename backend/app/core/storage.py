"""Private object storage behind one interface.

* ``LocalStorage`` — filesystem, for development and tests (files ``0600``, path-traversal guard).
* ``S3Storage`` — any S3-compatible **private** bucket: server-side encryption on every write
  (SSE-S3 ``AES256`` or SSE-KMS), no public ACLs, no presigned URLs handed to clients (media is streamed
  through the API after an authorisation check, see app/api/media.py). Chunked uploads are staged as
  per-chunk objects under ``incoming/`` so any API instance can accept the next chunk; ``finalize``
  assembles them, hashes the bytes and writes the final object.

Keys are server-generated (UUID-based); client file names are never used in keys.
"""
from __future__ import annotations

import contextlib
import hashlib
import os
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings

READ_BLOCK = 256 * 1024


class Storage(Protocol):
    def append_part(self, upload_key: str, offset: int, data: bytes) -> int: ...
    def part_size(self, upload_key: str) -> int: ...
    def read_part_head(self, upload_key: str, n: int = 64) -> bytes: ...
    def discard_part(self, upload_key: str) -> None: ...
    def finalize(self, upload_key: str, final_key: str, content_type: str) -> tuple[str, int]: ...
    def exists(self, key: str) -> bool: ...
    def object_size(self, key: str) -> int | None: ...
    def put_file(self, key: str, path: Path, content_type: str) -> None: ...
    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None: ...
    def download_to(self, key: str, dest: Path) -> None: ...
    def iter_range(self, key: str, start: int, end: int) -> Iterator[bytes]: ...
    def delete(self, key: str) -> None: ...
    def delete_prefix(self, prefix: str) -> None: ...
    def list_keys(self, prefix: str) -> Iterator[str]: ...
    def healthy(self) -> bool: ...


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


@contextlib.contextmanager
def materialize(storage: Storage, key: str, suffix: str = "") -> Iterator[Path]:
    """A private temporary local copy of an object (for the worker / media sandbox); always removed."""
    tmpdir = Path(tempfile.mkdtemp(prefix="mc_obj_", dir=_staging_dir()))
    try:
        dest = tmpdir / f"input{suffix}"
        storage.download_to(key, dest)
        yield dest
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def _staging_dir() -> str | None:
    d = get_settings().upload_staging_dir
    try:
        d.mkdir(parents=True, exist_ok=True)
        return str(d)
    except OSError:
        return None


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

    def local_path(self, key: str) -> Path:  # LocalStorage only (tests, backup tooling)
        return self._safe(key)

    def part_size(self, upload_key: str) -> int:
        p = self._part(upload_key)
        return p.stat().st_size if p.exists() else 0

    def append_part(self, upload_key: str, offset: int, data: bytes) -> int:
        """Write a chunk at ``offset``. Offsets must be contiguous; re-sent chunks are idempotent."""
        p = self._part(upload_key)
        size = self.part_size(upload_key)
        if offset > size:
            raise ValueError(f"offset {offset} beyond received bytes {size}")
        p.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(p, os.O_RDWR | os.O_CREAT, 0o600)
        with os.fdopen(fd, "r+b") as f:
            f.seek(offset)
            f.write(data)
            f.truncate(offset + len(data))
        return offset + len(data)

    def read_part_head(self, upload_key: str, n: int = 64) -> bytes:
        with open(self._part(upload_key), "rb") as f:
            return f.read(n)

    def discard_part(self, upload_key: str) -> None:
        p = self._part(upload_key)
        if p.exists():
            p.unlink()

    def finalize(self, upload_key: str, final_key: str, content_type: str = "") -> tuple[str, int]:
        src = self._part(upload_key)
        dst = self._safe(final_key)
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.replace(src, dst)
        os.chmod(dst, 0o600)
        return sha256_file(dst), dst.stat().st_size

    def exists(self, key: str) -> bool:
        return self._safe(key).is_file()

    def object_size(self, key: str) -> int | None:
        p = self._safe(key)
        return p.stat().st_size if p.is_file() else None

    def put_file(self, key: str, path: Path, content_type: str = "") -> None:
        p = self._safe(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        shutil.copyfile(path, tmp)
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)

    def put_bytes(self, key: str, data: bytes, content_type: str = "") -> None:
        p = self._safe(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_bytes(data)
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)

    def download_to(self, key: str, dest: Path) -> None:
        src = self._safe(key)
        if not src.is_file():
            raise FileNotFoundError(key)
        shutil.copyfile(src, dest)

    def iter_range(self, key: str, start: int, end: int) -> Iterator[bytes]:
        with open(self._safe(key), "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                block = f.read(min(READ_BLOCK, left))
                if not block:
                    break
                left -= len(block)
                yield block

    def delete(self, key: str) -> None:
        p = self._safe(key)
        if p.is_file():
            p.unlink()

    def delete_prefix(self, prefix: str) -> None:
        p = self._safe(prefix.rstrip("/"))
        if p.is_dir():
            shutil.rmtree(p)
        elif p.is_file():
            p.unlink()

    def list_keys(self, prefix: str) -> Iterator[str]:
        base = self._safe(prefix.rstrip("/")) if prefix else self.root
        if base.is_file():
            yield str(base.relative_to(self.root))
            return
        if not base.is_dir():
            return
        for dirpath, _, files in os.walk(base):
            for fn in files:
                if not fn.endswith(".tmp"):
                    yield str((Path(dirpath) / fn).relative_to(self.root))

    def healthy(self) -> bool:
        return os.access(self.root, os.W_OK)


class S3Storage:
    """S3-compatible private bucket. Bucket policy, Block Public Access, default encryption, versioning and
    lifecycle rules are set by the operator (deploy/s3/); this class additionally requests SSE per write."""

    def __init__(self, bucket: str, *, region: str = "", endpoint_url: str = "", access_key_id: str = "",
                 secret_access_key: str = "", sse: str = "AES256", kms_key_id: str = "", prefix: str = "",
                 client=None):
        if client is None:
            import boto3
            from botocore.config import Config

            client = boto3.client(
                "s3", region_name=region or None, endpoint_url=endpoint_url or None,
                aws_access_key_id=access_key_id or None, aws_secret_access_key=secret_access_key or None,
                config=Config(signature_version="s3v4", retries={"max_attempts": 4, "mode": "standard"},
                              connect_timeout=5, read_timeout=60))
        self.c, self.bucket = client, bucket
        self.prefix = prefix.strip("/") + "/" if prefix.strip("/") else ""
        self.sse: dict = {}
        if sse == "AES256":
            self.sse = {"ServerSideEncryption": "AES256"}
        elif sse == "aws:kms":
            self.sse = {"ServerSideEncryption": "aws:kms", "SSEKMSKeyId": kms_key_id}

    def _k(self, key: str) -> str:
        if ".." in key.split("/") or key.startswith("/"):
            raise ValueError("invalid storage key")
        return self.prefix + key

    def _chunks(self, upload_key: str) -> list[tuple[int, int, str]]:
        """(offset, size, key) of staged chunk objects, sorted by offset."""
        out = []
        for obj in self._list(f"incoming/{upload_key}/"):
            name = obj["Key"].rsplit("/", 1)[-1]
            if name.isdigit():
                out.append((int(name), int(obj["Size"]), obj["Key"]))
        return sorted(out)

    def _list(self, prefix: str):
        token = None
        while True:
            kw = {"Bucket": self.bucket, "Prefix": self._k(prefix)}
            if token:
                kw["ContinuationToken"] = token
            resp = self.c.list_objects_v2(**kw)
            yield from resp.get("Contents", [])
            if not resp.get("IsTruncated"):
                return
            token = resp.get("NextContinuationToken")

    def part_size(self, upload_key: str) -> int:
        total = 0
        for off, size, _ in self._chunks(upload_key):
            if off != total:
                break  # gap: everything after it is ignored (and replaced on the next write)
            total += size
        return total

    def append_part(self, upload_key: str, offset: int, data: bytes) -> int:
        chunks = self._chunks(upload_key)
        size = 0
        for off, sz, _ in chunks:
            if off != size:
                break
            size += sz
        if offset > size:
            raise ValueError(f"offset {offset} beyond received bytes {size}")
        if offset < size or any(off >= size for off, _, _ in chunks):
            if offset < size and offset not in {off for off, _, _ in chunks}:
                raise ValueError(f"offset {offset} inside a stored chunk")
            for off, _, key in chunks:
                if off >= offset:
                    self.c.delete_object(Bucket=self.bucket, Key=key)
        self.c.put_object(Bucket=self.bucket, Key=self._k(f"incoming/{upload_key}/{offset:015d}"), Body=data,
                          ContentType="application/octet-stream", **self.sse)
        return offset + len(data)

    def read_part_head(self, upload_key: str, n: int = 64) -> bytes:
        chunks = self._chunks(upload_key)
        if not chunks or chunks[0][0] != 0:
            return b""
        return self.c.get_object(Bucket=self.bucket, Key=chunks[0][2], Range=f"bytes=0-{n - 1}")["Body"].read()

    def discard_part(self, upload_key: str) -> None:
        for _, _, key in self._chunks(upload_key):
            self.c.delete_object(Bucket=self.bucket, Key=key)

    def finalize(self, upload_key: str, final_key: str, content_type: str = "application/octet-stream") -> tuple[str, int]:
        chunks = self._chunks(upload_key)
        h, size = hashlib.sha256(), 0
        with tempfile.NamedTemporaryFile(prefix="mc_up_", dir=_staging_dir()) as tmp:
            for off, _, key in chunks:
                if off != size:
                    raise ValueError("non-contiguous upload")
                body = self.c.get_object(Bucket=self.bucket, Key=key)["Body"]
                for block in iter(lambda: body.read(READ_BLOCK), b""):
                    h.update(block)
                    tmp.write(block)
                    size += len(block)
            tmp.flush()
            self.put_file(final_key, Path(tmp.name), content_type)
        self.discard_part(upload_key)
        return h.hexdigest(), size

    def exists(self, key: str) -> bool:
        return self.object_size(key) is not None

    def object_size(self, key: str) -> int | None:
        from botocore.exceptions import ClientError

        try:
            return int(self.c.head_object(Bucket=self.bucket, Key=self._k(key))["ContentLength"])
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
                return None
            raise

    def put_file(self, key: str, path: Path, content_type: str = "application/octet-stream") -> None:
        self.c.upload_file(str(path), self.bucket, self._k(key),
                           ExtraArgs={"ContentType": content_type or "application/octet-stream", **self.sse})

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        self.c.put_object(Bucket=self.bucket, Key=self._k(key), Body=data, ContentType=content_type, **self.sse)

    def download_to(self, key: str, dest: Path) -> None:
        self.c.download_file(self.bucket, self._k(key), str(dest))

    def iter_range(self, key: str, start: int, end: int) -> Iterator[bytes]:
        body = self.c.get_object(Bucket=self.bucket, Key=self._k(key), Range=f"bytes={start}-{end}")["Body"]
        yield from iter(lambda: body.read(READ_BLOCK), b"")

    def delete(self, key: str) -> None:
        self.c.delete_object(Bucket=self.bucket, Key=self._k(key))

    def delete_prefix(self, prefix: str) -> None:
        keys = [o["Key"] for o in self._list(prefix.rstrip("/") + "/")]
        for i in range(0, len(keys), 1000):
            self.c.delete_objects(Bucket=self.bucket, Delete={"Objects": [{"Key": k} for k in keys[i:i + 1000]],
                                                               "Quiet": True})

    def list_keys(self, prefix: str) -> Iterator[str]:
        for o in self._list(prefix):
            yield o["Key"][len(self.prefix):]

    def healthy(self) -> bool:
        try:
            self.c.head_bucket(Bucket=self.bucket)
            return True
        except Exception:
            return False


_storage: Storage | None = None
_storage_sig: tuple | None = None


def get_storage() -> Storage:
    global _storage, _storage_sig
    s = get_settings()
    sig = (s.storage_backend, str(s.storage_root.resolve()), s.s3_bucket, s.s3_endpoint_url, s.s3_prefix)
    if _storage is None or _storage_sig != sig:
        if s.storage_backend == "s3":
            _storage = S3Storage(s.s3_bucket, region=s.s3_region, endpoint_url=s.s3_endpoint_url,
                                 access_key_id=s.s3_access_key_id, secret_access_key=s.s3_secret_access_key,
                                 sse=s.s3_sse, kms_key_id=s.s3_kms_key_id, prefix=s.s3_prefix)
        else:
            _storage = LocalStorage(s.storage_root)
        _storage_sig = sig
    return _storage


def set_storage_for_tests(storage: Storage | None) -> None:
    global _storage, _storage_sig
    _storage = storage
    s = get_settings()
    _storage_sig = (s.storage_backend, str(s.storage_root.resolve()), s.s3_bucket, s.s3_endpoint_url, s.s3_prefix)
