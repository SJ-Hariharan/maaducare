"""Sliding-window rate limiting shared by every API instance (Redis), with an in-process fallback.

Keys are hashed before use, so Redis never holds phone numbers or IP addresses in clear text.
If Redis is unreachable the in-process limiter is used for that request and a warning is logged:
limits then apply per API instance only, which is weaker but never unlimited.
"""
from __future__ import annotations

import hashlib
import ipaddress
import logging
import threading
import time
import uuid
from collections import defaultdict, deque

from fastapi import Request

from app.core.config import get_settings

log = logging.getLogger("maaducare.ratelimit")
_MAX_KEYS = 50_000


def _h(key: str) -> str:
    return hashlib.sha256(f"maaducare-rl:{key}".encode()).hexdigest()[:40]


class MemoryLimiter:
    def __init__(self):
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def _trim(self, key: str, window_s: int, now: float) -> deque | None:
        q = self._hits.get(key)
        if q is None:
            return None
        while q and now - q[0] > window_s:
            q.popleft()
        if not q:
            self._hits.pop(key, None)
            return None
        return q

    def count(self, key: str, window_s: int) -> int:
        with self._lock:
            q = self._trim(_h(key), window_s, time.monotonic())
            return len(q) if q else 0

    def hit(self, key: str, window_s: int) -> int:
        k, now = _h(key), time.monotonic()
        with self._lock:
            if len(self._hits) > _MAX_KEYS:  # bound memory
                for old in [x for x, q in self._hits.items() if not q or now - q[-1] > 3600]:
                    self._hits.pop(old, None)
            self._trim(k, window_s, now)
            self._hits[k].append(now)
            return len(self._hits[k])

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(_h(key), None)

    def size(self) -> int:
        return len(self._hits)


class RedisLimiter:
    def __init__(self, url: str):
        from redis import Redis

        self._r = Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1)

    def count(self, key: str, window_s: int) -> int:
        k, now = f"rl:{_h(key)}", time.time()
        p = self._r.pipeline()
        p.zremrangebyscore(k, 0, now - window_s)
        p.zcard(k)
        return int(p.execute()[1])

    def hit(self, key: str, window_s: int) -> int:
        k, now = f"rl:{_h(key)}", time.time()
        p = self._r.pipeline()
        p.zremrangebyscore(k, 0, now - window_s)
        p.zadd(k, {f"{now}:{uuid.uuid4().hex[:8]}": now})
        p.zcard(k)
        p.expire(k, window_s + 5)
        return int(p.execute()[2])

    def reset(self, key: str) -> None:
        self._r.delete(f"rl:{_h(key)}")


_memory = MemoryLimiter()
_redis: RedisLimiter | None = None
_redis_url: str | None = None


def _backends():
    global _redis, _redis_url
    s = get_settings()
    if s.rate_limit_backend == "redis" and not s.jobs_inline:
        if _redis is None or _redis_url != s.redis_url:
            _redis, _redis_url = RedisLimiter(s.redis_url), s.redis_url
        return _redis
    return None


def _call(method: str, *args):
    r = _backends()
    if r is not None:
        try:
            return getattr(r, method)(*args)
        except Exception as e:  # redis.ConnectionError, TimeoutError ...
            log.warning("rate limiter: redis unavailable (%s); using per-process fallback", e.__class__.__name__)
    return getattr(_memory, method)(*args)


def is_limited(key: str, limit: int, window_s: int) -> bool:
    return _call("count", key, window_s) >= limit


def hit(key: str, window_s: int) -> int:
    return _call("hit", key, window_s)


def reset(key: str) -> None:
    _call("reset", key)


def memory_limiter() -> MemoryLimiter:
    return _memory


def client_ip(request: Request) -> str:
    """Client address. X-Forwarded-For is honoured only when the socket peer is a configured trusted proxy;
    the right-most address not belonging to a trusted proxy is used (left-most entries are client-controlled)."""
    peer = request.client.host if request.client else "-"
    proxies = get_settings().trusted_proxies
    if not proxies or not _in(peer, proxies):
        return peer
    xff = request.headers.get("x-forwarded-for", "")
    for part in reversed([p.strip() for p in xff.split(",") if p.strip()]):
        if not _in(part, proxies):
            try:
                return str(ipaddress.ip_address(part))
            except ValueError:
                return peer
    return peer


def _in(addr: str, networks: list[str]) -> bool:
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    for n in networks:
        try:
            if ip in ipaddress.ip_network(n, strict=False):
                return True
        except ValueError:
            continue
    return False
