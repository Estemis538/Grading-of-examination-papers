"""Сквозные тесты: пять эталонных документов → ожидаемые нарушения."""

from __future__ import annotations

from core.models import CheckReport, Severity


def _error_rules(report: CheckReport) -> set[str]:
    return {issue.rule_id for issue in report.errors}


def test_correct_document_has_no_problems(checker, fixture_files):
    report = checker.check(fixture_files["01_correct.docx"])
    assert report.errors == [], [i.message for i in report.errors]
    assert report.warnings == [], [i.message for i in report.warnings]
    assert report.stats.elements_checked > 0
    assert report.stats.tables == 1
    assert report.stats.headings == 6


def test_wrong_font_size_is_detected(checker, fixture_files):
    report = checker.check(fixture_files["02_wrong_font_size.docx"])
    assert _error_rules(report) == {"font_size"}
    issue = report.errors[0]
    assert "12 pt" in issue.message and "14 pt" in issue.message
    # Размер унаследован от стиля — рекомендация указывает на стиль.
    assert "«Обычный»" in issue.recommendation
    # Однотипные нарушения объединены в одну запись.
    assert issue.occurrences > 5


def test_wrong_indents_are_detected(checker, fixture_files):
    report = checker.check(fixture_files["03_wrong_indents.docx"])
    assert _error_rules(report) == {"first_line_indent"}
    messages = " ".join(issue.message for issue in report.errors)
    assert "25 мм" in messages
    assert "0 мм" in messages
    assert "табуляцией" in messages
    assert len(report.errors) == 3


def test_wrong_line_spacing_is_detected(checker, fixture_files):
    report = checker.check(fixture_files["04_wrong_line_spacing.docx"])
    assert _error_rules(report) == {"line_spacing"}
    assert "одинарный" in report.errors[0].message


def test_multiple_violations_are_detected(checker, fixture_files):
    report = checker.check(fixture_files["05_multiple_violations.docx"])
    assert {
        "font_name",
        "font_size",
        "alignment",
        "page_margins",
        "page_numbering",
        "required_sections",
        "headings",
    } <= _error_rules(report)
    warning_rules = {issue.rule_id for issue in report.warnings}
    assert {"empty_paragraphs", "extra_spaces"} <= warning_rules
    assert any("Заключение" in issue.message for issue in report.errors)


def test_front_matter_is_skipped_and_reported(checker, fixture_files):
    report = checker.check(fixture_files["01_correct.docx"])
    assert any("титульным листом" in note for note in report.notes)


def test_demo_standard_is_marked(checker, fixture_files):
    report = checker.check(fixture_files["01_correct.docx"])
    assert report.standard_is_demo
    assert any("демонстрационные" in note.lower() for note in report.notes)


def test_progress_is_reported(checker, fixture_files):
    calls: list[int] = []
    checker.check(fixture_files["01_correct.docx"], progress=lambda percent, stage: calls.append(percent))
    assert calls[0] == 0 and calls[-1] == 100
    assert calls == sorted(calls)


def test_unverifiable_items_are_never_errors(checker, fixture_files):
    for name in ("01_correct.docx", "05_multiple_violations.docx"):
        report = checker.check(fixture_files[name])
        assert all(issue.severity is Severity.WARNING for issue in report.issues if issue.unverifiable)
