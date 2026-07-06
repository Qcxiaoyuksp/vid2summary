import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vid2summary.core import CommandError, _run
from vid2summary.tasks import cleanup_expired_tasks


class CoreProcessTests(unittest.TestCase):
    def test_run_raises_command_error_when_subprocess_fails(self):
        failed = subprocess.CompletedProcess(
            args=["ffmpeg"],
            returncode=1,
            stdout="",
            stderr="bad input",
        )

        with mock.patch("subprocess.run", return_value=failed):
            with self.assertRaises(CommandError) as ctx:
                _run(["ffmpeg", "-i", "missing.mp4"])

        self.assertIn("bad input", str(ctx.exception))


class TaskCleanupTests(unittest.TestCase):
    def test_cleanup_expired_tasks_removes_memory_state_and_output_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "expired"
            out_dir.mkdir()
            (out_dir / "summary.md").write_text("old", encoding="utf-8")
            tasks = {
                "expired": {
                    "created_at": 1.0,
                    "expires_at": 10.0,
                    "status": "done",
                    "out_dir": str(out_dir),
                },
                "fresh": {
                    "created_at": 20.0,
                    "expires_at": 100.0,
                    "status": "done",
                    "out_dir": str(Path(tmp) / "fresh"),
                },
            }

            removed = cleanup_expired_tasks(tasks, now=11.0)

            self.assertEqual(removed, ["expired"])
            self.assertNotIn("expired", tasks)
            self.assertIn("fresh", tasks)
            self.assertFalse(out_dir.exists())

    def test_cleanup_expired_tasks_keeps_processing_tasks(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "processing"
            out_dir.mkdir()
            tasks = {
                "processing": {
                    "created_at": 1.0,
                    "expires_at": 10.0,
                    "status": "processing",
                    "out_dir": str(out_dir),
                }
            }

            removed = cleanup_expired_tasks(tasks, now=11.0)

            self.assertEqual(removed, [])
            self.assertIn("processing", tasks)
            self.assertTrue(out_dir.exists())


if __name__ == "__main__":
    unittest.main()
