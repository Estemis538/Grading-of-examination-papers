"""Проверка PDF: восстановление геометрии страницы и правила оформления."""

from __future__ import annotations

from dataclasses import replace

import pytest

from config.loader import RuleSettings
from core.checker import DocumentChecker
from core.document_loader import CorruptedDocumentError, DocumentLoadError
from core.models import LocationKind, Severity
from core.pdf_model import PdfKind, build_pdf_model, normalize_font_name, pt_to_mm
from core.pdf_rules import PdfFirstLineIndentRule, _estimated_spacing
from core.rules import FontSizeRule
from core.rules.structure_rules import normalize_title


def _check(standard, path):
    return DocumentChecker(standard).check(path)


def _error_rules(report) -> set[str]:
    return {issue.rule_id for issue in report.errors}


# --- Нормализация названий шрифтов ------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("TimesNewRomanPSMT", "Times New Roman"),
        ("ABCDEF+TimesNewRomanPS-BoldMT", "Times New Roman"),
        ("TimesNewRomanPS-BoldItal", "Times New Roman"),   # имя, обрезанное MuPDF до 24 символов
        ("TimesNewRoman,Bold", "Times New Roman"),
        ("Times New Roman", "Times New Roman"),
        ("ArialMT", "Arial"),
        ("Arial-BoldMT", "Arial"),
        ("LiberationSerif-Bold", "Liberation Serif"),
        ("Calibri", "Calibri"),
        ("SourceSerif4Roman-36pt", "Source Serif 4 Roman"),
    ],
)
def test_font_name_normalization(raw, expected):
    assert normalize_font_name(raw) == expected


# --- Модель: значения, восстановленные по геометрии -----------------------------------------


@pytest.fixture(scope="module")
def correct_model(pdf_files, pdf_standard):
    titles = [t for s in pdf_standard.structure.required_sections for t in s.all_titles]
    return build_pdf_model(pdf_files["pdf_correct.pdf"], titles, normalize_title)


def test_model_recovers_layout(correct_model):
    model = correct_model
    assert len(model.pages) == 7
    assert model.body_size == 14
    content = [page for page in model.pages if page.number > 1]
    for page in content:
        assert pt_to_mm(page.left) == pytest.approx(30, abs=0.3)
        assert pt_to_mm(page.width_pt - page.right) == pytest.approx(15, abs=0.3)
        assert [line.text for line in page.page_number_lines] == [str(page.number)]


def test_model_finds_structure(correct_model):
    model = correct_model
    headings = {p.text: p.heading_level for p in model.headings}
    assert headings == {
        "СОДЕРЖАНИЕ": 1,
        "ВВЕДЕНИЕ": 1,
        "1 ТЕОРЕТИЧЕСКАЯ ЧАСТЬ": 1,
        "1.1 Понятие заявки": 2,
        "ЗАКЛЮЧЕНИЕ": 1,
        "СПИСОК ИСПОЛЬЗОВАННЫХ ИСТОЧНИКОВ": 1,
    }
    toc_lines = [line for p in model.paragraphs_of(PdfKind.TOC) for line in p.lines]
    assert len(toc_lines) == 4
    # Титульный лист (страница 1) не проверяется.
    assert all(p.is_front_matter for p in model.paragraphs if p.page == 1)
    assert not any(p.is_front_matter for p in model.paragraphs if p.page > 1)


def test_model_estimates_paragraph_parameters(correct_model):
    body = [p for p in correct_model.paragraphs_of(PdfKind.BODY) if len(p.lines) >= 2]
    assert body
    for paragraph in body:
        assert paragraph.alignment == "justify"
        assert _estimated_spacing(paragraph) == pytest.approx(1.5, abs=0.02)
        if not paragraph.continues_previous:
            indent = pt_to_mm(paragraph.lines[0].x0 - paragraph.lines[1].x0)
            assert indent == pytest.approx(12.5, abs=0.3)


def test_paragraph_split_across_pages_is_not_an_indent_error(correct_model, pdf_standard):
    continued = [p for p in correct_model.paragraphs if p.continues_previous]
    assert len(continued) == 1, "в документе один абзац, перенесённый на следующую страницу"
    paragraph = continued[0]
    page = correct_model.pages[paragraph.page - 1]
    assert paragraph.first_on_page and paragraph.lines[0].x0 == pytest.approx(page.left)
    result = PdfFirstLineIndentRule(pdf_standard).run(correct_model)
    assert result.issues == []


def test_words_are_separated_in_justified_lines(correct_model):
    """В тестовых PDF пробелы в строках «по ширине» не записаны — они восстанавливаются."""
    body = next(correct_model.paragraphs_of(PdfKind.BODY))
    assert body.text.startswith("Актуальность темы исследования обусловлена тем,")


# --- Правила ---------------------------------------------------------------------------


def test_correct_pdf_has_no_issues(pdf_files, pdf_standard):
    report = _check(pdf_standard, pdf_files["pdf_correct.pdf"])
    assert report.issues == []
    assert report.stats.pages == 7
    assert any("PDF" in note for note in report.notes)


@pytest.mark.parametrize(
    ("name", "expected_rules", "fragment"),
    [
        ("pdf_wrong_margins.pdf", {"page_margins"}, "Левое поле"),
        ("pdf_single_spacing.pdf", {"line_spacing"}, "≈ 1"),
        ("pdf_left_no_indent.pdf", {"alignment", "first_line_indent"}, "по левому краю"),
        ("pdf_font_12.pdf", {"font_size", "headings"}, "12 pt"),
        ("pdf_no_page_numbers.pdf", {"page_numbering"}, "Номер страницы не найден"),
        ("pdf_heading_issues.pdf", {"headings"}, "точка"),
        ("pdf_letter_size.pdf", {"page_size"}, "Letter"),
    ],
)
def test_pdf_violation_is_detected(pdf_files, pdf_standard, name, expected_rules, fragment):
    report = _check(pdf_standard, pdf_files[name])
    assert _error_rules(report) == expected_rules
    assert any(fragment in issue.message for issue in report.errors)


def test_pdf_locations_are_pages(pdf_files, pdf_standard):
    report = _check(pdf_standard, pdf_files["pdf_no_page_numbers.pdf"])
    issue = report.errors[0]
    assert {loc.kind for loc in issue.locations} == {LocationKind.PAGE}
    assert issue.location_text.startswith("Страницы 2–7")


def test_wrong_font_is_reported(pdf_files, standard):
    """С требованием «Times New Roman» шрифт тестовых PDF — нарушение."""
    report = _check(standard, pdf_files["pdf_correct.pdf"])
    assert _error_rules(report) == {"font_name"}
    assert "Source Serif 4 Roman" in report.errors[0].message


def test_disabled_rule_is_skipped_for_pdf(pdf_files, pdf_standard):
    rules = dict(pdf_standard.rules)
    rules["page_numbering"] = RuleSettings(False, Severity.ERROR)
    report = _check(replace(pdf_standard, rules=rules), pdf_files["pdf_no_page_numbers.pdf"])
    assert report.issues == []
    assert any("Отключены" in note and "Нумерация страниц" in note for note in report.notes)


def test_rule_subset_applies_to_pdf(pdf_files, pdf_standard):
    report = DocumentChecker(pdf_standard, [FontSizeRule]).check(pdf_files["pdf_wrong_margins.pdf"])
    assert report.issues == []
    report = DocumentChecker(pdf_standard, [FontSizeRule]).check(pdf_files["pdf_font_12.pdf"])
    assert _error_rules(report) == {"font_size"}


# --- Файлы, которые нельзя проверить --------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "error_type", "fragment"),
    [
        ("pdf_encrypted.pdf", DocumentLoadError, "паролем"),
        ("pdf_scanned.pdf", DocumentLoadError, "текстового слоя"),
        ("pdf_broken.pdf", CorruptedDocumentError, "повреждён"),
    ],
)
def test_unreadable_pdf_is_rejected(pdf_files, pdf_standard, name, error_type, fragment):
    with pytest.raises(error_type, match=fragment):
        _check(pdf_standard, pdf_files[name])
