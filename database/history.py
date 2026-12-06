"""История проверок в SQLite.

Каждая проверка — одна строка таблицы checks: краткие сведения для списка
(дата, файл, шаблон, число ошибок) и полный отчёт в JSON, чтобы
просмотреть найденные проблемы позже без повторной проверки.

Соединение открывается на каждую операцию: операции короткие, а файл
базы не остаётся заблокированным. Если файл базы повреждён, он
переименовывается и создаётся новая пустая база — программа продолжает работать.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from core.models import CheckReport, DocumentStats, Issue, Location, LocationKind, Severity

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1
HISTORY_FILE_NAME = "history.sqlite3"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS checks (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    checked_at       TEXT    NOT NULL,
    file_name        TEXT    NOT NULL,
    file_path        TEXT    NOT NULL,
    file_format      TEXT    NOT NULL,
    standard_name    TEXT    NOT NULL,
    standard_is_demo INTEGER NOT NULL,
    errors           INTEGER NOT NULL,
    warnings         INTEGER NOT NULL,
    elements         INTEGER NOT NULL,
    report_json      TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS checks_checked_at ON checks (checked_at DESC);
"""


@dataclass(frozen=True)
class HistoryEntry:
    """Запись истории для списка (без полного отчёта)."""

    id: int
    checked_at: datetime
    file_name: str
    file_path: str
    file_format: str
    standard_name: str
    standard_is_demo: bool
    errors: int
    warnings: int
    elements: int


# --- Сериализация отчёта ----------------------------------------------------------------


def _location_to_dict(location: Location) -> dict:
    return {
        "kind": location.kind.value,
        "number": location.number,
        "text_preview": location.text_preview,
        "context": location.context,
    }


def _issue_to_dict(issue: Issue) -> dict:
    return {
        "rule_id": issue.rule_id,
        "rule_title": issue.rule_title,
        "severity": issue.severity.value,
        "message": issue.message,
        "recommendation": issue.recommendation,
        "locations": [_location_to_dict(loc) for loc in issue.locations],
        "unverifiable": issue.unverifiable,
    }


def report_to_dict(report: CheckReport) -> dict:
    stats = report.stats
    return {
        "file_path": str(report.file_path),
        "standard_name": report.standard_name,
        "standard_is_demo": report.standard_is_demo,
        "checked_at": report.checked_at.isoformat(timespec="seconds"),
        "stats": {
            "paragraphs_total": stats.paragraphs_total,
            "paragraphs_checked": stats.paragraphs_checked,
            "tables": stats.tables,
            "sections": stats.sections,
            "headings": stats.headings,
            "pages": stats.pages,
        },
        "issues": [_issue_to_dict(issue) for issue in report.issues],
        "notes": list(report.notes),
    }


def report_from_dict(data: dict) -> CheckReport:
    issues = [
        Issue(
            rule_id=item["rule_id"],
            rule_title=item["rule_title"],
            severity=Severity(item["severity"]),
            message=item["message"],
            recommendation=item["recommendation"],
            locations=tuple(
                Location(LocationKind(loc["kind"]), loc.get("number"), loc.get("text_preview", ""), loc.get("context", ""))
                for loc in item.get("locations", ())
            ),
            unverifiable=bool(item.get("unverifiable", False)),
        )
        for item in data.get("issues", ())
    ]
    return CheckReport(
        file_path=Path(data["file_path"]),
        standard_name=data["standard_name"],
        standard_is_demo=bool(data["standard_is_demo"]),
        checked_at=datetime.fromisoformat(data["checked_at"]),
        stats=DocumentStats(**data.get("stats", {})),
        issues=issues,
        notes=list(data.get("notes", ())),
    )


# --- Хранилище ----------------------------------------------------------------------------


class HistoryError(Exception):
    """Ошибка работы с историей. Текст предназначен пользователю."""


class HistoryStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        return connection

    def _ensure_schema(self) -> None:
        try:
            self._create_schema()
        except sqlite3.DatabaseError:
            # Повреждённый файл: сохраняем копию для разбора и начинаем с чистой базы.
            backup = self.path.with_name(f"{self.path.stem}.corrupt-{datetime.now():%Y%m%d-%H%M%S}{self.path.suffix}")
            logger.exception("База истории повреждена, она переименована в %s", backup)
            self.path.replace(backup)
            self._create_schema()

    def _create_schema(self) -> None:
        with closing(self._connect()) as connection, connection:
            connection.execute("PRAGMA quick_check").fetchone()
            connection.executescript(_SCHEMA)
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    # Запись ---------------------------------------------------------------------

    def add(self, report: CheckReport) -> int:
        payload = json.dumps(report_to_dict(report), ensure_ascii=False)
        try:
            with closing(self._connect()) as connection, connection:
                cursor = connection.execute(
                    "INSERT INTO checks (checked_at, file_name, file_path, file_format, standard_name, "
                    "standard_is_demo, errors, warnings, elements, report_json) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        report.checked_at.isoformat(timespec="seconds"),
                        report.file_name,
                        str(report.file_path),
                        report.file_path.suffix.lower().lstrip(".") or "—",
                        report.standard_name,
                        int(report.standard_is_demo),
                        report.errors_count,
                        report.warnings_count,
                        report.stats.elements_checked,
                        payload,
                    ),
                )
                return int(cursor.lastrowid)
        except sqlite3.Error as error:
            raise HistoryError(f"Не удалось сохранить проверку в историю: {error}") from None

    def delete(self, entry_id: int) -> None:
        with closing(self._connect()) as connection, connection:
            connection.execute("DELETE FROM checks WHERE id = ?", (entry_id,))

    def clear(self) -> None:
        with closing(self._connect()) as connection, connection:
            connection.execute("DELETE FROM checks")
            connection.execute("DELETE FROM sqlite_sequence WHERE name = 'checks'")
        # Освободить место на диске после очистки.
        with closing(self._connect()) as connection:
            connection.execute("VACUUM")

    # Чтение ---------------------------------------------------------------------

    def entries(self, search: str = "", limit: int = 1000) -> list[HistoryEntry]:
        # Поиск выполняется в Python: LIKE в SQLite не учитывает регистр кириллицы.
        needle = search.strip().casefold()
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT id, checked_at, file_name, file_path, file_format, standard_name, standard_is_demo, "
                "errors, warnings, elements FROM checks ORDER BY checked_at DESC, id DESC LIMIT ?",
                (-1 if needle else limit,),
            ).fetchall()
        entries = [
            HistoryEntry(
                id=row["id"],
                checked_at=datetime.fromisoformat(row["checked_at"]),
                file_name=row["file_name"],
                file_path=row["file_path"],
                file_format=row["file_format"],
                standard_name=row["standard_name"],
                standard_is_demo=bool(row["standard_is_demo"]),
                errors=row["errors"],
                warnings=row["warnings"],
                elements=row["elements"],
            )
            for row in rows
        ]
        if needle:
            entries = [
                e for e in entries if needle in e.file_name.casefold() or needle in e.standard_name.casefold()
            ][:limit]
        return entries

    def count(self) -> int:
        with closing(self._connect()) as connection:
            return int(connection.execute("SELECT COUNT(*) FROM checks").fetchone()[0])

    def get_report(self, entry_id: int) -> CheckReport | None:
        with closing(self._connect()) as connection:
            row = connection.execute("SELECT report_json FROM checks WHERE id = ?", (entry_id,)).fetchone()
        if row is None:
            return None
        try:
            return report_from_dict(json.loads(row["report_json"]))
        except (ValueError, KeyError, TypeError):
            logger.exception("Не удалось прочитать отчёт %s из истории", entry_id)
            return None
