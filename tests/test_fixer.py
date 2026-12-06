"""Автоисправление: копия исправлена, исходный файл не изменён, лишнего не трогаем."""

from __future__ import annotations

import docx
import pytest

from core.fixer import DocumentFixer, FixError, default_output_path
from tests.fixtures.generate_compat_fixtures import generate_compat_fixtures


@pytest.fixture(scope="module")
def fixer(standard):
    return DocumentFixer(standard)


@pytest.fixture(scope="module")
def compat_files(tmp_path_factory, fixture_files):
    return generate_compat_fixtures(fixture_files, tmp_path_factory.mktemp("compat-fix"))


@pytest.mark.parametrize(
    "name", ["02_wrong_font_size.docx", "03_wrong_indents.docx", "04_wrong_line_spacing.docx"]
)
def test_single_violation_is_fixed_completely(fixer, fixture_files, tmp_path, name):
    result = fixer.fix(fixture_files[name], tmp_path / "out.docx")
    assert result.before.errors_count > 0
    assert result.after.errors_count == 0
    assert result.actions


def test_multiple_violations_leave_only_what_needs_the_author(fixer, fixture_files, tmp_path):
    result = fixer.fix(fixture_files["05_multiple_violations.docx"], tmp_path / "out.docx")
    remaining = {issue.rule_id for issue in result.after.errors}
    # Отсутствующий раздел автоматически не дописать — он остаётся в отчёте.
    assert remaining <= {"required_sections"}
    assert result.after.warnings_count == 0
    assert result.fixed_errors >= result.before.errors_count - 1


def test_source_file_is_never_modified(fixer, fixture_files, tmp_path):
    source = fixture_files["05_multiple_violations.docx"]
    original = source.read_bytes()
    fixer.fix(source, tmp_path / "out.docx")
    assert source.read_bytes() == original


def test_cannot_overwrite_source(fixer, fixture_files):
    source = fixture_files["05_multiple_violations.docx"]
    with pytest.raises(FixError):
        fixer.fix(source, source)


def test_correct_document_is_left_unchanged(fixer, fixture_files, tmp_path):
    result = fixer.fix(fixture_files["01_correct.docx"], tmp_path / "out.docx")
    assert result.actions == []
    assert result.after.errors_count == 0


def test_title_page_keeps_its_layout(fixer, fixture_files, tmp_path):
    """Титульный лист наследует стиль «Обычный», но не должен получить отступ и выравнивание по ширине."""
    source = fixture_files["05_multiple_violations.docx"]
    output = fixer.fix(source, tmp_path / "out.docx").output_path
    before = docx.Document(str(source))
    after = docx.Document(str(output))
    for old, new in list(zip(before.paragraphs, after.paragraphs))[:3]:
        assert old.text == new.text
        assert new.alignment == old.alignment or (old.alignment is None and new.alignment is not None)


def test_output_name_does_not_overwrite_existing_files(tmp_path):
    source = tmp_path / "Курсовая.docx"
    source.write_bytes(b"")
    first = default_output_path(source)
    assert first.name == "Курсовая (исправлено).docx"
    first.write_bytes(b"")
    assert default_output_path(source).name == "Курсовая (исправлено 2).docx"


def test_pdf_cannot_be_fixed(fixer, pdf_files, tmp_path):
    with pytest.raises(FixError, match="PDF"):
        fixer.fix(next(iter(pdf_files.values())), tmp_path / "out.docx")


@pytest.mark.parametrize("name", ["strict_violations.docx", "word2007_violations.docx", "no_styles.docx"])
def test_documents_from_other_word_versions_are_fixed(fixer, compat_files, tmp_path, name):
    result = fixer.fix(compat_files[name], tmp_path / "out.docx")
    assert {i.rule_id for i in result.after.errors} <= {"required_sections"}
    # Копия — обычный DOCX, который открывает python-docx (и Word).
    docx.Document(str(result.output_path))


def test_macro_document_is_saved_as_plain_docx(fixer, format_files, tmp_path):
    docm = next((p for n, p in format_files.items() if n.endswith(".docm")), None)
    if docm is None:
        pytest.skip("нет .docm")
    result = fixer.fix(docm, tmp_path / "out.docx")
    assert result.output_path.suffix == ".docx"
    import zipfile

    with zipfile.ZipFile(result.output_path) as archive:
        content_types = archive.read("[Content_Types].xml").decode()
    assert "macroEnabled" not in content_types
