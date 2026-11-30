"""Data-minimised structured logging.

* ``MC_LOG_FORMAT=json`` emits one JSON object per line (production); ``text`` is for development.
* A redaction filter removes bearer tokens, signed-URL signatures, passwords, connection-string
  credentials and Indian mobile numbers from every message and argument before it is written.
* The request log (app/main.py) records method, path WITHOUT the query string (signed media URLs carry
  their signature in the query), status, duration and a request id. Uvicorn's own access log is disabled
  in the container commands because it logs query strings.
"""
from __future__ import annotations

import json
import logging
import re
import sys
from datetime import datetime, timezone

_PATTERNS = [
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9\-._~+/]+=*"), r"\1[REDACTED]"),
    (re.compile(r"(?i)\b(sig|token|access_token|apikey|api_key|password|secret)=([^&\s\"']+)"), r"\1=[REDACTED]"),
    (re.compile(r"(?i)\"(password|current_password|new_password|access_token|secret_key)\"\s*:\s*\"[^\"]*\""),
     r'"\1":"[REDACTED]"'),
    (re.compile(r"(\b[a-z][a-z0-9+.\-]*://)([^:/@\s]+):([^@\s]+)@"), r"\1\2:[REDACTED]@"),  # scheme://user:pw@
    (re.compile(r"(?<!\d)(?:\+?91[\-\s]?)?[6-9]\d{9}(?!\d)"), "[PHONE]"),
    (re.compile(r"eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"), "[JWT]"),
]


def redact(text: str) -> str:
    for pat, rep in _PATTERNS:
        text = pat.sub(rep, text)
    return text


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # bad format args: keep the raw template only
            msg = str(record.msg)
        record.msg, record.args = redact(msg), ()
        if record.exc_info and not record.exc_text:
            record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
            record.exc_info = None
        elif record.exc_text:
            record.exc_text = redact(record.exc_text)
        return True


class JsonFormatter(logging.Formatter):
    FIELDS = ("request_id", "method", "path", "status", "duration_ms", "client_ip", "event")

    def format(self, record: logging.LogRecord) -> str:
        out = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for f in self.FIELDS:
            v = getattr(record, f, None)
            if v is not None:
                out[f] = v
        if record.exc_text:
            out["exc"] = record.exc_text[-4000:]
        return json.dumps(out, ensure_ascii=False)


def configure(fmt: str = "text", level: str = "INFO") -> None:
    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(RedactingFilter())
    handler.setFormatter(JsonFormatter() if fmt == "json" else
                         logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root.addHandler(handler)
    root.setLevel(level.upper())
    # Uvicorn's access logger prints full URLs including query strings (signed media links).
    logging.getLogger("uvicorn.access").disabled = True
    # httpx/httpcore log full request URLs at INFO (a weather API key travels in the query string).
    for name in ("httpx", "httpcore", "botocore", "boto3", "s3transfer", "urllib3"):
        logging.getLogger(name).setLevel(logging.WARNING)
    for name in ("uvicorn", "uvicorn.error", "rq.worker"):
        lg = logging.getLogger(name)
        lg.handlers = []
        lg.propagate = True
