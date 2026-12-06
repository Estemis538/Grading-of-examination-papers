"""Таблица найденных проблем: модель данных и представление."""

from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPersistentModelIndex, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHeaderView,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableView,
)

from core.models import Issue, Severity
from gui import theme

_ROLE_ISSUE = Qt.ItemDataRole.UserRole + 1


class IssuesTableModel(QAbstractTableModel):
    """Список проблем (Issue) в виде таблицы."""

    def __init__(self, show_kind: bool = False, parent=None) -> None:
        super().__init__(parent)
        self._issues: list[Issue] = []
        self._show_kind = show_kind
        # show_kind: отмечать пункты «не удалось проверить» (нужно в таблице предупреждений).
        self._columns = ["№", "Правило", "Где", "Описание"]

    # --- Данные --------------------------------------------------------------

    def set_issues(self, issues: list[Issue]) -> None:
        self.beginResetModel()
        self._issues = list(issues)
        self.endResetModel()

    def issue_at(self, row: int) -> Issue | None:
        return self._issues[row] if 0 <= row < len(self._issues) else None

    @property
    def columns(self) -> list[str]:
        return list(self._columns)

    def column_index(self, name: str) -> int:
        return self._columns.index(name)

    # --- Интерфейс модели Qt ------------------------------------------------------

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._issues)

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._columns)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):
        if orientation != Qt.Orientation.Horizontal:
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return self._columns[section]
        if role == Qt.ItemDataRole.FontRole:
            # Шрифт заголовков задаётся через модель: так его не перебивает таблица стилей.
            font = theme.sans(10, QFont.Weight.Bold)
            font.setCapitalization(QFont.Capitalization.AllUppercase)
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.2)
            return font
        return None

    def data(self, index: QModelIndex | QPersistentModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        issue = self._issues[index.row()]
        column = self._columns[index.column()]

        if role == Qt.ItemDataRole.DisplayRole:
            if column == "№":
                return f"{index.row() + 1:02d}"
            if column == "Правило":
                if self._show_kind and issue.unverifiable:
                    return f"{issue.rule_title}\nне удалось проверить"
                return issue.rule_title
            if column == "Где":
                return issue.location_text
            if column == "Описание":
                return issue.message
        if role == Qt.ItemDataRole.ToolTipRole and column in ("Где", "Описание"):
            if column == "Где":
                return issue.location_text + (f"\nТекст: «{issue.text_preview}»" if issue.text_preview else "")
            return f"{issue.message}\n\nКак исправить: {issue.recommendation}"
        if role == Qt.ItemDataRole.ToolTipRole and column == "№" and issue.unverifiable:
            return "Не удалось проверить достоверно — проверьте вручную"
        if role == Qt.ItemDataRole.ForegroundRole and column == "№":
            if issue.unverifiable:
                return QColor(theme.TEXT_FAINT)
            return QColor(theme.ERROR if issue.severity is Severity.ERROR else theme.WARNING)
        if role == Qt.ItemDataRole.FontRole and column == "№":
            return theme.sans(12, QFont.Weight.Bold)
        if role == Qt.ItemDataRole.TextAlignmentRole and column == "№":
            return int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        if role == _ROLE_ISSUE:
            return issue
        return None


class _PaddedDelegate(QStyledItemDelegate):
    """Отступы внутри ячеек, учитываемые при расчёте высоты строки.

    Отступы через QSS (QTableView::item { padding }) Qt не учитывает в sizeHint,
    из-за чего длинный текст с переносами обрезается.
    """

    PADDING_X = 8
    PADDING_Y = 6

    def paint(self, painter, option, index) -> None:
        widget = option.widget
        style = widget.style() if widget else QApplication.style()
        # Фон строки (чередование, выделение) — на всю ячейку.
        background = QStyleOptionViewItem(option)
        self.initStyleOption(background, index)
        background.text = ""
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, background, painter, widget)
        # Текст — с отступами от краёв ячейки.
        content = QStyleOptionViewItem(option)
        content.rect = option.rect.adjusted(self.PADDING_X, self.PADDING_Y, -self.PADDING_X, -self.PADDING_Y)
        content.state &= ~QStyle.StateFlag.State_HasFocus
        content.backgroundBrush = Qt.BrushStyle.NoBrush
        content.features &= ~QStyleOptionViewItem.ViewItemFeature.Alternate
        super().paint(painter, content, index)
        # Тонкий разделитель строк — сплошной, без разрывов между столбцами.
        painter.save()
        painter.setPen(QColor(theme.BORDER_SOFT))
        painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())
        painter.restore()

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        narrowed = QStyleOptionViewItem(option)
        narrowed.rect = option.rect.adjusted(0, 0, -2 * self.PADDING_X, 0)
        size = super().sizeHint(narrowed, index)
        return QSize(size.width() + 2 * self.PADDING_X, size.height() + 2 * self.PADDING_Y)


class IssuesTableView(QTableView):
    """Таблица с переносом строк; сообщает о выбранной проблеме."""

    issue_selected = Signal(object)  # Issue | None

    def __init__(self, model: IssuesTableModel, parent=None) -> None:
        super().__init__(parent)
        self.setModel(model)
        self._model = model
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setWordWrap(True)
        self.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.setItemDelegate(_PaddedDelegate(self))
        self.setAlternatingRowColors(False)
        self.setShowGrid(False)
        self.verticalHeader().setVisible(False)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)

        header = self.horizontalHeader()
        header.setHighlightSections(False)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for name, mode, width in (
            ("№", QHeaderView.ResizeMode.Fixed, 52),
            ("Правило", QHeaderView.ResizeMode.Interactive, 200),
            ("Где", QHeaderView.ResizeMode.Interactive, 220),
            ("Описание", QHeaderView.ResizeMode.Stretch, 0),
        ):
            column = model.column_index(name)
            header.setSectionResizeMode(column, mode)
            if width:
                self.setColumnWidth(column, width)
        header.sectionResized.connect(lambda *_: self.resizeRowsToContents())
        model.modelReset.connect(self._on_model_reset)
        self.selectionModel().currentRowChanged.connect(self._on_current_row_changed)

    def _on_model_reset(self) -> None:
        self.resizeRowsToContents()
        # Ширина столбцов окончательно известна только после компоновки — пересчитать высоту строк ещё раз.
        QTimer.singleShot(0, self.resizeRowsToContents)
        if self._model.rowCount() > 0:
            self.selectRow(0)
        else:
            self.issue_selected.emit(None)

    def _on_current_row_changed(self, current: QModelIndex, _previous: QModelIndex) -> None:
        self.issue_selected.emit(self._model.issue_at(current.row()) if current.isValid() else None)

    def resizeEvent(self, event) -> None:  # noqa: N802 — имя метода задано Qt
        super().resizeEvent(event)
        self.resizeRowsToContents()
