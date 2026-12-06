"""Небольшие оформительские элементы дизайн-системы.

Все элементы рисуются через QPainter: так линии остаются тонкими и
чёткими при любом масштабе экрана, а приложение не зависит от картинок.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QWidget

from gui import theme


def _caps_font(pixel_size: int = 11, weight: QFont.Weight = QFont.Weight.DemiBold) -> QFont:
    font = theme.sans(pixel_size, weight)
    font.setCapitalization(QFont.Capitalization.AllUppercase)
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.4)
    return font


class SectionHeader(QWidget):
    """Подпись раздела: ■ 01  НАЗВАНИЕ ─────────────  примечание"""

    def __init__(self, index: str, caption: str, note: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._index = index
        self._caption = caption
        self._note = note
        self.setFixedHeight(20)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_note(self, note: str) -> None:
        self._note = note
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        middle = self.height() / 2

        painter.fillRect(QRectF(0, middle - 3, 6, 6), theme.color(theme.ACCENT))
        x = 14.0

        font = _caps_font()
        painter.setFont(font)
        metrics = painter.fontMetrics()
        baseline = middle + metrics.capHeight() / 2

        painter.setPen(theme.color(theme.TEXT_FAINT))
        painter.drawText(QPointF(x, baseline), self._index)
        x += metrics.horizontalAdvance(self._index) + 10

        painter.setPen(theme.color(theme.TEXT))
        painter.drawText(QPointF(x, baseline), self._caption)
        x += metrics.horizontalAdvance(self._caption) + 14

        right = float(self.width())
        if self._note:
            note_font = theme.sans(12)
            painter.setFont(note_font)
            note_width = painter.fontMetrics().horizontalAdvance(self._note)
            painter.setPen(theme.color(theme.TEXT_MUTED))
            painter.drawText(QPointF(right - note_width, baseline), self._note)
            right -= note_width + 14

        if right > x:
            painter.setPen(QPen(theme.color(theme.BORDER), 1))
            painter.drawLine(QPointF(x, middle + 0.5), QPointF(right, middle + 0.5))


class CapsLabel(QLabel):
    """Небольшая подпись прописными буквами с разрядкой."""

    def __init__(self, text: str, muted: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setFont(_caps_font(10 if muted else 11))
        self.setObjectName("capsMuted" if muted else "capsLabel")


class GeometricMark(QWidget):
    """Декоративная композиция: окружность, квадрат, линии сетки и акцентный квадрат."""

    def __init__(self, size: QSize = QSize(132, 84), parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        line = QPen(theme.color(theme.BORDER), 1)
        painter.setPen(line)

        # Линии модульной сетки
        painter.drawLine(QPointF(0, h - 0.5), QPointF(w, h - 0.5))
        painter.drawLine(QPointF(w * 0.62, 0), QPointF(w * 0.62, h))

        # Окружность и квадрат
        diameter = h * 0.78
        painter.drawEllipse(QRectF(w * 0.62 - diameter / 2, h - diameter - 6, diameter, diameter))
        square = h * 0.46
        painter.drawRect(QRectF(w * 0.18, h * 0.22, square, square))

        # Мелкие отметки шкалы
        for i in range(6):
            x = 4 + i * 7
            painter.drawLine(QPointF(x, h - 6), QPointF(x, h - 1))

        # Акцентный элемент
        painter.fillRect(QRectF(w * 0.62 - 4, h * 0.22 - 4, 8, 8), theme.color(theme.ACCENT))


class StatusDot(QWidget):
    """Цветная точка статуса."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(10, 10)
        self._color = theme.color(theme.TEXT_FAINT)
        self._hollow = True

    def set_kind(self, kind: str) -> None:
        self._color = theme.color(theme.STATUS_COLORS.get(kind, theme.TEXT_FAINT))
        self._hollow = kind == "neutral"
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(1.5, 1.5, 7, 7)
        if self._hollow:
            painter.setPen(QPen(self._color, 1.2))
            painter.drawEllipse(rect)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._color)
            painter.drawEllipse(rect)


class StatusIndicator(QWidget):
    """Аккуратный статус: ● Текст. Тип: neutral / progress / success / warning / error."""

    def __init__(self, text: str = "", kind: str = "neutral", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.dot = StatusDot()
        self.label = QLabel(text)
        self.label.setObjectName("statusText")
        self.label.setWordWrap(True)
        layout.addWidget(self.dot, alignment=Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.label, stretch=1)
        layout.setAlignment(self.dot, Qt.AlignmentFlag.AlignVCenter)
        self.set_status(text, kind)

    def set_status(self, text: str, kind: str) -> None:
        self.label.setText(text)
        self.label.setProperty("kind", kind)
        self.label.style().unpolish(self.label)
        self.label.style().polish(self.label)
        self.dot.set_kind(kind)

    def text(self) -> str:
        return self.label.text()


class FileGlyph(QWidget):
    """Значок документа с загнутым углом и подписью формата."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(44, 54)
        self._active = False

    def set_active(self, active: bool) -> None:
        self._active = active
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h, fold = self.width() - 1.0, self.height() - 1.0, 11.0
        outline = QPainterPath()
        outline.moveTo(0.5, 0.5)
        outline.lineTo(w - fold, 0.5)
        outline.lineTo(w, fold + 0.5)
        outline.lineTo(w, h)
        outline.lineTo(0.5, h)
        outline.closeSubpath()
        painter.setPen(QPen(theme.color(theme.TEXT if self._active else theme.BORDER), 1))
        painter.setBrush(theme.color(theme.SURFACE))
        painter.drawPath(outline)
        painter.drawLine(QPointF(w - fold, 0.5), QPointF(w - fold, fold + 0.5))
        painter.drawLine(QPointF(w - fold, fold + 0.5), QPointF(w, fold + 0.5))

        painter.fillRect(
            QRectF(0.5, h - 15, w - 0.5, 14.5),
            theme.color(theme.ACCENT if self._active else theme.BORDER_SOFT),
        )
        font = theme.sans(9, QFont.Weight.Bold)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.8)
        painter.setFont(font)
        painter.setPen(theme.color(theme.SURFACE if self._active else theme.TEXT_FAINT))
        painter.drawText(QRectF(0, h - 15, w, 14), Qt.AlignmentFlag.AlignCenter, "DOCX")

        # Строки «текста» на значке
        painter.setPen(QPen(theme.color(theme.BORDER), 1))
        for i in range(4):
            y = 18.5 + i * 6
            painter.drawLine(QPointF(7, y), QPointF(w - (7 if i < 3 else 17), y))


class ThinRule(QWidget):
    """Тонкая горизонтальная линия-разделитель."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(1)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), theme.color(theme.BORDER))
