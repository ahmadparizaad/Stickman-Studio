"""Shared security, atomic file I/O, image validation, and speaker-tag sanitization helpers."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

from PIL import Image

# Verified SHA-256 digests for pinned offline model releases and external tools.
KNOWN_MODEL_SHA256: dict[str, str] = {
    "kokoro-v1.0.int8.onnx": "6E742170D309016E5891A994E1CE1559C702A2CCD0075E67EF7157974F6406CB",
    "kokoro-v1.0.fp16.onnx": "F3A290D384FBB27966D462905C71A46CEF9E5FD00516B40DF32A0B4AFE77AC96",
    "voices-v1.0.bin": "BCA610B8308E8D99F32E6FE4197E7EC01679264EFED0CAC9140FE9C29F1FBF7D",
    "model_quantized.onnx": "AFDB6F1A0E45B715D0BB9B11772F032C399BABD23BFC31FED1C170AFC848BDB1",
    "tokenizer.json": "DA0E79933B9ED51798A3AE27893D3C5FA4A201126CEF75586296DF9B4D2C62A0",
    "en_US-lessac-medium.onnx": "5EFE09E69902187827AF646E1A6E9D269DEE769F9877D17B16B1B46EEAAF019F",
    "en_US-lessac-medium.onnx.json": "EFE19C417BED055F2D69908248C6BA650FA135BC868B0E6ABB3DA181DAB690A0",
    "ffmpeg-9.1-essentials_build.zip": "B9BBBB3ACECE000CBEEC994F856649354E52C773807841E78908374B24D658FD",
}

TRUSTED_DOWNLOAD_HOSTS: tuple[str, ...] = (
    "github.com",
    "api.github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "github-releases.githubusercontent.com",
    "huggingface.co",
    "hf.co",
    "cdn-lfs.huggingface.co",
    "cdn-lfs-us-1.huggingface.co",
    "cas-bridge.xethub.hf.co",
    "aka.ms",
    "download.visualstudio.microsoft.com",
    "download.microsoft.com",
    "www.gyan.dev",
    "gyan.dev",
)


def is_trusted_download_url(url: str) -> bool:
    """Validate that *url* uses HTTPS and points to a trusted release host."""
    parsed = urlparse((url or "").strip())
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    return any(host == h or host.endswith(f".{h}") for h in TRUSTED_DOWNLOAD_HOSTS)

ALLOWED_IMAGE_FORMATS = {"PNG", "JPEG", "WEBP", "BMP"}
DEFAULT_MAX_IMAGE_PIXELS = 25_000_000


def compute_sha256(file_path: str | Path) -> str:
    """Return uppercase hex SHA-256 digest of *file_path*."""
    h = hashlib.sha256()
    with open(file_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def verify_downloaded_file(
    file_path: str | Path,
    expected_sha256: Optional[str] = None,
    min_bytes: int = 1,
) -> tuple[bool, str]:
    """Validate file size and optional SHA-256 digest before promoting a downloaded file."""
    p = Path(file_path)
    if not p.is_file():
        return False, "Downloaded file missing"
    size = p.stat().st_size
    if size < min_bytes:
        return False, f"File too small ({size} B < {min_bytes} B)"
    expected = expected_sha256 or KNOWN_MODEL_SHA256.get(p.name)
    if expected:
        actual = compute_sha256(p)
        if actual != expected.upper():
            return False, f"SHA-256 mismatch for {p.name}: expected {expected[:12]}..., got {actual[:12]}..."
    return True, "ok"


def normalize_http_url(url: str, loopback_only: bool = False) -> str:
    """Validate HTTP(S) URL and map localhost IPv6 lookups to 127.0.0.1 for Windows speed."""
    raw = (url or "").strip().rstrip("/")
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"Invalid HTTP(S) URL: {url!r}")
    host = parsed.hostname.lower()
    if host in ("localhost", "::1"):
        host = "127.0.0.1"
    if loopback_only and host not in ("127.0.0.1", "0.0.0.0"):
        raise ValueError(f"Non-loopback URL blocked by policy: {url!r}")
    netloc = f"{host}:{parsed.port}" if parsed.port else host
    return parsed._replace(netloc=netloc).geturl().rstrip("/")


def safe_open_image(path: str | Path, max_dim: int = 4096) -> Image.Image:
    """Safely open user/asset raster image excluding high-risk PSD/TIFF/EPS decoders."""
    Image.MAX_IMAGE_PIXELS = DEFAULT_MAX_IMAGE_PIXELS
    p = Path(path)
    with Image.open(p) as im:
        fmt = (im.format or "").upper()
        if fmt not in ALLOWED_IMAGE_FORMATS:
            raise ValueError(f"Unsupported or restricted image format: {fmt!r}")
        im.load()
        img = im.convert("RGBA")
    if max_dim > 0 and max(img.size) > max_dim:
        img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
    return img


def atomic_write_bytes(target_path: str | Path, payload: bytes) -> None:
    """Write bytes via temp file + atomic os.replace inside same directory."""
    p = Path(target_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{p.stem}_", suffix=".tmp", dir=str(p.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, p)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def atomic_write_json(target_path: str | Path, data: Any) -> None:
    """Serialize JSON and write atomically."""
    encoded = json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")
    atomic_write_bytes(target_path, encoded)


def strip_speaker_prefix(text: str, name1: str = "Alex", name2: str = "Maya") -> str:
    """Strip dialogue speaker tags (including custom names and markdown bold) from spoken text."""
    s = str(text or "").strip()
    if not s:
        return ""
    names = [re.escape(name1 or "Alex"), re.escape(name2 or "Maya")]
    pat = (
        rf"^(?:\*\*)?(?:\[)?(?:{'|'.join(names)}|speaker\s*[12]|voice\s*[12]|"
        r"male\s*voice|female\s*voice|male|female|host|guest)(?:\])?(?:\*\*)?\s*[:\-–—]\s*"
    )
    cleaned = re.sub(pat, "", s, flags=re.IGNORECASE).strip()
    return re.sub(r"[*_]+", "", cleaned).strip()

