"""Правило: оформление заголовков.

Заголовки распознаются по стилю («Заголовок 1», «Heading 2»…) или по уровню
в структуре документа. Текст, визуально похожий на заголовок, но набранный
обычным стилем, заголовком не считается — это отдельно отмечается правилом
обязательных разделов.
"""

from __future__ import annotations

from core.document_model import DocumentModel, ParagraphInfo
from core.element_classifier import ElementKind
from core.rules.base import BaseRule, alignments_text, sizes_text, value_in
from config.loader import ALIGNMENT_LABELS, HeadingLevelSettings
from core.style_resolver import display_style_name, w
from core.units import format_number


def _starts_new_page(document: DocumentModel, heading: ParagraphInfo) -> bool:
    """Достоверно ли заголовок начинается с новой страницы.

    Признаки: параметр «С новой страницы» у абзаца/стиля, разрыв страницы
    в предыдущем абзаце или разрыв раздела «со следующей страницы».
    """
    if heading.page_break_before:
        return True
    index = heading.number - 1
    for previous in reversed(document.paragraphs[:index]):
        if previous.in_table:
            return False
        if previous.has_page_break:
            return True
        if previous.ends_section:
            sect_pr = previous.element.find(f"{w('pPr')}/{w('sectPr')}")
            section_type = sect_pr.find(w("type")) if sect_pr is not None else None
            kind = section_type.get(w("val")) if section_type is not None else "nextPage"
            return kind in ("nextPage", "oddPage", "evenPage")
        if previous.kind is ElementKind.EMPTY:
            continue
        return False
    return True  # первый абзац документа


class HeadingsRule(BaseRule):
    rule_id = "headings"
    title = "Оформление заголовков"

    def check(self, document: DocumentModel) -> int:
        checked = 0
        for heading in document.paragraphs_of(ElementKind.HEADING):
            settings = self.config.heading_levels.get(heading.heading_level or 0)
            if settings is None:
                continue
            checked += 1
            self._check_heading(document, heading, settings)
        return checked

    def _check_heading(self, document: DocumentModel, heading: ParagraphInfo, settings: HeadingLevelSettings) -> None:
        level = heading.heading_level
        name = f"Заголовок {level}-го уровня"
        style = display_style_name(heading.style_name)
        location = heading.location()
        runs = heading.visible_runs

        # Размер шрифта
        reported_sizes: set[float] = set()
        for run in runs:
            size = run.size_pt
            if not size.is_known:
                if -1 not in reported_sizes:
                    reported_sizes.add(-1)
                    self.unverifiable(
                        f"{name}: не удалось определить размер шрифта ({size.uncertain_reason}).",
                        f"Задайте размер {sizes_text(settings.font_sizes_pt)} в стиле «{style}».",
                        location,
                    )
            elif not value_in(size.value, settings.font_sizes_pt, self.config.tolerances.font_size_pt):
                if size.value not in reported_sizes:
                    reported_sizes.add(size.value)
                    self.violation(
                        f"{name}: размер шрифта {format_number(size.value)} pt, требуется {sizes_text(settings.font_sizes_pt)}.",
                        size.fix_hint("размер шрифта"),
                        location,
                    )

        # Начертание
        if settings.bold is not None and runs:
            mismatched = [run for run in runs if run.bold.value != settings.bold]
            if mismatched:
                problem = "не выделен полужирным" if settings.bold else "выделен полужирным, а требуется обычное начертание"
                self.violation(
                    f"{name} {problem}.",
                    mismatched[0].bold.fix_hint("начертание (полужирный)"),
                    location,
                )

        # Выравнивание
        alignment = heading.alignment
        if alignment.is_known and alignment.value not in settings.alignments:
            self.violation(
                f"{name}: выравнивание {ALIGNMENT_LABELS[alignment.value]}, требуется {alignments_text(settings.alignments)}.",
                alignment.fix_hint("выравнивание"),
                location,
            )

        # Прописные буквы
        if settings.all_caps:
            letters = [ch for ch in heading.text if ch.isalpha()]
            caps_by_format = runs and all(run.caps.value for run in runs)
            if letters and not caps_by_format and not all(ch.isupper() for ch in letters):
                self.violation(
                    f"{name} набран не прописными (заглавными) буквами.",
                    f"Наберите заголовок прописными буквами или включите «Все прописные» в стиле «{style}» "
                    "(Шрифт → Видоизменение).",
                    location,
                )

        # Точка в конце
        stripped = heading.text.rstrip()
        if not settings.trailing_period_allowed and stripped.endswith(".") and not stripped.endswith(".."):
            self.violation(
                f"{name}: в конце заголовка стоит точка.",
                "Удалите точку в конце заголовка.",
                location,
            )

        # Новая страница
        if settings.starts_on_new_page and not _starts_new_page(document, heading):
            self.unverifiable(
                f"{name}: не удалось подтвердить, что заголовок начинается с новой страницы "
                "(не найден разрыв страницы перед ним).",
                "Вставьте разрыв страницы (Ctrl+Enter) перед заголовком или включите «С новой страницы» "
                f"в стиле «{style}» (Абзац → Положение на странице).",
                location,
            )
