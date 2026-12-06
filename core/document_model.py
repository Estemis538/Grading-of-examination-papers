"""Упрощённая модель документа для правил проверки.

Документ обходится один раз, в естественном порядке, включая абзацы
внутри таблиц и элементов управления содержимым (w:sdt — например,
автоматическое оглавление). Для каждого абзаца сразу вычисляется
фактическое форматирование. Правила работают только с этой моделью
и не разбирают XML повторно.

Ограничение: текст в надписях (текстовых полях) и сносках не проверяется.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from docx.document import Document as DocxDocument
from docx.enum.section import WD_ORIENT
from lxml import etree

from core.element_classifier import ElementKind, ParagraphFeatures, classify
from core.models import Location, LocationKind
from core.style_resolver import LineSpacing, Resolved, StyleResolver, W_NS, w
from core.units import emu_to_mm, parse_twips, twips_to_mm

M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

_NS = {"w": W_NS, "m": M_NS}
# Фрагменты текста, принадлежащие абзацу (включая гиперссылки и исправления),
# но не текст надписей, вложенных в рисунки.
_RUN_XPATH = etree.XPath(
    "./w:r | ./w:hyperlink/w:r | ./w:ins/w:r | ./w:smartTag/w:r | ./w:fldSimple/w:r"
    " | ./w:customXml/w:r | ./w:sdt/w:sdtContent/w:r | ./w:moveTo/w:r"
    " | ./w:hyperlink/w:ins/w:r | ./w:ins/w:hyperlink/w:r",
    namespaces=_NS,
)
_HAS_MATH_XPATH = etree.XPath("./m:oMath | ./m:oMathPara | .//w:r/m:oMath", namespaces=_NS)

PREVIEW_LENGTH = 60

# progress(обработано_абзацев, всего_абзацев_примерно)
ProgressCallback = Callable[[int, int], None]


@dataclass
class RunInfo:
    """Фрагмент текста с одинаковым форматированием."""

    text: str
    font_ascii: Resolved[str]
    font_hansi: Resolved[str]
    size_pt: Resolved[float]
    bold: Resolved[bool]
    caps: Resolved[bool]

    @property
    def has_visible_text(self) -> bool:
        return bool(self.text.strip())

    def relevant_fonts(self) -> list[Resolved[str]]:
        """Шрифты, которыми фактически отображается текст фрагмента.

        Word выбирает шрифт по символам: для латиницы (коды 0–127) —
        атрибут ascii, для кириллицы и прочих европейских символов — hAnsi.
        """
        fonts: list[Resolved[str]] = []
        visible = [ch for ch in self.text if not ch.isspace()]
        if any(ord(ch) < 128 for ch in visible):
            fonts.append(self.font_ascii)
        if any(ord(ch) >= 128 for ch in visible):
            fonts.append(self.font_hansi)
        return fonts


@dataclass
class ParagraphInfo:
    number: int                      # порядковый номер абзаца в документе (с 1)
    element: etree._Element
    text: str
    style_id: str | None
    style_name: str
    kind: ElementKind
    heading_level: int | None
    in_table: bool
    table_number: int | None
    table_style_id: str | None
    section_number: int
    in_toc: bool
    is_numbered: bool
    has_page_break: bool
    ends_section: bool
    page_break_before: bool
    alignment: Resolved[str]
    first_line_indent_mm: Resolved[float]
    line_spacing: Resolved[LineSpacing]
    runs: list[RunInfo] = field(default_factory=list)
    context_heading: str = ""
    is_front_matter: bool = False

    @property
    def preview(self) -> str:
        text = " ".join(self.text.split())
        if len(text) > PREVIEW_LENGTH:
            text = text[: PREVIEW_LENGTH - 1].rstrip() + "…"
        return text

    @property
    def visible_runs(self) -> list[RunInfo]:
        return [run for run in self.runs if run.has_visible_text]

    def location(self) -> Location:
        context_parts = []
        if self.in_table and self.table_number:
            context_parts.append(f"в таблице {self.table_number}")
        if self.context_heading:
            context_parts.append(f"раздел «{self.context_heading}»")
        return Location(
            kind=LocationKind.PARAGRAPH,
            number=self.number,
            text_preview=self.preview,
            context=", ".join(context_parts),
        )


@dataclass
class SectionInfo:
    """Секция (раздел Word): свои параметры страницы и колонтитулы."""

    number: int
    element: etree._Element
    page_width_mm: float | None
    page_height_mm: float | None
    orientation: str                         # "portrait" / "landscape"
    margins_mm: dict[str, float | None]
    gutter_mm: float
    different_first_page: bool
    # Фактически действующие колонтитулы (с учётом наследования от
    # предыдущих секций): {"default" | "first" | "even": элемент части}.
    headers: dict[str, etree._Element] = field(default_factory=dict)
    footers: dict[str, etree._Element] = field(default_factory=dict)

    def location(self) -> Location:
        return Location.section(self.number)


@dataclass
class DocumentModel:
    path: Path
    resolver: StyleResolver
    paragraphs: list[ParagraphInfo]
    sections: list[SectionInfo]
    tables_count: int
    even_and_odd_headers: bool
    mirror_margins: bool
    has_text_boxes: bool
    front_matter_count: int = 0

    def paragraphs_of(self, *kinds: ElementKind, include_front_matter: bool = False) -> Iterator[ParagraphInfo]:
        for paragraph in self.paragraphs:
            if paragraph.kind in kinds and (include_front_matter or not paragraph.is_front_matter):
                yield paragraph

    @property
    def headings(self) -> list[ParagraphInfo]:
        return [p for p in self.paragraphs if p.kind is ElementKind.HEADING]


# --- Построение модели --------------------------------------------------------


def _run_text(run: etree._Element) -> str:
    """Текст фрагмента: только непосредственные дочерние элементы w:r."""
    parts: list[str] = []
    for child in run:
        tag = child.tag
        if tag == w("t"):
            parts.append(child.text or "")
        elif tag == w("tab") or tag == w("ptab"):
            parts.append("\t")
        elif tag in (w("br"), w("cr")):
            if child.get(w("type")) not in ("page", "column"):
                parts.append("\n")
        elif tag == w("noBreakHyphen"):
            parts.append("-")
    return "".join(parts)


def _run_has(run: etree._Element, *tags: str) -> bool:
    return any(run.find(w(tag)) is not None for tag in tags)


def _table_rows(container: etree._Element) -> Iterator[etree._Element]:
    """Строки таблицы, в том числе обёрнутые в элементы управления содержимым."""
    for child in container:
        if child.tag == w("tr"):
            yield child
        elif child.tag == w("sdt"):
            content = child.find(w("sdtContent"))
            if content is not None:
                yield from _table_rows(content)
        elif child.tag == w("customXml"):
            yield from _table_rows(child)


def _is_toc_sdt(sdt: etree._Element) -> bool:
    gallery = sdt.find(f"{w('sdtPr')}/{w('docPartObj')}/{w('docPartGallery')}")
    return gallery is not None and "table of contents" in (gallery.get(w("val")) or "").lower()


class _ModelBuilder:
    def __init__(
        self,
        document: DocxDocument,
        path: Path,
        skip_front_matter: bool,
        progress: ProgressCallback | None,
    ) -> None:
        self.document = document
        self.path = path
        self.skip_front_matter = skip_front_matter
        self.progress = progress
        self.resolver = StyleResolver(document)
        self.paragraphs: list[ParagraphInfo] = []
        self.tables_count = 0
        self.section_number = 1
        self.current_heading = ""
        self.total_paragraphs_estimate = 0
        self.default_table_style = self.resolver.default_style_id("table")

    # Обход ------------------------------------------------------------------

    def _walk(
        self,
        container: etree._Element,
        table_number: int | None,
        table_style_id: str | None,
        in_toc: bool,
        top_level: bool,
    ) -> None:
        for child in container:
            tag = child.tag
            if tag == w("p"):
                self._add_paragraph(child, table_number, table_style_id, in_toc, top_level)
            elif tag == w("tbl"):
                self._walk_table(child, in_toc)
            elif tag == w("sdt"):
                content = child.find(w("sdtContent"))
                if content is not None:
                    self._walk(content, table_number, table_style_id, in_toc or _is_toc_sdt(child), top_level)
            elif tag == w("customXml"):
                self._walk(child, table_number, table_style_id, in_toc, top_level)

    def _walk_table(self, table: etree._Element, in_toc: bool) -> None:
        self.tables_count += 1
        number = self.tables_count
        style_el = table.find(f"{w('tblPr')}/{w('tblStyle')}")
        style_id = style_el.get(w("val")) if style_el is not None else self.default_table_style
        if style_id and not self.resolver.style_exists(style_id):
            style_id = None
        for row in _table_rows(table):
            for cell in row.iterchildren(w("tc")):
                self._walk(cell, number, style_id, in_toc, top_level=False)

    def _add_paragraph(
        self,
        p: etree._Element,
        table_number: int | None,
        table_style_id: str | None,
        in_toc: bool,
        top_level: bool,
    ) -> None:
        resolver = self.resolver
        run_elements = _RUN_XPATH(p)
        text = "".join(_run_text(r) for r in run_elements)
        style_id = resolver.paragraph_style_id(p)
        style_name = resolver.style_name(style_id) or ""
        in_table = table_number is not None
        ends_section = p.find(f"{w('pPr')}/{w('sectPr')}") is not None

        features = ParagraphFeatures(
            text=text,
            style_name=style_name,
            outline_level=resolver.outline_level(p, table_style_id),
            in_table=in_table,
            in_toc=in_toc,
            is_numbered=resolver.is_numbered(p),
            has_drawing=any(_run_has(r, "drawing", "pict", "object") for r in run_elements),
            has_math=bool(_HAS_MATH_XPATH(p)),
            has_page_break=any(
                br.get(w("type")) == "page" for r in run_elements for br in r.iterchildren(w("br"))
            ),
            ends_section=ends_section,
        )
        kind, heading_level = classify(features)

        runs = []
        for r in run_elements:
            run_text = _run_text(r)
            if not run_text:
                continue
            runs.append(
                RunInfo(
                    text=run_text,
                    font_ascii=resolver.font_name(r, style_id, "ascii", table_style_id),
                    font_hansi=resolver.font_name(r, style_id, "hAnsi", table_style_id),
                    size_pt=resolver.font_size_pt(r, style_id, table_style_id),
                    bold=resolver.toggle(r, style_id, "b", table_style_id),
                    caps=resolver.toggle(r, style_id, "caps", table_style_id),
                )
            )

        if kind is ElementKind.HEADING:
            self.current_heading = " ".join(text.split())[:PREVIEW_LENGTH]

        self.paragraphs.append(
            ParagraphInfo(
                number=len(self.paragraphs) + 1,
                element=p,
                text=text,
                style_id=style_id,
                style_name=style_name,
                kind=kind,
                heading_level=heading_level,
                in_table=in_table,
                table_number=table_number,
                table_style_id=table_style_id,
                section_number=self.section_number,
                in_toc=in_toc,
                is_numbered=features.is_numbered,
                has_page_break=features.has_page_break,
                ends_section=ends_section,
                page_break_before=resolver.page_break_before(p),
                alignment=resolver.alignment(p, table_style_id),
                first_line_indent_mm=resolver.first_line_indent_mm(p, table_style_id),
                line_spacing=resolver.line_spacing(p, table_style_id),
                runs=runs,
                context_heading="" if kind is ElementKind.HEADING else self.current_heading,
            )
        )
        if top_level and ends_section:
            self.section_number += 1

        if self.progress and len(self.paragraphs) % 100 == 0:
            self.progress(len(self.paragraphs), self.total_paragraphs_estimate)

    # Секции -----------------------------------------------------------------

    def _build_sections(self) -> list[SectionInfo]:
        sections: list[SectionInfo] = []
        inherited_headers: dict[str, etree._Element] = {}
        inherited_footers: dict[str, etree._Element] = {}
        related_parts = self.document.part.related_parts

        for number, section in enumerate(self.document.sections, start=1):
            sect_pr = section._sectPr

            def resolve_refs(tag: str, inherited: dict[str, etree._Element]) -> dict[str, etree._Element]:
                refs = dict(inherited)
                for ref in sect_pr.iterchildren(w(tag)):
                    ref_type = ref.get(w("type"), "default")
                    rel_id = ref.get(f"{{{R_NS}}}id")
                    part = related_parts.get(rel_id) if rel_id else None
                    if part is not None and hasattr(part, "element"):
                        refs[ref_type] = part.element
                return refs

            inherited_headers = resolve_refs("headerReference", inherited_headers)
            inherited_footers = resolve_refs("footerReference", inherited_footers)

            def mm(length: int | None) -> float | None:
                return emu_to_mm(length) if length is not None else None

            gutter_el = sect_pr.find(w("pgMar"))
            gutter_twips = (parse_twips(gutter_el.get(w("gutter"), "0") or "0") or 0.0) if gutter_el is not None else 0.0
            title_pg = sect_pr.find(w("titlePg"))

            sections.append(
                SectionInfo(
                    number=number,
                    element=sect_pr,
                    page_width_mm=mm(section.page_width),
                    page_height_mm=mm(section.page_height),
                    orientation="landscape" if section.orientation == WD_ORIENT.LANDSCAPE else "portrait",
                    margins_mm={
                        "left": mm(section.left_margin),
                        "right": mm(section.right_margin),
                        "top": mm(section.top_margin),
                        "bottom": mm(section.bottom_margin),
                    },
                    gutter_mm=twips_to_mm(gutter_twips),
                    different_first_page=title_pg is not None
                    and (title_pg.get(w("val")) or "true").lower() not in ("0", "false", "off"),
                    headers=inherited_headers,
                    footers=inherited_footers,
                )
            )
        return sections

    # Итог -------------------------------------------------------------------

    def _mark_front_matter(self) -> int:
        if not self.skip_front_matter:
            return 0
        for index, paragraph in enumerate(self.paragraphs):
            if paragraph.kind in (ElementKind.HEADING, ElementKind.TOC) and not paragraph.in_table:
                for earlier in self.paragraphs[:index]:
                    earlier.is_front_matter = True
                return index
        return 0

    def _settings_flag(self, tag: str) -> bool:
        try:
            element = self.document.settings.element.find(w(tag))
        except Exception:  # noqa: BLE001 — части settings может не быть
            return False
        return element is not None and (element.get(w("val")) or "true").lower() not in ("0", "false", "off")

    def build(self) -> DocumentModel:
        body = self.document.element.body
        self.total_paragraphs_estimate = sum(1 for _ in body.iter(w("p")))
        self._walk(body, None, None, in_toc=False, top_level=True)
        front_matter_count = self._mark_front_matter()
        return DocumentModel(
            path=self.path,
            resolver=self.resolver,
            paragraphs=self.paragraphs,
            sections=self._build_sections(),
            tables_count=self.tables_count,
            even_and_odd_headers=self._settings_flag("evenAndOddHeaders"),
            mirror_margins=self._settings_flag("mirrorMargins"),
            has_text_boxes=body.find(f".//{w('txbxContent')}") is not None,
            front_matter_count=front_matter_count,
        )


def build_document_model(
    document: DocxDocument,
    path: str | Path,
    skip_front_matter: bool = True,
    progress: ProgressCallback | None = None,
) -> DocumentModel:
    """Построить модель документа.

    progress(обработано, всего) вызывается периодически — для индикатора хода проверки.
    """
    return _ModelBuilder(document, Path(path), skip_front_matter, progress).build()
