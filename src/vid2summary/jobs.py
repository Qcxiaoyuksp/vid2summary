"""Job management boundary for video processing tasks."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
import time
import uuid
from typing import Any, Callable

from vid2summary.core import ProcessResult, process_video
from vid2summary.summarizer import generate_summary
from vid2summary.tasks import cleanup_expired_tasks, new_task_state


ProcessVideoFn = Callable[..., ProcessResult]
GenerateSummaryFn = Callable[..., str]


@dataclass(frozen=True)
class JobPayload:
    source: str
    language: str
    why: str | None
    api_key: str
    base_url: str
    model: str
    scene: float
    max_frames: int


class LocalJobManager:
    """In-process job manager used by the local single-user deployment."""

    def __init__(
        self,
        *,
        output_base: str | Path,
        ttl_seconds: int,
        max_concurrent_jobs: int,
        process_video_fn: ProcessVideoFn = process_video,
        generate_summary_fn: GenerateSummaryFn = generate_summary,
    ) -> None:
        self.output_base = Path(output_base)
        self.ttl_seconds = ttl_seconds
        self.tasks: dict[str, dict[str, Any]] = {}
        self._semaphore = asyncio.Semaphore(max_concurrent_jobs)
        self._process_video = process_video_fn
        self._generate_summary = generate_summary_fn

    def reserve(self) -> tuple[str, str]:
        task_id = uuid.uuid4().hex[:12]
        out_dir = self.output_base / task_id
        out_dir.mkdir(parents=True, exist_ok=True)
        return task_id, str(out_dir)

    def submit(self, payload: JobPayload, *, task_id: str | None = None, start: bool = True) -> str:
        if task_id is None:
            task_id, out_dir_str = self.reserve()
        else:
            out_dir = self.output_base / task_id
            out_dir.mkdir(parents=True, exist_ok=True)
            out_dir_str = str(out_dir)
        task = new_task_state(payload.source, out_dir_str, self.ttl_seconds)
        task["status"] = "queued"
        self.tasks[task_id] = task
        if start:
            asyncio.create_task(self.run_job(task_id, payload))
        return task_id

    def get(self, task_id: str) -> dict[str, Any]:
        return self.tasks[task_id]

    def has(self, task_id: str) -> bool:
        return task_id in self.tasks

    def cleanup(self) -> list[str]:
        return cleanup_expired_tasks(self.tasks)

    async def run_job(self, task_id: str, payload: JobPayload | None = None) -> None:
        if task_id not in self.tasks:
            raise KeyError(task_id)
        task = self.tasks[task_id]
        if payload is None:
            payload = JobPayload(
                source=task["source"],
                language=task.get("language", "中文"),
                why=task.get("why"),
                api_key=task.get("api_key", ""),
                base_url=task.get("base_url", "https://api.openai.com/v1"),
                model=task.get("model", "gpt-4o-mini"),
                scene=float(task.get("scene", 0.3)),
                max_frames=int(task.get("max_frames", 150)),
            )
        task.update(
            {
                "payload": payload,
                "language": payload.language,
                "why": payload.why,
                "base_url": payload.base_url,
                "model": payload.model,
                "scene": payload.scene,
                "max_frames": payload.max_frames,
            }
        )

        def on_progress(step: int, status: str, message: str) -> None:
            task["progress"].append(
                {
                    "step": step,
                    "status": status,
                    "message": message,
                }
            )
            task["updated_at"] = time.time()

        try:
            task["status"] = "processing"
            async with self._semaphore:
                result: ProcessResult = await asyncio.to_thread(
                    self._process_video,
                    payload.source,
                    task["out_dir"],
                    scene=payload.scene,
                    max_frames=payload.max_frames,
                    on_progress=on_progress,
                )

                on_progress(5, "active", "正在生成 AI 摘要...")
                summary = await asyncio.to_thread(
                    self._generate_summary,
                    result.frames_dir,
                    result.frame_files or [],
                    result.transcript_text,
                    api_key=payload.api_key,
                    base_url=payload.base_url,
                    model=payload.model,
                    language=payload.language,
                    why=payload.why,
                )
                on_progress(5, "done", "摘要生成完成")

            summary_path = Path(task["out_dir"]) / "summary.md"
            summary_path.write_text(summary, encoding="utf-8")
            task["status"] = "done"
            task["result"] = {
                "task_id": task_id,
                "frames": result.frame_files or [],
                "frame_count": result.frame_count,
                "extracted_frames": result.extracted_frames,
                "duration": result.duration,
                "transcript": result.transcript_text,
                "transcript_note": result.transcript_note,
                "summary": summary,
                "source": payload.source,
                "out_dir": task["out_dir"],
            }
            task["progress"].append({"step": "complete", "task_id": task_id})
            task["updated_at"] = time.time()
        except Exception as exc:
            task["status"] = "error"
            task["error"] = str(exc)
            task["updated_at"] = time.time()
            task["progress"].append(
                {
                    "step": "error",
                    "status": "error",
                    "message": f"失败: {str(exc)}",
                }
            )
