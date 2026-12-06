"""Блок статистики: три числовых показателя и статус проверки.

Компоновка асимметричная: три узких колонки с крупными цифрами
(Source Serif 4) и широкая колонка со статусом и сведениями о документе.
"""

from __future__ import annotations

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from core.models import CheckReport
from gui import theme
from gui.widgets.decor import CapsLabel, StatusIndicator


class StatCard(QWidget):
    def __init__(self, caption: str, hint: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 16, 22, 16)
        layout.setSpacing(4)
        layout.addWidget(CapsLabel(caption))
        self.value_label = QLabel("—")
        self.value_label.setObjectName("statValue")
        self.value_label.setFont(theme.serif(44, QFont.Weight.Normal))
        layout.addWidget(self.value_label)
        hint_label = QLabel(hint)
        hint_label.setObjectName("hintText")
        layout.addWidget(hint_label)
        layout.addStretch(1)

    def set_value(self, value: str, state: str = "") -> None:
        """state: "" (обычное), "bad", "warn", "good" — цвет числа задаётся в QSS."""
        self.value_label.setText(value)
        self.value_label.setProperty("state", state)
        self.value_label.style().unpolish(self.value_label)
        self.value_label.style().polish(self.value_label)


def _vertical_rule() -> QFrame:
    rule = QFrame()
    rule.setObjectName("vRule")
    rule.setFixedWidth(1)
    return rule


class StatsPanel(QFrame):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("panel")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.checked_card = StatCard("Проверено", "абзацев и секций")
        self.errors_card = StatCard("Ошибки", "требуют исправления")
        self.warnings_card = StatCard("Предупреждения", "стоит проверить вручную")
        for card in (self.checked_card, self.errors_card, self.warnings_card):
            layout.addWidget(card, stretch=2)
            layout.addWidget(_vertical_rule())

        summary = QWidget()
        summary_layout = QVBoxLayout(summary)
        summary_layout.setContentsMargins(22, 16, 22, 16)
        summary_layout.setSpacing(8)
        summary_layout.addWidget(CapsLabel("Статус проверки"))
        self.status = StatusIndicator()
        self.status.label.setObjectName("verdictText")
        summary_layout.addWidget(self.status)
        self.details_label = QLabel()
        self.details_label.setObjectName("hintText")
        self.details_label.setWordWrap(True)
        summary_layout.addWidget(self.details_label)
        summary_layout.addStretch(1)
        layout.addWidget(summary, stretch=4)

        self.clear()

    def clear(self) -> None:
        for card in (self.checked_card, self.errors_card, self.warnings_card):
            card.set_value("—")
        self.status.set_status("Документ не проверен", "neutral")
        self.details_label.setText("Выберите документ и нажмите «Проверить». Результаты появятся здесь и в таблице ниже.")

    def show_report(self, report: CheckReport) -> None:
        stats = report.stats
        self.checked_card.set_value(str(stats.elements_checked))
        self.errors_card.set_value(str(report.errors_count), "bad" if report.errors_count else "good")
        self.warnings_card.set_value(str(report.warnings_count), "warn" if report.warnings_count else "good")

        if report.errors_count:
            self.status.set_status("Найдены нарушения оформления", "error")
        elif report.warnings_count:
            self.status.set_status("Ошибок нет, есть предупреждения", "warning")
        else:
            self.status.set_status("Соответствует проверяемым требованиям", "success")

        layout_part = f"страниц {stats.pages}" if stats.pages else f"секций {stats.sections}"
        self.details_label.setText(
            f"Абзацев {stats.paragraphs_total} (проверено {stats.paragraphs_checked}) · таблиц {stats.tables} · "
            f"{layout_part} · заголовков {stats.headings}\n"
            f"Проверено {report.checked_at:%d.%m.%Y в %H:%M}"
        )
