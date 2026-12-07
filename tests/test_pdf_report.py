"""PDF-отчёт о проверке."""

from __future__ import annotations

import fitz  # PyMuPDF

from reports.pdf_report import build_pdf_report


def _text(path) -> str:
    with fitz.open(path) as pdf:
        return "\n".join(page.get_text() for page in pdf)


def test_report_with_errors(checker, fixture_files, tmp_path):
    report = checker.check(fixture_files["05_multiple_violations.docx"])
    out = build_pdf_report(report, tmp_path / "sub" / "report.pdf")
    assert out.exists() and out.read_bytes().startswith(b"%PDF")
    text = _text(out)
    assert "05_multiple_violations.docx" in text
    assert "Ошибки" in text and "Как исправить" in text
    assert report.errors[0].rule_title in text


def test_report_without_issues(checker, fixture_files, tmp_path):
    report = checker.check(fixture_files["01_correct.docx"])
    text = _text(build_pdf_report(report, tmp_path / "ok.pdf"))
    assert "Нарушений не найдено" in text or "Ошибок не найдено" in text
