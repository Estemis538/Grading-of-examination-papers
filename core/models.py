"""Модели данных результата проверки.

Эти классы не зависят ни от python-docx, ни от интерфейса: их используют
и GUI, и генератор PDF, и тесты.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path


class Severity(Enum):
    """Важность найденной проблемы."""

    ERROR = "error"
    WARNING = "warning"

    @property
    def label(self) -> str:
        return "Ошибка" if self is Severity.ERROR else "Предупреждение"


class LocationKind(Enum):
    PARAGRAPH = "paragraph"
    SECTION = "section"
    PAGE = "page"            # страница (для PDF, где номера страниц известны)
    DOCUMENT = "document"


@dataclass(frozen=True)
class Location:
    """Место в документе, к которому относится проблема.

    Номера страниц python-docx не вычисляет, поэтому место указывается
    номером абзаца (по порядку в документе, включая таблицы), фрагментом
    его текста и ближайшим заголовком.
    """

    kind: LocationKind
    number: int | None = None
    text_preview: str = ""
    context: str = ""

    @classmethod
    def document(cls) -> Location:
        return cls(LocationKind.DOCUMENT)

    @classmethod
    def section(cls, number: int) -> Location:
        return cls(LocationKind.SECTION, number)

    @classmethod
    def page(cls, number: int, text_preview: str = "", context: str = "") -> Location:
        return cls(LocationKind.PAGE, number, text_preview, context)


@dataclass(frozen=True)
class Issue:
    """Одна найденная проблема (возможно, повторяющаяся в нескольких местах).

    unverifiable=True означает «не удалось проверить достоверно»: такие
    пункты всегда имеют уровень WARNING и не считаются ошибками.
    """

    rule_id: str
    rule_title: str
    severity: Severity
    message: str
    recommendation: str
    locations: tuple[Location, ...] = ()
    unverifiable: bool = False

    @property
    def occurrences(self) -> int:
        return max(1, len(self.locations))

    @property
    def location_text(self) -> str:
        return describe_locations(self.locations)

    @property
    def text_preview(self) -> str:
        for location in self.locations:
            if location.text_preview:
                return location.text_preview
        return ""


@dataclass(frozen=True)
class DocumentStats:
    paragraphs_total: int = 0
    paragraphs_checked: int = 0
    tables: int = 0
    sections: int = 0
    headings: int = 0
    pages: int = 0           # известно только для PDF

    @property
    def elements_checked(self) -> int:
        """Проверенные элементы: абзацы, участвовавшие в проверке, и секции (для PDF — страницы)."""
        return self.paragraphs_checked + self.sections + self.pages


@dataclass
class CheckReport:
    """Итог проверки одного документа."""

    file_path: Path
    standard_name: str
    standard_is_demo: bool
    checked_at: datetime = field(default_factory=datetime.now)
    stats: DocumentStats = field(default_factory=DocumentStats)
    issues: list[Issue] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def file_name(self) -> str:
        return self.file_path.name

    @property
    def errors(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.severity is Severity.ERROR]

    @property
    def warnings(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.severity is Severity.WARNING]

    @property
    def errors_count(self) -> int:
        return len(self.errors)

    @property
    def warnings_count(self) -> int:
        return len(self.warnings)


# --- Форматирование мест для вывода ---------------------------------------

_MAX_RANGES_SHOWN = 8


def _compress_numbers(numbers: list[int]) -> list[str]:
    """[1, 2, 3, 7, 9, 10] -> ["1–3", "7", "9–10"]."""
    ranges: list[str] = []
    start = previous = numbers[0]
    for number in numbers[1:] + [None]:  # type: ignore[list-item]
        if number is not None and number == previous + 1:
            previous = number
            continue
        ranges.append(str(start) if start == previous else f"{start}–{previous}")
        if number is not None:
            start = previous = number
    return ranges


def _describe_numbered(numbers: list[int], singular: str, plural: str) -> str:
    unique = sorted(set(numbers))
    ranges = _compress_numbers(unique)
    shown = ", ".join(ranges[:_MAX_RANGES_SHOWN])
    if len(ranges) > _MAX_RANGES_SHOWN:
        shown += ", …"
    word = singular if len(unique) == 1 and "–" not in shown else plural
    text = f"{word} {shown}"
    if len(unique) > 1:
        text += f" (всего {len(unique)})"
    return text


def describe_locations(locations: tuple[Location, ...]) -> str:
    """Короткое описание мест: «Абзацы 3–10, 15 (всего 9)», «Секция 1»…"""
    if not locations:
        return "Документ в целом"
    parts: list[str] = []
    paragraphs = [loc.number for loc in locations if loc.kind is LocationKind.PARAGRAPH and loc.number]
    sections = [loc.number for loc in locations if loc.kind is LocationKind.SECTION and loc.number]
    pages = [loc.number for loc in locations if loc.kind is LocationKind.PAGE and loc.number]
    if paragraphs:
        parts.append(_describe_numbered(paragraphs, "Абзац", "Абзацы"))
    if sections:
        parts.append(_describe_numbered(sections, "Секция", "Секции"))
    if pages:
        parts.append(_describe_numbered(pages, "Страница", "Страницы"))
    if any(loc.kind is LocationKind.DOCUMENT for loc in locations):
        parts.append("Документ в целом")
    first_context = next((loc.context for loc in locations if loc.context), "")
    text = "; ".join(parts)
    if first_context:
        text += f"; {first_context}"
    return text
