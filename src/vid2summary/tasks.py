"""Task lifecycle helpers."""
from __future__ import annotations

import shutil
import time
from pathlib import Path
from typing import Any


def new_task_state(source: str, out_dir: str, ttl_seconds: int) -> dict[str, Any]:
    now = time.time()
    return {
        "status": "processing",
        "progress": [],
        "result": None,
        "error": None,
        "source": source,
        "out_dir": out_dir,
        "created_at": now,
        "updated_at": now,
        "expires_at": now + ttl_seconds,
    }


def cleanup_expired_tasks(tasks: dict[str, dict[str, Any]], now: float | None = None) -> list[str]:
    """Remove expired task states and best-effort delete their output dirs."""
    current = time.time() if now is None else now
    removed: list[str] = []
    for task_id, task in list(tasks.items()):
        expires_at = float(task.get("expires_at", 0) or 0)
        if expires_at and expires_at <= current:
            if task.get("status") == "processing":
                ttl = max(expires_at - float(task.get("created_at", current) or current), 60.0)
                task["expires_at"] = current + ttl
                continue
            out_dir = task.get("out_dir")
            if out_dir:
                shutil.rmtree(Path(out_dir), ignore_errors=True)
            removed.append(task_id)
            del tasks[task_id]
    return removed
