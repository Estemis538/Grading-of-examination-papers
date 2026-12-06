"""Модель PDF-документа для проверки оформления.

PDF — это «напечатанные» страницы: в нём нет стилей, абзацев, отступов
и полей как параметров. Есть только строки текста с координатами, шрифтом
и размером. Поэтому модель восстанавливает структуру по геометрии:

* поля страницы — по крайним положениям текста;
* абзацы — по отступу первой строки, вертикальным промежуткам и тому,
  поместилось бы первое слово следующей строки в конец предыдущей;
* межстрочный интервал — по расстоянию между базовыми линиями строк;
* выравнивание — по тому, как строки прилегают к краям текста;
* заголовки — по нумерации («1.2 Название») или совпадению с обязательными
  разделами, при условии выделения (полужирный/крупнее основного текста).

Все такие значения — оценки. Правила (core/pdf_rules.py) сообщают
об ошибке, только когда отклонение заметно больше погрешности оценки.
"""

from __future__ import annotations

import re
import statistics
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

import pymupdf

# Не выводить в консоль рекламу дополнительного пакета анализа разметки.
if hasattr(pymupdf, "no_recommend_layout"):
    pymupdf.no_recommend_layout()

from core.document_loader import CorruptedDocumentError, DocumentLoadError
from core.models import Location

PT_PER_MM = 72 / 25.4
PREVIEW_LENGTH = 60

ProgressCallback = Callable[[int, int], None]


def pt_to_mm(value: float) -> float:
    return value / PT_PER_MM


def mm_to_pt(value: float) -> float:
    return value * PT_PER_MM


# --- Шрифты ------------------------------------------------------------------------

_SUBSET_PREFIX_RE = re.compile(r"^[A-Z]{6}\+")
# Часть имени после дефиса, обозначающая начертание: «-BoldMT», «-Italic», «-36pt» (оптический размер).
# MuPDF обрезает имена шрифтов до 24 символов, поэтому достаточно совпадения начала.
_STYLE_SUFFIX_RE = re.compile(
    r"^(?:bold|italic|oblique|regular|roman|book|medium|semi|demi|light|black|heavy|condensed|"
    r"it|mt|ps|\d+pt)",
    re.IGNORECASE,
)
_CAMEL_RE = re.compile(r"(?<=[a-z])(?=[A-Z0-9])|(?<=[0-9])(?=[A-Z])")

# Шрифты специальных символов (маркеры списков, формулы): в проверке гарнитуры не участвуют.
SYMBOL_FONT_KEYS = {
    "symbol", "opensymbol", "wingdings", "wingdings2", "wingdings3", "webdings",
    "cambriamath", "mtextra", "stixmath", "latinmodernmath", "mathematicalpi", "zapfdingbats",
}

# Высота строки при одинарном интервале в долях кегля (по метрикам шрифтов).
# Word и LibreOffice считают «одинарный» интервал именно так, поэтому
# множитель интервала = шаг строк / (кегль × коэффициент).
_LINE_HEIGHT = {
    "timesnewroman": 1.149, "liberationserif": 1.149, "tinos": 1.149, "times": 1.149,
    "arial": 1.149, "liberationsans": 1.149, "arimo": 1.149, "helvetica": 1.149,
    "calibri": 1.221, "carlito": 1.221,
    "cambria": 1.172, "caladea": 1.172,
    "couriernew": 1.133, "liberationmono": 1.133, "cousine": 1.133,
    "georgia": 1.136, "verdana": 1.215, "tahoma": 1.207,
}


def font_key(name: str) -> str:
    """Ключ для сравнения названий шрифтов: без регистра, пробелов и дефисов."""
    return re.sub(r"[\s\-_]", "", name).lower()


def normalize_font_name(raw: str) -> str:
    """«ABCDEF+TimesNewRomanPS-BoldMT» → «Times New Roman»."""
    name = _SUBSET_PREFIX_RE.sub("", raw or "").strip()
    name = name.split(",")[0]                       # «TimesNewRoman,Bold»
    if "-" in name:
        base, style = name.rsplit("-", 1)
        if _STYLE_SUFFIX_RE.match(style):
            name = base
    for suffix in ("PSMT", "MT", "PS"):
        if name.endswith(suffix) and len(name) > len(suffix) + 2:
            name = name[: -len(suffix)]
    if " " not in name:
        name = _CAMEL_RE.sub(" ", name)
    return " ".join(name.split()) or raw


def is_symbol_font(name: str) -> bool:
    key = font_key(name)
    return key in SYMBOL_FONT_KEYS or key.endswith("math")


def line_height_factor(font: str, ascender: float, descender: float) -> float:
    known = _LINE_HEIGHT.get(font_key(font))
    if known:
        return known
    # Для прочих шрифтов — по метрикам из PDF (без межстрочного зазора шрифта).
    height = ascender - descender
    return height * 1.04 if 0.8 < height < 1.6 else 1.15


# --- Элементы модели ------------------------------------------------------------------


@dataclass
class PdfSpan:
    text: str
    font: str          # нормализованное название семейства
    raw_font: str
    size: float
    bold: bool
    ascender: float
    descender: float


@dataclass
class PdfLine:
    page: int
    x0: float          # левый край первого видимого символа, pt
    x1: float          # правый край последнего видимого символа, pt
    y0: float
    y1: float
    baseline: float
    spans: list[PdfSpan]
    first_word_width: float
    in_table: bool = False

    @property
    def text(self) -> str:
        return "".join(span.text for span in self.spans)

    @property
    def visible_spans(self) -> list[PdfSpan]:
        return [s for s in self.spans if s.text.strip() and not is_symbol_font(s.font)]

    def _weighted(self, attribute: str):
        counter: Counter = Counter()
        for span in self.visible_spans or self.spans:
            counter[getattr(span, attribute)] += len(span.text.strip()) or 1
        return counter.most_common(1)[0][0] if counter else None

    @property
    def size(self) -> float:
        value = self._weighted("size")
        return round(value * 2) / 2 if value else 0.0

    @property
    def font(self) -> str:
        return self._weighted("font") or ""

    @property
    def bold(self) -> bool:
        spans = self.visible_spans
        return bool(spans) and all(span.bold for span in spans)

    @property
    def line_factor(self) -> float:
        spans = self.visible_spans or self.spans
        main = max(spans, key=lambda s: len(s.text))
        return line_height_factor(main.font, main.ascender, main.descender)


class PdfKind(Enum):
    BODY = "body"
    HEADING = "heading"
    TOC = "toc"
    TABLE = "table"


@dataclass
class PdfParagraph:
    number: int
    page: int
    lines: list[PdfLine]
    kind: PdfKind = PdfKind.BODY
    heading_level: int | None = None
    continues_previous: bool = False   # продолжение абзаца с предыдущей страницы
    first_on_page: bool = False
    is_front_matter: bool = False
    context_heading: str = ""
    alignment: str | None = None       # "left" / "center" / "right" / "justify" / None — не определено

    @property
    def text(self) -> str:
        return " ".join(line.text.strip() for line in self.lines)

    @property
    def preview(self) -> str:
        text = " ".join(self.text.split())
        if len(text) > PREVIEW_LENGTH:
            text = text[: PREVIEW_LENGTH - 1].rstrip() + "…"
        return text

    @property
    def size(self) -> float:
        counter: Counter = Counter()
        for line in self.lines:
            counter[line.size] += len(line.text)
        return counter.most_common(1)[0][0]

    @property
    def bold(self) -> bool:
        return all(line.bold for line in self.lines)

    def location(self) -> Location:
        context = f"раздел «{self.context_heading}»" if self.context_heading else ""
        return Location.page(self.page, self.preview, context)


@dataclass
class PdfPage:
    number: int
    width_pt: float
    height_pt: float
    left: float = 0.0          # левый край основного текста, pt
    right: float = 0.0         # правый край основного текста, pt
    lines: list[PdfLine] = field(default_factory=list)            # без номеров страниц
    page_number_lines: list[PdfLine] = field(default_factory=list)
    tables: int = 0
    # Край подтверждён несколькими строками этой страницы (а не взят с других страниц).
    left_supported: bool = False
    right_supported: bool = False

    @property
    def width_mm(self) -> float:
        return pt_to_mm(self.width_pt)

    @property
    def height_mm(self) -> float:
        return pt_to_mm(self.height_pt)

    @property
    def body_lines(self) -> list[PdfLine]:
        return [line for line in self.lines if not line.in_table]

    def location(self) -> Location:
        return Location.page(self.number)


@dataclass
class PdfDocumentModel:
    path: Path
    pages: list[PdfPage]
    paragraphs: list[PdfParagraph]
    body_size: float
    tables_count: int
    front_matter_count: int = 0
    has_images: bool = False

    def paragraphs_of(self, *kinds: PdfKind, include_front_matter: bool = False) -> Iterable[PdfParagraph]:
        for paragraph in self.paragraphs:
            if paragraph.kind in kinds and (include_front_matter or not paragraph.is_front_matter):
                yield paragraph

    @property
    def headings(self) -> list[PdfParagraph]:
        return [p for p in self.paragraphs if p.kind is PdfKind.HEADING]


# --- Построение ---------------------------------------------------------------------

_PAGE_NUMBER_RE = re.compile(r"^[\-–—]?\s*\d{1,4}\s*[\-–—]?$")
_MARKER_RE = re.compile(r"^\s*(?:[\-–—•·◦▪■●*\uf000-\uf0ff\ue000-\ue0ff]|\d{1,2}[.)]|[а-яa-z][.)])\s")
_LEADER_RE = re.compile(r"(?:\.\s?){4,}\s*\d+\s*$|…{2,}\s*\d+\s*$")
_NUMBERED_HEADING_RE = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+\S")
_HEADER_ZONE = 0.12    # доля высоты страницы сверху и снизу для поиска номера страницы
_BOLD_FLAG = 16


def _starts_with_marker(line: PdfLine) -> bool:
    """Строка начинается с маркера или номера элемента списка."""
    first = next((span for span in line.spans if span.text.strip()), None)
    if first is not None and is_symbol_font(first.font) and len(first.text.strip()) <= 2:
        return True
    return bool(_MARKER_RE.match(line.text))


_WORD_GAP = 0.2  # промежуток между буквами (в долях кегля), который считается пробелом


def _span_text(chars: list[dict], size: float, previous_right: float | None) -> str:
    """Текст фрагмента. Если пробелы в PDF не записаны (слова расставлены по координатам,
    как при выравнивании по ширине), они восстанавливаются по промежуткам между буквами."""
    parts: list[str] = []
    right = previous_right
    for ch in chars:
        c = ch["c"]
        if right is not None and not c.isspace() and ch["bbox"][0] - right > _WORD_GAP * size:
            if not (parts and parts[-1].isspace()):
                parts.append(" ")
        parts.append(c)
        right = ch["bbox"][2]
    return "".join(parts)


def _make_span(span: dict, previous_right: float | None) -> PdfSpan:
    size = float(span.get("size", 0.0))
    text = _span_text(list(span.get("chars", ())), size, previous_right)
    raw_font = span.get("font", "")
    bold = bool(span.get("flags", 0) & _BOLD_FLAG) or bool(re.search(r"bold|black|heavy|semibold", raw_font, re.I))
    return PdfSpan(
        text=text,
        font=normalize_font_name(raw_font),
        raw_font=raw_font,
        size=size,
        bold=bold,
        ascender=float(span.get("ascender", 0.9)),
        descender=float(span.get("descender", -0.2)),
    )


def _visual_line(page_number: int, raw_spans: list[dict]) -> PdfLine | None:
    """Собрать строку из фрагментов, лежащих на одной базовой линии."""
    raw_spans = sorted(raw_spans, key=lambda s: s["bbox"][0])
    chars = [ch for span in raw_spans for ch in span.get("chars", ())]
    visible = [ch for ch in chars if ch["c"].strip()]
    if not visible:
        return None
    spans: list[PdfSpan] = []
    previous_right: float | None = None
    for raw in raw_spans:
        spans.append(_make_span(raw, previous_right))
        if raw.get("chars"):
            previous_right = raw["chars"][-1]["bbox"][2]

    x0 = visible[0]["bbox"][0]
    x1 = max(ch["bbox"][2] for ch in visible)
    # Ширина первого слова — для проверки «поместилось бы оно в предыдущую строку».
    first_word_end = visible[0]["bbox"][2]
    size = max(float(span.get("size", 0.0)) for span in raw_spans)
    started = False
    for ch in chars:
        if ch["c"].isspace():
            if started:
                break
            continue
        if started and ch["bbox"][0] - first_word_end > _WORD_GAP * size:
            break
        started = True
        first_word_end = ch["bbox"][2]
    return PdfLine(
        page=page_number,
        x0=x0,
        x1=x1,
        y0=min(span["bbox"][1] for span in raw_spans),
        y1=max(span["bbox"][3] for span in raw_spans),
        baseline=raw_spans[0]["origin"][1],
        spans=spans,
        first_word_width=first_word_end - x0,
    )


def _extract_lines(page: pymupdf.Page, page_number: int) -> list[PdfLine]:
    raw = page.get_text("rawdict", sort=False)
    groups: list[list[dict]] = []
    for block in raw.get("blocks", ()):
        if block.get("type") != 0:
            continue
        block_groups: list[list[dict]] = []
        for line in block.get("lines", ()):
            direction = line.get("dir", (1, 0))
            if abs(direction[0] - 1) > 0.01 or abs(direction[1]) > 0.01:
                continue  # повёрнутый текст (подписи в таблицах и т. п.)
            spans = [s for s in line.get("spans", ()) if s.get("chars")]
            if not spans:
                continue
            baseline = spans[0]["origin"][1]
            target = next((g for g in block_groups if abs(g[0]["origin"][1] - baseline) < 1.0), None)
            if target is None:
                block_groups.append(list(spans))
            else:
                target.extend(spans)
        groups.extend(block_groups)

    lines = [line for group in groups if (line := _visual_line(page_number, group)) is not None]
    lines.sort(key=lambda l: (round(l.baseline, 1), l.x0))
    return _merge_same_baseline(lines)


def _merge_same_baseline(lines: list[PdfLine]) -> list[PdfLine]:
    """Соединить части одной строки, попавшие в разные блоки (например, номер и текст заголовка)."""
    merged: list[PdfLine] = []
    for line in lines:
        previous = merged[-1] if merged else None
        if (
            previous is not None
            and abs(previous.baseline - line.baseline) < 1.0
            and line.x0 >= previous.x1 - 1
            and line.x0 - previous.x1 < 6 * max(line.size, 1)
        ):
            gap = " " if not previous.text.endswith(" ") else ""
            previous.spans = previous.spans + ([PdfSpan(gap, previous.spans[-1].font, "", previous.spans[-1].size,
                                                        previous.spans[-1].bold, 0.9, -0.2)] if gap else []) + line.spans
            previous.x1 = max(previous.x1, line.x1)
            previous.y0 = min(previous.y0, line.y0)
            previous.y1 = max(previous.y1, line.y1)
            continue
        merged.append(line)
    return merged


def _table_rects(page: pymupdf.Page) -> list[pymupdf.Rect]:
    """Области таблиц. Поиск таблиц медленный, поэтому выполняется только на страницах с линиями."""
    try:
        if not page.get_drawings():
            return []
        return [pymupdf.Rect(table.bbox) for table in page.find_tables().tables]
    except Exception:  # noqa: BLE001 — поиск таблиц эвристический и не должен ломать проверку
        return []


def _mode(values: Iterable[float], ndigits: int = 0) -> float | None:
    counter = Counter(round(v, ndigits) for v in values)
    return counter.most_common(1)[0][0] if counter else None


class _PdfModelBuilder:
    def __init__(
        self,
        path: Path,
        heading_titles: set[str],
        normalize_title: Callable[[str], str],
        skip_front_matter: bool,
        progress: ProgressCallback | None,
    ) -> None:
        self.path = path
        self.heading_titles = heading_titles
        self.normalize_title = normalize_title
        self.skip_front_matter = skip_front_matter
        self.progress = progress
        self.pages: list[PdfPage] = []
        self.paragraphs: list[PdfParagraph] = []
        self.has_images = False

    # Чтение страниц ----------------------------------------------------------

    def _open(self) -> pymupdf.Document:
        try:
            document = pymupdf.open(self.path)
        except Exception:  # noqa: BLE001 — MuPDF бросает разные исключения на битых файлах
            raise CorruptedDocumentError(f"Файл «{self.path.name}» повреждён: PDF не читается.") from None
        if document.needs_pass:
            raise DocumentLoadError(
                f"Файл «{self.path.name}» защищён паролем. Снимите защиту и повторите проверку."
            )
        if document.page_count == 0:
            raise CorruptedDocumentError(f"В файле «{self.path.name}» нет страниц.")
        return document

    def _read_pages(self, document: pymupdf.Document) -> None:
        total = document.page_count
        for index, page in enumerate(document):
            number = index + 1
            rect = page.rect
            pdf_page = PdfPage(number=number, width_pt=rect.width, height_pt=rect.height)
            if page.get_images(full=False):
                self.has_images = True
            lines = _extract_lines(page, number)
            if lines:
                tables = _table_rects(page)
                pdf_page.tables = len(tables)
                for line in lines:
                    center = pymupdf.Point((line.x0 + line.x1) / 2, (line.y0 + line.y1) / 2)
                    line.in_table = any(table.contains(center) for table in tables)
                    in_margin_zone = line.y1 < rect.height * _HEADER_ZONE or line.y0 > rect.height * (1 - _HEADER_ZONE)
                    if in_margin_zone and not line.in_table and _PAGE_NUMBER_RE.match(line.text.strip()):
                        pdf_page.page_number_lines.append(line)
                    else:
                        pdf_page.lines.append(line)
            self.pages.append(pdf_page)
            if self.progress:
                self.progress(number, total)

    # Параметры документа -----------------------------------------------------

    def _body_size(self) -> float:
        counter: Counter = Counter()
        for page in self.pages:
            for line in page.body_lines:
                counter[line.size] += len(line.text)
        return counter.most_common(1)[0][0] if counter else 0.0

    def _modal_steps(self) -> dict[float, float]:
        """Типичный шаг строк для каждого кегля (по соседним строкам одного размера)."""
        steps: dict[float, list[float]] = {}
        for page in self.pages:
            lines = page.body_lines
            for previous, current in zip(lines, lines[1:]):
                if previous.size == current.size and previous.size > 0:
                    step = current.baseline - previous.baseline
                    if 0.8 * previous.size < step < 3.2 * previous.size:
                        steps.setdefault(previous.size, []).append(step)
        return {size: _mode(values, 1) for size, values in steps.items() if values}

    def _set_edges(self) -> None:
        """Края основного текста на каждой странице.

        Текст не может выходить за поля, поэтому левый край — самое левое
        начало строки, правый — самый правый конец. Если на странице мало
        строк, касающихся края (только заголовок и короткий абзац), край
        берётся по остальным страницам документа.
        """
        tolerance = 1.0
        supported_left: list[float] = []
        supported_right: list[float] = []
        for page in self.pages:
            body = page.body_lines
            if not body:
                page.left, page.right = 0.0, page.width_pt
                continue
            page.left = min(line.x0 for line in body)
            page.right = max(line.x1 for line in body)
            page.left_supported = sum(abs(line.x0 - page.left) <= tolerance for line in body) >= 2
            page.right_supported = sum(abs(line.x1 - page.right) <= tolerance for line in body) >= 2
            if page.left_supported:
                supported_left.append(page.left)
            if page.right_supported:
                supported_right.append(page.right)

        document_left = _mode(supported_left, 1) if supported_left else None
        document_right = _mode(supported_right, 1) if supported_right else None
        for page in self.pages:
            if not page.body_lines:
                continue
            if not page.left_supported and document_left is not None:
                page.left = min(page.left, document_left)
            if not page.right_supported and document_right is not None:
                page.right = max(page.right, document_right)

    # Абзацы --------------------------------------------------------------------

    def _starts_new(self, previous: PdfLine, current: PdfLine, paragraph: list[PdfLine],
                    page: PdfPage, modal_steps: dict[float, float]) -> bool:
        if current.in_table or previous.in_table:
            return True
        if abs(current.size - previous.size) > 0.6:
            return True
        if current.bold != previous.bold:
            return True
        step = current.baseline - previous.baseline
        if len(paragraph) >= 2:
            expected = paragraph[-1].baseline - paragraph[-2].baseline
        else:
            expected = modal_steps.get(previous.size) or previous.size * 1.2
        if step > expected * 1.35 + 1:
            return True
        if _starts_with_marker(current):
            return True
        if previous.bold and current.bold:
            return False  # заголовок в несколько строк
        space = 0.3 * max(previous.size, 1)
        if previous.x1 + space + current.first_word_width < page.right - 1:
            return True   # первое слово поместилось бы в предыдущую строку — значит, там конец абзаца
        if len(paragraph) >= 2 and abs(current.x0 - paragraph[1].x0) > 4:
            return True
        return False

    def _segment(self) -> None:
        modal_steps = self._modal_steps()
        previous_tail: tuple[PdfLine, PdfPage] | None = None
        for page in self.pages:
            current: list[PdfLine] = []
            page_paragraphs: list[list[PdfLine]] = []
            for line in page.lines:
                if current and self._starts_new(current[-1], line, current, page, modal_steps):
                    page_paragraphs.append(current)
                    current = []
                current.append(line)
            if current:
                page_paragraphs.append(current)

            for index, lines in enumerate(page_paragraphs):
                paragraph = PdfParagraph(number=len(self.paragraphs) + 1, page=page.number, lines=lines,
                                         first_on_page=index == 0)
                if lines[0].in_table:
                    paragraph.kind = PdfKind.TABLE
                if index == 0 and previous_tail is not None:
                    paragraph.continues_previous = self._continues(previous_tail, lines[0], page)
                self.paragraphs.append(paragraph)
            body = [p for p in page_paragraphs if not p[0].in_table]
            previous_tail = (body[-1][-1], page) if body else None

    def _continues(self, tail: tuple[PdfLine, PdfPage], first: PdfLine, page: PdfPage) -> bool:
        last, last_page = tail
        if first.in_table or abs(first.size - last.size) > 0.6 or first.bold or _starts_with_marker(first):
            return False
        last_line_full = last.x1 + 0.3 * last.size + first.first_word_width >= last_page.right - 1
        return last_line_full and abs(first.x0 - page.left) < mm_to_pt(1.5)

    # Классификация ------------------------------------------------------------

    def _classify(self, body_size: float) -> None:
        for paragraph in self.paragraphs:
            if paragraph.kind is PdfKind.TABLE:
                continue
            text = paragraph.text
            if any(_LEADER_RE.search(line.text) for line in paragraph.lines):
                paragraph.kind = PdfKind.TOC
                continue
            if len(paragraph.lines) > 3 or len(text) > 200 or paragraph.continues_previous:
                continue
            emphasized = paragraph.bold or paragraph.size >= body_size + 1
            if self.normalize_title(text) in self.heading_titles and len(paragraph.lines) <= 2:
                paragraph.kind = PdfKind.HEADING
                paragraph.heading_level = 1
                continue
            match = _NUMBERED_HEADING_RE.match(text)
            if match and emphasized:
                paragraph.kind = PdfKind.HEADING
                paragraph.heading_level = match.group(1).count(".") + 1

    def _mark_context(self) -> int:
        current_heading = ""
        first_structural = None
        for index, paragraph in enumerate(self.paragraphs):
            if paragraph.kind is PdfKind.HEADING:
                current_heading = " ".join(paragraph.text.split())[:PREVIEW_LENGTH]
            else:
                paragraph.context_heading = current_heading
            if first_structural is None and paragraph.kind in (PdfKind.HEADING, PdfKind.TOC):
                first_structural = index
        if self.skip_front_matter and first_structural:
            # Титульный лист — всё до первого заголовка или содержания, но целыми страницами.
            first_page = self.paragraphs[first_structural].page
            count = 0
            for paragraph in self.paragraphs:
                if paragraph.page < first_page:
                    paragraph.is_front_matter = True
                    count += 1
            return count
        return 0

    def _detect_alignment(self) -> None:
        pages = {page.number: page for page in self.pages}
        tolerance = 2.5
        for paragraph in self.paragraphs:
            if paragraph.kind is PdfKind.TABLE:
                continue
            page = pages[paragraph.page]
            left, right = page.left, page.right
            center = (left + right) / 2
            lines = paragraph.lines
            centered = all(abs((l.x0 + l.x1) / 2 - center) <= tolerance for l in lines) and all(
                l.x0 > left + tolerance for l in lines
            )
            if centered:
                paragraph.alignment = "center"
                continue
            if len(lines) == 1:
                line = lines[0]
                if line.x1 >= right - tolerance and line.x0 > left + mm_to_pt(20):
                    paragraph.alignment = "right"
                continue  # одна строка: «по ширине» и «по левому краю» неотличимы
            inner = lines[:-1]
            if all(l.x1 >= right - tolerance for l in inner):
                if lines[-1].x1 >= right - tolerance and all(l.x0 > left + tolerance for l in lines):
                    paragraph.alignment = "right"
                else:
                    paragraph.alignment = "justify"
                continue
            continuation = lines[1:]
            if all(abs(l.x0 - continuation[0].x0) <= tolerance for l in continuation) and any(
                l.x1 < right - mm_to_pt(3) for l in inner
            ):
                paragraph.alignment = "left"

    def build(self) -> PdfDocumentModel:
        with self._open() as document:
            self._read_pages(document)
        if not any(page.lines for page in self.pages):
            raise DocumentLoadError(
                f"В файле «{self.path.name}» нет текстового слоя (вероятно, это скан или изображение страниц). "
                "Проверить оформление такого PDF невозможно: используйте исходный документ (.docx) "
                "или PDF, сохранённый из Word."
            )
        self._set_edges()
        body_size = self._body_size()
        self._segment()
        self._classify(body_size)
        self._detect_alignment()
        front_matter = self._mark_context()
        return PdfDocumentModel(
            path=self.path,
            pages=self.pages,
            paragraphs=self.paragraphs,
            body_size=body_size,
            tables_count=sum(page.tables for page in self.pages),
            front_matter_count=front_matter,
            has_images=self.has_images,
        )


def build_pdf_model(
    path: str | Path,
    heading_titles: Iterable[str] = (),
    normalize_title: Callable[[str], str] = lambda text: " ".join(text.split()).upper(),
    skip_front_matter: bool = True,
    progress: ProgressCallback | None = None,
) -> PdfDocumentModel:
    """Построить модель PDF. heading_titles — названия обязательных разделов (заголовки 1-го уровня)."""
    titles = {normalize_title(title) for title in heading_titles}
    return _PdfModelBuilder(Path(path), titles, normalize_title, skip_front_matter, progress).build()


def median(values: list[float]) -> float:
    return statistics.median(values)
