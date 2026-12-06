"""Правила: межстрочный интервал, выравнивание, отступ первой строки."""

from __future__ import annotations

from core.document_model import DocumentModel
from core.element_classifier import ElementKind
from core.rules.base import BaseRule, alignments_text, join_alternatives, value_in
from config.loader import ALIGNMENT_LABELS
from core.style_resolver import LineSpacing
from core.units import format_mm, format_number


def _spacing_text(values: tuple[float, ...]) -> str:
    return join_alternatives([LineSpacing("multiple", v).describe() for v in values])


class LineSpacingRule(BaseRule):
    rule_id = "line_spacing"
    title = "Межстрочный интервал"

    def check(self, document: DocumentModel) -> int:
        tolerance = self.config.tolerances.line_spacing
        checked = 0
        for paragraph in document.paragraphs_of(ElementKind.BODY, ElementKind.LIST, ElementKind.TABLE_TEXT):
            if paragraph.kind is ElementKind.TABLE_TEXT:
                if self.config.table_text is None:
                    continue
                allowed, what = self.config.table_text.line_spacing, "в таблице "
            else:
                allowed, what = self.config.body_text.line_spacing, ""
            checked += 1
            spacing = paragraph.line_spacing
            if not spacing.is_known:
                self.unverifiable(
                    f"Не удалось определить межстрочный интервал: {spacing.uncertain_reason}.",
                    f"Установите интервал {_spacing_text(allowed)} в стиле абзаца.",
                    paragraph.location(),
                )
                continue
            value: LineSpacing = spacing.value
            if value.rule != "multiple":
                # Значение задано в пунктах: тип настройки отличается от требуемого,
                # но визуально интервал может совпадать — поэтому предупреждение.
                self.advisory(
                    f"Межстрочный интервал {what}задан как «{value.describe()}», а требуется {_spacing_text(allowed)}. "
                    "Фиксированный интервал отображается по-разному в зависимости от размера шрифта.",
                    spacing.fix_hint("межстрочный интервал (Абзац → Интервал → Междустрочный → Множитель)"),
                    paragraph.location(),
                )
            elif not value_in(value.value, allowed, tolerance):
                self.violation(
                    f"Межстрочный интервал {what}{value.describe()}, требуется {_spacing_text(allowed)}.",
                    spacing.fix_hint("межстрочный интервал"),
                    paragraph.location(),
                )
        return checked


class AlignmentRule(BaseRule):
    rule_id = "alignment"
    title = "Выравнивание абзацев"

    def check(self, document: DocumentModel) -> int:
        allowed = self.config.body_text.alignments
        checked = 0
        for paragraph in document.paragraphs_of(ElementKind.BODY):
            checked += 1
            alignment = paragraph.alignment
            if not alignment.is_known:
                self.unverifiable(
                    f"Не удалось определить выравнивание: {alignment.uncertain_reason}.",
                    f"Установите выравнивание {alignments_text(allowed)}.",
                    paragraph.location(),
                )
            elif alignment.value not in allowed:
                self.violation(
                    f"Выравнивание {ALIGNMENT_LABELS[alignment.value]}, требуется {alignments_text(allowed)}.",
                    alignment.fix_hint("тип выравнивания"),
                    paragraph.location(),
                )
        return checked


class FirstLineIndentRule(BaseRule):
    rule_id = "first_line_indent"
    title = "Отступ первой строки"

    def check(self, document: DocumentModel) -> int:
        expected = self.config.body_text.first_line_indent_mm
        tolerance = self.config.tolerances.indent_mm
        checked = 0
        for paragraph in document.paragraphs_of(ElementKind.BODY):
            checked += 1
            indent = paragraph.first_line_indent_mm
            if not indent.is_known:
                self.unverifiable(
                    f"Не удалось определить отступ первой строки: {indent.uncertain_reason}.",
                    f"Задайте отступ первой строки {format_mm(expected)} в миллиметрах (Абзац → Отступ → Первая строка).",
                    paragraph.location(),
                )
                continue
            value = indent.value
            if value_in(value, (expected,), tolerance):
                continue
            if abs(value) < 0.05 and paragraph.text[:1] in ("\t", " "):
                self.violation(
                    "Абзацный отступ сделан пробелами или табуляцией вместо настройки абзаца.",
                    f"Удалите пробелы/табуляцию в начале абзаца и задайте отступ первой строки {format_mm(expected)} "
                    "в параметрах абзаца или стиля.",
                    paragraph.location(),
                )
            elif value < 0:
                self.violation(
                    f"Задан выступ первой строки {format_mm(-value)}, требуется отступ {format_mm(expected)}.",
                    indent.fix_hint("отступ первой строки"),
                    paragraph.location(),
                )
            else:
                self.violation(
                    f"Отступ первой строки {format_mm(value)}, требуется {format_mm(expected)} "
                    f"(допуск ±{format_number(tolerance)} мм).",
                    indent.fix_hint("отступ первой строки"),
                    paragraph.location(),
                )
        return checked
