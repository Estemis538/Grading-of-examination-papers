"""Правила проверки PDF-документов.

Идентификаторы правил совпадают с правилами DOCX, поэтому включение,
отключение и уровень важности в шаблоне требований действуют на оба формата.

Значения, восстановленные по геометрии (поля, интервал, отступ,
выравнивание), являются оценками. Нарушение фиксируется, только если
отклонение явно больше погрешности оценки; в тексте сообщения
используется знак «≈».
"""

from __future__ import annotations

import statistics
from typing import ClassVar

from config.loader import ALIGNMENT_LABELS, HeadingLevelSettings, RequiredSection
from core.models import Location
from core.pdf_model import (
    PdfDocumentModel,
    PdfKind,
    PdfLine,
    PdfPage,
    PdfParagraph,
    _starts_with_marker,
    font_key,
    is_symbol_font,
    mm_to_pt,
    pt_to_mm,
)
from core.rules.base import BaseRule, alignments_text, join_alternatives, sizes_text, value_in
from core.rules.page_rules import _format_name
from core.rules.structure_rules import normalize_title
from core.units import format_number

# Погрешности оценок по геометрии PDF (сверх допусков из шаблона).
_MARGIN_ESTIMATE_MM = 1.0
_INDENT_ESTIMATE_MM = 0.7
_SPACING_ESTIMATE = 0.12
_HORIZONTAL_TOLERANCE_PT = 2.5


def _round_to(value: float, step: float) -> float:
    return round(value / step) * step


def _mm(value: float) -> str:
    return f"{format_number(_round_to(value, 0.5))} мм"


class PdfRule(BaseRule):
    """Правило проверки PDF. check() получает PdfDocumentModel."""

    pdf_note: ClassVar[str] = ""

    def check(self, document: PdfDocumentModel) -> int:  # type: ignore[override]
        raise NotImplementedError

    def _pages_text(self, pages: list[int]) -> str:
        return ", ".join(str(p) for p in pages)


def _body_paragraphs(document: PdfDocumentModel, min_lines: int = 1) -> list[PdfParagraph]:
    return [
        p for p in document.paragraphs_of(PdfKind.BODY)
        # Мелкий текст (сноски, подписи) к основному не относится.
        if len(p.lines) >= min_lines and p.size >= document.body_size * 0.75 and not p.bold
    ]


def _content_pages(document: PdfDocumentModel) -> list[PdfPage]:
    """Страницы, которые проверяются (без титульного листа, если он пропускается)."""
    front_pages = {p.page for p in document.paragraphs if p.is_front_matter}
    checked_pages = {p.page for p in document.paragraphs if not p.is_front_matter}
    return [page for page in document.pages if page.number not in front_pages - checked_pages]


# --- Страница ---------------------------------------------------------------------


class PdfPageSizeRule(PdfRule):
    rule_id = "page_size"
    title = "Формат и ориентация листа"

    def check(self, document: PdfDocumentModel) -> int:
        page_settings = self.config.page
        tolerance = self.config.tolerances.page_size_mm
        expected = sorted((page_settings.width_mm, page_settings.height_mm))
        expected_text = (
            f"{format_number(page_settings.width_mm)} × {format_number(page_settings.height_mm)} мм"
            f"{_format_name(page_settings.width_mm, page_settings.height_mm)}"
        )
        for page in document.pages:
            width, height = round(page.width_mm, 1), round(page.height_mm, 1)
            actual = sorted((width, height))
            if abs(actual[0] - expected[0]) > tolerance or abs(actual[1] - expected[1]) > tolerance:
                self.violation(
                    f"Формат листа {format_number(width)} × {format_number(height)} мм{_format_name(width, height)}, "
                    f"требуется {expected_text}.",
                    "Установите нужный размер листа в исходном документе (Макет → Размер) и заново сохраните PDF.",
                    page.location(),
                )
            orientation = "landscape" if width > height else "portrait"
            if orientation != page_settings.orientation:
                word = "альбомную" if orientation == "landscape" else "книжную"
                self.advisory(
                    f"Страница имеет {word} ориентацию. Это допустимо для крупных таблиц и рисунков, "
                    "если разрешено методическими указаниями.",
                    "Если ориентация изменена случайно, исправьте её в исходном документе (Макет → Ориентация).",
                    page.location(),
                )
        return len(document.pages)


class PdfPageMarginsRule(PdfRule):
    rule_id = "page_margins"
    title = "Поля страницы"

    _SIDES = {"left": "Левое", "right": "Правое", "top": "Верхнее", "bottom": "Нижнее"}

    def check(self, document: PdfDocumentModel) -> int:
        required = self.config.page.margins_mm
        tolerance = self.config.tolerances.margin_mm + _MARGIN_ESTIMATE_MM
        pages = [page for page in _content_pages(document) if len(page.body_lines) >= 3]
        for page in pages:
            body = page.body_lines
            estimates = {
                "left": pt_to_mm(page.left),
                "right": pt_to_mm(page.width_pt - page.right),
                "top": pt_to_mm(min(line.y0 for line in body)),
                "bottom": pt_to_mm(page.height_pt - max(line.y1 for line in body)),
            }
            for side, actual in estimates.items():
                expected = required.get(side)
                if expected is None:
                    continue
                label = self._SIDES[side]
                if actual < expected - tolerance:
                    # Текст заходит на поле — это видно однозначно.
                    self.violation(
                        f"{label} поле меньше требуемого: текст подходит к краю листа на ≈ {_mm(actual)}, "
                        f"а поле должно быть {_mm(expected)}.",
                        f"Установите {label.lower()} поле {_mm(expected)} в исходном документе "
                        "(Макет → Поля → Настраиваемые поля) и заново сохраните PDF.",
                        page.location(),
                    )
                elif side == "left" and actual > expected + tolerance and page.left_supported:
                    self.violation(
                        f"Левое поле ≈ {_mm(actual)} (по положению текста), требуется {_mm(expected)}.",
                        f"Установите левое поле {_mm(expected)} в исходном документе и заново сохраните PDF.",
                        page.location(),
                    )
                elif side == "right" and actual > expected + tolerance + 3 and page.right_supported:
                    self.advisory(
                        f"Правое поле, судя по положению текста, ≈ {_mm(actual)} (требуется {_mm(expected)}). "
                        "Если текст выровнен по ширине, поле задано неверно.",
                        f"Проверьте правое поле в исходном документе: должно быть {_mm(expected)}.",
                        page.location(),
                    )
        return len(pages)


class PdfPageNumberingRule(PdfRule):
    rule_id = "page_numbering"
    title = "Нумерация страниц"

    def _number_alignment(self, page: PdfPage, line: PdfLine) -> str:
        center = (page.left + page.right) / 2
        if abs((line.x0 + line.x1) / 2 - center) <= mm_to_pt(3):
            return "center"
        if abs(line.x1 - page.right) <= mm_to_pt(3):
            return "right"
        if abs(line.x0 - page.left) <= mm_to_pt(3):
            return "left"
        return "unknown"

    def check(self, document: PdfDocumentModel) -> int:
        settings = self.config.page_numbering
        if not settings.required:
            return 0
        place = {"footer": "внизу страницы", "header": "вверху страницы", "any": "вверху или внизу страницы"}[
            settings.position
        ]
        missing: list[int] = []
        for page in document.pages:
            numbers = page.page_number_lines
            if page.number == 1 and settings.title_page_without_number:
                if numbers:
                    self.violation(
                        "На титульном листе (страница 1) выводится номер страницы.",
                        "Включите «Особый колонтитул для первой страницы» в исходном документе "
                        "(Вставка → Номер страницы → Формат / Колонтитулы).",
                        page.location(),
                    )
                continue
            if not numbers:
                missing.append(page.number)
                continue
            line = numbers[0]
            in_footer = line.y0 > page.height_pt / 2
            if settings.position == "footer" and not in_footer or settings.position == "header" and in_footer:
                self.violation(
                    f"Номер страницы расположен не там, где требуется ({place}).",
                    f"Перенесите номер страницы {place}: Вставка → Номер страницы.",
                    page.location(),
                )
            alignment = self._number_alignment(page, line)
            if alignment != "unknown" and alignment not in settings.alignments:
                self.violation(
                    f"Номер страницы выровнен {ALIGNMENT_LABELS[alignment]}, требуется {alignments_text(settings.alignments)}.",
                    "Измените выравнивание номера страницы в колонтитуле исходного документа.",
                    page.location(),
                )
        if missing:
            for number in missing:
                self.violation(
                    f"Номер страницы не найден ({place}).",
                    "Вставьте номера страниц: Вставка → Номер страницы. Если номер есть, убедитесь, "
                    "что он стоит отдельно в колонтитуле, а не внутри текста.",
                    Location.page(number),
                )
        return len(document.pages)


# --- Шрифт -------------------------------------------------------------------------


class PdfFontNameRule(PdfRule):
    rule_id = "font_name"
    title = "Гарнитура шрифта"

    def check(self, document: PdfDocumentModel) -> int:
        allowed = self.config.body_text.font_names
        allowed_keys = {font_key(name) for name in allowed}
        checked = 0
        for paragraph in document.paragraphs_of(PdfKind.BODY, PdfKind.HEADING, PdfKind.TABLE):
            checked += 1
            reported: set[str] = set()
            for line in paragraph.lines:
                for span in line.spans:
                    if not any(ch.isalpha() for ch in span.text) or is_symbol_font(span.font):
                        continue
                    key = font_key(span.font)
                    if key in allowed_keys or key in reported:
                        continue
                    reported.add(key)
                    self.violation(
                        f"Использован шрифт «{span.font}», требуется {join_alternatives([f'«{n}»' for n in allowed])}.",
                        "Измените шрифт в исходном документе (лучше — в стиле «Обычный») и заново сохраните PDF "
                        "с внедрением шрифтов.",
                        paragraph.location(),
                    )
        return checked


class PdfFontSizeRule(PdfRule):
    rule_id = "font_size"
    title = "Размер шрифта"

    def check(self, document: PdfDocumentModel) -> int:
        body = self.config.body_text.font_sizes_pt
        table = self.config.table_text.font_sizes_pt if self.config.table_text else body
        tolerance = max(self.config.tolerances.font_size_pt, 0.25)
        checked = 0
        if document.body_size and not value_in(document.body_size, body, tolerance):
            self.violation(
                f"Основной текст набран шрифтом {format_number(document.body_size)} pt, требуется {sizes_text(body)}.",
                f"Установите размер {sizes_text(body)} в стиле «Обычный» исходного документа и заново сохраните PDF.",
                Location.document(),
            )
        for paragraph in document.paragraphs_of(PdfKind.BODY, PdfKind.TABLE):
            if paragraph.kind is PdfKind.TABLE:
                allowed = table
            elif len(paragraph.lines) >= 2:
                allowed = body
            else:
                continue  # однострочные подписи, сноски и т. п. по размеру не оцениваются
            checked += 1
            size = paragraph.size
            if size and not value_in(size, allowed, tolerance) and size != document.body_size:
                where = "Текст таблицы" if paragraph.kind is PdfKind.TABLE else "Абзац"
                self.violation(
                    f"{where}: размер шрифта {format_number(size)} pt, требуется {sizes_text(allowed)}.",
                    "Исправьте размер шрифта в исходном документе и заново сохраните PDF.",
                    paragraph.location(),
                )
        return checked


# --- Абзацы -------------------------------------------------------------------------


def _estimated_spacing(paragraph: PdfParagraph) -> float | None:
    steps = [b.baseline - a.baseline for a, b in zip(paragraph.lines, paragraph.lines[1:])]
    steps = [s for s in steps if s > 0]
    if not steps:
        return None
    line = paragraph.lines[0]
    return statistics.median(steps) / (line.size * line.line_factor)


class PdfLineSpacingRule(PdfRule):
    rule_id = "line_spacing"
    title = "Межстрочный интервал"

    def check(self, document: PdfDocumentModel) -> int:
        allowed = self.config.body_text.line_spacing
        tolerance = self.config.tolerances.line_spacing + _SPACING_ESTIMATE
        paragraphs = _body_paragraphs(document, min_lines=2)
        for paragraph in paragraphs:
            spacing = _estimated_spacing(paragraph)
            if spacing is None or value_in(spacing, allowed, tolerance):
                continue
            shown = format_number(_round_to(spacing, 0.05))
            self.violation(
                f"Межстрочный интервал ≈ {shown} (по расстоянию между строками), требуется "
                f"{join_alternatives([format_number(v) for v in allowed])}.",
                "Установите межстрочный интервал в исходном документе (Абзац → Междустрочный, лучше в стиле "
                "«Обычный») и заново сохраните PDF.",
                paragraph.location(),
            )
        return len(paragraphs)


class PdfAlignmentRule(PdfRule):
    rule_id = "alignment"
    title = "Выравнивание абзацев"

    def check(self, document: PdfDocumentModel) -> int:
        allowed = self.config.body_text.alignments
        checked = 0
        for paragraph in _body_paragraphs(document, min_lines=2):
            if paragraph.alignment is None or _starts_with_marker(paragraph.lines[0]):
                continue
            checked += 1
            if paragraph.alignment not in allowed:
                self.violation(
                    f"Абзац выровнен {ALIGNMENT_LABELS[paragraph.alignment]}, требуется {alignments_text(allowed)}.",
                    "Измените выравнивание в исходном документе (Главная → Абзац) и заново сохраните PDF.",
                    paragraph.location(),
                )
        return checked


class PdfFirstLineIndentRule(PdfRule):
    rule_id = "first_line_indent"
    title = "Отступ первой строки"

    def check(self, document: PdfDocumentModel) -> int:
        expected = self.config.body_text.first_line_indent_mm
        tolerance = self.config.tolerances.indent_mm + _INDENT_ESTIMATE_MM
        checked = 0
        for paragraph in _body_paragraphs(document, min_lines=2):
            if paragraph.continues_previous or paragraph.alignment in ("center", "right"):
                continue
            if _starts_with_marker(paragraph.lines[0]):
                continue
            checked += 1
            rest = statistics.median(line.x0 for line in paragraph.lines[1:])
            indent = pt_to_mm(paragraph.lines[0].x0 - rest)
            if abs(indent - expected) > tolerance:
                actual = "отсутствует" if abs(indent) < 0.5 else f"≈ {_mm(indent)}"
                self.violation(
                    f"Отступ первой строки {actual}, требуется {_mm(expected)}.",
                    f"Установите отступ первой строки {_mm(expected)} в исходном документе "
                    "(Абзац → Первая строка → Отступ) и заново сохраните PDF.",
                    paragraph.location(),
                )
        return checked


# --- Заголовки и структура ----------------------------------------------------------


class PdfHeadingsRule(PdfRule):
    rule_id = "headings"
    title = "Оформление заголовков"

    def _alignment(self, document: PdfDocumentModel, paragraph: PdfParagraph) -> str | None:
        if paragraph.alignment:
            return paragraph.alignment
        page = document.pages[paragraph.page - 1]
        line = paragraph.lines[0]
        if line.x0 - page.left < mm_to_pt(25):
            return "left"   # от левого края или с абзацного отступа
        return None

    def check(self, document: PdfDocumentModel) -> int:
        checked = 0
        for heading in document.paragraphs_of(PdfKind.HEADING):
            settings = self.config.heading_levels.get(heading.heading_level or 0)
            if settings is None:
                continue
            checked += 1
            self._check_heading(document, heading, settings)
        return checked

    def _check_heading(self, document: PdfDocumentModel, heading: PdfParagraph, settings: HeadingLevelSettings) -> None:
        name = f"Заголовок {heading.heading_level}-го уровня"
        location = heading.location()
        tolerance = max(self.config.tolerances.font_size_pt, 0.25)

        size = heading.size
        if not value_in(size, settings.font_sizes_pt, tolerance):
            self.violation(
                f"{name}: размер шрифта {format_number(size)} pt, требуется {sizes_text(settings.font_sizes_pt)}.",
                "Исправьте размер шрифта в стиле заголовка исходного документа.",
                location,
            )
        if settings.bold is not None and heading.bold != settings.bold:
            problem = "не выделен полужирным" if settings.bold else "выделен полужирным, а требуется обычное начертание"
            self.violation(f"{name} {problem}.", "Исправьте начертание в стиле заголовка исходного документа.", location)

        alignment = self._alignment(document, heading)
        allowed = settings.alignments
        if alignment and alignment not in allowed and not (alignment == "left" and "justify" in allowed):
            self.violation(
                f"{name}: выравнивание {ALIGNMENT_LABELS[alignment]}, требуется {alignments_text(allowed)}.",
                "Исправьте выравнивание в стиле заголовка исходного документа.",
                location,
            )

        if settings.all_caps:
            letters = [ch for ch in heading.text if ch.isalpha()]
            if letters and not all(ch.isupper() for ch in letters):
                self.violation(
                    f"{name} набран не прописными (заглавными) буквами.",
                    "Наберите заголовок прописными буквами или включите «Все прописные» в стиле заголовка.",
                    location,
                )

        stripped = heading.text.rstrip()
        if not settings.trailing_period_allowed and stripped.endswith(".") and not stripped.endswith(".."):
            self.violation(f"{name}: в конце заголовка стоит точка.", "Удалите точку в конце заголовка.", location)

        if settings.starts_on_new_page and not heading.first_on_page:
            self.violation(
                f"{name} начинается не с новой страницы.",
                "Вставьте разрыв страницы (Ctrl+Enter) перед заголовком в исходном документе.",
                location,
            )


class PdfRequiredSectionsRule(PdfRule):
    rule_id = "required_sections"
    title = "Обязательные разделы"

    def check(self, document: PdfDocumentModel) -> int:
        required = self.config.structure.required_sections
        if not required:
            return 0
        candidates = [p for p in document.paragraphs if p.kind in (PdfKind.HEADING, PdfKind.BODY)]
        found: list[tuple[int, RequiredSection]] = []
        for section in required:
            wanted = {normalize_title(title) for title in section.all_titles}
            match = next((p for p in candidates if normalize_title(p.text) in wanted), None)
            if match is not None:
                found.append((match.number, section))
                continue
            variants = ", ".join(f"«{t}»" for t in section.all_titles)
            self.violation(
                f"Не найден обязательный раздел «{section.title}».",
                f"Добавьте раздел с заголовком {variants}. Если раздел есть, проверьте точность написания заголовка.",
                Location.document(),
            )
        if self.config.structure.check_order and len(found) > 1:
            actual = [section for _, section in sorted(found, key=lambda item: item[0])]
            expected = [section for _, section in found]
            if actual != expected:
                self.advisory(
                    "Порядок разделов отличается от требуемого. Фактический порядок: "
                    + " → ".join(f"«{s.title}»" for s in actual) + ".",
                    "Расположите разделы в порядке: " + " → ".join(f"«{s.title}»" for s in expected) + ".",
                    Location.document(),
                )
        return len(required)


PDF_RULES: list[type[PdfRule]] = [
    PdfPageSizeRule,
    PdfPageMarginsRule,
    PdfFontNameRule,
    PdfFontSizeRule,
    PdfLineSpacingRule,
    PdfAlignmentRule,
    PdfFirstLineIndentRule,
    PdfHeadingsRule,
    PdfPageNumberingRule,
    PdfRequiredSectionsRule,
]

# Правила DOCX, которые для PDF выполнить невозможно: PDF не хранит пустые абзацы
# и не сохраняет пробелы так, как они набраны в исходном документе.
PDF_UNSUPPORTED_RULE_IDS = ("empty_paragraphs", "extra_spaces")
