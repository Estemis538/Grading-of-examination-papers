"""Автоматическое исправление оформления документа.

Исходный файл не изменяется: исправленная копия сохраняется в формате DOCX.
Порядок работы:

1. Проверка исходного документа (отчёт «до»).
2. Исправление стилей — так, как сделал бы аккуратный пользователь Word:
   параметры страницы, шрифт и размер в стиле «Обычный» и параметрах
   документа по умолчанию, выравнивание/отступ/интервал основного текста
   в стиле «Обычный», оформление стилей заголовков. Элементы, которые не
   относятся к основному тексту (титульный лист, таблицы, списки, подписи),
   при этом сохраняют прежний вид.
3. Точечные исправления там, где стиль перекрыт прямым форматированием.
4. Текст: двойные пробелы, пробелы в начале/конце абзаца и перед знаками
   препинания, лишние пустые абзацы, точка в конце заголовка.
5. Нумерация страниц, если её нет.
6. Сохранение копии и повторная проверка (отчёт «после»).

Не исправляется автоматически то, что требует решения автора: отсутствующие
разделы, содержание текста, рисунки и формулы.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from docx.document import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor
from docx.styles.style import StyleFactory
from docx.text.paragraph import Paragraph
from docx.text.run import Run
from lxml import etree

from config.loader import StandardConfig
from core.checker import DocumentChecker
from core.document_loader import DocumentLoadError, open_document
from core.document_model import DocumentModel, ParagraphInfo, build_document_model
from core.element_classifier import ElementKind
from core.models import CheckReport
from core.rules.base import value_in
from core.rules.page_rules import _find_page_fields
from core.rules.structure_rules import normalize_title
from core.style_resolver import LineSpacing, SourceKind, w
from core.units import is_close

_ALIGNMENTS = {
    "left": WD_ALIGN_PARAGRAPH.LEFT,
    "center": WD_ALIGN_PARAGRAPH.CENTER,
    "right": WD_ALIGN_PARAGRAPH.RIGHT,
    "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
}
_THEME_FONT_ATTRS = ("asciiTheme", "hAnsiTheme", "cstheme", "eastAsiaTheme")
_FONT_KINDS = (ElementKind.BODY, ElementKind.LIST, ElementKind.TABLE_TEXT, ElementKind.HEADING, ElementKind.CAPTION)
_TEXT_KINDS = (ElementKind.BODY, ElementKind.LIST, ElementKind.HEADING, ElementKind.CAPTION, ElementKind.TABLE_TEXT)
_SPACE = "[  ]"
# Разделы, которые располагаются перед основной частью (главами) работы.
_FRONT_SECTIONS = {
    "СОДЕРЖАНИЕ", "ОГЛАВЛЕНИЕ", "ВВЕДЕНИЕ", "РЕФЕРАТ", "АННОТАЦИЯ", "ABSTRACT",
    "ПЕРЕЧЕНЬ СОКРАЩЕНИЙ", "СПИСОК СОКРАЩЕНИЙ", "ОБОЗНАЧЕНИЯ И СОКРАЩЕНИЯ", "ТЕРМИНЫ И ОПРЕДЕЛЕНИЯ",
    "ОПРЕДЕЛЕНИЯ", "НОРМАТИВНЫЕ ССЫЛКИ",
}

ProgressCallback = Callable[[int, str], None]


class FixError(Exception):
    """Исправление невозможно. Текст предназначен пользователю."""


@dataclass
class FixResult:
    source_path: Path
    output_path: Path
    before: CheckReport
    after: CheckReport
    actions: list[str] = field(default_factory=list)
    todo: list[str] = field(default_factory=list)   # что автор должен доделать сам

    @property
    def fixed_errors(self) -> int:
        return max(0, self.before.errors_count - self.after.errors_count)


def default_output_path(source: Path) -> Path:
    """«Курсовая.docx» → «Курсовая (исправлено).docx»; не перезаписывает существующие файлы."""
    candidate = source.with_name(f"{source.stem} (исправлено).docx")
    number = 2
    while candidate.exists():
        candidate = source.with_name(f"{source.stem} (исправлено {number}).docx")
        number += 1
    return candidate


# --- Низкоуровневые операции --------------------------------------------------------


def _set_fonts(rpr: etree._Element, font: str) -> None:
    """Задать гарнитуру для латиницы, кириллицы и сложных письменностей; убрать ссылки на тему."""
    fonts = rpr.get_or_add_rFonts()
    for attr in _THEME_FONT_ATTRS:
        fonts.attrib.pop(qn(f"w:{attr}"), None)
    for slot in ("ascii", "hAnsi", "cs"):
        fonts.set(qn(f"w:{slot}"), font)


def _set_size(rpr: etree._Element, size_pt: float) -> None:
    rpr.sz_val = Pt(size_pt)
    size_cs = rpr.find(qn("w:szCs"))
    if size_cs is not None:
        size_cs.set(qn("w:val"), str(int(round(size_pt * 2))))


def _apply_spacing(fmt, spacing: LineSpacing) -> None:
    if spacing.rule == "multiple":
        fmt.line_spacing = spacing.value
    else:
        fmt.line_spacing = Pt(spacing.value)
        fmt.line_spacing_rule = WD_LINE_SPACING.EXACTLY if spacing.rule == "exact" else WD_LINE_SPACING.AT_LEAST


def _apply_indent(fmt, value_mm: float) -> None:
    fmt.first_line_indent = Mm(value_mm)


def _paragraph(info: ParagraphInfo) -> Paragraph:
    return Paragraph(info.element, None)


class _Changed:
    """Отследить, изменились ли XML-элементы внутри блока: `with _Changed(el) as c: ...; if c: ...`."""

    def __init__(self, *elements: etree._Element) -> None:
        self.elements = elements
        self.before = b""
        self.changed = False

    def _dump(self) -> bytes:
        return b"".join(etree.tostring(e) for e in self.elements)

    def __enter__(self) -> "_Changed":
        self.before = self._dump()
        return self

    def __exit__(self, *exc) -> bool:
        self.changed = self._dump() != self.before
        return False

    def __bool__(self) -> bool:
        return self.changed


class _Actions:
    """Счётчики выполненных исправлений для итогового списка."""

    def __init__(self) -> None:
        self.counter: Counter[str] = Counter()

    def add(self, text: str, amount: int = 1) -> None:
        if amount:
            self.counter[text] += amount

    def lines(self) -> list[str]:
        return [f"{text} ({count})" if count > 1 else text for text, count in self.counter.items()]


# --- Исправление ---------------------------------------------------------------------


class DocumentFixer:
    def __init__(self, config: StandardConfig) -> None:
        self.config = config
        self.checker = DocumentChecker(config)
        self._problem_rules: set[str] = set()

    def _enabled(self, rule_id: str) -> bool:
        """Исправлять только то, что проверка нашла: правило включено и по нему есть замечания."""
        settings = self.config.rules.get(rule_id)
        return (settings is None or settings.enabled) and rule_id in self._problem_rules

    def fix(self, source: str | Path, output: str | Path | None = None,
            progress: ProgressCallback | None = None) -> FixResult:
        source = Path(source)
        report_progress = progress or (lambda percent, stage: None)
        output = Path(output) if output else default_output_path(source)
        if output.suffix.lower() != ".docx":
            output = output.with_suffix(".docx")
        if output.resolve() == source.resolve():
            raise FixError("Исправленный документ нельзя сохранить поверх исходного: выберите другое имя файла.")

        report_progress(5, "Открытие документа…")
        opened = open_document(source)
        if opened.is_pdf or opened.docx is None:
            raise FixError(
                "PDF нельзя исправить автоматически: в нём нет стилей и абзацев, только «напечатанные» страницы. "
                "Исправьте исходный документ Word (.docx) и сохраните PDF заново."
            )
        document = opened.docx
        model = build_document_model(document, source, self.config.skip_front_matter)
        before = self.checker.check_model(model)
        before.notes[0:0] = opened.notes
        self._problem_rules = {issue.rule_id for issue in before.issues}
        actions = _Actions()

        report_progress(25, "Исправление стилей и параметров страницы…")
        self._fix_page_setup(document, actions)
        self._fix_base_fonts(document, model, actions)
        model = self._fix_body_style(document, model, actions, source)
        self._fix_heading_styles(document, model, actions)

        report_progress(50, "Исправление отдельных абзацев…")
        model = build_document_model(document, source, self.config.skip_front_matter)
        self._fix_paragraphs(model, actions)
        self._fix_headings_direct(document, model, actions)

        report_progress(65, "Исправление пробелов и пустых строк…")
        self._fix_whitespace(model, actions)
        self._fix_empty_paragraphs(model, actions)
        self._fix_plain_section_titles(document, model, actions)

        report_progress(75, "Нумерация страниц…")
        model = build_document_model(document, source, self.config.skip_front_matter)
        self._fix_page_numbering(document, model, actions)
        todo = self._add_missing_sections(document, model, actions)
        self._drop_macros(document, actions)

        report_progress(85, "Сохранение исправленного документа…")
        try:
            output.parent.mkdir(parents=True, exist_ok=True)
            document.save(str(output))
        except OSError as error:
            raise FixError(f"Не удалось сохранить файл «{output.name}»: {error.strerror or error}") from None

        report_progress(92, "Повторная проверка…")
        try:
            after = self.checker.check(output)
        except DocumentLoadError as error:
            raise FixError(f"Исправленный документ сохранён, но не открывается для проверки: {error}") from None
        report_progress(100, "Готово")
        return FixResult(source, output, before, after, actions.lines(), todo)

    # --- Страница ------------------------------------------------------------------

    def _fix_page_setup(self, document: DocxDocument, actions: _Actions) -> None:
        page = self.config.page
        tolerances = self.config.tolerances
        for section in document.sections:
            if self._enabled("page_size"):
                landscape = (section.page_width or 0) > (section.page_height or 0)
                short, long_ = sorted((page.width_mm, page.height_mm))
                width, height = (long_, short) if landscape else (short, long_)
                current = (section.page_width.mm if section.page_width else 0,
                           section.page_height.mm if section.page_height else 0)
                if not (is_close(current[0], width, tolerances.page_size_mm)
                        and is_close(current[1], height, tolerances.page_size_mm)):
                    section.page_width, section.page_height = Mm(width), Mm(height)
                    actions.add("Установлен формат листа")
            if self._enabled("page_margins"):
                changed = False
                for side, value in page.margins_mm.items():
                    attr = f"{side}_margin"
                    current = getattr(section, attr)
                    if current is None or not is_close(current.mm, value, tolerances.margin_mm):
                        setattr(section, attr, Mm(value))
                        changed = True
                if section.gutter and section.gutter.mm > 0.05:
                    section.gutter = Mm(0)
                    changed = True
                if changed:
                    actions.add("Исправлены поля страницы")

    # --- Шрифт ---------------------------------------------------------------------

    def _fix_base_fonts(self, document: DocxDocument, model: DocumentModel, actions: _Actions) -> None:
        """Шрифт и размер основного текста — в параметрах по умолчанию и стиле «Обычный»."""
        font = self.config.body_text.font_names[0]
        size = self.config.body_text.font_sizes_pt[0]
        styles = document.styles.element
        defaults = styles.find(qn("w:docDefaults"))
        if defaults is None:
            defaults = OxmlElement("w:docDefaults")
            styles.insert(0, defaults)
        rpr_default = defaults.find(qn("w:rPrDefault"))
        if rpr_default is None:
            rpr_default = OxmlElement("w:rPrDefault")
            defaults.insert(0, rpr_default)
        rpr = rpr_default.find(qn("w:rPr"))
        if rpr is None:
            rpr = OxmlElement("w:rPr")
            rpr_default.append(rpr)

        normal_id = model.resolver.default_style_id("paragraph")
        normal = document.styles.element.get_by_id(normal_id) if normal_id else None
        targets = [rpr] + ([normal.get_or_add_rPr()] if normal is not None else [])
        if self._enabled("font_name"):
            with _Changed(*targets) as changed:
                for target in targets:
                    _set_fonts(target, font)
            if changed:
                actions.add(f"Шрифт «{font}» задан в стиле «Обычный»")
        if self._enabled("font_size"):
            with _Changed(*targets) as changed:
                for target in targets:
                    _set_size(target, size)
            if changed:
                actions.add(f"Размер {size:g} pt задан в стиле «Обычный»")

    # --- Основной текст через стиль «Обычный» -------------------------------------------

    def _fix_body_style(self, document: DocxDocument, model: DocumentModel, actions: _Actions,
                        source: Path) -> DocumentModel:
        """Выравнивание, отступ и интервал основного текста — в стиле «Обычный».

        Делается, только если основной текст набран стилем «Обычный». Абзацы,
        которые тоже наследуют этот стиль, но основным текстом не являются
        (титульный лист, таблицы, списки, подписи, содержание), сохраняют прежний вид.
        """
        normal_id = model.resolver.default_style_id("paragraph")
        body = [p for p in model.paragraphs_of(ElementKind.BODY)]
        if not normal_id or not body or sum(p.style_id == normal_id for p in body) * 2 < len(body):
            return model
        style = document.styles.element.get_by_id(normal_id)
        if style is None:
            return model

        settings = self.config.body_text
        fmt = StyleFactory(style).paragraph_format
        snapshot = _Changed(style).__enter__()
        changes = []
        if self._enabled("alignment"):
            changes.append("alignment")
            fmt.alignment = _ALIGNMENTS[settings.alignments[0]]
        if self._enabled("first_line_indent"):
            changes.append("indent")
            _apply_indent(fmt, settings.first_line_indent_mm)
        if self._enabled("line_spacing"):
            changes.append("spacing")
            fmt.line_spacing = settings.line_spacing[0]
        snapshot.__exit__(None, None, None)
        if not changes or not snapshot:
            return model
        actions.add("Выравнивание, отступ и интервал основного текста заданы в стиле «Обычный»")

        # Сохранить вид остальных абзацев, наследующих «Обычный».
        new_model = build_document_model(document, source, self.config.skip_front_matter)
        for old, new in zip(model.paragraphs, new_model.paragraphs):
            fixes_alignment = old.kind is ElementKind.BODY and not old.is_front_matter
            fixes_spacing = old.kind in (ElementKind.BODY, ElementKind.LIST) and not old.is_front_matter
            paragraph_format = _paragraph(new).paragraph_format
            if "alignment" in changes and not fixes_alignment and old.alignment.is_known \
                    and new.alignment.value != old.alignment.value:
                paragraph_format.alignment = _ALIGNMENTS[old.alignment.value]
            if "indent" in changes and not fixes_alignment and old.first_line_indent_mm.is_known \
                    and new.first_line_indent_mm.value != old.first_line_indent_mm.value:
                _apply_indent(paragraph_format, old.first_line_indent_mm.value)
            if "spacing" in changes and not fixes_spacing and old.line_spacing.is_known \
                    and new.line_spacing.value != old.line_spacing.value:
                _apply_spacing(paragraph_format, old.line_spacing.value)
        return build_document_model(document, source, self.config.skip_front_matter)

    # --- Заголовки через стили ---------------------------------------------------------

    def _fix_heading_styles(self, document: DocxDocument, model: DocumentModel, actions: _Actions) -> None:
        if not self._enabled("headings"):
            return
        normal_id = model.resolver.default_style_id("paragraph")
        usage: dict[str, set[tuple[ElementKind, int | None]]] = {}
        for paragraph in model.paragraphs:
            if paragraph.style_id:
                usage.setdefault(paragraph.style_id, set()).add((paragraph.kind, paragraph.heading_level))
        for style_id, kinds in usage.items():
            if style_id == normal_id or len(kinds) != 1:
                continue
            kind, level = next(iter(kinds))
            settings = self.config.heading_levels.get(level or 0)
            if kind is not ElementKind.HEADING or settings is None:
                continue
            style_el = document.styles.element.get_by_id(style_id)
            if style_el is None:
                continue
            style = StyleFactory(style_el)
            snapshot = _Changed(style_el).__enter__()
            style.font.size = Pt(settings.font_sizes_pt[0])
            if settings.bold is not None:
                style.font.bold = settings.bold
            if settings.all_caps:
                style.font.all_caps = True
            style.paragraph_format.alignment = _ALIGNMENTS[settings.alignments[0]]
            style.font.color.rgb = RGBColor(0, 0, 0)  # в стандартном стиле Word заголовки синие
            if settings.starts_on_new_page:
                style.paragraph_format.page_break_before = True
            if self._enabled("font_name"):
                _set_fonts(style_el.get_or_add_rPr(), self.config.body_text.font_names[0])
            if snapshot.__exit__(None, None, None) or snapshot:
                actions.add(f"Оформлен стиль заголовка {level}-го уровня")

    # --- Точечные исправления ----------------------------------------------------------

    def _fix_paragraphs(self, model: DocumentModel, actions: _Actions) -> None:
        settings = self.config.body_text
        tolerances = self.config.tolerances
        font = settings.font_names[0]
        allowed_fonts = {name.lower() for name in settings.font_names}
        table = self.config.table_text

        for paragraph in model.paragraphs_of(*_FONT_KINDS):
            fmt = _paragraph(paragraph).paragraph_format
            kind = paragraph.kind
            # Шрифт и размер фрагментов
            if kind in (ElementKind.BODY, ElementKind.LIST):
                sizes = settings.font_sizes_pt
            elif kind is ElementKind.TABLE_TEXT and table is not None:
                sizes = table.font_sizes_pt
            else:
                sizes = None
            target_size = None
            if sizes:
                target_size = settings.font_sizes_pt[0] if settings.font_sizes_pt[0] in sizes else sizes[0]
            for run_info, run_el in zip(paragraph.runs, self._run_elements(paragraph)):
                if not run_info.has_visible_text or run_el is None:
                    continue
                if self._enabled("font_name") and any(
                    not f.is_known or f.value.lower() not in allowed_fonts for f in run_info.relevant_fonts()
                ):
                    _set_fonts(run_el.get_or_add_rPr(), font)
                    actions.add("Исправлен шрифт фрагментов текста")
                size = run_info.size_pt
                if self._enabled("font_size") and target_size and (
                    not size.is_known or not value_in(size.value, sizes, tolerances.font_size_pt)
                ):
                    _set_size(run_el.get_or_add_rPr(), target_size)
                    actions.add("Исправлен размер шрифта фрагментов текста")

            # Интервал
            if self._enabled("line_spacing") and kind in (ElementKind.BODY, ElementKind.LIST, ElementKind.TABLE_TEXT):
                allowed = table.line_spacing if kind is ElementKind.TABLE_TEXT and table else settings.line_spacing
                if kind is not ElementKind.TABLE_TEXT or table is not None:
                    spacing = paragraph.line_spacing
                    if not spacing.is_known or spacing.value.rule != "multiple" or not value_in(
                        spacing.value.value, allowed, tolerances.line_spacing
                    ):
                        fmt.line_spacing = allowed[0]
                        actions.add("Исправлен межстрочный интервал абзацев")

            if kind is not ElementKind.BODY:
                continue
            # Выравнивание
            alignment = paragraph.alignment
            if self._enabled("alignment") and (not alignment.is_known or alignment.value not in settings.alignments):
                fmt.alignment = _ALIGNMENTS[settings.alignments[0]]
                actions.add("Исправлено выравнивание абзацев")
            # Отступ первой строки
            indent = paragraph.first_line_indent_mm
            if self._enabled("first_line_indent") and (
                not indent.is_known
                or not value_in(indent.value, (settings.first_line_indent_mm,), tolerances.indent_mm)
            ):
                _apply_indent(fmt, settings.first_line_indent_mm)
                if indent.source is SourceKind.DIRECT:
                    ind = paragraph.element.find(f"{w('pPr')}/{w('ind')}")
                    for attr in ("firstLineChars", "hangingChars", "hanging"):
                        if ind is not None:
                            ind.attrib.pop(w(attr), None)
                actions.add("Исправлен отступ первой строки")

    @staticmethod
    def _run_elements(paragraph: ParagraphInfo) -> list:
        """Элементы w:r в том же порядке, в каком модель собрала RunInfo (только непустые)."""
        from core.document_model import _RUN_XPATH, _run_text

        return [r for r in _RUN_XPATH(paragraph.element) if _run_text(r)]

    def _fix_headings_direct(self, document: DocxDocument, model: DocumentModel, actions: _Actions) -> None:
        if not self._enabled("headings"):
            return
        tolerance = self.config.tolerances.font_size_pt
        for heading in model.paragraphs_of(ElementKind.HEADING):
            settings = self.config.heading_levels.get(heading.heading_level or 0)
            if settings is None:
                continue
            fmt = _paragraph(heading).paragraph_format
            changed = False
            for run_info, run_el in zip(heading.runs, self._run_elements(heading)):
                if not run_info.has_visible_text:
                    continue
                run = Run(run_el, _paragraph(heading))
                if run_info.size_pt.is_known and not value_in(run_info.size_pt.value, settings.font_sizes_pt, tolerance):
                    run.font.size = Pt(settings.font_sizes_pt[0])
                    changed = True
                if settings.bold is not None and run_info.bold.value != settings.bold:
                    run.font.bold = settings.bold
                    changed = True
                if settings.all_caps and not run_info.caps.value and any(
                    ch.isalpha() and not ch.isupper() for ch in run_info.text
                ):
                    run.font.all_caps = True
                    changed = True
            if heading.alignment.is_known and heading.alignment.value not in settings.alignments:
                fmt.alignment = _ALIGNMENTS[settings.alignments[0]]
                changed = True
            if settings.starts_on_new_page and not heading.page_break_before and heading.number > 1:
                fmt.page_break_before = True
                changed = True
            if not settings.trailing_period_allowed and self._remove_trailing_period(heading):
                actions.add("Удалена точка в конце заголовка")
            if changed:
                actions.add("Исправлено оформление заголовка")

    @staticmethod
    def _remove_trailing_period(heading: ParagraphInfo) -> bool:
        stripped = heading.text.rstrip()
        if not stripped.endswith(".") or stripped.endswith(".."):
            return False
        for text_el in reversed(list(heading.element.iter(qn("w:t")))):
            value = text_el.text or ""
            if not value.strip():
                continue
            if value.rstrip().endswith("."):
                text_el.text = value.rstrip()[:-1]
                return True
            return False
        return False

    # --- Текст ------------------------------------------------------------------------

    def _fix_whitespace(self, model: DocumentModel, actions: _Actions) -> None:
        if not self._enabled("extra_spaces"):
            return
        settings = self.config.whitespace
        for paragraph in model.paragraphs_of(*_TEXT_KINDS):
            nodes = [t for t in paragraph.element.iter(qn("w:t")) if t.getparent() is not None]
            # Только текст самого абзаца (не удалённые исправления и не надписи).
            nodes = [t for t in nodes if not any(a.tag == qn("w:txbxContent") for a in t.iterancestors())]
            if not nodes:
                continue
            text = "".join(t.text or "" for t in nodes)
            delete: set[int] = set()
            if settings.check_double_spaces:
                for match in re.finditer(rf"(?<=\S){_SPACE}{{2,}}(?=\S)", text):
                    delete.update(range(match.start() + 1, match.end()))
            if settings.check_leading_trailing_spaces or paragraph.kind is ElementKind.BODY:
                lead = re.match(rf"^[  \t]+", text)
                if lead:
                    delete.update(range(lead.start(), lead.end()))
            if settings.check_leading_trailing_spaces:
                trail = re.search(r"[  \t]+$", text)
                if trail:
                    delete.update(range(trail.start(), trail.end()))
            if settings.check_space_before_punctuation:
                for match in re.finditer(r"(?<=\S) +(?=[,!?]|\.(?!\.)|[:;](?!\s))", text):
                    delete.update(range(match.start(), match.end()))
            leading_tabs = self._drop_leading_tabs(paragraph) if paragraph.kind is ElementKind.BODY else 0
            if not delete and not leading_tabs:
                continue
            position = 0
            for node in nodes:
                value = node.text or ""
                kept = "".join(ch for i, ch in enumerate(value, start=position) if i not in delete)
                position += len(value)
                if kept != value:
                    node.text = kept
                    if kept != kept.strip():
                        node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            actions.add("Удалены лишние пробелы")

    @staticmethod
    def _drop_leading_tabs(paragraph: ParagraphInfo) -> int:
        """Табуляция в начале абзаца вместо отступа первой строки."""
        removed = 0
        for run in paragraph.element.iter(qn("w:r")):
            for child in list(run):
                if child.tag == qn("w:tab"):
                    run.remove(child)
                    removed += 1
                elif child.tag == qn("w:t") and (child.text or "").strip():
                    return removed
        return removed

    def _fix_empty_paragraphs(self, model: DocumentModel, actions: _Actions) -> None:
        if not self._enabled("empty_paragraphs"):
            return
        limit = self.config.whitespace.max_consecutive_empty_paragraphs
        group: list[ParagraphInfo] = []

        def flush() -> None:
            if len(group) > limit:
                for paragraph in group[limit:]:
                    element = paragraph.element
                    if element.find(f"{w('pPr')}/{w('sectPr')}") is None and element.getparent() is not None:
                        element.getparent().remove(element)
                        actions.add("Удалены лишние пустые абзацы")
            group.clear()

        for paragraph in model.paragraphs:
            if paragraph.in_table or paragraph.is_front_matter:
                continue
            if paragraph.kind is ElementKind.EMPTY:
                group.append(paragraph)
            else:
                flush()
        flush()

    def _fix_plain_section_titles(self, document: DocxDocument, model: DocumentModel, actions: _Actions) -> None:
        """Название обязательного раздела набрано обычным текстом — применить стиль «Заголовок 1»."""
        if not self._enabled("required_sections"):
            return
        heading_style_id = self._heading_style_id(document)
        wanted = {normalize_title(t) for s in self.config.structure.required_sections for t in s.all_titles}
        for paragraph in model.paragraphs:
            if paragraph.in_table or paragraph.kind in (ElementKind.HEADING, ElementKind.TOC):
                continue
            if paragraph.text.strip() and normalize_title(paragraph.text) in wanted:
                paragraph.element.get_or_add_pPr().style = heading_style_id
                actions.add("Название раздела оформлено стилем «Заголовок 1»")

    # --- Отсутствующие разделы -----------------------------------------------------

    def _add_missing_sections(self, document: DocxDocument, model: DocumentModel, actions: _Actions) -> list[str]:
        """Добавить заголовки обязательных разделов, которых нет в документе.

        Раздел ставится на своё место по порядку из шаблона. Под заголовком —
        заготовка, выделенная жёлтым: текст раздела должен написать автор.
        Для «Содержания» вставляется поле автоматического оглавления.
        Возвращает список того, что автору нужно доделать.
        """
        if not self._enabled("required_sections"):
            return []
        required = self.config.structure.required_sections
        candidates = [p for p in model.paragraphs
                      if not p.in_table and p.kind is not ElementKind.TOC and p.text.strip()]
        found: list[ParagraphInfo | None] = []
        for section in required:
            wanted = {normalize_title(t) for t in section.all_titles}
            found.append(next((p for p in candidates if normalize_title(p.text) in wanted), None))
        if all(found):
            return []

        # Начало основной части: первая глава (заголовок, не являющийся обязательным разделом).
        # Разделы, которые по смыслу стоят перед ней (содержание, введение и т. п.), вставляются до неё.
        all_required = {normalize_title(t) for section in required for t in section.all_titles}
        main_start = next(
            (p for p in model.paragraphs
             if p.kind is ElementKind.HEADING and not p.is_front_matter and not p.in_table
             and normalize_title(p.text) not in all_required),
            None,
        )

        body = document.element.body
        heading_style_id = self._heading_style_id(document)
        todo: list[str] = []
        toc_added = False
        for index, section in enumerate(required):
            if found[index] is not None:
                continue
            anchor = next((f for f in found[index + 1:] if f is not None), None)
            if main_start is not None and normalize_title(section.title) in _FRONT_SECTIONS and (
                anchor is None or anchor.number > main_start.number
            ):
                anchor = main_start
            anchor_el = self._top_level(anchor.element, body) if anchor is not None else None
            is_toc = normalize_title(section.title) in ("СОДЕРЖАНИЕ", "ОГЛАВЛЕНИЕ")

            heading = self._new_paragraph(body, anchor_el)
            heading.get_or_add_pPr().style = heading_style_id
            self._format_new_heading(Paragraph(heading, None), section.title)
            filler = self._new_paragraph(body, anchor_el)
            filler_paragraph = Paragraph(filler, None)
            if is_toc:
                _add_toc_field(filler_paragraph)
                toc_added = True
                todo.append("Обновите содержание: щёлкните по нему правой кнопкой → «Обновить поле» "
                            "(Word обычно предлагает это сам при открытии).")
            else:
                run = filler_paragraph.add_run(f"[Напишите здесь текст раздела «{section.title}».]")
                run.font.highlight_color = 7  # WD_COLOR_INDEX.YELLOW
                # Пустой фрагмент без выделения в конце: иначе LibreOffice переносит выделение
                # последнего абзаца документа на номер страницы в колонтитуле.
                filler_paragraph.add_run("")
                todo.append(f"Напишите текст раздела «{section.title}» — на его месте выделенная жёлтым заготовка.")
            self._format_new_body(filler_paragraph)
            actions.add(f"Добавлен раздел «{section.title}»")

        if toc_added:
            settings = document.settings.element
            update = settings.find(qn("w:updateFields"))
            if update is None:
                update = OxmlElement("w:updateFields")
                settings.append(update)
            update.set(qn("w:val"), "true")
        return todo

    @staticmethod
    def _top_level(element: etree._Element, body: etree._Element) -> etree._Element:
        while element.getparent() is not None and element.getparent() is not body:
            element = element.getparent()
        return element

    @staticmethod
    def _new_paragraph(body: etree._Element, before: etree._Element | None) -> etree._Element:
        paragraph = OxmlElement("w:p")
        if before is not None:
            before.addprevious(paragraph)
        elif len(body) and body[-1].tag == qn("w:sectPr"):
            body[-1].addprevious(paragraph)
        else:
            body.append(paragraph)
        return paragraph

    def _format_new_heading(self, paragraph: Paragraph, title: str) -> None:
        settings = self.config.heading_levels.get(1)
        run = paragraph.add_run(title)
        _set_fonts(run._r.get_or_add_rPr(), self.config.body_text.font_names[0])
        run.font.color.rgb = RGBColor(0, 0, 0)
        fmt = paragraph.paragraph_format
        fmt.first_line_indent = Mm(0)
        if settings is None:
            return
        run.font.size = Pt(settings.font_sizes_pt[0])
        if settings.bold is not None:
            run.font.bold = settings.bold
        if settings.all_caps:
            run.font.all_caps = True
        fmt.alignment = _ALIGNMENTS[settings.alignments[0]]
        if settings.starts_on_new_page:
            fmt.page_break_before = True

    def _format_new_body(self, paragraph: Paragraph) -> None:
        settings = self.config.body_text
        fmt = paragraph.paragraph_format
        fmt.alignment = _ALIGNMENTS[settings.alignments[0]]
        _apply_indent(fmt, settings.first_line_indent_mm)
        fmt.line_spacing = settings.line_spacing[0]
        for run in paragraph.runs:
            _set_fonts(run._r.get_or_add_rPr(), settings.font_names[0])
            run.font.size = Pt(settings.font_sizes_pt[0])

    def _heading_style_id(self, document: DocxDocument) -> str:
        """Стиль «Заголовок 1»; если в документе его нет — создать по требованиям шаблона."""
        try:
            return document.styles["Heading 1"].style_id
        except KeyError:
            pass
        from docx.enum.style import WD_STYLE_TYPE

        style = document.styles.add_style("Heading 1", WD_STYLE_TYPE.PARAGRAPH)
        style.element.get_or_add_pPr()._insert_outlineLvl(OxmlElement("w:outlineLvl")).set(qn("w:val"), "0")
        style.paragraph_format.keep_with_next = True
        style.font.color.rgb = RGBColor(0, 0, 0)
        settings = self.config.heading_levels.get(1)
        if settings is not None:
            style.font.size = Pt(settings.font_sizes_pt[0])
            if settings.bold is not None:
                style.font.bold = settings.bold
            if settings.all_caps:
                style.font.all_caps = True
            style.paragraph_format.alignment = _ALIGNMENTS[settings.alignments[0]]
            style.paragraph_format.first_line_indent = Mm(0)
            style.paragraph_format.page_break_before = settings.starts_on_new_page
        _set_fonts(style.element.get_or_add_rPr(), self.config.body_text.font_names[0])
        return style.style_id

    # --- Нумерация страниц ----------------------------------------------------------------

    def _fix_page_numbering(self, document: DocxDocument, model: DocumentModel, actions: _Actions) -> None:
        settings = self.config.page_numbering
        if not settings.required or not self._enabled("page_numbering"):
            return
        alignment = _ALIGNMENTS[settings.alignments[0]]
        position = "header" if settings.position == "header" else "footer"

        def has_field(part_element) -> bool:
            return bool(_find_page_fields(part_element))

        for index, section in enumerate(document.sections):
            part = section.header if position == "header" else section.footer
            if index > 0 and part.is_linked_to_previous:
                continue  # наследует колонтитул предыдущего раздела
            if not has_field(part._element):
                paragraph = part.paragraphs[0] if part.paragraphs and not part.paragraphs[0].text.strip() \
                    else part.add_paragraph()
                _add_page_field(paragraph)
                paragraph.paragraph_format.alignment = alignment
                actions.add("Добавлена нумерация страниц")
            else:
                for field in _find_page_fields(part._element):
                    if field.paragraph is None or field.in_text_box:
                        continue
                    current = model.resolver.alignment(field.paragraph)
                    if current.is_known and current.value not in settings.alignments:
                        Paragraph(field.paragraph, None).paragraph_format.alignment = alignment
                        actions.add("Исправлено выравнивание номера страницы")

        if settings.title_page_without_number and document.sections:
            first = document.sections[0]
            if not first.different_first_page_header_footer:
                first.different_first_page_header_footer = True
                actions.add("Убран номер страницы с титульного листа")
            first_part = first.first_page_header if position == "header" else first.first_page_footer
            for field in _find_page_fields(first_part._element):
                if field.paragraph is not None and field.paragraph.getparent() is not None:
                    for child in list(field.paragraph):
                        if child.tag != qn("w:pPr"):
                            field.paragraph.remove(child)
                    actions.add("Убран номер страницы с титульного листа")

    @staticmethod
    def _drop_macros(document: DocxDocument, actions: _Actions) -> None:
        """Макросы недопустимы в .docx: Word не откроет такой файл. Их часть удаляется."""
        for rel_id, rel in list(document.part.rels.items()):
            if rel.reltype.endswith("/vbaProject") and not rel.is_external:
                del document.part.rels[rel_id]
                actions.add("Удалены макросы (формат .docx их не поддерживает)")


def _add_toc_field(paragraph: Paragraph) -> None:
    """Поле оглавления (как Ссылки → Оглавление). Word заполнит его при обновлении полей."""
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    begin.set(qn("w:dirty"), "true")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = ' TOC \\o "1-3" \\h \\z \\u '
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    run._r.append(begin)
    run._r.append(instr)
    run._r.append(separate)
    paragraph.add_run("Обновите содержание: правая кнопка мыши → «Обновить поле».")
    end_run = paragraph.add_run()
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    end_run._r.append(end)


def _add_page_field(paragraph: Paragraph) -> None:
    """Поле PAGE — как при вставке номера страницы в Word."""
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = " PAGE   \\* MERGEFORMAT "
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    run._r.append(begin)
    run._r.append(instr)
    run._r.append(separate)
    paragraph.add_run("1")
    end_run = paragraph.add_run()
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    end_run._r.append(end)
