# Created by Atharv Hatwar
"""
timeline_widget.py - Professional 13-Track Interactive Video Timeline Editor.
=============================================================================
Supports independent visual tracks for Scenes, Characters, Objects, Backgrounds,
Animations, Dialogue, Narration, Music, SFX, Camera, Lighting, VFX & Transitions
with scrubbing, play/pause, frame stepping, zoom, snapping, splitting, clip
duration trimming, scene reordering, and track lock/visibility/mute toggles.
"""
from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import Qt, QRectF, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from engine.scene_graph import TRACK_NAMES

_TRACK_COLORS: dict[str, str] = {
    "Scenes": "#2563EB",
    "Characters": "#0F766E",
    "Objects": "#7C3AED",
    "Backgrounds": "#1D4ED8",
    "Animations": "#D97706",
    "Dialogue": "#DB2777",
    "Narration": "#0891B2",
    "Music": "#4F46E5",
    "SFX": "#EA580C",
    "Camera": "#475569",
    "Lighting": "#CA8A04",
    "VFX": "#9333EA",
    "Transitions": "#334155",
}


class _TimelineCanvas(QWidget):
    scene_clicked = Signal(int)
    scene_moved = Signal(int, int)
    playhead_moved = Signal(int, float)  # (scene_idx, local_t_norm)
    clip_trimmed = Signal(int, float)  # (scene_idx, new_duration)
    track_toggled = Signal(str, str, bool)  # (track_name, prop "locked"|"muted"|"visible", new_val)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._scenes: list[dict[str, Any]] = []
        self._selected = 0
        self._playhead_s = 0.0
        self._px_per_sec = 32.0
        self._snap_enabled = True
        self._show_all_tracks = False
        self._rail_w = 122.0
        self._row_h = 21.0
        self._drag_mode: Optional[str] = None
        self._drag_idx: Optional[int] = None
        self._track_states: dict[str, dict[str, bool]] = {
            t: {"visible": True, "locked": False, "muted": False} for t in TRACK_NAMES
        }
        self._recalc_size()

    def _active_tracks(self) -> tuple[str, ...]:
        if self._show_all_tracks:
            return TRACK_NAMES
        return ("Scenes", "Characters", "Objects", "Animations", "Dialogue", "Camera", "Lighting")

    def _recalc_size(self) -> None:
        total = max(6.0, sum(max(0.8, float(s.get("duration", 3.0) or 3.0)) for s in self._scenes))
        tracks = self._active_tracks()
        self.setMinimumWidth(int(self._rail_w + total * self._px_per_sec + 40))
        self.setMinimumHeight(int(len(tracks) * self._row_h + 18))

    def set_data(self, scenes: list[dict[str, Any]], selected_idx: int) -> None:
        self._scenes = scenes
        self._selected = max(0, min(selected_idx, max(0, len(scenes) - 1)))
        self._recalc_size()
        self.update()

    def set_playhead(self, time_s: float) -> None:
        total = max(0.5, sum(max(0.8, float(s.get("duration", 3.0) or 3.0)) for s in self._scenes))
        self._playhead_s = max(0.0, min(total, float(time_s)))
        self.update()

    def set_zoom(self, px_per_sec: float) -> None:
        self._px_per_sec = max(12.0, min(90.0, float(px_per_sec)))
        self._recalc_size()
        self.update()

    def set_show_all_tracks(self, show_all: bool) -> None:
        self._show_all_tracks = bool(show_all)
        self._recalc_size()
        self.update()

    def _time_at_x(self, x_pos: float) -> float:
        return max(0.0, (x_pos - self._rail_w) / max(1.0, self._px_per_sec))

    def _scene_at_x(self, x_pos: float) -> tuple[int, float, float]:
        if not self._scenes:
            return 0, 0.0, 0.0
        t = self._time_at_x(x_pos)
        cur = 0.0
        for idx, sc in enumerate(self._scenes):
            dur = max(0.8, float(sc.get("duration", 3.0) or 3.0))
            if t <= cur + dur or idx == len(self._scenes) - 1:
                return idx, max(0.0, min(1.0, (t - cur) / dur)), cur + dur
            cur += dur
        return len(self._scenes) - 1, 1.0, cur

    def _is_right_edge_hit(self, x_pos: float) -> Optional[int]:
        cur = self._rail_w
        for idx, sc in enumerate(self._scenes):
            dur = max(0.8, float(sc.get("duration", 3.0) or 3.0))
            cur += dur * self._px_per_sec
            if abs(x_pos - cur) <= 5.0:
                return idx
        return None

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() != Qt.LeftButton:
            super().mousePressEvent(event)
            return
        x = event.position().x()
        y = event.position().y()
        tracks = self._active_tracks()
        if x < self._rail_w:
            row_i = int((y - 12.0) / self._row_h)
            if 0 <= row_i < len(tracks):
                tname = tracks[row_i]
                # Lock/Mute toggle buttons at right side of rail (x in [86..102], [103..119])
                if 86 <= x < 103:
                    val = not self._track_states[tname]["locked"]
                    self._track_states[tname]["locked"] = val
                    self.track_toggled.emit(tname, "locked", val)
                elif 103 <= x <= self._rail_w:
                    val = not self._track_states[tname]["muted"]
                    self._track_states[tname]["muted"] = val
                    self.track_toggled.emit(tname, "muted", val)
                self.update()
            return

        edge_idx = self._is_right_edge_hit(x)
        if edge_idx is not None:
            self._drag_mode = "trim"
            self._drag_idx = edge_idx
            return

        if not self._scenes:
            return
        idx, local_t, _ = self._scene_at_x(x)
        self._drag_mode = "move" if y <= 12.0 + self._row_h else "scrub"
        self._drag_idx = idx
        self._playhead_s = self._time_at_x(x)
        self.scene_clicked.emit(idx)
        self.playhead_moved.emit(idx, local_t)
        self.update()

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if not self._drag_mode or self._drag_idx is None:
            return
        x = event.position().x()
        if self._drag_mode == "scrub":
            t = self._time_at_x(x)
            if self._snap_enabled:
                t = round(t * 2.0) / 2.0
            self._playhead_s = t
            idx, local_t, _ = self._scene_at_x(self._rail_w + t * self._px_per_sec)
            self.playhead_moved.emit(idx, local_t)
            self.update()
        elif self._drag_mode == "trim" and 0 <= self._drag_idx < len(self._scenes):
            sc_start = sum(max(0.8, float(s.get("duration", 3.0) or 3.0)) for s in self._scenes[:self._drag_idx])
            new_dur = max(0.8, min(20.0, self._time_at_x(x) - sc_start))
            if self._snap_enabled:
                new_dur = round(new_dur * 4.0) / 4.0
            self._scenes[self._drag_idx]["duration"] = round(new_dur, 2)
            self._recalc_size()
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if self._drag_mode == "move" and self._drag_idx is not None and self._scenes:
            dst, _, _ = self._scene_at_x(event.position().x())
            if dst != self._drag_idx:
                self.scene_moved.emit(self._drag_idx, dst)
        elif self._drag_mode == "trim" and self._drag_idx is not None and 0 <= self._drag_idx < len(self._scenes):
            self.clip_trimmed.emit(self._drag_idx, float(self._scenes[self._drag_idx].get("duration", 3.0)))
        self._drag_mode = None
        self._drag_idx = None
        super().mouseReleaseEvent(event)

    def _clip_label(self, track: str, sc: dict[str, Any], idx: int) -> str:
        if track == "Scenes":
            return f"{idx + 1}:{str(sc.get('background', 'BG'))[:7]}"
        if track == "Characters":
            chars = sc.get("characters") or []
            return f"{len(chars)} actor(s)"
        if track == "Objects":
            objs = sc.get("objects") or []
            return f"{len(objs)} prop(s)" if objs else "—"
        if track == "Backgrounds":
            return str(sc.get("background", "STUDIO"))[:10]
        if track == "Animations":
            chars = sc.get("characters") or []
            tr_cnt = sum(len(c.get("action_tracks") or []) for c in chars if isinstance(c, dict))
            act = str((chars[0].get("action") if chars else sc.get("action")) or "STAND")
            return f"{act[:7]} ({tr_cnt})" if tr_cnt else act[:9]
        if track == "Dialogue":
            dlgs = sc.get("dialogue_tracks") or []
            return f"{len(dlgs)} line(s)" if dlgs else "—"
        if track == "Narration":
            return (str(sc.get("narration") or ""))[:14] or "—"
        if track == "Camera":
            return str(sc.get("camera", "MEDIUM"))[:9]
        if track == "Lighting":
            lt = sc.get("lighting") or sc.get("world") or {}
            return str(lt.get("mode") or lt.get("light") or "day")[:8]
        if track == "VFX":
            eff = sc.get("effects") or []
            w = (sc.get("world") or {}).get("weather") or ""
            return (",".join(eff)[:8] or w or "clean")
        if track == "Transitions":
            return str(sc.get("transition_in", "CUT"))[:8]
        return track[:6]

    def paintEvent(self, event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#0B111E"))
        tracks = self._active_tracks()

        f = p.font()
        f.setPointSize(8)
        f.setBold(True)
        p.setFont(f)

        for ri, tname in enumerate(tracks):
            ry = 12.0 + ri * self._row_h
            st = self._track_states[tname]
            p.setPen(QColor("#475569" if st["muted"] else "#94A3B8"))
            p.drawText(QRectF(4, ry, 80, self._row_h - 2), Qt.AlignVCenter | Qt.AlignLeft, tname[:11])
            p.setPen(QColor("#F59E0B" if st["locked"] else "#475569"))
            p.drawText(QRectF(86, ry, 15, self._row_h - 2), Qt.AlignCenter, "L")
            p.setPen(QColor("#EF4444" if st["muted"] else "#475569"))
            p.drawText(QRectF(103, ry, 15, self._row_h - 2), Qt.AlignCenter, "M")

        if self._scenes:
            cursor = self._rail_w
            for idx, sc in enumerate(self._scenes):
                dur = max(0.8, float(sc.get("duration", 3.0) or 3.0))
                bw = max(20.0, dur * self._px_per_sec - 2.0)
                is_sel = idx == self._selected
                for ri, tname in enumerate(tracks):
                    ry = 12.0 + ri * self._row_h + 1
                    r = QRectF(cursor, ry, bw, self._row_h - 3)
                    col = QColor(_TRACK_COLORS.get(tname, "#334155"))
                    if self._track_states[tname]["muted"]:
                        col.setAlpha(90)
                    elif ri > 0 and not is_sel:
                        col.setAlpha(185)
                    p.setPen(QPen(QColor("#F8FAFC" if is_sel else "#1E293B"), 1.5 if is_sel else 1.0))
                    p.setBrush(col)
                    p.drawRoundedRect(r, 3, 3)
                    p.setPen(QColor("#F8FAFC"))
                    p.drawText(r.adjusted(3, 0, -3, 0), Qt.AlignCenter, self._clip_label(tname, sc, idx))
                cursor += bw + 2.0

        # Red playhead scrubber line
        px = self._rail_w + self._playhead_s * self._px_per_sec
        p.setPen(QPen(QColor("#EF4444"), 2))
        p.drawLine(int(px), 2, int(px), self.height() - 2)


class StudioTimelineWidget(QWidget):
    """Scrollable multi-track timeline container with transport & zoom controls."""

    scene_clicked = Signal(int)
    scene_moved = Signal(int, int)
    playhead_changed = Signal(int, float)
    split_requested = Signal(int, float)
    clip_trimmed = Signal(int, float)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._scenes: list[dict[str, Any]] = []
        self._playing = False
        self._play_timer = QTimer(self)
        self._play_timer.setInterval(80)
        self._play_timer.timeout.connect(self._on_tick)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(3)

        ctrl = QHBoxLayout()
        self._play_btn = QPushButton("▶ Play")
        self._play_btn.clicked.connect(self.toggle_play)
        ctrl.addWidget(self._play_btn)

        prev_f = QPushButton("⏮ -1F")
        prev_f.clicked.connect(lambda: self.step_frame(-1))
        ctrl.addWidget(prev_f)

        next_f = QPushButton("+1F ⏭")
        next_f.clicked.connect(lambda: self.step_frame(1))
        ctrl.addWidget(next_f)

        self._split_btn = QPushButton("✂ Split")
        self._split_btn.clicked.connect(self._emit_split)
        ctrl.addWidget(self._split_btn)

        self._tracks_btn = QPushButton("13 Tracks")
        self._tracks_btn.setCheckable(True)
        self._tracks_btn.toggled.connect(self._on_toggle_tracks)
        ctrl.addWidget(self._tracks_btn)

        self._snap_btn = QPushButton("Snap")
        self._snap_btn.setCheckable(True)
        self._snap_btn.setChecked(True)
        ctrl.addWidget(self._snap_btn)

        ctrl.addWidget(QLabel("Zoom:"))
        self._zoom_slider = QSlider(Qt.Horizontal)
        self._zoom_slider.setRange(14, 80)
        self._zoom_slider.setValue(32)
        self._zoom_slider.setMaximumWidth(95)
        ctrl.addWidget(self._zoom_slider)

        self._time_lbl = QLabel("00:00.0")
        self._time_lbl.setStyleSheet("color: #38BDF8; font-family: Consolas;")
        ctrl.addWidget(self._time_lbl)
        ctrl.addStretch()
        root.addLayout(ctrl)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMaximumHeight(175)
        self._canvas = _TimelineCanvas()
        scroll.setWidget(self._canvas)
        root.addWidget(scroll)

        self._snap_btn.toggled.connect(lambda v: setattr(self._canvas, "_snap_enabled", v))
        self._zoom_slider.valueChanged.connect(self._canvas.set_zoom)
        self._canvas.scene_clicked.connect(self.scene_clicked.emit)
        self._canvas.scene_moved.connect(self.scene_moved.emit)
        self._canvas.clip_trimmed.connect(self.clip_trimmed.emit)
        self._canvas.playhead_moved.connect(self._on_canvas_playhead)

    def _on_toggle_tracks(self, checked: bool) -> None:
        self._canvas.set_show_all_tracks(checked)

    def _on_canvas_playhead(self, idx: int, local_t: float) -> None:
        self._update_time_label()
        self.playhead_changed.emit(idx, local_t)

    def _update_time_label(self) -> None:
        s = self._canvas._playhead_s
        self._time_lbl.setText(f"{int(s // 60):02d}:{s % 60:04.1f}")

    def set_data(self, scenes: list[dict[str, Any]], selected_idx: int) -> None:
        self._scenes = scenes
        self._canvas.set_data(scenes, selected_idx)

    def toggle_play(self) -> None:
        self._playing = not self._playing
        self._play_btn.setText("⏸ Pause" if self._playing else "▶ Play")
        if self._playing:
            self._play_timer.start()
        else:
            self._play_timer.stop()

    def stop_playback(self) -> None:
        self._playing = False
        self._play_btn.setText("▶ Play")
        self._play_timer.stop()

    def step_frame(self, delta: int) -> None:
        step = (1.0 / 12.0) * float(delta)
        self._canvas.set_playhead(self._canvas._playhead_s + step)
        idx, local_t, _ = self._canvas._scene_at_x(
            self._canvas._rail_w + self._canvas._playhead_s * self._canvas._px_per_sec
        )
        self._update_time_label()
        self.playhead_changed.emit(idx, local_t)

    def _on_tick(self) -> None:
        total = max(0.5, sum(max(0.8, float(s.get("duration", 3.0) or 3.0)) for s in self._scenes))
        nxt = self._canvas._playhead_s + 0.08
        if nxt >= total:
            nxt = 0.0
        self._canvas.set_playhead(nxt)
        idx, local_t, _ = self._canvas._scene_at_x(self._canvas._rail_w + nxt * self._canvas._px_per_sec)
        self._update_time_label()
        self.playhead_changed.emit(idx, local_t)

    def _emit_split(self) -> None:
        idx, local_t, _ = self._canvas._scene_at_x(
            self._canvas._rail_w + self._canvas._playhead_s * self._canvas._px_per_sec
        )
        self.split_requested.emit(idx, local_t)

    def track_names(self) -> tuple[str, ...]:
        return TRACK_NAMES

