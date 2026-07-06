"""Runtime configuration for vid2summary."""
from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path


def _csv_env(name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = os.getenv(name)
    if not raw:
        return default
    return tuple(item.strip().lower() for item in raw.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    """Application settings with conservative local defaults."""

    output_base: Path = Path(os.getenv("VID2SUMMARY_OUTPUT_DIR", "vid2summary-out"))
    max_upload_bytes: int = int(os.getenv("VID2SUMMARY_MAX_UPLOAD_MB", "2048")) * 1024 * 1024
    task_ttl_seconds: int = int(os.getenv("VID2SUMMARY_TASK_TTL_SECONDS", "86400"))
    command_timeout_seconds: int = int(os.getenv("VID2SUMMARY_COMMAND_TIMEOUT_SECONDS", "1800"))
    max_concurrent_jobs: int = int(os.getenv("VID2SUMMARY_MAX_CONCURRENT_JOBS", "1"))
    allowed_video_hosts: tuple[str, ...] = field(
        default_factory=lambda: _csv_env(
            "VID2SUMMARY_ALLOWED_VIDEO_HOSTS",
            (
                "youtube.com",
                "www.youtube.com",
                "youtu.be",
                "bilibili.com",
                "www.bilibili.com",
                "vimeo.com",
                "www.vimeo.com",
            ),
        )
    )
    allowed_llm_hosts: tuple[str, ...] = field(
        default_factory=lambda: _csv_env(
            "VID2SUMMARY_ALLOWED_LLM_HOSTS",
            (
                "api.openai.com",
                "api.siliconflow.cn",
                "api.anthropic.com",
                "openrouter.ai",
            ),
        )
    )
    allowed_upload_extensions: tuple[str, ...] = (
        ".mp4",
        ".mov",
        ".m4v",
        ".webm",
        ".mkv",
        ".avi",
    )


settings = Settings()
