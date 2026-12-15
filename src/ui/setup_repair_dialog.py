"""First-launch verification, installer prerequisite sync, and selective repair UI."""
from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from utils.app_paths import get_install_dir, get_models_base_dir
from utils.prereq_manager import (
    build_install_plan,
    detect_hardware_profile,
    execute_install_plan,
    inspect_all_components,
    load_manifests,
)
from utils.version import APP_NAME, APP_VERSION

logger = logging.getLogger(__name__)

_STYLE = """
QDialog { background: #0A0E17; color: #F1F5F9; font-family: 'Segoe UI'; font-size: 12px; }
QGroupBox { border: 1px solid #1E2B45; border-radius: 8px; margin-top: 10px; color: #38BDF8; font-weight: bold; padding-top: 8px; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; }
QLabel { background: transparent; color: #E2E8F0; }
QPushButton { background: #141D2C; color: #F1F5F9; border: 1px solid #24334C; border-radius: 6px; padding: 7px 14px; }
QPushButton:hover { background: #1E293B; border-color: #38BDF8; }
QPushButton:disabled { background: #0D1117; color: #475569; }
QPushButton#primary { background: #7C3AED; border: none; font-weight: bold; color: white; padding: 8px 18px; }
QPushButton#primary:hover { background: #8B5CF6; }
QComboBox, QLineEdit { background: #090E18; border: 1px solid #202D42; border-radius: 6px; color: #F1F5F9; padding: 6px; }
QProgressBar { background: #0D1424; border: 1px solid #1E2B45; border-radius: 5px; height: 14px; text-align: center; color: #E2E8F0; }
QProgressBar::chunk { background: #7C3AED; border-radius: 4px; }
QPlainTextEdit { background: #070B14; border: 1px solid #1E2B45; border-radius: 6px; color: #CBD5E1; font-family: Consolas; font-size: 11px; }
"""


def _fmt_bytes(num: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if abs(num) < 1024.0:
            return f"{num:.1f} {unit}" if unit != "B" else f"{int(num)} B"
        num /= 1024.0
    return f"{num:.2f} GB"


class _SyncWorker(QThread):
    progress = Signal(dict)
    finished_sync = Signal(bool, list)

    def __init__(
        self,
        tasks: list,
        models_dir: Path,
        install_dir: Path,
        profile_id: str,
        pause_event: threading.Event,
        cancel_event: threading.Event,
    ) -> None:
        super().__init__()
        self._tasks = tasks
        self._models_dir = models_dir
        self._install_dir = install_dir
        self._profile_id = profile_id
        self._pause = pause_event
        self._cancel = cancel_event

    def run(self) -> None:
        ok, errs = execute_install_plan(
            tasks=self._tasks,
            models_dir=self._models_dir,
            install_dir=self._install_dir,
            profile_id=self._profile_id,
            progress_cb=lambda info: self.progress.emit(info),
            pause_event=self._pause,
            cancel_event=self._cancel,
        )
        self.finished_sync.emit(ok, errs)


class SetupRepairDialog(QDialog):
    """Unified UI for Installer Setup-Sync, First-Launch Verification, and Selective Repair."""

    def __init__(
        self,
        mode: str = "repair",  # "setup_sync" | "first_launch" | "repair"
        profile_id: str = "recommended",
        models_dir: Optional[Path] = None,
        install_dir: Optional[Path] = None,
        auto_start: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._mode = mode
        self._profile_id = profile_id
        self._install_dir = Path(install_dir or get_install_dir())
        self._models_dir = Path(models_dir or get_models_base_dir())
        self._auto_start = auto_start

        self._pause_event = threading.Event()
        self._cancel_event = threading.Event()
        self._worker: Optional[_SyncWorker] = None
        self._last_tasks: list = []

        titles = {
            "setup_sync": f"{APP_NAME} — Prerequisite & AI Model Setup",
            "first_launch": f"Welcome to {APP_NAME} v{APP_VERSION}",
            "repair": f"{APP_NAME} — Dependency Repair & Verification",
        }
        self.setWindowTitle(titles.get(mode, APP_NAME))
        self.setMinimumSize(680, 560)
        self.setStyleSheet(_STYLE)
        if mode == "setup_sync":
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self._setup_ui()
        self._refresh_state()

        if self._auto_start and mode == "setup_sync":
            QTimer.singleShot(120, self._start_sync)

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        self.raise_()
        self.activateWindow()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        header = QLabel(
            "⚙  Installing & Verifying Prerequisites"
            if self._mode == "setup_sync"
            else (f"🎬  First-Launch Environment Check (v{APP_VERSION})" if self._mode == "first_launch" else "🛠  Component Integrity & Selective Repair")
        )
        header.setStyleSheet("font-size: 16px; font-weight: bold; color: #F8FAFC;")
        root.addWidget(header)

        # Hardware card
        hw_grp = QGroupBox("Detected Hardware && Compatibility")
        hw_l = QVBoxLayout(hw_grp)
        self._hw_lbl = QLabel("Scanning hardware…")
        self._hw_lbl.setWordWrap(True)
        hw_l.addWidget(self._hw_lbl)
        root.addWidget(hw_grp)

        # Profile + Model Storage selector
        cfg_grp = QGroupBox("Profile && Model Storage")
        cg = QVBoxLayout(cfg_grp)

        p_row = QHBoxLayout()
        p_row.addWidget(QLabel("Profile:"))
        self._profile_combo = QComboBox()
        _, models_manifest = load_manifests()
        for pid, meta in models_manifest.get("profiles", {}).items():
            self._profile_combo.addItem(f"{meta.get('label', pid)}", pid)
        for idx in range(self._profile_combo.count()):
            if self._profile_combo.itemData(idx) == self._profile_id:
                self._profile_combo.setCurrentIndex(idx)
                break
        self._profile_combo.currentIndexChanged.connect(self._refresh_plan_summary)
        p_row.addWidget(self._profile_combo, stretch=1)
        cg.addLayout(p_row)

        m_row = QHBoxLayout()
        m_row.addWidget(QLabel("Models Dir:"))
        self._models_edit = QLineEdit(str(self._models_dir))
        self._models_edit.setReadOnly(True)
        m_row.addWidget(self._models_edit, stretch=1)
        self._browse_btn = QPushButton("Browse…")
        self._browse_btn.clicked.connect(self._browse_models_dir)
        m_row.addWidget(self._browse_btn)
        cg.addLayout(m_row)
        root.addWidget(cfg_grp)

        # Component Status & Selective Repair Checkboxes
        comp_grp = QGroupBox("Components Status (Existing Valid Files Are Reused Automatically)")
        cl = QVBoxLayout(comp_grp)
        self._status_box = QPlainTextEdit()
        self._status_box.setReadOnly(True)
        self._status_box.setMaximumHeight(145)
        cl.addWidget(self._status_box)
        self._force_repair_chk = QCheckBox("Verify checksums strictly and repair only missing or damaged items")
        self._force_repair_chk.setChecked(True)
        self._force_repair_chk.setEnabled(False)
        cl.addWidget(self._force_repair_chk)
        root.addWidget(comp_grp)

        # Progress section
        prog_grp = QGroupBox("Download && Verification Progress")
        pl = QVBoxLayout(prog_grp)
        self._plan_lbl = QLabel("Calculating required downloads…")
        pl.addWidget(self._plan_lbl)

        self._item_lbl = QLabel("Ready.")
        self._item_lbl.setStyleSheet("color: #38BDF8;")
        pl.addWidget(self._item_lbl)
        self._item_bar = QProgressBar()
        self._item_bar.setRange(0, 100)
        pl.addWidget(self._item_bar)

        self._overall_lbl = QLabel("Overall progress: 0%")
        pl.addWidget(self._overall_lbl)
        self._overall_bar = QProgressBar()
        self._overall_bar.setRange(0, 100)
        pl.addWidget(self._overall_bar)
        root.addWidget(prog_grp)

        # Actions
        btn_row = QHBoxLayout()
        self._pause_btn = QPushButton("⏸ Pause")
        self._pause_btn.setEnabled(False)
        self._pause_btn.clicked.connect(self._toggle_pause)
        btn_row.addWidget(self._pause_btn)

        self._retry_btn = QPushButton("↻ Retry")
        self._retry_btn.setVisible(False)
        self._retry_btn.clicked.connect(self._start_sync)
        btn_row.addWidget(self._retry_btn)

        btn_row.addStretch()

        self._skip_btn = QPushButton("Continue Without Downloading" if self._mode == "first_launch" else "Close")
        self._skip_btn.clicked.connect(self._on_close_or_cancel)
        btn_row.addWidget(self._skip_btn)

        self._action_btn = QPushButton("⬇ Download / Repair Missing" if self._mode != "setup_sync" else "⬇ Start Setup")
        self._action_btn.setObjectName("primary")
        self._action_btn.clicked.connect(self._start_sync)
        btn_row.addWidget(self._action_btn)

        root.addLayout(btn_row)

    def _browse_models_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Select AI Model Storage Directory", str(self._models_dir))
        if chosen:
            self._models_dir = Path(chosen)
            self._models_edit.setText(str(self._models_dir))
            self._refresh_state()

    def _refresh_state(self) -> None:
        hw = detect_hardware_profile(install_dir=self._install_dir, models_dir=self._models_dir)
        self._hw_lbl.setText(
            f"OS: {hw['os_version']} ({hw['architecture']})  |  RAM: {hw['available_ram_mb']} / {hw['total_ram_mb']} MB\n"
            f"CPU: {hw['cpu_name']} ({hw['cpu_threads']} threads)  |  GPU: {hw['acceleration_summary']}\n"
            f"Free Space — Install Drive: {hw['install_free_mb']:,} MB  |  Models Drive: {hw['models_free_mb']:,} MB"
        )
        self._refresh_plan_summary()

    def _refresh_plan_summary(self) -> None:
        pid = self._profile_combo.currentData() or self._profile_id
        comp = inspect_all_components(models_dir=self._models_dir, install_dir=self._install_dir)
        lines: list[str] = []
        for cid, info in comp.items():
            icon = "✓" if info["status"] == "installed" else ("♻" if info["status"] == "reusable" else ("⚠" if info["status"] == "corrupted" else "○"))
            lines.append(f"[{icon}] {info['name']}: {info['status'].upper()} ({info['detail']})")
        self._status_box.setPlainText("\n".join(lines))

        tasks, notes, total_bytes = build_install_plan(
            profile_id=pid,
            models_dir=self._models_dir,
            install_dir=self._install_dir,
        )
        self._last_tasks = tasks
        if not tasks:
            self._plan_lbl.setText("✓ All components for this profile are already installed and checksum-verified.")
            self._overall_bar.setValue(100)
            self._item_bar.setValue(100)
            self._action_btn.setText("✓ Continue")
            try:
                self._action_btn.clicked.disconnect()
            except Exception:
                pass
            self._action_btn.clicked.connect(self.accept)
        else:
            self._plan_lbl.setText(
                f"Items to download: {len(tasks)}  |  Estimated download size: {_fmt_bytes(total_bytes)}  |  "
                f"Reusing {len(notes)} verified component(s)"
            )
            self._action_btn.setText("⬇ Repair / Download Missing" if self._mode != "setup_sync" else "⬇ Download && Configure")
            try:
                self._action_btn.clicked.disconnect()
            except Exception:
                pass
            self._action_btn.clicked.connect(self._start_sync)

    def _start_sync(self) -> None:
        pid = self._profile_combo.currentData() or self._profile_id
        tasks, _, total_bytes = build_install_plan(
            profile_id=pid,
            models_dir=self._models_dir,
            install_dir=self._install_dir,
        )
        if not tasks:
            self.accept()
            return

        hw = detect_hardware_profile(install_dir=self._install_dir, models_dir=self._models_dir)
        needed_mb = int(total_bytes / (1024 * 1024)) + 200
        if hw["models_free_mb"] < needed_mb:
            QMessageBox.warning(
                self,
                "Insufficient Disk Space",
                f"At least {needed_mb} MB free space is required in:\n{self._models_dir}\n\n"
                f"Currently available: {hw['models_free_mb']} MB. Please choose another drive or switch to Lightweight profile.",
            )
            return

        self._pause_event.clear()
        self._cancel_event.clear()
        self._action_btn.setEnabled(False)
        self._profile_combo.setEnabled(False)
        self._browse_btn.setEnabled(False)
        self._pause_btn.setEnabled(True)
        self._pause_btn.setText("⏸ Pause")
        self._retry_btn.setVisible(False)
        self._skip_btn.setText("Cancel")

        self._worker = _SyncWorker(
            tasks=tasks,
            models_dir=self._models_dir,
            install_dir=self._install_dir,
            profile_id=pid,
            pause_event=self._pause_event,
            cancel_event=self._cancel_event,
        )
        self._worker.progress.connect(self._on_progress)
        self._worker.finished_sync.connect(self._on_finished)
        self._worker.start()

    def _toggle_pause(self) -> None:
        if self._pause_event.is_set():
            self._pause_event.clear()
            self._pause_btn.setText("⏸ Pause")
            self._item_lbl.setText("Resuming download…")
        else:
            self._pause_event.set()
            self._pause_btn.setText("▶ Resume")
            self._item_lbl.setText("Paused — partial download preserved safely.")

    def _on_progress(self, info: dict[str, Any]) -> None:
        idx = info.get("index", 1)
        cnt = max(1, info.get("count", 1))
        label = info.get("label", "")
        done = info.get("item_done", 0)
        tot = max(1, info.get("item_total", 1))
        ov_done = info.get("overall_done", 0)
        ov_tot = max(1, info.get("overall_total", 1))
        spd = info.get("speed_bps", 0.0)
        eta = info.get("eta_sec", 0.0)

        pct_item = min(100, int((done / tot) * 100))
        pct_ov = min(100, int((ov_done / ov_tot) * 100))
        spd_txt = f"  |  {_fmt_bytes(spd)}/s" if spd > 1024 else ""
        eta_txt = f"  |  ETA {int(eta)}s" if eta > 1 else ""

        self._item_lbl.setText(f"[{idx}/{cnt}] {label} ({_fmt_bytes(done)} / {_fmt_bytes(tot)}{spd_txt}{eta_txt})")
        self._item_bar.setValue(pct_item)
        self._overall_lbl.setText(f"Overall progress: {pct_ov}% ({_fmt_bytes(ov_done)} / {_fmt_bytes(ov_tot)})")
        self._overall_bar.setValue(pct_ov)

    def _on_finished(self, ok: bool, errs: list) -> None:
        self._pause_btn.setEnabled(False)
        self._profile_combo.setEnabled(True)
        self._browse_btn.setEnabled(True)
        self._action_btn.setEnabled(True)
        self._skip_btn.setText("Close")
        self._refresh_state()

        if ok:
            self._item_lbl.setText("✓ All selected components verified and ready!")
            self._overall_bar.setValue(100)
            self._item_bar.setValue(100)
            if self._mode == "setup_sync":
                self.accept()
            else:
                QMessageBox.information(self, "Verification Complete", "All selected components are installed and SHA-256 verified.")
        else:
            self._retry_btn.setVisible(True)
            self._item_bar.setValue(0)
            if self._mode == "setup_sync":
                self._skip_btn.setText("Skip / Finish Later")
            msg = "\n".join(errs[:5])
            self._item_lbl.setText("⚠ Some downloads were interrupted or failed verification.")
            if not self._cancel_event.is_set():
                QMessageBox.warning(
                    self,
                    "Download / Repair Incomplete",
                    f"Some items could not be completed:\n\n{msg}\n\n"
                    "Previously verified downloads and partial files are preserved. Click Retry to resume.",
                )

    def _on_close_or_cancel(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._cancel_event.set()
            self._worker.wait(2500)
            self.reject()
            return
        self.reject()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if self._worker is not None and self._worker.isRunning():
            self._cancel_event.set()
            self._worker.wait(2500)
        super().closeEvent(event)

