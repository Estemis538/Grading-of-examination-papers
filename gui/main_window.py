"""Главное окно: боковая навигация и страницы."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent, QFont
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from config.loader import StandardConfig
from config.template_store import TemplateInfo, TemplateStore
from gui import theme
from database.history import HistoryStore
from gui.pages.check_page import CheckPage
from gui.pages.history_page import HistoryPage
from gui.pages.requirements_page import RequirementsPage
from gui.widgets.decor import CapsLabel, ThinRule
from gui.widgets.navigation import Navigation
from utils.paths import builtin_templates_dir, default_standard_path, history_db_path, is_session_mode, user_data_dir

APP_TITLE = "Проверка оформления работ"
APP_VERSION = "0.5"
APP_PUBLISHER = "ESKA"


def create_template_store() -> TemplateStore:
    return TemplateStore(
        builtin_templates_dir(),
        user_data_dir(),
        default_id=f"builtin:{default_standard_path().name}",
    )


class _BrandMark(QWidget):
    """Знак приложения: квадрат-акцент и название в две строки."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 0, 16, 0)
        layout.setSpacing(12)
        square = QFrame()
        square.setObjectName("brandSquare")
        square.setFixedSize(14, 14)
        layout.addWidget(square, alignment=Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(0)
        name = QLabel("Нормоконтроль")
        name.setObjectName("brandName")
        name.setFont(theme.serif(21, QFont.Weight.DemiBold))
        sub = CapsLabel("DOCX · PDF · ODT")
        text.addWidget(name)
        text.addWidget(sub)
        layout.addLayout(text, stretch=1)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_TITLE + (" — портативный режим" if is_session_mode() else ""))
        self.resize(1320, 860)
        self.setMinimumSize(1080, 700)

        self.template_store = create_template_store()
        active_id, standard, config_error = self.template_store.load_active()

        self.check_page = CheckPage(standard, config_error)
        self.requirements_page = RequirementsPage(self.template_store, active_id)
        self.session_mode = is_session_mode()
        self.history_store = HistoryStore(history_db_path())
        self.history_page = HistoryPage(self.history_store, self.session_mode)

        self.pages = QStackedWidget()
        self.navigation = Navigation()
        self.navigation.currentRowChanged.connect(self.pages.setCurrentIndex)
        self._add_page("Проверка", "загрузка и анализ документа", self.check_page)
        self._add_page("Требования", "шаблоны и параметры", self.requirements_page)
        self._add_page("История", "выполненные проверки", self.history_page)

        central = QWidget()
        central_layout = QHBoxLayout(central)
        central_layout.setContentsMargins(0, 0, 0, 0)
        central_layout.setSpacing(0)
        central_layout.addWidget(self._build_sidebar(standard))
        central_layout.addWidget(self.pages, stretch=1)
        self.setCentralWidget(central)

        self.check_page.status_message.connect(self._show_status)
        self.requirements_page.status_message.connect(self._show_status)
        self.history_page.status_message.connect(self._show_status)
        self.check_page.report_ready.connect(self.history_page.add_report)
        self.requirements_page.standard_changed.connect(self._on_standard_changed)
        self.navigation.setCurrentRow(0)
        self.statusBar().showMessage("Готово к работе")

    def _build_sidebar(self, standard: StandardConfig | None) -> QWidget:
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(248)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(0, 30, 0, 22)
        layout.setSpacing(0)

        layout.addWidget(_BrandMark())
        layout.addSpacing(30)
        section_caption = CapsLabel("Разделы")
        section_caption.setContentsMargins(20, 0, 0, 8)
        layout.addWidget(section_caption)
        layout.addWidget(self.navigation)
        layout.addStretch(1)

        footer = QWidget()
        footer_layout = QVBoxLayout(footer)
        footer_layout.setContentsMargins(20, 0, 20, 0)
        footer_layout.setSpacing(6)
        footer_layout.addWidget(ThinRule())
        footer_layout.addSpacing(8)
        footer_layout.addWidget(CapsLabel("Активный шаблон"))
        self.sidebar_standard = QLabel()
        self.sidebar_standard.setObjectName("sidebarStandard")
        self.sidebar_standard.setWordWrap(True)
        footer_layout.addWidget(self.sidebar_standard)
        self.sidebar_standard_meta = QLabel()
        self.sidebar_standard_meta.setObjectName("hintText")
        footer_layout.addWidget(self.sidebar_standard_meta)
        self._update_sidebar_standard(standard, self.requirements_page.active_info())
        footer_layout.addSpacing(14)
        if self.session_mode:
            mode = QLabel("Портативный режим: данные удаляются при закрытии")
            mode.setObjectName("hintText")
            mode.setWordWrap(True)
            footer_layout.addWidget(mode)
            footer_layout.addSpacing(6)
        app_version = QLabel(f"Версия {APP_VERSION} · {APP_PUBLISHER}")
        app_version.setObjectName("hintText")
        footer_layout.addWidget(app_version)
        layout.addWidget(footer)
        return sidebar

    def _update_sidebar_standard(self, standard: StandardConfig | None, info: TemplateInfo | None = None) -> None:
        if standard is None:
            self.sidebar_standard.setText("Не загружен")
            self.sidebar_standard_meta.setText("")
            return
        self.sidebar_standard.setText(standard.info.name)
        builtin = info.builtin if info else True
        meta = "встроенный" if builtin else "свой"
        if standard.info.is_demo:
            meta += " · демо"
        self.sidebar_standard_meta.setText(meta)

    def _on_standard_changed(self, standard: StandardConfig, info: TemplateInfo | None) -> None:
        self.check_page.set_standard(standard)
        self._update_sidebar_standard(standard, info)

    def _show_status(self, text: str) -> None:
        self.statusBar().showMessage(text, 10_000)

    def _add_page(self, title: str, caption: str, page: QWidget) -> None:
        self.navigation.add_item(title, caption)
        self.pages.addWidget(page)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self.requirements_page.has_unsaved_changes():
            buttons = QMessageBox.StandardButton
            answer = QMessageBox.question(
                self, "Несохранённые изменения",
                "В шаблоне требований есть несохранённые изменения. Закрыть программу без сохранения?",
                buttons.Discard | buttons.Cancel,
            )
            if answer != buttons.Discard:
                event.ignore()
                return
        self.check_page.shutdown()
        super().closeEvent(event)
