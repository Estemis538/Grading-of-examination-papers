"""Боковая навигация с нумерацией разделов 01 / 02 / 03."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import QAbstractButton, QButtonGroup, QVBoxLayout, QWidget

from gui import theme


class NavButton(QAbstractButton):
    """Пункт навигации: номер, название и короткая подпись; выбранный — с акцентной чертой."""

    def __init__(self, number: str, title: str, caption: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.number = number
        self.setText(title)
        self.caption = caption
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(58)
        self.setAccessibleName(title)

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        checked = self.isChecked()

        if checked:
            painter.fillRect(rect, theme.color(theme.SURFACE))
            painter.fillRect(QRectF(0, 0, 3, rect.height()), theme.color(theme.ACCENT))
        elif self.underMouse():
            painter.fillRect(rect, theme.color("#EFECE5"))

        number_font = theme.sans(11, QFont.Weight.Bold)
        number_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.6)
        painter.setFont(number_font)
        painter.setPen(theme.color(theme.ACCENT if checked else theme.TEXT_FAINT))
        painter.drawText(QPointF(20, 25), self.number)

        title_font = theme.sans(14, QFont.Weight.DemiBold if checked else QFont.Weight.Medium)
        painter.setFont(title_font)
        painter.setPen(theme.color(theme.TEXT if checked else "#4A4741"))
        painter.drawText(QPointF(50, 26), self.text())

        painter.setFont(theme.sans(11))
        painter.setPen(theme.color(theme.TEXT_FAINT))
        painter.drawText(QPointF(50, 43), self.caption)


class Navigation(QWidget):
    """Список разделов. Интерфейс совместим с QListWidget: setCurrentRow / currentRowChanged."""

    currentRowChanged = Signal(int)  # noqa: N815 — имя как у QListWidget

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(2)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._group.idToggled.connect(self._on_toggled)
        self._buttons: list[NavButton] = []

    def add_item(self, title: str, caption: str) -> NavButton:
        number = f"{len(self._buttons) + 1:02d}"
        button = NavButton(number, title, caption)
        self._group.addButton(button, len(self._buttons))
        self._buttons.append(button)
        self._layout.addWidget(button)
        return button

    def _on_toggled(self, index: int, checked: bool) -> None:
        if checked:
            self.currentRowChanged.emit(index)

    def setCurrentRow(self, row: int) -> None:  # noqa: N802
        if 0 <= row < len(self._buttons):
            self._buttons[row].setChecked(True)

    def currentRow(self) -> int:  # noqa: N802
        return self._group.checkedId()
