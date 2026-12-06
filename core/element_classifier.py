"""Определение типа абзаца.

От типа зависит, какие требования к нему применять: у основного текста,
заголовков, подписей и текста в таблицах они разные. Тип определяется
в первую очередь по стилю (самый надёжный признак), а затем по
содержимому абзаца.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class ElementKind(Enum):
    BODY = "body"
    HEADING = "heading"
    LIST = "list"
    TABLE_TEXT = "table_text"
    CAPTION = "caption"
    TOC = "toc"
    FORMULA = "formula"
    IMAGE = "image"
    EMPTY = "empty"
    BREAK = "break"   # пустой абзац, содержащий только разрыв страницы или раздела

    @property
    def label(self) -> str:
        return _KIND_LABELS[self]


_KIND_LABELS = {
    ElementKind.BODY: "основной текст",
    ElementKind.HEADING: "заголовок",
    ElementKind.LIST: "элемент списка",
    ElementKind.TABLE_TEXT: "текст в таблице",
    ElementKind.CAPTION: "подпись",
    ElementKind.TOC: "содержание",
    ElementKind.FORMULA: "формула",
    ElementKind.IMAGE: "рисунок",
    ElementKind.EMPTY: "пустой абзац",
    ElementKind.BREAK: "разрыв страницы/раздела",
}

_HEADING_STYLE_RE = re.compile(r"^(heading|заголовок)\s*([1-9])$", re.IGNORECASE)
_TOC_HEADING_STYLES = {"toc heading", "заголовок оглавления"}
_TOC_STYLE_RE = re.compile(r"^(toc|оглавление)\s*[1-9]$", re.IGNORECASE)
_CAPTION_STYLES = {"caption", "название объекта"}
# «Рисунок 1 – …», «Рис. 2.3 — …», «Таблица 1.1 - …»
_CAPTION_TEXT_RE = re.compile(r"^(рисунок|рис\.|таблица)\s+[\w.]+\s*[–—-]", re.IGNORECASE)


@dataclass(frozen=True)
class ParagraphFeatures:
    """Признаки абзаца, на основании которых определяется его тип."""

    text: str
    style_name: str
    outline_level: int | None
    in_table: bool
    in_toc: bool
    is_numbered: bool
    has_drawing: bool
    has_math: bool
    has_page_break: bool
    ends_section: bool


def heading_level_from_style(style_name: str) -> int | None:
    name = style_name.strip().lower()
    if name in _TOC_HEADING_STYLES:
        return 1
    match = _HEADING_STYLE_RE.match(name)
    return int(match.group(2)) if match else None


def classify(features: ParagraphFeatures) -> tuple[ElementKind, int | None]:
    """Вернуть тип абзаца и уровень заголовка (для заголовков)."""
    style = features.style_name.strip().lower()

    if features.in_toc or _TOC_STYLE_RE.match(style):
        return ElementKind.TOC, None

    if not features.text.strip():
        if features.has_drawing:
            return ElementKind.IMAGE, None
        if features.has_math:
            return ElementKind.FORMULA, None
        if features.has_page_break or features.ends_section:
            return ElementKind.BREAK, None
        return ElementKind.EMPTY, None

    if not features.in_table:
        level = heading_level_from_style(style)
        if level is None and features.outline_level is not None:
            level = features.outline_level + 1
        if level is not None:
            return ElementKind.HEADING, level

    if style in _CAPTION_STYLES or _CAPTION_TEXT_RE.match(features.text.strip()):
        return ElementKind.CAPTION, None

    if features.has_math:
        return ElementKind.FORMULA, None

    if features.in_table:
        return ElementKind.TABLE_TEXT, None

    if features.is_numbered:
        return ElementKind.LIST, None

    return ElementKind.BODY, None
