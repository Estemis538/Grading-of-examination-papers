"""История проверок (SQLite) и сеансовый режим хранения данных."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from database.history import HistoryStore, report_from_dict, report_to_dict
from utils.paths import PROJECT_ROOT


@pytest.fixture
def store(tmp_path) -> HistoryStore:
    return HistoryStore(tmp_path / "history.sqlite3")


@pytest.fixture(scope="module")
def reports(checker, fixture_files, pdf_files, pdf_standard):
    from core.checker import DocumentChecker

    return {
        "docx": checker.check(fixture_files["05_multiple_violations.docx"]),
        "correct": checker.check(fixture_files["01_correct.docx"]),
        "pdf": DocumentChecker(pdf_standard).check(pdf_files["pdf_no_page_numbers.pdf"]),
    }


def test_report_roundtrip(reports):
    for report in reports.values():
        restored = report_from_dict(report_to_dict(report))
        assert restored.issues == report.issues
        assert restored.stats == report.stats
        assert restored.notes == report.notes
        assert restored.file_path == report.file_path
        assert restored.checked_at.replace(microsecond=0) == report.checked_at.replace(microsecond=0)


def test_add_list_and_read(store, reports):
    first = store.add(reports["docx"])
    second = store.add(reports["pdf"])
    entries = store.entries()
    assert [e.id for e in entries] == [second, first]  # новые сверху
    assert entries[0].file_format == "pdf"
    assert entries[1].errors == reports["docx"].errors_count
    restored = store.get_report(first)
    assert [i.message for i in restored.issues] == [i.message for i in reports["docx"].issues]


def test_search_ignores_case_for_cyrillic(store, reports):
    store.add(reports["docx"])
    store.add(reports["pdf"])
    assert len(store.entries("MULTIPLE")) == 1
    assert len(store.entries("курсовая")) == 2      # название шаблона «Курсовая работа»
    assert store.entries("нет такого") == []


def test_delete_and_clear(store, reports):
    ids = [store.add(reports["docx"]) for _ in range(3)]
    store.delete(ids[0])
    assert store.count() == 2
    assert store.get_report(ids[0]) is None
    store.clear()
    assert store.count() == 0 and store.entries() == []


def test_history_persists_between_sessions(tmp_path, reports):
    path = tmp_path / "history.sqlite3"
    HistoryStore(path).add(reports["correct"])
    assert HistoryStore(path).count() == 1


def test_corrupted_database_is_replaced(tmp_path, reports):
    path = tmp_path / "history.sqlite3"
    path.write_bytes(b"this is not a database" * 100)
    store = HistoryStore(path)
    assert store.count() == 0
    store.add(reports["correct"])
    assert store.count() == 1
    assert list(tmp_path.glob("history.corrupt-*.sqlite3")), "повреждённый файл сохранён для разбора"


def test_session_mode_removes_data_on_exit():
    """Портативный режим: папка данных существует во время работы и удаляется при выходе."""
    script = (
        "import sys; sys.path.insert(0, %r)\n"
        "from utils.paths import enable_session_mode, history_db_path, is_session_mode\n"
        "folder = enable_session_mode()\n"
        "from database.history import HistoryStore\n"
        "HistoryStore(history_db_path())\n"
        "assert is_session_mode() and history_db_path().exists()\n"
        "print(folder)\n"
    ) % str(PROJECT_ROOT)
    env = {k: v for k, v in os.environ.items() if k != "DOCX_CHECKER_DATA_DIR"}
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env=env, check=True)
    folder = Path(result.stdout.strip())
    assert folder.name.startswith("docx_checker_session_")
    assert not folder.exists()
