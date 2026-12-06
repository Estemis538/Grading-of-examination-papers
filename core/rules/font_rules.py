"""Правила: гарнитура и размер шрифта."""

from __future__ import annotations

from core.document_model import DocumentModel, ParagraphInfo
from core.element_classifier import ElementKind
from core.rules.base import BaseRule, join_alternatives, sizes_text, value_in
from core.units import format_number

_FONT_CHECK_KINDS = (
    ElementKind.BODY,
    ElementKind.LIST,
    ElementKind.TABLE_TEXT,
    ElementKind.HEADING,
    ElementKind.CAPTION,
)


class FontNameRule(BaseRule):
    rule_id = "font_name"
    title = "Гарнитура шрифта"

    def check(self, document: DocumentModel) -> int:
        allowed = self.config.body_text.font_names
        allowed_lower = {name.lower() for name in allowed}
        allowed_text = join_alternatives([f"«{name}»" for name in allowed])
        checked = 0
        for paragraph in document.paragraphs_of(*_FONT_CHECK_KINDS):
            checked += 1
            reported: set[tuple[str, str]] = set()
            for run in paragraph.visible_runs:
                for font in run.relevant_fonts():
                    if not font.is_known:
                        key = ("?", font.uncertain_reason)
                        if key not in reported:
                            reported.add(key)
                            self.unverifiable(
                                f"Не удалось определить шрифт: {font.uncertain_reason}.",
                                f"Явно задайте шрифт {allowed_text} в стиле абзаца, чтобы результат не зависел от темы.",
                                paragraph.location(),
                            )
                    elif font.value.lower() not in allowed_lower:
                        message = f"Шрифт «{font.value}», требуется {allowed_text}."
                        recommendation = font.fix_hint("шрифт")
                        if (message, recommendation) not in reported:
                            reported.add((message, recommendation))
                            self.violation(message, recommendation, paragraph.location())
        return checked


class FontSizeRule(BaseRule):
    rule_id = "font_size"
    title = "Размер шрифта"

    def _allowed_sizes(self, paragraph: ParagraphInfo) -> tuple[tuple[float, ...], str] | None:
        if paragraph.kind in (ElementKind.BODY, ElementKind.LIST):
            return self.config.body_text.font_sizes_pt, "основного текста"
        if paragraph.kind is ElementKind.TABLE_TEXT and self.config.table_text is not None:
            return self.config.table_text.font_sizes_pt, "текста в таблице"
        return None

    def check(self, document: DocumentModel) -> int:
        tolerance = self.config.tolerances.font_size_pt
        checked = 0
        for paragraph in document.paragraphs_of(ElementKind.BODY, ElementKind.LIST, ElementKind.TABLE_TEXT):
            requirement = self._allowed_sizes(paragraph)
            if requirement is None:
                continue
            allowed, what = requirement
            checked += 1
            reported: set[str] = set()
            for run in paragraph.visible_runs:
                size = run.size_pt
                if not size.is_known:
                    if "?" not in reported:
                        reported.add("?")
                        self.unverifiable(
                            f"Не удалось определить размер шрифта: {size.uncertain_reason}.",
                            f"Явно задайте размер {sizes_text(allowed)} в стиле абзаца.",
                            paragraph.location(),
                        )
                    continue
                if value_in(size.value, allowed, tolerance):
                    continue
                message = f"Размер шрифта {what} {format_number(size.value)} pt, требуется {sizes_text(allowed)}."
                if message not in reported:
                    reported.add(message)
                    self.violation(message, size.fix_hint("размер шрифта"), paragraph.location())
        return checked
