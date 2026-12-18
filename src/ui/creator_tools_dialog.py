"""Offline Content Creator Tools Dialog: Thumbnails, Highlights, Hooks, Retention & Pronunciation."""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from engine.creator_tools import (
    estimate_retention_curve,
    extract_short_format,
    generate_thumbnail,
    suggest_script_hooks,
)
from video.creator_exporter import export_image_sequence, export_transparent_video


class CreatorToolsDialog(QDialog):
    """Provides offline creator tools: thumbnail, short highlights, hooks, exports & pronunciation glossary."""

    def __init__(
        self,
        *,
        topic: str = "",
        script: str = "",
        scenes: Optional[list[dict[str, Any]]] = None,
        style_id: str = "s1_rsa_whiteboard",
        style_variant: Optional[str] = None,
        brand_handle: str = "",
        output_dir: str | Path = "output",
        pronunciation_map: Optional[dict[str, str]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._topic = topic
        self._script = script
        self._scenes = [copy.deepcopy(s) for s in (scenes or [])]
        self._style_id = style_id
        self._style_variant = style_variant
        self._brand_handle = brand_handle
        self._output_dir = Path(output_dir)
        self._pronunciation_map = dict(pronunciation_map or {})
        self._extracted_short_scenes: Optional[list[dict[str, Any]]] = None
        self._chosen_hook: str = ""

        self.setWindowTitle("Creator Studio Tools — Stickman Studio")
        self.setMinimumSize(780, 560)
        self.setStyleSheet(
            "QDialog { background: #0A0E17; color: #F1F5F9; }"
            "QPlainTextEdit, QDoubleSpinBox { background: #0D1424; border: 1px solid #1E2B45; border-radius: 6px; color: #F1F5F9; padding: 6px; }"
            "QTabWidget::pane { border: 1px solid #1E2B45; border-radius: 6px; background: #0D1424; }"
            "QTabBar::tab { background: #111827; color: #94A3B8; padding: 7px 14px; }"
            "QTabBar::tab:selected { background: #1E293B; color: #F8FAFC; font-weight: bold; }"
            "QPushButton { background: #1E293B; color: #F1F5F9; border: 1px solid #334155; border-radius: 6px; padding: 7px 12px; }"
            "QPushButton:hover { border-color: #38BDF8; }"
        )
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        tabs = QTabWidget()

        # Tab 1: Thumbnail & Hooks & Heuristic Retention
        t1 = QWidget()
        t1v = QVBoxLayout(t1)
        row_thumb = QHBoxLayout()
        self._thumb_preview = QLabel("Thumbnail preview")
        self._thumb_preview.setFixedSize(320, 180)
        self._thumb_preview.setAlignment(Qt.AlignCenter)
        self._thumb_preview.setStyleSheet("background: #05080F; border: 1px solid #1E2B45; border-radius: 6px;")
        row_thumb.addWidget(self._thumb_preview)

        thumb_ctrl = QVBoxLayout()
        self._thumb_btn = QPushButton("🖼 Generate Thumbnail PNG")
        self._thumb_btn.clicked.connect(self._on_generate_thumbnail)
        thumb_ctrl.addWidget(self._thumb_btn)

        self._hooks_btn = QPushButton("⚡ Suggest Opening Hooks & Estimate Retention")
        self._hooks_btn.clicked.connect(self._on_analyze_hooks_and_retention)
        thumb_ctrl.addWidget(self._hooks_btn)
        thumb_ctrl.addStretch()
        row_thumb.addLayout(thumb_ctrl)
        t1v.addLayout(row_thumb)

        self._insights_box = QPlainTextEdit()
        self._insights_box.setReadOnly(True)
        self._insights_box.setPlaceholderText("Hook suggestions and explicit heuristic retention report appear here.")
        t1v.addWidget(self._insights_box, stretch=1)
        tabs.addTab(t1, "Thumbnails & Retention")

        # Tab 2: Highlights & Multi-Format Exports
        t2 = QWidget()
        t2v = QVBoxLayout(t2)
        hl_form = QFormLayout()
        self._short_target_spin = QDoubleSpinBox()
        self._short_target_spin.setRange(5.0, 60.0)
        self._short_target_spin.setValue(20.0)
        hl_form.addRow("Short highlight target (sec):", self._short_target_spin)
        self._transparent_chk = QCheckBox("Transparent RGBA background for sequence / overlay export")
        hl_form.addRow("", self._transparent_chk)
        t2v.addLayout(hl_form)

        exp_btns = QHBoxLayout()
        self._extract_btn = QPushButton("✂ Extract Short Highlights")
        self._extract_btn.clicked.connect(self._on_extract_short)
        exp_btns.addWidget(self._extract_btn)

        self._seq_btn = QPushButton("🖼 Export PNG Sequence")
        self._seq_btn.clicked.connect(self._on_export_sequence)
        exp_btns.addWidget(self._seq_btn)

        self._alpha_vid_btn = QPushButton("🎞 Export Transparent Video")
        self._alpha_vid_btn.clicked.connect(self._on_export_transparent_video)
        exp_btns.addWidget(self._alpha_vid_btn)
        t2v.addLayout(exp_btns)

        self._export_log = QPlainTextEdit()
        self._export_log.setReadOnly(True)
        t2v.addWidget(self._export_log, stretch=1)
        tabs.addTab(t2, "Shorts & Exports")

        # Tab 3: Custom Vocabulary & Pronunciation Glossary
        t3 = QWidget()
        t3v = QVBoxLayout(t3)
        t3v.addWidget(QLabel("Custom pronunciation rules (one per line: term = spoken form, e.g. AI = A I):"))
        self._pron_edit = QPlainTextEdit()
        lines = [f"{k} = {v}" for k, v in self._pronunciation_map.items()]
        self._pron_edit.setPlainText("\n".join(lines))
        t3v.addWidget(self._pron_edit, stretch=1)
        tabs.addTab(t3, "Pronunciation Glossary")

        root.addWidget(tabs, stretch=1)
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        root.addWidget(btns)

    def _on_generate_thumbnail(self) -> Path:
        out = self._output_dir / "thumbnail_preview.png"
        res = generate_thumbnail(
            self._scenes, out, style_id=self._style_id, style_variant=self._style_variant,
            title=self._topic or "Stickman Studio", brand_handle=self._brand_handle,
        )
        pm = QPixmap(str(res))
        if not pm.isNull():
            self._thumb_preview.setPixmap(pm.scaled(316, 176, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self._insights_box.setPlainText(f"Saved thumbnail PNG to:\n{res}")
        return res

    def _on_analyze_hooks_and_retention(self) -> None:
        hooks = suggest_script_hooks(self._topic, self._script)
        ret = estimate_retention_curve(self._scenes)
        lines = ["SUGGESTED HOOKS:"] + [f" • {h}" for h in hooks]
        lines += ["", f"HEURISTIC RETENTION ESTIMATE ({ret['estimated_avg_retention_pct']}% avg):"]
        lines.append(f"Disclaimer: {ret['disclaimer']}")
        for pt in ret["points"]:
            lines.append(f"  Scene {pt['scene_id']} (@ {pt['t_end_sec']}s): ~{pt['retention_pct']}%")
        self._insights_box.setPlainText("\n".join(lines))

    def _on_extract_short(self) -> None:
        short_sc = extract_short_format(self._scenes, target_seconds=float(self._short_target_spin.value()))
        self._extracted_short_scenes = short_sc
        total_s = sum(float(s.get("duration", 3.0) or 3.0) for s in short_sc)
        self._export_log.setPlainText(
            f"Extracted {len(short_sc)} highlight scenes ({total_s:.1f}s total).\n"
            "Click OK to load these highlight scenes into the active workspace."
        )

    def _on_export_sequence(self) -> None:
        seq_dir = self._output_dir / "png_sequence"
        files = export_image_sequence(
            self._scenes, seq_dir, style_id=self._style_id, style_variant=self._style_variant,
            width=480, height=480, fps=10, transparent=self._transparent_chk.isChecked(), max_frames=120,
        )
        self._export_log.setPlainText(f"Exported {len(files)} PNG frames to:\n{seq_dir}")

    def _on_export_transparent_video(self) -> None:
        out_webm = self._output_dir / "transparent_overlay.webm"
        res = export_transparent_video(
            self._scenes, out_webm, style_id=self._style_id, style_variant=self._style_variant,
            width=480, height=480, fps=10, max_frames=120,
        )
        self._export_log.setPlainText(
            f"Transparent export complete ({res['format']}): {res['frames']} frames -> {res['path']}"
        )

    def get_pronunciation_map(self) -> dict[str, str]:
        mapping: dict[str, str] = {}
        for line in self._pron_edit.toPlainText().splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                ks, vs = k.strip(), v.strip()
                if ks and vs:
                    mapping[ks] = vs
        return mapping

    def get_extracted_short_scenes(self) -> Optional[list[dict[str, Any]]]:
        return copy.deepcopy(self._extracted_short_scenes) if self._extracted_short_scenes else None

