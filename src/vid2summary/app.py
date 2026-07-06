"""FastAPI application — web server for vid2summary.

Provides:
  POST /api/process     — submit a video URL or upload a file
  GET  /api/progress/{id} — SSE stream of real-time progress
  GET  /api/result/{id}   — final result (frames, transcript, summary)
  GET  /api/frames/{id}/{file} — serve individual frame images
  GET  /                  — the web UI
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from vid2summary.config import settings
from vid2summary.jobs import JobPayload, LocalJobManager
from vid2summary.security import SecurityError, normalize_base_url, safe_upload_filename, validate_video_url

# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------

app = FastAPI(title="vid2summary", version="0.1.0")

# Base output directory
_OUTPUT_BASE = str(
    settings.output_base
    if settings.output_base.is_absolute()
    else Path(os.getcwd()) / settings.output_base
)

# Static files directory
_STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")

_job_manager = LocalJobManager(
    output_base=_OUTPUT_BASE,
    ttl_seconds=settings.task_ttl_seconds,
    max_concurrent_jobs=settings.max_concurrent_jobs,
)


# ---------------------------------------------------------------------------
# Static files & SPA fallback
# ---------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
async def index():
    html_path = os.path.join(_STATIC_DIR, "index.html")
    with open(html_path, encoding="utf-8") as f:
        return HTMLResponse(content=f.read())


app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")


def _cleanup_tasks() -> None:
    _job_manager.cleanup()


def _resolve_frame_path(
    task_id: str,
    filename: str,
    tasks: dict[str, dict[str, Any]],
    output_base: str,
) -> Path:
    if task_id not in tasks or len(task_id) > 64:
        raise HTTPException(404, "Frame not found")
    safe_name = Path(filename).name
    if safe_name != filename or not safe_name.startswith("frame_") or not safe_name.endswith(".jpg"):
        raise HTTPException(404, "Frame not found")
    frame_path = Path(output_base, task_id, "frames", safe_name).resolve()
    frames_dir = Path(output_base, task_id, "frames").resolve()
    if frames_dir not in frame_path.parents or not frame_path.exists():
        raise HTTPException(404, "Frame not found")
    return frame_path


@app.on_event("startup")
async def _start_cleanup_loop() -> None:
    async def loop() -> None:
        while True:
            _cleanup_tasks()
            await asyncio.sleep(300)

    asyncio.create_task(loop())


async def _save_upload_to_disk(
    upload: UploadFile,
    out_dir: str,
    *,
    max_bytes: int = settings.max_upload_bytes,
) -> str:
    """Stream an UploadFile to disk with extension and size checks."""
    os.makedirs(out_dir, exist_ok=True)
    safe_name = safe_upload_filename(upload.filename)
    upload_path = Path(out_dir, safe_name).resolve()
    base_dir = Path(out_dir).resolve()
    if base_dir not in upload_path.parents:
        raise ValueError("Invalid upload path")

    written = 0
    try:
        with open(upload_path, "wb") as f:
            while True:
                chunk = await upload.read(1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > max_bytes:
                    raise ValueError(
                        f"Uploaded file exceeds the {max_bytes // (1024 * 1024)} MB limit"
                    )
                f.write(chunk)
    except Exception:
        try:
            upload_path.unlink()
        except OSError:
            pass
        raise

    return str(upload_path)


# ---------------------------------------------------------------------------
# API: submit a task
# ---------------------------------------------------------------------------

@app.post("/api/process")
async def api_process(request: Request):
    """Accept a video URL (JSON) or an uploaded file (FormData), start processing.

    JSON body fields:
      url, language, perspective, api_key, base_url, model, scene_threshold, max_frames

    FormData fields:
      file, language, perspective, api_key, base_url, model, scene_threshold, max_frames
    """
    _job_manager.cleanup()
    content_type = request.headers.get("content-type", "")

    video_source = ""
    upload: UploadFile | None = None
    language = "中文"
    perspective: str | None = None
    api_key = ""
    base_url = "https://api.openai.com/v1"
    model = "gpt-4o-mini"
    scene = 0.30
    max_frames = 150

    if "application/json" in content_type:
        # JSON body (URL mode)
        body = await request.json()
        video_source = body.get("url", "")
        language = body.get("language", "中文")
        perspective = body.get("perspective") or None
        api_key = body.get("api_key", "")
        base_url = body.get("base_url", "https://api.openai.com/v1")
        model = body.get("model", "gpt-4o-mini")
        scene = float(body.get("scene_threshold", 0.30))
        max_frames = int(body.get("max_frames", 150))
    else:
        # FormData (file upload mode)
        form = await request.form()
        maybe_upload = form.get("file")
        if maybe_upload and hasattr(maybe_upload, "read"):
            upload = maybe_upload
        video_source = form.get("url", "") or ""
        language = form.get("language", "中文")
        perspective = form.get("perspective") or None
        api_key = form.get("api_key", "")
        base_url = form.get("base_url", "https://api.openai.com/v1")
        model = form.get("model", "gpt-4o-mini")
        scene = float(form.get("scene_threshold", 0.30))
        max_frames = int(form.get("max_frames", 150))

    if not video_source and not upload:
        raise HTTPException(400, detail="Provide either a URL or a file upload.")

    if not api_key:
        raise HTTPException(400, detail="API Key is required for summary generation.")

    try:
        base_url = normalize_base_url(base_url)
        if video_source.startswith(("http://", "https://")):
            video_source = validate_video_url(video_source)
    except SecurityError as exc:
        raise HTTPException(400, detail=str(exc)) from exc

    reserved_task_id: str | None = None

    # If file upload, save to disk
    if upload:
        try:
            reserved_task_id, task_out = _job_manager.reserve()
            video_source = await _save_upload_to_disk(upload, task_out)
        except (SecurityError, ValueError) as exc:
            raise HTTPException(400, detail=str(exc)) from exc

    # Map language codes to display names for the summarizer
    lang_map = {
        "zh": "中文", "en": "English", "ja": "日本語",
        "ko": "한국어", "auto": "Auto",
    }
    display_lang = lang_map.get(language, language)

    payload = JobPayload(
        source=video_source,
        language=display_lang,
        why=perspective,
        api_key=api_key,
        base_url=base_url,
        model=model,
        scene=scene,
        max_frames=max_frames,
    )
    task_id = _job_manager.submit(payload, task_id=reserved_task_id)

    return {"task_id": task_id}


# ---------------------------------------------------------------------------
# API: Test LLM Connection
# ---------------------------------------------------------------------------

@app.post("/api/test_llm")
async def api_test_llm(request: Request):
    """Test the LLM configuration."""
    body = await request.json()
    api_key = body.get("api_key", "")
    base_url = body.get("base_url", "https://api.openai.com/v1")
    model = body.get("model", "gpt-4o-mini")

    if not api_key:
        raise HTTPException(400, detail="需要填写 API Key 才能进行测试")

    try:
        base_url = normalize_base_url(base_url)
    except SecurityError as exc:
        raise HTTPException(400, detail=str(exc)) from exc

    from openai import AsyncOpenAI
    try:
        client = AsyncOpenAI(api_key=api_key, base_url=base_url)
        response = await client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": "Hi"}],
            timeout=60.0,
            stream=True,
        )
        # 只要能成功建立流式连接并收到第一个块，即代表鉴权和模型均有效
        async for chunk in response:
            break
            
        return {"status": "ok", "message": "测试成功：大模型连接正常"}
    except Exception as e:
        raise HTTPException(400, detail=f"连接失败: {str(e)}")


# ---------------------------------------------------------------------------
# API: SSE progress stream
# ---------------------------------------------------------------------------

@app.get("/api/progress/{task_id}")
async def api_progress(task_id: str):
    """Server-Sent Events stream for real-time progress updates."""
    _cleanup_tasks()
    if not _job_manager.has(task_id):
        raise HTTPException(404, "Task not found")

    async def event_stream():
        task = _job_manager.get(task_id)
        sent = 0
        while True:
            # Send any new progress events
            while sent < len(task["progress"]):
                event = task["progress"][sent]
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                sent += 1
                # Stop if complete or error
                if event.get("step") in ("complete", "error"):
                    return

            # Check if task finished between polls
            if task["status"] in ("done", "error") and sent >= len(task["progress"]):
                return

            await asyncio.sleep(0.3)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ---------------------------------------------------------------------------
# API: get result
# ---------------------------------------------------------------------------

@app.get("/api/result/{task_id}")
async def api_result(task_id: str):
    """Return the full result once processing is complete."""
    _cleanup_tasks()
    if not _job_manager.has(task_id):
        raise HTTPException(404, "Task not found")

    task = _job_manager.get(task_id)
    if task["status"] == "processing":
        return {"status": "processing"}
    if task["status"] == "error":
        raise HTTPException(500, task["error"])

    return task["result"]


# ---------------------------------------------------------------------------
# API: serve frame images
# ---------------------------------------------------------------------------

@app.get("/api/frames/{task_id}/{filename}")
async def api_frame(task_id: str, filename: str):
    """Serve an individual frame image."""
    _cleanup_tasks()
    frame_path = _resolve_frame_path(task_id, filename, _job_manager.tasks, _OUTPUT_BASE)
    return FileResponse(str(frame_path), media_type="image/jpeg")


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def cli_main():
    """Start the vid2summary web server."""
    parser = argparse.ArgumentParser(
        prog="vid2summary",
        description="vid2summary — AI-powered video summary generator",
    )
    parser.add_argument(
        "--host", default="127.0.0.1",
        help="Host to bind to (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port", type=int, default=8765,
        help="Port to listen on (default: 8765)",
    )
    args = parser.parse_args()

    import uvicorn

    print(f"\n  🎬 vid2summary is starting...")
    print(f"  🌐 Open http://{args.host}:{args.port} in your browser\n")

    uvicorn.run(
        "vid2summary.app:app",
        host=args.host,
        port=args.port,
        reload=False,
        log_level="info",
    )


if __name__ == "__main__":
    cli_main()
