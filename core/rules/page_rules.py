"""Правила: формат листа, поля страницы, нумерация страниц."""

from __future__ import annotations

import re
from dataclasses import dataclass

from lxml import etree

from core.document_model import DocumentModel, SectionInfo
from core.models import Location
from core.rules.base import BaseRule, alignments_text
from config.loader import ALIGNMENT_LABELS
from core.style_resolver import w
from core.units import format_mm, format_number, is_close

_SIDE_LABELS = {"left": "Левое", "right": "Правое", "top": "Верхнее", "bottom": "Нижнее"}
_KNOWN_FORMATS = {(210.0, 297.0): "A4", (148.0, 210.0): "A5", (297.0, 420.0): "A3", (215.9, 279.4): "Letter"}


def _format_name(width: float, height: float) -> str:
    short, long_ = sorted((width, height))
    for (fw, fh), name in _KNOWN_FORMATS.items():
        if abs(short - fw) <= 1 and abs(long_ - fh) <= 1:
            return f" ({name})"
    return ""


class PageSizeRule(BaseRule):
    rule_id = "page_size"
    title = "Формат и ориентация листа"

    def check(self, document: DocumentModel) -> int:
        page = self.config.page
        tolerance = self.config.tolerances.page_size_mm
        expected = sorted((page.width_mm, page.height_mm))
        expected_text = (
            f"{format_number(page.width_mm)} × {format_number(page.height_mm)} мм"
            f"{_format_name(page.width_mm, page.height_mm)}"
        )
        for section in document.sections:
            if section.page_width_mm is None or section.page_height_mm is None:
                self.unverifiable(
                    "Размер листа не задан в параметрах секции; Word использует значение по умолчанию.",
                    f"Явно установите размер листа {expected_text} (Макет → Размер).",
                    section.location(),
                )
                continue
            actual = sorted((section.page_width_mm, section.page_height_mm))
            if not (is_close(actual[0], expected[0], tolerance) and is_close(actual[1], expected[1], tolerance)):
                width, height = section.page_width_mm, section.page_height_mm
                self.violation(
                    f"Формат листа {format_number(width)} × {format_number(height)} мм{_format_name(width, height)}, "
                    f"требуется {expected_text}.",
                    "Установите нужный размер листа: Макет → Размер.",
                    section.location(),
                )
            if section.orientation != page.orientation:
                orientation = "альбомную" if section.orientation == "landscape" else "книжную"
                self.advisory(
                    f"Секция имеет {orientation} ориентацию. Это допустимо для крупных таблиц и рисунков, "
                    "если разрешено методическими указаниями.",
                    "Если ориентация изменена случайно, исправьте её: Макет → Ориентация.",
                    section.location(),
                )
        return len(document.sections)


class PageMarginsRule(BaseRule):
    rule_id = "page_margins"
    title = "Поля страницы"

    def check(self, document: DocumentModel) -> int:
        expected = self.config.page.margins_mm
        tolerance = self.config.tolerances.margin_mm
        for section in document.sections:
            for side in ("left", "right", "top", "bottom"):
                actual = section.margins_mm.get(side)
                if actual is None:
                    self.unverifiable(
                        f"{_SIDE_LABELS[side]} поле не задано в параметрах секции.",
                        f"Явно задайте поля: Макет → Поля → Настраиваемые поля.",
                        section.location(),
                    )
                elif not is_close(actual, expected[side], tolerance):
                    self.violation(
                        f"{_SIDE_LABELS[side]} поле {format_mm(actual)}, требуется {format_mm(expected[side])}.",
                        "Измените поля: Макет → Поля → Настраиваемые поля.",
                        section.location(),
                    )
            if section.gutter_mm > 0.05:
                self.advisory(
                    f"Задан переплёт {format_mm(section.gutter_mm)}: он добавляется к полю и увеличивает его.",
                    "Если переплёт не предусмотрен требованиями, установите его равным 0 (Макет → Поля → Настраиваемые поля).",
                    section.location(),
                )
        if document.mirror_margins:
            self.advisory(
                "Включены зеркальные поля: левое и правое поле на чётных страницах меняются местами.",
                "Если требования не предусматривают двустороннюю печать, выберите «Обычный» режим в параметрах страницы.",
                Location.document(),
            )
        return len(document.sections)


# --- Нумерация страниц --------------------------------------------------------

_PAGE_FIELD_RE = re.compile(r"^\s*PAGE\b", re.IGNORECASE)


@dataclass
class _PageField:
    paragraph: etree._Element | None
    in_text_box: bool


def _find_page_fields(part: etree._Element | None) -> list[_PageField]:
    """Найти поля PAGE (номер страницы) в колонтитуле.

    Поле может быть простым (w:fldSimple) или составным (w:instrText между
    w:fldChar). Поиск ведётся по всем вложенным элементам, включая
    элементы управления содержимым и надписи.
    """
    if part is None:
        return []
    found: list[_PageField] = []
    candidates = [
        el for el in part.iter(w("fldSimple")) if _PAGE_FIELD_RE.match(el.get(w("instr")) or "")
    ] + [el for el in part.iter(w("instrText")) if _PAGE_FIELD_RE.match(el.text or "")]
    for element in candidates:
        paragraph = None
        in_text_box = False
        for ancestor in element.iterancestors():
            if ancestor.tag == w("p") and paragraph is None:
                paragraph = ancestor
            if ancestor.tag == w("txbxContent"):
                in_text_box = True
        found.append(_PageField(paragraph, in_text_box))
    return found


class PageNumberingRule(BaseRule):
    rule_id = "page_numbering"
    title = "Нумерация страниц"

    def _parts(self, section: SectionInfo, page_type: str, position: str) -> list[etree._Element]:
        parts = []
        if position in ("footer", "any"):
            parts.append(section.footers.get(page_type))
        if position in ("header", "any"):
            parts.append(section.headers.get(page_type))
        return [p for p in parts if p is not None]

    def _fields(self, section: SectionInfo, page_type: str, position: str) -> list[_PageField]:
        return [f for part in self._parts(section, page_type, position) for f in _find_page_fields(part)]

    def check(self, document: DocumentModel) -> int:
        settings = self.config.page_numbering
        if not settings.required:
            return 0
        position = settings.position
        place = {"footer": "в нижнем колонтитуле", "header": "в верхнем колонтитуле", "any": "в колонтитулах"}[position]
        page_types = ["default"] + (["even"] if document.even_and_odd_headers else [])

        any_field_anywhere = any(
            self._fields(section, page_type, "any")
            for section in document.sections
            for page_type in ("default", "first", "even")
        )
        if not any_field_anywhere:
            self.violation(
                "Автоматическая нумерация страниц не найдена: ни в одном колонтитуле нет поля номера страницы.",
                "Вставьте номер страницы: Вставка → Номер страницы → Внизу страницы.",
                Location.document(),
            )
            return len(document.sections)

        for section in document.sections:
            first_section_title_only = settings.title_page_without_number and section.number == 1
            for page_type in page_types:
                fields = self._fields(section, page_type, position)
                if not fields:
                    if first_section_title_only and len(document.sections) > 1:
                        continue  # первая секция — отдельный титульный лист без номера
                    elsewhere = self._fields(section, page_type, "any")
                    even_note = " (на чётных страницах)" if page_type == "even" else ""
                    if elsewhere:
                        self.violation(
                            f"Номер страницы{even_note} размещён не {place}.",
                            f"Перенесите номер страницы {place}: Вставка → Номер страницы.",
                            section.location(),
                        )
                    else:
                        self.violation(
                            f"В секции нет номера страницы{even_note} {place}.",
                            "Проверьте, не отключена ли связь колонтитула с предыдущим разделом, "
                            "и вставьте номер страницы: Вставка → Номер страницы.",
                            section.location(),
                        )
                    continue
                self._check_alignment(document, section, fields)

        if settings.title_page_without_number and document.sections:
            self._check_title_page(document.sections[0])
        return len(document.sections)

    def _check_alignment(self, document: DocumentModel, section: SectionInfo, fields: list[_PageField]) -> None:
        allowed = self.config.page_numbering.alignments
        for field in fields:
            if field.in_text_box or field.paragraph is None:
                self.unverifiable(
                    "Номер страницы размещён в надписи (рамке); его положение на странице определить нельзя.",
                    f"Проверьте вручную, что номер выровнен {alignments_text(allowed)}.",
                    section.location(),
                )
                continue
            alignment = document.resolver.alignment(field.paragraph)
            if alignment.is_known and alignment.value not in allowed:
                self.violation(
                    f"Номер страницы выровнен {ALIGNMENT_LABELS[alignment.value]}, требуется {alignments_text(allowed)}.",
                    "Откройте колонтитул двойным щелчком и измените выравнивание абзаца с номером.",
                    section.location(),
                )

    def _check_title_page(self, first_section: SectionInfo) -> None:
        if first_section.different_first_page:
            if self._fields(first_section, "first", "any"):
                self.violation(
                    "На титульном листе отображается номер страницы.",
                    "Удалите номер из колонтитула первой страницы.",
                    first_section.location(),
                )
        elif self._fields(first_section, "default", "any"):
            self.violation(
                "На титульном листе будет отображаться номер страницы: не включён особый колонтитул для первой страницы.",
                "Откройте колонтитул и включите «Особый колонтитул для первой страницы» "
                "(Конструктор колонтитулов → Параметры).",
                first_section.location(),
            )
