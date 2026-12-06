"""Поддержка форматов, отличных от DOCX: .docm/.dotx/.dotm, .doc/.rtf/.odt, PDF."""

from __future__ import annotations

import pytest

from core.document_loader import (
    CorruptedDocumentError,
    UnsupportedFormatError,
    open_document,
    validate_document_file,
)
from core.formats import FILE_DIALOG_FILTER, SUPPORTED_SUFFIXES, Pipeline
from tests.conftest import requires_libreoffice


def _error_rules(report) -> set[str]:
    return {issue.rule_id for issue in report.errors}


def test_all_formats_are_in_file_dialog():
    for suffix in SUPPORTED_SUFFIXES:
        assert f"*{suffix}" in FILE_DIALOG_FILTER


# --- Варианты Office Open XML: без внешних программ ------------------------------------------


@pytest.mark.parametrize("suffix", [".docm", ".dotx", ".dotm"])
def test_ooxml_variants_give_same_result_as_docx(checker, fixture_files, format_files, suffix):
    expected = checker.check(fixture_files["05_multiple_violations.docx"])
    report = checker.check(format_files[f"05_multiple_violations{suffix}"])
    assert [(i.rule_id, i.message) for i in report.issues] == [(i.rule_id, i.message) for i in expected.issues]


def test_ooxml_variant_notes(checker, format_files):
    macro = checker.check(format_files["01_correct.docm"])
    assert macro.errors_count == 0
    assert any("макросы" in note for note in macro.notes)
    template = checker.check(format_files["01_correct.dotx"])
    assert any("шаблон" in note for note in template.notes)


def test_docx_renamed_to_doc_is_read_directly(checker, format_files):
    assert validate_document_file(format_files["docx_renamed.doc"]).pipeline is Pipeline.DOCX
    report = checker.check(format_files["docx_renamed.doc"])
    assert report.errors_count == 0
    assert not any("LibreOffice" in note for note in report.notes)


# --- Неверные файлы --------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["fake.rtf", "fake.odt", "fake.pdf"])
def test_fake_files_are_rejected(format_files, name):
    with pytest.raises(CorruptedDocumentError):
        validate_document_file(format_files[name])


def test_unknown_extension_lists_supported_formats(format_files):
    with pytest.raises(UnsupportedFormatError, match=r"Поддерживаются документы .*\.pdf"):
        validate_document_file(format_files["notes.txt"])


def test_conversion_needs_libreoffice(format_files, monkeypatch):
    monkeypatch.setenv("DOCX_CHECKER_SOFFICE", "")  # «LibreOffice не установлен»
    with pytest.raises(UnsupportedFormatError, match="LibreOffice"):
        validate_document_file(format_files["minimal.odt"])


# --- Преобразование через LibreOffice ---------------------------------------------------------


@requires_libreoffice
@pytest.mark.parametrize("suffix", [".odt", ".rtf", ".doc"])
def test_converted_formats_are_opened(format_files, suffix):
    opened = open_document(format_files[f"01_correct{suffix}"])
    assert opened.docx is not None
    assert any("LibreOffice" in note for note in opened.notes)


# RTF не входит: при двойном преобразовании DOCX → RTF → DOCX средствами LibreOffice
# у элементов списков теряются шрифт и интервал (ограничение LibreOffice, не программы).
@requires_libreoffice
@pytest.mark.parametrize("suffix", [".odt", ".doc"])
def test_converted_formats_are_checked(checker, format_files, suffix):
    correct = checker.check(format_files[f"01_correct{suffix}"])
    assert correct.errors_count == 0, [i.message for i in correct.errors]
    wrong_size = checker.check(format_files[f"02_wrong_font_size{suffix}"])
    assert "font_size" in _error_rules(wrong_size)


@requires_libreoffice
@pytest.mark.parametrize("suffix", [".odt", ".rtf", ".doc"])
def test_converted_violations_match_docx(checker, fixture_files, format_files, suffix):
    """Нарушения в преобразованном файле — те же, что и в исходном DOCX."""
    expected = _error_rules(checker.check(fixture_files["05_multiple_violations.docx"]))
    actual = _error_rules(checker.check(format_files[f"05_multiple_violations{suffix}"]))
    assert expected <= actual


@requires_libreoffice
def test_pdf_exported_from_docx(checker, fixture_files, format_files):
    """PDF, сохранённый из DOCX: находятся те же нарушения, что и в исходнике.

    Шрифт в PDF зависит от установленных шрифтов: без Times New Roman LibreOffice
    подставляет похожий (Liberation Serif), и это честно отмечается как нарушение.
    """
    correct = checker.check(format_files["01_correct.pdf"])
    assert _error_rules(correct) <= {"font_name"}

    report = checker.check(format_files["02_wrong_font_size.pdf"])
    assert "font_size" in _error_rules(report)
