"""Отдельные правила на небольших документах, созданных в памяти."""

from __future__ import annotations

from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt

from core.checker import DocumentChecker, merge_issues
from core.document_model import build_document_model
from core.element_classifier import ElementKind, ParagraphFeatures, classify
from core.models import Issue, Location, LocationKind, Severity
from core.rules.heading_rules import HeadingsRule
from core.rules.page_rules import PageNumberingRule
from core.rules.paragraph_rules import LineSpacingRule
from core.rules.structure_rules import RequiredSectionsRule, normalize_title
from tests.fixtures.generate_fixtures import DocumentSpec, add_page_number_field, build_document


def _run_rule(rule_class, standard, document):
    model = build_document_model(document, "memory.docx", standard.skip_front_matter)
    return rule_class(standard).run(model).issues


def test_exact_line_spacing_gives_warning_not_error(standard):
    document = build_document(DocumentSpec())
    target = next(p for p in document.paragraphs if p.text.startswith("Оформление выпускной"))
    target.paragraph_format.line_spacing = Pt(21)
    issues = _run_rule(LineSpacingRule, standard, document)
    assert len(issues) == 1
    assert issues[0].severity is Severity.WARNING
    assert "точно 21 pt" in issues[0].message


def test_page_number_in_header_when_footer_required(standard):
    document = build_document(DocumentSpec(page_numbers=False))
    section = document.sections[0]
    section.different_first_page_header_footer = True
    add_page_number_field(section.header.paragraphs[0])
    section.header.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    issues = _run_rule(PageNumberingRule, standard, document)
    assert any("размещён не в нижнем колонтитуле" in issue.message for issue in issues)


def test_page_number_on_title_page(standard):
    document = build_document(DocumentSpec())
    document.sections[0].different_first_page_header_footer = False
    issues = _run_rule(PageNumberingRule, standard, document)
    assert any("титульном листе" in issue.message for issue in issues)


def test_page_number_alignment(standard):
    document = build_document(DocumentSpec())
    document.sections[0].footer.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.LEFT
    issues = _run_rule(PageNumberingRule, standard, document)
    assert any("выровнен по левому краю" in issue.message for issue in issues)


def test_heading_without_page_break_is_unverifiable_warning(standard):
    document = build_document(DocumentSpec())
    document.styles["Heading 1"].paragraph_format.page_break_before = False
    issues = _run_rule(HeadingsRule, standard, document)
    new_page = [issue for issue in issues if "новой страницы" in issue.message]
    assert new_page
    assert all(issue.unverifiable and issue.severity is Severity.WARNING for issue in new_page)


def test_heading_formatting_violations(standard):
    document = build_document(DocumentSpec())
    heading = next(p for p in document.paragraphs if p.text == "ВВЕДЕНИЕ")
    heading.runs[0].text = "Введение."
    heading.runs[0].font.bold = False
    heading.alignment = WD_ALIGN_PARAGRAPH.LEFT
    messages = " ".join(issue.message for issue in _run_rule(HeadingsRule, standard, document))
    assert "не выделен полужирным" in messages
    assert "по левому краю" in messages
    assert "прописными" in messages
    assert "точка" in messages


def test_required_section_as_plain_text(standard):
    document = build_document(DocumentSpec(include_conclusion=False))
    bibliography = next(p for p in document.paragraphs if p.text.startswith("СПИСОК"))
    bibliography.insert_paragraph_before("Заключение", style="Normal")
    issues = _run_rule(RequiredSectionsRule, standard, document)
    assert len(issues) == 1
    assert issues[0].severity is Severity.WARNING
    assert "обычным текстом" in issues[0].message


def test_wrong_section_order(standard):
    document = build_document(DocumentSpec(include_conclusion=False))
    document.add_heading("ЗАКЛЮЧЕНИЕ", level=1)  # после списка источников
    issues = _run_rule(RequiredSectionsRule, standard, document)
    assert len(issues) == 1
    assert "Порядок разделов" in issues[0].message


def test_normalize_title():
    assert normalize_title("1. Введение.") == "ВВЕДЕНИЕ"
    assert normalize_title("  Глава 2  Заключение: ") == "ЗАКЛЮЧЕНИЕ"
    assert normalize_title("Список  литературы") == "СПИСОК ЛИТЕРАТУРЫ"


def test_disabled_rule_is_not_run(standard, fixture_files):
    from dataclasses import replace

    from config.loader import RuleSettings

    rules = dict(standard.rules)
    rules["font_size"] = RuleSettings(enabled=False, severity=Severity.ERROR)
    report = DocumentChecker(replace(standard, rules=rules)).check(fixture_files["02_wrong_font_size.docx"])
    assert report.errors == []
    assert any("Отключены" in note for note in report.notes)


def test_rule_crash_becomes_warning(standard, fixture_files):
    class BrokenRule(LineSpacingRule):
        def check(self, document):
            raise RuntimeError("сбой")

    report = DocumentChecker(standard, [BrokenRule]).check(fixture_files["01_correct.docx"])
    assert len(report.warnings) == 1
    assert report.warnings[0].unverifiable
    assert "внутренней ошибки" in report.warnings[0].message


def test_merge_issues_groups_locations():
    def issue(number):
        return Issue("r", "Правило", Severity.ERROR, "Сообщение", "Совет",
                     (Location(LocationKind.PARAGRAPH, number),))

    merged = merge_issues([issue(3), issue(4), issue(5), issue(9)])
    assert len(merged) == 1
    assert merged[0].occurrences == 4
    assert merged[0].location_text.startswith("Абзацы 3–5, 9 (всего 4)")


def test_classifier():
    def features(**overrides):
        base = dict(text="Текст", style_name="Normal", outline_level=None, in_table=False, in_toc=False,
                    is_numbered=False, has_drawing=False, has_math=False, has_page_break=False, ends_section=False)
        base.update(overrides)
        return ParagraphFeatures(**base)

    assert classify(features()) == (ElementKind.BODY, None)
    assert classify(features(style_name="heading 2")) == (ElementKind.HEADING, 2)
    assert classify(features(style_name="Заголовок 1")) == (ElementKind.HEADING, 1)
    assert classify(features(outline_level=0)) == (ElementKind.HEADING, 1)
    assert classify(features(text="Рисунок 1 – Схема")) == (ElementKind.CAPTION, None)
    assert classify(features(text="Рисунок 1 показывает схему")) == (ElementKind.BODY, None)
    assert classify(features(in_table=True)) == (ElementKind.TABLE_TEXT, None)
    assert classify(features(style_name="toc 1")) == (ElementKind.TOC, None)
    assert classify(features(text="", has_drawing=True)) == (ElementKind.IMAGE, None)
    assert classify(features(text="  ")) == (ElementKind.EMPTY, None)
    assert classify(features(text="", has_page_break=True)) == (ElementKind.BREAK, None)
    assert classify(features(is_numbered=True)) == (ElementKind.LIST, None)


def test_gost_bibliographic_separators_are_not_spacing_errors(standard):
    from core.rules.whitespace_rules import ExtraSpacesRule

    document = build_document(DocumentSpec())
    document.add_paragraph("Иванов И. И. Базы данных. — М. : Наука, 2020. — 200 с.", style="List Number")
    document.add_paragraph("Текст с ошибкой , перед запятой.")
    messages = [issue.message for issue in _run_rule(ExtraSpacesRule, standard, document)]
    assert messages == ["Пробел перед знаком препинания."]
