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
import shutil
import sys
import tempfile
import urllib.parse
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from vid2summary.core import process_video, ProcessResult
from vid2summary.summarizer import generate_summary

# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------

app = FastAPI(title="vid2summary", version="0.1.0")

# In-memory task store (good enough for a local single-user tool)
_tasks: dict[str, dict[str, Any]] = {}

# Base output directory
_OUTPUT_BASE = os.path.join(os.getcwd(), "vid2summary-out")

# Static files directory
_STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")


# ---------------------------------------------------------------------------
# Static files & SPA fallback
# ---------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
async def index():
    html_path = os.path.join(_STATIC_DIR, "index.html")
    with open(html_path, encoding="utf-8") as f:
        return HTMLResponse(content=f.read())


app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")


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
    content_type = request.headers.get("content-type", "")

    video_source = ""
    uploaded_file_bytes: bytes | None = None
    uploaded_file_name: str = ""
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
        upload: UploadFile | None = form.get("file")
        if upload and hasattr(upload, "read"):
            uploaded_file_bytes = await upload.read()
            uploaded_file_name = upload.filename or "uploaded_video.mp4"
        video_source = form.get("url", "") or ""
        language = form.get("language", "中文")
        perspective = form.get("perspective") or None
        api_key = form.get("api_key", "")
        base_url = form.get("base_url", "https://api.openai.com/v1")
        model = form.get("model", "gpt-4o-mini")
        scene = float(form.get("scene_threshold", 0.30))
        max_frames = int(form.get("max_frames", 150))

    if not video_source and not uploaded_file_bytes:
        raise HTTPException(400, detail="Provide either a URL or a file upload.")

    if not api_key:
        raise HTTPException(400, detail="API Key is required for summary generation.")

    if base_url:
        parsed = urllib.parse.urlparse(base_url)
        if parsed.path in ("", "/"):
            base_url = base_url.rstrip("/") + "/v1"

    task_id = uuid.uuid4().hex[:12]
    task_out = os.path.join(_OUTPUT_BASE, task_id)
    os.makedirs(task_out, exist_ok=True)

    # If file upload, save to disk
    if uploaded_file_bytes:
        upload_path = os.path.join(task_out, uploaded_file_name)
        with open(upload_path, "wb") as f:
            f.write(uploaded_file_bytes)
        video_source = upload_path

    # Map language codes to display names for the summarizer
    lang_map = {
        "zh": "中文", "en": "English", "ja": "日本語",
        "ko": "한국어", "auto": "Auto",
    }
    display_lang = lang_map.get(language, language)

    # Initialize task state
    _tasks[task_id] = {
        "status": "processing",
        "progress": [],
        "result": None,
        "error": None,
        "source": video_source,
    }

    # Run processing in background
    asyncio.create_task(_run_pipeline(
        task_id=task_id,
        source=video_source,
        out_dir=task_out,
        language=display_lang,
        why=perspective,
        api_key=api_key,
        base_url=base_url,
        model=model,
        scene=scene,
        max_frames=max_frames,
    ))

    return {"task_id": task_id}


async def _run_pipeline(
    task_id: str,
    source: str,
    out_dir: str,
    language: str,
    why: str | None,
    api_key: str,
    base_url: str,
    model: str,
    scene: float,
    max_frames: int,
):
    """Run the full pipeline in a background task."""
    task = _tasks[task_id]

    def on_progress(step: int, status: str, message: str):
        task["progress"].append({
            "step": step,
            "status": status,
            "message": message,
        })

    try:
        # Steps 1-4: Video processing (CPU-bound → run in thread)
        result: ProcessResult = await asyncio.to_thread(
            process_video,
            source,
            out_dir,
            scene=scene,
            max_frames=max_frames,
            on_progress=on_progress,
        )

        # Step 5: LLM summary
        on_progress(5, "active", "正在生成 AI 摘要...")
        summary = await asyncio.to_thread(
            generate_summary,
            result.frames_dir,
            result.frame_files or [],
            result.transcript_text,
            api_key=api_key,
            base_url=base_url,
            model=model,
            language=language,
            why=why,
        )
        on_progress(5, "done", "摘要生成完成")

        # Save summary
        summary_path = os.path.join(out_dir, "summary.md")
        with open(summary_path, "w", encoding="utf-8") as f:
            f.write(summary)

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
            "source": source,
            "out_dir": out_dir,
        }
        task["progress"].append({"step": "complete", "task_id": task_id})

    except Exception as e:
        task["status"] = "error"
        task["error"] = str(e)
        task["progress"].append({
            "step": "error",
            "status": "error",
            "message": f"失败: {str(e)}",
        })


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

    if base_url:
        parsed = urllib.parse.urlparse(base_url)
        if parsed.path in ("", "/"):
            base_url = base_url.rstrip("/") + "/v1"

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
    if task_id not in _tasks:
        raise HTTPException(404, "Task not found")

    async def event_stream():
        task = _tasks[task_id]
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
    if task_id not in _tasks:
        raise HTTPException(404, "Task not found")

    task = _tasks[task_id]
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
    frame_path = os.path.join(_OUTPUT_BASE, task_id, "frames", filename)
    if not os.path.exists(frame_path):
        raise HTTPException(404, "Frame not found")
    return FileResponse(frame_path, media_type="image/jpeg")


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
