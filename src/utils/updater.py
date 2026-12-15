"""GitHub Releases semantic version check and SHA-256 verified update downloader."""
from __future__ import annotations

import logging
import re
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import requests

from .app_paths import get_app_data_dir
from .prereq_manager import download_file_resumable
from .security_utils import is_trusted_download_url
from .version import APP_RELEASES_API_URL, APP_RELEASES_PAGE_URL, APP_USER_AGENT, APP_VERSION

logger = logging.getLogger(__name__)


@dataclass
class UpdateInfo:
    current_version: str
    latest_version: str
    update_available: bool
    title: str
    release_notes: str
    release_url: str
    published_at: str
    installer_url: str = ""
    installer_name: str = ""
    installer_size: int = 0
    checksum_url: str = ""
    expected_sha256: str = ""
    error: str = ""


def parse_semver(version_str: str) -> tuple[tuple[int, int, int], tuple[int, str]]:
    """Parse semantic version string such as 'v2.7.0' or '2.8.0-rc.1' for comparison."""
    cleaned = (version_str or "0.0.0").strip().lstrip("vV")
    main_part, _, pre = cleaned.partition("-")
    nums: list[int] = []
    for seg in main_part.split(".")[:3]:
        m = re.match(r"(\d+)", seg.strip())
        nums.append(int(m.group(1)) if m else 0)
    while len(nums) < 3:
        nums.append(0)
    # Stable release (1, '') > prerelease (0, pre)
    pre_key = (0, pre.lower()) if pre else (1, "")
    return (nums[0], nums[1], nums[2]), pre_key


def is_newer_version(remote_ver: str, current_ver: str = APP_VERSION) -> bool:
    """Return True strictly when *remote_ver* is semantically newer than *current_ver*."""
    return parse_semver(remote_ver) > parse_semver(current_ver)


def check_latest_release(timeout: float = 8.0) -> UpdateInfo:
    """Fetch latest GitHub Release metadata securely over HTTPS."""
    try:
        resp = requests.get(
            APP_RELEASES_API_URL,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": APP_USER_AGENT,
            },
            timeout=timeout,
        )
        if resp.status_code == 404:
            return UpdateInfo(
                current_version=APP_VERSION,
                latest_version=APP_VERSION,
                update_available=False,
                title="No Published Releases Yet",
                release_notes="No GitHub Releases are published yet for this repository.",
                release_url=APP_RELEASES_PAGE_URL,
                published_at="",
            )
        resp.raise_for_status()
        data = resp.json()
        tag = str(data.get("tag_name") or APP_VERSION)
        latest = tag.lstrip("vV")

        installer_url = ""
        installer_name = ""
        installer_size = 0
        checksum_url = ""
        expected_sha = ""

        for asset in data.get("assets", []):
            name = str(asset.get("name", ""))
            url = str(asset.get("browser_download_url", ""))
            low = name.lower()
            if low.endswith(".exe") and "setup" in low and not installer_url:
                installer_url = url
                installer_name = name
                installer_size = int(asset.get("size", 0) or 0)
                digest = str(asset.get("digest", "") or "")
                if digest.lower().startswith("sha256:"):
                    expected_sha = digest.split(":", 1)[1].strip().upper()
            elif low in ("sha256sums.txt", "checksums.sha256") or low.endswith(".sha256"):
                checksum_url = url

        return UpdateInfo(
            current_version=APP_VERSION,
            latest_version=latest,
            update_available=is_newer_version(latest, APP_VERSION),
            title=str(data.get("name") or f"Stickman Studio {tag}"),
            release_notes=str(data.get("body") or "No release notes provided."),
            release_url=str(data.get("html_url") or APP_RELEASES_PAGE_URL),
            published_at=str(data.get("published_at") or ""),
            installer_url=installer_url,
            installer_name=installer_name,
            installer_size=installer_size,
            checksum_url=checksum_url,
            expected_sha256=expected_sha,
        )
    except Exception as exc:
        logger.info("Update check skipped/failed: %s", exc)
        return UpdateInfo(
            current_version=APP_VERSION,
            latest_version=APP_VERSION,
            update_available=False,
            title="Update Check Failed",
            release_notes="",
            release_url=APP_RELEASES_PAGE_URL,
            published_at="",
            error=str(exc),
        )


def _fetch_expected_sha256(checksum_url: str, target_filename: str) -> str:
    """Download SHA256SUMS.txt / .sha256 over HTTPS and extract 64-char hex digest."""
    if not checksum_url or not is_trusted_download_url(checksum_url):
        return ""
    resp = requests.get(checksum_url, headers={"User-Agent": APP_USER_AGENT}, timeout=15)
    resp.raise_for_status()
    for line in resp.text.splitlines():
        parts = line.strip().split()
        if not parts:
            continue
        candidate_hash = parts[0].strip().upper()
        if len(candidate_hash) == 64 and all(c in "0123456789ABCDEF" for c in candidate_hash):
            if len(parts) == 1 or Path(parts[-1].lstrip("*")).name.lower() == target_filename.lower():
                return candidate_hash
    return ""


def download_and_verify_update(
    info: UpdateInfo,
    progress_cb: Optional[Callable[[int, int, float, float], None]] = None,
    pause_event: Optional[threading.Event] = None,
    cancel_event: Optional[threading.Event] = None,
) -> tuple[Optional[Path], str]:
    """Download setup installer from GitHub Release and strictly verify SHA-256."""
    if not info.installer_url or not is_trusted_download_url(info.installer_url):
        return None, "Release does not contain a trusted Windows setup executable."

    expected_sha = info.expected_sha256
    if not expected_sha and info.checksum_url:
        try:
            expected_sha = _fetch_expected_sha256(info.checksum_url, info.installer_name)
        except Exception as exc:
            return None, f"Failed to retrieve release checksum: {exc}"

    if not expected_sha:
        return None, "Update aborted: SHA-256 checksum unavailable for release asset."

    updates_dir = get_app_data_dir() / "updates"
    updates_dir.mkdir(parents=True, exist_ok=True)
    dest = updates_dir / info.installer_name

    ok, msg = download_file_resumable(
        url=info.installer_url,
        dest_path=dest,
        expected_bytes=info.installer_size,
        expected_sha256=expected_sha,
        verify_method="sha256",
        progress_cb=progress_cb,
        pause_event=pause_event,
        cancel_event=cancel_event,
    )
    if not ok:
        dest.unlink(missing_ok=True)
        return None, msg
    return dest, "Verified"


def launch_update_installer(installer_path: Path) -> bool:
    """Launch verified setup installer for upgrade while preserving user data/models."""
    if not installer_path.is_file():
        return False
    try:
        subprocess.Popen([str(installer_path), "/CLOSEAPPLICATIONS"])
        return True
    except OSError as exc:
        logger.error("Failed to launch installer '%s': %s", installer_path, exc)
        return False

