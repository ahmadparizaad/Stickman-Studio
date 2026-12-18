# Created by Atharv Hatwar
"""
interactive_canvas.py - Direct Object & Character Manipulation Preview Canvas.
============================================================================
Provides interactive canvas selection, multi-select (Shift+Click), drag-to-move
with magnetic snap guides, corner resize handles, top rotation handle, grouping,
duplication, Z-order adjustments, and locking synced directly to Scene Data.
"""
from __future__ import annotations

import copy
import math
from typing import Any, Optional

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget


class InteractiveCanvasWidget(QWidget):
    """Interactive frame viewport with visual selection, move, resize & rotate handles."""

    entity_selected = Signal(list)  # list[str] of selected entity IDs
    entity_modified = Signal(str, dict)  # (entity_id, {x/start_x, y, scale, rotation, width, height})
    selection_double_clicked = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(250, 250)
        self._pixmap: Optional[QPixmap] = None
        self._placeholder_text = "Rendering preview…"
        self._scene: dict[str, Any] = {}
        self._selected_ids: list[str] = []
        self._snap_enabled: bool = True
        self._drag_mode: Optional[str] = None  # "move" | "resize" | "rotate"
        self._drag_entity_id: Optional[str] = None
        self._drag_start_pos: Optional[QPointF] = None
        self._drag_orig_props: dict[str, Any] = {}
        self._guide_x: Optional[float] = None
        self._guide_y: Optional[float] = None
        self.setMouseTracking(True)
        self.setToolTip("Click an actor or prop to select; drag to move, corner handle to resize, top knob to rotate.")

    def set_snap_enabled(self, enabled: bool) -> None:
        self._snap_enabled = bool(enabled)

    def set_scene_data(self, scene: Optional[dict[str, Any]]) -> None:
        self._scene = scene if isinstance(scene, dict) else {}
        valid_ids = {e["id"] for e in self._iter_entities()}
        self._selected_ids = [sid for sid in self._selected_ids if sid in valid_ids]
        self.update()

    def set_frame(self, qimg: QImage, scene: Optional[dict[str, Any]] = None) -> None:
        if scene is not None:
            self.set_scene_data(scene)
        self._pixmap = QPixmap.fromImage(qimg) if (qimg is not None and not qimg.isNull()) else None
        self.update()

    def setPixmap(self, pixmap: QPixmap) -> None:
        """Compatibility helper for QLabel-like callers."""
        self._pixmap = pixmap
        self.update()

    def setText(self, text: str) -> None:
        self._placeholder_text = str(text or "")
        self.update()

    def selected_entity_ids(self) -> list[str]:
        return list(self._selected_ids)

    def primary_selected_id(self) -> Optional[str]:
        return self._selected_ids[-1] if self._selected_ids else None

    def _stage_rect(self) -> QRectF:
        w, h = float(self.width()), float(self.height())
        if self._pixmap and not self._pixmap.isNull():
            pw, ph = float(self._pixmap.width()), float(self._pixmap.height())
            if pw > 0 and ph > 0:
                sc = min(w / pw, h / ph)
                rw, rh = pw * sc, ph * sc
                return QRectF((w - rw) / 2.0, (h - rh) / 2.0, rw, rh)
        side = min(w, h)
        return QRectF((w - side) / 2.0, (h - side) / 2.0, side, side)

    def _iter_entities(self) -> list[dict[str, Any]]:
        entities: list[dict[str, Any]] = []
        sr = self._stage_rect()
        for idx, ob in enumerate(self._scene.get("objects") or []):
            if not isinstance(ob, dict) or not ob.get("visible", True):
                continue
            oid = str(ob.get("id") or f"object_{idx + 1:03d}")
            ob["id"] = oid
            nx = float(ob.get("x", 0.5))
            ny = float(ob.get("y", 0.65))
            nw = max(0.06, float(ob.get("width", 0.14)) * float(ob.get("scale", 1.0) or 1.0))
            nh = max(0.06, float(ob.get("height", 0.16)) * float(ob.get("scale", 1.0) or 1.0))
            rc = QRectF(
                sr.left() + (nx - nw / 2.0) * sr.width(),
                sr.top() + (ny - nh / 2.0) * sr.height(),
                nw * sr.width(),
                nh * sr.height(),
            )
            entities.append({"id": oid, "kind": "object", "ref": ob, "rect": rc, "z": int(ob.get("layer_z", 10))})
        for idx, ch in enumerate(self._scene.get("characters") or []):
            if not isinstance(ch, dict):
                continue
            cid = str(ch.get("id") or f"character_{idx + 1:03d}")
            ch["id"] = cid
            nx = float(ch.get("start_x", 0.5))
            ny = float(ch.get("y", 0.60))
            sc = float(ch.get("scale", 1.0) or 1.0)
            nw = 0.13 * sc
            nh = 0.28 * sc
            rc = QRectF(
                sr.left() + (nx - nw / 2.0) * sr.width(),
                sr.top() + (ny - nh / 2.0) * sr.height(),
                nw * sr.width(),
                nh * sr.height(),
            )
            entities.append({"id": cid, "kind": "character", "ref": ch, "rect": rc, "z": int(ch.get("layer_z", 20 + idx))})
        entities.sort(key=lambda e: e["z"])
        return entities

    def _hit_handles(self, pos: QPointF) -> tuple[Optional[str], Optional[str]]:
        if not self._selected_ids:
            return None, None
        sel_id = self._selected_ids[-1]
        ent = next((e for e in self._iter_entities() if e["id"] == sel_id), None)
        if ent is None or ent["ref"].get("locked"):
            return None, None
        rc: QRectF = ent["rect"]
        rot_pt = QPointF(rc.center().x(), rc.top() - 16.0)
        if math.hypot(pos.x() - rot_pt.x(), pos.y() - rot_pt.y()) <= 9.0:
            return sel_id, "rotate"
        for corner in (rc.topLeft(), rc.topRight(), rc.bottomLeft(), rc.bottomRight()):
            if math.hypot(pos.x() - corner.x(), pos.y() - corner.y()) <= 9.0:
                return sel_id, "resize"
        return None, None

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() != Qt.LeftButton:
            super().mousePressEvent(event)
            return
        pos = event.position()
        hid, hmode = self._hit_handles(pos)
        if hid and hmode:
            ent = next(e for e in self._iter_entities() if e["id"] == hid)
            self._drag_mode = hmode
            self._drag_entity_id = hid
            self._drag_start_pos = pos
            self._drag_orig_props = copy.deepcopy(ent["ref"])
            return

        # Hit test entities top-most first
        hit = None
        for ent in reversed(self._iter_entities()):
            if ent["rect"].adjusted(-6, -6, 6, 6).contains(pos):
                hit = ent
                break
        if hit is not None:
            eid = hit["id"]
            if event.modifiers() & Qt.ShiftModifier:
                if eid in self._selected_ids:
                    self._selected_ids.remove(eid)
                else:
                    self._selected_ids.append(eid)
            else:
                self._selected_ids = [eid]
            self.entity_selected.emit(list(self._selected_ids))
            if not hit["ref"].get("locked"):
                self._drag_mode = "move"
                self._drag_entity_id = eid
                self._drag_start_pos = pos
                self._drag_orig_props = copy.deepcopy(hit["ref"])
            self.update()
        else:
            if self._selected_ids:
                self._selected_ids = []
                self.entity_selected.emit([])
                self.update()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if not self._drag_mode or not self._drag_entity_id or self._drag_start_pos is None:
            super().mouseMoveEvent(event)
            return
        sr = self._stage_rect()
        if sr.width() <= 1 or sr.height() <= 1:
            return
        pos = event.position()
        dx_n = (pos.x() - self._drag_start_pos.x()) / sr.width()
        dy_n = (pos.y() - self._drag_start_pos.y()) / sr.height()
        ent = next((e for e in self._iter_entities() if e["id"] == self._drag_entity_id), None)
        if ent is None:
            return
        ref = ent["ref"]
        self._guide_x = self._guide_y = None

        if self._drag_mode == "move":
            if ent["kind"] == "character":
                nx = max(0.05, min(0.95, float(self._drag_orig_props.get("start_x", 0.5)) + dx_n))
                if self._snap_enabled and abs(nx - 0.5) < 0.025:
                    nx = 0.5
                    self._guide_x = sr.center().x()
                ref["start_x"] = round(nx, 3)
                orig_span = float(self._drag_orig_props.get("end_x", nx)) - float(self._drag_orig_props.get("start_x", nx))
                ref["end_x"] = round(max(0.05, min(0.95, nx + orig_span)), 3)
            else:
                nx = max(0.05, min(0.95, float(self._drag_orig_props.get("x", 0.5)) + dx_n))
                ny = max(0.08, min(0.92, float(self._drag_orig_props.get("y", 0.65)) + dy_n))
                if self._snap_enabled:
                    if abs(nx - 0.5) < 0.025:
                        nx = 0.5
                        self._guide_x = sr.center().x()
                    if abs(ny - 0.5) < 0.025:
                        ny = 0.5
                        self._guide_y = sr.center().y()
                ref["x"] = round(nx, 3)
                ref["y"] = round(ny, 3)
        elif self._drag_mode == "resize":
            orig_sc = float(self._drag_orig_props.get("scale", 1.0) or 1.0)
            delta = (dx_n + dy_n) * 1.4
            ref["scale"] = round(max(0.35, min(2.4, orig_sc + delta)), 3)
        elif self._drag_mode == "rotate":
            rc = ent["rect"].center()
            ang = math.degrees(math.atan2(pos.y() - rc.y(), pos.x() - rc.x())) + 90.0
            if self._snap_enabled:
                for snap_a in (0.0, 45.0, 90.0, -45.0, -90.0, 180.0):
                    if abs(ang - snap_a) < 5.0:
                        ang = snap_a
                        break
            ref["rotation"] = round(max(-180.0, min(180.0, ang)), 1)
        self.update()

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if self._drag_mode and self._drag_entity_id:
            ent = next((e for e in self._iter_entities() if e["id"] == self._drag_entity_id), None)
            if ent is not None:
                ref = ent["ref"]
                payload = {
                    k: ref[k]
                    for k in ("x", "y", "start_x", "end_x", "scale", "rotation", "layer_z")
                    if k in ref
                }
                self.entity_modified.emit(self._drag_entity_id, payload)
        self._drag_mode = None
        self._drag_entity_id = None
        self._drag_start_pos = None
        self._guide_x = self._guide_y = None
        self.update()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#05080F"))
        sr = self._stage_rect()
        if self._pixmap and not self._pixmap.isNull():
            p.drawPixmap(sr.toRect(), self._pixmap)
        else:
            p.setPen(QColor("#64748B"))
            p.drawText(self.rect(), Qt.AlignCenter, self._placeholder_text)

        # Draw snap guides during drag
        if self._guide_x is not None:
            p.setPen(QPen(QColor("#38BDF8"), 1, Qt.DashLine))
            p.drawLine(QPointF(self._guide_x, sr.top()), QPointF(self._guide_x, sr.bottom()))
        if self._guide_y is not None:
            p.setPen(QPen(QColor("#38BDF8"), 1, Qt.DashLine))
            p.drawLine(QPointF(sr.left(), self._guide_y), QPointF(sr.right(), self._guide_y))

        # Draw selection boxes and handles
        for ent in self._iter_entities():
            if ent["id"] not in self._selected_ids:
                continue
            rc: QRectF = ent["rect"]
            locked = bool(ent["ref"].get("locked"))
            col = QColor("#F59E0B" if locked else "#22D3EE")
            p.setPen(QPen(col, 2, Qt.DashLine if locked else Qt.SolidLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(rc)
            if not locked:
                p.setBrush(QColor("#22D3EE"))
                for corner in (rc.topLeft(), rc.topRight(), rc.bottomLeft(), rc.bottomRight()):
                    p.drawRect(QRectF(corner.x() - 4, corner.y() - 4, 8, 8))
                rot_pt = QPointF(rc.center().x(), rc.top() - 16.0)
                p.drawLine(QPointF(rc.center().x(), rc.top()), rot_pt)
                p.setBrush(QColor("#A855F7"))
                p.drawEllipse(rot_pt, 5.0, 5.0)

