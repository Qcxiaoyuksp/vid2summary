import asyncio
import tempfile
import unittest
from pathlib import Path

from vid2summary.core import ProcessResult
from vid2summary.jobs import JobPayload, LocalJobManager


def fake_processor(source, out_dir, *, scene, max_frames, on_progress):
    frames_dir = Path(out_dir) / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    (frames_dir / "frame_001.jpg").write_bytes(b"jpg")
    on_progress(1, "done", "processed")
    return ProcessResult(
        out_dir=out_dir,
        video=source,
        duration=12,
        frames_dir=str(frames_dir),
        frame_count=1,
        extracted_frames=1,
        transcript_path=None,
        transcript_text="hello",
        manifest_path=str(Path(out_dir) / "MANIFEST.txt"),
        transcript_note="test",
        frame_files=["frame_001.jpg"],
    )


def fake_summarizer(*args, **kwargs):
    return "summary"


class LocalJobManagerTests(unittest.IsolatedAsyncioTestCase):
    async def test_submit_creates_task_state_without_running_immediately(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = LocalJobManager(output_base=tmp, ttl_seconds=60, max_concurrent_jobs=1)
            payload = JobPayload(
                source="video.mp4",
                language="中文",
                why=None,
                api_key="key",
                base_url="https://api.openai.com/v1",
                model="gpt-4o-mini",
                scene=0.3,
                max_frames=20,
            )

            task_id = manager.submit(payload, start=False)

            task = manager.get(task_id)
            self.assertEqual(task["status"], "queued")
            self.assertEqual(task["source"], "video.mp4")
            self.assertTrue(Path(task["out_dir"]).exists())

    async def test_reserve_allows_upload_to_land_inside_final_task_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = LocalJobManager(output_base=tmp, ttl_seconds=60, max_concurrent_jobs=1)

            task_id, out_dir = manager.reserve()
            (Path(out_dir) / "upload.mp4").write_bytes(b"video")
            payload = JobPayload(
                source=str(Path(out_dir) / "upload.mp4"),
                language="中文",
                why=None,
                api_key="key",
                base_url="https://api.openai.com/v1",
                model="gpt-4o-mini",
                scene=0.3,
                max_frames=20,
            )

            submitted_id = manager.submit(payload, task_id=task_id, start=False)

            self.assertEqual(submitted_id, task_id)
            self.assertEqual(manager.get(task_id)["out_dir"], str(Path(out_dir)))
            self.assertTrue(Path(out_dir, "upload.mp4").exists())

    async def test_run_job_records_result_and_progress(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = LocalJobManager(
                output_base=tmp,
                ttl_seconds=60,
                max_concurrent_jobs=1,
                process_video_fn=fake_processor,
                generate_summary_fn=fake_summarizer,
            )
            payload = JobPayload(
                source="video.mp4",
                language="中文",
                why="marketing",
                api_key="key",
                base_url="https://api.openai.com/v1",
                model="gpt-4o-mini",
                scene=0.3,
                max_frames=20,
            )
            task_id = manager.submit(payload, start=False)

            await manager.run_job(task_id)

            task = manager.get(task_id)
            self.assertEqual(task["status"], "done")
            self.assertEqual(task["result"]["summary"], "summary")
            self.assertEqual(task["result"]["frame_count"], 1)
            self.assertIn({"step": "complete", "task_id": task_id}, task["progress"])
            self.assertTrue(Path(task["out_dir"], "summary.md").exists())

    async def test_run_job_records_errors(self):
        def failing_processor(*args, **kwargs):
            raise RuntimeError("boom")

        with tempfile.TemporaryDirectory() as tmp:
            manager = LocalJobManager(
                output_base=tmp,
                ttl_seconds=60,
                max_concurrent_jobs=1,
                process_video_fn=failing_processor,
                generate_summary_fn=fake_summarizer,
            )
            payload = JobPayload(
                source="video.mp4",
                language="中文",
                why=None,
                api_key="key",
                base_url="https://api.openai.com/v1",
                model="gpt-4o-mini",
                scene=0.3,
                max_frames=20,
            )
            task_id = manager.submit(payload, start=False)

            await manager.run_job(task_id)

            task = manager.get(task_id)
            self.assertEqual(task["status"], "error")
            self.assertIn("boom", task["error"])


if __name__ == "__main__":
    unittest.main()
