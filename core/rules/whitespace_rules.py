"""Правила: пустые абзацы и лишние пробелы."""

from __future__ import annotations

import re

from core.document_model import DocumentModel, ParagraphInfo
from core.element_classifier import ElementKind
from core.rules.base import BaseRule
from core.models import Severity

_DOUBLE_SPACE_RE = re.compile(r"(?<=\S)[  ]{2,}(?=\S)")
_LEADING_SPACE_RE = re.compile(r"^[  ]+\S")
_TRAILING_SPACE_RE = re.compile(r"\S[  \t]+$")
# Пробел перед знаком препинания. Не считаются ошибкой:
# * многоточие после пробела («и т. д. ...»);
# * « : » и « ; » с пробелами с обеих сторон — это предписанные разделители
#   библиографического описания по ГОСТ 7.1 («М. : Наука, 2020»).
_SPACE_BEFORE_PUNCT_RE = re.compile(r"(?<=\S) +(?:[,!?]|\.(?!\.)|[:;](?!\s))")

_TEXT_KINDS = (
    ElementKind.BODY,
    ElementKind.LIST,
    ElementKind.HEADING,
    ElementKind.CAPTION,
    ElementKind.TABLE_TEXT,
)


class EmptyParagraphsRule(BaseRule):
    rule_id = "empty_paragraphs"
    title = "Пустые абзацы"
    default_severity = Severity.WARNING

    def check(self, document: DocumentModel) -> int:
        limit = self.config.whitespace.max_consecutive_empty_paragraphs
        if limit == 0:
            message = "Пустой абзац."
        else:
            message = f"Несколько пустых абзацев подряд (допускается не более {limit})."
        recommendation = (
            "Удалите пустые абзацы. Для отступов между абзацами используйте интервал перед/после абзаца, "
            "а для перехода на новую страницу — разрыв страницы (Ctrl+Enter)."
        )
        run: list[ParagraphInfo] = []
        checked = 0

        def flush() -> None:
            if len(run) > limit:
                for paragraph in run:
                    self.violation(message, recommendation, paragraph.location())
            run.clear()

        for paragraph in document.paragraphs:
            if paragraph.in_table or paragraph.is_front_matter:
                continue
            checked += 1
            if paragraph.kind is ElementKind.EMPTY:
                run.append(paragraph)
            else:
                flush()
        flush()
        return checked


class ExtraSpacesRule(BaseRule):
    rule_id = "extra_spaces"
    title = "Лишние пробелы"
    default_severity = Severity.WARNING

    def check(self, document: DocumentModel) -> int:
        settings = self.config.whitespace
        checks: list[tuple[re.Pattern[str], str, str]] = []
        if settings.check_double_spaces:
            checks.append((
                _DOUBLE_SPACE_RE,
                "Двойные (повторяющиеся) пробелы между словами.",
                "Замените двойные пробелы одинарными: Главная → Заменить, найти «  » (два пробела), заменить на « ».",
            ))
        if settings.check_leading_trailing_spaces:
            checks.append((
                _LEADING_SPACE_RE,
                "Пробелы в начале абзаца.",
                "Удалите пробелы в начале абзаца; отступ задаётся параметрами абзаца.",
            ))
            checks.append((
                _TRAILING_SPACE_RE,
                "Пробелы или табуляция в конце абзаца.",
                "Удалите лишние пробелы в конце абзаца (включите «Отобразить все знаки» ¶, чтобы их увидеть).",
            ))
        if settings.check_space_before_punctuation:
            checks.append((
                _SPACE_BEFORE_PUNCT_RE,
                "Пробел перед знаком препинания.",
                "Удалите пробел перед запятой, точкой, двоеточием и другими знаками препинания.",
            ))
        if not checks:
            return 0

        checked = 0
        for paragraph in document.paragraphs_of(*_TEXT_KINDS):
            checked += 1
            text = paragraph.text.replace("\n", " ")
            for pattern, message, recommendation in checks:
                if pattern.search(text):
                    self.violation(message, recommendation, paragraph.location())
        return checked
