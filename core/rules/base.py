"""Базовый класс правила проверки.

Правило получает модель документа и настройки стандарта и возвращает
список проблем трёх видов:

* violation()    — нарушение, значение определено достоверно; уровень
                   берётся из настроек правила (обычно «ошибка»);
* advisory()     — вероятная проблема или отклонение, не являющееся
                   однозначным нарушением; всегда «предупреждение»;
* unverifiable() — проверить достоверно невозможно (ограничение формата
                   или python-docx); «предупреждение» с пометкой.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import ClassVar

from config.loader import ALIGNMENT_LABELS, RuleSettings, StandardConfig
from core.document_model import DocumentModel
from core.models import Issue, Location, Severity
from core.units import format_number


@dataclass
class RuleResult:
    issues: list[Issue] = field(default_factory=list)
    checked_elements: int = 0


class BaseRule(ABC):
    rule_id: ClassVar[str]
    title: ClassVar[str]
    default_severity: ClassVar[Severity] = Severity.ERROR

    def __init__(self, config: StandardConfig) -> None:
        self.config = config
        self.settings = config.rules.get(self.rule_id, RuleSettings(True, self.default_severity))
        self._issues: list[Issue] = []

    @property
    def enabled(self) -> bool:
        return self.settings.enabled

    def run(self, document: DocumentModel) -> RuleResult:
        self._issues = []
        checked = self.check(document)
        return RuleResult(issues=list(self._issues), checked_elements=checked)

    @abstractmethod
    def check(self, document: DocumentModel) -> int:
        """Выполнить проверку; вернуть число проверенных элементов."""

    # --- Регистрация проблем ---------------------------------------------------

    def _add(self, severity: Severity, message: str, recommendation: str,
             location: Location | None, unverifiable: bool = False) -> None:
        self._issues.append(
            Issue(
                rule_id=self.rule_id,
                rule_title=self.title,
                severity=severity,
                message=message,
                recommendation=recommendation,
                locations=(location,) if location else (Location.document(),),
                unverifiable=unverifiable,
            )
        )

    def violation(self, message: str, recommendation: str, location: Location | None = None) -> None:
        self._add(self.settings.severity, message, recommendation, location)

    def advisory(self, message: str, recommendation: str, location: Location | None = None) -> None:
        self._add(Severity.WARNING, message, recommendation, location)

    def unverifiable(self, message: str, recommendation: str, location: Location | None = None) -> None:
        self._add(Severity.WARNING, message, recommendation, location, unverifiable=True)


# --- Общие функции форматирования сообщений ----------------------------------


def join_alternatives(values: list[str] | tuple[str, ...]) -> str:
    """["12 pt", "14 pt"] -> «12 pt или 14 pt»."""
    values = list(dict.fromkeys(values))
    if len(values) <= 1:
        return values[0] if values else ""
    return ", ".join(values[:-1]) + " или " + values[-1]


def sizes_text(sizes: tuple[float, ...]) -> str:
    return join_alternatives([f"{format_number(s)} pt" for s in sizes])


def alignments_text(alignments: tuple[str, ...]) -> str:
    return join_alternatives([ALIGNMENT_LABELS[a] for a in alignments])


def value_in(value: float, allowed: tuple[float, ...], tolerance: float) -> bool:
    return any(abs(value - a) <= tolerance + 1e-9 for a in allowed)
