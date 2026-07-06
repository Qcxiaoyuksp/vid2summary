import asyncio
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException

from vid2summary.app import _resolve_frame_path, _save_upload_to_disk


class FakeUpload:
    def __init__(self, chunks):
        self.filename = "clip.mp4"
        self._chunks = list(chunks)

    async def read(self, size=-1):
        if not self._chunks:
            return b""
        return self._chunks.pop(0)


class AppHelperTests(unittest.TestCase):
    def test_save_upload_to_disk_streams_chunks_and_enforces_size(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                upload = FakeUpload([b"a" * 5, b"b" * 5, b"c"])
                path = await _save_upload_to_disk(upload, tmp, max_bytes=10)
                return Path(path).read_bytes()

        with self.assertRaises(ValueError):
            asyncio.run(run())

    def test_save_upload_to_disk_writes_allowed_file(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                upload = FakeUpload([b"abc", b"def", b""])
                path = Path(await _save_upload_to_disk(upload, tmp, max_bytes=10))
                return path.name, path.read_bytes()

        name, data = asyncio.run(run())

        self.assertTrue(name.endswith(".mp4"))
        self.assertEqual(data, b"abcdef")

    def test_resolve_frame_path_rejects_unknown_task_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(HTTPException):
                _resolve_frame_path(".." , "frame_001.jpg", {}, tmp)

    def test_resolve_frame_path_returns_file_for_known_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            frame_dir = Path(tmp) / "abc123" / "frames"
            frame_dir.mkdir(parents=True)
            frame = frame_dir / "frame_001.jpg"
            frame.write_bytes(b"jpg")
            tasks = {"abc123": {"status": "done"}}

            resolved = _resolve_frame_path("abc123", "frame_001.jpg", tasks, tmp)

            self.assertEqual(resolved, frame.resolve())


if __name__ == "__main__":
    unittest.main()
