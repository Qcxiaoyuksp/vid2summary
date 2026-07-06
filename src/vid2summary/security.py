"""Input validation and path-safety helpers."""
from __future__ import annotations

import ipaddress
import socket
import uuid
from pathlib import Path
from urllib.parse import urlparse

from vid2summary.config import settings


class SecurityError(ValueError):
    """Raised when user input would cross a security boundary."""


_PROXY_FAKE_IP_NETWORK = ipaddress.ip_network("198.18.0.0/15")


def safe_upload_filename(filename: str | None) -> str:
    """Return a random safe filename preserving only an allowed suffix."""
    suffix = Path(filename or "").suffix.lower() or ".mp4"
    if suffix not in settings.allowed_upload_extensions:
        allowed = ", ".join(settings.allowed_upload_extensions)
        raise SecurityError(f"Unsupported video extension '{suffix}'. Allowed: {allowed}")
    return f"{uuid.uuid4().hex}{suffix}"


def _host_matches(host: str, allowed_hosts: tuple[str, ...]) -> bool:
    host = host.lower().rstrip(".")
    return any(host == allowed or host.endswith(f".{allowed}") for allowed in allowed_hosts)


def _is_proxy_fake_ip(ip: ipaddress._BaseAddress) -> bool:
    return ip in _PROXY_FAKE_IP_NETWORK


def _is_private_host(host: str, *, allow_proxy_fake_ip: bool = False) -> bool:
    try:
        ip = ipaddress.ip_address(host)
        if allow_proxy_fake_ip and _is_proxy_fake_ip(ip):
            return False
        return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
    except ValueError:
        pass

    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise SecurityError(f"Unable to resolve host '{host}'") from exc

    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if allow_proxy_fake_ip and _is_proxy_fake_ip(ip):
            continue
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return True
    return False


def validate_video_url(url: str) -> str:
    """Validate a remote video URL before handing it to yt-dlp."""
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise SecurityError("Video URL must be an absolute http(s) URL")
    if not _host_matches(parsed.hostname, settings.allowed_video_hosts):
        allowed = ", ".join(settings.allowed_video_hosts)
        raise SecurityError(f"Video host is not allowed. Allowed hosts: {allowed}")
    if _is_private_host(parsed.hostname, allow_proxy_fake_ip=True):
        raise SecurityError("Video URL resolves to a private or local network address")
    return url.strip()


def normalize_base_url(base_url: str | None) -> str:
    """Normalize and validate an OpenAI-compatible base URL."""
    url = (base_url or "https://api.openai.com/v1").strip()
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise SecurityError("Base URL must be an absolute https URL")
    if not _host_matches(parsed.hostname, settings.allowed_llm_hosts):
        allowed = ", ".join(settings.allowed_llm_hosts)
        raise SecurityError(f"LLM provider host is not allowed. Allowed hosts: {allowed}")
    if _is_private_host(parsed.hostname, allow_proxy_fake_ip=True):
        raise SecurityError("Base URL resolves to a private or local network address")
    if parsed.path in ("", "/"):
        url = url.rstrip("/") + "/v1"
    return url.rstrip("/")
