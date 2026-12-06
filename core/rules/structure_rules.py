"""Правило: наличие и порядок обязательных структурных разделов."""

from __future__ import annotations

import re

from core.document_model import DocumentModel
from core.element_classifier import ElementKind
from core.models import Location
from core.rules.base import BaseRule
from config.loader import RequiredSection

_NUMBERING_PREFIX_RE = re.compile(r"^(?:глава\s+)?\d+(?:\.\d+)*\.?\s+", re.IGNORECASE)


def normalize_title(text: str) -> str:
    """«1. Введение.» -> «ВВЕДЕНИЕ»; регистр, ё/е и пробелы не учитываются."""
    text = text.replace(" ", " ").replace("ё", "е").replace("Ё", "Е")
    text = " ".join(text.split())
    text = _NUMBERING_PREFIX_RE.sub("", text)
    return text.rstrip(" .:").upper()


class RequiredSectionsRule(BaseRule):
    rule_id = "required_sections"
    title = "Обязательные разделы"

    def check(self, document: DocumentModel) -> int:
        required = self.config.structure.required_sections
        if not required:
            return 0

        candidates = [p for p in document.paragraphs if not p.in_table and p.kind is not ElementKind.TOC and p.text.strip()]
        found_positions: list[tuple[int, RequiredSection]] = []

        for section in required:
            wanted = {normalize_title(title) for title in section.all_titles}
            matches = [p for p in candidates if normalize_title(p.text) in wanted]
            heading = next((p for p in matches if p.kind is ElementKind.HEADING), None)
            if heading is not None:
                found_positions.append((heading.number, section))
                continue
            if matches:
                plain = matches[0]
                found_positions.append((plain.number, section))
                self.advisory(
                    f"Раздел «{section.title}» найден, но оформлен обычным текстом, а не заголовком.",
                    "Примените к названию раздела стиль заголовка («Заголовок 1»), чтобы он попал в автоматическое "
                    "содержание и структуру документа.",
                    plain.location(),
                )
                continue
            variants = ", ".join(f"«{t}»" for t in section.all_titles)
            self.violation(
                f"Не найден обязательный раздел «{section.title}».",
                f"Добавьте раздел с заголовком {variants}. Если раздел есть, проверьте точность написания заголовка.",
                Location.document(),
            )

        if self.config.structure.check_order and len(found_positions) > 1:
            actual_order = [section for _, section in sorted(found_positions, key=lambda item: item[0])]
            expected_order = [section for _, section in found_positions]
            if actual_order != expected_order:
                self.advisory(
                    "Порядок разделов отличается от требуемого. Фактический порядок: "
                    + " → ".join(f"«{s.title}»" for s in actual_order) + ".",
                    "Расположите разделы в порядке: " + " → ".join(f"«{s.title}»" for s in expected_order) + ".",
                    Location.document(),
                )
        return len(required)
