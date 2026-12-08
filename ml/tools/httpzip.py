"""Read members of a large remote ZIP through HTTP range requests (no full download)."""
import io, threading, time, urllib.request, zipfile
from collections import deque

_LOCK, _SENT, RATE_PER_MIN = threading.Lock(), deque(), 110  # Zenodo allows 133 requests/min; stay below it


def _throttle():
    """Process-wide limiter shared by all threads: at most RATE_PER_MIN requests in any 60 s window."""
    while True:
        with _LOCK:
            now = time.monotonic()
            while _SENT and now - _SENT[0] > 60:
                _SENT.popleft()
            if len(_SENT) < RATE_PER_MIN:
                _SENT.append(now)
                return
            wait = 60 - (now - _SENT[0]) + 0.05
        time.sleep(wait)

class HttpRangeFile(io.RawIOBase):
    def __init__(self, url, block=1 << 20):
        self.url, self.pos, self.block, self.cache = url, 0, block, {}
        _throttle()
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=60) as r:
            self.size = int(r.headers["Content-Length"])
            assert r.headers.get("Accept-Ranges", "bytes") == "bytes"
        self.fetched = 0
    def seekable(self): return True
    def readable(self): return True
    def tell(self): return self.pos
    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else self.pos + off if whence == 1 else self.size + off
        return self.pos
    def _get(self, start, end, tries=8):
        import time, http.client, urllib.error
        for k in range(tries):
            try:
                _throttle()
                req = urllib.request.Request(self.url, headers={"Range": f"bytes={start}-{end - 1}"})
                with urllib.request.urlopen(req, timeout=120) as r:
                    data = r.read()
                if len(data) != end - start:
                    raise http.client.IncompleteRead(data, end - start - len(data))
                self.fetched += len(data)
                return data
            except (urllib.error.HTTPError, http.client.IncompleteRead, OSError) as e:
                if isinstance(e, urllib.error.HTTPError) and e.code not in (429, 500, 502, 503, 504):
                    raise
                ra = getattr(e, "headers", None) and e.headers.get("Retry-After")
                time.sleep(float(ra) if ra and ra.isdigit() else min(60, 2 ** k))
        raise IOError(f"range read failed after {tries} tries")
    def read(self, n=-1):
        if n < 0: n = self.size - self.pos
        n = min(n, self.size - self.pos)
        if n <= 0: return b""
        data = self._get(self.pos, self.pos + n)
        self.pos += len(data)
        return data
    def readinto(self, b):
        d = self.read(len(b)); b[:len(d)] = d; return len(d)

def open_remote_zip(url):
    f = HttpRangeFile(url)
    return zipfile.ZipFile(io.BufferedReader(f, buffer_size=1 << 20)), f
