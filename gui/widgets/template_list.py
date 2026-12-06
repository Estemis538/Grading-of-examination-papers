"""Список шаблонов требований в виде карточек.

Нажатие на карточку делает шаблон активным: его требования сразу
применяются к проверке.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QSizePolicy, QVBoxLayout, QWidget

from config.template_store import TemplateInfo
from gui import theme


class TemplateCard(QAbstractButton):
    def __init__(self, number: int, info: TemplateInfo, active: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.info = info
        self.number = f"{number:02d}"
        self.active = active
        self.setText(info.name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(78)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        tooltip = info.description or info.name
        if info.load_error:
            tooltip = f"Шаблон повреждён: {info.load_error}"
        self.setToolTip(tooltip)
        self.setAccessibleName(info.name)

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)

    def _draw_tag(self, painter: QPainter, x: float, y: float, text: str, color: str, filled: bool) -> float:
        font = theme.sans(9, QFont.Weight.Bold)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.0)
        painter.setFont(font)
        width = QFontMetrics(font).horizontalAdvance(text) + 12
        rect = QRectF(x, y, width, 16)
        if filled:
            painter.fillRect(rect, theme.color(color))
            painter.setPen(theme.color(theme.SURFACE))
        else:
            painter.setPen(QPen(theme.color(color), 1))
            painter.drawRect(rect.adjusted(0.5, 0.5, -0.5, -0.5))
            painter.setPen(theme.color(color))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        return x + width + 6

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)

        background = theme.SURFACE if self.active else ("#FBFAF7" if self.underMouse() else theme.BACKGROUND)
        painter.fillRect(rect, theme.color(background))
        painter.setPen(QPen(theme.color(theme.TEXT if self.active else theme.BORDER), 1))
        painter.drawRect(rect)
        if self.active:
            painter.fillRect(QRectF(0, 0, 3, self.height()), theme.color(theme.ACCENT))

        number_font = theme.sans(11, QFont.Weight.Bold)
        painter.setFont(number_font)
        painter.setPen(theme.color(theme.ACCENT if self.active else theme.TEXT_FAINT))
        painter.drawText(QPointF(18, 27), self.number)

        title_font = theme.sans(14, QFont.Weight.DemiBold)
        painter.setFont(title_font)
        painter.setPen(theme.color(theme.TEXT))
        available = self.width() - 64
        title = QFontMetrics(title_font).elidedText(self.info.name, Qt.TextElideMode.ElideRight, available)
        painter.drawText(QPointF(48, 28), title)

        description_font = theme.sans(12)
        painter.setFont(description_font)
        painter.setPen(theme.color(theme.TEXT_MUTED))
        description = self.info.load_error and "Файл шаблона повреждён" or self.info.description or "Без описания"
        description = QFontMetrics(description_font).elidedText(description, Qt.TextElideMode.ElideRight, available)
        painter.drawText(QPointF(48, 47), description)

        x = 48.0
        if self.active:
            x = self._draw_tag(painter, x, 55, "АКТИВЕН", theme.ACCENT, filled=True)
        x = self._draw_tag(
            painter, x, 55, "ВСТРОЕННЫЙ" if self.info.builtin else "СВОЙ",
            theme.TEXT_FAINT if self.info.builtin else theme.TEXT, filled=False,
        )
        if self.info.is_demo:
            self._draw_tag(painter, x, 55, "ДЕМО", theme.WARNING, filled=False)
        if self.info.load_error:
            self._draw_tag(painter, x, 55, "ОШИБКА", theme.ERROR, filled=False)


class TemplateList(QWidget):
    template_clicked = Signal(str)   # идентификатор шаблона

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(8)
        self.cards: list[TemplateCard] = []

    def set_templates(self, templates: list[TemplateInfo], active_id: str | None) -> None:
        for card in self.cards:
            self._layout.removeWidget(card)
            card.deleteLater()
        self.cards = []
        while self._layout.count():
            self._layout.takeAt(0)
        for number, info in enumerate(templates, start=1):
            card = TemplateCard(number, info, info.template_id == active_id)
            card.clicked.connect(lambda _checked=False, template_id=info.template_id: self.template_clicked.emit(template_id))
            self._layout.addWidget(card)
            self.cards.append(card)
        self._layout.addStretch(1)
