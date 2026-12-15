"""Non-blocking sequential Batch Queue Panel & headless CLI runner for Stickman Studio."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from utils.security_utils import atomic_write_json


def load_batch_queue(queue_path: str | Path) -> list[dict[str, Any]]:
    """Load queued render jobs from JSON safely."""
    p = Path(queue_path)
    if not p.exists():
        return []
    try:
        with open(p, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_batch_queue(queue_path: str | Path, jobs: list[dict[str, Any]]) -> None:
    """Persist queued render jobs atomically."""
    atomic_write_json(queue_path, jobs)


def run_batch_queue(
    jobs: list[dict[str, Any]],
    pipeline_factory: Callable[[bool], Any],
    log_cb: Optional[Callable[[str], None]] = None,
    status_cb: Optional[Callable[[int, str, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> list[dict[str, Any]]:
    """Execute each queued video job sequentially without cloud dependencies."""
    results: list[dict[str, Any]] = []
    for idx, job in enumerate(jobs):
        if cancel_check and cancel_check():
            break
        if job.get("status") == "done" and job.get("output_path") and Path(job["output_path"]).exists():
            results.append(job)
            continue

        is_cis = bool(job.get("cis_mode", False))
        params = dict(job.get("params") or job)
        topic = str(params.get("topic", f"Job {idx + 1}"))
        if status_cb:
            status_cb(idx, "running", "")
        if log_cb:
            log_cb(f"[Batch {idx + 1}/{len(jobs)}] Rendering '{topic}' ({'Mode 2 CIS' if is_cis else 'Mode 1'})…")

        runner = pipeline_factory(is_cis)
        out_path: Optional[str] = None
        try:
            out_path = runner.generate_video(
                params=params,
                log_callback=log_cb,
            )
        except Exception as exc:
            if log_cb:
                log_cb(f"[Batch {idx + 1}] Error: {exc}")

        ok = bool(out_path and Path(out_path).exists())
        job["status"] = "done" if ok else "failed"
        job["output_path"] = out_path or ""
        job["completed_at"] = int(time.time())
        if status_cb:
            status_cb(idx, job["status"], job["output_path"])
        results.append(job)
    return results


class _BatchWorker(QThread):
    job_status = Signal(int, str, str)
    log_msg = Signal(str)
    all_done = Signal()

    def __init__(self, jobs: list[dict[str, Any]], pipeline_factory: Callable[[bool], Any]) -> None:
        super().__init__()
        self._jobs = jobs
        self._factory = pipeline_factory
        self._cancel = False

    def request_cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        run_batch_queue(
            self._jobs,
            self._factory,
            log_cb=self.log_msg.emit,
            status_cb=self.job_status.emit,
            cancel_check=lambda: self._cancel,
        )
        self.all_done.emit()


class BatchQueuePanel(QWidget):
    """GUI Batch Render Queue tab enabling unattended multi-video generation."""

    queue_changed = Signal()

    def __init__(
        self,
        queue_path: str | Path,
        pipeline_factory: Callable[[bool], Any],
        collect_params_fn: Callable[[], tuple[bool, dict[str, Any]]],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._queue_path = Path(queue_path)
        self._pipeline_factory = pipeline_factory
        self._collect_params = collect_params_fn
        self._jobs: list[dict[str, Any]] = load_batch_queue(self._queue_path)
        self._worker: Optional[_BatchWorker] = None
        self._setup_ui()
        self._refresh_list()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        hdr = QLabel("Queue multiple topics or scripts and render them sequentially offline (CLI: python main.py --batch queue.json).")
        hdr.setWordWrap(True)
        hdr.setStyleSheet("color: #94A3B8; font-size: 12px;")
        root.addWidget(hdr)

        top_btns = QHBoxLayout()
        self._add_btn = QPushButton("➕ Queue Current Project")
        self._add_btn.clicked.connect(self.add_current_project)
        top_btns.addWidget(self._add_btn)

        self._remove_btn = QPushButton("🗑 Remove Selected")
        self._remove_btn.clicked.connect(self._remove_selected)
        top_btns.addWidget(self._remove_btn)

        self._clear_done_btn = QPushButton("🧹 Clear Completed")
        self._clear_done_btn.clicked.connect(self._clear_done)
        top_btns.addWidget(self._clear_done_btn)
        top_btns.addStretch()

        self._start_btn = QPushButton("▶ Start Batch Queue")
        self._start_btn.setObjectName("primary")
        self._start_btn.clicked.connect(self._toggle_batch)
        top_btns.addWidget(self._start_btn)
        root.addLayout(top_btns)

        self._list = QListWidget()
        self._list.setStyleSheet(
            "QListWidget { background: #0D1424; border: 1px solid #1E2B45; border-radius: 10px; padding: 6px; color: #F1F5F9; }"
            "QListWidget::item { padding: 8px; border-bottom: 1px solid #162034; }"
            "QListWidget::item:selected { background: #1E1B4B; border-left: 3px solid #7C3AED; }"
        )
        root.addWidget(self._list, stretch=1)

        self._status_lbl = QLabel("Queue idle.")
        self._status_lbl.setStyleSheet("color: #38BDF8; font-size: 11px;")
        root.addWidget(self._status_lbl)

    def add_current_project(self) -> None:
        is_cis, params = self._collect_params()
        topic = str(params.get("topic") or "").strip()
        script = str(params.get("script") or "").strip()
        if not topic and not script:
            self._status_lbl.setText("Enter a Topic or Script before queueing.")
            return
        self._jobs.append({
            "cis_mode": bool(is_cis),
            "status": "pending",
            "output_path": "",
            "params": params,
        })
        save_batch_queue(self._queue_path, self._jobs)
        self._refresh_list()
        self.queue_changed.emit()

    def _remove_selected(self) -> None:
        row = self._list.currentRow()
        if 0 <= row < len(self._jobs) and self._jobs[row].get("status") != "running":
            self._jobs.pop(row)
            save_batch_queue(self._queue_path, self._jobs)
            self._refresh_list()

    def _clear_done(self) -> None:
        self._jobs = [j for j in self._jobs if j.get("status") != "done"]
        save_batch_queue(self._queue_path, self._jobs)
        self._refresh_list()

    def _refresh_list(self) -> None:
        self._list.clear()
        icons = {"pending": "⏳", "running": "🔄", "done": "✅", "failed": "❌"}
        for idx, job in enumerate(self._jobs):
            p = job.get("params") or {}
            st = job.get("status", "pending")
            mode = "CIS" if job.get("cis_mode") else "Stickman"
            txt = f"{icons.get(st, '•')} [{idx + 1}] {p.get('topic', 'Untitled')[:36]}  •  {p.get('duration', 30)}s {p.get('format', '9:16')} ({mode})"
            if job.get("output_path"):
                txt += f"  →  {Path(job['output_path']).name}"
            self._list.addItem(QListWidgetItem(txt))

    def _toggle_batch(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.request_cancel()
            self._status_lbl.setText("Stopping after active job cancels…")
            return
        pending = [j for j in self._jobs if j.get("status") != "done"]
        if not pending:
            self._status_lbl.setText("No pending jobs in queue.")
            return
        self._start_btn.setText("⏹ Stop Batch")
        self._worker = _BatchWorker(self._jobs, self._pipeline_factory)
        self._worker.job_status.connect(self._on_job_status)
        self._worker.log_msg.connect(self._status_lbl.setText)
        self._worker.all_done.connect(self._on_all_done)
        self._worker.start()

    def _on_job_status(self, idx: int, status: str, out_path: str) -> None:
        if 0 <= idx < len(self._jobs):
            self._jobs[idx]["status"] = status
            if out_path:
                self._jobs[idx]["output_path"] = out_path
        save_batch_queue(self._queue_path, self._jobs)
        self._refresh_list()

    def _on_all_done(self) -> None:
        self._start_btn.setText("▶ Start Batch Queue")
        save_batch_queue(self._queue_path, self._jobs)
        done_cnt = sum(1 for j in self._jobs if j.get("status") == "done")
        self._status_lbl.setText(f"Batch run finished — {done_cnt}/{len(self._jobs)} completed.")

    def stop_worker(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.request_cancel()
            self._worker.wait(2000)

