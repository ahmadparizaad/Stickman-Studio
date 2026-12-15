"""GitHub Releases software update check & verified installer handoff dialog."""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from utils.updater import (
    UpdateInfo,
    check_latest_release,
    download_and_verify_update,
    launch_update_installer,
)
from utils.version import APP_NAME, APP_RELEASES_PAGE_URL, APP_VERSION


class _CheckThread(QThread):
    done = Signal(object)

    def run(self) -> None:
        self.done.emit(check_latest_release())


class _DownloadUpdateThread(QThread):
    progress = Signal(int, int, float, float)
    done = Signal(object, str)

    def __init__(self, info: UpdateInfo, pause_ev: threading.Event, cancel_ev: threading.Event) -> None:
        super().__init__()
        self._info = info
        self._pause = pause_ev
        self._cancel = cancel_ev

    def run(self) -> None:
        path, msg = download_and_verify_update(
            self._info,
            progress_cb=lambda d, t, s, e: self.progress.emit(d, t, s, e),
            pause_event=self._pause,
            cancel_event=self._cancel,
        )
        self.done.emit(path, msg)


class UpdateDialog(QDialog):
    """Checks GitHub Releases, displays release notes, and verifies downloaded updates."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._info: Optional[UpdateInfo] = None
        self._pause_ev = threading.Event()
        self._cancel_ev = threading.Event()
        self._check_thread: Optional[_CheckThread] = None
        self._dl_thread: Optional[_DownloadUpdateThread] = None

        self.setWindowTitle(f"{APP_NAME} — Software Updates")
        self.setMinimumSize(600, 440)
        self.setStyleSheet(
            "QDialog { background: #0A0E17; color: #F1F5F9; font-family: 'Segoe UI'; }"
            "QPlainTextEdit { background: #070B14; color: #CBD5E1; border: 1px solid #1E2B45; border-radius: 6px; padding: 8px; }"
            "QPushButton { background: #141D2C; color: #F1F5F9; border: 1px solid #24334C; border-radius: 6px; padding: 7px 14px; }"
            "QPushButton:hover { border-color: #38BDF8; }"
            "QPushButton#primary { background: #7C3AED; border: none; font-weight: bold; }"
            "QProgressBar { background: #0D1424; border: 1px solid #1E2B45; border-radius: 5px; height: 14px; }"
            "QProgressBar::chunk { background: #7C3AED; border-radius: 4px; }"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        self._title_lbl = QLabel(f"Installed version: v{APP_VERSION} — Checking GitHub Releases…")
        self._title_lbl.setStyleSheet("font-size: 14px; font-weight: bold; color: #F8FAFC;")
        layout.addWidget(self._title_lbl)

        self._sub_lbl = QLabel("Settings, projects, and downloaded AI models are preserved during updates.")
        self._sub_lbl.setStyleSheet("color: #94A3B8; font-size: 11px;")
        layout.addWidget(self._sub_lbl)

        self._notes = QPlainTextEdit()
        self._notes.setReadOnly(True)
        layout.addWidget(self._notes, stretch=1)

        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.hide()
        layout.addWidget(self._bar)

        row = QHBoxLayout()
        self._open_web_btn = QPushButton("🌐 Open GitHub Releases")
        self._open_web_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(APP_RELEASES_PAGE_URL)))
        row.addWidget(self._open_web_btn)

        self._recheck_btn = QPushButton("↻ Check Again")
        self._recheck_btn.clicked.connect(self._start_check)
        row.addWidget(self._recheck_btn)

        row.addStretch()

        self._install_btn = QPushButton("⬇ Download & Install Update")
        self._install_btn.setObjectName("primary")
        self._install_btn.setEnabled(False)
        self._install_btn.clicked.connect(self._start_download)
        row.addWidget(self._install_btn)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.reject)
        row.addWidget(close_btn)
        layout.addLayout(row)

        self._start_check()

    def _start_check(self) -> None:
        self._recheck_btn.setEnabled(False)
        self._install_btn.setEnabled(False)
        self._title_lbl.setText(f"Installed version: v{APP_VERSION} — Checking GitHub Releases…")
        self._check_thread = _CheckThread()
        self._check_thread.done.connect(self._on_checked)
        self._check_thread.start()

    def _on_checked(self, info: UpdateInfo) -> None:
        self._info = info
        self._recheck_btn.setEnabled(True)
        if info.error:
            self._title_lbl.setText(f"Could not reach GitHub Releases (v{APP_VERSION} installed)")
            self._notes.setPlainText(f"Network check failed:\n{info.error}\n\nYou can still visit:\n{info.release_url}")
            return

        if info.update_available:
            self._title_lbl.setText(f"Update available: v{info.latest_version} (Installed: v{info.current_version})")
            self._notes.setPlainText(f"{info.title}\n\n{info.release_notes}")
            self._install_btn.setEnabled(bool(info.installer_url))
            if not info.installer_url:
                self._sub_lbl.setText("Release found, but no Windows setup asset attached. Open GitHub Releases page.")
        else:
            self._title_lbl.setText(f"You are up to date (v{info.current_version})")
            self._notes.setPlainText(info.release_notes or "No newer releases found.")

    def _start_download(self) -> None:
        if not self._info or not self._info.installer_url:
            return
        self._install_btn.setEnabled(False)
        self._recheck_btn.setEnabled(False)
        self._cancel_ev.clear()
        self._bar.setValue(0)
        self._bar.show()
        self._sub_lbl.setText(f"Downloading {self._info.installer_name} with SHA-256 verification…")

        self._dl_thread = _DownloadUpdateThread(self._info, self._pause_ev, self._cancel_ev)
        self._dl_thread.progress.connect(self._on_dl_prog)
        self._dl_thread.done.connect(self._on_dl_done)
        self._dl_thread.start()

    def _on_dl_prog(self, done: int, total: int, speed: float, _eta: float) -> None:
        if total > 0:
            self._bar.setValue(min(100, int(done * 100 / total)))
            mb_d = done / (1024 * 1024)
            mb_t = total / (1024 * 1024)
            spd_mb = speed / (1024 * 1024)
            self._sub_lbl.setText(f"Downloading update: {mb_d:.1f} / {mb_t:.1f} MB ({spd_mb:.1f} MB/s)")

    def _on_dl_done(self, path: Optional[Path], msg: str) -> None:
        self._recheck_btn.setEnabled(True)
        if not path:
            self._bar.hide()
            self._install_btn.setEnabled(True)
            QMessageBox.warning(self, "Update Verification Failed", f"Could not download/verify update:\n\n{msg}")
            return

        reply = QMessageBox.question(
            self,
            "Ready to Install Update",
            f"Verified SHA-256 checksum for {path.name}.\n\n"
            "Close Stickman Studio now and launch the installer?\n"
            "(Your settings, projects, and downloaded AI models will be preserved.)",
        )
        if reply == QMessageBox.Yes:
            if launch_update_installer(path):
                app = QApplication.instance()
                if app is not None:
                    app.quit()
                self.accept()
            else:
                QMessageBox.warning(self, "Launch Failed", f"Please run the verified installer manually:\n{path}")

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self._cancel_ev.set()
        for th in (self._check_thread, self._dl_thread):
            if th is not None and th.isRunning():
                th.wait(2000)
        super().closeEvent(event)

