"""Interactive Pre-Render Storyboard Editor & Live Frame Preview Dialog."""
from __future__ import annotations

import copy
from typing import Any, Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QFont, QImage, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)


_BACKGROUNDS = [
    "ABSTRACT", "STAGE", "OFFICE", "CITY", "CLASSROOM", "CAFE",
    "PARK", "SPACE", "MOUNTAIN", "HIGHWAY", "CAVE", "CASTLE",
]
_EMOTIONS = ["NEUTRAL", "HAPPY", "EXCITED", "CALM", "CONFUSED", "SURPRISED", "SAD", "ANGRY"]
_CAMERAS = ["MEDIUM", "WIDE", "CLOSE_UP", "ZOOM_IN", "PAN_RIGHT", "CAMERA_SHAKE"]
_ACTIONS = [
    "STAND", "EXPLAIN", "POINT_RIGHT", "WALK", "THINK", "CELEBRATE",
    "TYPING_LAPTOP", "SIT", "READ", "WAVE", "JUMP", "FACEPALM",
]


class _ScenePreviewWorker(QThread):
    """Renders a single storyboard scene frame off the GUI thread."""

    frame_ready = Signal(int, QImage)

    def __init__(self, idx: int, scene: dict[str, Any], style_id: str, variant: Optional[str]) -> None:
        super().__init__()
        self._idx = idx
        self._scene = copy.deepcopy(scene)
        self._style_id = style_id
        self._variant = variant

    def run(self) -> None:
        try:
            from animation.scene_composer import SceneComposer
            comp = SceneComposer(
                style=self._style_id,
                width=360,
                height=360,
                fps=12,
                style_variant=self._variant,
            )
            frames = list(comp.compose_scene_stream(self._scene, duration=0.25))
            SceneComposer.clear_caches()
            if frames:
                rgb = frames[min(1, len(frames) - 1)].convert("RGBA")
                raw = rgb.tobytes("raw", "RGBA")
                qimg = QImage(raw, rgb.width, rgb.height, rgb.width * 4, QImage.Format_RGBA8888).copy()
                self.frame_ready.emit(self._idx, qimg)
        except Exception:
            pass


class StoryboardDialog(QDialog):
    """Allows reviewing and tweaking planned scenes before running the full MP4 render."""

    def __init__(
        self,
        scenes: list[dict[str, Any]],
        style_id: str = "s1_rsa_whiteboard",
        style_variant: Optional[str] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._scenes = [copy.deepcopy(s) for s in scenes]
        self._style_id = style_id
        self._style_variant = style_variant
        self._current_idx = 0
        self._updating_ui = False
        self._preview_worker: Optional[_ScenePreviewWorker] = None

        self.setWindowTitle("Interactive Storyboard Editor — Stickman Studio")
        self.setMinimumSize(860, 560)
        self.setStyleSheet(
            "QDialog { background: #0A0E17; color: #F1F5F9; }"
            "QListWidget { background: #111827; border: 1px solid #1E2B45; border-radius: 8px; color: #F1F5F9; }"
            "QListWidget::item:selected { background: #7C3AED; color: #FFFFFF; border-radius: 4px; }"
            "QPlainTextEdit, QComboBox { background: #0D1424; border: 1px solid #1E2B45; border-radius: 6px; color: #F1F5F9; padding: 6px; }"
            "QPushButton { background: #1E293B; color: #F1F5F9; border: 1px solid #334155; border-radius: 6px; padding: 7px 14px; }"
            "QPushButton:hover { border-color: #38BDF8; }"
        )
        self._setup_ui()
        if self._scenes:
            self._scene_list.setCurrentRow(0)

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        hdr = QLabel("Inspect, adjust scene framing/emotions/narration, and preview frames before encoding MP4.")
        hdr.setStyleSheet("color: #94A3B8; font-size: 12px;")
        root.addWidget(hdr)

        splitter = QSplitter(Qt.Horizontal)

        self._scene_list = QListWidget()
        self._scene_list.setMinimumWidth(250)
        for i, sc in enumerate(self._scenes):
            narr = str(sc.get("narration") or sc.get("scene_title") or f"Scene {i + 1}").strip()
            dur = float(sc.get("duration", 3.0))
            item = QListWidgetItem(f"{i + 1}. ({dur:.1f}s) {narr[:42]}")
            self._scene_list.addItem(item)
        self._scene_list.currentRowChanged.connect(self._on_scene_selected)
        splitter.addWidget(self._scene_list)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(10, 0, 0, 0)
        rv.setSpacing(10)

        top_preview = QHBoxLayout()
        self._preview_lbl = QLabel("Rendering scene preview…")
        self._preview_lbl.setFixedSize(260, 260)
        self._preview_lbl.setAlignment(Qt.AlignCenter)
        self._preview_lbl.setStyleSheet("background: #05080F; border: 1px solid #1E2B45; border-radius: 8px; color: #64748B;")
        top_preview.addWidget(self._preview_lbl)

        form = QFormLayout()
        form.setSpacing(8)
        self._bg_combo = QComboBox()
        self._bg_combo.addItems(_BACKGROUNDS)
        self._bg_combo.currentTextChanged.connect(self._save_current_fields)
        form.addRow("Background:", self._bg_combo)

        self._emo_combo = QComboBox()
        self._emo_combo.addItems(_EMOTIONS)
        self._emo_combo.currentTextChanged.connect(self._save_current_fields)
        form.addRow("Emotion:", self._emo_combo)

        self._cam_combo = QComboBox()
        self._cam_combo.addItems(_CAMERAS)
        self._cam_combo.currentTextChanged.connect(self._save_current_fields)
        form.addRow("Camera:", self._cam_combo)

        self._act_combo = QComboBox()
        self._act_combo.addItems(_ACTIONS)
        self._act_combo.currentTextChanged.connect(self._save_current_fields)
        form.addRow("Hero Pose:", self._act_combo)

        self._refresh_btn = QPushButton("🔄 Refresh Frame Preview")
        self._refresh_btn.clicked.connect(self._render_current_preview)
        form.addRow("", self._refresh_btn)

        top_preview.addLayout(form, stretch=1)
        rv.addLayout(top_preview)

        rv.addWidget(QLabel("Scene Narration:"))
        self._narr_edit = QPlainTextEdit()
        self._narr_edit.setMaximumHeight(110)
        self._narr_edit.textChanged.connect(self._save_current_fields)
        rv.addWidget(self._narr_edit)

        splitter.addWidget(right)
        splitter.setSizes([270, 560])
        root.addWidget(splitter, stretch=1)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        ok_btn = btns.button(QDialogButtonBox.Ok)
        ok_btn.setText("🎬 Render With These Edits")
        ok_btn.setStyleSheet("background: #7C3AED; color: white; font-weight: bold; padding: 8px 18px; border: none;")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        root.addWidget(btns)

    def _on_scene_selected(self, row: int) -> None:
        if row < 0 or row >= len(self._scenes):
            return
        self._current_idx = row
        sc = self._scenes[row]
        self._updating_ui = True
        try:
            bg = str(sc.get("background", "ABSTRACT")).upper()
            if self._bg_combo.findText(bg) < 0:
                self._bg_combo.addItem(bg)
            self._bg_combo.setCurrentText(bg)

            emo = str(sc.get("emotion", "NEUTRAL")).upper()
            if self._emo_combo.findText(emo) < 0:
                self._emo_combo.addItem(emo)
            self._emo_combo.setCurrentText(emo)

            cam = str(sc.get("camera", "MEDIUM")).upper()
            if self._cam_combo.findText(cam) < 0:
                self._cam_combo.addItem(cam)
            self._cam_combo.setCurrentText(cam)

            chars = sc.get("characters") or []
            act = str(chars[0].get("action", sc.get("action", "STAND")) if chars and isinstance(chars[0], dict) else sc.get("action", "STAND")).upper()
            if self._act_combo.findText(act) < 0:
                self._act_combo.addItem(act)
            self._act_combo.setCurrentText(act)

            self._narr_edit.setPlainText(str(sc.get("narration", "")))
        finally:
            self._updating_ui = False
        self._render_current_preview()

    def _save_current_fields(self) -> None:
        if self._updating_ui or self._current_idx < 0 or self._current_idx >= len(self._scenes):
            return
        sc = self._scenes[self._current_idx]
        sc["background"] = self._bg_combo.currentText()
        sc["emotion"] = self._emo_combo.currentText()
        sc["camera"] = self._cam_combo.currentText()
        act = self._act_combo.currentText()
        sc["action"] = act
        if isinstance(sc.get("characters"), list) and sc["characters"] and isinstance(sc["characters"][0], dict):
            sc["characters"][0]["action"] = act
            sc["characters"][0]["emotion"] = sc["emotion"]
        narr = self._narr_edit.toPlainText().strip()
        sc["narration"] = narr
        item = self._scene_list.item(self._current_idx)
        if item is not None:
            dur = float(sc.get("duration", 3.0))
            item.setText(f"{self._current_idx + 1}. ({dur:.1f}s) {narr[:42]}")

    def _render_current_preview(self) -> None:
        idx = self._current_idx
        if idx < 0 or idx >= len(self._scenes):
            return
        if self._preview_worker is not None and self._preview_worker.isRunning():
            self._preview_worker.wait(500)
        self._preview_lbl.setText("Rendering frame…")
        self._preview_worker = _ScenePreviewWorker(idx, self._scenes[idx], self._style_id, self._style_variant)
        self._preview_worker.frame_ready.connect(self._on_preview_ready)
        self._preview_worker.start()

    def _on_preview_ready(self, idx: int, qimg: QImage) -> None:
        if idx == self._current_idx and not qimg.isNull():
            self._preview_lbl.setPixmap(QPixmap.fromImage(qimg).scaled(256, 256, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def get_edited_scenes(self) -> list[dict[str, Any]]:
        """Return updated deep copy of all storyboard scenes."""
        return [copy.deepcopy(s) for s in self._scenes]

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if self._preview_worker is not None and self._preview_worker.isRunning():
            self._preview_worker.wait(1000)
        super().closeEvent(event)

