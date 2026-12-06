"""Вкладка со списком проблем: таблица и колонка подробностей справа."""

from __future__ import annotations

from html import escape

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QLabel, QSplitter, QStackedWidget, QTextBrowser, QVBoxLayout, QWidget

from core.models import Issue, Severity
from gui import theme
from gui.widgets.decor import CapsLabel, GeometricMark
from gui.widgets.issues_table import IssuesTableModel, IssuesTableView


def issue_details_html(issue: Issue) -> str:
    if issue.unverifiable:
        kind, kind_color = "Не удалось проверить достоверно", theme.TEXT_MUTED
    elif issue.severity is Severity.ERROR:
        kind, kind_color = "Ошибка", theme.ERROR
    else:
        kind, kind_color = "Предупреждение", theme.WARNING

    def field(label: str, value: str) -> str:
        return (
            f"<p style='margin:0 0 2px 0; color:{theme.TEXT_FAINT}; font-size:10px; letter-spacing:1px;'>"
            f"{escape(label.upper())}</p>"
            f"<p style='margin:0 0 12px 0;'>{escape(value)}</p>"
        )

    parts = [
        f"<p style='margin:0 0 4px 0; color:{kind_color}; font-size:11px; font-weight:600;'>■ {escape(kind)}</p>",
        f"<p style='margin:0 0 14px 0; font-family:\"{theme.SERIF_FAMILY}\"; font-size:21px;'>"
        f"{escape(issue.rule_title)}</p>",
        field("Описание", issue.message),
        field("Где", issue.location_text),
    ]
    if issue.text_preview:
        parts.append(field("Фрагмент текста", f"«{issue.text_preview}»"))
    parts.append(field("Как исправить", issue.recommendation))
    return "".join(parts)


class _EmptyState(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("emptyStateBox")
        layout = QVBoxLayout(self)
        layout.addStretch(1)
        layout.addWidget(GeometricMark(QSize(120, 76)), alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(14)
        self.label = QLabel()
        self.label.setObjectName("emptyState")
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setWordWrap(True)
        layout.addWidget(self.label)
        layout.addStretch(1)


class IssuesPanel(QWidget):
    def __init__(self, show_kind: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.model = IssuesTableModel(show_kind=show_kind, parent=self)
        self.table = IssuesTableView(self.model)

        aside = QWidget()
        aside.setObjectName("detailsAside")
        aside_layout = QVBoxLayout(aside)
        aside_layout.setContentsMargins(22, 18, 20, 12)
        aside_layout.setSpacing(10)
        aside_layout.addWidget(CapsLabel("Подробности"))
        self.details = QTextBrowser()
        self.details.setObjectName("issueDetails")
        self.details.setOpenLinks(False)
        self.details.setPlaceholderText("Выберите строку таблицы, чтобы увидеть подробности.")
        aside_layout.addWidget(self.details, stretch=1)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self.table)
        splitter.addWidget(aside)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([800, 290])
        splitter.setChildrenCollapsible(False)
        aside.setMinimumWidth(250)

        self._empty = _EmptyState()
        self.empty_label = self._empty.label

        self.stack = QStackedWidget()
        self.stack.addWidget(self._empty)
        self.stack.addWidget(splitter)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.stack)

        self.table.issue_selected.connect(self._show_details)
        self.set_issues([], "Проверка ещё не выполнялась.")

    def set_issues(self, issues: list[Issue], empty_text: str, empty_state: str = "") -> None:
        self.model.set_issues(issues)
        if issues:
            self.stack.setCurrentIndex(1)
        else:
            self.empty_label.setText(empty_text)
            self.empty_label.setProperty("state", empty_state)
            self.empty_label.style().unpolish(self.empty_label)
            self.empty_label.style().polish(self.empty_label)
            self.stack.setCurrentIndex(0)

    def _show_details(self, issue: Issue | None) -> None:
        if issue is None:
            self.details.clear()
        else:
            self.details.setHtml(issue_details_html(issue))
