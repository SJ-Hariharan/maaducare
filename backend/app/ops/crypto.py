"""Streaming authenticated encryption for backup files (AES-256-GCM, 1 MiB chunks).

Format ``MCB1``: magic(4) | nonce_prefix(8) | repeated [ciphertext_len(4, big-endian) | ciphertext+tag].
Chunk *i* uses nonce = prefix || i (4 bytes) and AAD = magic || prefix || i || final_flag, so reordering,
truncation (missing final chunk) and splicing between files are all detected on decryption.
The 32-byte key comes from ``MC_BACKUP_KEY`` / ``MC_BACKUP_KEY_FILE`` (base64) and is never written next
to the backups.
"""
from __future__ import annotations

import base64
import hashlib
import os
import struct
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"MCB1"
CHUNK = 1024 * 1024


class BackupCryptoError(Exception):
    pass


def load_key(b64: str) -> bytes:
    try:
        key = base64.b64decode(b64, validate=True)
    except Exception:
        raise BackupCryptoError("MC_BACKUP_KEY is not valid base64") from None
    if len(key) != 32:
        raise BackupCryptoError("MC_BACKUP_KEY must decode to 32 bytes")
    return key


def new_key() -> str:
    return base64.b64encode(os.urandom(32)).decode()


def _aad(prefix: bytes, i: int, final: bool) -> bytes:
    return MAGIC + prefix + struct.pack(">IB", i, 1 if final else 0)


def encrypt_file(src: Path, dst: Path, key: bytes) -> dict:
    aes, prefix = AESGCM(key), os.urandom(8)
    plain_h, size = hashlib.sha256(), src.stat().st_size
    with open(src, "rb") as fi, open(dst, "wb") as fo:
        fo.write(MAGIC + prefix)
        i, done = 0, 0
        while True:
            block = fi.read(CHUNK)
            done += len(block)
            final = done >= size
            plain_h.update(block)
            ct = aes.encrypt(prefix + struct.pack(">I", i), block, _aad(prefix, i, final))
            fo.write(struct.pack(">I", len(ct)) + ct)
            i += 1
            if final:
                break
            if i >= 2**32 - 1:
                raise BackupCryptoError("file too large")
    os.chmod(dst, 0o600)
    return {"plain_sha256": plain_h.hexdigest(), "plain_bytes": size, "cipher_sha256": sha256(dst),
            "cipher_bytes": dst.stat().st_size}


def decrypt_file(src: Path, dst: Path | None, key: bytes) -> str:
    """Decrypt (to ``dst``, or only verify when None). Returns the plaintext SHA-256."""
    aes, h = AESGCM(key), hashlib.sha256()
    fo = open(dst, "wb") if dst else None
    try:
        with open(src, "rb") as fi:
            head = fi.read(12)
            if len(head) != 12 or head[:4] != MAGIC:
                raise BackupCryptoError("not a MaaduCare backup file")
            prefix, i, saw_final = head[4:], 0, False
            while True:
                ln = fi.read(4)
                if not ln:
                    break
                if saw_final:
                    raise BackupCryptoError("data after final chunk")
                (n,) = struct.unpack(">I", ln)
                ct = fi.read(n)
                if len(ct) != n:
                    raise BackupCryptoError("truncated chunk")
                for final in (False, True):
                    try:
                        block = aes.decrypt(prefix + struct.pack(">I", i), ct, _aad(prefix, i, final))
                        saw_final = final
                        break
                    except Exception:
                        block = None
                if block is None:
                    raise BackupCryptoError(f"authentication failed at chunk {i} (wrong key or modified file)")
                h.update(block)
                if fo:
                    fo.write(block)
                i += 1
            if not saw_final:
                raise BackupCryptoError("backup is truncated (final chunk missing)")
    finally:
        if fo:
            fo.close()
    return h.hexdigest()


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(CHUNK), b""):
            h.update(b)
    return h.hexdigest()
