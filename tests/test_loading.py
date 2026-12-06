"""Открытие документов и чтение файла требований."""

from __future__ import annotations

import json

import pytest

from config.loader import ConfigError, load_standard
from core.document_loader import (
    CorruptedDocumentError,
    DocumentLoadError,
    UnsupportedFormatError,
    load_document,
)
from core.units import format_number, mm_to_twips, twips_to_mm
from utils.paths import default_standard_path


# --- Документы ------------------------------------------------------------------


def test_correct_document_opens(fixture_files):
    assert load_document(fixture_files["01_correct.docx"]) is not None


@pytest.mark.parametrize(
    ("name", "error_type"),
    [
        ("broken.docx", CorruptedDocumentError),
        ("text_renamed.docx", CorruptedDocumentError),
        ("old_word_format.docx", UnsupportedFormatError),
        ("empty.docx", CorruptedDocumentError),
    ],
)
def test_invalid_documents_are_rejected(fixture_files, name, error_type):
    with pytest.raises(error_type):
        load_document(fixture_files[name])


def test_missing_file(tmp_path):
    with pytest.raises(DocumentLoadError, match="не найден"):
        load_document(tmp_path / "nope.docx")


def test_fake_doc_is_rejected(tmp_path):
    """.doc поддерживается (через LibreOffice), но содержимое должно быть документом Word 97–2003."""
    path = tmp_path / "old.doc"
    path.write_bytes(b"x")
    with pytest.raises(CorruptedDocumentError, match="Word 97–2003"):
        load_document(path)


def test_other_extension_is_unsupported(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("text")
    with pytest.raises(UnsupportedFormatError):
        load_document(path)


# --- Файл требований -----------------------------------------------------------


def test_demo_standard_loads():
    standard = load_standard(default_standard_path())
    assert standard.info.is_demo
    assert standard.body_text.font_sizes_pt == (14.0,)
    assert standard.heading_levels[1].all_caps is True
    assert len(standard.structure.required_sections) == 4


def _write_modified(tmp_path, modify):
    data = json.loads(default_standard_path().read_text(encoding="utf-8"))
    modify(data)
    path = tmp_path / "standard.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def test_missing_parameter_is_reported(tmp_path):
    path = _write_modified(tmp_path, lambda d: d["body_text"].pop("font_sizes_pt"))
    with pytest.raises(ConfigError, match=r"body_text\.font_sizes_pt"):
        load_standard(path)


def test_wrong_type_is_reported(tmp_path):
    path = _write_modified(tmp_path, lambda d: d["page"]["margins_mm"].update(left="тридцать"))
    with pytest.raises(ConfigError, match=r"page\.margins_mm\.left: ожидается число"):
        load_standard(path)


def test_wrong_alignment_value_is_reported(tmp_path):
    path = _write_modified(tmp_path, lambda d: d["body_text"].update(alignments=["по ширине"]))
    with pytest.raises(ConfigError, match="недопустимое значение"):
        load_standard(path)


def test_invalid_json_is_reported(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text('{"standard": ', encoding="utf-8")
    with pytest.raises(ConfigError, match="ошибку JSON"):
        load_standard(path)


# --- Единицы измерения ---------------------------------------------------------


def test_unit_conversion():
    assert mm_to_twips(12.5) == 709
    assert abs(twips_to_mm(709) - 12.5) < 0.01
    assert format_number(12.5) == "12,5"
    assert format_number(14.0) == "14"
