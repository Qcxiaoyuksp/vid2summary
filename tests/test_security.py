import unittest
from unittest import mock

from vid2summary.security import (
    SecurityError,
    normalize_base_url,
    safe_upload_filename,
    validate_video_url,
)


class SecurityTests(unittest.TestCase):
    def test_safe_upload_filename_ignores_path_segments(self):
        name = safe_upload_filename("../../secret.mov")

        self.assertTrue(name.endswith(".mov"))
        self.assertNotIn("..", name)
        self.assertNotIn("/", name)

    def test_safe_upload_filename_rejects_unsupported_extensions(self):
        with self.assertRaises(SecurityError):
            safe_upload_filename("payload.php")

    def test_validate_video_url_rejects_private_loopback_hosts(self):
        with self.assertRaises(SecurityError):
            validate_video_url("http://127.0.0.1:8000/video.mp4")

    def test_validate_video_url_accepts_known_public_hosts(self):
        with mock.patch("socket.getaddrinfo", return_value=[(None, None, None, None, ("8.8.8.8", 0))]):
            self.assertEqual(
                validate_video_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ"),
                "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            )

    def test_normalize_base_url_requires_allowlisted_provider(self):
        with self.assertRaises(SecurityError):
            normalize_base_url("https://evil.example.test/v1")

    def test_normalize_base_url_appends_v1_for_known_provider_root(self):
        with mock.patch("socket.getaddrinfo", return_value=[(None, None, None, None, ("8.8.8.8", 0))]):
            self.assertEqual(
                normalize_base_url("https://api.openai.com"),
                "https://api.openai.com/v1",
            )

    def test_normalize_base_url_allows_proxy_fake_ip_for_allowlisted_host(self):
        with mock.patch("socket.getaddrinfo", return_value=[(None, None, None, None, ("198.18.0.33", 0))]):
            self.assertEqual(
                normalize_base_url("https://api.siliconflow.cn"),
                "https://api.siliconflow.cn/v1",
            )

    def test_validate_video_url_allows_proxy_fake_ip_for_allowlisted_host(self):
        with mock.patch("socket.getaddrinfo", return_value=[(None, None, None, None, ("198.18.0.33", 0))]):
            self.assertEqual(
                validate_video_url("https://www.bilibili.com/video/BV123"),
                "https://www.bilibili.com/video/BV123",
            )


if __name__ == "__main__":
    unittest.main()
