"""DOCX в вариантах, которые создают разные версии Word и другие редакторы.

* Strict Open XML (Word 2010+: «Сохранить как → Strict Open XML Document»):
  другие пространства имён и величины с единицами («14pt»);
* режим совместимости Word 2007 (compatibilityMode = 12) без темы оформления;
* документ без части стилей (так сохраняют некоторые конвертеры и онлайн-редакторы);
* документ со ссылками на отсутствующие части пакета;
* документ с записанными исправлениями (рецензирование: вставки и удаления);
* расширение в верхнем регистре (.DOCX).

Запуск вручную:  python -m tests.fixtures.generate_compat_fixtures
"""

from __future__ import annotations

import re
import shutil
import zipfile
from collections.abc import Callable
from pathlib import Path

import docx
from docx.oxml.ns import qn
from lxml import etree

DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parent / "documents"

_TO_STRICT = (
    ("http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties",
     "http://purl.oclc.org/ooxml/officeDocument/relationships/extendedProperties"),
    ("http://schemas.openxmlformats.org/officeDocument/2006/extended-properties",
     "http://purl.oclc.org/ooxml/officeDocument/extendedProperties"),
    ("http://schemas.openxmlformats.org/officeDocument/2006/relationships",
     "http://purl.oclc.org/ooxml/officeDocument/relationships"),
    ("http://schemas.openxmlformats.org/wordprocessingml/2006/main", "http://purl.oclc.org/ooxml/wordprocessingml/main"),
    ("http://schemas.openxmlformats.org/drawingml/2006/main", "http://purl.oclc.org/ooxml/drawingml/main"),
    ("http://schemas.openxmlformats.org/officeDocument/2006/math", "http://purl.oclc.org/ooxml/officeDocument/math"),
)

Transform = Callable[[str, bytes], bytes | None]


def rewrite_package(source: Path, target: Path, transform: Transform) -> Path:
    """Скопировать пакет, пропуская каждую часть через transform (None — удалить часть)."""
    with zipfile.ZipFile(source) as src, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            data = transform(info.filename, src.read(info.filename))
            if data is not None:
                dst.writestr(info, data)
    return target


def _strict(name: str, data: bytes) -> bytes:
    if not name.endswith((".xml", ".rels")):
        return data
    text = data.decode("utf-8")
    for transitional, strict in _TO_STRICT:
        text = text.replace(transitional, strict)
    # В Strict размеры и отступы могут быть записаны с единицами измерения.
    text = re.sub(r'w:sz w:val="(\d+)"', lambda m: f'w:sz w:val="{int(m.group(1)) / 2:g}pt"', text)
    text = re.sub(r'w:firstLine="(\d+)"', lambda m: f'w:firstLine="{int(m.group(1)) / 20:.2f}pt"', text)
    return text.encode("utf-8")


def _word2007(name: str, data: bytes) -> bytes | None:
    if name in ("word/theme/theme1.xml",):
        return None
    if name == "word/settings.xml":
        root = etree.fromstring(data)
        compat = root.find(qn("w:compat"))
        if compat is None:
            compat = etree.SubElement(root, qn("w:compat"))
        for child in list(compat):
            compat.remove(child)
        setting = etree.SubElement(compat, qn("w:compatSetting"))
        setting.set(qn("w:name"), "compatibilityMode")
        setting.set(qn("w:uri"), "http://schemas.microsoft.com/office/word")
        setting.set(qn("w:val"), "12")
        return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    return data


def _without(*names: str) -> Transform:
    """Удалить части из архива, оставив ссылки на них (повреждённый, но читаемый Word пакет)."""
    return lambda name, data: None if name in names else data


def _without_styles(name: str, data: bytes) -> bytes | None:
    """Убрать стили полностью — вместе со ссылками на них (документ без части стилей)."""
    if name == "word/styles.xml":
        return None
    if name == "word/_rels/document.xml.rels":
        root = etree.fromstring(data)
        for rel in list(root):
            if rel.get("Type", "").endswith("/styles"):
                root.remove(rel)
        return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    if name == "[Content_Types].xml":
        return re.sub(rb'<Override PartName="/word/styles.xml"[^>]*/>', b"", data)
    return data


def write_tracked_changes(source: Path, target: Path) -> Path:
    """Документ с исправлениями: удалённый текст с двойными пробелами не должен проверяться."""
    document = docx.Document(str(source))
    body = [p for p in document.paragraphs if len(p.text) > 80][0]
    deletion = etree.SubElement(body._p, qn("w:del"))
    deletion.set(qn("w:id"), "901")
    deletion.set(qn("w:author"), "Рецензент")
    run = etree.SubElement(deletion, qn("w:r"))
    text = etree.SubElement(run, qn("w:delText"))
    text.text = " удалённый  текст  с  двойными  пробелами"
    text.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    insertion = etree.SubElement(body._p, qn("w:ins"))
    insertion.set(qn("w:id"), "902")
    insertion.set(qn("w:author"), "Рецензент")
    run = etree.SubElement(insertion, qn("w:r"))
    inserted = etree.SubElement(run, qn("w:t"))
    inserted.text = " Вставленное предложение."
    inserted.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    document.save(str(target))
    return target


def generate_compat_fixtures(docx_files: dict[str, Path], output_dir: Path = DEFAULT_OUTPUT_DIR) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    correct = docx_files["01_correct.docx"]
    violations = docx_files["05_multiple_violations.docx"]
    paths = {
        "strict_correct.docx": rewrite_package(correct, output_dir / "strict_correct.docx", _strict),
        "strict_violations.docx": rewrite_package(violations, output_dir / "strict_violations.docx", _strict),
        "word2007_violations.docx": rewrite_package(violations, output_dir / "word2007_violations.docx", _word2007),
        "no_styles.docx": rewrite_package(correct, output_dir / "no_styles.docx", _without_styles),
        "dangling_parts.docx": rewrite_package(
            correct, output_dir / "dangling_parts.docx",
            _without("word/fontTable.xml", "word/webSettings.xml", "docProps/app.xml"),
        ),
        "tracked_changes.docx": write_tracked_changes(correct, output_dir / "tracked_changes.docx"),
    }
    upper = output_dir / "UPPER_CASE.DOCX"
    shutil.copyfile(correct, upper)
    paths[upper.name] = upper
    return paths


if __name__ == "__main__":
    from tests.fixtures.generate_fixtures import generate_all

    for name, path in generate_compat_fixtures(generate_all()).items():
        print(f"{name}: {path}")
