"""Creator Brand Kit Dialog — custom watermark handle, palette presets & persistence."""
from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

_BRAND_PRESETS: dict[str, tuple[str, str]] = {
    "Default": ("#7C3AED", "#F59E0B"),
    "Sunset Creator": ("#E11D48", "#F97316"),
    "Midnight Cyan": ("#0284C7", "#22D3EE"),
    "Emerald Finance": ("#059669", "#FACC15"),
}


class BrandKitDialog(QDialog):
    """Lets creators configure persistent watermark handle and brand palette."""

    def __init__(self, initial: dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._primary = str(initial.get("brand_primary_color", "#7C3AED"))
        self._accent = str(initial.get("brand_accent_color", "#F59E0B"))
        self.setWindowTitle("Creator Brand Kit — Stickman Studio")
        self.setMinimumWidth(440)
        self.setStyleSheet(
            "QDialog { background: #0A0E17; color: #F1F5F9; }"
            "QLabel { color: #E2E8F0; }"
            "QLineEdit, QComboBox { background: #111827; border: 1px solid #1E2B45; border-radius: 6px; color: #F8FAFC; padding: 6px; }"
            "QPushButton { background: #1E293B; color: #F8FAFC; border: 1px solid #334155; border-radius: 6px; padding: 6px 12px; }"
        )
        self._setup_ui(initial)

    def _setup_ui(self, initial: dict[str, Any]) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(12)

        form = QFormLayout()
        self._preset_combo = QComboBox()
        for name in _BRAND_PRESETS:
            self._preset_combo.addItem(name)
        saved_preset = str(initial.get("brand_kit_preset", "Default"))
        if saved_preset in _BRAND_PRESETS:
            self._preset_combo.setCurrentText(saved_preset)
        self._preset_combo.currentTextChanged.connect(self._apply_preset)
        form.addRow("Preset Theme:", self._preset_combo)

        self._handle_edit = QLineEdit(str(initial.get("brand_handle", "")))
        self._handle_edit.setPlaceholderText("e.g. @StickmanStudio")
        form.addRow("Creator Handle:", self._handle_edit)

        self._wm_chk = QCheckBox("Overlay subtle corner watermark badge on exported videos")
        self._wm_chk.setChecked(bool(initial.get("brand_watermark_enabled", False)))
        form.addRow("Watermark:", self._wm_chk)

        op_row = QHBoxLayout()
        self._op_slider = QSlider(Qt.Horizontal)
        self._op_slider.setRange(25, 95)
        self._op_slider.setValue(int(round(float(initial.get("brand_watermark_opacity", 0.65)) * 100)))
        self._op_lbl = QLabel(f"{self._op_slider.value()}%")
        self._op_slider.valueChanged.connect(lambda v: self._op_lbl.setText(f"{v}%"))
        op_row.addWidget(self._op_slider, stretch=1)
        op_row.addWidget(self._op_lbl)
        form.addRow("Opacity:", op_row)

        col_row = QHBoxLayout()
        self._pri_btn = QPushButton(f"Primary {self._primary}")
        self._pri_btn.clicked.connect(lambda: self._pick_color("primary"))
        self._acc_btn = QPushButton(f"Accent {self._accent}")
        self._acc_btn.clicked.connect(lambda: self._pick_color("accent"))
        col_row.addWidget(self._pri_btn)
        col_row.addWidget(self._acc_btn)
        form.addRow("Brand Colors:", col_row)

        root.addLayout(form)
        self._refresh_color_btns()

        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Save).setStyleSheet("background: #7C3AED; color: white; font-weight: bold; border: none; padding: 7px 16px;")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        root.addWidget(btns)

    def _apply_preset(self, name: str) -> None:
        if name in _BRAND_PRESETS:
            self._primary, self._accent = _BRAND_PRESETS[name]
            self._refresh_color_btns()

    def _pick_color(self, which: str) -> None:
        curr = self._primary if which == "primary" else self._accent
        picked = QColorDialog.getColor(parent=self, title="Choose Brand Color")
        if picked.isValid():
            if which == "primary":
                self._primary = picked.name()
            else:
                self._accent = picked.name()
            self._refresh_color_btns()

    def _refresh_color_btns(self) -> None:
        self._pri_btn.setStyleSheet(f"background: {self._primary}; color: white; font-weight: bold;")
        self._pri_btn.setText(f"Primary {self._primary}")
        self._acc_btn.setStyleSheet(f"background: {self._accent}; color: #0F172A; font-weight: bold;")
        self._acc_btn.setText(f"Accent {self._accent}")

    def get_brand_kit(self) -> dict[str, Any]:
        return {
            "brand_kit_preset": self._preset_combo.currentText(),
            "brand_handle": self._handle_edit.text().strip(),
            "brand_watermark_enabled": self._wm_chk.isChecked(),
            "brand_watermark_opacity": round(self._op_slider.value() / 100.0, 2),
            "brand_primary_color": self._primary,
            "brand_accent_color": self._accent,
        }

