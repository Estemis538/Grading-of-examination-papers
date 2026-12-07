"""Консольный запуск проверки (без графического интерфейса).

Пример:
    python cli.py путь/к/документу.docx
    python cli.py документ.docx --standard config/templates/02_thesis.json
    python cli.py работа.pdf        # также .docm, .dotx, .doc, .rtf, .odt
    python cli.py работа.docx --fix # исправить и сохранить копию «работа (исправлено).docx»
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from config.loader import ConfigError, load_standard
from core.checker import DocumentChecker
from core.document_loader import DocumentLoadError
from core.fixer import DocumentFixer, FixError
from core.models import CheckReport, Issue
from utils.paths import default_standard_path


def _print_issues(title: str, issues: list[Issue]) -> None:
    print(f"\n{title} ({len(issues)}):")
    if not issues:
        print("  нет")
    for number, issue in enumerate(issues, start=1):
        mark = " [не удалось проверить]" if issue.unverifiable else ""
        print(f"  {number}. {issue.rule_title}{mark}: {issue.message}")
        print(f"     Где: {issue.location_text}")
        if issue.text_preview:
            print(f"     Текст: «{issue.text_preview}»")
        print(f"     Как исправить: {issue.recommendation}")


def print_report(report: CheckReport) -> None:
    print(f"Документ: {report.file_name}")
    print(f"Стандарт: {report.standard_name}{' (демонстрационный)' if report.standard_is_demo else ''}")
    print(f"Проверено элементов: {report.stats.elements_checked}")
    print(f"Ошибок: {report.errors_count}, предупреждений: {report.warnings_count}")
    _print_issues("ОШИБКИ", report.errors)
    _print_issues("ПРЕДУПРЕЖДЕНИЯ", report.warnings)
    if report.notes:
        print("\nПримечания:")
        for note in report.notes:
            print(f"  • {note}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Проверка оформления документа на соответствие стандарту.")
    parser.add_argument("document", help="путь к документу (.docx, .docm, .dotx, .dotm, .doc, .rtf, .odt, .pdf)")
    parser.add_argument("--standard", default=str(default_standard_path()), help="файл требований (JSON)")
    parser.add_argument("--fix", action="store_true",
                        help="исправить найденные ошибки и сохранить копию .docx (исходный файл не меняется)")
    parser.add_argument("--output", help="имя исправленной копии (по умолчанию «<имя> (исправлено).docx»)")
    parser.add_argument("--pdf", help="сохранить отчёт о проверке в PDF-файл")
    args = parser.parse_args()

    try:
        standard = load_standard(args.standard)
        if args.fix:
            result = DocumentFixer(standard).fix(args.document, args.output)
            print(f"Исправленная копия: {result.output_path}")
            print(f"Ошибок: {result.before.errors_count} → {result.after.errors_count}, "
                  f"предупреждений: {result.before.warnings_count} → {result.after.warnings_count}")
            for action in result.actions:
                print(f"  ✓ {action}")
            print()
            report = result.after
        else:
            report = DocumentChecker(standard).check(args.document)
    except (ConfigError, DocumentLoadError, FixError) as error:
        print(f"Ошибка: {error}", file=sys.stderr)
        return 2

    print_report(report)
    if args.pdf:
        from reports.pdf_report import build_pdf_report

        print(f"PDF-отчёт: {build_pdf_report(report, Path(args.pdf))}")
    return 1 if report.errors_count else 0


if __name__ == "__main__":
    sys.exit(main())
