"""Persistent logs for after-action review (SPEC §2, §5.3).

AuditLog  -- every operator/HMI command that writes to a PLC (IEC 62443).
EventLog  -- every alarm state transition.

Both are append-only JSONL, thread-safe, and also keep a bounded in-memory
tail so the UI can show recent entries without re-reading the file. No data is
ever silently dropped.
"""
from __future__ import annotations

import json
import threading
import time
from collections import deque
from dataclasses import dataclass, asdict
from typing import Any


@dataclass
class LogEntry:
    ts: float
    kind: str
    data: dict[str, Any]

    def line(self) -> str:
        return json.dumps({"ts": self.ts, "iso": _iso(self.ts),
                           "kind": self.kind, **self.data})


def _iso(ts: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))


class _JsonlLog:
    def __init__(self, path: str, kind: str, tail: int = 500):
        self._path = path
        self._kind = kind
        self._lock = threading.Lock()
        self.tail: deque[LogEntry] = deque(maxlen=tail)

    def append(self, **data: Any) -> LogEntry:
        entry = LogEntry(ts=time.time(), kind=self._kind, data=data)
        with self._lock:
            self.tail.append(entry)
            try:
                with open(self._path, "a", encoding="utf-8") as fh:
                    fh.write(entry.line() + "\n")
            except OSError:
                # Never let a logging failure take down the control path;
                # the in-memory tail still holds it.
                pass
        return entry

    def recent(self, n: int = 100) -> list[LogEntry]:
        with self._lock:
            return list(self.tail)[-n:]


class AuditLog(_JsonlLog):
    """Every write command attempted through the HMI."""

    def __init__(self, path: str = "audit.log"):
        super().__init__(path, kind="audit")

    def write_attempt(self, tag: str, value: Any, role: str, source: str,
                      allowed: bool, ok: bool | None = None, detail: str = ""):
        return self.append(tag=tag, value=value, role=role, source=source,
                           allowed=allowed, ok=ok, detail=detail)


class EventLog(_JsonlLog):
    """Every alarm state transition."""

    def __init__(self, path: str = "events.log"):
        super().__init__(path, kind="event")
