"""
Stickman Studio - Main Entry Point
==================================
A fully local, offline video generation application.
No cloud services, no paid APIs. Everything runs on your hardware.
Created by Atharv Hatwar. Released under the MIT License.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import logging
import sys
from pathlib import Path
from typing import Optional

# Ensure src/ is importable in source checkout runs
_ENTRY_DIR = Path(__file__).resolve().parent
_SRC_DIR = _ENTRY_DIR / "src"
if _SRC_DIR.is_dir() and str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from utils.app_paths import (
    find_ffmpeg_binary,
    get_app_data_dir,
    get_icon_path,
    get_install_dir,
    get_llm_dir,
    get_models_base_dir,
    is_frozen,
    save_storage_paths,
)
from utils.version import APP_NAME, APP_PUBLISHER, APP_VERSION

# Configure root logging (stdout may be None under GUI frozen exe, or cp1252 when redirected)
_handlers: list[logging.Handler] = []
if sys.stdout is not None:
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    _handlers.append(logging.StreamHandler(sys.stdout))
else:
    _handlers.append(logging.NullHandler())

if sys.stderr is not None:
    try:
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=_handlers,
)
logger = logging.getLogger("StickmanStudio")

_SINGLE_INSTANCE_KEY = "StickmanStudioSingleInstanceV27"


def check_python_version() -> None:
    if sys.version_info < (3, 11):
        print("ERROR: Python 3.11 or newer is required.")
        print(f"You have Python {sys.version_info.major}.{sys.version_info.minor}")
        sys.exit(1)


def check_dependencies() -> bool:
    """Verify core Python runtime packages are available."""
    missing: list[str] = []
    for mod_name, pkg_hint in (
        ("PySide6", "PySide6"),
        ("PIL", "Pillow"),
        ("requests", "requests"),
    ):
        if importlib.util.find_spec(mod_name) is None:
            missing.append(pkg_hint)

    if importlib.util.find_spec("numpy") is None:
        logger.warning("numpy not installed - music synthesis will use slower fallback")

    # Lazy check avoids importing ~200MB of PyTorch/Diffusers at GUI startup.
    if importlib.util.find_spec("torch") is not None and importlib.util.find_spec("diffusers") is not None:
        logger.info("LCM DreamShaper AI Engine: Installed (lazy-loaded on demand)")

    if missing:
        msg = f"Missing required runtime components: {', '.join(missing)}"
        logger.error(msg)
        if sys.stderr is not None:
            print(msg, file=sys.stderr)
        sys.exit(1)

    return True


def find_ffmpeg() -> str:
    """Find FFmpeg binary from installation folder, PATH, or system locations."""
    return find_ffmpeg_binary()


def setup_logging(log_dir: str) -> None:
    """Attach UTF-8 file logging inside user AppData."""
    log_path = Path(log_dir) / "stickman_studio.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    for h in logging.getLogger().handlers:
        if isinstance(h, logging.FileHandler) and Path(h.baseFilename) == log_path:
            return
    file_handler = logging.FileHandler(str(log_path), encoding="utf-8")
    file_handler.setFormatter(logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    ))
    logging.getLogger().addHandler(file_handler)


def _parse_cli_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--version", action="store_true")
    parser.add_argument("--smoke-check", action="store_true")
    parser.add_argument("--diagnostic", action="store_true")
    parser.add_argument("--diagnostic-json", action="store_true")
    parser.add_argument("--repair", action="store_true")
    parser.add_argument("--setup-sync", action="store_true")
    parser.add_argument("--silent", action="store_true")
    parser.add_argument("--profile", default="recommended")
    parser.add_argument("--models-dir", default="")
    parser.add_argument("--install-dir", default="")
    parser.add_argument("--batch", default="")
    args, _ = parser.parse_known_args(argv)
    return args


def _run_silent_setup_sync(args: argparse.Namespace) -> int:
    """Run headless prerequisite sync for automated/silent Windows installer runs."""
    from utils.prereq_manager import build_install_plan, execute_install_plan

    inst_dir = Path(args.install_dir) if args.install_dir else get_install_dir()
    mod_dir = Path(args.models_dir) if args.models_dir else get_models_base_dir()
    save_storage_paths({"models_dir": str(mod_dir), "install_dir": str(inst_dir)})
    tasks, notes, total_bytes = build_install_plan(
        profile_id=args.profile,
        models_dir=mod_dir,
        install_dir=inst_dir,
    )
    for n in notes:
        logger.info("[Setup] %s", n)
    if not tasks:
        logger.info("[Setup] All components for profile '%s' verified.", args.profile)
        return 0
    logger.info("[Setup] Downloading %d item(s) (%.1f MB)...", len(tasks), total_bytes / (1024 * 1024))
    ok, errs = execute_install_plan(
        tasks=tasks,
        models_dir=mod_dir,
        install_dir=inst_dir,
        profile_id=args.profile,
    )
    if not ok:
        for e in errs:
            logger.error("[Setup Error] %s", e)
        return 1
    return 0


def _try_activate_existing_instance() -> bool:
    """Signal already running GUI window to come to front; return True if handled."""
    from PySide6.QtNetwork import QLocalSocket

    sock = QLocalSocket()
    sock.connectToServer(_SINGLE_INSTANCE_KEY)
    if sock.waitForConnected(250):
        sock.write(b"ACTIVATE")
        sock.waitForBytesWritten(250)
        sock.disconnectFromServer()
        return True
    return False


def _start_single_instance_server(window) -> Optional[object]:
    """Listen for secondary launches and raise the main window cleanly."""
    from PySide6.QtCore import Qt
    from PySide6.QtNetwork import QLocalServer

    server = QLocalServer(window)
    if not server.listen(_SINGLE_INSTANCE_KEY):
        QLocalServer.removeServer(_SINGLE_INSTANCE_KEY)
        if not server.listen(_SINGLE_INSTANCE_KEY):
            return None

    def _on_new_conn() -> None:
        conn = server.nextPendingConnection()
        if conn is not None:
            conn.waitForReadyRead(100)
            conn.close()
            conn.deleteLater()
        window.setWindowState((window.windowState() & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive)
        window.show()
        window.raise_()
        window.activateWindow()

    server.newConnection.connect(_on_new_conn)
    return server


def main() -> int:
    check_python_version()
    args = _parse_cli_args(sys.argv[1:])

    if args.version:
        print(f"{APP_NAME} {APP_VERSION}")
        return 0

    app_data_dir = get_app_data_dir()
    setup_logging(str(app_data_dir / "logs"))

    if args.diagnostic_json:
        from utils.prereq_manager import detect_hardware_profile, inspect_all_components
        payload = {
            "version": APP_VERSION,
            "frozen": is_frozen(),
            "install_dir": str(get_install_dir()),
            "app_data_dir": str(app_data_dir),
            "models_dir": str(get_models_base_dir()),
            "ffmpeg": find_ffmpeg(),
            "hardware": detect_hardware_profile(),
            "components": inspect_all_components(),
        }
        print(json.dumps(payload, indent=2))
        return 0

    if args.setup_sync and args.silent:
        return _run_silent_setup_sync(args)

    check_dependencies()

    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
    from PySide6.QtWidgets import QApplication, QMessageBox, QSplashScreen

    # Batch mode runs headless without GUI splash or single-instance lock
    if args.batch:
        from engine.cis_pipeline import CISPipeline
        from engine.llm_manager import LLMManager
        from tts.tts_manager import TTSManager
        from ui.batch_queue_panel import load_batch_queue, run_batch_queue, save_batch_queue
        from utils.config_manager import ConfigManager
        from video.pipeline import VideoPipeline

        config = ConfigManager()
        ff = find_ffmpeg()
        llm = LLMManager(models_dir=str(get_llm_dir()))
        llm.gpu_layers_pref = int(config.get("llm_gpu_layers", -1))
        llm.use_mmap = bool(config.get("llm_use_mmap", True))
        llm.default_temperature = float(config.get("llm_temperature", 0.7))
        tts = TTSManager(models_dir=config.get_voices_dir(), ffmpeg_path=ff)
        jobs = load_batch_queue(args.batch)
        if not jobs:
            print(f"Batch queue is empty or invalid: {args.batch}")
            return 1
        results = run_batch_queue(
            jobs=jobs,
            pipeline_factory=lambda is_cis: (
                CISPipeline(llm_manager=llm, tts_manager=tts, output_dir=config.get_output_dir(), temp_dir=config.get_temp_dir())
                if is_cis
                else VideoPipeline(llm_manager=llm, tts_manager=tts, ffmpeg_path=ff, output_dir=config.get_output_dir(), temp_dir=config.get_temp_dir())
            ),
            log_cb=print,
        )
        save_batch_queue(args.batch, results)
        failed = sum(1 for r in results if r.get("status") != "done")
        return 0 if failed == 0 else 1

    # Single-instance guard for interactive desktop launches
    is_interactive_gui = not (args.smoke_check or args.diagnostic or args.repair or args.setup_sync)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_PUBLISHER)
    app.setApplicationVersion(APP_VERSION)

    icon_path = get_icon_path()
    if icon_path is not None:
        app.setWindowIcon(QIcon(str(icon_path)))

    if args.diagnostic:
        from ui.diagnostics_dialog import DiagnosticsDialog
        dlg = DiagnosticsDialog()
        dlg.exec()
        return 0

    if args.repair or args.setup_sync:
        from ui.setup_repair_dialog import SetupRepairDialog
        inst_dir = Path(args.install_dir) if args.install_dir else get_install_dir()
        mod_dir = Path(args.models_dir) if args.models_dir else get_models_base_dir()
        if args.models_dir or args.install_dir:
            save_storage_paths({"models_dir": str(mod_dir), "install_dir": str(inst_dir)})
        dlg = SetupRepairDialog(
            mode="setup_sync" if args.setup_sync else "repair",
            profile_id=args.profile,
            models_dir=mod_dir,
            install_dir=inst_dir,
            auto_start=bool(args.setup_sync),
        )
        res = dlg.exec()
        return 0 if res == dlg.DialogCode.Accepted else (1 if args.setup_sync else 0)

    if is_interactive_gui and _try_activate_existing_instance():
        logger.info("Stickman Studio already running; activated existing window.")
        return 0

    # Splash screen
    splash_pix = QPixmap(500, 340)
    splash_pix.fill(QColor("#0F1117"))
    painter = QPainter(splash_pix)
    painter.setPen(QColor("#7C3AED"))
    painter.setFont(QFont("Segoe UI", 24, QFont.Weight.Bold))
    painter.drawText(0, 10, 500, 120, Qt.AlignmentFlag.AlignCenter, f"🎬 {APP_NAME}")
    painter.setPen(QColor("#06B6D4"))
    painter.setFont(QFont("Segoe UI", 12, QFont.Weight.DemiBold))
    painter.drawText(0, 110, 500, 40, Qt.AlignmentFlag.AlignCenter, f"v{APP_VERSION}  •  Created by {APP_PUBLISHER}")
    painter.setPen(QColor("#94A3B8"))
    painter.setFont(QFont("Segoe UI", 10))
    painter.drawText(0, 160, 500, 50, Qt.AlignmentFlag.AlignCenter, "Starting up...")
    painter.setPen(QColor("#64748B"))
    painter.setFont(QFont("Segoe UI", 9))
    painter.drawText(0, 250, 500, 50, Qt.AlignmentFlag.AlignCenter, "100% Local  •  No Cloud  •  No Paid APIs")
    painter.end()

    splash = QSplashScreen(splash_pix, Qt.WindowType.WindowStaysOnTopHint)
    splash.show()
    app.processEvents()

    try:
        from engine.llm_manager import LLMManager
        from tts.tts_manager import TTSManager
        from ui.main_window import MainWindow
        from utils.config_manager import ConfigManager
        from utils.prereq_manager import apply_hardware_defaults, inspect_all_components
        from video.pipeline import VideoPipeline

        splash.showMessage("Loading configuration...", Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignCenter, QColor("#4FC3F7"))
        app.processEvents()

        config = ConfigManager()
        logger.info("%s v%s starting up (frozen=%s)", APP_NAME, APP_VERSION, is_frozen())

        try:
            pruned = config.prune_temp_and_caches(max_age_days=7)
            if pruned.get("removed_files", 0) > 0:
                logger.info("Pruned %d stale temp/legacy preview files", pruned["removed_files"])
        except Exception:
            pass

        # First-launch hardware auto-tuning & missing prerequisite guard
        if not args.smoke_check and not config.get("first_launch_completed", False):
            splash.showMessage("Verifying hardware & components...", Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignCenter, QColor("#4FC3F7"))
            app.processEvents()
            apply_hardware_defaults(config)
            comp = inspect_all_components()
            ff_missing = comp["ffmpeg_win64"]["status"] == "missing"
            manifest_exists = (app_data_dir / "installed_manifest.json").is_file()
            if ff_missing or not manifest_exists:
                splash.hide()
                from ui.setup_repair_dialog import SetupRepairDialog
                first_dlg = SetupRepairDialog(mode="first_launch")
                first_dlg.exec()
                splash.show()
            config.set("first_launch_completed", True)

        Path(config.get_output_dir()).mkdir(parents=True, exist_ok=True)
        Path(config.get_temp_dir()).mkdir(parents=True, exist_ok=True)

        splash.showMessage("Initializing AI engine...", Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignCenter, QColor("#4FC3F7"))
        app.processEvents()

        llm_manager = LLMManager(models_dir=str(get_llm_dir()))
        llm_manager.gpu_layers_pref = int(config.get("llm_gpu_layers", -1))
        llm_manager.use_mmap = bool(config.get("llm_use_mmap", True))
        recommended = llm_manager.get_recommended_model() if config.get("llm_model") == "auto" else config.get("llm_model")
        llm_manager.default_model = recommended
        llm_manager.context_window = int(config.get("llm_context_window", 2048))
        llm_manager.default_temperature = float(config.get("llm_temperature", 0.7))

        splash.showMessage("Initializing TTS engine...", Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignCenter, QColor("#4FC3F7"))
        app.processEvents()

        ffmpeg_path = find_ffmpeg()
        tts_manager = TTSManager(models_dir=config.get_voices_dir(), ffmpeg_path=ffmpeg_path)
        logger.info("Using FFmpeg: %s", ffmpeg_path)

        splash.showMessage("Building pipeline...", Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignCenter, QColor("#4FC3F7"))
        app.processEvents()

        pipeline = VideoPipeline(
            llm_manager=llm_manager,
            tts_manager=tts_manager,
            ffmpeg_path=ffmpeg_path,
            output_dir=config.get_output_dir(),
            temp_dir=config.get_temp_dir(),
        )

        splash.showMessage("Launching interface...", Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignCenter, QColor("#4FC3F7"))
        app.processEvents()

        window = MainWindow(
            config_manager=config,
            llm_manager=llm_manager,
            tts_manager=tts_manager,
            pipeline=pipeline,
            allow_startup_prompts=not args.smoke_check,
        )
        if icon_path is not None:
            window.setWindowIcon(QIcon(str(icon_path)))

        instance_server = _start_single_instance_server(window) if is_interactive_gui else None

        wx = config.get("window_x", -1)
        wy = config.get("window_y", -1)
        ww = int(config.get("window_width", 1200) or 1200)
        wh = int(config.get("window_height", 850) or 850)
        screen = app.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            ww = min(ww, max(760, avail.width() - 24))
            wh = min(wh, max(620, avail.height() - 24))
            if wx >= 0 and wy >= 0:
                wx = max(avail.left(), min(wx, avail.right() - ww + 1))
                wy = max(avail.top(), min(wy, avail.bottom() - wh + 1))
        window.resize(ww, wh)
        if wx >= 0 and wy >= 0:
            window.move(wx, wy)

        window.show()
        splash.finish(window)
        logger.info("Application started successfully")

        if args.smoke_check:
            QTimer.singleShot(400, app.quit)

        exit_code = app.exec()
        if instance_server is not None:
            try:
                instance_server.close()
            except Exception:
                pass
        return exit_code

    except ImportError as e:
        splash.hide()
        QMessageBox.critical(
            None,
            f"{APP_NAME} — Component Error",
            f"Failed to load a required runtime component:\n\n{e}\n\n"
            f"Launch {APP_NAME} Repair or run with --repair to restore missing components.\n"
            f"Log file: {app_data_dir / 'logs' / 'stickman_studio.log'}",
        )
        logger.error("Import error: %s", e, exc_info=True)
        return 1

    except Exception as e:
        splash.hide()
        QMessageBox.critical(
            None,
            f"{APP_NAME} — Startup Error",
            f"An unexpected error occurred during startup:\n\n{e}\n\n"
            f"Check the log file for details:\n{app_data_dir / 'logs' / 'stickman_studio.log'}",
        )
        logger.error("Startup error: %s", e, exc_info=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
