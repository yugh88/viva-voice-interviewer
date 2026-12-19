"""JSON structured logs. Every line carries session_id / turn_seq / worker_id when known.
Transcript text never goes to logs (PII); it lives in the database only."""

from __future__ import annotations

import contextvars
import json
import logging
import os
import sys
import time

session_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("session_id", default=None)
turn_seq_var: contextvars.ContextVar[int | None] = contextvars.ContextVar("turn_seq", default=None)
worker_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("worker_id", default=None)


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str) -> None:
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        d = {
            "ts": round(time.time(), 3),
            "level": record.levelname.lower(),
            "service": self.service,
            "logger": record.name,
            "msg": record.getMessage(),
            "session_id": getattr(record, "session_id", None) or session_id_var.get(),
            "turn_seq": getattr(record, "turn_seq", None) or turn_seq_var.get(),
            "worker_id": getattr(record, "worker_id", None) or worker_id_var.get(),
        }
        if record.exc_info:
            d["exc"] = self.formatException(record.exc_info)[-2000:]
        return json.dumps({k: v for k, v in d.items() if v is not None})


def setup_logging(service: str) -> None:
    if os.environ.get("VIVA_PLAIN_LOGS"):
        logging.basicConfig(level=logging.INFO)
        return
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonFormatter(service))
    root = logging.getLogger()
    root.handlers[:] = [h]
    root.setLevel(logging.INFO)
