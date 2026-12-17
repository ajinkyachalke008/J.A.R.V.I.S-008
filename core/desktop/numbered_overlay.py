"""
OpenSky-inspired numbered desktop-control overlay for JARVIS.

The overlay is a passive, short-lived visual aid. It never takes focus,
captures clicks, or owns native UI Automation identifiers. Target resolution
and activation remain inside UIAutomationEngine.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Tuple

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QWidget

from .monitor_manager import get_monitor_manager

logger = logging.getLogger("JARVIS.NumberedOverlay")


class NumberedControlOverlay(QWidget):
    """Transparent, mouse-through numbered badges over the virtual desktop."""

    def __init__(self, parent=None):
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput
        )
        super().__init__(parent, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._bounds: Tuple[int, int, int, int] = (0, 0, 1920, 1080)
        self._targets: List[Dict[str, Any]] = []
        self._expiry = QTimer(self)
        self._expiry.setSingleShot(True)
        self._expiry.timeout.connect(self.hide_targets)

    def show_targets(self, targets: List[Dict[str, Any]], ttl_ms: int = 20000) -> None:
        """Display only safe labels and screen rectangles; no click interception."""
        safe_targets = []
        for target in targets[:48]:
            try:
                number = int(target["number"])
                label = str(target["label"])[:64]
                rect = tuple(int(v) for v in target["rect"])
                if not (1 <= number <= 48 and len(rect) == 4):
                    continue
                left, top, right, bottom = rect
                if right <= left or bottom <= top:
                    continue
                safe_targets.append({
                    "number": number,
                    "label": label,
                    "rect": rect,
                })
            except (KeyError, TypeError, ValueError):
                continue

        if not safe_targets:
            self.hide_targets()
            return

        try:
            self._bounds = get_monitor_manager().get_virtual_desktop_bounds()
        except Exception:
            logger.warning("Could not read virtual desktop bounds", exc_info=True)
            self._bounds = (0, 0, 1920, 1080)

        left, top, width, height = self._bounds
        self._targets = safe_targets
        self.setGeometry(left, top, width, height)
        self._expiry.start(max(1000, min(int(ttl_ms), 30000)))
        self.show()
        self.raise_()
        self.update()

    def hide_targets(self) -> None:
        self._expiry.stop()
        self._targets.clear()
        self.hide()

    def paintEvent(self, event) -> None:
        if not self._targets:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        offset_x, offset_y, _, _ = self._bounds

        for target in self._targets:
            left, top, right, bottom = target["rect"]
            # A restrained outline identifies the target's full hit area.
            rect = (left - offset_x, top - offset_y, right - left, bottom - top)
            painter.setPen(QPen(QColor(80, 205, 255, 205), 2))
            painter.setBrush(QColor(35, 130, 185, 24))
            painter.drawRoundedRect(*rect, 5, 5)

            # Badge is anchored outside the top-left corner where possible.
            badge_x = max(4, rect[0] - 12)
            badge_y = max(4, rect[1] - 14)
            painter.setPen(QPen(QColor(5, 12, 22, 245), 1))
            painter.setBrush(QColor(86, 220, 255, 245))
            painter.drawEllipse(badge_x, badge_y, 28, 28)

            painter.setPen(QColor(5, 12, 22))
            painter.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
            painter.drawText(badge_x, badge_y, 28, 28, Qt.AlignmentFlag.AlignCenter, str(target["number"]))

            label = target["label"]
            if label:
                painter.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
                metrics = painter.fontMetrics()
                text_width = min(190, metrics.horizontalAdvance(label) + 16)
                text_x = min(max(4, badge_x + 32), max(4, self.width() - text_width - 4))
                text_y = badge_y + 1
                painter.setPen(QPen(QColor(86, 220, 255, 230), 1))
                painter.setBrush(QColor(6, 16, 28, 220))
                painter.drawRoundedRect(text_x, text_y, text_width, 26, 5, 5)
                painter.setPen(QColor(235, 249, 255))
                painter.drawText(
                    text_x + 8,
                    text_y,
                    text_width - 16,
                    26,
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    metrics.elidedText(label, Qt.TextElideMode.ElideRight, text_width - 16),
                )

        painter.end()


__all__ = ["NumberedControlOverlay"]
