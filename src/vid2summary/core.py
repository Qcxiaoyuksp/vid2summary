"""Core video processing pipeline — adapted from claude-real-video.

Handles: video fetching (URL/local), scene-aware frame extraction,
sliding-window deduplication, subtitle/whisper transcription.
"""
from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Callable

from vid2summary.config import settings
from vid2summary.security import validate_video_url


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

class CommandError(RuntimeError):
    """Raised when an external command fails."""


def _run(cmd: list[str], timeout: int | None = None) -> subprocess.CompletedProcess:
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout or settings.command_timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        raise CommandError(f"{cmd[0]} timed out after {exc.timeout}s") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise CommandError(f"{cmd[0]} failed: {detail[-1200:]}")
    return result


def _have(tool: str) -> bool:
    return shutil.which(tool) is not None


ProgressCallback = Callable[[int, str, str], None]
"""Signature: (step: int, status: str, message: str) -> None"""


@dataclass
class ProcessResult:
    """Everything the UI needs after processing completes."""
    out_dir: str
    video: str
    duration: int
    frames_dir: str
    frame_count: int
    extracted_frames: int
    transcript_path: str | None
    transcript_text: str
    manifest_path: str
    transcript_note: str = ""
    frame_files: list[str] | None = None


# ---------------------------------------------------------------------------
# Video fetching
# ---------------------------------------------------------------------------

def fetch_video(src: str, out_dir: str, cookies: str | None = None) -> str:
    """Download via yt-dlp (URL) or copy a local file."""
    dest = os.path.join(out_dir, "source.mp4")
    if src.startswith(("http://", "https://")):
        src = validate_video_url(src)
        if not _have("yt-dlp"):
            raise RuntimeError("yt-dlp not found. Install it: pip install yt-dlp")
        base = [
            "yt-dlp", src, "-o", dest,
            "--merge-output-format", "mp4",
            "--no-warnings", "-q",
        ]
        _run(base)
        if not os.path.exists(dest) and cookies:
            _run(base + ["--cookies", cookies])
        if not os.path.exists(dest):
            hits = sorted(glob.glob(os.path.join(out_dir, "source.*")))
            if hits:
                dest = hits[0]
        if not os.path.exists(dest):
            raise RuntimeError(
                "Download failed (private video? try providing cookies)"
            )
    else:
        if not os.path.exists(src):
            raise FileNotFoundError(src)
        if os.path.abspath(src) != os.path.abspath(dest):
            shutil.copy(src, dest)
    return dest


# ---------------------------------------------------------------------------
# Video probing
# ---------------------------------------------------------------------------

def _duration(video: str) -> int:
    r = _run([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=nw=1:nk=1", video,
    ])
    try:
        return int(float(r.stdout.strip()))
    except (ValueError, AttributeError):
        return 0


def _has_audio(video: str) -> bool:
    r = _run([
        "ffprobe", "-v", "error", "-select_streams", "a",
        "-show_entries", "stream=codec_type", "-of", "csv=p=0", video,
    ])
    return bool(r.stdout.strip())


def _fps(video: str) -> float:
    r = _run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=avg_frame_rate",
        "-of", "default=nw=1:nk=1", video,
    ])
    try:
        num, den = r.stdout.strip().split("/")
        return float(num) / float(den) if float(den) else 25.0
    except (ValueError, ZeroDivisionError, AttributeError):
        return 25.0


# ---------------------------------------------------------------------------
# Frame extraction & dedup
# ---------------------------------------------------------------------------

def extract_frames(
    video: str, frames_dir: str, scene: float, fps_floor: float
) -> int:
    """Scene-change + density floor extraction — one chronological ffmpeg pass."""
    os.makedirs(frames_dir, exist_ok=True)
    every_n = max(1, round(_fps(video) * fps_floor))
    _run([
        "ffmpeg", "-i", video,
        "-vf", f"select='gt(scene,{scene})+not(mod(n,{every_n}))',scale=640:-1",
        "-vsync", "vfr",
        os.path.join(frames_dir, "raw_%05d.jpg"),
        "-hide_banner", "-loglevel", "error",
    ])
    return len(glob.glob(os.path.join(frames_dir, "raw_*.jpg")))


def dedup_frames(
    frames_dir: str,
    threshold: float = 8,
    window: int = 4,
    max_frames: int = 150,
) -> int:
    """Drop near-duplicate frames by real pixel difference.

    Uses a sliding window of the last `window` kept frames to catch
    A-B-A alternation. Returns the number of kept frames.
    """
    frames = sorted(glob.glob(os.path.join(frames_dir, "*.jpg")))
    try:
        from PIL import Image
    except ImportError:
        return len(frames)

    def sig(path: str, size: int = 16) -> list[tuple[int, int, int]]:
        return list(
            Image.open(path).convert("RGB").resize((size, size)).getdata()
        )

    def pct_diff(a: list, b: list, tol: int = 25) -> float:
        changed = sum(
            max(abs(x[0] - y[0]), abs(x[1] - y[1]), abs(x[2] - y[2])) > tol
            for x, y in zip(a, b)
        )
        return 100.0 * changed / len(a)

    kept: list[str] = []
    recent: list[list] = []

    for f in frames:
        h = sig(f)
        dist = min((pct_diff(h, k) for k in recent), default=None)
        if dist is None or dist > threshold:
            kept.append(f)
            recent.append(h)
            if len(recent) > window:
                recent.pop(0)
        else:
            os.remove(f)

    # Cap: thin uniformly after dedup
    if len(kept) > max_frames:
        step = len(kept) / max_frames
        keep_idx = {int(i * step) for i in range(max_frames)}
        for i, f in enumerate(list(kept)):
            if i not in keep_idx:
                kept.remove(f)
                os.remove(f)

    # Rename sequentially
    for i, f in enumerate(sorted(kept), 1):
        os.rename(f, os.path.join(frames_dir, f"tmp_{i:03d}.jpg"))
    for f in sorted(os.listdir(frames_dir)):
        if f.startswith("tmp_"):
            os.rename(
                os.path.join(frames_dir, f),
                os.path.join(frames_dir, "frame_" + f[4:]),
            )

    return len(kept)


# ---------------------------------------------------------------------------
# Transcription
# ---------------------------------------------------------------------------

def _has_subtitle_stream(video: str) -> bool:
    r = _run([
        "ffprobe", "-v", "error", "-select_streams", "s",
        "-show_entries", "stream=index", "-of", "csv=p=0", video,
    ])
    return bool(r.stdout.strip())


def _subs_to_text(sub_path: str, out_txt: str) -> str | None:
    """Convert .srt/.vtt subtitle file to plain text."""
    try:
        raw = open(sub_path, encoding="utf-8", errors="ignore").read()
    except OSError:
        return None
    lines: list[str] = []
    for ln in raw.splitlines():
        s = ln.strip().lstrip("\ufeff").strip()
        if not s or s.startswith("WEBVTT") or s.isdigit() or "-->" in s:
            continue
        s = re.sub(r"<[^>]+>", "", s)
        if s:
            lines.append(s)
    text = "\n".join(lines).strip()
    if not text:
        return None
    with open(out_txt, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    return out_txt


def existing_subtitles(src: str, video: str, out_dir: str) -> str | None:
    """Use subtitles the video already ships with."""
    dst = os.path.join(out_dir, "transcript.txt")
    # Sidecar file next to local source
    if not src.startswith(("http://", "https://")):
        base = os.path.splitext(src)[0]
        for ext in (".srt", ".vtt"):
            cand = base + ext
            if os.path.exists(cand) and _subs_to_text(cand, dst):
                return dst
    # Embedded subtitle stream
    if _has_subtitle_stream(video):
        raw = os.path.join(out_dir, "_embedded.srt")
        _run([
            "ffmpeg", "-y", "-i", video, "-map", "0:s:0", raw,
            "-hide_banner", "-loglevel", "error",
        ])
        if os.path.exists(raw):
            ok = _subs_to_text(raw, dst)
            try:
                os.remove(raw)
            except OSError:
                pass
            if ok:
                return dst
    return None


def transcribe(video: str, out_dir: str, lang: str | None) -> str | None:
    """Extract audio + run Whisper if the `whisper` CLI is installed."""
    if not _have("whisper"):
        return None
    wav = os.path.join(out_dir, "audio.wav")
    _run([
        "ffmpeg", "-i", video, "-vn", "-ar", "16000", "-ac", "1", wav,
        "-hide_banner", "-loglevel", "error",
    ])
    if not os.path.exists(wav):
        return None
    cmd = [
        "whisper", wav,
        "--model", "base",
        "--output_format", "txt",
        "--output_dir", out_dir,
    ]
    if lang and lang != "auto":
        cmd += ["--language", lang]
    _run(cmd)
    src_file = os.path.join(out_dir, "audio.txt")
    dst = os.path.join(out_dir, "transcript.txt")
    if os.path.exists(src_file):
        os.replace(src_file, dst)
        return dst
    return None


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------

def process_video(
    src: str,
    out_dir: str,
    *,
    scene: float = 0.30,
    fps_floor: float = 1.0,
    max_frames: int = 150,
    lang: str | None = "auto",
    dedup_threshold: float = 8,
    dedup_window: int = 4,
    on_progress: ProgressCallback | None = None,
) -> ProcessResult:
    """Full pipeline: fetch → extract → dedup → transcribe.

    Calls `on_progress(step, status, message)` at each stage so the
    web UI can show real-time updates via SSE.
    """

    def _notify(step: int, status: str, msg: str) -> None:
        if on_progress:
            on_progress(step, status, msg)

    os.makedirs(out_dir, exist_ok=True)
    frames_dir = os.path.join(out_dir, "frames")

    # Step 1: Fetch video
    _notify(1, "active", "正在下载视频...")
    video = fetch_video(src, out_dir)
    dur = _duration(video)
    _notify(1, "done", f"视频下载完成 ({dur}s)")

    # Step 2: Extract frames
    _notify(2, "active", "正在提取关键帧...")
    extracted = extract_frames(video, frames_dir, scene, fps_floor)
    _notify(2, "done", f"提取了 {extracted} 帧")

    # Step 3: Dedup
    _notify(3, "active", "正在智能去重...")
    kept = dedup_frames(frames_dir, dedup_threshold, dedup_window, max_frames)
    _notify(3, "done", f"保留 {kept} 帧 (从 {extracted} 帧去重)")

    # Step 4: Transcribe
    _notify(4, "active", "正在转录音频...")
    transcript_path = None
    transcript_text = ""
    if (transcript_path := existing_subtitles(src, video, out_dir)):
        note = "from the video's own subtitles"
    elif not _have("whisper"):
        note = "no subtitles found; install whisper for transcription"
    elif not _has_audio(video):
        note = "this video has no audio track"
    else:
        transcript_path = transcribe(video, out_dir, lang)
        note = "transcribed by whisper" if transcript_path else "transcription failed"

    if transcript_path and os.path.exists(transcript_path):
        with open(transcript_path, encoding="utf-8") as f:
            transcript_text = f.read().strip()

    _notify(4, "done", f"转录完成 ({note})")

    # Collect frame filenames
    frame_files = sorted([
        f for f in os.listdir(frames_dir)
        if f.startswith("frame_") and f.endswith(".jpg")
    ])

    # Write manifest
    manifest = os.path.join(out_dir, "MANIFEST.txt")
    lines = [
        f"source: {src}",
        f"duration: {dur}s | frames: {kept} (deduped from {extracted})",
        f"frames dir: {frames_dir}",
        f"transcript: {note}",
        "--- transcript ---",
    ]
    if transcript_text:
        lines.append(transcript_text)
    with open(manifest, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    return ProcessResult(
        out_dir=out_dir,
        video=video,
        duration=dur,
        frames_dir=frames_dir,
        frame_count=kept,
        extracted_frames=extracted,
        transcript_path=transcript_path,
        transcript_text=transcript_text,
        manifest_path=manifest,
        transcript_note=note,
        frame_files=frame_files,
    )
