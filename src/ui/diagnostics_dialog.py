"""System diagnostics, hardware probe, path inspector, and log viewer dialog."""
from __future__ import annotations

import platform
import subprocess
import sys
from pathlib import Path
from typing import Optional

from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from utils.app_paths import (
    find_ffmpeg_binary,
    find_ffprobe_binary,
    get_app_data_dir,
    get_default_output_dir,
    get_install_dir,
    get_models_base_dir,
    is_frozen,
)
from utils.prereq_manager import detect_hardware_profile, inspect_all_components
from utils.version import APP_NAME, APP_VERSION


def build_diagnostic_report() -> str:
    """Gather comprehensive diagnostic text report without mutating system state."""
    hw = detect_hardware_profile()
    comp = inspect_all_components()
    app_data = get_app_data_dir()
    log_path = app_data / "logs" / "stickman_studio.log"

    lines = [
        f"=== {APP_NAME} v{APP_VERSION} Diagnostic Report ===",
        f"Mode: {'Frozen Windows App' if is_frozen() else 'Python Source'}",
        f"Executable: {sys.executable}",
        f"Install Dir: {get_install_dir()}",
        f"AppData Dir: {app_data}",
        f"Models Dir: {get_models_base_dir()}",
        f"Default Output Dir: {get_default_output_dir()}",
        f"FFmpeg: {find_ffmpeg_binary()}",
        f"FFprobe: {find_ffprobe_binary()}",
        "",
        "--- Hardware & Acceleration ---",
        f"OS: {hw['os_version']} ({hw['architecture']})",
        f"Python: {sys.version.split()[0]} ({platform.architecture()[0]})",
        f"CPU: {hw['cpu_name']} ({hw['cpu_threads']} threads)",
        f"RAM: {hw['available_ram_mb']} MB free / {hw['total_ram_mb']} MB total",
        f"GPU: {hw['gpu_name']} (VRAM: {hw['total_vram_mb']} MB, NVENC Ready: {hw['nvenc_ready']})",
        f"ONNX Providers: {', '.join(hw['onnx_providers'])}",
        f"DirectML Hardware: {hw['directml_capable']} | Vulkan DLL: {hw['vulkan_capable']}",
        f"Recommended Profile: {hw['recommended_profile']}",
        "",
        "--- Prerequisites & Models ---",
    ]
    for cid, info in comp.items():
        lines.append(f"  * {info['name']} [{cid}]: {info['status'].upper()} — {info['detail']}")

    if log_path.is_file():
        try:
            tail = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-25:]
            lines.append("")
            lines.append("--- Recent Log Tail ---")
            lines.extend(tail)
        except OSError:
            pass
    return "\n".join(lines)


class DiagnosticsDialog(QDialog):
    """Displays full diagnostic report with copy, log folder, and repair actions."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"{APP_NAME} — System Diagnostics")
        self.setMinimumSize(700, 540)
        self.setStyleSheet(
            "QDialog { background: #0A0E17; color: #F1F5F9; font-family: 'Segoe UI'; }"
            "QPlainTextEdit { background: #070B14; color: #CBD5E1; border: 1px solid #1E2B45; border-radius: 6px; font-family: Consolas; font-size: 11px; }"
            "QPushButton { background: #141D2C; color: #F1F5F9; border: 1px solid #24334C; border-radius: 6px; padding: 7px 14px; }"
            "QPushButton:hover { border-color: #38BDF8; }"
            "QPushButton#primary { background: #7C3AED; border: none; font-weight: bold; }"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        lbl = QLabel(f"🩺  {APP_NAME} v{APP_VERSION} — Diagnostic & Environment Report")
        lbl.setStyleSheet("font-size: 15px; font-weight: bold; color: #F8FAFC;")
        layout.addWidget(lbl)

        self._report = QPlainTextEdit()
        self._report.setReadOnly(True)
        self._report.setPlainText(build_diagnostic_report())
        layout.addWidget(self._report, stretch=1)

        row = QHBoxLayout()
        copy_btn = QPushButton("📋 Copy Report")
        copy_btn.clicked.connect(self._copy_report)
        row.addWidget(copy_btn)

        logs_btn = QPushButton("📁 Open Logs Folder")
        logs_btn.clicked.connect(self._open_logs)
        row.addWidget(logs_btn)

        repair_btn = QPushButton("🛠 Repair Dependencies")
        repair_btn.setObjectName("primary")
        repair_btn.clicked.connect(self._open_repair)
        row.addWidget(repair_btn)

        row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        row.addWidget(close_btn)
        layout.addLayout(row)

    def _copy_report(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self._report.toPlainText())
            QMessageBox.information(self, "Copied", "Diagnostic report copied to clipboard.")

    def _open_logs(self) -> None:
        log_dir = get_app_data_dir() / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(["explorer", str(log_dir)])

    def _open_repair(self) -> None:
        from ui.setup_repair_dialog import SetupRepairDialog
        dlg = SetupRepairDialog(mode="repair", parent=self)
        dlg.exec()
        self._report.setPlainText(build_diagnostic_report())

