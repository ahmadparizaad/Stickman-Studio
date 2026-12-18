# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller --onedir specification for Stickman Studio."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
SRC = ROOT / "src"

datas = [
    (str(ROOT / "assets" / "fonts"), "assets/fonts"),
    (str(ROOT / "assets" / "icons" / "stickman_studio.ico"), "assets/icons"),
    (str(ROOT / "manifests"), "manifests"),
    (str(ROOT / "LICENSE"), "licenses"),
    (str(ROOT / "THIRD_PARTY_NOTICES.md"), "licenses"),
    (str(ROOT / "assets" / "fonts" / "OFL-Caveat.txt"), "licenses"),
    (str(ROOT / "assets" / "fonts" / "OFL-NotoSans.txt"), "licenses"),
]
# Bundle offline embedded GGUF models when present in the build workspace
if (ROOT / "models" / "llm").is_dir():
    datas.append((str(ROOT / "models" / "llm"), "models/llm"))

binaries = []
hiddenimports = []

# Collect all application packages from src/
for app_pkg in ("animation", "audio", "captions", "engine", "styles", "tts", "ui", "utils", "video"):
    hiddenimports.extend(collect_submodules(app_pkg, filter=lambda name: True))

# Collect runtime neural/TTS/audio dependencies & native binaries
for pkg in (
    "kokoro_onnx",
    "espeakng_loader",
    "phonemizer",
    "piper",
    "llama_cpp",
    "defusedxml",
    "jsonschema",
    "pydantic",
    "onnxruntime",
    "tokenizers",
    "soundfile",
    "_soundfile_data",
    "segments",
    "csvw",
    "language_tags",
    "dlinfo",
    "charset_normalizer",
):
    try:
        datas.extend(collect_data_files(pkg))
    except Exception:
        pass
    try:
        binaries.extend(collect_dynamic_libs(pkg))
    except Exception:
        pass
    try:
        hiddenimports.extend(collect_submodules(pkg))
    except Exception:
        pass

hiddenimports.extend([
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "PySide6.QtNetwork",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
])

excludes = [
    # Heavy optional/unrelated packages on dev hosts
    "torch",
    "torchvision",
    "torchaudio",
    "diffusers",
    "transformers",
    "accelerate",
    "faster_whisper",
    "ctranslate2",
    "weasyprint",
    "fitz",
    "pymupdf",
    "pdfplumber",
    "pdfminer",
    "pypdfium2",
    "reportlab",
    "fpdf",
    "matplotlib",
    "scipy",
    "pandas",
    "tkinter",
    "unittest",
    "pytest",
    "pip",
    "setuptools",
    "wheel",
    # Unused PySide6 modules (saves >350 MB)
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuick3D",
    "PySide6.QtQml",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DAnimation",
    "PySide6.QtCharts",
    "PySide6.QtGraphs",
    "PySide6.QtGraphsWidgets",
    "PySide6.QtDesigner",
    "PySide6.QtTest",
    "PySide6.QtSql",
    "PySide6.QtHelp",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtBluetooth",
    "PySide6.QtPositioning",
    "PySide6.QtLocation",
    "PySide6.QtNfc",
    "PySide6.QtWebChannel",
    "PySide6.QtWebSockets",
    "PySide6.QtSpatialAudio",
    "PySide6.QtScxml",
    "PySide6.QtStateMachine",
    "PySide6.QtRemoteObjects",
    "PySide6.QtTextToSpeech",
    "PySide6.QtDataVisualization",
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
]

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT), str(SRC)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

# Strip unused giant Qt6 DLLs if pulled indirectly by PyInstaller Qt hooks
_EXCLUDED_DLL_PREFIXES = (
    "qt6webengine",
    "qt6pdf",
    "qt6quick",
    "qt6qml",
    "qt63d",
    "qt6charts",
    "qt6graphs",
    "qt6designer",
    "qt6sql",
    "qt6test",
    "qt6spatialaudio",
    "qt6texttospeech",
    "qt6virtualkeyboard",
    "qt6shadertools",
    "qt6remoteobjects",
    "qt6scxml",
    "qt6sensors",
    "qt6bluetooth",
    "qt6positioning",
    "qt6location",
    "qt6webchannel",
    "qt6websockets",
    "opengl32sw",
)

a.binaries = [
    b for b in a.binaries
    if not Path(b[0]).name.lower().startswith(_EXCLUDED_DLL_PREFIXES)
]
a.datas = [
    d for d in a.datas
    if not any(seg in d[0].lower() for seg in ("qtwebengine", "qml/", "translations/qtwebengine"))
]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="StickmanStudio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "assets" / "icons" / "stickman_studio.ico"),
    version=str(ROOT / "packaging" / "version_info.txt"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="StickmanStudio",
)

