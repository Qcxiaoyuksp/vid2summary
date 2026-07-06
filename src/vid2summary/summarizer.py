"""LLM-powered video summarization.

Takes the extracted keyframes + transcript and generates a structured
summary via an OpenAI-compatible API (supports GPT-4o, Claude, etc.).
"""
from __future__ import annotations

import base64
import os
import time
from collections.abc import Callable
from typing import TypeVar

from openai import OpenAI


T = TypeVar("T")


class SummaryError(RuntimeError):
    """Raised when the LLM summary call cannot be completed."""


def _is_transient_error(exc: Exception) -> bool:
    if isinstance(exc, TimeoutError):
        return True
    status_code = getattr(exc, "status_code", None)
    if status_code in (408, 409, 425, 429) or (isinstance(status_code, int) and status_code >= 500):
        return True
    name = exc.__class__.__name__.lower()
    return any(token in name for token in ("timeout", "connection", "rate", "apierror"))


def retry_call(
    fn: Callable[[], T],
    *,
    attempts: int = 3,
    initial_delay: float = 1.0,
) -> T:
    """Run a callable with bounded retries for transient provider failures."""
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Exception as exc:
            last_error = exc
            if attempt >= attempts or not _is_transient_error(exc):
                raise
            if initial_delay > 0:
                time.sleep(initial_delay * (2 ** (attempt - 1)))
    raise SummaryError(str(last_error) if last_error else "summary generation failed")


def _encode_image(path: str) -> str:
    """Base64-encode an image file for the OpenAI vision API."""
    with open(path, "rb") as f:
        return base64.b64encode(f.read()).decode("utf-8")


def _build_messages(
    frames_dir: str,
    frame_files: list[str],
    transcript: str,
    language: str = "中文",
    why: str | None = None,
    max_images: int = 20,
) -> list[dict]:
    """Build a multi-modal message array (text + images) for the LLM.

    If there are more frames than `max_images`, we uniformly sample
    to stay within context limits while covering the full video.
    """
    # Sample frames if too many
    if len(frame_files) > max_images:
        step = len(frame_files) / max_images
        indices = [int(i * step) for i in range(max_images)]
        sampled = [frame_files[i] for i in indices]
    else:
        sampled = frame_files

    # Build the system prompt
    perspective = ""
    if why:
        perspective = f"\n\n用户特别关注：{why}\n请重点围绕这个角度进行分析。"

    system_prompt = f"""你是一个专业的视频内容分析助手。你的任务是基于视频的关键帧截图和音频转录文本，生成一份结构化的视频摘要。

请用{language}回答。{perspective}

请按以下结构输出摘要：

## 📋 视频概述
简要描述视频的主题、类型和整体内容。

## 🔑 核心要点
列出视频中最重要的 3-5 个关键信息点。

## 📝 详细内容
按时间顺序或逻辑顺序，详细描述视频的主要内容。

## 💡 总结与洞察
对视频内容做出总结，并提供你的分析洞察。"""

    # Build user message content
    content: list[dict] = []

    # Add text context
    text_parts = ["以下是视频的关键帧截图和转录文本，请生成视频摘要。\n"]
    if transcript:
        text_parts.append(f"## 音频转录文本\n\n{transcript}\n")
    else:
        text_parts.append("（该视频没有可用的音频转录文本）\n")
    text_parts.append(f"\n## 关键帧截图（共 {len(sampled)} 帧）\n")

    content.append({"type": "text", "text": "\n".join(text_parts)})

    # Add images
    for fname in sampled:
        img_path = os.path.join(frames_dir, fname)
        if os.path.exists(img_path):
            b64 = _encode_image(img_path)
            content.append({
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/jpeg;base64,{b64}",
                    "detail": "low",  # save tokens
                },
            })

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": content},
    ]


def generate_summary(
    frames_dir: str,
    frame_files: list[str],
    transcript: str,
    *,
    api_key: str,
    base_url: str = "https://api.openai.com/v1",
    model: str = "gpt-4o-mini",
    language: str = "中文",
    why: str | None = None,
) -> str:
    """Call the LLM to generate a video summary.

    Args:
        frames_dir: Directory containing frame images.
        frame_files: List of frame filenames (sorted).
        transcript: The transcript text.
        api_key: OpenAI-compatible API key.
        base_url: API base URL (default: OpenAI).
        model: Model name.
        language: Output language.
        why: Optional analysis perspective.

    Returns:
        The generated summary as a markdown string.
    """
    client = OpenAI(api_key=api_key, base_url=base_url)

    messages = _build_messages(
        frames_dir=frames_dir,
        frame_files=frame_files,
        transcript=transcript,
        language=language,
        why=why,
    )

    def create_completion():
        return client.chat.completions.create(
            model=model,
            messages=messages,
            max_tokens=4096,
            temperature=0.3,
            timeout=300.0,
        )

    try:
        response = retry_call(create_completion)
    except Exception as exc:
        raise SummaryError(f"LLM summary failed: {exc}") from exc

    return response.choices[0].message.content or "(No summary generated)"
