"""DOCX из разных версий Word и других редакторов открываются и проверяются одинаково."""

from __future__ import annotations

import pytest

from core.document_loader import open_document
from tests.fixtures.generate_compat_fixtures import generate_compat_fixtures


@pytest.fixture(scope="module")
def compat_files(tmp_path_factory, fixture_files):
    return generate_compat_fixtures(fixture_files, tmp_path_factory.mktemp("compat"))


def _issues(report):
    return [(i.rule_id, i.severity, i.message, i.location_text) for i in report.issues]


@pytest.mark.parametrize(
    ("variant", "source"),
    [
        ("strict_correct.docx", "01_correct.docx"),
        ("strict_violations.docx", "05_multiple_violations.docx"),
        ("word2007_violations.docx", "05_multiple_violations.docx"),
        ("dangling_parts.docx", "01_correct.docx"),
        ("UPPER_CASE.DOCX", "01_correct.docx"),
    ],
)
def test_variant_gives_same_result_as_regular_docx(checker, fixture_files, compat_files, variant, source):
    assert _issues(checker.check(compat_files[variant])) == _issues(checker.check(fixture_files[source]))


def test_strict_is_reported_in_notes(checker, compat_files):
    report = checker.check(compat_files["strict_correct.docx"])
    assert any("Strict Open XML" in note for note in report.notes)


def test_missing_parts_are_skipped_with_note(compat_files):
    opened = open_document(compat_files["dangling_parts.docx"])
    assert any("не хватает частей" in note and "fontTable" in note for note in opened.notes)


def test_document_without_styles_is_read_like_word(checker, compat_files):
    """Без части стилей Word показывает текст шрифтом Times New Roman 10 pt — так и проверяется."""
    report = checker.check(compat_files["no_styles.docx"])
    assert any("нет стилей оформления" in note for note in report.notes)
    sizes = [i.message for i in report.errors if i.rule_id == "font_size"]
    assert any("10 pt" in message for message in sizes)
    assert not any(i.rule_id == "font_name" for i in report.issues)


def test_tracked_changes_deleted_text_is_ignored(checker, compat_files):
    report = checker.check(compat_files["tracked_changes.docx"])
    assert not any(i.rule_id == "extra_spaces" for i in report.issues)
    assert report.errors_count == 0
