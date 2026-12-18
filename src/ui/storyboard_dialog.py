"""Interactive Professional Animation Editor & Multi-Track Timeline Workspace."""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import Qt, QRectF, QThread, Signal
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from engine.nl_editor import apply_nl_command
from engine.scene_contract import validate_scene
from engine.scene_copilot import SceneCopilot
from engine.scene_graph import create_scene_graph, to_legacy_scenes
from ui.interactive_canvas import InteractiveCanvasWidget
from ui.timeline_widget import StudioTimelineWidget
from utils.project_store import load_reusable_templates, save_reusable_template


_BACKGROUNDS = [
    "ABSTRACT", "STAGE", "OFFICE", "CITY", "CLASSROOM", "CAFE", "LIBRARY",
    "PARK", "NATURE_FOREST", "HOME", "BEDROOM", "KITCHEN", "WORKSHOP",
    "SCIENCE_LAB", "SPACE_COSMOS", "MOUNTAIN", "HIGHWAY", "CAVE",
    "MEDIEVAL_CASTLE", "CASTLE", "HOSPITAL", "FITNESS_GYM", "FINANCE",
]
_EMOTIONS = [
    "NEUTRAL", "HAPPY", "EXCITED", "CALM", "CONFUSED", "SURPRISED",
    "SAD", "ANGRY", "FEAR", "NERVOUS", "PROUD", "CONFIDENT",
]
_CAMERAS = [
    "MEDIUM", "WIDE", "EXTREME_WIDE", "CLOSE_UP", "EXTREME_CLOSE",
    "OVER_SHOULDER", "REVEAL", "ZOOM_IN", "ZOOM_OUT", "PAN_LEFT",
    "PAN_RIGHT", "PUNCH_IN", "CAMERA_SHAKE",
]
_ACTIONS = [
    "STAND", "EXPLAIN", "POINT_RIGHT", "WALK_RIGHT", "WALK", "RUN", "SPRINT_FAST",
    "THINK", "CELEBRATE", "TYPING_LAPTOP", "SIT_DOWN", "STAND_UP", "READ",
    "WAVE", "JUMP", "CLIMB", "LIFT", "CARRY", "PUSH", "PULL", "FACEPALM", "CRY",
]
_TRANSITIONS = ["CUT", "FADE", "SLIDE_LEFT", "SLIDE_RIGHT", "ZOOM_IN", "VHS_GLITCH"]
_ACCESSORIES = ["none", "ponytail", "glasses", "hat", "crown"]
_HELD_PROPS = [
    "NONE", "BOOK", "PHONE", "MONEY", "COFFEE", "BRIEFCASE",
    "ATOM", "FRACTIONS", "CROWN", "CRATE", "SHIELD", "TROPHY",
]
_ASSET_CATALOG = [
    "CAR", "ROCKET", "BOOK", "LAPTOP", "MONEY", "ATOM", "FRACTIONS", "CROWN",
    "HOUSE", "TREE", "COFFEE", "SHIELD", "TROPHY", "CLOCK", "LIGHTBULB",
    "BRAIN", "DUMBBELL", "DOG", "CAT", "BAR_CHART", "BALANCE_SCALE",
]


_MultiTrackTimelineWidget = StudioTimelineWidget


class _ScenePreviewWorker(QThread):
    """Renders a single storyboard scene frame at a requested normalized time off the GUI thread."""

    frame_ready = Signal(int, QImage)

    def __init__(
        self,
        idx: int,
        scene: dict[str, Any],
        style_id: str,
        variant: Optional[str],
        scrub_t: float = 0.5,
        video_format: str = "1:1",
    ) -> None:
        super().__init__()
        self._idx = idx
        self._scene = copy.deepcopy(scene)
        self._style_id = style_id
        self._variant = variant
        self._scrub_t = max(0.0, min(1.0, float(scrub_t)))
        self._video_format = str(video_format or "1:1")

    def run(self) -> None:
        try:
            from animation.scene_composer import SceneComposer
            pw, ph = (234, 416) if self._video_format == "9:16" else ((416, 234) if self._video_format == "16:9" else (320, 320))
            comp = SceneComposer(
                style=self._style_id,
                width=pw,
                height=ph,
                fps=12,
                style_variant=self._variant,
            )
            dur = max(0.5, float(self._scene.get("duration", 2.0) or 2.0))
            n_frames = max(2, int(round(dur * 12)))
            sample_idx = min(n_frames - 1, max(0, int(round(self._scrub_t * (n_frames - 1)))))
            frames = list(comp.compose_scene_stream(self._scene, duration=dur, sample_frames=(sample_idx,)))
            SceneComposer.clear_caches()
            if frames:
                rgb = frames[0].convert("RGBA")
                raw = rgb.tobytes("raw", "RGBA")
                qimg = QImage(raw, rgb.width, rgb.height, rgb.width * 4, QImage.Format_RGBA8888).copy()
                self.frame_ready.emit(self._idx, qimg)
        except Exception:
            pass


class StoryboardDialog(QDialog):
    """Professional Storyboard Editor with timeline, inspectors, keyframes, NL edits, Undo/Redo & Critic."""

    def __init__(
        self,
        scenes: list[dict[str, Any]],
        style_id: str = "s1_rsa_whiteboard",
        style_variant: Optional[str] = None,
        parent: Optional[QWidget] = None,
        *,
        cis_mode: bool = False,
        projects_dir: Optional[str | Path] = None,
        regenerate_fn: Optional[Callable[[int, dict[str, Any]], dict[str, Any]]] = None,
        llm_manager: Any = None,
        video_format: str = "1:1",
        has_rendered_video: bool = False,
    ) -> None:
        super().__init__(parent)
        self._scenes = [copy.deepcopy(s) for s in scenes]
        self._style_id = style_id
        self._style_variant = style_variant
        self._cis_mode = cis_mode
        self._projects_dir = Path(projects_dir) if projects_dir else None
        self._regenerate_fn = regenerate_fn
        self._llm_manager = llm_manager
        self._video_format = str(video_format or "1:1")
        self._has_rendered_video = bool(has_rendered_video)
        self.wants_render: bool = True
        self._current_idx = 0
        self._selected_actor_idx = 0
        self._selected_entity_id: Optional[str] = None
        self._updating_ui = False
        self._preview_worker: Optional[_ScenePreviewWorker] = None
        self._pending_preview_refresh = False
        self._undo_stack: list[list[dict[str, Any]]] = []
        self._redo_stack: list[list[dict[str, Any]]] = []
        self._branches: dict[str, list[dict[str, Any]]] = {"main": copy.deepcopy(self._scenes)}
        self._active_branch = "main"
        self._pending_copilot_result: Optional[dict[str, Any]] = None
        self._dark_theme = True
        self._copilot = SceneCopilot(llm_manager=llm_manager, projects_dir=str(self._projects_dir) if self._projects_dir else None)

        self.setWindowTitle("Animation Workspace & Storyboard Editor — Stickman Studio")
        self.setMinimumSize(780, 560)
        self._apply_theme(dark=True)
        self._setup_ui()
        QShortcut(QKeySequence("Ctrl+Z"), self).activated.connect(self.undo)
        QShortcut(QKeySequence("Ctrl+Y"), self).activated.connect(self.redo)
        if self._scenes:
            self._rebuild_scene_list(0)
        else:
            self._status_lbl.setText("No scenes available yet.")

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        toolbar = QHBoxLayout()
        self._undo_btn = QPushButton("↩ Undo")
        self._undo_btn.clicked.connect(self.undo)
        toolbar.addWidget(self._undo_btn)

        self._redo_btn = QPushButton("↪ Redo")
        self._redo_btn.clicked.connect(self.redo)
        toolbar.addWidget(self._redo_btn)

        self._dup_btn = QPushButton("⧉ Duplicate")
        self._dup_btn.clicked.connect(self.duplicate_current_scene)
        toolbar.addWidget(self._dup_btn)

        self._del_btn = QPushButton("✕ Delete")
        self._del_btn.clicked.connect(self.delete_current_scene)
        toolbar.addWidget(self._del_btn)

        self._regen_btn = QPushButton("✦ Regenerate Scene")
        self._regen_btn.clicked.connect(self.regenerate_current_scene)
        toolbar.addWidget(self._regen_btn)

        self._critic_btn = QPushButton("🔍 Run Visual Critic")
        self._critic_btn.clicked.connect(self.run_visual_critic)
        toolbar.addWidget(self._critic_btn)
        toolbar.addStretch()
        root.addLayout(toolbar)

        toolbar_row2 = QHBoxLayout()
        self._branch_combo = QComboBox()
        self._branch_combo.addItem("Branch: main", "main")
        self._branch_combo.currentIndexChanged.connect(self._on_branch_switched)
        toolbar_row2.addWidget(self._branch_combo)
        branch_btn = QPushButton("+ Branch")
        branch_btn.clicked.connect(self.create_scene_branch)
        toolbar_row2.addWidget(branch_btn)

        self._theme_btn = QPushButton("☀ Light")
        self._theme_btn.clicked.connect(lambda: self._apply_theme(not self._dark_theme))
        toolbar_row2.addWidget(self._theme_btn)

        source_txt = "Synced with generated video" if self._has_rendered_video else "Pre-Render Draft (not exported to MP4 yet)"
        self._status_lbl = QLabel(source_txt)
        self._status_lbl.setStyleSheet("color: #38BDF8; font-size: 11px;")
        self._status_lbl.setWordWrap(True)
        toolbar_row2.addWidget(self._status_lbl, stretch=1)
        root.addLayout(toolbar_row2)

        nl_bar = QHBoxLayout()
        self._copilot_target_lbl = QLabel("Scene 1 | Any Entity")
        self._copilot_target_lbl.setStyleSheet("color: #A78BFA; font-size: 11px; font-weight: bold;")
        nl_bar.addWidget(self._copilot_target_lbl)
        self._nl_edit = QLineEdit()
        self._nl_edit.setPlaceholderText(
            "Scene Copilot e.g.: 'Add a lamp beside him', 'Make the lamp glow', "
            "'Make him walk toward the girl', 'Make an airplane fly above both characters', 'At 00:05 ...'"
        )
        self._nl_edit.returnPressed.connect(self.apply_nl_instruction)
        nl_bar.addWidget(self._nl_edit, stretch=1)
        self._preview_apply_chk = QCheckBox("Preview Change")
        nl_bar.addWidget(self._preview_apply_chk)
        self._nl_apply_btn = QPushButton("✨ Copilot Apply")
        self._nl_apply_btn.clicked.connect(self.apply_nl_instruction)
        nl_bar.addWidget(self._nl_apply_btn)
        self._accept_preview_btn = QPushButton("✓ Accept")
        self._accept_preview_btn.hide()
        self._accept_preview_btn.clicked.connect(self._accept_pending_copilot)
        nl_bar.addWidget(self._accept_preview_btn)
        self._discard_preview_btn = QPushButton("✕ Discard")
        self._discard_preview_btn.hide()
        self._discard_preview_btn.clicked.connect(self._discard_pending_copilot)
        nl_bar.addWidget(self._discard_preview_btn)
        root.addLayout(nl_bar)

        self._timeline_widget = StudioTimelineWidget()
        self._timeline_widget.scene_clicked.connect(lambda idx: self._scene_list.setCurrentRow(idx))
        self._timeline_widget.scene_moved.connect(self.move_scene)
        self._timeline_widget.playhead_changed.connect(self._on_timeline_playhead)
        self._timeline_widget.split_requested.connect(self._split_scene_at)
        self._timeline_widget.clip_trimmed.connect(self._on_clip_trimmed)
        root.addWidget(self._timeline_widget)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)

        self._scene_list = QListWidget()
        self._scene_list.setMinimumWidth(190)
        self._scene_list.setDragDropMode(QAbstractItemView.InternalMove)
        self._scene_list.setDefaultDropAction(Qt.MoveAction)
        self._scene_list.model().rowsMoved.connect(self._on_list_rows_moved)
        self._scene_list.currentRowChanged.connect(self._on_scene_selected)
        splitter.addWidget(self._scene_list)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(8, 0, 0, 0)
        rv.setSpacing(8)

        top_preview = QHBoxLayout()
        preview_col = QVBoxLayout()
        self._preview_lbl = InteractiveCanvasWidget()
        self._preview_lbl.setMinimumSize(250, 260)
        self._preview_lbl.setMaximumSize(390, 390)
        self._preview_lbl.entity_selected.connect(self._on_canvas_entity_selected)
        self._preview_lbl.entity_modified.connect(self._on_canvas_entity_modified)
        preview_col.addWidget(self._preview_lbl)

        canvas_tools = QHBoxLayout()
        for lbl_t, fn in (("Z+", lambda: self._shift_layer_z(2)), ("Z-", lambda: self._shift_layer_z(-2)), ("Glow", self._toggle_selected_glow), ("Lock", self._toggle_selected_lock)):
            b = QPushButton(lbl_t)
            b.clicked.connect(fn)
            canvas_tools.addWidget(b)
        preview_col.addLayout(canvas_tools)

        scrub_row = QHBoxLayout()
        scrub_row.addWidget(QLabel("Scrub:"))
        self._scrub_slider = QSlider(Qt.Horizontal)
        self._scrub_slider.setRange(0, 100)
        self._scrub_slider.setValue(50)
        self._scrub_slider.sliderReleased.connect(self._render_current_preview)
        scrub_row.addWidget(self._scrub_slider)
        self._refresh_btn = QPushButton("🔄")
        self._refresh_btn.setToolTip("Refresh frame preview")
        self._refresh_btn.clicked.connect(self._render_current_preview)
        scrub_row.addWidget(self._refresh_btn)
        preview_col.addLayout(scrub_row)
        top_preview.addLayout(preview_col)

        self._inspector_tabs = QTabWidget()

        tab_scene = QWidget()
        form = QFormLayout(tab_scene)
        form.setSpacing(6)
        self._bg_combo = QComboBox()
        self._bg_combo.addItems(_BACKGROUNDS)
        self._bg_combo.currentTextChanged.connect(self._on_field_edited)
        form.addRow("Background:", self._bg_combo)

        self._emo_combo = QComboBox()
        self._emo_combo.addItems(_EMOTIONS)
        self._emo_combo.currentTextChanged.connect(self._on_field_edited)
        form.addRow("Emotion:", self._emo_combo)

        self._cam_combo = QComboBox()
        self._cam_combo.addItems(_CAMERAS)
        self._cam_combo.currentTextChanged.connect(self._on_field_edited)
        form.addRow("Camera:", self._cam_combo)

        self._trans_combo = QComboBox()
        self._trans_combo.addItems(_TRANSITIONS)
        self._trans_combo.currentTextChanged.connect(self._on_field_edited)
        form.addRow("Transition In:", self._trans_combo)

        self._dur_spin = QDoubleSpinBox()
        self._dur_spin.setRange(0.8, 15.0)
        self._dur_spin.setSingleStep(0.25)
        self._dur_spin.valueChanged.connect(self._on_field_edited)
        form.addRow("Duration (s):", self._dur_spin)

        self._lock_chk = QCheckBox("Lock scene against auto-director overwrite")
        self._lock_chk.toggled.connect(self._on_field_edited)
        form.addRow("", self._lock_chk)
        self._inspector_tabs.addTab(tab_scene, "Scene && Camera")

        tab_char = QWidget()
        cf = QFormLayout(tab_char)
        cf.setSpacing(6)
        char_sel_row = QHBoxLayout()
        self._actor_slot_combo = QComboBox()
        self._actor_slot_combo.addItems(["Actor 1", "Actor 2"])
        self._actor_slot_combo.currentIndexChanged.connect(self._on_actor_slot_changed)
        char_sel_row.addWidget(self._actor_slot_combo)
        self._add_actor_btn = QPushButton("+ Add 2nd Actor")
        self._add_actor_btn.clicked.connect(self._toggle_second_actor)
        char_sel_row.addWidget(self._add_actor_btn)
        cf.addRow("Slot:", char_sel_row)

        self._char_name_edit = QLineEdit()
        self._char_name_edit.editingFinished.connect(self._on_field_edited)
        cf.addRow("Name:", self._char_name_edit)

        self._char_gender_combo = QComboBox()
        self._char_gender_combo.addItems(["male", "female"])
        self._char_gender_combo.currentTextChanged.connect(self._on_field_edited)
        cf.addRow("Gender:", self._char_gender_combo)

        self._char_acc_combo = QComboBox()
        self._char_acc_combo.addItems(_ACCESSORIES)
        self._char_acc_combo.currentTextChanged.connect(self._on_field_edited)
        cf.addRow("Accessory:", self._char_acc_combo)

        self._act_combo = QComboBox()
        self._act_combo.addItems(_ACTIONS)
        self._act_combo.currentTextChanged.connect(self._on_field_edited)
        cf.addRow("Hero Pose:", self._act_combo)

        self._held_combo = QComboBox()
        self._held_combo.addItems(_HELD_PROPS)
        self._held_combo.currentTextChanged.connect(self._on_field_edited)
        cf.addRow("Held Prop:", self._held_combo)

        self._char_color_edit = QLineEdit()
        self._char_color_edit.setPlaceholderText("#1583BC")
        self._char_color_edit.editingFinished.connect(self._on_field_edited)
        cf.addRow("Accent Hex:", self._char_color_edit)

        self._inspector_tabs.addTab(tab_char, "Characters")

        tab_kf = QWidget()
        kf = QFormLayout(tab_kf)
        kf.setSpacing(6)
        self._start_x_spin = QDoubleSpinBox()
        self._start_x_spin.setRange(0.05, 0.95)
        self._start_x_spin.setSingleStep(0.05)
        self._start_x_spin.valueChanged.connect(self._on_field_edited)
        kf.addRow("Start X:", self._start_x_spin)

        self._end_x_spin = QDoubleSpinBox()
        self._end_x_spin.setRange(0.05, 0.95)
        self._end_x_spin.setSingleStep(0.05)
        self._end_x_spin.valueChanged.connect(self._on_field_edited)
        kf.addRow("End X:", self._end_x_spin)

        self._scale_spin = QDoubleSpinBox()
        self._scale_spin.setRange(0.60, 1.80)
        self._scale_spin.setSingleStep(0.05)
        self._scale_spin.valueChanged.connect(self._on_field_edited)
        kf.addRow("Actor Scale:", self._scale_spin)

        self._speed_spin = QDoubleSpinBox()
        self._speed_spin.setRange(0.40, 2.00)
        self._speed_spin.setSingleStep(0.10)
        self._speed_spin.valueChanged.connect(self._on_field_edited)
        kf.addRow("Motion Speed:", self._speed_spin)

        self._easing_combo = QComboBox()
        self._easing_combo.addItems(["linear", "ease_in_out", "spring"])
        self._easing_combo.currentTextChanged.connect(self._on_field_edited)
        kf.addRow("Easing:", self._easing_combo)

        asset_row = QHBoxLayout()
        self._asset_search = QLineEdit()
        self._asset_search.setPlaceholderText("Filter or describe any object (e.g. 'red motorcycle')…")
        self._asset_search.textChanged.connect(self._filter_assets)
        kf.addRow("Custom / Search:", self._asset_search)
        self._asset_combo = QComboBox()
        self._asset_combo.addItems(_ASSET_CATALOG)
        asset_row.addWidget(self._asset_combo, stretch=1)
        attach_btn = QPushButton("+ Attach Asset")
        attach_btn.clicked.connect(self._attach_asset_to_scene)
        asset_row.addWidget(attach_btn)
        synth_btn = QPushButton("✦ Synthesize")
        synth_btn.clicked.connect(self._synthesize_custom_object)
        asset_row.addWidget(synth_btn)
        kf.addRow("Asset Browser:", asset_row)

        tpl_row = QHBoxLayout()
        self._tpl_combo = QComboBox()
        tpl_row.addWidget(self._tpl_combo, stretch=1)
        save_tpl_btn = QPushButton("Save Template")
        save_tpl_btn.clicked.connect(self._save_current_as_template)
        tpl_row.addWidget(save_tpl_btn)
        apply_tpl_btn = QPushButton("Apply")
        apply_tpl_btn.clicked.connect(self._apply_selected_template)
        tpl_row.addWidget(apply_tpl_btn)
        kf.addRow("Templates:", tpl_row)

        self._inspector_tabs.addTab(tab_kf, "Keyframes && Assets")

        top_preview.addWidget(self._inspector_tabs, stretch=1)
        rv.addLayout(top_preview)

        rv.addWidget(QLabel("Scene Narration:"))
        self._narr_edit = QPlainTextEdit()
        self._narr_edit.setMaximumHeight(82)
        self._narr_edit.textChanged.connect(self._on_field_edited)
        rv.addWidget(self._narr_edit)

        splitter.addWidget(right)
        splitter.setSizes([255, 730])
        root.addWidget(splitter, stretch=1)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        ok_btn = btns.button(QDialogButtonBox.Ok)
        ok_btn.setText("🎬 Render With These Edits")
        ok_btn.setStyleSheet("background: #7C3AED; color: white; font-weight: bold; padding: 8px 18px; border: none;")
        save_only_btn = btns.addButton("💾 Keep Edits", QDialogButtonBox.ActionRole)
        save_only_btn.clicked.connect(lambda: (setattr(self, "wants_render", False), self.accept()))
        btns.accepted.connect(lambda: (setattr(self, "wants_render", True), self.accept()))
        btns.rejected.connect(self.reject)
        root.addWidget(btns)
        self._refresh_template_combo()

    def _push_undo(self) -> None:
        self._undo_stack.append(copy.deepcopy(self._scenes))
        if len(self._undo_stack) > 40:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def undo(self) -> None:
        if not self._undo_stack:
            self._status_lbl.setText("Nothing to undo.")
            return
        self._redo_stack.append(copy.deepcopy(self._scenes))
        self._scenes = self._undo_stack.pop()
        idx = min(self._current_idx, max(0, len(self._scenes) - 1))
        self._rebuild_scene_list(idx)
        self._status_lbl.setText("Undid edit.")

    def redo(self) -> None:
        if not self._redo_stack:
            self._status_lbl.setText("Nothing to redo.")
            return
        self._undo_stack.append(copy.deepcopy(self._scenes))
        self._scenes = self._redo_stack.pop()
        idx = min(self._current_idx, max(0, len(self._scenes) - 1))
        self._rebuild_scene_list(idx)
        self._status_lbl.setText("Redid edit.")

    def _rebuild_scene_list(self, select_idx: int) -> None:
        self._updating_ui = True
        try:
            self._scene_list.clear()
            for i, sc in enumerate(self._scenes):
                sc["scene_id"] = i + 1
                narr = str(sc.get("narration") or sc.get("scene_title") or f"Scene {i + 1}").strip()
                dur = float(sc.get("duration", 3.0) or 3.0)
                lock_mark = "🔒 " if sc.get("locked") else ""
                item = QListWidgetItem(f"{i + 1}. {lock_mark}({dur:.1f}s) {narr[:38]}")
                item.setData(Qt.UserRole, i)
                self._scene_list.addItem(item)
            target = max(0, min(select_idx, len(self._scenes) - 1))
            if self._scenes:
                self._scene_list.setCurrentRow(target)
        finally:
            self._updating_ui = False
        if self._scenes:
            self._on_scene_selected(target)

    def _on_list_rows_moved(self, *_args) -> None:
        if self._updating_ui or len(self._scenes) <= 1:
            return
        self._push_undo()
        new_order: list[dict[str, Any]] = []
        for r in range(self._scene_list.count()):
            orig_i = self._scene_list.item(r).data(Qt.UserRole)
            if isinstance(orig_i, int) and 0 <= orig_i < len(self._scenes):
                new_order.append(self._scenes[orig_i])
        if len(new_order) == len(self._scenes):
            self._scenes = new_order
        self._rebuild_scene_list(self._scene_list.currentRow())
        self._status_lbl.setText("Reordered scenes.")

    def move_scene(self, src_idx: int, dst_idx: int) -> None:
        if not (0 <= src_idx < len(self._scenes) and 0 <= dst_idx < len(self._scenes)) or src_idx == dst_idx:
            return
        self._push_undo()
        item = self._scenes.pop(src_idx)
        self._scenes.insert(dst_idx, item)
        self._rebuild_scene_list(dst_idx)
        self._status_lbl.setText(f"Moved Scene {src_idx + 1} → {dst_idx + 1}.")

    def duplicate_current_scene(self) -> None:
        if not (0 <= self._current_idx < len(self._scenes)):
            return
        self._push_undo()
        dup = copy.deepcopy(self._scenes[self._current_idx])
        self._scenes.insert(self._current_idx + 1, dup)
        self._rebuild_scene_list(self._current_idx + 1)
        self._status_lbl.setText(f"Duplicated Scene {self._current_idx}.")

    def delete_current_scene(self) -> None:
        if len(self._scenes) <= 1:
            self._status_lbl.setText("Cannot delete the last remaining scene.")
            return
        self._push_undo()
        del self._scenes[self._current_idx]
        next_i = min(self._current_idx, len(self._scenes) - 1)
        self._rebuild_scene_list(next_i)
        self._status_lbl.setText("Deleted scene.")

    def regenerate_current_scene(self) -> None:
        if not (0 <= self._current_idx < len(self._scenes)):
            return
        self._push_undo()
        new_scenes, msg, changed = apply_nl_command(
            self._scenes, self._current_idx, "Regenerate this scene with a completely different visual concept",
            regenerate_fn=self._regenerate_fn,
        )
        if changed:
            self._scenes = new_scenes
            self._rebuild_scene_list(self._current_idx)
        self._status_lbl.setText(msg)

    def _apply_theme(self, dark: bool = True) -> None:
        self._dark_theme = bool(dark)
        if hasattr(self, "_theme_btn"):
            self._theme_btn.setText("☀ Light" if dark else "🌙 Dark")
        if dark:
            self.setStyleSheet(
                "QDialog { background: #0A0E17; color: #F1F5F9; }"
                "QListWidget { background: #111827; border: 1px solid #1E2B45; border-radius: 8px; color: #F1F5F9; }"
                "QListWidget::item:selected { background: #7C3AED; color: #FFFFFF; border-radius: 4px; }"
                "QPlainTextEdit, QComboBox, QLineEdit, QDoubleSpinBox { background: #0D1424; border: 1px solid #1E2B45; border-radius: 6px; color: #F1F5F9; padding: 5px; }"
                "QTabWidget::pane { border: 1px solid #1E2B45; border-radius: 6px; background: #0D1424; }"
                "QTabBar::tab { background: #111827; color: #94A3B8; padding: 6px 12px; border-top-left-radius: 6px; border-top-right-radius: 6px; }"
                "QTabBar::tab:selected { background: #1E293B; color: #F8FAFC; font-weight: bold; }"
                "QPushButton { background: #1E293B; color: #F1F5F9; border: 1px solid #334155; border-radius: 6px; padding: 5px 9px; }"
                "QPushButton:hover { border-color: #38BDF8; }"
            )
        else:
            self.setStyleSheet(
                "QDialog { background: #F1F5F9; color: #0F172A; }"
                "QListWidget { background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 8px; color: #0F172A; }"
                "QListWidget::item:selected { background: #6D28D9; color: #FFFFFF; border-radius: 4px; }"
                "QPlainTextEdit, QComboBox, QLineEdit, QDoubleSpinBox { background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px; color: #0F172A; padding: 5px; }"
                "QTabWidget::pane { border: 1px solid #CBD5E1; border-radius: 6px; background: #FFFFFF; }"
                "QTabBar::tab { background: #E2E8F0; color: #334155; padding: 6px 12px; border-top-left-radius: 6px; border-top-right-radius: 6px; }"
                "QTabBar::tab:selected { background: #FFFFFF; color: #0F172A; font-weight: bold; }"
                "QPushButton { background: #E2E8F0; color: #0F172A; border: 1px solid #94A3B8; border-radius: 6px; padding: 5px 9px; }"
                "QPushButton:hover { border-color: #0284C7; }"
            )

    def _filter_assets(self, text: str) -> None:
        q = (text or "").strip().lower()
        self._asset_combo.blockSignals(True)
        self._asset_combo.clear()
        matches = [a for a in _ASSET_CATALOG if not q or q in a.lower()]
        self._asset_combo.addItems(matches or _ASSET_CATALOG)
        self._asset_combo.blockSignals(False)

    def _synthesize_custom_object(self) -> None:
        desc = (self._asset_search.text() or "").strip()
        if not desc or not (0 <= self._current_idx < len(self._scenes)):
            return
        from engine.dynamic_object_engine import find_or_synthesize_asset
        self._push_undo()
        obj = find_or_synthesize_asset(desc, projects_dir=str(self._projects_dir) if self._projects_dir else None)
        sc = self._scenes[self._current_idx]
        objs = list(sc.get("objects") or [])
        objs.append(obj)
        sc["objects"] = objs
        self._selected_entity_id = obj["id"]
        self._copilot_target_lbl.setText(f"Scene {self._current_idx + 1} | {obj['id']}")
        self._status_lbl.setText(f"Synthesized procedural object '{desc[:28]}'.")
        self._render_current_preview()

    def _on_canvas_entity_selected(self, ids: list[str]) -> None:
        self._selected_entity_id = ids[-1] if ids else None
        lbl = self._selected_entity_id or "Any Entity"
        self._copilot_target_lbl.setText(f"Scene {self._current_idx + 1} | {lbl}")

    def _on_canvas_entity_modified(self, entity_id: str, changes: dict[str, Any]) -> None:
        if not (0 <= self._current_idx < len(self._scenes)):
            return
        self._push_undo()
        sc = self._scenes[self._current_idx]
        for ob in sc.get("objects") or []:
            if isinstance(ob, dict) and ob.get("id") == entity_id:
                ob.update(changes)
        for ch in sc.get("characters") or []:
            if isinstance(ch, dict) and ch.get("id") == entity_id:
                ch.update(changes)
        self._load_actor_fields()
        self._render_current_preview()
        self._status_lbl.setText(f"Updated {entity_id} geometry on canvas.")

    def _shift_layer_z(self, delta: int) -> None:
        if not self._selected_entity_id or not (0 <= self._current_idx < len(self._scenes)):
            return
        sc = self._scenes[self._current_idx]
        for item in list(sc.get("objects") or []) + list(sc.get("characters") or []):
            if isinstance(item, dict) and item.get("id") == self._selected_entity_id:
                self._push_undo()
                item["layer_z"] = max(0, min(200, int(item.get("layer_z", 12)) + delta))
                self._status_lbl.setText(f"{self._selected_entity_id} layer_z -> {item['layer_z']}")
                self._render_current_preview()
                return

    def _toggle_selected_glow(self) -> None:
        if not self._selected_entity_id or not (0 <= self._current_idx < len(self._scenes)):
            return
        sc = self._scenes[self._current_idx]
        for ob in sc.get("objects") or []:
            if isinstance(ob, dict) and ob.get("id") == self._selected_entity_id:
                self._push_undo()
                ob["glow"] = not bool(ob.get("glow", False))
                ob["glow_intensity"] = 1.1 if ob["glow"] else 0.0
                self._status_lbl.setText(f"{ob['id']} glow={'ON' if ob['glow'] else 'OFF'}")
                self._render_current_preview()
                return

    def _toggle_selected_lock(self) -> None:
        if not self._selected_entity_id or not (0 <= self._current_idx < len(self._scenes)):
            return
        sc = self._scenes[self._current_idx]
        for item in list(sc.get("objects") or []) + list(sc.get("characters") or []):
            if isinstance(item, dict) and item.get("id") == self._selected_entity_id:
                self._push_undo()
                item["locked"] = not bool(item.get("locked", False))
                self._preview_lbl.set_scene_data(sc)
                self._status_lbl.setText(f"{item['id']} locked={item['locked']}")
                return

    def _on_timeline_playhead(self, idx: int, local_t: float) -> None:
        if 0 <= idx < len(self._scenes):
            if idx != self._current_idx:
                self._scene_list.setCurrentRow(idx)
            self._scrub_slider.blockSignals(True)
            self._scrub_slider.setValue(int(round(local_t * 100)))
            self._scrub_slider.blockSignals(False)
            self._render_current_preview(nonblocking=True)

    def _split_scene_at(self, idx: int, local_t: float) -> None:
        if not (0 <= idx < len(self._scenes)):
            return
        self._push_undo()
        sc = self._scenes[idx]
        dur = float(sc.get("duration", 3.5) or 3.5)
        split_s = max(0.8, round(dur * max(0.2, min(0.8, local_t)), 2))
        sc["duration"] = split_s
        clone = copy.deepcopy(sc)
        clone["duration"] = max(0.8, round(dur - split_s, 2))
        self._scenes.insert(idx + 1, clone)
        self._rebuild_scene_list(idx)
        self._status_lbl.setText(f"Split Scene {idx + 1} into two clips.")

    def _on_clip_trimmed(self, idx: int, new_dur: float) -> None:
        if 0 <= idx < len(self._scenes):
            self._scenes[idx]["duration"] = round(float(new_dur), 2)
            if idx == self._current_idx:
                self._dur_spin.blockSignals(True)
                self._dur_spin.setValue(round(float(new_dur), 2))
                self._dur_spin.blockSignals(False)
            self._status_lbl.setText(f"Trimmed Scene {idx + 1} -> {new_dur:.2f}s")

    def create_scene_branch(self, branch_name: Optional[str] = None) -> str:
        name = branch_name or f"Alt {len(self._branches)}"
        self._branches[self._active_branch] = copy.deepcopy(self._scenes)
        self._branches[name] = copy.deepcopy(self._scenes)
        self._branch_combo.addItem(f"Branch: {name}", name)
        self._branch_combo.setCurrentIndex(self._branch_combo.count() - 1)
        self._active_branch = name
        self._status_lbl.setText(f"Created scene branch '{name}'.")
        return name

    def _on_branch_switched(self, idx: int) -> None:
        bname = self._branch_combo.itemData(idx)
        if not bname or bname not in self._branches or bname == self._active_branch:
            return
        self._branches[self._active_branch] = copy.deepcopy(self._scenes)
        self._active_branch = str(bname)
        self._scenes = copy.deepcopy(self._branches[self._active_branch])
        self._rebuild_scene_list(min(self._current_idx, len(self._scenes) - 1))
        self._status_lbl.setText(f"Switched to branch '{bname}'.")

    def compare_branches(self, branch_a: str = "main", branch_b: Optional[str] = None) -> list[str]:
        bname = branch_b or self._active_branch
        sa = self._branches.get(branch_a) or []
        sb = self._scenes if bname == self._active_branch else (self._branches.get(bname) or [])
        diffs: list[str] = []
        for i in range(max(len(sa), len(sb))):
            a = sa[i] if i < len(sa) else {}
            b = sb[i] if i < len(sb) else {}
            changed = [k for k in ("background", "camera", "emotion", "duration", "world", "objects") if a.get(k) != b.get(k)]
            if changed:
                diffs.append(f"Scene {i + 1}: changed {', '.join(changed)}")
        return diffs

    def _accept_pending_copilot(self) -> None:
        res = self._pending_copilot_result
        self._pending_copilot_result = None
        self._accept_preview_btn.hide()
        self._discard_preview_btn.hide()
        if res and isinstance(res.get("after_graph"), dict):
            self._push_undo()
            self._scenes = to_legacy_scenes(res["after_graph"])
            self._rebuild_scene_list(int(res.get("scene_idx", self._current_idx)))
            self._status_lbl.setText(str(res.get("message") or "Accepted Copilot preview."))

    def _discard_pending_copilot(self) -> None:
        self._pending_copilot_result = None
        self._accept_preview_btn.hide()
        self._discard_preview_btn.hide()
        self._status_lbl.setText("Discarded pending Copilot change.")

    def apply_nl_instruction(self) -> None:
        import os

        cmd = self._nl_edit.text().strip()
        if not cmd or not (0 <= self._current_idx < len(self._scenes)):
            return

        low = cmd.lower()
        # Handle regenerate / smooth shortcuts via legacy handler, otherwise execute unified V3 SceneCopilot
        if not any(k in low for k in ("regenerate", "different concept", "different visual", "new concept", "recreate scene", "smoother", "smooth", "fluid")):
            graph = create_scene_graph(self._scenes)
            preview_only = self._preview_apply_chk.isChecked()
            res = self._copilot.process_instruction(
                graph,
                self._current_idx,
                cmd,
                selected_entity_id=self._selected_entity_id,
                apply_immediately=True,
            )
            if res.get("status") == "clarify" and res.get("clarification_candidates") and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
                cands = res["clarification_candidates"]
                choices = [f"{c['id']} ({c['description']})" for c in cands]
                picked, ok_p = QInputDialog.getItem(self, "Clarify Object", str(res.get("clarification_prompt") or "Choose target:"), choices, 0, False)
                if ok_p and picked in choices:
                    chosen_id = cands[choices.index(picked)]["id"]
                    self._selected_entity_id = chosen_id
                    res = self._copilot.process_instruction(
                        graph, self._current_idx, cmd, selected_entity_id=chosen_id, apply_immediately=True
                    )
            if preview_only:
                if res.get("ok"):
                    self._pending_copilot_result = res
                    self._accept_preview_btn.show()
                    self._discard_preview_btn.show()
                    ops_desc = ", ".join(str(o.get("type")) for o in (res.get("operations") or []))
                    self._status_lbl.setText(f"Preview ready ({ops_desc}) — click Accept or Discard.")
                else:
                    self._status_lbl.setText(str(res.get("clarification_prompt") or res.get("message") or "No change."))
                return
            if res.get("ok") and isinstance(res.get("after_graph"), dict):
                self._push_undo()
                self._scenes = to_legacy_scenes(res["after_graph"])
                new_idx = int(res.get("scene_idx", self._current_idx))
                if self._copilot.last_object_id:
                    self._selected_entity_id = self._copilot.last_object_id
                    self._copilot_target_lbl.setText(f"Scene {new_idx + 1} | {self._selected_entity_id}")
                self._rebuild_scene_list(new_idx)
                self._nl_edit.clear()
                self._status_lbl.setText(str(res.get("message") or "Applied Copilot edit."))
                return
            if res.get("status") == "clarify":
                self._status_lbl.setText(str(res.get("clarification_prompt") or res.get("message")))
                return

        new_scenes, msg, changed = apply_nl_command(
            self._scenes, self._current_idx, cmd,
            llm_manager=self._llm_manager, regenerate_fn=self._regenerate_fn,
        )
        if changed:
            self._push_undo()
            self._scenes = new_scenes
            self._rebuild_scene_list(self._current_idx)
            self._nl_edit.clear()
        self._status_lbl.setText(msg)

    def run_visual_critic(self) -> None:
        from animation.scene_composer import SceneComposer
        from engine.visual_critic import VisualCritic

        frames_by_scene: dict[int, list[Any]] = {}
        comp = SceneComposer(style=self._style_id, width=256, height=256, fps=10, style_variant=self._style_variant)
        try:
            for i, sc in enumerate(self._scenes[:8]):
                dur = max(0.5, float(sc.get("duration", 2.0) or 2.0))
                sample_frames = list(comp.compose_scene_stream(sc, duration=dur, sample_frames=(1,)))
                if sample_frames:
                    frames_by_scene[i] = sample_frames
        finally:
            SceneComposer.clear_caches()

        self._push_undo()
        repaired, report = VisualCritic.audit_and_repair(
            self._scenes, frames_by_scene=frames_by_scene, regenerate_fn=self._regenerate_fn
        )
        self._scenes = repaired
        self._rebuild_scene_list(self._current_idx)
        self._status_lbl.setText(
            f"Critic [{report['evaluation_mode']}]: {report['overall_score']}/100 • "
            f"{len(report.get('repairs_applied', []))} fixed • {len(report['warnings'])} warnings"
        )

    def _on_actor_slot_changed(self, idx: int) -> None:
        self._selected_actor_idx = max(0, idx)
        self._load_actor_fields()

    def _toggle_second_actor(self) -> None:
        if not (0 <= self._current_idx < len(self._scenes)):
            return
        self._push_undo()
        sc = self._scenes[self._current_idx]
        chars = list(sc.get("characters") or [])
        if len(chars) < 2:
            if chars:
                chars[0]["start_x"] = chars[0]["end_x"] = 0.30
                chars[0]["facing"] = "right"
            chars.append({
                "id": "person_b", "name": "Maya", "gender": "female", "color": "#F43F5E",
                "accessory": "ponytail", "action": "LISTEN", "emotion": sc.get("emotion", "NEUTRAL"),
                "start_x": 0.70, "end_x": 0.70, "facing": "left",
            })
            sc["characters"] = chars
            self._actor_slot_combo.setCurrentIndex(1)
        else:
            sc["characters"] = chars[:1]
            self._actor_slot_combo.setCurrentIndex(0)
        self._on_scene_selected(self._current_idx)

    def _attach_asset_to_scene(self) -> None:
        if not (0 <= self._current_idx < len(self._scenes)):
            return
        self._push_undo()
        asset = self._asset_combo.currentText()
        sc = self._scenes[self._current_idx]
        objs = [o for o in (sc.get("objects") or []) if o != asset]
        objs.append(asset)
        sc["objects"] = objs[:4]
        sc["prop_kind"] = asset.lower()
        self._status_lbl.setText(f"Attached {asset} to Scene {self._current_idx + 1}.")
        self._render_current_preview()

    def _refresh_template_combo(self) -> None:
        self._tpl_combo.clear()
        if not self._projects_dir:
            self._tpl_combo.addItem("(No project dir)")
            return
        tpls = load_reusable_templates(self._projects_dir)
        for item in tpls:
            self._tpl_combo.addItem(item["name"], item["scene"])
        if self._tpl_combo.count() == 0:
            self._tpl_combo.addItem("(No saved templates)")

    def _save_current_as_template(self) -> None:
        if not (0 <= self._current_idx < len(self._scenes)):
            return
        if not self._projects_dir:
            from utils.app_paths import get_app_data_dir
            self._projects_dir = get_app_data_dir() / "projects"
        sc = self._scenes[self._current_idx]
        name = f"{sc.get('background', 'SCENE')} - {str(sc.get('action', 'POSE'))[:14]}"
        save_reusable_template(self._projects_dir, name, sc)
        self._refresh_template_combo()
        self._status_lbl.setText(f"Saved template '{name}'.")

    def _apply_selected_template(self) -> None:
        tpl_scene = self._tpl_combo.currentData()
        if not isinstance(tpl_scene, dict) or not (0 <= self._current_idx < len(self._scenes)):
            return
        self._push_undo()
        cur = self._scenes[self._current_idx]
        narr = cur.get("narration", "")
        merged = copy.deepcopy(tpl_scene)
        merged["narration"] = narr
        merged["scene_id"] = self._current_idx + 1
        self._scenes[self._current_idx] = validate_scene(merged, index=self._current_idx)
        self._rebuild_scene_list(self._current_idx)
        self._status_lbl.setText("Applied saved template (kept narration).")

    def _load_actor_fields(self) -> None:
        if not (0 <= self._current_idx < len(self._scenes)):
            return
        sc = self._scenes[self._current_idx]
        chars = sc.get("characters") or []
        slot = min(self._selected_actor_idx, max(0, len(chars) - 1))
        ch = chars[slot] if chars and isinstance(chars[slot], dict) else {}
        self._updating_ui = True
        try:
            self._add_actor_btn.setText("− Remove 2nd Actor" if len(chars) >= 2 else "+ Add 2nd Actor")
            self._char_name_edit.setText(str(ch.get("name", f"Actor {slot + 1}")))
            self._char_gender_combo.setCurrentText(str(ch.get("gender", "male")).lower())
            acc = str(ch.get("accessory", "none")).lower()
            if self._char_acc_combo.findText(acc) < 0:
                self._char_acc_combo.addItem(acc)
            self._char_acc_combo.setCurrentText(acc)

            act = str(ch.get("action", sc.get("action", "STAND"))).upper()
            if self._act_combo.findText(act) < 0:
                self._act_combo.addItem(act)
            self._act_combo.setCurrentText(act)

            held = str(ch.get("held_object", "") or "NONE").upper()
            if self._held_combo.findText(held) < 0:
                self._held_combo.addItem(held)
            self._held_combo.setCurrentText(held)
            self._char_color_edit.setText(str(ch.get("color", "#1583BC")))

            self._start_x_spin.setValue(float(ch.get("start_x", 0.5) or 0.5))
            self._end_x_spin.setValue(float(ch.get("end_x", ch.get("start_x", 0.5)) or 0.5))
            self._scale_spin.setValue(float(ch.get("scale", 1.0) or 1.0))
            self._speed_spin.setValue(float(ch.get("motion_speed", 1.0) or 1.0))
            self._easing_combo.setCurrentText(str(sc.get("easing", "linear") or "linear"))
        finally:
            self._updating_ui = False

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

            trans = str(sc.get("transition_in", "CUT")).upper()
            if self._trans_combo.findText(trans) < 0:
                self._trans_combo.addItem(trans)
            self._trans_combo.setCurrentText(trans)

            self._dur_spin.setValue(float(sc.get("duration", 3.0) or 3.0))
            self._lock_chk.setChecked(bool(sc.get("locked", False)))
            self._narr_edit.setPlainText(str(sc.get("narration", "")))
        finally:
            self._updating_ui = False
        self._load_actor_fields()
        self._timeline_widget.set_data(self._scenes, self._current_idx)
        self._render_current_preview()

    def _on_field_edited(self, *_args) -> None:
        if self._updating_ui or not (0 <= self._current_idx < len(self._scenes)):
            return
        self._save_current_fields()

    def _save_current_fields(self) -> None:
        if self._updating_ui or self._current_idx < 0 or self._current_idx >= len(self._scenes):
            return
        self._push_undo()
        sc = self._scenes[self._current_idx]
        sc["background"] = self._bg_combo.currentText()
        sc["emotion"] = self._emo_combo.currentText()
        sc["camera"] = self._cam_combo.currentText()
        sc["transition_in"] = self._trans_combo.currentText()
        sc["duration"] = round(float(self._dur_spin.value()), 2)
        sc["locked"] = bool(self._lock_chk.isChecked())
        sc["easing"] = self._easing_combo.currentText()

        chars = sc.get("characters")
        if isinstance(chars, list) and chars:
            slot = min(self._selected_actor_idx, len(chars) - 1)
            ch = chars[slot] if isinstance(chars[slot], dict) else {}
            ch["name"] = self._char_name_edit.text().strip() or ch.get("name", "")
            ch["gender"] = self._char_gender_combo.currentText()
            ch["accessory"] = self._char_acc_combo.currentText()
            ch["action"] = self._act_combo.currentText()
            ch["emotion"] = sc["emotion"]
            held = self._held_combo.currentText()
            ch["held_object"] = "" if held == "NONE" else held
            col = self._char_color_edit.text().strip()
            if col.startswith("#") and len(col) in (4, 7):
                ch["color"] = col
            ch["start_x"] = round(float(self._start_x_spin.value()), 2)
            ch["end_x"] = round(float(self._end_x_spin.value()), 2)
            ch["scale"] = round(float(self._scale_spin.value()), 2)
            ch["motion_speed"] = round(float(self._speed_spin.value()), 2)
            if slot == 0:
                sc["action"] = ch["action"]
        else:
            sc["action"] = self._act_combo.currentText()

        narr = self._narr_edit.toPlainText().strip()
        sc["narration"] = narr
        item = self._scene_list.item(self._current_idx)
        if item is not None:
            lock_mark = "🔒 " if sc.get("locked") else ""
            item.setText(f"{self._current_idx + 1}. {lock_mark}({sc['duration']:.1f}s) {narr[:38]}")
        self._timeline_widget.set_data(self._scenes, self._current_idx)

    def _render_current_preview(self, nonblocking: bool = False) -> None:
        idx = self._current_idx
        if idx < 0 or idx >= len(self._scenes):
            return
        if self._preview_worker is not None and self._preview_worker.isRunning():
            if nonblocking:
                self._pending_preview_refresh = True
                return
            self._preview_worker.wait(500)
        self._pending_preview_refresh = False
        if not nonblocking:
            self._preview_lbl.setText("Rendering frame…")
        scrub_t = self._scrub_slider.value() / 100.0
        self._preview_worker = _ScenePreviewWorker(
            idx, self._scenes[idx], self._style_id, self._style_variant, scrub_t, video_format=self._video_format
        )
        self._preview_worker.frame_ready.connect(self._on_preview_ready)
        self._preview_worker.start()

    def _on_preview_ready(self, idx: int, qimg: QImage) -> None:
        if idx == self._current_idx and not qimg.isNull():
            self._preview_lbl.set_frame(qimg, self._scenes[idx])
        if self._pending_preview_refresh and (self._preview_worker is None or not self._preview_worker.isRunning()):
            self._pending_preview_refresh = False
            self._render_current_preview(nonblocking=True)

    def get_edited_scenes(self) -> list[dict[str, Any]]:
        """Return updated deep copy of all storyboard scenes."""
        return [copy.deepcopy(s) for s in self._scenes]

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self._timeline_widget.stop_playback()
        if self._preview_worker is not None and self._preview_worker.isRunning():
            self._preview_worker.wait(1000)
        super().closeEvent(event)
