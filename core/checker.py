"""Оркестратор проверки: загрузка → модель → правила → итоговый отчёт.

DOCX и родственные форматы (после преобразования) проверяются правилами
core/rules по модели документа Word; PDF — правилами core/pdf_rules
по модели, восстановленной из положения текста на страницах.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from config.loader import StandardConfig
from core.document_loader import open_document
from core.document_model import DocumentModel, build_document_model
from core.element_classifier import ElementKind
from core.models import CheckReport, DocumentStats, Issue, Location, Severity
from core.pdf_model import PdfDocumentModel, PdfKind, build_pdf_model
from core.pdf_rules import PDF_RULES, PDF_UNSUPPORTED_RULE_IDS
from core.rules import ALL_RULES, RULES_BY_ID, BaseRule
from core.rules.structure_rules import normalize_title

logger = logging.getLogger(__name__)

# progress(процент 0–100, описание этапа)
CheckProgressCallback = Callable[[int, str], None]

_LOAD_DONE = 5
_MODEL_DONE = 50
_RULES_DONE = 98


def merge_issues(issues: list[Issue]) -> list[Issue]:
    """Объединить одинаковые проблемы в одну запись со списком мест.

    Одинаковыми считаются проблемы одного правила с совпадающими текстом,
    рекомендацией и уровнем. Порядок — по первому появлению.
    """
    grouped: dict[tuple, list[Issue]] = {}
    for issue in issues:
        key = (issue.rule_id, issue.severity, issue.message, issue.recommendation, issue.unverifiable)
        grouped.setdefault(key, []).append(issue)
    merged = []
    for group in grouped.values():
        first = group[0]
        locations = tuple(loc for issue in group for loc in issue.locations)
        # «Документ в целом» имеет смысл, только если других мест нет.
        specific = tuple(loc for loc in locations if loc.number is not None)
        merged.append(
            Issue(
                rule_id=first.rule_id,
                rule_title=first.rule_title,
                severity=first.severity,
                message=first.message,
                recommendation=first.recommendation,
                locations=specific or locations[:1],
                unverifiable=first.unverifiable,
            )
        )
    return merged


class DocumentChecker:
    """Проверка документа на соответствие стандарту оформления."""

    def __init__(self, config: StandardConfig, rule_classes: list[type[BaseRule]] | None = None) -> None:
        self.config = config
        self.rule_classes = rule_classes if rule_classes is not None else ALL_RULES

    def check(self, path: str | Path, progress: CheckProgressCallback | None = None) -> CheckReport:
        """Проверить файл любого поддерживаемого формата. Ошибки открытия — DocumentLoadError."""
        path = Path(path)
        report_progress = progress or (lambda percent, stage: None)

        report_progress(0, "Открытие документа…")
        opened = open_document(path)

        if opened.is_pdf:
            return self.check_pdf(path, report_progress)

        report_progress(_LOAD_DONE, "Анализ структуры документа…")

        def model_progress(done: int, total: int) -> None:
            if total:
                share = min(done / total, 1.0)
                report_progress(_LOAD_DONE + int(share * (_MODEL_DONE - _LOAD_DONE)), "Анализ структуры документа…")

        model = build_document_model(opened.docx, path, self.config.skip_front_matter, model_progress)
        report = self.check_model(model, report_progress)
        report.notes[0:0] = opened.notes
        return report

    def _run_rules(self, rules: list[BaseRule], model: object, report_progress: CheckProgressCallback) -> list[Issue]:
        enabled = [rule for rule in rules if rule.enabled]
        raw_issues: list[Issue] = []
        for index, rule in enumerate(enabled):
            percent = _MODEL_DONE + int(index / max(len(enabled), 1) * (_RULES_DONE - _MODEL_DONE))
            report_progress(percent, f"Проверка: {rule.title.lower()}…")
            try:
                result = rule.run(model)  # type: ignore[arg-type]
            except Exception as error:  # noqa: BLE001 — сбой одного правила не должен прерывать проверку
                logger.exception("Правило %s завершилось с ошибкой", rule.rule_id)
                raw_issues.append(
                    Issue(
                        rule_id=rule.rule_id,
                        rule_title=rule.title,
                        severity=Severity.WARNING,
                        message=f"Проверка не выполнена из-за внутренней ошибки программы ({type(error).__name__}: {error}).",
                        recommendation="Проверьте этот параметр вручную и сообщите разработчику о проблеме.",
                        locations=(Location.document(),),
                        unverifiable=True,
                    )
                )
                continue
            raw_issues.extend(result.issues)
        return merge_issues(raw_issues)

    def check_model(self, model: DocumentModel, progress: CheckProgressCallback | None = None) -> CheckReport:
        report_progress = progress or (lambda percent, stage: None)
        rules = [cls(self.config) for cls in self.rule_classes]
        report = CheckReport(
            file_path=model.path,
            standard_name=self.config.info.name,
            standard_is_demo=self.config.info.is_demo,
            stats=self._stats(model),
            issues=self._run_rules(rules, model, report_progress),
            notes=self._notes(model, rules),
        )
        report_progress(100, "Проверка завершена")
        return report

    # --- PDF --------------------------------------------------------------------

    def check_pdf(self, path: str | Path, progress: CheckProgressCallback | None = None) -> CheckReport:
        path = Path(path)
        report_progress = progress or (lambda percent, stage: None)
        report_progress(_LOAD_DONE, "Чтение страниц PDF…")

        def model_progress(done: int, total: int) -> None:
            if total:
                share = min(done / total, 1.0)
                report_progress(_LOAD_DONE + int(share * (_MODEL_DONE - _LOAD_DONE)), "Чтение страниц PDF…")

        titles = [title for section in self.config.structure.required_sections for title in section.all_titles]
        model = build_pdf_model(path, titles, normalize_title, self.config.skip_front_matter, model_progress)

        # Набор правил PDF соответствует выбранным правилам DOCX (по идентификатору).
        selected_ids = {cls.rule_id for cls in self.rule_classes}
        rules: list[BaseRule] = [cls(self.config) for cls in PDF_RULES if cls.rule_id in selected_ids]
        report = CheckReport(
            file_path=path,
            standard_name=self.config.info.name,
            standard_is_demo=self.config.info.is_demo,
            stats=self._pdf_stats(model),
            issues=self._run_rules(rules, model, report_progress),
            notes=self._pdf_notes(model, rules),
        )
        report_progress(100, "Проверка завершена")
        return report

    @staticmethod
    def _pdf_stats(model: PdfDocumentModel) -> DocumentStats:
        checked = sum(1 for p in model.paragraphs if not p.is_front_matter and p.kind is not PdfKind.TOC)
        return DocumentStats(
            paragraphs_total=len(model.paragraphs),
            paragraphs_checked=checked,
            tables=model.tables_count,
            sections=0,
            headings=len(model.headings),
            pages=len(model.pages),
        )

    def _pdf_notes(self, model: PdfDocumentModel, rules: list[BaseRule]) -> list[str]:
        notes: list[str] = [
            "Документ проверен в формате PDF. PDF не хранит стили и параметры абзацев, поэтому поля, "
            "отступы, межстрочный интервал и выравнивание оценены по положению текста на страницах "
            "(значения со знаком «≈»). Для максимально точной проверки используйте исходный файл .docx.",
        ]
        if self.config.info.is_demo:
            notes.append(
                f"Используются демонстрационные требования «{self.config.info.name}». "
                "Значения примерные и не являются требованиями конкретного учебного заведения."
            )
        if model.front_matter_count:
            first_page = next(p.page for p in model.paragraphs if not p.is_front_matter)
            if first_page == 2:
                notes.append("Страница 1 считается титульным листом (до первого заголовка или содержания) и не проверяется.")
            else:
                notes.append(
                    f"Страницы 1–{first_page - 1} считаются титульным листом (до первого заголовка или содержания) "
                    "и не проверяются."
                )
        notes.append(
            "Заголовки в PDF распознаются по нумерации («1.2 Название») и названиям обязательных разделов "
            "при выделении полужирным или более крупным шрифтом; ненумерованные заголовки других видов не проверяются."
        )
        unsupported = [RULES_BY_ID[rule_id].title for rule_id in PDF_UNSUPPORTED_RULE_IDS if rule_id in RULES_BY_ID]
        if unsupported:
            notes.append(
                "Для PDF не выполняются проверки: " + ", ".join(unsupported).lower()
                + " — PDF не сохраняет пустые абзацы и пробелы так, как они набраны в исходном документе."
            )
        disabled = [rule.title for rule in rules if not rule.enabled]
        if disabled:
            notes.append("Отключены в настройках: " + ", ".join(disabled) + ".")
        unknown = sorted(set(self.config.rules) - set(RULES_BY_ID))
        if unknown:
            notes.append("В файле требований указаны неизвестные правила (пропущены): " + ", ".join(unknown) + ".")
        return notes

    @staticmethod
    def _stats(model: DocumentModel) -> DocumentStats:
        checked = sum(
            1 for p in model.paragraphs if not p.is_front_matter and p.kind is not ElementKind.TOC
        )
        return DocumentStats(
            paragraphs_total=len(model.paragraphs),
            paragraphs_checked=checked,
            tables=model.tables_count,
            sections=len(model.sections),
            headings=len(model.headings),
        )

    def _notes(self, model: DocumentModel, rules: list[BaseRule]) -> list[str]:
        notes: list[str] = []
        if self.config.info.is_demo:
            notes.append(
                f"Используются демонстрационные требования «{self.config.info.name}». "
                "Значения примерные и не являются требованиями конкретного учебного заведения."
            )
        if self.config.skip_front_matter:
            if model.front_matter_count:
                notes.append(
                    f"Абзацы 1–{model.front_matter_count} (до первого заголовка) считаются титульным листом "
                    "и не проверяются на соответствие требованиям к основному тексту."
                )
            elif not model.headings:
                notes.append(
                    "Заголовки, оформленные стилями («Заголовок 1», «Заголовок 2»…), не найдены. "
                    "Титульный лист не выделен, поэтому проверены все абзацы."
                )
        if model.has_text_boxes:
            notes.append("В документе есть надписи (текстовые поля); текст внутри них не проверяется.")
        if model.resolver.theme_error:
            notes.append(f"Тема оформления документа: {model.resolver.theme_error}.")
        disabled = [rule.title for rule in rules if not rule.enabled]
        if disabled:
            notes.append("Отключены в настройках: " + ", ".join(disabled) + ".")
        unknown = sorted(set(self.config.rules) - set(RULES_BY_ID))
        if unknown:
            notes.append("В файле требований указаны неизвестные правила (пропущены): " + ", ".join(unknown) + ".")
        notes.append(
            "Номера страниц программа не вычисляет (это ограничение формата DOCX и библиотеки python-docx): "
            "место проблемы указывается номером абзаца по порядку и фрагментом текста."
        )
        return notes
