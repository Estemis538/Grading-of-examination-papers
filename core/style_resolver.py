"""Вычисление фактического (эффективного) форматирования абзацев и фрагментов текста.

python-docx возвращает только форматирование, заданное непосредственно
у элемента. Если размер шрифта унаследован от стиля, run.font.size == None.
Чтобы узнать, как текст выглядит на самом деле, нужно пройти по цепочке
наследования, описанной в стандарте ECMA-376 (часть 1, §17.7.2):

    прямое форматирование фрагмента (w:rPr)
      → стиль символа (w:rStyle и его basedOn)
        → стиль абзаца (w:pStyle и его basedOn; если не задан — стиль по умолчанию)
          → стиль таблицы (для текста в таблицах)
            → параметры документа по умолчанию (w:docDefaults)

Первое найденное значение и есть фактическое. Вместе со значением
запоминается его источник: это позволяет дать точную рекомендацию
(«измените стиль „Обычный“», а не «исправьте 300 абзацев»).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Generic, TypeVar

from docx.document import Document as DocxDocument
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from lxml import etree

from core.units import (
    LINE_SPACING_AUTO_UNIT,
    format_number,
    half_points_to_pt,
    parse_half_points,
    parse_twips,
    twips_to_mm,
    twips_to_pt,
)

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"

T = TypeVar("T")


def w(tag: str) -> str:
    """Полное имя элемента/атрибута в пространстве имён WordprocessingML."""
    return f"{{{W_NS}}}{tag}"


class SourceKind(Enum):
    DIRECT = "direct"                  # задано непосредственно у абзаца или фрагмента
    CHARACTER_STYLE = "character_style"
    PARAGRAPH_STYLE = "paragraph_style"
    TABLE_STYLE = "table_style"
    DOC_DEFAULTS = "doc_defaults"      # w:docDefaults
    BUILTIN_DEFAULT = "builtin"        # значение, предусмотренное стандартом при отсутствии настроек
    UNKNOWN = "unknown"                # определить не удалось


@dataclass(frozen=True)
class Resolved(Generic[T]):
    """Фактическое значение свойства и место, откуда оно взято."""

    value: T | None
    source: SourceKind
    style_name: str | None = None
    uncertain_reason: str = ""

    @property
    def is_known(self) -> bool:
        return self.value is not None and not self.uncertain_reason

    def describe_source(self) -> str:
        if self.source is SourceKind.DIRECT:
            return "задано прямым форматированием"
        if self.source in (SourceKind.PARAGRAPH_STYLE, SourceKind.CHARACTER_STYLE, SourceKind.TABLE_STYLE):
            return f"унаследовано от стиля «{self.style_name}»"
        if self.source is SourceKind.DOC_DEFAULTS:
            return "унаследовано от параметров документа по умолчанию"
        if self.source is SourceKind.BUILTIN_DEFAULT:
            return "значение Word по умолчанию"
        return "источник не определён"

    def fix_hint(self, what: str) -> str:
        """Подсказка, где исправлять: в стиле или в самом тексте."""
        if self.source in (SourceKind.PARAGRAPH_STYLE, SourceKind.CHARACTER_STYLE, SourceKind.TABLE_STYLE):
            return f"Измените {what} в стиле «{self.style_name}» (Главная → Стили → Изменить) — исправление применится ко всем абзацам этого стиля."
        if self.source is SourceKind.DOC_DEFAULTS:
            return f"Задайте {what} в стиле «Обычный» — сейчас используется значение документа по умолчанию."
        if self.source is SourceKind.DIRECT:
            return f"Выделите текст и установите правильный {what} либо сбросьте прямое форматирование (Ctrl+Пробел / Ctrl+Q) и настройте стиль."
        return f"Установите правильный {what} в стиле абзаца."


@dataclass(frozen=True)
class LineSpacing:
    """Межстрочный интервал.

    rule = "multiple": value — множитель (1.0 — одинарный, 1.5 — полуторный);
    rule = "exact" / "at_least": value — величина в пунктах.
    """

    rule: str
    value: float

    def describe(self) -> str:
        if self.rule == "multiple":
            names = {1.0: "одинарный", 1.5: "полуторный", 2.0: "двойной"}
            name = names.get(round(self.value, 2))
            return f"{format_number(self.value, 2)} ({name})" if name else f"множитель {format_number(self.value, 2)}"
        prefix = "точно" if self.rule == "exact" else "минимум"
        return f"{prefix} {format_number(self.value)} pt"


_JC_MAP = {
    "left": "left",
    "start": "left",
    "right": "right",
    "end": "right",
    "center": "center",
    "both": "justify",
    "distribute": "justify",
    "lowKashida": "justify",
    "mediumKashida": "justify",
    "highKashida": "justify",
    "thaiDistribute": "justify",
}

# Встроенные стили хранятся в файле под английскими именами, а русский Word
# показывает их локализованные названия — выводим пользователю привычные.
_BUILTIN_STYLE_NAMES_RU = {
    "normal": "Обычный",
    "title": "Название",
    "subtitle": "Подзаголовок",
    "caption": "Название объекта",
    "list paragraph": "Абзац списка",
    "list bullet": "Маркированный список",
    "list number": "Нумерованный список",
    "body text": "Основной текст",
    "no spacing": "Без интервала",
    "table grid": "Сетка таблицы",
    "normal table": "Обычная таблица",
    "toc heading": "Заголовок оглавления",
    "header": "Верхний колонтитул",
    "footer": "Нижний колонтитул",
    "default paragraph font": "Шрифт абзаца по умолчанию",
}


def display_style_name(name: str) -> str:
    """Название стиля так, как его видит пользователь русского Word."""
    lowered = name.strip().lower()
    if lowered in _BUILTIN_STYLE_NAMES_RU:
        return _BUILTIN_STYLE_NAMES_RU[lowered]
    for prefix, russian in (("heading ", "Заголовок "), ("toc ", "Оглавление ")):
        if lowered.startswith(prefix) and lowered[len(prefix):].isdigit():
            return russian + lowered[len(prefix):]
    return name


_TRUE_VALUES = {"1", "true", "on"}
_FALSE_VALUES = {"0", "false", "off", "none"}


def _on_off(element: etree._Element) -> bool:
    value = element.get(w("val"))
    return value is None or value.lower() in _TRUE_VALUES


# Тип уровня наследования: (элемент pPr/rPr, вид источника, имя стиля).
_Level = tuple[etree._Element, SourceKind, str | None]


class StyleResolver:
    """Вычисляет фактические свойства для элементов одного документа."""

    _MAX_STYLE_DEPTH = 32  # защита от зацикленных basedOn в повреждённых файлах

    def __init__(self, document: DocxDocument) -> None:
        styles_element = document.styles.element
        self._styles: dict[str, etree._Element] = {}
        self._default_style_ids: dict[str, str] = {}
        for style in styles_element.iterchildren(w("style")):
            style_id = style.get(w("styleId"))
            if not style_id:
                continue
            self._styles[style_id] = style
            style_type = style.get(w("type"), "paragraph")
            if style.get(w("default")) in _TRUE_VALUES:
                self._default_style_ids.setdefault(style_type, style_id)

        defaults = styles_element.find(w("docDefaults"))
        self._default_rpr = defaults.find(f"{w('rPrDefault')}/{w('rPr')}") if defaults is not None else None
        self._default_ppr = defaults.find(f"{w('pPrDefault')}/{w('pPr')}") if defaults is not None else None

        self._theme_fonts, self.theme_error = self._load_theme_fonts(document)
        self._chain_cache: dict[str, list[tuple[etree._Element, str]]] = {}

    # --- Стили -------------------------------------------------------------

    @staticmethod
    def _load_theme_fonts(document: DocxDocument) -> tuple[dict[str, dict[str, str]], str]:
        """Шрифты темы: {"major": {"latin": "...", "ea": ..., "cs": ...}, "minor": {...}}."""
        try:
            for rel in document.part.rels.values():
                if rel.reltype == RT.THEME and not rel.is_external:
                    root = etree.fromstring(rel.target_part.blob)
                    scheme = root.find(f".//{{{A_NS}}}fontScheme")
                    if scheme is None:
                        return {}, "в теме документа отсутствует схема шрифтов"
                    fonts: dict[str, dict[str, str]] = {}
                    for kind in ("major", "minor"):
                        font_el = scheme.find(f"{{{A_NS}}}{kind}Font")
                        fonts[kind] = {}
                        if font_el is None:
                            continue
                        for script in ("latin", "ea", "cs"):
                            script_el = font_el.find(f"{{{A_NS}}}{script}")
                            if script_el is not None and script_el.get("typeface"):
                                fonts[kind][script] = script_el.get("typeface")
                    return fonts, ""
            return {}, "в документе нет темы оформления"
        except Exception as error:  # noqa: BLE001 — тема необязательна, сбой не должен прерывать проверку
            return {}, f"не удалось прочитать тему документа ({type(error).__name__})"

    def style_name(self, style_id: str | None) -> str | None:
        if style_id is None:
            return None
        style = self._styles.get(style_id)
        if style is None:
            return style_id
        name_el = style.find(w("name"))
        return name_el.get(w("val")) if name_el is not None and name_el.get(w("val")) else style_id

    def default_style_id(self, style_type: str) -> str | None:
        return self._default_style_ids.get(style_type)

    def style_exists(self, style_id: str) -> bool:
        return style_id in self._styles

    def _style_chain(self, style_id: str | None) -> list[tuple[etree._Element, str]]:
        """Стиль и все его предки по basedOn: [(элемент стиля, имя), ...]."""
        if not style_id:
            return []
        if style_id in self._chain_cache:
            return self._chain_cache[style_id]
        chain: list[tuple[etree._Element, str]] = []
        visited: set[str] = set()
        current = style_id
        while current and current not in visited and len(chain) < self._MAX_STYLE_DEPTH:
            visited.add(current)
            style = self._styles.get(current)
            if style is None:
                break
            chain.append((style, display_style_name(self.style_name(current) or current)))
            based_on = style.find(w("basedOn"))
            current = based_on.get(w("val")) if based_on is not None else None
        self._chain_cache[style_id] = chain
        return chain

    def paragraph_style_id(self, paragraph: etree._Element) -> str | None:
        style_el = paragraph.find(f"{w('pPr')}/{w('pStyle')}")
        if style_el is not None and style_el.get(w("val")) in self._styles:
            return style_el.get(w("val"))
        return self._default_style_ids.get("paragraph")

    # --- Уровни наследования --------------------------------------------------

    def _paragraph_levels(self, paragraph: etree._Element, table_style_id: str | None) -> list[_Level]:
        levels: list[_Level] = []
        direct = paragraph.find(w("pPr"))
        if direct is not None:
            levels.append((direct, SourceKind.DIRECT, None))
        for style, name in self._style_chain(self.paragraph_style_id(paragraph)):
            ppr = style.find(w("pPr"))
            if ppr is not None:
                levels.append((ppr, SourceKind.PARAGRAPH_STYLE, name))
        for style, name in self._style_chain(table_style_id):
            ppr = style.find(w("pPr"))
            if ppr is not None:
                levels.append((ppr, SourceKind.TABLE_STYLE, name))
        if self._default_ppr is not None:
            levels.append((self._default_ppr, SourceKind.DOC_DEFAULTS, None))
        return levels

    def _run_levels(
        self, run: etree._Element, paragraph_style_id: str | None, table_style_id: str | None
    ) -> list[_Level]:
        levels: list[_Level] = []
        direct = run.find(w("rPr"))
        if direct is not None:
            levels.append((direct, SourceKind.DIRECT, None))
            char_style = direct.find(w("rStyle"))
            if char_style is not None:
                for style, name in self._style_chain(char_style.get(w("val"))):
                    rpr = style.find(w("rPr"))
                    if rpr is not None:
                        levels.append((rpr, SourceKind.CHARACTER_STYLE, name))
        for style, name in self._style_chain(paragraph_style_id):
            rpr = style.find(w("rPr"))
            if rpr is not None:
                levels.append((rpr, SourceKind.PARAGRAPH_STYLE, name))
        for style, name in self._style_chain(table_style_id):
            rpr = style.find(w("rPr"))
            if rpr is not None:
                levels.append((rpr, SourceKind.TABLE_STYLE, name))
        if self._default_rpr is not None:
            levels.append((self._default_rpr, SourceKind.DOC_DEFAULTS, None))
        return levels

    # --- Свойства абзаца -------------------------------------------------------

    def alignment(self, paragraph: etree._Element, table_style_id: str | None = None) -> Resolved[str]:
        for ppr, kind, name in self._paragraph_levels(paragraph, table_style_id):
            jc = ppr.find(w("jc"))
            if jc is not None and jc.get(w("val")):
                value = _JC_MAP.get(jc.get(w("val")))
                if value is None:
                    return Resolved(None, kind, name, f"нестандартное значение выравнивания «{jc.get(w('val'))}»")
                return Resolved(value, kind, name)
        return Resolved("left", SourceKind.BUILTIN_DEFAULT)

    def first_line_indent_mm(self, paragraph: etree._Element, table_style_id: str | None = None) -> Resolved[float]:
        """Отступ первой строки в мм; выступ (hanging) — отрицательное значение."""
        for ppr, kind, name in self._paragraph_levels(paragraph, table_style_id):
            ind = ppr.find(w("ind"))
            if ind is None:
                continue
            for chars_attr in ("firstLineChars", "hangingChars"):
                chars = ind.get(w(chars_attr))
                if chars and chars != "0":
                    return Resolved(
                        None, kind, name,
                        "отступ задан в символах, его размер в миллиметрах зависит от шрифта",
                    )
            for attr, sign in (("hanging", -1), ("firstLine", 1)):
                raw = ind.get(w(attr))
                if raw is None:
                    continue
                twips = parse_twips(raw)
                if twips is None:
                    return Resolved(None, kind, name, f"некорректное значение отступа в файле («{raw}»)")
                return Resolved(sign * twips_to_mm(twips), kind, name)
        return Resolved(0.0, SourceKind.BUILTIN_DEFAULT)

    def line_spacing(self, paragraph: etree._Element, table_style_id: str | None = None) -> Resolved[LineSpacing]:
        for ppr, kind, name in self._paragraph_levels(paragraph, table_style_id):
            spacing = ppr.find(w("spacing"))
            if spacing is None or spacing.get(w("line")) is None:
                continue
            rule = spacing.get(w("lineRule"), "auto")
            raw = spacing.get(w("line"))
            try:
                line = float(raw)
            except ValueError:
                # Величина с единицами допустима только для точного/минимального интервала.
                line = parse_twips(raw) if rule != "auto" else None
            if line is None:
                return Resolved(None, kind, name, "некорректное значение интервала в файле")
            if rule == "auto":
                return Resolved(LineSpacing("multiple", line / LINE_SPACING_AUTO_UNIT), kind, name)
            if rule == "exact":
                return Resolved(LineSpacing("exact", twips_to_pt(line)), kind, name)
            if rule == "atLeast":
                return Resolved(LineSpacing("at_least", twips_to_pt(line)), kind, name)
            return Resolved(None, kind, name, f"неизвестный тип интервала «{rule}»")
        return Resolved(LineSpacing("multiple", 1.0), SourceKind.BUILTIN_DEFAULT)

    def outline_level(self, paragraph: etree._Element, table_style_id: str | None = None) -> int | None:
        """Уровень в структуре документа: 0 — «Уровень 1», None — основной текст."""
        for ppr, _, _ in self._paragraph_levels(paragraph, table_style_id):
            level = ppr.find(w("outlineLvl"))
            if level is not None:
                try:
                    value = int(level.get(w("val"), "9"))
                except ValueError:
                    return None
                return value if 0 <= value <= 8 else None
        return None

    def page_break_before(self, paragraph: etree._Element) -> bool:
        for ppr, _, _ in self._paragraph_levels(paragraph, None):
            flag = ppr.find(w("pageBreakBefore"))
            if flag is not None:
                return _on_off(flag)
        return False

    def is_numbered(self, paragraph: etree._Element) -> bool:
        """Абзац входит в нумерованный/маркированный список."""
        for ppr, _, _ in self._paragraph_levels(paragraph, None):
            num_pr = ppr.find(w("numPr"))
            if num_pr is not None:
                num_id = num_pr.find(w("numId"))
                # numId = 0 явно отменяет нумерацию, унаследованную от стиля.
                return num_id is None or num_id.get(w("val")) != "0"
        return False

    # --- Свойства фрагмента текста ---------------------------------------------

    def font_name(
        self,
        run: etree._Element,
        paragraph_style_id: str | None,
        slot: str = "hAnsi",
        table_style_id: str | None = None,
    ) -> Resolved[str]:
        """Гарнитура для указанного набора символов.

        slot: "ascii" — латиница (коды 0–127), "hAnsi" — прочие европейские
        символы, в том числе кириллица.
        """
        for rpr, kind, name in self._run_levels(run, paragraph_style_id, table_style_id):
            fonts = rpr.find(w("rFonts"))
            if fonts is None:
                continue
            # Ссылка на шрифт темы имеет приоритет над явным именем на том же уровне.
            theme_ref = fonts.get(w(f"{slot}Theme"))
            if theme_ref:
                return self._resolve_theme_font(theme_ref, kind, name)
            explicit = fonts.get(w(slot))
            if explicit:
                return Resolved(explicit, kind, name)
        return Resolved(None, SourceKind.UNKNOWN, None, "шрифт не задан ни в стилях, ни в параметрах документа")

    def _resolve_theme_font(self, theme_ref: str, kind: SourceKind, style_name: str | None) -> Resolved[str]:
        major_minor = "major" if theme_ref.startswith("major") else "minor"
        if theme_ref.endswith("EastAsia"):
            script = "ea"
        elif theme_ref.endswith("Bidi"):
            script = "cs"
        else:
            script = "latin"
        typeface = self._theme_fonts.get(major_minor, {}).get(script)
        if typeface:
            return Resolved(typeface, kind, style_name)
        reason = self.theme_error or "шрифт темы не указан"
        return Resolved(None, kind, style_name, f"шрифт задан ссылкой на тему документа ({reason})")

    def font_size_pt(
        self, run: etree._Element, paragraph_style_id: str | None, table_style_id: str | None = None
    ) -> Resolved[float]:
        for rpr, kind, name in self._run_levels(run, paragraph_style_id, table_style_id):
            size = rpr.find(w("sz"))
            if size is not None and size.get(w("val")):
                half_points = parse_half_points(size.get(w("val")))
                if half_points is None:
                    return Resolved(None, kind, name, "некорректное значение размера шрифта в файле")
                return Resolved(half_points_to_pt(half_points), kind, name)
        return Resolved(
            None,
            SourceKind.UNKNOWN,
            None,
            "размер шрифта не задан ни в стилях, ни в параметрах документа (Word в этом случае обычно использует 10 pt)",
        )

    def toggle(
        self, run: etree._Element, paragraph_style_id: str | None, tag: str, table_style_id: str | None = None
    ) -> Resolved[bool]:
        """Логические свойства: b (полужирный), i (курсив), caps (все прописные).

        Упрощение: в стандарте такие свойства в стилях «переключаются» (XOR),
        здесь берётся ближайшее явно заданное значение. Для типичных
        документов результат совпадает с тем, что показывает Word.
        """
        for rpr, kind, name in self._run_levels(run, paragraph_style_id, table_style_id):
            element = rpr.find(w(tag))
            if element is not None:
                value = element.get(w("val"))
                if value is not None and value.lower() not in _TRUE_VALUES | _FALSE_VALUES:
                    continue
                return Resolved(_on_off(element), kind, name)
        return Resolved(False, SourceKind.BUILTIN_DEFAULT)
