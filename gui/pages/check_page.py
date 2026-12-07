"""Страница «Проверка»: выбор файла, запуск проверки, результаты.

Композиция (сверху вниз):
    шапка раздела — подпись «01 — …», крупный заголовок, описание, знак;
    01 Документ  — выбранный файл, статус, кнопки, ход проверки;
    02 Сводка    — показатели и статус проверки;
    03 Результаты — вкладки с таблицами ошибок, предупреждений и примечаниями.
"""

from __future__ import annotations

import os
from html import escape
from pathlib import Path

from PySide6.QtCore import QSettings, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QDragEnterEvent, QDropEvent, QFont
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QSizePolicy,
    QPushButton,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from config.loader import StandardConfig
from core.checker import DocumentChecker
from core.document_loader import DocumentLoadError, validate_document_file
from core.fixer import DocumentFixer, FixResult, default_output_path
from core.formats import FILE_DIALOG_FILTER, Pipeline
from core.models import CheckReport
from reports.pdf_report import build_pdf_report
from gui import theme
from gui.check_worker import CheckRunner
from gui.widgets.decor import CapsLabel, FileGlyph, GeometricMark, SectionHeader, StatusIndicator, ThinRule
from gui.widgets.issues_panel import IssuesPanel
from gui.widgets.stats_panel import StatsPanel

_LAST_DIR_KEY = "check/last_directory"
FIX_BUTTON_TEXT = "Сделать правильный файл"

# Соответствие состояний файла видам статуса дизайн-системы.
_FILE_STATUS_KIND = {"ok": "success", "error": "error", "progress": "progress", "": "neutral"}


class CheckPage(QWidget):
    report_ready = Signal(object)   # CheckReport — для истории и экспорта
    status_message = Signal(str)

    def __init__(self, standard: StandardConfig | None, config_error: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("page")
        self.setAcceptDrops(True)
        self._standard = standard
        self._checker = DocumentChecker(standard) if standard else None
        self._file_path: Path | None = None
        self._file_valid = False
        self._report: CheckReport | None = None
        self._runner = CheckRunner(self)
        self._fixing = False
        self.last_fix: FixResult | None = None
        self.show_fix_dialog = True  # в тестах отключается
        self._runner.progress.connect(self._on_progress)
        self._runner.finished.connect(self._on_finished)
        self._runner.failed.connect(self._on_failed)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 28, 40, 24)
        layout.setSpacing(0)

        layout.addLayout(self._build_header(standard))
        layout.addSpacing(16)
        layout.addWidget(ThinRule())

        self.banner = QLabel()
        self.banner.setObjectName("notice")
        self.banner.setWordWrap(True)
        self.banner.setTextFormat(Qt.TextFormat.RichText)
        self._update_banner(standard, config_error)
        layout.addSpacing(12)
        layout.addWidget(self.banner)
        layout.addSpacing(18)

        layout.addWidget(SectionHeader("01", "Документ", "Файл не изменяется при проверке"))
        layout.addSpacing(10)
        layout.addWidget(self._build_file_panel())
        layout.addSpacing(22)

        self.summary_header = SectionHeader("02", "Сводка")
        layout.addWidget(self.summary_header)
        layout.addSpacing(10)
        self.stats = StatsPanel()
        layout.addWidget(self.stats)
        layout.addSpacing(22)

        layout.addWidget(SectionHeader("03", "Результаты", "Выберите строку, чтобы увидеть подробности"))
        layout.addSpacing(8)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("resultTabs")
        self.tabs.setDocumentMode(True)
        self.errors_panel = IssuesPanel(show_kind=False)
        self.warnings_panel = IssuesPanel(show_kind=True)
        self.notes_view = QTextBrowser()
        self.notes_view.setObjectName("notesView")
        self.tabs.addTab(self.errors_panel, "Ошибки")
        self.tabs.addTab(self.warnings_panel, "Предупреждения")
        self.tabs.addTab(self.notes_view, "Примечания")
        layout.addWidget(self.tabs, stretch=1)

        self._clear_results()
        self._set_file_status("Ожидается выбор файла", "")
        self._update_buttons()

    # --- Построение интерфейса ---------------------------------------------------

    def _build_header(self, standard: StandardConfig | None) -> QHBoxLayout:
        header = QHBoxLayout()
        header.setSpacing(24)

        left = QVBoxLayout()
        left.setSpacing(6)
        kicker = CapsLabel("Раздел 01 — Нормоконтроль", muted=False)
        kicker.setObjectName("kicker")
        title = QLabel("Проверка оформления")
        title.setObjectName("pageTitle")
        title.setFont(theme.serif(34, QFont.Weight.Normal))
        subtitle = QLabel(
            "Загрузите курсовую или дипломную работу (DOCX, DOC, ODT, RTF или PDF) — программа сверит поля, шрифты, "
            "интервалы, отступы, заголовки и структуру с требованиями стандарта."
        )
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        for widget in (kicker, title, subtitle):
            left.addWidget(widget)
        header.addLayout(left, stretch=1)

        right = QHBoxLayout()
        right.setSpacing(18)
        right.addWidget(GeometricMark(QSize(120, 76)), alignment=Qt.AlignmentFlag.AlignBottom)
        standard_box = QVBoxLayout()
        standard_box.setSpacing(4)
        standard_box.addStretch(1)
        standard_box.addWidget(CapsLabel("Шаблон требований"))
        self.standard_name_label = QLabel(standard.info.name if standard else "не загружен")
        self.standard_name_label.setObjectName("standardName")
        standard_box.addWidget(self.standard_name_label)
        self.demo_tag = QLabel("ДЕМО · примерные значения")
        self.demo_tag.setObjectName("demoTag")
        self.demo_tag.setVisible(bool(standard and standard.info.is_demo))
        standard_box.addWidget(self.demo_tag, alignment=Qt.AlignmentFlag.AlignLeft)
        right.addLayout(standard_box)
        header.addLayout(right)
        return header

    def _build_file_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("panel")
        outer = QVBoxLayout(panel)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        row = QHBoxLayout()
        row.setContentsMargins(20, 16, 20, 16)
        row.setSpacing(18)
        self.file_glyph = FileGlyph()
        row.addWidget(self.file_glyph, alignment=Qt.AlignmentFlag.AlignTop)

        text_column = QVBoxLayout()
        text_column.setSpacing(3)
        self.file_name_label = QLabel("Файл не выбран")
        self.file_name_label.setObjectName("fileName")
        self.file_path_label = QLabel("Нажмите «Выбрать файл» или перетащите документ (.docx, .doc, .odt, .rtf, .pdf) в окно программы.")
        self.file_path_label.setObjectName("filePath")
        self.file_path_label.setWordWrap(True)
        self.file_path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.file_status_label = StatusIndicator()
        text_column.addWidget(self.file_name_label)
        text_column.addWidget(self.file_path_label)
        text_column.addSpacing(6)
        text_column.addWidget(self.file_status_label)
        row.addLayout(text_column, stretch=1)

        self.choose_button = QPushButton("Выбрать файл…")
        self.choose_button.setObjectName("secondaryButton")
        self.choose_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.choose_button.clicked.connect(self.choose_file)
        self.check_button = QPushButton("Проверить")
        self.check_button.setObjectName("secondaryButton")
        self.check_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.check_button.clicked.connect(self.start_check)
        self.fix_button = QPushButton(FIX_BUTTON_TEXT)
        self.fix_button.setObjectName("primaryButton")
        self.fix_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fix_button.setToolTip(
            "Создать рядом с документом новый файл «… (исправлено).docx», оформленный по требованиям "
            "выбранного шаблона: поля, шрифт, интервалы, отступы, заголовки, нумерация страниц, "
            "недостающие разделы. Исходный файл не изменяется."
        )
        self.fix_button.clicked.connect(lambda: self.fix_document())
        self.pdf_button = QPushButton("PDF-отчёт…")
        self.pdf_button.setObjectName("secondaryButton")
        self.pdf_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pdf_button.setToolTip("Сохранить результаты проверки в PDF-файл.")
        self.pdf_button.clicked.connect(lambda: self.export_pdf())
        # Кнопки не сжимаются до обрезанного текста; длинное имя файла сворачивается само.
        for button in (self.choose_button, self.check_button, self.fix_button, self.pdf_button):
            button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            button.setMinimumWidth(button.sizeHint().width() + 24)
        self.fix_button.setMinimumWidth(self.fix_button.fontMetrics().horizontalAdvance("Создание файла…") + 56)
        self.file_name_label.setWordWrap(True)
        row.addWidget(self.choose_button, alignment=Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.pdf_button, alignment=Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.check_button, alignment=Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.fix_button, alignment=Qt.AlignmentFlag.AlignVCenter)
        outer.addLayout(row)

        progress_row = QHBoxLayout()
        progress_row.setContentsMargins(20, 0, 20, 12)
        progress_row.setSpacing(12)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(2)
        self.progress_label = QLabel()
        self.progress_label.setObjectName("hintText")
        progress_row.addWidget(self.progress_bar, stretch=1)
        progress_row.addWidget(self.progress_label)
        self._progress_row = QWidget()
        self._progress_row.setLayout(progress_row)
        outer.addWidget(self._progress_row)
        self._set_progress_visible(False)
        return panel

    def _update_banner(self, standard: StandardConfig | None, config_error: str = "") -> None:
        if standard is None:
            self._set_banner(
                f"<b>Требования не загружены.</b> {escape(config_error)} Выберите шаблон в разделе «Требования».",
                "error",
            )
        elif config_error:
            self._set_banner(f"<b>Внимание.</b> {escape(config_error)}", "error")
        elif standard.info.is_demo:
            self._set_banner(
                f"<b>Шаблон «{escape(standard.info.name)}» содержит демонстрационные значения.</b> "
                "Сверьте их с методическими указаниями или создайте свой шаблон в разделе «Требования».",
                "demo",
            )
        else:
            self.banner.hide()

    def set_standard(self, standard: StandardConfig) -> None:
        """Применить другой шаблон требований. Прежние результаты сбрасываются: они получены по другим правилам."""
        if self._runner.is_running:
            self._runner.wait()
        had_report = self._report is not None
        self._standard = standard
        self._checker = DocumentChecker(standard)
        self.standard_name_label.setText(standard.info.name)
        self.demo_tag.setVisible(standard.info.is_demo)
        self._update_banner(standard)
        if had_report:
            self._clear_results()
            self._set_file_status("Шаблон требований изменён — запустите проверку заново", "ok")
        self._update_buttons()

    def _set_banner(self, html: str, state: str) -> None:
        self.banner.setText(f"<span style='color:{theme.ACCENT}'>■</span>&nbsp;&nbsp;{html}")
        self.banner.setProperty("state", state)
        self.banner.style().unpolish(self.banner)
        self.banner.style().polish(self.banner)
        self.banner.show()

    def _set_file_status(self, text: str, state: str) -> None:
        self.file_status_label.set_status(text, _FILE_STATUS_KIND.get(state, "neutral"))
        self.file_status_label.setVisible(bool(text))
        self.file_glyph.set_active(state == "ok" or (state == "progress" and self._file_valid))

    def _set_progress_visible(self, visible: bool) -> None:
        self._progress_row.setVisible(visible)

    # --- Выбор файла -----------------------------------------------------------

    def choose_file(self) -> None:
        settings = QSettings()
        start_dir = settings.value(_LAST_DIR_KEY, str(Path.home()))
        path, _ = QFileDialog.getOpenFileName(
            self, "Выберите документ", start_dir, FILE_DIALOG_FILTER
        )
        if path:
            settings.setValue(_LAST_DIR_KEY, str(Path(path).parent))
            self.set_file(Path(path))

    def set_file(self, path: Path) -> None:
        """Выбрать файл и сразу проверить, можно ли его открыть."""
        path = path.expanduser().absolute()
        self._file_path = path
        self.file_name_label.setText(path.name)
        self.file_path_label.setText(str(path))
        self._clear_results()
        try:
            fmt = validate_document_file(path)
        except DocumentLoadError as error:
            self._file_valid = False
            self._set_file_status(str(error), "error")
            self.status_message.emit("Файл не может быть проверен")
        else:
            self._file_valid = True
            if fmt.pipeline is Pipeline.PDF:
                ready = "PDF готов к проверке (параметры оцениваются по положению текста)"
            elif fmt.pipeline is Pipeline.CONVERT:
                ready = f"Файл готов к проверке ({fmt.label}: будет преобразован в DOCX через LibreOffice)"
            else:
                ready = "Файл готов к проверке"
            self._set_file_status(ready, "ok")
            self.status_message.emit(f"Выбран файл: {path.name}")
        self._update_buttons()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile() and not self._runner.is_running:
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        self.set_file(Path(event.mimeData().urls()[0].toLocalFile()))
        event.acceptProposedAction()

    # --- Проверка ---------------------------------------------------------------

    def _update_buttons(self) -> None:
        running = self._runner.is_running
        self.choose_button.setEnabled(not running)
        self.check_button.setEnabled(
            not running and self._checker is not None and self._file_path is not None and self._file_valid
        )
        self.check_button.setText("Проверка…" if running else "Проверить")
        self.fix_button.setEnabled(not running and self.can_fix)
        self.pdf_button.setEnabled(not running and self._report is not None)
        self.fix_button.setText("Создание файла…" if running and self._fixing else FIX_BUTTON_TEXT)

    @property
    def can_fix(self) -> bool:
        """Выбран документ, который можно исправить (не PDF), и задан шаблон требований."""
        return (
            self._standard is not None
            and self._file_path is not None
            and self._file_valid
            and self._file_path.suffix.lower() != ".pdf"
        )

    def fix_document(self, output: Path | None = None) -> None:
        """Создать правильный файл рядом с исходным (или в output).

        Если в папку исходного файла записать нельзя — спросить, куда сохранить.
        """
        if not self.can_fix or self._runner.is_running:
            return
        source = self._file_path
        if output is None and os.access(source.parent, os.W_OK):
            output = default_output_path(source)
        if output is None:
            chosen, _ = QFileDialog.getSaveFileName(
                self, "Сохранить исправленную копию", str(default_output_path(source)), "Документ Word (*.docx)"
            )
            if not chosen:
                return
            output = Path(chosen)
        if output.suffix.lower() != ".docx":
            output = output.with_suffix(".docx")
        if output.resolve() == source.resolve():
            QMessageBox.warning(
                self, "Нельзя перезаписать исходный файл",
                "Исправленная копия сохраняется отдельным файлом. Выберите другое имя.",
            )
            return
        fixer = DocumentFixer(self._standard)
        self._fixing = True
        self._set_file_status("Исправление документа…", "progress")
        self._set_progress_visible(True)
        self._on_progress(0, "Подготовка…")
        self._runner.start_task(lambda progress: fixer.fix(source, output, progress=progress), source)
        self._update_buttons()
        self.status_message.emit(f"Исправление документа {source.name}…")

    def start_check(self) -> None:
        if self._checker is None or self._file_path is None or self._runner.is_running:
            return
        self._clear_results()
        self._set_file_status("Идёт проверка документа…", "progress")
        self._set_progress_visible(True)
        self._on_progress(0, "Подготовка…")
        self._runner.start(self._checker, self._file_path)
        self._update_buttons()
        self.status_message.emit(f"Проверка документа {self._file_path.name}…")

    def _on_progress(self, percent: int, stage: str) -> None:
        self.progress_bar.setValue(percent)
        self.progress_label.setText(f"{stage}  {percent}%")

    def _on_finished(self, result: CheckReport | FixResult) -> None:
        self._fixing = False
        if isinstance(result, FixResult):
            self._on_fixed(result)
            return
        report = result
        self._set_progress_visible(False)
        self._update_buttons()
        self._set_file_status("Проверка завершена", "ok")
        self.show_report(report)
        self.status_message.emit(
            f"Проверка завершена: ошибок — {report.errors_count}, предупреждений — {report.warnings_count}"
        )
        self.report_ready.emit(report)

    def _on_fixed(self, result: FixResult) -> None:
        self._set_progress_visible(False)
        self.last_fix = result
        after = result.after
        # Дальше работаем с исправленной копией: результаты на экране — её проверка.
        self._file_path = result.output_path
        self.file_name_label.setText(result.output_path.name)
        self.file_path_label.setText(str(result.output_path))
        self._set_file_status(
            f"Правильный файл создан. Ошибок: {result.before.errors_count} → {after.errors_count}", "ok"
        )
        self.show_report(after)
        self._update_buttons()
        self.status_message.emit(f"Сохранено: {result.output_path.name}")
        self.report_ready.emit(after)

        actions = "".join(f"<li>{escape(a)}</li>" for a in result.actions) or "<li>изменений не потребовалось</li>"
        remaining = (
            f"<p>Осталось ошибок: <b>{after.errors_count}</b> — их нужно исправить вручную. "
            "Подробности — на вкладке «Ошибки».</p>"
            if after.errors_count else "<p><b>Ошибок оформления не осталось.</b></p>"
        )
        if result.todo:
            remaining += "<p>Доделайте сами:</p><ul>" + "".join(f"<li>{escape(t)}</li>" for t in result.todo) + "</ul>"
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle("Правильный файл создан")
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText(
            f"<p>Создан файл: <b>{escape(result.output_path.name)}</b><br>"
            f"Папка: {escape(str(result.output_path.parent))}<br>"
            f"Исходный файл не изменён.</p>"
            f"<p>Ошибок было: <b>{result.before.errors_count}</b>, стало: <b>{after.errors_count}</b>; "
            f"предупреждений: {result.before.warnings_count} → {after.warnings_count}.</p>"
            f"<p>Что сделано:</p><ul>{actions}</ul>{remaining}"
        )
        open_button = box.addButton("Открыть документ", QMessageBox.ButtonRole.ActionRole)
        folder_button = box.addButton("Открыть папку", QMessageBox.ButtonRole.ActionRole)
        box.addButton("Закрыть", QMessageBox.ButtonRole.RejectRole)
        if self.show_fix_dialog:
            box.exec()
            if box.clickedButton() is open_button:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(result.output_path)))
            elif box.clickedButton() is folder_button:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(result.output_path.parent)))

    def _on_failed(self, title: str, message: str) -> None:
        self._fixing = False
        self._set_progress_visible(False)
        self._update_buttons()
        self._set_file_status(message, "error")
        self.status_message.emit(title)
        QMessageBox.warning(self, title, message)

    # --- Результаты -------------------------------------------------------------

    @property
    def report(self) -> CheckReport | None:
        return self._report

    def export_pdf(self, output: Path | None = None) -> Path | None:
        """Сохранить текущий отчёт в PDF. Без аргумента спрашивает, куда сохранить."""
        report = self._report
        if report is None:
            return None
        if output is None:
            default = report.file_path.with_name(f"{report.file_path.stem} (отчёт).pdf")
            chosen, _ = QFileDialog.getSaveFileName(self, "Сохранить PDF-отчёт", str(default), "PDF (*.pdf)")
            if not chosen:
                return None
            output = Path(chosen)
        if output.suffix.lower() != ".pdf":
            output = output.with_suffix(".pdf")
        try:
            build_pdf_report(report, output)
        except OSError as error:
            QMessageBox.warning(self, "Не удалось сохранить отчёт", str(error))
            return None
        self.status_message.emit(f"PDF-отчёт сохранён: {output}")
        return output

    def _clear_results(self) -> None:
        self._report = None
        self.stats.clear()
        self.summary_header.set_note("")
        self.errors_panel.set_issues([], "Проверка ещё не выполнялась.\nВыберите документ и нажмите «Проверить».")
        self.warnings_panel.set_issues([], "Проверка ещё не выполнялась.")
        self.notes_view.clear()
        self._update_tab_titles(None)

    def _update_tab_titles(self, report: CheckReport | None) -> None:
        if report is None:
            titles = ("Ошибки", "Предупреждения", "Примечания")
        else:
            titles = (
                f"Ошибки ({report.errors_count})",
                f"Предупреждения ({report.warnings_count})",
                f"Примечания ({len(report.notes)})",
            )
        for index, title in enumerate(titles):
            self.tabs.setTabText(index, title)

    def show_report(self, report: CheckReport) -> None:
        self._report = report
        self.stats.show_report(report)
        self.summary_header.set_note(report.file_name)
        self.errors_panel.set_issues(
            report.errors, "Ошибок не найдено.\nОформление соответствует проверяемым требованиям.", "good"
        )
        self.warnings_panel.set_issues(report.warnings, "Предупреждений нет.", "good")
        self.notes_view.setHtml(
            "".join(
                f"<p style='margin:0 0 10px 0'><span style='color:{theme.TEXT_FAINT}'>{i:02d}</span>"
                f"&nbsp;&nbsp;&nbsp;{escape(note)}</p>"
                for i, note in enumerate(report.notes, start=1)
            )
        )
        self._update_tab_titles(report)
        self.tabs.setCurrentIndex(0 if report.errors else 1 if report.warnings else 0)
        self._update_buttons()

    def shutdown(self) -> None:
        """Вызывается при закрытии окна: дождаться завершения фоновой проверки."""
        self._runner.wait()
