"""Страница «История»: список выполненных проверок и их результаты.

Сверху — список проверок (новые сначала) с поиском по имени файла и шаблону,
снизу — проблемы, найденные в выбранной проверке. Кнопки позволяют удалить
одну запись или быстро очистить всю историю.
"""

from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPersistentModelIndex, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from core.models import CheckReport
from database.history import HistoryEntry, HistoryError, HistoryStore
from gui import theme
from gui.widgets.decor import CapsLabel, GeometricMark, SectionHeader, StatusIndicator, ThinRule
from gui.widgets.issues_panel import IssuesPanel


def _plural(number: int, one: str, few: str, many: str) -> str:
    n = abs(number) % 100
    if 11 <= n <= 19:
        return many
    n %= 10
    if n == 1:
        return one
    if 2 <= n <= 4:
        return few
    return many


class HistoryTableModel(QAbstractTableModel):
    COLUMNS = ["Дата", "Файл", "Формат", "Шаблон", "Ошибки", "Предупр."]

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._entries: list[HistoryEntry] = []

    def set_entries(self, entries: list[HistoryEntry]) -> None:
        self.beginResetModel()
        self._entries = list(entries)
        self.endResetModel()

    def entry_at(self, row: int) -> HistoryEntry | None:
        return self._entries[row] if 0 <= row < len(self._entries) else None

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._entries)

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):
        if orientation != Qt.Orientation.Horizontal:
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return self.COLUMNS[section]
        if role == Qt.ItemDataRole.FontRole:
            font = theme.sans(10, QFont.Weight.Bold)
            font.setCapitalization(QFont.Capitalization.AllUppercase)
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.2)
            return font
        return None

    def data(self, index: QModelIndex | QPersistentModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        entry = self._entries[index.row()]
        column = self.COLUMNS[index.column()]
        if role == Qt.ItemDataRole.DisplayRole:
            return {
                "Дата": f"{entry.checked_at:%d.%m.%Y  %H:%M}",
                "Файл": entry.file_name,
                "Формат": entry.file_format.upper(),
                "Шаблон": entry.standard_name + (" (демо)" if entry.standard_is_demo else ""),
                "Ошибки": str(entry.errors),
                "Предупр.": str(entry.warnings),
            }[column]
        if role == Qt.ItemDataRole.ToolTipRole and column == "Файл":
            return entry.file_path
        if role == Qt.ItemDataRole.ForegroundRole and column == "Ошибки":
            return QColor(theme.ERROR if entry.errors else theme.SUCCESS)
        if role == Qt.ItemDataRole.ForegroundRole and column == "Предупр." and entry.warnings:
            return QColor(theme.WARNING)
        if role == Qt.ItemDataRole.FontRole and column in ("Ошибки", "Предупр."):
            return theme.sans(13, QFont.Weight.Bold)
        if role == Qt.ItemDataRole.TextAlignmentRole and column in ("Ошибки", "Предупр.", "Формат"):
            return int(Qt.AlignmentFlag.AlignCenter)
        return None


class HistoryPage(QWidget):
    status_message = Signal(str)

    def __init__(self, store: HistoryStore, session_mode: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("page")
        self.store = store
        self.session_mode = session_mode
        self.current_report: CheckReport | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 28, 40, 24)
        layout.setSpacing(0)
        layout.addLayout(self._build_header())
        layout.addSpacing(16)
        layout.addWidget(ThinRule())
        layout.addSpacing(14)
        layout.addLayout(self._build_toolbar())
        layout.addSpacing(10)

        self.model = HistoryTableModel(self)
        self.table = QTableView()
        self.table.setObjectName("historyTable")
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(34)
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for column, (mode, width) in enumerate(
            [
                (QHeaderView.ResizeMode.Fixed, 150),
                (QHeaderView.ResizeMode.Stretch, 0),
                (QHeaderView.ResizeMode.Fixed, 80),
                (QHeaderView.ResizeMode.Interactive, 220),
                (QHeaderView.ResizeMode.Fixed, 90),
                (QHeaderView.ResizeMode.Fixed, 100),
            ]
        ):
            header.setSectionResizeMode(column, mode)
            if width:
                self.table.setColumnWidth(column, width)
        self.table.selectionModel().currentRowChanged.connect(self._on_row_changed)

        details = QWidget()
        details_layout = QVBoxLayout(details)
        details_layout.setContentsMargins(0, 14, 0, 0)
        details_layout.setSpacing(8)
        details_layout.addWidget(SectionHeader("02", "Результаты выбранной проверки"))
        self.summary_label = QLabel()
        self.summary_label.setObjectName("hintText")
        self.summary_label.setWordWrap(True)
        self.summary_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        details_layout.addWidget(self.summary_label)
        self.issues_panel = IssuesPanel(show_kind=True)
        details_layout.addWidget(self.issues_panel, stretch=1)

        list_box = QWidget()
        list_layout = QVBoxLayout(list_box)
        list_layout.setContentsMargins(0, 0, 0, 0)
        list_layout.setSpacing(8)
        list_layout.addWidget(SectionHeader("01", "Выполненные проверки"))
        list_layout.addWidget(self.table, stretch=1)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(list_box)
        splitter.addWidget(details)
        splitter.setChildrenCollapsible(False)
        splitter.setSizes([300, 420])
        layout.addWidget(splitter, stretch=1)

        self.reload()

    # --- Построение ------------------------------------------------------------------

    def _build_header(self) -> QHBoxLayout:
        header = QHBoxLayout()
        left = QVBoxLayout()
        left.setSpacing(6)
        kicker = CapsLabel("Раздел 03 — История", muted=False)
        kicker.setObjectName("kicker")
        title = QLabel("История проверок")
        title.setObjectName("pageTitle")
        title.setFont(theme.serif(34))
        if self.session_mode:
            text = (
                "Портативный режим: история хранится только до закрытия программы. "
                "Чтобы история и шаблоны сохранялись, установите программу."
            )
        else:
            text = (
                "Все выполненные проверки сохраняются автоматически. Выберите запись, "
                "чтобы снова посмотреть найденные ошибки, не проверяя документ повторно."
            )
        subtitle = QLabel(text)
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        for widget in (kicker, title, subtitle):
            left.addWidget(widget)
        header.addLayout(left, stretch=1)
        header.addWidget(GeometricMark(QSize(120, 76)), alignment=Qt.AlignmentFlag.AlignBottom)
        return header

    def _build_toolbar(self) -> QHBoxLayout:
        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Поиск по имени файла или шаблону")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setMinimumWidth(340)
        self.search_edit.setMaximumWidth(420)
        self.search_edit.textChanged.connect(lambda _text: self.reload())
        bar.addWidget(self.search_edit)
        self.count_indicator = StatusIndicator()
        bar.addWidget(self.count_indicator)
        bar.addStretch(1)
        self.delete_button = QPushButton("Удалить запись")
        self.delete_button.setObjectName("secondaryButton")
        self.delete_button.clicked.connect(self.delete_selected)
        self.clear_button = QPushButton("Очистить историю")
        self.clear_button.setObjectName("dangerButton")
        self.clear_button.clicked.connect(self.clear_history)
        bar.addWidget(self.delete_button)
        bar.addWidget(self.clear_button)
        return bar

    # --- Данные ---------------------------------------------------------------------

    def reload(self, select_id: int | None = None) -> None:
        selected = self.selected_entry()
        keep_id = select_id if select_id is not None else (selected.id if selected else None)
        entries = self.store.entries(self.search_edit.text())
        self.model.set_entries(entries)
        total = self.store.count()
        if total == 0:
            self.count_indicator.set_status("История пуста", "neutral")
        else:
            word = _plural(total, "проверка", "проверки", "проверок")
            shown = f"{len(entries)} из {total} {word}" if len(entries) != total else f"{total} {word}"
            self.count_indicator.set_status(shown, "neutral")
        self.clear_button.setEnabled(total > 0)

        row = next((i for i, e in enumerate(entries) if e.id == keep_id), 0 if entries else -1)
        if row >= 0:
            self.table.selectRow(row)
        self._show_entry(self.model.entry_at(row))

    def add_report(self, report: CheckReport) -> None:
        """Сохранить завершённую проверку (вызывается со страницы «Проверка»)."""
        try:
            entry_id = self.store.add(report)
        except HistoryError as error:
            self.status_message.emit(str(error))
            return
        self.search_edit.blockSignals(True)
        self.search_edit.clear()
        self.search_edit.blockSignals(False)
        self.reload(select_id=entry_id)

    def selected_entry(self) -> HistoryEntry | None:
        index = self.table.currentIndex() if hasattr(self, "table") else QModelIndex()
        return self.model.entry_at(index.row()) if index.isValid() else None

    def _on_row_changed(self, current: QModelIndex, _previous: QModelIndex) -> None:
        self._show_entry(self.model.entry_at(current.row()) if current.isValid() else None)

    def _show_entry(self, entry: HistoryEntry | None) -> None:
        self.delete_button.setEnabled(entry is not None)
        if entry is None:
            self.current_report = None
            self.summary_label.setText("")
            empty = "История пуста. Выполните проверку документа — она появится здесь." if not self.store.count() \
                else "Нет записей, подходящих под условие поиска."
            self.issues_panel.set_issues([], empty)
            return
        report = self.store.get_report(entry.id)
        self.current_report = report
        if report is None:
            self.summary_label.setText("")
            self.issues_panel.set_issues([], "Не удалось прочитать результаты этой проверки.", "error")
            return
        demo = " (демонстрационный)" if report.standard_is_demo else ""
        self.summary_label.setText(
            f"{report.file_path}\nШаблон: {report.standard_name}{demo} · "
            f"{report.checked_at:%d.%m.%Y в %H:%M} · ошибок {report.errors_count}, "
            f"предупреждений {report.warnings_count}, проверено элементов {report.stats.elements_checked}"
        )
        self.issues_panel.set_issues(
            report.issues, "Ошибок и предупреждений не найдено — документ соответствовал требованиям.", "success"
        )

    # --- Действия -------------------------------------------------------------------

    def delete_selected(self) -> None:
        entry = self.selected_entry()
        if entry is None:
            return
        row = self.table.currentIndex().row()
        self.store.delete(entry.id)
        next_entry = self.model.entry_at(row + 1) or self.model.entry_at(row - 1)
        self.reload(select_id=next_entry.id if next_entry else None)
        self.status_message.emit(f"Запись о проверке «{entry.file_name}» удалена")

    def clear_history(self, confirm: bool = True) -> None:
        total = self.store.count()
        if total == 0:
            return
        if confirm:
            buttons = QMessageBox.StandardButton
            answer = QMessageBox.question(
                self,
                "Очистить историю",
                f"Удалить все записи истории ({total})? Это действие нельзя отменить.",
                buttons.Yes | buttons.Cancel,
                buttons.Cancel,
            )
            if answer != buttons.Yes:
                return
        self.store.clear()
        self.search_edit.clear()
        self.reload()
        self.status_message.emit("История проверок очищена")
