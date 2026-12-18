# Created by Atharv Hatwar
"""
creator_exporter.py - Image Sequence & Transparent RGBA Animation Exporter.
=========================================================================
Supports:
  - PNG image sequence exports (opaque RGB or transparent RGBA overlay plates)
  - Transparent WebM (VP9 yuva420p) exports via local FFmpeg when codec available,
    with safe RGBA PNG sequence fallback.
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Any, Optional

from animation.scene_composer import SceneComposer

logger = logging.getLogger(__name__)


def export_image_sequence(
    scenes: list[dict[str, Any]],
    out_dir: str | Path,
    *,
    style_id: str = "s1_rsa_whiteboard",
    style_variant: Optional[str] = None,
    width: int = 720,
    height: int = 720,
    fps: int = 12,
    transparent: bool = False,
    max_frames: int = 360,
) -> list[Path]:
    """Stream storyboard scenes to numbered PNG frames in *out_dir* in bounded memory."""
    dest = Path(out_dir)
    dest.mkdir(parents=True, exist_ok=True)
    composer = SceneComposer(style=style_id, width=width, height=height, fps=fps, style_variant=style_variant)
    written: list[Path] = []
    frame_no = 0
    try:
        for sc in scenes:
            dur = max(0.5, float(sc.get("duration", 2.0) or 2.0))
            for frame in composer.compose_scene_stream(sc, duration=dur, global_start_frame=frame_no, transparent_bg=transparent):
                frame_no += 1
                p = dest / f"frame_{frame_no:05d}.png"
                (frame.convert("RGBA") if transparent else frame.convert("RGB")).save(str(p), "PNG")
                written.append(p)
                if len(written) >= max(1, int(max_frames)):
                    return written
    finally:
        SceneComposer.clear_caches()
    return written


def export_transparent_video(
    scenes: list[dict[str, Any]],
    output_path: str | Path,
    *,
    style_id: str = "s1_rsa_whiteboard",
    style_variant: Optional[str] = None,
    width: int = 640,
    height: int = 640,
    fps: int = 12,
    ffmpeg_path: str = "ffmpeg",
    max_frames: int = 360,
) -> dict[str, Any]:
    """Export transparent RGBA stickman animation to VP9 alpha WebM, or fallback PNG sequence."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    composer = SceneComposer(style=style_id, width=width, height=height, fps=fps, style_variant=style_variant)

    cmd = [
        ffmpeg_path, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{width}x{height}", "-r", str(fps), "-i", "pipe:0",
        "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-auto-alt-ref", "0",
        "-b:v", "0", "-crf", "32", str(out),
    ]
    count = 0
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            for sc in scenes:
                dur = max(0.5, float(sc.get("duration", 2.0) or 2.0))
                for frame in composer.compose_scene_stream(sc, duration=dur, global_start_frame=count, transparent_bg=True):
                    if count >= max_frames:
                        break
                    proc.stdin.write(frame.convert("RGBA").tobytes())  # type: ignore[union-attr]
                    count += 1
                if count >= max_frames:
                    break
        finally:
            SceneComposer.clear_caches()
            if proc.stdin:
                proc.stdin.close()
        stderr_out = ""
        try:
            stderr_out = proc.stderr.read().decode("utf-8", errors="ignore") if proc.stderr else ""
        finally:
            if proc.stderr:
                proc.stderr.close()
        rc = proc.wait(timeout=45)
        if rc == 0 and out.is_file() and out.stat().st_size > 0:
            return {"ok": True, "format": "webm_yuva420p", "path": str(out), "frames": count}
        logger.debug("Transparent WebM codec unavailable (rc=%s): %s", rc, stderr_out[:120])
    except Exception as exc:
        logger.debug("Transparent WebM export fell back to PNG sequence: %s", exc)

    seq_dir = out.with_suffix("")
    frames = export_image_sequence(
        scenes, seq_dir, style_id=style_id, style_variant=style_variant,
        width=width, height=height, fps=fps, transparent=True, max_frames=max_frames,
    )
    return {"ok": bool(frames), "format": "png_rgba_sequence", "path": str(seq_dir), "frames": len(frames)}

