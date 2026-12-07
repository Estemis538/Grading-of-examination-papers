"""Тесты графического интерфейса (без вывода на экран)."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from gui.main_window import MainWindow


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setOrganizationName("DocxCheckerTests")
    return application


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    # Отдельная папка данных: активный шаблон и свои шаблоны не переходят между тестами.
    monkeypatch.setenv("DOCX_CHECKER_DATA_DIR", str(tmp_path))
    main_window = MainWindow()
    yield main_window
    # Несохранённые правки вызвали бы диалог подтверждения при закрытии.
    main_window.requirements_page.revert_changes()
    main_window.close()


def _run_check(app, page, path) -> None:
    page.set_file(path)
    assert page.check_button.isEnabled()
    loop = QEventLoop()
    page.report_ready.connect(loop.quit)
    page._runner.failed.connect(lambda *_: loop.quit())
    QTimer.singleShot(15_000, loop.quit)
    page.check_button.click()
    assert not page.check_button.isEnabled(), "во время проверки кнопка должна быть недоступна"
    loop.exec()
    app.processEvents()


def test_check_button_disabled_until_file_selected(window):
    assert not window.check_page.check_button.isEnabled()
    assert window.check_page.choose_button.isEnabled()


def test_check_runs_in_background_and_shows_results(app, window, fixture_files):
    page = window.check_page
    _run_check(app, page, fixture_files["05_multiple_violations.docx"])
    report = page.report
    assert report is not None and report.errors_count > 0
    assert page.errors_panel.model.rowCount() == report.errors_count
    assert page.warnings_panel.model.rowCount() == report.warnings_count
    assert page.stats.errors_card.value_label.text() == str(report.errors_count)
    assert page.tabs.tabText(0) == f"Ошибки ({report.errors_count})"
    assert page.check_button.isEnabled()


def test_correct_document_shows_empty_state(app, window, fixture_files):
    page = window.check_page
    _run_check(app, page, fixture_files["01_correct.docx"])
    assert page.report.errors_count == 0
    assert page.errors_panel.stack.currentIndex() == 0
    assert "не найдено" in page.errors_panel.empty_label.text()


def test_invalid_file_is_rejected_before_check(window, fixture_files):
    page = window.check_page
    page.set_file(fixture_files["old_word_format.docx"])
    assert not page.check_button.isEnabled()
    assert ".doc" in page.file_status_label.text()


def test_new_file_clears_previous_results(app, window, fixture_files):
    page = window.check_page
    _run_check(app, page, fixture_files["02_wrong_font_size.docx"])
    assert page.report is not None
    page.set_file(fixture_files["01_correct.docx"])
    assert page.report is None
    assert page.errors_panel.model.rowCount() == 0


def test_requirements_page_is_reachable(window):
    window.navigation.setCurrentRow(1)
    assert window.pages.currentWidget() is window.requirements_page


# --- Шаблоны требований -------------------------------------------------------------


def test_clicking_template_applies_it_to_check(app, window, fixture_files):
    page = window.requirements_page
    thesis = next(card for card in page.template_list.cards if card.info.name == "Дипломная работа")
    thesis.click()
    app.processEvents()
    assert window.check_page.standard_name_label.text() == "Дипломная работа"
    assert window.sidebar_standard.text() == "Дипломная работа"
    _run_check(app, window.check_page, fixture_files["01_correct.docx"])
    # В шаблоне дипломной работы обязательна «Аннотация» — в тестовом документе её нет.
    assert any("Аннотация" in issue.message for issue in window.check_page.report.errors)


def test_active_template_is_remembered(app, window, tmp_path):
    window.requirements_page.activate_template("builtin:05_essay.json")
    second = MainWindow()
    try:
        assert second.check_page.standard_name_label.text() == "Реферат"
    finally:
        second.close()


def test_builtin_template_cannot_be_saved_in_place(app, window):
    page = window.requirements_page
    page.editor.body_sizes.setText("12")
    page.editor.body_sizes.textEdited.emit("12")
    assert page.editor.is_modified()
    assert not page.save_button.isEnabled()
    assert page.save_as_button.isEnabled()
    assert not page.delete_button.isEnabled()


def test_user_template_edit_save_and_apply(app, window):
    page = window.requirements_page
    template_id = page.store.create_from(page.active_id, "Шаблон кафедры")
    page.reload_templates()
    page.activate_template(template_id)
    assert page.delete_button.isEnabled()

    page.editor.body_sizes.setText("13")
    page.editor.body_sizes.textEdited.emit("13")
    assert page.save_button.isEnabled()
    assert page.save_changes()
    assert page.store.load(template_id).body_text.font_sizes_pt == (13.0,)
    assert window.check_page._standard.body_text.font_sizes_pt == (13.0,)
    assert not page.editor.is_modified()


def test_invalid_editor_value_is_reported_not_saved(app, window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    page = window.requirements_page
    template_id = page.store.create_from(page.active_id, "Проверка ввода")
    page.reload_templates()
    page.activate_template(template_id)
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: shown.append(args[2]))
    page.editor.body_sizes.setText("четырнадцать")
    page.editor.body_sizes.textEdited.emit("x")
    assert not page.save_changes()
    assert shown and "не является числом" in shown[0]
    assert page.store.load(template_id).body_text.font_sizes_pt == (14.0,)


def test_editor_round_trip_keeps_every_value(app, window):
    from config.loader import parse_standard, standard_to_dict

    page = window.requirements_page
    for info in page.templates:
        config = page.store.load(info.template_id)
        page.editor.load(config)
        rebuilt = parse_standard(page.editor.to_dict(), config.source_path)
        assert standard_to_dict(rebuilt) == standard_to_dict(config), info.name


# --- Другие форматы ----------------------------------------------------------------------


def test_pdf_is_checked_from_gui(app, window, pdf_files):
    page = window.check_page
    page.set_file(pdf_files["pdf_no_page_numbers.pdf"])
    assert "PDF" in page.file_status_label.text()
    _run_check(app, page, pdf_files["pdf_no_page_numbers.pdf"])
    report = page.report
    assert report is not None and report.stats.pages == 7
    assert any(issue.rule_id == "page_numbering" for issue in report.errors)
    assert "страниц 7" in page.stats.details_label.text()


def test_ooxml_variant_is_checked_from_gui(app, window, format_files):
    page = window.check_page
    _run_check(app, page, format_files["05_multiple_violations.dotx"])
    assert page.report is not None and page.report.errors_count > 0


def test_unsupported_format_is_rejected_in_gui(window, format_files):
    page = window.check_page
    page.set_file(format_files["notes.txt"])
    assert not page.check_button.isEnabled()
    assert "Поддерживаются" in page.file_status_label.text()


# --- История ------------------------------------------------------------------------------


def test_check_is_saved_to_history_and_can_be_cleared(app, window, fixture_files):
    history = window.history_page
    assert history.model.rowCount() == 0
    _run_check(app, window.check_page, fixture_files["05_multiple_violations.docx"])
    _run_check(app, window.check_page, fixture_files["01_correct.docx"])
    assert history.model.rowCount() == 2
    assert history.model.entry_at(0).file_name == "01_correct.docx"      # последняя проверка сверху
    history.table.selectRow(1)
    assert history.current_report.errors_count > 0
    assert history.issues_panel.model.rowCount() == len(history.current_report.issues)

    history.search_edit.setText("multiple")
    assert history.model.rowCount() == 1
    history.search_edit.clear()

    history.delete_selected()
    assert history.store.count() == 1
    history.clear_history(confirm=False)
    assert history.store.count() == 0 and history.model.rowCount() == 0
    assert not history.clear_button.isEnabled()


def test_history_page_is_reachable(window):
    window.navigation.setCurrentRow(2)
    assert window.pages.currentWidget() is window.history_page


def _run_fix(app, page, output) -> None:
    loop = QEventLoop()
    page.report_ready.connect(loop.quit)
    page._runner.failed.connect(lambda *_: loop.quit())
    QTimer.singleShot(30_000, loop.quit)
    page.fix_document(output)
    loop.exec()
    app.processEvents()


def test_fix_button_available_right_after_choosing_file(window, fixture_files):
    page = window.check_page
    assert not page.fix_button.isEnabled(), "без файла создавать нечего"
    page.set_file(fixture_files["05_multiple_violations.docx"])
    assert page.fix_button.isEnabled(), "проверять заранее не обязательно"
    page.set_file(fixture_files["old_word_format.docx"])
    assert not page.fix_button.isEnabled()


def test_fix_without_check_saves_next_to_source(app, window, fixture_files, tmp_path):
    import shutil

    page = window.check_page
    page.show_fix_dialog = False
    source = tmp_path / "Курсовая.docx"
    shutil.copyfile(fixture_files["05_multiple_violations.docx"], source)
    page.set_file(source)
    _run_fix(app, page, None)
    expected = tmp_path / "Курсовая (исправлено).docx"
    assert expected.is_file()
    assert page.report.file_path == expected
    assert page.report.errors_count == 0
    assert page.last_fix.todo, "автор должен узнать, что дописать в добавленные разделы"


def test_fix_saves_copy_and_shows_rechecked_report(app, window, fixture_files, tmp_path):
    page = window.check_page
    page.show_fix_dialog = False
    source = fixture_files["05_multiple_violations.docx"]
    original_bytes = source.read_bytes()
    _run_check(app, page, source)
    before = page.report.errors_count

    output = tmp_path / "исправлено.docx"
    _run_fix(app, page, output)

    assert output.is_file()
    assert source.read_bytes() == original_bytes, "исходный файл не должен меняться"
    assert page.last_fix is not None and page.last_fix.output_path == output
    assert page.report.file_path == output
    assert page.report.errors_count < before
    assert window.history_page.store.count() == 2, "проверка копии тоже попадает в историю"


def test_fix_refuses_to_overwrite_source(app, window, fixture_files, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    page = window.check_page
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: shown.append(args[1]))
    source = fixture_files["05_multiple_violations.docx"]
    _run_check(app, page, source)
    page.fix_document(source)
    assert shown and not page._runner.is_running


def test_fix_is_not_offered_for_pdf(app, window, pdf_files):
    page = window.check_page
    pdf = next(iter(pdf_files.values()))
    _run_check(app, page, pdf)
    assert not page.fix_button.isEnabled()


def test_gui_export(window, fixture_files, tmp_path):
    page = window.check_page
    assert not page.pdf_button.isEnabled()
    page.show_report(page._checker.check(fixture_files["05_multiple_violations.docx"]))
    assert page.pdf_button.isEnabled()
    out = page.export_pdf(tmp_path / "gui_report")
    assert out == tmp_path / "gui_report.pdf" and out.exists()
